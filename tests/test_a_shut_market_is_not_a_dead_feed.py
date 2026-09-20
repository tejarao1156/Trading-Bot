"""A weekend is a normal quiet spell, and it cost the bot every Monday entry.

Measured on the live process at 05:20 UTC on Sunday 2026-09-20:

    source            status   wall staleness   cadence   ratio
    cboe_delayed      dead          13,681 s       900 s   15.2x   CRITICAL
    marketwatch       dead          12,916 s     1,440 s    9.0x
    cnbc              degraded      25,608 s     6,480 s    4.0x

Every one of them was answering HTTP 200 with fresh items. The cadences are
**weekday** figures -- ``pr_newswire``'s own note in ``sources.py`` records the
provenance, "p90 inter-item gap 960s" across the twenty items the feed returns --
and press releases do not go out at weekends.

It costs money, not tidiness. ``cboe_delayed`` is ``critical``, and a dead
critical source routes the capability ladder to ``L2_DEFENSIVE``, whose
``may_open`` is False and whose ``size_multiplier`` is **0.0**. Not half size:
no entries at all, for the whole of Monday morning until the first feed
republishes.

The rule this restores is already in CLAUDE.md, paid for once already:
*"Using the median marked a healthy feed dead during a normal quiet spell."*

Measured effect of the fix, replaying the live registry above at a simulated
Monday 09:35 ET with **nothing at all published over the weekend** (the worst
case; in reality ``globe_newswire`` and ``pr_newswire`` both printed on the
Saturday):

    critical dead   BEFORE: ['cboe_delayed']      AFTER: []
    ladder          BEFORE: L2_DEFENSIVE          AFTER: L3_REDUCED
                    may_open False -> True, size_multiplier 0.0 -> 0.5

What does NOT change is the part that has teeth: ``benzinga`` and ``electrek``
stay impaired in that same replay, because their cadences are longer than a
session and are therefore wall-clock figures already.
"""
import datetime as dt

from tbot.market_calendar import ET
from tbot.ops.health import (
    CapabilityLadder,
    Level,
    SourceHealth,
    SourceRegistry,
    Status,
)

# Friday 2026-09-18 and Monday 2026-09-21, either side of an ordinary weekend.
FRI_CLOSE = dt.datetime(2026, 9, 18, 16, 0, tzinfo=ET)
SUNDAY = dt.datetime(2026, 9, 20, 1, 20, tzinfo=ET)
MON_OPEN = dt.datetime(2026, 9, 21, 9, 30, tzinfo=ET)


def _source(name, *, gap_s, critical=False, content_at, seen_at):
    h = SourceHealth(name=name, critical=critical, expected_gap_s=gap_s)
    h.record_success(seen_at, content_ts=content_at)
    return h


# ------------------------------------------------------- the staleness clock
def test_a_weekend_is_not_counted_against_a_weekday_feed_cadence():
    """``marketwatch``: 12,916s of wall clock, 0 seconds of market time."""
    h = _source("marketwatch", gap_s=1440,
                content_at=FRI_CLOSE - dt.timedelta(minutes=5),
                seen_at=SUNDAY)
    wall = h.staleness_s(SUNDAY)
    assert wall > 1440 * 5, "the wall clock must still be past the DEAD multiple"
    assert h.effective_staleness_s(SUNDAY) == 300.0, (
        "only the five minutes before Friday's close were publishing time")
    assert h.status(SUNDAY) is Status.HEALTHY


def test_a_feed_that_stopped_publishing_during_friday_still_dies_on_monday():
    """The fix must not become an amnesty. This is the half with teeth.

    Silent since Friday 10:00 ET is six hours of *market* time, which is past
    every multiple ``marketwatch``'s cadence has, and it stays past them all
    weekend and into Monday.
    """
    h = _source("marketwatch", gap_s=1440,
                content_at=dt.datetime(2026, 9, 18, 10, 0, tzinfo=ET),
                seen_at=SUNDAY)
    assert h.effective_staleness_s(SUNDAY) == 6 * 3600.0
    assert h.status(SUNDAY) is Status.DEAD
    assert h.status(MON_OPEN + dt.timedelta(minutes=5)) is Status.DEAD


