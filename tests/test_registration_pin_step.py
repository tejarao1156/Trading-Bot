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

from tbot.config import DEFAULTS, OPERATOR_SET_ROWS
from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import NEVER_SHARED
from tests._rule_loop_support import NOW, real_dead_families, write_trials

LIVE_STOP = OPERATOR_SET_ROWS["long_term_stop_fraction"][0]
"""The live stop, read from the operator list (one truth source): 0.10 since 26 Nov 2026 (LONG-TERM-STOP-10), 0.15 before."""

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


OLD_PINS = {"opening_drive@base": "0926186872188994dad212a31e277332eeda14d130a26dfbb2e3f0f1997eab34",
            "opening_drive@adx20": "b7fef9e69079cfa1b23c09eb5d273ed1ac02a2c05d6e6214418f9c4c3bb92bfb",
            "opening_drive@inverse": "a00f299d37eed955c539f7406079bf1ea9cad10205104a54aded51aa396ad988"}
OLD_FIXTURE_SHA = "decd5c85a82acfb7d30679bea3d208b809d979bcb4b440742856fac2742943c9"
"""The pins of the opening-drive family as the 23 Nov addendum left them, and the sha256 of its fixture. The scratch repository
starts from THIS state whatever the real files say now, so these tests read the same before and after the real pin step."""
PREPARED_LINE = "**State of this note: PREPARED, NOT PINNED.** (the state before a pin step, for the scratch copy)"
LONG_IDS = ("long_term@base", "long_term@stop20", "long_term@one_lot", "long_term@floor_ride", "long_term@dte21")


def _reset_pins(repo: Path) -> None:
    """Put the scratch copies of the three files that hold pins back to the state before a pin step: the drive pins of 23 Nov, the
    long-term note's placeholders."""
    od = repo / OD
    text = od.read_text(encoding="utf-8")
    for rule_id, current in script._od_arms_hashes(repo).items():
        text = text.replace(current, OLD_PINS[rule_id])
    od.write_text(text, encoding="utf-8")
    script._edit_block(repo / DRIVE_NOTE, [("rule_hash", rid, pin) for rid, pin in OLD_PINS.items()]
                       + [("sealed", FIXTURE, OLD_FIXTURE_SHA)])
    script._edit_block(repo / LONG_NOTE, [("rule_hash", rid, "PLACEHOLDER") for rid in LONG_IDS]
                       + [("sealed", FIXTURE, "PLACEHOLDER"), ("sealed", PIN_FILE, "PLACEHOLDER"),
                          ("pin_status", "pin_status", "PLACEHOLDER")])
    text = (repo / LONG_NOTE).read_text(encoding="utf-8")
    assert len(script.STATE_LINE.findall(text)) == 1
    (repo / LONG_NOTE).write_text(script.STATE_LINE.sub(lambda _m: PREPARED_LINE, text), encoding="utf-8")


def _record_with(**over) -> dict:
    """The sealed fixture, with every settings key added since it was sealed set to its built-in value, then ``over``.

    The freeze holds every key of ``DEFAULTS`` that is not ``NEVER_SHARED``. A key added after the fixture was sealed (the
    wave-5 join of 24 Nov 2026 added ``long_term_entry_record_enabled`` and the profit floor's two keys) is in the live freeze
    and not in the fixture, so without this the scratch world's freeze moved by more than the one key each test names."""
    record = json.loads((ROOT / FIXTURE).read_text(encoding="utf-8"))
    for key in sorted(set(DEFAULTS) - set(NEVER_SHARED) - set(record["values"])):
        record["values"][key] = json.loads(json.dumps(DEFAULTS[key]))
    record["values"].update(over)
    return record


def _make_world(tmp_path: Path, *, fixture_stop: float = 0.2, live_stop: float = LIVE_STOP, with_v1: bool = True):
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
    _reset_pins(repo)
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
        script._edit_block(repo / DRIVE_NOTE, [("sealed", "rules/versions/opening_drive@inverse.json",
                                                hashlib.sha256(v2.read_bytes()).hexdigest())])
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
    """The stop row (15% on 24 Nov, 10% since 26 Nov) moved one key. The check refuses and names it, with both values; ``--report-only`` prints the same
    and exits 0 (to read what moved before the pin step)."""
    repo, data = _make_world(tmp_path)
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1
    assert f"long_term_stop_fraction: fixture 0.2 -> now {LIVE_STOP}" in text
    assert f"freeze moved: long_term_stop_fraction: fixture 0.2, now {LIVE_STOP}" in text
    code, again = run(repo, data, "check", "--report-only")
    assert code == 0 and "long_term_stop_fraction" in again


