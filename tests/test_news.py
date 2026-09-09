"""Confidence scoring, and the syndication trap it exists to avoid."""
import datetime as dt

import pytest

from tbot.data.news import (
    SOCIAL_CONFIDENCE_CAP,
    EventClass,
    NewsCluster,
    NewsItem,
    TimestampKind,
    TimestampPrecision,
    _stem,
    build_idf,
    classify,
    cluster_items,
    normalise_title,
    score_cluster,
    title_hash,
    title_similarity,
)

T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)


def item(source, title="Tesla announces something", *, ts=T0, origin=None, **kw) -> NewsItem:
    return NewsItem(
        news_id=f"{source}:{abs(hash((source, title, ts)))}",
        source=source, title=title, published_ts=ts, origin_domain=origin, **kw
    )


# ------------------------------------------------------------ normalisation
def test_titles_normalise_past_stopwords_and_case():
    a = normalise_title("Tesla Cuts the Price of the Model Y")
    b = normalise_title("tesla cuts price of model y")
    assert a == b


def test_same_story_hashes_alike():
    assert title_hash("Tesla Recalls 12,000 Vehicles") == title_hash("tesla recalls 12,000 vehicles")


# ------------------------------------------------------------ classification
@pytest.mark.parametrize(
    "title,expected",
    [
        ("Tesla recalls 12,000 Model Y vehicles", EventClass.RECALL),
        ("Tesla Q3 deliveries beat estimates", EventClass.DELIVERIES),
        ("Tesla cuts price of Model 3 in Europe", EventClass.PRICE_CHANGE),
        ("Cybercab launch event begins in Austin", EventClass.FSD_ROBOTAXI),
        ("NHTSA opens probe into Tesla Autopilot", EventClass.REGULATORY),
        ("Morgan Stanley downgrades Tesla, cuts price target", EventClass.ANALYST_RATING),
        ("Tesla CFO resigns after four years", EventClass.EXEC_CHANGE),
        ("Fed holds rates steady at FOMC meeting", EventClass.MACRO),
        ("Something entirely unrelated happens", EventClass.UNCLASSIFIED),
    ],
)
def test_keyword_classification(title, expected):
    assert classify(title) is expected


def test_a_filing_is_classified_as_a_filing_regardless_of_wording():
    assert classify("Some cheerful headline", is_filing=True) is EventClass.FILING_8K


def test_factual_class_wins_over_tone():
    """EC-102: a recall is negative however cheerfully it is written."""
    assert classify("Tesla proactively improves safety with recall") is EventClass.RECALL


# ------------------------------------------------------------- corroboration
def test_syndication_does_not_inflate_corroboration():
    """EC-93: one Benzinga story on four feeds is one confirmation, not four."""
    syndicated = NewsCluster(
        cluster_id="c1",
        items=[
            item("yahoo_finance", origin="benzinga.com"),
            item("nasdaq_rss", origin="benzinga.com"),
            item("alpaca_news", origin="benzinga.com"),
            item("google_news", origin="benzinga.com"),
        ],
    )
    independent = NewsCluster(
        cluster_id="c2",
        items=[
            item("cnbc", origin="cnbc.com"),
            item("marketwatch", origin="marketwatch.com"),
            item("electrek", origin="electrek.co"),
            item("teslarati", origin="teslarati.com"),
        ],
    )
    assert score_cluster(syndicated, T0).c < score_cluster(independent, T0).c


def test_a_single_tier1_source_sets_corroboration_to_one():
    c = NewsCluster(cluster_id="c", items=[item("sec_edgar", ts=T0)])
    assert score_cluster(c, T0).c == 1.0


def test_more_independent_sources_raise_corroboration():
    one = NewsCluster(cluster_id="a", items=[item("cnbc", origin="cnbc.com")])
    two = NewsCluster(cluster_id="b", items=[item("cnbc", origin="cnbc.com"),
                                             item("marketwatch", origin="mw.com")])
    assert score_cluster(two, T0).c > score_cluster(one, T0).c


