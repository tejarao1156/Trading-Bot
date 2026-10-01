"""A venue is a row, and no spelling of "nothing" reaches one.

`app._live_broker` was hardcoded to `WebullBroker`. Arming was a host action and
the credentials were checked, but the CLASS was fixed — so adding Interactive
Brokers or any other venue meant editing the selection logic, which is the one
thing that should never have to change.

The operator's requirement: *"whenever I'm adding it, it should be able to work
or trade with real data."* That is pluggability, and pluggability is only real
if the unsafe paths are closed too.

Every test here is named after the way that goes wrong.
"""
import logging
import pathlib
from typing import ClassVar

import pytest

from tbot.broker.base import Broker
from tbot.broker.registry import (
    REAL_MONEY_KEY,
    VENUE_KEY,
    VENUES,
    Venue,
    broker_from_env,
    registered,
)

# Anchored on this file, never on the working directory. A relative
# ``Path("src")`` run from ``tests/`` globs an empty tree and every source scan
# below passes having read nothing.
ROOT = pathlib.Path(__file__).resolve().parents[1]


class _Fake(Broker):
    venue = "fake"

    def submit(self, intent):  # pragma: no cover - never called
        raise AssertionError("a test venue must never submit")

    def cancel(self, order_id): ...
    def get_order(self, order_id): ...
    def reconcile(self): return []
    def set_cycle_budget(self, seconds): ...


def _on_host(env):
    """Select with every switch set on the HOST, as the pre-dotenv environment.

    The host/file split is not what these tests are about; it has its own,
    `test_an_arming_switch_read_after_load_dotenv_arms_the_venue`."""
    return broker_from_env(env, host_env=env)


# ------------------------------------------------------- nothing reaches a venue
@pytest.mark.parametrize("env", [
    {},                                    # unset
    {VENUE_KEY: ""},                       # empty
    {VENUE_KEY: "   "},                    # whitespace
    {VENUE_KEY: "simulator"},              # named explicitly
    {VENUE_KEY: "webul"},                  # a typo
    {VENUE_KEY: "IBKR"},                   # not registered
    {VENUE_KEY: "robinhood"},              # deliberately not registered
])
def test_no_spelling_of_nothing_reaches_a_venue(env):
    """Unset, empty, misspelled and unknown must all mean no venue. A typo that
    reached a venue would be the whole distance between paper and funded."""
    assert _on_host(env) is None


def test_an_unknown_venue_says_what_it_knows(caplog):
    with caplog.at_level(logging.ERROR, logger="tbot.broker.registry"):
        _on_host({VENUE_KEY: "nonesuch"})
    msg = " ".join(r.getMessage() for r in caplog.records)
    assert "nonesuch" in msg and "webull" in msg and "_desk_broker" in msg


# ------------------------------------------------------------- arming is a host act
def test_selecting_a_venue_is_not_arming_it(monkeypatch):
    """Two switches. `TBOT_VENUE` says which; the venue's own arm key says yes.
    Selecting without arming must not trade."""
    monkeypatch.setitem(VENUES, "t", Venue(name="t", build=lambda e: _Fake(),
                                           arm_key="ARM_T"))
    assert _on_host({VENUE_KEY: "t"}) is None
    assert isinstance(_on_host({VENUE_KEY: "t", "ARM_T": "1"}), _Fake)


# ----------------------------------------------------------------- real money
def test_a_real_money_venue_needs_a_second_explicit_consent(monkeypatch):
    """Selecting a funded venue and consenting to lose real money are different
    decisions, and one typo must never be the only thing between them."""
    monkeypatch.setitem(VENUES, "funded",
                        Venue(name="funded", build=lambda e: _Fake(),
                              real_money=True))
    assert _on_host({VENUE_KEY: "funded"}) is None, \
        "a real-money venue was built without explicit consent"
    built = _on_host({VENUE_KEY: "funded", REAL_MONEY_KEY: "1"})
    assert isinstance(built, _Fake)


