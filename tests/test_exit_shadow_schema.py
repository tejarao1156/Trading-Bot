"""G-D storage: the ``exit_shadow`` table (DESIGN-exits-v2.md §3.5).

G-D owns only the table's shape here; the writer that fills it is the trend
exit itself (G-A/G-C), out of scope for this group. These tests check the
table exists after a clean migration and that its natural key actually
behaves the way §3.5 and §8 describe.
"""
import datetime as dt

import pytest

from tbot.storage.db import connect, migrate, utcnow_iso

VENUE = "webull"
OCC = "TSLA260918C00390000"
OPENED = dt.datetime(2026, 9, 24, 14, 30, tzinfo=dt.UTC).isoformat()


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _row(**overrides):
    base = dict(
        venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule="TR-DON(10)",
        bar_ts="2026-09-24T14:31:00+00:00", signal_at="2026-09-24T14:31:05+00:00",
        avg_cost=1.5, qty=1, recorded_at=utcnow_iso(),
    )
    base.update(overrides)
    return base


def _insert(conn, row):
    conn.execute(
        "INSERT INTO exit_shadow (venue, occ_symbol, opened_at, rule, bar_ts,"
        " signal_at, avg_cost, qty, recorded_at) VALUES"
        " (:venue,:occ_symbol,:opened_at,:rule,:bar_ts,:signal_at,:avg_cost,"
        ":qty,:recorded_at)",
        row,
    )


def test_exit_shadow_table_exists(db):
    names = {r["name"] for r in
             db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "exit_shadow" in names


def test_the_same_bar_written_twice_is_one_shadow_row(db):
    """Idempotent on the natural key: a retried cycle writes nothing twice."""
    _insert(db, _row())
    db.execute(
        "INSERT INTO exit_shadow (venue, occ_symbol, opened_at, rule, bar_ts,"
        " signal_at, avg_cost, qty, recorded_at) VALUES"
        " (:venue,:occ_symbol,:opened_at,:rule,:bar_ts,:signal_at,:avg_cost,"
        ":qty,:recorded_at) ON CONFLICT DO NOTHING",
        _row(avg_cost=99.0),  # a different value: still the same natural key
    )
    rows = db.execute(
        "SELECT avg_cost FROM exit_shadow WHERE occ_symbol = ?", (OCC,)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["avg_cost"] == 1.5, (
        "a duplicate write on the same key must not overwrite the first "
        "observation")


def test_two_venues_on_the_same_bar_are_two_rows(db):
    """§8: venue is in the key, not decoration."""
    _insert(db, _row(venue="webull"))
    _insert(db, _row(venue="alpaca"))
    n = db.execute(
        "SELECT COUNT(*) c FROM exit_shadow WHERE occ_symbol = ?", (OCC,)
    ).fetchone()["c"]
    assert n == 2, "one row per venue, even for the identical bar and rule"


def test_the_profit_only_and_loss_cut_variants_of_one_rule_do_not_collapse(db):
    """§3.3/§10 D2: the same rule's two variants are never one observation."""
    _insert(db, _row(rule="TR-DON(10)"))
    _insert(db, _row(rule="TR-DON(10)+loss_cut"))
    n = db.execute(
        "SELECT COUNT(*) c FROM exit_shadow WHERE occ_symbol = ?", (OCC,)
    ).fetchone()["c"]
    assert n == 2


def test_an_unresolved_row_carries_no_exit_price(db):
    """A row is a real observation only once the position has actually closed."""
    _insert(db, _row())
    row = db.execute(
        "SELECT resolved, would_exit_price, pnl_dollars FROM exit_shadow"
        " WHERE occ_symbol = ?", (OCC,)
    ).fetchone()
    assert row["resolved"] == 0
    assert row["would_exit_price"] is None
    assert row["pnl_dollars"] is None