# ------------------------------------------------------------------ recency
def test_confidence_decays_with_age():
    c = NewsCluster(cluster_id="c", items=[item("cnbc", origin="cnbc.com")])
    fresh = score_cluster(c, T0).confidence
    old = score_cluster(c, T0 + dt.timedelta(hours=2)).confidence
    assert old < fresh


def test_half_life_is_shorter_for_a_musk_post_than_a_filing():
    musk = NewsCluster(cluster_id="m", event_class=EventClass.MUSK_POST,
                       items=[item("x_syndication", origin="x.com")])
    filing = NewsCluster(cluster_id="f", event_class=EventClass.FILING_8K,
                         items=[item("x_syndication", origin="x.com")])
    later = T0 + dt.timedelta(minutes=30)
    assert score_cluster(musk, later).d < score_cluster(filing, later).d


# -------------------------------------------------------------------- caps
def test_social_only_cluster_cannot_clear_the_action_threshold():
    """A message-board surge must never trigger a trade on its own."""
    c = NewsCluster(
        cluster_id="s",
        items=[item("stocktwits", origin="stocktwits.com") for _ in range(50)],
    )
    score = score_cluster(c, T0)
    assert score.confidence <= SOCIAL_CONFIDENCE_CAP
    assert score.confidence < 0.6, "below the action threshold"


def test_social_cap_holds_even_if_a_prior_is_raised():
    """The cap is belt and braces: social priors are already low, but the
    guarantee must survive someone later raising one."""
    import tbot.data.news as news

    original = news.SOURCE_RELIABILITY["stocktwits"]
    try:
        news.SOURCE_RELIABILITY["stocktwits"] = 0.95
        c = NewsCluster(
            cluster_id="s",
            items=[item("stocktwits", origin=f"s{i}.com") for i in range(10)],
        )
        score = score_cluster(c, T0)
        assert score.confidence == SOCIAL_CONFIDENCE_CAP
        assert score.capped_by == "social_only"
    finally:
        news.SOURCE_RELIABILITY["stocktwits"] = original


def test_degraded_capability_caps_confidence():
    """A degraded system cannot reach high confidence, so it trades less."""
    c = NewsCluster(cluster_id="c", items=[item("sec_edgar")])
    full = score_cluster(c, T0, ceiling=1.0)
    reduced = score_cluster(c, T0, ceiling=0.75)
    assert reduced.confidence < full.confidence
    assert reduced.capped_by == "capability_level"


def test_confidence_never_exceeds_one():
    c = NewsCluster(cluster_id="c", items=[item("sec_edgar") for _ in range(20)])
    assert score_cluster(c, T0).confidence <= 1.0


def test_empty_cluster_scores_zero_rather_than_raising():
    assert score_cluster(NewsCluster(cluster_id="e"), T0).confidence == 0.0


# --------------------------------------------------------------- components
def test_every_component_is_preserved_for_backtesting():
    c = NewsCluster(cluster_id="c", items=[item("cnbc", origin="cnbc.com")])
    s = score_cluster(c, T0)
    assert set(s.components) == {"R", "C", "D"}
    assert s.raw == pytest.approx(s.r * s.c * s.d)


def test_a_tier1_filing_clears_the_action_threshold_alone():
    c = NewsCluster(cluster_id="c", event_class=EventClass.FILING_8K,
                    items=[item("sec_edgar")])
    assert score_cluster(c, T0).confidence >= 0.6


def test_a_single_low_tier_blog_does_not_clear_the_threshold():
    c = NewsCluster(cluster_id="c", items=[item("seeking_alpha", origin="seekingalpha.com")])
    assert score_cluster(c, T0).confidence < 0.6


