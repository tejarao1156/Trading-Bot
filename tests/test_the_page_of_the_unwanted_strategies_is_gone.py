"""G1 of the removal of 5 Dec 2026: the page of the strategies that are gone.

The operator removed every strategy except `long_term`. G1 takes the panels, the reads and the warning-strip
items of the others off the dashboard page (display only: nothing here changes what `long_term` buys, sells,
records or refuses). Each test is named after the mistake it guards.

Two kinds of test: the page text (a removed id or read is still there) and the page drawn (the served script
run in node, or in Chromium on the repository's fixtures).
"""
from __future__ import annotations

import re

import pytest

from tbot.web.api_namespace import API_NAMESPACE
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, script_source, strip_comments
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

sync_api = pytest.importorskip("playwright.sync_api")

HTML = INDEX.read_text(encoding="utf-8")
CODE = strip_comments(script_source())          # the page script without its comments

REMOVED_ROUTES = (
    "/api/opening_drive", "/api/macd_rsi", "/api/watch_macd_rsi", "/api/lab", "/api/drive_earn_back",
    "/api/shadow_auto_promotions", "/api/shadow_pnl", "/api/shadow", "/api/signals", "/api/rule_loop",
    "/api/exit_arms", "/api/parameter_proposals", "/api/premarket", "/api/cost_alternatives",
)
# Every element id the 28 rows of the browser check named for a removed panel, and the containers around them.
REMOVED_IDS = (
    "learning", "deskline", "top-picks", "lab", "exitarms", "exitarms-state", "premarket", "premarket-asof", "c-drive",
    "signals", "readysummary", "strategy-boxes-shadow", "parameter-proposals", "shadow-auto-promotions", "rule-loop",
    "drive-earn-back", "all-trades-shadow", "macdrsi", "macdrsi-asof", "t-macdrsi", "macdrsi-rows", "macdrsi-note",
    "mw-body-tsla", "mw-asof-tsla", "t-mw-tsla", "mw-note-tsla", "shadow-stats", "t-shadow-stats",
)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


# ------------------------------------------------------------------------------- the page text

@pytest.mark.parametrize("element_id", REMOVED_IDS)
def test_a_panel_of_a_removed_strategy_was_still_on_the_page(element_id):
    assert f'id="{element_id}"' not in HTML, element_id
    assert f'$("{element_id}")' not in HTML, element_id


def test_the_page_read_a_route_of_a_removed_strategy():
    """The page reads 30 routes (29 after G1 of the removal, 42 before it; the 30th is the Tesla chart's, 7 Dec 2026, part P2), and none of the 14 removed routes."""
    reads = set(re.findall(r'get\("(/api/[a-z_/]+)', HTML))
    assert len(reads) == 30, (len(reads), sorted(reads))
    for path in REMOVED_ROUTES:
        assert path not in API_NAMESPACE, path
        tail = path[len("/api"):]
        for bucket in ("data", "paper_trading", "shadow_learning"):
            assert f"/api/{bucket}{tail}" not in reads, (bucket, path)
    assert "/api/data/strategy_status" in reads


def test_the_page_still_asked_the_removed_status_route_for_the_cycle_length():
    """`pageCycleS` and the cycle table read `cycle_seconds` from `/api/status` now; they read it from the opening-drive route."""
    assert "st&&st.cycle_seconds>0" in CODE
    assert "od.cycle_seconds" not in CODE and "dr.cycle_seconds" not in CODE
    assert "/opening_drive" not in CODE


def test_a_removed_strategy_name_stayed_in_the_page_logic():
    """No literal name of a removed strategy is in the page's code. A stranger lot is named by what the server serves. The one
    exception is the exit-reason label `macd_rsi_exit`: old trades still carry that reason, and group G9 removes it with the reason."""
    code = CODE.replace("macd_rsi_exit", "")
    for name in ("opening_drive", "macd_rsi", "signal_desk", "mean_reversion", "strategy_space"):
        assert name not in code, name


# ------------------------------------------------------------------------------- the page drawn

def test_the_cycle_length_was_read_from_the_removed_drive_route(browser):
    routes = routes_for_the_tabs()
    routes["/api/status"] = {**routes["/api/status"], "cycle_seconds": 90}
    page, errors, _ = open_page(browser, routes=routes)
    assert page.evaluate("() => pageCycleS") == 90
    page.close()
    assert not errors, errors


def _paper_block(rows: int) -> dict:
    counts = {"rows": rows, "independent_n": rows, "wins": 0, "losses": 0, "open": 0, "lots": rows, "lots_wins": 0,
              "lots_losses": rows, "lots_net": -10.0, "independent_net": -10.0, "verdict": "insufficient",
              "win_rate": None, "se": None}
    return {"ok": True, "counts": counts, "rows": [], "note": None}


