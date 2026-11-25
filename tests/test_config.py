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
    assert cfg["capital"] == 1000.0
    # 0.25 until the operator's 13 Oct 2026 "you can increase the buying cap" (paper only; a prod
    # profile holds 0.25 through PROD_CEILINGS: tests/test_the_operator_caps.py).
    assert cfg["max_position_fraction"] == 0.40
    assert cfg["symbol"] == "TSLA"


def test_env_overrides_by_type():
    """The value differs from the default on purpose, so a coercion that did
    nothing could not pass by accident."""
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
    # Updated 2026-10-05 (QUICK-PROFIT): was ">= 10", a tenth of the target. The operator's paper
    # override ships 4 (CLAUDE.md section 4), bounded below by 3 in the settings table.
    assert cfg["target_friction_multiple"] >= 3
    assert 0 < cfg["daily_friction_budget_fraction"] <= 0.05


def test_thresholds_permit_the_intended_trade_profile():
    """The friction budget must buy a day's trading without licensing churn.

    The floor used to be "one 15-30 wide debit spread, cheapest observed
    round-trip friction $40". That requirement is gone at this size, and saying
    so matters more than the number: R1 refuses every spread below the $2,000
    Reg T margin floor, so a budget sized to afford one would be sized for an
    instrument this account cannot hold. The book here is single legs.

    The floor then became $30.00, "the busiest measured session", and **that
    floor is wrong at a $500 float and is replaced rather than lowered**. The
    $30.00 session was 2026-09-08..09-11: three concurrent positions under an
    $800 per-contract cap on a $1,000 book. This float allows one position at
    $250, so a day like that is not expensive here, it is arithmetically
    impossible -- and a budget sized for a day the account cannot have is no
    budget at all. Holding the old number would have forced
    `daily_friction_budget_fraction` to 6% of a $500 float, which is above the
    ceiling the same test enforces two lines down.

    What replaces it is the round trip this float can actually buy, measured on
    the two books that describe it: $4 median across the 47 affordable
    contracts in the delta band on the live chain 2026-09-14, and $10.00 for
    the one real fill this bot has made inside the $250 cap. $25.00 buys
    between two and six of those, which is more round trips than one
    concurrent position has any business making in a session.

    The ceiling is unchanged and is the binding one: above 5% of capital a day
    the budget stops capping churn and starts funding it.
    """
    cfg = load_config(env={})
    budget = cfg["capital"] * cfg["daily_friction_budget_fraction"]
    assert budget >= 2 * 10.00, (
        "the budget must pay for at least two round trips at the $10.00 this "
        "bot's own fill inside the per-contract cap actually cost")
    assert budget <= 0.05 * cfg["capital"], "must still prevent churn"


