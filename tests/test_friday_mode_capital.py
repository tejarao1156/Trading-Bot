"""FRIDAY-MODE items 2, 3, 4 and 5: the bigger contract, one trade a day, the float in force, 90 days.

The operator, 19 Oct 2026: "Yes, add capital to $5,000" (option text: "Paper only. Bot capital
$1,000 -> $5,000; per-trade limit up to $1,500; max 1 new trade per day; expiries up to 90 days;
take-profit and the 25% stop stay; flatten by 15:40 stays. Prod stays pinned to today's limits.")

**Item 3, "max 1 new trade per day", is no longer the shipped default.** The operator's 27 Oct
2026 decision ("if you make $10 trades per day, we'll make $120"; "try multiple different
strategies at a time") reverted `max_trades_per_day`, `opening_drive_max_fires_per_day` and
`macd_rsi_max_fires_per_day` back to 15, 15 and 10 -- the pre-19-Oct cadence, exactly
(`tests/test_the_operator_caps.py`, `tests/test_macd_rsi_config.py`). The three keys also LEFT
`PRE_FRIDAY`/`FRIDAY_KEYS` (now six, not nine): they are current again, not a value to roll back
to. Tests below whose subject was item 3 now set the count EXPLICITLY where the mechanism, not
the shipped default, is what they mean; the full mechanism coverage (through the real engine, two
proposers, a restart, a closed lot) is `tests/test_friday_mode_one_trade.py`.

What each test below is about, in one line:

* the deposit raised R2's cap and left the drive's budget at the declared float (item 4);
* a prod profile ran the paper's $1,500 contract cap, $1,500 day and 90-day window (items 2, 5);
* the one-trade-a-day MECHANISM still refuses a second trade when explicitly turned on (item 3);
* the chain never fetched the 90-day expiry the configuration allowed (item 5).

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import tempfile
from pathlib import Path

import pytest

from tbot import app as app_mod
from tbot.config import (
    DEFAULTS,
    FRIDAY_NEW_KEYS,
    FRIDAY_ROLLBACK,
    OLD_KEY_ROLLBACKS,
    PRE_FRIDAY,
    PROD_CEILINGS,
    load_config,
    standing_rollback_rows,
)
from tbot.risk.cost_gate import FRIDAY_KEYS, cost_gate_reading
from tbot.risk.portfolio import Portfolio, affordable_cap
from tbot.shadow_learning.compute.opening_drive import (
    DriveFilter,
    drive_budget,
    drive_funnel,
    lab_budget,
    select_contract,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.test_config_sync import _Rows, _Table
from tests.test_opening_drive import DAY, _quote, _reading, _snapshot

PROD = {"TBOT_PROFILE": "prod"}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ======================================================================== the defaults
def test_the_paper_defaults_are_the_fridays():
    cfg = load_config({})
    assert cfg["max_cost_per_contract"] == 1500.0
    assert cfg["daily_trading_budget"] == 1500.0
    # 1, 1 and 1 from 19 Oct 2026 (FRIDAY-MODE); reverted to 15, 15 and 10 on 27 Oct 2026 (the
    # operator's decision), matching the pre-19-Oct cadence exactly.
    assert cfg["max_trades_per_day"] == 15
    assert cfg["opening_drive_max_fires_per_day"] == 15
    assert cfg["macd_rsi_max_fires_per_day"] == 10
    assert cfg["max_dte"] == 90
    assert cfg["chain_warm_max_dte"] == 90
    # 105, not the brief's 90: the recorded band must be STRICTLY wider than the traded window
    # (tests/test_option_book.py), with the 15 days of margin the 45 / 60 pair always had
    assert cfg["option_book_max_dte"] == 105
    assert cfg["quick_profit_fraction"] == 0.04
    # unchanged, said so: the operator kept these
    assert cfg["stop_fraction"] == 0.25
    assert cfg["target_friction_multiple"] == 4.0
    assert cfg["opening_drive_rich_premium_max"] == 0.09
    assert cfg["quick_profit_dollars"] == 12.0
    assert cfg["capital"] == 1000.0, "the deposit is a ledger event, never the capital setting"


def test_the_recorder_stopped_where_the_rules_stop():
    """The recorded band surrounds the traded window, on paper and on prod, so a later study can
    ask whether the window is in the right place: 105 over 90, and 60 over 45."""
    paper = load_config({})
    assert paper["option_book_max_dte"] > paper["max_dte"]
    assert paper["option_book_max_dte"] - paper["max_dte"] >= 15
    prod = load_config(dict(PROD))
    assert prod["option_book_max_dte"] > prod["max_dte"]
    assert (prod["option_book_max_dte"], prod["max_dte"]) == (60, 45)


def test_every_friday_default_is_inside_the_bounds_a_row_may_hold():
    for key in FRIDAY_KEYS:
        low, high = BOUNDS[key]
        assert low <= DEFAULTS[key] <= high, (key, DEFAULTS[key], BOUNDS[key])
    # ... and so is every rollback value, or the way back is not a legal row
    accepted, complaints = validate_overlay(dict(FRIDAY_ROLLBACK), DEFAULTS)
    assert accepted == FRIDAY_ROLLBACK and not complaints, complaints
    for key, value in PRE_FRIDAY.items():
        assert load_config(env={f"TBOT_{key.upper()}": str(value)})[key] == value, key


def test_the_daily_budget_is_never_below_one_contract_at_the_cap():
    """The standing guard (tests/test_config.py): a budget under the cap makes the cap unreachable."""
    cfg = load_config({})
    assert cfg["daily_trading_budget"] >= cfg["max_cost_per_contract"]
    prod = load_config(PROD)
    assert prod["daily_trading_budget"] >= prod["max_cost_per_contract"]


# ================================================================== prod stays pinned
def _prod_door_values(key: str, asked: str, row: float) -> list:
    """The value a prod profile ends with through every door that tries to widen ``key``."""
    out = [load_config(dict(PROD))[key]]
    out.append(load_config({**PROD, f"TBOT_{key.upper()}": asked})[key])
    out.append(apply_overlay(load_config(dict(PROD)), {key: row}, env=dict(PROD))[key])
    out.append(load_config({"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})[key])
    out.append(apply_overlay(load_config({"HOOD_USERNAME": "set"}), {key: row},
                             env={"HOOD_USERNAME": "set"})[key])
    return out


def test_a_prod_profile_ran_the_papers_fifteen_hundred_dollar_contract_cap():
    """The gap Part A found: ``max_cost_per_contract`` had no prod ceiling at all (a prod profile
    asked for 1500 and got 1500). Now it keeps 250 through the default, the environment, a
    settings row and a venue credential; a STRICTER number is kept; and ZERO, which R16 reads as
    no limit, is not a way round it."""
    assert _prod_door_values("max_cost_per_contract", "1500", 1500.0) == [250.0] * 5
    assert PROD_CEILINGS["max_cost_per_contract"] == PRE_FRIDAY["max_cost_per_contract"]
    assert load_config({**PROD, "TBOT_MAX_COST_PER_CONTRACT": "100"}
                       )["max_cost_per_contract"] == 100.0
    assert load_config({**PROD, "TBOT_MAX_COST_PER_CONTRACT": "0"}
                       )["max_cost_per_contract"] == 250.0, "zero is NO limit in R16"
    assert apply_overlay(load_config(dict(PROD)), {"max_cost_per_contract": 0},
                         env=dict(PROD))["max_cost_per_contract"] == 250.0
    # a negative refuses every trade: it stays as written, the tightest reading
    assert load_config({**PROD, "TBOT_MAX_COST_PER_CONTRACT": "-5"}
                       )["max_cost_per_contract"] == -5.0


def test_a_prod_profile_ran_the_papers_fifteen_hundred_dollar_daily_budget():
    assert _prod_door_values("daily_trading_budget", "1500", 1500.0) == [900.0] * 5
    assert PROD_CEILINGS["daily_trading_budget"] == PRE_FRIDAY["daily_trading_budget"]
    assert load_config({**PROD, "TBOT_DAILY_TRADING_BUDGET": "0"}
                       )["daily_trading_budget"] == 900.0


def test_a_prod_profile_ran_the_papers_ninety_day_window_and_chain_band():
    """``max_dte`` 45, ``chain_warm_max_dte`` 60 and ``option_book_max_dte`` 60 on prod, at every
    door. (``max_dte`` had no prod pin before; the 90 would have reached real money.)"""
    assert _prod_door_values("max_dte", "90", 90) == [45] * 5
    assert _prod_door_values("chain_warm_max_dte", "90", 90) == [60] * 5
    assert _prod_door_values("option_book_max_dte", "105", 105) == [60] * 5
    for key in ("max_dte", "chain_warm_max_dte", "option_book_max_dte"):
        assert PROD_CEILINGS[key] == PRE_FRIDAY[key]
    # stricter numbers are kept
    assert load_config({**PROD, "TBOT_MAX_DTE": "30"})["max_dte"] == 30


def test_prod_took_the_lower_trade_count_and_nothing_widened_it():
    """FRIDAY-MODE (19 Oct 2026) took prod to one new trade a day too (the precedent of 13 Oct: a
    lower count is the safe direction, so no SEPARATE prod ceiling existed or was needed --
    `max_trades_per_day` has never had its own `PROD_CEILINGS`/`PROD_PINNED` entry; it is one
    account-wide default read by both profiles, as `PREVIOUS_CAPS`'s own docstring says of the
    13 Oct 2026 move). The operator's 27 Oct 2026 decision reverted the shared default back to
    15, so prod reads 15 too -- exactly as it did before 19 Oct 2026
    (`tests/test_the_operator_caps.py`). The drive's OWN fire cap stays independently clamped to
    1 on prod (`PROD_CEILINGS`), unaffected either way, and the MACD/RSI strategy stays off."""
    prod = load_config(dict(PROD))
    assert prod["max_trades_per_day"] == 15
    assert prod["opening_drive_max_fires_per_day"] == 1
    assert prod["macd_rsi_enabled"] is False
    assert load_config({**PROD, "TBOT_MAX_TRADES_PER_DAY": "7"})["max_trades_per_day"] == 7


def test_a_prod_hosts_old_values_were_called_a_stale_row_on_every_boot():
    """On prod a value equal to the pre-Friday one IS the profile's, so it is never named."""
    cfg = load_config(dict(PROD))
    sources = dict.fromkeys(FRIDAY_KEYS, "settings row")
    reading = cost_gate_reading(cfg, sources, remedy=remedy_for)
    assert reading["friday"]["stale"] == [], reading["friday"]


