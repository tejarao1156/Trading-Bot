"""Config layering: defaults, env overlay, loud coercion.

Pattern borrowed from TradingAgents default_config.py:10-69 — a single override
table, coercion driven by the type of the existing default, and a loud failure
on a malformed value rather than a silent fallback.
"""
import pytest

from tbot.config import DEFAULTS, ConfigError, load_config


def test_defaults_load_without_env():
    cfg = load_config(env={})
    assert cfg["capital"] == 5000.0
    assert cfg["max_position_fraction"] == 0.25
    assert cfg["symbol"] == "TSLA"


def test_env_overrides_by_type():
    cfg = load_config(env={"TBOT_CAPITAL": "5000", "TBOT_SYMBOL": "AAPL"})
    assert cfg["capital"] == 5000.0
    assert isinstance(cfg["capital"], float)
    assert cfg["symbol"] == "AAPL"


def test_bool_coercion_accepts_common_spellings():
    for truthy in ("true", "TRUE", "1", "yes", "on"):
        assert load_config(env={"TBOT_DRY_RUN": truthy})["dry_run"] is True
    for falsy in ("false", "0", "no", "off"):
        assert load_config(env={"TBOT_DRY_RUN": falsy})["dry_run"] is False


def test_malformed_value_fails_loudly_not_silently():
    """EC: a typo must not silently fall back to the default."""
    with pytest.raises(ConfigError) as exc:
        load_config(env={"TBOT_CAPITAL": "not-a-number"})
    assert "TBOT_CAPITAL" in str(exc.value)

    with pytest.raises(ConfigError) as exc:
        load_config(env={"TBOT_DRY_RUN": "treu"})
    assert "TBOT_DRY_RUN" in str(exc.value)


def test_empty_string_does_not_clobber_default():
    """An unset var in a .env file shows up as '' and must be ignored."""
    cfg = load_config(env={"TBOT_SYMBOL": ""})
    assert cfg["symbol"] == "TSLA"


def test_unknown_env_vars_ignored():
    cfg = load_config(env={"TBOT_NOT_A_REAL_KEY": "x"})
    assert "not_a_real_key" not in cfg


def test_every_override_maps_to_a_real_default():
    """Guard against an override row pointing at a key that no longer exists."""
    from tbot.config import ENV_OVERRIDES

    for env_name, key in ENV_OVERRIDES.items():
        assert key in DEFAULTS, f"{env_name} -> {key} is not in DEFAULTS"


def test_trading_rules_present_and_sane():
    """The measured rules from PRD section 7.2 must be config, not hard-coded."""
    cfg = load_config(env={})
    assert cfg["min_premium"] >= 0.25
    assert 0 < cfg["max_spread_fraction"] <= 0.05
    assert cfg["min_open_interest"] >= 200
    assert cfg["target_friction_multiple"] >= 10
    assert 0 < cfg["daily_friction_budget_fraction"] <= 0.03


def test_thresholds_permit_the_intended_trade_profile():
    """Measured against the live chain.

    The budget must cover at least one 15-30 wide debit spread, whose cheapest
    observed round-trip friction was $40, or the rule preferring wide spreads is
    unreachable. It must still be small enough to prevent churn.
    """
    cfg = load_config(env={})
    budget = cfg["capital"] * cfg["daily_friction_budget_fraction"]
    assert budget >= 40.0, "must permit at least one wide debit spread"
    assert budget <= 0.05 * cfg["capital"], "must still prevent churn"


def test_operator_limits_are_present():
    """Stated by the operator: $500 a day, 30 trades, $150 per contract."""
    cfg = load_config(env={})
    assert cfg["daily_trading_budget"] == 500.0
    assert cfg["max_trades_per_day"] == 30
    assert cfg["max_cost_per_contract"] == 150.0


def test_the_delta_band_reaches_what_the_contract_cap_allows():
    """Measured: the highest delta affordable under a $150 cap was 0.12. A band
    starting at 0.40 would exclude everything the operator permits buying."""
    cfg = load_config(env={})
    assert cfg["single_leg_delta_min"] <= 0.12


def test_capital_admits_a_usable_delta_band():
    """Regression, measured on the live chain 2026-09-03.

    At $2,000 with a 25% cap the maximum position is $500, and the cheapest
    delta-0.40 TSLA contract cost $690. The bot would have had nothing to trade.
    """
    cfg = load_config(env={})
    max_position = cfg["capital"] * cfg["max_position_fraction"]
    assert max_position >= cfg["max_cost_per_contract"], (
        "the position cap must at least allow one contract at the operator's limit"
    )
