"""CP1-3: the fix for webull-2#8 was merged and could never take effect.

G-VENUE-1 stopped the standing sell's ``client_order_id`` being reused across
sessions, behind ``webull_session_scoped_protective_coid_enabled``. That switch
read a config key nobody had added to ``DEFAULTS`` and was passed to
``WebullBroker`` by neither construction (``app._live_broker`` and
``broker.registry._webull_sandbox``), so the adapter always ran on its
constructor default of ``False`` and the fix was dead code with passing tests.

The key is a config default of True: the design states none, and the fix only
repairs the id of an order path that is disarmed today. Webull's resting stop
stays off (``protective_orders_enabled`` is still False), and the adapter's own
constructor default stays False, so a construction that never reads config is
byte for byte what it was.

No order of any kind is placed; the adapter is constructed and inspected.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import tbot.app as tbot_app
from tbot.app import _live_broker, build
from tbot.broker.registry import _webull_sandbox
from tbot.broker.webull import (
    WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY,
    WebullBroker,
    webull_session_scoped_protective_coid_enabled,
)
from tbot.config import DEFAULTS, ENV_OVERRIDES, ConfigError, load_config

CREDS = {"WEBULL_APP_KEY_PAPER": "k", "WEBULL_APP_SECRET_PAPER": "s",
         "WEBULL_ACCOUNT_ID_PAPER": "a"}
ENV_NAME = "TBOT_WEBULL_SESSION_SCOPED_PROTECTIVE_COID"


def test_the_reused_order_id_fix_was_never_switched_on():
    """The key exists, under the name the adapter's accessor reads, and is on."""
    assert WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY in DEFAULTS
    assert DEFAULTS[WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY] is True
    assert ENV_OVERRIDES[ENV_NAME] == WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY
    assert webull_session_scoped_protective_coid_enabled(load_config(env={}))
    assert not webull_session_scoped_protective_coid_enabled(
        load_config(env={ENV_NAME: "false"}))
    with pytest.raises(ConfigError):
        load_config(env={ENV_NAME: "sort-of"})


def test_the_reused_order_id_fix_was_never_switched_on_registry_path():
    """Config value reaches ``WebullBroker`` through the registry's row."""
    on = _webull_sandbox(dict(CREDS))
    assert isinstance(on, WebullBroker)
    assert on._session_scoped_protective_coid is True, (
        "the registry constructed the paper adapter without the switch, so "
        "webull-2#8's fix stayed off although the config default is on")
    off = _webull_sandbox({**CREDS, ENV_NAME: "false"})
    assert isinstance(off, WebullBroker)
    assert off._session_scoped_protective_coid is False


def test_the_reused_order_id_fix_was_never_switched_on_live_path_argument():
    """``_live_broker`` hands its argument to the adapter, both ways."""
    on = _live_broker(dict(CREDS), armed=True,
                      session_scoped_protective_coid=True)
    off = _live_broker(dict(CREDS), armed=True,
                       session_scoped_protective_coid=False)
    assert on._session_scoped_protective_coid is True
    assert off._session_scoped_protective_coid is False


def test_a_construction_that_reads_no_config_is_unchanged():
    """Requirement zero: no keyword, no change from the adapter's default."""
    assert _live_broker(dict(CREDS), armed=True
                        )._session_scoped_protective_coid is False


@pytest.mark.parametrize("value,expected", [(None, True), ("false", False),
                                            ("true", True)])
def test_the_reused_order_id_fix_was_never_switched_on_build_path(
        tmp_path, monkeypatch, value, expected):
    """The real ``build`` reads the config key and the engine's broker carries
    it. The venue is armed here through the same attribute the suite disarms
    it with; no request is made by constructing the adapter."""
    monkeypatch.setattr(tbot_app, "_WEBULL_ARMED_AT_START", True)
    env = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **CREDS}
    if value is not None:
        env[ENV_NAME] = value
    app = build(env)
    try:
        broker = app.engine.broker
        assert isinstance(broker, WebullBroker)
        assert broker._session_scoped_protective_coid is expected
    finally:
        app.close()


def test_the_switch_is_no_longer_listed_as_unwired():
    """Its dead-symbol baseline line was the admission it had no caller."""
    text = (Path(__file__).resolve().parent.parent / "scripts"
            / "dead_symbols_baseline.txt").read_text()
    assert "webull_session_scoped_protective_coid_enabled" not in text
