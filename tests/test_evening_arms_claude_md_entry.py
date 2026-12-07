"""The CLAUDE.md entry of W3 (the evening comparison, 27 Nov 2026), held to the code, the repository and the transcript.

The entry is "The evening comparison: his target in paper days, every arm replayed through the live exit function, ..." filed in section 5 after the
WHATIF-REGRADE entry and before section 6. A dated note at the end of the WHATIF-REGRADE entry says that the grader's provisional row of 27 Nov was replaced.
These tests read text. They keep an edit from putting a paraphrase in his mouth, tie each claim about a file, a test, a count, a key and a rollback to the
tree, and keep the dated note where the older entry can be found. Each test is named after the mistake it prevents.

**Join-safe by construction** (the pattern of ``tests/test_remove_pyth_claude_md_entry.py``). Other items' entries land beside this one at the join. So
(1) the entry's text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the
stated revert order is APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this
file>``), never at HEAD; and (3) a sha that is not a commit FAILS when a ``.git`` exists (a skip is for an export with no git at all).
"""
from __future__ import annotations

import ast
import datetime as dt
import glob
import itertools
import json
import mmap
import os
import pathlib
import re
import subprocess

import pytest

from tests._order_sites import assert_order_sites
from tests._paper_change_support import SEED_IDS
from tests._transcript_stamp import eastern_stamp

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ENTRY_TEST = "tests/test_evening_arms_claude_md_entry.py"
ORDER_AT = "34d2eecf"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = "- **The evening comparison: his target in paper days, every arm replayed through the live exit function"
WHATIF = "- **The what-if re-grade: each graded what-if row replayed through the live exit"
NOTE = "*Amended 27 Nov 2026 (W3; the entry \"The evening comparison"
BASE = "9c22ab19"
"""The live ``base_tsla`` merged into the branch at fix round 1 (live since 19:01 ET on 27 Nov): the tree the revert order leaves."""
MERGE = "9ece1ad7"
"""The merge of ``BASE`` into the branch. Reverted with ``-m 2`` (the mainline is the second parent, ``BASE``), it takes out everything W3 built before it."""
FIRST_BASE = "9911e0e6"
"""The ``base_tsla`` the first delivery was built on (the join of 27 Nov)."""
FIX_COMMITS: tuple[str, ...] = (
    "179f642f", "49b3fb3d", "bac2aa0e", "40d426c0", "025a167d", "7ad89c20", "e7203e80", "400fc244", "0518c9cd", "785a2ca9", "8f667408",
)
"""Part (a): the commits AFTER the merge of ``base_tsla`` and before the entry commit of part (a), newest first."""
ENTRY_A = "a0edc60d"
"""The entry commit of part (a): it edited this test and the entry, and is an ordinary commit of the history now (part (b) edits both again)."""
RL_MERGE = "2c1a51ef"
"""The merge of the sibling build RL (``ll/p27-rules`` at ``RL_HEAD``) into the branch, at part (b). Reverted with ``-m 1`` (the mainline is the first parent: the W3 side)."""
RL_HEAD = "18bdc9a3"
PART_B_COMMITS: tuple[str, ...] = ("cca9020e", "a24f7f2a", "c0865b7b", "11a141c9", "2ac9c27b", "660915ca", "dd96d41d", "35de0afc", "74d50bc5", "1b322d2b", "6dea9637", "63953db3", "a1bf9a7c", "1236bf73", "43f6e669", "fa68e2c2")
"""Part (b): the commits AFTER ``RL_MERGE`` and before the commit that last edited this test, newest first . The commit that last edited
this test is reverted first and is not named (it cannot name itself)."""

# His words, as the transcript holds them (the whole of each quotation; found there by a string match).
WORDS = (
    "Can you just like every day we do it, right? You compare with the previous traits, what changes we made on the previous trait and how did it respond.",
    "Yes, build it (Recommended)",
    "what do you suggest to make less loses",
    "Yes, go with it (Recommended)",
    "Live from Monday (Recommended)",
)


STAMPED = (
    (WORDS[0], "2026-11-27 12:31:59", "message"),
    (WORDS[1], "2026-11-27 14:12:44", "answer"),
    (WORDS[2], "2026-11-27 14:12:44", "answer"),
    (WORDS[3], "2026-11-27 14:13:20", "answer"),
    (WORDS[4], "2026-11-27 14:27:50", "answer"),
)
"""Each quotation, the Eastern second of the record of his that holds it, and the kind of record: his own message, or his answer in a dialog."""


