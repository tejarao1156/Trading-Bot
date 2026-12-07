"""Dashboard layout C, group 1 (26 Nov 2026): the frame. One page of fixed sections in two columns, the held lots with Sell
and the money line first, and the page's three tabs gone.

The research notes are ``docs/audit/research/ui-c-group1-frame-2026-11-26.md`` and the A notes it builds on (steps 3, 4a and 4b;
local only: ``docs/audit/`` is git-ignored). His words, Thu 26 Nov 2026, 17:23:41 ET: "i like option c can you go from opetion a to
c?" and, from his nine answers of 13:40:02 ET, "1. Open now (held lots with Sell) at the top: yes" and "2. Close the listed
sections by default: yes".

Each test is named after the mistake it prevents. The real-browser tests serve the page from disk into Chromium
(``tests/test_the_tabbed_page_in_a_real_browser.py`` does the same), answer every ``/api/*`` request from synthetic routes, and
skip only when Chromium cannot launch. A section is opened with the browser's own ``<details>`` (``details.open = true``); the page
itself sends nothing for it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests import ui3_support as S
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs
from tests.ui7_support import position

sync_api = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]
HTML = INDEX.read_text(encoding="utf-8")
SIZES = [(1440, 900), (390, 844)]
SECTIONS = ("sec-chart", "sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health", "sec-market", "sec-switches",
            "sec-logs")
SIDE = ("sec-health", "sec-money", "sec-why", "sec-learning", "sec-market", "sec-switches", "sec-logs")
WIDE = ("sec-chart", "sec-trades", "sec-strategies")      # 7 Dec 2026: the Tesla chart is first in the wide area (part P2)
IDS_BEFORE = ROOT / "tests" / "fixtures" / "page_ids_before_layout_c.json"
IDS_THAT_WENT = frozenset({
    # the tabs and what held them (step 4a)
    "tabs", "pane-paper", "pane-shadow", "pane-data", "trust-detail", "tab-age-shadow",
    # Current trades listed the held lots a second time, with no Sell (step 3)
    "home-pos-sec", "homepos", "homeposasof", "homepos-note", "t-home-pos",
    # the header's level chip, week and all-time chips (step 7): the words are in c-live, the money line holds the other two
    "c-level", "c-pnl-week", "c-pnl-all",
})

# 5 Dec 2026 (removal of every strategy but long_term, group G1; plan Table 2): these ids went with the panels of the
# removed strategies (the drive chip and its earn-back panel, the signal desk's line, exit arms, the Strategy lab, MACD/RSI and
# its watch, the shadow boxes, glance table and trades, the pre-market call, parameter proposals, the rule loop, auto-promotion,
# Top picks, the readiness gate, the learning summary and the drive-lock notes).
IDS_REMOVED_5_DEC_2026 = frozenset({
    "all-trades-shadow",
    "all-trades-shadow-sec",
    "c-drive",
    "deskline",
    "drive-earn-back",
    "drive-earn-back-sec",
    "exitarms",
    "exitarms-asof",
    "exitarms-note",
    "exitarms-sec",
    "exitarms-state",
    "lab",
    "labgate",
    "labnote",
    "learning",
    "learnjudged",
    "learnwindownote",
    "macdrsi",
    "macdrsi-asof",
    "macdrsi-head",
    "macdrsi-note",
    "macdrsi-rows",
    "macdrsi-sec",
    "mw-asof-tsla",
    "mw-body-tsla",
    "mw-learned",
    "mw-note-tsla",
    "mw-sec-tsla",
    "mw-state",
    "mw-static-tsla",
    "parameter-proposals",
    "parameter-proposals-sec",
    "pm-look",
    "pm-never",
    "pm-outage",
    "pm-state",
    "premarket",
    "premarket-asof",
    "premarket-note",
    "premarket-sec",
    "readygate",
    "readynotes",
    "readysummary",
    "rule-loop",
    "rule-loop-sec",
    "shadow-auto-promotions",
    "shadow-auto-promotions-sec",
    "shadow-stats",
    "shadow-stats-sec",
    "shadownote",
    "shadowstatus",
    "signals",
    "signalsnote",
    "strategy-boxes-shadow",
    "strategy-boxes-shadow-sec",
    "t-all-trades-shadow",
    "t-drive-earn-back",
    "t-exitarms",
    "t-lab",
    "t-macdrsi",
    "t-mw-tsla",
    "t-parameter-proposals",
    "t-premarket",
    "t-readytier",
    "t-rule-loop",
    "t-shadow",
    "t-shadow-auto-promotions",
    "t-shadow-stats",
    "t-signals",
    "t-strategy-boxes-shadow",
    "top-picks",
})


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def _many(n: int) -> list[dict]:
    return [position(f"TSLA2610{10 + i:02d}C00{360 + i:03d}000", mark=1.0 + i / 100) for i in range(n)]


def _top(page, selector: str):
    return page.evaluate("""(s) => { const e = document.querySelector(s); if (!e) return null;
        const b = e.getBoundingClientRect(); return Math.round(b.top + window.scrollY); }""", selector)


def _rect(page, selector: str):
    return page.evaluate("""(s) => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect();
        return {x: Math.round(b.left), y: Math.round(b.top + window.scrollY), w: Math.round(b.width), h: Math.round(b.height)}; }""",
                         selector)


def _open(page, *ids: str) -> None:
    page.evaluate("(ids) => ids.forEach(i => { document.getElementById(i).open = true; })", list(ids))
    page.wait_for_timeout(250)


def _close(page, *ids: str) -> None:
    page.evaluate("(ids) => ids.forEach(i => { document.getElementById(i).open = false; })", list(ids))
    page.wait_for_timeout(150)


def _refresh(page) -> None:
    page.evaluate("async () => { await refresh(); }")
    page.wait_for_timeout(150)


def _y(page) -> int:
    return page.evaluate("() => Math.round(window.scrollY)")


# ----------------------------------------------------------------------------------- step 3: the held lots and the money line first
@pytest.mark.parametrize("width,height", SIZES)
def test_the_sell_button_was_far_down_one_tab_and_missing_on_the_others(browser, width, height):
    """The Sell button was 4,823 px down the Paper tab at 1440 wide (10,001 px on a phone) and not on the page at all on the Shadow
    and Data tabs. The held lots with Sell are the first thing in the page's content now, so the first Sell button is on the first
    screen, whatever address the page was opened with."""
    for tab in (None, "paper", "shadow", "data"):
        page, errors, _ = open_page(browser, width, height, tab=tab)
        sell = _top(page, "button.lc-act")
        assert sell is not None, f"no Sell button on the page opened with {tab!r}"
        assert sell < height, f"the first Sell button is {sell}px down a {height}px screen (opened with {tab!r})"
        page.close()
        assert not errors, errors


def test_the_held_lots_were_listed_twice(browser):
    """Current trades listed the lots the book holds a second time, with no Sell, beside Open positions. There is one list of held
    lots now, with one Sell button for each lot."""
    page, errors, _ = open_page(browser)
    assert page.evaluate("() => !document.getElementById('homepos') && !document.getElementById('home-pos-sec')")
    rows = page.evaluate("() => document.querySelectorAll('#positions tr').length")
    sells = page.evaluate("() => document.querySelectorAll('#positions button.lc-act').length")
    assert rows == 2 and sells == 2, (rows, sells)
    assert page.evaluate("() => document.querySelectorAll('button.lc-act').length") == 2, "a Sell button outside the held list"
    assert "Current trades" not in HTML
    page.close()
    assert not errors, errors


def _pnl_with_se() -> dict:
    many = {"mean": 3.06, "se": 10.77, "lower": -14.7, "sessions": 12, "se_sessions": 16.3, "lower_sessions": -25.9, "se_why": None,
            "df": 105}
    one = {"mean": -8.45, "se": None, "lower": None, "sessions": 1, "se_sessions": None, "lower_sessions": None,
           "se_why": "one session: the lots of one day are not independent"}
    return S.pnl(today={**S.window(3, 1, -25.36, 0.36), **one}, week={**S.window(10, 4, -39.96, 1.2), **many},
                 all_time={**S.window(106, 40, 324.26, 9.0), **many})


def test_the_money_line_drew_a_total_without_its_n_and_se(browser):
    """The money line holds today, this week and all time. Each realised figure shows its trade count and the served standard error,
    or says why there is none: the words are the ones the header chips carried before they left the header."""
    routes = routes_for_the_tabs(**{"/api/pnl": _pnl_with_se()})
    page, errors, _ = open_page(browser, routes=routes)
    cells = page.evaluate("() => document.getElementById('home-today').innerText").lower()      # headings are drawn in capitals
    for needle in ("Today", "This week", "All time", "3 trades", "10 trades", "106 trades", "SE n/a (one session)",
                   "mean +$3.06 a lot, SE ±$10.77", "every strategy that closed a lot"):
        assert needle.lower() in cells, f"the money line does not say {needle!r}: {cells!r}"
    titles = page.evaluate("() => [...document.querySelectorAll('#home-today [title]')].map(e => e.title).join(' | ')")
    assert "one-sided 95%, t" in titles and "a reading, not a finding" in titles, titles
    page.close()
    assert not errors, errors


def test_the_money_line_said_zero_for_a_window_that_did_not_answer(browser):
    """A `/api/pnl` that did not answer is "no reading" for each window, never "$0.00"."""
    routes = routes_for_the_tabs()
    routes.pop("/api/pnl")
    page, errors, _ = open_page(browser, routes=routes)
    cells = page.evaluate("() => document.getElementById('home-today').innerText")
    assert "no reading" in cells and "$0.00" not in cells, cells
    page.close()
    assert not [e for e in errors if "404" not in e], errors             # the 404 is the route this test took away


def test_the_held_cell_called_an_unknown_mark_zero(browser):
    """A held lot with no price makes "unrealised" unknown. It is drawn as unknown, never as a smaller sum or as $0.00."""
    routes = routes_for_the_tabs(**{"/api/positions": [position(), position("TSLA261002C00360000", mark=None)]})
    page, errors, _ = open_page(browser, routes=routes)
    held = page.evaluate("""() => ([...document.querySelectorAll('#home-today .hfig')]
        .find(e => /Held now/i.test(e.innerText)) || {innerText: 'NO HELD NOW CELL'}).innerText""")
    assert "2 lots" in held and "unknown (a price is missing)" in held, held
    page.close()
    assert not errors, errors


def test_the_held_cell_was_added_into_a_realised_total(browser):
    """Held now is a mark, not money made: it says so, and no realised figure is the sum of it and a net."""
    page, errors, _ = open_page(browser)
    held = page.evaluate("""() => ([...document.querySelectorAll('#home-today .hfig')]
        .find(e => /Held now/i.test(e.innerText)) || {innerText: 'NO HELD NOW CELL'}).innerText""")
    assert "marked, not realised" in held.lower() and "not realised: in no total on this page" in held, held
    cells = page.evaluate("() => document.getElementById('home-today').innerText")
    assert "-$25.36" in cells, "today's served net is not drawn as served"
    page.close()
    assert not errors, errors


def test_the_money_line_left_the_first_screen_behind_a_long_held_list(browser):
    """Ten held lots: the list scrolls inside a box that is at most 45% of the screen high, the first Sell button is on the first
    screen, and the money line is not pushed more than a quarter of a screen below it. Measured here at 1440 x 900: the money line
    starts 1,074 px down (813 px in the notes' step 3 alone: the standing-sell head sits between the lots and the money, and the
    column is 1,054 px wide, not 1,440)."""
    routes = routes_for_the_tabs(**{"/api/positions": _many(10)})
    page, errors, _ = open_page(browser, 1440, 900, routes=routes)
    assert page.evaluate("() => document.querySelectorAll('#positions button.lc-act').length") == 10
    box = page.evaluate("() => { const e = document.getElementById('positions-scroll'); return [e.clientHeight, e.scrollHeight]; }")
    assert box[0] <= 0.45 * 900 + 1 and box[1] > box[0], f"the held list is not a capped scroll box: {box}"
    assert _top(page, "button.lc-act") < 900
    assert _top(page, "#home-today") < 1.25 * 900, "the money line is more than a quarter of a screen below the first screen"
    page.close()
    assert not errors, errors


def test_an_unstamped_watch_quote_said_live_on_the_positions_table(browser):
    """A mark from the held watch is called "live" only when its quote carries the venue's own stamp; an unstamped one says how old
    it is and that it is not stamped, never "live"."""
    routes = routes_for_the_tabs(**{"/api/positions": [
        position(mark_source="watch", quote_stamp="stamped", mark_age_s=3.0),
        position("TSLA261002C00360000", mark_source="watch", quote_stamp="unstamped", mark_age_s=3.0)]})
    page, errors, _ = open_page(browser, routes=routes)
    rows = page.evaluate("() => [...document.querySelectorAll('#positions tr')].map(r => r.innerText.replace(/\\s+/g, ' '))")
    assert len(rows) == 2, rows
    stamped, unstamped = rows
    assert "live 3" in stamped, stamped
    assert "live 3" not in unstamped and "not stamped" in unstamped, unstamped
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------------------------- step 4a: one page, nine sections
def test_a_tab_survived_the_one_page_layout(browser):
    """No tab bar, no pane, no `body[data-tab]` rule: the page is one page. An old bookmark opens it with nothing changed."""
    page, errors, _ = open_page(browser, tab="shadow")
    assert page.evaluate("() => document.querySelectorAll('nav.tabs, a.tab, .pane').length") == 0
    assert page.evaluate("() => document.body.hasAttribute('data-tab')") is False
    page.close()
    assert not errors, errors
    for needle in ('class="tabs"', 'class="tab"', 'id="pane-', "body[data-tab", ".pane{", 'data-pane'):
        assert needle not in HTML, f"the page still carries {needle!r}"
    assert "const TABS" not in HTML and "function tabFromHash" not in HTML and "function chooseTab" not in HTML


def test_a_chart_link_pointed_at_a_tab_that_is_gone():
    """Every link the page writes into its markup or builds in its script that carries `data-tab` opens a SECTION (`open=sec-...`): the
    unreachable chart link of `chFrame` still said `data-tab="paper"` after the tabs went (found by the first run of the page set on the
    head), and an old tab name in the address is a no-op now."""
    values = re.findall(r'data-tab=\\?"([^"\\]*)\\?"', HTML)
    assert values, "the page has no data-tab link at all (the strip's link is built with one)"
    bad = [v for v in values if not (v.startswith("open=sec-") or v.startswith("${"))]
    assert not bad, f"a link on the page names a tab or a place that is not there: {bad}"
    assert not re.search(r'href="#(?:paper|shadow|data)"', HTML), "a link points at an old tab address"
    assert "full chart on Paper Trading" not in HTML


def test_a_panel_was_lost_when_the_tabs_went():
    """Every element id the page had before layout C is still in the page, or is one of the few named here that went with a
    decision of his (the tabs, Current trades, the header's level, week and all-time chips, the Shadow tab's age line)."""
    before = set(json.loads(IDS_BEFORE.read_text(encoding="utf-8")))
    now = set(re.findall(r'\bid="([^"]+)"', HTML))
    lost = sorted(before - now - IDS_THAT_WENT - IDS_REMOVED_5_DEC_2026)
    assert not lost, f"element ids that were on the page before layout C and are not now: {lost}"
    assert len(before) > 150, "the list of old ids is too short to prove anything"
    assert "c-level" not in now and "tabs" not in now
    assert not (IDS_REMOVED_5_DEC_2026 & now), "an id of a removed panel is back on the page"


@pytest.mark.parametrize("width,height", SIZES)
def test_a_section_was_open_on_a_first_visit(browser, width, height):
    """His answer 2: every listed section is closed on a first visit, the side column's too."""
    page, errors, _ = open_page(browser, width, height, tab=None)
    states = page.evaluate("() => [...document.querySelectorAll('details.sec')].map(d => [d.id, d.open])")
    assert sorted(i for i, _o in states) == sorted(SECTIONS), states
    assert not [i for i, o in states if o], f"sections open on a first visit: {[i for i, o in states if o]}"
    page.close()
    assert not errors, errors


