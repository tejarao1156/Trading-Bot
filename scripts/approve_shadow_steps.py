#!/usr/bin/env python
"""His approval of the day's list of proposed shadow steps (DR-LEARN fix round 1, SHOULD-FIX-0). The operator's command: no agent runs it.

    ./.venv/bin/python scripts/approve_shadow_steps.py <change id> [<change id> ...] --words "<his words, verbatim>"

His words, Sun 22 Nov 2026, 23:40:52 ET: "dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go
ahead". **Reading, said plainly:** the daily review only PROPOSES (each step is a `setting` row of the change ledger in the state
`proposed`); the session shows him the day's list and stops; nothing is applied before his go-ahead for that list. This command is that
go-ahead, written down: it appends one approval (a `note` event that says ``approved``, with his words verbatim and the day of the list) to
each change id he names. `scripts/apply_shadow_step.py` refuses a `proposed` row that has no approval.

**It needs his terminal** (the pattern of `scripts/rule_loop.py approve --words`): it refuses when standard input is not a terminal, prints
the list, and he types the day of the list (``YYYY-MM-DD``) to confirm. A session must not type it for him: the check records his words
and does not lock (a session under a pseudo-terminal would pass it; VERIFY-1 of DR-LEARN, note N1). It refuses, with nothing written:
no words; a change id that is not in the ledger; a row that is not a `setting` row still `proposed`; ids of more than one day (one day's list
at a time); a confirmation that is not the day. It approves; it applies nothing and writes no setting.

Exit codes: 0 approved; 2 usage or no such change; 3 refused.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import load_config
from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET
from tbot.ops import change_ledger as ledger

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REFUSED = 3
HIS_RULE = ("his words, Sun 22 Nov 2026, 23:40:52 ET: \"dont make any changes doreclty tell me what changes you are planning to make once "
            "i apoiorve go ahead\"")


def _default_data_dir() -> Path:
    return Path(str(load_config()["data_dir"])).expanduser()


def approve(change_ids: Sequence[str], words: str, data_dir: Path, *, clock: dt.datetime, isatty: Callable[[], bool],
            ask: Callable[[str], str]) -> int:
    if not isatty():
        print("REFUSED: approval is the operator's: it needs his terminal. He runs this command from a terminal and types the day of "
              f"the list to confirm ({HIS_RULE}). Nothing was written.")
        return EXIT_REFUSED
    if not words or not words.strip():
        print("REFUSED: --words must hold his words, verbatim: an approval with no words of his is not an approval. Nothing was written.")
        return EXIT_USAGE
    read = door.read_ledger(data_dir)
    rows = []
    for cid in dict.fromkeys(change_ids):
        row = read.by_id.get(cid)
        if row is None:
            print(f"no change {cid!r} in {door.ledger_path(data_dir)}: nothing was written.")
            return EXIT_USAGE
        if row.kind != "setting" or row.state != "proposed":
            print(f"REFUSED: {cid} is a {row.kind!r} row in the state {row.state!r}: only a proposed `setting` row of the daily review is "
                  "approved here. Nothing was written.")
            return EXIT_REFUSED
        rows.append(row)
    days = sorted({row.day for row in rows})
    if len(days) != 1:
        print(f"REFUSED: the ids belong to {len(days)} days ({', '.join(days)}): one day's list at a time. Nothing was written.")
        return EXIT_REFUSED
    day = days[0]
    print(f"The proposed shadow steps of {day} ({len(rows)}):")
    for row in rows:
        print(f"  {row.change_id}: {row.key} {row.old!r} -> {row.new!r} ({row.intent}); {row.reason[:200]}")
    answer = ask(f"Approve these {len(rows)} step(s)? Type the day of the list ({day}) to confirm: ")
    if answer.strip() != day:
        print("REFUSED: the confirmation was not the day of the list. Nothing was written.")
        return EXIT_REFUSED
    for row in rows:
        ledger.append_approval(data_dir, row.change_id, clock, words=words, list_day=day)
    print(f"APPROVED {len(rows)} step(s) of {day}; his words are stored verbatim on each row. Nothing was applied: each step is applied by "
          "`scripts/apply_shadow_step.py <change id>` (dry run first), which now accepts it.")
    return EXIT_OK


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None, isatty: Callable[[], bool] | None = None,
         ask: Callable[[str], str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="His approval of the day's list of proposed shadow steps (his terminal only).")
    parser.add_argument("change_ids", nargs="+", help="the change ids of the day's list, as the day file prints them")
    parser.add_argument("--words", required=True, help="his words, stored verbatim")
    parser.add_argument("--data-dir", default=None, help="the bot's data folder (default: the configured one)")
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else _default_data_dir()
    return approve(args.change_ids, args.words, data_dir, clock=now or dt.datetime.now(ET),
                   isatty=isatty or (lambda: sys.stdin.isatty()), ask=ask or input)


if __name__ == "__main__":
    raise SystemExit(main())
