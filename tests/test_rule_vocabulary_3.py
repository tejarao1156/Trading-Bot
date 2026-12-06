"""Vocabulary 3 and the feature drive_adx5 in the rule file (22 Nov 2026, plan: opening-drive shadow arms).

Vocabulary 3 adds ONE feature, drive_adx5 (the opening drive's own ADX(14); vocabulary.FEATURE_SINCE). The validator
accepts versions 1, 2 and 3. **The version a file names is the version written**: a v1 or v2 file normalises to its own
version, so its hash does not change, and the 8 rules already registered (19 Nov 2026) and the 21 seeds keep theirs. The
dead-family predicate for ADX covers the new feature, or an arm that says drive_adx5 >= 20 would escape the check the
operator's list exists for. Every test is named after a mistake the change could make.
"""
from __future__ import annotations

import copy
import hashlib
import json
import pathlib

from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.research import learner
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    live_seed_rows,
    real_dead_families,
    write_trials,
)

SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"
FIXED_FREEZE = {"schema": 1, "values": {"a": 1}, "declared": {"b": 2}}
"""A freeze that does not move with DEFAULTS: the pinned hashes below are about the rule file and its version, not the
settings of the day."""

# {seed: (sha256 of the normalised rule without its freeze, rule hash under FIXED_FREEZE, vocabulary)}, computed on
# 973d15e3 (the base of this change) BEFORE any edit, from the 21 seeds then in the folder.
BASELINE = {
    "macd_rsi@base": ("aac672eae19e3ed51523cc6ffe92a3ad376b12290d6be226e4f6a94c6b58cba1",
                     "65d330c5db478031d7c83643e682acfa832af3662a3be67cdf3a5ce667429e6f", 1),
    "macd_rsi@trendhold": ("b9c2ea5120af19fe89cdd714ade165a79960ba0a0ef28980a1f08c6727881471",
                          "2c0b4f56d18cc2b1545eacc0ce4b25e29607d5d48a3e65a66aef75097eb990c2", 1),
    "opening_drive@base": ("338821439b0a42f9b0e9d075711fe5ebadd60b933085a3972f1f8e932a8a18ec",
                          "2101e6a9105daa90f5223c88e93764a05447ecef631df66a7ece847ec2c4eeec", 1),
    "opening_drive@trendhold": ("2fda8b74a13f18e55d6edb70c12a645722d48e4047f15a1dba8007239b70a3d2",
                               "4b9eed8947a7bad7efcd2272b9c4f1aeb17f5d42802d276b045dab5b7330ba01", 1),
    "signal_desk_macd_cross@base": ("2a56976290366946e7ec96977256fbf1878fd50ce5dad93eb89333cf1225fe05",
                                   "575885c893bbba350e5c8fe1c0f2e1e8062f636401fbae8fe1bd3038f1935590", 1),
    "signal_desk_macd_cross@trendhold": ("e970a6ae98b5b568f93c7ff4b576845514ff1a3339b1f63efdf11c20490334dc",
                                        "5255e1b1e1aaf209d0e4e6763919aac71b25a97394eea84c2c10dc45fcc6e3fe", 1),
    "signal_desk_macd_cross_inverted@base": ("8777d5cf9b40247713ffe796479204679634e358375ac98d58780b1f61a78a0a",
                                            "62fcdab99e7da1c4405f1ff60ea98993bb8a4b6f226f05088ef6b774d9962c07", 1),
    "signal_desk_mean_reversion@base": ("c0e66ee51efb0741ecf82d35b1be878b85d1931901004ffa1244885c9e067ce8",
                                       "41fca8172e3a68adb4fe6e74b41d54b81171cfc13a3b84a90e86be6b47d512fc", 1),
    "signal_desk_mean_reversion@trendhold": ("f3ef685faf242d7dd1453a8c44a426becfa856fecbd7984e9d783f059f89792b",
                                            "b11c3980940cbbd8d233399309dc1b4df1acd1ab12a31ce7ebca3b7bb9ee9283", 1),
    "signal_desk_mean_reversion_inverted@base": ("0c00a7778ba716ed4c3dac5ffffc37ff01befa4be139141e18a9f97a76c8bc0c",
                                                "95955d45b58ec1bf83147e21daf71b884e905b5d498097328603bd9c7ee03882", 1),
    "signal_desk_momentum@base": ("8d009819c64d5a6065fcd753238d8d2c83f07cf0b0899932b635209978ad73b2",
                                 "afdead539db5e6015c0d6415b3bbbf714ebfff3acaef8aacb30f3f00195691ed", 1),
    "signal_desk_momentum@trendhold": ("a09b6ec6491e2b4168e95b5ea3b4e062a2c31f93f9f8177c111997be937966ef",
                                      "5545416a8a0098c4e606d759557623f5b8de328df52c4c6220ec1d8bace8c977", 1),
    "signal_desk_momentum_inverted@base": ("97b1b2a31bc9a082e8bb88b34eab217dae10a7fc0f7b9f3d6cabbc863c98c9a6",
                                          "d43cc7c485cfdf90dfa265fc392f1eb33f90df4a8c13af0a89cf3342a7223258", 1),
}

