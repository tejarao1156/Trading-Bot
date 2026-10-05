"""The ``exit_shadow`` table as the exit arms use it (EA-2).

One row per ``(lot, arm)``: the lot's own price and fill time, the firing
observation's bid (``bid_at_signal``, S0), later the NEXT observation's bid
(``would_exit_price``, S1), resolved when the lot closes. The migration is the
repository's own (an additive, defaultless column at a new schema version), and
the Postgres mirror carries the column.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from tbot.risk.exit_arms import INELIGIBLE_RESTART
from tbot.storage import db as dbmod
from tbot.storage.db import connect, has_column, migrate
from tbot.storage.exit_shadow import (
    INELIGIBLE_RESTART_REASON,
    count_resolved_exit_shadows,
    load_exit_shadow,
    price_exit_shadow_verdict,
    record_exit_shadow_ineligible,
    record_exit_shadow_verdict,
    resolve_exit_shadow_verdict,
)

VENUE = "webull"
OCC = "TSLA261002P00335000"
OPENED = dt.datetime(2026, 9, 28, 14, 0, tzinfo=dt.UTC)
SIGNAL = OPENED + dt.timedelta(minutes=60)
NEXT = SIGNAL + dt.timedelta(minutes=1)
CLOSE = SIGNAL + dt.timedelta(minutes=5)


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _fire(db, *, rule="HOLD60", signal_at=SIGNAL, bid=0.91, cost=0.95, **kw):
    return record_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule=rule,
        bar_ts=OPENED, signal_at=signal_at, avg_cost=cost, qty=1,
        bid_at_signal=bid, **kw)


# ---------------------------------------------------------------- migration
def test_the_migration_gave_an_old_ledger_the_column_and_kept_its_rows(tmp_path):
    """A ledger written at schema 9 has exit_shadow without ``bid_at_signal``.
    ``migrate`` adds it, defaultless, and an old row reads NULL -- not 0."""
    path = tmp_path / "old.sqlite3"
    raw = sqlite3.connect(path)
    raw.executescript("""
        CREATE TABLE exit_shadow (
            id INTEGER PRIMARY KEY AUTOINCREMENT, venue TEXT NOT NULL,
            occ_symbol TEXT NOT NULL, opened_at TEXT NOT NULL, rule TEXT NOT NULL,
            bar_ts TEXT NOT NULL, signal_at TEXT NOT NULL, avg_cost REAL NOT NULL,
            qty INTEGER NOT NULL, would_exit_at TEXT, would_exit_price REAL,
            resolved INTEGER NOT NULL DEFAULT 0, resolved_at TEXT, exit_reason TEXT,
            pnl_dollars REAL, pnl_pct REAL, recorded_at TEXT NOT NULL,
            UNIQUE (venue, occ_symbol, opened_at, rule, bar_ts));
        INSERT INTO exit_shadow (venue, occ_symbol, opened_at, rule, bar_ts,
            signal_at, avg_cost, qty, recorded_at)
            VALUES ('webull','X','a','TR-DON(10)','b','c',1.5,1,'d');
    """)
    raw.commit()
    raw.close()
    conn = connect(path)
    assert not has_column(conn, "exit_shadow", "bid_at_signal")
    assert migrate(conn) == dbmod.SCHEMA_VERSION
    assert has_column(conn, "exit_shadow", "bid_at_signal")
    row = load_exit_shadow(conn)[0]
    assert row.bid_at_signal is None and row.avg_cost == 1.5
    assert migrate(conn) == dbmod.SCHEMA_VERSION      # idempotent
    conn.close()


def test_the_schema_version_was_bumped_for_an_added_column(db):
    """An added column on an existing table is a version (v10); a new table is not.

    Pinned as "at least v10, and the ledger records the version in force": a
    later added column (v11, ``fill.fee_basis``) moves the number on, and this
    test is about EA-2's column having bumped it, not about nothing following.
    """
    assert dbmod.SCHEMA_VERSION >= 10
    assert db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] \
        == dbmod.SCHEMA_VERSION


# ------------------------------------------------------------------- writes
def test_a_verdict_stored_the_lots_price_and_the_firing_bid(db):
    assert _fire(db, bid=0.91, cost=0.80) is True
    row = load_exit_shadow(db)[0]
    assert row.avg_cost == 0.80 and row.bid_at_signal == 0.91
    assert row.would_exit_price is None, "S1 is the NEXT observation's, not the firing one's"


def test_a_shadow_arm_wrote_a_row_every_cycle_it_stayed_true_at_the_table(db):
    """With ``bar_ts`` the lot's fill time, 60 cycles of a still-true arm are one
    row, and the FIRST observation stands."""
    for i in range(60):
        _fire(db, signal_at=SIGNAL + dt.timedelta(minutes=i), bid=0.90 - i * 0.001)
    rows = load_exit_shadow(db)
    assert len(rows) == 1
    assert rows[0].signal_at == SIGNAL.isoformat() and rows[0].bid_at_signal == 0.90


def test_the_four_arms_and_two_lots_are_separate_rows(db):
    for rule in ("HOLD60", "HOLD30", "GB30C", "MOM3"):
        _fire(db, rule=rule)
    record_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED + dt.timedelta(minutes=34),
        rule="HOLD60", bar_ts=OPENED + dt.timedelta(minutes=34), signal_at=SIGNAL,
        avg_cost=0.80, qty=1)
    assert len(load_exit_shadow(db)) == 5


def test_a_legacy_caller_without_a_firing_bid_stored_null(db):
    assert record_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule="TR-DON(10)",
        bar_ts=SIGNAL, signal_at=SIGNAL, avg_cost=1.0, qty=1) is True
    assert load_exit_shadow(db)[0].bid_at_signal is None


# ------------------------------------------------------------------ pricing
def _price(db, price=0.88, at=NEXT, rule="HOLD60"):
    return price_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule=rule, bar_ts=OPENED,
        would_exit_at=at, would_exit_price=price)


def test_a_shadow_arm_was_priced_on_the_snapshot_that_fired_it_at_the_table(db):
    """S0 and S1 are different columns, set at different observations."""
    _fire(db, bid=0.91)
    assert _price(db, 0.88) is True
    row = load_exit_shadow(db)[0]
    assert (row.bid_at_signal, row.would_exit_price) == (0.91, 0.88)
    assert row.would_exit_at == NEXT.isoformat()


def test_a_retried_price_moved_the_first_one(db):
    _fire(db)
    _price(db, 0.88)
    assert _price(db, 0.50, at=NEXT + dt.timedelta(minutes=3)) is False
    assert load_exit_shadow(db)[0].would_exit_price == 0.88


def test_pricing_a_row_that_does_not_exist_changed_nothing(db):
    assert _price(db) is False
    assert load_exit_shadow(db) == []


def test_a_naive_price_time_was_written_as_if_it_were_utc(db):
    _fire(db)
    assert _price(db, at=dt.datetime(2026, 9, 28, 15, 1)) is False
    assert load_exit_shadow(db)[0].would_exit_price is None


def test_a_resolve_that_did_not_know_the_price_erased_the_one_measured(db):
    """Resolution passes no price when it has none; the price set at the next
    observation must survive it."""
    _fire(db)
    _price(db, 0.88)
    assert resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule="HOLD60",
        bar_ts=OPENED, resolved_at=CLOSE, exit_reason="time",
        pnl_dollars=-7.12, pnl_pct=-0.075) is True
    row = load_exit_shadow(db)[0]
    assert row.resolved and row.would_exit_price == 0.88
    assert row.would_exit_at == NEXT.isoformat()


def test_a_resolve_with_a_price_still_sets_it(db):
    _fire(db)
    resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule="HOLD60",
        bar_ts=OPENED, resolved_at=CLOSE, exit_reason="time",
        would_exit_at=NEXT, would_exit_price=0.85)
    assert load_exit_shadow(db)[0].would_exit_price == 0.85


# ------------------------------------------------------------- ineligible
def _mark(db, rule="GB30C", at=SIGNAL):
    return record_exit_shadow_ineligible(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule=rule,
        recorded_for=at, avg_cost=0.95, qty=1)


def test_the_ineligible_marker_names_the_same_reason_the_arm_module_does():
    assert INELIGIBLE_RESTART_REASON == INELIGIBLE_RESTART


def test_an_ineligible_lot_was_counted_toward_the_sample_floor(db):
    """A marker says nothing was measured; counting it as a resolved verdict
    would move the 30-row floor on no observation."""
    _mark(db, "GB30C")
    _mark(db, "MOM3")
    _fire(db, rule="HOLD60")
    resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule="HOLD60",
        bar_ts=OPENED, resolved_at=CLOSE, exit_reason="time")
    assert count_resolved_exit_shadows(db) == 1
    assert count_resolved_exit_shadows(db, rule="GB30C") == 0
    rows = {r.rule: r for r in load_exit_shadow(db)}
    assert rows["GB30C"].exit_reason == INELIGIBLE_RESTART_REASON
    assert rows["GB30C"].resolved and rows["GB30C"].would_exit_price is None
    assert rows["GB30C"].pnl_dollars is None


def test_a_marker_was_overwritten_by_a_resolve_or_a_verdict(db):
    _mark(db)
    assert resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, rule="GB30C",
        bar_ts=OPENED, resolved_at=CLOSE, exit_reason="stop") is False
    _fire(db, rule="GB30C")             # same key: DO NOTHING
    row = load_exit_shadow(db)[0]
    assert row.exit_reason == INELIGIBLE_RESTART_REASON and row.bid_at_signal is None


def test_a_real_verdict_was_replaced_by_a_marker(db):
    _fire(db, rule="GB30C", bid=0.60)
    _mark(db, "GB30C")
    row = load_exit_shadow(db)[0]
    assert row.bid_at_signal == 0.60 and not row.resolved


def test_a_naive_marker_time_was_written_as_if_it_were_utc(db):
    assert _mark(db, at=dt.datetime(2026, 9, 28, 15, 0)) is False
    assert load_exit_shadow(db) == []


# ------------------------------------------------------------------- mirror
def test_the_new_column_reaches_the_postgres_mirror(db, tmp_path):
    """``bid_at_signal`` is declared in schema.sql, so the mirror's column probe
    and its INSERT both know it; a verdict's firing bid is copied."""
    from tests.test_exit_shadow_was_not_mirrored import (
        FakePg,
        _columns_and_keys,
        _connected,
    )

    _fire(db, bid=0.91)
    pg = FakePg(_columns_and_keys())
    assert "bid_at_signal" in pg.tables["exit_shadow"][0]
    m = _connected(tmp_path, pg)
    assert m.mirror_local(db) > 0
    (row,) = pg.inserted["exit_shadow"]
    assert row["bid_at_signal"] == 0.91 and row["rule"] == "HOLD60"
