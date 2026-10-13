"""Group G1 (§8) of docs/audit/DESIGN-controlled-replay.md: the point-in-time
input builders shared by both replay arms.

This module implements §3.1-§3.10 of the design:
  §3.1  the cycle clock
  §3.2  the option book reader (ingest-gated, single-source)
  §3.3  bars (captured 5D series, or rebuilt from logged quotes)
  §3.4  the logged spot/quote reader
  §3.5  the news envelope
  §3.6  the source-health timeline
  §3.8  the session's pinned solved rate
  §3.9  the pinned per-session operator configuration
  §3.10 the point-in-time seed ledger

It also owns the log parser named in the §8 build-plan table (summary,
spot, opening-drive and INGEST_SLOW-duration lines, and 9/18-style
undated lines).

Every function above the "real-data loader" section is PURE: no wall clock,
no file, no network, no live ledger. §3.7 (the ReplayBroker) and the arm
process/isolation machinery belong to groups G2 and G3, not here.

CR-6 adds that section (last in the file), and it is the ONLY part of this
module that reads anything: the recorded option book (parquet, read-only),
the bot's log (read-only), and a `mode=ro` COPY of the ledger. It turns one
recorded session into the structures above (`BookRow`, `SpotReading`,
`SummaryReading`, `LedgerRow`, ...) so CR-5's validation can run on a real
day. It never touches the network, never loads `.env`, never opens the live
ledger (it refuses that path), and never imports `tbot`, so the orchestrator
that eventually drives both arms is not pinned to either arm's code (§8
layout).
"""

from __future__ import annotations

import bisect
import dataclasses
import datetime as dt
import hashlib
import itertools
import json
import os
import re
import sqlite3
import statistics
import zoneinfo
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# §3.1 The cycle clock
# ---------------------------------------------------------------------------


def _require_aware(stamp: dt.datetime) -> dt.datetime:
    """CLAUDE.md: "every timestamp is timezone-aware. A naive datetime is an
    error, not a default-to-UTC." A naive stamp reaching this module is a
    bug in the caller, so it is rejected here rather than silently assumed
    to be UTC or Eastern.
    """
    if stamp.tzinfo is None or stamp.tzinfo.utcoffset(stamp) is None:
        raise ValueError(f"naive datetime is not a valid cycle stamp: {stamp!r}")
    return stamp


def merge_cycle_stamps(
    micro_stamps: Sequence[dt.datetime],
    log_stamps: Sequence[dt.datetime] = (),
    *,
    tolerance_s: float = 1.0,
) -> list[dt.datetime]:
    """§3.1: build the ordered, de-duplicated cycle stamps for a session.

    The cycle stamps are the union of the microsecond-precision book and
    decision/rejection/signal/shadow stamps (`micro_stamps`) and the
    second-precision log summary stamps (`log_stamps`). "A log stamp
    within 1 s of a µs stamp is replaced by that µs stamp" -- a log stamp
    is never kept as a separate, coarser entry beside the µs stamp it
    names, because that would silently double-count one cycle as two and
    hand the harness two different "instants" for a single decision.
    """
    micro = sorted(_require_aware(s) for s in micro_stamps)
    tol = dt.timedelta(seconds=tolerance_s)
    out = set(micro)
    for log_stamp in (_require_aware(s) for s in log_stamps):
        if any(abs(log_stamp - m) <= tol for m in micro):
            continue  # absorbed into the matching µs stamp, never duplicated
        out.add(log_stamp)
    return sorted(out)


# ---------------------------------------------------------------------------
# §3.2 The option book: visibility, single source, reconstruction
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class BookRow:
    """One recorded row as read from the parquet `option_book` store.

    `key` identifies the snapshot instance the row belongs to. `ingest_ts`
    is that key's LAST read (F2), never its first -- Cboe re-serving an
    unchanged document overwrites the part file and upserts
    `chain_summary`, so only the last read survives in what was recorded.
    `fields` carries whatever else an arm's own dataclass needs (bid,
    ask, sizes, occ, solved_rate, ...) verbatim; nothing here invents a
    field the recording did not have.
    """

    key: str
    source: str
    ingest_ts: dt.datetime
    data_age_s: float
    assumed_delay_s: float | None
    snapshot_ts: dt.datetime
    fields: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    #: provenance tier of THIS snapshot. Defaults to the delayed-vendor tier
    #: the design names; the real-data loader sets it from what the row
    #: recorded (a measured-age realtime chain is not "delayed").
    tier: str = "recorded_delayed"
    #: the instant from which the row may be served, when that is NOT its own
    #: `ingest_ts`. `None` (the default, and the design's rule) means `ingest_ts`.
    #: Only the real-data loader's opt-in `ingesting_cycle` policy sets it: the
    #: Webull chain is read seconds AFTER its cycle's stamp, so the strict rule
    #: cannot serve it to the cycle that used it. `ingest_ts` itself always stays
    #: exactly as recorded.
    visible_from: dt.datetime | None = None

    @property
    def available_at(self) -> dt.datetime:
        return self.visible_from if self.visible_from is not None else self.ingest_ts


@dataclasses.dataclass(frozen=True)
class ServedSnapshot:
    key: str
    source: str
    ingest_ts: dt.datetime
    data_age_s: float
    assumed_delay_s: float | None
    snapshot_ts: dt.datetime
    tier: str
    fields: Mapping[str, Any]
    visible_from: dt.datetime | None = None


@dataclasses.dataclass(frozen=True)
class BookReadOutcome:
    """What the seam returns for one cycle: either a served snapshot or a
    stated, countable reason none could be served. Never both; never a
    guess standing in for either."""

    served: ServedSnapshot | None
    reason: str | None


def serve_book_at(
    rows: Sequence[BookRow],
    at: dt.datetime,
    *,
    required_fields: Sequence[str] = (),
    cycle_tolerance_s: float = 1.0,
) -> BookReadOutcome:
    """§3.2: serve the newest visible, single-source key at `at`.

    Visibility (F2): a key is visible only when its OWN recorded
    `ingest_ts` is <= `at`. Rows are ordered ONLY by their own recorded
    `ingest_ts` -- a key is never inferred visible by any other means,
    such as noticing that its content matches an earlier, already-visible
    key and back-dating it. That "first read inferred from a later read"
    is rejected by measurement (F2): it sometimes serves a document
    stamped AFTER the cycle (min -41s), which is lookahead.

    One source per snapshot (F4). The real schema (`chain_snapshot_key`,
    `storage/db.py:259-262`) embeds the source IN the key string, so one
    `BookRow.key` can never in practice carry rows from two different
    `source` values -- that per-key check below is kept only as a
    defensive fallback against a malformed feed, never as the mechanism
    for the actual F4 ambiguity.

    The actual ambiguity F4 measured is TWO DIFFERENT keys, one per
    source, both recorded in the SAME live cycle: "9/18 alternates
    nasdaq_chain and cboe_delayed... Two RTH cycles recorded both
    sources." When that happens, the two keys' own `ingest_ts` both fall
    within `cycle_tolerance_s` of each other at the top of the visible
    set (F1: `ingest_ts` is the live cycle's own clock, so two keys
    written by the same cycle carry essentially the same stamp) -- there
    is no principled way to say which of the two the live cycle actually
    used, so the design's rule for this case is not "pick one": "the two
    cycles on 9/18 that recorded two keys are served none, counted, and
    excluded from V3 and V5" (§3.2). Picking either key arbitrarily here
    would be exactly the mistake F4 named, just moved one level up: not
    blending two sources' fields into one row, but silently blending two
    sources' KEYS into one served decision.

    Every field the served snapshot carries (`data_age_s`,
    `assumed_delay_s`, `snapshot_ts`, `ingest_ts`) is the row's own
    recorded value, copied through exactly -- never recomputed from `at`
    or from anything else. R9's `quote_age_for` depends on seeing the age
    live actually saw.

    `required_fields` mirrors "a field the arm's class requires but the
    row lacks makes the snapshot unservable" (§3.2): such a row is
    skipped as unservable, and the search continues at the next-newest
    visible key. Nothing is invented to fill a missing field. This never
    applies to the two-keys-in-one-cycle refusal above: that refusal is
    about which decision live actually made, not about servability, so it
    is checked first and unconditionally.
    """
    visible = [r for r in rows if r.available_at <= at]
    if not visible:
        return BookReadOutcome(served=None, reason="no_visible_key")

    by_key: dict[str, list[BookRow]] = {}
    for row in visible:
        by_key.setdefault(row.key, []).append(row)

    newest_per_key = {key: max(r.ingest_ts for r in rs) for key, rs in by_key.items()}
    newest_overall = max(newest_per_key.values())
    tol = dt.timedelta(seconds=cycle_tolerance_s)
    tied_keys = [key for key, ts in newest_per_key.items() if newest_overall - ts <= tol]
    tied_sources = {row.source for key in tied_keys for row in by_key[key]}
    if len(tied_keys) > 1 and len(tied_sources) > 1:
        # F4/§3.2: two distinct keys, more than one source, both recorded
        # in this same cycle -- ambiguous. Served none, not one arbitrarily.
        return BookReadOutcome(served=None, reason="two_keys_recorded_in_one_cycle")

    ordered_keys = sorted(by_key, key=lambda k: newest_per_key[k], reverse=True)

    for key in ordered_keys:
        key_rows = by_key[key]
        if len({r.source for r in key_rows}) > 1:
            continue  # refuse: a multi-source key, try the next-newest one

        row = max(key_rows, key=lambda r: r.ingest_ts)
        if any(f not in row.fields for f in required_fields):
            continue  # unservable: a required field is absent, not just None

        return BookReadOutcome(
            served=ServedSnapshot(
                key=row.key,
                source=row.source,
                ingest_ts=row.ingest_ts,
                data_age_s=row.data_age_s,
                assumed_delay_s=row.assumed_delay_s,
                snapshot_ts=row.snapshot_ts,
                tier=row.tier,
                fields=dict(row.fields),
                visible_from=row.visible_from,
            ),
            reason=None,
        )

    return BookReadOutcome(served=None, reason="no_single_source_key_visible")


def session_solved_rate(rows: Sequence[BookRow]) -> float | None:
    """§3.8: the rate injected into both arms is the session's recorded
    `solved_rate` MEDIAN across the book (never the mean, so a handful of
    wide misreads cannot move the whole session's rate). Rows with no
    `solved_rate` are simply not counted; `None` if none had one -- an
    absent rate is never treated as zero.
    """
    values = sorted(
        row.fields["solved_rate"] for row in rows if row.fields.get("solved_rate") is not None
    )
    if not values:
        return None
    n = len(values)
    mid = n // 2
    if n % 2:
        return values[mid]
    return (values[mid - 1] + values[mid]) / 2.0


# ---------------------------------------------------------------------------
# §3.3 Bars: intraday five-minute series and daily closes
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Bar:
    """`end` is when the bar CLOSES. A bar is never visible before then --
    the values live saw for a still-forming bar were never recorded."""

    start: dt.datetime
    end: dt.datetime
    open: float
    high: float
    low: float
    close: float


