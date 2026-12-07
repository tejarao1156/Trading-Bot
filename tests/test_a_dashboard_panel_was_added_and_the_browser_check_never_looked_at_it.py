"""PANEL-COVERAGE: a panel the page paints that the browser check never looks at.

``scripts/verify_ui.py`` lists every panel it asserts is non-blank (``PANELS`` and
``HOME_AND_GRAPHS``), and ``tests/test_the_tabbed_page_in_a_real_browser.py`` runs that list in
Chromium. (Dashboard layout C, group 1, 26 Nov 2026: the tabs and panes are gone. The page's groups are the header, the always-visible
block ``#attention`` and the nine ``details.sec`` sections; the model below reads "pane" as that group, and ``dr()`` is gone, so every
panel is painted through ``draw()``.) The guards that existed ran ONE way: every row in the list exists on the page
(``test_a_panel_vanished_when_the_tabs_were_introduced``). Nothing ran the other way, so a panel
the page paints and the list never names could go blank for good and nothing would say so,
which is CLAUDE.md section 7 ("a dashboard that looks fine while a feed is dead is worse than
one that is obviously broken") with no reader. Six painted ids were in that state
(``fcastnote``, ``n2t``, ``signals``, ``precedent``, ``router`` (removed 25 Nov 2026, D12), ``freshness``), and two whole
sections painted by direct assignment (the strategy grading table and the readiness verdict)
were not named at all.

This reads the page as a document and its script as text, and fails when:

  A. an id the script paints through its own helpers -- ``dr("tab", "id", ...)`` and
     ``draw("id", ...)`` -- is neither a row in ``PANELS`` / ``HOME_AND_GRAPHS`` nor excused in
     ``EXCUSED`` below with a one-line reason;
  B. a ``<section>`` in a tab pane that the script writes into (by any helper: ``$("x")``,
     ``put("x", ...)``, ``set("x", ...)``, a list of ids) has not one element among its
     descendants that is a row, or an element the script writes into sits in a pane outside every
     section and is not a row itself -- this is the "painted by other means" case;
  C. an excuse is stale: the id left the page, is no longer painted through ``dr``/``draw``, or
     has become a row (the excuse is then wrong and hides nothing worth hiding);
  D. a row names an element the browser check would silently skip (neither inside a tab pane
     nor inside the header), which is how a row can exist and check nothing.

The checks are pure functions of (markup, script, rows, excuses), so the tests below also run
them against a copy of the page with a painted id added, with a row removed and with an excuse
that went stale, and require each to be reported: a guard that cannot fail is the thing this
file exists to prevent. The real-browser tests at the bottom prove the rows this change added
say something, in words, when their endpoint did not answer.
"""
from __future__ import annotations

import ast
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "src" / "tbot" / "web" / "static" / "index.html"
VERIFY_UI = ROOT / "scripts" / "verify_ui.py"
TABS = ("sec-chart", "sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health", "sec-market", "sec-switches",
        "sec-logs", "attention")
"""The groups the browser check visits besides the header: the nine sections and the always-visible block (the name TABS is kept)."""
SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.S)

# Painted through the page's own helpers and deliberately NOT a row, with the reason. Every
# entry is an element a row would be WRONG about: hidden by design in the healthy state, or in a
# group the browser check never visits. An excuse that merely says "not worth listing" does not
# belong here; the row costs one line.
EXCUSED: dict[str, str] = {
    "gstrip": "hidden while nothing is wrong, and verify_ui groups it as 'outside' and never "
              "prints that group; test_the_landing_page_hid_the_halt_banner drives it in Chromium",
    "c-ext": "hidden by design while the regular session is on (renderQuote), so blank is the "
             "healthy state and a row would call it broken",
    "c-mode": "hidden while the orders go to Webull paper and the bot is not dry (layout C, step 7); shown, with its reason, when not",
    "c-chain": "hidden while the option prices are current or the market is shut since the last close (layout C, step 7); shown when not",
    "c-cal": "hidden unless a calendar has lapsed or is pencilled in (renderCalChip), so blank "
             "is the healthy state and a row would call it broken",
    "c-view": "hidden unless the check's parts disagree or no chain was fetched "
              "(renderViewChip), so blank is the healthy state and a row would call it broken",
}
# A section painted by other means that no row can stand for, by heading prefix. Empty today:
# every section the script writes into has a row.
EXCUSED_SECTIONS: dict[str, str] = {}

