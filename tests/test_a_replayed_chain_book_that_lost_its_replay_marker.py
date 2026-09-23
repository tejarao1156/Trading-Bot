"""Nothing failed if a replayed chain book stopped saying it was a replay.

`fetch_chain` hands back a book re-parsed from the body a not-due host last
sent, and marks it ``replayed=True``. `ChainRouter` copies the mark onto
`ChainAttempt.replayed`, and the health loop in `app.build` skips any attempt
that carries it -- because a replay is a request nobody sent, and recording it
as a SUCCESS would reset ``consecutive_failures`` on a critical source every
cycle and hide it dying.

The existing tests checked that the field exists, matched the app's guard
through its AST, and confirmed `fetch_chain` itself leaves health alone. None
of them looked at the mark. Measured by the audit (BLIND-RUN-BCD-W2 DS-16):
with ``replayed`` forced to ``False``, 150 targeted tests and the full suite
(3,890) stayed green.
"""
import datetime as dt
import gzip
import pathlib

import httpx
import pytest
import respx

from tbot.data.chain_router import ChainRouter
from tbot.data.fetch import Fetcher
from tbot.data.sources import CHAIN_SOURCES, fetch_chain
from tbot.ops.health import SourceRegistry

CBOE = next(s for s in CHAIN_SOURCES if s.name == "cboe_delayed")
T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)
ASOF = dt.date(2026, 9, 3)
BODY = gzip.decompress(
    (pathlib.Path(__file__).parent / "fixtures" / "tsla_chain_20260903.json.gz")
    .read_bytes())


@pytest.fixture()
def fetcher():
    registry = SourceRegistry()
    for spec in CHAIN_SOURCES:
        registry.register(spec.name, critical=spec.critical,
                          expected_gap_s=spec.expected_gap_s)
    f = Fetcher(registry=registry, max_retries=0)
    f.set_rate_limit("cdn.cboe.com", CBOE.min_interval_s)
    yield f
    f.close()


@respx.mock
def test_a_replayed_chain_book_that_lost_its_replay_marker(fetcher):
    route = respx.get(CBOE.url).mock(
        return_value=httpx.Response(200, content=BODY))
    first = fetch_chain(fetcher, CBOE, asof=ASOF, now=T0)
    again = fetch_chain(fetcher, CBOE, asof=ASOF,
                        now=T0 + dt.timedelta(seconds=3))
    assert len(route.calls) == 1, "the second call must be inside the floor"
    assert first.replayed is False, "a fetched book is not a replay"
    assert again.replayed is True, (
        "a book re-parsed from a held body, with nothing asked of the host, "
        "arrived looking fetched")


@respx.mock
def test_the_router_carries_the_marker_to_the_health_loop(fetcher):
    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=BODY))
    router = ChainRouter(fetchers=[
        ("cboe_delayed",
         lambda now: fetch_chain(fetcher, CBOE, asof=ASOF, now=now)),
    ], max_age_s=0)
    asked = router.fetch(T0)
    replayed = router.fetch(T0 + dt.timedelta(seconds=3))
    [first] = [a for a in asked.attempts if a.name == "cboe_delayed"]
    [again] = [a for a in replayed.attempts if a.name == "cboe_delayed"]
    assert (first.ok, first.replayed) == (True, False)
    assert (again.ok, again.replayed) == (True, True), (
        "the health loop skips only attempts marked replayed; this one would "
        "have been recorded as a success for a request nobody sent")
