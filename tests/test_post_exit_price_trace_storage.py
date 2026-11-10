"""The ``post_exit_price_trace`` table and its storage module (OPERATOR-MANUAL-CLOSE part B).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.post_exit_trace import insert_sample, table_present, trace_for

OCC = "TSLA260918C00370000"
CLOSED_AT = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)


def _ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def test_the_table_exists_after_migrate(tmp_path):
    conn = _ledger(tmp_path)
    assert table_present(conn)


def test_a_naive_timestamp_is_refused(tmp_path):
    conn = _ledger(tmp_path)
    with pytest.raises(ValueError):
        insert_sample(conn, occ_symbol=OCC, sampled_at=dt.datetime(2026, 9, 14, 11, 1),
                      closed_at=CLOSED_AT, minutes_since_exit=1.0, bid=1.0, ask=1.1,
                      mark=1.05, exit_price=1.00, exit_reason="target")


def test_a_sample_with_no_quote_is_recorded_with_nulls_not_skipped(tmp_path):
    """Unknown is not zero (CLAUDE.md section 2): a cycle with no quote for the closed
    contract must still leave a row, so the trace's timeline stays unbroken."""
    conn = _ledger(tmp_path)
    inserted = insert_sample(
        conn, occ_symbol=OCC, sampled_at=CLOSED_AT + dt.timedelta(minutes=1),
        closed_at=CLOSED_AT, minutes_since_exit=1.0, bid=None, ask=None, mark=None,
        exit_price=1.00, exit_reason="target")
    assert inserted is True
    rows = trace_for(conn, occ_symbol=OCC, closed_at=CLOSED_AT)
    assert len(rows) == 1
    assert rows[0].bid is None and rows[0].ask is None and rows[0].mark is None


def test_a_retried_cycle_writes_the_same_row_not_a_second(tmp_path):
    conn = _ledger(tmp_path)
    sampled_at = CLOSED_AT + dt.timedelta(minutes=1)
    for _ in range(2):
        insert_sample(conn, occ_symbol=OCC, sampled_at=sampled_at, closed_at=CLOSED_AT,
                      minutes_since_exit=1.0, bid=1.0, ask=1.1, mark=1.05, exit_price=1.00,
                      exit_reason="target")
    rows = trace_for(conn, occ_symbol=OCC, closed_at=CLOSED_AT)
    assert len(rows) == 1


def test_two_closes_of_the_same_contract_keep_separate_traces(tmp_path):
    """A contract traded, closed and reopened: each close has its own trace, never pooled."""
    conn = _ledger(tmp_path)
    first_close = CLOSED_AT
    second_close = CLOSED_AT + dt.timedelta(days=1)
    insert_sample(conn, occ_symbol=OCC, sampled_at=first_close + dt.timedelta(minutes=1),
                 closed_at=first_close, minutes_since_exit=1.0, bid=1.0, ask=1.1, mark=1.05,
                 exit_price=1.00, exit_reason="target")
    insert_sample(conn, occ_symbol=OCC, sampled_at=second_close + dt.timedelta(minutes=1),
                 closed_at=second_close, minutes_since_exit=1.0, bid=2.0, ask=2.1, mark=2.05,
                 exit_price=2.00, exit_reason="stop")
    first_rows = trace_for(conn, occ_symbol=OCC, closed_at=first_close)
    second_rows = trace_for(conn, occ_symbol=OCC, closed_at=second_close)
    assert len(first_rows) == 1 and first_rows[0].exit_price == 1.00
    assert len(second_rows) == 1 and second_rows[0].exit_price == 2.00


def test_samples_are_returned_oldest_first(tmp_path):
    conn = _ledger(tmp_path)
    for minutes in (10, 1, 5):
        insert_sample(conn, occ_symbol=OCC, sampled_at=CLOSED_AT + dt.timedelta(minutes=minutes),
                     closed_at=CLOSED_AT, minutes_since_exit=float(minutes), bid=1.0, ask=1.1,
                     mark=1.05, exit_price=1.00, exit_reason="target")
    rows = trace_for(conn, occ_symbol=OCC, closed_at=CLOSED_AT)
    assert [r.minutes_since_exit for r in rows] == [1.0, 5.0, 10.0]


def test_trace_for_a_contract_with_no_rows_is_empty_not_an_error(tmp_path):
    conn = _ledger(tmp_path)
    assert trace_for(conn, occ_symbol=OCC, closed_at=CLOSED_AT) == []
