"""Suite-wide isolation.

Two jobs, both of them about the same thing: a test's result must depend on
what that test does, and on nothing else.

The first is that no test reaches a third party unless the operator asked for
one. The second is that the process globals this system keeps on purpose -- one
bot, one memory -- are put back between tests, because the suite is many bots
in one process and a global that survives a test makes the next test's
assertion a statement about test order.

Every fixture below was written after a leak was measured, not in anticipation
of one. The measurement is in each docstring.
"""
import ast
import contextlib
import datetime as dt
import errno
import functools
import gzip
import ipaddress
import json
import logging
import os
import re
import socket
from pathlib import Path

import pytest

# DATA-DIR (21 Nov 2026): the generic guard against any test write under the live data folder (a new module, so this
# file takes one import; see its docstring). The PD-2 marker guard below stays as it was. The import is tolerant for the same
# reason `_child_python_module` is: `test_a_test_reached_a_third_party_host`, `test_the_root_logger_leaked_between_tests` and
# `test_webull_chain_suite_isolation` copy THIS file into a scratch tree to run a nested pytest, where there is no `tests`
# package. In the real tree the import cannot fail without `tests/test_the_suite_never_writes_under_the_real_data_dir.py`
# failing first (it imports the module and checks that this file carries both fixtures).
with contextlib.suppress(ImportError):
    from tests._real_data_dir_guard import (  # noqa: F401  (fixtures: autouse and overridable)
        _no_test_writes_under_the_real_data_dir,
        _real_data_dir_for_guard,
    )

# LEARNING-ARCHIVE (22 Nov 2026): the suite never sets an immutable file flag (one tolerant import, as above). See its docstring.
with contextlib.suppress(ImportError):
    from tests._archive_flags_off import (  # noqa: F401  (fixtures: autouse and opt-in)
        _archive_flag_stub,
        archive_flag_calls,
        real_archive_flags,
    )

FIXTURES = Path(__file__).parent / "fixtures"
CHAIN_GZ = FIXTURES / "tsla_chain_20260903.json.gz"
SRC_TBOT = Path(__file__).resolve().parent.parent / "src" / "tbot"

# The fixture is a real Cboe response captured 2026-09-03 13:48:11 UTC.
SNAP_ASOF = dt.date(2026, 9, 3)
SNAP_INGEST = dt.datetime(2026, 9, 3, 13, 50, 0, tzinfo=dt.UTC)


# ------------------------------------- children import the code under test
def _child_python_module():
    """``tests/_child_python.py``, or ``None`` in a COPY of this conftest.

    ``test_money_suite_isolation`` and ``test_webull_chain_suite_isolation``
    copy this file into a scratch tree to run a nested pytest; there is no
    ``tests`` package and no checkout beside it, and their in-process imports
    come from a ``pythonpath`` ini. Nothing in them starts a child that needs a
    shim. In the real tree the import cannot fail without
    ``test_a_child_python_imported_the_main_checkout`` failing first.
    """
    try:
        from tests import _child_python
    except ImportError:
        return None
    return _child_python


def pytest_configure(config):
    """Export a colon-free ``tbot`` shim on ``PYTHONPATH`` for the session.

    The venv is an editable install of the MAIN checkout, so a test's child
    interpreter in a worktree imported main's code and judged the wrong thing.
    ``tests/_child_python.py`` explains the mechanism; the export is undone in
    ``pytest_unconfigure`` and happens nowhere else.

    The third-party-host guard is installed beside it, for the same reason it is
    removed beside it: both are process-wide and both belong to the session.
    """
    module = _child_python_module()
    if module is not None:
        module.install()
    # ``config`` is ``None`` when ``test_a_child_python_imported_the_main_checkout``
    # drives the hooks by hand in a probe process; no option was given there.
    if config is None or not config.getoption("--network"):
        install_the_third_party_host_guard()
    ship_the_paper_loss_switches_on_for_the_old_suite()
    hold_the_long_term_entry_gate_at_the_old_rule_for_the_old_suite()


def pytest_unconfigure(config):
    """Put ``PYTHONPATH`` back and delete the shim directory."""
    module = _child_python_module()
    if module is not None:
        module.uninstall()
    uninstall_the_third_party_host_guard()
    put_the_paper_loss_switches_back()
    put_the_long_term_entry_gate_back()


LONG_TERM_ENTRY_GATE_KEY = "long_term_entry_gate"
_shipped_entry_gate: dict[str, object] = {}
"""G-W (6 Dec 2026): ``long_term_entry_gate`` as shipped (``multi_tf``), kept while the suite runs it at ``legacy_1m``. Empty when not held."""


def hold_the_long_term_entry_gate_at_the_old_rule_for_the_old_suite() -> None:
    """Run the whole session with ``long_term_entry_gate`` ``legacy_1m``, from COLLECTION onward.

    The F2 gate (G-W, 6 Dec 2026) ships ON (``multi_tf``): it refuses every ``long_term`` buy that has no prepared inputs, a bar book
    ``on`` and a passing rule. About twenty test files call ``_long_term_intents`` or ``_make_proposer`` with ``load_config(...)`` built
    at import (some at MODULE level) and expect the old one-minute rule's intents; a fixture that patched only per test would leave the
    module-level configurations carrying ``multi_tf``. The same pattern as :func:`ship_the_paper_loss_switches_on_for_the_old_suite`.
    The tests of the gate itself request ``real_long_term_entry_gate`` (or set the key on the configuration they build).
    """
    try:
        from tbot.config import DEFAULTS
    except Exception:
        return
    if LONG_TERM_ENTRY_GATE_KEY in DEFAULTS and LONG_TERM_ENTRY_GATE_KEY not in _shipped_entry_gate:
        _shipped_entry_gate[LONG_TERM_ENTRY_GATE_KEY] = DEFAULTS[LONG_TERM_ENTRY_GATE_KEY]
        DEFAULTS[LONG_TERM_ENTRY_GATE_KEY] = "legacy_1m"


def put_the_long_term_entry_gate_back() -> None:
    try:
        from tbot.config import DEFAULTS
    except Exception:
        return
    for key, value in _shipped_entry_gate.items():
        DEFAULTS[key] = value
    _shipped_entry_gate.clear()


PAPER_LOSS_SWITCHES = ("paper_loss_halts_enabled", "paper_friction_budget_enabled")
"""PAPER-LOSS-HALTS-OFF (18 Nov 2026): the two paper-account switches, both False as shipped."""

_shipped_paper_loss_switches: dict[str, object] = {}
"""The two DEFAULTS as shipped (False), kept while the suite runs them True. Empty when the suite
is not holding them."""


def ship_the_paper_loss_switches_on_for_the_old_suite() -> None:
    """Run the whole session with both paper-loss DEFAULTS True, from COLLECTION onward.

    About sixty test files build the paper configuration at MODULE level
    (``CFG = {**load_config(env={}), ...}``), which is evaluated at import, before any per-test
    fixture can patch anything: a patch that lived only in a fixture left those constants carrying
    the shipped False, and eighteen tests of the kill switch, the drawdown halt and the streak halt
    silently tested a desk that never halts (found on the first run of PAPER-LOSS-HALTS-OFF). So the
    two values are set here, in ``pytest_configure``, and put back in ``pytest_unconfigure``. The
    one test that reads the shipped default asks for ``real_paper_loss_switches``.
    """
    try:
        from tbot.config import DEFAULTS
    except Exception:                  # a probe process with no tbot on its path: nothing to hold
        return
    for key in PAPER_LOSS_SWITCHES:
        if key in DEFAULTS and key not in _shipped_paper_loss_switches:
            _shipped_paper_loss_switches[key] = DEFAULTS[key]
            DEFAULTS[key] = True


def put_the_paper_loss_switches_back() -> None:
    try:
        from tbot.config import DEFAULTS
    except Exception:
        return
    for key, value in _shipped_paper_loss_switches.items():
        DEFAULTS[key] = value
    _shipped_paper_loss_switches.clear()


# ----------------------------------------- no test reaches a third-party host
_LOOPBACK_NAMES = frozenset({"localhost", "ip6-localhost", "ip6-loopback"})

