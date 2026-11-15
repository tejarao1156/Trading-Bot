"""The daily review's redacted summary never carries a dollar figure, a raw trade row
or an account balance (CLAUDE.md section 3: every prompt is public).

Mirrors the redaction guarantee ``tbot.llm.param_council.build_prompt`` already proves
for the parameter-tuning council (that module's own prompt text states "No dollar
amount, account size, price or contract is involved"), checked here the same way: a
round trip from a seeded ledger carrying a deliberately distinctive dollar figure and a
realistic raw trade row, through this feature's own prompt builders, asserting none of
it survives into the text a model actually reads.
"""
from __future__ import annotations

from tbot.llm.daily_review import build_funnel_prompt, build_trades_prompt
from tbot.llm.daily_review_inputs import ReviewInputsDoor, gex_regime_of, move_bucket_of

DISTINCTIVE_SPOT_OPEN = 437.19          # a planted, unmistakable price
DISTINCTIVE_SPOT_CLOSE = 471.82
DISTINCTIVE_ACCOUNT_BALANCE = "92413.07"   # never read by this module at all
DISTINCTIVE_OCC_SYMBOL = "TSLA261120C00440000"


def _seed_ledger(tmp_path):
    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, "
        "contracts_seen, contracts_usable, data_age_s, age_is_measured, recorded_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        ("w|open", "2026-11-09T14:30:00+00:00", "webull_chain", DISTINCTIVE_SPOT_OPEN,
         100, 90, 4, 1, "2026-11-09T14:30:00+00:00"))
    conn.execute(
        "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, "
        "contracts_seen, contracts_usable, data_age_s, age_is_measured, recorded_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        ("w|close", "2026-11-09T20:55:00+00:00", "webull_chain", DISTINCTIVE_SPOT_CLOSE,
         100, 90, 4, 1, "2026-11-09T20:55:00+00:00"))
    conn.execute(
        "INSERT INTO gex_levels (snapshot_key, snapshot_ts, total_gex, zero_gamma_level, "
        "source, recorded_at) VALUES (?,?,?,?,?,?)",
        ("w|close", "2026-11-09T20:55:00+00:00", -3_456_789.12, 440.0, "webull_chain",
         "2026-11-09T20:55:00+00:00"))
    conn.execute(
        "INSERT INTO shadow_prediction (cycle_at, market_date, rank, occ_symbol, "
        "right, strike, expiry, signal, risk_allowed, refusing_rule, quantity, "
        "resolve_after, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("2026-11-09T14:31:00+00:00", "2026-11-09", 0, DISTINCTIVE_OCC_SYMBOL, "C", 440.0,
         "2026-11-20", "macd_rsi", 0, "R6", 1, "2026-11-09T14:31:00+00:00",
         "2026-11-09T14:31:00+00:00"))
    conn.commit()
    conn.close()
    return path


def test_the_trades_prompt_carries_no_dollar_sign_and_no_raw_spot_price(tmp_path):
    path = _seed_ledger(tmp_path)
    door = ReviewInputsDoor(path)
    note = door.chain_health(__import__("datetime").date(2026, 11, 9))
    prompt = build_trades_prompt("macd_rsi", 3, note.move_bucket, note.gex_regime)
    assert prompt is not None
    assert "$" not in prompt
    assert str(DISTINCTIVE_SPOT_OPEN) not in prompt
    assert str(DISTINCTIVE_SPOT_CLOSE) not in prompt
    assert DISTINCTIVE_ACCOUNT_BALANCE not in prompt
    assert DISTINCTIVE_OCC_SYMBOL not in prompt


def test_the_funnel_prompt_carries_no_dollar_sign_no_occ_symbol_no_balance(tmp_path):
    path = _seed_ledger(tmp_path)
    door = ReviewInputsDoor(path)
    note = door.funnel(__import__("datetime").date(2026, 11, 9), "macd_rsi")
    prompt = build_funnel_prompt("macd_rsi", 0, note.candidates_seen, note.risk_passed,
                                 note.top_refusing_rule)
    assert prompt is not None
    assert "$" not in prompt
    assert DISTINCTIVE_OCC_SYMBOL not in prompt
    assert DISTINCTIVE_ACCOUNT_BALANCE not in prompt
    # the rule code (a short closed word, "R6") is allowed; the raw strike never
    # reaches this function at all (its signature has no strike parameter)
    assert "440.0" not in prompt
    assert "R6" in prompt


def test_chain_health_note_itself_never_carries_the_raw_spot(tmp_path):
    """The dataclass the prompt is built from has no field a prompt builder could
    accidentally format a raw price from -- checked by introspection, not by trusting
    the prompt text alone."""
    import dataclasses

    path = _seed_ledger(tmp_path)
    note = ReviewInputsDoor(path).chain_health(__import__("datetime").date(2026, 11, 9))
    for field in dataclasses.fields(note):
        value = getattr(note, field.name)
        assert value != DISTINCTIVE_SPOT_OPEN
        assert value != DISTINCTIVE_SPOT_CLOSE


def test_move_bucket_and_gex_regime_are_words_never_the_underlying_number():
    assert move_bucket_of(DISTINCTIVE_SPOT_OPEN, DISTINCTIVE_SPOT_CLOSE) in (
        "flat", "small", "moderate", "large")
    assert gex_regime_of(-3_456_789.12) == "net_negative"


def test_an_account_balance_is_never_a_parameter_this_module_can_even_accept():
    """Structural: neither prompt builder's signature has anywhere an account figure
    could be passed, so a future caller cannot accidentally wire one in."""
    import inspect

    for fn in (build_trades_prompt, build_funnel_prompt):
        params = set(inspect.signature(fn).parameters)
        for banned in ("balance", "equity", "cash", "account", "price", "cost"):
            assert banned not in params, (fn.__name__, banned)


def test_one_strategys_prompt_names_only_itself_never_another_strategy():
    """A redacted prompt is per-strategy; it must not leak another strategy's name or
    figures into one strategy's own question."""
    prompt = build_trades_prompt("macd_rsi", 2, "flat", "unknown")
    assert prompt is not None
    for other in ("opening_drive", "long_term", "strategy_space"):
        assert other not in prompt
