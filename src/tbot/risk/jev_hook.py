"""The decision hook's reading side: a model can make the bot do LESS, never more.

Rule R19 (``tbot.risk.rules``) asks this module one question about one entry: may
the sidecar's last answer about THIS fire stop it? The answer is a refusal or
"no effect". There is no third outcome, no function in this module raises a
quantity, and the only effect a model's word can ever have on the book is that an
order the code had already approved is not sent (CLAUDE.md section 3).

What it reads, and what it refuses to be:

* **Only the board file.** ``llm_board.json`` in the data directory, written
  atomically by the sidecar (``tbot.llm.jev_board``). No database, no lock between
  processes, no socket, no import of the model layer (a test reads this file's
  imports). The file is opened ``O_NONBLOCK``, must be a regular file and is read
  at most :data:`MAX_BOARD_BYTES`: a named pipe, a hung mount or a runaway file
  is "no view", never a stalled cycle. The loop never waits on a model.
* **A board whose own ``written_at`` is older than five minutes (or than the entry
  max age, if smaller) is NO EFFECT**, however fresh an entry in it looks: the fire
  ordinal in its header is only as current as the sidecar that wrote it.
* **A missing, unreadable, malformed, oversized, wrong-schema, for-another-date or
  stale board is NO EFFECT**, with the reason, and a MISSED row recorded
  (:class:`HookLog`). Never ``no``, never a refusal: absent evidence is not
  evidence against. An entry for ANOTHER subject is the same.
* **The word decides; the integer never does.** An answer's confidence is the
  model's own claim: it is shown and graded, and nothing here compares it with a
  threshold, because that would make a number a model emitted a gate.
* **Lower only.** ``yes`` against a put, ``no`` against a call, is a refusal;
  agreement and ``unclear`` pass untouched. There is no code path that makes an
  entry larger, earlier, cheaper or more likely.
* **A cancel is latched.** The refusal of a fire writes a latch file FIRST (atomic,
  the bot's own file) and only then refuses; while the latch for a market date
  holds, every later entry of that strategy that date is refused, whatever the
  board then says. A refusal followed by a pass-through on a later cycle would be a
  delayed, re-priced entry, which is the opposite of "less" (the drive proposes the
  same fire again every cycle for as long as its move qualifies). If the latch
  cannot be written, nothing is refused and a MISSED row says so.
* **Off by default and host-only.** ``llm_jev_lower_enabled`` is False in
  ``DEFAULTS`` and in ``NEVER_SHARED``: a settings row cannot arm it.
  ``llm_jev_raise_enabled`` is read by nothing: :func:`jev_raise` is a stub that
  raises ``NotImplementedError`` and nothing in ``src`` calls it.

WRITER / CYCLE: the board is written by the sidecar (``tbot.llm.shadow``); the latch
and the hook log are written by THIS process, from the rule, once per refused fire
and once per distinct outcome per five minutes.
READER / VISIBLE: R19 reads the board and the latch; the dashboard's model readout
reads :func:`summary` (board age, sidecar state, today's hook outcomes).
RESTART: the board, the latch and the log are on disk. A restarted bot keeps a
refused fire refused for the rest of the market date; a missing board is no effect.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import stat
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from tbot.market_calendar import ET

__all__ = [
    "BOARD_FILENAME",
    "DEFAULT_MAX_AGE_MIN",
    "HOOK_LOG_FILENAME",
    "LATCH_FILENAME",
    "MAX_BOARD_BYTES",
    "NAMED_STRATEGY",
    "SCHEMA",
    "BoardRead",
    "Decision",
    "Entry",
    "Outcome",
    "decide",
    "direction_of",
    "jev_raise",
    "read_board",
    "summary",
]

log = logging.getLogger(__name__)

BOARD_FILENAME = "llm_board.json"
LATCH_FILENAME = "llm_jev_latch.json"
HOOK_LOG_FILENAME = "llm_hook.jsonl"
SCHEMA = 1
NAMED_STRATEGY = "opening_drive"
"""The one strategy the hook may refuse an entry of. A parity test pins this to the
drive's own constant, because this module may not import it."""

