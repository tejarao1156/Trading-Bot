"""UI-3: ``/api/intraday``, the one endpoint the Graphs tab needed that did not exist.

The TSLA chart had no series to draw: ``/api/regime`` and ``/api/forecast`` serve
an age and a verdict, never the bars. The endpoint serves the very series the
chart read is built on, cut to the market's own session (Eastern, from the
exchange calendar), and nothing else. Read-only, in memory, cached per published
view; its reader in the page is ``get("/api/intraday")`` (the sibling test
``test_every_endpoint_the_api_serves_has_a_reader_in_the_page`` enforces it).
"""
import datetime as dt

from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.web.api import DashboardState, create_app

NOW = dt.datetime(2026, 10, 1, 11, 0, 30, tzinfo=ET)


def _bar(day, hh, mm, close=355.0):
    ts = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)
    return Bar(ts=ts, open=close, high=close + 0.5, low=close - 0.5, close=close, volume=1000.0)


def _get(client, when=NOW):
    """One request at a frozen instant. Frozen around the REQUEST only: importing
    pydantic under a frozen ``date`` is a metaclass conflict."""
    with freeze_time(when):
        return client.get("/api/intraday").json()


def _client(bars, *, publish=False):
    state = DashboardState()
    state.intraday = BarSeries(symbol="TSLA", interval="5m", bars=bars)
    if publish:
        state.publish_cycle(CycleResult(at=NOW, level=Level.L4_FULL, market_open=True),
                            marks={}, snapshot=None, clusters=[])
    return state, TestClient(create_app(state))


def test_the_intraday_endpoint_served_yesterdays_bars_as_todays():
    today, yday = NOW.date(), dt.date(2026, 9, 30)
    bars = [_bar(yday, 15, 55, 340.0), _bar(today, 9, 25, 349.0),     # yesterday; pre-market
            _bar(today, 9, 30, 350.0), _bar(today, 10, 55, 352.0),
            _bar(today, 16, 5, 351.0)]                                # after the close
    _state, c = _client(bars)
    d = _get(c)
    assert d["available"] is True and d["session_date"] == "2026-10-01"
    assert [b["t"][11:16] for b in d["bars"]] == ["09:30", "10:55"]
    assert [b["c"] for b in d["bars"]] == [350.0, 352.0]
    assert d["session_open"].startswith("2026-10-01T09:30") and d["session_close"].startswith("2026-10-01T16:00")
    assert d["symbol"] == "TSLA" and d["interval"] == "5m"


def test_an_early_close_was_drawn_as_a_full_session():
    """The session's hours come from the exchange calendar: Black Friday closes at
    13:00 and the chart's x axis must end there."""
    black_friday = dt.datetime(2026, 11, 27, 11, 0, 30, tzinfo=ET)
    day = black_friday.date()
    # 12:55 is the last bar of the half day; 13:00, 13:05 and 15:55 are after it. A
    # fixed 16:00 would serve them as part of the session and the chart would draw
    # three more hours of a market that was shut.
    _state, c = _client([_bar(day, 12, 55, 351.0), _bar(day, 13, 0, 352.0),
                         _bar(day, 13, 5, 353.0), _bar(day, 15, 55, 354.0)])
    d = _get(c, black_friday)
    assert d["session_close"].startswith("2026-11-27T13:00"), d["session_close"]
    assert [b["t"][11:16] for b in d["bars"]] == ["12:55"], [b["t"] for b in d["bars"]]
    assert [b["c"] for b in d["bars"]] == [351.0]
    # On an ordinary day the same bars ARE session bars: the cut comes from the calendar.
    thursday = dt.datetime(2026, 11, 25, 11, 0, 30, tzinfo=ET)
    _s2, c2 = _client([_bar(thursday.date(), 12, 55), _bar(thursday.date(), 13, 5),
                       _bar(thursday.date(), 15, 55)])
    assert [b["t"][11:16] for b in _get(c2, thursday)["bars"]] == ["12:55", "13:05", "15:55"]