@dataclasses.dataclass(frozen=True)
class BarsOutcome:
    bars: tuple[Bar, ...]
    tier: str | None  # "backfilled_same_vendor" | "reconstructed_from_log" | None


def serve_bars_at(
    at: dt.datetime,
    *,
    captured_5d: Sequence[Bar] | None = None,
    logged_quotes: Sequence[Bar] | None = None,
) -> BarsOutcome:
    """§3.3: only bars whose `end` <= `at` are ever served. Serving a bar
    whose `end` is after `at` is "a bar was served before it closed": it
    hands the deciding code numbers live had not actually seen yet.

    Preference order, each stamped with its own tier: the vendor's own
    captured 5D series first (`backfilled_same_vendor`); then the
    log-reconstructed OHLC (`reconstructed_from_log`); if neither source
    is available, the cycle is served no bars and `tier=None` -- never an
    estimate standing in for either.
    """
    for series, tier in (
        (captured_5d, "backfilled_same_vendor"),
        (logged_quotes, "reconstructed_from_log"),
    ):
        if series is not None:
            closed = tuple(b for b in series if b.end <= at)
            return BarsOutcome(bars=closed, tier=tier)
    return BarsOutcome(bars=(), tier=None)


def rebuild_bars_from_logged_quotes(
    ticks: Sequence[tuple[dt.datetime, float]],
    *,
    session_open: dt.datetime,
    bar_seconds: float = 300.0,
) -> list[Bar]:
    """§3.3 tier 2: five-minute OHLC rebuilt from the logged
    `spot: stockanalysis $X` prints (sampled roughly every 60s). The open
    of the first bar is the first print AT OR AFTER `session_open`, as
    the design specifies. Highs and lows are necessarily under-sampled
    from ~60s prints against a true 5-minute bar; that divergence is
    stated here, not hidden by claiming a normal OHLC bar.
    """
    ordered = sorted((t, p) for t, p in ticks if t >= session_open)
    if not ordered:
        return []

    step = dt.timedelta(seconds=bar_seconds)
    bars: list[Bar] = []
    bucket_start = session_open
    idx = 0
    n = len(ordered)
    while idx < n:
        bucket_end = bucket_start + step
        bucket: list[tuple[dt.datetime, float]] = []
        while idx < n and ordered[idx][0] < bucket_end:
            bucket.append(ordered[idx])
            idx += 1
        if bucket:
            prices = [p for _, p in bucket]
            bars.append(
                Bar(
                    start=bucket_start,
                    end=bucket_end,
                    open=bucket[0][1],
                    high=max(prices),
                    low=min(prices),
                    close=bucket[-1][1],
                )
            )
        bucket_start = bucket_end
    return bars


# ---------------------------------------------------------------------------
# §3.4 Spot and quote (logged)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class SpotReading:
    at: dt.datetime  # the log line's own stamp (the loader snaps it to its cycle's stamp)
    price: float
    source: str = "stockanalysis"
    #: the instant the print was actually logged, kept when `at` was snapped to
    #: the cycle that logged it. `None` for a reading nobody snapped.
    logged_at: dt.datetime | None = None


@dataclasses.dataclass(frozen=True)
class ServedQuote:
    price: float
    source: str
    fetched_at: dt.datetime  # == the cycle stamp `at`, never the reading's own stamp
    reading_at: dt.datetime  # the underlying reading's own stamp, kept for provenance
    tier: str = "logged"


def serve_quote_at(readings: Sequence[SpotReading], at: dt.datetime) -> ServedQuote | None:
    """§3.4: the arm's quote object is built from the logged price visible
    AT `at`, stamped `fetched_at = at`. Only readings whose own stamp is
    <= `at` are visible; the newest of those is served.

    Serving a reading recorded AFTER `at` is "the replay served a quote
    fresher than live saw": it hands the deciding code a price live had
    not yet printed, which is the same lookahead mistake F2 measured for
    the option book, applied to spot.
    """
    visible = [r for r in readings if r.at <= at]
    if not visible:
        return None
    newest = max(visible, key=lambda r: r.at)
    return ServedQuote(
        price=newest.price, source=newest.source, fetched_at=at, reading_at=newest.at
    )


# ---------------------------------------------------------------------------
# §3.5 News
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class NewsItem:
    item_id: str
    recorded_at: dt.datetime  # first-seen wall time, written AFTER the tick (F8)
    #: `None` when the source gave no publish time (the real `news_item.published_ts`
    #: is nullable). Unknown is not zero and not "now": such an item cannot be
    #: shown to sit inside the news window, so it is never served.
    published_ts: dt.datetime | None
    payload: Mapping[str, Any] = dataclasses.field(default_factory=dict)


def serve_news_at(
    items: Sequence[NewsItem],
    at: dt.datetime,
    *,
    cycle_seconds: float,
    news_window_s: float = 10_800.0,
) -> list[NewsItem]:
    """§3.5: serve items whose `recorded_at <= at - cycle_seconds`.

    `news_item.recorded_at` is written AFTER the tick that first saw the
    item (F8), so serving anything with merely `recorded_at <= at` would
    show a cycle an item it had not actually first-seen by that instant
    -- "a news item was served before it was first seen". Subtracting one
    cycle is the design's stated, conservative correction.

    Also requires `published_ts >= at - news_window_s` so the served
    cluster window matches what the live news module uses.
    """
    floor_recorded = at - dt.timedelta(seconds=cycle_seconds)
    floor_published = at - dt.timedelta(seconds=news_window_s)
    served = [
        item
        for item in items
        if item.recorded_at <= floor_recorded
        and item.published_ts is not None
        and item.published_ts >= floor_published
    ]
    return sorted(served, key=lambda i: i.recorded_at)


# ---------------------------------------------------------------------------
# §3.6 Source health (the ladder's input)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class HealthEvent:
    source: str
    at: dt.datetime
    kind: str  # "success" | "failure"
    #: the recorded status (healthy | degraded | dead) when the event came from
    #: `source_health_event`. "failure" alone cannot say degraded from dead.
    status: str | None = None


def build_health_timeline(
    *,
    recorded_events: Sequence[HealthEvent] = (),
    session_has_recorded_health: bool,
    assumed_cadence_s: float | None = None,
    session_start: dt.datetime | None = None,
    session_end: dt.datetime | None = None,
) -> list[HealthEvent]:
    """§3.6: replay the recorded `source_health_event` transitions as-is
    when a session has them (9/19 onward, F9). A session with none
    recorded (9/18) feeds non-chain sources synthetic SUCCESS at their
    measured cadence -- an explicit, stated assumption, never a silent
    "healthy because nothing says otherwise".
    """
    if session_has_recorded_health:
        return sorted(recorded_events, key=lambda e: e.at)

    if assumed_cadence_s is None or session_start is None or session_end is None:
        raise ValueError(
            "an unrecorded-health session needs assumed_cadence_s, session_start "
            "and session_end to build the stated assumption"
        )
    if assumed_cadence_s <= 0:
        raise ValueError("assumed_cadence_s must be positive")

    events: list[HealthEvent] = []
    step = dt.timedelta(seconds=assumed_cadence_s)
    t = session_start
    while t <= session_end:
        events.append(HealthEvent(source="assumed", at=t, kind="success"))
        t += step
    return events


# ---------------------------------------------------------------------------
# Log parser (§3.1/§4.4/F7): summary, spot, opening-drive, INGEST duration
# and undated (9/18-style) lines.
# ---------------------------------------------------------------------------

_TIME_PREFIX_RE = re.compile(r"^(?P<time>\d{2}:\d{2}:\d{2})\b")

#: The synthetic fixtures said `level=L4 news 3/5 chain 640 cand 12 ORDERS: 1`; the
#: real bot writes `L3  news 516/321  chain 5142  cand 0  EXITS 1  errors 3` (no
#: "level" word, counters in a tail that omits every zero). The `level` prefix is
#: therefore optional, and the tail is read counter by counter.
_SUMMARY_RE = re.compile(
    r"(?:\blevel[=\s]+)?\b(?P<level>L\d+)\b[:\s]+.*?"
    r"news\s+(?P<news_n>\d+)/(?P<news_m>\d+).*?"
    r"chain\s+(?P<chain>\d+).*?"
    r"cand\s+(?P<cand>\d+)"
    r"(?P<tail>.*)",
    re.IGNORECASE,
)
_TAIL_ORDERS_RE = re.compile(r"\bORDERS\s+(?P<n>\d+)\b")
_TAIL_EXITS_RE = re.compile(r"\bEXITS\s+(?P<n>\d+)\b")
_TAIL_ERRORS_RE = re.compile(r"\berrors\s+(?P<n>\d+)\b", re.IGNORECASE)

#: A spot line comes in four shapes in the real log (measured 2026-09-25/28):
#: `stockanalysis $X, pyth $Y +/-$Z (agree to $D)`, `stockanalysis $X (uncorroborated,
#: one source)`, `pyth $Y +/-$Z, stockanalysis $X (agree ...)` and
#: `pyth $Y +/-$Z (uncorroborated, one source)`, plus `no live spot from any source`.
#: Each price is therefore read on its own, never as one fixed sequence.
_SPOT_PREFIX_RE = re.compile(r"\bspot:", re.IGNORECASE)
_SPOT_SA_RE = re.compile(r"\bstockanalysis\s*\$(?P<sa>\d+(?:\.\d+)?)", re.IGNORECASE)
_SPOT_PYTH_RE = re.compile(
    r"\bpyth\s*\$(?P<pyth>\d+(?:\.\d+)?)\s*\+/-\$(?P<conf>\d+(?:\.\d+)?)", re.IGNORECASE
)

#: the official open the bot itself measured the drive from, e.g. "-3.45% from the
#: 384.21 open clears +/-0.30%". Used only to CHECK the rebuilt bars, never to serve.
_DRIVE_OPEN_RE = re.compile(r"from the (?P<open>\d+(?:\.\d+)?) open", re.IGNORECASE)

_DRIVE_RE = re.compile(
    r"opening drive\s*(?P<sign>[+-]?)(?P<pct>[\d.]+)%\s*from the open",
    re.IGNORECASE,
)

#: `the chain took 26.0s against a 15s ingest budget` is the log's wording;
#: `ingest over budget: 15.6s against 15s` is the ledger's INGEST_SLOW detail.
_INGEST_DURATION_RE = re.compile(
    r"(?:chain took|ingest over budget:)\s*(?P<seconds>\d+(?:\.\d+)?)s", re.IGNORECASE
)


@dataclasses.dataclass(frozen=True)
class LogLine:
    """`at=None` means the line's stamp could not be resolved. It is never
    guessed -- an unresolvable line is dropped by every `parse_*` helper
    below rather than assigned a fabricated time."""

    at: dt.datetime | None
    raw: str


@dataclasses.dataclass(frozen=True)
class SummaryReading:
    at: dt.datetime
    level: str
    news_seen: int
    news_total: int
    chain: int
    cand: int
    has_orders: bool
    #: the tail counters. The real log omits a counter that is zero, so an
    #: absent one reads as 0 here -- the line itself said nothing happened.
    orders: int = 0
    exits: int = 0
    errors: int = 0


