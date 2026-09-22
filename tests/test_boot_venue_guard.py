"""The boot venue guard. One test per way "a simulator was substituted" hides.

What happened, measured from the live store on 2026-09-22:

* 2026-09-21: six TSLA calls bought at Webull. All six fills carry
  ``venue='webull'``.
* 18:16 that evening an edit to the launchd plist dropped ``TBOT_ALLOW_WEBULL``.
* From 19:17 ``_live_broker`` returned ``None`` and ``build``'s ``or`` chain
  substituted a ``SimulatedBroker`` **while six real Webull positions were
  open**.
* 09:32:41 the next morning that simulator "closed" all six: three fills
  stamped ``venue='simulator'`` for -6 contracts against lots opened
  ``venue='webull'``. The contracts were never sold. The book believes it is
  flat in them; the operator has to close them by hand in the Webull app.

Nothing halted it, and the reason is structural rather than an oversight.
``tbot.ops.health.venue_halt_reason`` says in its own docstring that a broker
which publishes nothing "is not a venue that can go away", so F4 "is
structurally incapable of halting a simulator desk". That is right for a desk
that was *always* a simulator and exactly wrong for one that was supposed to be
on a venue and silently became a simulator: the guard that protects a real venue
is the blind spot the moment a simulator is substituted for one.

Every test below is named after the mistake it refuses. Nothing here reaches a
real venue: no test arms the adapter, and the stranded desk's whole behaviour is
to refuse before any request leaves the process.
"""
import dataclasses
import datetime as dt
import logging

import pytest

from tbot import app as tbot_app
from tbot.app import (
    ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV,
    StrandedBookBroker,
    _desk_broker,
    _held_away_venues,
    build,
    simulator_on_venue_book_allowed,
    stranded_book,
)
from tbot.broker.base import (
    Broker,
    BrokerError,
    Fill,
    OrderStatus,
    PlacedOrder,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)      # a Thursday, mid-session
UTC_OPEN = OPEN.astimezone(dt.UTC)

#: The six contracts, exactly as the live ledger holds them.
THE_SIX = (("TSLA260925C00402500", 0.86),
           ("TSLA260925C00400000", 1.08),
           ("TSLA260925C00400000", 0.98),
           ("TSLA260925C00397500", 1.07),
           ("TSLA260925C00397500", 0.85),
           ("TSLA260925C00397500", 1.02))

HELD = "TSLA260918C00380000"      # what `quote()` describes


# ------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def _guard_armed_whatever_this_host_exports(monkeypatch):
    """Every test below states the switch it is run under.

    ``_SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START`` is read from the host
    environment at import, so a machine that exports the disarm variable would
    otherwise run this whole file against a guard that is off -- and every
    assertion here would pass for the wrong reason.
    """
    monkeypatch.setattr(tbot_app, "_SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START",
                        False)


def book_at(venue: str | None, *, occ: str = HELD, quantity: int = 1,
            pf: Portfolio | None = None, key: str | None = None) -> Portfolio:
    """A book with one open lot opened at ``venue``.

    Built through ``Portfolio.apply_fill`` from a ``Fill`` carrying the venue,
    which is the only writer of ``Position.venue`` there is. ``venue=None`` is
    what a position replayed off a ledger written before the venue column
    existed carries, and it is a case in its own right below.
    """
    pf = pf if pf is not None else Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=occ, quantity=quantity, price=1.20, fees=0.04,
             filled_at=UTC_OPEN - dt.timedelta(minutes=20),
             spread_at_fill=0.04, venue=venue),
        fill_key=key or f"opened-at-{venue}-{occ}")
    return pf


def seeded_ledger(tmp_path) -> None:
    """Write the six Webull fills of 2026-09-21 into a fresh store.

    Through ``record_order``, which is the writer the live path uses, so the
    guard is read off the same ``fill.venue`` column a real session fills in --
    not off a ``Portfolio`` a test handed it directly.
    """
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    migrate(conn)
    for i, (occ, px) in enumerate(THE_SIX):
        intent = OrderIntent(legs=[Leg(quote=quote(occ_symbol=occ),
                                       side=Side.BUY)],
                             quantity=1, limit_price=px, submitted_at=UTC_OPEN)
        record_order(conn, PlacedOrder(
            order_id=f"webull-{i}", idempotency_key=f"the-six:{i}",
            status=OrderStatus.FILLED, intent=intent, submitted_at=UTC_OPEN,
            venue="webull",
            fills=[Fill(occ_symbol=occ, quantity=1, price=px, fees=0.06,
                        filled_at=UTC_OPEN - dt.timedelta(days=1),
                        spread_at_fill=0.04, venue="webull")]))
    conn.close()


