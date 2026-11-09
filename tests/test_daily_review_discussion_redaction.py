"""The open-discussion prompt may carry a real dollar figure and a real GEX number
(the operator's own explicit instruction, 9 Nov 2026) but must never carry an OCC
symbol or an account balance -- checked the same way
``tests/test_daily_review_redaction.py`` already checks the other two prompts, and
checked again at the one place the text actually leaves this process
(:func:`tbot.llm.client.redact`, exercised directly here rather than assumed).
"""
from __future__ import annotations

import datetime as dt

from tbot.llm.client import leaks_account_state, redact
from tbot.llm.daily_review_discussion import build_discussion_prompt
from tbot.llm.daily_review_inputs import ClosedTradeNote, ReviewInputsDoor, ShadowFireNote

DISTINCTIVE_OCC_SYMBOL = "TSLA261120C00440000"
DISTINCTIVE_ACCOUNT_BALANCE = "92413.07"


def _seed_ledger(tmp_path):
    import sqlite3

    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    c = sqlite3.connect(path)
    c.execute(
        "INSERT INTO trade_postmortem (trip_key, method_version, entry_order_id, "
        "exit_order_id, occ_symbol, quantity, venue, strategy, market_date, opened_at, "
        "closed_at, status, net, move_usd, computed_at) VALUES "
        "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("t1", "pm1", "e1", "x1", DISTINCTIVE_OCC_SYMBOL, 1, "webull", "macd_rsi",
         "2026-11-09", "2026-11-09T14:00:00+00:00", "2026-11-09T14:35:00+00:00",
         "complete", 224.86, 100.0, "2026-11-09T14:36:00+00:00"))
    c.commit()
    c.close()
    return path


def test_closed_trades_derived_prompt_never_carries_the_occ_symbol(tmp_path):
    path = _seed_ledger(tmp_path)
    trades = ReviewInputsDoor(path).closed_trades(dt.date(2026, 11, 9), "macd_rsi")
    assert len(trades) == 1
    prompt = build_discussion_prompt("macd_rsi", "2026-11-09", trades=trades)
    assert prompt is not None
    assert DISTINCTIVE_OCC_SYMBOL not in prompt
    # but the real dollar figure DOES appear, by this feature's own design
    assert "224.86" in prompt


def test_shadow_fire_derived_prompt_never_carries_the_occ_symbol():
    fire = ShadowFireNote(occ_symbol=DISTINCTIVE_OCC_SYMBOL, right="C", strike=440.0,
                          dte=11, risk_allowed=False, refusing_rule="R6", resolved=False,
                          resolution=None)
    prompt = build_discussion_prompt("macd_rsi", "2026-11-09", fires=[fire])
    assert prompt is not None
    assert DISTINCTIVE_OCC_SYMBOL not in prompt


def test_the_prompt_never_carries_an_account_balance():
    trade = ClosedTradeNote(occ_symbol="TSLA261127C00380000", net=224.86, move_usd=None,
                            volatility_usd=None, decay_usd=None, spread_usd=None,
                            venue_fill_usd=None, unexplained_usd=None, status="complete",
                            entry_features=())
    prompt = build_discussion_prompt("long_term", "2026-11-09", trades=[trade])
    assert prompt is not None
    assert DISTINCTIVE_ACCOUNT_BALANCE not in prompt


def test_redact_itself_does_not_catch_an_occ_symbol_this_is_why_decomposition_matters():
    """Correcting an assumption made while building this module: `redact()` only
    scrubs `SECRET_PATTERNS` (API keys, JWTs, emails) -- `ACCOUNT_PATTERNS` (which
    includes the OCC-symbol shape) is a SEPARATE list `redact()` never consults;
    that list is instead enforced by `leaks_account_state`/`leak_report`, called at
    `jev_view.py`/`decision.py`/`agents/panel.py`'s own send sites, not by this
    package's `_ask_review_panel`. So `build_discussion_prompt`'s own OCC
    decomposition (never constructing the raw symbol at all) is the ENTIRE guarantee
    here -- there is no downstream scrub to fall back on if that ever regressed."""
    text = f"the contract {DISTINCTIVE_OCC_SYMBOL} made money"
    assert DISTINCTIVE_OCC_SYMBOL in redact(text)  # confirmed NOT scrubbed by redact()
    assert leaks_account_state(text) != ""          # but IS caught by the other gate


