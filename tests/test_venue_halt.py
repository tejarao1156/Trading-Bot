"""F4 -- the venue halt. One test per way "stop everything" fails quietly.

The operator's decision, in their own words: if Webull goes down mid-session,
**halt everything until it returns**, and show on the UI whether Webull is
working or not. They were told what that costs -- an open position cannot be
closed while the venue is unreachable -- and chose it anyway.

That is correct rather than merely strict, and the reason is worth writing down
because every test below depends on it. Once the venue is authoritative the
position *physically lives there*. There is no degraded mode that can exit it:
the simulator cannot sell a contract it does not hold, and an order aimed at a
venue that is not answering is not a smaller risk than no order -- it is an
order whose outcome nobody can establish.

Every test is named after the mistake it refuses. Nothing here places an order
at a real venue: the venue is a scripted fake, and the one live call this
feature's development made was the non-mutating ``list_order_open``.
"""
import datetime as dt
import pathlib
import re
import socket

import pytest

from tbot.broker.base import (
    Broker,
    Fill,
    OrderStatus,
    PlacedOrder,
    VenueHealth,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import (
    VENUE_READING_MAX_AGE_S,
    CapabilityLadder,
    Level,
    SourceRegistry,
    venue_halt_reason,
)
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)     # a Thursday, mid-session
UTC_OPEN = OPEN.astimezone(dt.UTC)


# --------------------------------------------------------------- the fixtures
class FakeRemoteVenue(Broker):
    """A venue on the far side of a network, scripted up or down.

    It is a ``Broker`` with a ``last_health``, which is the whole of what makes
    a venue haltable: a broker that publishes a liveness reading is one that can
    go away. ``submit`` records rather than refusing, because the assertion that
    matters is "nothing was **attempted**" -- a venue that was asked and said no
    is a different and much weaker property.
    """

    venue = "webull"

    def __init__(self, reading: VenueHealth | None = None):
        self.last_health = reading
        self.submits: list[tuple[OrderIntent, str]] = []
        self.cancels: list[str] = []
        self.reconciles = 0

    def up(self, at: dt.datetime, detail: str = "answered") -> None:
        self.last_health = VenueHealth(connected=True, detail=detail,
                                       checked_at=at)

    def down(self, at: dt.datetime, detail: str = "connect timeout") -> None:
        self.last_health = VenueHealth(connected=False, detail=detail,
                                       checked_at=at)

    # -- Broker
    def submit(self, intent: OrderIntent, idempotency_key: str) -> PlacedOrder:
        self.submits.append((intent, idempotency_key))
        leg = intent.legs[0]
        price = intent.limit_price or leg.quote.mid or 1.0
        return PlacedOrder(
            order_id=f"wb-{idempotency_key}", idempotency_key=idempotency_key,
            status=OrderStatus.FILLED, intent=intent,
            submitted_at=intent.submitted_at or OPEN,
            fills=[Fill(occ_symbol=leg.quote.occ_symbol,
                        quantity=intent.quantity * (1 if leg.side is Side.BUY else -1),
                        price=price, fees=0.05,
                        filled_at=intent.submitted_at or OPEN,
                        spread_at_fill=0.04, venue=self.venue)],
            venue=self.venue, venue_order_id="WB-1")

    def cancel(self, order_id: str) -> PlacedOrder:      # pragma: no cover
        self.cancels.append(order_id)
        raise AssertionError("nothing should be left working in these tests")

    def get_order(self, order_id: str) -> PlacedOrder | None:   # pragma: no cover
        return None

    def reconcile(self) -> list[PlacedOrder]:
        # Counted, never refused. A fake that raised here when the venue is
        # down would stop the trading path for its own reason and every
        # "nothing was attempted" assertion below would pass whether or not the
        # halt existed -- which is how a regression test comes to measure its
        # own fixture. `reconciles == 0` is the assertion that the halt returned
        # *before* the trading path, rather than inside it.
        self.reconciles += 1
        return []


def registry() -> SourceRegistry:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for name in r.sources:
        r.get(name).record_success(UTC_OPEN, content_ts=UTC_OPEN)
    return r


