"""OPS-D3: the host slept *between* cycles, and nothing noticed it had.

``test_a_cycle_that_straddled_a_sleep_sends_no_order`` covers a machine that
sleeps inside a cycle. The other case is the one no single cycle can see: the
last cycle finished, the lid closed, and the next cycle begins a quarter of an
hour later on a perfectly fresh clock -- while the engine still holds the
previous cycle's marks, the previous cycle's book and a list of what the venue
held that is a quarter of an hour old. Orders may have filled, DAY orders may
have expired and a position may have been closed by hand in that time.

The engine already has a gate for exactly this: the *first* reconcile of a
process is a precondition of trading, and a failure of it returns the cycle
without a decision. A wake is the same situation and goes through the same gate.
The signature is the one the sleep guard uses -- the wall clock moved on by more
than three cadences between two cycle starts and the monotonic clock saw almost
none of it -- and the finding is written into that cycle's record, where the
page already reads it.
"""
import datetime as dt

from tbot import app as app_mod
from tbot.market_calendar import ET
from tests._host_sleep_support import (
    INCIDENT_START,
    MIDDAY,
    FakeHost,
    SpyVenue,
    build_engine,
    held_quote,
    snapshot_at,
)

CADENCE_S = 60.0
FIRST = dt.datetime(2026, 10, 6, 15, 30, 0, tzinfo=ET)
"""Half an hour before the bell: nothing is due, the held contract is fine."""


def _engine(host, venue, *, start=FIRST):
    """An engine holding one contract, whose flatten falls due at 15:40."""
    engine = build_engine(host, venue, at=start,
                          fetch_chain=lambda now: snapshot_at(now, held_quote()))
    engine.reconciled = True
    return engine


def test_a_wake_from_sleep_forced_a_reconcile_before_the_next_decision():
    """Cycle one is ordinary and nothing is due. The machine sleeps 15 minutes.
    Cycle two begins at 15:45 on a fresh clock with the flatten due -- and the
    venue is asked what exists before that decision is taken."""
    host = FakeHost(FIRST)
    venue = SpyVenue(clock=FIRST)
    engine = _engine(host, venue)

    engine.begin_cycle(FIRST)
    engine.tick(FIRST)
    assert engine.reconciled is True
    assert venue.sent == [], "the premise: nothing was due at 15:30"

    host.sleep(15 * 60.0, awake_s=1.0)          # the lid closes, then opens
    second = FIRST + dt.timedelta(minutes=15)
    engine.begin_cycle(second)

    assert engine.reconciled is False, (
        "a 15-minute sleep between cycles did not send the next cycle back "
        "through the reconcile gate")

    venue.log.clear()
    result = engine.tick(second)

    calls = [k for k in venue.log if k != "budget"]
    assert calls[:1] == ["reconcile"], (
        f"the venue was not asked before the decision: {venue.log}")
    assert "submit" in calls, (
        f"the premise: the cycle reached a decision: {result.errors}")
    assert calls.index("reconcile") < calls.index("submit")
    assert engine.reconciled is True

    notes = [e for e in result.errors if e.startswith("host_sleep_gap:")]
    assert len(notes) == 1, result.errors
    assert "slept 899s between cycles" in notes[0], notes[0]


def test_a_failed_reconcile_after_a_wake_stops_the_decision():
    """The gate is the engine's own: a reconcile that cannot be completed
    returns the cycle without an exit or an entry, exactly as on a restart."""
    host = FakeHost(FIRST)

    class Unreachable(SpyVenue):
        def reconcile(self):
            self.log.append("reconcile")
            raise RuntimeError("the venue is not reachable yet")

    venue = Unreachable(clock=FIRST)
    engine = _engine(host, venue)
    engine.begin_cycle(FIRST)
    engine.tick(FIRST)

    host.sleep(15 * 60.0, awake_s=1.0)
    second = FIRST + dt.timedelta(minutes=15)
    engine.begin_cycle(second)
    result = engine.tick(second)

    assert venue.sent == []
    assert any(e.startswith("reconcile:") for e in result.errors), result.errors
    assert engine.reconciled is False, "and the gate stays shut for the next try"


def test_a_normal_cadence_does_not_send_the_next_cycle_back_through_the_gate():
    host = FakeHost(FIRST)
    venue = SpyVenue(clock=FIRST)
    engine = _engine(host, venue)
    engine.begin_cycle(FIRST)
    engine.tick(FIRST)

    host.run(CADENCE_S)
    engine.begin_cycle(FIRST + dt.timedelta(seconds=CADENCE_S))

    assert engine.reconciled is True
    assert engine._wake_note is None


def test_a_long_awake_cycle_is_not_a_wake():
    """A stage that took ten minutes with the machine up moves both clocks. It
    is a slow cycle, handled where it is slow, and the next one is not a wake."""
    host = FakeHost(FIRST)
    venue = SpyVenue(clock=FIRST)
    engine = _engine(host, venue)
    engine.begin_cycle(FIRST)
    engine.tick(FIRST)

    host.run(600.0)
    engine.begin_cycle(FIRST + dt.timedelta(seconds=600))

    assert engine.reconciled is True
    assert engine._wake_note is None


def test_a_sleep_shorter_than_three_cadences_between_cycles_is_not_a_wake():
    """Wall gap 160 s on a 60 s cadence is under three cadences (180 s): one
    missed beat and a nap, not a machine that was not there."""
    host = FakeHost(FIRST)
    venue = SpyVenue(clock=FIRST)
    engine = _engine(host, venue)
    engine.begin_cycle(FIRST)
    engine.tick(FIRST)

    host.sleep(160.0, awake_s=60.0)             # 100 s hidden, 160 s apart
    engine.begin_cycle(FIRST + dt.timedelta(seconds=160))

    assert engine.reconciled is True


