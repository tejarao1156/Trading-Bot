"""What the sidecar may read from the trading side, and how.

This module is the ONLY place the model layer opens the trading ledger or the
drive's log, and it opens them to LOOK. Every rule below is a mistake some other
reader here once made:

* **Read-only, by construction.** The ledger is opened through a ``mode=ro`` URI
  built with ``Path.as_uri()`` (a ``#`` or ``?`` in a directory name once truncated a
  hand-built URI and opened a different, empty file), then ``PRAGMA query_only=1``.
  No other pragma is issued: not ``journal_mode``, not ``busy_timeout``, not a
  checkpoint. A reader that writes the WAL, or holds it open, stalls the bot.
* **A short snapshot.** One poll is one deferred read transaction: open, ``BEGIN``,
  the SELECTs back to back, ``COMMIT``, close, in a ``finally``. Nothing else runs
  inside it (no model call, no sleep, no JSON of a reply), nothing is held between
  polls, and a poll that took more than a second is counted so the next one can be
  slower.
* **Never wait.** The connect timeout is 0.2 s. A busy or unreadable file is
  :class:`Unreadable` for this poll, with a reason; there is no retry in the call
  and no exception into the loop.
* **The columns, not the version.** Before use each table's columns are read with
  ``PRAGMA table_info`` and required to exist; the schema version is not consulted
  (an additive migration must not switch the sidecar off, and a renamed column
  must).
* **Point in time.** Every reader takes ``as_of`` and returns only rows recorded at
  or before it, and members published at or before it. A stored PEAK confidence is
  used to rank a candidate, never as a current score.
* **Instants are instants.** Timestamps are parsed to timezone-aware datetimes and
  compared as such, never as text (the ledger holds both UTC and Eastern forms).
* **One price source.** The tape and the grader read the bot's own chain spot
  (``webull_chain``) and nothing else.
* **The drive log is read, never written.** A damaged file is "unknown", not
  "nothing fired": no ask, with the reason.

It imports nothing from the trading package (``tests`` enforces the import
boundary); the constants it shares with it are pinned by parity tests.

WRITER / CYCLE: the trading bot writes the rows; this module reads them once per
sidecar pass (30 s in session, 60 s outside).
READER / VISIBLE: :mod:`tbot.llm.shadow` builds asks and grades from what it returns;
``Unreadable`` reasons surface in the board's ``reason`` and the dashboard readout.
RESTART: stateless; nothing is cached across polls.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import sqlite3
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from tbot.llm.jev_grade import SpotPoint, is_fresh
from tbot.llm.jev_view import HeadlineIn, TapeIn

__all__ = [
    "CHAIN_SOURCE",
    "DRIVE_LOG_FILENAME",
    "FAIL_CLOSED_SOURCES",
    "MIN_TAPE_POINTS",
    "SNAPSHOT_BUDGET_S",
    "TAPE_OFFSETS_MIN",
    "WITNESS_MAX_AGE_S",
    "Cluster",
    "DriveState",
    "Ledger",
    "Member",
    "Unreadable",
    "headlines_for",
    "read_drive_log",
    "tape_for",
    "witness_ok",
]

log = logging.getLogger(__name__)

CHAIN_SOURCE = "webull_chain"
DRIVE_LOG_FILENAME = "opening_drive.json"
SNAPSHOT_BUDGET_S = 1.0
CONNECT_TIMEOUT_S = 0.2
WITNESS_MAX_AGE_S = 300.0
"""The newest chain reading must be this young for any tape to be asked."""

TAPE_OFFSETS_MIN = (60, 45, 30, 20, 10, 5, 2, 0)
TAPE_TOLERANCE_S = 90.0
MIN_TAPE_POINTS = 3

FAIL_CLOSED_SOURCES = frozenset({
    "sec_edgar", "nasdaq_halts", "nhtsa_model_y", "nhtsa_cybertruck", "nhtsa_model_3",
    "ir_tesla", "pr_newswire", "globe_newswire"})
"""The sources whose headlines may be sent to a third-party model: the company's own
voice, government and wire services. Every other source's terms for third-party
model egress were NOT checked (CLAUDE.md section 8), so it is excluded until the
operator decides; widening is a one-line change here and a test. Social posts are
never in it."""

REQUIRED_COLUMNS = {
    "news_cluster": {"cluster_id", "first_seen", "confidence", "recorded_at"},
    "news_cluster_member": {"cluster_id", "news_id"},
    "news_item": {"news_id", "source", "origin_domain", "title", "published_ts",
                  "recorded_at", "title_hash"},
    "chain_summary": {"snapshot_ts", "source", "spot", "data_age_s", "age_is_measured",
                      "recorded_at"},
}


@dataclass(frozen=True, slots=True)
class Unreadable:
    """This poll could not read: a reason, never a guess and never "nothing"."""

    reason: str


@dataclass(frozen=True, slots=True)
class Member:
    news_id: str
    source: str
    origin_domain: str | None
    title: str
    title_hash: str
    published_at: dt.datetime | None
    recorded_at: dt.datetime


@dataclass(frozen=True, slots=True)
class Cluster:
    cluster_id: str
    confidence: float
    recorded_at: dt.datetime
    members: tuple[Member, ...]


@dataclass(frozen=True, slots=True)
class DriveState:
    """What the drive's own log says about one market date."""

    readable: bool
    reason: str = ""
    fires: int = 0
    last_fire_at: dt.datetime | None = None

    @property
    def next_ordinal(self) -> int:
        return self.fires + 1