def ladder_at_full() -> CapabilityLadder:
    lad = CapabilityLadder(registry())
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    assert lad.level is Level.L4_FULL
    return lad


def held(occ: str = "TSLA260918C00380000", *, entry: float = 1.20,
         at: dt.datetime | None = None) -> Portfolio:
    """A book with one open position, entered twenty minutes ago."""
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=occ, quantity=1, price=entry, fees=0.04,
             filled_at=(at or OPEN) - dt.timedelta(minutes=20),
             spread_at_fill=0.04, venue="webull"),
        fill_key="entered-before-the-venue-went-away")
    return pf


def falling_snapshot(now: dt.datetime = OPEN) -> tuple[ChainSnapshot, object]:
    """A book that has fallen through the stop: -51% on the bid."""
    q = quote(bid=0.59, ask=0.63, last=0.61)
    return ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now,
                         spot=353.0, quotes=[q]), q


def entry_intent(now: dt.datetime = OPEN) -> OrderIntent:
    q = quote(bid=1.38, ask=1.42, last=1.40)
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
        submitted_at=now, profit_target=q.round_trip_friction() * 10,
        quote_age_s=60.0, underlying_age_s=5.0)


def engine_for(broker, *, portfolio=None, snapshot=None, propose=None,
               ladder=None, dry_run=False) -> Engine:
    snap = snapshot if snapshot is not None else falling_snapshot()[0]
    return Engine(
        ladder=ladder or ladder_at_full(),
        portfolio=portfolio or Portfolio(starting_cash=5000.0),
        broker=broker,
        config=load_config(env={}),
        fetch_news=lambda now: [],
        fetch_chain=lambda now: snap,
        propose=propose if propose is not None else (lambda *_: []),
        marks=lambda: {"TSLA260918C00380000": 0.61},
        exit_rules=ExitRules(),
        dry_run=dry_run,
    )


# ================================================================= the halt
def test_a_dead_venue_had_an_exit_submitted_into_it():
    """An exit aimed at a venue that is not there is not a smaller risk.

    Every other impairment in this system leaves closing available, and that is
    deliberate: "a bot that loses a data feed and can therefore no longer sell
    what it already holds has the failure exactly backwards." A dead *venue* is
    the one case where the opposite holds, because the position is at the venue
    and there is nobody else to sell it to.

    The positive control is the point of the test. A position on its stop with
    the venue up **is** sold, so "nothing was submitted" below is the halt and
    not an inert fixture.
    """
    snap, q = falling_snapshot()

    live = FakeRemoteVenue()
    live.up(OPEN)
    engine_for(live, portfolio=held(q.occ_symbol), snapshot=snap).tick(OPEN)
    assert live.submits, ("the control case never sold; this fixture cannot "
                          "prove anything about the halt")

    dead = FakeRemoteVenue()
    dead.down(OPEN)
    result = engine_for(dead, portfolio=held(q.occ_symbol),
                        snapshot=snap).tick(OPEN)

    assert dead.submits == [], "an order was ATTEMPTED at a venue that is down"
    assert dead.reconciles == 0, "the trading path was entered at a dead venue"
    assert result.exits == [], result.exits
    assert result.venue_halt, "the cycle did not record why it sent nothing"
    assert result.level is Level.L0_HALTED


def test_a_dead_venue_had_an_entry_submitted_into_it():
    """Entries stop for the same reason and one cycle earlier.

    ``propose`` must not even run: a candidate built against a venue that
    cannot take it is wasted work at the exact moment the cycle is least able
    to afford it, and a `candidates: 3` in the record would read as a desk that
    considered three trades rather than one that was shut.
    """
    proposed = []

    def propose(snap, clusters, result):
        proposed.append(result.at)
        return [entry_intent()]

    dead = FakeRemoteVenue()
    dead.down(OPEN)
    result = engine_for(dead, propose=propose).tick(OPEN)

    assert dead.submits == [], "an entry was attempted at a venue that is down"
    assert proposed == [], "the proposer ran against a venue that cannot trade"
    assert result.candidates == 0