def _payload(*strategies: dict) -> dict:
    return {"available": True, "floor": 30, "cycle": {"stale": False, "age_s": 5.0},
            "degraded": {"ok": True, "excluded_rows": 0, "windows": []},
            "days": [{"date": "2026-12-04", "is_today": True, "strategies": list(strategies), "refusals": {},
                      "desk": {}, "ceilings": []}],
            "sources": []}


def _draw(tmp_path, payload) -> str:
    return run_page(f"__out = allTradesHtml({js(payload)});", tmp_path=tmp_path)


def test_a_lot_not_tagged_long_term_was_drawn_as_a_normal_row(tmp_path):
    """A name other than long_term whose paper block holds a real lot is listed, with a red line (only long_term may place a paper order)."""
    html = _draw(tmp_path, _payload({"name": "long_term", "kinds": {"paper": _paper_block(1)}},
                                    {"name": "untagged", "kinds": {"paper": _paper_block(2)}}))
    assert "2 real lots not tagged long_term" in html, html
    assert "untagged" in html and "var(--bad)" in html
    assert "Only long_term may place a paper order" in html


def test_a_strategy_name_with_no_paper_lot_was_listed(tmp_path):
    """A name with only what-ifs or nothing is not listed (it is not long_term and holds no real lot)."""
    html = _draw(tmp_path, _payload({"name": "long_term", "kinds": {"paper": _paper_block(1)}},
                                    {"name": "macd_rsi", "kinds": {"paper": _paper_block(0)}}))
    assert "macd_rsi" not in html and "not tagged" not in html


def test_a_clean_day_drew_a_red_line(tmp_path):
    html = _draw(tmp_path, _payload({"name": "long_term", "kinds": {"paper": _paper_block(1)}}))
    assert "not tagged" not in html and "var(--bad)" not in html


def test_the_stranger_lot_text_reached_the_page_as_markup(tmp_path):
    evil = '<img src=x onerror="alert(1)">'
    html = _draw(tmp_path, _payload({"name": evil, "kinds": {"paper": _paper_block(1)}}))
    assert "<img" not in html and "1 real lot not tagged" in html


def test_a_shadow_block_was_drawn_for_a_stranger(tmp_path):
    """A stranger name draws its paper block only: the shadow, what-if and blocked blocks belong to the removed strategies."""
    shadow = {"ok": True, "counts": _paper_block(3)["counts"], "rows": [], "note": None}
    html = _draw(tmp_path, _payload({"name": "x", "kinds": {"paper": _paper_block(1), "shadow": shadow, "what_if": shadow,
                                                              "blocked": shadow}}))
    assert "Shadow trades" not in html and "Blocked signals" not in html and "Paper fills" in html


def test_the_strategy_box_drew_a_removed_strategy(tmp_path):
    """`/api/strategy_boxes` serves `paper.long_term` only; an older answer that still holds a `shadow` group draws none of it."""
    box = {"tier": "paper", "last_trade_at": None, "trend": None, "potential": None, "open": None,
           "closed": {"wins": [], "losses": []}, "all": {"wins": [], "losses": []},
           "summary": {"today": {"trades": 0, "wins": 0, "losses": 0}, "week": {"trades": 0, "wins": 0, "losses": 0},
                       "all_time": {"trades": 0, "wins": 0, "losses": 0}}}
    sbx = {"available": True, "asof": "2026-12-04", "paper": {"long_term": box},
           "shadow": {"opening_drive": {**box, "tier": "shadow"}, "macd_rsi": {**box, "tier": "shadow"}}}
    html = run_page(f"__out = strategyBoxesHtml({js(sbx)}) + strategySummaryTableHtml(['long_term'], {js(sbx)});", tmp_path=tmp_path)
    assert "long_term" in html
    for gone in ("opening_drive", "macd_rsi", "Changes", "drive"):
        assert gone not in html, gone


# ------------------------------------------------------------------------------- the strip

def _strip(tmp_path, st: dict, **extra) -> list[dict]:
    body = f"const D = Object.assign({{st: {js(st)}}}, {js(extra)}); __out = globalAlerts(D).map(a => [a.head, a.cls || '', !!a.big]);"
    return run_page(body, tmp_path=tmp_path)


def _tiers(mode: str = "paper", age: float = 30.0) -> dict:
    return {"live": True, "run_state": "live", "market_open": True,
            "strategy_tiers": {"tiers": {"long_term": mode}, "age_s": age, "as_of": "2026-12-04T15:00:00+00:00",
                               "since": {"long_term": "2026-12-04T14:00:00+00:00"}}}


