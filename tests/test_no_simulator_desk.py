"""G-V1: no simulator can ever take the desk.

DESIGN-webull-only-trades-2026-09-28.md section 4 (P5, P6, P8, P9, P10),
counter-cases CV1 to CV8, tests T-V1 to T-V7.

The operator's rule: trades execute only at Webull paper. Until this group the
engine's broker on a production path could still be a ``SimulatedBroker`` in two
ways: a store that had never recorded a real-venue fill (a fresh host) got a
plain simulator, and ``TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1`` put one on a desk
whose money is at a venue. Both are gone. The engine's broker from ``main`` is
the Webull adapter or the halting broker, whatever the switches say.

Nothing here reaches a network or places anything: the adapter is only
constructed, and ``main``'s run stages are replaced by a recorder.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
from pathlib import Path

import pytest

import tbot.app as tbot_app
from tbot.app import (
    ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV,
    StrandedBook,
    StrandedBookBroker,
    _desk_broker,
    _live_broker,
    build,
    ledger_venues,
    main,
)
from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.broker.webull import WebullBroker
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import load_fills, record_order
from tests.test_boot_venue_guard import UTC_OPEN, book_at, seeded_ledger
from tests.test_risk_rules import quote

SRC = Path(__file__).resolve().parent.parent / "src" / "tbot"
SWITCH = ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV
CREDS = {"WEBULL_APP_KEY_PAPER": "k", "WEBULL_APP_SECRET_PAPER": "s",
         "WEBULL_ACCOUNT_ID_PAPER": "a"}

#: The three ways a production process runs: the service loop, the served
#: dashboard-plus-loop, and a single cycle.
ENTRY_POINTS = {
    "service": [],
    "serve": ["--serve"],
    "once": ["--once"],
}


@pytest.fixture(autouse=True)
def _no_simulated_desk_in_this_file(monkeypatch):
    """This file states its own opt-in. The suite-wide fixture in ``conftest``
    turns the test-only simulated desk ON so the ~147 tests that trade on a
    temporary store keep working; every test here runs the production default
    instead, which is OFF."""
    monkeypatch.setattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK", False)


def _write_fill(tmp_path, *, venue: str | None, key: str = "x") -> None:
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    migrate(conn)
    q = quote()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.2, submitted_at=UTC_OPEN)
    record_order(conn, PlacedOrder(
        order_id=f"ord-{key}", idempotency_key=f"k:{key}",
        status=OrderStatus.FILLED, intent=intent, submitted_at=UTC_OPEN,
        venue=venue or "unknown",
        fills=[Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.2, fees=0.04,
                    filled_at=UTC_OPEN, spread_at_fill=0.04, venue=venue)]))
    conn.close()


def _store(tmp_path, shape: str) -> None:
    """The ledger shapes CV1 and CV2 name."""
    if shape == "fresh":
        return
    if shape == "simulated-only":
        _write_fill(tmp_path, venue="simulator")
    elif shape == "unknown-only":
        _write_fill(tmp_path, venue=None)
        conn = connect(str(tmp_path / "tbot.sqlite3"))
        conn.execute("UPDATE fill SET venue = NULL")
        conn.commit()
        conn.close()
    elif shape == "webull":
        seeded_ledger(tmp_path)
    else:                                                # pragma: no cover
        raise AssertionError(shape)


class _Records(logging.Handler):
    """A handler on the ``tbot`` logger itself (``app.log``). ``caplog`` sits on the root
    logger, and ``build`` calls ``logging.basicConfig(force=True)``, which
    removes every root handler, so the boot WARNING never reaches it."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture()
def app_log():
    handler = _Records()
    logger = logging.getLogger("tbot")
    logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        logger.removeHandler(handler)


class Ran:
    """What the run stage of ``main`` was handed."""

    def __init__(self):
        self.brokers: list = []
        self.injected: list = []


