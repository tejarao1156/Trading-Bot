"""The identity, the freeze and the files of the opening-drive arms, read by ``tbot.research.od_arms`` (S2, S3, S5, B1 of the review).

The reader says which rule, version and hash it read, compares them with the pre-registered ones and refuses a mismatch; it
checks that the control, the ADX arm and the fade arm were registered under ONE freeze (on by default, with a label when it is
not checked); it checks that the registered arm differs from the registered control in one field (the freeze stripped first);
and the registered hashes it expects are the ones the tool computes from the files that will be registered. Every test is named
after a mistake the reader could make. The registries here are scratch copies built under ``tmp_path``.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys

from tbot.research import od_arms
from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tests._od_arms_support import (
    ARM,
    CONTROL,
    OTHER,
    ROOT,
    SEED,
    VERSIONS,
    build,
    lot,
    row,
    winner,
)
from tests._rule_loop_support import NOW, real_dead_families, write_trials

FREEZE = json.loads((ROOT / "tests" / "fixtures" / "od_arms_freeze_2026_11_22.json").read_text())
FILES = {CONTROL: SEED / f"{CONTROL}.json", ARM: SEED / f"{ARM}.json", OTHER: VERSIONS / f"{OTHER}.json"}
V1_HASH = "1a84c1b40cc4e265fba119d9d994c2385cb1354986641f1bc4cb7f6fe267e4a4"


def _freeze(**over) -> FrozenConfig:
    record = copy.deepcopy(FREEZE)
    record["values"].update(over)
    return FrozenConfig.from_record(record)


def _raw(rule_id: str, **over) -> dict:
    raw = json.loads(FILES[rule_id].read_text())
    raw.update(over)
    return raw


def _submit(tmp_path, root, trials, raw: dict, frozen: FrozenConfig, name: str):
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(raw))
    done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(), trials_json=trials, now=NOW)
    assert isinstance(done, store.Registration), (name, getattr(done, "reason", ""))
    return done


def _register_family(tmp_path, *, freezes: dict | None = None, adx_raw: dict | None = None, with_v1: bool = True):
    """The registry as Monday evening leaves it: the fade arm's version 1 (frozen on 19 Nov, another freeze) registered
    earlier, then the control, the ADX arm and the NEW version of the fade arm under one freeze.
    ``freezes`` maps a rule id to its own freeze (a rule registered on another day)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    freezes = freezes or {}
    regs = {}
    v1_hash = V1_HASH
    if with_v1:
        v1 = _raw(OTHER, version=1, parent=None)
        v1_hash = _submit(tmp_path, root, trials, v1, _freeze(max_chain_staleness_s=1200, macd_rsi_rsi_low=45.0),
                          "fade-v1").rule_hash
    for rule_id in (CONTROL, ARM, OTHER):
        raw = _raw(rule_id)
        if rule_id == ARM and adx_raw:
            raw = adx_raw
        if rule_id == OTHER:
            raw["parent"] = v1_hash
        regs[rule_id] = _submit(tmp_path, root, trials, raw, freezes.get(rule_id) or _freeze(), rule_id.split("@")[1])
    return root, regs


def _rows_for(regs, *, n: int = 30, versions: dict | None = None):
    versions = versions or {}
    rows, lots = [], []
    for i in range(n):
        for rule_id, net in ((ARM, 20.0 + i % 5), (OTHER, 12.0 + i % 3), (CONTROL, 8.0)):
            reg = regs[rule_id]
            rows.append(row(rule_id, i, net, version=versions.get(rule_id, reg.version), rule_hash=reg.rule_hash,
                            s=3.0, r=2.0, lots=1))
            if rule_id != CONTROL:
                lots += lot(rule_id, i, 1, version=versions.get(rule_id, reg.version))
    return rows, lots


def _lines(db, root, **kw) -> str:
    return "\n".join(od_arms.report_lines(db, rules_root=root, repo_root=ROOT, **kw))


# ================================================================== S5: the hash the reader expects
def test_the_registered_hash_was_not_the_one_the_note_pinned(tmp_path):
    """The three files, registered by the real tool under the freeze of 22 Nov (``tests/fixtures/od_arms_freeze_2026_11_22.json``),
    get exactly the hashes ``od_arms.PREREGISTERED`` holds. The fixture is the freeze ``rule_loop.py register`` built from the live
    settings on 22 Nov at 15:3x ET."""
    _root, regs = _register_family(tmp_path)
    for rule_id, reg in regs.items():
        want = od_arms.PREREGISTERED[rule_id]
        assert reg.rule_hash == want.rule_hash, rule_id
        assert reg.version == want.version, rule_id


