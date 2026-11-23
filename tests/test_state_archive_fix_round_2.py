"""LEARNING-ARCHIVE, fix round 2 (23 Nov 2026): the notes of the independent verifier (``VERIFY-1.md``), each as a test that fails before its fix.

V-1 (the money path) the boot restore deferred to a ``lessons.json.bak`` that was newer than the archive without looking at it: a shorter,
mark-less ``.bak`` (a hand copy put in place, or two wrong saves and then a damaged working file) gave ``opening_drive`` its prior 0.55 over the
0.33 bar while the archive held the good version. V-2 a boot restore that raised set no lock flag. V-4 ``forget lessons.json`` was reported as
"every archived version failed its checks"."""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import pytest

from tbot.app import build
from tbot.learning.state_archive_boot import report_learning_archive
from tbot.ops import state_archive as sa
from tbot.ops.state_archive import LESSONS, RestoreItem, RestoreReport, StateArchive
from tests.test_drive_lock_loop import _loop, _recalibrate
from tests.test_state_archive_boot import env, gate, seed_lessons
from tests.test_state_archive_core import at, lessons_bytes, make, manifest, seed

LEDGER_FILLS = (97, ["opening_drive"])


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return d


def _newer(path: Path, seconds: float = 3600.0) -> None:
    os.utime(path, (time.time() + seconds, time.time() + seconds))


# ------------------------------------------------------------------ V-1: a .bak the restore defers to is checked first
def test_a_shorter_markless_bak_newer_than_the_archive_was_left_to_the_loader_with_no_flag(data):
    """The verifier's test (VERIFY-1, row V1), kept as it was written, plus what the fix must do."""
    seed(data, 3, 4, 5)                                            # the archive holds 5 resolved lessons and the drive mark
    bak = data / "lessons.json.bak"
    bak.write_bytes(lessons_bytes(2, mark=False))                   # an older, shorter copy with no mark, put in place by hand
    _newer(bak)
    report = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(30))
    actions = [i.action for i in report.items]
    assert report.lock_cause, f"the archive deferred to a .bak shorter than its own newest version and set no lock flag: {actions}"
    assert "lessons.json.bak" in report.lock_cause and "2 resolved lessons" in report.lock_cause and "5" in report.lock_cause
    assert "left_to_bak" not in actions, "the loader was still told to read the short backup"
    assert actions == ["bak_behind_archive", "restored"], actions
    assert (data / LESSONS).read_bytes() == lessons_bytes(5), "the newest good version was not put back in front of the short backup"
    assert report.lessons_restored
    assert bak.read_bytes() == lessons_bytes(2, mark=False), "the backup was changed: it is evidence, the restore only reads it"
    kept = [m for m in manifest(make(data)) if m["kind"] == "quarantine" and m.get("reason") == "bak_shorter_than_archive"]
    assert len(kept) == 1, "the short backup was not kept in the locked quarantine before the next save overwrote it"


def test_a_bak_without_the_drive_mark_the_archive_holds_was_left_to_the_loader(data):
    """A backup that is NOT shorter but lacks the judged mark the archive holds: the drive would read its prior. Not trusted."""
    seed(data, 3, 4, 5)
    bak = data / "lessons.json.bak"
    bak.write_bytes(lessons_bytes(7, mark=False))
    _newer(bak)
    report = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(30))
    assert report.lock_cause and "opening_drive" in report.lock_cause and "mark" in report.lock_cause, report.lock_cause
    assert [i.action for i in report.items] == ["bak_behind_archive", "restored"]
    assert (data / LESSONS).read_bytes() == lessons_bytes(5)


def test_a_backup_shorter_by_one_lesson_was_left_to_the_loader(data):
    """The boundary (the verifier's mutants R7b and AN1 found the floor unpinned at "one lesson short"): one lesson short is short; the
    same count with the mark is today's deferral."""
    seed(data, 3, 4, 5)
    bak = data / "lessons.json.bak"
    bak.write_bytes(lessons_bytes(4))
    _newer(bak)
    short = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(30))
    assert short.lock_cause and [i.action for i in short.items] == ["bak_behind_archive", "restored"]
    (data / LESSONS).unlink()
    bak.write_bytes(lessons_bytes(5, extra={"newer": True}))       # the same count, the mark kept: a newer save the archive did not take
    _newer(bak, 7200.0)
    level = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(31))
    assert level.lock_cause is None and [i.action for i in level.items] == ["left_to_bak"], "a backup at the floor is not short"
    assert not (data / LESSONS).exists()


def test_a_plan_only_restore_wrote_over_a_short_backup(data):
    """`restore_missing(plan_only=True)` (the CLI's dry run) says what it would do and writes nothing."""
    seed(data, 3, 4, 5)
    bak = data / "lessons.json.bak"
    bak.write_bytes(lessons_bytes(2, mark=False))
    _newer(bak)
    before = make(data).manifest_path.read_bytes()
    report = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(30), plan_only=True)
    assert report.lock_cause and [i.action for i in report.items] == ["bak_behind_archive", "would_restore"]
    assert not (data / LESSONS).exists() and make(data).manifest_path.read_bytes() == before, "a plan wrote"


