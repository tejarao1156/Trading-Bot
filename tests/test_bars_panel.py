"""WB-E: the Webull bars panel, and the chart read's staleness, decided in SESSION time.

Two mistakes lived here. ``LAST_BAR_STALE_S = 900`` was a flat wall-clock threshold: it called
every bar series stale all evening and all weekend, and it called a one-minute series ten
minutes behind in the session FRESH. And the 3-minute and 10-minute series the bar book records
every cycle had no reader at all.

The fixtures are written by the REAL ``BarBook.record_serve`` -- not by hand -- so a change of
the writer's line shape fails here. The page half runs the real ``renderBars`` out of the
served script in node.

NOT VERIFIED, and not faked: the serve line carries no endpoint delay (it is in the FILE NAME,
``webull-delayed-<date>.jsonl``, which this reader deliberately does not read), so the design's
``test_a_delayed_bar_feed_rendered_as_real_time`` cannot be built from the line. What is
tested instead is the part that can be: a delayed-tier file is not read as the real-time tier.
"""
from __future__ import annotations

import datetime as dt
import html as htmllib
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.storage.bar_book import BarBook
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

INTERVALS = ("1m", "3m", "5m", "10m")
THU = dt.date(2026, 10, 1)
NOON = dt.datetime(2026, 10, 1, 11, 0, 30, tzinfo=ET)       # a session, mid-morning
NIGHT = dt.datetime(2026, 10, 1, 21, 0, 0, tzinfo=ET)       # the same session day, closed
FRI = dt.date(2026, 10, 2)


@pytest.fixture(autouse=True)
def a_clean_environment(monkeypatch):
    import os

    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def at(hh, mm, ss=0, day=THU):
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=ET)


def write_serve(root, cycle_at, newest, *, counts=None, withheld=None, answered=True,
                problem=None, source="webull"):
    """One serve line, written by the real recorder."""
    book = BarBook(root)
    counts, withheld = counts or {}, withheld or {}
    ok = book.record_serve(
        source=source, cycle_at=cycle_at,
        intervals={n: {"newest_final_ts": newest.get(n), "count": counts.get(n, 120),
                       "withheld": withheld.get(n, 0)} for n in INTERVALS},
        request={"asked": True, "count": 400, "answered": answered,
                 "requested_at": cycle_at if answered else None, "problem": problem})
    assert ok, book.last_error
    return book.path_for(source, cycle_at.astimezone(ET).date())


FRESH_AT_11 = {"1m": at(10, 59), "3m": at(10, 57), "5m": at(10, 55), "10m": at(10, 50)}
CLOSE_BARS = {"1m": at(15, 58), "3m": at(15, 57), "5m": at(15, 55), "10m": at(15, 50)}


def _state(root, *, regime=False, bars=None, config=None):
    state = DashboardState(config={"symbol": "TSLA", "data_dir": str(root),
                                   **(config or {})})
    if bars is not None:
        state.intraday = BarSeries(symbol="TSLA", interval="5m", bars=bars)
    if regime:
        state.regime = SimpleNamespace(
            momentum="flat", extension="neutral", rsi=50.0, macd_line=0.0,
            macd_signal=0.0, macd_histogram=0.0, just_crossed=None, bars_used=250,
            describe=lambda: "d", factor=lambda d: (1.0, "neutral"))
    return state


def _regime(state, when, *, publish=False):
    client = TestClient(create_app(state))
    if publish:
        state.publish_cycle(CycleResult(at=when, level=Level.L4_FULL, market_open=True),
                            marks={}, snapshot=None, clusters=[])
    with freeze_time(when):
        return client.get("/api/regime").json()


def _bar(day, hh, mm):
    return Bar(ts=at(hh, mm, day=day), open=355.0, high=355.5, low=354.5, close=355.0,
               volume=1000.0)


def _text(markup):
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _draw(regime_body, tmp_path):
    out = run_page(f"""
      renderBars({js(regime_body)});
      __out = {{html: __els['bars'].innerHTML, asof: __els['bars-asof'].textContent,
                tag: __els['t-bars'].textContent, note: __els['bars-note'].textContent,
                asofCls: __els['bars-asof'].className}};
    """, tmp_path=tmp_path)
    out["text"] = _text(out["html"])
    return out


