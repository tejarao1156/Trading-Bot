"""The CLAUDE.md quotation tests met a record of the session transcript that has no ``timestamp`` key, and raised ``KeyError`` (T-STAMP, 27 Nov 2026).

The session transcript holds records of many kinds, and most of the kinds the harness writes now have no ``timestamp``: an ``api-request-blob`` (about 1.3 MB each, 19,467
of them on 27 Nov 2026) holds the text of the dialogs the bot put to him, so the readers of a dialog (``tests/test_close_sale_holds_claude_md_entry.py`` and
``tests/test_bad_settings_copy_claude_md_entry.py``) met one first and called ``record["timestamp"]``. A quotation test must find a quotation only in a record that carries
a usable time, and must never raise on one that does not.

Every test here builds a SMALL FAKE transcript in ``tmp_path`` (the real one is a gigabyte and is not needed) and runs the REAL reader or the REAL test function on it, through
``TBOT_TRANSCRIPT``, which the quotation tests honour. Each is named after the mistake. The ones that call a reader that was already safe (the twelve finders of typed
messages) pin that it stays safe for a record with NO ``timestamp``.

**The limit, said plainly.** Those twelve finders (and ``_dialog_in_transcript`` of the stop-10 entry test) test ``record.get("timestamp")`` for truth and then parse it, so a record
whose ``timestamp`` is text that is not a time would still raise ``ValueError`` there. No such record exists in the transcript (every one of the 217,000 stamped records on 27 Nov
2026 parses), so they were left alone: each is a file whose rollback order is applied at "the commit that last edited it", and an edit would have moved that commit. If one ever
appears, point those finders at ``tests/_transcript_stamp.py`` (as the two dialog tests and the host-clock scan do) and pin each order in the same change.
"""
from __future__ import annotations

import importlib
import json
import mmap
import pathlib

import pytest

from tests._transcript_stamp import eastern_stamp

# 26 Nov 2026 20:31:37 ET is 27 Nov 01:31:37 UTC (EST, UTC-5): the dialog the bot put to him; 20:33:21 ET his answer.
ASKED_AT_UTC = "2026-11-27T01:31:37.000Z"
ANSWERED_AT_UTC = "2026-11-27T01:33:21.000Z"
WRONG_AT_UTC = "2026-11-27T02:00:00.000Z"      # 21:00:00 ET: a stamped record holding the dialog at the wrong time


def _line(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"))


def _write(path: pathlib.Path, records: list[dict]) -> pathlib.Path:
    path.write_text("\n".join(_line(r) for r in records) + "\n", encoding="utf-8")
    return path


def _blob(*texts: str) -> dict:
    """An ``api-request-blob``: no ``timestamp``, and a large body that holds the text of dialogs."""
    return {"type": "api-request-blob", "sessionId": "s", "hash": "h", "body": {"messages": [{"role": "user", "content": " ".join(texts)}]}}


def _asked(question: str, option: str, when: str | None) -> dict:
    record = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "AskUserQuestion",
                                                           "input": {"questions": [{"question": question, "options": [{"label": "x", "description": option}]}]}}]}}
    if when is not None:
        record["timestamp"] = when
    return record


def _answers(answers: dict, when: str | None) -> dict:
    record = {"type": "user", "toolUseResult": {"answers": answers}}
    if when is not None:
        record["timestamp"] = when
    return record


def _typed(text: str, when: str | None) -> dict:
    record = {"type": "user", "message": {"role": "user", "content": text}}
    if when is not None:
        record["timestamp"] = when
    return record


# ---------------------------------------------------------------------------------------------------------- the one helper
@pytest.mark.parametrize("record", [{}, {"type": "mode"}, {"timestamp": None}, {"timestamp": ""}, {"timestamp": 1764200000}, {"timestamp": ["2026-11-27T01:31:37Z"]},
                                    {"timestamp": "not a time"}, {"timestamp": "2026-11-27"}, {"timestamp": "2026-11-27T01:31:37"}, None, [], "x"])
def test_a_record_with_no_usable_time_was_given_a_time(record):
    """Missing, empty, not text, a number, a list, text that does not parse, a date with no clock, a naive clock (section 1: not UTC by default) and a value that is not a
    record at all give ``None``, never a time and never an exception."""
    assert eastern_stamp(record) is None


def test_a_good_time_was_read_in_the_wrong_zone():
    assert eastern_stamp({"timestamp": ASKED_AT_UTC}) == "2026-11-26 20:31:37"
    assert eastern_stamp({"timestamp": "2026-11-27T01:31:37+00:00"}) == "2026-11-26 20:31:37"
    assert eastern_stamp({"timestamp": "2026-11-26T20:31:37-05:00"}) == "2026-11-26 20:31:37"
    assert eastern_stamp({"timestamp": "2026-07-01T16:00:00Z"}) == "2026-07-01 12:00:00", "a summer (EDT) time was read as winter time"


# --------------------------------------------------------------------------------------------- the two dialog readers, the real tests
def _close_sale():
    return importlib.import_module("tests.test_close_sale_holds_claude_md_entry")


def _bad_settings():
    return importlib.import_module("tests.test_bad_settings_copy_claude_md_entry")


