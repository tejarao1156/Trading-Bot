"""Dashboard layout C, group 1 (26 Nov 2026), step 4b: one line under each section title.

With every section closed on a first visit, a closed section would hide its state behind a plain title. CLAUDE.md section 7 says
stale data is always visibly stale, and a closed section that says nothing cannot be. So each title carries one line of what its panels
say now, built from the reads of the repaint and never copied from a panel's tag (a tag is written for its own panel: the shadow
path's "14% of 40% needed" reads wrong out of it). No dollar figure (the money line is the one place a P&L total is drawn on the first
screen, with its n and SE). Unknown is said, never drawn as zero. Grey, amber for a reading that is missing, unreadable or stale, red only
where the panel would stop trading, never green.

The node tests run the SERVED script (``tests/page_harness.py``) against canned reads; the browser tests use the repository's fixture.
Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

sync_api = pytest.importorskip("playwright.sync_api")

HTML = INDEX.read_text(encoding="utf-8")
KEYS = ("chart", "trades", "strategies", "why", "money", "learning", "health", "market", "switches", "logs")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


GOOD = {
    "pl": {"today": {"trades": 3}, "week": {"trades": 10}},
    "pos": [{}, {}],
    "st": {"level": "L4", "strategy_tiers": {"tiers": {"long_term": "paper", "macd_rsi": "shadow", "opening_drive": "shadow"}, "age_s": 5}},
    "bl": {"market_open": True, "long_term_gate": {"available": True, "rules": [
        {"rule_code": "R14", "plain": "buying power", "today": 4,
         "newest": {"as_of": "2026-11-25T15:28:00-05:00", "names_long_term": False}},
        {"rule_code": "R6", "plain": "the cost gate", "today": 2, "newest": None}]}},
    "dd": {"available": True, "drawdown_fraction": 0.31, "halt_fraction": 0.8, "breached": False, "paper_halts_off": False},
    "mc": {"available": True, "bar": 0.7, "all": {"n_days": 3, "floor_days": 30, "p": 0.31, "status": "insufficient"}},
    "lr": {"readiness": {"ready": False}, "path_performance": {"long_term": {"verdict": "insufficient", "needs": 5},
                                                              "opening_drive": {"verdict": "unproven", "needs": None}}},
    "hp": [{"status": "healthy"}, {"status": "degraded"}, {"status": "unknown"}],
    "mk": {"available": True, "snapshot_ts": "2026-11-26T15:46:41-05:00", "age_at_least_s": 6, "age_is_measured": True, "stale": False},
    "sw": {"rows": [], "counts": {"ON": 58, "OFF": 14, "UNKNOWN": 0}},
    "rf": {"available": True, "today": {"total": 0}},
    "cy": [{"at": "2026-11-26T15:59:28-05:00"}],
    # Fix round 1 (S5c): the health line reads the resilience rows; a normal reading adds no words.
    "rs": {"running": True, "stalled": False, "settings": {"source": "postgres", "needs_restart": False},
           "host_clock": {"state": "ok"}, "mirror": {"enabled": True, "connected": True}},
}


def _lines(tmp_path, d: dict) -> dict:
    return run_page(f"""
