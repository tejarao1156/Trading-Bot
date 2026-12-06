"""A rule's ``paper_setting`` and what it may name (register R3b-B2; review B2-B5).

The ``paper_setting`` is the one settings change that makes the coded paper strategy equal a
rule, and a later task may write it to paper with no person in the loop. So the setting is
narrow: three ``long_term`` entry-side keys, only ever TIGHTENING what the freeze says, and only
on a rule that equals the ``long_term`` strategy in every block except the one field the key
stands for. One test for each refusal, so a loosened check fails by name. (That the setting
makes a REPLAY of the strategy reproduce the rule's lots is the replay-equivalence check of
T5.6; it is not built here, and a test below pins that the validator says so.)
"""
from __future__ import annotations

import inspect

import pytest

from tbot.config import DEFAULTS
from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.storage.config_table import BOUNDS
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    good_rule,
    seed_rule,
    with_path,
    write_trials,
)


@pytest.fixture(autouse=True)
def _the_overnight_long_term_world(monkeypatch):
    """LONG-TERM-SAME-DAY (18 Nov 2026): a rule validated with no freeze at all is judged against
    the CODE DEFAULTS (``bases.config_for(None)``), which now run ``long_term`` flat by 15:40. These
    tests were written against the strategy that carries a lot overnight (the literal rule in
    ``tests/_rule_loop_support`` and the seed copies in ``PRE_SAME_DAY_SEEDS``), so they pin the
    rollback value for the length of each test. The live same-day base is held by
    ``tests/test_rule_seeds.py`` and ``tests/test_long_term_same_day_learning_loop.py``."""
    monkeypatch.setitem(DEFAULTS, "long_term_same_day_only", False)

FIRES, MIN_DTE, MAX_DTE = ("long_term_max_fires_per_day", "long_term_min_dte",
                           "long_term_max_dte")


def matching(key, value, **kw):
    """A rule that equals the long_term strategy except for the one field ``key`` stands for."""
    raw = with_path(good_rule(paper_setting={"key": key, "value": value}, **kw),
                    "risk.entries_per_day", 10)          # the strategy's own, from the defaults
    block, field = sc.PAPER_SETTING_FIELD[key]
    return with_path(raw, f"{block}.{field}", value)


def refused(raw, **kw):
    out = sc.validate_rule(raw, **kw)
    assert isinstance(out, sc.Refusal), f"accepted: {out}"
    return out.reason


def accepted(raw, **kw):
    out = sc.validate_rule(raw, **kw)
    assert isinstance(out, sc.Rule), out.reason
    return out


def test_the_allow_list_holds_three_long_term_entry_keys_and_nothing_else():
    assert set(vocab.PAPER_SETTING_KEYS) == {FIRES, MIN_DTE, MAX_DTE}
    assert all(k.startswith("long_term_") and k in DEFAULTS for k in vocab.PAPER_SETTING_KEYS)
    assert set(sc.PAPER_SETTING_FIELD) == set(vocab.PAPER_SETTING_KEYS)


def test_the_one_a_day_rule_may_set_its_daily_cap():
    rule = accepted(matching(FIRES, 1))
    assert rule.data["paper_setting"] == {"key": FIRES, "value": 1}


@pytest.mark.parametrize("key, value", [
    (FIRES, 5), (FIRES, 1), (MIN_DTE, 21), (MAX_DTE, 60),
])
def test_a_setting_that_tightens_the_freeze_was_refused(key, value):
    accepted(matching(key, value))


# ----------------------------------- V2: a setting equal to the freeze changes nothing
@pytest.mark.parametrize("key, value", [(FIRES, 10), (MIN_DTE, 14), (MAX_DTE, 90)])
def test_a_setting_equal_to_the_frozen_value_was_accepted(key, value):
    reason = refused(matching(key, value))
    assert "changes nothing" in reason and key in reason


