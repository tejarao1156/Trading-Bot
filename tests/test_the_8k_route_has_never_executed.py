"""The one route that can clear the acting bar, proved before it first fires.

**The measurement.** 473 news clusters are recorded in the ledger. The highest
confidence any of them ever reached is **0.3340**, and **zero** have ever
reached the 0.40 acting bar. Reclustering the whole corpus at the most generous
possible freshness, the best non-tier-1 cluster reaches 0.428 news -- 0.269
after the flow, chart and data factors -- which is below the bar. So on the
evidence this system has, news has never once been able to make it trade.

**The one route that can.** ``score_cluster`` short-circuits corroboration for
a tier-one item::

    if any(i.is_tier1 for i in cluster.items): c = 1.0

``sec_edgar`` is in ``TIER1`` and carries reliability 1.00, and ``_class_for``
files its items as ``FILING_8K``, whose half-life is 90 minutes. A fresh Tesla
8-K therefore scores ``R = 1.00 x C = 1.00 x D ~ 0.93`` from **one** origin,
with no second outlet anywhere in it.

**It has never executed.** Tesla files 8-Ks a median of 21 days apart and this
bot has run two weeks. All 40 ``sec_edgar`` rows in the store are archive pulls
from the CIK browse feed, dated weeks to years back, so every one of them
scores ``D ~ 0`` and the branch has never been taken on a live filing.

That is the mistake this file is named after: the highest-value path in the
news scorer is the only one with no live evidence behind it, and the first time
it runs would otherwise be on a real filing with real money behind the
decision. It is exercised here through the **real** ``cluster_items`` and
``score_cluster`` -- no stubs, no hand-built cluster, no hand-set event class
-- so what is proved is the path the engine actually walks.

**Provenance of the figures above.** 473 / 0.3340 / 0.428 / 40 filings are
from the sweep of the operator's live ledger, not re-measured here: this
worktree has no live database. Nothing in this file depends on them -- every
number asserted below is computed from the production scorer in this process.
"""
import datetime as dt

import pytest

from tbot.compute.decision import ACT_THRESHOLD
from tbot.data.news import (
    FILING_SOURCES,
    HALF_LIFE_S,
    SOURCE_RELIABILITY,
    TIER1,
    EventClass,
    NewsItem,
    TimestampKind,
    cluster_items,
    score_cluster,
)

# A real 8-K title as the SEC's own Atom feed writes it, from the CIK browse
# URL in `data.sources.NEWS_SOURCES`. The headline does not say "Tesla", and it
# does not have to: `sec_edgar` is in `SYMBOL_SPECIFIC_SOURCES`, which is the
# only reason the relevance filter in `cluster_items` does not drop it.
FILING_TITLE = "8-K - Tesla, Inc. (0001318605) (Filer)"
FILING_URL = ("https://www.sec.gov/Archives/edgar/data/1318605/"
              "000131860526000123/tsla-8k_20260919.htm")

# The bar in force in learning mode. The acting threshold the operator runs at
# is 0.40; `ACT_THRESHOLD` (0.75) is the live one. The route must clear both,
# and it is asserted against both rather than against whichever is kinder.
LEARNING_BAR = 0.40


@pytest.fixture()
def now():
    """A fixed, timezone-aware instant. A naive datetime is an error here."""
    return dt.datetime(2026, 9, 19, 14, 30, tzinfo=dt.UTC)


def _filing(now, *, age, news_id="sec_edgar:0001318605-26-000123"):
    """One `sec_edgar` item, shaped as `data.sources.parse_rss` yields it."""
    return NewsItem(
        news_id=news_id,
        source="sec_edgar",
        title=FILING_TITLE,
        published_ts=now - age,
        ts_kind=TimestampKind.ACCEPTED,
        origin_domain="sec.gov",
        url=FILING_URL,
    )


# --------------------------------------------- the premises the route rests on
def test_the_premises_of_the_8k_route_are_all_still_true():
    """Four facts hold the route up, and each is a one-line edit away from gone.

    If any of these changes the route stops clearing the bar, and it would do so
    silently -- there is no live filing in the record to notice it on.
    """
    assert "sec_edgar" in TIER1, "the corroboration short-circuit needs tier one"
    assert SOURCE_RELIABILITY["sec_edgar"] == 1.00, "R is the other whole term"
    assert "sec_edgar" in FILING_SOURCES, "otherwise it is not classified FILING_8K"
    assert HALF_LIFE_S[EventClass.FILING_8K] == 5400.0, (
        "90 minutes: a filing is the primary source and does not wait for a "
        "second outlet, so its clock is short")


