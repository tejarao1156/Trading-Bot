"""The new page meeting the old API, and one panel's failure meeting the rest (UI-7).

``/`` is ``FileResponse(index.html)``, read from disk on EVERY request. A merge
therefore changes the live page at once while the running process still serves
the OLD API until the restart. Every field UI-7 adds must be optional on the
page, and a panel that cannot draw must say so where it failed instead of
skipping the rest of ``refresh()`` -- the header chips are drawn AFTER the
panels, so one malformed answer used to blank the header, and the chip that
says whether the page is alive with it.

``tests/fixtures/dashboard_api_pre_ui7.json`` is every route's JSON, captured
read-only (GET only) from the live bot after the close on build day, before the
merge. Its ``_provenance`` says when, from where, and that ``positions`` and
``potential.rows`` are empty because the bot was flat.
"""
import re

from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, script_code
from tests.ui7_support import (
    FIXTURE,
    account,
    load_pre_ui7_fixture,
    market,
    run,
    status,
)


def test_the_fixture_says_where_it_came_from():
    import json

    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    prov = doc["_provenance"]
    assert prov["captured_at"] and prov["worktree_head"]
    assert "GET requests only" in prov["captured_from"]
    assert "flat" in prov["note"] and "empty" in prov["note"]
    assert doc["routes"]["/api/positions"] == []
    assert "/api/shadow" not in doc["routes"], "it is the OLD API: no shadow route"
    assert all("__capture_error__" not in v for v in doc["routes"].values()
               if isinstance(v, dict))


