"""The CLAUDE.md amendment of E2 (the profit floor's level 0.05, 25 Nov 2026), held to the code and to the transcript.

The amendment stands at the END of the LONG-TERM-PROFIT-FLOOR entry. It says what he said (exactly, with its time), what was read
into it, the evidence in two lines, what changes, the way back, that the restart which loads the row is a break for readers of
`long_term` outcomes, and that the what-if grader gets its dated row after that restart. These tests read text, so each says what
it protects. Each is named after the mistake it prevents. His words are compared with the session transcript when it is on this
machine (the repository's pattern, ``tests/test_night_21_nov_claude_md_entries.py``); otherwise that test is skipped.
"""
from __future__ import annotations

import mmap
import pathlib
import re

import pytest

import tbot.config as cfg

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
FLOOR_START = "- **A profit floor for `long_term`: an armed lot is sold back at its price paid (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026)"
FLOOR_END = "- **A close sale off the last known bid"
POINTER = "*Amended 25 Nov 2026 (E2, the floor level 0.05"
SET_START = "- **The operator's own settings rows stand through a bare `config_sync --apply`"
SET_END = "- **Account state is recomputed for every candidate, never once per tick.**"
SET_POINTER = "*Amended 25 Nov 2026 (E2, the list holds two rows"
WORDS = ("Okay, can you add to the evening build? And can you start working on it? So just like before you start, "
         "you have to do research, make sure you're 100% sure.")


def _flat(text: str) -> str:
    return " ".join(text.split())


FLOOR_ENTRY = CLAUDE[CLAUDE.index(FLOOR_START):CLAUDE.index(FLOOR_END)]
AMENDMENT = _flat(FLOOR_ENTRY[FLOOR_ENTRY.index(POINTER):]) if POINTER in FLOOR_ENTRY else ""
SET_ENTRY = CLAUDE[CLAUDE.index(SET_START):CLAUDE.index(SET_END)]
SET_AMENDMENT = _flat(SET_ENTRY[SET_ENTRY.index(SET_POINTER):]) if SET_POINTER in SET_ENTRY else ""


def _defined_tests() -> set[str]:
    out: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        out |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(), flags=re.MULTILINE))
    return out


def test_the_floor_amendment_was_missing_or_not_at_the_end_of_the_floor_entry():
    """The dated amendment is in the floor's entry, once, and it is the last paragraph of that entry (the next entry follows)."""
    assert CLAUDE.count(POINTER) == 1, CLAUDE.count(POINTER)
    assert AMENDMENT, "the amendment is not inside the LONG-TERM-PROFIT-FLOOR entry"
    after = FLOOR_ENTRY[FLOOR_ENTRY.index(POINTER):]
    assert "\n- **" not in after, "another entry starts inside the amendment: it is not at the end of the entry"
    assert FLOOR_ENTRY.index("What the verifier found, and the join (wave 5, 24 Nov 2026)") < FLOOR_ENTRY.index(POINTER)


def test_the_floor_amendment_did_not_move_the_first_wave_5_pointer():
    """``tests/test_operator_set_rows_claude_md_entry.py`` reads the FIRST occurrence of the wave-5 pointer of the floor: the new
    amendment must not repeat that string earlier in the file than it is."""
    wave5 = "*Amended 24 Nov 2026 (wave 5, LONG-TERM-PROFIT-FLOOR"
    assert CLAUDE.index(wave5) < CLAUDE.index(POINTER)
    assert CLAUDE.count(wave5) == 1


def test_the_floor_amendment_misquoted_him():
    """His words of 25 Nov 2026, 14:19:41 ET, exactly, and the reading said plainly (the bot's reply of 14:13:05 ET said that the +5%
    level needs his yes; he named no key)."""
    assert f"\"{WORDS}\"" in AMENDMENT and "14:19:41 ET" in AMENDMENT
    assert "Reading, said plainly" in AMENDMENT and "needs his yes" in AMENDMENT and "He named no key" in AMENDMENT
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        assert _found_in_transcript(mm, WORDS, "2026-11-25 14:19:41"), "not his message of 25 Nov 2026 at 14:19:41 ET"