_DR = re.compile(r'''(?<![\w$.])dr\(\s*"([a-z][a-z-]*)"\s*,\s*"([^"]+)"''')
_DRAW = re.compile(r'''(?<![\w$.])draw\(\s*"([^"]+)"''')
_QUOTED = re.compile(r'''["']([A-Za-z][\w-]*)["']''')
_VOID = frozenset({"br", "img", "input", "meta", "link", "hr", "col", "wbr", "source"})


class _PageParser(HTMLParser):
    """Collects every id (with where it sits) and every <section> (with its heading and ids)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: dict[str, dict] = {}
        self.sections: list[dict] = []
        self._open: list[tuple[str, dict, int | None]] = []
        self._heading_of: int | None = None

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            return
        a = {k: (v or "") for k, v in attrs}
        sec = next((s for _t, _a, s in reversed(self._open) if s is not None), None)
        if tag == "section":
            self.sections.append({"heading": "", "heading_open": True, "ids": [], "pane": None})
            sec = len(self.sections) - 1
        self._open.append((tag, a, sec))
        if tag == "h2" and sec is not None and self.sections[sec]["heading_open"]:
            self._heading_of = sec
        eid = a.get("id")
        if not eid:
            return
        pane, header = None, False
        for t, aa, _s in self._open:
            if t == "details" and "sec" in aa.get("class", "").split() and aa.get("id"):
                pane = aa["id"]
            elif aa.get("id") == "attention":
                pane = "attention"
            header = header or t == "header"
        self.elements[eid] = {"tag": tag, "section": sec,
                              "where": pane or ("header" if header else "outside")}
        if sec is not None:
            self.sections[sec]["ids"].append(eid)
            self.sections[sec]["pane"] = pane

    def handle_endtag(self, tag):
        if tag == "h2" and self._heading_of is not None:
            self.sections[self._heading_of]["heading_open"] = False
            self._heading_of = None
        for k in range(len(self._open) - 1, -1, -1):
            if self._open[k][0] == tag:
                del self._open[k:]
                break

    def handle_data(self, data):
        if self._heading_of is not None:
            self.sections[self._heading_of]["heading"] += data


class Page:
    """The page's markup as a document: ``elements`` id -> where it sits, ``sections`` in order."""

    def __init__(self, markup: str) -> None:
        parser = _PageParser()
        parser.feed(markup)
        self.elements = parser.elements
        self.sections = parser.sections
        for s in self.sections:
            s["heading"] = re.sub(r"\s+", " ", s["heading"]).strip()


def page_parts() -> tuple[str, str]:
    """(the markup with its script blocks removed, the script)."""
    html = INDEX.read_text(encoding="utf-8")
    blocks = SCRIPT_RE.findall(html)
    assert blocks, "index.html has no <script> block"
    return SCRIPT_RE.sub("", html), "\n".join(blocks)