def _row(drawn, interval):
    m = re.search(rf"<dt>{interval}</dt><dd>(.*?)</dd>", drawn["html"], re.S)
    assert m, f"no {interval} row in {drawn['html']!r}"
    return _text(m.group(1))


# ================================================================ session-time staleness
def test_a_one_minute_series_ten_minutes_behind_rendered_as_fresh(tmp_path):
    """A 1m series whose newest bar closed at 10:50, read at 11:00 in the session, is
    ten minutes behind: more than three of ITS intervals, and fresh under 900 s."""
    write_serve(tmp_path, at(10, 59, 50), {**FRESH_AT_11, "1m": at(10, 49)})
    body = _regime(_state(tmp_path), NOON)["bars"]
    rows = {r["interval"]: r for r in body["intervals"]}
    assert rows["1m"]["stale"] is True, rows["1m"]
    assert 590 <= rows["1m"]["age_s"] <= 640
    assert rows["5m"]["stale"] is False and rows["3m"]["stale"] is False \
        and rows["10m"]["stale"] is False, rows
    drawn = _draw({"bars": body}, tmp_path)
    assert "stale" in _row(drawn, "1m") and "stale" not in _row(drawn, "5m")


def test_a_bar_series_was_called_stale_all_evening_by_a_wall_clock_threshold(tmp_path):
    """A 15:55 bar read at 21:00 ET on a session day is 'market closed', not stale; the same
    bar read the next morning at 11:00 ET is stale. A flat 900 s says the opposite of both."""
    write_serve(tmp_path, at(15, 59, 50), CLOSE_BARS)
    evening = _regime(_state(tmp_path, regime=True, bars=[_bar(THU, 15, 55)]), NIGHT)
    block = evening["bars"]
    assert block["market_closed"] is True
    assert [r["stale"] for r in block["intervals"]] == [False] * 4, block["intervals"]
    # ...the chart read says the same about the same bar, in the keys it always had.
    assert evening["last_bar_at"].startswith("2026-10-01T15:55")
    assert evening["stale"] is False and evening["market_closed"] is True
    assert evening["last_bar_age_s"] > 17_000, "the age is still the plain elapsed time"
    drawn = _draw({"bars": block}, tmp_path)
    assert "market closed" in drawn["text"] and "stale" not in drawn["text"].replace(
        "NOT CURRENT", "")

    morning = at(11, 0, 30, day=FRI)
    next_day = _regime(_state(tmp_path, regime=True, bars=[_bar(THU, 15, 55)]), morning)
    assert next_day["stale"] is True, "the previous session's last bar, read mid-session"
    assert next_day["bars"]["market_closed"] is False
    assert all(r["stale"] is True for r in next_day["bars"]["intervals"]), \
        next_day["bars"]["intervals"]


def test_a_series_that_ended_sessions_ago_was_called_current_because_the_market_is_shut(tmp_path):
    """A closed market explains a bar from the last close. It does not explain a series that
    holds nothing from the last session at all: read on Saturday, Wednesday's bar is stale."""
    wed = dt.date(2026, 9, 30)
    write_serve(tmp_path, at(15, 59, 50, day=wed),
                {"1m": at(15, 58, day=wed), "3m": at(15, 57, day=wed),
                 "5m": at(15, 55, day=wed), "10m": at(15, 50, day=wed)})
    saturday = at(12, 0, day=dt.date(2026, 10, 3))
    block = _regime(_state(tmp_path), saturday)["bars"]
    assert block["market_closed"] is True
    assert all(r["stale"] is True for r in block["intervals"]), block["intervals"]


def test_the_chart_read_bar_staleness_used_the_wrong_interval():
    """The chart is drawn from the 5m series: three of ITS intervals is 15 minutes. A bar that
    closed 14 minutes ago is current, one that closed 16 minutes ago is not."""
    state = _state("/nonexistent", regime=True, bars=[_bar(THU, 10, 41)])     # closes 10:46
    assert _regime(state, NOON)["stale"] is False                            # 14.5 min
    state = _state("/nonexistent", regime=True, bars=[_bar(THU, 10, 39)])     # closes 10:44
    assert _regime(state, NOON)["stale"] is True                             # 16.5 min


