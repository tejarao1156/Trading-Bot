"""Dashboard step 2 (26 Nov 2026): what the reader opens stays open (B3 and B3b of
``docs/audit/research/ui-step2-keep-open-2026-11-26.md``, local only).

Each repaint rebuilds a panel's HTML (``innerHTML``), so a row of "Every trade" the reader opened "for why",
a fold the script built (the "trades" fold of a Strategy lab book, the "why . params" fold of a strategy box)
and a list the reader had scrolled inside a panel all went back to closed and to the top at the next refresh,
five seconds after the click. Fixed markup (the "Full detail" fold) was not rebuilt and kept its state.

The fix is one helper, ``keepOpen(id, rebuild)``: before a panel is rebuilt the page READS which keyed rows and
folds are open (``data-keep``) and how far each keyed list is scrolled (``data-keep-scroll``), and after the
rebuild it opens them again. Nothing is watched: no listener, no new handler, no request. The key is the TRADE,
never its place in the list: the list is newest first, so a key by place opens the wrong trade as soon as a new
trade closes. Memory only: a reload starts closed.

The real-browser tests serve the page from disk into Chromium (as ``tests/test_the_tabbed_page_in_a_real_browser.py``
does), answer every ``/api/*`` request from synthetic routes shaped like the live answers, and measure at two widths:
1440 x 900 and 390 x 844. They skip only when Chromium cannot launch. A row or a fold is opened with
``element.click()`` or ``.open = true`` inside the page, never with Playwright's ``page.click``. Every refresh is the
page's own ``tick()``. Each test is named after the mistake.
"""
from __future__ import annotations

import copy
import re

import pytest

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs
from tests.ui2b_support import switch_row
from tests.ui7_support import now_et

sync_api = pytest.importorskip("playwright.sync_api")

SIZES = [(1440, 900), (390, 844)]
HTML = INDEX.read_text(encoding="utf-8")
EMPTY_WINDOW = {"wins": 0, "losses": 0, "win_change_pct": None, "loss_change_pct": None}
EMPTY_TREND = {k: dict(EMPTY_WINDOW) for k in ("day", "week", "two_weeks", "four_weeks")}


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


# ----------------------------------------------------------------------------- synthetic answers
def occ(strike: int, right: str = "C") -> str:
    return f"TSLA261218{right}{strike * 1000:08d}"


def entry(strike: int, pnl: float, *, closed: str | None = "11:10", opened: str = "10:00",
          why: str | None = "the drive fired") -> dict:
    """A trade of a strategy box or a Strategy lab book, as `/api/strategy_boxes` serves it."""
    row = {"occ_symbol": occ(strike), "opened_at": S._iso(S.TODAY, opened),
           "closed_at": S._iso(S.TODAY, closed) if closed else None, "pnl_dollars": pnl,
           "features": {"od_why": f"{why} {strike}", "od_move": 0.0031} if why else None}
    return row


def entries(first: int, n: int, sign: float) -> list[dict]:
    return [entry(first + i, sign * (5 + i), closed=f"11:{(i % 50) + 5:02d}") for i in range(n)]


def a_box(tier: str, first: int, *, n_each: int = 25, n_open: int = 3) -> dict:
    wins, losses = entries(first, n_each, 1.0), entries(first + 200, n_each, -1.0)
    return {"potential": None, "open": [entry(first + 400 + i, 0.0, closed=None) for i in range(n_open)],
            "closed": {"wins": wins[:10], "losses": losses[:10]}, "all": {"wins": wins, "losses": losses},
            "last_trade_at": S._iso(S.TODAY, "11:30"), "tier": tier, "trend": copy.deepcopy(EMPTY_TREND)}


BOOKS = ("B0", "B0_inv", "B1", "B2")


def lab_books_payload() -> dict:
    """Two books that traded the SAME contracts at the SAME times (a book and its inverted twin) and two others."""
    out = {}
    for k, name in enumerate(BOOKS):
        base = 500 if name in ("B0", "B0_inv") else 520 + 10 * k
        out[name] = {"all": {"wins": entries(base, 3, 1.0), "losses": entries(base + 50, 3, -1.0)},
                     "last_trade_at": S._iso(S.TODAY, "11:30"), "trend": copy.deepcopy(EMPTY_TREND)}
    return out


def trades_with_order_ids(first_strike: int, n: int) -> list[dict]:
    """Newest first, each with the order ids the server serves; the strike tells the trades apart."""
    rows = []
    for i in range(n):
        strike = first_strike - i
        row = S.trade(S.TODAY, "10:00", f"11:{(n - i) % 60:02d}", net=(-1) ** strike * (3.0 + strike % 17),
                      occ=occ(strike, "P"))
        row.update(entry_order_id=f"E{strike}", exit_order_id=f"X{strike}", lot_no=1)
        rows.append(row)
    return rows


def step2_routes() -> dict:
    r = routes_for_the_tabs()
    r["/api/trades"] = S.trades_payload(trades_with_order_ids(340, 40))
    boxes = copy.deepcopy(r["/api/strategy_boxes"])
    # The first box of each tab has a long list of open lots, so that it scrolls; every panel keeps well under
    # OPEN_KEEP_MAX (200) folds, which the page keeps for one panel.
    boxes["paper"] = {"long_term": a_box("paper", 300, n_open=20)}
    boxes["shadow"] = {"opening_drive": a_box("shadow", 320), "macd_rsi": a_box("shadow", 340, n_open=20),
                       "signal_desk": a_box("shadow", 360)}
    boxes["lab_books"] = lab_books_payload()
    r["/api/strategy_boxes"] = boxes
    lab = copy.deepcopy(r["/api/lab"])
    template = lab["books"][0]
    lab["books"] = [{**template, "book": name, "trades": 6, "name": name, "ready": False} for name in BOOKS]
    r["/api/lab"] = lab
    r["/api/parameter_proposals"] = {
        **r["/api/parameter_proposals"],
        "proposals": [{"strategy": s, "key": f"{s}_key_{i}", "status": "insufficient", "reason": "too few",
                       "proposed_at": S._iso(S.TODAY, "12:00")}
                      for s in ("long_term", "opening_drive", "macd_rsi") for i in range(14)]}
    r["/api/shadow_auto_promotions"] = {"available": True, "promotions": [
        {"applied_at": S._iso(S.TODAY, "12:30"), "strategy": "macd_rsi", "key": f"macd_rsi_dial_{i}",
         "old_value": 1, "new_value": 2, "independent_n": 6} for i in range(30)]}
    learning = copy.deepcopy(r["/api/learning"])
    learning["path_performance"] = {f"path_{i}": {"n": 12 + i, "wins": 4, "lots": 14 + i} for i in range(14)}
    r["/api/learning"] = learning
    spnl = copy.deepcopy(r["/api/shadow_pnl"])
    spnl["strategy_groups"] = {**spnl["strategy_groups"], **{f"extra_{i}": [f"extra_{i}"] for i in range(10)}}
    r["/api/shadow_pnl"] = spnl
    rows = [switch_row(f"setting_{i}", "ON" if i % 2 else "OFF", group="g1") for i in range(60)]
    sw = copy.deepcopy(r["/api/switches"])
    sw.update(rows=rows, counts={"ON": 30, "OFF": 30, "UNKNOWN": 0},
              groups=[{"id": "g1", "title": "Shared switches", "counts": {"ON": 30, "OFF": 30, "UNKNOWN": 0},
                       "rule": "a rule"}],
              modes=[{"name": f"mode_{i}", "env": f"TBOT_MODE_{i}", "state": "shadow", "source": "default",
                      "what": "what it does " * 4, "legal": ["off", "shadow", "act"], "default": "shadow",
                      "rollback": f"TBOT_MODE_{i}=off", "change_lines": []} for i in range(40)],
              computed_at=now_et(seconds=2))
    r["/api/switches"] = sw
    return r