def built(tmp_path, **kw):
    return build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                  "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3")}, **kw)


def sell_intent(occ: str, qty: int) -> OrderIntent:
    """The exit the simulator booked at 09:32:41, priced so it would fill."""
    q = quote(occ_symbol=occ, bid=1.00, ask=1.04, last=1.02)
    return OrderIntent(legs=[Leg(quote=q, side=Side.SELL)], quantity=qty,
                       limit_price=0.95, submitted_at=UTC_OPEN)


def ladder_at_full() -> CapabilityLadder:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for name in r.sources:
        r.get(name).record_success(UTC_OPEN, content_ts=UTC_OPEN)
    lad = CapabilityLadder(r)
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    assert lad.level is Level.L4_FULL
    return lad


def engine_for(broker, portfolio, *, propose=None) -> Engine:
    q = quote(bid=0.59, ask=0.63, last=0.61)       # through the stop: -51%
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN,
                         spot=353.0, quotes=[q])
    return Engine(
        ladder=ladder_at_full(), portfolio=portfolio, broker=broker,
        config=load_config(env={}), fetch_news=lambda now: [],
        fetch_chain=lambda now: snap,
        propose=propose if propose is not None else (lambda *_: []),
        marks=lambda: {q.occ_symbol: 0.61}, exit_rules=ExitRules(),
        dry_run=False)


# ================================================== the substitution itself
def test_a_simulator_was_substituted_while_the_book_held_webull_lots(tmp_path):
    """The whole incident, from the ledger up.

    Six fills stamped ``venue='webull'`` are in the store and no venue is armed,
    which is precisely the state the process was in at 19:17 on 2026-09-21.
    ``build`` used to answer that with a ``SimulatedBroker``. There is no
    configuration in which that is the right answer: the contracts are at a
    broker and nothing in this process can reach them.
    """
    seeded_ledger(tmp_path)
    app = built(tmp_path)
    try:
        lots = [(p.occ_symbol, p.quantity, p.venue)
                for p in app.engine.portfolio.open_positions]
        assert sum(q for _o, q, _v in lots) == 6, lots
        assert {v for _o, _q, v in lots} == {"webull"}, lots
        assert not isinstance(app.engine.broker, SimulatedBroker), \
            "a simulator is trading a book held at Webull"
        assert isinstance(app.engine.broker, StrandedBookBroker)
        assert app.engine.broker.venue == "webull"
    finally:
        app.close()


def test_the_simulator_sold_six_contracts_that_live_at_a_broker(tmp_path):
    """The seam, replayed: the sell that produced the venue='simulator' fills.

    The positive control is the point. The same intent through a plain
    ``SimulatedBroker`` fills and stamps ``venue='simulator'`` -- which is the
    row sitting in the live store at 2026-09-22T13:32:41Z -- so "nothing was
    booked" below is the guard and not an inert fixture.
    """
    control = SimulatedBroker().submit(
        sell_intent("TSLA260925C00397500", 3), "the-0932-sell")
    assert control.status is OrderStatus.FILLED, control.reject_reason
    assert [f.venue for f in control.fills] == ["simulator"], \
        "the control never produced the fake fill this test is about"
    assert control.filled_quantity == -3

    seeded_ledger(tmp_path)
    app = built(tmp_path)
    try:
        with pytest.raises(BrokerError) as exc:
            app.engine.broker.submit(sell_intent("TSLA260925C00397500", 3),
                                     "the-0932-sell")
        assert "webull" in str(exc.value)
    finally:
        app.close()


