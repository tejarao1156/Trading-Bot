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

from tbot.compute import polarity
from tbot.compute.polarity import direction_for_cluster, read_polarity
from tbot.data.news import EventClass, NewsCluster, NewsItem

Q3 = "Tesla reports 486,532 vehicle deliveries for third quarter, topping expectation"


@pytest.fixture(autouse=True)
def _the_widened_reading_is_switched_on(monkeypatch):
    """This file pins the WIDENED reading, which decides only while
    ``news_widened_direction_enabled`` is true. It ships False (NEWS-SWITCH), so
    these tests run with it on; ``tests/test_a_widened_direction_reading_reached_
    a_score_while_the_switch_was_off.py`` pins the other side. No assertion in
    this file changed."""
    monkeypatch.setattr(polarity, "_widened_switch", True)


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
    "TESLA TOPPING EXPECTATIONS",          # the match is not case sensitive
    # the stored headline that already read correctly must not move
    "$TSLA delivered 486,532 vehicles in Q3, topping Wall Street forecasts. "
    "The total remained below last year’s record as Europe recovered.",  # noqa: RUF001
    "Rivian tops Q3 delivery expectations, reconfirms 2026 guidance",
])
def test_every_inflection_of_top_before_an_estimate_noun_reads_up(title):
    assert read_polarity(title).direction == "up", read_polarity(title)


@pytest.mark.parametrize("noun", ["estimate", "estimates", "expectation", "expectations",
                                  "forecast", "forecasts", "consensus"])
@pytest.mark.parametrize("verb", ["top", "tops", "topped", "topping"])
def test_every_inflection_of_top_reads_up_before_every_estimate_noun(verb, noun):
    """The full grid. The two additions (``topping`` and the singular
    ``expectation``) are two corners of it; a grid is what stops a later edit
    from repairing one corner and dropping another (the singular ``estimate``
    and ``forecast`` had no test at all)."""
    title = f"Tesla {verb} {noun} on third quarter deliveries"
    p = read_polarity(title)
    assert p.direction == "up", p
    assert p.bullish_hits == [verb], p


def test_the_stored_topping_headline_that_read_up_still_does_so_on_its_own_words():
    """The stored $TSLA post also carries ``beats`` (in its URL) and ``record``,
    so it read up before the repair for the wrong reasons. With the URL and the
    "record" sentence removed it must read up on "topping" alone."""
    p = read_polarity("$TSLA delivered 486,532 vehicles in Q3, topping Wall Street forecasts.")
    assert p.direction == "up", p
    assert p.bullish_hits == ["topping"], p


@pytest.mark.parametrize("title", [
    # stored headlines that read unclear before and must after: a building,
    # a ceremony, a chart pattern. None has an estimate noun, so each is held by
    # the noun requirement (lookahead) alone and fails if it is removed.
    "CTA Construction Managers Celebrates Steel Topping Off at New Melrose "
    "Fire Engine 2 Station",
    'Craig Hospital Celebrates "Topping Out" Ceremony for Transformative Campus Expansion',
    "A little topping tail isn&#39;t necessarily a problem, but watch the 8-day. "
    "A break below that, particularly if yesterday’s low around $338 goes quickly",  # noqa: RUF001
    # and synthetic ones: no estimate noun follows
    "Tesla stock topping list of worst performers",
])
def test_a_topping_that_is_not_a_beat_stays_unclear(title):
    """The new inflection needs the same estimate noun the others need."""
    assert read_polarity(title).direction == "unclear", read_polarity(title)


STORED_STOPPING = (
    "$DJT $QQQ $SPY $TSLA \n\nStopping U.S. diesel exports would create a brief "
    "domestic surplus before backfiring and ultimately driving fuel prices even higher.")


def test_the_naive_substring_repair_read_a_stored_stopping_headline_as_a_beat():
    """Mistake guarded: the lazy repair, a bare ``top(s|ped|ping)?`` with no word
    boundary and no estimate noun. The stored "Stopping U.S. diesel exports ..."
    post contains the letters "topping" and reads UP under it.

    This headline has no estimate noun and a full stop after "U.S.", so it is
    held by the two guards TOGETHER and is killed only by the combined defect
    (mutation PM3n). Each guard alone is pinned by its own test in this file
    (``test_stopping_was_read_as_topping_an_estimate`` for the boundary,
    ``test_a_topping_that_is_not_a_beat_stays_unclear`` for the noun)."""
    p = read_polarity(STORED_STOPPING)
    assert p.direction == "unclear", p
    assert not p.bullish_hits, p


@pytest.mark.parametrize("stop", [".", "?", "!", ";"])
def test_a_sentence_end_between_topping_and_the_estimate_noun_stays_unclear(stop):
    """The estimate noun must belong to the same sentence as the verb. Each of
    the four stops is its own guard: the ``[^.?!;]`` class loses one character
    per mutation, and only the full-stop was pinned."""
    title = f"Tesla stock topping out near 480{stop} Analysts update estimates"
    assert read_polarity(title).direction == "unclear", read_polarity(title)