# ----------------------------------------------------------------------------- page helpers
def refresh_now(page) -> None:
    """One refresh of the page's own (`tick()`), started after this call and finished when it returns."""
    started = page.evaluate("() => Date.now()")
    page.evaluate("() => { if (!refreshing) void tick(); }")
    page.wait_for_function("(t) => refreshStarted >= t && refreshing === false", arg=started, timeout=35_000)
    page.wait_for_timeout(120)


def open_the_page(browser, width, height, tab, routes=None):
    """The page with every section open. ``tab`` is the old tab the test is about (the panels it names now sit in sections: Paper's
    and Shadow's panels are both on the one page); it no longer opens anything."""
    routes = routes if routes is not None else step2_routes()
    page, errors, requests = open_page(browser, width, height, routes=routes, tab=None)
    page.evaluate("() => document.querySelectorAll('details.sec').forEach(d => { d.open = true; })")
    refresh_now(page)
    return page, errors, requests, routes


def leave_and_return(page) -> None:
    """What a trip to another tab was: the reader's place is left and come back to. Every section is closed, the page is repainted
    twice with them closed, and they are opened again."""
    page.evaluate("() => document.querySelectorAll('details.sec').forEach(d => { d.open = false; })")
    page.wait_for_timeout(200)
    refresh_now(page)
    refresh_now(page)
    page.evaluate("() => document.querySelectorAll('details.sec').forEach(d => { d.open = true; })")
    page.wait_for_timeout(300)


def trade_row(page, strike: int):
    """The index (`data-i`) of the row of the trade struck at ``strike`` (a put), or None."""
    return page.evaluate(
        """(o) => { const l = occLabel(o);
            const r = [...document.querySelectorAll('#trades tr.trade')].find(r => r.cells[0].textContent.includes(l));
            return r ? Number(r.dataset.i) : null; }""", occ(strike, "P"))


def click_row(page, i: int) -> None:
    page.evaluate("(i) => document.querySelector(`#trades tr.trade[data-i='${i}']`).click()", i)
    page.wait_for_timeout(80)


def why_open(page, i: int | None) -> bool:
    if i is None:
        return False
    return page.evaluate("(i) => { const p = document.getElementById('why-' + i); return !!p && p.hidden === false; }", i)


def open_trades(page) -> list[int]:
    """The strikes of the trades whose 'for why' row is open, by the trade each row holds."""
    return page.evaluate(
        """() => [...document.querySelectorAll('#trades tr.trade')]
            .filter(r => { const p = document.getElementById('why-' + r.dataset.i); return p && p.hidden === false; })
            .map(r => Number(r.cells[0].textContent.match(/(\\d{3})/)[1]))""")


SCRIPT_FOLDS = """(scope) => [...document.querySelectorAll(scope.split(',').map(x => x.trim() + ' details').join(','))].map(d => d.open)"""
SHADOW = "#sec-strategies, #sec-learning"
"""The sections that held the Shadow tab's script-built folds (the strategy boxes, the Strategy lab, the stats): after layout C they are in two sections."""


