"""REST3-2: the learning arms `calibrate` built go unfed by the live writer.

Four things were true on HEAD before this fix, all traced from
`Application._learn` -- the only production caller of `LearningLoop.record`,
`settle` and `recalibrate` in `src/` or `scripts/` -- rather than assumed from
the modules' own unit tests:

* `record` was never given the repricer's own theoretical price
  (`meta["repriced"]`, already computed at proposal time to build the entry's
  limit, and discarded at `_learn`). `LearningLoop._fill_errors` -- the write
  side of `Calibration.model_error_abs` -- had nothing to measure, so it sat
  at its $0.20 default forever (learning-core#12). This is the WRITE half of
  compute-price#9; the READ half -- wiring a measured `model_error_abs` back
  into live repricing at the proposer call sites in `app.py`,
  `shadow_learning.compute.signal_desk` and `shadow_learning.research.lab` -- is a separate, larger change to
  files this fix group does not own, and these tests do not claim it is done.
* `settle` was never given the cycle's capability level, so
  `Reflection.impaired` could only ever see the level a decision was ENTERED
  at -- and entries are gated to L4/L3, so it was always False. A trade
  opened clean and left running through an outage that froze its exit was
  taught as an ordinary market loss (learning-core#6).
* `settle` was never given a live IV reading, so `iv_out` was always `None`
  and the vega leg of every attribution was permanently unmeasured -- IV
  crush could never be named as a cause (learning-core#13).
* `_learn` recorded `sources=tuple(sorted(factors))`, where `factors` is
  confidence-scoring weight NAMES (`chart`, `flow`, `news`, `opening_drive`,
  `signal_desk`, ...), never a real outlet. None of those names is ever a key
  of `tbot.data.news.SOURCE_RELIABILITY`, so every reflection's "source" was
  refused by `calibrate`'s own guard against an unknown name and source
  reliability could never be learned from any trade (learning-core#10).

Two more items from the same audit are NOT touched here and are not claimed
fixed:

* learning-core#11 (event-class direction is structurally dead) needs a real
  directional prior per event class -- a domain judgement call, not a wiring
  gap -- and is left as an explicit hand-off at the `recalibrate` call site in
  `app.py`, not a silent gap in this file.
* compute-price#9's READ side (see above).

Each fix below is proven two ways: the arm moves when it is fed real data,
and -- requirement zero, nothing may degrade the app -- it still behaves
exactly as before, refusing to move or to over-refuse a legitimate trade,
when the data it needs was never supplied. Most of these drive the real
`Application._learn`, `LearningLoop` and `ReflectionLog` and read back what
was actually stored or the lesson that was actually written; nothing here
recomputes an expectation from the source under test.
"""

from __future__ import annotations

import datetime as dt

import pytest

import tbot.app as app_mod
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.engine import CycleResult
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, PendingDecision, Reflection, ReflectionLog
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio

OCC = "TSLA261016C00400000"
NOW = dt.datetime(2026, 9, 23, 14, 30, tzinfo=dt.UTC)


# --------------------------------------------------------------------- setup

def _quote(**over) -> OptionQuote:
    base = dict(occ_symbol=OCC, root="TSLA", expiry=dt.date(2026, 10, 16),
               right="C", strike=400.0, bid=3.40, ask=3.50, bid_size=50,
               ask_size=50, last=3.45, volume=9000, open_interest=2000,
               iv=0.45, delta=0.30, gamma=0.01, theta=-0.4, vega=0.2)
    base.update(over)
    return OptionQuote(**base)


def _order(key: str, fill: Fill, meta: dict) -> PlacedOrder:
    intent = OrderIntent(legs=[Leg(quote=_quote(), side=Side.BUY)],
                         quantity=int(abs(fill.quantity)),
                         limit_price=fill.price, meta=meta)
    return PlacedOrder(order_id=f"o-{key}", idempotency_key=key,
                       status=OrderStatus.FILLED, intent=intent,
                       submitted_at=fill.filled_at, fills=[fill])