def test_a_dead_venue_raised_out_of_the_cycle_and_stopped_the_loop():
    """A cycle never raises. A dead venue is a recorded stage failure.

    The dashboard has to keep updating through an outage -- an interface that
    goes dark at the moment the venue does is the one that cannot be used to
    find out what happened -- and the loop has to still be running when the
    venue comes back, or nothing will notice that it did.
    """
    dead = FakeRemoteVenue()
    dead.down(OPEN, "ReadTimeout: api.webull.com")

    result = engine_for(dead, portfolio=held()).tick(OPEN)   # must not raise

    assert result is not None
    assert "ReadTimeout" in (result.venue_halt or "")
    assert any(e.startswith("VENUE HALTED") for e in result.errors), result.errors
    assert "VENUE HALTED" in result.summary()


def test_the_halt_notice_left_out_what_was_at_risk():
    """"1 position stranded" is not something an operator can act on.

    The symbol, the size and the money are what make the consequence real, and
    the consequence -- it stays open and cannot be closed -- is said in words
    rather than left to be inferred from a capability level.
    """
    dead = FakeRemoteVenue()
    dead.down(OPEN)
    result = engine_for(dead, portfolio=held()).tick(OPEN)

    notice = next(e for e in result.errors if e.startswith("VENUE HALTED"))
    assert "webull" in notice
    assert "TSLA260918C00380000" in notice, "the contract at risk is not named"
    assert "x1" in notice, "the size at risk is not named"
    assert "$120.00" in notice, f"the cost basis at risk is not named: {notice}"
    assert "CANNOT BE CLOSED" in notice
    assert "entries and exits" in notice


def test_a_halt_with_an_empty_book_claimed_a_position_was_stranded():
    """Honesty in the other direction. Nothing open is nothing at risk."""
    dead = FakeRemoteVenue()
    dead.down(OPEN)
    result = engine_for(dead).tick(OPEN)

    notice = next(e for e in result.errors if e.startswith("VENUE HALTED"))
    assert "nothing is stranded" in notice.lower()
    assert "CANNOT BE CLOSED" not in notice


# ============================================================== the recovery
def test_the_desk_stayed_shut_until_a_human_restarted_it():
    """Recovery is automatic or it is not recovery.

    Nothing latches. The reading is retaken every cycle and the ladder climbs
    back on its own, so an outage that ends at 10:04 does not need somebody at
    a terminal at 10:05.
    """
    venue = FakeRemoteVenue()
    venue.down(OPEN)
    eng = engine_for(venue, propose=lambda *_: [entry_intent()])

    assert eng.tick(OPEN).level is Level.L0_HALTED
    venue.up(OPEN)
    eng.tick(OPEN)                       # first confirmation
    last = eng.tick(OPEN)                # second: the desk re-opens

    assert last.level is Level.L4_FULL
    assert last.venue_halt is None
    assert venue.reconciles == 1, "the venue was never reconciled with on return"
    assert venue.submits, "the desk never re-opened by itself"


def test_a_venue_that_answered_once_reopened_the_desk_immediately():
    """Downgrade at once, upgrade only on confirmation. Preserve the asymmetry.

    A venue whose socket is flapping answers every other probe. If one answer
    re-opened the desk, the bot would be submitting into a venue that is about
    to stop answering again -- which is how an order ends up in the state
    nobody can establish. Expressing the halt as a ladder input rather than as
    a flag of its own is what buys this behaviour rather than reimplementing it.
    """
    venue = FakeRemoteVenue()
    venue.down(OPEN)
    eng = engine_for(venue, propose=lambda *_: [entry_intent()])
    eng.tick(OPEN)

    venue.up(OPEN)
    after_one = eng.tick(OPEN)

    assert after_one.level is Level.L0_HALTED, \
        "one answer re-opened the desk; the flap window is unguarded"
    assert venue.submits == []


