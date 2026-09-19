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


class _Fake(Broker):
    venue = "fake"

    def submit(self, intent):  # pragma: no cover - never called
        raise AssertionError("a test venue must never submit")

    def cancel(self, order_id): ...
    def get_order(self, order_id): ...
    def reconcile(self): return []
    def set_cycle_budget(self, seconds): ...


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
    """Unset, empty, misspelled and unknown must all mean the simulator. A typo
    that reached a venue would be the whole distance between paper and funded."""
    assert broker_from_env(env) is None


def test_an_unknown_venue_says_what_it_knows(caplog):
    with caplog.at_level(logging.ERROR, logger="tbot.broker.registry"):
        broker_from_env({VENUE_KEY: "nonesuch"})
    msg = " ".join(r.getMessage() for r in caplog.records)
    assert "nonesuch" in msg and "simulator trades" in msg


# ------------------------------------------------------------- arming is a host act
def test_selecting_a_venue_is_not_arming_it(monkeypatch):
    """Two switches. `TBOT_VENUE` says which; the venue's own arm key says yes.
    Selecting without arming must not trade."""
    monkeypatch.setitem(VENUES, "t", Venue(name="t", build=lambda e: _Fake(),
                                           arm_key="ARM_T"))
    assert broker_from_env({VENUE_KEY: "t"}) is None
    assert isinstance(broker_from_env({VENUE_KEY: "t", "ARM_T": "1"}), _Fake)


# ----------------------------------------------------------------- real money
def test_a_real_money_venue_needs_a_second_explicit_consent(monkeypatch):
    """Selecting a funded venue and consenting to lose real money are different
    decisions, and one typo must never be the only thing between them."""
    monkeypatch.setitem(VENUES, "funded",
                        Venue(name="funded", build=lambda e: _Fake(),
                              real_money=True))
    assert broker_from_env({VENUE_KEY: "funded"}) is None, \
        "a real-money venue was built without explicit consent"
    built = broker_from_env({VENUE_KEY: "funded", REAL_MONEY_KEY: "1"})
    assert isinstance(built, _Fake)


def test_real_money_is_announced_in_the_log(monkeypatch, caplog):
    monkeypatch.setitem(VENUES, "funded",
                        Venue(name="funded", build=lambda e: _Fake(),
                              real_money=True))
    with caplog.at_level(logging.WARNING, logger="tbot.broker.registry"):
        broker_from_env({VENUE_KEY: "funded", REAL_MONEY_KEY: "1"})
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
    """A venue that cannot be built is a venue that does not trade. The loop
    continues on the simulator."""
    monkeypatch.setitem(VENUES, "broken",
                        Venue(name="broken", build=lambda e: None))
    assert broker_from_env({VENUE_KEY: "broken"}) is None


def test_a_venue_that_raises_does_not_take_the_process_with_it(monkeypatch):
    """"A cycle never raises" applies here too: selection happens at startup and
    an exception would stop the bot from running at all."""
    def boom(_env):
        raise RuntimeError("vendor exploded")

    monkeypatch.setitem(VENUES, "boom", Venue(name="boom", build=boom))
    assert broker_from_env({VENUE_KEY: "boom"}) is None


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
    assert isinstance(broker_from_env({VENUE_KEY: "newco"}), _Fake)
    assert inspect.getsource(reg.broker_from_env) == before
    assert "newco" in registered()


def test_the_registry_is_not_wired_into_the_live_path_yet():
    """Stated rather than assumed. `app.py` still calls `_live_broker`; wiring
    is a separate change with its own regression, because changing which broker
    trades must not ride along with the file that lists them."""
    import pathlib
    app = pathlib.Path("src/tbot/app.py").read_text()
    assert "broker_from_env" not in app, (
        "the registry is now wired in -- replace this test with one that proves "
        "the wiring preserves every refusal above")
