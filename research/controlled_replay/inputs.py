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

Every function here is PURE: no wall clock, no file, no network, no live
ledger. §3.7 (the ReplayBroker) and the arm process/isolation machinery
belong to groups G2 and G3, not here. This module never imports `tbot`,
so the orchestrator that eventually drives both arms is not pinned to
either arm's code (§8 layout).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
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
    assumed_delay_s: float
    snapshot_ts: dt.datetime
    fields: Mapping[str, Any] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class ServedSnapshot:
    key: str
    source: str
    ingest_ts: dt.datetime
    data_age_s: float
    assumed_delay_s: float
    snapshot_ts: dt.datetime
    tier: str
    fields: Mapping[str, Any]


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
    visible = [r for r in rows if r.ingest_ts <= at]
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
                tier="recorded_delayed",
                fields=dict(row.fields),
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
    at: dt.datetime  # the log line's own stamp
    price: float
    source: str = "stockanalysis"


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
    published_ts: dt.datetime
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
        if item.recorded_at <= floor_recorded and item.published_ts >= floor_published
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

_SUMMARY_RE = re.compile(
    r"level[=\s]+(?P<level>L\d+).*?"
    r"news\s+(?P<news_n>\d+)/(?P<news_m>\d+).*?"
    r"chain\s+(?P<chain>\d+).*?"
    r"cand\s+(?P<cand>\d+)"
    r"(?P<orders>.*\bORDERS\b.*)?",
    re.IGNORECASE,
)

_SPOT_RE = re.compile(
    r"spot:\s*stockanalysis\s*\$(?P<sa>[-\d.]+),\s*pyth\s*\$(?P<pyth>[-\d.]+)"
    r"\s*\+/-\$(?P<pyth_conf>[-\d.]+)",
    re.IGNORECASE,
)

_DRIVE_RE = re.compile(
    r"opening drive\s*(?P<sign>[+-]?)(?P<pct>[\d.]+)%\s*from the open",
    re.IGNORECASE,
)

_INGEST_DURATION_RE = re.compile(r"chain took\s*(?P<seconds>[\d.]+)s", re.IGNORECASE)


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
    return SummaryReading(
        at=line.at,
        level=match.group("level"),
        news_seen=int(match.group("news_n")),
        news_total=int(match.group("news_m")),
        chain=int(match.group("chain")),
        cand=int(match.group("cand")),
        has_orders=bool(match.group("orders")),
    )


def parse_spot_line(line: LogLine) -> SpotReading | None:
    """Parses `spot: stockanalysis $X, pyth $Y +/-$Z` (F7). Only the
    stockanalysis print is used to build §3.4's `SpotReading`; the Pyth
    figure belongs to the recorded rotation source, not this reader."""
    if line.at is None:
        return None
    match = _SPOT_RE.search(line.raw)
    if not match:
        return None
    return SpotReading(at=line.at, price=float(match.group("sa")), source="stockanalysis")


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

#: table -> {stamp_field, reset_fields}: which fields must be reset to
#: unresolved when the row's own resolution happened at or after T0
#: ("lessons are point-in-time gated", CLAUDE.md §5).
RESOLUTION_FIELDS: Mapping[str, Mapping[str, Any]] = {
    "signal_reading": {
        "stamp_field": "resolved_at",
        "reset_fields": ("resolved_at", "resolution", "resolution_reason"),
    },
    "shadow_prediction": {
        "stamp_field": "outcome_at",
        "reset_fields": ("outcome_at", "outcome"),
    },
}

#: fills booked on this venue never happened (the 9/22 simulator wiring
#: fault, F14/F18) and must never be seeded as if they were real.
_PHANTOM_VENUES = frozenset({"simulator"})

#: tables whose rows carry a `venue` that a phantom check and relabel apply to.
_VENUE_BEARING_TABLES = frozenset({"fill", "order"})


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
        if spec is not None:
            resolved_at = fields.get(spec["stamp_field"])
            if resolved_at is not None and resolved_at >= t0:
                for reset_field in spec["reset_fields"]:
                    fields[reset_field] = None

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