def test_a_reconcile_failure_wedged_the_desk_for_the_session():
    """A failed reconcile is retried next cycle, not remembered as fatal.

    ``Engine.reconciled`` is what gates the trading path once per process, and
    it is set only when ``reconcile`` returns. The failure path must leave it
    False so the next cycle tries again -- and must never return an empty list,
    which would declare the venue empty and open the desk on no evidence.
    """
    class _Flaky(FakeRemoteVenue):
        def __init__(self):
            super().__init__()
            self.up(OPEN)
            self.fail_next = True

        def reconcile(self):
            self.reconciles += 1
            if self.fail_next:
                self.fail_next = False
                raise RuntimeError("502 from the venue")
            return []

    venue = _Flaky()
    eng = engine_for(venue, propose=lambda *_: [entry_intent()])

    first = eng.tick(OPEN)
    assert eng.reconciled is False, "a failed reconcile opened the desk"
    assert any("reconcile" in e for e in first.errors)
    assert venue.submits == []

    second = eng.tick(OPEN)
    assert eng.reconciled is True
    assert venue.submits, second.errors


# ====================================================== evidence, not hope
def test_a_cached_reading_kept_a_dead_venue_looking_alive():
    """A "connected" that has stopped being refreshed is not evidence.

    This is the dashboard-looks-fine-while-the-feed-is-dead failure, applied to
    the venue. The reading below says connected; it was taken an hour ago, and
    an hour ago is not now.
    """
    stale = VenueHealth(connected=True, detail="ok",
                        checked_at=OPEN - dt.timedelta(hours=1))
    assert venue_halt_reason(stale, OPEN) is not None

    fresh = VenueHealth(connected=True, detail="ok", checked_at=OPEN)
    assert venue_halt_reason(fresh, OPEN) is None

    edge = VenueHealth(connected=True, checked_at=OPEN - dt.timedelta(
        seconds=VENUE_READING_MAX_AGE_S + 1))
    assert venue_halt_reason(edge, OPEN) is not None

    venue = FakeRemoteVenue(stale)
    result = engine_for(venue, portfolio=held()).tick(OPEN)
    assert result.venue_halt, "a stale reading was read as a live venue"
    assert venue.submits == []


def test_an_undateable_reading_was_taken_as_current():
    """A reading with no timestamp cannot be shown to describe now.

    And a naive one cannot be measured against an aware clock at all. Guessing
    a zone is how a session ends up an hour wrong; here it would be how a dead
    venue reads alive.
    """
    assert venue_halt_reason(
        VenueHealth(connected=True, checked_at=None), OPEN) is not None
    naive = VenueHealth(connected=True,
                        checked_at=dt.datetime(2026, 9, 3, 11, 0))
    assert venue_halt_reason(naive, OPEN) is not None


def test_a_venue_nobody_has_asked_about_halted_the_desk():
    """No evidence is not evidence of failure, and it is not evidence of health.

    ``None`` halts nothing, and the first cycle of a fresh process is protected
    by ``reconcile`` instead -- which raises rather than returning an empty
    book, so the desk still cannot open on a venue it has not reached.
    """
    assert venue_halt_reason(None, OPEN) is None


# ================================================== inert for the simulator
def test_the_simulator_desk_was_halted_by_the_venue_watch():
    """F4 must be structurally incapable of stopping a simulator desk.

    Not "prevented by a name check" -- a rename would defeat that. The
    simulator has no liveness reading to publish because it *is* this process:
    it is reachable exactly when the loop asking the question is running. The
    halt reads that absence and does nothing.

    The assertion is the whole tick, with a position sitting on its stop: the
    simulated desk still sells.
    """
    sim = SimulatedBroker(clock=OPEN)
    assert not hasattr(sim, "last_health"), \
        "the simulator now publishes a liveness reading and can be halted"
    assert not hasattr(sim, "health"), \
        "the simulator now claims a health method, so _venue_status will " \
        "stop distinguishing it from a remote venue"

    snap, q = falling_snapshot()
    pf = held(q.occ_symbol)
    result = engine_for(sim, portfolio=pf, snapshot=snap).tick(OPEN)

    assert result.venue_halt is None
    assert result.level is not Level.L0_HALTED
    assert result.exits, "the simulator desk stopped closing positions"
    assert "stop" in result.exits[0]


