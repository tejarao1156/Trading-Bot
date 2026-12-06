"""UI-3: the tabbed dashboard and its Graphs tab, run through the SERVED script.

Every test is named after the mistake it catches. They run the page's own
functions in node against the fake DOM (``tests/page_harness.py``) and read back
the markup and the SVG they drew; the real-browser checks are in
``tests/test_the_tabbed_page_in_a_real_browser.py``.

``currentTab`` is ``null`` in the fake DOM (it has no ``window.location``), which
is the page's "draw every pane" mode; a test that cares which tab is shown sets
``window.location`` itself.
"""
from __future__ import annotations

import ast
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, script_source
from tests.ui7_support import position, status

HTML = INDEX.read_text(encoding="utf-8")
TABS = ("paper", "shadow", "data")
# UI-8 step 1 (2026-11-05): twelve tabs down to two; 8 Nov 2026 added two more, deliberately,
# on top of that cut (LLM Council, Data) -- not a regrowth of the twelve it removed.
# LAYOUT C, group 1 (26 Nov 2026): the tabs are gone. `TABS` is kept for the tests that ask what the page does when it is opened at an
# OLD tab address (it must show every strip and every figure whatever the address says); `PLACES` is where a panel sits now: the nine
# sections, the always-visible block and the header.
PLACES = ("sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health", "sec-market", "sec-switches", "sec-logs",
          "attention")


def go(tmp_path: Path, routes: dict, body: str, *, pre: str = ""):
    """Answer ``fetch`` from ``routes``, run ``pre``, refresh once, then ``body``
    (which assigns ``__out``)."""
    return run_page(f"__responses={js(routes)};\n{pre}\nawait refresh();\n{body}",
                    tmp_path=tmp_path)


def frames(tmp_path, routes, ids):
    """The markup the Graphs/Home containers hold after one refresh."""
    expr = "{" + ",".join(f'"{i}":__els["{i}"].innerHTML' for i in ids) + "}"
    return go(tmp_path, routes, f"__out={expr};")


def money_text(v: float) -> str:
    return ("-" if v < 0 and round(abs(v), 2) > 0 else "") + f"${abs(v):,.2f}"


# ===================================================================== gaps
def test_a_chart_drew_a_missing_value_as_zero(tmp_path):
    """Unknown is not zero. A day whose net is not served is a GAP: no bar, no
    point, a marked break in the line -- never a bar of height 0 and never a line
    that dips to the axis."""
    days = [S.by_day("2026-09-29", trades=5, wins=2, net=-24.6),
            {**S.by_day("2026-09-30", trades=2, wins=1, net=10.0), "net": None},
            S.by_day("2026-10-01", trades=3, wins=1, net=-25.36)]
    r = S.routes(**{"/api/pnl": S.pnl(days)})
    out = frames(tmp_path, r, ["gr-daily", "gr-equity"])

    bars = S.one_svg(out["gr-daily"])
    rects = S.with_class(bars, "rect", "ch-bar")
    assert [e.get("data-x") for e in rects] == ["09-29", "10-01"], (
        "a bar was drawn for the day with no figure")
    assert all(float(e.get("data-v")) != 0 for e in rects)
    assert S.with_class(bars, "line", "ch-gapline"), "the gap is not marked"
    group = next(e for e in bars.iter("g") if "ch-bars" in S.cls(e))
    assert "09-30:gap" in group.get("data-pts")

    line = S.one_svg(out["gr-equity"])
    path = next(e for e in line.iter("path") if "ch-line" in S.cls(e))
    pts = path.get("data-pts").split(";")
    assert pts[0].startswith("start:1000") and "09-30:gap" in pts
    # The running sum cannot be carried through the gap, so the day AFTER it is
    # a gap too -- not a number made up from an unknown.
    assert pts[-1] == "10-01:gap", pts
    circles = S.with_class(line, "circle", "ch-pt")
    assert [c.get("data-x") for c in circles] == ["start", "09-29"]
    assert "not drawn" in out["gr-equity"] or "gap" in out["gr-equity"]


def parse_pts(attr: str) -> list[tuple[str, float | None]]:
    """``data-pts`` as (label, value); a gap is ``None``."""
    out = []
    for item in attr.split(";"):
        label, _, v = item.rpartition(":")
        out.append((label, None if v == "gap" else float(v)))
    return out


def mixed_tier_days():
    """Four days: recorded, simulated ONLY (+500), recorded, and one that mixes the
    tiers (+300). Neither of the last-but-one kinds is Webull money."""
    return [S.by_day("2026-09-28", trades=2, wins=1, net=10.0),
            S.by_day("2026-09-29", trades=4, wins=4, net=500.0, tier="simulated"),
            S.by_day("2026-09-30", trades=2, wins=1, net=-4.0),
            S.by_day("2026-10-01", trades=3, wins=2, net=300.0, tier=None)]


def test_the_equity_curve_blended_simulated_money_into_the_webull_line(tmp_path):
    """CLAUDE.md section 5: tiers are never blended. A simulated-only day is left
    out and COUNTED; a day that mixes tiers has no single figure, so the running
    sum stops there as a gap. Neither is added to the float as if it were money
    at the venue."""
    r = S.routes(**{"/api/pnl": S.pnl(mixed_tier_days())})
    # UI-8 step 1 (2026-11-05) cut the Home minicharts trio (home-ch-equity/today/tsla, and
    # `renderHomeCharts` with them); gr-equity is the one copy left.
    out = frames(tmp_path, r, ["gr-equity"])
    for key in ("gr-equity",):
        path = next(e for e in S.one_svg(out[key]).iter("path") if "ch-line" in S.cls(e))
        # +10 and -4 only: 1000 -> 1010 -> 1006; the simulated +500 is not in it and has no
        # point of its own, and the mixed +300 is a gap, not a number.
        assert parse_pts(path.get("data-pts")) == [
            ("start", 1000.0), ("09-28", 1010.0), ("09-30", 1006.0), ("10-01", None)], key
    foot = re.sub(r"<[^>]+>", " ", out["gr-equity"])
    assert "1 simulated-only day left out" in foot, foot
    assert "1 day mixing tiers cannot be added" in foot, foot
    # The daily bars: the same two rules, per day.
    daily = frames(tmp_path, r, ["gr-daily"])["gr-daily"]
    svg = S.one_svg(daily)
    bars = {e.get("data-x"): float(e.get("data-v")) for e in S.with_class(svg, "rect", "ch-bar")}
    assert bars == {"09-28": 10.0, "09-30": -4.0}, bars
    group = next(e for e in svg.iter("g") if "ch-bars" in S.cls(e))
    assert parse_pts(group.get("data-pts")) == [("09-28", 10.0), ("09-30", -4.0), ("10-01", None)]
    assert S.with_class(svg, "line", "ch-gapline"), "the mixed-tier day is not marked as a gap"
    text = re.sub(r"<[^>]+>", " ", daily)
    assert "1 simulated-only day left out" in text and "1 day that mix tiers" in text, text