def test_two_shrunk_saves_and_a_damaged_file_gave_the_drive_its_prior(tmp_path):
    """The path with no person in it (VERIFY-1, V-1): a save that shrinks the file (the archive quarantines it as an anomaly), one more save
    (`_keep_previous` makes that shrunk content the `.bak`, newer than every good version), then a damaged `lessons.json`. The real
    `LearningLoop.save` and two real boots."""
    seed_lessons(tmp_path)                                          # 31 windows, 10 right, the judged mark
    boot_one = build(env(tmp_path))
    assert gate(boot_one) < 0.33, "the premise: the drive is refused"
    boot_one.close()
    wrong = _loop(tmp_path, 3, 1)                                   # a wrong write: 3 lessons, a readable calibration, no mark
    _recalibrate(wrong)
    wrong.archive = StateArchive(tmp_path, flags_enabled=lambda: False, lessons_path=tmp_path / LESSONS)
    assert wrong.save() and wrong.save()
    kinds = [(m["kind"], m.get("reason")) for m in manifest(wrong.archive)]
    assert ("quarantine", "anomaly") in kinds, "the premise: the archive saw the shrunk save as an anomaly"
    _newer(tmp_path / "lessons.json.bak", 2.0)                      # the real flow writes it after the versions; a margin for the clock
    (tmp_path / LESSONS).write_bytes(b'{"resolved": [')             # then the working file is damaged
    boot_two = build(env(tmp_path))
    try:
        assert gate(boot_two) < 0.33, "the drive got its prior back from a shrunk backup while the archive held the good version"
        assert boot_two.learning.lock_unreadable, "the restore set no lock flag"
        assert boot_two.learning.calibration.judged_at_floor["opening_drive"]["n"] == 31
    finally:
        boot_two.close()


def test_the_boot_line_said_nothing_about_a_backup_shorter_than_the_archive(caplog):
    report = RestoreReport(items=[RestoreItem(LESSONS, "bak_behind_archive", "lessons.json.bak holds 2 resolved lessons"),
                                  RestoreItem(LESSONS, "forgotten", "every archived version was set aside by forget"),
                                  RestoreItem(LESSONS, "restore_failed", "the boot restore failed")],
                           lock_cause="held")
    status = {"enabled": True, "names": 1, "versions": 1, "bytes": 10, "newest_lessons_age_s": 1.0, "newest_lessons_reason": "save",
              "locked": "mode", "off_machine": None, "broken": None}
    with caplog.at_level(logging.INFO, logger="tbot.learning.state_archive_boot"):
        report_learning_archive(status, report)
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    for needle in ("2 resolved lessons", "set aside by forget", "the boot restore failed"):
        assert any(needle in e for e in errors), f"no ERROR line names {needle!r}: {errors}"


# ------------------------------------------------------------------ V-4: forget is not a broken archive
def test_a_forgotten_lessons_file_was_reported_as_a_broken_archive(data):
    a = seed(data, 3, 4, 5)
    assert a.forget(LESSONS, apply=True)["applied"]
    report = make(data).restore_missing(lambda: (0, []), now=at(30))
    actions = [i.action for i in report.items]
    assert "no_good_version" not in actions and actions == ["forgotten"], actions
    assert "failed its checks" not in (report.lock_cause or ""), "a deliberate forget was reported as a broken archive"
    assert report.lock_cause and "forget" in report.lock_cause, "the safe direction: the drive stays held"
    assert not (data / LESSONS).exists() and not report.first_start
    # a version captured AFTER the forget is restorable again, and then nothing is said about the forget
    make(data).on_save(LESSONS, lessons_bytes(2, extra={"fresh": 1}), now=at(31))
    again = make(data).restore_missing(lambda: (0, []), now=at(32))
    assert [i.action for i in again.items] == ["restored"] and again.lock_cause is None


def test_a_forgotten_archive_beside_a_good_backup_was_called_unusable(data):
    a = seed(data, 3, 4)
    assert a.forget(LESSONS, apply=True)["applied"]
    (data / "lessons.json.bak").write_bytes(lessons_bytes(4))
    report = make(data).restore_missing(lambda: (0, []), now=at(30))
    assert "archive_unusable" not in [i.action for i in report.items], "a forget was reported as an archive that went bad"
    assert report.lock_cause is None


# ------------------------------------------------------------------ V-2: a restore that raises fails closed
def _poison_manifest(archive: StateArchive) -> None:
    """The verifier's trigger (VERIFY-1, V-2): a manifest line whose `seq` is text; sorting the versions by `int(seq)` raises."""
    with archive.manifest_path.open("a") as fh:
        fh.write('{"seq":"x","kind":"version","name":"lessons.json","file":"x.json","sha256":"0","captured_at":"2026-11-22T18:00:00+00:00"}\n')


def test_a_boot_restore_that_raised_left_the_drive_lock_open(data):
    a = seed(data, 3, 4, 5)
    _poison_manifest(a)
    report = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(30))
    assert report.errors, "the premise: the restore raised"
    assert report.lock_cause and "failed" in report.lock_cause, "a restore that raised with lessons.json missing left the lock open"
    assert "restore_failed" in [i.action for i in report.items]


def test_a_boot_restore_that_raised_beside_a_valid_lessons_file_held_the_drive(data):
    """The other direction: with a valid working file the loader reads it, as without the archive. No flag."""
    a = seed(data, 3, 4, 5)
    (data / LESSONS).write_bytes(lessons_bytes(6))
    _poison_manifest(a)
    report = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(30))
    assert report.errors and report.lock_cause is None


def test_a_restore_that_raised_after_lessons_json_was_judged_held_the_drive(data, monkeypatch):
    """A fault in another file's restore, after lessons.json was put back, must not hold the drive."""
    seed(data, 3, 4, 5)
    f = data / "opening_drive.json"
    f.write_text("{}")
    make(data).sweep(now=at(10))
    f.unlink()

    def broken(self, *args, **kwargs):
        raise OSError("disk went away")

    monkeypatch.setattr(sa.StateArchive, "_put_back", broken)
    monkeypatch.setattr(sa.StateArchive, "_restore_lessons", lambda self, report, *a, **k: None)
    report = make(data).restore_missing(lambda: LEDGER_FILLS, now=at(30))
    assert report.errors and report.lock_cause is None
