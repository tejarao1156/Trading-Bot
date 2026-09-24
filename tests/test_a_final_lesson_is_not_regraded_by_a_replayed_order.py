"""A decision that has its final grade is not recorded, or graded, a second time.

`ReflectionLog.store` was idempotent only against *pending* decisions. A final
grade pops a decision from pending, so the same id recorded afterwards went in
as new, matured an hour later, and `resolve` deleted the real final lesson and
put the replay's grade in its place.

The id is recorded again when the engine re-proposes an identical entry on the
same market date: `_idempotency_key` is not advanced for a filled order,
`WebullBroker.submit` hands back the stored filled order for a known key, and
`_learn` records every order in `result.orders` that carries a fill. The
decision id IS the order's idempotency key, so the same id is the same order at
the venue -- the same trade, never a new one.

Reproduced before the fix: buy @2.00, sell @3.00 ten minutes later, record the
id every cycle. The final lesson read +$100 held 600 s at t+61 min; the id was
re-recorded at t+62; at t+125 the only lesson left read $0 held -3120 s, and a
second precedent row had been written.
"""
import datetime as dt

from tbot.broker.base import Fill
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, PendingDecision, ReflectionLog
from tbot.risk.portfolio import Portfolio

NOW = dt.datetime(2026, 9, 14, 14, 0, tzinfo=dt.UTC)
SYM = "TSLA260916C00385000"


def _fill(qty, price, ts):
    return Fill(occ_symbol=SYM, quantity=qty, price=price, fees=0.65,
                filled_at=ts, spread_at_fill=0.10)


def _record(lp, pf, at, did="K"):
    return lp.record(decision_id=did, now=at, occ_symbol=SYM, direction="up",
                     confidence=0.6, event_class="opening_drive",
                     sources=("cnbc",), level="L4", entry_price=2.00,
                     spot=380.0, portfolio=pf, venue="webull")


def _decision(did="d1", made=NOW):
    return PendingDecision(
        decision_id=did, made_at=made, direction="up", confidence=0.8,
        event_class="DELIVERIES", sources=("sec_edgar",), occ_symbol=SYM,
        capability_level="L4", resolve_after=made + dt.timedelta(hours=1))


def _outcome(pnl):
    return Outcome(realised_pnl=pnl, friction=10.0, fees=0.1, holding_s=600)


def test_a_replayed_filled_order_overwrote_its_own_final_lesson_with_a_zero_grade():
    """The probe from the finding, end to end through `LearningLoop`."""
    pf = Portfolio(starting_cash=5_000.0)
    lp = LearningLoop(horizon_min=60)

    pf.apply_fill(_fill(1, 2.00, NOW))
    assert _record(lp, pf, NOW)
    exit_at = NOW + dt.timedelta(minutes=10)
    pf.apply_fill(_fill(-1, 3.00, exit_at))
    lp.settle(exit_at, marks={}, spot=381.0, portfolio=pf)

    graded = lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=381.0,
                       portfolio=pf)
    assert len(graded) == 1 and not graded[0].provisional
    final = graded[0]
    assert final.outcome.realised_pnl == 100.0
    observations = len(lp.precedent.observations)

    # The engine re-proposes the same entry; the venue hands back the same
    # filled order under the same key, and `_learn` records it again.
    assert not _record(lp, pf, NOW + dt.timedelta(minutes=62)), (
        "the same order id after its final grade is the same trade, not a new "
        "decision")
    later = lp.settle(NOW + dt.timedelta(minutes=125), marks={}, spot=381.0,
                      portfolio=pf)

    assert later == [], "nothing new was traded, so nothing new is graded"
    assert [r.decision_id for r in lp.reflections.resolved] == ["K"]
    kept = lp.reflections.resolved[0]
    assert kept is final, (
        f"the real lesson was replaced: pnl {kept.outcome.realised_pnl}, "
        f"held {kept.outcome.holding_s}s")
    assert kept.outcome.holding_s > 0
    assert len(lp.precedent.observations) == observations, (
        "a second precedent row was written for one trade")


def test_storing_after_a_final_grade_is_refused_at_the_log_itself():
    log = ReflectionLog()
    assert log.store(_decision())
    final = log.resolve("d1", _outcome(100.0), NOW + dt.timedelta(hours=2))
    assert final is not None and "d1" not in log.pending

    assert not log.store(_decision(made=NOW + dt.timedelta(hours=2)))
    assert "d1" not in log.pending
    assert log.resolved == [final]


# ----------------------------------------- requirement zero: both directions
def test_a_provisional_grade_still_admits_its_final_grade():
    """The guard refuses a re-record after a FINAL grade only.

    A provisional grade leaves the decision pending precisely so the exit can
    grade it; blocking there would freeze every open position on its mark.
    That claim is only proven by actually calling `store()` again with the
    pending twin gone (as a restart would leave it) and only the provisional
    row surviving in `resolved` -- the exact condition the guard's
    ``not r.provisional`` clause exists for. Drop that clause and `store()`
    below returns `False`, locking the decision out forever even though a
    provisional grade never closed it.
    """
    log = ReflectionLog()
    assert log.store(_decision())
    at = NOW + dt.timedelta(hours=2)
    prov = log.resolve("d1", _outcome(-40.0), at, provisional=True)
    assert prov is not None and "d1" in log.pending

    log.pending.clear()
    assert log.store(_decision()), (
        "a provisional grade blocked its own decision from being stored "
        "again")

    final = log.resolve("d1", _outcome(120.0), at + dt.timedelta(minutes=5))
    assert final is not None and not final.provisional
    assert log.resolved == [final]


def test_a_provisional_row_without_its_pending_twin_can_still_be_recorded():
    """Only a final grade closes an id; a provisional one is not an outcome."""
    log = ReflectionLog()
    log.store(_decision())
    log.resolve("d1", _outcome(-40.0), NOW + dt.timedelta(hours=2),
                provisional=True)
    log.pending.clear()
    assert log.store(_decision())


def test_a_different_order_after_a_final_grade_is_still_recorded():
    """A new trade in the same contract has a new key and must be learned from."""
    log = ReflectionLog()
    log.store(_decision("first"))
    log.resolve("first", _outcome(100.0), NOW + dt.timedelta(hours=2))
    assert log.store(_decision("second", made=NOW + dt.timedelta(hours=2)))
    assert "second" in log.pending


def test_a_saved_file_carrying_the_old_duplicate_does_not_revive_it(tmp_path):
    """Across a restart: `load` restores resolved rows before pending ones, so a
    file written while the defect was live -- a final lesson AND a pending row
    for the same id -- no longer re-grades that id after the next start."""
    path = tmp_path / "lessons.json"
    pf = Portfolio(starting_cash=5_000.0)
    lp = LearningLoop(horizon_min=60, path=path)
    pf.apply_fill(_fill(1, 2.00, NOW))
    _record(lp, pf, NOW)
    pf.apply_fill(_fill(-1, 3.00, NOW + dt.timedelta(minutes=10)))
    lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=381.0, portfolio=pf)
    # Reinstate what the defect left on disk: the id pending again beside its
    # final lesson.
    lp.reflections.pending["K"] = _decision("K", made=NOW + dt.timedelta(minutes=62))
    lp.save()

    after = LearningLoop(horizon_min=60, path=path)
    after.load()
    assert "K" not in after.reflections.pending
    assert [r.decision_id for r in after.reflections.resolved] == ["K"]
