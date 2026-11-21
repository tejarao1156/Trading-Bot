"""TRADE-LEARNING-LOOP Phase 4 wiring fix (9 Nov 2026): the real exit-side inputs
``Engine._run_exits`` computes for a ``long_term`` lot are now kept for
``Application._build_long_term_candidate_context`` to read back the same cycle
(``Engine.long_term_exit_snapshots``, one per open lot since PAPER-5, 21 Nov 2026).

Before this build these were local variables inside ``_run_exits``'s own per-position
loop, read by nothing outside it -- confirmed in ``tbot.learning.parameter_candidates``'s
own module comment ("Unlike opening_drive's and macd_rsi's own handlers... this handler is
a documented no-op"). This file proves the snapshot itself: populated correctly for the one
``long_term`` lot a cycle processes, re-established (reset to ``None``) on a cycle with none,
and never populated for a lot another strategy opened.

Reuses ``tests/test_long_term_exit_isolation.py``'s own ``engine_for`` fixture shape exactly.

Also covers ``Engine.long_term_giveback_shadow`` (LONG-TERM-GIVEBACK-SHADOW, 10 Nov 2026),
the sibling snapshot carrying the real give-back reading `_giveback_reading` already
computes for a ``long_term`` lot every cycle and `long_term_exits.decide` never reads --
reusing this exact fixture, since it is reset and populated at the identical two points.
"""
import datetime as dt

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
CFG = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0, "long_term_enabled": True}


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


def _falling_chart() -> BarSeries:
    """Flat at 350 from 10:30 through 10:57, then a new 10-bar low at 10:58 and 10:59 -- a
    CALL's adverse edge, mirroring ``tests/test_profit_turn_trend.py``'s own
    ``_falling_chart``, anchored to this file's own ``OPEN`` (11:00 ET)."""
    start = OPEN - dt.timedelta(minutes=30)                                  # 10:30
    closes = {start + dt.timedelta(minutes=i): 350.0 for i in range(28)}     # 10:30 .. 10:57
    closes[start + dt.timedelta(minutes=28)] = 349.0                          # 10:58
    closes[start + dt.timedelta(minutes=29)] = 348.5                          # 10:59
    rows = [Bar(ts=ts, open=c, high=c, low=c, close=c, volume=1000.0)
            for ts, c in sorted(closes.items())]
    return BarSeries("TSLA", "1m", rows)


def engine_for(pf: Portfolio, snap: ChainSnapshot, *, now: dt.datetime = OPEN,
              long_term_lot=None, **kw) -> Engine:
    defaults = dict(
        ladder=ladder_at(now), portfolio=pf, broker=SimulatedBroker(clock=now), config=CFG,
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
        propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False,
        long_term_lot=long_term_lot,
    )
    defaults.update(kw)
    return Engine(**defaults)


def test_no_long_term_lot_held_reads_as_none():
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    eng = engine_for(pf, snap, marks=lambda: {})
    eng.tick(OPEN)
    assert eng.long_term_exit_snapshots() == {}


def test_a_held_long_term_lot_populates_the_snapshot_this_cycle():
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, occ, 9.00, opened)

    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snap, marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    eng.tick(OPEN)

    snapshots = eng.long_term_exit_snapshots()          # PAPER-5: one per open lot, by contract
    assert set(snapshots) == {occ}
    snapshot = snapshots[occ]
    assert snapshot["occ_symbol"] == occ
    assert snapshot["entry_price"] == 9.00
    assert snapshot["quantity"] == 1
    assert snapshot["mark"] == 10.05
    assert snapshot["opened_at"] == opened
    assert snapshot["expiry"] == dt.date(2026, 10, 30)
    assert snapshot["printed_bid"] == 10.00
    assert snapshot["real_exit_reason"] is not None


