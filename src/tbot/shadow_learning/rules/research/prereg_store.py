"""The pre-registration record, append-only, and the guard a purchase must pass
(LEARNING-LOOP T2.3 and the rules of T2.4; plan sections 3-4, register R3c-B3).

Two files under ``<root>/preregistration/``, where ``<root>`` is the loop's own folder
(``~/.trading-bot/rule_loop/`` for the operator, a temporary folder in every test):

* ``registrations.jsonl``: one canonical-JSON line per registration. A line holds its number
  (``seq``, 1, 2, 3 with no gap), the time it was written (timezone-aware), the SHA-256 of the
  record (``content_sha256``) and of its lists and its tests alone, the SHA-256 of the line before it
  (``prev_sha256``, a chain), and the record itself. A registration is only ever appended: a second
  one never rewrites the first, and the same record registered again is not written twice.
* ``purchases.jsonl``: one line per purchase the guard authorised (``seq``, time, purpose, list,
  sessions, the registration it relied on). The first line is "the first purchase row".

**Reads re-check everything**: no torn last line, no repeated key, ``seq`` without a gap, the chain,
the hash of every record, times that do not go backwards. Anything else raises
:class:`PreregistrationDamaged`, and nothing is registered or authorised from a damaged record.

**The lock.** After the first purchase row the session lists, the tests and error rates, and every
rule version already registered are fixed: a later registration may only add rules. A change to any of
them is refused with :class:`ListsLocked`, and the reason names the purchase. Before any purchase a
changed list is a correction: it is appended beside the first, and the first stays.

**The guard.** :func:`check_purchase` refuses a purchase unless a registration exists whose time is
before the purchase, and says which of the two failed. A purchase for a named list must name only
sessions of the list in force at that time (a session of its reserve counts). :func:`authorise_purchase`
does the same under the lock and writes the purchase row. Both are meant to be called by any
purchase path before it spends; neither spends, reads the ledger or opens a connection.

**What is not claimed.** The record proves order, not time: a time on a line is this machine's clock,
and a single line rewritten whole cannot be told from the original (two or more lines can: the chain).
A purchase path that does not call the guard is not stopped by it: wiring each path is the
purchase task's own step.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.research import prereg

__all__ = [
    "DIRECTORY", "GENESIS", "ListsLocked", "NotPreregistered", "Plan", "PreregistrationDamaged",
    "PreregistrationError", "PreregistrationMissing", "PurchaseRefused", "PurchaseRow",
    "Registered", "Registration", "authorise_purchase", "canonical_line", "check_purchase",
    "first_purchase", "plan", "read_purchases", "read_registrations", "register",
]

DIRECTORY = "preregistration"
REGISTRATIONS = "registrations.jsonl"
PURCHASES = "purchases.jsonl"
LOCK = ".lock"
GENESIS = "0" * 64
"""The ``prev_sha256`` of the first line."""
LIST_NAMES = ("A", "B", "C")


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
    list_name: str | None
    sessions: tuple[dt.date, ...]
    registration_seq: int
    registration_sha256: str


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


def _read_purchases(path: Path, registrations: int | None = None) -> list[PurchaseRow]:
    out: list[PurchaseRow] = []
    for number, line in enumerate(_lines(path), start=1):
        row = _parse(path, number, line)
        try:
            seq = row["seq"]
            at = _instant(path, number, row["at"])
            sessions = tuple(dt.date.fromisoformat(iso) for iso in row["sessions"])
            made = PurchaseRow(seq=seq, at=at, purpose=str(row["purpose"]), list_name=row["list"],
                               sessions=sessions, registration_seq=int(row["registration_seq"]),
                               registration_sha256=str(row["registration_sha256"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise PreregistrationDamaged(f"{path.name} line {number} cannot be read as a "
                                         f"purchase row ({exc})") from exc
        if seq != number:
            raise PreregistrationDamaged(f"{path.name} line {number} has seq {seq!r}: a row was "
                                         "deleted, moved or repeated")
        if registrations is not None and made.registration_seq > registrations:
            raise PreregistrationDamaged(
                f"{path.name} line {number} relied on registration {made.registration_seq}, and "
                f"only {registrations} exist")
        out.append(made)
    return out


def read_purchases(root: str | Path) -> list[PurchaseRow]:
    """Every purchase row under ``root``, checked."""
    paths = _paths(root)
    return _read_purchases(paths.purchases, len(_read_registrations(paths.registrations)))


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
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        except OSError:                         # a filesystem that cannot sync a directory
            pass
        finally:
            os.close(dir_fd)


def _check_content(content: Mapping[str, Any]) -> None:
    for key in ("format", "lists", "tests", "rules"):
        if key not in content:
            raise PreregistrationError(f"the record has no {key!r}: it is not a pre-registration")


def _rule_keys(content: Mapping[str, Any]) -> dict[tuple[str, int], str]:
    return {(r["rule_id"], int(r["version"])): r["hash"] for r in content["rules"]}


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
        if prereg.lists_sha256(content) != latest.lists_sha256:
            problems.append("the session lists")
        if prereg.tests_sha256(content) != latest.tests_sha256:
            problems.append("the tests and error rates")
        now_rules = _rule_keys(content)
        gone = sorted(f"{rule_id} v{version}" for (rule_id, version), hash_
                      in _rule_keys(latest.content).items()
                      if now_rules.get((rule_id, version)) != hash_)
        if gone:
            problems.append(f"the registered rule version(s) {', '.join(gone)}")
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
    purchases = _read_purchases(paths.purchases, len(regs))
    try:
        kind, existing = _decide(regs, purchases, content)
    except ListsLocked as exc:
        return Plan("refused", str(exc), regs[-1].seq if regs else None)
    if kind == "identical":
        assert existing is not None
        return Plan("identical", f"identical to registration {existing.seq}: nothing would be "
                                 "written", existing.seq)
    return Plan("append", f"would append registration {len(regs) + 1}", len(regs) + 1)


def register(root: str | Path, content: Mapping[str, Any], *, now: dt.datetime) -> Registered:
    """Append ``content`` as the next registration, or say why not.

    The same record as the newest one is not written again (``appended`` is False). Under the lock,
    after the first purchase row, a change to the lists, the tests or a registered rule raises
    :class:`ListsLocked`. A time earlier than the last registration's raises
    :class:`PreregistrationError`. A damaged record raises :class:`PreregistrationDamaged`."""
    _aware(now, "now")
    _check_content(content)
    paths = _paths(root)
    with _locked(paths):
        regs = _read_registrations(paths.registrations)
        purchases = _read_purchases(paths.purchases, len(regs))
        kind, existing = _decide(regs, purchases, content)
        if kind == "identical":
            assert existing is not None
            return Registered(existing, False)
        if regs and now < regs[-1].registered_at:
            raise PreregistrationError(
                f"registration time {now.isoformat()} is earlier than registration "
                f"{regs[-1].seq} ({regs[-1].registered_at.isoformat()}): the record only moves "
                "forward")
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
def _check(regs: Sequence[Registration], paths: _Paths, *, at: dt.datetime, list_name: str | None,
           sessions: Sequence[dt.date]) -> Registration:
    if not regs:
        raise PreregistrationMissing(
            f"no pre-registration record exists under {paths.directory}: a purchase needs one "
            "written first (scripts/rule_loop.py preregister --write --root DIR)")
    before = [r for r in regs if r.registered_at < at]
    if not before:
        raise PreregistrationMissing(
            f"the earliest pre-registration was written at {regs[0].registered_at.isoformat()}, "
            f"which is not before this purchase at {at.isoformat()}")
    registration = before[-1]
    if list_name is not None and sessions:
        members = prereg.list_members(registration.content, list_name, include_reserve=True)
        off = sorted(day for day in sessions if day not in members)
        if off:
            raise NotPreregistered(
                f"session(s) {', '.join(day.isoformat() for day in off)} are not on registered "
                f"list {list_name} (registration {registration.seq}): nothing may be bought for "
                "them under that list")
    return registration


def _check_arguments(at: dt.datetime, purpose: str, list_name: str | None,
                     sessions: Sequence[dt.date]) -> None:
    _aware(at, "at")
    if list_name is not None and list_name not in LIST_NAMES:
        raise ValueError(f"list must be A, B or C, not {list_name!r}")
    if list_name is not None and not sessions:
        raise ValueError(f"a purchase for list {list_name} must name its sessions: with none, "
                         "nothing is checked against the list")
    if not str(purpose).strip():
        raise ValueError("a purchase needs a stated purpose")


def check_purchase(root: str | Path, *, at: dt.datetime, purpose: str,
                   list_name: str | None = None, sessions: Sequence[dt.date] = ()
                   ) -> Registration:
    """The registration a purchase at ``at`` relies on, or a refusal. Reads only.

    Raises :class:`PreregistrationMissing` unless a registration was written before ``at``,
    :class:`NotPreregistered` when ``list_name`` is given and a session is not on that list (or its
    reserve) in the registration in force at ``at``, and :class:`PreregistrationDamaged` when the
    record cannot be trusted. ``at`` must be timezone-aware."""
    _check_arguments(at, purpose, list_name, sessions)
    paths = _paths(root)
    return _check(_read_registrations(paths.registrations), paths, at=at, list_name=list_name,
                  sessions=sessions)


def authorise_purchase(root: str | Path, *, at: dt.datetime, purpose: str,
                       list_name: str | None = None, sessions: Sequence[dt.date] = ()
                       ) -> PurchaseRow:
    """:func:`check_purchase` under the lock, then one purchase row written. A refusal writes nothing.

    The first row is "the first purchase row": from then on the lists and tests are locked."""
    _check_arguments(at, purpose, list_name, sessions)
    paths = _paths(root)
    with _locked(paths):
        regs = _read_registrations(paths.registrations)
        rows = _read_purchases(paths.purchases, len(regs))
        registration = _check(regs, paths, at=at, list_name=list_name, sessions=sessions)
        row = PurchaseRow(seq=len(rows) + 1, at=at, purpose=str(purpose), list_name=list_name,
                          sessions=tuple(sessions), registration_seq=registration.seq,
                          registration_sha256=registration.content_sha256)
        _append(paths.purchases, canonical_line({
            "seq": row.seq, "at": at.isoformat(), "purpose": row.purpose, "list": list_name,
            "sessions": [day.isoformat() for day in row.sessions],
            "registration_seq": row.registration_seq,
            "registration_sha256": row.registration_sha256}))
        return row
