"""Positions as a projection of fills, and replay safety after a crash."""
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.timeto import market_date
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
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


def test_replay_is_pure_and_reproducible(tmp_path):
    """EC-86: replaying the ledger must not double-count or cause side effects.

    Through `rebuild_portfolio`, the path boot actually runs. This used
    `Portfolio.replay`, which no process ever called; see
    tests/test_blind_w1_portfolio.py.
    """
    broker = SimulatedBroker(clock=TRADING_TS)
    intent = OrderIntent(
        legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
        limit_price=6.0, submitted_at=TRADING_TS, profit_target=1000.0,
    )
    order = broker.submit(intent, "replay-1")
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    record_order(conn, order)

    a = rebuild_portfolio(conn, 2000.0)
    b = rebuild_portfolio(conn, 2000.0)
    conn.close()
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


def test_a_restart_does_not_swallow_the_next_genuine_fill(tmp_path):
    """The critical defect an adversarial audit found, reproduced and fixed.

    `SimulatedBroker` minted order ids from an instance counter starting at
    zero, and `build()` constructs a fresh broker on every process start. So the
    first order after a restart was always `sim-000001` -- an id the ledger
    already held. Two things then broke, both silently:

    * `Portfolio.apply_order` keyed its dedupe on the order id, so a genuinely
      new fill was rejected as a duplicate and never entered the book.
    * `order_events` carries `UNIQUE (order_id, seq)`, so `record_order` raised
      and the order and all its fills never reached the ledger at all.

    Verified against a copy of the live database: a restarted process bought
    four never-before-traded contracts, every one filled at the venue, and the
    book recorded two while the ledger recorded none. After the next restart the
    book showed 3 positions and $3,973.89 while the venue held 7 -- and
    `_run_exits` iterates the book, so the missing positions would never have
    been exited.

    The rule is that every write is idempotent on a *deterministic* natural key.
    A per-process counter is not deterministic; the idempotency key is.
    """
    import datetime as dt

    from tbot.broker.simulator import SimulatedBroker
    from tbot.data.chain import OptionQuote
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.risk.portfolio import Portfolio

    at = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)

    def quote(strike):
        return OptionQuote(
            occ_symbol=f"TSLA260918C{int(strike * 1000):08d}", root="TSLA",
            expiry=dt.date(2026, 9, 18), right="C", strike=strike,
            bid=3.40, ask=3.50, bid_size=50, ask_size=50, last=3.45,
            volume=900, open_interest=2000, iv=0.45, delta=0.35, gamma=0.01,
            theta=-0.5, vega=0.1)

    def buy(broker, strike, key):
        intent = OrderIntent(
            legs=[Leg(quote=quote(strike), side=Side.BUY)], quantity=1,
            limit_price=3.50, submitted_at=at, profit_target=50.0,
            quote_age_s=30.0, underlying_age_s=5.0)
        return broker.submit(intent, key)

    # Session one: a fresh process buys one contract.
    first = SimulatedBroker()
    pf = Portfolio(starting_cash=5000.0)
    o1 = buy(first, 385.0, "20260908T1430|TSLA260918C00385000")
    assert pf.apply_order(o1) == 1

    # Session two: a *new* process, so the counter restarts at zero. Replay the
    # book, then buy something different.
    second = SimulatedBroker()
    replayed = Portfolio(starting_cash=5000.0)
    for i, f in enumerate(o1.fills):
        replayed.apply_fill(f, fill_key=f"{o1.idempotency_key}:{i}")

    o2 = buy(second, 390.0, "20260908T1445|TSLA260918C00390000")
    assert o2.order_id != o1.order_id, (
        "a per-process counter reissues the previous session's ids"
    )
    assert replayed.apply_order(o2) == 1, (
        "the second session's genuine fill was swallowed as a duplicate"
    )
    assert len(replayed.open_positions) == 2


def test_the_same_order_submitted_twice_still_dedupes():
    """The property the counter was there to provide must survive the fix."""
    import datetime as dt

    from tbot.broker.simulator import SimulatedBroker
    from tbot.data.chain import OptionQuote
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.risk.portfolio import Portfolio

    at = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)
    q = OptionQuote(
        occ_symbol="TSLA260918C00385000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=385.0, bid=3.40,
        ask=3.50, bid_size=50, ask_size=50, last=3.45, volume=900,
        open_interest=2000, iv=0.45, delta=0.35, gamma=0.01, theta=-0.5,
        vega=0.1)
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=3.50, submitted_at=at, profit_target=50.0,
                         quote_age_s=30.0, underlying_age_s=5.0)

    broker = SimulatedBroker()
    pf = Portfolio(starting_cash=5000.0)
    key = "20260908T1430|TSLA260918C00385000"
    assert pf.apply_order(broker.submit(intent, key)) == 1
    assert pf.apply_order(broker.submit(intent, key)) == 0, "a retry is not a trade"
    assert len(pf.open_positions) == 1


