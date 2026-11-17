"""Where registered rules live: files, a log, a trial count, two caps (LEARNING-LOOP T1.2).

The rules root (default ``~/.trading-bot/rules/``, always injectable) holds:

* ``inbox/``: files waiting to be checked. Nothing here is a rule yet.
* ``registered/<rule_id>.v<N>.<hash>.json``: one file per registered rule version. Written
  once, read-only, never changed. The hash in the name is the rule's own hash.
* ``registry_log.jsonl``: append-only. One line per event (``registered``, ``refused``,
  ``retired``), numbered ``seq`` 1, 2, 3 with no gap. It also keeps a SHA-256 of each
  registered file's whole bytes, so a hand edit to a header field the rule hash does not
  cover (the hypothesis, the ``paper_setting``) is still seen.
* ``trial_count.json``: the loop's own part of the trial count (see below).
* ``tmp/`` and ``.lock``: scratch space and the lock that serialises writers.

**Writes** go to a temporary file in ``tmp/`` and are renamed into place (a registered file
is hard-linked, which cannot overwrite). A registration writes in this order: the trial
count, the file, the log line. A crash between two of them is repaired by registering the
same rule again: the count is a set of hashes, so it cannot be raised twice; a file with no
log line is an *orphan*, which the next registration of the same rule adopts.

**Reads re-validate everything.** Every registered file is parsed with the duplicate-key
refusal, validated as a registered rule, its hash recomputed and compared with its file
name, and its digest compared with the log. Any difference raises :class:`RegistryDamaged`,
and nothing is registered while the registry is damaged.

**The trial count** is the number of configurations ever evaluated, because a result that
does not say how many were tried cannot be read (Bailey et al.; ``tbot.research.trials``).
It is the rows of the bot's ``trials.json`` (read only), plus the loop's own count (one per
distinct rule hash it registered; a control is not a trial), plus the ledger ideas given to
it that were not counted before. It never falls: a lower total than the highest ever seen
raises :class:`TrialCountFell`. A refusal is not a trial.

**Caps** (plan P12): at most 7 candidate and 20 observed rules at a time. At a full cap a
registration is refused, with the reason. A retired rule (a ``retired`` event, written by a
later task) frees its slot; a control is not counted.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab

__all__ = [
    "MAX_CANDIDATES", "MAX_OBSERVED", "Layout", "Registered", "Registration",
    "RegistryDamaged", "Standing", "Status", "TrialCount", "TrialCountError", "TrialCountFell",
    "default_rules_root", "layout", "log_refusal", "read_log", "register", "registered_rules",
    "registrable", "retire", "save_inbox", "standing", "status", "trial_count",
]

MAX_CANDIDATES = 7
MAX_OBSERVED = 20
EVENTS = ("registered", "refused", "retired")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_@-]{0,63}$")
_FILE_NAME = re.compile(
    r"^(?P<id>[a-z0-9][a-z0-9_@-]{0,63})\.v(?P<version>[1-9][0-9]*)\.(?P<hash>[0-9a-f]{64})\.json$")


class RegistryDamaged(RuntimeError):
    """A registered file, the log or the count file is not what it should be."""


class TrialCountError(RuntimeError):
    """The bot's trial file, or the loop's count file, could not be read as a count."""


class TrialCountFell(TrialCountError):
    """The trial count is lower than one already seen. A count that falls is an error."""


def default_rules_root() -> Path:
    """``~/.trading-bot/rules``. Only a default: every function takes the root."""
    return Path.home() / ".trading-bot" / "rules"


@dataclass(frozen=True)
class Layout:
    """The paths under one rules root."""

    root: Path
    inbox: Path
    registered: Path
    tmp: Path
    log: Path
    count: Path
    lock: Path


def layout(root: str | Path) -> Layout:
    base = Path(root)
    return Layout(root=base, inbox=base / "inbox", registered=base / "registered",
                  tmp=base / "tmp", log=base / "registry_log.jsonl",
                  count=base / "trial_count.json", lock=base / ".lock")


# --------------------------------------------------------------------- file writing
def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError:                                  # a filesystem that cannot sync a directory
        pass
    finally:
        os.close(fd)


def _temp_file(lay: Layout, text: str, mode: int) -> Path:
    lay.tmp.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=lay.tmp, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(name, mode)
    return Path(name)


def _replace_file(lay: Layout, path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temporary file and a rename."""
    tmp = _temp_file(lay, text, 0o644)
    try:
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
    _fsync_dir(path.parent)