# ====================================================== item 4: the budget follows the float
def _cfg(**over):
    return load_config({}) | {"opening_drive_budget_share": 1.0} | over


def test_a_deposit_raised_r2s_cap_and_left_the_drives_budget_at_the_declared_float():
    """The reproduction (Part A, run on the live code): float 5,520.25, capital 1,000, cap 1,500:
    R2's per-position cap is $1,500, ``drive_budget`` was $400 -- the drive and MACD/RSI sized from
    the CONFIGURED capital x 0.40 -- so a deposit changed nothing for the strategy that places the
    orders."""
    cfg = _cfg()
    book = Portfolio(starting_cash=5000.0)
    live_cap = affordable_cap(cfg, book)
    assert live_cap == pytest.approx(1500.0)
    assert lab_budget(cfg) == pytest.approx(400.0), "no float given: the declared capital, as before"
    assert drive_budget(cfg, live_cap) == pytest.approx(400.0)
    assert lab_budget(cfg, 5520.25) == pytest.approx(1500.0)
    assert drive_budget(cfg, live_cap, 5520.25) == pytest.approx(1500.0)


def test_the_float_in_force_only_ever_raises_the_declared_budget_never_lowers_it():
    """A drawn-down float is the live cap's business (``affordable_cap``), not a second, lower
    declared budget: ``max(capital, float)``. And NaN, a bool and a negative are no float."""
    cfg = _cfg()
    assert lab_budget(cfg, 600.0) == lab_budget(cfg)
    for junk in (None, float("nan"), float("inf"), -1.0, 0.0, True, "5000"):
        assert lab_budget(cfg, junk) == pytest.approx(400.0), junk
    # the share still applies and the contract cap still binds
    assert lab_budget(_cfg(opening_drive_budget_share=0.5), 5520.25) == pytest.approx(750.0)
    assert lab_budget(_cfg(max_cost_per_contract=250.0), 5520.25) == pytest.approx(250.0)
    # the live cap is still the authority: a thin account is not given the declared dollars
    assert drive_budget(cfg, 120.0, 5520.25) == pytest.approx(120.0)


