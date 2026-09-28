"""Concrete sources: RSS feeds, SEC filings, StockTwits, and the option chain.

Each source declares its own reliability prior, expected cadence and parser. The
registry pattern is taken from TradingAgents (`analyst_execution.py:20-53`):
adding a feed is a table row, not new wiring.

None of these needs an API key.

That last sentence used to end "The two that do, Reddit and FRED, are declared
here but disabled until credentials arrive, so their absence is visible in the
health panel rather than silently missing." **Neither was declared here.**
There is no Reddit spec and no FRED spec in `NEWS_SOURCES`, so nothing was
visible in the health panel and the docstring described a design rather than
the file under it. FRED was simultaneously carrying tier-one status in
`data.news.TIER1`, which is how a source with no fetcher came to be advertised
to the operator as the strongest evidence this bot can receive. Both are gone.
"""

from __future__ import annotations

import concurrent.futures as cf
import dataclasses
import datetime as dt
import email.utils
import json
import logging
import os
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from tbot.data.chain import ChainSnapshot, parse_cboe
from tbot.data.chain_router import SourceNotDue
from tbot.data.fetch import (
    _MAX_BLOCKING_WAIT_S,
    _NOT_DUE,
    _OVER_CAP,
    SEC_USER_AGENT,
    Fetcher,
    FetchResult,
)
from tbot.data.news import (
    NewsItem,
    TimestampKind,
    TimestampPrecision,
    _publisher_link,
    ir_tesla_allowed,
    origin_from_url,
)
from tbot.market_calendar import ET as EASTERN

log = logging.getLogger(__name__)


class UnreadableBody(ValueError):
    """This body is an error page wearing a success envelope. Not an answer.

    Distinct from "the source published nothing", which is an ordinary empty
    list. A parser raises this when the payload is structurally a success and
    is known -- measured, not assumed -- to be what that API sends when the
    request was rejected. Returning ``[]`` for one of those is the "missing
    data became invented data" failure in its quietest form: a confident *zero*
    where the truthful answer is *this cannot be read*.

    `_poll_one` catches it and records it exactly as it records any body that
    carried no readable records, so through the news stage this is a health
    fact rather than an exception. A caller outside the stage -- a backfill
    script, a fixture replay, a cached body -- gets the raise, which is the
    point of it.
    """

__all__ = [
    "CHAIN_SOURCES",
    "DEFAULT_NEWS_MAX_CONCURRENCY",
    "DEFAULT_NEWS_STAGE_DEADLINE_S",
    "HALT_SYMBOLS",
    "IR_TESLA_HOST",
    "IR_TESLA_RELEASE_PATH",
    "IR_TESLA_USER_AGENT",
    "NEWS_SOURCES",
    "NHTSA_VEHICLES",
    "SEC_FORMS",
    "YAHOO_ALLOWED",
    "NewsPoller",
    "SourceSpec",
    "close_news_pool",
    "fetch_chain",
    "fetch_news",
    "parse_ir_tesla",
    "parse_nasdaq_halts",
    "parse_nhtsa_recalls",
    "parse_rss",
    "parse_sec_submissions",
    "parse_stocktwits",
    "records_in_feed",
    "sec_news_id",
]


NAIVE_STAMPS_ARE_UTC: frozenset[str] = frozenset({"investing_com"})
"""Feeds whose zone-less timestamps have been MEASURED to be UTC.

A naive timestamp is an error, not a default-to-UTC, and `_parse_rfc822` used
to make it one for every feed. Refusing them all is not the fix either:
``investing_com`` writes every pubDate with no zone -- 10 of 10 on 2026-09-23,
e.g. ``'2026-09-23 10:48:49'`` -- and refusing them would strip the time from
all 745 of its rows, drop them out of clustering and walk a working feed to
DEGRADED through the empty-body path.

So the zone is declared per feed, and only on evidence. For investing_com:
that item's own article page carries ``"datePublished":
"2026-09-23T10:48:49.000+00:00"``, the same wall time with an explicit UTC
offset (one item, 2026-09-23; the other 15 enabled feeds reachable at a 120 s
floor all wrote an explicit zone on every item the same morning --
``cleantechnica``, behind a 600 s crawl delay, was not asked and is NOT
verified; NHTSA's dates have their own reader). A feed not in
this set that writes a zone-less stamp gets ``None``, which is honest and
visible: its items carry no time and its health reads the empty body.
"""


def _parse_rfc822(value: str, *, naive_is_utc: bool = False) -> dt.datetime | None:
    """RSS dates arrive with mixed offsets: -0400, GMT, -0700, sometimes ISO.

    ``None`` for anything that cannot be placed in time, and that now includes
    a stamp with no zone. ``parsed.replace(tzinfo=UTC)`` used to run on every
    naive result -- a bare RFC-822 date, an ISO string with no offset, a named
    zone the standard library does not know such as ``CEST`` -- which is the
    guess CLAUDE.md section 1 forbids: an Eastern pubDate without its offset
    read four hours early. ``naive_is_utc`` is for a caller that has MEASURED
    the source's zone; see `NAIVE_STAMPS_ARE_UTC`.

    ``-0000`` is not a guess. RFC 5322 section 3.3 (read 2026-09-23): "Though
    "-0000" also indicates Universal Time, it is used to indicate that the time
    was generated on a system that may be in a local time zone other than
    Universal Time". The standard library returns it naive to carry that
    nuance; the instant is UTC.

    Never raises on a malformed record: one bad stamp used to take every good
    item in the same body with it -- ``OverflowError`` from ``astimezone`` for a
    stamp at the end of time, ``AttributeError`` for a value that is not text.
    """
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        if not (naive_is_utc or value.strip().endswith("-0000")):
            return None
        parsed = parsed.replace(tzinfo=dt.UTC)
    try:
        return parsed.astimezone(dt.UTC)
    except (OverflowError, ValueError):
        return None


_ATOM = "{http://www.w3.org/2005/Atom}"


def _yahoo_allowed() -> bool:
    """Whether the operator has accepted the Yahoo terms risk.

    Yahoo's API and feed hosts both publish "User-agent: * / Disallow: /",
    verified 2026-09-04, so every Yahoo source is off unless explicitly turned
    on. This is the same treatment Cboe received: the code states the position,
    and the decision stays with the operator rather than being made silently in
    a source list.

    Turning it off has real consequences worth knowing before flipping it back:
    Yahoo is currently the only source of five-minute bars, so MACD, RSI, the
    regime read and the realised-volatility baseline all go quiet without it.
    """
    import os

    return os.environ.get("TBOT_ALLOW_YAHOO", "").strip().lower() in ("1", "true", "yes")


def _nasdaq_allowed() -> bool:
    """Whether the operator has accepted the Nasdaq terms risk for the chain.

    The one definition lives in :func:`tbot.data.nasdaq_chain.nasdaq_allowed`;
    this forwards to it so the source list and the client can never disagree
    about whether the host may be called.
    """
    from tbot.data.nasdaq_chain import nasdaq_allowed

    return nasdaq_allowed()


YAHOO_ALLOWED: bool = _yahoo_allowed()
"""The one Yahoo decision, frozen at import.

Three specs below (the two Yahoo news feeds and the Yahoo option chain) used
to each call `_yahoo_allowed()` on their own. All three read the same
environment variable at the same import, so they could never disagree in
practice, but nothing enforced that: an edit to any one call site, or a
caller elsewhere reading the environment on its own terms (`app.py`'s
`bars_allowed` does today), could quietly put the news feeds and the chain on
different answers to what is meant to be a single operator decision. Every
Yahoo-gated spec below reads this constant instead of asking the question
again, and so does any other reader of the same decision.

This is a pure refactor: the value is identical to calling
`_yahoo_allowed()` at each of the three sites, because nothing changes the
environment mid-import.
"""


def _ir_tesla_allowed() -> bool:
    """Whether the operator has accepted that Tesla's terms could not be read.

    **robots.txt is clean and the terms are unread, which are two different
    findings.** ``ir.tesla.com/robots.txt`` answers 200 with 2,129 bytes of
    stock Drupal, ``/rss.xml`` is not among the disallowed paths and there is
    no ``Crawl-delay`` (re-verified 2026-09-21). That is the repo's stated bar
    for adding a source and this source clears it.

    What could not be cleared is the other half. ``ir.tesla.com`` publishes no
    terms of its own, and the only legal link anywhere in its own page chrome
    is ``https://www.tesla.com/about/legal``. Every route to a terms document
    was tried on 2026-09-21 and every one failed::

        https://www.tesla.com/about/legal    403  Akamai, three user agents
        https://www.tesla.com/robots.txt     403  Akamai -- the file itself
        https://ir.tesla.com                 403  Akamai
        https://ir.tesla.com/terms-of-use    404
        https://ir.tesla.com/legal           404
        https://ir.tesla.com/privacy         404
        archived copy of /legal/terms             a bot challenge, not terms

    The archive route is worth spelling out: the Internet Archive holds a 2025
    capture of ``https://www.tesla.com/legal/terms``, and what it captured is
    the Akamai challenge script, not the document. There is no copy to read.

    So nobody has read what this feed is served under. That is not the same as
    a prohibition and it is not the same as permission, and the repo rule is
    explicit about which way an unknown falls: a source that is not clearly
    permitted ships **off**, with the reason in the code, and the operator --
    who can open a browser and read the page this bot cannot -- decides.

    ``TBOT_ALLOW_IR_TESLA=true`` turns it on. What that costs and buys is
    small and is stated on the spec: about 20 items a year, 3 of 5 inside
    regular trading hours, every date announced weeks ahead.

    **What is NOT the reason for this switch:** the 403 that forced
    `IR_TESLA_USER_AGENT` is not an anti-automation control. Measured on
    ``/rss.xml``, 2026-09-21::

        curl/8.7.1                                       200
        python-requests/2.32.3                           200
        TSLA-PaperBot/0.1 (research; aiteam@wybe.ai)     200
        ...(research; +https://example.com/x/y)          200
        ...(research; +https://github.com/x/y)           403
        ...(research; +https://gitlab.com/x/y)           403
        Googlebot/2.1 (+http://www.google.com/bot.html)  403

    The two most obviously automated strings on the internet are served the
    feed in full. What is refused is a user agent naming particular domains,
    Google's own crawler included. An edge that meant to stop automation would
    stop ``curl`` first.

    **The switch moves two things, which is why it lives in one place.** The
    read is `data.news.ir_tesla_allowed`, and `data.news.TIER1` reads it too:
    a source that is off is not a source that could resolve a story, and
    `/api/blockers` shows `TIER1` to the operator by name. Leaving the
    tier-one grant standing over a spec with `enabled=False` would have put
    `ir_tesla` back in the company of `fred` -- a name advertised as evidence
    that nothing was ever going to fetch.
    """
    return ir_tesla_allowed()


def _xml_root(body: bytes) -> ET.Element | None:
    """The parsed document, or ``None`` for a body that cannot be read as XML.

    ``ET.ParseError`` is not the only way that happens, and catching only it
    let the others out of every XML parser here. A declared encoding expat
    cannot decode -- gb2312, shift_jis, utf-32 -- raises ``ValueError("multi-byte
    encodings are not supported")``, and one Python has never heard of raises
    ``LookupError``. Both are a body with no readable records, which is the
    answer every caller already gives a body that is not XML.
    """
    try:
        return ET.fromstring(body)
    except (ET.ParseError, ValueError, LookupError):
        return None


def _stable_link_id(link: str | None) -> str | None:
    """The article's real URL behind an aggregator redirector, or ``None``.

    **bing_news emits no ``<guid>`` at all** -- confirmed live 2026-09-24, two
    polls two seconds apart, 12 of 12 items on each with no ``<guid>`` element
    -- so `parse_rss`'s fallback ``node.findtext("guid") or link or title`` fell
    straight through to ``link``. Bing wraps every link in
    ``apiclick.aspx?...&tid=<hex>&url=<real>``, and the ``tid`` is a fresh hex
    token on every single request: the same story, same two polls above, carried
    ``tid=6ab5c3290a844f34a3b6e9e881e8e843`` and then
    ``tid=6ab5c32b87334287b623673671a1ecfb``. `news_id` was built as
    ``f"{source}:{guid}"`` straight from that wrapped link, so a story already
    on disk minted a brand-new `news_id` on every poll. ``news_store`` upserts
    ``ON CONFLICT(news_id)``, so a new key is not a rewrite of the existing row,
    it is a fresh INSERT with a new first-seen ``recorded_at`` -- a story that
    broke yesterday looked freshly published on every cycle it was re-fetched.

    The story's real URL sits in the wrapper's own ``url`` query parameter and
    -- measured on the same two live polls -- does NOT change between requests.
    `_publisher_link` (`tbot.data.news`) already extracts exactly that value to
    compute `origin_domain`, so this reuses that one unwrapping rather than a
    second copy of the redirector table: the two can never disagree about which
    links are wrappers. For a link that is not a recognised redirector,
    `_publisher_link` hands back the same link it was given, so the rebuilt
    string is functionally the same identity as `link` and nothing changes for
    a feed whose `<link>` is already the real article page.

    A quarter of stored `bing_news` rows (measured against the live ledger,
    2026-09-24: 18,527 of 76,180, 24.3%) wrap an msn.com story rather than an
    outlet's own site. msn.com is itself listed as a redirector host in
    `_publisher_link` (it republishes other outlets, so its bare hostname is
    not a publisher name for `origin_domain`'s purposes) -- but it is still a
    real, stable destination URL with nothing further to unwrap, and
    `_publisher_link` hands that back rather than ``None`` once it has
    already unwrapped one layer to get there. This id is never used as an
    origin, only as an identity, so it uses that address.

    ``None`` for a link that is missing or cannot be parsed at all, so the
    existing ``link or title`` fallback still applies -- this never invents an
    identity, it only stabilises one that already exists.
    """
    resolved = _publisher_link(link)
    if resolved is None:
        return None
    _, parts = resolved
    return urlunsplit(parts)


def parse_rss(body: bytes, source: str) -> list[NewsItem]:
    """Parse RSS or Atom into news items.

    Zero items back from a 200 **is** a failure for every feed that reaches
    this function, and `_poll_one` records it as one. It did not used to be:
    this docstring said "a feed that parses to zero items is not an error here,
    it is reported as such and the health layer decides", and the health layer
    then decided it was healthy, because nothing downstream ever looked at the
    count. An RSS body carries a publisher's whole recent window, so a feed
    with no items in it is truncated, throttled or an error page -- not quiet.

    A source whose *filter* legitimately empties a good body is the exception,
    and it declares `SourceSpec.records_in` rather than being exempted here.

    The originating publisher comes from the ``<source>`` element where a feed
    emits one and otherwise from the article link, because **no feed emits
    one**: probed 2026-09-09 across every reachable feed in `NEWS_SOURCES`, 0 of
    351 items carried a ``<source>``. Reading only that element meant every
    origin key in the live system was a feed name, so one article delivered by
    two feeds counted as two independent confirmations.
    """
    root = _xml_root(body)
    if root is None:
        return []

    naive_is_utc = source in NAIVE_STAMPS_ARE_UTC
    items: list[NewsItem] = []
    for node in root.findall(".//item"):
        title = (node.findtext("title") or "").strip()
        if not title:
            continue
        published = _parse_rfc822(node.findtext("pubDate") or "",
                                  naive_is_utc=naive_is_utc)
        link = node.findtext("link")
        # `_stable_link_id` unwraps a redirector-wrapped link (bing_news's
        # apiclick.aspx carries a per-request `tid` token) to the real article
        # URL underneath, which does not change between polls. See its
        # docstring and `tests/test_a_bing_click_token_minted_a_new_story_every_poll.py`.
        guid = node.findtext("guid") or _stable_link_id(link) or link or title
        src_node = node.find("source")
        # A feed that states who wrote the story is better evidence than the
        # domain it happens to link to, so it still wins where it exists.
        origin = (src_node.text.strip()
                  if src_node is not None and src_node.text
                  else origin_from_url(link))
        items.append(
            NewsItem(
                news_id=f"{source}:{guid}",
                source=source,
                title=title,
                published_ts=published,
                origin_domain=origin,
                url=link,
            )
        )

    for node in root.findall(f".//{_ATOM}entry"):
        title = (node.findtext(f"{_ATOM}title") or "").strip()
        if not title:
            continue
        published = _parse_rfc822(
            node.findtext(f"{_ATOM}updated") or node.findtext(f"{_ATOM}published") or "",
            naive_is_utc=naive_is_utc,
        )
        link_node = node.find(f"{_ATOM}link")
        link = link_node.get("href") if link_node is not None else None
        ident = node.findtext(f"{_ATOM}id") or link or title
        items.append(
            NewsItem(
                news_id=f"{source}:{ident}",
                source=source,
                title=title,
                published_ts=published,
                origin_domain=origin_from_url(link),
                url=link,
                ts_kind=TimestampKind.ACCEPTED if source == "sec_edgar"
                else TimestampKind.PUBLISHED,
            )
        )
    return items


