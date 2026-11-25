"""LEARNING-LOOP's two boot lines (17 Nov 2026): every switch in this project says, at every
boot, what it is set to and where that value came from (the pattern of
``tests/test_shadow_auto_promotion_boot_line.py``). Without the line a pin or a stale row
changes what the bot does and nothing says so.

The report lives in ``tbot.learning.rule_loop_boot``. That ``app.build`` calls it is held by
``tests/test_the_boot_never_reported_the_rule_loop_switches.py``.
"""
from __future__ import annotations

import logging

import pytest

from tbot.config import load_config
from tbot.learning.rule_loop_boot import report_rule_loop_switches

LOOP = "rule_loop_enabled"
GATE = "rule_promotion_gate_enabled"


def _lines(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO, logger="tbot"):
        returned = report_rule_loop_switches(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records if r.name.startswith("tbot")]
    return returned, logged


def test_the_boot_names_both_switches_and_their_values(caplog):
    config = load_config(env={})
    returned, logged = _lines(config, dict(config), {}, {}, caplog)
    text = "\n".join(logged)
    assert f"{LOOP}=True" in text and f"{GATE}=True" in text, text
    assert len(returned) == 2 and all(isinstance(line, str) for line in returned)
    assert [line in text for line in returned] == [True, True]


def test_the_boot_says_in_plain_words_that_the_gate_is_retired(caplog):
    """Finding F1 (17 Nov 2026) was that the line read as a gate that opens. D12 (25 Nov 2026) removed the Apply and
    Reject buttons, so the gate has nothing to gate: the line says the switch is retired and why the key stays."""
    config = load_config(env={})
    _returned, logged = _lines(config, dict(config), {}, {}, caplog)
    text = "\n".join(logged)
    assert "RETIRED" in text and "Apply and Reject" in text, text
    assert "eight registered rules froze it" in text, text
    assert "2027" not in text and "until a loop rule passes all tests" not in text, text
    assert "refuses every long_term proposal" not in text, "the line still describes a gate that no longer exists"


def test_the_on_and_off_lines_say_different_things(caplog):
    """The loop's own line differs between on and off. The gate's line is the same either way: it is retired."""
    built_in = load_config(env={})
    on, _ = _lines(built_in, built_in, {}, {}, caplog)
    off_config = {**built_in, LOOP: False, GATE: False}
    caplog.clear()
    off, _ = _lines(off_config, built_in, {}, {}, caplog)
    assert on[0].startswith("rule_loop ON") and off[0].startswith("rule_loop OFF"), (on, off)
    assert on[1].startswith("rule_promotion_gate RETIRED"), on
    assert off[1].startswith("rule_promotion_gate RETIRED"), off
    assert "NOT checked" not in off[1], off[1]


def test_the_boot_reports_a_settings_row_source(caplog):
    built_in = load_config(env={})
    config = {**built_in, LOOP: False}
    returned, _ = _lines(config, built_in, {LOOP: False}, {}, caplog)
    assert "settings row" in returned[0] and f"{LOOP}=False" in returned[0], returned[0]
    assert "[default]" in returned[1], returned[1]


def test_the_boot_reports_an_environment_source(caplog):
    built_in = load_config(env={})
    env = {"TBOT_RULE_PROMOTION_GATE_ENABLED": "false"}
    config = {**built_in, GATE: False}
    returned, _ = _lines(config, built_in, {}, env, caplog)
    assert "[environment]" in returned[1], returned[1]


def test_the_boot_says_when_a_prod_profile_overruled_what_was_asked(caplog):
    """A row asks for the loop ON and a prod profile pinned it OFF: the line says what was
    asked and what the profile did, instead of showing a bare False."""
    built_in = load_config(env={})
    pinned = load_config(env={"TBOT_PROFILE": "prod"})
    assert pinned[LOOP] is False
    returned, _ = _lines(pinned, built_in, {LOOP: True}, {"TBOT_PROFILE": "prod"}, caplog)
    assert "asked True" in returned[0] and "pinned to False" in returned[0], returned[0]
    assert "prod profile" in returned[0], returned[0]


def test_the_boot_says_when_a_prod_profile_held_the_gate_on(caplog):
    built_in = load_config(env={})
    pinned = load_config(env={"TBOT_PROFILE": "prod"})
    returned, _ = _lines(pinned, built_in, {GATE: False}, {"TBOT_PROFILE": "prod"}, caplog)
    assert "asked False" in returned[1] and "pinned to True" in returned[1], returned[1]


@pytest.mark.parametrize("config", [{}, {LOOP: None, GATE: "x"}])
def test_the_boot_line_never_raises_on_a_broken_config(config):
    out = report_rule_loop_switches(config, {}, {}, {})
    assert isinstance(out, list)


def test_the_boot_line_never_raises_on_broken_inputs():
    assert isinstance(report_rule_loop_switches(load_config(env={}), None, None, None), list)