@pytest.fixture()
def through_main(tmp_path, monkeypatch):
    """Drive ``main``'s real trading path with the run stages recorded.

    ``main`` -> ``build(read_only=False)`` -> ``Engine(broker=...)`` is the
    production wiring, so the broker a test looks at is the one the engine was
    handed by that path and by nothing the test supplied. The three run stages
    (``Application.run_once``, ``_run_loop``, ``_serve``) are replaced by a
    recorder so no cycle fetches anything.
    """
    ran = Ran()
    real_build = tbot_app.build

    def recording_build(*args, **kwargs):
        ran.injected.append(kwargs.get("broker"))
        return real_build(*args, **kwargs)

    def stage(app, *a, **k):
        ran.brokers.append(app.engine.broker)
        return 0

    monkeypatch.setattr(tbot_app, "build", recording_build)
    monkeypatch.setattr(tbot_app.Application, "run_once", stage)
    monkeypatch.setattr(tbot_app, "_run_loop", stage)
    monkeypatch.setattr(tbot_app, "_serve", stage)
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TBOT_SQLITE_PATH", str(tmp_path / "tbot.sqlite3"))
    monkeypatch.setenv("TBOT_DRY_RUN", "true")
    monkeypatch.setenv("TBOT_LOCK_WAIT_S", "0")
    return ran


def _broker_from(ran: Ran, argv: list[str]):
    assert main(argv) == 0
    assert len(ran.brokers) == 1, "the run stage never received the application"
    assert ran.injected == [None], (
        "main's trading path injected a broker into build(): the engine's "
        "broker is no longer the one the production wiring chose")
    return ran.brokers[0]


def _is_halting(broker) -> bool:
    return (type(broker) is StrandedBookBroker
            and broker.last_health.connected is False)


# =========================================================== T-V1 (CV1, CV2)
@pytest.mark.parametrize("entry", sorted(ENTRY_POINTS))
@pytest.mark.parametrize("shape", ["fresh", "simulated-only", "unknown-only"])
def test_an_unarmed_desk_on_a_fresh_store_traded_on_the_simulator(
        through_main, tmp_path, entry, shape):
    """CV1 and CV2, through ``main``'s trading path and not ``_desk_broker``
    alone: no ``SimulatedBroker``; the desk halted with the reason visible;
    zero orders and zero fills written."""
    _store(tmp_path, shape)
    fills_before = len(load_fills(_conn(tmp_path)))
    broker = _broker_from(through_main, ENTRY_POINTS[entry])

    assert not isinstance(broker, SimulatedBroker), (
        f"an unarmed {entry} process over a {shape} store was handed a "
        f"simulator: fills it writes would be stamped 'simulator' into the "
        f"ledger the Webull mandate is judged on")
    assert _is_halting(broker)
    reading = broker.last_health
    assert "Webull paper" in reading.detail
    assert reading.detail.startswith("THIS DESK IS SHUT")
    # And it cannot be made to trade: every order method raises, and nothing
    # reached the ledger.
    with pytest.raises(BrokerError):
        broker.submit(OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                                  quantity=1, limit_price=1.2,
                                  submitted_at=UTC_OPEN), "k")
    assert len(load_fills(_conn(tmp_path))) == fills_before


def _conn(tmp_path):
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    migrate(conn)
    return conn


def test_the_halting_desk_names_webull_so_the_panel_alarms(through_main,
                                                          tmp_path):
    """``/api/webull`` matches the panel on the venue's name, so a desk with no
    venue adapter must publish the venue it should be on."""
    broker = _broker_from(through_main, [])
    assert broker.venue == "webull"


def test_a_halted_fresh_desk_placed_nothing_in_a_cycle(tmp_path):
    """Zero orders and zero fills, driven through the engine and not only the
    broker: a live (not dry-run) tick on the halting desk returns at the venue
    halt, proposes nothing, places nothing and writes nothing."""
    from tbot.market_calendar import ET

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false",
                 "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3")})
    try:
        assert _is_halting(app.engine.broker)
        proposed = []
        app.engine.fetch_news = lambda *a, **k: []
        app.engine.fetch_chain = lambda *a, **k: None
        app.engine.propose = lambda *a, **k: proposed.append(a) or []
        result = app.engine.tick(dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET))
        assert result.venue_halt, "the halt was not recorded on the cycle"
        assert result.orders == [] and result.exits == []
        assert proposed == [], "the proposer ran on a desk that cannot trade"
    finally:
        app.close()
    assert load_fills(_conn(tmp_path)) == []