def verify_ui_rows(path: Path = VERIFY_UI) -> dict[str, tuple[str, bool]]:
    """The rows scripts/verify_ui.py checks, read the way the real-browser test reads them."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    rows: dict[str, tuple[str, bool]] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in (
                "PANELS", "HOME_AND_GRAPHS"):
            for label, eid, may_be_empty in ast.literal_eval(node.value):
                rows.setdefault(eid, (label, may_be_empty))
    return rows


def painted_through_helpers(script: str) -> dict[str, set[str]]:
    """id -> the helpers that paint it (`draw`; `dr` went with the tabs), from the script as text."""
    out: dict[str, set[str]] = {}
    for _tab, eid in _DR.findall(script):
        out.setdefault(eid, set()).add("dr")
    for eid in _DRAW.findall(script):
        out.setdefault(eid, set()).add("draw")
    return out


def written_into(page: Page, script: str) -> set[str]:
    """Every id of the page that the script names as a quoted literal anywhere.

    Deliberately wider than "assigned to": the page paints through `$("x")`, `put("x", ...)`,
    `set("x", ...)`, `chip($("x"), ...)`, `kv($("x"), ...)` and lists of ids it loops over, and
    this page has no input a script would read from, so a quoted id is a written one.
    """
    return {m for m in _QUOTED.findall(script) if m in page.elements}


# ----------------------------------------------------------------------------- the checks

def ids_without_a_row(page: Page, script: str, rows: dict, excused: dict) -> list[str]:
    """A: a helper-painted id that the browser check does not know and nobody excused."""
    found = []
    for eid, helpers in sorted(painted_through_helpers(script).items()):
        if eid in rows or eid in excused:
            continue
        el = page.elements.get(eid)
        where = el["where"] if el else "NOT IN THE MARKUP"
        found.append(f"#{eid} ({'/'.join(sorted(helpers))}, {where})")
    return found


def sections_without_a_row(page: Page, script: str, rows: dict, excused: dict) -> list[str]:
    """B: a pane section the script writes into with no element the browser check looks at."""
    written = written_into(page, script) | set(painted_through_helpers(script))
    found = []
    for s in page.sections:
        if s["pane"] not in TABS:
            continue
        mine = [i for i in s["ids"] if i in written]
        if not mine or any(i in rows for i in s["ids"]):
            continue
        if any(s["heading"].startswith(prefix) for prefix in excused):
            continue
        found.append(f"section {s['heading']!r} in the {s['pane']} tab (paints "
                     + ", ".join("#" + i for i in sorted(mine)[:6]) + ")")
    for eid in sorted(written):
        if eid in TABS:
            # Layout C (26 Nov 2026): the nine `<details>` sections ARE the groups the browser check visits, and the script names them
            # (`SECTIONS`, `SEC_TITLES`, `open=`); a group is not a panel painted into a group.
            continue
        el = page.elements[eid]
        if el["where"] in TABS and el["section"] is None and eid not in rows:
            found.append(f"#{eid} in the {el['where']} tab, outside every section")
    return found


def stale_excuses(page: Page, script: str, rows: dict, excused: dict,
                  excused_sections: dict) -> list[str]:
    """C: an excuse that no longer excuses anything."""
    painted = painted_through_helpers(script)
    found = []
    for eid, reason in sorted(excused.items()):
        if not reason or "\n" in reason or len(reason) > 240:
            found.append(f"#{eid}: the reason must be one non-empty line (under 240 characters)")
        if eid not in page.elements:
            found.append(f"#{eid}: no longer in the page, so there is nothing to excuse")
        elif eid not in painted:
            found.append(f"#{eid}: no longer painted through dr()/draw(), so nothing needs excusing")
        if eid in rows:
            found.append(f"#{eid}: is a row in verify_ui.py now, so the excuse is wrong")
    for prefix, reason in sorted(excused_sections.items()):
        if not reason or "\n" in reason:
            found.append(f"section {prefix!r}: the reason must be one non-empty line")
        if not any(s["heading"].startswith(prefix) for s in page.sections):
            found.append(f"section {prefix!r}: no section has that heading any more")
    return found


def rows_the_browser_check_skips(page: Page, rows: dict) -> list[str]:
    """D: a row on an element in neither a tab pane nor the header: both checkers skip it."""
    return [f"#{eid} ({label}) sits {page.elements[eid]['where']!r}"
            for eid, (label, _e) in sorted(rows.items())
            if eid in page.elements and page.elements[eid]["where"] not in (*TABS, "header")]


def _real() -> tuple[Page, str, dict]:
    markup, script = page_parts()
    return Page(markup), script, verify_ui_rows()


# ------------------------------------------------------------------------ the named guard

def test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it():
    """Every id the page paints through `dr`/`draw`, and every pane section it writes into, is
    one the real-browser check looks at, or carries a one-line reason it cannot."""
    page, script, rows = _real()
    ids = ids_without_a_row(page, script, rows, EXCUSED)
    sections = sections_without_a_row(page, script, rows, EXCUSED_SECTIONS)
    assert not ids, (
        "the page paints these ids and scripts/verify_ui.py never looks at them, so each can go "
        "blank for good and no check says so. Add a row to PANELS (may_be_empty False unless a "
        "blank IS the healthy state, and say why in a comment) or, only if a row would be wrong, "
        "excuse it in EXCUSED with a one-line reason:\n  " + "\n  ".join(ids))
    assert not sections, (
        "the page writes into these sections by other means and no element in them is a row, so "
        "the browser check never visits the panel at all. Add a row for the panel's main "
        "element:\n  " + "\n  ".join(sections))


def test_an_excused_panel_was_deleted_and_the_excuse_stayed():
    """The allowlist cannot rot: each excuse names an id still on the page, still painted
    through the helpers, still not a row, with a one-line reason."""
    page, script, rows = _real()
    stale = stale_excuses(page, script, rows, EXCUSED, EXCUSED_SECTIONS)
    assert not stale, "stale entries in EXCUSED / EXCUSED_SECTIONS:\n  " + "\n  ".join(stale)


def test_a_row_named_an_element_neither_check_visits():
    """A row on an element outside every tab pane and the header is skipped by verify_ui.py
    (it never prints an 'outside' group) and by the real-browser test (it only walks the tabs),
    so the row reads as coverage and is none."""
    page, _script, rows = _real()
    assert not rows_the_browser_check_skips(page, rows)


def test_the_panel_guard_found_the_page_it_was_meant_to_scan():
    """A scan that matched nothing would pass every check above. Floors set just under what the
    page holds today: far above zero, so the case where the scan found nothing cannot pass, and
    they move only when panels are removed on purpose.

    Moved down on 2026-11-05 (UI-8 step 1, the dashboard-and-shadow-learning redesign): twelve
    tabs became two, and the SPY/QQQ pages, the News tab, the Market tab's contract-table/
    gamma detail and four Learning-tab research panels (precedent, cost alternatives, event
    study, the daily research run) were cut outright. `fcastnote`, `n2t` and `precedent` are no
    longer rows in verify_ui.py's PANELS -- their panels are gone, not merely relabelled."""
    page, script, rows = _real()
    painted = painted_through_helpers(script)
    helpers = [h for hs in painted.values() for h in hs]
    pane_sections = [s for s in page.sections if s["pane"] in TABS]
    assert helpers.count("dr") == 0, "dr() is back: the tabs went and every panel is painted through draw()"
    assert helpers.count("draw") >= 40, helpers.count("draw")
    assert len(page.elements) >= 145, len(page.elements)
    assert len(pane_sections) >= 27, len(pane_sections)
    assert all(s["heading"] for s in pane_sections), "a section heading was not read"
    assert len(rows) >= 58, len(rows)
    assert len([i for i in painted if i in rows]) >= 33, "too few painted ids are rows"
    assert len(written_into(page, script)) >= 120
    # the three of the original six still drawn (fcastnote/n2t/precedent are cut, see above),
    # and the two sections painted by other means
    for eid in ("freshness", "learnpaths", "blockers"):
        assert eid in rows, f"#{eid} is no longer a row"
    # removed on 5 Dec 2026 (group G1): the ranked-signals panel and the readiness summary
    for eid in ("signals", "readysummary", "exitarms", "premarket"):
        assert eid not in rows, f"#{eid}'s panel is removed; it should not be a row any more"
    assert "router" not in rows, "#router (the model layer's panel) was removed on 25 Nov 2026 (D12)"
    for eid in ("fcastnote", "n2t", "precedent"):
        assert eid not in rows, f"#{eid}'s panel is cut; it should not be a row any more"