def test_the_chart_read_kept_its_served_keys(tmp_path):
    body = _regime(_state(tmp_path, regime=True, bars=[_bar(THU, 10, 55)]), NOON)
    assert {"last_bar_at", "last_bar_age_s", "stale"} <= set(body)
    unknown = _regime(_state(tmp_path, regime=True, bars=[]), NOON)
    assert unknown["last_bar_at"] is None and unknown["last_bar_age_s"] is None \
        and unknown["stale"] is None, "no series is unknown, not fresh"


# ================================================================ the reader
def test_the_three_and_ten_minute_bars_had_no_reader_in_the_page(tmp_path):
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11, counts={"3m": 41, "10m": 13},
                withheld={"10m": 1})
    block = _regime(_state(tmp_path), NOON)["bars"]
    drawn = _draw({"bars": block}, tmp_path)
    three, ten = _row(drawn, "3m"), _row(drawn, "10m")
    assert "41 bars" in three and "10:57 ET" in three, three
    assert "13 bars" in ten and "1 withheld" in ten and "10:50 ET" in ten, ten
    for name in ("1m", "5m"):
        assert name in drawn["text"]
    # The block still rides on /api/regime, which refresh() still reads unconditionally -- but
    # UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the Market tab's
    # "Bars" panel along with the rest of its contract-table/gamma detail (only "open positions"
    # survives, folded into Paper Trading). renderBars is left defined, proved by this test's
    # own direct calls to it above, but is no longer called from paint(), and its markup
    # (id="bars"/"bars-asof") is gone from the page.
    from tests.test_dashboard_render import script_code

    code = script_code()
    # Layout C, group 1, step 8 (26 Nov 2026, his answer 9): the page stopped reading /api/regime, because nothing draws it.
    assert 'get("/api/data/regime")' not in code
    assert 'draw("bars",()=>renderBars(rg))' not in code and 'dr("market","bars",()=>renderBars(rg))' not in code
    assert 'id="bars"' not in _index(), "the Bars panel's markup should be gone"
    assert 'id="bars-asof"' not in _index()


def _index():
    from tests.test_dashboard_render import INDEX

    return INDEX.read_text(encoding="utf-8")


def test_the_bars_panel_grew_a_button(tmp_path):
    """Read-only (CLAUDE.md section 7): no control in the markup, no write in the route.

    UI-8 step 1 (2026-11-05) cut the Bars panel's own markup from the page (see the reader test
    above); renderBars is left defined and still exercised directly, so this test's function-
    body and drawn-output checks still stand.
    """
    assert 'id="bars"' not in _index(), "the Bars panel's markup should be gone"
    fn = re.search(r"function renderBars\(.*?\n\}", _index(), re.S).group(0)
    for verb in ("fetch(", "POST", "onclick", "addEventListener", "<button", "<input"):
        assert verb not in fn, verb
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11)
    drawn = _draw({"bars": _regime(_state(tmp_path), NOON)["bars"]}, tmp_path)
    for control in ("<button", "<input", "<form", "<a "):
        assert control not in drawn["html"], control
    app = create_app(_state(tmp_path))
    methods = {m for r in app.routes if getattr(r, "path", "") == "/api/regime"
               for m in getattr(r, "methods", set())}
    assert methods == {"GET"}
    # The reader opens files only to read them.
    import inspect

    from tbot.web import api

    for name in ("_tail_serve_lines", "_read_bars_serve", "_bars_payload"):
        src = inspect.getsource(getattr(api, name))
        for bad in ('"w"', '"a"', '"ab"', '"wb"', ".write(", ".mkdir(", "unlink", "os.remove"):
            assert bad not in src, f"{name} contains {bad}"


