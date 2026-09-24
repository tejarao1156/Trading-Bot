#!/usr/bin/env python
"""Settle whether Cboe's ``data.current_price`` is a live stock price.

**Run this at the open. Until it has run, the answer below is unverified.**

Why it exists
-------------
`parse_cboe` now fills `ChainSnapshot.underlying_last` from Cboe's
`data.current_price`, and marks the snapshot `underlying_realtime=False` so that
nothing tries to correct a delayed mark towards it. That flag rests on three
measurements taken with the market **closed**, all of them on a single captured
file (`tests/fixtures/tsla_chain_20260903.json.gz`, 2026-09-03 09:48:11 ET):

  1. `data.last_trade_time` is 09:33:11 ET against a file `timestamp` of
     09:48:11 ET -- exactly 900s, the option book's own delay.
  2. That stamp is byte-identical to the newest of the 4,216 stamped contract
     `last_trade_time` values in the same file: one cutoff, no second clock.
  3. Put-call parity on the delayed book implies 372.8061 against a
     `current_price` of 372.805 -- $0.0011 apart, on a day the stock ranged
     $7.82.

Three agreeing static measurements are strong, and they are still not a
*tracking* measurement. Only a live session can show whether `current_price`
follows the tape in real time or fifteen minutes behind it. That is what this
does.

What it measures
----------------
Every ``--interval`` seconds it records, from one Cboe fetch and one independent
real-time quote:

  cboe_current_price   `data.current_price`
  cboe_last_trade_time `data.last_trade_time`, Eastern (this is the vendor's
                       own claim about when that price was true)
  cboe_file_ts         the file-level `timestamp`, UTC
  cboe_parity_spot     the spot the option book itself implies, which is dated
                       to the book's instant by construction and needs no clock
  live_last            an independent real-time print (stockanalysis.com, the
                       same source the bot already uses as its spot check)

Then it answers three questions:

  A. **Lag fit.** For each candidate lag L, the mean absolute error between
     `cboe_current_price` at time T and `live_last` at time T-L. If the minimum
     sits near L=900 the price is delayed; if it sits at L=0 it is live. This is
     the same method that fixed the option book's delay at 15 minutes.
  B. **Parity agreement.** |current_price - parity_spot|. Near zero means
     `current_price` describes the same instant as the delayed book.
  C. **Live agreement.** |current_price - live_last|. If A says delayed, this is
     just the size of the fifteen-minute move, and it is also the number the
     $0.75 spot-disagreement veto in `compute/freshmark.py` would see.

It refuses to conclude below 30 paired observations. That is this repository's
sample floor and it is not negotiable here: a lag fit on a quiet ten minutes
cannot distinguish 0s from 900s, because neither moves.

What it does not do
-------------------
Nothing is written to `~/.trading-bot`, nothing is decided, no source is
enabled or disabled. It prints a verdict and a CSV path.

Politeness and terms, checked 2026-09-10 01:16 ET
-------------------------------------------------
* ``https://cdn.cboe.com/robots.txt`` -> HTTP 403, an S3 ``AccessDenied`` body:
  the host publishes no robots.txt at all, so there is no directive to honour
  and none to claim permission from either.
* ``https://www.cboe.com/robots.txt`` -> ``User-Agent: *`` with
  ``Disallow: /book/`` and ``Disallow: /*market_statistics/volume_reports/``.
  The delayed-quotes path is not among them.
* The default interval matches the bot's own cycle, so a run adds no more load
  than the trading loop already does, and the feed's own content only changes
  every 900 seconds anyway.

Usage
-----
    .venv/bin/python scripts/probe_cboe_underlying.py --minutes 60
    .venv/bin/python scripts/probe_cboe_underlying.py --report /tmp/probe.csv

The second form re-reports an earlier run's CSV without fetching anything.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.parity import implied_spot
from tbot.data.chain import parse_cboe
from tbot.data.quote import StockAnalysisQuoteClient
from tbot.market_calendar import ET, session_for

CBOE_URL = "https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json"

SAMPLE_FLOOR = 30
"""Paired observations below which this refuses to conclude.

The standing rule -- nothing adapts below thirty observations, and a statistic
under the floor is reported as insufficient rather than as a finding.
"""

MIN_INTERVAL_S = 10.0
"""The shortest gap between polls. The feed's content changes every 900s and the
bot polls every 60s; nothing is learned by asking faster than this."""

NOT_REGULAR_TAPE = frozenset({"pre-market", "after-hours", "closed", "unknown", ""})
"""``live_session`` values that are not the regular tape, compared lower-cased.