def test_a_simulators_own_reading_could_halt_it_anyway(tmp_path):
    """The in-process reading the loop publishes for the simulator is always
    connected and always current, so it can never produce a halt either.

    Belt and braces: the test above proves the *absence* of a reading is inert;
    this proves the reading ``app._venue_status`` actually publishes for a
    simulator is inert too.
    """
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path / "halt-sim"), "TBOT_DRY_RUN": "true"})
    try:
        status = app._venue_status(UTC_OPEN)
        assert status.venue == "simulator"
        assert status.remote is False, \
            "the in-process simulator is being declared a remote venue"
        assert venue_halt_reason(status, UTC_OPEN) is None
    finally:
        app.close()


# ================================================== the liveness round trip
def test_the_liveness_check_was_a_hostname_that_resolved():
    """A 200 is not health, and neither is a socket that opens.

    The probe is a real, authenticated, non-mutating request that has to come
    back and parse: it proves the connection, the App Key, the HMAC signature,
    the account id and the body in one call. It is the same call ``reconcile``
    already makes, so it adds no endpoint that has not been exercised against
    the sandbox.
    """
    from tests.test_webull_broker import FakeVenue, broker

    venue = FakeVenue()
    wb = broker(venue)
    reading = wb.health()

    assert reading.connected is True
    assert wb.last_health is reading
    assert reading.checked_at is not None and reading.checked_at.tzinfo is not None
    # Non-mutating: nothing was placed, nothing was cancelled.
    assert venue.placed == [] and venue.cancelled == []
    # Unknown is not zero. This venue answers `list_order_open` and has no
    # balance to give, so the balance is *not known* -- which the panel renders
    # as "not reported" rather than as $0. The account id is display-only and
    # is known, so it travels; it is an identifier, never an amount.
    assert reading.balance is None, "an unreadable balance is None, never zero"
    assert reading.account == wb._account_id


def test_a_health_check_that_raised_left_the_last_good_reading_standing():
    """The cached reading is what the halt is computed from.

    A check that raised and left yesterday's "connected" in place is the exact
    failure this feature exists to prevent, so ``health`` produces a reading on
    every call and never propagates.
    """
    from tests.test_webull_broker import FakeVenue, broker

    venue = FakeVenue()
    wb = broker(venue)
    assert wb.health().connected is True

    venue._open = RuntimeError("connection reset by peer")
    reading = wb.health()                   # must not raise

    assert reading.connected is False
    assert "connection reset" in reading.detail
    assert wb.last_health.connected is False


def test_a_failed_reconcile_left_the_venue_reading_healthy():
    """The reconcile is a round trip too, and its failure is evidence.

    Without this the halt would be deciding on a reading older than the failure
    it is about -- the venue died during the cycle, ``reconcile`` found out, and
    nothing wrote it down.
    """
    from tbot.broker.base import BrokerError
    from tests.test_webull_broker import FakeVenue, broker

    venue = FakeVenue(open_orders=RuntimeError("gateway timeout"))
    wb = broker(venue)
    with pytest.raises(BrokerError):
        wb.reconcile()
    assert wb.last_health is not None and wb.last_health.connected is False

    ok = FakeVenue()
    wb2 = broker(ok)
    wb2.reconcile()
    assert wb2.last_health.connected is True


def test_the_webull_adapter_reported_itself_as_the_in_process_simulator(tmp_path):
    """The adapter shipped with no ``health`` at all.

    ``app._venue_status`` reads the *absence* of a health method as "this venue
    is the bot, so it is reachable exactly when the loop is running" -- which is
    true of the simulator and a fabrication about a venue on the other side of a
    network. A Webull broker therefore published ``connected: True`` with the
    simulator's explanation beside it, every cycle, whatever the venue was
    doing. The panel would have read healthy through an entire outage.
    """
    from tbot.app import build
    from tbot.broker.webull import WebullBroker

    app = build({"TBOT_DATA_DIR": str(tmp_path / "halt-wb"),
                 "TBOT_DRY_RUN": "true"})
    try:
        wb = WebullBroker(app_key="k", app_secret="s", account_id="ACC",
                          orders=_UnreachableVenue())
        app.engine.broker = wb
        status = app._venue_status(UTC_OPEN)

        assert status.venue == "webull"
        assert status.connected is False, \
            "a venue that did not answer is being published as connected"
        assert status.remote is True
        assert "simulator" not in status.detail, \
            "a remote venue is being described as the in-process simulator"
        assert venue_halt_reason(status, UTC_OPEN) is not None
    finally:
        app.close()


