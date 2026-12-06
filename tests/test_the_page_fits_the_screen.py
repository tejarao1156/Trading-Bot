"""The page in a REAL browser (UI-7). The fake DOM has no layout at all.

`tests/page_harness.py` has no `getBoundingClientRect`, no `style.setProperty`
and no scrolling, so nothing else in the suite can say whether the two columns
sit side by side, whether a 697px table pushes the page sideways on a phone, or
whether the scroll areas fit the window. This serves the page from disk into
Chromium (Playwright, from the repo's venv), answers every `/api/*` request from
a fixture by route interception -- no network -- and measures.

The fixture is the OLD API's routes as captured read-only from the live bot
after the close, with a SYNTHETIC mid-session overlay (`tests/ui7_routes.py`
says exactly what): two open positions, thirty candidate rows, a signal-desk
line, a calendar warning. The header's row count depends on the monospace font
this machine resolves; a failure elsewhere on font metrics alone gets a widened
assertion with a comment, never a deletion.

It skips ONLY when Chromium cannot launch.
"""
import json
import re

import pytest

from tests.page_harness import legacy_path
from tests.test_dashboard_render import INDEX
from tests.ui7_routes import in_session_routes

sync_api = pytest.importorskip("playwright.sync_api")

SIZES = [(1920, 1080), (1440, 900), (1280, 800), (390, 844)]


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def _open(browser, width, height, routes=None, tab="paper"):
    """Open the page on a tab (UI-3). Paper Trading by default: UI-8 step 1 (2026-11-05) folded
    the pair region's "open positions" half there (the "what it is looking at" half did not
    survive the fold -- it was the Market tab's contract-table detail, cut); the other pane is
    ``display:none`` and has no layout."""
    routes = routes if routes is not None else in_session_routes()
    page = browser.new_page(viewport={"width": width, "height": height})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console.error: {m.text}")
            if m.type == "error" else None)

    def api(route):
        path = re.sub(r"\?.*$", "", route.request.url.split("://", 1)[1].split("/", 1)[1])
        # The page reads /api/<bucket>/<name>; the table is keyed by the old path the
        # API aliases it to (tbot.web.api_namespace), so both answer, as the API does.
        path = legacy_path("/" + path)
        if path in routes:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(routes[path]))
        else:
            route.fulfill(status=404, content_type="application/json", body="null")

    page.route("**/api/**", api)
    page.route("http://ui7.test/", lambda route: route.fulfill(
        status=200, content_type="text/html",
        body=INDEX.read_text(encoding="utf-8")))
    page.goto("http://ui7.test/#" + tab)
    # Drawn only once a refresh has landed: the header's own "updated" chip.
    page.wait_for_function(
        "() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')",
        timeout=30_000)
    page.wait_for_timeout(300)
    return page, errors


# UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the candidates column
# ("what it is looking at") entirely -- only "open positions" survives, folded into Paper
# Trading as a single scroll area, not a side-by-side pair of them. This measure, and the test
# below, used to check the two-column arrangement; both are cut down to the one column that
# is left. See tests/test_open_positions_and_candidates_side_by_side.py for the markup-level
# proof that the candidates column and its CSS are gone.
MEASURE = """() => {
  const r = (sel) => { const e = document.querySelector(sel);
    if (!e) return null; const b = e.getBoundingClientRect();
    return {top: b.top, bottom: b.bottom, left: b.left, right: b.right, height: b.height,
            maxHeight: getComputedStyle(e).maxHeight}; };
  const header = document.querySelector('header');
  const tops = new Set([...header.children].filter(c => !c.hidden && c.offsetParent !== null)
    .map(c => Math.round(c.getBoundingClientRect().top)));
  return {
    pos: r('#positions-scroll'),
    scrollW: document.documentElement.scrollWidth,
    clientW: document.documentElement.clientWidth,
    innerH: window.innerHeight,
    headerRows: tops.size, headerPos: getComputedStyle(header).position,
    headerH: header.getBoundingClientRect().height,
    body: document.body.innerText,
    posOverflowY: getComputedStyle(document.querySelector('#positions-scroll')).overflowY,
    firstColSticky: getComputedStyle(document.querySelector('#positions tr td:first-child')).position,
    theadSticky: getComputedStyle(document.querySelector('#positions-scroll thead th')).position,
    pairTopVar: document.documentElement.style.getPropertyValue('--pair-top'),
  };
}"""