def test_the_floor_amendment_named_the_wrong_reply():
    """Review S1 of E2 (25 Nov 2026). The reading said "the reply before it" said the +5% level needs his yes. The reply right before his
    14:19:41 ET message is the one of 14:14:33 ET about a dip (nothing built or changed for it); the reply that said the level changes
    paper trading and needs his yes is the one of 14:13:05 ET, two replies earlier; his message also asks for the dip research (E1) to be
    added; the bot said at 14:21:45 ET that it read his Okay as the yes for this row and that one no from him drops it before the merge.
    The amendment names the three replies by their times, calls the bot's words the bot's, and says it is a reading and not his sentence
    about the key. No quotation mark holds a sentence of the bot's."""
    assert "reply before it" not in AMENDMENT, "the permanent text names a reply that did not say it"
    for words in ("the bot's reply of 14:13:05 ET about the floor level said that the +5% level changes paper trading and needs his yes",
                  "the bot's words, not his", "a second reply, of 14:14:33 ET, about a dip right after a buy",
                  "also asks to add that dip research (E1) to the evening build",
                  "which the bot said at 14:21:45 ET (one no from him drops it before the merge)",
                  "a reading, not his sentence about the key"):
        assert words in AMENDMENT, words
    for quoted in re.findall(r'"([^"]+)"', AMENDMENT):
        for bot_words in ("needs your yes", "nothing is built or changed", "I'm reading your", "Say no and", "drop it before the merge"):
            assert bot_words not in quoted, f"a sentence of the bot's sits inside quotation marks, as if it were his: {quoted!r}"


LEVEL_VALUE = re.compile(r"`long_term_profit_floor_level` (\d+\.\d+)")


def _level_values_the_code_does_not_hold(text: str) -> list[str]:
    """Every value written after the level's key name that is not the listed row's value, and none counted when the key is not named."""
    listed = str(cfg.OPERATOR_SET_ROWS["long_term_profit_floor_level"][0])
    return [value for value in LEVEL_VALUE.findall(text) if value != listed]


def test_the_floor_amendment_stated_a_value_the_code_does_not_hold():
    """The numbers of the amendment are the code's: the shipped level 0.0, the listed row 0.05, the arm 0.10, the top of the range.
    EVERY place that writes the level beside its key says 0.05 (the first form of this test looked for the phrase once, so one of two
    occurrences changed to 0.04 passed: review mutant of 25 Nov 2026)."""
    assert cfg.DEFAULTS["long_term_profit_floor_level"] == 0.0 and cfg.DEFAULTS["long_term_profit_floor_arm"] == 0.10
    assert cfg.OPERATOR_SET_ROWS["long_term_profit_floor_level"][0] == 0.05
    assert cfg.LONG_TERM_RANGES["long_term_profit_floor_level"] == (0.0, 0.10)
    for words in ("`long_term_profit_floor_level` 0.05", "the built-in level stays 0.0", "`config_sync --set long_term_profit_floor_level=0.0`",
                  "29 real lots of 19 to 25 Nov", "+$120", "3 lots", "section 3 of the research brief"):
        assert words in AMENDMENT, words
    for name, text in (("the floor amendment", AMENDMENT), ("the list amendment", SET_AMENDMENT)):
        found = LEVEL_VALUE.findall(text)
        assert found, f"{name} writes the level beside its key nowhere"
        assert not _level_values_the_code_does_not_hold(text), f"{name}: a level the code does not hold: {found}"
    assert len(LEVEL_VALUE.findall(AMENDMENT)) >= 2, "the floor amendment writes the level beside its key twice or more"


