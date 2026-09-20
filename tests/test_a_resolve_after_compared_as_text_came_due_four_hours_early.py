"""``resolve_after`` was compared as TEXT, so an offset made a row due early.

Every test here is named after a mistake, and each was proved by reinstating
that mistake and watching the named test fail.

SQLite has no datetime type. ``WHERE resolved = 0 AND resolve_after <= ?``
compares two ISO strings byte by byte, and an ISO string does not sort by
instant across offsets: the hour field is reached long before the offset is, so
``2026-09-18T11:54:00-04:00`` -- which is 15:54 UTC -- sorted before a UTC
``2026-09-18T13:55:00+00:00``.

MEASURED on the live store, read-only: 9 of 115 rows were written with an
Eastern offset, every one became due **four hours early**, and 7 of the 9 were
asked for an option-book snapshot that had not been taken yet and were written
down as ``UNKNOWN`` -- which is every UNKNOWN in the table. All seven have a
snapshot within **9 to 49 seconds** of their corrected exit instant, against a
900-second tolerance, so the data they needed does exist.

This repository has been bitten by an ISO-string comparison three times.
"""

from __future__ import annotations

import datetime as dt
import inspect
import sqlite3

import pytest

from tbot.market_calendar import ET
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

CYCLE_AT = dt.datetime(2026, 9, 18, 9, 54, tzinfo=ET)
HOLD_H = 2.0
DUE_AT = CYCLE_AT + dt.timedelta(hours=HOLD_H)          # 11:54 ET = 15:54 UTC
OCC = "TSLA260921P00355000"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _insert_eastern(conn: sqlite3.Connection, *, resolved: int = 0,
                    resolution: str | None = None,
                    exit_price: float | None = None,
                    exit_at: str | None = None) -> int:
    """One row exactly as the store holds the nine, offset and all.

    Written with raw SQL on purpose. ``record_shadow_candidate`` normalises to
    UTC now, so going through it could not reproduce a row that is already on
    disk -- and those rows are the population this repairs.
    """
    cur = conn.execute(
        """INSERT INTO shadow_prediction
             (cycle_at, market_date, rank, occ_symbol, right, strike, expiry,
              hold_hours, risk_allowed, quantity, resolve_after, resolved,
              resolution, exit_at, exit_price, entry_price, recorded_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (CYCLE_AT.isoformat(), "2026-09-18", 1, OCC, "P", 355.0, "2026-09-21",
         HOLD_H, 1, 1, DUE_AT.isoformat(), resolved, resolution, exit_at,
         exit_price, 0.93, "2026-09-18T13:54:00+00:00"),
    )
    return int(cur.lastrowid)


# ---------------------------------------------------------- the comparison
def test_an_eastern_stamped_prediction_is_not_due_four_hours_early(conn):
    """The defect, in one assertion.

    The row is due at 11:54 Eastern, which is 15:54 UTC. Asked at 13:55 UTC --
    nearly two hours BEFORE it is due -- the text comparison said yes, because
    ``'2026-09-18T11:...'`` sorts before ``'2026-09-18T13:...'``.
    """
    _insert_eastern(conn)

    too_early = dt.datetime(2026, 9, 18, 13, 55, tzinfo=dt.UTC)
    assert too_early < DUE_AT, "the fixture no longer reproduces the case"
    assert shadow_db.pending_predictions(conn, too_early) == [], (
        "a prediction stamped in Eastern came due four hours early")

    # And it IS due once its hold has actually elapsed.
    due = DUE_AT + dt.timedelta(seconds=1)
    assert [p.occ_symbol for p in shadow_db.pending_predictions(conn, due)] == [
        OCC]


def test_a_utc_row_and_an_eastern_row_are_ordered_by_instant_not_by_text(conn):
    """The offsets also broke the ORDER BY, which decides what the limit keeps.

    A UTC row due at 14:00 and an Eastern row due at 15:54 UTC sort the wrong
    way round as text -- ``'T11'`` before ``'T14'`` -- so a full queue would
    have scored the later one first and dropped the earlier one off the limit.
    """
    eastern_id = _insert_eastern(conn)
    conn.execute(
        """INSERT INTO shadow_prediction
             (cycle_at, market_date, rank, occ_symbol, right, strike, expiry,
              hold_hours, risk_allowed, quantity, resolve_after, resolved,
              recorded_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,0,?)""",
        ("2026-09-18T12:00:00+00:00", "2026-09-18", 2, "TSLA260921C00375000",
         "C", 375.0, "2026-09-21", 2.0, 1, 1, "2026-09-18T14:00:00+00:00",
         "2026-09-18T12:00:00+00:00"),
    )
    pending = shadow_db.pending_predictions(
        conn, DUE_AT + dt.timedelta(seconds=1))
    assert [p.id for p in pending][1] == eastern_id, (
        "the queue was ordered by ISO text rather than by instant")


def test_the_due_comparison_is_never_written_into_the_sql(conn):
    """A structural guard, because the next edit is where this comes back.

    Two of the three previous instances of this defect were reintroduced by
    someone pushing a filter back into the query for speed. The set this scans
    is bounded by the hold window -- a double handful of rows a session -- so
    there is nothing to buy.
    """
    source = inspect.getsource(shadow_db.pending_predictions)
    sql = source[source.index('"""', source.index('"""') + 3):]
    for forbidden in ("resolve_after <=", "resolve_after<=", "resolve_after >=",
                      "ORDER BY resolve_after"):
        assert forbidden not in sql, (
            f"{forbidden!r} compares an ISO timestamp as TEXT in SQL")


def test_a_naive_now_is_an_error_rather_than_a_guessed_zone(conn):
    """Guessing a zone is how a whole session ends up an hour wrong."""
    with pytest.raises(ValueError):
        shadow_db.pending_predictions(conn, dt.datetime(2026, 9, 18, 16, 0))


# ------------------------------------------------------------- the repair
def test_the_repair_restamps_an_eastern_row_in_utc_and_runs_only_once(conn):
    """Idempotent: it selects on the offset and the repair removes it."""
    row_id = _insert_eastern(conn)
    first = shadow_db.normalise_prediction_timestamps(conn)
    assert first.normalised == 1

    stored = conn.execute(
        "SELECT cycle_at, resolve_after FROM shadow_prediction WHERE id = ?",
        (row_id,)).fetchone()
    assert stored["resolve_after"].endswith("+00:00")
    assert stored["cycle_at"].endswith("+00:00")
    assert dt.datetime.fromisoformat(stored["resolve_after"]) == DUE_AT

    again = shadow_db.normalise_prediction_timestamps(conn)
    assert again.normalised == 0 and again.reopened == 0


def test_an_unknown_reached_before_its_snapshot_existed_is_withdrawn(conn):
    """Seven verdicts on the live store, and every UNKNOWN in the table.

    A resolution computed four hours before the option book could hold the
    snapshot it asked for is the system's own defect written down as an
    outcome. A period when the system was degraded is excluded rather than
    learned from, so the row goes back to pending and the next cycle scores it
    against the data that does exist.
    """
    row_id = _insert_eastern(conn, resolved=1, resolution="UNKNOWN",
                             exit_at=DUE_AT.isoformat(), exit_price=None)
    repair = shadow_db.normalise_prediction_timestamps(conn)
    assert repair.reopened == 1
    assert "withdrawn" in repair.describe()

    row = conn.execute("SELECT * FROM shadow_prediction WHERE id = ?",
                       (row_id,)).fetchone()
    assert row["resolved"] == 0
    assert row["resolution"] is None
    assert row["exit_at"] is None

    # And it is now reachable by the resolver, at its true instant.
    assert shadow_db.pending_predictions(
        conn, DUE_AT + dt.timedelta(seconds=1))[0].id == row_id
    assert shadow_db.normalise_prediction_timestamps(conn).reopened == 0


def test_a_verdict_that_found_a_real_price_is_never_withdrawn(conn):
    """Two of the nine did find their snapshot. Their verdicts stand.

    ``resolution = 'UNKNOWN'`` is the whole discriminator -- not the offset,
    which both kinds of row share, and not the price, which an UNKNOWN never
    carries anyway.
    """
    row_id = _insert_eastern(conn, resolved=1, resolution="LOSS",
                             exit_at="2026-09-18T15:53:51+00:00",
                             exit_price=0.71)
    repair = shadow_db.normalise_prediction_timestamps(conn)
    assert repair.normalised == 1 and repair.reopened == 0
    row = conn.execute("SELECT * FROM shadow_prediction WHERE id = ?",
                       (row_id,)).fetchone()
    assert row["resolved"] == 1 and row["resolution"] == "LOSS"
    assert row["exit_price"] == 0.71


def test_the_repair_runs_from_migrate_rather_than_waiting_for_a_caller():
    """Built, tested and never called is this repository's signature defect.

    ``migrate`` is the one entry point every start goes through, so the repair
    is wired there and the schema version moves with it.
    """
    from tbot.storage.db import SCHEMA_VERSION

    fresh = connect(":memory:")
    try:
        fresh.executescript(
            (__import__("pathlib").Path(
                inspect.getfile(shadow_db)).parent / "schema.sql").read_text())
        _insert_eastern(fresh, resolved=1, resolution="UNKNOWN",
                        exit_at=DUE_AT.isoformat())
        assert migrate(fresh) == SCHEMA_VERSION >= 7
        row = fresh.execute(
            "SELECT resolve_after, resolved FROM shadow_prediction").fetchone()
        assert row["resolve_after"].endswith("+00:00")
        assert row["resolved"] == 0, (
            "migrate() built the repair and never called it")
    finally:
        fresh.close()