def parse_stocktwits(body: bytes, source: str = "stocktwits") -> list[NewsItem]:
    """StockTwits messages. Sentiment only; capped so it can never trade alone."""
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        return []
    items = []
    keyless = 0
    for msg in payload.get("messages", []):
        created = msg.get("created_at")
        ts = _parse_rfc822(created) if created else None
        body_text = (msg.get("body") or "").strip()
        if not body_text:
            continue
        ident = msg.get("id")
        if ident is None or not str(ident).strip():
            # No id, no natural key. ``f"{source}:{msg.get('id')}"`` spelled a
            # missing id as the text "None", so every id-less message in a body
            # shared one key: `_one_row_per_story` kept the first and the
            # store's upsert rewrote one row with each in turn. Inventing a key
            # from the text would be inventing data; the message is skipped.
            # Latent: 30 of 30 live messages carried an integer id on
            # 2026-09-23, and no stored row ends in ":None".
            keyless += 1
            continue
        items.append(
            NewsItem(
                news_id=f"{source}:{ident}",
                source=source,
                title=body_text[:200],
                published_ts=ts,
                origin_domain="stocktwits.com",
                ts_precision=TimestampPrecision.SECOND,
            )
        )
    if keyless:
        log.warning("%s: %d message(s) carried no id and were skipped; a "
                    "message without an id has no natural key", source, keyless)
    return items


def records_in_feed(body: bytes) -> int:
    """How many records an RSS or Atom body carried, before any filter of ours.

    The health layer needs this separately from the parser's output, because
    the two answer different questions. "Zero items came back" can mean the
    body was truncated, throttled or an error page -- which is a fact about the
    source -- or it can mean the body was perfect and nothing in it was ours,
    which is a fact about the day. `parse_nasdaq_halts` keeps only TSLA out of
    a market-wide feed, so it returns nothing almost every time it is called
    and the feed is working perfectly.

    Returns 0 for a body that will not parse at all, which is the reading the
    health layer wants: a 200 carrying no readable records is a failure.
    """
    root = _xml_root(body)
    if root is None:
        return 0
    return len(root.findall(".//item")) + len(root.findall(f".//{_ATOM}entry"))


def _newest_in_feed(body: bytes, source: str,
                    horizon: dt.datetime) -> dt.datetime | None:
    """The newest record an RSS or Atom body carried, before any filter of ours.

    The content-time companion to `records_in_feed`, for the same feeds and the
    same reason. A feed that filters hard is judged on its BODY for failure, and
    it has to be judged on its body for use too: `_poll_one` used to hand
    `record_content` the newest item that survived the filter, which is
    ``None`` on every poll Tesla is not halted, and `Fetcher.record_content`
    reads ``None`` as an unusable answer. Measured live from ``/api/health``:
    ``nasdaq_halts`` at ``consecutive_unusable`` 458 and "no content has been
    read from this source yet", about a feed read 458 times.

    For the halt feed this is a day-precision reading -- each item's pubDate is
    midnight Eastern on its halt date -- and it is only ever the feed's content
    time, never an item's. Both feeds that use it are ``sparse``, so content age
    does not decide their status; what it decides is whether a good body counts
    as usable, and what the page says about the feed.

    A stamp past ``horizon`` is not the newest content, it is an unknown time;
    see `_refuse_future_stamps`.
    """
    return max((i.published_ts for i in parse_rss(body, source)
                if i.published_ts is not None and i.published_ts <= horizon),
               default=None)


# --------------------------------------------------------------- SEC filings
SEC_FORMS: dict[str, str] = {
    "8-K": "current report",
    "10-Q": "quarterly report",
    "10-K": "annual report",
    "10-K/A": "annual report (amended)",
}
"""The forms this bot treats as Tesla's own market-moving filings.

**An allowlist, not a widening, and the difference is the whole point.** 91
filings landed under Tesla's CIK in the 365 days to 2026-09-20 (measured from
data.sec.gov, not recalled), and Tesla-the-registrant filed about half of them:

    DEFA14A         31   proxy soliciting material, the registrant's, but
                         boilerplate around one annual meeting
    4               17   individual insiders' ownership reports
    PX14A6G         11   THIRD PARTY activist solicitations -- not Tesla's
    144             10   individual insiders' proposed sales
    8-K              9   <- the registrant's own current reports
    SCHEDULE 13G/A    4  institutional holders -- not Tesla's
    10-Q              3  <-
    S-8               2
    SD, 10-K, 10-K/A, SCHEDULE 13G  1 each

Everything in `sec_edgar` inherits reliability 1.00 **and** corroboration 1.00,
because the source is tier one. Handing that to a hedge fund's 13G or an
activist's PX14A6G because it shares a CIK is reliability laundering: the
score would say "the registrant said this" about a document the registrant did
not write. The four forms above are the ones Tesla itself files to say
something new about its business -- about 14 a year against the 9 the previous
`type=8-K` feed saw.

Keys are matched exactly against the API's `form` field, which is where the
"/A" amendments live too.
"""

SEC_RECENT_FILINGS = 40
"""How many of the newest filings to carry forward, by acceptance time.

The feed this replaced asked for ``count=40`` and got the last 40 8-Ks, so 40
keeps the item volume a like-for-like swap and the only change is *which*
forms. The submissions payload holds 1,003 filings back to 2018, of which 165
are in `SEC_FORMS`, and carrying all of them costs 216 ms of clustering a cycle
(measured on the live 700-item corpus: 1,008 ms to 1,224 ms) and writes 164
single-item archive clusters that can never score anything -- every one of them
decays to ``D < 0.001`` inside a day.

**A count, not a date window, and that choice is load-bearing.** A "last 90
days" rule returns nothing during a normal quiet spell -- Tesla's p90 gap
between these forms is 63.5 days and the longest measured is 73.9 -- and an
empty parse is now a health failure, so a date window would walk a working
tier-one source to DEAD on the calendar. A count always returns
``min(40, what exists)``.
"""

# Item headings as they appear in Tesla's own 8-K documents on
# sec.gov/Archives/edgar/data -- read out of the filings themselves on
# 2026-09-20 rather than recalled, because a recalled reference table has
# already been wrong twice in this repository. That check earned its keep on
# the first pass: 2.03 ends "Off-Balance Sheet Agreement of a Registrant", not
# "Arrangement", which is what memory supplied.
#
# Tesla has used 13 item codes in 8.2 years and two of them -- 3.02 and 5.08 --
# could not be read back from a filing, so they are **absent rather than
# guessed**. An unmapped code renders as its bare number, which is honest and
# still unambiguous to an operator.
_SEC_8K_ITEMS: dict[str, str] = {
    "1.01": "Entry into a Material Definitive Agreement",
    "1.02": "Termination of a Material Definitive Agreement",
    "2.02": "Results of Operations and Financial Condition",
    "2.03": ("Creation of a Direct Financial Obligation or an Obligation "
             "under an Off-Balance Sheet Agreement of a Registrant"),
    "3.03": "Material Modification to Rights of Security Holders",
    "5.02": ("Departure of Directors or Certain Officers; Election of "
             "Directors; Appointment of Certain Officers; Compensatory "
             "Arrangements of Certain Officers"),
    "5.03": ("Amendments to Articles of Incorporation or Bylaws; Change in "
             "Fiscal Year"),
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}


def sec_news_id(source: str, accession: str) -> str:
    """The `news_item` key for one filing -- the one the store already holds.

    **The port from the Atom feed to data.sec.gov silently changed this, and
    changing it duplicates the whole archive on the first run.** `news_id` is
    `news_item`'s TEXT PRIMARY KEY and `record_cycle` upserts
    `ON CONFLICT(news_id)`, so a new key does not update the old row -- it adds
    a second one beside it, for every filing, for ever, and no test that
    compares the new code against itself can see it. Two `run_once` cycles
    landing 495 rows rather than 990 proves the code is idempotent against
    *itself*; it says nothing about the 40 rows written before the port.

    Read out of the live store read-only on 2026-09-20: 40 `sec_edgar` rows,
    **40 of 40** of the form

        sec_edgar:urn:tag:sec.gov,2008:accession-number=0001628280-26-049213

    and all 40 referenced by a `news_cluster_member` row. The accession inside
    that string is byte-identical to `accessionNumber` in the JSON this parser
    now reads -- verified live the same day against
    `data.sec.gov/submissions/CIK0001318605.json`, which returns that filing as
    `'0001628280-26-049213'` -- so the key can be rebuilt exactly without the
    feed it came from.

    The `urn:tag:` wrapper is the Atom feed's own `<id>`, and it is kept
    deliberately rather than cleaned up. The alternative is a migration that
    rewrites a primary key with a foreign key pointing at it, and
    `storage/db.py` is being changed by another block in the same round, which
    already holds `SCHEMA_VERSION = 7`. Two writers on one migration chain is a
    worse bug than a verbose key. **The accession number is still the natural
    key**; this function is only the spelling of it that the disk already
    agrees with.
    """
    return f"{source}:urn:tag:sec.gov,2008:accession-number={accession}"


def _sec_items_phrase(items: str) -> str:
    """The 8-K's item codes, named where this repo has verified the name.

    A value that is not text is no phrase at all. It used to reach ``.split``
    and raise, and one filing's malformed ``items`` then discarded every other
    filing in the body -- measured: ``[2.02, "2.02"]`` raised where
    ``["2.02", "2.02"]`` parsed two 8-Ks.
    """
    if not isinstance(items, str):
        return ""
    codes = [c.strip() for c in items.split(",") if c.strip()]
    if not codes:
        return ""
    return "; ".join(_SEC_8K_ITEMS.get(c, f"Item {c}") for c in codes)


def parse_sec_submissions(body: bytes, source: str = "sec_edgar") -> list[NewsItem]:
    """Tesla's filing history from data.sec.gov, the path robots.txt permits.

    **This replaced a standing terms-of-service violation.** The feed before it
    was ``sec.gov/cgi-bin/browse-edgar?...&output=atom`` and
    ``sec.gov/robots.txt`` line 85 is ``Disallow: /cgi-bin`` (verified
    2026-09-20). The one source carrying tier-one status was the one being
    fetched from a disallowed path. ``data.sec.gov`` serves no robots.txt at
    all (404, verified the same day), and the same file explicitly carries
    ``Allow: /Archives/edgar/data``, which is where the URLs assembled below
    point.

    **It is not a URL swap, and treating it as one would have been silent.**
    ``parse_rss`` is ``ET.fromstring`` over RSS or Atom; this endpoint is
    columnar JSON, so the old parser returns zero items from it and the only
    working tier-one feed would have gone quiet while every health check stayed
    green. Four things have to be built rather than renamed: a JSON reader, a
    synthesised title (the payload has no title field of any kind), a URL
    assembled from ``accessionNumber`` and ``primaryDocument``, and a published
    timestamp taken from ``acceptanceDateTime``.

    Measured live 2026-09-20: HTTP 200, 162,409 bytes (27,429 gzipped), 0.21 to
    0.34 seconds over ten consecutive requests, 1,003 filings in ``recent``,
    every one of them carrying an ``acceptanceDateTime`` ending in ``Z``.

    The timestamp is the **acceptance** instant, not the filing date, which is
    why it is stamped ``TimestampKind.ACCEPTED``. The two differ: a filing
    accepted at 20:35 Eastern carries the next calendar day in some renderings
    and the market cares about the instant. It is compared against the Atom
    feed this replaces and agrees exactly -- accession 0001628280-26-049213 is
    ``2026-07-22T20:35:52Z`` in both -- so the 40 rows already in the store and
    the rows this writes are on the same clock.

    **And on the same key.** Agreeing on the clock is not agreeing on the row.
    The first version of this parser wrote ``sec_edgar:{accession}`` where the
    store holds ``sec_edgar:urn:tag:sec.gov,2008:accession-number={accession}``,
    which would have added a second copy of all 40 filings on the first cycle
    and gone on adding one per new filing for ever. See ``sec_news_id``.

    Only `SEC_FORMS` survives. See that table for why the rest must not.
    """
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, dict):
        return []
    recent = (payload.get("filings") or {}).get("recent") or {}
    accessions = recent.get("accessionNumber") or []
    if not isinstance(accessions, list):
        return []

    cik_raw = str(payload.get("cik") or "").strip()
    try:
        cik = int(cik_raw)
    except ValueError:
        cik = None
    entity = str(payload.get("name") or "").strip() or "the registrant"
    ticker = (payload.get("tickers") or [None])[0]

    def column(key: str) -> list:
        col = recent.get(key)
        return col if isinstance(col, list) else []

    forms = column("form")
    accepted = column("acceptanceDateTime")
    documents = column("primaryDocument")
    item_codes = column("items")

    items: list[NewsItem] = []
    for i, accession in enumerate(accessions):
        form = forms[i] if i < len(forms) else ""
        # Checked for type before membership: a list in the column is
        # unhashable, and the TypeError took every other filing with it.
        if not isinstance(form, str) or form not in SEC_FORMS:
            continue
        stamp = accepted[i] if i < len(accepted) else ""
        published = _parse_rfc822(stamp) if stamp else None
        if published is None:
            # A filing we cannot place in time cannot be scored for recency,
            # and recency multiplies into confidence. Dropping it is the
            # conservative answer; inventing "now" for it would make every
            # archive filing look like it had just been filed.
            log.warning("sec: %s %s has no readable acceptanceDateTime (%r)",
                        form, accession, stamp)
            continue

        document = documents[i] if i < len(documents) else ""
        url = None
        if cik is not None and document:
            url = (f"https://www.sec.gov/Archives/edgar/data/{cik}/"
                   f"{str(accession).replace('-', '')}/{document}")

        phrase = _sec_items_phrase(item_codes[i] if i < len(item_codes) else "")
        symbol = f" ({ticker})" if ticker else ""
        title = f"{form} - {entity}{symbol} - {SEC_FORMS[form]}"
        if phrase:
            title = f"{title}: {phrase}"

        items.append(
            NewsItem(
                # The accession number is the SEC's own natural key for a
                # filing, so a restart or a retry writes the same row rather
                # than a second copy of the same 8-K -- and `sec_news_id`
                # spells it the way the 40 rows already on disk spell it, which
                # is the half of that sentence this port nearly broke.
                news_id=sec_news_id(source, accession),
                source=source,
                title=title,
                published_ts=published,
                ts_kind=TimestampKind.ACCEPTED,
                ts_precision=TimestampPrecision.SECOND,
                origin_domain="sec.gov",
                url=url,
            )
        )
    # Newest first, then bounded. Sorted explicitly rather than trusting the
    # payload's order: `recent` is ordered by filing DATE and acceptance is the
    # instant the market cares about, and the two disagree either side of a
    # midnight.
    items.sort(key=lambda i: i.published_ts, reverse=True)
    return items[:SEC_RECENT_FILINGS]


