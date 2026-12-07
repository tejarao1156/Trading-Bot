"""U2 (7 Dec 2026): the "Why no trade" section did not list the F2 entry gate.

On 7 Dec 2026 the F2 gate (``long_term_entry_gate`` ``multi_tf``, the operator's 1-, 5- and 15-minute rule) refused ``long_term``
once a cycle: 46 rows of the rule code ``LONG_TERM_F2_GATE`` in the ``rejection`` table by 10:16 ET. ``/api/blockers`` ->
``long_term_gate.rules`` listed only the risk rules R6, R14, R15, R20, R21, R22 and R23, so the page's block "Why long_term did
not buy" and the one-line summary under the section title showed an older refusal (the newest R-rule one, of 3 Dec) while the gate
that decided the day showed only in the Logs section.

The fix is on the server: the gate's code is listed first (it decides before the risk rules). A PASS of the gate is also written as
a row of that code ("F2 gate: passed (...)"); it is not a refusal, so it is not counted and is never "the newest refusal". The page
code is generic and draws what the server lists, through ``esc()``.

The refusal texts come from the real gate module's own ``_note`` and ``NOTE_PREFIX``, never typed here (docs/LESSONS.md, 20 Nov 2026).
"""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.paper_trading.compute import long_term_entry_gate as gate
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_rejection
from tbot.web import api
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

F2 = "LONG_TERM_F2_GATE"
AT = dt.datetime(2026, 12, 7, 10, 16, tzinfo=ET)


def _refusal(reason: str = "tf1_fail:macd", extra: str = "t 10:16 put, move -2.44%, 1m x:macd, 5m ok, 15m ok") -> str:
    """The text the engine records: ``long_term: `` and the gate's own note."""
    return "long_term: " + gate._note(reason, None, AT, extra)


def _pass() -> str:
    return "long_term: " + gate._note("passed", None, AT, "passing cycle 1 of the day, first at 10:16")


def _state(tmp_path, rows) -> DashboardState:
    """``rows`` is a list of (minutes ago, rule code, detail)."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    now = dt.datetime.now(dt.UTC)
    for ago, code, detail in rows:
        assert record_rejection(conn, as_of=now - dt.timedelta(minutes=ago), rule_code=code, detail=detail)
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)
    state.record_cycle(CycleResult(at=dt.datetime.now(ET), level=Level.L4_FULL, market_open=True))
    return state


def _served(tmp_path, rows) -> dict:
    state = _state(tmp_path, rows)
    try:
        r = TestClient(create_app(state)).get("/api/blockers")
        assert r.status_code == 200
        return r.json()
    finally:
        state.conn.close()


def _rule(body: dict, code: str) -> dict:
    by = {r["rule_code"]: r for r in body["long_term_gate"]["rules"]}
    assert code in by, f"{code} is not in the long_term gate the page is served: {sorted(by)}"
    return by[code]


def _line(tmp_path, body: dict) -> list:
    return run_page(f"__out=SEC_LINE.why({{bl:{js(body)}}});", tmp_path=tmp_path)


def _drawn(tmp_path, body: dict) -> str:
    return run_page(f"renderBlockers({js(body)}); __out=__els['blockers'].innerHTML;", tmp_path=tmp_path)


# ====================================================================================== the mistake
def test_the_f2_gate_refusals_were_not_in_the_long_term_gate_the_page_is_served(tmp_path):
    rows = [(3, F2, _refusal("tf1_fail:above_vwap")), (2, F2, _refusal("tf1_fail:macd")), (1, F2, _refusal("tf5_fail:macd"))]
    body = _served(tmp_path, rows)
    f2 = _rule(body, F2)
    assert f2["today"] == 3 and f2["today_naming_long_term"] == 3, f2
    assert f2["newest"]["detail"] == _refusal("tf5_fail:macd")
    assert f2["newest"]["names_long_term"] is True
    assert "F2" in (f2["plain"] or ""), f2["plain"]


def test_the_gate_that_decides_first_was_listed_after_the_risk_rules(tmp_path):
    body = _served(tmp_path, [(1, F2, _refusal())])
    codes = [r["rule_code"] for r in body["long_term_gate"]["rules"]]
    assert codes[0] == F2, f"the entry gate decides before the risk rules and is listed first: {codes}"
    assert {"R6", "R14", "R15", "R20", "R21", "R22", "R23"} <= set(codes), codes


def test_a_pass_of_the_gate_was_counted_as_a_refusal(tmp_path):
    """A pass is written as a row of the same code (``F2 gate: passed (...)``). It is not a refusal: it is not counted and a pass
    newer than a refusal is not "the newest refusal"."""
    rows = [(5, F2, _refusal()), (4, F2, _refusal("tf5_fail:macd")), (3, F2, _pass()), (1, F2, _pass())]
    f2 = _rule(_served(tmp_path, rows), F2)
    assert f2["today"] == 2, f2
    assert f2["newest"]["detail"] == _refusal("tf5_fail:macd"), f2["newest"]
    assert "passed" not in f2["newest"]["detail"]


def test_a_side_mismatch_after_a_pass_was_not_called_a_pass(tmp_path):
    """The gate can pass its own checks and still say no (``side_mismatch``): that note starts differently and IS a refusal."""
    mismatch = "long_term: " + gate._note("side_mismatch", None, AT, "the rule says down, long_term's own direction read says up")
    f2 = _rule(_served(tmp_path, [(1, F2, mismatch)]), F2)
    assert f2["today"] == 1 and f2["newest"]["detail"] == mismatch, f2


def test_a_day_with_only_passes_was_called_a_day_of_refusals(tmp_path):
    f2 = _rule(_served(tmp_path, [(2, F2, _pass()), (1, F2, _pass())]), F2)
    assert f2["today"] == 0 and f2["newest"] is None, f2


def test_the_summary_line_led_with_an_older_risk_rule_refusal_while_the_gate_refused_today(tmp_path):
    """The section line says the newest refusal over every listed rule. An R14 refusal from earlier must not lead when the F2
    gate refused after it, and the day's count must include the gate."""
    rows = [(3, "R14", "buying power: $41.00 is not enough for a $900.00 contract"),
            (2, F2, _refusal("tf1_fail:macd")), (1, F2, _refusal("tf1_fail:above_vwap"))]
    body = _served(tmp_path, rows)
    text, _cls = _line(tmp_path, body)
    assert F2 in text and "F2 entry gate" in text, text
    assert "R14" not in text.split("·")[0], text
    assert "3 today" in text, text          # the two F2 refusals and the R14 row: the total over every listed rule


