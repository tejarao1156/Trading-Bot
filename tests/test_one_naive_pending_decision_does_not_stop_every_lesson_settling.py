"""One naive timestamp must not stop every lesson from settling, forever.

BLIND-RUN-BCD-W3, survivor 14. `load` accepted a pending row whose
``made_at``/``resolve_after`` carried no zone. `settle` then compared it with
an aware ``now`` and raised ``TypeError: can't compare offset-naive and
offset-aware datetimes`` -- on EVERY cycle, because `_learn` catches it as
"learning failed; trading unaffected" and the row never leaves pending. Every
later decision stayed pending with it. The silent-failure shape: trading
continues, the loop looks alive, and nothing is ever learned again.

CLAUDE.md: every timestamp is timezone-aware, and a naive datetime is an
error, not a default-to-UTC. So `load` refuses the row (keeping it verbatim for
repair) rather than guessing a zone, and `settle` isolates each decision so no
single one can stop the rest.
"""
from __future__ import annotations

import datetime as dt
import json

from tbot.learning.loop import LearningLoop

T0 = dt.datetime(2026, 9, 18, 10, 0, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"


def _record(lp, did, at):
    return lp.record(decision_id=did, now=at, occ_symbol=OCC, direction="up",
                     confidence=0.6, event_class="structural",
                     sources=("chart",), level="L4", entry_price=2.0,
                     spot=400.0, venue="webull")


def test_a_naive_pending_timestamp_is_refused_at_load_not_raised_every_cycle(
        tmp_path):
    path = tmp_path / "lessons.json"
    naive = {"decision_id": "n", "made_at": "2026-09-18T10:00:00",
             "direction": "up", "confidence": 0.6, "event_class": "structural",
             "sources": ["chart"], "occ_symbol": OCC, "capability_level": "L4",
             "resolve_after": "2026-09-18T11:00:00", "carried_by": "chart",
             "venue": "webull"}
    path.write_text(json.dumps({
        "resolved": [], "observations": [], "pending": [naive],
        "entry": {"n": {"price": 2.0, "spot": 400.0,
                        "at": "2026-09-18T10:00:00", "confidence": 0.6,
                        "occ": OCC, "quantity": 1, "friction": None,
                        "realised_at_entry": 0.0, "fees_at_entry": 0.0,
                        "greeks": {}}},
        "attributed": {}}))
    lp = LearningLoop(path=path, horizon_min=60)
    lp.load()
    assert "n" not in lp.reflections.pending, "a naive timestamp was accepted"
    assert "n" not in lp._entry, "a naive entry timestamp was accepted"

    _record(lp, "G", T0)
    out = lp.settle(T0 + dt.timedelta(minutes=61), marks={OCC: 2.5},
                    spot=401.0)                   # must not raise
    assert [r.decision_id for r in out] == ["G"]

    written = json.loads(path.read_text())
    assert naive in written["pending"], "the refused row was deleted, not kept"


def test_one_decision_that_cannot_be_settled_does_not_stop_the_others():
    """Whatever the cause, one bad decision costs one lesson, not all of them."""
    lp = LearningLoop(horizon_min=60)
    # A naive decision that reached memory by a route `load` does not guard.
    _record(lp, "n", T0.replace(tzinfo=None))
    _record(lp, "G", T0)
    out = lp.settle(T0 + dt.timedelta(minutes=61), marks={OCC: 2.5},
                    spot=401.0)                   # must not raise
    assert [r.decision_id for r in out] == ["G"]
    assert "n" in lp.reflections.pending, \
        "an unsettleable decision was silently discarded"


def test_one_decision_whose_grading_raises_does_not_stop_the_others():
    """Past the clock check: a decision that raises while being JUDGED.

    A naive entry timestamp passes `resolvable` -- only ``resolve_after`` is
    compared there -- and raised in the holding-time subtraction instead,
    taking every decision after it in the same cycle down with it.
    """
    lp = LearningLoop(horizon_min=60)
    _record(lp, "n", T0)
    _record(lp, "G", T0)
    lp._entry["n"]["at"] = T0.replace(tzinfo=None)
    out = lp.settle(T0 + dt.timedelta(minutes=61), marks={OCC: 2.5},
                    spot=401.0)                   # must not raise
    assert [r.decision_id for r in out] == ["G"]
    assert "n" in lp.reflections.pending
