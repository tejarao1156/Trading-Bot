"""``docs/research/long-term-arms-preregistration-2026-11-24.md`` against the code and the files it describes (brief B-REG, 24 Nov 2026).

The note pre-registers four shadow arms of ``long_term`` against the unchanged ``long_term`` (the control, which follows the stop of
15%), the nine controls and the sitting that registers them with the two opening-drive arms. A pre-registration makes a later result
readable only if nothing it fixed can move afterwards. The note fixes the rule files by sha256 and by a SEAL (a commit), the family,
the looks and their level, and the registered identity of each rule; this file reads each of those back from the repository.

**Two states, and nothing in between.** The registered rule hash covers the whole frozen configuration, so it can be pinned only after
the last build that adds a ``DEFAULTS`` key has joined (the long-term profit floor and the SPY and QQQ lane add keys). Until the pin step
the note reads ``"pin_status": "PLACEHOLDER"``, every hash field reads ``PLACEHOLDER`` and the seal is not set; after it the note reads
``PINNED``, no placeholder is left and the seal is a commit. Each test is named after a mistake the note could make.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

from tbot.config import DEFAULTS, OPERATOR_SET_ROWS
from tbot.research import od_arms
from tbot.shadow_learning.rules import bases, intake, stats, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.adapters import JUDGING_TIER
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    live_seed_rows,
    real_dead_families,
    write_trials,
)
from tests.test_opening_drive_arms_preregistration import sealed_differences

ROOT = Path(__file__).resolve().parent.parent
NOTE_RELATIVE = "docs/research/long-term-arms-preregistration-2026-11-24.md"
NOTE = ROOT / NOTE_RELATIVE
FIXTURE = ROOT / "tests" / "fixtures" / "od_arms_freeze_2026_11_22.json"
FENCE = re.compile(r"```json\n(.*?)\n```", re.S)
PLACEHOLDER = "PLACEHOLDER"

SEAL_COMMIT = "SEAL-NOT-SET"
"""The commit that made the note, the pin file and the rule files final. Set by the pin step, in a commit of its own (the
commit after the one that wrote the pins). While the note says PLACEHOLDER it must read ``SEAL-NOT-SET``; once it says PINNED it must
be a commit of this history."""

CONTROL = "long_term@base"
ARM_FIELD = {
    "long_term@stop20": "exit.stop_fraction",
    "long_term@one_lot": "risk.max_open_lots",
    "long_term@floor_ride": "exit.rungs",
    "long_term@dte21": "instrument.dte_max",
}
OTHER_CONTROLS = ("macd_rsi@base", "signal_desk_momentum@base", "signal_desk_momentum_inverted@base",
                  "signal_desk_mean_reversion@base", "signal_desk_mean_reversion_inverted@base",
                  "signal_desk_macd_cross@base", "signal_desk_macd_cross_inverted@base")
STOP_TRIAL = {"long_term_stop_fraction": OPERATOR_SET_ROWS["long_term_stop_fraction"][0]}
"""The settings row the bot runs: 0.15 from 24 Nov 2026 03:05:51 ET, 0.10 from his answer of Thu 26 Nov 2026, 20:40:38 ET (read from
the operator list, the one truth source). The tests put it on top of the fixture, so they read the same before and after the pin step
(which writes it into the fixture)."""

FLOOR_KEYS = {"long_term_profit_floor_enabled": True, "long_term_profit_floor_arm": 0.10, "long_term_profit_floor_level": 0.0}
"""The three ``DEFAULTS`` keys of the profit-floor build (``docs/audit/research/long-term-profit-floor-2026-11-24.md`` 4.6)."""


def _load_script():
    spec = importlib.util.spec_from_file_location("registration_pin_step", ROOT / "scripts" / "registration_pin_step.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module               # a dataclass of the script looks its module up by name
    spec.loader.exec_module(module)
    return module


def _text() -> str:
    return NOTE.read_text(encoding="utf-8")


def _flat() -> str:
    return re.sub(r"\s+", " ", _text())


def _fixed() -> dict:
    blocks = [json.loads(m.group(1)) for m in FENCE.finditer(_text())]
    assert len(blocks) == 1, "the note holds one machine-readable block"
    return blocks[0]


def _freeze(**over) -> FrozenConfig:
    record = json.loads(FIXTURE.read_text(encoding="utf-8"))
    record["values"].update(STOP_TRIAL)
    record["values"].update(over)
    return FrozenConfig.from_record(record)


def _raw(rule_id: str) -> dict:
    path = _script().FAMILY_BY_ID[rule_id].path
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


_SCRIPT = None


def _script():
    global _SCRIPT
    if _SCRIPT is None:
        _SCRIPT = _load_script()
    return _SCRIPT


def _pinned() -> bool:
    return _fixed()["pin_status"] == "PINNED"


# =============================================================================== the block says the family
def test_the_note_block_named_another_family_than_the_files():
    fixed = _fixed()
    assert fixed["control"] == CONTROL and fixed["arms"] == list(ARM_FIELD)
    assert fixed["family_k"] == len(ARM_FIELD) == 4
    assert fixed["tier"] == JUDGING_TIER
    assert fixed["looks"] == [30, 60] and fixed["look_alpha"] == 0.025
    assert fixed["min_arm_lots"] == 30 and fixed["inactive_lots"] == 15
    assert fixed["resamples"] == stats.S6_RESAMPLES == 20000
    assert fixed["seed_prefix"] == "lt-arms-v1|" and fixed["seed_bytes"] == 4
    assert set(fixed["registered"]) == {CONTROL, *ARM_FIELD}
    assert fixed["pin_status"] in {PLACEHOLDER, "PINNED"}


def test_the_looks_of_the_two_families_disagreed():
    """The long-term family reads the same two looks at the same level as the opening-drive family: one rule for both."""
    fixed = _fixed()
    assert tuple(fixed["looks"]) == od_arms.LOOK_SESSIONS and fixed["look_alpha"] == od_arms.LOOK_ALPHA
    assert fixed["min_arm_lots"] == od_arms.MIN_ARM_LOTS and fixed["inactive_lots"] == od_arms.INACTIVE_LOTS
    assert fixed["resamples"] == od_arms.RESAMPLES and fixed["seed_bytes"] == 4


def test_the_family_list_of_the_script_was_not_the_notes():
    """The pin step registers fifteen files in one order: nine controls, then the opening-drive arms, then these four."""
    script = _script()
    members = script.FAMILY
    assert next(m.rule_id for m in members if m.role == "control") == CONTROL
    assert sum(1 for m in members if m.role == "control") == 9 and sum(1 for m in members if m.role == "arm") == 6
    assert [m.role for m in members] == ["control"] * 9 + ["arm"] * 6, "an arm was listed before a control"
    assert [m.rule_id for m in members if m.control == CONTROL] == list(ARM_FIELD)
    assert [m.rule_id for m in members if m.control == od_arms.CONTROL_ID] == list(od_arms.ARM_IDS)
    assert {m.rule_id for m in members if m.role == "control"} == {CONTROL, od_arms.CONTROL_ID, *OTHER_CONTROLS}
    for member in members:
        assert (ROOT / member.path).is_file(), member.path
        assert json.loads((ROOT / member.path).read_text(encoding="utf-8"))["rule_id"] == member.rule_id


# =============================================================================== one field, two exit arms
@pytest.mark.parametrize("arm", list(ARM_FIELD))
def test_an_arm_differed_from_the_control_in_the_wrong_number_of_fields(arm):
    diffs = od_arms.field_differences(_raw(arm), _raw(CONTROL))
    assert diffs == [ARM_FIELD[arm]], (arm, diffs)


def test_a_long_term_arm_differed_from_the_new_control_in_two_fields():
    """24 Nov 2026 03:05:51 ET: the control moved to a stop of 15% and ``@dte21`` and ``@floor_ride`` still said 20%, so each
    differed from it in two fields (``@floor_ride`` in the stop and the rungs, with the vocabulary version the format forces). Put the
    old stop back and the check finds it. The same mistake came back on 26 Nov 2026 (LONG-TERM-STOP-10): the control moved to 10% and
    an arm still saying the 15% trial differs from it in two fields too."""
    for arm in ("long_term@dte21", "long_term@floor_ride"):
        for old_stop in (0.2, 0.15):
            old = copy.deepcopy(_raw(arm))
            old["exit"]["stop_fraction"] = old_stop
            diffs = od_arms.field_differences(old, _raw(CONTROL))
            assert "exit.stop_fraction" in diffs and len(diffs) == 2, (arm, old_stop, diffs)


def test_a_two_exit_arm_family_became_three():
    """The research ledger allows at most two exit arms on an entry that has not passed Half B. The family holds exactly two."""
    exits = [arm for arm, field in ARM_FIELD.items() if field.startswith("exit.")]
    assert exits == ["long_term@stop20", "long_term@floor_ride"]
    for arm in ARM_FIELD:
        if arm not in exits:
            assert not any(path.startswith("exit.") for path in od_arms.field_differences(_raw(arm), _raw(CONTROL)))


# =============================================================================== the seed files and their hashes
def _final_sealed() -> dict:
    return {path: digest for path, digest in _fixed()["sealed"].items() if digest != PLACEHOLDER}


def test_a_sealed_file_changed_after_the_note():
    """Each file the note seals has the sha256 the note says. A placeholder is allowed only for the two files the pin step writes."""
    sealed = _fixed()["sealed"]
    placeholders = sorted(path for path, digest in sealed.items() if digest == PLACEHOLDER)
    if _pinned():
        assert placeholders == []
    else:
        assert placeholders == ["docs/research/registration-pins-2026-11-24.txt", "tests/fixtures/od_arms_freeze_2026_11_22.json"]
    expected = {f"rules/seed/{rid}.json" for rid in (CONTROL, *ARM_FIELD, *OTHER_CONTROLS)}
    assert expected <= set(sealed)
    for relative, digest in _final_sealed().items():
        assert re.fullmatch(r"[0-9a-f]{64}", digest), relative
        assert hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == digest, (
            f"{relative} changed after the pre-registration was written: a changed file is a new pre-registration with a new trial")


def test_the_pinned_blocks_hash_was_not_the_rules_blocks():
    """The blocks hash does not depend on the freeze: it is final now, in both states."""
    registered = _fixed()["registered"]
    for rule_id in (CONTROL, *ARM_FIELD):
        rule = sc.validate_rule(_raw(rule_id), frozen=_freeze(), dead_families=real_dead_families())
        assert isinstance(rule, sc.Rule), (rule_id, getattr(rule, "reason", ""))
        assert od_arms.blocks_sha256(rule.data) == registered[rule_id]["blocks_sha256"], rule_id
        assert registered[rule_id]["version"] == 1 == rule.version


def test_the_pin_state_was_half_done():
    """PLACEHOLDER means every hash field, the two sealed placeholders and the seal are all unset; PINNED means none is."""
    fixed = _fixed()
    hashes = [item["rule_hash"] for item in fixed["registered"].values()]
    if fixed["pin_status"] == PLACEHOLDER:
        assert hashes == [PLACEHOLDER] * 5
        assert SEAL_COMMIT == "SEAL-NOT-SET"
        assert "## 11. Addendum slot: the pin step of the registration sitting\n\nNot yet written." in _text()
        assert not (ROOT / fixed["pin_file"]).exists(), "a pin file exists beside a note that says it is not pinned"
    else:
        assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes), hashes
        assert re.fullmatch(r"[0-9a-f]{40}", SEAL_COMMIT), "the note is pinned and the seal was never set"
        assert "Not yet written." not in _text()
        assert (ROOT / fixed["pin_file"]).is_file()


def test_the_pinned_hash_was_not_the_one_the_tool_computes():
    """Pinned state only: the registered rule hash of each file under the fixture (the freeze of the sitting, as it is, with no
    override) is the pin, the pin file's line and the pin of the opening-drive reader for its three files."""
    if not _pinned():
        pytest.skip("the note says PLACEHOLDER: the pin step has not run, so there is no hash to compare (the pin step's own check "
                    "fails on this state)")
    freeze = FrozenConfig.from_record(json.loads(FIXTURE.read_text(encoding="utf-8")))
    registered = _fixed()["registered"]
    lines = {parts[0]: parts[1] for parts in (line.split() for line in (ROOT / _fixed()["pin_file"]).read_text().splitlines())}
    for rule_id, pin in registered.items():
        rule = sc.validate_rule(_raw(rule_id), frozen=freeze, dead_families=real_dead_families())
        assert isinstance(rule, sc.Rule), (rule_id, getattr(rule, "reason", ""))
        assert rule.rule_hash == pin["rule_hash"] == lines[rule_id], rule_id
    for rule_id, expected in od_arms.PREREGISTERED.items():
        assert lines[rule_id] == expected.rule_hash, rule_id
    assert hashlib.sha256((ROOT / _fixed()["pin_file"]).read_bytes()).hexdigest() == _fixed()["sealed"][_fixed()["pin_file"]]


