"""The CLAUDE.md amendments of LONG-TERM-STOP-10 (the `long_term` stop moves from 15% to 10%, 26 Nov 2026), held to the code and to the transcript.

Three amendments carry it: the main one inside the LONG-TERM entry (after LONG-TERM-STOP-15 and its OPERATOR-SET-ROWS pointer), a dated amendment
at the end of OPERATOR-SET-ROWS and a dated amendment at the end of WHATIF-REGRADE (the grader's provisional 10% row), and two short pointers
(REG-PREP and the F14 bullet of "Texts of wave 5"). These tests read text, so each says what it protects. Each is named after the mistake it
prevents. The fix round of 26 and 27 Nov 2026 (the second review: B1 and S1 to S5) added his later words and dialog answers, the time-beside-its-quotation check and the
rollback and deployment texts (the last commit that edits this test is the one the revert order starts from; every later fix commit that edits it adds the one before it to the order: a3c06d53 and fee2e102 are in it already). His words are compared with the session transcript when it is on this machine (the repository's pattern,
``tests/test_night_21_nov_claude_md_entries.py``); otherwise that test is skipped.
"""
from __future__ import annotations

import mmap
import os
import pathlib
import re
import subprocess

import pytest

import tbot.config as cfg
from tbot.research import what_if_ladder as wl

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
BASE = "1590431c"
"""The live ``base_tsla`` this build started from (the P1 fix round 1 head). The order below leaves exactly this tree."""
THIS = "tests/test_long_term_stop_10_claude_md_entry.py"
ORDER_AT = "a234f9d9"
"""The commit the stated order is applied at: the one that last edited THIS test before the build of the two Monday rules (RL) and before the
join fix of 27 Nov 2026 that cut the what-if entry at the next bullet (`a234f9d9` is dated 27 Nov 2026, 00:49 ET, so the date alone does not say it).
The revert order is applied here and no longer at ``git log -1``, which names a later commit: a clone checked out there holds the offline take-profit
shadow's entry beside the what-if entry, and the commits below it edit the lines next to it, so the order would conflict. The pattern of the S1, C1
and T-STAMP entries."""

START = "  *Amended 26 Nov 2026 (LONG-TERM-STOP-10, paper account only)"
END = "  *Amended 24 Nov 2026 (wave 5, LONG-TERM-PROFIT-FLOOR"
OSR_POINTER = "  *Amended 24 Nov 2026 (OPERATOR-SET-ROWS;"
STOP15 = "  *Amended 24 Nov 2026 (LONG-TERM-STOP-15"
SET_START = "- **The operator's own settings rows stand through a bare `config_sync --apply`"
SET_END = "- **Account state is recomputed for every candidate, never once per tick.**"
SET_POINTER = "*Amended 26 Nov 2026 (LONG-TERM-STOP-10; the list's stop row"
WHATIF_START = "- **The what-if re-grade: each graded what-if row replayed"
WHATIF_END = "## 6. Failure and resilience"
WHATIF_POINTER = "*Amended 26 Nov 2026 (LONG-TERM-STOP-10; the grader's dials"
REG_POINTER = "*Amended 26 Nov 2026 (LONG-TERM-STOP-10; the control's stop)"
F14_POINTER = "*Amended 26 Nov 2026 (LONG-TERM-STOP-10; F14)"

