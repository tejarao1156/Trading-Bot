"""bing_news's apiclick redirector regenerates its ``tid`` on every request, so
a story already stored was minted as a brand-new row on every later poll.

**Confirmed live, not assumed.** Two requests to
``https://www.bing.com/news/search?q=Tesla+TSLA&format=RSS``, two seconds
apart, 2026-09-24:

    poll 1: tid=6ab5c3290a844f34a3b6e9e881e8e843
    poll 2: tid=6ab5c32b87334287b623673671a1ecfb

for the SAME article (identical title, identical embedded ``url=`` and ``c=``
parameters), and **0 of 12 items on either poll carried a ``<guid>``
element** -- Bing's feed simply does not emit one.

`parse_rss`'s guid fallback was ``node.findtext("guid") or link or title``.
With no ``<guid>``, that fell straight to the wrapped ``link``, tid and all,
so ``news_id = f"{source}:{link}"`` was a fresh string on every poll for a
story already on disk. `news_store` upserts ``ON CONFLICT(news_id)`` (see
`src/tbot/storage/news_store.py:171-191`), so a new key is not a rewrite of
the existing row -- it is a fresh INSERT with a new first-seen
``recorded_at``, for every poll, forever. A story that broke yesterday looked
freshly published on every cycle it was re-fetched, which both inflates the
corpus (bing_news already supplies 91.6% of it, see
`tests/test_a_health_fix_halved_position_size_on_one_empty_body.py`) and
scores every re-poll as if the news were new -- recency multiplies straight
into confidence.

The fixture bodies below are the live shape: two Bing RSS polls of the exact
same story, ``tid`` different between them, no ``<guid>`` element, matching
what was measured live above.
"""
from __future__ import annotations

from tbot.data.sources import parse_rss

# Same article, two live polls two seconds apart. Only `tid` differs; `url=`
# (the real article, percent-encoded) and `c=` (Bing's own content id) do not.
# Bing emits no <guid> on either poll -- this is the live shape, not a
# simplification.
_POLL_1 = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Prediction: The Biggest Opportunity for Tesla Stock May Be Just Ahead</title>
<pubDate>Thu, 24 Sep 2026 12:00:00 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6ab5c3290a844f34a3b6e9e881e8e843&amp;url=https%3a%2f%2f247wallst.com%2finvesting%2f2026%2f09%2f24%2fprediction-the-biggest-opportunity-for-tesla-stock-may-be-just-ahead%2f&amp;c=1507974822536022855&amp;mkt=en-us</link>
</item>
</channel></rss>"""

_POLL_2 = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Prediction: The Biggest Opportunity for Tesla Stock May Be Just Ahead</title>
<pubDate>Thu, 24 Sep 2026 12:00:02 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6ab5c32b87334287b623673671a1ecfb&amp;url=https%3a%2f%2f247wallst.com%2finvesting%2f2026%2f09%2f24%2fprediction-the-biggest-opportunity-for-tesla-stock-may-be-just-ahead%2f&amp;c=1507974822536022855&amp;mkt=en-us</link>
</item>
</channel></rss>"""


def test_a_bing_click_token_minted_a_new_story_every_poll():
    """The same story, re-polled with a fresh Bing tid, must keep its news_id.

    This is what makes `news_store`'s ``ON CONFLICT(news_id)`` upsert update
    the existing row instead of inserting a second one with a new first-seen
    ``recorded_at`` -- see `src/tbot/storage/news_store.py:171-191`.
    """
    first = parse_rss(_POLL_1, "bing_news")
    second = parse_rss(_POLL_2, "bing_news")

    assert len(first) == 1 and len(second) == 1
    assert first[0].news_id == second[0].news_id, (
        "a Bing story re-polled with a new tid token must not mint a new "
        "news_id -- news_store would insert it as a second, freshly 'seen' "
        "story instead of updating the row it already holds"
    )
    # And the id must not simply be pinned to one arbitrary poll's tid --
    # it has to be built from something both polls actually share.
    assert "tid=" not in first[0].news_id


def test_the_bing_news_id_is_not_the_raw_wrapped_link():
    """A guard against a fix that merely freezes the FIRST poll's tid.

    Freezing the raw link from poll 1 would make this pass by accident for
    exactly two fixtures; asserting the id is built from the shared `url=`
    payload instead proves it is the real article identity, not a frozen
    token.
    """
    item = parse_rss(_POLL_1, "bing_news")[0]
    assert "247wallst.com" in item.news_id
    assert "tid=" not in item.news_id


