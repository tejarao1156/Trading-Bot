"""The change ledger's WRITER (W3-REVIEW R3-1, 21 Nov 2026). Used only by ``scripts/daily_rule_review.py`` and
``scripts/apply_shadow_step.py``; the bot never imports it (``tests/test_rule_review_cannot_reach_the_live_desk.py``).

The operator, 21 Nov 2026, line 7 (about 19:35 ET): "line 7: a": one writer. The review writes a ``change`` line BEFORE any
change; the one applier appends the events. Nothing is ever deleted: a reversal is a new event.

**The order is enforced here, not by convention.** ``planned`` needs the change line, ``written`` needs ``planned``, ``live``
and ``not_live`` need ``written``, ``abandoned`` needs ``proposed`` or ``planned`` (never ``written``), ``reversed`` needs ``written``.
``verdict`` and ``note`` need only the change line. So a setting can never be recorded as written before its row existed.

**Idempotent on the natural key** (CLAUDE.md section 6): the same ``change_id`` with the same content is a no-op; with other
content it is refused. Every stamp is timezone-aware and stored as UTC. A folder is always passed in, never guessed: the
home folder is not a fallback. The file is appended under an exclusive ``flock`` with one ``write`` and an ``fsync``.

Standard library only (plus the read door, for the folding): nothing of the trading code.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tbot.learning.change_ledger_door import EVENTS, LEDGER_NAME, SHADOW_KEY_OWNERS, read_ledger

__all__ = ["APPROVAL_NOTE", "CHECKED_KINDS", "KINDS", "REQUIRED", "SHADOW_KEY_OWNERS", "LedgerError", "append_approval", "append_change",
           "append_event", "approval_of", "export_copy", "new_change_id"]

KINDS = ("setting", "retro", "hand", "auto")
CHECKED_KINDS = ("setting", "retro")
"""The kinds that say "this is a change to a shadow setting of the review's own list": a step the review proposes, or a dated
decision of the operator seeded into the record. Their key and strategy are checked here. A `hand` row and an `auto` row record
something that HAPPENED (a diff the review found, a write shadow auto-promotion made), so they may name any watched key. The keys
and their owners are `change_ledger_door.SHADOW_KEY_OWNERS` (re-exported here)."""
INTENTS = ("looser", "tighter", "operator")
REQUIRED = ("change_id", "kind", "strategy", "key", "old", "new", "intent", "reason", "expected_effect", "rollback",
            "proposed_at", "by", "day")

_AFTER = {
    "planned": ("proposed",),
    "written": ("planned",),
    "live": ("written", "live"),
    "not_live": ("written", "not_live"),
    "abandoned": ("proposed", "planned"),
    "reversed": ("written", "live", "not_live"),
}


class LedgerError(ValueError):
    """The ledger refused a write. Nothing was written."""


def _path(data_dir: str | Path | None) -> Path:
    if data_dir is None or str(data_dir).strip() == "":
        raise LedgerError("no data folder was given; the ledger never guesses one")
    return Path(data_dir) / LEDGER_NAME


def _stamp(value: Any, what: str) -> str:
    if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise LedgerError(f"{what} must be a timezone-aware datetime")
    return value.astimezone(dt.UTC).isoformat()


def _append(path: Path, obj: Mapping[str, Any]) -> None:
    line = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, line.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)          # closing releases the lock


def _normal(change: Mapping[str, Any]) -> dict[str, Any]:
    missing = [k for k in REQUIRED if k not in change]
    if missing:
        raise LedgerError(f"the change is missing {missing}")
    if change["kind"] not in KINDS:
        raise LedgerError(f"kind {change['kind']!r} is not one of {KINDS}")
    if change["intent"] not in INTENTS:
        raise LedgerError(f"intent {change['intent']!r} is not one of {INTENTS}")
    if change["kind"] in CHECKED_KINDS:
        owner = SHADOW_KEY_OWNERS.get(change["key"]) if isinstance(change["key"], str) else None
        if owner is None:
            raise LedgerError(f"{change['key']!r} is not a setting the daily review may name (a `{change['kind']}` row is a change to "
                              "a shadow setting of its allow-list); nothing was written")
        if change["strategy"] != owner:
            raise LedgerError(f"{change['key']!r} belongs to {owner!r}, not {change['strategy']!r}: the strategy is a fact about the "
                              "key, never a label; nothing was written")
    out = dict(change)
    out["type"] = "change"
    out["proposed_at"] = _stamp(change["proposed_at"], "proposed_at")
    out["schema"] = 1
    for field_name in ("change_id", "strategy", "key", "reason", "by", "day"):
        if not isinstance(out[field_name], str) or not out[field_name].strip():
            raise LedgerError(f"{field_name} must be a non-empty text")
    return out


def append_change(data_dir: str | Path | None, change: Mapping[str, Any]) -> bool:
    """Write one change line. ``True`` when a line was written, ``False`` when the identical change was already there."""
    path = _path(data_dir)
    row = _normal(change)
    existing = read_ledger(data_dir).by_id.get(row["change_id"])
    if existing is not None:
        old = dict(existing.raw)
        old.pop("schema", None)
        new = dict(row)
        new.pop("schema", None)
        if json.dumps(old, sort_keys=True, default=str) == json.dumps(new, sort_keys=True, default=str):
            return False
        raise LedgerError(f"change {row['change_id']!r} exists with other content; ids are never reused")
    _append(path, row)
    return True


def append_event(data_dir: str | Path | None, change_id: str, event: str, at: dt.datetime,
                 detail: Mapping[str, Any] | None = None) -> None:
    """Append one event to an existing change, in the order the state machine allows."""
    path = _path(data_dir)
    if event not in EVENTS:
        raise LedgerError(f"event {event!r} is not one of {EVENTS}")
    stamp = _stamp(at, "at")
    row = read_ledger(data_dir).by_id.get(change_id)
    if row is None:
        raise LedgerError(f"no change {change_id!r}: the row is written BEFORE the change, never after")
    if event in _AFTER and row.state not in _AFTER[event]:
        raise LedgerError(f"{event!r} cannot follow {row.state!r} for {change_id!r}")
    _append(path, {"type": "event", "change_id": change_id, "event": event, "at": stamp, "detail": dict(detail or {})})


APPROVAL_NOTE = "approved"
"""His approval of a proposed step (DR-LEARN fix round 1, SHOULD-FIX-0). His words, Sun 22 Nov 2026, 23:40:52 ET: "dont make any changes
doreclty tell me what changes you are planning to make once i apoiorve go ahead". The review only PROPOSES (a `setting` row in the state
`proposed`); he approves the day's list; only then may `scripts/apply_shadow_step.py` apply a row of it.