# ---------------------------------------------------------------- clustering
def test_identical_headlines_within_the_window_form_one_cluster():
    items = [
        item("yahoo_finance", "Tesla recalls 12000 vehicles", origin="a.com"),
        item("cnbc", "Tesla Recalls 12000 Vehicles", ts=T0 + dt.timedelta(minutes=5),
             origin="b.com"),
    ]
    assert len(cluster_items(items)) == 1


def test_the_same_headline_outside_the_window_is_a_new_story():
    """The window is three hours: a story propagates across outlets over hours."""
    items = [
        item("yahoo_finance", "Tesla recalls 12000 vehicles", origin="a.com"),
        item("cnbc", "Tesla recalls 12000 vehicles", ts=T0 + dt.timedelta(hours=5),
             origin="b.com"),
    ]
    assert len(cluster_items(items)) == 2


def test_outlets_writing_different_headlines_still_cluster():
    """Regression, found live: exact-hash matching produced 268 clusters from
    269 items, so no story ever had a second source and every confidence score
    collapsed to zero. Outlets do not write identical headlines.
    """
    items = [
        item("cnbc", "Tesla recalls 12,000 Model Y vehicles over suspension",
             origin="cnbc.com"),
        item("marketwatch", "Tesla is recalling 12,000 Model Y cars for suspension issue",
             ts=T0 + dt.timedelta(minutes=25), origin="marketwatch.com"),
        item("electrek", "Tesla issues Model Y suspension recall covering 12,000 vehicles",
             ts=T0 + dt.timedelta(minutes=50), origin="electrek.co"),
    ]
    clusters = cluster_items(items)
    assert len(clusters) == 1
    assert len(clusters[0].origins) == 3


def test_unrelated_stories_do_not_merge():
    """Both must be Tesla-relevant, or the filter removes one before clustering."""
    items = [
        item("cnbc", "Tesla recalls Model Y vehicles over suspension", origin="a.com"),
        item("cnbc", "Musk says Optimus production begins next quarter",
             ts=T0 + dt.timedelta(minutes=10), origin="b.com"),
    ]
    assert len(cluster_items(items)) == 2


def test_clustering_creates_the_corroboration_that_confidence_needs():
    """A single source can never clear the action threshold by design, so
    grouping is what makes any score reachable at all."""
    headline = "Tesla recalls Model Y vehicles over suspension"
    solo = cluster_items([item("cnbc", headline, origin="cnbc.com")])[0]
    grouped = cluster_items([
        item("cnbc", headline, origin="cnbc.com"),
        item("marketwatch", "Tesla recalling Model Y cars for suspension problem",
             ts=T0 + dt.timedelta(minutes=20), origin="marketwatch.com"),
        item("electrek", "Tesla Model Y suspension recall announced",
             ts=T0 + dt.timedelta(minutes=40), origin="electrek.co"),
    ])[0]
    assert len(grouped.origins) == 3
    assert score_cluster(grouped, T0).c > score_cluster(solo, T0).c


def test_headline_similarity_is_measurable():
    from tbot.data.news import title_similarity

    a = "Tesla recalls 12,000 Model Y vehicles over suspension"
    b = "Tesla recalling 12,000 Model Y cars for suspension issue"
    c = "Fed holds rates steady at September meeting"
    assert title_similarity(a, b) > 0.35
    assert title_similarity(a, c) < 0.10
    assert title_similarity(a, a) == 1.0


def test_different_headlines_stay_separate():
    items = [
        item("cnbc", "Tesla recalls vehicles", origin="a.com"),
        item("cnbc", "Tesla cuts prices in Europe", origin="b.com"),
    ]
    assert len(cluster_items(items)) == 2


def test_undated_items_are_excluded_rather_than_assumed_now():
    undated = NewsItem(news_id="x", source="cnbc", title="Something", published_ts=None)
    assert cluster_items([undated]) == []


