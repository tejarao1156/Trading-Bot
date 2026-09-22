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
import sys

import pytest

from tbot import app as tbot_app
from tbot.app import (
    ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV,
    StrandedBook,
    StrandedBookBroker,
    _desk_broker,
    _held_away_venues,
    build,
    ledger_venues,
    simulator_on_venue_book_allowed,
    stranded_book,
)
from tbot.broker.base import (
    VENUE_UNKNOWN,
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
from tbot.risk.portfolio import Portfolio, VenueMismatch, venue_parts
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import SIMULATED_VENUES
from tbot.storage.trades import rebuild_portfolio, record_order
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
        # What survives the 200-character cut is the correction to the fixed
        # sentence `/api/webull` prints straight after it. The venue name and
        # the lots reach the same panel through `status.venue` and through
        # `_webull_positions`, which is why neither has to fit here. See
        # `test_the_reason_was_cut_before_the_part_that_was_true`.
        assert "WILL NOT REOPEN BY ITSELF" in status.detail, status.detail
        # ... and the whole of it is on the untruncated reading, which is what
        # `CycleResult.venue_halt` and the boot ERROR line carry.
        full = app.engine.broker.health().detail
        assert "webull" in full and "no entries, no exits" in full, full
        assert "TSLA260925C00402500 x1 at webull" in full, full
    finally:
        app.close()


# ================================= the flat book, which is the common state
def test_an_unarmed_process_wrote_phantom_fills_into_a_venue_ledger(tmp_path):
    """The shape the first draft of this guard missed, and the likelier one.

    ``stranded_book`` asks only what is OPEN. ``max_concurrent_positions`` is 1
    and this desk closes intraday, so at most boots the book is flat -- and a
    flat book with no venue armed used to get a plain ``SimulatedBroker`` that
    then traded the whole session into the same store the real fills live in.
    The live ledger carries two such rows already: fill_id 1 and 2, a +1 buy at
    2026-09-14T13:47:29Z and the -1 that closed it five minutes later, both
    ``venue='simulator'``.

    The operator's requirement is "only webull, no phantom or fake buys". Open
    lots alone do not deliver it; the fill history does, and ``load_fills``
    already reads the venue on every row.
    """
    seeded_ledger(tmp_path)
    # Close every Webull lot at Webull, so the BOOK is flat and only the
    # HISTORY says this desk's money has been at a venue.
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    for i, (occ, px) in enumerate(THE_SIX):
        intent = OrderIntent(legs=[Leg(quote=quote(occ_symbol=occ),
                                       side=Side.SELL)],
                             quantity=1, limit_price=px, submitted_at=UTC_OPEN)
        record_order(conn, PlacedOrder(
            order_id=f"webull-close-{i}", idempotency_key=f"closed:{i}",
            status=OrderStatus.FILLED, intent=intent, submitted_at=UTC_OPEN,
            venue="webull",
            fills=[Fill(occ_symbol=occ, quantity=-1, price=px, fees=0.06,
                        filled_at=UTC_OPEN, spread_at_fill=0.04,
                        venue="webull")]))
    conn.close()

    app = built(tmp_path)
    try:
        assert app.engine.portfolio.open_positions == [], \
            "the fixture is not the flat-book shape this test is named for"
        assert stranded_book(app.engine.portfolio) is None, \
            "the open-lot check answered, so the ledger check is untested here"
        assert type(app.engine.broker) is not SimulatedBroker, \
            "a simulator is trading a desk whose money is at a venue"
        assert isinstance(app.engine.broker, StrandedBookBroker)
        assert app.engine.broker.venue == "webull"
        with pytest.raises(BrokerError):
            app.engine.broker.submit(sell_intent(THE_SIX[0][0], 1), "phantom")
        detail = app.engine.broker.health().detail
        assert "flat" in detail and "webull" in detail, detail
    finally:
        app.close()


def test_a_fresh_store_was_halted_by_a_guard_meant_for_a_venue_ledger(tmp_path):
    """``ledger_venues`` is the evidence, and absence of it changes nothing.

    A laptop, every tmp-path store in the suite and the Strategy Lab all have
    ledgers that have never seen a real venue, and they must stay byte for byte
    on a plain ``SimulatedBroker``.
    """
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    migrate(conn)
    assert ledger_venues(conn) == ()

    # A store that has only ever simulated is still not a venue desk.
    record_order(conn, PlacedOrder(
        order_id="sim-1", idempotency_key="sim:1", status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                           quantity=1, limit_price=1.0, submitted_at=UTC_OPEN),
        submitted_at=UTC_OPEN, venue="simulator",
        fills=[Fill(occ_symbol=HELD, quantity=1, price=1.0, fees=0.05,
                    filled_at=UTC_OPEN, venue="simulator")]))
    assert ledger_venues(conn) == ()

    # ... and a ledger that never recorded provenance at all is not evidence
    # of a venue either. Unknown is not zero, and here it is also not "webull":
    # halting every desk that can open a pre-venue-column archive would be a
    # permanent stop derived from an absence.
    conn.execute("UPDATE fill SET venue = NULL")
    conn.commit()
    assert ledger_venues(conn) == ()

    # An unreadable ledger answers `()` rather than raising out of `build`.
    class Broken:
        def execute(self, *_a, **_k):
            raise RuntimeError("database is locked")

    assert ledger_venues(Broken()) == ()
    conn.close()

    # A store that has never traded at all -- the state of every tmp-path
    # ledger in this suite, and of a fresh checkout on a laptop.
    app = built(tmp_path / "never-traded")
    try:
        assert app.engine.portfolio.open_positions == []
        assert type(app.engine.broker) is SimulatedBroker
    finally:
        app.close()


