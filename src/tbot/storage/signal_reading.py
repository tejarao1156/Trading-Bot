"""Every directional reading a signal made, graded against the underlying.

The bot learns from round trips. It makes about three a day and discards roughly
3,900 readings -- ten signal tags across ~390 cycles, each carrying a direction
and a confidence. At three observations a day a strategy needs ten trading days
before :data:`tbot.learning.earned.MIN_INDEPENDENT` even permits it to adapt,
which is the arithmetic reason nothing in this system has ever adapted.

A reading is a testable claim standing on its own -- "momentum says down at
0.20, now" -- and grading it needs only the spot then and the spot later. No
option book, no fill, no money. On a five-minute horizon, readings five minutes
apart do not overlap, so one session yields about 78 *independent* observations
per tag instead of three.

**This is not evidence that a trade would have paid, and must never be read as
such.** A reading that was right says nothing about the spread it would have
crossed, the decay it would have carried, or whether the size was there. It
answers one narrow question -- does this signal's direction beat a coin -- which
is worth answering because for every signal in this system the honest answer is
currently "nobody knows". CLAUDE.md is explicit that provenance travels with
every result and tiers are never blended; that is why these live in their own
table rather than beside ``fill``.

Idempotent on ``(cycle_at, tag, horizon_min)``, like every other write here: a
retried cycle or a restart replaces the row rather than duplicating it.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass

from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "ReadingRow",
    "TagScore",
    "due_readings",
    "record_reading",
    "resolve_reading",
    "score_by_tag",
]


@dataclass(frozen=True, slots=True)
class ReadingRow:
    """One recorded reading, read back from disk."""

    id: int
    cycle_at: dt.datetime
    tag: str
    direction: str
    confidence: float | None
    spot_at: float | None
    horizon_min: float
    resolve_after: dt.datetime


@dataclass(frozen=True, slots=True)
class TagScore:
    """One signal's graded record. ``independent`` is the number that counts."""

    tag: str
    n: int
    """Every resolved reading, including overlapping ones."""
    wins: int
    independent: int
    """Non-overlapping readings only -- see :func:`score_by_tag`."""
    independent_wins: int

    @property
    def rate(self) -> float | None:
        return self.independent_wins / self.independent if self.independent else None

    def describe(self) -> str:
        if not self.independent:
            return f"{self.tag}: {self.n} reading(s), none independent yet"
        return (f"{self.tag}: {self.independent_wins}/{self.independent} = "
                f"{self.rate:.1%} on independent readings "
                f"({self.n} recorded)")


def record_reading(conn: sqlite3.Connection, *, cycle_at: dt.datetime,
                   market_date: dt.date, tag: str, direction: str,
                   confidence: float | None, spot_at: float | None,
                   spot_source: str | None, horizon_min: float,
                   acted_on: bool = False) -> bool:
    """Write one claim. Returns False when it is not worth recording.

    A reading with no direction or no spot is refused rather than stored with a
    null, because an ungradeable row is indistinguishable later from one that
    was graded and found wrong.
    """
    if direction not in ("up", "down") or spot_at is None or spot_at <= 0:
        return False
    if cycle_at.tzinfo is None:
        # A naive timestamp is an error, not a default-to-UTC: guessing a zone
        # is how sessions end up an hour wrong.
        return False
    # STORED IN UTC, because these columns are compared as TEXT by SQLite and a
    # mixed-offset ISO string does not sort by instant. `cycle_at` arrives on
    # the engine's clock, which is Eastern, so `2026-09-18T09:40:56-04:00` was
    # being compared against a UTC `2026-09-18T13:36:00+00:00` -- and "09:40"
    # sorts before "13:36", so every reading looked due the moment it was
    # written. It resolved in its own cycle against its own spot: all 70 rows of
    # the first live session recorded a realised move of exactly 0.0, which
    # scored a signal AND its inverse at 0% simultaneously, an impossibility
    # that is what exposed it.
    cycle_utc = cycle_at.astimezone(dt.UTC)
    resolve_after = cycle_utc + dt.timedelta(minutes=float(horizon_min))
    with write_lock():
        conn.execute(
            "INSERT INTO signal_reading (cycle_at, market_date, tag, direction,"
            " confidence, acted_on, spot_at, spot_source, horizon_min,"
            " resolve_after, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT (cycle_at, tag, horizon_min) DO UPDATE SET"
            " direction=excluded.direction, confidence=excluded.confidence,"
            " acted_on=excluded.acted_on, spot_at=excluded.spot_at",
            (cycle_utc.isoformat(), market_date.isoformat(), tag, direction,
             None if confidence is None else float(confidence),
             1 if acted_on else 0, float(spot_at), spot_source,
             float(horizon_min), resolve_after.isoformat(), utcnow_iso()))
    return True


