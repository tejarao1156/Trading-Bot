"""Three more deliveries-beat headlines read UNCLEAR: "beating estimates".

The sibling of ``test_the_deliveries_beat_headline_read_unclear``, found by the
same research on 4 Oct 2026 and asked for by the operator ("don't miss any").
The bullish table reads ``beat``, ``beats``, ``beaten``, ``exceed``,
``exceeds`` and ``exceeded``. It has no entry at all for the *-ing* forms, so a
headline that says the company is **beating** or **exceeding** the estimate, or
**surpassing** it, carries no polarity and reads unclear, which is a hard gate:
``build_view`` skips an unclear cluster.

Measured on the stored corpus (23,623 distinct titles, 4 Oct 2026, read-only,
on top of the "topping" repair): exactly FOUR distinct titles change, all four
about the Q3 deliveries, three of them unclear -> up and one down -> unclear.
The fourth is a headline that says deliveries fell 2.1% and beat estimates; it
read DOWN on "Fall" alone and reads UNCLEAR now that both halves are read,
which is the honest answer for a headline that contradicts itself and is not
forced up here, because that would need a heavier weight.

The new pattern needs an estimate noun after the verb, exactly as ``top`` does,
because "beating" and "exceeding" are ordinary words: "beating the market",
"exceeding the speed limit" and, in the stored corpus, "Surpassing 10,000
Developers" carry no polarity about an estimate.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute import polarity
from tbot.compute.polarity import direction_for_cluster, read_polarity
from tbot.data.news import EventClass, NewsCluster, NewsItem


@pytest.fixture(autouse=True)
def _the_widened_reading_is_switched_on(monkeypatch):
    """This file pins the WIDENED reading, which decides only while
    ``news_widened_direction_enabled`` is true. It ships False (NEWS-SWITCH), so
    these tests run with it on; ``tests/test_a_widened_direction_reading_reached_
    a_score_while_the_switch_was_off.py`` pins the other side. No assertion in
    this file changed."""
    monkeypatch.setattr(polarity, "_widened_switch", True)


# Verbatim from the ledger (news_item.title), including the line breaks.
STORED_BEATING = [
    "$TSLA \n \nTesla delivered 486,532 vehicles in Q3, beating its own "
    "company-compiled analyst consensus of 461,974 by about 5.3%. The stock was up "
    "over 5% Friday. \n \nThe comparison needs context. The 497,",
    "Tesla Announces Q3 2026 Vehicle Deliveries — Beating Analyst Estimates",
    "Tesla delivered 486,532 electric vehicles in Q3, beating estimates. The stock is moving.",
]
STORED_TOPPING = "Tesla reports 486,532 vehicle deliveries for third quarter, topping expectation"
# Deliveries fell year on year and still beat the estimate: it contradicts itself.
STORED_FELL_AND_BEAT = (
    "Tesla Q3 Deliveries Fall 2.1% to 486,532, Beating Estimates — EV $TSLA  \n"
    "https://eletric-vehicles.com/tesla/tesla-q3-deliveries-fall-2-1-to-486532-"
    "beating-estimates/")


def _cluster(*titles: str, event: EventClass = EventClass.DELIVERIES) -> NewsCluster:
    at = dt.datetime(2026, 10, 2, 13, 0, tzinfo=dt.UTC)
    return NewsCluster(
        cluster_id="c", event_class=event,
        items=[NewsItem(news_id=f"n{i}", source="cnbc", title=t,
                        published_ts=at, origin_domain="cnbc.com")
               for i, t in enumerate(titles)])


@pytest.mark.parametrize("title", [*STORED_BEATING, STORED_TOPPING],
                         ids=["beating-consensus", "beating-analyst-estimates",
                              "beating-estimates", "topping-expectation"])
def test_a_deliveries_beat_that_said_beating_estimates_read_unclear(title):
    """The four stored Q3 deliveries headlines that read unclear before the
    repairs. Each must read UP, on the word that states the beat."""
    p = read_polarity(title)
    assert p.direction == "up", p
    assert p.bullish_hits, p


@pytest.mark.parametrize("verb", ["beating", "exceeding", "surpassing"])
@pytest.mark.parametrize("noun", ["estimates", "estimate", "expectations", "expectation",
                                  "forecasts", "forecast", "consensus"])
def test_every_ing_form_of_beat_exceed_surpass_before_an_estimate_noun_reads_up(verb, noun):
    title = f"Tesla {verb} {noun} on third quarter deliveries"
    assert read_polarity(title).direction == "up", read_polarity(title)


@pytest.mark.parametrize("title", [
    "TESLA BEATING ESTIMATES",
    "Tesla Exceeding Analyst Expectations",
    "Tesla deliveries surpassing Wall Street consensus",
    "Tesla, beating estimates, sees demand recover",
])
def test_the_ing_forms_are_read_whatever_the_case_and_whatever_surrounds_them(title):
    assert read_polarity(title).direction == "up", read_polarity(title)


@pytest.mark.parametrize("title", [
    # the operator's named counter-cases, and the shapes beside them
    "Tesla stock beating the market this year",
    "Cybertruck exceeding the speed limit on a closed track",
    "Tesla surpassing 5 million vehicles built",
    # stored headlines: "Surpassing" a count, on two wires, and an unrelated "exceeding"
    "DFDV Grows SOL Treasury 10% in Just 6 Weeks, Surpassing 2.5 Million SOL Held",
    "Flatkey Raises $10M Series A After Surpassing 10,000 Developers in Two Months",
    # the estimate noun is too far away to belong to the verb (> 40 characters)
    "Tesla stock beating the broader market all year while analysts quietly "
    "trim their estimates",
    # a sentence ends before the noun arrives: one title per stop, because the
    # ``[^.?!;]`` class loses one character per mutation
    "Tesla beating the market. Analysts update estimates",
    "Is Tesla beating the market? Analysts update estimates",
    "Tesla beating the market! Analysts update estimates",
    "Tesla exceeding capacity; consensus forms slowly",
])
def test_beating_exceeding_or_surpassing_something_else_stays_unclear(title):
    """The pattern is about an estimate, not about the verb."""
    assert read_polarity(title).direction == "unclear", read_polarity(title)


@pytest.mark.parametrize("title", [
    # a longer word that ENDS in the verb: the leading boundary is what keeps it out
    "Tesla heartbeating again as analysts check the estimates",
    "Tesla unexceeding forecasts stay flat",
    "Tesla unsurpassing expectations stay flat",
])
def test_a_longer_word_ending_in_beating_was_read_as_beating(title):
    """Mistake guarded: matching the verb inside a longer word. With the leading
    ``\\b`` removed, "heartbeating ... estimates" reads UP. The estimate noun is
    present on purpose, so the noun requirement cannot be what keeps these unclear."""
    p = read_polarity(title)
    assert p.direction == "unclear", p
    assert not p.bullish_hits, p


@pytest.mark.parametrize("title", [
    # a longer word that BEGINS with the verb: "exceedingly" is an everyday adverb
    "Tesla exceedingly cautious on delivery estimates",
    "Tesla beatings of rivals follow the consensus",
    "Tesla surpassingly rare consensus call",
])
def test_a_longer_word_starting_with_beating_was_read_as_beating(title):
    """Mistake guarded: no boundary after the verb. "exceedingly" is not
    "exceeding"; with the trailing ``\\b`` removed this reads UP."""
    p = read_polarity(title)
    assert p.direction == "unclear", p
    assert not p.bullish_hits, p


@pytest.mark.parametrize("title", [
    # the noun must be a word of its own: found inside under/over-estimate
    "Tesla beating the market while analysts underestimate demand",
    "Tesla exceeding capacity while Wall Street overestimates demand",
    # ... and the word must end there: estimated, forecaster, forecasting
    "Tesla exceeding the estimated delivery range",
    "Tesla surpassing forecasters at their own game",
    "Tesla beating the market in forecasting models",
])
def test_an_estimate_noun_inside_another_word_was_read_as_an_estimate_beaten(title):
    """Mistake guarded: no word boundary round the estimate noun. "underestimate"
    contains "estimate" and "estimated" begins with it; neither is an estimate
    that was beaten."""
    p = read_polarity(title)
    assert p.direction == "unclear", p
    assert not p.bullish_hits, p


def _gap(n: int) -> str:
    """Exactly ``n`` characters of neutral filler: a space, one long word, a space."""
    assert n >= 2
    return " " + "w" * (n - 2) + " "


@pytest.mark.parametrize("verb", ["beating", "exceeding", "surpassing"])
@pytest.mark.parametrize("gap, expected", [
    (2, "up"), (25, "up"), (39, "up"), (40, "up"),       # inside the window
    (41, "unclear"), (60, "unclear"), (80, "unclear"),   # outside it
])
def test_the_beating_window_is_exactly_forty_characters(verb, gap, expected):
    """Same window as ``top`` and the same two edges: 40 reads, 41 does not."""
    title = f"Tesla {verb}{_gap(gap)}estimates"
    assert read_polarity(title).direction == expected, (gap, read_polarity(title))


@pytest.mark.parametrize("title", [
    "Tesla not beating estimates",
    "Tesla is not exceeding expectations",
    "Tesla deliveries never surpassing consensus",
])
def test_a_negated_beating_still_flips_to_down(title):
    """The same negation guard the other beat words get."""
    p = read_polarity(title)
    assert p.direction == "down", p
    assert not p.bullish_hits, p
    assert any(h.startswith("not ") for h in p.bearish_hits), p     # a flipped bullish word


def test_a_beat_that_fell_year_on_year_reads_unclear_not_down():
    """Both halves of a self-contradicting headline are read now. It read DOWN
    on "Fall" alone, which sent a headline about a beat to the put side."""
    p = read_polarity(STORED_FELL_AND_BEAT)
    assert p.direction == "unclear", p
    assert p.bullish_hits and p.bearish_hits, p


@pytest.mark.parametrize("ing, finite", [("beating", "beats"), ("exceeding", "exceeds"),
                                         ("surpassing", "beats")])
def test_the_ing_form_reads_like_the_finite_form_in_a_mixed_headline(ing, finite):
    """Parity, so the repair cannot make "-ing" stronger (or weaker) than its
    sibling. "surpass" has no finite entry, so it is held to ``beats``, the weight
    the brief gave it (1.0)."""
    a = read_polarity(f"Tesla {ing} estimates but shares fall")
    b = read_polarity(f"Tesla {finite} estimates but shares fall")
    assert a.direction == b.direction == "unclear", (a, b)
    assert a.score == pytest.approx(b.score)


def test_the_cluster_resolver_reads_a_beating_headline_as_up():
    for title in (*STORED_BEATING, STORED_TOPPING):
        assert direction_for_cluster(_cluster(title)) == "up", title


def test_the_engine_reads_the_beating_headline_as_a_call_when_it_clears_the_floor(snapshot):
    """End to end, the path that trades. A four-outlet cluster of the Q3
    "Beating Analyst Estimates" headline clears the 0.40 floor and must come out
    UP, not skipped as unclear."""
    from tbot.compute.marketview import NEWS_FLOOR, build_view
    from tbot.data.news import score_cluster

    at = snapshot.ingest_ts
    origins = ("reuters.com", "bloomberg.com", "cnbc.com", "wsj.com")
    cluster = NewsCluster(
        cluster_id="q3b", event_class=EventClass.DELIVERIES,
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=STORED_BEATING[1],
                        published_ts=at - dt.timedelta(minutes=5), origin_domain=o)
               for i, o in enumerate(origins)])
    assert score_cluster(cluster, at, ceiling=1.0).confidence >= NEWS_FLOOR, (
        "this fixture must clear the news floor to exercise the trading path")
    view = build_view(snapshot, [cluster], now=at)
    assert view.carried_by == "news"
    assert view.reading.direction == "up"
