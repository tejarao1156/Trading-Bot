"""`classify_timing` never read the calendar it was handed.

Its window branch returned SCHEDULED only for ``SCHEDULED_CLASSES`` -- and the
very next line returned SCHEDULED for exactly those classes unconditionally. The
branch was dead, so timing was a pure function of the event class and the
schedule argument changed nothing. Measured by probe before the fix: inside the
Q3 earnings window (2026-10-20 16:00Z) and outside every window (2026-11-18
16:00Z), RECALL gave unscheduled/unscheduled, UNCLASSIFIED gave
unknown/unknown and MACRO gave scheduled/scheduled.

What that left unimplemented is written down twice in ``events.py``:
``MACRO_NOTE`` says the macro calendar exists to "tell `classify_timing` that a
morning's news is scheduled rather than a surprise", and the pre-open window's
comment says it exists "to colour the morning's news as scheduled". Neither
happened. A headline the classifier could not place, landing on an FOMC
afternoon or three days before earnings, was reported UNKNOWN -- "treated as
unscheduled" -- when the one thing known about it is that the market was
waiting for a published event.

The fix colours only what is not *known* to be unforeseen. A recall during an
earnings window still arrived without warning; that is a fact about the recall,
and the calendar does not overturn it.

Requirement zero: this must refuse no trade that was not already refused.
Every instant that puts a cluster inside a window also puts the engine inside
the same window -- ``marketview`` and the news endpoint both pass one ``now`` to
``classify_timing`` and to ``is_in_event_window`` -- and ``explain`` BLOCKS on
the window alone. So the recolouring changes the label and the blocker text,
never the action. The last test pins that, in both directions.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute.confidence import Action, explain
from tbot.data.events import (
    MACRO_SCHEDULE,
    SCHEDULED_CLASSES,
    TSLA_SCHEDULE,
    UNSCHEDULED_CLASSES,
    Timing,
    classify_timing,
    is_in_event_window,
)
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.market_calendar import ET

# Inside the Q3 2026 earnings window (2026-10-18 16:05 ET .. 10-22 16:05 ET),
# the instant the finding was probed at.
IN_EARNINGS = dt.datetime(2026, 10, 20, 16, 0, tzinfo=dt.UTC)
# The Sep 16 FOMC statement is 14:00 ET; its window is 13:30 .. 15:30 ET.
IN_FOMC = dt.datetime(2026, 9, 16, 14, 15, tzinfo=ET)
# The Oct 14 CPI release is 08:30 ET, pre-open; its window closes at 09:00 ET.
IN_CPI_PREOPEN = dt.datetime(2026, 10, 14, 8, 15, tzinfo=ET)
# Inside no window at all, the finding's control instant.
OUTSIDE = dt.datetime(2026, 11, 18, 16, 0, tzinfo=dt.UTC)
# The same FOMC day, after its window has closed.
FOMC_DAY_AFTER_WINDOW = dt.datetime(2026, 9, 16, 15, 45, tzinfo=ET)


def _cluster(event_class: EventClass, at: dt.datetime,
             title: str = "Tesla shares move on heavy volume") -> NewsCluster:
    item = NewsItem(news_id=f"n-{event_class}", source="x", title=title,
                    published_ts=at, ts_kind="published",
                    origin_domain="example.com", url="https://example.com/a")
    return NewsCluster(cluster_id=f"c-{event_class}", items=[item],
                       event_class=event_class)


def test_timing_ignored_the_calendar_the_blackout_reads():
    """The finding as an invariant: timing reads the calendar the engine does.

    ``explain`` BLOCKS on ``is_in_event_window``; ``classify_timing`` is meant to
    colour unplaceable news from the same calendar at the same instant. Swept
    every 15 minutes across September and October 2026 -- two jobs reports, two
    CPI pre-opens, two FOMC afternoons, the Q3 deliveries and the four-day
    earnings window -- an UNCLASSIFIED story must be SCHEDULED exactly when the
    blackout is open and UNKNOWN exactly when it is not. Before the fix every
    in-window instant came back UNKNOWN; colouring without the window check, or
    reading a narrower default calendar than the blackout does, fails the other
    half.

    The named instants the other tests use are checked first, because every
    claim below rests on them being where their comments say.
    """
    schedule = TSLA_SCHEDULE + MACRO_SCHEDULE
    assert is_in_event_window(IN_EARNINGS, schedule).name == "Q3 2026 earnings"
    assert is_in_event_window(IN_FOMC, schedule).kind == "macro"
    assert is_in_event_window(IN_CPI_PREOPEN, schedule).name.startswith("CPI")
    assert is_in_event_window(OUTSIDE, schedule) is None
    assert is_in_event_window(FOMC_DAY_AFTER_WINDOW, schedule) is None

    start = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    inside = outside = 0
    disagreements = []
    for step in range(61 * 96):
        at = start + dt.timedelta(minutes=15 * step)
        window = is_in_event_window(at)
        timing = classify_timing(_cluster(EventClass.UNCLASSIFIED, at), now=at)
        expected = Timing.SCHEDULED if window else Timing.UNKNOWN
        if window:
            inside += 1
        else:
            outside += 1
        if timing is not expected:
            disagreements.append((at.isoformat(), window and window.name, timing))
    # The sweep must actually cross both kinds of instant, or it proves nothing.
    assert inside > 100 and outside > 100, (inside, outside)
    assert not disagreements, disagreements[:5]


@pytest.mark.parametrize("at", [IN_EARNINGS, IN_FOMC, IN_CPI_PREOPEN],
                         ids=["earnings", "fomc", "cpi-preopen"])
def test_unplaceable_news_inside_an_event_window_was_left_unknown(at):
    """The finding itself. Inside a window, the calendar is the evidence."""
    cluster = _cluster(EventClass.UNCLASSIFIED, at)
    assert classify_timing(cluster, now=at) is Timing.SCHEDULED


def test_the_schedule_argument_changed_nothing():
    """The dead branch, stated directly: the calendar passed in must matter.

    With an empty schedule the same cluster at the same instant has no window
    to be coloured by, and must come back UNKNOWN. Before the fix both calls
    returned UNKNOWN, because the schedule was never consulted.
    """
    cluster = _cluster(EventClass.UNCLASSIFIED, IN_EARNINGS)
    assert classify_timing(cluster, now=IN_EARNINGS, schedule=[]) is Timing.UNKNOWN
    assert classify_timing(cluster, now=IN_EARNINGS) is Timing.SCHEDULED


@pytest.mark.parametrize("at", [OUTSIDE, FOMC_DAY_AFTER_WINDOW],
                         ids=["no-window", "fomc-day-after-window"])
def test_unplaceable_news_outside_every_window_stays_unknown(at):
    """The other direction. No window, no evidence -- unknown is not zero."""
    cluster = _cluster(EventClass.UNCLASSIFIED, at)
    assert classify_timing(cluster, now=at) is Timing.UNKNOWN


@pytest.mark.parametrize("event_class", sorted(UNSCHEDULED_CLASSES))
def test_a_window_does_not_make_a_surprise_scheduled(event_class):
    """A recall during earnings week still arrived without warning."""
    cluster = _cluster(event_class, IN_EARNINGS)
    assert classify_timing(cluster, now=IN_EARNINGS) is Timing.UNSCHEDULED
    assert classify_timing(cluster, now=IN_FOMC) is Timing.UNSCHEDULED


@pytest.mark.parametrize("event_class", sorted(SCHEDULED_CLASSES))
def test_window_gating_scheduled_classes_would_buy_into_priced_news(event_class):
    """The dead branch has a second, wrong fix: make it live.

    The branch this finding removed read ``SCHEDULED_CLASSES and a window``, as
    if a deliveries or macro story were scheduled only inside its window. The
    tempting repair of a dead branch is to delete the unconditional line after
    it so the branch "does something". That turns every such story outside a
    window into UNKNOWN -- and ``explain`` lets UNKNOWN trade, where SCHEDULED
    is WATCH with an "already priced" blocker. A 0.90 story about deliveries
    published the day after the window closes would then be bought. Class is
    decided first, window or not, and the reading says why.
    """
    for at in (IN_EARNINGS, OUTSIDE, FOMC_DAY_AFTER_WINDOW):
        timing = classify_timing(_cluster(event_class, at), now=at)
        assert timing is Timing.SCHEDULED, (event_class, at)
    reading = explain(0.9, direction="up", timing=classify_timing(
        _cluster(event_class, OUTSIDE), now=OUTSIDE), components={},
        sources=["x"], data=None, in_event_window=None)
    assert reading.action not in (Action.SMALL, Action.NORMAL)
    assert any("already priced" in b for b in reading.blockers)


def _class_only_timing(event_class: EventClass) -> Timing:
    """What `classify_timing` returned before the fix, for a plain headline."""
    if event_class in SCHEDULED_CLASSES:
        return Timing.SCHEDULED
    if event_class in UNSCHEDULED_CLASSES:
        return Timing.UNSCHEDULED
    return Timing.UNKNOWN


@pytest.mark.parametrize(
    "at", [IN_EARNINGS, IN_FOMC, IN_CPI_PREOPEN, OUTSIDE, FOMC_DAY_AFTER_WINDOW],
    ids=["earnings", "fomc", "cpi-preopen", "no-window", "fomc-day-after-window"])
@pytest.mark.parametrize("direction", ["up", "down"])
def test_reading_the_calendar_refuses_no_trade_that_was_not_already_refused(
        at, direction):
    """Requirement zero, in both directions, for every event class.

    Built exactly as `marketview` builds a news reading: the timing and the
    blackout both come from the same instant. Inside a window the action was
    already BLOCKED by the window, so recolouring UNKNOWN as SCHEDULED changes
    no order; outside every window the timing is unchanged, so nothing that
    used to trade is newly held back.
    """
    window = is_in_event_window(at)
    for event_class in EventClass:
        cluster = _cluster(event_class, at)
        kwargs = dict(direction=direction, components={}, sources=["x"],
                      data=None, in_event_window=window.name if window else None)
        now = explain(0.9, timing=classify_timing(cluster, now=at), **kwargs)
        before = explain(0.9, timing=_class_only_timing(event_class), **kwargs)
        assert now.action == before.action, (event_class, at)
        assert now.size_multiplier == before.size_multiplier, (event_class, at)
        if window is None:
            # Outside a window an unplaceable story still trades as before.
            if event_class is EventClass.UNCLASSIFIED:
                assert now.action is not Action.BLOCKED
                assert not now.blockers
        else:
            assert now.action is Action.BLOCKED
