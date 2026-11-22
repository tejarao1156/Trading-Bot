#!/usr/bin/env python
"""The paired reader of the opening-drive shadow arms (22 Nov 2026): ONE command, any time, read only.

    ./.venv/bin/python scripts/od_arms_report.py                       # the loop database in the data folder
    ./.venv/bin/python scripts/od_arms_report.py --db PATH             # another rule_loop.sqlite3
    ./.venv/bin/python scripts/od_arms_report.py --rules-root DIR      # also compare the arms' and the control's freeze

It opens the nightly loop's database ``mode=ro`` (``query_only``) and prints the pre-registered reading of each arm against
``opening_drive@base`` (``docs/research/opening-drive-arms-preregistration-2026-11-22.md``): paired judged sessions, the mean
difference, the loop's own studentised bootstrap-t p, Holm over the family fixed at the commit, the five-part pass rule, the kill
rules. Under 30 paired sessions it prints a count and the word insufficient, nothing else. **It writes no file, no row and no
setting; it prints to standard output.** It is not installed, scheduled or called by the bot. The logic and the tests live in
``tbot.research.od_arms``; this file is the command.

**Exit codes.** 0 the text was printed (including "no loop database"); 2 a usage error.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research import od_arms

EXIT_OK = 0
EXIT_ERROR = 2


def _data_dir() -> Path:
    return Path(os.environ.get("TBOT_DATA_DIR") or Path.home() / ".trading-bot")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", default=None, metavar="FILE",
                        help="the loop database (default: <data dir>/rule_loop.sqlite3)")
    parser.add_argument("--arm", action="append", default=[], metavar="RULE_ID",
                        help="an arm to read (repeatable; default: the pre-registered family)")
    parser.add_argument("--control", default=od_arms.CONTROL_ID, metavar="RULE_ID")
    parser.add_argument("--rules-root", default=None, metavar="DIR",
                        help="the rule registry, read only, to say whether each arm and the control share one freeze")
    args = parser.parse_args(argv)
    db = Path(args.db) if args.db else _data_dir() / "rule_loop.sqlite3"
    arms = tuple(args.arm) or od_arms.ARM_IDS
    print("\n".join(od_arms.report_lines(db, arms, args.control)))
    if args.rules_root:
        for arm in arms:
            said = od_arms.freeze_difference(args.rules_root, arm, args.control)
            print(f"{arm}: " + ("registered under the same freeze as the control." if said is None else said))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