# 26 Nov 2026 (LONG-TERM-STOP-10): the ten values below were computed again after the stop moved to 10% (the eight seeds that copy the control
# say 0.1, the texts of @base, @stop20 and @stop25 changed); nothing is registered. The paragraph that follows is the record of 24 Nov.
# 24 Nov 2026 (brief B-REG): the eight long_term seeds above that copied the old control now say the stop of 15% (the settings
# row of 03:05:51 ET), two of them also say it in their text, and two new seeds (@stop20, @one_lot) joined. Their values are
# computed AFTER that edit, in the same way. The other 13 seeds are unchanged and keep the values of 973d15e3.
EDITED_24_NOV = {
    "long_term@base": ("a9955b119a5ff08dd00cb1dfbe85f71f1a7d9b8fce35f33eb68b9d41c6c742ee",
                      "42a2106fcd29a852ecfa074a4ed826a729070266c8bb6378253d02f0c3892474", 1),
    "long_term@dte21": ("cada9d6a327cecf997b0dbe071007ee7e6449f4810c752421c79c062e54afc7c",
                       "712b4e3c0b2be9f0ddc557ac86dfae311855f622c8977eecff49bc98911d4469", 1),
    "long_term@floor_ride": ("f21358d6385b6790944200b54c59143f08e0807f658cb95f3267f4b7f47758ac",
                            "89b5369fa35cffa4d9209258b39928ba027a7e83313bd3cb789a17fe3683955a", 2),
    "long_term@one_a_day": ("efe1f4f0f6fd64e28e31dd54d05d99c03d2c63f3c3e32324b3a7d55f524feb8a",
                           "107fe07c005d7eac8906422e7f1c1eae525144d59650a834e3af1eee29c4078b", 1),
    "long_term@one_lot": ("ba37c3123cea07e24cecc5a9240f82e059b7040be063dade37f7711d92e7edba",
                         "751aabda1d0182b2526c4f79785c1274865cce18c1fc78ffba100efed85c071b", 1),
    "long_term@overnight": ("fe12fafb31788521fc280450c9fd7039040386bf8b046563be5ce488044016d8",
                           "299d5e28ef462010884b2e00be8bd892971734c3f86609087773b2028c9f6ee4", 1),
    "long_term@stop20": ("3505146659f8bf73baa91356dc612bba3c29480780fe5af88339a990cf0a4d89",
                        "45a749266d7ba1a8c1d99e4bc1ee8cdecf273a052a0ce7747770048f7cdfb9c7", 1),
    "long_term@stop25": ("732c804147cd2f0b5a35c76786f84928e211b6c297935584ade48670785aac68",
                        "f18e67d63163f9964ebbbfdab172bbd8a93a021556f22f8adfe04a5192fb910c", 1),
    "long_term@target20": ("fe9b5e23d29b7b7b2b066b16a1495498145bf10892655c686ffbef0df13d34a1",
                          "e17e0c299aec4cbe5f6fa2ac7e9dbc9bc4ce91a8bfe28f959ccb8b325cb6ed00", 1),
    "long_term@trendhold": ("30dddc035b2b2dce6de1781f6f87a79b2e5bd7d98eca55758c2ce56ef18b24df",
                           "e03b282d2750499b01a05dbf8f5f6761989c607812e258924f38f23c64132ffe", 1),
}

ADX_ARM = "opening_drive@adx20"
DRIVE_ADX = {"feature": "drive_adx5", "op": ">=", "value": 20.0}
REASON = ("ADX is in the dead family price_bar_regime_classifiers; this is one test of one threshold, on the drive's own "
          "reading. A hypothesis, not a finding.")


def _arm(**over) -> dict:
    """The control's file with one condition added and the version the feature needs: what the seed is."""
    raw = copy.deepcopy(json.loads((SEED_DIR / "opening_drive@base.json").read_text()))
    raw.update(rule_id="opening_drive@adx_test", status_wanted="observed", vocabulary=3,
               hypothesis="the drive, when its own ADX is 20 or more", stated_reason=REASON)
    raw["entry"]["conditions"] = [dict(DRIVE_ADX)]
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