def test_a_cadence_longer_than_a_session_is_never_given_weekend_credit():
    """``electrek`` declares 146,880s from a measured 1.7 items a day.

    That figure already contains every night between those items, so removing
    closed hours from the elapsed side would count the same closure twice and
    could leave an abandoned feed reading healthy for a month. The basis test is
    the calendar's own session length, not a number written down here.
    """
    h = _source("electrek", gap_s=146_880,
                content_at=FRI_CLOSE - dt.timedelta(minutes=5),
                seen_at=SUNDAY)
    assert not h.cadence_is_intrasession(SUNDAY)
    assert h.effective_staleness_s(SUNDAY) == h.staleness_s(SUNDAY), (
        "a wall-clock cadence was quietly judged on a session clock")


def test_the_session_length_that_decides_the_basis_comes_from_the_calendar():
    """2026 has exactly two 13:00 ET closes, and a hard-coded list rots.

    On 27 November the session is 12,600 seconds, so a source declaring a
    20,000-second cadence is a wall-clock source *that day* and an intrasession
    one on an ordinary 23,400-second day. Nothing here asserts the constants;
    both are read from ``pandas_market_calendars``.
    """
    from tbot.market_calendar import regular_session_seconds

    assert regular_session_seconds(dt.date(2026, 11, 27)) == 12_600.0
    assert regular_session_seconds(dt.date(2026, 9, 18)) == 23_400.0

    h = _source("half_day", gap_s=20_000, content_at=FRI_CLOSE, seen_at=SUNDAY)
    half = dt.datetime(2026, 11, 27, 18, 0, tzinfo=ET)
    full = dt.datetime(2026, 9, 18, 18, 0, tzinfo=ET)
    assert not h.cadence_is_intrasession(half)
    assert h.cadence_is_intrasession(full)


def test_the_page_is_told_which_clock_the_age_was_judged_on():
    """A dashboard that silently stopped ageing a feed would be the same defect.

    "Stale data is always visibly stale." A fix that quietly freezes the clock
    over a weekend, with nothing on the page saying so, is the
    looks-fine-while-the-feed-is-dead failure wearing the fix's clothes.
    """
    h = _source("marketwatch", gap_s=1440,
                content_at=FRI_CLOSE - dt.timedelta(minutes=5), seen_at=SUNDAY)
    basis = h.staleness_basis(SUNDAY)
    assert "market hours only" in basis
    assert "shut market" in basis
    assert "300" in basis, "the market-time figure itself is not in the words"

    wall = _source("electrek", gap_s=146_880, content_at=FRI_CLOSE,
                   seen_at=SUNDAY).staleness_basis(SUNDAY)
    assert "wall clock" in wall


# ------------------------------------------------- what it actually cost: L2
def test_a_weekend_quiet_critical_source_does_not_shut_the_desk_on_monday():
    """The money assertion. ``L2_DEFENSIVE.size_multiplier`` is 0.0, not 0.5.

    This is the whole reason the fix is urgent rather than tidy. Before it,
    ``cboe_delayed`` -- critical, answering, its content merely from Friday --
    routed the ladder to a level that opens nothing.
    """
    reg = SourceRegistry()
    cboe = reg.register("cboe_delayed", critical=True, expected_gap_s=900)
    news = reg.register("marketwatch", expected_gap_s=1440)
    # Both answered on Friday afternoon and have been quiet since, as they were.
    cboe.record_success(SUNDAY, content_ts=FRI_CLOSE - dt.timedelta(minutes=5))
    news.record_success(SUNDAY, content_ts=FRI_CLOSE - dt.timedelta(minutes=5))

    at = MON_OPEN + dt.timedelta(minutes=5)
    assert reg.critical_dead(at) == [], (
        "a source answering 200 with Friday's content is not a dead source")

    lad = CapabilityLadder(reg)
    for _ in range(4):
        lad.evaluate(at, market_open=True)
    assert lad.level is Level.L4_FULL
    assert lad.level.may_open
    assert lad.level.size_multiplier > 0.0, (
        "the desk may open but at zero size, which is not opening")


