"""The real Q3 deliveries headline read UNCLEAR because of one inflection.

Found 4 Oct 2026 by the LLM-integration research (lens A, finding F12) and
reproduced on the stored corpus before any fix:

    "Tesla reports 486,532 vehicle deliveries for third quarter, topping
     expectation"   -> unclear

The bullish pattern needed ``top``, ``tops`` or ``topped`` followed by the
*plural* ``expectations``. "topping" had no entry at all and "expectation" in
the singular did not match. The headline is a delivery beat in plain words, and
it was the one headline on the day that mattered.

This file is the regression test for that exact mistake and the guard that the
repair moved nothing else. Measured on the stored corpus (107,197 news rows,
23,591 distinct titles, 4 Oct 2026, read-only): exactly ONE distinct title
changes direction (unclear -> up) when the one pattern is replaced, and it is
the one above. That measurement is repeated by a read-only script before merge
rather than asserted here, because a test cannot see the corpus.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute.polarity import direction_for_cluster, read_polarity
from tbot.data.news import EventClass, NewsCluster, NewsItem

Q3 = "Tesla reports 486,532 vehicle deliveries for third quarter, topping expectation"


def _cluster(*titles: str, event: EventClass = EventClass.DELIVERIES) -> NewsCluster:
    at = dt.datetime(2026, 10, 2, 13, 0, tzinfo=dt.UTC)
    return NewsCluster(
        cluster_id="c", event_class=event,
        items=[NewsItem(news_id=f"n{i}", source="cnbc", title=t,
                        published_ts=at, origin_domain="cnbc.com")
               for i, t in enumerate(titles)])


def test_a_deliveries_beat_that_said_topping_expectation_read_unclear():
    p = read_polarity(Q3)
    assert p.direction == "up", p
    assert "topping" in p.bullish_hits, p


@pytest.mark.parametrize("title", [
    "Tesla reports deliveries, topping expectations",
    "Tesla delivers 486,532 vehicles, topping estimates",
    "Tesla topping Wall Street forecasts",
    "Tesla topping consensus on deliveries",
    "Tesla tops expectation",
    "Tesla top expectation",
    "Tesla topped estimates",
    # the stored headline that already read correctly must not move
    "$TSLA delivered 486,532 vehicles in Q3, topping Wall Street forecasts. "
    "The total remained below last year’s record as Europe recovered.",  # noqa: RUF001
    "Rivian tops Q3 delivery expectations, reconfirms 2026 guidance",
])
def test_every_inflection_of_top_before_an_estimate_noun_reads_up(title):
    assert read_polarity(title).direction == "up", read_polarity(title)


def test_the_stored_topping_headline_that_read_up_still_does_so_on_its_own_words():
    """The stored $TSLA post also carries ``beats`` (in its URL) and ``record``,
    so it read up before the repair for the wrong reasons. With the URL and the
    "record" sentence removed it must read up on "topping" alone."""
    p = read_polarity("$TSLA delivered 486,532 vehicles in Q3, topping Wall Street forecasts.")
    assert p.direction == "up", p
    assert p.bullish_hits == ["topping"], p


@pytest.mark.parametrize("title", [
    # stored headlines that read unclear before and must after: a building,
    # a ceremony, a different word, a chart pattern
    "CTA Construction Managers Celebrates Steel Topping Off at New Melrose "
    "Fire Engine 2 Station",
    'Craig Hospital Celebrates "Topping Out" Ceremony for Transformative Campus Expansion',
    "$DJT $QQQ $SPY $TSLA \n\nStopping U.S. diesel exports would create a brief "
    "domestic surplus before backfiring and ultimately driving fuel prices even higher.",
    "A little topping tail isn&#39;t necessarily a problem, but watch the 8-day. "
    "A break below that, particularly if yesterday’s low around $338 goes quickly",  # noqa: RUF001
    # and synthetic ones: no estimate noun follows, or a sentence ends first
    "Tesla stock topping list of worst performers",
    "Tesla stock topping out near 480. Analysts update estimates",
])
def test_a_topping_that_is_not_a_beat_stays_unclear(title):
    """The new inflection needs the same estimate noun the others need."""
    assert read_polarity(title).direction == "unclear", read_polarity(title)


def test_a_negated_topping_still_flips_to_down():
    assert read_polarity("Tesla not topping expectations").direction == "down"


def test_a_mixed_headline_with_topping_is_unclear_not_directional():
    """Unclear is a real answer, and "tops ... but shares fall" already reads
    this way. The one consequence of the repair on a synthetic mixed headline is
    that it now reads like its sibling (it read DOWN on "fall" alone before)."""
    title = "Tesla topping expectations but shares fall"
    assert read_polarity(title).direction == "unclear", read_polarity(title)
    assert read_polarity("Tesla tops expectations but shares fall").direction == "unclear"


def test_the_cluster_resolver_reads_the_headline_the_same_way():
    assert direction_for_cluster(_cluster(Q3)) == "up"


def test_the_engine_reads_the_topping_headline_as_a_call_when_it_clears_the_floor(snapshot):
    """End to end, the path that trades: ``build_view`` takes the resolver's
    direction as the news reading. A four-outlet cluster of this headline clears
    the 0.40 floor and must come out UP, not skipped as unclear."""
    from tbot.compute.marketview import NEWS_FLOOR, build_view
    from tbot.data.news import score_cluster

    at = snapshot.ingest_ts
    origins = ("reuters.com", "bloomberg.com", "cnbc.com", "wsj.com")
    cluster = NewsCluster(
        cluster_id="q3", event_class=EventClass.DELIVERIES,
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=Q3,
                        published_ts=at - dt.timedelta(minutes=5), origin_domain=o)
               for i, o in enumerate(origins)])
    assert score_cluster(cluster, at, ceiling=1.0).confidence >= NEWS_FLOOR, (
        "this fixture must clear the news floor to exercise the trading path")
    view = build_view(snapshot, [cluster], now=at)
    assert view.carried_by == "news"
    assert view.reading.direction == "up"