_guard_original: dict[str, object] = {}
"""The three socket entry points as they were before the guard, by name. Empty
when the guard is not installed."""

_guard_state = {"test": None, "allowed": False}
"""``test`` is the id of the test now running (``None`` between tests);
``allowed`` is True for a test marked ``network``."""

_guard_attempts: list[tuple[str, str]] = []
"""``(test id, "host:port")`` for every blocked connection to a non-loopback
address, in the order they were attempted. The per-test fixture below drains it."""


def is_loopback_address(address) -> bool:
    """True when a ``socket`` address names this machine and only this machine.

    ``connect`` and ``create_connection`` take different shapes: an
    ``AF_INET`` tuple ``(host, port)``, an ``AF_INET6`` tuple
    ``(host, port, flowinfo, scope)``, an ``AF_UNIX`` path (str or bytes), or
    something this suite has no business with. A path is local by definition;
    a name is local only if it is ``localhost``; the empty string and
    ``0.0.0.0`` are how a socket addresses its own host. Anything that cannot
    be read as local is treated as NOT local -- the guard errs towards
    blocking, because a false block fails loudly in a test and a false allow is
    the silent leak this exists to end.
    """
    if isinstance(address, (str, bytes, os.PathLike)):
        return True
    try:
        host = address[0]
    except (TypeError, IndexError, KeyError):
        return False
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    if host == "" or host.lower().rstrip(".") in _LOOPBACK_NAMES:
        return True
    host = host.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_loopback or str(ip) == "0.0.0.0"


def _describe(address) -> str:
    try:
        return f"{address[0]}:{address[1]}"
    except (TypeError, IndexError, KeyError):
        return repr(address)


def _refuse(address) -> bool:
    """Record ``address`` and say whether the connection must be refused."""
    if _guard_state["allowed"] or is_loopback_address(address):
        return False
    _guard_attempts.append((_guard_state["test"] or "<outside a test>", _describe(address)))
    return True


def install_the_third_party_host_guard() -> None:
    """Make every non-loopback connection fail, and remember who tried.

    ``getaddrinfo`` alone is not enough: a literal IP never resolves, and
    ``asyncio`` resolves in an executor and then calls ``sock.connect``. So the
    three places a Python program actually dials are patched --
    ``socket.socket.connect``, ``socket.socket.connect_ex`` and
    ``socket.create_connection`` (which ``httpcore``, and so ``httpx``, uses and
    which carries the HOST NAME, where ``connect`` only carries the resolved
    IP). Resolution itself is left alone, so a name is never looked up for a
    connection that is about to be refused.

    The refusal is an ``OSError`` because that is what a dead network looks
    like, and every fetcher in this code treats it as an outage and carries
    on. That is the measured problem -- 34 tests reached a vendor, every
    connection failed, every one passed -- so a refusal alone changes nothing.
    The record is what fails the test: ``_no_test_reaches_a_third_party_host``.

    Idempotent: a second call while installed does nothing.
    """
    if _guard_original:
        return
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_create = socket.create_connection
    _guard_original.update(connect=real_connect, connect_ex=real_connect_ex,
                           create_connection=real_create)

    def connect(self, address):
        if _refuse(address):
            raise OSError(errno.ENETUNREACH,
                          f"the test suite is offline: {_describe(address)}")
        return real_connect(self, address)

    def connect_ex(self, address):
        if _refuse(address):
            return errno.ENETUNREACH
        return real_connect_ex(self, address)

    def create_connection(address, *args, **kwargs):
        if _refuse(address):
            raise OSError(errno.ENETUNREACH,
                          f"the test suite is offline: {_describe(address)}")
        return real_create(address, *args, **kwargs)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.create_connection = create_connection


def uninstall_the_third_party_host_guard() -> None:
    """Put the three socket entry points back. Safe when not installed."""
    if not _guard_original:
        return
    socket.socket.connect = _guard_original["connect"]
    socket.socket.connect_ex = _guard_original["connect_ex"]
    socket.create_connection = _guard_original["create_connection"]
    _guard_original.clear()
    _guard_attempts.clear()


# --------------------------------------------------- the network is opt-in
def pytest_addoption(parser):
    """``--network`` runs the tests that call a live third party."""
    parser.addoption(
        "--network", action="store_true", default=False,
        help="run tests marked `network`, which call live third-party hosts")


def pytest_collection_modifyitems(config, items):
    """Skip every ``network`` test unless ``--network`` was given.

    The marker was registered in ``pyproject.toml`` and acted on by nobody:
    ``addopts`` does not deselect it, so a plain ``pytest tests/`` called a
    live vendor. Measured by patching ``socket.socket.connect`` for the whole
    suite: exactly one test connected out -- ``test_bars.py::
    test_live_fetch_returns_a_readable_chart``, to 104.18.19.17:443 -- and it
    fails whenever that vendor is slow, rate-limits, or publishes fewer bars
    than the regime reader needs, which its own docstring records happening on
    2026-09-08.

    Deselecting rather than deleting: a live test is the only thing that proves
    a live path, which is this repository's standing practice. It just has to
    be asked for, so that a suite run answers a question about this code and
    not about someone else's afternoon.
    """
    if config.getoption("--network"):
        return
    skip = pytest.mark.skip(reason="needs the network; run with --network")
    for item in items:
        if item.get_closest_marker("network"):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_test_reaches_a_third_party_host(request):
    """A test that dials a host outside this machine fails, however it handles the error.

    Measured on ``f98a6f6`` by patching ``socket.socket.connect`` and
    ``getaddrinfo`` over the whole suite: 34 distinct tests in 8 files reached
    stockanalysis.com or one of the 18 news hosts. Every connection failed, the
    code treats a failed connection as an outage by design, and so every one of
    those tests passed -- on a network that was not there. On a machine that
    answered they would have been testing a vendor's afternoon, and they were
    not testing what they claimed under either network.

    The socket guard installed in ``pytest_configure`` refuses the connection;
    that alone changes nothing, because the fetchers swallow the refusal. This
    fixture is what makes it loud: whatever the guard recorded during the test
    is listed in a failure at teardown. A test marked ``network`` is exempt (it
    is skipped unless ``--network`` is given anyway), and under ``--network``
    the guard is not installed at all.

    Nothing is added to an exemption list to make a test pass. A test that
    needs a server starts one on loopback; a test whose subject is the
    application's cycle replaces the third-party seams with ``offline_world``.
    """
    _guard_attempts.clear()
    _guard_state["test"] = request.node.nodeid
    _guard_state["allowed"] = request.node.get_closest_marker("network") is not None
    try:
        yield
    finally:
        _guard_state["test"] = None
        _guard_state["allowed"] = False
        mine = [(t, h) for t, h in _guard_attempts if t == request.node.nodeid]
        _guard_attempts.clear()
    if mine:
        hosts = sorted({h for _, h in mine})
        pytest.fail(
            f"this test dialled {len(mine)} time(s) a host outside this machine "
            f"({', '.join(hosts)}). The connection was refused and the code under "
            "test treated that as an outage, so every assertion may still have "
            "passed -- on a network that does not exist. Use the offline_world "
            "fixture, or a loopback server, or mark the test `network`.",
            pytrace=False)


@pytest.fixture
def offline_world(monkeypatch):
    """The third-party seams of the application, answering as an outage does.

    The body is in ``tests/offline_support.py`` and is imported here, not at the
    top of this file, because two tests copy this conftest into a scratch tree
    where there is no ``tests`` package; nothing in that tree requests the
    fixture, so the import never runs there.
    """
    from tests.offline_support import make_the_world_offline

    make_the_world_offline(monkeypatch)