def _publish_new(lay: Layout, final: Path, text: str, *, mode: int = 0o444) -> bool:
    """Create ``final`` with ``text``; False if the name is already taken.

    A hard link cannot replace a file, so nothing published here is ever overwritten."""
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_file(lay, text, mode)
    try:
        os.link(tmp, final)
    except FileExistsError:
        return False
    finally:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
    _fsync_dir(final.parent)
    return True


def save_inbox(root: str | Path, name: str, text: str) -> Path:
    """Write ``inbox/<name>.json`` for the operator to edit. Never overwrites: a name already
    taken raises ``FileExistsError``. ``name`` is a rule id, not a path."""
    if not _NAME.match(name):
        raise ValueError(f"{name!r} is not a usable file name: 1 to 64 characters of a-z, 0-9, "
                         "_, @ or -, starting with a letter or digit")
    lay = layout(root)
    final = lay.inbox / f"{name}.json"
    if not _publish_new(lay, final, text, mode=0o644):
        raise FileExistsError(f"{final} already exists; edit it or choose another name")
    return final


@contextlib.contextmanager
def _locked(lay: Layout) -> Iterator[None]:
    lay.root.mkdir(parents=True, exist_ok=True)
    fd = os.open(lay.lock, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


# ------------------------------------------------------------------------- the log
def _read_log_file(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise RegistryDamaged(f"{path.name} ends in a torn line: a write was cut off")
    events: list[dict[str, Any]] = []
    for number, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        try:
            event = sc.parse_rule_text(line)
        except sc.RuleFileError as exc:
            raise RegistryDamaged(f"{path.name} line {number}: {exc}") from exc
        if event.get("seq") != number:
            raise RegistryDamaged(f"{path.name} line {number} has seq {event.get('seq')!r}: "
                                  "a line was deleted, moved or repeated")
        if event.get("event") not in EVENTS:
            raise RegistryDamaged(f"{path.name} line {number}: unknown event "
                                  f"{event.get('event')!r}")
        events.append(event)
    return events


def read_log(root: str | Path) -> list[dict[str, Any]]:
    """Every event in the log, checked: numbered without a gap, each a known kind."""
    return _read_log_file(layout(root).log)


def _append_event(lay: Layout, event: Mapping[str, Any], *, now: dt.datetime) -> dict[str, Any]:
    """Append one line. The caller holds the lock."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    seq = len(_read_log_file(lay.log)) + 1
    line = {"seq": seq, "at": now.isoformat(), **event}
    data = (sc.canonical_json(line) + "\n").encode("utf-8")
    lay.root.mkdir(parents=True, exist_ok=True)
    fd = os.open(lay.log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    return line


def log_refusal(root: str | Path, *, source: str, rule_id: str | None, reason: str,
                now: dt.datetime) -> None:
    """Keep a refusal and its reason in the log (stage S0). It is not a trial."""
    lay = layout(root)
    with _locked(lay):
        _append_event(lay, {"event": "refused", "source": source, "rule_id": rule_id,
                            "reason": reason}, now=now)


def retire(root: str | Path, rule_id: str, *, version: int, reason: str,
           now: dt.datetime) -> bool:
    """Retire ``rule_id``: one ``retired`` line in the log (LEARNING-LOOP T3.2, S5).

    A retired rule frees its slot and is never revived (a new rule starts under a new id). The
    rule's lots are NOT closed: they run out under their own version in the replay. Written under
    the same lock as a registration. Returns ``False`` when the rule is already retired (nothing is
    written twice), raises ``ValueError`` for a rule never registered or a naive ``now``.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    lay = layout(root)
    with _locked(lay):
        events = _read_log_file(lay.log)
        if not any(ev["event"] == "registered" and ev["rule_id"] == rule_id for ev in events):
            raise ValueError(f"{rule_id} was never registered, so it cannot be retired")
        if rule_id in _standing(events).retired:
            return False
        _append_event(lay, {"event": "retired", "rule_id": rule_id, "version": version,
                            "reason": reason}, now=now)
    return True


# ------------------------------------------------------------------ standing, caps
@dataclass(frozen=True)
class Standing:
    """Which rules stand, from the log: the latest version of each rule not retired."""

    candidates: int
    observed: int
    controls: int
    active: Mapping[str, Mapping[str, Any]]
    latest: Mapping[str, Mapping[str, Any]]
    retired: frozenset[str]


def _standing(events: Sequence[Mapping[str, Any]]) -> Standing:
    latest: dict[str, Mapping[str, Any]] = {}
    retired: set[str] = set()
    for event in events:
        if event["event"] == "registered":
            latest[event["rule_id"]] = event
        elif event["event"] == "retired":
            retired.add(event["rule_id"])
    active = {rid: ev for rid, ev in latest.items() if rid not in retired}
    count = {s: sum(1 for ev in active.values() if ev["status"] == s)
             for s in ("candidate", "observed", "control")}
    return Standing(candidates=count["candidate"], observed=count["observed"],
                    controls=count["control"], active=active, latest=latest,
                    retired=frozenset(retired))


def standing(root: str | Path) -> Standing:
    return _standing(read_log(root))


def _machine_ancestors(events: Sequence[Mapping[str, Any]], rule_id: str
                       ) -> list[Mapping[str, Any]]:
    """Every registered version of ``rule_id`` made by a model, the council or a learner.

    The origin is read from the registered file, where the file's author wrote it: it holds only
    if the intake that takes a machine's file in stamps the origin from the inbox it arrived
    through (plan T4.1), never from the file's own text."""
    return [ev for ev in events if ev["event"] == "registered" and ev["rule_id"] == rule_id
            and ev["origin"] in vocab.MACHINE_ORIGINS]


def _decide(events: Sequence[Mapping[str, Any]], rule: sc.Rule) -> sc.Refusal | None:
    """Would the log let this rule in? Pure: the duplicate, version and cap rules."""
    def no(*reasons: str) -> sc.Refusal:
        return sc.Refusal(rule.rule_id, reasons)

    st = _standing(events)
    by_hash = {ev["hash"]: ev for ev in events if ev["event"] == "registered"}
    twin = by_hash.get(rule.rule_hash)
    if twin is not None:
        return no(f"duplicate: this rule is identical to {twin['rule_id']} version "
                  f"{twin['version']} (hash {twin['hash'][:12]}); a renamed rule is the same rule")
    if rule.rule_id in st.retired:
        return no(f"{rule.rule_id} is retired; start a new rule instead of reviving it")
    last = st.latest.get(rule.rule_id)
    if last is None:
        if rule.version != 1:
            return no(f"version {rule.version} of {rule.rule_id}, but no earlier version is "
                      "registered: a new rule starts at version 1")
    elif rule.version <= last["version"]:
        return no(f"{rule.rule_id} is already registered (version {last['version']}): a "
                  f"changed rule is version {last['version'] + 1} with parent {last['hash']}")
    elif rule.version != last["version"] + 1:
        return no(f"version {rule.version} skips version {last['version'] + 1} of "
                  f"{rule.rule_id}")
    elif rule.data["parent"] != last["hash"]:
        return no(f"parent {rule.data['parent']} is not the hash of {rule.rule_id} version "
                  f"{last['version']} ({last['hash']})")
    ancestors = _machine_ancestors(events, rule.rule_id)
    if ancestors and rule.status_wanted != "control":
        names = ", ".join(f"version {ev['version']} by {ev['origin']}" for ev in ancestors)
        if rule.data["paper_setting"] is not None:
            return no(f"{rule.rule_id} has a machine ancestor ({names}): a rule whose lineage a "
                      "model, the council or a learner touched may not carry a paper_setting; "
                      "a person writes the rule afresh under a new id")
        if rule.status_wanted == "candidate" and last is not None \
                and last["status"] == "observed":
            return no(f"{rule.rule_id} has a machine ancestor ({names}): it may not move from "
                      "observed to candidate; a person writes the rule afresh under a new id")
    status = rule.status_wanted
    cap = {"candidate": MAX_CANDIDATES, "observed": MAX_OBSERVED}.get(status)
    if cap is not None:
        others = sum(1 for rid, ev in st.active.items()
                     if rid != rule.rule_id and ev["status"] == status)
        if others >= cap:
            return no(f"{others} {status} rules are registered and the cap is {cap}: "
                      f"retire one before adding another")
    return None


# ------------------------------------------------------------------- the trial count
@dataclass(frozen=True)
class TrialCount:
    """The parts of the count and their sum."""

    trials_json_rows: int
    loop_trials: int
    ledger_ideas: int
    total: int
    high_water: int


def _idea(text: str) -> str:
    key = " ".join(str(text).lower().split())
    if not key:
        raise ValueError("a ledger idea must not be empty")
    return key


def _trial_rows(path: str | Path) -> int:
    target = Path(path)
    if not target.exists():
        raise TrialCountError(f"trial file {target} not found: without it the count is "
                              "understated, and a count that is too low is the error to avoid")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise TrialCountError(f"trial file {target} is unreadable: {exc}") from exc
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise TrialCountError(f"trial file {target} must be an object of rows")
    return len(data)


def _counted_in_log(events: Sequence[Mapping[str, Any]]) -> set[str]:
    return {ev["hash"] for ev in events if ev["event"] == "registered" and ev.get("counted")}


def _read_count(lay: Layout, events: Sequence[Mapping[str, Any]] | None = None
                ) -> dict[str, Any]:
    """The loop's own count state, checked against the log.

    The log is a second witness: every counted registration it holds must be in the count
    file. A count file that is missing, or lacks a hash the log counted, was deleted or reset,
    and a fresh count would claim fewer things were tried than were. Raises
    :class:`TrialCountError`; a registry with no counted registration has no file to lose."""
    logged = _counted_in_log(_read_log_file(lay.log) if events is None else events)
    if not lay.count.exists():
        if logged:
            raise TrialCountError(
                f"the count file {lay.count.name} is missing but the log shows {len(logged)} "
                "counted registration(s): it was deleted, and a fresh count would claim "
                "fewer things were tried")
        return {"schema": 1, "counted_hashes": [], "ledger_ideas": [], "high_water": 0}
    try:
        state = json.loads(lay.count.read_text(encoding="utf-8"))
        ok = (isinstance(state, dict) and state.get("schema") == 1
              and isinstance(state.get("counted_hashes"), list)
              and isinstance(state.get("ledger_ideas"), list)
              and type(state.get("high_water")) is int)
    except (OSError, ValueError, RecursionError):
        ok = False
    if not ok:
        raise TrialCountError(f"{lay.count} is unreadable; it will not be rewritten until it is "
                              "repaired, because a fresh count would claim nothing was tried")
    lost = logged - set(state["counted_hashes"])
    if lost:
        raise TrialCountError(
            f"the count file lacks {len(lost)} rule hash(es) the log shows as counted: it was "
            "emptied or reset, and a fresh count would claim fewer things were tried")
    return state


def trial_count(root: str | Path, trials_json: str | Path,
                ledger_ideas: Iterable[str] = ()) -> TrialCount:
    """The trial count now. Read only. Raises :class:`TrialCountFell` if it is below a count
    seen before."""
    lay = layout(root)
    events = _read_log_file(lay.log)
    state = _read_count(lay, events)
    rows = _trial_rows(trials_json)
    ideas = {_idea(i) for i in state["ledger_ideas"]} | {_idea(i) for i in ledger_ideas}
    total = rows + len(set(state["counted_hashes"])) + len(ideas)
    floor = max([state["high_water"], *(ev.get("trial_count_after", 0) for ev in events
                                          if ev["event"] == "registered")])
    if total < floor:
        raise TrialCountFell(f"the trial count fell from {floor} to {total}: the bot's trial "
                             "file lost rows, or the count file was changed")
    return TrialCount(trials_json_rows=rows, loop_trials=len(set(state["counted_hashes"])),
                      ledger_ideas=len(ideas), total=total, high_water=state["high_water"])


def _add_trial(lay: Layout, rule_hash: str, *, ledger_ideas: Iterable[str] = (),
               now: dt.datetime, trials_rows: int = 0) -> None:
    """Count a rule hash and any new ledger ideas, once. The caller holds the lock."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    state = _read_count(lay)
    hashes = set(state["counted_hashes"]) | {rule_hash}
    ideas = {_idea(i) for i in state["ledger_ideas"]} | {_idea(i) for i in ledger_ideas}
    total = trials_rows + len(hashes) + len(ideas)
    state = {"schema": 1, "counted_hashes": sorted(hashes), "ledger_ideas": sorted(ideas),
             "high_water": max(state["high_water"], total)}
    lay.root.mkdir(parents=True, exist_ok=True)
    _replace_file(lay, lay.count, json.dumps(state, indent=2, sort_keys=True) + "\n")


def _save_ideas(lay: Layout, ledger_ideas: Iterable[str], *, trials_rows: int) -> None:
    """Count new ledger ideas with no rule attached (a control registration)."""
    state = _read_count(lay)
    ideas = {_idea(i) for i in state["ledger_ideas"]} | {_idea(i) for i in ledger_ideas}
    if ideas == set(state["ledger_ideas"]):
        return
    total = trials_rows + len(set(state["counted_hashes"])) + len(ideas)
    state = {**state, "ledger_ideas": sorted(ideas),
             "high_water": max(state["high_water"], total)}
    _replace_file(lay, lay.count, json.dumps(state, indent=2, sort_keys=True) + "\n")


# ----------------------------------------------------------------- registered files
@dataclass(frozen=True)
class Registered:
    """A registered rule as read back, with the digest of its file."""

    rule: sc.Rule
    path: Path
    file_sha256: str


def _scan(lay: Layout, events: Sequence[Mapping[str, Any]]
          ) -> tuple[list[Registered], list[str], list[str]]:
    """Read every registered file. ``(rules, orphans, stale)``.

    **Integrity** is checked against the versions the file itself names and raises
    :class:`RegistryDamaged`: the name is a registered file's name; the text parses (no repeated
    key); the rule hash recomputed from the content equals the hash in the name; the digest of
    the bytes equals the log's. An *orphan* is a file with no log line (a registration that
    crashed after writing it).

    **Currency** is a different question and not damage: ``validate_rule`` runs on what is left,
    and a rule that today's code would refuse (a setting removed from the defaults, a range
    moved, a format version this code does not read) is *stale*. It is listed with the reason,
    left out of the rules returned, and does not stop a later registration."""
    logged = {(ev["rule_id"], ev["version"], ev["hash"]): ev
              for ev in events if ev["event"] == "registered"}
    found: list[Registered] = []
    orphans: list[str] = []
    stale: list[str] = []
    seen: set[tuple[str, int, str]] = set()
    files = sorted(lay.registered.iterdir()) if lay.registered.is_dir() else []
    for path in files:
        if path.name.startswith("."):
            continue                 # a hidden file (Finder's .DS_Store) is not a rule file
        match = _FILE_NAME.match(path.name)
        if match is None:
            raise RegistryDamaged(f"registered/{path.name} is not a registered rule file")
        data = path.read_bytes()
        try:
            raw = sc.parse_rule_text(data.decode("utf-8"))
        except (sc.RuleFileError, UnicodeDecodeError) as exc:
            raise RegistryDamaged(f"registered/{path.name}: {exc}") from exc
        key = (match["id"], int(match["version"]), match["hash"])
        try:
            content = (raw.get("rule_id"), raw.get("version"), sc.rule_hash(raw))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise RegistryDamaged(f"registered/{path.name}: its content cannot be hashed "
                                  f"({type(exc).__name__}: {exc})") from exc
        if content != key:
            raise RegistryDamaged(
                f"registered/{path.name}: its content hashes to {content[2]}, as {content[0]} "
                f"version {content[1]}; the name says otherwise (the rule hash does not match)")
        seen.add(key)
        event = logged.get(key)
        if event is None:
            orphans.append(path.name)
            continue
        digest = hashlib.sha256(data).hexdigest()
        if digest != event["file_sha256"]:
            raise RegistryDamaged(f"registered/{path.name}: the file's digest differs from "
                                  "the log's: it was changed after registration")
        checked = sc.validate_rule(raw, registered=True)
        if isinstance(checked, sc.Refusal):
            stale.append(f"{path.name}: no longer allowed by current code: {checked.reason}")
            continue
        found.append(Registered(rule=checked, path=path, file_sha256=digest))
    missing = sorted(f"{k[0]}.v{k[1]}" for k in set(logged) - seen)
    if missing:
        raise RegistryDamaged(f"the log names registered rules whose file is missing: {missing}")
    return found, orphans, stale


def registered_rules(root: str | Path) -> list[Registered]:
    """Every registered rule, re-validated, oldest file name first."""
    lay = layout(root)
    return _scan(lay, _read_log_file(lay.log))[0]


# -------------------------------------------------------------------- registering
@dataclass(frozen=True)
class Registration:
    """What a successful registration did."""

    rule_id: str
    version: int
    rule_hash: str
    path: Path
    counted: bool
    trial_count: int


def _without_provenance(data: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(data)
    frozen = out.get("frozen_config")
    if isinstance(frozen, Mapping):
        out["frozen_config"] = {k: v for k, v in frozen.items() if k != "provenance"}
    return out


def _is_this_rule(existing: bytes, rule: sc.Rule) -> bool:
    """Is a file already on disk under this rule's name the same rule, from a crashed attempt?

    The CLI freezes the configuration afresh on every run, so a retry's file differs from the
    orphan in ``frozen_at`` (and the cache path, if it moved). What must be the same: the rule
    hash, and every other field of the rule. If it is, the orphan is adopted as it stands, and
    the log keeps the digest of the orphan's own bytes."""
    try:
        raw = sc.parse_rule_text(existing.decode("utf-8"))
    except (sc.RuleFileError, UnicodeDecodeError):
        return False
    found = sc.validate_rule(raw, registered=True)
    return (isinstance(found, sc.Rule) and found.rule_hash == rule.rule_hash
            and _without_provenance(found.data) == _without_provenance(rule.data))


