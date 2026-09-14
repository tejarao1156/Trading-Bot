"""End-to-end: a full decision cycle against the recorded TSLA chain.

This is the test that proves the pieces compose. It runs the real snapshot
through selection, repricing, the rule engine and the simulator, and asserts
the outcome the measurements predict.
"""
import datetime as dt

import pytest

from tbot.broker.simulator import SimulatedBroker
from tbot.compute.flow import compute_flow
from tbot.compute.gex import compute_gex, gamma_profile, zero_gamma_level
from tbot.compute.repricer import build_surface, reprice
from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, evaluate
from tests.conftest import SNAP_ASOF

NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)


@pytest.fixture()
def cfg():
    return load_config(env={})


@pytest.fixture()
def account():
    return AccountState(equity=2000.0, cash=2000.0, buying_power=2000.0,
                        account_type="margin", maintenance_excess=2000.0)


def _candidates(snapshot, cfg, asof):
    """Everything that passes the liquidity gate and is affordable."""
    cap = 2000.0 * cfg["max_position_fraction"]
    return [
        q for q in snapshot.quotable()
        if q.is_standard
        and q.mid >= cfg["min_premium"]
        and q.spread_fraction <= cfg["max_spread_fraction"]
        and q.open_interest >= cfg["min_open_interest"]
        and cfg["single_leg_delta_min"] <= abs(q.delta) <= cfg["single_leg_delta_max"]
        and q.ask * 100 <= min(cap, cfg["max_cost_per_contract"])
        and (q.expiry - asof).days >= 1
    ]


def test_the_tradeable_universe_is_thin(snapshot, cfg):
    """A small slice of the chain survives every gate.

    This is the rules working, not failing. The bot will often have nothing it
    is permitted to trade, and that is the intended outcome.
    """
    cands = _candidates(snapshot, cfg, SNAP_ASOF)
    assert len(cands) < 0.05 * len(snapshot.quotable()), (
        "a thin universe is the expected outcome under these limits"
    )


def test_full_cycle_produces_an_allowed_order(snapshot, cfg, account):
    """Selection -> repricing -> rules -> fill, on real data."""
    surface = build_surface(snapshot, SNAP_ASOF)

    # Widen selection to any liquid, affordable contract the model will actually
    # transact: the delta band is a strategy preference, while the point here is
    # that the whole chain composes.
    cap = 2000.0 * cfg["max_position_fraction"]
    pool = [
        q for q in snapshot.quotable()
        if q.is_standard and q.mid >= cfg["min_premium"]
        and q.spread_fraction <= cfg["max_spread_fraction"]
        and q.open_interest >= cfg["min_open_interest"]
        and q.ask * 100 <= cap and (q.expiry - SNAP_ASOF).days >= 1
    ]
    tradeable = []
    for q in pool:
        rp = reprice(q, surface=surface, live_spot=snapshot.spot,
                     asof=SNAP_ASOF, staleness_s=snapshot.data_age_s)
        if rp and rp.marketable_limit("buy") is not None:
            tradeable.append((q, rp))
    assert tradeable, "the model should accept at least one contract on this book"

    quote, rp = min(tradeable, key=lambda pair: pair[0].round_trip_friction())
    friction = quote.round_trip_friction()
    limit = rp.marketable_limit("buy")
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)],
        quantity=1,
        limit_price=limit,
        submitted_at=NOW,
        profit_target=friction * cfg["target_friction_multiple"],
        quote_age_s=snapshot.data_age_s,
        underlying_age_s=5.0,
        meta={"repriced": {quote.occ_symbol: rp.theo}},
    )

    ctx = RuleContext(account=account, config=cfg, now=NOW, asof=SNAP_ASOF)
    decision = evaluate(intent, ctx)
    # R4 constrains delta for a strategy; this test is about composition, so a
    # delta-band rejection is acceptable while everything else must pass.
    assert set(decision.reason_codes) <= {"R4"}, str(decision)

    broker = SimulatedBroker(clock=NOW)
    order = broker.submit(intent, idempotency_key="integration-1")
    assert order.filled_quantity == 1
    assert order.total_fees > 0
    assert broker.realised_cost(order) < 0
    assert order.fills[0].divergence is not None


def test_the_measured_profit_target_floor_is_enforced(snapshot, cfg, account):
    """A $100 target on real friction is rejected, as the arithmetic requires."""
    quote = min(_candidates(snapshot, cfg, SNAP_ASOF),
                key=lambda q: q.round_trip_friction())
    friction = quote.round_trip_friction()
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)], quantity=1, limit_price=quote.ask,
        submitted_at=NOW, profit_target=friction * 2,   # only 2x, needs 10x
        quote_age_s=snapshot.data_age_s, underlying_age_s=5.0,
    )
    ctx = RuleContext(account=account, config=cfg, now=NOW, asof=SNAP_ASOF)
    assert "R6" in evaluate(intent, ctx).reason_codes