def test_real_money_is_announced_in_the_log(monkeypatch, caplog):
    monkeypatch.setitem(VENUES, "funded",
                        Venue(name="funded", build=lambda e: _Fake(),
                              real_money=True))
    with caplog.at_level(logging.WARNING, logger="tbot.broker.registry"):
        _on_host({VENUE_KEY: "funded", REAL_MONEY_KEY: "1"})
    assert "REAL MONEY" in " ".join(r.getMessage() for r in caplog.records)


def test_nothing_registered_today_can_lose_real_money():
    """The shipped registry is paper only. When that changes it should be a
    deliberate act that fails this test and makes someone think."""
    funded = [n for n, v in VENUES.items() if v.real_money]
    assert funded == [], (
        f"{funded} can lose real money. Before shipping that: the readiness "
        "gate must pass, and a protective order must have been placed and read "
        "back at a venue -- see docs/NOTE-live-trading-readiness.md")


# --------------------------------------------------------------- degraded modes
def test_a_venue_that_cannot_be_built_does_not_stop_the_bot(monkeypatch):
    """A venue that cannot be built is a venue that does not trade, and the
    loop continues on whatever `app._desk_broker` decides."""
    monkeypatch.setitem(VENUES, "broken",
                        Venue(name="broken", build=lambda e: None))
    assert _on_host({VENUE_KEY: "broken"}) is None


def test_a_venue_that_raises_does_not_take_the_process_with_it(monkeypatch):
    """"A cycle never raises" applies here too: selection happens at startup and
    an exception would stop the bot from running at all."""
    def boom(_env):
        raise RuntimeError("vendor exploded")

    monkeypatch.setitem(VENUES, "boom", Venue(name="boom", build=boom))
    assert _on_host({VENUE_KEY: "boom"}) is None


# ----------------------------------------------------------------- the registry
def test_webull_is_registered_as_paper_and_still_needs_its_own_arm_key():
    v = VENUES["webull"]
    assert v.real_money is False, \
        "the sandbox is paper; production would be a separate row"
    assert v.arm_key == "TBOT_ALLOW_WEBULL", \
        "the pre-existing host switch must still be required"


def test_adding_a_venue_is_a_row_and_not_an_edit(monkeypatch):
    """The point of the whole file. A new broker must not require touching the
    selection logic."""
    import inspect

    import tbot.broker.registry as reg
    before = inspect.getsource(reg.broker_from_env)
    monkeypatch.setitem(VENUES, "newco", Venue(name="newco",
                                               build=lambda e: _Fake()))
    assert isinstance(_on_host({VENUE_KEY: "newco"}), _Fake)
    assert inspect.getsource(reg.broker_from_env) == before
    assert "newco" in registered()


def test_the_registry_is_not_wired_into_the_live_path_yet():
    """Stated rather than assumed. `app.py` still calls `_live_broker`; wiring
    is a separate change with its own regression, because changing which broker
    trades must not ride along with the file that lists them."""
    app = (ROOT / "src/tbot/app.py").read_text()
    assert "broker_from_env" not in app, (
        "the registry is now wired in -- replace this test with one that proves "
        "the wiring preserves every refusal above")


# ================================================ BLIND-RUN-A 2026-09-22, #26 #27
#
# The registry spelled "on" three different ways. Its arm check and its
# real-money check accepted ANY non-blank value, so ``TBOT_ALLOW_WEBULL=false``
# -- an operator disarming the venue -- armed it, and ``TBOT_ALLOW_REAL_MONEY=0``
# -- an operator refusing real money -- consented to it. Probe, 2026-09-22:
# '0', 'false', 'no' and 'off' each built the broker and logged "venue webull is
# live" while `webull_armed` returned False for every one. And its standing-sell
# parse accepted only 1/true/yes where `config.load_config` also accepts 'on',
# so ``TBOT_PROTECTIVE_ORDERS_ENABLED=on`` armed the config (and
# `/api/protection`) but not the adapter this file builds -- the exact
# 2026-09-21 shape, `armed: true` published while `protect()` never asks.
#
# Nothing here is on the live path today; every one of these becomes live on
# the one-line wiring change the module docstring anticipates.

_SPELLINGS = ["1", "true", "yes", "TRUE", " Yes ", "on", "ON",
              "0", "false", "no", "off", "FALSE", " Off ", "", "   ",
              "maybe", "2", "enabled"]
