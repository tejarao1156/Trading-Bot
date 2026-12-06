"""LEARNING-ARCHIVE (22 Nov 2026): the boot line and the restore lines, and that ``build`` calls them.

Shape of the line (the brief): ``learning archive: ON; 14 names, 213 versions, 31.4 MB; newest lessons.json version 12 min old (save);
locked with uchg; off-machine copy: none configured``. A restore is an ERROR line; a first start a WARNING."""
from __future__ import annotations

import logging
import pathlib

from tbot.learning.state_archive_boot import describe_age, report_learning_archive
from tbot.ops.state_archive import RestoreItem, RestoreReport

STATUS = {"enabled": True, "names": 14, "versions": 213, "bytes": int(31.4 * 1024 * 1024), "newest_lessons_age_s": 720.0,
          "newest_lessons_reason": "save", "locked": "uchg", "off_machine": None, "broken": None}


def test_the_boot_line_says_what_the_archive_holds(caplog):
    with caplog.at_level(logging.INFO, logger="tbot.learning.state_archive_boot"):
        lines = report_learning_archive(STATUS, RestoreReport())
    assert lines == ["learning archive: ON; 14 names, 213 versions, 31.4 MB; newest lessons.json version 12 min old (save); "
                     "locked with uchg; off-machine copy: none configured"]
    assert [r.levelno for r in caplog.records] == [logging.INFO]


def test_a_restore_is_an_error_line_and_a_held_drive_is_said(caplog):
    report = RestoreReport(
        items=[RestoreItem("lessons.json", "restored", version_file="20261122T180000000000Z-abc.json", captured_at="2026-11-22T18:00:00+00:00",
                           age_s=7200.0, resolved=100, detail="Older hand copies exist (7) and are not used")],
        lock_cause="an older version was restored", lessons_restored=True)
    with caplog.at_level(logging.INFO, logger="tbot.learning.state_archive_boot"):
        lines = report_learning_archive(STATUS, report)
    assert "RESTORED lessons.json from the archive version 20261122T180000000000Z-abc.json" in lines[0]
    assert "2.0 h old, 100 resolved lessons" in lines[0] and "not used" in lines[0]
    assert "opening drive is HELD" in lines[1] and "an older version was restored" in lines[1]
    assert [r.levelno for r in caplog.records][:2] == [logging.ERROR, logging.ERROR]


def test_a_first_start_is_a_warning(caplog):
    report = RestoreReport(items=[RestoreItem("lessons.json", "first_start", "first start: no lessons, no backup and no archive")],
                           first_start=True)
    with caplog.at_level(logging.INFO, logger="tbot.learning.state_archive_boot"):
        report_learning_archive(STATUS, report)
    assert caplog.records[0].levelno == logging.WARNING and "first start" in caplog.records[0].getMessage()


def test_the_off_line_and_an_unusable_folder(caplog):
    with caplog.at_level(logging.INFO, logger="tbot.learning.state_archive_boot"):
        off = report_learning_archive(None, None, enabled=False, off_reason="a reporting process")
        broken = report_learning_archive({**STATUS, "broken": "PermissionError: x"}, None)
    assert off[0].startswith("learning archive: OFF (a reporting process)")
    assert "the folder cannot be used: PermissionError: x" in broken[0]


def test_an_age_that_is_unknown_is_not_zero():
    assert describe_age(None) == "unknown" and describe_age("x") == "unknown" and describe_age(-5) == "unknown"
    assert describe_age(30) == "30 s" and describe_age(720) == "12 min" and describe_age(7200) == "2.0 h" and describe_age(3 * 86400) == "3 d"


def test_the_reporter_never_raises():
    assert report_learning_archive({"bytes": "x"}, object()) is not None
    assert report_learning_archive(object(), object()) == []


def test_the_boot_never_reported_the_learning_archive():
    text = pathlib.Path(__file__).resolve().parents[1].joinpath("src/tbot/app.py").read_text()
    body = text[text.index("def build("):]
    assert "report_learning_archive(" in body and "from tbot.learning.state_archive_boot import report_learning_archive" in text