def _fill(quantity: int = 1, *, price: float = 3.50, spread: float | None = 0.10,
          at: dt.datetime = NOW,
          repriced_estimate: float | None = None) -> Fill:
    return Fill(occ_symbol=OCC, quantity=quantity, price=price, fees=0.04,
               filled_at=at, spread_at_fill=spread, venue="webull",
               repriced_estimate=repriced_estimate)


class _Engine:
    """Only what `_learn` reads: the portfolio, a snapshot, the marks."""

    def __init__(self, portfolio: Portfolio, *, marks: dict | None = None,
                last_snapshot=None) -> None:
        self.portfolio = portfolio
        self._marks = dict(marks or {})
        self.last_snapshot = last_snapshot

    def marks(self) -> dict[str, float]:
        return dict(self._marks)


def _app(portfolio: Portfolio, **engine_kwargs) -> tuple[app_mod.Application, LearningLoop]:
    app = app_mod.Application.__new__(app_mod.Application)
    loop = LearningLoop()          # path=None: `save` writes nothing
    app.learning = loop
    app.engine = _Engine(portfolio, **engine_kwargs)
    app.dashboard = None
    app.conn = None
    # A dataclass field `__new__` skips: the late fills venue discovery
    # booked, which `_learn` drains every cycle. None here -- this cycle's
    # are its own.
    app.discovered_entries = []
    return app, loop


def _dummy_reflection(decision_id: str) -> Reflection:
    """A minimal resolved reflection, only to satisfy `recalibrate`'s own
    "is there anything to grade at all" gate. `_fill_errors` reads
    `LearningLoop._entry` directly, not `reflections.resolved`, so this row's
    own content is irrelevant to what these tests check."""
    return Reflection(
        decision_id=decision_id, resolved_at=NOW, direction="up",
        event_class="earnings", sources=(),
        outcome=Outcome(realised_pnl=10.0, friction=1.0, fees=0.1,
                        holding_s=600.0, benchmark_move=0.01),
        lesson="x", venue="webull", provisional=False, impaired=False,
        carried_by="news",
    )


# ======================================================================
# learning-core#12 / compute-price#9 (write side): the repricer's own
# estimate reaches `_fill_errors`.
# ======================================================================

def test_learn_passes_the_repriced_model_price_to_the_loop():
    """`Fill.repriced_estimate` is already stamped by every broker from
    `intent.meta.get("repriced", {})`, at the fill, and thrown away at
    `_learn`. Without it `_fill_errors` has nothing to measure no matter how
    correct its own arithmetic is."""
    portfolio = Portfolio(starting_cash=10_000.0)
    fill = _fill(price=3.55, repriced_estimate=3.40)
    portfolio.apply_fill(fill, fill_key="d-1")
    order = _order("d-1", fill, meta={"confidence": 0.6,
                                      "event_class": "earnings"})
    app, loop = _app(portfolio)
    result = CycleResult(at=fill.filled_at, level=Level.L4_FULL,
                         market_open=True, orders=[order])
    app._learn(fill.filled_at, result)
    assert loop._entry["d-1"]["model_price"] == pytest.approx(3.40)


def test_learn_records_no_model_price_when_the_fill_never_carried_one():
    """Requirement zero: a fill nobody repriced -- `repriced_estimate` is
    `None` by default, on every historical fill and every construction that
    predates the column -- must not be read as a perfect model rather than
    an unmeasured one."""
    portfolio = Portfolio(starting_cash=10_000.0)
    fill = _fill(price=3.55)
    portfolio.apply_fill(fill, fill_key="d-1")
    order = _order("d-1", fill, meta={"confidence": 0.6})
    app, loop = _app(portfolio)
    result = CycleResult(at=fill.filled_at, level=Level.L4_FULL,
                         market_open=True, orders=[order])
    app._learn(fill.filled_at, result)
    assert loop._entry["d-1"]["model_price"] is None


