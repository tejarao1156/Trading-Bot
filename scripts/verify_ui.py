"""Point-by-point UI verification in a real browser.

Endpoint tests returning 200 did not catch a duplicate `const` that left every
panel blank for four days. Only a real browser executing the real script does.
This drives Chromium against the live dashboard, OPENS EVERY <details> on the page (the
nine sections and the folds inside them: a closed fold has no text and no size), asserts
every panel in each section actually rendered content and is visible, that the Graphs and
Home charts drew an SVG (or said why they did not), and reports any JavaScript
error the page raised. It prints "checked N of M rows" and fails when N is less than M:
a check that saw nothing is a failure, not a pass. It saves one screenshot of the page
into a scratch folder (never committed) so a person can LOOK at what a reader would see.

Run: .venv/bin/python scripts/verify_ui.py [url] [screenshot_dir]
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787/"
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
# UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05): twelve tabs
# down to two. SPY/QQQ, News, and the Market tab's contract-table/gamma detail
# are cut outright (their backend routes keep being fetched unconditionally,
# proved by tests/test_dashboard_render.py's
# test_every_endpoint_the_api_serves_has_a_reader_in_the_page, but no panel
# draws them any more). Trades, the ex-Home panels, "open positions" and the
# System tab (as a collapsed trust strip) fold into "paper"; Learning, the
# TSLA MACD/RSI watcher page, the Features tab and the Strategies tab (as a
# collapsed drill-down) fold into "shadow".
# Dashboard layout C, group 1 (26 Nov 2026): the three tabs are gone; the page is nine fixed <details> sections
# (the groups below, in the order of the notes), plus the header and the always-visible block `#attention`
# (the held lots with Sell, the standing-sell head, the money line). The name TABS is kept: the coordinator's
# browser check reads it from this file.
TABS = ("sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health", "sec-market",
        "sec-switches", "sec-logs")

# (heading shown to the operator, element id it fills, may be legitimately empty)
PANELS = [
    # One line under each section title (step 4b): it says what the section holds while the section is closed. Never empty.
    ("Section line: Trades and results", "sum-trades", False),
    ("Section line: Strategies", "sum-strategies", False),
    ("Section line: Why no trade right now", "sum-why", False),
    ("Section line: Money and risk", "sum-money", False),
    ("Section line: Learning and research", "sum-learning", False),
    ("Section line: Health and trust", "sum-health", False),
    ("Section line: Market data", "sum-market", False),
    ("Section line: Switches and settings", "sum-switches", False),
    ("Section line: Logs", "sum-logs", False),
    ("header chips",        "c-live",       False),
    ("session",             "c-session",    False),
    ("Account",             "account",      False),
    # The standing-sell chip/head/banner: the always-visible half of the trust strip, outside
    # its own collapsed <details> (and, since UI-8 step 1, outside any <section> at all -- the
    # outer wrapper is a plain <div> on purpose, to avoid a double-bordered box; see
    # trust-strip-sec in index.html). The banner is empty exactly when nothing is halted.
    ("Protection chip",     "c-protection", False),
    ("Protection head",     "protectionhead", False),
    ("Protection banner",   "protectionbanner", True),
    ("Data accuracy",       "accuracy",     False),
    ("What it has learned", "learning",     True),
    ("What is stopping a trade", "blockers", False),
    ("Staying online",      "resilience",   False),
    ("Source health",       "health",       False),
    ("Open positions",      "positions",    False),
    ("Pair caption",        "pairasof",     False),
    ("Standing sell",       "protection",   False),
    ("Signal block",        "deskline",     False),
    ("Top picks, graded",   "top-picks",    False),
    ("Refusals it recorded", "refusals",    False),
    ("Cycle log",           "cycles",       False),
    ("Feature status",      "features",     True),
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
    ("Switches",            "switches",     False),
    # P-14 (RULES-13): the nine string modes under the boolean tables; it always writes a table or a sentence.
    ("Switch modes",        "switch-modes", False),
    # P-16 F3 (21 Nov 2026), by section since layout C: the age of a section's figures, drawn first in the three sections
    # that hold a route read once a minute while the section is closed; empty while the figures are fresh.
    ("Strategies section age", "sec-age-strategies", True),
    ("Learning section age",   "sec-age-learning",   True),
    ("Switches section age",   "sec-age-switches",   True),
    # DASH-PANELS. Each says "switched off", "not recorded", "could not be read" or
    # "did not answer" in words when it has nothing to draw, so none of them may be blank:
    # the pre-market call (PM-B) and the opening-drive chip, which says "stale Ns" when the
    # proposer was not reached.
    ("Premarket call",      "premarket",    False),
    ("Premarket state",     "premarket-asof", False),
    ("Drive chip",          "c-drive",      False),
    # PANEL-COVERAGE. Painted by the page and never listed here, so a blank one would have
    # gone unnoticed: the existing guard only ran PANELS -> page (every row here exists on
    # the page), never page -> PANELS. Each of these draws an honest sentence when its
    # endpoint did not answer or has nothing to say, so none may be blank; the ones that can
    # legitimately be empty are marked and say why. A new painted id that is not listed here
    # or excused in the guard fails
    # tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py.
    ("Ranked signals",      "signals",      False),   # rows, or one row saying why none
    ("Book freshness",      "freshness",    False),   # "no chain this cycle" or nine rows
    ("Strategy grading",    "learnpaths",   False),   # rows, "no path graded yet" or "did not answer"
    ("Readiness summary",   "readysummary", False),   # the verdict sentence, or "no verdict yet"
    # STRATEGY-BOXES (6 Nov 2026): potential/open/closed/all trades, per
    # strategy, from /api/strategy_boxes. `strategyBoxesHtml` always writes a
    # sentence even when the endpoint did not answer, so neither may be blank.
    ("Strategy boxes (paper)",  "strategy-boxes-paper",  False),
    ("Strategy boxes (shadow)", "strategy-boxes-shadow", False),
    # TRADE-LEARNING-LOOP (7 Nov 2026): parameter proposals + demotion verdicts,
    # from /api/parameter_proposals. `parameterProposalsHtml` always writes a
    # sentence even when the endpoint did not answer or proposals is empty.
    ("Parameter proposals",     "parameter-proposals",   False),
    # SHADOW-AUTO-PROMOTE (9 Nov 2026): every automatic settings switch-over, from
    # /api/shadow_auto_promotions. `shadowAutoPromotionsHtml` always writes a sentence even
    # when the endpoint did not answer or nothing has been auto-applied yet.
    ("Shadow auto-promotion",   "shadow-auto-promotions", False),
    # LEARNING-LOOP T3.5: the rule replays, from /api/rule_loop. `ruleLoopHtml` always writes a
    # sentence (its label, and "did not answer" or the report's own note when there is no
    # report), so it may never be blank.
    ("Rule loop",               "rule-loop",             False),
    # DRIVE-EARN-BACK (11 Nov 2026): opening_drive's readiness to earn real trading back, from
    # /api/drive_earn_back. `driveEarnBackHtml` always writes a sentence even when the endpoint
    # did not answer or it is not yet eligible.
    ("Drive earn-back",         "drive-earn-back",       False),
    # ALL-TRADES (item 17, 18 Nov 2026): every trade made or would-have-made, from
    # /api/all_trades, drawn twice from ONE read: long_term (paper fills and its what-ifs) on
    # Paper Trading, every other strategy on Shadow/Learning. `allTradesHtml` always writes a
    # sentence (the sources line at least, or "did not answer"), so neither may be blank.
    ("All trades (shadow)",     "all-trades-shadow",     False),
    ("All trades (paper)",      "all-trades-paper",      False),
    # Header chips drawn through `draw()`. Their text is set unconditionally (chip()), so a
    # blank one is the chip failing. c-ext, c-cal, c-view, c-mode, c-chain and the global strip are hidden
    # by design while normal (and shown, with a reason, when not) and are excused in the guard with their
    # reasons instead.
    ("Open positions chip", "c-open",       False),
    # LONG-TERM (27 Oct 2026): the operator's "2 weeks to a month" rule on paper, on Paper
    # Trading. Each says "did not answer", "not available" or the switch-and-count state in
    # words when it has nothing else to draw, so none may be blank: the state block, the
    # caption and the tag.
    ("Long-term state",     "longterm",     False),
    ("Long-term caption",   "longterm-cap", False),
    ("Long-term tag",       "t-longterm",   False),
    # MACD-RSI (18 Oct 2026): the operator's reversal rule on paper, on Paper Trading. Each
    # says "did not answer", "no cycle has published a reading yet" or "could not be read" in
    # words when it has nothing to draw, so none may be blank: the state block, the as-of
    # caption (which carries the STALE marker), the tag, the per-bar table and the note.
    ("MACD/RSI state",      "macdrsi",      False),
    ("MACD/RSI as-of",      "macdrsi-asof", False),
    ("MACD/RSI tag",        "t-macdrsi",    False),
    ("MACD/RSI bar rows",   "macdrsi-rows", False),
    ("MACD/RSI note",       "macdrsi-note", False),
    # The TSLA MACD/RSI watcher page (19 Oct 2026; folded into Shadow/Learning 2026-11-05,
    # UI-8 step 1 -- it is the record-only "learned_15m" profile, not the real strategy's own
    # panel above). SPY and QQQ had their own pages here; both are cut (dashboard-only; the
    # backend, macd_rsi_watch.py, is untouched and keeps computing them). Each says "did not
    # answer", "could not be read", NO DATA or STALE in words when it has nothing to draw, so
    # none may be blank: the page body, the as-of caption, the tag and the note.
    ("TSLA MACD/RSI page",  "mw-body-tsla", False),
    ("TSLA MACD/RSI as-of", "mw-asof-tsla", False),
    ("TSLA MACD/RSI tag",   "t-mw-tsla",    False),
    ("TSLA MACD/RSI note",  "mw-note-tsla", False),
    # Features tab (STRATEGY-STATUS; folded into Shadow/Learning 2026-11-05): the catalogue of
    # trading strategies and exit/risk features, read from /api/strategy_status. Never blank:
    # the catalogue always has rows, and an unreadable endpoint draws one row saying so
    # instead of nothing.
    ("Feature catalogue", "stratfeatures", False),
    # The Strategies tab's own strategy_space drill-down (sp-head/sp-asof/t-sp/sp-now/
    # sp-rank/sp-boxes/sp-note) was removed 12 Nov 2026 along with strategy_space itself
    # (0/36 sides ever cleared to trade; see docs/LAYER-CLEANUP-PLAN-2026-11-12.md).
    # UI-8 step 1: the two top-of-tab stats panels. Neither may be blank -- each
    # draws a "did not answer"/"no trades yet"/"no strategy graded yet" sentence
    # when it has nothing else to say.
    ("Paper stats",         "paper-stats",  False),
    ("Paper stats tag",     "t-paper-stats", False),
    ("Paper losers",        "paper-losers", True),   # empty is legitimate: no losing trades yet
    ("Shadow stats",        "shadow-stats", False),
    ("Shadow stats tag",    "t-shadow-stats", False),
    # Data tab (8 Nov 2026): GEX totals and option-flow detail /api/market already serves but no
    # panel drew before this. The GEX block may legitimately be empty when /api/market itself did
    # not answer or served no chain snapshot this cycle -- the sibling note says why. The flow
    # table is never blank: it always writes a row, either real contracts or "no reading"/"no
    # traded contracts this cycle".
    ("Data: GEX",           "data-gex",      True),
    ("Data: flow rows",     "data-flow-rows", False),
    # Data tab, chain table (8 Nov 2026): the strike-by-strike chain (open interest, volume, IV,
    # delta, both sides) for the nearest tradeable expiry, near the money -- still `/api/market`,
    # no second fetch. Never blank: the note always states the expiry read, or in words why there
    # is none ("no chain block served this cycle" / "no tradeable expiry left" / "no strikes in
    # the near-the-money band"), and the table always writes a row, real strikes or that same
    # explanation.
    ("Data: chain note",    "data-chain-note", False),
    ("Data: chain rows",    "data-chain-rows", False),
]

# UI-3. Every figure the Paper Trading tab shows and every container a chart is
# drawn into. `may be empty` is False for all of them: a chart that cannot draw
# says why in words, and a figure that cannot be read says "no reading". The
# ex-Home minicharts trio (home-ch-equity/today/tsla) and five of the seven
# ex-Graphs-tab charts (daily, cumulative, today, legs, money-confidence) are
# cut with the Graphs tab (UI-8 step 1, 2026-11-05); only equity and TSLA
# intraday survive, folded in at their original (full) size.
HOME_AND_GRAPHS = [
    ("Home figures",        "home-today",   False),
    ("Home today's trades", "home-trades",  False),
    ("Graph: equity",       "gr-equity",    False),
    ("Graph: TSLA",         "gr-tsla",      False),
]


def main() -> int:
    errors: list[str] = []
    filled = empty_ok = missing = checked = 0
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
        page.goto(URL.rstrip("#"), wait_until="domcontentloaded", timeout=45_000)
        page.wait_for_function(
            "() => /ET$/.test((document.getElementById('c-updated')"
            " || {}).textContent || '')", timeout=90_000)
        page.wait_for_timeout(2_000)          # let the rest of that refresh land

        print(f"{URL}\n")
        # A closed <details> has no text and no size, so every fold on the page (the nine sections and the folds the
        # script builds inside them) is opened first, and the page is given one refresh to draw what the open sections
        # read (a route read once a minute while its section is closed is read at the next poll once it is open).
        page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")
        page.evaluate("() => { window.__verify_ui_round = refreshEnded; }")
        page.wait_for_function("() => refreshEnded > window.__verify_ui_round && refreshing === false", timeout=90_000)
        page.wait_for_timeout(1_000)
        where = page.evaluate("""() => {
          const o = {};
          for (const el of document.querySelectorAll('[id]')) {
            const sec = el.closest('details.sec');
            o[el.id] = sec ? sec.id : (el.closest('header') ? 'header'
              : (el.closest('#attention') ? 'attention' : 'outside'));
          }
          return o; }""")
        by_tab: dict[str, list] = {t: [] for t in TABS}
        by_tab["header"] = []
        by_tab["attention"] = []
        seen = set()
        for label, eid, may_be_empty in PANELS + HOME_AND_GRAPHS:
            if eid in seen:
                continue
            seen.add(eid)
            by_tab.setdefault(where.get(eid, "missing"), []).append((label, eid, may_be_empty))
        for label, eid, _e in by_tab.get("missing", []):
            print(f"{label:<24}{eid:<16}{'--':>7}  ** ELEMENT MISSING **")
            missing += 1
        # A row in no group this script visits (outside the header, the always-visible block and every section) is a
        # failure and not a silent skip: it used to be dropped without a word.
        for label, eid, _e in by_tab.get("outside", []):
            print(f"{label:<24}{eid:<16}{'--':>7}  ** NOT CHECKED: in no group this script visits **")
            missing += 1

        for tab in ("header", "attention", *TABS):
            shown = page.evaluate(
                "(t) => { const p = document.getElementById(t);"
                " return p && p.tagName === 'DETAILS' ? (p.open ? 'open' : 'closed') : t; }", tab)
            print(f"\n== {tab} ==  section: {shown}")
            print(f"{'panel':<24}{'id':<16}{'chars':>7}  state")
            print("-" * 66)
            if tab in TABS and shown != "open":
                print("** THE SECTION DID NOT OPEN **")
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
                    checked += 1
                elif may_be_empty and n == 0:
                    print(f"{label:<24}{eid:<16}{n:>7}  empty (allowed)")
                    empty_ok += 1
                    checked += 1
                else:
                    print(f"{label:<24}{eid:<16}{n:>7}  ** {'BLANK' if visible else 'NOT VISIBLE'} **")
                    missing += 1
            if tab == "sec-trades":
                # CAPITAL-UI. The Running balance column exists, and every capital row is drawn
                # in its own colours: a deposit in the P&L classes (.pos/.neg) would read as a
                # winning trade, which is the one thing money added must never be.
                cols = page.evaluate("""() => [...document.querySelectorAll('#sec-trades table.stick thead th')]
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
                # UI-8 step 1: only two charts survive the Graphs-tab cut, folded in here
                # (equity curve, TSLA intraday) -- both at full size, both always present.
                figs = page.evaluate("""() => [...document.querySelectorAll('#sec-trades figure.chart')]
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
                if len(figs) != 2:
                    print(f"** {len(figs)} charts in Trades and results, expected exactly 2 (equity, TSLA) **")
                    missing += 1
            if SHOTS is not None and tab == TABS[-1]:
                SHOTS.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(SHOTS / "page.png"), full_page=True)

        title = page.title()
        browser.close()

    print("-" * 66)
    print(f"title: {title!r}")
    rows = len({eid for _l, eid, _e in PANELS + HOME_AND_GRAPHS})
    print(f"{filled} rendered, {empty_ok} legitimately empty, {missing} broken")
    print(f"checked {checked} of {rows} rows")
    if checked < rows:
        print("** FEWER ROWS WERE CHECKED THAN THE LIST HOLDS: a check that saw nothing is a failure **")
    if errors:
        print(f"\n{len(errors)} JavaScript error(s):")
        for e in errors[:10]:
            print(f"  {e[:160]}")
    else:
        print("\nno JavaScript errors")
    return 1 if (missing or errors or checked < rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
