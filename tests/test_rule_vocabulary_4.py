"""Vocabulary 4 and the features ret15_pct, ret30_pct and gap_pct in the rule file (24 Nov 2026).

Vocabulary 4 adds THREE features (``vocabulary.FEATURE_SINCE``) and nothing else. The validator accepts versions 1 to 4.
**The version a file names is the version written**: a v1, v2 or v3 file normalises to its own version, so its hash does not
change. The pin below is read from ``tests/fixtures/rule_files_before_vocabulary_4/``: the 22 seed files and the one version
file as they stood on ``c349e90f`` (the base of this change), with the hashes computed on that head BEFORE any edit. (A copy
and not the live folder, because ``rules/seed`` is edited by other builds; the question here is whether the SAME FILE reads
the same under the new code.) The dead-family predicate covers the new features, or an arm that says ``gap_pct < 2.0`` would
escape the check the operator's list exists for.

Every test is named after a mistake the change could make.
"""
from __future__ import annotations

import copy
import hashlib
import json
import pathlib
import subprocess
import sys

import pytest

from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.research import learner
from tests._rule_loop_support import (
    NOW,
    acknowledged_rows,
    frozen_for_tests,
    live_seed_rows,
    real_dead_families,
    write_trials,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SEED_DIR = ROOT / "rules" / "seed"
BEFORE = pathlib.Path(__file__).resolve().parent / "fixtures" / "rule_files_before_vocabulary_4"
FIXED_FREEZE = {"schema": 1, "values": {"a": 1}, "declared": {"b": 2}}
"""A freeze that does not move with DEFAULTS: the pinned hashes are about the rule file and its version, not the settings of
the day."""
NEW = ("ret15_pct", "ret30_pct", "gap_pct")
FAMILY = "direction_filters_on_tape"

# {file: (sha256 of the normalised rule without its freeze, rule hash under FIXED_FREEZE, vocabulary)}, computed on c349e90f
# (the base of this change) BEFORE any edit, from the 22 seeds and the one version file then in the repository.
BASELINE = {
    "seed/long_term@base": ("269defe90df69443b799e24c642cccd7ea9275c7be7b22e95d5c0221a9b790d9",
                            "45a749266d7ba1a8c1d99e4bc1ee8cdecf273a052a0ce7747770048f7cdfb9c7", 1),
    "seed/long_term@dte21": ("0e0f2d404a7276e10224d705c6f8a9c6bb07cf798b3587a2347bd101c956bcaa",
                             "6f68455943841c8429a27985345ea0adc0b9449040771e1054e91e3a905255c2", 1),
    "seed/long_term@floor_ride": ("124ac9271dbb4d49b0aced2d3cc3c8bf52fffb5d68963f6ae2f35bae8075e100",
                                  "4f43bf5dbc4cb6ecf482d214ceb55a4083248b78eb0b2716d260b14643c2c753", 2),
    "seed/long_term@one_a_day": ("0ace0c9b1e4f63a092108e211f1de24c29cac7ac2b056f7794f8b9f61f5688fc",
                                 "2967a477fc0050327d73a07940bda8c81093f2e1197f6b08a849204a6736b69b", 1),
    "seed/long_term@overnight": ("defbbb83a7e07f8f85aada91bf4e86d186581329aa899f63995a23c93b1a0bc3",
                                 "a9fcb7263671363503f63f6354d1a5ab7cf3027393b93506acbbe4d63380bae7", 1),
    "seed/long_term@stop25": ("b8cda010bc65ae1b22e3586675a1eea3879c1d1528054fb0a78def29257c4ee7",
                              "f18e67d63163f9964ebbbfdab172bbd8a93a021556f22f8adfe04a5192fb910c", 1),
    "seed/long_term@target20": ("4e69b5cce9673869f34fe8175b49786f6d1c6835b66f450ad06de07b7580f64a",
                                "8e3b0a7923105a8895e7019f4d611f486bc9cf64e8eeec289eb9216e0c37514d", 1),
    "seed/long_term@trendhold": ("7ff58e9a043db546d057df505300ed34f364b312b04f0ac10271f1f328f910e4",
                                 "4dcfcb500908c1d4905e324a6c17697b797faca2c7d6086712a60426200a6f45", 1),
    "seed/macd_rsi@base": ("aac672eae19e3ed51523cc6ffe92a3ad376b12290d6be226e4f6a94c6b58cba1",
                           "65d330c5db478031d7c83643e682acfa832af3662a3be67cdf3a5ce667429e6f", 1),
    "seed/macd_rsi@trendhold": ("b9c2ea5120af19fe89cdd714ade165a79960ba0a0ef28980a1f08c6727881471",
                                "2c0b4f56d18cc2b1545eacc0ce4b25e29607d5d48a3e65a66aef75097eb990c2", 1),
    "seed/opening_drive@adx20": ("646fb2509ac13138af2c03602a308d8d8433fa8b50362f4c78366162a70378f8",
                                 "851172f967a5f7a896f7dffbe06d616866672a34a1da2c2272c39b94d5883e87", 3),
    "seed/opening_drive@base": ("338821439b0a42f9b0e9d075711fe5ebadd60b933085a3972f1f8e932a8a18ec",
                                "2101e6a9105daa90f5223c88e93764a05447ecef631df66a7ece847ec2c4eeec", 1),
    "seed/opening_drive@trendhold": ("2fda8b74a13f18e55d6edb70c12a645722d48e4047f15a1dba8007239b70a3d2",
                                     "4b9eed8947a7bad7efcd2272b9c4f1aeb17f5d42802d276b045dab5b7330ba01", 1),
    "seed/signal_desk_macd_cross@base": ("2a56976290366946e7ec96977256fbf1878fd50ce5dad93eb89333cf1225fe05",
                                         "575885c893bbba350e5c8fe1c0f2e1e8062f636401fbae8fe1bd3038f1935590", 1),
    "seed/signal_desk_macd_cross@trendhold": ("e970a6ae98b5b568f93c7ff4b576845514ff1a3339b1f63efdf11c20490334dc",
                                              "5255e1b1e1aaf209d0e4e6763919aac71b25a97394eea84c2c10dc45fcc6e3fe", 1),
    "seed/signal_desk_macd_cross_inverted@base": ("8777d5cf9b40247713ffe796479204679634e358375ac98d58780b1f61a78a0a",
                                                  "62fcdab99e7da1c4405f1ff60ea98993bb8a4b6f226f05088ef6b774d9962c07", 1),
    "seed/signal_desk_mean_reversion@base": ("c0e66ee51efb0741ecf82d35b1be878b85d1931901004ffa1244885c9e067ce8",
                                             "41fca8172e3a68adb4fe6e74b41d54b81171cfc13a3b84a90e86be6b47d512fc", 1),
    "seed/signal_desk_mean_reversion@trendhold": ("f3ef685faf242d7dd1453a8c44a426becfa856fecbd7984e9d783f059f89792b",
                                                  "b11c3980940cbbd8d233399309dc1b4df1acd1ab12a31ce7ebca3b7bb9ee9283", 1),
    "seed/signal_desk_mean_reversion_inverted@base": ("0c00a7778ba716ed4c3dac5ffffc37ff01befa4be139141e18a9f97a76c8bc0c",
                                                      "95955d45b58ec1bf83147e21daf71b884e905b5d498097328603bd9c7ee03882", 1),
    "seed/signal_desk_momentum@base": ("8d009819c64d5a6065fcd753238d8d2c83f07cf0b0899932b635209978ad73b2",
                                       "afdead539db5e6015c0d6415b3bbbf714ebfff3acaef8aacb30f3f00195691ed", 1),
    "seed/signal_desk_momentum@trendhold": ("a09b6ec6491e2b4168e95b5ea3b4e062a2c31f93f9f8177c111997be937966ef",
                                            "5545416a8a0098c4e606d759557623f5b8de328df52c4c6220ec1d8bace8c977", 1),
    "seed/signal_desk_momentum_inverted@base": ("97b1b2a31bc9a082e8bb88b34eab217dae10a7fc0f7b9f3d6cabbc863c98c9a6",
                                                "d43cc7c485cfdf90dfa265fc392f1eb33f90df4a8c13af0a89cf3342a7223258", 1),
    "versions/opening_drive@inverse": ("c4239bb48965e69306abd0cb58fa78db6efdea0ec99dfef85d58294222a0f520",
                                       "48102fe5c75a4fc029ed8fd5383955a43f509825e92d991c8e6351e540555aa4", 1),
}

REASON = ("gap_pct is in the dead family direction_filters_on_tape (overnight drift, opening range); this is one test of one "
          "threshold on the forward replay, on the operator's word. A hypothesis, not a finding.")
RET15 = {"feature": "ret15_pct", "op": ">", "value": -0.4}
RET30 = {"feature": "ret30_pct", "op": "<", "value": 0.6}
GAP = {"feature": "gap_pct", "op": "<", "value": 2.0}


def _arm(condition=None, **over) -> dict:
    """The control's file with one condition added and the version the feature needs: what an arm would be."""
    raw = copy.deepcopy(json.loads((BEFORE / "seed" / "opening_drive@base.json").read_text()))
    raw.update(rule_id="opening_drive@gap_test", status_wanted="observed", vocabulary=4,
               hypothesis="the drive, skipping a big gap up", stated_reason=REASON)
    raw["entry"]["conditions"] = [dict(condition or GAP)]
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
def test_the_vocabulary_knows_four_versions_and_the_newest_is_four():
    assert vocab.VOCABULARY_VERSIONS == (1, 2, 3, 4) and vocab.VOCABULARY_VERSION == 4
    assert vocab.RUNG_SINCE == {"floor_ride": 2}
    assert vocab.FEATURE_SINCE == {"drive_adx5": 3, "ret15_pct": 4, "ret30_pct": 4, "gap_pct": 4}
    assert set(NEW) <= set(vocab.FEATURES)


def test_a_registered_rule_hash_changed_after_vocabulary_4(tmp_path):
    """Every seed and the version file that existed before this change keep their version and their hash: the normalised
    rule is byte for byte what it was on the base commit, and so is the rule hash under one fixed freeze.

    The freeze is the one those files were written for (the acknowledged shadow rows, without this week's trial rows): since the
    registration prep of 24 Nov 2026, ``live_seed_rows()`` also holds the 0.15 stop row, and the base's copy of
    ``long_term@base`` (stop 0.20) is then refused as a control that no longer equals the strategy (wave-5 join, 24 Nov 2026)."""
    seen = {}
    freeze = frozen_for_tests(tmp_path, {"long_term_same_day_only": True, **acknowledged_rows()})
    for folder in ("seed", "versions"):
        for path in sorted((BEFORE / folder).glob("*.json")):
            out = sc.validate_rule(intake.read_rule_file(path), frozen=freeze, dead_families=real_dead_families())
            assert isinstance(out, sc.Rule), (path.stem, getattr(out, "reason", ""))
            body = {k: v for k, v in out.data.items() if k != "frozen_config"}
            seen[f"{folder}/{path.stem}"] = (hashlib.sha256(sc.canonical_json(body).encode()).hexdigest(),
                                             sc.rule_hash({**out.data, "frozen_config": FIXED_FREEZE}), body["vocabulary"])
    assert seen == BASELINE
    assert len(seen) == 23


def test_the_pinned_rule_files_were_not_the_ones_the_base_had():
    """The fixture is a copy of the base's files: 22 seeds and the one version file, and no file with a vocabulary 4."""
    names = {f"{folder}/{p.stem}" for folder in ("seed", "versions") for p in (BEFORE / folder).glob("*.json")}
    assert names == set(BASELINE)
    for path in (BEFORE / "seed").glob("*.json"):
        assert json.loads(path.read_text())["vocabulary"] in (1, 2, 3), path.stem


def test_the_live_seeds_kept_the_version_they_name(tmp_path):
    """The seed folder as it is now (other builds edit it): every file is accepted, and normalises to the version it names
    (a v4 file is one that needs a v4 feature; a seed that names 1 to 3 is not re-read as 4)."""
    freeze = frozen_for_tests(tmp_path, live_seed_rows())
    for path in sorted(SEED_DIR.glob("*.json")):
        raw = intake.read_rule_file(path)
        out = sc.validate_rule(raw, frozen=freeze, dead_families=real_dead_families())
        assert isinstance(out, sc.Rule), (path.stem, getattr(out, "reason", ""))
        assert out.data["vocabulary"] == raw["vocabulary"], path.stem


def test_a_v1_rule_was_written_as_the_newest_version(tmp_path):
    """A file that says vocabulary 1 normalises to 1, not to 4."""
    rule = _ok(json.loads((BEFORE / "seed" / "opening_drive@base.json").read_text()), tmp_path)
    assert rule.data["vocabulary"] == 1
    assert rule.rule_hash == sc.rule_hash({**rule.data, "vocabulary": 1})
    assert rule.rule_hash != sc.rule_hash({**rule.data, "vocabulary": 4})


def test_a_vocabulary_2_and_3_rule_was_re_read_as_a_vocabulary_4_one(tmp_path):
    assert _ok(json.loads((BEFORE / "seed" / "long_term@floor_ride.json").read_text()), tmp_path).data["vocabulary"] == 2
    rule = _ok(json.loads((BEFORE / "seed" / "opening_drive@adx20.json").read_text()), tmp_path,
               dead_families=real_dead_families())
    assert rule.data["vocabulary"] == 3


# ---------------------------------------------------------------------- the feature needs the version
@pytest.mark.parametrize("cond", [RET15, RET30, GAP], ids=NEW)
def test_a_v3_file_used_a_v4_feature(cond, tmp_path):
    for older in (1, 2, 3):
        reason = _refused(_arm(cond, vocabulary=older), tmp_path)
        assert cond["feature"] in reason and "vocabulary 4" in reason and f"vocabulary {older}" in reason, reason


@pytest.mark.parametrize("cond", [RET15, RET30, GAP], ids=NEW)
def test_a_vocabulary_4_file_with_the_feature_was_refused_for_it(cond, tmp_path):
    rule = _ok(_arm(cond), tmp_path, dead_families=real_dead_families())
    assert rule.data["vocabulary"] == 4 and rule.data["entry"]["conditions"] == [cond]


def test_a_vocabulary_4_file_used_an_old_and_a_new_feature_together(tmp_path):
    """The file's version is the newest any of its parts needs: a v3 feature beside a v4 one is a v4 file, and a v4 file
    that has only the v3 feature is the same rule as its v3 original (refused)."""
    both = _arm(entry__conditions=[{"feature": "drive_adx5", "op": ">=", "value": 20.0}, dict(GAP)])
    assert _ok(both, tmp_path, dead_families=real_dead_families()).data["vocabulary"] == 4
    only_old = _arm(entry__conditions=[{"feature": "drive_adx5", "op": ">=", "value": 20.0}])
    reason = _refused(only_old, tmp_path)
    assert "vocabulary 4" in reason and "vocabulary 3" in reason and "one hash" in reason, reason


def test_a_vocabulary_4_file_with_no_new_feature_was_registered_as_a_second_rule(tmp_path):
    """S5 of the 22 Nov review, again for version 4: a v4 file that uses nothing newer than v1 is the same rule as its v1
    original but hashed differently, so the store registered both (two slots, two trials, one piece of evidence judged
    twice). The oldest version that can say what a file says is the only one accepted."""
    for name, oldest in (("opening_drive@base", 1), ("long_term@floor_ride", 2), ("opening_drive@adx20", 3)):
        raw = json.loads((BEFORE / "seed" / f"{name}.json").read_text())
        raw["vocabulary"] = 4
        reason = _refused(raw, tmp_path, dead_families=real_dead_families())
        assert "vocabulary 4" in reason and f"vocabulary {oldest}" in reason and "one hash" in reason, (name, reason)


def test_a_vocabulary_5_file_was_read(tmp_path):
    reason = _refused(_arm(vocabulary=5), tmp_path)
    assert "vocabulary" in reason and "1, 2, 3, 4" in reason
    assert "vocabulary" in _refused(_arm(vocabulary=True), tmp_path)
    assert "vocabulary" in _refused(_arm(vocabulary=0), tmp_path)


@pytest.mark.parametrize("name", NEW)
def test_the_new_features_were_hold_features(name, tmp_path):
    """The three are entry features: refused in ``hold_while``, as adx5 and drive_adx5 are."""
    raw = _arm(exit__on_target=f"hold_while({name} >= 0.0)")
    assert name in _refused(raw, tmp_path)


@pytest.mark.parametrize("name", NEW)
def test_a_grid_value_was_snapped_for_a_new_feature(name, tmp_path):
    spec = vocab.FEATURES[name]
    off = max(spec.grid) + 0.5 if name != "gap_pct" else 2.5
    for bad in (off, 0.05, True, "0.0", float("nan"), float("inf")):
        raw = _arm({"feature": name, "op": ">", "value": bad})
        assert "value" in _refused(raw, tmp_path) or name in _refused(raw, tmp_path), (name, bad)
    whole = _arm({"feature": name, "op": ">", "value": 0})                # a whole 0 is the grid's 0.0
    assert _ok(whole, tmp_path, dead_families=real_dead_families()).data["entry"]["conditions"][0]["value"] == 0.0


@pytest.mark.parametrize("name", NEW)
def test_every_option_of_a_new_feature_makes_a_valid_condition(name, tmp_path):
    spec = vocab.FEATURES[name]
    for op in spec.ops:
        for value in spec.grid:
            _ok(_arm({"feature": name, "op": op, "value": value}), tmp_path)


def test_the_gap_grid_could_not_say_the_gap_of_23_nov():
    """+8.39% on 23 Nov and -4.69% on 4 Nov are the two biggest gaps the recording holds. The grid reaches +-5.0, so ``gap_pct
    >= 5.0`` holds for the first and ``gap_pct <= -3.0`` for the second; a grid that stopped at 3.0 (as ``move_from_open_pct``
    does) could not say either."""
    grid = vocab.FEATURES["gap_pct"].grid
    assert grid[0] == -5.0 and grid[-1] == 5.0 and max(grid) >= 5.0
    from tbot.shadow_learning.rules import features
    assert features.condition_holds({"feature": "gap_pct", "op": ">=", "value": 5.0}, {"gap_pct": 8.39})[0]
    assert features.condition_holds({"feature": "gap_pct", "op": "<=", "value": -3.0}, {"gap_pct": -4.69})[0]
    assert vocab.FEATURES["move_from_open_pct"].grid[-1] == 3.0


# ------------------------------------------------------------------------------- the dead family
@pytest.mark.parametrize("cond", [RET15, RET30, GAP], ids=NEW)
def test_a_gap_rule_escaped_the_dead_family_check(cond, tmp_path):
    """The three features are 1-minute-print direction filters, in direction_filters_on_tape. Without a stated reason the arm
    is refused, with one it is accepted and the note says so. The family file is the operator's list, and it is applied."""
    dead = real_dead_families()
    assert vocab.DEAD_FAMILY_MATCH[FAMILY](_arm(cond))
    reason = _refused(_arm(cond, stated_reason=None), tmp_path, dead_families=dead)
    assert FAMILY in reason and "stated_reason" in reason
    rule = _ok(_arm(cond), tmp_path, dead_families=dead)
    assert FAMILY in " ".join(rule.notes)
    assert dead.matching(rule.data) == [FAMILY]


def test_the_dead_family_predicate_lost_an_old_feature():
    """Extending the predicate did not shrink it: the three it had still match, and so do the three new ones, and a rule
    on neither does not."""
    match = vocab.DEAD_FAMILY_MATCH[FAMILY]
    for name in ("move_from_open_pct", "vwap_gap_pct", "session_range_pos", *NEW):
        rule = {"entry": {"base": "none", "conditions": [{"feature": name, "op": ">", "value": 0.0}]}}
        assert match(rule), name
    for name in ("iv", "delta", "minute_of_day", "adx5"):
        rule = {"entry": {"base": "none", "conditions": [{"feature": name, "op": ">", "value": 0.0}]}}
        assert not match(rule), name


def test_the_learner_could_split_on_a_dead_family_feature():
    """learner.dead_features asks the predicates themselves, so the new features are picked up without an edit there: the
    learner may not split on them, and the variables it may split on are the same four."""
    dead = learner.dead_features()
    assert set(NEW) <= dead
    assert dead == {"rsi5", "macd_hist5", "macd_hist_slope5", "adx5", "drive_adx5", "momentum_regime",
                    "move_from_open_pct", "vwap_gap_pct", "session_range_pos", "minute_of_day", *NEW}
    assert {v.name for v in learner.allowed_variables()} == {"delta", "iv", "dte", "cost"}


def test_a_rule_without_the_features_was_put_in_the_dead_family(tmp_path):
    """The control is in no dead family: adding the features to the predicate did not widen it."""
    base = json.loads((BEFORE / "seed" / "opening_drive@base.json").read_text())
    rule = _ok(base, tmp_path, dead_families=real_dead_families())
    assert real_dead_families().matching(rule.data) == []


# ------------------------------------------------------------------------------------ the store
def test_a_vocabulary_4_rule_registered_and_read_back(tmp_path):
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    path = tmp_path / "arm.json"
    path.write_text(json.dumps(_arm()))
    done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                              trials_json=trials, now=NOW)
    assert isinstance(done, store.Registration), getattr(done, "reason", "")
    back = store.registered_rules(root)
    assert len(back) == 1 and back[0].rule.data["vocabulary"] == 4 and back[0].rule.rule_hash == done.rule_hash
    assert store.status(root, trials_json=trials).stale == (), "a v4 rule must not read back as stale"
    assert store.status(root, trials_json=trials).problems == ()