def test_timestamp_provenance_is_recorded():
    """EC-55: an ingestion time mistaken for a publication time corrupts labels."""
    it = item("gdelt", origin="x.com", ts_kind=TimestampKind.SEEN,
              ts_precision=TimestampPrecision.BATCH_15MIN)
    assert it.ts_kind is TimestampKind.SEEN
    assert it.ts_precision is TimestampPrecision.BATCH_15MIN


# ------------------------------------------------------------- relevance
def test_unrelated_market_news_is_excluded():
    """Regression, found live. CNBC and MarketWatch carry general market news,
    and the bot was treating "Adobe names new CEO" as a Tesla signal.
    """
    adobe = item("cnbc", "Adobe names Anil Chakravarthy as CEO", origin="cnbc.com")
    assert not adobe.is_relevant
    assert cluster_items([adobe]) == []


def test_tesla_news_from_a_general_feed_is_kept():
    for title in ("Tesla shares rally ahead of Cybercab event",
                  "TSLA climbs 6% on delivery numbers",
                  "Musk says robotaxi launch is imminent",
                  "NHTSA probes Model Y suspension failures"):
        assert item("cnbc", title, origin="cnbc.com").is_relevant, title


def test_a_symbol_specific_feed_needs_no_keyword():
    """Electrek and the TSLA-tagged feeds only ever carry Tesla items."""
    assert item("electrek", "New Supercharger sites open in Norway").is_relevant
    assert item("seeking_alpha", "Q3 delivery preview").is_relevant
    assert not item("marketwatch", "New Supercharger sites open in Norway").is_relevant


# ------------------------------------------------- regressions, 2026-09-04
def test_the_plural_models_is_not_a_tesla_story():
    """"Select Models" matched `model\\s*[3sxy]` as "Model S".

    On 2026-09-04 that made "Chris Auffenberg Buick Is Offering 1.9% APR on
    Select Models" the single highest-confidence Tesla item across every feed,
    and the only one above the 40% floor. A false positive here does not add
    noise, it becomes the story the bot trades.
    """
    from tbot.data.news import _RELEVANCE

    assert not _RELEVANCE.search("Chris Auffenberg Buick Is Offering 1.9% APR "
                                 "on Select Models")
    assert not _RELEVANCE.search("GM announces new electric models for 2027")


def test_the_real_tesla_models_still_match():
    from tbot.data.news import _RELEVANCE

    for title in ("Tesla Model S Plaid sets a record", "Model 3 refresh spotted",
                  "New Model Y arrives in Europe", "Model X recall widens"):
        assert _RELEVANCE.search(title), title


def test_the_half_life_outlives_the_measured_corroboration_lag():
    """Confidence is R x C x D, so a story needs corroboration AND freshness.

    Measured across 20 multi-source clusters on the live feeds, the lag from
    the first independent source to the second was a median of 5.7 hours. At
    the previous 30-minute default that gives D = 0.0004, so a story had
    decayed to nothing before it could ever be corroborated — the two
    requirements were mutually exclusive and no news signal could clear its
    floor. Observed: a five-source cluster with R=0.75 and C=0.87 scored 0%.
    """
    from tbot.data.news import DEFAULT_HALF_LIFE_S

    measured_lag_s = 5.7 * 3600
    decay_at_lag = 2.0 ** (-measured_lag_s / DEFAULT_HALF_LIFE_S)
    assert decay_at_lag > 0.25, (
        "a corroborated story must still be worth something when its second "
        "source arrives"
    )


def test_corroboration_raises_confidence_rather_than_lowering_it():
    """The property the old parameters inverted.

    Merging more coverage into a cluster pulls `first_seen` earlier, so with a
    short half-life every extra source made the score *worse*. Two sources must
    beat one at the same age.
    """
    import datetime as _dt

    from tbot.data.news import EventClass, NewsCluster, NewsItem, score_cluster

    now = _dt.datetime(2026, 9, 4, 18, 0, tzinfo=_dt.UTC)
    at = now - _dt.timedelta(hours=3)

    def cluster(sources):
        return NewsCluster(
            cluster_id="c", event_class=EventClass.RECALL,
            items=[NewsItem(news_id=f"n{i}", source=s,
                            title="Tesla recalls 200,000 Model Y",
                            published_ts=at, origin_domain=f"{s}.com")
                   for i, s in enumerate(sources)])

    one = score_cluster(cluster(["cnbc"]), now, ceiling=1.0)
    three = score_cluster(cluster(["cnbc", "marketwatch", "investing_com"]),
                          now, ceiling=1.0)
    assert three.confidence > one.confidence
    assert three.c > one.c