def test_fill_errors_is_empty_until_a_model_price_is_recorded():
    """Requirement zero: an entry recorded before this fix, or recorded
    without a repriced estimate available, must not be read as a zero
    error."""
    loop = LearningLoop()
    loop._entry["d-1"] = {"price": 3.55}
    assert loop._fill_errors() == []


def test_fill_errors_pairs_the_fill_price_against_the_repriced_estimate():
    loop = LearningLoop()
    loop._entry["d-1"] = {"price": 3.55, "model_price": 3.40}
    loop._entry["d-2"] = {"price": 1.00, "model_price": 1.20}
    assert sorted(loop._fill_errors()) == [
        pytest.approx(-0.20), pytest.approx(0.15)]


def test_recalibrate_learns_the_repricer_error_once_the_sample_is_met():
    loop = LearningLoop()
    loop.reflections.resolved.append(_dummy_reflection("seed"))
    for i in range(30):
        loop._entry[f"fill-{i}"] = {
            "price": 1.00, "model_price": 0.70, "confidence": 0.5}
    cal = loop.recalibrate(NOW, band_floors={}, source_weights={},
                           class_direction={})
    assert cal is not None
    assert cal.model_error_abs == pytest.approx(0.30)


def test_recalibrate_leaves_model_error_abs_unset_below_the_sample_floor():
    """Requirement zero: 29 fills must not move a threshold thirty exists to
    protect."""
    loop = LearningLoop()
    loop.reflections.resolved.append(_dummy_reflection("seed"))
    for i in range(29):
        loop._entry[f"fill-{i}"] = {
            "price": 1.00, "model_price": 0.70, "confidence": 0.5}
    cal = loop.recalibrate(NOW, band_floors={}, source_weights={},
                           class_direction={})
    assert cal is not None
    assert cal.model_error_abs is None


# ======================================================================
# learning-core#6: impairment during the HOLD, not only at entry.
# ======================================================================

def test_impairment_during_the_hold_survives_a_recovery_before_settle():
    """The entry-level gate alone is always False in production -- entries
    are only allowed at L4/L3. This is what actually catches a mid-hold
    outage."""
    loop = LearningLoop(horizon_min=60)
    made_at = NOW
    loop.record(decision_id="d-1", now=made_at, occ_symbol=OCC,
               direction="up", confidence=0.6, event_class="earnings",
               sources=(), level="L4", entry_price=3.50, spot=400.0,
               quantity=1)
    # Mid-hold: the system degrades. Nothing resolves yet.
    loop.settle(made_at + dt.timedelta(minutes=20), marks={}, spot=400.0,
               portfolio=None, level="L2")
    # Recovers, and the window elapses.
    lessons = loop.settle(made_at + dt.timedelta(minutes=61),
                          marks={OCC: 3.60}, spot=401.0, portfolio=None,
                          level="L4")
    assert len(lessons) == 1
    assert lessons[0].impaired is True
    assert lessons[0].usable_for_learning is False


def test_a_healthy_hold_throughout_is_not_marked_impaired():
    """Requirement zero: the new guard must not refuse a legitimate trade
    that was never once watched degraded."""
    loop = LearningLoop(horizon_min=60)
    made_at = NOW
    loop.record(decision_id="d-1", now=made_at, occ_symbol=OCC,
               direction="up", confidence=0.6, event_class="earnings",
               sources=(), level="L4", entry_price=3.50, spot=400.0,
               quantity=1)
    loop.settle(made_at + dt.timedelta(minutes=20), marks={}, spot=400.0,
               portfolio=None, level="L4")
    lessons = loop.settle(made_at + dt.timedelta(minutes=61),
                          marks={OCC: 3.60}, spot=401.0, portfolio=None,
                          level="L3")
    assert len(lessons) == 1
    assert lessons[0].impaired is False
    assert lessons[0].usable_for_learning is True


