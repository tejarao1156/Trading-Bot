"""TIER-PROMOTION (5 Nov 2026): the mode gate around REAL order placement.

Two things proven here, each named after the mistake it would be:

1. A strategy demoted to shadow (`opening_drive_mode="shadow"`) must never have a NEW candidate
   submitted to the broker -- but it must still be priced, risk-evaluated and recorded, so the
   shadow loop keeps grading it exactly as today (section 6 / section 7 step 3).
2. Demoting a strategy must NOT touch an already-open REAL position: it still receives a real
   sell order through the normal exit ladder (section 10 finding #1). The fixture here
   (`engine_for`, `bought`, `snapshot_of`, `ladder_at`, `AFTER_FLATTEN`) mirrors
   `tests/test_long_term_exit_isolation.py`'s own proven pattern for forcing a real SESSION_END
   exit, because that is the simplest exit path every lot -- regardless of its strategy's tier
   -- is guaranteed to take once the session-end flatten window is reached.
"""
import datetime as dt

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitReason, ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
AFTER_FLATTEN = dt.datetime(2026, 9, 3, 15, 50, tzinfo=ET)   # past the 15:40 session-end flatten
CFG = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0}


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


def bought(pf: Portfolio, occ: str, price: float, at: dt.datetime) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=price, fees=0.0, filled_at=at,
                       spread_at_fill=0.04), fill_key=f"buy-{occ}-{at.isoformat()}")


def engine_for(pf: Portfolio, snap: ChainSnapshot, *, now: dt.datetime = OPEN,
               config: dict | None = None, **kw) -> Engine:
    defaults = dict(
        ladder=ladder_at(now), portfolio=pf, broker=SimulatedBroker(clock=now),
        config=config if config is not None else CFG,
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
        propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False,
    )
    defaults.update(kw)
    return Engine(**defaults)


# ===================================================================== entries: new candidates
def test_a_shadow_tier_strategys_candidate_is_graded_but_never_submitted():
    """A strategy's own mode key set to "shadow" must stop its candidates reaching the broker,
    while leaving them priced and risk-evaluated -- `priced_candidates` is the shadow loop's
    own input (`Application._record_shadow_loop` -> `shadow_loop.record_forward_cycle`), so a
    row that never lands there would silently stop grading a demoted strategy instead of
    merely stopping it from ordering.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=OPEN)
    pf = Portfolio(starting_cash=2000.0)

    def propose(_snap, _clusters, _result):
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
            meta={"strategy": "opening_drive"},
        )]

    cfg = {**CFG, "opening_drive_mode": "shadow"}
    eng = engine_for(pf, snap, now=OPEN, config=cfg, propose=propose)
    result = eng.tick(OPEN)

    assert not result.orders, "a shadow-tier strategy's candidate must never be submitted"
    assert not pf.open_positions, "no real position may open for a shadow-tier candidate"
    assert result.priced_candidates, "the candidate must still be priced and risk-evaluated"
    intent, decision = result.priced_candidates[0]
    assert intent.meta.get("strategy") == "opening_drive"
    assert decision.allowed, (
        "the risk decision itself must be unaffected by tier -- finding #10's own requirement "
        "that a shadow fire clear the SAME entry gates a real order would")


def test_a_paper_tier_strategys_candidate_is_submitted_exactly_as_before():
    """The control: the identical candidate, tagged for a strategy whose mode is "act" (the
    default for every strategy this build did not demote), is submitted exactly as it was
    before this gate existed -- proving the gate is strategy-specific, not a global brake.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=OPEN)
    pf = Portfolio(starting_cash=2000.0)

    def propose(_snap, _clusters, _result):
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
            meta={"strategy": "long_term"},
        )]

    eng = engine_for(pf, snap, now=OPEN, config=dict(CFG), propose=propose)
    result = eng.tick(OPEN)

    assert result.orders, "a paper-tier strategy's candidate must still be submitted"
    assert pf.open_positions


# ============================================================== exits: already-open positions
def test_an_open_position_from_a_newly_demoted_strategy_still_exits_for_real():
    """Section 10 finding #1, named directly: demoting a strategy to shadow must not turn an
    ALREADY-OPEN real position into a lot nothing can sell for real. Only NEW entries are
    gated by tier (`Engine._tier_blocks_submission`, called from the entry loop only); the
    exit path (`Engine._run_exits`) never reads `promoted_strategies` at all, so a lot opened
    before the demotion is exited through the ordinary ladder exactly as if its strategy had
    never been demoted.
    """
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q, at=AFTER_FLATTEN)
    pf = Portfolio(starting_cash=5000.0)
    opened = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)
    bought(pf, occ, 10.00, opened)

    # The strategy that (hypothetically) opened this lot is demoted to shadow AFTER the fill --
    # exactly the sequence a real demotion follows: the position already exists, and only then
    # does the strategy's mode key flip.
    cfg = {**CFG, "opening_drive_mode": "shadow"}
    eng = engine_for(pf, snap, now=AFTER_FLATTEN, config=cfg, marks=lambda: {occ: 10.05})
    eng.tick(AFTER_FLATTEN)

    assert not pf.open_positions, (
        "the open lot was not closed: a demoted strategy's existing real position became "
        "un-sellable")
    reason, _detail = eng.last_exit_look.get(occ, (None, None))
    assert reason == str(ExitReason.SESSION_END), (
        f"expected a real SESSION_END exit on the demoted strategy's open lot, got {reason}")


def test_mutation_gating_the_exit_loop_on_tier_would_strand_the_open_position(monkeypatch):
    """The mutation performed for real, proving the preceding test is sensitive to exactly the
    defect it is named after and not vacuously true: force `_run_exits` to skip a lot whose
    strategy is shadow-tier (simulating "the tier gate was wired into exits too"), and confirm
    the SAME fixture then shows no real sell order.
    """
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q, at=AFTER_FLATTEN)
    pf = Portfolio(starting_cash=5000.0)
    opened = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)
    bought(pf, occ, 10.00, opened)

    cfg = {**CFG, "opening_drive_mode": "shadow"}
    eng = engine_for(pf, snap, now=AFTER_FLATTEN, config=cfg, marks=lambda: {occ: 10.05})

    real_run_exits = Engine._run_exits

    def mutant_run_exits(self, now, marks, *a, **kw):
        # The reinstated defect: the exit stage refuses to even run for a shadow-tier lot.
        if self.promoted_strategies.get("opening_drive") == "shadow":
            return
        return real_run_exits(self, now, marks, *a, **kw)

    monkeypatch.setattr(Engine, "_run_exits", mutant_run_exits)
    eng.tick(AFTER_FLATTEN)

    assert pf.open_positions, (
        "the mutation did not reproduce the defect the preceding test guards against: the lot "
        "closed even though the exit stage was made to skip shadow-tier strategies")
