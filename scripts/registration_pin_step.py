#!/usr/bin/env python
"""The pin step and the check before the registration sitting (brief B-REG, 24 Nov 2026).

The loop's controls and first family are registered in ONE sitting, under ONE frozen configuration:
the built-in defaults of the code plus every settings row of the live cache. Every rule hash covers that
configuration, so a hash is a pin only after the last change of a setting, of ``DEFAULTS`` or of a
``TBOT_*`` variable. This script is the part of the sitting that needs no decision: it READS a data folder
(the live one, or a copy) and the code, and says whether the pins the repository holds are still the
hashes ``rule_loop.py register`` would give. It writes nothing under the data folder, ever, and it never
registers anything. ``register`` is the operator's command.

    registration_pin_step.py --data-dir DIR check [--allow-unpinned] [--report-only]
        The environment (a ``TBOT_*`` variable the config knows moves every hash); the settings cache and its
        sha256; the freeze against the fixture ``tests/fixtures/od_arms_freeze_2026_11_22.json`` KEY BY KEY
        (a refusal names each key); every file of the family: whether it would register and its hash;
        each hash against every pin the repository holds (the pin file, ``od_arms.PREREGISTERED``, the
        opening-drive note, the long-term note); one field of difference between each arm and its control;
        every file of the ``sealed`` block of both notes against its sha256 (the rule hash does not cover the TEXT of a rule file, so
        a text-only edit of a seed is found here and nowhere else in this step) and the state line of the long-term note against its
        ``pin_status``; the registry before and the expected registry after. Exit 0 only when every line is OK.
        ``--allow-unpinned``: a PLACEHOLDER or missing pin is reported, not a failure (the pin step itself).
        ``--report-only``: print everything, exit 0 (to read what moved).
    registration_pin_step.py --data-dir DIR fixture --out FILE
        Write the freeze (what ``register`` would freeze now, no provenance) as the fixture, in the format of
        the existing one. It refuses while a ``TBOT_*`` variable is set. It overwrites ``--out``.
    registration_pin_step.py --data-dir DIR pins --out FILE
        Write the pin file: one line ``rule_id hash file`` per member of the family, in registration order.
        It refuses unless the freeze equals the fixture and every file would register.
    registration_pin_step.py --data-dir DIR edits
        Print, for each place that holds a pin, the old text and the new text (what ``apply`` would change).
    registration_pin_step.py --data-dir DIR apply
        Write the pins: the three hashes of ``od_arms.PREREGISTERED``; in the json block of the opening-drive note the three hashes and
        the fixture's sha256; in the json block of the long-term note the five hashes, the sha256 of the fixture and of the pin file,
        and ``pin_status`` PINNED, and the state line of the long-term note ("PREPARED, NOT PINNED" becomes "PINNED"). It changes
        nothing else: the dated prose of each note (the addendum) and the two seal constants are written by hand. All or nothing: it makes
        the three new texts in memory and writes none of them if one cannot be made. It refuses unless the freeze equals the fixture
        and the pin file holds every computed hash.

``--data-dir`` names a folder that holds ``config_cache.json``, ``trials.json`` and ``rules/``: the live
``~/.trading-bot`` read only, or a copy. There is no default: a script that reads the live folder by itself
is a script that reads it by accident. ``--repo-root`` (default: this checkout) says where the rule files,
the fixture and the notes are, so a test can run it on a scratch copy.

Run ``check`` BEFORE the sitting. After it every file is registered, so ``check`` then fails by design ("would not register: a duplicate").

Exit codes: 0 all OK; 1 a check failed (the lines name it); 2 the input could not be read.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tbot.market_calendar import ET  # noqa: E402
from tbot.research import od_arms  # noqa: E402
from tbot.shadow_learning.rules import intake, store  # noqa: E402
from tbot.shadow_learning.rules import schema as sc  # noqa: E402
from tbot.shadow_learning.rules import vocabulary as vocab  # noqa: E402
from tbot.shadow_learning.rules.frozen import (  # noqa: E402
    FrozenConfig,
    FrozenConfigError,
    build_frozen,
    tbot_environment,
)

PLACEHOLDER = "PLACEHOLDER"
"""What a pin field holds until the pin step has run."""

FIXTURE = "tests/fixtures/od_arms_freeze_2026_11_22.json"
"""The freeze of the registration sitting. The file name keeps the date of the first version (23 Nov 2026 moved it in
place, and so does the pin step of 24 Nov): many tests name it."""
PIN_FILE = "docs/research/registration-pins-2026-11-24.txt"
DRIVE_NOTE = "docs/research/opening-drive-arms-preregistration-2026-11-22.md"
LONG_NOTE = "docs/research/long-term-arms-preregistration-2026-11-24.md"
OD_ARMS_SOURCE = "src/tbot/research/od_arms.py"
DEFAULT_DEAD_FAMILIES = "docs/audit/research/dead-families.json"
"""Where ``rule_loop.py`` looks for the dead-family list by default (a local, git-ignored file)."""


@dataclass(frozen=True)
class Member:
    """One file of the family: its rule id, its path in the repository and its part in the pairs."""

    rule_id: str
    path: str
    role: str                 # "control" or "arm"
    control: str | None       # the control an arm is read against


def _desk(name: str) -> Member:
    return Member(name, f"rules/seed/{name}.json", "control", None)


FAMILY: tuple[Member, ...] = (
    # the nine controls, never counted as trials
    Member("long_term@base", "rules/seed/long_term@base.json", "control", None),
    Member("opening_drive@base", "rules/seed/opening_drive@base.json", "control", None),
    Member("macd_rsi@base", "rules/seed/macd_rsi@base.json", "control", None),
    _desk("signal_desk_momentum@base"),
    _desk("signal_desk_momentum_inverted@base"),
    _desk("signal_desk_mean_reversion@base"),
    _desk("signal_desk_mean_reversion_inverted@base"),
    _desk("signal_desk_macd_cross@base"),
    _desk("signal_desk_macd_cross_inverted@base"),
    # the six arms: the opening-drive family (K = 2) and the long_term family (K = 4)
    Member("opening_drive@adx20", "rules/seed/opening_drive@adx20.json", "arm", "opening_drive@base"),
    Member("opening_drive@inverse", "rules/versions/opening_drive@inverse.json", "arm", "opening_drive@base"),
    Member("long_term@stop20", "rules/seed/long_term@stop20.json", "arm", "long_term@base"),
    Member("long_term@one_lot", "rules/seed/long_term@one_lot.json", "arm", "long_term@base"),
    Member("long_term@floor_ride", "rules/seed/long_term@floor_ride.json", "arm", "long_term@base"),
    Member("long_term@dte21", "rules/seed/long_term@dte21.json", "arm", "long_term@base"),
)
"""The fifteen files of the sitting, in the order they are registered: controls first, so that an arm is never
registered before the control it is read against."""

FAMILY_BY_ID: Mapping[str, Member] = {m.rule_id: m for m in FAMILY}
CONTROL_COUNT = sum(1 for m in FAMILY if m.role == "control")
ARM_COUNT = sum(1 for m in FAMILY if m.role == "arm")


# ---------------------------------------------------------------------------------------------- the pins
_JSON_BLOCK = re.compile(r"```json\n(.*?)\n```", re.S)
_EXPECTED = re.compile(r'Expected\(\s*(\d+),\s*"([0-9a-f]{64}|PLACEHOLDER)"', re.S)


def _read(repo: Path, relative: str) -> str | None:
    target = repo / relative
    try:
        return target.read_text(encoding="utf-8")
    except OSError:
        return None


def _note_block(text: str | None) -> dict[str, Any] | None:
    """The one machine-readable block of a pre-registration note, or None."""
    if text is None:
        return None
    blocks = _JSON_BLOCK.findall(text)
    if len(blocks) != 1:
        return None
    try:
        return json.loads(blocks[0])
    except ValueError:
        return None


def _note_hashes(block: Mapping[str, Any] | None) -> dict[str, str]:
    registered = (block or {}).get("registered")
    if not isinstance(registered, Mapping):
        return {}
    return {rid: str(item.get("rule_hash")) for rid, item in registered.items() if isinstance(item, Mapping)}


def _od_arms_hashes(repo: Path) -> dict[str, str]:
    """The three hashes of ``od_arms.PREREGISTERED``, read from the TEXT of the file under ``repo`` (a scratch copy of
    the repository answers for itself, and a placeholder is read as one)."""
    text = _read(repo, OD_ARMS_SOURCE)
    if text is None:
        return {}
    start = text.find("PREREGISTERED:")
    end = text.find("RULE_FILES", start)
    if start < 0 or end < 0:
        return {}
    body = text[start:end]
    ids = re.findall(r'"(opening_drive@[a-z0-9_]+)":\s*Expected\(', body)
    hashes = [m.group(2) for m in _EXPECTED.finditer(body)]
    return dict(zip(ids, hashes, strict=False)) if len(ids) == len(hashes) else {}


def _pin_file_hashes(repo: Path) -> dict[str, str]:
    text = _read(repo, PIN_FILE)
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) == 3:
            out[parts[0]] = parts[1]
    return out


def pin_sources(repo: Path) -> dict[str, dict[str, str]]:
    """Every place the repository pins a hash: ``{source name: {rule id: hash or PLACEHOLDER}}``."""
    return {
        PIN_FILE: _pin_file_hashes(repo),
        OD_ARMS_SOURCE: _od_arms_hashes(repo),
        DRIVE_NOTE: _note_hashes(_note_block(_read(repo, DRIVE_NOTE))),
        LONG_NOTE: _note_hashes(_note_block(_read(repo, LONG_NOTE))),
    }


# ---------------------------------------------------------------------------------------------- the freeze
@dataclass(frozen=True)
class KeyDifference:
    key: str
    fixture: Any
    live: Any


def freeze_differences(frozen: FrozenConfig, fixture: Mapping[str, Any]) -> list[KeyDifference]:
    """The keys at which the live freeze and the fixture differ, in key order. A key in one and not the other is a
    difference (the missing side reads ``<absent>``)."""
    absent = "<absent>"
    live = dict(frozen.hashed_part()["values"])
    pinned = dict(fixture.get("values", {}))
    # compared as JSON text, as the hash reads them: 5 and 5.0 are two values, and so are 1 and true
    out = [KeyDifference(key, pinned.get(key, absent), live.get(key, absent))
           for key in sorted(set(live) | set(pinned))
           if (key in live) != (key in pinned) or json.dumps(live.get(key)) != json.dumps(pinned.get(key))]
    if dict(frozen.hashed_part()["declared"]) != dict(fixture.get("declared", {})):
        out.append(KeyDifference("<declared constants>", fixture.get("declared"), frozen.hashed_part()["declared"]))
    if fixture.get("schema") != frozen.hashed_part()["schema"]:
        out.append(KeyDifference("<schema>", fixture.get("schema"), frozen.hashed_part()["schema"]))
    return out


def fixture_text(frozen: FrozenConfig) -> str:
    """The freeze in the format of ``tests/fixtures/od_arms_freeze_2026_11_22.json``: the hashed part, no provenance, one-space
    indent, sorted keys, one trailing newline."""
    return json.dumps(frozen.hashed_part(), indent=1, sort_keys=True) + "\n"


# ---------------------------------------------------------------------------------------------- the report
@dataclass
class MemberResult:
    member: Member
    version: int | None = None
    rule_hash: str | None = None
    blocks_sha256: str | None = None
    would_register: bool = False
    refusal: str | None = None
    one_field: str | None = None      # None when fine (or not an arm), else the problem
    differs_in: list[str] = field(default_factory=list)


@dataclass
class Report:
    environment_names: list[str] = field(default_factory=list)
    cache_path: str = ""
    cache_sha256: str | None = None
    freeze_error: str | None = None
    differences: list[KeyDifference] = field(default_factory=list)
    fixture_error: str | None = None
    members: list[MemberResult] = field(default_factory=list)
    registry_line: str = ""
    expected_line: str = ""
    registry_problems: list[str] = field(default_factory=list)
    pin_lines: list[tuple[str, str, str]] = field(default_factory=list)       # (status, rule id, text)
    dead_note: str | None = None
    frozen: FrozenConfig | None = None
    sealed: list[tuple[str, str, str]] = field(default_factory=list)          # (status, note, text)


def _load_fixture(repo: Path) -> tuple[dict[str, Any] | None, str | None]:
    text = _read(repo, FIXTURE)
    if text is None:
        return None, f"{FIXTURE} not found under {repo}"
    try:
        data = json.loads(text)
    except ValueError as exc:
        return None, f"{FIXTURE} is not JSON: {exc}"
    if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
        return None, f"{FIXTURE} has no 'values' object"
    return data, None


def _expected_registry(status: store.Status, members: Sequence[MemberResult]) -> str:
    """What ``status`` should read after the family is registered: every control is new, every arm is a trial, and an arm
    whose rule id is already registered (version 2 of ``opening_drive@inverse``) takes the slot of the version it replaces."""
    registered = {r.rule.rule_id for r in status.rules}
    new_observed = sum(1 for m in members if m.member.role == "arm" and m.member.rule_id not in registered)
    trials = status.trial_count.total + ARM_COUNT if status.trial_count is not None else None
    after = (f"candidate {status.candidates}/{status.max_candidates}, observed {status.observed + new_observed}/"
             f"{status.max_observed}, controls {status.controls + CONTROL_COUNT}")
    if trials is not None:
        after += f", trial count {trials}"
    return after


def build_report(repo: Path, data_dir: Path, dead_path: Path, *, env: Mapping[str, str], now: dt.datetime) -> Report:
    """Read everything the check needs. Writes nothing."""
    report = Report()
    report.environment_names = sorted(tbot_environment(env))
    cache = data_dir / "config_cache.json"
    report.cache_path = str(cache)
    try:
        report.cache_sha256 = hashlib.sha256(cache.read_bytes()).hexdigest()
    except OSError as exc:
        report.freeze_error = f"the settings cache {cache} cannot be read: {exc}"
        return report
    try:
        frozen = build_frozen(env, cache, now=now)
    except (FrozenConfigError, ValueError) as exc:
        report.freeze_error = str(exc)
        return report
    report.frozen = frozen
    fixture, fixture_error = _load_fixture(repo)
    report.fixture_error = fixture_error
    if fixture is not None:
        report.differences = freeze_differences(frozen, fixture)
    dead = vocab.load_dead_families(dead_path)
    if not dead.loaded:
        report.dead_note = "the dead-family list is not loaded: " + ("; ".join(dead.notes) or str(dead_path))
    rules_root, trials = data_dir / "rules", data_dir / "trials.json"
    results: dict[str, MemberResult] = {}
    datas: dict[str, dict[str, Any]] = {}
    for member in FAMILY:
        result = MemberResult(member)
        results[member.rule_id] = result
        report.members.append(result)
        path = repo / member.path
        raw = intake.read_rule_file(path)
        if isinstance(raw, sc.Refusal):
            result.refusal = raw.reason
            continue
        try:
            checked = intake.check_file(path, root=rules_root, frozen=frozen, dead_families=dead, trials_json=trials)
        except (store.TrialCountError, OSError, ValueError) as exc:
            result.refusal = f"the registry cannot be read: {exc}"
            continue
        if checked.rule is not None:
            result.version = checked.rule.version
            result.rule_hash = checked.rule.rule_hash
            result.blocks_sha256 = od_arms.blocks_sha256(checked.rule.data)
            datas[member.rule_id] = od_arms.strip_freeze(raw)
        result.would_register = checked.would_register
        if checked.refusal is not None:
            result.refusal = checked.refusal.reason
    for result in report.members:
        member = result.member
        if member.role == "arm" and member.control in datas and member.rule_id in datas:
            diffs = od_arms.field_differences(datas[member.rule_id], datas[member.control])
            result.differs_in = diffs
            if len(diffs) != 1:
                result.one_field = (f"the arm differs from {member.control} in {len(diffs)} fields "
                                    f"({', '.join(diffs) or 'none'}); an arm changes exactly one")
    status = store.status(rules_root, trials_json=trials)
    report.registry_problems = list(status.problems)
    if status.trial_count is not None:
        c = status.trial_count
        report.registry_line = (f"candidate {status.candidates}/{status.max_candidates}, observed {status.observed}/"
                                f"{status.max_observed}, controls {status.controls}, trial count {c.total} (trials.json "
                                f"{c.trials_json_rows} + loop {c.loop_trials} + ledger ideas {c.ledger_ideas})")
    report.expected_line = _expected_registry(status, report.members)
    report.pin_lines = _pin_lines(repo, report.members)
    report.sealed = sealed_lines(repo)
    return report


PIN_STEP_FILES = (FIXTURE, PIN_FILE)
"""The two sealed files the pin step itself writes: a stale sha256 of one of them means "``apply`` has not run yet", not "the file
changed after the note"."""


