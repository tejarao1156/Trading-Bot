"""Simulator fidelity and the crash-recovery invariants."""
import datetime as dt

import pytest

from tbot.broker.base import OrderStatus
from tbot.broker.fees import (
    SCHEDULES,
    commission_per_contract,
    round_trip_fees,
    schedule_for,
    set_commission_per_contract,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_risk_rules import TRADING_TS
from tests.test_risk_rules import quote as _clean_quote


def quote(**kw):
    """The contract these tests were written against: bid 1.38, ask 1.42 (a $0.04 spread).

    The shared ``quote()`` was narrowed to 1.39 / 1.41 on 2026-10-05 so that a "clean" order
    clears the operator's cost gate (multiple 4, a $12 quick-profit tier: friction over $3.00 is
    refused). This file is about fill pricing and the shadow row's recorded quote, not about the
    gate, and its numbers are the wider spread's, so it states them.
    """
    return _clean_quote(**{"bid": 1.38, "ask": 1.42, **kw})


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


@pytest.fixture()
def commission():
    """Set the commission and put it back afterwards.

    The default is process-wide, because it comes from config once at startup
    rather than per order. A test that changed it and walked away would reprice
    every later test in the session.
    """
    before = commission_per_contract()
    yield set_commission_per_contract
    set_commission_per_contract(before)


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


def test_crossing_one_pays_the_displayed_ask():
    """This is now the default, not a stress setting: crossing multiplies the
    half spread, so 1.0 is one half spread of concession, which is what
    round_trip_friction charges each way.
    """
    q = quote()
    b = SimulatedBroker(crossing=1.0, clock=TRADING_TS)
    order = b.submit(intent(limit_price=3.0), "k")
    assert order.fills[0].price == pytest.approx(q.ask)


def test_crossing_can_be_stressed_beyond_the_displayed_quote():
    """The knob still goes further, for the case where the displayed book is
    not the book that fills.
    """
    q = quote()
    b = SimulatedBroker(crossing=2.0, clock=TRADING_TS)
    order = b.submit(intent(limit_price=3.0), "k-stress")
    assert order.fills[0].price > q.ask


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


# ------------------------------------------------- limits in both directions
def test_a_sell_below_its_limit_does_not_fill():
    """Regression. The limit test compared a *signed* net against a positive
    limit, and a lone sell leg nets about -1.38, which is never greater than a
    limit of 1.40. Every exit therefore filled whatever limit the engine chose,
    so exit fill probability was 100% by construction and every exit rule
    downstream was measured against a number the simulator had invented. 1.40 is
    exactly what ``engine._exit_limit`` offers on this quote when the exit is not
    urgent: the mid, rounded down to the tick, a full cent above the bid.
    """
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(
        intent(legs=[Leg(quote=quote(), side=Side.SELL)], limit_price=1.40),
        "sell-above-the-bid",
    )
    assert order.status is OrderStatus.ACCEPTED
    assert order.fills == []


def test_a_sell_at_the_bid_fills():
    """The other half of the same rule: a limit the market does reach fills."""
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(
        intent(legs=[Leg(quote=quote(), side=Side.SELL)], limit_price=1.38),
        "sell-at-the-bid",
    )
    assert order.status is OrderStatus.FILLED
    assert order.fills[0].price == pytest.approx(1.38)
    assert order.fills[0].quantity == -1


def test_a_buy_above_its_limit_does_not_fill():
    """A limit one cent under the ask is not a fill, however close it looks."""
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(intent(limit_price=1.41), "buy-under-the-ask")
    assert order.status is OrderStatus.ACCEPTED
    assert order.fills == []


def test_a_fill_never_beats_the_displayed_quote():
    """On 1.38/1.42 the old default filled a buy at 1.41 and a sell at 1.39,
    because ``crossing`` multiplies the *half* spread and defaulted to 0.5. That
    is a quarter spread, $1 per contract of unearned price improvement on each
    side, granted by the one component whose purpose is to assume the worst.
    """
    q = quote()
    b = SimulatedBroker(clock=TRADING_TS)
    buy = b.submit(intent(limit_price=2.00), "quote-buy")
    sell = b.submit(intent(legs=[Leg(quote=q, side=Side.SELL)], limit_price=1.00),
                    "quote-sell")
    assert buy.fills[0].price >= q.ask
    assert sell.fills[0].price <= q.bid


def test_the_simulator_charges_what_round_trip_friction_reports():
    """The fill model and the risk gate must price the same trade identically.

    ``OptionQuote.round_trip_friction()`` charges the full 0.04 spread on this
    quote, $4.00 a contract, and the cost gates are calibrated on it. At
    crossing=0.5 the simulator took $2.00, exactly half, so every gate was set
    against a cost the fill model quietly rebated.
    """
    q = quote()
    b = SimulatedBroker(clock=TRADING_TS)
    buy = b.submit(intent(limit_price=2.00), "friction-buy")
    sell = b.submit(intent(legs=[Leg(quote=q, side=Side.SELL)], limit_price=1.00),
                    "friction-sell")
    conceded = (buy.fills[0].price - q.mid) + (q.mid - sell.fills[0].price)
    assert conceded * 100.0 == pytest.approx(q.round_trip_friction())


def _repriced(q, theo, buffer=0.30):
    """A repriced quote whose band is wide enough not to be the thing under test."""
    from tbot.compute.repricer import RepricedQuote

    return RepricedQuote(
        occ_symbol=q.occ_symbol, theo=theo, delta=0.45, gamma=0.01, iv_used=0.45,
        spot_used=380.0, stale_bid=q.bid, stale_ask=q.ask, staleness_s=900.0,
        buffer=buffer,
    )


def test_the_repriced_limit_reaches_the_price_this_simulator_fills_at():
    """The named mistake: the repricer crossed half of what the simulator charges.

    ``marketable_limit`` promises "the limit needed to actually fill". It asked
    for the mid plus *half* of the half-spread while ``_fill_price`` charges the
    whole half-spread -- the displayed ask -- so the limit landed short and the
    order rested. Both numbers are called ``crossing`` and they meant different
    things.

    Measured across the 4,505 repriceable contracts in the 2026-09-03 Cboe
    capture: 4,369 were given a limit and only 113 of them, 2.6%, reached the
    ask. The other 4,256 would have rested forever while the strategy believed
    it was in the market -- so they never fill, never resolve, never become
    lessons, and never reach the thirty-observation sample floor.

    The simulator is not the side that moves. Its crossing of 1.0 is what
    ``OptionQuote.round_trip_friction()`` charges and what every cost gate is
    calibrated against; lowering it would hand back half the spread and is
    exactly the flattery this module exists to refuse.
    """
    q = quote()                                   # 1.38 / 1.42
    rp = _repriced(q, theo=1.40)
    limit = rp.marketable_limit("buy")
    assert limit is not None
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(intent(limit_price=limit), "repriced-buy")
    assert order.status is OrderStatus.FILLED, (
        f"limit {limit} did not reach the simulator's fill price {q.ask}")
    assert order.fills[0].price == pytest.approx(q.ask)


def test_a_repriced_limit_above_fair_value_is_still_refused():
    """Crossing more must not become paying more than the contract is worth.

    The band, not the crossing, is what stops the bot paying up: on a $0.30 band
    the ask is inside it and the limit is issued, on a $0.005 band it is not and
    ``None`` comes back. Refusing is a normal outcome and the bot does not trade
    it (PRD 3.3).
    """
    q = quote()
    assert _repriced(q, theo=1.40, buffer=0.30).marketable_limit("buy") == pytest.approx(1.42)
    assert _repriced(q, theo=1.40, buffer=0.005).marketable_limit("buy") is None


def test_a_repriced_sell_limit_reaches_the_bid():
    """The exit side of the same mistake: a sell short of the bid rests too."""
    q = quote()
    rp = _repriced(q, theo=1.40)
    limit = rp.marketable_limit("sell")
    assert limit is not None
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(
        intent(legs=[Leg(quote=q, side=Side.SELL)], limit_price=limit), "repriced-sell")
    assert order.status is OrderStatus.FILLED
    assert order.fills[0].price == pytest.approx(q.bid)


def test_a_non_strict_xfail_hid_a_filled_spread_reading_zero_units_filled(broker):
    """A filled 1x1 spread is one unit of the order filled, not zero.

    This was a non-strict ``xfail`` over ``filled_quantity == 1``: it reported
    XFAIL while the defect stood and would have reported XPASS once it was
    fixed, so it could not fail the suite either way (BLIND-RUN-REST #67).
    ``filled_quantity`` stays the signed sum of the fills, which is what its
    readers expect and what ``test_boot_venue_guard`` asserts; "how much of the
    order filled" is ``filled_units``, counted per leg, unsigned, in units of
    the order, and ``leaves_quantity`` is built on the same count.
    """
    lo = quote(strike=380.0)
    hi = quote(strike=400.0, occ_symbol="TSLA260918C00400000", bid=0.60, ask=0.62)
    order = broker.submit(
        intent(legs=[Leg(quote=lo, side=Side.BUY), Leg(quote=hi, side=Side.SELL)],
               limit_price=2.0),
        "spread-quantity",
    )
    assert order.status is OrderStatus.FILLED
    assert order.filled_quantity == 0, "the signed sum of +1 and -1, by contract"
    assert order.filled_units == 1, "one spread filled, not zero"
    assert order.leaves_quantity == 0


def test_a_partially_filled_sell_read_as_minus_one_unit_filled():
    """SELL 2 into a bid one deep: one unit filled, not -1, and one left.

    The single-leg case the old xfail did not cover. ``filled_quantity`` reads
    ``-1`` by contract; anything that wants a count of the order reads
    ``filled_units``, which must not carry the sign of the side.
    """
    q = quote(bid_size=1)
    order = SimulatedBroker(clock=TRADING_TS).submit(
        intent(legs=[Leg(quote=q, side=Side.SELL)], quantity=2, limit_price=0.01),
        "sell-two")
    assert order.status is OrderStatus.PARTIALLY_FILLED, order.reject_reason
    assert order.filled_quantity == -1
    assert order.filled_units == 1
    assert order.leaves_quantity == 1
    assert order.filled_units + order.leaves_quantity == order.intent.quantity


def test_a_non_strict_xfail_could_neither_pass_nor_fail_the_suite(pytestconfig):
    """An ``xfail`` that is not strict turns a fixed defect into a silent XPASS.

    The marker above was left non-strict "so whoever fixes base.py should see an
    XPASS" -- and an XPASS is a line in a summary nobody reads, never a red
    build. With ``xfail_strict`` on, an expected failure that starts passing
    fails the suite and the marker has to be removed by the person who fixed it.
    """
    assert pytestconfig.getini("xfail_strict") is True


# ------------------------------------------------------------- commission
def test_commission_reaches_realised_pnl(commission):
    """Regression. ``FeeSchedule.commission_per_contract`` existed and was wired
    into buy_fees and sell_fees, but no row in SCHEDULES ever set it and the
    config key of the same name was read nowhere, so it was always 0.0. A round
    trip carried $0.09-0.12 of regulatory fees against the $1.30 a broker
    charging $0.65 a contract takes, flattering every simulated result by about
    $1.20 a trade.
    """
    b = SimulatedBroker(clock=TRADING_TS)
    free = b.submit(intent(), "no-commission")
    commission(0.65)
    charged = b.submit(intent(), "with-commission")
    assert charged.fills[0].price == free.fills[0].price, "same trade, same price"
    assert charged.total_fees - free.total_fees == pytest.approx(0.65)
    assert b.realised_cost(charged) == pytest.approx(b.realised_cost(free) - 0.65)


def test_the_configured_commission_lands_in_round_trip_fees(commission):
    """$0.65 a contract each way is $1.30, against $0.09-0.12 of regulatory fees."""
    commission(0.65)
    fees = round_trip_fees(contracts=1, legs=1, premium_per_contract=1.40,
                           trade_date=dt.date(2026, 9, 3))
    assert 1.35 < fees < 1.45


def test_one_venues_commission_does_not_disturb_the_module_default(commission):
    """A second venue with its own agreement must not reprice the first."""
    commission(0.65)
    b = SimulatedBroker(clock=TRADING_TS, commission_per_contract=0.0)
    assert b.submit(intent(), "free-venue").total_fees < 0.10
    assert commission_per_contract() == pytest.approx(0.65)


def test_a_negative_commission_is_refused(commission):
    """A rebate is a real arrangement somewhere, but a simulator that accepts a
    negative cost is one bad config value away from paying itself to trade.
    """
    with pytest.raises(ValueError):
        commission(-0.10)