def test_nothing_halted_the_desk_because_a_simulator_cannot_go_away():
    """The guard has to reach the actor, not merely exist.

    ``Engine.tick`` is the actor. It reads ``broker.last_health`` through
    ``venue_halt_reason`` every cycle, and on a halt it returns before
    reconcile, before exits and before entries. This asserts the whole of that
    from a book on its stop -- the exact condition that sold the six.
    """
    pf = book_at("webull")
    proposed = []

    def propose(snap, clusters, result):
        proposed.append(result.at)
        return []

    result = engine_for(StrandedBookBroker(pf, venue="webull"), pf,
                        propose=propose).tick(OPEN)

    assert result is not None, "the cycle raised; a cycle never raises"
    assert result.venue_halt, "the cycle did not record why it sent nothing"
    assert result.level is Level.L0_HALTED
    assert result.orders == [], "an order was placed by a desk with no venue"
    assert result.exits == [], "an exit was placed by a desk with no venue"
    assert proposed == [], "the proposer ran on a desk that cannot trade"
    assert "VENUE HALTED" in result.summary()
    assert "webull" in result.venue_halt


def test_the_stranded_desk_was_invisible_on_the_dashboard(tmp_path):
    """A read path before a write path, and it is one that already existed.

    ``Application._venue_status`` decides what is remote by asking whether the
    broker has a ``health()`` at all. The stranded desk has one, so the panel
    gets ``remote=True, connected=False`` on the very first cycle -- before any
    tick has recorded a halt -- which is the branch ``/api/webull`` alarms on,
    and the one that lists the stranded positions and what they cost.
    """
    seeded_ledger(tmp_path)
    app = built(tmp_path)
    try:
        status = app._venue_status(UTC_OPEN)
        assert status is not None
        assert status.venue == "webull", \
            "the panel cannot render lots it is told belong to another venue"
        assert status.connected is False, \
            "a desk with no venue adapter is published as connected"
        assert status.remote is True, \
            "the panel cannot alarm on a venue it is told is this process"
        assert "webull" in status.detail
        assert "no entries, no exits" in status.detail, \
            "the 200-character panel field was cut before it said anything"
    finally:
        app.close()


# ================================================================ the switch
def test_the_switch_that_disarms_the_guard_reached_nothing(tmp_path,
                                                           monkeypatch):
    """``protective_orders_enabled`` was read, published as ``armed: true``,
    and wired to nothing for four days. One switch, and it must reach the code
    that acts.

    Both directions, because a switch that can only ever say "on" is not a
    switch: armed gives the stranded desk, disarmed gives back the plain
    simulator that shipped before this guard existed.
    """
    seeded_ledger(tmp_path)

    app = built(tmp_path)
    try:
        assert isinstance(app.engine.broker, StrandedBookBroker)
    finally:
        app.close()

    monkeypatch.setattr(tbot_app, "_SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START",
                        True)
    app = built(tmp_path)
    try:
        assert type(app.engine.broker) is SimulatedBroker, \
            "the disarm switch did not reach the code that chooses the broker"
    finally:
        app.close()


def test_a_safety_default_arrived_disarmed():
    """Off by default is for capabilities. A guard against a fake fill is not
    one, so it ships ON and the switch DISARMS it.

    The direction matters and it is the safe one: the plist edit that caused
    this incident *dropped* a variable, and an absent variable here can only
    ever make the desk more careful.
    """
    assert simulator_on_venue_book_allowed({}) is False, \
        "a host that sets nothing got a disarmed guard"
    for off in ("", "   ", "0", "no", "off", "false", "maybe", "TRUE-ish"):
        assert simulator_on_venue_book_allowed(
            {ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV: off}) is False, off
    for on in ("1", "true", "TRUE", "yes", " Yes "):
        assert simulator_on_venue_book_allowed(
            {ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV: on}) is True, on
    assert ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV == \
        "TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK"


# ============================================== what must NOT change at all
def test_a_flat_laptop_was_halted_by_a_guard_meant_for_a_venue_book(tmp_path):
    """The lab, the suite and a developer running this flat all land here.

    A flat book, or one whose every open lot this process's own simulator
    opened, is an ordinary simulator desk and must stay byte-for-byte what it
    was. ``type(...) is SimulatedBroker`` rather than ``isinstance``: a wrapper
    would satisfy ``isinstance`` and would still have changed the default.
    """
    app = built(tmp_path)
    try:
        assert app.engine.portfolio.open_positions == []
        assert type(app.engine.broker) is SimulatedBroker
        assert app.engine.broker.venue == "simulator"
        status = app._venue_status(UTC_OPEN)
        assert status.remote is False and status.connected is True
    finally:
        app.close()

    assert stranded_book(book_at("simulator")) is None, \
        "a lot this process's own simulator opened was read as held away"
    assert stranded_book(Portfolio(starting_cash=5000.0)) is None