# --------------------------------------------------------------------------------- the versions
def test_the_vocabulary_knows_version_three_and_its_one_feature():
    # 24 Nov 2026 (vocabulary 4): the list now ends at 4 (tests/test_rule_vocabulary_4.py holds it); version 3 still adds
    # drive_adx5 and nothing else, and the rungs are as they were
    assert vocab.VOCABULARY_VERSIONS[:3] == (1, 2, 3) and vocab.VOCABULARY_VERSION >= 3
    assert vocab.RUNG_SINCE == {"floor_ride": 2}
    assert {k: v for k, v in vocab.FEATURE_SINCE.items() if v == 3} == {"drive_adx5": 3}
    assert "drive_adx5" in vocab.FEATURES


def test_a_registered_rule_hash_changed_after_vocabulary_3(tmp_path):
    """The seeds that existed before vocabulary 3 keep their version and their hash: the normalised rule is byte for
    byte what it was on the base commit, and so is the rule hash under one fixed freeze. The 13 unchanged seeds are pinned
    to the base commit; the ten long_term seeds of 24 Nov 2026 (the stop of 15%, two new arms) are pinned to their edit."""
    seen = {}
    freeze = frozen_for_tests(tmp_path, live_seed_rows())
    for path in sorted(SEED_DIR.glob("*.json")):
        if path.stem == ADX_ARM:
            continue
        out = sc.validate_rule(intake.read_rule_file(path), frozen=freeze, dead_families=real_dead_families())
        assert isinstance(out, sc.Rule), (path.stem, getattr(out, "reason", ""))
        body = {k: v for k, v in out.data.items() if k != "frozen_config"}
        seen[path.stem] = (hashlib.sha256(sc.canonical_json(body).encode()).hexdigest(),
                           sc.rule_hash({**out.data, "frozen_config": FIXED_FREEZE}), body["vocabulary"])
    assert not set(EDITED_24_NOV) & set(BASELINE), "a seed is pinned in one table only"
    assert seen == {**BASELINE, **EDITED_24_NOV}


def test_a_v1_rule_was_written_as_the_newest_version(tmp_path):
    """A file that says vocabulary 1 normalises to 1, not to 3."""
    rule = _ok(json.loads((SEED_DIR / "opening_drive@base.json").read_text()), tmp_path)
    assert rule.data["vocabulary"] == 1
    assert rule.rule_hash == sc.rule_hash({**rule.data, "vocabulary": 1})
    assert rule.rule_hash != sc.rule_hash({**rule.data, "vocabulary": 3})


def test_a_vocabulary_2_rule_was_re_read_as_a_vocabulary_3_one(tmp_path):
    rule = _ok(json.loads((SEED_DIR / "long_term@floor_ride.json").read_text()), tmp_path)
    assert rule.data["vocabulary"] == 2


# ---------------------------------------------------------------------- the feature needs the version
def test_a_v2_file_used_a_v3_feature(tmp_path):
    for older in (1, 2):
        reason = _refused(_arm(vocabulary=older), tmp_path)
        assert "drive_adx5" in reason and "vocabulary 3" in reason and f"vocabulary {older}" in reason, reason


def test_a_vocabulary_3_file_with_the_feature_was_refused_for_it(tmp_path):
    rule = _ok(_arm(), tmp_path, dead_families=real_dead_families())
    assert rule.data["vocabulary"] == 3
    assert rule.data["entry"]["conditions"] == [DRIVE_ADX]


def test_a_vocabulary_3_copy_of_an_old_rule_was_registered_as_a_second_rule(tmp_path):
    """S5 of the 22 Nov review, again for version 3: a v3 file that uses nothing newer than v1 is the same rule as its v1
    original but hashed differently, so the store registered both (two slots, two trials, one piece of evidence judged
    twice). The oldest version that can say what a file says is the only one accepted."""
    raw = json.loads((SEED_DIR / "opening_drive@base.json").read_text())
    raw["vocabulary"] = 3
    reason = _refused(raw, tmp_path)
    assert "vocabulary 3" in reason and "vocabulary 1" in reason and "one hash" in reason, reason
    # and a v3 file that uses only a v2 rung needs 2, not 3
    floor_ride = json.loads((SEED_DIR / "long_term@floor_ride.json").read_text())
    floor_ride["vocabulary"] = 3
    reason = _refused(floor_ride, tmp_path)
    assert "vocabulary 3" in reason and "vocabulary 2" in reason and "one hash" in reason, reason


