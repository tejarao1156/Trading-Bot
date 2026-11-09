"""``tbot.llm.daily_review_discussion``: the open-discussion prompt and reply shape."""
from __future__ import annotations

import dataclasses

import pytest

from tbot.llm.daily_review_discussion import (
    MAX_PROMPT_CHARS,
    REPLY_MAX_CHARS,
    DiscussionReply,
    build_discussion_prompt,
    clean_reply,
)
from tbot.llm.daily_review_inputs import (
    ClosedTradeNote,
    GexSeriesNote,
    MarketDetailSummary,
    ShadowFireNote,
)

TRADE = ClosedTradeNote(
    occ_symbol="TSLA261127C00380000", net=224.86, move_usd=319.57, volatility_usd=82.45,
    decay_usd=-117.68, spread_usd=-30.0, venue_fill_usd=0.0, unexplained_usd=0.0,
    status="complete", entry_features=(("od_move", 0.02),))
FIRE = ShadowFireNote(occ_symbol="TSLA261106C00390000", right="C", strike=390.0, dte=18,
                      risk_allowed=False, refusing_rule="R6_FRICTION", resolved=True,
                      resolution="LOSS")
GEX = GexSeriesNote(open_total_gex=-1000.0, close_total_gex=2000.0, high_total_gex=2000.0,
                    low_total_gex=-1000.0, close_zero_gamma_level=405.0, rows_today=2)
MARKET_DETAIL = MarketDetailSummary(rows_today=1, last_spot=361.7, last_chain_dte=18,
                                    top_gex_strikes=((365.0, -800.0),),
                                    top_flow_contracts=((365.0, "C", 5000.0),))


# ----------------------------------------------------------------- build_discussion_prompt
def test_build_discussion_prompt_returns_none_for_bad_strategy_or_day():
    assert build_discussion_prompt("", "2026-11-09") is None
    assert build_discussion_prompt("long_term", "") is None
    assert build_discussion_prompt(None, "2026-11-09") is None  # type: ignore[arg-type]


def test_build_discussion_prompt_states_a_zero_trade_day_plainly():
    prompt = build_discussion_prompt("macd_rsi", "2026-11-09", trades=(), fires=())
    assert prompt is not None
    assert "macd_rsi closed no trades today" in prompt
    assert "macd_rsi evaluated no candidates at all today" in prompt


def test_build_discussion_prompt_includes_real_dollar_figures_by_design():
    """Unlike the two closed questions, this prompt MAY carry a real dollar amount --
    the operator's own explicit instruction this session. The guard is "no OCC
    symbol", not "no dollar sign" (see test_daily_review_discussion_redaction.py)."""
    prompt = build_discussion_prompt("long_term", "2026-11-09", trades=[TRADE])
    assert prompt is not None
    assert "224.86" in prompt
    assert "319.57" in prompt


def test_build_discussion_prompt_includes_the_entry_feature_reading():
    prompt = build_discussion_prompt("long_term", "2026-11-09", trades=[TRADE])
    assert "od_move=0.02" in prompt


def test_build_discussion_prompt_includes_real_gex_and_market_detail_numbers():
    prompt = build_discussion_prompt("long_term", "2026-11-09", gex=GEX,
                                      market_detail=MARKET_DETAIL)
    assert "-1,000" in prompt or "2,000" in prompt
    assert "361.7" in prompt


def test_build_discussion_prompt_includes_the_prior_note_when_given():
    prompt = build_discussion_prompt("long_term", "2026-11-09", prior_note="it was thin")
    assert "it was thin" in prompt


def test_build_discussion_prompt_omits_prior_note_section_when_none():
    prompt = build_discussion_prompt("long_term", "2026-11-09")
    assert "Yesterday" not in prompt