# ------------------------------------------- corroboration and distinctive words
def test_a_shared_common_word_is_not_evidence_of_the_same_story():
    """Plain Jaccard cannot separate these, and the gap is not a tuning problem.

    Measured on 466 live items. Both pairs scored **0.286** on plain Jaccard --
    the same number on opposite sides of the only question that matters. So no
    threshold exists that admits the first and refuses the second, and lowering
    it to catch real corroboration would have fabricated corroboration that does
    not exist, letting a story clear the action threshold on a second source that
    was never there.
    """
    same = ("Tesla 'flying' Roadster demo could come this month",
            "Tesla's 'Flying Roadster' May Debut This Month Alongside")
    different = ("Tesla climbs 6% ahead of Cybercab event",
                 "10 Facts About The Tesla Cybercab")

    corpus = [*_tsla_corpus(),
        "Tesla climbs 6% ahead of Cybercab event",
        "10 Facts About The Tesla Cybercab",
        "My Tesla Cybercab launch predictions",
        "Tesla Cybercab Readies for Launch",
        "Tesla Cybercab Rollout Being Investigated",
        "Tesla 'flying' Roadster demo could come this month",
        "Tesla's 'Flying Roadster' May Debut This Month Alongside",
        "Tesla raises Cybertruck prices by $5,000",
        "Tesla discontinues its Solar Roof tiles",
        "Tesla FSD can soon avoid potholes says Elon Musk",
    ]
    idf = build_idf(corpus)

    plain_same = title_similarity(*same)
    plain_diff = title_similarity(*different)
    assert plain_diff >= plain_same * 0.6, (
        "the historical failure: unrelated pieces scored as high as real matches"
    )

    idf_same = title_similarity(*same, idf)
    idf_diff = title_similarity(*different, idf)
    assert idf_same > idf_diff * 2, (
        f"distinctive words must dominate: same={idf_same:.3f} diff={idf_diff:.3f}"
    )


def _tsla_corpus() -> list[str]:
    """A realistic single-symbol feed: every headline says "Tesla", once each.

    The size matters. IDF separates by how *unusual* a word is, and in a
    three-item corpus nothing is unusual -- a word in one of three documents is
    only twice as rare as one in all three. The live measurement that motivated
    this used 466 items, where the ratio is nine to one.
    """
    subjects = ["recalls 12,000 vehicles", "opens a Berlin factory",
                "beats delivery estimates", "names a chief financial officer",
                "cuts Model Y pricing", "reports a battery fire",
                "wins a Nevada tax ruling", "delays the Semi programme",
                "expands Supercharger access", "settles an Autopilot suit",
                "starts Optimus production", "halts Shanghai output",
                "files an annual report", "adds a board director",
                "raises Cybertruck prices", "opens a Texas showroom",
                "posts record revenue", "buys a lithium refinery",
                "faces an NHTSA probe", "launches insurance in Ohio"]
    return [f"Tesla {s}" for s in subjects]


def test_a_word_in_every_headline_carries_almost_no_weight():
    """"tesla" is in every item of a TSLA feed, so it cannot distinguish stories."""
    idf = build_idf(_tsla_corpus())
    assert idf[_stem("tesla")] < idf[_stem("recalls")] / 3, (
        "a word in every headline must be weak evidence, never decisive"
    )
    assert idf[_stem("tesla")] > 0, "but never zero -- that stops all clustering"