def sealed_lines(repo: Path) -> list[tuple[str, str, str]]:
    """One verdict per entry of the ``sealed`` block of each note, and one for the state line of the long-term note. ``OK`` (the file
    has the sha256 the note says), ``UNPINNED`` (a placeholder, or a stale sha256 of a file the pin step writes) or ``FAIL`` (a file that
    is missing, or changed after the note was written, or a state line that says another thing than ``pin_status``). The rule hash does
    NOT cover the text of a rule file, so this is what notices a text-only edit of a seed."""
    out: list[tuple[str, str, str]] = []
    for note in (DRIVE_NOTE, LONG_NOTE):
        block = _note_block(_read(repo, note))
        if block is None:
            out.append(("FAIL", note, "no readable json block"))
            continue
        for relative, digest in sorted((block.get("sealed") or {}).items()):
            target = repo / relative
            if digest == PLACEHOLDER:
                out.append(("UNPINNED", note, f"{relative}: still PLACEHOLDER"))
            elif not target.is_file():
                out.append(("FAIL", note, f"{relative}: the sealed file is missing"))
            else:
                actual = hashlib.sha256(target.read_bytes()).hexdigest()
                if actual == digest:
                    out.append(("OK", note, relative))
                elif relative in PIN_STEP_FILES:
                    out.append(("UNPINNED", note, f"{relative}: the note seals {digest[:16]}, the file is {actual[:16]} "
                                                  "(the pin step has not written it yet)"))
                else:
                    out.append(("FAIL", note, f"{relative}: changed after the note was written: the note seals {digest[:16]}, "
                                              f"the file is {actual[:16]}"))
    text = _read(repo, LONG_NOTE)
    state, pin_status = note_state(text), (_note_block(text) or {}).get("pin_status")
    if state is None:
        out.append(("FAIL", LONG_NOTE, "no single state line ('**State of this note: ...')"))
    elif (state == "PREPARED") != (pin_status == PLACEHOLDER):
        out.append(("FAIL", LONG_NOTE, f"the header says {state} and pin_status says {pin_status}"))
    else:
        out.append(("OK", LONG_NOTE, f"the header says {state}, as pin_status does"))
    return out