def _dialog_transcript(tmp_path, module, *, asked_when=ASKED_AT_UTC, answered_when=ANSWERED_AT_UTC, junk=()):
    """A fake transcript for a dialog test: ``junk`` records (unstamped or badly stamped copies of the dialog) come FIRST, as they do in the real file (an
    ``api-request-blob`` is written long after the dialog but sits in the file where the harness appended it, and the reader meets every record that holds the words)."""
    question, option, answer = module.QUESTION, module.OPTION, module.ANSWER
    records = [*junk, _asked(question, option, asked_when), _answers({question: answer}, answered_when)]
    return _write(tmp_path / "transcript.jsonl", records)


@pytest.mark.parametrize("which", ["close_sale", "bad_settings"])
def test_a_dialog_in_a_record_with_no_timestamp_raised_keyerror(which, tmp_path, monkeypatch):
    """The failure of 27 Nov 2026: the unstamped ``api-request-blob`` that holds the dialog is met before the stamped records. The real test function must pass on a
    transcript that has the dialog stamped at the right times AND a blob that holds the same words with no ``timestamp``."""
    module = _close_sale() if which == "close_sale" else _bad_settings()
    blob = _blob("Decision of 4:", module.QUESTION, module.OPTION)
    path = _dialog_transcript(tmp_path, module, junk=[blob, _answers({module.QUESTION: module.ANSWER}, None), _asked(module.QUESTION, module.OPTION, None)])
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(path))
    module.test_a_quotation_of_his_is_not_in_the_transcript()


@pytest.mark.parametrize("which", ["close_sale", "bad_settings"])
def test_a_dialog_found_only_in_a_record_with_no_timestamp_was_accepted(which, tmp_path, monkeypatch):
    """The other half. A record with no time says nothing about WHEN the question was asked, so the dialog found only there is NOT found: the test fails on an assertion that names
    the missing quotation, not on a ``KeyError`` and not with a pass. Each of the three ways a time can be unusable is tried: none, text that does not parse, a clock with
    no zone."""
    module = _close_sale() if which == "close_sale" else _bad_settings()
    for unusable in (None, "not a time", "2026-11-26T20:31:37"):
        records = [_blob(module.QUESTION, module.OPTION), _asked(module.QUESTION, module.OPTION, unusable),
                   _answers({module.QUESTION: module.ANSWER}, ANSWERED_AT_UTC)]
        monkeypatch.setenv("TBOT_TRANSCRIPT", str(_write(tmp_path / "t.jsonl", records)))
        with pytest.raises(AssertionError, match="20:31:37 ET"):
            module.test_a_quotation_of_his_is_not_in_the_transcript()


@pytest.mark.parametrize("which", ["close_sale", "bad_settings"])
def test_a_dialog_with_an_unparseable_or_a_wrong_time_raised_or_matched(which, tmp_path, monkeypatch):
    """Stamped records that carry a time that does not parse, or the right words at the WRONG time, are skipped and never matched: the real test passes when the right records
    are also there, and fails (an assertion) when only the wrong ones are."""
    module = _close_sale() if which == "close_sale" else _bad_settings()
    junk = [_asked(module.QUESTION, module.OPTION, "garbage"), _answers({module.QUESTION: module.ANSWER}, "garbage"),
            _asked(module.QUESTION, module.OPTION, WRONG_AT_UTC), _answers({module.QUESTION: module.ANSWER}, WRONG_AT_UTC)]
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(_dialog_transcript(tmp_path, module, junk=junk)))
    module.test_a_quotation_of_his_is_not_in_the_transcript()
    only_wrong = _write(tmp_path / "wrong.jsonl", junk)
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(only_wrong))
    with pytest.raises(AssertionError):
        module.test_a_quotation_of_his_is_not_in_the_transcript()


def test_the_later_answers_test_raised_keyerror_on_a_user_record_with_no_timestamp(tmp_path, monkeypatch):
    """``test_his_later_answers_about_untagged_buys_are_not_in_the_transcript`` reads the answers of 23:07:16 ET and his message of 23:10:10 ET. A ``user`` record with no
    ``timestamp`` that holds the same answers or the same message is skipped."""
    module = _bad_settings()
    answers = {module.UNTAGGED_QUESTION: module.UNTAGGED_ANSWER, module.RESEARCH_QUESTION: module.RESEARCH_ANSWER}
    records = [_answers(answers, None), _typed(module.IGNORE, None), _answers(answers, "2026-11-27T04:07:16.000Z"), _typed(module.IGNORE, "2026-11-27T04:10:10.000Z")]
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(_write(tmp_path / "t.jsonl", records)))
    module.test_his_later_answers_about_untagged_buys_are_not_in_the_transcript()
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(_write(tmp_path / "u.jsonl", records[:2])))
    with pytest.raises(AssertionError, match="23:07:16 ET"):
        module.test_his_later_answers_about_untagged_buys_are_not_in_the_transcript()


