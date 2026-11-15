"""lab-parts#8: an unreadable journal was indistinguishable from a fresh one.

`LabJournal.load()` catches `OSError` from `path.read_bytes()` -- permissions,
EIO, a disk that has gone away mid-read -- logs one `log.error` line, and
returns 0. That is exactly what a brand-new, genuinely empty journal also
returns: `_loaded=True`, zero rows, no exception. Nothing on the object
recorded which case had happened, so any caller that asked "did this book do
anything" could not tell "the lab has done nothing" from "the lab's history
could not be read this time." The docstring already said the quiet part --
"an empty journal claims the lab has done nothing, which is the misreport
this file exists to prevent" -- but the code did not keep the flag needed to
honour it.
"""
from pathlib import Path

from tbot.shadow_learning.research.lab_journal import LabJournal


def test_an_unreadable_lab_journal_read_as_a_fresh_one(tmp_path, monkeypatch):
    path = tmp_path / "lab.jsonl"
    path.write_text('{"key": "a", "event": "open"}\n')

    def boom(self):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(Path, "read_bytes", boom)

    journal = LabJournal(path=path)

    assert journal.rows == []
    assert len(journal) == 0
    assert journal.read_error is True, (
        "an unreadable journal must not look like a fresh one: the flag the "
        "docstring promises was never set")


def test_a_genuinely_fresh_journal_has_no_read_error(tmp_path):
    """The other direction: a file that truly has nothing in it -- or does
    not exist yet -- is not mistaken for a read failure either."""
    missing = LabJournal(path=tmp_path / "never-written.jsonl")
    assert missing.rows == []
    assert missing.read_error is False

    empty_path = tmp_path / "empty.jsonl"
    empty_path.write_text("")
    empty = LabJournal(path=empty_path)
    assert empty.rows == []
    assert empty.read_error is False


def test_a_later_successful_load_clears_a_stale_read_error(tmp_path, monkeypatch):
    """The flag describes the *last* load, not every load this process has
    ever attempted -- a retry that succeeds must not keep reporting failure."""
    path = tmp_path / "lab.jsonl"
    path.write_text('{"key": "a", "event": "open"}\n')

    def boom(self):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(Path, "read_bytes", boom)
    journal = LabJournal(path=path)
    assert journal.read_error is True

    monkeypatch.undo()
    journal.load()
    assert journal.read_error is False
    assert [r["key"] for r in journal.rows] == ["a"]


def test_an_in_memory_journal_with_no_path_has_no_read_error(tmp_path):
    journal = LabJournal(path=None)
    assert journal.rows == []
    assert journal.read_error is False