def test_a_sleep_is_not_reported_twice_by_the_cycle_that_slept_and_the_next():
    """The straddled cycle reports it; the cycle after it must not find the same
    sleep again by comparing the start of the one with the start of the other."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)

    def fetch(now):
        host.sleep(240.0, awake_s=2.0)
        return snapshot_at(now, held_quote())

    engine = build_engine(host, venue, at=INCIDENT_START, fetch_chain=fetch)
    engine.reconciled = True
    engine.begin_cycle(INCIDENT_START)
    first = engine.tick(INCIDENT_START)
    assert any(e.startswith("host_sleep_gap:") for e in first.errors)

    engine.fetch_chain = lambda now: snapshot_at(now, held_quote())
    host.run(10.0)
    woke = INCIDENT_START + dt.timedelta(seconds=250)
    engine.begin_cycle(woke)
    second = engine.tick(woke)

    assert not any(e.startswith("host_sleep_gap:") for e in second.errors), (
        second.errors)


def test_a_decision_held_through_a_host_sleep_is_not_taught_as_a_market_loss():
    """A position opened healthy and held across a machine that was not there
    saw no observations for that time. It is stamped impaired -- through the
    same ``level`` argument an outage already uses -- and excluded from what is
    learned, exactly as a dead feed's hours are."""
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.risk.portfolio import Portfolio
    from tests.test_learn_records_the_quantity_and_friction_it_was_handed import (
        _app,
        _Engine,
        _fill,
        _order,
    )

    class SleptEngine(_Engine):
        host_slept_this_cycle = True

    portfolio = Portfolio(starting_cash=10_000.0)
    fill = _fill(1, 0.10)
    portfolio.apply_fill(fill, fill_key="d-1")
    app, loop = _app(portfolio)
    entered = CycleResult(at=fill.filled_at, level=Level.L4_FULL,
                          market_open=True, orders=[_order("d-1", fill)])
    app._learn(fill.filled_at, entered)

    quiet = CycleResult(at=fill.filled_at, level=Level.L4_FULL, market_open=True)
    app._learn(fill.filled_at + dt.timedelta(minutes=1), quiet)
    assert not loop._entry["d-1"].get("impaired"), (
        "a healthy cycle must not stamp a decision impaired")

    app.engine = SleptEngine(portfolio)
    app._learn(fill.filled_at + dt.timedelta(minutes=2), quiet)
    assert loop._entry["d-1"]["impaired"] is True


def test_a_replay_of_the_event_log_stays_pure_with_the_clock_guard_in_place(
        tmp_path, monkeypatch):
    """Rebuilding the book from the ledger sends no order, reads no cycle clock
    and asks no venue anything. The guard lives on the live path only: with
    every door it could be reached through made to fail the test, the replay
    still runs and is a pure function of its rows."""
    from tbot.broker.simulator import SimulatedBroker
    from tbot.broker.webull import WebullBroker
    from tbot.engine import Engine
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import rebuild_portfolio, record_order
    from tests.test_risk_rules import TRADING_TS, quote

    order = SimulatedBroker(clock=TRADING_TS).submit(
        OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                    limit_price=6.0, submitted_at=TRADING_TS,
                    profit_target=1000.0), "replay-guard-1")
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    record_order(conn, order)

    def boom(*_a, **_k):
        raise AssertionError("a replay reached a venue or the cycle clock guard")

    monkeypatch.setattr(SimulatedBroker, "submit", boom)
    monkeypatch.setattr(WebullBroker, "submit", boom)
    monkeypatch.setattr(Engine, "begin_cycle", boom)
    monkeypatch.setattr(Engine, "_clear_to_send", boom)
    monkeypatch.setattr(Engine, "_offer_budget", boom)

    first = rebuild_portfolio(conn, 2000.0)
    second = rebuild_portfolio(conn, 2000.0)
    conn.close()

    assert first.cash == second.cash
    assert first.positions[order.fills[0].occ_symbol].quantity == 1


def test_the_loop_is_what_calls_begin_cycle_and_the_finding_reaches_the_ledger(
        tmp_path):
    """Writer, reader and restart, driven end to end.

    **Writer:** ``Application.run_once`` -> ``Engine.begin_cycle`` on every
    cycle. **Reader:** the cycle's errors (``/api/cycles``) and the
    ``rejection`` table (``/api/refusals``). **Restart:** the row is on disk;
    the flag and the pending note are in memory and a new process reconciles
    before its first decision anyway.
    """
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        host = FakeHost(MIDDAY)
        app.engine.host_clock = host
        app.engine.fetch_chain = lambda now: None
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.quote_reader = None
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None

        app.run_once(MIDDAY)
        app.engine.reconciled = True
        host.sleep(40 * 60.0, awake_s=1.0)
        later = MIDDAY + dt.timedelta(minutes=40)
        app.run_once(later)

        rows = app.conn.execute(
            "SELECT rule_code, detail FROM rejection "
            "WHERE detail LIKE 'host_sleep_gap:%'").fetchall()
        assert len(rows) == 1, [tuple(r) for r in rows]
        assert "between cycles" in rows[0]["detail"]
        assert rows[0]["rule_code"] == "STAGE_ERROR"
    finally:
        app.close()
