"""UI-3 in a REAL browser: the tabs, the hash, the halt strip and the charts' fit.

Dashboard layout C, group 1 (26 Nov 2026): the three tabs are gone. The page is one page of nine <details> sections (and the
block `#attention` and the header); this file keeps its name and its two helpers, which many tests import, and its tests now
open each section, follow an `open=` address and measure the fit of the sections and the charts.

The node harness has no layout and no ``location``; this serves the page from
disk into Chromium, answers every ``/api/*`` request from synthetic routes, and
measures. It skips ONLY when Chromium cannot launch. See also
``tests/test_the_tabbed_page_and_its_graphs.py``.
"""
import ast
import json
import re
from pathlib import Path

import pytest

from tests import ui3_support as S
from tests.page_harness import legacy_path
from tests.test_dashboard_render import INDEX
from tests.ui7_routes import in_session_routes
from tests.ui7_support import position

sync_api = pytest.importorskip("playwright.sync_api")

# UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05): twelve tabs down to two; layout C (26 Nov 2026): no tabs, nine sections.
TABS = ("sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health", "sec-market", "sec-switches",
        "sec-logs")


SECTIONS = TABS
ALL_OPEN = "try{localStorage.setItem('tbot.open'," + json.dumps(json.dumps(list(SECTIONS))) + ");}catch(e){}"
"""An init script: every section is remembered as open, so the page is laid out in full at its first paint."""


def open_every_section(page):
    """Open all nine sections of a page that is already loaded (a click on a `<details>`: nothing is requested)."""
    page.evaluate("() => { for (const d of document.querySelectorAll('details.sec')) d.open = true; }")
    page.wait_for_timeout(50)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def routes_for_the_tabs(**over):
    r = in_session_routes()
    rows = S.standard_trades()
    rows.insert(0, S.trade(S.TODAY, "14:00", "14:30", net=-3.0, venue="simulator", pm="absent"))
    r.update({"/api/pnl": S.pnl(), "/api/trades": S.trades_payload(rows),
              "/api/drawdown": S.drawdown(), "/api/money_confidence": S.money_conf(),
              "/api/webull": S.webull_ok(), "/api/intraday": S.intraday(stale=True, gaps=(20,)),
              "/api/positions": [position(), position("TSLA261002C00360000", mark=1.1)]})
    r.update(over)
    return r


