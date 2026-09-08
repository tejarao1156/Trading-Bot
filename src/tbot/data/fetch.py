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
"""

from __future__ import annotations

import datetime as dt
import random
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
        """
        return self.status == _NOT_DUE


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
    """A polite HTTP client shared by every source."""

    registry: SourceRegistry
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    timeout_s: float = 10.0
    max_retries: int = 2
    user_agent: str = DEFAULT_USER_AGENT
    _cache: dict[str, _CacheEntry] = field(default_factory=dict)
    _client: httpx.Client | None = None
    _min_interval_s: dict[str, float] = field(default_factory=dict)
    _last_call: dict[str, float] = field(default_factory=dict)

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
        self._min_interval_s[host] = min_interval_s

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
        health = self.registry.sources.get(source)

        if self.breaker.is_open(host, now):
            if health:
                health.record_failure(now, f"circuit open for {host}")
            return FetchResult(url, 0, None, error=f"circuit open for {host}")

        # A host whose crawl delay has not elapsed is skipped, not waited on.
        if self._rate_limit_wait(host) > _MAX_BLOCKING_WAIT_S:
            return FetchResult(url, _NOT_DUE, None)
        self._respect_rate_limit(host)

        req_headers = dict(headers or {})
        if conditional and (entry := self._cache.get(url)):
            if entry.etag:
                req_headers["If-None-Match"] = entry.etag
            if entry.last_modified:
                req_headers["If-Modified-Since"] = entry.last_modified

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
            self._last_call[host] = time.monotonic()

            if resp.status_code in (429, 503):
                last_error = f"HTTP {resp.status_code}"
                if attempt < self.max_retries:
                    self._sleep_backoff(attempt, resp.headers.get("Retry-After"))
                    continue
                break

            if resp.status_code == 304:
                self.breaker.record_success(host)
                # A 304 means alive with nothing new; the caller keeps its prior
                # content timestamp rather than being marked stale.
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
                return FetchResult(url, 304, entry.body if entry else None,
                                   from_cache=True, elapsed_s=elapsed)

            if resp.status_code == 200:
                self.breaker.record_success(host)
                self._cache[url] = _CacheEntry(
                    etag=resp.headers.get("ETag"),
                    last_modified=resp.headers.get("Last-Modified"),
                    body=resp.content,
                )
                return FetchResult(url, 200, resp.content, elapsed_s=elapsed)

            last_error = f"HTTP {resp.status_code}"
            break

        self.breaker.record_failure(host, now)
        if health:
            health.record_failure(now, last_error)
        return FetchResult(url, 0, None, error=last_error)

    # ----------------------------------------------------------------- utils
    def _rate_limit_wait(self, host: str) -> float:
        """Seconds still owed to this host before it may be asked again."""
        floor = self._min_interval_s.get(host)
        last = self._last_call.get(host)
        if floor is None or last is None:
            return 0.0
        return max(0.0, floor - (time.monotonic() - last))

    def _respect_rate_limit(self, host: str) -> None:
        """Sleep only for a delay short enough not to matter.

        Blocking used to be unconditional, and it starved the whole system.
        CleanTechnica's robots.txt sets ``Crawl-delay: 600``, so honouring it by
        sleeping stopped the trading loop for ten minutes: measured on the live
        service, 8 of 22 cycles took 601-602 seconds against a 60-second budget,
        the dashboard reported the bot as not running, and the chain, the news
        and every decision waited on one blog.

        A polite client that is not yet due should **skip the request**, not
        block. Anything above the threshold is skipped and the caller replays
        what that source last returned, which is exactly what it already does
        for a 304.
        """
        wait = self._rate_limit_wait(host)
        if 0 < wait <= _MAX_BLOCKING_WAIT_S:
            time.sleep(wait)

    def _sleep_backoff(self, attempt: int, retry_after: str | None = None) -> None:
        if retry_after:
            try:
                time.sleep(min(float(retry_after), 30.0))
                return
            except ValueError:
                pass
        # Full jitter, so retries from separate sources do not synchronise.
        time.sleep(random.uniform(0, min(2.0 ** attempt, 8.0)))
