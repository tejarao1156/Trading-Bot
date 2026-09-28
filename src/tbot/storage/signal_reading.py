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
    "GRADE_TOLERANCE_MULTIPLE",
    "ReadingRow",
    "TagScore",
    "due_readings",
    "expire_stale_readings",
    "record_reading",
    "resolve_reading",
    "score_by_tag",
    "stale_cutoff",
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
    spot_source: str | None
    """The chain-router source `spot_at` came from. Carried so `resolve_reading`
    can refuse to grade against a DIFFERENT cycle's winning source -- see its
    docstring."""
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
    horizons: tuple[float, ...] = ()
    """Every ``horizon_min`` the COUNTED rows were graded at, sorted.

    Read off the same rows as the counts, in the same query, so it cannot name
    a horizon no counted row was measured on. More than one entry means this
    score pools more than one claim -- a 5-minute and a 60-minute direction
    call are different questions -- and :mod:`tbot.learning.learned_rate`
    refuses to call such a pool a learned rate. It exists because
    ``signal_grading_horizon_min`` is an editable setting: move it and every
    tag's record spans two horizons from that cycle on -- until
    ``score_by_tag``'s ``horizon_window`` sees enough recent single-horizon
    evidence to drop the retired one and recover, which is what keeps this a
    real, if temporary, warning rather than a permanent one.
    """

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
                   acted_on: bool = False,
                   underlying_realtime: bool | None = None,
                   spot_age_s: float | None = None,
                   capability_level: str | None = None) -> bool:
    """Write one claim. Returns False when it is not worth recording.

    A reading with no direction or no spot is refused rather than stored with a
    null, because an ungradeable row is indistinguishable later from one that
    was graded and found wrong.

    ``underlying_realtime``, ``spot_age_s`` and ``capability_level`` are the
    three provenance columns ``DESIGN-learning-speedup-2026-09-27.md`` section
    4.1 adds to this table (migration v9, `db.py`). They default to ``None``
    here because no caller passes them yet -- wiring the real values through
    from the cycle is build group L4's job, not this one's -- but the column
    and the kwarg must exist now so a historical row and an unset row read
    exactly alike (``None``/``NULL``), rather than the kwarg materialising
    later and silently changing what an *old* call site's rows mean.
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
            " resolve_after, recorded_at, underlying_realtime, spot_age_s,"
            " capability_level) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT (cycle_at, tag, horizon_min) DO UPDATE SET"
            " direction=excluded.direction, confidence=excluded.confidence,"
            " acted_on=excluded.acted_on, spot_at=excluded.spot_at,"
            " underlying_realtime=excluded.underlying_realtime,"
            " spot_age_s=excluded.spot_age_s,"
            " capability_level=excluded.capability_level",
            (cycle_utc.isoformat(), market_date.isoformat(), tag, direction,
             None if confidence is None else float(confidence),
             1 if acted_on else 0, float(spot_at), spot_source,
             float(horizon_min), resolve_after.isoformat(), utcnow_iso(),
             None if underlying_realtime is None else (1 if underlying_realtime else 0),
             None if spot_age_s is None else float(spot_age_s),
             capability_level))
    return True


GRADE_TOLERANCE_MULTIPLE = 1.0
"""How late a reading may be graded, as a multiple of its own horizon.

A reading claims "over the next ``horizon_min``, price moves ``direction``".
Grading it ``t`` late measures a ``horizon + t`` move against a ``horizon``
claim, so the tolerance is what bounds how wrong the measured window may be.
At 1.0 the worst case is a five-minute claim settled by a ten-minute move.

**Why any bound at all.** There was none: `due_readings` selected every row with
``resolve_after <= now`` and `resolve_reading` graded it against *this cycle's*
spot. After an outage -- the operator's own scenario, stop at 14:49 and restart
the next day at 14:40 -- the first cycle back would settle every pending
five-minute claim against a price nearly twenty-four hours later, and write the
overnight move into `signal_reading.correct` as evidence about a five-minute
signal. That record is the entire sample the learned rates are built from.

The correct pattern was already in the repository: `learning/shadow.py` resolves
against the snapshot nearest the exit instant within `DEFAULT_EXIT_TOLERANCE_S`
and marks anything else UNKNOWN -- *"scored (so it stops being re-checked every
cycle)"* and never counted. This mirrors it.