def test_a_bing_story_with_no_guid_still_keys_differently_from_a_different_story():
    """The fix must not collapse every guid-less Bing item onto one id."""
    other = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla (TSLA) Stock: Cybercab Rolls Off the Line With Homemade Batteries</title>
<pubDate>Thu, 24 Sep 2026 12:00:00 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6ab5c3290a844f34a3b6e9e881e8e843&amp;url=https%3a%2f%2fcoincentral.com%2ftesla-tsla-stock-cybercab-rolls-off-the-line-with-homemade-batteries%2f&amp;c=12283090038103347513&amp;mkt=en-us</link>
</item>
</channel></rss>"""
    a = parse_rss(_POLL_1, "bing_news")[0]
    b = parse_rss(other, "bing_news")[0]
    assert a.news_id != b.news_id


# ---------------------------------------------------------------- msn.com
# msn.com is itself listed alongside bing.com in `_REDIRECTOR_HOSTS` (it
# republishes other outlets, so its bare hostname is never a publisher name
# for origin purposes) -- and the first cut of this fix inherited
# `_publisher_link`'s single-level loop guard verbatim: `if _depth: return
# None` bailed on the very first recursive call into the unwrapped msn.com
# URL, before ever checking whether msn.com had anything further to unwrap
# (it doesn't -- msn.com is the real destination, not a second layer of
# wrapping). That reproduced the exact "fresh news_id every poll" defect this
# module exists to close, unpatched, for every Bing story that happens to
# point at msn.com. Measured against the live ledger (read-only copy of
# ~/.trading-bot/tbot.sqlite3, deleted after use), 2026-09-24: 18,527 of
# 76,180 stored `bing_news` rows (24.3%) point to msn.com.
_MSN_POLL_1 = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla Cybertruck Recall Widens After More Reports of Panel Failures</title>
<pubDate>Thu, 24 Sep 2026 12:00:00 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=7cd6d34039955g45b4c7f9992f9f954d&amp;url=https%3a%2f%2fwww.msn.com%2fen-us%2fautos%2fnews%2ftesla-cybertruck-recall-widens%2far-AA1cybrtk&amp;c=1839261933640955871&amp;mkt=en-us</link>
</item>
</channel></rss>"""

_MSN_POLL_2 = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla Cybertruck Recall Widens After More Reports of Panel Failures</title>
<pubDate>Thu, 24 Sep 2026 12:00:02 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=7cd6d34c98066h56c5d8g0aa3g0g065e&amp;url=https%3a%2f%2fwww.msn.com%2fen-us%2fautos%2fnews%2ftesla-cybertruck-recall-widens%2far-AA1cybrtk&amp;c=1839261933640955871&amp;mkt=en-us</link>
</item>
</channel></rss>"""


def test_an_msn_wrapped_bing_story_also_keeps_its_news_id_across_tid_changes():
    """The single-level loop guard must not treat msn.com's own dead end as a
    reason to give up and fall back to the raw, tid-bearing wrapper link.

    Reproduces live: same story, `tid` regenerated between polls, `url=`
    payload pointing at msn.com rather than an outlet's own domain.
    """
    first = parse_rss(_MSN_POLL_1, "bing_news")
    second = parse_rss(_MSN_POLL_2, "bing_news")

    assert len(first) == 1 and len(second) == 1
    assert first[0].news_id == second[0].news_id, (
        "a Bing story that wraps an msn.com URL must not mint a new news_id "
        "on every poll just because msn.com is also a listed redirector host"
    )
    assert "tid=" not in first[0].news_id
    assert "msn.com" in first[0].news_id


def test_msn_still_does_not_corroborate_as_an_origin():
    """Unwrapping through to msn.com must not turn it into a publisher name.

    msn.com republishes other outlets' work same as bing.com does, so
    resolving the story's identity through it must not make `origin_domain`
    report "msn.com" -- that would let an aggregator corroborate on its own
    hostname again, the exact EC-93 inflation `origin_from_url` exists to
    stop (see `tests/test_fetch.py::test_an_aggregator_was_its_own_origin`).
    """
    item = parse_rss(_MSN_POLL_1, "bing_news")[0]
    assert item.origin_domain is None, (
        "msn.com is a redirector host, not a publisher -- its own address "
        "being usable as a stable id must not make it a usable origin"
    )


# ------------------------------------------------------- <guid> regression
# The Sept 24 fix assumed bing_news never emits a <guid> ("0 of 12 items on
# either poll carried a <guid> element" above). Confirmed live against the
# running store, 2026-11-09: it now does, at least some of the time, and
# that <guid> is just the wrapped `link` restated verbatim -- tid and all --
# so it is exactly as volatile as the link it echoes. 19,005 bing_news rows
# recorded since the Sept 24 fix collapse to only 1,047 distinct titles
# (18.2 rows per real story, not the ~1 the fix intended), and the live
# `news_id` values recorded for one high-frequency story carried a different
# `tid` on every single poll -- the exact defect this file exists to close,
# reopened by a `<guid>` the fix never anticipated.
_GUID_POLL_1 = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>I Speculated That Stanley Druckenmiller's Tesla Buy Was About FSD</title>
<pubDate>Thu, 24 Sep 2026 00:00:05 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6ab4680381bf4d7ea4d059c143c7d584&amp;url=https%3a%2f%2fwww.msn.com%2fen-us%2ftechnology%2ftech-companies%2fi-speculated%2far-AA2cPDBN&amp;c=3558608543272604401&amp;mkt=en-us</link>
<guid>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6ab4680381bf4d7ea4d059c143c7d584&amp;url=https%3a%2f%2fwww.msn.com%2fen-us%2ftechnology%2ftech-companies%2fi-speculated%2far-AA2cPDBN&amp;c=3558608543272604401&amp;mkt=en-us</guid>
</item>
</channel></rss>"""