# ------------------------------------------------------------------ halts
HALT_SYMBOLS = frozenset({"TSLA"})
"""Which symbols in the market-wide halt feed are this bot's business.

TSLA is Nasdaq-listed -- ``data.sec.gov`` reports ``exchanges: ['Nasdaq']`` --
so a halt in it appears in this feed. Nothing else in the feed does: the 13
items on 2026-09-20 were microcaps under T12 suspensions going back to 2019.
"""

# Nasdaq's own reason codes, read from nasdaqtrader.com/Trader.aspx?id=
# TradeHaltCodes on 2026-09-20 rather than recalled. Only the codes that can
# apply to an ordinary listed equity are here; an unmapped code renders as its
# bare value rather than as a guess.
_HALT_REASONS: dict[str, str] = {
    "T1": "news pending",
    "T2": "news released",
    "T5": "single stock trading pause, 10% move in five minutes",
    "T6": "extraordinary market activity",
    "T8": "ETF halt",
    "T12": "additional information requested by Nasdaq",
    "H4": "non-compliance with listing requirements",
    "H9": "not current in required filings",
    "H10": "SEC trading suspension",
    "H11": "regulatory concern",
    "O1": "operations halt",
    "M1": "corporate action",
    "M2": "quotation not available",
    "LUDP": "volatility trading pause",
    "LUDS": "volatility trading pause, straddle condition",
    "MWC1": "market-wide circuit breaker, level 1",
    "MWC2": "market-wide circuit breaker, level 2",
    "MWC3": "market-wide circuit breaker, level 3",
    "MWC0": "market-wide circuit breaker carried over from the previous day",
}

_NDAQ = "{http://www.nasdaqtrader.com/}"

# How far a halt instant may sit in the future before it is refused. A halt
# cannot be published before it happens, so the only thing above zero this
# buys is clock skew between this machine and Nasdaq's.
_HALT_FUTURE_GRACE_S = 120.0


def _halt_instant(halt_date: str, halt_time: str) -> dt.datetime | None:
    """``MM/DD/YYYY`` plus ``HH:MM:SS[.mmm]``, read as Eastern.

    **The timezone is an assumption, and it is stated rather than hidden.**
    Nasdaq documents the two fields as "Date of initial halt being
    implemented" and "Time of initial halt being implemented including
    milliseconds if applicable", and names no zone for either, on the feed page
    or on the reason-code page (both read 2026-09-20).

    What *is* proved is the date: every item's RSS ``pubDate`` is exactly
    midnight Eastern on its ``HaltDate``, and it tracks daylight saving in both
    directions -- ``04:00:00 GMT`` for a September halt, ``05:00:00 GMT`` for a
    December one. A feed that renders its date in Eastern is not rendering its
    time in UTC, and the times cluster where Eastern sessions end: nine of the
    thirteen items on 2026-09-20 sit at 19:50:00, ten minutes before the
    post-market close, and one at 16:02:01, two minutes after the regular one.

    The reading is checked rather than trusted. If Eastern is wrong and the
    field is really UTC, a fresh halt read as Eastern lands up to five hours in
    the **future**, which is impossible -- so `parse_nasdaq_halts` refuses a
    future-dated halt and says so in the log. That refusal is the experiment:
    it costs one skipped item and it proves the assumption on the first live
    TSLA halt instead of on a trade.
    """
    try:
        month, day, year = (int(p) for p in halt_date.split("/"))
    except (ValueError, AttributeError):
        return None
    clock = (halt_time or "").strip().split(".")[0]
    try:
        hour, minute, second = (int(p) for p in clock.split(":"))
        return dt.datetime(year, month, day, hour, minute, second,
                           tzinfo=EASTERN).astimezone(dt.UTC)
    except (ValueError, TypeError, OverflowError):
        # OverflowError: ``12/31/9999 23:30`` Eastern is past datetime.max in
        # UTC, and it used to escape and take every other halt with it.
        return None


def parse_nasdaq_halts(body: bytes, source: str = "nasdaq_halts", *,
                       now: dt.datetime | None = None) -> list[NewsItem]:
    """TSLA halts out of Nasdaq's market-wide trade-halt feed.

    Three traps, and `parse_rss` walks into all three.

    **The title is a bare ticker.** Every ``<title>`` in this feed is the
    halted symbol and nothing else -- "UZX", "HCHL". Parsed generically, a
    Tesla halt would arrive as a news item titled "TSLA", which the relevance
    filter drops, and the fix somebody would reach for -- adding the feed to
    `SYMBOL_SPECIFIC_SOURCES` -- turns every microcap pause in the file into a
    tier-one Tesla signal at reliability 1.00 and corroboration 1.00. So the
    symbol filter is here, and the titles written below name TSLA themselves.

    **The RSS timestamp is midnight, not the halt.** ``pubDate`` is the halt
    *date* at 00:00 Eastern; the instant lives in ``ndaq:HaltDate`` and
    ``ndaq:HaltTime``. A 10:15 halt read from ``pubDate`` is 10 hours old the
    moment it arrives, and against `HALF_LIFE_S[HALT]` of 90 minutes that is
    ``D = 0.009``. The tier-one route with the best claim to firing inside a
    session would have scored 0.9% and never traded.

    **A 200 is not a feed.** One request in 35 on 2026-09-20 answered 200 with
    a 212-byte body that could not be reproduced. `records_in_feed` is what
    catches that, because this parser legitimately returns nothing on almost
    every call and cannot be used as the health signal itself.

    ``now`` exists so the future-dated guard is testable rather than dependent
    on the wall clock.
    """
    root = _xml_root(body)
    if root is None:
        return []
    now = now or dt.datetime.now(dt.UTC)
    horizon = now + dt.timedelta(seconds=_HALT_FUTURE_GRACE_S)

    items: list[NewsItem] = []
    for node in root.findall(".//item"):
        symbol = (node.findtext(f"{_NDAQ}IssueSymbol")
                  or node.findtext("title") or "").strip().upper()
        name = (node.findtext(f"{_NDAQ}IssueName") or "").strip()
        # The symbol is the identity, and nothing else admits a row. This also
        # accepted any issue whose NAME contained "tesla" -- which is how the
        # leveraged and inverse single-stock ETFs are named -- so a volatility
        # pause in someone else's product arrived at tier one as Tesla being
        # halted. A real TSLA row needs no help: without an IssueSymbol it
        # falls back to its <title>, which in this feed is the bare ticker.
        if symbol not in HALT_SYMBOLS:
            continue

        halted_at = _halt_instant(node.findtext(f"{_NDAQ}HaltDate") or "",
                                  node.findtext(f"{_NDAQ}HaltTime") or "")
        if halted_at is None:
            log.warning("halts: %s has no readable halt instant; skipped", symbol)
            continue
        if halted_at > horizon:
            # See `_halt_instant`: Eastern is an assumption and this is the
            # experiment that tests it. Refusing is the conservative answer --
            # a halt that cannot be placed in time cannot be scored, and
            # scoring it anyway would read a stale halt as a fresh one.
            log.error(
                "halts: %s reads %s, which is in the future -- the Eastern "
                "assumption in _halt_instant is wrong for this feed and the "
                "item is refused rather than scored", symbol,
                halted_at.isoformat())
            continue

        reason_code = (node.findtext(f"{_NDAQ}ReasonCode") or "").strip()
        reason = _HALT_REASONS.get(reason_code, reason_code or "reason not given")
        market = (node.findtext(f"{_NDAQ}Market") or "").strip()
        resumed = (node.findtext(f"{_NDAQ}ResumptionTradeTime") or "").strip()

        title = f"Trading halt: {symbol}"
        if name:
            title = f"{title} ({name})"
        if market:
            title = f"{title} halted on {market}"
        title = f"{title} - {reason}"
        if reason_code and reason_code != reason:
            title = f"{title} [{reason_code}]"
        if resumed:
            title = f"{title}; trading resumes {resumed}"

        items.append(
            NewsItem(
                # Symbol plus halt instant: the same halt re-read on the next
                # cycle writes the same row.
                news_id=f"{source}:{symbol}:{halted_at:%Y%m%dT%H%M%S}",
                source=source,
                title=title,
                published_ts=halted_at,
                ts_kind=TimestampKind.PUBLISHED,
                ts_precision=TimestampPrecision.SECOND,
                origin_domain="nasdaqtrader.com",
                url="https://www.nasdaqtrader.com/trader.aspx?id=tradehalts",
            )
        )
    return items


# --------------------------------------------------- Tesla Investor Relations
IR_TESLA_USER_AGENT = "TSLA-PaperBot/0.1 (research; aiteam@wybe.ai)"
"""Declared name and contact, with no code-hosting domain in it.

**Found by running it, not by reading it.** The spec, the parser and eight
tests were green and the first live call returned HTTP 403 from AkamaiGHost:
``DEFAULT_USER_AGENT`` is ``TSLA-PaperBot/0.1 (research;
+https://github.com/tejarao1156/Trading-Bot)`` and ir.tesla.com's edge refuses
it. Narrowed by substitution over eight strings on 2026-09-20 -- the rule is
the *domain*, nothing else about the format:

    ...(research; +https://github.com/tejarao1156/Trading-Bot)   403
    ...(research; +https://github.com/x/y)                       403
    ...(research; +https://gitlab.com/tejarao1156/Trading-Bot)   403
    ...(research; +https://example.com/tejarao1156/Trading-Bot)  200
    "github.com"                                                 403
    "TSLA-PaperBot/0.1"                                          200
    "TSLA-PaperBot research aiteam@wybe.ai"                      200

So any user agent naming github.com or gitlab.com is blocked and everything
else is served. **This is not a browser disguise and must never become one.**
The bot still declares its name and a contact address, exactly as it does for
sec.gov; what was removed is a substring an edge rule rejects. robots.txt
permits this path, and a WAF heuristic on a URL inside a header is not a
statement of policy -- the 403 body is Akamai's generic "Access Denied", with
no reference to terms, crawling or permission.

This lives on the spec rather than in `fetch.DEFAULT_USER_AGENT` because it is
one host's rule: changing the default would quietly change the identity this
bot presents to sixteen other publishers to work around one of them.
"""

IR_TESLA_HOST = "ir.tesla.com"
"""The host the tier-one grant is actually about.

Checked as well as the path, because the path alone is what the grant was
argued on and is not what it rests on. `parse_ir_tesla` used to test only
``"/press-release/" in path``, so an item in this feed linking anywhere else
-- a wire distributor's copy, whose URLs are literally
``globenewswire.com/press-release/...`` -- was admitted at R=1.00 with C forced
to 1.0, with the relevance filter switched off for this source, and with the
OTHER host written into ``origin_domain``. See
`tests/test_a_press_release_path_on_another_host_was_still_tier_one.py`.
"""

IR_TESLA_RELEASE_PATH = "/press-release/"
"""The one path on ``ir.tesla.com`` whose items are Tesla announcements.

This is not tidying. ``ir_tesla`` is **tier one**, which forces corroboration
to 1.0 from a single origin, and the rule for granting that is explicit: a
source is tier one only if it is a primary publisher **and** every item it
emits is necessarily about this underlying. Tesla's own investor-relations site
is plainly the first, and the second is true only after this filter.

``ir.tesla.com/rss.xml`` is a Drupal *node* feed, and a node is not an
announcement. Measured over the ten items it carried on 2026-09-20:

    /press-release/...   5   the registrant announcing something
    /webcast-2026-07-22  1   a scheduled call
    /webcast-2026-04-22  1   the previous quarter's, re-published as a replay
    /node/2570           1   the same webcast again, before it had a slug
    /node/2569           1   titled "2026"
    /node/2566           1   titled "Q2 2026"

Five of the ten carry no content beyond a heading. At reliability 1.00 with
corroboration forced to 1.0, a page titled "2026" is a full-confidence news
signal about a page title. This filter is what makes the tier-one grant
honest, and `tests/test_a_page_title_is_not_a_tesla_announcement.py` fails the
build if it is removed.
"""


def parse_ir_tesla(body: bytes, source: str = "ir_tesla") -> list[NewsItem]:
    """Tesla's own press releases, from Tesla's own investor-relations feed.

    **This is the only first-party channel any published policy leaves open,
    and it ships DISABLED anyway.** The sources that would carry an
    *unscheduled* Tesla shock -- X and Truth Social -- are both shut:
    ``cdn.syndication.twimg.com/robots.txt`` is exactly ``User-agent: *`` /
    ``Disallow: /``, ``x.com/robots.txt`` ends in the same catch-all, and Truth
    Social's terms prohibit "any automated use of the system". See the research
    record above ``NEWS_SOURCES``.

    What is left is this feed, and robots.txt is the only policy that was ever
    readable for it. Tesla's website terms could not be read from any route
    tried, so the spec is ``enabled=_ir_tesla_allowed()`` and is polled by
    nothing until the operator sets ``TBOT_ALLOW_IR_TESLA=true``.
    `_ir_tesla_allowed` carries the four routes and their status codes.
    **Everything measured below was measured; none of it is reached with the
    switch off**, which is the honest reading of what this adds today.

    So what is left is what Tesla schedules. Measured on the live feed
    2026-09-20, five press releases across 91 days:

        2026-04-22 15:39 ET  Tesla Releases First Quarter 2026 Financial Results
        2026-06-26 16:47 ET  Q2 2026 Delivery Consensus
        2026-07-02 08:51 ET  Tesla Second Quarter 2026 Production, Deliveries
        2026-07-17 13:45 ET  Q2 2026 Earnings Consensus
        2026-07-22 15:57 ET  Tesla Releases Second Quarter 2026 Financial Results

    **20.1 items a year, and between 4.0 and 12.0 of them inside
    09:30-16:00 Eastern.** Five observations is the whole sample, below the
    thirty this repository requires before a statistic is a finding, so both
    numbers are reported as insufficient rather than as measurements. The
    range is not hedging: three of the five carry an in-session timestamp,
    but two of those are the "Financial Results" releases stamped 15:39 and
    15:57 ET, and Tesla reports after the close -- see the paragraph below on
    what that stamp probably is. Take the stamps at face value and it is 12 a
    year; read them as node creation and it is 4.

    None of it must be sold as more: every one of those dates is announced
    weeks ahead, so this source is fast on events the market has already had a
    quarter to price, and a shared cache with ``max-age=3600`` sits in front
    of the feed, so how fast is itself unmeasured. The shock research in this repository
    measured buying fast moves at 42-46% against a ~53% break-even, in every
    bucket. What this buys is not an edge. It is the removal of a structural
    block: without a first-party origin the bot cannot reach the 0.40 bar on
    Tesla's own words until a second outlet rewrites them, a median 1,046
    seconds later.

    **The two timestamps that look in-session may not be.** Tesla reports after
    the close, yet both "Financial Results" items carry a pubDate three and
    twenty-one minutes *before* 16:00 ET. The consistent reading is that Drupal
    stamps the node's creation, so the page is built shortly before it goes
    live. That discrepancy is minutes, and it runs in the direction that makes
    an item look *older* than it is, which costs recency rather than inventing
    it. It is recorded rather than corrected because it has NOT been verified:
    doing so needs watching a live publication, and the next one is the Q3
    production and deliveries release.

    The ``guid`` is the Drupal node id (``"2572 at https://ir.tesla.com"``),
    which is stable across an edit. That is what stops a re-saved page becoming
    a second story: it keeps its ``news_id`` and lands on the row it already
    holds. The pubDate of an edited node may move; the key does not.

    ``origin_domain`` comes from the article link, which `parse_rss` already
    resolves to ``ir.tesla.com`` -- a domain no press outlet can share, so a
    Reuters rewrite of the same release is a second origin rather than the same
    one counted twice. That sentence is an *argument* for the tier-one
    grant, and the filter below is what makes it true: the host is compared
    for equality, not searched for, because a wire distributor's copy carries
    ``globenewswire.com/press-release/...`` and a substring test on the path
    admitted it at R=1.00 with the other host written into ``origin_domain``.
    """
    return [item for item in parse_rss(body, source)
            if item.url
            and urlsplit(item.url).netloc == IR_TESLA_HOST
            and urlsplit(item.url).path.startswith(IR_TESLA_RELEASE_PATH)]