def test_a_setting_that_changes_nothing_squatted_on_the_controls_hash(tmp_path):
    """A rule equal to ``long_term@base`` with a no-op setting has the control's hash (the setting
    is not hashed). Registered first, it made the control refuse as a duplicate, and it could
    later pass for a "switch" that switches nothing."""
    frozen = frozen_for_tests(tmp_path)
    control = accepted(seed_rule("long_term@base"), frozen=frozen)
    squatter = {**seed_rule("long_term@base"), "rule_id": "lt_squatter",
                "status_wanted": "candidate", "stated_reason": "a hold-structure test",
                "hypothesis": "A rule that is the strategy as it is.",
                "paper_setting": {"key": FIRES, "value": 10}}
    assert "changes nothing" in refused(squatter, frozen=frozen)
    no_setting = accepted({**squatter, "paper_setting": None}, frozen=frozen)
    assert no_setting.rule_hash == control.rule_hash, "the hash cannot tell them apart"
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    assert isinstance(store.register(root, control, trials_json=trials, now=NOW),
                      store.Registration)


def test_a_setting_added_to_a_registered_rule_later_was_accepted(tmp_path):
    """A setting is not hashed, so a later version that only adds one has the same hash as the
    version before it and is a duplicate: a setting is chosen when the rule is first registered."""
    frozen = frozen_for_tests(tmp_path)
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    v1 = accepted({**matching(FIRES, 1, rule_id="lt_late"), "paper_setting": None},
                  frozen=frozen)
    assert isinstance(store.register(root, v1, trials_json=trials, now=NOW), store.Registration)
    v2 = accepted({**matching(FIRES, 1, rule_id="lt_late"), "version": 2, "parent": v1.rule_hash},
                  frozen=frozen)
    assert v2.rule_hash == v1.rule_hash
    out = store.register(root, v2, trials_json=trials, now=NOW)
    assert isinstance(out, sc.Refusal) and "duplicate" in out.reason


# --------------------------------------------------- one test per kind of key refusal
def test_the_target_expiry_was_accepted_as_a_paper_setting():
    """The rule has no target-expiry field, so no rule can equal the strategy that makes."""
    reason = refused(matching(MAX_DTE, 90) | {"paper_setting": {"key": "long_term_target_dte",
                                                              "value": 28}})
    assert "long_term_target_dte" in reason and "no field" in reason


@pytest.mark.parametrize("key", ["opening_drive_mode", "macd_rsi_mode", "signal_desk_mode",
                                 "long_term_mode"])
def test_a_mode_key_was_accepted_as_a_paper_setting(key):
    reason = refused(good_rule(paper_setting={"key": key, "value": "act"}))
    assert "*_mode" in reason and key in reason


@pytest.mark.parametrize("key", ["long_term_capital_dollars", "capital"])
def test_a_capital_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(good_rule(paper_setting={"key": key, "value": 5000.0}))


@pytest.mark.parametrize("key", ["drawdown_halt_fraction", "kill_switch_daily_loss_fraction",
                                 "consecutive_loss_days"])
def test_a_halt_or_kill_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(good_rule(paper_setting={"key": key, "value": 0.5}))


@pytest.mark.parametrize("key", ["long_term_stop_fraction", "long_term_take_profit_fraction",
                                 "long_term_max_hold_days", "long_term_event_flatten_lead_days",
                                 "stop_fraction", "max_hold_hours"])
def test_an_exit_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(good_rule(paper_setting={"key": key, "value": 0.2}))


@pytest.mark.parametrize("key", ["long_term_max_cost_per_contract", "max_cost_per_contract",
                                 "daily_trading_budget", "max_total_exposure_fraction"])
def test_a_risk_or_money_cap_was_accepted_as_a_paper_setting(key):
    assert key in refused(good_rule(paper_setting={"key": key, "value": 100.0}))


def test_a_switch_was_accepted_as_a_paper_setting():
    assert "long_term_enabled" in refused(
        good_rule(paper_setting={"key": "long_term_enabled", "value": False}))


@pytest.mark.parametrize("key", sorted(k for k in NEVER_LOOSENED if k in DEFAULTS))
def test_a_never_loosened_key_was_accepted_as_a_paper_setting(key):
    reason = refused(good_rule(paper_setting={"key": key, "value": DEFAULTS[key]}))
    assert key in reason and "NEVER_LOOSENED" in reason


@pytest.mark.parametrize("key", ["dry_run", "learning_mode", "data_dir", "symbol"])
def test_a_never_shared_key_was_accepted_as_a_paper_setting(key):
    assert key in refused(good_rule(paper_setting={"key": key, "value": DEFAULTS[key]}))


