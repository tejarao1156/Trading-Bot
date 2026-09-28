"""The recorder, the report and the view of the watch-only pre-market call
(DESIGN-premarket-predictor 2026-09-28, sections 4, 7, 9 and 10).

**Watch-only.** This module never places, cancels, sizes, limits, admits or
refuses anything, and nothing in the trading path reads what it writes. Its
imports are the proof and a test pins them (design section 8): no broker, risk,
engine, money, decision, signal desk, learning loop, calibration, promotion,
earned, reading prior, learned rate, shadow, model or agent module. It writes
one table, ``premarket_call``, and reads ``gex_levels``.

**Three parts, one purpose.**

* :class:`PremarketRecorder` -- given read-only *providers* and never given the
  broker, the engine or the risk engine. ``run(at)`` is called once per cycle,
  after the tick, and **never raises**: a failing stage is recorded (logged, and
  kept on the row) and the loop carries on. It calls the gap provider only in
  the five pre-open cycles, and the bars provider only while grading, with a
  backoff.
* :func:`analyze` / :func:`build_report` -- the 30-call floor, the three
  pre-registered looks, the base rate and the break-even, all through
  :func:`tbot.learning.evidence.admits`. **Below the floor a performance figure
  is a count with no rate**; process figures (call rate, reasons, lead times,
  outage streaks, the projected date of the next look) describe the recorder,
  not the market, and are always shown.
* :func:`build_view` -- the read-only state a dashboard serves, computed against
  the calendar at request time from the rows alone.

**Not wired.** ``tbot.app`` does not construct the recorder yet; that is build
group PM-C, and the ``# pending PM-C`` lines in
``scripts/dead_symbols_baseline.txt`` say so. With nothing calling it the bot
behaves exactly as before.

**Replay is pure.** With no provider built the recorder records
``no_usable_gap`` / ``missed`` / ``expired_unscored`` and never touches the
network; it never calls a model.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import sqlite3
import statistics
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from tbot.compute import premarket as pm
from tbot.compute.polarity import direction_for_cluster
from tbot.compute.premarket import (
    BarsRead,
    EventMark,
    GapQuote,
    GexRow,
    NewsFeedState,
    NewsVote,
)
from tbot.compute.timeto import market_date
from tbot.data.news import score_cluster
from tbot.learning.evidence import MIN_INDEPENDENT, Claim, _wilson_lower, _z_for, admits
from tbot.market_calendar import ET, Session, session_for
from tbot.storage import premarket_call as store

log = logging.getLogger(__name__)

__all__ = [
    "HYPOTHESES_TESTED",
    "PROCESS_LABEL",
    "WATCH_ONLY_SENTENCE",
    "ClaimResult",
    "LookVerdict",
    "OutageStreak",
    "PremarketRecorder",
    "PremarketReport",
    "PremarketView",
    "ProcessStats",
    "analyze",
    "boot_line",
    "build_report",
    "build_view",
    "outage_streak",
    "votes_from_clusters",
]

SYMBOL = "TSLA"

HYPOTHESES_TESTED = 2 * len(pm.LOOKS)
"""k: two claims (the rule and its mirror) times the scheduled looks."""

PROCESS_LABEL = "process measurement, not a finding"
WATCH_ONLY_SENTENCE = "Never places, sizes or blocks a trade."

_MAX_PENDING_PER_CYCLE = 5

REASON_WORDS = {
    "follow_gap": "followed the pre-market gap; no overnight news opposed it",
    "no_usable_gap": "no usable pre-market gap",
    "news_unknown": "overnight news health unknown",
    "small_gap": "gap smaller than the pre-registered minimum",
    "news_disagrees": "overnight news opposed the gap",
    "no_cycle_in_window": "no cycle evaluated the rule before the open",
}


# ---------------------------------------------------------------- providers

GapProvider = Callable[[dt.datetime], "GapQuote | None"]
BarsProvider = Callable[[Session, dt.datetime], "BarsRead | None"]
ClustersProvider = Callable[[], Sequence[Any]]
NewsHealthProvider = Callable[[], "Sequence[NewsFeedState] | None"]
EventsProvider = Callable[[dt.datetime, dt.datetime], Sequence[Any]]


def votes_from_clusters(clusters: Sequence[Any], at: dt.datetime) -> list[NewsVote]:
    """Each cluster as the rule sees it: direction from the single resolver and
    the **pre-ceiling** confidence.

    ``ceiling=1.0`` on purpose: the capability ladder sits at L0 through every
    overnight close, where its ceiling is 0.0, and would zero every headline
    (``test_the_capability_ceiling_zeroed_every_overnight_headline``). The
    ceiling caps what the bot may *trade*; it is not a measure of evidence.

    Read-only: clusters are read, never sorted, filtered in place or edited. A
    cluster that cannot be read is skipped, not fatal.
    """
    votes: list[NewsVote] = []
    for cluster in list(clusters):
        try:
            votes.append(NewsVote(
                cluster_id=str(cluster.cluster_id),
                direction=str(direction_for_cluster(cluster)),
                confidence=float(score_cluster(cluster, at, ceiling=1.0).confidence),
                first_seen=cluster.first_seen,
                social=bool(cluster.is_social_only)))
        except Exception as exc:
            log.debug("premarket: cluster skipped: %s", exc)
    return votes


# ------------------------------------------------------------------ recorder

class PremarketRecorder:
    """Writes the morning's call and grades it. Watch-only; never raises.

    Holds no state that matters across a restart: the rows are on disk and keyed
    by market date. The one thing kept in memory is the last error per date, so a
    morning the recorder could not write is still explained by its ``missed`` row.
    """

    def __init__(self, conn: sqlite3.Connection, *, symbol: str = SYMBOL,
                 gap: GapProvider | None = None,
                 bars: BarsProvider | None = None,
                 clusters: ClustersProvider | None = None,
                 news_health: NewsHealthProvider | None = None,
                 events: EventsProvider | None = None) -> None:
        self._conn = conn
        self.symbol = symbol
        self._gap = gap
        self._bars = bars
        self._clusters = clusters
        self._news_health = news_health
        self._events = events
        self._errors: dict[dt.date, str] = {}

    # ---------------------------------------------------------------- cycle
    def run(self, at: dt.datetime) -> tuple[str, ...]:
        """One cycle. Returns what it did, for logs and tests. Never raises."""
        actions: list[str] = []
        try:
            if at.tzinfo is None:
                log.error("premarket: refusing a naive cycle clock %r", at)
                return ()
            day = market_date(at)
            session = session_for(day)
            if session is not None:
                try:
                    actions.extend(self._call_step(session, at))
                except Exception as exc:
                    self._errors[day] = f"{type(exc).__name__}: {exc}"[:300]
                    log.warning("premarket: call stage failed: %s", exc)
            try:
                actions.extend(self._grade_step(at))
            except Exception as exc:
                log.warning("premarket: grade stage failed: %s", exc)
        except Exception as exc:
            log.warning("premarket: cycle failed: %s", exc)
        return tuple(actions)

    # ------------------------------------------------------------- the call
    def _call_step(self, session: Session, at: dt.datetime) -> list[str]:
        start, open_ = pm.call_window(session)
        if at < start:
            return []
        day = session.date
        row = store.get_row(self._conn, day, self.symbol)
        if row is not None and row["rule_version"] != pm.RULE_VERSION:
            return []        # another study's row for this morning: not ours to touch
        if at < open_:
            if row is not None and (row["final"] or row["graded"]):
                return []
            return self._evaluate_and_write(session, at)
        # At or after the open nothing about a call may change (P3).
        if row is None:
            wrote = store.write_missed(
                self._conn, market_date=day, symbol=self.symbol,
                rule_version=pm.RULE_VERSION, params_json=pm.params_json(),
                session_open=session.open, session_close=session.close, at=at,
                last_error=self._errors.get(day))
            return ["missed"] if wrote else []
        if (not row["final"] and not row["graded"]
                and store.finalize_row(self._conn, market_date=day,
                                       symbol=self.symbol, at=at)):
            self._warn_on_outage(row["reason"])
            return ["finalized"]
        return []

    def _evaluate_and_write(self, session: Session, at: dt.datetime) -> list[str]:
        gap, news, gex, events, error = self._read_inputs(session, at)
        decision = pm.decide(gap, news)
        fields = _call_fields(decision, gap, news, gex, events,
                              error or self._errors.get(session.date))
        wrote = store.write_call(
            self._conn, market_date=session.date, symbol=self.symbol,
            rule_version=pm.RULE_VERSION, params_json=pm.params_json(),
            session_open=session.open, session_close=session.close,
            called_at=at, lead_s=pm.lead_seconds(session, at),
            final=decision.final, fields=fields)
        if not wrote:
            return []
        return [f"called:{decision.call}:{decision.reason}"]

    def _read_inputs(self, session: Session, at: dt.datetime):
        errors: list[str] = []

        quote: GapQuote | None = None
        gap_error: str | None = None
        if self._gap is not None:
            try:
                quote = self._gap(at)
            except Exception as exc:
                gap_error = f"provider error: {type(exc).__name__}"
                errors.append(f"gap {type(exc).__name__}: {exc}")
        gap = pm.read_gap(quote, session, at)
        if gap_error is not None:
            gap = replace(gap, why=gap_error)

        votes: list[NewsVote] | None = None
        if self._clusters is not None:
            try:
                votes = votes_from_clusters(self._clusters(), at)
            except Exception as exc:
                errors.append(f"clusters {type(exc).__name__}: {exc}")
        feeds: Sequence[NewsFeedState] | None = None
        if self._news_health is not None:
            try:
                feeds = self._news_health()
            except Exception as exc:
                errors.append(f"news health {type(exc).__name__}: {exc}")
        news = pm.read_news(votes, feeds, session, at)

        try:
            gex_rows = [row for row in (_gex_row(r) for r in store.gex_candidates(
                self._conn, pm.GEX_SOURCE)) if row is not None]
        except sqlite3.Error as exc:
            gex_rows = []
            errors.append(f"gex {type(exc).__name__}: {exc}")
        gex = pm.read_gex(gex_rows, session, at)

        events: list[EventMark] | None = None
        if self._events is not None:
            try:
                start = pm.news_window_start(session)
                if start is not None:
                    events = _event_marks(self._events(
                        start, session.open + dt.timedelta(minutes=15)))
            except Exception as exc:
                errors.append(f"events {type(exc).__name__}: {exc}")
        return gap, news, gex, events, ("; ".join(errors)[:300] if errors else None)

    def _warn_on_outage(self, reason: str) -> None:
        """The log half of the input-outage alarm (CC40), on the cycle that
        finalises an outage morning."""
        if reason not in pm.OUTAGE_REASONS:
            return
        try:
            streak = outage_streak(store.rows_for(
                self._conn, self.symbol, rule_version=pm.RULE_VERSION))
        except sqlite3.Error:
            return
        if streak is not None and streak.warn:
            log.warning(
                "premarket: %s for %d consecutive sessions since %s (%s)",
                streak.alarm, streak.length, streak.first_date, streak.last_why)

    # -------------------------------------------------------------- grading
    def _grade_step(self, at: dt.datetime) -> list[str]:
        actions: list[str] = []
        fetched = False
        rows = store.open_rows(self._conn, self.symbol, rule_version=pm.RULE_VERSION)
        for row in rows[:_MAX_PENDING_PER_CYCLE]:
            day = dt.date.fromisoformat(row["market_date"])
            session = session_for(day)
            if session is None:
                continue
            if at >= session.close:
                # A morning is never graded the next day (CC18).
                why = row["grade_why"]
                reason = why if why in ("missing_open_bar", "missing_end_bar") \
                    else "expired_unscored"
                if store.write_exclusion(self._conn, market_date=day,
                                         symbol=self.symbol, at=at, reason=reason):
                    actions.append(f"excluded:{reason}")
                continue
            if at < pm.grade_due_at(session):
                continue
            after = store.parse_iso(row["next_grade_after"])
            if after is not None and at < after:
                continue
            if fetched:
                continue                   # at most one bars request per cycle
            fetched = True
            actions.extend(self._grade_one(row, session, at))
        return actions

    def _grade_one(self, row: dict, session: Session, at: dt.datetime) -> list[str]:
        day = session.date
        outcome = pm.Outcome(False, "no series")
        source: str | None = None
        if self._bars is not None:
            try:
                got = self._bars(session, at)          # ONE series, ONE source
            except Exception as exc:
                got = None
                outcome = pm.Outcome(False, f"bars error: {type(exc).__name__}")
                log.warning("premarket: bars read failed: %s", exc)
            if got is not None:
                source = got.source
                outcome = pm.measure_outcome(got.series, session, at, symbol=self.symbol)
        if not outcome.graded:
            store.note_grade_attempt(
                self._conn, market_date=day, symbol=self.symbol,
                next_grade_after=at + dt.timedelta(seconds=pm.GRADE_RETRY_BACKOFF_S),
                why=outcome.why)
            return [f"pending:{outcome.why}"]
        before = _graded_call_count(store.rows_for(
            self._conn, self.symbol, rule_version=pm.RULE_VERSION))
        wrote = store.write_grade(
            self._conn, market_date=day, symbol=self.symbol, at=at,
            fields={"outcome_source": source, "open_price": outcome.open_price,
                    "first_close": outcome.first_close, "end_price": outcome.end_price,
                    "move": outcome.move, "move_tradeable": outcome.move_tradeable,
                    "cost_frac": outcome.cost_frac, "outcome": outcome.outcome,
                    "result": pm.result_for(row["call"], outcome.outcome)})
        if not wrote:
            return []
        self._signal_looks(before)
        return ["graded"]

    def _signal_looks(self, before: int) -> None:
        """One WARN line on the grading cycle that brings the count of graded
        calls to a look's threshold (CC44). Derived from the rows -- the count
        before and after this grade -- so a restart cannot repeat it."""
        try:
            report = build_report(self._conn, symbol=self.symbol)
        except sqlite3.Error:
            return
        if report is None:
            return
        for number, threshold in enumerate(pm.LOOKS, start=1):
            if before < threshold <= report.graded_calls:
                log.warning(
                    "premarket: look %d reached (n=%d), status %s; run "
                    "scripts/premarket_report.py",
                    number, report.graded_calls, report.status)


def _gex_row(record: dict) -> GexRow | None:
    stamp = store.parse_iso(record.get("snapshot_ts"))
    if stamp is None:
        return None
    return GexRow(snapshot_ts=stamp, source=record.get("source"),
                  oi_asof=record.get("oi_asof"),
                  zero_gamma_level=record.get("zero_gamma_level"),
                  call_wall=record.get("call_wall"), put_wall=record.get("put_wall"),
                  total_gex=record.get("total_gex"))


def _event_marks(events: Sequence[Any]) -> list[EventMark]:
    marks = []
    for e in events:
        when = getattr(e, "when", None)
        if when is None or when.tzinfo is None:
            continue
        marks.append(EventMark(name=str(getattr(e, "name", "")),
                               kind=str(getattr(e, "kind", "")), at=when,
                               confirmed=bool(getattr(e, "confirmed", False))))
    return marks


def _call_fields(decision: pm.Decision, gap: pm.GapReading, news: pm.NewsReading,
                 gex: pm.GexReading, events: list[EventMark] | None,
                 error: str | None) -> dict[str, Any]:
    detail = decision.detail
    return {
        "call": decision.call, "reason": decision.reason,
        "reason_detail": detail or None, "last_error": error,
        "gap": gap.gap, "gap_price": gap.price,
        "gap_price_at": store.iso_utc(gap.price_at) if gap.price_at is not None
        and gap.price_at.tzinfo is not None else None,
        "gap_age_s": gap.age_s, "prior_close": gap.prior_close,
        "gap_source": gap.source, "gap_usable": 1 if gap.usable else 0,
        "gap_why": gap.why or None,
        "news_ok": 1 if news.ok else 0, "news_net": news.net,
        "news_up": news.up, "news_down": news.down, "news_unclear": news.unclear,
        "news_why": news.why or None,
        "news_clusters_json": json.dumps(list(news.entries), sort_keys=True),
        "social_up": news.social_up, "social_down": news.social_down,
        "social_unclear": news.social_unclear,
        "social_up_conf": news.social_up_conf,
        "social_down_conf": news.social_down_conf,
        "social_unclear_conf": news.social_unclear_conf,
        "gex_snapshot_ts": store.iso_utc(gex.snapshot_ts) if gex.snapshot_ts else None,
        "gex_source": gex.source, "gex_oi_asof": gex.oi_asof,
        "gex_age_s": gex.age_s, "gex_usable": 1 if gex.usable else 0,
        "gex_why": gex.why or None, "zero_gamma_level": gex.zero_gamma_level,
        "call_wall": gex.call_wall, "put_wall": gex.put_wall,
        "total_gex": gex.total_gex,
        "events_json": None if events is None else json.dumps(
            [{"name": e.name, "kind": e.kind, "at": e.at.isoformat(),
              "confirmed": e.confirmed} for e in events], sort_keys=True),
    }


# ------------------------------------------------------------------- report

@dataclass(frozen=True, slots=True)
class OutageStreak:
    alarm: str                 # gap_source_down | news_source_down
    reason: str
    length: int
    first_date: str
    last_why: str | None

    @property
    def warn(self) -> bool:
        return self.length >= pm.OUTAGE_STREAK_WARN


def outage_streak(rows: Sequence[dict]) -> OutageStreak | None:
    """Consecutive most-recent sessions that ended with the same input outage.

    ``small_gap`` and ``news_disagrees`` are quiet or contrary markets, not
    missing data, and end a streak (CC40). A ``missed`` session is skipped over:
    it neither counts nor breaks the streak.
    """
    finals = [r for r in rows if r["final"]]
    finals.sort(key=lambda r: r["market_date"], reverse=True)
    reason: str | None = None
    length = 0
    first = ""
    last_why: str | None = None
    for row in finals:
        if row["call"] == "missed":
            continue
        if row["reason"] not in pm.OUTAGE_REASONS:
            break
        if reason is None:
            reason = row["reason"]
            last_why = (row["gap_why"] if reason == "no_usable_gap"
                        else row["reason_detail"]) or row["reason_detail"]
        elif row["reason"] != reason:
            break
        length += 1
        first = row["market_date"]
    if reason is None:
        return None
    return OutageStreak(pm.OUTAGE_REASONS[reason], reason, length, first, last_why)


@dataclass(frozen=True, slots=True)
class ClaimResult:
    name: str                         # "rule" | "mirror"
    wins: int
    n: int
    base_rate: float
    break_even: float
    lower_bound: float
    admitted: bool
    holds_without_any_one_morning: bool | None
    reason: str
    right_calls_needed_next_look: int | None


@dataclass(frozen=True, slots=True)
class LookVerdict:
    look: int
    n: int
    status: str
    reached_on: str | None
    claims: tuple[ClaimResult, ...]


@dataclass(frozen=True, slots=True)
class Stratum:
    name: str
    bucket: str
    n: int
    verdict: str                      # "insufficient" or "descriptive"
    right: int | None


@dataclass(frozen=True, slots=True)
class ProcessStats:
    """Describes the recorder, not the market. Always shown, with denominators."""

    label: str
    sessions_observed: int
    calls: int
    call_rate: float | None
    no_call_reasons: dict[str, int]
    news_veto_count: int
    calls_first_attempt: int
    calls_retried: int
    lead_s_min: float | None
    lead_s_median: float | None
    lead_s_max: float | None
    missed: int
    excluded: dict[str, int]
    outage: OutageStreak | None
    next_look_at_calls: int | None
    projection_label: str
    projected_next_look_date: str | None
    other_version_rows: dict[str, int]


@dataclass(frozen=True, slots=True)
class Descriptives:
    """Uses the outcome, so shown only at a look. Descriptive, not a finding."""

    label: str
    mean_abs_move_called: float | None
    mean_abs_move_uncalled: float | None
    mean_move_tradeable_called: float | None
    strata: tuple[Stratum, ...]


@dataclass(frozen=True, slots=True)
class PremarketReport:
    rule_version: str
    symbol: str
    floor: int
    graded_calls: int
    right: int
    wrong: int
    flat: int
    status: str
    looks: tuple[LookVerdict, ...]
    complete: bool
    descriptives: Descriptives | None
    process: ProcessStats

    def as_dict(self) -> dict:
        return asdict(self)


def _is_observation(row: dict) -> bool:
    return (row["call"] in ("up", "down") and bool(row["graded"])
            and row["excluded_reason"] is None and row["outcome"] is not None
            and row["move"] is not None and row["cost_frac"] is not None)


def _graded_call_count(rows: Sequence[dict]) -> int:
    return sum(1 for r in rows if r["rule_version"] == pm.RULE_VERSION
               and _is_observation(r))


def _evaluate_claim(name: str, calls: list[str], moves: list[float],
                    costs: list[float], next_n: int | None) -> ClaimResult:
    n = len(calls)
    wins = _wins(calls, moves, costs)
    base = pm.base_rate(calls, moves, costs)
    be = pm.break_even(calls, moves, costs)
    assert base is not None and be is not None
    claim = Claim(name=name, wins=wins, n=n, base_rate=base, break_even=be,
                  hypotheses_tested=HYPOTHESES_TESTED, out_of_sample=True,
                  drift_removed=True)
    verdict = admits(claim)
    z = _z_for(HYPOTHESES_TESTED)
    loo: bool | None = None
    if verdict.admitted:
        # Leave one out: the floor applies to the full sample only, and one huge
        # morning must not carry the verdict (CC25).
        loo = True
        for i in range(n):
            c = calls[:i] + calls[i + 1:]
            m = moves[:i] + moves[i + 1:]
            k = costs[:i] + costs[i + 1:]
            b = pm.base_rate(c, m, k)
            e = pm.break_even(c, m, k)
            lower = _wilson_lower(_wins(c, m, k), n - 1, z)
            if b is None or e is None or lower <= b or lower <= e:
                loo = False
                break
    needed = None
    if next_n is not None:
        bar = max(base, be)
        needed = next((w for w in range(next_n + 1)
                       if _wilson_lower(w, next_n, z) > bar), None)
    return ClaimResult(
        name=name, wins=wins, n=n, base_rate=base, break_even=be,
        lower_bound=verdict.lower_bound if verdict.lower_bound is not None
        else _wilson_lower(wins, n, z),
        admitted=verdict.admitted and bool(loo), holds_without_any_one_morning=loo,
        reason=verdict.reason, right_calls_needed_next_look=needed)


def _wins(calls: list[str], moves: list[float], costs: list[float]) -> int:
    return sum(1 for c, m, k in zip(calls, moves, costs, strict=True)
               if (m if c == "up" else -m) >= k)


def _status(rule: ClaimResult, mirror: ClaimResult) -> str:
    if rule.admitted and mirror.admitted:
        return "contradictory"
    if rule.admitted:
        return "edge_follow"
    if mirror.admitted:
        return "edge_fade"
    return "no_edge"


def _reached_on(row: dict) -> str | None:
    stamp = store.parse_iso(row["graded_at"])
    return None if stamp is None else market_date(stamp).isoformat()


def _strata(obs: list[dict]) -> tuple[Stratum, ...]:
    def gex_bucket(r: dict) -> str:
        if not r["gex_usable"] or r["zero_gamma_level"] is None or r["gap_price"] is None:
            return "gex_unknown"
        return "above_zero_gamma" if r["gap_price"] > r["zero_gamma_level"] \
            else "below_zero_gamma"

    def social_bucket(r: dict) -> str:
        up, down = r["social_up_conf"] or 0.0, r["social_down_conf"] or 0.0
        directional = (r["social_up"] or 0) + (r["social_down"] or 0)
        net = up - down
        if directional == 0 or net == 0:
            return "silent"
        agrees = (net > 0) == (r["call"] == "up")
        return "agrees" if agrees else "opposes"

    def event_bucket(r: dict) -> str:
        if r["events_json"] is None:
            return "events_unknown"
        try:
            return "event_morning" if json.loads(r["events_json"]) else "no_event"
        except ValueError:
            return "events_unknown"

    groupers = (("gex", gex_bucket), ("social", social_bucket),
                ("event", event_bucket),
                ("attempt", lambda r: "first_attempt" if r["attempts"] == 1 else "retry"))
    out: list[Stratum] = []
    for name, fn in groupers:
        buckets: dict[str, list[dict]] = {}
        for r in obs:
            buckets.setdefault(fn(r), []).append(r)
        for bucket in sorted(buckets):
            members = buckets[bucket]
            n = len(members)
            if n < MIN_INDEPENDENT:
                out.append(Stratum(name, bucket, n, "insufficient", None))
            else:
                out.append(Stratum(name, bucket, n, "descriptive",
                                   sum(1 for r in members if r["result"] == "right")))
    return tuple(out)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _projected_date(today: dt.date, sessions_ahead: int) -> str | None:
    day, seen = today, 0
    for _ in range(400):
        day += dt.timedelta(days=1)
        if session_for(day) is not None:
            seen += 1
            if seen >= sessions_ahead:
                return day.isoformat()
    return None


def analyze(rows: Sequence[dict], *, symbol: str = SYMBOL, today: dt.date | None = None,
            other_versions: dict[str, int] | None = None) -> PremarketReport:
    """The report over a set of rows, pure. Only the current ``rule_version``'s
    rows are read; another version's are counted separately (CC27)."""
    mine = [r for r in rows if r["rule_version"] == pm.RULE_VERSION]
    if other_versions is None:
        counts = Counter(r["rule_version"] for r in rows)
        other_versions = {v: c for v, c in counts.items() if v != pm.RULE_VERSION}
    obs = sorted((r for r in mine if _is_observation(r)),
                 key=lambda r: r["market_date"])
    n_calls = len(obs)
    right = sum(1 for r in obs if r["result"] == "right")
    wrong = sum(1 for r in obs if r["result"] == "wrong")
    flat = sum(1 for r in obs if r["result"] == "flat")

    looks: list[LookVerdict] = []
    for number, threshold in enumerate(pm.LOOKS, start=1):
        if n_calls < threshold:
            break
        first = obs[:threshold]
        calls = [r["call"] for r in first]
        moves = [float(r["move"]) for r in first]
        costs = [float(r["cost_frac"]) for r in first]
        nxt = pm.LOOKS[number] if number < len(pm.LOOKS) else None
        rule = _evaluate_claim("rule", calls, moves, costs, nxt)
        mirror = _evaluate_claim(
            "mirror", ["down" if c == "up" else "up" for c in calls], moves, costs, nxt)
        looks.append(LookVerdict(
            look=number, n=threshold, status=_status(rule, mirror),
            reached_on=_reached_on(first[-1]), claims=(rule, mirror)))
    complete = len(looks) == len(pm.LOOKS)
    status = looks[-1].status if looks else "insufficient"

    descriptives = None
    if looks:
        latest = looks[-1]
        window = obs[:latest.n]
        graded_rows = [r for r in mine if r["graded"] and r["excluded_reason"] is None
                       and r["move"] is not None]
        called = [abs(float(r["move"])) for r in graded_rows if r["call"] in ("up", "down")]
        uncalled = [abs(float(r["move"])) for r in graded_rows
                    if r["call"] not in ("up", "down")]
        tradeable = [float(r["move_tradeable"]) * (1 if r["call"] == "up" else -1)
                     for r in window if r["move_tradeable"] is not None]
        descriptives = Descriptives(
            label="descriptive, not a finding",
            mean_abs_move_called=_mean(called), mean_abs_move_uncalled=_mean(uncalled),
            mean_move_tradeable_called=_mean(tradeable), strata=_strata(window))

    finals = [r for r in mine if r["final"]]
    calls_made = [r for r in finals if r["call"] in ("up", "down")]
    leads = [float(r["lead_s"]) for r in calls_made if r["lead_s"] is not None]
    next_look = next((t for t in pm.LOOKS if t > n_calls), None)
    rate = len(calls_made) / len(finals) if finals else None
    projected = None
    if next_look is not None and rate and today is not None:
        projected = _projected_date(today, math.ceil((next_look - n_calls) / rate))
    process = ProcessStats(
        label=PROCESS_LABEL, sessions_observed=len(finals), calls=len(calls_made),
        call_rate=rate,
        no_call_reasons=dict(Counter(r["reason"] for r in finals
                                     if r["call"] == "no_call")),
        news_veto_count=sum(1 for r in finals if r["reason"] == "news_disagrees"),
        calls_first_attempt=sum(1 for r in calls_made if r["attempts"] == 1),
        calls_retried=sum(1 for r in calls_made if r["attempts"] > 1),
        lead_s_min=min(leads) if leads else None,
        lead_s_median=statistics.median(leads) if leads else None,
        lead_s_max=max(leads) if leads else None,
        missed=sum(1 for r in finals if r["call"] == "missed"),
        excluded=dict(Counter(r["excluded_reason"] for r in mine
                              if r["excluded_reason"])),
        outage=outage_streak(mine), next_look_at_calls=next_look,
        projection_label="projection from the measured call rate",
        projected_next_look_date=projected, other_version_rows=other_versions)
    return PremarketReport(
        rule_version=pm.RULE_VERSION, symbol=symbol, floor=MIN_INDEPENDENT,
        graded_calls=n_calls, right=right, wrong=wrong, flat=flat, status=status,
        looks=tuple(looks), complete=complete, descriptives=descriptives,
        process=process)