DEFAULT_MAX_AGE_MIN = 20.0
BOARD_HEARTBEAT_MAX_S = 300.0
"""The board's own ``written_at`` must be younger than this (or the entry max age, if
that is smaller). The sidecar rewrites the board on every pass, 30 s in session and
60 s outside, so a board older than five minutes was written by a sidecar that is no
longer running, and the fire ordinal in its header is the last one it saw."""
MAX_BOARD_BYTES = 256 * 1024
MAX_LOG_BYTES = 1_000_000
_THROTTLE_S = 300.0
_ENTRY_FIELDS = ("subject", "phase", "kind", "word", "confidence", "asked_at")
_WORDS = ("yes", "no", "unclear")
_PHASES = ("preopen", "session")
_FUTURE_SLACK_S = 60.0


class Outcome:
    """What the hook concluded for one entry. Strings, so they travel to a log."""

    OFF = "OFF"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    REFUSED = "REFUSED"
    LATCHED = "LATCHED"
    AGREED = "AGREED"
    ABSTAINED = "ABSTAINED"
    MISSED = "MISSED"


@dataclass(frozen=True, slots=True)
class Entry:
    subject: str
    phase: str
    kind: str
    word: str
    confidence: int
    asked_at: dt.datetime


@dataclass(frozen=True, slots=True)
class BoardRead:
    ok: bool
    reason: str = ""
    written_at: dt.datetime | None = None
    state: str = ""
    sidecar_reason: str = ""
    drive_date: str | None = None
    next_ordinal: int | None = None
    entries: tuple[Entry, ...] = ()
    record: dict | None = None
    counts: dict | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    outcome: str
    reason: str = ""
    subject: str | None = None
    word: str | None = None
    confidence: int | None = None
    age_s: float | None = None

    @property
    def refuses(self) -> bool:
        return self.outcome in (Outcome.REFUSED, Outcome.LATCHED)


def jev_raise(*_args, **_kwargs):
    """NOT IMPLEMENTED, on purpose. A model may make the bot do less, never more.

    ``llm_jev_raise_enabled`` exists as a switch so the operator's decision is
    visible and so a future change has one named place to start; it is read by no
    code. ``tests/test_jev_hook.py`` fails the build if anything in ``src`` calls
    this function.
    """
    raise NotImplementedError("a model view may lower an entry's chance, never raise it")


# ------------------------------------------------------------------- the board
def _bad(reason: str) -> BoardRead:
    return BoardRead(False, reason)


def _aware(text: object) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _read_small_file(path: Path, limit: int) -> tuple[bytes | None, str]:
    """The bytes of a regular file of at most ``limit`` bytes, without ever blocking.

    ``O_NONBLOCK`` so opening a named pipe with no writer returns at once; the open
    file is then checked to be a regular file before a byte is read.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return None, "board missing"
    except OSError as exc:
        return None, f"board unreadable ({type(exc).__name__})"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None, "board is not a regular file"
        if info.st_size > limit:
            return None, f"board larger than {limit} bytes"
        data = b""
        while len(data) <= limit:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
        if len(data) > limit:
            return None, f"board larger than {limit} bytes"
        return data, ""
    except OSError as exc:
        return None, f"board unreadable ({type(exc).__name__})"
    finally:
        os.close(fd)


def read_board(path: Path) -> BoardRead:
    """Parse the board strictly. Never raises, never waits, never trusts a partial
    file: anything that is not exactly the documented shape is ``ok=False``."""
    data, why = _read_small_file(Path(path), MAX_BOARD_BYTES)
    if data is None:
        return _bad(why)
    try:
        doc = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return _bad("board is not valid JSON")
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return _bad("board schema is not the one this reader knows")
    written = _aware(doc.get("written_at"))
    if written is None:
        return _bad("board has no timezone-aware written_at")
    drive = doc.get("drive")
    drive_date: str | None = None
    next_ordinal: int | None = None
    if drive is not None:
        if (not isinstance(drive, dict) or not isinstance(drive.get("market_date"), str)
                or isinstance(drive.get("next_ordinal"), bool)
                or not isinstance(drive.get("next_ordinal"), int)
                or drive["next_ordinal"] < 1):
            return _bad("board drive header is malformed")
        drive_date, next_ordinal = drive["market_date"], drive["next_ordinal"]
    raw_entries = doc.get("entries")
    if not isinstance(raw_entries, list):
        return _bad("board entries is not a list")
    entries: list[Entry] = []
    for raw in raw_entries:
        if not isinstance(raw, dict) or set(raw) != set(_ENTRY_FIELDS):
            return _bad("an entry does not have exactly the documented fields")
        asked = _aware(raw["asked_at"])
        conf = raw["confidence"]
        if (asked is None or raw["word"] not in _WORDS or raw["phase"] not in _PHASES
                or not isinstance(raw["subject"], str) or not isinstance(raw["kind"], str)
                or isinstance(conf, bool) or not isinstance(conf, int) or not 0 <= conf <= 100):
            return _bad("an entry is malformed")
        entries.append(Entry(raw["subject"], raw["phase"], raw["kind"], raw["word"], conf, asked))
    state = doc.get("state")
    reason = doc.get("reason")
    record = doc.get("record")
    counts = doc.get("counts")
    return BoardRead(True, "", written, str(state) if isinstance(state, str) else "",
                     str(reason) if isinstance(reason, str) else "", drive_date, next_ordinal,
                     tuple(entries), record if isinstance(record, dict) else None,
                     counts if isinstance(counts, dict) else None)


# ----------------------------------------------------------------- the intent
def direction_of(rights: list[str]) -> str | None:
    """``up`` for calls, ``down`` for puts, ``None`` when the legs disagree or are
    not recognisable. ``rights`` are the BUY legs' option rights."""
    cleaned = {str(r).strip().upper()[:1] for r in rights}
    if cleaned == {"C"}:
        return "up"
    if cleaned == {"P"}:
        return "down"
    return None