# ------------------------------------------- the guard fails on the mistake it is named for

def _with_added(pane: str, element: str, call: str) -> tuple[Page, str]:
    """A copy of the page with `element` first inside the section `pane` (an old tab name stands for the section that holds most of its
    panels) and `call` appended to its script."""
    markup, script = page_parts()
    section = {"paper": "sec-trades", "shadow": "sec-learning"}.get(pane, pane)
    opener = re.search(rf'<details class="sec" id="{section}">.*?<div class="pane-grid secbody">', markup, re.S)
    assert opener, pane
    changed = markup[:opener.end()] + element + markup[opener.end():]
    return Page(changed), script + "\n" + call


def test_the_guard_reports_a_painted_id_added_without_a_row():
    page, script, rows = _real()
    assert ids_without_a_row(page, script, rows, EXCUSED) == []
    mutated, mscript = _with_added(
        "paper", '<div id="brandnewpanel"></div>',
        'draw("brandnewpanel",()=>renderBrandNew(x),"row");')
    found = ids_without_a_row(mutated, mscript, rows, EXCUSED)
    assert len(found) == 1 and "#brandnewpanel" in found[0], found
    # and the same through the other helper
    mutated, mscript = _with_added(
        "paper", '<div id="brandnewchip"></div>', 'draw("brandnewchip",()=>1);')
    assert any("#brandnewchip" in f for f in ids_without_a_row(mutated, mscript, rows, EXCUSED))