def test_a_lot_another_strategy_opened_never_populates_the_long_term_snapshot():
    """`long_term_lot` is `None` (no hook) -- the exact default every existing test and
    every hand-built `Engine` already uses -- so the position is managed by the ordinary
    `should_exit` path, never the long_term branch, and the snapshot stays `None`."""
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(minutes=30)
    bought(pf, occ, 9.00, opened)

    eng = engine_for(pf, snap, marks=lambda: {occ: 10.05})
    eng.tick(OPEN)
    assert eng.long_term_exit_snapshots() == {}


def test_the_snapshot_does_not_survive_a_cycle_where_run_exits_is_skipped():
    """INTEGRATION-AUDIT-9NOV (found 9 Nov 2026): the real failure mode, confirmed live --
    a 21:00 ET tick served the SAME snapshot object a market-hours cycle had built.
    `_run_exits` runs only `if acting.may_close`, and `may_close` is False at
    `Level.L0_HALTED` -- which the ladder returns outright on a closed market
    (`health.py`: ``return Level.L0_HALTED, "market closed"``). So a cycle ticked after the
    close, with the SAME lot still held, never calls `_run_exits` at all that cycle --
    its own internal reset never runs either -- and must still read back `None`, not the
    snapshot a market-hours cycle built.

    Deliberately ONE `Engine` across both ticks: the first version of this test built a
    fresh `Engine` for its second tick, which reads back `None` from
    `_long_term_exit_snapshot`'s own dataclass default whether or not the reset-every-cycle
    fix exists -- it could not exercise staleness across cycles on the SAME engine at all.
    A second, later version used two ticks on one engine but kept `market_open=True` for
    both (via `ladder_at`'s own hardcoded warmup), so `_run_exits` ran on both ticks anyway
    and never exercised the skip. THIS version's second tick is genuinely outside the
    session, so `_run_exits` is genuinely skipped -- confirmed by mutation: reverting the
    tick()-level reset makes this one fail, where the two earlier versions did not."""
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, occ, 9.00, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snapshot_of(q), marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    eng.tick(OPEN)
    assert eng.long_term_exit_snapshots() != {}

    # Same lot, still held, same engine -- but now well after the close on the same
    # trading day. `market_open` is False, the ladder reads L0_HALTED, `_run_exits` never
    # runs this cycle, and its own internal reset never fires either.
    after_close = OPEN.replace(hour=21, minute=0)
    eng.tick(after_close)
    assert eng.long_term_exit_snapshots() == {}


# -------------------------------------------------------- long_term_giveback_shadow
def test_no_long_term_lot_held_reads_as_none_for_the_giveback_shadow_too():
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    eng = engine_for(pf, snap, marks=lambda: {})
    eng.tick(OPEN)
    assert eng.long_term_giveback_shadow() is None


def test_a_held_long_term_lot_populates_the_giveback_shadow_this_cycle():
    """The real give-back reading `_giveback_reading` already computes for this lot --
    `long_term_exits.decide` never reads it; this is the capture `Application` persists as
    shadow evidence."""
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, occ, 9.00, opened)

    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snap, marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                     exit_rules=ExitRules(giveback_enabled=True, giveback_gate_dollars=5.0,
                                          giveback_fraction=0.25),
                     process_started_at=opened)
    eng.tick(OPEN)

    shadow = eng.long_term_giveback_shadow()
    assert shadow is not None
    assert shadow["occ_symbol"] == occ
    assert shadow["opened_at"] == opened
    assert shadow["price_paid"] == 9.00
    assert shadow["quantity"] == 1
    reading = shadow["reading"]
    assert reading.peak_bid == 10.00
    assert reading.armed, "a $100/contract gain is well past the $5 gate"
    assert reading.fired is False, "the peak and the current bid are the same reading"


def test_a_lot_another_strategy_opened_never_populates_the_giveback_shadow():
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(minutes=30)
    bought(pf, occ, 9.00, opened)

    eng = engine_for(pf, snap, marks=lambda: {occ: 10.05})
    eng.tick(OPEN)
    assert eng.long_term_giveback_shadow() is None