@pytest.mark.parametrize("title", [
    # the letters t-o-p-p-i-n-g inside "Stopping", with an estimate noun in reach.
    # "stopping" is an everyday word and the -ping inflection made it a live
    # collision; "stops" and "stopped" (-> tops, topped) and "desktop" (-> top)
    # are the same family and were already live.
    "Stopping Tesla exports would trim delivery estimates",
    "Stopping the Cybertruck line is not in the forecasts",
    "Tesla stops publishing delivery estimates",
    "Tesla stopped sharing its own expectations",
    "Tesla desktop app now shows the consensus",
])
def test_stopping_was_read_as_topping_an_estimate(title):
    """Mistake guarded: matching ``top`` inside a longer word. With the leading
    ``\\b`` removed, "Stopping ... estimates" reads UP (a beat) because the letters
    "topping" sit inside "Stopping". The estimate noun is present on purpose, so
    the noun requirement cannot be what keeps these unclear."""
    p = read_polarity(title)
    assert p.direction == "unclear", p
    assert not p.bullish_hits, p


@pytest.mark.parametrize("title", [
    # a word that STARTS with top and goes on: topics, toppings, topology
    "Hot topics for Tesla estimates this week",
    "Pizza toppings consensus ahead of the vote",
    "Tesla topology of forecasts is changing",
])
def test_a_word_that_only_begins_with_top_was_read_as_topping(title):
    """Mistake guarded: ending the verb without a word boundary. "topics" then
    reads as ``top`` plus an estimate noun and the headline reads UP."""
    p = read_polarity(title)
    assert p.direction == "unclear", p
    assert not p.bullish_hits, p


@pytest.mark.parametrize("title", [
    # the noun must be a word of its own: it was found inside under/over-estimate
    "Tesla stock topping out as analysts underestimate demand",
    "Tesla topping out while Wall Street overestimates demand",
    # ... and the word must end there: estimated, forecaster, forecasting
    "Tesla stock topping out near the estimated peak",
    "Tesla stock topping out says one forecaster",
    "Tesla stock topping out in forecasting models",
])
def test_an_estimate_noun_inside_another_word_was_read_as_an_estimate(title):
    """Mistake guarded: no word boundary round the estimate noun. "underestimate"
    contains "estimate" and "estimated" begins with it; neither is an estimate
    that was topped."""
    p = read_polarity(title)
    assert p.direction == "unclear", p
    assert not p.bullish_hits, p


def _gap(n: int) -> str:
    """Exactly ``n`` characters of neutral filler: a space, one long word, a space."""
    assert n >= 2
    return " " + "w" * (n - 2) + " "


@pytest.mark.parametrize("gap, expected", [
    (2, "up"), (25, "up"), (39, "up"), (40, "up"),       # inside the window
    (41, "unclear"), (60, "unclear"), (80, "unclear"),   # outside it
])
def test_the_topping_window_is_exactly_forty_characters(gap, expected):
    """The brief required the 40-character window unchanged. The pairs 40/41 pin
    both edges: a window of 39 fails the 40, a window of 41 or 80 fails the 41,
    and a window of 20 fails the 25."""
    title = f"Tesla topping{_gap(gap)}estimates"
    assert read_polarity(title).direction == expected, (gap, read_polarity(title))


@pytest.mark.parametrize("verb", ["top", "tops", "topped", "topping"])
def test_the_topping_key_keeps_its_0_8_weight(verb):
    """The brief required the weight unchanged at 0.8, below ``beat``'s 1.0.

    Weights only show against another word. "<verb> estimates as CEO resigns" is
    0.8 for the beat against 0.6 for "resigns": a lead of 0.2 / 1.4 = 0.1429,
    under the 0.15 threshold, so it is UNCLEAR. At weight 1.0 it is UP (0.25) and
    at 0.9 it is UP (0.20); at 0.7 it is still unclear but the score moves, which
    the exact score catches. Pinned for every inflection, because one key holds
    them all and a split key could give them different weights."""
    p = read_polarity(f"Tesla {verb} estimates as CEO resigns")
    assert p.bullish_hits == [verb] and p.bearish_hits == ["resigns"], p
    assert p.score == pytest.approx(0.2 / 1.4), p
    assert p.direction == "unclear", p


def test_a_topped_estimate_is_a_weaker_beat_than_a_beaten_one():
    """Same sentence, one word apart: "beats" (1.0) calls it, "tops" (0.8) does not."""
    assert read_polarity("Tesla beats estimates as CEO resigns").direction == "up"
    assert read_polarity("Tesla tops estimates as CEO resigns").direction == "unclear"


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
