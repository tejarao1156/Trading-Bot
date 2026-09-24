"""One syndicated article is one origin, whatever hostname carries it.

Corroboration is ``1 - prod(1 - 0.6 * R)`` over *independent originating*
sources, and the origin key was the full hostname of the article link. Two
ways that counted one article more than once, both measured on the live store
(68,414 rows, read-only, 2026-09-23):

* **A syndication chain.** Title hash ``09fd57f60c07fa94`` -- "Tesla's humanoid
  robot push gets a cold splash of reality from China" -- sat under
  charlotteobserver.com, kansascity.com, miamiherald.com, newsobserver.com and
  sacbee.com, every link ending ``/news/business/article317333620.html``. One
  McClatchy article scored as five independent confirmations. It was the only
  path in the store carried by more than one host.
* **Subdomain variants.** ``uk.finance.yahoo.com`` and ``finance.yahoo.com``
  were distinct keys -- the only registrable-domain collision in the store.

Both are the EC-93 case the module exists to prevent. The fix keys an origin
on the publisher's registrable domain and joins origins that carry the same
distinctive article path. The tests below also pin the other direction,
because a guard that merges two genuinely independent outlets refuses a
legitimate trade: distinct paths, generic paths, per-tenant hosting and
two-label country suffixes all stay separate.
"""

from __future__ import annotations

import datetime as dt

from tbot.data.news import NewsCluster, NewsItem, origin_from_url, score_cluster

T0 = dt.datetime(2026, 9, 21, 22, 17, tzinfo=dt.UTC)
MCCLATCHY = ("charlotteobserver.com", "kansascity.com", "miamiherald.com",
             "newsobserver.com", "sacbee.com")
PATH = "/news/business/article317333620.html"
TITLE = "Tesla's humanoid robot push gets a cold splash of reality from China"


def bing(target: str) -> str:
    """The link exactly as Bing's RSS delivered it to the live store."""
    enc = target.replace(":", "%3a").replace("/", "%2f")
    return ("http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid="
            f"&tid=6ab2593fc0ee4a0895441e11b944471d&url={enc}&mkt=en-us")


def item(source: str, url: str | None, n: int = 0, *, origin: str | None = None) -> NewsItem:
    return NewsItem(
        news_id=f"{source}:{n}", source=source, title=TITLE, published_ts=T0,
        origin_domain=origin if origin is not None else origin_from_url(url),
        url=url,
    )


def cluster(*items: NewsItem) -> NewsCluster:
    return NewsCluster(cluster_id="c", items=list(items))


def c_of(cl: NewsCluster) -> float:
    return score_cluster(cl, T0).c


def test_one_syndicated_article_counted_as_five_origins():
    five = cluster(*(item("bing_news", bing(f"https://www.{h}{PATH}"), n)
                     for n, h in enumerate(MCCLATCHY)))
    one = cluster(item("bing_news", bing(f"https://www.sacbee.com{PATH}")))

    assert {i.origin_domain for i in five.items} == set(MCCLATCHY), (
        "the fixture must reproduce the live rows: five distinct publisher hosts")
    assert len(five.origins) == 1, sorted(five.origins)
    assert c_of(five) == c_of(one)


def test_a_regional_subdomain_is_the_same_publisher():
    cl = cluster(
        item("yahoo_finance", "https://finance.yahoo.com/news/tesla-robotaxi-123456.html", 0),
        item("yahoo_finance", "https://uk.finance.yahoo.com/news/tesla-robotaxi-7654321.html", 1),
    )
    assert {i.origin_domain for i in cl.items} == {"finance.yahoo.com", "uk.finance.yahoo.com"}
    assert len(cl.origins) == 1, sorted(cl.origins)


# ---------------------------------------------------------- the other direction


def test_two_independent_outlets_are_still_two_origins():
    cl = cluster(
        item("cnbc", "https://www.cnbc.com/2026/09/21/tesla-robot-china-123456.html", 0),
        item("marketwatch", "https://www.marketwatch.com/story/tesla-robot-china-7654321", 1),
    )
    one = cluster(cl.items[0])
    assert len(cl.origins) == 2
    assert c_of(cl) > c_of(one), "a second independent outlet must still raise C"


def test_a_generic_path_on_two_hosts_does_not_merge_them():
    for path in ("", "/", "/news", "/index.html", "/business/"):
        cl = cluster(item("cnbc", f"https://www.cnbc.com{path}", 0),
                     item("marketwatch", f"https://www.marketwatch.com{path}", 1))
        assert len(cl.origins) == 2, (path, sorted(cl.origins))


def test_tenants_of_a_shared_host_are_separate_publishers():
    cl = cluster(item("rss_a", "https://alpha.substack.com/p/tesla-robots", 0),
                 item("rss_b", "https://beta.substack.com/p/tesla-deliveries", 1))
    assert len(cl.origins) == 2, sorted(cl.origins)


def test_a_two_label_country_suffix_is_not_one_publisher():
    cl = cluster(item("rss_a", "https://www.bbc.co.uk/news/business-68000001", 0),
                 item("rss_b", "https://www.telegraph.co.uk/business/2026/09/21/tesla/", 1))
    assert len(cl.origins) == 2, sorted(cl.origins)


def test_an_item_without_a_link_still_counts_by_its_named_origin():
    cl = cluster(item("cnbc", None, 0, origin="cnbc.com"),
                 item("marketwatch", None, 1, origin="marketwatch.com"))
    assert cl.origins == {"cnbc.com", "marketwatch.com"}


def test_a_feed_name_origin_is_left_as_it_is():
    """A publisher's own feed with no readable link keys on the feed name."""
    cl = cluster(item("electrek", None, 0), item("teslarati", None, 1))
    assert cl.origins == {"electrek", "teslarati"}


def test_a_source_element_name_is_not_parsed_as_a_hostname():
    """``<source>`` text is free prose; "U.S. News" must not become "S. News"."""
    cl = cluster(item("rss_a", None, 0, origin="U.S. News & World Report"),
                 item("rss_b", None, 1, origin="Dow Jones & Co. Newswires"))
    assert cl.origins == {"U.S. News & World Report", "Dow Jones & Co. Newswires"}
