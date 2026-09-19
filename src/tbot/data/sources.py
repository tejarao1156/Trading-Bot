"""Concrete sources: RSS feeds, SEC filings, StockTwits, and the option chain.

Each source declares its own reliability prior, expected cadence and parser. The
registry pattern is taken from TradingAgents (`analyst_execution.py:20-53`):
adding a feed is a table row, not new wiring.

None of these need an API key. The two that do, Reddit and FRED, are declared
here but disabled until credentials arrive, so their absence is visible in the
health panel rather than silently missing.
"""

from __future__ import annotations

import concurrent.futures as cf
import dataclasses
import datetime as dt
import email.utils
import json
import logging
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field

from tbot.data.chain import ChainSnapshot, parse_cboe
from tbot.data.chain_router import SourceNotDue
from tbot.data.fetch import _OVER_CAP, SEC_USER_AGENT, Fetcher, FetchResult
from tbot.data.news import NewsItem, TimestampKind, TimestampPrecision, origin_from_url

log = logging.getLogger(__name__)

__all__ = [
    "CHAIN_SOURCES",
    "DEFAULT_NEWS_MAX_CONCURRENCY",
    "DEFAULT_NEWS_STAGE_DEADLINE_S",
    "NEWS_SOURCES",
    "NewsPoller",
    "SourceSpec",
    "close_news_pool",
    "fetch_chain",
    "fetch_news",
    "parse_rss",
    "parse_stocktwits",
]


def _parse_rfc822(value: str) -> dt.datetime | None:
    """RSS dates arrive with mixed offsets: -0400, GMT, -0700, sometimes ISO."""
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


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