def test_the_six_the_simulator_closed_were_gone_from_the_book(tmp_path):
    """The live store's own shape, end to end, on the base this merges onto.

    The review noted, correctly for the code as it then stood, that the six
    contracts of 2026-09-21 are closed *in the book* by the simulator's three
    fills of 2026-09-22T13:32:41Z, so an ``open_positions`` guard cannot see
    them. ``rebuild_portfolio`` now refuses a cross-venue fill and records it
    instead of applying it, so the six replay as OPEN -- verified against a copy
    of the live store: 42 fills, 37 webull / 5 simulator, three refusals logged,
    and TSLA260925C00402500 x1 + C00400000 x2 + C00397500 x3 back on the book.

    Both halves are asserted here, because the second is what makes the first
    true and it lives in another group's file.
    """
    seeded_ledger(tmp_path)
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    for i, occ in enumerate(("TSLA260925C00402500", "TSLA260925C00400000",
                             "TSLA260925C00397500")):
        qty = (1, 2, 3)[i]
        intent = OrderIntent(legs=[Leg(quote=quote(occ_symbol=occ),
                                       side=Side.SELL)],
                             quantity=qty, limit_price=0.95,
                             submitted_at=UTC_OPEN)
        record_order(conn, PlacedOrder(
            order_id=f"sim-0932-{i}", idempotency_key=f"the-0932-sell:{i}",
            status=OrderStatus.FILLED, intent=intent, submitted_at=UTC_OPEN,
            venue="simulator",
            fills=[Fill(occ_symbol=occ, quantity=-qty, price=1.01, fees=0.0,
                        filled_at=UTC_OPEN, venue="simulator")]))
    conn.close()

    app = built(tmp_path)
    try:
        held = {p.occ_symbol: p.quantity for p in app.engine.portfolio
                .open_positions}
        assert held == {"TSLA260925C00402500": 1, "TSLA260925C00400000": 2,
                        "TSLA260925C00397500": 3}, held
        assert isinstance(app.engine.broker, StrandedBookBroker)
        # ... and it would halt on the ledger alone even if they were not.
        assert ledger_venues(connect(str(tmp_path / "tbot.sqlite3"))) \
            == ("webull",)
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


