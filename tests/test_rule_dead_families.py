"""The dead-family list and what it does to a rule (LEARNING-LOOP T1.1, T0.3).

The research ledger names families of rules that were tested and found to have no edge. A rule
in one needs a ``stated_reason``. The list is a JSON file kept beside the ledger; a missing
file is an EMPTY list and the validator says so, it never reads a missing list as "nothing is
dead" without a word.
"""
from __future__ import annotations

import json

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tests._rule_loop_support import good_rule, with_path

LIST = [
    {"id": "macd_rsi_thresholds", "why": "every MACD/RSI threshold form lost after costs",
     "match": {"features_any": ["rsi5", "macd_hist5", "macd_hist_slope5"]}},
    {"id": "time_of_day_alone", "why": "time of day alone has no edge",
     "match": {"features_only": ["minute_of_day"]}},
    {"id": "longer_dated", "why": "longer-dated structures lose to the spread",
     "match": {"dte_min_at_least": 14}},
    {"id": "opening_drive_longer", "why": "the drive on longer contracts",
     "match": {"bases": ["opening_drive"], "dte_min_at_least": 7}},
]


def write(tmp_path, items):
    path = tmp_path / "dead-families.json"
    path.write_text(json.dumps(items))
    return path


def rsi_rule(**kw):
    raw = with_path(good_rule(paper_setting=None, stated_reason=None), "entry.conditions",
                    [{"feature": "rsi5", "op": "<", "value": 30.0}])
    raw = with_path(raw, "instrument.dte_min", 2)       # keep the 'longer-dated' family out of it
    return {**raw, **kw}


def test_a_missing_dead_family_list_was_read_as_nothing_is_dead_without_a_word(tmp_path):
    loaded = vocab.load_dead_families(tmp_path / "absent.json")
    assert loaded.families == () and not loaded.loaded
    assert "not found" in loaded.notes[0] and "empty" in loaded.notes[0]
    rule = sc.validate_rule(rsi_rule(), dead_families=loaded)
    assert isinstance(rule, sc.Rule)
    assert any("not found" in n for n in rule.notes)


def test_no_list_at_all_was_checked_silently():
    rule = sc.validate_rule(rsi_rule())
    assert isinstance(rule, sc.Rule)
    assert any("not checked" in n for n in rule.notes)
    assert "empty" in vocab.load_dead_families(None).notes[0]


def test_a_rule_in_a_dead_family_without_a_stated_reason_was_accepted(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    out = sc.validate_rule(rsi_rule(), dead_families=loaded)
    assert isinstance(out, sc.Refusal)
    assert "macd_rsi_thresholds" in out.reason and "stated_reason" in out.reason


def test_a_rule_in_a_dead_family_with_a_stated_reason_was_refused(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    rule = sc.validate_rule(rsi_rule(stated_reason="a new data tier: bought minute quotes"),
                            dead_families=loaded)
    assert isinstance(rule, sc.Rule)
    assert any("macd_rsi_thresholds" in n for n in rule.notes)


def test_a_rule_outside_every_dead_family_was_asked_for_a_reason(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    raw = with_path(rsi_rule(), "entry.conditions",
                    [{"feature": "momentum_regime", "op": "==", "value": "rising"}])
    assert isinstance(sc.validate_rule(raw, dead_families=loaded), sc.Rule)


@pytest.mark.parametrize("conditions, family", [
    ([{"feature": "minute_of_day", "op": ">=", "value": 60.0}], "time_of_day_alone"),
    ([{"feature": "macd_hist5", "op": ">", "value": 0.0}], "macd_rsi_thresholds"),
])
def test_each_kind_of_match_finds_its_family(tmp_path, conditions, family):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    raw = with_path(rsi_rule(), "entry.conditions", conditions)
    out = sc.validate_rule(raw, dead_families=loaded)
    assert isinstance(out, sc.Refusal) and family in out.reason


def test_time_of_day_with_another_condition_is_not_time_of_day_alone(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    raw = with_path(rsi_rule(), "entry.conditions", [
        {"feature": "minute_of_day", "op": ">=", "value": 60.0},
        {"feature": "momentum_regime", "op": "==", "value": "rising"}])
    assert isinstance(sc.validate_rule(raw, dead_families=loaded), sc.Rule)


def test_a_longer_dated_rule_is_in_the_longer_dated_family(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    out = sc.validate_rule(good_rule(paper_setting=None, stated_reason=None),
                           dead_families=loaded)
    assert isinstance(out, sc.Refusal) and "longer_dated" in out.reason
    ok = sc.validate_rule(good_rule(paper_setting=None), dead_families=loaded)
    assert isinstance(ok, sc.Rule)


def test_a_base_match_needs_the_base_and_the_dte_together(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    drive = with_path(with_path(good_rule(paper_setting=None, stated_reason=None),
                                "entry.base", "opening_drive"), "instrument.dte_min", 9)
    assert "opening_drive_longer" in loaded.matching(sc.validate_rule(drive).data)
    short = with_path(drive, "instrument.dte_min", 3)
    assert "opening_drive_longer" not in loaded.matching(sc.validate_rule(short).data)


def test_a_control_is_never_asked_for_a_reason(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    control = good_rule(rule_id="long_term@base", status_wanted="control", paper_setting=None,
                        stated_reason=None)
    assert isinstance(sc.validate_rule(control, dead_families=loaded), sc.Rule)


def test_a_registered_rule_was_judged_by_a_newer_dead_family_list(tmp_path):
    """A newer list must not unregister an old rule: it is read back without the check."""
    loaded = vocab.load_dead_families(write(tmp_path, LIST))
    from tests._rule_loop_support import frozen_for_tests
    rule = sc.validate_rule(rsi_rule(), frozen=frozen_for_tests(tmp_path))
    assert isinstance(rule, sc.Rule)
    again = sc.validate_rule(rule.data, registered=True, dead_families=loaded)
    assert isinstance(again, sc.Rule)


def test_an_entry_with_no_match_refuses_nothing_and_says_so(tmp_path):
    loaded = vocab.load_dead_families(write(tmp_path, [
        "price-bar regime classifiers", {"id": "vague", "why": "no rule for it"}]))
    assert loaded.loaded and loaded.families == ()
    assert set(loaded.unmatchable) == {"price-bar regime classifiers", "vague"}
    assert len(loaded.notes) == 2 and all("refuses nothing" in n for n in loaded.notes)


@pytest.mark.parametrize("bad", [
    {"not": "a list"}, [{"match": {"bases": ["none"]}}], [{"id": "x", "match": {}}],
    [{"id": "x", "match": {"bogus": 1}}], [3],
])
def test_a_malformed_dead_family_list_was_read_as_empty(tmp_path, bad):
    with pytest.raises(ValueError):
        vocab.load_dead_families(write(tmp_path, bad))


def test_an_unreadable_dead_family_list_was_read_as_empty(tmp_path):
    path = tmp_path / "dead-families.json"
    path.write_text("{broken")
    with pytest.raises(ValueError, match="unreadable"):
        vocab.load_dead_families(path)
