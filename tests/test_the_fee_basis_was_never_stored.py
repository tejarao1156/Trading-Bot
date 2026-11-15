"""``Fill.fee_basis`` was stamped on every live fill and stored nowhere (G-VENUE-2b).

``WebullBroker._fills_from_row`` has labelled each live fill ``"venue_recorded"``
(the venue's own itemised ``fees`` rows) or ``"modelled"`` (the fee schedule) on
every poll cycle since EXV-1.4. The ``fill`` table had no column for it and
``trades.record_order`` wrote ``fees`` alone, so the label died at the end of the
cycle: nothing stored, nothing replayed, and every fee in the ledger was
quoted with no word on whether the venue or the model had said it. The EXV-4a-
FOLLOW review (concern 4) found 0 readers in ``src`` and 0 mentions in 183
order-event payloads. "Data provenance travels with every result."

This is **record-only**: the label never changes a number. Rows written before
the column read ``None``, never ``"modelled"`` (unknown is not zero), the
simulator stamps nothing (so its fills store NULL), and the historical $0.48 is
not rewritten.
"""
import datetime as dt
import pathlib

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.timeto import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage import db as dbmod
from tbot.storage.db import connect, has_column, migrate
from tbot.storage.postgres import declared_columns, to_postgres_schema
from tbot.storage.trades import (
    fill_residuals,
    load_fills,
    rebuild_portfolio,
    record_order,
)
from tests.test_broker import TRADING_TS as SIM_TS
from tests.test_broker import intent as sim_intent
from tests.test_exv1_fill_epoch_and_fees import (
    TRADING_TS as WEBULL_TS,
)
from tests.test_exv1_fill_epoch_and_fees import (
    broker as webull_broker,
)
from tests.test_exv1_fill_epoch_and_fees import (
    intent as webull_intent,
)
from tests.test_risk_rules import quote
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    LIVE_FILLED_BUY,
)

OCC = "TSLA260918C00380000"
SCHEMA_SQL = pathlib.Path(dbmod.__file__).with_name("schema.sql")


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _order(key: str, *, fee_basis, fees=0.05, at=None, venue="webull") -> PlacedOrder:
    submitted = dt.datetime(2026, 9, 15, 9, 54, tzinfo=ET)
    at = at or dt.datetime(2026, 9, 15, 9, 55, tzinfo=ET)
    return PlacedOrder(
        order_id=f"wb-{key}", idempotency_key=key, status=OrderStatus.FILLED,
        intent=OrderIntent(
            legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
            limit_price=1.00, submitted_at=submitted, profit_target=1000.0),
        submitted_at=submitted,
        fills=[Fill(occ_symbol=OCC, quantity=1, price=1.00, fees=fees,
                    filled_at=at, spread_at_fill=0.04, venue=venue,
                    fee_basis=fee_basis)],
        venue=venue)


def _stored(ledger):
    return [r[0] for r in ledger.execute(
        "SELECT fee_basis FROM fill ORDER BY fill_id")]


def _drop_the_column(ledger):
    """The ledger as it stood at v10: a fill table with no ``fee_basis``."""
    ledger.execute("ALTER TABLE fill DROP COLUMN fee_basis")
    assert not has_column(ledger, "fill", "fee_basis")


# --------------------------------------------------- the label was not kept
def test_the_fee_basis_label_was_never_stored(ledger):
    """Both labels the live adapter writes survive a round trip through the
    ledger, on the row and through ``load_fills`` (which replay reads)."""
    at1 = dt.datetime(2026, 9, 15, 9, 55, tzinfo=ET)
    at2 = dt.datetime(2026, 9, 15, 9, 56, tzinfo=ET)
    assert record_order(ledger, _order("k1", fee_basis="venue_recorded", at=at1))
    assert record_order(ledger, _order("k2", fee_basis="modelled", fees=0.0575,
                                       at=at2))

    assert _stored(ledger) == ["venue_recorded", "modelled"]
    labels = [f.fee_basis for _oid, _key, f in load_fills(ledger)]
    assert labels == ["venue_recorded", "modelled"], (
        "the label was stamped on the fill and lost on the way to the ledger")


def test_a_fill_that_never_said_where_its_fee_came_from_stores_none(ledger):
    """The simulator and every pre-label caller leave ``fee_basis`` unset. Unset
    is stored as NULL and read back as ``None``: the label is only ever what a
    producer wrote."""
    assert record_order(ledger, _order("k1", fee_basis=None))

    assert _stored(ledger) == [None]
    assert load_fills(ledger)[0][2].fee_basis is None


def test_the_simulator_stamped_a_fee_basis_on_its_fills(ledger):
    """Per venue: the label belongs to the adapter that read a venue's rows. The
    simulator has no venue figure and says nothing, so its fills store NULL."""
    order = SimulatedBroker(clock=SIM_TS).submit(sim_intent(limit_price=3.0), "k")
    assert order.fills, "the simulated order did not fill"
    assert all(f.fee_basis is None for f in order.fills)

    assert record_order(ledger, order)

    assert _stored(ledger) == [None] * len(order.fills)


