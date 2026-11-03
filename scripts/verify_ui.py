"""Point-by-point UI verification in a real browser.

Endpoint tests returning 200 did not catch a duplicate `const` that left every
panel blank for four days. Only a real browser executing the real script does.
This drives Chromium against the live dashboard, OPENS EACH TAB (UI-3), asserts
every panel on it actually rendered content and is visible, that the Graphs and
Home charts drew an SVG (or said why they did not), and reports any JavaScript
error the page raised. It saves one screenshot per tab into a scratch folder
(never committed) so a person can LOOK at what a reader would see.

Run: .venv/bin/python scripts/verify_ui.py [url] [screenshot_dir]
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787/"
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
TABS = ("home", "trades", "graphs", "news", "market", "mwtsla", "mwspy", "mwqqq", "learning",
        "system", "features", "strategies")

# (heading shown to the operator, element id it fills, may be legitimately empty)
PANELS = [
    ("header chips",        "c-live",       False),
    ("market level",        "c-level",      False),
    ("session",             "c-session",    False),
    ("Breaking news",       "news-unsched", True),
    ("Put/call balance",    "pcboxes",      False),
    ("Busiest contracts",   "week",         False),
    ("Account",             "account",      False),
    ("By expiry date",      "forward",      False),
    ("Every traded contract", "fwdcontracts", False),
    ("Gamma by strike",     "gex",          False),
    ("Confidence bands",    "bands",        False),
    ("Chart read",          "regime",       True),
    ("Data accuracy",       "accuracy",     False),
    ("What it has learned", "learning",     True),
    ("Potential buys",      "watchlist",    False),
    ("What is stopping a trade", "blockers", False),
    ("Staying online",      "resilience",   False),
    ("Source health",       "health",       False),
    ("Open positions",      "positions",    False),
    ("Pair caption",        "pairasof",     False),
    ("Standing sell",       "protection",   False),
    ("Signal block",        "deskline",     False),
    ("Top picks, graded",   "shadow",       False),
    ("Refusals it recorded", "refusals",    False),
    # Empty is legitimate here: nothing may be scheduled inside the horizon.
    ("Known ahead",         "upcoming",     True),
    ("Cycle log",           "cycles",       False),
    ("Feature status",      "features",     True),
    # Added 2026-09-08 with the panels themselves. A panel this script does not
    # know about is a panel that can go blank without anyone finding out, which
    # is the exact failure this script exists to catch.
    ("What it is looking at", "potential",  False),
    ("Unplaceable news",    "news-unknown", True),
    ("Strategy lab",        "lab",          False),
    ("Trading days",        "days",         True),
    ("Every trade",         "trades",       True),
    # CAPITAL-UI. The caption under the Trades list says what the Running balance column IS
    # ("realised book (at cost)") or that it is unknown and why. It is never blank: a column of
    # balances with no statement of what they are is the number the operator would misread as
    # cash. Its header's label sits in the table head and is checked below.
    ("Trades balance note", "tradesbalance", False),
    ("Balance column label", "balhead",     True),
    # The Webull box. None of these may be empty even when nothing has traded
    # there: the mandate always has figures, the balance box always states what
    # it is and is not, and both tables carry an explicit "nothing has traded at
    # this venue yet" row. A blank one of these is the panel failing, not the
    # account being quiet -- which is the distinction the operator has to be
    # able to make at a glance.
    ("Webull mandate",      "webullmandate", False),
    ("Webull balance box",  "webullbroker", False),
    ("Webull positions",    "webullpos",    False),
    ("Webull trades",       "webulltrades", False),
    # The float, the reserve and the drawdown halt. The numbers and the note may
    # never be empty -- a halt this operator cannot see is a halt that stops the
    # desk in silence, and "no reading" is itself something the panel has to
    # say. The banner is empty exactly when nothing is halted, which is the one
    # of these four that is legitimately blank most of the time.
    ("Float split",         "ddkv",         False),
    ("Drawdown note",       "ddnote",       False),
    ("Drawdown banner",     "ddhalt",       True),
    # MC-1-FOLLOW: the money-confidence banner. A banner that goes blank is the
    # one verdict on whether this bot may trade a funded account, gone.
    ("Money confidence banner", "mcbanner", False),
    # UI-2b. The readers for the shadow work and the switches. None may be blank:
    # each says "switched off", "not produced yet", "could not be read" or
    # "did not answer" in words when it has nothing to draw, so a blank one is the
    # panel failing and not the record being quiet.
    ("Exit arms",           "exitarms",     False),
    ("Exit arms state",     "exitarms-state", False),
    ("Cost alternatives",   "costalt",      False),
    # EV-2: the reader for the historical event study. It says "not produced yet",
    # "could not be read" or "did not answer" in words when it has no file to draw.
    ("Event study",         "evstudy",      False),
    ("Event study state",   "evstudy-asof", False),
    ("Switches",            "switches",     False),
    # DASH-PANELS. Each says "switched off", "not recorded", "could not be read" or
    # "did not answer" in words when it has nothing to draw, so none of them may be blank:
    # the pre-market call (PM-B), the recorded Webull bars under the Chart read (WB-E),
    # and the opening-drive chip, which says "stale Ns" when the proposer was not reached.
    ("Premarket call",      "premarket",    False),
    ("Premarket state",     "premarket-asof", False),
    ("Bars block",          "bars",         False),
    ("Drive chip",          "c-drive",      False),
    # PANEL-COVERAGE. Painted by the page and never listed here, so a blank one would have
    # gone unnoticed: the existing guard only ran PANELS -> page (every row here exists on
    # the page), never page -> PANELS. Each of these draws an honest sentence when its
    # endpoint did not answer or has nothing to say, so none may be blank; the ones that can
    # legitimately be empty are marked and say why. A new painted id that is not listed here
    # or excused in the guard fails
    # tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py.
    ("Forecast note",       "fcastnote",    False),   # the reason, or the horizon text
    ("News to trade",       "n2t",          False),   # cards, "did not answer" or the note
    ("Ranked signals",      "signals",      False),   # rows, or one row saying why none
    ("What happened last time", "precedent", False),  # rows, or one row saying why none
    ("Model layer",         "router",       False),   # "off"/"denied" or the enabled rows
    ("Book freshness",      "freshness",    False),   # "no chain this cycle" or nine rows
    ("Strategy grading",    "learnpaths",   False),   # rows, "no path graded yet" or "did not answer"
    ("Readiness summary",   "readysummary", False),   # the verdict sentence, or "no verdict yet"
    ("Daily research run", "researchdaily", False),  # the panel, on every path (RESEARCH-RUNNER, merged beside PANEL-COVERAGE)
    ("Daily research run state", "researchdaily-asof", False),  # the as-of caption, written on every path
    # The four captions that carry the option chain's age under the market-context panels
    # (ctxCaption). A blank one is a chain with no age on it, which is stale data not
    # visibly stale.
    ("Put/call caption",    "cap-pc",       False),
    ("Contracts caption",   "cap-week",     False),
    ("Expiry caption",      "cap-fwd",      False),
    ("Traded caption",      "cap-fwdc",     False),
    # Empty is legitimate here: calendarBlock draws a block only for a calendar that has
    # lapsed or is pencilled in. Covered, confirmed calendars draw nothing, which is the
    # healthy state.
    ("Calendar warnings",   "calendar",     True),
    # Header chips drawn through `draw()`. Their text is set unconditionally (chip()), so a
    # blank one is the chip failing. c-ext, c-cal, c-view and the global strip are hidden
    # by design and are excused in the guard with their reasons instead.
    ("Orders chip",         "c-mode",       False),
    ("Chain chip",          "c-chain",      False),
    ("Open positions chip", "c-open",       False),
    # LONG-TERM (27 Oct 2026): the operator's "2 weeks to a month" rule on paper, on Home. Each
    # says "did not answer", "not available" or the switch-and-count state in words when it has
    # nothing else to draw, so none may be blank: the state block, the caption and the tag.
    ("Long-term state",     "longterm",     False),
    ("Long-term caption",   "longterm-cap", False),
    ("Long-term tag",       "t-longterm",   False),
    # MACD-RSI (18 Oct 2026): the operator's reversal rule on paper, on Home. Each says "did not
    # answer", "no cycle has published a reading yet" or "could not be read" in words when it has
    # nothing to draw, so none may be blank: the state block, the as-of caption (which carries the
    # STALE marker), the tag, the per-bar table and the note.
    ("MACD/RSI state",      "macdrsi",      False),
    ("MACD/RSI as-of",      "macdrsi-asof", False),
    ("MACD/RSI tag",        "t-macdrsi",    False),
    ("MACD/RSI bar rows",   "macdrsi-rows", False),
    ("MACD/RSI note",       "macdrsi-note", False),
    # MACD/RSI pages (19 Oct 2026): one tab for each of TSLA, SPY and QQQ, fed by ONE read of
    # /api/watch_macd_rsi. Each says "did not answer", "could not be read", NO DATA or STALE in words
    # when it has nothing to draw, so none may be blank: the page body, the as-of caption, the tag and
    # the note.
    ("TSLA MACD/RSI page",  "mw-body-tsla", False),
    ("TSLA MACD/RSI as-of", "mw-asof-tsla", False),
    ("TSLA MACD/RSI tag",   "t-mw-tsla",    False),
    ("TSLA MACD/RSI note",  "mw-note-tsla", False),
    ("SPY MACD/RSI page",  "mw-body-spy", False),
    ("SPY MACD/RSI as-of", "mw-asof-spy", False),
    ("SPY MACD/RSI tag",   "t-mw-spy",    False),
    ("SPY MACD/RSI note",  "mw-note-spy", False),
    ("QQQ MACD/RSI page",  "mw-body-qqq", False),
    ("QQQ MACD/RSI as-of", "mw-asof-qqq", False),
    ("QQQ MACD/RSI tag",   "t-mw-qqq",    False),
    ("QQQ MACD/RSI note",  "mw-note-qqq", False),
    # Features tab (STRATEGY-STATUS): the catalogue of trading strategies and
    # exit/risk features, read from /api/strategy_status. Never blank: the
    # catalogue always has rows, and an unreadable endpoint draws one row
    # saying so instead of nothing.
    ("Strategies and features", "stratfeatures", False),
    # Strategies tab (STRATEGY-SPACE, 3 Nov 2026): the 50 gallery strategies and the bot's own four,
    # one box each, fed by ONE read of /api/strategies. Each says "did not answer", "not available"
    # or the reason in words when it has nothing to draw (and, when the view did not arrive, names
    # every box and says so in each), so none may be blank: the header block, the as-of caption
    # (which carries the STALE marker), the tag, the "now" block, the ranking, the boxes and the note.
    ("Strategies header",   "sp-head",  False),
    ("Strategies as-of",    "sp-asof",  False),
    ("Strategies tag",      "t-sp",     False),
    ("Strategies now",      "sp-now",   False),
    ("Strategies ranking",  "sp-rank",  False),
    ("Strategies boxes",    "sp-boxes", False),
    ("Strategies note",     "sp-note",  False),
]

# UI-3. Every figure the Home tab shows and every container a chart is drawn
# into. `may be empty` is False for all of them: a chart that cannot draw says
# why in words, and a figure that cannot be read says "no reading".
HOME_AND_GRAPHS = [
    ("Home figures",        "home-today",   False),
    ("Home today's trades", "home-trades",  False),
    ("Home current trades", "homepos",      False),
    ("Home chart: equity",  "home-ch-equity", False),
    ("Home chart: today",   "home-ch-today",  False),
    ("Home chart: TSLA",    "home-ch-tsla",   False),
    ("Graph: equity",       "gr-equity",    False),
    ("Graph: daily net",    "gr-daily",     False),
    ("Graph: cumulative",   "gr-cum",       False),
    ("Graph: today",        "gr-today",     False),
    ("Graph: TSLA",         "gr-tsla",      False),
    ("Graph: money went",   "gr-legs",      False),
    ("Graph: confidence",   "gr-mc",        False),
    ("News feed",           "news-feed",    False),
]


def main() -> int:
    errors: list[str] = []
    filled = empty_ok = missing = 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}")
                if m.type == "error" else None)
        # NOT `networkidle`: the page polls every five seconds, so the network
        # may never go idle (a probe timed out at 60s). Wait instead for the
        # header's own "updated" chip to show an Eastern time, which is drawn
        # only once a refresh has landed.
        page.goto(URL.rstrip("#") + "#home", wait_until="domcontentloaded", timeout=45_000)
        page.wait_for_function(
            "() => /ET$/.test((document.getElementById('c-updated')"
            " || {}).textContent || '')", timeout=90_000)
        page.wait_for_timeout(2_000)          # let the rest of that refresh land

        print(f"{URL}\n")
        where = page.evaluate("""() => {
          const o = {};
          for (const el of document.querySelectorAll('[id]')) {
            const pane = el.closest('.pane');
            o[el.id] = pane ? pane.dataset.pane : (el.closest('header') ? 'header' : 'outside');
          }
          return o; }""")
        by_tab: dict[str, list] = {t: [] for t in TABS}
        by_tab["header"] = []
        seen = set()
        for label, eid, may_be_empty in PANELS + HOME_AND_GRAPHS:
            if eid in seen:
                continue
            seen.add(eid)
            by_tab.setdefault(where.get(eid, "missing"), []).append((label, eid, may_be_empty))
        for label, eid, _e in by_tab.get("missing", []):
            print(f"{label:<24}{eid:<16}{'--':>7}  ** ELEMENT MISSING **")
            missing += 1

        for tab in ("header", *TABS):
            if tab != "header":
                page.evaluate("(t) => { window.location.hash = t; }", tab)
                page.wait_for_timeout(1_200)      # a tab draws when it is opened
            shown = page.evaluate(
                "(t) => { const p = document.querySelector('.pane[data-pane=' + JSON.stringify(t) + ']');"
                " return p ? getComputedStyle(p).display : 'header'; }", tab)
            print(f"\n== {tab} ==  pane display: {shown}")
            print(f"{'panel':<24}{'id':<16}{'chars':>7}  state")
            print("-" * 66)
            if tab != "header" and shown == "none":
                print("** THE TAB DID NOT OPEN **")
                missing += 1
            for label, eid, may_be_empty in by_tab.get(tab, []):
                el = page.query_selector(f"#{eid}")
                if el is None:
                    print(f"{label:<24}{eid:<16}{'--':>7}  ** ELEMENT MISSING **")
                    missing += 1
                    continue
                text = (el.inner_text() or "").strip()
                n = len(text)
                visible = el.is_visible()
                if n > 0 and visible:
                    print(f"{label:<24}{eid:<16}{n:>7}  ok")
                    filled += 1
                elif may_be_empty and n == 0:
                    print(f"{label:<24}{eid:<16}{n:>7}  empty (allowed)")
                    empty_ok += 1
                else:
                    print(f"{label:<24}{eid:<16}{n:>7}  ** {'BLANK' if visible else 'NOT VISIBLE'} **")
                    missing += 1
            if tab == "trades":
                # CAPITAL-UI. The Running balance column exists, and every capital row is drawn
                # in its own colours: a deposit in the P&L classes (.pos/.neg) would read as a
                # winning trade, which is the one thing money added must never be.
                cols = page.evaluate("""() => [...document.querySelectorAll('#pane-trades table.stick thead th')]
                  .map(t => t.innerText.trim())""")
                if not any(c.lower().startswith("running balance") for c in cols):
                    print("** NO 'Running balance' COLUMN IN THE TRADES LIST **")
                    missing += 1
                caprows = page.evaluate("""() => [...document.querySelectorAll('#trades tr.capital')]
                  .map(r => ({cls: r.className, text: r.innerText.trim().replace(/\\s+/g, ' ').slice(0, 100),
                              pnl: !!r.querySelector('.pos, .neg')}))""")
                for c in caprows:
                    print(f"  capital row [{c['cls']}] {c['text']}"
                          f"{'  ** DRAWN AS A TRADE RESULT **' if c['pnl'] else ''}")
                    if c["pnl"]:
                        missing += 1
                print(f"  {len(caprows)} capital row(s) in the Trades list")
            if tab == "graphs":
                figs = page.evaluate("""() => [...document.querySelectorAll('#pane-graphs figure.chart')]
                  .map(f => ({key: f.dataset.chart, svg: !!f.querySelector('svg'),
                              why: (f.querySelector('.chempty')||{}).textContent || '',
                              asof: !!f.querySelector('.chasof'),
                              stale: !!f.querySelector('.chstale')}))""")
                for f in figs:
                    state = "drawn" if f["svg"] else f"says why: {f['why'][:60]!r}"
                    print(f"  chart {f['key']:<10} {state}; as-of {'yes' if f['asof'] else 'MISSING'}"
                          f"{'; marked not current' if f['stale'] else ''}")
                    if not f["asof"] or not (f["svg"] or f["why"]):
                        missing += 1
                if len(figs) < 8:
                    print(f"** only {len(figs)} charts on the Graphs tab **")
                    missing += 1
            if SHOTS is not None and tab != "header":
                SHOTS.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(SHOTS / f"{tab}.png"), full_page=True)

        title = page.title()
        browser.close()

    print("-" * 66)
    print(f"title: {title!r}")
    print(f"{filled} rendered, {empty_ok} legitimately empty, {missing} broken")
    if errors:
        print(f"\n{len(errors)} JavaScript error(s):")
        for e in errors[:10]:
            print(f"  {e[:160]}")
    else:
        print("\nno JavaScript errors")
    return 1 if (missing or errors) else 0


if __name__ == "__main__":
    raise SystemExit(main())