def test_the_filter_clamped_the_drives_own_budget_back_to_the_declared_float():
    """``DriveFilter.build`` took the caller's budget and then took ``min(lab_budget(config), it)``
    -- the declared $400 again -- so a caller that did the arithmetic right was undone one frame
    later. The float in force reaches the filter too, and the selection and the funnel agree."""
    cfg = _cfg()
    reading = _reading()
    assert DriveFilter.build(reading, asof=DAY, config=cfg, vols=None, budget=1500.0,
                             offered=None).budget == pytest.approx(400.0)
    flt = DriveFilter.build(reading, asof=DAY, config=cfg, vols=None, budget=1500.0,
                            offered=None, float_in_force=5520.25)
    assert flt.budget == pytest.approx(1500.0)


def test_the_opening_drive_offered_a_contract_the_account_could_afford_and_refused_it_at_the_declared_float():
    """Through the whole selection and its funnel: a $1,200 contract is bought when the float
    allows it and is refused at the lab budget when it is not told; the funnel's sentence is the
    selection's own in both."""
    cfg = _cfg(max_dte=90)
    expiry = DAY + dt.timedelta(days=10)
    big = _quote(402.0, "C", expiry, bid=11.95, ask=12.00, delta=0.45)
    snap = _snapshot([big])
    reading = _reading()
    assert select_contract(snap, reading, asof=DAY, config=cfg, budget=1500.0) is None
    funnel = drive_funnel(snap, reading, asof=DAY, config=cfg, budget=1500.0)
    assert funnel is not None and funnel.first_zero == "budget", funnel.sentence()

    chosen = select_contract(snap, reading, asof=DAY, config=cfg, budget=1500.0,
                             float_in_force=5520.25)
    assert chosen is not None and chosen.occ_symbol == big.occ_symbol
    again = drive_funnel(snap, reading, asof=DAY, config=cfg, budget=1500.0,
                         float_in_force=5520.25)
    assert again is not None and again.survivors == (big,)