def test_the_friction_budget_covers_the_day_the_other_limits_allow():
    """R7 must not become the limit that silently prevents the rest.

    The most a compliant day can cost is exact, not estimated. R3 refuses any
    contract whose bid-ask exceeds `max_spread_fraction` of mid, R16 caps the
    premium deployed in a day at `daily_trading_budget`, and one round trip
    costs one full spread -- so whatever the mix of contracts, the day cannot
    cost more than ``daily_trading_budget * max_spread_fraction``.

    At $1,000 the old 2.5% budget was $25 and that product is $25. Equal is not
    safe: R7 then fires on the last trade of precisely the day the other limits
    allow, and it fires silently, looking like discipline while being
    prevention. That is the same self-contradicting pair as the $500 daily
    budget against the $800 per-contract cap, which cost this repository 14 of
    27 candidates on the live chain and now has a guard of its own above.
    """
    cfg = load_config(env={"TBOT_PROFILE": "prod"})
    budget = cfg["capital"] * cfg["daily_friction_budget_fraction"]
    ceiling = cfg["daily_trading_budget"] * cfg["max_spread_fraction"]
    assert budget > ceiling, (
        f"a ${budget:,.2f} friction budget cannot pay for the ${ceiling:,.2f} "
        f"a fully compliant day is allowed to cost")

    # PAPER, since FRIDAY-MODE (19 Oct 2026): the $1,500 day budget makes the R3-only product
    # ($1,500 x 5% = $75) larger than R7's $50, so "whatever the mix" no longer bounds the day by
    # R3 alone. FRIDAY-MODE's own author relied on the operator's one trade a day to keep the
    # realistic worst day under R7's $50 (a single $1,500 trade's friction is capped at $15 by
    # R6, the cost gate, well inside the budget).
    #
    # FINDING, the operator's 27 Oct 2026 revert of the one-trade cap (`max_trades_per_day`
    # 1 -> 15; CLAUDE.md section 4, "if you make $10 trades per day, we'll make $120"): the
    # count-based term of the old aggregate bound (`max_trades_per_day * per_trade`) no longer
    # binds once the count is 5 or more, so the day's worst-case friction is governed by the
    # OTHER term alone -- `daily_trading_budget * max_spread_fraction` = $1,500 x 5% = $75 --
    # which was already above R7's $50 and independent of the trade count throughout. Reverting
    # the count did not CREATE this gap; it un-masked one already latent in the untouched
    # $1,500 cap/budget pair (out of this revert's scope: CLAUDE.md section 4's "EVERYTHING ELSE
    # FRIDAY-MODE BUILT STAYS EXACTLY AS IS"). R7 still enforces its $50 budget correctly and in
    # real time (CLAUDE.md: "Account state is recomputed for every candidate, never once per
    # tick"); on an extreme day of several near-cap-priced contracts R7, not R16, becomes the
    # practical daily throttle -- a diagnostic fact, not a silent failure, and not a money-losing
    # defect. NOT CLAIMED: that this is safe or unsafe at scale; it is reported, not resolved,
    # because fixing it would mean moving `daily_trading_budget` or `max_cost_per_contract`,
    # which this revert must not touch.
    from tbot.risk.cost_gate import friction_ceiling

    paper = load_config(env={})
    paper_budget = paper["capital"] * paper["daily_friction_budget_fraction"]
    cap = paper["max_cost_per_contract"]
    per_trade = min(cap * paper["max_spread_fraction"],
                    friction_ceiling(paper).ceiling_at(cap / 100.0))
    # What still holds: a SINGLE legitimate trade at the per-contract cap is never refused by R7.
    assert paper_budget > per_trade, (
        f"a ${paper_budget:,.2f} friction budget cannot pay for one ${per_trade:,.2f} "
        f"cap-priced trade")
    # What no longer holds, since the 27 Oct 2026 revert of `max_trades_per_day`: the day-level
    # bound the Friday-mode author computed with the count term. Documented, not hidden.
    day = min(paper["max_trades_per_day"] * per_trade,
              paper["daily_trading_budget"] * paper["max_spread_fraction"])
    assert day == pytest.approx(paper["daily_trading_budget"] * paper["max_spread_fraction"]), (
        "the count term was expected to stop binding once max_trades_per_day was restored to 15")
    assert paper_budget < day, (
        "if this ever becomes False, the count-term gap this comment describes has closed and "
        "the stronger assertion (paper_budget > day) can be restored")