"""Every spelling an operator might write, on and off, plus garbage."""

_CREDS = {"WEBULL_APP_KEY_PAPER": "k", "WEBULL_APP_SECRET_PAPER": "s",
          "WEBULL_ACCOUNT_ID_PAPER": "a"}
"""Design §11.1: the paper venue reads ONLY the `_PAPER` names."""


@pytest.mark.parametrize("value", _SPELLINGS)
def test_an_arm_switch_written_false_arms_the_venue(monkeypatch, value):
    """``TBOT_ALLOW_WEBULL=false`` must disarm, and ``=1`` must still arm.

    Both directions, because requirement zero: a guard that refused a spelling
    the live path accepts would refuse a legitimate venue. The yardstick is
    `webull_armed`, the function the running bot actually arms with -- the
    registry must give its answer for every spelling, not a stricter or a
    looser one."""
    from tbot.broker.webull import webull_armed

    stub = Venue(name="webull", build=lambda e: _Fake(),
                 arm_key="TBOT_ALLOW_WEBULL")
    monkeypatch.setitem(VENUES, "webull", stub)
    env = {VENUE_KEY: "webull", "TBOT_ALLOW_WEBULL": value}
    built = _on_host(env)
    assert (built is not None) == webull_armed(env), (
        f"TBOT_ALLOW_WEBULL={value!r}: the registry "
        f"{'built' if built is not None else 'refused'} the venue, and "
        f"webull_armed says {webull_armed(env)}")


@pytest.mark.parametrize("value", _SPELLINGS)
def test_refusing_real_money_with_zero_consents_to_it(monkeypatch, value):
    """``TBOT_ALLOW_REAL_MONEY=0`` is a refusal, and a refusal must never be
    read as consent. The same spellings consent as arm a venue -- one spelling
    of "on" in this system -- so ``=1`` still consents."""
    from tbot.broker.webull import webull_armed

    monkeypatch.setitem(VENUES, "funded",
                        Venue(name="funded", build=lambda e: _Fake(),
                              real_money=True))
    built = _on_host({VENUE_KEY: "funded", REAL_MONEY_KEY: value})
    consented = webull_armed({"TBOT_ALLOW_WEBULL": value})
    assert (built is not None) == consented, (
        f"{REAL_MONEY_KEY}={value!r}: a real-money venue was "
        f"{'built' if built is not None else 'refused'}")


class _Recorder:
    """Stands in for `WebullBroker`: records what it was built with, and can
    never reach a venue."""

    calls: ClassVar[list[dict]] = []

    def __init__(self, **kwargs):
        type(self).calls.append(kwargs)


@pytest.fixture
def recorder(monkeypatch):
    import tbot.broker.webull as webull

    _Recorder.calls = []
    monkeypatch.setattr(webull, "WebullBroker", _Recorder)
    return _Recorder


def _protective_env_key() -> str:
    from tbot.broker.webull import PROTECTIVE_ORDERS_KEY
    return f"TBOT_{PROTECTIVE_ORDERS_KEY.upper()}"


@pytest.mark.parametrize("value", _SPELLINGS)
def test_protective_on_arms_the_config_but_not_the_adapter_the_registry_builds(
        recorder, value, caplog):
    """Config and adapter must agree on every spelling, in both directions.

    The live path reads the switch through `load_config` and
    `protective_orders_armed`; `/api/protection` publishes that answer. An
    adapter built on a different parse is an adapter whose `protect()` answers
    NONE without asking the venue while the dashboard says armed.

    A spelling `load_config` rejects ('maybe', '   ') stops the live process
    from starting at all rather than guess. The registry must not guess either
    -- neither on (a standing sell nobody asked for) nor off (a position the
    operator believes is protected). Unknown is not zero: the venue is not
    built, and the log says which key and why."""
    from tbot.broker.webull import protective_orders_armed
    from tbot.config import ConfigError, load_config

    key = _protective_env_key()
    try:
        want = protective_orders_armed(load_config({key: value}))
    except ConfigError:
        want = None
    with caplog.at_level(logging.ERROR, logger="tbot.broker.registry"):
        built = VENUES["webull"].build({**_CREDS, key: value})
    if want is None:
        assert built is None and recorder.calls == [], (
            f"{key}={value!r} is not a boolean to config, and the registry "
            "guessed one")
        assert key in " ".join(r.getMessage() for r in caplog.records)
        return
    assert built is not None, f"{key}={value!r} refused a legitimate venue"
    assert recorder.calls[-1]["protective_orders_enabled"] is want, (
        f"{key}={value!r}: config says {want}, the adapter was built with "
        f"{recorder.calls[-1]['protective_orders_enabled']}")