def _aware(text: object) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


class Ledger:
    """A read-only door to the trading ledger. Holds no connection between calls."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.long_reads = 0
        self.last_read_s = 0.0

    @contextlib.contextmanager
    def snapshot(self) -> Iterator[sqlite3.Connection]:
        """One short read transaction, closed in a ``finally``. Raises
        ``sqlite3.Error`` for a file that cannot be opened or read; callers turn
        that into :class:`Unreadable`."""
        started = time.monotonic()
        uri = self.path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT_S, isolation_level=None)
        try:
            conn.execute("PRAGMA query_only=1")
            conn.execute("BEGIN")
            try:
                yield conn
            finally:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("COMMIT")
        finally:
            conn.close()
            self.last_read_s = time.monotonic() - started
            if self.last_read_s > SNAPSHOT_BUDGET_S:
                self.long_reads += 1
                log.warning("a ledger snapshot took %.2fs (budget %.1fs)",
                            self.last_read_s, SNAPSHOT_BUDGET_S)

    @staticmethod
    def _columns_missing(conn: sqlite3.Connection, tables: Sequence[str]) -> str | None:
        for table in tables:
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            missing = sorted(REQUIRED_COLUMNS[table] - have)
            if missing:
                return f"LEDGER_COLUMN_MISSING {table}.{missing[0]}"
        return None

    def clusters(self, *, as_of: dt.datetime, since: dt.datetime, min_confidence: float,
                 limit: int = 60) -> list[Cluster] | Unreadable:
        """Clusters first recorded in ``[since, as_of]`` with a stored peak confidence
        of at least ``min_confidence``, highest first, with their members as they
        stood at ``as_of``."""
        if as_of.tzinfo is None or since.tzinfo is None:
            return Unreadable("NAIVE_TIMESTAMP")
        floor = (since.astimezone(dt.UTC) - dt.timedelta(days=1)).date().isoformat()
        try:
            with self.snapshot() as conn:
                missing = self._columns_missing(
                    conn, ("news_cluster", "news_cluster_member", "news_item"))
                if missing:
                    return Unreadable(missing)
                rows = conn.execute(
                    "SELECT cluster_id, confidence, recorded_at FROM news_cluster"
                    " WHERE recorded_at >= ? AND confidence >= ? ORDER BY confidence DESC"
                    " LIMIT ?", (floor, float(min_confidence), int(limit) * 4)).fetchall()
                chosen: list[tuple[str, float, dt.datetime]] = []
                for cid, conf, rec in rows:
                    recorded = _aware(rec)
                    if (recorded is None or recorded > as_of or recorded < since
                            or not isinstance(conf, (int, float)) or conf != conf):
                        continue
                    chosen.append((str(cid), float(conf), recorded))
                    if len(chosen) >= limit:
                        break
                out: list[Cluster] = []
                for cid, conf, recorded in chosen:
                    members: list[Member] = []
                    for (nid, src, origin, title, pub, nrec, thash) in conn.execute(
                            "SELECT i.news_id, i.source, i.origin_domain, i.title,"
                            " i.published_ts, i.recorded_at, i.title_hash"
                            " FROM news_cluster_member m JOIN news_item i"
                            " ON i.news_id = m.news_id WHERE m.cluster_id = ?", (cid,)):
                        item_rec = _aware(nrec)
                        published = _aware(pub)
                        if item_rec is None or item_rec > as_of:
                            continue
                        if published is not None and published > as_of:
                            continue
                        members.append(Member(
                            str(nid), str(src), str(origin) if origin else None, str(title),
                            str(thash), published, item_rec))
                    out.append(Cluster(cid, conf, recorded, tuple(members)))
                return out
        except sqlite3.Error as exc:
            return Unreadable(f"LEDGER_UNREADABLE {type(exc).__name__}")

    def spots(self, *, since: dt.datetime, until: dt.datetime) -> list[SpotPoint] | Unreadable:
        """The bot's own chain spot readings recorded in ``[since, until]``, as
        :class:`SpotPoint` (oldest first). Only ``webull_chain`` rows."""
        if since.tzinfo is None or until.tzinfo is None:
            return Unreadable("NAIVE_TIMESTAMP")
        floor = (since.astimezone(dt.UTC) - dt.timedelta(days=1)).date().isoformat()
        try:
            with self.snapshot() as conn:
                missing = self._columns_missing(conn, ("chain_summary",))
                if missing:
                    return Unreadable(missing)
                rows = conn.execute(
                    "SELECT snapshot_ts, spot, data_age_s, age_is_measured FROM chain_summary"
                    " WHERE source = ? AND snapshot_ts >= ?", (CHAIN_SOURCE, floor)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"LEDGER_UNREADABLE {type(exc).__name__}")
        points: list[SpotPoint] = []
        for ts, spot, age, measured in rows:
            at = _aware(ts)
            if at is None or at < since or at > until:
                continue
            points.append(SpotPoint(
                at, float(spot) if isinstance(spot, (int, float)) else None,
                float(age) if isinstance(age, (int, float)) else None,
                None if measured is None else bool(measured)))
        points.sort(key=lambda p: p.at)
        return points


# ------------------------------------------------------------------ the drive log
def read_drive_log(path: str | Path, market_day: dt.date) -> DriveState:
    """How many times the drive has fired on ``market_day``, from its own log.

    A missing file is a fresh install: nothing fired. A file that exists and cannot
    be parsed is UNKNOWN (``readable=False``) and nothing is asked: an empty count
    would be the claim that produces a view for a fire that already happened.
    """
    target = Path(path)
    try:
        raw = target.read_text()
    except FileNotFoundError:
        return DriveState(True)
    except OSError as exc:
        return DriveState(False, f"DRIVE_LOG_UNREADABLE {type(exc).__name__}")
    try:
        doc = json.loads(raw)
    except ValueError:
        return DriveState(False, "DRIVE_LOG_UNREADABLE not JSON")
    if not isinstance(doc, dict):
        return DriveState(False, "DRIVE_LOG_UNREADABLE not an object")
    row = doc.get(market_day.isoformat())
    if row is None:
        return DriveState(True)
    if not isinstance(row, dict):
        return DriveState(False, "DRIVE_LOG_UNREADABLE row is not a record")
    fires = row.get("fires", 1)
    if isinstance(fires, bool) or not isinstance(fires, int) or fires < 1:
        return DriveState(False, "DRIVE_LOG_UNREADABLE fire count")
    return DriveState(True, "", fires, _aware(row.get("at")))


# -------------------------------------------------------------------- the tape
def witness_ok(points: Sequence[SpotPoint], now: dt.datetime) -> bool:
    """The bot recorded a fresh price recently. Judged on the reading's own instant,
    never on when it was written to disk (the ledger's ``recorded_at`` keeps
    advancing out of session)."""
    fresh = [p for p in points if is_fresh(p) and p.at <= now]
    if not fresh:
        return False
    return (now - max(p.at for p in fresh)).total_seconds() <= WITNESS_MAX_AGE_S


def tape_for(points: Sequence[SpotPoint], now: dt.datetime, session_open: dt.datetime
             ) -> TapeIn | None:
    """The path of the bot's own spot at fixed offsets before ``now``, as integer basis
    points from the earliest included point, oldest first.

    A point is the newest FRESH reading within 90 seconds at or before its offset's
    instant, and never one from before the open. A missing point is omitted, never
    filled; fewer than :data:`MIN_TAPE_POINTS`, or no reading at offset 0, is
    ``None`` (nothing is asked on a tape that is not there).
    """
    if not witness_ok(points, now):
        return None
    fresh = sorted((p for p in points if is_fresh(p) and session_open <= p.at <= now),
                   key=lambda p: p.at)
    chosen: list[SpotPoint] = []
    for offset in sorted(TAPE_OFFSETS_MIN, reverse=True):
        target = now - dt.timedelta(minutes=offset)
        if target < session_open:
            continue
        window = [p for p in fresh
                  if target - dt.timedelta(seconds=TAPE_TOLERANCE_S) <= p.at <= target]
        if not window:
            if offset == 0:
                return None
            continue
        pick = window[-1]
        if not chosen or pick.at > chosen[-1].at:
            chosen.append(pick)
    if len(chosen) < MIN_TAPE_POINTS or chosen[-1].at < now - dt.timedelta(
            seconds=TAPE_TOLERANCE_S):
        return None
    base = chosen[0].spot
    if base is None or base <= 0:
        return None
    path = tuple(round((p.spot / base - 1.0) * 10_000.0) for p in chosen)
    minutes = int((now - session_open).total_seconds() // 60)
    return TapeIn(minutes_since_open=max(0, minutes), path_bp=path)


# ------------------------------------------------------------------- headlines
def headlines_for(cluster: Cluster, now: dt.datetime, *,
                  allowed: frozenset[str] = FAIL_CLOSED_SOURCES,
                  max_age_min: float = 120.0) -> tuple[list[HeadlineIn], list[str]]:
    """``(headlines, title_hashes)`` the prompt may carry for ``cluster``.

    Only members from ``allowed`` sources (social posts are never allowed) whose
    publish time, or first-seen time when none was published, is within
    ``max_age_min`` of ``now``. ``title_hashes`` are those of the kept members, for
    the story key.
    """
    out: list[HeadlineIn] = []
    hashes: list[str] = []
    for member in sorted(cluster.members, key=lambda m: (m.published_at or m.recorded_at)):
        if member.source not in allowed:
            continue
        when = member.published_at or member.recorded_at
        age = (now - when).total_seconds() / 60.0
        if age < 0 or age > max_age_min:
            continue
        origin = (member.origin_domain or "").strip().lower() or None
        out.append(HeadlineIn(member.title, origin, int(age)))
        hashes.append(member.title_hash)
    return out, hashes