def test_an_injected_broker_lost_to_the_boot_guard(tmp_path):
    """``broker=`` is how every test and ``research/lab.py`` supply their own.

    It is first in the ``or`` chain and it stays first. A guard that overrode an
    explicit injection would break thousands of tests to protect a book none of
    them has.
    """
    seeded_ledger(tmp_path)
    mine = SimulatedBroker()
    app = built(tmp_path, broker=mine)
    try:
        assert app.engine.broker is mine
    finally:
        app.close()


def test_the_guard_fired_over_a_venue_that_was_answering(tmp_path, monkeypatch):
    """A live adapter wins and the guard is never even asked.

    ``_desk_broker`` is the third link of the ``or`` chain, so an armed Webull
    is returned before it is reached -- asserted through ``build`` and not
    through a local ``or``, because the ordering of that chain is the thing
    being claimed. A guard that halted a desk which was perfectly able to sell
    would strand the very position it exists to protect.
    """
    class Reachable(Broker):
        venue = "webull"

        def submit(self, intent, idempotency_key):   # pragma: no cover
            raise AssertionError("not reached")

        def cancel(self, order_id):                  # pragma: no cover
            raise AssertionError("not reached")

        def get_order(self, order_id):               # pragma: no cover
            return None

        def reconcile(self):                         # pragma: no cover
            return []

    live = Reachable()
    asked = []
    real = tbot_app._desk_broker
    monkeypatch.setattr(tbot_app, "_desk_broker",
                        lambda *a, **k: asked.append(a) or real(*a, **k))
    monkeypatch.setattr(tbot_app, "_live_broker", lambda *a, **k: live)

    seeded_ledger(tmp_path)
    app = built(tmp_path)
    try:
        assert app.engine.broker is live
        assert asked == [], "the guard was consulted over a venue that answered"
    finally:
        app.close()


# ===================================================== unknown is not zero
def test_a_lot_whose_venue_the_ledger_never_recorded_was_read_as_the_simulator():
    """``Position.venue`` is ``None`` on a ledger written before the column
    existed. A book that cannot say where a lot is held is not evidence that it
    is held here, so it counts as held away and the desk shuts.

    The cost of being wrong this way is a desk that refuses to trade until an
    operator looks at it. The cost of the other way, measured on 2026-09-22, is
    a simulator selling six contracts that live at a broker.
    """
    pf = book_at(None)
    assert pf.open_positions[0].venue is None, "the fixture is not the shape"
    stranded = stranded_book(pf)
    assert stranded is not None, "a lot of unknown provenance was read as ours"
    assert stranded.venue == "unknown"
    assert "unknown" in stranded.describe()


def test_a_book_that_could_not_be_read_was_assumed_flat():
    """An unreadable book answers "stranded", and it says so rather than
    raising: a cycle never raises, and a check on the path that decides whether
    it is safe to trade must not become a new way to stop the bot.
    """
    class Unreadable:
        @property
        def open_positions(self):
            raise RuntimeError("database is locked")

    stranded = stranded_book(Unreadable())          # must not raise
    assert stranded is not None
    assert stranded.unreadable is True
    assert "unknown is not zero" in stranded.describe()
    assert StrandedBookBroker(Unreadable(), venue="unknown") \
        .last_health.connected is False


def test_a_compound_venue_label_hid_the_venue_inside_it():
    """``Portfolio.apply_fill`` writes ``"simulator+webull"`` when the fills
    that built one position disagreed, and a round trip whose two halves
    executed in different places reads ``"simulator->webull"``. Both forms exist
    so a disagreement cannot be hidden; matching a label whole would hide it
    again, and the half that is at a broker is the half that matters.
    """
    pf = book_at("simulator")
    book_at("webull", pf=pf, key="the-second-fill-disagreed")
    label = pf.open_positions[0].venue
    assert "+" in label, f"the fixture did not produce a compound label: {label}"
    stranded = stranded_book(pf)
    assert stranded is not None, f"{label} was read as this process"
    assert stranded.venue == "webull"

    assert _held_away_venues("simulator->webull") == ["webull"]
    assert _held_away_venues("simulator") == []
    assert _held_away_venues(None) == ["unknown"]


