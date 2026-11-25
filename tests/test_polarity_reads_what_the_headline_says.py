"""Which way a news cluster points, read from what its headlines actually say.

``direction_for_cluster`` is the single resolver behind the engine's news
reading (``marketview.build_view``) and the dashboard's ``/api/news``. The news
reading outranks the structural and chart readings, so a wrong direction here is
not a wrong label: it is a put bought on good news.

Two ways it went wrong, both reproduced before the fix:

* **Negation crossed the headline boundary.** The cluster's titles are joined
  with " . " and the 25-character negation window reached back across the join,
  so "Tesla to cut jobs? Musk says no" followed by "Tesla beats delivery
  estimates" read as *not beats* and resolved DOWN. The same scan used
  ``re.search``, so only the first occurrence of each word was read: in "did
  not miss once, then missed badly" the plain "missed" was never scored.
* **Topic nouns were scored as direction.** Bare "growth", "top", "profit" and
  "fine" (which also matched "fine-tune") carried a direction whatever
  surrounded them, so "Tesla's top engineer departs" resolved UP.

And one repair that overreached, reverted on review: making an explicit UNCLEAR
prior final. ``news.classify`` files any headline containing "CEO", "resign",
"halted" or "price cut" under EXEC_CHANGE, HALT or PRICE_CHANGE, so finality
held "Tesla shares jump after CEO Elon Musk buys $1 billion of stock" and
"Berlin gigafactory production halted after arson attack" unclear. The second
is on the bot's only route to a put. The lexicon fix alone already makes the
departing engineer unclear.

The second half of this file is requirement zero: none of this may stop a
legitimately directional headline from resolving.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute.polarity import DIRECTIONAL_PRIOR
from tbot.compute.polarity import direction_for_cluster, read_polarity
from tbot.data.news import EventClass, NewsCluster, NewsItem, classify

AT = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)


def _cluster(*titles: str, event: EventClass = EventClass.DELIVERIES) -> NewsCluster:
    return NewsCluster(
        cluster_id="c", event_class=event,
        items=[NewsItem(news_id=f"n{i}", source="cnbc", title=t,
                        published_ts=AT - dt.timedelta(minutes=5),
                        origin_domain="cnbc.com")
               for i, t in enumerate(titles)])


# Every class the prior leaves unmapped, i.e. every class where the words decide.
_WORDS_DECIDE = [e for e in EventClass if e not in DIRECTIONAL_PRIOR]
# Every class the prior explicitly marks UNCLEAR.
_EXPLICITLY_UNCLEAR = [e for e, d in DIRECTIONAL_PRIOR.items() if str(d) == "unclear"]


# ------------------------------------------- finding 1: negation and repeats
@pytest.mark.parametrize("event", _WORDS_DECIDE, ids=str)
def test_a_negation_in_one_headline_does_not_flip_the_next_headline_in_the_cluster(
        event):
    """Measured before the fix: DOWN for every class without a prior.

    "Musk says no" answers the first headline's question. It says nothing about
    the second headline, which is a plain delivery beat, and the cluster is
    bullish.
    """
    cluster = _cluster("Tesla to cut jobs? Musk says no",
                       "Tesla beats delivery estimates", event=event)
    assert direction_for_cluster(cluster) == "up"


def test_a_negation_ending_one_sentence_does_not_reach_into_the_next():
    """The same leak inside one title, which the join merely made routine."""
    p = read_polarity("Musk says no. Tesla beats delivery estimates")
    assert p.direction == "up", p
    assert "not beats" not in p.bearish_hits


def test_a_negated_first_occurrence_does_not_hide_a_plain_later_one():
    """``re.search`` read "not miss" and stopped; "missed badly" was never
    scored, so a headline that contradicts itself resolved confidently UP."""
    p = read_polarity("Tesla did not miss once, then missed badly")
    assert p.direction != "up", p
    assert "missed" in p.bearish_hits


def test_every_headline_in_a_cluster_is_read_not_only_the_first_mention():
    """Two bearish headlines and one bullish one is a bearish cluster. With one
    read per word, the second "misses" was invisible and the cluster tied."""
    cluster = _cluster("Tesla misses delivery estimates",
                       "Tesla beats on margins",
                       "Tesla misses production estimates")
    assert direction_for_cluster(cluster) == "down"


# ------------------------------------------------ finding 2: topic nouns
@pytest.mark.parametrize("title, expected", [
    ("Tesla shares jump after CEO Elon Musk buys $1 billion of stock", "up"),
    ("Tesla stock surges as CEO Musk buys shares", "up"),
    ("Tesla stock falls after CFO resigns", "down"),
    ("Tesla's Berlin gigafactory production halted after arson attack", "down"),
    ("Tesla cuts prices in China; shares slump", "down"),
    ("Tesla raises prices of Model Y in US, shares climb", "up"),
])
def test_a_ceo_halt_or_price_headline_still_carries_the_direction_its_words_state(
        title, expected):
    """An UNCLEAR prior means the class alone does not decide, not that the
    words may not. ``news.classify`` files these under EXEC_CHANGE, HALT and
    PRICE_CHANGE because they contain "CEO", "CFO", "halted" or "price"; making
    the prior final held every one unclear, and ``build_view`` skips an unclear
    cluster, so the halt and the CFO exit lost the bot's only route to a put.
    The class comes from the real classifier so this cannot drift from it."""
    event = classify(title)
    assert event in _EXPLICITLY_UNCLEAR, (event, "fixture no longer exercises the prior")
    assert direction_for_cluster(_cluster(title, event=event)) == expected


def test_the_engine_keeps_its_put_route_for_a_halt_headline(snapshot):
    """The same refusal, on the path that trades. A bearish HALT cluster above
    the 0.40 floor must reach ``build_view`` as a DOWN news reading."""
    from tbot.compute.marketview import NEWS_FLOOR, build_view
    from tbot.data.news import score_cluster

    at = snapshot.ingest_ts
    title = "Tesla's Berlin gigafactory production halted after arson attack"
    origins = ("reuters.com", "bloomberg.com", "cnbc.com", "wsj.com")
    cluster = NewsCluster(
        cluster_id="halt", event_class=classify(title),
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=title,
                        published_ts=at - dt.timedelta(minutes=5), origin_domain=o)
               for i, o in enumerate(origins)])
    assert cluster.event_class is EventClass.HALT
    assert score_cluster(cluster, at, ceiling=1.0).confidence >= NEWS_FLOOR

    view = build_view(snapshot, [cluster], now=at)
    assert view.carried_by == "news"
    assert view.reading.direction == "down"


@pytest.mark.parametrize("event", [EventClass.EXEC_CHANGE, EventClass.UNCLASSIFIED],
                         ids=str)
def test_the_top_engineer_departing_is_not_a_reason_to_buy_calls(event):
    """The finding's own headline, end to end through the resolver. The real
    classifier files it UNCLASSIFIED; EXEC_CHANGE is what a human would call
    it. Both are decided by the words, and "top" is not a direction."""
    assert classify("Tesla's top engineer departs") in (EventClass.UNCLASSIFIED,
                                                        EventClass.EXEC_CHANGE)
    cluster = _cluster("Tesla's top engineer departs", event=event)
    assert direction_for_cluster(cluster) == "unclear"


@pytest.mark.parametrize("title, wrong", [
    ("Tesla sales growth slows", "up"),
    ("Tesla hits 10 million vehicles — but its EV growth has stalled", "up"),
    ("Tesla's top priority gets a cold splash of reality from China", "up"),
    ("Tesla stock tops list of worst performers", "up"),
    ("$TSLA Let the profit takers take their profit.", "up"),
    ("Tesla to fine-tune FSD pricing", "down"),
    ("Tesla owners say the new update is fine", "down"),
])
def test_growth_top_profit_and_fine_are_topics_not_directions(title, wrong):
    """Each of these is a real shape -- three are verbatim from the stored
    news corpus -- and each resolved the stated wrong way on a bare noun."""
    assert read_polarity(title).direction != wrong, read_polarity(title)


def test_a_profit_that_falls_is_bearish_not_a_tie():
    """"profit" (+0.6) against "falls" (0.8) scored -0.14 and was lost as
    unclear. The subject is not the verdict; the verb is."""
    assert read_polarity("Tesla profit falls 40%").direction == "down"


# --------------------------------------------- requirement zero: still reads
@pytest.mark.parametrize("title, expected", [
    ("Tesla beats delivery estimates", "up"),
    ("Tesla deliveries beat estimates, shares surge", "up"),
    ("Tesla Q3 deliveries top Wall Street estimates", "up"),
    ("Tesla tops delivery expectations", "up"),
    ("Tesla quarterly profit rises 20%", "up"),
    ("Tesla swings to a profit", "up"),
    ("Tesla revenue growth accelerates", "up"),
    ("Tesla does not miss delivery estimates", "up"),
    ("Tesla shares jump after no recall is ordered", "up"),
    ("Tesla misses delivery estimates", "down"),
    ("Tesla does not beat delivery estimates", "down"),
    ("Tesla fined $2 million by California regulator", "down"),
    ("Tesla faces $50 million fine over Autopilot claims", "down"),
    ("Tesla stock slumps as deliveries fall", "down"),
    ("Tesla to hold its annual shareholder meeting in Austin", "unclear"),
])
def test_a_directional_headline_still_resolves_after_the_tightening(title, expected):
    """A guard that refused a real beat would be a new way to miss the trade."""
    assert read_polarity(title).direction == expected, read_polarity(title)


@pytest.mark.parametrize("event", _WORDS_DECIDE, ids=str)
def test_a_bullish_cluster_in_a_class_the_words_decide_still_resolves_up(event):
    """The fix must not turn the bot back into the put-only machine the
    polarity reader was built to end."""
    cluster = _cluster("Tesla deliveries beat estimates, shares surge",
                       "Tesla beats delivery estimates", event=event)
    assert direction_for_cluster(cluster) == "up"


def test_an_established_direction_still_decides_the_cluster():
    """A recall is bearish however it is phrased; that half is unchanged."""
    cluster = _cluster("Tesla beats estimates despite a recall", event=EventClass.RECALL)
    assert direction_for_cluster(cluster) == "down"


# ------------------------------------------ the reader that trades on it
def test_the_engine_does_not_read_a_bullish_cluster_as_a_put(snapshot):
    """The finding's path, end to end: ``build_view`` takes the resolver's
    direction as the news reading, and the news reading outranks structure and
    chart. Before the fix this four-outlet cluster, which clears the 0.40 news
    floor, became a DOWN view -- a put on a delivery beat."""
    from tbot.compute.marketview import NEWS_FLOOR, build_view
    from tbot.data.news import score_cluster

    at = snapshot.ingest_ts
    origins = ("reuters.com", "bloomberg.com", "cnbc.com", "wsj.com")
    # Alternated so that every beat follows a "no": each one leaked.
    titles = ("Tesla to cut jobs? Musk says no", "Tesla beats delivery estimates",
              "Tesla to cut jobs? Musk says no", "Tesla beats delivery estimates")
    cluster = NewsCluster(
        cluster_id="leak", event_class=EventClass.DELIVERIES,
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=t,
                        published_ts=at - dt.timedelta(minutes=5), origin_domain=o)
               for i, (o, t) in enumerate(zip(origins, titles, strict=True))])
    assert score_cluster(cluster, at, ceiling=1.0).confidence >= NEWS_FLOOR, (
        "this fixture must clear the news floor to exercise the trading path")

    view = build_view(snapshot, [cluster], now=at)
    assert view.carried_by == "news"
    assert view.reading.direction == "up"