def test_paused_by_you_was_not_said_when_long_term_was_paused(tmp_path):
    heads = [h for h, _c, _b in _strip(tmp_path, _tiers("shadow"))]
    assert "Paused by you" in heads and "Paused — cause not known" not in heads


def test_a_paper_tier_drew_a_pause(tmp_path):
    heads = [h for h, _c, _b in _strip(tmp_path, _tiers("paper"))]
    assert "Paused by you" not in heads and "LONG_TERM TIER UNKNOWN" not in heads


def test_an_unknown_tier_was_drawn_as_a_pause_or_as_fine(tmp_path):
    st = _tiers("paper", age=5000.0)                     # older than the 15 minutes the page trusts
    heads = [h for h, _c, _b in _strip(tmp_path, st)]
    assert "LONG_TERM TIER UNKNOWN" in heads and "Paused by you" not in heads


def test_a_removed_automatic_pause_item_stayed_on_the_strip():
    for head in ("PAUSE NOT APPLIED", "Failure check fired", "Automatic failure check", "Automatic pause record unreadable",
                 "Automatic switch", "Rules retired"):
        assert head not in HTML, head
    assert "shadow and replay tests continue" not in HTML
    assert "ruleLoopAlerts" not in HTML and "D.rl" not in HTML


def _bars_switch(state: str, detail: str | None) -> dict:
    return {"available": True, "rows": [{"env": "TBOT_WEBULL_BARS", "state": state, "detail": detail}], "counts": {}}


def _bars_health(status: str | None) -> list[dict]:
    return [] if status is None else [{"source": "webull_bars", "status": status, "critical": False}]


@pytest.mark.parametrize("sw,hp,words", [
    (_bars_switch("OFF", None), _bars_health(None), "are off"),
    (_bars_switch("ON", "shadow: records and measures, decides nothing"), _bars_health(None), "shadow mode"),
    (_bars_switch("ON", "on: decides on Webull's bars"), _bars_health("dead"), "are dead"),
    (_bars_switch("ON", "on: decides on Webull's bars"), _bars_health(None), "have no health row"),
    (_bars_switch("UNKNOWN", None), _bars_health("healthy"), "mode unknown"),
])
def test_a_dead_bar_feed_was_not_on_the_strip(tmp_path, sw, hp, words):
    """long_term buys nothing and writes no note when it cannot read a direction: the strip and the Why line say so, while the session is open."""
    st = _tiers("paper")
    body = (f"const D = {{st: {js(st)}, sw: {js(sw)}, hp: {js(hp)}, bl: {js({'market_open': True, 'long_term_gate': {'available': False}})}}};"
            "__out = [globalAlerts(D).filter(a => a.head === 'WEBULL BARS').map(a => a.text), SEC_LINE.why(D)[0]];")
    strip, why = run_page(body, tmp_path=tmp_path)
    assert len(strip) == 1 and "long_term cannot read a direction: Webull bars" in strip[0] and words in strip[0], strip
    assert "long_term cannot read a direction: Webull bars" in why and words in why, why


def test_a_healthy_bar_feed_drew_a_warning(tmp_path):
    st = _tiers("paper")
    sw = _bars_switch("ON", "on: decides on Webull's bars")
    body = (f"const D = {{st: {js(st)}, sw: {js(sw)}, hp: {js(_bars_health('healthy'))}, bl: {js({'market_open': True, 'long_term_gate': {'available': False}})}}};"
            "__out = [globalAlerts(D).filter(a => a.head === 'WEBULL BARS').length, SEC_LINE.why(D)[0]];")
    count, why = run_page(body, tmp_path=tmp_path)
    assert count == 0 and "Webull bars" not in why


def test_the_bar_warning_was_drawn_while_the_market_was_closed(tmp_path):
    st = {**_tiers("paper"), "market_open": False}
    sw = _bars_switch("OFF", None)
    body = f"const D = {{st: {js(st)}, sw: {js(sw)}, hp: []}}; __out = globalAlerts(D).filter(a => a.head === 'WEBULL BARS').length;"
    assert run_page(body, tmp_path=tmp_path) == 0


def test_the_bar_warning_was_drawn_from_an_unreadable_switch_read_as_fine(tmp_path):
    """When the switches did not answer the mode is unknown, and unknown is said."""
    st = _tiers("paper")
    body = (f"const D = {{st: {js(st)}, sw: null, hp: {js(_bars_health('healthy'))}}};"
            "__out = globalAlerts(D).filter(a => a.head === 'WEBULL BARS').map(a => a.text);")
    (text,) = run_page(body, tmp_path=tmp_path)
    assert "mode unknown" in text


