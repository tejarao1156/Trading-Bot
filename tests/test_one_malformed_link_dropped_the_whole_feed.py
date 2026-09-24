"""One malformed article link must cost one origin, not the whole feed.

`origin_from_url` called ``urlsplit`` outside any ``try``. The standard library
raises ``ValueError: Invalid IPv6 URL`` for a link with an unclosed bracketed
host -- ``http://[foo/bar`` -- and `parse_rss` calls `origin_from_url` for every
item, so one bad ``<link>`` raised out of the parser and every good item in the
same body was lost with it. `fetch_news`'s catch-all then replayed the feed's
previous items and wrote nothing against its health, so a feed that could no
longer be parsed read as healthy.

A link we cannot read is an unknown origin: ``None``, which `NewsItem`
already treats as "confirms nothing" for an aggregator and falls back to the
delivering feed for a publisher's own feed. Unknown is not zero, and it is not
an exception either.
"""

from __future__ import annotations

from tbot.data.news import origin_from_url
from tbot.data.sources import parse_rss

BAD = "http://[foo/bar"
BING_WRAPPING_BAD = ("http://www.bing.com/news/apiclick.aspx?ref=FexRss"
                     "&url=http%3a%2f%2f%5bfoo%2fbar")


def test_a_malformed_bracketed_host_is_an_unknown_origin_not_an_exception():
    assert origin_from_url(BAD) is None


def test_a_bing_wrapper_around_a_malformed_link_is_an_unknown_origin():
    assert origin_from_url(BING_WRAPPING_BAD) is None


def test_one_malformed_link_dropped_the_whole_feed():
    body = f"""<?xml version="1.0"?>
<rss version="2.0"><channel>
  <item>
    <title>Tesla recalls 12,000 Model Y vehicles over seat belt chime</title>
    <link>https://www.cnbc.com/2026/09/21/tesla-recall-model-y.html</link>
    <guid>good-1</guid>
    <pubDate>Mon, 21 Sep 2026 14:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Tesla deliveries preview: what analysts expect</title>
    <link>{BAD}</link>
    <guid>bad-1</guid>
    <pubDate>Mon, 21 Sep 2026 14:05:00 GMT</pubDate>
  </item>
  <item>
    <title>Tesla shares rise after recall news</title>
    <link>{BING_WRAPPING_BAD.replace("&", "&amp;")}</link>
    <guid>bad-2</guid>
    <pubDate>Mon, 21 Sep 2026 14:10:00 GMT</pubDate>
  </item>
</channel></rss>""".encode()

    items = parse_rss(body, "cnbc")

    assert [i.news_id for i in items] == ["cnbc:good-1", "cnbc:bad-1", "cnbc:bad-2"], (
        "one unreadable link must not take the readable items down with it")
    by_id = {i.news_id: i for i in items}
    assert by_id["cnbc:good-1"].origin_domain == "cnbc.com"
    assert by_id["cnbc:bad-1"].origin_domain is None
    assert by_id["cnbc:bad-2"].origin_domain is None
