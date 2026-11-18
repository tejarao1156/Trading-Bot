"""The frame the pre-registration draws from: exchange sessions, the tape, the volatility
(LEARNING-LOOP T2.3, 18 Nov 2026).

Reads the cached Nasdaq tape (``ohlcv-1m``, the files the vendor client left in the data cache),
the exchange calendar and the lists of held and studied sessions. It writes nothing, buys nothing,
calls no vendor and opens no connection: ``tbot.research.opra_cache`` reads the cache and imports
nothing that can spend (``test_the_loader_cannot_reach_databento``).

**A session's close** is the last regular-session 1-minute print, taken in the exchange's own time:
a print at 18:30 Eastern is 23:30 UTC and one at 20:30 Eastern is 01:30 UTC of the next date, and
neither is the close of any session. A session whose last print is more than 5 minutes before the
exchange close (it is 13:00 on an early-close day) has no close. Two tape files that print the same
last minute at different prices leave the session with no close: nothing is mixed.

**A session's volatility** is that of the 20 sessions BEFORE it (``prereg.RV_DEFINITION``): its own
return is not in its own cell. A session whose 21 prior closes are not all there, or whose window
holds a one-day return over 45% (an unadjusted split would read as huge volatility, the 21-session
mistake the research ledger recorded for two TSLA split nights), has no reading and is counted by
name.

**What is not drawn**: the two days with header-only definition files (T2.1), the 59 consecutive
seen sessions, every session with bought quotes or recorded book bars on this machine (held), and
every session a study already used (studied, from a list the caller supplies; an unread list is
empty, said so).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import math
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, Session, session_for
from tbot.research import opra_cache
from tbot.shadow_learning.rules.research import prereg

__all__ = [
    "HELD_BARS", "HELD_QUOTES", "LAST_PRINT_WITHIN", "TSLA_TAPE_FINGERPRINTS", "FrameError",
    "TapeCloses", "build_frame", "exclusions", "held_sessions", "load_frame", "read_date_list",
    "read_studied", "read_tape_closes", "recent_block_sessions",
]

HELD_QUOTES = "held: bought option quotes on disk"
HELD_BARS = "held: recorded book bars on disk"
TSLA_TAPE_FINGERPRINTS = {
    "a929db2dd93cec593d157db580f32cf9": "XNAS.ITCH ohlcv-1m TSLA 2018-09-01 to 2024-09-17",
    "261cf2c7710d171152a62b72759596be": "XNAS.ITCH ohlcv-1m TSLA 2024-09-17 to 2026-09-17",
}
"""The tape files read as TSLA's, by the request fingerprint in their cache name
(``timeseries.get_range.<fingerprint>.bin``). The files have no symbol column, and the vendor's
instrument id is assigned afresh each day in the older file, so the symbol cannot be read from them.
These two fingerprints are the two requests the vendor ledger (``databento_spend``, read from the
backup of 19 Oct 2026) records with ``symbols = TSLA``; the same ledger records SPY and QQQ ohlcv-1m
requests too, so a file of the same schema from another symbol is refused here, not merged into
TSLA's closes."""
LAST_PRINT_WITHIN = dt.timedelta(minutes=5)
"""A session has a close only if its last print is this near the exchange close."""
LOOKBACK_DAYS = 60
"""Calendar days of tape read before a window's first session: 21 sessions need about 30."""
_BAR_FILE = re.compile(r"^webull-(\d{4}-\d{2}-\d{2})\.jsonl$")
_HASH_CHUNK = 1 << 20


class FrameError(RuntimeError):
    """The frame cannot be built: no tape, an unreadable list. Never guessed around."""


@dataclass(frozen=True)
class TapeCloses:
    """Session closes read from the tape: ``closes`` by session date, the dates two files disagree
    on, and a record of the files read (name, size, digest and span; never a path)."""

    closes: dict[dt.date, float]
    conflicts: frozenset[dt.date]
    source: tuple[dict[str, Any], ...]


def _sessions(first: dt.date, last: dt.date) -> list[dt.date]:
    out, day = [], first
    while day <= last:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_HASH_CHUNK):
            sha.update(chunk)
    return sha.hexdigest()


def _file_last_prints(path: Path, first: dt.date, last: dt.date,
                      memo: dict[dt.date, Session | None]) -> dict[dt.date, tuple[dt.datetime, float]]:
    """For each session in ``first`` .. ``last`` the last regular-session print of one file."""
    out: dict[dt.date, tuple[dt.datetime, float]] = {}
    ids: dict[dt.date, int] = {}
    for bar in opra_cache.iter_underlying_bars(path):
        utc_day = bar.minute_open.date()
        if ids.setdefault(utc_day, bar.instrument_id) != bar.instrument_id:
            raise FrameError(
                f"the tape file {path.name} holds two instrument ids on {utc_day.isoformat()} "
                f"({ids[utc_day]} and {bar.instrument_id}): two symbols are mixed in one file")
        if bar.close is None:
            continue
        if utc_day < first or utc_day - dt.timedelta(days=1) > last:
            continue                       # the Eastern date is the UTC date or the day before
        day = bar.minute_open.astimezone(ET).date()
        if day < first or day > last:
            continue
        if day not in memo:
            memo[day] = session_for(day)
        session = memo[day]
        if session is None or not (session.open <= bar.minute_open < session.close):
            continue
        have = out.get(day)
        if have is None or bar.minute_open > have[0]:
            out[day] = (bar.minute_open, bar.close)
    return out