@dataclasses.dataclass(frozen=True)
class DriveReading:
    at: dt.datetime
    pct_from_open: float


@dataclasses.dataclass(frozen=True)
class IngestDuration:
    at: dt.datetime
    seconds: float


def assign_log_dates(
    lines: Sequence[str],
    *,
    session_date: dt.date,
    tz: dt.tzinfo,
    rollover_time: dt.time | None = None,
) -> list[LogLine]:
    """§3.1/F7: attach a date to each raw log line.

    Most lines carry their own date; this handles a session whose lines
    do not (F7's 9/18: "lines before 18:21 carry no date"). A line with
    only a `HH:MM:SS` time-of-day prefix is dated `session_date`, UNLESS
    `rollover_time` is given and the line's time is at or after it, in
    which case the line is dated the day BEFORE `session_date` -- the
    midnight-rollover rule, taken as a parameter rather than hard-coded
    to one date or one cutover, per CLAUDE.md's ban on hard-coded
    calendar facts.

    A line with no recognisable time prefix gets `at=None`: an
    unresolvable stamp is never guessed at.
    """
    out: list[LogLine] = []
    for raw in lines:
        match = _TIME_PREFIX_RE.match(raw.strip())
        if not match:
            out.append(LogLine(at=None, raw=raw))
            continue
        hour, minute, second = (int(part) for part in match.group("time").split(":"))
        line_time = dt.time(hour, minute, second)
        date = session_date
        if rollover_time is not None and line_time >= rollover_time:
            date = session_date - dt.timedelta(days=1)
        out.append(LogLine(at=dt.datetime.combine(date, line_time, tzinfo=tz), raw=raw))
    return out


def parse_summary_line(line: LogLine) -> SummaryReading | None:
    """Parses a log summary line: level, `news N/M`, `chain N`, `cand N`
    and whether an `ORDERS` section is present (F7)."""
    if line.at is None:
        return None
    match = _SUMMARY_RE.search(line.raw)
    if not match:
        return None
    tail = match.group("tail") or ""

    def _count(pattern: re.Pattern[str]) -> int:
        found = pattern.search(tail)
        return int(found.group("n")) if found else 0

    return SummaryReading(
        at=line.at,
        level=match.group("level").upper(),
        news_seen=int(match.group("news_n")),
        news_total=int(match.group("news_m")),
        chain=int(match.group("chain")),
        cand=int(match.group("cand")),
        has_orders=bool(re.search(r"\bORDERS\b", tail)),
        orders=_count(_TAIL_ORDERS_RE),
        exits=_count(_TAIL_EXITS_RE),
        errors=_count(_TAIL_ERRORS_RE),
    )


def parse_spot_line(line: LogLine) -> SpotReading | None:
    """Parses `spot: stockanalysis $X, pyth $Y +/-$Z` (F7). Only the
    stockanalysis print is used to build §3.4's `SpotReading`; the Pyth
    figure belongs to the recorded rotation source, not this reader."""
    if line.at is None or not _SPOT_PREFIX_RE.search(line.raw):
        return None
    match = _SPOT_SA_RE.search(line.raw)
    if not match:
        # A pyth-only line has no stockanalysis price. It is NOT read as one:
        # bars and the quote are one vendor's series (never mix sources).
        return None
    return SpotReading(at=line.at, price=float(match.group("sa")), source="stockanalysis")


@dataclasses.dataclass(frozen=True)
class PythReading:
    """The Pyth price and confidence a `spot:` line carried -- the recorded
    rotation source of §3.4, kept apart from the stockanalysis series."""

    at: dt.datetime
    price: float
    confidence: float
    logged_at: dt.datetime | None = None


def parse_pyth_line(line: LogLine) -> PythReading | None:
    """Pyth price and `+/-` confidence from a `spot:` line, in either order."""
    if line.at is None or not _SPOT_PREFIX_RE.search(line.raw):
        return None
    match = _SPOT_PYTH_RE.search(line.raw)
    if not match:
        return None
    return PythReading(
        at=line.at, price=float(match.group("pyth")), confidence=float(match.group("conf"))
    )


def parse_drive_line(line: LogLine) -> DriveReading | None:
    """Parses `opening drive ±X% from the open` (F7); used only to
    validate a replayed reading against V7, never to serve one."""
    if line.at is None:
        return None
    match = _DRIVE_RE.search(line.raw)
    if not match:
        return None
    pct = float(match.group("pct"))
    if match.group("sign") == "-":
        pct = -pct
    return DriveReading(at=line.at, pct_from_open=pct)


def parse_ingest_duration_line(line: LogLine) -> IngestDuration | None:
    """Parses an INGEST_SLOW detail line's stated chain duration (§4.4),
    e.g. "the chain took 21.3s" -- the value the monotonic-deadline
    replay uses to advance the harness clock by exactly what live spent."""
    if line.at is None:
        return None
    match = _INGEST_DURATION_RE.search(line.raw)
    if not match:
        return None
    return IngestDuration(at=line.at, seconds=float(match.group("seconds")))


# ---------------------------------------------------------------------------
# §3.9 Pinned per-session operator configuration
# ---------------------------------------------------------------------------

#: keys the live `.env` carries that are venue/source switches; a replay must
#: never let one of these arm a real venue or a paid source (H9).
_FORCE_OFF_KEYS: tuple[str, ...] = (
    "TBOT_ALLOW_WEBULL",
    "TBOT_ALLOW_WEBULL_PAPER",
    "TBOT_ALLOW_MARKETDATA",
    "TBOT_WEBULL_QUOTES",
)


@dataclasses.dataclass(frozen=True)
class ConfigChange:
    """One recorded change to a `TBOT_*` key, from the plist and its dated
    backups."""

    key: str
    value: str
    effective_at: dt.datetime


@dataclasses.dataclass(frozen=True)
class SettingsRow:
    """One row of the (unversioned) settings cache."""

    key: str
    value: Any
    updated_at: dt.datetime


@dataclasses.dataclass(frozen=True)
class OperatorConfig:
    session_start: dt.datetime
    env: Mapping[str, str]
    settings: Mapping[str, Any]
    unknown_settings: tuple[str, ...]  # keys whose value at the time is unknown


def build_operator_config(
    *,
    tbot_key_changes: Sequence[ConfigChange],
    settings_rows: Sequence[SettingsRow],
    session_start: dt.datetime,
    force_off: Sequence[str] = _FORCE_OFF_KEYS,
) -> OperatorConfig:
    """§3.9: ONE frozen config, built once per session and handed to both
    arms identically.

    This function takes no notion of "which arm is asking" at all -- that
    is what structurally prevents "the operator config differed between
    arms". Every value is derived purely from `tbot_key_changes`,
    `settings_rows` and `session_start`, and nothing here reads or
    mutates any shared, cross-call state; two calls with the same
    arguments, in any order, always return equal, independent results.

    `TBOT_*` keys resolve to the value in effect at `session_start` (the
    latest change at or before it, per key). `settings_rows` whose
    `updated_at` is after `session_start` cannot be trusted for this
    session -- the settings table is not versioned (§9 D2) -- and are
    reported in `unknown_settings` rather than guessed at.

    Every key in `force_off` is forced off regardless of what was live,
    because the replay must never be able to reach a venue or a paid
    source (H9); this runs LAST so no live value can override it.
    """
    env: dict[str, str] = {}
    latest_at: dict[str, dt.datetime] = {}
    for change in sorted(tbot_key_changes, key=lambda c: c.effective_at):
        if change.effective_at > session_start:
            continue
        if change.key not in latest_at or change.effective_at >= latest_at[change.key]:
            env[change.key] = change.value
            latest_at[change.key] = change.effective_at

    for key in force_off:
        env[key] = "0"

    settings: dict[str, Any] = {}
    unknown: list[str] = []
    for row in settings_rows:
        if row.updated_at > session_start:
            unknown.append(row.key)
            continue
        settings[row.key] = row.value

    return OperatorConfig(
        session_start=session_start,
        env=dict(sorted(env.items())),
        settings=dict(sorted(settings.items())),
        unknown_settings=tuple(sorted(unknown)),
    )


# ---------------------------------------------------------------------------
# §3.10 Starting state at each session's first boot
# ---------------------------------------------------------------------------

#: table -> how a row's OUTCOME is blanked when it resolved at or after T0
#: ("lessons are point-in-time gated", CLAUDE.md §5).
#:
#: `stamp_field` is a tuple of candidate column names (first present, non-null one
#: wins) because the fixtures and the real ledger name them differently. The real
#: ledger's columns (measured 2026-09-28): `signal_reading` resolves through
#: `resolved`, `resolved_at`, `spot_at_resolve`, `realised_move`, `correct`,
#: `resolve_source`; `shadow_prediction` through `resolved`, `resolution`,
#: `exit_at`, `exit_price`, `exit_source`, `pnl_dollars`, `pnl_pct` and has NO
#: `outcome_at`. Blanking only the fixtures' field names left `resolved=1` and
#: `correct=1` in the seed: the future, carried into the past.
#: `reset_values` are for NOT NULL columns, which cannot be blanked with None.
RESOLUTION_FIELDS: Mapping[str, Mapping[str, Any]] = {
    "signal_reading": {
        "stamp_field": ("resolved_at",),
        "reset_fields": (
            "resolved_at",
            "resolution",
            "resolution_reason",
            "spot_at_resolve",
            "realised_move",
            "correct",
            "resolve_source",
        ),
        "reset_values": {"resolved": 0},
    },
    "shadow_prediction": {
        "stamp_field": ("outcome_at", "exit_at"),
        "reset_fields": (
            "outcome_at",
            "outcome",
            "resolution",
            "exit_at",
            "exit_price",
            "exit_source",
            "pnl_dollars",
            "pnl_pct",
        ),
        "reset_values": {"resolved": 0},
    },
}

#: fills booked on this venue never happened (the 9/22 simulator wiring
#: fault, F14/F18) and must never be seeded as if they were real.
_PHANTOM_VENUES = frozenset({"simulator"})

#: tables whose rows carry a `venue` that a phantom check and relabel apply to.
#: `order_events` is the real ledger's order table (there is no `order`): a
#: phantom simulator `filled` event seeded as real is the same defect as a
#: phantom fill.
_VENUE_BEARING_TABLES = frozenset({"fill", "order", "order_events"})


@dataclasses.dataclass(frozen=True)
class LedgerRow:
    table: str
    at: dt.datetime  # the row's own point-in-time stamp
    fields: Mapping[str, Any]


@dataclasses.dataclass(frozen=True)
class SeedLedger:
    rows: tuple[LedgerRow, ...]
    dropped_phantom_fills: int
    seed_hash: str


