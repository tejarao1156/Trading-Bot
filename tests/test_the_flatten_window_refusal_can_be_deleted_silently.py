"""OPEN-2026-09-27 survivor 26 (TI-4): the flatten-window entry refusal has
one guard and it lives above the risk rules, not inside them.

``Engine.tick`` refuses every new entry inside the session-end flatten window
with a single ``if too_late_to_open(now, self.exit_rules):`` (engine.py,
just above the propose call). The audit's own mutant -- replacing that line
with ``if False:`` -- survived a full batched suite run with zero failures:
``too_late_to_open`` is unit-tested against the clock in ``test_exits.py``,
but nothing at the time drove a live ``Engine.tick`` across the window and
checked what it actually submitted. No risk rule stands behind this gate: R1
through R18 (``src/tbot/risk/rules.py``) price and size a candidate, they do
not know what time it is, so a candidate offered inside the window is
approved and filled by the simulator exactly like one offered five minutes
earlier.

Deleting the gate is not cosmetic. Exits run before entries in the same
cycle (see the comment above the call site), so a position opened at 15:45
is closed by the very next tick for ``SESSION_END``: a full round trip of
bid-ask spread paid to hold a contract for under twenty minutes, and (per
``too_late_to_open``'s own docstring) a round trip that would enter the
learning book as a spurious 1-minute observation.

This file was written after confirming two things against the live checkout,
not assumed from the finding text: first, that ``tests/test_blind_w1_s06.py``
(committed 2026-09-23, already on this branch's history) closes the same
gap for the *same* underlying mutant -- so the production line is already
proven correct and this file adds an independent, differently-shaped guard
rather than a first one; second, that the guard still cannot be deleted
silently, checked by reinstating the exact mutant below.

Current code is correct. This is a missing-test finding, not a behaviour
change: nothing in ``src/`` is touched here.
"""
import datetime as dt

from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import too_late_to_open
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

FLATTEN_MSG = "inside the session-end flatten window"

# 2026-09-03 is a full Thursday session (16:00 ET close) on the snapshot
# fixture's own asof date, so the gate is exercised against the real
# exchange-calendar close rather than a value made up for the test.
INSIDE_WINDOW = dt.datetime(2026, 9, 3, 15, 47, tzinfo=ET)
OUTSIDE_WINDOW = dt.datetime(2026, 9, 3, 15, 25, tzinfo=ET)


def _healthy_ladder(now: dt.datetime) -> CapabilityLadder:
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    for name in registry.sources:
        registry.get(name).record_success(
            now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    # Two evaluations: the ladder needs a prior reading before "healthy" is
    # trusted, exactly as the live loop calls it once per cycle.
    ladder.evaluate(now, market_open=True)
    ladder.evaluate(now, market_open=True)
    return ladder


def _live_engine(now: dt.datetime, snapshot, calls: list) -> Engine:
    """A non-dry-run engine that will actually submit to the simulator.

    ``dry_run=False`` matters: the finding is that a live tick submits an
    order inside the window, not that a paper-only preview logs one.
    """

    def propose(snap, clusters, result):
        calls.append(now)
        q = quote(bid=1.39, ask=1.41, last=1.40)
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=now, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
        )]

    return Engine(
        ladder=_healthy_ladder(now),
        portfolio=Portfolio(starting_cash=2000.0),
        broker=SimulatedBroker(clock=now),
        config=load_config(env={}),
        fetch_news=lambda _now: [],
        fetch_chain=lambda _now: snapshot,
        propose=propose,
        dry_run=False,
    )


def test_the_flatten_window_refusal_can_be_deleted_silently(snapshot):
    """The named mistake: this guard can be cut with `if False:` and every
    other test in the suite stays green, because none of them ticks the
    engine inside the window. This one does.
    """
    assert too_late_to_open(INSIDE_WINDOW, _live_engine(
        INSIDE_WINDOW, snapshot, []).exit_rules), (
        "fixture error: 15:47 on a full session must be inside the window")

    calls: list = []
    eng = _live_engine(INSIDE_WINDOW, snapshot, calls)
    result = eng.tick(INSIDE_WINDOW)

    assert not calls, "the proposer ran inside the flatten window"
    assert not result.orders, (
        "an order was submitted inside the flatten window; the next tick "
        "sells it for SESSION_END and the desk pays a full spread round "
        "trip to hold a contract for under twenty minutes")
    assert any(FLATTEN_MSG in e for e in result.errors), result.errors
    assert not eng.portfolio.positions


def test_the_same_gate_does_not_refuse_a_legitimate_entry_before_the_window(
        snapshot):
    """Requirement zero, run in the same file as the regression above: a
    guard that can refuse a trade must be shown not to refuse one it should
    not. Twenty-two minutes earlier the identical candidate is bought.
    """
    assert not too_late_to_open(OUTSIDE_WINDOW, _live_engine(
        OUTSIDE_WINDOW, snapshot, []).exit_rules)

    calls: list = []
    eng = _live_engine(OUTSIDE_WINDOW, snapshot, calls)
    result = eng.tick(OUTSIDE_WINDOW)

    assert calls, "the proposer never ran outside the flatten window"
    assert not any(FLATTEN_MSG in e for e in result.errors), result.errors
    assert result.orders, [str(d) for d in result.decisions]
    assert eng.portfolio.positions