def _pin_lines(repo: Path, members: Sequence[MemberResult]) -> list[tuple[str, str, str]]:
    """One verdict per member: ``OK`` (every source that pins it holds the computed hash), ``UNPINNED`` (a source holds
    ``PLACEHOLDER``, or the pin file has no line for it) or ``FAIL`` (a source holds another hash)."""
    sources = pin_sources(repo)
    out: list[tuple[str, str, str]] = []
    for result in members:
        rid = result.member.rule_id
        if result.rule_hash is None:
            out.append(("FAIL", rid, "no hash was computed (the file is refused above)"))
            continue
        held = {name: pins[rid] for name, pins in sources.items() if rid in pins}
        if PIN_FILE not in held:
            out.append(("UNPINNED", rid, f"no line in {PIN_FILE}"))
            continue
        wrong = {name: h for name, h in held.items() if h != PLACEHOLDER and h != result.rule_hash}
        if wrong:
            out.append(("FAIL", rid, "pin differs from the computed hash in " + "; ".join(
                f"{name} says {h[:16]}" for name, h in sorted(wrong.items())) + f" (computed {result.rule_hash[:16]})"))
            continue
        holders = [name for name, h in held.items() if h == PLACEHOLDER]
        if holders:
            out.append(("UNPINNED", rid, "still PLACEHOLDER in " + ", ".join(sorted(holders))))
            continue
        out.append(("OK", rid, f"pinned in {', '.join(sorted(held))}"))
    return out


