"""The pre-registration record, append-only, and the guard a purchase must pass
(LEARNING-LOOP T2.3 and the rules of T2.4; plan sections 3-4, register R3c-B3).

Files under ``<root>/preregistration/``, where ``<root>`` is the loop's own folder
(``~/.trading-bot/rule_loop/`` for the operator, a temporary folder in every test):

* ``registrations.jsonl``: one canonical-JSON line per registration. A line holds its number
  (``seq``, 1, 2, 3 with no gap), the time it was written (timezone-aware), the SHA-256 of the
  record (``content_sha256``) and of its lists and its tests alone, the SHA-256 of the line before it
  (``prev_sha256``, a chain), and the record itself. A registration is only ever appended: a second
  one never rewrites the first, and the same record registered again is not written twice.
* ``purchases.jsonl``: one line per purchase the guard authorised: ``seq``, the guard's own clock, the
  purpose, the list, the sessions, the registration it relied on (its number, the hash of its record
  and the hash of its LINE), and ``prev_sha256``, the hash of the purchase line before it. The first
  line is "the first purchase row".
* ``frame-<sha256>.json``: the frame rows (date, volatility, reason for each session of the window) the
  lists were drawn from, read-only, named by the digest the record carries. With it :func:`verify`
  draws the lists again, without the tape, and compares them with the registered ones.

**Reads re-check everything**: no torn last line, no repeated key, ``seq`` without a gap, both chains,
the hash of every record, the line a purchase row relied on, times that do not go backwards. Anything
else raises :class:`PreregistrationDamaged`, and nothing is registered or authorised from a damaged
record.

**The lock.** After the first purchase row everything but the rule entries (and the tape files read,
``frame.source``) is fixed: the session lists, the tests and error rates, the draw, the purchase order,
the frame, the notes, and every rule entry already registered, field by field (an entry with the same
hash and another statement of which lists apply to it is a rule judged on other terms). A change to any
of them is refused with :class:`ListsLocked`, and the reason names the purchase. A later registration
may only add rules, and may record a rule's list C choice until a list C session is authorised. Before any purchase a
changed list is a correction: it is appended beside the first, and the first stays.

**The guard.** :func:`check_purchase` refuses a purchase unless a registration exists whose time is
before the purchase, and says which of the two failed. A purchase names one of the registered lists
(``A``, ``B``, ``C`` the blocks, ``C-singles``, ``R1`` row 1, ``R4`` row 4) and only sessions on it (a
session of a reserve counts), and a session is authorised once. List C is bought a block at a time:
a purchase that names a session of a block names all 10 of its sessions. :func:`authorise_purchase` does the
same under the lock, stamps the row with its own clock (never a caller's time), refuses a clock reading
earlier than the newest registration or the newest purchase row, and writes the purchase row. Both are
meant to be called by any purchase path before it spends; neither spends, reads the ledger or opens a
connection. Nothing is created unless something is kept: a refusal leaves no folder behind.

**What is not claimed.** The record proves ORDER, not time: a time on a line is this machine's clock.
The chain protects a line by the line AFTER it: the newest registration, and a tail of purchase rows,
can be rewritten or cut without a trace unless the hash of that line was kept somewhere else. A purchase
row protects the registration line it relied on; nothing protects the newest purchase row. So the line
hash printed by ``preregister --write`` and ``purchase-check --record`` is to be committed to git
before the first purchase row, and after each. A purchase path that does not call the guard is not
stopped by it: wiring each path is the purchase task's own step.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.research import prereg

__all__ = [
    "DIRECTORY", "GENESIS", "LIST_NAMES", "ListsLocked", "NotPreregistered", "Plan",
    "PreregistrationDamaged", "PreregistrationError", "PreregistrationMissing", "PurchaseRefused",
    "PurchaseRow", "Registered", "Registration", "Verification", "authorise_purchase",
    "canonical_line", "check_purchase", "first_purchase", "frame_file_name", "plan",
    "read_purchases", "read_registrations", "register", "verify",
]

DIRECTORY = "preregistration"
REGISTRATIONS = "registrations.jsonl"
PURCHASES = "purchases.jsonl"
LOCK = ".lock"
GENESIS = "0" * 64
"""The ``prev_sha256`` of the first line of either log."""
LIST_NAMES = prereg.LIST_NAMES
C_LISTS = ("C", "C-singles")
"""The lists of row 2. Once a session of either is authorised, a rule's list C choice is fixed."""
UNLOCKED_SECTIONS = ("rules",)
"""Sections of the record a later registration may change after the first purchase row; of ``frame``
only ``source`` (the tape files read) is free."""