def test_a_bar_with_no_price_was_served_as_zero():
    bad = Bar(ts=dt.datetime(2026, 10, 1, 10, 0, tzinfo=ET), open=0.0, high=0.0, low=0.0,
              close=float("nan"), volume=0.0)
    _state, c = _client([_bar(NOW.date(), 9, 30), bad])
    d = _get(c)
    assert len(d["bars"]) == 2
    assert d["bars"][1]["c"] is None and d["bars"][1]["o"] is None, "an unpriced bar was served as a number"


def test_no_series_is_unavailable_with_a_reason_not_an_empty_session():
    state = DashboardState()
    state.intraday = None
    d = _get(TestClient(create_app(state)))
    assert d["available"] is False and "no five-minute series" in d["note"]
    assert d.get("last_bar_at") is None and d.get("stale") is None, "an age was invented"
    _s, c = _client([])
    assert _get(c)["available"] is False


def test_a_series_that_ends_before_the_open_serves_no_bars_and_says_when_it_ended():
    _state, c = _client([_bar(dt.date(2026, 9, 30), 15, 55)])
    d = _get(c)
    assert d["available"] is True and d["bars"] == []
    assert d["last_bar_at"].startswith("2026-09-30T15:55") and d["stale"] is True


def test_the_intraday_bars_are_held_once_per_published_view():
    state, c = _client([_bar(NOW.date(), 9, 30)], publish=True)
    first = _get(c)
    assert "intraday" in state._ledger_cache, "the bars are not cached for the published view"
    cached = state._ledger_cache["intraday"][2]
    again = _get(c)
    assert state._ledger_cache["intraday"][2] is cached, "recomputed for the same published view"
    # ...but the AGE is computed per request, never frozen into the cache.
    assert first["last_bar_age_s"] is not None
    later = _get(c, NOW + dt.timedelta(seconds=120))
    assert later["last_bar_age_s"] > again["last_bar_age_s"] + 100
    assert later["bars"] == again["bars"]


def test_the_intraday_cache_served_yesterdays_session_after_the_date_changed():
    """The cache key is (published view, Eastern date). One published view that is
    still the current one when the market date turns over (a loop that has stalled
    overnight, or a read just after the 9:30 boundary of a long-lived view) must
    NOT answer with the date it was first asked on."""
    thu, fri = dt.date(2026, 10, 1), dt.date(2026, 10, 2)
    state, c = _client([_bar(thu, 9, 30, 350.0), _bar(thu, 15, 55, 351.0),
                        _bar(fri, 9, 30, 360.0), _bar(fri, 9, 35, 361.0)], publish=True)
    first = _get(c, NOW)
    assert first["session_date"] == "2026-10-01" and [b["c"] for b in first["bars"]] == [350.0, 351.0]
    assert state._ledger_cache["intraday"][1] == thu, "the cache does not record the date it holds"
    next_day = _get(c, dt.datetime(2026, 10, 2, 9, 40, tzinfo=ET))
    assert next_day["session_date"] == "2026-10-02", "served the previous session's date"
    assert [b["c"] for b in next_day["bars"]] == [360.0, 361.0], "served the previous session's bars"
    assert next_day["session_open"].startswith("2026-10-02T09:30")
    assert state._ledger_cache["intraday"][1] == fri
    # Asked again on the same date and view, the held answer is reused (not recomputed).
    held = state._ledger_cache["intraday"][2]
    _get(c, dt.datetime(2026, 10, 2, 9, 41, tzinfo=ET))
    assert state._ledger_cache["intraday"][2] is held


def test_the_intraday_endpoint_is_read_only():
    app = create_app(DashboardState())
    methods = {m for r in app.routes if getattr(r, "path", "") == "/api/intraday"
               for m in getattr(r, "methods", set())}
    assert methods == {"GET"}


def test_a_weekend_served_fridays_bars_as_todays():
    """No session on a Saturday: no hours, and Friday's bars are not 'today's'."""
    saturday = dt.datetime(2026, 10, 3, 11, 0, 30, tzinfo=ET)
    friday = dt.date(2026, 10, 2)
    _state, c = _client([_bar(friday, 9, 30), _bar(friday, 15, 55)])
    d = _get(c, saturday)
    assert d["available"] is True and d["session_date"] == "2026-10-03"
    assert d["bars"] == [] and d["session_open"] is None and d["session_close"] is None
    assert d["last_bar_at"].startswith("2026-10-02T15:55")