def test_the_live_call_sites_gave_the_drive_no_float():
    """The reader is the app: both live sites (the opening drive and MACD/RSI) hand
    ``portfolio.float_amount`` to ``drive_budget``, ``select_contract``, the funnel and the arms.
    A function that takes the float and a caller that never passes it is the shape of 'a component
    that is built, tested and never called'.

    A third caller of ``drive_budget``/``select_contract`` (OPENING-DRIVE-SHADOW-GAP, 9 Nov
    2026): ``_stage_confidence_refusal`` re-derives the budget and the contract the drive would
    have picked, solely to record the counterfactual the confidence gate refused -- same float,
    same guard, never a third live site. ``drive_funnel`` stays at 2: that recorder never calls
    it.

    A fourth caller of ``drive_budget`` (ARMS-WHILE-REFUSED, 24 Nov 2026):
    ``_stage_arms_for_refusal`` rebuilds the budget the main path below the confidence gate would
    have handed ``_stage_arms``, because that path is not reached while the gate refuses the drive
    -- same float, same guard, record-only, never a live site. ``select_contract`` stays at 3."""
    import ast

    tree = ast.parse(Path(app_mod.__file__).read_text())
    wanted = {"drive_budget", "select_contract", "drive_funnel"}
    seen: dict[str, int] = dict.fromkeys(wanted, 0)
    given: dict[str, int] = dict.fromkeys(wanted, 0)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in wanted:
            seen[node.func.id] += 1
            if node.func.id == "drive_budget":
                given["drive_budget"] += len(node.args) >= 3 or any(
                    k.arg == "float_in_force" for k in node.keywords)
            elif any(k.arg == "float_in_force" for k in node.keywords):
                given[node.func.id] += 1
    assert seen["drive_budget"] == 4 and given["drive_budget"] == 4, (seen, given)
    assert seen["select_contract"] == 3 and given["select_contract"] == 3, (seen, given)
    assert seen["drive_funnel"] == 2 and given["drive_funnel"] == 2, (seen, given)


# ======================================================== item 3: one new trade a day
def test_r16_let_the_second_trade_in_at_the_new_limit():
    """R16 is the one account-wide counter: at ``trades_today`` 1 a candidate is refused 'N trades
    today, limit 1', and at 0 it is not. The count is set EXPLICITLY (FRIDAY-MODE's 19 Oct 2026
    default of 1 is no longer shipped; the operator's 27 Oct 2026 decision reverted it to 15), so
    this test is of the MECHANISM, not of the current default. (Through the engine, with two
    proposers, a restart and a closed lot, with the same explicit override:
    ``tests/test_friday_mode_one_trade.py``.)"""
    from tbot.risk.rules import r16_operator_limits
    from tests.test_risk_rules import account, ctx, single_leg

    cfg = load_config({}) | {"max_trades_per_day": 1}
    intent = single_leg(limit_price=1.00)
    fresh = r16_operator_limits(intent, ctx(config=cfg, account=account(trades_today=0)))
    assert fresh.passed, fresh
    second = r16_operator_limits(intent, ctx(config=cfg, account=account(trades_today=1)))
    assert not second.passed
    assert "1 trades today, limit 1" in second.detail, second.detail