# ------------------------------------------------------------- the live route
def test_a_fresh_tesla_8k_clears_the_acting_bar_from_one_source(now):
    """The route that has never executed, executed here instead of in the market.

    Ten minutes old, one origin, no corroborating outlet anywhere: 0.93.
    """
    clusters = cluster_items([_filing(now, age=dt.timedelta(minutes=10))])
    assert len(clusters) == 1, "the filing was dropped before it was ever scored"
    cluster = clusters[0]

    # The class comes from the real `_class_for`, which is the call site that
    # was missing for the whole life of this module: `classify(item.title)`
    # never passed `is_filing`, so `FILING_8K` was unreachable in production and
    # every 8-K was scored on the 6-hour default clock.
    assert cluster.event_class is EventClass.FILING_8K, (
        "the filing flag is not reaching `classify` again")

    score = score_cluster(cluster, now, ceiling=1.0)
    assert score.r == pytest.approx(1.00), "tier-one reliability"
    assert score.c == pytest.approx(1.00), (
        "a tier-one item short-circuits corroboration; one origin is enough")
    assert len(cluster.origins) == 1, (
        "this must be proved from a SINGLE origin, or it proves nothing about "
        "a filing that no outlet has picked up yet")
    assert score.d == pytest.approx(0.926, abs=0.01), "10 min of a 90 min half-life"

    assert score.confidence >= 0.85, (
        f"the only route to the acting bar scores {score.confidence:.4f}")
    assert score.confidence > LEARNING_BAR, "below the bar in force"
    assert score.confidence > ACT_THRESHOLD, "below the live bar"
    assert score.capped_by is None, "nothing may cap a tier-one filing"


def test_an_archive_filing_scores_near_zero_so_a_backfill_cannot_trade(now):
    """The 40 rows in the store are archive pulls, and they must stay worthless.

    The SEC browse feed returns the last 40 filings whatever their date, so the
    poller sees years of 8-Ks on the first cycle after every restart. If the
    decay did not flatten them, a restart would look like forty simultaneous
    filings each scoring 0.93 -- which is a strategy that trades the archive.
    """
    for days in (1, 21, 365):
        cluster = cluster_items([_filing(now, age=dt.timedelta(days=days))])[0]
        score = score_cluster(cluster, now, ceiling=1.0)
        assert score.r == pytest.approx(1.00)
        assert score.c == pytest.approx(1.00)
        assert score.confidence < 0.001, (
            f"a {days}-day-old filing still scores {score.confidence:.4f}")
        assert score.confidence < LEARNING_BAR


def test_the_filing_decays_below_the_bar_within_its_own_half_life(now):
    """Freshness is the whole of what separates the two tests above.

    R and C are both pinned at 1.0 for this route, so D alone decides, and the
    window in which a filing is tradeable is a property of the half-life rather
    than of anything the bot does. At the 0.40 bar that window is ~2h 22m.
    """
    seen = []
    for minutes in (0, 10, 60, 143, 200):
        cluster = cluster_items([_filing(now, age=dt.timedelta(minutes=minutes))])[0]
        seen.append((minutes, score_cluster(cluster, now, ceiling=1.0).confidence))

    scores = [c for _, c in seen]
    assert scores == sorted(scores, reverse=True), "confidence must fall with age"
    above = [m for m, c in seen if c >= LEARNING_BAR]
    assert above == [0, 10, 60], (
        f"the tradeable window moved: still above {LEARNING_BAR} at {above} min")


def test_the_capability_ceiling_still_clips_a_filing(now):
    """A degraded system must not trade a filing at full confidence.

    R, C and D are all near 1.0 on this route, so the capability ladder's
    ceiling is the *only* thing left that can hold it down. If that ever stopped
    applying, the highest-scoring path in the scorer would also be the one
    immune to the ladder.
    """
    cluster = cluster_items([_filing(now, age=dt.timedelta(minutes=10))])[0]
    score = score_cluster(cluster, now, ceiling=0.30)
    assert score.confidence == pytest.approx(0.30)
    assert score.capped_by == "capability_level"
    assert score.raw > 0.85, "the raw score is preserved beside the clipped one"


def test_a_second_outlet_on_the_filing_neither_helps_nor_hurts(now):
    """Corroboration is already 1.0, so a wire picking the filing up adds nothing.

    This is the fact that `/api/blockers` got wrong: it told the operator a
    story needed "a second independent outlet" on the strength of an origin
    count alone, which is exactly backwards for the one route that needs none.
    """
    filing = _filing(now, age=dt.timedelta(minutes=10))
    wire = NewsItem(
        news_id="pr_newswire:tsla-8k-echo", source="pr_newswire",
        title="Tesla, Inc. files 8-K - Results of Operations",
        published_ts=now - dt.timedelta(minutes=9),
        origin_domain="prnewswire.com",
        url="https://www.prnewswire.com/news-releases/tesla-8k.html")

    alone = score_cluster(cluster_items([filing])[0], now, ceiling=1.0)
    together = cluster_items([filing, wire])
    # Whether the two headlines cluster is a matter for the similarity
    # threshold, and either way the filing's own score must not fall.
    best = max(score_cluster(c, now, ceiling=1.0).confidence for c in together)
    assert best >= alone.confidence - 1e-9, (
        "picking the filing up made it score lower than the filing alone")
