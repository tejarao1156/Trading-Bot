"""A TSLA halt was replayed on every cycle after Nasdaq dropped it from the feed.

For almost every feed an empty parse of a 200 means a truncated or error body,
and `fetch_news` answers it by replaying the last real parse. For a feed that
declares `SourceSpec.records_in`, an empty parse of a body that DID carry
records means something else entirely: "nothing in here is ours". That is the
true reading, and replaying the last parse over it turned a halt that had been
lifted and dropped by Nasdaq into a halt that never ended. Only a process
restart cleared `_LAST_ITEMS`.

Measured by the audit (BLIND-RUN-BCD-W2 DS-12): a TSLA LUDP halt, then four
bodies carrying only another issuer's halt. After five stages the stage still
returned ``nasdaq_halts:TSLA:20260922T141500``.

An unreadable body still replays -- that is a fact about the host, not the
market -- and a 304 still replays, because it means unchanged.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import (
    SourceSpec,
    fetch_news,
    parse_nasdaq_halts,
    records_in_feed,
)
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 22, 14, 20, tzinfo=dt.UTC)
TSLA_ID = "nasdaq_halts:TSLA:20260922T141500"


def _halt(symbol: str, name: str, clock: str) -> str:
    return (f"<item><title>{symbol}</title>"
            f"<pubDate>Tue, 22 Sep 2026 04:00:00 GMT</pubDate>"
            f"<ndaq:HaltDate>09/22/2026</ndaq:HaltDate>"
            f"<ndaq:HaltTime>{clock}</ndaq:HaltTime>"
            f"<ndaq:IssueSymbol>{symbol}</ndaq:IssueSymbol>"
            f"<ndaq:IssueName>{name}</ndaq:IssueName>"
            f"<ndaq:ReasonCode>LUDP</ndaq:ReasonCode></item>")


def _feed(*items: str) -> bytes:
    return ('<?xml version="1.0"?><rss version="2.0" '
            'xmlns:ndaq="http://www.nasdaqtrader.com/"><channel>'
            + "".join(items) + "</channel></rss>").encode()


WITH_TSLA = _feed(_halt("TSLA", "Tesla, Inc. Common Stock", "10:15:00"),
                  _halt("UZX", "Linkage Global Inc", "09:50:00"))
WITHOUT_TSLA = _feed(_halt("UZX", "Linkage Global Inc", "09:50:00"))
NOT_A_FEED = b"<html><head><title>Page Not Available</title></head></html>"

HALTS = SourceSpec("nasdaq_halts", "https://halts.test/rss",
                   parse_nasdaq_halts, expected_gap_s=86_400, sparse=True,
                   min_interval_s=0.0, records_in=records_in_feed)


@pytest.fixture(autouse=True)
def _clean_stage():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()


@pytest.fixture()
def fetcher():
    registry = SourceRegistry()
    registry.register(HALTS.name, critical=False,
                      expected_gap_s=HALTS.expected_gap_s, sparse=True)
    f = Fetcher(registry=registry, max_retries=0)
    yield f
    f.close()


def _serve(bodies):
    """Serve ``bodies`` in order, one per request, each with its own ETag."""
    state = {"i": 0}

    def answer(request):
        i = min(state["i"], len(bodies) - 1)
        state["i"] += 1
        body, status = bodies[i]
        if status == 304:
            return httpx.Response(304, headers={"ETag": f'"e{i - 1}"'})
        return httpx.Response(200, content=body, headers={"ETag": f'"e{i}"'})

    return answer


def _ids(fetcher, n):
    out = []
    for minute in range(n):
        items, _ = fetch_news(fetcher, [HALTS],
                              now=T0 + dt.timedelta(minutes=minute))
        out.append([str(i.news_id) for i in items])
    return out


@respx.mock
def test_a_halt_nasdaq_had_dropped_was_replayed_until_restart(fetcher):
    respx.get(HALTS.url).mock(side_effect=_serve(
        [(WITH_TSLA, 200)] + [(WITHOUT_TSLA, 200)] * 4))
    stages = _ids(fetcher, 5)
    assert stages[0] == [TSLA_ID]
    assert stages[-1] == [], (
        f"Nasdaq stopped listing the halt four polls ago and the stage still "
        f"returned {stages[-1]}")


@respx.mock
def test_an_unchanged_halt_feed_still_replays_the_halt(fetcher):
    """The other direction: a 304 means unchanged, not empty."""
    respx.get(HALTS.url).mock(side_effect=_serve(
        [(WITH_TSLA, 200), (None, 304), (None, 304)]))
    assert _ids(fetcher, 3) == [[TSLA_ID], [TSLA_ID], [TSLA_ID]]


@respx.mock
def test_an_unreadable_halt_body_still_replays_the_halt(fetcher):
    """And an error page is a fact about the host, not about the market."""
    respx.get(HALTS.url).mock(side_effect=_serve(
        [(WITH_TSLA, 200), (NOT_A_FEED, 200)]))
    assert _ids(fetcher, 2) == [[TSLA_ID], [TSLA_ID]]