def test_the_shipped_default_was_flipped_and_nothing_failed():
    """The one line the whole guard rests on, and it was asserted by nothing.

    ``_SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START`` is derived from the host
    environment at import. The two tests either side of this one cover
    env -> function and constant -> broker; nobody covered env -> constant, so
    replacing the initialiser with the literal ``True`` -- shipping the safety
    default DISARMED -- left the whole suite green. A bad conflict resolution
    during the merge, a "simplification", or a reorder that moved the read after
    ``load_dotenv()`` would all do it, and the next dropped plist variable would
    then be 2026-09-22 again.

    The module is re-executed under a private name rather than
    ``importlib.reload``: reload would rebind ``tbot.app``'s globals under every
    other test in this session, and this needs to observe a fresh import, not
    to install one.
    """
    import importlib.util

    name = "tbot._app_reimported_for_the_default_test"

    def constant_under(env: dict[str, str]) -> bool:
        spec = importlib.util.spec_from_file_location(name, tbot_app.__file__)
        module = importlib.util.module_from_spec(spec)
        # Registered before exec because `@dataclass` resolves string
        # annotations through `sys.modules[cls.__module__]`, which is this
        # module while it is still being built.
        sys.modules[name] = module
        try:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(tbot_app.os, "environ", dict(env))
                spec.loader.exec_module(module)
            return module._SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START
        finally:
            sys.modules.pop(name, None)

    assert constant_under({}) is False, \
        "an absent variable armed nothing: the guard shipped DISARMED"
    assert constant_under({"TBOT_ALLOW_WEBULL": "1"}) is False, \
        "an unrelated variable disarmed the guard"
    assert constant_under({ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV: "0"}) is False
    assert constant_under({ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV: "1"}) is True, \
        "the host asked for a simulator over a venue book and was refused"
    assert constant_under({ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV: "yes"}) is True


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
def test_a_lot_whose_venue_the_ledger_never_recorded_was_read_as_the_simulator(
        tmp_path):
    """A pre-venue-column ledger replays as the literal ``"unknown"``, not None.

    The first version of this test asserted ``Position.venue is None`` from a
    hand-built ``Fill``, and the real ledger cannot produce that shape:
    ``load_fills`` reads ``r["venue"] or VENUE_UNKNOWN`` (storage/trades.py), so
    a NULL column replays as the string. Treating that literal as this process
    -- one line in ``_held_away_venues`` -- left every test in this file green.
    So the fixture is built through the real writer now: ``record_order``, the
    column NULLed exactly as the migration leaves it, and ``rebuild_portfolio``.

    A book that cannot say where a lot is held is not evidence that it is held
    here. The cost of being wrong this way is a desk that waits for an operator;
    the cost of the other way, measured on 2026-09-22, is a simulator selling
    six contracts that live at a broker.
    """
    seeded_ledger(tmp_path)
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    conn.execute("UPDATE fill SET venue = NULL")
    conn.commit()
    pf = rebuild_portfolio(conn, 5000.0)
    conn.close()

    assert pf.open_positions, "the fixture replayed an empty book"
    assert {p.venue for p in pf.open_positions} == {VENUE_UNKNOWN}, \
        "the real replay does not produce the shape this test is named for"
    assert VENUE_UNKNOWN is not None and VENUE_UNKNOWN == "unknown"

    stranded = stranded_book(pf)
    assert stranded is not None, "a lot of unknown provenance was read as ours"
    assert stranded.venue == VENUE_UNKNOWN

    # And the hand-built None shape, which a Fill constructed in code still has.
    hand = stranded_book(book_at(None))
    assert hand is not None and hand.venue == VENUE_UNKNOWN

    # Through the chooser, not only through the reader: an unknown-provenance
    # book must shut the desk where the broker is actually picked.
    chosen = _desk_broker(pf, allowed=False, corrected_marks=lambda: {})
    assert isinstance(chosen, StrandedBookBroker)


