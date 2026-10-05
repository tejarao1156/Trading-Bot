"""The flatten-window entry gate was guarded only below the engine.

``Engine.tick`` refuses to open anything inside the session-end flatten window
(``too_late_to_open``), because the exits run before the entries on every
cycle: a position bought at 15:45 is sold by the next tick for SESSION_END, a
full round trip of spread to hold a contract for one cycle. The blind audit
(BLIND-RUN-BCD-W1 survivor 6, E1-14) replaced that ``if`` with ``if False:``
and the whole suite stayed green apart from an unrelated wall-clock flake.
Every test that named ``too_late_to_open`` exercised the helper or a rendered
string; none drove ``Engine.tick`` across the window, and no risk rule
refuses the order behind it. The gate is the only guard, so it is tested
where it lives -- on a tick, submitting live against the simulator -- and in
both directions, because a gate that also refused a legitimate 15:30 entry
would be a degradation, not a control.
"""
import datetime as dt

import pytest

from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import too_late_to_open
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

FLATTEN_MSG = "inside the session-end flatten window; no new positions"

# A full session (Thursday 2026-09-03, 16:00 close) and one of 2026's two
# 13:00 closes (the Friday after Thanksgiving), so the gate is proven to read
# the exchange calendar's close rather than a hard-coded 16:00.
FULL_DAY_INSIDE = dt.datetime(2026, 9, 3, 15, 45, tzinfo=ET)
FULL_DAY_OUTSIDE = dt.datetime(2026, 9, 3, 15, 30, tzinfo=ET)
EARLY_CLOSE_INSIDE = dt.datetime(2026, 11, 27, 12, 45, tzinfo=ET)
EARLY_CLOSE_OUTSIDE = dt.datetime(2026, 11, 27, 12, 30, tzinfo=ET)


def _engine_at(now, snapshot, calls):
    """A live (not dry-run) engine whose ladder is healthy at ``now``."""
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    for name in registry.sources:
        registry.get(name).record_success(
            now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(now, market_open=True)
    ladder.evaluate(now, market_open=True)

    def propose(snap, clusters, result):
        calls.append(now)
        q = quote(bid=1.39, ask=1.41, last=1.40)
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=now, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
        )]

    return Engine(
        ladder=ladder,
        portfolio=Portfolio(starting_cash=2000.0),
        broker=SimulatedBroker(clock=now),
        config=load_config(env={}),
        fetch_news=lambda _now: [],
        fetch_chain=lambda _now: snapshot,
        propose=propose,
        dry_run=False,
    )


@pytest.mark.parametrize("now", [FULL_DAY_INSIDE, EARLY_CLOSE_INSIDE],
                         ids=["full-day-15:45", "early-close-12:45"])
def test_an_entry_inside_the_flatten_window_was_tested_only_on_the_helper_never_on_a_tick(
        now, snapshot):
    assert too_late_to_open(now, _engine_at(now, snapshot, []).exit_rules), (
        "fixture error: this moment is meant to be inside the flatten window")
    calls: list = []
    eng = _engine_at(now, snapshot, calls)
    r = eng.tick(now)

    assert r.market_open
    assert FLATTEN_MSG in r.errors, r.errors
    assert not calls, "the proposer ran inside the flatten window"
    assert r.candidates == 0
    assert not r.orders, (
        "an entry was submitted inside the flatten window; the next tick "
        "sells it for SESSION_END and the desk pays a full spread round trip")
    assert not eng.portfolio.positions


@pytest.mark.parametrize("now", [FULL_DAY_OUTSIDE, EARLY_CLOSE_OUTSIDE],
                         ids=["full-day-15:30", "early-close-12:30"])
def test_the_flatten_gate_does_not_refuse_an_entry_before_the_window(now, snapshot):
    """Requirement zero: the same candidate, a few minutes earlier, is evaluated.

    On the full session it is bought. On 2026-11-27 it reaches the risk rules
    and R17 refuses it, correctly and for its own stated reason: the earnings
    calendar has no confirmed Tesla date that far ahead. That refusal is not
    this gate's, and asserting a fill there would be testing the calendar.
    """
    calls: list = []
    eng = _engine_at(now, snapshot, calls)
    assert not too_late_to_open(now, eng.exit_rules)
    r = eng.tick(now)

    assert FLATTEN_MSG not in r.errors, r.errors
    assert calls, "the proposer never ran outside the flatten window"
    assert r.candidates == 1 and r.decisions, r.errors
    if now == FULL_DAY_OUTSIDE:
        assert r.orders, [str(d) for d in r.decisions]
        assert eng.portfolio.positions
