"""Source health and the capability ladder.

This is the machinery behind the requirement that **no single failure stops the
system**. Rather than a scatter of try/except blocks, every source reports a
health record, and the ladder derives one declared operating level from all of
them.

Two properties matter more than the details:

* **A feed returning HTTP 200 with week-old content is dead** (EC-25). Health is
  measured by content freshness against the feed's own expected cadence, never by
  status code. This was observed live: two feeds returned valid XML whose newest
  item was over a year old.
* **A feed returning HTTP 200 with *nothing in it* is not healthy either.** That
  is the other half of the same rule and it went unimplemented for months:
  ``bing_news`` answered 200 with 662 bytes and zero items while supplying 90.5%
  of the news corpus, and this module called it HEALTHY. See
  :attr:`SourceHealth.consecutive_unusable`.
* **A shut market is not a dead feed.** Cadences are weekday figures, and judging
  one against a weekend marked ``marketwatch`` and the *critical* ``cboe_delayed``
  DEAD at 05:20 UTC on Sunday 2026-09-20 -- which routes the ladder to
  L2_DEFENSIVE, where ``may_open`` is False and ``size_multiplier`` is 0.0. Not
  half size: no entries at all. See :meth:`SourceHealth.effective_staleness_s`.
* **Downgrades are immediate, upgrades are not.** A flapping feed must not
  oscillate the system into and out of trading, so recovery requires the
  condition to hold for consecutive observations.
"""

from __future__ import annotations

import datetime as dt
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum

__all__ = [
    "VENUE_READING_MAX_AGE_S",
    "CadenceSource",
    "CapabilityLadder",
    "CircuitBreaker",
    "Level",
    "SourceHealth",
    "SourceRegistry",
    "Status",
    "venue_halt_reason",
]


