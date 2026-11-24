"""Vocabulary 2 and the ``floor_ride`` rung in the rule file (L3-3, 21 Nov 2026).

Vocabulary 2 adds ONE rung kind, ``floor_ride``, with one parameter ``profile`` whose grid is ``("g1",)``.
The validator accepts versions 1 and 2. **The version a file names is the version written**: a v1 file
normalises to v1, so its hash does not change, and the 8 rules already registered (19 Nov 2026) and the 18
seeds keep their hashes. Every test is named after a mistake the change could make.
"""
from __future__ import annotations

import copy
import json
import pathlib

from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    good_rule,
    live_seed_rows,
    real_dead_families,
    write_trials,
)

SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"
RIDE = [{"kind": "target", "fraction": "base"}, {"kind": "floor_ride", "profile": "g1"}]


def _arm(**over) -> dict:
    raw = copy.deepcopy(json.loads((SEED_DIR / "long_term@base.json").read_text()))
    raw.update(rule_id="long_term@fr_test", status_wanted="observed", vocabulary=2,
               hypothesis="a floor and a ride", stated_reason="a stated reason that says why this arm exists")
    raw["exit"]["rungs"] = copy.deepcopy(RIDE)
    for path, value in over.items():
        *parents, leaf = path.split("__")
        node = raw
        for key in parents:
            node = node[key]
        node[leaf] = value
    return raw


def _ok(raw, tmp_path, **kw):
    out = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, live_seed_rows()), **kw)
    assert isinstance(out, sc.Rule), getattr(out, "reason", "")
    return out


def _refused(raw, tmp_path, **kw) -> str:
    out = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, live_seed_rows()), **kw)
    assert isinstance(out, sc.Refusal), "the rule was accepted"
    return out.reason


def test_the_vocabulary_knows_two_versions_and_the_newest_is_two():
    # 22 Nov 2026 (opening-drive shadow arms): vocabulary 3 added the feature drive_adx5 and nothing else; 24 Nov 2026:
    # vocabulary 4 added three features and nothing else; the rungs are as they were (tests/test_rule_vocabulary_3.py holds
    # version 3, tests/test_rule_vocabulary_4.py version 4)
    assert vocab.VOCABULARY_VERSIONS == (1, 2, 3, 4) and vocab.VOCABULARY_VERSION == 4
    assert vocab.RUNG_KINDS["floor_ride"] == ("profile", ("g1",))
    assert vocab.RUNG_SINCE == {"floor_ride": 2}


def test_a_v1_rule_hash_changed_with_the_vocabulary(tmp_path):
    """A file that says vocabulary 1 normalises to 1, not to the newest, and keeps its hash."""
    raw = json.loads((SEED_DIR / "long_term@target20.json").read_text())
    assert raw["vocabulary"] == 1
    rule = _ok(raw, tmp_path)
    assert rule.data["vocabulary"] == 1
    assert rule.rule_hash == sc.rule_hash({**rule.data, "vocabulary": 1})
    assert rule.rule_hash != sc.rule_hash({**rule.data, "vocabulary": 2})


def test_every_seed_kept_its_version_and_its_hash_across_a_registered_read_back(tmp_path):
    """Register a v1 seed and read the registry back: the stored hash, the name of the file and the
    re-validated rule all agree (``store._scan``), so the duplicate check still sees the old rule."""
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    done = intake.submit_file(SEED_DIR / "long_term@target20.json", root=root, frozen=frozen,
                              dead_families=real_dead_families(), trials_json=trials, now=NOW)
    assert isinstance(done, store.Registration), getattr(done, "reason", "")
    back = store.registered_rules(root)
    assert len(back) == 1 and back[0].rule.data["vocabulary"] == 1
    assert back[0].rule.rule_hash == done.rule_hash
    again = intake.check_file(SEED_DIR / "long_term@target20.json", root=root, frozen=frozen,
                              dead_families=real_dead_families(), trials_json=trials)
    assert again.would_register is False and "duplicate" in again.refusal.reason