def _flat(text: str) -> str:
    return " ".join(text.split())


def _bounds(claude: str, lead: str = LEAD) -> tuple[int, int]:
    """An entry runs from its lead to the first top-level bullet after it, or to the next section heading."""
    begin = claude.index(lead)
    after = claude.find("\n- **", begin + 1)
    heading = claude.find("\n## ", begin + 1)
    return begin, min(x for x in (after, heading, len(claude)) if x != -1)


def _raw(claude: str = CLAUDE, lead: str = LEAD) -> str:
    begin, end = _bounds(claude, lead)
    return claude[begin:end]


def _entry(claude: str = CLAUDE) -> str:
    return _flat(_raw(claude))


def _section(entry: str, start: str, stop: str) -> str:
    return entry[entry.index(start):entry.index(stop)]


def _is_his(segment: str) -> bool:
    """A quoted segment is one of the five quotations of his, a part of one (``...`` joins parts), or one of the two words the entry glosses."""
    joined = " ".join(WORDS)
    return segment in ("traits", "trades") or all(part.strip() and part.strip() in joined for part in segment.split("..."))


def _module(name: str):
    import importlib

    return importlib.import_module(name)


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 5 (learning integrity), just before the WHATIF-REGRADE entry (whose dated note is the last text of the section): an entry filed after it
    would sit inside the range that ``tests/test_long_term_stop_10_claude_md_entry.py`` reads as that entry, up to section 6."""
    at = CLAUDE.index
    assert at("## 5. Learning integrity") < at("- **opening_drive lock: a path judged at 30 windows") < at(LEAD) < at(WHATIF) < at("## 6. Failure and resilience")


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry ends at the next top-level bullet or section heading: it holds no other entry's lead and no section heading."""
    raw = _raw()
    assert "\n- **" not in raw[3:] and "\n## " not in raw
    last = raw.rstrip().rsplit("\n", 1)[-1].lstrip()
    assert last.startswith("Files:") and last.count("Tests named after the mistake:") == 1, "the entry does not end with its list of files and tests"


def test_the_dated_note_was_missing_or_not_at_the_end_of_the_whatif_entry():
    """The grader's row of 27 Nov was PROVISIONAL in the LONG-TERM-STOP-10 amendment and the amendment said a research commit must replace it. A dated
    note at the END of the WHATIF-REGRADE entry says this build is that commit; the text above it stays."""
    whatif = _flat(_raw(CLAUDE, WHATIF))
    assert NOTE in whatif, "the WHATIF-REGRADE entry has no dated note for W3"
    note = whatif[whatif.index(NOTE):]
    assert len(note) < 2600, "the note is not at the end of the entry"
    for needle in ("06:32:42.221491", "process start", "PROVISIONAL", "09:30:00", "`wl2`", "The text above stays as the record"):
        assert needle in note, f"the dated note does not say {needle!r}"
    assert whatif.index("PROVISIONAL row from Fri 27 Nov 2026 09:30:00 ET") < whatif.index(NOTE), "the note is not after the amendment it corrects"


# ---------------------------------------------------------------------------------------------- his words
def _transcripts() -> list[str]:
    """The session transcripts under the REAL home (the guarded test runner points ``HOME`` at a scratch folder, so ``~`` would find none)."""
    import pwd

    home = pwd.getpwuid(os.getuid()).pw_dir
    return sorted(glob.glob(os.path.join(home, ".claude", "projects", "*Trading-Bot*", "*.jsonl")))


def _his_records(path: str, needle: bytes):
    """The records of the transcript that hold ``needle`` (parsed; a line that is not JSON is passed over)."""
    with open(path, "rb") as handle:
        if os.fstat(handle.fileno()).st_size == 0:
            return
        with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            at, seen = mm.find(needle), set()
            while at != -1:
                start = mm.rfind(b"\n", 0, at) + 1
                end = mm.find(b"\n", at)
                end = len(mm) if end == -1 else end
                if start not in seen:
                    seen.add(start)
                    try:
                        record = json.loads(mm[start:end])
                    except ValueError:
                        record = None
                    if isinstance(record, dict):
                        yield record
                at = mm.find(needle, end)