class _UnreachableVenue:
    """Every call fails the way a network does: no answer at all."""

    def list_order_open(self, account_id, pagination_key=None):
        raise OSError("timed out")

    def list_order_history(self, account_id, **kw):
        raise OSError("timed out")


# ===================================== one check per cycle, before the tick
def test_the_venue_was_checked_after_the_decision_it_was_meant_to_gate(tmp_path):
    """A reading taken after the tick gates the *next* tick, a cadence late.

    It used to be taken inside the dashboard publish at the end of ``run_once``,
    so the desk halted on a check up to a full cycle old and the panel and the
    decision were two different readings of the same venue.
    """
    import respx

    from tbot.app import build

    order: list[str] = []

    class _Watched(FakeRemoteVenue):
        def health(self):
            order.append("health")
            reading = VenueHealth(connected=True, detail="ok",
                                  checked_at=dt.datetime.now(dt.UTC))
            self.last_health = reading
            return reading

    with respx.mock:
        app = build({"TBOT_DATA_DIR": str(tmp_path / "halt-order"),
                     "TBOT_DRY_RUN": "true"}, broker=_Watched())
        try:
            original = app.engine.tick

            def watched_tick(now):
                order.append("tick")
                return original(now)

            app.engine.tick = watched_tick
            app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
        finally:
            app.close()

    assert order[:2] == ["health", "tick"], order
    assert order.count("health") == 1, \
        f"the venue was asked {order.count('health')} times in one cycle"
    assert app.dashboard.venue_status is not None
    assert app.dashboard.venue_status.remote is True


def test_a_halted_cycle_left_no_trace_in_the_refusal_log():
    """A halt is its own refusal and needs its own code.

    Filed as ``LEVEL_SHUT`` it would sit in a column beside a quiet news feed,
    and the two could not look more different: one is a smaller desk, the other
    is an open position that cannot be closed.
    """
    from tbot.app import _refusal_code

    dead = FakeRemoteVenue()
    dead.down(OPEN)
    result = engine_for(dead, portfolio=held()).tick(OPEN)
    notice = next(e for e in result.errors if e.startswith("VENUE HALTED"))

    assert _refusal_code(notice) == "VENUE_HALT"
    assert _refusal_code("L2 forbids opening: whatever") == "LEVEL_SHUT"


# ================================================================ the panel
def _panel_state(*, status=None, cycle=None, portfolio=None):
    from tbot.web.api import DashboardState

    state = DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
                "max_chain_staleness_s": 1200},
        portfolio=portfolio, venue_status=status)
    if cycle is not None:
        state.cycles = [cycle]
    return state


def _panel(state):
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    return TestClient(create_app(state)).get("/api/webull").json()


def _render_webull() -> str:
    html = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
            / "web" / "static" / "index.html").read_text(encoding="utf-8")
    fn = re.search(r"function renderWebull\(.*?\n\}", html, re.S)
    assert fn, "renderWebull is gone"
    return fn.group(0)


def test_a_stranded_position_was_a_grey_chip():
    """The dangerous case must be an alarm, and must say what is at risk.

    A panel that looks calm while a position is stranded is worse than one that
    is obviously broken, because the operator has no reason to look closer. The
    quantity and the cost basis are on it because a count is not actionable.
    """
    from tbot.web.api import VenueStatus

    dead = FakeRemoteVenue()
    dead.down(OPEN)
    cycle = engine_for(dead, portfolio=held()).tick(OPEN)

    body = _panel(_panel_state(
        status=VenueStatus(venue="webull", connected=False, remote=True,
                           checked_at=dt.datetime.now(dt.UTC),
                           detail="ReadTimeout"),
        cycle=cycle, portfolio=held()))

    assert body["halted"] is True
    assert body["halt_basis"] == "cycle", \
        "the panel is guessing rather than reading what the cycle recorded"
    assert body["stranded"], "a stranded position is not on the panel"
    row = body["stranded"][0]
    assert row["symbol"] == "TSLA260918C00380000"
    assert row["quantity"] == 1
    assert row["cost_basis"] == pytest.approx(120.0)
    assert body["stranded_cost_basis"] == pytest.approx(120.0)
    assert "CANNOT be closed" in body["halt_note"]

    fn = _render_webull()
    assert "VENUE HALTED" in fn and "CANNOT BE CLOSED" in fn, \
        "the page renders a halt without saying what it costs"
    assert "halt on" in fn, "the alarm element is never switched on"
    assert "stranded" in fn, "the page never reads the stranded positions"