# ================================================================ T-V2 (CV3, CV4)
def _switch_on(monkeypatch, tmp_path):
    monkeypatch.setenv(SWITCH, "1")
    monkeypatch.setattr(tbot_app, "_IGNORED_SIMULATOR_SWITCH_SET_AT_START",
                        True)


@pytest.mark.parametrize("shape", ["fresh", "webull"])
def test_the_disarm_switch_still_put_a_simulator_on_the_desk(
        through_main, tmp_path, monkeypatch, app_log, shape):
    """CV3: the switch set in the host environment, Webull not armed, a fresh
    or a live ledger: the desk is halted, one WARNING says the switch is
    ignored, and no simulator."""
    _store(tmp_path, shape)
    _switch_on(monkeypatch, tmp_path)
    broker = _broker_from(through_main, ["--once"])
    assert not isinstance(broker, SimulatedBroker)
    assert _is_halting(broker)
    ignored = [r for r in app_log
               if SWITCH in r.getMessage() and "IGNORED" in r.getMessage()]
    assert len(ignored) == 1, [r.getMessage() for r in app_log]
    assert ignored[0].levelno == logging.WARNING


def test_the_disarm_switch_still_put_a_simulator_on_the_desk_when_armed(
        through_main, tmp_path, monkeypatch, app_log):
    """CV4: the same switch, Webull armed: Webull trades, and the switch is
    ignored with the same WARNING."""
    _switch_on(monkeypatch, tmp_path)
    monkeypatch.setattr(tbot_app, "_WEBULL_ARMED_AT_START", True)
    for k, v in CREDS.items():
        monkeypatch.setenv(k, v)
    broker = _broker_from(through_main, ["--once"])
    assert isinstance(broker, WebullBroker)
    ignored = [r for r in app_log
               if SWITCH in r.getMessage() and "IGNORED" in r.getMessage()]
    assert len(ignored) == 1, [r.getMessage() for r in app_log]


def test_the_chooser_takes_no_switch():
    """The signature is the guarantee: there is no parameter through which a
    caller could still say 'allowed'."""
    import inspect
    params = inspect.signature(_desk_broker).parameters
    assert "allowed" not in params
    assert not any("allow" in name for name in params if name != "simulated_desk")


# ================================================================ T-V3
def _every_reason() -> dict[str, StrandedBook]:
    return {
        "no venue": StrandedBook(venue="webull", no_venue=True),
        "unreadable": StrandedBook(venue="unknown", unreadable=True),
        "flat, ledger at a venue": StrandedBook(
            venue="webull", traded_at=("webull",)),
        "flat, ledger at two": StrandedBook(
            venue="webull+ibkr", traded_at=("webull", "ibkr")),
        "lots left the book": StrandedBook(venue="webull"),
        "lots held": StrandedBook(
            venue="webull", lots=(("TSLA260925C00400000", 2, "webull"),)),
        "lots held, unknown venue": StrandedBook(
            venue="unknown", lots=(("TSLA260925C00400000", 2, "unknown"),)),
    }


@pytest.mark.parametrize("name", sorted(_every_reason()))
def test_the_halt_reason_advertised_the_simulator(name):
    """No halt reason contains the switch's name, and every reason keeps its
    remedy inside the first 200 characters (``_venue_status`` cuts there)."""
    reason = _every_reason()[name].describe()
    assert SWITCH not in reason
    assert "TBOT_ALLOW_SIMULATOR" not in reason
    assert "To let a simulator trade" not in reason
    assert "Restart with the venue armed and its credentials" in reason[:200], (
        f"the remedy was cut off in {name!r}: {reason[:200]!r}")
    assert ("trades execute only at Webull paper; no other venue or "
            "simulator is used") in reason


