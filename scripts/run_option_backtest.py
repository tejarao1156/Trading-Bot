#!/usr/bin/env python
"""Run the modelled option backtest on recorded daily bars.

**Why this exists.** :func:`tbot.research.option_backtest.run_backtest` and
:func:`~tbot.research.option_backtest.sweep` were built and covered by tests
(``tests/test_option_backtest.py``) but had no caller outside those tests --
exactly the "built, tested and never called is not a feature" gap CLAUDE.md
warns about, flagged as finding 27 in the 2026-09-22 blind audit. This script
is that caller: a real, if manual, entry point that runs the engine on real
daily bars and prints a report, so the fixes made to it (the live cost gate,
next-open exits, expiry settlement, the sample floor, sweep de-duplication)
are exercised outside a fixture.

**What this does not do.** It does not fetch data itself. The daily bars have
to be supplied as a local JSON file, one object per session, each carrying the
keys :func:`tbot.research.option_backtest.load_history` already documents --
``t`` (ISO date), ``o``, ``h``, ``l``, ``c`` -- oldest or newest first, either
order (the loader sorts). This keeps the script's own footprint to reading a
file and running a pure computation: no network call, so it carries no terms-
of-service question of its own, and no cached vendor payload's shape has to be
guessed at and kept in sync from here.

The **known bias table in the module's own docstring still applies in full**:
option prices here are modelled, not recorded, and every trade this prints
carries ``provenance="modelled"`` for exactly that reason. A positive result
here is a reason to keep measuring, never a reason to trade.

    python scripts/run_option_backtest.py --history tsla_daily.json
    python scripts/run_option_backtest.py --history tsla_daily.json --sweep
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research.option_backtest import load_history, run_backtest, sweep


def _report_backtest(res, *, label: str) -> None:
    print(f"\n{label}: {res.sessions} sessions, {res.signals} signals, "
          f"{len(res.trades)} trades")
    print(f"  skipped: unaffordable={res.skipped_unaffordable} "
          f"cost_gate={res.skipped_cost_gate}")
    for note in res.notes[:5]:
        print(f"  note: {note}")
    if len(res.notes) > 5:
        print(f"  ... and {len(res.notes) - 5} more notes")
    for path, row in res.by_path().items():
        print(f"  by_path[{path!r}] = {row}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", required=True, metavar="JSON_FILE",
                    help="local daily-bar history: a JSON list of "
                         "{t,o,h,l,c} objects (see load_history)")
    ap.add_argument("--sweep", action="store_true",
                    help="also run a target_dte sweep, corrected for testing "
                         "a family of variants (Sidak)")
    ap.add_argument("--target-dte", type=int, default=30)
    ap.add_argument("--target-gain", type=float, default=0.50)
    ap.add_argument("--max-cost-share", type=float, default=0.10,
                    help="the live R6 cost gate; 0.10 is what the bot enforces")
    ap.add_argument("--budget", type=float, default=400.0)
    args = ap.parse_args(argv)

    history_path = Path(args.history)
    if not history_path.is_file():
        print(f"no such file: {history_path}", file=sys.stderr)
        return 1
    try:
        rows = json.loads(history_path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        print(f"could not read {history_path}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(rows, list) or not rows:
        print(f"{history_path} must contain a non-empty JSON list of daily "
              f"bars", file=sys.stderr)
        return 1

    bars = load_history(rows)
    print(f"loaded {len(bars)} daily bars from {history_path} "
          f"({bars[0].d} to {bars[-1].d})")
    print("PROVENANCE: modelled option prices over real underlying history -- "
          "see tbot.research.option_backtest's module docstring for the full "
          "bias table before reading any number below as a finding.")

    res = run_backtest(
        bars, budget=args.budget, target_dte=args.target_dte,
        target_gain=args.target_gain, max_cost_share=args.max_cost_share,
    )
    _report_backtest(res, label="single run (live cost gate, allow_overlap=False)")

    if args.sweep:
        variants = [dict(target_dte=d) for d in range(10, 46, 5)]
        out = sweep(bars, variants)
        print(f"\nsweep: {out['tested']} variants, corrected_alpha="
              f"{out['corrected_alpha']}")
        for row in out["variants"]:
            print(f"  {row}")
        print(f"  pooled: {out['pooled']}")

    if not res.trades and not args.sweep:
        print("\nzero trades at these parameters is a real and reportable "
              "result, not an error -- see skipped_cost_gate above.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