# ----------------------------------------------------------------------------- B3: the rows of "Every trade"
@pytest.mark.parametrize("width,height", SIZES)
def test_a_row_opened_for_why_closed_itself_at_the_next_refresh(browser, width, height):
    """A row of "Every trade" opened 'for why' closed at the next refresh. After the fix it stays open; a NEW
    trade arriving at the top shifts every row down by one and the SAME trade stays open (by its trade, not by its
    place); one read that fails and the next that succeeds open it again; a row the reader closed stays closed."""
    page, errors, _, routes = open_the_page(browser, width, height, "paper")
    base = routes["/api/trades"]
    assert trade_row(page, 340) == 0 and trade_row(page, 339) == 1
    click_row(page, 0)
    click_row(page, 3)
    assert open_trades(page) == [340, 337]
    refresh_now(page)
    assert open_trades(page) == [340, 337], "a row opened for why closed itself at the next refresh"
    # A new trade closes: it is the first row now, the list is newest first.
    routes["/api/trades"] = S.trades_payload(trades_with_order_ids(341, 41))
    refresh_now(page)
    assert trade_row(page, 341) == 0 and trade_row(page, 340) == 1 and trade_row(page, 337) == 4
    assert open_trades(page) == [340, 337], \
        "a new trade at the top opened the trade now in the place of the one the reader opened"
    assert not why_open(page, 0), "the new trade at the top was opened by a key of its place"
    # One read fails ("did not answer"): the rows are gone. The next one succeeds: the same trades open again.
    del routes["/api/trades"]
    refresh_now(page)
    assert "did not answer" in page.evaluate("() => document.getElementById('trades').textContent")
    routes["/api/trades"] = S.trades_payload(trades_with_order_ids(341, 41))
    refresh_now(page)
    assert open_trades(page) == [340, 337], "a failed read forgot which rows the reader had opened"
    # The reader closes one of the two: it stays closed.
    click_row(page, trade_row(page, 340))
    refresh_now(page)
    assert open_trades(page) == [337], "a row the reader closed was opened again"
    routes["/api/trades"] = base
    page.close()
    # The one read this test made fail on purpose is logged by the browser as a 404; nothing else may be.
    assert not [e for e in errors if "404" not in e], errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_row_closed_when_a_field_outside_its_key_changed(browser, width, height):
    """The key of a row is the TRADE (its two orders, the contract, both times and the lot), not the whole row. A post-mortem lands
    after its trade has closed and a net can be restated, so the fields of an open row change between two refreshes while the trade
    stays the same. A key built from every field (verifier mutant V26) closed the row the reader had open at that refresh, and every
    other test changed only the list's order, never a field outside the key."""
    page, errors, _, routes = open_the_page(browser, width, height, "paper")
    click_row(page, 0)
    click_row(page, 3)
    assert open_trades(page) == [340, 337]
    cell = "(i) => document.querySelector(`#trades tr.trade[data-i='${i}']`).textContent"
    drawn = page.evaluate(cell, 0)
    rows = trades_with_order_ids(340, 40)
    for row in rows:                                         # the post-mortem lands, the net and the hold are restated
        row["postmortem"] = S.trade(pm="unavailable")["postmortem"]
        row["net"] = round(row["net"] + 2.5, 2)
        row["gross"] = round(row["gross"] + 2.5, 2)
        row["held_minutes"] = 99.0
    routes["/api/trades"] = S.trades_payload(rows)
    refresh_now(page)
    assert page.evaluate(cell, 0) != drawn, "the restated fields did not reach the page: the test cannot see a key built from them"
    assert open_trades(page) == [340, 337], "a row closed itself because a field outside its key changed between two refreshes"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_row_opened_on_paper_closed_while_the_reader_was_on_shadow(browser, width, height):
    """Paper is drawn on every refresh, whatever tab is shown. A row opened on Paper, a trip to Shadow and back."""
    page, errors, _, _ = open_the_page(browser, width, height, "paper")
    click_row(page, 2)
    assert open_trades(page) == [338]
    leave_and_return(page)
    refresh_now(page)
    refresh_now(page)
    leave_and_return(page)
    assert open_trades(page) == [338], "a row closed itself while Paper was behind another tab"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_reopened_row_showed_the_caret_of_a_closed_row(browser, width, height):
    """A row the page opens again after a repaint is a NEW element: its caret is drawn "+" like a closed row's. ``openTradeRow``
    sets it to "-" (the minus sign) as the click handler does. Read only ``hidden`` of the row below, a row that stayed open
    showed the caret of a closed one (review mutant X01)."""
    page, errors, _, _ = open_the_page(browser, width, height, "paper")
    caret = "(i) => document.querySelector(`#trades tr.trade[data-i='${i}'] .caret`).textContent"
    click_row(page, 0)
    after_click = page.evaluate(caret, 0)
    assert after_click == "\u2212", "the click handler does not draw the minus sign: the test reads the wrong thing"
    refresh_now(page)
    assert why_open(page, 0)
    assert page.evaluate(caret, 0) == after_click, "a row that stayed open after a repaint showed the caret of a closed row"
    assert page.evaluate(caret, 1) == "+", "a row that is closed lost its plus"
    click_row(page, 0)                                       # the reader closes it again
    assert page.evaluate(caret, 0) == "+" and not why_open(page, 0)
    page.close()
    assert not errors, errors


def test_a_reload_kept_rows_open(browser):
    """By design (rule 5 of the note): memory only. After a reload no row and no script-built fold is open."""
    page, errors, _, _ = open_the_page(browser, 1440, 900, "paper")
    click_row(page, 1)
    page.evaluate("() => document.querySelector('#strategy-boxes-paper details').open = true")
    assert open_trades(page) == [339]
    page.reload()
    page.wait_for_function("() => /ET$/.test((document.getElementById('c-updated')||{}).textContent||'')",
                           timeout=30_000)
    refresh_now(page)
    assert open_trades(page) == []
    assert page.evaluate(SCRIPT_FOLDS, "#strategy-boxes-paper") == [False] * len(
        page.evaluate(SCRIPT_FOLDS, "#strategy-boxes-paper"))
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------------------- B3: the folds the script builds
@pytest.mark.parametrize("width,height", SIZES)
def test_an_opened_section_closed_itself_at_the_next_refresh(browser, width, height):
    """Every fold the script builds on Shadow (the "trades" fold of each Strategy lab book and the "why . params"
    fold of each strategy box entry) and in the long_term box of Paper closed at the next refresh: 28 of 28 on the
    live Shadow tab. After the fix each stays open after the next refresh and after a trip to another tab and back;
    a fold the reader then closes stays closed."""
    page, errors, _, _ = open_the_page(browser, width, height, "shadow")
    page.evaluate("() => document.querySelectorAll('#sec-strategies details, #sec-learning details')"
                  ".forEach(d => { d.open = true; })")
    before_shadow = page.evaluate(SCRIPT_FOLDS, SHADOW)
    before_paper = page.evaluate(SCRIPT_FOLDS, "#strategy-boxes-paper")
    assert len(before_shadow) > 40 and all(before_shadow), "the fixture drew too few folds for this test to fail"
    assert len(before_paper) > 10 and all(before_paper)
    refresh_now(page)
    assert page.evaluate(SCRIPT_FOLDS, SHADOW) == before_shadow, \
        "a fold the reader opened on Shadow closed itself at the next refresh"
    assert page.evaluate(SCRIPT_FOLDS, "#strategy-boxes-paper") == before_paper, \
        "a fold the reader opened in the long_term box closed itself at the next refresh"
    leave_and_return(page)
    refresh_now(page)
    leave_and_return(page)
    assert page.evaluate(SCRIPT_FOLDS, SHADOW) == before_shadow, \
        "a fold the reader opened closed itself after a trip to another tab and back"
    # The reader closes five folds: they stay closed, the others stay open.
    page.evaluate("() => { [...document.querySelectorAll('#sec-strategies details, #sec-learning details')].slice(0, 5)"
                  ".forEach(d => { d.open = false; }); }")
    expected = [False] * 5 + [True] * (len(before_shadow) - 5)
    refresh_now(page)
    assert page.evaluate(SCRIPT_FOLDS, SHADOW) == expected, "a fold the reader closed was opened again"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_fold_opened_in_one_book_opened_the_same_fold_of_its_inverted_twin(browser, width, height):
    """A Strategy lab book and its inverted twin trade the same contract at the same time (62 keys are shared
    ACROSS books on the live answer). The key of a book's fold and of an entry fold holds the book id, so opening
    a fold in one book leaves the same fold of the twin, and of every other book, closed."""
    page, errors, _, _ = open_the_page(browser, width, height, "shadow")
    page.evaluate("""() => { const rows = [...document.querySelectorAll('#lab tr')];
        const row = n => rows.find(r => r.cells[0] && r.cells[0].textContent.trim().startsWith(n));
        for (const name of ['B0', 'B0_inv']) row(name).querySelector('details').open = true;
        row('B0').querySelectorAll('details')[1].open = true; }""")
    refresh_now(page)
    state = page.evaluate("""() => { const rows = [...document.querySelectorAll('#lab tr')];
        const row = n => rows.find(r => r.cells[0] && r.cells[0].textContent.trim().startsWith(n));
        return ['B0', 'B0_inv', 'B1'].map(n => [row(n).querySelector('details').open,
                                                row(n).querySelectorAll('details')[1].open]); }""")
    # Layout C, group 1 (26 Nov 2026): the Strategy lab sits inside a `<details class="sec">`, so `row.querySelector('details details')`
    # (a descendant selector is matched against the whole document) now returns the book's own fold and not its first entry fold.
    # The entry fold is the second `<details>` of the row, and the test says so.
    assert state == [[True, True], [True, False], [False, False]], \
        f"a fold opened in one book opened a fold of another: {state}"
    page.close()
    assert not errors, errors