@pytest.mark.parametrize("width,height", SIZES)
def test_the_page_fits_the_screen(browser, width, height):
    page, errors = _open(browser, width, height)
    m = page.evaluate(MEASURE)
    page.close()

    # (a) the PAGE never scrolls sideways: `minmax(0,1fr)` and `min-width:0`.
    assert m["scrollW"] == m["clientW"], (
        f"the page scrolls sideways at {width}: scrollWidth {m['scrollW']} vs "
        f"clientWidth {m['clientW']}")

    # (b) at the two laptop sizes, with no halt, the scroll area may grow to at
    # least 260px and ends inside the window at load.
    if (width, height) in ((1440, 900), (1280, 800)):
        assert m["pos"]["maxHeight"].endswith("px")
        assert float(m["pos"]["maxHeight"][:-2]) >= 260, m["pos"]
        if m["innerH"] - m["pos"]["top"] - 24 >= 260:
            assert m["pos"]["bottom"] <= m["innerH"]
    # The area scrolls INSIDE itself; headings and first column stay.
    assert m["posOverflowY"] == "auto"
    assert m["firstColSticky"] == "sticky" and m["theadSticky"] == "sticky"

    # (d) the header is at most two rows at 1440x900 with the in-session fixture,
    # and does not stick below 900px (a sticky header took half a phone screen).
    if (width, height) == (1440, 900):
        assert m["headerRows"] <= 2, f"{m['headerRows']} header rows at 1440 (height {m['headerH']})"
    if width <= 900:
        assert m["headerPos"] == "static"
    else:
        assert m["headerPos"] == "sticky"

    # (e) nothing prints its own markup as text.
    for bad in ("<span", "<b>", "&#39;", "&amp;", "&lt;"):
        assert bad not in m["body"], f"markup printed as text: {bad!r} at {width}"

    # (f) no page error, no console error.
    assert not errors, errors
    # The region's sizing was actually driven by the page (the layout code ran).
    assert re.fullmatch(r"\d+px", m["pairTopVar"]), m["pairTopVar"]


TABS = ("paper", "shadow")   # UI-8 step 1 (2026-11-05): twelve tabs down to two (layout C, 26 Nov 2026: no tabs; see `_every_tab`)


def _every_tab(page):
    """(text, h2 headings) of the whole page with every section open (layout C, group 1, 26 Nov 2026: the tabs are gone).

    ``innerText`` leaves out the body of a shut ``<details>``, so the page's words are what the always-visible block and the nine
    sections say when they are all open; the headings are the ``h2`` of the sections, the always-visible block and the panels in them."""
    page.evaluate("() => { for (const d of document.querySelectorAll('details.sec')) d.open = true; }")
    page.wait_for_timeout(250)
    text = page.evaluate("() => document.body.innerText")
    heads = page.evaluate(
        "() => [...document.querySelectorAll('details.sec h2, #attention h2')].filter(h => h.offsetParent !== null)"
        ".map(h => h.firstChild.textContent.trim().toLowerCase())")
    return text.lower(), heads


def test_the_page_says_what_it_should_in_a_real_browser(browser):
    page, errors = _open(browser, 1440, 900)
    text, headings = _every_tab(page)
    page.close()
    assert not errors, errors
    # Lower-cased: the panel headings are `text-transform: uppercase`. "What it is looking at"
    # is gone with the candidates column (UI-8 step 1, 2026-11-05). "Refusals it recorded, by
    # reason" moved inside the trust strip's collapsed-by-default <details> in the same
    # redesign (finding #12, panel-count minimalism); "Is this trustworthy right now?" is the
    # always-visible heading that replaces it as the always-visible phrase to check here.
    for phrase in ("Open positions", "Prices: option chain of",
                   "open positions: 2", "$335 put", "Realised at webull, after fees",
                   "simulated, not counted", "Top picks, graded after the hold",
                   "What each signal read", "Is this trustworthy right now",
                   "deliveries 2 Oct unconfirmed", "What is stopping a trade right now"):
        assert phrase.lower() in text, f"{phrase!r} is not on the rendered page"
    assert "what it is looking at" not in text, "the cut candidates column is still on the page"
    # By HEADING: the words "closed trades" appear legitimately in a note ("36
    # closed trades"), but neither retired panel may still have a title.
    assert "closed trades" not in headings and "why not trading" not in headings
    # "Refusals it recorded, by reason" sits inside the trust strip's collapsed-by-default
    # <details> now (same reason as above), so `headings` (filtered to `offsetParent !== null`)
    # does not see it; "is this trustworthy right now?" is the heading that stands in for it.
    assert "every trade" in headings and "is this trustworthy right now?" in headings