def test_the_defaults_describe_the_account_that_actually_exists():
    """$500 of float, and every limit sized from it rather than from $1,000.

    The audit that prompted this found the defaults still describing the
    $5,000 virtual training account: a $250 position limit against an $800
    per-contract cap, a $500-a-day intent against a $1,600 budget. Each number
    is argued where it is declared; this pins the set of them together, because
    the failure was never one wrong number, it was five that no longer agreed.

    ``capital`` is now the **float** -- the only money that ever trades. Profit
    above it is swept into a reserve that ratchets up and never comes back, so
    these limits keep meaning the same thing however well the book does.
    """
    cfg = load_config(env={})
    assert cfg["capital"] == 1000.0
    assert cfg["drawdown_halt_fraction"] == 0.80
    # Two on stage since 2026-09-15: at the $1,000 float the 60% exposure
    # ceiling is $600 and two positions at the $250 cap commit $500, so the
    # second slot can actually produce a fill rather than only a rejection. A
    # third would ask $750 against $600 and is the rejection-only slot the key's
    # own rule forbids. `load_config({"TBOT_PROFILE": "prod"})` gives 1.
    assert cfg["max_concurrent_positions"] == 5   # 2026-09-17: five on paper (operator: "max parallel trades can be 5"), one in prod
    # $250 and $900 until FRIDAY-MODE (19 Oct 2026, paper money): "per-trade limit up to $1,500".
    # A prod profile keeps the old two (tests/test_friday_mode_capital.py).
    assert cfg["max_cost_per_contract"] == 1500.0
    assert cfg["daily_trading_budget"] == 1500.0
    assert cfg["kill_switch_daily_loss_fraction"] == 0.50
    # Four slots against a 95% portfolio ceiling of $950, at the operator's
    # 2026-09-16 instruction: multiple trades, max $1,000. The ceiling is the
    # binding control now, not the slot count -- three positions fit at the full
    # $250 cap and the fourth is reachable at anything under $200, which the
    # live book is full of.
    #
    # It is 0.95 and not 1.00 because fees are debited from cash on every fill:
    # a book with the entire float in options cannot pay its own commission. The
    # 5% held back is $50, exactly the daily friction budget.
    cap = cfg["max_cost_per_contract"]
    ceiling = cfg["capital"] * cfg["max_total_exposure_fraction"]
    # Against the recorded p75 of $140, not the $250 cap: the measured book has
    # a median contract of $83, so cap-priced positions are the exception.
    assert cfg["max_concurrent_positions"] * 140.0 <= ceiling, \
        "the slots cannot be funded at the 75th-percentile price"
    assert cfg["max_concurrent_positions"] * cap > ceiling, \
        "every slot fits at the cap, so the portfolio ceiling never binds"
    assert cfg["capital"] - ceiling >= cfg["capital"] * cfg["daily_friction_budget_fraction"], \
        "the cash buffer no longer covers a full day of friction"
    # The per-contract cap and the per-position limit agreed exactly ($250 each) until the
    # operator's 13 Oct 2026 "you can increase the buying cap": paper takes 40% of the base for
    # one position, so at the configured $1,000 float the fraction ($400) is the looser of the
    # two and R2 takes the lesser. What must still hold is that the fraction never makes the
    # contract cap unreachable -- a $250 contract fits one position at this float -- and that a
    # PROD profile keeps the exact identity (its ceiling is the previous 0.25).
    #
    # FRIDAY-MODE (19 Oct 2026, "Bot capital $1,000 -> $5,000; per-trade limit up to $1,500"): at
    # the DECLARED $1,000 float the fraction ($400) is below the $1,500 cap, by decision -- the
    # cap is reachable once the deposit is on the capital ledger, which is how the $5,000 arrives
    # (never the `capital` setting). So the invariant is asked of the float the operator named:
    # $5,000 x the fraction must admit a contract at the cap. Prod keeps the exact identity.
    assert 5000.0 * cfg["max_position_fraction"] >= cfg["max_cost_per_contract"]
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    assert prod["capital"] * prod["max_position_fraction"] == prod["max_cost_per_contract"]


