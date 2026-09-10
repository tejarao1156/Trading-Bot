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
    snap = parse_cboe(payload, ingest_ts=now)
    parity = implied_spot(snap.quotes, snap.snapshot_ts,
                          reference=snap.spot) if snap.spot > 0 else None
    return {
        "cboe_file_ts": snap.snapshot_ts.isoformat(),
        # The vendor's own claim about when `current_price` was true, left in
        # Eastern because that is the zone it was published in and converting it
        # here would hide the thing being measured.
        "cboe_last_trade_time_et": (
            snap.underlying_last_ts.astimezone(ET).isoformat()
            if snap.underlying_last_ts else ""),
        # Unknown stays empty rather than becoming a zero: a zero underlying is
        # the single most expensive substitution available here.
        "cboe_current_price": ("" if snap.underlying_last is None
                               else f"{snap.underlying_last:.4f}"),
        "cboe_close": f"{payload.get('data', {}).get('close', '')}",
        "cboe_parity_spot": "" if parity is None else f"{parity:.4f}",
        "cboe_quotable": len(snap.quotable()),
    }


def _fetch_live(client, now: dt.datetime) -> dict:
    q = client.fetch("TSLA", now=now)
    if q is None:
        return {"live_last": "", "live_session": "", "live_stale": ""}
    return {"live_last": f"{q.last:.4f}", "live_session": q.session,
            "live_stale": int(q.is_stale)}


def collect(minutes: float, interval: float, out: Path) -> Path:
    client = StockAnalysisQuoteClient()
    out.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + minutes * 60.0
    n = 0
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        while time.monotonic() < deadline:
            now = dt.datetime.now(dt.UTC)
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


def report(path: Path) -> None:
    rows = _rows(path)
    paired = [r for r in rows
              if _f(r, "cboe_current_price") is not None
              and _f(r, "live_last") is not None]
    print(f"\n{len(rows)} rows, {len(paired)} with both a Cboe price and a live one")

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

    report(collect(args.minutes, args.interval, args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
