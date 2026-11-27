"""Dashboard step 1 (26 Nov 2026): the page moved on its own (B1, B2, B4 of
``docs/audit/research/ui-step1-movement-2026-11-26.md``, local only).

Three things moved the reader without a click, and four sentences sent the reader to places that
do not exist. Each test is named after the mistake. The real-browser tests serve the page from disk
into Chromium (as ``tests/test_the_tabbed_page_in_a_real_browser.py`` does), answer every
``/api/*`` request from synthetic routes, and measure at two widths: 1440 x 900 and 390 x 844.
They skip only when Chromium cannot launch. A tab link is followed with ``element.click()`` inside
the page and not with Playwright's ``page.click``, which scrolls the element into view first and
would hide the defect.

B1 (a): the "Top picks" table body had ``id="shadow"``, the name of the Shadow tab, so the browser
scrolled to it on a first load or a bookmark of ``#shadow`` and on a click on the Shadow link while
Shadow was shown. B1 (b): ``history.scrollRestoration`` was never set, so any reload restored the old
depth while the page was still empty and scroll anchoring then followed the panels as the first
refresh filled them (2,426 px down on the fixture, about 20,000 px on the live page). B2: a tab change
kept the depth of the last tab. B4: four sentences named a tab or a place that is not there.

Dashboard layout C, group 1 (26 Nov 2026): the tabs are gone, so a tab change cannot move the page and a click on a tab link does not exist.
What remains of these rules, and each test below keeps its name where the mistake is still possible: a reload, a first load of an
old bookmark, a repaint and an address that holds no `open` pair never scroll the page; the closed page is short (927 px), so the
tests that need a tall page open every section first (the page remembers the open sections: an init script puts them in storage).
"""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser

import pytest

from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

sync_api = pytest.importorskip("playwright.sync_api")

TABS = ("paper", "shadow", "data")           # the names of the old tabs: an old bookmark, and no element may be called that
SECTIONS = ("sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health", "sec-market", "sec-switches",
            "sec-logs")
ALL_OPEN = "try{localStorage.setItem('tbot.open'," + json.dumps(json.dumps(list(SECTIONS))) + ");}catch(e){}"
"""An init script: every section is remembered as open, so the page is tall at its first paint (the closed page is 927 px)."""
SIZES = [(1440, 900), (390, 844)]
HTML = INDEX.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def y(page) -> int:
    return page.evaluate("() => Math.round(window.scrollY)")


def tall(page) -> int:
    return page.evaluate("() => document.documentElement.scrollHeight")


def scroll_to(page, pixels: int) -> None:
    page.evaluate("(p) => window.scrollTo(0, p)", pixels)
    page.wait_for_timeout(150)


def follow_address(page, address: str) -> None:
    """Change the address the way a link or a typed address does, without scrolling anything into view first."""
    page.evaluate("(a) => { window.location.hash = a; }", address)
    page.wait_for_timeout(400)


def wait_next_refresh(page, timeout_ms: int = 25_000) -> None:
    """Wait for the NEXT refresh to start and end (the page's own `refreshEnded` clock)."""
    before = page.evaluate("() => refreshEnded")
    page.wait_for_function("(b) => refreshEnded > b && refreshing === false", arg=before, timeout=timeout_ms)
    page.wait_for_timeout(150)