def open_page(browser, width=1440, height=900, routes=None, tab="paper", *, block_storage=False, init_script=None):
    routes = routes if routes is not None else routes_for_the_tabs()
    page = browser.new_page(viewport={"width": width, "height": height})
    errors: list[str] = []
    requests: list[tuple[str, str]] = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console.error: {m.text}") if m.type == "error" else None)
    page.on("request", lambda rq: requests.append((rq.method, rq.url)))
    if block_storage:
        page.add_init_script(
            "Object.defineProperty(window,'localStorage',{get(){throw new Error('blocked');}});")

    def api(route):
        path = "/" + re.sub(r"\?.*$", "", route.request.url.split("://", 1)[1].split("/", 1)[1])
        # The page reads /api/<bucket>/<name>; the table is keyed by the old path the
        # API aliases it to (tbot.web.api_namespace), so both answer, as the API does.
        path = legacy_path(path)
        if path in routes:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(routes[path]))
        else:
            route.fulfill(status=404, content_type="application/json", body="null")

    if init_script:
        page.add_init_script(init_script)
    page.route("**/api/**", api)
    page.route("http://ui3.test/", lambda route: route.fulfill(
        status=200, content_type="text/html", body=INDEX.read_text(encoding="utf-8")))
    page.goto("http://ui3.test/#" + tab if tab else "http://ui3.test/")
    page.wait_for_function(
        "() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
    page.wait_for_timeout(300)
    return page, errors, requests


def panels():
    tree = ast.parse(Path("scripts/verify_ui.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("PANELS", "HOME_AND_GRAPHS"):
            yield from ast.literal_eval(node.value)


def where_is_everything(page):
    """Every element id and the group it sits in: a section's id, `attention` (the always-visible block), `header` or `outside`."""
    return page.evaluate("""() => { const o = {}; for (const el of document.querySelectorAll('[id]')) {
        const sec = el.closest('details.sec'); o[el.id] = sec ? sec.id : el.closest('header') ? 'header'
          : el.closest('#attention') ? 'attention' : 'outside'; } return o; }""")


@pytest.mark.parametrize("section", TABS)
def test_each_section_opens_and_its_panels_render(browser, section):
    """A section opens by the browser's own <details>, and every panel of the browser check's list that sits in it is visible and
    not blank once it is open (the others stay closed: the check of one section does not need the rest)."""
    page, errors, _ = open_page(browser, tab=None)
    assert page.evaluate("(s) => document.getElementById(s).open", section) is False, "the section is open on a first visit"
    # a section draws what the last repaint drew (every panel is drawn at each repaint), and opens with a click on its title
    page.evaluate("(s) => { document.getElementById(s).querySelector('summary').click(); }", section)
    page.wait_for_timeout(300)
    assert page.evaluate("(s) => document.getElementById(s).open", section) is True
    # the folds the script builds inside a panel are opened too: they are about content, not about the reader's default view
    page.evaluate("(s) => document.getElementById(s).querySelectorAll('details').forEach(d => d.open = true)", section)
    where = where_is_everything(page)
    checked = 0
    for label, eid, may_be_empty in panels():
        if where.get(eid) != section:
            continue
        el = page.query_selector(f"#{eid}")
        assert el is not None, f"{label} (#{eid}) is gone"
        if not may_be_empty:        # an empty-allowed panel (the halt banner) may be collapsed
            assert el.is_visible(), f"{label} (#{eid}) is not visible in {section}"
            assert (el.inner_text() or "").strip(), f"{label} (#{eid}) is blank in {section}"
        checked += 1
    assert checked > 0, f"the browser check's list holds no row in {section}"
    if section == "sec-trades":
        # Only two charts survive the ex-Graphs-tab cut (equity, TSLA intraday), folded in here at full size.
        figs = page.evaluate("""() => [...document.querySelectorAll('#sec-trades figure.chart')].map(f => ({
            svg: !!f.querySelector('svg'), why: !!f.querySelector('.chempty'),
            asof: !!f.querySelector('.chasof')}))""")
        assert len(figs) == 2 and all(f["asof"] and (f["svg"] or f["why"]) for f in figs)
        assert sum(f["svg"] for f in figs) >= 1
    page.close()
    assert not errors, errors


def test_the_header_and_the_always_visible_block_render(browser):
    """The rows in the header and in `#attention` are drawn on a closed page: nothing needs a click to be there."""
    page, errors, _ = open_page(browser, tab=None)
    where = where_is_everything(page)
    for group in ("header", "attention"):
        checked = 0
        for label, eid, may_be_empty in panels():
            if where.get(eid) != group:
                continue
            el = page.query_selector(f"#{eid}")
            assert el is not None, f"{label} (#{eid}) is gone"
            if not may_be_empty:
                assert el.is_visible() and (el.inner_text() or "").strip(), f"{label} (#{eid}) is blank in the {group}"
            checked += 1
        assert checked > 0, f"no row of the browser check's list sits in the {group}"
    page.close()
    assert not errors, errors


def test_an_old_tab_address_did_not_survive_a_reload(browser):
    """An old bookmark (#paper, #shadow, #data) is a no-op that is taken out of the address; a section the reader opened is open again
    after a reload, with storage blocked or not (blocked storage means every section starts closed)."""
    for blocked in (False, True):
        page, errors, _ = open_page(browser, tab="shadow", block_storage=blocked)
        assert page.evaluate("() => window.location.hash") == "", f"the old tab name stayed in the address (storage blocked: {blocked})"
        assert not page.evaluate("() => [...document.querySelectorAll('details.sec')].some(d => d.open)")
        page.evaluate("() => { document.getElementById('sec-logs').open = true; }")
        page.evaluate("async () => { await refresh(); }")
        page.reload()
        page.wait_for_function(
            "() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
        reopened = page.evaluate("() => document.getElementById('sec-logs').open")
        assert reopened is (not blocked), f"the open section was {'lost' if not reopened else 'kept'} on reload (storage blocked: {blocked})"
        page.close()
        assert not errors, errors


def test_the_navigation_changed_more_than_visibility(browser):
    """Following an `open=` address sends nothing and changes nothing: no request, no figure moves, only which sections are open."""
    page, errors, requests = open_page(browser, tab="paper")
    page.wait_for_function("() => refreshing === false")
    figs_before = page.evaluate("() => document.getElementById('home-today').innerHTML")
    start = len(requests)
    for target in ("open=sec-market", "open=sec-logs,sec-why", "open=none"):
        page.evaluate("(t) => { window.location.hash = t; }", target)
        page.wait_for_timeout(120)
    new = requests[start:]
    assert new == [], f"following the section addresses made requests: {new[:3]}"
    assert page.evaluate("() => document.getElementById('home-today').innerHTML") == figs_before
    page.wait_for_timeout(6000)             # the poll runs: every request since load is a GET
    assert {m for m, _u in requests} == {"GET"}
    assert all("/api/" in u or u.endswith("/") for _m, u in requests)
    page.close()
    assert not errors, errors


def test_the_landing_page_hid_the_halt_banner(browser):
    r = routes_for_the_tabs(**{"/api/drawdown": S.drawdown(armed=True, latched=True, breached=True)})
    page, errors, _ = open_page(browser, routes=r, tab=None)
    strip = page.query_selector("#gstrip")
    assert strip.is_visible(), "no halt strip on the one page"
    assert "DRAWDOWN HALT" in strip.inner_text()
    box = strip.bounding_box()
    assert box["y"] < 220 and box["width"] > 300, box
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_the_sections_and_charts_fit_the_screen(browser, width, height):
    page, errors, _ = open_page(browser, width, height, tab="open=all")
    assert page.evaluate("() => !document.querySelector('nav.tabs')"), "a tab bar is back"
    m = page.evaluate("""() => ({sw: document.documentElement.scrollWidth,
        cw: document.documentElement.clientWidth,
        seen: [...document.querySelectorAll('details.sec svg.chsvg')].filter(s => s.offsetParent !== null).length,
        out: [...document.querySelectorAll('details.sec svg.chsvg')].filter(s => s.offsetParent !== null)
          .filter(s => { const r = s.getBoundingClientRect();
            // 7 Dec 2026 (chart fix round 1, B1): the Tesla chart's body is a div (#tsla-chart-body), not a <section>, so the test names both panels
            const host = s.closest('section,#tsla-chart-body');
            if (!host) return true;
            const sec = host.getBoundingClientRect();
            return r.right > sec.right + 1 || r.left < sec.left - 1; }).length})""")
    assert m["sw"] == m["cw"], f"the page scrolls sideways at {width}: {m}"
    assert m["seen"] > 0, "no chart was measured at all"
    assert m["out"] == 0, f"a chart overflows its panel at {width}"
    page.close()
    assert not errors, errors


def _lum(rgb):
    def f(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _rgb(css):
    return tuple(int(float(x)) for x in re.findall(r"[\d.]+", css)[:3])


def test_a_chart_was_unreadable_in_one_theme(browser):
    """In the page as it renders: chart text and marks read against their panel
    (WCAG 4.5:1 for text), measured from the computed colours."""
    page, errors, _ = open_page(browser, tab="open=sec-trades")
    got = page.evaluate("""() => { const pick = (sel) => { const e = document.querySelector(sel);
        return e ? getComputedStyle(e) : null; };
      const panel = getComputedStyle(document.querySelector('#gr-equity-sec')).backgroundColor;
      const o = {panel};
      for (const [k, sel] of Object.entries({tick: '#sec-trades .ch-ytick', x: '#sec-trades .ch-xtick',
            asof: '#sec-trades .chasof', empty: '#sec-trades .chnote', last: '#sec-trades .ch-vlabel'})) {
        const c = pick(sel); o[k] = c ? (c.fill && c.fill !== 'none' && sel.includes('.ch-') ? c.fill : c.color) : null; }
      return o; }""")
    panel = _rgb(got["panel"])
    for k in ("tick", "x", "asof", "last"):
        fg = _rgb(got[k])
        la, lb = sorted((_lum(fg), _lum(panel)), reverse=True)
        assert (la + 0.05) / (lb + 0.05) >= 4.5, (k, got[k], got["panel"])
    page.close()
    assert not errors, errors
