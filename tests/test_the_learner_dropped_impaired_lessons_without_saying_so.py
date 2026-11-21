"""LEARN-1 (gap hunt, 20 Nov 2026), named after the mistake: ``calibrate`` keeps only lessons that
are ``usable_for_learning`` (not impaired, not provisional) and said nothing about the rest. On the
live record 13 of 29 real ``long_term`` lessons were ``impaired`` (every lot open at 16:00 is
stamped by the capability ladder's L0 "market closed"), the path row read ``lots`` 16, ``set_aside``
0, ``needs`` 21, and no counter named the cut: a reader saw 16 lots and could not tell that 29 had
been recorded.

Each ``path_performance`` row now says ``lessons`` (every resolved lesson of the path),
``impaired`` (how many of them were dropped as degraded) and ``impaired_net`` (what those made,
from the ledger, or ``None`` when any of them has no round trip: unknown is not zero, and a
partial sum is worse). Record only: no lesson is read differently, nothing is learned from the
dropped ones, no threshold moves.
"""
import datetime as dt

import pytest

from tbot.learning.calibration import annotate_dropped, calibrate, grade_paths
from tbot.learning.reflection import Outcome, Reflection

NOW = dt.datetime(2026, 11, 20, 20, 0, tzinfo=dt.UTC)


def _lesson(n, *, path="long_term", impaired=False, provisional=False, venue="webull"):
    return Reflection(
        decision_id=f"entry|2026-11-{10 + n:02d}|TSLA261218P00305000:buy:1|1|{n}.00#0",
        resolved_at=NOW - dt.timedelta(days=n), direction="down", event_class="STRUCTURAL",
        sources=("long_term",), venue=venue,
        outcome=Outcome(realised_pnl=10.0, friction=6.0, fees=0.5, holding_s=3600.0,
                        benchmark_move=0.01),
        lesson="", impaired=impaired, provisional=provisional, carried_by=path)


def _call(rows, ledger=None):
    return calibrate(rows, prior_band_floors={}, prior_source_weights={},
                     prior_class_direction={}, now=NOW, round_trip_net=ledger)


def _book(impaired=3, used=4, other_path=2):
    rows = ([_lesson(i, impaired=True) for i in range(impaired)]
            + [_lesson(100 + i) for i in range(used)]
            + [_lesson(200 + i, path="opening_drive") for i in range(other_path)])
    ledger = {r.decision_id: 5.0 for r in rows}
    return rows, ledger


def test_the_learner_dropped_impaired_lessons_without_saying_so():
    rows, ledger = _book()
    row = _call(rows, ledger).path_performance["long_term"]
    assert row["lessons"] == 7, "every resolved lesson of the path"
    assert row["impaired"] == 3, "the lessons dropped as degraded"
    assert row["lots"] == 4, "and the lessons used: nothing about the used ones moved"
    assert row["lessons"] == row["impaired"] + row["lots"] + row["set_aside"]
    assert row["impaired_net"] == pytest.approx(15.0)


def test_the_counts_are_each_paths_own():
    rows, ledger = _book()
    cal = _call(rows, ledger)
    assert cal.path_performance["opening_drive"]["impaired"] == 0
    assert cal.path_performance["opening_drive"]["lessons"] == 2
    assert cal.path_performance["opening_drive"]["impaired_net"] == 0.0


def test_an_impaired_lesson_with_no_round_trip_made_a_partial_net():
    rows, ledger = _book()
    del ledger[rows[0].decision_id]                     # one impaired lesson has no round trip
    row = _call(rows, ledger).path_performance["long_term"]
    assert row["impaired"] == 3
    assert row["impaired_net"] is None, "a partial sum looks like a measurement of the whole"


def test_no_ledger_means_an_unknown_impaired_net_not_zero():
    rows, _ = _book()
    row = _call(rows, None).path_performance["long_term"]
    assert row["impaired"] == 3
    assert row["impaired_net"] is None


def test_a_provisional_lesson_is_not_called_impaired():
    rows, ledger = _book(impaired=0)
    rows.append(_lesson(50, provisional=True))
    ledger[rows[-1].decision_id] = 1.0
    row = _call(rows, ledger).path_performance["long_term"]
    assert row["impaired"] == 0
    assert row["lessons"] == 5


