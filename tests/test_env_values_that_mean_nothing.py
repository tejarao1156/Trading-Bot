"""Environment values that parse and mean nothing.

`load_config` coerced every override to the type of its default and stopped
there. A value that parsed was a value that stood, so these all loaded without a
word, measured 2026-09-23 against this module before the fix:

    TBOT_CYCLE_SECONDS=0              cycle_seconds 0        a spin loop
    TBOT_CAPITAL=-1000                capital -1000.0
    TBOT_MAX_CONCURRENT_POSITIONS=-3  max_concurrent_positions -3
    TBOT_ACCOUNT_TYPE=csh             account_type 'csh'     R1 reads it as margin
    TBOT_EXPIRY_NO_OPEN_AFTER=3pm     expiry_no_open_after '3pm'  R11 cannot parse it
    TBOT_DRAWDOWN_HALT_FRACTION=nan   drawdown_halt_fraction nan  the halt is off

Each is refused now, loudly, and **never by raising**. `load_config` is called by
`app.build` at boot, by the dashboard, by `ExitRules`' default factories and by
the fee schedule; a new raise there is a launchd restart loop every thirty
seconds for as long as the `.env` says the wrong thing. So the ERROR names the
variable and the TIGHTER reading stands: usually the shipped default; for the
account type, the reading that proposes nothing a cash venue would refuse; and
for a negative *limit* (`config._CEILINGS`) the negative itself, which refuses
every trade that limit governs. The first version of this fix put the default
there too, and on a prod host a sign typo on the position cap became a 25% cap,
a $900 budget and twenty trades a day -- a refusal that loosened.

`config_table.BOUNDS` is deliberately **not** applied to the environment. It is
the range a shared settings row may ask for, and the host is allowed more than a
row: `TBOT_DRAWDOWN_HALT_FRACTION=0` switches the halt off on this host and
`TBOT_MAX_CONCURRENT_POSITIONS=0` refuses every entry. Clamping those to BOUNDS'
floor would *loosen* them. Only values with no reading at all are refused here.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import logging
import math

import pytest

from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config


def test_a_zero_cycle_seconds_loaded_as_a_spin_loop(caplog):
    """A loop that sleeps zero seconds between cycles is not a cadence."""
    for raw in ("0", "-5"):
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config({"TBOT_CYCLE_SECONDS": raw})
        assert cfg["cycle_seconds"] == DEFAULTS["cycle_seconds"], raw
        assert "TBOT_CYCLE_SECONDS" in caplog.text


def test_a_negative_setting_loaded_silently(caplog):
    """No numeric setting in DEFAULTS has a meaning below zero, and none loads quietly.

    Which reading stands depends on which way the negative points. On a limit it
    refuses everything, so it is kept (the next test says why the default there
    was a loosening). On a floor, a threshold, a cadence or a brake it is the
    loose reading -- a negative open-interest floor admits every contract, a
    negative poll interval polls every cycle -- so the default stands.
    """
    kept = {"TBOT_CAPITAL": -1000.0,
            "TBOT_MAX_CONCURRENT_POSITIONS": -3,
            "TBOT_MAX_TOTAL_EXPOSURE_FRACTION": -0.6}
    defaulted = ("TBOT_MIN_OPEN_INTEREST", "TBOT_MIN_PREMIUM",
                 "TBOT_CHAIN_POLL_SECONDS", "TBOT_LEARNING_ACT_THRESHOLD",
                 "TBOT_CONSECUTIVE_LOSS_DAY_FRACTION")
    env = {var: str(v) for var, v in kept.items()}
    env.update({var: "-5" for var in defaulted})
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env)
    for var, want in kept.items():
        key = ENV_OVERRIDES[var]
        assert cfg[key] == want, f"{var} loaded as {cfg[key]!r}"
        assert var in caplog.text, f"{var} was kept without a word"
    for var in defaulted:
        key = ENV_OVERRIDES[var]
        assert cfg[key] == DEFAULTS[key], f"{var} loaded as {cfg[key]!r}"
        assert var in caplog.text, f"{var} was refused without a word"


# ------------------------------------------------ a refusal that loosened a limit
# Each limit's reader, and the candidate that shows it: a debit spread for R5,
# whose width band a single leg never reaches, and a single leg for the rest.
_LIMIT_TYPOS = {
    "TBOT_MAX_POSITION_FRACTION": "-0.1",
    "TBOT_DAILY_TRADING_BUDGET": "-300",
    "TBOT_MAX_TRADES_PER_DAY": "-1",
    "TBOT_MAX_COST_PER_CONTRACT": "-100",
    "TBOT_MAX_CONCURRENT_POSITIONS": "-1",
    "TBOT_MAX_TOTAL_EXPOSURE_FRACTION": "-0.6",
    "TBOT_MAX_SPREAD_FRACTION": "-0.05",
    "TBOT_DAILY_FRICTION_BUDGET_FRACTION": "-0.05",
    "TBOT_CAPITAL": "-1000",
    "TBOT_MAX_UNDERLYING_STALENESS_S": "-120",
    "TBOT_MAX_CHAIN_STALENESS_S": "-1200",
    "TBOT_SPREAD_WIDTH_MAX": "-30",
    "TBOT_SINGLE_LEG_DELTA_MAX": "-0.3",
}


def _decide(cfg: dict, var: str):
    from tbot.risk.rules import evaluate
    from tests.test_risk_rules import ctx, debit_spread, single_leg

    candidate = debit_spread() if var == "TBOT_SPREAD_WIDTH_MAX" else single_leg()
    return evaluate(candidate, ctx(config=cfg))


@pytest.mark.parametrize("profile", ["paper", "prod"])
@pytest.mark.parametrize("var", sorted(_LIMIT_TYPOS))
def test_a_sign_typo_on_a_limit_loosened_it_to_the_paper_default(var, profile, caplog):
    """`-0.1` meant a 10% cap. The first version of this fix made it 25%.

    Measured on that version, prod profile: `TBOT_MAX_POSITION_FRACTION=-0.1`,
    `TBOT_DAILY_TRADING_BUDGET=-300`, `TBOT_MAX_TRADES_PER_DAY=-1` and
    `TBOT_MAX_COST_PER_CONTRACT=-100` loaded as 0.25 / 900.0 / 20 / 250.0 -- the
    PAPER defaults -- where before any fix they loaded as written and refused
    every trade. A sign typo that used to fail closed failed open, on real
    money, off one ERROR line.

    Both directions, on the same candidate and profile: with no typo the engine
    allows it (so the refusal is the typo's doing, not the fixture's), and with
    the typo the value stands as written, is named at ERROR, and the engine
    refuses. Zero is not the stand-in: R16 reads a zero budget, count or
    per-contract cap as no limit at all.
    """
    key = ENV_OVERRIDES[var]
    raw = _LIMIT_TYPOS[var]
    clean = _decide(load_config({"TBOT_PROFILE": profile}), var)
    assert clean.allowed, (
        f"{profile}: the candidate is refused with no typo at all, so this "
        f"test would prove nothing: {clean}")
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({"TBOT_PROFILE": profile, var: raw})
    assert cfg[key] == type(DEFAULTS[key])(raw), (
        f"{profile}: {var}={raw} loaded as {cfg[key]!r}; the shipped default "
        f"{DEFAULTS[key]!r} is looser than anything the operator meant")
    assert var in caplog.text, f"{var}={raw} was kept without a word"
    decision = _decide(cfg, var)
    assert not decision.allowed, (
        f"{profile}: {var}={raw} let the candidate through: {decision}")


def test_a_sign_typo_on_a_drive_limit_loosened_it_to_the_paper_default():
    """The opening drive's own limits, which the rule engine does not read.

    Its budget is `capital * max_position_fraction * max_cost_fraction`, its
    window ends at `open + end_min`, its print may be `max_bar_age_s` old, and it
    fires `max(1, limit)` times. A negative on any of them is as tight as that
    reader allows; paper's shipped 360-minute window, eight fires and half the
    desk are not.
    """
    from tbot.shadow_learning.compute.opening_drive import lab_budget

    for var, raw in (("TBOT_OPENING_DRIVE_BUDGET_SHARE", "-0.5"),
                     ("TBOT_OPENING_DRIVE_MAX_FIRES_PER_DAY", "-8"),
                     ("TBOT_OPENING_DRIVE_END_MIN", "-28"),
                     ("TBOT_OPENING_DRIVE_MAX_BAR_AGE_S", "-780")):
        key = ENV_OVERRIDES[var]
        cfg = load_config({var: raw})
        assert cfg[key] == type(DEFAULTS[key])(raw), f"{var} loaded as {cfg[key]!r}"
    assert lab_budget(load_config({"TBOT_OPENING_DRIVE_BUDGET_SHARE": "-0.5"})) < 0


def test_a_sign_typo_outside_the_risk_engine_loosened_a_ceiling_to_the_paper_default():
    """Five ceilings the risk engine never reads, traced against their real callers.

    Blind-run W4, survivor B1 (found in review of this fix group's first
    version): these were still taking the looser default on a negative --
    `TBOT_MAX_DTE=-7` loaded as 45, `TBOT_DATABENTO_BUDGET_USD=-10` as $100 --
    the exact pattern `config._CEILINGS` exists to stop, just on keys outside
    the risk engine's own rules. Each is tested here against its real consumer,
    not a reimplementation of it: `compute.contracts.week_table` and
    `storage.option_book.band_rows` for the two DTE ceilings,
    `llm.router.FreeFirstRouter` for the spend ceiling, `agents.panel.AgentPanel`
    for the call cap, and `data.databento.DatabentoClient` for the data budget.
    """
    import datetime as dt

    from tbot.agents.panel import AgentPanel
    from tbot.compute.contracts import week_table
    from tbot.data.chain import ChainSnapshot, OptionQuote
    from tbot.data.databento import BudgetExceeded, DatabentoClient
    from tbot.llm.quota import ProviderQuota, QuotaLedger
    from tbot.llm.router import FreeFirstRouter, ModelSpec
    from tbot.storage.db import connect, migrate
    from tbot.storage.option_book import band_rows

    asof = dt.date(2026, 9, 3)
    quote = OptionQuote(
        occ_symbol="TSLA260918C00370000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=370.0,
        bid=8.20, ask=8.40, bid_size=12.0, ask_size=7.0, last=8.31,
        volume=1234.0, open_interest=5678.0,
        iv=0.4231, delta=0.5312, gamma=0.0123, theta=-0.2711, vega=0.3344)
    snap = ChainSnapshot(
        source="cboe_delayed",
        snapshot_ts=dt.datetime(2026, 9, 3, 13, 48, tzinfo=dt.UTC),
        ingest_ts=dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC),
        spot=372.805, quotes=[quote])
    # The fixture contract is 15 days out; both DTE tests need that to be
    # inside the clean default and outside the typo.

    # -------------------------------------------------------- TBOT_MAX_DTE
    clean = load_config({"TBOT_MAX_DTE": "45"})["max_dte"]
    assert week_table(snap, asof, max_dte=clean), "fixture is out of band"
    typo = load_config({"TBOT_MAX_DTE": "-7"})["max_dte"]
    assert typo == -7, f"TBOT_MAX_DTE=-7 loaded as {typo!r}"
    assert not week_table(snap, asof, max_dte=typo), (
        "a negative max_dte let a 15-day contract through week_table")

    # ------------------------------------------------ TBOT_OPTION_BOOK_MAX_DTE
    clean = load_config({"TBOT_OPTION_BOOK_MAX_DTE": "60"})["option_book_max_dte"]
    assert band_rows(snap, asof, max_dte=clean), "fixture is out of band"
    typo = load_config({"TBOT_OPTION_BOOK_MAX_DTE": "-1"})["option_book_max_dte"]
    assert typo == -1, f"TBOT_OPTION_BOOK_MAX_DTE=-1 loaded as {typo!r}"
    assert not band_rows(snap, asof, max_dte=typo), (
        "a negative option_book_max_dte let a 15-day contract into the record")

    # ------------------------------------------------ TBOT_LLM_SPEND_CEILING_USD
    ledger = QuotaLedger(":memory:", quotas={
        "prov": ProviderQuota("prov", requests_per_minute=100, requests_per_day=100)})
    try:
        paid = ModelSpec("paid-model", "prov", free=False)
        now = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)
        clean = load_config({"TBOT_LLM_SPEND_CEILING_USD": "5"})["llm_spend_ceiling_usd"]
        r = FreeFirstRouter(ledger=ledger, models=[paid], allow_paid=True,
                            spend_ceiling_usd=clean)
        assert r.candidates(now), "fixture never affords the paid model at all"
        typo = load_config(
            {"TBOT_LLM_SPEND_CEILING_USD": "-1"})["llm_spend_ceiling_usd"]
        assert typo == -1.0, f"TBOT_LLM_SPEND_CEILING_USD=-1 loaded as {typo!r}"
        r = FreeFirstRouter(ledger=ledger, models=[paid], allow_paid=True,
                            spend_ceiling_usd=typo)
        assert not r.candidates(now), (
            "a negative spend ceiling let the paid model through")
    finally:
        ledger.close()

    # -------------------------------------------------- TBOT_LLM_DAILY_CALL_CAP
    now = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)
    clean = load_config({"TBOT_LLM_DAILY_CALL_CAP": "45"})["llm_daily_call_cap"]
    assert AgentPanel(max_calls_per_day=clean)._budget_ok(now), (
        "fixture never has budget at all")
    typo = load_config({"TBOT_LLM_DAILY_CALL_CAP": "-1"})["llm_daily_call_cap"]
    assert typo == -1, f"TBOT_LLM_DAILY_CALL_CAP=-1 loaded as {typo!r}"
    assert not AgentPanel(max_calls_per_day=typo)._budget_ok(now), (
        "a negative call cap allowed a call on the first one of the day")

    # -------------------------------------------------- TBOT_DATABENTO_BUDGET_USD
    conn = connect(":memory:")
    migrate(conn)
    try:
        clean = load_config(
            {"TBOT_DATABENTO_BUDGET_USD": "100"})["databento_budget_usd"]
        DatabentoClient(conn, budget_usd=clean)._reserve(
            "timeseries.get_range", {"dataset": "OPRA.PILLAR"}, 0.0)
        typo = load_config(
            {"TBOT_DATABENTO_BUDGET_USD": "-10"})["databento_budget_usd"]
        assert typo == -10.0, f"TBOT_DATABENTO_BUDGET_USD=-10 loaded as {typo!r}"
        with pytest.raises(BudgetExceeded):
            DatabentoClient(conn, budget_usd=typo)._reserve(
                "timeseries.get_range", {"dataset": "OPRA.PILLAR"}, 0.0)
    finally:
        conn.close()


def test_minus_infinity_on_a_limit_was_kept_and_turned_into_nan():
    """`equity * -inf` is NaN at zero equity, and NaN passes every comparison.

    So minus infinity is the one negative a limit does not keep: it reads as -1,
    which refuses the same candidates and stays finite.
    """
    for var in ("TBOT_MAX_POSITION_FRACTION", "TBOT_CAPITAL",
                "TBOT_DAILY_TRADING_BUDGET"):
        cfg = load_config({var: "-inf"})
        key = ENV_OVERRIDES[var]
        assert cfg[key] == -1.0 and math.isfinite(cfg[key]), f"{var}: {cfg[key]!r}"
        assert not _decide(cfg, var).allowed, var


def test_nan_or_inf_loaded_as_a_number(caplog):
    """`float()` accepts both, and every comparison against NaN is False.

    That is how `nan` switched the drawdown halt off on paper: `fraction > 0`
    is False, so `float_state` set the halt level to minus infinity.
    """
    for raw in ("nan", "NaN", "inf", "-inf"):
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config({"TBOT_DRAWDOWN_HALT_FRACTION": raw,
                               "TBOT_CAPITAL": raw})
        assert cfg["drawdown_halt_fraction"] == DEFAULTS["drawdown_halt_fraction"], raw
        # NaN and +inf on a limit are NO limit, so the default is tighter; -inf
        # is a negative limit and reads as -1 (see the test above).
        want = -1.0 if raw == "-inf" else DEFAULTS["capital"]
        assert cfg["capital"] == want, raw
        assert math.isfinite(cfg["capital"])
        assert "TBOT_DRAWDOWN_HALT_FRACTION" in caplog.text
        assert "TBOT_CAPITAL" in caplog.text


def test_a_misspelt_account_type_read_as_margin(caplog):
    """R1 asks `account_type == "cash"`, so anything else was a margin account.

    `csh` let a cash account propose spreads the venue refuses. An unreadable
    value is read as cash, which is the reading that can only refuse a spread,
    never propose one the account cannot hold. Case and whitespace are not
    typos.
    """
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        assert load_config({"TBOT_ACCOUNT_TYPE": "csh"})["account_type"] == "cash"
    assert "TBOT_ACCOUNT_TYPE" in caplog.text
    assert load_config({"TBOT_ACCOUNT_TYPE": " Cash "})["account_type"] == "cash"
    assert load_config({"TBOT_ACCOUNT_TYPE": "MARGIN"})["account_type"] == "margin"


def test_an_unparseable_expiry_cutoff_loaded_and_waited_for_r11(caplog):
    """R11 splits the cutoff on ':' and ints both halves, at trade time.

    `3pm` loaded fine and failed inside the risk engine instead, on the first
    candidate of the day, which is the worst place to learn it.
    """
    for raw in ("3pm", "25:00", "15:75", "15"):
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config({"TBOT_EXPIRY_NO_OPEN_AFTER": raw})
        assert cfg["expiry_no_open_after"] == DEFAULTS["expiry_no_open_after"], raw
        assert "TBOT_EXPIRY_NO_OPEN_AFTER" in caplog.text, raw
    assert load_config({"TBOT_EXPIRY_NO_OPEN_AFTER": "14:30"})[
        "expiry_no_open_after"] == "14:30"


def test_a_nan_commission_is_not_refused_here_but_by_its_own_consumer(caplog):
    """The one key this module's refusal rule does not apply to, and why.

    `TBOT_COMMISSION_PER_CONTRACT` looks like every other float key, but its
    default is `0.0`, and defaulting a NaN there reads "this account trades
    for free" -- an optimistic, silent assumption CLAUDE.md s2 rules out.
    `config.NAN_REFUSED_DOWNSTREAM` keeps its NaN instead, and both
    `_coerce` and `_refuse_meaningless` leave a key in that set alone. See
    `tests/test_a_nan_commission_fell_back_to_free_trading.py` for the full
    behaviour, including that `fees.commission_per_contract()` raises.
    """
    from tbot.config import NAN_REFUSED_DOWNSTREAM

    assert "commission_per_contract" in NAN_REFUSED_DOWNSTREAM
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({"TBOT_COMMISSION_PER_CONTRACT": "nan"})
    assert math.isnan(cfg["commission_per_contract"]), (
        f"commission_per_contract reached as {cfg['commission_per_contract']!r}, "
        "not the NaN its consumer must refuse")
    assert "TBOT_COMMISSION_PER_CONTRACT" in caplog.text


# --------------------------------------------------- requirement zero: the other way
def test_a_meaning_check_refused_what_the_host_is_allowed_to_say(caplog):
    """The host speaks for the host. Nothing it may legitimately say is refused.

    Every value here is outside `config_table.BOUNDS` or at an extreme, and
    every one has a reading: zero switches a brake off or refuses every entry, a
    small float is a small float, a one-second cadence is aggressive but a
    cadence. Refusing any of them would put the shipped default -- sometimes a
    LOOSER number -- in place of what the operator wrote.
    """
    env = {"TBOT_DRAWDOWN_HALT_FRACTION": "0",
           "TBOT_KILL_SWITCH_DAILY_LOSS_FRACTION": "0",
           "TBOT_MAX_TRADES_PER_DAY": "0",
           "TBOT_MAX_CONCURRENT_POSITIONS": "0",
           "TBOT_MAX_TOTAL_EXPOSURE_FRACTION": "1.0",
           "TBOT_CAPITAL": "50",
           "TBOT_CYCLE_SECONDS": "1",
           "TBOT_LEARNING_ACT_THRESHOLD": "0.1",
           "TBOT_ACCOUNT_TYPE": "cash",
           "TBOT_EXPIRY_NO_OPEN_AFTER": "09:45",
           "TBOT_DRY_RUN": "false",
           "TBOT_DATA_DIR": "/tmp/somewhere"}
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env)
    assert caplog.text == "", caplog.text
    expected = {"drawdown_halt_fraction": 0.0,
                "kill_switch_daily_loss_fraction": 0.0,
                "max_trades_per_day": 0, "max_concurrent_positions": 0,
                "max_total_exposure_fraction": 1.0, "capital": 50.0,
                "cycle_seconds": 1, "learning_act_threshold": 0.1,
                "account_type": "cash", "expiry_no_open_after": "09:45",
                "dry_run": False, "data_dir": "/tmp/somewhere"}
    for key, want in expected.items():
        assert cfg[key] == want, f"{key}: {cfg[key]!r} != {want!r}"


def test_every_shipped_default_would_pass_its_own_meaning_check(caplog):
    """If a default failed the check, every restart would log an ERROR about it.

    Round-trips each default through the environment as the string an operator
    would type, so the check is judged against the values the bot ships with.
    """
    env = {name: str(DEFAULTS[key]) for name, key in ENV_OVERRIDES.items()
           if DEFAULTS[key] != "" and not isinstance(DEFAULTS[key], bool)}
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env)
    assert caplog.text == "", caplog.text
    for name, key in ENV_OVERRIDES.items():
        if name in env and key != "profile":
            assert cfg[key] == DEFAULTS[key], key


@pytest.mark.parametrize("raw", ["nan", "inf", "-1", "0", "csh", "3pm"])
def test_a_refused_value_raised_at_boot(raw):
    """A new raise in `load_config` is a restart loop, not a refusal.

    Every variable, every value that parses as that variable's type: it
    returns. What does not parse at all (`abc` for a number) still raises
    `ConfigError`, as it always has; that is not this class.
    """
    tried = 0
    for name, key in ENV_OVERRIDES.items():
        default = DEFAULTS[key]
        if isinstance(default, bool):
            continue
        try:
            type(default)(raw)
        except ValueError:
            continue                    # never parsed; that path is unchanged
        load_config({name: raw})
        tried += 1
    assert tried, "the parametrisation exercised nothing"