def test_l2_defensive_really_does_open_nothing_so_the_stakes_are_not_hearsay():
    """Guards the premise of the test above rather than trusting the docstring."""
    assert Level.L2_DEFENSIVE.may_open is False
    assert Level.L2_DEFENSIVE.size_multiplier == 0.0
    assert Level.L3_REDUCED.may_open is True
    assert Level.L3_REDUCED.size_multiplier == 0.5


# ------------------------------------------------ a 200 with nothing in it
def test_a_200_carrying_zero_items_is_not_health():
    """``bing_news``: HTTP 200, 662 bytes, zero items, reported HEALTHY.

    And it supplied 90.5% of the news corpus while doing it. The staleness check
    could never catch this on its own: an empty parse leaves ``last_content_ts``
    frozen at the last *real* item, so the age creeps up from a recent stamp
    instead of jumping, and against a 30,600s cadence it sat at 0.94 of the
    limit -- measured live, ``healthy``, staleness 28,753s.
    """
    now = dt.datetime(2026, 9, 18, 11, 0, tzinfo=ET)
    h = SourceHealth(name="bing_news", expected_gap_s=30_600)
    h.record_success(now, content_ts=now - dt.timedelta(seconds=60), usable=True)
    assert h.status(now) is Status.HEALTHY

    for _ in range(h.unusable_limit):
        h.record_success(now, content_ts=None, usable=False)
    assert h.status(now) is Status.DEGRADED, (
        "three consecutive 200s with nothing in them still read as health")


def test_one_quiet_poll_is_not_a_failure():
    """A feed is allowed to be quiet, and a truncated body happens."""
    now = dt.datetime(2026, 9, 18, 11, 0, tzinfo=ET)
    h = SourceHealth(name="bing_news", expected_gap_s=30_600)
    h.record_success(now, content_ts=now - dt.timedelta(seconds=60), usable=True)
    for _ in range(h.unusable_limit - 1):
        h.record_success(now, content_ts=None, usable=False)
    assert h.status(now) is Status.HEALTHY
    # And one good body clears the count rather than leaving it latched.
    h.record_success(now, content_ts=now, usable=True)
    assert h.consecutive_unusable == 0


def test_an_unstated_item_count_is_never_read_as_an_empty_body():
    """Unknown is not zero -- the rule that made this a keyword and not a count.

    The 304 path knows only that the host answered; the chain path reports
    usability through the router's attempt record. Neither says how many items
    came back, and reading their silence as "zero" would degrade every source
    that serves a long cache window.
    """
    now = dt.datetime(2026, 9, 18, 11, 0, tzinfo=ET)
    h = SourceHealth(name="cboe_delayed", critical=True, expected_gap_s=900)
    h.record_success(now, content_ts=now - dt.timedelta(seconds=60), usable=True)
    for _ in range(h.unusable_limit * 3):
        h.record_success(now)                       # a 304: nothing was said
    assert h.consecutive_unusable == 0
    assert h.status(now) is Status.HEALTHY


def test_the_empty_200_counter_has_a_writer_on_the_live_news_path():
    """Tests prove a component works; they do not prove anyone calls it.

    ``Fetcher.record_content`` is the single place a parsed news body reaches
    the health record, and it is called only on a fresh body -- never on a 304,
    a not-due skip or a failure. So the ``usable`` it passes is a measurement,
    and this asserts the wire exists rather than that the counter can count.
    """
    from tbot.data.fetch import Fetcher

    reg = SourceRegistry()
    h = reg.register("bing_news", expected_gap_s=30_600)
    f = Fetcher(registry=reg)
    now = dt.datetime(2026, 9, 18, 11, 0, tzinfo=ET)
    try:
        f.record_content("bing_news", now, now - dt.timedelta(seconds=30))
        assert h.consecutive_unusable == 0
        for _ in range(h.unusable_limit):
            f.record_content("bing_news", now, None)
    finally:
        f.close()
    assert h.consecutive_unusable == h.unusable_limit
    assert h.status(now) is Status.DEGRADED, (
        "the live news path records an empty parse as an unqualified success")


