"""The engine's manual-close short circuit (OPERATOR-MANUAL-CLOSE).

The operator asked for a "Sell" button on the dashboard; the dashboard stays read-only
(CLAUDE.md section 7), so the resolution is ``Engine.manual_close_requested``: a symbol in
that set skips the trail/give-back/chart-reading rungs and ``should_exit`` itself, and falls
straight into the SAME order-building code every other exit reason already uses -- never a
second, parallel way to sell.

These tests drive the real engine, with a real ``SimulatedBroker`` and a real ``Portfolio``,
on a position priced so that ordinary ``should_exit`` would hold it (no rule anywhere near
firing): the control case proves it would NOT have sold on its own, and the manual-close case
proves the request alone is what sold it, through the real order-submission path.
"""
from __future__ import annotations

import datetime as dt

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.risk import long_term_exits
from tbot.risk.exits import ExitDecision, ExitReason, ExitRules
from tbot.risk.order import Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

OPENED = dt.datetime(2026, 9, 14, 10, 0, tzinfo=ET)
NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)        # one hour held: nowhere near any clock
EXPIRY = dt.date(2026, 9, 18)

OCC = "TSLA260918C00370000"
SPOT = 353.0

# Entry $1.00, book $1.03 x $1.07: +5% on the mark, well inside every band (no target, no
# stop, no trail, no theta anywhere close) so `should_exit` alone holds this position --
# the control case below proves it.
ENTRY, BID, ASK, THETA = 1.00, 1.03, 1.07, -0.01
MARK = round((BID + ASK) / 2, 4)


def _registry(at: dt.datetime) -> SourceRegistry:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    return r


def _ladder(at: dt.datetime) -> CapabilityLadder:
    lad = CapabilityLadder(_registry(at))
    lad.evaluate(at, market_open=True)
    return lad


def _held() -> Portfolio:
    pf = Portfolio(starting_cash=500.0)
    pf.apply_fill(
        Fill(occ_symbol=OCC, quantity=1, price=ENTRY, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04),
        fill_key=f"entry:{OCC}")
    return pf


def _quote():
    return quote(occ_symbol=OCC, expiry=EXPIRY, right="C", strike=370.0,
                bid=BID, ask=ASK, last=MARK, theta=THETA, delta=0.30)


def _snap(at: dt.datetime) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at,
                         spot=SPOT, quotes=[_quote()])


def _engine(pf: Portfolio, **kw) -> Engine:
    defaults = dict(
        ladder=_ladder(NOW), portfolio=pf,
        broker=SimulatedBroker(clock=NOW), config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: None,
        propose=lambda *_: [], dry_run=False, exit_rules=ExitRules(),
    )
    defaults.update(kw)
    return Engine(**defaults)


def _spy_submit(eng: Engine) -> list:
    """Wrap ``eng.broker.submit`` so the test can inspect the real ``OrderIntent`` built,
    without a second, divergent submission path: every call still reaches the real broker."""
    captured: list = []
    real_submit = eng.broker.submit

    def spy(intent, key):
        captured.append(intent)
        return real_submit(intent, key)

    eng.broker.submit = spy
    return captured


# -------------------------------------------- control: should_exit alone holds this position
def test_the_control_position_is_held_by_should_exit_alone():
    """Fixture check: with no manual-close request, this position is NOT sold.

    If this ever fails, the test below (manual close sells it) would be meaningless -- it
    could be should_exit firing on its own, not the short circuit.
    """
    pf = _held()
    eng = _engine(pf)
    assert eng.manual_close_requested == frozenset()
    lines = eng._run_exits(NOW, marks={OCC: MARK}, snapshot=_snap(NOW))
    assert lines == [], f"the control position should not have been closed: {lines}"
    assert [p.occ_symbol for p in pf.open_positions] == [OCC]
    reason, _detail = eng.last_exit_look[OCC]
    assert reason == str(ExitReason.HOLD), reason


# ------------------------------------------------- the manual close, through the real engine
def test_a_manual_close_request_sells_a_position_should_exit_would_have_held():
    pf = _held()
    eng = _engine(pf)
    eng.manual_close_requested = frozenset({OCC})
    captured = _spy_submit(eng)

    lines = eng._run_exits(NOW, marks={OCC: MARK}, snapshot=_snap(NOW))

    assert lines != [], f"the manual close should have closed the position: {lines}"
    assert [p.occ_symbol for p in pf.open_positions] == [], (
        "the position should be fully closed")
    reason, detail = eng.last_exit_look[OCC]
    assert reason == str(ExitReason.OPERATOR_MANUAL), (reason, detail)
    assert "operator requested a manual close" in detail

    # The real order this cycle actually submitted -- never a second, parallel path.
    assert len(captured) == 1, captured
    intent = captured[0]
    assert len(intent.legs) == 1
    assert intent.legs[0].side is Side.SELL
    assert intent.legs[0].quote.occ_symbol == OCC
    assert intent.quantity == 1
    assert intent.meta["reason"] == str(ExitReason.OPERATOR_MANUAL)
    assert intent.meta["exit"] is True
    # The exit limit is built by the SAME `exit_limit` call every other exit reason uses: it
    # prices off the printed bid, never an invented number, and sits at or under it.
    assert intent.limit_price is not None and intent.limit_price <= BID + 1e-9


