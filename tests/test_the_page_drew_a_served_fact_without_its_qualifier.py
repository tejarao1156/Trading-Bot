"""The page drew a number and dropped the fact that qualifies it.

BLIND-RUN-BCD-W5, dashboard survivors 20-28, 33-38, 40 and 41. Each one is a
field the API already served -- a capability ceiling, a fill basis, a mirror
reading, a residual, a provenance tier, a halt that is switched off, a time
zone -- that never reached the operator, so the number beside it read as more
than it was. Every test runs the served script in node and asserts on what it
drew; none greps the page.
"""
import ast
import pathlib

from tests.page_harness import js, run_page
from tests.test_dashboard_render import script_source, strip_comments

ROOT = pathlib.Path(__file__).resolve().parents[1]
API = ROOT / "src" / "tbot" / "web" / "api.py"

STATUS = {"live": True, "run_state": "live", "level": "L4", "market_open": True,
          "dry_run": False, "heartbeat_age_s": 3}


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ---------------------------------------------------------------- 20: header
def test_the_header_said_simulated_fills_while_orders_went_to_webull(tmp_path):
    out = _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)},
  '/api/webull':{{venue:'webull', is_webull:true, connection:'connected'}}}};
await refresh();
__out=__els['c-mode'].textContent;
""")
    assert "simulated" not in out, "orders routed to Webull were labelled simulated"
    assert "webull" in out.lower()


def test_the_header_names_the_simulator_when_the_simulator_fills(tmp_path):
    """The other direction: the in-process venue is named -- and since G-D1 it
    is a red ALARM, never a quiet "simulated fills (...)". Trades execute at
    Webull paper or not at all, so a desk whose venue is anything else is a fault
    the header must shout, not describe."""
    out = _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)},
  '/api/webull':{{venue:'simulator', is_webull:false}}}};
await refresh();
__out={{text:__els['c-mode'].textContent, cls:__els['c-mode'].className}};
""")
    assert "simulator" in out["text"] and "NOT WEBULL" in out["text"]
    assert "simulated fills" not in out["text"]
    assert "dead" in out["cls"]


def test_the_header_does_not_guess_a_venue_nobody_named(tmp_path):
    out = _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)}}};
await refresh();
__out=__els['c-mode'].textContent;
""")
    assert "simulated" not in out and "unknown" in out


# ------------------------------------------------ 21: the capability ceiling
CARD = {"headline": "H", "band": "act", "confidence": 0.8,
        "confidence_after_ceiling": 0.0, "event_class": "X", "source_count": 2,
        "age_s": 60, "action": "buy", "blockers": [], "history": None}


def test_a_news_card_capped_to_zero_by_the_level_was_drawn_as_actionable(tmp_path):
    out = _run(tmp_path, f"""