def test_a_key_the_bot_does_not_have_was_accepted_as_a_paper_setting():
    assert "not a setting" in refused(
        good_rule(paper_setting={"key": "long_term_gamma_flip", "value": 1}))


def test_a_shared_entry_key_that_is_not_long_terms_own_was_accepted_as_a_paper_setting():
    """``single_leg_delta_min`` is in range but is shared with every other strategy."""
    assert "allow-list" in refused(
        good_rule(paper_setting={"key": "single_leg_delta_min", "value": 0.1}))


def test_a_paper_setting_key_that_is_not_text_was_accepted():
    assert "key" in refused(good_rule(paper_setting={"key": [MIN_DTE], "value": 14}))
    assert "key" in refused(good_rule(paper_setting={"value": 1}))


# ------------------------------------------------------- origin: no machine, no setting
@pytest.mark.parametrize("origin", ["model", "council"])
def test_a_model_or_council_rule_with_a_paper_setting_was_accepted(origin):
    raw = good_rule(origin=origin, status_wanted="observed", instrument=None, risk=None,
                    paper_setting={"key": FIRES, "value": 1})
    reason = refused(raw)
    assert origin in reason and "paper_setting" in reason


def test_a_learner_rule_with_a_paper_setting_was_accepted():
    """A learner is code that moves a rule toward the evidence: no person chose that setting."""
    raw = matching(FIRES, 1, origin="learner", status_wanted="observed")
    reason = refused(raw)
    assert "learner" in reason and "paper_setting" in reason


def test_a_paper_setting_on_a_rule_that_is_not_a_long_term_rule_was_accepted():
    raw = with_path(matching(FIRES, 1), "entry.base", "macd_rsi")
    assert "base" in refused(raw)


# ------------------------------------------------------------ values, never clamped
@pytest.mark.parametrize("key, value", [
    (FIRES, 0), (FIRES, 11), (MIN_DTE, 0), (MIN_DTE, 121), (MAX_DTE, 13), (MAX_DTE, 121),
])
def test_a_paper_setting_value_outside_the_settings_bounds_was_clamped(key, value):
    lo, hi = BOUNDS[key]
    assert not lo <= value <= hi
    assert key in refused(matching(key, value))


@pytest.mark.parametrize("value", [True, "1", None, 1.5, [1]])
def test_a_paper_setting_value_of_the_wrong_type_was_accepted(value):
    assert "paper_setting" in refused(good_rule(paper_setting={"key": FIRES, "value": value}))


# -------------------------------------------- B3: only tightening, against the freeze
def test_a_fires_cap_that_loosens_the_frozen_value_was_accepted(tmp_path):
    """The operator's rollback row is 1 a day; a rule may not put paper back to 10."""
    frozen = frozen_for_tests(tmp_path, rows={FIRES: 1})
    assert frozen[FIRES] == 1
    raw = with_path(matching(FIRES, 10), "risk.entries_per_day", 10)
    reason = refused(raw, frozen=frozen)
    assert "loosen" in reason and FIRES in reason and "frozen 1" in reason


def test_a_minimum_expiry_that_loosens_the_frozen_value_was_accepted(tmp_path):
    reason = refused(matching(MIN_DTE, 1), frozen=frozen_for_tests(tmp_path))
    assert "loosen" in reason and MIN_DTE in reason


def test_a_maximum_expiry_beyond_what_the_book_records_was_accepted(tmp_path):
    frozen = frozen_for_tests(tmp_path)
    assert frozen["option_book_max_dte"] == 105 and frozen["chain_warm_max_dte"] == 90
    reason = refused(matching(MAX_DTE, 120), frozen=frozen)
    assert "loosen" in reason and MAX_DTE in reason and "chain_warm_max_dte" in reason