def build_report(conn: sqlite3.Connection, *, symbol: str = SYMBOL,
                 today: dt.date | None = None) -> PremarketReport | None:
    """The report from the ledger. ``None`` -- never an empty report -- when the
    ledger cannot be read: unknown is not zero."""
    try:
        rows = store.rows_for(conn, symbol)
    except sqlite3.Error as exc:
        log.warning("premarket: report unreadable: %s", exc)
        return None
    return analyze(rows, symbol=symbol, today=today)


# --------------------------------------------------------------------- boot

def _next_window(now: dt.datetime) -> tuple[str, str, str] | None:
    day = market_date(now)
    for ahead in range(0, 11):
        d = day + dt.timedelta(days=ahead)
        session = session_for(d)
        if session is None:
            continue
        if ahead == 0 and now >= session.open:
            continue
        start, open_ = pm.call_window(session)
        return (f"{start.astimezone(ET):%H:%M}", f"{open_.astimezone(ET):%H:%M}",
                d.isoformat())
    return None


def boot_line(conn: sqlite3.Connection, now: dt.datetime, *, symbol: str = SYMBOL) -> str:
    """The one line a start logs (section 10), including the 07:00 kickstart.

    Carries ``n=<n>/<next look>`` and the latest look's status, so a look that
    was reached while the bot was down is still announced. Never raises.
    """
    try:
        window = _next_window(now)
        where = (f"next call window {window[0]}-{window[1]} ET on {window[2]}"
                 if window else "no session in the next ten days")
        report = build_report(conn, symbol=symbol, today=market_date(now))
        if report is None:
            return f"premarket: rule {pm.RULE_VERSION}, {where}, ledger unreadable"
        target = report.process.next_look_at_calls
        line = (f"premarket: rule {pm.RULE_VERSION}, {where}, "
                f"n={report.graded_calls}/{target if target is not None else 'done'}, "
                f"status {report.status}")
        streak = report.process.outage
        if streak is not None:
            line += (f", {streak.alarm} x{streak.length} since {streak.first_date}")
        return line
    except Exception as exc:
        return f"premarket: rule {pm.RULE_VERSION}, boot line failed: {type(exc).__name__}"