LAB_FOLDS = """() => { const out = {}, order = [];
    for (const r of document.querySelectorAll('#lab > tr')) {
        const first = r.cells[0] && r.cells[0].firstChild; const d = r.cells[0] && r.cells[0].querySelector('details');
        if (!first || !d) continue; const name = first.textContent.trim(); order.push(name); out[name] = d.open; }
    return {order, open: out}; }"""


@pytest.mark.parametrize("width,height", SIZES)
def test_a_lab_book_fold_followed_its_row_and_not_its_book(browser, width, height):
    """The Strategy lab sorts its books by trades and then P&L (``lab.py``), so the order of the rows moves when a book trades.
    A fold keyed by the row's place (verifier mutant V14) opens the fold of ANOTHER book after such a move: no earlier test changed
    the order of the books between two refreshes. The books are served in reverse order, and then in a third order: the fold the
    reader opened stays on the same book each time."""
    routes = step2_routes()
    page, errors, _, _ = open_the_page(browser, width, height, "shadow", routes=routes)
    page.evaluate("""() => { const r = [...document.querySelectorAll('#lab > tr')]
        .find(r => r.cells[0] && r.cells[0].firstChild && r.cells[0].firstChild.textContent.trim() === 'B1');
        r.querySelector('details').open = true; }""")
    first = page.evaluate(LAB_FOLDS)
    assert first["order"] == list(BOOKS) and first["open"] == {"B0": False, "B0_inv": False, "B1": True, "B2": False}, first
    lab = routes["/api/lab"]
    for served in (list(reversed(lab["books"])), [lab["books"][i] for i in (2, 0, 3, 1)]):
        routes["/api/lab"] = {**lab, "books": served}
        refresh_now(page)
        state = page.evaluate(LAB_FOLDS)
        assert state["order"] == [b["book"] for b in served], f"the rows did not follow the served order: {state['order']}"
        assert state["open"] == {"B0": False, "B0_inv": False, "B1": True, "B2": False}, \
            f"the fold the reader opened moved to another book when the order of the books changed: {state}"
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------------------- B3b: a list scrolled inside a panel
SCROLL_BOXES = {
    # tab -> [(label, a selector for the boxes, which scrollable one)]. The selectors work on the page before and
    # after the fix: they name no attribute the fix adds.
    "paper": [
        ("the first Switches box", "#switches .swbox", 0),
        ("the string modes box", "#switch-modes .swbox", 0),
        ("the long_term box, own open list", "#strategy-boxes-paper div[style*='overflow-y:auto']", 0),
        ("the long_term box, losing list", "#strategy-boxes-paper div[style*='overflow-y:auto']", 1),
        ("the long_term box, winning list", "#strategy-boxes-paper div[style*='overflow-y:auto']", 2),
        ("the long_term box, changes column", "#strategy-boxes-paper div[style*='overflow-y:auto']", 3),
    ],
    "shadow": [
        ("the first shadow box, own open list", "#strategy-boxes-shadow div[style*='overflow-y:auto']", 0),
        ("the first shadow box, losing list", "#strategy-boxes-shadow div[style*='overflow-y:auto']", 1),
        ("the first shadow box, winning list", "#strategy-boxes-shadow div[style*='overflow-y:auto']", 2),
        ("the first shadow box, changes column", "#strategy-boxes-shadow div[style*='overflow-y:auto']", 3),
        ("the second shadow box, losing list", "#strategy-boxes-shadow div[style*='overflow-y:auto']", 4),
        ("the auto-promotions list", "#shadow-auto-promotions div[style*='overflow-y:auto']", 0),
        ("the path table of the shadow stats", "#shadow-stats .scroll", 0),
        ("the strategy table of the shadow stats", "#shadow-stats .scroll", 1),
    ],
}
PROBE = """([sel, nth, to]) => { const all = [...document.querySelectorAll(sel)]
        .filter(e => e.scrollHeight - e.clientHeight > 120);
    const e = all[nth]; if (!e) return null;
    if (to !== null) e.scrollTop = to;
    return Math.round(e.scrollTop); }"""


