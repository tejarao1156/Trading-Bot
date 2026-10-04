"""Strict reading of what a model said, and of what a provider's error said.

Pure text in, plain values out: nothing here makes a request, touches a disk or
reads a clock, so the gate, the egress and the old router can all import it
without importing each other.

**A parse failure is never a trade** (CLAUDE.md section 3). Everything this module
cannot read cleanly comes back as ``None`` with a named :class:`ParseReason`, and
the caller turns that into REVIEW. Six rules, each from a reproduced mistake:

* ``<think>`` blocks are removed *before* the search. A draft verdict inside a
  reasoning block used to win over the real answer after it.
* A duplicate key is rejected. ``json.loads`` keeps the last, so
  ``{"direction": "up", "direction": "down"}`` was a direction the model gave
  twice and meant once.
* ``NaN``, ``Infinity`` and a literal like ``1e999`` are rejected. Python accepts
  all three, and each one poisons every comparison it later meets.
* Two top-level objects that disagree are REVIEW, not "the first one wins".
* A key outside the view's allowed set is dropped, and counted **by name**. A
  ``price``, ``strike`` or ``qty`` from a model is a finding, and a silent drop
  hides it.
* No Unicode normalisation. A full-width letter-for-letter copy of ``up`` or a ``u`` with a zero-width
  space inside is not ``up``, and normalising it would turn a look-alike into a
  tradeable word.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
import re
from dataclasses import dataclass
from enum import StrEnum

from tbot.agents.schemas import DriveView, NewsView2

__all__ = [
    "DRIVE_VIEW_KEYS",
    "MIN_SECRET_LEN",
    "NEWS_VIEW2_KEYS",
    "ParseOutcome",
    "ParseReason",
    "extract_json_object",
    "mentions_data_policy",
    "observed_reset",
    "strict_object",
    "strip_think",
]

MIN_SECRET_LEN = 6
"""The shortest exact credential value scrubbed from a prompt, a reply or an error.

