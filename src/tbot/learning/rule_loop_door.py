"""A read-only door onto the rule loop's database (LEARNING-LOOP T3.6, 17 Nov 2026;
``docs/LEARNING-LOOP-PLAN-2026-11-16.md`` section 4, T3.6; contract ``CONTRACT-wave3`` section 2).

The nightly loop writes ``<data_dir>/rule_loop.sqlite3``. A rule that passes every test (S6) and
has a ``paper_setting`` gets one ``promotion`` row. Only the operator's own command,
``scripts/rule_loop.py approve <rule_id> --words "..."``, sets ``approved`` to 1. This door answers
one question: **does the loop hold an approved promotion for exactly this setting?**

**Its one reader today is ``config_sync --set``.** ``tbot.storage.config_sync`` calls
:func:`check_approved_promotion` to print a notice when the operator sets a ``long_term_*`` key or
a ``<strategy>_mode`` row by hand and the loop holds no approved promotion for that value. The
notice refuses nothing. Until 25 Nov 2026 this door was also the Apply gate of the dashboard's
``long_term`` proposal table: Apply refused without a yes from it. D12 (25 Nov 2026) removed the
model layer and with it the Apply and Reject buttons, their routes and their resolver, so nothing
refuses on its answer now. The door stays because the notice reads it and the loop's approval
record is the operator's own.

**What it never does.** It never writes, never creates the database file, never waits long, and
never guesses. (On a file in write-ahead-log mode, SQLite may create the ``-shm`` and ``-wal``
files beside it when it reads; the loop's own file uses the default journal, so it does not.)
A file that is missing, locked, unreadable, of another schema version, or without an approved row
for the exact key and value is a refusal with its reason, never a pass and never a quiet default.
The door imports the standard library only: nothing from the rules package, the settings writer
or the order path, so it cannot reach any of them.

**How it opens the file.** ``sqlite3.connect(<path>.resolve().as_uri() + "?mode=ro", uri=True,
timeout=0.5)`` and ``PRAGMA query_only=ON``. ``mode=ro`` makes SQLite refuse to create a missing
file. A busy writer is waited for half a second and then reported as "locked".

WRITER / CYCLE: ``scripts/rule_loop.py nightly`` writes the file after the close; ``approve`` is
run by the operator by hand. READER / VISIBLE: ``config_sync --set`` prints the notice. RESTART:
stateless; every call opens the file fresh.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["DB_NAME", "SCHEMA_VERSION", "PromotionCheck", "check_approved_promotion"]

DB_NAME = "rule_loop.sqlite3"
"""The loop database's file name, inside ``data_dir``. The contract fixes it."""

SCHEMA_VERSION = "1"
"""The only ``meta.schema_version`` this door reads. Another version is refused: its columns
may mean something else."""

CONNECT_TIMEOUT_S = 0.5
"""How long a busy file may make the gate wait. Short on purpose: the dashboard thread that
serves Apply must never sit behind the nightly writer."""


@dataclass(frozen=True, slots=True)
class PromotionCheck:
    """The answer: ``ok`` and the sentence that says why. ``reason`` is non-empty both ways.

    ``unreadable`` is true when the door could not tell: the file is locked, cannot be read, or
    has a schema version it does not read. That is not the answer "no approved promotion exists",
    and a reader that words the two alike says something it does not know (review finding F11).
    """

    ok: bool
    reason: str
    unreadable: bool = False


def _refuse(why: str, *, unreadable: bool = False) -> PromotionCheck:
    return PromotionCheck(False, why, unreadable)


def _same_value(stored: Any, asked: Any) -> bool:
    """True when two JSON values are the same setting value.

    A boolean is never a number here (``True == 1.0`` in Python, and a rule that named ``true``
    must not pass for a proposal of ``1.0``). Two numbers are equal when ``==`` says so, so
    ``5`` equals ``5.0`` and NaN equals nothing. Anything else must have the same type.
    """
    if isinstance(stored, bool) or isinstance(asked, bool):
        return isinstance(stored, bool) and isinstance(asked, bool) and stored is asked
    if isinstance(stored, (int, float)) and isinstance(asked, (int, float)):
        return stored == asked
    return type(stored) is type(asked) and stored == asked


def _text_of(value: Any) -> str:
    try:
        return json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)


def _db_path(data_dir: str | Path | None) -> Path | None:
    if data_dir is None or not str(data_dir).strip():
        return None
    return Path(str(data_dir)) / DB_NAME


