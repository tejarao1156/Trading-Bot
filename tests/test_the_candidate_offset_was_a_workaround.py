"""S3-1 (21 Nov 2026, wave 3): the contract is in the candidate key, so wave 2's microsecond offset is gone.

Wave 2 (W2-MONEY M-7 / review M8) kept two ``long_term`` lots that fire on one cycle apart by moving the second lot's
``cycle_at`` one microsecond later per lot already on the key, at most ``LOT_OFFSET_LIMIT`` (64), and skipping the fire
past that. Its own docstring called the clean fix "the contract in the unique key, a schema change". v24 did that
(``tests/test_the_candidate_key_carried_no_contract.py``). What is pinned here is what the contract made unnecessary:

* ``cycle_at`` of a row is the engine's clock (``context.now``), to the microsecond, for every lot;
* no cap: a 65th lot is recorded too;
* the offset code is gone;
* the readers that order by ``cycle_at`` give a defined order to rows that tie.
"""
from __future__ import annotations

import datetime as dt
import inspect

import pytest

from tbot.learning import parameter_candidates as pc
from tbot.storage.db import connect, migrate
from tests.test_parameter_candidates_long_term import CFG, NOW, _rows
from tests.test_the_candidate_test_read_another_lots_exit_inputs import (
    OCC_DOWN,
    OCC_UP,
    _context_with_lots,
    _lot,
)

KEY = "long_term_stop_fraction"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _fire(conn, *lots, value=0.10):
    pc._long_term_candidate_handler(conn, CFG, NOW, {"key": KEY, "proposed_value": value}, _context_with_lots(*lots))


def test_two_lots_on_one_cycle_shared_a_candidate_key(conn):
    """Both lots fire on one cycle: two rows, each with its own contract, entry price and loss, both at the cycle's
    own clock."""
    a = _lot(OCC_UP, entry=9.00, bid=8.00)                         # -11.1%
    b = _lot(OCC_DOWN, entry=4.80, bid=4.00)                       # -16.7%
    _fire(conn, a, b)
    by_occ = {r["occ_symbol"]: r for r in _rows(conn, key=KEY)}
    assert set(by_occ) == {OCC_UP, OCC_DOWN}, "the second lot's fire replaced or lost the first's"
    assert by_occ[OCC_UP]["pnl_dollars"] == pytest.approx((8.00 - 9.00) * 100.0)
    assert by_occ[OCC_DOWN]["pnl_dollars"] == pytest.approx((4.00 - 4.80) * 100.0)
    assert by_occ[OCC_UP]["contract"] == OCC_UP and by_occ[OCC_DOWN]["contract"] == OCC_DOWN


def test_a_lot_row_was_written_a_microsecond_late(conn):
    """The offset is gone: every row's ``cycle_at`` is exactly the engine's clock, and it equals ``resolved_at``."""
    _fire(conn, _lot(OCC_UP, entry=9.00, bid=8.00), _lot(OCC_DOWN, entry=4.80, bid=4.00))
    stamps = {r["cycle_at"] for r in _rows(conn, key=KEY)}
    assert stamps == {NOW.astimezone(dt.UTC).isoformat()}, stamps
    assert all(r["cycle_at"] == r["resolved_at"] for r in _rows(conn, key=KEY)), (
        "a row's window ends before it starts")


def test_a_runaway_lot_count_was_capped_by_the_offset_range(conn):
    """65 lots: the offset code recorded 64 and skipped the rest, saying so. Now there is no range to run out of."""
    lots = [_lot(f"TSLA2701{n:02d}C00400000", entry=9.00, bid=8.00) for n in range(1, 66)]
    _fire(conn, *lots)
    assert len(_rows(conn, key=KEY)) == 65


def test_the_offset_code_was_left_in_the_writer():
    assert not hasattr(pc, "LOT_OFFSET_LIMIT"), "the offset cap is back"
    assert "keep_another_lots_row" not in inspect.signature(pc._long_term_record_fire).parameters
    source = inspect.getsource(pc)
    assert "timedelta(microseconds" not in source, "a microsecond offset is back in the candidate writer"


def test_a_resubmitted_fire_of_the_same_lot_replaces_its_row(conn):
    """The idempotency the writer exists for is unchanged: the same lot, trial and cycle."""
    kw = dict(key=KEY, proposed_value=0.10, cycle_at=NOW, occ_symbol=OCC_UP, direction=None, entry_price=9.00,
              quantity=1, status="resolved", resolution="LOSS", resolved_at=NOW)
    pc._long_term_record_fire(conn, pnl_dollars=-100.0, **kw)
    pc._long_term_record_fire(conn, pnl_dollars=-90.0, **kw)
    rows = _rows(conn, key=KEY)
    assert len(rows) == 1 and rows[0]["pnl_dollars"] == -90.0


def test_the_candidate_readers_ordered_same_cycle_rows_by_chance(conn):
    """Two rows of one trial that tie on ``cycle_at`` (two lots, or two contracts) used to come back in whatever
    order the index gave. The readers now break the tie by ``id``, the order the rows were written."""
    stamp = NOW
    for occ in ("TSLA270101P00300000", "TSLA270101C00300000"):        # written Z-then-A: id order differs from index order
        pc.record_candidate_fire(conn, strategy="opening_drive", key="opening_drive_move_threshold",
                                 proposed_value=0.2, cycle_at=stamp, occ_symbol=occ, direction="up", entry_price=1.0)
    ids = [r["id"] for r in pc.candidate_rows(conn, "opening_drive", "opening_drive_move_threshold", 0.2)]
    assert ids == sorted(ids), ids
    ids = [r["id"] for r in pc.open_candidate_rows(conn, "opening_drive", "opening_drive_move_threshold", 0.2)]
    assert ids == sorted(ids), ids