def problems(report: Report, *, allow_unpinned: bool) -> list[str]:
    """Every line that makes ``check`` fail, each naming what is wrong. Empty means all OK."""
    out: list[str] = []
    if report.environment_names:
        out.append("environment: these TBOT_* variables are set and the freeze would hold them: "
                   + ", ".join(report.environment_names) + " (run under env -i)")
    if report.freeze_error:
        out.append(f"freeze: {report.freeze_error}")
        return out
    if report.fixture_error:
        out.append(f"fixture: {report.fixture_error}")
    for diff in report.differences:
        out.append(f"freeze moved: {diff.key}: fixture {diff.fixture!r}, now {diff.live!r}")
    if report.dead_note:
        out.append(report.dead_note)
    for problem in report.registry_problems:
        out.append(f"registry: {problem}")
    for result in report.members:
        rid = result.member.rule_id
        if not result.would_register:
            out.append(f"{rid}: would not register: {result.refusal}")
        if result.one_field:
            out.append(f"{rid}: {result.one_field}")
    for status, rid, text in report.pin_lines:
        if status == "FAIL" or (status == "UNPINNED" and not allow_unpinned):
            out.append(f"pin {rid}: {text}")
    for status, note, text in report.sealed:
        if status == "FAIL" or (status == "UNPINNED" and not allow_unpinned):
            out.append(f"sealed {Path(note).name}: {text}")
    return out