def test_two_unrelated_headlines_sharing_only_the_ticker_do_not_cluster():
    """The guard that matters: corroboration must never be manufactured.

    A fabricated second source is worse than no trade at all -- it is the one
    input the action threshold cannot check for itself.
    """
    idf = build_idf(_tsla_corpus())
    a, b = "Tesla opens a Berlin factory", "Tesla names a chief financial officer"
    assert title_similarity(a, b, idf) < 0.12, "below the clustering threshold"


# --------------------------------------------- every story reaches a bucket
def test_every_event_class_has_a_timing():
    """Four classes were in neither set and fell through to UNKNOWN.

    UNKNOWN had no panel on the dashboard, so on 2026-09-08 a live session
    showed "no unscheduled news in the window" while twelve stories sat in a
    bucket nothing rendered: 7 FSD_ROBOTAXI, 4 UNCLASSIFIED, 1 ANALYST_RATING.

    UNCLASSIFIED is the one legitimate exception -- it is the class for a
    headline the classifier could not place, and asserting it arrived without
    warning would be inventing a fact about it.
    """
    from tbot.data.events import SCHEDULED_CLASSES, UNSCHEDULED_CLASSES
    from tbot.data.news import EventClass

    placed = set(SCHEDULED_CLASSES) | set(UNSCHEDULED_CLASSES)
    missing = sorted(c.value for c in set(EventClass) - placed)
    assert missing == ["UNCLASSIFIED"], (
        f"{missing} have no timing, so they fall through to UNKNOWN, and "
        f"UNKNOWN is a bucket the operator may never see")


def test_a_class_is_never_in_both_sets():
    """Scheduled blocks a trade and unscheduled does not. Both is incoherent."""
    from tbot.data.events import SCHEDULED_CLASSES, UNSCHEDULED_CLASSES

    assert not (set(SCHEDULED_CLASSES) & set(UNSCHEDULED_CLASSES))


def test_the_reclassified_classes_change_no_trading_behaviour():
    """FSD, analyst ratings and production moved UNKNOWN -> UNSCHEDULED.

    That is a labelling fix, and it must stay one: `explain` blocks only
    SCHEDULED, and UNKNOWN and UNSCHEDULED both return an unblocked action. If
    that ever stops being true, this reclassification silently becomes a change
    to what the bot trades.
    """
    from tbot.compute.confidence import explain
    from tbot.data.events import Timing

    unsched = explain(0.8, direction="up", timing=Timing.UNSCHEDULED,
                      components={}, sources=["x"], data=None)
    unknown = explain(0.8, direction="up", timing=Timing.UNKNOWN,
                      components={}, sources=["x"], data=None)
    assert unsched.action == unknown.action
    assert not unsched.blockers and not unknown.blockers

    sched = explain(0.8, direction="up", timing=Timing.SCHEDULED,
                    components={}, sources=["x"], data=None)
    assert sched.blockers, "scheduled news must still be blocked"


def test_an_fsd_release_is_unscheduled_news():
    """Tesla ships a build when it ships one. There is no calendar for it.

    The live headline this was written from: "Tesla FSD v14.2 Lite & FSD v14.3.9
    Release Notes (Update 2026.27.6)".
    """
    import datetime as dt

    from tbot.data.events import Timing, classify_timing
    from tbot.data.news import EventClass, NewsCluster, NewsItem

    now = dt.datetime(2026, 9, 8, 20, 0, tzinfo=dt.UTC)
    item = NewsItem(news_id="g1", source="teslarati",
                    title="Tesla FSD v14.2 Lite Release Notes",
                    published_ts=now, ts_kind="published",
                    origin_domain="teslarati.com", url="https://x")
    cluster = NewsCluster(cluster_id="c1", items=[item],
                          event_class=EventClass.FSD_ROBOTAXI)
    assert classify_timing(cluster, now=now) is Timing.UNSCHEDULED


