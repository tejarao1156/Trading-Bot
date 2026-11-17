"""LEARNING-LOOP's two boot lines (17 Nov 2026): every switch in this project says, at every
boot, what it is set to and where that value came from (the pattern of
``tests/test_shadow_auto_promotion_boot_line.py``). Without the line a pin or a stale row
changes what the bot does and nothing says so.

The report lives in ``tbot.learning.rule_loop_boot``. ``app.py`` is another build group's file
in this wave (CONTRACT-wave3 section 4), so the one call from ``app.build`` is added by the
integrator; ``scripts/dead_symbols_baseline.txt`` says so beside the function.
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


def test_the_boot_says_in_plain_words_what_apply_now_needs(caplog):
    """Finding F1: the line said Apply refuses "until a loop rule passes all tests (2027 at the
    earliest)", which reads as a gate that opens. With today's code no approved promotion can
    match an Apply key, so the line says that."""
    config = load_config(env={})
    _returned, logged = _lines(config, dict(config), {}, {}, caplog)
    text = "\n".join(logged)
    assert "approved promotion" in text and "refuses every long_term proposal" in text, text
    assert "2027" not in text and "until a loop rule passes all tests" not in text, text
    assert "long_term_min_dte" in text and "long_term_stop_fraction" in text, text
    assert "Dismiss is never gated" in text, text


def test_the_on_and_off_lines_say_different_things(caplog):
    built_in = load_config(env={})
    on, _ = _lines(built_in, built_in, {}, {}, caplog)
    off_config = {**built_in, LOOP: False, GATE: False}
    caplog.clear()
    off, _ = _lines(off_config, built_in, {}, {}, caplog)
    assert on[0].startswith("rule_loop ON") and off[0].startswith("rule_loop OFF"), (on, off)
    assert on[1].startswith("rule_promotion_gate ON"), on
    assert off[1].startswith("rule_promotion_gate OFF"), off
    assert "NOT checked" in off[1], off[1]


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