def test_a_sealed_file_changed_after_the_seal():
    """Pinned state only: the sealed files and the note equal their version in the seal commit."""
    if not _pinned():
        pytest.skip("not pinned: no seal to read")
    from tests.test_opening_drive_arms_preregistration import _git
    if _git("rev-parse", "--git-dir") is None:
        pytest.skip("no git history here (an export): the seal cannot be read")
    kind = _git("cat-file", "-t", SEAL_COMMIT)
    assert kind is not None and kind.strip() == b"commit", f"the seal commit {SEAL_COMMIT} is not in this history"
    files = [*sorted(_fixed()["sealed"]), NOTE_RELATIVE]
    assert sealed_differences(SEAL_COMMIT, files, ROOT) == []


# =============================================================================== the control under the freeze
def test_the_long_term_control_was_refused_under_the_new_stop_row():
    """The control is accepted under the live stop of 10% (the row of 26 Nov 2026) and refused under the old 20% and under the 15% of
    24 to 26 Nov, naming the field."""
    ok = sc.validate_rule(_raw(CONTROL), frozen=_freeze(), dead_families=real_dead_families())
    assert isinstance(ok, sc.Rule), getattr(ok, "reason", "")
    for old_stop in (0.20, 0.15):
        refused = sc.validate_rule(_raw(CONTROL), frozen=_freeze(long_term_stop_fraction=old_stop),
                                   dead_families=real_dead_families())
        assert isinstance(refused, sc.Refusal) and "stop_fraction" in refused.reason, old_stop
    assert STOP_TRIAL["long_term_stop_fraction"] == 0.10