class PreregistrationError(RuntimeError):
    """Base of every refusal of this module."""


class PreregistrationDamaged(PreregistrationError):
    """The record is not what it was written as. Nothing is registered or authorised from it."""


class ListsLocked(PreregistrationError):
    """A registration would change what was fixed by the first purchase row."""


class PurchaseRefused(PreregistrationError):
    """A purchase may not go ahead."""


class PreregistrationMissing(PurchaseRefused):
    """No registration exists whose time is before the purchase."""


class NotPreregistered(PurchaseRefused):
    """A session named for a purchase is not on the registered list."""


@dataclass(frozen=True)
class Registration:
    """One line of the record, read back and checked."""

    seq: int
    registered_at: dt.datetime
    content_sha256: str
    lists_sha256: str
    tests_sha256: str
    prev_sha256: str
    line_sha256: str
    content: dict[str, Any]


@dataclass(frozen=True)
class Registered:
    """What :func:`register` did: the registration now in force and whether a line was written."""

    registration: Registration
    appended: bool


@dataclass(frozen=True)
class Plan:
    """What :func:`register` would do, without doing it: ``append``, ``identical`` or ``refused``."""

    kind: str
    reason: str
    seq: int | None


@dataclass(frozen=True)
class PurchaseRow:
    """One authorised purchase."""

    seq: int
    at: dt.datetime
    purpose: str
    list_name: str
    sessions: tuple[dt.date, ...]
    registration_seq: int
    registration_sha256: str
    registration_line_sha256: str
    prev_sha256: str
    line_sha256: str


@dataclass(frozen=True)
class Verification:
    """What :func:`verify` found: ``problems`` (the record cannot be reproduced or was changed),
    ``drift`` (a gate constant moved from the newest registration's tests; information, not damage)
    and the number of registrations read."""

    problems: list[str]
    drift: list[str]
    registrations: int


@dataclass(frozen=True)
class _Paths:
    directory: Path
    registrations: Path
    purchases: Path
    lock: Path


def _paths(root: str | Path) -> _Paths:
    base = Path(root) / DIRECTORY
    return _Paths(base, base / REGISTRATIONS, base / PURCHASES, base / LOCK)


def canonical_line(obj: Any) -> str:
    """The text of one line, without its newline: sorted keys, no spaces, plain JSON only."""
    return sc.canonical_json(obj)


