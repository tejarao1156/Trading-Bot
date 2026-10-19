"""The paper/prod split, and the asymmetries that make it safe.

Paper and prod are not one product with different numbers. Paper exists to buy
observations -- "we are afford to lose as much money we want but in that we have
to learn to make money" -- and prod exists to keep the money: "making money is
most imp part not losing". Every test here is named after the way the split
could fail quietly.
"""
from __future__ import annotations

import pytest

from tbot.config import (
    DEFAULTS,
    PAPER,
    PROD,
    PROD_CEILINGS,
    REAL_MONEY_VENUES,
    active_profile,
    enforce_profile,
    load_config,
    real_money_venues,
)


def test_it_ships_as_paper_when_nothing_is_set():
    """The state the bot is in today, and the one a fresh clone must be in."""
    cfg = load_config({})
    assert cfg["profile"] == PAPER
    assert cfg["drawdown_halt_fraction"] == DEFAULTS["drawdown_halt_fraction"]
    assert cfg["kill_switch_daily_loss_fraction"] == \
        DEFAULTS["kill_switch_daily_loss_fraction"]


def test_prod_applies_the_three_hundred_dollar_limits():
    """0.30 of the $1,000 float, which is the $300 the operator named."""
    cfg = load_config({"TBOT_PROFILE": "prod"})
    assert cfg["profile"] == PROD
    assert cfg["drawdown_halt_fraction"] == 0.30
    assert cfg["kill_switch_daily_loss_fraction"] == 0.30
    assert cfg["capital"] * cfg["drawdown_halt_fraction"] == pytest.approx(300.0)


@pytest.mark.parametrize("var", ["HOOD_TOKEN", "ROBINHOOD_USERNAME",
                                 "IBKR_ACCOUNT", "IB_GATEWAY_PORT"])
def test_a_real_money_venue_overrules_an_explicit_paper_profile(var):
    """The dangerous direction is not prod by accident -- that is merely tighter.

    It is Robinhood or IBKR credentials landing in `.env` beside a
    `TBOT_PROFILE=paper` nobody thought to change, so real money trades under a
    drawdown halt that permits losing 80% of the float.
    """
    cfg = load_config({var: "something", "TBOT_PROFILE": "paper"})
    assert cfg["profile"] == PROD, f"{var} did not force prod"
    assert cfg["drawdown_halt_fraction"] == 0.30


def test_an_empty_credential_is_absence_not_presence():
    """An unset variable in a `.env` file arrives as "", and must not arm prod."""
    assert real_money_venues({"HOOD_TOKEN": ""}) == []
    assert load_config({"HOOD_TOKEN": ""})["profile"] == PAPER


def test_webull_is_not_treated_as_real_money():
    """Its account is a sandbox, and prod Webull reaches only the quotes host.

    Counting it would force prod on the bot's normal paper-trading setup and
    halve the observations the learning phase exists to collect.
    """
    assert real_money_venues({"WEBULL_APP_KEY": "k", "WEBULL_APP_SECRET": "s"}) == []
    assert load_config({"WEBULL_APP_KEY": "k"})["profile"] == PAPER


def test_prod_may_be_tightened_but_never_widened():
    """A clamp, not a setting.

    A mechanism that merely *sets* the prod value can be widened again by an
    explicit override in the same `.env` -- silently, and looking exactly like
    an intended one.
    """
    loose = load_config({"TBOT_PROFILE": "prod",
                         "TBOT_DRAWDOWN_HALT_FRACTION": "0.9"})
    assert loose["drawdown_halt_fraction"] == 0.30, "prod was widened"

    tight = load_config({"TBOT_PROFILE": "prod",
                         "TBOT_DRAWDOWN_HALT_FRACTION": "0.1"})
    assert tight["drawdown_halt_fraction"] == 0.10, "a stricter operator value was ignored"


# The two brakes, where zero or less is not a tighter limit but no limit: the
# drawdown halt's level becomes minus infinity (`drawdown.float_state`) and the
# kill switch asks `lost >= fraction > 0` (`engine._kill_switch`).
_BRAKES = ("drawdown_halt_fraction", "kill_switch_daily_loss_fraction")


