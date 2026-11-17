"""A rule's ``paper_setting`` and what it may name (register R3b-B2, LEARNING-LOOP T1.1).

The ``paper_setting`` is the one settings change that makes the coded paper strategy equal a
rule, and a later task may write it to paper with no person in the loop. So the allow-list is
narrow: ``long_term`` entry-side keys only. One test for each kind of refusal, so a loosened
list fails by name.
"""
from __future__ import annotations

import pytest

from tbot.config import DEFAULTS
from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.storage.config_table import BOUNDS
from tests._rule_loop_support import frozen_for_tests, good_rule, with_path


def setting(key, value, **kw):
    return good_rule(paper_setting={"key": key, "value": value}, **kw)


def refused(raw, **kw):
    out = sc.validate_rule(raw, **kw)
    assert isinstance(out, sc.Refusal), f"accepted: {out}"
    return out.reason


def test_the_allow_list_holds_four_long_term_entry_keys_and_nothing_else():
    assert set(vocab.PAPER_SETTING_KEYS) == {
        "long_term_min_dte", "long_term_target_dte", "long_term_max_dte",
        "long_term_max_fires_per_day"}
    assert all(k.startswith("long_term_") and k in DEFAULTS for k in vocab.PAPER_SETTING_KEYS)


def test_the_one_a_day_rule_may_set_its_daily_cap():
    rule = sc.validate_rule(setting("long_term_max_fires_per_day", 1))
    assert isinstance(rule, sc.Rule)
    assert rule.data["paper_setting"] == {"key": "long_term_max_fires_per_day", "value": 1}


@pytest.mark.parametrize("key, value", [
    ("long_term_min_dte", 14), ("long_term_target_dte", 28), ("long_term_max_dte", 90),
])
def test_each_allowed_key_is_accepted_at_a_value_that_matches_the_rule(key, value):
    assert isinstance(sc.validate_rule(setting(key, value)), sc.Rule)


# ---------------------------------------------------------- one test per refusal
@pytest.mark.parametrize("key", ["opening_drive_mode", "macd_rsi_mode", "signal_desk_mode",
                                 "long_term_mode"])
def test_a_mode_key_was_accepted_as_a_paper_setting(key):
    reason = refused(setting(key, "act"))
    assert "*_mode" in reason and key in reason


@pytest.mark.parametrize("key", ["long_term_capital_dollars", "capital"])
def test_a_capital_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(setting(key, 5000.0))


@pytest.mark.parametrize("key", ["drawdown_halt_fraction", "kill_switch_daily_loss_fraction",
                                 "consecutive_loss_days"])
def test_a_halt_or_kill_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(setting(key, 0.5))


@pytest.mark.parametrize("key", ["long_term_stop_fraction", "long_term_take_profit_fraction",
                                 "long_term_max_hold_days", "long_term_event_flatten_lead_days",
                                 "stop_fraction", "max_hold_hours"])
def test_an_exit_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(setting(key, 0.2))


@pytest.mark.parametrize("key", ["long_term_max_cost_per_contract", "max_cost_per_contract",
                                 "daily_trading_budget", "max_total_exposure_fraction"])
def test_a_risk_or_money_cap_was_accepted_as_a_paper_setting(key):
    assert key in refused(setting(key, 100.0))


def test_a_switch_was_accepted_as_a_paper_setting():
    assert "long_term_enabled" in refused(setting("long_term_enabled", False))


@pytest.mark.parametrize("key", sorted(k for k in NEVER_LOOSENED if k in DEFAULTS))
def test_a_never_loosened_key_was_accepted_as_a_paper_setting(key):
    reason = refused(setting(key, DEFAULTS[key]))
    assert key in reason and "NEVER_LOOSENED" in reason


@pytest.mark.parametrize("key", ["dry_run", "learning_mode", "data_dir", "symbol"])
def test_a_never_shared_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(setting(key, DEFAULTS[key]))


def test_a_key_the_bot_does_not_have_was_accepted_as_a_paper_setting():
    assert "not a setting" in refused(setting("long_term_gamma_flip", 1))


