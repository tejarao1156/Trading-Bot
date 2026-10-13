"""The Jev view: one closed question, answered with a word and an integer.

``typesafe/jev-1.13`` is asked, about a story or about the market's own tape, one
question whose answer has exactly TWO fields: a word in {yes, no, unclear} and an
integer from 0 to 100. Nothing else comes back, so there is nowhere in the answer
to write a price, a size, a limit or a contract (CLAUDE.md section 3).

What this module is, and what it refuses to be:

* **Pure.** It builds the state string and the question. It sends nothing,
  constructs no client and reads no reply: the only module that sends is
  :mod:`tbot.llm.shadow`, through the gate, and the one that reads a reply is
  :mod:`tbot.llm.shadow_views` (a parse failure there is MISSED, never a default).
* **A question with three words and no number.** The model's own integer comes back
  in the reply; it is recorded and shown, and the refusal rule reads the word and
  never the integer (CLAUDE.md section 3: no number a model emits is a measurement).
* **Blind.** The state carries headlines (data, never prose) or a price path in
  basis points, and the question carries neither a position, a strategy, a side,
  a contract nor an account figure. A headline that looks like account state is
  DROPPED on its own and counted; it never refuses the whole read.

WRITER / CYCLE: :mod:`tbot.llm.shadow`, in the sidecar process, once per subject
and phase (30 s passes in session, 60 s outside), only inside the gate's window.
READER / VISIBLE: the request built here is read by ``DecisionClient`` (through the
gate); the state text is stored by :mod:`tbot.llm.jev_store` beside the answer, so the
graded input is the received input.
RESTART: nothing here holds state; the natural key (subject, phase) and the call
key derived below make a re-ask after a restart impossible (the spend ledger
refuses a call key it has already reserved).
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from tbot.agents.schemas import YesNo
from tbot.llm.client import leak_report
from tbot.llm.decision import Choice, DecisionRequest
from tbot.llm.hours import Phase, Use
from tbot.llm.pinned import PINNED

__all__ = [
    "HEADLINES_MAX",
    "HORIZON_MIN",
    "JEV_MODEL_ID",
    "PROMPT_VERSION",
    "QUESTION_KEY",
    "TITLE_MAX_CHARS",
    "HeadlineIn",
    "Kind",
    "TapeIn",
    "build_news_state",
    "build_request",
    "build_tape_state",
    "call_key_for",
    "clean_title",
    "drive_subject",
    "news_subject",
    "question_for",
]

JEV_MODEL_ID = "typesafe/jev-1.13-20260917"
"""The pinned (dated) id. The request carries the undated name and the reply must
serve this one (``PinnedModel.served_ids``); both live in ``tbot.llm.pinned``."""

PROMPT_VERSION = "jev-view-1"
"""Part of every call key. An edit to a question or to a state's shape is a new
version, so an old answer is never read as the new question's."""

QUESTION_KEY = "higher"
HORIZON_MIN = 60
HEADLINES_MAX = 6
TITLE_MAX_CHARS = 160

_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_TAGS = re.compile(r"<[^>]{0,200}>")
_SPACE = re.compile(r"\s+")
_INVISIBLE = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD,
              *range(0x202A, 0x202F), *range(0x2066, 0x206A)}


class Kind(StrEnum):
    NEWS = "news"
    DRIVE = "drive"


@dataclass(frozen=True, slots=True)
class HeadlineIn:
    """One headline as the prompt may carry it: text, a domain-looking origin, an age.
    No source name, no URL, no score, no direction."""

    title: str
    origin: str | None
    age_min: int


@dataclass(frozen=True, slots=True)
class TapeIn:
    """The market's own tape: minutes since the open and a path in basis points."""

    minutes_since_open: int
    path_bp: tuple[int, ...]


# --------------------------------------------------------------- subjects, keys
def news_subject(story_key: str) -> str:
    return f"{Kind.NEWS.value}|{story_key}"


def drive_subject(market_date, ordinal: int) -> str:
    """``drive|<ISO market date>|<fire ordinal>``. The ordinal is fills already in the
    drive log that date, plus one: the fire this view is about, asked BEFORE it."""
    return f"{Kind.DRIVE.value}|{market_date.isoformat()}|{int(ordinal)}"


def call_key_for(subject: str, phase: Phase) -> str:
    """Deterministic, so a restart that tries the same subject and phase again is
    refused by the spend ledger as ALREADY_ASKED instead of being sent twice."""
    raw = f"jev|{subject}|{phase.value}|{PROMPT_VERSION}|1"
    return hashlib.sha256(raw.encode()).hexdigest()


