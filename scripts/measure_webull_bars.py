#!/usr/bin/env python
"""Measure the Webull bar book from what it recorded -- read-only, calls nobody.

This is the gate design section 7.8 names before the bars switch is ever turned
from shadow to on. It reads the recorded bar files (``storage.bar_book``) and,
optionally, the ledger, and prints a report against the design's table. It
makes no request of any kind, never imports a Webull SDK or trade client, never
touches the running bot, and writes nothing except an optional ``--output``
JSON file the operator names. The ledger, when given, is opened ``mode=ro``.

**What it measures**

===== ====================================================================
M-B1  drive bar age at decision, from the bar's open: ``cycle_at`` minus the
      newest final 1-minute bar, over in-window serve lines. Pass bar: p90 at
      most 2.5 minutes over at least 30 in-window cycles.
M-B2  age since the close of the newest served 5-minute bucket, per cycle.
M-B3  revision rate: served versions that differ from the latest version
      fetched, and how often a held copy changed before it was confirmed.
      Pass bar: 0 revisions of served versions.
M-B4  completeness: final minutes over the session's minutes, and the withheld
      buckets per interval. Pass bar: at least 99%, every hole listed.
M-B5  the vendor's own 5-minute bars against Webull's built ones, same bucket.
      Reported, never blended.
M-B6  regime agreement between the two 5-minute series (one reading).
M-B7  bars requests per 60 seconds, 429s and breaker openings.
M-B9  the first bar of each session sits at the open; minutes per session.
M-B10 the ``delay_minutes`` and endpoint values the rows actually carry.
===== ====================================================================

**What it does not measure, and says so.** M-B8 (aggregated 5-minute against
Webull's native ``M5``) and M-B11 (``end_time`` paging, the ``count`` ceiling)
need one authorised post-close probe; this script makes no call and reports
them as not measured. Call latency is not recorded, so the p99 in M-B7 is not
measured either.

**Sample floor.** A statistic over fewer than 30 observations is reported as
insufficient with its figures withheld, never as a finding (CLAUDE.md section
5). Refusing to conclude is a valid outcome.

Usage::

    ./.venv/bin/python scripts/measure_webull_bars.py --sessions 1
    ./.venv/bin/python scripts/measure_webull_bars.py --data-dir ~/.trading-bot \\
        --ledger ~/.trading-bot/tbot.sqlite3 --output report.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from tbot.data.bar_aggregate import FINAL_GRACE_S
from tbot.market_calendar import ET, session_for
from tbot.storage.bar_book import BarBook, session_dates

SAMPLE_FLOOR = 30
SOURCE = "webull"
DELAYED_SOURCE = "webull-delayed"
VENDOR_SOURCE = "stockanalysis"
DRIVE_WINDOW_MIN = 360.0
M_B1_P90_MAX_MIN = 2.5
M_B4_MIN_SHARE = 0.99
M_B7_MAX_PER_60S = 3

_AGE_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?) minutes old")


# ------------------------------------------------------------------ helpers
def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile of a non-empty list, ``q`` in [0, 100]."""
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    pos = (len(xs) - 1) * q / 100.0
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def summarise(values: list[float], *, floor: int = SAMPLE_FLOOR) -> dict[str, Any]:
    """Distribution figures, or an explicit ``insufficient`` below the floor."""
    n = len(values)
    if n < floor:
        return {"n": n, "status": f"insufficient (n={n}, floor {floor})"}
    return {"n": n, "status": "ok",
            "p10": percentile(values, 10), "p25": percentile(values, 25),
            "median": percentile(values, 50), "p75": percentile(values, 75),
            "p90": percentile(values, 90), "p99": percentile(values, 99),
            "max": max(values)}