_TAPE_NAME = re.compile(r"^timeseries\.get_range\.(?P<fp>[0-9a-f]{32})\.bin(\.gz)?$")


def read_tape_closes(cache_dir: str | Path, *, first: dt.date, last: dt.date,
                     accepted: Mapping[str, str] = TSLA_TAPE_FINGERPRINTS) -> TapeCloses:
    """Session closes from every ``ohlcv-1m`` file in ``cache_dir``, from 60 days before ``first``
    to ``last``. Raises :class:`FrameError` when the folder holds no such file, or a file whose
    request fingerprint is not in ``accepted`` (by default the two TSLA files): a file of another
    symbol, which looks the same, is never merged into the closes."""
    root = Path(cache_dir)
    if not root.is_dir():
        raise FrameError(f"the tape cache {root.name!r} is not a folder")
    slices = opra_cache.underlying_slices(root)
    if not slices:
        raise FrameError(f"no ohlcv-1m tape file in {root.name}")
    for item in slices:
        match = _TAPE_NAME.match(item.path.name)
        if match is None or match["fp"] not in accepted:
            raise FrameError(
                f"the tape file {item.path.name} is not known to be TSLA's: the symbol is not in "
                "the file, only in the vendor ledger's record of the request (databento_spend, "
                "symbols = TSLA). Add its fingerprint to TSLA_TAPE_FINGERPRINTS only after "
                "reading it there")
    start = first - dt.timedelta(days=LOOKBACK_DAYS)
    memo: dict[dt.date, Session | None] = {}
    per_file: list[dict[dt.date, tuple[dt.datetime, float]]] = []
    source: list[dict[str, Any]] = []
    for item in slices:
        per_file.append(_file_last_prints(item.path, start, last, memo))
        source.append({"name": item.path.name, "bytes": item.stored_bytes,
                       "sha256": _digest(item.path), "first": item.first_ts.isoformat(),
                       "last": item.last_ts.isoformat()})
    closes: dict[dt.date, float] = {}
    conflicts: set[dt.date] = set()
    for day in sorted({d for found in per_file for d in found}):
        prints = [found[day] for found in per_file if day in found]
        latest = max(minute for minute, _ in prints)
        at_latest = {price for minute, price in prints if minute == latest}
        if max(at_latest) - min(at_latest) > 1e-9:
            conflicts.add(day)
            continue
        session = memo[day]
        assert session is not None
        if session.close - latest > LAST_PRINT_WITHIN:
            continue
        closes[day] = next(iter(at_latest))
    return TapeCloses(closes=closes, conflicts=frozenset(conflicts), source=tuple(source))


def _volatility(order: list[dt.date], index: int, closes: Mapping[dt.date, float]
                ) -> tuple[float | None, str | None]:
    """``(rv20, None)`` or ``(None, reason)`` for the session at ``order[index]``."""
    need = prereg.RV_WINDOW + 1
    if index < need:
        return None, prereg.NO_VOLATILITY
    window = [close for close in (closes.get(day) for day in order[index - need:index])
              if close is not None and close > 0.0]
    if len(window) != need:
        return None, prereg.NO_VOLATILITY
    returns = [math.log(b / a) for a, b in itertools.pairwise(window)]
    if any(abs(r) > prereg.SPLIT_SUSPECT for r in returns):
        return None, prereg.SUSPECT_RETURN
    return round(math.sqrt(252.0 * sum(r * r for r in returns) / len(returns)),
                 prereg.RV_DECIMALS), None


def build_frame(tape: TapeCloses, *, first: dt.date, last: dt.date,
                exclusions: Mapping[dt.date, str]) -> list[prereg.FrameSession]:
    """Every exchange session of ``first`` .. ``last`` as a frame session: its prior-20-session
    volatility (or the reason it has none) and, when it is not to be drawn, why."""
    order = _sessions(first - dt.timedelta(days=LOOKBACK_DAYS), last)
    out: list[prereg.FrameSession] = []
    for index, day in enumerate(order):
        if day < first:
            continue
        rv, reason = _volatility(order, index, tape.closes)
        out.append(prereg.FrameSession(day, rv, exclusions.get(day) or reason))
    return out