@pytest.fixture(autouse=True)
def _agent_layer_off_unless_a_test_asks(monkeypatch):
    """No test reaches OpenRouter, and no test depends on this machine's ``.env``.

    Set to an empty string rather than deleted: ``build`` calls ``load_dotenv``,
    which fills in any key that is *absent* from the environment, so a delete is
    undone from the operator's own ``.env`` and the suite would then behave
    differently on the one machine that has credentials -- constructing a live
    client, fetching the model catalogue, and putting a network call inside
    ``build``. A present-but-empty key is the switch that stays off.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "")


MODEL_KEY_PREFIXES = ("OPENROUTER_", "TYPESAFE_")
MODEL_KEY_NAMES = ("OPENROUTER_API_KEY", "OPENROUTER_SHADOW_KEY", "TYPESAFE_API_KEY")


def model_key_names(environ) -> list[str]:
    """Every environment name that could hold a model provider's key.

    Every ``OPENROUTER_*`` and ``TYPESAFE_*`` name present in ``environ``, plus the
    names the code reads whether or not they are present.
    """
    present = [name for name in environ if name.startswith(MODEL_KEY_PREFIXES)]
    return sorted({*present, *MODEL_KEY_NAMES})


@pytest.fixture(autouse=True)
def _no_test_could_see_an_openrouter_key(monkeypatch):
    """No test sees ANY model key this machine's ``.env`` or shell holds.

    The fixture above blanks the bot's own name only. The sidecar's key
    (``OPENROUTER_SHADOW_KEY``) and the decision provider's are different names,
    and ``build`` calls ``load_dotenv``, which fills in every name that is
    *absent*: a test that reached it on this machine would have been handed a paid
    key. So every ``OPENROUTER_*`` and ``TYPESAFE_*`` name already present in the
    environment is set to the empty string, and the names the code reads are set
    too whether present or not. Present-but-empty, not deleted, for the reason
    given above.
    """
    for name in model_key_names(os.environ):
        monkeypatch.setenv(name, "")


@pytest.fixture(autouse=True)
def _the_once_per_boot_memory_of_the_settings_overlay_lasts_one_test():
    """`tbot.storage.config_sync._NAMED_ONCE` is one process's memory of which deliberate settings
    rows `apply_overlay` has already named at INFO (S-C11: once per boot, not once per cycle). The
    suite is many boots in one process, so a row named by one test is silent in the next, and a test
    that asserts its INFO line passes or fails by the order it runs in.

    Measured 21 Nov 2026 (W2-LEARN): the 34 files that touch `apply_overlay` and read the log, run in
    reverse order, failed once:
    `test_a_row_the_shadow_mechanism_itself_wrote_is_not_reported_stale.py::
    test_the_boot_told_the_operator_to_clear_a_row_shadow_auto_promotion_wrote` (the test after it in
    the file names the same key at the same value first). Cleared before and after every test; the two
    S-C11 files keep their own fixtures, which now only repeat this one. Looked up in `sys.modules`
    so a test that never imports `config_sync` does not start importing it."""
    import sys

    def forget() -> None:
        memory = getattr(sys.modules.get("tbot.storage.config_sync"), "_NAMED_ONCE", None)
        if memory is not None:
            memory.clear()

    forget()
    yield
    forget()


@pytest.fixture(autouse=True)
def _the_suite_never_shares_a_request_window_with_the_live_bot(
    monkeypatch, tmp_path_factory,
):
    """No test reads or writes the live bot's shared Webull request ledger.

    The chain builder counts its requests in a file so a second process on the
    same key (a restart, a blue-green candidate) sees them; by default that file
    is ``~/.trading-bot/webull-rate/``, on the very machine the live paper bot
    runs on. Without this a test would write fake-clock timestamps into the
    live bot's window, and two tests would share one window with each other.
    One fresh directory per test, so a test's request count depends on that
    test alone.
    """
    monkeypatch.setenv(
        "TBOT_CHAIN_RATE_DIR",
        str(tmp_path_factory.mktemp("webull-rate")))


def real_data_dir() -> Path:
    """The live bot's data folder, taken from the password database and not from HOME (a test, or a guarded run, may change
    HOME): ``<home of the user>/.trading-bot``."""
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".trading-bot"


@pytest.fixture()
def _pd2_real_data_dir() -> Path:
    """The folder the guard below calls the real one. A fixture and not a bare call, so the test of the guard can point it at a
    temporary folder with a fixture of the same name in its own module (this ``conftest`` is imported by pytest as ``conftest``
    and by ``from tests.conftest import ...`` as ``tests.conftest``: two module objects, so patching an attribute of one does not
    reach the other)."""
    return real_data_dir()


@pytest.fixture(autouse=True)
def _no_test_writes_the_pd2_marker_under_the_real_data_dir(monkeypatch, _pd2_real_data_dir):
    """No test writes the PD-2 once-a-day marker (``big_moves_nightly.json``) into the live bot's data folder (N5 of the second
    verification of W2-RECORDS, 21 Nov 2026: the file appeared in the live ``~/.trading-bot`` at 14:29 ET).

    ``tbot.research.big_moves`` has no fallback to the real data folder (a config with no ``data_dir`` covers nothing), but a
    test that builds an application with the default configuration, with hunk H9 applied, points ``data_dir`` at it. The marker's
    one writer, ``_write_state``, is wrapped: a write whose directory is the real data folder is refused, recorded, and fails
    the test at teardown, so the test that did it is the one named. The fixture yields the refusals so the guard can be tested
    (``tests/test_the_suite_never_writes_the_pd2_marker_to_the_real_data_dir.py``)."""
    from tbot.research import big_moves

    refused: list[str] = []
    real_write = big_moves._write_state

    def guarded(data_dir, state):
        try:
            inside = Path(data_dir).expanduser().resolve().is_relative_to(Path(_pd2_real_data_dir).resolve())
        except (OSError, ValueError, RuntimeError):
            inside = False
        if inside:
            refused.append(str(data_dir))
            return False
        return real_write(data_dir, state)

    monkeypatch.setattr(big_moves, "_write_state", guarded)
    yield refused
    assert not refused, f"a test wrote the PD-2 marker under the real data folder: {refused}"


@pytest.fixture(autouse=True)
def _the_suite_never_reaches_a_real_venue(monkeypatch):
    """No test arms the Webull adapter, whatever this machine's ``.env`` says.

    The same shape as the OpenRouter fixture above and written for the same
    measured reason: ``build`` calls ``load_dotenv``, and the operator's ``.env``
    on this machine contains ``TBOT_ALLOW_WEBULL=1`` together with live App Key,
    App Secret and account id. Present-but-empty is the switch that stays off; a
    delete would be refilled from the file.

    ``app._WEBULL_ARMED_AT_START`` is what ``build`` actually reads, and it was
    computed at import from whatever the environment held when pytest started.
    It is forced False here so that a suite run on the operator's own machine
    cannot construct a client against a real venue, make network calls inside
    ``build``, or place anything. Tests that are *about* the arming gate set it
    deliberately, through this same attribute.
    """
    disarm_the_venue(monkeypatch)


def disarm_the_venue(monkeypatch) -> None:
    """The body of the fixture above, callable on its own so a test can hold it
    to account.

    ``raising`` is left at its default of True, and that is the point of this
    function existing. It was ``raising=False``, which on a missing attribute
    *creates* one and returns quietly: rename ``_WEBULL_ARMED_AT_START`` in
    ``app.py`` and this line would have gone on setting a name ``build`` no
    longer reads, the venue would be armed from the shell's environment at
    import, and every suite run from an armed shell would construct a real
    Webull client inside ``build`` -- with nothing failing to say so. A guard
    that can stop guarding without a sound is not a guard. Now a rename fails
    every test at setup, which is the loudest thing a suite can do.
    ``test_the_venue_disarm_could_silently_patch_a_name_build_no_longer_reads``
    holds it there.
    """
    monkeypatch.setenv("TBOT_ALLOW_WEBULL", "")
    import tbot.app

    monkeypatch.setattr(tbot.app, "_WEBULL_ARMED_AT_START", False)


@pytest.fixture(autouse=True)
def _the_suite_opts_into_a_simulated_desk_on_its_temporary_stores(monkeypatch):
    """The suite's own, explicit opt-in to a simulated desk (G-V1, CV8).

    Trades execute only at Webull paper, so a production ``build`` on a store
    that has never recorded a real-venue fill now halts instead of getting a
    ``SimulatedBroker``. About 147 tests build the application on a temporary
    store and trade on a simulator, so they opt in here, through the one
    test-only module constant ``app._TEST_ONLY_SIMULATED_DESK``.

    That constant is a bare literal ``False`` in ``src`` that nothing reads from
    the environment, ``.env`` or a settings row, which is the whole point: this
    fixture is the only thing that can turn it on, and
    ``test_the_suite_opt_in_was_reachable_from_the_host`` holds it there. A test
    about production behaviour turns it back off explicitly.

    ``raising`` is left at its default of True, so a rename of the constant
    fails every test at setup instead of quietly leaving the suite on halted
    desks or, worse, the opt-in silently unwired.

    The retired ``TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK`` warning flag is forced
    False as well, so a suite run from a shell that still exports the variable
    does not log a warning from every build.
    """
    import tbot.app

    monkeypatch.setattr(tbot.app, "_TEST_ONLY_SIMULATED_DESK", True)
    monkeypatch.setattr(tbot.app, "_IGNORED_SIMULATOR_SWITCH_SET_AT_START", False)


WEBULL_DATA_SWITCHES = ("TBOT_WEBULL_QUOTES", "TBOT_WEBULL_CHAIN")
"""The two host switches that arm the Webull DATA reader (design section 5)."""

WEBULL_DATA_SETTINGS = ("WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET",
                        "WEBULL_DATA_ENDPOINT", "WEBULL_DATA_REGION")
"""Every ``WEBULL_DATA_*`` name the reader reads. Blanked by name as well as
by prefix, so a key that is absent now cannot be filled in later by
``load_dotenv``, which only fills names that are absent."""


def blank_webull_data(monkeypatch) -> None:
    """The body of ``_no_ambient_webull_data`` below, callable on its own.

    Present-but-empty rather than deleted, for the reason the OpenRouter and
    venue fixtures above give: ``build`` calls ``load_dotenv``, which fills in
    any key that is *absent*, so a delete would be undone from the operator's
    ``.env`` inside the very call this exists to protect. An empty switch is
    off (``armed_for``), empty credentials make ``from_env`` return ``None``,
    and an empty endpoint is the sandbox default.
    """
    names = set(WEBULL_DATA_SWITCHES) | set(WEBULL_DATA_SETTINGS)
    names |= {k for k in os.environ if k.startswith("WEBULL_DATA_")}
    for name in sorted(names):
        monkeypatch.setenv(name, "")


@pytest.fixture(autouse=True)
def _no_ambient_webull_data(monkeypatch):
    """No test arms the Webull DATA reader from this machine's environment.

    Measured by the WB-2 round-4 verifier: ``tests/test_measure_webull_chain.py``
    executed its script at collection, and the script ran python-dotenv's
    ``load_dotenv`` over the operator's real ``.env`` at import. That put
    ``TBOT_WEBULL_QUOTES`` and the ``WEBULL_DATA_*`` pair into ``os.environ``
    for the whole session -- before any fixture, so ``_pristine_environment``
    restored every test to an environment that already held them -- and 18
    ``from_env`` calls across 9 unrelated tests built an armed reader for
    ``api.webull.com``, which is also the real-money order host. Nothing
    dialled it in that run; nothing in the suite stopped it either.

    The disarm above covers the trading switch only. This covers the data
    reader's two switches and every ``WEBULL_DATA_*`` setting, whatever put
    them there. A test that is about arming sets them itself, through
    ``monkeypatch``, after this has run.
    """
    blank_webull_data(monkeypatch)


# ------------------------------------------------- the real-money switch, blanked

WEBULL_LIVE_SETTINGS = ("WEBULL_APP_KEY_LIVE", "WEBULL_APP_SECRET_LIVE",
                        "WEBULL_ACCOUNT_ID_LIVE")
"""The three names ``tbot.money.load_live_credentials`` writes and RM-E's
live adapter reads (design section 2.3). Blanked by name as well as by
prefix, the same reasoning as ``WEBULL_DATA_SETTINGS`` above: a key absent now
cannot be filled in later by ``load_dotenv``, which only fills names that are
absent -- and this machine's live desk, once provisioned, will define these
in a file, never in ``.env``, but a test must not depend on that being true."""

MONEY_SWITCH_NAMES = ("TBOT_MONEY", "TBOT_ALLOW_REAL_MONEY", "TBOT_DEMOTE")
"""``TBOT_MONEY`` (``tbot.money.MONEY_KEY``) selects paper or real money.
``TBOT_ALLOW_REAL_MONEY`` (``broker.registry.REAL_MONEY_KEY``) is the second,
separate consent switch a funded venue needs. ``TBOT_DEMOTE`` is the
operator's demote-only host list (design section 3.5) -- there is deliberately
no promote-by-hand switch to blank alongside it.

