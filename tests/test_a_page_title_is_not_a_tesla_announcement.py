"""Tier one is granted to a source, and it is earned by a parser.

``ir_tesla`` reaches corroboration 1.0 from a single origin at reliability
1.00. The rule for that grant is explicit in `data.news.TIER1`: a source is
tier one only if it is a primary publisher **and** every item it emits is
necessarily about this underlying. Tesla's own investor-relations site is the
first by definition. The second is *not* a property of the feed -- it is a
property of the filter.

``ir.tesla.com/rss.xml`` is a Drupal node feed. Measured live 2026-09-20, the
ten items on it were:

    /press-release/...   5   the registrant announcing something
    /webcast-2026-07-22  1   a scheduled call
    /webcast-2026-04-22  1   the previous quarter's, as a replay page
    /node/2570           1   that same webcast again, before it had a slug
    /node/2569           1   titled "2026"
    /node/2566           1   titled "Q2 2026"

Half the body is pages, not announcements, and `ir_tesla` is also exempt from
the relevance filter (`SYMBOL_SPECIFIC_SOURCES`) because two of its real press
releases are titled "Q2 2026 Delivery Consensus" and "Q2 2026 Earnings
Consensus" and never say Tesla. Put those two facts together and without the
path filter a node titled **"2026"** is a Tesla news item at
``R x C x D = 1.00 x 1.0 x ~1.0`` -- the same shape as the `fred` trap, which
is a full-confidence trade on a story with no content in it.

This file is the filter's guard. The fixture is the real feed body.
"""
import datetime as dt

import pytest

from tbot.data.news import (
    SYMBOL_SPECIFIC_SOURCES,
    TIER1,
    NewsCluster,
    cluster_items,
    score_cluster,
)
from tbot.data.sources import IR_TESLA_RELEASE_PATH, parse_ir_tesla, parse_rss

# The ten items ir.tesla.com/rss.xml carried on 2026-09-20, trimmed to the
# fields the parser reads. The guids are the real Drupal node ids.
FEED = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xml:base="https://ir.tesla.com/"><channel>
<title>Tesla Investor Relations</title><link>https://ir.tesla.com/</link>
<item><title>Tesla, Inc. Q2 2026 Financial Results and Q&amp;A Webcast</title>
  <link>https://ir.tesla.com/webcast-2026-07-22</link>
  <pubDate>Thu, 30 Jul 2026 16:23:21 +0000</pubDate>
  <guid isPermaLink="false">2575 at https://ir.tesla.com</guid></item>
<item><title>Tesla Releases Second Quarter 2026 Financial Results</title>
  <link>https://ir.tesla.com/press-release/tesla-releases-second-quarter-2026-financial-results</link>
  <pubDate>Wed, 22 Jul 2026 19:57:37 +0000</pubDate>
  <guid isPermaLink="false">2572 at https://ir.tesla.com</guid></item>
<item><title>Q2 2026 Earnings Consensus</title>
  <link>https://ir.tesla.com/press-release/earnings-consensus-second-quarter-2026</link>
  <pubDate>Fri, 17 Jul 2026 17:45:36 +0000</pubDate>
  <guid isPermaLink="false">2571 at https://ir.tesla.com</guid></item>
<item><title>Tesla, Inc. Q2 2026 Financial Results and Q&amp;A Webcast</title>
  <link>https://ir.tesla.com/node/2570</link>
  <pubDate>Wed, 15 Jul 2026 17:17:41 +0000</pubDate>
  <guid isPermaLink="false">2570 at https://ir.tesla.com</guid></item>
<item><title>2026</title>
  <link>https://ir.tesla.com/node/2569</link>
  <pubDate>Tue, 07 Jul 2026 17:39:48 +0000</pubDate>
  <guid isPermaLink="false">2569 at https://ir.tesla.com</guid></item>
<item><title>Tesla Second Quarter 2026 Production, Deliveries &amp; Deployments</title>
  <link>https://ir.tesla.com/press-release/tesla-second-quarter-2026-production-deliveries-and-deployments</link>
  <pubDate>Thu, 02 Jul 2026 12:51:37 +0000</pubDate>
  <guid isPermaLink="false">2567 at https://ir.tesla.com</guid></item>
<item><title>Q2 2026</title>
  <link>https://ir.tesla.com/node/2566</link>
  <pubDate>Fri, 26 Jun 2026 20:53:52 +0000</pubDate>
  <guid isPermaLink="false">2566 at https://ir.tesla.com</guid></item>
<item><title>Q2 2026 Delivery Consensus</title>
  <link>https://ir.tesla.com/press-release/delivery-consensus-second-quarter-2026</link>
  <pubDate>Fri, 26 Jun 2026 20:47:06 +0000</pubDate>
  <guid isPermaLink="false">2565 at https://ir.tesla.com</guid></item>
<item><title>Tesla, Inc. Q1 2026 Financial Results and Q&amp;A Webcast</title>
  <link>https://ir.tesla.com/webcast-2026-04-22</link>
  <pubDate>Mon, 27 Apr 2026 17:26:14 +0000</pubDate>
  <guid isPermaLink="false">2553 at https://ir.tesla.com</guid></item>
<item><title>Tesla Releases First Quarter 2026 Financial Results</title>
  <link>https://ir.tesla.com/press-release/tesla-releases-first-quarter-2026-financial-results</link>
  <pubDate>Wed, 22 Apr 2026 19:39:33 +0000</pubDate>
  <guid isPermaLink="false">2547 at https://ir.tesla.com</guid></item>