def test_a_vocabulary_2_copy_of_a_v1_rule_was_registered_as_a_second_rule(tmp_path):
    """S5 of the 22 Nov review. A file that says vocabulary 2 and uses nothing newer than vocabulary 1 is the same
    rule as its v1 original but hashed differently (the version is in the hash), so the store's duplicate check
    (by hash) registered both: two observed slots, two trials, one piece of evidence judged twice. The oldest
    version that can say what a file says is the only one accepted (``TEMPLATE_VOCABULARY``'s own principle)."""
    v1 = _ok(json.loads((SEED_DIR / "long_term@target20.json").read_text()), tmp_path)
    raw = json.loads((SEED_DIR / "long_term@target20.json").read_text())
    raw["vocabulary"] = 2
    reason = _refused(raw, tmp_path)
    assert "vocabulary 2" in reason and "vocabulary 1" in reason and "one hash" in reason, reason
    # and through the door the operator uses: the v1 rule is registered, its v2 copy is refused, not a duplicate
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    path = tmp_path / "v1.json"
    path.write_text(json.dumps(json.loads((SEED_DIR / "long_term@target20.json").read_text())))
    first = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                               trials_json=trials, now=NOW)
    assert isinstance(first, store.Registration), getattr(first, "reason", "")
    assert first.rule_hash == v1.rule_hash
    path = tmp_path / "v2.json"
    path.write_text(json.dumps({**raw, "rule_id": "long_term@target20_v2copy"}))
    second = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                                trials_json=trials, now=NOW)
    assert not isinstance(second, store.Registration), "the v2 copy of a v1 rule was registered"
    assert len(store.registered_rules(root)) == 1


def test_a_vocabulary_2_rule_that_uses_a_vocabulary_2_rung_was_refused_for_it(tmp_path):
    """The control of the test above: a file that DOES use the newer rung keeps vocabulary 2."""
    assert _ok(_arm(), tmp_path).data["vocabulary"] == 2


def test_a_vocabulary_2_rule_registered_and_read_back(tmp_path):
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    path = tmp_path / "arm.json"
    path.write_text(json.dumps(_arm()))
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                              trials_json=trials, now=NOW)
    assert isinstance(done, store.Registration), getattr(done, "reason", "")
    back = store.registered_rules(root)
    assert back[0].rule.data["vocabulary"] == 2 and back[0].rule.rule_hash == done.rule_hash
    assert store.status(root, trials_json=trials).stale == (), "a v2 rule must not read back as stale"


def test_the_vocabulary_version_a_rule_names_must_be_one_this_code_knows(tmp_path):
    reason = _refused(good_rule(vocabulary=5), tmp_path)
    assert "vocabulary" in reason and "1, 2, 3, 4" in reason
    assert "vocabulary" in _refused(good_rule(vocabulary=0), tmp_path)
    assert "vocabulary" in _refused(good_rule(vocabulary=True), tmp_path)


def test_a_floor_ride_rung_on_a_vocabulary_1_file_was_accepted(tmp_path):
    reason = _refused(_arm(vocabulary=1), tmp_path)
    assert "floor_ride" in reason and "vocabulary 2" in reason


def test_a_floor_ride_arm_was_refused_by_the_validator(tmp_path):
    rule = _ok(_arm(), tmp_path, dead_families=real_dead_families())
    assert rule.data["exit"]["rungs"] == RIDE and rule.data["vocabulary"] == 2


def test_a_floor_ride_rule_without_a_target_rung_was_accepted(tmp_path):
    raw = _arm(exit__rungs=[{"kind": "floor_ride", "profile": "g1"}], exit__agree=1)
    assert "target" in _refused(raw, tmp_path)


def test_a_floor_ride_rule_on_another_target_was_accepted(tmp_path):
    """G1's numbers assume the 15% take-profit the picker and R6 read as the base's own."""
    raw = _arm(exit__rungs=[{"kind": "target", "fraction": 0.2}, {"kind": "floor_ride", "profile": "g1"}])
    assert "base" in _refused(raw, tmp_path)


