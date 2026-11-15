"""The lab journal after a fault: a torn tail and a line it cannot read.

Two mistakes, each named below.

The first was an append glued onto a torn final line. A crash mid-append, or an
ENOSPC partial write that `append` catches as `OSError`, leaves the file ending
in a fragment with no newline. `load` dropped the fragment and forgot the file
had no newline, so the next `append` wrote its JSON straight onto it: the row
was acknowledged, held in memory and fsynced, and unparseable on the next load.
Lost for good, and the docstring promised only the torn row would be.

The second was one unreadable line killing the whole load. Only `ValueError`
from `json.loads` was caught, so a line that was valid JSON but not an object
(``null``, a number, a list) raised `AttributeError` on ``row.get``, an
unhashable key raised `TypeError`, and a single non-UTF-8 byte made
``read_text`` raise `UnicodeDecodeError` before any row was read. The journal is
loaded inside `StrategyLab.build`, which `app.build()` calls unguarded, so any of
these was a process that could not start and a launchd crash loop.
"""
import json

import pytest

from tbot.config import load_config
from tbot.shadow_learning.research import lab_journal
from tbot.shadow_learning.research.lab import StrategyLab
from tbot.shadow_learning.research.lab_journal import LabJournal


def _line(key: str) -> str:
    return json.dumps({"key": key, "event": "open"}) + "\n"


def _keys(path) -> list:
    return [r["key"] for r in LabJournal(path=path).rows]


# ------------------------------------------------ the torn tail, finding 48
def test_an_append_after_a_torn_final_line_is_not_glued_onto_the_fragment(tmp_path):
    path = tmp_path / "lab.jsonl"
    path.write_text(_line("a") + '{"key": "b", "ev')      # crash mid-append
    journal = LabJournal(path=path)
    assert [r["key"] for r in journal.rows] == ["a"]
    assert journal.append({"key": "c", "event": "open"})
    assert _keys(path) == ["a", "c"], "the acknowledged row did not survive a restart"


def test_an_append_after_a_failed_partial_write_starts_on_its_own_line(
        tmp_path, monkeypatch):
    """ENOSPC mid-line: `append` catches the OSError and carries on, and the
    file is left torn by this very process rather than by an earlier one."""
    path = tmp_path / "lab.jsonl"
    journal = LabJournal(path=path)
    assert journal.append({"key": "a", "event": "open"})

    real_open = open

    class _Torn:
        def __init__(self, fh):
            self._fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._fh.close()
            return False

        def write(self, text):
            self._fh.write(text[: len(text) // 2])
            self._fh.flush()
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(lab_journal, "open",
                        lambda p, mode="r", *a, **k: _Torn(real_open(p, mode, *a, **k)),
                        raising=False)
    assert journal.append({"key": "b", "event": "open"})     # durability lost, said so
    monkeypatch.undo()

    assert journal.append({"key": "c", "event": "open"})
    assert _keys(path) == ["a", "c"]


def test_a_clean_journal_gains_no_blank_lines_from_the_tail_repair(tmp_path):
    """The other direction: a file that already ends on a newline, and a file
    that does not exist yet, are appended to exactly as before."""
    path = tmp_path / "lab.jsonl"
    journal = LabJournal(path=path)                           # no file yet
    assert journal.append({"key": "a", "event": "open"})
    journal = LabJournal(path=path)                           # ends on "\n"
    assert journal.append({"key": "b", "event": "open"})
    assert journal.append({"key": "c", "event": "open"})
    text = path.read_text()
    assert text.endswith("\n") and "\n\n" not in text and not text.startswith("\n")
    assert _keys(path) == ["a", "b", "c"]


def test_the_tail_repair_runs_once_not_before_every_row(tmp_path):
    """One newline repairs the tear. A flag that is never cleared would put a
    blank line before every row the lab writes for the rest of the run."""
    path = tmp_path / "lab.jsonl"
    path.write_text(_line("a") + '{"key": "b", "ev')
    journal = LabJournal(path=path)
    for key in "cde":
        assert journal.append({"key": key, "event": "open"})
    assert path.read_text().count("\n") == 5      # a, the torn line, c, d, e
    assert "\n\n" not in path.read_text()
    assert _keys(path) == ["a", "c", "d", "e"]


def test_an_empty_journal_file_is_not_given_a_leading_newline(tmp_path):
    path = tmp_path / "lab.jsonl"
    path.write_text("")
    assert LabJournal(path=path).append({"key": "a", "event": "open"})
    assert path.read_text() == json.dumps({"event": "open", "key": "a"},
                                          sort_keys=True) + "\n"


# ------------------------------------------- the unreadable line, finding 49
@pytest.mark.parametrize("bad", ["null", "5", '"text"', "[1, 2]", "true"])
def test_a_json_line_that_is_not_an_object_does_not_stop_the_journal_loading(
        tmp_path, bad):
    path = tmp_path / "lab.jsonl"
    path.write_text(_line("a") + bad + "\n" + _line("b"))
    assert _keys(path) == ["a", "b"]


def test_an_unhashable_key_does_not_stop_the_journal_loading(tmp_path):
    path = tmp_path / "lab.jsonl"
    path.write_text(_line("a") + '{"key": ["x"], "event": "open"}\n' + _line("b"))
    assert _keys(path) == ["a", "b"]


def test_one_non_utf8_byte_loses_one_line_not_the_whole_journal(tmp_path):
    path = tmp_path / "lab.jsonl"
    path.write_bytes(_line("a").encode()
                     + b'{"key": "b", "note": "\xff\xfe"}\n'
                     + _line("c").encode())
    assert _keys(path) == ["a", "c"]


def test_a_corrupt_journal_line_cannot_crash_the_lab_at_boot(tmp_path):
    """The path that made this a crash loop: `StrategyLab.build` loads the
    journal, and `app.build()` does not guard it."""
    path = tmp_path / "lab.jsonl"
    path.write_bytes(_line("a").encode() + b"null\n" + b'{"key": ["x"]}\n'
                     + b"\xff\xfe\n" + b'{"key": "t", "ev')
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    lab = StrategyLab.build(cfg, journal_path=path)
    assert [r["key"] for r in lab.journal.rows] == ["a"]