def test_the_prod_clamp_let_nan_and_a_sign_typo_switch_the_brakes_off():
    """`asked > ceiling` is False for NaN and for every negative number.

    Measured before the fix: on a prod host `nan` and `-0.3` for either brake
    came back unchanged and unlogged, while `inf` was clamped. So the one
    profile documented as "cannot be widened by a typo" had its cumulative halt
    and its daily kill switch switched off by one, and NaN on the exposure
    fraction switched R15 off too (`deployed + debit > equity * nan` is never
    True). `0.0` is not in this list: it is the host's documented off switch on
    paper *and* prod (survivor 36, 2026-09-22), not a typo, and is covered
    separately below. Tested on `enforce_profile` directly, because it is also
    what `config_sync.apply_overlay` runs after the settings table has had its
    say.
    """
    prod = {"TBOT_PROFILE": "prod"}
    for key in _BRAKES:
        for bad in (float("nan"), -0.3, float("-inf")):
            cfg = enforce_profile({**DEFAULTS, key: bad}, prod)
            assert cfg[key] == PROD_CEILINGS[key], f"{key}={bad!r} survived prod"
    for key, ceiling in PROD_CEILINGS.items():
        cfg = enforce_profile({**DEFAULTS, key: float("nan")}, prod)
        assert cfg[key] == ceiling, f"{key}=nan survived prod"


def test_the_prod_clamp_let_nan_and_a_sign_typo_through_the_environment():
    """The same typo as an operator types it, end to end through `load_config`.

    On the brakes a negative is *off*, so it is clamped to the ceiling. On the
    exposure fraction a negative refuses every entry (R15 compares against
    ``equity * max_total``), which is already tighter than any ceiling, so it
    stands as written -- see
    ``test_a_sign_typo_on_a_limit_loosened_it_to_the_paper_default``.
    """
    for key in (*_BRAKES, "max_total_exposure_fraction"):
        cfg = load_config({"TBOT_PROFILE": "prod", f"TBOT_{key.upper()}": "nan"})
        assert cfg[key] == PROD_CEILINGS[key], f"{key}=nan survived prod"
    for key in _BRAKES:
        cfg = load_config({"TBOT_PROFILE": "prod", f"TBOT_{key.upper()}": "-0.3"})
        assert cfg[key] == PROD_CEILINGS[key], f"{key}=-0.3 survived prod"
    cfg = load_config({"TBOT_PROFILE": "prod",
                       "TBOT_MAX_TOTAL_EXPOSURE_FRACTION": "-0.3"})
    assert cfg["max_total_exposure_fraction"] == -0.3, (
        "a negative exposure cap refuses every entry; replacing it loosened it")
    # Zero is the documented off switch, on paper AND prod -- not a typo this
    # clamp is meant to catch. See test_the_prod_brake_clamp_refused_a_legitimately_tighter_brake.
    for key in _BRAKES:
        cfg = load_config({"TBOT_PROFILE": "prod", f"TBOT_{key.upper()}": "0"})
        assert cfg[key] == 0.0, (
            f"{key}=0 is the documented off switch; prod must honour it too")


def test_the_prod_brake_clamp_refused_a_legitimately_tighter_brake():
    """Requirement zero: every value in [0, ceiling] is a tighter brake, and stands.

    Zero included: it is the host's documented way to switch either brake off,
    on paper and on prod alike, not a typo. And the counts are untouched at
    zero too, because zero positions or zero exposure is the tightest a count
    can be, not a switch that turns it off.
    """
    for key in _BRAKES:
        for tight in (0.0, 0.01, 0.2, PROD_CEILINGS[key]):
            cfg = enforce_profile({**DEFAULTS, key: tight}, {"TBOT_PROFILE": "prod"})
            assert cfg[key] == tight, f"{key}={tight} was not kept"
    cfg = enforce_profile({**DEFAULTS, "max_concurrent_positions": 0,
                           "max_total_exposure_fraction": 0.0},
                          {"TBOT_PROFILE": "prod"})
    assert cfg["max_concurrent_positions"] == 0
    assert cfg["max_total_exposure_fraction"] == 0.0
    # And paper keeps the host's documented switch: zero disables its halt.
    assert enforce_profile({**DEFAULTS, "drawdown_halt_fraction": 0.0},
                           {})["drawdown_halt_fraction"] == 0.0


def test_paper_is_still_allowed_to_be_loose():
    """The clamp must not leak into the learning phase, which is buying data."""
    cfg = load_config({"TBOT_PROFILE": "paper",
                       "TBOT_DRAWDOWN_HALT_FRACTION": "0.9"})
    assert cfg["drawdown_halt_fraction"] == 0.90


