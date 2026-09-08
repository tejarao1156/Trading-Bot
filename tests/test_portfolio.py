"""Positions as a projection of fills, and replay safety after a crash."""
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import TRADING_TS, quote

SYM = "TSLA260918C00380000"


def fill(qty, price, *, fees=0.05, spread=0.15, ts=TRADING_TS) -> Fill:
    return Fill(occ_symbol=SYM, quantity=qty, price=price, fees=fees,
                filled_at=ts, spread_at_fill=spread)


@pytest.fixture()
def pf():
    return Portfolio(starting_cash=2000.0)


def test_opening_a_long_reduces_cash_and_records_cost(pf):
    pf.apply_fill(fill(1, 5.00))
    pos = pf.positions[SYM]
    assert pos.quantity == 1
    assert pos.avg_cost == 5.00
    assert pf.cash == pytest.approx(2000.0 - 500.0 - 0.05)


def test_adding_to_a_position_averages_the_cost(pf):
    pf.apply_fill(fill(1, 5.00))
    pf.apply_fill(fill(1, 7.00, ts=TRADING_TS + dt.timedelta(minutes=1)))
    pos = pf.positions[SYM]
    assert pos.quantity == 2
    assert pos.avg_cost == pytest.approx(6.00)


def test_closing_at_a_profit_realises_it(pf):
    pf.apply_fill(fill(1, 5.00))
    pf.apply_fill(fill(-1, 7.00, ts=TRADING_TS + dt.timedelta(minutes=5)))
    assert pf.realised_pnl == pytest.approx(200.0)
    assert not pf.positions[SYM].is_open
    assert pf.positions[SYM].closed_at is not None


def test_closing_at_a_loss_realises_it(pf):
    pf.apply_fill(fill(1, 5.00))
    pf.apply_fill(fill(-1, 4.00, ts=TRADING_TS + dt.timedelta(minutes=5)))
    assert pf.realised_pnl == pytest.approx(-100.0)


def test_partial_close_realises_only_the_closed_part(pf):
    pf.apply_fill(fill(2, 5.00))
    pf.apply_fill(fill(-1, 7.00, ts=TRADING_TS + dt.timedelta(minutes=5)))
    assert pf.realised_pnl == pytest.approx(200.0)
    assert pf.positions[SYM].quantity == 1
    assert pf.positions[SYM].avg_cost == pytest.approx(5.00)


def test_fees_reduce_cash_and_accumulate(pf):
    pf.apply_fill(fill(1, 5.00, fees=0.10))
    pf.apply_fill(fill(-1, 5.00, fees=0.12, ts=TRADING_TS + dt.timedelta(minutes=1)))
    assert pf.fees_paid == pytest.approx(0.22)


def test_a_round_trip_at_the_same_price_still_loses_the_fees(pf):
    """Costs are real even when the trade was flat."""
    pf.apply_fill(fill(1, 5.00, fees=0.10))
    pf.apply_fill(fill(-1, 5.00, fees=0.12, ts=TRADING_TS + dt.timedelta(minutes=1)))
    assert pf.cash < 2000.0
    assert pf.realised_pnl == pytest.approx(0.0)


# ------------------------------------------------------------- idempotency
def test_applying_the_same_fill_twice_is_ignored(pf):
    f = fill(1, 5.00)
    assert pf.apply_fill(f, fill_key="k") is True
    assert pf.apply_fill(f, fill_key="k") is False
    assert pf.positions[SYM].quantity == 1


def test_replay_is_pure_and_reproducible():
    """EC-86: replaying the ledger must not double-count or cause side effects."""
    broker = SimulatedBroker(clock=TRADING_TS)
    intent = OrderIntent(
        legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
        limit_price=6.0, submitted_at=TRADING_TS, profit_target=1000.0,
    )
    order = broker.submit(intent, "replay-1")

    a = Portfolio.replay(2000.0, [order])
    b = Portfolio.replay(2000.0, [order])
    assert a.cash == b.cash
    assert a.positions[order.fills[0].occ_symbol].quantity == 1

    # Replaying the same log into one portfolio twice changes nothing.
    a.apply_order(order)
    assert a.positions[order.fills[0].occ_symbol].quantity == 1


# ---------------------------------------------------------------- friction
def test_friction_accumulates_per_day(pf):
    pf.apply_fill(fill(1, 5.00, spread=0.20))
    day = TRADING_TS.astimezone(ET).date()
    assert pf.friction_spent(day) == pytest.approx(10.0)


def test_friction_is_tracked_separately_by_day(pf):
    pf.apply_fill(fill(1, 5.00, spread=0.20))
    tomorrow = TRADING_TS + dt.timedelta(days=1)
    pf.apply_fill(fill(1, 5.00, spread=0.20, ts=tomorrow))
    assert pf.friction_spent(TRADING_TS.astimezone(ET).date()) == pytest.approx(10.0)
    assert pf.friction_spent(tomorrow.astimezone(ET).date()) == pytest.approx(10.0)


# -------------------------------------------------------------- valuation
def test_equity_uses_marks_when_available(pf):
    pf.apply_fill(fill(1, 5.00))
    assert pf.equity({SYM: 7.00}) > pf.equity({SYM: 5.00})


def test_equity_falls_back_to_cost_when_unmarked(pf):
    pf.apply_fill(fill(1, 5.00))
    assert pf.equity() == pytest.approx(pf.cash + 500.0)


def test_unpriceable_positions_are_reported_not_guessed(pf):
    """Drives the frozen level: a bot that cannot price what it holds must not trade."""
    pf.apply_fill(fill(1, 5.00))
    assert pf.unpriceable() == [SYM]
    assert pf.unpriceable({SYM: 5.5}) == []


def test_closed_positions_are_not_reported_unpriceable(pf):
    pf.apply_fill(fill(1, 5.00))
    pf.apply_fill(fill(-1, 5.00, ts=TRADING_TS + dt.timedelta(minutes=1)))
    assert pf.unpriceable() == []


def test_unrealised_needs_a_mark(pf):
    pf.apply_fill(fill(1, 5.00))
    pos = pf.positions[SYM]
    assert pos.unrealised(None) is None
    assert pos.unrealised(6.00) == pytest.approx(100.0)