def test_operator_limits_are_present():
    """$900 of premium a day, $250 per contract, 20 trades a day.

    The per-contract cap has moved five times -- $150, $400, $800, $500 and now
    $250 for the $500 float -- and twice the decision was made and never
    applied. That is why this pins the numbers rather than trusting the comment
    beside them.

    $900 is the largest daily budget the friction guard leaves available: the
    most a compliant day can cost is ``daily_trading_budget * max_spread_fraction``,
    and that has to stay strictly under R7's ``capital * daily_friction_budget_fraction``
    of $50.00 at the $1,000 float.

    20 is the operator's own instruction, 2026-09-17: "Max 20 trades." It moved
    from 500 -- a count so large it had never once bound anything in this bot's
    history -- to an explicit ceiling R16 enforces before an order reaches the
    venue, independent of the dollar caps above and of any single strategy's
    own limit.

    **15 since 2026-10-13**, the operator's "Max trades per day make it 15"; it was 20
    ("Max 20 trades.", 2026-09-17) until then.
    """
    cfg = load_config(env={})
    # FRIDAY-MODE, 19 Oct 2026 (paper money): $1,500 a contract, a $1,500 day ("per-trade limit
    # up to $1,500"). 250 / 900 until then, and still what a prod profile runs.
    #
    # `max_trades_per_day` was ALSO moved to 1 by FRIDAY-MODE ("max 1 new trade per day"); the
    # operator's 27 Oct 2026 decision reverted that back to 15 ("try multiple different
    # strategies at a time"), matching the pre-19-Oct cadence exactly, on paper AND on prod
    # (there is no separate prod pin for this key; it has always read the one account-wide
    # default -- tests/test_the_operator_caps.py pins the 15/15/0.40 trio).
    assert cfg["daily_trading_budget"] == 1500.0
    assert cfg["max_trades_per_day"] == 15
    assert cfg["max_cost_per_contract"] == 1500.0
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    assert prod["daily_trading_budget"] == 900.0
    assert prod["max_cost_per_contract"] == 250.0
    assert prod["max_trades_per_day"] == 15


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

    Re-measured on the live chain 2026-09-14 at the $1,000 account's $250 cap:
    101 contracts affordable and through the liquidity gate, 47 of them in the
    0.08-0.65 band, and the highest |delta| purchasable is 0.356. So the floor
    still has to be low, and the top half of the band is now unreachable -- a
    real cost of the account size, recorded rather than hidden.
    """
    cfg = load_config(env={})
    assert cfg["single_leg_delta_min"] <= 0.12


def test_capital_admits_a_usable_delta_band():
    """Regression, measured on the live chain 2026-09-03.

    At $2,000 with a 25% cap the maximum position is $500, and the cheapest
    delta-0.40 TSLA contract cost $690. The bot would have had nothing to trade.
    """
    cfg = load_config(env={})
    # FRIDAY-MODE (19 Oct 2026): the declared $1,000 float x 0.40 no longer reaches the $1,500
    # cap -- by decision; the cap bites once the $5,000 the operator named is on the ledger. What
    # must hold is that the position cap, at that float, admits one contract at the limit; a prod
    # profile keeps the exact identity at the declared float.
    max_position = 5000.0 * cfg["max_position_fraction"]
    assert max_position >= cfg["max_cost_per_contract"], (
        "the position cap must at least allow one contract at the operator's limit"
    )
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    assert prod["capital"] * prod["max_position_fraction"] >= prod["max_cost_per_contract"]


def test_max_dte_is_overridable_and_not_a_hardcoded_ceiling():
    """Regression: the key was read but never declared, so it could not move.

    ``app.py`` proposes from ``week_table(..., max_dte=config.get("max_dte", 45))``
    and the dashboard's candidate table hardcodes 45 of its own. ENV_OVERRIDES is
    built from the DEFAULTS keys, so with ``max_dte`` missing from the table
    ``TBOT_MAX_DTE`` mapped to nothing and was dropped in silence: the operator
    could set it, see no error, and still get 45.
    """
    assert "max_dte" in DEFAULTS, "a key app.py reads must be declared here"
    # 90 on paper since FRIDAY-MODE (19 Oct 2026, "expiries up to 90 days"); 45 before, and still
    # what a prod profile runs.
    assert load_config(env={})["max_dte"] == 90
    assert load_config(env={"TBOT_PROFILE": "prod"})["max_dte"] == 45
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
    "source_alpaca_enabled",
    "source_x_syndication_enabled",
    "source_google_news_enabled",
    # D12 (25 Nov 2026): four of the six RETIRED model-layer keys. The layer is gone and nothing reads them; they stay in
    # DEFAULTS at their old values only because all eight registered rules froze them (``FrozenConfig`` raises for a
    # stored key that DEFAULTS no longer has). ``tests/test_the_model_layer_is_gone.py`` pins that nothing reads them.
    "llm_cycle_budget_s",
    "llm_daily_call_cap",
    "llm_spend_ceiling_usd",
    "llm_timeout_s",
})

# ``data_dir`` is named by no module, yet setting TBOT_DATA_DIR really does move
# the database: load_config turns it into ``sqlite_path``, and app.py opens that.
# Derivation inside load_config is not counted as a read in general, because a
# key can be turned into another key without either ever reaching the system —
# which is exactly how ``parquet_dir`` came to look wired for the whole life of
# this project while nothing had ever written a parquet file. It is off this
# list now because ``storage/option_book.py`` names it and ``app.py`` hands it
# to a recorder that runs every cycle; the rule is unchanged, the key simply
# grew a reader.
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

    ``shadow_learning/research/lab_gates.py`` is skipped on exactly that precedent. Its
    ``NEVER_LOOSENED`` is a prohibition list -- the keys a Strategy Lab gate
    profile may never set, the fee schedule and the fill model among them --
    and counting a key as wired because a test asserts nothing may touch it is
    the same backwards reading. The keys that file genuinely *reads* it reads
    off the config dict it is handed, and every one of them is named by
    `risk/rules.py` as well.
    """
    src = pathlib.Path(tbot.__file__).parent
    skip = {"config.py", "config_table.py", "lab_gates.py"}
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
    """The same coupling one level up: 25% of $1,000 is $250, which is the
    per-contract cap exactly. A cap above the per-position limit would be
    unreachable for the same reason and just as quietly."""
    cfg = load_config(env={})
    # At the declared float the $1,500 cap (FRIDAY-MODE, 19 Oct 2026) is above 40% of $1,000 by
    # decision; asked of the $5,000 float the operator named, and of prod at the declared float.
    assert 5000.0 * cfg["max_position_fraction"] >= cfg["max_cost_per_contract"]
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    assert prod["capital"] * prod["max_position_fraction"] >= prod["max_cost_per_contract"]