@pytest.mark.parametrize("width,height", SIZES)
@pytest.mark.parametrize("tab", ["paper", "shadow"])
def test_a_scrolled_list_jumped_back_to_its_top_at_the_next_refresh(browser, width, height, tab):
    """A list the reader scrolled inside a panel (the Switches box 300 px, the long_term trade list 60 px) jumped
    back to its top at the next refresh, because the repaint replaced the box. It keeps its place now, and a list
    the reader scrolled back to the top stays at the top. Every script-built scroll box the note lists is scrolled
    at once, so one that is not covered is named."""
    page, errors, _, _ = open_the_page(browser, width, height, tab)
    boxes = SCROLL_BOXES[tab]
    # Every list at its OWN depth (every box has more than 120 px to scroll): two lists that shared one key read back the depth of
    # the last of them, which no test could see while all of them stood at 100 px (verifier mutant V38).
    depth = {label: 30 + 11 * k for k, (label, _sel, _nth) in enumerate(boxes)}
    assert len(set(depth.values())) == len(boxes) and max(depth.values()) <= 120
    for label, sel, nth in boxes:
        assert page.evaluate(PROBE, [sel, nth, depth[label]]) == depth[label], f"{label}: no scrollable box {nth} of {sel!r} here"
    lost = {}
    for _ in (1, 2):
        refresh_now(page)
        for label, sel, nth in boxes:
            top = page.evaluate(PROBE, [sel, nth, None])
            if top != depth[label]:
                lost.setdefault(label, []).append((depth[label], top))
    assert not lost, f"these lists lost their own depth at the next refresh (their depth, what they read): {lost}"
    for _label, sel, nth in boxes:
        page.evaluate(PROBE, [sel, nth, 0])
    refresh_now(page)
    again = {label: page.evaluate(PROBE, [sel, nth, None]) for label, sel, nth in boxes}
    assert all(v == 0 for v in again.values()), f"a list the reader had put back at the top was scrolled: {again}"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_static_scroll_box_lost_its_place(browser, width, height):
    """Guards what already worked: a scroll container that is part of the fixed markup keeps its position while
    its CONTENT is rebuilt (the "Every trade" box). The helper must not break it."""
    page, errors, _, _ = open_the_page(browser, width, height, "paper")
    probe = """(to) => { const e = document.getElementById('trades').closest('.scroll');
        if (to !== null) e.scrollTop = to; return [Math.round(e.scrollTop), e.scrollHeight - e.clientHeight]; }"""
    assert page.evaluate(probe, None)[1] > 150
    page.evaluate(probe, 150)
    refresh_now(page)
    assert page.evaluate(probe, None)[0] == 150
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_the_helper_moved_the_page_or_sent_a_request(browser, width, height):
    """Keeping state is not a scroll of the window and not a request: the window stays where the reader put it
    across refreshes, and every request the page made is a GET."""
    page, errors, requests, _ = open_the_page(browser, width, height, "paper")
    click_row(page, 0)
    page.evaluate("() => window.scrollTo(0, 700)")
    page.wait_for_timeout(120)
    refresh_now(page)
    refresh_now(page)
    assert page.evaluate("() => Math.round(window.scrollY)") == 700
    assert {m for m, _u in requests} == {"GET"}
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_list_scrolled_a_few_pixels_was_put_back_at_its_top(browser, width, height):
    """Any scroll above zero is kept: the helper has no threshold. A list scrolled 20 px came back at its top in a build that kept
    only those scrolled more than 60 px (review mutant X10), and a list scrolled 4 px in one that kept only those scrolled more than
    10 px (verifier mutant V11); the page now keeps a list scrolled ONE pixel, so a threshold of any size is seen."""
    page, errors, _, _ = open_the_page(browser, width, height, "paper")
    boxes = SCROLL_BOXES["paper"]
    for label, sel, nth in boxes:
        assert page.evaluate(PROBE, [sel, nth, 1]) == 1, f"{label}: no scrollable box {nth} of {sel!r} here"
    refresh_now(page)
    after = {label: page.evaluate(PROBE, [sel, nth, None]) for label, sel, nth in boxes}
    assert all(v == 1 for v in after.values()), f"a list scrolled 1 px jumped back to its top at the next refresh: {after}"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_two_switch_groups_shared_one_scroll_key(browser, width, height):
    """Each Switches group has its own scroll box, keyed by the group's title. A key shared by all groups would put one
    group's depth into every box; the fixture of the first build had one group, so no test could tell."""
    routes = step2_routes()
    rows = [switch_row(f"alpha_{i}", "ON" if i % 2 else "OFF", group="g1") for i in range(60)]
    rows += [switch_row(f"beta_{i}", "ON" if i % 2 else "OFF", group="g2") for i in range(60)]
    sw = routes["/api/switches"]
    sw.update(rows=rows, counts={"ON": 60, "OFF": 60, "UNKNOWN": 0},
              groups=[{"id": "g1", "title": "Shared switches", "counts": {"ON": 30, "OFF": 30, "UNKNOWN": 0}, "rule": "a rule"},
                      {"id": "g2", "title": "Paper-only switches", "counts": {"ON": 30, "OFF": 30, "UNKNOWN": 0}, "rule": "b rule"}])
    page, errors, _, _ = open_the_page(browser, width, height, "paper", routes=routes)
    sel = "#switches .swbox"
    assert page.evaluate("(sel) => document.querySelectorAll(sel).length", sel) == 2
    assert page.evaluate(PROBE, [sel, 0, 100]) == 100 and page.evaluate(PROBE, [sel, 1, 40]) == 40, \
        "the two Switches boxes are not both scrollable here"
    for _ in (1, 2):
        refresh_now(page)
        got = [page.evaluate(PROBE, [sel, 0, None]), page.evaluate(PROBE, [sel, 1, None])]
        assert got == [100, 40], f"a Switches group took the depth of another group: {got}"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width,height", SIZES)
def test_a_lab_book_list_scrolled_lost_its_place(browser, width, height):
    """The trade lists inside a Strategy lab book are keyed by the book too, but the fixture's lab lists held three trades
    each and could not scroll, so no test read them. Here one book has long lists: the list the reader scrolled keeps its
    place across two refreshes, and the same list of the book's inverted twin, which trades the same contracts at the same
    times, stays at its top."""
    routes = step2_routes()
    books = routes["/api/strategy_boxes"]["lab_books"]
    for name, first in (("B1", 530), ("B0_inv", 500)):
        books[name]["all"] = {"wins": entries(first, 30, 1.0), "losses": entries(first + 100, 30, -1.0)}
    page, errors, _, _ = open_the_page(browser, width, height, "shadow", routes=routes)
    page.evaluate("""() => { const rows = [...document.querySelectorAll('#lab tr')];
        for (const n of ['B1', 'B0_inv']) rows.find(r => r.cells[0] && r.cells[0].textContent.trim().startsWith(n))
            .querySelector('details').open = true; }""")
    def losing_list(book: str) -> str:
        return f"#lab [data-keep-scroll='lab:{book}:all:Losing']"

    assert page.evaluate(PROBE, [losing_list("B1"), 0, 70]) == 70, "the Losing list of the book B1 is not scrollable here"
    for _ in (1, 2):
        refresh_now(page)
        assert page.evaluate(PROBE, [losing_list("B1"), 0, None]) == 70, "a Strategy lab book's list jumped back to its top"
        assert page.evaluate(PROBE, [losing_list("B0_inv"), 0, None]) == 0, "a list took the depth of its inverted twin's list"
    page.close()
    assert not errors, errors


# ----------------------------------------------------------------------------- a server string in a key
HOSTILE = "Q\"><img id=pwn src=x onerror=\"window.__pwn=(window.__pwn||0)+1\">]\\'</script><b id=pwnb>Z"
"""A value with a quote, a closing tag, a backslash, a script end and an element whose ``onerror`` counts its own runs."""