**Stored as a `note` event with ``detail = {"note": "approved", "approved": true, "words": <his words>, "by": "operator", "list_day": ...}``,
not as a new event name, said plainly.** The read door (`tbot.learning.change_ledger_door`) is loaded by the bot (`config_sync`, every
boot) and counts an event name it does not know as a line it could not read; a new name would change a bot-loaded file and make a bot that
runs older code complain about every approval. A `note` needs only the change line and moves no state, so the folding of the ledger, and
the acknowledgement `config_sync` reads, are unchanged. Written only by `scripts/approve_shadow_steps.py` (his terminal)."""


def append_approval(data_dir: str | Path | None, change_id: str, at: dt.datetime, *, words: str, list_day: str) -> None:
    """Append his approval to one proposed `setting` row. Refuses (nothing written) a row that is not a `setting` row, a row that is no
    longer ``proposed`` and empty words: an approval with no words of his is not an approval."""
    if not isinstance(words, str) or not words.strip():
        raise LedgerError("an approval needs his words, verbatim; nothing was written")
    row = read_ledger(data_dir).by_id.get(change_id)
    if row is None:
        raise LedgerError(f"no change {change_id!r}: nothing was written")
    if row.kind != "setting" or row.state != "proposed":
        raise LedgerError(f"{change_id!r} is a {row.kind!r} row in the state {row.state!r}: only a proposed `setting` row is approved; "
                          "nothing was written")
    append_event(data_dir, change_id, "note", at, {"note": APPROVAL_NOTE, "approved": True, "words": words, "by": "operator",
                                                   "list_day": list_day})


def approval_of(row: Any) -> Any | None:
    """His approval event of ``row`` (the first, by time), or ``None``. Only a `note` event that says ``approved`` with words counts:
    a verdict, another note or an approval with no words is not his approval."""
    for event in getattr(row, "events", ()):
        detail = event.detail or {}
        words = detail.get("words")
        if (event.event == "note" and detail.get("note") == APPROVAL_NOTE and detail.get("approved") is True
                and isinstance(words, str) and words.strip()):
            return event
    return None


def new_change_id(day: str, strategy: str, key: str, existing: Mapping[str, Any]) -> str:
    """``<Eastern date>-<strategy>-<key>-<n>``: the first free number."""
    n = 1
    while f"{day}-{strategy}-{key}-{n}" in existing:
        n += 1
    return f"{day}-{strategy}-{key}-{n}"


def export_copy(data_dir: str | Path | None, destination: str | Path) -> int:
    """Copy the whole ledger to ``destination`` (the daily copy under ``docs/rules-daily/``) by a temporary file and a
    rename. Returns the number of lines copied; 0 and no file when there is no ledger."""
    path = _path(data_dir)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return 0
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()
    return len(text.splitlines())
