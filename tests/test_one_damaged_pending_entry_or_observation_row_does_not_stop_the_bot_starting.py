"""One damaged row in lessons.json must not crash-loop the service.

BLIND-RUN-BCD-W3, survivor 10. `LearningLoop.load` runs inside `build()`, and
`build()` runs unguarded at startup, so a raise here dies before the process is
up and KeepAlive relaunches it into the same crash. The `.bak` fallback does
not help: it fires on a file that will not PARSE, and a file with one bad row
inside it parses perfectly.

`resolved` rows were already guarded per row. The three sections beside it
were not, and the audit's probe raised on each:

    pending row missing 'direction'   -> KeyError 'direction'
    entry row missing 'at'            -> KeyError 'at'
    observation with at='nope'        -> ValueError Invalid isoformat string
    top level is a list               -> AttributeError 'list' has no 'get'

A skipped row must not become a deleted row either: local disk is the primary
store, so every row `load` cannot read is written back verbatim by `save`.
"""
from __future__ import annotations

import datetime as dt
import json

from tbot.learning.loop import LearningLoop

T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"


def _good_pending(did="good"):
    return {"decision_id": did, "made_at": T0.isoformat(), "direction": "up",
            "confidence": 0.6, "event_class": "structural",
            "sources": ["chart"], "occ_symbol": OCC, "capability_level": "L4",
            "resolve_after": (T0 + dt.timedelta(hours=1)).isoformat(),
            "carried_by": "chart", "venue": "webull"}


def _good_entry():
    return {"price": 2.0, "spot": 400.0, "at": T0.isoformat(),
            "confidence": 0.6, "occ": OCC, "quantity": 1, "friction": 5.0,
            "realised_at_entry": 0.0, "pool_lots": 1, "fees_at_entry": 0.0,
            "greeks": {}}


def _good_observation():
    return {"at": T0.isoformat(), "event_class": "structural", "move": 0.01,
            "horizon_minutes": 60, "observed": True, "traded": True,
            "note": "fine"}


def _file(tmp_path, **sections):
    body = {"resolved": [], "observations": [], "pending": [], "entry": {},
            "attributed": {}}
    body.update(sections)
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps(body))
    return path


def test_a_pending_row_missing_a_key_does_not_stop_the_bot_starting(tmp_path):
    bad = {k: v for k, v in _good_pending("bad").items() if k != "direction"}
    path = _file(tmp_path, pending=[bad, _good_pending()],
                 entry={"good": _good_entry()})
    lp = LearningLoop(path=path)
    lp.load()                                     # must not raise
    assert "good" in lp.reflections.pending, "the good row went with the bad"
    assert "bad" not in lp.reflections.pending

    # Skipped, not deleted: the next save writes it back exactly as it was.
    assert lp.save()
    written = json.loads(path.read_text())
    assert bad in written["pending"], "a row load could not read was erased"
    assert any(r["decision_id"] == "good" for r in written["pending"])


def test_an_entry_row_missing_its_timestamp_does_not_stop_the_bot_starting(
        tmp_path):
    bad = {k: v for k, v in _good_entry().items() if k != "at"}
    path = _file(tmp_path, pending=[_good_pending()],
                 entry={"good": _good_entry(), "bad": bad})
    lp = LearningLoop(path=path)
    lp.load()                                     # must not raise
    assert "good" in lp._entry and "bad" not in lp._entry

    assert lp.save()
    written = json.loads(path.read_text())
    assert written["entry"]["bad"] == bad
    assert written["entry"]["good"]["at"] == T0.isoformat()


def test_an_observation_with_a_bad_timestamp_does_not_stop_the_bot_starting(
        tmp_path):
    bad = {**_good_observation(), "at": "nope"}
    path = _file(tmp_path, observations=[bad, _good_observation()])
    lp = LearningLoop(path=path)
    lp.load()                                     # must not raise
    assert len(lp.precedent.observations) == 1

    assert lp.save()
    written = json.loads(path.read_text())
    assert bad in written["observations"]
    assert len(written["observations"]) == 2


def test_a_lessons_file_whose_top_level_is_not_an_object_falls_back_to_the_bak(
        tmp_path):
    path = tmp_path / "lessons.json"
    path.write_text("[]")
    good = {"resolved": [], "observations": [_good_observation()],
            "pending": [_good_pending()], "entry": {"good": _good_entry()},
            "attributed": {}}
    path.with_name("lessons.json.bak").write_text(json.dumps(good))
    lp = LearningLoop(path=path)
    lp.load()                                     # must not raise
    assert "good" in lp.reflections.pending, "the .bak was never consulted"


def test_a_well_formed_file_still_restores_every_row(tmp_path):
    """The other direction: the guard must not cost a single good row."""
    path = _file(tmp_path, pending=[_good_pending()],
                 entry={"good": _good_entry()},
                 observations=[_good_observation()],
                 attributed={OCC: {"realised": 12.0, "fees": 0.1}})
    lp = LearningLoop(path=path)
    lp.load()
    assert list(lp.reflections.pending) == ["good"]
    assert lp._entry["good"]["at"] == T0
    assert len(lp.precedent.observations) == 1
    assert lp._attributed[OCC] == {"realised": 12.0, "fees": 0.1}
    assert lp.save()
    again = LearningLoop(path=path)
    again.load()
    assert list(again.reflections.pending) == ["good"]
    written = json.loads(path.read_text())
    assert "unparsed_sections" not in written, \
        "a clean file grew a section for damage that never happened"
