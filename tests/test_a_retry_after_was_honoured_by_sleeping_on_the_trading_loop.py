"""A host that said "come back later" stopped the trading loop to wait for it.

Audit finding DS-3 (BLIND-RUN-BCD-W2 survivor 2). ``Fetcher.get`` honoured a
429/503 ``Retry-After`` by calling ``time.sleep(min(Retry-After, 30))`` before
each of its two retries, on the caller's thread. ``fetch_chain`` runs
synchronously from ``Application.get_chain`` inside ``Engine.tick``, so one
``Retry-After: 120`` from Cboe cost the cycle 60 seconds of sleeping -- exits
included. The triager's probe recorded sleeps of ``[30.0, 30.0]``.

It is the Crawl-delay incident in CLAUDE.md wearing a different header:
"Honour a crawl delay by not asking, never by waiting." A ``Retry-After`` is the
same instruction from the same kind of host, so it gets the same answer -- the
host is not asked again until the time it named, and every get() before then is
a not-due skip that replays what the URL last returned.

The HTTP-date form (RFC 9110 section 10.2.3) was not read at all: ``float()``
failed on it and the code fell through to 0-2 s jitter and asked again.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import types

import httpx
import pytest

import tbot.data.fetch as fetch_mod
from tbot.data.fetch import _MAX_BLOCKING_WAIT_S, Fetcher
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 23, 14, 0, tzinfo=dt.UTC)
URL = "https://cdn.example.test/api/chain.json"


class _Clock:
    """A monotonic clock and a sleep that advances it, so nothing really waits."""

    def __init__(self) -> None:
        self.t = 1_000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


@pytest.fixture()
def clock(monkeypatch):
    c = _Clock()
    fake = types.SimpleNamespace(monotonic=c.monotonic, sleep=c.sleep)
    monkeypatch.setattr(fetch_mod, "time", fake)
    return c


def _fetcher(responses, *, max_retries=2):
    """A fetcher whose transport answers from ``responses`` in order."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        return r() if callable(r) else r

    reg = SourceRegistry()
    reg.register("cboe_delayed", critical=True, expected_gap_s=900)
    f = Fetcher(registry=reg, max_retries=max_retries,
                _client=httpx.Client(transport=httpx.MockTransport(handler)))
    return f, reg.get("cboe_delayed"), calls


def test_a_retry_after_was_honoured_by_sleeping_on_the_trading_loop(clock):
    """The named regression. 429 + ``Retry-After: 120`` must cost no sleep.

    Before the fix this recorded ``[30.0, 30.0]`` -- a minute of the trading
    loop spent waiting on one host -- and then asked the host again on the very
    next cycle anyway.
    """
    f, health, calls = _fetcher(
        [httpx.Response(429, headers={"Retry-After": "120"})])

    r = f.get(URL, source="cboe_delayed", now=T0)

    assert sum(clock.slept) <= _MAX_BLOCKING_WAIT_S, (
        f"slept {clock.slept} on the caller's thread to honour a Retry-After")
    assert len(calls) == 1, "a host that said wait 120 s was asked again at once"
    assert not r.ok and r.error == "HTTP 429"
    # The refusal itself is still a fact about the host, recorded once.
    assert health.consecutive_failures == 1

    # Honoured by not asking: the next cycle skips and says so.
    clock.t += 60
    again = f.get(URL, source="cboe_delayed", now=T0 + dt.timedelta(seconds=60))
    assert again.not_due, "the host's Retry-After was not honoured on the next cycle"
    assert len(calls) == 1
    assert health.consecutive_failures == 1, "a request never sent was recorded"


def test_an_http_date_retry_after_is_read_rather_than_ignored(clock):
    """``Retry-After: <HTTP-date>`` is the other form the RFC defines."""
    when = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=300)
    f, _, calls = _fetcher([httpx.Response(
        503, headers={"Retry-After": email.utils.format_datetime(when, usegmt=True)})])

    f.get(URL, source="cboe_delayed", now=T0)
    assert len(calls) == 1, "the HTTP-date form fell through to jitter and retried"

    clock.t += 120
    assert f.get(URL, source="cboe_delayed", now=T0).not_due
    assert len(calls) == 1


def test_a_retry_after_that_has_elapsed_lets_the_host_be_asked_again(clock):
    """The other direction: the skip ends when the host said it would."""
    f, _, calls = _fetcher([
        httpx.Response(429, headers={"Retry-After": "120"}),
        httpx.Response(200, content=b"{}"),
    ])
    f.get(URL, source="cboe_delayed", now=T0)
    clock.t += 121
    r = f.get(URL, source="cboe_delayed", now=T0 + dt.timedelta(seconds=121))
    assert r.ok and len(calls) == 2


def test_a_short_retry_after_still_gets_its_retry(clock):
    """Requirement zero: a wait inside the blocking allowance is still taken.

    A 1-second ``Retry-After`` on a host with no floor costs one second, the
    same allowance `_claim_slot` already grants a crawl delay, and the retry
    that follows can still rescue the fetch.
    """
    f, health, calls = _fetcher([
        httpx.Response(503, headers={"Retry-After": "1"}),
        httpx.Response(200, content=b"{}"),
    ])
    r = f.get(URL, source="cboe_delayed", now=T0)
    assert r.ok and len(calls) == 2
    assert sum(clock.slept) <= _MAX_BLOCKING_WAIT_S
    assert health.consecutive_failures == 0


def test_an_unreadable_retry_after_is_not_read_as_a_long_wait(clock):
    """Unknown is not a number. A garbage header is treated as absent."""
    f, _, calls = _fetcher([
        httpx.Response(503, headers={"Retry-After": "soon"}),
        httpx.Response(200, content=b"{}"),
    ])
    r = f.get(URL, source="cboe_delayed", now=T0)
    assert r.ok and len(calls) == 2
    assert sum(clock.slept) <= _MAX_BLOCKING_WAIT_S


def test_an_enormous_retry_after_cannot_retire_a_source_for_the_day(clock):
    """Capped at the breaker's cooldown: the longest this client already stops
    asking a host on its own judgement. A day-long header on the critical
    chain source would otherwise hold it out of every cycle until a restart.
    """
    f, _, calls = _fetcher([
        httpx.Response(429, headers={"Retry-After": "86400"}),
        httpx.Response(200, content=b"{}"),
    ])
    f.get(URL, source="cboe_delayed", now=T0)
    clock.t += f.breaker.cooldown_s + 1
    assert f.get(URL, source="cboe_delayed", now=T0).ok
    assert len(calls) == 2
