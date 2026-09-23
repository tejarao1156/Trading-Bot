"""`Application._learn` must hand the loop the fill's own size and cost.

The two guards that stood over this site never observed a value.
`test_the_learning_record_carries_quantity_friction_and_the_portfolio` parses
the source and checks that the keyword NAMES `quantity`, `entry_friction` and
`portfolio` appear in the `loop.record(...)` call; the friction test beside it
recomputes the formula inside the test and never calls app code. Nothing in the
suite called `_learn` at all. Measured in the blind audit of 2026-09-22:
replacing the arguments with `quantity=1, entry_friction=None` left the full
suite green (3,890 passed), and so did booking the whole round-trip spread at
entry (`50.0` -> `100.0`). Those are exactly the regressions the site's own
comments describe -- "a three-contract fill was graded as one", "every lesson
recorded a spread cost of zero" -- and calibration would have graded every
trade wrong without a single test noticing.

These tests drive the real `_learn` with a real `LearningLoop` and a real
`Portfolio`, and read back what the loop stored. No source of the app is
parsed and no formula is recomputed from the fill here: the expected dollars
are written out as numbers.
"""

from __future__ import annotations

import datetime as dt

import pytest

import tbot.app as app_mod
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.data.chain import OptionQuote
from tbot.engine import CycleResult
from tbot.learning.loop import LearningLoop
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio

OCC = "TSLA261016C00400000"
NOW = dt.datetime(2026, 9, 23, 14, 30, tzinfo=dt.UTC)


def _quote() -> OptionQuote:
    return OptionQuote(occ_symbol=OCC, root="TSLA",
                       expiry=dt.date(2026, 10, 16), right="C", strike=400.0,
                       bid=3.40, ask=3.50, bid_size=50, ask_size=50,
                       last=3.45, volume=9000, open_interest=2000, iv=0.45,
                       delta=0.30, gamma=0.01, theta=-0.4, vega=0.2)


def _order(key: str, fill: Fill) -> PlacedOrder:
    intent = OrderIntent(legs=[Leg(quote=_quote(), side=Side.BUY)],
                         quantity=int(abs(fill.quantity)),
                         limit_price=fill.price,
                         meta={"confidence": 0.62, "event_class": "earnings",
                               "factors": {"reuters": 1.0}})
    return PlacedOrder(order_id=f"o-{key}", idempotency_key=key,
                       status=OrderStatus.FILLED, intent=intent,
                       submitted_at=fill.filled_at, fills=[fill])


class _Engine:
    """Only what `_learn` reads: the portfolio, a snapshot, the marks."""

    last_snapshot = None

    def __init__(self, portfolio: Portfolio) -> None:
        self.portfolio = portfolio

    def marks(self) -> dict[str, float]:
        return {}


def _app(portfolio: Portfolio) -> tuple[app_mod.Application, LearningLoop]:
    app = app_mod.Application.__new__(app_mod.Application)
    loop = LearningLoop()          # path=None: `save` writes nothing
    app.learning = loop
    app.engine = _Engine(portfolio)
    app.dashboard = None
    app.conn = None
    # A dataclass field `__new__` skips: the late fills venue discovery booked,
    # which `_learn` drains every cycle. None here -- this cycle's are its own.
    app.discovered_entries = []
    return app, loop


def _learn_one(fill: Fill, key: str = "d-1",
               portfolio: Portfolio | None = None) -> dict:
    portfolio = portfolio if portfolio is not None else Portfolio(
        starting_cash=10_000.0)
    # A decision is recorded from a fill the portfolio has already applied.
    portfolio.apply_fill(fill, fill_key=key)
    app, loop = _app(portfolio)
    result = CycleResult(at=fill.filled_at, level=Level.L4_FULL,
                         market_open=True, orders=[_order(key, fill)])
    app._learn(fill.filled_at, result)
    assert key in loop._entry, "_learn recorded nothing for a filled order"
    return loop._entry[key]


def _fill(quantity: int, spread: float | None, *, price: float = 3.50,
          at: dt.datetime = NOW) -> Fill:
    return Fill(occ_symbol=OCC, quantity=quantity, price=price, fees=0.04,
                filled_at=at, spread_at_fill=spread)


def test_a_three_contract_fill_was_graded_as_one():
    entry = _learn_one(_fill(3, 0.10))
    assert entry["quantity"] == 3
    assert entry["pool_lots"] == 3


def test_every_lesson_recorded_a_spread_cost_of_zero():
    """Half the spread per share, 100 shares, three contracts: $15.00.

    Written as a number rather than recomputed from the fill, so a change to
    the multiplier -- none, or a whole round trip at entry ($30.00) -- fails
    here instead of agreeing with itself.
    """
    entry = _learn_one(_fill(3, 0.10))
    assert entry["friction"] is not None, (
        "a measured spread reached the loop as no cost at all")
    assert entry["friction"] == pytest.approx(15.00)


def test_a_one_lot_is_still_a_one_lot_and_its_friction_is_its_own():
    """The other direction: the fix must not inflate an ordinary single fill."""
    entry = _learn_one(_fill(1, 0.10))
    assert entry["quantity"] == 1
    assert entry["friction"] == pytest.approx(5.00)


def test_an_unmeasured_spread_stays_unknown_rather_than_becoming_zero():
    """Unknown is not zero: no spread at fill means friction not measured."""
    entry = _learn_one(_fill(2, None))
    assert entry["quantity"] == 2
    assert entry["friction"] is None


def test_a_reentered_contract_inherited_its_lifetime_pnl_from_an_empty_map():
    """`realised_at_entry` must come from the portfolio `_learn` was handed.

    An earlier round trip in the same contract realised money. Without the
    portfolio the loop falls back on an attribution map that is empty in a
    fresh process, reads 0.0, and the next lesson in this contract inherits
    that earlier round trip's profit as its own.
    """
    portfolio = Portfolio(starting_cash=10_000.0)
    earlier = NOW - dt.timedelta(days=1)
    portfolio.apply_fill(_fill(1, 0.10, price=3.00, at=earlier),
                         fill_key="earlier-buy")
    portfolio.apply_fill(_fill(-1, 0.10, price=4.00,
                               at=earlier + dt.timedelta(hours=1)),
                         fill_key="earlier-sell")
    realised = portfolio.positions[OCC].realised
    assert realised != 0.0, "the setup must realise money to be a test"

    entry = _learn_one(_fill(3, 0.10), portfolio=portfolio)
    assert entry["realised_at_entry"] == pytest.approx(realised)