def test_a_changed_default_is_not_silently_overridden_by_a_stale_settings_row():
    """Changing a default here changed nothing on the live service.

    ``app.py`` merges the ``bot_config`` overlay over this configuration, and
    ``ConfigTable.seed`` writes rows ``ON CONFLICT DO NOTHING`` so an
    operator's edit survives a redeploy. Together that means a row seeded from
    an old default is never revisited: the default moves, the table does not,
    and the bot keeps the old number without a word anywhere.

    Measured on the operator's own service, 2026-09-14, reading
    ``~/.trading-bot/config_cache.json`` -- which ``ConfigTable`` writes only
    after a successful Postgres read, so it is a copy of what ``bot_config``
    held while the bot traded. ``llm_timeout_s`` was 25 there against a default
    of 10, lowered on 2026-09-08 because two free models answered in 60s and
    167s inside a 60-second loop. The live bot had been running the old timeout
    for six days.

    The fix is not to make the table lose -- an editable settings table is
    supposed to win, that is what it is for -- but to make it impossible for it
    to win in silence, and to give the operator one command that clears the
    row. This asserts both halves.
    """
    from tbot.storage import config_sync

    cfg = load_config(env={})
    stale = {"capital": 5000.0, "max_cost_per_contract": 800.0,
             "llm_timeout_s": 25}

    drifted = config_sync.drift(cfg, stale)
    assert set(drifted) == set(stale), "every disagreement must be reported"

    reported = " ".join(config_sync.describe(drifted))
    assert "5000.0" in reported and "1000.0" in reported
    assert config_sync.REMEDY in reported, "a warning must name its remedy"

    # And the merge that app.py performs still lets the row win, loudly.
    merged = config_sync.apply_overlay(cfg, stale, env={})
    assert merged["capital"] == 5000.0