def test_a_maximum_expiry_beyond_the_recorded_band_was_accepted_when_the_book_binds(tmp_path):
    """The default freeze cannot show this: there ``long_term_max_dte`` (90) is already the
    smallest. Freeze the recorder's band at 60: it is the ceiling, and 70 loosens it."""
    frozen = frozen_for_tests(tmp_path, rows={"option_book_max_dte": 60})
    assert (frozen["long_term_max_dte"], frozen["chain_warm_max_dte"],
            frozen["option_book_max_dte"]) == (90, 90, 60)
    reason = refused(matching(MAX_DTE, 70), frozen=frozen)
    assert "ceiling of 60" in reason and "option_book_max_dte 60" in reason
    assert "ceiling of 60" in refused(matching(MAX_DTE, 61), frozen=frozen)
    accepted(matching(MAX_DTE, 60), frozen=frozen)


def test_a_maximum_expiry_beyond_the_strategys_own_maximum_was_accepted(tmp_path):
    """The third of the three: the frozen ``long_term_max_dte`` is the ceiling when it is the
    smallest (here 60, under the book's 105 and the warm band's 90)."""
    frozen = frozen_for_tests(tmp_path, rows={MAX_DTE: 60})
    assert (frozen["chain_warm_max_dte"], frozen["option_book_max_dte"]) == (90, 105)
    reason = refused(matching(MAX_DTE, 70), frozen=frozen)
    assert "ceiling of 60" in reason and "long_term_max_dte 60" in reason
    accepted(matching(MAX_DTE, 50), frozen=frozen)
    assert "changes nothing" in refused(matching(MAX_DTE, 60), frozen=frozen)


def test_a_maximum_expiry_beyond_the_warm_band_was_accepted_when_the_warm_band_binds(tmp_path):
    frozen = frozen_for_tests(tmp_path, rows={"chain_warm_max_dte": 50})
    assert (frozen["long_term_max_dte"], frozen["option_book_max_dte"],
            frozen["chain_warm_max_dte"]) == (90, 105, 50)
    reason = refused(matching(MAX_DTE, 55), frozen=frozen)
    assert "ceiling of 50" in reason and "chain_warm_max_dte 50" in reason
    accepted(matching(MAX_DTE, 50), frozen=frozen)


def test_the_maximum_expiry_ceiling_is_the_smallest_of_the_three(tmp_path):
    """Freeze long_term_max_dte at 100: the chain's warm band (90) is still the ceiling."""
    frozen = frozen_for_tests(tmp_path, rows={MAX_DTE: 100})
    assert "ceiling of 90" in refused(matching(MAX_DTE, 95), frozen=frozen)
    accepted(matching(MAX_DTE, 90), frozen=frozen)


def test_a_setting_at_the_edge_of_the_frozen_value_was_judged_the_wrong_way(tmp_path):
    fires = frozen_for_tests(tmp_path, rows={FIRES: 3})
    assert "changes nothing" in refused(matching(FIRES, 3), frozen=fires)
    accepted(matching(FIRES, 2), frozen=fires)
    assert "loosen" in refused(matching(FIRES, 4), frozen=fires)
    min_dte = frozen_for_tests(tmp_path, rows={MIN_DTE: 20})
    assert "changes nothing" in refused(matching(MIN_DTE, 20), frozen=min_dte)
    accepted(matching(MIN_DTE, 25), frozen=min_dte)
    assert "loosen" in refused(matching(MIN_DTE, 19), frozen=min_dte)


# ---------------------------------------- B4: equal to the strategy but for the one field
@pytest.mark.parametrize("path, value", [
    ("exit.stop_fraction", 0.10),
    ("instrument.cost_cap", 200.0),
    ("instrument.delta_min", 0.30),
    ("instrument.max_spread_share", 0.02),
    ("entry.direction", "inverse"),
    ("entry.conditions", [{"feature": "adx5", "op": ">=", "value": 25.0}]),
    ("entry.window", {"start_minute": 0, "end_minute": 60}),
    ("risk.max_open_lots", 1),
    ("risk.cooloff_minutes", 30),
    ("exit.overnight", False),
    ("exit.on_target", "hold_while(trend5_with_position == true)"),
])
def test_a_rule_that_differs_from_the_strategy_in_another_field_was_accepted(path, value):
    """fires=1 matches the strategy only if nothing else in the rule differs from it."""
    raw = matching(FIRES, 1)
    if path == "exit.overnight":
        raw = with_path(raw, "exit.max_hold_minutes", 370)
    reason = refused(with_path(raw, path, value))
    assert "would not make the coded strategy equal this rule" in reason
    assert path.replace("exit.max_hold_minutes", "") .split(".")[-1] in reason


