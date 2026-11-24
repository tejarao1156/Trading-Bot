"""The previous session's closing price, for the header chip (F15, 24 Nov 2026). Display only.

THE MISTAKE. The header chip said ``drive up +3.61%``. "Up" reads as a market direction or a signal to buy calls. It meant
only this: TSLA's last closed bar is above TODAY's 09:30 open by 3.61%. By design the drive measures from the official open
and never from the previous close (``opening_drive.py``: "The overnight gap is already in the price at 09:30"), so after a
gap the chip stayed "up" all day, even when the stock was flat or falling since the open, and it said nothing of the gap.
On 23 Nov 2026 the reading was "up" on 230 of 230 recorded cycles while TSLA stood +8.4% above Friday's close at the open
and +12% a minute-bar later. The chip now says "above today's open +3.61% · vs previous close +12.30%".

**Where the previous close comes from, and why not from anywhere else (the brief's table).** From the stored final
1-minute TSLA bars of the previous session (``<data_dir>/bars/webull-<date>.jsonl``): the last bar before the close. It is
known from about 16:00:22 ET of that session and never revised after ``final``. It is the SAME source as the drive's own
``last`` (Webull real time, one tier). The prior close of the pre-market call is a provider's own number
(``quote.prior_close_source``); the book's ``spot`` differs from the last print. "Never mix sources inside one snapshot"
(CLAUDE.md section 2): neither is used.

**The source check.** The reading does not say which series its ``last`` came from. So the open of TODAY's 09:30 final bar in
the stored file is compared with the reading's ``session_open``. Within one cent: the numerator and the stored bars are the
same series, and the previous close from the same files is on the same scale. Otherwise, or while today's 09:30 bar is not
final yet (it becomes final about a minute and a half after the open): unknown, with the reason in words. A data test, not a
promise.

**Unknown is not zero.** Every failure gives ``value=None`` and a ``why``; nothing is invented, nothing is clipped. The path
comes from ``config["data_dir"]`` ONLY: with none the answer is unknown and no file is opened (the DATA-DIR rule of CLAUDE.md
"Working practice"; the answer never falls back to the real home folder).

**Why a reader of its own.** ``tbot.research.eod_review.load_final_bars`` does this, but no module under ``tbot.web`` may
import the review (``tests/test_eod_review_cannot_reach_the_live_desk.py``: a parquet read takes seconds and the dashboard is
read-only). ``tbot.research.big_moves.load_final_closes`` is the same pattern, kept apart for the same reason, and returns
closes only; this module also needs the 09:30 open. ``tests/test_the_drive_chip_said_up.py`` runs this reader and the
review's on one file, and a guard fails the build if this module imports the review.

Never raises. No order, no setting, no write: it opens one file for reading, twice a session date at most.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, Session, session_for

SYMBOL = "TSLA"
INTERVAL = "1m"
LOOKBACK_DAYS = 14
"""How far back the previous session is looked for (a holiday week). The same bound the flip study's own previous-close reader uses (a shadow tool; the bot does not name it)."""
OPEN_MATCH_TOLERANCE = 0.01
"""The reading's open and the stored 09:30 bar's open must agree within one cent, or they are not the same series."""
FAILURE_CACHE_S = 60.0
"""A failed answer is kept this long (a late file is then picked up); a good answer is kept for the session date."""
_CACHE_MAX = 16

__all__ = ["FAILURE_CACHE_S", "LOOKBACK_DAYS", "OPEN_MATCH_TOLERANCE", "PriorClose", "drive_prior_close_fields",
           "prior_session_close"]


@dataclass(frozen=True, slots=True)
class PriorClose:
    """The previous session's close, or why it is not known. ``value`` and ``why`` are never both set."""

    value: float | None
    label: str | None = None
    why: str | None = None


@dataclass(frozen=True, slots=True)
class _Bar:
    ts: dt.datetime
    o: float
    c: float


class _MixedSources(ValueError):
    """The bar file holds more than one source or delay tier; one snapshot never mixes them."""


def _aware(text: object) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        value = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return value if value.tzinfo is not None else None