const d=newsCard({js(CARD)});
const ok=newsCard({js({**CARD, "confidence_after_ceiling": 0.8})});
__out={{cls:d.className, html:d.innerHTML, okCls:ok.className}};
""")
    assert "act" not in out["cls"].split(), \
        "a story the level caps at 0% kept its act styling"
    assert "capped" in out["html"] and "0%" in out["html"]
    assert "act" in out["okCls"].split(), "an uncapped story lost its styling"


def test_the_news_header_says_the_level_is_capping_every_rating():
    """Retired, not deleted blind: this used to prove the "Breaking news" heading
    (`#t-news`) said when the capability level was capping every story's confidence. UI-8 step
    1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the News tab's own markup and
    its rendering, which was inline code inside the removed `want("news")` block in `paint()`,
    not a separate function -- there is nothing left on the page to call directly the way
    ctxCaption/calendarBlock/renderPutCall still can be. `/api/news.confidence_ceiling` is
    still served; nothing on the page reads it any more."""
    assert '"t-news"' not in script_source(), "the cut News heading's id should be gone"


# ---------------------------------------------------- 22: what prices a fill
FRESH = {"available": True, "book_age_s": 900, "book_age_at_least_s": 900,
         "book_age_is_measured": False, "book_spot": 350.0,
         "underlying_last": 351.0, "independent_quote": 351.37,
         "spot_disagreement": 0.37, "spot_divergence": 1.0,
         "underlying_last_is_realtime": True, "correction_available": True,
         "correction_refused_because": None, "acting_on": "corrected",
         "fill_basis": "webull prices the fill and the simulator is not in the path",
         "marks": [], "shifted_count": 2, "largest_divergence_dollars": 17.5}


def test_the_fill_basis_and_the_quote_check_were_served_to_nobody(tmp_path):
    out = _run(tmp_path, f"__out=freshSummary({js(FRESH)});")
    assert "webull prices the fill" in out, "fill_basis never reached the page"
    assert "351.37" in out, "the independent quote check is not drawn"
    assert "17.50" in out, "the largest divergence is not drawn"


def test_every_freshness_key_has_a_reader_or_a_stated_reason():
    """Enumerated rather than remembered: a key added to /api/freshness with
    no reader fails here, the way the endpoint-level guard fails for routes."""
    keys = _returned_keys("freshness")
    assert "fill_basis" in keys, "the scan found the wrong function"
    code = strip_comments(script_source())
    not_drawn = {"available": "decides whether the panel renders at all",
                 "marks": "drawn row by row as m.<field> by renderFreshness"}
    orphans = sorted(k for k in keys if k not in not_drawn and f"f.{k}" not in code)
    assert not orphans, f"/api/freshness serves {orphans} and the page reads none"


# ------------------------------------------------------ 23: the mirror
def test_mirror_health_was_computed_served_and_never_shown(tmp_path):
    out = _run(tmp_path, """
renderResilience({running:true, stalled:false, beats:3, idle_s:1, restarts:0,
  recent:[], mirror:{enabled:true, connected:false, last_error:'timeout 900s',
  behind_rows:42, dropped:0}});
const down=__els['resilience'].innerHTML;
renderResilience({running:true, stalled:false, recent:[], mirror:null});
__out={down, none:__els['resilience'].innerHTML};
""")
    assert "mirror" in out["down"] and "disconnected" in out["down"]
    assert "timeout 900s" in out["down"]
    assert "mirror" in out["none"] and "healthy" not in out["none"]


# -------------------------------------------- 24/65: the per-leg residual
def _returned_keys(name: str) -> set[str]:
    """The literal keys of the dict the named function returns last."""
    tree = ast.parse(API.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            found: set[str] = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Dict):
                    found = {k.value for k in sub.value.keys
                             if isinstance(k, ast.Constant)}
            if found:
                return found
    raise AssertionError(f"{name}() is gone from api.py")


def _leg_keys() -> set[str]:
    return _returned_keys("leg")


LEG_NOT_DRAWN = {
    "order_id": "this process's own idempotence key; venue_order_id is the id "
                "an operator can look up at the venue, and that one is drawn",
    "venue": "the round-trip row names both venues and flags a split with "
             "wholly_at_venue",
}


def test_every_leg_field_webull_serves_has_a_reader_in_the_page():
    """One level below the endpoint guard: the residual and the touch were
    served on every leg and read by nothing."""
    code = strip_comments(script_source())
    orphans = sorted(k for k in _leg_keys()
                     if k not in LEG_NOT_DRAWN and f"x.{k}" not in code)
    assert not orphans, f"served per leg and drawn by nothing: {orphans}"


def test_a_leg_residual_is_drawn_and_an_unknown_touch_is_not_a_zero(tmp_path):
    out = _run(tmp_path, """