def test_the_pinned_blocks_hash_was_not_the_rules_blocks():
    """The blocks hash does not depend on the freeze: it is the hash of the vocabulary, the entry, the instrument, the exit and the
    risk of the rule, whatever the settings of the day. It is what the registered rule must still be if the freeze moved."""
    for rule_id, path in FILES.items():
        rule = sc.validate_rule(intake.read_rule_file(path), frozen=_freeze(), dead_families=real_dead_families())
        assert isinstance(rule, sc.Rule), (rule_id, getattr(rule, "reason", ""))
        assert od_arms.blocks_sha256(rule.data) == od_arms.PREREGISTERED[rule_id].blocks_sha256, rule_id


def test_the_fade_file_named_a_parent_that_is_not_the_registered_version_one():
    raw = json.loads(FILES[OTHER].read_text())
    assert raw["version"] == 2 and raw["parent"] == V1_HASH and raw["rule_id"] == OTHER
    assert od_arms.PREREGISTERED[OTHER].version == 2


def test_a_new_version_of_a_registered_rule_could_not_be_registered(tmp_path):
    """The tool takes a new version of a registered rule when its parent is the hash of the version it replaces, and refuses
    one with another parent."""
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    v1 = _submit(tmp_path, root, trials, _raw(OTHER, version=1, parent=None), _freeze(macd_rsi_rsi_low=45.0), "v1")
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps(_raw(OTHER, parent="0" * 64)))
    refused = intake.submit_file(wrong, root=root, frozen=_freeze(), dead_families=real_dead_families(), trials_json=trials, now=NOW)
    assert not isinstance(refused, store.Registration) and "parent" in refused.reason
    done = _submit(tmp_path, root, trials, _raw(OTHER, parent=v1.rule_hash), _freeze(), "v2")
    assert done.version == 2 and done.rule_hash != v1.rule_hash


# ============================================================ S2: one freeze, on by default
def test_the_fade_arm_was_read_under_another_freeze(tmp_path):
    """The first design left the fade arm on the freeze of 19 Nov: seven keys differ from the control's, and the check was an
    opt-in line. Now the control, the ADX arm and a new version of the fade arm are registered together; the reader reads that
    version, and a registry where one of them was frozen on another day is REFUSED, not footnoted."""
    root, regs = _register_family(tmp_path / "same")
    rows, lots = _rows_for(regs)
    out = _lines(build(tmp_path / "same-db", rows, lots), root)
    assert out.count("registered under the same freeze as the control") == 2
    assert "FREEZE DIFFERS" not in out and "REFUSED" not in out and "LOOK 1: PASS" in out

    root2, regs2 = _register_family(tmp_path / "differ", freezes={OTHER: _freeze(max_chain_staleness_s=1200)})
    rows2, lots2 = _rows_for(regs2)
    out2 = _lines(build(tmp_path / "differ-db", rows2, lots2), root2)
    assert "FREEZE DIFFERS" in out2 and "max_chain_staleness_s" in out2 and "not a one-field test" in out2
    assert out2.count("REFUSED") >= 1
    block = out2[out2.index(f"{OTHER} against"):]
    assert "LOOK 1" not in block.splitlines()[0] and "REFUSED" in block.splitlines()[0]
    assert "LOOK 1: PASS" in out2[out2.index(f"{ARM} against"):out2.index(f"{OTHER} against")], "the arm on the same freeze is read"
    assert "One field (registered files): ok" in block and "frozen_config" not in out2, \
        "a freeze difference is the freeze check's finding, not a second field of the arm"
    # the freeze alone refuses: the identity (hash and blocks) of the fade arm is made to match what was registered
    reg = regs2[OTHER]
    rule = next(r.rule for r in store.registered_rules(root2) if r.rule.rule_id == OTHER and r.rule.version == 2)
    pinned = {**od_arms.PREREGISTERED, OTHER: od_arms.Expected(2, reg.rule_hash, od_arms.blocks_sha256(rule.data))}
    only_freeze = _lines(build(tmp_path / "differ-db2", rows2, lots2), root2, expected=pinned)
    head = only_freeze[only_freeze.index(f"{OTHER} against"):].splitlines()[0]
    assert head.startswith(f"{OTHER} against {CONTROL}: REFUSED") and "another freeze" in head, head
    assert "rule hash differs" not in head and "blocks differ" not in head.lower()