_GUID_POLL_2 = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>I Speculated That Stanley Druckenmiller's Tesla Buy Was About FSD</title>
<pubDate>Thu, 24 Sep 2026 00:01:05 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6ab4683fbf344c6fb8c021531a297650&amp;url=https%3a%2f%2fwww.msn.com%2fen-us%2ftechnology%2ftech-companies%2fi-speculated%2far-AA2cPDBN&amp;c=3558608543272604401&amp;mkt=en-us</link>
<guid>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6ab4683fbf344c6fb8c021531a297650&amp;url=https%3a%2f%2fwww.msn.com%2fen-us%2ftechnology%2ftech-companies%2fi-speculated%2far-AA2cPDBN&amp;c=3558608543272604401&amp;mkt=en-us</guid>
</item>
</channel></rss>"""


def test_a_bing_guid_that_just_echoes_the_wrapped_link_still_keeps_its_news_id():
    """A <guid> this volatile must not win over the stable unwrapped link.

    Reproduces live, 2026-11-09: bing_news now emits a <guid> at least some
    of the time, and it is the wrapped link restated verbatim, tid included
    -- so trusting <guid> first (the Sept 24 fix's own assumption, written
    when bing_news emitted none at all) silently reopens the exact defect
    this file exists to close.
    """
    first = parse_rss(_GUID_POLL_1, "bing_news")
    second = parse_rss(_GUID_POLL_2, "bing_news")

    assert len(first) == 1 and len(second) == 1
    assert first[0].news_id == second[0].news_id, (
        "a <guid> that merely echoes the tid-bearing wrapped link must not "
        "be trusted over the stable identity _stable_link_id resolves -- "
        "news_store would insert a second, freshly 'seen' row instead of "
        "updating the one it already holds"
    )
    assert "tid=" not in first[0].news_id
    assert "msn.com" in first[0].news_id


def test_a_genuine_guid_on_a_non_redirector_link_still_wins():
    """The fix must not simply ignore <guid> everywhere -- only where the
    link resolves through a known redirector and is unstable BECAUSE of it.
    """
    body = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Some Outlet's Own Story</title>
<pubDate>Thu, 24 Sep 2026 12:00:00 GMT</pubDate>
<link>https://example.com/story-page</link>
<guid>https://example.com/permalink/12345</guid>
</item>
</channel></rss>"""
    item = parse_rss(body, "bing_news")[0]
    assert item.news_id.endswith("12345"), (
        "a <guid> on a link this process does not recognise as a redirector "
        "wrapper is still the best available identity and must still win"
    )


def test_a_redirector_wrapping_itself_is_still_a_loop_not_an_identity():
    """The fix from single-level depth to a seen-hosts set must still catch
    an actual loop: a redirector's `url=` param pointing at another link on
    the SAME redirector host, which is not a real destination either.
    """
    from urllib.parse import quote

    from tbot.data.news import _publisher_link

    inner = "http://www.bing.com/news/apiclick.aspx?tid=bbb&url=" + quote(
        "https://example.com/story", safe="")
    looped = "http://www.bing.com/news/apiclick.aspx?tid=aaa&url=" + quote(inner, safe="")
    assert _publisher_link(looped) is None, (
        "bing.com wrapping another bing.com wrapper is a loop, not a chain "
        "of two real unwraps -- the seen-hosts guard must still catch it"
    )