def _read_final_bars(path: Path, session: Session) -> list[_Bar]:
    """The final 1-minute TSLA bars of ``session`` in ``path``, oldest first. The rule of
    ``eod_review.load_final_bars``: a bar is used only when a ``final`` line names the ``content_hash`` of one of its
    ``version`` lines (the LAST final for a bar time wins), only one source and delay tier is allowed, and a missing
    file is an empty list, never zero bars. Raises :class:`_MixedSources`. A torn line is skipped, never guessed at."""
    versions: dict[tuple[str, str], dict[str, Any]] = {}
    finals: dict[str, str] = {}
    tiers: set[tuple[Any, Any]] = set()
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("symbol") != SYMBOL or rec.get("interval") != INTERVAL:
                    continue
                kind, bar_ts = rec.get("kind"), rec.get("bar_ts")
                if not isinstance(bar_ts, str):
                    continue
                if kind == "version":
                    versions[(bar_ts, str(rec.get("content_hash")))] = rec
                    tiers.add((rec.get("source"), rec.get("delay_minutes")))
                elif kind == "final":
                    finals[bar_ts] = str(rec.get("content_hash"))
                    tiers.add((rec.get("source"), rec.get("delay_minutes")))
    except OSError:
        return []
    if len(tiers) > 1:
        raise _MixedSources(f"more than one source or delay tier {sorted(map(str, tiers))}")
    out: list[_Bar] = []
    for bar_ts, digest in finals.items():
        rec = versions.get((bar_ts, digest))
        when = _aware(bar_ts)
        if rec is None or when is None or not (session.open <= when < session.close):
            continue
        try:
            o, c = float(rec["o"]), float(rec["c"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(o) and math.isfinite(c) and o > 0 and c > 0:
            out.append(_Bar(when, o, c))
    out.sort(key=lambda b: b.ts)
    return out


def _previous_session(today: dt.date) -> Session | None:
    """The trading session before ``today``, from the exchange calendar (never "yesterday")."""
    day = today
    for _ in range(LOOKBACK_DAYS):
        day -= dt.timedelta(days=1)
        found = session_for(day)
        if found is not None:
            return found
    return None


def _words_day(day: dt.date) -> str:
    return day.strftime("%a %d %b")


def _unknown(why: str) -> PriorClose:
    return PriorClose(None, None, why)


def _compute(data_dir: str, today: dt.date, session_open: float) -> PriorClose:
    this = session_for(today)
    if this is None:
        return _unknown(f"{_words_day(today)} is not a trading session")
    previous = _previous_session(today)
    if previous is None:
        return _unknown("no earlier trading session within 14 days")
    folder = Path(data_dir).expanduser() / "bars"
    try:
        now_bars = _read_final_bars(folder / f"webull-{today.isoformat()}.jsonl", this)
        before = _read_final_bars(folder / f"webull-{previous.date.isoformat()}.jsonl", previous)
    except _MixedSources as exc:
        return _unknown(f"the stored bars mix sources ({exc}); one snapshot never does")
    opening = next((b for b in now_bars if b.ts.astimezone(ET) == this.open.astimezone(ET)), None)
    if opening is None:
        return _unknown(f"today's {this.open.astimezone(ET):%H:%M} bar is not stored as final yet, so the "
                        f"series of the open cannot be checked")
    if abs(opening.o - session_open) > OPEN_MATCH_TOLERANCE:
        return _unknown(f"the drive's open (${session_open:.2f}) is not the stored bar's open (${opening.o:.2f}): "
                        f"another source, so the stored previous close is not on the same scale")
    if not before:
        return _unknown(f"no final 1-minute bars stored for {_words_day(previous.date)}")
    last = before[-1]
    expected = (previous.close - dt.timedelta(minutes=1)).astimezone(ET)
    if last.ts.astimezone(ET) != expected:
        return _unknown(f"the stored bars of {_words_day(previous.date)} end at {last.ts.astimezone(ET):%H:%M} ET, "
                        f"not at the close ({expected:%H:%M})")
    return PriorClose(last.c, f"last 1-minute bar of {_words_day(previous.date)}, {expected:%H:%M} ET", None)


_LOCK = threading.Lock()
_CACHE: dict[tuple[str, str, float], tuple[float | None, PriorClose]] = {}


def prior_session_close(data_dir: object, today: dt.date, session_open: float, *,
                        clock: Callable[[], float] = time.monotonic) -> PriorClose:
    """The previous session's close for ``today`` (an Eastern market date), or why it is unknown. Never raises.

    One read of two small files a session date: a good answer is kept for the date, a failed one for
    :data:`FAILURE_CACHE_S` (so a late file is picked up, and a missing one is not read at every poll). The read happens
    under the lock, so concurrent polls make one read, not several."""
    if not isinstance(data_dir, str | Path) or not str(data_dir).strip():
        return _unknown("no data folder is configured")
    key = (str(data_dir), today.isoformat(), round(float(session_open), 4))
    try:
        with _LOCK:
            now = clock()
            hit = _CACHE.get(key)
            if hit is not None and (hit[0] is None or now < hit[0]):
                return hit[1]
            answer = _compute(str(data_dir), today, float(session_open))
            if len(_CACHE) >= _CACHE_MAX:
                _CACHE.clear()
            _CACHE[key] = (None if answer.value is not None else now + FAILURE_CACHE_S, answer)
            return answer
    except Exception:                      # a panel never raises; unknown is not zero
        return _unknown("the stored bars could not be read")


def _positive(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def drive_prior_close_fields(data_dir: object, at: object, session_open: object, last: object) -> dict[str, Any]:
    """The four additive keys of ``GET /api/opening_drive`` (F15): ``prior_close``, ``prior_close_label``,
    ``vs_prior_close`` (a fraction: ``last / prior_close - 1``) and ``prior_close_why`` (the reason, when ``prior_close`` is
    null). The page draws them as served and divides nothing. The date is the Eastern date of the reading's own aware
    time (a late-evening reading is still its own session's); a naive time is an error, not a guess. Never raises."""
    fields: dict[str, Any] = {"prior_close": None, "prior_close_label": None, "vs_prior_close": None,
                              "prior_close_why": None}
    try:
        if not isinstance(at, dt.datetime) or at.tzinfo is None:
            fields["prior_close_why"] = "the reading has no timezone-aware time"
            return fields
        opened = _positive(session_open)
        if opened is None:
            fields["prior_close_why"] = "the reading holds no opening price"
            return fields
        answer = prior_session_close(data_dir, market_date(at), opened)
        if answer.value is None:
            fields["prior_close_why"] = answer.why or "unknown"
            return fields
        fields["prior_close"], fields["prior_close_label"] = answer.value, answer.label
        price = _positive(last)
        if price is None:
            fields["prior_close_why"] = "the reading holds no last price"
        else:
            fields["vs_prior_close"] = price / answer.value - 1.0
    except Exception:
        fields["prior_close_why"] = "the previous close could not be worked out"
    return fields
