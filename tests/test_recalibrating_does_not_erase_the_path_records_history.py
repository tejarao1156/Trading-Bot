"""`recalibrate` replaced the path record wholesale and erased its history.

BLIND-RUN-BCD-W3, survivor 13. `recalibrate` assigned ``self.calibration =
calibrate(...)``, and `calibrate` builds a FRESH `Calibration` whose path rows
come only from `grade_paths` -- which sets neither ``net_discredited`` nor
``net_correction``. The next `save` wrote that over `lessons.json`, so:

* the first withdrawn figure, which `restate_path_performance` promises to keep
  "FOR EVER", was gone from the store after the first lesson resolved;
* a stored path the measurement no longer produced vanished from the store;
* the next boot found no key, "restated" every path to its own value, and the
  dashboard's restatement panel reported a correction that changed nothing.

MEASURED read-only on the live store 2026-09-23 (~/.trading-bot/lessons.json):
``opening_drive net_discredited None, net_correction was -123.12 now -123.12``
and ``mean_reversion net_discredited None, was 228.67 now 228.67`` -- the
710.17 the file once carried is no longer on the record, and both corrections
are no-ops. Those figures are already lost; this stops the next ones going.

A withdrawn PATH is kept in the store but NOT in the active record:
`earned_confidence` reads ``n`` and ``wins`` straight off `path_performance`,
and letting evidence the current measurement no longer grades keep a path's
confidence would be acting on a record the ledger has withdrawn.
"""
from __future__ import annotations

import datetime as dt
import json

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


def _trip(conn, n, *, gain):
    did = f"entry|2026-09-18|{OCC}:buy:{n}|1|1.96#0"
    at = BASE + dt.timedelta(hours=2 * n)
    _fill(conn, occ=OCC, key=did, qty=1, price=1.96, at=at, venue="webull")
    _fill(conn, occ=OCC, key=f"exit|{n}", qty=-1, price=1.96 + gain,
          at=at + dt.timedelta(hours=1), venue="webull")
    return did


def _resolved(did, n):
    return {"decision_id": did,
            "resolved_at": (BASE + dt.timedelta(hours=2 * n + 1)).isoformat(),
            "direction": "up", "event_class": "STRUCTURAL",
            "sources": ["chart"], "lesson": "", "impaired": False,
            "provisional": False, "carried_by": "mean_reversion",
            "venue": "webull",
            "outcome": {"realised_pnl": 710.17, "friction": 6.0,
                        "fees": FEES * 2, "holding_s": 3600.0,
                        "benchmark_move": 0.01}}


def _stale_store(tmp_path, did):
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [_resolved(did, 0)],
        "observations": [], "pending": [], "entry": {}, "attributed": {},
        "calibration": {
            "band_floors": {}, "source_weights": {}, "class_direction": {},
            "path_performance": {
                # Written before a path's net came from the ledger.
                "mean_reversion": {"n": 1, "wins": 1,
                                   "net_after_costs": 710.17, "priced": 1,
                                   "verdict": "insufficient", "needs": 29},
                # A path this evidence does not produce at all.
                "opening_drive": {"n": 3, "wins": 1,
                                  "net_after_costs": -56.32,
                                  "net_source": "ledger",
                                  "verdict": "insufficient", "needs": 27}},
            "model_error_abs": None, "adjustments": [],
            "updated_at": BASE.isoformat(), "observations": 1,
            "refused_sources": {}}}))
    return path


def _recalibrate(lp, now):
    return lp.recalibrate(now, band_floors={}, source_weights={},
                          class_direction={})


def _one_more_lesson(lp, ledger):
    """What happens between two boots: one more round trip resolves."""
    did = _trip(ledger, 1, gain=0.40)
    row = _resolved(did, 1)
    lp.reflections.resolved.append(Reflection(
        decision_id=did, resolved_at=dt.datetime.fromisoformat(row["resolved_at"]),
        direction="up", event_class="STRUCTURAL", sources=("chart",),
        outcome=Outcome(**row["outcome"]), lesson="", venue="webull",
        carried_by="mean_reversion"))