def test_a_dollar_fifteen_hundred_order_at_exactly_the_cap_was_refused_by_float_noise():
    """R2 and R16 compare with a strict ``>``: a $15.00 limit (net debit 1500.0) must pass both
    at the cap, and $15.01 must fail both."""
    from tbot.risk.rules import r2_max_position, r16_operator_limits
    from tests.test_risk_rules import account, ctx, quote, single_leg

    cfg = load_config({})
    # the engine always supplies the book at cost (`held_cost_by_occ`); without it R2 sizes on the
    # declared capital, which is not what a deposited account runs on
    acct = account(equity=5000.0, cash=5000.0, buying_power=5000.0, maintenance_excess=5000.0,
                   held_cost_by_occ={})
    at_cap = single_leg(quote=quote(bid=14.90, ask=15.00, last=14.95), limit_price=15.00)
    assert at_cap.net_debit == 1500.0
    assert r2_max_position(at_cap, ctx(config=cfg, account=acct)).passed
    assert r16_operator_limits(at_cap, ctx(config=cfg, account=acct)).passed
    over = single_leg(quote=quote(bid=14.95, ask=15.01, last=14.98), limit_price=15.01)
    assert not r2_max_position(over, ctx(config=cfg, account=acct)).passed
    assert not r16_operator_limits(over, ctx(config=cfg, account=acct)).passed


def test_the_fire_caps_were_a_number_nothing_could_reach():
    """The guard of tests/test_the_operator_caps.py: a per-strategy fire cap above the day's
    trade cap is unreachable. 1, 1 and 1 (FRIDAY-MODE, 19 Oct 2026) made this trivially true (all
    three equal); 15, 15 and 10 (the operator's 27 Oct 2026 reversal) keep it true the normal way
    (each fire cap is at or under the day's own ceiling, not equal to it by necessity)."""
    cfg = load_config({})
    assert cfg["opening_drive_max_fires_per_day"] <= cfg["max_trades_per_day"]
    assert cfg["macd_rsi_max_fires_per_day"] <= cfg["max_trades_per_day"]


# ============================================================ item 5: the 90-day chain band
def test_the_chain_never_fetched_the_ninety_day_expiry_the_config_allowed(tmp_path, monkeypatch):
    """``app.py`` built the chain builder with no band, so ``SelectionBand``'s literal 60 stood
    whatever ``max_dte`` said: an expiry past 60 days was in the drive's window and was never
    fetched. The band follows ``chain_warm_max_dte`` (90 paper, 60 prod).

    The hot band itself is 45 on prod. On paper it is 21 as of 4 Nov 2026 (an in-session,
    operator-authorised mitigation for the hot fetch running out of its time budget before
    dispatching the full ~500-symbol, 45-day band -- confirmed from the live refusal log the
    same morning, see the ``band=SelectionBand(...)`` call site in ``app.py`` for detail); prod
    is deliberately untouched by it, the same paper/prod split every other override here uses."""
    from tbot.data.webull_chain import WebullChainBuilder

    made: list[WebullChainBuilder] = []

    class _Spy(WebullChainBuilder):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    class _Reader:
        def snapshot(self, symbols):
            return {}

        def list_contracts(self, underlying, pagination_key=None):
            return None

        def stock_snapshot(self, symbol):
            return None

        def breaker_reason(self):
            return None

    monkeypatch.setattr(app_mod, "WebullChainBuilder", _Spy)

    def build_with(**env):
        data = Path(tempfile.mkdtemp(dir=tmp_path))
        built = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true",
                               "TBOT_WEBULL_CHAIN": "1", **env}, quotes_source=_Reader())
        built.close()
        return made[-1]._band

    paper = build_with()
    assert (paper.hot_max_dte, paper.warm_max_dte) == (21, 90)
    prod = build_with(TBOT_PROFILE="prod")
    assert (prod.hot_max_dte, prod.warm_max_dte) == (45, 60)
    assert build_with(TBOT_CHAIN_WARM_MAX_DTE="75").warm_max_dte == 75


