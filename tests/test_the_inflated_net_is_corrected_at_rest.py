"""The API stopped serving $710.17. The file on disk never stopped saying it.

`_restate_stale_path` withdraws the pre-ledger figure as `lessons.json` is
read, so nothing RENDERS it any more. MEASURED read-only 2026-09-20 on the
live store, both halves at once:

    ~/.trading-bot/lessons.json   path_performance.mean_reversion
                                  net_after_costs = 710.17, no net_source
    GET /api/learning             net_after_costs: null,
                                  net_source: "stale_precorrection",
                                  net_discredited: 710.17

The ledger's four matching FIFO round trips total **$228.67**. The API is
honest and the store is not, and the store is what the next reader opens.

It gates nothing today -- `earned_confidence` reads only `n` and `wins`, never
`net_after_costs` -- which is the reason to correct it now rather than when
something starts reading it.

Waiting for `recalibrate` does not correct it: that runs only on a cycle in
which a lesson RESOLVED, and in an ordinary session nothing resolves for the
length of the holding window. The live figure has stood since 2026-09-18.

MEASURED after this change, on a byte-identical copy of the live record with
the ledger opened read-only:

    mean_reversion   710.17 -> 228.67   n 4 -> 4    source: ledger
    opening_drive    -56.32 -> -59.64   n 3 -> 8    source: ledger
    net_discredited  710.17 and -56.32 kept beside them
    replay           byte-identical, saved: false, restated: []

Every test here is named after the specific way that goes wrong.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.learning.loop import LearningLoop
from tbot.storage.db import connect, migrate
from tests.test_readiness_reads_the_ledger import FEES, OCC, _fill

BASE = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
POOL = 240.75
"""The realised pool of the contract bought three times in one minute. Each of
the three lessons carries it WHOLE, which is where 710.17 came from."""


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _dids(conn, *, venue="webull"):
    """Three lots of one contract, bought then sold. The live 2026-09-18 shape."""
    dids = []
    for i, px in enumerate((1.96, 2.07, 2.04)):
        did = f"entry|2026-09-18|{OCC}:buy:1|1|{px:.2f}#0"
        dids.append(did)
        _fill(conn, occ=OCC, key=did, qty=1, price=px,
              at=BASE + dt.timedelta(minutes=i), venue=venue)
    for i, px in enumerate((2.75, 3.00, 2.85)):
        _fill(conn, occ=OCC, key=f"exit|{i}", qty=-1, price=px,
              at=BASE + dt.timedelta(hours=1, minutes=i), venue=venue)
    return dids


def _resolved(did, *, venue=None):
    """One resolved row exactly as `LearningLoop.save` writes it."""
    return {"decision_id": did,
            "resolved_at": (BASE + dt.timedelta(hours=2)).isoformat(),
            "direction": "up", "event_class": "STRUCTURAL",
            "sources": ["chart"], "lesson": "", "impaired": False,
            "provisional": False, "carried_by": "mean_reversion",
            "venue": venue,
            "outcome": {"realised_pnl": POOL, "friction": 6.0,
                        "fees": FEES * 2, "holding_s": 3600.0,
                        "benchmark_move": 0.01}}


def _store(tmp_path, dids, *, net=710.17, venue=None, resolved=None):
    """A `lessons.json` shaped like the live one, inflated figure and all."""
    path = tmp_path / "lessons.json"
    rows = (resolved if resolved is not None
            else [_resolved(d, venue=venue) for d in dids])
    path.write_text(json.dumps({
        "resolved": rows, "observations": [], "pending": [],
        "entry": {}, "attributed": {},
        "calibration": {
            "band_floors": {}, "source_weights": {}, "class_direction": {},
            "path_performance": {
                "mean_reversion": {"n": 3, "wins": 3, "net_after_costs": net,
                                   "priced": 3, "set_aside_untiered": 9,
                                   "verdict": "insufficient", "needs": 27}},
            "model_error_abs": None, "adjustments": [],
            "updated_at": BASE.isoformat(), "observations": 3,
            "refused_sources": {}}}))
    return path


def _on_disk(path) -> dict:
    return json.loads(path.read_text())["calibration"]["path_performance"]


# --------------------------------------------------------------------------
def test_the_inflated_net_is_corrected_on_disk_not_only_in_the_api(
        ledger, tmp_path):
    """$710.17 was withdrawn from `/api/learning` and left in the file."""
    dids = _dids(ledger)
    path = _store(tmp_path, dids, venue="webull")
    assert _on_disk(path)["mean_reversion"]["net_after_costs"] == 710.17

    LearningLoop(path=path, conn=ledger).load()

    row = _on_disk(path)["mean_reversion"]
    trips = sum(t.net for t in
                __import__("tbot.storage.roundtrips", fromlist=["x"])
                .load_round_trips(ledger)[0])
    assert row["net_after_costs"] == pytest.approx(round(trips, 2))
    assert row["net_after_costs"] < 300.0, "the 3.1x figure is still on disk"
    assert row["net_source"] == "ledger"


def test_the_discredited_figure_is_kept_beside_the_correction(
        ledger, tmp_path):
    """Two stores disagreed, and the disagreement is the finding.

    Deleting the withdrawn number would leave no trace that the record ever
    said something else.
    """
    path = _store(tmp_path, _dids(ledger), venue="webull")
    LearningLoop(path=path, conn=ledger).load()

    row = _on_disk(path)["mean_reversion"]
    assert row["net_discredited"] == 710.17
    assert row["net_correction"]["was"] == 710.17
    assert row["net_correction"]["now"] == row["net_after_costs"]
    assert row["net_correction"]["source"] == "ledger"
    # Timezone-aware, because every timestamp in this system is.
    assert dt.datetime.fromisoformat(
        row["net_correction"]["at"]).tzinfo is not None


def test_a_replay_cannot_apply_the_correction_twice(ledger, tmp_path):
    """Every write is idempotent on a deterministic natural key.

    A second process loading the same record must recompute the same key, find
    it stamped, and write nothing at all.
    """
    path = _store(tmp_path, _dids(ledger), venue="webull")
    LearningLoop(path=path, conn=ledger).load()
    once = path.read_text()

    second = LearningLoop(path=path, conn=ledger)
    second.load()
    assert path.read_text() == once, "the replay rewrote the record"

    report = second.restate_path_performance()
    assert report["restated"] == []
    assert report["unchanged"] == ["mean_reversion"]
    assert report["saved"] is False
    assert path.read_text() == once


def test_the_correction_key_is_computed_from_the_evidence_not_the_row(
        ledger, tmp_path):
    """A key derived from the stored row changes the moment the row is fixed.

    Such a key cannot tell a replay from a new measurement, so it is not a
    key. This one is a digest of the path, its decision ids and what the
    ledger says each made -- recomputable from the evidence forever.
    """
    path = _store(tmp_path, _dids(ledger), venue="webull")
    loop = LearningLoop(path=path, conn=ledger)
    loop.load()
    stamped = _on_disk(path)["mean_reversion"]["net_correction"]["key"]

    usable = [r for r in loop.reflections.resolved if r.usable_for_learning]
    recomputed = LearningLoop._correction_key(
        "mean_reversion", usable, LearningLoop.round_trip_net(ledger))
    assert recomputed == stamped

    # And a different figure for the same decisions is a different key, so a
    # genuinely new measurement is never mistaken for an already-applied one.
    nets = dict(LearningLoop.round_trip_net(ledger))
    first = sorted(nets)[0]
    nets[first] = nets[first] + 1.0
    assert LearningLoop._correction_key(
        "mean_reversion", usable, nets) != stamped


def test_a_path_whose_net_cannot_be_measured_is_left_exactly_as_it_was(
        tmp_path):
    """Replacing one unknown with another is not a correction.

    With no ledger the fresh measurement is `None`/`no_ledger`, and stamping
    that over the stored row would claim a correction nobody made.
    """
    path = _store(tmp_path, ["entry|2026-09-18|x:buy:1|1|1.96#0"],
                  venue="webull")
    loop = LearningLoop(path=path, conn=None)
    loop.load()

    report = loop.restate_path_performance()
    assert report["unmeasurable"] == ["mean_reversion"]
    assert report["restated"] == []
    assert report["saved"] is False
    assert _on_disk(path)["mean_reversion"]["net_after_costs"] == 710.17, (
        "an unmeasurable path must be left alone, not quietly blanked")


def test_a_record_with_no_resolved_lessons_is_never_wiped(ledger, tmp_path):
    """Nothing to measure is not the same as "every path made nothing".

    Grading an empty list returns `{}`. The IN-MEMORY record matters as much
    as the file: `build()` assigns `dashboard.calibration =
    learning.calibration` on the line after `load()`, so a record emptied in
    memory is served empty by `/api/learning` until something resolves -- and
    nothing resolves for the length of the holding window.
    """
    _dids(ledger)
    path = _store(tmp_path, [], resolved=[])
    loop = LearningLoop(path=path, conn=ledger)
    loop.load()

    report = loop.restate_path_performance()
    assert report["restated"] == []
    assert report["dropped_from_measurement"] == [], (
        "a path is not 'dropped' by a measurement that was never taken")
    assert _on_disk(path)["mean_reversion"]["net_after_costs"] == 710.17
    # In memory the figure is WITHDRAWN by `_restate_stale_path`, which is
    # correct -- but the row itself must still be there, carrying the reason
    # and the discredited number. An empty dict says something different.
    restored = loop.calibration.path_performance
    assert "mean_reversion" in restored, (
        "the restored record was emptied in memory, which is what the "
        "dashboard is handed on the line after load()")
    assert restored["mean_reversion"]["net_discredited"] == 710.17
    assert restored["mean_reversion"]["net_after_costs"] is None


def test_a_stored_path_the_measurement_no_longer_produces_is_kept(
        ledger, tmp_path):
    """Erasing a record is not a repair.

    Here the lessons are untiered and unrecoverable, so `grade_paths` produces
    no `mean_reversion` at all. The stored row stays, and the fact that the
    measurement dropped it is reported.
    """
    dids = _dids(ledger, venue="simulator")
    path = _store(tmp_path, dids, venue=None)
    loop = LearningLoop(path=path, conn=ledger)
    loop.load()

    report = loop.restate_path_performance()
    assert report["dropped_from_measurement"] == ["mean_reversion"]
    assert "mean_reversion" in _on_disk(path)
    assert _on_disk(path)["mean_reversion"]["net_after_costs"] == 710.17


def test_restating_never_raises_when_the_ledger_is_unreadable(tmp_path):
    """`load` runs inside `build()`; a raise there is a crash-loop."""
    class Exploding:
        def execute(self, *a, **k):
            raise RuntimeError("ledger on fire")

    path = _store(tmp_path, ["entry|2026-09-18|x:buy:1|1|1.96#0"],
                  venue="webull")
    loop = LearningLoop(path=path, conn=Exploding())
    assert loop.load() == 1
    assert _on_disk(path)["mean_reversion"]["net_after_costs"] == 710.17