None of the three is credential- or endpoint-shaped by
``_looks_credential_shaped``'s rules (no ``_KEY``/``_SECRET``/``_TOKEN``/
``_URL``/``_ENDPOINT``/``_ACCOUNT_ID`` substring, and ``TBOT_ALLOW_REAL_MONEY``
is the only one of the three that starts with ``TBOT_ALLOW_``), and none is a
key in ``tbot.config.DEFAULTS`` -- ``TBOT_MONEY`` by design (section 2.2, "not
a config key"), and the other two because neither is a config value at all.
So none of them is reached by ``credential_shaped_env_names_read_under`` or by
``config_derived_env_override_names`` below, and each needs blanking here by
name, exactly as the design's build-group table for RM-A specifies.
"""


def blank_real_money_switch(monkeypatch) -> None:
    """The body of ``_no_ambient_real_money_switch`` below, callable on its
    own, following ``blank_webull_data``'s shape.

    Present-but-empty, not deleted: ``build`` calls ``load_dotenv``, which
    only fills a name that is *absent*, so deleting one here would let the
    operator's own ``.env`` or shell put it right back the moment ``build``
    runs inside a test.
    """
    names = set(MONEY_SWITCH_NAMES) | set(WEBULL_LIVE_SETTINGS)
    names |= {k for k in os.environ if k.startswith("WEBULL_") and k.endswith("_LIVE")}
    for name in sorted(names):
        monkeypatch.setenv(name, "")


@pytest.fixture(autouse=True)
def _no_ambient_real_money_switch(monkeypatch):
    """No test builds an app, or calls anything in ``tbot.money``, under this
    machine's own real-money switch or live credentials, whatever is set in
    the operator's shell or ``.env``.

    Not yet reachable from ``build()`` -- ``tbot.money`` is unwired until
    RM-H -- but blanked from the moment the module exists, the same way
    ``WEBULL_DATA_*`` was blanked before anything read it, so no later test
    written against a real desk starts from an environment that happens to
    carry ``TBOT_MONEY=real`` because some other test, or this machine's own
    shell, set it and nothing here put it back.
    """
    blank_real_money_switch(monkeypatch)


def watch_webull_readers(monkeypatch) -> list[str]:
    """Record every Webull DATA reader built from what the test inherited.

    The body of ``_no_inherited_production_webull_reader`` below, callable on
    its own. Returns the list it appends to; the fixture fails the test when
    it is not empty.

    "Inherited" is judged against the environment as the test *found* it,
    after the blanking above: a reader whose endpoint is not the sandbox and
    equals the inherited ``WEBULL_DATA_ENDPOINT``, or whose key equals a
    non-empty inherited ``WEBULL_DATA_APP_KEY``, was armed by something the
    test did not set. A test that passes its own mapping, constructs the
    reader with its own arguments, or ``monkeypatch.setenv``\\s the endpoint
    has set it itself, and none of those can match an inherited empty value.
    Wrapped at ``__init__`` rather than ``from_env`` so a reader built
    directly from ``os.environ`` (as ``scripts/compare_webull_chain.py`` does)
    is watched as well.
    """
    import functools

    from tbot.data.webull_quotes import DEFAULT_DATA_ENDPOINT, WebullQuotes

    inherited_endpoint = os.environ.get("WEBULL_DATA_ENDPOINT", "").strip()
    inherited_key = os.environ.get("WEBULL_DATA_APP_KEY", "").strip()
    violations: list[str] = []
    real_init = WebullQuotes.__init__

    @functools.wraps(real_init)
    def watched_init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        endpoint = str(getattr(self, "_endpoint", "")).strip()
        key = str(getattr(self, "_app_key", "")).strip()
        if endpoint != DEFAULT_DATA_ENDPOINT and endpoint == inherited_endpoint:
            violations.append(
                f"a Webull DATA reader was built for {endpoint!r}, a "
                "non-sandbox host this test inherited rather than set")
        elif inherited_key and key == inherited_key:
            violations.append(
                f"a Webull DATA reader for {endpoint!r} was built from "
                "credentials this test inherited rather than set")

    monkeypatch.setattr(WebullQuotes, "__init__", watched_init)
    return violations


@pytest.fixture(autouse=True)
def _no_inherited_production_webull_reader(monkeypatch, _no_ambient_webull_data):
    """Fail any test that builds a Webull DATA reader it did not ask for.

    The blanking fixture above is the prevention; this is the alarm for the
    day it stops being enough -- a new ``WEBULL_DATA_*`` name the reader
    learns to read, a fixture renamed, a module that loads ``.env`` somewhere
    nobody looked. It depends on the blanking fixture by name so the
    environment it compares against is the one the test actually started
    with. ``tests/test_webull_chain_suite_isolation.py::
    test_collecting_the_suite_armed_a_production_webull_reader`` holds both
    of them to account, in a separate pytest process, against an
    operator-shaped ``.env`` with dummy values.
    """
    violations = watch_webull_readers(monkeypatch)
    yield
    if violations:
        pytest.fail("; ".join(violations), pytrace=False)


@pytest.fixture(scope="session")
def chain_bytes() -> bytes:
    return gzip.open(CHAIN_GZ, "rb").read()


@pytest.fixture(scope="session")
def chain_payload(chain_bytes) -> dict:
    return json.loads(chain_bytes)


@pytest.fixture(scope="session")
def snapshot(chain_bytes):
    from tbot.data.chain import parse_cboe

    return parse_cboe(chain_bytes, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)


@pytest.fixture(autouse=True)
def _reset_learned_state():
    """Clear learned source weights between tests.

    They are process-global by design -- one bot, one set of learned weights --
    and that is right in production and wrong in a test suite, where one test
    running the learning loop would otherwise change what every later test
    measures. This was found rather than anticipated: after the calibrator was
    wired into news scoring, a test asserting a source's *prior* began seeing a
    learned weight of 0.144 instead of 0.30.
    """
    from tbot.data.news import set_learned_reliability

    set_learned_reliability(None)
    yield
    set_learned_reliability(None)


@pytest.fixture(autouse=True)
def _reset_news_cluster_memory():
    """Clear `cluster_items`' cross-cycle memory between tests.

    `_FIRST_SEEN_BY_NEWS_ID` and `_CLUSTER_ID_BY_NEWS_ID` are process-global by
    design -- one bot, one memory of when a story first arrived and which
    cluster_id it owns -- explicitly modelled on `_LEARNED_RELIABILITY` above
    (see both modules' docstrings), and wrong in a suite for the same reason
    `_reset_learned_state` exists: a test that reuses a news_id -- this
    repository's own deterministic natural key, so real fixtures do reuse
    them, e.g. the SEC EDGAR accession string
    `tests/test_the_8k_route_has_never_executed.py` passes to its `_filing`
    helper across five separate test functions -- would otherwise leak its
    cached first-seen instant or cluster_id into whatever test runs next in
    the same process, corrupting a decay score or a cluster_id an unrelated
    test never asked to share.

    Found on REST3-7's review, not anticipated: only
    `tests/test_a_story_reseeded_or_restamped_each_cycle.py` cleared these two
    caches, and only for its own tests, so any other test file reusing a
    news_id was exposed to test-order-dependent leakage exactly like the one
    `_reset_learned_state` was written to prevent for learned weights.
    `tests/test_the_news_id_cache_leaked_between_unrelated_tests.py` holds the
    leak to account, deliberately without a local fixture of its own, so it
    exercises this one.
    """
    from tbot.data.news import _CLUSTER_ID_BY_NEWS_ID, _FIRST_SEEN_BY_NEWS_ID

    _FIRST_SEEN_BY_NEWS_ID.clear()
    _CLUSTER_ID_BY_NEWS_ID.clear()
    yield
    _FIRST_SEEN_BY_NEWS_ID.clear()
    _CLUSTER_ID_BY_NEWS_ID.clear()


@pytest.fixture(autouse=True)
def _reset_lead_time_warning_dedup():
    """Clear the CAL-1 lead-time warning's once-per-day log dedup between tests.

    `tbot.data.events._LEAD_TIME_WARNING_SAID` is process-global by design --
    one bot, one log, one memory of which (kind, event, day) it has already
    warned about -- modelled directly on `_FIRST_SEEN_BY_NEWS_ID` above. Left
    unreset, one test's call to `earnings_coverage`/`deliveries_coverage` for a
    given event and day would silence the identical warning for every later
    test in the same process that calls it for that same event and day,
    making a `caplog` assertion pass or fail depending on test order rather
    than on what that test itself does.
    """
    from tbot.data.events import _LEAD_TIME_WARNING_SAID

    _LEAD_TIME_WARNING_SAID.clear()
    yield
    _LEAD_TIME_WARNING_SAID.clear()


@pytest.fixture(autouse=True)
def _empty_news_replay_cache():
    """Start every test with no feed's news cached for replay.

    ``data.sources._LAST_ITEMS`` holds what each feed last returned, replayed
    while the feed answers 304 or is not due. That is process-global by design
    -- one bot, one memory of what each source said -- and wrong in a suite,
    where the previous test's items are still in it.

    Measured: ``test_app.py::test_a_single_cycle_runs_with_every_feed_mocked``
    leaves one story cached under each of the fifteen enabled feeds, and it
    survives to the end of the session. The not-ok branch of ``fetch_news``
    replays that cache rather than dropping a feed's news for the cycle, so a
    feed mocked to 403 in a later test *delivered* stories, and the assertion
    that was supposedly about the mock was really about test order.

    ``test_fetch.py`` carries its own copy of this cleanup, written when the
    leak was found there. This is the durable home: the leak crosses files, so
    the containment has to as well.

    ``_PENDING`` goes with it, and for the same reason. It holds the futures of
    feeds that had not answered when the stage's clock ran out, so that the next
    cycle harvests them rather than asking twice; one left behind by an earlier
    test would make the next test's poll reuse a stale answer, or skip the
    request the test is about.

    ``_SLOTS_TAKEN`` joins them, and with it the file it is now written to.
    The shared-host rotation is persisted so that a restart cannot put every
    contended host back to its first member, which means an unguarded suite
    run would both *read* the operator's live rotation -- making a test about
    whose turn it is a test about what the bot did this morning -- and *write*
    to ``~/.trading-bot`` from a test. ``_SLOT_STATE_PATH`` is set to ``None``,
    which is the module's own "memory only" setting; a test that is about
    persistence points it at ``tmp_path`` itself.
    """
    from tbot.data import sources
    from tbot.data.sources import _LAST_ITEMS, _PENDING, _SLOTS_TAKEN

    live_path = sources._SLOT_STATE_PATH
    sources._SLOT_STATE_PATH = None
    sources._SLOT_STATE_LOADED = False
    _LAST_ITEMS.clear()
    _PENDING.clear()
    _SLOTS_TAKEN.clear()
    yield
    _LAST_ITEMS.clear()
    _PENDING.clear()
    _SLOTS_TAKEN.clear()
    sources._SLOT_STATE_LOADED = False
    sources._SLOT_STATE_PATH = live_path


@pytest.fixture(autouse=True)
def _never_the_operators_database(monkeypatch):
    """No test reaches the real Postgres, ever.

    ``build()`` calls ``load_dotenv()``, and on this machine ``.env`` holds a
    live ``SUPABASE_DB_URL``. Any test that constructs an application therefore
    connected to the operator's own database and ran ``apply_schema`` (DDL) and
    ``settings.seed`` -> ``purge_excluded()`` (a DELETE) against the
    ``bot_config`` table the live bot reads its limits from. Values happened to
    survive because the seed is ``ON CONFLICT DO NOTHING``, so nothing was
    corrupted -- but a suite that can issue DDL against production is one edit
    away from being the thing that takes the bot down, and it was reached by
    running the tests, which is the one action that is meant to be safe.

    ``load_dotenv`` does not overwrite a key that is already set, so setting it
    empty here is enough: ``PostgresMirror`` reads ``... or None`` and runs on
    local storage, which is the mode the suite is asserting anyway.

    ``tests/test_postgres_mirror.py`` sets its own DSN through ``monkeypatch``,
    which still wins -- this only removes the *ambient* one.
    """
    monkeypatch.setenv("SUPABASE_DB_URL", "")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "")


# ------------------------------------------------- every credential, scanned
_CREDENTIAL_SHAPE_SUBSTRINGS = (
    "_KEY", "_SECRET", "_TOKEN", "_URL", "_ENDPOINT", "_ACCOUNT_ID")
_ENV_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]*")


def _looks_credential_shaped(name: str) -> bool:
    """True for a name shaped like a credential, endpoint or arm switch.

    The design's own patterns (``*_KEY``, ``*_SECRET``, ``*_TOKEN``, ``*_URL``,
    ``*_ENDPOINT``, ``*_ACCOUNT_ID*``, ``TBOT_ALLOW_*``) are read here as
    *contains*, not *ends with*: ``WEBULL_APP_KEY_PAPER`` does not end in
    ``_KEY``, but it is still a real key, one scope narrower than the plain
    name. Anchoring the match to the end would let every ``_PAPER`` variant --
    exactly the names F1 measured as unblanked -- slip back through.
    """
    if not _ENV_NAME_RE.fullmatch(name):
        return False
    if name.startswith("TBOT_ALLOW_"):
        return True
    return any(s in name for s in _CREDENTIAL_SHAPE_SUBSTRINGS)


@functools.cache
def credential_shaped_env_names_read_under(root: Path) -> frozenset[str]:
    """Every credential-, endpoint- or arm-switch-shaped string literal in
    ``root``'s Python source, found by parsing it -- not a hand list.

    Every string constant in every module is checked, not only the ones
    written directly inside a ``.get(...)`` or ``os.environ[...]`` call. That
    is deliberate: ``tbot.broker.webull.PAPER_APP_KEY_ENV`` holds the literal
    ``"WEBULL_APP_KEY_PAPER"`` and is read as ``env.get(PAPER_APP_KEY_ENV)`` --
    one level of indirection a call-site-only scan would miss -- and
    ``LEGACY_TRADING_ENV_NAMES`` holds four more that are read by iterating
    the tuple. Both are still found here because the literal itself is still
    somewhere in the tree. A name that turns out to be an unrelated constant
    (an ``__all__`` entry, a dict key) rather than an environment read is
    blanked for nothing, which costs nothing; a credential the scan missed
    would cost real money. Unknown is not zero, so this errs toward finding
    too much.

    Cached per ``root``: this walks and parses every file under it, and is
    called once per test by the autouse fixture below. ``root`` must be a
    resolved, hashable ``Path`` for the cache to key correctly.
    """
    names: set[str] = set()
    if not root.exists():
        return frozenset(names)
    for path in sorted(root.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(), filename=str(path))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and _looks_credential_shaped(node.value)):
                names.add(node.value)
    return frozenset(names)


KNOWN_UNSHAPED_CREDENTIAL_ALIASES = ("DATABENTO", "PYTH", "PYTH_API_KEY")
"""Real credential names the scan above cannot find on its own.

``tbot.data.databento.api_key`` accepts the bare ``DATABENTO`` (the name the
operator's ``.env`` used before ``DATABENTO_API_KEY`` existed). That one is a
real, live-reachable credential, and it carries no ``*_KEY``, ``*_SECRET``,
``*_TOKEN``, ``*_URL``, ``*_ENDPOINT`` or ``*_ACCOUNT_ID*`` suffix and does not
start with ``TBOT_ALLOW_``, so no shape-based scan can derive it from the source.
Kept as a short, named, cited exception rather than widening the shape patterns
to match a word that happens to be a short company name, which would start
matching things that are not credentials at all.
``test_a_new_credential_name_was_not_blanked_in_tests`` holds this list to
account, the same as it holds the scan.

``PYTH`` and ``PYTH_API_KEY`` are the two names the Pyth spot source read
(``tbot.data.spot.pyth_key``, removed on 26 Nov 2026: P1). Nothing in ``src``
reads either now, and the scan finds ``PYTH_API_KEY`` by shape only while a
literal of it stands in the source, which none does. The operator's ``.env`` still
holds a key, and a test that built the app must never be handed it, so both stay
here: fail-safe only, with no reader to guard. ``tests/test_pyth_is_gone.py``
holds them to account.
"""


def config_derived_env_override_names() -> frozenset[str]:
    """The ``TBOT_<KEY>`` names ``tbot.config.ENV_OVERRIDES`` generates that a
    test must never inherit from the operator's ``.env``: the credential- or
    endpoint-shaped ones, and every arm switch that ships off by default.

    Found by review (FU-1, findings on F1): ``ENV_OVERRIDES`` is built at
    import time as ``{f"TBOT_{key.upper()}": key for key in DEFAULTS}``, so a
    name like ``TBOT_PROTECTIVE_ORDERS_ENABLED`` -- a real, currently-wired arm
    switch that ``broker/webull.py``'s ``protective_orders_armed()`` and
    ``engine.py`` both gate real order submission on -- never exists as a
    literal string anywhere in ``src/tbot``. ``credential_shaped_env_names_
    read_under`` parses source text for string *literals*, so it is
    structurally blind to this whole class of name: it cannot find
    ``TBOT_PROTECTIVE_ORDERS_ENABLED`` (which also has no ``*_KEY``/``*_SECRET``/
    ``*_TOKEN``/``*_URL``/``*_ENDPOINT``/``*_ACCOUNT_ID`` shape and no
    ``TBOT_ALLOW_`` prefix, so widening the shape patterns would not have
    caught it either) or ``TBOT_SUPABASE_URL`` (which *is* ``_URL``-shaped, per
    ``storage/config_table.py``'s own ``NEVER_SHARED`` classification of
    ``supabase_url`` as a credential, but is likewise never written as a
    literal).

    This reads the generator itself -- every key in ``tbot.config.DEFAULTS``,
    the same, single, already-scanned source ``ENV_OVERRIDES`` is built from
    -- rather than re-deriving the ``TBOT_{key.upper()}`` spelling by hand (a
    second implementation of that rule would drift from ``config.py``'s own
    the moment either changed), and keeps *every* name generated that way:

    * ``_looks_credential_shaped(name)`` -- the same test the literal scan
      applies, run here against the generated name rather than a source
      literal, which is what catches ``TBOT_SUPABASE_URL``.
    * ``DEFAULTS[key] is False`` -- an arm switch's own shipped default,
      derived from source exactly as the shape check is, not a hand-picked
      name. This is the general form of what ``webull_quotes.py``'s
      docstring already states as this codebase's rule for arming --
      "arming is a host action, never a shipped default" -- so any key that
      ships ``False`` is, by that rule, a switch an inherited ``.env`` must
      never be able to flip to ``True`` inside a test. It is what catches
      ``protective_orders_enabled``, whatever it or the next switch like it
      is named. (One more key ships ``False`` today, ``source_google_news_enabled``
      -- an ordinary feature flag, not a money switch, but blanking it costs
      nothing: it already defaults to ``False``, so an empty override changes
      nothing a test would observe.)

    Deliberately **not** every key ``ENV_OVERRIDES`` can generate:
    ``TBOT_COMMISSION_PER_CONTRACT`` (default ``0.0``, no credential shape) is
    a real, intended override path -- ``tests/test_app.py::
    test_build_writes_the_operators_dotenv_into_the_process_environment``
    exists specifically to prove a ``.env`` line reaches it through
    ``build()`` -- and blanking it unconditionally was tried and broke that
    test and its neighbour, which is why this filters rather than takes the
    whole ``ENV_OVERRIDES`` set.
    """
    from tbot.config import DEFAULTS, ENV_OVERRIDES

    return frozenset(
        name for name, key in ENV_OVERRIDES.items()
        if _looks_credential_shaped(name) or DEFAULTS[key] is False)


@pytest.fixture(autouse=True)
def _no_ambient_credential_the_code_reads(monkeypatch):
    """No test reaches a paid or live service this machine's ``.env`` names,
    whatever new credential ``src/tbot`` learns to read.

    Measured (F1, ``SIDE-tests-load-real-credentials``): the existing fixtures
    above blank ``TBOT_ALLOW_WEBULL``, the Webull DATA switches and settings,
    ``OPENROUTER_API_KEY`` and the ``SUPABASE_*`` names -- a hand-picked list
    that never grew to match the operator's ``.env``, which also defines
    ``DATABENTO_API_KEY``, ``TBOT_ALLOW_REAL_MONEY``,
    ``TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK``, ``ALPACA_API_KEY``,
    ``ALPACA_API_SECRET``, ``WEBULL_APP_KEY_PAPER``, ``WEBULL_APP_SECRET_PAPER``,
    ``WEBULL_ACCOUNT_ID_PAPER``, ``WEBULL_ENDPOINT_PAPER``,
    ``WEBULL_DATA_APP_KEY``, ``WEBULL_DATA_APP_SECRET``,
    ``WEBULL_DATA_ENDPOINT`` and more. ``build()`` calls ``load_dotenv()``,
    which fills only *absent* names, so a test that builds the app could pick
    any of these up and spend real money, place a real paper order or read a
    real key.

    This fixture blanks the union of ``credential_shaped_env_names_read_under``
    (rescanned every session against the live ``src/tbot`` tree, so a new
    credential added later is blanked without anyone editing this file),
    :data:`KNOWN_UNSHAPED_CREDENTIAL_ALIASES` (the two the scan cannot find on
    its own by shape) and :func:`config_derived_env_override_names` (every
    ``TBOT_<KEY>`` name ``tbot.config.ENV_OVERRIDES`` can generate, which the
    literal-string scan cannot find at all because the name is built, not
    written -- added on review, see that function's docstring for the arm
    switch this closes). It does not replace the fixtures above -- their
    reasons are kept -- it only stops a *new* one from being the next
    unblanked name.

    Present-but-empty rather than deleted, for the same reason as every
    fixture above: ``load_dotenv`` fills in only what is *absent*.
    """
    for name in credential_shaped_env_names_read_under(SRC_TBOT):
        monkeypatch.setenv(name, "")
    for name in KNOWN_UNSHAPED_CREDENTIAL_ALIASES:
        monkeypatch.setenv(name, "")
    for name in config_derived_env_override_names():
        monkeypatch.setenv(name, "")


@pytest.fixture(autouse=True)
def _pristine_environment():
    """Put ``os.environ`` back exactly as the test found it.

    ``monkeypatch`` covers what a test sets deliberately. This covers what the
    *code under test* sets: ``build`` calls ``load_dotenv()``, which reads
    ``.env`` from the working directory and writes every absent key straight
    into ``os.environ``. Monkeypatch never saw that write and so cannot undo
    it, and on the operator's own machine ``.env`` holds a real
    ``SUPABASE_DB_URL`` -- so the first ``build`` in a session switches the
    Postgres mirror on for every test that follows, in a suite whose whole
    point is that the bot runs without it.

    ``ENV_OVERRIDES`` is derived from every key in ``DEFAULTS``, so a ``.env``
    line can reconfigure anything: capital, the delta band, the cost cap, the
    commission. ``tests/test_postgres_mirror.py`` and ``tests/test_rates.py``
    also write to ``os.environ`` outside monkeypatch, by calling ``load_dotenv``
    on a fixture file and by setting ``TZ``.

    Restored by difference rather than by ``clear()`` and ``update()``, so that
    the environment object other threads may be reading is never momentarily
    empty.
    """
    before = dict(os.environ)
    yield
    for key in set(os.environ) - set(before):
        del os.environ[key]
    for key, value in before.items():
        if os.environ.get(key) != value:
            os.environ[key] = value


@pytest.fixture(autouse=True)
def _unstamped_commission():
    """Make every test re-read the commission rather than inherit one.

    ``broker.fees._commission_per_contract`` is ``None`` until the first fee is
    priced, at which point it is filled from ``load_config()`` -- the *process*
    environment -- and never read again. Two globals therefore decide the
    number: this one, and whatever ``os.environ`` held at the moment the very
    first fee in the session was priced.

    That makes the fee model order-dependent in a way nothing raises about.
    $0.65 a contract is $1.30 on a simulated round trip, a third of the $4.00
    of bid-ask on a 1.38/1.42 quote, and the simulator's job is to be
    pessimistic for reasons that are the market's rather than the suite's.

    Reset to ``None``, not to a number: ``None`` means "not yet read", which is
    the only state that cannot be wrong.
    """
    from tbot.broker import fees

    fees._commission_per_contract = None
    yield
    fees._commission_per_contract = None


# ----------------------------------------------- the root logger, put back after each test
def _is_pytests_own_handler(handler: logging.Handler) -> bool:
    """pytest's capture handlers (``LogCaptureHandler``, ``_FileHandler`` and the like).

    pytest attaches its own handlers to the ROOT logger at the start of each phase of each
    test (setup, call, teardown) and removes them again at the end of that phase. One found on
    the root logger belongs to the phase now running: a snapshot taken in the setup phase and
    restored in the teardown phase would put the SETUP phase's handler back on the root logger
    for every test after this one, so these are never snapshotted, never removed and never
    re-added here. Judged by the class's module, as ``test_webull_stream_probe`` judges the
    SDK loggers' handlers.
    """
    return type(handler).__module__.startswith("_pytest")


@contextlib.contextmanager
def root_logger_restored():
    """The root logger's handlers, level, propagation and ``logging.raiseExceptions``, snapshotted
    now and put back on leaving, whatever the body did to them.

    Handlers added inside the block are removed (and closed); handlers that were there on entry
    and were taken off (``logging.basicConfig(force=True)`` removes and closes every one) are put
    back. pytest's own capture handlers are left to pytest (see
    :func:`_is_pytests_own_handler`). Yields the root logger.
    """
    root = logging.getLogger()
    kept = [h for h in root.handlers if not _is_pytests_own_handler(h)]
    level, propagate = root.level, root.propagate
    raise_exceptions = logging.raiseExceptions
    try:
        yield root
    finally:
        for handler in list(root.handlers):
            if handler not in kept and not _is_pytests_own_handler(handler):
                root.removeHandler(handler)
                with contextlib.suppress(OSError, ValueError):  # a stream that is already gone
                    handler.close()
        for handler in kept:
            if handler not in root.handlers:
                root.addHandler(handler)
        root.setLevel(level)
        root.propagate = propagate
        logging.raiseExceptions = raise_exceptions


@pytest.fixture(autouse=True)
def _a_test_leaves_the_root_logger_as_it_found_it():
    """No test's logging setup survives that test.

    ``app.build`` runs ``configure_logging()`` = ``logging.basicConfig(force=True)``, which
    binds a root ``StreamHandler`` to whatever ``sys.stderr`` is at that moment. Under
    ``capsys`` that is the test's own ``CaptureIO``, closed at teardown, while the handler
    stays on the root logger for every test after it. Measured by the FINAL-DELTA verifier
    (14 Oct 2026): ``test_the_observability_tables_had_no_writer.py::
    test_the_account_reading_is_visible_to_an_operator`` followed by
    ``test_the_quote_reader_leaked_its_key_and_redialled_a_dead_host.py::
    test_every_failed_quote_request_wrote_the_data_app_key_to_stdout`` failed on base and on
    head. The quote reader logs its already-redacted WARNING from inside an ``except`` block;
    the stale handler raised on the closed stream; ``Handler.handleError`` printed the chained
    exception, and the chained exception is the one text the TEST injected its sentinel key
    into. A test about a leak failed because of a leak, in a different file, by an order only
    the alphabet chose.

    The fix is at the root and not at the one victim: every test starts with the root logger
    it found and leaves it that way (handlers, level, propagation and ``raiseExceptions``).
    The name sorts before every other autouse fixture here so this one is entered first and
    left last, after anything a test's own fixtures did to the root logger.
    ``tests/test_the_root_logger_leaked_between_tests.py`` holds it to account.
    """
    with root_logger_restored():
        yield


@pytest.fixture
def real_disk_floor():
    """Opt out of ``_the_databento_disk_floor_never_reads_this_hosts_disk``.

    A test that is *about* the disk floor requests this fixture and then stubs
    ``shutil.disk_usage`` itself, so the real reader runs against a stated disk.
    Nothing else should ask for it.
    """


@pytest.fixture(autouse=True)
def _the_databento_disk_floor_never_reads_this_hosts_disk(request, monkeypatch):
    """No test's result depends on how full the machine running it is.

    ``DatabentoClient.billable`` refuses a download that would leave under 15 GiB
    free, and reads the free space from the host. Measured on 17 Nov 2026 with
    the host reporting 2 GiB free: four tests that are about something else
    (the CLI's exit code on a vendor error, the arming check) went red with
    "refused ... under the 15.0 GiB floor". The same four would go red on any
    laptop that is nearly full, or a small CI disk.

    So the reader the floor uses, ``tbot.data.databento._free_bytes``, reports
    plenty here. It is replaced by name, not ``shutil.disk_usage`` globally, so
    nothing else that reads the disk is touched, and ``raising`` stays True: a
    rename of the reader fails every test at setup instead of quietly guarding
    nothing. Tests about the floor opt out with ``real_disk_floor``.
    """
    if "real_disk_floor" in request.fixturenames:
        return
    import tbot.data.databento as databento

    monkeypatch.setattr(databento, "_free_bytes", lambda _path: 10**13)


@pytest.fixture(autouse=True)
def _no_test_spawns_pmset():
    """No test starts a ``pmset`` process, and none reads this machine's power.

    ``tbot.ops.cadence.run_pmset`` and ``run_ioreg`` are the only subprocesses the
    host-cadence guard starts (read-only, 2 s timeout, off the cycle). ``build()``
    reads them once at boot and ``/api/status`` asks for them on every poll, so
    without this every test that builds an application or hits the status route
    would run them on the developer's Mac and be a statement about whether the
    laptop was plugged in and its lid open. A test that cares injects its own
    runners into ``PowerReader``; this only replaces the module's defaults, looked
    up at call time.
    """
    import tbot.ops.cadence as cadence

    original = cadence.run_pmset, cadence.run_ioreg
    cadence.run_pmset = lambda timeout_s=2.0: None
    cadence.run_ioreg = lambda timeout_s=2.0: None
    yield original          # a test that checks the real runners asks for this fixture by name
    cadence.run_pmset, cadence.run_ioreg = original


@pytest.fixture
def real_chain_concurrency():
    """Opt out of ``_the_chain_fetch_asks_one_batch_at_a_time_unless_a_test_asks``.

    A test that is about the module's own default (``CHAIN_CONCURRENCY``) requests this
    fixture and then reads the constant as shipped. Nothing else should ask for it.
    """


@pytest.fixture
def real_paper_loss_switches():
    """Opt out of ``_the_paper_loss_switches_are_on_unless_a_test_asks``.

    A test that is about the SHIPPED paper default of ``paper_loss_halts_enabled`` and
    ``paper_friction_budget_enabled`` (False: the three loss halts and R7 for ``long_term`` are
    off on paper, ``tests/test_paper_loss_halts_off.py``) requests this fixture and then reads them
    as shipped. Nothing else should ask for it.
    """


@pytest.fixture
def real_long_term_entry_gate():
    """Opt out of ``_the_long_term_entry_gate_is_the_old_rule_unless_a_test_asks``: the test reads ``long_term_entry_gate`` as shipped
    (``multi_tf``). The tests of the F2 gate itself, and any test of the shipped default, request it. Nothing else should."""


@pytest.fixture(autouse=True)
def _the_long_term_entry_gate_is_the_old_rule_unless_a_test_asks(request, monkeypatch):
    """No existing test meets the F2 gate by accident (G-W, 6 Dec 2026). The whole session holds the DEFAULT at ``legacy_1m``
    (:func:`hold_the_long_term_entry_gate_at_the_old_rule_for_the_old_suite`) and this fixture holds it there for each test, unless the
    test requests ``real_long_term_entry_gate`` (then the shipped ``multi_tf``) or sets the key on the configuration it builds."""
    from tbot.config import DEFAULTS

    if "real_long_term_entry_gate" in request.fixturenames:
        monkeypatch.setitem(DEFAULTS, LONG_TERM_ENTRY_GATE_KEY,
                            _shipped_entry_gate.get(LONG_TERM_ENTRY_GATE_KEY, DEFAULTS[LONG_TERM_ENTRY_GATE_KEY]))
        return
    monkeypatch.setitem(DEFAULTS, LONG_TERM_ENTRY_GATE_KEY, "legacy_1m")


@pytest.fixture(autouse=True)
def _the_paper_loss_switches_are_on_unless_a_test_asks(request, monkeypatch):
    """No existing test meets the paper account's OFF switches by accident.

    PAPER-LOSS-HALTS-OFF (18 Nov 2026) ships ``paper_loss_halts_enabled`` and
    ``paper_friction_budget_enabled`` False on paper. About sixty test files build the paper
    configuration with ``load_config(env={})`` and were written when the kill switch, the drawdown
    halt, the losing-days halt and R7 always ran; with the shipped False they would each test a
    desk that never halts. So the whole session runs with both DEFAULTS True
    (:func:`ship_the_paper_loss_switches_on_for_the_old_suite`, from collection, so module-level
    configurations carry it too) and this fixture holds them True for the length of each test --
    unless the test requests ``real_paper_loss_switches``, in which case it reads them as shipped, or
    sets the key itself on the configuration it builds.
    ``test_the_paper_default_still_halted_paper_trading`` reads the shipped value so a mutant default
    of True is caught here, not hidden.
    """
    from tbot.config import DEFAULTS

    if "real_paper_loss_switches" in request.fixturenames:
        for key in PAPER_LOSS_SWITCHES:
            monkeypatch.setitem(DEFAULTS, key, _shipped_paper_loss_switches.get(key, DEFAULTS[key]))
        return
    for key in PAPER_LOSS_SWITCHES:
        monkeypatch.setitem(DEFAULTS, key, True)


@pytest.fixture(autouse=True)
def _the_chain_fetch_asks_one_batch_at_a_time_unless_a_test_asks(request, monkeypatch):
    """No test's result depends on the order parallel option-snapshot batches finish in.

    R4 (17 Nov 2026) keeps ``CHAIN_CONCURRENCY`` (6) requests in flight in the chain
    builder. A fake reader that records its calls in a list, or moves a fake clock inside a
    call, is written for one request at a time; run from several threads it would give a
    different order each run. So every test builds the builder at 1, which is the rollback
    and the old loop byte for byte, unless the test is about parallel batches. Those pass
    ``concurrency=`` to the builder themselves (``tests/test_webull_chain_concurrency.py``)
    or request ``real_chain_concurrency``. The constant is replaced by name with ``raising``
    left True, so a rename fails every test at setup instead of quietly guarding nothing.
    """
    if "real_chain_concurrency" in request.fixturenames:
        return
    import tbot.data.webull_chain as webull_chain

    monkeypatch.setattr(webull_chain, "CHAIN_CONCURRENCY", 1)


@pytest.fixture(autouse=True)
def _the_change_ledger_door_reads_nothing_real(request, monkeypatch):
    """W3-REVIEW R3-4 (21 Nov 2026), named after the mistake it would be: `config_sync.apply_overlay` reads
    `<data_dir>/change_ledger.jsonl` (the daily review's change ledger) to say which stepped shadow rows are deliberate. A
    test that builds its configuration on the default data folder would read the MACHINE'S ledger, and a row of the real
    ledger at the same value as a test's row would turn a stale-row WARNING the test expects into an INFO line. The door
    answers an empty ledger unless the test module sets `REAL_CHANGE_LEDGER_DOOR = True` and passes its own folder."""
    if getattr(request.module, "REAL_CHANGE_LEDGER_DOOR", False):
        return
    from tbot.learning import change_ledger_door

    monkeypatch.setattr(change_ledger_door, "acknowledged_rows", lambda data_dir: ({}, None))
