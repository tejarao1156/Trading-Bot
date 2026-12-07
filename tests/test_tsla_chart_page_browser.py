"""The Tesla chart's section in a REAL browser (Part P2, 7 Dec 2026): layout, the switch, the repaint and the 404.

The fake DOM of ``tests/page_harness.py`` has no layout, no scroll and no request log, so these tests serve the page from disk into Chromium (Playwright), answer
every ``/api/*`` request from the fixture of ``tests/ui7_routes.py`` (no network), and measure. The chart route is served the server builder's golden payload
(Tue 24 Nov 2026, to 10:15) or, for the size test, a full session of 390 one-minute bars.

It skips ONLY when Chromium cannot launch.
"""
from __future__ import annotations

import datetime as dt
import json
import re

import pytest

from tests.page_harness import legacy_path
from tests.test_dashboard_render import INDEX
from tests.ui7_routes import in_session_routes

sync_api = pytest.importorskip("playwright.sync_api")

SIZES = [(1440, 900), (1280, 800), (390, 844)]


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def _open(browser, width, height, routes, address="open=sec-chart"):
    """Open the page at an address with the section open. Returns (page, errors, requests): every request path the page made, in order."""
    page = browser.new_page(viewport={"width": width, "height": height})
    errors: list[str] = []
    requests: list[str] = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console.error: {m.text}") if m.type == "error" else None)

    def api(route):
        path = re.sub(r"\?.*$", "", route.request.url.split("://", 1)[1].split("/", 1)[1])
        requests.append(("/" + path, route.request.method))
        legacy = legacy_path("/" + path)
        if legacy in routes:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(routes[legacy]))
        else:
            route.fulfill(status=404, content_type="application/json", body="null")

    page.route("**/api/**", api)
    page.route("http://ui7.test/", lambda route: route.fulfill(status=200, content_type="text/html", body=INDEX.read_text(encoding="utf-8")))
    page.goto("http://ui7.test/#" + address)
    page.wait_for_function("() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
    page.wait_for_timeout(400)
    return page, errors, requests


def _routes(payload=None, *, serve=True):
    r = in_session_routes()
    if not serve:
        r.pop("/api/tsla_chart", None)
    elif payload is not None:
        r["/api/tsla_chart"] = payload
    return r


def _real_errors(errors):
    """The fixture answers a route it does not hold with 404, and Chromium logs each as a console error: those are not the page's."""
    return [e for e in errors if "404" not in e and "Failed to load resource" not in e]


def _full_session_payload():
    import tests._tsla_chart_fixture as F

    saved = F.NEWEST
    F.NEWEST = dt.datetime(2026, 12, 7, 16, 0, tzinfo=F.ET)
    try:
        return F.build_payload()
    finally:
        F.NEWEST = saved


MEASURE = """() => {
  const sec = document.getElementById('sec-chart'), body = document.getElementById('tsla-chart-body');
  const fig = document.getElementById('ch-tsla-f2'), svg = fig ? fig.querySelector('svg') : null;
  const sb = sec.getBoundingClientRect(), fb = fig ? fig.getBoundingClientRect() : null;
  return {open: sec.open, scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth,
    secLeft: sb.left, secRight: sb.right, figRight: fb ? fb.right : null, figWidth: fb ? fb.width : null,
    svgBytes: svg ? svg.outerHTML.length : 0, bodyText: body.innerText, bodyLen: body.innerHTML.length, line: document.getElementById('sum-chart').innerText,
    links: [...body.querySelectorAll('a.tcl')].map(a => a.getAttribute('href')), sw: !!body.querySelector('.tc-sw'),
    grid: !!body.querySelector('.tc-grid'), fold: !!body.querySelector('details.tc-bars'), scrollY: window.scrollY};
}"""


@pytest.mark.parametrize("width,height", SIZES)
def test_the_chart_section_overflowed_the_screen(browser, width, height):
    page, errors, _req = _open(browser, width, height, _routes())
    m = page.evaluate(MEASURE)
    page.close()
    assert m["open"] is True, "the `open=sec-chart` address opens the section"
    assert m["scrollW"] == m["clientW"], f"the page scrolls sideways at {width}: {m['scrollW']} against {m['clientW']}"
    assert m["figWidth"] and m["figRight"] <= m["secRight"] + 1, f"the chart pokes out of its section at {width}: {m}"
    assert m["sw"] and m["grid"] and m["fold"], "the switch row, the chart with its values box and the bars fold are drawn"
    assert not _real_errors(errors), errors


def test_the_chart_section_was_open_on_a_first_visit(browser):
    page, errors, requests = _open(browser, 1440, 900, _routes(), address="")
    m = page.evaluate(MEASURE)
    page.close()
    assert m["open"] is False
    assert "TSLA" in m["line"], "a closed section still says what it holds"
    assert not _real_errors(errors), errors
    assert not any(method != "GET" for _p, method in requests), "the page sent something other than a GET"


def test_a_switch_link_scrolled_the_page_or_sent_a_request(browser):
    page, errors, requests = _open(browser, 1440, 900, _routes())
    n_before = sum(1 for p, _m in requests if p.endswith("/tsla_chart"))
    # a click on a link that is off the screen makes Playwright scroll it into view; that is the tool's scroll and not the page's, so the link is brought into view first
    page.locator("#tsla-chart-body a.tcl").first.scroll_into_view_if_needed()
    y0 = page.evaluate("() => window.scrollY")
    for name, k, style in (("tsla=15", "15", "line"), ("tsla=15c", "15", "candles"), ("tsla=1c", "1", "candles"), ("tsla=5c", "5", "candles"), ("tsla=5", "5", "line")):
        page.click(f'a.tcl[href="#{name}"]')
        page.wait_for_timeout(250)
        m = page.evaluate(MEASURE)
        text = page.evaluate("() => document.getElementById('tsla-chart-body').innerText")
        assert re.search(rf"· {k}-minute {style}\b", text), (name, text[:400])
        assert page.evaluate("() => location.hash") == "#" + name
        assert m["scrollY"] == y0, f"{name}: the page moved ({y0} to {m['scrollY']})"
        on = page.evaluate("() => [...document.querySelectorAll('#tsla-chart-body a.tcl.on')].map(a => a.getAttribute('href'))")
        assert f"#{name}" in on, (name, on)
    n_after = sum(1 for p, _m in requests if p.endswith("/tsla_chart"))
    page.close()
    assert n_after - n_before <= 1, f"a click on a switch link read the route {n_after - n_before} times; the repaint uses the reads in hand (one poll at most)"
    assert not _real_errors(errors), errors


def test_a_bot_that_does_not_serve_the_chart_drew_empty_axes_in_the_browser(browser):
    page, errors, _req = _open(browser, 1440, 900, _routes(serve=False))
    m = page.evaluate(MEASURE)
    page.close()
    assert "does not serve the chart yet" in m["bodyText"] and "next restart" in m["bodyText"]
    assert m["svgBytes"] == 0 and not m["sw"] and not m["links"]
    assert "does not serve the chart yet" in m["line"]
    assert not _real_errors(errors), errors


def test_a_chart_the_bot_could_not_build_was_drawn_as_axes(browser):
    p = {"available": False, "why": "the loop has not published the one-minute tape yet"}
    page, errors, _req = _open(browser, 1280, 800, _routes(p))
    m = page.evaluate(MEASURE)
    page.close()
    assert "the loop has not published the one-minute tape yet" in m["bodyText"]
    assert m["svgBytes"] == 0, "no axes for a chart nobody has"
    assert "no chart" in m["line"]
    assert not _real_errors(errors), errors


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_a_full_session_of_one_minute_bars_overflowed_or_froze_the_page(browser, width, height):
    """390 one-minute bars as candles: the page still fits, and the time to draw it is printed for the report (`-rP`)."""
    payload = _full_session_payload()
    page, errors, _req = _open(browser, width, height, _routes(payload), address="open=sec-chart&tsla=1c")
    m = page.evaluate(MEASURE)
    t = page.evaluate("""() => { const t0=performance.now(); tslaKey=null; paint(lastD); return performance.now()-t0; }""")
    page.close()
    print("TSLA_CHART_390_BROWSER", json.dumps({"width": width, "svg_bytes": m["svgBytes"], "body_chars": m["bodyLen"], "paint_ms": round(t, 1)}))
    assert m["scrollW"] == m["clientW"], f"the page scrolls sideways at {width}"
    assert m["svgBytes"] > 5000 and m["figWidth"] <= width
    assert m["fold"], "the bars fold holds every bar"
    assert not _real_errors(errors), errors


def test_the_chart_section_changed_the_page_lock_in_the_browser(browser):
    """The section adds links and no control: no button, form, input or select inside it, and every link goes to a place on this page."""
    page, errors, _req = _open(browser, 1440, 900, _routes())
    got = page.evaluate("""() => { const b = document.getElementById('sec-chart');
      return {controls: b.querySelectorAll('button,form,input,select,textarea').length,
              hrefs: [...b.querySelectorAll('a')].map(a => a.getAttribute('href'))}; }""")
    page.close()
    assert got["controls"] == 0
    assert got["hrefs"] and all(h.startswith("#tsla=") for h in got["hrefs"]), got["hrefs"]
    assert not _real_errors(errors), errors