The quote client reports the vendor's extended-session name (``es``) when one
exists and its market state (``ms``) otherwise. Measured against the live
endpoint at 17:01 ET on 2026-09-23: ``"ms":"closed","e":true,
"es":"After-hours"``; ``"Pre-market"`` and ``"closed"`` are recorded in
``tbot/data/quote.py``; ``"unknown"`` and empty are the client's own words for
no answer. The regular session's own label is deliberately *not* required:
this was written after the close and could not be read from the live endpoint,
and a guessed spelling that turned out wrong would have refused every real row
and left the probe unable ever to conclude. The exchange calendar check in
:func:`_live_is_regular_tape` is what places a row inside the session."""

FIELDS = ["wall_utc", "cboe_file_ts", "cboe_last_trade_time_et",
          "cboe_current_price", "cboe_close", "cboe_parity_spot",
          "cboe_quotable", "live_last", "live_session", "live_stale"]


def _fetch_cboe(now: dt.datetime) -> dict | None:
    """One Cboe payload, parsed. ``None`` on any failure -- a probe never raises."""
    try:
        # Descriptive, and contactless. The operator's email address is for
        # identifying the operator inside this project, not for putting in an
        # outbound header to a third party that never asked for it.
        req = urllib.request.Request(
            CBOE_URL, headers={"User-Agent": "tbot-probe/1.0 (read-only measurement)"})
        with urllib.request.urlopen(req, timeout=45) as r:
            raw = r.read()
    except Exception as exc:
        print(f"  cboe fetch failed: {type(exc).__name__}", file=sys.stderr)
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        print("  cboe payload was not JSON", file=sys.stderr)
        return None
    # Well-formed JSON is not a chain. A throttle body, ``{"data": null}`` or a
    # list raised KeyError/TypeError out of here, and ``collect`` calls this
    # unguarded, so one such 200 ended an hour-long in-session run before
    # ``report`` ran. The poll is skipped instead; the next one is a minute away.
    try:
        snap = parse_cboe(payload, ingest_ts=now)
        parity = implied_spot(snap.quotes, snap.snapshot_ts,
                              reference=snap.spot) if snap.spot > 0 else None
        return {
            "cboe_file_ts": snap.snapshot_ts.isoformat(),
            # The vendor's own claim about when `current_price` was true, left
            # in Eastern because that is the zone it was published in and
            # converting it here would hide the thing being measured.
            "cboe_last_trade_time_et": (
                snap.underlying_last_ts.astimezone(ET).isoformat()
                if snap.underlying_last_ts else ""),
            # Unknown stays empty rather than becoming a zero: a zero underlying
            # is the single most expensive substitution available here.
            "cboe_current_price": ("" if snap.underlying_last is None
                                   else f"{snap.underlying_last:.4f}"),
            "cboe_close": f"{payload.get('data', {}).get('close', '')}",
            "cboe_parity_spot": "" if parity is None else f"{parity:.4f}",
            "cboe_quotable": len(snap.quotable()),
        }
    except Exception as exc:
        print(f"  cboe payload was not a chain: {type(exc).__name__}",
              file=sys.stderr)
        return None


def _fetch_live(client, now: dt.datetime) -> dict:
    q = client.fetch("TSLA", now=now)
    if q is None:
        return {"live_last": "", "live_session": "", "live_stale": ""}
    return {"live_last": f"{q.last:.4f}", "live_session": q.session,
            "live_stale": int(q.is_stale)}


def collect(minutes: float, interval: float, out: Path, *,
            session_close: dt.datetime | None = None) -> Path:
    """Poll until ``minutes`` have passed or the regular session closes.

    ``main`` checks the session once, at start; ``--minutes 60`` begun at 15:30
    would otherwise poll until 16:30 and pair a frozen book with after-hours
    prints. ``interval`` is floored at :data:`MIN_INTERVAL_S` so that
    ``--interval 0`` cannot poll cdn.cboe.com in a tight loop.
    """
    interval = max(interval, MIN_INTERVAL_S)
    client = StockAnalysisQuoteClient()
    out.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + minutes * 60.0
    n = 0
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        while time.monotonic() < deadline:
            now = dt.datetime.now(dt.UTC)
            if session_close is not None and now >= session_close:
                close_et = session_close.astimezone(ET)
                print(f"  the regular session closed at {close_et:%H:%M} ET; "
                      f"stopping rather than pairing a frozen book with "
                      f"after-hours prints")
                break
            row = {"wall_utc": now.isoformat()}
            cboe = _fetch_cboe(now)
            if cboe is not None:
                row.update(cboe)
                row.update(_fetch_live(client, now))
                w.writerow(row)
                fh.flush()          # so a killed run still leaves usable data
                n += 1
                local = now.astimezone(ET).strftime("%H:%M:%S")
                print(f"  {local} ET  cboe={row.get('cboe_current_price') or '--':>9}"
                      f"  stamped={row.get('cboe_last_trade_time_et', '')[11:19] or '--'}"
                      f"  parity={row.get('cboe_parity_spot') or '--':>9}"
                      f"  live={row.get('live_last') or '--':>9}")
            time.sleep(interval)
    client.close()
    print(f"\n{n} observations -> {out}")
    return out


def _rows(path: Path) -> list[dict]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def _f(row: dict, key: str) -> float | None:
    v = row.get(key)
    if v in (None, ""):
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _live_is_regular_tape(row: dict) -> bool:
    """Whether the row's live print is a fresh regular-session trade.

    Three conditions, all required. ``live_stale`` must be ``"0"``: stale and
    unknown are both refused. ``live_session`` must not name an extended
    session, a closed market or no answer at all (:data:`NOT_REGULAR_TAPE`):
    a vendor still flagging pre-market at 09:31 serves its pre-market print as
    ``last``. And the wall clock must sit inside that day's regular session by
    the exchange calendar, which covers a vendor slow to flip its label at the
    close and a run left polling past it.
    """
    if str(row.get("live_stale", "")) != "0":
        return False
    if str(row.get("live_session") or "").strip().lower() in NOT_REGULAR_TAPE:
        return False
    try:
        wall = dt.datetime.fromisoformat(row.get("wall_utc") or "")
    except ValueError:
        return False
    if wall.tzinfo is None:          # a naive stamp has no session to sit in
        return False
    session = session_for(wall.astimezone(ET).date())
    return session is not None and session.contains(wall)


def report(path: Path) -> None:
    rows = _rows(path)
    priced = [r for r in rows
              if _f(r, "cboe_current_price") is not None
              and _f(r, "live_last") is not None]
    # Only the regular tape is paired. A stale print, an extended-session print
    # or one taken after the close is a price nothing current stands behind,
    # and pairing it with Cboe's frozen current_price biases the lag fit.
    paired = [r for r in priced if _live_is_regular_tape(r)]
    print(f"\n{len(rows)} rows, {len(paired)} with both a Cboe price and a live one")
    if len(priced) > len(paired):
        print(f"  {len(priced) - len(paired)} more excluded: the live print was "
              f"stale, from an extended session, or outside the regular session")

    if len(paired) < SAMPLE_FLOOR:
        print(f"\nINSUFFICIENT: {len(paired)} paired observations against a floor "
              f"of {SAMPLE_FLOOR}. No verdict. Refusing to conclude is the "
              f"correct outcome at this sample size.")
        return

    # ---- the vendor's own claim, which costs nothing to read ----------------
    gaps = []
    for r in paired:
        stamped, file_ts = r.get("cboe_last_trade_time_et"), r.get("cboe_file_ts")
        if stamped and file_ts:
            gaps.append((dt.datetime.fromisoformat(file_ts)
                         - dt.datetime.fromisoformat(stamped)).total_seconds())
    if gaps:
        gaps.sort()
        print("\nA0. Cboe's own claim: file timestamp minus last_trade_time")
        print(f"    median {gaps[len(gaps) // 2]:.0f}s   min {gaps[0]:.0f}s   "
              f"max {gaps[-1]:.0f}s   (n={len(gaps)})")

    # ---- A. lag fit ---------------------------------------------------------
    stamps = [dt.datetime.fromisoformat(r["wall_utc"]) for r in paired]
    cboe = [_f(r, "cboe_current_price") for r in paired]
    live = [_f(r, "live_last") for r in paired]
    span = (stamps[-1] - stamps[0]).total_seconds()
    moved = max(live) - min(live)
    print(f"\nA. Lag fit over {span / 60:.0f} minutes; the live price moved "
          f"${moved:.2f} across the window.")
    if moved < 0.50:
        print("   The tape barely moved, so no lag can be distinguished from any "
              "other. Re-run on a session with some range before believing A.")

    def mae_at(lag_s: float) -> tuple[float, int]:
        errs = []
        for i, t in enumerate(stamps):
            target = t - dt.timedelta(seconds=lag_s)
            # nearest live observation to (T - lag), within half an interval
            j = min(range(len(stamps)), key=lambda k: abs((stamps[k] - target)
                                                          .total_seconds()))
            if abs((stamps[j] - target).total_seconds()) <= 90:
                errs.append(abs(cboe[i] - live[j]))
        return (sum(errs) / len(errs) if errs else float("inf")), len(errs)

    grid = [0, 60, 120, 300, 600, 780, 840, 900, 960, 1020, 1200, 1500, 1800]
    scored = [(lag, *mae_at(lag)) for lag in grid]
    for lag, mae, n in scored:
        if n:
            print(f"   lag {lag:>5}s   MAE ${mae:6.3f}   n={n}")
    usable = [s for s in scored if s[2] >= SAMPLE_FLOOR]
    best = min(usable, key=lambda s: s[1]) if usable else None

    # ---- B. parity agreement ------------------------------------------------
    par = [abs(_f(r, "cboe_current_price") - _f(r, "cboe_parity_spot"))
           for r in paired if _f(r, "cboe_parity_spot") is not None]
    if par:
        par.sort()
        print(f"\nB. |current_price - the book's own parity spot|: median "
              f"${par[len(par) // 2]:.4f}, p90 ${par[int(len(par) * 0.9)]:.4f} "
              f"(n={len(par)})")

    # ---- C. live agreement / what the veto would see ------------------------
    dis = sorted(abs(c - lv) for c, lv in zip(cboe, live, strict=True))
    over = sum(1 for d in dis if d > 0.75)
    print(f"\nC. |current_price - the independent live print|: median "
          f"${dis[len(dis) // 2]:.4f}, p90 ${dis[int(len(dis) * 0.9)]:.4f}")
    print(f"   {over} of {len(dis)} ({over / len(dis) * 100:.0f}%) exceed the "
          f"$0.75 spot-disagreement veto in compute/freshmark.py")

    # ---- verdict ------------------------------------------------------------
    print("\nVERDICT")
    if best is None:
        print("  INSUFFICIENT: no lag had enough paired points to score.")
        return
    lag, mae, n = best
    print(f"  best-fitting lag {lag}s (MAE ${mae:.3f}, n={n})")
    if moved < 0.50:
        print("  INSUFFICIENT: the underlying did not move enough for the fit "
              "to mean anything.")
    elif lag <= 120:
        print("  Cboe's current_price tracks the tape: it looks REAL-TIME.")
        print("  This CONTRADICTS the three static measurements in chain.py. Do "
              "not flip underlying_realtime on one run -- reconcile the "
              "contradiction first, and record it either way.")
    elif 600 <= lag <= 1200:
        print("  Cboe's current_price is DELAYED by about fifteen minutes, the "
              "same as its option book.")
        print("  underlying_realtime=False in parse_cboe is confirmed; a Cboe "
              "cycle cannot support the mark correction and correctly says so.")
    else:
        print(f"  Neither: the fit lands at {lag}s. Record it and investigate "
              f"rather than acting on it.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--minutes", type=float, default=60.0)
    ap.add_argument("--interval", type=float, default=60.0,
                    help="seconds between polls; the bot's own cycle by default")
    ap.add_argument("--out", type=Path,
                    default=Path("/tmp/cboe_underlying_probe.csv"))
    ap.add_argument("--report", type=Path, default=None,
                    help="re-report an existing CSV and fetch nothing")
    args = ap.parse_args()

    if args.report is not None:
        report(args.report)
        return 0

    now = dt.datetime.now(ET)
    session = session_for(now.date())
    if session is None:
        print("The exchange is closed today. This probe measures tracking "
              "against a live tape and has nothing to measure.")
        return 1
    if not (session.open <= now < session.close):
        print(f"Outside the regular session ({session.open:%H:%M}-"
              f"{session.close:%H:%M} ET). The book is frozen and the delay "
              f"cannot be distinguished from the close. Run this after the open.")
        return 1

    report(collect(args.minutes, args.interval, args.out,
                   session_close=session.close))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
