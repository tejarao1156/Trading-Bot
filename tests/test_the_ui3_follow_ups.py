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

import pytest

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_and_its_graphs import go
from tests.test_the_tabbed_page_in_a_real_browser import open_every_section, open_page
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
    page, errors, _requests = open_page(browser, width, height, tab="paper")
    open_every_section(page)            # layout C (26 Nov 2026): the table is in the section "Trades and results", shut on a first visit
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
    page, errors, _ = open_page(browser, 390, 844, tab="paper")
    open_every_section(page)            # layout C (26 Nov 2026): a shut section is not laid out; measure the page with all nine open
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
    page, errors, _ = open_page(browser, width, height, tab="paper",
                                routes=routes_for_the_tabs(**{"/api/switches": real}))
    # UI-8 step 1 (2026-11-05): the Switches table now sits inside the trust strip's
    # collapsed-by-default <details>; open it to measure it, same as a reader would who
    # clicked to see it.
    page.evaluate("() => { document.getElementById('sec-switches').open = true; }")      # layout C: the section Switches and settings
    # SEGREGATION step 4 (11 Nov 2026): one table for each strategy, and one shared table,
    # inside #switches. Each is measured against its own box, so no table may hide its .env
    # column behind a scrollbar.
    tables = page.evaluate("""() => [...document.querySelectorAll('#switches table')].map(table => {
      const box = table.parentElement;
      const th = [...table.querySelectorAll('thead th')].pop().getBoundingClientRect();
      const ox = getComputedStyle(box).overflowX;
      return {boxClient: box.clientWidth, boxScroll: box.scrollWidth, scrolls: ox === 'auto' || ox === 'scroll',
              lastRightInBox: th.right - box.getBoundingClientRect().left + box.scrollLeft, boxRight: box.getBoundingClientRect().right,
              rows: table.querySelectorAll('tbody tr').length};
    })""")
    sw = page.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    page.close()
    assert not errors, errors
    assert len(tables) == len(real["groups"]), f"{len(tables)} switches tables drawn"
    assert sum(m["rows"] for m in tables) >= 3
    for m in tables:
        # Layout C, fix round 1 (26 Nov 2026): an opened side section stays in its 362 px column (it is no longer lifted over the main
        # column: B1 of the review), so a Switches table of 866 px is wider than its box. The test's concern stands: the .env column must
        # not be clipped with no way to reach it. The box is its own horizontal scroll box, and the last column ends inside what it
        # scrolls to (`boxScroll`), so a reader reaches it by scrolling the box. The page itself does not scroll sideways.
        assert m["scrolls"] or m["boxScroll"] <= m["boxClient"], "a switches table is wider than its panel and its box does not scroll"
        assert m["lastRightInBox"] <= m["boxScroll"] + 1, "the .env column is clipped past the end of what the box scrolls to"
    assert sw[0] == sw[1], "the opened Switches section made the page scroll sideways"


# ------------------------------------------------------------ (b) not explained
def test_the_not_explained_list_was_cut_off_in_its_scroll_box(tmp_path):
    why = [{"t": {"occ_symbol": "TSLA261002P00335000", "closed_at": "2026-09-28T15:40:00-04:00",
                  "net": -i - 0.12}, "why": f"reason number {i}"} for i in range(1, 13)]
    out = run_page(f"""
      __out=notExplainedHtml({{not:{js(why)}, all:20, sim:0}});
    """, tmp_path=tmp_path)
    assert out.count("reason number") == 12, "a row of the list is missing"
    assert "max-height" not in out and 'class="scroll"' not in out, \
        "the list is inside a box that clips it"
    assert 'class="notexplained"' in out
    # The markup above used to be only half of it: a style rule on the class, or on a parent
    # box, can clip a list whose markup is clean, so this drew 25 rows with the page's real
    # stylesheet in a real browser inside #gr-legs-unexplained -- "Where the money went", the
    # Graphs-tab section this list lived in. UI-8 step 1 (dashboard-and-shadow-learning
    # redesign, 2026-11-05) cut that whole section with the rest of the Graphs tab's clutter
    # (plan section 5), so there is no real container left to integration-test this list
    # inside; `frameLegs`/`notExplainedHtml` are left defined (this file's own direct call
    # above still proves the list's own markup carries no clipping box) but are no longer
    # drawn onto any live page.
    assert 'id="gr-legs-unexplained"' not in INDEX.read_text(encoding="utf-8")


# ------------------------------------------------------------ (c) home said it twice
def test_home_repeated_the_blockers_text(tmp_path):
    routes = in_session_routes()
    routes["/api/blockers"] = {**routes["/api/blockers"], "binding_factor": "news",
                               "verdict": "VERDICT-SENTENCE-ONCE"}
    out = go(tmp_path, routes, """
      __out={home:__els['home-today'].innerHTML + (__els['home-stop']||{}).innerHTML,
             panel:__els['blockers'].innerHTML};""")
    everything = out["home"] + out["panel"]
    # 5 Dec 2026 (removal, group G1): the news funnel (verdict and binding factor) is no longer drawn; the
    # rule it guarded is that the sentence is never said twice, which holds at zero as well.
    assert everything.count("VERDICT-SENTENCE-ONCE") <= 1, \
        "the binding factor and its verdict are said twice on Home"
    assert "Binding now" not in out["panel"]
    html = INDEX.read_text(encoding="utf-8")
    assert 'id="home-stop"' not in html and 'id="home-blockers"' in html


# ------------------------------------------------------------ (d) news twice
def test_the_news_tab_cross_referencing_is_cut_with_the_tab(tmp_path):
    """Retired, not deleted blind: this used to prove one listed story in EACH of the three
    News-tab columns (unscheduled, scheduled, the bucket the classifier could not place) plus
    one no column lists, each carrying its own reasoning exactly once across "Breaking news"
    and "Will this news make it buy?" -- an integration across four functions
    (`renderNewsFeed`, `renderNewsToTrade`, `shownClusters`, `reasonsById`). UI-8 step 1
    (dashboard-and-shadow-learning redesign, 2026-11-05) cut the whole News tab (already
    disconnected from every live decision since 2 Nov); none of those four are called from
    `refresh()`/`paint()` any more, so there is no live cross-referencing left to prove. Each
    function is left defined, and `renderNewsFeed` specifically still has its own direct test
    in test_the_tabbed_page_and_its_graphs.py."""
    assert "function renderNewsFeed(" in INDEX.read_text(encoding="utf-8")
    assert 'dr("news",' not in INDEX.read_text(encoding="utf-8")
    assert 'id="news-unsched"' not in INDEX.read_text(encoding="utf-8")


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
