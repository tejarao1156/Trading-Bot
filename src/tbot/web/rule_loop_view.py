"""What ``GET /api/rule_loop`` serves: the learning loop's nightly report, read-only.

The loop (``scripts/rule_loop.py nightly``, group G8) replays custom rules on recorded
data and writes ``<data_dir>/rule_loop/latest.json``. This module reads that one file and
the automatic-pause state file (``<data_dir>/paper_auto_switch_state.json``, written later
by T5.6) and says what they hold. It writes nothing, opens no database and takes no lock.

The rules this module keeps (the contract is ``CONTRACT-wave3.md`` section 3):

* A report that is missing, unreadable, over the size cap, of another schema or without a
  completion marker is **no data, said in words**. It is never an empty table, never zeros
  and never a 500. ``null`` in the report stays ``null``: unknown is not zero.
* The report is **stale** when it is older than the newest session whose report is already
  due. A session's report is due 18 hours after its close (the nightly may start 16:20 to
  05:30 ET and ends by 09:00 ET, so 18 hours after a 16:00 close is 10:00 ET the next day).
  The yardstick is that due session, not the latest completed one: the latest session's
  report is not yet due from its close until the next morning, and judging against it made a
  report of any age read as fresh through that gap. The exchange calendar decides what a
  session is, never a weekday list.
* Parsing is cached by the file's modified time and size, so the page's five-second poll
  does not re-read a large file. The cache is a plain dict: a lost race costs one extra
  parse and nothing else, so it needs no lock.
* Nothing here can reach an order. The dashboard is read-only (CLAUDE.md section 7).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tbot.market_calendar import ET, Session, session_for

log = logging.getLogger("tbot.web.rule_loop")

REPORT_SCHEMA = "rule_loop_report/1"
"""The only report schema this reader accepts (``CONTRACT-wave3.md`` section 3)."""

PAUSE_SCHEMA = "paper_auto_switch/1"
"""The only automatic-pause state schema this reader accepts."""

REPORT_FILE = Path("rule_loop") / "latest.json"
PAUSE_STATE_FILE = "paper_auto_switch_state.json"

MAX_REPORT_BYTES = 640 * 1024
"""The writer caps a report at 512 KB; this reader refuses a file well past that rather than
parse something that is not the report."""

STALE_AFTER_CLOSE = dt.timedelta(hours=18)
"""A report must cover the latest completed session by this long after that session's close."""

LABELS = ["virtual replay, not paper"]
"""Every figure from the loop is a replay on recorded data, never a trade the bot placed."""

PAUSE_ACTIONS = ("pause", "switch")

_LOOKBACK_DAYS = 14

# path -> ((mtime_ns, size), parsed result). A plain dict: see the module docstring.
_CACHE: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}


# ---------------------------------------------------------------------------- calendar
def latest_completed_session(now: dt.datetime) -> Session | None:
    """The newest session whose close is at or before ``now``, or ``None`` if the calendar
    cannot find one in the last two weeks. ``now`` must be timezone-aware."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ET)
    day = local.date()
    for _ in range(_LOOKBACK_DAYS):
        session = session_for(day)
        if session is not None and session.close.astimezone(dt.UTC) <= now.astimezone(dt.UTC):
            return session
        day -= dt.timedelta(days=1)
    return None


def stale_deadline(session: Session) -> dt.datetime:
    """The instant 18 hours after ``session`` closed, as an Eastern time.

    Added in UTC: ``datetime + timedelta`` on a zoned value adds wall-clock time, which is an
    hour wrong across a daylight-saving change.
    """
    return (session.close.astimezone(dt.UTC) + STALE_AFTER_CLOSE).astimezone(ET)


def due_session(now: dt.datetime) -> Session | None:
    """The newest session whose report is already DUE at ``now``, or ``None``.

    A session's report is due 18 hours after its close (``stale_deadline``). Walking back from
    today's Eastern date, this is the first session whose deadline is at or before ``now``,
    compared in UTC. It is NOT the latest completed session: from each close until 10:00 ET the
    next day that session's report is not yet due, and judging against it made a report of any
    age read as fresh through the whole evening gap. ``now`` must be timezone-aware.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now_utc = now.astimezone(dt.UTC)
    day = now.astimezone(ET).date()
    for _ in range(_LOOKBACK_DAYS):
        session = session_for(day)
        if session is not None and stale_deadline(session).astimezone(dt.UTC) <= now_utc:
            return session
        day -= dt.timedelta(days=1)
    return None