# ------------------------------------------------------------------ recalls
NHTSA_VEHICLES: dict[str, tuple[str, int]] = {
    "nhtsa_model_y": ("model y", 2026),
    "nhtsa_cybertruck": ("cybertruck", 2024),
    "nhtsa_model_3": ("model 3", 2023),
}
"""Which vehicle queries stand in for "Tesla recalls", and why these three.

``recallsByVehicle`` answers only to make **and** model **and** modelYear
together, so there is no single Tesla URL -- ``?make=tesla`` alone, and
``?make=tesla&modelYear=2026``, both answer HTTP 400 with a body reading
``{"Count":0,...,"Message":"Results returned successfully","results":[]}``.
A silent empty is worse than an error, and this one carries a success message
inside a failure status.

Recall campaigns name several models, so the queries overlap, and the question
is how few cover the campaigns that actually arrive. Measured 2026-09-20 over
all seven Tesla models across model years 2023-2027 -- 46 distinct campaigns,
28 of them still listed for a current vehicle:

    model y / 2026       5 of the 10 campaigns received in the last 365 days
    + cybertruck / 2024  8 of 10
    + model 3 / 2023    10 of 10

Three requests, complete coverage of the last year, and a fourth adds nothing.
The set is measured rather than reasoned and it will drift: a combination that
has never had a recall answers 400, and 15 of the 28 combinations probed did.
Combinations that *have* one only gain more -- a campaign is never withdrawn --
so these three cannot stop answering, but a 2028 vehicle will need adding.
"""


def _nhtsa_day(value: str) -> dt.datetime | None:
    """``ReportReceivedDate`` -- ``DD/MM/YYYY``, day-first, no time at all.

    Day-first is measured, not assumed: of the 28 campaign dates read on
    2026-09-20, 20 have a first field above 12 and **none** has a second field
    above 12, which only one reading survives.

    There is no time in the field, so the instant is the **earliest** the date
    can mean -- midnight Eastern -- and that choice is the conservative one on
    purpose. Confidence falls with age, so placing a day-precision event at the
    start of its day makes it score lower than placing it at the end would.
    The optimistic reading is the one that would put a recall received
    yesterday at yesterday evening and let it trade this morning.

    The honest consequence, stated here because it decides what this source is
    for: against `HALF_LIFE_S[RECALL]` of six hours, a recall received today is
    9.5 hours old at 09:30 Eastern, so ``D = 0.33`` and ``R x C x D = 0.32``
    against a 0.40 bar. **NHTSA cannot clear the acting bar during a session**
    -- not because the bot is cautious but because the API publishes days and
    the scorer measures hours. It is corroboration and a record, not a trigger,
    and no amount of wiring changes that without a source that publishes a
    time.
    """
    parts = (value or "").strip().split("/")
    if len(parts) != 3:
        return None
    try:
        day, month, year = (int(p) for p in parts)
        return dt.datetime(year, month, day, tzinfo=EASTERN).astimezone(dt.UTC)
    except (ValueError, TypeError):
        return None


def _claims_success(payload: dict) -> bool:
    """Does this envelope say the request worked?

    `Message` is NHTSA's own wording and it is identical on the 200s and on the
    400s, which is the whole difficulty: ``"Results returned successfully"``.
    Matched loosely on purpose -- the claim is what matters, not the
    punctuation -- and only ever used to REFUSE a body, never to accept one.
    """
    message = str(payload.get("Message") or "").strip().lower()
    return "successfully" in message


def parse_nhtsa_recalls(body: bytes, source: str = "nhtsa") -> list[NewsItem]:
    """Tesla recall campaigns from api.nhtsa.gov.

    **The envelope is checked before the results are read, and the check has
    to be the success claim rather than the presence of a key.** This API
    answers a rejected request with HTTP 400 and the body

        {"Count":0,"Message":"Results returned successfully","results":[]}

    which *has* a ``results`` key. An envelope guard written as
    ``"results" not in payload`` therefore passed it straight through and
    returned ``[]`` -- "no recalls" -- which is exactly the reading it was
    written to prevent, and removing that clause left the whole suite green.

    Measured live 2026-09-20, six probes:

        make=tesla model=model y  modelYear=2026   200   Count 8
        make=tesla model=model s  modelYear=2027   400   Count 0, results []
        make=tesla model=roadster modelYear=2011   400   Count 0, results []
        make=tesla model=semi     modelYear=2023   400   Count 0, results []
        make=tesla model=model x  modelYear=2030   400   Count 0, results []
        make=nosuch model=nosuch  modelYear=2024   400   Count 0, results []

    Every zero-result answer was a 400 and every 200 carried ``Count`` above
    zero; a 200 with an empty result set was not observed, here or across the
    28 make/model/year combinations probed the same day. So a success envelope
    with no results in it is an error page, and this refuses it with
    ``UnreadableBody`` rather than reporting no recalls.

    **What the check cannot do, stated rather than implied.** The body of a
    rejected request is byte-identical to what a legitimately empty answer
    would look like, so nothing here can tell them apart -- only the status
    line can, and that is read in ``Fetcher.get``, which collapses any
    non-200/304 to a failure before this function is reached. This guard is
    therefore the *second* line, for callers that are not the poller. Its
    conservative direction is deliberate: if NHTSA ever begins answering 200
    with an empty result set, this refuses a legitimate answer and the feed
    reads as unusable, which is visible, rather than inventing a zero, which
    is not.

    Titles are synthesised from the campaign: the payload has no headline, and
    ``Summary`` is a paragraph. Every title names Tesla and the component, so
    it clusters with the press coverage of the same recall and the relevance
    filter passes it on its own content.

    **This is unbounded where ``parse_sec_submissions`` caps at 40, and that is
    a choice with a measured cost.** The API returns a vehicle's whole recall
    history, not a recent window. Measured live 2026-09-21:

        nhtsa_model_y      8 campaigns
        nhtsa_cybertruck  11
        nhtsa_model_3     12   (back to 2021)
        ----------------------------------------
        31 items a cycle, 29 distinct campaigns

    against the 10 campaigns Tesla received in the 365 days to 2026-09-20. So
    roughly twenty near-zero-recency archive items enter the corpus every
    cycle. They are **not** capped, deliberately: a cap would have to sort by
    recency and drop the oldest, and a recall from 2021 that is still open is
    still a fact about the vehicle. They cost nothing they should not --
    ``D`` decays them to nothing long before the 0.40 bar, as
    ``_nhtsa_day`` explains -- and 31 items against a corpus of ~486 a cycle
    is not a volume problem. Recorded so the next reader knows it is a decision
    rather than an oversight.
    """
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        # Not this API's shape at all. Read as "no readable records" by the
        # stage, which is the same verdict the refusal below produces; it is
        # not raised because nothing about it claims to have succeeded.
        return []
    if not results and _claims_success(payload):
        raise UnreadableBody(
            f"api.nhtsa.gov answered {str(payload.get('Message') or '').strip()!r} "
            f"with Count={payload.get('Count')!r} and no results; measured "
            f"2026-09-20, that envelope is what a REJECTED request carries "
            f"(HTTP 400) and no 200 has ever carried it")

    items: list[NewsItem] = []
    for record in results:
        if not isinstance(record, dict):
            continue
        campaign = str(record.get("NHTSACampaignNumber") or "").strip()
        received = _nhtsa_day(str(record.get("ReportReceivedDate") or ""))
        if not campaign or received is None:
            continue
        make = str(record.get("Make") or "").strip().title() or "Tesla"
        model = str(record.get("Model") or "").strip().title()
        year = str(record.get("ModelYear") or "").strip()
        component = str(record.get("Component") or "").strip()
        vehicle = " ".join(p for p in (year, model) if p)

        title = f"Recall {campaign}: {make} recalls {vehicle}".strip()
        if component:
            title = f"{title} - {component}"
        if record.get("parkIt"):
            title = f"{title} [do not drive]"
        elif record.get("parkOutSide"):
            title = f"{title} [park outside]"
        if record.get("overTheAirUpdate"):
            title = f"{title} [remedied over the air]"

        items.append(
            NewsItem(
                # The campaign number is NHTSA's own key, and the same campaign
                # appears under several vehicle queries -- one row, not three.
                #
                # **The prefix is the publisher, not the feed, and that is a
                # deliberate departure from the `source:native_id` shape the
                # schema otherwise describes.** `schema.sql` now says so at the
                # column. One recall is one event; `nhtsa_model_y`,
                # `nhtsa_cybertruck` and `nhtsa_model_3` are three QUERIES
                # against one API, forced apart only because it answers to
                # make + model + modelYear together. Keying by spec name would
                # write campaign 26V-123 three times and tell the dashboard
                # three recalls had been announced.
                #
                # `NewsItem.source` still carries the spec that fetched it,
                # because `data.news.TIER1` and `RELIABILITY` are keyed on the
                # three spec names -- a single `nhtsa` name is exactly what
                # that module removed for having no fetcher. Which of the three
                # is credited with a campaign that several of them return is
                # settled by `_one_row_per_story`: first in `enabled` order,
                # the same answer every cycle and after a restart.
                news_id=f"nhtsa:{campaign}",
                source=source,
                title=title,
                published_ts=received,
                ts_kind=TimestampKind.PUBLISHED,
                # The API publishes a date and no time. Saying so is the
                # difference between a day-old recall and one that looks like
                # it arrived at midnight.
                ts_precision=TimestampPrecision.DAY,
                origin_domain="nhtsa.gov",
                url=("https://www.nhtsa.gov/recalls?nhtsaId=" + campaign),
            )
        )
    return items


@dataclass(frozen=True, slots=True)
class SourceSpec:
    """One feed: where it is, how often, how reliable, and how to read it."""

    name: str
    url: str
    # A news feed carries its own callable; a chain source names its parser,
    # because chain parsers do not share one signature — parse_cboe reads a body
    # and parse_nasdaq additionally needs a spot price. The annotation used to
    # claim every spec held a NewsItem callable while the chain specs held None
    # or a string, and fetch_chain then ignored the field entirely.
    parser: Callable[[bytes, str], list[NewsItem]] | str
    expected_gap_s: float
    enabled: bool = True
    critical: bool = False
    sparse: bool = False
    min_interval_s: float = 30.0
    headers: dict[str, str] = field(default_factory=dict)
    note: str = ""
    records_in: Callable[[bytes], int] | None = None
    """How many records the body carried, for feeds whose filter may empty it.

    Zero items out of a 200 is a failure for almost every feed here, and
    `_poll_one` records it as one. The exception is a feed this bot filters
    hard: `nasdaq_halts` is market-wide and only TSLA survives, so it yields
    nothing on nearly every poll while working perfectly.

    Where this is set, health is judged on what the body *contained* rather
    than on what came out of the filter. Where it is ``None`` the two are the
    same thing and the parser's own output is the signal.

    It is not an exemption. A `nasdaq_halts` body that will not parse, or that
    carries no items at all, still counts as a failure.

    **The measurement that motivated it has NOT been reproduced, and saying so
    is part of it.** "One request in 35 on 2026-09-20 answered HTTP 200 with
    212 bytes" is a single author's count. Two independent attempts have failed
    to see it since: one request on 2026-09-20 returned 200 with 17,475 bytes
    and 13 items, and 8 of 8 polls on 2026-09-21 carried items. Neither
    repeated the run 35 times, so the figure is neither confirmed nor refuted.
    The exemption is still right on its own reasoning -- a body that will not
    parse is not a filter result -- and it no longer rests on that number.
    """