def registrable(root: str | Path, rule: sc.Rule, *, trials_json: str | Path,
                ledger_ideas: Iterable[str] = ()) -> sc.Refusal | None:
    """The refusal :func:`register` would give, or None. Reads only: nothing is written."""
    if rule.rule_hash is None:
        return sc.Refusal(rule.rule_id, ("the rule has no frozen config yet, so it has no "
                                         "hash and cannot be registered",))
    lay = layout(root)
    try:
        events = _read_log_file(lay.log)
        _scan(lay, events)
    except RegistryDamaged as exc:
        return sc.Refusal(rule.rule_id, (f"the registry is damaged: {exc}",))
    trial_count(root, trials_json, ledger_ideas)
    return _decide(events, rule)


def register(root: str | Path, rule: sc.Rule, *, trials_json: str | Path,
             ledger_ideas: Iterable[str] = (), now: dt.datetime,
             operator_confirmed: bool = False) -> Registration | sc.Refusal:
    """Register a validated, frozen rule, or refuse it with the reason (and keep the refusal).

    **An operator's rule needs ``operator_confirmed=True``.** The command line passes it only
    after it has asked the operator, at a terminal, to type the rule id (plan P22: agents never
    register his rule). Be plain about what that is: a speed bump for an agent that runs
    commands, not a lock. Nothing stops code from passing ``True``; the protection is that the
    only caller that does is the command line's confirmation, and that a refusal is kept in
    the log, so an attempt leaves a line.

    Under one lock: check the registry, decide (duplicate, version, cap), count the trial,
    write the file, write the log line. Raises ``ValueError`` for a rule with no frozen
    config or a naive ``now``, :class:`TrialCountFell` or :class:`TrialCountError` when the
    count cannot be trusted. A damaged registry is a refusal, and nothing is written.
    """
    if rule.rule_hash is None:
        raise ValueError("a rule with no frozen config cannot be registered")
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    lay = layout(root)
    ideas = list(ledger_ideas)
    text = sc.render_file(rule.data)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    name = f"{rule.rule_id}.v{rule.version}.{rule.rule_hash}.json"
    with _locked(lay):
        try:
            events = _read_log_file(lay.log)
            _scan(lay, events)
        except RegistryDamaged as exc:
            return sc.Refusal(rule.rule_id, (
                f"the registry is damaged, so nothing was registered: {exc}",))
        trial_count(root, trials_json, ideas)                     # raises if it fell
        rows = _trial_rows(trials_json)
        refusal = _decide(events, rule)
        if refusal is None and rule.origin == "operator" and not operator_confirmed:
            refusal = sc.Refusal(rule.rule_id, (
                f"{rule.rule_id} is the operator's rule, and only the operator registers it: "
                "the command line asks him to confirm at a terminal",))
        if refusal is not None:
            _append_event(lay, {"event": "refused", "source": name, "rule_id": rule.rule_id,
                                "reason": refusal.reason}, now=now)
            return refusal
        counted = rule.status_wanted != "control"
        if counted:
            _add_trial(lay, rule.rule_hash, ledger_ideas=ideas, now=now, trials_rows=rows)
        elif ideas:
            _save_ideas(lay, ideas, trials_rows=rows)
        final = lay.registered / name
        recovered = False
        if not _publish_new(lay, final, text):
            existing = final.read_bytes()
            if not _is_this_rule(existing, rule):
                return sc.Refusal(rule.rule_id, (
                    f"registered/{name} already exists with different content: nothing was "
                    "registered",))
            digest = hashlib.sha256(existing).hexdigest()
            recovered = True                        # an orphan from a crashed registration
        after = trial_count(root, trials_json).total
        _append_event(lay, {
            "event": "registered", "rule_id": rule.rule_id, "version": rule.version,
            "hash": rule.rule_hash, "origin": rule.origin, "status": rule.status_wanted,
            "file": name, "file_sha256": digest, "counted": counted,
            "machine_ancestor": bool(_machine_ancestors(events, rule.rule_id)),
            "trial_count_after": after, "recovered": recovered}, now=now)
    return Registration(rule_id=rule.rule_id, version=rule.version, rule_hash=rule.rule_hash,
                        path=final, counted=counted, trial_count=after)