def test_the_control_was_refused_once_the_profit_floor_keys_joined_defaults(tmp_path, monkeypatch):
    """The profit-floor build adds three ``DEFAULTS`` keys. The control's blocks are derived from named settings, so they do not
    read them: the control still validates, says no floor rung, and every arm still differs from it in one field. If the build
    ever makes the strategy blocks read a floor key, this fails and the note's section 2 must be read again."""
    for key, value in FLOOR_KEYS.items():
        monkeypatch.setitem(DEFAULTS, key, value)
    rows = live_seed_rows()
    freeze = frozen_for_tests(tmp_path, rows)
    for key, value in FLOOR_KEYS.items():
        # E2 (25 Nov 2026): a settings row outranks the built-in value, and the live rows now hold the floor's level 0.05
        # (``OPERATOR_SET_ROWS``), so the freeze takes the row where there is one and the built-in value where there is none.
        assert freeze[key] == rows.get(key, value), "the freeze did not take the new key"
    assert freeze["long_term_profit_floor_level"] == 0.05, "the live rows no longer hold the operator's floor level"
    dead = real_dead_families()
    control = sc.validate_rule(_raw(CONTROL), frozen=freeze, dead_families=dead)
    assert isinstance(control, sc.Rule), getattr(control, "reason", "")
    blocks = bases.base_blocks("long_term", freeze)
    assert blocks is not None and blocks["exit"]["rungs"] == [{"kind": "target", "fraction": "base"}]
    assert blocks["exit"] == control.data["exit"], "the control's exit no longer equals the strategy's"
    for arm in ARM_FIELD:
        rule = sc.validate_rule(_raw(arm), frozen=freeze, dead_families=dead)
        assert isinstance(rule, sc.Rule), (arm, getattr(rule, "reason", ""))
    assert "has no profit floor" in _flat()


