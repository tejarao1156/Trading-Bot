"""Two ways a news cluster was scored on the wrong clock.

`score_cluster` reads `HALF_LIFE_S.get(cluster.event_class, DEFAULT_HALF_LIFE_S)`
and the recency term it produces MULTIPLIES into confidence. So a cluster's
event class is not a label -- it is the decay clock the story is judged on, and
getting it wrong misprices every story in that cluster.

Both defects here were found by comparing what the classifier says about stored
headlines (1,010 of 3,205 recognised) against what the cluster table recorded
(129 of 137 carrying no class at all).

Every test is named after the specific mistake.
"""
import datetime as dt

import pytest

from tbot.data.news import (
    DEFAULT_HALF_LIFE_S,
    FILING_SOURCES,
    HALF_LIFE_S,
    EventClass,
    NewsItem,
    cluster_items,
    score_cluster,
)

NOW = dt.datetime(2026, 9, 18, 18, 0, tzinfo=dt.UTC)


def _item(nid, title, *, source="bing_news", minutes_ago=5, domain=None):
    return NewsItem(news_id=nid, source=source, title=title,
                    published_ts=NOW - dt.timedelta(minutes=minutes_ago),
                    origin_domain=domain or f"{source}.com",
                    url=f"https://{source}.com/{nid}")


def test_a_generic_opener_no_longer_buries_the_story_that_names_the_event():
    """The class was set from whichever item happened to SEED the cluster and
    never revisited. At ~23 items per cluster the seed is usually the generic
    one, so arrival order decided the decay clock."""
    items = [
        # Deliberately first, and deliberately sharing most of its words with
        # the second so the two actually cluster: this is the generic opener,
        # and it classifies as nothing.
        _item("a", "Tesla shares slip as investors weigh the road ahead",
              minutes_ago=30),
        # The same event, named plainly, arriving later.
        _item("b", "Tesla shares slip as investors weigh the robotaxi rollout",
              source="electrek", minutes_ago=20),
    ]
    clusters = cluster_items(items)
    joined = [c for c in clusters if len(c.items) > 1]
    assert joined, "the two headlines did not cluster; test says nothing"
    assert joined[0].event_class is EventClass.FSD_ROBOTAXI, (
        "a member that names the event did not reclassify the cluster: the "
        "seed item is deciding the half-life again")


def test_an_already_classified_cluster_is_not_overwritten_by_a_later_member():
    """First specific class wins. Items are processed in publication order, so
    the rule is deterministic; last-wins would make the class depend on how long
    a story kept being written about."""
    items = [
        _item("a", "Tesla robotaxi launch confirmed", minutes_ago=30),
        _item("b", "Tesla robotaxi and the NHTSA probe that follows it",
              source="electrek", minutes_ago=20),
    ]
    clusters = cluster_items(items)
    joined = [c for c in clusters if len(c.items) > 1]
    assert joined, "the two headlines did not cluster; test says nothing"
    assert joined[0].event_class is EventClass.FSD_ROBOTAXI


def test_an_sec_filing_is_recognised_as_a_filing_by_the_only_caller():
    """`classify` took an `is_filing` flag, `FILING_8K` existed, `HALF_LIFE_S`
    had an entry for it and a test asserted the path -- and the one call site
    passed the title alone, so the class was unreachable in production.

    Tests prove a component works; they do not prove anyone calls it.
    """
    (cluster,) = cluster_items([
        _item("f1", "8-K  - Current report", source="sec_edgar",
              minutes_ago=45, domain="sec.gov")])
    assert cluster.event_class is EventClass.FILING_8K, (
        "an SEC filing is being scored as an ordinary headline again")


def test_a_filing_is_scored_on_the_ninety_minute_clock_not_the_six_hour_default():
    """The consequence of the above, which is the part that changes a number.

    A filing is the primary source and goes stale fast; the six-hour default
    kept it looking fresh for a quarter of a day.
    """
    (cluster,) = cluster_items([
        _item("f1", "8-K  - Current report", source="sec_edgar",
              minutes_ago=45, domain="sec.gov")])
    half_life = HALF_LIFE_S.get(cluster.event_class, DEFAULT_HALF_LIFE_S)
    assert half_life == 5400.0, "the filing half-life is not being applied"
    assert half_life != DEFAULT_HALF_LIFE_S

    scored = score_cluster(cluster, NOW)
    # 45 minutes on a 90-minute half-life is one half-life of decay.
    assert scored.d == pytest.approx(2.0 ** -0.5, abs=1e-3)


def test_an_ordinary_headline_from_a_filing_source_is_still_a_filing():
    """The flag keys on the SOURCE, not on the title. EDGAR titles carry no
    Tesla keyword at all -- "8-K  - Current report" names neither the company
    nor the event -- so a title-based test would have passed while the real
    path failed."""
    assert "sec_edgar" in FILING_SOURCES
    (cluster,) = cluster_items([
        _item("f1", "Current report", source="sec_edgar", domain="sec.gov")])
    assert cluster.event_class is EventClass.FILING_8K


def test_a_non_filing_source_is_never_promoted_to_a_filing():
    """The inverse, so the flag cannot be read as "anything official-looking"."""
    (cluster,) = cluster_items([
        _item("n1", "Tesla files 8-K with the SEC, says report",
              source="bing_news")])
    assert cluster.event_class is not EventClass.FILING_8K


def test_classifying_a_cluster_can_only_lower_its_confidence_never_raise_it():
    """The safety property that makes the classification fix shippable.

    Confidence is `reliability x corroboration x recency`, and recency is
    `2 ** (-age / half_life)` — so a SHORTER half-life yields a SMALLER recency
    and therefore a smaller confidence. Every entry in `HALF_LIFE_S` is at or
    below `DEFAULT_HALF_LIFE_S`, which is what UNCLASSIFIED falls back to.

    That is why teaching the clusterer to classify correctly could not cause a
    trade the bot would not already have taken: it can only make a story decay
    faster, never slower. Measured alongside it on 1,455 real headlines, the
    maximum confidence went DOWN, 0.334 to 0.258, against a 0.40 threshold.

    Adding an event class with a half-life longer than the default would break
    that property silently and turn a correctness fix into a live behaviour
    change. This fails the build instead.
    """
    longer = {k: v for k, v in HALF_LIFE_S.items() if v > DEFAULT_HALF_LIFE_S}
    assert not longer, (
        f"{longer} decays SLOWER than UNCLASSIFIED, so classifying a cluster "
        "can now RAISE its confidence and open a trade that was previously "
        "refused — re-measure the live impact before shipping it")