# ===================== FIRST-PARTY SOURCES: WHAT IS PERMITTED ================
#
# The operator's observation, and it is structurally correct: "whenever Trump
# says it, it will not directly come in all these major platforms. First it
# comes, then it pumps and dumps, then later it comes in all the major
# platforms." Corroboration is `1 - prod(1 - 0.6 * R)` over distinct origins,
# so one non-tier-one origin caps at C = 0.45 and scores 0.238 against a 0.40
# bar; two origins give C = 0.714 and 0.403, and it trades. Median detection
# latency across the feeds below is 1,046 s. The scoring can therefore only
# confirm what is already priced, unless a *tier-one* item arrives, because
# that is the one thing that reaches C = 1.0 from a single origin.
#
# Every candidate for such a source was checked before a line of it was
# written. robots.txt was fetched with a declared user agent on 2026-09-20 and
# the verbatim clause is recorded here, because this repository has already
# shipped a standing robots violation on its only working tier-one source.
#
#   PROHIBITED -- NOT BUILT, and the reason is the point
#
#   * cdn.syndication.twimg.com   HTTP 200, 26 bytes, in full:
#         User-agent: *
#         Disallow: /
#     The X syndication endpoint is the fastest published route to a Musk post
#     and it is a blanket disallow with no exception for anyone. x.com and
#     twitter.com serve the same 2,678-byte file, which names Googlebot,
#     Bingbot and facebookexternalhit and then ends "# Every bot that might
#     possibly read and respect this file" / "User-agent: *" / "Disallow: /".
#     This bot is in that last group. NOT BUILT. `x_syndication` carried a 0.70
#     reliability prior in `data.news` for a source that has never existed and
#     now never can; it is removed.
#
#   * truthsocial.com             robots.txt is HTTP 200 and EMPTY -- zero
#     bytes -- and an absent or empty robots.txt is not permission, it is
#     silence. The terms answer instead. Section 7, Prohibited Activities,
#     item 9: "engage in any automated use of the system, such as using scripts
#     to send comments or messages, or using any data mining, robots, or
#     similar data gathering and extraction tools"; item 22 prohibits "any
#     automated system, including without limitation, any spider, robot ...
#     scraper". The Mastodon-compatible JSON API answers HTTP 403 from
#     Cloudflare in any case. NOT BUILT.
#
#   CANNOT BE CLEARED -- robots.txt could not be read, which is not permission
#
#   * www.nhtsa.gov, www.tesla.com, www.fcc.gov, www.faa.gov   HTTP 403
#     "Access Denied" from Akamai on /robots.txt itself.
#   * www.courtlistener.com   HTTP 403 from CloudFront on /robots.txt, with a
#     browser user agent as well as ours. PACER/RECAP litigation is therefore
#     unavailable to this bot on terms grounds before the API token question
#     is even reached.
#   Nothing has been read that either permits or forbids these, so none is
#   built. That is the same treatment `nasdaq_halts` already carries.
#
#   PERMITTED BUT MEASURED AND NOT WORTH BUILDING
#
#   * federalregister.gov   robots.txt allows everything except /documents/
#     current, the four search paths, /my/ and /auth/; the JSON API at
#     /api/v1/documents.json is not among them and answered 200. It fails the
#     tier-one test outright: of the newest 100 documents matching the term
#     "Tesla", 90 have no Tesla in the title -- "Self-Regulatory
#     Organizations; NYSE Arca", "Hazardous Materials: Notice of
#     Applications". It emits items that are not about this underlying, which
#     is the `fred` rule exactly. And it is not fast: the 10 that ARE about
#     Tesla span 2023-11-24 to 2026-09-21, **3.5 a year**, every one of them a
#     foreign-trade-zone notice or an NHTSA inconsequential-noncompliance
#     petition, published on a daily schedule days to weeks after the agency
#     acted. NOT BUILT: 3.5 non-market-moving items a year, later than the
#     press, and ineligible for the only privilege that would make them count.
#
#   * GDELT   terms are an explicit grant -- "available for unlimited and
#     unrestricted use for any academic, commercial, or governmental use of
#     any kind without fee", requiring a citation. gdeltproject.org/robots.txt
#     is `Disallow: /data/`; api.gdeltproject.org serves none. It is an
#     aggregator, already named in `AGGREGATOR_SOURCES`, and it updates in
#     15-minute batches, so it cannot beat the 1,046 s median it would be
#     bought to beat. What it would add is *origins* -- and that is the reason
#     not to build it. Corroboration weights an origin by the delivering
#     source's prior, so two unrelated low-quality domains surfaced by GDELT
#     would score exactly as two independent outlets. NOT BUILT, and the
#     orphan `gdelt` prior in `data.news` is removed with it.
#
#   * California DMV   robots.txt is allow-all apart from /portal/wp-admin/
#     and /portal/wp-content/uploads/. There is nothing left to fetch: the
#     disengagement-reports and collision-reports pages both answer 404, and
#     the surviving autonomous-vehicle incident-reporting page now links out
#     to nhtsa.gov/report-a-safety-problem. NOT BUILT -- no machine feed
#     exists at the documented paths, and the underlying reports are annual.
#
#   * NHTSA, anything faster than recallsByVehicle   there is nothing.
#     api.nhtsa.gov/investigations/investigationsByVehicle answers 403, as
#     does the SafetyRatings path. The ODI investigation flat file at
#     static.nhtsa.gov/odi/ffdd/inv/FLAT_INV.zip answers 200 with 4.3 MB,
#     which is a daily bulk archive, not a feed. complaintsByVehicle exists
#     but publishes individual consumer complaints in daily batches.
#
#   * SEC, polling faster   permitted and deliberately declined. Fair access
#     on sec.gov reads "Current guidelines limit each user to a total of no
#     more than 10 requests per second" and "Please declare your user agent in
#     request headers", so the 120 s floor below is four orders of magnitude
#     inside the limit. The reason not to close that gap is measured:
#     data.sec.gov sends **no ETag and no Last-Modified**, so no conditional
#     request is possible and every poll pays 27,429 gzipped bytes in full.
#     120 s costs 19.7 MB a day. Halving it to 60 s costs 39.5 MB a day and
#     buys 0.77% of the recency term against a 90-minute half-life, for a
#     source that delivered 3.17 tier-one items a year over 8.21 years.
#     www.sec.gov/robots.txt does explicitly carry `Allow: /Archives/edgar/
#     data`, which is where the filing URLs this parser assembles point.
#
#   PERMITTED AND BUILT: ir.tesla.com -- see the spec at the end of this list.
#
# Cadences are the measured **90th-percentile** inter-item gap, not the median.
# Using the median marked Electrek dead during a normal 33-hour quiet spell,
# because its p90 gap is eight times its median. The staleness limit is five
# times this value, so it fires on genuine breakage rather than on a slow news day.
NEWS_SOURCES: list[SourceSpec] = [
    SourceSpec("sec_edgar",
               "https://data.sec.gov/submissions/CIK0001318605.json",
               parse_sec_submissions, expected_gap_s=5_487_130,
               min_interval_s=120.0, sparse=True,
               headers={"User-Agent": SEC_USER_AGENT},
               note=("tier 1. Ported off sec.gov/cgi-bin on 2026-09-20: "
                     "sec.gov/robots.txt line 85 is 'Disallow: /cgi-bin', so "
                     "the one source carrying tier-one status was a standing "
                     "terms-of-service violation. data.sec.gov serves no "
                     "robots.txt (404, verified) and SEC asks for a declared "
                     "user agent and at most 10 requests a second: the header "
                     "below is the first and the 120s floor is far inside the "
                     "second -- politer than the 1.0s the cgi-bin feed ran at, "
                     "and 120s of detection lag costs a fresh filing 1.5% of "
                     "its recency term against a 90-minute half-life. Sparse "
                     "by nature, so health is request success, not content "
                     "age; expected_gap_s is the measured p90 inter-filing gap "
                     "over the last three years (63.5 days) and replaces the "
                     "21-day figure, which was the MEDIAN -- the exact "
                     "substitution this repo's cadence rule exists to stop. "
                     "Measured live: 200, 162,409 bytes, 0.21-0.34s over ten "
                     "consecutive requests."),
               ),
    SourceSpec("yahoo_finance",
               "https://feeds.finance.yahoo.com/rss/2.0/headline?s=TSLA&region=US&lang=en-US",
               parse_rss,
               enabled=YAHOO_ALLOWED, expected_gap_s=1440,
               note=(
                   "DISABLED by the terms-of-service rule: "
                   "feeds.finance.yahoo.com/robots.txt is a blanket "
                   "User-agent: * / Disallow: / , verified 2026-09-04. Set "
                   "TBOT_ALLOW_YAHOO=true to override, as was done for Cboe.")),
    SourceSpec("cnbc",
               "https://search.cnbc.com/rs/search/combinedcms/view.xml"
               "?partnerId=wrss01&id=100003114",
               parse_rss, expected_gap_s=6480),
    SourceSpec("marketwatch",
               "https://feeds.content.dowjones.io/public/rss/mw_topstories",
               parse_rss, expected_gap_s=1440),
    SourceSpec("seeking_alpha",
               "https://seekingalpha.com/api/sa/combined/TSLA.xml",
               parse_rss, expected_gap_s=175680,
               note="measured 1.9 items/day"),
    SourceSpec("electrek",
               "https://electrek.co/guides/tesla/feed/",
               parse_rss, expected_gap_s=146880,
               note="measured 1.7 items/day"),
    SourceSpec("teslarati",
               "https://www.teslarati.com/feed/",
               parse_rss, expected_gap_s=76320,
               note="measured 4.7 items/day"),
    SourceSpec("reuters_business",
               "https://feeds.content.dowjones.io/public/rss/mw_marketpulse",
               parse_rss,
               enabled=False, expected_gap_s=7200,
               note=("DISABLED: a 200 response is not health. Measured "
                     "2026-09-04 the newest item in this feed was 428 days "
                     "old — valid XML, abandoned content. Re-enable only if a "
                     "measurement shows it publishing again.")),
    SourceSpec("investing_com",
               "https://www.investing.com/rss/news_25.rss",
               parse_rss, expected_gap_s=7200,
               note="additional independent outlet"),
    SourceSpec("benzinga",
               "https://www.benzinga.com/feed",
               parse_rss, expected_gap_s=28800,
               note="additional independent outlet"),
    # --- added 2026-09-04, each probed live before being enabled -------------
    # Corroboration is what makes a story confident, and it counts distinct
    # originating domains. More independent outlets is therefore the cheapest
    # way to raise confidence on a real story without lowering any threshold.
    SourceSpec("pr_newswire",
               "https://www.prnewswire.com/rss/news-releases-list.rss",
               parse_rss, expected_gap_s=1800,
               note=("primary wire: company statements before the press rewrites "
                     "them. KEPT, though it fails about a third of the time: "
                     "measured 2026-09-08 over 54 requests, 36 returned the feed "
                     "and 18 answered 301 to this same path with a trailing "
                     "slash. Cloudflare fronts the host and only some origins "
                     "redirect, so the split is per request, not per client. Do "
                     "not adopt the redirect target: it was requested 16 times "
                     "and returned 404 every time, so following it would turn a "
                     "two-in-three feed into a dead one. The content is healthy "
                     "— 20 items, all timestamped, newest seven minutes old, p90 "
                     "inter-item gap 960s against the 1800s declared here — and "
                     "the failures land on the health score, which is where a "
                     "flaky host belongs.")),
    SourceSpec("globe_newswire",
               "https://www.globenewswire.com/RssFeed/orgclass/1/feedTitle/"
               "GlobeNewswire%20-%20News%20about%20Public%20Companies",
               parse_rss, expected_gap_s=3600,
               note="primary wire for public-company releases"),
    SourceSpec("inside_evs",
               "https://insideevs.com/rss/make/tesla/",
               parse_rss, expected_gap_s=603600, sparse=True,
               note="Tesla-specific trade press; sparse, judged on request success"),
    SourceSpec("cleantechnica",
               "https://cleantechnica.com/tag/tesla/feed/",
               parse_rss, expected_gap_s=224_100, sparse=True,
               min_interval_s=600.0,
               note=("Tesla-specific and sparse. robots.txt sets "
                     "Crawl-delay: 600, so this polls at most once every ten "
                     "minutes — a stated policy, not a guess.")),
    SourceSpec("not_a_tesla_app",
               "https://www.notateslaapp.com/rss",
               parse_rss, expected_gap_s=76920, sparse=True,
               note="software and feature releases, often ahead of general press"),
    SourceSpec("motley_fool",
               "https://www.fool.com/feeds/index.aspx",
               parse_rss, expected_gap_s=3600,
               note="broad market commentary; low reliability prior"),
    SourceSpec("bing_news",
               "https://www.bing.com/news/search?q=Tesla+TSLA&format=RSS",
               parse_rss, expected_gap_s=30600,
               note=("aggregator, so it can only corroborate through the "
                     "originating domain, never on its own")),

    SourceSpec("nasdaq_tsla",
               "https://www.nasdaq.com/feed/rssoutbound?symbol=TSLA",
               parse_rss, expected_gap_s=14400, min_interval_s=120.0,
               enabled=False,
               note=("DISABLED: read timeout on every attempt, measured "
                     "2026-09-04 across four probes. Nasdaq's option-chain API "
                     "on the same host works fine and is used for the chain; "
                     "it is only this RSS path that hangs.")),
    SourceSpec("yahoo_topstories",
               "https://feeds.finance.yahoo.com/rss/2.0/headline?s=TSLA,TSLL&region=US&lang=en-US",
               parse_rss,
               enabled=YAHOO_ALLOWED, expected_gap_s=1800,
               note=(
                   "DISABLED by the terms-of-service rule: "
                   "feeds.finance.yahoo.com/robots.txt is a blanket "
                   "User-agent: * / Disallow: / , verified 2026-09-04. Set "
                   "TBOT_ALLOW_YAHOO=true to override, as was done for Cboe.")),
    SourceSpec("stocktwits",
               "https://api.stocktwits.com/api/2/streams/symbol/TSLA.json",
               parse_stocktwits, expected_gap_s=600, min_interval_s=60.0,
               note="200 req/hour per IP; sentiment only, capped at 0.30 confidence"),
    SourceSpec("google_news",
               "https://news.google.com/rss/search?q=Tesla+OR+TSLA&hl=en-US&gl=US&ceid=US:en",
               parse_rss, expected_gap_s=13200, enabled=False, min_interval_s=300.0,
               note="DISABLED: robots.txt disallows crawling; opt-in only"),
    # --- the two tier-one sources that were declared and never fetched -------
    # `data.news.TIER1` has advertised `nasdaq_halts` and `nhtsa` to the
    # operator through /api/blockers since the module was written, and neither
    # had a spec, a poller or a single row in the store. Appended rather than
    # inserted: `tests/test_fetch.py` addresses `NEWS_SOURCES[1]` by index.
    SourceSpec("nasdaq_halts",
               "https://www.nasdaqtrader.com/rss.aspx?feed=tradehalts",
               parse_nasdaq_halts, expected_gap_s=86_400, sparse=True,
               min_interval_s=60.0, records_in=records_in_feed,
               note=("tier 1, and the only tier-one route that fires INSIDE a "
                     "session by construction -- a halt happens while the "
                     "market is open. Market-wide: 13 items on 2026-09-20, "
                     "none of them Tesla, and `parse_nasdaq_halts` keeps only "
                     "TSLA. `records_in` is therefore set, so health reads the "
                     "body rather than the filter. TERMS UNVERIFIED: no "
                     "robots.txt is served (a request for it 302s to a 'Page "
                     "Not Available' page), and the site's terms are a PDF "
                     "this repo could not extract text from, so nothing has "
                     "been read that either permits or forbids this. Recorded "
                     "rather than assumed, and polled once a minute at most. "
                     "Measured live 2026-09-20: 35 requests, 34 of them 200 "
                     "with 17,475 bytes and 13 items, 0.10-0.95s. The 35th, a "
                     "200 carrying 212 bytes, is ONE AUTHOR'S COUNT AND HAS "
                     "NOT BEEN REPRODUCED -- two later attempts saw items on "
                     "every poll (1 of 1 on 2026-09-20, 8 of 8 on 2026-09-21) "
                     "and neither repeated the run 35 times, so it is neither "
                     "confirmed nor refuted. expected_gap_s is a "
                     "placeholder -- sparse=True means content age is not read "
                     "-- because a TSLA halt is rare enough that no p90 of "
                     "them exists to measure."),
               ),
    *(SourceSpec(name,
                 "https://api.nhtsa.gov/recalls/recallsByVehicle?make=tesla"
                 f"&model={model.replace(' ', '%20')}&modelYear={year}",
                 parse_nhtsa_recalls, expected_gap_s=19_094_400, sparse=True,
                 min_interval_s=900.0,
                 note=(f"tier 1. One of three vehicle queries that together "
                       f"cover all 10 recall campaigns Tesla received in the "
                       f"365 days to 2026-09-20 -- see NHTSA_VEHICLES for the "
                       f"measurement and for why one URL cannot do it. "
                       f"api.nhtsa.gov serves no robots.txt (403 'Missing "
                       f"Authentication Token'); it is a public US government "
                       f"API with no key and no published rate limit. Three "
                       f"specs share one host, so the fetcher's own per-host "
                       f"floor lets one through per {900.0:.0f}s and the other "
                       f"two replay -- about 96 requests a day for a source "
                       f"that publishes eight campaigns a year. Sparse: a "
                       f"recall is a day-precision event, so content age says "
                       f"nothing about whether the API works. "
                       f"{model.title()} {year}, measured live: 200, "
                       f"0.12-0.26s over ten consecutive requests."),
                 )
      for name, (model, year) in NHTSA_VEHICLES.items()),
    # --- the first-party source, added 2026-09-20 ---------------------------
    SourceSpec("ir_tesla",
               "https://ir.tesla.com/rss.xml",
               parse_ir_tesla, expected_gap_s=5_620_053, sparse=True,
               min_interval_s=60.0, records_in=records_in_feed,
               enabled=_ir_tesla_allowed(),
               headers={"User-Agent": IR_TESLA_USER_AGENT},
               note=("tier 1, and the ONLY first-party channel any published "
                     "policy leaves open -- X and Truth Social both prohibit "
                     "automated access outright, so Tesla's own site is what "
                     "is left. DISABLED BY DEFAULT, and the reason is the "
                     "terms and NOT robots.txt: ir.tesla.com/robots.txt is "
                     "200, 2,129 bytes of stock Drupal, allow-all apart from "
                     "admin, search and user paths, /rss.xml is not among "
                     "them and there is no Crawl-delay (re-verified "
                     "2026-09-21) -- but ir.tesla.com publishes no terms of "
                     "its own (/terms-of-use, /legal, /privacy all 404) and "
                     "the only legal link in its own chrome, "
                     "www.tesla.com/about/legal, answers 403 to every "
                     "non-browser agent tried, as does www.tesla.com/robots"
                     ".txt itself and as does the archived copy of "
                     "/legal/terms, which captured a bot challenge rather "
                     "than the document. So the terms are UNREAD, which is "
                     "neither permission nor prohibition, and an unknown "
                     "ships off. TBOT_ALLOW_IR_TESLA=true to accept it. See "
                     "`_ir_tesla_allowed`. `parse_ir_tesla` keeps only "
                     "ir.tesla.com /press-release/ items -- host AND path, "
                     "because the tier-one grant rests on the host -- so "
                     "`records_in` is set and health reads the body rather "
                     "than the filter: 5 of the 10 items on that body were "
                     "node pages, two of them titled '2026' and 'Q2 2026'. "
                     "Measured live: 200, 251,793 bytes (11,992 gzipped). "
                     "CONDITIONAL REQUESTS WORK AND THIS BOT GETS THEM: "
                     "`Fetcher` sends If-None-Match AND If-Modified-Since "
                     "together whenever it holds both, so no change in "
                     "`data.fetch` is needed or wanted. Measured 2026-09-21 "
                     "-- If-None-Match alone 200 with 251,793 bytes (the weak "
                     "ETag is ignored), If-Modified-Since alone 304 with an "
                     "empty body, BOTH 304 with an empty body. A poll in "
                     "production therefore costs one request and no body, not "
                     "12 KB, and the 60s floor does not cost 17.3 MB a day. "
                     "60s rather than 120s because this is the other "
                     "tier-one route that can fire inside a session -- but "
                     "see the next sentence before believing 60s buys 60s. "
                     "A SHARED CACHE SITS IN FRONT OF THIS FEED. There is no "
                     "standard Age header, which is why an earlier reading of "
                     "these measurements recorded no shared cache; the vendor "
                     "headers carry the same fact and were there all along -- "
                     "X-TZLA-EDGE-Cache-Hit: Hit, X-TZLA-EDGE-Cache-Hits: 1, "
                     "X-TZLA-EDGE-Age: 3600.000, X-Drupal-Cache: HIT, "
                     "X-Varnish, Cache-Control: max-age=3600, public. The "
                     "vendor age read 3600.000 unchanged across five requests "
                     "twelve seconds apart, so it is a configured number and "
                     "NOT the object's live age; it cannot be used to date "
                     "the body. One of those five landed on a second edge "
                     "node as a miss, and X-TZLA-EDGE-WAS-304: true on the "
                     "hits says the edge does revalidate upstream rather than "
                     "serving blind for an hour. What is still NOT measured "
                     "is the only number that matters here: how long a new "
                     "press release takes to cross that edge. Last-Modified "
                     "did not move across any measurement, so the feed's "
                     "regeneration cadence is unknown, and against a "
                     "max-age=3600 cache a 60s poll may buy nothing at all. "
                     "That needs watching a live publication -- the next is "
                     "the Q3 production and deliveries release. SPARSE, and "
                     "it has to be: expected_gap_s is the measured MAXIMUM "
                     "inter-release gap (65.0 days, Q1 results to the Q2 "
                     "consensus), not the p90 of 15.2 days, because five "
                     "times the p90 is 76 days and the observed quiet spell "
                     "is 65 -- a staleness limit built on the p90 would call "
                     "this dead every quarter. sparse=True means nothing "
                     "reads it for health anyway; it is here as the honest "
                     "number. 20.1 items a year from a sample of FIVE, which "
                     "is below the thirty-observation floor and is reported "
                     "as insufficient, not as a finding; 3 of the 5 carry an "
                     "in-session stamp, but two of those three are the "
                     "after-the-close Financial Results releases stamped "
                     "15:39 and 15:57 ET, so the in-RTH rate is somewhere "
                     "between 4.0 and 12.0 a year and nobody has watched a "
                     "live publication to settle it."),
               ),
]