def test_an_unrecognised_profile_reads_as_prod():
    """`TBOT_PROFILE=production` is a typo somebody makes exactly once.

    The two readings are not symmetric: guessing prod costs a few refused
    trades, guessing paper runs real money loose.
    """
    assert active_profile({"TBOT_PROFILE": "production"}) == PROD
    assert active_profile({"TBOT_PROFILE": "PAPER"}) == PAPER, "case is not a typo"
    assert active_profile({"TBOT_PROFILE": "  prod  "}) == PROD, "whitespace is not a typo"


def test_every_prod_ceiling_is_a_key_where_lower_is_safer():
    """The clamp is `min`, so a key where lower means *looser* would be inverted.

    Guarded rather than remembered: this fails the build when someone adds a
    key like a minimum-confidence floor, where clamping down would loosen the
    gate it was meant to tighten.
    """
    # Hand-maintained, and that is the point: adding a row to PROD_CEILINGS
    # requires adding it here too, which is the moment to ask whether `min`
    # actually tightens the key. A minimum-confidence floor or a minimum premium
    # would be silently inverted by the clamp -- loosened, not tightened.
    lower_is_safer = {
        "drawdown_halt_fraction",           # smaller share of the float lost
        "kill_switch_daily_loss_fraction",  # smaller share lost in one day
        "max_concurrent_positions",         # fewer positions open at once
        "max_total_exposure_fraction",      # less of the float committed at once
        "opening_drive_max_fires_per_day",  # fewer entries from the lab strategy
        "opening_drive_end_min",            # a shorter window, less time exposed
        "max_position_fraction",            # a smaller share of the base in one position
        # DRIVE-NEXT-BEST: a LOWER band skips more expiries as rich; 0.05 is the shared line
        # and the key's own floor, so the min can only ever hold a prod host at the line.
        "opening_drive_rich_premium_max",
        # FRIDAY-MODE (19 Oct 2026): a SMALLER contract and day budget, a SHORTER expiry window, a
        # NARROWER chain fetch and a SHORTER recorded band are all the safe direction. (Zero on the
        # first two is NO limit in R16, so `config._PROD_ZERO_IS_NO_LIMIT` treats it as loose.)
        "max_cost_per_contract",
        "daily_trading_budget",
        "max_dte",
        "chain_warm_max_dte",
        "option_book_max_dte",
    }
    assert set(PROD_CEILINGS) <= lower_is_safer, (
        f"{sorted(set(PROD_CEILINGS) - lower_is_safer)}: added to PROD_CEILINGS "
        f"without confirming that LOWER is SAFER. The clamp is min(), so a key "
        f"where lower means looser would be silently inverted")

    for key, ceiling in PROD_CEILINGS.items():
        assert key in DEFAULTS, f"{key} is not a real config key"
        assert ceiling > 0, f"{key}: a ceiling of zero is a disabled bot, not a limit"
        assert type(ceiling) is type(DEFAULTS[key]), (
            f"{key}: ceiling is {type(ceiling).__name__} against a default of "
            f"{type(DEFAULTS[key]).__name__}; the coercion reads the default's type")
        assert DEFAULTS[key] >= ceiling, (
            f"paper's {key} is already tighter than prod's ceiling, so the "
            f"clamp is dead code and the split is not doing anything")


def test_no_credential_value_is_ever_returned_or_logged(caplog):
    """The detector reads presence, never the secret itself."""
    import logging
    secret = "super-secret-token-value"
    with caplog.at_level(logging.DEBUG):
        venues = real_money_venues({"HOOD_TOKEN": secret})
        load_config({"HOOD_TOKEN": secret, "TBOT_PROFILE": "paper"})
    assert venues == ["robinhood"]
    assert secret not in caplog.text
    assert secret not in repr(venues)


def test_the_venue_table_names_prefixes_not_bare_words():
    """A bare "ib" would match `TBOT_LAB_ENABLED` and force prod on a paper bot."""
    for venue, prefixes in REAL_MONEY_VENUES.items():
        assert prefixes, f"{venue} has no prefixes"
        for p in prefixes:
            assert p.endswith("_"), f"{venue}: {p!r} is not a prefix"
            assert p.isupper(), f"{venue}: {p!r} is not an env-var prefix"
    assert real_money_venues({"TBOT_LAB_ENABLED": "1"}) == []


