"""HTTP fetching with health, breakers and conditional requests.

Every external call in the system goes through here, so the politeness rules and
the failure handling live in one place instead of being reimplemented per source.

What this enforces:

* **A conditional request costs nothing.** ETag and Last-Modified are stored per
  URL, so an unchanged feed returns 304 and no body.
* **A 200 is not health.** The caller reports the content timestamp, and the
  registry decides. Two feeds were observed live returning valid XML whose newest
  item was over a year old (EC-25).
* **One slow host cannot stall a cycle.** Every request has a timeout, and a host
  that keeps failing is opened by the breaker for a cooldown (EC-99).
* **Nothing retries blindly.** A retry is a request, so it needs the host's slot
  like any other; ``Retry-After`` is honoured by not asking until then, never by
  sleeping on the caller's thread.
* **More than one thread may be in here at once.** The news stage polls its feeds
  concurrently, so every shared dict and the breaker are serialised by one lock
  that is never held across a socket read or a sleep. ``httpx.Client`` is
  documented safe for concurrent requests; the bookkeeping around it was not.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import logging
import math
import random
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import httpx

from tbot.ops.health import CircuitBreaker, SourceRegistry

log = logging.getLogger(__name__)

__all__ = [
    "BOT_USER_AGENT",
    "BROWSER_COMPATIBLE_USER_AGENT",
    "DEFAULT_USER_AGENT",
    "SEC_USER_AGENT",
    "FetchResult",
    "Fetcher",
]

# A sentinel status, outside the HTTP range, meaning "we did not ask".
_NOT_DUE = -1

# A second sentinel, also outside the HTTP range: we asked, and the stage this
# request belongs to ran out of wall clock before the host answered. Distinct
# from ``_NOT_DUE`` because the two are different facts about the source -- one
# was never asked, the other was asked and has not replied yet -- and health
# must not be told the same story about both.
_OVER_CAP = -2

# The longest a fetch may block to honour a crawl delay. Above this the request
# is skipped instead: a ten-minute delay is a real instruction from the host,
# and the way to honour it is to not ask, not to stop trading for ten minutes.
_MAX_BLOCKING_WAIT_S = 2.0

# Failures in which no HTTP request reached the host. A retry after one of these
# spends none of the host's crawl budget, so it is the one retry that does not
# need a fresh slot. Seen live in the health transition log on 2026-09-23:
# `bing_news` DNS failures and an `electrek` TLS EOF, both `ConnectError`.
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


# A URL that answered 403 is not asked again at once. The first hold is the
# breaker's own cooldown (900 s), and each further 403 doubles it, up to a day:
# the log of 20 Nov 2026 counted 47 to 70 requests to a host that said 403 every
# time (DATA-6). Per URL, never per host: nhtsa has three feeds on one host and
# marketwatch shares one with reuters_business, so a path's 403 says nothing
# about its neighbours. In memory only, so a restart (06:00 daily) asks afresh.
FORBIDDEN_HOLD_BASE_S = 900.0
FORBIDDEN_HOLD_CAP_S = 86_400.0
# The tier-one wires (`news.TIER1`: halts, 8-K, NHTSA) are the feeds that matter inside a session, so
# their FIRST hold is shorter and doubles to the same cap: after one transient 403 they are asked again
# in two minutes, not fifteen, and a feed that keeps saying 403 reads DEAD at minute 6, not 45 (review
# D8). The caller names the base (`get(..., forbidden_hold_s=...)`); this module does not know tiers.
TIER_ONE_FORBIDDEN_HOLD_S = 120.0

# Hops that say "this address has moved for good". 302 and 307 are temporary and
# are never adopted.
_PERMANENT_REDIRECTS = (301, 308)


class _DeadlineExceeded(Exception):
    """The body did not finish arriving inside the attempt's wall clock."""


def _loggable_url(url: str) -> str:
    """The form of a URL a log line may carry: scheme, host and path.

    The query string is where a feed puts its key (``.../foolwatch?apikey=...``, the adopted
    target of DATA-6, was written to the log at every adoption), so it is left out, with any
    user-info and any fragment. A URL that cannot be read is named as unreadable and not echoed.
    Only the log line changes: the request, the adoption and the cache key keep the full URL.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<unreadable url>"
    host = parts.netloc.rpartition("@")[2]
    # `urlsplit` leaves ";key=value" path parameters in the path, and a token can ride there too.
    return urlunsplit((parts.scheme, host, parts.path.split(";")[0], "", ""))


_URL_IN_TEXT = re.compile(r"""https?://[^\s"'<>]+""")


