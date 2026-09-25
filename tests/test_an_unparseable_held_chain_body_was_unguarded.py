"""An unparseable held chain body was unguarded: no test proved that a bad
replay stays a skip.

`fetch_chain`'s not-due branch re-parses the body a host last sent, because a
crawl-delay skip must still let the chain replay exactly as the news path
replays a held item (see
`test_a_replayed_chain_book_that_lost_its_replay_marker.py` for the same
contract on the success side). Nothing was asked of the host, so if that
cached body fails to parse -- truncated, or the vendor's format changed
between the fetch that cached it and the skip that replays it -- the
`except Exception` at the bottom of that branch turns the failure into
`SourceNotDue` rather than letting the raw parse exception escape.

That distinction is not cosmetic once it reaches `ChainRouter.fetch`
(chain_router.py:729-745): a `SourceNotDue` is recorded as `skipped=True`,
never touching health, while any other exception is recorded as a real
failure. Three of those on a critical source push the capability ladder to
L2_DEFENSIVE, which cannot open a position -- for a request nobody actually
sent, on a body nobody actually served this cycle.

Measured by the audit (BLIND-RUN-REST3.json data-sources#16): mutating that
clause from `except Exception` to `except ZeroDivisionError` left a
`json.JSONDecodeError` to propagate straight out of `fetch_chain`, and the
full suite stayed green -- nothing had ever handed the not-due branch a held
body it could not parse.
"""
import datetime as dt
import gzip
import pathlib

import httpx
import pytest
import respx

from tbot.data.chain_router import ChainRouter, SourceNotDue
from tbot.data.fetch import Fetcher
from tbot.data.sources import CHAIN_SOURCES, fetch_chain
from tbot.ops.health import SourceRegistry

CBOE = next(s for s in CHAIN_SOURCES if s.name == "cboe_delayed")
T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)
T1 = T0 + dt.timedelta(seconds=3)
ASOF = dt.date(2026, 9, 3)
BODY = gzip.decompress(
    (pathlib.Path(__file__).parent / "fixtures" / "tsla_chain_20260903.json.gz")
    .read_bytes())
# Truncated, not garbage: this is the shape a real 200 that stopped mid-stream
# takes, and it fails inside `json.loads` exactly the way a vendor format
# change would -- the boundary this test exists to guard is the `except`
# clause's type, not any one way of failing to parse.
UNPARSEABLE_BODY = BODY[: len(BODY) // 2]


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
def test_an_unparseable_held_chain_body_was_unguarded(fetcher):
    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=BODY))
    first = fetch_chain(fetcher, CBOE, asof=ASOF, now=T0)
    assert first is not None, "the seeding fetch must succeed before it is corrupted"

    # The host's floor has not elapsed, so the next call is not-due and must
    # replay the body this host actually sent -- corrupted here to stand in
    # for a body that failed to parse on replay.
    fetcher._cache[CBOE.url].body = UNPARSEABLE_BODY

    with pytest.raises(SourceNotDue):
        fetch_chain(fetcher, CBOE, asof=ASOF, now=T1)


@respx.mock
def test_the_router_records_a_skip_not_a_failure_for_an_unparseable_held_body(
        fetcher):
    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=BODY))
    router = ChainRouter(fetchers=[
        ("cboe_delayed",
         lambda now: fetch_chain(fetcher, CBOE, asof=ASOF, now=now)),
    ], max_age_s=0)
    router.fetch(T0)
    fetcher._cache[CBOE.url].body = UNPARSEABLE_BODY

    replay = router.fetch(T1)

    [attempt] = [a for a in replay.attempts if a.name == "cboe_delayed"]
    assert attempt.skipped is True, (
        "a held body that failed to parse must read as a skip, not a "
        "recorded failure charged to the source's health")
    assert attempt.ok is False
    health = fetcher.registry.sources["cboe_delayed"]
    assert health.consecutive_failures == 0, (
        "nothing was asked of the host this cycle, so its health record must "
        "be untouched by a body it never sent")
