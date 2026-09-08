"""Simulator fidelity and the crash-recovery invariants."""
import datetime as dt

import pytest

from tbot.broker.base import OrderStatus
from tbot.broker.fees import SCHEDULES, round_trip_fees, schedule_for
from tbot.broker.simulator import SimulatedBroker
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_risk_rules import TRADING_TS, quote


def intent(**kw) -> OrderIntent:
    base = dict(
        legs=[Leg(quote=quote(), side=Side.BUY)],
        quantity=1, limit_price=1.50, submitted_at=TRADING_TS, profit_target=1000.0,
    )
    base.update(kw)
    return OrderIntent(**base)


@pytest.fixture()
def broker():
    return SimulatedBroker(clock=TRADING_TS)


# --------------------------------------------------------------------- fees
def test_fee_schedule_is_keyed_by_trade_date():
    """EC: the SEC rate changed in April 2026; a constant would go stale."""
    assert schedule_for(dt.date(2026, 1, 15)).sec_per_million_sell == 0.0
    assert schedule_for(dt.date(2026, 6, 1)).sec_per_million_sell == 20.60


def test_finra_rate_steps_up_in_2027():
    assert schedule_for(dt.date(2026, 6, 1)).taf_per_contract_sell == 0.00329
    assert schedule_for(dt.date(2027, 6, 1)).taf_per_contract_sell == 0.00390


def test_schedules_are_ordered_and_dated():
    dates = [s.effective_from for s in SCHEDULES]
    assert dates == sorted(dates)


def test_no_schedule_before_the_first_effective_date():
    with pytest.raises(ValueError):
        schedule_for(dt.date(2020, 1, 1))


def test_fees_are_a_rounding_error_next_to_the_spread():
    """Measured: $0.09-0.12 per single-leg round trip against $20-45 of bid-ask."""
    fees = round_trip_fees(contracts=1, legs=1, premium_per_contract=1.40,
                           trade_date=dt.date(2026, 9, 3))
    assert 0.05 < fees < 0.20


# ---------------------------------------------------------------- execution
def test_fill_crosses_the_spread_against_us_never_the_mid(broker):
    """A simulator that fills at mid produces a strategy that dies live."""
    q = quote()
    order = broker.submit(intent(), "k1")
    assert order.status is OrderStatus.FILLED
    assert order.fills[0].price > q.mid


def test_crossing_can_be_stressed_to_full_spread():
    q = quote()
    b = SimulatedBroker(crossing=1.0, clock=TRADING_TS)
    order = b.submit(intent(limit_price=3.0), "k")
    assert order.fills[0].price == pytest.approx(q.ask)


def test_a_limit_that_does_not_reach_the_market_rests_unfilled(broker):
    order = broker.submit(intent(limit_price=1.30), "k2")
    assert order.status is OrderStatus.ACCEPTED
    assert order.fills == []


def test_order_size_is_capped_by_quoted_size():
    """A $2,000 account does not fill 500 contracts against a 3-lot offer."""
    small = quote(ask_size=3)
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(intent(legs=[Leg(quote=small, side=Side.BUY)], quantity=500), "k3")
    assert order.filled_quantity == 3
    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert order.leaves_quantity == 497


def test_partial_fills_are_produced_when_configured():
    """EC-68: the paper venue partially fills, so the code must have seen one."""
    b = SimulatedBroker(partial_fill_ratio=0.5, clock=TRADING_TS)
    order = b.submit(intent(legs=[Leg(quote=quote(ask_size=100), side=Side.BUY)],
                            quantity=10), "k4")
    assert 0 < order.filled_quantity < 10
    assert order.status is OrderStatus.PARTIALLY_FILLED


def test_fees_are_deducted_even_though_paper_charges_none(broker):
    order = broker.submit(intent(), "k5")
    assert order.total_fees > 0


def test_no_two_sided_quote_is_rejected_not_guessed(broker):
    order = broker.submit(intent(legs=[Leg(quote=quote(bid=0.0), side=Side.BUY)]), "k6")
    assert order.status is OrderStatus.REJECTED
    assert "two-sided" in order.reject_reason


def test_zero_size_is_rejected():
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(intent(legs=[Leg(quote=quote(ask_size=0), side=Side.BUY)]), "k7")
    assert order.status is OrderStatus.REJECTED


