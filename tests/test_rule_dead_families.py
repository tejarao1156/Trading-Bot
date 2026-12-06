"""The dead-family list and what it does to a rule (LEARNING-LOOP T1.1, T0.3; review B1).

The research ledger names families of rules that were tested and found to have no edge. A rule
in one needs a ``stated_reason``. The list is the file task T0.3 wrote: an object
``{"format": "dead-families/1", "families": [...]}`` with NO matching rules in it; the
predicates live in code, keyed by the family id. A missing file is an EMPTY list and says so;
a file code cannot read (another format, an id with no entry) raises, because a family code
cannot judge must never quietly refuse nothing.
"""
from __future__ import annotations

import json

import pytest

from tbot.config import DEFAULTS
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tests._rule_loop_support import (
    REAL_FORMAT_DEAD_FAMILIES,
    frozen_for_tests,
    good_rule,
    real_dead_families,
    with_path,
    write_dead_families,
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

NOT_WRITABLE = {"realised_volatility_regime", "passive_limit_orders"}


def plain(**overrides):
    """A rule that is in no dead family: the live long_term strategy, one entry a day."""
    return good_rule(**{"paper_setting": None, "stated_reason": None, **overrides})


def in_families(raw, **kw):
    """The ids of the dead families a (valid) rule falls in, against the real-format list."""
    rule = sc.validate_rule(raw, **kw)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    return real_dead_families().matching(rule.data)


def rsi_rule(**kw):
    return with_path(plain(**kw), "entry.conditions",
                     [{"feature": "rsi5", "op": "<=", "value": 30.0}])


# ============================================================ the real file's format
def test_the_real_dead_family_file_was_rejected_as_malformed():
    """The first loader wanted a bare list of ``{id, why, match}`` and raised on the real object."""
    loaded = vocab.load_dead_families(REAL_FORMAT_DEAD_FAMILIES)
    assert loaded.loaded and len(loaded.families) == 7
    assert set(loaded.not_expressible) == NOT_WRITABLE
    assert {f["id"] for f in loaded.families} | NOT_WRITABLE == {
        f["id"] for f in json.loads(REAL_FORMAT_DEAD_FAMILIES.read_text())["families"]}


def test_every_family_in_the_real_file_has_an_entry_in_code():
    ids = {f["id"] for f in json.loads(REAL_FORMAT_DEAD_FAMILIES.read_text())["families"]}
    assert len(ids) == 9
    assert ids == set(vocab.DEAD_FAMILY_MATCH) | set(vocab.NOT_EXPRESSIBLE)
    assert not set(vocab.DEAD_FAMILY_MATCH) & set(vocab.NOT_EXPRESSIBLE)


def test_the_real_repository_file_loads_when_it_is_there():
    """The file written by T0.3 sits at docs/audit/research/dead-families.json once merged; if it
    is here it must load with this code (a later edit to it that code cannot read fails here)."""
    path = REAL_FORMAT_DEAD_FAMILIES.parents[2] / "docs" / "audit" / "research" / "dead-families.json"
    if not path.exists():
        pytest.skip("docs/audit/research/dead-families.json is not in this tree yet")
    assert vocab.load_dead_families(path).loaded


def test_the_unwritable_families_are_named_in_the_notes_and_refuse_nothing():
    loaded = real_dead_families()
    assert len(loaded.notes) == 2
    for name in NOT_WRITABLE:
        assert any(name in n and "cannot be applied" in n for n in loaded.notes)
    assert in_families(plain()) == []


def test_a_bare_list_was_read_as_a_dead_family_file(tmp_path):
    families = json.loads(REAL_FORMAT_DEAD_FAMILIES.read_text())["families"]
    path = tmp_path / "list.json"
    path.write_text(json.dumps(families))
    with pytest.raises(ValueError, match="dead-families/1"):
        vocab.load_dead_families(path)


@pytest.mark.parametrize("envelope, word", [
    ({"format": "dead-families/2"}, "dead-families/2"),
    ({"format": None}, "format"),
    ({"families": {"a": 1}}, "families"),
    ({"families": [3]}, "id"),
    ({"families": [{"description": "no id"}]}, "id"),
])
def test_a_dead_family_file_of_another_shape_was_read(tmp_path, envelope, word):
    path = write_dead_families(tmp_path / "d.json", **envelope)
    with pytest.raises(ValueError, match=word):
        vocab.load_dead_families(path)


def test_a_family_with_no_entry_in_code_refused_nothing_quietly(tmp_path):
    path = write_dead_families(tmp_path / "d.json", families=[
        {"id": "a_family_added_later", "description": "x", "dead_until_kind": "stated_reason",
         "dead_until": "x"}])
    with pytest.raises(ValueError, match="a_family_added_later"):
        vocab.load_dead_families(path)


def test_a_repeated_family_id_was_read(tmp_path):
    one = json.loads(REAL_FORMAT_DEAD_FAMILIES.read_text())["families"][0]
    path = write_dead_families(tmp_path / "d.json", families=[one, one])
    with pytest.raises(ValueError, match="twice"):
        vocab.load_dead_families(path)


def test_an_unreadable_dead_family_file_was_read_as_empty(tmp_path):
    path = tmp_path / "d.json"
    path.write_text("{broken")
    with pytest.raises(ValueError, match="unreadable"):
        vocab.load_dead_families(path)
    path.write_text("[" * 100000)
    with pytest.raises(ValueError, match="unreadable"):
        vocab.load_dead_families(path)


# =================================================================== missing list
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
    loaded = vocab.load_dead_families(None)
    assert "empty" in loaded.notes[0] and not loaded.loaded


# =========================================== the original silent acceptance, end to end
def test_an_rsi_rule_with_no_stated_reason_passed_the_real_dead_family_list():
    """A rule with ``rsi5 <= 30`` and no stated_reason was ACCEPTED when the list had no matcher."""
    out = sc.validate_rule(rsi_rule(), dead_families=real_dead_families())
    assert isinstance(out, sc.Refusal)
    assert "macd_rsi_threshold_forms" in out.reason and "stated_reason" in out.reason


def test_a_rule_in_a_dead_family_with_a_stated_reason_was_refused():
    rule = sc.validate_rule(rsi_rule(stated_reason="a new data tier: bought minute quotes"),
                            dead_families=real_dead_families())
    assert isinstance(rule, sc.Rule)
    assert any("macd_rsi_threshold_forms" in n for n in rule.notes)


def test_a_rule_outside_every_dead_family_was_asked_for_a_reason():
    ok = sc.validate_rule(plain(), dead_families=real_dead_families())
    assert isinstance(ok, sc.Rule) and ok.data["stated_reason"] is None


def test_a_control_is_never_asked_for_a_reason():
    control = good_rule(rule_id="long_term@base", status_wanted="control", paper_setting=None,
                        stated_reason=None, risk={"max_open_lots": 5, "entries_per_day": 10,
                                                  "cooloff_minutes": 0})
    assert isinstance(sc.validate_rule(control, dead_families=real_dead_families()), sc.Rule)


def test_a_registered_rule_was_judged_by_a_newer_dead_family_list(tmp_path):
    """A newer list must not unregister an old rule: it is read back without the check."""
    rule = sc.validate_rule(rsi_rule(), frozen=frozen_for_tests(tmp_path))
    assert isinstance(rule, sc.Rule)
    again = sc.validate_rule(rule.data, registered=True, dead_families=real_dead_families())
    assert isinstance(again, sc.Rule)


# ======================================================== each family's predicate
def test_each_family_the_file_names_has_a_rule_that_is_in_it_and_one_that_is_not():
    """Positive and negative case for all seven writable families, in one table."""
    clock = with_path(with_path(plain(), "entry.base", "clock"), "entry.window",
                      {"start_minute": 30, "end_minute": 60})
    clock = with_path(with_path(clock, "entry.direction", "up"), "entry.conditions", [])
    rows = {
        "direction_filters_on_tape": (
            with_path(plain(), "entry.conditions",
                      [{"feature": "move_from_open_pct", "op": ">", "value": 1.0}]), plain()),
        "macd_rsi_threshold_forms": (rsi_rule(), plain()),
        "price_bar_regime_classifiers": (
            with_path(plain(), "entry.conditions",
                      [{"feature": "adx5", "op": ">=", "value": 25.0}]),
            with_path(plain(), "entry.conditions",
                      [{"feature": "iv", "op": "<", "value": 0.8}])),
        "time_of_day_alone": (clock, with_path(
            plain(), "entry.conditions",
            [{"feature": "minute_of_day", "op": ">=", "value": 60.0},
             {"feature": "iv", "op": "<", "value": 0.8}])),
        "opening_drive_on_longer_contracts": (
            with_path(with_path(plain(), "entry.base", "opening_drive"), "instrument.dte_min", 14),
            with_path(with_path(plain(), "entry.base", "opening_drive"), "instrument.dte_min", 13)),
        "longer_dated_itm_vertical_structures": (
            with_path(with_path(plain(), "instrument.delta_min", 0.5), "instrument.delta_max", 0.9),
            with_path(with_path(plain(), "instrument.delta_min", 0.45),
                      "instrument.delta_max", 0.9)),
        "exit_tuning_on_current_entries": (
            with_path(plain(), "exit.stop_fraction", 0.25), plain()),
    }
    assert set(rows) == set(vocab.DEAD_FAMILY_MATCH)
    for family, (inside, outside) in rows.items():
        assert family in in_families(inside), family
        assert family not in in_families(outside), family


def test_time_of_day_with_another_condition_is_not_time_of_day_alone():
    raw = with_path(plain(), "entry.conditions", [
        {"feature": "minute_of_day", "op": ">=", "value": 60.0},
        {"feature": "iv", "op": "<", "value": 0.8}])
    assert "time_of_day_alone" not in in_families(raw)
    only = with_path(plain(), "entry.conditions",
                     [{"feature": "minute_of_day", "op": ">=", "value": 60.0}])
    assert "time_of_day_alone" in in_families(only)


@pytest.mark.parametrize("base", ["opening_drive", "macd_rsi", "signal_desk:momentum",
                                  "signal_desk:mean_reversion", "signal_desk:macd_cross"])
def test_a_short_term_rule_on_longer_dated_contracts_passed_without_a_stated_reason(base):
    """A rule on one of the bot's hour-long strategies that asks for 14 to 45 DTE and has its own
    exit used to pass with no stated_reason; the file's longer-dated family names exactly that."""
    raw = with_path(with_path(with_path(plain(), "entry.base", base), "instrument.dte_min", 14),
                    "instrument.dte_max", 45)
    raw = with_path(raw, "exit.stop_fraction", 0.25)
    assert "longer_dated_itm_vertical_structures" in in_families(raw), base
    out = sc.validate_rule(raw, dead_families=real_dead_families())
    assert isinstance(out, sc.Refusal) and "stated_reason" in out.reason
    one_short = with_path(raw, "instrument.dte_min", 13)
    assert "longer_dated_itm_vertical_structures" not in in_families(one_short), base


def test_longer_dated_contracts_on_long_term_itself_are_its_design_not_the_family():
    """``long_term`` is built for contracts of two weeks and more; only its in-the-money legs count."""
    raw = with_path(plain(), "instrument.dte_min", 30)
    assert "longer_dated_itm_vertical_structures" not in in_families(raw)


def test_a_rule_that_keeps_the_live_band_was_called_longer_dated_by_its_far_end():
    """The drive's live band is 0 to 90 days; ``dte_max`` reaching 14 or more says nothing about
    the contract a rule chose, so only ``dte_min`` decides (docstring says why)."""
    live_band = with_path(with_path(plain(), "entry.base", "opening_drive"),
                          "instrument.dte_min", 0)
    assert live_band["instrument"]["dte_max"] >= 14
    assert "longer_dated_itm_vertical_structures" not in in_families(live_band)
    assert "dte_max" in vocab._longer_dated_short_term_entry.__doc__


@pytest.mark.parametrize("base", ["none", "clock"])
def test_a_rule_with_no_strategy_behind_it_was_called_longer_dated(base):
    raw = with_path(with_path(plain(), "entry.base", base), "entry.direction", "up")
    raw = with_path(raw, "entry.window", {"start_minute": 30, "end_minute": 60})
    raw = with_path(raw, "entry.conditions", [{"feature": "iv", "op": "<", "value": 0.8}])
    raw = with_path(raw, "instrument.dte_min", 21)
    assert "longer_dated_itm_vertical_structures" not in in_families(raw)


def test_the_drive_on_longer_contracts_needs_the_base_and_the_dte_together():
    long_dte = with_path(plain(), "instrument.dte_min", 21)
    assert "opening_drive_on_longer_contracts" not in in_families(long_dte)   # long_term base
    drive = with_path(long_dte, "entry.base", "opening_drive")
    assert "opening_drive_on_longer_contracts" in in_families(drive)


def test_a_one_a_day_rule_was_caught_as_exit_tuning():
    """``@one_a_day`` changes the entries per day, a risk block, and leaves the exit alone."""
    raw = with_path(plain(), "risk.entries_per_day", 1)
    assert "exit_tuning_on_current_entries" not in in_families(raw)


@pytest.mark.parametrize("path, value", [
    ("exit.overnight", False), ("exit.max_hold_minutes", 370),
    ("exit.on_target", "hold_while(trend5_with_position == true)"),
    ("exit.rungs", [{"kind": "target", "fraction": 0.15}]),
])
def test_a_changed_exit_was_not_exit_tuning(path, value):
    raw = with_path(plain(), path, value)
    if path == "exit.overnight":
        raw = with_path(raw, "exit.max_hold_minutes", 370)
    assert "exit_tuning_on_current_entries" in in_families(raw)


def test_exit_tuning_is_judged_against_the_exit_the_freeze_says_the_base_has(tmp_path):
    """The base's own stop is the frozen ``long_term_stop_fraction``, not a number in the code."""
    frozen = frozen_for_tests(tmp_path, rows={"long_term_stop_fraction": 0.25})
    at_freeze = with_path(plain(), "exit.stop_fraction", 0.25)
    assert "exit_tuning_on_current_entries" not in in_families(at_freeze, frozen=frozen)
    at_default = plain()                                    # stop 0.20: the freeze says 0.25
    assert "exit_tuning_on_current_entries" in in_families(at_default, frozen=frozen)


def test_the_signal_desk_exit_cannot_be_derived_so_it_counts_as_tuned():
    raw = with_path(plain(), "entry.base", "signal_desk:momentum")
    assert "exit_tuning_on_current_entries" in in_families(raw)


def test_a_rule_with_no_strategy_behind_it_is_not_exit_tuning():
    raw = with_path(with_path(plain(), "entry.base", "none"), "entry.direction", "up")
    raw = with_path(raw, "entry.conditions",
                    [{"feature": "iv", "op": "<", "value": 0.8}])
    assert "exit_tuning_on_current_entries" not in in_families(raw)


def test_a_model_rule_with_no_instrument_was_matched_on_a_field_it_does_not_have():
    raw = plain(origin="model", status_wanted="observed", instrument=None, risk=None)
    matched = in_families(raw)
    assert "opening_drive_on_longer_contracts" not in matched
    assert "longer_dated_itm_vertical_structures" not in matched