def test_the_value_guard_saw_only_one_occurrence_of_the_level():
    """The helper above must see a wrong value at ANY occurrence: in a text that writes the level beside its key three times, each
    occurrence changed to 0.04 in turn is caught, and the clean text is not. This is the mutant of the review of 25 Nov 2026 (one of
    two occurrences changed) run inside the suite, on a synthetic text so that the real amendment may itself be the mutant."""
    key = "`long_term_profit_floor_level`"
    clean = f"a {key} 0.05 b {key} 0.05 c {key} 0.05 d"
    assert _level_values_the_code_does_not_hold(clean) == []
    marks = [m.start(1) for m in LEVEL_VALUE.finditer(clean)]
    assert len(marks) == 3
    for at in marks:
        mutated = clean[:at] + "0.04" + clean[at + len("0.05"):]
        assert _level_values_the_code_does_not_hold(mutated) == ["0.04"], at


def test_the_floor_amendment_said_nothing_of_the_break_or_the_grader():
    """The restart that loads the row is a break for any reader of `long_term` outcomes (no parameter version moves: the key is not a
    tuned key), and the what-if grader gets a dated dials row AFTER that restart: until then its re-grade prints STALE."""
    for words in ("is a break", "bumps no parameter version", "what-if grader", "dated dials row", "STALE", "after the restart",
                  "Not claimed"):
        assert words in AMENDMENT, words


MODEL_LAYER_PATHS = re.compile(r"^(src/tbot/llm/|src/tbot/agents/|scripts/llm_shadow\.py$)")


def test_the_floor_amendment_named_a_path_the_model_layer_removal_deletes():
    """D12 (``ll/p25e-remove-llm``) deletes ``src/tbot/llm/``, ``src/tbot/agents/`` and ``scripts/llm_shadow.py`` the night E2 joins. The
    test below asserts that every backticked path of the amendment exists, so an amendment that names a file of the model layer (the
    sidecar's rulebook, named once) would fail the build right after that join. Neither amendment names a path under those folders."""
    for name, text in (("the floor amendment", AMENDMENT), ("the list amendment", SET_AMENDMENT)):
        paths = re.findall(r"`((?:src|tests|docs|scripts|rules)/[A-Za-z0-9_./@-]+)`", text)
        assert paths, name
        gone = [p for p in paths if MODEL_LAYER_PATHS.match(p)]
        assert not gone, f"{name} names a path the removal of the model layer deletes: {gone}"


def test_the_floor_amendment_named_a_test_or_file_that_does_not_exist():
    defined = _defined_tests()
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", AMENDMENT))
    assert named, "the amendment names no test"
    assert not sorted(named - defined), f"named and not defined: {sorted(named - defined)}"
    for path in re.findall(r"`((?:src|tests|docs|scripts)/[A-Za-z0-9_./-]+\.(?:py|md|html))`", AMENDMENT):
        if path.startswith("docs/audit/"):
            continue                                  # git-ignored: a local file of the night
        assert (ROOT / path).is_file(), path


def test_the_operator_list_amendment_said_the_list_holds_one_row():
    """The OPERATOR-SET-ROWS entry says "Today it holds one row"; with the floor's level it holds two. The dated amendment at the end
    of that entry says so, and names every new test of ``tests/test_operator_set_rows.py``."""
    assert CLAUDE.count(SET_POINTER) == 1 and SET_AMENDMENT, "the OPERATOR-SET-ROWS entry has no amendment for the second row"
    assert "`long_term_stop_fraction` 0.15 and `long_term_profit_floor_level` 0.05" in SET_AMENDMENT
    assert "14:19:41 ET" in SET_AMENDMENT and "one time for each key" in SET_AMENDMENT
    assert "`long_term_profit_floor_level`" in SET_AMENDMENT and "`config_sync --set long_term_profit_floor_level=0.0`" in SET_AMENDMENT
    after = SET_ENTRY[SET_ENTRY.index(SET_POINTER):]
    assert "\n- **" not in after, "another entry starts inside the amendment: it is not at the end of the entry"