def test_the_panel_drew_the_gate_refusal_text(tmp_path):
    body = _served(tmp_path, [(1, F2, _refusal("tf1_fail:macd"))])
    html = _drawn(tmp_path, body)
    assert _refusal("tf1_fail:macd").replace("'", "&#39;") in html or _refusal("tf1_fail:macd") in html, html
    assert "Binding now" not in html, "the news funnel is gone from the page (removal G1): the gate is the only thing the panel lists"
    head = html[:html.index("</div>")]
    assert F2 in head, f"the heading must name the gate it lists: {head}"


def test_an_f2_refusal_of_an_earlier_day_was_counted_as_today(tmp_path):
    rows = [(60 * 30, F2, _refusal()), (1, F2, _refusal("tf5_fail:macd"))]          # one 30 hours ago
    f2 = _rule(_served(tmp_path, rows), F2)
    assert f2["today"] == 1, f2


def test_a_hostile_f2_detail_was_drawn_as_markup(tmp_path):
    hostile = "long_term: F2 gate: tf1_fail:macd (<img src=x onerror=alert(1)> t 10:16)"
    body = _served(tmp_path, [(1, F2, hostile)])
    html = _drawn(tmp_path, body)
    assert "<img" not in html and "&lt;img" in html, html
    text, _cls = _line(tmp_path, body)
    assert "<img" not in text


def test_an_unreadable_ledger_was_drawn_as_no_f2_refusals(tmp_path):
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=None)
    gate_body = TestClient(create_app(state)).get("/api/blockers").json()["long_term_gate"]
    assert gate_body["available"] is False and gate_body["rules"] == []
    text, _cls = _line(tmp_path, {"market_open": True, "long_term_gate": gate_body})
    assert "unknown" in text


def test_a_session_with_no_f2_rows_still_named_the_gate(tmp_path):
    body = _served(tmp_path, [])
    f2 = _rule(body, F2)
    assert f2["today"] == 0 and f2["newest"] is None
    text, _cls = _line(tmp_path, body)
    assert F2 in text and "no refusal" in text, text


# ====================================================================================== pins
def test_the_pass_prefix_drifted_from_the_gate_module():
    """The page module cannot import the gate (a boundary guard), so it holds the prefix of a pass; this pins it to the gate's own
    note and to the review's own classification of the same text."""
    from tbot.research.eod_review import classify_long_term

    assert api.F2_PASS_PREFIX == "long_term: " + gate.NOTE_PREFIX + "passed"
    assert _pass().startswith(api.F2_PASS_PREFIX) and not _refusal().startswith(api.F2_PASS_PREFIX)
    assert classify_long_term(_pass()) == "f2_passed" and classify_long_term(_refusal()) == "f2_gate"
    assert api.F2_GATE_CODE == F2


def test_the_risk_rule_list_was_changed_to_hold_a_synthetic_code():
    """``LONG_TERM_GATE_RULES`` stays the risk rules (another test checks each is a real rule); the entry gate is a separate list."""
    assert F2 not in api.LONG_TERM_GATE_RULES
    assert api.LONG_TERM_GATE_CODES == api.LONG_TERM_GATE_ENTRY_CODES + api.LONG_TERM_GATE_RULES
    assert api.LONG_TERM_GATE_ENTRY_CODES == (F2,)


def test_the_f2_code_the_app_writes_was_not_the_code_the_page_reads():
    from tbot.app import _refusal_code

    assert _refusal_code(_refusal()) == api.F2_GATE_CODE
    assert _refusal_code(_pass()) == api.F2_GATE_CODE        # the pass is a row of the same code: the reason the page filters it


def test_a_hostile_rule_code_or_plain_name_reached_the_section_line_as_markup(tmp_path):
    """The one survived mutant of U2 (m11): the section's summary line draws the newest refusal's rule code and its plain name. Both come from the server
    (the code is a ledger column, the plain name a text of the route); a tag in either must be drawn as text. The detail test above only reaches the
    panel and the first half of the line."""
    hostile = "<img src=x onerror=alert(1)>"
    body = {"market_open": True, "long_term_gate": {"available": True, "market_date": "2026-12-07", "note": None, "rules": [
        {"rule_code": hostile, "plain": hostile, "today": 1, "today_naming_long_term": 1,
         "newest": {"as_of": "2026-12-07T15:16:37+00:00", "age_s": 5.0, "detail": "long_term: F2 gate: tf1_fail:macd", "names_long_term": True}}]}}
    text, _cls = _line(tmp_path, body)
    assert "<img" not in text and text.count("&lt;img") == 2, text