def test_a_chart_drew_a_trade_with_no_net_as_a_zero_step(tmp_path):
    rows = S.standard_trades()
    rows[1] = {**rows[1], "net": None}                  # a today trade with no net
    out = frames(tmp_path, S.routes(**{"/api/trades": S.trades_payload(rows)}), ["gr-today"])
    path = next(e for e in S.one_svg(out["gr-today"]).iter("path") if "ch-line" in S.cls(e))
    assert "gap" in path.get("data-pts")


def test_the_price_line_was_drawn_across_a_missing_bar(tmp_path):
    """A bar with no close and a bar missing from the list are both gaps; the
    line is not joined across them (a straight line there is a price nobody
    measured)."""
    r = S.routes(**{"/api/intraday": S.intraday(gaps=(10,), missing=(30, 31))})
    out = frames(tmp_path, r, ["gr-tsla"])
    path = next(e for e in S.one_svg(out["gr-tsla"]).iter("path") if "ch-line" in S.cls(e))
    runs = S.path_points(path.get("d"))
    assert len(runs) == 3, f"expected three runs (two breaks), got {len(runs)}"
    assert len(S.with_class(S.one_svg(out["gr-tsla"]), "line", "ch-gapline")) == 1
    assert "gap" in out["gr-tsla"]


# ================================================================ the axis
def check_axis(svg):
    f = S.y_scale(svg)
    labels = S.y_ticks(svg)
    for v, _y, text in labels:
        assert text == money_text(v), f"label {text!r} does not name its tick value {v}"
    return f


def test_a_chart_axis_did_not_match_its_marks(tmp_path):
    """One scale places the marks, the ticks and the labels. Fit the scale from
    the axis labels alone and every mark must land on it.

    UI-8 step 1 (2026-11-05) cut the Home minicharts trio (home-ch-equity/today/tsla); the
    gr-* equivalents, still computed by the unchanged renderGraphs/frame* functions this test
    exercises through the harness, stand in for them below."""
    rows = S.standard_trades()
    r = S.routes(**{"/api/trades": S.trades_payload(rows)})
    out = frames(tmp_path, r, ["gr-equity", "gr-daily", "gr-cum", "gr-today", "gr-tsla",
                               "gr-legs"])
    seen = 0
    for key in ("gr-equity", "gr-cum", "gr-today"):
        svg = S.one_svg(out[key])
        f = check_axis(svg)
        circles = S.with_class(svg, "circle", "ch-pt")
        assert circles, key
        for c in circles:
            assert abs(f(float(c.get("data-v"))) - float(c.get("cy"))) < 0.05, (key, c.attrib)
            seen += 1
        path = next(e for e in svg.iter("path") if "ch-line" in S.cls(e))
        ys = {float(c.get("cy")) for c in circles}
        for run in S.path_points(path.get("d")):
            for _x, y in run:
                assert any(abs(y - cy) < 0.05 for cy in ys), (key, "path vertex off every mark")
    # Bars: the end of the bar that is FARTHER from zero is the value.
    bars = S.one_svg(out["gr-daily"])
    f = check_axis(bars)
    for b in S.with_class(bars, "rect", "ch-bar"):
        v, y, h = float(b.get("data-v")), float(b.get("y")), float(b.get("height"))
        far = y + h if v < 0 else y
        assert abs(far - f(v)) < 0.05, b.attrib
        near = y if v < 0 else y + h
        assert abs(near - f(0)) < 0.05
        seen += 1
    # Stacked legs: both edges of every segment, and the net line.
    stack = S.one_svg(out["gr-legs"])
    f = check_axis(stack)
    segs = S.with_class(stack, "rect", "ch-seg")
    assert segs
    for sgm in segs:
        y, h = float(sgm.get("y")), float(sgm.get("height"))
        lo, hi = sorted((f(float(sgm.get("data-from"))), f(float(sgm.get("data-to")))))
        assert abs(y - lo) < 0.05 and abs(y + h - hi) < 0.05, sgm.attrib
        seen += 1
    for m in S.with_class(stack, "line", "ch-netmark"):
        assert abs(f(float(m.get("data-v"))) - float(m.get("y1"))) < 0.05
    # The price: the line against its own data-pts and every trade mark.
    for key in ("gr-tsla",):
        price = S.one_svg(out[key])
        f = check_axis(price)
        marks = [e for e in price.iter("path") if {"ch-entry", "ch-exit"} & set(S.cls(e))]
        assert marks, key
        for m in marks:
            assert abs(f(float(m.get("data-v"))) - float(m.get("data-y"))) < 0.05, m.attrib
            seen += 1
        seen += check_price_line_on_axes(price, f)
    assert seen > 30