def test_a_shared_entry_key_that_is_not_long_terms_own_was_accepted_as_a_paper_setting():
    """``single_leg_delta_min`` is in range but is shared with every other strategy."""
    assert "allow-list" in refused(setting("single_leg_delta_min", 0.1))


def test_a_paper_setting_key_that_is_not_text_was_accepted():
    assert "key" in refused(setting(["long_term_min_dte"], 14))
    assert "key" in refused(good_rule(paper_setting={"value": 1}))


def test_a_model_rule_with_a_paper_setting_was_accepted():
    raw = good_rule(origin="model", status_wanted="observed", instrument=None, risk=None,
                    paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    assert "model" in refused(raw) and "paper_setting" in refused(raw)


def test_a_council_rule_with_a_paper_setting_was_accepted():
    raw = good_rule(origin="council", status_wanted="observed", instrument=None, risk=None,
                    paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    assert "council" in refused(raw)


def test_a_paper_setting_on_a_rule_that_is_not_a_long_term_rule_was_accepted():
    raw = with_path(setting("long_term_max_fires_per_day", 1), "entry.base", "macd_rsi")
    assert "base" in refused(raw)


# ------------------------------------------------------------ values, never clamped
@pytest.mark.parametrize("key, value", [
    ("long_term_max_fires_per_day", 0), ("long_term_max_fires_per_day", 11),
    ("long_term_min_dte", 0), ("long_term_min_dte", 121),
    ("long_term_target_dte", 13), ("long_term_target_dte", 91),
    ("long_term_max_dte", 13), ("long_term_max_dte", 121),
])
def test_a_paper_setting_value_outside_the_settings_bounds_was_clamped(key, value):
    lo, hi = BOUNDS[key]
    assert not lo <= value <= hi
    assert key in refused(setting(key, value))


@pytest.mark.parametrize("value", [True, "1", None, 1.5, [1]])
def test_a_paper_setting_value_of_the_wrong_type_was_accepted(value):
    assert "paper_setting" in refused(setting("long_term_max_fires_per_day", value))


def test_a_paper_setting_that_does_not_make_the_strategy_equal_the_rule_was_accepted():
    """The rule enters once a day; setting the cap to 3 would not make paper equal it."""
    assert "does not make" in refused(setting("long_term_max_fires_per_day", 3))
    raw = with_path(setting("long_term_min_dte", 21), "instrument.dte_min", 14)
    assert "does not make" in refused(raw)
    raw = with_path(setting("long_term_max_dte", 60), "instrument.dte_max", 90)
    assert "does not make" in refused(raw)


def test_a_dte_paper_setting_that_breaks_the_order_of_the_three_was_accepted(tmp_path):
    raw = with_path(setting("long_term_min_dte", 100), "instrument.dte_min", 100)
    raw = with_path(raw, "instrument.dte_max", 100)
    assert "order" in refused(raw)
    frozen = frozen_for_tests(tmp_path, rows={"long_term_max_dte": 60})
    ok = with_path(setting("long_term_min_dte", 14), "instrument.dte_max", 60)
    assert isinstance(sc.validate_rule(ok, frozen=frozen), sc.Rule)
    clash = with_path(setting("long_term_target_dte", 70), "instrument.dte_max", 60)
    assert "order" in refused(clash, frozen=frozen)


def test_a_paper_setting_with_an_extra_field_was_accepted():
    raw = good_rule(paper_setting={"key": "long_term_max_fires_per_day", "value": 1, "why": "x"})
    assert "why" in refused(raw)


def test_a_paper_setting_leaves_the_rule_hash_alone(tmp_path):
    """The setting is not hashed (the store's file digest protects it), so naming one is free."""
    frozen = frozen_for_tests(tmp_path)
    plain = sc.validate_rule(good_rule(paper_setting=None), frozen=frozen)
    named = sc.validate_rule(good_rule(), frozen=frozen)
    assert plain.rule_hash == named.rule_hash