def test_resolve_still_honours_the_entry_level_gate_when_impaired_is_not_given():
    """Backward compatibility: a caller that never watches the hold (the
    default) still gets the original entry-level verdict."""
    log = ReflectionLog()
    log.store(PendingDecision(
        decision_id="d", made_at=NOW, direction="up", confidence=0.5,
        event_class="x", sources=(), occ_symbol=OCC,
        capability_level="L2", resolve_after=NOW))
    r = log.resolve("d", Outcome(realised_pnl=1.0, friction=0.1, fees=0.01,
                                 holding_s=60.0), NOW)
    assert r.impaired is True


def test_resolve_impaired_override_ors_with_a_bad_entry_level_not_replaces_it():
    """A caller passing `impaired=False` must not launder an entry that was
    itself opened degraded -- the override only ever ADDS a reason, never
    removes the entry-level one."""
    log = ReflectionLog()
    log.store(PendingDecision(
        decision_id="d", made_at=NOW, direction="up", confidence=0.5,
        event_class="x", sources=(), occ_symbol=OCC,
        capability_level="L2", resolve_after=NOW))
    r = log.resolve("d", Outcome(realised_pnl=1.0, friction=0.1, fees=0.01,
                                 holding_s=60.0), NOW, impaired=False)
    assert r.impaired is True


def test_resolve_impaired_override_can_flag_a_healthy_entry():
    log = ReflectionLog()
    log.store(PendingDecision(
        decision_id="d", made_at=NOW, direction="up", confidence=0.5,
        event_class="x", sources=(), occ_symbol=OCC,
        capability_level="L4", resolve_after=NOW))
    r = log.resolve("d", Outcome(realised_pnl=1.0, friction=0.1, fees=0.01,
                                 holding_s=60.0), NOW, impaired=True)
    assert r.impaired is True


# ======================================================================
# learning-core#13: `iv_out` read from a real market, not left `None`.
# ======================================================================

def test_iv_out_is_read_from_a_live_iv_mark_not_left_permanently_none():
    loop = LearningLoop(horizon_min=60)
    made_at = NOW
    loop.record(decision_id="d-1", now=made_at, occ_symbol=OCC,
               direction="up", confidence=0.6, event_class="earnings",
               sources=(), level="L4", entry_price=3.50, spot=400.0,
               quantity=1,
               greeks={"delta": 0.30, "theta": -0.01, "iv": 0.60,
                       "vega": 0.05})
    lessons = loop.settle(made_at + dt.timedelta(minutes=61),
                          marks={OCC: 3.50}, spot=400.0, portfolio=None,
                          level="L4", iv_marks={OCC: 0.50})
    assert len(lessons) == 1
    assert "volatility collapsed" in lessons[0].lesson
    assert "was not measured at both ends" not in lessons[0].lesson


def test_iv_out_stays_none_and_unmeasured_without_an_iv_mark():
    """Requirement zero: no invented value when none was ever seen -- the
    old, permanent gap stays exactly as honest as before."""
    loop = LearningLoop(horizon_min=60)
    made_at = NOW
    loop.record(decision_id="d-1", now=made_at, occ_symbol=OCC,
               direction="up", confidence=0.6, event_class="earnings",
               sources=(), level="L4", entry_price=3.50, spot=400.0,
               quantity=1,
               greeks={"delta": 0.30, "theta": -0.01, "iv": 0.60,
                       "vega": 0.05})
    lessons = loop.settle(made_at + dt.timedelta(minutes=61),
                          marks={OCC: 3.50}, spot=400.0, portfolio=None,
                          level="L4")
    assert len(lessons) == 1
    assert "was not measured at both ends" in lessons[0].lesson


def test_iv_at_refuses_a_reading_too_far_from_the_moment_asked():
    loop = LearningLoop()
    loop._iv_trail[OCC] = [(NOW, 0.50)]
    close_to = NOW + dt.timedelta(seconds=200)
    far_from = NOW + dt.timedelta(seconds=400)
    assert loop._iv_at(OCC, close_to) == pytest.approx(0.50)
    assert loop._iv_at(OCC, far_from) is None