def hostile_routes() -> dict:
    """The step 2 answers with the hostile value in EVERY server string that becomes a key: the order ids and a contract of the
    trades, a strategy name, the contracts of its entries (which carry ``features``, so each draws a keyed fold), the book ids of
    the Strategy lab in both reads (``/api/lab`` and the keys of ``lab_books``), and a Switches group title. The strategy with the hostile name
    also has proposals, so its changes column (a scroll box keyed by the strategy name) is drawn."""
    r = step2_routes()
    trades = r["/api/trades"]["trades"]
    for i, t in enumerate(trades[:6]):
        t["entry_order_id"], t["exit_order_id"] = HOSTILE + f"E{i}", HOSTILE + f"X{i}"
    trades[1]["occ_symbol"] = HOSTILE + trades[1]["occ_symbol"]
    boxes = r["/api/strategy_boxes"]
    sbox = boxes["shadow"].pop("macd_rsi")
    for lst in (sbox["open"], sbox["all"]["wins"], sbox["all"]["losses"]):
        for e in lst[:4]:
            e["occ_symbol"] = HOSTILE + e["occ_symbol"]
    boxes["shadow"][HOSTILE + "strat"] = sbox
    # a strategy with proposals draws its changes column, keyed by the strategy name
    r["/api/parameter_proposals"]["proposals"] = [
        *r["/api/parameter_proposals"]["proposals"],
        *[{"strategy": HOSTILE + "strat", "key": f"hostile_key_{i}", "status": "insufficient", "reason": "too few",
           "proposed_at": S._iso(S.TODAY, "12:00")} for i in range(14)]]
    boxes["lab_books"] = {HOSTILE + k: v for k, v in boxes["lab_books"].items()}
    for b in r["/api/lab"]["books"]:
        b["book"] = b["name"] = HOSTILE + b["book"]
    r["/api/switches"]["groups"][0]["title"] = HOSTILE + "group"
    return r


@pytest.mark.parametrize("width,height", SIZES)
def test_a_server_string_in_a_key_reached_the_page_as_markup(browser, width, height):
    """Every key the page writes into ``data-keep`` and ``data-keep-scroll`` goes through ``esc()``. The hostile-leaf test of
    the page prefixes VALUES, and the Strategy lab, the feature folds and the Switches boxes are keyed by a map key, a contract
    or a title, so it could not reach three of the four unescaped keys of the review (X03 to X06: the ``onerror`` ran 12, 318 and
    30 times with ``esc()`` taken off). Here each is hostile, every fold is opened, the page is refreshed twice and a tab
    is left and come back to: nothing is injected, ``onerror`` never runs, and every fold and row kept its state."""
    page, errors, requests, _ = open_the_page(browser, width, height, "paper", routes=hostile_routes())
    for i in (0, 1, 2):
        click_row(page, i)
    page.evaluate("() => document.querySelectorAll('#strategy-boxes-paper details').forEach(d => { d.open = true; })")
    page.evaluate("() => { const s = document.querySelector('#switches .swbox'); if (s) s.scrollTop = 90; }")
    leave_and_return(page)
    page.evaluate("() => document.querySelectorAll('#sec-strategies details, #sec-learning details').forEach(d => { d.open = true; })")
    folds_before = page.evaluate(SCRIPT_FOLDS, SHADOW)
    keys = page.evaluate("() => [...document.querySelectorAll('[data-keep]')].map(n => n.dataset.keep).filter(k => k.includes('<img'))")
    scroll_keys = page.evaluate(
        "() => [...document.querySelectorAll('[data-keep-scroll]')].map(n => n.dataset.keepScroll).filter(k => k.includes('<img'))")
    assert len(keys) > 40 and len(scroll_keys) >= 8, \
        f"the fixture drew too few hostile keys ({len(keys)} folds, {len(scroll_keys)} lists) for this test to see a defect"
    assert all(HOSTILE in k for k in keys[:5]), "a hostile key did not read back intact from the page"
    refresh_now(page)
    refresh_now(page)
    assert page.evaluate(SCRIPT_FOLDS, SHADOW) == folds_before and all(folds_before), \
        "a fold with a hostile key was not kept open"
    leave_and_return(page)
    refresh_now(page)
    assert open_trades_by_index(page) == [0, 1, 2], "a trade row with a hostile key was not kept open"
    page.wait_for_timeout(400)
    seen = page.evaluate("""() => ({ran: window.__pwn || 0, img: !!document.getElementById('pwn'),
                                    bold: !!document.getElementById('pwnb')})""")
    assert seen == {"ran": 0, "img": False, "bold": False}, f"a server string in a key reached the page as markup: {seen}"
    assert {m for m, _u in requests} == {"GET"}
    page.close()
    assert not errors, errors


def open_trades_by_index(page) -> list[int]:
    return page.evaluate(
        """() => [...document.querySelectorAll('#trades tr.trade')]
            .filter(r => { const p = document.getElementById('why-' + r.dataset.i); return p && p.hidden === false; })
            .map(r => Number(r.dataset.i))""")


# ----------------------------------------------------------------------------- the key (node, no layout)
def test_a_row_was_reopened_by_its_place_in_the_list_and_not_by_its_trade(tmp_path):
    """The key of a trade row is the trade (its two orders, the contract, both times and the lot). The list is
    newest first, so a key by place would open the wrong trade as soon as a new trade closes. A repeat in the served
    order (two lots of one order closed by one sell) gets #1, #2; a trip with no order ids still gets a key."""
    body = """
const a={entry_order_id:'E1',exit_order_id:'X1',occ_symbol:'TSLA261218P00340000',opened_at:'o1',closed_at:'c1',lot_no:1};
const b={entry_order_id:'E2',exit_order_id:'X2',occ_symbol:'TSLA261218P00341000',opened_at:'o2',closed_at:'c2',lot_no:1};
const fresh={entry_order_id:'E9',exit_order_id:'X9',occ_symbol:'TSLA261218P00349000',opened_at:'o9',closed_at:'c9',lot_no:1};
const old=tradeKeys([a,b]);
const grown=tradeKeys([fresh,a,b]);
const twins=tradeKeys([{...a},{...a},{...b}]);
const bare=tradeKeys([{occ_symbol:'TSLA261218P00340000',opened_at:'o1',closed_at:'c1'},
                      {occ_symbol:'TSLA261218P00341000',opened_at:'o2',closed_at:'c2'}]);
const withNulls=tradeKeys([{entry_order_id:null,exit_order_id:undefined,occ_symbol:'X',opened_at:null,closed_at:null}]);
__out={old,grown,twins,bare,withNulls,entry:entryKey({occ_symbol:'O',opened_at:'a',closed_at:null},'lab:B0:all')};"""
    out = run_page(f"__responses={js({})};\nawait refresh();\n{body}", tmp_path=tmp_path)
    assert out["grown"][1:] == out["old"], "a new trade at the top changed the key of the trades already listed"
    assert len(set(out["grown"])) == 3
    assert out["twins"][0] != out["twins"][1] and out["twins"][1].endswith("#1") and out["twins"][0] == out["old"][0]
    assert out["twins"][2] == out["old"][1], "a repeat before a trade changed that trade's key"
    assert len(set(out["bare"])) == 2 and all("TSLA261218P" in k for k in out["bare"]), out["bare"]
    assert "undefined" not in out["withNulls"][0] and "null" not in out["withNulls"][0]
    assert out["entry"] == "lab:B0:all:O|a|"


