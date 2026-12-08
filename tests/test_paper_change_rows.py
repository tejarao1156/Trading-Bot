"""G0 of the 5 Dec 2026 removal (plan X12): the checks of the paper-change table that read the WHOLE table, in one file.

THE MISTAKE. The evening comparison's table (`src/tbot/research/paper_changes.py`) held 14 rows, and four older test files checked "exactly 14 rows",
"none pending" and "the last listed commit is c0865b7b". The removal adds rows (each group that touches a paper path adds its row as pending, and the
go-live commit stamps them), so each of those checks would have failed for the right reason and been edited in a kept file, in a way that cannot pass
on the rollback tree too. Those checks are now limited to the 14 seed ids (`SEED_IDS`: "the 14 seed ids are present, and none of them is pending"), and
the checks that read the whole table live here, in the form that holds today. The groups that add a row append its id to `EXPECTED_IDS` and
`EXPECTED_PENDING`; the go-live commit edits `LAST_LISTED_COMMIT` and `EXPECTED_PENDING`; an undo adds its own id. No other file needs an edit for a row.

The checks that moved here: ``tests/test_evening_arms_fix_round_1_part_b.py`` lines 404 and 407 (the last listed commit), and the exact id set that
``tests/test_paper_changes.py`` line 56 held. The checks of those files that stay are limited to `SEED_IDS`.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.market_calendar import ET
from tests._paper_change_support import SEED_IDS

EXPECTED_IDS = (*SEED_IDS, "long-term-off", "long-term-f2-gate",      # 7 Dec 2026: the two rows G-W wrote on 6 Dec 2026 (the removal's own rows are appended after them)
                "long-term-r17-span-lift",                         # 7 Dec 2026 (night join): the R17 spanning lift's row (R17-SPAN-LIFT)
                "tsla-chart")                                      # 7 Dec 2026 (evening): the Tesla chart's row (stamped by its go-live commit, 19:15 ET)
"""The exact id set of the real table, in order. A group that adds a row appends its id here (the removal's rows come last)."""

EXPECTED_PENDING: frozenset[str] = frozenset()      # 7 Dec 2026 (chart go-live): the go-live commit stamped the Tesla chart's row, so none is pending
"""The ids of the real table that are PENDING (no time, no commit). Today none (the J28 go-live commit of 29 Nov 2026 cleared the three). A group adds
its row as pending and lists it here; the go-live commit stamps the removal's rows and empties this set again."""

LAST_LISTED_COMMIT = "7985a2dc"      # 7 Dec 2026 (chart go-live): the Tesla chart's row is the last listed build (it was "5c13cfe7", the R17 spanning lift, and before that "0b1c048f", the F2 gate)
"""The commit of the last row of the real table that carries one. The go-live commit stamps the removal's rows with the pre-go-live commit and edits this."""

LAST_COMMIT_WITH_THREE_SEEDS_PENDING = "7985a2dc"      # 7 Dec 2026 (chart go-live): the Tesla chart's row (after the three seeds) carries a commit, so it is the last one (it was "5c13cfe7")
"""The last commit among the rows when the three seed rows ``PENDING_SEEDS`` are turned back into pending rows (the table before the J28 go-live commit)."""
PENDING_SEEDS = ("stop-2readings", "first-entry-20", "build-id-token")


def _pc():
    import tbot.research.paper_changes as module

    return module


def _table_with_the_three_seeds_pending(pc):
    """The real table with the three seed rows turned back into PENDING rows (no commit, the placeholder instant); the removal's own rows are left as they are."""
    placeholder = dt.datetime(2026, 11, 30, 0, 0, 0, tzinfo=ET)
    return tuple(
        dataclasses.replace(c, pending="PENDING: built, live only after its gates and the go-live record", commit=None, written_at=placeholder,
                            written_source="PENDING: no go-live record yet (placeholder)")
        if c.id in PENDING_SEEDS else c for c in pc.PAPER_CHANGES)


def test_the_change_table_lost_a_row_or_gained_one_nobody_listed():
    """The exact id set of the real table, in order (moved from ``tests/test_paper_changes.py``): a row added or lost without this list moving is a change nobody said."""
    pc = _pc()
    ids = [c.id for c in pc.PAPER_CHANGES]
    assert ids == list(EXPECTED_IDS), f"the table holds {ids}, the rows check lists {list(EXPECTED_IDS)}"
    assert len(set(ids)) == len(ids), "a row id is used twice"
    assert ids[:len(SEED_IDS)] == list(SEED_IDS), "the 14 seed rows are no longer the first 14 rows of the table, in order"


def test_a_row_of_the_change_table_was_pending_that_nobody_listed_as_pending():
    """The pending rows of the real table are exactly ``EXPECTED_PENDING`` (moved from part (b) line 413: 'after the go-live commit no row of the real table is pending')."""
    pc = _pc()
    pending = {c.id for c in pc.PAPER_CHANGES if c.pending}
    assert pending == set(EXPECTED_PENDING), f"pending rows {sorted(pending)} are not the listed {sorted(EXPECTED_PENDING)}"
    printed = "\n".join(pc.pending_lines())
    for cid in EXPECTED_PENDING:
        assert cid in printed, f"the pending row {cid} is not printed as PENDING"
    assert (not printed) == (not EXPECTED_PENDING), "the log prints pending rows that the check does not list, or none that it lists"


def test_the_last_listed_commit_moved_without_the_go_live_commit():
    """The guard compares the build with the last LISTED commit (moved from part (b) lines 404 and 407): with the three seed rows pending, it is the join head of 27 Nov;
    in the real table it is the commit the go-live stamp gave the last row."""
    pc = _pc()
    table = _table_with_the_three_seeds_pending(pc)
    last = next(c.commit for c in reversed(table) if c.commit)
    assert last == LAST_COMMIT_WITH_THREE_SEEDS_PENDING, last
    assert all(c.commit is None for c in table if c.pending)
    real = next(c.commit for c in reversed(pc.PAPER_CHANGES) if c.commit)
    assert real == LAST_LISTED_COMMIT, f"the last listed commit of the real table is {real}, the rows check says {LAST_LISTED_COMMIT}"
