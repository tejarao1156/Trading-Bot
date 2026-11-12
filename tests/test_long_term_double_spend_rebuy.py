"""F4 (28 Oct 2026): a long-term lot sold at TARGET must join the re-buy cool-off, and the
picker must not nominate a contract the book already holds or one on a cool-off.

``docs/audit/fix-INTEGRATION-FINAL-verify.md``'s F4: ``LongTermExitReason.TARGET`` was not a
member of ``tbot.risk.exits.COOLOFF_AFTER_PROFIT`` or ``GAIN_REASONS`` (``TARGET in
COOLOFF_AFTER_PROFIT`` is ``True``; ``LongTermExitReason.TARGET in COOLOFF_AFTER_PROFIT`` was
``False``), and the picker (``tbot.paper_trading.compute.long_term.pick_contract``) had no ``held``/
``cooled_off`` parameters at all -- so after a +15% sale, the next cycle's candidate could be
the SAME contract, bought back at the ask having just paid the spread to sell it. Bounded by
R20's 2-a-day cap, which is why the validator rated it non-blocking, but still a real gap.
"""
import datetime as dt

import tbot.engine as engine_mod
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.compute.long_term import LongTermProfile, pick_contract
from tbot.paper_trading.risk.long_term_exits import LongTermExitReason
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OPENED = dt.datetime(2026, 8, 20, 9, 45, tzinfo=ET)

PROFILE = LongTermProfile(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
                          target_dte=28, max_dte=90, take_profit_fraction=0.15,
                          stop_fraction=0.20, max_hold_days=45, max_fires_per_day=2,
                          event_flatten_lead_days=3)


# ======================================================== the cool-off set, direct and cheap
def test_long_terms_target_reason_is_in_the_combined_cooloff_sets_engine_reads():
    """Unit-level pin of the combination `Engine` actually evaluates (`_ALL_COOLOFF_AFTER_
    PROFIT`/`_ALL_GAIN_REASONS`/`_ALL_COOLOFF_NEEDS_A_GAIN`), independent of running a cycle."""
    assert LongTermExitReason.TARGET in engine_mod._ALL_COOLOFF_AFTER_PROFIT
    assert LongTermExitReason.TARGET in engine_mod._ALL_GAIN_REASONS
    assert LongTermExitReason.TARGET in engine_mod._ALL_COOLOFF_NEEDS_A_GAIN
    # The shared ladder's own sets are UNCHANGED (additive only, never mutated in place).
    from tbot.risk.exits import COOLOFF_AFTER_PROFIT
    assert LongTermExitReason.TARGET not in COOLOFF_AFTER_PROFIT


def test_mutation_without_the_combination_long_terms_target_was_not_a_cooloff_reason():
    """The mutation performed for real: the exact state of the tree before this fix -- only
    the shared ladder's own `COOLOFF_AFTER_PROFIT`, with no long-term reason joined."""
    from tbot.risk.exits import COOLOFF_AFTER_PROFIT
    assert LongTermExitReason.TARGET not in COOLOFF_AFTER_PROFIT, (
        "the mutation's premise is wrong: the ladder's own set already carries it")


# ========================================================= the engine, end to end, real sale
def ladder_at(now: dt.datetime) -> CapabilityLadder:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(reg)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