def test_recalibrating_keeps_the_first_withdrawn_figure(ledger, tmp_path):
    path = _stale_store(tmp_path, _trip(ledger, 0, gain=0.79))
    lp = LearningLoop(path=path, conn=ledger)
    lp.load()
    row = lp.calibration.path_performance["mean_reversion"]
    assert row["net_discredited"] == 710.17
    correction = row["net_correction"]

    _one_more_lesson(lp, ledger)
    _recalibrate(lp, BASE + dt.timedelta(hours=5))
    assert lp.save()

    stored = json.loads(path.read_text())["calibration"]["path_performance"]
    assert stored["mean_reversion"]["net_discredited"] == 710.17, \
        "the first withdrawn figure was erased by an ordinary recalibration"
    assert stored["mean_reversion"]["net_correction"] == correction
    assert stored["mean_reversion"]["n"] == 2, "the new evidence was not taken"


def test_a_path_the_measurement_no_longer_produces_is_kept_in_the_store(
        ledger, tmp_path):
    path = _stale_store(tmp_path, _trip(ledger, 0, gain=0.79))
    lp = LearningLoop(path=path, conn=ledger)
    lp.load()
    _one_more_lesson(lp, ledger)
    _recalibrate(lp, BASE + dt.timedelta(hours=5))
    assert lp.save()

    written = json.loads(path.read_text())
    kept = written.get("withdrawn_paths", {}).get("opening_drive")
    assert kept is not None, "a stored path record was erased from the store"
    assert kept["net_after_costs"] == -56.32 and kept["n"] == 3
    # And NOT acted on: earned_confidence reads n/wins off the active record.
    assert "opening_drive" not in lp.calibration.path_performance

    again = LearningLoop(path=path, conn=ledger)
    again.load()
    assert again.save()
    assert json.loads(path.read_text())["withdrawn_paths"]["opening_drive"] \
        == kept, "the withdrawn record did not survive a restart"


def test_a_boot_after_a_recalibration_reports_no_correction_that_changed_nothing(
        ledger, tmp_path):
    path = _stale_store(tmp_path, _trip(ledger, 0, gain=0.79))
    lp = LearningLoop(path=path, conn=ledger)
    lp.load()
    assert lp.last_restatement["restated"], "the stale figure was not restated"
    _one_more_lesson(lp, ledger)
    _recalibrate(lp, BASE + dt.timedelta(hours=5))
    assert lp.save()
    before = path.read_text()

    again = LearningLoop(path=path, conn=ledger)
    again.load()
    noops = [r for r in again.last_restatement["restated"]
             if r["was"] == r["now"]]
    assert not noops, f"restated a path to its own value: {noops}"
    assert "mean_reversion" in again.last_restatement["unchanged"]
    assert path.read_text() == before, "a boot with nothing to do rewrote the store"


def test_a_genuinely_changed_measurement_is_still_restated(ledger, tmp_path):
    """The other direction: the no-op guard must not swallow a real correction."""
    path = _stale_store(tmp_path, _trip(ledger, 0, gain=0.79))
    lp = LearningLoop(path=path, conn=ledger)
    lp.load()
    _one_more_lesson(lp, ledger)
    _recalibrate(lp, BASE + dt.timedelta(hours=5))
    assert lp.save()
    measured = lp.calibration.path_performance["mean_reversion"]["net_after_costs"]

    # The ledger changes underneath the stored record: a third round trip for
    # a lesson that had already resolved when the store was written.
    _trip(ledger, 2, gain=-0.50)
    stored = json.loads(path.read_text())
    stored["resolved"].append(_resolved(
        f"entry|2026-09-18|{OCC}:buy:2|1|1.96#0", 2))
    path.write_text(json.dumps(stored))

    again = LearningLoop(path=path, conn=ledger)
    again.load()
    rows = again.last_restatement["restated"]
    assert [r["path"] for r in rows] == ["mean_reversion"]
    assert rows[0]["was"] == measured and rows[0]["now"] != measured
    assert (again.calibration.path_performance["mean_reversion"]
            ["net_discredited"] == 710.17)
