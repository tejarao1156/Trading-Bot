"""LONG-TERM (27 Oct 2026): double-spend safety across proposers, the third of the three
isolation proofs the build brief asks for.

CLAUDE.md section 4: "Account state is recomputed for every candidate, never once per tick."
This test proves a long-term candidate and an opening-drive candidate proposed in the SAME
cycle cannot together commit more than the real account can afford, using the engine's existing
re-check-per-candidate mechanism -- no new code was added for this property; it already existed
for every other pair of proposers, and this proves it was not accidentally bypassed for the new
one.
"""
import datetime as dt

from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)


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


def snapshot_of(*quotes, at: dt.datetime = OPEN) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at, spot=372.80,
                         quotes=list(quotes))


def entries(result) -> list:
    return [o for o in result.orders if not (o.intent.meta or {}).get("exit")]


def test_a_long_term_and_an_opening_drive_candidate_cannot_together_overspend_the_account():
    """A $1,200 float, a 90% total-exposure ceiling ($1,080), two $700 candidates proposed in
    the SAME cycle (one tagged `long_term`, one `opening_drive`): only ONE may fill, because the
    second candidate's R15 check reads the book AFTER the first one's fill, not the cycle-start
    snapshot. If account state were computed once per tick instead, both would be evaluated
    against the ORIGINAL $1,200 float and both would pass (the control below proves this).
    """
    # 2026-09-25: before Q3 2026 deliveries (10-02) and earnings (10-21), so R17 never enters
    # this picture -- the property under test is R15's live recompute, not the earnings gate.
    occ_a = "TSLA260925C00400000"
    occ_b = "TSLA260925C00410000"
    qa = quote(occ_symbol=occ_a, expiry=dt.date(2026, 9, 25), strike=400.0,
              bid=6.98, ask=7.00, last=6.99, delta=0.35, open_interest=500)
    qb = quote(occ_symbol=occ_b, expiry=dt.date(2026, 9, 25), strike=410.0,
              bid=6.98, ask=7.00, last=6.99, delta=0.30, open_interest=500)
    snap = snapshot_of(qa, qb)
    pf = Portfolio(starting_cash=1200.0)

    def propose(_snap, _clusters, _result):
        return [
            OrderIntent(legs=[Leg(quote=qa, side=Side.BUY)], quantity=1, limit_price=7.00,
                       submitted_at=OPEN, profit_target=150.0, quote_age_s=10.0,
                       underlying_age_s=5.0, meta={"strategy": "long_term"}),
            OrderIntent(legs=[Leg(quote=qb, side=Side.BUY)], quantity=1, limit_price=7.00,
                       submitted_at=OPEN, profit_target=350.0, quote_age_s=10.0,
                       underlying_age_s=5.0, meta={"strategy": "opening_drive"}),
        ]

    cfg = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 1200.0,
          "max_position_fraction": 1.0,          # the per-position cap does not bind here
          "max_total_exposure_fraction": 0.90,   # $1,080 of a $1,200 float
          "max_cost_per_contract": 0, "daily_trading_budget": 0, "max_trades_per_day": 0,
          "long_term_max_fires_per_day": 0, "opening_drive_max_fires_per_day": 0}
    eng = Engine(ladder=ladder_at(OPEN), portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                config=cfg, fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                propose=propose, exit_rules=ExitRules(), dry_run=False, marks=dict)
    result = eng.tick(OPEN)

    filled = entries(result)
    assert len(filled) == 1, (
        f"both $700 candidates filled on a $1,200 float with a $1,080 exposure ceiling -- the "
        f"book was not re-read between them: {[o.intent.legs[0].quote.occ_symbol for o in filled]}")
    total_cost = sum(o.intent.net_debit for o in filled)
    assert total_cost <= 1080.0 + 1e-6, f"the account spent ${total_cost:.2f}, over its ceiling"
    refusal_codes = {code for d in result.decisions for code in d.reason_codes}
    assert "R15" in refusal_codes, (
        f"the second candidate was refused by something other than R15: {refusal_codes}")


def test_control_a_single_candidate_of_either_strategy_fills_cleanly():
    """The control: with only ONE $700 candidate proposed (either tag), it fills -- proving the
    refusal above is the live recompute catching a REAL double-spend, not R15 refusing
    everything regardless of size.
    """
    occ_a = "TSLA260925C00400000"
    qa = quote(occ_symbol=occ_a, expiry=dt.date(2026, 9, 25), strike=400.0,
              bid=6.98, ask=7.00, last=6.99, delta=0.35, open_interest=500)
    snap = snapshot_of(qa)
    pf = Portfolio(starting_cash=1200.0)

    def propose(_snap, _clusters, _result):
        return [OrderIntent(legs=[Leg(quote=qa, side=Side.BUY)], quantity=1, limit_price=7.00,
                            submitted_at=OPEN, profit_target=150.0, quote_age_s=10.0,
                            underlying_age_s=5.0, meta={"strategy": "long_term"})]

    cfg = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 1200.0,
          "max_position_fraction": 1.0, "max_total_exposure_fraction": 0.90,
          "max_cost_per_contract": 0, "daily_trading_budget": 0, "max_trades_per_day": 0,
          "long_term_max_fires_per_day": 0, "opening_drive_max_fires_per_day": 0}
    eng = Engine(ladder=ladder_at(OPEN), portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                config=cfg, fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                propose=propose, exit_rules=ExitRules(), dry_run=False, marks=dict)
    result = eng.tick(OPEN)
    assert entries(result), f"the control candidate did not fill: {result.errors}"
