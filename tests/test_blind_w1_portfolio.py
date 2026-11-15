"""Two findings from the W1 blind audit that live in ``risk/portfolio.py``.

**R7 charged every new order a full round trip against a counter that held
only half of each open one.** ``Portfolio.apply_fill`` books half the spread per
fill -- the entry half when a position opens, the exit half when it closes --
so while a position is open the day's counter holds its entry half and nothing
for the exit it has not yet paid. ``r7_friction_budget`` adds the candidate's
*full* round trip to that counter. Two measures of the same thing, and the gap
between them is exactly the unpaid exit halves of everything still open.
Reproduced on this file's figures: a $50 budget, two $20 round trips open, a
counter of $20 -- and a third $20 entry admitted at "$40 of $50" that the
session-end flatten turns into a $60 day.

The book now reports the halves it has not paid (``friction_reserved``) and
the sum R7 needs (``friction_committed``). ``friction_spent`` keeps meaning
what was paid, because the venue-discovery, losing-streak and dashboard readers
all state and test that meaning.

**This file does not close the finding on the live path.** Nothing in
production reads ``friction_committed`` yet: ``Engine._account_state``
(engine.py:4312) still hands R7 ``friction_spent``, and so do
``shadow_learning/research/lab.py:2786`` and ``research/intraday_exit_replay.py:1084``. Those
files belong to other fix groups. The test named after the mistake therefore
drives the *live* path -- the engine's own ``_account_state`` into
``r7_friction_budget`` -- and is a strict xfail: it fails today because the
defect is live, and it XPASSes, failing the build, the moment the engine is
wired, so the marker cannot outlive the gap. The book-level tests below prove
only the arithmetic the wiring will read, and are named for that.

**A second rebuild path nothing called.** ``Portfolio.replay`` rebuilt a book
from ``PlacedOrder`` objects through ``apply_order``, which raises
``VenueMismatch`` on the live ledger's own shape (2026-09-22's simulator
sells against Webull holdings). Boot never used it -- ``rebuild_portfolio``
records and skips those fills -- but the restart tests did, so they proved
the behaviour of a method no process runs. It is gone and they replay the
ledger the way boot does.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RuleContext, r7_friction_budget
from tbot.storage.db import connect, migrate
from tbot.storage.trades import load_fills, rebuild_portfolio, record_order
from tests.test_risk_rules import ASOF, TRADING_TS, quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
DAY = market_date(OPEN)
FLOAT = 1000.0
# $1,000 x 5% = $50, the whole float's budget, stated rather than read from a
# config that has moved four times.
CFG = {**load_config(env={}), "capital": FLOAT,
       "daily_friction_budget_fraction": 0.05}
BUDGET = 50.0

A, B, C = ("TSLA260918C00380000", "TSLA260918C00385000",
           "TSLA260918C00390000")


# --------------------------------------------------------------- scaffolding
def _fill(pf: Portfolio, occ: str, qty: int, *, spread: float, key: str,
          at: dt.datetime = OPEN, price: float = 1.40,
          venue: str = "simulator") -> None:
    assert pf.apply_fill(Fill(occ_symbol=occ, quantity=qty, price=price,
                              fees=0.0, filled_at=at, spread_at_fill=spread,
                              venue=venue), fill_key=key)


def _intent(occ: str, *, spread: float, qty: int = 1) -> OrderIntent:
    q = quote(occ_symbol=occ, bid=1.40 - spread / 2, ask=1.40 + spread / 2)
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=qty,
        limit_price=round(1.40 + spread / 2, 2), submitted_at=TRADING_TS,
        profit_target=1000.0, quote_age_s=60.0, underlying_age_s=5.0)


def _r7(spent: float, candidate: OrderIntent):
    account = AccountState(
        equity=FLOAT, cash=FLOAT, buying_power=FLOAT, account_type="margin",
        friction_spent_today=spent, maintenance_excess=FLOAT, open_positions=0)
    return r7_friction_budget(
        candidate, RuleContext(account=account, config=CFG, now=TRADING_TS,
                               asof=ASOF))


def _two_open_entries() -> Portfolio:
    """A and B bought, each on a $0.20 spread: $20 round trips, both held."""
    pf = Portfolio(starting_cash=FLOAT)
    _fill(pf, A, 1, spread=0.20, key="a:0")
    _fill(pf, B, 1, spread=0.20, key="b:0",
          at=OPEN + dt.timedelta(minutes=5))
    return pf


# ------------------------------------------------ R7 and the unpaid exit half
def test_the_book_counted_only_the_entry_half_of_each_open_round_trip():
    """The book's half of the finding: the figure R7 needs now exists.

    The candidate's round trip is $20. Against the paid counter ($20) that is
    $40 of $50 and passes; against what the day is committed to ($40, because
    A and B still owe their exit halves to the same session's flatten) it is
    $60 and must not.

    This proves the arithmetic, not the gate. The live gate reads whatever
    ``Engine._account_state`` hands it, and that is still the paid counter --
    see the strict xfail named after the mistake below.
    """
    pf = _two_open_entries()
    candidate = _intent(C, spread=0.20)
    assert candidate.round_trip_friction() == pytest.approx(20.0)

    assert pf.friction_spent(DAY) == pytest.approx(20.0), \
        "the paid counter holds the entry halves only, as it always has"
    assert _r7(pf.friction_spent(DAY), candidate).passed, \
        "the defect: read against the paid counter, the third entry passes"

    assert pf.friction_committed(DAY) == pytest.approx(40.0), \
        "two $20 round trips are open; the day owes $40 whether or not it has paid it"
    v = _r7(pf.friction_committed(DAY), candidate)
    assert not v.passed, (
        "a third $20 entry takes a $50 day to $60 once the flatten pays A's "
        "and B's exits; R7 must refuse it")
    assert "$60" in v.detail


def test_a_candidate_that_fits_beside_the_reserved_exits_is_still_admitted():
    """Requirement zero, the other direction: the reservation refuses only
    what does not fit. $40 committed plus a $6 round trip is $46 of $50."""
    pf = _two_open_entries()
    small = _intent(C, spread=0.06)
    assert small.round_trip_friction() == pytest.approx(6.0)
    assert _r7(pf.friction_committed(DAY), small).passed


def test_a_closed_round_trip_is_not_reserved_a_second_time():
    """Once the exit fills, its half is paid and the reservation for it goes.

    Charging both would refuse legitimate trades for the rest of the session on
    money already counted: after A and B round-trip, the day has paid $40, not
    $60, and a $6 candidate fits.
    """
    pf = _two_open_entries()
    later = OPEN + dt.timedelta(minutes=30)
    _fill(pf, A, -1, spread=0.20, key="a:1", at=later)
    _fill(pf, B, -1, spread=0.20, key="b:1", at=later)

    assert pf.friction_reserved(DAY) == 0.0
    assert pf.friction_committed(DAY) == pytest.approx(pf.friction_spent(DAY))
    assert pf.friction_committed(DAY) == pytest.approx(40.0)
    assert _r7(pf.friction_committed(DAY), _intent(C, spread=0.06)).passed


def test_a_partial_exit_releases_only_the_contracts_it_closed():
    """Three contracts at $0.40 owe $60 of exit; selling one leaves $40."""
    pf = Portfolio(starting_cash=FLOAT)
    _fill(pf, A, 3, spread=0.40, key="a:0")
    assert pf.friction_reserved(DAY) == pytest.approx(60.0)
    _fill(pf, A, -1, spread=0.40, key="a:1", at=OPEN + dt.timedelta(minutes=9))
    assert pf.friction_reserved(DAY) == pytest.approx(40.0)
    assert pf.friction_spent(DAY) == pytest.approx(60.0 + 20.0)


def test_an_add_reserves_its_own_contracts_at_its_own_spread():
    """Adding to a position owes the exit of the added contracts too."""
    pf = Portfolio(starting_cash=FLOAT)
    _fill(pf, A, 1, spread=0.20, key="a:0")
    _fill(pf, A, 1, spread=0.40, key="a:1", at=OPEN + dt.timedelta(minutes=3))
    assert pf.friction_reserved(DAY) == pytest.approx(10.0 + 20.0)


def test_the_reservation_belongs_to_the_session_that_opened_it():
    """Keyed by the Eastern day of the entry, as the paid counter is.

    Yesterday's carried position does not tighten a day it was not opened on,
    and a day nothing was opened on reports nothing reserved.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _fill(pf, A, 1, spread=0.20, key="a:0")
    assert pf.friction_reserved(DAY) == pytest.approx(10.0)
    assert pf.friction_reserved(DAY + dt.timedelta(days=1)) == 0.0
    assert pf.friction_committed(DAY + dt.timedelta(days=1)) == 0.0


def test_the_reservation_survives_a_restart_because_it_is_a_projection(tmp_path):
    """Nothing persists it. The spread is in the ledger, so boot's replay
    reproduces the reservation to the cent."""
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    try:
        broker = SimulatedBroker(clock=TRADING_TS)
        live = Portfolio(starting_cash=FLOAT)
        order = broker.submit(_intent(A, spread=0.20), "restart-reserve-1")
        record_order(conn, order)
        live.apply_order(order)
        assert live.friction_reserved(DAY) > 0.0

        rebuilt = rebuild_portfolio(conn, FLOAT)
        assert rebuilt.friction_reserved(DAY) == pytest.approx(
            live.friction_reserved(DAY))
        assert rebuilt.friction_committed(DAY) == pytest.approx(
            live.friction_committed(DAY))
    finally:
        conn.close()


@pytest.mark.xfail(strict=True, reason=(
    "NOT CLOSED: engine.py:_account_state (4312) still feeds R7 "
    "`portfolio.friction_spent(day)`; it must read `friction_committed(day)`. "
    "engine.py is outside fix group W1-4's file set. strict: this XPASSes -- "
    "and fails the build -- the moment the engine is wired, so the marker "
    "cannot outlive the gap."))
def test_r7_charged_a_full_round_trip_against_a_counter_holding_only_the_entry_half():
    """The finding itself, on the path the running bot takes.

    The engine that places live orders builds R7's account with its own
    ``_account_state`` and R7 judges the candidate against it. Two $20 round
    trips are open on a $50 day; a third $20 entry must be refused, because
    the session-end flatten pays A's and B's exits and makes the day $60.

    A component that is built, tested and never called is not a feature: until
    the engine hands R7 the committed figure, this fails, and it is expected
    to.
    """
    from tests.test_a_per_contract_cap_that_only_capped_one_order import _engine

    pf = _two_open_entries()
    candidate = _intent(C, spread=0.20)
    assert candidate.round_trip_friction() == pytest.approx(20.0)

    state = _engine(pf, config=CFG)._account_state(OPEN, {})
    v = r7_friction_budget(
        candidate, RuleContext(account=state, config=CFG, now=TRADING_TS,
                               asof=ASOF))
    assert not v.passed, (
        f"the live gate admitted a third $20 entry on a $50 day with two $20 "
        f"round trips open (it read ${state.friction_spent_today:.2f} spent); "
        f"the flatten makes that day $60")
    assert "$60" in v.detail


# ------------------------------------------- the rebuild path nobody called
def test_a_second_rebuild_path_that_raised_on_the_live_ledgers_shape_is_gone():
    """``Portfolio.replay`` had no production caller and raised on 09-22's shape.

    Boot rebuilds through ``storage.trades.rebuild_portfolio``, which records
    and skips a cross-venue fill. A second path that raises on the same ledger
    is one import away from being the one a restart uses, and it let restart
    tests prove the wrong method.
    """
    assert not hasattr(Portfolio, "replay"), (
        "rebuild from the ledger with storage.trades.rebuild_portfolio; a "
        "second path diverges from boot on exactly the fills that matter")


def test_every_rebuild_path_agrees_with_boot_on_the_live_ledgers_cross_venue_shape(tmp_path):
    """Webull buys 3, the simulator 'sells' 3 -- 2026-09-22's shape.

    Boot (``rebuild_portfolio``) records and skips the cross-venue sell and
    still holds Webull's 3. The defect was a second rebuild path on
    ``Portfolio`` that raised ``VenueMismatch`` on exactly this ledger, and the
    restart tests exercised it instead of boot. Any such path that exists must
    give boot's answer on this shape; with ``Portfolio.replay`` reinstated it
    raises here.
    """
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    try:
        intent = _intent(A, spread=0.20, qty=3)
        buy = PlacedOrder(
            order_id="wb-1", idempotency_key="wb-1", status=OrderStatus.FILLED,
            intent=intent, submitted_at=OPEN,
            fills=[Fill(occ_symbol=A, quantity=3, price=1.50, fees=0.0,
                        filled_at=OPEN, spread_at_fill=0.20, venue="webull")])
        phantom = PlacedOrder(
            order_id="sim-1", idempotency_key="sim-1",
            status=OrderStatus.FILLED, intent=intent,
            submitted_at=OPEN + dt.timedelta(minutes=2),
            fills=[Fill(occ_symbol=A, quantity=-3, price=1.60, fees=0.0,
                        filled_at=OPEN + dt.timedelta(minutes=2),
                        spread_at_fill=0.20, venue="simulator")])
        record_order(conn, buy)
        record_order(conn, phantom)
        assert len(load_fills(conn)) == 2

        boot = rebuild_portfolio(conn, FLOAT)
        assert boot.positions[A].quantity == 3
        assert boot.positions[A].venue == "webull"

        # Every other rebuild-from-orders path on the class. There should be
        # none; if one comes back it must give boot's answer, not raise.
        others = [getattr(Portfolio, name)
                  for name in ("replay", "rebuild", "from_orders", "from_ledger")
                  if hasattr(Portfolio, name)]
        for rebuild in others:
            other = rebuild(FLOAT, [buy, phantom])
            assert other.positions[A].quantity == boot.positions[A].quantity
            assert other.positions[A].venue == boot.positions[A].venue
            assert other.cash == pytest.approx(boot.cash)
    finally:
        conn.close()