def test_no_halt_text_anywhere_in_app_names_the_switch_except_the_warning():
    """Read from source: the switch's name appears in ``app.py`` only where the
    process says it is IGNORED, never in text an operator is told to act on."""
    tree = ast.parse((SRC / "app.py").read_text())
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = ast.unparse(node)
            if "ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV" in text and \
                    "ignored" not in text.lower():
                offenders.append(text[:120])
    assert offenders == []


def test_the_panel_detail_for_a_halted_desk_keeps_the_remedy_first(tmp_path):
    """What ``/api/webull`` actually serves: the venue status the application
    publishes for the halting broker, cut at 200 characters as the panel cuts
    it. Not connected, remote, remedy first, and the switch never named."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                 "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3")})
    try:
        status = app._venue_status(UTC_OPEN)
    finally:
        app.close()
    assert status is not None
    assert status.connected is False and status.remote is True
    assert status.venue == "webull"
    assert "Restart with the venue armed" in status.detail[:200]
    assert SWITCH not in status.detail


# ================================================================ T-V4
def _arm(monkeypatch, *, creds: bool, endpoint: str | None = None,
         raises: bool = False):
    monkeypatch.setattr(tbot_app, "_WEBULL_ARMED_AT_START", True)
    if creds:
        for k, v in CREDS.items():
            monkeypatch.setenv(k, v)
    if endpoint is not None:
        monkeypatch.setenv("WEBULL_ENDPOINT_PAPER", endpoint)
    if raises:
        def boom(*a, **k):
            raise RuntimeError("the SDK would not construct")
        monkeypatch.setattr(tbot_app, "WebullBroker", boom)


MATRIX = {
    "armed": (dict(creds=True), "webull"),
    "unarmed": (None, "halt"),
    "armed, credentials missing": (dict(creds=False), "halt"),
    "armed, endpoint refused": (
        dict(creds=True, endpoint="api.webull.com"), "halt"),
    "armed, construction raising": (dict(creds=True, raises=True), "halt"),
}


@pytest.mark.parametrize("entry", sorted(ENTRY_POINTS))
@pytest.mark.parametrize("case", sorted(MATRIX))
def test_a_production_entry_point_could_reach_a_simulator(
        through_main, monkeypatch, case, entry):
    """From ``main`` (service, served and ``--once``) the engine's broker is
    the Webull adapter or the halting broker, over armed, unarmed, credentials
    missing, endpoint refused and construction raising. Never a simulator."""
    arm, expected = MATRIX[case]
    if arm is not None:
        _arm(monkeypatch, **arm)
    broker = _broker_from(through_main, ENTRY_POINTS[entry])
    assert not isinstance(broker, SimulatedBroker), case
    if expected == "webull":
        assert isinstance(broker, WebullBroker)
    else:
        assert _is_halting(broker), (case, type(broker))


def test_main_never_injects_a_broker_into_build():
    """P10: ``build(broker=...)`` is for tests. Read from source: the only
    ``build`` call in ``main`` passes no ``broker``."""
    tree = ast.parse((SRC / "app.py").read_text())
    main_fn = next(n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == "main")
    calls = [n for n in ast.walk(main_fn) if isinstance(n, ast.Call)
             and getattr(n.func, "id", None) == "build"]
    assert calls, "main no longer calls build"
    for call in calls:
        assert "broker" not in {kw.arg for kw in call.keywords}


# ================================================================ T-V5 (CV8)
def test_the_suite_opt_in_was_reachable_from_the_host(tmp_path, monkeypatch):
    """CV8. A test that explicitly opts into a simulated desk on a temporary
    store gets one; and the same opt-in cannot be reached from the host
    environment, ``.env`` or the settings table."""
    # (1) the opt-in works, the way the suite uses it.
    monkeypatch.setattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK", True)
    opted = build({"TBOT_DATA_DIR": str(tmp_path / "opted"),
                   "TBOT_DRY_RUN": "true"})
    try:
        assert type(opted.engine.broker) is SimulatedBroker
    finally:
        opted.close()

    # (2) without it, no environment name, .env line or setting produces one.
    monkeypatch.setattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK", False)
    env = {"TBOT_DATA_DIR": str(tmp_path / "host"), "TBOT_DRY_RUN": "true"}
    for name in (SWITCH, "TBOT_SIMULATED_DESK", "TBOT_ALLOW_SIMULATOR",
                 "TBOT_TEST_ONLY_SIMULATED_DESK", "TBOT_BROKER",
                 "TBOT_VENUE", "TBOT_SIMULATOR"):
        env[name] = "1"
        monkeypatch.setenv(name, "1")
    (tmp_path / ".env").write_text(
        "\n".join(f"{k}=1" for k in ("TBOT_SIMULATED_DESK",
                                     "TBOT_ALLOW_SIMULATOR")) + "\n")
    monkeypatch.chdir(tmp_path)
    app = build(env)
    try:
        assert not isinstance(app.engine.broker, SimulatedBroker)
        assert _is_halting(app.engine.broker)
    finally:
        app.close()


def test_the_opt_in_is_a_bare_false_read_from_nothing():
    """Read from source: the constant is a literal ``False`` at module level
    and no code under ``src`` assigns it or derives it from ``os.environ``,
    ``.env``, the config or a settings row."""
    tree = ast.parse((SRC / "app.py").read_text())
    defs = [n for n in tree.body if isinstance(n, ast.AnnAssign)
            and getattr(n.target, "id", None) == "_TEST_ONLY_SIMULATED_DESK"]
    assert len(defs) == 1
    assert isinstance(defs[0].value, ast.Constant) and defs[0].value.value is False

    for path in SRC.rglob("*.py"):
        text = path.read_text()
        if "_TEST_ONLY_SIMULATED_DESK" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) \
                    else [node.target]
                for t in targets:
                    assert getattr(t, "id", None) != "_TEST_ONLY_SIMULATED_DESK", \
                        f"{path} assigns the test-only opt-in"
        assert path.name == "app.py", f"{path} mentions the test-only opt-in"

    from tbot.config import DEFAULTS
    assert not [k for k in DEFAULTS if "simulat" in k.lower()]


def test_the_suite_wide_opt_in_is_installed_by_conftest_only():
    """The autouse fixture in ``tests/conftest.py`` is what turns the opt-in on.
    Run its real body against a scratch ``MonkeyPatch``: it is autouse, it
    makes the constant True, and its ``setattr`` is strict (a rename of the
    constant raises rather than quietly leaving the suite on halted desks)."""
    from tests import conftest

    fixture = conftest._the_suite_opts_into_a_simulated_desk_on_its_temporary_stores
    assert fixture._fixture_function_marker.autouse is True
    body = fixture._get_wrapped_function()

    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK", False)
        body(mp)
        assert tbot_app._TEST_ONLY_SIMULATED_DESK is True
    finally:
        mp.undo()

    # Strict: with the constant absent the fixture body must raise.
    absent = pytest.MonkeyPatch()
    try:
        absent.delattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK")
        with pytest.raises(AttributeError):
            body(absent)
    finally:
        absent.undo()


def test_a_simulated_desk_still_refuses_a_venue_book(monkeypatch):
    """The opt-in only covers the case that used to be 'an ordinary
    SimulatedBroker': a book held at a venue halts whatever the opt-in says."""
    monkeypatch.setattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK", True)
    chosen = _desk_broker(book_at("webull"), corrected_marks=lambda: {},
                          simulated_desk=True)
    assert type(chosen) is StrandedBookBroker
    chosen = _desk_broker(book_at("webull"), corrected_marks=lambda: {},
                          traded_at=("webull",), simulated_desk=True)
    assert type(chosen) is StrandedBookBroker
    flat_but_real = _desk_broker(book_at("simulator"),
                                 corrected_marks=lambda: {},
                                 traded_at=("webull",), simulated_desk=True)
    assert type(flat_but_real) is StrandedBookBroker