def test_a_freeze_without_a_floor_level_row_did_not_read_the_built_in_level(tmp_path, monkeypatch):
    """Review note 3 of E2 (25 Nov 2026). Since the live rows hold the floor's level 0.05, the test above reads the ROW and the built-in
    value is masked: it no longer exercises the ``DEFAULTS`` path for the level key. With no settings row for the key the freeze takes
    the built-in level (0.0, the price paid itself), and a patched built-in level shows through; with the row it takes the row."""
    key = "long_term_profit_floor_level"
    without = {k: v for k, v in live_seed_rows().items() if k != key}
    assert key not in without and live_seed_rows()[key] == 0.05, "the premise: the live rows hold the level, this copy does not"
    assert frozen_for_tests(tmp_path, without)[key] == DEFAULTS[key] == 0.0, "no row: the freeze must hold the built-in level"
    monkeypatch.setitem(DEFAULTS, key, 0.03)
    assert frozen_for_tests(tmp_path, without)[key] == 0.03, "a changed built-in level did not reach the freeze"
    assert frozen_for_tests(tmp_path, live_seed_rows())[key] == 0.05, "a settings row must outrank the built-in level"


# =============================================================================== the sitting, in a scratch registry
def _submit(tmp_path, root, trials, raw: dict, frozen: FrozenConfig, name: str):
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(raw))
    done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(), trials_json=trials, now=NOW)
    assert isinstance(done, store.Registration), (name, getattr(done, "reason", ""))
    return done