def test_a_mid_update_read_never_sees_a_state_the_account_was_not_in():
    """The dashboard reads this book from another thread while the loop writes
    it, and there used to be no instant at which that read was safe.

    Two mutations, cash and position, moved in separate statements. Traced with
    `sys.settrace` over every line `apply_fill` executes, reading equity the way
    the dashboard reads it, on a $2,000 account:

        buy 1 @ $5.00    position-first made the contract visible while the
                         money that bought it was still cash: **$2,500**
        sell 1 @ $6.00   `qty` is negative on a sell, so cash-first credited the
                         proceeds while the position was still on the book at
                         its $6.00 mark, against a true $2,100: **$2,700**

    Ordering the pair by sign made the error always an understatement -- the
    safe direction -- but a window that merely leans the right way is still a
    window, and an understatement still misprices every gate sized off equity.

    This asserts the window is **closed**: every state reachable from inside
    `apply_fill` equals the true equity exactly. Not "never overstates", which
    the ordering fix already satisfied and which would pass on a book that is
    wrong in the safe direction.
    """
    import datetime as dt
    import sys

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    T = dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC)

    def states(pf, fill, marks, key):
        """Equity at every line `apply_fill` executes."""
        seen = []

        def tracer(frame, event, _arg):
            if event == "line" and frame.f_code.co_name == "apply_fill":
                seen.append(round(pf.equity(marks), 6))
            return tracer

        sys.settrace(tracer)
        try:
            pf.apply_fill(fill, fill_key=key)
        finally:
            sys.settrace(None)
        return set(seen)

    pf = Portfolio(starting_cash=2000.0)

    buying = states(pf, Fill(occ_symbol="X", quantity=1, price=5.00, fees=0.0,
                             filled_at=T), {"X": 5.00}, "buy")
    assert buying == {2000.0}, (
        f"a read inside the buy saw {sorted(buying)}; the contract and the cash "
        f"that paid for it must become visible together or not at all")

    selling = states(pf, Fill(occ_symbol="X", quantity=-1, price=6.00, fees=0.0,
                              filled_at=T), {"X": 6.00}, "sell")
    assert selling == {2100.0}, (
        f"a read inside the sell saw {sorted(selling)}; $2,700 was the traced "
        f"overstatement and $2,100 is the truth throughout")

    # And the finished state is unchanged by the refactor.
    assert pf.cash == pytest.approx(2100.0)
    assert pf.equity() == pytest.approx(2100.0)


def test_a_position_handed_to_a_reader_cannot_change_under_it():
    """Copying the positions dict was not enough while `Position` was mutable.

    The objects inside the copy went on being edited, so a reader could hold a
    position whose `quantity` had already been updated by a fill while its
    `avg_cost` still described the holding before it -- a cost basis and a size
    that never coexisted, which is what `cost_basis()` multiplies together.
    """
    import dataclasses
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio, Position

    assert dataclasses.fields(Position) and Position.__dataclass_params__.frozen, \
        "Position must be frozen or a reader's snapshot is not one"

    T = dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol="X", quantity=2, price=3.00, fees=0.0,
                       filled_at=T), fill_key="a")
    held = pf.positions["X"]          # what a reader took away
    before = (held.quantity, held.avg_cost, held.cost_basis())

    pf.apply_fill(Fill(occ_symbol="X", quantity=-1, price=4.00, fees=0.0,
                       filled_at=T), fill_key="b")

    assert (held.quantity, held.avg_cost, held.cost_basis()) == before, \
        "the position the reader is holding changed under it"
    assert pf.positions["X"].quantity == 1, "the book itself did move on"
    assert pf.positions["X"] is not held, "a fill replaces the object"


def test_the_book_is_published_by_exactly_one_rebind():
    """The property that makes the copy-on-write safe without a lock.

    A reader takes `_book` in one bytecode operation and then reads a value
    nothing will ever edit. That holds only while the writer publishes once: a
    fill that rebound twice would put a reachable intermediate book back, which
    is the defect in a different shape.
    """
    import inspect

    from tbot.risk.portfolio import Portfolio

    src = inspect.getsource(Portfolio.apply_fill)
    assert src.count("self._book =") == 1, "apply_fill rebinds the book more than once"
    # Nothing inside the method may mutate the account either.
    for forbidden in ("self.cash", "self.positions[", "self.realised_pnl",
                      "self.fees_paid", "self.reserve"):
        assert forbidden not in src, f"apply_fill still writes {forbidden} directly"