def wait_drawn(page) -> None:
    page.wait_for_function(
        "() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
    page.wait_for_timeout(300)


# ----------------------------------------------------------------- B1 (a): a first load, a bookmark, a link
@pytest.mark.parametrize("width,height", SIZES)
def test_the_shadow_tab_opened_in_the_middle_of_its_page(browser, width, height):
    """A first load or a bookmark of ``#shadow`` landed 2,426 px (laptop) and 9,405 px (phone) down the tab, on the table body that
    carried the tab's own name. An old bookmark is a no-op now: the page opens at the top whatever the address, also when every
    section is open and the page is tall."""
    page, errors, requests = open_page(browser, width, height, tab="shadow", init_script=ALL_OPEN)
    assert tall(page) > 3 * height, "the page is too short here for this test to be able to fail"
    assert y(page) == 0, "an old bookmark opened the page part way down"
    wait_next_refresh(page)
    assert y(page) == 0, "the first refresh moved the page"
    wait_next_refresh(page)
    assert y(page) == 0, "a later refresh moved the page"
    page.close()
    assert not errors, errors
    assert {m for m, _u in requests} == {"GET"}, "the page sent something other than a GET"


@pytest.mark.parametrize("width,height", SIZES)
def test_a_click_on_the_link_of_the_tab_already_shown_jumped_into_the_middle(browser, width, height):
    """With the page 600 px down, an address that names no section (an old tab name, as a link to the tab shown was) changes nothing: the
    browser scrolled to the element named ``shadow`` (3,132 px laptop, 9,597 px phone) when one had that id."""
    page, errors, _ = open_page(browser, width, height, tab=None, init_script=ALL_OPEN)
    assert tall(page) > 3 * height
    scroll_to(page, 600)
    for old in ("shadow", "paper", "data"):
        follow_address(page, old)
        assert y(page) == 600, f"an address that names the old tab {old!r} moved the page"
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------- B1 (b): a reload
@pytest.mark.parametrize("tab", ["shadow", "paper"])
@pytest.mark.parametrize("width,height", SIZES)
def test_a_reload_opened_the_page_at_a_depth_the_reader_never_chose(browser, width, height, tab):
    """The browser restored the old depth right after load, while every panel was still empty, and its
    scroll anchoring then followed the panels as the first refresh filled them: a reload of ``#shadow``
    after 1,500 px ended 2,426 px (laptop) or 10,592 px (phone) down. The id plays no part in it: Paper
    has no element with a tab's name and moved too."""
    page, errors, requests = open_page(browser, width, height, tab=tab, init_script=ALL_OPEN)
    assert tall(page) > 1500 + height, "the page is too short here for this test to be able to fail"
    scroll_to(page, 1500)
    assert y(page) == 1500
    page.reload()
    assert y(page) == 0, "a reload restored a depth at load"
    wait_drawn(page)
    assert y(page) == 0, "the first refresh after a reload moved the page"
    wait_next_refresh(page)
    assert y(page) == 0, "the second refresh after a reload moved the page"
    assert page.evaluate("() => document.body.hasAttribute('data-tab')") is False
    page.close()
    assert not errors, errors
    assert {m for m, _u in requests} == {"GET"}


def test_the_browsers_scroll_restoration_was_left_on_auto(browser):
    """The page turns it off once, at boot. It is the reason a reload opens at the top."""
    page, errors, _ = open_page(browser, tab="paper")
    assert page.evaluate("() => history.scrollRestoration") == "manual"
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------- B2: a tab change
def test_a_tab_opened_at_the_depth_of_the_last_tab(browser):
    """B2 was a tab change that kept the depth of the last tab (Paper at 1,200 px, a click on Shadow, Shadow opened at 1,200 px). There is
    no tab change now. What is left is the same promise: an `open=none` address and an `open=` address to a section that is open
    already never carry the reader to a depth he did not choose, except that the link's own job is to scroll to the section it names
    (the first section it opened)."""
    page, errors, requests = open_page(browser, 1440, 900, tab=None, init_script=ALL_OPEN)
    assert tall(page) > 1200 + 900
    scroll_to(page, 1200)
    assert y(page) == 1200
    follow_address(page, "open=none")
    assert y(page) <= 1200, "closing every section moved the page down"
    page.wait_for_timeout(6000)
    assert {m for m, _u in requests} == {"GET"}, "an address change made a request other than the poll's GETs"
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------- guards: what must NOT move the page
@pytest.mark.parametrize("width,height", SIZES)
def test_a_refresh_or_a_filter_address_moved_the_page(browser, width, height):
    """The 5-second repaint never scrolls, and an address that holds no `open` pair (a filter address, built in a later step) is not an
    instruction to open anything: it leaves the place as it is, and the page leaves the pair in the address."""
    page, errors, _ = open_page(browser, width, height, tab=None, init_script=ALL_OPEN)
    scroll_to(page, 1500)
    wait_next_refresh(page)
    wait_next_refresh(page)
    assert y(page) == 1500, "the repaint moved the page"
    scroll_to(page, 800)
    page.evaluate("() => { location.hash = 'kind=fills'; }")
    page.wait_for_timeout(400)
    assert y(page) == 800, "an address with no open pair moved the page"
    assert page.evaluate("() => window.location.hash") == "#kind=fills", "a pair the page does not own was taken out of the address"
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------- B1 (a) again, statically
class _Ids(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.names: list[str] = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k == "id" and v is not None:
                self.ids.append(v)
            if k == "name" and v is not None:
                self.names.append(v)


def test_an_element_had_the_name_of_a_place_in_the_address():
    """A URL fragment scrolls to the element whose id equals it, so no element id may equal a tab name,
    and no id may hold ``=`` or ``/`` (a filter address such as ``#paper/kind=fills`` must never name an
    element). No ``name=`` equals a tab name either, and the script names no tab as an element id."""
    parsed = _Ids()
    parsed.feed(HTML)
    clash = [i for i in parsed.ids if i.lower() in TABS]
    assert not clash, f"an element id equals the name of a tab: {clash}"
    named = [n for n in parsed.names if n.lower() in TABS]
    assert not named, f"a name= attribute equals the name of a tab: {named}"
    bad = [i for i in parsed.ids if re.search(r"[=/?&#]", i)]
    assert not bad, f"an element id holds a character an address uses: {bad}"
    for tab in TABS:
        for pattern in (rf'\$\(\s*["\']{tab}["\']\s*\)', rf'getElementById\(\s*["\']{tab}["\']\s*\)',
                        rf'\bid=["\']{tab}["\']', rf'dr\(\s*["\'][a-z]+["\']\s*,\s*["\']{tab}["\']'):
            assert not re.search(pattern, HTML), f"the page still names the tab {tab!r} as an element: {pattern}"
    # The renamed table body is where the page now draws the graded top picks.
    assert 'id="top-picks"' in HTML
    assert '$("top-picks")' in HTML and 'draw("top-picks"' in HTML


# ----------------------------------------------------------------- B4: words that point to places that are not there
STALE_WORDS = ("Market tab", "Trades tab", "gamma-by-strike chart", "this tab has no control")
NAMED_TAB = re.compile(r"(?<=[a-z] )([A-Z][A-Za-z]*) tab\b")
"""A tab named in the middle of a sentence: a capitalised word after a lower-case word, then " tab" (the sentences that sent the reader
to a tab that is gone were "see the Trades tab" and "the Market tab's ...")."""
TAB_LABELS = """() => [...document.querySelectorAll('nav#tabs a.tab')].map(a => a.textContent.trim())"""


def routes_with_a_capital_row_not_applied():
    r = routes_for_the_tabs()
    acct = dict(r["/api/account"])
    cap = dict(acct.get("capital") or {"available": True, "book": 2000.0, "starting": 1000.0, "added": 1000.0,
                                       "taken_out": 0.0, "trading_net": 0.0})
    cap.update({"enabled": True, "not_applied": 1})
    acct["capital"] = cap
    r["/api/account"] = acct
    return r


PLACE_WORDS = r"""() => {
  const problems = [];
  const heading = (h) => [...document.querySelectorAll('h1,h2,h3,summary,b,strong')]
      .find(e => e.innerText.trim().toLowerCase().startsWith(h.toLowerCase()));
  for (const el of document.querySelectorAll('details.sec *, #attention *')) {
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ');
    for (const m of own.matchAll(/"([^"]{3,80})"\s+(above|below)\b/g)) {
      const h = heading(m[1]);
      if (!h) { problems.push('no section named ' + JSON.stringify(m[1]) + ' for the word ' + m[2]); continue; }
      const rel = el.compareDocumentPosition(h);
      const hIsBefore = !!(rel & Node.DOCUMENT_POSITION_PRECEDING);
      if ((m[2] === 'above') !== hIsBefore)
        problems.push(JSON.stringify(m[1]) + ' is said to be ' + m[2] + ' and is not');
    }
  }
  return problems;
}"""


def test_the_page_sent_the_reader_to_a_tab_or_a_place_that_is_not_there(browser):
    """The Data tab sent the reader to the Market tab's gamma-by-strike chart (cut on 5 Nov), a Shadow
    sentence pointed 'above' to a section that is below, the Paper capital line said 'see the Trades tab'
    (no such tab since 5 Nov) and the watcher said 'this tab has no control' (it is a panel). The whole page
    is read with every fold open, once with a capital row not applied: no sentence names a tab (there are
    none now) or a place that is not there."""
    page, errors, _ = open_page(browser, tab="open=all", routes=routes_with_a_capital_row_not_applied())
    page.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = true)")
    page.wait_for_timeout(500)
    text = page.evaluate("() => document.body.innerText")
    for word in STALE_WORDS:
        assert word not in text, f"the page still says {word!r}"
    # Join of layout C with steps 1 and 2, fix round 2 (verifier's resolution): the page has no tabs now, so the tab labels the fix round
    # read are none, and ANY tab named in the middle of a sentence sends the reader to a place that is not there.
    assert page.evaluate(TAB_LABELS) == [], "the page has tab links again"
    named = NAMED_TAB.findall(text)
    assert not named, f"the page sends the reader to a tab, and the page has no tabs: {named}"
    problems = page.evaluate(PLACE_WORDS)
    assert not problems, f"{problems}"
    # The sentences are still drawn: the fix changed the words, it did not delete the panels.
    assert "not applied" in text, "the capital line that said 'see the Trades tab' is gone, not reworded"
    page.close()
    assert not [e for e in errors if "404" not in e], errors


def test_a_sentence_named_a_place_by_position_in_the_page_source():
    """The four writers, read from the page text: none names a tab, and the Shadow sentence does not say
    'above' (the section it names is below the strategy boxes, and a word that names a place goes stale at
    every move of a panel). The rendered words are read by the browser test above; this one names the
    four strings, so a revert of one of them fails here with its own name."""
    assert "chain snapshot as the Market tab" not in HTML
    assert "gamma-by-strike chart." not in HTML
    assert "recorded and not applied \u2014 see the Trades tab" not in HTML
    assert "Read only: this tab has no control" not in HTML
    assert 'see "What it ranked this cycle" above' not in HTML
    assert 'see "What it ranked this cycle" for ' in HTML


# ----------------------------------------------------------------- the node harness (no layout, no location)
def test_the_scroll_fix_reached_the_node_harness(tmp_path):
    """``applyTab()`` runs in the node tests with a fake ``window``: no ``scrollTo`` and a ``history``
    with only ``replaceState``. It tests both before use, so it still returns and does not raise. There is no tab to change, so
    ``scrollTo`` is never called by it; it turns the browser's own restoration off ONCE, at boot."""
    pre = "window.location={hash:'#paper'};"
    body = """
const out={};
const calls=[]; const set=[];
window.scrollTo=(a,b)=>calls.push([a,b]);
window.history={replaceState(){}};
Object.defineProperty(window.history,'scrollRestoration',{configurable:true,get(){return 'auto';},set(v){set.push(v);}});
Object.defineProperty(window,'localStorage',{configurable:true,get(){ throw new Error('blocked'); }});
window.location={hash:'#paper'}; out.first=applyTab();                  // the boot call
window.location={hash:'#kind=fills'}; out.same=applyTab();              // an address that names no section
window.location={hash:'#open=sec-money'}; out.opened=applyTab();       // an address that opens one
window.location={hash:'#shadow'}; out.old=applyTab();                   // an old tab name
out.calls=calls; out.set=set; __out=out;"""
    out = run_page(f"__responses={js({})};\n{pre}\nawait refresh();\n{body}", tmp_path=tmp_path)
    assert out["first"] is None and out["same"] is None and out["opened"] is None and out["old"] is None
    assert out["calls"] == [], f"the window was scrolled by applyTab: {out['calls']}"
    # The boot call is the first ``applyTab()`` of the body (the harness never calls it before), and it turns the browser's own
    # restoration off ONCE. An empty list is the defect (restoration left on ``auto``), not a pass.
    assert out["set"] == ["manual"], f"scroll restoration was not set to manual exactly once, at boot: {out['set']}"


def test_the_node_harness_without_scroll_or_history_returned_the_tab(tmp_path):
    body = """
delete window.scrollTo; window.history={replaceState(){}};
window.location={hash:'#paper'}; const a=applyTab();
window.location={hash:'#open=sec-money'}; const b=applyTab();
__out=[a,b];"""
    out = run_page(f"__responses={js({})};\nwindow.location={{hash:'#paper'}};\nawait refresh();\n{body}",
                   tmp_path=tmp_path)
    assert out == [None, None]
    body = """
window.history=undefined; delete window.scrollTo;
window.location={hash:'#paper'}; const a=applyTab();
window.location={hash:'#open=sec-money'}; const b=applyTab();
__out=[a,b];"""
    out = run_page(f"__responses={js({})};\nwindow.location={{hash:'#paper'}};\nawait refresh();\n{body}",
                   tmp_path=tmp_path)
    assert out == [None, None]


def test_the_page_source_holds_the_scroll_rules_in_one_place():
    """The scroll lines sit in ``applyTab`` and nowhere else: no other function scrolls the window, and the only element it scrolls
    into view is the first section an `open=` address opened (never a repaint's)."""
    start = HTML.index("function applyTab(){")
    body = HTML[start:HTML.index("// P-16 F3, by section", start)]
    assert 'scrollRestoration="manual"' in body
    assert "first.scrollIntoView()" in body
    assert HTML.count("window.scrollTo(") == 0, "a function scrolls the window"
    assert HTML.count("scrollIntoView(") == 1, "another function scrolls an element into view"
    assert HTML.count("scrollRestoration") == 2          # the guard and the assignment, both in applyTab
