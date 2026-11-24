"""``scripts/registration_pin_step.py``: the pin step and the check before the registration sitting (brief B-REG, 24 Nov 2026).

The sitting registers fifteen files under ONE frozen configuration, and every rule hash covers that configuration. The script reads a
data folder and the repository and says whether the pins the repository holds are still the hashes ``rule_loop.py register`` would
give; it names the keys that moved; it writes the fixture and the pin file only when asked, and never under the data folder. Every
test runs on a scratch copy of the files the script reads and a scratch data folder built under ``tmp_path``: nothing here touches
``~/.trading-bot``. Each test is named after a mistake the step could make.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from tbot.config import DEFAULTS
from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tests._rule_loop_support import NOW, real_dead_families, write_trials

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = "tests/fixtures/od_arms_freeze_2026_11_22.json"
OD = "src/tbot/research/od_arms.py"
DRIVE_NOTE = "docs/research/opening-drive-arms-preregistration-2026-11-22.md"
LONG_NOTE = "docs/research/long-term-arms-preregistration-2026-11-24.md"
PIN_FILE = "docs/research/registration-pins-2026-11-24.txt"
DEAD = "tests/fixtures/dead-families-real-format.json"
COPIED = ("rules", FIXTURE, DEAD, DRIVE_NOTE, LONG_NOTE, OD)

spec = importlib.util.spec_from_file_location("registration_pin_step", ROOT / "scripts" / "registration_pin_step.py")
script = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = script
spec.loader.exec_module(script)


def _record_with(**over) -> dict:
    record = json.loads((ROOT / FIXTURE).read_text(encoding="utf-8"))
    record["values"].update(over)
    return record


def _make_world(tmp_path: Path, *, fixture_stop: float = 0.2, live_stop: float = 0.15, with_v1: bool = True):
    """A scratch repository (the files the script reads) and a scratch data folder.

    The repository's fixture says ``fixture_stop``; the data folder's settings cache says ``live_stop`` and nothing else that
    differs from the fixture, so the freeze moved by exactly one key unless the two are equal. The registry holds the older
    version 1 of the fade arm (as the live registry does) and a trial file of 86 rows."""
    repo, data = tmp_path / "repo", tmp_path / "data"
    for relative in COPIED:
        source, target = ROOT / relative, repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    (repo / FIXTURE).write_text(json.dumps({k: v for k, v in _record_with(long_term_stop_fraction=fixture_stop).items()
                                            if k != "provenance"}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    pins = repo / PIN_FILE
    if pins.exists():
        pins.unlink()
    data.mkdir()
    fixture_values = _record_with(long_term_stop_fraction=live_stop)["values"]
    rows = {k: v for k, v in fixture_values.items() if k in DEFAULTS and v != DEFAULTS[k]}
    (data / "config_cache.json").write_text(json.dumps(rows), encoding="utf-8")
    trials = write_trials(data, 86)
    if with_v1:
        v1 = json.loads((repo / "rules/versions/opening_drive@inverse.json").read_text(encoding="utf-8"))
        v1.update(version=1, parent=None)
        v1_path = tmp_path / "v1.json"
        v1_path.write_text(json.dumps(v1))
        freeze = FrozenConfig.from_record(_record_with(max_chain_staleness_s=1200, macd_rsi_rsi_low=45.0))
        done = intake.submit_file(v1_path, root=data / "rules", frozen=freeze, dead_families=real_dead_families(),
                                  trials_json=trials, now=NOW)
        assert isinstance(done, store.Registration), getattr(done, "reason", "")
        # the version-2 file names the real version 1 as its parent: put the scratch registry's v1 hash there
        v2 = repo / "rules/versions/opening_drive@inverse.json"
        raw = json.loads(v2.read_text(encoding="utf-8"))
        raw["parent"] = done.rule_hash
        v2.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return repo, data


def run(repo: Path, data: Path, *args: str, env: dict | None = None) -> tuple[int, str]:
    out = io.StringIO()
    code = script.main(["--data-dir", str(data), "--repo-root", str(repo), "--dead-families", str(repo / DEAD), *args],
                       env={} if env is None else env, out=out)
    return code, out.getvalue()


def _tree(folder: Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


def _block_edit(path: Path, change) -> None:
    """Apply ``change(block)`` to the one json block of a note, in place."""
    text = path.read_text(encoding="utf-8")
    match = script._JSON_BLOCK.search(text)
    block = json.loads(match.group(1))
    change(block)
    path.write_text(text[:match.start(1)] + json.dumps(block, indent=2) + text[match.end(1):], encoding="utf-8")


def _apply_pins(repo: Path, hashes: dict[str, str], fixture_sha: str, pin_sha: str) -> None:
    """What the coordinator does by hand after ``pins``: the three hashes of ``od_arms.py``, the json block of each note."""
    od = repo / OD
    text = od.read_text(encoding="utf-8")
    for rule_id, old in script._od_arms_hashes(repo).items():
        assert text.count(old) == 1, rule_id
        text = text.replace(old, hashes[rule_id])
    od.write_text(text, encoding="utf-8")

    def drive(block):
        for rule_id in block["registered"]:
            block["registered"][rule_id]["rule_hash"] = hashes[rule_id]
        block["sealed"][FIXTURE] = fixture_sha

    def long_term(block):
        for rule_id in block["registered"]:
            block["registered"][rule_id]["rule_hash"] = hashes[rule_id]
        block["sealed"][FIXTURE] = fixture_sha
        block["sealed"][PIN_FILE] = pin_sha
        block["pin_status"] = "PINNED"

    _block_edit(repo / DRIVE_NOTE, drive)
    _block_edit(repo / LONG_NOTE, long_term)


def _apply_pins_without_the_long_note(repo: Path, hashes: dict[str, str], fixture_sha: str) -> None:
    """The three hashes of ``od_arms.py`` and the opening-drive note: the long-term note keeps its placeholders."""
    od = repo / OD
    text = od.read_text(encoding="utf-8")
    for rule_id, old in script._od_arms_hashes(repo).items():
        text = text.replace(old, hashes[rule_id])
    od.write_text(text, encoding="utf-8")

    def drive(block):
        for rule_id in block["registered"]:
            block["registered"][rule_id]["rule_hash"] = hashes[rule_id]
        block["sealed"][FIXTURE] = fixture_sha

    _block_edit(repo / DRIVE_NOTE, drive)


def _computed(repo: Path, data: Path) -> dict[str, str]:
    report = script.build_report(repo, data, repo / DEAD, env={}, now=NOW)
    return {m.member.rule_id: m.rule_hash for m in report.members}


# ===================================================================================== the freeze, key by key
def test_a_moved_freeze_was_not_refused_with_the_key_name(tmp_path):
    """The stop row of 24 Nov moved one key. The check refuses and names it, with both values; ``--report-only`` prints the same
    and exits 0 (to read what moved before the pin step)."""
    repo, data = _make_world(tmp_path)
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1
    assert "long_term_stop_fraction: fixture 0.2 -> now 0.15" in text
    assert "freeze moved: long_term_stop_fraction: fixture 0.2, now 0.15" in text
    code, again = run(repo, data, "check", "--report-only")
    assert code == 0 and "long_term_stop_fraction" in again


def test_a_new_defaults_key_was_not_named_by_the_check(tmp_path, monkeypatch):
    """A build that adds a ``DEFAULTS`` key moves every hash. The check names the key as absent from the fixture."""
    repo, data = _make_world(tmp_path, fixture_stop=0.15)
    monkeypatch.setitem(DEFAULTS, "long_term_profit_floor_enabled", True)
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "long_term_profit_floor_enabled: fixture '<absent>' -> now True" in text


def test_a_tbot_variable_was_frozen_into_the_check(tmp_path):
    """A ``TBOT_*`` variable the config knows moves every hash. The check refuses and names it; the fixture writer refuses too."""
    repo, data = _make_world(tmp_path)
    code, text = run(repo, data, "check", "--allow-unpinned", env={"TBOT_MAX_DTE": "60"})
    assert code == 1 and "TBOT_MAX_DTE" in text and "env -i" in text
    code, text = run(repo, data, "fixture", "--out", str(tmp_path / "f.json"), env={"TBOT_MAX_DTE": "60"})
    assert code == 1 and "TBOT_MAX_DTE" in text and not (tmp_path / "f.json").exists()
    code, text = run(repo, data, "check", "--allow-unpinned", env={"HOME": "/x", "PATH": "/usr/bin", "TBOT_DRY_RUN": "false"})
    assert "environment   OK" in text, "the three variables of the bot's own plist do not move the hash"


def test_the_check_wrote_to_the_data_folder(tmp_path):
    repo, data = _make_world(tmp_path)
    before = _tree(data)
    for mode in (("check", "--allow-unpinned"), ("check", "--report-only"), ("edits",)):
        run(repo, data, *mode)
    assert _tree(data) == before, "the pin step wrote under the data folder"
    assert not (repo / PIN_FILE).exists()


def test_the_fixture_writer_changed_the_format():
    """The writer reproduces the bytes of the existing fixture: one-space indent, sorted keys, no provenance, one newline."""
    existing = (ROOT / FIXTURE).read_text(encoding="utf-8")
    freeze = FrozenConfig.from_record(json.loads(existing))
    assert script.fixture_text(freeze) == existing


# ===================================================================================== the flow of the pin step
def test_the_pin_step_flow_end_to_end(tmp_path):
    repo, data = _make_world(tmp_path)
    # 1. the fixture is behind by one key
    assert run(repo, data, "check", "--allow-unpinned")[0] == 1
    # 2. the pin file is refused until the fixture matches
    code, text = run(repo, data, "pins", "--out", str(repo / PIN_FILE))
    assert code == 1 and "not equal to the fixture" in text and not (repo / PIN_FILE).exists()
    # 3. the fixture is written from the live cache; it says what it moves
    code, text = run(repo, data, "fixture", "--out", str(repo / FIXTURE))
    assert code == 0 and "moves long_term_stop_fraction: 0.2 -> 0.15" in text
    assert json.loads((repo / FIXTURE).read_text())["values"]["long_term_stop_fraction"] == 0.15
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert "freeze        OK" in text and "WOULD REGISTER" in text
    # 4. the pin file: fifteen lines, controls first, the hash `register` would print
    code, text = run(repo, data, "pins", "--out", str(repo / PIN_FILE))
    assert code == 0, text
    lines = [line.split() for line in (repo / PIN_FILE).read_text().splitlines()]
    assert [line[0] for line in lines] == [m.rule_id for m in script.FAMILY] and len(lines) == 15
    assert [line[2] for line in lines] == [m.path for m in script.FAMILY]
    hashes = {line[0]: line[1] for line in lines}
    assert hashes == _computed(repo, data) and all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values())
    # 5. the pins the notes and the reader hold are stale or placeholders: the check names each one and fails, even allowing unpinned
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1
    for rule_id in ("opening_drive@base", "opening_drive@adx20", "opening_drive@inverse"):
        assert f"pin {rule_id}: pin differs from the computed hash in" in text and OD in text
    assert code == 1 and "UNPINNED" not in text.split("CHECK FAILED")[1]
    code, edits = run(repo, data, "edits")
    assert code == 0 and f"{OD}: opening_drive@base:" in edits and f"{LONG_NOTE}: long_term@stop20: PLACEHOLDER ->" in edits
    # 6. the by-hand edits, then every pin equals the hash: the strict check passes
    fixture_sha = hashlib.sha256((repo / FIXTURE).read_bytes()).hexdigest()
    pin_sha = hashlib.sha256((repo / PIN_FILE).read_bytes()).hexdigest()
    _apply_pins(repo, hashes, fixture_sha, pin_sha)
    code, text = run(repo, data, "check")
    assert code == 0 and "CHECK OK: every pin equals the hash register would give" in text, text
    assert text.count("pin OK") == 15


def test_a_placeholder_left_in_the_note_passed_the_check(tmp_path):
    """Every other pin is right and the long-term note still says PLACEHOLDER: the strict check fails and names the five rules and
    the note; ``--allow-unpinned`` lets the same state through (the pin step itself)."""
    repo, data = _make_world(tmp_path, fixture_stop=0.15)
    assert run(repo, data, "fixture", "--out", str(repo / FIXTURE))[0] == 0
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    hashes = _computed(repo, data)
    _apply_pins_without_the_long_note(repo, hashes, hashlib.sha256((repo / FIXTURE).read_bytes()).hexdigest())
    code, text = run(repo, data, "check")
    assert code == 1
    for rule_id in ("long_term@base", "long_term@stop20", "long_term@one_lot", "long_term@floor_ride", "long_term@dte21"):
        assert f"pin {rule_id}: still PLACEHOLDER in {LONG_NOTE}" in text, rule_id
    assert "pin opening_drive@adx20" not in text
    assert run(repo, data, "check", "--allow-unpinned")[0] == 0


def test_a_hash_that_moved_after_the_pin_was_not_named(tmp_path):
    """After the pins are in, a settings row changes (a shadow `config_sync --set`, say) and the cache moves: the check names the key
    and every rule whose hash moved."""
    repo, data = _make_world(tmp_path, fixture_stop=0.15)
    assert run(repo, data, "fixture", "--out", str(repo / FIXTURE))[0] == 0
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    hashes = _computed(repo, data)
    _apply_pins(repo, hashes, hashlib.sha256((repo / FIXTURE).read_bytes()).hexdigest(),
                hashlib.sha256((repo / PIN_FILE).read_bytes()).hexdigest())
    assert run(repo, data, "check")[0] == 0
    cache = json.loads((data / "config_cache.json").read_text())
    cache["macd_rsi_adx_flat"] = 6.0
    (data / "config_cache.json").write_text(json.dumps(cache))
    code, text = run(repo, data, "check")
    assert code == 1
    assert "freeze moved: macd_rsi_adx_flat: fixture 5.0, now 6.0" in text, text
    for rule_id in hashes:
        assert f"pin {rule_id}: pin differs from the computed hash" in text, rule_id


def test_a_wrong_line_in_the_pin_file_was_not_named(tmp_path):
    repo, data = _make_world(tmp_path, fixture_stop=0.15)
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    lines = (repo / PIN_FILE).read_text().splitlines()
    lines[11] = lines[11].replace(lines[11].split()[1], "0" * 64)         # long_term@stop20
    (repo / PIN_FILE).write_text("\n".join(lines) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "pin long_term@stop20: pin differs from the computed hash in docs/research/registration-pins" in text


def test_an_arm_with_two_fields_was_not_refused(tmp_path):
    """``@dte21`` copied from the old control says a stop of 20% beside the new control's 15%: two fields, not one."""
    repo, data = _make_world(tmp_path, fixture_stop=0.15)
    path = repo / "rules/seed/long_term@dte21.json"
    raw = json.loads(path.read_text())
    raw["exit"]["stop_fraction"] = 0.2
    path.write_text(json.dumps(raw, indent=2) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1
    assert "long_term@dte21: the arm differs from long_term@base in 2 fields (exit.stop_fraction, instrument.dte_max)" in text


def test_a_file_that_would_not_register_passed(tmp_path):
    """Without version 1 of the fade arm in the registry, version 2 would be refused (its parent is not registered); the check says so."""
    repo, data = _make_world(tmp_path, fixture_stop=0.15, with_v1=False)
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "opening_drive@inverse: would not register:" in text


def test_a_control_seed_that_followed_the_old_stop_was_not_refused(tmp_path):
    """The control says 20% and the freeze says 15%: the file would be refused by ``register``, and the check says so before it."""
    repo, data = _make_world(tmp_path, fixture_stop=0.15)
    path = repo / "rules/seed/long_term@base.json"
    raw = json.loads(path.read_text())
    raw["exit"]["stop_fraction"] = 0.2
    path.write_text(json.dumps(raw, indent=2) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "long_term@base: would not register:" in text and "stop_fraction" in text


def test_the_expected_registry_after_the_family_was_not_the_briefs(tmp_path):
    """The scratch registry holds one older arm: after the family it reads 6 observed, 9 controls and 6 more trials."""
    repo, data = _make_world(tmp_path, fixture_stop=0.15)
    status = store.status(data / "rules", trials_json=data / "trials.json")
    assert (status.observed, status.controls, status.trial_count.total) == (1, 0, 87)
    _code, text = run(repo, data, "check", "--allow-unpinned")
    assert "expected after the family  candidate 0/7, observed 6/20, controls 9, trial count 93" in text
    assert "registry now  candidate 0/7, observed 1/20, controls 0, trial count 87" in text


def test_the_pin_step_registered_something():
    """The step never registers: it has no call that submits a file to the store."""
    source = (ROOT / "scripts" / "registration_pin_step.py").read_text(encoding="utf-8")
    assert "submit_file" not in source and "store.register" not in source and ".register(" not in source


def test_the_data_dir_had_a_default():
    """No default: a script that reads the live folder by itself reads it by accident."""
    with pytest.raises(SystemExit):
        script.main(["check"], env={}, out=io.StringIO())