def _redact_urls(text: str) -> str:
    """``text`` with every URL in it reduced to what :func:`_loggable_url` allows: scheme, host and path
    (no query, user-info, fragment or ``;key=value`` path parameter). The one sanitiser, shared by this
    module's own log lines and the ``httpx`` filter below, so the two cannot disagree."""
    return _URL_IN_TEXT.sub(lambda found: _loggable_url(found.group(0)), text)


class _RedactQueryFilter(logging.Filter):
    """Reduces every URL in a log record to scheme, host and path (DATA-8 review S3 and the verifier's note 4,
    21 Nov 2026), with the same sanitiser as :func:`_loggable_url`.

    ``httpx`` logs every request it makes at INFO on its OWN logger, with the whole URL:
    ``HTTP Request: GET https://www.fool.com/a/feeds/foolwatch?apikey=... "HTTP/1.1 200 OK"``, on every
    poll of that feed. :func:`_loggable_url` only governs this module's lines. The record is rewritten,
    not dropped: the session check script under ``scripts/`` counts ``HTTP Request:`` lines by host, path and
    status, and ``tests/test_llm_gate_secrets.py`` pins that the bot keeps the line, so setting the
    logger to WARNING would blind both. Never raises, never drops a record."""

    tbot_redacts_queries = True

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            text = record.getMessage()
            if "://" in text:
                clean = _redact_urls(text)
                if clean != text:
                    record.msg, record.args = clean, ()
        except Exception:                     # a logging filter must never break the caller
            pass
        return True


_REDACTED_LOGGERS = ("httpx", "httpcore", "httpcore.http11", "httpcore.http2", "httpcore.connection",
                     "httpcore.proxy", "httpcore.socks")
"""Every logger the installed ``httpx`` and ``httpcore`` emit on. ``httpx`` has one, ``httpcore`` five children
that trace at DEBUG (host and port, the request's method; no URL today). A filter on a parent logger does not
see a child's records, so each is named; ``tests/test_an_adopted_redirect_logged_its_query_string.py`` reads the
installed libraries' source and fails if one emits on a logger that is not in this list."""


def _redact_httpx_queries() -> None:
    """Install :class:`_RedactQueryFilter` on every logger in :data:`_REDACTED_LOGGERS`, once however often
    this module is loaded. A logger-level filter survives ``logging.basicConfig(force=True)``, which replaces
    handlers and not filters, so ``app.configure_logging`` needs no change."""
    for name in _REDACTED_LOGGERS:
        logger = logging.getLogger(name)
        if not any(getattr(f, "tbot_redacts_queries", False) for f in logger.filters):
            logger.addFilter(_RedactQueryFilter())


_redact_httpx_queries()


def _permanent_target(resp: httpx.Response, asked: str) -> str | None:
    """Where ``asked`` has moved to for good, or ``None``.

    Only when the response is a 200, every hop on the way was a permanent
    redirect (301 or 308), and the target is on the same host: the per-host
    crawl floors are keyed by host, so an address on another host would be asked
    with no floor at all.
    """
    if resp.status_code != 200 or not resp.history:
        return None
    if any(hop.status_code not in _PERMANENT_REDIRECTS for hop in resp.history):
        return None
    target = str(resp.url)
    if urlsplit(target).netloc != urlsplit(asked).netloc:
        return None
    return target


def _retry_after_s(value: str | None) -> float | None:
    """Seconds a ``Retry-After`` header asks for, or ``None`` when it says nothing.

    Both forms RFC 9110 section 10.2.3 defines: delay-seconds, and an HTTP-date.
    The date form used to fail ``float()`` and fall through to jitter, so a host
    that named a time was asked again a second later. A header that is neither
    is unknown, and unknown is not a number: ``None``, and the caller behaves as
    though no header was sent. A date without a zone is refused rather than
    guessed at, and a time already past is zero.
    """
    if not value:
        return None
    text = value.strip()
    try:
        secs = float(text)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None or when.tzinfo is None:
            return None
        secs = (when - dt.datetime.now(dt.UTC)).total_seconds()
    if not math.isfinite(secs):
        return None
    return max(0.0, secs)


