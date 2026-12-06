"""The frozen input of one replayed session (LEARNING-LOOP T3.1, registers R2b-S4 and R2c-B4).

A replay must be reproducible: run again on the same input it writes the same rows. So the input
is FROZEN, and what was frozen is stored with the result:

* **Rows recorded no later than the close plus five minutes.** The book reader drops a row by its
  own ``recorded_at`` (``iter_book_snapshots(recorded_by=)``), so rows appended later, or a
  compaction that rewrites the files at the 06:00 restart, do not change a re-run. A bar version
  counts only if it was first seen, and its ``final`` line written, by the same cutoff
  (:class:`~tbot.shadow_learning.rules.features.BarTape`).
* **The file list and sizes** of the book partition and the bar files, with a digest over the
  file NAMES and SIZES only: it does not cover contents, so two files of one size and other bytes
  share a digest, and a compaction that rewrites the files changes the list and the digest while
  the rows read stay the same. The list is a record of what was read, not a lock; the cutoff is
  what makes a re-run read the same rows (G7 review N1).
* **A skipped or unreadable file fails the run** (:class:`FrozenInputError`), book files and bar
  files alike, and so does a session with no bar file of its own. A result computed on part of a
  session looks exactly like one computed on all of it. A look-back day with no bar file is not
  an error (the recording began on 28 Sep 2026) but is counted and said.

**One tier.** Only ``webull_chain`` rows are the judging book. Snapshots of another source are
counted by name and left out (never mixed in).

**Coverage** (:func:`coverage`) is the share of the session's minutes that lie within ``gap_s`` of
a snapshot. A session is judged only when that share reaches ``COVERAGE_FLOOR`` (the P14 share,
recommended 90 percent) and every lot still open has a fresh bid (:func:`lot_bid_is_fresh`).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from tbot.data.events import TSLA_SCHEDULE
from tbot.market_calendar import ET, session_for
from tbot.research.event_calendar import EVENTS
from tbot.research.option_book_replay import BookSnapshot, _partition_files, iter_book_snapshots
from tbot.shadow_learning.rules import adapters
from tbot.shadow_learning.rules.features import SEED_SESSIONS, BarTape
from tbot.storage.bar_book import BarBook, session_dates

__all__ = [
    "COVERAGE_FLOOR", "FORBIDDEN_FROM", "FORBIDDEN_TO", "FrozenInput", "FrozenInputError",
    "Observation", "coverage", "freeze_session", "lot_bid_is_fresh", "next_event_date",
    "own_day_bars", "refuse_in_forbidden_hours", "settlement_close",
]

LATE_BARS_S = 3600.0
"""A session whose bars became final more than this long after their minute ended was not read by
the live bot the way a normal session is: its readings are labelled not point-in-time."""

COVERAGE_FLOOR = 0.90
"""The share of the session's minutes the judging tier must cover for the session to be judged
(plan P14, recommended 90 percent)."""

DIGEST_COVERS = "file names and sizes, not contents"
"""What :attr:`FrozenInput.digest` hashes, written into every stored record."""

_FAR = dt.datetime(2100, 1, 1, tzinfo=dt.UTC)
"""A cutoff no recording reaches: every final line counts."""

CUTOFF_AFTER_CLOSE = dt.timedelta(minutes=5)
"""The frozen input takes rows recorded no later than the close plus this."""

FORBIDDEN_FROM = dt.time(5, 45)
FORBIDDEN_TO = dt.time(6, 15)
"""No run between these Eastern times: the bot restarts at 06:00 and compacts the book files."""


class FrozenInputError(RuntimeError):
    """The input cannot be frozen as it should be (an unreadable file, an empty session).

    ``kind`` says which: ``unreadable`` (a file that exists could not be read: the run must
    stop), ``no_snapshot`` (no judging-tier snapshot in session hours) and ``no_bars`` (the
    session's own bars were never recorded final): the last two describe a day that was not
    recorded, which the nightly reports as a degraded session instead of a failed run.
    ``not_a_session`` is a date that is no trading day."""

    def __init__(self, message: str, *, kind: str = "unreadable") -> None:
        super().__init__(message)
        self.kind = kind


def refuse_in_forbidden_hours(now: dt.datetime) -> str | None:
    """The reason a replay may not start at ``now``, or ``None``. ``now`` must be aware."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ET).time()
    if FORBIDDEN_FROM <= local < FORBIDDEN_TO:
        return (f"no replay between {FORBIDDEN_FROM:%H:%M} and {FORBIDDEN_TO:%H:%M} Eastern: the "
                "book files are compacted at the 06:00 restart")
    return None


@dataclass(frozen=True)
class Observation:
    """One recorded snapshot placed on the replay's clock.

    ``at`` is the latest ingest stamp of the snapshot's rows: the instant the bot had it in hand,
    which is when a live cycle would have decided on it. Never the capture stamp of a row.
    """

    at: dt.datetime
    snapshot: BookSnapshot


@dataclass(frozen=True)
class FrozenInput:
    """Everything one session's replay reads, frozen, with a record of what it was."""

    session: dt.date
    tier: str
    cutoff: dt.datetime
    observations: tuple[Observation, ...]
    tape: BarTape
    book_files: tuple[tuple[str, int], ...]
    bar_files: tuple[tuple[str, int], ...]
    counts: dict[str, int]
    digest: str
    notes: tuple[str, ...] = ()
    not_point_in_time: bool = False
    """True when the bars were read at the instant the recording marked them final, hours after
    their minute (a late-final session): the label travels with every rule's result."""

    def record(self) -> dict:
        """What is stored beside a result: the cutoff, the files, the counts, the digest."""
        return {"session": self.session.isoformat(), "tier": self.tier,
                "cutoff": self.cutoff.isoformat(), "digest": self.digest,
                "digest_covers": DIGEST_COVERS, "not_point_in_time": self.not_point_in_time,
                "book_files": [list(f) for f in self.book_files],
                "bar_files": [list(f) for f in self.bar_files], "counts": dict(self.counts),
                "notes": list(self.notes)}


def _sizes(paths: Sequence[Path]) -> tuple[tuple[str, int], ...]:
    return tuple((p.name, p.stat().st_size) for p in sorted(paths) if p.exists())


def freeze_session(*, book_root: str | Path, data_dir: str | Path, session: dt.date,
                   tier: str = adapters.JUDGING_TIER, source: str = "webull",
                   symbol: str = "TSLA", bar_sessions: int = SEED_SESSIONS) -> FrozenInput:
    """Read and freeze one session's book and bars. Read-only on both folders.

    ``bar_sessions`` is how many sessions of one-minute bars a reading looks back over; the
    live book's own five unless a test says fewer.

    Raises :class:`FrozenInputError` for a day with no session, for an unreadable book file, and
    for a session with no snapshot of the judging tier in session hours.
    """
    when = session_for(session)
    if when is None:
        raise FrozenInputError(f"{session} is not a trading session", kind="not_a_session")
    cutoff = when.close + CUTOFF_AFTER_CLOSE
    counts: dict[str, int] = {}
    skipped: list = []
    seen: list[BookSnapshot] = []
    for snap in iter_book_snapshots(book_root, start=session, end=session, skipped=skipped,
                                    recorded_by=cutoff, frozen_counts=counts):
        seen.append(snap)
    if skipped:
        raise FrozenInputError(
            f"{len(skipped)} book file(s) of {session} could not be read, so the session would "
            f"be replayed on part of its book: {[str(p) for _d, p in skipped]}")
    excluded: dict[str, int] = {}
    placed: list[Observation] = []
    for snap in seen:
        if snap.source != tier:
            excluded[snap.source] = excluded.get(snap.source, 0) + 1
            continue
        stamps = [q.ingest_ts for q in snap.quotes.values() if q.ingest_ts is not None]
        if not stamps:
            counts["snapshots_without_ingest_time"] = counts.get(
                "snapshots_without_ingest_time", 0) + 1
            continue
        at = max(stamps)
        if not (when.open <= at < when.close):
            counts["snapshots_outside_session"] = counts.get("snapshots_outside_session", 0) + 1
            continue
        placed.append(Observation(at=at, snapshot=snap))
    placed.sort(key=lambda o: o.at)
    observations: list[Observation] = []
    for obs in placed:
        if observations and obs.at <= observations[-1].at:
            counts["snapshots_not_advancing"] = counts.get("snapshots_not_advancing", 0) + 1
            continue
        observations.append(obs)
    for name, n in sorted(excluded.items()):
        counts[f"excluded_tier:{name}"] = n
    counts["snapshots_read"] = len(seen)
    counts["observations"] = len(observations)
    if not observations:
        raise FrozenInputError(
            f"{session} has no {tier} snapshot inside the session hours "
            f"(read {len(seen)}; excluded {excluded or 'none'})", kind="no_snapshot")

    bars = BarBook(data_dir)
    bar_days = session_dates(cutoff, bar_sessions)
    # Every recorded version of those days, read through the bar book's own reader (the same one
    # ``load_versions`` filters): ``BarTape`` applies the cutoff itself, to the first sight of a
    # bar and to its final line, and a late session needs the versions the cutoff would drop.
    versions = bars._versions(symbol, source, bar_days)
    # ``BarBook._read`` logs a file it cannot read and returns nothing for it: without this check
    # an unreadable file is a day with no bars, and the replay goes on, quietly, without them.
    if bars.write_failures or bars.last_error is not None:
        raise FrozenInputError(
            f"a bar file read for {session} could not be read ({bars.last_error}), so the "
            "session would be replayed with that day's bars missing and no sign of it")
    own = bars.path_for(source, session)
    if not own.exists():
        raise FrozenInputError(
            f"{session} has no bar file ({own.name}): the session's own bars were never "
            "recorded, and other days' bars are not a substitute", kind="no_bars")
    missing = [d for d in bar_days if not bars.path_for(source, d).exists()]
    tape = BarTape(versions, cutoff=cutoff)
    book_files = _sizes([p for p in _partition_files(Path(book_root), session)])
    bar_files = _sizes([bars.path_for(source, d) for d in bar_days])
    counts["bar_files_missing"] = len(missing)
    counts["bar_versions_held_never_final"] = tape.held_versions
    counts["bar_lines_torn"] = bars.torn_lines
    digest = hashlib.sha256(json.dumps(
        {"session": session.isoformat(), "tier": tier, "cutoff": cutoff.isoformat(),
         "book": book_files, "bars": bar_files}, sort_keys=True).encode()).hexdigest()
    notes: list[str] = []
    if missing:
        notes.append(
            f"no bar file for {', '.join(d.isoformat() for d in missing)}: the readings that look "
            "back that far had fewer bars than the live bot's five sessions give them")
    # A session whose bars were recorded as final hours after their minute (the first days of the
    # recording) has most of them past the cutoff; frozen at the cutoff it would have almost no
    # bars. Such a session reads each bar from the instant the recording marked it final, however
    # late (the cutoff on bars is lifted for this session only; the book's own cutoff holds), and
    # says so. What the live bot held at those instants is not known from this recording.
    wide = BarTape(versions, cutoff=_FAR)
    median_lag, largest_lag = wide.final_lag_s(session)
    if largest_lag is not None:
        counts["bar_final_lag_max_s"] = int(largest_lag)
    if largest_lag is not None and largest_lag > LATE_BARS_S:
        tape = wide
        notes.append(
            f"NOT POINT-IN-TIME: this session's bars were recorded as final up to "
            f"{largest_lag / 3600:.0f} hours after their minute (median {median_lag / 3600:.1f} "
            "hours). Each is read from the instant the recording marked it final, so a rule that "
            "reads bars sees none until then. Whether the live bot held them earlier is not "
            "known from this recording, so the session is not comparable to a normal one.")
    own_day = [b for b in tape.one_minute_at(_FAR) if b.ts.astimezone(ET).date() == session]
    counts["own_day_bars"] = len(own_day)
    if not own_day:
        # An empty file, or one that holds only other days or only versions never made final, is
        # a day with NO bars, not a day with no signal: refuse, as for a missing file.
        raise FrozenInputError(
            f"{session} has no one-minute bar of its own in {own.name} that was ever recorded "
            "final: a replay on it would read a day with no bars as a day with no signal",
            kind="no_bars")
    return FrozenInput(session=session, tier=tier, cutoff=cutoff,
                       observations=tuple(observations), tape=tape, book_files=book_files,
                       bar_files=bar_files, counts=counts, digest=digest, notes=tuple(notes),
                       not_point_in_time=tape is wide)


def own_day_bars(*, data_dir: str | Path, session: dt.date, symbol: str = "TSLA",
                 source: str = "webull") -> tuple[list, bool]:
    """``(bars, not_point_in_time)``: the session's own regular-session one-minute bars, oldest
    first, as the recording had them final by the session's cutoff (the close plus five minutes), the
    same cutoff a chain day is read at. Read only.

    A session whose bars were recorded final hours late (the first days of the recording) is read at
    the real final times, as :func:`freeze_session` reads it, and the second answer is ``True``: it is
    labelled not point in time.

    For a day that has no judging-tier snapshot (the recorder's chain failed all day) the bars are
    all there is to say how volatile the day was; the quartile weights of S6 need every session in
    the calendar, not only the ones the chain happened to cover (R3c-B6). An unreadable file raises
    :class:`FrozenInputError` (kind ``unreadable``); a missing file or a day with no final bar is
    ``([], False)``."""
    when = session_for(session)
    if when is None:
        raise FrozenInputError(f"{session} is not a trading session", kind="not_a_session")
    bars = BarBook(data_dir)
    versions = bars._versions(symbol, source, [session])
    if bars.write_failures or bars.last_error is not None:
        raise FrozenInputError(
            f"the bar file of {session} could not be read ({bars.last_error})", kind="unreadable")
    tape = BarTape(versions, cutoff=when.close + CUTOFF_AFTER_CLOSE)
    wide = BarTape(versions, cutoff=_FAR)
    _median_lag, largest_lag = wide.final_lag_s(session)
    not_pit = largest_lag is not None and largest_lag > LATE_BARS_S
    if not_pit:
        tape = wide
    return ([b for b in tape.one_minute_at(_FAR)
             if b.ts.astimezone(ET).date() == session and b.is_regular_session], bool(not_pit))


def coverage(times: Sequence[dt.datetime], session: dt.date, *, gap_s: float) -> float:
    """The share of the session's seconds that lie within ``gap_s`` after a snapshot.

    The union of ``[t, t + gap_s)`` clipped to the session, over the session's length. An empty
    list is 0.0, and a day with no session is refused: there is nothing to cover.
    """
    when = session_for(session)
    if when is None:
        raise ValueError(f"{session} is not a trading session")
    if gap_s <= 0 or not math.isfinite(gap_s):
        raise ValueError("gap_s must be a positive number of seconds")
    total = (when.close - when.open).total_seconds()
    covered = 0.0
    edge = when.open
    for t in sorted(times):
        start = max(t, edge, when.open)
        end = min(t + dt.timedelta(seconds=gap_s), when.close)
        if end > start:
            covered += (end - start).total_seconds()
            edge = end
    return min(1.0, covered / total)


def lot_bid_is_fresh(last_bid_at: dt.datetime | None, last_observation_at: dt.datetime, *,
                     threshold_s: float) -> bool:
    """Whether a lot's last valid bid is recent enough to value it at the session's end.

    ``threshold_s`` is the lot's own band's measured 90th-percentile quote age (never below one
    cycle's gap); a lot that never printed a bid is not fresh.
    """
    if last_bid_at is None:
        return False
    return (last_observation_at - last_bid_at).total_seconds() <= threshold_s


def next_event_date(now: dt.datetime) -> dt.date | None:
    """The next Tesla earnings or deliveries date on or after ``now``'s Eastern date.

    The earlier of two dated calendars: the research calendar's sourced rows
    (``tbot.research.event_calendar.EVENTS``, back to 2018) and the live bot's own list
    (``tbot.data.events.TSLA_SCHEDULE``, which runs further ahead). The first lets a replay of an
    old session see the event the bot would have seen then; the second keeps a lot held past
    the research calendar's last row from reading "no event ahead". ``None`` when both hold
    nothing from here on.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    day = now.astimezone(ET).date()
    dates = [e.release_date for e in EVENTS if e.kind in ("earnings", "deliveries")
             and e.release_date >= day]
    dates += [e.when.astimezone(ET).date() for e in TSLA_SCHEDULE
              if e.kind in ("earnings", "deliveries") and e.when.astimezone(ET).date() >= day]
    return min(dates) if dates else None


def settlement_close(*, right: str, strike: float, spot: float) -> float:
    """What an option is worth at expiry from the recorded spot: its intrinsic value, per share.

    Labelled ``modelled`` wherever it is used: it is arithmetic, not a price anybody quoted.
    """
    if right not in ("C", "P"):
        raise ValueError(f"right must be 'C' or 'P', not {right!r}")
    if not (math.isfinite(spot) and spot > 0.0):
        raise ValueError(f"spot {spot!r} is not a usable price")
    return max(spot - strike, 0.0) if right == "C" else max(strike - spot, 0.0)