def test_the_helper_drew_nothing_without_a_dom_and_called_the_rebuild_once(tmp_path):
    """The node harness has no ``querySelectorAll``: ``keepOpen`` is then a plain pass-through that calls the
    rebuild exactly once and returns, so the node tests read today's markup plus the new attributes."""
    body = """
let calls=0; keepOpen('trades',()=>{ calls++; }); keepOpen('does-not-exist',()=>{ calls++; });
let threw=false; try{ keepOpen('trades',()=>{ throw new Error('x'); }); }catch(e){ threw=true; }
__out={calls,threw};"""
    out = run_page(f"__responses={js({})};\nawait refresh();\n{body}", tmp_path=tmp_path)
    assert out == {"calls": 2, "threw": True}, "the rebuild must run once, and its failure must reach draw()"


FAKE_PANEL = """
const mk=(key,open)=>({tagName:'DETAILS',dataset:{keep:key},open});
const sc=(key,top)=>({tagName:'DIV',dataset:{keepScroll:key},scrollTop:top});
let nodes=[];
const panel=__els['p'];
panel.querySelectorAll=sel=>nodes.filter(n=>sel==='[data-keep]'?n.dataset.keep!==undefined:n.dataset.keepScroll!==undefined);
const states=()=>Object.fromEntries(nodes.filter(n=>n.dataset.keep!==undefined).map(n=>[n.dataset.keep,n.open]));
const tops=()=>Object.fromEntries(nodes.filter(n=>n.dataset.keepScroll!==undefined).map(n=>[n.dataset.keepScroll,n.scrollTop]));
"""


def fake_panel_run(tmp_path, body: str):
    return run_page(f"__responses={js({})};\nawait refresh();\n{FAKE_PANEL}\n{body}", tmp_path=tmp_path)


def test_a_fold_the_reader_closed_was_opened_again_and_an_open_one_closed(tmp_path):
    """The rules of ``keepOpen`` on a small fake panel: a key on the page takes the page's state (a fold the reader
    closed stays closed, an open one is opened again after the rebuild); a key the rebuild did not draw is neither
    opened nor forgotten by a fold that is simply new."""
    out = fake_panel_run(tmp_path, """
nodes=[mk('a',true),mk('b',false),mk('c',true)];
keepOpen('p',()=>{ nodes=[mk('a',false),mk('b',false),mk('c',false),mk('d',false)]; });
const first=states();
nodes.find(n=>n.dataset.keep==='c').open=false;                 // the reader closes c
keepOpen('p',()=>{ nodes=[mk('a',false),mk('b',false),mk('c',false),mk('d',false)]; });
__out={first,second:states(),kept:[...openKept.get('p')].sort()};""")
    assert out["first"] == {"a": True, "b": False, "c": True, "d": False}, "an open fold was not opened again"
    assert out["second"] == {"a": True, "b": False, "c": False, "d": False}, "a fold the reader closed was opened"
    assert out["kept"] == ["a"], "a closed fold was kept in memory"


def test_a_failed_read_forgot_the_folds_the_reader_had_opened(tmp_path):
    """A key that is not on the page this time (a read that failed and drew 'did not answer') keeps its state and
    opens again when it comes back; a key that is on the page and closed does not come back as open."""
    out = fake_panel_run(tmp_path, """
nodes=[mk('a',true),mk('b',true)];
keepOpen('p',()=>{ nodes=[]; });                                  // the read failed: nothing is drawn
const empty=[...openKept.get('p')].sort();
keepOpen('p',()=>{ nodes=[]; });                                  // and again
const empty2=[...openKept.get('p')].sort();
keepOpen('p',()=>{ nodes=[mk('a',false),mk('b',false),mk('z',false)]; });
__out={empty,empty2,back:states()};""")
    assert out["empty"] == ["a", "b"] and out["empty2"] == ["a", "b"], "a failed read dropped the keys it could not see"
    assert out["back"] == {"a": True, "b": True, "z": False}


def test_rows_that_had_left_the_page_closed_a_row_the_reader_had_just_opened(tmp_path):
    """Once 200 keys the reader opened have left the page (a trade that closed out of the list, a fold of a strategy that
    went), the cap must drop the key that left LONGEST AGO and never a fold that is open on the page now. The first build put
    the keys open on the page first and the departed keys last, so ``slice(-200)`` dropped the fold the reader had just opened:
    it closed itself at the next refresh (B3 again) and the page acted as before the fix."""
    out = fake_panel_run(tmp_path, """
nodes=Array.from({length:200},(_,i)=>mk('gone'+i,true));
keepOpen('p',()=>{ nodes=[]; });                                   // 200 opened rows leave the page
keepOpen('p',()=>{ nodes=[mk('later',false)]; });                  // a later refresh
nodes=[mk('later',true)];                                          // the reader opens one more
keepOpen('p',()=>{ nodes=[mk('later',false)]; });                  // the next refresh
const kept=openKept.get('p');
__out={later:states().later,size:kept.size,gone0:kept.has('gone0'),gone199:kept.has('gone199')};""")
    assert out["later"] is True, "a row the reader had just opened closed itself: 200 keys that had left the page filled the memory"
    assert out["size"] == 200 and not out["gone0"] and out["gone199"], out


