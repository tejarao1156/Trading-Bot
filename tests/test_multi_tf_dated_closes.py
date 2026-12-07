"""G-B: ``StockAnalysisBarClient.dated_closes`` (6 Dec 2026).

The method gives the (Eastern date, close) pairs of the daily history the client ALREADY
fetched. It must not add a request: the bot asks the vendor once an hour for the closes
(``get_regime``) and this method reads what that one request brought back.
"""
import datetime as dt
import re

import httpx
import pytest
import respx

from tbot.data.bars import StockAnalysisBarClient
from tbot.data.fetch import BOT_USER_AGENT
from tbot.market_calendar import ET

DAILY_HOST = "https://stockanalysis.com/api/symbol/s/"
MIDDAY_0923 = dt.datetime(2026, 9, 23, 12, 0, tzinfo=ET)

# Verbatim values of the live capture of 23 Sep 2026 (the same rows as test_bars_vendor_shapes).
LIVE_ROWS = [
    {"t": "2026-09-22", "o": 379.069, "h": 380.42, "l": 372.88, "c": 378.9},
    {"t": "2026-09-21", "o": 371.635, "h": 378.36, "l": 371.07, "c": 375.3},
    {"t": "2026-09-18", "o": 369, "h": 370.9, "l": 360.751, "c": 364.27},
    {"t": "2026-09-17", "o": 367.48, "h": 374.12, "l": 363.22, "c": 366.2},
]
LIVE_DATED = [(dt.date(2026, 9, 17), 366.2), (dt.date(2026, 9, 18), 364.27),
              (dt.date(2026, 9, 21), 375.3), (dt.date(2026, 9, 22), 378.9)]


def _mock(body, status=200):
    return respx.get(url__startswith=DAILY_HOST).mock(
        return_value=httpx.Response(status, json=body))


@respx.mock
def test_the_dated_closes_sent_a_request():
    """The one request is closes(). dated_closes() sends none, before or after it."""
    route = _mock({"status": 200, "data": LIVE_ROWS})
    client = StockAnalysisBarClient()
    assert client.dated_closes() == [] and route.call_count == 0
    assert client.closes("TSLA", now=MIDDAY_0923) == [c for _, c in LIVE_DATED]
    assert route.call_count == 1
    for _ in range(5):
        assert client.dated_closes() == LIVE_DATED
    assert route.call_count == 1


@respx.mock
def test_the_dated_closes_are_the_rows_of_the_same_read():
    _mock({"status": 200, "data": list(reversed(LIVE_ROWS))})          # oldest-first body
    client = StockAnalysisBarClient()
    got = client.closes("TSLA", now=MIDDAY_0923)
    dated = client.dated_closes()
    assert dated == LIVE_DATED                                    # oldest first, by date
    assert [c for _, c in dated] == got
    assert all(isinstance(d, dt.date) and not isinstance(d, dt.datetime) for d, _ in dated)


@respx.mock
def test_a_failed_read_left_the_old_dates_beside_an_empty_series():
    route = _mock({"status": 200, "data": LIVE_ROWS})
    client = StockAnalysisBarClient()
    assert client.closes("TSLA", now=MIDDAY_0923)
    assert client.dated_closes() == LIVE_DATED
    route.mock(return_value=httpx.Response(500, json={}))
    assert client.closes("TSLA", now=MIDDAY_0923 + dt.timedelta(hours=1)) == []
    assert client.dated_closes() == []


@respx.mock
def test_a_stale_series_was_refused_for_closes_and_kept_for_the_dates():
    """closes() refuses a stalled feed (REST-34). The dates of a refused read are refused too."""
    _mock({"status": 200, "data": LIVE_ROWS[3:]})
    client = StockAnalysisBarClient()
    assert client.closes("TSLA", now=MIDDAY_0923) == []
    assert client.dated_closes() == []


@respx.mock
def test_a_naive_clock_cleared_nothing_and_raised():
    _mock({"status": 200, "data": LIVE_ROWS})
    client = StockAnalysisBarClient()
    with pytest.raises(ValueError):
        client.closes("TSLA", now=dt.datetime(2026, 9, 23, 12, 0))
    assert client.dated_closes() == []


@respx.mock
def test_the_dated_closes_cannot_be_edited_through_the_returned_list():
    _mock({"status": 200, "data": LIVE_ROWS})
    client = StockAnalysisBarClient()
    client.closes("TSLA", now=MIDDAY_0923)
    client.dated_closes().append((dt.date(2030, 1, 1), 1.0))
    assert client.dated_closes() == LIVE_DATED


@respx.mock
def test_a_row_without_a_readable_date_is_not_in_the_dated_closes():
    rows = [dict(LIVE_ROWS[0]), {"c": 999.0}, {"t": "not a date", "c": 5.0}, *LIVE_ROWS[1:]]
    _mock({"status": 200, "data": rows})
    client = StockAnalysisBarClient()
    client.closes("TSLA", now=MIDDAY_0923)
    assert client.dated_closes() == LIVE_DATED


@respx.mock
def test_a_request_carried_the_operators_identity():
    route = _mock({"status": 200, "data": LIVE_ROWS})
    client = StockAnalysisBarClient()
    client.closes("TSLA", now=MIDDAY_0923)
    client.dated_closes()
    req = route.calls.last.request
    assert req.headers["user-agent"] == BOT_USER_AGENT
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
    blob = " ".join([str(req.url), *[f"{k}={v}" for k, v in req.headers.items()]])
    assert not email.search(blob)
    assert "authorization" not in req.headers and "cookie" not in req.headers