def parse_rss(body: bytes, source: str) -> list[NewsItem]:
    """Parse RSS or Atom into news items.

    A feed that parses to zero items is not an error here. It is reported as
    such and the health layer decides, because a feed can legitimately be quiet.

    The originating publisher comes from the ``<source>`` element where a feed
    emits one and otherwise from the article link, because **no feed emits
    one**: probed 2026-09-09 across every reachable feed in `NEWS_SOURCES`, 0 of
    351 items carried a ``<source>``. Reading only that element meant every
    origin key in the live system was a feed name, so one article delivered by
    two feeds counted as two independent confirmations.
    """
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []

    items: list[NewsItem] = []
    for node in root.findall(".//item"):
        title = (node.findtext("title") or "").strip()
        if not title:
            continue
        published = _parse_rfc822(node.findtext("pubDate") or "")
        link = node.findtext("link")
        guid = node.findtext("guid") or link or title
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
            node.findtext(f"{_ATOM}updated") or node.findtext(f"{_ATOM}published") or ""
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
    for msg in payload.get("messages", []):
        created = msg.get("created_at")
        ts = _parse_rfc822(created) if created else None
        body_text = (msg.get("body") or "").strip()
        if not body_text:
            continue
        items.append(
            NewsItem(
                news_id=f"{source}:{msg.get('id')}",
                source=source,
                title=body_text[:200],
                published_ts=ts,
                origin_domain="stocktwits.com",
                ts_precision=TimestampPrecision.SECOND,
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


# Cadences are the measured **90th-percentile** inter-item gap, not the median.
# Using the median marked Electrek dead during a normal 33-hour quiet spell,
# because its p90 gap is eight times its median. The staleness limit is five
# times this value, so it fires on genuine breakage rather than on a slow news day.
NEWS_SOURCES: list[SourceSpec] = [
    SourceSpec("sec_edgar",
               "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0001318605"
               "&type=8-K&dateb=&owner=include&count=40&output=atom",
               parse_rss, expected_gap_s=1_840_000, min_interval_s=1.0, sparse=True,
               headers={"User-Agent": SEC_USER_AGENT},
               note="tier 1; sparse by nature (median 21 days between 8-Ks), so "
                    "health is request success, not content age"),
    SourceSpec("yahoo_finance",
               "https://feeds.finance.yahoo.com/rss/2.0/headline?s=TSLA&region=US&lang=en-US",
               parse_rss,
               enabled=_yahoo_allowed(), expected_gap_s=1440,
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
               enabled=_yahoo_allowed(), expected_gap_s=1800,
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
]

CHAIN_SOURCES: list[SourceSpec] = [
    # Default. No API key, no account, no terms restriction beyond personal use.
    # Yahoo publishes no greeks, so they are computed from the quoted implied
    # volatility. Cross-checked against Cboe's vendor greeks on the same book:
    # net gamma exposure agreed to within 0.6%.
    SourceSpec("yahoo_chain",
               "https://query1.finance.yahoo.com/v7/finance/options/TSLA",
               parser="yahoo_chain", expected_gap_s=900,
               enabled=_yahoo_allowed(), critical=True,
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
    # a minute at most, with a descriptive user agent, and can be turned off
    # with TBOT_SOURCE_CBOE_ENABLED=false.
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
        enabled=True,
        critical=False,
        note=("Third chain source, added 2026-09-04 after Yahoo began returning "
              "429 on every request and left Cboe as a single point of failure. "
              "No greeks or implied volatility published; both are solved "
              "locally. Cross-checked against Cboe over 2,348 shared contracts: "
              "median mid difference $0.000, implied volatility within 0.3 "
              "points on contracts five or more days out."),
    ),
]


# What each feed last returned, replayed while the feed reports 304. Items carry
# their own publication time, so the recency term retires them naturally rather
# than a cache expiry having to guess when they stop mattering.
_LAST_ITEMS: dict[str, tuple] = {}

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
through its claim rather than through this number. Sixteen feeds are enabled and
today each is on a distinct host (verified 2026-09-16; the only shared pairs in
the table, the two Yahoo feeds and the two Dow Jones feeds, each have a member
disabled).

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


def _poll_one(fetcher: Fetcher, spec: SourceSpec,
              now: dt.datetime) -> tuple[FetchResult, tuple[NewsItem, ...] | None]:
    """Fetch and parse one feed. Runs on a worker thread.

    Returns the fetch result and, when there was a fresh body to read, the items
    parsed out of it. ``None`` for the items means "nothing new to parse" -- not
    due, unchanged, or a failed request -- which the caller answers by replaying
    what that feed last returned.

    Everything this touches on the fetcher is serialised by the fetcher's lock,
    including the health record: ``record_content`` exists so that the content
    timestamp, which can only be known after the parse, is written under the
    same lock as the request that produced it.
    """
    result = fetcher.get(spec.url, source=spec.name, headers=spec.headers, now=now)
    if result.not_due or result.unchanged or not result.ok:
        return result, None
    parsed = spec.parser(result.body, spec.name)
    newest = max((i.published_ts for i in parsed if i.published_ts), default=None)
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

    enabled = [spec for spec in specs if spec.enabled]
    futures: dict[str, cf.Future] = {}
    for spec in enabled:
        pending = _PENDING.get(spec.name)
        if pending is None:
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
            continue

        results[spec.name] = result
        if parsed is None:
            # Three cases, one answer. A 304 means "unchanged since you last
            # asked"; a not-due result means we deliberately did not ask,
            # because the host's crawl delay had not elapsed; a failed request
            # is a fact about the host, not about the news. In all three the
            # source's news still exists and replaying it is correct.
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

        if parsed:
            _LAST_ITEMS[spec.name] = parsed
            items.extend(parsed)
        else:
            # An empty parse is almost always a truncated or error body. Writing
            # it over the cache made the loss permanent -- the feed then stayed
            # silent through every following 304 as well -- so the last real
            # parse is kept and replayed instead. An RSS body carries the
            # source's whole recent window, so a feed that is genuinely quiet
            # republishes the same items and this replays what it would have
            # returned anyway. Health is still told the request succeeded, with
            # no content timestamp, which is what an unreadable body is.
            items.extend(_LAST_ITEMS.get(spec.name, ()))

    if capped:
        log.warning(
            "news stage cap of %.1fs reached; %d of %d feeds replayed their last "
            "parse instead of answering: %s", cap, len(capped), len(enabled),
            ", ".join(capped))
    return items, results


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