def test_the_freeze_check_was_opt_in(tmp_path):
    """With no registry given the reader does not stay silent: every label says the freeze was not checked."""
    _root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs)
    db = build(tmp_path / "db", rows, lots)
    out = "\n".join(od_arms.report_lines(db))
    assert out.count("[UNCHECKED FREEZE]") >= 2 and "UNCHECKED FREEZE" in out
    unregistered = "\n".join(od_arms.report_lines(db, rules_root=tmp_path / "nothing", repo_root=ROOT))
    assert "UNCHECKED FREEZE" in unregistered and "no registry" in unregistered


def test_the_script_took_the_freeze_check_as_an_option(tmp_path):
    """The command checks the registry by default (``~/.trading-bot/rules``): with a HOME that holds none it prints
    UNCHECKED FREEZE; with a registry given by ``--rules-root`` it prints the freeze line without any other flag."""
    root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs)
    db = build(tmp_path / "db", rows, lots)
    home = tmp_path / "home"
    home.mkdir()
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    script = ROOT / "scripts" / "od_arms_report.py"
    bare = subprocess.run([sys.executable, "-I", str(script), "--db", str(db)], capture_output=True, text=True, env=env, check=False, timeout=300)
    assert bare.returncode == 0, bare.stderr
    assert "UNCHECKED FREEZE" in bare.stdout
    full = subprocess.run([sys.executable, "-I", str(script), "--db", str(db), "--rules-root", str(root)], capture_output=True,
                          text=True, env=env, check=False, timeout=300)
    assert full.returncode == 0, full.stderr
    assert "registered under the same freeze as the control" in full.stdout and "UNCHECKED FREEZE" not in full.stdout
    assert "REFUSED" not in full.stdout, full.stdout


# ================================================== B1: the one-field check is read by the command
def test_the_one_field_check_was_read_by_nothing_but_tests(tmp_path):
    """The command prints, per arm, whether the arm's file differs from the control's in one field: for the registered files
    (the freeze stripped first: a registered file differs from the seed in ``frozen_config``, which is not a field of the
    arm) and for the files in the repository."""
    root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs)
    out = _lines(build(tmp_path / "db", rows, lots), root)
    assert out.count("One field (registered files): ok") == 2
    assert out.count("One field (repository files): ok") == 2
    assert "2 fields" not in out and "frozen_config" not in out


def test_a_registered_arm_with_a_second_field_was_read_as_one_field(tmp_path):
    raw = _raw(ARM)
    raw["instrument"]["dte_max"] = 30
    root, regs = _register_family(tmp_path / "r", adx_raw=raw)
    rows, lots = _rows_for(regs)
    rule = next(r.rule for r in store.registered_rules(root) if r.rule.rule_id == ARM)
    expected = {**od_arms.PREREGISTERED, ARM: od_arms.Expected(1, regs[ARM].rule_hash, od_arms.blocks_sha256(rule.data))}
    out = _lines(build(tmp_path / "db", rows, lots), root, expected=expected)
    block = out[out.index(f"{ARM} against"):out.index(f"{OTHER} against")]
    head = block.splitlines()[0]
    assert "REFUSED" in head and "2 fields" in head and "instrument.dte_max" in head, head
    assert "blocks differ" not in head.lower() and "rule hash differs" not in head, "the one-field check alone refuses"


def test_the_registered_blocks_were_not_the_pre_registered_ones(tmp_path):
    """The rule hash matches (the pre-registered hash is expected), but the blocks hash says another rule: refused."""
    root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs)
    expected = {**od_arms.PREREGISTERED, ARM: od_arms.Expected(1, regs[ARM].rule_hash, "f" * 64)}
    out = _lines(build(tmp_path / "db", rows, lots), root, expected=expected)
    block = out[out.index(f"{ARM} against"):out.index(f"{OTHER} against")]
    assert "REFUSED" in block.splitlines()[0] and "blocks" in block.lower() and "differ" in block.lower()


# ====================================================================== S3: what the reader read
def test_the_reader_did_not_say_which_rule_it_read(tmp_path):
    root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs)
    out = _lines(build(tmp_path / "db", rows, lots), root)
    for rule_id, reg in regs.items():
        assert reg.rule_hash in out, rule_id
        assert f"version {reg.version}" in out
    assert "identity as pre-registered" in out.lower()


def test_a_changed_rule_hash_was_read_as_the_pre_registered_one(tmp_path):
    _root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs)
    rows = [{**r, "rule_hash": "9" * 64} if r["rule_id"] == ARM else r for r in rows]
    out = "\n".join(od_arms.report_lines(build(tmp_path / "db", rows, lots)))
    block = out[out.index(f"{ARM} against"):out.index(f"{OTHER} against")]
    assert block.splitlines()[0].startswith(f"{ARM} against {CONTROL}: REFUSED") and "rule hash differs" in block
    assert "bootstrap" not in block and "Holm" not in block and "LOOK" not in block
    assert "9" * 64 in block and od_arms.PREREGISTERED[ARM].rule_hash in block, "both the hash read and the pinned one are printed"