def test_remember_iv_prunes_a_symbol_nothing_is_pending_on():
    """CLAUDE.md: no leak. A trail for a contract nothing is waiting on is
    dropped rather than kept for the life of the process."""
    loop = LearningLoop(horizon_min=60)
    loop.record(decision_id="d-1", now=NOW, occ_symbol=OCC, direction="up",
               confidence=0.5, event_class="x", sources=(), level="L4",
               entry_price=1.0, spot=400.0, quantity=1)
    loop._iv_trail["TSLA-OTHER"] = [(NOW, 0.99)]
    loop._remember_iv(NOW, {"TSLA-OTHER": 0.99, OCC: 0.50})
    assert "TSLA-OTHER" not in loop._iv_trail
    assert loop._iv_trail[OCC][-1] == (NOW, 0.50)


def test_iv_out_is_frozen_at_the_close_not_measured_to_a_later_cycle():
    """Same discipline as `spot_out`: measuring the exit IV to whenever
    `settle` next happens to run, rather than to the actual close, blames a
    vega figure on IV that moved AFTER the position was already flat."""
    loop = LearningLoop(horizon_min=60)
    portfolio = Portfolio(starting_cash=10_000.0)
    made_at = NOW
    loop.record(decision_id="d-1", now=made_at, occ_symbol=OCC,
               direction="up", confidence=0.6, event_class="earnings",
               sources=(), level="L4", entry_price=3.50, spot=400.0,
               quantity=1, portfolio=portfolio,
               greeks={"delta": 0.30, "theta": -0.01, "iv": 0.60,
                       "vega": 0.05})
    buy = Fill(occ_symbol=OCC, quantity=1, price=3.50, fees=0.02,
              filled_at=made_at)
    portfolio.apply_fill(buy, fill_key="d-1")
    close_at = made_at + dt.timedelta(minutes=5)
    sell = Fill(occ_symbol=OCC, quantity=-1, price=3.60, fees=0.02,
               filled_at=close_at)
    portfolio.apply_fill(sell, fill_key="d-1-exit")

    # The cycle that first sees the close: IV is 0.50 right then.
    loop.settle(close_at, marks={}, spot=400.0, portfolio=portfolio,
               level="L4", iv_marks={OCC: 0.50})
    # A much later cycle, after IV has moved a great deal further -- the
    # freeze already caught the exit reading. If it had not, and this later
    # 0.90 reading leaked in instead, vega would price a *rise* in IV
    # (+$150, not the frozen -$50) and the lesson would report a positive
    # offset instead of a negative one.
    later = made_at + dt.timedelta(minutes=61)
    lessons = loop.settle(later, marks={}, spot=400.0, portfolio=portfolio,
                          level="L4", iv_marks={OCC: 0.90})
    assert len(lessons) == 1
    assert "offset by $-50 of volatility" in lessons[0].lesson
    assert "was not measured at both ends" not in lessons[0].lesson


# ======================================================================
# learning-core#10: real news outlets, not confidence-factor names.
# ======================================================================

def test_learn_records_real_news_source_names_not_confidence_factor_names():
    portfolio = Portfolio(starting_cash=10_000.0)
    fill = _fill()
    portfolio.apply_fill(fill, fill_key="d-1")
    order = _order("d-1", fill, meta={
        "factors": {"news": 0.8, "flow": 0.2},
        "news_sources": ("reuters_business", "benzinga"),
    })
    app, loop = _app(portfolio)
    result = CycleResult(at=fill.filled_at, level=Level.L4_FULL,
                         market_open=True, orders=[order])
    app._learn(fill.filled_at, result)
    assert loop.reflections.pending["d-1"].sources == (
        "benzinga", "reuters_business")