const D={js(d)};
__out=Object.fromEntries(Object.keys(SEC_LINE).map(k=>{{ try{{ return [k, SEC_LINE[k](D)]; }}catch(e){{ return [k, ["THREW "+e, "x"]]; }} }}));
""", tmp_path=tmp_path)


def test_a_closed_section_said_nothing_of_what_it_holds(browser):
    """After one repaint on the fixture each of the ten section titles carries a line (the Tesla chart's since 7 Dec 2026), and the page knows no eleventh."""
    page, errors, _ = open_page(browser)
    sums = page.evaluate("() => [...document.querySelectorAll('summary .ss')].map(s => [s.id, s.textContent.trim()])")
    assert sorted(i for i, _t in sums) == sorted(f"sum-{k}" for k in KEYS), sums
    assert not [i for i, t in sums if not t], f"a section line is empty: {[i for i, t in sums if not t]}"
    page.close()
    assert not errors, errors


def test_a_section_line_copied_a_panel_tag(tmp_path):
    """The Why line is built from the refusals of the rules a long_term buy faces, not from the shadow path's news score ("14% of 40%
    needed") or any panel's tag."""
    out = _lines(tmp_path, GOOD)
    text, cls = out["why"]
    assert text.startswith("newest refusal: R14 buying power") and "% of" not in text and "needed" not in text, text
    assert "· 6 today by the rules listed inside" in text, text
    assert cls == "", cls
    src = HTML[HTML.index("SEC_LINE.why="):HTML.index("SEC_LINE.money=")]
    assert "long_term_gate" in src and "t-" not in src and "news" not in src.lower().replace("names no strategy", "")


def test_the_why_line_gave_an_older_days_refusal_a_time_with_no_date(tmp_path):
    """On 26 Nov every newest refusal was of 25 Nov: a clock time alone reads as today's. The line carries the date."""
    text = _lines(tmp_path, GOOD)["why"][0]
    assert "11-25 15:28 ET" in text, text


def test_a_refusal_that_names_no_strategy_was_called_long_terms(tmp_path):
    """A refusal that names no strategy is said so; one that names long_term is not told apart as someone else's."""
    names_none = _lines(tmp_path, GOOD)["why"][0]
    assert "(names no strategy)" in names_none, names_none
    d = {**GOOD, "bl": {**GOOD["bl"], "long_term_gate": {"available": True, "rules": [
        {"rule_code": "R21", "plain": "the capital envelope", "today": 1,
         "newest": {"as_of": "2026-11-26T10:00:00-05:00", "names_long_term": True}}]}}}
    assert "(names no strategy)" not in _lines(tmp_path, d)["why"][0]


def test_the_market_closed_line_claimed_a_reason(tmp_path):
    out = _lines(tmp_path, {**GOOD, "bl": {"market_open": False}})
    assert out["why"] == ["market closed: nothing opens", ""], out["why"]


def test_a_section_line_drew_a_dollar_figure(browser, tmp_path):
    """No line holds a dollar figure: on the fixture, on canned good reads, and with every read missing."""
    page, errors, _ = open_page(browser)
    sums = page.evaluate("() => [...document.querySelectorAll('summary .ss')].map(s => s.textContent)")
    assert not [t for t in sums if "$" in t], sums
    page.close()
    assert not errors, errors
    for d in (GOOD, {}):
        out = _lines(tmp_path, d)
        assert not [k for k, (t, _c) in out.items() if "$" in t], out


def test_an_unknown_reading_was_drawn_as_zero_in_a_section_line(tmp_path):
    """With every read missing each line says "no reading", "unknown" or "not served": none shows a digit, so none can be mistaken for
    a count of nothing."""
    out = _lines(tmp_path, {})
    assert sorted(out) == sorted(KEYS), sorted(out)
    for key, (text, cls) in out.items():
        assert not re.search(r"\d", text), f"{key}: {text!r} shows a digit with nothing read"
        assert re.search(r"no reading|unknown|not served|did not answer", text), f"{key}: {text!r} does not say it read nothing"
        assert cls == "warn", f"{key}: a missing read is amber, not {cls!r}"


def test_a_path_past_its_floor_was_counted_as_under_it(tmp_path):
    """A path past the sample floor is served with `needs` null and a verdict that is not "insufficient" (31 windows,
    "unproven"); counting by `needs` called it under the floor. Counted by the verdict. 5 Dec 2026 (removal, group G1): the line
    is about the one path left, long_term."""
    under = _lines(tmp_path, GOOD)["learning"][0]
    assert under == "long_term path: under the sample floor", under
    past = {**GOOD, "lr": {**GOOD["lr"], "path_performance": {"long_term": {"verdict": "unproven", "needs": None}}}}
    assert _lines(tmp_path, past)["learning"][0] == "long_term path: past the sample floor"
    none = {**GOOD, "lr": {**GOOD["lr"], "path_performance": {}}}
    assert _lines(tmp_path, none)["learning"][0] == "no long_term path graded yet"


def test_a_stale_tier_was_drawn_as_current_in_the_strategies_line(tmp_path):
    """A tier not re-read for more than 15 minutes is unknown, not the word it last had."""
    fresh = _lines(tmp_path, GOOD)["strategies"]
    assert fresh == ["long_term: paper orders", ""], fresh
    stale = {**GOOD, "st": {**GOOD["st"], "strategy_tiers": {**GOOD["st"]["strategy_tiers"], "age_s": 1000}}}
    text, cls = _lines(tmp_path, stale)["strategies"]
    assert "unknown" in text and cls == "warn" and "paper orders" not in text, (text, cls)
    paused = {**GOOD, "st": {**GOOD["st"], "strategy_tiers": {**GOOD["st"]["strategy_tiers"], "tiers": {"long_term": "shadow"}}}}
    text, cls = _lines(tmp_path, paused)["strategies"]
    assert text == "long_term: paused (record only)" and cls == "warn", (text, cls)


def test_a_stale_chain_was_drawn_grey_in_the_market_line(tmp_path):
    """A chain the server marks stale is amber and says so; a current one is grey."""
    ok_text, ok_cls = _lines(tmp_path, GOOD)["market"]
    assert ok_cls == "" and "STALE" not in ok_text and "6 s old" in ok_text, (ok_text, ok_cls)
    text, cls = _lines(tmp_path, {**GOOD, "mk": {**GOOD["mk"], "stale": True}})["market"]
    assert cls == "warn" and "STALE" in text, (text, cls)


def test_the_health_line_said_all_healthy_beside_a_dead_critical_source(tmp_path):
    """Red only where the panel itself would stop trading: a critical source that is dead."""
    out = _lines(tmp_path, {**GOOD, "hp": [{"status": "healthy"}, {"status": "dead", "critical": True}]})
    assert out["health"][1] == "bad" and "1 dead" in out["health"][0], out["health"]
    quiet = _lines(tmp_path, {**GOOD, "hp": [{"status": "healthy"}, {"status": "healthy"}]})["health"]
    assert quiet == ["capability L4 · 2 sources: all healthy", ""], quiet


def test_a_breached_halt_was_drawn_grey(tmp_path):
    """A breached drawdown halt with the halts on is red and named; with the halts off on paper it is said, in grey."""
    on = _lines(tmp_path, {**GOOD, "dd": {**GOOD["dd"], "breached": True}})["money"]
    assert on[1] == "bad" and "DRAWDOWN HALT" in on[0], on
    off = _lines(tmp_path, {**GOOD, "dd": {**GOOD["dd"], "breached": True, "paper_halts_off": True}})["money"]
    assert "loss halts off on paper" in off[0] and off[1] == "", off


def test_a_section_line_and_its_panel_disagreed(browser):
    """The switch counts equal the Switches tag's; the refusals today equal the Refusals tag's; the trade counts equal the counts the
    money line draws. A line that reads another field than its panel is a second answer to one question."""
    page, errors, _ = open_page(browser)
    page.evaluate("async () => { await refresh(); }")
    got = page.evaluate("""() => ({sw: document.getElementById('sum-switches').textContent, swTag: document.getElementById('t-switches').textContent,
        logs: document.getElementById('sum-logs').textContent, refTag: document.getElementById('t-refusals').textContent,
        trades: document.getElementById('sum-trades').textContent, money: document.getElementById('home-today').innerText})""")
    assert got["sw"] == got["swTag"], got
    n = re.match(r"([\d,]+) today", got["refTag"])
    assert n and got["logs"].startswith(f"{n.group(1)} refusals today"), got
    today = re.search(r"TODAY[^\n]*\n[^\n]*\n(\d+) trades", got["money"]) or re.search(r"(\d+) trades", got["money"])
    assert today and got["trades"].startswith(f"today {today.group(1)} closed"), got
    page.close()
    assert not errors, errors


def test_a_section_line_kept_old_figures_when_the_status_read_failed(browser):
    """`paint()` returns early when /api/status did not answer. The lines are drawn first, so each says what this repaint could read:
    the Health line after a failed status read says "capability unknown", not the level of the last good repaint."""
    routes = routes_for_the_tabs()
    page, _errors, _ = open_page(browser, routes=routes)
    assert "capability L4" in page.evaluate("() => document.getElementById('sum-health').textContent")
    page.unroute("**/api/**")
    page.route("**/api/**", lambda route: route.fulfill(status=404, content_type="application/json", body="null"))
    page.evaluate("async () => { await refresh(); }")
    after = page.evaluate("() => document.getElementById('sum-health').textContent")
    assert "capability unknown" in after and "capability L4" not in after, after
    assert "no reading" in page.evaluate("() => document.getElementById('sum-trades').textContent")
    page.close()


def test_one_section_line_that_threw_blanked_the_others(tmp_path):
    """Each line is drawn by its own `draw()`: one that throws says so and the eight others draw."""
    out = run_page(f"""
const D={js(GOOD)};
SEC_LINE.money=()=>{{ throw new Error("planted"); }};
try{{ paint(D); }}catch(e){{ /* the rest of paint needs a DOM this fake one is not */ }}
__out=Object.fromEntries(Object.keys(SEC_LINE).map(k=>[k, __els["sum-"+k].innerHTML]));
""", tmp_path=tmp_path)
    assert "failed to draw" in out["money"], out["money"]
    assert all(out[k] for k in KEYS if k != "money"), {k: v for k, v in out.items() if not v}


def test_a_section_line_was_drawn_green(browser):
    """Grey, amber and red only: a line has no `good` or `live` class, in the page and on the fixture."""
    css = HTML[HTML.index(".ss{color"):HTML.index(".ss{color") + 200]
    assert ".ss.warn" in css and ".ss.bad" in css and ".ss.good" not in HTML and ".ss.live" not in HTML
    # The colours too: grey is the dim colour, amber the warn colour and red the bad colour, and no rule of a line uses the money green.
    rules = re.findall(r"(\.ss(?:\.[a-z]+)?)\{color:var\(--([a-z]+)\)", HTML[HTML.index(".ss{color"):HTML.index(".ss{color") + 200])
    assert rules == [(".ss", "dim"), (".ss.warn", "warn"), (".ss.bad", "bad")], rules
    page, errors, _ = open_page(browser)
    classes = page.evaluate("() => [...document.querySelectorAll('summary .ss')].map(s => s.className)")
    assert all(c in ("ss", "ss warn", "ss bad") for c in classes), classes
    page.close()
    assert not errors, errors


def test_a_section_line_named_a_local_src():
    """The security-header scan reads `src=` anywhere in the page script as a fetch the policy withholds. No local of the lines is
    named `src`."""
    block = HTML[HTML.index("const SEC_LINE={}"):HTML.index("function paint(D){")]
    assert not re.search(r"\bsrc\b", block), "a local named src in the section lines"


def test_the_section_lines_were_drawn_after_the_status_read_could_stop_them():
    """The ten lines are the first draws of `paint()`, before the early return of a failed status read."""
    paint = HTML[HTML.index("function paint(D){"):]
    first = paint.index('draw("sum-trades"')
    assert first < paint.index("if(!st){"), "the section lines are drawn after the status early return"
    for k in KEYS:
        assert f'draw("sum-{k}",()=>drawSecLine("{k}",D));' in paint[:paint.index("if(!st){")], k
    assert Path(__file__).exists()