renderWebull({venue:'webull', connection:'connected', mandate:{}, positions:[],
  trades:[{symbol:'TSLA260918C00380000', net:10, closed_by:'target',
    entry:{side:'buy', quantity:1, limit:1.10, fill:1.00, fees:0.01,
           status:'filled', venue_order_id:'W1', residual_usd:7.25,
           touch_residual_usd:null, touch:null, touch_source:null, touch_gap_s:null},
    exit:{side:'sell', quantity:1, limit:1.40, fill:1.50, fees:0.01,
          status:'filled', venue_order_id:'W2', residual_usd:-3.5,
          touch_residual_usd:4.0, touch:1.46, touch_source:'cboe', touch_gap_s:12}}]});
__out=__els['webulltrades'].innerHTML;
""")
    # Residuals distinct from the trade's own net of 10, so the net cannot
    # satisfy the assertion when the per-leg residual is not drawn.
    assert "+$7.25 vs limit" in out, "the entry residual against the limit is not drawn"
    assert "-$3.50 vs limit" in out, "the exit residual against the limit is not drawn"
    assert "$4" in out and "cboe" in out, "the touch residual is not drawn"
    assert "touch not measured" in out, "an unknown touch reads as nothing"


# ------------------------------------------------ 25: a mixed-tier day
def test_a_session_that_mixes_tiers_is_not_drawn_as_one_coloured_net(tmp_path):
    out = _run(tmp_path, """
renderPnl({available:true, today:null, week:null, all_time:{trades:2},
  sample_floor:30, by_day:[
    {day:'2026-09-22', trades:2, wins:1, gross:-120, fees:5.2, net:-125.2,
     tier:null, tiers:['recorded','simulated']},
    {day:'2026-09-21', trades:1, wins:1, gross:20, fees:1, net:19,
     tier:'recorded', tiers:['recorded']}]});
__out=__els['days'].innerHTML;
""")
    mixed, clean = out.split("</tr>")[:2]
    assert "mixed" in mixed and "recorded+simulated" in mixed
    assert 'class="neg"' not in mixed, "a blended net was coloured as a result"
    assert "recorded" in clean and 'class="pos"' in clean


# ------------------------------------------- 26/27: a cross-venue artifact
def test_a_cross_venue_row_in_the_account_split_is_muted_and_named(tmp_path):
    out = _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)}, '/api/account':{{available:true,
  equity:1000, cash:1000, fees_paid:0, open_positions:0, unpriceable:[],
  friction_today:0, friction_budget:100, realised_by_venue:[
   {{venue:'webull->simulator', trips:1, net:-65.08, simulated:true, cross_venue:true}},
   {{venue:'webull', trips:12, net:169.03, simulated:false, cross_venue:false}}]}}}};
await refresh();
__out=__els['account'].innerHTML;
""")
    cross = out[out.index("webull-&gt;simulator"):]
    cross = cross[:cross.index("</dd>")]
    assert "cross-venue" in cross
    assert 'class="neg"' not in cross, "a cross-venue artifact coloured as a loss"


def test_a_cross_venue_trade_is_muted_and_says_why_it_is_held_apart(tmp_path):
    out = _run(tmp_path, """
renderTrades({available:true, trades:[{occ_symbol:'TSLA260918C00380000',
  venue:'webull->simulator', entry_price:1, exit_price:0.5, held_minutes:30,
  net:-50, gross:-49, fees:1, why_bought:{}, why_sold:{reason:'stop'},
  artifact:'cross_venue', why_held_apart:'opened at webull, closed in the simulator'}]});
__out=__els['trades'].innerHTML;
""")
    first_row = out[:out.index("</tr>")]
    assert 'class="neg"' not in first_row, "an artifact drawn as an ordinary loss"
    assert "held apart" in out and "closed in the simulator" in out


# ------------------------------------------ 28: a halt that is switched off
def test_a_disabled_drawdown_halt_is_not_drawn_as_a_safety_margin(tmp_path):
    out = _run(tmp_path, """
renderDrawdown({available:true, clear_command:'python -m tbot.risk.drawdown --clear',
  float:1000, reserve:0, equity:1000, float_equity:1000, realised_float_equity:1000,
  halt_fraction:0, halt_level:null, distance_to_halt:null, drawdown_fraction:0,
  breached:false, latched:false, armed:false});
__out={note:__els['ddnote'].textContent, bar:__els['ddbar'].style.background};
""")
    assert "Not halted" not in out["note"]
    assert "DISABLED" in out["note"]
    assert out["bar"] != "var(--good)", "a full green bar over no halt at all"