QUOTES = {
    "Just to make note, maybe once the market closes, you need to understand what failed and how we can fix it. Second thing is that so "
    "we have the loss percentage of 20%, right? We have to get down to 10%. And the profit will be same 15%.": "2026-11-23 13:50:17",
    "So I want to go with the 10% stop loss. And let's try it for this week of 10% stop loss, and later what all rules we are changing. "
    "For the strategies, what all we are adding or updating. Can you give me an overview?": "2026-11-24 02:58:25",
    "Maybe let's have the stop loss of 15%, not 20%. And one more thing, I asked you depending upon the yesterday's trades it was not "
    "working right. I asked what all enhancement the rules or strategies will be doing. I'm good with what all you suggested. I want to "
    "know about those as well. And can you add these to the build plan? Friday 20, that particular file. Build plan 2026 11:20 evening "
    "build file.": "2026-11-24 03:04:26",
    "So later we made it 10%, right? Why this 15% still? I think I stopped at intentionally. Those two stops were intentionally. I "
    "stopped it. I think I was going out, so I think for now we don't need this.": "2026-11-26 20:35:27",
    "10%": "2026-11-26 20:40:38",
    "we are having losses at 10% right is it a good one? or should be go with 15% or once it reach 10% if you think it goes up based on "
    "metrics it can stop selling and see where it goes it still goes down we can selli mean ambigious on this can you do a detaisl "
    "reserach on how can w ehave intelligent stop? give me report and summary on tyhis": "2026-11-26 23:33:15",
    "whta do you suggest? how do we go about this?": "2026-11-26 23:48:27",
    "main is to make money less losses": "2026-11-26 23:48:42",
    "once it reaches 10% loss check intelligently ifi goes furter if you think it goes further then sell it if you think it goes up then "
    "wait if it tocuhes 15% sell it what about this research on this": "2026-11-26 23:57:17",
    "whT DO SUGGEST": "2026-11-26 23:58:40",
    "go with what yoy think is best": "2026-11-27 00:02:59",
}
"""Each quotation of his and its Eastern time. A quotation that is in the entry and not in this table fails the test; so does one here that
the entry does not hold."""


def _flat(text: str) -> str:
    return " ".join(text.split())


def _cut(start: str, end: str, whole: str = CLAUDE) -> str:
    return whole[whole.index(start):whole.index(end, whole.index(start))] if start in whole else ""


AMENDMENT = _flat(_cut(START, END))
SET_ENTRY = CLAUDE[CLAUDE.index(SET_START):CLAUDE.index(SET_END)]
SET_AMENDMENT = _flat(SET_ENTRY[SET_ENTRY.index(SET_POINTER):]) if SET_POINTER in SET_ENTRY else ""
def _whatif_entry() -> str:
    """The what-if entry, cut at the first top-level bullet that follows it or at the next section heading, whichever comes first (join fix of 27 Nov 2026: the offline
    take-profit shadow, option A, is filed in section 5 right after this entry, so a cut at the heading alone took A's entry in as part of this one)."""
    begin = CLAUDE.index(WHATIF_START)
    stops = [i for i in (CLAUDE.find("\n- **", begin + 1), CLAUDE.index(WHATIF_END, begin)) if i != -1]
    return CLAUDE[begin:min(stops)]


WHATIF_ENTRY = _whatif_entry()
WHATIF_AMENDMENT = _flat(WHATIF_ENTRY[WHATIF_ENTRY.index(WHATIF_POINTER):]) if WHATIF_POINTER in WHATIF_ENTRY else ""