# ------------------------------------------------------------- never raises
def test_the_health_check_answers_on_the_wall_clock_when_the_calendar_cannot():
    """A cycle never raises, and a failing calendar must not take the ladder.

    The fallback is the *strict* reading: the uncorrected wall clock, which is
    the behaviour that was there before any of this.
    """
    import tbot.ops.health as health_mod

    h = _source("marketwatch", gap_s=1440,
                content_at=FRI_CLOSE - dt.timedelta(minutes=5), seen_at=SUNDAY)
    real = health_mod.SourceHealth.cadence_is_intrasession

    def boom(self, now):
        raise RuntimeError("the calendar is unavailable")

    health_mod.SourceHealth.cadence_is_intrasession = boom
    try:
        assert h.effective_staleness_s(SUNDAY) == h.staleness_s(SUNDAY)
        assert h.status(SUNDAY) is Status.DEAD
    finally:
        health_mod.SourceHealth.cadence_is_intrasession = real


# --------------------------------------- a feed empty by design is not broken
def test_an_empty_body_never_degrades_a_source_that_is_empty_by_nature():
    """The counter sat at method level, so it applied to sparse sources too.

    "Sparse sources are judged on request success, not content age. Tesla files
    8-Ks a median of 21 days apart; treating that as staleness killed a working
    tier-one source." The empty-200 counter reintroduced exactly that, in the
    commit that quotes the rule.

    ``Fetcher.record_content`` passes ``usable=content_ts is not None`` for
    every news spec -- ``sources.py:531`` is inside ``_poll_one``, which has no
    sparse branch -- so a sparse feed whose body carries no *timestamped* item
    walks into the counter on every poll.

    MEASURED on these classes before the fix: ``sec_edgar`` HEALTHY with a
    60-day-old real filing, DEGRADED after three such bodies, while its own
    ``staleness_basis`` still read "sparse: judged on request success, not
    content age". The row contradicted itself.
    """
    now = dt.datetime(2026, 9, 21, 11, 0, tzinfo=ET)
    h = SourceHealth(name="sec_edgar", sparse=True, expected_gap_s=1_840_000)
    h.record_success(now, content_ts=now - dt.timedelta(days=60), usable=True)
    assert h.status(now) is Status.HEALTHY, "a 21-day filing cadence is normal"

    for _ in range(h.unusable_limit * 2):
        h.record_success(now, content_ts=None, usable=False)
    assert h.status(now) is Status.HEALTHY, (
        "a sparse source degraded on an empty body; nasdaq_halts is EMPTY BY "
        "DESIGN on a day with no halts, and one impaired source caps the "
        "ladder at L3_REDUCED -- half size and a 0.75 confidence ceiling")
    assert h.consecutive_unusable == h.unusable_limit * 2, (
        "the count must still be kept and drawn, just not acted on")
    assert "request success" in h.staleness_basis(now), (
        "the row would say one thing and the status another")


def test_a_dense_source_still_degrades_on_an_empty_body():
    """The exemption is for sparse sources and for nothing else.

    `bing_news` is not sparse -- it is a 30,600s cadence feed that answered 200
    with 662 bytes and zero items while supplying 90.5% of the corpus. Widening
    the exemption to every source would hand that defect straight back.
    """
    now = dt.datetime(2026, 9, 21, 11, 0, tzinfo=ET)
    h = SourceHealth(name="bing_news", sparse=False, expected_gap_s=30_600)
    h.record_success(now, content_ts=now - dt.timedelta(seconds=60), usable=True)
    for _ in range(h.unusable_limit):
        h.record_success(now, content_ts=None, usable=False)
    assert h.status(now) is Status.DEGRADED


