"""P3-1 (W3-PAGE, 21 Nov 2026): the class-wide guard. A server string drawn as markup fails the build.

`tests/test_dashboard_render.py::test_no_server_authored_string_reaches_innerhtml_unescaped` is a list of field
NAMES. A new field, a variable named `x`, a `whyList` value or a class attribute is not on it, and seven sinks went
unseen (`tests/test_p3_page_escaping.py` names each). This test does not look at names. It puts a hostile prefix on
EVERY string leaf of the fixture routes, lets the page's own `refresh()` draw every panel of the four tabs in node
(`currentTab` is null in the harness, so `want()` is true for every tab), and fails when an element holds the
hostile tag as a tag. The tag that is escaped (`&lt;img`) is counted too: a canary that the fixtures reach enough
panels, so an empty fixture cannot pass.

**The LLM Council tab (fix round, F1 of the review).** The first version served that tab empty (`entries: null`, the
daily review unavailable, no console rows, no proposals), so a removed `esc()` on the review id, a model id, the
daily-review category or a demotion reason passed all 120 tests (the review's mutants M12 to M15). That tab draws
model text, which section 3 of CLAUDE.md never trusts. `council_routes()` now serves a row to each of its panels, the
hostile run covers them, and a second run puts the hostile prefix on the KEYS of the maps the page iterates (the
strategies, the demotions, the removed strategies). The canary lists the element ids of those panels.

Limit, said plainly: a field that the fixtures do not carry is not tested. The fixtures are the old API's real
routes (`tests/fixtures/dashboard_api_pre_ui7.json`), the mid-session overlay of `tests/ui7_routes.py` and
`council_routes()` below. A sink behind a payload that no fixture serves is covered only by its own test in
`tests/test_p3_page_escaping.py`. A number-typed field drawn raw (the review's F5: 94 fields, all served as numbers by
Python) is not found by this run either: the hostile prefix goes on strings only.
"""
from __future__ import annotations

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.ui7_routes import in_session_routes
from tests.ui7_support import position

HOSTILE = "<img src=x onerror=window.__pwned=1>"

# The fewest escaped copies of the hostile string that one refresh must put on the page. The first run drew 38
# elements that held it as text; 25 leaves room for a panel that is later cut without hiding an empty fixture.
CANARY_MIN_ELEMENTS = 25

# The panels of the LLM Council tab and the Shadow tab's proposal panels. Each must hold the hostile string as text.
COUNCIL_ELEMENTS = ("llm-rows", "dr-rows", "lc-rows", "lc-history-rows", "parameter-proposals",
                    "shadow-auto-promotions", "drive-earn-back")


def hostile(value):
    """The same JSON with the hostile tag in front of every string leaf. Keys are left alone: the page reads them."""
    if isinstance(value, str):
        return HOSTILE + value
    if isinstance(value, list):
        return [hostile(v) for v in value]
    if isinstance(value, dict):
        return {k: hostile(v) for k, v in value.items()}
    return value


def routes() -> dict:
    """The routes of the real-browser tab test (`routes_for_the_tabs`), built here so this file needs no browser."""
    r = in_session_routes()
    r.update({"/api/pnl": S.pnl(), "/api/trades": S.trades_payload(S.standard_trades()),
              "/api/drawdown": S.drawdown(), "/api/money_confidence": S.money_conf(),
              "/api/webull": S.webull_ok(), "/api/intraday": S.intraday(),
              "/api/positions": [position(), position("TSLA261002C00360000", mark=1.1)]})
    r.update(council_routes())
    return r


def _answer() -> dict:
    """One model's own answer, with every field `llmRowHtml` and `drAnswerHtml` read."""
    return {"model_id": "vendor/model-1", "verdict": "OBJECTS", "category": "overfitting", "severity": "high",
            "reason": "the sample is thin",
            "evidence_strength": "weak", "evidence_confidence": "low", "evidence_reason": "three trades",
            "overfit_risk": "high", "overfit_confidence": "low", "overfit_reason": "one parameter, one week",
            "conflict_check": "clash", "conflict_confidence": "low", "conflict_reason": "R6 says otherwise",
            "magnitude_check": "large", "magnitude_confidence": "low", "magnitude_reason": "step is 10 percent"}