def test_a_floor_ride_rule_that_carried_overnight_was_accepted(tmp_path):
    raw = _arm(exit__overnight=True, exit__max_hold_minutes=64800)
    assert "overnight" in _refused(raw, tmp_path)


def test_a_floor_ride_rule_with_hold_while_was_accepted(tmp_path):
    raw = _arm(exit__on_target="hold_while(trend5_with_position == true)")
    assert "hold_while" in _refused(raw, tmp_path)


def test_a_floor_ride_rule_on_another_base_was_accepted(tmp_path):
    raw = _arm()
    raw["entry"]["base"] = "opening_drive"
    reason = _refused(raw, tmp_path)
    assert "long_term" in reason and "floor_ride" in reason


def test_a_floor_ride_rung_beside_a_give_back_rung_was_accepted(tmp_path):
    """S4 of the 22 Nov review. In the replay the ride's HOLD is returned before the trend and give-back code, so a
    give_back or trend_turn rung beside it acts only between +10% and +15% and never above the target while the
    ride is armed: behaviour nobody wrote down. The rule is exactly a target rung and a floor_ride rung."""
    for extra in ({"kind": "give_back", "fraction": 0.25}, {"kind": "trend_turn", "bars": 10},
                  {"kind": "decay_budget", "per_day": 0.5}):
        raw = _arm(exit__rungs=[{"kind": "target", "fraction": "base"}, {"kind": "floor_ride", "profile": "g1"},
                                extra])
        reason = _refused(raw, tmp_path)
        assert "floor_ride" in reason and extra["kind"] in reason and "only" in reason, (extra, reason)


def test_the_rung_profile_was_snapped_to_the_nearest(tmp_path):
    for bad in ("g2", "G1", 1, None, True, "base"):
        raw = _arm(exit__rungs=[{"kind": "target", "fraction": "base"}, {"kind": "floor_ride", "profile": bad}])
        reason = _refused(raw, tmp_path)
        assert "profile" in reason and "refused, not snapped" in reason, bad


def test_the_rung_took_a_parameter_it_does_not_have(tmp_path):
    raw = _arm(exit__rungs=[{"kind": "target", "fraction": "base"},
                            {"kind": "floor_ride", "profile": "g1", "fraction": 0.1}])
    assert "unknown field" in _refused(raw, tmp_path)


def test_a_floor_ride_rule_was_not_in_the_dead_family_it_changes(tmp_path):
    raw = _arm(stated_reason=None)
    assert "exit_tuning_on_current_entries" in _refused(raw, tmp_path, dead_families=real_dead_families())


def test_a_floor_ride_rung_used_twice_was_accepted(tmp_path):
    raw = _arm(exit__rungs=[{"kind": "target", "fraction": "base"}, {"kind": "floor_ride", "profile": "g1"},
                            {"kind": "floor_ride", "profile": "g1"}])
    assert "once" in _refused(raw, tmp_path)


def test_the_template_wrote_a_vocabulary_the_old_code_could_not_read():
    """``rule_loop.py new`` writes the OLDEST version that can say what the template says: 1."""
    assert sc.template("my_idea")["vocabulary"] == 1


def test_a_v2_rule_became_a_paper_setting(tmp_path):
    raw = _arm(paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    assert _refused(raw, tmp_path)


def test_the_old_vocabulary_test_pins_a_version_this_code_now_knows():
    """The v1-only test of ``test_rule_schema`` named version 2 as the unknown one, then 3, then 4; it names 5 now."""
    text = (pathlib.Path(__file__).resolve().parent / "test_rule_schema.py").read_text()
    assert "good_rule(vocabulary=2)" not in text and "good_rule(vocabulary=3)" not in text
    assert "good_rule(vocabulary=4)" not in text


def test_a_registered_rule_with_an_unknown_version_was_re_read_as_valid(tmp_path):
    raw = _arm(vocabulary=4)
    out = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, live_seed_rows()))
    assert isinstance(out, sc.Refusal)