def test_the_new_page_against_the_old_api_did_not_blank_every_panel(tmp_path):
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut "cap-week",
    "cap-fwd", "upcoming", "potential" and "t-pot" along with the tabs that held them (the
    Market tab's contract-table detail and the News tab); none of them is drawn by a real
    refresh any more, so none is checked here any more either -- the still-live ids below cover
    the same "one malformed/missing panel must not blank its neighbours" property this test is
    named after."""
    routes = load_pre_ui7_fixture()
    out = run(tmp_path, routes, "Object.fromEntries("
              "['c-live','c-open','c-cal','c-ext','c-chain','c-pnl-day',"
              "'pairasof','positions','top-picks','deskline','refusalwriter',"
              "'daysorphans','floatbasis','account',"
              "'trades','t-trades','refusals','blockers'].map("
              "id=>[id,{t:__els[id].textContent,h:__els[id].innerHTML,"
              "cls:__els[id].className,hidden:__els[id].hidden}]))")
    # Layout C, step 7 (26 Nov 2026): the status chip says "running · paper money · trading: ..." in plain words (was "live").
    assert out["c-live"]["t"].startswith(("running", "starting up", "stopped", "bot not running")), (
        "the header did not get drawn")
    # New blocks say "not served" or keep their old behaviour -- never a bare
    # number, never a "0", never hidden.
    assert "did not answer" in out["top-picks"]["h"]
    assert "not served by this process yet" in out["deskline"]["h"]
    assert "not classified by this process" in out["daysorphans"]["h"]
    assert out["c-cal"]["t"] == "calendar: not checked by this process"
    assert out["c-cal"]["hidden"] is False
    assert "not served by this process yet" in out["floatbasis"]["t"]
    assert "basis label not served by this process yet" in out["account"]["h"]
    assert "not shown" in out["refusalwriter"]["h"], "the missing Today count was hidden"
    # The chain chip keeps the OLD rule, and the extended-hours chip is never hidden.
    assert out["c-ext"]["hidden"] is False
    # The flat book reads as flat because the account said so, not by default.
    assert "Nothing is open right now." in out["positions"]["h"]
    assert out["c-open"]["t"] == "open positions: none"
    # The unified list is /api/trades, which the old process serves.
    assert out["trades"]["h"].count('class="trade') > 0
    assert "closed round trip" in out["t-trades"]["t"]
    # A page that has drawn everything and carries no "failed to draw".
    everything = " ".join(v["h"] + v["t"] for v in out.values())
    assert "failed to draw" not in everything


def test_one_panel_that_threw_blanked_the_header(tmp_path):
    """A panel handed a malformed answer, `/api/shadow` (drawn BEFORE the header code), may not
    stop `c-live` being drawn, and says so where it failed.

    UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05): `/api/potential` was this
    test's other malformed panel, `renderPotential` (it is no longer called from `paint()` at
    all, so it cannot throw there any more; it is left defined, with its own direct unit tests
    elsewhere, e.g. test_the_potential_box_states_what_it_did_not_list in
    test_dashboard_render.py)."""
    routes = {"/api/status": status(), "/api/market": market(),
              "/api/shadow": {"available": True, "by_signal": [None], "definition": 1}}
    out = run(tmp_path, routes,
              "{live:__els['c-live'].textContent, upd:__els['c-updated'].textContent,"
              " sh:__els['top-picks'].innerHTML}")
    assert out["live"].startswith("running"), "one malformed panel blanked the header"        # step 7: "running · ...", was "live"
    assert out["upd"].endswith(" ET")
    assert "failed to draw" in out["sh"]
    assert "TypeError" in out["sh"]


def test_every_ui7_panel_that_threw_left_the_header_and_its_neighbours_drawn(tmp_path):
    """The two panels above cover `potential` and `shadow`. UI-7 also wrapped the
    open-positions chip, the calendar chip, the Account panel and the Signals
    panel in `draw()`; removing any one of those wrappers lets its exception out
    of `refresh()` and blanks everything drawn after it, including `c-live`.

    Where a JSON body can make the renderer throw it is used (`null` entries
    where objects are read); the open-positions chip reads only through `||`
    and `Number()`, so no body can throw it, and its renderer is replaced by one
    that throws, which is what the wrapper exists for."""
    routes = {
        "/api/status": status(), "/api/market": market(),
        "/api/account": account(realised_by_venue=[None]),
        "/api/news": {"fresh_clusters": 0, "window_hours": 24, "filtered_as_old": 0,
                      "social_count": 0, "unscheduled": [], "scheduled": [],
                      "unknown": [], "social": [], "upcoming": [],
                      "calendar": [None]},
        "/api/signals": {"available": True, "signals": [None], "actionable": 0,
                         "threshold": 0.4},
    }
    ids = ["c-live", "c-open", "c-cal", "account", "signals", "c-updated"]
    read = ("Object.fromEntries(" + js(ids) + ".map(i=>[i,{t:__els[i].textContent,"
            "h:__els[i].innerHTML,k:__els[i].className}]))")
    out = run(tmp_path, routes, read,
              pre='renderOpenChip=function(){ throw new RangeError("boom"); };')
    assert out["c-live"]["t"].startswith("running"), "a panel that threw blanked the header"    # step 7: "running · ...", was "live"
    assert out["c-updated"]["t"].endswith(" ET")
    for chip_id in ("c-open", "c-cal"):
        assert out[chip_id]["t"].startswith("this panel failed to draw: "), (
            chip_id, out[chip_id])
        assert "dead" in out[chip_id]["k"].split(), (chip_id, out[chip_id])
    assert out["c-open"]["t"].endswith("RangeError")
    for panel in ("account", "signals"):
        assert "this panel failed to draw: TypeError" in out[panel]["h"], (
            panel, out[panel])


def test_a_chip_that_threw_says_so_in_the_chip(tmp_path):
    out = run_page("""