def _dt(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    try:
        ts = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return ts.astimezone(ET) if ts.tzinfo is not None else None


def _verdict(passed: bool | None) -> str:
    return "not assessed" if passed is None else ("PASS" if passed else "FAIL")


# ------------------------------------------------------------------ M-B1/2
def serve_lines(bb: BarBook, source: str, days: list[dt.date]) -> list[dict[str, Any]]:
    out = [r for r in bb.records(source, days) if r.get("kind") == "serve"]
    out.sort(key=lambda r: r.get("cycle_at", ""))
    return out


def _in_window(cycle_at: dt.datetime, window_min: float) -> bool:
    session = session_for(cycle_at.date())
    if session is None:
        return False
    return session.open <= cycle_at < session.open + dt.timedelta(minutes=window_min)


def measure_ages(lines: list[dict[str, Any]], *,
                 window_min: float = DRIVE_WINDOW_MIN) -> dict[str, Any]:
    """M-B1 and M-B2 from the serve lines."""
    drive_age: list[float] = []
    five_age: list[float] = []
    no_bar = 0
    for r in lines:
        at = _dt(r.get("cycle_at"))
        if at is None or not _in_window(at, window_min):
            continue
        per = r.get("intervals", {})
        newest_1m = _dt((per.get("1m") or {}).get("newest_final_ts"))
        if newest_1m is None:
            no_bar += 1
        else:
            drive_age.append((at - newest_1m).total_seconds() / 60.0)
        newest_5m = _dt((per.get("5m") or {}).get("newest_final_ts"))
        if newest_5m is not None:
            five_age.append((at - (newest_5m + dt.timedelta(minutes=5))).total_seconds()
                            / 60.0)
    b1 = summarise(drive_age)
    passed = None if b1["status"] != "ok" else b1["p90"] <= M_B1_P90_MAX_MIN
    return {
        "M-B1": {**b1, "unit": "minutes from the 1m bar's open",
                 "in_window_cycles_with_no_final_bar": no_bar,
                 "pass_bar": f"p90 <= {M_B1_P90_MAX_MIN} over >= {SAMPLE_FLOOR} cycles",
                 "verdict": _verdict(passed)},
        "M-B2": {**summarise(five_age),
                 "unit": "minutes since the newest served 5m bucket closed",
                 "pass_bar": "reported"},
    }


# -------------------------------------------------------------------- M-B3
def measure_revisions(bb: BarBook, as_of: dt.datetime, sessions: int,
                      symbol: str) -> dict[str, Any]:
    versions = bb.load_versions(symbol, SOURCE, as_of=as_of, sessions=sessions)
    by_ts: dict[dt.datetime, list] = {}
    for v in versions:
        by_ts.setdefault(v.bar.ts, []).append(v)
    served = revised = closing_revised = changed_held = 0
    roll_latency: list[float] = []
    for ts, vs in by_ts.items():
        vs.sort(key=lambda v: v.first_seen)
        session = session_for(ts.date())
        is_last = session is not None and ts == session.close - dt.timedelta(minutes=1)
        if len(vs) > 1:
            roll_latency.append(
                (vs[1].first_seen - (ts + dt.timedelta(minutes=1))).total_seconds())
            if vs[0].final_at is None:
                changed_held += 1
        if any(v.final_at is not None for v in vs):
            served += 1
            if any(v.final_at is not None and v.content_hash != vs[-1].content_hash
                   for v in vs):
                revised += 1
                closing_revised += int(is_last)
    return {"M-B3": {
        "minutes_with_a_served_version": served,
        "served_then_revised": revised,
        "of_which_the_closing_minute": closing_revised,
        "held_copies_changed_before_confirmation": changed_held,
        "roll_latency_seconds": summarise(roll_latency),
        "pass_bar": "0 revisions of served versions",
        "verdict": _verdict(None if served == 0 else revised == 0),
        "note": "the closing minute is expected to be revised by the auction; "
                "it is counted, not excused",
    }}


# -------------------------------------------------------------------- M-B4
def measure_completeness(bb: BarBook, days: list[dt.date], as_of: dt.datetime,
                         symbol: str, lines: list[dict[str, Any]]) -> dict[str, Any]:
    per_day: dict[str, Any] = {}
    shares: list[float] = []
    for day in days:
        session = session_for(day)
        if session is None:
            continue
        mid = dt.datetime.combine(day, dt.time(23, 59), tzinfo=ET)
        final = {b.ts for b in bb.load_bars(symbol, "1m", SOURCE,
                                            as_of=min(as_of, mid), sessions=1)
                 if b.ts.date() == day}
        expected = [session.open + dt.timedelta(minutes=i)
                    for i in range(session.minutes)]
        if as_of < session.close:
            # A session still in progress is judged only up to the last cycle
            # that ran: minutes the bot has not yet had a cycle to serve are
            # not holes. A finished session is judged whole.
            ran = [c for c in (_dt(r.get("cycle_at")) for r in lines)
                   if c is not None and c.date() == day]
            horizon = max(ran, default=None)
            expected = [] if horizon is None else [
                t for t in expected
                if t + dt.timedelta(minutes=1, seconds=FINAL_GRACE_S) <= horizon]
        if not expected:
            continue
        holes = [t for t in expected if t not in final]
        share = 1 - len(holes) / len(expected)
        shares.append(share)
        per_day[day.isoformat()] = {
            "final_minutes": len(expected) - len(holes),
            "expected_minutes": len(expected), "share": share,
            "holes": [t.strftime("%H:%M") for t in holes[:60]],
            "holes_truncated": max(0, len(holes) - 60),
        }
    last_by_day: dict[str, dict[str, Any]] = {}
    for r in lines:
        last_by_day[str(r.get("cycle_at", ""))[:10]] = r.get("intervals", {})
    withheld = {d: {i: (v or {}).get("withheld") for i, v in per.items()}
                for d, per in last_by_day.items()}
    overall = None if not shares else min(shares)
    return {"M-B4": {
        "per_session": per_day, "worst_session_share": overall,
        "withheld_buckets_at_last_cycle_of_each_day": withheld,
        "pass_bar": f">= {M_B4_MIN_SHARE:.0%} of minutes; every hole listed",
        "verdict": _verdict(None if overall is None else overall >= M_B4_MIN_SHARE),
    }}


# -------------------------------------------------------------------- M-B5/6
def measure_vendor_comparison(bb: BarBook, as_of: dt.datetime, sessions: int,
                              symbol: str) -> dict[str, Any]:
    web = {b.ts: b for b in bb.load_bars(symbol, "5m", SOURCE, as_of=as_of,
                                         sessions=sessions)}
    vendor = {b.ts: b for b in bb.load_bars(symbol, "5m", VENDOR_SOURCE, as_of=as_of,
                                            sessions=sessions)}
    common = sorted(set(web) & set(vendor))
    bp: list[float] = []
    ratios: list[float] = []
    closing: list[dict[str, Any]] = []
    for ts in common:
        w, v = web[ts], vendor[ts]
        if v.close and math.isfinite(w.close) and math.isfinite(v.close):
            bp.append(abs(w.close - v.close) / v.close * 1e4)
        if v.volume and math.isfinite(v.volume) and math.isfinite(w.volume):
            ratios.append(w.volume / v.volume)
        session = session_for(ts.date())
        if session is not None and ts == session.close - dt.timedelta(minutes=5):
            closing.append({"bucket": ts.isoformat(), "webull_close": w.close,
                            "vendor_close": v.close, "webull_volume": w.volume,
                            "vendor_volume": v.volume})
    out = {"M-B5": {
        "common_buckets": len(common),
        "abs_close_difference_bp": summarise(bp),
        "volume_ratio_webull_over_vendor": summarise(ratios),
        "closing_buckets": closing,
        "pass_bar": "reported before on; never blended",
    }}
    out["M-B6"] = _regime_agreement(list(web.values()), list(vendor.values()),
                                    as_of, symbol)
    return out


def _regime_agreement(web_bars: list, vendor_bars: list, as_of: dt.datetime,
                      symbol: str) -> dict[str, Any]:
    from tbot.compute.regime import MIN_BARS, read_regime
    from tbot.data.bars import BarSeries
    if len(web_bars) < MIN_BARS or len(vendor_bars) < MIN_BARS:
        return {"status": (f"insufficient: {len(web_bars)} Webull and "
                           f"{len(vendor_bars)} vendor 5m bars; the chart needs "
                           f"{MIN_BARS}"), "pass_bar": "reported"}
    a = read_regime(BarSeries(symbol, "5m", sorted(web_bars, key=lambda b: b.ts)),
                    now=as_of)
    b = read_regime(BarSeries(symbol, "5m", sorted(vendor_bars, key=lambda x: x.ts)),
                    now=as_of)
    d_rsi = None if a.rsi is None or b.rsi is None else abs(a.rsi - b.rsi)
    return {"status": "one reading at the final clock (n=1): not a finding",
            "webull": {"momentum": str(a.momentum), "extension": str(a.extension),
                       "rsi": a.rsi, "bars_used": a.bars_used},
            "vendor": {"momentum": str(b.momentum), "extension": str(b.extension),
                       "rsi": b.rsi, "bars_used": b.bars_used},
            "labels_agree": (a.momentum == b.momentum and a.extension == b.extension),
            "abs_rsi_difference": d_rsi, "pass_bar": "reported"}


# -------------------------------------------------------------------- M-B7
def measure_requests(lines: list[dict[str, Any]]) -> dict[str, Any]:
    stamps: list[dt.datetime] = []
    n429 = 0
    openings = 0
    prev_blocked = False
    for r in lines:
        req = r.get("request") or {}
        if not req.get("asked"):
            continue
        t = _dt(req.get("requested_at")) or _dt(r.get("cycle_at"))
        problem = str(req.get("problem") or "")
        blocked = "not asking again" in problem or "breaker" in problem.lower()
        if not blocked and t is not None:
            stamps.append(t)               # a breaker cycle made no request
        if "429" in problem:
            n429 += 1
        if blocked and not prev_blocked:
            openings += 1
        prev_blocked = blocked
    stamps.sort()
    worst = 0
    lo = 0
    for hi, t in enumerate(stamps):
        while (t - stamps[lo]).total_seconds() >= 60.0:
            lo += 1
        worst = max(worst, hi - lo + 1)
    ok = None if not stamps else (worst <= M_B7_MAX_PER_60S and n429 == 0)
    return {"M-B7": {
        "requests_recorded": len(stamps), "max_requests_in_any_60s": worst,
        "cycles_reporting_429": n429, "breaker_openings": openings,
        "call_p99_ms": "not measured (latency is not recorded)",
        "pass_bar": f"max <= {M_B7_MAX_PER_60S}/60s and 0 x 429",
        "verdict": _verdict(ok),
        "note": "a cycle that made no request (open breaker) is not counted as one",
    }}


# -------------------------------------------------------------- M-B9, M-B10
def measure_stamps(bb: BarBook, days: list[dt.date], as_of: dt.datetime,
                   symbol: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for day in days:
        session = session_for(day)
        if session is None:
            continue
        bars = [b for b in bb.load_bars(symbol, "1m", SOURCE, as_of=as_of, sessions=30)
                if b.ts.date() == day]
        if not bars:
            continue
        first = bars[0].ts
        out[day.isoformat()] = {
            "first_bar": first.isoformat(),
            "first_bar_is_the_open": first == session.open,
            "first_bar_utc": first.astimezone(dt.UTC).strftime("%H:%MZ"),
            "minutes": len(bars), "session_minutes": session.minutes}
    return {"M-B9": {"per_session": out,
                     "official_open_comparison": "not measured (needs an "
                                                 "independent open print)"}}


def measure_provenance(bb: BarBook, days: list[dt.date]) -> dict[str, Any]:
    seen: dict[tuple, int] = {}
    for source in (SOURCE, DELAYED_SOURCE):
        for r in bb.records(source, days):
            if r.get("kind") == "version":
                key = (source, r.get("endpoint"), r.get("delay_minutes"))
                seen[key] = seen.get(key, 0) + 1
    return {"M-B10": {"rows_by_source_endpoint_delay": [
        {"source": s, "endpoint": e, "delay_minutes": d, "rows": n}
        for (s, e, d), n in sorted(seen.items(), key=str)],
        "note": "an entry with delay_minutes null means the feed declared none; "
                "the book refuses it for trading either way"}}


# ------------------------------------------------------------------- ledger
def ledger_bar_ages(path: str) -> dict[str, Any]:
    """The 'before' (F14): drive bar ages quoted in the ledger's own text.

    Opened ``mode=ro`` and never written. The ages are parsed out of the
    decision rationale and rejection detail text by pattern, so this is a
    reading of prose, stated as one.
    """
    uri = f"file:{Path(path).expanduser()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        con.execute("PRAGMA query_only = ON")
        ages: list[float] = []
        for sql in ("SELECT rationale FROM decision WHERE rationale LIKE '%minutes old%'",
                    "SELECT detail FROM rejection WHERE detail LIKE '%minutes old%'"):
            for (text,) in con.execute(sql):
                m = _AGE_RE.search(text or "")
                if m:
                    ages.append(float(m.group(1)))
    finally:
        con.close()
    return {"before_stockanalysis_drive_bar_age": {
        **summarise(ages), "unit": "minutes",
        "source": "decision.rationale and rejection.detail, matched by pattern",
        "note": "F14 in the design recorded n=109, median 5.4, p90 7.5, max 7.8"}}


# ------------------------------------------------------------------- driver
def build_report(data_dir: str | Path, *, as_of: dt.datetime, sessions: int,
                 symbol: str, window_min: float = DRIVE_WINDOW_MIN,
                 ledger: str | None = None) -> dict[str, Any]:
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    bb = BarBook(data_dir)
    days = session_dates(as_of, sessions)
    lines = serve_lines(bb, SOURCE, days)
    report: dict[str, Any] = {
        "as_of": as_of.astimezone(ET).isoformat(), "symbol": symbol,
        "sessions": [d.isoformat() for d in days],
        "serve_lines": len(lines), "sample_floor": SAMPLE_FLOOR,
        "unreadable_lines": None,
    }
    report.update(measure_ages(lines, window_min=window_min))
    report.update(measure_revisions(bb, as_of, sessions, symbol))
    report.update(measure_completeness(bb, days, as_of, symbol, lines))
    report.update(measure_vendor_comparison(bb, as_of, sessions, symbol))
    report.update(measure_requests(lines))
    report.update(measure_stamps(bb, days, as_of, symbol))
    report.update(measure_provenance(bb, days))
    report["M-B8"] = {"status": "not measured: needs one authorised post-close "
                                "probe of native M5; this script calls nobody"}
    report["M-B11"] = {"status": "not measured: needs one authorised post-close "
                                 "probe of end_time paging and the count ceiling"}
    if ledger:
        try:
            report.update(ledger_bar_ages(ledger))
        except (sqlite3.Error, OSError) as exc:
            report["before_stockanalysis_drive_bar_age"] = {
                "status": f"the ledger could not be read: {exc}"}
    report["unreadable_lines"] = bb.torn_lines
    if not lines:
        report["conclusion"] = ("no serve lines recorded for these sessions: "
                                "nothing to conclude")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-dir", default=str(Path("~/.trading-bot").expanduser()))
    ap.add_argument("--sessions", type=int, default=1)
    ap.add_argument("--symbol", default="TSLA")
    ap.add_argument("--as-of", default=None,
                    help="an ISO timestamp with a zone; default now")
    ap.add_argument("--drive-window-min", type=float, default=DRIVE_WINDOW_MIN)
    ap.add_argument("--ledger", default=None,
                    help="path to the ledger, opened read-only")
    ap.add_argument("--output", default=None)
    args = ap.parse_args(argv)
    as_of = dt.datetime.now(dt.UTC) if args.as_of is None else _dt(args.as_of)
    if as_of is None:
        print("--as-of must be an ISO timestamp with a timezone", file=sys.stderr)
        return 2
    report = build_report(args.data_dir, as_of=as_of, sessions=args.sessions,
                          symbol=args.symbol, window_min=args.drive_window_min,
                          ledger=args.ledger)
    text = json.dumps(report, indent=2, default=str, sort_keys=False)
    print(text)
    if args.output:
        Path(args.output).write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