def _question() -> dict:
    return {"asked": True, "verdict": "OBJECTS", "panel_asked": 3, "panel_answered": 2, "all_answers": [_answer()]}


def council_routes(*, strategy: str = "macd_rsi") -> dict:
    """A row for every panel of the LLM Council tab, shaped as the page reads it (never the empty answer).

    The values are strings where the page draws them as text (a setting's value is a number on the wire; here it is a
    string so that the hostile prefix lands in it, which is what a future change that serves one would do)."""
    return {
        "/api/llm_council": {
            "available": True, "written_at": "2026-11-20T21:00:00+00:00", "written_age_s": 5.0,
            "entries": [{"review_id": "r-2026-11-20-1", "strategy": strategy, "key": "macd_rsi_rsi_low",
                         "current_value": "45", "proposed_value": "44.3", "pct_of_range": 1.5, "direction": "down",
                         "verdict": "OBJECTS", "panel_answered": 2, "panel_asked": 3,
                         "reviewed_at": "2026-11-20T21:00:00+00:00", "all_answers": [_answer()]}]},
        "/api/daily_review": {
            "available": True, "written_at": "2026-11-20T21:00:00+00:00", "written_age_s": 5.0,
            "tokens": {"today_input_tokens": 10, "today_output_tokens": 5,
                       "trailing_7_day_input_tokens": 70, "trailing_7_day_output_tokens": 35},
            "days": [{"market_date": "2026-11-20",
                      "strategies": [{"strategy": strategy, "trades_today": 2, "trades_question": _question(),
                                      "funnel_question": _question()}]}]},
        "/api/llm_console": {
            "available": True,
            "gate": {"market_date": "2026-11-20", "step": "done", "last_error": "a model timed out"},
            "strategies": {"long_term": {
                "days": [{"market_date": "2026-11-20", "trades_today": 1, "review": {"trades_question": _question()},
                          "discussion": {"replies": [{"model_id": "vendor/model-2", "text": "the step is too big"}],
                                         "prior_note": "yesterday the same step lost"},
                          "auto_promotions": [{"key": "macd_rsi_rsi_low", "old_value": 45, "new_value": 44.3}]}],
                "proposals": [{"strategy": "long_term", "status": "proposed", "key": "long_term_stop_fraction",
                               "current_value": "0.2", "proposed_value": "0.25", "council_verdict": "agrees"}]}},
            "history": [{"market_date": "2026-11-19", "daily_review_status": "ok", "council_status": "failed",
                         "daily_review_from_board": True, "council_from_board": False}]},
        "/api/parameter_proposals": {
            "available": True,
            "demotions": {"macd_rsi": {"verdict": "eliminate", "independent_n": 3,
                                       "reasons": ["too few independent trades", "negative net"]}},
            "proposals": [{"strategy": "macd_rsi", "key": "macd_rsi_rsi_low", "status": "proposed",
                           "current_value": "45", "proposed_value": "44.3", "measured_target": "44.1",
                           "independent_n": "4"},
                          {"strategy": "opening_drive", "key": "opening_drive_move_threshold",
                           "status": "insufficient", "reason": "no measured-target method"}],
            "hidden_removed": {"strategy_space": 3}},
        "/api/shadow_auto_promotions": {
            "available": True,
            "promotions": [{"applied_at": "2026-11-20T21:00:00+00:00", "strategy": "macd_rsi",
                            "key": "macd_rsi_rsi_low", "old_value": "45", "new_value": "44.3",
                            "independent_n": "5"}]},
        "/api/drive_earn_back": {
            "available": True, "eligible": False, "trades": 3, "trading_days": 1, "win_rate": 0.5,
            "avg_pnl_dollars": 1.0, "override_active": False, "reasons": ["need 30 trades"]},
        "/api/model_proposed_books": {
            "available": True,
            "proposals": [{"book_id": "model-book-1", "status": "rejected", "rejection_reason": "bounds"}]},
    }


def with_hostile_map_keys(routes_: dict) -> dict:
    """The council routes with the hostile prefix on the KEYS the page iterates: strategy names, demotion names."""
    out = dict(routes_)
    console = dict(out["/api/llm_console"])
    console["strategies"] = {HOSTILE + k: v for k, v in console["strategies"].items()}
    out["/api/llm_console"] = console
    params = dict(out["/api/parameter_proposals"])
    params["demotions"] = {HOSTILE + k: v for k, v in params["demotions"].items()}
    params["hidden_removed"] = {HOSTILE + k: v for k, v in params["hidden_removed"].items()}
    out["/api/parameter_proposals"] = params
    return out