# --------------------------------------------------------------------- view

@dataclass(frozen=True, slots=True)
class InputView:
    name: str
    value: float | int | str | None    # None renders as "unknown", never 0
    source: str | None
    stamp: str | None
    age_s: float | None
    usable: bool | None
    why: str | None


@dataclass(frozen=True, slots=True)
class TodayView:
    state: str          # before_window | in_window | called | missed | silent | no_session
    warning: bool
    call: str | None
    reason: str | None
    reason_words: str | None
    final: bool | None
    called_at: str | None
    inputs: tuple[InputView, ...]
    grade_state: str | None     # not_yet_due | pending | graded | excluded
    grade_due_at: str | None
    next_grade_attempt_at: str | None
    move: float | None
    move_tradeable: float | None
    band: float | None
    open_print: float | None
    end_print: float | None
    result: str | None
    excluded_reason: str | None


@dataclass(frozen=True, slots=True)
class PremarketView:
    watch_only: bool
    never_trades: str
    rule_version: str
    rule: dict
    as_of: str
    today: TodayView
    report: PremarketReport | None
    read_error: str | None
    look_banner: str | None


def _inputs(row: dict) -> tuple[InputView, ...]:
    news_value = row["news_net"] if row["news_ok"] else None
    return (
        InputView("gap", row["gap"], row["gap_source"], row["gap_price_at"],
                  row["gap_age_s"], bool(row["gap_usable"]), row["gap_why"]),
        InputView("news_net", news_value, None, None, None,
                  bool(row["news_ok"]), row["news_why"]),
        InputView("stocktwits", None if row["social_up"] is None else
                  f"up {row['social_up']} / down {row['social_down']} / "
                  f"unclear {row['social_unclear']}", "stocktwits", None, None,
                  None, "recorded, does not vote"),
        InputView("zero_gamma_level",
                  row["zero_gamma_level"] if row["gex_usable"] else None,
                  row["gex_source"], row["gex_snapshot_ts"], row["gex_age_s"],
                  bool(row["gex_usable"]), row["gex_why"]),
        InputView("events", None if row["events_json"] is None else row["events_json"],
                  None, None, None, None, "recorded, does not vote"),
    )


