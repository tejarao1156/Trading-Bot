"""The T4 repair must not stamp ``pool_lots = 1`` on a lot that has not settled.

``LearningLoop.repair_from_ledger(conn, apply=True)`` wrote
``entry["pool_lots"] = 1`` for **every** decision it could join to a closed
round trip -- ``for did, trip in net_by.items()`` -- not only for the decisions
whose reflection had already resolved. A position routinely closes minutes
after it opens while the sixty-minute reflection horizon is still running, so a
lot sits in ``net_by`` and in ``reflections.pending`` at the same time.

When that lot later settles, ``_pool_shares`` reads the stamped ``1`` and hands
it the contract's WHOLE realised pool. That is the exact defect T4 exists to
remove -- three lots of ``TSLA260928C00390000`` each booking the position's
entire run -- reinstated by T4's own repair, and in the loosening direction.

MEASURED on this fixture before the fix: the repair reports
``changed: 0, already_correct: 0`` -- it looks like a no-op -- and the three
lessons then book **$759.00** against a **$253.00** pool.

"Stop the bot first" does not help. ``save`` persists ``reflections.pending``
and ``load`` restores it, so a clobbered denominator survives the restart and
fires on the first settle after it. That case is tested here too.

The live shape this reproduces, from the ledger read-only on 2026-09-19: three
lots of ``TSLA260928C00390000`` opened 14:16:16, 14:17:15 and 14:18:17 UTC and
closed 14:49:43, 14:56:40 and 14:57:42 -- every exit inside the first lot's
sixty-minute horizon.
"""
import datetime as dt
from pathlib import Path

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.learning.loop import LearningLoop
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_risk_rules import TRADING_TS, quote

NOW = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"
LOTS = (1.96, 2.07, 2.04)
EXITS = (2.75, 3.00, 2.85)


def _did(px: float) -> str:
    return f"entry|2026-09-18|{OCC}:buy:1|1|{px:.2f}#0"


def _order(conn, key, qty, px, at):
    record_order(conn, PlacedOrder(
        order_id=f"webull-{key}", idempotency_key=key,
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                           quantity=1, limit_price=px,
                           submitted_at=TRADING_TS, profit_target=1000.0),
        submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=OCC, quantity=qty, price=px, fees=0.05,
                    filled_at=at, venue="webull")],
        venue="webull"))