def test_learn_records_no_sources_for_a_path_with_no_news_cluster_behind_it():
    """The opening drive and the signal desk carry `factors` and no
    `news_sources` -- they have no real source to claim, and must not fall
    back to the confidence-factor names. Before this fix those names were
    recorded and then silently refused by `calibrate`'s own guard against an
    unknown source, which is a subtler failure than an empty tuple: refusing
    is visible in `Calibration.refused_sources`, and a name that looks like a
    source is not."""
    portfolio = Portfolio(starting_cash=10_000.0)
    fill = _fill()
    portfolio.apply_fill(fill, fill_key="d-1")
    order = _order("d-1", fill, meta={"factors": {"opening_drive": 0.7}})
    app, loop = _app(portfolio)
    result = CycleResult(at=fill.filled_at, level=Level.L4_FULL,
                         market_open=True, orders=[order])
    app._learn(fill.filled_at, result)
    assert loop.reflections.pending["d-1"].sources == ()


# ======================================================================
# Full-stack: `_learn` itself wires the cycle level and a live IV mark into
# `settle`, across more than one cycle -- the production path the BLOCKING
# review finding traced this fix to.
# ======================================================================

def test_learn_wires_the_cycle_level_into_settle_across_cycles():
    portfolio = Portfolio(starting_cash=10_000.0)
    made_at = NOW
    fill = _fill(at=made_at, spread=None)
    portfolio.apply_fill(fill, fill_key="d-1")
    order = _order("d-1", fill, meta={"confidence": 0.6})
    app, loop = _app(portfolio, marks={OCC: 3.50})

    result_l4 = CycleResult(at=made_at, level=Level.L4_FULL,
                            market_open=True, orders=[order])
    app._learn(made_at, result_l4)
    assert "d-1" in loop.reflections.pending

    degrade_at = made_at + dt.timedelta(minutes=20)
    result_degraded = CycleResult(at=degrade_at, level=Level.L2_DEFENSIVE,
                                  market_open=True, orders=[])
    app._learn(degrade_at, result_degraded)

    settle_at = made_at + dt.timedelta(minutes=61)
    result_l4b = CycleResult(at=settle_at, level=Level.L4_FULL,
                             market_open=True, orders=[])
    app._learn(settle_at, result_l4b)

    assert len(loop.reflections.resolved) == 1
    assert loop.reflections.resolved[0].impaired is True


def test_learn_wires_a_live_iv_mark_into_settle_so_vega_is_measured():
    portfolio = Portfolio(starting_cash=10_000.0)
    made_at = NOW
    fill = _fill(at=made_at, price=3.50, spread=None)
    portfolio.apply_fill(fill, fill_key="d-1")
    order = _order("d-1", fill, meta={
        "confidence": 0.6,
        "greeks": {"delta": 0.30, "theta": -0.01, "iv": 0.60, "vega": 0.05},
    })
    snap = ChainSnapshot(source="test", snapshot_ts=made_at,
                         ingest_ts=made_at, spot=400.0,
                         quotes=[_quote(iv=0.50)])
    app, loop = _app(portfolio, marks={OCC: 3.50}, last_snapshot=snap)

    result = CycleResult(at=made_at, level=Level.L4_FULL, market_open=True,
                         orders=[order])
    app._learn(made_at, result)

    # A real trading loop refetches the chain and replaces `last_snapshot`
    # every ~60s cycle, so by settle time (61 minutes later) the snapshot the
    # engine is holding is a FRESH one, not the one from entry. Reusing the
    # entry `snap` object here would make `_spot_for_settle` (critic#4) treat
    # it as frozen for 61 minutes -- a real outage -- and correctly withhold
    # the spot, which is not what this test is exercising. The underlying is
    # unchanged (still 400.0); only the contract's IV has moved, which is
    # the whole point of this test.
    settle_at = made_at + dt.timedelta(minutes=61)
    app.engine.last_snapshot = ChainSnapshot(
        source="test", snapshot_ts=settle_at, ingest_ts=settle_at,
        spot=400.0, quotes=[_quote(iv=0.50)])
    result2 = CycleResult(at=settle_at, level=Level.L4_FULL,
                          market_open=True, orders=[])
    app._learn(settle_at, result2)

    assert len(loop.reflections.resolved) == 1
    assert "volatility collapsed" in loop.reflections.resolved[0].lesson
