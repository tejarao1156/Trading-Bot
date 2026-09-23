"""The simulator filled against sizes, and charged costs, that it never saw.

Four holes in the one component whose job is to assume the worst (blind audit
2026-09-22, broker-core survivors 28, 30, 31 and 32). Each was reproduced by
probe before it was fixed:

* A NaN or infinite quote size filled the whole order. ``max(nan, 0.0)`` is
  NaN, and ``min([qty, nan])`` keeps ``qty``, so the one value that most
  plainly means "unknown" became unlimited liquidity: ask_size=nan on a 5-lot
  filled 5, where ``None`` filled the 1 the simulator assumes.
* A ratio-2 leg against a 3-lot offer filled 6. The size cap compared the
  order's *unit* quantity with the displayed contracts, and each unit of a
  ratio-2 leg is two contracts.
* A negative commission rebated the account ($-4.9425 of "fees" on one
  contract), a NaN venue fee poisoned cash while its schedule said
  ``venue_measured``, ``set_commission_per_contract(nan)`` was accepted because
  ``nan < 0`` is False, and ``partial_fill_ratio=2.0`` filled 6 of a 3-lot
  order and left a remainder of -3.
* ``expected_round_trip_fees`` had no caller anywhere, and would have priced a
  one-sided quote's SEC fee as though the premium were zero.

Every guard here is tested in both directions: the value a production caller
actually passes is proven to be accepted and to fill exactly as before.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.broker.base import OrderStatus
from tbot.broker.fees import (
    FeeBasis,
    commission_per_contract,
    schedule_for,
    set_commission_per_contract,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_risk_rules import TRADING_TS, quote

DAY = dt.date(2026, 9, 3)


def _buy(qty: int, *, ratio: int = 1, limit: float = 5.0, **q) -> OrderIntent:
    return OrderIntent(
        legs=[Leg(quote=quote(**q), side=Side.BUY, ratio=ratio)],
        quantity=qty, limit_price=limit, submitted_at=TRADING_TS,
        profit_target=1000.0,
    )


def _sell(qty: int, **q) -> OrderIntent:
    return OrderIntent(
        legs=[Leg(quote=quote(**q), side=Side.SELL)],
        quantity=qty, limit_price=0.50, submitted_at=TRADING_TS,
        profit_target=1000.0,
    )


def _contracts(order) -> int:
    return sum(abs(f.quantity) for f in order.fills)


# ------------------------------------------------------------ survivor 28
@pytest.mark.parametrize("size", [math.nan, math.inf])
def test_a_nan_or_infinite_quote_size_was_read_as_unlimited_liquidity(size):
    """Unknown liquidity must never become assumed liquidity.

    A non-finite size is exactly as unknown as ``None`` and gets the same
    pessimistic assumption -- one contract, not the whole order.
    """
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(_buy(5, ask_size=size), "k-buy")
    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert _contracts(order) == b.assumed_size_when_unknown == 1

    order = b.submit(_sell(5, bid_size=size), "k-sell")
    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert _contracts(order) == 1


def test_a_finite_or_absent_quote_size_still_caps_exactly_as_before():
    """The other direction: nothing a real source sends is treated differently."""
    b = SimulatedBroker(clock=TRADING_TS)
    assert _contracts(b.submit(_buy(5, ask_size=3.0), "a")) == 3
    assert _contracts(b.submit(_buy(5, ask_size=None), "b")) == 1
    assert _contracts(b.submit(_buy(5, ask_size=50), "c")) == 5
    full = b.submit(_buy(5, ask_size=50), "d")
    assert full.status is OrderStatus.FILLED
    assert b.submit(_buy(5, ask_size=0.0), "e").status is OrderStatus.REJECTED


# ------------------------------------------------------------ survivor 30
def test_a_ratio_two_leg_filled_twice_the_displayed_size():
    """3 units of a ratio-2 leg is 6 contracts; a 3-lot offer absorbs one unit."""
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(_buy(3, ratio=2, ask_size=3.0), "k")
    assert order.fills, "one unit (two contracts) fits inside a 3-lot offer"
    assert _contracts(order) <= 3
    assert _contracts(order) == 2
    assert order.status is OrderStatus.PARTIALLY_FILLED


def test_a_ratio_two_leg_with_unknown_size_is_not_filled_on_an_assumed_single_contract():
    """The assumed size is contracts too: one assumed contract is no ratio-2 unit."""
    b = SimulatedBroker(clock=TRADING_TS)
    order = b.submit(_buy(3, ratio=2, ask_size=None), "k")
    assert order.status is OrderStatus.REJECTED
    assert not order.fills


def test_a_ratio_one_leg_is_capped_exactly_as_it_always_was():
    """Every leg production builds is ratio 1, and its cap must not move."""
    b = SimulatedBroker(clock=TRADING_TS)
    assert _contracts(b.submit(_buy(5, ratio=1, ask_size=3.0), "a")) == 3
    assert _contracts(b.submit(_buy(5, ratio=1, ask_size=2.9), "b")) == 2
    assert _contracts(b.submit(_buy(2, ratio=1, ask_size=3.0), "c")) == 2


# ------------------------------------------------------------ survivor 31
@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf, -math.inf])
def test_a_negative_or_nan_commission_rebated_or_poisoned_the_account(bad):
    """A cost model that accepts a negative or non-finite cost is refused."""
    with pytest.raises(ValueError):
        schedule_for(DAY, commission=bad)
    with pytest.raises(ValueError):
        SimulatedBroker(commission_per_contract=bad)


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_a_nan_venue_fee_was_accepted_and_labelled_venue_measured(bad):
    with pytest.raises(ValueError):
        schedule_for(DAY, venue_fee=bad)
    with pytest.raises(ValueError):
        SimulatedBroker(venue_fee_per_contract=bad)


@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf])
def test_set_commission_per_contract_accepted_nan_because_nan_is_not_below_zero(bad):
    with pytest.raises(ValueError):
        set_commission_per_contract(bad)


def test_a_nan_commission_in_config_never_becomes_a_fee(monkeypatch, caplog):
    """The one route an operator can reach: ``TBOT_COMMISSION_PER_CONTRACT=nan``.

    It is refused at two layers, and this pins both. Since fix group W4-7 the
    first is ``load_config``, which logs an ERROR naming the variable and keeps
    the shipped commission, so the NaN never reaches the fee module at all. It
    used to reach it and raise inside ``schedule_for``, which the Webull adapter
    calls while turning a venue row into fills -- a ``ValueError`` in the middle
    of reading what the venue says was filled. The second layer, the fee
    module's own refusal of a NaN handed to it directly, is unchanged and still
    raises.
    """
    import logging

    from tbot.broker import fees
    from tbot.config import DEFAULTS

    monkeypatch.setenv("TBOT_COMMISSION_PER_CONTRACT", "nan")
    monkeypatch.setattr(fees, "_commission_per_contract", None)
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        charge = commission_per_contract()
    assert charge == DEFAULTS["commission_per_contract"]
    assert "TBOT_COMMISSION_PER_CONTRACT" in caplog.text, (
        "the NaN was replaced without a word")
    assert math.isfinite(schedule_for(DAY).buy_fees(1))
    with pytest.raises(ValueError):
        set_commission_per_contract(math.nan)


@pytest.mark.parametrize("bad", [2.0, 1.5, 0.0, -0.5, math.nan, math.inf])
def test_a_partial_fill_ratio_above_one_overfilled_the_order(bad):
    with pytest.raises(ValueError):
        SimulatedBroker(partial_fill_ratio=bad)


def test_a_partial_fill_never_fills_more_than_the_order_asked_for():
    """Belt and braces: even a ratio set after construction cannot overfill."""
    b = SimulatedBroker(clock=TRADING_TS)
    b.partial_fill_ratio = 2.0
    order = b.submit(_buy(3), "k")
    assert _contracts(order) == 3
    assert order.status is OrderStatus.FILLED


def test_every_cost_and_ratio_a_real_caller_passes_is_still_accepted():
    """Requirement zero: the guards refuse nothing production constructs.

    ``app.build`` and ``research.lab`` construct ``SimulatedBroker()`` and
    ``SimulatedBroker(corrected_marks=...)`` with every cost left at its
    default, and the only commission ever configured is finite and >= 0.
    """
    for b in (SimulatedBroker(), SimulatedBroker(corrected_marks=lambda: {}),
              SimulatedBroker(clock=TRADING_TS, commission_per_contract=0.65),
              SimulatedBroker(clock=TRADING_TS, commission_per_contract=0.0,
                              venue_fee_per_contract=0.0),
              SimulatedBroker(clock=TRADING_TS, partial_fill_ratio=0.5),
              SimulatedBroker(clock=TRADING_TS, partial_fill_ratio=1.0)):
        order = b.submit(_buy(4), "k")
        assert order.fills
        for f in order.fills:
            assert math.isfinite(f.fees) and f.fees > 0.0

    half = SimulatedBroker(clock=TRADING_TS, partial_fill_ratio=0.5)
    assert _contracts(half.submit(_buy(4), "k")) == 2

    assert schedule_for(DAY).basis is FeeBasis.VENUE_MEASURED
    assert schedule_for(DAY, venue_fee=0.0).basis is FeeBasis.SCHEDULE_ONLY
    assert schedule_for(DAY, commission=0.65).commission_per_contract == 0.65
    before = commission_per_contract()
    set_commission_per_contract(0.65)
    assert commission_per_contract() == 0.65
    set_commission_per_contract(before)


# ------------------------------------------------------------ survivor 32
def test_an_uncalled_fee_estimator_priced_an_unknown_mid_as_zero():
    """Built, and never called, is not a feature -- it is a trap.

    ``expected_round_trip_fees`` looked like a cost-gate input, had no caller
    in src, scripts or tests, read ``mid or 0.0`` so a one-sided quote's SEC
    fee was priced at zero premium, ignored leg ratios, and ignored this
    broker's own commission and venue fee. ``set_clock`` had no caller either.
    The fee a fill is charged is computed in ``submit``, from ``schedule_for``,
    and nowhere else.
    """
    assert not hasattr(SimulatedBroker, "expected_round_trip_fees")
    assert not hasattr(SimulatedBroker, "set_clock")