# ------------------------------------------------------------- idempotency
def test_resubmitting_the_same_key_returns_the_same_order(broker):
    """EC-71: a retry after an unknown outcome must not duplicate."""
    a = broker.submit(intent(), "same-key")
    b = broker.submit(intent(), "same-key")
    assert a.order_id == b.order_id
    assert len(broker.reconcile()) == 1


def test_different_keys_create_different_orders(broker):
    a = broker.submit(intent(), "k-a")
    b = broker.submit(intent(), "k-b")
    assert a.order_id != b.order_id
    assert len(broker.reconcile()) == 2


def test_reconcile_reports_what_the_venue_believes(broker):
    broker.submit(intent(), "r1")
    broker.submit(intent(limit_price=5.0), "r2")
    orders = broker.reconcile()
    assert len(orders) == 2
    assert {o.idempotency_key for o in orders} == {"r1", "r2"}


def test_cancel_is_idempotent_on_a_terminal_order(broker):
    order = broker.submit(intent(), "c1")
    once = broker.cancel(order.order_id)
    twice = broker.cancel(order.order_id)
    assert once.status is twice.status


def test_cancelling_an_unknown_order_raises(broker):
    from tbot.broker.base import BrokerError

    with pytest.raises(BrokerError):
        broker.cancel("does-not-exist")


# ------------------------------------------------------------- spread fills
def test_a_spread_fills_both_legs_with_opposite_signs(broker):
    lo = quote(strike=380.0)
    hi = quote(strike=400.0, occ_symbol="TSLA260918C00400000", bid=0.60, ask=0.62)
    order = broker.submit(
        intent(legs=[Leg(quote=lo, side=Side.BUY), Leg(quote=hi, side=Side.SELL)],
               limit_price=2.0),
        "s1",
    )
    assert order.status is OrderStatus.FILLED
    assert len(order.fills) == 2
    assert order.fills[0].quantity > 0 > order.fills[1].quantity


def test_realised_cost_is_a_debit_for_a_long_position(broker):
    order = broker.submit(intent(), "cost1")
    assert broker.realised_cost(order) < 0


def test_divergence_is_recorded_when_a_repriced_estimate_is_supplied(broker):
    i = intent(meta={"repriced": {"TSLA260918C00380000": 1.38}})
    order = broker.submit(i, "d1")
    assert order.fills[0].divergence is not None


def test_divergence_is_none_without_an_estimate(broker):
    order = broker.submit(intent(), "d2")
    assert order.fills[0].divergence is None


# ------------------------------------------- unknown versus zero size
def test_unknown_size_is_not_treated_as_zero_size():
    """Regression, found in a live run. Yahoo publishes no bid/ask sizes, so
    every order was refused for having zero size available. Unknown liquidity
    and no liquidity are different facts.
    """
    import dataclasses

    unknown = dataclasses.replace(quote(), bid_size=None, ask_size=None)
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(intent(legs=[Leg(quote=unknown, side=Side.BUY)]), "u1")
    assert order.status is OrderStatus.FILLED
    assert order.filled_quantity == 1


def test_unknown_size_is_capped_pessimistically_not_treated_as_unlimited():
    """Unknown liquidity must never become assumed liquidity."""
    import dataclasses

    unknown = dataclasses.replace(quote(), bid_size=None, ask_size=None)
    b = SimulatedBroker(clock=TRADING_TS, assumed_size_when_unknown=1)
    order = b.submit(
        intent(legs=[Leg(quote=unknown, side=Side.BUY)], quantity=50), "u2")
    assert order.filled_quantity == 1
    assert order.leaves_quantity == 49


def test_an_explicit_zero_size_is_still_refused():
    """A published zero is a real fact and must still block the order."""
    import dataclasses

    empty = dataclasses.replace(quote(), ask_size=0.0)
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(intent(legs=[Leg(quote=empty, side=Side.BUY)]), "u3")
    assert order.status is OrderStatus.REJECTED


def test_a_quote_reports_whether_sizes_are_known():
    import dataclasses

    assert quote().sizes_known
    assert not dataclasses.replace(quote(), ask_size=None).sizes_known