def test_the_standing_sell_alarm_was_hidden_in_a_closed_section(browser):
    """The standing-sell head (the chip, the head and the banner) is the one alarm that is specifically actionable; its old section
    is closed now, so it sits in the always-visible block with the held lots."""
    page, errors, _ = open_page(browser)
    for eid in ("c-protection", "protectionhead", "protectionbanner"):
        where = page.evaluate("""(id) => { const e = document.getElementById(id); if (!e) return 'missing';
            return e.closest('details.sec') ? 'section' : e.closest('#attention') ? 'attention' : e.closest('header') ? 'header' : 'other'; }""",
                              eid)
        assert where in ("attention", "header"), f"#{eid} is {where}: a closed section hides it"
    page.close()
    assert not errors, errors


def test_an_opened_section_showed_old_figures_without_their_age(browser):
    """A route drawn in one section only is read once a minute while that section is closed (the last answer is kept). When it is
    older than two polls the section says so, closed or open. Once the section is open the next poll reads it and the line goes.
    5 Dec 2026 (removal, group G1): the one such route left is the strategy catalogue of the Switches section."""
    page, errors, _ = open_page(browser)
    page.evaluate("() => { for (const c of SLOW_READS.values()) c.readAt -= 40000; }")
    _refresh(page)
    shown = page.evaluate("""() => { const e = document.getElementById('sec-age-switches');
        return {hidden: e.hidden, text: e.textContent}; }""")
    assert shown["hidden"] is False and "read 4" in shown["text"] and "ago" in shown["text"], shown
    assert "once a minute" in shown["text"] and "at each poll" in shown["text"], shown
    _open(page, "sec-switches")
    _refresh(page)
    after = page.evaluate("() => document.getElementById('sec-age-switches').hidden")
    assert after is True, "the open section was read again and still said its figures were old"
    page.close()
    assert not errors, errors


