#!/usr/bin/env python
"""Predict and score everything the opening drive has already traded.

Offline research, never part of the trading loop -- nothing this script
imports is reached from ``tbot.app`` or from any cycle, and this script places
no order, changes no risk limit and writes nothing to the live bot's database
(the real ledger is opened read-only; see
``tbot.learning.backfill.read_only_connect``).

Two backfills, kept in one comparable schema and never blended into one
number -- see ``tbot/learning/backfill.py`` for exactly what each one is and
the approximation Part B states about daily bars having no 09:46-09:58 ET
resolution:

  A. REPLAY THE REAL LEDGER. The handful of real fills this bot has actually
     made, reconstructed from ``tbot.sqlite3`` and labelled ``recorded`` --
     real fills, never a model.
  B. REPLAY THE DRIVE'S FIXED RULE AGAINST ~10 YEARS OF DAILY BARS. One
     pre-specified, unchanged rule -- not a hunt across many -- scored with
     Black-Scholes repricing at a stated, ASSUMED constant volatility, and
     labelled ``MODEL-REPRICED, ASSUMED IV`` throughout.

Neither is handed to ``tbot.learning.evidence.admits``. Part A is far below
the 30-observation floor and is reported as insufficient. Part B's direction is
read off the same close it exits at (see ``tbot/learning/backfill.py``), so it
has no direction verdict to give: it used to print "evidence gate verdict:
ADMITTED" off that look-ahead, including on a pure random walk, and now prints
why there is none. Its payoff-shape numbers are still printed.

Usage::

    python scripts/backfill_opening_drive.py
    python scripts/backfill_opening_drive.py --db ~/.trading-bot/tbot.sqlite3 --range 10Y
    python scripts/backfill_opening_drive.py --no-real-ledger   # Part B only, no local DB read
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx

from tbot.config import DEFAULTS
from tbot.data.fetch import BOT_USER_AGENT
from tbot.learning import backfill as bf
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.shadow_learning.compute.opening_drive import OPENING_DRIVE_CONFIDENCE

_SA_URL = "https://stockanalysis.com/api/symbol/s/{symbol}/history"
_UA = BOT_USER_AGENT


def _fetch_daily_bars(symbol: str, range_: str) -> list[bf.DailyBar]:
    """Ask stockanalysis.com directly for open+close, not just closes.

    ``tbot.data.bars.StockAnalysisBarClient.closes()`` throws the open away,
    and Part B needs both. Same host, same endpoint, same terms position as
    that client (``stockanalysis.com/robots.txt`` disallows only ``/e/`` and
    ``/p/``, verified 2026-09-04; this uses ``/api/``) -- duplicated here
    rather than adding an ``ohlc()`` method to a client built for something
    narrower, since this is the only caller of the open field in the tree.
    """
    with httpx.Client(timeout=25.0, follow_redirects=True,
                      headers={"User-Agent": _UA}) as client:
        resp = client.get(_SA_URL.format(symbol=symbol),
                          params={"range": range_, "period": "Day"})
        resp.raise_for_status()
        body = resp.json() or {}
        if not isinstance(body, dict):
            raise ValueError(
                f"expected a JSON object from {_SA_URL!r}, got {type(body).__name__}")
        rows = body.get("data") or []
    return bf.daily_bars_from_rows(rows)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:+.2%}"


def _fmt_pnl_stats(pcts: list[float]) -> str:
    if not pcts:
        return "n/a (no resolved trades)"
    mean = statistics.fmean(pcts)
    median = statistics.median(pcts)
    return f"mean {mean:+.1%}, median {median:+.1%}"


def _report_part_a(trades: list) -> None:
    """Report the real-ledger round trips **one venue at a time**.

    A simulator round trip is a real ledger row at the simulator's modelled
    fill prices; a Webull one is the venue's own. Pooling them into one win
    rate blends tiers (CLAUDE.md 5), so each venue gets its own line and its
    own count, and the venue is printed on every trade.
    """
    print("=" * 78)
    print("PART 2a -- REAL LEDGER REPLAY  (provenance: recorded, per venue)")
    print("=" * 78)
    resolved = [t for t in trades if t.resolved]
    open_ = [t for t in trades if not t.resolved]
    print(f"round trips found: {len(trades)}  "
         f"(resolved {len(resolved)}, still open {len(open_)})")
    for t in trades:
        state = "OPEN" if not t.resolved else ("WIN" if t.win else "LOSS")
        pnl = "" if t.pnl_dollars is None else f"  P&L ${t.pnl_dollars:+.2f} ({_pct(t.pnl_pct)})"
        drive = "" if t.drive_direction is None else (
            f"  drive={t.drive_direction} move={_pct(t.drive_move)} "
            f"open={t.drive_session_open}")
        print(f"  {t.entry_at:%Y-%m-%d %H:%M} [{t.venue}] {t.occ_symbol} x{t.quantity} "
             f"{state}{pnl}{drive}")
    if not resolved:
        print("evidence gate: INSUFFICIENT -- no resolved real trades yet")
        return
    for venue in sorted({str(t.venue) for t in resolved}):
        mine = [t for t in resolved if str(t.venue) == venue]
        n = len(mine)
        wins = sum(1 for t in mine if t.win)
        label = " (simulator fill prices, a model)" if venue == "simulator" else ""
        floor = (f"  INSUFFICIENT: n={n} is below the {MIN_INDEPENDENT}-observation "
                 f"floor" if n < MIN_INDEPENDENT else "")
        print(f"win rate [{venue}]{label}: {wins}/{n} = {wins / n:.1%}  "
             f"({_fmt_pnl_stats([t.pnl_pct for t in mine if t.pnl_pct is not None])})"
             f"{floor}")
    print("Below the floor (CLAUDE.md, tbot.learning.evidence.MIN_INDEPENDENT) a "
         "rate is reported as insufficient, not as a finding, and venues are "
         "never pooled.")


def _report_part_b(trades: list, claim, detail: dict, *,
                   threshold: float = DEFAULTS["opening_drive_move_threshold"]) -> None:
    print()
    print("=" * 78)
    print("PART 2b -- 10-YEAR DAILY-BAR REPLAY  (provenance: "
         f"{bf.MODELED})")
    print("=" * 78)
    print(f"sessions replayed: {detail['total_days']}")
    print(f"sessions the +/-{threshold:.2%} threshold fired on: {detail['n']} "
         f"({detail['n'] / max(detail['total_days'], 1):.1%})")
    print(f"independent n (non-overlapping -- entry and exit never cross a "
         f"day, see module docstring): {detail['independent_n']}")
    print(f"fired-sample win rate (drift-removed): {detail['wins']}/{detail['n']} "
         f"= {detail['wins'] / max(detail['n'], 1):.1%}")
    base_rate = detail.get("base_rate")
    base_rate_str = "n/a" if base_rate is None else f"{base_rate:.1%}"
    print(f"base rate (SAME BS replay, unconditioned, every day): "
         f"{base_rate_str}")
    if detail.get("break_even") is not None:
        print(f"break-even hit rate (fired sample's own win/loss economics, "
             f"${bf.ASSUMED_FRICTION_USD:.0f} assumed round-trip friction): "
             f"{detail['break_even']:.1%}")
    else:
        print(f"break-even hit rate: could not be computed "
             f"({detail.get('refused_reason')})")
    fired_pcts = [t.pnl_pct for t in trades if t.fires]
    print(f"fired-sample P&L: {_fmt_pnl_stats(fired_pcts)}")
    print("(mean %% P&L on a short-dated, out-of-the-money long option is "
         "structurally skewed -- loss is bounded near -100% of the premium "
         "paid, a win that moves the contract in the money is not bounded the "
         "same way -- so the mean is pulled well above the median here and "
         "neither should be read as a typical outcome on its own.)")
    print(f"ASSUMED constant IV: {bf.ASSUMED_IV:.0%}  |  DTE: {bf.DTE_ASSUMED}  "
         f"|  target |delta|: {bf.TARGET_ABS_DELTA:.2f}")
    print("IV limitation: a single constant across every session. NOT "
         "adjusted for earnings or macro days -- no cheap, reliable source of "
         "10 years of TSLA event dates was used here, so this is a stated "
         "limitation rather than a silent one. See the module docstring.")
    print()
    # `claim_from_drive_replay` never returns a Claim (its direction is read
    # off the outcome), so there is no verdict to print -- only the reason.
    print("evidence gate: NO VERDICT --", detail.get("refused_reason"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbol", default="TSLA")
    ap.add_argument("--range", default="10Y", help="StockAnalysis range, e.g. 10Y")
    ap.add_argument("--db", default=os.path.join(
        os.path.expanduser("~"), ".trading-bot", "tbot.sqlite3"),
        help="Path to the LIVE bot's sqlite ledger. Opened READ-ONLY.")
    ap.add_argument("--no-real-ledger", action="store_true",
                    help="Skip Part 2a; do not touch the live database at all.")
    ap.add_argument("--threshold", type=float,
                    default=DEFAULTS["opening_drive_move_threshold"],
                    help="Same as opening_drive_move_threshold in config.py")
    args = ap.parse_args(argv)

    print(f"opening drive confidence recorded on a real entry: "
         f"{OPENING_DRIVE_CONFIDENCE:.2f} (unrelated to any number below; "
         f"included so a reader can cross-check this script against the "
         f"live module it replays)")
    print()

    try:
        bars = _fetch_daily_bars(args.symbol, args.range)
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        # Part 2a reads only the local ledger and needs no network -- a
        # fetch failure here must degrade Part 2b, never crash before Part
        # 2a's replay (below) has run.
        print(f"could not fetch daily bars ({type(exc).__name__}: {exc}); "
             "Part 2b cannot run", file=sys.stderr)
        bars = []

    if not bars:
        b_trades, claim, detail = [], None, {
            "n": 0, "independent_n": 0, "wins": 0, "base_rate": None,
            "break_even": None, "total_days": 0,
            "refused_reason": "no bars fetched",
        }
    else:
        b_trades = bf.replay_drive_history(bars, threshold=args.threshold)
        claim, detail = bf.claim_from_drive_replay(b_trades)

    if not args.no_real_ledger and os.path.exists(args.db):
        conn = bf.read_only_connect(args.db)
        try:
            a_trades = bf.replay_real_ledger(conn)
        finally:
            conn.close()
        _report_part_a(a_trades)
        base_rate = detail.get("base_rate")
        break_even = detail.get("break_even")
        if base_rate is None or break_even is None:
            # Unmeasured is not a coin flip: gating the real ledger against
            # an invented base_rate=0.5 / break_even=0.5 would fabricate the
            # comparison Part 2b was supposed to supply.
            print("evidence gate (real ledger): SKIPPED -- Part 2b measured "
                 "no base rate or no break-even to gate against "
                 f"({detail.get('refused_reason') or 'not fetched'})")
        else:
            # The simulator's modelled fill prices are not the venue's record.
            real_claim = bf.claim_from_real_ledger(
                [t for t in a_trades if t.venue != "simulator"],
                base_rate=base_rate, break_even=break_even)
            if real_claim is None:
                print("evidence gate (real ledger): INSUFFICIENT -- 0 resolved "
                     "real trades")
            else:
                print(f"[if the real ledger ever reaches n>=30: gate would read "
                     f"n={real_claim.n}]")
    else:
        print("Part 2a skipped (--no-real-ledger or no local ledger found)")

    _report_part_b(b_trades, claim, detail, threshold=args.threshold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