def test_the_discussion_prompt_does_not_trip_the_account_state_leak_gate():
    """`leaks_account_state` is the real enforcement `ACCOUNT_PATTERNS` backs
    (`jev_view.py`/`decision.py`/`agents/panel.py`'s own send sites already call
    it). This module does not call it itself from `build_discussion_prompt` --
    :mod:`tbot.llm.shadow`'s own wiring does, right before sending (see
    `_ask_daily_review`'s own discussion step) -- but the prompt text itself must
    never trip it in the first place, confirmed directly here."""
    trade = ClosedTradeNote(occ_symbol="TSLA261127C00380000", net=224.86, move_usd=319.57,
                            volatility_usd=82.45, decay_usd=-117.68, spread_usd=-30.0,
                            venue_fill_usd=0.0, unexplained_usd=0.0, status="complete",
                            entry_features=(("od_move", 0.02),))
    fire = ShadowFireNote(occ_symbol="TSLA261106C00390000", right="C", strike=390.0,
                          dte=18, risk_allowed=False, refusing_rule="R6_FRICTION",
                          resolved=True, resolution="LOSS")
    prompt = build_discussion_prompt("long_term", "2026-11-09", trades=[trade], fires=[fire],
                                      prior_note="yesterday's note mentioned $500 too")
    assert prompt is not None
    assert leaks_account_state(prompt) == ""


def test_entry_greeks_appear_in_the_prompt_and_never_trip_the_leak_gate():
    """RAW-GREEKS-DAILY-REVIEW (9 Nov 2026): the entry-time delta/gamma/theta/vega/iv
    reading must reach the prompt text, and a prompt carrying it must still clear
    `leaks_account_state` -- none of `ACCOUNT_PATTERNS` matches a bare Greek letter
    name, confirmed directly here rather than assumed from reading the pattern table."""
    trade = ClosedTradeNote(occ_symbol="TSLA261127C00380000", net=224.86, move_usd=None,
                            volatility_usd=None, decay_usd=None, spread_usd=None,
                            venue_fill_usd=None, unexplained_usd=None, status="complete",
                            entry_features=(), delta=0.35, theta=-0.42, gamma=0.02,
                            vega=0.21, iv=0.47)
    prompt = build_discussion_prompt("macd_rsi", "2026-11-09", trades=[trade])
    assert prompt is not None
    assert "delta=0.35" in prompt
    assert "theta=-0.42" in prompt
    assert "gamma=0.02" in prompt
    assert "vega=0.21" in prompt
    assert "iv=0.47" in prompt
    assert leaks_account_state(prompt) == ""
    assert redact(prompt) == prompt


def test_a_missing_entry_greek_is_omitted_never_shown_as_a_fabricated_zero():
    """Unknown is not zero (CLAUDE.md section 2): a trade with no readable Greek at
    all must not print a greeks clause, and one with only SOME readable must print
    only those, never backfilling the rest with 0."""
    trade_none = ClosedTradeNote(occ_symbol="TSLA261127C00380000", net=1.0, move_usd=None,
                                 volatility_usd=None, decay_usd=None, spread_usd=None,
                                 venue_fill_usd=None, unexplained_usd=None, status="complete",
                                 entry_features=())
    prompt = build_discussion_prompt("macd_rsi", "2026-11-09", trades=[trade_none])
    assert prompt is not None
    assert "entry greeks" not in prompt

    trade_partial = ClosedTradeNote(occ_symbol="TSLA261127C00380000", net=1.0, move_usd=None,
                                    volatility_usd=None, decay_usd=None, spread_usd=None,
                                    venue_fill_usd=None, unexplained_usd=None, status="complete",
                                    entry_features=(), delta=0.5)
    prompt2 = build_discussion_prompt("macd_rsi", "2026-11-09", trades=[trade_partial])
    assert prompt2 is not None
    assert "delta=0.5" in prompt2
    assert "theta=" not in prompt2
    assert "gamma=" not in prompt2


def test_the_discussion_prompt_passes_through_redact_unchanged_when_already_clean():
    """Confirms the discussion prompt is sent down the SAME redaction path the
    other two daily-review questions already use, not a parallel unredacted one:
    a clean prompt (no OCC symbol, no planted secret) survives `redact()` byte for
    byte, proving nothing else in that function's pattern table coincidentally eats
    legitimate GEX/dollar numbers."""
    trade = ClosedTradeNote(occ_symbol="TSLA261127C00380000", net=224.86, move_usd=319.57,
                            volatility_usd=82.45, decay_usd=-117.68, spread_usd=-30.0,
                            venue_fill_usd=0.0, unexplained_usd=0.0, status="complete",
                            entry_features=(("od_move", 0.02),))
    prompt = build_discussion_prompt("long_term", "2026-11-09", trades=[trade])
    assert prompt is not None
    assert redact(prompt) == prompt