def test_an_older_version_of_the_fade_arm_was_read(tmp_path):
    """Version 1 of the fade arm (registered 19 Nov) has its own rows; version 2 is the pre-registered one. While version 2 has
    no session the newest version in the database is 1: the reader refuses it and names the version it wants."""
    _root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs, versions={OTHER: 1})
    out = "\n".join(od_arms.report_lines(build(tmp_path / "db", rows, lots)))
    block = out[out.index(f"{OTHER} against"):]
    assert "REFUSED" in block.splitlines()[0] and "version 2" in block and "version 1" in block


def test_a_newer_version_than_the_pre_registered_one_was_read(tmp_path):
    _root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs, versions={ARM: 2})
    out = "\n".join(od_arms.report_lines(build(tmp_path / "db", rows, lots)))
    block = out[out.index(f"{ARM} against"):out.index(f"{OTHER} against")]
    assert "REFUSED" in block.splitlines()[0] and "pre-registration names version 1" in block


def test_a_control_that_is_not_the_pre_registered_one_judged_an_arm(tmp_path):
    _root, regs = _register_family(tmp_path / "r")
    rows, lots = _rows_for(regs)
    rows = [{**r, "rule_hash": "8" * 64} if r["rule_id"] == CONTROL else r for r in rows]
    result = od_arms.arm_results(build(tmp_path / "db", rows, lots))
    assert all(r.label.startswith("REFUSED") and "control" in r.label for r in result), [r.label for r in result]


def test_the_seed_fell_back_to_the_arm_id(tmp_path):
    """The first reader drew the bootstrap from the arm's id when the rows carried more than one hash, and said nothing. The
    seed is the registered hash: with none, or two, there is no seed and no p."""
    rows, lots = winner(30)
    rows = [{**r, "rule_hash": ("ab" * 32 if r["session_date"] < "2026-12-10" else "cd" * 32)} if r["rule_id"] == ARM else r
            for r in rows]
    from tests._od_arms_support import TEST_EXPECTED
    result = od_arms.arm_results(build(tmp_path, rows, lots), (ARM,), expected=TEST_EXPECTED)[0]
    assert result.label.startswith("REFUSED") and "more than one rule hash" in result.label
    assert result.looks == []
    none = [{**r, "rule_hash": None} if r["rule_id"] == ARM else r for r in winner(30)[0]]
    result = od_arms.arm_results(build(tmp_path / "n", none, lots), (ARM,), expected=TEST_EXPECTED)[0]
    assert result.label.startswith("REFUSED") and "no rule hash" in result.label


def test_the_arm_of_no_pre_registration_was_called_checked(tmp_path):
    """An arm id the pre-registration does not name can be read (a run for a question), and the label says its identity was
    not checked."""
    rows, lots = winner(30, arm="opening_drive@other")
    result = od_arms.arm_results(build(tmp_path, rows, lots), ("opening_drive@other",), expected={})[0]
    assert "UNCHECKED IDENTITY" in result.label


# ====================================================================== S4: the freeze comparison
def test_a_changed_declared_constant_was_called_the_same_freeze(tmp_path):
    """R8 of the review: the freeze check compared the settings (``values``) and not the declared constants (``declared``). The
    tool refuses to build a freeze with a declared constant other than the code's, so the comparison is tested on the data."""
    root, _regs = _register_family(tmp_path / "r")
    assert od_arms.freeze_difference(root, ARM, CONTROL) is None
    same = {"frozen_config": {"values": {"a": 1}, "declared": {"k": 0.15}}}
    moved = {"frozen_config": {"values": {"a": 1}, "declared": {"k": 0.2}}}
    assert od_arms._freeze_text(same, same) is None
    said = od_arms._freeze_text(moved, same)
    assert said and "declared.k" in said and "not a one-field test" in said
    only_values = od_arms._freeze_text({"frozen_config": {"values": {"a": 2}, "declared": {"k": 0.15}}}, same)
    assert only_values and "values.a" in only_values
    assert od_arms._freeze_text({"frozen_config": {"values": {"a": 1, "b": 1}, "declared": {}}},
                                {"frozen_config": {"values": {"a": 1}, "declared": {}}}) is not None, "a key in one freeze only"