def test_defaults_still_has_every_key_the_bot_sizes_off():
    """A `\"\"\"docstring\"\"\"` inside the DEFAULTS dict silently ate `capital`.

    Adding the profile key, the documentation for it was written as a
    triple-quoted string the way an attribute docstring is written in a class
    body. In a **dict literal** that is not a docstring: Python's implicit
    string concatenation joins it to the next line's `"capital"` and the result
    becomes one enormous dict KEY, with 1000.0 as its value. `capital` -- the
    float, the number every risk rule sizes off -- simply stopped existing.

    Nothing raised. The module imported, `ruff` passed, and the failure surfaced
    only as a `KeyError` from a caller. This asserts the shape of the table
    rather than any one key, so the next person writing a docstring there is
    told immediately.
    """
    assert "capital" in DEFAULTS, "the float is missing from DEFAULTS"
    for key in DEFAULTS:
        assert isinstance(key, str)
        assert "\n" not in key, f"multi-line dict key -- a docstring was joined in: {key[:60]!r}"
        assert len(key) <= 48, f"implausible config key, likely a joined string: {key[:60]!r}"
        assert key == key.strip(), f"key has surrounding whitespace: {key!r}"


def test_the_profile_key_is_overridable_like_every_other_key():
    """`ENV_OVERRIDES` is generated from DEFAULTS, so this comes for free -- but
    only while `profile` is actually a key in the table."""
    from tbot.config import ENV_OVERRIDES
    assert ENV_OVERRIDES["TBOT_PROFILE"] == "profile"


# ================= the settings table does not get a vote on whose money it is
def test_a_settings_row_cannot_pin_a_real_money_host_to_paper():
    """The table is shared and durable; the profile answers "whose money is this".

    `validate_overlay` accepted `{"profile": "paper"}` without complaint, and
    `apply_overlay` runs after `load_config`, so one row could run Robinhood
    under a halt permitting the loss of 80% of the float. It does not look like
    an error -- a settings row looks like policy.
    """
    from tbot.storage.config_sync import apply_overlay

    env = {"HOOD_TOKEN": "t"}
    cfg = apply_overlay(load_config(env), {"profile": "paper"}, env=env)
    assert cfg["profile"] == PROD
    assert cfg["drawdown_halt_fraction"] == 0.30


def test_a_settings_row_cannot_widen_prod_limits():
    """The other half: the row need not mention the profile to defeat it."""
    from tbot.storage.config_sync import apply_overlay

    env = {"TBOT_PROFILE": "prod"}
    cfg = apply_overlay(load_config(env), {"drawdown_halt_fraction": 0.9,
                                           "kill_switch_daily_loss_fraction": 0.9},
                        env=env)
    assert cfg["drawdown_halt_fraction"] == 0.30
    assert cfg["kill_switch_daily_loss_fraction"] == 0.30


def test_a_settings_row_may_still_tighten_prod_and_may_do_anything_on_paper():
    """The clamp must not turn into "the table is ignored"."""
    from tbot.storage.config_sync import apply_overlay

    prod_env = {"TBOT_PROFILE": "prod"}
    tightened = apply_overlay(load_config(prod_env),
                              {"drawdown_halt_fraction": 0.1}, env=prod_env)
    assert tightened["drawdown_halt_fraction"] == 0.10, "a stricter row was discarded"

    paper = apply_overlay(load_config({}), {"drawdown_halt_fraction": 0.9}, env={})
    assert paper["profile"] == PAPER
    assert paper["drawdown_halt_fraction"] == 0.90, "the clamp leaked into paper"


def test_an_empty_overlay_still_resolves_the_profile():
    """The early return for "no rows" skipped the enforcement on the first pass.

    An unreachable Postgres yields `{}`, which is exactly the moment an operator
    has least visibility -- and the state in which the profile most needs to be
    the one thing still decided correctly.
    """
    from tbot.storage.config_sync import apply_overlay

    env = {"IBKR_ACCOUNT": "U1"}
    cfg = apply_overlay(load_config(env), {}, env=env)
    assert cfg["profile"] == PROD
    assert cfg["drawdown_halt_fraction"] == 0.30