def test_a_value_of_another_type_was_not_named(tmp_path):
    """The hash reads a value as JSON text: 5 and 5.0 are two values. A fixture that holds the integer where the freeze holds the
    float is a moved freeze, though ``5 == 5.0``."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    record = json.loads((repo / FIXTURE).read_text())
    assert record["values"]["macd_rsi_adx_flat"] == 5.0
    record["values"]["macd_rsi_adx_flat"] = 5
    (repo / FIXTURE).write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "freeze moved: macd_rsi_adx_flat: fixture 5, now 5.0" in text


def test_a_new_defaults_key_was_not_named_by_the_check(tmp_path, monkeypatch):
    """A build that adds a ``DEFAULTS`` key moves every hash. The check names the key as absent from the fixture."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    monkeypatch.setitem(DEFAULTS, "a_key_a_build_added_after_the_fixture", True)
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "a_key_a_build_added_after_the_fixture: fixture '<absent>' -> now True" in text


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


def test_the_fixture_was_written_inside_the_data_folder(tmp_path, monkeypatch):
    """``--out`` inside the data folder it reads, or inside the bot's own folder (a scratch home here: the real one is never
    named in a test), is refused, for both writing modes."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    home = tmp_path / "fakehome"
    (home / ".trading-bot").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    before = _tree(data)
    for mode in ("fixture", "pins"):
        code, text = run(repo, data, mode, "--out", str(data / "rules" / "x.json"))
        assert code == 1 and "this step never writes there" in text, mode
        code, text = run(repo, data, mode, "--out", str(home / ".trading-bot" / "by-mistake.json"))
        assert code == 1 and "this step never writes there" in text, mode
    assert _tree(data) == before and not (home / ".trading-bot" / "by-mistake.json").exists()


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
    assert code == 0 and f"moves long_term_stop_fraction: 0.2 -> {LIVE_STOP}" in text
    assert json.loads((repo / FIXTURE).read_text())["values"]["long_term_stop_fraction"] == LIVE_STOP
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
    # 6. `apply` writes the pins; then every pin equals the hash and the strict check passes
    before = {name: (repo / name).read_text() for name in (OD, DRIVE_NOTE, LONG_NOTE)}
    code, text = run(repo, data, "apply")
    assert code == 0 and "pins written." in text, text
    code, text = run(repo, data, "check")
    assert code == 0 and "CHECK OK: every pin equals the hash register would give" in text, text
    assert text.count("pin OK") == 15
    # 7. nothing but the pins moved: the changed lines of each file are the hashes, the sha256 and the status
    for name, old in before.items():
        changed = [(a, b) for a, b in zip(old.splitlines(), (repo / name).read_text().splitlines(), strict=True) if a != b]
        assert changed, name
        for _was, now in changed:
            assert re.search(r'[0-9a-f]{64}|PLACEHOLDER|PINNED', now), (name, now)
    drive = script._note_block((repo / DRIVE_NOTE).read_text())
    assert drive["sealed"][FIXTURE] == hashlib.sha256((repo / FIXTURE).read_bytes()).hexdigest()
    assert "NOT PINNED" not in (repo / LONG_NOTE).read_text() and script.note_state((repo / LONG_NOTE).read_text()) == "PINNED"
    long = script._note_block((repo / LONG_NOTE).read_text())
    assert long["pin_status"] == "PINNED" and long["sealed"][PIN_FILE] == hashlib.sha256((repo / PIN_FILE).read_bytes()).hexdigest()
    assert run(repo, data, "apply")[0] == 0, "a second apply changed its mind"
    assert run(repo, data, "check")[0] == 0


def test_apply_wrote_a_pin_the_pin_file_did_not_hold(tmp_path):
    """``apply`` refuses before the pin file exists, and when a line of it is not the computed hash; it writes nothing then."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    before = {name: (repo / name).read_bytes() for name in (OD, DRIVE_NOTE, LONG_NOTE)}
    code, text = run(repo, data, "apply")
    assert code == 1 and "pin file is missing or differs" in text
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    lines = (repo / PIN_FILE).read_text().splitlines()
    lines[2] = lines[2].replace(lines[2].split()[1], "f" * 64)          # macd_rsi@base
    (repo / PIN_FILE).write_text("\n".join(lines) + "\n")
    code, text = run(repo, data, "apply")
    assert code == 1 and "macd_rsi@base" in text
    assert {name: (repo / name).read_bytes() for name in before} == before