def test_a_book_that_could_not_be_read_was_assumed_flat():
    """An unreadable book answers "stranded", and it says so rather than
    raising: a cycle never raises, and a check on the path that decides whether
    it is safe to trade must not become a new way to stop the bot.

    **Three shapes of unreadable, and all three go through the chooser.** The
    first version stopped at ``stranded_book`` and built the broker by hand, so
    adding ``or stranded.unreadable`` to ``_desk_broker``'s short circuit --
    which is an easy thing to talk yourself into, since halting a desk because
    sqlite was briefly locked looks like an over-reaction -- left every test
    green. And ``AttributeError`` and a duck-typed object with no
    ``open_positions`` at all both used to fail OPEN, because
    ``getattr(obj, name, default)`` swallows the property's own AttributeError.
    """
    class Locked:
        @property
        def open_positions(self):
            raise RuntimeError("database is locked")

    class HalfBuilt:
        @property
        def open_positions(self):
            raise AttributeError("'NoneType' object has no attribute '_book'")

    class NotABook:
        pass

    for book in (Locked(), HalfBuilt(), NotABook()):
        stranded = stranded_book(book)              # must not raise
        assert stranded is not None, type(book).__name__
        assert stranded.unreadable is True, type(book).__name__
        assert "unknown is not zero" in stranded.describe()
        chosen = _desk_broker(book, allowed=False, corrected_marks=lambda: {})
        assert isinstance(chosen, StrandedBookBroker), (
            f"an unreadable book ({type(book).__name__}) reached a simulator "
            f"through the code that chooses the broker")
        assert chosen.last_health.connected is False
        # The switch still reaches it, in the other direction.
        assert type(_desk_broker(book, allowed=True,
                                 corrected_marks=lambda: {})) is SimulatedBroker


def test_a_compound_venue_label_hid_the_venue_inside_it():
    """A label that merely *contains* a real venue is a book at a real venue.

    Where the compound label comes from changed under this guard's feet and the
    test had to change with it. ``Portfolio.apply_fill`` used to write
    ``"simulator+webull"`` when the fills that built one position disagreed; it
    now raises :class:`VenueMismatch` instead, asserted below through the real
    writer so this test fails the day that reverts. The shape is still live:
    ``venue_parts``' own docstring says a label "can be ``a+b`` on a book
    replayed off a ledger written before this refusal existed", and
    ``load_round_trips`` still writes ``"simulator->webull"`` for a round trip
    whose halves executed in different places. So the legacy position is built
    directly -- the only construction left, now that the writer refuses.
    """
    # The writer refuses, which is why the shape below has to be built by hand.
    pf = book_at("simulator")
    with pytest.raises(VenueMismatch):
        book_at("webull", pf=pf, key="the-second-fill-disagreed")

    for label in ("simulator+webull", "simulator->webull", "webull+simulator"):
        legacy = dataclasses.replace(pf.open_positions[0], venue=label)
        book = dataclasses.replace(
            pf.book, positions={legacy.occ_symbol: legacy})
        replayed = Portfolio(starting_cash=5000.0, _book=book)
        stranded = stranded_book(replayed)
        assert stranded is not None, f"{label} was read as this process"
        assert stranded.venue == "webull", label

    assert _held_away_venues("simulator->webull") == ["webull"]
    assert _held_away_venues("simulator") == []
    assert _held_away_venues(None) == ["unknown"]