CHAIN_SOURCES: list[SourceSpec] = [
    # Default. No API key, no account, no terms restriction beyond personal use.
    # Yahoo publishes no greeks, so they are computed from the quoted implied
    # volatility. Cross-checked against Cboe's vendor greeks on the same book:
    # net gamma exposure agreed to within 0.6%.
    SourceSpec("yahoo_chain",
               "https://query1.finance.yahoo.com/v7/finance/options/TSLA",
               parser="yahoo_chain", expected_gap_s=900,
               enabled=YAHOO_ALLOWED, critical=True,
               min_interval_s=120.0,
               note=("DISABLED by the terms-of-service rule: "
                     "query1.finance.yahoo.com/robots.txt is a blanket "
                     "User-agent: * / Disallow: / , verified 2026-09-04. "
                     "Set TBOT_ALLOW_YAHOO=true to override. Nasdaq now "
                     "provides the third chain instead, with greeks solved "
                     "locally and cross-checked against Cboe to $0.000 median "
                     "mid difference.")),
    # Enabled at the operator's instruction on 2026-09-04, after a live
    # comparison in the same minute: Yahoo returned 52 usable quotes out of
    # 1,005 while this returned 4,516 out of 4,854, and this one publishes a
    # real timestamp (23 seconds) rather than requiring a 15-minute assumption.
    # Cboe's page notice discourages automated extraction, so it is polled once
    # a minute at most, with a descriptive user agent.
    #
    # **There is no runtime switch for it.** This comment used to say it "can be
    # turned off" with an environment variable, and nothing read that variable:
    # `config` maps it onto `source_cboe_enabled`, which `config_table` lists in
    # NOT_YET_READ, and `enabled=True` below is a constant. An operator
    # following that instruction mid-incident would have changed nothing. The
    # key is not wired here either, and deliberately: `config.DEFAULTS` gives
    # it a default of False, so reading it as declared would switch off the
    # critical chain source the operator enabled. Turning Cboe off today means
    # editing `enabled` on this spec and restarting.
    SourceSpec("cboe_delayed",
               "https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json",
               parser="cboe", expected_gap_s=900, enabled=True, critical=True,
               min_interval_s=60.0,
               note="publishes a real timestamp; 93% two-sided quotes measured live"),
    SourceSpec(
        name="nasdaq_chain",
        url="https://api.nasdaq.com/api/quote/TSLA/option-chain",
        parser="nasdaq_chain",
        expected_gap_s=900,
        enabled=_nasdaq_allowed(),
        critical=False,
        note=("DISABLED by the terms-of-service rule. www.nasdaq.com/legal "
              "(fetched 2026-09-21, HTTP 200) forbids 'any process, whether "
              "automated or manual, to capture data or content from the "
              "Service' and separately forbids extraction for 'development "
              "of artificial intelligence systems, machine learning models, "
              "or any other form of data analysis software'. And "
              "api.nasdaq.com/robots.txt "
              "is a blanket User-agent: * / Disallow: / , re-fetched "
              "2026-09-21 (HTTP 200, last modified 2026-02-25). Set "
              "TBOT_ALLOW_NASDAQ=true to override. The mitigating citation this "
              "list used to rely on -- www.nasdaq.com/robots.txt disallowing "
              "only /api/v1/* -- governs a DIFFERENT HOST and omits that the "
              "same file sets Crawl-delay: 30. Cost of leaving it off, stated: "
              "the chain drops to Cboe alone. Third chain source, added "
              "2026-09-04 after Yahoo began returning 429 on every request. No "
              "greeks or implied volatility published; both are solved locally. "
              "Cross-checked against Cboe over 2,348 shared contracts: median "
              "mid difference $0.000, implied volatility within 0.3 points on "
              "contracts five or more days out."),
    ),
]


# What each feed last returned, replayed while the feed reports 304. Items carry
# their own publication time, so the recency term retires them naturally rather
# than a cache expiry having to guess when they stop mattering.
_LAST_ITEMS: dict[str, tuple] = {}

EMPTY_BODY_TOLERANCE = 3
"""How many consecutive empty bodies from one feed count as an outage.

**A 200 with nothing readable in it is not health -- but one of them is not an
outage either, and calling it one moves money.** `record_unusable` calls
`record_failure`, which sets `consecutive_failures = 1`, which
`SourceHealth.status` reports as DEGRADED, which `CapabilityLadder._target`
folds into `impaired`, and any impaired source returns L3_REDUCED.

MEASURED with the real ladder, 20 healthy feeds and one transient empty body
from one ordinary feed:

    20 feeds, all answering    L4  size x1.0  ceiling 1.0
    one empty body             L3  size x0.5  ceiling 0.75   <- two cycles
    (upgrades need 2 confirmations, so it stays there for the cycle after too)

That is **position size halved system-wide, and the confidence ceiling cut from
1.00 to 0.75, by one empty response from any one of twenty feeds** -- including
`bing_news`, which supplies 91.6% of this bot's corpus (17,407 of 18,993 rows,
counted in the live store) and which has been observed answering 200 with 662
bytes and no items. Before the "a 200 is not health" fix an empty parse was
recorded as a SUCCESS and cost nothing at all; that was wrong, and so is making
it cost half the book's size on the first occurrence.

So an empty body is recorded as a failure on the THIRD consecutive one, which
at the 60-second cycle is three minutes of a feed saying nothing. Below the
threshold nothing at all is written against health -- not a success, which is
the bug being fixed, and not a failure, which is the overreaction. The feed
keeps the state it had, exactly as a not-due skip leaves it.

**How often does an enabled feed actually answer 200 with nothing in it?**
Measured live 2026-09-21, all 20 enabled feeds, real `Fetcher`, conditional
requests, per-host floors honoured, 8 rounds 70 seconds apart:

    fresh 200 bodies    76   (18 of the 20 feeds answered at least once)
    empty bodies         0
    bing_news          8 of 8 carried items
    nasdaq_halts       8 of 8 carried items

**That is a bound, not a rate, and it is a wide one.** 0 of 76 gives a 95%
Wilson upper bound of **4.81%** per fresh body. At 20 feeds over a 6.5-hour
session that upper bound is ~374 single-empty events a session, and even a rate
of 0.1% is ~8 -- each of which, before this threshold, halved position size and
cut the confidence ceiling to 0.75 for two cycles. The sample does not
establish that empty bodies are rare; it establishes that they were not seen in
nine minutes. It is the measurement this change is entitled to claim and no
more, and the threshold is justified by the *cost* of a false positive rather
than by a rate this sample cannot supply.

The 1-in-35 212-byte body previously reported for `nasdaq_halts` was not
reproduced here either (8 of 8 carried items), which is now two independent
non-reproductions of that figure.

**Nothing is lost by waiting, for a feed whose age is read.** `status` already
marks a non-sparse feed DEGRADED at twice its `expected_gap_s` without content
and DEAD at five times, and an empty body advances no content timestamp -- so a
feed that is genuinely dead is caught by its own measured cadence whether or not
this counter ever fires. The counter exists for the `sparse=True` feeds, whose
content age is deliberately not read at all, and to catch the rest sooner than
their cadence would.

The streak does not survive a restart, and that is deliberate: two empty bodies
before a restart are not evidence about the feed after it.
"""

_EMPTY_STREAK: dict[str, int] = {}
"""Consecutive empty bodies per feed, reset by the first readable one.

Mutated from news worker threads without a lock, which is safe for exactly one
reason: `_PENDING` allows one in-flight poll per source name, so each key has a
single writer. Nothing reads another feed's entry."""

# ---------------------------------------------------------------- the news stage
#
# Sixteen feeds used to be polled one after another inside a 15-second ingest
# budget that also has to buy the option chain. Each was allowed
# ``timeout_s=10.0`` with ``max_retries=2``, so ONE feed could legally spend
# ~33 seconds -- twice the whole budget -- and 81% of in-session breaches were
# exactly one such stall rather than aggregate volume.
#
# Measured over 6,856 live cycles: the chain is not the problem (median 5.0s,
# p99 10.0s); the news stage is (median 6s, p90 16s, p99 37s, max 68s). Only
# 0.94% of individual polls take 9s or more, but with sixteen chained in series
# 14.3% of cycles catch at least one. On one day 118 cycles were skipped for it,
# including cycles inside the opening-drive window.
#
# Where that time goes is worth knowing, because it is not where the per-source
# numbers say it is. Probed directly 2026-09-16, eight polls of `sec_edgar` ten
# seconds apart: 0.33s, 0.35s, 0.35s, 10.7s, 10.7s, 11.3s, 12.4s, 30.9s. The
# *successful attempt* in each of those long ones took 0.19-0.35s. The rest was
# a first attempt that hung for its full 10-second timeout before a retry
# answered instantly, and the 30.9s one was all three attempts hanging. So
# `FetchResult.elapsed_s` -- which times only the attempt that returned -- reads
# 0.3s for a call that cost the cycle half a minute, and a per-request timeout
# cannot bound a stage that is allowed to retry inside it.
#
# So the feeds are polled together, under one wall clock.

DEFAULT_NEWS_MAX_CONCURRENCY = 8
"""How many feeds may be in flight at once.

Sockets and threads, not politeness: the per-host floor is enforced by the
fetcher whatever this says, and two feeds that share a host serialise each other
through its claim rather than through this number.

Twenty feeds are enabled as of 2026-09-20, and they are **no longer one per
host**: the three `nhtsa_*` specs all live on api.nhtsa.gov, which is the whole
mechanism by which they take turns. One claims the host's slot and fetches, the
other two read "not due", return instantly and replay what they last parsed, so
the family costs one request per 900 seconds rather than three per cycle. That
is the right cadence for a source that publishes eight campaigns a year, and it
is bought with the machinery `_claim_slot` already had rather than with new
scheduling here.

Eight makes the common case two short waves -- the median individual poll is
well under a second -- while a stalled feed holds one slot of eight rather than
blocking the fifteen behind it. Raising it to sixteen buys about one wave and
costs sixteen simultaneous connections; the measured stage time barely moves,
because the stage is bounded by its slowest feed, not by its total.
"""

DEFAULT_NEWS_STAGE_DEADLINE_S = 5.0
"""The wall clock for the whole stage, however many feeds stall.

Derived from the budget it has to fit inside, not chosen. Ingest is 15s, the
chain runs first, and the chain's measured p99 is 10.0s: 5.0 + 10.0 = 15.0, so
**even at the chain's worst measured cycle the news stage cannot push ingest
over budget**. That is the whole property, and 8.0s -- tried first -- did not
have it.

The cost of a cap is paid on the cycles that reach it, and the stage reaches it
whenever one feed is still outstanding, however fast the other fifteen were.
Measured live 2026-09-16 on the real feed list: 16 feeds polled together return
in 0.63-0.66s when nothing stalls, and sit on the cap exactly when one feed
does. So the cap is not a safety margin that is rarely spent -- it is the price
of a slow feed, and it should be the smallest price that does not cut off feeds
that were going to answer.

It does not cut off much that was going to answer. Across 119 live polls of the
sixteen enabled feeds the median poll took 0.164s. What it does cut off is the
retry path: a feed whose first attempt hangs costs 10s before the retry that
answers in 0.3s, and that is the whole of the problem. A feed that is cut off is
not lost -- its request stays in flight and is harvested on the next cycle.

It also sits below the fetcher's own 10s per-request timeout on purpose: a feed
that has simply hung is abandoned by the stage before its first timeout even
fires, so it costs the cycle the cap and nothing more.
"""

# Polls that had not answered when the stage's clock ran out, by source name.
#
# They are not abandoned. The request is still in flight, and dropping the future
# would leave the fetcher's ETag cache advanced -- the worker writes it -- while
# `_LAST_ITEMS` still held the previous parse, so the feed's new stories would
# sit in a cached body nothing ever parsed and the next cycle's 304 would replay
# the old ones. Instead the future is kept and harvested at the top of the next
# cycle, which also means the host is not asked twice while it is still thinking.
#
# A feed that is reliably slower than the cap therefore settles into being polled
# every *other* cycle: one cycle submits and is capped, the next harvests what
# came back. Measured live at the 60-second cadence on 2026-09-16, `sec_edgar`
# is the one that does this, on four cycles in ten -- and that is the right
# outcome for it. Tesla files 8-Ks a median of 21 days apart, so a filing
# arriving one 60-second cycle later costs nothing, while the cycles it used to
# stall are cycles the bot spent inside the opening drive. The stage returned
# 485-487 items on every one of those ten cycles, capped or not.
_PENDING: dict[str, cf.Future] = {}