def _git(cwd: pathlib.Path, *args: str, ceiling: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and ``GIT_CEILING_DIRECTORIES`` set to the folder above the repository: this machine's
    home folder is itself a git repository, and a command that cannot find its own repository must not walk up into that one."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ceiling if ceiling is not None else ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=300, env=env)


def test_the_amendment_was_missing_or_filed_in_the_wrong_entry():
    """The main amendment is inside the LONG-TERM entry, once, after LONG-TERM-STOP-15 and its OPERATOR-SET-ROWS pointer and before the profit floor's
    wave-5 pointer; it is a paragraph of the entry (no other entry starts inside it)."""
    assert CLAUDE.count(START) == 1, CLAUDE.count(START)
    assert AMENDMENT, "the amendment is not in CLAUDE.md"
    at = CLAUDE.index
    assert at(STOP15) < at(OSR_POINTER) < at(START) < at(END)
    assert "\n- **" not in CLAUDE[at(START):at(END)], "another entry starts inside the amendment"
    assert at("*Long-term strategy, 2026-10-27 (LONG-TERM)") < at(STOP15)


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Every quotation of the amendment is a message of his, found at the Eastern time given (the repository's helper), and each of his
    messages the entry quotes is quoted whole. A short quotation inside a reading must be a piece of one of those messages: a sentence of the bot's in quotation
    marks would read as his."""
    assert AMENDMENT
    quoted = set(re.findall(r'"([^"]+)"', AMENDMENT))
    assert set(QUOTES) <= quoted, f"a message of his is not quoted whole: {sorted(set(QUOTES) - quoted)}"
    for span in quoted:
        assert any(span in whole for whole in QUOTES), f"a quotation that is not his words, or only part of them: {span!r}"
    for stamp in QUOTES.values():
        assert stamp.split()[1] + " ET" in AMENDMENT, f"the time {stamp} is not given in the entry"
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for words, stamp in QUOTES.items():
            assert _found_in_transcript(mm, words, stamp), f"{words[:60]!r} is not his message of {stamp} ET"


def test_the_entry_gave_the_queued_message_a_time_the_transcript_check_cannot_find():
    """His 10% message of 24 Nov was typed while a turn ran: the transcript holds it as a queued command with no `enqueue` record. The
    repository's check finds it at 02:58:25 ET (the `attachment` record) and does not find it at 02:58:33 ET (the `remove` record), which is the
    time LONG-TERM-STOP-15 gives. The new text gives 02:58:25 ET for the message and says why the old time differs; it never gives 02:58:33 ET as the time he typed it."""
    assert "02:58:25 ET" in AMENDMENT
    assert "02:58:33 ET" in AMENDMENT and "`remove` record" in AMENDMENT, "the entry does not say where the 02:58:33 ET of the old text came from"
    for sentence in re.split(r"(?<=[.;]) ", AMENDMENT):
        if "02:58:33 ET" in sentence:
            assert "remove" in sentence and "not the time he typed" in sentence, sentence


def test_the_entry_said_he_was_shown_the_replay_in_the_chat():
    """Two true things, and the entry says both. At 20:40:38 ET the replay figures and the advice (keep 15% to Friday's close) were NOT in the chat:
    they were written in the build file and the board row at 20:36 ET, and the only chat text before his answer was the bot's line of 20:37:11 ET.
    At 23:54:10 ET a dialog DID show him the figures (and he chose Go to 10% at 23:56:17 ET). The first text said "His only word on this item is
    10%": that became false at 23:50:19 ET, when he gave more words, and the entry must not say it (review 2 of 26 Nov 2026, B1)."""
    assert "20:37:11 ET" in AMENDMENT and "20:36 ET" in AMENDMENT
    assert "NOT in the chat" in AMENDMENT or "not in the chat" in AMENDMENT
    lowered = AMENDMENT.lower()
    for forbidden in ("his only word on this item is", "whether he read them before he answered is not known",
                      "he saw the replay in the chat", "after he saw the figures at 20:40"):
        assert forbidden not in lowered, forbidden
    assert "23:54:10 ET" in AMENDMENT and "SHOWED him the figures" in AMENDMENT, "the dialog that showed him the figures is not in the entry"
    assert "the watchdog" in AMENDMENT


def test_the_entry_left_out_his_later_words_and_choices():
    """After 20:40:38 ET he wrote five more messages and answered two dialogs; the entry names each at its time. His last explicit choice about
    Friday's stop is Go to 10% (23:56:17 ET); it replaces Keep 15% (23:50:19 ET). His rule of 23:57:17 ET is research only and is not built. His
    00:02:59 ET words are read as accepting the plan of 23:58:51 ET. The go-live is conditional, as the option he chose said."""
    for words in ("His later words and answers", "23:49:11 ET", "23:50:19 ET", "23:54:10 ET", "23:56:17 ET", "23:58:51 ET", "00:02:59 ET",
                  "`Keep 15% (Recommended)`", "`Go to 10%`", "`Yes, build it (Recommended)`",
                  "his last explicit choice", "replaces the `Keep 15% (Recommended)`", "a reading",
                  "research only", "is NOT built", "30 new trades", "his yes",
                  "only if every check passes", "outside the option he chose", "15% stays", "needs his word again", "one line before the open"):
        assert words in AMENDMENT, words
    assert "the bot asks him after the close of Fri 27 Nov 2026" not in AMENDMENT, "the plan of 23:58:51 ET replaced that sentence"


def _own_window(words: str):
    """The text between the previous double-quoted span of the amendment and the first span that is exactly ``words``."""
    previous = 0
    for found in re.finditer(r'"([^"]+)"', AMENDMENT):
        if found.group(1) == words:
            return AMENDMENT[previous:found.start()]
        previous = found.end()
    return None


def test_a_time_stood_beside_the_wrong_quotation():
    """Each message of his is quoted right after its OWN time, and no other message's time stands between the previous quotation and this one.
    The first test checked only that each time stood somewhere in the amendment: a wrong time beside "10%" (20:40:39 ET) passed, because 20:40:38 ET
    stands elsewhere (mutant M11 of the review of 26 Nov 2026)."""
    clocks = {stamp.split()[1] for stamp in QUOTES.values()}
    for words, stamp in QUOTES.items():
        window = _own_window(words)
        assert window is not None, f"the message {words[:40]!r} is not quoted whole"
        own = stamp.split()[1]
        assert f"{own} ET" in window, f"the time {own} ET does not stand before the quotation {words[:40]!r}"
        for other in clocks - {own}:
            assert f"{other} ET" not in window, f"another message's time {other} ET stands before the quotation {words[:40]!r}"


def _dialog_in_transcript(mm, snippet: str, stamp: str, kind: str) -> bool:
    """True when a record of ``kind`` (``answer``: the tool result with his answers; ``asked``: the bot's AskUserQuestion call) holds ``snippet``
    at ``stamp`` (Eastern). Dialog answers sit inside tool results, which the repository's helper for typed messages does not read."""
    import datetime as dt
    import json
    from zoneinfo import ZoneInfo

    needle = snippet.encode()
    at = mm.find(needle)
    seen: set[int] = set()
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen and end - start < 3_000_000:
            seen.add(start)
            try:
                record = json.loads(mm[start:end])
            except ValueError:
                record = {}
            when = record.get("timestamp")
            if when:
                moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
                if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                    if kind == "answer":
                        answers = (record.get("toolUseResult") or {}).get("answers") if isinstance(record.get("toolUseResult"), dict) else None
                        if answers and snippet in json.dumps(list(answers.values())):
                            return True
                    else:
                        for block in (record.get("message") or {}).get("content") or []:
                            if isinstance(block, dict) and block.get("name") == "AskUserQuestion" and snippet in json.dumps(block.get("input")):
                                return True
        at = mm.find(needle, end)
    return False


DIALOGS = (
    ("Keep 15% (Recommended)", "2026-11-26 23:50:19", "answer"),
    ("Go to 10%", "2026-11-26 23:56:17", "answer"),
    ("Yes, build it (Recommended)", "2026-11-26 23:56:17", "answer"),
    ("My advice is 15%", "2026-11-26 23:49:11", "asked"),
    ("10% and 15% made the same money", "2026-11-26 23:54:10", "asked"),
    ("it goes live before 09:30 only if every check passes. If a check fails, 15% stays.", "2026-11-26 23:54:10", "asked"),
)


def test_a_dialog_answer_of_his_is_not_in_the_transcript():
    """The two dialog answers and the two dialogs are named in the entry WITHOUT quotation marks (the helper for typed messages cannot read tool
    results), each beside its own time, and each is found in the transcript at that time by the check above."""
    for label, stamp, _kind in DIALOGS[:3]:
        clock = stamp.split()[1]
        at = AMENDMENT.index(f"`{label}`")
        assert f"{clock} ET" in AMENDMENT[max(0, at - 400):at + 400], f"{label}: its time {clock} ET does not stand beside it"
    for clock in ("23:49:11", "23:54:10"):
        assert f"{clock} ET" in AMENDMENT
    path = _transcript_path()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for snippet, stamp, kind in DIALOGS:
            assert _dialog_in_transcript(mm, snippet, stamp, kind), f"{snippet!r} is not in a {kind} record at {stamp} ET"


def _transcript_path():
    from tests.test_night_21_nov_claude_md_entries import _transcript

    return _transcript()


def test_the_entry_gave_the_evidence_one_fill_model_and_no_source():
    """Review S3: the figures of the first text (+$55, -$45, -$245, -$270) are one fill model (the deciding bid) of a report the entry did not name.
    The entry names the report (a file of the repository) and gives the figures he was shown (M, H, before fees, 31 lots, 5 sessions), each with its
    fill model."""
    for words in ("docs/research/intelligent-stop-long-term-2026-11-26.md", "+$381 against +$356", "14 against 12 losing lots", "-$135 against -$195",
                  "-$265 against -$430", "next fill", "deciding bid", "(M, H)", "31 lots", "5 sessions"):
        assert words in AMENDMENT, words
    assert (ROOT / "docs/research/intelligent-stop-long-term-2026-11-26.md").is_file(), "the report the entry names is not in the repository"


def test_the_entry_counted_five_hashes_where_four_changed():
    """Review S4: base, dte21, one_lot and floor_ride changed their `blocks_sha256`; `@stop20` did not."""
    assert "five `blocks_sha256`" not in AMENDMENT
    assert "four `blocks_sha256`" in AMENDMENT and "`@stop20` is unchanged" in AMENDMENT


def test_the_deployment_window_trap_was_not_said():
    """Review S1: between the merge and the `--set` three places tell a reader to clear the row: the blue-green check, a bare dry run of
    `config_sync` (it exits 1 and prints Clear it with: ... --apply long_term_stop_fraction) and the boot INFO (or clear the row). A cleared row
    boots 0.20 and breaks the fallback. The entry says so for all three and says what to do when the `--set` fails after the merge."""
    for words in ("blue-green check", "bare dry run of `config_sync`", "Clear it with", "or clear the row", "Nobody follows", "a cleared row boots 0.20",
                  "If the `--set` fails after the merge, do not restart", "rollback branch"):
        assert words in AMENDMENT, words


def test_the_code_rollback_left_the_row_at_ten_percent():
    """Review S2: a fast-forward to the rollback branch with the row still at 0.1 runs a 10% stop under the old list (a WARNING at every settings
    read), and a bare `--apply` then deletes the row and the next boot runs 20%. The order is: the row first, then the code, then the restart. A
    rollback by row alone moves four things together."""
    for words in ("first `config_sync --set long_term_stop_fraction=0.15`", "then the fast-forward", "then the restart", "the control seed `long_term@base`",
                  "seven copies", "the grader's row", "`SETTINGS_ROWS_OVER_DEFAULTS`", "the hashes in the pre-registration note", "move together"):
        assert words in AMENDMENT, words


def test_the_notes_of_the_second_review_were_left_out():
    """N1 (lots the stop does not protect), N2 (who said for this week), N5 (STALE before 09:30), N6 (the research commit that replaces the instant
    goes first in a revert), N7 and N8 (older behaviour of two readers)."""
    for words in ("loses its arm memory", "flatten window", "said of 10% at 02:58:25 ET", "prints STALE", "goes FIRST in a revert",
                  "excursion table", "documented rollback rows"):
        assert words in AMENDMENT, words


def test_the_operator_list_amendment_said_the_reason_quotes_only_his_word():
    """The OPERATOR-SET-ROWS amendment said the entry's reason quotes only his word: the reason now also names his later choice (no quotation marks)."""
    assert "quotes only his word" not in SET_AMENDMENT
    assert "23:56:17 ET" in SET_AMENDMENT


def test_the_operator_list_comment_still_called_the_list_the_stop_trial():
    """N3: the comment in `standing_rollback_rows` said "(the stop trial)" for a list that holds the stop and the floor level."""
    source = (ROOT / "src/tbot/config.py").read_text()
    assert "(the stop trial)" not in source


def test_the_entry_named_a_number_or_a_value_the_code_does_not_have():
    """Each value the amendment states is the code's: the listed row 0.10, the shipped default 0.20, the range's lower edge, the
    profit floor 0.10 arm and 0.05 level, the target 0.15, the version the `--set` bumps, and the replay figures of the research brief."""
    assert cfg.OPERATOR_SET_ROWS["long_term_stop_fraction"][0] == 0.10
    assert type(cfg.OPERATOR_SET_ROWS["long_term_stop_fraction"][0]) is float
    assert cfg.DEFAULTS["long_term_stop_fraction"] == 0.20
    assert cfg.LONG_TERM_RANGES["long_term_stop_fraction"][0] == 0.10, "0.10 is the lower edge of the range"
    assert cfg.DEFAULTS["long_term_take_profit_fraction"] == 0.15
    assert cfg.OPERATOR_SET_ROWS["long_term_profit_floor_level"][0] == 0.05
    for words in ("`long_term_stop_fraction` 0.10", "the lower edge of the range", "stays 0.20", "20:40:38 ET", "20:37:11 ET",
                  "31 lots", "+$55", "-$45", "-$245", "-$270", "15 lots change", "13 better by +$525", "2 worse by -$470",
                  "parameter version", "from 5 to 6", "hindsight", "insufficient", "exit_tuning_on_current_entries",
                  "Fri 27 Nov 2026", "13:00 ET", "`config_sync --set long_term_stop_fraction=0.15`", "`=0.2`",
                  "never a bare `--apply`", "Not locked to paper in code", "`LONG_TERM_PINNED`"):
        assert words in AMENDMENT, words


def test_the_entry_hid_what_a_ten_percent_stop_does_with_the_profit_floor():
    """The floor sells an armed lot at about +5% before the stop can fire, so the stop protects only lots that never armed; arm and stop are
    at the same distance. The R6 line reads the target and not the stop. The stop-count gate stays off."""
    for words in ("sells an armed lot", "never armed", "R6", "stop-count gate", "OFF", "$8.10", "-10.1% to -13.8%"):
        assert words in AMENDMENT, words


def test_the_entry_left_out_the_break_the_restart_makes():
    """The `--set` of a tuned key starts a new learning window; every reader of `long_term` outcomes treats the restart that loads the row as a
    break; the old list stays in memory of the running bot between the merge and the restart; the 06:00 restart loads what is on disk."""
    lowered = AMENDMENT.lower()
    for words in ("a new learning window", "a break", "between the merge and the restart", "06:00 et", "within a few minutes"):
        assert words in lowered, words


def test_the_entry_gave_the_grader_no_row_or_the_wrong_one():
    """The grader's dials table gets a provisional 10% row dated Fri 27 Nov 2026 09:30:00 ET in the same change as the list, and the entry says
    it is replaced after the restart by the boot's own process-start stamp (the E2 pattern)."""
    # W3 and RL (27 Nov 2026): the provisional instant (09:30:00 ET) was replaced by the boot's own process start, 06:32:42.221491 ET; the entry's
    # words (the record of 26 Nov) stay as they were and a dated note says so. The Monday row (RL) came after it, so the 27 Nov row is found by its
    # instant: a later change may add rows after it.
    last = next(r for r in wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER]
                if r.effective_from.astimezone(wl.ET).strftime("%Y-%m-%d %H:%M:%S") == "2026-11-27 06:32:42")
    assert last.values["long_term_stop_fraction"] == 0.10 and "PROVISIONAL" not in last.source and last.effective_from.microsecond == 221491
    for words in ("provisional", "Fri 27 Nov 2026 09:30:00 ET", "09:30:00 ET", "process-start", "06:32:42.221491", "`capability_event` row 1854",
                  "research commit", "replaced"):
        assert words in AMENDMENT, words
    assert "provisional" in WHATIF_AMENDMENT and "REQUIRED" in WHATIF_AMENDMENT and "06:32:42.221491" in WHATIF_AMENDMENT, (
        "the grader amendment must say the row was provisional, that the replacement was REQUIRED and that it is the boot's own process start")


def test_the_list_amendment_was_missing_or_not_at_the_end_of_the_list_entry():
    """OPERATOR-SET-ROWS carries a dated amendment at its end: the stop row is 0.10 since his answer of 26 Nov 2026, 20:40:38 ET; the 0.15 entry of
    24 Nov is history; what each Friday decision does now; the row and the list change together."""
    assert CLAUDE.count(SET_POINTER) == 1
    assert SET_AMENDMENT, "the amendment is not inside the OPERATOR-SET-ROWS entry"
    assert "\n- **" not in SET_ENTRY[SET_ENTRY.index(SET_POINTER):], "it is not at the end of the entry"
    assert SET_ENTRY.index("*Amended 25 Nov 2026 (E2, the list holds two rows") < SET_ENTRY.index(SET_POINTER)
    for words in ("`long_term_stop_fraction` 0.10", "20:40:38 ET", "history", "The row and the list change together",
                  "Keep 10%", "Back to 15% or 20%", "`config_sync --set long_term_stop_fraction=0.15`"):
        assert words in SET_AMENDMENT, words


def test_the_grader_amendment_was_missing_or_not_at_the_end_of_the_regrade_entry():
    assert CLAUDE.count(WHATIF_POINTER) == 1
    assert WHATIF_AMENDMENT, "the amendment is not inside the WHATIF-REGRADE entry"
    assert "\n- **" not in WHATIF_ENTRY[WHATIF_ENTRY.index(WHATIF_POINTER):]
    assert WHATIF_ENTRY.index("*Amended 25 Nov 2026 (E2, the grader's dials gain a row") < WHATIF_ENTRY.index(WHATIF_POINTER)
    for words in ("2026-11-27 09:30:00", "2026-11-27T06:32:42.221491-05:00", "`wl2`", "a row is history", "SETTINGS_ROWS_OVER_DEFAULTS", "after the restart"):
        assert words in WHATIF_AMENDMENT, words


def test_the_dated_pointers_were_missing_from_reg_prep_and_f14():
    """REG-PREP says `long_term@base` says the stop 0.15 and F14 calls 15% and 20% the week's arms: one dated pointer each."""
    assert CLAUDE.count(REG_POINTER) == 1 and CLAUDE.count(F14_POINTER) == 1
    at = CLAUDE.index
    reg_entry = CLAUDE[at("- **The registration prep:"):]
    reg_entry = reg_entry[:reg_entry.index("\n- **", 5)]
    f14_entry = CLAUDE[at("- **Texts of wave 5:"):]
    f14_entry = f14_entry[:f14_entry.index("\n- **", 5)]
    assert REG_POINTER in reg_entry and F14_POINTER in f14_entry, "a pointer is not inside the entry it amends"
    reg = _flat(reg_entry[reg_entry.index(REG_POINTER):])
    f14 = _flat(f14_entry[f14_entry.index(F14_POINTER):])
    assert "10%" in reg and "stays as the record" in reg and "\n- **" not in reg_entry[reg_entry.index(REG_POINTER):]
    assert "two alternatives" in f14 and "stays as the record" in f14


def test_the_entry_named_a_test_or_file_that_does_not_exist():
    """Every test the amendment lists exists in the tests directory, and every file it names exists (or is a git-ignored local file)."""
    tests_dir = ROOT / "tests"
    defined = ""
    for path in tests_dir.glob("test_*.py"):
        defined += path.read_text()
    block = AMENDMENT[AMENDMENT.index("Tests named after the mistake:"):] if "Tests named after the mistake:" in AMENDMENT else ""
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", block))
    assert len(names) >= 10, names
    for name in sorted(names):
        assert f"def {name}(" in defined, f"the entry names {name}, which no test file defines"
    for path in sorted(set(re.findall(r"`((?:src|tests|docs|scripts|rules)/[A-Za-z0-9_@./-]+\.(?:py|md|json))`", AMENDMENT))):
        if path.startswith("docs/audit/"):
            continue                                   # git-ignored: local files
        assert (ROOT / path).is_file(), f"the entry names {path}, which does not exist"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order the amendment states is applied in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST (never at HEAD: at a
    join head other items' commits sit beside it). That commit is reverted first, then every commit the amendment names; the whole tree is then the
    text of the base ``1590431c``. A named sha that is not a commit FAILS the test when ``.git`` exists. It skips only where there is no git history (an export)."""
    found = re.findall(r"git revert --no-commit ((?:[0-9a-f]{8} ?)+)", AMENDMENT)
    assert len(found) == 1, "the amendment states no revert order"
    shas = found[0].split()
    assert len(shas) >= 2, shas
    if not (ROOT / ".git").exists():
        pytest.skip("no git history here (an export): the commits cannot be looked up")
    log = _git(ROOT, "rev-parse", f"{ORDER_AT}^{{commit}}")
    item_head = log.stdout.strip()
    assert log.returncode == 0 and item_head, f"{ORDER_AT} is not a commit in this repository: {log.stderr.strip()[:200]}"
    last = _git(ROOT, "log", "-1", "--no-merges", "--format=%H", item_head, "--", THIS).stdout.strip()
    assert last == item_head, f"{ORDER_AT} is not a commit that edited {THIS}"
    missing = [s for s in (BASE, *shas) if _git(ROOT, "cat-file", "-e", f"{s}^{{commit}}").returncode != 0]
    assert not missing, f"the entry names {missing}, which are not commits of this repository"
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone), ceiling=tmp_path)
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", item_head, ceiling=tmp_path).returncode == 0, "cannot check out the entry's commit"
    done = _git(clone, "revert", "--no-commit", item_head, *shas, ceiling=tmp_path)
    assert done.returncode == 0, f"git revert --no-commit {item_head} {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-300:]}"
    same = _git(clone, "diff", "--quiet", BASE, ceiling=tmp_path)
    assert same.returncode == 0, f"the tree is not the text of {BASE}: {_git(clone, 'diff', '--stat', BASE, ceiling=tmp_path).stdout[-400:]}"