def test_a_manual_close_short_circuits_before_should_exit_runs():
    """``should_exit`` itself must not even be called for a manually-closed lot: the short
    circuit replaces the whole decision, not just its outcome."""
    import tbot.engine as engine_mod

    pf = _held()
    eng = _engine(pf)
    eng.manual_close_requested = frozenset({OCC})

    def _boom(**_kw):
        raise AssertionError("should_exit was called for a manually-closed lot")

    original = engine_mod.should_exit
    engine_mod.should_exit = _boom
    try:
        lines = eng._run_exits(NOW, marks={OCC: MARK}, snapshot=_snap(NOW))
    finally:
        engine_mod.should_exit = original
    assert lines != []
    reason, _detail = eng.last_exit_look[OCC]
    assert reason == str(ExitReason.OPERATOR_MANUAL)


def test_a_manual_close_request_for_a_different_symbol_leaves_this_one_held():
    """``manual_close_requested`` is read per-position, by OCC symbol: a request naming a
    DIFFERENT contract must not touch this one."""
    pf = _held()
    eng = _engine(pf)
    eng.manual_close_requested = frozenset({"TSLA260918C00999999"})
    lines = eng._run_exits(NOW, marks={OCC: MARK}, snapshot=_snap(NOW))
    assert lines == []
    assert [p.occ_symbol for p in pf.open_positions] == [OCC]


# ------------------------------------ the long_term dispatch branch (LONG-TERM, 27 Oct 2026)
#
# `_run_exits` routes a lot the long-term strategy opened to `tbot.paper_trading.risk.long_term_exits.decide`
# instead of `should_exit` (`Engine._is_long_term_lot`, read from the `long_term_lot` hook). A
# manual-close request must pre-empt BOTH arms of that dispatch, not just the `should_exit` one
# -- the mistake this exact section guards against: placing the short circuit only before the
# OLD call site would silently let a long_term lot fall through to its own exit logic instead.
def test_the_control_a_long_term_lot_really_is_routed_to_long_term_exits_without_a_request():
    """Fixture check: with the `long_term_lot` hook wired and NO manual-close request, this
    lot is managed by `long_term_exits.decide`, not `should_exit`. If this ever fails, the next
    test (manual close pre-empts it) would be meaningless -- there would be nothing to pre-empt."""
    pf = _held()
    eng = _engine(pf, long_term_lot=lambda pos: pos.occ_symbol == OCC)
    sentinel = ExitDecision(ExitReason.HOLD, "sentinel from the long-term exit function")

    def _fake_decide(**_kw):
        return sentinel

    original = long_term_exits.decide
    long_term_exits.decide = _fake_decide
    try:
        eng._run_exits(NOW, marks={OCC: MARK}, snapshot=_snap(NOW))
    finally:
        long_term_exits.decide = original
    reason, detail = eng.last_exit_look[OCC]
    # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the exit look now carries the floor's own sentence after ` | `; the decision's
    # text, which is what this test routes on, is the head before it.
    assert reason == str(ExitReason.HOLD) and detail.split(" | ")[0] == sentinel.detail, (
        "the long_term_lot hook did not route this lot to long_term_exits.decide")


def test_a_manual_close_request_short_circuits_a_long_term_lot_too():
    """The bug the merge introduced a risk of: placing the short circuit before only the OLD
    `should_exit` call site would leave a manual-close request against a long_term lot falling
    through to `long_term_exits.decide` instead of being intercepted. This proves it is not --
    `long_term_exits.decide` is never even called, exactly like `should_exit` above, and the
    position is sold with reason OPERATOR_MANUAL through the real order-submission path."""
    pf = _held()
    eng = _engine(pf, long_term_lot=lambda pos: pos.occ_symbol == OCC)
    eng.manual_close_requested = frozenset({OCC})
    captured = _spy_submit(eng)

    def _boom(**_kw):
        raise AssertionError("long_term_exits.decide was called for a manually-closed lot")

    original = long_term_exits.decide
    long_term_exits.decide = _boom
    try:
        lines = eng._run_exits(NOW, marks={OCC: MARK}, snapshot=_snap(NOW))
    finally:
        long_term_exits.decide = original

    assert lines != [], f"the manual close should have closed the long_term lot: {lines}"
    assert [p.occ_symbol for p in pf.open_positions] == []
    reason, detail = eng.last_exit_look[OCC]
    assert reason == str(ExitReason.OPERATOR_MANUAL), (reason, detail)
    assert len(captured) == 1
    intent = captured[0]
    assert intent.legs[0].side is Side.SELL
    assert intent.meta["reason"] == str(ExitReason.OPERATOR_MANUAL)
