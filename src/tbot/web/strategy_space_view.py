"""The Strategies page's data: the strategy space's view, as the bot last wrote it. Read-only.

**Reader of** ``<data_dir>/strategy_space/view.json`` (docs/strategy-space.md section 14.1). The
writer is the strategy space's live stage, once per in-session cycle, atomically (write a temporary
file, then rename it over the old one). Served by ``GET /api/strategies``. This module opens that
one file for reading, keeps a small cache and reads the clock it is handed. It writes nothing and
holds no broker: the dashboard cannot act on the bot (CLAUDE.md section 7).

**Cheap on purpose.** The page polls every 5 seconds and the handler shares the GIL with the
trading loop. One ``stat`` per request. The file is read, parsed and cleaned once per change of the
file (its modification time, size and inode), and the cleaned view is reused until it changes. The
only work done on every request is the age arithmetic.

**Unknown is not zero.** A view that is missing, too large, unreadable, of another schema, without
a timezone-aware ``as_of`` or without its list of boxes is ``{"available": false, "note": ...}``
and is never shown as a current view. A number that is NaN or infinite is written ``null``, because
Starlette encodes with ``allow_nan=False`` and ONE such number would turn the whole endpoint into
a 500 and the tab into "did not answer".

**Stale data is always visibly stale.** ``stale`` is true when the regular session is open and the
view is older than three cycles (or is from an earlier session, or is dated in the future). With the
market closed the last view of the session that closed last is the right thing to show, so
``stale`` is false and ``stale_why`` says "market closed"; ``age_s`` is still served, so the page
can say how old it is. A view from an EARLIER session than the one that closed last (the bot was
down, the host slept) is not that: it is stale, and ``stale_why`` names both sessions.

**No path leaves this module.** The page is reachable through a public tunnel, and the view carries
the writer's free text, which includes exception messages, and an ``OSError``'s message names the
file by its absolute path (``/Users/<account>/...``). Every string is rewritten before it is
cached: a path keeps its file's name and loses where it lives (the way ``/api/drawdown`` serves
``path.name``).

**NOT CLAIMED: profit, or an edge.** This module only carries what the bot wrote. Whether a
strategy has earned the right to buy is decided by the gate in ``tbot.shadow_learning.strategy_space.evidence``
(docs/strategy-space.md section 5), not here.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import threading
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from tbot.compute.timeto import market_date
from tbot.market_calendar import session_for

__all__ = ["EXPECTED_BOXES", "SCHEMA", "payload"]

SCHEMA = 1
"""The view.json schema this page reads (docs/strategy-space.md section 14.1)."""

_VIEW_DIR = "strategy_space"
_VIEW_FILE = "view.json"

_MAX_VIEW_BYTES = 8 * 1024 * 1024
"""A view larger than this is not one the writer makes (54 boxes come to a few hundred KB)."""

_MAX_DEPTH = 16
"""The view nests about seven levels (boxes, box, sides, side, reading, values, value)."""

_STALE_CYCLES = 3
"""A view older than this many cycles, in session time, is stale (the opening drive's own rule)."""

_FUTURE_TOLERANCE_S = 120.0
"""A view dated further ahead than this is not trusted: the writer's clock or the file is wrong."""

_DEFAULT_CYCLE_S = 60.0

EXPECTED_BOXES: Mapping[str, int] = MappingProxyType({
    "bot": 4,            # the bot's own strategies, shown beside the gallery (display only)
    "ADAPT": 18,         # the live signals of docs/strategy-space.md section 3
    "SAME_AS": 12,       # entries that repeat an adapted signal; they show the parent's sides
    "NA": 15,            # entries that do not apply to one TSLA option
    "METHOD": 5,         # entries about method (walk-forward and the like), not a signal
})
"""How many boxes the page shows, by group (docs/strategy-space.md section 8: 50 gallery entries
plus the bot's 4). The total is the sum, 54. A view that carries fewer or more says so."""

_GROUPS = tuple(EXPECTED_BOXES)

_cache_lock = threading.Lock()
_cache: dict[str, tuple[tuple[int, int, int], dict[str, Any]]] = {}
"""path -> (file identity, outcome). Failures are cached too, so a broken file is parsed once."""
_CACHE_LIMIT = 8


class _TooDeep(ValueError):
    """The view nests deeper than the writer ever does."""


def _non_finite(_token: str) -> None:
    # json.loads hands NaN, Infinity and -Infinity here. They are unknown, never a number.
    return None


_ABSOLUTE_PATH = re.compile(r"""
    (?<![\w:/.~$-])                  # not inside a word, a URL, a relative path or a ~/ path
    (?:
        [A-Za-z]:[\\/](?:[^\s'"<>|?*:;,()\[\]{}\\/]+[\\/])*[^\s'"<>|?*:;,()\[\]{}\\/]*   # C:\Users\x
      |
        /(?!api/)(?:[^\s/'"<>|:;,()\[\]{}\\]+/)+[^\s/'"<>|:;,()\[\]{}\\]*               # /Users/x/y
    )
""", re.VERBOSE)
"""An absolute path: Unix (``/a/b``, at least one directory) or Windows (``C:\\a\\b``). The route
``/api/...`` of this dashboard is not one, and neither is anything a slash follows a word on
(``and/or``, ``1/2``, a URL): the slash must start a token."""


def _scrub_path(match: re.Match[str]) -> str:
    """One matched path as its file's name, or ``<path>`` when it holds fewer than three parts.

    Three, not two: ``/Users/<account>`` is a home directory and its last part IS the account's
    name; ``/Users/<account>/x.json`` is a file inside one.
    """
    text = match.group(0)
    path = text.rstrip(".")                                     # a full stop ends the sentence
    parts = [p for p in re.split(r"[\\/]", path) if p]
    if len(path) > 1 and path[1] == ":":                        # a drive letter is not a directory
        parts = parts[1:]
    return (parts[-1] if len(parts) >= 3 else "<path>") + text[len(path):]


def _scrub_paths(text: str) -> str:
    """``text`` with every absolute filesystem path rewritten to its file's name."""
    if "/" not in text and "\\" not in text:
        return text
    return _ABSOLUTE_PATH.sub(_scrub_path, text)


def _clean(value: Any, depth: int = 0) -> Any:
    """``value`` with every NaN and infinity replaced by ``None`` and every path scrubbed.

    Raises ``_TooDeep``.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return _scrub_paths(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if depth >= _MAX_DEPTH:
        raise _TooDeep("the view nests deeper than any view the writer makes")
    if isinstance(value, dict):
        return {str(k): _clean(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v, depth + 1) for v in value]
    return str(value)               # json.loads produces nothing else; never reached in practice


def _short(value: Any, limit: int = 40) -> str:
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."


def _aware_instant(value: Any) -> dt.datetime | None:
    """An ISO-8601 string with an offset as an aware datetime; anything else is ``None``.

    A stamp with no offset is NOT guessed at (CLAUDE.md section 1: a naive datetime is an error,
    not a default-to-UTC).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


def _box_counts(boxes: list[dict[str, Any]], malformed: int) -> dict[str, Any]:
    """What the view carries against what the page promises (54 = 4 + 18 + 12 + 15 + 5)."""
    received: Counter[str] = Counter()
    ids: Counter[str] = Counter()
    for box in boxes:
        decision = box.get("decision")
        if box.get("kind") == "bot":
            group = "bot"
        elif isinstance(decision, str) and decision in _GROUPS and decision != "bot":
            group = decision
        else:
            group = "other"
        received[group] += 1
        box_id = box.get("id")
        if isinstance(box_id, str) and box_id:
            ids[box_id] += 1
        else:
            received["no_id"] += 1
    expected_total = sum(EXPECTED_BOXES.values())
    problems: list[str] = []
    for group in _GROUPS:
        if received[group] != EXPECTED_BOXES[group]:
            problems.append(f"{group}: the view carries {received[group]} boxes, "
                            f"the page expects {EXPECTED_BOXES[group]}")
    if received["other"]:
        problems.append(f"{received['other']} box(es) carry no known group (kind or decision)")
    if received["no_id"]:
        problems.append(f"{received['no_id']} box(es) carry no id")
    if malformed:
        problems.append(f"{malformed} entr{'y' if malformed == 1 else 'ies'} in the box list "
                        "are not boxes and were left out")
    for box_id, count in sorted(ids.items()):
        if count > 1:
            problems.append(f"box id {box_id} appears {count} times")
    total = len(boxes)
    if total != expected_total:
        problems.append(f"the view carries {total} boxes, the page expects {expected_total}")
    return {
        "expected": {"total": expected_total, **EXPECTED_BOXES},
        "received": {"total": total, **{g: received[g] for g in _GROUPS},
                     "other": received["other"]},
        "complete": not problems,
        "problems": problems,
    }


def _read_view(path: Path) -> dict[str, Any]:
    """The outcome for one file: ``{"note": ...}`` or ``{"view": ..., "as_of": ...}``. Never raises.

    The path is looked at with one ``stat``. The file is read and cleaned only when its identity
    (modification time in nanoseconds, size, inode) changed since the last call.
    """
    try:
        st = path.stat()
    except FileNotFoundError:
        return {"note": "the strategy space has not written a view yet: there is no view.json "
                        "under the data directory's strategy_space folder"}
    except OSError as exc:
        return {"note": f"view.json could not be examined ({type(exc).__name__})"}
    identity = (st.st_mtime_ns, st.st_size, st.st_ino)
    key = str(path)
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == identity:
            return hit[1]
    outcome = _parse(path, st.st_size)
    with _cache_lock:
        if len(_cache) >= _CACHE_LIMIT and key not in _cache:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (identity, outcome)
    return outcome


def _parse(path: Path, size: int) -> dict[str, Any]:
    if size > _MAX_VIEW_BYTES:
        return {"note": f"view.json is {size:,} bytes, larger than any view the strategy space "
                        "writes, so it was not read"}
    try:
        text = path.read_bytes().decode("utf-8")
        raw = json.loads(text, parse_constant=_non_finite)
        doc = _clean(raw)
    except _TooDeep:
        return {"note": "view.json nests deeper than any view the strategy space writes, so it "
                        "was not read"}
    except (OSError, ValueError, RecursionError) as exc:        # UnicodeDecodeError is a ValueError
        return {"note": f"view.json could not be read as JSON ({type(exc).__name__})"}
    if not isinstance(doc, dict):
        return {"note": "view.json is not a JSON object, so it is not a strategy-space view"}
    schema = doc.get("schema")
    if type(schema) is not int or schema != SCHEMA:             # True == 1 in Python: not a schema
        return {"note": f"view.json is schema {_short(schema)}; this page reads schema "
                        f"{SCHEMA}, so the view is not shown as current"}
    as_of = _aware_instant(doc.get("as_of"))
    if as_of is None:
        return {"note": "view.json carries no timezone-aware as_of, so its age is unknown and "
                        "the view is not shown as current"}
    boxes = doc.get("boxes")
    if not isinstance(boxes, list):
        return {"note": "view.json has no list of boxes, so there is nothing to draw"}
    kept = [b for b in boxes if isinstance(b, dict)]
    doc["boxes"] = kept
    return {"view": doc, "as_of": as_of,
            "box_counts": _box_counts(kept, len(boxes) - len(kept))}


def _market_open(now: dt.datetime) -> bool | None:
    """Whether a regular session is open at ``now``, from the exchange calendar; ``None`` if the
    calendar cannot answer (the staleness rule is then applied, which is the strict direction)."""
    try:
        session = session_for(market_date(now))
    except Exception:                                           # a panel never raises
        return None
    return session is not None and session.contains(now)


_LOOKBACK_DAYS = 10
"""How far back the calendar is searched for the session that closed last. The longest closure it
produces is four days (a holiday against a weekend); past this the answer is unknown."""


def _last_closed_session(now: dt.datetime) -> dt.date | None:
    """The market date of the latest regular session that had closed by ``now``, or ``None`` when
    the calendar names none within the look-back (or raises). Unknown is not a date."""
    try:
        day = market_date(now)
        for _ in range(_LOOKBACK_DAYS):
            session = session_for(day)
            if session is not None and session.close <= now:
                return day
            day -= dt.timedelta(days=1)
    except Exception:                                           # a panel never raises
        return None
    return None


def _freshness(as_of: dt.datetime, now: dt.datetime, cycle_s: float
               ) -> tuple[float | None, bool, str, bool | None]:
    """``(age_s, stale, stale_why, market_closed)``. Display only.

    The same rule as the opening drive's chip (``_drive_freshness`` in ``tbot.web.api``): decided
    in SESSION time, so a page left open overnight is not alarming all night. Inside the session a
    view is stale when it is from an earlier market date or older than three cycles. A view dated
    in the future has an age nobody can trust, so its age is unknown (``None``) and it is stale.

    With the market closed the view is shown as the last of its session, and is not stale, only if
    it is from the session that closed last: the writer writes in session, so a view from an
    earlier one means the bot wrote nothing in the session that has just ended (it was down, or
    the host slept), and that view is stale. When the calendar cannot say which session closed
    last, the strict rule below applies, as it does when the calendar cannot say if the market is
    open.
    """
    wall_s = (now - as_of).total_seconds()
    open_now = _market_open(now)
    closed: bool | None = None if open_now is None else not open_now
    if wall_s < -_FUTURE_TOLERANCE_S:
        return (None, True,
                f"The view is dated {-wall_s:.0f} s in the future of this machine's clock, so "
                "its age cannot be trusted", closed)
    age_s = round(max(0.0, wall_s), 1)
    if open_now is False:
        last = _last_closed_session(now)
        if last is not None:
            view_day = market_date(as_of)
            if view_day >= last:
                return age_s, False, "market closed", True
            return (age_s, True,
                    f"The view is from an earlier session, {view_day.isoformat()}; the session of "
                    f"{last.isoformat()} has closed since and the file holds no view from it", True)
    if market_date(as_of) != market_date(now):
        return (age_s, True, "The view is from an earlier session; this session's strategy space "
                             "has not written one yet", closed)
    if wall_s > _STALE_CYCLES * cycle_s:
        return (age_s, True, f"The view is {wall_s:.0f} s old, more than {_STALE_CYCLES} cycles "
                             f"of {cycle_s:.0f} s", closed)
    return age_s, False, "", closed


def _cycle_s(cycle_seconds: Any) -> float:
    try:
        value = float(cycle_seconds)
    except (TypeError, ValueError):
        return _DEFAULT_CYCLE_S
    return value if math.isfinite(value) and value > 0 else _DEFAULT_CYCLE_S


def payload(data_dir: Path | str | None, *, now: dt.datetime, cycle_seconds: int) -> dict[str, Any]:
    """The page data at ``now``: the view plus ``age_s``, ``stale``, ``stale_why``.

    ``now`` must be timezone-aware (a naive one is an error, not a guess). Everything else fails
    soft: a missing, unreadable or foreign view is ``{"available": False, "note": ...}``. The
    served keys beyond the view's own are ``available``, ``age_s``, ``stale``, ``stale_why``,
    ``market_closed``, ``cycle_seconds`` and ``box_counts``; they override a key of the same name
    in the file.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    cycle_s = _cycle_s(cycle_seconds)
    unavailable: dict[str, Any] = {"available": False, "cycle_seconds": cycle_s}
    if data_dir is None or not str(data_dir).strip():
        return {**unavailable, "note": "no data directory is configured, so the strategy "
                                       "space's view cannot be read"}
    outcome = _read_view(Path(data_dir) / _VIEW_DIR / _VIEW_FILE)
    if "view" not in outcome:
        return {**unavailable, "note": outcome["note"]}
    age_s, stale, stale_why, closed = _freshness(outcome["as_of"], now, cycle_s)
    return {
        **outcome["view"],
        "available": True,
        "age_s": age_s,
        "stale": stale,
        "stale_why": stale_why,
        "market_closed": closed,
        "cycle_seconds": cycle_s,
        "box_counts": outcome["box_counts"],
    }
