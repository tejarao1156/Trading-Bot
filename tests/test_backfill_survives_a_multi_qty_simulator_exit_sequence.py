"""The exact live shape survivor W6 scripts#13 measured, reproduced.

W6 scripts#13 (docs/audit/BLIND-RUN-BCD-W6.json, array index 81) describes
``replay_real_ledger`` popping exactly one entry per exit fill regardless of
the exit's ``|qty|`` and pairing across venues -- the same defect fix W3-20
(commit 30ff687) already closed, guarded by
``tests/test_backfill_pairs_an_exit_with_an_entry_from_another_venue.py``.
Running that fix's own regression tests against this worktree's code passes,
so this finding does not reproduce here; see the group's commit message for
why.

This file adds one more case: the survivor's own live evidence, replayed
exactly -- three Webull entries closed by three simulator exits of qty -1,
-2 and -3 fired *in one sequence*, all after the same-day Webull closes
already exist. Multi-lot exits, not just a single qty -1 exit, must each
still find their own venue's queue and leave Webull's real closes intact.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning import backfill as bf
from tbot.storage.db import connect, migrate
from tests.test_backfill_pairs_an_exit_with_an_entry_from_another_venue import _fill


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _at(day, hh, mm, ss=0):
    return dt.datetime(2026, 9, day, hh, mm, ss, tzinfo=dt.UTC)


def test_a_sequence_of_simulator_exits_of_qty_1_2_and_3_never_closes_webull_lots(conn):
    """Three Webull entries (0.86, 1.08, 1.07) opened 09-21. On 09-22 at
    13:32:41 a burst of simulator exits of qty -1, -2 and -3 fires -- one per
    symbol -- *before* the real Webull closes (0.60, 0.76, 0.93) arrive later
    the same day at 17:28:16 / 17:29:18 / 17:52:21. This is the exact
    ordering the survivor's live evidence describes: were the simulator exit
    to close the Webull lot early (keyed on symbol alone, popping one entry
    per exit fill regardless of quantity), the later real Webull close would
    find nothing open and vanish. Every trade must resolve at its own
    venue's price and timestamp; none of the three real Webull closes may be
    reported as a simulator fill, and none may go missing."""
    _fill(conn, order_id="e1", qty=1, price=0.86, at=_at(21, 9, 49, 10),
         venue="webull", strategy="opening_drive", symbol="TSLA260925C00402500")
    _fill(conn, order_id="e2", qty=1, price=1.08, at=_at(21, 9, 50, 0),
         venue="webull", strategy="opening_drive", symbol="TSLA260925C00400000")
    _fill(conn, order_id="e3", qty=1, price=1.07, at=_at(21, 9, 51, 0),
         venue="webull", strategy="opening_drive", symbol="TSLA260925C00397500")
    # The simulator burst fires FIRST, chronologically -- before the real
    # Webull closes below -- exactly as the live ledger recorded it.
    _fill(conn, order_id="sx1", qty=-1, price=0.62, at=_at(22, 13, 32, 41),
         venue="simulator", symbol="TSLA260925C00402500")
    _fill(conn, order_id="sx2", qty=-2, price=0.80, at=_at(22, 13, 32, 41),
         venue="simulator", symbol="TSLA260925C00400000")
    _fill(conn, order_id="sx3", qty=-3, price=1.01, at=_at(22, 13, 32, 41),
         venue="simulator", symbol="TSLA260925C00397500")
    _fill(conn, order_id="wx1", qty=-1, price=0.60, at=_at(22, 17, 28, 16),
         venue="webull", symbol="TSLA260925C00402500")
    _fill(conn, order_id="wx2", qty=-1, price=0.76, at=_at(22, 17, 29, 18),
         venue="webull", symbol="TSLA260925C00400000")
    _fill(conn, order_id="wx3", qty=-1, price=0.93, at=_at(22, 17, 52, 21),
         venue="webull", symbol="TSLA260925C00397500")

    trades = bf.replay_real_ledger(conn)
    webull = {t.occ_symbol: t for t in trades if t.venue == "webull"}
    assert set(webull) == {
        "TSLA260925C00402500", "TSLA260925C00400000", "TSLA260925C00397500"}, (
        "a real Webull close went missing -- the simulator burst closed the "
        "lot early and left nothing for the real close to match")
    assert webull["TSLA260925C00402500"].exit_price == pytest.approx(0.60)
    assert webull["TSLA260925C00400000"].exit_price == pytest.approx(0.76)
    assert webull["TSLA260925C00397500"].exit_price == pytest.approx(0.93)
    for t in webull.values():
        assert t.resolved is True and t.exit_at == _at(22, 17, {
            "TSLA260925C00402500": 28, "TSLA260925C00400000": 29,
            "TSLA260925C00397500": 52,
        }[t.occ_symbol], {
            "TSLA260925C00402500": 16, "TSLA260925C00400000": 18,
            "TSLA260925C00397500": 21,
        }[t.occ_symbol])
    # No Webull lot is reported as closed at a simulator price.
    assert all(t.exit_price not in (0.62, 0.80, 1.01) for t in webull.values())
    # The simulator exits had no simulator entry to close, so they must not
    # fabricate a simulator round trip either.
    assert not any(t.venue == "simulator" for t in trades)
    assert len(trades) == 3