def _sitting(tmp_path, *, freezes: dict | None = None):
    """The registry as the sitting leaves it, in a scratch folder: the older version 1 of the fade arm (frozen on 19 Nov, another
    freeze) and a trial file of 86 rows, then the fifteen files in the order of the script under one freeze."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    root, trials = tmp_path / "rules", write_trials(tmp_path, 86)
    other = "opening_drive@inverse"
    v1 = _raw(other)
    v1.update(version=1, parent=None)
    v1_hash = _submit(tmp_path, root, trials, v1, _freeze(max_chain_staleness_s=1200, macd_rsi_rsi_low=45.0), "fade-v1").rule_hash
    before = store.status(root, trials_json=trials)
    regs = {}
    freezes = freezes or {}
    for member in _script().FAMILY:
        raw = _raw(member.rule_id)
        if member.rule_id == other:
            raw["parent"] = v1_hash
        regs[member.rule_id] = _submit(tmp_path, root, trials, raw, freezes.get(member.rule_id) or _freeze(), member.rule_id)
    return root, trials, before, regs


def test_the_trial_count_after_the_family_was_not_the_brief(tmp_path):
    """Fifteen files, one freeze: the nine controls add no trial, the six arms add six (version 2 of the fade arm is one of the six),
    the observed slots grow by five (version 2 takes the slot of version 1), the candidate slots do not move. On the live registry
    (8 observed, trial count 94) that is 13 of 20 and 100."""
    root, trials, before, regs = _sitting(tmp_path)
    after = store.status(root, trials_json=trials)
    assert len(regs) == 15 and all(isinstance(r, store.Registration) for r in regs.values())
    assert after.controls - before.controls == 9
    assert after.trial_count.loop_trials - before.trial_count.loop_trials == 6
    assert after.trial_count.total - before.trial_count.total == 6
    assert after.observed - before.observed == 5
    assert after.candidates == before.candidates
    assert after.problems == () and after.orphans == ()
    assert 8 + (after.observed - before.observed) == 13 and 94 + (after.trial_count.total - before.trial_count.total) == 100
    assert not [r for r, reg in regs.items() if reg.counted and r in {m.rule_id for m in _script().FAMILY if m.role == "control"}]


def test_the_observed_cap_was_exceeded_by_the_family(tmp_path):
    """13 of 20 on the live registry: the family fits with seven slots to spare."""
    assert store.MAX_OBSERVED >= 8 + 5 and store.MAX_OBSERVED - (8 + 5) == 7


def test_the_family_registered_under_two_freezes(tmp_path):
    """An arm registered under another freeze than its control is not a one-field test: the reader's freeze check finds it, and
    finds nothing when the family was registered in one sitting."""
    root, _trials, _before, _regs = _sitting(tmp_path / "one")
    for arm in ARM_FIELD:
        assert od_arms.freeze_difference(root, arm, CONTROL) is None, arm
    root2, *_ = _sitting(tmp_path / "two", freezes={"long_term@stop20": _freeze(max_dte=60)})
    found = od_arms.freeze_difference(root2, "long_term@stop20", CONTROL)
    assert found is not None and "values.max_dte" in found
    for arm in ("long_term@one_lot", "long_term@floor_ride", "long_term@dte21"):
        assert od_arms.freeze_difference(root2, arm, CONTROL) is None, arm


def test_a_long_term_control_registered_later_ended_the_pairing(tmp_path):
    """The loop replays only the newest version of a rule id: a second control version (a second freeze) takes the first away.
    The note says so before the sitting; this test pins the store's rule that the statement rests on."""
    root, trials, _before, regs = _sitting(tmp_path)
    from tbot.shadow_learning.rules.research import nightly

    opens = NOW + dt.timedelta(days=1)
    before = [r for r in nightly.active_at(nightly.load_registry(root), opens, set()) if r.rule.rule_id == CONTROL]
    assert [r.rule.version for r in before] == [1]
    again = _raw(CONTROL)
    again["version"], again["parent"] = 2, regs[CONTROL].rule_hash
    done = _submit(tmp_path, root, trials, again, _freeze(max_dte=60), "control-v2")
    assert done.version == 2
    after = [r for r in nightly.active_at(nightly.load_registry(root), opens, set()) if r.rule.rule_id == CONTROL]
    assert [r.rule.version for r in after] == [2], "only the newest version of the control is replayed"
    assert "A later control version ends this family's pairing" in _flat()