def test_a_90_day_warm_band_asked_no_more_hot_requests_than_the_45_day_one():
    """Part B's claim, run: hot requests are unchanged by the warm band, the warm sweep list is
    longer, and the 15 Jan-class expiry (88 days) is in the warm list at 90 and absent at 60."""
    from tbot.data.webull_chain import ListingRow, SelectionBand, select_universe

    now = dt.datetime(2026, 10, 19, 14, 0, tzinfo=dt.UTC)
    rows = [ListingRow(f"TSLA{exp:%y%m%d}{right}{int(strike * 1000):08d}", "TSLA", exp, right,
                       float(strike))
            for days in (5, 20, 39, 60, 88)
            for exp in (now.date() + dt.timedelta(days=days),)
            for strike in range(250, 505, 5) for right in ("C", "P")]
    narrow = select_universe(rows, 369.25, {}, now, frozenset(), SelectionBand())
    wide = select_universe(rows, 369.25, {}, now, frozenset(), SelectionBand(warm_max_dte=90))
    assert [r.occ_symbol for r in wide.hot] == [r.occ_symbol for r in narrow.hot]
    assert len(wide.warm) > len(narrow.warm)
    assert any((r.expiry - now.date()).days == 88 for r in wide.warm)
    assert not any((r.expiry - now.date()).days == 88 for r in narrow.warm)


# ==================================================================== the stale-row report
def _boot(env=None, rows=None):
    data = Path(tempfile.mkdtemp())
    if rows is not None:
        (data / "config_cache.json").write_text(json.dumps(rows))
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    cap = _Capture(level=logging.DEBUG)
    logger = logging.getLogger("tbot")
    logger.addHandler(cap)
    old = logger.level
    logger.setLevel(logging.DEBUG)
    app = None
    try:
        app = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
        config = dict(app.config)
    finally:
        logger.removeHandler(cap)
        logger.setLevel(old)
        if app is not None:
            app.close()
    return records, config


def _lines(records, needle, level=None):
    out = [r for r in records if needle in r.getMessage().lower()]
    return [r for r in out if level is None or r.levelno == level]


# Three keys now, not six: `max_trades_per_day`, `opening_drive_max_fires_per_day` and
# `macd_rsi_max_fires_per_day` left `PRE_FRIDAY` on 27 Oct 2026 (the operator's reversal of the
# one-trade cap put the shipped DEFAULT back at their old values, so a row AT the old value is no
# longer stale -- it matches the default). What remains here is the "OLD keys, not NEW, not
# excluded" subset `OLD_KEY_ROLLBACKS` also uses for FRIDAY-MODE's share: the per-contract cap,
# the day budget and the DTE window.
STALE = {k: PRE_FRIDAY[k] for k in ("max_cost_per_contract", "daily_trading_budget", "max_dte")}


def test_a_stale_cost_cap_row_outranked_the_fridays_default_and_boot_said_nothing():
    """The 13 Oct defect again: ``seed`` writes every key ``ON CONFLICT DO NOTHING``, so the live
    table holds the three old values and they outrank the new defaults. The boot names every row,
    the value it holds against the one asked for, and the ONE command that clears them by name."""
    records, config = _boot(rows=dict(STALE))
    assert config["max_cost_per_contract"] == 250.0, (
        "the table DOES win; that is the hazard the boot has to name")
    errors = _lines(records, "friday-mode settings", logging.ERROR)
    assert len(errors) == 1, [r.getMessage() for r in _lines(records, "friday")]
    text = errors[0].getMessage()
    for key in STALE:
        assert f"{key}=" in text, (key, text)
    assert "settings row" in text and "19 Oct 2026" in text
    assert remedy_for(*STALE) in text, text
    # the 13 Oct caps line does not say it a second time: none of the three keys left here (the
    # contract cap, the day budget, the DTE window) is one of the operator's 13 Oct caps at all
    twice = [r.getMessage() for r in _lines(records, "operator caps")
             if r.levelno >= logging.WARNING]
    assert twice == [], twice


def test_a_clean_boot_reported_a_friday_it_was_not_running():
    records, config = _boot()
    assert config["max_cost_per_contract"] == 1500.0 and config["max_trades_per_day"] == 15
    assert not _lines(records, "friday-mode settings", logging.ERROR)
    assert not _lines(records, "friday-mode settings", logging.WARNING)
    info = _lines(records, "friday-mode", logging.INFO)
    assert info, [r.getMessage() for r in records if "friday" in r.getMessage().lower()]
    text = info[0].getMessage()
    for key in FRIDAY_KEYS:
        assert f"{key}=" in text and "[default]" in text, (key, text)


