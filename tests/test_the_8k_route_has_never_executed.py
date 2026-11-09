"""The 8-K route: what its score reaches, and what the engine then does with it.

**The measurement.** 473 news clusters are recorded in the ledger. The highest
confidence any of them ever reached is **0.3340**, and **zero** have ever
reached the 0.40 acting bar. Reclustering the whole corpus at the most generous
possible freshness, the best non-tier-1 cluster reaches 0.428 news -- 0.269
after the flow, chart and data factors -- which is below the bar. So on the
evidence this system has, news has never once been able to make it trade.

**The one route whose SCORE can.** ``score_cluster`` short-circuits corroboration for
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
decision. Its score is exercised here through the **real** ``cluster_items`` and
``score_cluster`` -- no stubs, no hand-built cluster, no hand-set event class
-- so what is proved is the path the engine actually walks.

**The score is not the decision, and this file used to say it was.** Until
2026-09-23 this file called the route "the only route to the acting bar" and
proved it with ``score_cluster`` alone. Walked through the engine that decides
-- ``marketview.build_view``, which runs ``direction_for_cluster``,
``classify_timing`` and ``explain`` on every cluster above the news floor --
the same 0.926 filing never becomes the reading, for two reasons each of which
is sufficient on its own:

* **It has no direction.** An EDGAR title is "8-K - Tesla, Inc. (0001318605)
  (Filer)". ``DIRECTIONAL_PRIOR`` has no entry for ``FILING_8K`` and the words
  carry none, so ``direction_for_cluster`` returns "unclear" and ``build_view``
  skips the cluster before it is explained. Measured on the fixture snapshot:
  ``carried_by == "none"``.
* **It is scheduled.** ``FILING_8K`` is in ``events.SCHEDULED_CLASSES``, so
  ``classify_timing`` returns SCHEDULED and ``explain`` adds the "already
  priced" blocker and caps the action at WATCH. Given a direction, the same
  cluster at 0.926 is still not actionable; filed UNCLASSIFIED or RECALL with
  identical items it is -- which is what proves the scheduled class, and not
  the fixture, is what holds it.

The failure is conservative -- no trade, not a wrong one -- so it is pinned
here rather than changed. What was wrong was the suite certifying a route the
engine never takes. The last section of this file certifies what the engine
does, and fails the day either barrier moves, so the first live 8-K cannot
become a trade that no test in this repository has walked end to end.

**Provenance of the figures above.** 473 / 0.3340 / 0.428 / 40 filings are
from the sweep of the operator's live ledger, not re-measured here: this
worktree has no live database. Nothing in this file depends on them -- every
number asserted below is computed from the production scorer and engine in
this process.
"""
import datetime as dt

import pytest