def test_a_halt_showed_nothing_until_a_cycle_had_run():
    """The cycle record can be missing exactly when it matters most.

    Before the first tick of a fresh process, and whenever the trading loop has
    itself stopped, there is no ``venue_halt`` to read. A venue that is remote
    and not connected is an alarm either way.
    """
    from tbot.web.api import VenueStatus

    body = _panel(_panel_state(
        status=VenueStatus(venue="webull", connected=False, remote=True,
                           checked_at=dt.datetime.now(dt.UTC),
                           detail="login rejected"),
        portfolio=held()))

    assert body["halted"] is True
    assert body["halt_basis"] == "reading"
    assert body["stranded"] and body["stranded"][0]["quantity"] == 1


def test_a_simulator_desk_showed_a_halt_banner():
    """F4 is inert on the panel too. The simulator cannot be shown as halted."""
    from tbot.web.api import VenueStatus

    body = _panel(_panel_state(
        status=VenueStatus(venue="simulator", connected=True, remote=False,
                           checked_at=dt.datetime.now(dt.UTC)),
        portfolio=held()))

    assert body["halted"] is False
    assert body["stranded"] == []

    # And an unchecked venue is not an alarm either: nobody having asked is not
    # evidence that anything is down.
    assert _panel(_panel_state(portfolio=held()))["halted"] is False


def test_the_panel_asked_the_venue_to_find_out_if_it_was_down():
    """The handler never calls out, halt included.

    The page polls every five seconds. A venue call per refresh would put a
    network round trip on the critical path of a 60-second cycle -- the shape
    that took 8 of 22 live cycles past 601 seconds against a 60-second budget.
    """
    from tbot.web.api import VenueStatus

    state = _panel_state(
        status=VenueStatus(venue="webull", connected=False, remote=True,
                           checked_at=dt.datetime.now(dt.UTC), detail="down"),
        portfolio=held())

    real = socket.socket.connect

    def refuse(self, *a, **kw):
        raise AssertionError("the halt panel opened a connection of its own")

    socket.socket.connect = refuse
    try:
        body = _panel(state)
    finally:
        socket.socket.connect = real

    assert body["halted"] is True