def test_a_deliberately_tighter_friday_row_was_called_a_stale_relic_at_error():
    """A row of 500 for the contract cap is a choice, not a seeded relic: named at WARNING."""
    records, config = _boot(rows={"max_cost_per_contract": 500.0})
    assert config["max_cost_per_contract"] == 500.0
    assert not _lines(records, "friday-mode settings", logging.ERROR)
    warned = _lines(records, "friday-mode settings", logging.WARNING)
    assert len(warned) == 1 and "max_cost_per_contract=500.0" in warned[0].getMessage()


def test_the_window_was_wider_than_the_chain_fetch_and_boot_said_nothing():
    """``max_dte`` 90 over ``chain_warm_max_dte`` 60: expiries 61 to 90 are in the window and are
    never fetched. Said at every boot, by name."""
    records, _ = _boot(rows={"chain_warm_max_dte": 60})
    warned = [r for r in records if "never fetches them" in r.getMessage()]
    assert len(warned) == 1 and warned[0].levelno == logging.WARNING
    assert "chain_warm_max_dte" in warned[0].getMessage()
    clean, _ = _boot()
    assert not [r for r in clean if "never fetches them" in r.getMessage()]


def test_the_cost_gate_boot_line_named_no_fraction_and_no_ceiling_for_the_dearest_contract():
    records, _ = _boot()
    line = _lines(records, "cost gate:", logging.INFO)
    assert line, [r.getMessage() for r in records][:5]
    text = line[0].getMessage()
    assert "quick_profit_fraction=0.04 [default]" in text, text
    assert "$1,500 contract" in text and "$15.00" in text, text


# =================================================================== the rollback rows
def test_the_friday_rollback_rows_were_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """Rows to SET, not clear. A bare ``--apply`` must leave every one of the eight, and clearing
    by name must still work (the operator going forward again)."""
    rows = dict(FRIDAY_ROLLBACK)
    config = load_config({})
    assert standing_rollback_rows(config, rows) == frozenset(FRIDAY_ROLLBACK)
    mirror = _Rows(dict(rows))
    config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    assert mirror.deleted == [], f"a bare --apply deleted the rollback rows: {mirror.deleted}"
    assert mirror.rows == rows
    capsys.readouterr()

    mirror = _Rows(dict(rows))
    config_sync.main(["--apply", *STALE], table=_Table(mirror=mirror), overlay=dict(rows))
    assert sorted(mirror.deleted) == sorted(STALE), mirror.deleted


def test_a_friday_old_key_row_was_called_kept_on_purpose_nothing_to_clear(capsys):
    """The three OLD keys' rollback values are also what every table seeded before 19 Oct holds:
    kept through a bare ``--apply`` and NEVER described as nothing to clear (the DRIVE-TRIGGER rule).
    The two NEW keys' are always the operator going back."""
    from tbot.storage.config_sync import describe, drift

    config = load_config({})
    rows = dict(FRIDAY_ROLLBACK)
    lines = describe(drift(config, rows), deliberate=standing_rollback_rows(config, rows))
    by_key = {line.split(":", 1)[0]: line for line in lines}
    assert set(by_key) == set(FRIDAY_ROLLBACK)
    for key in FRIDAY_ROLLBACK:
        if key in FRIDAY_NEW_KEYS:
            assert "kept on purpose" in by_key[key] and "Nothing to clear" in by_key[key], key
        else:
            assert key in OLD_KEY_ROLLBACKS
            assert "kept on purpose" not in by_key[key], (key, by_key[key])
            assert "19 Oct 2026" in by_key[key] and remedy_for(key) in by_key[key], by_key[key]
    capsys.readouterr()