def check_price_line_on_axes(price, f) -> int:
    """Every vertex of the TSLA line sits where the AXES put it: y from the value
    scale fitted off the labels, x from the session clock fitted off the hour
    ticks. Neither is read from a mark's self-reported coordinates."""
    ticks = sorted((float(e.get("data-t")), float(e.get("x1"))) for e in price.iter("line")
                   if "ch-grid" in S.cls(e) and e.get("data-t") is not None)
    assert len(ticks) >= 3, "no hour ticks to fit the time axis from"
    (t0, x0), (t1, x1) = ticks[0], ticks[-1]
    fx = lambda t: x0 + (x1 - x0) * (t - t0) / (t1 - t0)  # noqa: E731
    for t, x in ticks:
        assert abs(fx(t) - x) < 0.05, "an hour tick is off the time axis' own line"
    path = next(e for e in price.iter("path") if "ch-line" in S.cls(e))
    series = parse_pts(path.get("data-pts"))
    vertices = [pt for run in S.path_points(path.get("d")) for pt in run]
    assert len(vertices) == len(series) > 10, "the drawn line and its own data disagree in length"
    for (ms, v), (x, y) in zip(series, vertices, strict=True):
        assert abs(f(v) - y) < 0.05, f"price {v} drawn at y={y}, the axis puts it at {f(v):.2f}"
        assert abs(fx(float(ms)) - x) < 0.05, f"{ms} drawn at x={x}, the clock puts it at {fx(float(ms)):.2f}"
    return len(vertices)


# ================================================================ staleness
def test_a_stale_chart_looked_fresh(tmp_path):
    """Every chart carries its own as-of and says so when it is not current:
    a read that failed, a reading older than the page's own refresh bound, a
    bar series older than its bound.

    UI-8 step 1 (2026-11-05) cut the Home minicharts trio and `renderHomeCharts` with it (a
    direct call to it, as this test used to make, would now throw); only the gr-* charts are
    checked below."""
    fresh = S.routes()
    ids = ["gr-equity", "gr-daily", "gr-cum", "gr-today", "gr-tsla", "gr-legs", "gr-mc"]
    ok = frames(tmp_path, fresh, ids)
    for i in ids:
        for fig in re.findall(r'<figure class="chart".*?</figure>', ok[i], re.S):
            assert 'class="chasof"' in fig, f"{i} has no as-of line"
    # A current pnl/trades read, current ib (stale false): no chart is marked.
    cur = go(tmp_path, S.routes(**{"/api/intraday": S.intraday(stale=False)}),
             "const o={}; for(const i of " + js(ids) + ") o[i]=__els[i].innerHTML; __out=o;")
    assert "chstale" not in cur["gr-equity"] and "chstale" not in cur["gr-tsla"]
    # 1. the bar series is old (the server says stale): the TSLA chart says so.
    old = frames(tmp_path, S.routes(**{"/api/intraday": S.intraday(stale=True)}),
                 ["gr-tsla", "gr-equity"])
    assert "chstale" in old["gr-tsla"]
    assert "8h old" in old["gr-tsla"] or "newest bar is" in old["gr-tsla"]
    # 1b. the server did not serve the bar series' age (stale is null, or absent): unknown
    # is not fresh. The chart says it cannot tell, in the frame.
    for what, ib in (("null", {**S.intraday(), "stale": None, "last_bar_age_s": None}),
                     ("absent", {k: v for k, v in S.intraday().items()
                                 if k not in ("stale", "last_bar_age_s")}),
                     ("null and no bars today", {**S.intraday(), "bars": [], "stale": None,
                                                 "last_bar_age_s": None})):
        unk = frames(tmp_path, S.routes(**{"/api/intraday": ib}), ["gr-tsla"])
        assert "chstale" in unk["gr-tsla"], f"looked fresh with an age that was not served ({what})"
    served = frames(tmp_path, S.routes(**{"/api/intraday": {**S.intraday(), "stale": None,
                                                           "last_bar_age_s": None}}), ["gr-tsla"])
    assert "age of the newest bar is not served" in served["gr-tsla"]
    # 2. the page's reads are older than its refresh bound: every chart says so.
    aged = go(tmp_path, S.routes(),
              "lastD.at=Date.now()-90000; renderGraphs(lastD);"
              " const o={}; for(const i of " + js(ids) + ") o[i]=__els[i].innerHTML; __out=o;")
    for i in ids:
        assert "chstale" in aged[i], f"{i} looked fresh over a 90-second-old read"
    # 3. a read that failed: the chart is empty, says why, and is marked.
    r = S.routes()
    del r["/api/pnl"]
    dead = frames(tmp_path, r, ["gr-equity", "gr-daily"])
    for i in ("gr-equity", "gr-daily"):
        assert "chstale" in dead[i] and "did not answer" in dead[i]
        assert "<svg" not in dead[i]


# ==================================================================== GET
def test_the_graphs_tab_fetched_with_a_non_get(tmp_path):
    """Opening and polling the Graphs tab asks for data with plain GETs of /api/
    paths and nothing else: no method, no body, no header, no other transport."""
    pre = ("window.location={hash:'#graphs'}; applyTab();"
           "const __calls=[]; const __f=globalThis.fetch;"
           "globalThis.fetch=(p,i)=>{ __calls.push([String(p), i===undefined?null:i]); return __f(p,i); };")
    calls = go(tmp_path, S.routes(), "onHashChange(); __out=__calls;", pre=pre)
    assert len(calls) >= 34
    for url, init in calls:
        assert url.startswith("/api/"), url
        assert init is None or set(init) <= {"signal"}, (url, init)
        assert not (init or {}).get("method") and not (init or {}).get("body")
    assert "/api/data/intraday" in {u for u, _ in calls}


