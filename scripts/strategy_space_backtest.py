#!/usr/bin/env python
"""Backtest the 18 strategy-space signals on the data this repository owns (STRATEGY-SPACE, section 14.2).

    python scripts/strategy_space_backtest.py --data-dir ~/.trading-bot --float-in-force 5000
    python scripts/strategy_space_backtest.py --data-dir DIR --out PATH --declared-capital

Read-only: it opens the daily file, the Databento tape, the recorded option books and the Webull bar
files under ``--data-dir`` and writes NOTHING there; ``--out`` inside ``--data-dir`` is refused before
anything is read. The default output is ``src/tbot/shadow_learning/strategy_space/evidence/backtest.json`` (committed),
written atomically. No network, no model, no order, no ledger.

Two tiers, never pooled: basis points on TSLA's price (the underlying tier, the full history) and dollars
per contract on the recorded ``webull_chain`` book (the option tier, the recorded window). The friction
hurdle is MEASURED from that book; if it cannot be, this fails with the reason and writes nothing, rather
than using a typed number. How to read the output: ``docs/strategy-space-backtest.md``.

**You must say what the per-contract budget is sized from**, because the hurdle depends on it: the live
selector sizes from the FLOAT IN FORCE (``--float-in-force 5000``: $1,500 a contract on the paper defaults,
since FRIDAY-MODE), and the pre-FRIDAY-MODE budget is the declared capital alone (``--declared-capital``:
$400). There is no default. The file records the choice (``hurdle.budget_dollars``, ``hurdle.float_in_force``,
``hurdle.budget_basis``) and the last line printed repeats it.

Exit codes: 0 written; 2 refused (a path that must not be used, or a usage error); 3 the data cannot be
used (the reason is printed and nothing is written).
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from tbot.shadow_learning.strategy_space import backtest as bt  # noqa: E402

DEFAULT_OUT = REPO / "src" / "tbot" / "shadow_learning" / "strategy_space" / "evidence" / "backtest.json"
REFUSED_EXIT = 2
UNUSABLE_EXIT = 3


def _dollars(text: str) -> float:
    """A positive, finite dollar amount. ``nan``, ``inf``, zero and a negative are usage errors."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a positive, finite dollar amount")
    return value


def main(argv: list[str] | None = None, *, library: bt.SignalLibrary | None = None,
         expected_splits: tuple[float, ...] = bt.SPLIT_RATIOS) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", required=True, help="the bot's data directory, opened read-only")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="where to write backtest.json (default: %(default)s)")
    budget = ap.add_mutually_exclusive_group(required=True)
    budget.add_argument("--float-in-force", type=_dollars, metavar="DOLLARS",
                        help="size the per-contract budget from this float, as the live selector does since "
                             "FRIDAY-MODE (paper: 5000, which is $1,500 a contract)")
    budget.add_argument("--declared-capital", action="store_true",
                        help="size it from the declared capital alone ($400 a contract on the paper "
                             "defaults): the pre-FRIDAY-MODE budget, to reproduce an older run")
    args = ap.parse_args(argv)
    data_dir, out = Path(args.data_dir), Path(args.out)
    if not data_dir.is_dir():
        print(f"REFUSED: --data-dir {data_dir} is not a directory", file=sys.stderr)
        return REFUSED_EXIT
    if bt.is_under(out, data_dir):
        print(f"REFUSED: --out {out} is inside --data-dir {data_dir}; this tool never writes there",
              file=sys.stderr)
        return REFUSED_EXIT
    started = time.monotonic()

    def say(message: str) -> None:
        print(f"[{time.monotonic() - started:7.1f}s] {message}", flush=True)

    try:
        data = bt.load_data(data_dir, float_in_force=args.float_in_force,
                            expected_splits=expected_splits, progress=say)
        payload = bt.run(data, library=library, progress=say)
    except bt.BacktestError as exc:
        print(f"BACKTEST FAILED: {exc}", file=sys.stderr)
        return UNUSABLE_EXIT
    bt.write_atomically(out, payload)
    for line in bt.summary_lines(payload):
        print(line)
    for line in bt.warnings_of(payload):
        print(line, file=sys.stderr)
    hurdle = payload["hurdle"]
    print(f"hurdle {hurdle['bp']} bp over {hurdle['n']} picks, {hurdle['window_first']} to "
          f"{hurdle['window_last']}; per-contract budget ${hurdle['budget_dollars']:,.0f} "
          f"({hurdle['budget_basis']})")
    say(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