def test_an_enabled_halt_still_reads_not_halted(tmp_path):
    out = _run(tmp_path, """
renderDrawdown({available:true, clear_command:'c', float:1000, reserve:0,
  equity:1000, float_equity:1000, realised_float_equity:1000, halt_fraction:0.8,
  halt_level:200, distance_to_halt:800, drawdown_fraction:0, breached:false,
  latched:false, armed:false});
__out=__els['ddnote'].textContent;
""")
    assert "Not halted" in out and "DISABLED" not in out


# ------------------------------------------ 33: data accuracy age floor
def test_data_accuracy_printed_an_assumed_fifteen_minutes_for_a_book_hours_old(
        tmp_path):
    out = _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)}, '/api/confidence':{{bands:[], formula:'',
  data_accuracy:{{score:0.9, label:'good', staleness_s:900, age_at_least_s:22022,
   staleness_is_measured:false, measured_age_contracts:0, greek_coverage:1,
   quotable_share:1, sources_agreeing:1, tradeable:false, notes:[],
   greeks_from_overlay:0}}}}}};
await refresh();
__out=__els['accuracy'].innerHTML;
""")
    assert "6h" in out, "the floored age is not drawn"
    assert "at least" in out


# -------------------------------------------------- 34/35/36: time zones
def test_the_refusal_log_printed_tomorrows_utc_date_after_eight_pm(tmp_path):
    out = _run(tmp_path, """
renderRefusals({available:true, total:1, rules:[{rule_code:'R6', count:1,
  last_seen:'2026-09-23T01:30:00+00:00', detail:'d'}],
  recent:[{as_of:'2026-09-23T01:30:00+00:00', rule_code:'R6', detail:'d'}]});
__out={rules:__els['refusals'].innerHTML, recent:__els['refusalrecent'].innerHTML};
""")
    for part in (out["rules"], out["recent"]):
        assert "09-22 21:30 ET" in part, "the refusal is not on the market's date"
        assert "09-23" not in part


def test_restarts_and_the_refresh_clock_are_drawn_in_eastern(tmp_path):
    out = _run(tmp_path, f"""
renderResilience({{running:true, stalled:false, recent:[{{at:'2026-09-23T01:30:00+00:00',
  attempt:1, reason:'r', backoff_s:1}}], mirror:null}});
__responses={{'/api/status':{js(STATUS)}}};
await refresh();
__out={{restarts:__els['restarts'].innerHTML, updated:__els['c-updated'].textContent}};
""")
    assert "21:30:00 ET" in out["restarts"]
    assert out["updated"].endswith(" ET")


def test_a_closed_trade_carries_the_date_it_closed_on(tmp_path):
    out = _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)}, '/api/trades':{{available:true, count:1,
  trades:[{{occ_symbol:'TSLA260918C00380000', quantity:1, venue:'webull',
  entry_price:1.0, exit_price:1.5, gross:5, fees:0.1, net:4.9, held_minutes:20,
  opened_at:'2026-09-17T15:25:12-04:00', closed_at:'2026-09-17T15:45:12-04:00',
  why_bought:{{}}, why_sold:{{}}}}]}}}};
await refresh();
__out=__els['trades'].innerHTML;
""")
    assert "09-17 15:45 ET" in out


# ------------------------------------------- 37: the mandate's realised row
def test_the_webull_box_does_not_call_whole_book_realised_this_venues(tmp_path):
    out = _run(tmp_path, """
renderWebull({venue:'webull', connection:'connected', positions:[], trades:[],
  mandate:{capital:1000, realised:103.95}});
__out=__els['webullmandate'].innerHTML;
""")
    row = out[out.index("Realised"):]
    row = row[:row.index("</dt>")]
    assert "whole book" in row


