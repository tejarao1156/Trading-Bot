"""The drive's budget was half of R2's cap, and a settings row hid the fix.

Measured, Wednesday 30 Sep 2026: on a $764.44 float R2's per-position cap is
$191.11 (25%), and the opening drive's budget was HALF of that, $95.55. At
$95.55 the drive found no put all day (0-2 of the contracts pass its other
filters); at $191.11, 8-10 do. The operator approved giving the drive 100% of
R2's cap, and no more: R2 still refuses any single order above it.

The first attempt raised the DEFAULT of ``opening_drive_max_cost_fraction`` and
would have changed nothing on the running bot, because the live settings table
(mirrored in ``~/.trading-bot/config_cache.json``) holds a row
``opening_drive_max_cost_fraction = 0.5``, and a row outranks a default. The
share now lives under a NEW key, ``opening_drive_budget_share``, which has no
row.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json

import pytest

from tbot.app import _make_proposer, build
from tbot.config import DEFAULTS, load_config
from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.market_calendar import session_for
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio, affordable_cap
from tbot.risk.rules import r2_max_position
from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE
from tbot.shadow_learning.compute.opening_drive import drive_budget, lab_budget
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.legacy_caps import LEGACY_CAPS
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.test_risk_rules import account, ctx
from tests.test_the_drive_chose_under_its_budget_and_offered_over_it import AT

FLOAT = 764.44
CAP = 191.11            # 25% of 764.44, R2's per-position cap
OLD_HALF = 95.55        # what the drive was allowed
SHARE = "opening_drive_budget_share"
OLD_KEY = "opening_drive_max_cost_fraction"


def _live_row_app(tmp_path, rows: dict):
    """The app built the way the live service builds it: DEFAULTS, then the
    settings table, here the last-known-good cache the service falls back to
    (and the one that mirrors the table), then the overlay."""
    (tmp_path / "config_cache.json").write_text(json.dumps(rows))
    return build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})


def test_a_changed_default_did_not_reach_the_running_bot_because_a_settings_row_outranked_it(
        tmp_path):
    """The live table holds the old key at 0.5. Build the config as the service
    does and the drive's budget at a $764.44 float must be $191.11, not $95.55.

    A default in config.py is only the lowest layer: a row in the settings
    table is applied over it, and the live row was seeded from the old default
    and never revisited.
    """
    live_rows = {
        "capital": 1000.0, "max_position_fraction": 0.25,
        "max_cost_per_contract": 250.0, "opening_drive_enabled": True,
        # The live table also holds the start key's row. That key was retired on
        # 3 Oct 2026 (replaced by `opening_drive_first_entry_min`), so this row is
        # now refused, as OLD_KEY's is: kept here because the live table really
        # carries it and this build must survive it.
        "opening_drive_start_min": 16.0, OLD_KEY: 0.5,
    }
    app = _live_row_app(tmp_path, live_rows)
    try:
        float_cap = affordable_cap(app.config, Portfolio(starting_cash=FLOAT))
        assert float_cap == pytest.approx(CAP, abs=0.005)
        budget = drive_budget(app.config, float_cap)
        assert budget == pytest.approx(CAP, abs=0.005), (
            f"the drive's budget on the running bot is ${budget:.2f}; the "
            f"stale {OLD_KEY}=0.5 row still outranks the new default "
            f"(${OLD_HALF} is the old half)")
        assert budget > OLD_HALF + 90.0
        assert drive_budget(app.config) == pytest.approx(250.0)   # declared float
    finally:
        app.close()


def test_the_old_keys_stale_row_is_refused_rather_than_obeyed():
    """The retired key has no reader; its row must not be merged as policy."""
    assert OLD_KEY not in DEFAULTS
    accepted, complaints = validate_overlay({OLD_KEY: 0.5}, DEFAULTS)
    assert OLD_KEY not in accepted
    assert any(OLD_KEY in c for c in complaints), complaints


def test_the_new_share_is_a_whole_cap_at_most_and_a_row_cannot_exceed_it():
    assert DEFAULTS[SHARE] == 1.0
    lo, hi = BOUNDS[SHARE]
    assert hi == 1.0 and 0.0 < lo < 0.5
    ok, _ = validate_overlay({SHARE: 1.0}, DEFAULTS)
    assert ok[SHARE] == 1.0
    ok, _ = validate_overlay({SHARE: 0.5}, DEFAULTS)
    assert ok[SHARE] == 0.5, "a row can still tighten it"
    for bad in (1.01, 2.0, 0.0, -0.5):
        accepted, complaints = validate_overlay({SHARE: bad}, DEFAULTS)
        assert SHARE not in accepted, bad
        assert any(SHARE in c for c in complaints), (bad, complaints)


def test_an_environment_share_above_one_still_cannot_exceed_the_desk_cap():
    """The host is allowed more than a row (`_refuse_meaningless` applies no
    BOUNDS), so the code caps the share: a budget above R2's cap is an order
    R2 can only refuse."""
    cfg = load_config({"TBOT_OPENING_DRIVE_BUDGET_SHARE": "3.0"})
    assert cfg[SHARE] == 3.0, "the env value is read as written"
    # the desk cap at the declared $1,000 float: $400 on paper since FRIDAY-MODE (19 Oct 2026; the
    # 40% fraction binds under the $1,500 contract cap), $250 on a prod profile (the cap binds)
    assert lab_budget(cfg) == pytest.approx(400.0)
    assert drive_budget(cfg, 191.11) == pytest.approx(191.11)
    prod = load_config({"TBOT_PROFILE": "prod", "TBOT_OPENING_DRIVE_BUDGET_SHARE": "3.0"})
    assert lab_budget(prod) == pytest.approx(250.0)
    # A negative share is kept as written and refuses every contract.
    neg = load_config({"TBOT_OPENING_DRIVE_BUDGET_SHARE": "-0.5"})
    assert lab_budget(neg) < 0


def test_at_the_declared_float_the_drive_budget_is_the_whole_desk_cap():
    cfg = load_config(env={})
    # $400 since FRIDAY-MODE (19 Oct 2026): at the declared float 40% of it binds and the drive
    # budget IS R2's cap ($250 before, when the contract cap bound; still $250 on a prod profile)
    assert lab_budget(cfg) == pytest.approx(400.0)
    assert affordable_cap(cfg, Portfolio(starting_cash=1000.0)) == pytest.approx(400.0)
    assert drive_budget(cfg, 400.0) == pytest.approx(400.0)
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    assert lab_budget(prod) == pytest.approx(250.0)
    assert affordable_cap(prod, Portfolio(starting_cash=1000.0)) == pytest.approx(250.0)
    assert drive_budget(prod, 250.0) == pytest.approx(250.0)
    # and a share below one still applies to both halves of the minimum
    half = {**cfg, SHARE: 0.5}
    assert lab_budget(half) == pytest.approx(200.0)
    assert drive_budget(half, 191.11) == pytest.approx(95.555)


def test_the_drive_spent_more_than_the_account_cap():
    """No order above R2's cap, and R2 itself is asked.

    The cap is the live float's, not the declared one's. delta 0.45 at $220
    ranks first; delta 0.30 at $180 is the one a $764.44 float can buy
    ($191.11). Handing the drive the declared float's $250 on a drawn-down book
    picks the $220 contract, and R2 then refuses the drive's only candidate --
    "rank only what you can buy". At the declared $1,000 float the budget IS
    $250 and the dearer contract is the right one, and R2 allows it.
    """
    from tbot.shadow_learning.compute.opening_drive import select_contract
    from tests.test_opening_drive import DAY, _quote, _reading, _snapshot
    from tests.test_risk_rules import single_leg

    # The 25% R2 share is an input of this test (the figures are the 30 Sep measurement); the
    # shipped default moved to 0.40 on 13 Oct 2026, so both the drive's config and R2's are
    # declared here instead of inherited (tests/legacy_caps.py).
    # tests/test_the_operator_caps.py covers 0.40.
    cfg = {**load_config(env={}), **LEGACY_CAPS}
    expiry = DAY + dt.timedelta(days=2)
    dear = _quote(404.0, "C", expiry, bid=2.18, ask=2.20, delta=0.45)
    cheap = _quote(408.0, "C", expiry, bid=1.78, ask=1.80, delta=0.30)
    book = _snapshot([dear, cheap])

    def r2(equity, quote):
        intent = single_leg(quote=quote, limit_price=quote.ask)
        return r2_max_position(intent, ctx(config=cfg, account=account(
            equity=equity, cash=equity, buying_power=equity,
            maintenance_excess=equity)))

    drawn = drive_budget(cfg, affordable_cap(cfg, Portfolio(starting_cash=FLOAT)))
    assert drawn == pytest.approx(CAP, abs=0.005)
    picked = select_contract(book, _reading(), asof=DAY, config=cfg, budget=drawn)
    assert picked is cheap
    assert r2(FLOAT, picked).passed
    assert not r2(FLOAT, dear).passed, "the fixture's dear contract is over R2's cap"

    full = drive_budget(cfg, affordable_cap(cfg, Portfolio(starting_cash=1000.0)))
    assert full == pytest.approx(250.0)
    picked = select_contract(book, _reading(), asof=DAY, config=cfg, budget=full)
    assert picked is dear
    assert r2(1000.0, picked).passed


# ------------------------------------------------ the real proposer, the real chain
@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    # About the BUDGET, on a recorded chain whose picks are $4-$5-friction contracts the shipped
    # cost gate now refuses before the ranking (QUICK-PROFIT-2, own tests): judged at the gate
    # these figures were measured at. See tests/legacy_cost_gate.py.
    a.config.update(LEGACY_COST_GATE)
    # And at the 25% R2 share they were measured at: the shipped default moved to 0.40 on 13 Oct
    # 2026 (paper only), which makes a $764.44 float's cap $250 and this file's $191.11 figures
    # vanish. The share is an input here (tests/legacy_caps.py);
    # tests/test_the_operator_caps.py covers 0.40.
    a.config.update(LEGACY_CAPS)
    yield a
    a.close()


def _propose_down(app, snapshot, *, float_equity: float):
    """The real proposer at 09:47 on a -0.50% open, on the recorded chain."""
    session = session_for(AT.date())
    assert session is not None
    bars = [Bar(ts=session.open + dt.timedelta(minutes=m), open=400.0,
                high=400.0, low=398.0,
                close=398.0 if m == 15 else 400.0, volume=500_000)
            for m in (0, 5, 10, 15)]
    app.dashboard.intraday = BarSeries("TSLA", "5m", bars)
    app.dashboard.regime = None
    app.dashboard.portfolio = Portfolio(starting_cash=float_equity)
    book = dataclasses.replace(snapshot, ingest_ts=AT.astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard,
                             app.dashboard.opening_drive_log)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    drive = [i for i in propose(book, [], result)
             if (i.meta or {}).get("strategy") == OPENING_DRIVE]
    assert len(drive) <= 1
    return (drive[0] if drive else None), result.errors


def test_the_drive_budget_shrank_with_the_float_and_bought_nothing(app, snapshot):
    """$764.44 float: budget $191.11 (not $95.55) and a put is chosen.

    The recorded chain, a down open. At the old half the drive finds no put it
    can afford; at R2's whole cap it buys one, and what it buys is inside the
    cap.
    """
    cap = affordable_cap(app.config, Portfolio(starting_cash=FLOAT))
    budget = drive_budget(app.config, cap)
    assert budget == pytest.approx(CAP, abs=0.005)

    intent, errors = _propose_down(app, snapshot, float_equity=FLOAT)

    assert intent is not None, (
        f"the drive bought nothing at a ${budget:.2f} budget: {errors}")
    leg = intent.legs[0].quote
    assert leg.right == "P", f"a down open must buy a put, got {leg.occ_symbol}"
    assert intent.limit_price * 100.0 <= budget + 1e-9
    # It is a contract the old half could not have bought.
    assert intent.limit_price * 100.0 > OLD_HALF, (
        f"${intent.limit_price * 100.0:.2f} fits the old ${OLD_HALF} budget, "
        f"so this fixture does not distinguish the two")


def test_the_drive_stays_inside_the_account_cap_on_the_recorded_chain(app, snapshot):
    """The end-to-end half: the real proposer, the recorded chain, R2 asked."""
    for equity, cap in ((FLOAT, CAP), (1000.0, 250.0)):
        app.dashboard.opening_drive_log.days.clear()
        intent, errors = _propose_down(app, snapshot, float_equity=equity)
        assert intent is not None, (equity, errors)
        assert intent.net_debit <= cap + 0.005, (
            f"float ${equity}: the drive offered ${intent.net_debit:.2f} "
            f"against R2's ${cap:.2f}")
        verdict = r2_max_position(
            intent, ctx(account=account(equity=equity, cash=equity,
                                        buying_power=equity,
                                        maintenance_excess=equity)))
        assert verdict.passed, verdict.detail
