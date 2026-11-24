"""The rule file format and its validator (LEARNING-LOOP T1.1; registers R2b-S14, R3a-F7).

A rule is one JSON file. The validator returns a rule or a refusal with the reason, and never
clamps: a value outside its range is refused as written. There is no field for a price, a
quantity, a contract or capital.
"""
from __future__ import annotations

import copy
import json
import math

import pytest

from tbot.config import DEFAULTS
from tbot.shadow_learning.rules import frozen as fz
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.storage.config_table import BOUNDS
from tests._rule_loop_support import (
    DROP,
    NOW,
    frozen_for_tests,
    good_rule,
    one_a_day_setting,
    seed_rule,
    with_path,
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


def refusal(raw, **kw):
    out = sc.validate_rule(raw, **kw)
    assert isinstance(out, sc.Refusal), f"expected a refusal, got a rule: {out}"
    return out


def accepted(raw, **kw):
    out = sc.validate_rule(raw, **kw)
    assert isinstance(out, sc.Rule), f"expected a rule, got: {out.reason}"
    return out


# ============================================================== a good rule
def test_a_good_rule_was_refused():
    rule = accepted(good_rule())
    assert rule.rule_id == "long_term@one_a_day"
    assert rule.version == 1 and rule.origin == "claude" and rule.base == "long_term"
    assert rule.rule_hash is None, "no frozen config yet, so no hash"
    assert rule.data["frozen_config"] is None


def test_a_frozen_rule_has_a_sha256_hash(tmp_path):
    rule = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    assert len(rule.rule_hash) == 64 and set(rule.rule_hash) <= set("0123456789abcdef")
    assert rule.data["frozen_config"]["schema"] == fz.FROZEN_SCHEMA


def test_validation_did_not_change_the_input():
    raw = good_rule()
    before = copy.deepcopy(raw)
    sc.validate_rule(raw)
    assert raw == before


def test_every_option_of_the_vocabulary_makes_a_valid_condition():
    """Each feature, each op it allows, each grid value: accepted (the grid is the whole space). A feature newer than
    vocabulary 1 (``vocab.FEATURE_SINCE``) is tried in a file that names its own version, as such a file must."""
    for name, feature in vocab.FEATURES.items():
        if feature.scope == "hold":
            continue
        version = vocab.FEATURE_SINCE.get(name, 1)
        for op in feature.ops:
            for value in feature.grid:
                raw = with_path(good_rule(vocabulary=version), "entry.conditions",
                                [{"feature": name, "op": op, "value": value}])
                accepted(raw)


# ============================================================== closed schema
@pytest.mark.parametrize("field", ["price", "limit_price", "quantity", "qty", "size",
                                   "contract", "contracts", "occ_symbol", "strike", "capital",
                                   "symbol", "shares", "notional", "order"])
def test_a_rule_with_a_field_for_a_money_thing_was_accepted(field):
    """No field exists for a price, a quantity, a contract or capital, at any level."""
    for path in ("", "entry.", "instrument.", "exit.", "risk."):
        raw = with_path(good_rule(), path + field, 1) if path else {**good_rule(), field: 1}
        out = refusal(raw)
        assert field in out.reason and "unknown" in out.reason


def test_no_field_name_of_the_format_is_a_price_a_quantity_a_contract_or_capital():
    stems = ("price", "quantity", "qty", "size", "contract", "capital", "strike", "occ",
             "symbol", "shares", "notional", "order", "dollar")
    for block, names in sc.FIELDS.items():
        for name in names:
            assert not any(stem in name for stem in stems), (block, name)


def test_a_rule_that_is_not_an_object_was_accepted():
    for raw in ([], "text", 3, None):
        assert isinstance(sc.validate_rule(raw), sc.Refusal)   # type: ignore[arg-type]


def test_a_missing_required_field_was_filled_in_by_a_default():
    """Never guess a missing value: every field of every block is required."""
    for path in ("rule_id", "version", "parent", "origin", "hypothesis", "stated_reason",
                 "status_wanted", "schema", "vocabulary", "entry", "entry.base",
                 "entry.direction", "entry.window", "entry.conditions", "instrument.side",
                 "instrument.dte_min", "instrument.cost_cap", "exit.stop_fraction",
                 "exit.max_hold_minutes", "exit.overnight", "exit.rungs", "exit.agree",
                 "exit.on_target", "risk.max_open_lots", "risk.entries_per_day",
                 "risk.cooloff_minutes", "instrument", "risk", "exit"):
        out = refusal(with_path(good_rule(), path, DROP))
        assert path.split(".")[-1] in out.reason, path


# ================================================================== header
@pytest.mark.parametrize("rule_id", ["", "Upper", "has space", "dot.id", "-lead", "a" * 65,
                                     "slash/id", None, 3])
def test_a_bad_rule_id_was_accepted(rule_id):
    refusal(good_rule(rule_id=rule_id))


def test_a_version_below_one_or_not_a_whole_number_was_accepted():
    for version in (0, -1, 1.5, "1", True):
        refusal(good_rule(version=version))


def test_a_first_version_with_a_parent_was_accepted():
    assert "parent" in refusal(good_rule(parent="a" * 64)).reason


def test_a_later_version_without_a_parent_was_accepted():
    assert "parent" in refusal(good_rule(version=2, parent=None)).reason
    refusal(good_rule(version=2, parent="not-a-hash"))
    accepted(good_rule(version=2, parent="a" * 64))


def test_an_unknown_origin_was_accepted():
    assert "origin" in refusal(good_rule(origin="human")).reason


@pytest.mark.parametrize("text", ["", "   ", "TODO: say what this tests", "todo"])
def test_an_empty_or_template_hypothesis_was_accepted(text):
    assert "hypothesis" in refusal(good_rule(hypothesis=text)).reason


def test_an_empty_stated_reason_was_accepted():
    refusal(good_rule(stated_reason=""))
    accepted(good_rule(stated_reason=None))


def test_a_status_the_plan_does_not_name_was_accepted():
    assert "status_wanted" in refusal(good_rule(status_wanted="promoted")).reason


# ----------------------------------------------------------- operator words
def test_an_operator_rule_without_his_words_was_accepted():
    refusal(good_rule(origin="operator", operator_words=None))
    refusal(good_rule(origin="operator", operator_words="  "))
    accepted(good_rule(origin="operator", operator_words="buy puts when it turns down"))


def test_operator_words_on_a_rule_that_is_not_his_were_accepted():
    """A paraphrase in quotation marks reached CLAUDE.md as his words once; only his rule may carry them."""
    out = refusal(good_rule(origin="claude", operator_words="he said buy puts"))
    assert "operator_words" in out.reason


# ------------------------------------------------- model and council rules
@pytest.mark.parametrize("origin", ["model", "council"])
def test_a_model_or_council_rule_with_an_instrument_block_was_accepted(origin):
    base = good_rule(origin=origin, status_wanted="observed", paper_setting=None,
                     instrument=None, risk=None)
    accepted(base)
    assert "instrument" in refusal({**base, "instrument": good_rule()["instrument"]}).reason
    assert "risk" in refusal({**base, "risk": good_rule()["risk"]}).reason


@pytest.mark.parametrize("origin", ["model", "council"])
def test_a_model_or_council_rule_may_leave_the_blocks_out_entirely(origin):
    raw = good_rule(origin=origin, status_wanted="observed", paper_setting=None)
    raw.pop("instrument")
    raw.pop("risk")
    rule = accepted(raw)
    assert rule.data["instrument"] is None and rule.data["risk"] is None


@pytest.mark.parametrize("origin", ["model", "council", "learner"])
def test_a_machine_made_rule_asked_to_be_a_candidate(origin):
    """Only the operator and Claude may ask for a candidate slot; the rest enter as observed."""
    raw = good_rule(origin=origin, status_wanted="candidate", paper_setting=None)
    if origin != "learner":
        raw["instrument"] = raw["risk"] = None
    assert "observed" in refusal(raw).reason


def test_a_non_model_rule_without_an_instrument_or_risk_block_was_accepted():
    assert "instrument" in refusal(good_rule(instrument=None)).reason
    assert "risk" in refusal(good_rule(risk=None)).reason


# ----------------------------------------------------------------- controls
def test_a_control_was_accepted_under_any_name():
    raw = good_rule(status_wanted="control", paper_setting=None, stated_reason=None)
    assert "control" in refusal(raw).reason
    accepted(seed_rule("long_term@base"))


def test_a_control_with_the_wrong_base_or_conditions_was_accepted():
    ok = seed_rule("long_term@base")
    refusal(with_path(ok, "entry.base", "macd_rsi"))
    refusal(with_path(ok, "entry.conditions",
                      [{"feature": "rsi5", "op": "<", "value": 30.0}]))
    refusal({**ok, "paper_setting": one_a_day_setting()})


@pytest.mark.parametrize("name, path, value, word", [
    ("long_term@base", "exit.stop_fraction", 0.10, "stop_fraction"),
    ("long_term@base", "instrument.cost_cap", 50.0, "cost_cap"),
    ("long_term@base", "risk.max_open_lots", 1, "max_open_lots"),
    ("long_term@base", "instrument.dte_min", 21, "dte_min"),
    ("long_term@base", "exit.overnight", False, "overnight"),
    ("opening_drive@base", "exit.rungs",
     [{"kind": "target", "fraction": "base"}], "rungs"),
    ("opening_drive@base", "risk.entries_per_day", 1, "entries_per_day"),
    ("macd_rsi@base", "instrument.dte_min", 0, "dte_min"),
    ("macd_rsi@base", "risk.cooloff_minutes", 0, "cooloff_minutes"),
])
def test_a_control_whose_blocks_are_not_the_strategys_was_accepted(name, path, value, word):
    """A control is the live strategy as the freeze runs it; a control that says otherwise
    would make every rule measured against it a comparison with a strategy that does not exist."""
    ok = seed_rule(name)
    accepted(ok)
    out = refusal(with_path(ok, path, value))
    assert word in out.reason and "must be the" in out.reason


def test_a_control_is_checked_against_the_freeze_not_the_code_defaults(tmp_path):
    frozen = frozen_for_tests(tmp_path, rows={"long_term_stop_fraction": 0.25})
    ok = seed_rule("long_term@base")
    assert "stop_fraction" in refusal(ok, frozen=frozen).reason
    accepted(with_path(ok, "exit.stop_fraction", 0.25), frozen=frozen)


def test_a_registered_control_was_judged_by_the_freeze_it_was_registered_under(tmp_path):
    frozen = frozen_for_tests(tmp_path, rows={"long_term_stop_fraction": 0.25})
    control = accepted(with_path(seed_rule("long_term@base"), "exit.stop_fraction", 0.25),
                       frozen=frozen)
    accepted(control.data, registered=True)


@pytest.mark.parametrize("name", ["long_term@base", "opening_drive@base", "macd_rsi@base"])
def test_every_control_seed_is_the_strategy_as_the_default_freeze_runs_it(name):
    accepted(seed_rule(name))


# ===================================================================== entry
@pytest.mark.parametrize("base, word", [
    ("signal_desk:conviction", "news"),
    ("signal_desk:negative_gamma", "gamma"),
])
def test_a_signal_desk_signal_the_bot_does_not_record_was_accepted(base, word):
    out = refusal(with_path(good_rule(), "entry.base", base))
    assert word in out.reason and "not record" in out.reason


def test_an_unknown_base_was_accepted():
    out = refusal(with_path(good_rule(), "entry.base", "kronos"))
    assert "base" in out.reason and "long_term" in out.reason


def test_the_eight_bases_of_the_plan_are_the_only_bases():
    assert set(vocab.BASES) == {"none", "clock", "opening_drive", "macd_rsi", "long_term",
                                "signal_desk:momentum", "signal_desk:mean_reversion",
                                "signal_desk:macd_cross"}


def test_more_than_three_conditions_were_accepted():
    cond = {"feature": "rsi5", "op": "<", "value": 30.0}
    accepted(with_path(good_rule(), "entry.conditions", [cond] * 3))
    assert "3" in refusal(with_path(good_rule(), "entry.conditions", [cond] * 4)).reason


def test_a_condition_on_an_unknown_feature_was_accepted():
    raw = with_path(good_rule(), "entry.conditions",
                    [{"feature": "gamma_flip", "op": ">", "value": 1.0}])
    out = refusal(raw)
    assert "gamma_flip" in out.reason and "rsi5" in out.reason


def test_a_value_off_the_grid_was_snapped_to_it():
    """30.5 is not on the RSI grid; the validator refuses it and names the grid, never rounds."""
    raw = with_path(good_rule(), "entry.conditions",
                    [{"feature": "rsi5", "op": "<", "value": 30.5}])
    out = refusal(raw)
    assert "30.5" in out.reason and "grid" in out.reason and "30.0" in out.reason
    assert raw["entry"]["conditions"][0]["value"] == 30.5


@pytest.mark.parametrize("feature, op, value", [
    ("rsi5", "==", 30.0), ("momentum_regime", "<", "rising"), ("rsi5", "~", 30.0),
    ("rsi5", "<", True), ("rsi5", "<", "30"), ("momentum_regime", "==", "sideways"),
    ("momentum_regime", "==", 1.0), ("rsi5", "<", float("nan")),
])
def test_a_condition_that_makes_no_sense_was_accepted(feature, op, value):
    refusal(with_path(good_rule(), "entry.conditions",
                      [{"feature": feature, "op": op, "value": value}]))


def test_a_condition_with_an_extra_or_missing_key_was_accepted():
    refusal(with_path(good_rule(), "entry.conditions",
                      [{"feature": "rsi5", "op": "<", "value": 30.0, "weight": 2}]))
    refusal(with_path(good_rule(), "entry.conditions", [{"feature": "rsi5", "op": "<"}]))
    refusal(with_path(good_rule(), "entry.conditions", ["rsi5 < 30"]))


def test_a_hold_only_feature_was_read_at_entry():
    raw = with_path(good_rule(), "entry.conditions",
                    [{"feature": "trend5_with_position", "op": "==", "value": True}])
    assert "hold" in refusal(raw).reason


def test_a_none_base_rule_with_no_condition_was_accepted():
    raw = with_path(with_path(good_rule(paper_setting=None), "entry.base", "none"),
                    "entry.direction", "up")
    assert "condition" in refusal(raw).reason
    accepted(with_path(raw, "entry.conditions",
                       [{"feature": "minute_of_day", "op": ">=", "value": 60.0}]))


def test_a_clock_rule_with_no_window_was_accepted():
    raw = with_path(with_path(good_rule(paper_setting=None), "entry.base", "clock"),
                    "entry.direction", "up")
    assert "window" in refusal(raw).reason
    accepted(with_path(raw, "entry.window", {"start_minute": 30, "end_minute": 60}))


@pytest.mark.parametrize("base", ["none", "clock"])
def test_a_rule_with_no_base_reading_followed_one(base):
    raw = with_path(good_rule(paper_setting=None), "entry.base", base)
    raw = with_path(raw, "entry.window", {"start_minute": 30, "end_minute": 60})
    raw = with_path(raw, "entry.conditions",
                    [{"feature": "minute_of_day", "op": ">=", "value": 30.0}])
    assert "direction" in refusal(with_path(raw, "entry.direction", "base")).reason
    assert "direction" in refusal(with_path(raw, "entry.direction", "inverse")).reason
    accepted(with_path(raw, "entry.direction", "down"))


@pytest.mark.parametrize("window", [
    {"start_minute": 60, "end_minute": 60}, {"start_minute": 90, "end_minute": 30},
    {"start_minute": -1, "end_minute": 30}, {"start_minute": 0, "end_minute": 391},
    {"start_minute": 0.5, "end_minute": 30}, {"start_minute": 0},
    {"start_minute": 0, "end_minute": 30, "tz": "UTC"}, 30,
])
def test_a_bad_window_was_accepted(window):
    refusal(with_path(good_rule(), "entry.window", window))


def test_a_good_window_was_refused():
    accepted(with_path(good_rule(), "entry.window", {"start_minute": 0, "end_minute": 390}))


# ============================================================ instrument
def test_a_fixed_side_that_contradicts_a_fixed_direction_was_accepted():
    raw = with_path(good_rule(), "entry.direction", "up")
    accepted(with_path(raw, "instrument.side", "call"))
    accepted(with_path(raw, "instrument.side", "follow"))
    assert "side" in refusal(with_path(raw, "instrument.side", "put")).reason
    accepted(with_path(good_rule(), "instrument.side", "put"))     # a base reading may be bet against


@pytest.mark.parametrize("path, value", [
    ("instrument.side", "straddle"),
    ("instrument.dte_min", -1), ("instrument.dte_min", 366), ("instrument.dte_max", 366),
    ("instrument.dte_min", 14.5), ("instrument.dte_min", 100),         # above dte_max 90
    ("instrument.delta_min", 0.0), ("instrument.delta_max", 1.5),
    ("instrument.delta_min", 0.7),                                      # at or above delta_max
    ("instrument.cost_cap", 0.0), ("instrument.cost_cap", 5000.01), ("instrument.cost_cap", -5.0),
    ("instrument.cost_cap", math.inf), ("instrument.cost_cap", True),
    ("instrument.max_spread_share", 0.0), ("instrument.max_spread_share", 0.6),
])
def test_an_instrument_value_out_of_range_was_clamped(path, value):
    raw = with_path(good_rule(), path, value)
    out = refusal(raw)
    assert path.split(".")[-1] in out.reason


def test_the_instrument_bounds_are_the_settings_tables_bounds():
    assert sc.INSTRUMENT_BOUNDS["cost_cap"][1] == BOUNDS["max_cost_per_contract"][1]
    assert sc.INSTRUMENT_BOUNDS["max_spread_share"] == BOUNDS["max_spread_fraction"]
    assert sc.INSTRUMENT_BOUNDS["delta_min"][0] == BOUNDS["single_leg_delta_min"][0]
    assert sc.INSTRUMENT_BOUNDS["delta_max"][1] == BOUNDS["single_leg_delta_max"][1]
    assert sc.INSTRUMENT_BOUNDS["dte_max"] == BOUNDS["max_dte"]


# ================================================================== exit
@pytest.mark.parametrize("value", [0.0, 0.05, 0.09, 0.51, 1.0, -0.2, "0.2", None, True])
def test_a_stop_fraction_out_of_range_was_clamped(value):
    out = refusal(with_path(good_rule(), "exit.stop_fraction", value))
    assert "stop_fraction" in out.reason


@pytest.mark.parametrize("value", [0.10, 0.20, 0.25, 0.50])
def test_a_stop_fraction_in_range_was_refused(value):
    accepted(with_path(good_rule(), "exit.stop_fraction", value))


def test_the_stop_fraction_range_is_the_long_term_range():
    assert sc.EXIT_BOUNDS["stop_fraction"] == BOUNDS["long_term_stop_fraction"]


@pytest.mark.parametrize("minutes", [0, -5, 129601, 30.5, "60"])
def test_a_hold_limit_out_of_range_was_accepted(minutes):
    refusal(with_path(good_rule(), "exit.max_hold_minutes", minutes))


def test_a_flat_by_the_close_rule_that_holds_for_weeks_was_accepted():
    raw = with_path(good_rule(), "exit.overnight", False)
    assert "overnight" in refusal(raw).reason
    accepted(with_path(raw, "exit.max_hold_minutes", 370))


def test_overnight_must_be_a_real_boolean():
    refusal(with_path(good_rule(), "exit.overnight", 1))
    refusal(with_path(good_rule(), "exit.overnight", "yes"))


def test_more_than_three_rungs_or_a_repeated_kind_were_accepted():
    rungs = [{"kind": "target", "fraction": 0.15}, {"kind": "give_back", "fraction": 0.25},
             {"kind": "trend_turn", "bars": 10}]
    accepted(with_path(with_path(good_rule(), "exit.rungs", rungs), "exit.agree", 2))
    four = [*rungs, {"kind": "decay_budget", "per_day": 1.0}]
    assert "3" in refusal(with_path(with_path(good_rule(), "exit.rungs", four),
                                    "exit.agree", 2)).reason
    twice = [{"kind": "target", "fraction": 0.15}, {"kind": "target", "fraction": 0.30}]
    assert "once" in refusal(with_path(good_rule(), "exit.rungs", twice)).reason


@pytest.mark.parametrize("rung", [
    {"kind": "stop_hunt", "fraction": 0.2}, {"kind": "target", "fraction": 0.17},
    {"kind": "target", "bars": 10}, {"kind": "trend_turn", "bars": 7},
    {"kind": "give_back", "fraction": 0.05}, {"kind": "target"}, {"kind": "target", "fraction": "x"},
    {"fraction": 0.2}, "target",
])
def test_a_bad_exit_rung_was_accepted(rung):
    refusal(with_path(good_rule(), "exit.rungs", [rung]))


@pytest.mark.parametrize("agree, rungs", [(0, 1), (2, 1), (-1, 1), (1, 0), (2.0, 2)])
def test_how_many_rungs_must_agree_was_not_checked(agree, rungs):
    pool = [{"kind": "target", "fraction": 0.15}, {"kind": "give_back", "fraction": 0.25}]
    raw = with_path(with_path(good_rule(), "exit.rungs", pool[:rungs]), "exit.agree", agree)
    refusal(raw)


def test_no_rung_with_no_agreement_is_valid():
    raw = with_path(with_path(good_rule(), "exit.rungs", []), "exit.agree", 0)
    accepted(raw)


@pytest.mark.parametrize("text", ["hold", "SELL", "hold_while()", "hold_while(rsi5)",
                                  "hold_while(nothing > 1)", "hold_while(rsi5 < 31)",
                                  "hold_while(rsi5 < 30 and rsi5 > 20)", ""])
def test_a_bad_on_target_was_accepted(text):
    raw = with_path(good_rule(), "exit.on_target", text)
    refusal(raw)


def test_hold_while_a_trend_holds_needs_a_target_to_hold_past():
    raw = with_path(good_rule(), "exit.on_target", "hold_while(trend5_with_position == true)")
    accepted(raw)
    no_target = with_path(with_path(raw, "exit.rungs", []), "exit.agree", 0)
    assert "target" in refusal(no_target).reason


def test_hold_while_was_spelled_two_ways_and_hashed_two_ways(tmp_path):
    frozen = frozen_for_tests(tmp_path)
    a = accepted(with_path(good_rule(), "exit.on_target",
                           "hold_while(trend5_with_position == true)"), frozen=frozen)
    b = accepted(with_path(good_rule(), "exit.on_target",
                           "hold_while( trend5_with_position   ==   True )"), frozen=frozen)
    assert a.data["exit"]["on_target"] == "hold_while(trend5_with_position == true)"
    assert a.rule_hash == b.rule_hash


def test_a_hold_while_on_an_entry_only_feature_was_accepted():
    raw = with_path(good_rule(), "exit.on_target", "hold_while(rsi5 < 30)")
    assert "entry" in refusal(raw).reason or "hold" in refusal(raw).reason
    accepted(with_path(good_rule(), "exit.on_target", "hold_while(minute_of_day < 360)"))


# ================================================================== risk
@pytest.mark.parametrize("path, value", [
    ("risk.max_open_lots", 0), ("risk.max_open_lots", 21), ("risk.max_open_lots", 2.5),
    ("risk.entries_per_day", 0), ("risk.entries_per_day", 21),
    ("risk.cooloff_minutes", -1), ("risk.cooloff_minutes", 1441), ("risk.cooloff_minutes", "15"),
])
def test_a_risk_value_out_of_range_was_clamped(path, value):
    assert path.split(".")[-1] in refusal(with_path(good_rule(), path, value)).reason


# ======================================================= text, JSON, canon
def test_a_duplicate_key_in_a_rule_file_was_read_as_the_last_one():
    text = '{"rule_id": "a", "rule_id": "b"}'
    with pytest.raises(sc.RuleFileError, match="duplicate"):
        sc.parse_rule_text(text)
    nested = '{"entry": {"base": "none", "base": "long_term"}}'
    with pytest.raises(sc.RuleFileError, match="duplicate"):
        sc.parse_rule_text(nested)


@pytest.mark.parametrize("text", ['{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}',
                                  "{not json", "[1, 2]", '"text"', "", "﻿{}x"])
def test_a_non_finite_or_malformed_rule_file_was_read(text):
    with pytest.raises(sc.RuleFileError):
        sc.parse_rule_text(text)


def test_canonical_json_is_sorted_compact_and_refuses_nan():
    assert sc.canonical_json({"b": 1, "a": [2, {"d": 4, "c": 3}]}) == '{"a":[2,{"c":3,"d":4}],"b":1}'
    for bad in (float("nan"), float("inf"), {"x": float("-inf")}, {1: "non-string key"}):
        with pytest.raises(ValueError):
            sc.canonical_json(bad)


def test_the_file_text_of_a_rule_round_trips_and_is_canonical(tmp_path):
    rule = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    text = sc.render_file(rule.data)
    assert text.endswith("\n")
    assert sc.parse_rule_text(text) == json.loads(json.dumps(rule.data))
    assert sc.render_file(sc.parse_rule_text(text)) == text


# ===================================================================== hash
def test_a_renamed_rule_was_not_a_duplicate(tmp_path):
    frozen = frozen_for_tests(tmp_path)
    a = accepted(good_rule(), frozen=frozen)
    b = accepted(good_rule(rule_id="another_name", version=1, hypothesis="different words",
                           stated_reason="a different reason", origin="operator",
                           operator_words="mine"), frozen=frozen)
    assert a.rule_hash == b.rule_hash


@pytest.mark.parametrize("path, value", [
    ("entry.conditions", [{"feature": "rsi5", "op": "<", "value": 30.0}]),
    ("entry.direction", "inverse"), ("instrument.dte_min", 21), ("instrument.cost_cap", 900.0),
    ("exit.stop_fraction", 0.25), ("exit.on_target", "hold_while(minute_of_day < 360)"),
    ("risk.entries_per_day", 2),
])
def test_a_change_to_what_the_rule_does_left_its_hash_alone(path, value, tmp_path):
    frozen = frozen_for_tests(tmp_path)
    base = accepted(good_rule(paper_setting=None), frozen=frozen)
    changed = accepted(with_path(good_rule(paper_setting=None), path, value), frozen=frozen)
    assert changed.rule_hash != base.rule_hash


def test_a_change_to_the_frozen_config_left_the_hash_alone(tmp_path):
    a = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    other = tmp_path / "other"
    other.mkdir()
    b = accepted(good_rule(), frozen=frozen_for_tests(other, rows={"max_trades_per_day": 7}))
    assert a.rule_hash != b.rule_hash


def test_where_a_freeze_came_from_changed_the_hash(tmp_path):
    """Provenance (paths, times) is recorded beside the freeze and is not part of the hash."""
    a = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    elsewhere = fz.FrozenConfig.from_record(
        {**a.data["frozen_config"], "provenance": {"frozen_at": "2030-01-01T00:00:00+00:00"}})
    b = accepted(good_rule(), frozen=elsewhere)
    assert a.rule_hash == b.rule_hash
    assert a.data["frozen_config"]["provenance"] != b.data["frozen_config"]["provenance"]


def test_a_number_written_two_ways_hashed_two_ways(tmp_path):
    """``1`` and ``1.0`` for a fraction are the same rule; a whole number for a count is not a float."""
    frozen = frozen_for_tests(tmp_path)
    one = accepted(with_path(good_rule(paper_setting=None), "instrument.max_spread_share", 0.05),
                   frozen=frozen)
    cap_int = accepted(with_path(good_rule(paper_setting=None), "instrument.cost_cap", 1000),
                       frozen=frozen)
    cap_float = accepted(with_path(good_rule(paper_setting=None), "instrument.cost_cap", 1000.0),
                         frozen=frozen)
    assert cap_int.rule_hash == cap_float.rule_hash
    assert one.data["instrument"]["max_spread_share"] == 0.05
    refusal(with_path(good_rule(), "instrument.dte_min", 14.0))


def test_a_rule_under_another_vocabulary_version_hashed_the_same(tmp_path):
    """A feature recomputed under a new vocabulary is another rule, whatever its words say."""
    rule = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    assert sc.rule_hash({**rule.data, "vocabulary": 2}) != rule.rule_hash


def test_the_hash_is_the_sha256_of_the_canonical_five_blocks(tmp_path):
    import hashlib
    rule = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    d = rule.data
    expected = hashlib.sha256(sc.canonical_json({
        "vocabulary": d["vocabulary"], "entry": d["entry"], "instrument": d["instrument"], "exit": d["exit"], "risk": d["risk"],
        "frozen_config": {k: d["frozen_config"][k] for k in ("schema", "values", "declared")},
    }).encode("utf-8")).hexdigest()
    assert rule.rule_hash == expected == sc.rule_hash(d)


# ============================================================ registered form
def test_a_hand_written_frozen_config_was_accepted(tmp_path):
    raw = good_rule()
    raw["frozen_config"] = frozen_for_tests(tmp_path).record()
    assert "frozen_config" in refusal(raw).reason


def test_a_registered_rule_without_a_frozen_config_was_accepted(tmp_path):
    rule = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    registered = copy.deepcopy(rule.data)
    again = accepted(registered, registered=True)
    assert again.rule_hash == rule.rule_hash
    registered["frozen_config"] = None
    assert "frozen_config" in refusal(registered, registered=True).reason


def test_a_registered_rule_with_an_edited_freeze_kept_its_hash(tmp_path):
    rule = accepted(good_rule(), frozen=frozen_for_tests(tmp_path))
    edited = copy.deepcopy(rule.data)
    edited["frozen_config"]["values"]["stop_fraction"] = 0.31
    assert accepted(edited, registered=True).rule_hash != rule.rule_hash
    edited["frozen_config"]["values"]["dry_run"] = True
    assert "frozen_config" in refusal(edited, registered=True).reason


def test_a_rule_asked_to_be_validated_with_a_frozen_config_that_is_not_one(tmp_path):
    with pytest.raises(TypeError):
        sc.validate_rule(good_rule(), frozen={"a": 1})     # type: ignore[arg-type]


def test_a_new_rule_template_is_refused_until_it_is_filled_in():
    template = sc.template("my_rule")
    out = refusal(template)
    assert "hypothesis" in out.reason
    filled = {**template, "hypothesis": "Calls bought after a 5-minute RSI under 30 bounce."}
    accepted(filled)


def test_the_refusal_names_every_fault_not_only_the_first():
    raw = with_path(with_path(good_rule(), "exit.stop_fraction", 0.9), "risk.entries_per_day", 99)
    out = refusal(raw)
    assert len(out.reasons) >= 2 and "stop_fraction" in out.reason and "entries_per_day" in out.reason
    assert out.rule_id == "long_term@one_a_day"


def test_a_refusal_has_no_rule_and_never_a_clamped_value():
    raw = with_path(good_rule(), "exit.stop_fraction", 0.9)
    out = sc.validate_rule(raw)
    assert isinstance(out, sc.Refusal) and not hasattr(out, "data")
    assert raw["exit"]["stop_fraction"] == 0.9


def test_the_vocabulary_version_a_rule_names_must_be_one_this_code_knows():
    # 22 Nov 2026 (opening-drive shadow arms): this code reads vocabularies 1, 2 and 3, so the unknown one is 4
    assert "vocabulary" in refusal(good_rule(vocabulary=4)).reason
    assert "schema" in refusal(good_rule(schema=2)).reason


def test_the_time_a_rule_was_validated_is_not_read_from_the_machine():
    """Validation is pure: the same input twice is the same output, with no clock in it."""
    a = accepted(good_rule())
    b = accepted(good_rule())
    assert a.data == b.data
    assert NOW.tzinfo is not None


# ============================================================ never raises
WEIRD = (None, [], {}, "", "x", 0, -1, 1.5, True, [1], {"a": 1}, "hold_while(", 10 ** 30,
         ["a"], {"kind": "target"}, 0.0, 10 ** 400, -(10 ** 400))


def _paths(node, prefix=""):
    if isinstance(node, dict):
        for key, value in node.items():
            path = f"{prefix}{key}"
            yield path
            yield from _paths(value, path + ".")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            path = f"{prefix}{i}"
            yield path
            yield from _paths(value, path + ".")


def _busy_rule(tmp_path):
    raw = good_rule()
    raw["entry"]["conditions"] = [{"feature": "rsi5", "op": "<", "value": 30.0},
                                  {"feature": "momentum_regime", "op": "==", "value": "rising"}]
    raw["entry"]["window"] = {"start_minute": 0, "end_minute": 60}
    raw["exit"]["rungs"] = [{"kind": "target", "fraction": 0.15},
                            {"kind": "give_back", "fraction": 0.25}]
    raw["exit"]["agree"] = 1
    raw["exit"]["on_target"] = "hold_while(trend5_with_position == true)"
    raw["operator_words"] = None
    return raw


def test_a_malformed_rule_raised_instead_of_being_refused(tmp_path):
    """Whatever is written in any field, the validator answers; it never raises on bad input."""
    base = _busy_rule(tmp_path)
    assert isinstance(sc.validate_rule(base), sc.Rule)
    tried = 0
    for path in _paths(base):
        for weird in WEIRD:
            out = sc.validate_rule(with_path(base, path, weird))
            assert isinstance(out, (sc.Rule, sc.Refusal)), (path, weird)
            tried += 1
        out = sc.validate_rule(with_path(base, path, DROP))
        assert isinstance(out, (sc.Rule, sc.Refusal)), path
    assert tried > 500


def test_a_malformed_registered_rule_raised_instead_of_being_refused(tmp_path):
    rule = accepted(_busy_rule(tmp_path), frozen=frozen_for_tests(tmp_path))
    base = json.loads(json.dumps(rule.data))
    for path in _paths(base):
        if path.startswith("frozen_config.values.") or path.startswith("frozen_config.provenance."):
            continue                              # hundreds of leaves, one kind of fault
        for weird in WEIRD:
            out = sc.validate_rule(with_path(base, path, weird), registered=True)
            assert isinstance(out, (sc.Rule, sc.Refusal)), (path, weird)