# ================================================================ T-V6 (CV7)
def test_a_non_paper_endpoint_armed_the_desk(through_main, monkeypatch):
    """CV7. The adapter refusal itself is pinned by the existing
    ``test_a_file_could_point_the_paper_adapter_at_a_real_market.py::
    test_a_production_endpoint_in_the_paper_slot_armed_real_money_trading``
    (``_live_broker`` returns None, ``WebullBroker`` raises), which is not
    duplicated here. What that test cannot say is what the desk does next: it
    halts, and nothing reaches a real-money host. The full matrix row is in
    ``test_a_production_entry_point_could_reach_a_simulator``; this is the
    single-purpose statement."""
    _arm(monkeypatch, creds=True, endpoint="api.webull.com")
    assert _live_broker({**CREDS, "WEBULL_ENDPOINT_PAPER": "api.webull.com"},
                        armed=True) is None
    broker = _broker_from(through_main, ["--once"])
    assert _is_halting(broker)
    assert not isinstance(broker, (SimulatedBroker, WebullBroker))


# ================================================================ misc guards
def test_a_halt_with_no_venue_is_visible_to_the_panel(through_main):
    """The halt reaches ``Application._venue_status``, which is what
    ``/api/webull`` serves: not connected, remote, and the remedy first."""
    broker = _broker_from(through_main, [])
    assert broker.health().connected is False
    assert "Webull paper" in broker.health().detail


