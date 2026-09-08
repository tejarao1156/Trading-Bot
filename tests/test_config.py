"""Config layering: defaults, env overlay, loud coercion.

Pattern borrowed from TradingAgents default_config.py:10-69 — a single override
table, coercion driven by the type of the existing default, and a loud failure
on a malformed value rather than a silent fallback.
"""
import ast
import pathlib

import pytest

import tbot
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
    """Stated by the operator: $500 a day, 30 trades; $800 per contract.

    The per-contract cap was $150 and the operator raised it to $400. The change
    had been decided and never applied, which is why this test now pins it.
    """
    cfg = load_config(env={})
    assert cfg["daily_trading_budget"] == 1600.0
    assert cfg["max_trades_per_day"] == 30
    assert cfg["max_cost_per_contract"] == 800.0


def test_the_delta_band_reaches_what_the_contract_cap_allows():
    """The delta floor must admit something the cap can actually buy.

    Measured on the live 2026-09-08 chain, over contracts with volume inside 45
    days to expiry:

        cap $150 -- 539 affordable, max |delta| 0.184, and *nothing* at 0.20
        cap $400 -- 621 affordable, max |delta| 0.407, 23 at 0.20, 5 at 0.30

    So the $150 cap made every band from 0.20 up an empty set, and a floor of
    0.40 would have excluded the entire purchasable universe. Raising the cap to
    $400 is what makes a real delta band reachable at all.

    The floor stays low deliberately. Even at $400 the median affordable |delta|
    is 0.017: the purchasable universe is still dominated by far out-of-the-money
    contracts, and a floor set where the operator would like it to be would
    simply stop the bot proposing anything.
    """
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


def test_max_dte_is_overridable_and_not_a_hardcoded_ceiling():
    """Regression: the key was read but never declared, so it could not move.

    ``app.py`` proposes from ``week_table(..., max_dte=config.get("max_dte", 45))``
    and the dashboard's candidate table hardcodes 45 of its own. ENV_OVERRIDES is
    built from the DEFAULTS keys, so with ``max_dte`` missing from the table
    ``TBOT_MAX_DTE`` mapped to nothing and was dropped in silence: the operator
    could set it, see no error, and still get 45.
    """
    assert "max_dte" in DEFAULTS, "a key app.py reads must be declared here"
    assert load_config(env={})["max_dte"] == 45
    assert load_config(env={"TBOT_MAX_DTE": "30"})["max_dte"] == 30

    with pytest.raises(ConfigError):
        load_config(env={"TBOT_MAX_DTE": "six weeks"})


# ------------------------------------------------------- the unread-key ledger
# Keys that live in DEFAULTS and that nothing outside config.py reads. Every one
# is a promise not yet kept: the operator sets it, the value is coerced, stored
# and handed to the system, and no part of the system ever looks at it. Setting
# it appears to work and changes nothing, which is worse than the key not
# existing, because a missing key at least fails visibly.
#
# They are listed rather than deleted because the work to honour several of them
# is under way — the fee schedule, the per-contract commission and the daily
# loss kill switch all have owners — and this list is how that progress is
# measured. Wiring a key up means deleting its line here; adding a key with no
# reader fails this test.
_PENDING_KEYS = frozenset({
    "day_trade_policy",
    "fee_occ_per_contract",
    "fee_orf_per_contract",
    "fee_taf_per_contract_sell",
    "fee_sec_per_million_sell",
    "chain_poll_seconds",
    "news_poll_seconds",
    "supabase_url",
    "parquet_dir",
    "source_cboe_enabled",
    "source_alpaca_enabled",
    "source_x_syndication_enabled",
    "source_google_news_enabled",
})

# ``data_dir`` is named by no module, yet setting TBOT_DATA_DIR really does move
# the database: load_config turns it into ``sqlite_path``, and app.py opens that.
# Derivation inside load_config is not counted as a read in general, because a
# key can be turned into another key without either ever reaching the system —
# which is exactly how ``parquet_dir`` came to look wired while nothing has ever
# written a parquet file.
_LIVE_BY_DERIVATION = frozenset({"data_dir"})


def _keys_named_outside_config() -> set[str]:
    """Every DEFAULTS key that appears as a string constant elsewhere in src.

    Exact string constants read out of the AST, not a grep. A key mentioned
    inside a longer sentence is not a reader: sources.py tells the operator in
    prose that ``TBOT_SOURCE_CBOE_ENABLED`` turns Cboe off, and nothing reads it.

    ``config_table.py`` is skipped for the same reason, and it is worth naming
    because the exclusion looks like a loophole and is the opposite. Every key
    there appears in one of two tables: `BOUNDS`, which says what range a key
    may be *set* to, and `NEVER_SHARED`, which says a key may never be read from
    the settings table at all. `supabase_url` and `parquet_dir` are listed there
    precisely so that nothing reads them. Counting those mentions as readers
    would let a key be marked wired by forbidding it, which is exactly backwards.
    """
    src = pathlib.Path(tbot.__file__).parent
    skip = {"config.py", "config_table.py"}
    named: set[str] = set()
    for path in sorted(src.rglob("*.py")):
        if path.name in skip:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node.value in DEFAULTS):
                named.add(node.value)
    return named