BOT_USER_AGENT = "TSLA-PaperBot/0.1 (research)"
"""The one agent string every outbound client sends unless a host needs another.

**It names a product and nobody else.** CLAUDE.md: "Outbound requests carry no
identity. No email address, name, account id or other personal identifier goes
into a User-Agent, URL, header or payload sent to a third party." The agent used
to carry the operator's email (stockanalysis, Pyth (removed 26 Nov 2026), Treasury, sec.gov, Tesla IR)
or a repository URL naming the operator's GitHub account (about sixteen news
publishers), and OpenRouter was sent the same URL as its referer.

Measured on 2026-10-03 (01:35-01:36 ET), one GET per host, nothing identifying
sent. The research note that held the table is deleted once a task merges, so
the table is here::

    host(s)                                       project agent       neutral Mozilla agent
    sec_edgar, cnbc, marketwatch, seeking_alpha,  200                 200
      electrek, teslarati, investing_com,
      benzinga, pr_newswire, inside_evs,
      cleantechnica, not_a_tesla_app, motley_fool,
      stocktwits, nasdaq_halts, nhtsa (3),
      ir_tesla, stockanalysis_quote, pyth_hermes (removed 26 Nov 2026),
      treasury_rates
    globe_newswire                                200                 000 (reset)
    bing_news                                     200, 361 B HTML     200, 1,666 B RSS

So this string is answered 200 by all 24 endpoints the bot uses, with one
exception, ``bing_news``, which answers it with a 361-byte HTML page instead of
RSS. That host carries :data:`BROWSER_COMPATIBLE_USER_AGENT` on its spec.

Do not put a code-hosting domain in here. ir.tesla.com's edge answers any agent
naming github.com or gitlab.com with HTTP 403 (``sources.py`` holds the
measurements), and a domain is an identifier besides.
"""

BROWSER_COMPATIBLE_USER_AGENT = "Mozilla/5.0 (compatible; research-check)"
"""For the host that answers the project-name agent with something other than a feed.

Measured 2026-10-03: ``bing_news`` returns RSS (1,666 bytes) for this and an HTML
page (361 bytes) for :data:`BOT_USER_AGENT`. The opposite failure exists too:
``globe_newswire`` resets the connection (HTTP/2 INTERNAL_ERROR) for this string
and serves the project-name agent in full, which is why this is a per-host
exception on the spec and never the default.

It declares itself ``compatible; research-check``. It names no person and does
not claim to be a particular browser build.
"""

DEFAULT_USER_AGENT = BOT_USER_AGENT
# The two names below are kept because importers use them. sec.gov asks automated
# tools to declare a contact address; CLAUDE.md forbids putting one in any
# outbound request, and the rule outranks the request. Measured 2026-10-03:
# data.sec.gov answers the identity-free agent with 200 (27,369 bytes of JSON).
# If it ever refuses, the sec_edgar source degrades visibly in /api/health and
# the news stage records the failure; the cycle never raises.
SEC_USER_AGENT = BOT_USER_AGENT


@dataclass(frozen=True, slots=True)
class FetchResult:
    url: str
    status: int
    body: bytes | None
    from_cache: bool = False
    elapsed_s: float = 0.0
    error: str | None = None

    @property
    def ok(self) -> bool:
        """A usable body, whether freshly sent or replayed from a 304.

        304 counts: the source answered, and it said the content we already hold
        is still current. Treating that as a failure is how a healthy feed reads
        as an outage on every cycle after the first.
        """
        return self.status in (200, 304) and self.body is not None

    @property
    def unchanged(self) -> bool:
        """304: the source is alive and has nothing new. Not a failure."""
        return self.status == 304

    @property
    def not_due(self) -> bool:
        """The host's own crawl delay has not elapsed. Also not a failure.

        Distinct from 304 so health is not misread: nothing was asked, so the
        source has neither answered nor failed.

        ``body`` carries whatever that URL last returned, so a caller can replay
        it -- the same answer a 304 gets, for the same reason. It is ``None``
        only when nothing has ever been held. ``ok`` stays False either way,
        because a body nobody asked for is not an answer; the caller decides
        whether replaying is right for what it is reading.
        """
        return self.status == _NOT_DUE

    @property
    def over_cap(self) -> bool:
        """The stage's wall clock ran out before this host answered.

        Not a failure either, and deliberately not recorded as one: the request
        is still in flight and will record its own outcome against health when
        it lands. What this says is only that the cycle stopped waiting, which
        is a fact about the budget and not about the feed.
        """
        return self.status == _OVER_CAP


@dataclass
class _CacheEntry:
    etag: str | None = None
    last_modified: str | None = None
    body: bytes | None = None
    """The last body this URL actually returned.

    Kept so a 304 can replay it. A conditional request that returns 304 means
    *unchanged*, not empty, and returning an empty body for one made every
    consumer see the source blink out between cycles -- alive on the cycle that
    got the 200, dead on every cycle after it until the cache expired.
    """