def _write_flat_round_trip(tmp_path, *, venue: str) -> None:
    """A ledger that recorded a real-venue buy and its full sell: the book is
    flat, so only the fill history says this store is a real desk's."""
    conn = connect(str(tmp_path / "tbot.sqlite3"))
    migrate(conn)
    q = quote()
    for i, side in enumerate((Side.BUY, Side.SELL)):
        intent = OrderIntent(legs=[Leg(quote=q, side=side)], quantity=1,
                             limit_price=1.2, submitted_at=UTC_OPEN)
        record_order(conn, PlacedOrder(
            order_id=f"rt-{i}", idempotency_key=f"rt:{i}",
            status=OrderStatus.FILLED, intent=intent, submitted_at=UTC_OPEN,
            venue=venue,
            fills=[Fill(occ_symbol=q.occ_symbol,
                        quantity=1 if side is Side.BUY else -1,
                        price=1.2,
                        fees=0.04, filled_at=UTC_OPEN + dt.timedelta(minutes=i),
                        spread_at_fill=0.04, venue=venue)]))
    conn.close()


def test_ledger_evidence_still_shuts_a_desk_the_opt_in_would_open(
        tmp_path, monkeypatch):
    """A ledger that has recorded a real-venue fill is a real desk's, so even a
    test-opted process over it halts. Driven through ``build`` with the opt-in
    ON over a FLAT book, so the only thing that can shut the desk is the
    ledger evidence (``traded_at``) reaching ``_desk_broker``; an open lot
    would halt it for a different reason and hide a broken evidence path."""
    _write_flat_round_trip(tmp_path, venue="webull")
    conn = _conn(tmp_path)
    assert ledger_venues(conn) == ("webull",)
    conn.close()

    monkeypatch.setattr(tbot_app, "_TEST_ONLY_SIMULATED_DESK", True)
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                 "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3")})
    try:
        assert app.engine.portfolio.open_positions == [], \
            "the fixture is not the flat-book shape this test is named for"
        assert tbot_app.stranded_book(app.engine.portfolio) is None, \
            "the open-lot check answered, so the ledger evidence is untested"
        broker = app.engine.broker
        assert not isinstance(broker, SimulatedBroker), (
            "the test opt-in opened a desk whose ledger recorded a Webull fill")
        assert _is_halting(broker)
        assert broker.traded_at == ("webull",)
    finally:
        app.close()

    # The control: the same opt-in over a store with no real-venue fill is
    # what it is for, a simulated desk.
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    app = build({"TBOT_DATA_DIR": str(fresh), "TBOT_DRY_RUN": "true",
                 "TBOT_SQLITE_PATH": str(fresh / "tbot.sqlite3")})
    try:
        assert type(app.engine.broker) is SimulatedBroker
    finally:
        app.close()