def _max_age_min(config: Mapping) -> float:
    raw = config.get("llm_jev_board_max_age_min", DEFAULT_MAX_AGE_MIN)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw != raw:
        return DEFAULT_MAX_AGE_MIN
    return float(raw) if 1.0 <= float(raw) <= 120.0 else DEFAULT_MAX_AGE_MIN


# ------------------------------------------------------------------- the files
def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _latch_for(path: Path, day: str) -> dict | None:
    data, _ = _read_small_file(path, MAX_BOARD_BYTES)
    if data is None:
        return None
    try:
        doc = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None
    row = doc.get(day) if isinstance(doc, dict) else None
    return row if isinstance(row, dict) else None


def _write_latch(path: Path, day: str, row: dict) -> bool:
    """Persist the refusal. ``False`` if it could not be, in which case the caller
    refuses nothing: a refusal that a later cycle could undo is not a cancel."""
    try:
        data, _ = _read_small_file(path, MAX_BOARD_BYTES)
        doc: dict = {}
        if data is not None:
            loaded = json.loads(data)
            if isinstance(loaded, dict):
                doc = loaded
        # Keep the file small: only the last week's dates matter.
        for old in sorted(doc)[:-6]:
            doc.pop(old, None)
        doc[day] = row
        _write_atomic(path, json.dumps(doc, sort_keys=True, indent=1) + "\n")
        return True
    except (OSError, ValueError):
        log.error("the Jev latch could not be written; the refusal is not applied",
                  exc_info=True)
        return False


class HookLog:
    """An append-only record of what the hook concluded, one JSON line each.

    Written by the trading process, from the rule, with one ``os.write`` on an
    ``O_APPEND`` descriptor: no lock, no database, and a line is never torn. A
    line is written at most once per distinct (date, subject, outcome, reason) per
    five minutes, so the same stale board does not write one every minute.
    """

    def __init__(self) -> None:
        self._last: dict[tuple, float] = {}
        self.dropped = 0

    def append(self, path: Path, row: dict, *, now_mono: float) -> bool:
        key = (row.get("market_date"), row.get("subject"), row.get("outcome"), row.get("reason"))
        previous = self._last.get(key)
        if previous is not None and now_mono - previous < _THROTTLE_S:
            return False
        try:
            if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
                self.dropped += 1
                return False
            line = (json.dumps(row, ensure_ascii=True, sort_keys=True) + "\n").encode()
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NONBLOCK, 0o600)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
        except OSError:
            self.dropped += 1
            return False
        self._last[key] = now_mono
        return True


