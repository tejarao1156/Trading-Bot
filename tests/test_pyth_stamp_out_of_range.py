"""A Pyth stamp the platform clock cannot represent is an absent vote, not a raise.

Blind audit W2, data-quotes #16 (reproduced): ``parse_pyth`` checked that
``publish_time`` was a positive number and then handed it straight to
``datetime.fromtimestamp``. A stamp of ``1e20`` raised ``OverflowError``
("timestamp out of range for platform time_t"), ``1e12`` raised ``ValueError``
(year past 9999), ``inf`` raised ``OverflowError`` and ``nan`` -- which slips
past ``ts <= 0`` because every comparison with it is false -- raised
``ValueError``. The call sits *after* ``PythSpotClient.fetch``'s ``try``, so the
client broke its own "never raises" contract. ``RotatingSpot.poll`` catches it
today, so no cycle was lost; the fix makes the contract true at the source
rather than leaning on the one caller that happens to be careful.

The other direction is tested too: the live reading still parses and votes.
"""

from __future__ import annotations

import datetime as dt

import httpx
import pytest
import respx

from tbot.data.spot import (
    PYTH_BREAKER_FAILURES,
    PYTH_FEEDS_URL,
    PYTH_HERMES_URL,
    PYTH_TSLA_FEED_ID,
    PythSpotClient,
    parse_pyth,
)

# The live reading measured 2026-09-14 (see tests/test_pyth_spot.py).
STAMP = 1789366038
NOW = dt.datetime(2026, 9, 14, 6, 7, 18, tzinfo=dt.UTC)
KEY = "k" * 44

UNREPRESENTABLE = [1e20, 10**30, 1e12, float("inf"), float("nan")]


def _payload(publish_time):
    return {"parsed": [{
        "id": PYTH_TSLA_FEED_ID,
        "price": {"price": "36049500", "conf": "3000", "expo": -5,
                  "publish_time": publish_time},
    }]}


@pytest.mark.parametrize("stamp", UNREPRESENTABLE,
                         ids=["1e20", "10**30", "1e12", "inf", "nan"])
def test_a_pyth_stamp_outside_the_platform_clock_raised_instead_of_refusing(stamp):
    """Unusable, therefore ``None`` -- the same answer as any other bad stamp."""
    assert parse_pyth(_payload(stamp), feed_id=PYTH_TSLA_FEED_ID) is None


@respx.mock
@pytest.mark.parametrize("stamp", [1e20, 10**30, 1e12],
                         ids=["1e20", "10**30", "1e12"])
def test_pyth_fetch_raised_on_an_out_of_range_stamp_despite_never_raises(stamp):
    """Through the client, over HTTP: the absent vote, not an exception.

    (``inf``/``nan`` are covered at the parser; JSON the client would receive
    cannot be built for them by httpx's strict encoder.)
    """
    respx.get(url__startswith=PYTH_FEEDS_URL).mock(
        return_value=httpx.Response(200, json=[]))
    respx.get(url__startswith=PYTH_HERMES_URL).mock(
        return_value=httpx.Response(200, json=_payload(stamp)))
    client = PythSpotClient(key=KEY)
    assert client.fetch(now=NOW) is None
    # A body the host sent successfully is not a host failure: the breaker
    # must not count it, exactly as for any other unreadable reading.
    assert client._failures == 0


def test_the_range_guard_refused_the_real_pyth_stamp_it_sits_beside():
    """Requirement zero: the guard must not refuse the reading it exists beside.

    The mistakes this catches, each mutation-proven: a guard whose ``return
    None`` escapes its ``except`` and refuses every stamp; a conversion that
    drops ``tz=UTC`` and hands back a naive local time; and the original
    defect, a guard that never fires -- the unrepresentable stamps are parsed
    first, so a raise there fails this test before the real stamp is reached.
    """
    for bad in UNREPRESENTABLE:
        assert parse_pyth(_payload(bad), feed_id=PYTH_TSLA_FEED_ID) is None
    q = parse_pyth(_payload(STAMP), feed_id=PYTH_TSLA_FEED_ID)
    assert q is not None
    assert q.at.tzinfo is not None
    assert q.at == dt.datetime(2026, 9, 14, 6, 7, 18, tzinfo=dt.UTC)
    assert q.price == pytest.approx(360.495)


@respx.mock
def test_a_refused_pyth_stamp_silenced_the_next_real_reading_through_the_client():
    """Requirement zero, through the client: bad stamps cost the next vote nothing.

    One client receives unrepresentable stamps -- at least as many in a row as
    it takes to open the breaker -- then the live reading, which must still
    vote with its own price and stamp. The mistakes this catches, each
    mutation-proven: a guard whose ``return None`` escapes its ``except`` and
    refuses every stamp, and the original defect, a raise out of ``fetch`` on
    the first bad stamp.
    """
    bad = [1e20, 10**30, 1e12]
    assert len(bad) >= PYTH_BREAKER_FAILURES
    respx.get(url__startswith=PYTH_FEEDS_URL).mock(
        return_value=httpx.Response(200, json=[]))
    respx.get(url__startswith=PYTH_HERMES_URL).mock(side_effect=[
        httpx.Response(200, json=_payload(s)) for s in [*bad, STAMP]])
    client = PythSpotClient(key=KEY)
    for _ in bad:
        assert client.fetch(now=NOW) is None
    q = client.fetch(now=NOW)
    assert q is not None
    assert q.price == pytest.approx(360.495)
    assert q.at == NOW