def test_dropping_the_protective_switch_from_the_registry_fails_nothing(
        recorder):
    """#27: no test called `_webull_sandbox`, so deleting
    ``protective_orders_enabled=`` from its constructor call failed nothing --
    the 2026-09-21 regression (18 cycles, one unprotected position, no log line)
    could have come back through this file with the suite green."""
    VENUES["webull"].build({**_CREDS, _protective_env_key(): "1"})
    VENUES["webull"].build(dict(_CREDS))
    assert [c.get("protective_orders_enabled") for c in recorder.calls] == \
        [True, False]
    assert recorder.calls[0]["app_key"] == "k", \
        "the credentials must travel with the switch"


def test_an_unrelated_malformed_config_variable_refused_the_venue_with_a_named_reason(
        recorder, caplog):
    """round 2 N1. ``_webull_sandbox``'s second ``load_config(env)`` call --
    for ``webull_true_leg_quantity_enabled`` -- read the *whole* merged
    environment, unlike the first, scoped ``load_config`` call just above it
    for the protective switch. Any malformed ``TBOT_*`` variable anywhere in
    that environment, not only one this venue reads, made venue selection
    fail: ``load_config`` raises ``ConfigError`` for it, uncaught here, out
    of ``_webull_sandbox`` and into ``broker_from_env``'s own blanket
    ``except Exception``, which logs only "venue selection failed" with no
    name for what actually went wrong.

    Fixed by moving that second ``load_config(env)`` inside its own local
    ``try``, so this refusal is named exactly like the neighbouring one
    already is, and the venue is refused -- never raised out through
    `broker_from_env` -- the same as every other half-configured venue.
    """
    env = {**_CREDS, "TBOT_ALLOW_WEBULL": "1", "TBOT_CAPITAL": "not-a-number"}

    with caplog.at_level(logging.ERROR, logger="tbot.broker.registry"):
        built = _on_host({**env, VENUE_KEY: "webull"})

    assert built is None, (
        "an unrelated malformed TBOT_* variable must refuse the venue "
        "cleanly, not build one anyway or raise out of registry selection")
    assert recorder.calls == [], "a refused venue must never be constructed"
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "TBOT_CAPITAL" in messages, (
        f"the refusal must name the config variable that failed to parse, "
        f"not just say venue selection failed (got: {messages!r})")
    assert "webull" in messages.lower()


def test_a_refused_venue_promised_the_simulator_would_trade(
        monkeypatch, caplog):
    """T-V7 (CV6, prose half). Replaces the assertion of
    ``test_a_refused_venue_promises_that_the_simulator_trades``, whose wording
    became false under P8.

    #27: every refusal logged "The simulator trades". Once wired, that is
    false, and after G-V1 so is the narrower sentence that replaced it ("halts
    rather than substitute a simulator for a book held at a venue"), which
    implied a simulator might trade any other book. `_desk_broker` never puts a
    simulator on a production desk: it halts, and every refusal says so.

    The registry half of CV6 (``TBOT_VENUE=simulator`` gives ``None``) is the
    existing ``test_no_spelling_of_nothing_reaches_a_venue``."""
    monkeypatch.setitem(VENUES, "t", Venue(name="t", build=lambda e: _Fake(),
                                           arm_key="ARM_T"))
    monkeypatch.setitem(VENUES, "funded",
                        Venue(name="funded", build=lambda e: _Fake(),
                              real_money=True))
    with caplog.at_level(logging.ERROR, logger="tbot.broker.registry"):
        for env in ({VENUE_KEY: "nonesuch"}, {VENUE_KEY: "t"},
                    {VENUE_KEY: "funded"},
                    {VENUE_KEY: "webull", "TBOT_ALLOW_WEBULL": "1"}):
            assert _on_host(env) is None
    msgs = [r.getMessage() for r in caplog.records]
    assert len(msgs) == 4, msgs
    for m in msgs:
        assert "simulator trades" not in m, m
        assert "rather than substitute" not in m, m
        assert "_desk_broker" in m, m
        assert "halts" in m, m
        assert ("trades execute only at Webull paper, and no other venue or "
                "simulator is used") in m, m