# =============================================================================== the looks, simulated for four arms
def test_the_family_error_of_four_arms_was_not_five_percent():
    """Null arms (iid normal paired differences), FOUR arms, the one-sided t of the first 30 and of the first 60 sessions, Holm at
    0.025 over four arms at each look (the smallest p at most 0.00625). The two looks together stay under 0.05; reading the same
    rule every night from the 30th to the 60th session at 0.05 Holm did not. These are the numbers the note quotes."""
    rng = np.random.default_rng(20261124)
    sims, arms, length = 40_000, len(ARM_FIELD), 60
    x = rng.standard_normal((sims, arms, length))

    def t_at(n: int) -> np.ndarray:
        part = x[:, :, :n]
        return part.mean(axis=2) / (part.std(axis=2, ddof=1) / np.sqrt(n))

    per_look = _fixed()["look_alpha"] / arms
    crosses = [(t_at(n) >= stats.student_t_quantile(1.0 - per_look, n - 1)).any(axis=1) for n in _fixed()["looks"]]
    two_looks = float((crosses[0] | crosses[1]).mean())
    first = float(crosses[0].mean())
    def every_night(alpha: float) -> float:
        daily = np.zeros(sims, dtype=bool)
        for n in range(30, length + 1):
            daily |= (t_at(n) >= stats.student_t_quantile(1.0 - alpha / arms, n - 1)).any(axis=1)
        return float(daily.mean())

    same_level, at_five = every_night(_fixed()["look_alpha"]), every_night(0.05)       # S-4 (c) of the review: both numbers
    assert 0.020 <= first <= 0.030, first
    assert 0.035 <= two_looks <= 0.050, two_looks
    assert 0.075 <= same_level <= 0.10, same_level                                      # the note: about 0.087
    assert at_five > 0.10, at_five                                                      # the note: about 0.15
    assert two_looks < same_level / 1.5 and two_looks < at_five / 2