def build_seed_ledger(
    *,
    rows: Sequence[LedgerRow],
    t0: dt.datetime,
    arm_columns: Mapping[str, Sequence[str]] | None = None,
    relabel_venue_to: str = "replay",
) -> SeedLedger:
    """§3.10: seed both arms from the SAME live rows, point-in-time.

    - Only rows stamped before `t0` (the first boot instant) are kept; a
      row stamped at or after it did not exist yet.
    - Any kept row in `RESOLUTION_FIELDS` whose resolution stamp is
      `>= t0` has its resolution fields reset to `None` -- the row (the
      signal or prediction itself) is kept, only the OUTCOME a
      point-in-time system could not yet know is blanked. That is
      "lessons are point-in-time gated" made concrete: without this,
      memory leaks the future into every result.
    - Any fill/order row on a phantom venue (`_PHANTOM_VENUES`) is
      dropped and counted -- those fills never happened and seeding them
      would be "a phantom simulator fill seeded as real".
    - Every other kept fill/order row's `venue` is relabelled to
      `relabel_venue_to` ("replay"), so no seeded row carries a real
      venue's name into a process nothing here is allowed to arm.
    - The `seed_hash` is computed over the CANONICAL kept rows, before
      any `arm_columns` projection. Both arms must show the same hash
      (§3.10) even though their own schemas -- and therefore which
      columns of `rows` they are actually served -- can differ; hashing
      after projection would let two arms with different schemas look
      like they started from different books when the underlying facts
      were identical, or the reverse.
    - `arm_columns`, if given, restricts each table's served `fields` to
      that arm's own schema (discovered by tracing a dry build, never
      assumed) and affects ONLY the returned `.rows`, never `.dropped_
      phantom_fills` or `.seed_hash`.
    """
    canonical: list[LedgerRow] = []
    dropped_phantoms = 0

    for row in rows:
        if row.at >= t0:
            continue

        fields = dict(row.fields)

        if row.table in _VENUE_BEARING_TABLES:
            if fields.get("venue") in _PHANTOM_VENUES:
                dropped_phantoms += 1
                continue
            fields["venue"] = relabel_venue_to

        spec = RESOLUTION_FIELDS.get(row.table)
        if spec is not None and _resolved_at_or_after(fields, spec, t0):
            for reset_field in spec["reset_fields"]:
                if reset_field in fields:
                    fields[reset_field] = None
            for reset_field, value in spec.get("reset_values", {}).items():
                if reset_field in fields:
                    fields[reset_field] = value

        canonical.append(LedgerRow(table=row.table, at=row.at, fields=fields))

    seed_hash = hash_seed(canonical)

    if arm_columns is None:
        served = canonical
    else:
        served = []
        for row in canonical:
            allowed = arm_columns.get(row.table)
            if allowed is None:
                served.append(row)
            else:
                allowed_set = set(allowed)
                served.append(
                    LedgerRow(
                        table=row.table,
                        at=row.at,
                        fields={k: v for k, v in row.fields.items() if k in allowed_set},
                    )
                )

    return SeedLedger(
        rows=tuple(served), dropped_phantom_fills=dropped_phantoms, seed_hash=seed_hash
    )


def _as_aware(value: Any) -> dt.datetime | None:
    """A ledger stamp as an aware datetime: `None` stays `None`, an ISO string is
    parsed, and a NAIVE one is an error (CLAUDE.md §1: never default-to-UTC)."""
    if value is None:
        return None
    if isinstance(value, str):
        value = dt.datetime.fromisoformat(value)
    if not isinstance(value, dt.datetime):
        raise TypeError(f"not a timestamp: {value!r}")
    return _require_aware(value)


def _resolved_at_or_after(
    fields: Mapping[str, Any], spec: Mapping[str, Any], t0: dt.datetime
) -> bool:
    """Was this row's outcome NOT yet known at `t0`?

    True when its resolution stamp is at or after `t0`. A row flagged
    `resolved` whose stamp is missing cannot be SHOWN to have resolved before
    `t0`, so it is treated as not yet resolved: the seed may only carry what is
    proven to have already happened.
    """
    for name in spec["stamp_field"]:
        stamp = _as_aware(fields.get(name))
        if stamp is not None:
            return stamp >= t0
    return bool(fields.get("resolved"))


def hash_seed(rows: Sequence[LedgerRow]) -> str:
    """A stable hash over seed content, independent of row order or dict
    key order, so both arms can prove -- without sharing a type -- that
    they started from the same book."""
    canonical = sorted(
        (
            row.table,
            row.at.isoformat(),
            json.dumps(_jsonable(row.fields), sort_keys=True, default=str),
        )
        for row in rows
    )
    digest = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode("utf-8"))
    return digest.hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dt.datetime):
        return value.isoformat()
    return value


# ---------------------------------------------------------------------------
# CR-6: the real-data loader
#
# Checkpoint 1b F3: "The replay tool cannot read real data ... No code loads
# the recorded option book, the bot's log or the ledger into it." Everything
# above was fed hand-made fixtures, and every one of those fixtures had the
# shape its author imagined: a summary line with the word "level" in it, a
# spot line that always carried a Pyth price, a `decision` table with an
# `occ_symbol` and a `limit`, a fill with a `side`. The real stores have none
# of those. This section reads the real ones.
#
# Nothing here reaches the network, loads `.env`, imports `tbot`, or opens the
# live ledger for anything but the one sanctioned `mode=ro` copy.
#
# Wiring (CLAUDE.md "upstream and downstream in sync"):
#   writers   the bot's own recorders, each on the bot's cycle: the option-book
#             parquet (`storage/option_book.py`), the log, and the ledger tables.
#   reader    `load_session`, called from `main()` (`python -m
#             research.controlled_replay.inputs`), from the tests and, since
#             CR-6-FOLLOW, from `scripts/controlled_replay.py validate`, which
#             judges an arm's JSONL against the loaded day (V1, V2, V3, V5) and
#             writes the report `compare --validation-report` reads. The arm
#             driver (`orchestrate`) does not call it yet: nothing serves a
#             loaded day's book, bars or news to an arm until an operational run
#             exists (design §0, §9 D1/D3).
#   restart   nothing is held: every call re-reads the stores, so a restart of
#             the bot or of this tool changes nothing.
#   venue     the source of every book read (`BookRow.source`) and every fill's
#             venue (`provenance["ledger"]["fill_venues"]`) travel with the
#             session, so a consumer knows which venue and which vendor it got.
# ---------------------------------------------------------------------------

ET = zoneinfo.ZoneInfo("America/New_York")

#: Rule 6 of §5 and `option_book_replay._DEGRADED_CYCLE_MULTIPLE`: a stretch longer
#: than this many cycles with nothing recorded is a hole in the recording, not a
#: quiet spell.
DEGRADED_CYCLE_MULTIPLE = 3.0

#: §3.1: an arm runs "to 16:15 ET, so that SESSION_END exits and late fills happen".
SESSION_TAIL = dt.timedelta(minutes=15)

#: A log line is attached to the cycle that wrote it if it was logged no later
#: than this after that cycle's own summary line (the drive warning is written
#: in the same second as the summary, after it).
_ATTACH_GRACE = dt.timedelta(seconds=2)


BOOK_VISIBILITY_STRICT = "ingest_ts"
BOOK_VISIBILITY_CYCLE = "ingesting_cycle"


class SessionRecordingGap(RuntimeError):
    """The recording of this session has a hole beyond the design's tolerance.

    Raised instead of returning a session, because the only alternative is to
    fill the hole -- carry the last book forward, invent a cycle -- and that
    is a guess standing in for a measurement. `.gaps` lists every hole found.
    """

    def __init__(self, session_date: dt.date, gaps: Sequence[RecordingGap]) -> None:
        self.session_date = session_date
        self.gaps = tuple(gaps)
        kinds = sorted({g.kind for g in gaps})
        super().__init__(
            f"{session_date}: recording gaps beyond tolerance ({len(gaps)}): "
            f"{', '.join(kinds)}; first: {gaps[0].detail if gaps else 'n/a'}"
        )


class LiveLedgerRefused(ValueError):
    """The path names the live ledger. Only a copy may be read."""


@dataclasses.dataclass(frozen=True)
class RecordingGap:
    kind: str
    start: dt.datetime | None
    end: dt.datetime | None
    seconds: float | None
    detail: str


@dataclasses.dataclass(frozen=True)
class SessionTolerances:
    """How much silence a session may hold before it is refused.

    `gap_multiple` defaults to the design's own: 3 x the cycle (§5 rule 6, and
    `_DEGRADED_CYCLE_MULTIPLE` in `option_book_replay`). It is not tuned here.
    """

    cycle_seconds: float = 60.0
    gap_multiple: float = DEGRADED_CYCLE_MULTIPLE
    #: F2's measured maximum vendor-time gap between a served key and the cycle
    #: (840 s). A book older than this while the log still reports a chain is not
    #: the delayed vendor re-serving an unchanged document; it is a recording that
    #: stopped.
    max_book_age_s: float = 840.0

    def __post_init__(self) -> None:
        for name in ("cycle_seconds", "gap_multiple", "max_book_age_s"):
            value = getattr(self, name)
            if not (isinstance(value, (int, float)) and 0 < value < float("inf")):
                raise ValueError(f"SessionTolerances.{name} must be finite and > 0, got {value!r}")

    @property
    def max_gap_s(self) -> float:
        return self.cycle_seconds * self.gap_multiple


@dataclasses.dataclass(frozen=True)
class MinuteClose:
    """`start` is the minute's OPEN, the `BarSeries` convention (RL-1): the
    close it carries is knowable only once `start + 60s` has passed."""

    start: dt.datetime
    close: float


def session_window(
    session_date: dt.date, *, tz: dt.tzinfo = ET
) -> tuple[dt.datetime, dt.datetime]:
    """(open, close) of the regular session, from the exchange calendar.

    Never a hard-coded list of holidays or early closes (CLAUDE.md §1): the
    calendar library answers, and a date it does not list is an error.
    """
    import pandas_market_calendars as mcal

    schedule = mcal.get_calendar("NYSE").schedule(start_date=session_date, end_date=session_date)
    if schedule.empty:
        raise ValueError(f"{session_date} is not an exchange session")
    row = schedule.iloc[0]
    return (
        row["market_open"].to_pydatetime().astimezone(tz),
        row["market_close"].to_pydatetime().astimezone(tz),
    )


# --- the log --------------------------------------------------------------

_DATED_LOG_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2}) (?P<time>\d{2}:\d{2}:\d{2}) ET (?P<level>[A-Z]+)\s+(?P<msg>.*)$"
)
_CYCLE_MSG_RE = re.compile(r"^(?P<cycle>\d{2}:\d{2}:\d{2}) (?P<rest>L\d.*)$")


@dataclasses.dataclass(frozen=True)
class ParsedLog:
    """One session's worth of the bot's log, parsed from dated lines only.

    Every reading's `at` is its CYCLE's own stamp (the second-precision
    `HH:MM:SS` inside the summary line), not the moment it was written: a
    reading is attached to the cycle that logged it, and `logged_at` keeps the
    write time. A line with no date, or one that cannot be attached to a
    cycle, is counted, never guessed into a session.
    """

    summaries: tuple[SummaryReading, ...]
    spot: tuple[SpotReading, ...]
    pyth: tuple[PythReading, ...]
    drive: tuple[DriveReading, ...]
    ingest_durations: tuple[IngestDuration, ...]
    counts: Mapping[str, int]
    #: when each line that could not be attached to a cycle was written. Kept so a
    #: caller can tell an unattached line inside the session window (a real
    #: problem) from one in the closed-market hours (expected).
    unattached: tuple[dt.datetime, ...] = ()
    #: the official open the bot logged (the commonest value), `None` if it never did.
    official_open: float | None = None