Normal operation is unaffected: the cycle is 60s, and all 30 readings in the
live store resolved within about a minute of falling due.
"""


def stale_cutoff(now: dt.datetime, horizon_min: float) -> dt.datetime:
    """The oldest ``resolve_after`` still gradeable for this horizon."""
    utc = now.astimezone(dt.UTC) if now.tzinfo else now.replace(tzinfo=dt.UTC)
    return utc - dt.timedelta(
        minutes=float(horizon_min) * GRADE_TOLERANCE_MULTIPLE)


def expire_stale_readings(conn: sqlite3.Connection, now: dt.datetime) -> int:
    """Close out readings too old to grade honestly. Returns how many.

    Marked ``resolved = 1`` with ``correct = NULL`` -- scored so no later cycle
    re-checks them forever, and carrying no verdict so they can never be counted
    as a win or a loss. `score_by_tag` excludes them explicitly.

    This is deliberately not "delete": the reading was really made, and an
    outage that swallowed its outcome is a fact about the system rather than a
    reason to pretend the claim never happened. *An outage is not a market
    condition.*
    """
    # Selected and compared in PYTHON, never as a SQL TEXT comparison against a
    # `datetime(...)` expression. `resolve_after` is stored as an isoformat
    # string -- "2026-09-18T18:54:00+00:00" -- while SQLite's `datetime()`
    # returns "2026-09-18 18:44:00", and "T" (0x54) sorts above " " (0x20), so
    # every stored row compares GREATER than any computed bound and the floor
    # silently matched nothing. The first version of this function had exactly
    # that bug and its own test caught it. It is the same mixed-format string
    # comparison that once resolved all 70 live readings in their own cycle.
    stale = [
        int(r["id"]) for r in conn.execute(
            "SELECT id, horizon_min, resolve_after FROM signal_reading"
            " WHERE resolved = 0")
        if dt.datetime.fromisoformat(r["resolve_after"])
        <= stale_cutoff(now, float(r["horizon_min"]))
    ]
    if not stale:
        return 0
    with write_lock():
        conn.executemany(
            "UPDATE signal_reading SET resolved = 1, correct = NULL,"
            " resolve_source = 'stale', resolved_at = ? WHERE id = ?",
            [(utcnow_iso(), i) for i in stale])
    return len(stale)


def due_readings(conn: sqlite3.Connection, now: dt.datetime,
                 limit: int = 2000) -> list[ReadingRow]:
    """Unresolved readings whose horizon has elapsed AND which are still fresh
    enough to grade honestly. See `GRADE_TOLERANCE_MULTIPLE`."""
    # Compared in UTC against UTC. See `record_reading` for what a mixed-offset
    # comparison did to the first live session.
    cutoff = now.astimezone(dt.UTC) if now.tzinfo else now.replace(tzinfo=dt.UTC)
    rows = conn.execute(
        "SELECT id, cycle_at, tag, direction, confidence, spot_at, spot_source,"
        " horizon_min, resolve_after FROM signal_reading WHERE resolved = 0"
        " AND resolve_after <= ? ORDER BY resolve_after LIMIT ?",
        (cutoff.isoformat(), int(limit))).fetchall()
    # The floor that was missing, applied in Python for the reason spelled out
    # in `expire_stale_readings`: a reading pending through an outage must not
    # be graded against whatever the price happens to be when the bot returns.
    rows = [r for r in rows
            if dt.datetime.fromisoformat(r["resolve_after"])
            > stale_cutoff(now, float(r["horizon_min"]))]
    out = []
    for r in rows:
        out.append(ReadingRow(
            id=int(r["id"]),
            cycle_at=dt.datetime.fromisoformat(r["cycle_at"]),
            tag=str(r["tag"]), direction=str(r["direction"]),
            confidence=None if r["confidence"] is None else float(r["confidence"]),
            spot_at=None if r["spot_at"] is None else float(r["spot_at"]),
            spot_source=r["spot_source"],
            horizon_min=float(r["horizon_min"]),
            resolve_after=dt.datetime.fromisoformat(r["resolve_after"])))
    return out


def resolve_reading(conn: sqlite3.Connection, row: ReadingRow, *,
                    spot_now: float | None, source: str | None) -> bool:
    """Grade one claim against where the underlying actually went.

    An unreadable spot leaves the row unresolved rather than marking it wrong.
    Scoring a prediction against a missing price would quietly convert a feed
    outage into evidence about a signal.

    **The bug this also guards against.** The chain router re-picks its
    winning source every cycle, and can win a different one between the cycle
    that recorded this claim's `spot_at` (`row.spot_source`) and the cycle
    that is about to grade it against `spot_now` (`source`) -- a reading
    recorded on `cboe_delayed` graded against `nasdaq_chain`'s book. Two
    sources' books are not the same snapshot: one can be measurably behind the
    other, so the realised move written into `signal_reading.correct` -- the
    exact record the learned win rate is built from -- would be partly a
    source-to-source gap rather than the market's actual move. CLAUDE.md is
    explicit: "never mix sources inside one snapshot". When both the recorded
    and the grading source are known and differ, the row is left unresolved,
    exactly like a missing price: a later cycle back on the SAME source can
    still settle it honestly, and `expire_stale_readings` closes it out
    unscored, never as a loss, if none ever does. A row with no recorded
    source (written before this field existed, or by a caller that cannot name
    one) has nothing to compare, so it grades exactly as it always did.
    """
    if spot_now is None or spot_now <= 0 or not row.spot_at:
        return False
    if row.spot_source and source and row.spot_source != source:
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
            " realised_move = ?, correct = ?, resolve_source = ?,"
            " resolved_at = ? WHERE id = ?",
            (float(spot_now), move, 1 if correct else 0, source, utcnow_iso(),
             row.id))
    return True


def _independent(items: list[tuple[dt.datetime, float, int]]
                 ) -> list[tuple[dt.datetime, float, int]]:
    """The greedy left-to-right pass that selects non-overlapping readings.

    Only readings at least ``horizon_min`` apart are counted as independent --
    see :func:`score_by_tag`. Pulled out so the horizon-recovery window below
    can re-run the same selection over a narrowed row set rather than
    approximate it by filtering an already-selected list, which would not
    reproduce what a fresh pass over that narrower set actually picks.
    """
    selected: list[tuple[dt.datetime, float, int]] = []
    last: dt.datetime | None = None
    for at, horizon, correct in items:
        if last is None or (at - last).total_seconds() >= horizon * 60:
            selected.append((at, horizon, correct))
            last = at
    return selected


def score_by_tag(conn: sqlite3.Connection, *, market_date: dt.date | None = None,
                 horizon_window: int | None = None) -> list[TagScore]:
    """Each signal's graded record, with an honest independent count.

    **The independent count is the point.** Readings taken every cycle on a
    five-minute horizon share four of their five minutes with the neighbour, so
    390 of them are nothing like 390 facts -- that is the overlapping-window
    error which once made a z of 5.36 out of about fifteen real observations.
    Only readings at least ``horizon_min`` apart are counted as independent, and
    a greedy left-to-right pass over the ordered readings is what selects them.

    ``horizon_window`` recovers a tag whose lifetime spans more than one
    ``signal_grading_horizon_min`` -- an editable, bounded (1..390) setting --
    without ever blending two horizons into one number.

    **The bug this exists to fix.** Before this parameter, a tag's
    ``horizons`` was read off its WHOLE history: one row graded at 5 minutes
    on day 0, then months of clean readings at 60 minutes, and every one of
    those months still reported "no rate -- spans 5, 60 min", forever, because
    the one old row never ages out. A statistic that can never recover is
    worse than the two-horizon pooling bug it replaced, which at least
    eventually settled on whichever horizon dominated (silently and wrongly --
    but it moved; this stood still).

    **What it does not do.** It never blends two horizons' win/loss counts.
    It looks at only the most recent ``horizon_window`` INDEPENDENT readings --
    exactly the sample floor this score exists to clear -- and asks whether
    that recent window is a single claim:

    * If the tag has only ever been graded at one horizon, nothing changes.
    * If the recent window still spans more than one horizon -- the switch
      just happened, or the setting is flapping -- this reports exactly as it
      did before: every horizon the tag has ever seen, not ready.
    * If the recent window agrees on one horizon, the tag is scored on its
      WHOLE record at that horizon (not capped at the window) -- so a tag
      stable for months after one old switch is not capped at the floor
      forever; only the readings from a horizon it no longer uses are
      dropped, and nothing from the resolved horizon is discarded.
    """
    # `correct IS NOT NULL` is load-bearing. A reading closed out by
    # `expire_stale_readings` is `resolved = 1` with a NULL verdict, and the
    # row-reading below does `int(r["correct"] or 0)` -- so without this clause
    # every reading an outage swallowed would be counted as a LOSS, which is
    # the poisoning this whole change exists to prevent, arriving by the other
    # door.
    # The shared connection is opened `check_same_thread=False`: the trading
    # loop writes `signal_reading` rows on its worker thread while a dashboard
    # request (`/api/learning` -> `learned_rates` -> here) runs on a threadpool
    # thread. `db.write_lock()`'s docstring makes it mandatory for "every
    # writer AND every reader" of that connection -- this read was the fourth
    # instance of the same unlocked-reader defect the ledger join and trades
    # readers were fixed for on 2026-09-14; see
    # test_score_by_tag_read_the_shared_connection_outside_the_write_lock.py.
    where, args = "WHERE resolved = 1 AND correct IS NOT NULL", []
    if market_date is not None:
        where += " AND market_date = ?"
        args.append(market_date.isoformat())
    with write_lock():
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
        full_horizons = tuple(sorted({h for _, h, _ in items}))
        use_items, horizons = items, full_horizons

        if horizon_window and len(full_horizons) > 1:
            tail = _independent(items)[-horizon_window:]
            tail_horizons = {h for _, h, _ in tail}
            if len(tail_horizons) == 1:
                current = next(iter(tail_horizons))
                use_items = [it for it in items if it[1] == current]
                horizons = (current,)
            # else: the recent window is still genuinely mixed -- fall
            # through and score the full, unwindowed record, which is what
            # makes it print as spanning every horizon it has ever seen.

        selected = _independent(use_items)
        wins = sum(c for _, _, c in use_items)
        out.append(TagScore(tag=tag, n=len(use_items), wins=wins,
                            independent=len(selected),
                            independent_wins=sum(c for _, _, c in selected),
                            horizons=horizons))
    return out
