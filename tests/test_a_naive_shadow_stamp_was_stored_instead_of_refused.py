"""A naive shadow stamp was stored as-is instead of refused.

``record_shadow_candidate`` converted ``cycle_at``/``resolve_after`` to UTC only
``if ... tzinfo is not None`` and wrote a naive value through unchanged, and
``resolve_prediction`` wrote ``exit_at.isoformat()`` whatever zone it carried.
The module then read the same naive row two different ways:
``pending_predictions`` assumed UTC and scored it, while ``_placeable`` -- the
reader behind ``graded_by_signal`` -- called it undated. And the comment in
``pending_predictions`` that a naive stamp was "never written by this module"
was false: this module wrote one whenever it was handed one.

CLAUDE.md section 1: *a naive datetime is an error, not a default-to-UTC.* So
the write side now refuses it (logged, ``False``, never raised -- both callers
treat the return as a count), ``resolve_prediction`` stores ``exit_at`` in UTC
like every other stamp in the table, and ``pending_predictions`` leaves a naive
row pending and says so instead of guessing, so both readers agree.

MEASURED read-only on the live store 2026-09-23: 145 rows, 435 stamps, **0
naive, 0 non-UTC**. Production cannot reach the refusal -- ``engine.tick`` stamps
``result.at`` in Eastern and the option book's ``snapshot_ts`` is
``timestamp(us, tz=UTC)`` -- so no number on the real record moves. Each
refusal has a test in the other direction proving an aware stamp, Eastern or
UTC, is still written.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

OCC = "TSLA260925C00400000"
CYCLE_ET = dt.datetime(2026, 9, 22, 10, 0, tzinfo=ET)      # 14:00 UTC
HOLD = dt.timedelta(hours=2)


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _record(conn, *, cycle_at, resolve_after, occ=OCC) -> bool:
    return shadow_db.record_shadow_candidate(
        conn, cycle_at=cycle_at, market_date=dt.date(2026, 9, 22), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 9, 25), dte=3, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="opening_drive",
        confidence=0.55, hold_hours=2.0, risk_allowed=True,
        refusing_rule=None, quantity=1, resolve_after=resolve_after)


def _count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM shadow_prediction").fetchone()[0]


# ------------------------------------------------------------- the write
def test_a_naive_cycle_at_is_refused_rather_than_stored(conn):
    naive = CYCLE_ET.replace(tzinfo=None)
    assert _record(conn, cycle_at=naive, resolve_after=CYCLE_ET + HOLD) is False
    assert _count(conn) == 0, (
        "a naive cycle_at was stored, and one reader in this module will place "
        "it at UTC while another calls it undated")


def test_a_naive_resolve_after_is_refused_rather_than_stored(conn):
    naive_due = (CYCLE_ET + HOLD).replace(tzinfo=None)
    assert _record(conn, cycle_at=CYCLE_ET, resolve_after=naive_due) is False
    assert _count(conn) == 0, "a naive resolve_after was stored"


def test_an_aware_eastern_candidate_is_still_recorded_in_utc(conn):
    """Requirement zero: the refusal must not refuse the stamps the engine
    actually writes, which are Eastern."""
    assert _record(conn, cycle_at=CYCLE_ET, resolve_after=CYCLE_ET + HOLD)
    row = conn.execute(
        "SELECT cycle_at, resolve_after FROM shadow_prediction").fetchone()
    assert row["cycle_at"] == "2026-09-22T14:00:00+00:00"
    assert row["resolve_after"] == "2026-09-22T16:00:00+00:00"


# ----------------------------------------------------------- the resolve
def _one_row(conn) -> int:
    assert _record(conn, cycle_at=CYCLE_ET, resolve_after=CYCLE_ET + HOLD)
    return int(conn.execute("SELECT id FROM shadow_prediction").fetchone()[0])


def _resolve(conn, pid, exit_at) -> bool:
    return shadow_db.resolve_prediction(
        conn, pid, exit_at=exit_at, exit_price=1.50, exit_source="book",
        pnl_dollars=30.0, pnl_pct=0.25, resolution="WIN")


def test_a_naive_exit_at_is_refused_rather_than_stored(conn):
    pid = _one_row(conn)
    naive_exit = (CYCLE_ET + HOLD).replace(tzinfo=None)
    assert _resolve(conn, pid, naive_exit) is False
    row = conn.execute(
        "SELECT resolved, exit_at FROM shadow_prediction WHERE id = ?",
        (pid,)).fetchone()
    assert row["resolved"] == 0 and row["exit_at"] is None, (
        "a naive exit_at was written as the instant this outcome was taken")


def test_an_eastern_exit_at_is_stored_in_utc_like_every_other_stamp(conn):
    """``pending_predictions``'s own history: an ISO string does not sort by
    instant across offsets, and the store's other two stamps are UTC."""
    pid = _one_row(conn)
    assert _resolve(conn, pid, CYCLE_ET + HOLD) is True
    row = conn.execute(
        "SELECT resolved, exit_at FROM shadow_prediction WHERE id = ?",
        (pid,)).fetchone()
    assert row["resolved"] == 1
    assert row["exit_at"] == "2026-09-22T16:00:00+00:00"


def test_a_utc_exit_at_from_the_option_book_is_still_resolved(conn):
    """The production path: ``snapshot_ts`` is ``timestamp(us, tz=UTC)``."""
    pid = _one_row(conn)
    exit_utc = dt.datetime(2026, 9, 22, 16, 0, 9, tzinfo=dt.UTC)
    assert _resolve(conn, pid, exit_utc) is True
    assert conn.execute("SELECT exit_at FROM shadow_prediction").fetchone()[0] \
        == "2026-09-22T16:00:09+00:00"


# ------------------------------------------------ the readers now agree
def _raw_naive_row(conn) -> None:
    """Hand-edited or migrated, the only way a naive stamp can now arrive."""
    conn.execute(
        """INSERT INTO shadow_prediction
             (cycle_at, market_date, rank, occ_symbol, right, strike, expiry,
              hold_hours, risk_allowed, quantity, resolve_after, resolved,
              recorded_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("2026-09-22T14:00:00", "2026-09-22", 1, OCC, "C", 400.0,
         "2026-09-25", 2.0, 1, 1, "2026-09-22T16:00:00", 0,
         "2026-09-22T14:00:00+00:00"))


def test_a_naive_resolve_after_is_left_pending_not_scored_as_utc(conn):
    """``_placeable`` calls this row undated; ``pending_predictions`` used to
    call it due at 16:00 UTC and hand it to be scored. One row, one answer."""
    _raw_naive_row(conn)
    days_later = dt.datetime(2026, 9, 25, 16, 0, tzinfo=dt.UTC)
    assert shadow_db.pending_predictions(conn, days_later) == [], (
        "a naive resolve_after was guessed into UTC and scored")


def test_an_aware_due_row_is_still_returned_as_pending(conn):
    """The other direction: the guard does not hold back a real due row."""
    _one_row(conn)
    after = dt.datetime(2026, 9, 22, 16, 0, 1, tzinfo=dt.UTC)
    before = dt.datetime(2026, 9, 22, 15, 59, 59, tzinfo=dt.UTC)
    assert len(shadow_db.pending_predictions(conn, after)) == 1
    assert shadow_db.pending_predictions(conn, before) == []