def test_a_missing_bar_file_was_drawn_as_zero_bars(tmp_path):
    """No file: unknown. The counts are None, the page says 'not recorded', and neither
    '0 bars' nor a bare 0 appears -- under mode off and under mode shadow alike."""
    for mode, expect in (("off", "TBOT_WEBULL_BARS is off"), ("shadow", "no serve line")):
        import os

        os.environ["TBOT_WEBULL_BARS"] = mode
        try:
            body = _regime(_state(tmp_path), NOON)["bars"]
        finally:
            del os.environ["TBOT_WEBULL_BARS"]
        assert body["recorded"] is False and body["mode"] == mode
        assert expect in body["note"], body["note"]
        assert all(r["count"] is None and r["withheld"] is None and r["newest_final_ts"] is None
                   and r["stale"] is None and r["age_s"] is None
                   for r in body["intervals"]), body["intervals"]
        drawn = _draw({"bars": body}, tmp_path)
        assert drawn["text"].count("not recorded") == 4, drawn["text"]
        assert "0 bar" not in drawn["text"] and "count 0" not in drawn["text"]
        assert "warn" in drawn["asofCls"]


def test_a_regime_with_no_chart_read_hid_the_bars_block(tmp_path):
    """The not-available branch used to return early with a note only: exactly when the bars
    are missing, the block that says so was missing too."""
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11)
    body = _regime(_state(tmp_path, regime=False), NOON)
    assert body["available"] is False
    assert body["bars"]["recorded"] is True and len(body["bars"]["intervals"]) == 4


def test_a_torn_last_serve_line_hid_the_bars_block(tmp_path):
    """A file whose last line is cut in half serves the previous serve line."""
    path = write_serve(tmp_path, at(10, 57, 50), FRESH_AT_11, counts={"1m": 101})
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11, counts={"1m": 103})
    raw = path.read_bytes()
    last_start = raw.rstrip(b"\n").rfind(b"\n") + 1
    path.write_bytes(raw[:last_start + 60])             # the last line, cut mid-record
    body = _regime(_state(tmp_path), NOON)["bars"]
    assert body["recorded"] is True
    assert body["cycle_at"] == at(10, 57, 50).isoformat(), body["cycle_at"]
    assert next(r for r in body["intervals"] if r["interval"] == "1m")["count"] == 101


def test_the_bars_panel_read_the_oldest_serve_line(tmp_path):
    for i, minute in enumerate((55, 57, 59)):
        write_serve(tmp_path, at(10, minute, 50), FRESH_AT_11, counts={"1m": 100 + i})
    body = _regime(_state(tmp_path), NOON)["bars"]
    assert body["cycle_at"] == at(10, 59, 50).isoformat()
    assert next(r for r in body["intervals"] if r["interval"] == "1m")["count"] == 102
    assert body["label"] == "recorded, Webull, as of cycle 10:59 ET"


def test_the_bars_panel_read_a_serve_line_the_recorder_does_not_write(tmp_path):
    """The fixture is the real writer's line; the panel serves exactly what was written, and
    the line's shape is pinned here so a change of the writer fails THIS test."""
    import json

    path = write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11,
                       counts={"1m": 7, "3m": 8, "5m": 9, "10m": 10}, withheld={"3m": 2})
    line = json.loads(path.read_text().splitlines()[-1])
    assert line["kind"] == "serve" and line["source"] == "webull"
    assert set(line) == {"kind", "source", "cycle_at", "intervals", "request"}, set(line)
    assert set(line["intervals"]) == set(INTERVALS)
    assert set(line["intervals"]["1m"]) == {"newest_final_ts", "count", "withheld"}
    assert {"asked", "answered", "problem"} <= set(line["request"])
    body = _regime(_state(tmp_path), NOON)["bars"]
    got = {r["interval"]: (r["count"], r["withheld"], r["newest_final_ts"])
           for r in body["intervals"]}
    assert got == {"1m": (7, 0, at(10, 59).isoformat()), "3m": (8, 2, at(10, 57).isoformat()),
                   "5m": (9, 0, at(10, 55).isoformat()), "10m": (10, 0, at(10, 50).isoformat())}
    assert body["request"]["answered"] is True and body["request"]["asked"] is True
    assert body["unavailable"] is None and body["source"] == "webull"