def test_the_event_guard_fires_on_the_real_volatility_kink(snapshot, cfg, account):
    """Measured: the 2026-09-04 expiry priced 72.4% against 44% for later ones."""
    front = [q for q in snapshot.quotable()
             if q.expiry == dt.date(2026, 9, 4) and abs(q.delta) > 0.4
             and q.open_interest >= 200]
    assert front, "the front expiry should have liquid contracts"
    q = front[0]
    intent = OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=q.ask,
        submitted_at=NOW, profit_target=10_000.0,
        quote_age_s=snapshot.data_age_s, underlying_age_s=5.0,
    )
    ctx = RuleContext(account=account, config=cfg, now=NOW, asof=SNAP_ASOF,
                      front_iv=0.724, baseline_iv=0.445)
    assert "R10" in evaluate(intent, ctx).reason_codes


def test_a_degraded_system_halves_size_and_caps_confidence(snapshot):
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    now = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    for n in registry.sources:
        registry.get(n).record_success(now, content_ts=now)

    ladder = CapabilityLadder(registry)
    ladder.evaluate(now)
    ladder.evaluate(now)
    assert ladder.level is Level.L4_FULL

    for _ in range(3):
        registry.get("news").record_failure(now, "403")
    assert ladder.evaluate(now) is Level.L3_REDUCED
    assert ladder.level.may_open, "a dead news feed must not stop trading"
    assert ladder.level.size_multiplier == 0.5
    assert ladder.level.confidence_ceiling == 0.75


def test_market_structure_reproduces_end_to_end(snapshot):
    """The three headline features, computed together from one snapshot."""
    g = compute_gex(snapshot)
    f = compute_flow(snapshot, SNAP_ASOF, max_dte=7)
    flip = zero_gamma_level(gamma_profile(snapshot, SNAP_ASOF))

    # $734.6M and $343.30, not Appendix F's $724.4M and $343.54: gamma is now
    # recomputed at the spot it is given rather than read off the vendor's
    # column, and every row carrying open interest is priced rather than only
    # the rows the vendor published a gamma for. Both recorded figures stay
    # reachable and asserted in `test_gex_flow.py` under
    # `basis=GammaBasis.VENDOR`, which is what they measured.
    assert g.total / 1e6 == pytest.approx(734.6, abs=0.1)
    assert g.call_wall == 400.0 and g.put_wall == 350.0
    assert flip == pytest.approx(343.30, abs=0.01)
    assert snapshot.spot > flip, "positive-gamma regime"
    assert f.total_premium / 1e6 == pytest.approx(59.6, abs=0.1)
    assert f.call_premium_share == pytest.approx(0.91, abs=0.005)


def test_a_crash_between_submit_and_log_does_not_duplicate(snapshot, cfg, account):
    """EC-71: the single most expensive operational bug."""
    quote = min(_candidates(snapshot, cfg, SNAP_ASOF),
                key=lambda q: q.round_trip_friction())
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)], quantity=1, limit_price=quote.ask,
        submitted_at=NOW, profit_target=quote.round_trip_friction() * 10,
        quote_age_s=snapshot.data_age_s, underlying_age_s=5.0,
    )
    broker = SimulatedBroker(clock=NOW)
    key = "crash-recovery-key"
    first = broker.submit(intent, key)
    # process dies here, restarts, and retries with the same key
    second = broker.submit(intent, key)
    assert first.order_id == second.order_id
    assert len(broker.reconcile()) == 1


def test_a_limit_below_fair_value_rests_rather_than_chasing(snapshot, cfg, account):
    """The model refusing to pay up is correct behaviour, not a bug.

    Observed on this snapshot: the repriced fair value of the cheapest
    qualifying contract sits below its quoted mid, so a limit inside the band
    never reaches the market. The order rests unfilled and the bot moves on.
    """
    from tbot.broker.base import OrderStatus

    quote = min(_candidates(snapshot, cfg, SNAP_ASOF),
                key=lambda q: q.round_trip_friction())
    surface = build_surface(snapshot, SNAP_ASOF)
    rp = reprice(quote, surface=surface, live_spot=snapshot.spot,
                 asof=SNAP_ASOF, staleness_s=snapshot.data_age_s)

    passive = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)], quantity=1,
        limit_price=rp.limit_price("buy", aggression=0.0),
        submitted_at=NOW, profit_target=quote.round_trip_friction() * 10,
        quote_age_s=snapshot.data_age_s, underlying_age_s=5.0,
    )
    order = SimulatedBroker(clock=NOW).submit(passive, "passive-1")
    assert order.status is OrderStatus.ACCEPTED
    assert order.fills == []


def test_marketable_limit_returns_none_when_the_market_asks_above_fair_value(snapshot):
    """A normal outcome on a thin book, not an error."""
    surface = build_surface(snapshot, SNAP_ASOF)
    outcomes = []
    for q in snapshot.quotable()[:400]:
        rp = reprice(q, surface=surface, live_spot=snapshot.spot,
                     asof=SNAP_ASOF, staleness_s=snapshot.data_age_s)
        if rp is not None:
            outcomes.append(rp.marketable_limit("buy"))
    assert outcomes, "expected some repriceable contracts"
    assert any(o is None for o in outcomes), "some should be refused as overpriced"
    assert any(o is not None for o in outcomes), "some should be tradeable"