_LOG = HookLog()


def _record(data_dir: Path, now: dt.datetime, strategy: str, d: Decision,
            day: str | None) -> None:
    if d.outcome in (Outcome.OFF, Outcome.NOT_APPLICABLE):
        return
    row = {"at": now.isoformat(timespec="seconds"), "market_date": day,
           "strategy": strategy, "subject": d.subject, "outcome": d.outcome,
           "reason": d.reason[:160], "word": d.word, "confidence": d.confidence,
           "age_s": None if d.age_s is None else round(d.age_s)}
    _LOG.append(data_dir / HOOK_LOG_FILENAME, row, now_mono=time.monotonic())


# ------------------------------------------------------------------- the rule
def decide(*, config: Mapping, strategy: str | None, is_exit: bool,
           rights: list[str], now: dt.datetime, market_day: dt.date) -> Decision:
    """The hook's whole decision for one candidate entry. Never raises, never waits.

    ``rights`` are the option rights of the order's BUY legs. ``market_day`` is the
    market's Eastern date (never the UTC date). The returned :class:`Decision`
    refuses only when :attr:`Decision.refuses` is true.
    """
    try:
        if config.get("llm_jev_lower_enabled") is not True:
            return Decision(Outcome.OFF, "llm_jev_lower_enabled is off")
        if strategy != NAMED_STRATEGY or is_exit:
            return Decision(Outcome.NOT_APPLICABLE, "not an entry of the named strategy")
        day = market_day.isoformat()
        data_dir_raw = config.get("data_dir")
        if not data_dir_raw:
            return Decision(Outcome.MISSED, "no data directory is configured")
        data_dir = Path(str(data_dir_raw)).expanduser()
        result = _decide(data_dir, config, rights, now, market_day, day)
        try:
            _record(data_dir, now, strategy, result, day)
        except Exception:                               # a record never stops a decision
            log.debug("hook row not recorded", exc_info=True)
        return result
    except Exception as exc:
        # The risk engine's rules are not wrapped in a try, and a rule that raised
        # would take the candidate (and the cycle's error list) with it. Whatever
        # went wrong here, the answer is "no effect", and it is said.
        log.error("the Jev hook failed; no effect (%s)", type(exc).__name__, exc_info=True)
        return Decision(Outcome.MISSED, f"the hook failed ({type(exc).__name__}); no effect")