def test_every_config_key_is_either_read_or_listed_as_pending():
    """A config key that nothing reads is a lie to the operator.

    ``max_dte`` was the reverse mistake, read but not declared. This is the other
    half of the same audit: declared but not read. Twenty of the forty-seven
    keys were in that state when this test was written.
    """
    named = _keys_named_outside_config()
    unread = {key for key in DEFAULTS if key not in named} - _LIVE_BY_DERIVATION

    undeclared = unread - _PENDING_KEYS
    assert not undeclared, (
        f"{sorted(undeclared)}: in DEFAULTS and read nowhere. Wire the key up, or "
        f"add it to _PENDING_KEYS with the reason it is not honoured yet."
    )

    stale = _PENDING_KEYS - set(DEFAULTS)
    assert not stale, (
        f"{sorted(stale)}: no longer in DEFAULTS. Delete from _PENDING_KEYS."
    )

    honoured = (_PENDING_KEYS & set(DEFAULTS)) - unread
    assert not honoured, (
        f"{sorted(honoured)}: now read by the system. Delete from _PENDING_KEYS in "
        f"the same change that wired it up — the list only earns its keep by shrinking."
    )


def test_the_learning_threshold_is_below_the_operator_number_and_only_applies_while_learning():
    """A data-collection setting, not a claim that 0.55 is a tradeable edge.

    Measured at open-quality data, the chart path only reaches the operator's
    0.75 at an RSI near 88 on five-minute bars, so at that bar the bot sits idle
    for days and the run collects nothing. That is the right bar for real money
    -- the chart's measured standalone edge is nil, 1 of 42 rules surviving over
    4,626 bars -- and the wrong bar for a run with no capital at risk whose whole
    purpose is exercising the machinery.

    It costs no statistical honesty, which is the part worth being explicit
    about: distinguishing a 55% hit rate from a coin flip takes roughly 780
    trades, so no conclusion about profitability was available at *either*
    setting over two weeks.
    """
    from tbot.compute.decision import ACT_THRESHOLD

    cfg = load_config(env={})
    assert cfg["learning_mode"] is True
    assert cfg["learning_act_threshold"] < ACT_THRESHOLD
    # Not compared against 0.5. This is the product of five factors each at
    # most 1.0 -- conviction, flow, precedent, chart and data quality -- not a
    # win rate, so a coin-flip comparison reads it as something it is not. With
    # good data and flow the quality terms alone multiply to about 0.80.
    assert cfg["learning_act_threshold"] >= 0.30, (
        "below this the product clears with no conviction at all"
    )


def test_the_daily_budget_can_afford_at_least_one_contract_at_the_cap():
    """These two limits are coupled and were left contradicting each other.

    A $500 daily budget with an $800 per-contract cap means no trade at the cap
    can ever be placed: R16 checks both, and the first contract exhausts a
    budget it was individually allowed to exceed. Measured on the live chain,
    that alone rejected 14 of 27 candidates -- and it is silent, because it
    looks like discipline and is actually prevention.
    """
    cfg = load_config(env={})
    assert cfg["daily_trading_budget"] >= cfg["max_cost_per_contract"], (
        f"a ${cfg['max_cost_per_contract']:,.0f} contract cannot be bought "
        f"inside a ${cfg['daily_trading_budget']:,.0f} daily budget"
    )


def test_the_position_cap_can_also_afford_a_contract_at_the_cap():
    """The same coupling one level up: 25% of $5,000 is $1,250, so an $800
    contract fits. A cap above the per-position limit would be unreachable for
    the same reason and just as quietly."""
    cfg = load_config(env={})
    per_position = cfg["capital"] * cfg["max_position_fraction"]
    assert per_position >= cfg["max_cost_per_contract"]


def test_the_dashboard_binds_loopback_unless_told_otherwise():
    """The page shows positions, cash and every decision, with no auth.

    Read-only and enforced so by test, which is not the same as safe to expose.
    """
    from tbot.config import load_config

    assert load_config(env={})["bind_host"] == "127.0.0.1"
    assert load_config(env={"TBOT_BIND_HOST": "0.0.0.0"})["bind_host"] == "0.0.0.0"


def test_the_bind_address_can_never_be_set_from_the_shared_settings_table():
    """A settings row that widens the bind address is a remotely triggered
    change in exposure, which is the one thing a config table must not be able
    to do. It sits beside `dry_run` for the same reason."""
    from tbot.storage.config_table import NEVER_SHARED

    assert "bind_host" in NEVER_SHARED
    assert "dry_run" in NEVER_SHARED


def test_the_server_binds_what_the_config_says():
    """`uvicorn.run(host="127.0.0.1")` was hardcoded.

    Inside a container that binds the *container's* loopback, so `-p 8787:8787`
    publishes a port nothing listens on. The healthcheck still passes, because
    it runs inside the namespace, and only a human trying to open the page finds
    out. Measured 2026-09-08: 000 from the host, 200 from inside the same
    container.
    """
    import inspect

    import tbot.app as app_mod

    src = inspect.getsource(app_mod._serve)
    assert 'host="127.0.0.1"' not in src, "the bind address is hardcoded again"
    assert 'bind_host' in src