# ------------------------------------------------------------------------------- the section lines

def test_the_learning_line_counted_a_removed_strategys_path(tmp_path):
    lr = {"path_performance": {"opening_drive": {"verdict": "unproven"}, "macd_rsi": {"verdict": "insufficient"}}, "readiness": {"ready": True}}
    body = f"__out = [SEC_LINE.learning({{lr: {js(lr)}}})[0], SEC_LINE.learning({{lr: {js({'path_performance': {'long_term': {'verdict': 'unproven'}}})}}})[0]];"
    none, one = run_page(body, tmp_path=tmp_path)
    assert none == "no long_term path graded yet", none
    assert "long_term path: past the sample floor" in one and "readiness" not in one


def test_the_strategies_line_listed_a_removed_strategy(tmp_path):
    st = _tiers("paper")
    st["strategy_tiers"]["tiers"].update({"opening_drive": "shadow", "macd_rsi": "shadow"})
    line = run_page(f"__out = SEC_LINE.strategies({{st: {js(st)}}})[0];", tmp_path=tmp_path)
    assert line == "long_term: paper orders", line


def test_the_blockers_panel_drew_the_news_funnel(tmp_path):
    bl = {"market_open": True, "factors": [{"name": "news", "value": 0.4}], "binding_factor": "news", "verdict": "x",
          "current_best": 0.3, "threshold": 0.75, "long_term_gate": {"available": False, "note": "no log"},
          "chain_attempts": ["webull_chain: ok"]}
    html = run_page(f"renderBlockers({js(bl)}); __out = __els['blockers'].innerHTML;", tmp_path=tmp_path)
    assert "Binding now" not in html and "Shadow path" not in html and "Best contract" not in html
    assert "Why long_term did not buy" in html and "webull_chain: ok" in html


# ------------------------------------------------------------------------------- 7 Dec 2026 (G1 fix round, F6): the surviving mutant M16
HOSTILE = "<img src=x onerror=alert(1)>"


def test_a_hostile_bar_feed_status_reached_the_why_line_as_markup(tmp_path):
    """The bar-feed words of the Why line come from the health row's own ``status`` string. A status with a tag in it must be drawn as text (mutant M16:
    ``esc(bw)`` taken out of ``SEC_LINE.why`` passed every older test, because the words were fixed strings)."""
    sw = _bars_switch("ON", "on: decides on Webull's bars")
    body = (f"const D = {{st: {js(_tiers('paper'))}, sw: {js(sw)}, hp: {js(_bars_health(HOSTILE))}, "
            f"bl: {js({'market_open': True, 'long_term_gate': {'available': False}})}}};"
            "__out = SEC_LINE.why(D)[0];")
    why = run_page(body, tmp_path=tmp_path)
    assert "<img" not in why and "&lt;img" in why and "onerror" in why, why


def test_a_hostile_bar_feed_status_reached_the_strip_as_markup(tmp_path):
    sw = _bars_switch("ON", "on: decides on Webull's bars")
    body = (f"const D = {{st: {js(_tiers('paper'))}, sw: {js(sw)}, hp: {js(_bars_health(HOSTILE))}}};"
            "renderGlobalStrip(D); __out = __els['gstrip'].innerHTML;")
    html = run_page(body, tmp_path=tmp_path)
    assert "<img" not in html and "&lt;img" in html, html


def test_the_browser_check_listed_a_panel_the_page_no_longer_has():
    """``scripts/verify_ui.py`` asserts, for every row of PANELS and HOME_AND_GRAPHS, that an element with that id is drawn non-blank. A row whose id
    the page lost (the Strategy lab, ``lab``, after G1) fails the coordinator's browser check on a missing element, with nothing in the repository
    saying why. Every id of those two lists is an element of the page (page -> PANELS is guarded by ``tests/test_a_dashboard_panel_was_added_...``)."""
    import ast
    from pathlib import Path

    tree = ast.parse((Path(__file__).resolve().parents[1] / "scripts" / "verify_ui.py").read_text(encoding="utf-8"))
    ids = [eid for node in tree.body if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("PANELS", "HOME_AND_GRAPHS")
           for _label, eid, _empty in ast.literal_eval(node.value)]
    assert len(ids) > 40, ids
    missing = [eid for eid in ids if f'id="{eid}"' not in HTML]
    assert not missing, f"verify_ui.py checks panels the page does not have: {missing}"