def _mid_horizon(tmp_path, *, path=None):
    """Three lots open, all three exits filled, no lesson settled yet."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    loop = LearningLoop(horizon_min=60, path=path)
    pf = Portfolio(starting_cash=25_000.0)
    for i, px in enumerate(LOTS):
        at = NOW + dt.timedelta(minutes=i)
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=px, fees=0.05,
                           filled_at=at))
        loop.record(decision_id=_did(px), now=at, occ_symbol=OCC,
                    direction="up", confidence=0.55, event_class="STRUCTURAL",
                    sources=("chart",), level="L4", entry_price=px, spot=400.0,
                    quantity=1, entry_friction=2.0, portfolio=pf,
                    carried_by="mean_reversion", venue="webull")
        _order(conn, _did(px), 1, px, at)
    for i, px in enumerate(EXITS):
        at = NOW + dt.timedelta(minutes=33 + i)
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=px, fees=0.05,
                           filled_at=at))
        _order(conn, f"exit|{i}", -1, px, at)
    return loop, pf, conn


@pytest.fixture()
def live_lots(tmp_path):
    return _mid_horizon(tmp_path)


def test_the_repair_does_not_clobber_a_pending_lots_pool_count(live_lots):
    """A lot that has not settled keeps the denominator the live path gave it."""
    loop, _pf, conn = live_lots
    assert [loop._entry[_did(p)]["pool_lots"] for p in LOTS] == [3, 3, 3]
    assert all(_did(p) in loop.reflections.pending for p in LOTS), (
        "the fixture no longer reproduces a closed trip with a pending lesson")

    loop.repair_from_ledger(conn, apply=True)

    assert [loop._entry[_did(p)]["pool_lots"] for p in LOTS] == [3, 3, 3], (
        "the repair overwrote the pool count of a lot that has not settled; "
        "each of the three lots will now book the contract's whole pool")
    assert not any("repriced_from_ledger" in loop._entry[_did(p)]
                   for p in LOTS), (
        "a pending row was marked reconciled, which is a claim about a lesson "
        "that has not been graded yet")


def test_the_repair_counts_the_pending_lots_it_left_alone(live_lots):
    """A guard nobody can see is a guard nobody trusts.

    `scripts/repair_lessons_from_the_ledger.py` prints this, so an operator
    running the pass mid-session is told that lots are inside their horizon
    rather than having to infer it from a `changed: 0` that looks like a no-op.
    """
    loop, _pf, conn = live_lots
    report = loop.repair_from_ledger(conn, apply=True)
    assert report["pending_untouched"] == sorted(_did(p) for p in LOTS)
    assert report["changed"] == [] and report["already_correct"] == 0, (
        "the fixture no longer reproduces the pass that looks like a no-op")

    script = (Path(__file__).resolve().parents[1]
              / "scripts/repair_lessons_from_the_ledger.py").read_text()
    assert 'report["pending_untouched"]' in script, (
        "the count has no reader, so the guard is invisible to the operator")


def test_the_repair_reports_no_pending_lots_when_there_are_none(tmp_path):
    """The key is always present, so a reader never has to guess."""
    loop, _pf, conn = _mid_horizon(tmp_path)
    for px in LOTS:
        loop.reflections.pending.pop(_did(px), None)
    assert loop.repair_from_ledger(conn)["pending_untouched"] == []


def test_an_unreadable_ledger_still_reports_the_pending_key():
    """A cycle never raises, and every caller reads the same shape."""

    class Exploding:
        def execute(self, *_a, **_k):
            raise RuntimeError("torn row")

    report = LearningLoop(horizon_min=60).repair_from_ledger(Exploding())
    assert report["available"] is False
    assert report["pending_untouched"] == []


def test_a_repair_run_mid_horizon_does_not_re_book_the_pool_three_times(
        live_lots):
    """The consequence, at the size it occurs: $759.00 against a $253.00 pool."""
    loop, pf, conn = live_lots
    loop.repair_from_ledger(conn, apply=True)

    out = loop.settle(NOW + dt.timedelta(minutes=70), marks={OCC: 2.85},
                      spot=405.0, portfolio=pf)
    assert len(out) == 3
    pool = pf.positions[OCC].realised
    booked = sum(r.outcome.realised_pnl for r in out)
    assert booked == pytest.approx(pool), (
        f"the contract made {pool:.2f} and the lessons booked {booked:.2f}")


def test_a_clobbered_pool_count_is_not_laundered_by_a_restart(tmp_path):
    """"Stop the bot first" is not a mitigation: pending survives the restart.

    ``save`` writes ``reflections.pending`` and ``_entry`` to disk and ``load``
    restores both, so a denominator overwritten while the bot was stopped is
    still overwritten when it comes back, and fires on the first settle after.
    """
    path = tmp_path / "lessons.json"
    loop, pf, conn = _mid_horizon(tmp_path, path=path)
    loop.repair_from_ledger(conn, apply=True)
    assert loop.save()

    back = LearningLoop(horizon_min=60, path=path)
    back.load()
    assert [back._entry[_did(p)]["pool_lots"] for p in LOTS] == [3, 3, 3]

    out = back.settle(NOW + dt.timedelta(minutes=70), marks={OCC: 2.85},
                      spot=405.0, portfolio=pf)
    assert len(out) == 3
    booked = sum(r.outcome.realised_pnl for r in out)
    assert booked == pytest.approx(pf.positions[OCC].realised)


def test_the_repair_still_marks_the_resolved_rows_it_reconciled(tmp_path):
    """The guard must not turn the repair into a no-op on the rows it is for."""
    from tbot.learning.reflection import Outcome, Reflection

    loop, _pf, conn = _mid_horizon(tmp_path)
    # Settle the lessons first, which is the ordinary case the repair is for.
    for px in LOTS:
        loop.reflections.pending.pop(_did(px), None)
        loop.reflections.resolved.append(Reflection(
            decision_id=_did(px), resolved_at=NOW + dt.timedelta(minutes=70),
            direction="up", event_class="STRUCTURAL", sources=("chart",),
            venue="webull",
            outcome=Outcome(realised_pnl=253.0, friction=6.0, fees=0.2494,
                            holding_s=1980.0, benchmark_move=0.01),
            lesson="", carried_by="mean_reversion"))

    report = loop.repair_from_ledger(conn, apply=True)
    assert len(report["changed"]) == 3
    assert [loop._entry[_did(p)]["pool_lots"] for p in LOTS] == [1, 1, 1]
    assert all("repriced_from_ledger" in loop._entry[_did(p)] for p in LOTS)