def test_the_guard_reports_a_section_painted_by_direct_assignment():
    page, script, rows = _real()
    assert sections_without_a_row(page, script, rows, EXCUSED_SECTIONS) == []
    mutated, mscript = _with_added(
        "shadow", '<section><h2>Brand new panel</h2><div id="brandnewbody"></div></section>',
        '$("brandnewbody").innerHTML="x";')
    found = sections_without_a_row(mutated, mscript, rows, EXCUSED_SECTIONS)
    assert len(found) == 1 and "Brand new panel" in found[0], found
    # a writer that goes through a local helper with the id as a string is still a writer
    mutated, mscript = _with_added(
        "paper", '<section><h2>Another new panel</h2><div id="anotherbody"></div></section>',
        'put("anotherbody",html);')
    assert any("Another new panel" in f for f in
               sections_without_a_row(mutated, mscript, rows, EXCUSED_SECTIONS))
    # an element in a pane with no section round it has nothing to inherit a row from
    mutated, mscript = _with_added(
        "shadow", '<div id="loosebody"></div>', '$("loosebody").textContent="x";')
    assert any("#loosebody" in f for f in
               sections_without_a_row(mutated, mscript, rows, EXCUSED_SECTIONS))


def test_the_guard_reports_a_row_that_was_deleted():
    page, script, rows = _real()
    for gone in ("freshness", "blockers", "stratfeatures", "positions"):
        fewer = {k: v for k, v in rows.items() if k != gone}
        assert any(f"#{gone} " in f for f in ids_without_a_row(page, script, fewer, EXCUSED)), gone
    # the section painted by other means is found by the section rule alone
    fewer = {k: v for k, v in rows.items() if k != "learnpaths"}
    found = sections_without_a_row(page, script, fewer, EXCUSED_SECTIONS)
    assert any("How each strategy is grading" in f for f in found), found


def test_the_guard_reports_an_excuse_that_went_stale():
    page, script, rows = _real()
    assert stale_excuses(page, script, rows, EXCUSED, EXCUSED_SECTIONS) == []
    # deleted from the page
    assert any("no longer in the page" in f for f in stale_excuses(
        page, script, rows, {"c-deleted": "was a chip"}, {}))
    # still on the page, no longer painted through the helpers
    assert any("no longer painted" in f for f in stale_excuses(
        page, script, rows, {"attention": "a container nobody paints"}, {}))
    # became a row
    assert any("is a row" in f for f in stale_excuses(
        page, script, {**rows, "c-ext": ("Extended hours", True)}, EXCUSED, {}))
    # a reason that is not one line
    assert stale_excuses(page, script, rows, {"c-ext": ""}, {})
    assert stale_excuses(page, script, rows, {"c-ext": "two\nlines"}, {})
    # a section excuse for a heading that no longer exists
    assert any("no section has that heading" in f for f in stale_excuses(
        page, script, rows, {}, {"A heading that was removed": "reason"}))


def test_the_guard_reports_a_row_on_an_element_nobody_visits():
    page, _script, rows = _real()
    assert rows_the_browser_check_skips(page, rows) == []
    # `gstrip` is the page's one element that is in no section, not in `#attention` and not in the header
    assert page.elements["gstrip"]["where"] == "outside"
    assert rows_the_browser_check_skips(page, {**rows, "gstrip": ("Halt strip", True)})


# ----------------------------------------- the rows this change added, in a real browser