def test_a_stale_chain_reads_red_in_the_caption_and_the_page_still_fits(browser):
    routes = in_session_routes()
    routes["/api/market"] = {**routes["/api/market"], "stale": True,
                             "age_at_least_s": 5734.0, "age_is_measured": True}
    page, errors = _open(browser, 1280, 800, routes)
    m = page.evaluate("""() => ({cap: document.getElementById('pairasof').textContent,
        cls: document.getElementById('pairasof').className,
        color: getComputedStyle(document.getElementById('pairasof')).color,
        sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})""")
    page.close()
    assert not errors, errors
    assert m["cap"].startswith("NOT current") and "dead" in m["cls"]
    assert m["color"] == "rgb(255, 77, 77)", "the stale caption is not red"
    assert m["sw"] == m["cw"]


# UI-8 step 1 (2026-11-05) cut the candidates column and the side-by-side pair layout with it
# (only "open positions" survives, as a single scroll area); the 1100px pair breakpoint this
# test used to check no longer exists. The header's own sticky breakpoint (900/901px) is
# unrelated and still stands.
EDGES = """() => ({
  scrollW: document.documentElement.scrollWidth,
  clientW: document.documentElement.clientWidth,
  headerPos: getComputedStyle(document.querySelector('header')).position})"""


@pytest.mark.parametrize("width,sticky", [
    (700, False),      # a narrow window: header scrolls away
    (900, False),      # the header's last static width (`max-width:900px`)
    (901, True),       # the first width the header sticks again
    (1099, True),
    (1100, True),
    (1101, True),
])
def test_the_header_breakpoint_sits_where_the_design_puts_it(browser, width, sticky):
    """The six sizes above test the extremes; the header's own CSS breakpoint sits BETWEEN the
    900/901 pair, where an off-by-one (`max-width` is inclusive) changes nothing that was
    measured."""
    page, errors = _open(browser, width, 800)
    m = page.evaluate(EDGES)
    page.close()
    assert not errors, errors
    assert m["headerPos"] == ("sticky" if sticky else "static"), (width, m["headerPos"])
    assert m["scrollW"] == m["clientW"], f"the page scrolls sideways at {width}"


CELLS = """() => {
  const cells = [...document.querySelectorAll('#positions-scroll tbody tr:not(.why) td')];
  const rows = [...document.querySelectorAll('#positions-scroll tbody tr:not(.why)')];
  const num = cells.find(c => /^[+-]?\\$?[0-9.,]+%?$/.test(c.textContent.trim()));
  return {
          numericWrap: num ? getComputedStyle(num).whiteSpace : null,
          lineHeight: parseFloat(getComputedStyle(cells[0]).lineHeight),
          tallest: Math.max(...rows.map(r => r.getBoundingClientRect().height)),
          rows: rows.length};
}"""


@pytest.mark.parametrize("width,height", [(1101, 800), (1280, 800), (390, 844)])
def test_a_number_does_not_break_the_open_positions_panel(
        browser, width, height):
    """`.stick td{white-space:nowrap}`, with a survivor before this test: without it every
    numeric cell wraps and the rows grow from 24-46px to 59-93px. Measured, not read off the
    stylesheet.

    UI-8 step 1 (2026-11-05) cut the candidates column (and with it the half-width legend this
    test used to also check, `.pair .blegend span{white-space:normal}` -- there is no more
    half-width column for a legend to overflow); only the numeric-wrap half of the original
    test still applies, to the one open-positions table that is left."""
    page, errors = _open(browser, width, height)
    m = page.evaluate(CELLS)
    page.close()
    assert not errors, errors
    assert m["rows"] > 0, "premise: the fixture drew rows"
    # A number stays on one line, so no data row is taller than two lines of its
    # own text plus padding. (48.5px at this machine's 17.25px line height; the
    # bound is derived from the measured line height, not from a font.)
    assert m["numericWrap"] == "nowrap", m["numericWrap"]
    assert m["tallest"] <= 2 * m["lineHeight"] + 14, (
        f"a data row is {m['tallest']}px tall at {width}: a cell wrapped")