def test_build_discussion_prompt_bounds_the_number_of_trades_and_fires_shown():
    many_trades = [TRADE] * 20
    many_fires = [FIRE] * 20
    prompt = build_discussion_prompt("long_term", "2026-11-09", trades=many_trades,
                                      fires=many_fires)
    assert "more, not shown here" in prompt
    assert len(prompt) <= MAX_PROMPT_CHARS


def test_build_discussion_prompt_is_never_over_max_prompt_chars():
    prompt = build_discussion_prompt("long_term", "2026-11-09",
                                      trades=[TRADE] * 50, fires=[FIRE] * 50,
                                      gex=GEX, market_detail=MARKET_DETAIL,
                                      prior_note="x" * 500)
    assert prompt is not None
    assert len(prompt) <= MAX_PROMPT_CHARS


def test_build_discussion_prompt_slice_actually_truncates_when_exceeded(monkeypatch):
    """The ``[:MAX_PROMPT_CHARS]`` slice is a real, reachable guard, not dead code --
    proven by lowering the cap below what one trade alone produces."""
    import tbot.llm.daily_review_discussion as mod

    monkeypatch.setattr(mod, "MAX_PROMPT_CHARS", 50)
    prompt = mod.build_discussion_prompt("long_term", "2026-11-09", trades=[TRADE])
    assert prompt is not None
    assert len(prompt) == 50


def test_build_discussion_prompt_names_only_the_one_strategy_asked_about():
    prompt = build_discussion_prompt("macd_rsi", "2026-11-09", trades=[TRADE])
    assert prompt is not None
    for other in ("opening_drive", "long_term", "strategy_space"):
        assert other not in prompt


def test_build_discussion_prompt_states_advisory_only_explicitly():
    prompt = build_discussion_prompt("long_term", "2026-11-09")
    assert "advisory only" in prompt
    assert "nothing here is applied automatically" in prompt


def test_an_account_balance_is_never_a_parameter_this_function_can_even_accept():
    """Structural, mirroring test_daily_review_redaction.py's own check on the other
    two prompt builders."""
    import inspect

    params = set(inspect.signature(build_discussion_prompt).parameters)
    for banned in ("balance", "equity", "cash", "account", "spot_price"):
        assert banned not in params, banned


# --------------------------------------------------------------------------- clean_reply
def test_clean_reply_strips_and_caps():
    reply = clean_reply("model-a", "  some discussion text  ")
    assert reply == DiscussionReply("model-a", "some discussion text")


def test_clean_reply_rejects_empty_or_whitespace_only():
    assert clean_reply("model-a", "") is None
    assert clean_reply("model-a", "   \n\t  ") is None


def test_clean_reply_rejects_a_bad_model_id():
    assert clean_reply("", "text") is None
    assert clean_reply(None, "text") is None  # type: ignore[arg-type]


def test_clean_reply_caps_at_reply_max_chars():
    reply = clean_reply("model-a", "x" * (REPLY_MAX_CHARS + 500))
    assert reply is not None
    assert len(reply.text) == REPLY_MAX_CHARS


# ------------------------------------------------------------------------- DiscussionReply
def test_discussion_reply_has_exactly_one_text_field_and_no_numeric_field():
    """A model's own words can only ever land in ``text`` -- no field this reply
    carries could be read as a price, size or threshold by any caller
    (CLAUDE.md section 3)."""
    fields = {f.name: f.type for f in dataclasses.fields(DiscussionReply)}
    assert set(fields) == {"model_id", "text"}
    for name in fields:
        assert "int" not in str(fields[name]).lower()
        assert "float" not in str(fields[name]).lower()


def test_discussion_reply_rejects_text_over_the_cap():
    with pytest.raises(ValueError):
        DiscussionReply("m1", "x" * (REPLY_MAX_CHARS + 1))


def test_discussion_reply_rejects_a_non_string_text():
    with pytest.raises(TypeError):
        DiscussionReply("m1", 123)  # type: ignore[arg-type]


def test_discussion_reply_rejects_an_empty_model_id():
    with pytest.raises(TypeError):
        DiscussionReply("", "text")