def test_a_long_term_target_sale_joined_the_re_buy_cool_off():
    """A real engine, a real long-term lot sold at its own +15% target: `Engine.cooled_off`
    must hold the contract back, with kind "profit" -- the exact property R2/R15/R7 cannot
    give, and the exact one `CycleResult.cooled_off` exists to answer for the proposer.
    """
    occ = "TSLA261030C00400000"
    q_sell = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
                  bid=5.80, ask=5.85, last=5.82, delta=0.35, open_interest=500)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[q_sell])
    pf = Portfolio(starting_cash=5000.0)
    from tbot.broker.base import Fill
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=5.00, fees=0.0, filled_at=OPENED,
                       spread_at_fill=0.04), fill_key=f"buy-{occ}")
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(dt.date(2026, 8, 20), occ=occ, filled_at=OPENED, side="call", qty=1)

    cfg = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0,
          "long_term_enabled": True, "long_term_take_profit_fraction": 0.15,
          "long_term_stop_fraction": 0.20, "reentry_after_profit_cooloff_minutes": 15.0}
    eng = Engine(ladder=ladder_at(OPEN), portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                config=cfg, fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False,
                marks=lambda: {occ: 5.85},
                long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    eng.tick(OPEN)

    held = pf.positions.get(occ)
    assert held is not None and not held.is_open, (
        f"the fixture's premise is wrong: the lot was not sold at the +15% target: "
        f"{eng.last_exit_look.get(occ)}")
    reason, _detail = eng.last_exit_look.get(occ, (None, None))
    assert reason == str(LongTermExitReason.TARGET), reason

    cool = eng.cooled_off(OPEN)
    assert occ in cool, (
        f"a long-term lot sold at its own +15% target did not join the re-buy cool-off: {cool}")
    assert cool[occ].kind == "profit"


def test_control_an_ordinary_targets_sale_still_joined_the_cool_off_unchanged():
    """The control: an ORDINARY (non-long-term) lot sold at the shared ladder's own TARGET
    still joins the cool-off exactly as before -- proving the combination above is additive,
    not a change to the existing behaviour."""
    occ = "TSLA261030C00410000"
    q_sell = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=410.0,
                  bid=1.85, ask=1.90, last=1.87, delta=0.35, open_interest=500)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[q_sell])
    pf = Portfolio(starting_cash=5000.0)
    from tbot.broker.base import Fill
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.20, fees=0.0,
                       filled_at=OPEN - dt.timedelta(minutes=30), spread_at_fill=0.04),
                 fill_key=f"buy-{occ}")

    cfg = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0,
          "reentry_after_profit_cooloff_minutes": 15.0}
    eng = Engine(ladder=ladder_at(OPEN), portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                config=cfg, fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                propose=lambda *_: [], exit_rules=ExitRules(target_fraction=0.5),
                dry_run=False, marks=lambda: {occ: 1.90})
    eng.tick(OPEN)

    held = pf.positions.get(occ)
    assert held is not None and not held.is_open, "the control lot was not sold"
    cool = eng.cooled_off(OPEN)
    assert occ in cool and cool[occ].kind == "profit"


# ============================================================ the picker, held/cooled-off
def _quotes() -> list:
    a = quote(occ_symbol="TSLA261030C00400000", expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=4.90, ask=5.00, last=4.95, delta=0.35, open_interest=500)
    b = quote(occ_symbol="TSLA261030C00410000", expiry=dt.date(2026, 10, 30), strike=410.0,
             bid=4.95, ask=5.05, last=5.00, delta=0.34, open_interest=500)
    return [a, b]


def test_the_picker_excluded_a_held_contract():
    quotes = _quotes()
    cfg = {**load_config(env={})}
    picked_default = pick_contract(quotes, "up", asof=dt.date(2026, 9, 3), config=cfg,
                                   profile=PROFILE)
    assert picked_default.occ_symbol == "TSLA261030C00400000", (
        "the fixture's premise is wrong: A was not the top-ranked contract by default")

    picked = pick_contract(quotes, "up", asof=dt.date(2026, 9, 3), config=cfg, profile=PROFILE,
                           held=("TSLA261030C00400000",))
    assert picked is not None and picked.occ_symbol == "TSLA261030C00410000", (
        f"a contract the book already holds was nominated anyway: {picked}")


def test_the_picker_excluded_a_cooled_off_contract():
    quotes = _quotes()
    cfg = {**load_config(env={})}
    picked = pick_contract(quotes, "up", asof=dt.date(2026, 9, 3), config=cfg, profile=PROFILE,
                           cooled_off={"TSLA261030C00400000": object()})
    assert picked is not None and picked.occ_symbol == "TSLA261030C00410000", (
        f"a contract on a re-buy cool-off was nominated anyway: {picked}")


def test_the_picker_returned_none_when_the_only_survivor_is_held_or_cooled_off():
    cfg = {**load_config(env={})}
    only = [quote(occ_symbol="TSLA261030C00400000", expiry=dt.date(2026, 10, 30), strike=400.0,
                 bid=4.90, ask=5.00, last=4.95, delta=0.35, open_interest=500)]
    assert pick_contract(only, "up", asof=dt.date(2026, 9, 3), config=cfg, profile=PROFILE,
                         held=("TSLA261030C00400000",)) is None
    assert pick_contract(only, "up", asof=dt.date(2026, 9, 3), config=cfg, profile=PROFILE,
                         cooled_off={"TSLA261030C00400000": object()}) is None


def test_mutation_without_held_or_cooled_off_the_picker_nominated_the_excluded_contract():
    """The mutation performed for real: calling the picker with neither argument (today's
    default, and the exact state of the tree before this fix) nominates the contract that
    should have been excluded."""
    quotes = _quotes()
    cfg = {**load_config(env={})}
    picked = pick_contract(quotes, "up", asof=dt.date(2026, 9, 3), config=cfg, profile=PROFILE)
    assert picked is not None and picked.occ_symbol == "TSLA261030C00400000", (
        "the mutation's premise is wrong: A is not nominated with no exclusion at all")