def _run(tmp_path, routes_: dict, *, want_html=()) -> dict:
    """One real `refresh()` over `routes_`; the hostile tag counted as a tag and as text in every element."""
    body = f"""__responses={js(routes_)};
await refresh();
await __settle();
const found={{}};
for (const id of Object.keys(__els)) {{
  const html=String(__els[id].innerHTML||"").toLowerCase();
  const asTag=(html.match(/<img src=x/g)||[]).length;
  const asText=(html.match(/&lt;img src=x/g)||[]).length;
  if (asTag||asText) found[id]={{tag:asTag, text:asText}};
}}
const html={{}};
for (const id of {js(list(want_html))}) html[id]=String(__els[id].innerHTML||"");
__out={{found, html}};"""
    return run_page(body, tmp_path=tmp_path)


def _drawn(tmp_path) -> dict:
    return _run(tmp_path, hostile(routes()))["found"]


def test_a_server_string_reached_the_page_as_markup(tmp_path):
    found = _drawn(tmp_path)
    as_tag = sorted(id_ for id_, n in found.items() if n["tag"])
    assert not as_tag, f"these elements hold a server string as markup: {as_tag}"


def test_the_hostile_run_reached_enough_panels_to_mean_something(tmp_path):
    """The canary: if the fixtures stopped reaching the panels, the test above would pass for the wrong reason."""
    found = _drawn(tmp_path)
    as_text = [id_ for id_, n in found.items() if n["text"]]
    assert len(as_text) >= CANARY_MIN_ELEMENTS, (len(as_text), sorted(as_text))
    for id_ in ("trades", "lab", "accnotes", "health", "cycles", "days", "features"):
        assert id_ in found, f"the hostile run no longer draws #{id_}, so the guard cannot see it"


# ============================================================================== the LLM Council tab (F1)
def test_a_council_string_reached_the_page_as_markup(tmp_path):
    """Model id, category, severity, reasons, review id, demotion reasons, console replies, history days: each drawn
    from a hostile value, none as a tag. The review's mutants M12 (`esc()` off `e.review_id`), M13 (off the daily
    review's `a.category`), M14 (off the demotion `reasons`) and M15 (off the council answer's `model_id`) passed the
    first version of this guard."""
    found = _run(tmp_path, hostile(routes()))["found"]
    as_tag = sorted(id_ for id_, n in found.items() if n["tag"] and id_ in COUNCIL_ELEMENTS)
    assert not as_tag, f"the council panels hold a server string as markup: {as_tag}"
    for id_ in COUNCIL_ELEMENTS:
        assert id_ in found and found[id_]["text"], f"the hostile run no longer draws #{id_}, so the guard cannot see it"


def test_a_council_button_attribute_reached_the_page_as_markup(tmp_path):
    """The Apply and Reject buttons draw the setting key into `data-key` and into an id. Only a `long_term` proposal
    that is still `proposed` and carries a council verdict draws them, so the enum words stay clean here and every
    other string stays hostile."""
    served = hostile(routes())
    row = served["/api/llm_console"]["strategies"]["long_term"]["proposals"][0]
    row["strategy"], row["status"] = "long_term", "proposed"
    out = _run(tmp_path, served, want_html=("lc-rows",))
    assert 'data-action="apply"' in out["html"]["lc-rows"], "the premise: the Apply button was drawn"
    assert not out["found"]["lc-rows"]["tag"], "a setting key reached a button attribute as a tag"
    assert out["found"]["lc-rows"]["text"]


def test_a_council_map_key_reached_the_page_as_markup(tmp_path):
    """The page iterates the keys of `strategies`, `demotions` and `hidden_removed` and draws them."""
    found = _run(tmp_path, hostile(with_hostile_map_keys(routes())))["found"]
    as_tag = sorted(id_ for id_, n in found.items() if n["tag"] and id_ in COUNCIL_ELEMENTS)
    assert not as_tag, f"a map key reached the council panels as markup: {as_tag}"