def test_the_feature_registry_claimed_the_halt_was_live_in_a_simulator_process():
    """The one panel whose job is saying what is live must not overclaim.

    Whether the halt is armed is a property of *this* process: live against a
    remote venue, inert against the in-process simulator, and both are
    supported. A hand-written ``LIVE`` row would be the same claim that
    reported the strategy lab as PLANNED while it was serving twelve books --
    the registry drifting from the thing it describes. So the row is derived.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import VenueStatus, create_app

    def row(state):
        body = TestClient(create_app(state)).get("/api/features").json()
        return next(f for f in body["features"] if f["name"] == "venue halt")

    nobody = row(_panel_state())
    assert nobody["state"] == "OFF"
    assert "nothing has published" in nobody["evidence"]

    sim = row(_panel_state(status=VenueStatus(
        venue="simulator", connected=True, remote=False,
        checked_at=dt.datetime.now(dt.UTC))))
    assert sim["state"] == "OFF", \
        "a simulator process is claiming an armed venue halt"
    assert "cannot go away" in sim["evidence"]

    live = row(_panel_state(status=VenueStatus(
        venue="webull", connected=False, remote=True,
        checked_at=dt.datetime.now(dt.UTC))))
    assert live["state"] == "LIVE"
    assert "NOT ANSWERING" in live["evidence"]
    assert "cannot be closed" in live["evidence"]


def test_a_closed_market_was_blamed_on_the_venue():
    """A false cause on the one panel that must be believed when it alarms.

    At 3am the desk is shut because the market is, and a venue that is also not
    answering did not cause that. Recording it as this cycle's halt would put a
    red banner over a closed market every night and write a refusal row per
    cycle for a desk that had nothing to refuse -- which is how an alarm stops
    being read.

    Whether the venue is working is still published every cycle, on the chip,
    because that is what the operator asked to see.
    """
    closed = dt.datetime(2026, 9, 3, 20, 0, tzinfo=ET)   # 20:00 ET, after hours
    dead = FakeRemoteVenue()
    dead.down(closed)
    result = engine_for(dead, portfolio=held()).tick(closed)

    assert result.market_open is False
    assert result.venue_halt is None, \
        "a closed market is being recorded as a venue outage"
    assert not any(e.startswith("VENUE HALTED") for e in result.errors)
    assert dead.submits == [] and dead.reconciles == 0


def test_a_slower_cadence_welded_the_desk_shut_for_ever():
    """A control a configuration change can silently weld shut is not a control.

    The reading is refreshed once per cycle. With a fixed five-minute staleness
    limit, an operator who raised ``cycle_seconds`` to 600 would have had every
    reading arrive already expired -- a desk halted permanently, with the panel
    reporting a venue that was answering perfectly well and nothing raising.
    """
    venue = FakeRemoteVenue()
    venue.up(OPEN - dt.timedelta(seconds=400))     # last cycle, on a slow cadence

    fast = engine_for(venue, propose=lambda *_: [entry_intent()])
    fast.config = {**fast.config, "cycle_seconds": 60}
    assert fast.tick(OPEN).venue_halt, \
        "a reading 400s old on a 60s cadence is six missed publishes"

    slow = engine_for(venue, propose=lambda *_: [entry_intent()])
    slow.config = {**slow.config, "cycle_seconds": 600}
    assert slow.tick(OPEN).venue_halt is None, \
        "the desk is halted by its own cadence rather than by the venue"

    # And a nonsense cadence falls back to the constant rather than raising or
    # to an unbounded age.
    broken = engine_for(venue, propose=lambda *_: [entry_intent()])
    broken.config = {**broken.config, "cycle_seconds": "not a number"}
    assert broken.tick(OPEN).venue_halt, VENUE_READING_MAX_AGE_S


def test_the_venues_million_dollar_balance_never_reaches_a_risk_rule():
    """The sandbox holds $1,000,000 against a $1,000 mandate.

    Measured 2026-09-14: `total_cash_balance` is exactly that, with
    `day_buying_power` $4,000,000. R2 sizes a position at a fraction of equity,
    so this figure crossing into `AccountState` turns a $233 cap into $250,000.
    It travels in its own field on the reading, and nothing else.
    """
    from tests.test_webull_broker import FakeVenue, Resp, broker

    class _Accounts:
        def get_account_balance(self, account_id, *a, **kw):
            return Resp({"total_cash_balance": "1000000.00",
                         "total_net_liquidation_value": "1000000.00"})

    wb = broker(FakeVenue())
    wb._account_api = _Accounts()    # the balance call goes to the fake too
    reading = wb.health()

    assert reading.connected is True
    assert reading.balance == 1_000_000.0, "the venue's own figure, carried"
    # and it is the ONLY place it appears
    assert reading.detail is not None and "1000000" not in reading.detail


def test_a_balance_that_will_not_load_is_not_a_venue_that_is_down():
    """A venue answering one call and not another is still answering.

    Folding a display-only failure into the health verdict would halt the desk
    -- refusing entries AND exits -- over a number no rule reads.
    """
    from tests.test_webull_broker import FakeVenue, broker

    class _Broken:
        def get_account_balance(self, account_id, *a, **kw):
            raise RuntimeError("404 not found")

    wb = broker(FakeVenue())
    wb._account_api = _Broken()
    reading = wb.health()

    assert reading.connected is True, "the order endpoint answered; that is health"
    assert reading.balance is None, "and the balance is not known, not zero"