def test_a_dte_setting_that_also_moves_the_other_end_of_the_band_was_accepted():
    raw = with_path(matching(MIN_DTE, 21), "instrument.dte_max", 60)
    assert "instrument.dte_max" in refused(raw)


def test_the_equality_is_with_the_strategy_the_freeze_runs_not_the_code_defaults(tmp_path):
    """The freeze has a 25% long-term stop; a rule at the default 20% differs from it."""
    frozen = frozen_for_tests(tmp_path, rows={"long_term_stop_fraction": 0.25})
    assert "exit.stop_fraction" in refused(matching(FIRES, 1), frozen=frozen)
    accepted(with_path(matching(FIRES, 1), "exit.stop_fraction", 0.25), frozen=frozen)


def test_the_validator_says_the_replay_check_is_not_its_job():
    """Equal blocks are not equal behaviour: the replay-equivalence check (R3b-B2) is T5.6's."""
    doc = sc._paper_setting.__doc__
    assert "replay-equivalence" in doc and "T5.6" in doc


def test_the_validator_states_what_a_setting_is_judged_against_and_what_it_is_not():
    """The limits the review named are in the code where the next builder will read them."""
    doc = " ".join(sc._paper_setting.__doc__.split())
    for phrase in ("REGISTRATION-time freeze", "LIVE paper configuration", "T5.6",
                   "rollback row", "self-declared", "T4.1", "decay faster",
                   "cannot be added to a rule that is already registered", "changes nothing"):
        assert phrase in doc, phrase
    assert "self-declared" in " ".join(sc.__doc__.split()) and "T4.1" in sc.__doc__
    assert "SELF-DECLARED" in inspect.getsource(vocab)
    assert "stamps the origin from" in " ".join(inspect.getsource(store).split())


# ----------------------------------------------------------- dte order, against the freeze
def test_a_dte_paper_setting_that_breaks_the_order_of_the_three_was_accepted(tmp_path):
    frozen = frozen_for_tests(tmp_path)                          # target 28
    assert "order" in refused(matching(MIN_DTE, 30), frozen=frozen)
    assert "order" in refused(matching(MAX_DTE, 20), frozen=frozen)
    accepted(matching(MAX_DTE, 28), frozen=frozen)


# ------------------------------------- B2: a registered setting is judged by ITS freeze
def test_a_registered_dte_paper_setting_was_judged_against_todays_defaults_and_locked_the_registry(
        tmp_path):
    """Frozen target 20, max 25 is in order; against today's default target (28) it is not.
    The read-back used the defaults, called the registry damaged, and every later registration
    was refused."""
    frozen = frozen_for_tests(tmp_path, rows={"long_term_target_dte": 20})
    assert frozen["long_term_target_dte"] == 20
    rule = accepted(matching(MAX_DTE, 25, rule_id="lt_six"), frozen=frozen)
    again = accepted(rule.data, registered=True)
    assert again.rule_hash == rule.rule_hash
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    assert isinstance(store.register(root, rule, trials_json=trials, now=NOW),
                      store.Registration)
    assert [r.rule.rule_id for r in store.registered_rules(root)] == ["lt_six"]
    assert store.status(root, trials_json=trials).problems == ()
    other = accepted(good_rule(rule_id="other_rule"), frozen=frozen)
    assert isinstance(store.register(root, other, trials_json=trials, now=NOW),
                      store.Registration)


def test_a_paper_setting_with_an_extra_field_was_accepted():
    raw = good_rule(paper_setting={"key": FIRES, "value": 1, "why": "x"})
    assert "why" in refused(raw)


def test_a_paper_setting_leaves_the_rule_hash_alone(tmp_path):
    """The setting is not hashed (the store's file digest protects it), so naming one is free."""
    frozen = frozen_for_tests(tmp_path)
    plain = accepted(with_path(good_rule(), "risk.entries_per_day", 1), frozen=frozen)
    named = accepted(good_rule(paper_setting={"key": FIRES, "value": 1}), frozen=frozen)
    assert plain.rule_hash == named.rule_hash