def test_the_giveback_shadow_does_not_survive_a_cycle_where_run_exits_is_skipped():
    """Mirrors ``test_the_snapshot_does_not_survive_a_cycle_where_run_exits_is_skipped``
    exactly, for the sibling snapshot: both are reset at the same two points."""
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, occ, 9.00, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snapshot_of(q), marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                     exit_rules=ExitRules(giveback_enabled=True, giveback_gate_dollars=5.0,
                                          giveback_fraction=0.25),
                     process_started_at=opened)
    eng.tick(OPEN)
    assert eng.long_term_giveback_shadow() is not None

    after_close = OPEN.replace(hour=21, minute=0)
    eng.tick(after_close)
    assert eng.long_term_giveback_shadow() is None


# -------------------------------------------------------- long_term_trend_shadow
def test_no_long_term_lot_held_reads_as_none_for_the_trend_shadow_too():
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    eng = engine_for(pf, snap, marks=lambda: {})
    eng.tick(OPEN)
    assert eng.long_term_trend_shadow() is None


def test_a_held_long_term_lot_populates_the_trend_shadow_this_cycle():
    """Loss side, deliberately -- the motivating case: a lot down against its cost, with the
    chart-reading exit able to see the reversal attempt the flat -20% stop cannot."""
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, occ, 12.00, opened)                     # paid more than the current bid

    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snap, marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                     exit_rules=ExitRules(trend_mode="shadow"),
                     fetch_bars=lambda _now: _falling_chart())
    eng.tick(OPEN)

    shadow = eng.long_term_trend_shadow()
    assert shadow is not None
    assert shadow["occ_symbol"] == occ
    assert shadow["opened_at"] == opened
    assert shadow["price_paid"] == 12.00
    assert shadow["quantity"] == 1
    assert shadow["sellable"] == 10.00
    verdict = shadow["verdict"]
    assert verdict.fired is True, "the falling chart is a real adverse edge for this call"


def test_a_lot_another_strategy_opened_never_populates_the_trend_shadow():
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(minutes=30)
    bought(pf, occ, 9.00, opened)

    eng = engine_for(pf, snap, marks=lambda: {occ: 10.05},
                     exit_rules=ExitRules(trend_mode="shadow"),
                     fetch_bars=lambda _now: _falling_chart())
    eng.tick(OPEN)
    assert eng.long_term_trend_shadow() is None


def test_the_trend_shadow_does_not_survive_a_cycle_where_run_exits_is_skipped():
    """Mirrors ``test_the_giveback_shadow_does_not_survive_a_cycle_where_run_exits_is_skipped``
    exactly, for the sibling snapshot: both are reset at the same two points."""
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, occ, 12.00, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snapshot_of(q), marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                     exit_rules=ExitRules(trend_mode="shadow"),
                     fetch_bars=lambda _now: _falling_chart())
    eng.tick(OPEN)
    assert eng.long_term_trend_shadow() is not None

    after_close = OPEN.replace(hour=21, minute=0)
    eng.tick(after_close)
    assert eng.long_term_trend_shadow() is None


def test_a_lot_opened_before_process_started_at_still_produces_a_real_trend_verdict():
    """The giveback shadow's own restart-eligibility check (``ArmState``, keyed on
    ``process_started_at``) has no counterpart here -- ``donchian_trend_verdict`` needs only
    bar history since ``opened_at``, never a running high-water mark this process itself must
    have observed first. ``process_started_at`` is set to THIS tick -- the worst case for the
    give-back shadow's own check -- and the trend shadow still produces a real verdict,
    confirming the advantage :mod:`tbot.paper_trading.learning.long_term_trend_shadow`'s own module
    docstring states, rather than assuming it."""
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, occ, 12.00, opened)

    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snap, marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                     exit_rules=ExitRules(trend_mode="shadow"),
                     fetch_bars=lambda _now: _falling_chart(),
                     process_started_at=OPEN)
    eng.tick(OPEN)

    shadow = eng.long_term_trend_shadow()
    assert shadow is not None, (
        "a restart must not blind the trend shadow the way it blinds the giveback shadow")
    assert shadow["verdict"].fired is True
