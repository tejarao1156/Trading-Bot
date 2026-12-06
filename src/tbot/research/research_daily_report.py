"""The daily research report's shape, and the read-only reader of it.

``tbot.research.research_daily`` is the runner: it spawns the research tools and writes
``<data_dir>/research_daily/YYYY-MM-DD.json`` and ``latest.json``. This module is everything
the DASHBOARD needs of that, and nothing it must not have: it opens no database, starts no
process and writes no file, and it imports neither ``subprocess``, ``sqlite3`` nor
``tempfile`` (a test reads the imports, so the page's endpoint cannot be a second path to
running anything: CLAUDE.md section 7). The vocabulary both halves share lives here so the
writer and the reader cannot drift apart.

**What the reader computes.** Nothing the file does not already hold, except its age, whether
a close has passed since it was written (NOT CURRENT), and the removal of absolute paths: the
page is reachable through a public tunnel, and a path is a username.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import math
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, session_for

SCHEMA_VERSION = 1
KIND = "research_daily"
POINTER_KIND = "research_daily_latest"
REPORT_DIR = "research_daily"
LATEST_NAME = "latest.json"
REPORT_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
MAX_REPORT_BYTES = 2_000_000
"""Larger than any report the runner writes (three steps and a few tails)."""

OK = "ok"
INSUFFICIENT = "insufficient"
WITHHELD = "withheld"
NO_DATA = "no_data"
REFUSED = "refused"
FAILED = "failed"
SKIPPED = "skipped"
STATUSES = (OK, INSUFFICIENT, WITHHELD, NO_DATA, REFUSED, FAILED, SKIPPED)
"""How one step went. The page draws exactly these; a test pins the two lists together."""

_PATH_IN_TEXT = re.compile(r"(?<![\w.:/-])/(?:[^\s/'\"<>]+/)+([^\s/'\"<>]+)")


def scrub_paths(text: str) -> str:
    """Absolute paths reduced to their last component."""
    return _PATH_IN_TEXT.sub(lambda m: m.group(1), text)


def read_json(path: str | Path) -> Any:
    """The parsed file, or ``None`` for a missing, oversized, unreadable or invalid one."""
    try:
        target = Path(path)
        if target.stat().st_size > MAX_REPORT_BYTES:
            return None
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


def last_close_at(now: dt.datetime) -> dt.datetime | None:
    """The most recent regular close at or before ``now``, from the exchange calendar."""
    day = market_date(now)
    for _ in range(10):
        session = session_for(day)
        if session is not None and session.close <= now:
            return session.close
        day -= dt.timedelta(days=1)
    return None


def _age_words(seconds: float) -> str:
    days, rest = divmod(max(0.0, seconds), 86400.0)
    if days >= 1:
        return f"{int(days)} day{'' if int(days) == 1 else 's'}"
    hours = rest / 3600.0
    return f"{hours:.0f} h" if hours >= 1 else f"{rest / 60.0:.0f} min"


def _public(value: Any, depth: int = 0) -> Any:
    """A JSON-safe copy with every string stripped of absolute paths, depth-bounded."""
    if depth > 4:
        return None
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return scrub_paths(value)
    if isinstance(value, Mapping):
        return {str(k): _public(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_public(v, depth + 1) for v in value[:50]]
    return None


def _public_command(argv: object) -> str | None:
    """The command as words: the interpreter dropped, each absolute path its last part."""
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        return None
    shown = [os.path.basename(a) if a.startswith("/") else a for a in argv]
    return " ".join(shown[1:]) if len(shown) > 1 else " ".join(shown)


def _unavailable(status: str, why: str) -> dict[str, Any]:
    return {"available": False, "status": status, "why": why, "overall": None, "steps": None}


def served_view(data_dir: str | Path | None, now: dt.datetime) -> dict[str, Any]:
    """The body of ``GET /api/research_daily``. Never raises.

    ``not_produced`` (no pointer, or the file it names is gone), ``unreadable`` (a file that
    is not this report's shape) or ``ok``. A report is NOT CURRENT when no run has been
    written since the last close; its age and the date it covers are always served, so a dead
    runner reads as stale and never as yesterday's good numbers.
    """
    try:
        return _served_view(data_dir, now)
    except Exception as exc:  # a panel never raises
        return _unavailable("unreadable", f"the report could not be read ({type(exc).__name__})")


def _served_view(data_dir: str | Path | None, now: dt.datetime) -> dict[str, Any]:
    # DATA-DIR (21 Nov 2026): no fallback to the live data folder. A state with no `data_dir` read the REAL folder, which
    # made a test depend on the host; with none, no report can be looked for and the page says so.
    if not isinstance(data_dir, (str, os.PathLike)) or not str(data_dir):
        return _unavailable("not_produced", "the configuration has no data_dir, so no report can be looked for "
                                            "(there is no fallback to a default folder)")
    base = Path(str(data_dir)).expanduser() / REPORT_DIR
    pointer = base / LATEST_NAME
    if not pointer.exists():
        return _unavailable(
            "not_produced",
            "no run has been written: scripts/research_daily.py writes "
            f"{REPORT_DIR}/{LATEST_NAME} once after the 16:05 ET close, and nothing installed "
            "here runs it")
    held = read_json(pointer)
    name = held.get("report") if isinstance(held, dict) else None
    if (not isinstance(held, dict) or held.get("kind") != POINTER_KIND
            or not isinstance(name, str) or not REPORT_NAME.match(name)):
        return _unavailable("unreadable", "latest.json is not this runner's pointer")
    path = base / name
    if not path.exists():
        return _unavailable("not_produced",
                            f"latest.json names {name} and that file is not there")
    doc = read_json(path)
    steps = doc.get("steps") if isinstance(doc, dict) else None
    if (not isinstance(doc, dict) or doc.get("kind") != KIND
            or doc.get("schema") != SCHEMA_VERSION or not isinstance(steps, list)
            or not all(isinstance(s, dict) for s in steps)):
        return _unavailable("unreadable",
                            f"{name} is not a version-{SCHEMA_VERSION} research report")
    generated: dt.datetime | None = None
    raw = doc.get("generated_at")
    if isinstance(raw, str):
        with contextlib.suppress(ValueError):
            parsed = dt.datetime.fromisoformat(raw)
            generated = parsed if parsed.tzinfo is not None else None
    reasons: list[str] = []
    age_s: float | None = None
    if generated is None:
        reasons.append("its time of writing is missing or unreadable")
    else:
        age_s = (now - generated).total_seconds()
        if age_s < -300:
            reasons.append("its time of writing is in the future")
        close = last_close_at(now)
        if close is None:
            reasons.append("the last close could not be found to compare with")
        elif generated < close:
            reasons.append(f"no run has been written since the last close "
                           f"({close.astimezone(ET):%a %d %b %H:%M} ET); this one is "
                           f"{_age_words(age_s)} old")
    out_steps = [{
        "name": s.get("name"), "status": s.get("status"), "why": _public(s.get("why")),
        "exit_code": s.get("exit_code"), "seconds": s.get("seconds"), "ran": s.get("ran"),
        "nice": s.get("nice"), "venue": _public(s.get("venue")),
        "source": _public(s.get("source")), "tier": _public(s.get("tier")),
        "input_span": _public(s.get("input_span")), "facts": _public(s.get("facts")),
        "command": _public_command(s.get("command"))} for s in steps]
    ledger = doc.get("ledger") if isinstance(doc.get("ledger"), dict) else {}
    return {
        "available": True, "status": "ok", "why": None, "path": name,
        "generated_at": generated.isoformat() if generated else None,
        "generated_age_s": round(max(0.0, age_s), 1) if age_s is not None else None,
        "stale": bool(reasons), "stale_reasons": reasons,
        "market_date": _public(doc.get("market_date")),
        "input_dates": _public(doc.get("input_dates")),
        "overall": _public(doc.get("overall")), "counts": _public(doc.get("counts")),
        "forced_inside_market_hours": bool(doc.get("forced_inside_market_hours")),
        "ledger": {"copied": bool(ledger.get("copied")),
                   "error": _public(ledger.get("error")),
                   "closed_entries": _public(ledger.get("closed_entries")),
                   "first_entry_date": _public(ledger.get("first_entry_date")),
                   "last_entry_date": _public(ledger.get("last_entry_date")),
                   "entries_in_input_dates": _public(ledger.get("entries_in_input_dates"))},
        "steps": out_steps,
        "not_run": _public(doc.get("not_run")),
        "not_a_recommendation": _public(doc.get("not_a_recommendation")),
    }