# =============================================================================== what the note says
def test_the_note_dropped_a_sentence_the_pre_registration_stands_on():
    flat = _flat()
    for sentence in (
        "about 0.044 for the two looks together", "about 0.15", "The level is 0.025 at each look", "exactly two looks",
        "between looks: not judged", "**K = 4**", "**about 0.087** if the rule were read every night", "**about 0.15** if it were read every night at 0.05", "**The control has no profit floor, and it is not the whole live exit.**",
        "**The loop does not test the floor.**", "**A later control version ends this family's pairing.**",
        "**No correction across families.**", "exactly **two exit arms**", "**One freeze, one sitting.**",
        "A judged session where the rule opened no lot and carried nothing counts as 0.00 for that rule",
        "first paired session is **Wed 25 Nov 2026**", "**Fri 8 Jan 2027**", "**Tue 23 Feb 2027**",
        "is **not built by this preparation**", "This note **registers nothing**", "**No edge.**",
        # the fix round of the review REG (S-2, S-3, S-5, S-6)
        "**Which pre-registration governs `@dte21` and `@floor_ride`.**", "**None of its files was ever registered.**",
        "each is a NEW TRIAL", "Holm over the four arms at each of two looks at 0.025", "this note governs",
        "**What that does to the `@stop20` question.**", "a path that the live strategy no longer has",
        "**It must be built and tested before the first look, the 30th paired judged session: Fri 8 Jan 2027 (Thu 7 Jan 2027 if Tue 24 Nov counts)",
        "sealed with no code that computes them", "is KEPT and K stays 4", "That the statistic is tested: no code computes it yet",
        "That a result of an arm transfers to the live strategy: the control has no profit floor",
        "the other shadow tests of the 03:10:02 ET table and the 03:14:49 ET recap",
    ):
        assert sentence in flat, sentence


def test_the_words_were_not_the_operators():
    """Each quotation is a message of his, copied from the session transcript on 24 Nov 2026 (the 23 Nov one checked there too)."""
    flat = _flat()
    for words in (
        "Second thing is that so we have the loss percentage of 20%, right? We have to get down to 10%. And the profit will be same 15%.",
        "So I want to go with the 10% stop loss. And let's try it for this week of 10% stop loss, and later what all rules we are changing.",
        "So that once I give approval, then you can start implementing.",
        "Maybe let's have the stop loss of 15%, not 20%.", "I'm good with what all you suggested.",
        "I want these rules to be added. by tomorrow morning open.",
    ):
        assert words in flat, words
    for stamp in ("23 Nov 13:50:17 ET", "24 Nov 02:58:33 ET", "24 Nov 03:01:29 ET", "24 Nov 03:04:26 ET", "24 Nov 03:13:23 ET"):
        assert stamp in flat, stamp
    assert "That is a reading, not his sentence." in flat
    # the bot's own words he answered, and its promise of 03:14:49 ET (the lesson of 19 Nov: a promise of the bot decides the reading)
    for words in ("Ready by 09:30 today: item 1 (the 10% stop), items 3 and 4, and item 2 once you run the two commands.",
                  "I'll register them right after the restart so today's session counts.",
                  "a 20%-stop copy, to judge your 10% choice; the shorter-expiry rule (14 to 21 days); and the rule that rides past +15% with a floor"):
        assert words in flat, words
    assert "is NOT in item 3 of the 03:02:18 ET message" in flat and "the evidence for `@one_lot` is that reading and no more" in flat


