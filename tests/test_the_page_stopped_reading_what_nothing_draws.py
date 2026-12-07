"""Dashboard layout C, group 1 (26 Nov 2026), step 8: the page stops the eight reads no panel draws.

His answer 9, Thu 26 Nov 2026, 13:40:02 ET: "9. Stop the 8 unused data reads: yes". Eight routes were read at every poll and drawn nowhere
(`contracts`, `regime`, `forecast`, `watchlist`, `precedent`, `cost_alternatives`, `event_study`, `research_daily`: about 82 KB and 0.11 s
at each poll on the live dashboard, measured by the notes). Their renderers have no caller. The page is changed and nothing else: the
routes stay served (two have readers outside the page, and every one has API tests), so no restart is needed.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tbot.web.api_namespace import API_NAMESPACE, namespaced_path
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page

sync_api = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parents[1]
HTML = INDEX.read_text(encoding="utf-8")
# G1 of the removal of 5 Dec 2026: `/api/cost_alternatives` is gone (route and namespaced entry), so the eight are seven. The name EIGHT is kept.
EIGHT = ("/api/contracts", "/api/regime", "/api/forecast", "/api/watchlist", "/api/precedent",
         "/api/event_study", "/api/research_daily")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def test_the_page_read_a_route_no_panel_draws(browser):
    """One refresh asks 30 routes (29 after G1 of the removal of 5 Dec 2026, plus the Tesla chart's `/api/paper_trading/tsla_chart` of 7 Dec 2026; 42 before G1), and none of the seven. Every request is a GET."""
    page, errors, requests = open_page(browser)
    page.evaluate("async () => { await refresh(); }")
    asked = [u.split("/api/", 1)[1].split("?")[0] for m, u in requests if "/api/" in u]
    namespaced = {namespaced_path(p).split("/api/", 1)[1] for p in EIGHT}
    names = {p.split("/api/", 1)[1] for p in EIGHT}
    assert not (set(asked) & (namespaced | names)), f"the page still reads {sorted(set(asked) & (namespaced | names))}"
    assert {m for m, _u in requests} == {"GET"}
    page.close()
    assert not errors, errors
    for path in EIGHT:
        assert f'get("{namespaced_path(path)}' not in HTML, f"the page still fetches {path}"


def test_the_page_made_fifty_reads_when_eight_were_unused():
    """The page's read count is 30 since the Tesla chart (7 Dec 2026, part P2: one read, `/api/paper_trading/tsla_chart`, each poll while its section is open and once
    a minute while it is closed); it was 29 since G1 of the removal of 5 Dec 2026: the 42 of before, less the 13 reads of the removed routes
    (`/api/opening_drive`, `macd_rsi`, `watch_macd_rsi`, `lab`, `drive_earn_back`, `shadow_auto_promotions`, `shadow_pnl`, `shadow`,
    `signals`, `rule_loop`, `exit_arms`, `parameter_proposals` and `premarket`; `/api/cost_alternatives` was already stopped)."""
    reads = set(re.findall(r'get\("(/api/[a-z_/]+)', HTML))
    assert len(reads) == 30, (len(reads), sorted(reads))
    assert "/api/paper_trading/tsla_chart" in reads, "the chart's one read"
    for path in EIGHT:
        assert namespaced_path(path) not in reads


def test_a_stopped_read_removed_a_route_other_readers_need():
    """The routes stay served, at their old and namespaced paths, because a script reads two and every one has API tests: stopping the
    page's read is a page change only."""
    for path in EIGHT:
        assert path in API_NAMESPACE, f"{path} is no longer a route the API serves"
    assert "/api/cost_alternatives" not in API_NAMESPACE
    compare = (ROOT / "scripts" / "compare_webull_chain.py").read_text(encoding="utf-8")
    assert "/api/contracts" in compare, "the script that reads /api/contracts no longer names it"
    validator = (ROOT / "scripts" / "validate_requirements.py").read_text(encoding="utf-8")
    assert "renderWatchlist" in validator and "function renderWatchlist(" in HTML, \
        "the validator reads the text of renderWatchlist and the page no longer holds it"


def test_a_renderer_with_no_read_was_called_by_the_page():
    """The eight renderers stay defined (the validator reads one, nine tests call them directly) but nothing on the page calls them:
    no draw, no read."""
    for name in ("renderEventStudy", "renderForecast", "renderWatchlist", "renderPrecedent", "renderResearchDaily",
                 "renderBars"):
        assert f"function {name}(" in HTML, f"{name} was deleted: the notes keep it"
        assert not re.search(rf"(?<!function )\b{name}\(", HTML), f"{name} has a caller: the page draws a route it no longer reads"


def test_the_refresh_destructured_a_name_it_never_reads():
    """`D` and `paint()` lose the eight names with the reads: none of `ct`, `rg`, `wl`, `pr`, `fc`, `ca`, `evs` is read by the page."""
    refresh = HTML[HTML.index("async function refresh(){"):HTML.index("function paint(D){")]
    for name in ("ct", "rg", "wl", "pr", "fc", "ca", "evs"):
        assert not re.search(rf"[\[,]{name}[,\]]", refresh), f"`{name}` is still read by refresh()"
    assert "D.rd" not in HTML and "rdRead" not in HTML