def exclusions(held: Mapping[dt.date, str], studied: Mapping[dt.date, str]) -> dict[dt.date, str]:
    """The sessions not to be drawn and why. A session named more than once keeps the first reason
    in this order: unusable, seen data, held, studied."""
    out: dict[dt.date, str] = dict(prereg.KNOWN_UNUSABLE)
    for day in _sessions(prereg.SEEN_FIRST, prereg.SEEN_LAST):
        out.setdefault(day, prereg.SEEN_REASON)
    for source in (held, studied):
        for day, why in source.items():
            out.setdefault(day, why)
    return out


def held_sessions(cache_dir: str | Path, data_dir: str | Path) -> dict[dt.date, str]:
    """Sessions whose option quotes are on disk (the bought OPRA files) or whose book bars were
    recorded. Read only. Bought quotes keep their reason where a session is both.

    A bought file that spans several sessions (the cache holds week-long pulls) holds every exchange
    session between its first and its last row: ``opra_cache.opra_sessions`` refuses such a file
    rather than file it under one day, and a session it names is not to be drawn."""
    held: dict[dt.date, str] = {}
    try:
        slices = opra_cache.discover(cache_dir)
    except OSError as exc:
        raise FrameError(f"the bought-quote cache cannot be read: {exc}") from exc
    for item in slices:
        if item.schema != "cbbo-1m":
            continue
        for day in _sessions(item.session_date, market_date(item.last_ts)):
            held[day] = HELD_QUOTES
    bars = Path(data_dir) / "bars"
    if bars.is_dir():
        for path in bars.iterdir():
            match = _BAR_FILE.match(path.name)
            if match is not None:
                held.setdefault(dt.date.fromisoformat(match.group(1)), HELD_BARS)
    return held


def _dated_lines(file: Path, label: str) -> list[tuple[dt.date, str]]:
    """``(date, rest of the line)`` for each ``YYYY-MM-DD [text]`` line of a file; blank lines and
    ``#`` comments are skipped."""
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as exc:
        raise FrameError(f"{label} {file.name} cannot be read: {exc}") from exc
    out: list[tuple[dt.date, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        token, _, rest = line.partition(" ")
        try:
            day = dt.date.fromisoformat(token)
        except ValueError as exc:
            raise FrameError(f"{file.name} line {number}: {token!r} is not a date "
                             "(YYYY-MM-DD)") from exc
        out.append((day, rest.strip()))
    return out


def read_studied(path: str | Path | None) -> dict[dt.date, str]:
    """Sessions a study already used, from a text file of ``YYYY-MM-DD [reason]`` lines (blank
    lines and ``#`` comments allowed). ``None`` is an empty list: the caller says so."""
    if path is None:
        return {}
    file = Path(path)
    out: dict[dt.date, str] = {}
    for day, rest in _dated_lines(file, "the studied-sessions list"):
        out.setdefault(day, f"studied: {rest}" if rest else f"studied: listed in {file.name}")
    return out


def read_date_list(path: str | Path, label: str) -> list[dt.date]:
    """Sessions named in a text file of ``YYYY-MM-DD [text]`` lines, oldest first (the sessions of row
    4). An empty file is an empty list; a session named twice is refused."""
    file = Path(path)
    days = [day for day, _ in _dated_lines(file, label)]
    if len(set(days)) != len(days):
        twice = sorted({d for d in days if days.count(d) > 1})
        raise FrameError(f"{file.name}: {', '.join(d.isoformat() for d in twice)} is named twice")
    return sorted(days)


def recent_block_sessions() -> list[dt.date]:
    """The exchange sessions of row 1, the recent block 12 Oct - 13 Nov 2026 (25 sessions)."""
    return _sessions(prereg.RECENT_FIRST, prereg.RECENT_LAST)


def load_frame(cache_dir: str | Path, data_dir: str | Path, studied_path: str | Path | None, *,
               registered: Collection[dt.date] = (),
               accepted: Mapping[str, str] = TSLA_TAPE_FINGERPRINTS
               ) -> tuple[list[prereg.FrameSession], dict[str, Any]]:
    """The whole window (April 2023 - August 2026) as frame sessions, and a record of what was read.

    ``registered`` are the sessions already on the registered lists (and their reserves). Once a list
    is bought its sessions are on disk and look held; they are not held out of the draw, or a second
    look at the same frame would draw other lists and no longer reproduce the record."""
    tape = read_tape_closes(cache_dir, first=prereg.FRAME_FIRST, last=prereg.FRAME_LAST,
                            accepted=accepted)
    held = {day: why for day, why in held_sessions(cache_dir, data_dir).items()
            if day not in registered}
    skip = exclusions(held, read_studied(studied_path))
    frame = build_frame(tape, first=prereg.FRAME_FIRST, last=prereg.FRAME_LAST, exclusions=skip)
    source = {"tape_files": list(tape.source), "closes_read": len(tape.closes),
              "studied_list": None if studied_path is None else Path(studied_path).name}
    return frame, source