def test_an_unplaceable_headline_stays_unknown():
    """Inventing a timing for it would be asserting a fact we do not have."""
    import datetime as dt

    from tbot.data.events import Timing, classify_timing
    from tbot.data.news import EventClass, NewsCluster, NewsItem

    now = dt.datetime(2026, 9, 8, 20, 0, tzinfo=dt.UTC)
    item = NewsItem(news_id="g2", source="x",
                    title="Tesla: Still Far From A Convenient Investment",
                    published_ts=now, ts_kind="published",
                    origin_domain="example.com", url="https://x")
    cluster = NewsCluster(cluster_id="c2", items=[item],
                          event_class=EventClass.UNCLASSIFIED)
    assert classify_timing(cluster, now=now) is Timing.UNKNOWN


# --------------------------------------------- origination, not delivery
def test_a_syndicated_story_counted_one_origin_per_carrier():
    """The syndication trap the score exists to avoid, in the numbers.

    One wire release, three outlets rewriting it. Counting the delivering feed
    gives C = 1 - (1-0.42)(1-0.36)(1-0.27) = 0.729 and confidence 0.510 at
    R = 0.70 and D = 1; counting the one originating domain gives C = 0.42 and
    confidence 0.294. NEWS_FLOOR is 0.40, so the inflated story becomes the
    thesis the bot trades while the honest one is dropped -- a position opened
    on corroboration that does not exist.
    """
    carriers = ["benzinga", "investing_com", "motley_fool"]
    headline = "Tesla recalls 200,000 Model Y"
    inflated = NewsCluster(
        cluster_id="c1", event_class=EventClass.RECALL,
        items=[item(s, headline, origin=s) for s in carriers])
    honest = NewsCluster(
        cluster_id="c2", event_class=EventClass.RECALL,
        items=[item(s, headline, origin="prnewswire.com") for s in carriers])

    assert score_cluster(inflated, T0).c == pytest.approx(0.729, abs=5e-3)
    assert score_cluster(honest, T0).c == pytest.approx(0.42, abs=5e-3)
    assert score_cluster(honest, T0).confidence < 0.40 < score_cluster(
        inflated, T0).confidence


def test_an_aggregator_of_unknown_origin_corroborated_on_its_own_name():
    """bing_news is an aggregator: it re-publishes other outlets' work.

    Its own spec note says it can only corroborate through the originating
    domain, never on its own, but `origin` fell back to the feed name, so it
    scored C = 0.30 as though it had reported the story itself. Measured live
    on 2026-09-09 it was the sole origin of 5 of the 18 clusters the bot held.

    With no readable publisher the honest answer is that the origin is unknown,
    and an unknown origin corroborates nothing.
    """
    unknown = NewsCluster(
        cluster_id="c3", event_class=EventClass.RECALL,
        items=[item("bing_news", "Tesla recalls 200,000 Model Y")])
    assert unknown.origins == set(), "an unknown origin is not an origin"
    assert score_cluster(unknown, T0).c == 0.0

    known = NewsCluster(
        cluster_id="c4", event_class=EventClass.RECALL,
        items=[item("bing_news", "Tesla recalls 200,000 Model Y",
                    origin="usatoday.com")])
    assert known.origins == {"usatoday.com"}
    assert score_cluster(known, T0).c > 0.0


def test_a_publisher_feed_with_no_link_still_counts_as_itself():
    """Only aggregators lose their vote. A publisher's own feed is the origin.

    Electrek's feed carries Electrek's reporting, so an item from it with no
    readable link is still one independent origin -- keyed by the feed name
    rather than by the domain, which is the same publisher either way.
    """
    cluster = NewsCluster(
        cluster_id="c5", event_class=EventClass.RECALL,
        items=[item("electrek", "Tesla recalls 200,000 Model Y")])
    assert cluster.origins == {"electrek"}
    assert score_cluster(cluster, T0).c > 0.0
