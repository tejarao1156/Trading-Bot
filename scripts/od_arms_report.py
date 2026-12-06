#!/usr/bin/env python
"""The paired reader of the opening-drive shadow arms (22 Nov 2026): ONE command, any time, read only.

    ./.venv/bin/python scripts/od_arms_report.py                       # the loop database in ~/.trading-bot
    ./.venv/bin/python scripts/od_arms_report.py --db PATH             # another rule_loop.sqlite3
    ./.venv/bin/python scripts/od_arms_report.py --rules-root DIR      # another registry (default ~/.trading-bot/rules)

It opens the nightly loop's database ``mode=ro`` (``query_only``) and prints the pre-registered reading of each arm against
``opening_drive@base`` (``docs/research/opening-drive-arms-preregistration-2026-11-22.md``): the version and the rule hash it read
and whether they are the pre-registered ones (a mismatch is REFUSED), the freeze check of the registry (on by default: with no
registry every label says UNCHECKED FREEZE), the one-field check of the registered files and of the files in the repository, the
paired judged sessions, and, at exactly two looks (the 30th and the 60th paired session), the loop's own studentised bootstrap-t p,
Holm over the family, the five-part pass rule and the kill rules. Under 30 paired sessions it prints a count and the word
insufficient, nothing else. **It writes no file, no row and no setting; it prints to standard output.** It is not installed,
scheduled or called by the bot. The logic and the tests live in ``tbot.research.od_arms``; this file is the command.

The default folder is ``~/.trading-bot``, as ``scripts/rule_loop.py`` has it (``TBOT_DATA_DIR`` is not read).

**Exit codes.** 0 the text was printed (including "no loop database"); 2 a usage error.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research import od_arms
from tbot.shadow_learning.rules import store

EXIT_OK = 0
EXIT_ERROR = 2
ROOT = Path(__file__).resolve().parents[1]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", default=None, metavar="FILE",
                        help="the loop database (default: ~/.trading-bot/rule_loop.sqlite3)")
    parser.add_argument("--arm", action="append", default=[], metavar="RULE_ID",
                        help="an arm to read (repeatable; default: the pre-registered family)")
    parser.add_argument("--control", default=od_arms.CONTROL_ID, metavar="RULE_ID")
    parser.add_argument("--rules-root", default=str(store.default_rules_root()), metavar="DIR",
                        help="the rule registry, read only (default: ~/.trading-bot/rules)")
    args = parser.parse_args(argv)
    db = Path(args.db) if args.db else Path.home() / ".trading-bot" / "rule_loop.sqlite3"
    arms = tuple(args.arm) or od_arms.ARM_IDS
    print("\n".join(od_arms.report_lines(db, arms, args.control, rules_root=args.rules_root, repo_root=ROOT)))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