def test_a_vocabulary_5_file_was_read(tmp_path):
    # 24 Nov 2026: this code reads vocabularies 1 to 4, so the unknown one is 5
    reason = _refused(_arm(vocabulary=5), tmp_path)
    assert "vocabulary" in reason and "1, 2, 3, 4" in reason
    assert "vocabulary" in _refused(_arm(vocabulary=True), tmp_path)


def test_the_drive_adx_feature_was_a_hold_feature(tmp_path):
    """drive_adx5 is an entry feature: it is refused in hold_while, as adx5 is."""
    raw = _arm(exit__on_target="hold_while(drive_adx5 >= 20.0)")
    assert "drive_adx5" in _refused(raw, tmp_path)


def test_a_grid_value_was_snapped_for_the_drive_adx_feature(tmp_path):
    for bad in (19.9, 22.0, 20, True, "20", float("nan")):
        raw = _arm(entry__conditions=[{**DRIVE_ADX, "value": bad}])
        if bad == 20:
            assert _ok(raw, tmp_path, dead_families=real_dead_families())     # a whole 20 is the grid's 20.0
            continue
        assert "drive_adx5" in _refused(raw, tmp_path) or "value" in _refused(raw, tmp_path), bad


def test_every_option_of_the_new_feature_makes_a_valid_condition(tmp_path):
    spec = vocab.FEATURES["drive_adx5"]
    for op in spec.ops:
        for value in spec.grid:
            _ok(_arm(entry__conditions=[{"feature": "drive_adx5", "op": op, "value": value}]), tmp_path)


# ------------------------------------------------------------------------------- the dead family
def test_an_adx_rule_escaped_the_dead_family_check(tmp_path):
    """adx5 is in price_bar_regime_classifiers; the drive's ADX is the same idea. Without a stated reason the arm is
    refused, with one it is accepted and the note says so. The family file is the operator's list, and it is applied."""
    dead = real_dead_families()
    assert vocab.DEAD_FAMILY_MATCH["price_bar_regime_classifiers"](_arm())
    reason = _refused(_arm(stated_reason=None), tmp_path, dead_families=dead)
    assert "price_bar_regime_classifiers" in reason and "stated_reason" in reason
    rule = _ok(_arm(), tmp_path, dead_families=dead)
    assert "price_bar_regime_classifiers" in " ".join(rule.notes)
    assert dead.matching(rule.data) == ["price_bar_regime_classifiers"]


def test_the_learner_could_split_on_a_dead_family_feature():
    """learner.dead_features asks the predicates themselves, so the new feature is picked up without an edit there."""
    assert "drive_adx5" in learner.dead_features()
    assert "adx5" in learner.dead_features()


def test_a_rule_without_the_feature_was_put_in_the_dead_family(tmp_path):
    """The control is in no dead family: adding drive_adx5 to the predicate did not widen it."""
    base = json.loads((SEED_DIR / "opening_drive@base.json").read_text())
    rule = _ok(base, tmp_path, dead_families=real_dead_families())
    assert real_dead_families().matching(rule.data) == []


# ------------------------------------------------------------------------------------ the store
def test_a_vocabulary_3_rule_registered_and_read_back(tmp_path):
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    path = tmp_path / "arm.json"
    path.write_text(json.dumps(_arm()))
    done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                              trials_json=trials, now=NOW)
    assert isinstance(done, store.Registration), getattr(done, "reason", "")
    back = store.registered_rules(root)
    assert len(back) == 1 and back[0].rule.data["vocabulary"] == 3 and back[0].rule.rule_hash == done.rule_hash
    assert store.status(root, trials_json=trials).stale == (), "a v3 rule must not read back as stale"
    assert store.status(root, trials_json=trials).problems == ()


def test_a_v1_and_a_v3_rule_shared_a_slot(tmp_path):
    """Two different rules: the control (status control, no trial) and the arm (observed, one trial) register side by side."""
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    for name, raw in (("c.json", json.loads((SEED_DIR / "opening_drive@base.json").read_text())), ("a.json", _arm())):
        path = tmp_path / name
        path.write_text(json.dumps(raw))
        done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                                  trials_json=trials, now=NOW)
        assert isinstance(done, store.Registration), (name, getattr(done, "reason", ""))
    status = store.status(root, trials_json=trials)
    assert (status.observed, status.controls) == (1, 1)
    assert status.trial_count.loop_trials == 1, "the control is not a trial; the arm adds one"