def _status_reads(requests) -> int:
    return sum(1 for m, u in requests if m == "GET" and "/data/strategy_status" in u)


def test_a_closed_section_was_read_at_every_poll(browser):
    """The slow routes cost the bot's own process at each poll. With their sections closed they are read once a
    minute and the last answer is kept."""
    page, errors, requests = open_page(browser)
    base = _status_reads(requests)
    assert base >= 1, "the first poll did not read the strategy catalogue"
    for _ in range(3):
        _refresh(page)
    assert _status_reads(requests) == base, "a closed section's route was read at every poll"
    page.close()
    assert not errors, errors


def test_an_open_section_was_read_once_a_minute(browser):
    """With the section that draws a route open, the route is read at every poll: the reader sees current figures."""
    page, errors, requests = open_page(browser)
    _open(page, "sec-switches")
    base = _status_reads(requests)
    _refresh(page)
    _refresh(page)
    assert _status_reads(requests) >= base + 2, "an open section's route was not read at every poll"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_refresh_or_an_old_bookmark_moved_the_page(browser, width, height):
    """A repaint never scrolls the page; an address with no `open` pair (an old bookmark) changes nothing and is taken out of the
    address; a reload opens at the top."""
    page, errors, _ = open_page(browser, width, height, tab="shadow")
    assert _y(page) == 0 and page.evaluate("() => window.location.hash") == ""
    assert not page.evaluate("() => [...document.querySelectorAll('details.sec')].some(d => d.open)")
    page.close()
    page, errors, _ = open_page(browser, width, height, tab="open=all")
    page.evaluate("() => window.scrollTo(0, 1500)")
    page.wait_for_timeout(200)
    assert page.evaluate("() => document.documentElement.scrollHeight") > 3 * height
    before = _y(page)
    _refresh(page)
    _refresh(page)
    assert _y(page) == before, "a repaint moved the page"
    page.reload()
    page.wait_for_function("() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
    page.wait_for_timeout(400)
    assert _y(page) == 0, "a reload did not open at the top"
    page.close()
    assert not errors, errors


def test_an_open_link_was_applied_twice(browser):
    """`#open=sec-money` opens the section once, scrolls to it and is taken out of the address: a reload or a copied link does not
    open it again, and a later change of the address without the pair does not either."""
    page, errors, _ = open_page(browser, tab="open=sec-money")
    assert page.evaluate("() => document.getElementById('sec-money').open") is True
    assert page.evaluate("() => window.location.hash") == "", "the open pair stayed in the address"
    _close(page, "sec-money")
    page.evaluate("() => onHashChange()")
    assert page.evaluate("() => document.getElementById('sec-money').open") is False, "the section opened a second time"
    page.evaluate("() => { window.location.hash = 'open=sec-logs,sec-why'; }")
    page.wait_for_timeout(300)
    opened = page.evaluate("() => [...document.querySelectorAll('details.sec[open]')].map(d => d.id).sort()")
    assert "sec-logs" in opened and "sec-why" in opened and "sec-money" not in opened, opened
    assert page.evaluate("() => window.location.hash") == ""
    page.close()
    assert not errors, errors


def test_a_strip_link_pointed_at_a_tab(browser):
    """Every alert of the strip that links anywhere links to a section by `open=sec-...`, with equal `data-tab` and `href` halves
    (the page lock accepts a script-built link only so). A drawdown halt links to Money and risk, and the link opens it."""
    links = re.findall(r'link:"([^"]*)"', HTML)
    assert links, "the strip has no link at all"
    for link in links:
        assert re.fullmatch(r"open=sec-[a-z]+", link) and ("sec-" + link.split("sec-")[1]) in SECTIONS, f"a strip link is {link!r}"
    assert 'link:"paper"' not in HTML and 'link:"shadow"' not in HTML and 'link:"data"' not in HTML
    routes = routes_for_the_tabs(**{"/api/drawdown": S.drawdown(armed=True, latched=True, breached=True)})
    page, errors, _ = open_page(browser, routes=routes)
    link = page.evaluate("""() => { const a = document.querySelector('#gstrip a[data-tab]');
        return a ? [a.getAttribute('data-tab'), a.getAttribute('href'), a.textContent] : null; }""")
    assert link is not None and link[0] == "open=sec-money" and link[1] == "#open=sec-money", link
    assert "Money and risk" in link[2], link
    page.evaluate("() => document.querySelector('#gstrip a[data-tab]').click()")
    page.wait_for_timeout(300)
    assert page.evaluate("() => document.getElementById('sec-money').open") is True
    page.close()
    assert not errors, errors


def test_a_held_lot_alert_pointed_at_a_section_that_does_not_hold_it():
    """A stuck exit and a lot that cannot be sold are on the first screen already (the held lots): they carry no link."""
    for head in ("A HELD LOT CANNOT BE SOLD NOW",):
        line = next(ln for ln in HTML.splitlines() if f'head:"{head}"' in ln)
        assert "link:" not in line, line
    stuck = next(ln for ln in HTML.splitlines() if "out.push({head,cls:items.some" in ln)
    assert "link:" not in stuck, stuck


def test_the_open_sections_were_lost_on_reload(browser):
    """Which sections the reader opened is kept per viewer: a section opened is open again after a reload, one closed is not."""
    page, errors, _ = open_page(browser)
    _open(page, "sec-logs", "sec-market")
    _refresh(page)
    assert sorted(json.loads(page.evaluate("() => window.localStorage.getItem('tbot.open')"))) == ["sec-logs", "sec-market"]
    page.reload()
    page.wait_for_function("() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
    page.wait_for_timeout(300)
    opened = page.evaluate("() => [...document.querySelectorAll('details.sec[open]')].map(d => d.id).sort()")
    assert opened == ["sec-logs", "sec-market"], opened
    page.close()
    assert not errors, errors


def test_blocked_storage_stopped_the_page(browser):
    """Blocked storage is an empty answer: the page draws, every section is closed, and nothing is raised."""
    page, errors, _ = open_page(browser, block_storage=True)
    assert not page.evaluate("() => [...document.querySelectorAll('details.sec')].some(d => d.open)")
    assert page.evaluate("() => /ET$/.test(document.getElementById('c-updated').textContent)")
    _open(page, "sec-logs")
    _refresh(page)
    page.close()
    assert not errors, errors


def test_the_browser_check_passed_without_opening_the_folds():
    """`scripts/verify_ui.py` opens every <details> before it checks a panel (a closed fold has no text and no size), groups the
    panels by section, and says how many rows it checked of how many it was given: a check that saw nothing is a failure."""
    text = (ROOT / "scripts" / "verify_ui.py").read_text(encoding="utf-8")
    assert "querySelectorAll('details')" in text and "d.open = true" in text, "it never opens a fold"
    assert "details.sec" in text and "'attention'" in text
    assert re.search(r"checked \{[^}]*\} of \{[^}]*\} rows", text), "it does not say how many rows it checked of how many"
    assert "NOT CHECKED" in text, "a row in no group is dropped without a word"
    assert "#pane-paper" not in text and 'data-pane' not in text
    assert 'TABS = ("paper"' not in text
    for sid in SECTIONS:
        assert f'"{sid}"' in text, f"the browser check does not know {sid}"


# ----------------------------------------------------------------------------------- C's frame: two columns
def test_the_side_column_was_in_the_wrong_place_or_order():
    """The side column follows the main column and holds the seven sections in the order of the C mock-up: Health first. The two big
    sections sit under both columns, full width."""
    aside = HTML.index('<aside class="cside" id="cside"')
    end = HTML.index("</aside>", aside)
    in_aside = re.findall(r'<details class="sec" id="(sec-[a-z]+)"', HTML[aside:end])
    assert tuple(in_aside) == SIDE, in_aside
    assert HTML.index("</main>") < aside, "the side column is not after the main column"
    wide = HTML.index('<div class="cwide" id="cwide">')
    assert tuple(re.findall(r'<details class="sec" id="(sec-[a-z]+)"', HTML[wide:HTML.index("<footer>", wide)])) == WIDE
    assert end < wide
    main = HTML[HTML.index('<main class="content">'):HTML.index("</main>")]
    assert 'id="attention"' in main and 'class="sec"' not in main, "a section is still in the main column"


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 800)])
def test_a_side_section_opened_and_the_main_column_moved(browser, width, height):
    """An opened side section grows DOWN in the side column. Nothing above it or beside it moves: not the header, not the held lots and
    the money line, not the main column's width, not the scroll position. The two big sections under the columns are pushed down by the
    opened section (the way any accordion pushes what is below it) and are exactly where they were once it is closed again."""
    page, errors, _ = open_page(browser, width, height)
    still = ("#attention", "header", "#cside")
    before = {s: _rect(page, s) for s in still}
    below = {s: _rect(page, s) for s in ("#sec-trades", "#sec-strategies")}
    y0 = _y(page)
    for sid in SIDE:
        _open(page, sid)
        for s in ("#attention", "header"):
            assert _rect(page, s) == before[s], f"opening {sid} moved {s}: {before[s]} -> {_rect(page, s)}"
        side = _rect(page, "#cside")
        assert side["x"] == before["#cside"]["x"] and side["w"] == before["#cside"]["w"], f"opening {sid} moved or widened the side column"
        for s, r in below.items():
            now = _rect(page, s)
            assert now["x"] == r["x"] and now["w"] == r["w"] and now["y"] >= r["y"], f"opening {sid} moved {s} up or sideways: {r} -> {now}"
        assert _y(page) == y0, f"opening {sid} scrolled the page"
        assert page.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"), \
            f"opening {sid} made the page scroll sideways"
        _close(page, sid)
        assert {s: _rect(page, s) for s in below} == below, f"closing {sid} left the big sections out of place"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 800)])