def render(report: Report, *, allow_unpinned: bool, out: TextIO) -> list[str]:
    """Print the report; return the problems."""
    def say(line: str = "") -> None:
        print(line, file=out)

    say("registration pin step: check (reads only; nothing is written, nothing is registered)")
    say(f"environment   {'OK, no TBOT_* variable the freeze would hold' if not report.environment_names else 'FAIL ' + ', '.join(report.environment_names)}")
    say(f"settings cache {report.cache_path}")
    say(f"cache sha256  {report.cache_sha256 or 'unreadable'}")
    if report.freeze_error:
        say(f"freeze        FAIL {report.freeze_error}")
    else:
        if report.fixture_error:
            say(f"freeze        FAIL {report.fixture_error}")
        elif not report.differences:
            say(f"freeze        OK, equal to {FIXTURE} key by key")
        else:
            say(f"freeze        FAIL, {len(report.differences)} key(s) differ from {FIXTURE}:")
            for diff in report.differences:
                say(f"              {diff.key}: fixture {diff.fixture!r} -> now {diff.live!r}")
        say(f"registry now  {report.registry_line or 'unreadable'}")
        say(f"expected after the family  {report.expected_line}")
        say("files:")
        pins = {rid: (status, text) for status, rid, text in report.pin_lines}
        for result in report.members:
            member = result.member
            line = (f"  {member.rule_id:42s} {member.role:7s} v{result.version if result.version is not None else '?'} "
                    f"hash {result.rule_hash or '-' * 8}")
            line += "  WOULD REGISTER" if result.would_register else f"  REFUSED: {result.refusal}"
            say(line)
            if result.differs_in:
                say(f"      differs from {member.control} in: {', '.join(result.differs_in)}")
            status, text = pins.get(member.rule_id, ("?", ""))
            say(f"      pin {status}: {text}")
        kept = [line for line in report.sealed if line[0] != "OK"]
        say(f"sealed files  {len(report.sealed) - len(kept)} of {len(report.sealed)} OK (each file of the `sealed` block of both notes "
            "against its sha256; the state line against pin_status)")
        for status, note, text in kept:
            say(f"      {status}: {Path(note).name}: {text}")
    found = problems(report, allow_unpinned=allow_unpinned)
    say()
    if found:
        say(f"CHECK FAILED ({len(found)}):")
        for line in found:
            say(f"  - {line}")
    else:
        say("CHECK OK" + (" (unpinned hashes allowed)" if allow_unpinned else ": every pin equals the hash register would give"))
    return found