class Status(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DEAD = "dead"
    UNKNOWN = "unknown"
    """Nothing has been asked of this source, so nothing is known about it.

    It used to report ``healthy``, which is the same mistake as reading an
    absent bid size as zero: an optimistic reading of no evidence. Measured on
    the live bot at 05:48 UTC on 2026-09-09, six of the twenty-four registered
    sources had never been polled -- five are disabled for robots.txt reasons
    and will never be polled -- and every one of them reported ``healthy``
    beside a null staleness.
    """


class Level(StrEnum):
    """Declared operating mode. Computed, never asserted by hand."""

    L4_FULL = "L4"        # everything live: normal size
    L3_REDUCED = "L3"     # a non-critical source down: trade, smaller, lower ceiling
    L2_DEFENSIVE = "L2"   # degraded, or the kill switch fired: manage and exit only
    L1_FROZEN = "L1"      # an open position cannot be priced: no new risk, exits still run
    L0_HALTED = "L0"      # nowhere to send an order: shut market, or dead venue

    @property
    def may_open(self) -> bool:
        return self in (Level.L4_FULL, Level.L3_REDUCED)

    @property
    def is_halted(self) -> bool:
        """Nothing may be sent anywhere: not an entry, and not an exit.

        One level rather than two, and the reason string says which of the two
        conditions produced it -- a shut market, or a venue that cannot be
        reached. The precedent is the kill switch, which shares ``L2_DEFENSIVE``
        with a degraded feed for the reason written beside it: "adding a sixth
        level would renumber a ladder that other code orders by index. The
        reason string carries which event fired."
        """
        return self is Level.L0_HALTED

    @property
    def may_close(self) -> bool:
        """Every level that is not the market being shut may close a position.

        L1_FROZEN used to be excluded, and that was a deadlock. L1 is reached
        when *one* open position cannot be priced -- and `_run_exits` is gated on
        this property, so a single contract losing its mark froze exits on the
        whole book. `ExitReason.UNPRICEABLE` exists precisely for that case and
        could therefore never fire: the rule written to close an unpriceable
        position was unreachable by the state that produces one.

        The engine already states the principle in its own comment -- "a bot
        that loses a data feed and can therefore no longer sell what it already
        holds has the failure exactly backwards" -- and this property contradicted
        it.

        Allowing the close creates no unpriced order. The exit path needs a
        quote to build a limit and already logs "no quote to sell against" and
        skips when there is none, so the contract with no mark still cannot be
        sold. What changes is that every *other* position can be.
        """
        return self in (Level.L4_FULL, Level.L3_REDUCED, Level.L2_DEFENSIVE,
                        Level.L1_FROZEN)

    @property
    def size_multiplier(self) -> float:
        """Position sizing is halved in a degraded state rather than unchanged."""
        return 1.0 if self is Level.L4_FULL else (0.5 if self is Level.L3_REDUCED else 0.0)

    @property
    def confidence_ceiling(self) -> float:
        """A degraded system cannot reach high confidence, so it trades less."""
        return {Level.L4_FULL: 1.0, Level.L3_REDUCED: 0.75}.get(self, 0.0)


@dataclass
class SourceHealth:
    """One source's live state."""

    name: str
    critical: bool = False
    expected_gap_s: float = 300.0
    sparse: bool = False
    """Content age is not a health signal for this source.

    Regulatory filings arrive a few times a quarter, so a six-week gap is normal
    and says nothing about whether the feed works. For these, health is decided
    by whether the request succeeded. Measured: Tesla's median gap between 8-K
    filings is 21 days, and the longest observed was 71.
    """
    group: str | None = None
    """The capability this source is one of several ways to satisfy.

    ``None`` -- the default, and every source registered before this field
    existed -- means the source stands alone: its own status is the whole
    story, exactly as before this field was added. See
    :meth:`SourceRegistry.group_members`.

    Two sources sharing a group are read as one requirement for the
    capability ladder, design DESIGN-webull-primary-chain.md §2/§9-D1:

    * A **critical** source counts DEAD, and shuts the desk to L2_DEFENSIVE,
      only when **no member of its group** is HEALTHY or DEGRADED.
    * Any grouped source counts **impaired** (capping the ladder at
      L3_REDUCED) only when **no member of its group** is HEALTHY.

    This is what let the bot open again while ``cboe_delayed`` sat DEAD and
    critical for 36,802s of market time (F1: MEASURED, ``/api/health`` and
    ``/api/blockers``, read-only) once ``webull_chain`` shared its
    ``group="option_chain"`` and was itself healthy. Before this field, a
    dead critical standby held the desk shut even while an equally good
    primary answered every cycle -- there was no way to say "this is a
    STANDBY for that", so a standby's death read exactly like the only
    source's death.

    A group of **one member** -- the disarmed case, where only
    ``cboe_delayed`` is registered with ``group="option_chain"`` because
    ``webull_chain`` is switched off -- behaves exactly as an ungrouped
    source, because :meth:`SourceRegistry.group_members` returns no peers
    for it. Requirement zero: with the switch off the ladder must read
    identically to before this field existed, and it does, by construction
    rather than by a second code path.
    """
    last_success: dt.datetime | None = None
    last_failure: dt.datetime | None = None
    last_content_ts: dt.datetime | None = None
    consecutive_failures: int = 0
    consecutive_unusable: int = 0
    """Successful fetches in a row that yielded nothing a consumer could use.

    "A 200 response is not health" has two halves and only one was implemented.
    The first -- a 200 carrying old content -- is the staleness check below. The
    second is a 200 carrying *nothing*, and it was invisible: ``bing_news``
    answers HTTP 200 with 662 bytes and **zero items**, and because
    :meth:`record_success` was told only that the request worked, the panel
    reported it HEALTHY while it supplied 90.5% of the news corpus.

    It looked healthy through the staleness check too, and that is the subtle
    part: an empty parse leaves ``last_content_ts`` frozen at the last real one,
    so the age creeps up from a *recent* stamp rather than jumping, and against
    a 30,600s cadence it sat at 0.94 of the limit for hours (measured live at
    05:20 UTC on 2026-09-20: staleness 28,753s, status ``healthy``).

    Counted rather than latched, because a single empty poll is not a failure --
    a feed is allowed to be quiet, and a truncated body happens. Three in a row
    is the same threshold ``consecutive_failures`` already uses for DEAD, and it
    degrades rather than kills: the feed is answering, and what is wrong is what
    it is answering with.

    **Counted for every source; it decides the status of none that is
    ``sparse``.** For a sparse source an empty body is the normal reading --
    ``nasdaq_halts`` is empty by design on a day with no halts -- and
    "sparse sources are judged on request success, not content age" is the rule
    that a tier-one source was already killed for breaking once. The count is
    still kept and still drawn on the page, so an operator can watch a sparse
    feed answering with nothing; it simply is not evidence of breakage. See
    :meth:`status`.
    """
    attempts_1h: int = 0
    errors_1h: int = 0
    """Both LIFETIME totals, whatever the name says -- ``storage/health_log.py``
    states it and a test pins it. The error-rate rule in :meth:`status` also
    reads the last hour; see ``_recent``."""
    detail: str = ""

    unusable_limit: int = 3
    """Consecutive empty parses before the source is degraded. See above."""

    _recent: deque = field(default_factory=deque, repr=False, compare=False)
    """``(when, was_error)`` for every attempt in the hour before the latest.

    The 20% error-rate rule used to read ``errors_1h / attempts_1h``, which are
    lifetime totals, so a source that came back from an outage stayed DEGRADED
    until enough successes had diluted it -- ten failures needed forty clean
    polls, and on a ten-minute feed that is most of a day (audit DS-5). The
    window lets the rule see that the last hour was clean.

    Pruned only when an attempt is recorded, never in :meth:`status`, because
    ``status`` is read from other threads than the ones that write here and a
    read must not mutate. In memory only: a restart starts the hour empty, as it
    starts every other counter here.
    """
    _recent_errors: int = field(default=0, repr=False, compare=False)

    RATE_WINDOW_S = 3600.0
    """The hour the error-rate window covers."""

    RECENT_INDEPENDENT_FLOOR = 20
    """Samples the window needs to DEGRADE a source on its own, in the last hour.

    Far above the 5-sample floor :meth:`status` uses to CLEAR a bad lifetime
    ratio. Five clean polls are enough to trust when there is nothing left to
    explain away (``test_five_clean_recent_attempts_do_clear_the_lifetime_rate``),
    but five samples saying a source with a long clean history has just gone
    bad could just as easily be noise, and
    ``test_the_window_never_degrades_what_the_lifetime_rate_passes`` pins that
    a handful of recent samples must never make a clean lifetime verdict
    worse. Twenty is small enough that any source polled faster than about
    once every three minutes still reaches it inside the hour, and large
    enough that a sustained failure, not a blip, is the only plausible reason
    to reach it.
    """

    FUTURE_CONTENT_GRACE_S = 1_800.0
    """How far a content timestamp may lead ``now`` before it is not clock skew.

    Comfortably above the news layer's own grace before it will let a
    timestamp through at all (``sources._NEWS_FUTURE_GRACE_S`` /
    ``_HALT_FUTURE_GRACE_S``, both 120s) and above the few minutes a fixed
    test clock can legitimately trail a fixture's own "freshest" item by, and
    just as comfortably below the hours- to years-scale a genuinely wrong
    stamp reaches (a mislabelled time zone, a four-digit year typo). See
    :meth:`record_success`.
    """

    def _note_attempt(self, now: dt.datetime, *, error: bool) -> None:
        self._recent.append((now, error))
        if error:
            self._recent_errors += 1
        horizon = now - dt.timedelta(seconds=self.RATE_WINDOW_S)
        while self._recent and self._recent[0][0] <= horizon:
            _, was_error = self._recent.popleft()
            if was_error:
                self._recent_errors -= 1

    def record_success(self, now: dt.datetime,
                       content_ts: dt.datetime | None = None,
                       *, usable: bool | None = None) -> None:
        """Record a request that worked, and what came back in it.

        ``usable`` is the second half of "a 200 is not health": ``True`` when
        the body parsed into something a consumer can actually use, ``False``
        when it parsed into nothing at all.

        ``None`` is the default and it means **the caller did not say**, not
        "nothing came back". Unknown is not zero: the 304 path knows only that
        the host answered, and the chain path reports usability through the
        router's own attempt record instead. Neither may be read as an empty
        body, so neither touches the counter in either direction.
        """
        self.last_success = now
        self.consecutive_failures = 0
        self.attempts_1h += 1
        self._note_attempt(now, error=False)
        # The error that has just been recovered from goes with it. It was
        # written on failure and never cleared, so `pr_newswire` was reported
        # live on 2026-09-09 with `consecutive_failures: 0` beside
        # `detail: "HTTP 404"` -- answering again, while the dashboard still
        # showed the error from an earlier attempt.
        self.detail = ""
        if usable is True:
            self.consecutive_unusable = 0
        elif usable is False:
            self.consecutive_unusable += 1
        if content_ts is not None:
            try:
                # A source's own clock can run a little ahead of ours -- the
                # news layer already grants that much before it will even let
                # a timestamp through (`FUTURE_CONTENT_GRACE_S`). Anything
                # further ahead is not clock skew, it is a wrong stamp
                # (ops-time-config#3, measured: a publisher stamping local
                # time as +0000 arrived four hours ahead of `now`), and
                # letting it stand would freeze this source's measured age
                # near zero for however long real time takes to catch up to
                # it -- a dead feed reading fresh for the whole gap. Clamped
                # to the grace boundary, not to `now` itself, so the small,
                # legitimate skew callers already accept is not re-refused
                # here a second time.
                horizon = now + dt.timedelta(seconds=self.FUTURE_CONTENT_GRACE_S)
                self.last_content_ts = min(content_ts, horizon)
            except TypeError:
                # A naive stamp against an aware clock -- the same comparison
                # `staleness_s` would raise on later. No writer reaches this
                # today (`sources.py` coerces every parsed timestamp to UTC
                # before it gets here), so it stays a separate, tracked gap
                # rather than being folded into this fix: store what was
                # given, exactly as before this change.
                self.last_content_ts = content_ts

    def record_failure(self, now: dt.datetime, detail: str = "") -> None:
        self.last_failure = now
        self.consecutive_failures += 1
        self.attempts_1h += 1
        self.errors_1h += 1
        self._note_attempt(now, error=True)
        self.detail = detail

    def staleness_s(self, now: dt.datetime) -> float | None:
        """Wall-clock seconds since the newest content this source published."""
        if self.last_content_ts is None:
            return None
        # Never negative. `record_success` already clamps a wrongly future
        # stamp to its grace boundary, but this is the read side's own
        # backstop for anything that reaches `last_content_ts` some other way
        # -- direct construction, a future value the record-time clamp does
        # not see -- so a bad stamp reads as "just published", not as a
        # negative age nothing downstream is built to expect.
        return max(0.0, (now - self.last_content_ts).total_seconds())

    # ------------------------------------------------------- session-aware age
    def cadence_is_intrasession(self, now: dt.datetime) -> bool:
        """Whether this source's declared cadence was measured inside sessions.

        The test is the exchange calendar's own: a cadence **shorter than one
        regular session**. It is not a preference. A feed whose ninetieth
        -percentile inter-item gap is 1,440 seconds publishes roughly sixteen
        times in a single session, so the window those gaps were measured over
        cannot have contained a night, let alone a weekend -- the figure is a
        *weekday publishing* cadence. ``pr_newswire``'s note in ``sources.py``
        records exactly that provenance: "p90 inter-item gap 960s" taken across
        the twenty items the feed returns.

        A cadence *longer* than a session is the opposite case and must be left
        alone. ``electrek`` declares 146,880s from a measured 1.7 items a day:
        that number already contains every night between those items, so
        subtracting closed hours from the elapsed side would count the same
        closure twice and could leave a genuinely abandoned feed reading healthy
        for a month.

        Never raises, and the fallback is ``False`` -- the stricter reading, in
        which the wall clock is used unchanged.
        """
        try:
            from tbot.market_calendar import ET, regular_session_seconds
            session_s = regular_session_seconds(now.astimezone(ET).date())
        except Exception:                       # a cycle never raises
            return False
        if session_s is None:
            return False
        return float(self.expected_gap_s) < session_s

    def effective_staleness_s(self, now: dt.datetime) -> float | None:
        """The age the content-age check should actually judge, in seconds.

        For a weekday-cadence source this is the wall clock **with the hours
        the exchange was shut removed**, because press releases do not go out at
        weekends and a cadence measured on a weekday says nothing about a
        Sunday. For every other source it is the wall clock unchanged.

        Measured, live, at 05:20 UTC on Sunday 2026-09-20: ``marketwatch``
        12,916s of wall clock against a 1,440s cadence -- 9.0x, DEAD -- and
        **0 seconds** of market time; ``cboe_delayed`` 13,681s against 900s --
        15.2x, DEAD, and *critical*, which routes the ladder to L2_DEFENSIVE
        where ``may_open`` is False and ``size_multiplier`` is 0.0.

        This does not make a feed unkillable over a weekend. Request success is
        untouched -- three consecutive failures are still DEAD, at any hour --
        and a feed that stopped publishing at Friday 10:00 still carries six
        hours of market time into Monday and still dies. What stops accruing is
        only the part of the clock in which nothing was ever going to publish.

        Never raises: a health check that throws takes the cycle's ladder with
        it. On any failure the wall clock is returned, which is the strict
        reading.
        """
        wall = self.staleness_s(now)
        if wall is None or self.last_content_ts is None:
            return None
        try:
            if not self.cadence_is_intrasession(now):
                return wall
            from tbot.market_calendar import market_seconds_between
            return min(wall, market_seconds_between(self.last_content_ts, now))
        except Exception:                       # a cycle never raises
            return wall

    def staleness_basis(self, now: dt.datetime) -> str:
        """Which clock :meth:`effective_staleness_s` used, in words for the page.

        Served and rendered, not merely computed: a dashboard that silently
        stopped ageing a feed over the weekend would be the "looks fine while
        the feed is dead" failure wearing the fix's clothes.
        """
        try:
            if self.last_content_ts is None:
                return "no content has been read from this source yet"
            if self.sparse:
                return "sparse: judged on request success, not content age"
            if not self.cadence_is_intrasession(now):
                return ("wall clock: this cadence is longer than one session, "
                        "so it already spans closed hours")
            wall = self.staleness_s(now) or 0.0
            eff = self.effective_staleness_s(now) or 0.0
            if eff >= wall - 1.0:
                return "market hours only: the market has been open throughout"
            return (f"market hours only: {eff:,.0f}s of the {wall:,.0f}s "
                    f"elapsed fell inside a session; the rest was a shut market")
        except Exception:                       # display only; never a 500
            return "the staleness basis could not be determined"

    def status(self, now: dt.datetime, *, stale_multiple: float = 5.0,
               error_rate_limit: float = 0.20) -> Status:
        """Health from content freshness and error rate, never from a status code."""
        # Nothing asked, nothing answered: there is no evidence either way, and
        # reporting the optimistic reading of no evidence is the same mistake as
        # reading an absent bid size as zero.
        if self.last_success is None and self.last_failure is None:
            return Status.UNKNOWN
        if self.last_success is None and self.consecutive_failures > 0:
            return Status.DEAD
        if self.consecutive_failures >= 3:
            return Status.DEAD

        if not self.sparse:
            # The session-aware age, not the wall clock. A weekday cadence
            # judged against a weekend is what marked two answering feeds DEAD
            # and a critical one with them; see `effective_staleness_s`.
            stale = self.effective_staleness_s(now)
            if stale is not None and stale > self.expected_gap_s * stale_multiple:
                # HTTP 200 with old content is the failure mode that looks healthy.
                return Status.DEAD
            if stale is not None and stale > self.expected_gap_s * 2:
                return Status.DEGRADED

            # The other half of "a 200 response is not health": a body that
            # parsed into nothing a consumer can use. Placed after the age
            # checks so a source that is both empty and ancient still reports
            # the worse of the two, and it degrades rather than kills because
            # the host is answering.
            #
            # INSIDE the `not sparse` branch, and that placement is the whole
            # point. It sat at method level and so applied to sparse sources
            # too, which is "sparse sources are judged on request success, not
            # content age" broken by the commit that quotes it. `record_content`
            # passes `usable=content_ts is not None` for every news spec --
            # sources.py:531 is inside `_poll_one`, which has no sparse branch
            # -- so a sparse feed answering 200 with nothing timestamped in it
            # walked straight into this counter.
            #
            # MEASURED on the live classes: SourceHealth(name='sec_edgar',
            # sparse=True, expected_gap_s=1_840_000) reads HEALTHY with a
            # 60-day-old real filing, then DEGRADED after three bodies that
            # parse to no timestamped item -- while its own `staleness_basis`
            # still says "sparse: judged on request success, not content age".
            # The row contradicted itself on the page.
            #
            # It is not only sec_edgar. inside_evs, cleantechnica and
            # not_a_tesla_app are sparse today (sources.py:283, 287, 294), and
            # PRD 4.1 wires `nasdaq_halts` -- a feed that is EMPTY BY DESIGN on
            # a day with no halts. Three empty polls and it degrades; one
            # impaired source caps the ladder at L3_REDUCED (health.py:555),
            # which is half size and a 0.75 confidence ceiling. That is the
            # tier-one-source kill this repository already paid for once.
            #
            # The counter still COUNTS for a sparse source and the page still
            # draws it, so an operator can see a feed answering with nothing.
            # It simply does not decide the status, because for these sources
            # emptiness is not evidence of breakage.
            if self.consecutive_unusable >= self.unusable_limit:
                return Status.DEGRADED

        recent = len(self._recent)
        if self.attempts_1h >= 5 and (self.errors_1h / self.attempts_1h) > error_rate_limit:
            # The last hour may CLEAR this verdict and can never add one, so no
            # source reads worse than it did on the lifetime rate alone. That
            # is requirement zero, not caution for its own sake: a window alone
            # would degrade a source with 100 clean polls behind it for two
            # failures among its last five, and any impaired source caps the
            # ladder at L3_REDUCED. With fewer than five attempts in the hour
            # -- a 900-second feed makes four -- the hour is not evidence and
            # the lifetime verdict stands.
            recent_clean = (recent >= 5
                            and self._recent_errors / recent <= error_rate_limit)
            if not recent_clean:
                return Status.DEGRADED
        elif (recent >= self.RECENT_INDEPENDENT_FLOOR
              and self._recent_errors / recent > error_rate_limit):
            # `attempts_1h`/`errors_1h` are LIFETIME totals (`storage/health_log.py`
            # states it, and a test pins it), so the branch above never even
            # looks at the window once a long clean history has diluted the
            # lifetime ratio under the limit for good: 1,000 clean polls
            # followed by 40 failing every other cycle is a lifetime rate under
            # 2% forever, although roughly half of the last hour just failed
            # (ops-time-config#2). "The '20% per hour' rule is not what is
            # measured" is the finding's own words for exactly this gap.
            #
            # This is a SEPARATE path, not a loosening of the branch above --
            # that one keeps meaning exactly what
            # `test_the_window_never_degrades_what_the_lifetime_rate_passes`
            # pins: a clean lifetime history is never worsened by a handful of
            # recent samples. `RECENT_INDEPENDENT_FLOOR` is deliberately far
            # above the 5-sample floor used to CLEAR a verdict above -- five
            # clean samples are enough to trust because there is nothing left
            # to explain away, but five samples saying a source with hundreds
            # of good polls has gone bad could just as easily be noise, so
            # this path only fires once the window itself holds enough
            # observations that noise stops being a plausible explanation.
            return Status.DEGRADED
        if self.consecutive_failures > 0:
            return Status.DEGRADED
        return Status.HEALTHY


@dataclass
class CadenceSource(SourceHealth):
    """The loop's own rhythm, as one more critical source (``host_cadence``).

    **Why a source at all.** Every other source is judged when a cycle runs, so a
    loop that is not running is the one failure all of them are blind to: six of
    ten sessions to 16 Oct 2026 were lost to a sleeping host while each feed's
    freshness check simply never executed. This row is judged by the same ladder
    that judges them, so the declared level reflects it and ``/api/health`` and
    ``source_health`` carry it.

    **What it says.** The status is the class of the one gap the latest cycle
    start closed (:meth:`tbot.ops.cadence.CadenceMonitor.ladder_state`): ``ok`` is
    healthy; ``late`` (a gap over 1.5 periods, 90 s on a 60 s cadence) is degraded,
    so the ladder reads L3 (half size, 0.75 ceiling); ``act`` (2 periods, 120 s) and
    ``asleep`` (3 periods, 180 s, inside the session) are dead -- critical, so the
    ladder reads L2 (manage and exit only) for that cycle, and its own
    two-confirmation upgrade brings it back after the next on-time cycles. ``None``
    (no cycle has begun, or the calendar could not be read) is ``UNKNOWN``, which
    the ladder does not count as an impairment: nothing was asked.

    **What it deliberately does not read.** The ``now`` it is handed. The status
    is fixed when the cycle begins, so a slow ingest later in the same cycle, or a
    test's fixed clock, cannot move it. Staleness is the one number computed
    live, from ``last_content_ts`` (the last cycle's instant), so the health row's
    age keeps growing while the loop is silent.

    It adds no rule to the ladder. It is an input the ladder already knows how to
    weigh.
    """

    monitor: object | None = field(default=None, repr=False, compare=False)

    def status(self, now: dt.datetime, *, stale_multiple: float = 5.0,
               error_rate_limit: float = 0.20) -> Status:
        reader = getattr(self.monitor, "ladder_state", None)
        try:
            state = reader() if callable(reader) else None
        except Exception:                       # a cycle never raises
            state = None
        return {"ok": Status.HEALTHY, "late": Status.DEGRADED, "act": Status.DEAD,
                "asleep": Status.DEAD}.get(state, Status.UNKNOWN)

    def update(self, state: str | None, wall: dt.datetime, detail: str = "") -> None:
        """Mirror this cycle's reading into the fields the health row displays."""
        self.last_content_ts = wall
        self.detail = detail
        if state == "ok":
            self.last_success = wall
            self.consecutive_failures = 0
        elif state in ("late", "act", "asleep"):
            self.last_failure = wall
            self.consecutive_failures = 1 if state == "late" else 3


VENUE_READING_MAX_AGE_S = 300.0
"""How old a venue liveness reading may be and still count as evidence.

The loop publishes one per cycle and a cycle is budgeted at 60 seconds, so five
minutes is several missed publishes rather than a slow afternoon. It is the same
number the dashboard ages the chip against (``WEBULL_CHECK_STALE_S`` in
``index.html``) and the same number the watchdog calls a stall, on purpose: one
definition of "this has stopped being refreshed", visible in all three places.

A reading older than this is **not** read as "still connected". That is the
whole shape of the failure this repository keeps paying for -- a dashboard that
looks fine while the feed is dead -- applied to the venue instead of to a feed.

It is a **floor**, not the whole rule. ``Engine._venue_reading_max_age`` raises
it to five of this bot's own cycles where the cadence is slower than a minute,
because a fixed limit below the cadence would expire every reading on arrival
and halt the desk for ever on a venue that was answering.
"""


def venue_halt_reason(reading: object | None, now: dt.datetime, *,
                      max_age_s: float = VENUE_READING_MAX_AGE_S) -> str | None:
    """Why the desk must be stopped for the venue, or ``None`` to carry on.

    The operator's decision, in their words: if the venue goes down mid-session,
    **halt everything until it returns**. They were told that an open position
    then cannot be closed, and chose it anyway -- which is correct rather than
    merely strict. Once the venue is authoritative the position physically lives
    there, so there is no degraded mode that could exit it: a simulator cannot
    sell a contract it does not hold, and pretending otherwise would put a
    fictional flat book in front of a real one.

    **``None`` in, ``None`` out, and that is the safety property, not an
    oversight.** The argument is whatever the broker last published about
    itself. A broker that publishes nothing -- the in-process simulator, the
    Strategy Lab's own simulator, every test double -- is not a venue that can
    go away: it *is* this process, reachable exactly when the loop asking is
    running. So F4 is structurally incapable of halting a simulator desk, rather
    than being prevented from it by a name check that a rename would defeat.

    Three things halt, and all three are the absence of evidence rather than the
    presence of a failure:

    * the venue answered and said it is not connected;
    * the venue's reading carries no time, so it cannot be shown to be current;
    * the reading is older than ``max_age_s``, so whatever it says is about a
      moment that has passed. A cached "connected" that has stopped being
      refreshed is exactly the dashboard-looks-fine-while-the-feed-is-dead
      failure, and it is the one an operator cannot see.
    """
    if reading is None:
        return None
    detail = str(getattr(reading, "detail", "") or "").strip()
    if not bool(getattr(reading, "connected", False)):
        return f"the venue did not answer: {detail}" if detail else (
            "the venue did not answer")
    checked_at = getattr(reading, "checked_at", None)
    if checked_at is None:
        return ("the venue's last reading carries no timestamp, so it cannot be "
                "shown to describe now")
    try:
        age = (now - checked_at).total_seconds()
    except TypeError:
        # A naive stamp against an aware clock. An error, not a default-to-UTC:
        # guessing a zone is how sessions end up an hour wrong, and a liveness
        # reading guessed an hour wrong is a dead venue that reads alive.
        return ("the venue's last reading is not timezone-aware, so its age "
                "cannot be measured")
    if age > max_age_s:
        return (f"the venue has not been checked for {age:.0f}s, against a "
                f"{max_age_s:.0f}s limit; the last reading is no longer evidence")
    return None


class CircuitBreaker:
    """Per-host breaker so one bad source cannot consume the cycle budget."""

    def __init__(self, threshold: int = 3, cooldown_s: float = 900.0):
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self._opened_at: dict[str, dt.datetime] = {}
        self._failures: dict[str, int] = {}

    def record_failure(self, host: str, now: dt.datetime) -> None:
        self._failures[host] = self._failures.get(host, 0) + 1
        if self._failures[host] >= self.threshold:
            self._opened_at[host] = now

    def record_success(self, host: str) -> None:
        self._failures.pop(host, None)
        self._opened_at.pop(host, None)

    def is_open(self, host: str, now: dt.datetime) -> bool:
        opened = self._opened_at.get(host)
        if opened is None:
            return False
        if (now - opened).total_seconds() >= self.cooldown_s:
            # Probe again rather than staying open forever.
            self._opened_at.pop(host, None)
            self._failures[host] = self.threshold - 1
            return False
        return True


@dataclass
class SourceRegistry:
    sources: dict[str, SourceHealth] = field(default_factory=dict)

    def register(self, name: str, *, critical: bool = False,
                 expected_gap_s: float = 300.0, sparse: bool = False,
                 group: str | None = None) -> SourceHealth:
        h = SourceHealth(name=name, critical=critical,
                         expected_gap_s=expected_gap_s, sparse=sparse,
                         group=group)
        self.sources[name] = h
        return h

    def get(self, name: str) -> SourceHealth:
        return self.sources[name]

    def statuses(self, now: dt.datetime) -> dict[str, Status]:
        return {n: h.status(now) for n, h in self.sources.items()}

    def dead(self, now: dt.datetime) -> list[str]:
        return [n for n, s in self.statuses(now).items() if s is Status.DEAD]

    def group_members(self, name: str) -> list[str]:
        """Other registered sources sharing ``name``'s group, or ``[]``.

        ``[]`` for an ungrouped source, for a name this registry does not
        hold, and for a group with no OTHER member registered -- the
        disarmed case, where only ``cboe_delayed`` carries
        ``group="option_chain"`` because ``webull_chain`` was never
        registered at all. "Ungrouped sources and single-member groups
        behave exactly as today" (design §2): an empty list here is what
        makes :meth:`critical_dead` and :meth:`group_impaired` fall
        straight back to judging the source alone, with no second code
        path required to get the old behaviour.
        """
        h = self.sources.get(name)
        if h is None or h.group is None:
            return []
        return [n for n, m in self.sources.items()
                if n != name and m.group == h.group]

    def critical_dead(self, now: dt.datetime) -> list[str]:
        """Critical sources DEAD with no live peer in their group.

        A critical source in a group -- design §2/§9-D1 -- counts dead only
        when **no member of its group is alive** (HEALTHY or DEGRADED). An
        ungrouped critical source, or one in a group with no other member
        registered, is judged exactly as before: DEAD is DEAD.

        This is the rule that stopped a dead standby holding the desk shut
        while an equally good primary answered every cycle: MEASURED live,
        ``cboe_delayed`` DEAD and critical for 36,802s of market time while
        ``/api/health`` read L2 (F1).
        """
        statuses = self.statuses(now)
        out = []
        for n, h in self.sources.items():
            if not h.critical or statuses.get(n) is not Status.DEAD:
                continue
            peers = self.group_members(n)
            if peers and any(statuses.get(p) in (Status.HEALTHY, Status.DEGRADED)
                              for p in peers):
                continue        # a peer is alive: the GROUP is not dead
            out.append(n)
        return out

    def dead_but_covered(self, now: dt.datetime) -> list[str]:
        """Critical, grouped sources that are DEAD but excused by a live peer.

        The complement of :meth:`critical_dead`'s own exclusion: every name
        that method would have added to its list except that a peer in the
        same group is HEALTHY or DEGRADED. Design §2: "A dead standby shows
        on ``/api/health`` and appears in the L4 reason string ('standby
        down: cboe_delayed'). It does not lower the level while a peer is
        healthy." Before this existed, a dead standby covered by a healthy
        primary vanished from the ladder's reason entirely -- probed
        (verifier round1, B3): Cboe DEAD, critical, grouped, Webull HEALTHY
        still read ``(L4_FULL, 'all observed sources healthy')``, a false
        statement on the operator's view against CLAUDE.md §7 ("stale data
        is always visibly stale").

        An ungrouped critical source, or one in a group with no other member
        registered, never appears here: it is judged by :meth:`critical_dead`
        alone, exactly as before this field existed, and a dead ungrouped
        source is never merely "covered" -- there is nothing to cover it.
        """
        statuses = self.statuses(now)
        out = []
        for n, h in self.sources.items():
            if not h.critical or statuses.get(n) is not Status.DEAD:
                continue
            peers = self.group_members(n)
            if peers and any(statuses.get(p) in (Status.HEALTHY, Status.DEGRADED)
                              for p in peers):
                out.append(n)
        return sorted(out)

    def group_impaired(self, now: dt.datetime) -> list[str]:
        """Sources the ladder must treat as impaired for L3_REDUCED.

        The same group rule as :meth:`critical_dead`, one rung down: a
        grouped source (with another member actually registered) counts as
        impaired only when **no member of its group is HEALTHY**. A source
        already excluded because it is HEALTHY or UNKNOWN needs no group
        check -- it was never a candidate for this list -- so the check only
        ever *removes* a name the plain status would have added, never adds
        one.

        Ungrouped sources, and a group with no other member registered,
        fall straight back to "impaired" meaning what it always meant: the
        source's own status is not HEALTHY or UNKNOWN.
        """
        statuses = self.statuses(now)
        out = []
        for n, s in statuses.items():
            if s in (Status.HEALTHY, Status.UNKNOWN):
                continue
            peers = self.group_members(n)
            if peers and any(statuses.get(p) is Status.HEALTHY for p in peers):
                continue        # a peer is healthy: the GROUP is not impaired
            out.append(n)
        return sorted(out)


class CapabilityLadder:
    """Derives one declared level from source health, positions and the session."""

    def __init__(self, registry: SourceRegistry, *, upgrade_confirmations: int = 2):
        self.registry = registry
        self.upgrade_confirmations = upgrade_confirmations
        self._level = Level.L0_HALTED
        self._pending: Level | None = None
        self._pending_reason: str | None = None
        self._pending_count = 0
        self.history: list[tuple[dt.datetime, Level, str]] = []
        # What the last evaluation asked for and why. `history` keeps a reason
        # only when the HELD level moves, so it names a cause that no longer
        # holds on most non-L4 cycles (IS-2). These two are read-only evidence
        # for `describe()`; no decision reads them.
        self.last_target: Level | None = None
        self.last_reason: str = ""

    @property
    def level(self) -> Level:
        return self._level

    def describe(self) -> str:
        """Why the ladder stands where it does, as of the last evaluation.

        Display only: it reads state and changes none, so calling it can never
        move a level. When the last reading asked for a rung above the held one
        (an upgrade waiting for its second reading) the text says the level is
        held below its target and how much of the confirmation it has, because
        "L0, all observed sources healthy" alone is a contradiction.
        """
        if self.last_target is None:
            return "not evaluated yet"
        if self.last_target is self._level:
            return self.last_reason
        return (f"{self.last_reason}; held at {self._level.value} until "
                f"{self.last_target.value} is confirmed "
                f"({self._pending_count} of {self.upgrade_confirmations})")

    def _target(self, now: dt.datetime, *, market_open: bool,
                kill_switch: bool, has_unpriceable_position: bool,
                venue_halt: str | None = None) -> tuple[Level, str]:
        # The market being shut comes first, because when there is nothing to
        # trade into there is nothing to close into either, and L0 is the only
        # level that stops both.
        if not market_open:
            return Level.L0_HALTED, "market closed"
        # The venue being unreachable comes next, ahead of the kill switch and
        # ahead of every source, because it is the only other condition under
        # which an *exit* must not be attempted.
        #
        # Every other impairment in this ladder leaves closing available, and
        # the reasoning for that is written twice above: "a bot that loses a
        # data feed and can therefore no longer sell what it already holds has
        # the failure exactly backwards." A dead venue is the case where that
        # reasoning does not apply and the opposite is true. The position is
        # *at* the venue. There is no other party to sell it to, no simulator
        # that can stand in, and an order aimed at a venue that is not there is
        # not a smaller risk than no order -- it is an order whose outcome
        # nobody can establish, which is the one state `WebullBroker._unsettled`
        # exists to make rare.
        #
        # This is why registering the venue as a *critical source* is not the
        # answer, even though the machinery is right there. A dead critical
        # source yields L2_DEFENSIVE, whose `may_close` is True by design -- so
        # the desk would go on submitting exits into a venue that cannot take
        # them, all session, which is the exact opposite of what was asked for.
        if venue_halt:
            return Level.L0_HALTED, f"venue unreachable: {venue_halt}"
        # The kill switch is a ban on *new risk*, not on closing.
        #
        # It used to return L0_HALTED, sharing a level with "market closed" --
        # and `_run_exits` is gated on `may_close`, which L0 refuses. So the
        # daily-loss switch tripped, the ladder dropped to L0, and every open
        # position became unclosable for the rest of the session, at the exact
        # moment the account was already losing. The protection stranded the
        # positions it fired to protect.
        #
        # `may_close` already states the principle for the feed case: "a bot
        # that loses a data feed and can therefore no longer sell what it
        # already holds has the failure exactly backwards." A loss limit is the
        # same shape, and the same reasoning was not applied to it.
        #
        # L2_DEFENSIVE, because the *capability* is identical to a degraded
        # feed -- manage and exit only -- and adding a sixth level would
        # renumber a ladder that other code orders by index. The reason string
        # carries which event fired, so an operator is never sent looking for a
        # dead source while the account is halted for losses.
        if kill_switch:
            return Level.L2_DEFENSIVE, "kill switch engaged: closing only"
        if has_unpriceable_position:
            return Level.L1_FROZEN, "an open position cannot be priced"

        critical_dead = self.registry.critical_dead(now)
        if critical_dead:
            return Level.L2_DEFENSIVE, f"critical source down: {', '.join(sorted(critical_dead))}"

        # A source nothing has asked is not an impairment. `_register_sources`
        # registers every news and chain spec whether or not it is enabled, so
        # five feeds disabled for robots.txt reasons sit in the registry that
        # nothing will ever poll, and app.py already states the principle for
        # the critical flag: "a source we chose not to use is not evidence that
        # the system is degraded. Its absence is a decision, not a failure."
        #
        # `group_impaired` applies one more rule on top of that, design
        # §2/§9-D1: a source sharing a `group` with another registered source
        # (`cboe_delayed` and `webull_chain` both `group="option_chain"`) is
        # not impaired while a member of its group is HEALTHY. Ungrouped
        # sources, and a group with no other member registered -- the
        # disarmed case -- fall straight back to today's rule.
        impaired = self.registry.group_impaired(now)
        if impaired:
            return Level.L3_REDUCED, f"impaired: {', '.join(impaired)}"
        # Deliberately *not* also refusing L4 while a critical source is
        # unobserved. `Engine.tick` ingests in step 1 and evaluates the ladder in
        # step 2 of the same cycle, so a critical source that is polled at all is
        # never still unknown by the time this runs; the state exists only where
        # a chain is injected past the fetcher, and a level derived from that
        # would be reporting the harness rather than the system.
        #
        # A dead standby covered by a healthy peer never reaches `critical_dead`
        # or `group_impaired` above -- that is the whole point of the group rule
        # -- but design §2 still requires it to be VISIBLE here: "a dead standby
        # ... appears in the L4 reason string ('standby down: cboe_delayed').
        # It does not lower the level while a peer is healthy." Without this,
        # `(L4_FULL, "all observed sources healthy")` is a false statement on
        # the operator's view while a critical source sits DEAD (verifier
        # round1, B3) -- CLAUDE.md §7, "stale data is always visibly stale".
        standby_down = self.registry.dead_but_covered(now)
        if standby_down:
            return (Level.L4_FULL,
                    f"all observed sources healthy "
                    f"(standby down: {', '.join(standby_down)})")
        return Level.L4_FULL, "all observed sources healthy"

    def evaluate(self, now: dt.datetime, *, market_open: bool = True,
                 kill_switch: bool = False,
                 has_unpriceable_position: bool = False,
                 venue_halt: str | None = None) -> Level:
        """Recompute the level.

        A downgrade applies at once. An upgrade must be confirmed on consecutive
        evaluations, so a flapping feed cannot oscillate the bot into trading.

        ``venue_halt`` inherits that asymmetry rather than reimplementing it,
        which is the reason the halt is expressed as a ladder input at all. A
        venue that stops answering shuts the desk on the same cycle; a venue
        that answers once does **not** re-open it, because the way back up is
        the confirmed-upgrade path every other recovery takes. On a 60-second
        cadence that is one extra minute of being shut against the risk of a
        desk that opens and closes with a flapping socket.
        """
        target, reason = self._target(
            now, market_open=market_open, kill_switch=kill_switch,
            has_unpriceable_position=has_unpriceable_position,
            venue_halt=venue_halt,
        )
        self.last_target, self.last_reason = target, reason
        order = [Level.L0_HALTED, Level.L1_FROZEN, Level.L2_DEFENSIVE,
                 Level.L3_REDUCED, Level.L4_FULL]
        if order.index(target) <= order.index(self._level):
            if target is not self._level:
                self._set(now, target, reason)
            self._pending, self._pending_reason, self._pending_count = None, None, 0
            return self._level

        # Every cycle reaching here asks for a rung ABOVE the one currently
        # held, but not always the SAME rung: one held contract's mark
        # coming and going toggles the target between L1_FROZEN and
        # L4_FULL every cycle, and a non-critical feed flipping
        # DEGRADED/HEALTHY toggles L3_REDUCED and L4_FULL the same way.
        # Resetting the streak whenever `target` differs -- the original
        # rule, exact-match only -- never confirms anything while the flap
        # continues: the count is stuck at 1 for as long as one source is
        # noisy, which is routinely the rest of a session, and the ladder
        # never leaves L0_HALTED even though every single cycle in the flap
        # asked for something better than L0 (survivors[51], ops-time-config#0).
        #
        # Keeping the streak alive whenever the new reading is STILL an
        # upgrade -- true of everything reaching this line, since the
        # downgrade/no-change case already returned above -- and tracking the
        # MOST CONSERVATIVE rung seen during it closes the deadlock without
        # ever promoting past what a single cycle actually measured: the
        # level applied on confirmation is always one that `_target` itself
        # returned on some cycle of the streak, never an average or a guess.
        #
        # `reason` is `_target`'s explanation for THIS cycle's `target`, which
        # is not necessarily `self._pending` -- a flap between L1 and L4 keeps
        # `self._pending` pinned at L1_FROZEN while a cycle in between reads
        # L4 ("all observed sources healthy"). Confirming with the bare
        # current-cycle `reason` stamped that L4 sentence onto a confirmed
        # L1_FROZEN, so an operator reading the history/error text was told
        # the desk was fully healthy at the exact moment it was frozen --
        # CLAUDE.md §7, "stale data is always visibly stale" applies to the
        # reason string as much as to the level. `_pending_reason` travels
        # WITH `_pending`, so confirmation always stamps the reason that
        # belongs to the level actually applied, not to whichever cycle
        # happened to push the count over the line.
        if self._pending is None or order.index(target) < order.index(self._pending):
            self._pending, self._pending_reason = target, reason
        elif target is self._pending:
            self._pending_reason = reason
        self._pending_count += 1
        if self._pending_count >= self.upgrade_confirmations:
            self._set(now, self._pending,
                      f"{self._pending_reason} (confirmed {self._pending_count}x)")
            self._pending, self._pending_reason, self._pending_count = None, None, 0
        return self._level

    def _set(self, now: dt.datetime, level: Level, reason: str) -> None:
        self._level = level
        self.history.append((now, level, reason))
