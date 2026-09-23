"""An entry spot of 0.0 means nobody observed it, and no move follows from it.

BLIND-RUN-BCD-W3, survivor 26. The writer in `app.py` records ``spot=0.0``
when the engine has no snapshot yet. `settle` guarded the precedent move on
that value's truthiness -- ``... and entry["spot"]`` -- and then handed the same
0.0 to `attribute` as ``spot_in`` beside a real ``spot_out``. The delta leg
became ``delta * (401 - 0) * 100``, and the lesson read:

    "the view was RIGHT -- the move earned $20,050 -- and the trade still
     lost $10..."

about a move nobody observed. Two guards on one value, disagreeing. Unknown is
not zero, and the delta leg now says unmeasured, as it already did when the
EXIT spot was unknown.
"""
from __future__ import annotations

import datetime as dt

from tbot.learning.loop import LearningLoop

T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"


def _settled(spot_in):
    lp = LearningLoop(horizon_min=60)
    lp.record(decision_id="d", now=T0, occ_symbol=OCC, direction="up",
              confidence=0.6, event_class="structural", sources=("chart",),
              level="L4", entry_price=2.00, spot=spot_in, entry_friction=5.0,
              venue="webull",
              greeks={"delta": 0.5, "theta": -0.1, "vega": 0.0, "iv": 0.4})
    lp.settle(T0 + dt.timedelta(minutes=61), marks={OCC: 1.90}, spot=401.0)
    return lp.reflections.resolved[0]


def test_an_unobserved_entry_spot_is_not_a_measured_move():
    r = _settled(0.0)
    assert r.outcome.benchmark_move is None
    assert "20,050" not in r.lesson and "move earned" not in r.lesson, (
        f"the lesson quotes a move from an entry spot nobody observed: "
        f"{r.lesson!r}")


def test_an_observed_entry_spot_still_measures_the_move():
    """The other direction: a real spot keeps its measurement."""
    r = _settled(400.0)
    assert r.outcome.benchmark_move is not None
    assert abs(r.outcome.benchmark_move - (401.0 - 400.0) / 400.0) < 1e-12