def test_the_cap_dropped_the_key_that_left_last_and_kept_the_one_that_left_first(tmp_path):
    """Among the keys that are not on the page the cap drops the OLDEST first: 150 keys leave, then 150 more; of the 300 the
    first 100 to leave go and the 200 that left last stay. The first build dropped the 100 that left most recently."""
    out = fake_panel_run(tmp_path, """
nodes=Array.from({length:150},(_,i)=>mk('old'+i,true));
keepOpen('p',()=>{ nodes=[]; });                                   // the first 150 leave
nodes=Array.from({length:150},(_,i)=>mk('new'+i,true));
keepOpen('p',()=>{ nodes=[]; });                                   // 150 more leave
const kept=openKept.get('p');
__out={size:kept.size,old99:kept.has('old99'),old100:kept.has('old100'),old149:kept.has('old149'),
       new0:kept.has('new0'),new149:kept.has('new149'),order:[...kept].slice(0,2).concat([...kept].slice(-2))};""")
    assert out["size"] == 200, out
    assert not out["old99"] and out["old100"] and out["old149"] and out["new0"] and out["new149"], out
    assert out["order"] == ["old100", "old101", "new148", "new149"], "the memory is not in the order the keys left the page"


def test_the_cap_with_more_than_200_open_on_the_page_closed_the_wrong_ones(tmp_path):
    """The one case in which a fold the reader has open now is closed: more than 200 open on the page AT ONCE. Then the ones
    drawn first (highest in the panel) close and the last 200 stay open, and no key that had left the page is kept in their
    place. The page says so (the code comment and the entry)."""
    out = fake_panel_run(tmp_path, """
nodes=[mk('departed',true)];
keepOpen('p',()=>{ nodes=[]; });                                   // one key that left the page
nodes=Array.from({length:250},(_,i)=>mk('k'+i,true));
keepOpen('p',()=>{ nodes=Array.from({length:250},(_,i)=>mk('k'+i,false)); });
const kept=openKept.get('p');
__out={size:kept.size,departed:kept.has('departed'),k49:kept.has('k49'),k50:kept.has('k50'),k249:kept.has('k249'),
       closed:nodes.filter(n=>!n.open).length,firstClosed:nodes.findIndex(n=>!n.open)};""")
    assert out["size"] == 200 and not out["departed"], "a key that had left the page was kept in place of a fold that is open now"
    assert not out["k49"] and out["k50"] and out["k249"], out
    assert out["closed"] == 50 and out["firstClosed"] == 0, "the 50 that close are not the 50 drawn first"


def test_the_kept_keys_were_never_bounded(tmp_path):
    """At most 200 keys are kept for one panel (a key that never returns must age out). With 250 open on the page at once
    the 200 drawn last stay open and the 50 drawn first close."""
    out = fake_panel_run(tmp_path, """
nodes=Array.from({length:250},(_,i)=>mk('k'+i,true));
keepOpen('p',()=>{ nodes=Array.from({length:250},(_,i)=>mk('k'+i,false)); });
const kept=openKept.get('p');
__out={size:kept.size,max:OPEN_KEEP_MAX,has249:kept.has('k249'),has0:kept.has('k0'),has50:kept.has('k50')};""")
    assert out["max"] == 200 and out["size"] == 200
    assert out["has249"] and not out["has0"] and out["has50"], out


def test_a_scrolled_list_lost_its_place_or_was_scrolled_by_a_key_it_did_not_have(tmp_path):
    """A keyed list that was scrolled gets its place back; a list at its top is left alone; a key that is not on
    the page is not used for another list."""
    out = fake_panel_run(tmp_path, """
nodes=[sc('x',120),sc('y',0),sc('gone',40)];
keepOpen('p',()=>{ nodes=[sc('x',0),sc('y',0),sc('z',0)]; });
__out=tops();""")
    assert out == {"x": 120, "y": 0, "z": 0}, out


def test_a_second_panel_read_the_folds_of_the_first(tmp_path):
    """The memory is by panel id: the folds kept for one panel never open a fold of another panel with the same key."""
    out = fake_panel_run(tmp_path, """
nodes=[mk('same',true)];
keepOpen('p',()=>{ nodes=[mk('same',false)]; });
__els['q'].querySelectorAll=panel.querySelectorAll;
nodes=[mk('same',false)];
keepOpen('q',()=>{ nodes=[mk('same',false)]; });
__out={q:states(),pKept:[...openKept.get('p')],qKept:[...openKept.get('q')]};""")
    assert out["q"] == {"same": False}, "a fold kept for one panel was opened in another"
    assert out["pKept"] == ["same"] and out["qKept"] == []


def test_a_rebuild_that_threw_forgot_what_was_open(tmp_path):
    """The keys are remembered BEFORE the rebuild: a panel that failed to draw (draw() writes its failure line)
    still opens the same rows when it draws again."""
    out = fake_panel_run(tmp_path, """
nodes=[mk('a',true)];
let threw=false;
try{ keepOpen('p',()=>{ nodes=[]; throw new Error('boom'); }); }catch(e){ threw=true; }
keepOpen('p',()=>{ nodes=[mk('a',false)]; });
__out={threw,after:states()};""")
    assert out == {"threw": True, "after": {"a": True}}


# ----------------------------------------------------------------------------- static guards
def test_a_key_attribute_was_put_before_data_i_and_broke_the_row_readers():
    """``tests/test_capital_ui_page.py::trade_rows`` matches ``<tr class="trade..." data-i="N"``; the key goes
    AFTER ``data-i``."""
    assert re.search(r'<tr class="trade\$\{[^}]*\}" data-i="\$\{i\}" data-keep="\$\{esc\(tkeys\[i\]\)\}">', HTML), \
        "the trade row is not <tr class=trade data-i=... data-keep=...>"


def test_the_entry_line_was_mapped_with_the_array_index_as_its_prefix():
    """``rows.map(tradeEntryLine)`` passes the index as the second argument, which is the key prefix."""
    assert "rows.map(tradeEntryLine)" not in HTML
    assert "rows.map(e=>tradeEntryLine(e,prefix))" in HTML


def test_a_key_prefix_was_built_inside_a_template_expression_that_the_escape_scan_flags():
    """The escape scan flags any ``${}`` that holds the word ``name`` outside ``esc()``; the strategy box builds its
    two key prefixes as locals first."""
    assert 'const openKey=name+":open", allKey=name+":all";' in HTML
    assert "${name+" not in HTML


def test_the_page_kept_state_with_a_listener_or_a_handler():
    """No listener, no toggle handler, no new ``.on<event>=``: the DOM is the only record of what was opened."""
    helper = HTML[HTML.index("function keepOpen("):HTML.index("function tradeKeys(")]
    assert "addEventListener" not in helper and not re.search(r"\.on[a-z]+\s*=", helper)
    assert "fetch(" not in helper
    assert len(re.findall(r"addEventListener\(", HTML)) == 1        # the one hashchange listener, as before