def frame_file_name(digest: str) -> str:
    """The name of the frame-rows file for a frame digest."""
    return f"frame-{digest}.json"


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _aware(when: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(when, dt.datetime) or when.tzinfo is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return when


# ----------------------------------------------------------------------------- reading
def _lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise PreregistrationDamaged(f"{path.name} ends in a torn line: a write was cut off")
    return [part.decode("utf-8") for part in data.split(b"\n")[:-1]]


def _parse(path: Path, number: int, line: str) -> dict[str, Any]:
    try:
        return sc.parse_rule_text(line)
    except sc.RuleFileError as exc:
        raise PreregistrationDamaged(f"{path.name} line {number}: {exc}") from exc


def _instant(path: Path, number: int, value: Any) -> dt.datetime:
    try:
        when = dt.datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise PreregistrationDamaged(
            f"{path.name} line {number}: {value!r} is not a time") from exc
    if when.tzinfo is None:
        raise PreregistrationDamaged(f"{path.name} line {number}: the time {value!r} has no "
                                     "timezone")
    return when


def _read_registrations(path: Path) -> list[Registration]:
    out: list[Registration] = []
    previous = GENESIS
    for number, line in enumerate(_lines(path), start=1):
        row = _parse(path, number, line)
        try:
            seq, content = row["seq"], row["content"]
            stamps = (row["content_sha256"], row["lists_sha256"], row["tests_sha256"])
            prev = row["prev_sha256"]
            when = _instant(path, number, row["registered_at"])
        except KeyError as exc:
            raise PreregistrationDamaged(f"{path.name} line {number} has no {exc.args[0]}") from exc
        if seq != number:
            raise PreregistrationDamaged(f"{path.name} line {number} has seq {seq!r}: a line was "
                                         "deleted, moved or repeated")
        if prev != previous:
            raise PreregistrationDamaged(
                f"{path.name} line {number} does not follow line {number - 1}: the chain hash "
                "differs, so an earlier line was changed")
        if not isinstance(content, dict):
            raise PreregistrationDamaged(f"{path.name} line {number}: the content is not an object")
        try:
            actual = (prereg.content_sha256(content), prereg.lists_sha256(content),
                      prereg.tests_sha256(content))
        except (KeyError, TypeError, ValueError) as exc:
            raise PreregistrationDamaged(
                f"{path.name} line {number}: the content cannot be hashed ({exc})") from exc
        if actual != stamps:
            raise PreregistrationDamaged(
                f"{path.name} line {number}: its content hashes to {actual[0]}, the line says "
                f"{stamps[0]}: it was changed after it was written")
        if out and when < out[-1].registered_at:
            raise PreregistrationDamaged(f"{path.name} line {number} is dated before line "
                                         f"{number - 1}")
        line_sha = hashlib.sha256(line.encode("utf-8")).hexdigest()
        out.append(Registration(seq=number, registered_at=when, content_sha256=stamps[0],
                                lists_sha256=stamps[1], tests_sha256=stamps[2], prev_sha256=prev,
                                line_sha256=line_sha, content=content))
        previous = line_sha
    return out


def read_registrations(root: str | Path) -> list[Registration]:
    """Every registration under ``root``, checked. An empty list when there is none; a read never
    creates the folder."""
    return _read_registrations(_paths(root).registrations)


def _read_purchases(path: Path, regs: Sequence[Registration]) -> list[PurchaseRow]:
    out: list[PurchaseRow] = []
    previous = GENESIS
    for number, line in enumerate(_lines(path), start=1):
        row = _parse(path, number, line)
        try:
            seq = row["seq"]
            at = _instant(path, number, row["at"])
            made = PurchaseRow(
                seq=seq, at=at, purpose=str(row["purpose"]), list_name=str(row["list"]),
                sessions=tuple(dt.date.fromisoformat(iso) for iso in row["sessions"]),
                registration_seq=int(row["registration_seq"]),
                registration_sha256=str(row["registration_sha256"]),
                registration_line_sha256=str(row["registration_line_sha256"]),
                prev_sha256=str(row["prev_sha256"]),
                line_sha256=hashlib.sha256(line.encode("utf-8")).hexdigest())
        except (KeyError, TypeError, ValueError) as exc:
            raise PreregistrationDamaged(f"{path.name} line {number} cannot be read as a "
                                         f"purchase row ({exc})") from exc
        if seq != number:
            raise PreregistrationDamaged(f"{path.name} line {number} has seq {seq!r}: a row was "
                                         "deleted, moved or repeated")
        if made.prev_sha256 != previous:
            raise PreregistrationDamaged(
                f"{path.name} line {number} does not follow line {number - 1}: the chain hash "
                "differs, so an earlier row was changed")
        if not 1 <= made.registration_seq <= len(regs):
            raise PreregistrationDamaged(
                f"{path.name} line {number} relied on registration {made.registration_seq}, and "
                f"only {len(regs)} exist")
        reg = regs[made.registration_seq - 1]
        if (made.registration_line_sha256 != reg.line_sha256
                or made.registration_sha256 != reg.content_sha256):
            raise PreregistrationDamaged(
                f"{path.name} line {number}: the line it relied on (registration "
                f"{reg.seq}) is not the line that was written then: it was changed")
        if made.at <= reg.registered_at:
            raise PreregistrationDamaged(f"{path.name} line {number} is dated at or before the "
                                         f"registration {reg.seq} it relied on")
        if out and made.at < out[-1].at:
            raise PreregistrationDamaged(f"{path.name} line {number} is dated before line "
                                         f"{number - 1}")
        out.append(made)
        previous = made.line_sha256
    return out


def read_purchases(root: str | Path) -> list[PurchaseRow]:
    """Every purchase row under ``root``, checked against the registrations they relied on."""
    paths = _paths(root)
    return _read_purchases(paths.purchases, _read_registrations(paths.registrations))


def first_purchase(root: str | Path) -> PurchaseRow | None:
    """The first purchase row, or ``None`` when nothing was authorised."""
    rows = read_purchases(root)
    return rows[0] if rows else None


# ----------------------------------------------------------------------------- writing
@contextlib.contextmanager
def _locked(paths: _Paths) -> Iterator[None]:
    paths.directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(paths.lock, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _fsync_directory(directory: Path) -> None:
    dir_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    except OSError:                             # a filesystem that cannot sync a directory
        pass
    finally:
        os.close(dir_fd)


def _append(path: Path, line: str) -> None:
    """Append one line and make it durable. Never rewrites what is there."""
    created = not path.exists()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (line + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    if created:
        _fsync_directory(path.parent)


def _store_frame(paths: _Paths, text: str, digest: str) -> None:
    """Keep the frame rows in a read-only file named by their digest. A file already there must be
    the same rows; it is never overwritten."""
    path = paths.directory / frame_file_name(digest)
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise PreregistrationDamaged(
                f"the frame file {path.name} is not the rows it is named for: it was changed")
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    try:
        os.write(fd, text.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    _fsync_directory(paths.directory)


def _check_content(content: Mapping[str, Any]) -> None:
    for key in ("format", "lists", "tests", "rules"):
        if key not in content:
            raise PreregistrationError(f"the record has no {key!r}: it is not a pre-registration")


def _rule_map(content: Mapping[str, Any]) -> dict[tuple[str, int], Mapping[str, Any]]:
    return {(r["rule_id"], int(r["version"])): r for r in content["rules"]}


_CHOICE = "list_c_choice"


def _entry_text(entry: Mapping[str, Any], *, skip: str) -> str:
    """A rule entry as canonical text without one field: the whole entry is locked after the first
    purchase row, and the list C choice is locked only once list C is bought."""
    return sc.canonical_json({k: v for k, v in entry.items() if k != skip})


def _locked_sections(content: Mapping[str, Any]) -> dict[str, str]:
    """Each section a purchase locks, as canonical text. ``frame`` is taken without ``source``."""
    out: dict[str, str] = {}
    for key, value in content.items():
        if key in UNLOCKED_SECTIONS:
            continue
        if key == "frame" and isinstance(value, Mapping):
            value = {k: v for k, v in value.items() if k != "source"}
        out[key] = sc.canonical_json(value)
    return out


def _decide(regs: Sequence[Registration], purchases: Sequence[PurchaseRow],
            content: Mapping[str, Any]) -> tuple[str, Registration | None]:
    """``("identical", latest)`` or ``("append", None)``, or a refusal raised as
    :class:`ListsLocked`. Reads nothing; the caller has read and holds the lock if it writes."""
    sha = prereg.content_sha256(content)
    latest = regs[-1] if regs else None
    if latest is not None and latest.content_sha256 == sha:
        return "identical", latest
    if purchases and latest is not None:
        first = purchases[0]
        problems = []
        old, new = _locked_sections(latest.content), _locked_sections(content)
        labels = {"lists": "the session lists", "tests": "the tests and error rates"}
        for key in sorted(set(old) | set(new)):
            if old.get(key) != new.get(key):
                problems.append(labels.get(key, f"the {key} section"))
        old_rules, new_rules = _rule_map(latest.content), _rule_map(content)
        c_bought = any(row.list_name in C_LISTS for row in purchases)
        gone, altered, moved = [], [], []
        for key, entry in sorted(old_rules.items()):
            name = f"{key[0]} v{key[1]}"
            if key not in new_rules or new_rules[key]["hash"] != entry["hash"]:
                gone.append(name)
                continue
            now_entry = new_rules[key]
            if _entry_text(now_entry, skip=_CHOICE) != _entry_text(entry, skip=_CHOICE):
                altered.append(name)             # any other field: what the rule is judged on
            elif c_bought and now_entry.get(_CHOICE) != entry.get(_CHOICE):
                moved.append(name)
        if gone:
            problems.append(f"the registered rule version(s) {', '.join(gone)}")
        if altered:
            problems.append(f"the registered rule entry of {', '.join(altered)}")
        if moved:
            problems.append(f"the list C choice of {', '.join(moved)}")
        if problems:
            raise ListsLocked(
                f"refused: the first purchase row was written at {first.at.isoformat()} (row "
                f"{first.seq}: {first.purpose}), so {' and '.join(problems)} may no longer "
                f"change. Registration {latest.seq} stands; a later registration may only add "
                "rules.")
    return "append", None


def plan(root: str | Path, content: Mapping[str, Any]) -> Plan:
    """What :func:`register` would do with ``content``. Reads only, writes and creates nothing.
    Raises :class:`PreregistrationDamaged` when the record cannot be trusted."""
    _check_content(content)
    paths = _paths(root)
    regs = _read_registrations(paths.registrations)
    purchases = _read_purchases(paths.purchases, regs)
    try:
        kind, existing = _decide(regs, purchases, content)
    except ListsLocked as exc:
        return Plan("refused", str(exc), regs[-1].seq if regs else None)
    if kind == "identical":
        assert existing is not None
        return Plan("identical", f"identical to registration {existing.seq}: nothing would be "
                                 "written", existing.seq)
    return Plan("append", f"would append registration {len(regs) + 1}", len(regs) + 1)


def register(root: str | Path, content: Mapping[str, Any], *, now: dt.datetime,
             frame_rows: Sequence[Sequence[Any]] | None = None) -> Registered:
    """Append ``content`` as the next registration, or say why not.

    The same record as the newest one is not written again (``appended`` is False). Under the lock,
    after the first purchase row, a change to anything but the rules raises :class:`ListsLocked`. A
    time earlier than the last registration's raises :class:`PreregistrationError`. A damaged record
    raises :class:`PreregistrationDamaged`. ``frame_rows`` (see ``prereg.frame_rows``) are kept in a
    read-only file named by the digest, which they must match; the folder is created only when a line
    is written."""
    _aware(now, "now")
    _check_content(content)
    text = None
    if frame_rows is not None:
        text = sc.canonical_json(frame_rows)
        digest = content.get("frame", {}).get("digest")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
            raise PreregistrationError("the frame rows do not hash to the frame digest in the "
                                       "record: they are not the frame the lists were drawn from")
    paths = _paths(root)
    with _locked(paths):
        regs = _read_registrations(paths.registrations)
        purchases = _read_purchases(paths.purchases, regs)
        kind, existing = _decide(regs, purchases, content)
        if kind == "identical":
            assert existing is not None
            return Registered(existing, False)
        if regs and now < regs[-1].registered_at:
            raise PreregistrationError(
                f"registration time {now.isoformat()} is earlier than registration "
                f"{regs[-1].seq} ({regs[-1].registered_at.isoformat()}): the record only moves "
                "forward")
        if text is not None:
            _store_frame(paths, text, content["frame"]["digest"])
        body = {
            "seq": len(regs) + 1, "registered_at": now.isoformat(),
            "content_sha256": prereg.content_sha256(content),
            "lists_sha256": prereg.lists_sha256(content),
            "tests_sha256": prereg.tests_sha256(content),
            "prev_sha256": regs[-1].line_sha256 if regs else GENESIS,
            "content": dict(content),
        }
        line = canonical_line(body)
        _append(paths.registrations, line)
        stored = Registration(
            seq=body["seq"], registered_at=now, content_sha256=body["content_sha256"],
            lists_sha256=body["lists_sha256"], tests_sha256=body["tests_sha256"],
            prev_sha256=body["prev_sha256"],
            line_sha256=hashlib.sha256(line.encode("utf-8")).hexdigest(), content=dict(content))
        return Registered(stored, True)


# -------------------------------------------------------------------------- the guard
def _no_registration(paths: _Paths) -> PreregistrationMissing:
    return PreregistrationMissing(
        f"no pre-registration record exists under {paths.directory}: a purchase needs one "
        "written first (scripts/rule_loop.py preregister --write --root DIR)")


def _check(regs: Sequence[Registration], rows: Sequence[PurchaseRow], paths: _Paths, *,
           at: dt.datetime, list_name: str, sessions: Sequence[dt.date]) -> Registration:
    if not regs:
        raise _no_registration(paths)
    before = [r for r in regs if r.registered_at < at]
    if not before:
        raise PreregistrationMissing(
            f"the earliest pre-registration was written at {regs[0].registered_at.isoformat()}, "
            f"which is not before this purchase at {at.isoformat()}")
    registration = before[-1]
    twice = sorted({day for day in sessions if list(sessions).count(day) > 1})
    if twice:
        raise PurchaseRefused(f"session(s) {', '.join(day.isoformat() for day in twice)} are "
                              "named twice in this purchase")
    members = prereg.list_members(registration.content, list_name, include_reserve=True)
    off = sorted(day for day in sessions if day not in members)
    if off:
        raise NotPreregistered(
            f"session(s) {', '.join(day.isoformat() for day in off)} are not on registered "
            f"list {list_name} (registration {registration.seq}): nothing may be bought for "
            "them under that list")
    done = {day: row.seq for row in rows for day in row.sessions}
    again = sorted(day for day in sessions if day in done)
    if again:
        raise PurchaseRefused(
            f"session {again[0].isoformat()} was already authorised in purchase row "
            f"{done[again[0]]}: a session is authorised once, and a second purchase of it needs "
            "the operator, outside this guard")
    if list_name == "C":
        asked = set(sessions)
        for item in registration.content["lists"]["C"]["blocks"]:
            days = [dt.date.fromisoformat(iso) for iso in item["sessions"]]
            have = [day for day in days if day in asked]
            if have and len(have) != len(days):
                missing = [day for day in days if day not in asked]
                raise PurchaseRefused(
                    f"list C is bought a block at a time: {have[0].isoformat()} is one of the "
                    f"{len(days)} sessions of the block {days[0].isoformat()} to "
                    f"{days[-1].isoformat()}, and {len(missing)} of them (from "
                    f"{missing[0].isoformat()}) are missing from this purchase: a lot carried across "
                    "a block is what list C tests")
    return registration


def _check_arguments(purpose: str, list_name: str | None, sessions: Sequence[dt.date]) -> None:
    if list_name is None:
        raise ValueError("a purchase must name its list (" + ", ".join(LIST_NAMES) + "): rows 1 "
                         "and 4 have registered session lists too, so no purchase goes unchecked")
    if list_name not in LIST_NAMES:
        raise ValueError(f"list must be one of {', '.join(LIST_NAMES)}, not {list_name!r}")
    if not sessions:
        raise ValueError(f"a purchase for list {list_name} must name its sessions: with none, "
                         "nothing is checked against the list")
    if not str(purpose).strip():
        raise ValueError("a purchase needs a stated purpose")


def check_purchase(root: str | Path, *, at: dt.datetime, purpose: str, list_name: str | None,
                   sessions: Sequence[dt.date]) -> Registration:
    """The registration a purchase at ``at`` relies on, or a refusal. Reads only; ``at`` may be any
    time (it asks "would this pass then"), and authorising uses the guard's own clock instead.

    Raises :class:`PreregistrationMissing` unless a registration was written before ``at``,
    :class:`NotPreregistered` when a session is not on the named list (or its reserve) in the
    registration in force at ``at``, :class:`PurchaseRefused` for a session named twice or already
    authorised, and :class:`PreregistrationDamaged` when the record cannot be trusted. ``at`` must be
    timezone-aware and the list and the sessions must be named."""
    _aware(at, "at")
    _check_arguments(purpose, list_name, sessions)
    assert list_name is not None
    paths = _paths(root)
    regs = _read_registrations(paths.registrations)
    rows = _read_purchases(paths.purchases, regs)
    return _check(regs, rows, paths, at=at, list_name=list_name, sessions=sessions)


def authorise_purchase(root: str | Path, *, purpose: str, list_name: str | None,
                       sessions: Sequence[dt.date], clock: Callable[[], dt.datetime] | None = None
                       ) -> PurchaseRow:
    """:func:`check_purchase` under the lock at the guard's own time, then one purchase row written.

    The time is read from the system clock inside the lock, never given by the caller: a row cannot be
    dated before a registration that replaced the lists it relied on. A clock reading earlier than (or
    equal to) the newest registration, or earlier than the newest purchase row, is refused. A refusal
    writes nothing and creates no folder. The first row is "the first purchase row": from then on the
    lists, the tests and the rest of the record are locked.

    ``clock`` is TEST ONLY: it replaces the system clock so a test can place rows in time. No purchase
    path passes it."""
    _check_arguments(purpose, list_name, sessions)
    assert list_name is not None
    paths = _paths(root)
    if not paths.registrations.exists():
        raise _no_registration(paths)
    with _locked(paths):
        regs = _read_registrations(paths.registrations)
        rows = _read_purchases(paths.purchases, regs)
        now = _aware((clock or _utc_now)(), "the clock")
        if regs and now <= regs[-1].registered_at:
            raise PurchaseRefused(
                f"the clock reads {now.isoformat()}, earlier than registration {regs[-1].seq} "
                f"({regs[-1].registered_at.isoformat()}) or at the same instant: a purchase is not "
                "dated before the lists it relies on were written")
        if rows and now < rows[-1].at:
            raise PurchaseRefused(
                f"the clock reads {now.isoformat()}, earlier than purchase row {rows[-1].seq} "
                f"({rows[-1].at.isoformat()}): the purchase log only moves forward")
        registration = _check(regs, rows, paths, at=now, list_name=list_name, sessions=sessions)
        body = {
            "seq": len(rows) + 1, "at": now.isoformat(), "purpose": str(purpose),
            "list": list_name, "sessions": [day.isoformat() for day in sessions],
            "registration_seq": registration.seq,
            "registration_sha256": registration.content_sha256,
            "registration_line_sha256": registration.line_sha256,
            "prev_sha256": rows[-1].line_sha256 if rows else GENESIS,
        }
        line = canonical_line(body)
        _append(paths.purchases, line)
        return PurchaseRow(
            seq=body["seq"], at=now, purpose=body["purpose"], list_name=list_name,
            sessions=tuple(sessions), registration_seq=registration.seq,
            registration_sha256=registration.content_sha256,
            registration_line_sha256=registration.line_sha256, prev_sha256=body["prev_sha256"],
            line_sha256=hashlib.sha256(line.encode("utf-8")).hexdigest())


# ------------------------------------------------------------------------------- verify
def verify(root: str | Path) -> Verification:
    """Check the whole record and draw its lists again from the frame rows it kept.

    For each registration: its frame file exists and hashes to the registered digest, and the lists
    drawn again from those rows with the registered draw (salt, sizes, rows 1 and 4, rules) are the
    registered lists. ``drift`` names each gate constant that has moved from the newest registration's
    tests. Reads only. Raises :class:`PreregistrationDamaged` when a log cannot be trusted; a root with
    no registration is a problem, not an error."""
    paths = _paths(root)
    regs = _read_registrations(paths.registrations)
    _read_purchases(paths.purchases, regs)
    if not regs:
        return Verification([f"no registration exists under {paths.directory}"], [], 0)
    problems: list[str] = []
    for reg in regs:
        content = reg.content
        digest = content["frame"]["digest"]
        path = paths.directory / frame_file_name(digest)
        if not path.exists():
            problems.append(f"registration {reg.seq}: no frame file {path.name}: its lists cannot "
                            "be drawn again without the tape")
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != digest:
            problems.append(f"registration {reg.seq}: the frame file {path.name} has sha256 "
                            f"{actual}, not {digest}: it was changed")
            continue
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
            draw = content["draw"]
            rebuilt = prereg.build_content(
                prereg.frame_from_rows(rows), content["rules"], list_size=draw["list_size"],
                salt=draw["salt"], source=content["frame"]["source"], c_singles=draw["c_singles"],
                recent=[dt.date.fromisoformat(i) for i in content["lists"]["R1"]],
                drift=[dt.date.fromisoformat(i) for i in content["lists"]["R4"]])
        except (prereg.DrawError, KeyError, TypeError, ValueError) as exc:
            problems.append(f"registration {reg.seq}: the lists cannot be drawn again from the "
                            f"frame file ({type(exc).__name__}: {exc})")
            continue
        if prereg.lists_sha256(rebuilt) != reg.lists_sha256:
            problems.append(f"registration {reg.seq}: the lists do not follow from the stored frame "
                            "rows: drawn again they differ from the registered lists")
        if rebuilt["frame"]["digest"] != digest:
            problems.append(f"registration {reg.seq}: the frame rows hash to another digest when "
                            "drawn again")
    drift = [f"registration {regs[-1].seq}: {line}"
             for line in prereg.drift_from_code(regs[-1].content)]
    return Verification(problems, drift, len(regs))
