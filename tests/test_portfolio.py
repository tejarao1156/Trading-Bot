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


# ================================ two ways the book could quietly become wrong
def test_selling_what_is_not_held_is_refused_rather_than_shorted():
    """This bot only ever buys to open and sells to close, so a sell with no
    position means a duplicate exit or a bug upstream.

    The old code took the "opening" branch: it credited the proceeds to cash and
    recorded an uncovered short -- the exact position R12 exists to forbid, and
    one with unbounded loss. Refused instead, so the book keeps agreeing with
    what the risk engine approved.
    """
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    pf = Portfolio(starting_cash=5000.0)
    before = pf.cash
    applied = pf.apply_fill(
        Fill(occ_symbol="TSLA260918C00380000", quantity=-1, price=2.00,
             fees=0.08, filled_at=dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC)),
        fill_key="phantom")

    assert applied is False
    assert pf.cash == before, "the proceeds of a sale that never happened"
    assert not [p for p in pf.positions.values() if p.quantity != 0]


def test_a_refused_fill_can_still_be_applied_later_when_it_is_legitimate():
    """The idempotency key must not be consumed by the refusal, or a genuine
    later fill carrying the same key would be silently dropped."""
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    at = dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=5000.0)
    assert pf.apply_fill(Fill(occ_symbol="X", quantity=-1, price=2.0, fees=0.0,
                              filled_at=at), fill_key="k") is False
    pf.apply_fill(Fill(occ_symbol="X", quantity=1, price=2.0, fees=0.0,
                       filled_at=at), fill_key="open")
    assert pf.apply_fill(Fill(occ_symbol="X", quantity=-1, price=3.0, fees=0.0,
                              filled_at=at), fill_key="k") is True


def test_a_fill_that_flips_through_zero_reprices_the_new_side():
    """Long 2 at $3.00 sold 5 at $1.00 leaves a short 3 -- opened at $1.00, not
    at the $3.00 the long cost.

    Leaving avg_cost alone priced the new position at the cost of the one it
    replaced, so every later close computed its gain from a number describing a
    position no longer held.
    """
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    at = dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=20_000.0)
    pf.apply_fill(Fill(occ_symbol="X", quantity=2, price=3.00, fees=0.0,
                       filled_at=at), fill_key="a")
    pf.apply_fill(Fill(occ_symbol="X", quantity=-5, price=1.00, fees=0.0,
                       filled_at=at), fill_key="b")

    pos = pf.positions["X"]
    assert pos.quantity == -3
    assert pos.avg_cost == 1.00, "the new side is priced at the fill that opened it"
    assert pf.realised_pnl == pytest.approx(-400.0), "the long's loss, unchanged"


def test_reducing_without_flipping_leaves_the_cost_basis_alone():
    """The repricing must fire only when the position actually changes side."""
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    at = dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=20_000.0)
    pf.apply_fill(Fill(occ_symbol="X", quantity=4, price=3.00, fees=0.0,
                       filled_at=at), fill_key="a")
    pf.apply_fill(Fill(occ_symbol="X", quantity=-1, price=5.00, fees=0.0,
                       filled_at=at), fill_key="b")
    pos = pf.positions["X"]
    assert pos.quantity == 3
    assert pos.avg_cost == 3.00


def test_reading_positions_while_the_loop_writes_them_does_not_raise():
    """The dashboard serves from a separate thread while the trading loop calls
    `apply_fill`, which does a `setdefault` on the positions dict. Iterating it
    live raises "dictionary changed size during iteration" and 500s the
    positions panel at the exact moment a fill lands -- which is when someone is
    most likely to be looking at it.
    """
    import datetime as dt
    import threading

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    at = dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=500_000.0)
    errors: list[BaseException] = []
    stop = threading.Event()

    def write():
        for i in range(2000):
            if stop.is_set():
                return
            pf.apply_fill(Fill(occ_symbol=f"S{i}", quantity=1, price=1.0,
                               fees=0.0, filled_at=at), fill_key=f"k{i}")

    def read():
        try:
            for _ in range(2000):
                _ = pf.open_positions
                _ = pf.unpriceable({})
        except BaseException as exc:
            errors.append(exc)
        finally:
            stop.set()

    w = threading.Thread(target=write)
    r = threading.Thread(target=read)
    w.start()
    r.start()
    w.join()
    r.join()
    assert not errors, f"reading raced the writer: {errors[0]!r}"