# ---------------------------------------------------------------------------------------------- the other modes
def _pin_file_text(report: Report) -> str:
    return "".join(f"{m.member.rule_id} {m.rule_hash} {m.member.path}\n" for m in report.members)


def _gate_for_writing(report: Report, out: TextIO, *, need_fixture_equal: bool) -> bool:
    if report.environment_names:
        print("REFUSED: these TBOT_* variables would be frozen: " + ", ".join(report.environment_names)
              + " (run under env -i)", file=out)
        return False
    if report.freeze_error or report.frozen is None:
        print(f"REFUSED: {report.freeze_error}", file=out)
        return False
    if need_fixture_equal:
        if report.fixture_error or report.differences:
            print("REFUSED: the freeze is not equal to the fixture; write the fixture first (fixture --out FILE). "
                  + (report.fixture_error or "keys: " + ", ".join(d.key for d in report.differences)), file=out)
            return False
        bad = [m.member.rule_id for m in report.members if not m.would_register or m.one_field]
        if bad:
            print("REFUSED: these files would not register, or an arm differs in more than one field: " + ", ".join(bad),
                  file=out)
            return False
    return True


def _mode_fixture(report: Report, target: Path, out: TextIO) -> int:
    if not _gate_for_writing(report, out, need_fixture_equal=False):
        return 1
    assert report.frozen is not None
    old = None
    with contextlib.suppress(OSError, ValueError):
        old = json.loads(target.read_text(encoding="utf-8"))
    if isinstance(old, dict):
        for diff in freeze_differences(report.frozen, old):
            print(f"  moves {diff.key}: {diff.fixture!r} -> {diff.live!r}", file=out)
    text = fixture_text(report.frozen)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, target)
    print(f"wrote {target}\nsha256 {hashlib.sha256(text.encode('utf-8')).hexdigest()}", file=out)
    return 0


def _mode_pins(report: Report, target: Path, out: TextIO) -> int:
    if not _gate_for_writing(report, out, need_fixture_equal=True):
        return 1
    text = _pin_file_text(report)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, target)
    print(f"wrote {target}\nsha256 {hashlib.sha256(text.encode('utf-8')).hexdigest()}", file=out)
    return 0


def edit_lines(repo: Path, report: Report) -> list[str]:
    """For each place that holds a pin, ``file: old -> new``. A pin that already equals the new hash is not listed."""
    sources = pin_sources(repo)
    lines: list[str] = []
    for result in report.members:
        rid, new = result.member.rule_id, result.rule_hash
        if new is None:
            continue
        for name in (OD_ARMS_SOURCE, DRIVE_NOTE, LONG_NOTE):
            old = sources[name].get(rid)
            if old is not None and old != new:
                lines.append(f"{name}: {rid}: {old} -> {new}")
    return lines


def _mode_edits(repo: Path, report: Report, out: TextIO) -> int:
    if not _gate_for_writing(report, out, need_fixture_equal=False):
        return 1
    print("places that hold a pin (replace inside the json block of a note; the history in the notes stays as written):",
          file=out)
    for line in edit_lines(repo, report):
        print(f"  {line}", file=out)
    fixture_sha = hashlib.sha256((repo / FIXTURE).read_bytes()).hexdigest() if (repo / FIXTURE).exists() else None
    print(f"  fixture sha256 in `sealed` of both notes: {fixture_sha}", file=out)
    if (repo / PIN_FILE).exists():
        print(f"  pin file sha256 in `sealed` of the long-term note: {hashlib.sha256((repo / PIN_FILE).read_bytes()).hexdigest()}",
              file=out)
    else:
        print(f"  pin file: python scripts/registration_pin_step.py --data-dir DIR pins --out {PIN_FILE}", file=out)
    return 0


