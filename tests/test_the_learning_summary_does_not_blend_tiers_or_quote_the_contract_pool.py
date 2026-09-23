"""`LearningLoop.summary` quoted the contract pool as money and blended tiers.

BLIND-RUN-BCD-W3, survivor 27. `summary()` is published as
``dashboard.learning`` at boot and on every cycle that resolves a lesson. It
reported:

* ``net_pnl`` as the sum of ``outcome.realised_pnl`` over every usable lesson
  -- the CONTRACT'S cumulative pool, so three lots of one contract each carried
  the whole run (the 710.17-for-228.67 defect), and simulator lessons summed
  in beside venue ones;
* ``hit_rate`` as ``realised_pnl > 0``, which is profitability, where every
  other rate in the learning package is `was_right_directionally`;
* one ``usable`` count with no tier-honest count beside it, which
  `_trigger_outcomes` stamps on every watch trigger as its sample.

Money now comes from the fill ledger over the graded tier only, or is ``None``;
and ``graded`` is the count a sample should be.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.storage.db import connect, migrate
from tests.test_readiness_reads_the_ledger import FEES, OCC, _fill

BASE = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _lesson(did, *, venue, realised, friction=6.0):
    return Reflection(
        decision_id=did, resolved_at=BASE + dt.timedelta(hours=3),
        direction="up", event_class="STRUCTURAL", sources=("chart",),
        venue=venue, lesson="", carried_by="mean_reversion",
        outcome=Outcome(realised_pnl=realised, friction=friction,
                        fees=FEES * 2, holding_s=3600.0, benchmark_move=0.01))


def test_the_summary_quotes_the_ledger_not_the_contract_pool_or_the_simulator(
        ledger):
    did = f"entry|2026-09-18|{OCC}:buy:1|1|1.96#0"
    _fill(ledger, occ=OCC, key=did, qty=1, price=1.96, at=BASE, venue="webull")
    _fill(ledger, occ=OCC, key="exit|1", qty=-1, price=2.75,
          at=BASE + dt.timedelta(hours=1), venue="webull")
    lp = LearningLoop(conn=ledger)
    lp.reflections.resolved += [
        _lesson(did, venue="webull", realised=710.17),       # the pool
        _lesson("sim-1", venue="simulator", realised=500.0),  # another tier
    ]
    truth = LearningLoop.round_trip_net(ledger)[did]
    s = lp.summary()
    assert s["net_pnl"] == pytest.approx(round(truth, 2)), (
        f"summary quoted {s['net_pnl']} where the ledger says {truth:.2f}")
    assert s["graded"] == 1, "the simulator lesson was counted as graded"
    assert s["usable"] == 2


def test_the_summary_says_unknown_rather_than_summing_the_pool_with_no_ledger():
    lp = LearningLoop()
    lp.reflections.resolved.append(_lesson("x", venue="webull", realised=710.17))
    s = lp.summary()
    assert s["net_pnl"] is None
    assert s["graded"] == 1


def test_the_summary_hit_rate_is_directional_like_every_other_rate():
    """A right call eaten by the spread is a hit, as `calibrate` counts it."""
    lp = LearningLoop()
    lp.reflections.resolved.append(
        _lesson("x", venue="webull", realised=-3.0, friction=6.0))
    assert lp.summary()["hit_rate"] == 1.0