def test_the_adapters_own_label_reached_the_ledger_not_just_a_hand_built_fill(ledger):
    """The writer is the adapter, not a test: a captured live row, read by
    ``WebullBroker._fills_from_row`` the way every poll cycle reads it, and
    handed to ``record_order`` the way the engine's order sink does. With no
    commission the venue's own itemised fee is the booking
    (``venue_recorded``); with one configured it is modelled."""
    for commission, key, want in ((None, "live-1", "venue_recorded"),
                                  (0.65, "live-2", "modelled")):
        broker = webull_broker(commission_per_contract=commission)
        fills = broker._fills_from_row(LIVE_FILLED_BUY, webull_intent(),
                                       OrderStatus.FILLED, WEBULL_TS, "f" * 32)
        assert [f.fee_basis for f in fills] == [want]
        order = PlacedOrder(
            order_id=f"wb-{key}", idempotency_key=key, status=OrderStatus.FILLED,
            intent=webull_intent(), submitted_at=WEBULL_TS, fills=fills,
            venue="webull")

        assert record_order(ledger, order)

    assert _stored(ledger) == ["venue_recorded", "modelled"]
    assert [f.fee_basis for _o, _k, f in load_fills(ledger)] == [
        "venue_recorded", "modelled"]


# ------------------------------------------------- unknown is not 'modelled'
def test_a_ledger_without_the_fee_basis_column_reads_none_not_modelled(ledger):
    """A row written before the label existed (here, inserted without it) reads
    ``None``. Reading it as ``"modelled"`` would be a claim about where the
    fee came from, made on no evidence -- and 40 of the 88 live fills were in
    fact the venue's own figure."""
    assert record_order(ledger, _order("k1", fee_basis="venue_recorded"))
    ledger.execute("UPDATE fill SET fee_basis = NULL")

    [(_oid, _key, fill)] = load_fills(ledger)

    assert fill.fee_basis is None
    assert fill_residuals(ledger)[0]["fee_basis"] is None


def test_an_unmigrated_ledger_reported_a_flat_book_when_the_column_was_missing(ledger):
    """An archived ledger opened by a script that never migrated has no
    ``fee_basis`` column. ``load_fills`` catches ``sqlite3.Error`` and answers
    ``[]``, so a SELECT naming the missing column would report every recorded
    fill as a flat account, in silence. The column is asked for, not assumed."""
    assert record_order(ledger, _order("k1", fee_basis="venue_recorded"))
    _drop_the_column(ledger)

    rows = load_fills(ledger, strict=True)

    assert len(rows) == 1, "the fills vanished from the book"
    assert rows[0][2].fee_basis is None
    assert rows[0][2].quantity == 1 and rows[0][2].fees == pytest.approx(0.05)


def test_the_fill_residuals_reader_read_a_ledger_without_the_column_as_empty(ledger):
    """The same reader is reached from a web request: a column that is not
    there must not turn the venue panel's fills into an empty list."""
    assert record_order(ledger, _order("k1", fee_basis="venue_recorded"))
    _drop_the_column(ledger)

    rows = fill_residuals(ledger)

    assert len(rows) == 1
    assert rows[0]["fee_basis"] is None
    assert rows[0]["fees"] == pytest.approx(0.05)


# ----------------------------------------------------------- the migration
def test_migrating_an_old_ledger_invented_a_label_for_the_rows_it_already_held(ledger):
    """The migration is additive and defaultless: a ledger at v10 gains the
    column, every row it already held reads NULL, and a second ``migrate`` is a
    no-op."""
    assert record_order(ledger, _order("k1", fee_basis="venue_recorded"))
    _drop_the_column(ledger)
    ledger.execute("DELETE FROM schema_version WHERE version >= 11")

    assert migrate(ledger) == dbmod.SCHEMA_VERSION

    assert dbmod.SCHEMA_VERSION >= 11
    assert has_column(ledger, "fill", "fee_basis")
    assert _stored(ledger) == [None], "a migration invented a label for old rows"
    assert ledger.execute(
        "SELECT COUNT(*) FROM schema_version WHERE version = ?",
        (dbmod.SCHEMA_VERSION,)).fetchone()[0] == 1
    assert migrate(ledger) == dbmod.SCHEMA_VERSION      # idempotent
    # `pragma table_info` shows no default: a default would answer for old rows.
    info = {r[1]: r for r in ledger.execute("PRAGMA table_info(fill)")}
    assert info["fee_basis"][4] is None and info["fee_basis"][3] == 0


def _fill_table(conn):
    """The ``fill`` table as SQLite declares it: ``(name, type, notnull, default,
    pk)`` per column, in order. ``cid`` is left out, it is only a position."""
    return [tuple(r)[1:] for r in conn.execute("PRAGMA table_info(fill)")]


