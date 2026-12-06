"""LEARNING-LOOP T3.5: the failure banner and the replay panel, drawn by a REAL browser.

The fake DOM in ``tests/page_harness.py`` has no layout and no style, so it cannot say whether
the strip is a large red band, whether it sits on every tab, or whether the replay table pushes
a phone screen sideways. This serves the page from disk into Chromium (as
``tests/test_the_page_fits_the_screen.py`` does), answers every ``/api/*`` request from
canned routes by interception, and measures. No server, no network, no request to the live
dashboard. It skips only when Chromium cannot launch.
"""
import pytest

from tests import rule_loop_support as RL
from tests.test_the_page_fits_the_screen import _open
from tests.ui7_routes import in_session_routes
from tests.ui7_support import now_et

sync_api = pytest.importorskip("playwright.sync_api")

TABS = ("paper", "shadow", "data")
SIZES = [(1440, 900), (390, 844)]


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def _paused_by_hand():
    routes = in_session_routes()
    status = routes["/api/status"]
    tiers = {**status["strategy_tiers"]["tiers"], "long_term": "shadow"}
    routes["/api/status"] = {**status, "strategy_tiers": {**status["strategy_tiers"],
                                                          "tiers": tiers}}
    return routes


STRIP = """() => {
  const strip = document.getElementById('gstrip');
  const big = strip.querySelector('.gs.big');
  const b = strip.getBoundingClientRect();
  const bb = big ? big.getBoundingClientRect() : null;
  const cs = big ? getComputedStyle(big) : null;
  return {hidden: strip.hidden, shown: b.height > 0, height: b.height,
          bigHeight: bb ? bb.height : 0, bigWidth: bb ? bb.width : 0,
          background: cs ? cs.backgroundColor : null, color: cs ? cs.color : null,
          text: strip.innerText, position: getComputedStyle(strip).position,
          scrollW: document.documentElement.scrollWidth,
          clientW: document.documentElement.clientWidth,
          buttons: strip.querySelectorAll('button,input,form,select,textarea').length};
}"""


@pytest.mark.parametrize("width,height", SIZES)
@pytest.mark.parametrize("tab", TABS)
def test_the_banner_is_a_large_red_strip_on_every_tab(browser, tab, width, height):
    page, errors = _open(browser, width, height, _paused_by_hand(), tab=tab)
    m = page.evaluate(STRIP)
    page.close()
    assert not errors, errors
    assert m["hidden"] is False and m["shown"], f"no banner on the {tab} tab at {width}px"
    assert "Paused by you" in m["text"] and "No new long_term paper trades" in m["text"]
    assert m["bigHeight"] >= 80, f"the banner is not large: {m['bigHeight']}px high"
    assert m["bigWidth"] >= width * 0.85, "the banner does not run across the page"
    assert m["background"] == "rgb(176, 18, 27)", m["background"]
    assert m["color"] == "rgb(255, 255, 255)", m["color"]
    assert m["buttons"] == 0, "the banner holds a control"
    assert m["scrollW"] <= m["clientW"], "the banner pushes the page sideways"
    if width > 900:
        assert m["position"] == "sticky", "the banner scrolls away from the top of the tab"


@pytest.mark.parametrize("width,height", SIZES)
def test_a_quiet_session_has_no_strip_in_a_real_browser(browser, width, height):
    page, errors = _open(browser, width, height, in_session_routes(), tab="shadow")
    m = page.evaluate(STRIP)
    page.close()
    assert not errors, errors
    assert m["hidden"] is True and not m["shown"], m["text"]


@pytest.mark.parametrize("width,height", SIZES)
def test_the_replay_panel_fits_the_screen_and_says_what_it_is(browser, width, height):
    routes = in_session_routes()
    doc = RL.report(now_et()[:10], rules=[RL.rule(f"rule_{i}@variant", net_today=None,
                                                  reason_none="coverage 80% under the 90% line")
                                          for i in range(12)])
    routes["/api/rule_loop"] = RL.served(doc)
    page, errors = _open(browser, width, height, routes, tab="shadow")
    # Layout C (26 Nov 2026): the replay panel is in the section "Learning and research", shut on a first visit; open it as a reader would.
    page.evaluate("() => { document.getElementById('sec-learning').open = true; }")
    page.wait_for_timeout(100)
    m = page.evaluate("""() => {
      const el = document.getElementById('rule-loop');
      const sec = document.getElementById('rule-loop-sec');
      const r = sec.getBoundingClientRect();
      return {text: el.innerText, h2: sec.querySelector('h2').innerText, width: r.width,
              scrollW: document.documentElement.scrollWidth,
              clientW: document.documentElement.clientWidth, visible: r.height > 0};
    }""")
    page.close()
    assert not errors, errors
    assert m["visible"] and "virtual replay, not paper" in m["h2"]
    assert "rule_11@variant v1" in m["text"] and "judgements spent 2 of 14" in m["text"]
    assert "$0.00" not in m["text"], "a null net was drawn as a dollar figure"
    assert m["scrollW"] <= m["clientW"], "the 10-column table pushed the page sideways"