def _cycle_datetime(
    log_at: dt.datetime, clock: str, tz: dt.tzinfo
) -> dt.datetime:
    """The cycle stamp named inside a summary line. The line's date is the
    date it was WRITTEN; a cycle that started before midnight and was written
    after it belongs to the day before."""
    hour, minute, second = (int(part) for part in clock.split(":"))
    stamp = dt.datetime.combine(log_at.date(), dt.time(hour, minute, second), tzinfo=tz)
    if stamp - log_at > dt.timedelta(hours=12):
        stamp -= dt.timedelta(days=1)
    return stamp


def parse_session_log(
    path: str | os.PathLike[str], session_date: dt.date, *, tz: dt.tzinfo = ET
) -> ParsedLog:
    """Read `path` (read-only, streamed) for the lines dated `session_date`."""
    prefix = session_date.isoformat() + " "
    summaries: list[tuple[SummaryReading, dt.datetime]] = []
    pending: list[tuple[str, dt.datetime, str]] = []  # (kind, logged_at, msg)
    counts = {
        "lines_in_session": 0,
        "summary_lines": 0,
        "market_closed_cycles": 0,
        "unparsed_summary_lines": 0,
        "no_live_spot_lines": 0,
    }
    with open(path, encoding="utf-8", errors="replace") as handle:
        for raw in handle:
            if not raw.startswith(prefix):
                continue
            match = _DATED_LOG_RE.match(raw.rstrip("\n"))
            if match is None:
                continue
            counts["lines_in_session"] += 1
            hour, minute, second = (int(part) for part in match.group("time").split(":"))
            logged_at = dt.datetime.combine(
                session_date, dt.time(hour, minute, second), tzinfo=tz
            )
            msg = match.group("msg")
            cycle = _CYCLE_MSG_RE.match(msg)
            if cycle is not None:
                stamp = _cycle_datetime(logged_at, cycle.group("cycle"), tz)
                reading = parse_summary_line(LogLine(at=stamp, raw=cycle.group("rest")))
                if reading is not None:
                    counts["summary_lines"] += 1
                    summaries.append((reading, logged_at))
                elif re.search(r"\bmarket closed\b", cycle.group("rest")):
                    counts["market_closed_cycles"] += 1
                elif "news" in cycle.group("rest") and "chain" in cycle.group("rest"):
                    counts["unparsed_summary_lines"] += 1
                continue
            if _SPOT_PREFIX_RE.search(msg):
                if "no live spot" in msg:
                    counts["no_live_spot_lines"] += 1
                pending.append(("spot", logged_at, msg))
            elif "opening drive" in msg:
                pending.append(("drive", logged_at, msg))
            elif _INGEST_DURATION_RE.search(msg):
                pending.append(("ingest", logged_at, msg))

    summaries.sort(key=lambda pair: pair[0].at)
    stamps = [reading.at for reading, _ in summaries]
    written = [logged for _, logged in summaries]

    def attach(logged_at: dt.datetime) -> dt.datetime | None:
        index = bisect.bisect_right(stamps, logged_at) - 1
        if index >= 0 and logged_at <= written[index] + _ATTACH_GRACE:
            return stamps[index]
        return None

    spot: list[SpotReading] = []
    pyth: list[PythReading] = []
    drive: list[DriveReading] = []
    ingest: list[IngestDuration] = []
    unattached: list[dt.datetime] = []
    opens: dict[float, int] = {}
    for kind, logged_at, msg in pending:
        cycle_stamp = attach(logged_at)
        if cycle_stamp is None:
            unattached.append(logged_at)
        at = cycle_stamp if cycle_stamp is not None else logged_at
        line = LogLine(at=at, raw=msg)
        if kind == "spot":
            sa = parse_spot_line(line)
            if sa is not None:
                spot.append(dataclasses.replace(sa, logged_at=logged_at))
            py = parse_pyth_line(line)
            if py is not None:
                pyth.append(dataclasses.replace(py, logged_at=logged_at))
        elif kind == "drive":
            reading = parse_drive_line(line)
            if reading is not None:
                drive.append(reading)
            found = _DRIVE_OPEN_RE.search(msg)
            if found is not None:
                value = float(found.group("open"))
                opens[value] = opens.get(value, 0) + 1
        else:
            duration = parse_ingest_duration_line(line)
            if duration is not None:
                ingest.append(duration)
    counts["unattached_lines"] = len(unattached)
    return ParsedLog(
        summaries=tuple(reading for reading, _ in summaries),
        spot=tuple(spot),
        pyth=tuple(pyth),
        drive=tuple(drive),
        ingest_durations=tuple(ingest),
        counts=counts,
        unattached=tuple(unattached),
        official_open=max(opens, key=lambda k: opens[k]) if opens else None,
    )


# --- the option book ------------------------------------------------------

_BOOK_DIR = "option_book"


@dataclasses.dataclass(frozen=True)
class BookLoad:
    rows: tuple[BookRow, ...]
    files_read: int
    skipped_files: tuple[str, ...]
    #: (snapshot key, reason, ingest stamp or None) for every group that could not
    #: be served -- it lacked a single recorded age or stamp -- and so was left
    #: out, not patched.
    unservable: tuple[tuple[str, str, dt.datetime | None], ...]
    inconsistent_scalars: int
    quote_rows: int


_MANY = object()  # a scalar that took more than one value inside one snapshot


def _single(values: Iterable[Any]) -> Any:
    """The one non-null value, `None` if there is none, `_MANY` if there are several."""
    distinct = {v for v in values if v is not None}
    if not distinct:
        return None
    if len(distinct) == 1:
        return next(iter(distinct))
    return _MANY


def _newest_copy_per_key(table: Any) -> Any:
    """One row per `(snapshot_key, occ_symbol)`: the reader's own rule
    (`storage/option_book.py::_newest_per_key`) -- newest `recorded_at` wins, a
    NULL stamp outranks any stamp, a tie goes to the later row."""
    import pyarrow as pa

    keys = table.column("snapshot_key").to_pylist()
    occs = table.column("occ_symbol").to_pylist()
    stamps = (
        table.column("recorded_at").to_pylist()
        if "recorded_at" in table.column_names
        else [None] * len(keys)
    )
    floor = dt.datetime.min.replace(tzinfo=dt.UTC)
    best: dict[tuple[str, str], tuple[tuple[bool, dt.datetime, int], int]] = {}
    for i, (key, occ, stamp) in enumerate(zip(keys, occs, stamps, strict=True)):
        rank = (stamp is None, stamp if stamp is not None else floor, i)
        seen = best.get((key, occ))
        if seen is None or rank > seen[0]:
            best[(key, occ)] = (rank, i)
    if len(best) == len(keys):
        return table
    return table.take(pa.array(sorted(i for _, i in best.values()), pa.int64()))


def load_book_rows(
    book_root: str | os.PathLike[str], session_date: dt.date, *, tz: dt.tzinfo = ET
) -> BookLoad:
    """The recorded option book for one market date, as one `BookRow` per read.

    `book_root` is the directory that holds `option_book/date=YYYY-MM-DD/`. A
    `BookRow` is one snapshot key as it stood at ONE read (`key`, `source`,
    `ingest_ts`): `ingest_ts` is the last read of a key (F2), and the newest row
    per `(key, contract)` is kept, exactly as the store's own reader does. A key
    whose rows name two sources becomes two `BookRow`s, so `serve_book_at`
    refuses it rather than this loader blending it. The per-contract quotes ride
    in `fields["quotes"]` as an arrow table with every null still a null: a size
    the vendor never published is `None`, not zero.

    Refuses (raises `SessionRecordingGap`) when there is no partition for the
    date or a file in it cannot be read: a skipped file is a hole, and serving
    the rest as if it were the whole book is how a gap becomes a guess.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    day_dir = Path(book_root) / _BOOK_DIR / f"date={session_date.isoformat()}"
    if not day_dir.is_dir():
        raise SessionRecordingGap(
            session_date,
            [
                RecordingGap(
                    "book_partition_missing", None, None, None, f"no option book at {day_dir}"
                )
            ],
        )
    paths = sorted(day_dir.glob("book-*.parquet")) + sorted(day_dir.glob("part-*.parquet"))
    tables = []
    skipped: list[str] = []
    for path in paths:
        try:
            tables.append(pq.read_table(path))
        except Exception as exc:  # unreadable is a hole, reported below
            skipped.append(f"{path.name}: {type(exc).__name__}: {exc}")
    if skipped:
        raise SessionRecordingGap(
            session_date,
            [
                RecordingGap(
                    "book_file_unreadable",
                    None,
                    None,
                    None,
                    f"{len(skipped)} book file(s) could not be read, first: {skipped[0]}",
                )
            ],
        )
    if not tables:
        raise SessionRecordingGap(
            session_date,
            [RecordingGap("book_partition_empty", None, None, None, f"no parquet in {day_dir}")],
        )

    table = _newest_copy_per_key(pa.concat_tables(tables, promote_options="default"))
    keys = table.column("snapshot_key").to_pylist()
    sources = table.column("source").to_pylist()
    ingests = table.column("ingest_ts").to_pylist()
    groups: dict[tuple[str, str, dt.datetime | None], list[int]] = {}
    for i, group in enumerate(zip(keys, sources, ingests, strict=True)):
        groups.setdefault(group, []).append(i)

    rows: list[BookRow] = []
    unservable: list[tuple[str, str, dt.datetime | None]] = []
    inconsistent = 0
    for (key, source, ingest), indices in groups.items():
        if ingest is None:
            unservable.append((key, "no_ingest_ts", None))
            continue
        sub = table.take(pa.array(indices, pa.int64())).sort_by("occ_symbol")

        def col(name: str, _sub: Any = sub) -> list[Any]:
            return _sub.column(name).to_pylist() if name in _sub.column_names else []

        data_age = _single(col("data_age_s"))
        snapshot = _single(col("snapshot_ts"))
        delay = _single(col("assumed_delay_s"))
        if data_age is None or data_age is _MANY:
            unservable.append((key, "no_single_data_age_s", ingest.astimezone(tz)))
            continue
        if snapshot is None or snapshot is _MANY:
            unservable.append((key, "no_single_snapshot_ts", ingest.astimezone(tz)))
            continue
        if delay is _MANY:
            unservable.append((key, "no_single_assumed_delay_s", ingest.astimezone(tz)))
            continue

        scalars: dict[str, Any] = {}
        for name in (
            "spot",
            "underlying_last",
            "underlying_realtime",
            "publisher_stamped",
            "age_is_measured",
            "market_date",
        ):
            value = _single(col(name))
            if value is _MANY:
                inconsistent += 1
                value = None
            scalars[name] = value
        solved = sorted(v for v in col("solved_rate") if v is not None)
        measured = scalars["age_is_measured"]
        if measured is True:
            tier = "recorded"
        elif delay is not None and delay > 0:
            tier = "recorded_delayed"
        else:
            tier = "recorded_age_unknown"
        rows.append(
            BookRow(
                key=key,
                source=source,
                ingest_ts=ingest.astimezone(tz),
                data_age_s=float(data_age),
                assumed_delay_s=None if delay is None else float(delay),
                snapshot_ts=snapshot.astimezone(tz),
                fields={
                    "quotes": sub,
                    "n_quotes": sub.num_rows,
                    "solved_rate": statistics.median(solved) if solved else None,
                    "greeks_sources": tuple(sorted({v for v in col("greeks_source") if v})),
                    **scalars,
                },
                tier=tier,
            )
        )
    rows.sort(key=lambda r: (r.ingest_ts, r.key, r.source))
    return BookLoad(
        rows=tuple(rows),
        files_read=len(tables),
        skipped_files=tuple(skipped),
        unservable=tuple(unservable),
        inconsistent_scalars=inconsistent,
        quote_rows=table.num_rows,
    )


# --- the ledger (a mode=ro COPY only) --------------------------------------


def live_ledger_paths() -> tuple[Path, ...]:
    """Where the live bot's ledger lives, so it can be refused by name."""
    paths = [Path.home() / ".trading-bot" / "tbot.sqlite3"]
    data_dir = os.environ.get("TBOT_DATA_DIR")
    if data_dir:
        paths.append(Path(data_dir).expanduser() / "tbot.sqlite3")
    return tuple(paths)


