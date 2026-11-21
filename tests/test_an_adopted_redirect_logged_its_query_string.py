"""D7 (gap hunt G5 review, 21 Nov 2026): the log line written when a permanent redirect is
adopted named the whole target, query string included.

The live case is the one that made DATA-6: ``https://www.fool.com/feeds/index.aspx`` answers 301
to ``https://www.fool.com/a/feeds/foolwatch?apikey=foolwatch-feed``. The INFO line
``fetch: <asked> moved permanently to <target> ...`` wrote that key into the log at every
adoption (once a run per feed), and the 403 hold line wrote the asked URL the same way. A query
string is where a feed puts a key. A log line names the host and the path; the query, any
user-info and any fragment are left out.
"""
from __future__ import annotations

import datetime as dt
import logging

import httpx
import pytest
import respx

from tbot.data import fetch as fetch_module
from tbot.data.fetch import Fetcher
from tbot.data.sources import NEWS_SOURCES
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 11, 20, 14, 0, tzinfo=dt.UTC)
RSS = (b'<?xml version="1.0"?><rss version="2.0"><channel><item><title>Tesla</title>'
       b"<pubDate>Fri, 20 Nov 2026 13:45:00 GMT</pubDate><link>https://example.com/a</link>"
       b"<guid>a1</guid></item></channel></rss>")

ASKED = "https://www.fool.com/feeds/index.aspx"
TARGET = "https://www.fool.com/a/feeds/foolwatch?apikey=foolwatch-feed"
SECRET = "foolwatch-feed"


@pytest.fixture()
def fetcher():
    registry = SourceRegistry()
    for spec in NEWS_SOURCES:
        registry.register(spec.name, critical=spec.critical,
                          expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)
    f = Fetcher(registry=registry, max_retries=0)
    yield f
    f.close()


def _messages(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == fetch_module.log.name]


@respx.mock
def test_an_adopted_redirect_logged_its_query_string(fetcher, caplog):
    respx.get(ASKED).mock(return_value=httpx.Response(301, headers={"Location": TARGET}))
    respx.get(TARGET).mock(return_value=httpx.Response(200, content=RSS))
    with caplog.at_level(logging.INFO, logger=fetch_module.log.name):
        result = fetcher.get(ASKED, source="motley_fool", now=T0)
    assert result.ok
    adopted = [m for m in _messages(caplog) if "moved permanently" in m]
    assert len(adopted) == 1, "the adoption is still logged, once"
    assert SECRET not in adopted[0] and "apikey" not in adopted[0], adopted[0]
    # What stays: the host and the path, so the line still says where the feed went.
    assert "https://www.fool.com/a/feeds/foolwatch" in adopted[0]
    assert ASKED in adopted[0]
    # The behaviour is unchanged: the full target is still what is asked.
    assert fetcher._adopted[ASKED] == TARGET


@respx.mock
def test_a_403_hold_logged_the_query_string_of_the_url_it_held(fetcher, caplog):
    url = "https://feeds.example.test/rss?token=s3cret-token#frag"
    respx.get(url.split("#")[0]).mock(return_value=httpx.Response(403))
    with caplog.at_level(logging.INFO, logger=fetch_module.log.name):
        fetcher.get(url, source="globenewswire", now=T0)
    held = [m for m in _messages(caplog) if "answered 403" in m]
    assert len(held) == 1
    assert "s3cret-token" not in held[0] and "token=" not in held[0], held[0]
    assert "https://feeds.example.test/rss" in held[0]


@pytest.mark.parametrize("url, expected", [
    ("https://h.test/a/b?k=v", "https://h.test/a/b"),
    ("https://user:pw@h.test:8443/a?k=v#f", "https://h.test:8443/a"),
    ("https://h.test", "https://h.test"),
    ("https://[::1/a?k=v", "<unreadable url>"),
])
def test_the_loggable_form_of_a_url_names_host_and_path_only(url, expected):
    assert fetch_module._loggable_url(url) == expected