# How many slots each shared host has actually granted, by netloc.
# `_turn_holder` turns that count into whose turn it is.
#
# **Two of three feeds never fetched once.** `_claim_slot` gives the host's next
# request to whoever asks first, and whoever asks first is whoever the pool
# started first, which is submission order. Measured on the three `nhtsa_*`
# specs over 60 stages with a floor above the fetcher's blocking threshold:
# `nhtsa_model_y` won all 15 available slots and the other two won none -- so
# two thirds of the recall coverage was a component built, tested and never
# called, and the health panel would have shown both as UNKNOWN for ever while
# nothing looked wrong.
#
# **The first attempt at this rotated submission order once per stage, and at
# the shipped cadence it moved which feed starved without stopping the
# starvation.** A stage runs every `cycle_seconds` -- 60 by default -- while
# api.nhtsa.gov opens its slot once every `min_interval_s` = 900s, so a slot
# exists on one stage in fifteen. Rotating per stage means the offset at every
# slot opportunity is `15k mod 3`, which is 0 for every k: the same member took
# every slot for ever. Measured with the real `fetch_news` and a real `Fetcher`
# over 90 stages at 60s against a 900s floor: 6 slots, all six to one feed, the
# other two left at UNKNOWN -- identical to the defect it was meant to remove.
# The test could not see it because it called `fetcher._last_call.clear()`
# before every stage, manufacturing one slot per stage, a regime production
# never runs in.
#
# So the turn moves **once per slot actually consumed**, not once per stage.
# Nothing else divides evenly into anything: at 60s or 70s, at a 900s floor or
# a 30s one, each member takes one slot and hands the turn on.
#
# Two consequences, both deliberate:
#
# * A member that is not the turn holder does not ask at all. It used to ask
#   and be refused by the fetcher, which is the same request count and the same
#   items -- the refusal replays what that feed last returned either way -- but
#   it made the winner depend on which worker thread reached the fetcher's lock
#   first. Deciding it here makes it deterministic.
# * A stage where the host is not due consumes no slot, so the turn does not
#   move. The holder keeps asking until it gets through; otherwise a group
#   would rotate freely between openings and land on an arbitrary member.
#
# **And it survives a restart, because for a while it did not.** This was a
# plain module-level dict, so every restart put every contended host back to
# slot 0 -- which is member 0, always the same one. Two things follow, and only
# the second is an outage:
#
# * Warm-up. Member i of n gets its first turn `i * min_interval_s` after the
#   restart, so the three api.nhtsa.gov feeds take 0s, 900s and 1800s. For
#   1,800 seconds the last of them has neither answered nor failed, so its
#   health is `Status.UNKNOWN` -- which the capability ladder deliberately
#   exempts, so nothing looks wrong while a third of the recall coverage is
#   silent. This bound is real and remains: see
#   `tests/test_a_restart_put_every_contended_host_back_to_member_zero.py`.
# * Starvation. Restart more often than `(n - 1) * min_interval_s` and members
#   1..n-1 are never asked AT ALL -- not slowly, never -- because the counter
#   is back at 0 before the second slot ever opens. At the shipped numbers any
#   restart loop faster than 30 minutes does it. `ai.wybe.tbot.morning-restart`
#   is a daily restart and is safely outside that; a crash loop is not.
#
# The counter is therefore written to disk each time it moves and read back
# once per process. Writes are whole-file and atomic (`os.replace`), and the
# natural key is the netloc, so a restart or a retry rewrites the same row
# rather than adding one. Every path through the I/O swallows its own
# exception: a cycle never raises, and losing this file costs the warm-up
# above, not the stage.
_SLOTS_TAKEN: dict[str, int] = {}

_SLOT_STATE_FILENAME = "news_slot_turns.json"


def _default_slot_state_path() -> str:
    """Where the rotation is kept between restarts.

    Mirrors `config.DEFAULTS["data_dir"]` and its `TBOT_DATA_DIR` override
    without importing config, because this module is imported by the fetch
    layer and has no other reason to read the whole configuration.
    `tests/test_a_restart_put_every_contended_host_back_to_member_zero.py`
    asserts the two still agree, so moving the data directory cannot silently
    strand this file.
    """
    data_dir = os.environ.get("TBOT_DATA_DIR", "").strip() or "~/.trading-bot"
    return os.path.join(os.path.expanduser(data_dir), _SLOT_STATE_FILENAME)


_SLOT_STATE_PATH: str | None = _default_slot_state_path()
"""The file, or ``None`` to keep the rotation in memory only.

``None`` is what the suite sets, in ``tests/conftest.py``: a test run must not
read or write the operator's own rotation, and a test that asserts a rotation
must be asserting its own.
"""

_SLOT_STATE_LOADED = False
_SLOT_STATE_LOCK = threading.Lock()


def _load_slot_turns() -> None:
    """Read the rotation back, once per process. Never raises.

    A missing file is the ordinary first run and is not logged as a problem. A
    file that will not parse is logged and ignored rather than deleted: it is
    evidence, and the cost of ignoring it is one warm-up.
    """
    global _SLOT_STATE_LOADED
    with _SLOT_STATE_LOCK:
        if _SLOT_STATE_LOADED or not _SLOT_STATE_PATH:
            return
        _SLOT_STATE_LOADED = True
        try:
            with open(_SLOT_STATE_PATH, encoding="utf-8") as handle:
                stored = json.load(handle)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("news: slot rotation at %s is unreadable (%s); every "
                        "shared host starts at its first member",
                        _SLOT_STATE_PATH, exc)
            return
        if not isinstance(stored, dict):
            return
        for host, taken in stored.items():
            # A count that is not a whole number is not a count. Unknown is not
            # zero, and here the honest answer to "how many slots has this host
            # granted" is to leave the entry out and take the warm-up.
            if isinstance(taken, int) and not isinstance(taken, bool) and taken >= 0:
                _SLOTS_TAKEN.setdefault(str(host), taken)