# ==================================== the day boundary is Eastern, everywhere
def test_realised_pnl_is_keyed_by_the_eastern_day_not_the_utc_day():
    """`realised_by_day` was keyed on `fill.filled_at.date()` -- the UTC date on
    a UTC-stamped fill -- while `friction_by_day`, ten lines below in the same
    method, converted to Eastern first.

    `Engine._kill_switch` asks with `now.astimezone(ET).date()`, so every fill
    after 20:00 Eastern was booked to tomorrow and the kill switch read a day
    missing its whole evening: the losses that should have halted trading were
    filed under a date nobody asks about.
    """
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    # 20:30 Eastern on Tuesday 8 September 2026 is 00:30 UTC on the 9th.
    entry = dt.datetime(2026, 9, 9, 0, 0, tzinfo=dt.UTC)
    exit_ = dt.datetime(2026, 9, 9, 0, 30, tzinfo=dt.UTC)
    assert exit_.astimezone(ET).date() == dt.date(2026, 9, 8)

    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol="X", quantity=1, price=5.00, fees=0.0,
                       filled_at=entry, spread_at_fill=0.10), fill_key="a")
    pf.apply_fill(Fill(occ_symbol="X", quantity=-1, price=4.00, fees=0.0,
                       filled_at=exit_, spread_at_fill=0.10), fill_key="b")

    assert pf.realised_on(dt.date(2026, 9, 8)) == pytest.approx(-100.0), (
        "the evening's loss was filed under the UTC date"
    )
    assert pf.realised_on(dt.date(2026, 9, 9)) == 0.0
    # The two counters must agree about what a day is, or the kill switch reads
    # one day's friction against another day's profit and loss.
    assert set(pf.realised_by_day) == set(pf.friction_by_day)
    assert pf.day_loss_fraction(dt.date(2026, 9, 8), equity=pf.equity()) > 0.0


def test_a_naive_fill_timestamp_is_refused_rather_than_booked_to_a_guessed_day():
    """A naive `filled_at` has no day. `astimezone` on one silently assumes the
    *host's* zone, so the same fill lands on a different trading day depending
    on where the process runs -- and the friction and loss counters the kill
    switch reads would be attributed to a day that was never measured.

    Refused before any mutation, so the book is never left half-written, and
    logged as an error because the upstream timestamp is the thing to fix.
    """
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    pf = Portfolio(starting_cash=5000.0)
    before = pf.cash
    applied = pf.apply_fill(
        Fill(occ_symbol="X", quantity=1, price=5.00, fees=0.04,
             filled_at=dt.datetime(2026, 9, 8, 20, 30), spread_at_fill=0.10),
        fill_key="naive")

    assert applied is False
    assert pf.cash == before, "a fill with no knowable day still moved the money"
    assert pf.positions.get("X") is None or pf.positions["X"].quantity == 0
    assert pf.friction_by_day == {}


def test_the_spread_was_counted_twice_in_every_daily_loss_figure(pf):
    """A round trip at a flat price must not read as a loss of two spreads.

    ``realised_by_day`` is built from **fill prices**, and those already
    crossed the spread: the simulator buys at ``mid + half`` and sells at
    ``mid - half``, and a venue fill is whatever executed. ``friction_by_day``
    then charged one more full spread per round trip, and
    ``day_loss_fraction`` subtracted it -- so the same dollars were counted
    twice and both the kill switch and the losing-streak halt fired at roughly
    half the loss they claimed.

    Buy at 1.20, sell at 1.00, spread 0.20, no fees: the account is down
    exactly $20.00, which is the spread paid once. Not $40.00.
    """
    day = market_date(TRADING_TS)
    pf.apply_fill(fill(1, 1.20, fees=0.0, spread=0.20))
    pf.apply_fill(fill(-1, 1.00, fees=0.0, spread=0.20,
                       ts=TRADING_TS + dt.timedelta(minutes=5)))

    assert pf.cash == pytest.approx(2000.0 - 20.0)
    assert pf.realised_on(day) == pytest.approx(-20.0)
    # The churn budget still sees a whole round trip of bid-ask. That counter
    # is not wrong and R7 depends on it; what was wrong was subtracting it
    # from a figure that already contained it.
    assert pf.friction_spent(day) == pytest.approx(20.0)
    assert pf.fees_on(day) == pytest.approx(0.0)

    # The day's loss is what the account actually lost.
    assert pf.day_loss_fraction(day, equity=2000.0) == pytest.approx(20.0 / 2000.0)


def test_fees_are_still_subtracted_from_the_days_loss(pf):
    """Commission is real money leaving the account and is not in the mid.

    The fix removes the *spread* from the daily-loss arithmetic because the
    fill price already carries it. A commission does not appear in the fill
    price at all, so it must still be counted or an IBKR desk paying $0.65 a
    contract would report a flat day on money it had spent.
    """
    day = market_date(TRADING_TS)
    pf.apply_fill(fill(1, 1.00, fees=0.65, spread=0.0))
    pf.apply_fill(fill(-1, 1.00, fees=0.65, spread=0.0,
                       ts=TRADING_TS + dt.timedelta(minutes=5)))

    assert pf.realised_on(day) == pytest.approx(0.0)
    assert pf.fees_on(day) == pytest.approx(1.30)
    assert pf.day_loss_fraction(day, equity=2000.0) == pytest.approx(1.30 / 2000.0)