# ----------------------------------------------------------------------- the status
@dataclass(frozen=True)
class Status:
    """Everything ``rule_loop.py status`` reports."""

    root: Path
    rules: tuple[Registered, ...]
    orphans: tuple[str, ...]
    problems: tuple[str, ...]
    candidates: int
    observed: int
    controls: int
    max_candidates: int
    max_observed: int
    trial_count: TrialCount | None
    stale: tuple[str, ...] = ()
    """Registered rules that today's code no longer allows, each with its reason. Not damage."""
    counted_without_rule: tuple[str, ...] = ()
    """Rule hashes the count holds that have neither a log line nor an orphan file: a registration
    that crashed after counting and before writing its file. The count keeps them (a configuration
    tried and dropped still counts) and registering the same rule again clears them. Not damage."""


def status(root: str | Path, *, trials_json: str | Path,
           ledger_ideas: Iterable[str] = ()) -> Status:
    """Read the whole registry and say what is wrong with it. Never writes, never raises
    for a damaged registry or an unreadable count: those are listed in ``problems``."""
    lay = layout(root)
    problems: list[str] = []
    rules: list[Registered] = []
    orphans: list[str] = []
    stale: list[str] = []
    st = _standing([])
    events: list[dict[str, Any]] = []
    try:
        events = _read_log_file(lay.log)
        st = _standing(events)
        rules, orphans, stale = _scan(lay, events)
    except RegistryDamaged as exc:
        problems.append(f"registry damaged: {exc}")
    count: TrialCount | None = None
    try:
        count = trial_count(root, trials_json, ledger_ideas)
    except (TrialCountError, RegistryDamaged) as exc:
        problems.append(str(exc))
    unregistered: list[str] = []
    if not problems:
        known = {ev["hash"] for ev in events if ev["event"] == "registered"}
        known |= {m["hash"] for m in (_FILE_NAME.match(n) for n in orphans) if m}
        unregistered = sorted(set(_read_count(lay, events)["counted_hashes"]) - known)
    return Status(root=lay.root, rules=tuple(rules), orphans=tuple(orphans),
                  problems=tuple(dict.fromkeys(problems)), candidates=st.candidates,
                  observed=st.observed, controls=st.controls, max_candidates=MAX_CANDIDATES,
                  max_observed=MAX_OBSERVED, trial_count=count, stale=tuple(stale),
                  counted_without_rule=tuple(unregistered))