def _is_live_ledger(path: Path) -> bool:
    resolved = path.resolve()
    for live in live_ledger_paths():
        if resolved == live.resolve():
            return True
        try:
            if live.exists() and path.exists() and os.path.samefile(path, live):
                return True
        except OSError:
            continue
    return False


def _ro_uri(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=ro"


def open_ledger_copy(path: str | os.PathLike[str]) -> sqlite3.Connection:
    """Open a COPY of the ledger, read-only.

    `mode=ro` at the SQLite layer and `query_only` on top. The live ledger's own
    path is refused by name (`LiveLedgerRefused`): a replay reads a copy, and a
    caller that hands over the live path has skipped the copy.
    """
    target = Path(path)
    if _is_live_ledger(target):
        raise LiveLedgerRefused(
            f"{target} is the live ledger; copy it with copy_live_ledger_readonly() and read the copy"
        )
    if not target.is_file():
        raise FileNotFoundError(f"ledger copy not found: {target}")
    conn = sqlite3.connect(_ro_uri(target), uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def copy_live_ledger_readonly(destination: str | os.PathLike[str]) -> Path:
    """The one sanctioned way to touch the live ledger: read it `mode=ro`
    through SQLite's backup API into `destination`, which must not exist and
    must not be the live ledger. The result is a single self-contained file (no
    WAL beside it), consistent as of the moment of the copy."""
    dest = Path(destination)
    if _is_live_ledger(dest):
        raise LiveLedgerRefused(f"{dest} is the live ledger; it is never a destination")
    if dest.exists():
        raise FileExistsError(f"{dest} exists; this never overwrites")
    source = live_ledger_paths()[-1]
    src = sqlite3.connect(_ro_uri(source), uri=True, timeout=30)
    try:
        out = sqlite3.connect(str(dest))
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    return dest


#: table -> (the column that stamps a row, every column holding a timestamp).
_LEDGER_STAMPS: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "decision": ("as_of", ("as_of", "recorded_at")),
    "fill": ("filled_at", ("filled_at", "touch_asof", "touch_lookup_at")),
    "rejection": ("as_of", ("as_of", "recorded_at")),
    "order_events": ("occurred_at", ("occurred_at", "recorded_at")),
    "signal_reading": ("cycle_at", ("cycle_at", "resolve_after", "recorded_at", "resolved_at")),
    "shadow_prediction": ("cycle_at", ("cycle_at", "resolve_after", "exit_at", "recorded_at")),
    "source_health_event": ("at", ("at", "last_success", "last_failure")),
    "news_item": ("recorded_at", ("published_ts", "recorded_at")),
}

#: the tables that describe what the bot already knew when a session began.
SEED_TABLES = ("decision", "fill", "order_events", "signal_reading", "shadow_prediction")

_SELECT: Mapping[str, str] = {
    "decision": (
        "SELECT d.*, c.occ_symbol AS occ_symbol FROM decision d "
        "LEFT JOIN option_contract c ON c.contract_id = d.contract_id"
    ),
    "fill": (
        "SELECT f.*, c.occ_symbol AS occ_symbol FROM fill f "
        "LEFT JOIN option_contract c ON c.contract_id = f.contract_id"
    ),
}


def _ledger_rows(
    conn: sqlite3.Connection,
    table: str,
    *,
    tz: dt.tzinfo,
    since: dt.datetime | None,
    until: dt.datetime,
) -> list[LedgerRow]:
    """Rows of `table` stamped in `[since, until)`, with every timestamp column
    parsed to an aware datetime (a naive one is an error), and the two derived
    columns the validation reads but the ledger does not store: `occ_symbol` (a
    join) and, for a fill, `side` (the sign of its quantity)."""
    stamp_col, stamp_cols = _LEDGER_STAMPS[table]
    sql = _SELECT.get(table, f"SELECT * FROM {table}")
    # Bounds are widened by a day for the SQL text comparison and the exact cut is
    # made after parsing: stored stamps are ISO strings and the comparison must
    # not decide a boundary on formatting.
    where = []
    params: list[str] = []
    if since is not None:
        where.append(f"{stamp_col} >= ?")
        params.append((since - dt.timedelta(days=1)).astimezone(dt.UTC).isoformat())
    where.append(f"{stamp_col} < ?")
    params.append((until + dt.timedelta(days=1)).astimezone(dt.UTC).isoformat())
    stamp_ref = {"decision": "d.", "fill": "f."}.get(table, "")
    text = sql + " WHERE " + " AND ".join(
        clause.replace(stamp_col, stamp_ref + stamp_col, 1) for clause in where
    )
    out: list[LedgerRow] = []
    for record in conn.execute(text, params):
        fields = dict(record)
        for name in stamp_cols:
            parsed = _as_aware(fields.get(name))
            fields[name] = None if parsed is None else parsed.astimezone(tz)
        at = fields[stamp_col]
        if at is None or (since is not None and at < since) or at >= until:
            continue
        if table == "decision":
            fields["limit"] = fields.get("limit_price")
            fields["side"] = str(fields.get("action", "")).lower()
        elif table == "fill":
            qty = fields.get("qty")
            fields["side"] = None if qty is None else ("sell" if qty < 0 else "buy")
        out.append(LedgerRow(table=table, at=at, fields=fields))
    out.sort(key=lambda r: r.at)
    return out


def _news_items(rows: Sequence[LedgerRow]) -> list[NewsItem]:
    items = []
    for row in rows:
        f = row.fields
        items.append(
            NewsItem(
                item_id=str(f["news_id"]),
                recorded_at=f["recorded_at"],
                published_ts=f.get("published_ts"),
                payload={
                    k: f.get(k)
                    for k in ("source", "origin_domain", "url", "title", "ts_kind", "ts_precision")
                },
            )
        )
    return sorted(items, key=lambda i: i.recorded_at)


def _health_events(rows: Sequence[LedgerRow]) -> list[HealthEvent]:
    """`healthy` is a success; `degraded` and `dead` are failures, and the
    recorded status rides along because "failure" alone cannot say which."""
    events = []
    for row in rows:
        status = str(row.fields.get("status", "")).lower()
        events.append(
            HealthEvent(
                source=str(row.fields["source"]),
                at=row.at,
                kind="success" if status == "healthy" else "failure",
                status=status or None,
            )
        )
    return sorted(events, key=lambda e: e.at)


# --- gaps ------------------------------------------------------------------


def _td(seconds: float) -> dt.timedelta:
    return dt.timedelta(seconds=seconds)


def detect_recording_gaps(
    cycle_stamps: Sequence[dt.datetime],
    summaries: Sequence[SummaryReading],
    book: Sequence[BookRow],
    *,
    window_open: dt.datetime,
    window_close: dt.datetime,
    tolerances: SessionTolerances,
) -> list[RecordingGap]:
    """Every hole in the session's recording that is beyond the design's tolerance.

    1. `cycle_stamps`: consecutive cycles (with the session's open and close as
       the ends) further apart than `max_gap_s`. The bot ran a cycle a minute;
       a longer silence means cycles are missing from what was recorded.
    2. `book_missing`: a cycle whose log line reports a chain (`chain N`, N > 0)
       for which no recorded book was visible at the cycle's stamp. Live had a
       book; the recording cannot serve one. (A cycle the log reports as
       `chain 0` is NOT a gap: live had none either.)
    3. `book_stale`: such a cycle whose newest visible book is older than
       `max_book_age_s`. An older-than-live book inside that bound is the
       delayed vendor's normal re-serve (F2) and errs in the pessimistic
       direction, so it is not a gap.
    4. `log_summary_missing`: checks 2 and 3 need the log's summary line for the
       cycle. A stretch of cycles with no readable summary, longer than
       `max_gap_s`, is a stretch on which they were not run; it is refused
       rather than passed vacuously.
    """
    gaps: list[RecordingGap] = []
    rth = [s for s in cycle_stamps if window_open <= s <= window_close]
    edge = [window_open, *rth, window_close]
    for earlier, later in itertools.pairwise(edge):
        seconds = (later - earlier).total_seconds()
        if seconds > tolerances.max_gap_s:
            gaps.append(
                RecordingGap(
                    "cycle_stamps",
                    earlier,
                    later,
                    seconds,
                    f"{seconds:.0f}s with no recorded cycle between {earlier:%H:%M:%S} and "
                    f"{later:%H:%M:%S} (tolerance {tolerances.max_gap_s:.0f}s)",
                )
            )
    by_at = {s.at: s for s in summaries}
    # 2b. `log_summary_missing`: the book checks below are driven by the log's
    # per-cycle summary (`chain N`). A cycle with no readable summary is a cycle the
    # book cannot be checked on -- and a session whose log gave NO summaries (an era
    # whose lines carry no date, or a log that was rotated away) would otherwise skip
    # the checks entirely and load with a hole in its book served as current. So the
    # unchecked stretch is held to the same tolerance as a missing cycle: longer than
    # `max_gap_s` between two checked cycles (the session's open and close being the
    # ends) is refused, never waved through.
    if any(stamp not in by_at for stamp in rth):
        checked = [stamp for stamp in rth if stamp in by_at]
        for earlier, later in itertools.pairwise([window_open, *checked, window_close]):
            seconds = (later - earlier).total_seconds()
            if seconds > tolerances.max_gap_s:
                gaps.append(
                    RecordingGap(
                        "log_summary_missing",
                        earlier,
                        later,
                        seconds,
                        f"{seconds:.0f}s with no readable log summary between {earlier:%H:%M:%S} "
                        f"and {later:%H:%M:%S} (tolerance {tolerances.max_gap_s:.0f}s), so the "
                        f"recorded book cannot be checked against what the bot logged it saw",
                    )
                )
    missing: list[dt.datetime] = []
    stale: list[dt.datetime] = []
    for stamp in rth:
        summary = by_at.get(stamp)
        if summary is None or summary.chain <= 0:
            continue
        served = serve_book_at(book, stamp).served
        if served is None:
            missing.append(stamp)
        elif (stamp - served.ingest_ts).total_seconds() > tolerances.max_book_age_s:
            stale.append(stamp)
    for kind, cycles, what in (
        ("book_missing", missing, "had a chain in the log but no recorded book visible"),
        (
            "book_stale",
            stale,
            f"had a chain in the log but the newest recorded book was over "
            f"{tolerances.max_book_age_s:.0f}s old",
        ),
    ):
        if cycles:
            lagged = [
                r
                for r in book
                if r.visible_from is None
                and _td(0) < r.ingest_ts - cycles[0] <= _td(tolerances.cycle_seconds)
            ]
            hint = (
                f"; a book read WAS ingested {(lagged[0].ingest_ts - cycles[0]).total_seconds():.1f}s "
                f"after the first of these cycles' stamp (this source's ingest_ts is not the cycle "
                f"clock), so book_visibility='{BOOK_VISIBILITY_CYCLE}' would serve it"
                if lagged
                else ""
            )
            gaps.append(
                RecordingGap(
                    kind,
                    cycles[0],
                    cycles[-1],
                    None,
                    f"{len(cycles)} cycle(s) from {cycles[0]:%H:%M:%S} to {cycles[-1]:%H:%M:%S} "
                    f"{what}{hint}",
                )
            )
    return gaps


# --- the loaded session -----------------------------------------------------


@dataclasses.dataclass(frozen=True)
class LoadedSession:
    """One recorded session, in the harness's own input structures.

    Everything is point-in-time by construction of the accessors, not by the
    caller's care: `book_at`, `quote_at`, `bars_at`, `minute_closes_at` and
    `news_at` serve only what had been recorded by `at`.
    """

    session_date: dt.date
    window_open: dt.datetime
    window_close: dt.datetime
    tolerances: SessionTolerances
    cycle_stamps: tuple[dt.datetime, ...]
    book: tuple[BookRow, ...]
    summaries: tuple[SummaryReading, ...]
    spot: tuple[SpotReading, ...]
    pyth: tuple[PythReading, ...]
    drive: tuple[DriveReading, ...]
    ingest_durations: tuple[IngestDuration, ...]
    news: tuple[NewsItem, ...]
    health: tuple[HealthEvent, ...]
    health_recorded: bool
    ledger: tuple[LedgerRow, ...]  # this session's own rows, every table
    seed_rows: tuple[LedgerRow, ...]  # what the bot knew before it, SEED_TABLES only
    bars: tuple[Bar, ...]
    #: did the rebuilt bars' opening print equal the official open the bot logged?
    #: `None` when the bot logged none to check against (unchecked, not verified).
    bars_open_verified: bool | None
    minute_closes: tuple[MinuteClose, ...]
    solved_rate: float | None
    provenance: Mapping[str, Any]
    _summary_by_at: Mapping[dt.datetime, SummaryReading] = dataclasses.field(repr=False)

    def summary_at(self, at: dt.datetime) -> SummaryReading | None:
        return self._summary_by_at.get(at)

    def book_at(self, at: dt.datetime) -> BookReadOutcome:
        """§3.2: the newest visible single-source key, unless the log says live
        itself had no chain that cycle (`chain 0`), in which case live's own
        failure is reproduced."""
        summary = self.summary_at(at)
        if summary is not None and summary.chain <= 0:
            return BookReadOutcome(served=None, reason="log_shows_chain_0")
        return serve_book_at(self.book, at)

    def quote_at(self, at: dt.datetime) -> ServedQuote | None:
        return serve_quote_at(self.spot, at)

    def bars_at(self, at: dt.datetime, *, allow_unverified_open: bool = False) -> BarsOutcome:
        """§3.3 tier 2, the only tier this loader can build for a session the
        vendor capture does not cover: five-minute bars rebuilt from the logged
        stockanalysis prints, closed bars only, tier stamped.

        If the rebuilt opening print disagrees with the official open the bot
        logged, the fallback has failed the check §3.3 makes it pass ("the one that
        passes V7 is used") and neither tier is available: no bars are served
        (tier 3), never the wrong ones. `allow_unverified_open` is for measuring
        exactly that failure, not for feeding an arm."""
        if self.bars_open_verified is False and not allow_unverified_open:
            return BarsOutcome(bars=(), tier=None)
        return serve_bars_at(at, logged_quotes=self.bars)

    def minute_closes_at(self, at: dt.datetime) -> list[MinuteClose]:
        """Minute closes whose minute has ENDED by `at` (RL-1): a minute stamped
        by its open is knowable only from `start + 60s`."""
        return serve_minute_closes_at(self.minute_closes, at)

    def news_at(self, at: dt.datetime) -> list[NewsItem]:
        return serve_news_at(self.news, at, cycle_seconds=self.tolerances.cycle_seconds)

    def rows(self, table: str) -> list[LedgerRow]:
        return [r for r in self.ledger if r.table == table]

    def live_buy_decisions(self) -> list[LedgerRow]:
        """The `decision` rows that are BUYS -- what V3 matches replayed buys
        against. `decision` also holds sells, holds and reviews; counting those
        as buys would fail a perfect replay for the wrong reason."""
        return [r for r in self.rows("decision") if r.fields.get("side") == "buy"]

    def live_sell_fills(self) -> list[LedgerRow]:
        return [r for r in self.rows("fill") if r.fields.get("side") == "sell"]

    def describe(self) -> dict[str, Any]:
        """A JSON-able summary: counts, tiers and the provenance that travels
        with every result."""
        return {
            "session_date": self.session_date.isoformat(),
            "window": [self.window_open.isoformat(), self.window_close.isoformat()],
            "cycle_stamps": len(self.cycle_stamps),
            "book_reads": len(self.book),
            "summaries": len(self.summaries),
            "spot_prints": len(self.spot),
            "pyth_prints": len(self.pyth),
            "drive_readings": len(self.drive),
            "news_items": len(self.news),
            "health_events": len(self.health),
            "bars": len(self.bars),
            "ledger_rows": {
                t: len(self.rows(t)) for t in sorted({r.table for r in self.ledger})
            },
            "live_buy_decisions": len(self.live_buy_decisions()),
            "live_sell_fills": len(self.live_sell_fills()),
            "solved_rate": self.solved_rate,
            "provenance": _jsonable(self.provenance),
        }


def serve_minute_closes_at(
    closes: Sequence[MinuteClose], at: dt.datetime, *, interval_s: float = 60.0
) -> list[MinuteClose]:
    """RL-1 in one line: gate on `start + interval <= at`, never `start <= at`.
    A minute stamped by its OPEN is still forming for the whole minute."""
    span = dt.timedelta(seconds=interval_s)
    return [c for c in closes if c.start + span <= at]


def minute_closes_from_prints(
    prints: Sequence[tuple[dt.datetime, float]], *, tz: dt.tzinfo = ET
) -> list[MinuteClose]:
    """The last print inside each minute, stamped with the minute's open. A
    minute with no print has no close: it is absent, never filled forward."""
    last: dict[dt.datetime, tuple[dt.datetime, float]] = {}
    for stamp, price in prints:
        minute = stamp.astimezone(tz).replace(second=0, microsecond=0)
        if minute not in last or stamp >= last[minute][0]:
            last[minute] = (stamp, price)
    return [MinuteClose(start=m, close=p) for m, (_, p) in sorted(last.items())]


def _rebase_to_ingesting_cycle(
    rows: Sequence[BookRow], cycle_stamps: Sequence[dt.datetime], *, within: dt.timedelta
) -> tuple[tuple[BookRow, ...], int]:
    """Make each read visible from the cycle that made it: the newest cycle stamp at
    or before `ingest_ts`, if the read falls within `within` of it. A read further
    than that from any earlier stamp happened between cycles and stays visible
    only from its own `ingest_ts`. Returns the rows and how many were moved."""
    ordered = sorted(cycle_stamps)
    out: list[BookRow] = []
    moved = 0
    for row in rows:
        i = bisect.bisect_right(ordered, row.ingest_ts) - 1
        if i >= 0 and ordered[i] < row.ingest_ts and row.ingest_ts - ordered[i] <= within:
            out.append(dataclasses.replace(row, visible_from=ordered[i]))
            moved += 1
        else:
            out.append(row)
    return tuple(out), moved


def _snapper(cycle_stamps: Sequence[dt.datetime], tolerance_s: float = 1.0):
    """Map a second-precision log stamp to the µs cycle stamp it names (§3.1: "a
    log stamp within 1 s of a µs stamp is replaced by that stamp"). Without this
    a logged reading and its replayed cycle differ by a fraction of a second and
    never pair, so V1/V2/V7 would compare nothing."""
    ordered = sorted(cycle_stamps)
    tol = dt.timedelta(seconds=tolerance_s)

    def snap(stamp: dt.datetime) -> dt.datetime:
        i = bisect.bisect_left(ordered, stamp)
        near = [ordered[j] for j in (i - 1, i) if 0 <= j < len(ordered)]
        near = [c for c in near if abs(c - stamp) <= tol]
        return min(near, key=lambda c: abs(c - stamp)) if near else stamp

    return snap


def load_session(
    session_date: dt.date,
    *,
    book_root: str | os.PathLike[str],
    ledger_copy: str | os.PathLike[str],
    log_path: str | os.PathLike[str],
    tolerances: SessionTolerances | None = None,
    book_visibility: str = BOOK_VISIBILITY_STRICT,
    tz: dt.tzinfo = ET,
) -> LoadedSession:
    """Turn one recorded session into the harness's input structures.

    Sources: the option-book parquet under `book_root`, a `mode=ro` COPY of the
    ledger at `ledger_copy` (the live path is refused), and the bot's log at
    `log_path`. Raises `SessionRecordingGap` when the recording has holes beyond
    the design's tolerance; it never fills one.

    `book_visibility` is how a book read becomes visible to a cycle:

    - `"ingest_ts"` (default, the design's §3.2 rule): only from its own recorded
      `ingest_ts`. Exact for the delayed Cboe book, whose `ingest_ts` IS the cycle
      clock (F1, measured exact on 2026-09-25).
    - `"ingesting_cycle"` (opt-in): from the stamp of the cycle that made the read,
      when the read falls within one cycle after it. The Webull chain is read
      seconds after its cycle's stamp (median +5.65 s on 2026-09-28), so the strict
      rule can never serve it to the cycle that used it -- including the first
      cycle of the day, which then has no book at all. This is what live's cycle
      saw, and it is the assumption the caller must choose knowingly; the policy
      and how many reads it moved are written into the provenance.
    """
    if book_visibility not in (BOOK_VISIBILITY_STRICT, BOOK_VISIBILITY_CYCLE):
        raise ValueError(f"unknown book_visibility {book_visibility!r}")
    tolerances = tolerances or SessionTolerances()
    window_open, window_close = session_window(session_date, tz=tz)
    window_end = window_close + SESSION_TAIL
    day_start = dt.datetime.combine(session_date, dt.time(0), tzinfo=tz)
    day_end = day_start + dt.timedelta(days=1)

    log = parse_session_log(log_path, session_date, tz=tz)
    book = load_book_rows(book_root, session_date, tz=tz)

    conn = open_ledger_copy(ledger_copy)
    try:
        session_tables = (
            "decision", "fill", "rejection", "order_events", "signal_reading",
            "shadow_prediction", "source_health_event",
        )  # fmt: skip
        ledger = [
            row
            for table in session_tables
            for row in _ledger_rows(conn, table, tz=tz, since=day_start, until=day_end)
        ]
        seed = [
            row
            for table in SEED_TABLES
            for row in _ledger_rows(conn, table, tz=tz, since=None, until=day_end)
        ]
        news_rows = _ledger_rows(
            conn, "news_item", tz=tz, since=window_open - dt.timedelta(hours=4), until=window_end
        )
        # Was health being recorded BY THE END OF THIS SESSION'S DAY? The count runs
        # up to `day_end`, never past it: the recorder started on 9/19 (F9), so an
        # event stamped the next morning says nothing about 9/18, and counting it
        # called an unrecorded day recorded (a modelled input quoted as recorded).
        health_seen = len(
            _ledger_rows(conn, "source_health_event", tz=tz, since=None, until=day_end)
        )
    finally:
        conn.close()

    # Cycle stamps: the engine's own clock. Book ingest stamps are NOT added: they
    # equal the cycle clock for the delayed vendors (F1) but sit seconds after it
    # for the Webull chain (measured on 2026-09-28), and adding them would turn
    # one cycle into two.
    clock_tables = {"decision", "rejection", "signal_reading", "shadow_prediction"}
    micro = [
        r.at for r in ledger if r.table in clock_tables and window_open <= r.at <= window_end
    ]
    logged = [s.at for s in log.summaries if window_open <= s.at <= window_end]
    cycle_stamps = merge_cycle_stamps(micro, logged)
    snap = _snapper(cycle_stamps)

    def in_window(stamp: dt.datetime) -> bool:
        return window_open <= stamp <= window_end

    summaries = tuple(
        dataclasses.replace(s, at=snap(s.at)) for s in log.summaries if in_window(s.at)
    )
    spot = tuple(
        dataclasses.replace(s, at=snap(s.at)) for s in log.spot if in_window(s.logged_at or s.at)
    )
    pyth = tuple(
        dataclasses.replace(p, at=snap(p.at)) for p in log.pyth if in_window(p.logged_at or p.at)
    )
    drive = tuple(dataclasses.replace(d, at=snap(d.at)) for d in log.drive if in_window(d.at))

    ledger_ingest = [
        IngestDuration(at=r.at, seconds=float(m.group("seconds")))
        for r in ledger
        if r.table == "rejection"
        and r.fields.get("rule_code") == "INGEST_SLOW"
        and (m := _INGEST_DURATION_RE.search(str(r.fields.get("detail") or "")))
    ]
    ingest_durations = tuple(
        sorted(
            [dataclasses.replace(d, at=snap(d.at)) for d in log.ingest_durations if in_window(d.at)]
            + [dataclasses.replace(d, at=snap(d.at)) for d in ledger_ingest],
            key=lambda d: d.at,
        )
    )

    book_rows = book.rows
    rebased = 0
    if book_visibility == BOOK_VISIBILITY_CYCLE:
        book_rows, rebased = _rebase_to_ingesting_cycle(
            book.rows, cycle_stamps, within=dt.timedelta(seconds=tolerances.cycle_seconds)
        )

    gaps = detect_recording_gaps(
        cycle_stamps,
        summaries,
        book_rows,
        window_open=window_open,
        window_close=window_close,
        tolerances=tolerances,
    )
    # An unservable snapshot only matters if it could have been served during the
    # session (or if its stamp is unknown, which cannot be shown to be outside it).
    in_rth_unservable = [
        item
        for item in book.unservable
        if item[2] is None or window_open <= item[2] <= window_end
    ]
    if in_rth_unservable:
        gaps.append(
            RecordingGap(
                "book_snapshot_unservable",
                None,
                None,
                None,
                f"{len(in_rth_unservable)} snapshot(s) lack a recorded age or stamp, "
                f"first: {in_rth_unservable[0]}",
            )
        )
    if gaps:
        raise SessionRecordingGap(session_date, gaps)

    prints = [(s.logged_at or s.at, s.price) for s in spot if s.source == "stockanalysis"]
    bars = tuple(rebuild_bars_from_logged_quotes(prints, session_open=window_open))
    rebuilt_open = bars[0].open if bars and bars[0].start == window_open else None
    if log.official_open is None:
        bars_open_verified: bool | None = None
    else:
        bars_open_verified = (
            rebuilt_open is not None and abs(rebuilt_open - log.official_open) < 0.005
        )
    minute_closes = tuple(minute_closes_from_prints(prints, tz=tz))

    news = tuple(_news_items(news_rows))
    health_rows = [r for r in ledger if r.table == "source_health_event"]
    health = tuple(_health_events(health_rows))
    solved = session_solved_rate(book_rows)

    provenance = _session_provenance(
        book=book,
        log=log,
        ledger=ledger,
        cycle_stamps=cycle_stamps,
        window=(window_open, window_close),
        bars=bars,
        health_recorded=health_seen > 0,
        spot=spot,
        book_rows=book_rows,
    )
    provenance["bars"]["open_check"] = {
        "logged_official_open": log.official_open,
        "rebuilt_open": rebuilt_open,
        "verified": bars_open_verified,
    }
    provenance["book"]["visibility"] = book_visibility
    provenance["book"]["reads_moved_to_their_cycle"] = rebased
    return LoadedSession(
        session_date=session_date,
        window_open=window_open,
        window_close=window_close,
        tolerances=tolerances,
        cycle_stamps=tuple(cycle_stamps),
        book=book_rows,
        summaries=summaries,
        spot=spot,
        pyth=pyth,
        drive=drive,
        ingest_durations=ingest_durations,
        news=news,
        health=health,
        health_recorded=health_seen > 0,
        ledger=tuple(ledger),
        seed_rows=tuple(seed),
        bars=bars,
        bars_open_verified=bars_open_verified,
        minute_closes=minute_closes,
        solved_rate=solved,
        provenance=provenance,
        _summary_by_at={s.at: s for s in summaries},
    )


def _session_provenance(
    *,
    book: BookLoad,
    log: ParsedLog,
    ledger: Sequence[LedgerRow],
    cycle_stamps: Sequence[dt.datetime],
    window: tuple[dt.datetime, dt.datetime],
    bars: Sequence[Bar],
    health_recorded: bool,
    spot: Sequence[SpotReading],
    book_rows: Sequence[BookRow],
) -> dict[str, Any]:
    """The tiers that travel with every result (CLAUDE.md §5: "tiers are never
    blended; modelled prices are never quoted as recorded ones")."""
    open_, close = window
    in_rth = [r for r in book_rows if open_ <= r.ingest_ts <= close]
    sources: dict[str, int] = {}
    tiers: dict[str, int] = {}
    greeks: dict[str, int] = {}
    for row in in_rth:
        sources[row.source] = sources.get(row.source, 0) + 1
        tiers[row.tier] = tiers.get(row.tier, 0) + 1
        for g in row.fields.get("greeks_sources", ()):
            greeks[g] = greeks.get(g, 0) + 1

    # Is `ingest_ts` the cycle's own clock (F1)? Measured per source, not assumed.
    clock = sorted(cycle_stamps)
    offsets: dict[str, list[float]] = {}
    for row in in_rth:
        i = bisect.bisect_left(clock, row.ingest_ts)
        near = [clock[j] for j in (i - 1, i) if 0 <= j < len(clock)]
        if near:
            nearest = min(near, key=lambda c: abs(c - row.ingest_ts))
            offsets.setdefault(row.source, []).append(
                (row.ingest_ts - nearest).total_seconds()
            )
    ingest_clock = {
        src: {
            "n": len(vals),
            "median_offset_s": statistics.median(vals),
            "exact_matches": sum(1 for v in vals if v == 0),
            "is_cycle_clock": all(v == 0 for v in vals),
        }
        for src, vals in offsets.items()
    }
    venues: dict[str, int] = {}
    for row in ledger:
        if row.table == "fill":
            venue = str(row.fields.get("venue"))
            venues[venue] = venues.get(venue, 0) + 1
    rth_cycles = [c for c in clock if open_ <= c <= close]
    spacing = [(b - a).total_seconds() for a, b in itertools.pairwise(rth_cycles)]
    return {
        "cycles": {
            "n": len(rth_cycles),
            "median_spacing_s": statistics.median(spacing) if spacing else None,
            "max_spacing_s": max(spacing) if spacing else None,
        },
        "book": {
            "tier_by_snapshot": tiers,
            "sources": sources,
            "mixed_sources": len(sources) > 1,
            "greeks_sources": greeks,
            "ingest_clock": ingest_clock,
            "files_read": book.files_read,
            "quote_rows": book.quote_rows,
            "inconsistent_scalars": book.inconsistent_scalars,
        },
        "spot": {
            "tier": "logged",
            "source": "stockanalysis",
            "prints": len(spot),
            "no_live_spot_lines": log.counts["no_live_spot_lines"],
        },
        "bars": {
            "tier": "reconstructed_from_log" if bars else None,
            "n": len(bars),
            "note": "highs and lows are under-sampled from ~60s prints",
        },
        "ledger": {"tier": "recorded", "fill_venues": venues},
        "news": {"tier": "recorded_first_seen"},
        "health": {"tier": "recorded" if health_recorded else "unrecorded"},
        "log": {
            **dict(log.counts),
            "unattached_in_window": sum(1 for t in log.unattached if open_ <= t <= close),
        },
    }


# --- entry point ----------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m research.controlled_replay.inputs 2026-09-25 --book-root ...
    --ledger-copy ... --log ...`: load one recorded session and print its
    summary. Exit 0 loaded, 2 refused (a recording gap, or the live ledger)."""
    import argparse

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("session_date", type=dt.date.fromisoformat)
    parser.add_argument("--book-root", required=True)
    parser.add_argument("--ledger-copy", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument(
        "--book-visibility",
        choices=(BOOK_VISIBILITY_STRICT, BOOK_VISIBILITY_CYCLE),
        default=BOOK_VISIBILITY_STRICT,
        help="how a book read becomes visible to a cycle (see load_session)",
    )
    args = parser.parse_args(argv)
    try:
        session = load_session(
            args.session_date,
            book_root=args.book_root,
            ledger_copy=args.ledger_copy,
            log_path=args.log,
            book_visibility=args.book_visibility,
        )
    except (SessionRecordingGap, LiveLedgerRefused) as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(json.dumps(session.describe(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