def _save_slot_turns() -> None:
    """Write the rotation out. Never raises, and never leaves a half file."""
    if not _SLOT_STATE_PATH:
        return
    with _SLOT_STATE_LOCK:
        tmp = f"{_SLOT_STATE_PATH}.tmp"
        try:
            os.makedirs(os.path.dirname(_SLOT_STATE_PATH), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(_SLOTS_TAKEN, handle)
            os.replace(tmp, _SLOT_STATE_PATH)
        except OSError as exc:
            log.warning("news: could not persist the slot rotation to %s (%s); "
                        "the next restart replays the warm-up",
                        _SLOT_STATE_PATH, exc)


def _contended_hosts(enabled: list[SourceSpec]) -> dict[str, list[SourceSpec]]:
    """Shared-host groups whose floor is too long for one stage to share.

    Sharing a host is not by itself contention. A group whose per-host floor is
    at or below the fetcher's `_MAX_BLOCKING_WAIT_S` is staggered *inside* one
    stage -- the second member waits its second and fetches -- so every member
    gets through every stage and nothing needs a turn. Only a floor above that
    threshold turns the host into a single slot that one feed takes and the
    others are skipped on, and only those groups are rotated.

    The floor is read as the longest any member declares, which is the
    conservative reading: `app.build` calls `set_rate_limit` once per spec, so
    the host ends up with whichever member is last in the list, and treating a
    group as contended when it is not costs one member one stage of latency,
    while the opposite mistake is the starvation above.
    """
    groups: dict[str, list[SourceSpec]] = {}
    for spec in enabled:
        groups.setdefault(urlsplit(spec.url).netloc, []).append(spec)
    return {host: members for host, members in groups.items()
            if len(members) > 1
            and max(m.min_interval_s for m in members) > _MAX_BLOCKING_WAIT_S}


def _turn_holder(host: str, members: list[SourceSpec]) -> SourceSpec:
    """The one member of ``members`` allowed to ask ``host`` this stage."""
    return members[_SLOTS_TAKEN.get(host, 0) % len(members)]


def _turn_moves_on(host: str) -> None:
    """Hand the host's turn to the next member. Called once per slot consumed.

    Counted rather than wrapped, and the modulo is taken in `_turn_holder`
    instead. A wrapped counter cannot be told apart from a stage counter at the
    shipped cadence -- 90 stages and 6 slots are both 0 mod 3 -- so the wrapped
    form let a test assert the fix while the defect was reinstated. What this
    number means is "slots this host has actually granted", which is a fact
    about the host and is worth being able to read.

    Persisted on every move, because a restart used to put every host back to
    member 0 and a restart loop faster than `(n - 1) * min_interval_s` then
    meant members 1..n-1 were never asked at all.
    """
    _SLOTS_TAKEN[host] = _SLOTS_TAKEN.get(host, 0) + 1
    _save_slot_turns()


def _deferred(spec: SourceSpec, host: str, holder: str) -> cf.Future:
    """A finished future meaning "not this feed's turn on ``host``".

    Shaped exactly like a not-due skip from the fetcher, because it is one: the
    host's crawl delay has not produced enough slots for every feed on it, and
    the caller's answer to both is to replay what this feed last returned.
    Nothing is written against health -- the feed was not asked, so it has
    neither answered nor failed, and `Status.UNKNOWN` until its first turn is
    the honest reading rather than an optimistic one.
    """
    future: cf.Future = cf.Future()
    future.set_result((
        FetchResult(spec.url, _NOT_DUE, None,
                    error=f"{host} has one slot per {spec.min_interval_s:.0f}s "
                          f"and it is {holder}'s turn"),
        None))
    return future


_POOL: cf.ThreadPoolExecutor | None = None
_POOL_WORKERS = 0
_POOL_LOCK = threading.Lock()


def _pool(workers: int) -> cf.ThreadPoolExecutor:
    """The news stage's thread pool, one per process and kept between cycles.

    Kept rather than rebuilt because `_PENDING` holds futures across cycles, and
    a future outlives the executor that produced it only by keeping that
    executor alive. Resizing is therefore only safe when nothing is pending.
    """
    global _POOL, _POOL_WORKERS
    with _POOL_LOCK:
        if _POOL is None or (workers != _POOL_WORKERS and not _PENDING):
            if _POOL is not None:
                _POOL.shutdown(wait=False)
            _POOL = cf.ThreadPoolExecutor(max_workers=workers,
                                          thread_name_prefix="news")
            _POOL_WORKERS = workers
        return _POOL


def close_news_pool() -> None:
    """Drop the pool without waiting on anything still in it.

    Nothing in a trading cycle calls this: the pool is a process-level resource
    like `_LAST_ITEMS`. It exists so a test, or a shutdown that wants to be
    tidy, can let the threads go.
    """
    global _POOL, _POOL_WORKERS
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.shutdown(wait=False)
        _POOL = None
        _POOL_WORKERS = 0


_NEWS_FUTURE_GRACE_S = _HALT_FUTURE_GRACE_S
"""How far past the latest clock we know a news stamp may sit and still be read.

Clock skew between this machine and a publisher's, and nothing else: a story
cannot be published after it is fetched. The same 120 s the halt parser allows.
"""


def _wall_clock() -> dt.datetime:
    """Now, by this machine. One function so a test can pin it."""
    return dt.datetime.now(dt.UTC)


def _refuse_future_stamps(parsed: list[NewsItem], horizon: dt.datetime,
                          source: str) -> list[NewsItem]:
    """Items stamped past ``horizon`` keep their content and lose their time.

    Only `parse_nasdaq_halts` refused a future stamp. Everywhere else a pubDate
    of 2099 became ``published_ts``, then the cluster's ``first_seen``, and
    `score_cluster` clamps age at zero -- so the recency term read ``D = 1.0``
    until real time caught up. The same stamp reached `record_content` as the
    feed's newest content and switched its staleness check off: a feed whose
    real newest item was a year old read HEALTHY (BLIND-RUN-BCD-W2 DS-6).

    A time the source cannot have written yet is an unknown time, so it is read
    as ``None`` -- the answer a missing pubDate already gets -- rather than
    dropped or clamped to now, which would invent one. Measured before this
    shipped: 0 of 65,182 stored items carried a stamp later than the wall clock
    on 2026-09-23, and a live pass over 16 feeds found none more than 120 s
    ahead.
    """
    kept: list[NewsItem] = []
    refused = 0
    for item in parsed:
        if item.published_ts is not None and item.published_ts > horizon:
            refused += 1
            item = dataclasses.replace(item, published_ts=None)
        kept.append(item)
    if refused:
        log.warning("news: %s carried %d item(s) stamped after %s; their time "
                    "is unknown, not the newest there is", source, refused,
                    horizon.isoformat())
    return kept


def _poll_one(fetcher: Fetcher, spec: SourceSpec,
              now: dt.datetime) -> tuple[FetchResult, tuple[NewsItem, ...] | None]:
    """Fetch and parse one feed. Runs on a worker thread.

    Returns the fetch result and, when there was a fresh body to read, the items
    parsed out of it. ``None`` for the items means "nothing new to read" -- not
    due, unchanged, a failed request, or a body that carried no readable
    records -- which the caller answers by replaying what that feed last
    returned. An EMPTY tuple is different and is only possible for a feed that
    declares `SourceSpec.records_in`: the body was readable and nothing in it
    was ours, which is the true reading and replaces the last one.

    Everything this touches on the fetcher is serialised by the fetcher's lock,
    including the health record: ``record_content`` exists so that the content
    timestamp, which can only be known after the parse, is written under the
    same lock as the request that produced it.
    """
    # A feed whose last body could not be read is asked UNCONDITIONALLY.
    # `Fetcher.get` caches the validators of every 200, readable or not, so the
    # poll after an empty body used to be a conditional request, the host
    # answered 304, the fetcher recorded a success, and this function returned
    # before the streak below -- which then sat at 1 for ever. Measured: ten
    # empty bodies behind an ETag read HEALTHY at +30 days; the same body
    # without an ETag read DEAD. A validator for a body we could not read is not
    # worth keeping.
    streak_before = _EMPTY_STREAK.get(spec.name, 0)
    result = fetcher.get(spec.url, source=spec.name, headers=spec.headers,
                         now=now, conditional=streak_before == 0)
    if result.not_due or not result.ok:
        return result, None
    if result.unchanged and streak_before == 0:
        return result, None
    # A 304 while the streak is running replays the very body that could not
    # be read -- a host that answers 304 even to an unconditional request does
    # that -- so it is read again and counted again, rather than being taken
    # for news that has not changed.

    refused = ""
    try:
        parsed = spec.parser(result.body, spec.name)
        # A 200 is not health. The count that decides is what the BODY carried,
        # which is the parser's output for every feed but the ones that filter
        # hard -- those declare `records_in` and are judged on the body
        # instead. See `SourceSpec.records_in` and `Fetcher.record_unusable`.
        carried = spec.records_in(result.body) if spec.records_in else len(parsed)
    except UnreadableBody as exc:
        # A parser that REFUSES is not a parser that crashed, and it must not
        # go to `fetch_news`'s catch-all -- that branch writes nothing against
        # health, so an error page in a success envelope would have cost the
        # source nothing at all. It is read here as what it is: a body that
        # carried no readable records.
        parsed, refused, carried = [], str(exc), 0
    except Exception as exc:
        # And a parser that CRASHED is read the same way, for the same reason.
        # Only `UnreadableBody` used to be caught here; anything else went to
        # the catch-all, wrote nothing against health, and -- because the
        # fetcher had already cached the body's ETag -- was followed by 304s
        # recorded as successes. A sparse source whose parser raised on every
        # body read HEALTHY at +60 days (BLIND-RUN-BCD-W2 DS-1). Whether the
        # body or the parser is at fault, nothing readable came out of it.
        parsed, refused, carried = [], f"{type(exc).__name__}: {exc}", 0

    if carried <= 0:
        # Counted, not immediately condemned. One empty body from one of twenty
        # feeds used to halve position size system-wide through the capability
        # ladder; `EMPTY_BODY_TOLERANCE` says why, and what is measured.
        streak = _EMPTY_STREAK[spec.name] = _EMPTY_STREAK.get(spec.name, 0) + 1
        detail = (f"HTTP {result.status} carried no readable records "
                  f"({len(result.body)} bytes), {streak} in a row")
        if refused:
            detail = f"{detail} -- {refused}"
        if streak >= EMPTY_BODY_TOLERANCE:
            fetcher.record_unusable(spec.name, now, detail)
        else:
            # Nothing written against health: not a success, which is the bug
            # this branch exists to fix, and not a failure, which is the
            # overreaction. An empty body advances no content timestamp either
            # way, so a feed whose age is read is still walked towards DEGRADED
            # by its own measured cadence while this counter waits.
            log.warning("news: %s -- %s", spec.name, detail)
        # Nothing new to read: the caller replays the last real parse, because
        # an error body is a fact about the host, not about the news. The reason
        # rides on the result, so the stage's per-feed results say why this
        # feed produced nothing -- which the catch-all used to supply for a
        # parser that raised, and must not be lost now that it is read here.
        return dataclasses.replace(result, error=detail), None

    _EMPTY_STREAK.pop(spec.name, None)
    # The later of the two clocks: a straggler harvested a stage late parses
    # under its submitting stage's `now`, and its body can carry stories
    # published after that instant.
    horizon = max(now, _wall_clock()) + dt.timedelta(seconds=_NEWS_FUTURE_GRACE_S)
    parsed = _refuse_future_stamps(list(parsed), horizon, spec.name)
    newest = max((i.published_ts for i in parsed if i.published_ts), default=None)
    if spec.records_in is records_in_feed:
        # Judged on the body for use as well as for failure. The filtered
        # newest is None on every poll Tesla is not halted, and a None content
        # time is recorded as an unusable answer -- measured live at
        # `consecutive_unusable` 458 on a working feed. See `_newest_in_feed`.
        in_body = _newest_in_feed(result.body, spec.name, horizon)
        if in_body is not None:
            newest = in_body if newest is None else max(newest, in_body)
    fetcher.record_content(spec.name, now, newest)
    return result, tuple(parsed)


def fetch_news(
    fetcher: Fetcher, specs: list[SourceSpec] | None = None,
    *, now: dt.datetime | None = None,
    max_workers: int = DEFAULT_NEWS_MAX_CONCURRENCY,
    stage_deadline_s: float = DEFAULT_NEWS_STAGE_DEADLINE_S,
) -> tuple[list[NewsItem], dict[str, FetchResult]]:
    """Poll every enabled feed once, together, under one wall clock.

    A failing feed is recorded and skipped. The others still return items, which
    is the whole point of the design: one dead source degrades the score, it does
    not stop the cycle. A *slow* feed used to be the exception -- it stopped the
    cycle for everyone behind it -- and that is what the deadline removes.

    The result is deterministic in order and in content whatever order the feeds
    answer in: the reduction below walks ``specs``, not completions, and it is
    the only writer of ``_LAST_ITEMS``. Workers never touch it, so a straggler
    landing mid-reduction cannot change what this cycle returns.
    """
    specs = NEWS_SOURCES if specs is None else specs
    now = now or dt.datetime.now(dt.UTC)
    workers = max(1, int(max_workers))
    cap = max(0.0, float(stage_deadline_s))
    deadline = time.monotonic() + cap

    # Once per process, and it has to happen here rather than at import: the
    # rotation is only meaningful next to the stage that consumes it, and a
    # module that read a file on import would do it inside every test that
    # imports it.
    _load_slot_turns()

    enabled = [spec for spec in specs if spec.enabled]
    futures: dict[str, cf.Future] = {}
    # A host that can answer one feed per quarter of an hour does not get asked
    # by three of them. Whose turn it is, is decided here rather than left to
    # whichever worker thread reaches the fetcher's lock first -- see
    # `_SLOTS_TAKEN`, and the starvation that cost two of three recall feeds every
    # slot they were ever entitled to.
    contended = _contended_hosts(enabled)
    holders = {host: _turn_holder(host, members).name
               for host, members in contended.items()}
    for spec in enabled:
        pending = _PENDING.get(spec.name)
        if pending is not None:
            # Still in flight from an earlier stage, turn or no turn: the
            # request exists, the slot is already spent on it, and dropping the
            # future would strand the body it is about to bring back.
            futures[spec.name] = pending
            continue
        host = urlsplit(spec.url).netloc
        if host in contended and holders[host] != spec.name:
            futures[spec.name] = _deferred(spec, host, holders[host])
            continue
        pending = _pool(workers).submit(_poll_one, fetcher, spec, now)
        _PENDING[spec.name] = pending
        futures[spec.name] = pending

    if futures:
        cf.wait(list(futures.values()),
                timeout=max(0.0, deadline - time.monotonic()))

    items: list[NewsItem] = []
    results: dict[str, FetchResult] = {}
    capped: list[str] = []

    for spec in enabled:
        future = futures[spec.name]
        if not future.done():
            # Treated exactly as a not-due source is: we have no fresh answer,
            # so the feed's last parse is replayed and the miss is recorded.
            # Absent is not empty. Nothing is written against health -- the
            # request is still in flight and will record its own outcome when it
            # lands -- because a feed that is merely slow must not be walked
            # towards DEAD by a budget decision this side of the wire.
            capped.append(spec.name)
            results[spec.name] = FetchResult(
                spec.url, _OVER_CAP, None,
                error=f"news stage cap of {cap:.1f}s reached before "
                      f"{spec.name} answered")
            items.extend(_LAST_ITEMS.get(spec.name, ()))
            continue

        _PENDING.pop(spec.name, None)
        host = urlsplit(spec.url).netloc
        members = contended.get(host)
        try:
            result, parsed = future.result()
        except Exception as exc:
            # A cycle never raises, and one feed's parser is not the news stage.
            # This used to be a bare call in the loop, so an exception out of any
            # parser took all sixteen feeds with it.
            log.warning("news: %s raised %s: %s", spec.name, type(exc).__name__, exc)
            results[spec.name] = FetchResult(
                spec.url, 0, None, error=f"{type(exc).__name__}: {exc}")
            items.extend(_LAST_ITEMS.get(spec.name, ()))
            # The turn moves on anyway. Whether the request happened before the
            # raise is not knowable from here, and a feed whose parser always
            # throws would otherwise hold its host's turn for ever -- which is
            # the same starvation this rotation exists to remove, reintroduced
            # through the error path.
            if members is not None and holders[host] == spec.name:
                _turn_moves_on(host)
            continue

        results[spec.name] = result
        # A slot the host actually granted is a slot this feed has had. A
        # not-due skip granted nothing, so the holder keeps its turn and asks
        # again next stage; anything else -- a 200, a 304, a refusal, a
        # timeout -- consumed the opening and hands the turn to the next member.
        if (members is not None and holders[host] == spec.name
                and not result.not_due):
            _turn_moves_on(host)
        if parsed is None:
            # Four cases, one answer. A 304 means "unchanged since you last
            # asked"; a not-due result means we deliberately did not ask,
            # because the host's crawl delay had not elapsed; a failed request
            # is a fact about the host, not about the news; and a 200 that
            # carried no readable records is almost always a truncated or error
            # body, which `_poll_one` has already counted against health. In
            # all four the source's news still exists and replaying it is
            # correct -- writing an error body over the cache made the loss
            # permanent, silent through every following 304 as well.
            #
            # The conditional request is what makes polling sixteen feeds every
            # 60 seconds polite, but dropping the items on a 304 meant a feed's
            # news existed for exactly one cycle and then vanished. Feed
            # cadences run 30 minutes to two days against a 60-second cycle, so
            # nearly every cycle saw an almost empty news list, which starved
            # corroboration and made confidence collapse for reasons that had
            # nothing to do with the news. The failure case is the same lesson
            # reached twice: pr_newswire fails about one request in three
            # (measured 2026-09-08, 18 of 54 requests answered 301 to a target
            # that returns 404), so a cluster lost an origin on a third of
            # cycles and the same story was tradeable on one cycle and not the
            # next.
            items.extend(_LAST_ITEMS.get(spec.name, ()))
            continue

        # A readable body, and what it said replaces what the feed said last.
        #
        # That includes saying nothing of ours. `_poll_one` returns an empty
        # tuple only for a feed that declares `records_in` and only when the
        # body carried records and the filter kept none -- the halt feed on
        # every day Tesla is not halted. This branch used to treat that like an
        # error body and replay the last parse, so a TSLA halt Nasdaq had
        # already dropped was returned on every cycle until a restart cleared
        # `_LAST_ITEMS` (BLIND-RUN-BCD-W2 DS-12). Error bodies no longer reach
        # here; they are the `None` case above.
        _LAST_ITEMS[spec.name] = parsed
        items.extend(parsed)

    if capped:
        log.warning(
            "news stage cap of %.1fs reached; %d of %d feeds replayed their last "
            "parse instead of answering: %s", cap, len(capped), len(enabled),
            ", ".join(capped))
    return _one_row_per_story(items), results


def _one_row_per_story(items: list[NewsItem]) -> list[NewsItem]:
    """Collapse items that are the same story under the same key.

    Ordinarily a no-op: `news_id` is `{feed}:{guid}` for every RSS source, so
    two feeds cannot collide. It exists for the one family that keys on the
    publisher rather than on the feed -- the three NHTSA specs, which are three
    QUERIES against one API and legitimately return the same campaign.

    MEASURED live 2026-09-21, all three recall feeds in one pass:

        nhtsa_model_y  8 + nhtsa_cybertruck 11 + nhtsa_model_3 12  =  31 items
        distinct campaigns                                            29
        campaigns returned by more than one feed                       2

    Without this the news list carries 31 items for 29 recalls, and a cluster
    holding one recall reports ``item_count`` 2 or 3 -- three announcements
    where NHTSA made one. The scorer is not inflated by it (a tier-one item
    forces ``C`` to 1.0 from a single origin whether there are one or three of
    them, which is why this was not urgent), but the count is read by a person
    and it was wrong.

    First occurrence wins, and the order is `enabled`'s, so which of the three
    feeds is credited with a shared campaign is deterministic across cycles and
    across restarts rather than depending on which answered first.
    """
    seen: dict[str, NewsItem] = {}
    for item in items:
        seen.setdefault(str(item.news_id), item)
    return list(seen.values())


@dataclass
class NewsPoller:
    """The news stage, bound to its fetcher and to the budget it must fit in.

    An object rather than the closure it replaces, for one reason: a closure
    hides what it was built with. The engine holds this where it held
    ``get_news``, and ``app.engine.fetch_news.stage_deadline_s`` is now something
    a test can read, so the operator's configured cap is provably the cap the
    trading loop runs on rather than a number that merely exists in DEFAULTS.
    """

    fetcher: Fetcher
    max_workers: int = DEFAULT_NEWS_MAX_CONCURRENCY
    stage_deadline_s: float = DEFAULT_NEWS_STAGE_DEADLINE_S
    specs: list[SourceSpec] | None = None

    def __call__(self, now: dt.datetime) -> list[NewsItem]:
        return self.poll(now=now)[0]

    def poll(self, *, now: dt.datetime | None = None
             ) -> tuple[list[NewsItem], dict[str, FetchResult]]:
        return fetch_news(self.fetcher, self.specs, now=now,
                          max_workers=self.max_workers,
                          stage_deadline_s=self.stage_deadline_s)


# The chain parsers this function can drive on a response body alone. Cboe is
# the only one: parse_nasdaq needs a spot price and the Yahoo client needs its
# own session, and neither input exists here. Both of those sources are reached
# through their own clients in app.py, which do have what they need.
_CHAIN_PARSERS: dict[str, Callable[..., ChainSnapshot]] = {"cboe": parse_cboe}


def fetch_chain(
    fetcher: Fetcher, spec: SourceSpec, *, asof: dt.date | None = None,
    now: dt.datetime | None = None,
) -> ChainSnapshot | None:
    """Fetch and parse one option-chain snapshot, or ``None`` on failure.

    Dispatch is on ``spec.parser``. It used to call ``parse_cboe`` whatever the
    spec said, and app.py walks every enabled chain spec until one answers, so
    the first Cboe outage handed Nasdaq's JSON to the Cboe parser. Nasdaq
    publishes no top-level ``timestamp``, so that is a ``KeyError`` raised
    inside a cycle by the very source that exists to stop Cboe being a single
    point of failure.

    Three outcomes, and they are three different facts about the source:
    a snapshot, ``None`` for "asked and it did not answer usefully", and
    ``SourceNotDue`` for "not asked at all". A host inside its crawl delay is
    the third, and it now yields a snapshot re-parsed from the body that host
    last sent rather than the refusal -- see the comment on that branch for what
    the missing replay cost.
    """
    now = now or dt.datetime.now(dt.UTC)
    if not spec.enabled:
        return None

    parse = _CHAIN_PARSERS.get(spec.parser) if isinstance(spec.parser, str) else None
    if parse is None:
        # Checked before the request, not after: a body this function cannot
        # read is not worth a slot in the host's crawl budget or a share of the
        # 60-second cycle. Returning None with the reason is the honest answer —
        # inventing a spot price to reach parse_nasdaq would mis-solve the
        # implied volatility of every contract in the book.
        log.warning("chain source %s declares parser %r, which fetch_chain cannot "
                    "drive here; no snapshot taken", spec.name, spec.parser)
        return None

    result = fetcher.get(spec.url, source=spec.name, headers=spec.headers, now=now)
    if result.not_due:
        # We chose not to ask, because the host's minimum interval had not
        # elapsed. That is not a verdict on the source, and the caller must not
        # record it as one: a dead *critical* source pins the capability ladder
        # at L2_DEFENSIVE, which cannot open a position, so mislabelling a skip
        # as a failure stops the bot trading entirely.
        #
        # But it is also not "this chain does not exist this cycle", which is
        # what returning nothing made it mean. The standing rule is to skip the
        # source and **replay what it last returned**, and the news path has
        # always done exactly that; the chain path never could, because the body
        # was dropped at the fetch layer.
        #
        # What that cost, measured on the running bot: `cboe_delayed`'s floor is
        # 60 seconds and the cycle is 60 seconds, so the router's cross-check --
        # asking a second source purely to answer "does an independent provider
        # agree" -- was refused by the slot the router's own first request had
        # claimed moments earlier. Whenever the winner is not the source asked
        # first, the check cannot happen at all: `nasdaq_chain` won 410 of the
        # last 410 cycles, `/api/blockers` reported "using nasdaq_chain at 64%
        # quality" with no agreement clause on every one of them, and both
        # sources had answered in the same cycle. `assess_data`'s agreement term
        # therefore sits on its single-source default of 0.85 -- 0.030 off a data
        # score that multiplies every rating and must clear 0.75 to act.
        #
        # Re-parsed at the *current* ingest time rather than replayed as a
        # finished snapshot, which is what keeps this honest. `snapshot_ts` is
        # the payload's own stamp, so `data_age_s` grows on every replay and the
        # staleness gates bind on a replayed book exactly as they bind on a
        # fetched one -- past `max_chain_staleness_s` it is refused upstream,
        # which is where that judgement belongs. Measured: re-parsing Cboe's
        # whole 2.1 MB, 4,720-contract book costs 63 ms, against a 60-second
        # cycle and the HTTP request it replaces.
        # Health is deliberately untouched on this path: a skipped host must not
        # acquire a history, success or failure, for a request nobody sent. This
        # repository has already paid for the mirror image -- a breaker that was
        # skipping Cboe still accrued two failures a cycle, and three failures
        # make a critical source DEAD.
        if result.body is None:
            raise SourceNotDue(spec.name)
        try:
            # Marked, so the caller can tell a replay from an answer. Without it
            # the snapshot is indistinguishable from a fetched one and the health
            # loop records a SUCCESS for a request nobody sent -- exactly what
            # the paragraph above says must not happen.
            return dataclasses.replace(
                parse(result.body, ingest_ts=now, asof=asof), replayed=True)
        except Exception:
            # Nothing was asked, so an unreadable held body is still not a
            # verdict on the source. Raising here would hand the router an
            # exception it records as a failure for a request nobody made --
            # the same mislabel, arriving through a different door.
            log.warning("chain source %s: the held body could not be replayed",
                        spec.name)
            raise SourceNotDue(spec.name) from None
    if not result.ok:
        return None
    snap = parse(result.body, ingest_ts=now, asof=asof)
    if (health := fetcher.registry.sources.get(spec.name)) is not None:
        health.record_success(now, content_ts=snap.snapshot_ts)
    return snap