# ============================================================ the halt strip
def test_the_landing_page_hid_the_halt_banner(tmp_path):
    """A halt, a dead feed or a stopped bot is on EVERY tab, not only on the
    one the float lives on."""
    cases = {
        "a drawdown halt": ({"/api/drawdown": S.drawdown(armed=True, latched=True, breached=True)},
                            "DRAWDOWN HALT"),
        "a losing-streak halt": ({"/api/drawdown": {**S.drawdown(), "consecutive_losses": {
            **S.drawdown()["consecutive_losses"], "armed": True, "latched": True,
            "days": [1, 2], "required": 2}}}, "LOSING-STREAK HALT"),
        "a venue halt": ({"/api/webull": S.webull_ok(halted=True)}, "VENUE HALT"),
        "a dead feed in session": ({"/api/market": {**S.routes()["/api/market"], "stale": True,
                                                    "age_at_least_s": 5000, "data_age_s": 5000}},
                                    "DEAD FEED"),
        "a bot that is not running": ({"/api/status": {**status(), "run_state": "stale",
                                                       "live": False, "heartbeat_age_s": 240}},
                                       "BOT NOT RUNNING"),
    }
    for what, (over, word) in cases.items():
        r = S.routes(**over)
        for tab in TABS:
            # The page LOADS on that tab: a strip that only the Home draw wrote
            # would be missing here, not left over from an earlier tab.
            out = go(tmp_path, r, "__out=[__els.gstrip.hidden, __els.gstrip.innerHTML];",
                     pre=f"window.location={{hash:'#{tab}'}}; applyTab();")
            hidden, html = out
            assert hidden is False and word in html, f"{what} is not shown on the {tab} tab"
    quiet = go(tmp_path, S.routes(), "__out=[__els.gstrip.hidden,__els.gstrip.innerHTML];")
    assert quiet[0] is True and quiet[1] == "", "the strip is lit with nothing wrong"
    # An endpoint that did not answer is 'unknown', never 'calm' -- on every tab.
    silent = {"/api/drawdown": "HALT STATE UNKNOWN", "/api/webull": "VENUE STATE UNKNOWN",
              "/api/status": "NO ANSWER FROM THE BOT"}
    for path, word in silent.items():
        r = S.routes()
        del r[path]
        for tab in TABS:
            hidden, html = go(tmp_path, r, "__out=[__els.gstrip.hidden, __els.gstrip.innerHTML];",
                              pre=f"window.location={{hash:'#{tab}'}}; applyTab();")
            assert hidden is False and word in html, f"{path} gave no answer and the {tab} tab is calm"
    # A bot that is still starting says so (a warning, not a stopped bot).
    starting = go(tmp_path, S.routes(**{"/api/status": {**status(), "run_state": "starting",
                                                        "live": False}}),
                  "__out=__els.gstrip.innerHTML;")
    assert "STARTING UP" in starting and "BOT NOT RUNNING" not in starting


def test_the_dead_feed_banner_fired_after_the_close(tmp_path):
    """A feed is dead only INSIDE the session. After the close an old option book
    is the ordinary state; shouting DEAD FEED all evening teaches the operator to
    ignore the strip. Inside the session the same book, or no book, is the alarm."""
    old_book = {**S.routes()["/api/market"], "stale": True, "age_at_least_s": 5000,
                "data_age_s": 5000}
    no_book = {"available": False}
    read = "__out=[__els.gstrip.hidden, __els.gstrip.innerHTML];"
    for what, mk in (("an old chain", old_book), ("no chain at all", no_book)):
        for tab in TABS:
            pre = f"window.location={{hash:'#{tab}'}}; applyTab();"
            shut = go(tmp_path, S.routes(**{"/api/status": status(market_open=False),
                                            "/api/market": mk}), read, pre=pre)
            assert shut[0] is True and "DEAD FEED" not in shut[1], (
                f"{what}: DEAD FEED after the close on the {tab} tab")
            live = go(tmp_path, S.routes(**{"/api/status": status(market_open=True),
                                            "/api/market": mk}), read, pre=pre)
            assert live[0] is False and "DEAD FEED" in live[1], (
                f"{what}: no DEAD FEED inside the session on the {tab} tab")
    # Whether the market is open is itself unknown: the strip does not claim a dead feed.
    unknown = go(tmp_path, S.routes(**{"/api/status": status(market_open=None),
                                       "/api/market": old_book}), read)
    assert "DEAD FEED" not in unknown[1]


# ================================================================== routing
def test_a_tab_link_did_not_survive_a_reload(tmp_path):
    """LAYOUT C (26 Nov 2026, his answer 1: "Layout: A", then 17:23:41 ET: "i like option c ..."): there are no tabs. The address
    still opens: an OLD tab name (#paper, #shadow, #data), in any case and with a query string, is taken out of the address and opens
    nothing; `applyTab()` returns nothing (it used to return the tab to show); a page opened at a nonsense hash keeps it (it may be a
    filter of a later step); a throwing localStorage changes nothing. What the reader opened comes back from storage, not from the
    address (tests/test_what_the_reader_opened_stayed_open.py)."""
    body = """
const out={};
const cases=[['#shadow'],['#shadow?x=1'],['#SHADOW'],['#paper'],['#data'],['#nonsense'],[''],['#shadow&open=sec-health']];
for(const [hash] of cases){
  window.location={hash,pathname:'/',search:''};
  Object.defineProperty(window,'localStorage',{configurable:true,get(){ throw new Error('blocked'); }});
  const replaced=[]; window.history={replaceState:(a,b,u)=>replaced.push(u)};
  out[hash]=[applyTab(),replaced];
}
__out=out;"""
    out = go(tmp_path, S.routes(), body)
    for hash, (returned, _replaced) in out.items():
        assert returned is None, f"{hash}: applyTab() returned {returned!r}: it names a tab that does not exist any more"
    assert out["#shadow"][1] == ["/"] and out["#paper"][1] == ["/"] and out["#data"][1] == ["/"], (
        "an old tab name was left in the address, so a reload or a copied link carries a tab the page does not have")
    assert out["#SHADOW"][1] == [] and out["#shadow?x=1"][1] == [], (
        "only the exact old names are taken out: a longer or differently written address is somebody's filter and is left alone")
    assert out["#nonsense"][1] == [] and out[""][1] == [], "an address that holds no old tab name was rewritten"
    assert out["#shadow&open=sec-health"][1] == ["/"], "the old tab name and the `open` pair must both leave the address"


# ===================================================== Home counts and cents
def sim_row(**kw):
    return S.trade(S.TODAY, "14:00", "14:30", net=-3.0, venue="simulator", pm="absent", **kw)