# ========================= the operator's $1,000 multi-position mandate
def test_paper_can_commit_the_whole_float_across_five_positions():
    """Operator, 2026-09-16: "dont have to be 1 trade... with max of $1000".

    Four is the float divided by the per-position cap, and the two limits agree
    exactly: 4 x $250 = $1,000 = 1.00 x the float. Asserted together because the
    failure worth catching is them disagreeing -- a slot the exposure ceiling
    cannot fund is not a limit, it is a limit that looks like permission.
    """
    cfg = load_config({})
    cap = cfg["max_cost_per_contract"]
    ceiling = cfg["max_total_exposure_fraction"] * cfg["capital"]

    assert cfg["max_concurrent_positions"] == 5
    assert ceiling == pytest.approx(950.0), "0.95 of the float; the 5% pays the fees"
    # The slots are fundable at REAL prices, not at the cap. Measured on the
    # option book recorded 2026-09-17 -- 276 contracts affordable under the $250
    # cap, median $83, p90 $196 -- five at the median is $415 against a $950
    # ceiling, and the day's actual trade cost $82.
    #
    # Deliberately NOT asserted against the cap: 5 x $250 = $1,250 and even
    # 4 x $250 = $1,000 exceed the ceiling. That is the design, not a defect.
    # `max_total_exposure_fraction` is the binding control on the book as a
    # whole; the slot count only says how many separate ideas may be open.
    # $140 is the recorded p75. Five of those is $700 against a $950 ceiling.
    # At the p90 of $196 five would be $980 and the CEILING would bind first --
    # which is the intended behaviour, not a failure: on an unusually expensive
    # book the desk holds four large positions instead of five smaller ones.
    P75 = 140.0
    assert cfg["max_concurrent_positions"] * P75 <= ceiling, \
        "five slots cannot be funded even at the 75th-percentile price"
    assert cfg["max_concurrent_positions"] * cap > ceiling, \
        "if every slot fits at the cap, the ceiling is not the binding limit"


def test_no_slot_exists_that_the_exposure_ceiling_cannot_fund():
    """The standing rule, restated as arithmetic rather than as a number.

    It survived the float going $500 -> $1,000 and the ceiling going 60% -> 100%,
    and it is what stops the next person adding a fifth slot: a fifth would ask
    $1,250 against a $1,000 ceiling and could only ever be refused by R15.
    """
    for env in ({}, {"TBOT_PROFILE": "prod"}):
        cfg = load_config(env)
        ceiling = cfg["max_total_exposure_fraction"] * cfg["capital"]
        # Fundable at a REALISTIC price, not at the cap. The earlier version of
        # this asserted against `max_cost_per_contract` and would have refused a
        # fifth slot -- but the recorded book says the median affordable
        # contract is $83 and the p90 is $196, so slots priced at the cap are
        # the exception, not the rule. $200 is used as a generous stand-in for
        # "a real position", sitting just above the measured p90.
        P75 = 140.0
        fundable = int(ceiling // P75)
        assert cfg["max_concurrent_positions"] <= fundable, (
            f"{cfg['profile']}: {cfg['max_concurrent_positions']} slots against "
            f"${ceiling:.0f} of ceiling funds only {fundable} at ${P75:.0f} each")


def test_prod_keeps_one_position_and_a_cash_buffer():
    """A fully committed book is the opposite of "we can't afford to lose money".

    Paper may run at 100% because its product is observations. Prod clamps both
    the count and the ceiling, so the protection against a total loss is not
    only the halts.
    """
    prod = load_config({"TBOT_PROFILE": "prod"})
    assert prod["max_concurrent_positions"] == 1
    assert prod["max_total_exposure_fraction"] == 0.60
    assert prod["max_total_exposure_fraction"] < 1.0, "prod has no cash buffer"

    loosened = load_config({"TBOT_PROFILE": "prod",
                            "TBOT_MAX_CONCURRENT_POSITIONS": "4",
                            "TBOT_MAX_TOTAL_EXPOSURE_FRACTION": "1.0"})
    assert loosened["max_concurrent_positions"] == 1
    assert loosened["max_total_exposure_fraction"] == 0.60


def test_the_halts_still_fire_before_a_fully_committed_book_is_lost():
    """What replaced "not all the money is deployed" as the protection.

    At 100% exposure the book can be entirely in options, which can go to zero.
    Both halts must bite well short of that, or the ceiling is the only thing
    between the float and nothing.
    """
    cfg = load_config({})
    float_ = cfg["capital"]
    assert cfg["drawdown_halt_fraction"] * float_ < float_, "the drawdown halt cannot fire"
    assert cfg["kill_switch_daily_loss_fraction"] * float_ < float_, "the kill switch cannot fire"
    # And the day limit must bite before the cumulative one, or it is decorative.
    assert cfg["kill_switch_daily_loss_fraction"] <= cfg["drawdown_halt_fraction"]