def test_apply_pinned_a_stale_fixture(tmp_path):
    """The pin file holds the right hashes but the fixture is behind the freeze (written by hand): ``apply`` would seal a fixture
    that is not the freeze. It refuses and names the key."""
    repo, data = _make_world(tmp_path)                                   # the fixture says 0.2, the cache the live stop
    hashes = _computed(repo, data)
    (repo / PIN_FILE).write_text("".join(f"{m.rule_id} {hashes[m.rule_id]} {m.path}\n" for m in script.FAMILY))
    before = {name: (repo / name).read_bytes() for name in (OD, DRIVE_NOTE, LONG_NOTE)}
    code, text = run(repo, data, "apply")
    assert code == 1 and "not equal to the fixture" in text and "long_term_stop_fraction" in text
    assert {name: (repo / name).read_bytes() for name in before} == before


def test_apply_moved_a_pin_of_the_history_of_a_note(tmp_path):
    """Section 11 of the opening-drive note keeps the pins of 22 and 23 Nov as history: ``apply`` edits the json block only."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    old_pin = script._note_hashes(script._note_block((repo / DRIVE_NOTE).read_text()))["opening_drive@base"]
    history = (repo / DRIVE_NOTE).read_text().count(old_pin)
    assert history >= 2, "the note holds the old pin in its block and in the table of section 11"
    assert run(repo, data, "fixture", "--out", str(repo / FIXTURE))[0] == 0
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    assert run(repo, data, "apply")[0] == 0
    assert (repo / DRIVE_NOTE).read_text().count(old_pin) == history - 1


def test_a_placeholder_left_in_the_note_passed_the_check(tmp_path):
    """Every other pin is right and the long-term note still says PLACEHOLDER: the strict check fails and names the five rules and
    the note; ``--allow-unpinned`` lets the same state through (the pin step itself)."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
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
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    assert run(repo, data, "fixture", "--out", str(repo / FIXTURE))[0] == 0
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    hashes = _computed(repo, data)
    assert run(repo, data, "apply")[0] == 0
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
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    lines = (repo / PIN_FILE).read_text().splitlines()
    lines[11] = lines[11].replace(lines[11].split()[1], "0" * 64)         # long_term@stop20
    (repo / PIN_FILE).write_text("\n".join(lines) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "pin long_term@stop20: pin differs from the computed hash in docs/research/registration-pins" in text


def test_an_arm_with_two_fields_was_not_refused(tmp_path):
    """``@dte21`` copied from the old control says a stop of 20% beside the new control's live stop (10%): two fields, not one."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    path = repo / "rules/seed/long_term@dte21.json"
    raw = json.loads(path.read_text())
    raw["exit"]["stop_fraction"] = 0.2
    path.write_text(json.dumps(raw, indent=2) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1
    assert "long_term@dte21: the arm differs from long_term@base in 2 fields (exit.stop_fraction, instrument.dte_max)" in text


def test_a_file_that_would_not_register_passed(tmp_path):
    """Without version 1 of the fade arm in the registry, version 2 would be refused (its parent is not registered); the check says so."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP, with_v1=False)
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "opening_drive@inverse: would not register:" in text


def test_a_control_seed_that_followed_the_old_stop_was_not_refused(tmp_path):
    """The control says 20% and the freeze says the live stop (10%): the file would be refused by ``register``, and the check says so before it."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    path = repo / "rules/seed/long_term@base.json"
    raw = json.loads(path.read_text())
    raw["exit"]["stop_fraction"] = 0.2
    path.write_text(json.dumps(raw, indent=2) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "long_term@base: would not register:" in text and "stop_fraction" in text


def test_the_expected_registry_after_the_family_was_not_the_briefs(tmp_path):
    """The scratch registry holds one older arm: after the family it reads 6 observed, 9 controls and 6 more trials."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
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


# ===================================================================================== the fix round of 24 Nov (review REG)
def test_the_header_said_not_pinned_after_the_pin_step(tmp_path):
    """S-1 of the review: the pin step rewrote the JSON block and left the header saying NOT PINNED, and nothing looked at it. Before
    ``apply`` the header says PREPARED, NOT PINNED and ``pin_status`` PLACEHOLDER; after it, PINNED in both; a note whose header and
    ``pin_status`` disagree is a failure of ``check``."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    before = (repo / LONG_NOTE).read_text()
    assert script.note_state(before) == "PREPARED" and "PREPARED, NOT PINNED" in before
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    assert run(repo, data, "apply")[0] == 0
    after = (repo / LONG_NOTE).read_text()
    assert script.note_state(after) == "PINNED" and "NOT PINNED" not in after
    assert script._note_block(after)["pin_status"] == "PINNED"
    assert len(script.STATE_LINE.findall(after)) == 1
    # a header that says one thing and a block that says another
    (repo / LONG_NOTE).write_text(after.replace('"pin_status": "PINNED"', '"pin_status": "PLACEHOLDER"', 1))
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "the header says PINNED and pin_status says PLACEHOLDER" in text


def test_a_note_with_two_state_lines_was_pinned(tmp_path):
    """``apply`` flips ONE state line: a note with none or two is refused and nothing is written."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    text = (repo / LONG_NOTE).read_text()
    (repo / LONG_NOTE).write_text(text + "\n**State of this note: PREPARED, NOT PINNED.** a second one\n")
    before = {name: (repo / name).read_bytes() for name in (OD, DRIVE_NOTE, LONG_NOTE)}
    code, out = run(repo, data, "apply")
    assert code == 1 and "exactly one line that starts '**State of this note:'" in out
    assert {name: (repo / name).read_bytes() for name in before} == before


def test_apply_wrote_two_files_and_failed_on_the_third(tmp_path):
    """N-3 of the review: ``apply`` made three edits one after the other, so a fault in the third left the first two written. Damage
    the long-term note (a rule missing from its block) and the reader and the opening-drive note stay exactly as they were."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    _block_edit(repo / LONG_NOTE, lambda block: block["sealed"].pop(PIN_FILE))
    before = {name: (repo / name).read_bytes() for name in (OD, DRIVE_NOTE, LONG_NOTE)}
    code, out = run(repo, data, "apply")
    assert code == 1 and "found 0 places" in out
    assert {name: (repo / name).read_bytes() for name in before} == before


def test_a_declared_constant_that_moved_was_not_named(tmp_path):
    """N-1 of the review: removing the comparison of the declared constants survived every test. A fixture that holds another value
    of a declared constant is a moved freeze, named as such, though the keys of ``values`` are equal."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    record = json.loads((repo / FIXTURE).read_text())
    record["declared"]["event_iv_kink_threshold"] = 0.2
    (repo / FIXTURE).write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "freeze moved: <declared constants>:" in text and "'event_iv_kink_threshold': 0.2" in text


def test_a_schema_that_moved_was_not_named(tmp_path):
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    record = json.loads((repo / FIXTURE).read_text())
    record["schema"] = 2
    (repo / FIXTURE).write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "freeze moved: <schema>: fixture 2, now 1" in text


def test_a_seed_edited_after_the_note_passed_the_check(tmp_path):
    """N-2 of the review: the rule hash does not cover the TEXT of a rule file, so a text-only edit of a seed registered with the
    edited text and passed ``check``. The note seals each seed by sha256; ``check`` now compares them and names the file."""
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    path = repo / "rules/seed/long_term@stop20.json"
    raw = json.loads(path.read_text())
    hash_before = _computed(repo, data)["long_term@stop20"]
    raw["hypothesis"] = raw["hypothesis"] + " (edited)"
    path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    assert _computed(repo, data)["long_term@stop20"] == hash_before, "the rule hash does not cover the text: this is the gap"
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1
    assert "sealed long-term-arms-preregistration-2026-11-24.md: rules/seed/long_term@stop20.json: changed after the note was written" in text
    # the drive note seals its own three files the same way
    drive_seed = repo / "rules/seed/opening_drive@adx20.json"
    drive_seed.write_text(drive_seed.read_text().replace("\"hypothesis\": \"", "\"hypothesis\": \"edited ", 1))
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert "sealed opening-drive-arms-preregistration-2026-11-22.md: rules/seed/opening_drive@adx20.json: changed after the note" in text


def test_a_sealed_file_that_was_missing_passed_the_check(tmp_path):
    repo, data = _make_world(tmp_path, fixture_stop=LIVE_STOP)
    (repo / "rules/seed/macd_rsi@base.json").unlink()
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert code == 1 and "rules/seed/macd_rsi@base.json: the sealed file is missing" in text


def test_a_stale_fixture_sha_was_a_failure_during_the_pin_step(tmp_path):
    """Between ``fixture`` and ``apply`` the notes still seal the old fixture: with ``--allow-unpinned`` that is "not written yet",
    without it a failure, and after ``apply`` neither."""
    repo, data = _make_world(tmp_path)
    assert run(repo, data, "fixture", "--out", str(repo / FIXTURE))[0] == 0
    code, text = run(repo, data, "check", "--allow-unpinned")
    assert "the pin step has not written it yet" in text
    assert run(repo, data, "pins", "--out", str(repo / PIN_FILE))[0] == 0
    assert run(repo, data, "apply")[0] == 0
    code, text = run(repo, data, "check")
    assert code == 0 and "the pin step has not written it yet" not in text
