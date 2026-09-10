import datetime as dt

import pytest

from tbot.broker.simulator import SimulatedBroker
from tbot.data.chain import OptionQuote
from tbot.risk.order import Side


def q(bid=3.40, ask=3.60):
    return OptionQuote(
        occ_symbol="TSLA260918C00380000",
        root="TSLA",
        expiry=dt.date(2026, 9, 18),
        right="C",
        strike=380.0,
        bid=bid,
        ask=ask,
        bid_size=50,
        ask_size=50,
        last=3.5,
        volume=100,
        open_interest=100,
        iv=0.4,
        delta=0.45,
        gamma=0.01,
        theta=-0.1,
        vega=0.1,
    )


def test_sell_takes_the_worse_of_the_two_views():
    """A corrected trigger must not book a flattered fill."""
    plain = SimulatedBroker()
    base = plain._fill_price(q(), Side.SELL)  # 3.50 - 0.10 = 3.40
    assert base == pytest.approx(3.40)
    # correction says the contract is worth LESS -> the sell must fill lower
    worse = SimulatedBroker(corrected_marks=lambda: {"TSLA260918C00380000": 3.00})
    assert worse._fill_price(q(), Side.SELL) == pytest.approx(2.90)
    # correction says MORE -> the sell must NOT be improved
    better = SimulatedBroker(corrected_marks=lambda: {"TSLA260918C00380000": 4.00})
    assert better._fill_price(q(), Side.SELL) == pytest.approx(3.40)


def test_buy_takes_the_worse_of_the_two_views():
    plain = SimulatedBroker()
    assert plain._fill_price(q(), Side.BUY) == pytest.approx(3.60)
    dearer = SimulatedBroker(corrected_marks=lambda: {"TSLA260918C00380000": 4.00})
    assert dearer._fill_price(q(), Side.BUY) == pytest.approx(4.10)
    cheaper = SimulatedBroker(corrected_marks=lambda: {"TSLA260918C00380000": 3.00})
    assert cheaper._fill_price(q(), Side.BUY) == pytest.approx(3.60)


def test_a_broken_correction_source_never_takes_the_fill_path_down():
    for bad in (
        lambda: (_ for _ in ()).throw(RuntimeError("x")),
        lambda: {"TSLA260918C00380000": None},
        lambda: {"TSLA260918C00380000": float("nan")},
        lambda: {"TSLA260918C00380000": -1.0},
        lambda: {"TSLA260918C00380000": "oops"},
        lambda: None,
    ):
        b = SimulatedBroker(corrected_marks=bad)
        assert b._fill_price(q(), Side.SELL) == pytest.approx(3.40)


def test_no_correction_source_is_exactly_the_old_behaviour():
    assert SimulatedBroker()._fill_price(q(), Side.SELL) == pytest.approx(3.40)
    assert SimulatedBroker()._fill_price(q(), Side.BUY) == pytest.approx(3.60)


def test_a_sell_that_the_correction_prices_below_its_limit_rests_unfilled():
    """The honest outcome when the book is stale and the limit is too high.

    `exit_limit` prices off the RECORDED bid, so when the correction says the
    contract is worth less than that, the limit is above the real market. A
    venue would leave the order resting. Booking a fill at the stale bid is
    exactly the flattery this guard exists to remove -- measured at $99.59 per
    contract at the p90 fifteen-minute move -- and booking one *below* the
    limit would be worse still, because a sell limit may never fill under its
    own price.
    """
    from tbot.broker.base import OrderStatus
    from tbot.risk.order import Leg, OrderIntent

    quote = q(bid=3.40, ask=3.60)
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.SELL)], quantity=1,
        limit_price=3.40,                      # the recorded bid
        submitted_at=dt.datetime(2026, 9, 10, 14, 0, tzinfo=dt.UTC),
        profit_target=100.0, quote_age_s=900.0, underlying_age_s=900.0)

    # No correction: fills at the recorded bid, as before.
    plain = SimulatedBroker().submit(intent, "k1")
    assert plain.status is OrderStatus.FILLED
    assert plain.fills[0].price == pytest.approx(3.40)

    # Correction says it is worth $3.00 -> the $3.40 limit is above the market.
    broker = SimulatedBroker(
        corrected_marks=lambda: {"TSLA260918C00380000": 3.00})
    rested = broker.submit(intent, "k2")
    assert rested.status is OrderStatus.ACCEPTED, (
        "a sell limit above the corrected market must rest, not fill")
    assert not rested.fills


def test_a_sell_the_correction_still_supports_fills_at_the_recorded_price():
    """The correction must not block exits that are genuinely reachable."""
    from tbot.broker.base import OrderStatus
    from tbot.risk.order import Leg, OrderIntent

    quote = q(bid=3.40, ask=3.60)
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.SELL)], quantity=1, limit_price=3.20,
        submitted_at=dt.datetime(2026, 9, 10, 14, 0, tzinfo=dt.UTC),
        profit_target=100.0, quote_age_s=900.0, underlying_age_s=900.0)
    broker = SimulatedBroker(
        corrected_marks=lambda: {"TSLA260918C00380000": 3.50})
    order = broker.submit(intent, "k3")
    assert order.status is OrderStatus.FILLED
    # Worse of the two views: recorded 3.40 vs corrected 3.40 -> 3.40.
    assert order.fills[0].price == pytest.approx(3.40)