def test_the_home_tab_counted_a_simulator_trade_as_todays(tmp_path):
    rows = [sim_row(), S.trade(S.TODAY, "13:00", "14:49", net=-15.12,
                               venue="entry->exit"), *S.standard_trades()]
    rows.insert(0, S.trade(S.TODAY, "14:50", "14:55", net=-1.0, artifact="cross_venue"))
    r = S.routes(**{"/api/trades": S.trades_payload(rows)})
    out = go(tmp_path, r, "__out={rows:__els['home-trades'].innerHTML, note:__els['home-trades-note'].textContent,"
                          " tag:__els['t-home-trades'].textContent, today:__els['gr-today'].innerHTML};")
    assert out["rows"].count("<tr") == 3, out["rows"]
    assert "$3.00" not in out["rows"] and "-$1.00" not in out["rows"]
    assert "3 simulated trades today are not counted here" in out["note"], out["note"]
    assert out["tag"].startswith("3 closed")
    # ...and the chart of today's trades does not step for them either.
    path = next(e for e in S.one_svg(out["today"]).iter("path") if "ch-line" in S.cls(e))
    assert path.get("data-pts").split(";")[-1].endswith(":-25.36"), path.get("data-pts")


def test_the_home_pnl_disagreed_with_the_pnl_endpoint(tmp_path):
    """Home shows /api/pnl's today and week to the cent -- from the endpoint, not
    from the trade list beside it, which may be shorter."""
    pl = S.pnl(today=S.window(7, 3, -123.45, 1.23), week=S.window(21, 12, 456.78, 4.56))
    r = S.routes(**{"/api/pnl": pl})
    out = go(tmp_path, r, "__out={t:__els['home-today'].innerHTML};")
    t = re.sub(r"<[^>]+>", " ", out["t"])
    for want in ("-$123.45", "+$456.78", "7 trades", "3 won", "4 lost", "21 trades",
                 "12 won", "9 lost", "-$1.23", "-$4.56", "-$122.22", "+$461.34"):
        assert want in t, (want, t)
    # The list under it has three rows only; the figures are not re-derived.
    assert "-$25.36" not in t
    # A read that did not answer is 'no reading', never $0.00.
    r2 = S.routes()
    del r2["/api/pnl"]
    gone = go(tmp_path, r2, "__out=__els['home-today'].innerHTML;")
    assert "no reading" in gone and "$0.00" not in gone
    # No single total is not a total.
    w = S.window(4, 1, -10.0, 1.0)
    w["net"] = None
    nos = go(tmp_path, S.routes(**{"/api/pnl": S.pnl(today=w)}), "__out=__els['home-today'].innerHTML;")
    assert "no single total" in nos


def test_an_unrealised_total_was_summed_over_a_missing_price(tmp_path):
    """LAYOUT C, group 1, step 3 (26 Nov 2026): the sum moved with the "Current trades" table (`homepos`, `t-home-pos`, gone) to the cell
    "Held now" of the money line: "unrealised unknown (a price is missing)" when a lot has no mark, never a smaller number."""
    r = S.routes(**{"/api/positions": [position(mark=1.10), position("TSLA261002C00360000", mark=None)]})
    out = go(tmp_path, r, "__out={held:__els['home-today'].innerHTML, rows:__els['positions'].innerHTML};")
    assert "unknown (a price is missing)" in out["held"] and "+$" not in out["held"].split("Held now")[1]
    assert "no price" in out["rows"]
    ok = go(tmp_path, S.routes(**{"/api/positions": [position(mark=1.10), position("TSLA261002C00360000", mark=0.90)]}),
            "__out=__els['home-today'].innerHTML;")
    assert "unrealised +$10.00" in ok, ok           # +15.00 and -5.00, to the cent


# ============================================================== twin charts
def pts_of(html: str) -> str:
    svg = S.one_svg(html)
    for e in svg.iter():
        if e.get("data-pts") is not None:
            return e.get("data-pts")
    raise AssertionError("no data-pts")


def test_the_home_chart_disagreed_with_the_graphs_tab():
    """Retired, not deleted blind: this test compared the Home tab's mini equity/today/TSLA
    charts against the Graphs tab's full-size ones, guarding against the two drifting apart.
    UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) removed the duplication
    itself -- `renderHomeCharts` and the `home-ch-equity`/`home-ch-today`/`home-ch-tsla` ids are
    gone -- so there is only one copy of each chart left (`gr-equity`, `gr-tsla`, folded
    directly onto Paper Trading at full size; `gr-today` was one of the five charts cut with the
    rest of the Graphs tab, see test_the_tabbed_page_in_a_real_browser.py). Nothing can disagree
    with itself; the surviving charts' own drawing is covered by the other tests in this file
    (e.g. test_a_chart_drew_a_missing_value_as_zero) and by the real-browser check's figure
    count on the "paper" tab."""
    assert "home-ch-equity" not in HTML and "home-ch-today" not in HTML and "home-ch-tsla" not in HTML
    assert "function renderHomeCharts(" not in script_source()


# ============================================================== TSLA marks
def test_the_tsla_chart_invented_a_line_when_nothing_was_served(tmp_path):
    r = S.routes()
    del r["/api/intraday"]
    out = frames(tmp_path, r, ["gr-tsla"])
    for k in out:
        assert "<svg" not in out[k] and "not served" in out[k]
    # The endpoint says there is no series: the same.
    r["/api/intraday"] = {"available": False, "note": "no five-minute series this cycle"}
    again = frames(tmp_path, r, ["gr-tsla"])
    assert "<svg" not in again["gr-tsla"] and "not served" in again["gr-tsla"]
    # A series with no bars today draws nothing and says it.
    r["/api/intraday"] = {**S.intraday(), "bars": []}
    none = frames(tmp_path, r, ["gr-tsla"])
    assert "<svg" not in none["gr-tsla"] and "no five-minute bars yet" in none["gr-tsla"]