def _holds(record: dict, quote: str, kind: str) -> bool:
    """Is ``quote`` in a record of HIS (not the bot's own prompt that quotes him)? His message is a ``user`` record of human origin; his answer is the
    ``answers`` of a ``user`` record's tool result."""
    if record.get("type") != "user":
        return False
    if kind == "message":
        if (record.get("origin") or {}).get("kind") != "human":
            return False
        content = (record.get("message") or {}).get("content")
        text = content if isinstance(content, str) else " ".join(x.get("text", "") for x in (content or []) if isinstance(x, dict))
        return quote in text
    result = record.get("toolUseResult")
    return isinstance(result, dict) and isinstance(result.get("answers"), dict) and quote in json.dumps(result["answers"], ensure_ascii=False)


def _in_transcript(files: list[str], quote: str, stamp: str, kind: str) -> bool:
    return any(eastern_stamp(record) == stamp and _holds(record, quote, kind) for path in files for record in _his_records(path, quote.encode("utf-8")))


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Every quotation of his in the entry is in a record OF HIS, at the Eastern time the entry states: his message at 12:31:59 ET, his answers at 14:12:44,
    14:13:20 and 14:27:50 ET. A byte search found the quotation anywhere, in the bot's own agent prompts and in an answer of 26 Nov too, so it could not
    catch a wrong time or a quotation copied from the bot. Skipped where the transcript is not on the machine (set TBOT_TRANSCRIPT to use another copy)."""
    env = os.environ.get("TBOT_TRANSCRIPT")
    files = [env] if env and os.path.exists(env) else _transcripts()
    if not files:
        pytest.skip("the session transcript is not on this machine")
    for quote, stamp, kind in STAMPED:
        assert _in_transcript(files, quote, stamp, kind), f"his words {quote!r} are not in a record of his at {stamp} ET"
    # the control: the same words at another time, or as the bot's own text, are not found
    assert not _in_transcript(files, WORDS[0], "2026-11-27 12:34:58", "message"), "the check accepted the time of the bot's own agent prompt"
    assert not _in_transcript(files, WORDS[3], "2026-11-27 14:13:15", "answer"), "the check accepted the time of the question"


def test_the_entry_gave_a_quotation_the_wrong_time():
    """The ``His words`` paragraph states the Eastern time of each quotation, and they are the times of ``STAMPED``: the first build said 12:34:58 ET (the
    bot's own prompt) and 14:13:15 ET (the question)."""
    words = _section(_entry(), "**His words", "**Readings, said plainly")
    for stamp in ("12:31:59 ET", "14:12:44 ET", "14:13:20 ET", "14:27:50 ET"):
        assert stamp in words, f"the entry does not state {stamp}"
    first = words[:words.index("The first text of this entry")]
    assert "12:34:58" not in first and "14:13:15 ET:" not in first, "the entry still gives a wrong time as the time of a quotation"
    assert [s[1][11:] + " ET" for s in STAMPED if s[1][11:] in ("12:31:59", "14:12:44", "14:13:20", "14:27:50")]


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The ``His words`` paragraph holds exactly the five quotations of ``WORDS`` in quote marks, and every quoted sentence is one of them."""
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly")
    for quote in WORDS:
        assert f'"{quote}"' in words, f"the entry does not quote {quote!r} in full"
    quoted = re.findall(r'"([^"]{6,})"', words)
    assert quoted and all(_is_his(q) for q in quoted), f"the entry quotes words that are not in WORDS: {[q for q in quoted if not _is_his(q)]}"


def test_the_entry_said_a_reading_was_his_word():
    """The readings are the coordinator's and the builder's and are said so; none is put in quotation marks."""
    entry = _entry()
    readings = _section(entry, "**Readings, said plainly", "**What was wrong.**")
    assert "not his words" in readings, "the readings do not say they are not his words"
    stray = [q for q in re.findall(r'"([^"]+)"', readings) if not _is_his(q)]
    assert not stray, f"a reading puts words in quotation marks that are not his: {stray}"
    for needle in ("(1)", "(11)", "less loses", "is still his", "stop tester", "30 independent windows AND 15 clean sessions", "Mon 30 Nov"):
        assert needle in readings, f"the readings do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the entry holds to the code
def test_the_entry_stated_a_constant_the_code_does_not_hold():
    entry = _entry()
    ea = _module("tbot.research.evening_arms")
    bi = _module("tbot.ops.build_id")
    assert ea.LOOKS == (30, 60) and "first 30 and the first 60 windows" in entry and "15 clean sessions" in entry
    assert ea.MIN_CLEAN_SESSIONS == 15 and dt.date(2026, 11, 30) == ea.FIRST_COUNTED_DAY and ea.ALPHA == 0.025 and "alpha 0.025" in entry
    assert len(ea.FAMILY) == 3 and set(ea.FAMILY) == {"P2", "CUTOFF", "P4"} and "K = 3 (P2, CUTOFF, P4)" in entry
    assert ea.CUTOFF_MINUTES == 20.0 and "open plus 20 minutes" in entry
    assert ea.P2_DIAL_KEYS == ("long_term_stop_second_reading",) and "`long_term_stop_second_reading`" in entry
    assert ea.P2_HARD_KEY == "long_term_stop_hard_fraction" and "`long_term_stop_hard_fraction`" in entry and ea.P2_HARD_FRACTION == 0.15
    assert ea.CUTOFF_DIAL_KEYS == ("long_term_first_entry_min",) and ea.CUTOFF_OFF_VALUE == 1.0 and "`long_term_first_entry_min`" in entry
    assert ea.CUTOFF_RULE_CODE == "R23" and "`R23`" in entry and "130 s" in entry and ea.NEXT_FILL_MAX_GAP_S == 130.0
    assert bi.FINGERPRINT_HEX == 12 and bi.COMMIT_HEX == 8 and "first 12 hex" in entry and "`; build <8 hex> code <12 hex>`" in entry
    assert bi.BUILD_LINE_ENABLED is True and "`BUILD_LINE_ENABLED = False`" in entry


def test_the_entry_counted_the_change_rows_wrongly():
    pc = _module("tbot.research.paper_changes")
    entry = _entry()
    # Limited to the 14 seed rows (G0 of the 5 Dec 2026 removal, plan X12): the removal adds rows of its own, pending and then stamped; the exact id set of the whole
    # table is held by tests/test_paper_change_rows.py.
    seed = [c for c in pc.PAPER_CHANGES if c.id in SEED_IDS]
    assert [c.id for c in seed] == list(SEED_IDS) and "fourteen rows" in entry, "the 14 seed rows are present after part (b): ten of 18 to 27 Nov, R1 step 1 and three pending"
    pending = sorted(c.id for c in seed if c.pending)
    assert pending == [] and "Three are PENDING" in entry, pending   # the J28 go-live commit (29 Nov 2026) cleared the flag; the entry keeps the record and says so below
    assert "Amended 29 Nov 2026 (J28 go-live commit" in entry and "no longer PENDING" in entry
    for change in seed:
        assert change.id.split("+")[0] in entry, f"the entry does not name the change {change.id}"


def test_the_entry_called_the_change_table_every_paper_change():
    """N1 of the review: ``PAPER_CHANGES`` is not every paper change. The entry says what it holds and what it leaves out, names the paper-path files that
    are on the list, and no text of the build (the entry's title, the day file, the module) calls the table 'every paper change'."""
    entry = _entry()
    holds = _section(entry, "**What the table holds, said plainly", "A table in code, never rows")
    for needle in ("not every paper change", "`32c4ed56`", "`c621dc5e`", "D12", "S1, P1 and N1", "`PAPER_PATH_PREFIXES`", "R1 step 1 and option A", "the join's"):
        assert needle in holds, f"the entry does not say {needle!r} about the table"
    pc = _module("tbot.research.paper_changes")
    for name in ("src/tbot/app.py", "src/tbot/data/webull_held_read.py", "src/tbot/data/webull_quotes.py"):
        assert name in pc.PAPER_PATH_PREFIXES, f"{name} is not on the paper-path list the entry names"
    assert "a dated log of every paper change" not in entry and "dated list of every paper change" not in entry
    for path in ("src/tbot/research/paper_changes.py", "scripts/daily_rule_review.py", "docs/rules-daily/README.md"):
        text = (ROOT / path).read_text()
        assert "dated log of every paper change" not in text, f"{path} still calls the table every paper change"


def test_the_entry_claimed_the_old_clean_session_rule():
    """S6: a clean session is one whose host clock READ ok (unknown is not clean), not degraded over the whole era, and whose replay matches the bot. The
    first text said 'the host clock not FAST or SLOW', which let an unmeasured day count."""
    entry = _entry()
    assert "the host clock not FAST or SLOW" not in entry
    for needle in ("the host clock READ ok that day", "unknown is not clean", "not degraded over the whole era", "which must lie on 15 clean sessions",
                   "p = 1 for a member that has no p-value", "the first day of the run of day files that carry the current version"):
        assert needle in entry, f"the entry does not say {needle!r}"


def test_the_entry_left_out_the_limits_of_the_review():
    """N9 and N10 (E2 hashes the files on disk at the end of ``build()``; a FIFO under ``src/tbot`` would block ``open()``), N6 and N7 (a typed limit and
    the ranking's CUTOFF row) and the check of the P2 arm against the real engine (part (b): RL's ``decide``, nine paths, no Monday lot yet) are said under Not
    claimed; N2 and N3 are said in the fix round."""
    entry = _entry()
    claimed = _section(entry, "**Not claimed.**", "**Not locked to paper in code, said plainly.**")
    for needle in ("at the END of `build()`", "a merge during the boot would be named as loaded", "a FIFO there would block `open()`",
                   "`Limits(max_open=5, capital=2000.0)`", "`totals()` leaves the modelled candidates out",
                   "the table and the REAL `Engine` give the same exit on nine paths", "the 27 Nov reproduction holds with RL's `decide`",
                   "no real lot of a Monday has been replayed yet"):
        assert needle in claimed, f"Not claimed does not say {needle!r}"
    fix = _section(entry, "**Fix round 1 (27 Nov 2026", "Files:")
    for needle in ("N2 (the ancestor check", "N3 (the join adds the rows)", "Part (b) is NOT in this paragraph"):
        assert needle in fix, f"the fix round does not say {needle!r}"


def test_the_entry_had_no_fix_round_paragraph_for_the_review():
    """The fix round has its own paragraph with every item of the review that was fixed, the step 0 merge, and the tests that guard each item, and it ends
    before ``Files:``. The review's verdict is said there and not in the gates paragraph."""
    entry = _entry()
    fix = _section(entry, "**Fix round 1 (27 Nov 2026", "Files:")
    for needle in ("MERGE AFTER FIXES", "`9ece1ad7`", "**S3**", "**S4**", "**S5**", "**S6**", "**S7**", "**S8**", "**S9**", "**S10**", "**S11**", "**S12**",
                   "**S13**", "**N1**", "**N5**", "**N8**", "`wa-rules-2`", "M06", "M07", "M18", "M26"):
        assert needle in fix, f"the fix round paragraph does not hold {needle!r}"
    ea = _module("tbot.research.evening_arms")
    assert ea.RULES_TAG == "wa-rules-3" and "`wa-rules-3`" in fix, "part (b) moved the arms version to wa-rules-3 and the fix round says so"
    names = set(re.findall(r"`(test_\w+)`", fix))
    known: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        known |= set(re.findall(r"^def (test_\w+)", path.read_text(), re.M))
    assert len(names) >= 30 and not sorted(names - known), f"the fix round names tests that do not exist: {sorted(names - known)}"
    assert "MERGE AFTER FIXES" not in _section(entry, "**Gates, said plainly.**", "**Rollback.**")


def test_the_entry_had_no_part_b_paragraph_for_the_merge_of_rl():
    """Part (b) has its own paragraph (inside the fix round, before ``Files:``): the step 0 merge with its four conflicts, S1, S2, N4 and E1 with the tests
    that guard each, the reproduction against the stop tester (hindsight), what the red and the green runs counted, the mutants, and what was not run. It
    does not claim a verdict nobody gave, and it says the pending rows are pending."""
    entry = _entry()
    part = _section(entry, "**Fix round 1, part (b) (27 Nov 2026", "Files:")
    for needle in ("`2c1a51ef`", "`18bdc9a3`", "`47ec62e3`", "`507332fc`", "`src/tbot/research/what_if_ladder.py` takes RL's version",
                   "`tests/test_what_if_ladder.py`", "`tests/test_what_if_ladder_claude_md_entry.py`", "`tests/test_long_term_stop_10_claude_md_entry.py`",
                   "`CLAUDE.md` merged with no conflict", "(S1)", "(S2)", "(N4)", "(E1)", "`wa-rules-3`", "fourteen in all", "PENDING", "`stop-2readings`",
                   "`first-entry-20`", "`build-id-token`", "`more-warm-batches`", "option A", "T-STAMP", "NOT every paper change", "stop_previous_bid=",
                   "stop_memory=", "next_stop_reading", "`friday_dials()`", "the reproduction against the stop tester", "0 of 5 lots", "hindsight",
                   "plain 10% -$95", "+$35", "the builder's own run, not an independent verifier's",
                   "the second adversarial review of part (b), the independent verifier and the full suite", "a delta verifier of RL's round 2"):
        assert needle in part or needle.lower() in part.lower(), f"the part (b) paragraph does not say {needle!r}"
    assert "VERIFIED" not in part and "MERGE AFTER FIXES" not in part, "the part (b) paragraph claims a verdict nobody gave for W3 (RL's own is said in lower case)"
    names = set(re.findall(r"`(test_\w+)`", part))
    known: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        known |= set(re.findall(r"^def (test_\w+)", path.read_text(), re.M))
    assert len(names) >= 25 and not sorted(names - known), f"part (b) names tests that do not exist: {sorted(names - known)}"
    for func in re.findall(r"^def (test_\w+)", (ROOT / "tests" / "test_evening_arms_fix_round_1_part_b.py").read_text(), re.M):
        assert f"`{func}`" in entry, f"{func} of the part (b) file is not named in the entry"


def test_the_entry_gave_a_figure_the_fixture_does_not_hold():
    """The reproduction against the stop tester: the entry's four totals are the fixture's, and his target's interval is what the exact method gives."""
    import json

    fixture = json.loads((ROOT / "tests" / "fixtures" / "evening_arms_2026_11_27.json").read_text())
    totals = fixture["tester_totals"]
    entry = _entry()
    assert (totals["plain10"]["net"], totals["plain15"]["net"], totals["plain20"]["net"], totals["his_2readings"]["net"]) == (-95.0, -10.0, -45.0, 35.0)
    for needle in ("plain 10% -$95", "plain 15% -$10", "plain 20% -$45", "+$35"):
        assert needle in entry, f"the entry does not give {needle!r}"
    tr = _module("tbot.research.target_record")
    low, high = tr.clopper_pearson(2, 6)
    assert round(100 * low) == 4 and round(100 * high) == 78 and "2 of 6" in entry and "4% to 78%" in entry


def test_the_entry_claimed_a_second_bot_loaded_module():
    """Only ``tbot.ops.build_id`` is loaded by the bot: exactly one module of ``src`` imports it (``app.py``), and no other new module is imported by
    anything outside ``tbot.research`` and the review script."""
    importers = []
    for path in (ROOT / "src" / "tbot").rglob("*.py"):
        text = path.read_text()
        if re.search(r"^\s*(from|import)\s+tbot\.ops\.build_id\b|^\s*from\s+tbot\.ops\s+import\s+build_id\b", text, re.M):
            importers.append(path.relative_to(ROOT).as_posix())
    assert importers == ["src/tbot/app.py"], importers
    for name in ("evening_arms", "paper_changes", "change_response", "target_record", "cycle_spots"):
        users = [p.relative_to(ROOT).as_posix() for p in (ROOT / "src" / "tbot").rglob("*.py")
                 if re.search(rf"\btbot\.research\.{name}\b|from tbot\.research import [^\n]*\b{name}\b", p.read_text()) and p.name != f"{name}.py"]
        assert all(u.startswith("src/tbot/research/") for u in users), (name, users)
    assert "Only one part is loaded by the bot" in _entry()


def test_the_entry_said_the_order_sites_moved():
    engine, app = (ROOT / "src/tbot/engine.py").read_text(), (ROOT / "src/tbot/app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in _entry()


def test_the_entry_claimed_a_pin_or_a_setting_the_code_does_not_have():
    entry = _entry()
    paragraph = _section(entry, "**Not locked to paper in code, said plainly.**", "**Gates, said plainly.**")
    assert "No setting, no `TBOT_*` variable, no pin and no profile check" in paragraph and "No new `DEFAULTS` key" in paragraph
    from tbot import config

    for key in ("evening_arms_enabled", "evening_table_enabled", "build_line_enabled", "paper_changes_enabled"):
        assert key not in config.DEFAULTS, f"{key} is a DEFAULTS key: the entry says this build adds none"


# ---------------------------------------------------------------------------------------------- the entry's lists
def test_the_entry_named_a_test_or_a_file_that_does_not_exist():
    entry = _entry()
    files = _section(entry, "Files:", "Tests named after the mistake:")
    for path in re.findall(r"`((?:src|tests|scripts|docs)/[^`]+)`", files):
        if path.endswith("test_evening_arms_claude_md_entry.py") or "docs/audit" in path:
            continue
        assert (ROOT / path).exists(), f"the entry names {path}, which is not in the tree"
    tests = entry[entry.index("Tests named after the mistake:"):]
    names = set(re.findall(r"`(test_\w+)`", tests))
    assert len(names) >= 90, f"the entry names {len(names)} tests"
    known: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        known |= set(re.findall(r"^def (test_\w+)", path.read_text(), re.M))
    missing = sorted(names - known)
    assert not missing, f"the entry names tests that do not exist: {missing}"


def test_the_entry_missed_a_test_of_the_build():
    """Every test function of the build's own test files is named in the entry."""
    entry = _entry()
    for name in ("test_build_id", "test_paper_changes", "test_evening_arms_replay", "test_evening_before_after", "test_evening_arms_script",
                 "test_evening_target_record", "test_evening_arms_cannot_reach_the_live_desk", "test_evening_arms_fix_round_1",
                 "test_evening_arms_fix_round_1_part_b"):
        for func in re.findall(r"^def (test_\w+)", (ROOT / "tests" / f"{name}.py").read_text(), re.M):
            assert f"`{func}`" in entry, f"{name}.py::{func} is not named in the entry"


def test_the_entry_left_a_placeholder_or_a_verdict_nobody_gave():
    raw = _raw()
    for marker in ("{{", "}}", "<<", "TODO", "TBD", "XXX"):
        assert marker not in raw, f"the entry holds {marker!r}"
    gates = _section(_entry(), "**Gates, said plainly.**", "**Rollback.**")
    assert "VERIFIED" not in gates and "MERGE AFTER FIXES" not in gates, "the gates paragraph claims a verdict that nobody has given"
    for needle in ("Not run by the builder", "independent verifier", "full suite"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"


def test_the_entry_left_out_a_part_of_its_form():
    entry = _entry()
    for part in ("**His words", "**Readings, said plainly", "**What was wrong.**", "**What changes.**", "**What the real ledger says", "**Not claimed.**",
                 "**Not locked to paper in code, said plainly.**", "**Gates, said plainly.**", "**Rollback.**", "**Deployment.**", "Files:",
                 "Tests named after the mistake:"):
        assert part in entry, f"the entry has no {part}"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    env = _clean_env()
    env["GIT_CEILING_DIRECTORIES"] = str(pathlib.Path(cwd).resolve().parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env, check=False)


def _order() -> dict:
    """The four steps of the stated order, parsed from the Rollback paragraph: ``part_b`` (the commits after the merge of RL, newest first), ``rl`` (the merge of
    RL, reverted with ``-m 1``), ``part_a`` (the entry commit of part (a), then its commits after the merge of ``base_tsla``, newest first) and ``merge`` (that
    merge, reverted with ``-m 2``). The commit that last edited this test is reverted first and is not named."""
    entry = _entry()
    paragraph = _section(entry, "**Rollback.**", "**Deployment.**")
    plain = re.findall(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert len(plain) == 2, f"the entry states {len(plain)} plain `git revert --no-commit ...` lists, not two (part (b) and part (a))"
    assert f"`git revert --no-commit -m 1 {RL_MERGE}`" in paragraph, "the entry does not take the merge of RL out with -m 1"
    assert f"`git revert --no-commit -m 2 {MERGE}`" in paragraph, "the entry does not take the merge of base_tsla out with -m 2"
    assert "`git log --oneline -- tests/test_evening_arms_claude_md_entry.py`" in paragraph
    positions = [paragraph.index(f"`git revert --no-commit {plain[0]}`"), paragraph.index(f"`git revert --no-commit -m 1 {RL_MERGE}`"),
                 paragraph.index(f"`git revert --no-commit {plain[1]}`"), paragraph.index(f"`git revert --no-commit -m 2 {MERGE}`")]
    assert positions == sorted(positions), "the four steps are not in the order part (b), RL, part (a), the merge of base_tsla"
    return {"part_b": plain[0].split(), "rl": RL_MERGE, "part_a": plain[1].split(), "merge": MERGE}


def _all_shas(order: dict) -> list[str]:
    return [*order["part_b"], order["rl"], *order["part_a"], order["merge"]]


def test_the_entry_named_a_commit_that_does_not_exist():
    order = _order()
    assert tuple(order["part_b"]) == PART_B_COMMITS, f"the entry's part (b) {order['part_b']} is not the commits of part (b) {PART_B_COMMITS}"
    assert tuple(order["part_a"]) == (ENTRY_A, *FIX_COMMITS), f"the entry's part (a) {order['part_a']} is not the entry commit and the commits of part (a)"
    shas = _all_shas(order)
    assert len(shas) == len(set(shas)) >= 12 and len(PART_B_COMMITS) >= 5
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, MERGE, RL_MERGE, RL_HEAD, FIRST_BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


def test_a_commit_of_the_build_was_left_out_of_the_order():
    """The order names EVERY commit between the merge of RL and the commit that last edited this test (part (b)), and every commit between the merge of
    ``base_tsla`` and the entry commit of part (a) (part (a)), nothing more: the commits before each merge go out with the merge, reverted with ``-m``."""
    order = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", ENTRY_TEST).stdout.strip()
    assert last.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {ENTRY_TEST}"
    listed = _git(ROOT, "rev-list", "--no-merges", f"{RL_MERGE}..{last}^").stdout.split()
    assert {s[:8] for s in listed} == set(order["part_b"]), f"the order and the history of part (b) differ: {sorted({s[:8] for s in listed} ^ set(order['part_b']))}"
    first = _git(ROOT, "rev-list", "--no-merges", f"{MERGE}..{ENTRY_A}^").stdout.split()
    assert {s[:8] for s in first} == set(FIX_COMMITS), f"the commits of part (a) differ: {sorted({s[:8] for s in first} ^ set(FIX_COMMITS))}"
    parents = _git(ROOT, "rev-list", "--parents", "-n", "1", RL_MERGE).stdout.split()
    assert [p[:8] for p in parents[1:]] == [ENTRY_A, RL_HEAD], "the merge of RL is not (the head of part (a), RL's fix round 2 head)"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the module
    docstring), in the four steps the entry states: that commit and the commits of part (b); the merge of RL with ``-m 1``; the commits of part (a); the merge
    of ``base_tsla`` with ``-m 2``. It applies with no conflict and the whole tree is the base's afterwards, with nothing left behind. A sha that is not a
    commit FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    order = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *_all_shas(order)):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", ENTRY_TEST)
    assert last.returncode == 0 and last.stdout.strip().startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {ENTRY_TEST}"
    entry_commit = last.stdout.strip()
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
    steps = (
        ("part (b)", ["revert", "--no-commit", entry_commit, *order["part_b"]]),
        ("the merge of RL", ["revert", "--no-commit", "-m", "1", order["rl"]]),
        ("part (a)", ["revert", "--no-commit", *order["part_a"]]),
        ("the merge of base_tsla", ["revert", "--no-commit", "-m", "2", order["merge"]]),
    )
    for name, args in steps:
        done = _git(clone, *args)
        assert done.returncode == 0, f"git {' '.join(args)} ({name}) failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
    assert not (clone / "src/tbot/ops/build_id.py").exists() and not (clone / "src/tbot/research/evening_arms.py").exists()


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order test must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert. Since the 5 Dec 2026
    removal (plan X13) the anchor is the pinned commit ``ORDER_AT``, which edited this file, not whatever commit edits it last."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test_the_stated_revert_order_did_not_apply")
    calls = [[a.value if isinstance(a, ast.Constant) else ("ORDER_AT" if isinstance(a, ast.Name) and a.id == "ORDER_AT" else None) for a in c.args[1:]]
             for c in ast.walk(func) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_git"]
    assert ["log", "-1", "--format=%H", "ORDER_AT", "--", None] in calls, "the order is not applied at the pinned commit that edited this test"
    assert ["checkout", "--detach", "-q", None] in calls
    assert not [c for c in calls if "HEAD" in c], "the order was tried at HEAD"
    assert re.fullmatch(r"[0-9a-f]{8}", ORDER_AT), "the anchor is not a pinned short sha"


def test_the_order_anchor_was_not_a_commit_that_edited_this_test():
    """``ORDER_AT`` must be a commit that edited THIS file (a pinned anchor that names any other commit would apply the order on a tree the entry
    does not describe). With no ``.git`` (an export) it is skipped."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    full = _git(ROOT, "rev-parse", f"{ORDER_AT}^{{commit}}")
    assert full.returncode == 0, f"{ORDER_AT} is not a commit here"
    touched = _git(ROOT, "log", "-1", "--format=%H", full.stdout.strip(), "--", ENTRY_TEST).stdout.strip()
    assert touched == full.stdout.strip(), f"{ORDER_AT} did not edit {ENTRY_TEST}"


def test_the_stated_order_was_not_newest_first():
    """Each commit in each stated list is an ancestor of the one before it, so a revert in that order never meets a later edit of the same lines first.
    Held to git (skipped with no ``.git``)."""
    order = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for shas in (order["part_b"], order["part_a"]):
        for newer, older in itertools.pairwise(shas):
            assert _git(ROOT, "merge-base", "--is-ancestor", older, newer).returncode == 0, f"{older} is not an ancestor of {newer}: the order is not newest first"
    assert _git(ROOT, "merge-base", "--is-ancestor", ENTRY_A, RL_MERGE).returncode == 0 and _git(ROOT, "merge-base", "--is-ancestor", MERGE, ENTRY_A).returncode == 0