def staleness(session_date: dt.date, now: dt.datetime) -> dict[str, Any]:
    """Whether a report for ``session_date`` is stale at ``now``, with the numbers behind it.

    Stale means the report is older than the newest session whose report is already due
    (:func:`due_session`). ``stale`` is ``None`` (unknown, never ``False``) when the calendar
    cannot name that session or the latest completed one. A report dated at or after the due
    session is not stale. ``fresh_until`` is the latest completed session's own deadline;
    ``due_session`` and ``due_by`` are the session the report is judged against and its deadline.
    """
    latest = latest_completed_session(now)
    due = due_session(now)
    if latest is None or due is None:
        return {"stale": None, "latest_completed_session": latest.date.isoformat() if latest else None,
                "fresh_until": stale_deadline(latest).isoformat() if latest else None,
                "due_session": due.date.isoformat() if due else None,
                "due_by": stale_deadline(due).isoformat() if due else None,
                "stale_reason": "the exchange calendar found no completed session"
                                if latest is None else
                                "the exchange calendar found no session whose report is due"}
    due_by = stale_deadline(due)
    deadline = stale_deadline(latest)
    stale = session_date < due.date
    if stale:
        reason = (f"the report is for the {session_date.isoformat()} session; the "
                  f"{due.date.isoformat()} session's report was due by "
                  f"{due_by.strftime('%Y-%m-%d %H:%M')} ET")
    elif session_date >= latest.date:
        # A report for the latest completed session (or later), read before that session's own
        # report is due (the evening gap): it covers the session it says it covers, not the
        # older due one. NN4. Named by its own date, never by the latest session's.
        reason = f"the report covers the {session_date.isoformat()} session"
    elif due.date < latest.date:
        reason = (f"the report covers the {due.date.isoformat()} session; the "
                  f"{latest.date.isoformat()} session's report is not due until "
                  f"{deadline.strftime('%Y-%m-%d %H:%M')} ET")
    else:
        reason = f"the report covers the {latest.date.isoformat()} session"
    return {"stale": stale, "latest_completed_session": latest.date.isoformat(),
            "fresh_until": deadline.isoformat(), "due_session": due.date.isoformat(),
            "due_by": due_by.isoformat(), "stale_reason": reason}


# ------------------------------------------------------------------------- file reading
def _data_dir(config: Mapping[str, Any] | None) -> Path:
    raw = (config or {}).get("data_dir") or str(Path.home() / ".trading-bot")
    return Path(str(raw)).expanduser()


def _read_cached(path: Path, parse) -> dict[str, Any]:
    """``parse(raw_bytes)`` for the file at ``path``, cached by modified time and size.

    ``parse`` returns a dict with a ``status``. A missing file is ``{"status": "missing"}``
    and an OS error is ``{"status": "unreadable"}``; neither is cached, so a file that
    appears or heals is read on the next request.
    """
    key = str(path)
    try:
        info = path.stat()
    except FileNotFoundError:
        _CACHE.pop(key, None)
        return {"status": "missing"}
    except OSError as exc:
        return {"status": "unreadable", "note": f"the file could not be examined ({type(exc).__name__})"}
    signature = (info.st_mtime_ns, info.st_size)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == signature:
        return hit[1]
    if info.st_size > MAX_REPORT_BYTES:
        result: dict[str, Any] = {
            "status": "too_large",
            "note": f"the file is {info.st_size} bytes, over the {MAX_REPORT_BYTES} byte limit"}
    else:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            return {"status": "unreadable",
                    "note": f"the file could not be opened ({type(exc).__name__})"}
        result = parse(raw)
    _CACHE[key] = (signature, result)
    return result


def _parse_report(raw: bytes) -> dict[str, Any]:
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return {"status": "unreadable", "note": "the report is not valid JSON"}
    if not isinstance(doc, dict):
        return {"status": "unreadable", "note": "the report is not a JSON object"}
    if doc.get("schema") != REPORT_SCHEMA:
        return {"status": "wrong_schema",
                "note": f"the report's schema is {doc.get('schema')!r}; this page reads "
                        f"{REPORT_SCHEMA!r} only"}
    if doc.get("run_complete") is not True:
        return {"status": "incomplete",
                "note": "the report has no completion marker (run_complete is not true), so "
                        "it is not treated as a finished run"}
    try:
        session_date = dt.date.fromisoformat(str(doc.get("session_date")))
    except ValueError:
        return {"status": "unreadable", "note": "the report's session_date is not a date"}
    return {"status": "ok", "report": doc, "session_date": session_date}