def test_a_fresh_ledger_is_already_at_the_current_version(ledger, tmp_path):
    """A new install and an upgraded one must end on the same ``fill`` table, at
    the version that has the column.

    A new install builds the table from ``schema.sql``; an upgraded ledger gets
    the column from ``_migrate_v11``. The two paths are written twice, and the
    other tests here look at the upgraded one only (a default added to
    ``schema.sql`` alone was caught by none of them). Ways to get it wrong:

    * ``schema.sql`` declaring a default (``DEFAULT 'modelled'``): a producer
      that leaves the label out, an older script or a hand ``INSERT``, then reads
      back as ``modelled`` on every fresh ledger and as NULL on every upgraded
      one -- a claim about where a fee came from, made on no evidence;
    * ``schema.sql`` declaring a different type or ``NOT NULL``, so the two
      ledgers diverge and a pre-label writer is refused;
    * ``_migrate_v11`` adding the column differently, or not at all;
    * the version recorded for a fresh ledger lagging ``SCHEMA_VERSION``, or
      ``SCHEMA_VERSION`` itself not moving with the column.
    """
    # The version: fresh ledgers carry the one that includes the column.
    assert dbmod.SCHEMA_VERSION >= 11, "the column has no version that adds it"
    assert ledger.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] \
        == dbmod.SCHEMA_VERSION
    assert migrate(ledger) == dbmod.SCHEMA_VERSION            # and re-running is a no-op
    assert ledger.execute("SELECT COUNT(*) FROM schema_version WHERE version = ?",
                          (dbmod.SCHEMA_VERSION,)).fetchone()[0] == 1

    # The column, as a new install declares it: nullable TEXT, no default.
    assert has_column(ledger, "fill", "fee_basis")
    [column] = [c for c in _fill_table(ledger) if c[0] == "fee_basis"]
    assert column == ("fee_basis", "TEXT", 0, None, 0), (
        f"schema.sql declares {column!r}; a default or NOT NULL here answers for "
        "rows whose producer never said where the fee came from")

    # The same table as an upgrade from v10 arrives at.
    upgraded = connect(tmp_path / "upgraded.sqlite3")
    try:
        migrate(upgraded)
        _drop_the_column(upgraded)
        upgraded.execute("DELETE FROM schema_version WHERE version >= 11")
        assert migrate(upgraded) == dbmod.SCHEMA_VERSION
        assert _fill_table(upgraded) == _fill_table(ledger), (
            "a fresh ledger and an upgraded one disagree about the fill table")
    finally:
        upgraded.close()


def test_the_postgres_mirror_never_heard_of_the_fee_basis_column():
    """The mirror learns its columns from ``schema.sql`` (``declared_columns``).
    A column it has never heard of is dropped from the copy, so the label would
    be stored locally and absent from the one copy that survives a dead disk."""
    declared = declared_columns(to_postgres_schema(SCHEMA_SQL.read_text()))

    assert "fee_basis" in [name for name, _type in declared["fill"]]


# ---------------------------------------------------- restart and replay
def test_a_replay_carried_the_label_and_the_book_does_not_depend_on_it(tmp_path):
    """Replay is pure and the label is only a label: the rebuilt book is the same
    to the cent with the labels on the rows and with none, and ``load_fills``
    hands the label back to whoever reads it."""
    books = {}
    for name, (a, b) in {"labelled": ("venue_recorded", "modelled"),
                         "unlabelled": (None, None)}.items():
        conn = connect(tmp_path / f"{name}.sqlite3")
        migrate(conn)
        try:
            assert record_order(conn, _order(
                "k1", fee_basis=a, at=dt.datetime(2026, 9, 15, 9, 55, tzinfo=ET)))
            assert record_order(conn, _order(
                "k2", fee_basis=b, fees=0.0575,
                at=dt.datetime(2026, 9, 15, 9, 56, tzinfo=ET)))
            book = rebuild_portfolio(conn, 2000.0)
            books[name] = (book.cash, book.positions[OCC].quantity, book.fees_paid,
                           [f.fee_basis for _o, _k, f in load_fills(conn)])
        finally:
            conn.close()

    assert books["labelled"][:3] == books["unlabelled"][:3]
    assert books["labelled"][3] == ["venue_recorded", "modelled"]
    assert books["unlabelled"][3] == [None, None]


def test_a_second_report_of_the_same_fill_cannot_rewrite_its_label(ledger):
    """Idempotent on the fill's natural key: the poll that reads the same order
    again every cycle must not overwrite what the first read stored."""
    at = dt.datetime(2026, 9, 15, 9, 55, tzinfo=ET)
    assert record_order(ledger, _order("k1", fee_basis="venue_recorded", at=at))
    assert record_order(ledger, _order("k1", fee_basis="modelled", at=at))

    assert _stored(ledger) == ["venue_recorded"]


# --------------------------------------------- the reader that shows it
def test_the_fill_residuals_reader_serves_the_fee_basis_the_dashboard_can_show(ledger):
    """The dict ``trades.py`` serves for each fill carries the label; the
    dashboard's fills list (``web/api.py``, the display group's) reads it from
    here."""
    assert record_order(ledger, _order("k1", fee_basis="venue_recorded"))

    [row] = fill_residuals(ledger)

    assert row["fee_basis"] == "venue_recorded"
    assert row["fees"] == pytest.approx(0.05)