draw("c-open", ()=>{ throw new RangeError("x"); });
draw("blockers", ()=>{ throw new Error("y"); });
__out={chip:__els['c-open'].textContent, cls:__els['c-open'].className,
        panel:__els['blockers'].innerHTML};""", tmp_path=tmp_path)
    assert out["chip"] == "this panel failed to draw: RangeError" and "dead" in out["cls"]
    assert "this panel failed to draw: Error" in out["panel"]


# UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05): these renderers are left
# defined -- each has its own direct unit tests elsewhere -- but are no longer called from
# `paint()`/`refresh()` at all, so the ids they write to never actually run in a browser either
# (the whole function body is dead code from the page's own point of view, not merely missing
# markup). Excluded by name, not by id, so a renderer that returns to service and still writes
# to a missing id is caught again immediately.
ORPHANED_RENDERERS = (
    "renderBars", "calendarBlock", "renderCostAlt", "renderEventStudy", "renderForecast",
    "renderNewsFeed", "renderNewsToTrade", "renderPotential", "renderPutCall",
    "renderPrecedent", "renderResearchDaily", "renderWatchlist",
)


def test_every_id_the_page_writes_exists_in_the_markup():
    """`tests/page_harness.py`'s `__els` Proxy INVENTS any element id, so a
    renderer writing to a missing id passes in node and throws in a browser."""
    html = INDEX.read_text(encoding="utf-8")
    markup_ids = set(re.findall(r'\bid="([^"]+)"', html))
    code = script_code()
    for name in ORPHANED_RENDERERS:
        code = code.replace(_renderer_source(code, name), "")
    written = set(re.findall(r'\$\(\s*"([A-Za-z0-9_-]+)"\s*\)', code))
    written |= set(re.findall(r'getElementById\(\s*"([A-Za-z0-9_-]+)"\s*\)', code))
    # Dynamic ids the page builds itself (`why-0`, `why-1`, ...) are prefixes.
    missing = sorted(i for i in written if i not in markup_ids and not i.startswith("why-"))
    assert not missing, f"the page writes to ids that are not in the markup: {missing}"
    # "potential-scroll"/"potlearned" (the candidates column) and "calendar" (the News tab)
    # were cut with their tabs in the same redesign; they are no longer must-exist ids.
    for new in ("pair", "pairasof", "t-pos", "positions-scroll",
                "c-open", "c-cal", "deskline", "daysorphans", "top-picks",
                "t-shadow", "shadownote", "shadowstatus", "refusalwriter",
                "floatbasis"):
        assert f'id="{new}"' in html, new
    for gone in ("closed", "rejections", "potential-scroll", "calendar"):
        assert f'id="{gone}"' not in html, gone


def _renderer_source(code: str, name: str) -> str:
    """The text of one top-level page function, from its ``function name(`` to
    the next top-level ``function``. A key is a reader's only if it is read IN
    the function that draws that route, not merely somewhere on the page."""
    starts = [(m.start(), m.group(1)) for m in
              re.finditer(r"(?m)^(?:async\s+)?function\s+(\w+)", code)]
    for i, (pos, fn) in enumerate(starts):
        if fn == name:
            end = starts[i + 1][0] if i + 1 < len(starts) else len(code)
            return code[pos:end]
    raise AssertionError(f"the page has no top-level function {name!r}")


def test_every_key_ui7_adds_has_a_reader_in_the_page():
    """A served key nobody reads is the repository's own named failure.

    The first version of this guard matched each key as a bare WORD anywhere in
    the script, which ``today``, ``line``, ``label``, ``source`` and ``basis``
    satisfy from unrelated code, and which ``provenance`` satisfied from the
    sentence "provenance not recorded" -- while the shadow panel printed a
    constant instead of the served field. So: comments stripped (a comment is not
    a reader), and each key must be PROPERTY-READ (``.key`` or ``["key"]``) inside
    the function that draws its route, named below. A key a shared helper reads
    is listed with the helper."""
    code = script_code()
    # route -> {renderer function(s) -> keys read there}. Most keys are read as
    # `.key`; the few that need a receiver to be told from a homonym elsewhere
    # on the page are given as (key, regex).
    readers = {
        "/api/positions": {("renderPositions",): ["dte"]},
        "/api/potential": {("renderPositions", "pairCaption"): ["cycle_at"]},
        "/api/quote": {("renderQuote",): ["regular_session_now", "asked", "why"]},
        "/api/account": {("renderAccount",): [
            ("label", r"\bfb\.label\b"), "mandate_basis", "counted"]},
        "/api/pnl": {("orphanBlock",): ["orphan_orders"]},
        "/api/refusals": {("renderRefusals",): [
            "today", "writer", "plain", "unrecorded_checks", "silent", "undated",
            "last_age_s", "by_rule", "today_note"]},
        "/api/signals": {("renderSignals",): ["desk"],
                         ("signalDeskBlock",): [
                             "entries", "line", "age_s", "crash", "cycles_scanned",
                             "oldest_scanned_at"]},
        # UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the News tab's
        # "Known ahead" list, the one reader `confirmed`/`source` had (inline code inside
        # `paint()`, not a separate function the way `calendarBlock`/`renderCalChip` are) --
        # both fields are still served (/api/news.upcoming[].confirmed/.source, proved by
        # test_an_unconfirmed_date_was_listed_as_if_it_were_known in
        # test_the_calendar_warning_had_only_a_log_for_a_reader.py) but no longer read by
        # anything on the page, which is the correctly-named state for a field whose only
        # reader was cut on purpose, not forgotten.
        "/api/news": {("calendarBlock", "renderCalChip"): [
            "calendar", "covered", "warning", "lapse",
            "refuses_new_positions_when_blind"]},
        "/api/contracts": {("ctxCaption", "pairCaption"): [
            "snapshot_ts", "age_at_least_s", "age_is_measured", "stale"]},
        "/api/market": {("chainChip",): ["age_reason"]},
        "/api/shadow": {("renderShadow",): [
            "hold_hours", "flatten_at", "provenance", "definition", "floor",
            "computed_at", "computed_age_s", "last_recorded_at", "last_recorded_age_s",
            "waiting", "due", "overdue", "undatable", "grace_hours", "refused_by_risk",
            "excluded_rows", "excluded_windows", "searched_for", "by_signal",
            ("label", r"\br\.label\b"), "effective_n", "sessions", "verdict",
            "independent_wins", "interval", "unknown", "excluded_degraded",
            "last_graded_at", "last_graded_age_s"]},
        "/api/blockers": {("renderBlockers",): ["verdict", "binding_factor"]},
        "/api/freshness": {("renderPositions",): ["effective_age_s"],
                           ("renderFreshness",): ["basis"]},
        "/api/account.mandate_basis": {("renderAccount",): [
            "real_desk", "counts", "not_counted", "shift", "float_equity", "reserve",
            "fills", "round_trips"]},
    }
    unread = []
    for route, by_fn in readers.items():
        for fns, keys in by_fn.items():
            body = "\n".join(_renderer_source(code, fn) for fn in fns)
            for entry in keys:
                key, pattern = (entry if isinstance(entry, tuple)
                                else (entry, rf"(?:\??\.{re.escape(entry)}\b"
                                             rf"|\[\s*[\"'`]{re.escape(entry)}[\"'`]\s*\])"))
                if not re.search(pattern, body):
                    unread.append(f"{route}:{key} (not read in {'/'.join(fns)})")
    assert not unread, f"served and read by nothing that draws it: {unread}"


def test_the_page_makes_forty_two_reads_per_refresh(tmp_path):
    routes = {**load_pre_ui7_fixture(), "/api/shadow": {"available": True, "by_signal": []},
              "/api/shadow_pnl": {"available": True, "by_signal": []},
              "/api/strategy_boxes": {"available": True, "paper": {}, "shadow": {},
                                     "lab_books": {}},
              "/api/parameter_proposals": {"available": True, "proposals": {},
                                           "demotions": {}},
              "/api/shadow_auto_promotions": {"available": True, "promotions": {}},
              "/api/drive_earn_back": {"available": True, "eligible": False}}
    fetches = run_page(f"""
__responses={js(routes)};
const before=Object.assign({{}}, __fetches);     // the load-time bootstrap's own reads
await refresh();
const made={{}};
for(const k of Object.keys(__fetches)) made[k]=__fetches[k]-(before[k]||0);
__out=made;""", tmp_path=tmp_path)
    # 32 + /api/money_confidence (MC-1) + /api/intraday (UI-3: the Graphs tab's
    # TSLA chart) + /api/exit_arms, /api/cost_alternatives and /api/switches
    # (UI-2b) + /api/event_study (EV-2) + /api/premarket (PM-B) + /api/research_daily
    # (RESEARCH-RUNNER) + /api/macd_rsi (MACD-RSI, the operator's rule on paper) +
    # /api/watch_macd_rsi (the MACD/RSI pages: ONE read for the three symbols) +
    # /api/long_term (LONG-TERM, 27 Oct 2026: one more read, drawn on Home beside MACD/RSI) +
    # /api/strategy_status (the Features tab's strategy/feature catalogue) +
    # (/api/strategies and its STRATEGY-SPACE read removed 12 Nov 2026 along with the strategy
    # itself -- see docs/LAYER-CLEANUP-PLAN-2026-11-12.md, hence 53 to 52 below) +
    # /api/shadow_pnl (SHADOW-PNL, 6 Nov 2026:
    # the Shadow/Learning tab's own today/week/all-time split, read alongside /api/shadow) +
    # /api/strategy_boxes (STRATEGY-BOXES, 6 Nov 2026: one box per strategy -- potential, open,
    # closed, all trades -- drawn on both Paper Trading and Shadow/Learning from this one read) +
    # /api/parameter_proposals (TRADE-LEARNING-LOOP, 7 Nov 2026: parameter-tuning proposals and
    # demotion verdicts, drawn on the Shadow/Learning tab from this one read) +
    # /api/model_proposed_books (audit 2026-11-07 section 3.7: model-proposed Strategy Lab
    # books, active and rejected alike, drawn on the Shadow/Learning tab beside the lab table) +
    # /api/shadow_auto_promotions (SHADOW-AUTO-PROMOTE, 9 Nov 2026: every automatic settings
    # switch-over, drawn on the Shadow/Learning tab beside the parameter proposals it is the
    # automatic half of) +
    # /api/llm_council (the new LLM Council tab: the nightly parameter-council review, one
    # read, drawn only on that tab) + /api/daily_review (DAILY-REVIEW, 9 Nov 2026: the
    # once-a-day, end-of-session per-strategy read-back, drawn in its own panel on the same
    # LLM Council tab, one read); the new Data tab adds no fetch of its own -- it reuses the
    # /api/market read already in the first batch.
    # /api/drive_earn_back (DRIVE-EARN-BACK, 11 Nov 2026: opening_drive's real-trading
    # readiness, drawn in its own panel on the Shadow/Learning tab, one read).
    # /api/llm_console (LLM-CONSOLE, 13 Nov 2026: the per-strategy, per-day merge of the
    # review/discussion boards and the tuning/promotion data above, drawn in its own panel on
    # the same LLM Council tab, one read -- hence 52 to 53 below).
    # /api/rule_loop (LEARNING-LOOP T3.5, 17 Nov 2026: the loop's nightly report and the
    # automatic-pause state, one read, drawn by the Shadow/Learning panel and by the global
    # strip's failure banner -- hence 53 to 54 below).
    # /api/all_trades (ALL-TRADES, item 17, 18 Nov 2026: every trade made or would-have-made,
    # one read as D.atr, drawn twice: long_term on Paper Trading, every other strategy on
    # Shadow/Learning -- hence 54 to 55 below).
    # Navigation adds none: every tab draws from these same reads.
    # D12 (25 Nov 2026): five reads went with the model layer (/api/model_proposed_books, /api/llm_council,
    # /api/daily_review, /api/llm_console and /api/router), hence 55 to 50.
    # Layout C, group 1, step 8 (26 Nov 2026, his answer 9: "Stop the 8 unused data reads: yes"): eight reads went (contracts, regime,
    # forecast, watchlist, precedent, cost_alternatives, event_study, research_daily), because no panel draws them: 50 to 42.
    assert sum(fetches.values()) == 42, sorted(fetches.items())
    for stopped in ("/api/contracts", "/api/regime", "/api/forecast", "/api/watchlist", "/api/precedent", "/api/cost_alternatives",
                    "/api/event_study", "/api/research_daily"):
        assert stopped not in fetches, f"the page reads {stopped} again"
    for path in ("/api/exit_arms", "/api/switches",
                 "/api/premarket", "/api/macd_rsi",
                 "/api/watch_macd_rsi", "/api/long_term", "/api/strategy_status",
                 "/api/shadow_pnl", "/api/strategy_boxes",
                 "/api/parameter_proposals",
                 "/api/shadow_auto_promotions",
                 "/api/drive_earn_back", "/api/rule_loop"):
        assert fetches[path] == 1, path
    assert fetches["/api/intraday"] == 1
    assert fetches["/api/money_confidence"] == 1
    assert "/api/closed" not in fetches and "/api/rejections" not in fetches
    assert fetches["/api/shadow"] == 1 and fetches["/api/potential"] == 1
    assert fetches["/api/freshness"] == 1 and fetches["/api/trades"] == 1


def test_the_potential_fetch_asks_for_the_depth_and_the_trades_fetch_for_two_hundred():
    code = script_code()
    assert 'get("/api/data/potential?limit=400")' in code
    assert 'get("/api/data/trades?limit=200")' in code


def test_a_lone_pair_region_survives_no_other_panel_answering(tmp_path):
    """Everything dead except status: the header, the region and the captions all
    say what they cannot read, and nothing throws.

    UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the candidates
    ("what it is looking at") column beside open positions; `#potential` is no longer drawn by
    a real refresh (see test_the_candidates_column_and_its_held_row_exception_are_cut in
    test_open_positions_and_candidates_side_by_side.py), so only the surviving "open positions"
    half is checked here now.
    """
    out = run(tmp_path, {"/api/status": status()},
              "{pos:__els['positions'].innerHTML, cap:__els['pairasof'].textContent,"
              " capcls:__els['pairasof'].className, open:__els['c-open'].textContent}")
    assert "did not answer" in out["pos"]
    assert "/api/market did not answer" in out["cap"]
    assert "warn" in out["capcls"]
    assert "no reading" in out["open"]
