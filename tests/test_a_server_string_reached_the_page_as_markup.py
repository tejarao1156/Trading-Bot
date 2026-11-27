"""P3-1 (W3-PAGE, 21 Nov 2026): the class-wide guard. A server string drawn as markup fails the build.

`tests/test_dashboard_render.py::test_no_server_authored_string_reaches_innerhtml_unescaped` is a list of field
NAMES. A new field, a variable named `x`, a `whyList` value or a class attribute is not on it, and seven sinks went
unseen (`tests/test_p3_page_escaping.py` names each). This test does not look at names. It puts a hostile prefix on
EVERY string leaf of the fixture routes, lets the page's own `refresh()` draw every panel of the four tabs in node
(`currentTab` is null in the harness, so `want()` is true for every tab), and fails when an element holds the
hostile tag as a tag. The tag that is escaped (`&lt;img`) is counted too: a canary that the fixtures reach enough
panels, so an empty fixture cannot pass.

**The proposal panels (fix round, F1 of the review).** The first version served the LLM Council tab empty, so a removed
`esc()` on a review id, a model id or a demotion reason passed all 120 tests. D12 (25 Nov 2026) removed that tab and its
three routes with the model layer; the Shadow tab's proposal panels (the parameter proposals, the shadow auto-promotion
audit trail and the drive's earn-back readiness) are what is left of it. `proposal_routes()` serves a row to each of them,
the hostile run covers them, and a second run puts the hostile prefix on the KEYS of the maps the page iterates (the
demotions, the removed strategies). The canary lists the element ids of those panels.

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

# The Shadow tab's proposal panels. Each must hold the hostile string as text.
PROPOSAL_ELEMENTS = ("parameter-proposals", "shadow-auto-promotions", "drive-earn-back")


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
    r.update(proposal_routes())
    # Layout C, fix round 1 (S4 of the review of 26 Nov 2026): the Why line draws the long-term gate's strings, and no fixture served the gate.
    bl = dict(r.get("/api/blockers") or {})
    bl.update({"market_open": True, "long_term_gate": {"available": True, "rules": [
        {"rule_code": "R14", "plain": "buying power", "today": 4,
         "newest": {"as_of": "2026-11-26T15:28:00-05:00", "names_long_term": True}}]}})
    r["/api/blockers"] = bl
    return r


def proposal_routes() -> dict:
    """A row for every proposal panel of the Shadow tab, shaped as the page reads it (never the empty answer).

    The values are strings where the page draws them as text (a setting's value is a number on the wire; here it is a
    string so that the hostile prefix lands in it, which is what a future change that serves one would do)."""
    return {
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
    }


def with_hostile_map_keys(routes_: dict) -> dict:
    """The proposal routes with the hostile prefix on the KEYS the page iterates: demotion names, removed strategies."""
    out = dict(routes_)
    params = dict(out["/api/parameter_proposals"])
    params["demotions"] = {HOSTILE + k: v for k, v in params["demotions"].items()}
    params["hidden_removed"] = {HOSTILE + k: v for k, v in params["hidden_removed"].items()}
    out["/api/parameter_proposals"] = params
    return out


def with_hostile_tier_keys(routes_: dict) -> dict:
    """The status route with the hostile prefix on the KEYS of `strategy_tiers.tiers`: the strategies section line draws them."""
    out = dict(routes_)
    st = dict(out["/api/status"])
    tiers = dict(st["strategy_tiers"])
    tiers["tiers"] = {HOSTILE + k: v for k, v in tiers["tiers"].items()}
    st["strategy_tiers"] = tiers
    out["/api/status"] = st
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


# ============================================================================== the proposal panels (F1)
def test_a_proposal_string_reached_the_page_as_markup(tmp_path):
    """Setting values, demotion reasons, reasons and applied rows: each drawn from a hostile value, none as a tag."""
    found = _run(tmp_path, hostile(routes()))["found"]
    as_tag = sorted(id_ for id_, n in found.items() if n["tag"] and id_ in PROPOSAL_ELEMENTS)
    assert not as_tag, f"the proposal panels hold a server string as markup: {as_tag}"
    for id_ in PROPOSAL_ELEMENTS:
        assert id_ in found and found[id_]["text"], f"the hostile run no longer draws #{id_}, so the guard cannot see it"


def test_a_proposal_map_key_reached_the_page_as_markup(tmp_path):
    """The page iterates the keys of `demotions` and `hidden_removed` and draws them."""
    found = _run(tmp_path, hostile(with_hostile_map_keys(routes())))["found"]
    as_tag = sorted(id_ for id_, n in found.items() if n["tag"] and id_ in PROPOSAL_ELEMENTS)
    assert not as_tag, f"a map key reached the proposal panels as markup: {as_tag}"