def test_a_v1_and_a_v4_rule_shared_a_slot(tmp_path):
    """Two different rules: the control (status control, no trial) and the arm (observed, one trial) register side by side."""
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    for name, raw in (("c.json", json.loads((BEFORE / "seed" / "opening_drive@base.json").read_text())),
                      ("a.json", _arm())):
        path = tmp_path / name
        path.write_text(json.dumps(raw))
        done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                                  trials_json=trials, now=NOW)
        assert isinstance(done, store.Registration), (name, getattr(done, "reason", ""))
    status = store.status(root, trials_json=trials)
    assert (status.observed, status.controls) == (1, 1)
    assert status.trial_count.loop_trials == 1, "the control is not a trial; the arm adds one"


# ----------------------------------------------------------------------- the bot does not load it
def test_the_bot_loaded_the_rules_package():
    """``tbot.app`` is the bot's own entry. A fresh interpreter that imports it loads no module of the rule package (the new
    code in ``features.py`` and ``vocabulary.py`` reaches the bot only if something in the bot imports them)."""
    code = "\n".join([
        "import sys, json",
        f"sys.path.insert(0, {str(SRC)!r})",
        "import tbot, tbot.app",
        "names = ['tbot.shadow_learning.rules', 'tbot.research.od_arms']",
        "bad = sorted(m for m in sys.modules if any(m == n or m.startswith(n + '.') for n in names))",
        "print(json.dumps({'file': tbot.__file__, 'bad': bad}))",
    ])
    run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False, timeout=300)
    assert run.returncode == 0, run.stderr
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    assert answer["file"].startswith(str(SRC)), "the child tested another checkout"
    assert answer["bad"] == [], answer["bad"]
