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
* **Nothing retries blindly.** Backoff is bounded and honours ``Retry-After``.
* **More than one thread may be in here at once.** The news stage polls its feeds
  concurrently, so every shared dict and the breaker are serialised by one lock
  that is never held across a socket read or a sleep. ``httpx.Client`` is
  documented safe for concurrent requests; the bookkeeping around it was not.
"""

from __future__ import annotations

import datetime as dt
import random
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from tbot.ops.health import CircuitBreaker, SourceRegistry

__all__ = ["DEFAULT_USER_AGENT", "SEC_USER_AGENT", "FetchResult", "Fetcher"]

# One identifying agent for every host. Spoofing a browser is both dishonest and,
# on some sources, an explicit terms violation.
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

DEFAULT_USER_AGENT = (
    "TSLA-PaperBot/0.1 (research; +https://github.com/tejarao1156/Trading-Bot)"
)
# sec.gov requires a declared name and contact or it blocks as an undeclared
# automated tool (EC-94).
SEC_USER_AGENT = "TSLA-PaperBot research aiteam@wybe.ai"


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
    ) -> FetchResult:
        """Fetch one URL, updating health and the breaker.

        Never raises on a network failure. A dead source is a state the system
        handles, not an exception that unwinds a trading cycle.
        """
        now = now or dt.datetime.now(dt.UTC)
        host = urlsplit(url).netloc

        with self._lock:
            health = self.registry.sources.get(source)
            if self.breaker.is_open(host, now):
                if health:
                    health.record_failure(now, f"circuit open for {host}")
                return FetchResult(url, 0, None, error=f"circuit open for {host}")

            entry = self._cache.get(url)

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

        if wait > 0:
            time.sleep(wait)

        last_error = "unknown"
        for attempt in range(self.max_retries + 1):
            started = time.monotonic()
            try:
                resp = self._client.get(url, headers=req_headers)
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.max_retries:
                    self._sleep_backoff(attempt)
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

            if resp.status_code in (429, 503):
                last_error = f"HTTP {resp.status_code}"
                if attempt < self.max_retries:
                    self._sleep_backoff(attempt, resp.headers.get("Retry-After"))
                    continue
                break

            if resp.status_code == 304:
                with self._lock:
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

            if resp.status_code == 200:
                with self._lock:
                    self.breaker.record_success(host)
                    self._cache[url] = _CacheEntry(
                        etag=resp.headers.get("ETag"),
                        last_modified=resp.headers.get("Last-Modified"),
                        body=resp.content,
                    )
                return FetchResult(url, 200, resp.content, elapsed_s=elapsed)

            last_error = f"HTTP {resp.status_code}"
            break

        with self._lock:
            self.breaker.record_failure(host, now)
            if health:
                health.record_failure(now, last_error)
        return FetchResult(url, 0, None, error=last_error)

    # ----------------------------------------------------------------- utils
    def _rate_limit_wait(self, host: str) -> float:
        """Seconds still owed to this host before it may be asked again.

        Caller holds ``self._lock``.
        """
        floor = self._min_interval_s.get(host)
        last = self._last_call.get(host)
        if floor is None or last is None:
            return 0.0
        return max(0.0, floor - (time.monotonic() - last))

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

    def _sleep_backoff(self, attempt: int, retry_after: str | None = None) -> None:
        if retry_after:
            try:
                time.sleep(min(float(retry_after), 30.0))
                return
            except ValueError:
                pass
        # Full jitter, so retries from separate sources do not synchronise.
        time.sleep(random.uniform(0, min(2.0 ** attempt, 8.0)))