def test_the_notes_dates_were_not_the_calendars():
    """The 30th and the 60th session after Wed 25 Nov, from the exchange calendar (Thu 26 Nov closed, Fri 27 Nov and Thu 24 Dec close
    early, Fri 25 Dec, Fri 1 Jan and Mon 18 Jan closed), and the two verdict dates if every file is registered before the open of Tue 24 Nov."""
    from tbot.market_calendar import session_for

    def nth(first: dt.date, n: int) -> dt.date:
        day, count = first, 0
        while True:
            if session_for(day) is not None:
                count += 1
                if count == n:
                    return day
            day += dt.timedelta(days=1)

    assert nth(dt.date(2026, 11, 25), 30) == dt.date(2027, 1, 8) and nth(dt.date(2026, 11, 25), 60) == dt.date(2027, 2, 23)
    assert nth(dt.date(2026, 11, 24), 30) == dt.date(2027, 1, 7) and nth(dt.date(2026, 11, 24), 60) == dt.date(2027, 2, 22)
    flat = _flat()
    assert "Thu 7 Jan 2027 and Mon 22 Feb" in flat or "Thu 7 Jan and Mon 22 Feb" in flat


# =============================================================================== the fix round (review REG, 24 Nov 2026)
def test_the_header_of_the_note_said_not_pinned_when_it_was_pinned():
    """S-1: the line that says whether the note is pinned must agree with ``pin_status``; ``apply`` flips both (a test of the script
    holds that). One line starts '**State of this note:'."""
    script = _script()
    text = _text()
    assert len(script.STATE_LINE.findall(text)) == 1
    state = script.note_state(text)
    assert state == ("PREPARED" if _fixed()["pin_status"] == PLACEHOLDER else "PINNED")
    assert ("NOT PINNED" in text) is (state == "PREPARED")


def test_the_two_notes_that_name_the_same_arms_did_not_say_which_governs():
    """S-2: the 21 Nov addendum pre-registered ``@dte21`` and ``@floor_ride`` under m = 23; this note re-registers them. The words
    this note quotes from the addendum are in it, and none of the three files of the addendum is a registered rule of the family
    except the two this note re-versions."""
    addendum = (ROOT / "docs" / "research" / "arms-preregistration-2026-11-21.md").read_text(encoding="utf-8")
    flat_addendum = re.sub(r"\s+", " ", addendum)
    assert "**m = 23**" in flat_addendum and "0.05 / 23 = **0.00217**" in flat_addendum
    assert "The Holm family is a convention for the labels of these notes." in flat_addendum
    assert "a convention for the labels of these notes" in _flat()
    assert "arms-preregistration-2026-11-21.md" in _flat() and "m = 23" in _flat()
    assert "long_term@stop25" not in _fixed()["arms"]


def test_the_count_of_the_seeds_and_the_controls_in_the_note_was_wrong():
    """S-4 (a) and (b): five long_term seeds are outside the family (ten long_term seeds: the control, the four arms and these five);
    eight controls other than ``long_term@base`` (``opening_drive@base``, ``macd_rsi@base`` and six desk streams)."""
    long_term = {p.stem for p in (ROOT / "rules" / "seed").glob("long_term@*.json")}
    outside = long_term - {CONTROL, *ARM_FIELD}
    assert outside == {"long_term@stop25", "long_term@target20", "long_term@overnight", "long_term@trendhold", "long_term@one_a_day"}
    flat = _flat()
    assert "The five unregistered `long_term` seeds (`@stop25`, `@target20`, `@overnight`, `@trendhold`, `@one_a_day`)" in flat
    controls = [m.rule_id for m in _script().FAMILY if m.role == "control" and m.rule_id != CONTROL]
    assert len(controls) == 8 and set(controls) == {od_arms.CONTROL_ID, *OTHER_CONTROLS}
    assert "The hashes of the eight controls other than `long_term@base`" in flat
    assert "six unregistered" not in flat and "other six controls" not in flat


def test_the_sd_and_the_smallest_difference_of_the_power_paragraph_were_wrong():
    """S-4 (minor): the sd of +155, +275, -145 is $216 and 2.486 sd / sqrt(30) is $98."""
    import statistics
    sd = statistics.stdev([155, 275, -145])
    assert round(sd) == 216 and round(2.486 * sd / 30 ** 0.5) == 98
    flat = _flat()
    assert "(mean +$95, sd about $216)" in flat and "is about $98 a session" in flat