# ------------------------------------------- 38: the age of a chart read
def test_a_forecast_from_bars_hours_old_says_how_old_they_are(tmp_path):
    out = _run(tmp_path, """
renderForecast({available:true, spot:350, volatility_1m:0.001, horizons:[],
  last_bar_at:'2026-09-22T19:55:00+00:00', last_bar_age_s:36000, stale:true});
__out=__els['fcastnote'].innerHTML;
""")
    assert "15:55 ET" in out and "10h" in out
    assert "stale" in out.lower()


def test_a_chart_read_says_which_bar_it_came_from():
    """Retired, not deleted blind: this used to prove the Market tab's "Chart read" panel
    (`#regime`) named the bar its RSI/MACD reading came from. UI-8 step 1
    (dashboard-and-shadow-learning redesign, 2026-11-05) cut the Market tab's contract-table
    detail, including this panel; its rendering was inline code inside the removed
    `want("market")` block in `paint()`, not a separate function -- there is nothing left on
    the page to call directly. `/api/regime` is still fetched unconditionally (renderBars, the
    other reader of the same payload, is left defined with its own direct unit tests in
    test_bars_panel.py); nothing reads `rg.last_bar_at`/`rg.last_bar_age_s` into a panel any
    more."""
    assert '"regime"' not in script_source(), "the cut Chart-read panel's id should be gone"


# --------------------------------------------------- 40: double escaping
def test_the_precedent_note_was_escaped_twice(tmp_path):
    out = _run(tmp_path, """
renderPrecedent({available:true, summary:'earnings & deliveries <n=3>', classes:[]});
__out=__els['precnote'].textContent;
""")
    assert "earnings & deliveries <n=3>" in out
    assert "&amp;" not in out


# ------------------------------------------- 41: a verdict the page made up
def test_a_learned_rate_from_an_unrelated_tag_is_not_laid_on_a_contract(tmp_path):
    out = _run(tmp_path, """
renderPotential({available:true, threshold:0.4, cap:500, counts:{}, scored:0,
  learned:[{tag:'put_fade', independent:40, ready:true, learned:0.62, text:'t'}],
  learned_ready:1,
  rows:[{symbol:'TSLA260918C00380000', strike:380, right:'C', dte:2, cost:120,
         break_even:0.55, buy:{state:'WAITING', confidence:null, why:'w',
         label:'WAITING'}}]});
__out=__els['potential'].innerHTML;
""")
    assert "62%" not in out, "a put tag's rate was drawn on a call row"
    assert 'class="up"' not in out.split("CALL")[1]
    assert "needs 55%" in out


# ------------------------------------------------ 61: nobody has looked yet
def test_no_cycle_yet_is_not_drawn_as_market_closed(tmp_path):
    out = _run(tmp_path, """
__out={unknown:sessionChip(null, null).text, open:sessionChip(null, true).text,
       shut:sessionChip(null, false).text};
""")
    assert "closed" not in out["unknown"] and "unknown" in out["unknown"]
    assert out["open"] == "market open" and out["shut"] == "market closed"


# ---------------------------------------------------- 3: an unknown lean
def test_a_put_call_box_with_no_measured_volume_does_not_lean_even(tmp_path):
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the Market tab's
    put/call balance panel along with the rest of its contract-table detail; `renderPutCall`
    (nested inside `paint()`, as it always was -- the computation lived inline with the rest of
    the Market-only block it served) is left defined and is called directly here rather than
    through a `refresh()` that no longer draws into `#pcboxes`."""
    out = _run(tmp_path, """
renderPutCall({this_week:{calls:0, puts:0, call_volume:0, put_volume:0,
   put_call_ratio:null, affordable:3, lean:null, volume_unknown:3},
   long_term:null, budget:250});
__out=__els['pcboxes'].innerHTML;
""")
    assert "even" not in out and "null" not in out
    assert "not published" in out
