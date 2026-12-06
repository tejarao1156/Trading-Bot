"""S3-1 (21 Nov 2026, wave 3): the candidate table's unique key had no contract.

``strategy_parameter_candidate`` was unique on ``(strategy, key, proposed_value, cycle_at)``. Two ``long_term`` lots
that fire on one cycle, key and value shared one key, so the second REPLACED the first lot's row. Wave 2 worked round
it with a one-microsecond offset per lot. v24 puts the contract into the key:
``UNIQUE (strategy, key, proposed_value, cycle_at, contract)``, where ``contract`` is the row's ``occ_symbol`` or ``''``
(a NULL would make two rows distinct: SQLite treats NULLs as different, so macd_rsi, which never selects a contract,
would duplicate on every retry).

This file pins what each writer stores and how a retry behaves. Tests are named after the mistake they catch.
"""
from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path

import pytest

import tbot
from tbot.learning import parameter_candidates as pc
from tbot.learning.shadow import independent_rows
from tbot.storage.db import connect, migrate
from tests.test_parameter_candidates_long_term import CFG, NOW, _rows
from tests.test_the_candidate_test_read_another_lots_exit_inputs import (
    OCC_DOWN,
    OCC_UP,
    _context_with_lots,
    _lot,
)

UTC = dt.UTC
T = dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC)
A, B = "TSLA261120C00400000", "TSLA261120P00350000"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _all(conn):
    return conn.execute("SELECT * FROM strategy_parameter_candidate ORDER BY id").fetchall()


# ------------------------------------------------------------------ what each writer stores
def test_the_opening_drive_writer_stored_no_contract(conn):
    pc._record_opening_drive_fire(conn, key="opening_drive_move_threshold", proposed_value=0.2, cycle_at=T,
                                  occ_symbol=A, direction="up", entry_price=2.5)
    [row] = _all(conn)
    assert (row["occ_symbol"], row["contract"]) == (A, A)


def test_the_macd_rsi_writer_stored_no_contract(conn):
    pc.record_candidate_fire(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", proposed_value=44.3, cycle_at=T,
                             occ_symbol=None, direction="call", entry_price=391.0)
    [row] = _all(conn)
    assert (row["occ_symbol"], row["contract"]) == (None, ""), "a NULL contract makes two rows distinct"


def test_the_long_term_writer_stored_no_contract(conn):
    pc._long_term_record_fire(conn, key="long_term_stop_fraction", proposed_value=0.1, cycle_at=T, occ_symbol=A,
                              direction=None, entry_price=9.0, quantity=1, status="resolved", resolution="LOSS",
                              pnl_dollars=-100.0, resolved_at=T)
    [row] = _all(conn)
    assert (row["occ_symbol"], row["contract"]) == (A, A)


# ------------------------------------------------------------------ idempotency on the new key
def test_a_row_with_no_contract_was_duplicated(conn):
    """The mistake a NULL contract would make: macd_rsi has no contract, so two writes of one trial and cycle must be
    ONE row."""
    for price in (391.0, 392.0):
        pc.record_candidate_fire(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", proposed_value=44.3, cycle_at=T,
                                 occ_symbol=None, direction="call", entry_price=price)
    rows = _all(conn)
    assert len(rows) == 1 and rows[0]["entry_price"] == 392.0 and rows[0]["contract"] == ""


def test_a_resubmitted_fire_made_a_second_row(conn):
    """The same lot, trial and cycle twice is one row, in each of the three writers."""
    for _ in range(2):
        pc._record_opening_drive_fire(conn, key="opening_drive_move_threshold", proposed_value=0.2, cycle_at=T,
                                      occ_symbol=A, direction="up", entry_price=2.5)
        pc._long_term_record_fire(conn, key="long_term_stop_fraction", proposed_value=0.1, cycle_at=T, occ_symbol=A,
                                  direction=None, entry_price=9.0, quantity=1, status="resolved", resolution="LOSS",
                                  pnl_dollars=-100.0, resolved_at=T)
    assert len(_all(conn)) == 2        # one per strategy, never one per call