# ------------------------------------------------------------------------------------------------ the host-clock alarm entry's scan
def test_the_host_clock_scan_raised_keyerror_on_a_record_with_no_timestamp(tmp_path, monkeypatch):
    """``_transcript_scan`` of the host-clock entry test filters lines by raw text (``"type":"user"`` and his words; ``sntp`` and ``"type":"assistant"``) and then read
    ``record["timestamp"]``. A record that has the text and no time is skipped; the stamped ones are still found."""
    module = importlib.import_module("tests.test_host_clock_alarm_claude_md_entry")
    stamp, words = module.WORDS[0]
    sntp = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "sntp -t 3 time.apple.com"}}]}}
    records = [_typed(words, None), {**sntp, "note": "no timestamp"}, _typed(words, "2026-11-24T08:16:22.000Z"), {**sntp, "timestamp": "2026-11-23T22:05:50.000Z"}]
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(_write(tmp_path / "t.jsonl", records)))
    module._transcript_scan.cache_clear()
    try:
        hits, runs = module._transcript_scan()
    finally:
        module._transcript_scan.cache_clear()
    assert hits == {stamp} and runs == {"17:05:50"}, (hits, runs)
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(_write(tmp_path / "u.jsonl", [records[0], records[1]])))
    module._transcript_scan.cache_clear()
    try:
        assert module._transcript_scan() == (set(), set())
    finally:
        module._transcript_scan.cache_clear()


# ------------------------------------------------------------------------ the finders of typed messages that were already safe
WORDS = "the exact words of a message of his, long enough to be found by their bytes"
STAMPED_UTC = "2026-11-25T15:00:00.000Z"           # 10:00:00 ET
STAMPED_ET = "2026-11-25 10:00:00"

FINDERS = [
    ("tests.test_night_21_nov_claude_md_entries", "_found_in_transcript", "bool"),
    ("tests.test_capability_level_claude_md_entry", "_found_in_transcript", "bool"),
    ("tests.test_daily_invariants_claude_md_entry", "_found_in_transcript", "bool"),
    ("tests.test_decision_rows_claude_md_entry", "_found", "bool"),
    ("tests.test_long_term_stop_claude_md_entry", "_found", "bool"),
    ("tests.test_night_quote_claude_md_entry", "_message_at", "text"),
    ("tests.test_reachable_range_claude_md_entry", "_message_at", "text"),
    ("tests.test_remove_pyth_claude_md_entry", "_message_at", "text"),
    ("tests.test_remove_pyth_claude_md_entry", "_found_in_transcript", "bool"),
    ("tests.test_remove_spy_qqq_claude_md_entry", "_found_in_transcript", "bool"),
    ("tests.test_ui_layout_c_group1_claude_md_entry", "_found_in_transcript", "bool"),
    ("tests.test_ui_steps_1_and_2_claude_md_entry", "_found_in_transcript", "bool"),
]


def _ask(finder, kind: str, path: pathlib.Path, stamp: str):
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        got = finder(mm, WORDS, stamp)
    return bool(got) if kind == "bool" else got is not None


@pytest.mark.parametrize(("module", "name", "kind"), FINDERS, ids=[f"{m.split('.')[-1]}.{n}" for m, n, _k in FINDERS])
def test_a_finder_of_his_messages_raised_or_matched_on_a_record_with_no_timestamp(module, name, kind, tmp_path):
    """Each finder meets a ``user`` message that holds his words and has no ``timestamp`` BEFORE the stamped one. It must skip it and still find the stamped message at its
    Eastern time, and it must NOT find the words when only the unstamped record holds them. (A record whose time does not parse is not covered: the last test says so.)"""
    finder = getattr(importlib.import_module(module), name)
    both = _write(tmp_path / "both.jsonl", [_typed(WORDS, None), _typed(WORDS, STAMPED_UTC)])
    assert _ask(finder, kind, both, STAMPED_ET), f"{module}.{name} did not find the stamped message"
    assert not _ask(finder, kind, both, "2026-11-25 10:00:01"), f"{module}.{name} found the message at a time it was not sent"
    only = _write(tmp_path / "only.jsonl", [_typed(WORDS, None)])
    assert not _ask(finder, kind, only, STAMPED_ET), f"{module}.{name} found his words in a record with no timestamp"


def test_the_dialog_finder_of_the_stop_10_entry_skips_a_record_with_no_timestamp(tmp_path):
    """``_dialog_in_transcript`` (the dialog answers and the bot's questions of 26 Nov 2026 in ``tests/test_long_term_stop_10_claude_md_entry.py``) has the same guard."""
    module = importlib.import_module("tests.test_long_term_stop_10_claude_md_entry")
    snippet = "Go to 10%"
    answer = {"type": "user", "toolUseResult": {"answers": {"Q": snippet}}}
    path = _write(tmp_path / "t.jsonl", [answer, {**answer, "timestamp": "2026-11-27T04:56:17.000Z"}])
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        assert module._dialog_in_transcript(mm, snippet, "2026-11-26 23:56:17", "answer")
        assert not module._dialog_in_transcript(mm, snippet, "2026-11-26 23:56:18", "answer")
    only = _write(tmp_path / "u.jsonl", [answer])
    with open(only, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        assert not module._dialog_in_transcript(mm, snippet, "2026-11-26 23:56:17", "answer")