def check_approved_promotion(data_dir: str | Path | None, key: str, value: Any) -> PromotionCheck:
    """Whether ``<data_dir>/rule_loop.sqlite3`` holds an approved promotion for ``(key, value)``.

    Allowed only when all hold (contract section 2): ``meta.schema_version`` is ``'1'``; a
    ``promotion`` row has ``approved = 1``, ``paper_setting_key = key`` and
    ``json.loads(paper_setting_value_json)`` equal to ``value``; and the ``run`` row its
    ``run_id`` names has ``status = 'complete'``. Never raises; never writes.
    """
    path = _db_path(data_dir)
    if path is None:
        return _refuse("the configuration has no data_dir, so the rule loop's database cannot "
                       "be found")
    if not path.exists():
        return _refuse(f"the rule loop's database does not exist ({DB_NAME} is not in "
                       f"{path.parent}): no rule has passed the loop's tests")
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True,
                               timeout=CONNECT_TIMEOUT_S)
    except (sqlite3.Error, OSError, ValueError) as exc:
        return _unreadable(exc)
    try:
        conn.execute("PRAGMA query_only=ON")
        return _answer(conn, key, value)
    except sqlite3.Error as exc:
        return _unreadable(exc)
    finally:
        conn.close()


def _unreadable(exc: BaseException) -> PromotionCheck:
    """The answer for a file that could not be read. Locked is said by name: it is the one case
    where trying again later may work."""
    text = str(exc).strip() or type(exc).__name__
    if "locked" in text.lower() or "busy" in text.lower():
        return _refuse(f"the rule loop's database is locked ({text}): the nightly run may be "
                       f"writing it. Try again in a few minutes", unreadable=True)
    return _refuse(f"the rule loop's database could not be read ({type(exc).__name__}: {text})",
                   unreadable=True)


def _answer(conn: sqlite3.Connection, key: str, value: Any) -> PromotionCheck:
    try:
        meta = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.OperationalError as exc:
        # Only "no such table" says the file is not a loop database. Anything else (a locked
        # file, a hot journal that cannot be opened read-only, an I/O error) means the file
        # could not be read, and the caller words it that way (review finding F8).
        if "no such table" not in str(exc).lower():
            raise
        return _refuse("the file is not a rule loop database: it has no meta table "
                       f"({exc}), so its schema version cannot be read")
    if meta is None or meta[0] != SCHEMA_VERSION:
        found = "no schema_version row" if meta is None else f"schema_version {meta[0]!r}"
        return _refuse(f"the rule loop's database has {found}; this gate reads only schema "
                       f"version {SCHEMA_VERSION!r}", unreadable=True)

    rows = conn.execute(
        "SELECT rule_id, version, paper_setting_value_json, approved, run_id FROM promotion "
        "WHERE paper_setting_key = ?", (key,)).fetchall()
    if not rows:
        return _refuse(f"the rule loop holds no promotion row for {key}: no rule that passed "
                       f"the loop's tests has this setting (Apply needs an approved row)")
    approved = [r for r in rows if r[3] == 1]
    if not approved:
        return _refuse(f"the rule loop holds a promotion row for {key} but it is not approved: "
                       f"the operator has not run `scripts/rule_loop.py approve` for it")

    other_values: list[str] = []
    run_problem: str | None = None
    for rule_id, version, value_json, _approved, run_id in approved:
        try:
            stored = json.loads(value_json)
        except (TypeError, ValueError, RecursionError):
            # `RecursionError`: a deeply nested array overruns the parser's stack (finding F7).
            other_values.append(f"{rule_id} v{version}: unreadable value")
            continue
        if not _same_value(stored, value):
            other_values.append(f"{rule_id} v{version}: {_text_of(stored)}")
            continue
        run = conn.execute("SELECT status FROM run WHERE run_id = ?", (run_id,)).fetchone()
        if run is not None and run[0] == "complete":
            return PromotionCheck(True, f"approved promotion {rule_id} v{version} sets {key} to "
                                        f"{_text_of(stored)} (run {run_id} complete)")
        run_problem = (f"the run {run_id} behind the approved row for {rule_id} v{version} is "
                       + ("missing" if run is None else f"{run[0]!r}, not 'complete'")
                       + ": its rows cannot be trusted")
    if run_problem is not None:
        return _refuse(run_problem)
    return _refuse(f"the rule loop's approved promotion for {key} is for another value "
                   f"({'; '.join(other_values)}), not {_text_of(value)}")