from tbot.compute.confidence import Action
from tbot.compute.decision import ACT_THRESHOLD
from tbot.compute.polarity import direction_for_cluster
from tbot.data.events import Timing, classify_timing
from tbot.data.news import (
    FILING_SOURCES,
    HALF_LIFE_S,
    SOURCE_RELIABILITY,
    TIER1,
    EventClass,
    NewsCluster,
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
def test_a_fresh_tesla_8k_scores_above_the_acting_bar_from_one_source(now):
    """The route's score, from the real scorer: ten minutes old, one origin, 0.93.

    This is the SCORE only. Whether that score becomes a trade is decided by
    ``build_view``, and it does not -- see the last section of this file.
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
        f"the 8-K route's score is {score.confidence:.4f}")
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


# ------------------------------------- the decision, not the score (2026-09-23)
def _decided(snapshot, clusters):
    """What the engine's own decision path makes of these clusters."""
    from tbot.compute.marketview import build_view

    return build_view(snapshot, clusters, now=snapshot.ingest_ts)


def _with_a_directional_wire(filing, at, event_class):
    """The same fresh filing plus a bullish wire, filed under ``event_class``.

    Hand-built on purpose, and only here: with a real EDGAR title the filing and
    a wire do not cluster (EDGAR titles carry no event words), so this is the
    one way to ask what the engine does with a FILING_8K cluster that HAS a
    direction. The items are identical across classes, so any difference in the
    decision is the class and nothing else.
    """
    wire = NewsItem(
        news_id="cnbc:tsla-beats", source="cnbc",
        title="Tesla beats delivery estimates",
        published_ts=at - dt.timedelta(minutes=9), origin_domain="cnbc.com")
    return NewsCluster(cluster_id="8k-plus-wire", items=[filing, wire],
                       event_class=event_class)


def test_the_8k_route_was_certified_by_its_score_and_the_decision_never_takes_it(
        snapshot):
    """The mistake: "the only route to the acting bar", proved by a scorer.

    Through ``build_view`` -- the function that turns clusters into the reading
    the orders are taken from -- a fresh 8-K scoring 0.926 is not the reading at
    all. Its direction is unclear, so it is skipped before it is explained.
    """
    at = snapshot.ingest_ts
    clusters = cluster_items([_filing(at, age=dt.timedelta(minutes=10))])
    assert len(clusters) == 1
    filing = clusters[0]
    assert filing.event_class is EventClass.FILING_8K
    assert score_cluster(filing, at, ceiling=1.0).confidence > ACT_THRESHOLD, (
        "the premise moved: the score no longer clears the bar, so this test "
        "no longer says anything about the decision")

    assert direction_for_cluster(filing) == "unclear", (
        "a real EDGAR title now resolves a direction -- the 8-K route has just "
        "become live, and it has never been walked on a real filing")
    view = _decided(snapshot, clusters)
    assert view.cluster is not filing, (
        "build_view took the 8-K as its news reading: the route is live now, "
        "and the claims in this file must be re-proved end to end")
    assert view.carried_by != "news"


def test_a_directional_8k_is_blocked_as_scheduled_by_the_decision(snapshot):
    """The second barrier, which holds even if the first ever falls.

    ``FILING_8K`` is a scheduled class, so a filing cluster that does carry a
    direction reaches ``explain`` and comes back WATCH with the "already priced"
    blocker -- which ``score_contract`` copies, so every contract holds. This is
    also the reason the dashboard files every 8-K under "scheduled".
    """
    at = snapshot.ingest_ts
    filing = _filing(at, age=dt.timedelta(minutes=10))
    cluster = _with_a_directional_wire(filing, at, EventClass.FILING_8K)
    assert classify_timing(cluster, now=at) is Timing.SCHEDULED

    view = _decided(snapshot, [cluster])
    assert view.carried_by == "news" and view.cluster is cluster
    assert view.reading.direction == "up"
    assert view.reading.confidence > ACT_THRESHOLD
    assert view.reading.action is Action.WATCH
    assert any(b.startswith("scheduled event") for b in view.reading.blockers)
    assert not view.reading.is_actionable, (
        "a directional 8-K is actionable: FILING_8K is no longer treated as "
        "scheduled, and the route has become live without a live test")


@pytest.mark.parametrize("event_class", [EventClass.UNCLASSIFIED, EventClass.RECALL],
                         ids=str)
def test_the_same_items_under_an_unscheduled_class_do_act(snapshot, event_class):
    """The control. Without it the two tests above could pass because this
    snapshot blocks everything (an event window, a data-accuracy veto) rather
    than because of the 8-K's class -- and a test that passes for the wrong
    reason is the decoration this section replaces. Same items, same clock,
    same snapshot: only the class differs, and the reading is actionable."""
    at = snapshot.ingest_ts
    filing = _filing(at, age=dt.timedelta(minutes=10))
    cluster = _with_a_directional_wire(filing, at, event_class)
    view = _decided(snapshot, [cluster])
    assert view.carried_by == "news" and view.cluster is cluster
    assert view.reading.is_actionable, view.reading.blockers


# ------------------------------------- the news-cluster switch (SENSITIVITY-1102)
def test_news_cluster_enabled_false_skips_news_and_falls_to_structural_or_chart(
        snapshot):
    """The operator's "ignore news for now" switch, `news_cluster_enabled`.

    Same cluster as the control two tests up -- an UNCLASSIFIED story with a
    clear direction, scoring well above the 0.40 floor, which that control
    proves actually carries the view by default -- and the same chart and
    daily closes `test_the_structural_reading_ignored_the_ceiling_it_was_built_under`
    (test_conviction.py) uses to reach a structural reading with no cluster at
    all. With the switch at its default (``True``) this cluster still carries
    the view. With it ``False`` the news-scoring loop must be skipped
    entirely -- not merely outscored -- so `best`/`best_cluster` start and stay
    `None`, and the very same inputs fall straight through to the structural
    reading the rest of `build_view` was already going to reach given an empty
    cluster list. Everything else -- the blackout, the capability ceiling, the
    structural and chart-only functions themselves -- is untouched by the
    switch and is proved so by both calls sharing every other argument.
    """
    from test_conviction import _hot_chart

    from tbot.compute.marketview import build_view

    at = snapshot.ingest_ts
    filing = _filing(at, age=dt.timedelta(minutes=10))
    cluster = _with_a_directional_wire(filing, at, EventClass.UNCLASSIFIED)

    closes = [300.0]
    for i in range(29):
        closes.append(closes[-1] * (1.06 if i % 2 else 1 / 1.06))

    with_news = build_view(snapshot, [cluster], now=at, chart=_hot_chart(),
                           sources_agreeing=2, daily_closes=closes)
    assert with_news.carried_by == "news" and with_news.cluster is cluster, (
        "the control: this cluster must actually carry the view by default, "
        "or the test below proves nothing about the switch")

    switched_off = build_view(snapshot, [cluster], now=at, chart=_hot_chart(),
                              sources_agreeing=2, daily_closes=closes,
                              news_cluster_enabled=False)
    assert switched_off.carried_by != "news"
    assert switched_off.cluster is None, (
        "the news loop ran anyway: best_cluster must never be set while the "
        "switch is off")
    assert switched_off.carried_by == "structure", (
        "same chart and closes as the proven structural-reading test; the "
        "switch changed which path wins, not what the fallback produces")
