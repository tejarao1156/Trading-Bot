"""Build group DATA-HOUSEKEEPING, item 6 (LOG-SPLIT-VENUE-SPAM).

``LearningLoop.withhold_cross_venue`` withholds the ENTRY venue of a lesson whose round trip
the ledger says closed somewhere else, so the calibrator files it as split-venue instead of
grading a sell the venue never received. That is correct. It also logged a WARNING each time
it did so, and it runs on every calibration read, every summary and every restatement: the same
six lessons of 21 September were announced 2,724 times between 10:00 and 16:00 on 28 September
and 9,198 times in the log as it stood. The operator's eye learns to skip a warning that is
always there.

The fix is to say it once per ``(decision_id, why)`` per process, and nothing else:

* the rows returned are identical on every call (a withheld lesson is still withheld, with
  ``venue=None``, on the 5,000th call), because the announcement is a log line and not state;
* the per-path counter ``set_aside_split_venue`` still counts the lesson on every read;
* a lesson whose reason CHANGES is announced again (the ledger said something new about it),
  and a different lesson is announced in its own right.
"""
from __future__ import annotations

import logging

import pytest

from tbot.learning import loop as loop_module
from tbot.learning.calibration import SET_ASIDE_SPLIT_VENUE, tier_by_path
from tbot.learning.loop import LearningLoop
from tests.test_a_phantom_close_at_the_simulator_graded_a_webull_entry import (
    DID,
    NOW,
    _lesson,
    _phantom_close,
    ledger,  # noqa: F401  (the fixture)
)

WHY_A = "the exit was booked at the simulator, the entry at webull"
WHY_B = "a foreign sell was booked against its lot first"
LOGGER = loop_module.log.name


@pytest.fixture(autouse=True)
def _a_process_that_has_announced_nothing():
    loop_module._SPLIT_VENUE_ANNOUNCED.clear()
    yield
    loop_module._SPLIT_VENUE_ANNOUNCED.clear()


def _announcements(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == LOGGER and r.levelno == logging.WARNING and "set aside" in r.getMessage()]


def test_a_split_venue_lesson_was_announced_on_every_calibration_read(caplog):
    """The same lesson, withheld a thousand times (a thousand calibration reads), is announced
    once; and the rows it returns are the same every time."""
    lesson = _lesson(DID, venue="webull")
    artifacts = {DID: WHY_A}
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        first = LearningLoop.withhold_cross_venue([lesson], artifacts)
        for _ in range(999):
            again = LearningLoop.withhold_cross_venue([lesson], artifacts)
            assert again == first

    assert len(_announcements(caplog)) == 1, len(_announcements(caplog))
    assert first[0].venue is None and first[0].decision_id == DID
    assert lesson.venue == "webull", "the stored lesson was edited"


def test_the_announcement_still_names_the_lesson_and_the_reason(caplog):
    """Once is not nothing: the one line says which lesson and what the ledger said."""
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        LearningLoop.withhold_cross_venue([_lesson(DID, venue="webull")], {DID: WHY_A})

    (line,) = _announcements(caplog)
    assert DID in line and WHY_A in line and "webull" in line


def test_a_changed_reason_for_a_split_venue_lesson_was_never_announced(caplog):
    """Keyed on the decision alone, a lesson whose reason changes (a different note from the
    ledger) would be silent for the rest of the process. The key is ``(decision_id, why)``."""
    lesson = _lesson(DID, venue="webull")
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        for why in (WHY_A, WHY_A, WHY_B, WHY_B, WHY_A):
            LearningLoop.withhold_cross_venue([lesson], {DID: why})

    lines = _announcements(caplog)
    assert len(lines) == 2, lines
    assert WHY_A in lines[0] and WHY_B in lines[1]


def test_two_split_venue_lessons_shared_one_announcement(caplog):
    """The six lessons of the 21st are six lessons: each is announced once, in the same pass,
    and none is hidden by another's line."""
    dids = [f"{DID}-{i}" for i in range(6)]
    lessons = [_lesson(d, venue="webull") for d in dids]
    artifacts = dict.fromkeys(dids, WHY_A)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        for _ in range(50):
            out = LearningLoop.withhold_cross_venue(lessons, artifacts)

    assert all(r.venue is None for r in out)
    lines = _announcements(caplog)
    assert len(lines) == 6 and all(any(d in line for line in lines) for d in dids)


def test_the_split_venue_counter_stopped_counting_once_the_announcement_did(ledger):  # noqa: F811
    """What stops is the log line, not the measurement: on every read the withheld lesson still
    lands in ``set_aside_split_venue`` and still grades nothing."""
    _phantom_close(ledger)
    lessons = [_lesson(DID, venue="webull")]
    for read in range(5):
        withheld = LearningLoop.withhold_cross_venue(
            lessons, LearningLoop.cross_venue_artifacts(ledger))
        buckets = tier_by_path(
            withheld, venue_of=LearningLoop.recorded_venues(ledger),
            ledger_tier_of=LearningLoop.ledger_tiers(ledger))

        assert buckets["opening_drive"][SET_ASIDE_SPLIT_VENUE] == 1, read
        assert buckets["opening_drive"]["graded"] == [], read


def test_the_calibration_read_the_loop_runs_announced_a_split_venue_lesson_every_time(
    ledger, caplog,  # noqa: F811
):
    """Through the loop's own readers, not the helper alone: ``recalibrate`` and ``summary``
    both withhold, every cycle, and between them announce the lesson once."""
    _phantom_close(ledger)
    loop = LearningLoop(conn=ledger)
    loop.reflections.resolved.append(_lesson(DID, venue="webull"))
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        for _ in range(4):
            loop.recalibrate(NOW, band_floors={}, source_weights={}, class_direction={},
                             conn=ledger)
            loop.summary()

    assert len(_announcements(caplog)) == 1, _announcements(caplog)
    assert loop.reflections.resolved[0].venue == "webull"
