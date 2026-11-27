"""Dashboard layout C, group 1, fix round 1 (26 Nov 2026): an opened side section never covers what needs the reader now.

The review of the first build found that an opened side section reached over the main column (above 1,100 px) and covered both
Sell buttons, the standing-sell head and the money line, that the open state came back at every reload, and that the strip's own
links (DEAD FEED, DRAWDOWN HALT) opened exactly the sections that did it. These tests ask the browser, at the centre of each
protected element, which element is on top (`document.elementFromPoint`), and whether any opened section's box meets the element's
box. They run in real Chromium on the repository's page fixture and skip only when Chromium cannot launch.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

sync_api = pytest.importorskip("playwright.sync_api")

HTML = INDEX.read_text(encoding="utf-8")
SIDE = ("sec-health", "sec-money", "sec-why", "sec-learning", "sec-market", "sec-switches", "sec-logs")
SIZES = [(1440, 900), (1280, 800), (1101, 800), (390, 844)]
PROTECTED = ("#positions button.lc-act", "#c-protection", "#protectionhead", "#protectionbanner", "#home-today")

PROBE = """(sels) => {
  const out = [];
  const open = [...document.querySelectorAll('details.sec[open]')].map(d => [d.id, d.getBoundingClientRect()]);
  for (const sel of sels) {
    for (const e of document.querySelectorAll(sel)) {
      const b = e.getBoundingClientRect();
      if (b.width === 0 && b.height === 0) continue;                       // an empty banner has no box to cover
      const t = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
      const top = (t === e || e.contains(t)) ? null : ((t && t.closest('details.sec')) || {}).id || (t && t.tagName);
      const met = open.filter(([id, r]) => r.left < b.right && r.right > b.left && r.top < b.bottom && r.bottom > b.top).map(o => o[0]);
      out.push({sel, covered_by: top, meets: met});
    }
  }
  return out;
}"""


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def _check(page, what):
    page.evaluate("() => window.scrollTo(0, 0)")
    page.wait_for_timeout(200)
    rows = page.evaluate(PROBE, list(PROTECTED))
    assert any(r["sel"].endswith("lc-act") for r in rows), "no Sell button was found to test"
    bad = [r for r in rows if r["covered_by"] or r["meets"]]
    assert not bad, f"{what}: an opened section covers what needs the reader: {bad}"


@pytest.mark.parametrize("width,height", SIZES)
def test_an_opened_side_section_covered_the_sell_buttons_the_standing_sell_head_or_the_money_line(browser, width, height):
    """Each side section opened in turn, and all of them together: the two Sell buttons, the standing-sell chip, its head and
    banner and the money line are still on top and are met by no opened section's box (B1 of the review of 26 Nov 2026)."""
    page, errors, _ = open_page(browser, width, height, tab=None)
    for sid in SIDE:
        page.evaluate("(s) => { document.querySelectorAll('details.sec').forEach(d => d.open = false); document.getElementById(s).open = true; }", sid)
        page.wait_for_timeout(250)
        _check(page, f"{sid} at {width}")
    page.evaluate("(ids) => ids.forEach(i => { document.getElementById(i).open = true; })", list(SIDE))
    page.wait_for_timeout(250)
    _check(page, f"all side sections at {width}")
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_reload_with_a_remembered_open_section_covered_the_sell_buttons(browser, width, height):
    """The open state is kept in `tbot.open` and restored at each load. A section remembered open (the review used Health, Money
    and Why) must not cover what needs the reader after the reload either."""
    remembered = json.dumps(list(SIDE))
    page, errors, _ = open_page(browser, width, height, tab=None,
                                init_script=f"try{{window.localStorage.setItem('tbot.open', {json.dumps(remembered)});}}catch(e){{}}")
    assert page.evaluate("() => document.querySelectorAll('details.sec[open]').length") >= len(SIDE), "the remembered sections did not come back"
    _check(page, f"a reload with {len(SIDE)} sections remembered open at {width}")
    page.reload()
    page.wait_for_function("() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')", timeout=30_000)
    page.wait_for_timeout(300)
    _check(page, f"a second reload at {width}")
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", [(1440, 900), (1101, 800), (390, 844)])
def test_a_strip_link_opened_the_section_that_covered_sell(browser, width, height):
    """With /api/market missing the strip says DEAD FEED and links to Health; a drawdown halt links to Money. A click on each link
    opens the section it names and Sell, the standing-sell chip and the money line stay on top (the moments a reader most needs Sell)."""
    routes = routes_for_the_tabs()
    routes.pop("/api/market", None)
    page, errors, _ = open_page(browser, width, height, routes=routes, tab=None)
    links = page.evaluate("() => [...document.querySelectorAll('#gstrip a[data-tab^=\"open=\"]')].map(a => a.getAttribute('data-tab'))")
    assert links, "the strip has no section link to click (the fixture no longer draws DEAD FEED)"
    for target in links:
        page.evaluate("(t) => { const a = document.querySelector('#gstrip a[data-tab=\"' + t + '\"]'); a && a.click(); }", target)
        page.wait_for_timeout(400)
        sid = target.split("=", 1)[1].split(",")[0]
        assert page.evaluate("(s) => document.getElementById(s).open", sid), f"the link {target} did not open its section"
        _check(page, f"after the strip link {target} at {width}")
    page.close()
    # the one error the test makes itself: the route it removed answers 404
    assert not [e for e in errors if "Failed to load resource" not in e], errors


def test_the_overlay_rule_was_still_in_the_style_sheet():
    """The rule that lifts an opened side section over the main column (`position:relative`, a z-index and a negative left margin
    that reaches back across the page) is the cause of B1. It is not in the style sheet."""
    css = HTML[HTML.index("<style>"):HTML.index("</style>")]
    assert "var(--sbw" not in css and "100vw" not in css.split(".cside", 1)[1][:600], "the overlay's margin is still in the style sheet"
    for rule in re.findall(r"\.cside details\.sec\[open\]\s*\{([^}]*)\}", css):
        assert "z-index" not in rule and "position:relative" not in rule.replace(" ", "") and "margin-left:calc" not in rule, rule