# ============================== once at boot, or every cycle: both, and why
def test_the_halt_was_taken_once_at_boot_and_never_looked_again(tmp_path):
    """The reading is recomputed from the live book on every read.

    ``Engine._venue_halt`` asks ``broker.last_health`` once a cycle. A reason
    frozen at construction would name the lots that were stranded at boot and
    go on naming them after the book had moved -- a snapshot of a condition that
    moves, which is the shape of the original defect.

    **Through ``build`` as well as through the class.** Recomputing is worth
    nothing if ``build`` hands the guard a *different* ``Portfolio`` from the
    one the engine trades: it would then faithfully re-read a book nothing ever
    writes to. That is one word in ``build`` -- inlining ``rebuild_portfolio``
    back into the ``Engine(...)`` call -- and with the first version of this
    test it changed nothing anyone could see.
    """
    seeded_ledger(tmp_path)
    app = built(tmp_path)
    try:
        assert app.engine.broker.portfolio is app.engine.portfolio, \
            "the guard was handed a second book, so it re-reads a snapshot"
        app.engine.portfolio.apply_fill(
            Fill(occ_symbol="TSLA260925C00390000", quantity=4, price=0.50,
                 fees=0.06, filled_at=UTC_OPEN, spread_at_fill=0.04,
                 venue="webull"),
            fill_key="booked-after-build-returned")
        assert "TSLA260925C00390000" in app.engine.broker.health().detail
    finally:
        app.close()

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
    assert "WILL NOT REOPEN BY ITSELF" in reading.detail, reading.detail
    assert "Restart with the venue armed" in reading.detail, reading.detail
    assert "left the book" in reading.detail, reading.detail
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


# ================================= what the operator is told, and its length
def test_the_reason_was_cut_before_the_part_that_was_true():
    """``/api/webull`` appends "The bot recovers by itself: the check is
    retaken every cycle." to every halted payload. That is true for a Webull
    outage and FALSE here -- there is no adapter in this process to retake
    anything with -- so the correction has to be in the reason, and the reason
    is cut at 200 characters by ``Application._venue_status``.

    The first version front-loaded the inventory instead and ran to exactly
    200/200 for a six-contract Webull book: the phrase its own test asserted
    ended on the last character, so a two-digit count or a ``webull+unknown``
    label would have pushed it past the cut with nothing failing. The clause
    that must survive therefore names no venue and counts nothing, and every
    shape this guard can build is checked against the same cut.
    """
    shapes = {
        "one venue, six lots": StrandedBook(
            venue="webull",
            lots=(("TSLA260925C00402500", 1, "webull"),
                  ("TSLA260925C00400000", 2, "webull"),
                  ("TSLA260925C00397500", 3, "webull"))),
        "two digits": StrandedBook(
            venue="webull",
            lots=tuple((f"TSLA260925C0040{i:04d}", 4, "webull")
                       for i in range(4))),
        "compound label": StrandedBook(
            venue="webull+unknown",
            lots=(("TSLA260925C00402500", 1, "webull"),
                  ("TSLA260925C00400000", 2, "unknown"))),
        "unknown only": StrandedBook(
            venue=VENUE_UNKNOWN,
            lots=(("TSLA260925C00402500", 1, VENUE_UNKNOWN),)),
        "unreadable": StrandedBook(venue=VENUE_UNKNOWN, unreadable=True),
        "flat, venue ledger": StrandedBook(venue="webull",
                                           traded_at=("webull",)),
        "lots left the book": StrandedBook(venue="webull"),
    }
    for name, book in shapes.items():
        cut = book.describe()[:200]        # exactly what `_venue_status` keeps
        assert "WILL NOT REOPEN BY ITSELF" in cut, f"{name}: {cut}"
        assert "Restart with the venue armed" in cut, f"{name}: {cut}"
        assert "close any open lot by hand" in cut, f"{name}: {cut}"
        # ... and the remedy is a whole clause, never severed mid-word.
        assert cut.index("hand. ") < 200, name
        # The switch that rolls this back is named in the reason itself, not
        # only in a log line that has scrolled away by the third restart.
        assert ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV in book.describe(), name