# ============================== once at boot, or every cycle: both, and why
def test_the_halt_was_taken_once_at_boot_and_never_looked_again():
    """The reading is recomputed from the live book on every read.

    ``Engine._venue_halt`` asks ``broker.last_health`` once a cycle. A reason
    frozen at construction would name the lots that were stranded at boot and
    go on naming them after the book had moved -- a snapshot of a condition that
    moves, which is the shape of the original defect.
    """
    pf = book_at("webull", occ="TSLA260925C00397500")
    broker = StrandedBookBroker(pf, venue="webull")
    first = broker.last_health.detail
    assert "1 open contract" in first, first

    pf.apply_fill(
        Fill(occ_symbol="TSLA260925C00400000", quantity=2, price=1.08,
             fees=0.06, filled_at=UTC_OPEN, spread_at_fill=0.04,
             venue="webull"),
        fill_key="a-lot-that-arrived-after-boot")

    later = broker.last_health.detail
    assert "3 open contract" in later, later
    assert "TSLA260925C00400000" in later, \
        "the halt is still naming the book as it was at boot"


def test_the_halt_lifted_itself_when_the_book_went_flat():
    """It must not.

    This process still has no adapter, so it can neither open nor close
    anything at the venue. A desk that quietly resumed trading on the simulator
    the moment the lots left the book would be the same substitution one cycle
    later. Restarting with the venue armed is the remedy, and the reading says
    so.
    """
    broker = StrandedBookBroker(Portfolio(starting_cash=5000.0), venue="webull")
    reading = broker.last_health
    assert reading.connected is False, \
        "a desk with no adapter published itself as connected"
    assert "restarted" in reading.detail
    with pytest.raises(BrokerError):
        broker.reconcile()


def test_a_simulator_desk_was_handed_a_venue_lot_mid_process():
    """Why the *choice of broker* may be made once while the *halt* is made
    every cycle.

    A ``SimulatedBroker`` stamps ``venue="simulator"`` on every fill it
    produces and its ``reconcile()`` returns only its own orders, so the only
    fills that can enter a book whose broker is the simulator are the
    simulator's own. Change either and ``_desk_broker``'s reasoning has to
    change with it -- which is what this asserts, rather than leaving it to be
    remembered.
    """
    sim = SimulatedBroker()
    assert sim.venue == "simulator"
    placed = sim.submit(sell_intent("TSLA260925C00397500", 1), "one-sale")
    assert placed.venue == "simulator"
    assert {f.venue for f in placed.fills} == {"simulator"}
    assert all(o.venue == "simulator" for o in sim.reconcile())


# ============================================= the decision, said out loud
def test_the_dangerous_configuration_was_silent(caplog):
    """Disarming this guard is a choice an operator may make, and it is not one
    that may be made quietly: a book held at a venue and traded by a simulator
    has to leave a line naming the switch that allowed it.
    """
    with caplog.at_level(logging.ERROR, logger="tbot.app"):
        chosen = _desk_broker(book_at("webull"), allowed=True,
                              corrected_marks=lambda: {})
    assert type(chosen) is SimulatedBroker
    said = "\n".join(r.getMessage() for r in caplog.records)
    assert ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV in said, said
    assert "webull" in said, said

    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="tbot.app"):
        halted = _desk_broker(book_at("webull"), allowed=False,
                              corrected_marks=lambda: {})
    assert isinstance(halted, StrandedBookBroker)
    said = "\n".join(r.getMessage() for r in caplog.records)
    assert "HALTED" in said, said


def test_the_stranded_desk_answered_a_request_it_could_not_make():
    """Every order method raises, and none of them returns something plausible.

    The engine never reaches them -- ``tick`` returns at the halt, before
    reconcile, before exits, before entries -- and that is exactly why they
    raise: the one thing this class exists to prevent is a fill that never
    happened being written into the book as though it had.
    """
    broker = StrandedBookBroker(book_at("webull"), venue="webull")
    with pytest.raises(BrokerError):
        broker.submit(sell_intent(HELD, 1), "an-order")
    with pytest.raises(BrokerError):
        broker.cancel("some-order")
    with pytest.raises(BrokerError):
        broker.get_order("some-order")
    with pytest.raises(BrokerError):
        broker.reconcile()
    assert dataclasses.is_dataclass(broker.health())
    assert broker.health().connected is False