def due_readings(conn: sqlite3.Connection, now: dt.datetime,
                 limit: int = 2000) -> list[ReadingRow]:
    """Unresolved readings whose horizon has elapsed."""
    # Compared in UTC against UTC. See `record_reading` for what a mixed-offset
    # comparison did to the first live session.
    cutoff = now.astimezone(dt.UTC) if now.tzinfo else now.replace(tzinfo=dt.UTC)
    rows = conn.execute(
        "SELECT id, cycle_at, tag, direction, confidence, spot_at, horizon_min,"
        " resolve_after FROM signal_reading WHERE resolved = 0"
        " AND resolve_after <= ? ORDER BY resolve_after LIMIT ?",
        (cutoff.isoformat(), int(limit))).fetchall()
    out = []
    for r in rows:
        out.append(ReadingRow(
            id=int(r["id"]),
            cycle_at=dt.datetime.fromisoformat(r["cycle_at"]),
            tag=str(r["tag"]), direction=str(r["direction"]),
            confidence=None if r["confidence"] is None else float(r["confidence"]),
            spot_at=None if r["spot_at"] is None else float(r["spot_at"]),
            horizon_min=float(r["horizon_min"]),
            resolve_after=dt.datetime.fromisoformat(r["resolve_after"])))
    return out


def resolve_reading(conn: sqlite3.Connection, row: ReadingRow, *,
                    spot_now: float | None, source: str | None) -> bool:
    """Grade one claim against where the underlying actually went.

    An unreadable spot leaves the row unresolved rather than marking it wrong.
    Scoring a prediction against a missing price would quietly convert a feed
    outage into evidence about a signal.
    """
    if spot_now is None or spot_now <= 0 or not row.spot_at:
        return False
    move = (float(spot_now) - row.spot_at) / row.spot_at
    if move == 0.0:
        # Neither right nor wrong, and scoring it as wrong marks every reading
        # AND its mirror incorrect at once -- which is what made the timezone
        # bug above visible rather than plausible. Left unresolved so a later
        # cycle with a moved price can settle it honestly.
        return False
    correct = (move > 0) if row.direction == "up" else (move < 0)
    with write_lock():
        conn.execute(
            "UPDATE signal_reading SET resolved = 1, spot_at_resolve = ?,"
            " realised_move = ?, correct = ?, resolve_source = ? WHERE id = ?",
            (float(spot_now), move, 1 if correct else 0, source, row.id))
    return True


def score_by_tag(conn: sqlite3.Connection, *, market_date: dt.date | None = None
                 ) -> list[TagScore]:
    """Each signal's graded record, with an honest independent count.

    **The independent count is the point.** Readings taken every cycle on a
    five-minute horizon share four of their five minutes with the neighbour, so
    390 of them are nothing like 390 facts -- that is the overlapping-window
    error which once made a z of 5.36 out of about fifteen real observations.
    Only readings at least ``horizon_min`` apart are counted as independent, and
    a greedy left-to-right pass over the ordered readings is what selects them.
    """
    where, args = "WHERE resolved = 1", []
    if market_date is not None:
        where += " AND market_date = ?"
        args.append(market_date.isoformat())
    rows = conn.execute(
        f"SELECT tag, cycle_at, horizon_min, correct FROM signal_reading "
        f"{where} ORDER BY tag, cycle_at", args).fetchall()

    by_tag: dict[str, list[tuple[dt.datetime, float, int]]] = {}
    for r in rows:
        by_tag.setdefault(str(r["tag"]), []).append(
            (dt.datetime.fromisoformat(r["cycle_at"]), float(r["horizon_min"]),
             int(r["correct"] or 0)))

    out = []
    for tag, items in sorted(by_tag.items()):
        wins = sum(c for _, _, c in items)
        ind_n = ind_w = 0
        last: dt.datetime | None = None
        for at, horizon, correct in items:
            if last is None or (at - last).total_seconds() >= horizon * 60:
                ind_n += 1
                ind_w += correct
                last = at
        out.append(TagScore(tag=tag, n=len(items), wins=wins,
                            independent=ind_n, independent_wins=ind_w))
    return out