@dataclass
class Fetcher:
    """A polite HTTP client shared by every source, and by more than one thread.

    Everything mutable in here is guarded by ``_lock``:

    ==================== ==========================================================
    ``_cache``           ETag, Last-Modified and the last body, per URL
    ``_last_call``       when each host was last asked, and when it may be next
    ``_min_interval_s``  each host's floor between requests
    ``_not_before``      each host's ``Retry-After``, as a monotonic time
    ``breaker``          per-host failure counts and open-until times
    ``registry``         each source's health record
    ==================== ==========================================================

    ``_client`` is deliberately *not* in that list: ``httpx.Client`` is
    documented as safe to share between threads, and holding a lock across a
    socket read would serialise the very thing the news stage polls in parallel.
    So the lock is taken for the bookkeeping before a request and for the
    bookkeeping after it, and never across the request itself or across a sleep.
    """

    registry: SourceRegistry
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    timeout_s: float = 10.0
    max_retries: int = 2
    user_agent: str = DEFAULT_USER_AGENT
    _cache: dict[str, _CacheEntry] = field(default_factory=dict)
    _client: httpx.Client | None = None
    _min_interval_s: dict[str, float] = field(default_factory=dict)
    _last_call: dict[str, float] = field(default_factory=dict)
    _not_before: dict[str, float] = field(default_factory=dict)
    """Per host, the monotonic time a ``Retry-After`` said not to ask before."""
    _adopted: dict[str, str] = field(default_factory=dict)
    """Per URL asked, the address a permanent redirect (301 or 308) led to, and
    that answered 200. Asked directly from then on, for the life of the process:
    the log of 20 Nov 2026 counted 661 to 962 redirects from one feed, each
    followed by the request the redirect pointed at (DATA-6). Same host only, and
    only after the target answered 200: ``pr_newswire`` answers 301 to a target
    that returns 404, and adopting that would turn a flaky feed into a dead one.
    A 4xx from an adopted target drops the adoption, so the original is read
    afresh."""
    _forbidden_until: dict[str, float] = field(default_factory=dict)
    """Per URL, the ``hold_clock`` time before which a 403 says not to ask."""
    _forbidden_count: dict[str, int] = field(default_factory=dict)
    """Per URL, how many 403s in a row. A 200 or a 304 clears it."""
    hold_clock: Callable[[], float] = time.monotonic
    _tls: threading.local = field(default_factory=threading.local,
                                  compare=False, repr=False)
    """Where ``_send`` leaves the permanent redirect it saw for the request this
    thread is making. ``_send``'s signature and return shape are fixed (tests
    replace it), so the target travels beside the result, never in it."""
    _lock: threading.RLock = field(default_factory=threading.RLock,
                                   compare=False, repr=False)

    def __post_init__(self) -> None:
        if self._client is None:
            self._client = httpx.Client(
                timeout=self.timeout_s,
                follow_redirects=True,
                headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip"},
            )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def set_rate_limit(self, host: str, min_interval_s: float) -> None:
        """Per-host floor between requests, so one source cannot be hammered."""
        with self._lock:
            self._min_interval_s[host] = min_interval_s

    def record_content(self, source: str, now: dt.datetime,
                       content_ts: dt.datetime | None) -> None:
        """Record what a parsed body actually said, under the fetch's own lock.

        A 200 is not health -- the content timestamp is -- so the caller reports
        it once it has read the body. It goes through here rather than through
        ``registry.sources[...].record_success`` directly because the parse may
        be running on a news worker thread, and a ``SourceHealth`` is a plain
        mutable record that nothing else serialises.

        **``content_ts is None`` here means the parse produced nothing usable**,
        and that is a measurement rather than an inference. This is only ever
        called on a fresh body -- never on a 304, a not-due skip or a failure --
        and its one caller passes
        ``max((i.published_ts for i in parsed if i.published_ts), default=None)``.
        So ``None`` says: of everything in this body, not one item carried a
        publication time. An item with no time is dropped by ``cluster_items``
        before it can corroborate anything, so zero *timestamped* items and zero
        items that reach the trading path are the same number.

        That is the second half of "a 200 response is not health", and it was
        missing: ``bing_news`` returns 200 with 662 bytes and zero items, and
        every one of those polls was recorded as an unqualified success.
        """
        with self._lock:
            if (health := self.registry.sources.get(source)) is not None:
                health.record_success(now, content_ts=content_ts,
                                      usable=content_ts is not None)

    def record_unusable(self, source: str, now: dt.datetime, detail: str) -> None:
        """Record a 200 whose body carried nothing readable, as a failure.

        The counterpart to `record_content`, and it exists for the same reason:
        the caller is the only one that can tell, because only the caller has
        read the body, and it may be doing so on a news worker thread.

        **A 200 is not health.** Measured 2026-09-20, `bing_news` supplies 91%
        of this bot's news corpus, and the whole of the health check it passed
        was "the request did not fail" -- so a 200 carrying an empty channel
        would read HEALTHY for as long as it kept happening.

        The other example once given here -- "one request in 35 to the Nasdaq
        halt feed answered 200 with a 212-byte body" -- is one author's count
        and has NOT been reproduced: 1 of 1 and 8 of 8 later polls carried
        items, and neither attempt repeated the run 35 times. Withdrawn as
        evidence, kept as a possibility. The bing_news reading stands on its
        own and is what this method is for.

        **How many empty bodies make an outage is not decided here.** The
        caller counts them; `sources.EMPTY_BODY_TOLERANCE` says why, and what
        one premature call to this method costs on the trading path.
        """
        with self._lock:
            if (health := self.registry.sources.get(source)) is not None:
                health.record_failure(now, detail)

    # ------------------------------------------------------------------ core
    def get(
        self,
        url: str,
        *,
        source: str,
        headers: dict[str, str] | None = None,
        now: dt.datetime | None = None,
        conditional: bool = True,
        forbidden_hold_s: float | None = None,
    ) -> FetchResult:
        """Fetch one URL, updating health and the breaker.

        ``forbidden_hold_s`` is the first hold after a 403 for THIS call's URL
        (default :data:`FORBIDDEN_HOLD_BASE_S`); each further 403 in a row doubles it.

        Never raises on a network failure. A dead source is a state the system
        handles, not an exception that unwinds a trading cycle.
        """
        now = now or dt.datetime.now(dt.UTC)
        host = urlsplit(url).netloc

        with self._lock:
            health = self.registry.sources.get(source)
            entry = self._cache.get(url)

            # An open breaker is a request NOT SENT, and it is answered exactly
            # as a crawl delay is: a not-due skip carrying the last body.
            #
            # It used to call `health.record_failure` and return status 0, so
            # for the whole 900-second cooldown every stage wrote an attempt, an
            # error and a consecutive failure for a request nobody made.
            # Measured (audit DS-5): a feed answering 500, fifteen one-minute
            # stages, three requests reached the transport and the record read
            # consecutive_failures=15, errors_1h=15, attempts_1h=15. `app._cboe`
            # already sidesteps this for the chain for the reason it gives -- "a
            # skipped host must not acquire a failure history for requests
            # nobody made" -- and every other caller walked straight into it.
            #
            # Nothing is made to look better by this. The failures that OPENED
            # the breaker were real and stay on the record, so the source reads
            # DEGRADED or DEAD through the cooldown exactly as it did when it
            # last answered; what stops is only the invention of new ones. The
            # detail says why the source is not being asked, so the page is not
            # left showing a bare "HTTP 500" with no sign that nothing is sent.
            if self.breaker.is_open(host, now):
                why = f"circuit open for {host}"
                if health is not None and not health.detail.startswith(why):
                    health.detail = (f"{why}; last error: {health.detail}"
                                     if health.detail else why)
                replay = entry.body if entry else None
                return FetchResult(url, _NOT_DUE, replay,
                                   from_cache=replay is not None, error=why)

            # A URL that answered 403 is not asked again until its hold ends.
            # Answered as a failed request that sent nothing (status 0, no new
            # failure recorded), not as a not-due skip: a not-due result keeps a
            # contended host's turn (`fetch_news`), and one forbidden feed would
            # then hold the slot that its neighbours on the host are owed.
            held_until = self._forbidden_until.get(url)
            if held_until is not None:
                left = held_until - self.hold_clock()
                if left > 0:
                    replay = entry.body if entry else None
                    return FetchResult(
                        url, 0, replay, from_cache=replay is not None,
                        error=f"HTTP 403 from {host}; not asked again for "
                              f"{left:.0f}s")

            # A host whose crawl delay has not elapsed is skipped, not waited on
            # -- and the body it last returned is handed back with the skip.
            #
            # It used to be handed back as ``None``, which made this branch say
            # "this source does not exist right now" when what it means is
            # "nothing was asked, so nothing has changed". `_claim_slot` below
            # already states the contract -- "anything above the threshold is
            # skipped and the caller replays what that source last returned,
            # exactly as it already does for a 304" -- and that was true of the
            # news path, which keeps its parsed items, and false here, because
            # no caller was given anything to replay.
            #
            # Measured cost of the omission: `cboe_delayed` declares a 60-second
            # floor and the cycle is 60 seconds, so the chain router's
            # cross-check -- which asks a second source purely to answer "does an
            # independent provider agree" -- was refused by the slot the router's
            # own first request had claimed seconds earlier. Measured on the
            # running bot: 410 of the last 410 cycles carried no agreement at
            # all, so `assess_data`'s agreement term sat on its single-source
            # default of 0.85 -- 0.030 off a data score that multiplies every
            # rating and must clear 0.75 for the bot to act.
            #
            # `ok` stays False: a replay is not an answer, and a caller that has
            # not decided what to do with one must keep treating this as a skip.
            wait = self._claim_slot(host)
            if wait is None:
                replay = entry.body if entry else None
                return FetchResult(url, _NOT_DUE, replay,
                                   from_cache=replay is not None)

            req_headers = dict(headers or {})
            if conditional and entry:
                if entry.etag:
                    req_headers["If-None-Match"] = entry.etag
                if entry.last_modified:
                    req_headers["If-Modified-Since"] = entry.last_modified
            # Snapshotted here, inside the lock, so the 304 branch below replays
            # the body this request was conditional *on* rather than whatever
            # another thread has since written into the cache. Taken whether or
            # not the request is conditional, because an unconditional request
            # that is answered 304 anyway still means "unchanged, not empty" --
            # and reading `entry` outside the walrus it used to be bound by was
            # a NameError waiting for the first server to do that.
            cached_body = entry.body if entry else None
            # The address actually asked: the one a permanent redirect led to,
            # when one was adopted. Everything else here stays keyed on `url`.
            request_url = self._adopted.get(url, url)

        if wait > 0:
            time.sleep(wait)

        last_error = "unknown"
        for attempt in range(self.max_retries + 1):
            started = time.monotonic()
            self._tls.redirect = None
            try:
                status, resp_headers, content = self._send(
                    request_url, req_headers, deadline=started + self.timeout_s)
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.max_retries and self._may_retry(
                        host, attempt, reached_host=not isinstance(exc, _NOT_SENT)):
                    continue
                break

            elapsed = time.monotonic() - started
            with self._lock:
                # `max`, not a bare assignment. `_claim_slot` writes the time a
                # request *will* be sent, so a response landing now may be from
                # a request that started BEFORE a later claim -- and overwriting
                # with the current instant moved the host's clock BACKWARDS over
                # a live claim, releasing a slot another thread was already
                # waiting on.
                #
                # Reproduced on one host with a 2.0s floor and three requests:
                # A fires and claims 0.0; B claims 2.0 and sleeps; A's response
                # at 0.3 erased B's claim; C then claimed 2.30 and fired 0.30s
                # behind B -- a 0.303s gap against a declared 2.0s floor.
                #
                # Latent while the sixteen enabled feeds sit on distinct hosts,
                # but the claim exists precisely for the shared-host case:
                # `marketwatch` and `reuters_business` are both on
                # feeds.content.dowjones.io. Being impolite to a source is how
                # this project loses one.
                self._last_call[host] = max(
                    self._last_call.get(host, 0.0), time.monotonic())

            if status in (429, 503):
                last_error = f"HTTP {status}"
                # Honoured by not asking, never by waiting. This used to sleep
                # min(Retry-After, 30) on the caller's thread before each of two
                # retries -- 60 s of the trading loop for one `Retry-After: 120`
                # from the chain host, which `Engine.tick` fetches in line
                # (audit DS-3) -- and then asked again on the next cycle anyway.
                # Now the host's own time goes in as a floor, every get() before
                # it is a not-due skip that replays the last body, and the retry
                # below is refused by the same slot claim unless the wait fits
                # inside the blocking allowance a crawl delay already gets.
                self._hold_off(host, _retry_after_s(resp_headers.get("Retry-After")))
                if attempt < self.max_retries and self._may_retry(
                        host, attempt, reached_host=True):
                    continue
                break

            if status == 304:
                with self._lock:
                    self._forgive(url)
                    self.breaker.record_success(host)
                    # A 304 means alive with nothing new; the caller keeps its
                    # prior content timestamp rather than being marked stale.
                    if health:
                        health.record_success(now)
                # Replay the body we already have. Without this the chain
                # source Cboe -- which serves a long cache window -- answered
                # once and then read as "no data" on every subsequent cycle,
                # so the router treated a perfectly healthy feed as failed and
                # the bot's only reliable chain flickered in and out.
                #
                # Replaying does not make stale data look fresh: the age comes
                # from the timestamp inside the payload, so a replayed body is
                # correctly reported as older each time it is served.
                return FetchResult(url, 304, cached_body,
                                   from_cache=True, elapsed_s=elapsed)

            if status == 200:
                with self._lock:
                    self._forgive(url)
                    self.breaker.record_success(host)
                    self._cache[url] = _CacheEntry(
                        etag=resp_headers.get("ETag"),
                        last_modified=resp_headers.get("Last-Modified"),
                        body=content,
                    )
                    moved_to = getattr(self._tls, "redirect", None)
                    if moved_to and moved_to != request_url:
                        self._adopted[url] = moved_to
                        log.info("fetch: %s moved permanently to %s and that "
                                 "answered 200; asking it directly for the rest "
                                 "of this run", _loggable_url(url),
                                 _loggable_url(moved_to))
                return FetchResult(url, 200, content, elapsed_s=elapsed)

            last_error = f"HTTP {status}"
            if request_url != url and 400 <= status < 500 and status != 429:
                # An adopted target that says no is not where the feed lives any
                # more: forget it, and the next poll reads the redirect afresh.
                with self._lock:
                    self._adopted.pop(url, None)
            if status == 403:
                self._forbid(url, forbidden_hold_s)
            break

        with self._lock:
            self.breaker.record_failure(host, now)
            if health:
                health.record_failure(now, last_error)
        return FetchResult(url, 0, None, error=last_error)

    # ----------------------------------------------------------------- utils
    def _forbid(self, url: str, base_s: float | None = None) -> None:
        """A 403: do not ask this URL again for a while, longer each time."""
        base = FORBIDDEN_HOLD_BASE_S if not base_s or base_s <= 0 else float(base_s)
        with self._lock:
            n = self._forbidden_count.get(url, 0) + 1
            self._forbidden_count[url] = n
            hold = min(base * 2.0 ** min(n - 1, 16), FORBIDDEN_HOLD_CAP_S)
            self._forbidden_until[url] = self.hold_clock() + hold
        log.warning("fetch: %s answered 403 (number %d in a row); not asked "
                    "again for %.0fs", _loggable_url(url), n, hold)

    def _forgive(self, url: str) -> None:
        """Any answer that is not a 403 ends the hold. Caller holds the lock."""
        self._forbidden_count.pop(url, None)
        self._forbidden_until.pop(url, None)

    def _rate_limit_wait(self, host: str) -> float:
        """Seconds still owed to this host before it may be asked again.

        Caller holds ``self._lock``.
        """
        now = time.monotonic()
        # A `Retry-After` the host sent is owed exactly like its floor, and the
        # larger of the two decides. See `_hold_off`.
        held = max(0.0, self._not_before.get(host, now) - now)
        floor = self._min_interval_s.get(host)
        last = self._last_call.get(host)
        if floor is None or last is None:
            return held
        return max(held, floor - (now - last), 0.0)

    def _claim_slot(self, host: str) -> float | None:
        """Take this host's next request slot, or ``None`` when it is not due.

        Returns how long the caller must wait before sending -- always at most
        ``_MAX_BLOCKING_WAIT_S``, and usually zero. Caller holds ``self._lock``.

        **Blocking used to be unconditional, and it starved the whole system.**
        CleanTechnica's robots.txt sets ``Crawl-delay: 600``, so honouring it by
        sleeping stopped the trading loop for ten minutes: measured on the live
        service, 8 of 22 cycles took 601-602 seconds against a 60-second budget,
        the dashboard reported the bot as not running, and the chain, the news
        and every decision waited on one blog. A polite client that is not yet
        due **skips the request**; anything above the threshold is skipped and
        the caller replays what that source last returned, exactly as it already
        does for a 304.

        The *claim* is what makes the floor hold with more than one thread in
        here. ``_last_call`` used to be written only once a response came back,
        so two feeds sharing a host -- ``marketwatch`` and ``reuters_business``
        both live on feeds.content.dowjones.io -- could both read "due", both
        pass, and both fire inside the same interval. Writing the moment this
        request *will* be sent, before the lock is released, means the second
        thread sees the slot taken. It only ever makes the client politer: the
        interval is then measured from the start of a request rather than the
        end of one, and the post-response write below can only move it later
        still -- it takes a `max` against this claim rather than overwriting
        it, which is what makes that sentence true under concurrency.
        """
        wait = self._rate_limit_wait(host)
        if wait > _MAX_BLOCKING_WAIT_S:
            return None
        self._last_call[host] = time.monotonic() + wait
        return wait

    def _send(self, url: str, headers: dict[str, str], *,
              deadline: float) -> tuple[int, httpx.Headers, bytes | None]:
        """One request, with its body read against a wall-clock deadline.

        ``timeout_s`` is handed to httpx, and httpx applies it to each socket
        phase separately -- connect, every read, every write -- never to the
        request as a whole. So a host that sent a byte inside each read window
        was never timed out: measured (audit DS-4) on a loopback server sending
        12 bytes 0.5 s apart, ``Fetcher(timeout_s=1.0).get()`` returned 200
        after 5.55 s, and nothing stopped it running for as long as the host
        chose to trickle. ``fetch_chain`` is on the trading loop.

        So the body is streamed and the clock is read as each chunk lands. The
        bound is the deadline plus at most one read-phase timeout -- the chunk
        in flight when the deadline passes -- which is finite where it was not.
        A body whose last byte has already arrived is never thrown away for
        arriving late: past the deadline it is refused only while bytes the
        host declared are still owed.

        Only a 200's body is read. Every other status is decided on its status
        line, as it always was.
        """
        with self._client.stream("GET", url, headers=headers) as resp:
            if resp.status_code != 200:
                return resp.status_code, resp.headers, None
            self._tls.redirect = _permanent_target(resp, url)
            chunks: list[bytes] = []
            declared = resp.headers.get("Content-Length", "")
            owed = int(declared) if declared.isdigit() else None
            for chunk in resp.iter_bytes():
                chunks.append(chunk)
                if time.monotonic() > deadline and (
                        owed is None or resp.num_bytes_downloaded < owed):
                    raise _DeadlineExceeded(
                        f"body not complete {self.timeout_s:.1f}s after the "
                        f"request was sent ({resp.num_bytes_downloaded} bytes in)")
            return 200, resp.headers, b"".join(chunks)

    def _hold_off(self, host: str, seconds: float | None) -> None:
        """Do not ask ``host`` again for ``seconds``, as its ``Retry-After`` said.

        Capped at the breaker's cooldown, the longest this client already
        stops asking a host on its own judgement. The header is the host's
        instruction and is honoured, but a day-long value on the critical chain
        source would otherwise hold it out of every cycle until a restart, and
        the floor is in memory only -- a restart forgets it, and the host's next
        429 sets it again.
        """
        if not seconds:
            return
        cap = float(getattr(self.breaker, "cooldown_s", 900.0))
        with self._lock:
            until = time.monotonic() + min(seconds, cap)
            self._not_before[host] = max(self._not_before.get(host, 0.0), until)

    def _may_retry(self, host: str, attempt: int, *, reached_host: bool) -> bool:
        """Whether another attempt may be sent now; sleeps its short wait if so.

        **A retry is a request, and it needs the host's slot like any other.**
        The slot used to be claimed once, before the retry loop, and every
        retry after a timeout, a 429 or a 503 went out 0-2 s later without
        claiming another: with cleantechnica's 600-second floor -- its
        robots.txt ``Crawl-delay: 600`` -- one ``get()`` sent three requests
        (audit DS-14). Every live host has a floor of 30 s or more, so a retry
        of a request the host received is now left to the next cycle, when the
        slot is due.

        ``reached_host=False`` is the exception, and it is kept on purpose: a
        connect-phase failure put no HTTP request in front of the host, so it
        spent none of the host's crawl budget and the attempt it retries still
        holds the slot it claimed. Those are the failures a retry actually
        rescues -- DNS failures and TLS resets are what the live health
        transition log shows -- and dropping them would turn a DNS blip into a recorded
        failure and a DEGRADED source.

        The sleep is never more than ``_MAX_BLOCKING_WAIT_S``: full jitter, so
        retries from separate sources do not synchronise, or the slot's own
        short wait, whichever is longer.
        """
        backoff = random.uniform(0, min(2.0 ** attempt, _MAX_BLOCKING_WAIT_S))
        wait = 0.0
        if reached_host:
            with self._lock:
                claimed = self._claim_slot(host)
            if claimed is None:
                return False
            wait = claimed
        time.sleep(max(wait, backoff))
        return True