def test_dropping_the_impaired_lessons_changed_what_the_learner_graded():
    """The counters are record only: the graded sample is exactly what it was without them."""
    rows, ledger = _book()
    with_impaired = _call(rows, ledger).path_performance["long_term"]
    without = _call([r for r in rows if not r.impaired], ledger).path_performance["long_term"]
    for key in ("n", "wins", "lots", "net_after_costs", "net_source", "verdict", "needs"):
        assert with_impaired[key] == without[key], key


def test_grade_paths_alone_keeps_its_old_keys():
    """``grade_paths`` is handed usable lessons only and cannot count what it never saw: its
    rows carry no annotation. The two callers add it from the full list (``annotate``)."""
    rows, ledger = _book()
    usable = [r for r in rows if r.usable_for_learning]
    entries = grade_paths(usable, round_trip_net=ledger)
    assert "impaired" not in entries["long_term"] and "lessons" not in entries["long_term"]
    annotate_dropped(entries, rows, round_trip_net=ledger)
    assert entries["long_term"]["impaired"] == 3


def test_a_path_with_only_impaired_lessons_has_no_row_to_carry_the_count():
    """Stated limit: a path whose every lesson was dropped has no graded evidence and so no
    ``path_performance`` row (unchanged). The count is on the rows that exist."""
    rows = [_lesson(i, impaired=True) for i in range(3)]
    assert "long_term" not in _call(rows, {r.decision_id: 1.0 for r in rows}).path_performance



# ------------------------------------------- the record at rest (restate_path_performance at boot)
def test_a_row_written_before_the_counters_was_restated_to_itself(tmp_path):
    """The boot restatement compares a fresh row with the stored one field for field; a stored
    row from before LEARN-1 has no counters, so the fresh row looked changed and every path was
    "restated" to its own value (a ``net_correction`` whose ``was`` equals its ``now``: the
    BLIND-RUN-BCD-W3 survivor 13 defect). The counters are brought up to date WITHOUT a
    restatement."""
    import json

    from tbot.learning.calibration import DROPPED_KEYS
    from tbot.learning.loop import LearningLoop
    from tbot.storage.db import connect, migrate
    from tests.test_readiness_reads_the_ledger import FEES, OCC, _fill

    base = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    ledger = connect(tmp_path / "tbot.sqlite3")
    migrate(ledger)
    did = f"entry|2026-09-18|{OCC}:buy:1|1|1.96#0"
    did_degraded = f"entry|2026-09-18|{OCC}:buy:1|1|2.10#0"
    _fill(ledger, occ=OCC, key=did, qty=1, price=1.96, at=base, venue="webull")
    _fill(ledger, occ=OCC, key="exit|0", qty=-1, price=2.75,
          at=base + dt.timedelta(hours=1), venue="webull")

    def lesson(d, impaired):
        return {"decision_id": d, "resolved_at": (base + dt.timedelta(hours=2)).isoformat(),
                "direction": "up", "event_class": "STRUCTURAL", "sources": ["chart"],
                "lesson": "", "impaired": impaired, "provisional": False,
                "carried_by": "mean_reversion", "venue": "webull",
                "outcome": {"realised_pnl": 79.0, "friction": 6.0, "fees": FEES * 2,
                            "holding_s": 3600.0, "benchmark_move": 0.01}}

    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [lesson(did, False), lesson(did_degraded, True)],
        "observations": [], "pending": [], "entry": {}, "attributed": {},
        "calibration": {
            "band_floors": {}, "source_weights": {}, "class_direction": {},
            "path_performance": {"mean_reversion": {"n": 1, "wins": 1, "net_after_costs": 710.17,
                                                    "priced": 1, "verdict": "insufficient",
                                                    "needs": 29}},
            "model_error_abs": None, "adjustments": [], "updated_at": base.isoformat(),
            "observations": 1, "refused_sources": {}}}))
    loop = LearningLoop(path=path, conn=ledger)
    loop.load()                                  # the first restatement: the stale 710.17 is real
    row = loop.calibration.path_performance["mean_reversion"]
    assert row["impaired"] == 1 and row["lessons"] == 2, row

    # Now the shape `recalibrate` wrote before this change: measured, no key, no counters.
    row.pop("net_correction", None)
    for key in DROPPED_KEYS:
        row.pop(key)
    report = loop.restate_path_performance()
    assert report["ran"] is True
    assert report["restated"] == [], "a row was restated to its own value"
    assert report["unchanged"] == ["mean_reversion"]
    assert [row[k] for k in DROPPED_KEYS] == [2, 1, None], (
        "the counters were not brought up to date at boot (impaired_net: the degraded lesson "
        "has no round trip in the ledger, so unknown)")
    ledger.close()