class PinEditError(RuntimeError):
    """A pin could not be found exactly once where it was expected: nothing was written for that file."""


_HASH = r'"(?:[0-9a-f]{64}|PLACEHOLDER)"'


STATE_LINE = re.compile(r"^\*\*State of this note: .*$", re.M)
"""The ONE line of the long-term note that says whether it is pinned. ``apply`` rewrites it; ``check`` reads it."""
STATE_PREPARED_WORDS = "PREPARED, NOT PINNED"
STATE_PINNED_LINE = (
    "**State of this note: PINNED.** The pin step ran (section 11): every hash of the block in section 6 is the one `register` gives "
    "under the freeze of that step, and the seal is the commit named in `tests/test_long_term_arms_preregistration.py`. This note "
    "registers nothing: the operator registers each file with `python scripts/rule_loop.py register FILE`.")


def note_state(text: str | None) -> str | None:
    """``PREPARED`` or ``PINNED`` as the one state line of the long-term note says, or None when it has none or says another thing."""
    found = STATE_LINE.findall(text or "")
    if len(found) != 1:
        return None
    if STATE_PREPARED_WORDS in found[0]:
        return "PREPARED"
    return "PINNED" if found[0].startswith("**State of this note: PINNED.**") else None


def _edited_text(text: str, edits: Sequence[tuple[str, str, str]], name: str) -> tuple[str, list[str]]:
    """``text`` with the values of its ONE json block edited, by text, so the note keeps its layout and its history. Each edit is
    ``(kind, key, new)``: ``rule_hash`` of a rule id, a ``sealed`` path, or ``pin_status``. Each must match exactly once."""
    match = _JSON_BLOCK.search(text)
    if match is None:
        raise PinEditError(f"{name} has no json block")
    region, done = match.group(1), []
    for kind, key, new in edits:
        if kind == "rule_hash":
            pattern = re.compile(r'("' + re.escape(key) + r'": \{[^{}]*?"rule_hash": )' + _HASH)
        elif kind == "sealed":
            pattern = re.compile(r'("' + re.escape(key) + r'": )' + _HASH)
        else:
            pattern = re.compile(r'("' + re.escape(key) + r'": )"(?:PLACEHOLDER|PINNED)"')
        found = pattern.findall(region)
        if len(found) != 1:
            raise PinEditError(f"{name}: {kind} {key}: found {len(found)} places, expected one")
        region = pattern.sub(lambda m, new=new: f'{m.group(1)}"{new}"', region)
        done.append(f"{name}: {kind} {key} = {new}")
    json.loads(region)                                             # the block still parses
    return text[:match.start(1)] + region + text[match.end(1):], done


def _edit_block(path: Path, edits: Sequence[tuple[str, str, str]]) -> list[str]:
    """:func:`_edited_text` on a file, written at once."""
    text, done = _edited_text(path.read_text(encoding="utf-8"), edits, path.name)
    path.write_text(text, encoding="utf-8")
    return done


def apply_pins(repo: Path, report: Report) -> list[str]:
    """Write every pin into the three files that hold one, and flip the state line of the long-term note to PINNED. Returns what was
    changed. **All or nothing:** the three new texts are made in memory first, and nothing is written if one of them cannot be made."""
    hashes = {m.member.rule_id: m.rule_hash for m in report.members}
    fixture_sha = hashlib.sha256((repo / FIXTURE).read_bytes()).hexdigest()
    pin_sha = hashlib.sha256((repo / PIN_FILE).read_bytes()).hexdigest()
    done: list[str] = []
    od = repo / OD_ARMS_SOURCE
    od_text = od.read_text(encoding="utf-8")
    for rule_id, old in _od_arms_hashes(repo).items():
        new = hashes[rule_id]
        if old == new:
            continue
        if od_text.count(old) != 1:
            raise PinEditError(f"{od}: the hash of {rule_id} is not in the file exactly once")
        od_text = od_text.replace(old, new)
        done.append(f"{od.name}: {rule_id} = {new}")
    drive_ids = [rid for rid in _od_arms_hashes(repo) if rid in hashes]
    drive_text, lines = _edited_text((repo / DRIVE_NOTE).read_text(encoding="utf-8"),
                                     [("rule_hash", rid, hashes[rid]) for rid in drive_ids] + [("sealed", FIXTURE, fixture_sha)],
                                     (repo / DRIVE_NOTE).name)
    done += lines
    long_ids = list((_note_block(_read(repo, LONG_NOTE)) or {}).get("registered", {}))
    long_text, lines = _edited_text(
        (repo / LONG_NOTE).read_text(encoding="utf-8"),
        [("rule_hash", rid, hashes[rid]) for rid in long_ids]
        + [("sealed", FIXTURE, fixture_sha), ("sealed", PIN_FILE, pin_sha), ("pin_status", "pin_status", "PINNED")],
        (repo / LONG_NOTE).name)
    done += lines
    if len(STATE_LINE.findall(long_text)) != 1:
        raise PinEditError(f"{LONG_NOTE}: the note must hold exactly one line that starts '**State of this note:'")
    long_text = STATE_LINE.sub(lambda _m: STATE_PINNED_LINE, long_text)
    done.append(f"{(repo / LONG_NOTE).name}: state line = PINNED")
    od.write_text(od_text, encoding="utf-8")
    (repo / DRIVE_NOTE).write_text(drive_text, encoding="utf-8")
    (repo / LONG_NOTE).write_text(long_text, encoding="utf-8")
    return done


