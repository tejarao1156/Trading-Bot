"""The one switch (PM-C): ``premarket_recorder_enabled``, False by default, reaching ``build``.

A NEW key on purpose: a settings-table row outranks a changed default (the R17D-A
lesson), and a key nobody has seen has no stale row. The shape is
``tests/test_exit_arms_enabled_config.py``'s.

It ships OFF and the reason is stated: the recorder only records and can never change
what the bot buys, sells or sizes -- the SHIP-ON POLICY would put it ON -- but its Part 1
gap source is the stockanalysis quote, not live Webull data, and the operator's rule is
live data only. It stays OFF until the Webull extended-hours price (Part 2) is measured.
Arming is one ``.env`` line, ``TBOT_PREMARKET_RECORDER_ENABLED=true``, plus a restart;
rollback is the same line removed.
"""
from __future__ import annotations

import tempfile

import pytest

from tbot.app import build
from tbot.config import DEFAULTS, ENV_OVERRIDES, ConfigError, load_config
from tbot.storage.config_sync import apply_overlay

KEY = "premarket_recorder_enabled"
ENV = "TBOT_PREMARKET_RECORDER_ENABLED"


def test_the_premarket_switch_defaults_off():
    assert DEFAULTS[KEY] is False
    assert load_config(env={})[KEY] is False


def test_the_env_override_name_is_tbot_premarket_recorder_enabled():
    assert ENV_OVERRIDES[ENV] == KEY
    assert load_config(env={ENV: "true"})[KEY] is True
    assert load_config(env={ENV: "off"})[KEY] is False


def test_an_unreadable_premarket_override_armed_the_recorder():
    """A typo must be refused at boot, never read as 'on' (or silently as 'off')."""
    with pytest.raises(ConfigError):
        load_config(env={ENV: "sort-of"})


def test_a_stored_settings_row_overruled_the_hosts_premarket_switch():
    """The host speaking beats a shared table: with the variable set explicitly the row is
    dropped (and named); with it unset a row may arm it, which is what an editable table is
    for."""
    armed_by_row = apply_overlay(load_config(env={}), {KEY: True}, env={})
    assert armed_by_row[KEY] is True
    env = {ENV: "false"}
    kept_off = apply_overlay(load_config(env=env), {KEY: True}, env=env)
    assert kept_off[KEY] is False
    env = {ENV: "true"}
    kept_on = apply_overlay(load_config(env=env), {KEY: False}, env=env)
    assert kept_on[KEY] is True


def test_the_shipped_default_build_left_the_recorder_off():
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    try:
        assert app.config[KEY] is False
        assert app.premarket is None
    finally:
        app.close()


def test_flipping_the_premarket_switch_built_and_unbuilt_the_recorder():
    from tbot.learning.premarket import PremarketRecorder
    for value, expected in (("true", True), ("false", False)):
        app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(), ENV: value})
        try:
            assert isinstance(app.premarket, PremarketRecorder) is expected
        finally:
            app.close()