def test_an_opened_side_section_was_too_narrow_for_its_panel(browser, width, height):
    """At 380 px five of the seven sections hold content wider than the column (Switches 741 px, Learning 645, Logs 587, Market 450,
    Health 437). An opened side section stays in its column (it is never lifted over the main column: B1 of the review of 26 Nov 2026),
    so its body is its own horizontal scroll box: nothing pokes out of the section, the page does not scroll sideways, and every
    scroll box inside it ends at the section's edge."""
    page, errors, _ = open_page(browser, width, height)
    for sid in SIDE:
        _open(page, sid)
        info = page.evaluate("""(id) => { const d = document.getElementById(id); const b = d.getBoundingClientRect();
            const body = d.querySelector(':scope > .secbody'); const cs = getComputedStyle(body);
            const out = [...d.querySelectorAll('*')].filter(e => { const r = e.getBoundingClientRect();
              if (!r.width) return false; let p = e.parentElement;
              while (p && p !== d) { const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll') return false; p = p.parentElement; }
              return r.right > b.right + 1; }).length;
            return {w: Math.round(b.width), right: Math.round(b.right), bodyOverflow: cs.overflowX, reach: body.scrollWidth - body.clientWidth, out,
                    page: document.documentElement.scrollWidth - document.documentElement.clientWidth}; }""", sid)
        assert info["bodyOverflow"] == "auto", f"{sid}: the opened body is not its own scroll box: {info}"
        assert info["out"] == 0, f"{sid} has {info['out']} elements past its edge outside a scroll box"
        assert info["page"] <= 0, f"{sid} made the page scroll sideways"
        _close(page, sid)
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 800)])
def test_the_closed_trades_table_lost_its_width_to_the_side_column(browser, width, height):
    """The two big sections (Trades and results, Strategies) sit under both columns, so today's closed-trades table keeps the width
    it had: the whole content width, not the column beside the side sections."""
    page, errors, _ = open_page(browser, width, height)
    for sid in WIDE:
        r = _rect(page, f"#{sid}")
        assert r["x"] <= 20 and r["w"] >= width - 40, f"{sid} is {r} at {width}: the side column took its width"
    side = _rect(page, "#cside")
    assert _rect(page, "#sec-trades")["y"] >= side["y"] + side["h"] - 2, "a big section starts beside the side column"
    page.close()
    assert not errors, errors