def test_a_trade_mark_was_drawn_where_the_series_has_no_price(tmp_path):
    """A mark sits on the drawn line at its own instant, and is dropped (and
    COUNTED) where the series has no price there."""
    rows = [S.trade(S.TODAY, "10:02", "10:07", net=5.0),            # inside bars
            S.trade(S.TODAY, "10:42", "10:43", net=-5.0),           # the bar there is missing
            S.trade(S.TODAY, "17:00", "17:30", net=1.0)]            # after the close
    r = S.routes(**{"/api/trades": S.trades_payload(rows),
                    "/api/intraday": S.intraday(missing=(14, 15))})  # 10:40 and 10:45 bars
    out = frames(tmp_path, r, ["gr-tsla"])
    svg = S.one_svg(out["gr-tsla"])
    marks = [e for e in svg.iter("path") if e.get("data-role")]
    assert {(m.get("data-role")) for m in marks} == {"entry", "exit"}
    assert len(marks) == 2                                         # the 10:02 entry and 10:07 exit
    assert "mark" in out["gr-tsla"] and "not drawn" in out["gr-tsla"]
    f = S.y_scale(svg)
    for m in marks:
        assert abs(f(float(m.get("data-v"))) - float(m.get("data-y"))) < 0.05


# ================================================================ the legs
def test_the_money_went_chart_drew_an_unexplained_trade(tmp_path):
    """Complete post-mortems only. A partial, unavailable or unreadable one is
    listed beside the chart as 'not explained: <reason>', never drawn."""
    rows = [S.trade(S.TODAY, "13:00", "14:49", net=-15.12),
            S.trade(S.TODAY, "11:10", "12:05", net=10.0, occ="TSLA261002C00360000"),
            S.trade(S.TODAY, "09:50", "10:40", net=-20.24, pm="unavailable"),
            S.trade("2026-09-30", "14:00", "15:00", net=18.0, pm=None),
            # PARTIAL, as the server really serves it: legs ARE present (two unmeasured).
            # Only the status keeps this one off the chart; an Array.isArray test would not.
            S.trade("2026-09-29", "10:15", "12:15", net=-24.6, occ="TSLA260930P00340000",
                    pm=S.partial_with_legs(-24.6)),
            sim_row()]
    r = S.routes(**{"/api/trades": S.trades_payload(rows)})
    out = frames(tmp_path, r, ["gr-legs", "gr-legs-totals", "gr-legs-unexplained"])
    svg = S.one_svg(out["gr-legs"])
    assert len({e.get("data-i") for e in S.with_class(svg, "rect", "ch-seg")}) == 2, (
        "a trade whose post-mortem is not complete was drawn as an explained bar")
    unex = out["gr-legs-unexplained"]
    assert unex.count("not explained:") == 3 and "Not explained: 3 of 5" in unex
    assert "partly explained" in unex and "the exit book was not recorded" in unex
    assert "-$24.60" in unex
    # ...and the totals are the two complete trades only, to the cent.
    assert "-$5.12" in out["gr-legs-totals"] and "-$29.72" not in out["gr-legs-totals"]
    assert "the book was not recorded at 10:40" in unex and "could not be read" in unex
    assert "1 simulated trade not counted" in unex
    assert "-$20.24" in unex and "net" in out["gr-legs-totals"]
    # Totals are the sum of what was drawn, to the cent: -15.12 + 10.00.
    assert "-$5.12" in out["gr-legs-totals"]


def test_a_null_leg_was_stacked_as_a_zero(tmp_path):
    t = S.trade(S.TODAY, "13:00", "14:49", net=-15.12)
    t["postmortem"]["legs"][0]["usd"] = None                       # the move was not measured
    out = frames(tmp_path, S.routes(**{"/api/trades": S.trades_payload([t])}), ["gr-legs", "gr-legs-totals"])
    segs = S.with_class(S.one_svg(out["gr-legs"]), "rect", "ch-seg")
    assert "move" not in {s.get("data-leg") for s in segs}
    assert "1 unknown" in out["gr-legs-totals"]


def test_money_confidence_progress_drew_a_missing_probability_as_zero(tmp_path):
    out = frames(tmp_path, S.routes(), ["gr-mc"])
    figs = re.findall(r'<figure class="chart".*?</figure>', out["gr-mc"], re.S)
    assert len(figs) == 2
    days, prob = S.one_svg(figs[0]), S.one_svg(figs[1])
    assert {e.get("data-x") for e in S.with_class(days, "rect", "ch-bar")} == {
        "all strategies", "opening_drive", "mean_reversion"}
    drawn = {e.get("data-x"): float(e.get("data-v")) for e in S.with_class(prob, "rect", "ch-bar")}
    assert "mean_reversion" not in drawn, "a missing probability was drawn as a bar"
    assert drawn["opening_drive"] == pytest.approx(0.31)
    assert "no reading yet" in figs[1]
    floor = next(e for e in days.iter("line") if "ch-floor" in S.cls(e))
    assert floor.get("data-v") == "30"


# ================================================================= the news
def test_the_news_feed_buried_a_story_the_classifier_could_not_place(tmp_path):
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the News tab, so
    `renderNewsFeed` is no longer called from `refresh()`/`paint()` -- this calls it directly
    (it is left defined, with its own direct unit tests like this one, per CLAUDE.md's "a
    component that is built, tested and never called is not a feature": the point here is that
    it IS still tested, deliberately, just not wired into the live refresh loop any more)."""
    def cl(headline, age, timing, **kw):
        return {"headline": headline, "age_s": age, "timing": timing, "event_class": "UNCLASSIFIED",
                "sources": ["a.com", "b.com"], "source_count": 2, "confidence": 0.12,
                "band": "none", "blockers": [], "history": None, "reasons": [],
                "confidence_after_ceiling": 0.0,
                "action": "watch", "direction": "unclear", "extra_headlines": [], **kw}
    nw = {"unscheduled": [cl("Old unscheduled", 9000, "unscheduled")],
          "scheduled": [cl("Fresh scheduled", 120, "scheduled")],
          "unknown": [cl("Middle unplaced", 3000, "unknown", extra_headlines=["x", "y"]),
                      cl("No age <b>unplaced</b>", None, "unknown")],
          "social": [], "social_count": 0, "upcoming": [], "calendar": [],
          "fresh_clusters": 4, "filtered_as_old": 10, "window_hours": 24.0}
    out = run_page(
        f"renderNewsFeed({js(nw)});"
        " __out={feed:__els['news-feed'].innerHTML, fresh:__els['feed-fresh'].textContent};",
        tmp_path=tmp_path)
    heads = re.findall(r'<div class="fh">(.*?)</div>', out["feed"])
    assert heads[:3] == ["Fresh scheduled", "Middle unplaced", "Old unscheduled"], heads
    assert heads[3].startswith("No age"), "a story of unknown age is not last"
    assert "&lt;b&gt;" in out["feed"] and "<b>unplaced" not in out["feed"]
    assert out["feed"].count("could not be placed") == 2
    assert "+2 more headlines" in out["feed"] and "a.com, b.com" in out["feed"]
    assert "Newest story 2 min old" in out["fresh"] and "10 older hidden" in out["fresh"]
    gone = run_page("renderNewsFeed(null); __out=__els['feed-fresh'].textContent;",
                    tmp_path=tmp_path)
    assert "No reading" in gone


# =========================================================== lazy rendering
def test_every_tab_was_redrawn_on_every_poll(tmp_path):
    """LAYOUT C (26 Nov 2026): there is no `want(tab)` and no tab to wait for. Every panel is drawn at each poll from the reads in hand,
    a closed section too (each in its own `draw`, so one that throws does not stop the others), and an address that names an old tab
    changes nothing about that. Opening a section is a click on a `<details>`: it makes no request and moves no data (the page lock)."""
    body = """