def test_a_delayed_tier_file_was_read_as_the_real_time_tier(tmp_path, monkeypatch):
    """The delay is in the file name: a ``webull-delayed`` recording is another tier and the
    panel, which says 'recorded, Webull', must not present it as the real-time one."""
    monkeypatch.setenv("TBOT_WEBULL_BARS", "shadow")
    path = write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11, source="webull-delayed")
    assert path.name == "webull-delayed-2026-10-01.jsonl"
    body = _regime(_state(tmp_path), NOON)["bars"]
    assert body["recorded"] is False and "no serve line" in body["note"]


def test_an_unanswered_request_drew_as_a_healthy_bar_series(tmp_path):
    """The last request got no answer: the panel says since when and why, in words."""
    write_serve(tmp_path, at(10, 55, 50), FRESH_AT_11)
    write_serve(tmp_path, at(10, 57, 50), FRESH_AT_11, answered=False, problem="timed out")
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11, answered=False, problem="timed out")
    body = _regime(_state(tmp_path), NOON)["bars"]
    assert body["unavailable"] == "unavailable since 10:57 ET: timed out", body["unavailable"]
    assert body["request"]["answered"] is False and body["request"]["problem"] == "timed out"
    drawn = _draw({"bars": body}, tmp_path)
    assert "unavailable since 10:57 ET: timed out" in drawn["asof"]
    assert "warn" in drawn["asofCls"]


def test_a_dead_recorder_loop_showed_a_current_bars_block(tmp_path):
    """A serve line is written every cycle. One ten minutes old in the session means nothing
    is writing; the block says so and says when it was last written."""
    write_serve(tmp_path, at(10, 49, 50), FRESH_AT_11)
    body = _regime(_state(tmp_path), NOON)["bars"]
    assert body["cycle_stale"] is True and body["cycle_age_s"] > 600
    drawn = _draw({"bars": body}, tmp_path)
    assert "NOT CURRENT" in drawn["asof"] and "10:49 ET" in drawn["asof"]
    live = write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11)
    assert live.exists()
    assert _regime(_state(tmp_path), NOON)["bars"]["cycle_stale"] is False


def test_the_bars_tail_read_the_whole_file(tmp_path):
    """The read is bounded to the last 64 KiB: a serve line after a megabyte of other records
    is found, and the cut first line of the tail is not mistaken for a record."""
    path = write_serve(tmp_path, at(10, 55, 50), FRESH_AT_11)
    with open(path, "ab") as fh:
        for _ in range(2500):
            fh.write(b'{"kind":"version","symbol":"TSLA","padding":"' + b"x" * 400 + b'"}\n')
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11, counts={"1m": 55})
    assert path.stat().st_size > 1_000_000
    body = _regime(_state(tmp_path), NOON)["bars"]
    assert body["cycle_at"] == at(10, 59, 50).isoformat()
    assert next(r for r in body["intervals"] if r["interval"] == "1m")["count"] == 55


def test_the_bars_mode_read_differently_from_the_switches_panel(tmp_path, monkeypatch):
    """The mode is ``tbot.app.bars_mode``: off, shadow, on -- and a typo is shadow, never on."""
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11)
    for raw, mode in (("", "off"), ("shadow", "shadow"), ("on", "on"), ("typo", "shadow")):
        monkeypatch.setenv("TBOT_WEBULL_BARS", raw)
        assert _regime(_state(tmp_path), NOON)["bars"]["mode"] == mode, raw


def test_the_bars_block_was_recomputed_for_every_request(tmp_path):
    write_serve(tmp_path, at(10, 59, 50), FRESH_AT_11)
    state = _state(tmp_path)
    first = _regime(state, NOON, publish=True)["bars"]
    held = state._ledger_cache["bars"][2]
    assert first["recorded"] is True
    client = TestClient(create_app(state))
    with freeze_time(NOON + dt.timedelta(seconds=90)):
        later = client.get("/api/regime").json()["bars"]
    assert state._ledger_cache["bars"][2] is held, "recomputed for the same published view"
    # ...but the AGE is per request, never frozen into what is held.
    assert later["cycle_age_s"] > first["cycle_age_s"] + 80


def test_the_bars_page_drew_a_missing_block_as_an_empty_one(tmp_path):
    drawn = _draw(None, tmp_path)
    assert "did not answer" in drawn["text"]
    none = _draw({"available": True}, tmp_path)
    assert "no bars block" in none["text"] and "not zero bars" in none["text"]
