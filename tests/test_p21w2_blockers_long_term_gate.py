"""P-3 (W2-PAGE, UIS-8, 21 Nov 2026): "What is stopping a trade right now" explained the news funnel and not the
gate the only strategy that places paper orders faces.

`/api/blockers` multiplies news x flow x chart x data and names the smallest. That is the path of the untagged
news candidates; `long_term` takes its direction from the opening-drive move rule and is refused by the risk
rules R6, R14, R15, R20 and R21 (734 refusals on 20 Nov, 267 of them naming long-term in their own text, for
example "$1,365 already open in long-term lots plus $915 more would reach $2,280, over the $2,000 long-term
capital envelope"). Those reasons sat in the collapsed Refusals panel. `/api/blockers` now serves the newest
refusal of each of those rules from the ledger (`long_term_gate`) and the page draws them FIRST, with the news
funnel after them under "shadow path".

The refusal texts are produced by the real rule functions, never typed here (docs/LESSONS.md, 20 Nov 2026).
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.rules import (
    r6_profit_target,
    r14_buying_power,
    r15_concurrent_exposure,
    r20_long_term_daily_limits,
    r21_long_term_capital_envelope,
    r22_long_term_one_side,
    r23_long_term_first_entry,
)
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_rejection
from tbot.web.api import (
    LONG_TERM_GATE_CODES,
    LONG_TERM_GATE_RULES,
    DashboardState,
    _refusal_plain,
    create_app,
)
from tests.page_harness import js, run_page
from tests.test_long_term_capital_envelope import _candidate
from tests.test_risk_rules import account, ctx

CFG = {**load_config(env={}), "long_term_capital_dollars": 2000.0, "long_term_max_fires_per_day": 2}


def _real_refusals() -> dict[str, str]:
    """The detail text each rule really writes, from the rule functions."""
    import dataclasses
    intent = _candidate("TSLA260925C00440000", 440.0)
    verdicts = {
        "R6": r6_profit_target(dataclasses.replace(intent, profit_target=5.0), ctx(config=CFG)),
        "R14": r14_buying_power(intent, ctx(account=account(buying_power=100.0), config=CFG)),
        "R15": r15_concurrent_exposure(intent, ctx(account=account(open_positions=99), config=CFG)),
        "R20": r20_long_term_daily_limits(intent, ctx(account=account(long_term_trades_today=2), config=CFG)),
        "R21": r21_long_term_capital_envelope(intent, ctx(account=account(long_term_open_cost=1600.0),
                                                           config=CFG)),
        "R22": r22_long_term_one_side(intent, ctx(account=account(long_term_open_rights=frozenset({"P"})),
                                                  config=CFG)),
        # 27 Nov 2026 (LONG-TERM-FIRST-ENTRY): R23 joined the gate the page names; its real text at 09:40 ET, before the 09:50 cut.
        "R23": r23_long_term_first_entry(intent, ctx(now=dt.datetime(2026, 9, 3, 9, 40, tzinfo=ET), asof=dt.date(2026, 9, 3), config=CFG)),
    }
    for code, v in verdicts.items():
        assert not v.passed and v.rule == code and v.detail, f"the premise: {code} refused ({v})"
    return {code: v.detail for code, v in verdicts.items()}


def _state(tmp_path, rows: dict[str, str] | None, *, closed: bool = False) -> DashboardState:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    now = dt.datetime.now(dt.UTC)
    for minute, (code, detail) in enumerate((rows or {}).items()):
        assert record_rejection(conn, as_of=now - dt.timedelta(seconds=60 - minute), rule_code=code,
                                detail=detail)
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)
    state.record_cycle(CycleResult(at=dt.datetime.now(ET), level=Level.L4_FULL, market_open=not closed))
    return state


def _served(tmp_path, rows):
    state = _state(tmp_path, rows)
    try:
        r = TestClient(create_app(state)).get("/api/blockers")
        assert r.status_code == 200
        return r.json()
    finally:
        state.conn.close()


def _drawn(tmp_path, body) -> str:
    return run_page(f"renderBlockers({js(body)}); __out=__els['blockers'].innerHTML;", tmp_path=tmp_path)


# ====================================================== the mistake: the funnel explained, the gate did not
def test_the_blockers_panel_named_news_while_long_term_was_refused_by_r21(tmp_path):
    refusals = _real_refusals()
    body = _served(tmp_path, refusals)
    html = _drawn(tmp_path, body)
    assert refusals["R21"] in html.replace("&#39;", "'").replace("&amp;", "&"), \
        "the real R21 refusal of long_term was not on the panel"
    # 5 Dec 2026 (removal, group G1): the news funnel (the shadow path's binding factor) is gone from the panel.
    assert "Binding now" not in html and "Shadow path" not in html, "the news funnel is back on the panel"


def test_the_served_gate_carries_the_newest_refusal_of_every_rule(tmp_path):
    refusals = _real_refusals()
    gate = _served(tmp_path, refusals)["long_term_gate"]
    assert gate["available"] is True
    by_rule = {r["rule_code"]: r for r in gate["rules"]}
    # U2 (7 Dec 2026): the F2 entry gate is listed too (its own list, first); a rule that has no row here has no newest line.
    assert set(by_rule) == set(LONG_TERM_GATE_CODES)
    for code, detail in refusals.items():
        assert by_rule[code]["newest"]["detail"] == detail, code
        assert by_rule[code]["today"] == 1, code
        assert by_rule[code]["plain"] == _refusal_plain(code), code


def test_a_refusal_that_names_no_strategy_was_called_long_terms(tmp_path):
    """R14 and R15 refuse every proposer and their text names none; R6, R20 and R21 name long-term in their own
    text. The page says which is which: only the second kind is called a long_term refusal."""
    refusals = _real_refusals()
    gate = _served(tmp_path, refusals)["long_term_gate"]
    named = {r["rule_code"]: r["newest"]["names_long_term"] for r in gate["rules"] if r["newest"] is not None}
    assert named == {"R6": True, "R14": False, "R15": False, "R20": True, "R21": True, "R22": True, "R23": True}, named
    html = _drawn(tmp_path, {"long_term_gate": gate, "factors": []})
    r15 = [ln for ln in html.split("</div>") if refusals["R15"] in ln]
    assert r15 and "does not say which strategy" in r15[0], r15


def test_the_blockers_panel_hid_an_r22_refusal(tmp_path):
    """R22 (no opposite-side long_term lot while one is held) refuses a long_term buy and its text names long-term: the
    panel lists it, drawn from the REAL rule function, and tags it long-term."""
    assert "R22" in LONG_TERM_GATE_RULES
    refusals = _real_refusals()
    gate = _served(tmp_path, {"R22": refusals["R22"]})["long_term_gate"]
    by_rule = {r["rule_code"]: r for r in gate["rules"]}
    assert by_rule["R22"]["newest"]["detail"] == refusals["R22"]
    assert by_rule["R22"]["newest"]["names_long_term"] is True
    html = _drawn(tmp_path, {"long_term_gate": gate, "factors": []})
    assert refusals["R22"] in html.replace("&#39;", "'").replace("&amp;", "&")


def test_an_unreadable_refusal_log_was_drawn_as_no_refusals(tmp_path):
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=None)
    gate = TestClient(create_app(state)).get("/api/blockers").json()["long_term_gate"]
    assert gate["available"] is False and gate["note"]
    html = _drawn(tmp_path, {"long_term_gate": gate, "factors": []})
    assert "could not be read" in html or gate["note"] in html
    assert "no refusal" not in html.lower(), "an unreadable log is not an empty one"


def test_a_session_with_no_refusals_said_so_and_did_not_name_a_gate(tmp_path):
    gate = _served(tmp_path, {})["long_term_gate"]
    assert gate["available"] is True and all(r["newest"] is None for r in gate["rules"])
    html = _drawn(tmp_path, {"long_term_gate": gate, "factors": []})
    assert "no refusal by" in html and "is recorded" in html, html


def test_a_page_without_the_gate_key_said_nothing_instead_of_that_it_was_unread(tmp_path):
    """An older server answer carries no `long_term_gate`: the panel says it was not served, never that no rule
    refused."""
    html = _drawn(tmp_path, {"factors": [], "threshold": 0.33})
    assert "not served" in html and "no refusal by" not in html


def test_a_refusal_text_was_drawn_as_markup(tmp_path):
    hostile = {"code": "R21", "detail": "<img src=x onerror=alert(1)> over the long-term envelope"}
    gate = {"available": True, "market_date": "2026-09-14", "note": None,
            "rules": [{"rule_code": "R21", "plain": "<b>x</b>", "today": 1, "today_naming_long_term": 1,
                       "newest": {"as_of": "2026-09-14T15:00:00+00:00", "detail": hostile["detail"],
                                  "names_long_term": True, "age_s": 5.0}}]}
    html = _drawn(tmp_path, {"long_term_gate": gate, "factors": []})
    assert "<img" not in html and "<b>x</b>" not in html and "&lt;img" in html


def test_the_long_term_rule_list_named_a_rule_the_engine_does_not_have():
    from tbot.web.api import _rule_plain_names
    plain = _rule_plain_names()
    for code in LONG_TERM_GATE_RULES:
        assert code in plain, f"{code} is not a rule in risk.rules.RULES"


@pytest.mark.parametrize("code", ["R6", "R20", "R21"])
def test_a_refusal_that_says_long_term_was_not_recognised(code):
    from tbot.web.api import _refusal_names_long_term
    assert _refusal_names_long_term(_real_refusals()[code]), code


@pytest.mark.parametrize("code", ["R14", "R15"])
def test_a_refusal_that_names_no_strategy_was_recognised_as_long_terms(code):
    from tbot.web.api import _refusal_names_long_term
    assert not _refusal_names_long_term(_real_refusals()[code]), code


def test_the_long_term_gate_panel_claimed_every_rule(tmp_path):
    """W6 (REVIEW.md): the heading said "the newest refusal of each risk rule it faces" while the panel listed five rules.
    The live ledger also holds refusals of long_term by R2, R9, R17 and NO_CANDIDATE, so the panel did not show "each".
    The heading now names the rules it lists (the server's own list) and says other rules can refuse it and are not
    listed."""
    refusals = _real_refusals()
    html = _drawn(tmp_path, _served(tmp_path, refusals))
    assert "each risk rule it faces" not in html, "the heading claims every rule"
    head = html[:html.index("</div>")]
    for code in LONG_TERM_GATE_CODES:
        assert code in head, f"{code} is listed on the panel and not named in its heading: {head}"
    assert "Other rules can refuse it too and are not listed here" in head, head


def test_a_gate_with_no_refusals_still_named_the_rules_it_lists(tmp_path):
    html = _drawn(tmp_path, _served(tmp_path, None))
    assert "each risk rule it faces" not in html and "not listed here" in html, html