The bot's own scrub list (``app._MIN_SCRUBBED_LEN``) used six and the client used
eight, so a seven-character secret was removed by one and left by the other; there
is one number now, here, and a test holds the two equal. Shorter than this is not a
credential: removing a two-letter region code from every sentence would mangle the
text a model is asked about, and removing a one-letter "key" from a JSON reply would
corrupt it.
"""

NEWS_VIEW2_KEYS = frozenset(f.name for f in dataclasses.fields(NewsView2))
DRIVE_VIEW_KEYS = frozenset(f.name for f in dataclasses.fields(DriveView))


class ParseReason(StrEnum):
    OK = "OK"
    EMPTY = "EMPTY"
    NO_OBJECT = "NO_OBJECT"
    NOT_AN_OBJECT = "NOT_AN_OBJECT"
    DUPLICATE_KEY = "DUPLICATE_KEY"
    NON_FINITE = "NON_FINITE"
    CONFLICTING_OBJECTS = "CONFLICTING_OBJECTS"


@dataclass(frozen=True, slots=True)
class ParseOutcome:
    """A strict parse. Lives here and not in ``agents/schemas.py`` on purpose: the
    module-wide no-number test enumerates every dataclass that module exposes, and
    this one carries a tuple of key names."""

    payload: dict | None
    dropped_keys: tuple[str, ...] = ()
    reason: ParseReason = ParseReason.OK


class _Rejected(ValueError):
    def __init__(self, reason: ParseReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.DOTALL | re.IGNORECASE)
_THINK_CLOSE = re.compile(r"</think>", re.IGNORECASE)


def strip_think(text: str) -> str:
    """``text`` without its reasoning blocks.

    A block that never closes is cut to the end of the text (the model ran out of
    room thinking, so nothing after the tag is an answer), and a closing tag with
    no opening one discards everything before it (some providers drop the opening
    tag).
    """
    text = _THINK_BLOCK.sub("", text)
    text = _THINK_OPEN.sub("", text)
    parts = _THINK_CLOSE.split(text)
    return parts[-1] if len(parts) > 1 else text


def _pairs(items: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in items:
        if key in out:
            raise _Rejected(ParseReason.DUPLICATE_KEY)
        out[key] = value
    return out


def _constant(_name: str):
    raise _Rejected(ParseReason.NON_FINITE)


def _float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise _Rejected(ParseReason.NON_FINITE)
    return value


def _loads(text: str):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant,
                      parse_float=_float)


def _top_level_spans(content: str) -> list[tuple[int, int]]:
    """Every top-level ``{...}`` span. Braces inside strings do not count, and a
    span that fails to parse is skipped whole, never searched inside: the old
    scan restarted at the next ``{`` and returned an inner object the model never
    gave as its answer."""
    spans: list[tuple[int, int]] = []
    depth, start, in_string, escaped = 0, -1, False, False
    for i, ch in enumerate(content):
        if depth and in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif depth and ch == '"':
            in_string = True
        elif depth and ch == "}":
            depth -= 1
            if depth == 0:
                spans.append((start, i + 1))
    return spans


def strict_object(text: object, allowed_keys: frozenset[str] | None = None) -> ParseOutcome:
    """The one JSON object in ``text``, or a named reason it is not there.

    ``allowed_keys`` is the view's field set: other top-level keys are removed
    from the payload and returned in ``dropped_keys``, sorted, by name.
    """
    if not isinstance(text, str) or not text.strip():
        return ParseOutcome(None, (), ParseReason.EMPTY)
    content = strip_think(text).strip()
    if not content:
        return ParseOutcome(None, (), ParseReason.EMPTY)

    rejected: ParseReason | None = None
    objects: list[dict] = []
    try:
        whole = _loads(content)
    except _Rejected as exc:
        rejected = exc.reason
    except ValueError:
        pass
    else:
        if not isinstance(whole, dict):
            return ParseOutcome(None, (), ParseReason.NOT_AN_OBJECT)
        objects.append(whole)

    if not objects:
        for start, end in _top_level_spans(content):
            try:
                parsed = _loads(content[start:end])
            except _Rejected as exc:
                rejected = rejected or exc.reason
                continue
            except ValueError:
                continue
            if isinstance(parsed, dict):
                objects.append(parsed)

    if not objects:
        return ParseOutcome(None, (), rejected or ParseReason.NO_OBJECT)
    first = objects[0]
    if any(other != first for other in objects[1:]):
        return ParseOutcome(None, (), ParseReason.CONFLICTING_OBJECTS)
    if allowed_keys is None:
        return ParseOutcome(first, (), ParseReason.OK)
    dropped = tuple(sorted(str(k) for k in first if k not in allowed_keys))
    kept = {k: v for k, v in first.items() if k in allowed_keys}
    return ParseOutcome(kept, dropped, ParseReason.OK)


def extract_json_object(text: object) -> dict | None:
    """The strict reading, as the plain dict-or-``None`` the old layer expects."""
    return strict_object(text).payload


# ----------------------------------------------------------- provider errors
_POLICY_WORDS = ("data policy", "data_collection", "privacy", "no allowed providers")


def mentions_data_policy(message: str) -> bool:
    """Whether an error body is about the data-collection preference.

    A 404 "no endpoints found that match your data policy" is the provider
    saying that no host serves this model *with data collection denied*. It was
    read as "the model was removed", the model was benched for twenty minutes,
    and the preference that causes it was never looked at. It is its own class
    and is never relaxed automatically.
    """
    text = (message or "").lower()
    return any(word in text for word in _POLICY_WORDS)


_RESET = re.compile(r"x-ratelimit-reset\W{0,4}(\d{9,14})\b", re.IGNORECASE)


def observed_reset(message: str, now: dt.datetime) -> dt.datetime | None:
    """The provider's own reset time, if the error carries a plausible one.

    ``quota.py`` promised that an observed reset is trusted over the midnight
    assumption, and no caller ever passed one. The client appends
    ``X-RateLimit-Reset`` to the error text when the response carries it.

    OpenRouter's limits page names the header and does not state its unit, so
    both epoch seconds and epoch milliseconds are read (a value above 1e11
    cannot be seconds before the year 5000). Not verified against a live 429:
    anything already past or more than two days ahead is ignored, and the
    caller falls back to its default rather than unblocking the account now or
    blocking it for a week on a garbled value.

    Lives here, and ``tbot.llm.router`` re-exports it, so the gate's transport
    can read a reset without importing the old router and its free-tier quota.
    """
    found = _RESET.search(message or "")
    if found is None:
        return None
    raw = int(found.group(1))
    seconds = raw / 1000 if raw > 100_000_000_000 else raw
    try:
        at = dt.datetime.fromtimestamp(seconds, tz=dt.UTC)
    except (OverflowError, OSError, ValueError):
        return None
    if at <= now or at > now + dt.timedelta(days=2):
        return None
    return at