def test_unknown_was_rendered_as_a_venue_name():
    """``VENUE_UNKNOWN`` is "not a venue and never to be rendered as one" --
    ``broker/base.py`` says so where the constant is defined.

    A pre-venue-column ledger made the first version of the halt read "close the
    position by hand at unknown" and "arm the venue", naming a venue that does
    not exist, on the one line the operator has to act on.
    """
    only = StrandedBook(venue=VENUE_UNKNOWN,
                        lots=((HELD, 1, VENUE_UNKNOWN),)).describe()
    assert "at unknown and" not in only, only
    assert "a venue the ledger never recorded" in only, only

    mixed = StrandedBook(venue=f"webull+{VENUE_UNKNOWN}",
                         lots=((HELD, 1, "webull"),)).describe()
    assert "webull" in mixed
    assert "at webull+unknown" not in mixed, mixed
    assert "never recorded" in mixed, mixed

    # The lot inventory still says `unknown` against the lot itself, because
    # that IS the label on the row, and a row is quoted rather than described.
    assert f"{HELD} x1 at {VENUE_UNKNOWN}" in only, only


def test_the_disarmed_guard_was_invisible_on_every_surface(tmp_path,
                                                           monkeypatch):
    """A read path before a write path, for the dangerous direction too.

    Disarmed, the desk is a plain ``SimulatedBroker`` -- so ``_venue_status``
    took the no-health branch and published "in-process simulator: this venue is
    the bot", ``connected: true``, ``halted: false``. That is the 2026-09-22
    configuration rendered as a normal paper session, with the one ERROR line
    naming the switch already scrolled out of the log. ``/api/protection``
    publishes ``armed`` for the protective-orders switch; this one published
    nothing anywhere.
    """
    seeded_ledger(tmp_path)
    monkeypatch.setattr(tbot_app, "_SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START",
                        True)
    app = built(tmp_path)
    try:
        assert type(app.engine.broker) is SimulatedBroker, \
            "the disarm switch did not reach the code that chooses the broker"
        status = app._venue_status(UTC_OPEN)
        assert status is not None
        assert ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV in status.detail, \
            "nothing on any surface says the guard is off"
        assert "SIMULATOR TRADING A VENUE DESK" in status.detail
        # This branch of `_venue_status` does not truncate today -- only the
        # `health()` branch does -- but the switch's name is inside the first
        # 200 characters anyway (193, measured), so making the two branches
        # consistent later cannot silently drop it.
        assert ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV in status.detail[:200], \
            status.detail[:200]
    finally:
        app.close()

    # ... and armed, the same field is the unremarkable sentence it always was.
    monkeypatch.setattr(tbot_app, "_SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START",
                        False)
    app = built(tmp_path)
    try:
        assert isinstance(app.engine.broker, StrandedBookBroker)
    finally:
        app.close()

    plain = built(tmp_path.parent / "flat")
    try:
        assert type(plain.engine.broker) is SimulatedBroker
        assert plain._venue_status(UTC_OPEN).detail.startswith(
            "in-process simulator"), "a flat laptop's panel changed"
    finally:
        plain.close()


def test_a_second_narrower_spelling_of_the_simulator_venue():
    """One set of simulated venue names, and one splitter, both borrowed.

    The first version of this guard held ``SIMULATOR_VENUE =
    SimulatedBroker.venue`` and split labels with its own ``str.split``. That is
    the duplication ``roundtrips.SIMULATED_VENUES`` exists to end -- its own
    docstring says the rule "was once spelled out twice" -- and it was narrower
    than the canonical set by four names, so a fill stamped ``paper_sim``,
    ``backtest`` or ``lab`` would have read as a venue this process cannot reach
    and halted a desk over a lot that was its own counterparty.
    """
    for name in SIMULATED_VENUES:
        assert _held_away_venues(name) == [], name
        assert _held_away_venues(f"{name}->webull") == ["webull"], name
    assert SimulatedBroker.venue in SIMULATED_VENUES

    # The splitter is the one `apply_fill`'s own interlock uses, so a new
    # separator cannot be honoured on one side of the system and not the other.
    assert _held_away_venues("WEBULL") == ["webull"], \
        "case is normalised by `venue_parts` and this guard did it differently"
    assert venue_parts("simulator+webull") == ["simulator", "webull"]

    import inspect

    src = inspect.getsource(tbot_app._held_away_venues)
    assert "venue_parts(" in src, "a second spelling of the separator"
    assert "SIMULATED_VENUES" in src, "a second spelling of the simulator"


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
