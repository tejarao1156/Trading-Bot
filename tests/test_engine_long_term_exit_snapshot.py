"""TRADE-LEARNING-LOOP Phase 4 wiring fix (9 Nov 2026): the real exit-side inputs
``Engine._run_exits`` computes for a ``long_term`` lot are now kept for
``Application._build_long_term_candidate_context`` to read back the same cycle
(``Engine.long_term_exit_snapshot``).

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
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tbot.storage.long_term_log import LongTermLog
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
    assert eng.long_term_exit_snapshot() is None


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

    snapshot = eng.long_term_exit_snapshot()
    assert snapshot is not None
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
    assert eng.long_term_exit_snapshot() is None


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
    assert eng.long_term_exit_snapshot() is not None

    # Same lot, still held, same engine -- but now well after the close on the same
    # trading day. `market_open` is False, the ladder reads L0_HALTED, `_run_exits` never
    # runs this cycle, and its own internal reset never fires either.
    after_close = OPEN.replace(hour=21, minute=0)
    eng.tick(after_close)
    assert eng.long_term_exit_snapshot() is None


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