# ================================================================================ the page
def test_the_switches_page_drew_no_friday_line_and_hid_a_stale_row(tmp_path):
    """The reader of the new reading: ``renderCostGate`` draws the Friday line from
    ``/api/switches.cost_gate.friday`` -- every key with its source, and, when a row still holds
    the old default, the sentence with the command that clears it. A reading that is served and
    never drawn is the shape of 'built, tested and never called'."""
    from tbot.web import api as api_mod
    from tbot.web.api import DashboardState
    from tests.page_harness import js, run_page

    now = dt.datetime(2026, 10, 20, 12, 0, tzinfo=dt.UTC)

    def served(directory, rows=None, **config):
        directory.mkdir()
        if rows is not None:
            (directory / "config_cache.json").write_text(json.dumps(rows))
        cfg = {**load_config({}), "data_dir": str(directory), **config}
        return api_mod._switches_payload(DashboardState(config=cfg), now)

    stale = served(tmp_path / "stale", rows=dict(STALE), **STALE)
    friday = stale["cost_gate"]["friday"]
    assert set(friday["stale"]) == set(STALE) and friday["severity"] == "error"
    assert remedy_for(*STALE) in friday["problem"]
    out = run_page(f"""
      renderSwitches({js(stale)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "Friday mode" in out["html"] and remedy_for(*STALE) in out["html"], out["html"]
    assert "warn" in out["cls"]

    clean = served(tmp_path / "clean")
    assert clean["cost_gate"]["friday"]["problem"] is None
    assert clean["cost_gate"]["friday"]["sources"] == dict.fromkeys(FRIDAY_KEYS, "default")
    out = run_page(f"""
      renderSwitches({js(clean)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "Friday mode" in out["html"] and "max_cost_per_contract = 1500 (default)" in out["html"]
    assert "$1,500 contract" in out["html"] and "$15.00" in out["html"], out["html"]
    assert "warn" not in out["cls"]


# ============================================================ the deposit, through the command
def test_the_capital_command_added_four_thousand_and_the_cap_followed(tmp_path):
    """The operator's act, not the build's: ``python -m tbot.capital add 4000 --allow-large`` after
    16:00 ET. The deposit is a LEDGER EVENT (the ``capital`` setting stays $1,000), and the
    per-trade cap the command reports follows the float to the $1,500 cap -- where the old $250
    stood, the same deposit changed nothing (Part A, run on a copy of the live ledger)."""
    from tests._capital_cli_support import make_ledger, run_cli
    from tests._capital_support import SUNDAY_NOON

    make_ledger(tmp_path)
    friday = {"TBOT_MAX_COST_PER_CONTRACT": "1500", "TBOT_DAILY_TRADING_BUDGET": "1500",
              "TBOT_MAX_TRADES_PER_DAY": "1", "TBOT_OPENING_DRIVE_MAX_FIRES_PER_DAY": "1",
              "TBOT_MACD_RSI_MAX_FIRES_PER_DAY": "1", "TBOT_MAX_DTE": "90",
              "TBOT_MAX_POSITION_FRACTION": "0.40"}
    before = run_cli(tmp_path, "status", now=SUNDAY_NOON, env=friday)[1]
    refused, text = run_cli(tmp_path, "add", "4000", "--note", "paper friday mode",
                            now=SUNDAY_NOON, env=friday)
    assert refused == 1 and "--allow-large" in text, "a deposit above the float needs --allow-large"
    code, text = run_cli(tmp_path, "add", "4000", "--allow-large", "--note", "paper friday mode",
                         now=SUNDAY_NOON, env=friday)
    assert code == 0, text
    after = run_cli(tmp_path, "status", now=SUNDAY_NOON, env=friday)[1]
    assert "$1,500.0000" in after and "$1,500.0000" not in before, (before, after)
    # and with the $250 cap still in force (a stale row) the same deposit changes nothing, which is
    # the hazard the boot report names
    stale = run_cli(tmp_path, "status", now=SUNDAY_NOON,
                    env={**friday, "TBOT_MAX_COST_PER_CONTRACT": "250"})[1]
    assert "$250.0000" in stale and "$1,500.0000" not in stale

# `test_an_environment_line_held_the_old_friday_value_and_boot_named_a_line_to_remove` lived here:
# TBOT_MAX_TRADES_PER_DAY=15 as "the pre-Friday value the friday-mode reading flags at ERROR".
# Removed on 27 Oct 2026: `max_trades_per_day` left `PRE_FRIDAY`/`FRIDAY_KEYS` when the operator
# reverted the shipped default back to 15, so 15 is now the CURRENT value, not a stale relic, and
# the friday-mode reading no longer looks at this key at all. The equivalent coverage (an
# environment line holding the OLDER, 13-Oct-superseded value of 20) is
# ``tests/test_the_operator_caps.py::test_an_environment_line_held_the_old_cap_and_boot_named_a_row_to_clear``.