def _numbers_text(value: Any) -> str | None:
    """One line for the check's numbers, whatever shape the writer chose. ``None`` stays ``None``."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        return "; ".join(f"{k} {v}" for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(str(v) for v in value)
    return str(value)


def _parse_pause_state(raw: bytes) -> dict[str, Any]:
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return {"status": "unreadable", "note": "the automatic-pause state file is not valid JSON"}
    if not isinstance(doc, dict) or doc.get("schema") != PAUSE_SCHEMA:
        return {"status": "unreadable",
                "note": f"the automatic-pause state file is not schema {PAUSE_SCHEMA!r}"}
    action = doc.get("action")
    strategy = doc.get("strategy")
    check = doc.get("check")
    written = doc.get("written")
    if action not in PAUSE_ACTIONS:
        return {"status": "unreadable",
                "note": f"the automatic-pause state names an unknown action {action!r}"}
    if not isinstance(strategy, str) or not strategy:
        return {"status": "unreadable", "note": "the automatic-pause state names no strategy"}
    if not isinstance(check, str):
        return {"status": "unreadable", "note": "the automatic-pause state names no check"}
    if not isinstance(written, bool):
        return {"status": "unreadable",
                "note": "the automatic-pause state does not say whether the setting was "
                        "written (written is not true or false)"}
    try:
        fired = dt.datetime.fromisoformat(str(doc.get("fired_at")))
    except ValueError:
        return {"status": "unreadable", "note": "the automatic-pause state's fired_at is not a time"}
    if fired.tzinfo is None:
        return {"status": "unreadable",
                "note": "the automatic-pause state's fired_at has no timezone (a naive time is refused)"}
    numbers = doc.get("numbers")
    return {"status": "recorded", "record": {
        "action": action, "strategy": strategy, "fired_at": fired.isoformat(),
        "check": check, "numbers": numbers, "numbers_text": _numbers_text(numbers),
        "written": written}}


# ------------------------------------------------------------------------------ payload
def report_block(config: Mapping[str, Any] | None, now: dt.datetime) -> dict[str, Any]:
    """The report half of the answer: ``available``, staleness and the report itself."""
    out: dict[str, Any] = {"labels": list(LABELS)}
    read = _read_cached(_data_dir(config) / REPORT_FILE, _parse_report)
    status = read["status"]
    if status != "ok":
        notes = {
            "missing": "no loop report has been written yet: the nightly loop has not produced "
                       "rule_loop/latest.json on this machine",
        }
        out.update({"available": False, "status": status,
                    "note": notes.get(status) or read.get("note", "the report could not be read"),
                    "stale": None, "age_s": None, "session_date": None, "written_at": None,
                    "latest_completed_session": None, "fresh_until": None, "due_session": None,
                    "due_by": None, "stale_reason": None, "report": None})
        return out
    report = read["report"]
    session_date: dt.date = read["session_date"]
    written_at = report.get("written_at")
    age_s = None
    try:
        written = dt.datetime.fromisoformat(str(written_at))
        if written.tzinfo is not None:
            age_s = max(0.0, (now.astimezone(dt.UTC) - written.astimezone(dt.UTC)).total_seconds())
    except ValueError:
        pass
    out.update({"available": True, "status": "ok", "note": None,
                "session_date": session_date.isoformat(),
                "written_at": written_at if isinstance(written_at, str) else None,
                "age_s": age_s, "report": report, **staleness(session_date, now)})
    return out


def pause_block(config: Mapping[str, Any] | None) -> dict[str, Any]:
    """The automatic-pause half: ``none`` (no file), ``recorded`` or ``unreadable``."""
    read = _read_cached(_data_dir(config) / PAUSE_STATE_FILE, _parse_pause_state)
    status = read["status"]
    if status == "missing":
        return {"state": "none", "record": None, "note": None}
    if status == "recorded":
        return {"state": "recorded", "record": read["record"], "note": None}
    return {"state": "unreadable", "record": None,
            "note": read.get("note", "the automatic-pause state could not be read")}


def payload(config: Mapping[str, Any] | None, now: dt.datetime) -> dict[str, Any]:
    """The whole ``/api/rule_loop`` answer. Never raises: each half is guarded on its own."""
    try:
        out = report_block(config, now)
    except Exception as exc:                        # a panel never raises
        log.exception("the loop report is not readable")
        out = {"available": False, "status": "error", "labels": list(LABELS),
               "note": f"the loop report could not be read: {type(exc).__name__}",
               "stale": None, "age_s": None, "session_date": None, "written_at": None,
               "latest_completed_session": None, "fresh_until": None, "due_session": None,
               "due_by": None, "stale_reason": None, "report": None}
    try:
        out["auto_pause"] = pause_block(config)
    except Exception as exc:                        # a panel never raises
        log.exception("the automatic-pause state is not readable")
        out["auto_pause"] = {"state": "unreadable", "record": None,
                             "note": f"the automatic-pause state could not be read: "
                                     f"{type(exc).__name__}"}
    return out
