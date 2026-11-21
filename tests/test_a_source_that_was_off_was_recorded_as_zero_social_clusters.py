"""L-5 (c) = G5 review D13 (21 Nov 2026), named after the mistake: with StockTwits off the pre-market
call record said "up 0 / down 0 / unclear 0" where "source off" is the truth.

F-SW1 shipped the StockTwits source disabled (the terms reason is in ``data/sources.py``). The
pre-market recorder still wrote its social tallies as integers, so a morning with the source OFF and
a morning on which it ANSWERED and found nothing were the same row, and the "stocktwits" input view
printed a measured zero. Unknown is not zero (CLAUDE.md section 2): the tallies are now ``None``
(NULL in the record, and "no value" in the input view, which already reads ``None`` as unknown) unless
a social source answered within the hour or a social cluster is in the window.

Record only. Social clusters never vote (CC8) and ``_news_healthy`` skips social feeds, so no call and
no ``news_net`` changes; the one reader that reads the tallies as numbers, the social stratum, already
read ``None`` as "silent".
"""
from __future__ import annotations

import datetime as dt

import pytest
from _premarket_support import (
    MON,
    SESSION,
    SYMBOL,
    NewsFeedState,
    Providers,
    et,
    gap_quote,
    healthy_feeds,
    make_db,
    recorder,
)

from tbot.compute import premarket as pm
from tbot.compute.premarket import NewsVote
from tbot.learning.premarket import build_view
from tbot.storage import premarket_call as store

CALLED = et(9, 25)
SOCIAL_COLUMNS = ("social_up", "social_down", "social_unclear",
                  "social_up_conf", "social_down_conf", "social_unclear_conf")
READING_FIELDS = SOCIAL_COLUMNS


def _off(at: dt.datetime) -> list[NewsFeedState]:
    """The news feeds with the social one OFF: a healthy non-social feed, and the social feed either
    never heard from (``last_success`` None, as the registry reports a source that was never polled)."""
    return [NewsFeedState("reuters_business", False, at - dt.timedelta(minutes=5)),
            NewsFeedState("stocktwits", True, None)]


def _fields(reading: pm.NewsReading) -> tuple:
    return tuple(getattr(reading, f) for f in READING_FIELDS)


def test_a_source_that_was_off_was_recorded_as_zero_social_clusters():
    reading = pm.read_news([], _off(CALLED), SESSION, CALLED)
    assert _fields(reading) == (None,) * 6, (
        "a social source that never answered was recorded as a measured zero")
    assert reading.ok is True, "the non-social feed is healthy: the news reading is unchanged"


def test_no_social_feed_in_the_health_list_at_all_is_unknown_too():
    only_news = [NewsFeedState("reuters_business", False, CALLED - dt.timedelta(minutes=5))]
    assert _fields(pm.read_news([], only_news, SESSION, CALLED)) == (None,) * 6
    assert _fields(pm.read_news([], None, SESSION, CALLED)) == (None,) * 6


def test_a_social_source_that_answered_and_found_nothing_is_a_measured_zero():
    reading = pm.read_news([], healthy_feeds(CALLED), SESSION, CALLED)
    assert _fields(reading) == (0, 0, 0, 0.0, 0.0, 0.0)


def test_a_social_source_silent_for_over_an_hour_is_unknown_not_zero():
    stale = [NewsFeedState("reuters_business", False, CALLED - dt.timedelta(minutes=5)),
             NewsFeedState("stocktwits", True,
                           CALLED - dt.timedelta(minutes=pm.NEWS_OK_WITHIN_MIN + 1))]
    assert _fields(pm.read_news([], stale, SESSION, CALLED)) == (None,) * 6


def test_a_social_answer_dated_after_the_call_is_not_an_answer():
    future = [NewsFeedState("reuters_business", False, CALLED - dt.timedelta(minutes=5)),
              NewsFeedState("stocktwits", True, CALLED + dt.timedelta(minutes=1))]
    assert _fields(pm.read_news([], future, SESSION, CALLED)) == (None,) * 6


def test_a_social_cluster_in_the_window_is_counted_whatever_the_feed_says():
    """The clusters are the evidence: with a social cluster in the window the tallies are real
    counts even when the health list says nothing about the social feed."""
    votes = [NewsVote("st", "down", 0.30, et(8, 0), True)]
    reading = pm.read_news(votes, _off(CALLED), SESSION, CALLED)
    assert (reading.social_up, reading.social_down, reading.social_unclear) == (0, 1, 0)
    assert reading.social_down_conf == pytest.approx(0.30)


def test_the_social_tallies_never_moved_the_call_or_the_net():
    """No decision depends on them: the same news with the source off and on gives one call."""
    votes = [NewsVote("n", "up", 0.8, et(6, 0), False)]
    off = pm.read_news(votes, _off(CALLED), SESSION, CALLED)
    on = pm.read_news(votes, healthy_feeds(CALLED), SESSION, CALLED)
    assert (off.net, off.ok, off.up, off.down, off.unclear) == (
        on.net, on.ok, on.up, on.down, on.unclear)
    gap = pm.read_gap(gap_quote(gap=0.008), SESSION, CALLED)
    assert pm.decide(gap, off) == pm.decide(gap, on)


def test_the_record_and_the_input_view_said_zero_for_a_source_that_was_off(tmp_path):
    """Through the recorder: the row holds NULL, and the "stocktwits" input view has no value."""
    conn = make_db(tmp_path)
    providers = Providers(quote=gap_quote(gap=0.008), feeds_fn=_off)
    recorder(conn, providers).run(CALLED)
    row = store.get_row(conn, MON, SYMBOL)
    assert row is not None
    assert [row[c] for c in SOCIAL_COLUMNS] == [None] * 6, "the source was off; the row says zero"
    view = build_view(conn, et(9, 26))
    stocktwits = next(i for i in view.today.inputs if i.name == "stocktwits")
    assert stocktwits.value is None


def test_the_record_kept_a_measured_zero_when_the_source_answered(tmp_path):
    conn = make_db(tmp_path)
    recorder(conn, Providers(quote=gap_quote(gap=0.008))).run(CALLED)
    row = store.get_row(conn, MON, SYMBOL)
    assert [row[c] for c in SOCIAL_COLUMNS] == [0, 0, 0, 0.0, 0.0, 0.0]
    view = build_view(conn, et(9, 26))
    stocktwits = next(i for i in view.today.inputs if i.name == "stocktwits")
    assert stocktwits.value == "up 0 / down 0 / unclear 0"