def test_the_side_column_hid_a_section_on_a_phone(browser):
    """At 390 wide there is one column: the held lots and the money line, then the seven side sections (one line each, closed), then
    the two big sections; every section is as wide as the page and nothing scrolls sideways."""
    page, errors, _ = open_page(browser, 390, 844)
    attn = _rect(page, "#attention")
    order = page.evaluate("() => [...document.querySelectorAll('details.sec')].map(d => [d.id, Math.round(d.getBoundingClientRect().top + scrollY), Math.round(d.getBoundingClientRect().width), d.getBoundingClientRect().height > 0])")
    ids = [o[0] for o in order]
    assert tuple(ids) == (*SIDE, *WIDE), ids
    tops = [o[1] for o in order]
    assert tops == sorted(tops) and tops[0] >= attn["y"] + attn["h"] - 2, (attn, order)
    assert all(o[2] >= 340 and o[3] for o in order), order
    assert page.evaluate("() => document.documentElement.scrollWidth") == 390
    _open(page, *SIDE)
    assert page.evaluate("() => document.documentElement.scrollWidth") == 390, "an opened side section scrolls the phone sideways"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", [(1100, 800), (1024, 768)])
def test_the_one_column_rule_was_taken_out_between_900_and_1100px(browser, width, height):
    """At 1100 px or less there is one column: the side column follows the main column and is as wide as the page, and an opened side
    section is not widened over anything (there is nothing beside it). Below 900 px another rule makes the page one column too, so a
    test at 390 px could not see this rule go; these two widths are in the band only this rule covers."""
    page, errors, _ = open_page(browser, width, height)
    attn, side = _rect(page, "#attention"), _rect(page, "#cside")
    assert side["y"] >= attn["y"] + attn["h"] - 2, f"the side column sits beside the main column at {width}px: {attn} {side}"
    assert side["w"] >= width - 40, f"the side column is {side['w']}px wide at {width}px"
    _open(page, "sec-health")
    health = _rect(page, "#sec-health")
    assert health["x"] >= 0 and health["w"] >= width - 40 and health["w"] <= width, health
    assert page.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    page.close()
    assert not errors, errors


def test_the_widening_rule_was_taken_out():
    """The side column is a fixed column and an opened section grows down in it: there is no rule that lifts an opened section over the
    main column (B1 of the review of 26 Nov 2026; its own test is in tests/test_an_opened_side_section_covered_the_sell_buttons.py). The
    body of an opened section scrolls sideways by itself."""
    css = HTML[HTML.index("<style>"):HTML.index("</style>")]
    assert not re.search(r"\.cside details\.sec\[open\]\{[^}]*margin-left:calc\(", css), "the widening rule is back"
    assert re.search(r"\.cside details\.sec\[open\]>\.secbody\{[^}]*overflow-x:auto", css)
    assert re.search(r"\.shell\{display:grid;grid-template-columns:minmax\(0,1fr\) \d+px", css)