def _decide(data_dir: Path, config: Mapping, rights: list[str], now: dt.datetime,
            market_day: dt.date, day: str) -> Decision:
    if not isinstance(now, dt.datetime) or now.tzinfo is None:
        return Decision(Outcome.MISSED, "the clock stamp is not timezone-aware")
    latch = _latch_for(data_dir / LATCH_FILENAME, day)
    if latch is not None:
        return Decision(
            Outcome.LATCHED, f"refused at {latch.get('refused_at', '?')} on "
            f"{latch.get('subject', 'this fire')}; a refused fire is not re-entered",
            subject=latch.get("subject") if isinstance(latch.get("subject"), str) else None,
            word=latch.get("word") if isinstance(latch.get("word"), str) else None)
    direction = direction_of(rights)
    if direction is None:
        return Decision(Outcome.MISSED, "the entry's direction is not recognisable")
    board = read_board(data_dir / BOARD_FILENAME)
    if not board.ok:
        return Decision(Outcome.MISSED, board.reason)
    # The header names the NEXT fire. Its ordinal is only as current as the sidecar
    # that wrote it: if the sidecar died after a fill, the header still says the fire
    # that has already happened, and an old answer about that fire would be read as
    # an answer about this one. An entry's own age cannot show it (the entry is
    # about the old fire), so the board's own stamp is checked as well, whatever
    # `llm_jev_board_max_age_min` is raised to.
    written_age_s = (now - board.written_at).total_seconds() if board.written_at else None
    heartbeat_s = min(_max_age_min(config) * 60.0, BOARD_HEARTBEAT_MAX_S)
    if written_age_s is None or written_age_s < -_FUTURE_SLACK_S:
        return Decision(Outcome.MISSED, "the board's own stamp is not usable (in the future "
                        "of this clock or absent), so its header cannot be trusted",
                        age_s=written_age_s)
    if written_age_s > heartbeat_s:
        return Decision(Outcome.MISSED,
                        "the board has not been rewritten within its heartbeat limit, so the "
                        "sidecar may be dead and its header's fire ordinal is not trusted",
                        age_s=written_age_s)
    if board.drive_date != day or board.next_ordinal is None:
        return Decision(Outcome.MISSED, "the board's drive header is not for this market date")
    subject = f"drive|{day}|{board.next_ordinal}"
    entry = next((e for e in board.entries if e.subject == subject and e.phase == "session"),
                 None)
    if entry is None:
        return Decision(Outcome.MISSED, f"no board entry for {subject}", subject=subject)
    age_s = (now - entry.asked_at).total_seconds()
    if age_s < -_FUTURE_SLACK_S:
        return Decision(Outcome.MISSED, "the entry was asked in the future of this clock",
                        subject=subject, word=entry.word, confidence=entry.confidence,
                        age_s=age_s)
    max_age_s = _max_age_min(config) * 60.0
    if age_s > max_age_s:
        return Decision(Outcome.MISSED,
                        f"the entry is {age_s / 60:.0f} min old, over the {max_age_s / 60:.0f} "
                        "min limit", subject=subject, word=entry.word,
                        confidence=entry.confidence, age_s=age_s)
    if entry.word == "unclear":
        return Decision(Outcome.ABSTAINED, "the model said unclear", subject=subject,
                        word=entry.word, confidence=entry.confidence, age_s=age_s)
    contradicts = (entry.word == "no" and direction == "up") or (
        entry.word == "yes" and direction == "down")
    if not contradicts:
        return Decision(Outcome.AGREED, "the model agrees with the entry's side",
                        subject=subject, word=entry.word, confidence=entry.confidence,
                        age_s=age_s)
    row = {"subject": subject, "word": entry.word, "confidence": entry.confidence,
           "refused_at": now.isoformat(timespec="seconds"), "direction": direction}
    if not _write_latch(data_dir / LATCH_FILENAME, day, row):
        return Decision(Outcome.MISSED, "the latch could not be written, so nothing was "
                        "refused", subject=subject, word=entry.word,
                        confidence=entry.confidence, age_s=age_s)
    return Decision(
        Outcome.REFUSED,
        f"Jev answered {entry.word} (its own confidence {entry.confidence}) about "
        f"{subject} {age_s / 60:.0f} min ago, against this {direction} entry; the fire "
        "is latched for the market date", subject=subject, word=entry.word,
        confidence=entry.confidence, age_s=age_s)


# --------------------------------------------------------------- the readout
def summary(data_dir: str | Path | None, now: dt.datetime) -> dict:
    """What the dashboard's model readout shows. Never raises; absent is absent."""
    if not data_dir:
        return {"available": False, "note": "no data directory is configured"}
    base = Path(str(data_dir)).expanduser()
    board = read_board(base / BOARD_FILENAME)
    today_et = now.astimezone(ET).date()
    out: dict = {"available": board.ok, "board_ok": board.ok, "note": board.reason}
    if board.ok and board.written_at is not None:
        out.update({
            "state": board.state, "sidecar_reason": board.sidecar_reason,
            "written_at": board.written_at.isoformat(timespec="seconds"),
            "board_age_s": max(0, round((now - board.written_at).total_seconds())),
            "entries": len(board.entries),
            "record": board.record, "counts": board.counts,
            "answered_today": sum(1 for e in board.entries
                                  if e.asked_at.astimezone(ET).date() == today_et),
        })
    counts: dict[str, int] = {}
    # The appender stops a little past MAX_LOG_BYTES (it checks before a line), so the
    # reader's own cap is twice that: a log at its limit is still read, not dropped.
    data, _ = _read_small_file(base / HOOK_LOG_FILENAME, MAX_LOG_BYTES * 2)
    if data is not None:
        today = today_et.isoformat()
        for raw in data.decode("utf-8", "replace").splitlines():
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("market_date") == today:
                key = str(row.get("outcome"))
                counts[key] = counts.get(key, 0) + 1
    out["hook_today"] = counts
    latch = _latch_for(base / LATCH_FILENAME, today_et.isoformat())
    out["latched_today"] = latch is not None
    return out