def test_a_resolved_row_was_clobbered_back_to_open(conn):
    """The existing guard, under the new conflict target: a retry of the cycle never reopens a resolved row."""
    pc._record_opening_drive_fire(conn, key="opening_drive_move_threshold", proposed_value=0.2, cycle_at=T,
                                  occ_symbol=A, direction="up", entry_price=2.5)
    pc.record_candidate_fire(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", proposed_value=44.3, cycle_at=T,
                             occ_symbol=None, direction="call", entry_price=391.0)
    for row in _all(conn):
        pc.resolve_candidate(conn, row_id=row["id"], resolution="WIN", pnl_dollars=10.0, resolved_at=T)
    pc._record_opening_drive_fire(conn, key="opening_drive_move_threshold", proposed_value=0.2, cycle_at=T,
                                  occ_symbol=A, direction="up", entry_price=9.9)
    pc.record_candidate_fire(conn, strategy="macd_rsi", key="macd_rsi_rsi_low", proposed_value=44.3, cycle_at=T,
                             occ_symbol=None, direction="call", entry_price=9.9)
    rows = _all(conn)
    assert [r["status"] for r in rows] == ["resolved", "resolved"], "a retry reopened a resolved row"
    assert [r["entry_price"] for r in rows] == [2.5, 391.0], "a retry rewrote a resolved row"


def test_a_retry_with_another_contract_replaced_the_first_lots_row(conn):
    """The one behaviour that changes (and the entry says so): before, a retry of one trial and cycle that picked a
    DIFFERENT contract replaced the first row. Now each contract has its own row, so a first row can never be silently
    replaced by another lot's."""
    for occ in (A, B):
        pc._record_opening_drive_fire(conn, key="opening_drive_move_threshold", proposed_value=0.2, cycle_at=T,
                                      occ_symbol=occ, direction="up", entry_price=2.5)
    assert sorted(r["contract"] for r in _all(conn)) == sorted([A, B])


# ------------------------------------------------------------------ the guard over every writer in src/
def _sql_strings(path: Path):
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def test_a_candidate_writer_forgot_the_contract():
    """A writer that names no ``contract`` is silently given ``''`` by the column default, and two lots then merge
    again. Every ``INSERT INTO strategy_parameter_candidate`` in ``src`` must name ``contract`` and every
    ``ON CONFLICT`` of that table must list it. (A ``CHECK`` would catch it at run time and break six test files
    that insert by hand; this reads the writers instead.)"""
    root = Path(tbot.__file__).resolve().parent
    seen = 0
    for path in sorted(root.rglob("*.py")):
        for text in _sql_strings(path):
            if "INSERT INTO strategy_parameter_candidate" not in text:
                continue
            seen += 1
            head = text.split("VALUES", 1)[0]
            assert "contract" in head, f"{path.name}: an INSERT names no contract column: {text[:120]!r}"
            if "ON CONFLICT" in text:
                target = text.split("ON CONFLICT", 1)[1].split("DO", 1)[0]
                assert "cycle_at, contract" in target, f"{path.name}: the conflict target lacks the contract: {target!r}"
    assert seen == 3, f"expected the three writers, found {seen}"


# ------------------------------------------------------------------ the learner's count
def test_two_lots_one_cycle_were_counted_once_by_the_independent_count(conn):
    """Two lots that both fire on one cycle are two independent zero-length windows (the same count the wave-2 offset
    gave): both rows are read by the grading query and both are kept by ``independent_rows``."""
    a = _lot(OCC_UP, entry=9.00, bid=8.00)
    b = _lot(OCC_DOWN, entry=4.80, bid=4.00)
    pc._long_term_candidate_handler(conn, CFG, NOW, {"key": "long_term_stop_fraction", "proposed_value": 0.10},
                                    _context_with_lots(a, b))
    assert len(_rows(conn, key="long_term_stop_fraction")) == 2
    graded = pc._resolved_candidate_rows(conn, "long_term", "long_term_stop_fraction", 0.10)
    assert len(independent_rows(graded)) == 2