</channel></rss>"""

NOW = dt.datetime(2026, 7, 22, 20, 0, tzinfo=dt.UTC)


@pytest.fixture
def parsed():
    return parse_ir_tesla(FEED)


def test_a_page_title_is_not_a_tesla_announcement(parsed):
    """The named defect: "2026" scoring as a full-confidence Tesla story."""
    titles = [item.title for item in parsed]
    assert "2026" not in titles, (
        'a node page titled "2026" reached the scorer as an ir_tesla item. '
        "ir_tesla is tier one and exempt from the relevance filter, so that "
        "page title is a news signal at R x C x D = 1.00 x 1.0 x ~1.0.")
    assert "Q2 2026" not in titles

    # And prove the exposure is real rather than theoretical: the same body
    # read by the unfiltered RSS parser puts that node one step from a trade.
    unfiltered = {item.title for item in parse_rss(FEED, "ir_tesla")}
    assert "2026" in unfiltered, (
        "the fixture no longer contains the node this test is named after")


def test_every_item_the_parser_emits_is_a_press_release(parsed):
    """Criterion (b) of the tier-one grant, proved rather than asserted."""
    assert parsed, "the parser returned nothing from a body with five releases"
    for item in parsed:
        assert item.url and IR_TESLA_RELEASE_PATH in item.url, (
            f"{item.title!r} is tier one and is not a press release")
    assert len(parsed) == 5


def test_ir_tesla_is_tier_one_and_exempt_from_relevance_together():
    """Either alone is safe. The two together are why the filter must hold.

    Tier one forces C to 1.0. The relevance exemption means a headline need not
    say Tesla. A source with both and no content filter turns any page it
    publishes into a tradeable story.
    """
    from tbot.data.news import ir_tesla_allowed

    assert ("ir_tesla" in TIER1) == ir_tesla_allowed(), (
        "the tier-one grant follows the operator switch -- Tesla's terms "
        "could not be read, so the source ships off and TIER1 drops the name "
        "with it")
    assert "ir_tesla" in SYMBOL_SPECIFIC_SOURCES


def test_a_press_release_with_no_tesla_in_the_title_still_scores():
    """"Q2 2026 Delivery Consensus" is Tesla's own words and names no company.

    This is the reason for the relevance exemption, and it is the reason the
    path filter has to carry the whole weight of the tier-one grant.
    """
    consensus = next(i for i in parse_ir_tesla(FEED)
                     if i.title == "Q2 2026 Delivery Consensus")
    assert consensus.is_relevant
    assert consensus.origin == "ir.tesla.com"


def test_one_origin_is_enough_because_that_is_the_whole_point(monkeypatch):
    """The structural block this source was added to remove.

    A non-tier-one origin caps corroboration at 0.45. Tesla's own announcement
    reaches 1.0 alone, so the bot no longer has to wait a median 1,046 seconds
    for a second outlet to rewrite what Tesla already said.
    """
    import tbot.data.news as news_mod

    # The grant is gated on TBOT_ALLOW_IR_TESLA, because Tesla's terms could
    # not be read and an unread source is not polled. What is under test here
    # is what the grant DOES once the operator turns it on, so it is granted
    # explicitly rather than inherited from this process's environment.
    monkeypatch.setattr(news_mod, "TIER1", news_mod.TIER1 | {"ir_tesla"})

    release = next(i for i in parse_ir_tesla(FEED)
                   if i.title.startswith("Tesla Releases Second Quarter"))
    cluster = NewsCluster(cluster_id="c", items=[release])
    breakdown = score_cluster(cluster, release.published_ts)
    assert breakdown.c == 1.0
    assert breakdown.r == 1.0
    assert breakdown.confidence > 0.40


def test_an_edited_page_keeps_the_row_it_already_holds(parsed):
    """The guid is the Drupal node id, so a re-save is not a second story.

    The pubDate of an edited node may move. The key does not, which is what
    makes the write idempotent on the natural key the publisher chose.
    """
    ids = [item.news_id for item in parsed]
    assert len(ids) == len(set(ids))
    assert "ir_tesla:2572 at https://ir.tesla.com" in ids


def test_the_parser_survives_a_body_that_is_not_the_feed():
    """A cycle never raises, and an error page is not an announcement."""
    assert parse_ir_tesla(b"<html><body>503</body></html>") == []
    assert parse_ir_tesla(b"") == []


def test_items_with_no_link_are_dropped_rather_than_assumed():
    """No link means no path, and an unverifiable path is not a press release.

    Unknown is not "probably fine". A tier-one item whose provenance cannot be
    read must not inherit the grant.
    """
    linkless = b"""<?xml version="1.0"?><rss version="2.0"><channel>
    <item><title>Tesla announces something</title>
    <pubDate>Wed, 22 Jul 2026 19:57:37 +0000</pubDate>
    <guid isPermaLink="false">9999 at https://ir.tesla.com</guid></item>
    </channel></rss>"""
    assert parse_ir_tesla(linkless) == []


def test_the_releases_cluster_by_quarter_rather_than_all_together():
    """Sanity on the real body: five releases are not one story.

    Clustering runs on a three-hour window, and these span three months, so
    each is its own cluster. If they ever merged, one stale quarter would be
    corroborating the next.
    """
    clusters = cluster_items(parse_ir_tesla(FEED), window_s=10800.0)
    assert len(clusters) == 5
