"""A retry is a request, and it went to the host without asking for a slot.

Audit finding DS-14 (BLIND-RUN-BCD-W2 survivor 12). ``Fetcher.get`` claimed the
host's slot once, before its retry loop, and every retry after a timeout, a 429
or a 503 fired again 0-2 s later without claiming another. The triager set
cleantechnica's 600-second floor -- its robots.txt ``Crawl-delay: 600`` -- and one
``get()`` sent three requests.

The rule is that a retry needs a slot like any other request. On every live host
that floor is 30 s or more, so a retry of a request the host *received* no longer
happens inside one ``get()``; the next cycle asks, when the slot is due.

What is deliberately still retried is a failure in the **connect phase**
(``ConnectError``, ``ConnectTimeout``, ``PoolTimeout``): no HTTP request reached
the host, so it has spent none of its crawl budget on us. Those are the failures
seen live that a retry can rescue -- ``bing_news`` DNS failures and an
``electrek`` TLS EOF in ``source_health_event`` -- and dropping their retry would
turn a DNS blip into a recorded failure and a DEGRADED source.
"""
from __future__ import annotations

import datetime as dt
import types

import httpx
import pytest

import tbot.data.fetch as fetch_mod
from tbot.data.fetch import Fetcher
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 23, 14, 0, tzinfo=dt.UTC)
HOST = "cleantechnica.com"
URL = f"https://{HOST}/tag/tesla/feed/"


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    """Backoff jitter is irrelevant here, and it must not slow the suite."""
    import time as real_time
    fake = types.SimpleNamespace(monotonic=real_time.monotonic,
                                 sleep=lambda s: None)
    monkeypatch.setattr(fetch_mod, "time", fake)


def _fetcher(outcomes, *, floor: float | None):
    """``outcomes`` are exceptions to raise or responses to return, in order."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        o = outcomes[min(len(calls) - 1, len(outcomes) - 1)]
        if isinstance(o, type) and issubclass(o, Exception):
            raise o("simulated", request=request)
        return o

    reg = SourceRegistry()
    reg.register("cleantechnica", expected_gap_s=224_100, sparse=True)
    f = Fetcher(registry=reg, max_retries=2,
                _client=httpx.Client(transport=httpx.MockTransport(handler)))
    if floor is not None:
        f.set_rate_limit(HOST, floor)
    return f, reg.get("cleantechnica"), calls


def test_retries_ignored_the_hosts_crawl_delay():
    """The named regression: a read timeout against a 600 s floor is one request."""
    f, health, calls = _fetcher([httpx.ReadTimeout], floor=600.0)
    r = f.get(URL, source="cleantechnica", now=T0)
    assert len(calls) == 1, (
        f"{len(calls)} requests inside one get() against a 600 s crawl delay")
    assert not r.ok and "ReadTimeout" in r.error
    assert health.consecutive_failures == 1

    # And the slot that request used is still held.
    assert f.get(URL, source="cleantechnica", now=T0).not_due
    assert len(calls) == 1


def test_a_503_is_not_retried_inside_the_hosts_floor():
    f, _, calls = _fetcher([httpx.Response(503)], floor=600.0)
    f.get(URL, source="cleantechnica", now=T0)
    assert len(calls) == 1


def test_a_request_that_never_reached_the_host_is_still_retried():
    """Requirement zero: a DNS or connect failure spent none of the host's
    crawl budget, so its retry is kept -- and it can still rescue the fetch."""
    f, health, calls = _fetcher(
        [httpx.ConnectError, httpx.Response(200, content=b"<rss/>")], floor=600.0)
    r = f.get(URL, source="cleantechnica", now=T0)
    assert r.ok and len(calls) == 2
    assert health.consecutive_failures == 0


def test_a_host_with_no_floor_still_gets_its_retries():
    """The retry machinery is gated, not removed."""
    f, _, calls = _fetcher(
        [httpx.ReadTimeout, httpx.Response(200, content=b"<rss/>")], floor=None)
    r = f.get(URL, source="cleantechnica", now=T0)
    assert r.ok and len(calls) == 2