const before={lab:__els['lab'].innerHTML, graphs:__els['gr-equity'].innerHTML,
              home:__els['home-today'].innerHTML, hdr:__els['c-live'].textContent};
const n0=Object.values(__fetches).reduce((a,b)=>a+b,0);
window.location={hash:'#shadow'}; onHashChange();
const n1=Object.values(__fetches).reduce((a,b)=>a+b,0);
__out={before, labAfter:__els['lab'].innerHTML, hasWant:typeof want, hasCur:typeof currentTab, requests:n1-n0};"""
    out = go(tmp_path, S.routes(), body, pre="window.location={hash:'#paper'}; applyTab();")
    b = out["before"]
    assert b["lab"] and b["graphs"] and b["home"] and b["hdr"], "a panel was not drawn at the first poll"
    assert out["labAfter"], "the Lab was blank after the address changed"
    assert out["hasWant"] == "undefined" and out["hasCur"] == "undefined", "the page still holds a per-tab draw gate"
    assert out["requests"] == 0, "a hash change made a request"


# ==================================================== no panel vanished
def verify_ui_panels():
    tree = ast.parse(Path("scripts/verify_ui.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "PANELS":
            return ast.literal_eval(node.value)
    raise AssertionError("no PANELS in scripts/verify_ui.py")


class Where(HTMLParser):
    """Which place (a section of layout C, the always-visible block or the header) every element id sits in, and how often an id occurs.

    LAYOUT C (26 Nov 2026): the places are the `details.sec` sections (by their id), `#attention` and `<header>`."""

    def __init__(self):
        super().__init__()
        self.stack: list[tuple[str, str | None]] = []
        self.where: dict[str, str] = {}
        self.seen: dict[str, int] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in {"br", "meta", "link", "hr", "img", "input", "col"}:
            return
        classes = (a.get("class") or "").split()
        place = a.get("id") if tag == "details" and "sec" in classes else ("attention" if a.get("id") == "attention" else None)
        self.stack.append((tag, place))
        if "id" in a:
            self.seen[a["id"]] = self.seen.get(a["id"], 0) + 1
            where = next((p for _t, p in reversed(self.stack) if p), None)
            if where is None and any(t == "header" for t, _ in self.stack):
                where = "header"
            self.where[a["id"]] = where or "outside"

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


def placements():
    html = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", HTML)
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    w = Where()
    w.feed(html)
    return w


def test_a_panel_vanished_when_the_tabs_were_introduced(tmp_path):
    """Every panel `scripts/verify_ui.py` lists is on the page once, in a section, in the always-visible block or in the header (layout C,
    26 Nov 2026: it was "under a tab"), and each one draws something."""
    panels = verify_ui_panels()
    w = placements()
    assert len(panels) >= 40
    for label, eid, _empty in panels:
        assert eid in w.where, f"{label}: #{eid} is not on the page at all"
        assert w.seen[eid] == 1, f"#{eid} appears {w.seen[eid]} times"
        assert w.where[eid] in PLACES or w.where[eid] == "header", (
            f"{label}: #{eid} is in no section, not in the always-visible block and not in the header")
    assert {e for _l, e, _ in panels if w.where[e] == "header"} >= {"c-live", "c-session", "c-open"}
    assert "mcbanner" in {e for _l, e, _ in panels}, "the money-confidence banner is not in PANELS"
    # Every place holds panels.
    for t in PLACES:
        assert any(v == t for v in w.where.values()), t
    # And each panel RENDERS from the reads in hand, closed section or not.
    from tests.ui7_routes import in_session_routes
    routes = {**in_session_routes(), **{k: v for k, v in S.routes().items()
                                        if k in ("/api/pnl", "/api/trades", "/api/intraday")}}
    routes["/api/positions"] = [position()]
    by_place: dict[str, list] = {}
    for label, eid, empty in panels:
        by_place.setdefault(w.where[eid], []).append((label, eid, empty))
    for place in (*PLACES, "header"):
        ids = js([e for _l, e, _ in by_place.get(place, [])])
        body = ("paint(lastD);"
                f" const o={{}}; for(const id of {ids}) o[id]=(__els[id].innerHTML||__els[id].textContent||'').length;"
                " __out=o;")
        out = go(tmp_path, routes, body)
        for label, eid, empty in by_place.get(place, []):
            assert empty or out[eid] > 0, f"{label} (#{eid}) is blank in {place}"


# ============================================================ the theme
def _css():
    return re.search(r"<style>(.*?)</style>", HTML, re.S).group(1)


CHART_SEL = re.compile(r"\.chsvg|figure\.chart|\.chasof|\.chempty|\.chlegend|\.chnote|\.chsw|\.chtitle|\.chlink")


def _lum(hexcol: str) -> float:
    h = hexcol.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_a_chart_was_unreadable_in_one_theme():
    """Chart text and marks take their colours from the page's tokens, every
    token a chart uses is defined in EVERY theme the page has, and the text reads
    against the panel in each (WCAG 4.5:1)."""
    css = _css()
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    used: set[str] = set()
    for sel, body in rules:
        if not CHART_SEL.search(sel):
            continue
        for decl in body.split(";"):
            if ":" not in decl:
                continue
            prop, val = (x.strip() for x in decl.split(":", 1))
            if prop in {"fill", "stroke", "color", "background", "border", "border-left"} or "color" in prop:
                assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", val), (
                    f"{sel.strip()} paints a literal colour: {val}")
                used |= set(re.findall(r"var\((--[\w-]+)\)", val))
    assert {"--dim", "--fg", "--line", "--panel"} <= used | {"--panel"}
    # The script draws no literal colour either.
    chart_js = script_source()[script_source().index("// Charts (UI-3)"):script_source().index("async function refresh()")]
    assert not re.search(r"(fill|stroke|color|background)\s*[=:]\s*[\"']?\s*(#[0-9a-fA-F]{3,8}|rgb)", chart_js)
    # Themes: every block that defines the panel colour.
    themes = [m.group(1) for m in re.finditer(r"\{([^{}]*--panel\s*:[^{}]*)\}", css)]
    assert themes, "no theme defines --panel"
    for block in themes:
        defs = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);?", block))
        missing = (used | {"--panel"}) - set(defs) - {"--bg"} - {"--mono"}
        root_defs = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);?", css.split("*{box-sizing")[0]))
        assert not (missing - set(root_defs)), f"a theme does not define {missing - set(root_defs)}"
        panel = (defs.get("--panel") or root_defs["--panel"]).strip()
        for tok in ("--dim", "--fg"):
            col = (defs.get(tok) or root_defs[tok]).strip()
            assert _contrast(col, panel) >= 4.5, f"{tok} {col} on {panel} is {_contrast(col, panel):.2f}:1"


# ======================================================== inside the drawing
def test_a_chart_mark_or_label_ran_off_the_drawing(tmp_path):
    """Marks stay inside the plot, and every label inside the picture -- at the
    full and the phone-width geometry, with a long run of trades.

    UI-8 step 1 (2026-11-05) cut the Home minicharts trio (the "mini" geometry this test used
    to also check): there is only the one, full-size geometry for each chart now."""
    many = [S.trade(f"2026-09-{d:02d}", "10:00", "11:00", net=(-1) ** d * (d + 3.37), pm="complete")
            for d in range(10, 29)] + S.standard_trades()
    r = S.routes(**{"/api/trades": S.trades_payload(many),
                    "/api/intraday": S.intraday(gaps=(3,), missing=(50,))})
    ids = ["gr-equity", "gr-daily", "gr-cum", "gr-today", "gr-tsla", "gr-legs", "gr-mc"]
    for width in (1440, 390):
        out = go(tmp_path, r, "const o={}; for(const i of " + js(ids) + ") o[i]=__els[i].innerHTML; __out=o;",
                 pre=f"window.innerWidth={width};")
        for key in ids:
            for svg in S.all_svgs(out[key]):
                w, h = S.viewbox(svg)
                for e in svg.iter():
                    c = S.cls(e)
                    if e.tag == "circle":
                        assert 0 <= float(e.get("cx")) <= w and 0 <= float(e.get("cy")) <= h, (key, width)
                    elif e.tag == "rect" and ("ch-bar" in c or "ch-seg" in c):
                        x, y = float(e.get("x")), float(e.get("y"))
                        assert x >= 0 and x + float(e.get("width")) <= w + 0.01, (key, width, e.attrib)
                        assert y >= 0 and y + float(e.get("height")) <= h + 0.01, (key, width, e.attrib)
                    elif e.tag == "path" and e.get("d"):
                        for run in S.path_points(e.get("d")):
                            for x, y in run:
                                assert 0 <= x <= w and 0 <= y <= h, (key, width, (x, y))
                    elif e.tag == "text":
                        size = (5.4 if "mini" in S.cls(svg) else 6.0) * len((e.text or "").strip())
                        x, y = float(e.get("x")), float(e.get("y"))
                        anchor = e.get("text-anchor", "start")
                        lo, hi = {"middle": (x - size / 2, x + size / 2), "end": (x - size, x),
                                  "start": (x, x + size)}[anchor]
                        assert lo >= -0.5 and hi <= w + 0.5 and 0 <= y <= h, (
                            key, width, (e.text, e.attrib))
        # The phone geometry is narrower, not shrunk: the same drawing, fewer units.
        if width == 390:
            assert S.viewbox(S.one_svg(out["gr-equity"]))[0] < 400
            assert S.viewbox(S.one_svg(out["gr-tsla"]))[0] < 400
        else:
            assert S.viewbox(S.one_svg(out["gr-equity"]))[0] == 640
            assert S.viewbox(S.one_svg(out["gr-tsla"]))[0] == 960


def test_a_label_ran_off_the_right_edge_of_its_chart(tmp_path):
    """A category label whose centre is near the right edge ends AT the edge
    instead of being cut off ('14:4' at the phone width)."""
    g = {"w": 340, "h": 240, "l": 62, "r": 18, "t": 18, "b": 38, "mini": False}
    out = run_page("__out=chXLabels(" + js(g) + ",i=>[70,337][i],['start','14:49']);", tmp_path=tmp_path)
    labels = re.findall(r'<text class="ch-xtick" x="([\d.]+)"[^>]*text-anchor="(\w+)"[^>]*>([^<]*)<', out)
    assert [t for _x, _a, t in labels] == ["start", "14:49"]
    x, anchor, _ = labels[1]
    assert anchor == "end" and float(x) <= 338, labels
    # and two labels that would overlap are not both drawn
    crowded = run_page("__out=chXLabels(" + js(g) + ",i=>[70,90][i],['start','09-17']);", tmp_path=tmp_path)
    assert crowded.count("<text") == 1