def test_an_arming_switch_read_after_load_dotenv_arms_the_venue(monkeypatch):
    """#27: the registry read its arming switches from the one mapping it was
    handed, and the credentials come from that same mapping -- the MERGED
    environment, after ``load_dotenv``. Wired as ``broker_from_env(os.environ)``
    it would arm from the operator's ``.env``, which on this machine contains
    ``TBOT_ALLOW_WEBULL=1``: the hazard `app._WEBULL_ARMED_AT_START` exists to
    close, reintroduced by the file meant to generalise it.

    So the host's switches and the file's credentials are separate arguments,
    and ``host_env`` has no default: whoever wires this must say which is which.
    Both directions: a switch set only in the file arms nothing, and a switch
    set on the host still arms with credentials that came from the file."""
    import inspect

    param = inspect.signature(broker_from_env).parameters.get("host_env")
    assert param is not None and param.kind is param.KEYWORD_ONLY \
        and param.default is param.empty, \
        "host_env must be a required keyword: nothing may default it to the file"

    monkeypatch.setitem(VENUES, "t", Venue(name="t", build=lambda e: _Fake(),
                                           arm_key="ARM_T"))
    monkeypatch.setitem(VENUES, "funded",
                        Venue(name="funded", build=lambda e: _Fake(),
                              arm_key="ARM_F", real_money=True))
    from_dotenv = {VENUE_KEY: "t", "ARM_T": "1", **_CREDS}
    assert broker_from_env(from_dotenv, host_env={}) is None, \
        "a venue selected and armed only by a file reached the venue"
    assert broker_from_env(from_dotenv, host_env={VENUE_KEY: "t"}) is None, \
        "an arm key from a file armed a venue the host only selected"
    assert isinstance(
        broker_from_env(dict(_CREDS), host_env={VENUE_KEY: "t", "ARM_T": "1"}),
        _Fake), "a host-armed venue was refused: credentials may come from a file"

    host = {VENUE_KEY: "funded", "ARM_F": "1"}
    assert broker_from_env({REAL_MONEY_KEY: "1"}, host_env=host) is None, \
        "consent to real money was taken from a file"
    assert isinstance(broker_from_env({}, host_env={**host, REAL_MONEY_KEY: "1"}),
                      _Fake)


def test_the_registry_is_wired_somewhere_nobody_checked():
    """The pin above reads `app.py` only. `broker_from_env` reached from a
    script, or from any other module, would be the same unreviewed wiring with
    the suite green. Every file in `src` and `scripts` but this one's own.

    Paths come from ``ROOT``, not the working directory, and the scan must have
    read the files it names: run from ``tests/`` the relative glob matched
    nothing and this passed having checked nothing."""
    own = ROOT / "src/tbot/broker/registry.py"
    scanned = [p for top in ("src", "scripts")
               for p in (ROOT / top).rglob("*.py") if p != own]
    assert ROOT / "src/tbot/app.py" in scanned and len(scanned) > 20, (
        f"the scan read {len(scanned)} files from {ROOT}: a scan that reads "
        "nothing finds no wiring and proves nothing")
    hits = [str(p.relative_to(ROOT)) for p in scanned
            if "broker_from_env" in p.read_text()]
    assert hits == [], (
        f"the registry is now wired in at {hits} -- replace this test with one "
        "that proves the wiring passes the pre-dotenv environment as host_env, "
        "routes None through _desk_broker, and preserves every refusal above")