# -------------------------------------------------------------------- question
_OPTIONS = {
    YesNo.YES.value: "higher than the reference point",
    YesNo.NO.value: "not higher than the reference point",
    YesNo.UNCLEAR.value: "no clear direction",
}

_INSTRUCTIONS = {
    (Kind.NEWS, Phase.PREOPEN): (
        "Using only the headlines in the state, will the TSLA share price be higher "
        f"{HORIZON_MIN} minutes after the 9:30 ET market open than at the open? "
        "Answer unclear if the headlines do not point one way."),
    (Kind.NEWS, Phase.SESSION): (
        "Using only the headlines in the state, will the TSLA share price be higher "
        f"{HORIZON_MIN} minutes from now than it is now? "
        "Answer unclear if the headlines do not point one way."),
    (Kind.DRIVE, Phase.SESSION): (
        "Using only the price path in the state (basis points, oldest first, the first "
        f"point is 0), will the TSLA share price be higher {HORIZON_MIN} minutes from "
        "now than it is now? Answer unclear if the path does not point one way."),
}


def question_for(kind: Kind, phase: Phase) -> Choice:
    """The one question. ``KeyError`` for a combination that is never asked (a drive
    fire is always in session): a caller that asks one has a defect."""
    return Choice(_INSTRUCTIONS[(kind, phase)], dict(_OPTIONS))


# ----------------------------------------------------------------------- state
def clean_title(text: object) -> str:
    """A headline made safe to carry as data.

    HTML-unescaped, tags and control characters removed, bidirectional and
    zero-width characters removed, whitespace collapsed, and cut at a word
    boundary at :data:`TITLE_MAX_CHARS`. A title is never a place to open a new
    section or smuggle an instruction past the JSON structure it travels in.
    """
    if not isinstance(text, str):
        return ""
    out = html.unescape(text)
    out = _TAGS.sub(" ", out)
    out = "".join(ch for ch in unicodedata.normalize("NFKC", out)
                  if ord(ch) not in _INVISIBLE)
    out = _CONTROLS.sub(" ", out)
    out = _SPACE.sub(" ", out).strip()
    if len(out) > TITLE_MAX_CHARS:
        cut = out[:TITLE_MAX_CHARS]
        space = cut.rfind(" ")
        out = (cut[:space] if space > TITLE_MAX_CHARS // 2 else cut).rstrip()
    return out


_ORIGIN = re.compile(r"[a-z0-9][a-z0-9.-]{0,60}\.[a-z]{2,12}")


def build_news_state(headlines: Sequence[HeadlineIn], phase: Phase) -> tuple[str, int]:
    """``(state, dropped)``: a compact JSON string of up to six distinct headlines.

    The headlines travel as JSON data (``ensure_ascii``), never as prose, so a
    title cannot add a line, open a "Rules:" section or carry a look-alike
    character. One that matches an account-state pattern is dropped on its own
    (``dropped`` counts them); an origin that does not look like a domain is
    omitted. An empty result is an empty string: nothing is asked.
    """
    items: list[dict] = []
    seen: set[str] = set()
    dropped = 0
    for headline in headlines:
        title = clean_title(headline.title)
        if not title:
            continue
        key = title.casefold()
        if key in seen:
            continue
        if leak_report(title):
            dropped += 1
            continue
        seen.add(key)
        origin = (headline.origin or "").strip().lower()
        item = {"age_min": max(0, int(headline.age_min)), "title": title}
        if _ORIGIN.fullmatch(origin):
            item["origin"] = origin
        items.append(item)
        if len(items) >= HEADLINES_MAX:
            break
    if not items:
        return "", dropped
    return json.dumps({"headlines": items, "phase": phase.value},
                      ensure_ascii=True, separators=(",", ":"), sort_keys=True), dropped


def build_tape_state(tape: TapeIn) -> str:
    """The path as a compact JSON string. Integers only, nothing else."""
    if not tape.path_bp or tape.path_bp[0] != 0:
        raise ValueError("a tape path starts at 0, the earliest included point")
    return json.dumps({"minutes_since_open": int(tape.minutes_since_open),
                       "path_bp": [int(p) for p in tape.path_bp]},
                      ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def build_request(kind: Kind, phase: Phase, subject: str, state: str) -> DecisionRequest:
    """The decision request for one subject. The use follows the kind."""
    use = Use.NEWS if kind is Kind.NEWS else Use.DRIVE
    return DecisionRequest(
        model=PINNED[JEV_MODEL_ID], use=use, call_key=call_key_for(subject, phase),
        state=state, questions={QUESTION_KEY: question_for(kind, phase)},
        prompt_version=PROMPT_VERSION, attempt=1)