def _mode_apply(repo: Path, report: Report, out: TextIO) -> int:
    if not _gate_for_writing(report, out, need_fixture_equal=True):
        return 1
    held = _pin_file_hashes(repo)
    wrong = [m.member.rule_id for m in report.members if held.get(m.member.rule_id) != m.rule_hash]
    if wrong:
        print("REFUSED: the pin file is missing or differs from the computed hashes for: " + ", ".join(wrong)
              + f" (run: pins --out {PIN_FILE})", file=out)
        return 1
    try:
        for line in apply_pins(repo, report):
            print(f"  {line}", file=out)
    except PinEditError as exc:
        print(f"REFUSED: {exc}", file=out)
        return 1
    print("pins written. Not written by this step: the dated prose of each note and the two SEAL_COMMIT constants.", file=out)
    return 0


def _unsafe_target(target: Path, data_dir: Path) -> str | None:
    """Why ``--out`` may not be written: this step never writes inside the data folder it reads, nor inside the bot's own folder."""
    resolved = target.resolve()
    for folder in (data_dir.resolve(), (Path.home() / ".trading-bot").resolve()):
        if resolved == folder or folder in resolved.parents:
            return f"{target} is inside {folder}: this step never writes there (give a path in the repository)"
    return None


def main(argv: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None, out: TextIO | None = None,
         now: dt.datetime | None = None) -> int:
    parser = argparse.ArgumentParser(prog="registration_pin_step.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", required=True, metavar="DIR",
                        help="a folder with config_cache.json, trials.json and rules/ (the live one is read only)")
    parser.add_argument("--repo-root", default=str(ROOT), help="where the rule files, the fixture and the notes are")
    parser.add_argument("--dead-families", default=None, metavar="FILE",
                        help=f"the dead-family list (default: <repo-root>/{DEFAULT_DEAD_FAMILIES})")
    commands = parser.add_subparsers(dest="command")
    check = commands.add_parser("check", help="the default: every check, nothing written")
    check.add_argument("--allow-unpinned", action="store_true", help="a PLACEHOLDER pin is reported, not a failure")
    check.add_argument("--report-only", action="store_true", help="print everything and exit 0")
    commands.add_parser("fixture", help="write the freeze as the fixture").add_argument("--out", required=True)
    commands.add_parser("pins", help="write the pin file").add_argument("--out", required=True)
    commands.add_parser("edits", help="print the old and the new text of every pin")
    commands.add_parser("apply", help="write the pins into the notes and the reader")
    args = parser.parse_args(argv)
    out = sys.stdout if out is None else out
    env = os.environ if env is None else env
    now = now or dt.datetime.now(ET)
    repo = Path(args.repo_root)
    dead_path = Path(args.dead_families) if args.dead_families else repo / DEFAULT_DEAD_FAMILIES
    command = args.command or "check"
    try:
        report = build_report(repo, Path(args.data_dir), dead_path, env=env, now=now)
    except (OSError, ValueError, FrozenConfigError) as exc:
        print(f"error: {exc}", file=out)
        return 2
    if command in ("fixture", "pins"):
        problem = _unsafe_target(Path(args.out), Path(args.data_dir))
        if problem:
            print(f"REFUSED: {problem}", file=out)
            return 1
    if command == "fixture":
        return _mode_fixture(report, Path(args.out), out)
    if command == "pins":
        return _mode_pins(report, Path(args.out), out)
    if command == "edits":
        return _mode_edits(repo, report, out)
    if command == "apply":
        return _mode_apply(repo, report, out)
    allow = bool(getattr(args, "allow_unpinned", False))
    found = render(report, allow_unpinned=allow, out=out)
    if getattr(args, "report_only", False):
        return 0
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
