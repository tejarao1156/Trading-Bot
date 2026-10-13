"""A defect fixed on 24 Sep was still reported as live on 13 Oct.

`/api/learning` said "2 name(s) reached the source bucket that are not sources
and were refused (opening_drive, signal_desk)". Those are 28 lessons resolved
9 to 24 Sep, written by the writer that commit 6f62831 fixed (committed 24 Sep
22:43 CDT). All 30 of 30 lessons since 25 Sep carry `sources=()`. The refusal
could never clear, because `calibrate` re-reads every lesson ever written, so
the alarm described history rather than the writer -- and a real regression of
the writer would have been hidden in the same noise.

The fix is to say which lessons predate the fix, not to silence the alarm:

* a lesson resolved BEFORE `SOURCE_WRITER_FIXED_AT` that carries a strategy
  name is counted apart, as legacy, and reported plainly;
* a lesson resolved AT OR AFTER it that carries one still raises the alarm;
* neither is ever learned from -- the name still never moves a source weight.

Reporting only. No weight, floor, order, size or limit moves.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import replace
from zoneinfo import ZoneInfo

import pytest

from tbot.data.news import SOURCE_RELIABILITY
from tbot.learning.calibration import (
    MIN_SOURCE_SAMPLE,
    SOURCE_WRITER_FIXED_AT,
    Calibration,
    calibrate,
)
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection

ET = ZoneInfo("America/New_York")
NOW = dt.datetime(2026, 10, 13, 5, 0, tzinfo=dt.UTC)
# 9 Sep .. 24 Sep: before the writer fix reached the running process.
LEGACY_START = dt.datetime(2026, 9, 10, 14, 0, tzinfo=dt.UTC)
POST_FIX = dt.datetime(2026, 10, 2, 15, 0, tzinfo=dt.UTC)
SENTENCE = "28 lessons predate the writer fix, not counted as a live defect"


def _lesson(i: int, *, at: dt.datetime, sources: tuple[str, ...],
            win: bool = True, path: str = "opening_drive") -> Reflection:
    return Reflection(
        decision_id=f"d{i}", resolved_at=at, direction="up",
        event_class="opening_drive", sources=sources,
        outcome=Outcome(realised_pnl=40.0 if win else -40.0, friction=8.0,
                        fees=0.5, holding_s=3600.0),
        lesson="", carried_by=path, venue="webull")


def _legacy_history() -> list[Reflection]:
    """The live shape: 24 opening_drive + 4 signal_desk lessons, all filed by
    the pre-fix writer, every one resolved before the cutoff."""
    rows = []
    for i in range(28):
        name = "opening_drive" if i < 24 else "signal_desk"
        rows.append(_lesson(i, at=LEGACY_START + dt.timedelta(hours=12 * i),
                            sources=(name,), win=(i % 3 == 0)))
    assert max(r.resolved_at for r in rows) < SOURCE_WRITER_FIXED_AT
    return rows


def _recalibrate(rows: list[Reflection]) -> Calibration:
    """Through the one production caller, not around it."""
    lp = LearningLoop(horizon_min=60)
    lp.reflections.resolved.extend(rows)
    cal = lp.recalibrate(NOW, band_floors={},
                         source_weights=dict(SOURCE_RELIABILITY),
                         class_direction={})
    assert cal is not None
    return cal


# ------------------------------------------------------------------ the defect
def test_28_pre_fix_lessons_are_legacy_not_a_refusal():
    cal = _recalibrate(_legacy_history())

    assert cal.refused_sources == {}, (
        "28 lessons filed by a writer fixed on 24 Sep were reported as a "
        f"live defect: {cal.refused_sources}")
    assert cal.legacy_sources == {"opening_drive": 24, "signal_desk": 4}
    assert cal.legacy_lessons == 28
    s = cal.summary()
    assert SENTENCE in s, s
    assert "reached the source bucket" not in s, (
        "the alarm wording is for a LIVE defect; history must not use it")


def test_a_strategy_name_filed_after_the_fix_is_still_refused_loudly():
    """The guard must not be a blanket silence. A lesson resolved after the
    cutoff that carries a strategy name means the WRITER regressed, and that
    is exactly what the alarm exists to say -- beside the legacy history,
    which must not hide it."""
    rows = [*_legacy_history(),
            _lesson(900, at=POST_FIX, sources=("opening_drive",))]
    cal = _recalibrate(rows)

    assert cal.refused_sources == {"opening_drive": 1}, (
        "a post-fix strategy name did not raise the alarm: the legacy guard "
        "has become a blanket silence")
    assert cal.legacy_sources == {"opening_drive": 24, "signal_desk": 4}
    s = cal.summary()
    assert "1 name(s) reached the source bucket" in s
    assert SENTENCE in s, "the history is still reported, beside the alarm"


def test_only_post_fix_lessons_alarm_when_no_history_exists():
    cal = _recalibrate([_lesson(1, at=POST_FIX, sources=("signal_desk",))])
    assert cal.refused_sources == {"signal_desk": 1}
    assert cal.legacy_sources == {}
    assert cal.legacy_lessons == 0
    assert "predate the writer fix" not in cal.summary()


def test_without_legacy_before_every_unknown_name_is_refused_as_before():
    """The default keeps every existing caller and test byte-identical."""
    cal = calibrate(_legacy_history(), prior_band_floors={},
                    prior_source_weights=dict(SOURCE_RELIABILITY),
                    prior_class_direction={}, now=NOW)
    assert cal.refused_sources == {"opening_drive": 24, "signal_desk": 4}
    assert cal.legacy_sources == {}
    assert cal.legacy_lessons == 0


def test_calibrate_given_the_cutoff_partitions_by_resolved_at():
    cal = calibrate([*_legacy_history(),
                     _lesson(900, at=POST_FIX, sources=("opening_drive",))],
                    prior_band_floors={},
                    prior_source_weights=dict(SOURCE_RELIABILITY),
                    prior_class_direction={}, now=NOW,
                    legacy_before=SOURCE_WRITER_FIXED_AT)
    assert cal.refused_sources == {"opening_drive": 1}
    assert cal.legacy_sources == {"opening_drive": 24, "signal_desk": 4}


def test_recalibrate_tells_the_calibrator_which_lessons_predate_the_fix():
    """The "built, tested and never called" shape: the partition exists in
    `calibrate`, and the one production caller must actually pass the cutoff.
    Called through `recalibrate`, which is what `Application._learn` calls."""
    import inspect

    from tbot.learning import loop as loop_mod

    src = inspect.getsource(loop_mod.LearningLoop.recalibrate)
    assert "legacy_before=SOURCE_WRITER_FIXED_AT" in src, (
        "recalibrate never passes the cutoff, so the partition is dead code")
    cal = _recalibrate(_legacy_history())
    assert cal.legacy_sources, "recalibrate produced no legacy partition"


# ------------------------------------------------------------ the boundary
def test_the_cutoff_instant_is_the_fixed_era_and_one_second_before_is_legacy():
    """25 Sep 00:00 ET is 04:00Z. Compared as aware instants, so a lesson
    stamped in any zone lands on the right side of it."""
    assert SOURCE_WRITER_FIXED_AT.utcoffset() == dt.timedelta(0)
    before_et = dt.datetime(2026, 9, 24, 23, 59, 59, tzinfo=ET)
    at_et = dt.datetime(2026, 9, 25, 0, 0, 0, tzinfo=ET)
    assert before_et.astimezone(dt.UTC) < SOURCE_WRITER_FIXED_AT <= \
        at_et.astimezone(dt.UTC)

    cal = calibrate(
        [_lesson(1, at=before_et, sources=("opening_drive",)),
         _lesson(2, at=at_et, sources=("signal_desk",))],
        prior_band_floors={}, prior_source_weights=dict(SOURCE_RELIABILITY),
        prior_class_direction={}, now=NOW,
        legacy_before=SOURCE_WRITER_FIXED_AT)

    assert cal.legacy_sources == {"opening_drive": 1}
    assert cal.refused_sources == {"signal_desk": 1}


def test_a_naive_resolved_at_is_never_called_legacy_and_never_raises():
    """A naive datetime is an error, not a default-to-UTC. It cannot be placed
    before the cutoff, so it keeps the alarm up; and one such row must not
    stop `calibrate` for every other lesson (a cycle never raises)."""
    naive = dt.datetime(2026, 9, 12, 14, 0)           # no zone at all
    assert naive.tzinfo is None
    # `venue=None` keeps this row out of a path's graded tier, so the one
    # unrelated place a naive `resolved_at` raises (`_independent`, which
    # sorts the graded rows) is not what this test is about.
    stray = replace(_lesson(1, at=naive, sources=("opening_drive",)),
                    venue=None)
    rows = [stray, _lesson(2, at=LEGACY_START, sources=("opening_drive",))]
    cal = calibrate(rows, prior_band_floors={},
                    prior_source_weights=dict(SOURCE_RELIABILITY),
                    prior_class_direction={}, now=NOW,
                    legacy_before=SOURCE_WRITER_FIXED_AT)
    assert cal.refused_sources == {"opening_drive": 1}
    assert cal.legacy_sources == {"opening_drive": 1}


def test_a_naive_cutoff_is_refused_not_assumed_utc():
    with pytest.raises(ValueError):
        calibrate([], prior_band_floors={}, prior_source_weights={},
                  prior_class_direction={}, now=NOW,
                  legacy_before=dt.datetime(2026, 9, 25, 4, 0))


def test_a_lesson_filed_under_several_legacy_names_is_one_lesson():
    """The pre-fix desk writer filed the five confidence-factor names on one
    lesson. Counted per name that is five filings; the sentence says lessons,
    so it must say one."""
    five = ("chart", "data", "flow", "news", "precedent")
    cal = calibrate([_lesson(1, at=LEGACY_START, sources=five)],
                    prior_band_floors={},
                    prior_source_weights=dict(SOURCE_RELIABILITY),
                    prior_class_direction={}, now=NOW,
                    legacy_before=SOURCE_WRITER_FIXED_AT)
    assert set(cal.legacy_sources) == set(five)
    assert cal.legacy_lessons == 1
    assert "1 lesson predates the writer fix, not counted as a live defect" \
        in cal.summary()


# ----------------------------------------------------- nothing is learned
@pytest.mark.parametrize("start, bucket", [
    (LEGACY_START, "legacy_sources"),
    (POST_FIX, "refused_sources"),
])
def test_a_legacy_or_refused_name_never_moves_a_source_weight(start, bucket):
    """Legacy is a REPORTING bucket. At or past the sample floor, with every
    lesson a winner (a hit rate of 100% against a 0.30 default would move a
    weight by 0.23 if the name were learned from), a name that is not a source
    must not produce a weight, an adjustment, or a `learning` flag -- on
    either side of the cutoff. Winners on purpose: a mixed record can land
    inside the 0.02 move threshold and let a learned-from-a-name defect
    survive, which is exactly what the first version of this test did."""
    n = MIN_SOURCE_SAMPLE + 6
    rows = [_lesson(i, at=start + dt.timedelta(hours=i),
                    sources=("opening_drive",), win=True)
            for i in range(n)]
    cal = _recalibrate(rows)

    assert cal.source_weights == dict(SOURCE_RELIABILITY)
    assert not [a for a in cal.adjustments if a.key.startswith("source:")]
    assert not cal.is_learning
    assert getattr(cal, bucket) == {"opening_drive": n}


def test_a_real_source_is_still_learned_beside_legacy_history():
    rows = _legacy_history() + [
        _lesson(2000 + i, at=POST_FIX + dt.timedelta(hours=i),
                sources=("electrek",), win=False, path="news")
        for i in range(MIN_SOURCE_SAMPLE)]
    cal = _recalibrate(rows)
    assert cal.source_weights["electrek"] < SOURCE_RELIABILITY["electrek"]
    assert cal.legacy_sources == {"opening_drive": 24, "signal_desk": 4}
    assert cal.refused_sources == {}


# ----------------------------------------------------------- the restart
def test_legacy_sources_survive_a_restart_and_an_old_file_loads(tmp_path):
    cal = _recalibrate(_legacy_history())
    again = Calibration.from_dict(json.loads(json.dumps(cal.as_dict())))
    assert again.legacy_sources == {"opening_drive": 24, "signal_desk": 4}
    assert again.legacy_lessons == 28
    assert again.summary() == cal.summary()

    f = tmp_path / "calibration.json"
    cal.save(f)
    assert Calibration.load(f).legacy_sources == cal.legacy_sources

    # A file written before the field existed: absent, null, or the wrong
    # shape must each load as "no legacy", never raise out of `build()`.
    old = cal.as_dict()
    for bad in (None, [], "x", 7):
        loaded = Calibration.from_dict({**old, "legacy_sources": bad})
        assert loaded.legacy_sources == {}, bad
    for bad in (None, [], "x", {}, -3):
        loaded = Calibration.from_dict({**old, "legacy_lessons": bad})
        assert loaded.legacy_lessons == 0, bad
    del old["legacy_sources"], old["legacy_lessons"]
    assert Calibration.from_dict(old).legacy_sources == {}


def _lessons_file(tmp_path, rows: list[Reflection], calibration: dict):
    """A lessons.json as the PRE-FIX build wrote it: refusals only."""
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [{"decision_id": r.decision_id,
                      "resolved_at": r.resolved_at.isoformat(),
                      "direction": r.direction, "event_class": r.event_class,
                      "sources": list(r.sources), "lesson": "",
                      "impaired": False, "provisional": False,
                      "carried_by": r.carried_by, "venue": r.venue,
                      "outcome": {"realised_pnl": r.outcome.realised_pnl,
                                  "friction": r.outcome.friction,
                                  "fees": r.outcome.fees,
                                  "holding_s": r.outcome.holding_s,
                                  "benchmark_move": None}} for r in rows],
        "observations": [], "pending": [], "entry": {}, "attributed": {},
        "calibration": calibration}))
    return path


def _prefix_calibration(refused: dict[str, int], n: int) -> dict:
    return {"band_floors": {}, "source_weights": dict(SOURCE_RELIABILITY),
            "class_direction": {}, "path_performance": {},
            "model_error_abs": None, "adjustments": [],
            "updated_at": NOW.isoformat(), "observations": n,
            "refused_sources": refused}


def test_a_restart_restates_an_alarm_that_only_history_caused(tmp_path):
    """The stored calibration is restored verbatim and served until a lesson
    next resolves -- and in an ordinary session, or across the 19 to 21 Oct
    blackout, none does. Without this the merged fix would still show the old
    alarm after the restart, which is the same defect with a new commit."""
    rows = _legacy_history()
    path = _lessons_file(tmp_path, rows, _prefix_calibration(
        {"opening_drive": 24, "signal_desk": 4}, 28))

    lp = LearningLoop(path=path)
    lp.load()

    cal = lp.calibration
    assert cal is not None
    assert cal.refused_sources == {}, (
        "the pre-fix alarm survived the restart: it is served until the next "
        "lesson resolves")
    assert cal.legacy_sources == {"opening_drive": 24, "signal_desk": 4}
    assert SENTENCE in cal.summary()


def test_a_restart_keeps_the_alarm_for_a_post_fix_strategy_name(tmp_path):
    rows = [*_legacy_history(),
            _lesson(900, at=POST_FIX, sources=("opening_drive",))]
    path = _lessons_file(tmp_path, rows, _prefix_calibration(
        {"opening_drive": 25, "signal_desk": 4}, 29))

    lp = LearningLoop(path=path)
    lp.load()

    assert lp.calibration.refused_sources == {"opening_drive": 1}
    assert lp.calibration.legacy_sources == {"opening_drive": 24,
                                             "signal_desk": 4}


def test_a_restart_never_clears_an_alarm_it_cannot_account_for(tmp_path):
    """If the lessons visible at boot do not add up to the stored count (a
    row that failed to parse is kept verbatim, not loaded), the stored figure
    is left exactly as it was. Missing data must never become a clean bill."""
    rows = _legacy_history()[:20]                       # 8 of 28 not visible
    path = _lessons_file(tmp_path, rows, _prefix_calibration(
        {"opening_drive": 24, "signal_desk": 4}, 28))

    lp = LearningLoop(path=path)
    lp.load()

    assert lp.calibration.refused_sources == {"opening_drive": 24,
                                              "signal_desk": 4}
    assert lp.calibration.legacy_sources == {}


def test_the_restatement_is_idempotent_across_two_restarts(tmp_path):
    rows = _legacy_history()
    path = _lessons_file(tmp_path, rows, _prefix_calibration(
        {"opening_drive": 24, "signal_desk": 4}, 28))
    first = LearningLoop(path=path)
    first.load()
    assert first.save()

    second = LearningLoop(path=path)
    second.load()
    assert second.calibration.refused_sources == {}
    assert second.calibration.legacy_sources == {"opening_drive": 24,
                                                 "signal_desk": 4}
    assert second.calibration.legacy_lessons == 28


def test_a_restart_that_restates_says_so_in_the_log(tmp_path, caplog):
    path = _lessons_file(tmp_path, _legacy_history(), _prefix_calibration(
        {"opening_drive": 24, "signal_desk": 4}, 28))
    with caplog.at_level(logging.INFO, logger="tbot.learning.loop"):
        LearningLoop(path=path).load()
    assert any("legacy" in m.lower() and "writer fix" in m.lower()
               for m in caplog.messages), caplog.messages


# --------------------------------------------------------------- the reader
def test_the_legacy_sentence_reaches_the_api_and_the_page(tmp_path):
    """The reader. `legacy_sources` is a persisted field; the operator reads
    it as part of `summary`, which `/api/learning` already serves and
    `learningPanelHtml` already draws. No new served key exists, so the
    endpoint-reader guard cannot catch a dead field -- this does."""
    pytest.importorskip("fastapi.testclient")
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    lp = LearningLoop(path=_lessons_file(
        tmp_path, _legacy_history(), _prefix_calibration(
            {"opening_drive": 24, "signal_desk": 4}, 28)))
    lp.load()
    state = DashboardState(config={"capital": 1000.0})
    state.learning_loop = lp
    state.calibration = lp.calibration

    body = TestClient(create_app(state)).get("/api/learning").json()
    assert SENTENCE in body["summary"], body["summary"]
    assert "reached the source bucket" not in body["summary"]

    from test_dashboard_render import _node_eval, script_source

    assert "lr.summary" in script_source()
    html = _node_eval(["learningPanelHtml", "esc"],
                      "learningPanelHtml(" + json.dumps(body) + ")")
    assert SENTENCE in html, "the page does not draw the legacy sentence"