def test_a_sparse_source_answering_with_nothing_does_not_cap_the_ladder():
    """The consequence, priced. One impaired source is half size for the desk."""
    now = dt.datetime(2026, 9, 21, 11, 0, tzinfo=ET)
    reg = SourceRegistry()
    chain = reg.register("nasdaq_chain", critical=True, expected_gap_s=900.0)
    chain.record_success(now, content_ts=now - dt.timedelta(seconds=60),
                         usable=True)
    halts = reg.register("nasdaq_halts", expected_gap_s=1_840_000, sparse=True)
    halts.record_success(now, content_ts=now - dt.timedelta(days=3), usable=True)
    for _ in range(halts.unusable_limit):
        halts.record_success(now, content_ts=None, usable=False)

    ladder = CapabilityLadder(reg)
    for _ in range(3):
        ladder.evaluate(now, market_open=True)
    assert ladder.level is Level.L4_FULL, (
        "a day with no trading halts pinned the desk to half size")


# ------------------------------- the lenient half of the session-aware clock
def test_before_the_bell_a_feed_dead_since_friday_reads_healthy():
    """The cost of the fix, pinned, because the docstring got it backwards.

    ``market_seconds_between`` counts the regular session and nothing wider.
    That removes seconds from every age, so it is the LENIENT reading -- an
    earlier draft of its docstring claimed the opposite, that it could "never
    hide staleness" from the wall clock, which is the one thing it does.

    This is not a bug report against the fix. A weekday cadence judged against a
    weekend is what routed the desk to L2_DEFENSIVE and opened nothing on a
    Monday. It IS a loss of cover that used to exist by accident, and it is
    pinned here so nobody rediscovers it as a surprise on a Monday morning.
    """
    silent_since = FRI_CLOSE
    for at, expect_eff, expect in [
            (dt.datetime(2026, 9, 21, 9, 0, tzinfo=ET), 0.0, Status.HEALTHY),
            (dt.datetime(2026, 9, 21, 9, 29, tzinfo=ET), 0.0, Status.HEALTHY),
            (dt.datetime(2026, 9, 21, 9, 35, tzinfo=ET), 300.0, Status.HEALTHY),
            (dt.datetime(2026, 9, 21, 10, 45, tzinfo=ET), 4500.0, Status.DEGRADED)]:
        h = SourceHealth(name="cboe_delayed", critical=True, expected_gap_s=900.0)
        h.record_success(at, content_ts=silent_since)
        assert h.effective_staleness_s(at) == expect_eff
        assert h.status(at) is expect, f"at {at:%H:%M} ET"
        assert h.staleness_s(at) > 230_000, "the wall clock must still be huge"

    # And the row says so rather than hiding it: the basis is what makes the
    # substitution visible instead of silent.
    at = dt.datetime(2026, 9, 21, 9, 0, tzinfo=ET)
    h = SourceHealth(name="cboe_delayed", critical=True, expected_gap_s=900.0)
    h.record_success(at, content_ts=silent_since)
    basis = h.staleness_basis(at)
    assert "shut market" in basis and "market hours only" in basis, (
        "a feed silent since Friday reads healthy and the page does not say "
        "which clock decided that")


def test_the_narrow_window_never_reports_more_staleness_than_the_wall_clock():
    """The half of the old claim that was true, kept and made a test.

    Market seconds are a subset of wall seconds, so the effective age is a
    floor-free *reduction*. Stating it as a test is what stops the next reader
    re-deriving the inverted safety argument from the arithmetic.
    """
    from tbot.market_calendar import market_seconds_between

    spans = [(FRI_CLOSE, dt.datetime(2026, 9, 21, 9, 0, tzinfo=ET)),
             (FRI_CLOSE, dt.datetime(2026, 9, 21, 12, 0, tzinfo=ET)),
             (dt.datetime(2026, 9, 18, 10, 0, tzinfo=ET),
              dt.datetime(2026, 9, 18, 15, 0, tzinfo=ET)),
             (SUNDAY, MON_OPEN)]
    for a, b in spans:
        wall = (b - a).total_seconds()
        assert 0.0 <= market_seconds_between(a, b) <= wall, (
            "the session window reported MORE staleness than the wall clock, "
            "which would mean it is inventing closed hours")
