"""The board file: written whole or not at all, and read the same way by both ends (LLM-JEV).

The sidecar (``tbot.llm.jev_board``) and the trading path (``tbot.risk.jev_hook``)
may not import each other, so each carries its own copy of the file's contract.
These tests import both and fail if they drift. Every test is named after the
mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading

import pytest

from tbot.llm import jev_board
from tbot.llm.jev_board import MAX_ENTRIES, board_text, write_atomic, write_board
from tbot.llm.jev_view import Kind, drive_subject
from tbot.market_calendar import ET
from tbot.risk import jev_hook
from tbot.shadow_learning.compute.opening_drive import STRATEGY

DAY = dt.date(2026, 10, 5)
NOW = dt.datetime(2026, 10, 5, 9, 52, tzinfo=ET)


def row(n: int = 0, word="yes", day=DAY, status="ANSWERED", ago=4.0) -> dict:
    return {"subject": f"drive|{day.isoformat()}|{n + 1}", "phase": "session", "kind": "drive",
            "status": status, "word": word, "confidence": 60 + n,
            "asked_at": (NOW - dt.timedelta(minutes=ago + n)).isoformat(),
            "market_date": day.isoformat()}


# ---------------------------------------------------------------- the contract
def test_the_two_ends_of_the_board_file_drifted_apart(tmp_path):
    assert jev_board.BOARD_FILENAME == jev_hook.BOARD_FILENAME == "llm_board.json"
    assert jev_board.SCHEMA == jev_hook.SCHEMA
    assert tuple(jev_board.ENTRY_FIELDS) == tuple(jev_hook._ENTRY_FIELDS)
    assert jev_hook.NAMED_STRATEGY == STRATEGY
    assert drive_subject(DAY, 3) == "drive|2026-10-05|3"
    assert drive_subject(DAY, 3) == f"drive|{DAY.isoformat()}|{3}", \
        "the reader builds the subject itself, from this very format"
    assert Kind.DRIVE.value == "drive"
    write_board(tmp_path / "llm_board.json", [row(0, "no"), row(1, "unclear")], now=NOW,
                state="ARMED", reason="", drive_date=DAY, next_ordinal=2,
                record={"scored": 1, "right": 1, "wrong": 0, "text": "insufficient (n=1 of 30)"},
                counts={"ANSWERED": 2, "MISSED": 1})
    read = jev_hook.read_board(tmp_path / "llm_board.json")
    assert read.ok and read.state == "ARMED"
    assert (read.drive_date, read.next_ordinal) == (DAY.isoformat(), 2)
    assert [(e.subject, e.word, e.confidence) for e in read.entries] == [
        ("drive|2026-10-05|1", "no", 60), ("drive|2026-10-05|2", "unclear", 61)]
    assert read.written_at == NOW and read.entries[0].asked_at.tzinfo is not None
    assert read.record["text"] == "insufficient (n=1 of 30)" and read.counts["MISSED"] == 1


def test_the_board_carried_a_field_a_model_could_use_as_a_price(tmp_path):
    text = board_text([row(0)], now=NOW, state="ARMED", reason="", drive_date=DAY,
                      next_ordinal=1, record={"scored": 2, "text": "x", "price": 4.2,
                                              "limit": 1.0},
                      counts={"ANSWERED": 1, "MISSED": 0, "size": 9})
    doc = json.loads(text)
    assert set(doc) == {"schema", "written_at", "state", "reason", "drive", "entries",
                        "record", "counts"}
    assert set(doc["entries"][0]) == set(jev_board.ENTRY_FIELDS)
    assert set(doc["record"]) == {"scored", "text"}, "only whitelisted display fields"
    assert set(doc["counts"]) == {"ANSWERED", "MISSED"}
    for key in doc["entries"][0]:
        assert not any(w in key for w in ("price", "size", "limit", "contract", "strike"))


def test_a_missed_or_pending_view_was_put_on_the_board(tmp_path):
    rows = [row(0), row(1, status="MISSED", word=None), row(2, status="PENDING", word=None)]
    doc = json.loads(board_text(rows, now=NOW, state="ARMED", reason="", drive_date=None,
                                next_ordinal=None))
    assert [e["subject"] for e in doc["entries"]] == ["drive|2026-10-05|1"]
    assert doc["drive"] is None


def test_the_board_grew_without_bound_and_old_days_stayed_on_it(tmp_path):
    many = [row(n) for n in range(MAX_ENTRIES + 20)]
    old = row(0, day=DAY - dt.timedelta(days=3))
    old["subject"] = "drive|2026-10-02|1"
    yesterday = row(1, day=DAY - dt.timedelta(days=1))
    yesterday["subject"] = "drive|2026-10-04|1"
    path = tmp_path / "llm_board.json"
    write_board(path, [*many, old, yesterday], now=NOW, state="ARMED", drive_date=DAY,
                next_ordinal=1)
    subjects = [e["subject"] for e in json.loads(path.read_text())["entries"]]
    assert len(subjects) == MAX_ENTRIES
    assert "drive|2026-10-02|1" not in subjects
    write_board(path, [yesterday, old], now=NOW, state="IDLE", drive_date=None,
                next_ordinal=None)
    assert [e["subject"] for e in json.loads(path.read_text())["entries"]] == [
        "drive|2026-10-04|1"]


def test_a_board_was_stamped_with_a_naive_time(tmp_path):
    with pytest.raises(ValueError):
        write_board(tmp_path / "llm_board.json", [], now=dt.datetime(2026, 10, 5, 9, 52),
                    state="IDLE")
    assert not (tmp_path / "llm_board.json").exists()


# ------------------------------------------------------------------- atomicity
def test_the_sidecar_wrote_a_half_file_the_loop_read(tmp_path, monkeypatch):
    """A crash anywhere in the write leaves the previous board whole and no stray
    temporary file next to it; and the order is temp-in-the-same-directory, fsync,
    then rename."""
    path = tmp_path / "llm_board.json"
    write_board(path, [row(0, "yes")], now=NOW, state="ARMED", drive_date=DAY,
                next_ordinal=1)
    before = path.read_bytes()

    steps: list[str] = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd):
        steps.append("fsync")
        return real_fsync(fd)

    def replace(src, dst):
        steps.append("replace")
        assert os.path.dirname(os.path.abspath(src)) == os.path.dirname(os.path.abspath(dst)), \
            "the temporary file is not beside the board: a cross-device rename is not atomic"
        with open(src, encoding="utf-8") as handle:
            assert handle.read().count("drive|2026-10-05|2") == 1, \
                "the temporary file is not complete at the moment of the rename"
        return real_replace(src, dst)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    write_board(path, [row(0, "yes"), row(1, "no")], now=NOW, state="ARMED", drive_date=DAY,
                next_ordinal=2)
    assert steps.index("fsync") < steps.index("replace"), steps
    assert jev_hook.read_board(path).ok

    # crash 1: the disk refuses the flush
    good = path.read_bytes()
    monkeypatch.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("disk")))
    monkeypatch.setattr(os, "replace", real_replace)
    with pytest.raises(OSError):
        write_atomic(path, "{ half a file")
    assert path.read_bytes() == good
    assert [p.name for p in tmp_path.iterdir()] == ["llm_board.json"], "a temp file was left"

    # crash 2: the process dies between the write and the rename
    monkeypatch.setattr(os, "fsync", real_fsync)
    monkeypatch.setattr(os, "replace", lambda s, d: (_ for _ in ()).throw(OSError("killed")))
    with pytest.raises(OSError):
        write_atomic(path, "{ half a file")
    assert path.read_bytes() == good
    assert [p.name for p in tmp_path.iterdir()] == ["llm_board.json"]
    assert before != good


def test_a_reader_saw_half_a_board_while_the_sidecar_rewrote_it(tmp_path):
    """Two threads, a hundred rewrites of different sizes: every read is either a
    whole board or ok=False for a missing file, never a parse of half of one."""
    path = tmp_path / "llm_board.json"
    write_board(path, [row(0)], now=NOW, state="ARMED", drive_date=DAY, next_ordinal=1)
    stop = threading.Event()
    bad: list[str] = []

    def reader():
        while not stop.is_set():
            read = jev_hook.read_board(path)
            if not read.ok:
                bad.append(read.reason)

    thread = threading.Thread(target=reader)
    thread.start()
    try:
        for n in range(150):
            rows = [row(i) for i in range(1 + (n * 7) % 40)]
            write_board(path, rows, now=NOW, state="ARMED", drive_date=DAY, next_ordinal=1)
    finally:
        stop.set()
        thread.join()
    assert bad == [], f"a reader met a board that was not whole: {sorted(set(bad))[:3]}"