# endpoint -> the ids this change added that it feeds. None of them may be blank when it did not
# answer: each says so in words, which is the whole reason they can be rows with may_be_empty
# False.
#
# UI-8 step 1 (2026-11-05): /api/forecast's and /api/news_to_trade's rows (fcastnote, n2t) and
# /api/contracts' four captions are gone with the Market tab's contract-table detail and the News
# tab -- both endpoints are still fetched unconditionally (proved elsewhere), just no longer
# painted into a row this guard can drive in a real browser.
NEW_ROWS_BY_ENDPOINT = {
    "/api/freshness": ["freshness"],
    "/api/learning": ["learnpaths"],
    # STRATEGY-SPACE's own row (/api/strategies, the sp-* ids) removed 12 Nov 2026 along with
    # the endpoint itself (0/36 sides ever cleared to trade; see
    # docs/LAYER-CLEANUP-PLAN-2026-11-12.md).
}


@pytest.fixture(scope="module")
def browser():
    # Imported here, not at the top: the guard above must never be skipped for want of a browser.
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def _blank_or_hidden(page, eids: list[str]) -> list[str]:
    # UI-8 step 1 (2026-11-05): the strategy_space grid (sp-now/sp-rank/sp-boxes/sp-note) sits
    # inside a <details> that is COLLAPSED by default on purpose (the redesign plan's explicit
    # "collapsed-by-default drill-down" for a 50-box grid nobody needs staring at daily) -- a
    # native <details> hides its content from `is_visible()` while closed. This check is about
    # content correctness ("did it say why, in words, rather than going silently blank"), not
    # about the operator's default view, so every ancestor <details> is force-opened first; the
    # page's own default (open for the always-visible trust strip, closed for the strategy
    # grid) is unaffected -- this only changes what THIS check can see.
    page.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = true)")
    out = []
    for eid in eids:
        el = page.query_selector(f"#{eid}")
        if el is None:
            out.append(f"#{eid} is gone")
        elif not el.is_visible():
            out.append(f"#{eid} is not visible")
        elif not (el.inner_text() or "").strip():
            out.append(f"#{eid} is blank")
    return out


# 5 Dec 2026 (removal, group G1): no new row sits in the Strategies section any more (its panels went with the strategies).
@pytest.mark.parametrize("tab", ["sec-learning", "sec-health"])
def test_a_panel_this_guard_added_said_so_when_its_endpoint_did_not_answer(browser, tab):
    """The answered state is the existing tab test's. This is the other one: every endpoint
    that feeds a new row unanswered at once, on a page whose header still answers."""
    from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

    page_model, _script, rows = _real()
    routes = routes_for_the_tabs()
    for endpoint in NEW_ROWS_BY_ENDPOINT:
        assert endpoint in routes, f"{endpoint} was not served, so this would prove nothing"
        routes.pop(endpoint)
    ids = [i for ids in NEW_ROWS_BY_ENDPOINT.values() for i in ids
           if page_model.elements[i]["where"] == tab]
    assert ids, f"no new row on {tab}"
    assert all(i in rows and rows[i][1] is False for i in ids)
    page, errors, _ = open_page(browser, routes=routes, tab=None)
    problems = _blank_or_hidden(page, ids)
    page.close()
    assert not problems, problems
    # a 404 is logged by the browser as a console error; a thrown exception is not that
    assert not [e for e in errors if e.startswith("pageerror")], errors


@pytest.mark.parametrize("answered", [True, False])
def test_the_header_rows_render_in_a_real_browser(browser, answered):
    """The tab test walks the seven panes and never the header, so the header rows (and the
    three this change added) were only ever run by scripts/verify_ui.py against a live page."""
    from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

    page_model, _script, rows = _real()
    routes = routes_for_the_tabs()
    if not answered:
        for endpoint in ("/api/webull", "/api/account", "/api/market", "/api/quote",
                         "/api/opening_drive"):
            routes.pop(endpoint, None)
    ids = [i for i, (_l, may_be_empty) in rows.items()
           if page_model.elements.get(i, {}).get("where") == "header" and not may_be_empty]
    assert {"c-live", "c-session", "c-open"} <= set(ids), "the header rows the page always shows are not all rows"
    page, errors, _ = open_page(browser, routes=routes, tab=None)
    problems = _blank_or_hidden(page, ids)
    page.close()
    assert not problems, problems
    assert not [e for e in errors if e.startswith("pageerror")], errors
