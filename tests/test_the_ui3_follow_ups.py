"""The UI-3 follow-ups, seen on the verified live page (UI-2b item 6, none blocking).

(a) the closed-trades table was 908 px wide inside an 816 px panel at 1440 px, so the
    "closed by" and "venue" columns sat behind a horizontal scrollbar -- the reason a
    trade ended was hidden;
(b) the "not explained" list on Graphs was clipped in its scroll box;
(c) Home said what is stopping a trade twice (a one-line summary and the full panel);
(d) the News tab showed the same stories in "Breaking news" and in "Will this news make
    it buy?";
(e) the cumulative-net chart's last label was a cent off the account's realised figure
    with no note, where the equity chart carries one.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import re

import pytest

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_and_its_graphs import go
from tests.test_the_tabbed_page_in_a_real_browser import open_page
from tests.ui7_routes import in_session_routes

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


# ------------------------------------------------------------ (a) the trades table
@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 800), (1920, 1080)])
def test_the_closed_trades_columns_sat_behind_a_scrollbar(browser, width, height):
    page, errors, _requests = open_page(browser, width, height, tab="trades")
    m = page.evaluate("""() => {
      const table = document.querySelector('#trades').closest('table');
      const box = table.parentElement;
      const th = [...table.querySelectorAll('thead th')];
      const right = (label) => { const e = th.find(x => x.textContent.trim() === label);
        return e ? e.getBoundingClientRect().right : null; };
      const sec = box.closest('section').getBoundingClientRect();
      const days = document.querySelector('#days').closest('section').getBoundingClientRect();
      return {tableW: table.getBoundingClientRect().width, boxClient: box.clientWidth,
              boxScroll: box.scrollWidth, boxRight: box.getBoundingClientRect().right,
              closedByRight: right('Closed by'), venueRight: right('Venue'),
              secBottom: sec.bottom, daysTop: days.top, daysLeft: days.left, secLeft: sec.left};
    }""")
    page.close()
    assert not errors, errors
    assert m["boxScroll"] <= m["boxClient"], (
        f"the trades table is {m['tableW']:.0f}px in a {m['boxClient']}px panel at {width}: "
        "its columns sit behind a horizontal scrollbar")
    assert m["closedByRight"] <= m["boxRight"] and m["venueRight"] <= m["boxRight"], \
        "'closed by' or 'venue' is clipped by the panel"
    assert m["daysTop"] >= m["secBottom"] - 1, "the trading-days panel is not stacked beneath the table"
    assert abs(m["daysLeft"] - m["secLeft"]) <= 2


def test_the_trades_table_kept_its_columns_on_a_phone(browser):
    """Full width is not a promise to fit a phone: it scrolls inside its own panel and
    never pushes the page sideways (the existing guarantee)."""
    page, errors, _ = open_page(browser, 390, 844, tab="trades")
    sw = page.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    page.close()
    assert not errors and sw[0] == sw[1]


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 800)])
def test_the_env_line_column_of_the_switches_sat_behind_a_scrollbar(browser, width, height):
    """The first Switches table kept the sticky-column class, whose cells never wrap:
    'what it does' ran 841 px and the .env line, the column the panel exists for, was
    off the right edge of its box."""
    import datetime as dt

    from tbot.config import load_config
    from tbot.web.api import DashboardState, _switches_payload
    from tests.test_the_tabbed_page_in_a_real_browser import routes_for_the_tabs
    real = _switches_payload(DashboardState(config=load_config({})), dt.datetime.now(dt.UTC))
    page, errors, _ = open_page(browser, width, height, tab="system",
                                routes=routes_for_the_tabs(**{"/api/switches": real}))
    m = page.evaluate("""() => {
      const table = document.querySelector('#switches').closest('table');
      const box = table.parentElement;
      const th = [...table.querySelectorAll('thead th')].pop().getBoundingClientRect();
      return {boxClient: box.clientWidth, boxScroll: box.scrollWidth,
              lastRight: th.right, boxRight: box.getBoundingClientRect().right,
              rows: table.querySelectorAll('tbody tr').length};
    }""")
    page.close()
    assert not errors, errors
    assert m["rows"] >= 3
    assert m["boxScroll"] <= m["boxClient"], "the switches table is wider than its panel"
    assert m["lastRight"] <= m["boxRight"], "the .env column is clipped"


# ------------------------------------------------------------ (b) not explained
def test_the_not_explained_list_was_cut_off_in_its_scroll_box(browser, tmp_path):
    why = [{"t": {"occ_symbol": "TSLA261002P00335000", "closed_at": "2026-09-28T15:40:00-04:00",
                  "net": -i - 0.12}, "why": f"reason number {i}"} for i in range(1, 13)]
    out = run_page(f"""
      __out=notExplainedHtml({{not:{js(why)}, all:20, sim:0}});
    """, tmp_path=tmp_path)
    assert out.count("reason number") == 12, "a row of the list is missing"
    assert "max-height" not in out and 'class="scroll"' not in out, \
        "the list is inside a box that clips it"
    assert 'class="notexplained"' in out
    # The markup above is only half of it: a style rule on the class, or on a parent
    # box, can clip a list whose markup is clean. Draw 25 rows with the page's real
    # stylesheet in a real browser and require the last row inside every box that clips
    # (nothing to scroll to find the reason a trade was not explained).
    page, errors, _ = open_page(browser, 1440, 900, tab="graphs")
    m = page.evaluate("""() => {
      const why = Array.from({length: 25}, (_, i) => ({t: {occ_symbol: 'TSLA261002P00335000',
        closed_at: '2026-09-28T15:40:00-04:00', net: -(i + 1) - 0.12}, why: 'reason number ' + (i + 1)}));
      const host = document.getElementById('gr-legs-unexplained');
      host.innerHTML = notExplainedHtml({not: why, all: 30, sim: 0});
      const list = host.querySelector('.notexplained');
      const rows = [...list.querySelectorAll('tbody tr')];
      const last = rows[rows.length - 1].getBoundingClientRect();
      const clippers = [];
      for (let el = list; el && el !== document.body && el !== document.documentElement;
           el = el.parentElement) {
        const cs = getComputedStyle(el);
        const clips = cs.overflowY !== 'visible';
        clippers.push({tag: el.tagName + (el.id ? '#' + el.id : '') + (el.className ? '.' + el.className : ''),
          clips, maxHeight: cs.maxHeight, height: el.clientHeight, content: el.scrollHeight,
          bottom: el.getBoundingClientRect().bottom});
      }
      return {rows: rows.length, lastBottom: last.bottom, clippers,
              shown: getComputedStyle(list).display};
    }""")
    page.close()
    assert not errors, errors
    assert m["rows"] == 25 and m["shown"] != "none"
    for c in m["clippers"]:
        assert c["maxHeight"] == "none", f"{c['tag']} caps its height at {c['maxHeight']}"
        if c["clips"]:
            assert c["content"] <= c["height"] + 1, \
                f"{c['tag']} holds {c['content']}px in {c['height']}px: the list is cut off"
            assert m["lastBottom"] <= c["bottom"] + 1, \
                f"the last row ends below the bottom of {c['tag']}"


# ------------------------------------------------------------ (c) home said it twice
def test_home_repeated_the_blockers_text(tmp_path):
    routes = in_session_routes()
    routes["/api/blockers"] = {**routes["/api/blockers"], "binding_factor": "news",
                               "verdict": "VERDICT-SENTENCE-ONCE"}
    out = go(tmp_path, routes, """
      __out={home:__els['home-today'].innerHTML + (__els['home-stop']||{}).innerHTML,
             panel:__els['blockers'].innerHTML};""")
    everything = out["home"] + out["panel"]
    assert everything.count("VERDICT-SENTENCE-ONCE") == 1, \
        "the binding factor and its verdict are said twice on Home"
    assert "Binding now" in out["panel"]
    html = INDEX.read_text(encoding="utf-8")
    assert 'id="home-stop"' not in html and 'id="home-blockers"' in html


# ------------------------------------------------------------ (d) news twice
def test_the_news_tab_showed_the_same_story_twice(tmp_path):
    """One listed story in EACH of the three columns (unscheduled, scheduled, and the
    bucket the classifier could not place) plus one no column lists. Each listed story
    carries its own reasoning under it and is not drawn again in the reasoning panel;
    the unlisted one keeps its card there."""
    routes = in_session_routes()
    news, n2t = routes["/api/news"], routes["/api/news_to_trade"]
    columns = ("unscheduled", "scheduled", "unknown")
    shown = {}
    for bucket in columns:
        assert news[bucket], f"the fixture has no {bucket} story to check"
        shown[bucket] = news[bucket][0]
    assert len({s["headline"] for s in shown.values()}) == 3
    base = n2t["stories"][0]
    n2t["stories"] = [
        {**base, "cluster_id": s["cluster_id"], "headline": s["headline"],
         "verdict": f"VERDICT-FOR-THE-{bucket.upper()}-STORY"} for bucket, s in shown.items()
    ] + [{**base, "cluster_id": "a-cluster-the-columns-do-not-list",
          "headline": "A rated story the columns do not list", "verdict": "VERDICT-FOR-THE-OTHER"}]
    out = go(tmp_path, routes, """
      __out={unscheduled:__els['news-unsched'].innerHTML, scheduled:__els['news-sched'].innerHTML,
             unknown:(__els['news-unknown']||{}).innerHTML||"", n2t:__els['n2t'].innerHTML};""")
    for bucket, story in shown.items():
        mine = f"VERDICT-FOR-THE-{bucket.upper()}-STORY"
        everything = out["unscheduled"] + out["scheduled"] + out["unknown"] + out["n2t"]
        assert everything.count(story["headline"]) == 1, \
            f"the {bucket} story is listed in both panels"
        assert mine in out[bucket], f"the {bucket} story's reasoning is not under it"
        assert mine not in out["n2t"], f"the {bucket} story's reasoning is drawn again below"
        for other in columns:
            if other != bucket:
                assert mine not in out[other], f"the {bucket} reasoning sits under another column"
        # The reasoning sits UNDER its story, inside the same card.
        card = re.search(re.escape(story["headline"]) + r".*?" + mine, out[bucket], re.S)
        assert card and "<h3>" not in card.group(0).split(story["headline"], 1)[1], \
            "the reasoning was drawn as a second story card"
    assert out["n2t"].count("A rated story the columns do not list") == 1
    assert "VERDICT-FOR-THE-OTHER" in out["n2t"], "a story no column lists lost its reasoning"


def test_every_rated_story_was_listed_nowhere_when_the_columns_hold_it(tmp_path):
    """All rated stories are in the columns: the reasoning panel says so, in words,
    rather than drawing an empty box."""
    routes = in_session_routes()
    news, n2t = routes["/api/news"], routes["/api/news_to_trade"]
    shown = (news["unscheduled"] or news["scheduled"] or news["unknown"])[0]
    n2t["stories"] = [{**n2t["stories"][0], "cluster_id": shown["cluster_id"]}]
    out = go(tmp_path, routes, "__out=__els['n2t'].innerHTML;")
    assert "Every rated story is listed under Breaking news above" in out


# ------------------------------------------------------------ (e) the cents note
def cum(tmp_path, realised, *, count=None, tier_webull=True):
    rows = S.standard_trades()
    acct = {"available": True, "realised_by_venue": [
        {"venue": "webull" if tier_webull else "simulator", "net": realised, "trips": len(rows),
         "simulated": not tier_webull, "cross_venue": False, "counted": True}]}
    return run_page(f"""
      const tr={js(S.trades_payload(rows, count=count))};
      const ser=serTrades(tr,{js(S.pnl())},false,{js(acct)});
      const D={{tr,pl:{js(S.pnl())},acct:{js(acct)},at:Date.now()}};
      __out={{made:ser.made, frame:frameTrades(D,chFull(),false,"ch-cum",false)}};
    """, tmp_path=tmp_path)


def test_the_cumulative_chart_was_a_cent_off_with_no_note(tmp_path):
    exact = cum(tmp_path, -39.96)
    assert "equals the Account panel's realised figure at Webull, -$39.96" in exact["made"]
    cents = cum(tmp_path, -39.95)
    assert "-$0.01 apart" in cents["made"] or "$0.01 apart" in cents["made"]
    assert "cents rounding" in cents["made"]
    assert "cents rounding" in cents["frame"], "the note is on the series but not under the chart"
    far = cum(tmp_path, -30.00)
    assert "a difference of $9.96" in far["made"] and "cents rounding" not in far["made"]


def test_the_cumulative_note_compared_a_partial_record_with_the_account(tmp_path):
    """Only the newest N trades were served: the total starts at the first of those, so
    it is not the account's figure and no reconciliation is claimed."""
    cut = cum(tmp_path, -39.96, count=40)
    assert "Account panel" not in cut["made"] and "Only the newest" in cut["made"]
    sim = cum(tmp_path, -39.96, tier_webull=False)
    assert "Account panel" not in sim["made"], "a simulator row was reconciled as Webull's"