def _today_view(row: dict | None, now: dt.datetime) -> TodayView:
    day = market_date(now)
    session = session_for(day)
    empty = dict(call=None, reason=None, reason_words=None, final=None,
                 called_at=None, inputs=(), grade_state=None, grade_due_at=None,
                 next_grade_attempt_at=None, move=None, move_tradeable=None,
                 band=None, open_print=None, end_print=None, result=None,
                 excluded_reason=None)
    if session is None:
        return TodayView(state="no_session", warning=False, **empty)
    start, open_ = pm.call_window(session)
    if row is None:
        if now < start:
            return TodayView(state="before_window", warning=False, **empty)
        if now < open_:
            return TodayView(state="in_window", warning=False, **empty)
        # After the open on a trading day with no row: the recorder is dead, or
        # never ran. Silence must be visible, not read as a quiet morning.
        return TodayView(state="silent", warning=True, **empty)
    due = pm.grade_due_at(session)
    if row["graded"]:
        grade_state = "excluded" if row["excluded_reason"] else "graded"
    elif not row["final"] or now < due:
        grade_state = "not_yet_due"
    else:
        grade_state = "pending"
    return TodayView(
        state="missed" if row["call"] == "missed" else "called", warning=False,
        call=row["call"], reason=row["reason"],
        reason_words=REASON_WORDS.get(row["reason"], row["reason"]),
        final=bool(row["final"]), called_at=row["called_at"], inputs=_inputs(row),
        grade_state=grade_state, grade_due_at=store.iso_utc(due),
        next_grade_attempt_at=row["next_grade_after"], move=row["move"],
        move_tradeable=row["move_tradeable"], band=row["cost_frac"],
        open_print=row["open_price"], end_print=row["end_price"], result=row["result"],
        excluded_reason=row["excluded_reason"])


def build_view(conn: sqlite3.Connection, now: dt.datetime, *,
               symbol: str = SYMBOL) -> PremarketView:
    """Everything a read-only panel shows, from the rows and the calendar, at
    request time. It carries no price, size, limit, contract, armed or holds
    field: nothing in it can be acted on by a trading path."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    error: str | None = None
    row: dict | None = None
    report: PremarketReport | None = None
    try:
        row = store.get_row(conn, market_date(now), symbol)
        report = build_report(conn, symbol=symbol, today=market_date(now))
        if report is None:
            error = "the ledger could not be read"
    except sqlite3.Error as exc:
        error = f"{type(exc).__name__}: {exc}"
    banner = None
    if report is not None and report.looks:
        latest = report.looks[-1]
        banner = f"Look {latest.look} reached {latest.reached_on}: {latest.status}"
    return PremarketView(
        watch_only=True, never_trades=WATCH_ONLY_SENTENCE,
        rule_version=pm.RULE_VERSION, rule=pm.rule_params(), as_of=now.isoformat(),
        today=_today_view(row, now), report=report, read_error=error,
        look_banner=banner)
