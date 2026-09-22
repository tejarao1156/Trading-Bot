"""The residual column, and the numeric default an auditor named in advance.

Every order this desk sends carries a limit and comes back with a fill, and
until schema v8 nothing anywhere subtracted one from the other. Both numbers
were already in the store -- the limit on ``order_events.payload_json``, the
price on ``fill`` -- in two tables, never joined.

Before a line of it was written an auditor named the way it would go wrong:
*"the residual column is added with a numeric default."* That is not a
hypothetical. ``PlacedOrder.intent.limit_price`` is **not** this desk's limit on
every order: ``WebullBroker._describe``, the only producer of
``discovered=True``, builds the intent of a venue-discovered order with
``limit_price`` falling back to ``or 0.01`` *"purely so the dataclass can be
built"*, and says in the same docstring that **nothing may price off the intent
of a discovered order**.

So a discovered fill has no limit of ours at all, and two wrong answers were
available:

* ``0.0`` in the residual column, which reads as *filled exactly at the limit* --
  and five of the live ledger's 32 fills genuinely did that, so the invented
  zero is indistinguishable from a real measurement and drags every mean toward
  itself;
* the ``0.01`` placeholder as the limit, which on a $1.00 contract reports a
  residual of 99 cents -- the whole premium, booked as execution skill.

The touch has the identical shape one layer down. A fill the recorded option
book does not cover has no touch, and a book that has not been asked yet is a
third state again; ``0.0`` for either would say the venue handed over the entire
premium.

Every test here is named after one of those, and each was proven by reinstating
the defect and watching the named test fail.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import (
    fill_residuals,
    limit_placed_by_us,
    record_order,
    residual_of,
    residual_summary,
    settle_fill_touch,
)
from tests.test_risk_rules import TRADING_TS, quote

OCC = "TSLA260921P00355000"
FILLED_AT = dt.datetime(2026, 9, 18, 14, 16, 11, tzinfo=dt.UTC)


def order(key, *, qty, price, limit, discovered=False, venue="webull",
          at=FILLED_AT, meta=None, occ=OCC, fees=0.05):
    """One order and its single fill, as ``record_order`` receives them."""
    return PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key,
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                           quantity=abs(qty), limit_price=limit,
                           submitted_at=TRADING_TS, profit_target=1000.0,
                           meta=meta or {}),
        submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=fees,
                    filled_at=at, venue=venue)],
        venue=venue, discovered=discovered)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    # No parquet directory: this ledger has no recorded book of its own, which
    # is the state every touch column must read as unknown rather than zero.
    migrate(conn)
    return conn


def row_for(conn, key):
    return next(r for r in fill_residuals(conn) if r["fill_key"].startswith(key))


# --------------------------------------------------------------- the limit
def test_a_venue_discovered_fill_stores_a_null_limit_not_the_placeholder(ledger):
    """The defect exactly as the auditor described it.

    The discovered order below carries ``limit_price=0.01`` on its intent --
    the literal fallback ``WebullBroker._describe`` writes -- and fills at
    $1.00. Reading the intent would report a 99-cent improvement on a $1.00
    contract: $99 of execution skill, invented, on an order this process never
    placed.
    """
    record_order(ledger, order("discovered", qty=1, price=1.00, limit=0.01,
                               discovered=True,
                               meta={"reconciled": True,
                                     "client_order_id": "ABC"}))
    row = row_for(ledger, "discovered")
    assert row["limit"] is None, (
        "a discovered order's placeholder limit was stored as this desk's limit")
    assert row["limit_residual"] is None, (
        "a fill with no limit of ours was given a residual anyway")


def test_a_null_limit_is_not_a_zero_limit_in_the_stored_column(ledger):
    """NULL and 0.0 are different rows, and SQLite will hold either.

    Asserted against the column itself rather than against the reader, because
    a reader that maps 0.0 back to ``None`` would hide the defect while the
    stored record stayed wrong for every future consumer -- the mirror, a
    backtest, a script.
    """
    record_order(ledger, order("discovered", qty=1, price=1.00, limit=0.01,
                               discovered=True, meta={"reconciled": True}))
    stored = ledger.execute(
        "SELECT limit_price, limit_residual FROM fill").fetchone()
    assert stored["limit_price"] is None and stored["limit_residual"] is None, (
        f"the ledger holds {tuple(stored)} where it must hold two NULLs")


def test_a_fill_that_landed_exactly_on_the_limit_is_not_the_unknown_one(ledger):
    """The two cases the numeric default makes identical, side by side.

    ``exact`` filled at its limit: a residual of 0.0, which is a measurement.
    ``discovered`` has no limit at all. A column that writes 0.0 for the second
    cannot tell them apart, and every mean over the population then contains a
    number nobody measured.
    """
    record_order(ledger, order("exact", qty=1, price=1.01, limit=1.01))
    record_order(ledger, order("discovered", qty=1, price=1.00, limit=0.01,
                               discovered=True, meta={"reconciled": True}))
    summary = residual_summary(fill_residuals(ledger))
    assert summary["at_limit"] == 1, "the fill that landed on its limit was lost"
    assert summary["limit_unknown"] == 1, "the fill with no limit was counted"
    assert summary["limit_known"] == 1
    # One fill in the mean, not two. A zero averaged in would halve it.
    assert summary["limit_residual_mean_usd"] == 0.0
    assert summary["fills"] == 2


def test_a_mean_over_no_known_limit_is_none_and_not_a_confident_zero(ledger):
    """An empty population has no mean. ``0.0`` would read as a measurement."""
    record_order(ledger, order("discovered", qty=1, price=1.00, limit=0.01,
                               discovered=True, meta={"reconciled": True}))
    summary = residual_summary(fill_residuals(ledger))
    assert summary["limit_residual_mean_usd"] is None
    assert summary["buy_residual_mean_usd"] is None
    assert summary["sell_residual_mean_usd"] is None


def test_the_sign_of_a_residual_is_favourable_positive_on_both_sides():
    """One definition, or the buys and the sells cannot be added together.

    A buy that filled below the reference and a sell that filled above it are
    both improvements. Signing them by ``reference - price`` on both sides
    makes a good sell look like a bad one and the total meaningless.
    """
    assert residual_of(1, 1.10, 1.00) == pytest.approx(0.10)
    assert residual_of(-1, 0.90, 1.00) == pytest.approx(0.10)
    assert residual_of(1, 1.00, 1.10) == pytest.approx(-0.10)
    assert residual_of(-1, 1.10, 1.00) == pytest.approx(-0.10)
    # Unknown, and a quantity with no side, are both None -- never 0.0.
    assert residual_of(1, None, 1.00) is None
    assert residual_of(0, 1.10, 1.00) is None


def test_a_non_finite_limit_is_unknown_rather_than_subtracted():
    """NaN and infinity are not references. Subtracting them poisons the total."""
    assert limit_placed_by_us(order("nan", qty=1, price=1.0,
                                    limit=float("nan"))) is None
    assert limit_placed_by_us(order("inf", qty=1, price=1.0,
                                    limit=float("inf"))) is None
    assert limit_placed_by_us(order("none", qty=1, price=1.0, limit=None)) is None
    assert limit_placed_by_us(order("real", qty=1, price=1.0, limit=1.25)) == 1.25


# --------------------------------------------------------------- the touch
def test_a_book_that_does_not_cover_a_fill_leaves_the_touch_null(ledger, tmp_path):
    """No recorded book at all, and every touch column must still be honest."""
    record_order(ledger, order("plain", qty=1, price=1.00, limit=1.10))
    empty = tmp_path / "parquet"
    empty.mkdir()
    settle_fill_touch(ledger, parquet_dir=empty,
                      now=dt.datetime(2026, 9, 19, 20, 0, tzinfo=dt.UTC))
    row = row_for(ledger, "plain")
    assert row["touch"] is None and row["touch_residual"] is None
    stored = ledger.execute(
        "SELECT touch_price, touch_residual FROM fill").fetchone()
    assert stored["touch_price"] is None and stored["touch_residual"] is None


def test_a_book_never_asked_is_not_a_book_that_answered_nothing(ledger):
    """Three states, not two, and the middle one is the one that gets lost.

    *Covered*, *asked and not covered*, and *not yet asked* license different
    readings: the third says the figure will improve at the next start, and
    folding it into the second tells an operator the book has nothing when it
    simply has not been consulted.
    """
    record_order(ledger, order("plain", qty=1, price=1.00, limit=1.10))
    before = residual_summary(fill_residuals(ledger))
    assert before["touch_unasked"] == 1 and before["touch_uncovered"] == 0

    settle_fill_touch(ledger, parquet_dir="/nonexistent-book-directory")
    still = residual_summary(fill_residuals(ledger))
    assert still["touch_unasked"] == 1, (
        "a settlement that found no book must not claim it asked")
