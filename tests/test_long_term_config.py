"""LONG-TERM (27 Oct 2026): the nine config keys -- defaults, bounds, prod pin, rollback."""
from tbot.config import (
    DEFAULTS,
    LONG_TERM_PINNED,
    LONG_TERM_RANGES,
    LONG_TERM_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.storage.config_table import BOUNDS

_NUMERIC_KEYS = (
    "long_term_capital_dollars", "long_term_max_cost_per_contract", "long_term_min_dte",
    "long_term_target_dte", "long_term_max_dte", "long_term_take_profit_fraction",
    "long_term_stop_fraction", "long_term_max_hold_days", "long_term_event_flatten_lead_days",
)


def test_every_numeric_key_is_bounded_in_both_doors():
    for key in _NUMERIC_KEYS:
        assert key in LONG_TERM_RANGES, f"{key} has no row-door bound"
        assert key in BOUNDS, f"{key} has no settings-table bound"
        assert BOUNDS[key] == LONG_TERM_RANGES[key]
    assert "long_term_max_fires_per_day" in BOUNDS
    assert BOUNDS["long_term_max_fires_per_day"] == (1, 10)


def test_the_paper_defaults_match_the_operators_numbers():
    assert DEFAULTS["long_term_enabled"] is True
    assert DEFAULTS["long_term_capital_dollars"] == 2000.0
    assert DEFAULTS["long_term_max_cost_per_contract"] == 1000.0
    assert DEFAULTS["long_term_min_dte"] == 14
    assert DEFAULTS["long_term_max_dte"] == 90
    assert DEFAULTS["long_term_take_profit_fraction"] == 0.15
    # The builder's own first guess was 25%; the parameter sweep (27 Oct 2026, 1,800 cells)
    # recommended 20% as closer to the operator's own stated preferences and less contaminated
    # by the single-month confound the sweep found. Pinned exactly, not just bounded, so a
    # silent reversion to the unreviewed first guess is caught.
    assert DEFAULTS["long_term_stop_fraction"] == 0.20
    assert 14 <= DEFAULTS["long_term_max_hold_days"] <= 90
    assert 1 <= DEFAULTS["long_term_max_fires_per_day"] <= 10


def test_a_prod_profile_kept_long_term_disabled_whatever_a_row_or_a_line_says():
    cfg = {**load_config(env={}), "long_term_enabled": True}
    env = {"TBOT_PROFILE": "prod"}
    enforced = enforce_profile(cfg, env)
    assert enforced["long_term_enabled"] is LONG_TERM_PINNED["long_term_enabled"] is False


def test_a_real_money_venues_credentials_also_pin_it_off():
    cfg = {**load_config(env={}), "long_term_enabled": True}
    env = {"HOOD_USERNAME": "x", "HOOD_PASSWORD": "y"}
    enforced = enforce_profile(cfg, env)
    assert enforced["long_term_enabled"] is False, (
        "a real-money venue's credentials did not force the strategy off")


def test_a_paper_profile_leaves_long_term_enabled_at_its_configured_value():
    cfg = {**load_config(env={}), "long_term_enabled": True}
    enforced = enforce_profile(cfg, {})
    assert enforced["long_term_enabled"] is True


def test_the_rollback_rows_are_kept_through_a_bare_apply():
    config = load_config(env={})
    rows = dict(LONG_TERM_ROLLBACK)
    kept = standing_rollback_rows(config, rows)
    for key in LONG_TERM_ROLLBACK:
        assert key in kept, f"{key} is a documented rollback row and must survive a bare --apply"


def test_a_row_that_is_not_the_rollback_value_is_not_protected():
    config = load_config(env={})
    rows = {"long_term_enabled": True, "long_term_max_fires_per_day": 2}
    kept = standing_rollback_rows(config, rows)
    assert "long_term_enabled" not in kept
    assert "long_term_max_fires_per_day" not in kept
