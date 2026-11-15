"""UI-3 in a REAL browser: the tabs, the hash, the halt strip and the charts' fit.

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

# UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05): twelve tabs down to two.
TABS = ("paper", "shadow")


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


def open_page(browser, width=1440, height=900, routes=None, tab="paper", *, block_storage=False):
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


def visible_pane(page):
    return page.evaluate("""() => [...document.querySelectorAll('.pane')]
        .filter(p => getComputedStyle(p).display !== 'none').map(p => p.dataset.pane)""")


@pytest.mark.parametrize("tab", TABS)
def test_each_tab_opens_alone_and_its_panels_render(browser, tab):
    page, errors, _ = open_page(browser, tab=tab)
    assert visible_pane(page) == [tab], "more than one pane is showing, or the wrong one"
    on = page.evaluate("() => [...document.querySelectorAll('a.tab.on')].map(a => a.dataset.tab)")
    assert on == [tab]
    assert page.evaluate("() => document.querySelector('a.tab[aria-current=page]').dataset.tab") == tab
    # UI-8 step 1 (2026-11-05): the strategy_space grid sits inside a <details> collapsed by
    # default on purpose (the redesign plan's explicit "collapsed-by-default drill-down"); the
    # trust strip's own <details> is open by default (CLAUDE.md section 7, stale data must stay
    # visibly stale with no click needed). Force every <details> open before the per-panel
    # visibility checks below, which are about content correctness, not the operator's default
    # view.
    page.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = true)")
    where = page.evaluate("""() => { const o = {}; for (const el of document.querySelectorAll('[id]')) {
        const p = el.closest('.pane'); o[el.id] = p ? p.dataset.pane : 'header'; } return o; }""")
    checked = 0
    for label, eid, may_be_empty in panels():
        if where.get(eid) != tab:
            continue
        el = page.query_selector(f"#{eid}")
        assert el is not None, f"{label} (#{eid}) is gone"
        if not may_be_empty:        # an empty-allowed panel (the halt banner) may be collapsed
            assert el.is_visible(), f"{label} (#{eid}) is not visible on {tab}"
            assert (el.inner_text() or "").strip(), f"{label} (#{eid}) is blank on {tab}"
        checked += 1
    assert checked > 0
    if tab == "paper":
        # Only two charts survive the ex-Graphs-tab cut (equity, TSLA intraday), folded in here
        # at full size; the ex-Home minicharts trio is gone.
        figs = page.evaluate("""() => [...document.querySelectorAll('#pane-paper figure.chart')].map(f => ({
            svg: !!f.querySelector('svg'), why: !!f.querySelector('.chempty'),
            asof: !!f.querySelector('.chasof')}))""")
        assert len(figs) == 2 and all(f["asof"] and (f["svg"] or f["why"]) for f in figs)
        assert sum(f["svg"] for f in figs) >= 1
    page.close()
    assert not errors, errors


def test_a_tab_link_did_not_survive_a_reload(browser):
    for blocked in (False, True):
        page, errors, _ = open_page(browser, tab="shadow", block_storage=blocked)
        assert visible_pane(page) == ["shadow"]
        page.reload()
        page.wait_for_function(
            "() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
        assert visible_pane(page) == ["shadow"], f"the tab was lost on reload (storage blocked: {blocked})"
        assert page.evaluate("() => window.location.hash") == "#shadow"
        page.close()
        assert not errors, errors
    # No hash at all: Paper Trading; and the page writes it into the URL so it can be linked.
    page, errors, _ = open_page(browser, tab=None, block_storage=True)
    assert visible_pane(page) == ["paper"] and page.evaluate("() => window.location.hash") == "#paper"
    page.close()
    assert not errors, errors


def test_the_navigation_changed_more_than_visibility(browser):
    """Following a tab link sends nothing and changes nothing: no request, no
    figure moves, only which pane is showing."""
    page, errors, requests = open_page(browser, tab="paper")
    page.wait_for_function("() => refreshing === false")
    figs_before = page.evaluate("() => document.getElementById('home-today').innerHTML")
    start = len(requests)
    for tab in (*TABS[1:], "paper"):
        page.click(f"a.tab[data-tab={tab}]")
        page.wait_for_timeout(120)
        assert visible_pane(page) == [tab]
    new = requests[start:]
    assert new == [], f"following the tab links made requests: {new[:3]}"
    assert page.evaluate("() => document.getElementById('home-today').innerHTML") == figs_before
    page.wait_for_timeout(6000)             # the poll runs: every request since load is a GET
    assert {m for m, _u in requests} == {"GET"}
    assert all("/api/" in u or u.endswith("/") for _m, u in requests)
    page.close()
    assert not errors, errors


def test_the_landing_page_hid_the_halt_banner(browser):
    r = routes_for_the_tabs(**{"/api/drawdown": S.drawdown(armed=True, latched=True, breached=True)})
    for tab in TABS:
        page, errors, _ = open_page(browser, routes=r, tab=tab)
        strip = page.query_selector("#gstrip")
        assert strip.is_visible(), f"no halt strip on {tab}"
        assert "DRAWDOWN HALT" in strip.inner_text()
        box = strip.bounding_box()
        assert box["y"] < 220 and box["width"] > 300, (tab, box)
        page.close()
        assert not errors, errors


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_the_tabs_and_charts_fit_the_screen(browser, width, height):
    page, errors, _ = open_page(browser, width, height)
    nav = page.evaluate("""() => { const n = document.getElementById('tabs');
        const cs = getComputedStyle(n); return {dir: cs.flexDirection, ox: cs.overflowX,
        w: n.getBoundingClientRect().width, vw: innerWidth}; }""")
    if width <= 900:
        assert nav["dir"] == "row" and nav["ox"] == "auto", nav        # a scrolling bar along the top
    else:
        assert nav["dir"] == "column" and nav["w"] < 220, nav          # a column down the side
    for tab in TABS:
        page.evaluate("(t) => { window.location.hash = t; }", tab)
        page.wait_for_timeout(250)
        m = page.evaluate("""() => ({sw: document.documentElement.scrollWidth,
            cw: document.documentElement.clientWidth,
            out: [...document.querySelectorAll('.pane svg.chsvg')].filter(s => s.offsetParent !== null)
              .filter(s => { const r = s.getBoundingClientRect();
                const sec = s.closest('section').getBoundingClientRect();
                return r.right > sec.right + 1 || r.left < sec.left - 1; }).length})""")
        assert m["sw"] == m["cw"], f"{tab} scrolls sideways at {width}: {m}"
        assert m["out"] == 0, f"a chart overflows its panel on {tab} at {width}"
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
    page, errors, _ = open_page(browser, tab="paper")
    got = page.evaluate("""() => { const pick = (sel) => { const e = document.querySelector(sel);
        return e ? getComputedStyle(e) : null; };
      const panel = getComputedStyle(document.querySelector('#gr-equity-sec')).backgroundColor;
      const o = {panel};
      for (const [k, sel] of Object.entries({tick: '#pane-paper .ch-ytick', x: '#pane-paper .ch-xtick',
            asof: '#pane-paper .chasof', empty: '#pane-paper .chnote', last: '#pane-paper .ch-vlabel'})) {
        const c = pick(sel); o[k] = c ? (c.fill && c.fill !== 'none' && sel.includes('.ch-') ? c.fill : c.color) : null; }
      return o; }""")
    panel = _rgb(got["panel"])
    for k in ("tick", "x", "asof", "last"):
        fg = _rgb(got[k])
        la, lb = sorted((_lum(fg), _lum(panel)), reverse=True)
        assert (la + 0.05) / (lb + 0.05) >= 4.5, (k, got[k], got["panel"])
    page.close()
    assert not errors, errors