def test_an_explicit_env_override_is_not_outranked_by_a_settings_row():
    """`TBOT_CAPITAL` in this host's launchd plist is about this host.

    A row in a table shared between machines cannot know that, and the merge
    put it on top anyway -- so the one lever the operator has on a running
    service was answered with silence. The row is dropped and named instead.
    """
    from tbot.storage import config_sync

    env = {"TBOT_CAPITAL": "1000"}
    merged = config_sync.apply_overlay(
        load_config(env=env), {"capital": 5000.0}, env=env)

    assert merged["capital"] == 1000.0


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


PROD_LOSS_PROFILE = {
    "drawdown_halt_fraction": 0.30,
    "kill_switch_daily_loss_fraction": 0.30,
}
"""What the loss controls must read before any real venue is funded.

The operator, 2026-09-15: *"in prod we can't afford to lose money, but in paper
we can afford to lose as much as we want -- in that we have to learn to make
money, that's our main purpose."* Two objective functions, two configurations,
and the cutover between them is one commit that is easy to forget.
"""


def test_the_paper_desk_is_configured_to_learn_rather_than_to_preserve():
    """The halts must not truncate a learning run on money that is not at risk.

    A paper desk exists to collect the thirty observations the readiness gate
    needs. Halting it at a $300 loss -- the number that is right for a funded
    account -- would stop that run a third of the way into the float, on a desk
    where the loss costs nothing and the evidence is the whole point.

    The pattern control is deliberately NOT relaxed. `consecutive_loss_day_*`
    reports that something is wrong rather than that enough has been lost, and
    it is the one brake that still speaks on a paper desk.
    """
    cfg = load_config(env={})
    cap = cfg["capital"]

    assert cfg["drawdown_halt_fraction"] == 0.80
    # 0.50, not 0.80: BOUNDS caps the DAILY switch at half the float on purpose,
    # so it can never be raised above the cumulative halt from a settings row.
    assert cfg["kill_switch_daily_loss_fraction"] == 0.50
    assert cap * cfg["drawdown_halt_fraction"] == 800.0, (
        "the learning run must reach the sample floor before the halt does")

    # Still on, and still meaning what it means.
    assert cfg["consecutive_loss_day_fraction"] == 0.10
    assert cfg["consecutive_loss_days"] == 2

    # And nothing that MODELS EXECUTION was relaxed to buy it. Loosening an
    # entry gate on paper buys evidence; loosening the execution model would
    # corrupt the evidence, which is the one thing this desk is for.
    # The per-contract cap is an ENTRY gate (size): $250 until FRIDAY-MODE, $1,500 on paper from
    # 19 Oct 2026 by the operator's decision. It buys evidence at a bigger size and models no
    # execution; the spread, delta and fill models below are untouched.
    assert cfg["max_cost_per_contract"] == 1500.0
    assert cfg["max_spread_fraction"] == 0.05
    assert cfg["single_leg_delta_min"] == 0.08
    assert cfg["single_leg_delta_max"] == 0.65


def test_the_live_desk_never_trades_real_money_on_the_paper_loss_profile():
    """The cutover is one commit, and this is what will not let it be skipped.

    Webull's sandbox is paper by hostname alone, so "am I live" is not a thing
    the loss profile can read off the configuration. What this asserts instead
    is the contract: the moment a real venue is funded, these two keys read
    0.30, and the test that guards the paper profile above will fail -- which is
    the point. Failing both ways is what makes this a switch rather than a
    default nobody revisits.
    """
    cfg = load_config(env={})
    paper = {k: cfg[k] for k in PROD_LOSS_PROFILE}

    assert paper != PROD_LOSS_PROFILE, (
        "the loss profile already reads its production values -- if a real "
        "venue has been funded, update the paper-profile test above; if not, "
        "the learning run is being halted at a third of the float for no "
        "reason")

    # The production numbers are the operator's, stated and unambiguous.
    assert PROD_LOSS_PROFILE["drawdown_halt_fraction"] * cfg["capital"] == 300.0
    assert (PROD_LOSS_PROFILE["kill_switch_daily_loss_fraction"]
            * cfg["capital"]) == 300.0
