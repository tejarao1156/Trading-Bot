"""`build_prompt`'s full-context extension (RUN-COUNCIL-NOW, Part C, 15 Nov 2026) -- the
operator's own explicit, confirmed override of this module's stated redaction contract
("never the raw current/proposed values... never a price"): every review now carries real
per-strategy trade detail (including P&L) and TSLA's real day performance. ONE redaction
nuance is kept even under the override: an OCC symbol is decomposed into expiry/strike/right
text, never sent whole -- the same choice `daily_review_discussion.py`'s own 9 Nov 2026
override already made ("a contract identifier is not information the panel's discussion
needs").

The OUTPUT schema is untouched -- these tests never need to change
`tests/test_param_council_cannot_originate_a_value.py`'s own assertions, only the INPUT
context `build_prompt` is given.
"""
from tbot.llm.param_council import (
    build_prompt,
    decompose_occ,
    format_trade_line,
    strategy_trade_summary,
)


def test_decompose_occ_never_returns_the_raw_symbol():
    text = decompose_occ("TSLA261106C00390000")
    assert "TSLA261106C00390000" not in text
    assert "11/06" in text
    assert "390" in text
    assert "call" in text


def test_decompose_occ_reads_a_put():
    text = decompose_occ("TSLA261120P00350000")
    assert "put" in text
    assert "350" in text


def test_decompose_occ_never_crashes_on_garbage():
    assert decompose_occ("not-an-occ-symbol") == "an option contract"


def test_format_trade_line_has_a_real_dollar_figure_and_a_decomposed_contract():
    line = format_trade_line("TSLA261106C00390000", -50.0, False)
    assert "-$50.00" in line or "$-50.00" in line
    assert "TSLA261106C00390000" not in line
    assert "loss" in line


def test_strategy_trade_summary_counts_wins_and_losses():
    trades = [("TSLA261106C00390000", -50.0, False), ("TSLA261113C00400000", 75.0, True)]
    text = strategy_trade_summary("opening_drive", trades)
    assert "opening_drive" in text
    assert "1 won" in text or "1 win" in text.lower()
    assert "1 lost" in text or "1 loss" in text.lower()


def test_strategy_trade_summary_is_honest_about_no_trades():
    text = strategy_trade_summary("signal_desk", [])
    assert "no recent" in text.lower()


def test_build_prompt_embeds_real_trade_detail_and_market_summary():
    summaries = {
        "opening_drive": strategy_trade_summary(
            "opening_drive", [("TSLA261106C00390000", -50.0, False)]),
        "macd_rsi": strategy_trade_summary("macd_rsi", []),
    }
    prompt = build_prompt(
        "macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0,
        strategy_trade_summaries=summaries,
        market_summary="TSLA opened 400.00, high 410.00, low 395.00, closed 405.00 (+1.25%).",
        recent_proposal_trend="this setting was last recommended at a smaller nudge.")
    assert prompt is not None
    assert "-$50.00" in prompt or "$-50.00" in prompt
    assert "TSLA261106C00390000" not in prompt
    assert "405.00" in prompt
    assert "smaller nudge" in prompt


def test_build_prompt_is_honest_with_no_context_supplied():
    """No regression to the existing, narrower-context callers: omitting the new
    parameters must not crash and must read honestly as unavailable, never a guess."""
    prompt = build_prompt("macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0)
    assert prompt is not None
    assert "No recent trade history" in prompt or "no recent trade history" in prompt.lower()
    assert "No TSLA market-performance data" in prompt or "no tsla market" in prompt.lower()


def test_build_prompt_still_asks_the_same_sixteen_keys_with_full_context():
    prompt = build_prompt(
        "macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0,
        strategy_trade_summaries={"macd_rsi": strategy_trade_summary("macd_rsi", [])},
        market_summary="TSLA opened 400.00, high 405.00, low 398.00, closed 402.00 (+0.50%).")
    for key in ("verdict", "category", "severity", "reason", "evidence_strength",
               "evidence_confidence", "evidence_reason", "overfit_risk",
               "overfit_confidence", "overfit_reason", "conflict_check",
               "conflict_confidence", "conflict_reason", "magnitude_check",
               "magnitude_confidence", "magnitude_reason"):
        assert f'"{key}"' in prompt, key


def test_the_fixed_json_schema_instructions_survive_at_worst_case_content_load():
    """Measured, not guessed: 8 trades x 4 strategies + a market line + a trend line is a
    realistic worst case and ran to 4207 unclipped characters -- the OLD cap (3600) would
    have hard-truncated INTO the fixed 16-key JSON-schema instructions block at the end,
    which would leave a model with no idea what shape to reply in. The cap must be raised
    high enough that this realistic worst case is never truncated at all."""
    trades = [(f"TSLA26110{i}C0039{i}000", -12.34 * i if i % 2 else 45.67 * i, i % 2 == 0)
             for i in range(1, 9)]
    summaries = {s: strategy_trade_summary(s, trades)
                for s in ("opening_drive", "macd_rsi", "long_term", "signal_desk")}
    prompt = build_prompt(
        "macd_rsi", "macd_rsi_rsi_low", 30.0, 25.0,
        trading_days_spanned=12, independent_n=24,
        related_settings=("macd_rsi_adx_flat", "macd_rsi_max_fires_per_day"),
        strategy_trade_summaries=summaries,
        market_summary="TSLA opened 400.00, high 410.00, low 395.00, closed 405.00 "
                       "(+1.25% within the session).",
        recent_proposal_trend="the most recent prior recommendation for this setting "
                              "moved up by about 8% of its allowed range")
    assert prompt is not None
    for key in ("verdict", "category", "severity", "reason", "evidence_strength",
               "evidence_confidence", "evidence_reason", "overfit_risk",
               "overfit_confidence", "overfit_reason", "conflict_check",
               "conflict_confidence", "conflict_reason", "magnitude_check",
               "magnitude_confidence", "magnitude_reason"):
        assert f'"{key}"' in prompt, f"{key} was truncated away at worst-case content load"
    assert prompt.rstrip().endswith("do not restate this question.")
