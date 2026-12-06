"""The CLAUDE.md entry of R1 step 1 (more of the affordable ``long_term`` window read every read, 26 Nov 2026), held to the code, the repository and the transcript.

The entry is "More of the affordable ``long_term`` window is read every read: the warm pass asks 9 batches ... (R1 step 1, 26 Nov 2026)", filed in section 2
right after the P1 entry. Beside it stand a dated note at the end of the 18 Nov chain entry and one at the end of the 20 Nov chain entry. These tests read text. They keep
an edit from putting a paraphrase in his mouth, tie each claim about a constant, a line, a key, a file, a test, a count and a rollback to the tree, and keep the
dated notes where the older entries can be found. Each test is named after the mistake it prevents.

**Fix round 1 (26 Nov 2026).** The entry has a last paragraph, "Fix round 1", that answers the adversarial review. The tests below read it as part of the entry: the
quotations of the question and the two option texts are held to the transcript, every backticked test name in the whole entry is held to the tree, the commit order includes the
commits of the fix round, and the claims about the 429 memory, the slow-read bound, the one-edit rollback and the stock-print and listing counts are held to the code.

**Join-safe by construction** (the pattern of ``tests/test_remove_pyth_claude_md_entry.py``). Other items' entries land beside this one at the join. So (1) the entry's
text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the stated revert order is
APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this file>``), never at HEAD; and (3) a
sha that is not a commit FAILS when a ``.git`` exists (a skip is for an export with no git at all).
"""
from __future__ import annotations

import ast
import datetime as dt
import itertools
import json
import mmap
import os
import pathlib
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
ENTRY_TEST = "tests/test_more_tesla_warm_batches_claude_md_entry.py"
ORDER_AT = "65937bf6"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = "- **More of the affordable `long_term` window is read every read: the warm pass asks 9 batches, 7 of them for the window"
P1 = "- **The Pyth standby price source was removed: the bot asks nobody for a TSLA price it cannot read (P1, 26 Nov 2026)"
LOOP = "- **Loop timing, 20 Nov 2026: a line that names the step that made a cycle late (N2)"
NINE_B = "- **Webull chain, 18 Nov 2026: the warm band reads `long_term`'s window first (item 9b)"
TWENTY = "- **Webull chain, 20 Nov 2026: the warm split 4/2 (N5)"
BASE = "1590431c"
"""The live ``base_tsla`` this build was made on: the head of P1 (the Pyth removal, 26 Nov 2026)."""
CODE_COMMITS = ("245e2b85", "cb0fff3c", "3c89c23b", "445903fe", "540251bb", "7ebde61a", "73f5ff75", "7c5839c3")
"""The commits of this build before the commit that last edited this test, newest first: fix round 1's test fix and docstring figure, its code and its tests first, the first text of the entry (it edited this test
too), then the first build. The commit that last edited this test is reverted first and is not named (it cannot name itself)."""
TESTS_FILE = "tests/test_webull_chain_more_warm_batches.py"
POINTER = "*Amended 26 Nov 2026 (R1 step 1; the entry \"More of the affordable `long_term` window is read every read\" below in this section).*"

# His four choices in two dialogs of Thu 26 Nov 2026: each is the option he chose, with the text the bot gave it (`toolUseResult.answers` of the transcript).
WORDS = (
    ("2026-11-26 11:40:00", "Yes, research it"),
    ("2026-11-26 14:13:12", "Yes, build step 1 (Recommended)"),
    ("2026-11-26 14:13:12", "1,500 a minute, no streaming"),
    ("2026-11-26 14:15:37", "Step 1, then step 2 (Recommended)"),
)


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


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 2 (data honesty), after the P1 entry it follows and before the loop-timing entry: the only position that survives other entries landing beside it."""
    at = CLAUDE.index
    assert at("## 2. Data honesty") < at(NINE_B) < at(TWENTY) < at(P1) < at(LEAD) < at(LOOP) < at("## 3. The model boundary")


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry is cut at the first top-level bullet that follows it. Plant a neighbour after it (another build merged into the join) and require the same text, the
    same names and the same revert order."""
    _begin, end = _bounds(CLAUDE)
    neighbour = ("\n- **ZZPLANTED-NEIGHBOUR (join test).** Not this entry.\n\n"
                 "  Files: `src/tbot/zz_not_this.py`. Tests: `tests/test_zz_not_this.py`. Tests named after the mistake: "
                 "`test_zz_not_this_one`, `test_zz_nor_this_one`.\n")
    planted = CLAUDE[:end] + neighbour + CLAUDE[end:]
    assert _entry(planted) == _entry(CLAUDE)
    assert "ZZPLANTED" not in _entry(planted) and "zz_not_this" not in _entry(planted)


def test_a_dated_note_was_filed_outside_the_entry_it_amends():
    """The two dated notes stand INSIDE the entries they amend, at their ends, after the notes those entries already hold, and say what no longer holds and that the old
    text stays as the record."""
    begin, end = _bounds(CLAUDE, NINE_B)
    nine = CLAUDE[begin:end]
    assert nine.count(POINTER) == 1 and nine.index(POINTER) > nine.index("*Amended 20 Nov 2026 (N5 and N23 P3;"), "the note is not after the N5 note"
    note = _flat(nine[nine.index(POINTER):])
    for needle in ("`WARM_REQUESTS_FALLBACK`", "`WARM_PRIORITY_FALLBACK`", "4 for the window and 2 for the rest", "9 batches, 7 of them for the window",
                   "no longer holds", "3 more requests", "The text above stays as the record of 18 Nov."):
        assert needle in note, f"the note on the 18 Nov entry does not say {needle!r}"
    begin, end = _bounds(CLAUDE, TWENTY)
    twenty = CLAUDE[begin:end]
    assert twenty.count(POINTER) == 1 and twenty.index(POINTER) > twenty.index("*Amended 22 Nov 2026 (wave 3: step 1 of F-N4).*"), "the note is not after the F-N4 note"
    note = _flat(twenty[twenty.index(POINTER):])
    for needle in ("Q5, more warm requests per read, is not built", "no longer holds", "9 warm batches", "7 for the window, 2 for the rest", "`WARM_PRIORITY_FALLBACK`",
                   "The text above stays as the record of 20 Nov."):
        assert needle in note, f"the note on the 20 Nov entry does not say {needle!r}"


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _answer_at(mm: mmap.mmap, words: str, stamp: str) -> bool:
    """True when a record of the transcript holds ``words`` as the WHOLE of one of his answers in a dialog (``toolUseResult.answers``), and its Eastern time is ``stamp``.
    A record that merely quotes them (the coordinator's relay of his answers, an agent's report) is another kind of record, or has another time, and does not count."""
    needle = json.dumps(words, ensure_ascii=False)[1:-1].encode()
    seen: set[int] = set()
    at = mm.find(needle)
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen:
            seen.add(start)
            if b'"type":"user"' in mm[start:start + 3000] and b'"answers"' in mm[start:end]:
                try:
                    record = json.loads(mm[start:end])
                except ValueError:
                    record = {}
                result = record.get("toolUseResult")
                answers = result.get("answers") if isinstance(result, dict) else None
                when = record.get("timestamp")
                if isinstance(answers, dict) and words in [str(v) for v in answers.values()] and when:
                    moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET)
                    if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                        return True
        at = mm.find(needle, end)
    return False


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation of his in the entry is the whole of one of his answers in a dialog, at the time the entry gives (Eastern). A paraphrase inside quote marks reached this
    file as his words more than once (RULES-6). Skipped where the session transcript is not on the machine (set TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    missing = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in WORDS:
            if not _answer_at(mm, words, stamp):
                missing.append((stamp, words))
    assert not missing, f"an answer of his is not in the transcript at the time the entry gives: {missing}"


# The text the bot gave: what the question about step 1 said, and the two options of the question about how far to go (`toolUseResult.questions` of the transcript).
DIALOG_TEXTS = (
    ("2026-11-26 14:13:12", "Yes, build step 1 (Recommended)",
     "about 37 requests a minute instead of 34, only on reads where nothing failed, and it stops at once on any 'too many requests' answer from Webull."),
    ("2026-11-26 14:15:37", "Step 1, then step 2 (Recommended)",
     "Step 1 live Monday. Step 2 follows after one clean session of step 1 (no 'too many requests' answer). About 41 of 1,500 a minute. A fuller and fresher record; no trade change is expected."),
    ("2026-11-26 14:15:37", "Step 1, then step 2 (Recommended)", "As you approved. Decide on step 2 after Monday's session."),
)


def _dialog_text_at(mm: mmap.mmap, answer: str, stamp: str, text: str) -> bool:
    """True when the record that holds his answer ``answer`` at ``stamp`` (Eastern) also holds ``text`` inside one question or one option description of the same dialog."""
    needle = json.dumps(answer, ensure_ascii=False)[1:-1].encode()
    at = mm.find(needle)
    seen: set[int] = set()
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen:
            seen.add(start)
            if b'"type":"user"' in mm[start:start + 3000] and b'"answers"' in mm[start:end]:
                try:
                    record = json.loads(mm[start:end])
                except ValueError:
                    record = {}
                result = record.get("toolUseResult")
                when = record.get("timestamp")
                if isinstance(result, dict) and when:
                    moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET)
                    if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                        for question in result.get("questions", []):
                            pool = [str(question.get("question", ""))] + [str(o.get("description", "")) for o in question.get("options", [])]
                            if any(text in piece for piece in pool):
                                return True
        at = mm.find(needle, end)
    return False


def test_a_quoted_option_text_is_not_in_the_transcript():
    """The question and the two option texts the entry quotes (SF6 and SF2 of the review) are the bot's own words of the dialog, and they stand in the transcript, in the record
    of his answer, at the time the entry gives. The entry also holds each of them. Skipped where the session transcript is not on the machine."""
    entry = _entry()
    for _stamp, _answer, text in DIALOG_TEXTS:
        assert text in entry, f"the entry does not quote {text!r}"
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    missing = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, answer, text in DIALOG_TEXTS:
            if not _dialog_text_at(mm, answer, stamp, text):
                missing.append((stamp, text))
    assert not missing, f"a text the entry quotes is not in the dialog of the transcript: {missing}"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The entry quotes his four answers as the text of the options he chose, at the time he chose them, and quotes nothing else as his: every timed quotation in it is one
    of the four, and it says that he typed none of them."""
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly.**")
    for stamp, text in WORDS:
        assert f"{stamp[11:]} ET" in words and f'"{text}"' in words, f"his answer of {stamp[11:]} ET is not in the entry as he gave it"
    quoted = re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,420}: "', entry)
    assert sorted(quoted) == sorted(stamp[11:] for stamp, _ in WORDS), quoted
    for needle in ("`toolUseResult.answers`", "he typed none of them", "Thu 26 Nov", "26 Nov 2026"):
        assert needle in words or needle in entry, f"the entry does not say {needle!r}"


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: "Yes, build step 1" is a yes to the change the question described and to nothing wider; the live date after Friday's close is the
    coordinator's plan; "Step 1, then step 2" is NOT a yes to step 2's own raise; "1,500 a minute, no streaming" does not raise the cap; the brief's defaults answered its
    open questions, not he."""
    entry = _entry()
    readings = _section(entry, "**Readings, said plainly.**", "**What was measured")
    for needle in ("(1)", "(2)", "(3)", "(4)", "(5)", "is read as", "a described change of the request rate on his key", "nothing wider", "Friday's session", "measured \"before\" day",
                   "the coordinator's plan and not his word", "NOT read as his yes to step 2's own raise", "the cap of 240 stays", "no stream is built",
                   "the brief's open questions were answered with its defaults, not by him", "f1"):
        assert needle.replace("the brief's", "The brief's") in readings or needle in readings, f"the readings do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the code and the tree
def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of this build, none is listed twice, every test the new file defines is listed, and every file in
    the Files line is on the tree."""
    entry = _entry()
    files = entry[entry.index("**Files and tests.**"):entry.rindex("**Fix round 1 (26 Nov 2026")]
    tail = files[files.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) == len(set(names)), "a test name is listed twice"
    corpus = " ".join((ROOT / "tests" / n).read_text() for n in ("test_webull_chain_more_warm_batches.py", "test_more_tesla_warm_batches_claude_md_entry.py"))
    for name in names:
        assert f"def {name}(" in corpus, f"{name} is not a test of this build"
    defined = set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / TESTS_FILE).read_text(), re.M))
    assert len(defined) == 40, sorted(defined)
    assert defined <= set(names), f"the entry leaves out tests of the build: {sorted(defined - set(names))}"
    listed = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/.]+\.(?:py|json))`", files)
    # a name mentioned anywhere in the entry is a test of this build or of a test file the Files line names (a test it CHANGED)
    named_files = " ".join((ROOT / rel).read_text() for rel in listed if rel.startswith("tests/") and rel.endswith(".py"))
    for name in set(re.findall(r"`(test_[a-z0-9_]+)`", entry)):
        assert f"def {name}(" in corpus or f"def {name}(" in named_files, f"{name} (named somewhere in the entry) is not a test the entry's Files line names"
    assert len(listed) >= 7, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel


def test_the_entry_claimed_a_constant_the_code_does_not_have():
    """The entry names four constants with their values, the two counters, the helper that decides the counts, the four ``last_cycle_stats`` keys and the unchanged limits.
    Hold each to the code."""
    entry = _entry()
    for needle in ("`WARM_REQUESTS_PER_CYCLE` is 9 (it was 6)", "`WARM_PRIORITY_BATCHES` is 7 (it was 4)", "`WARM_REQUESTS_FALLBACK` 6", "`WARM_PRIORITY_FALLBACK` 4",
                   "`WARM_CLEAN_MAX_PRE_WARM_S` 4.0", "`_resolve_warm_counts`", "`_BUILTIN_WARM_FALLBACK`", "`_latch_rate_limit`", "`rate_limits_seen`", "`_cycle_other_failed`",
                   "`_warm_counts_for_this_read`", "`_note_request_outcome`", "`_cycle_outcomes_seen`", "`_cycle_failed_requests`", "`warm_cap_used`", "`warm_priority_used`",
                   "`warm_regime`", "`pre_warm_failed_requests`", "`pre_warm_s`", "`CHAIN_TIMING_RECORD`", "5/1", "240", "0.3 s"):
        assert needle in entry, f"the entry does not say {needle!r}"
    import tbot.data.webull_chain as wc

    assert (wc.WARM_REQUESTS_PER_CYCLE, wc.WARM_PRIORITY_BATCHES, wc.WARM_REQUESTS_FALLBACK, wc.WARM_PRIORITY_FALLBACK) == (9, 7, 6, 4)
    assert wc.WARM_CLEAN_MAX_PRE_WARM_S == 4.0 and wc._BUILTIN_WARM_FALLBACK == (6, 4)
    assert wc.SNAPSHOT_REQUESTS_PER_60S == 240 and wc.HOT_MIN_COVERAGE == 0.90 and wc.CHAIN_RETRIES == 2
    source = (ROOT / "src" / "tbot" / "data" / "webull_chain.py").read_text()
    for name in ("def _warm_counts_for_this_read", "def _note_request_outcome", "def _resolve_warm_counts", "def _latch_rate_limit", "self._cycle_outcomes_seen = 0",
                 "self._cycle_failed_requests = 0", "self._cycle_other_failed = 0"):
        assert name in source, f"webull_chain.py has no {name}"
    for key in ("warm_cap_used", "warm_priority_used", "warm_regime", "pre_warm_failed_requests", "pre_warm_s"):
        assert f'"{key}": None' in source, f"last_cycle_stats has no {key}"
    for name in ("WARM_REQUESTS_FALLBACK", "WARM_PRIORITY_FALLBACK", "WARM_CLEAN_MAX_PRE_WARM_S"):
        assert name in wc.__all__
    quotes = (ROOT / "src" / "tbot" / "data" / "webull_quotes.py").read_text()
    assert "def rate_limits_seen" in quotes and "self._rate_limits_seen += 1" in quotes, "webull_quotes.py has no 429 counter"
    assert "src/tbot/app.py` is not edited" in entry


def test_the_entry_gave_a_counts_line_the_code_does_not_write():
    """The example line of the entry is the line the code writes: it fits the regular expression of the build's own tests and the template in the source."""
    entry = _entry()
    example = re.search(r"`(webull_chain: warm counts this read: [^`]+)`", entry)
    assert example, "the entry gives no example of the counts line"
    from tests.test_webull_chain_more_warm_batches import COUNTS_LINE

    assert COUNTS_LINE.fullmatch(example.group(1)), example.group(1)
    source = (ROOT / "src" / "tbot" / "data" / "webull_chain.py").read_text()
    assert ('"webull_chain: warm counts this read: batches %d, priority %d, regime %s, option requests "\n'
            '                     "before the warm pass %d, failed %s, elapsed before the warm pass %.1fs"') in source


def test_the_entry_called_a_guard_gap_a_guarantee():
    """The risks say what the guard does NOT do: a failure that starts inside the warm pass does not recall the extras, the one-at-a-time path and a replaced ``_ask`` read as
    unknown, a prod profile sends the extras to the rest class. The not-claimed paragraph says the live figures are the first session's to measure and that the fast regime
    may not hold."""
    entry = _entry()
    risks = _section(entry, "**Risks, said plainly.**", "**Not claimed.**")
    for needle in ("A 429 still opens the reader's breaker for 900 s", "INSIDE the warm pass does not recall the extra batches", "at most 3 extra requests a read", "`scripts/measure_webull_chain.py`",
                   "prod profile", "may cause temporary IP-level blocking"):
        assert needle in entry, f"the entry does not say {needle!r}"
    assert "(2)" in risks and "(4)" in risks and "(8)" in risks
    assert "up to 9 more requests" not in entry, "the entry still claims 9 more requests a read: the warm pass's request cap counts retries and the extras are at most 3 requests"
    claimed = _section(entry, "**Not claimed.**", "**Not locked to paper in code, said plainly.**")
    for needle in ("the first session measures them", "will hold", "Any edge or profit", "step 2"):
        assert needle in claimed, f"the not-claimed paragraph does not say {needle!r}"


def test_the_entry_lead_said_paper_only_for_a_change_that_applies_on_every_profile():
    """The four constants have no switch and no profile test. The lead must not say "paper account only"."""
    lead = _entry()[:_entry().index("**His words")]
    assert "paper account only" not in lead.lower(), "the lead says paper account only for a change that applies on every profile"
    assert "it applies on every profile" in lead and "not locked to paper in code" in lead
    locked = _section(_entry(), "**Not locked to paper in code, said plainly.**", "**Gates, said plainly.**")
    assert "no settings row, no `TBOT_*` variable, no pin of their own" in locked


def test_the_gates_paragraph_said_a_gate_that_was_not_run():
    """The builder ran its own mutants and the families of tests; the gates paragraph is the builder's own account and claims no verdict. It says that the adversarial review,
    the independent verifier and the full suite on the exact commit were not run by the builder, and that nothing ran against the live bot, the vendor or the data folder."""
    gates = _section(_entry(), "**Gates, said plainly.**", "**Rollback.**")
    for needle in ("Not run by the builder", "adversarial review", "independent verifier", "full suite", "mutants", "Nothing ran against", "killed"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"
    assert "VERIFIED" not in gates and "MERGE AFTER FIXES" not in gates, "the gates paragraph claims a verdict that nobody has given"


def test_the_go_live_checks_left_out_a_field_the_first_session_must_read():
    """The first session after the restart: the counts line, the two lines beside it, the request count, the 60 s window, the 429, the refused reads and the read time, and the
    stop rule with the six conditions of the brief."""
    entry = _entry()
    checks = _section(entry, "**Go-live checks", "**Files and tests.**")
    for number in range(1, 10):
        assert f"({number})" in checks, f"the go-live checks do not hold ({number})"
    for needle in ("warm counts this read", "regime clean", "`warm priority`", "`warm batches`", "option snapshots this read", "snapshot timing", "`window.used`", "HTTP 429",
                   "hot coverage", "stop rule", "`unknown_outcomes`", "`failed_read`", "`slow_read`", "`rate_limited`", "`webull_chain: warm constants`", "cycle_late:",
                   "WARM_REQUESTS_PER_CYCLE", "restart while flat", "elapsed before the warm pass"):
        assert needle in checks, f"the go-live checks do not say {needle!r}"


def test_the_entry_counted_the_new_tests_wrongly():
    """The entry says the new file held 23 test functions (30 items with their parameters) at the first build, and that 23 of the 30 failed on ``1590431c``; it holds 40 test
    functions (57 items) with fix round 1, and 25 of the 57 failed on ``540251bb``. All the counts are held to the tree."""
    entry = _entry()
    text = (ROOT / TESTS_FILE).read_text()
    assert len(re.findall(r"^def test_", text, re.M)) == 40
    done = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", str(ROOT / TESTS_FILE)],
                          cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)
    found = re.search(rf"{re.escape(TESTS_FILE)}: (\d+)", done.stdout) or re.search(r"(\d+) tests? collected", done.stdout)
    assert found, done.stdout[-300:] + done.stderr[-300:]
    assert int(found.group(1)) == 57
    for needle in ("23 test functions", "30 items", "23 of the 30", "40 test functions", "57 items", "25 of the 57"):
        assert needle in entry, f"the entry does not say {needle!r}"


# ---------------------------------------------------------------------------------------------- fix round 1
def test_the_fix_round_paragraph_left_out_a_finding():
    """The last paragraph of the entry answers the adversarial review: it says the verdict, names every should-fix item (SF1 to SF6) and every note (N1 to N12), says what was not
    done, and says what the builder did NOT run (the independent verifier and the full suite)."""
    last = _flat(_raw().split("\n\n")[-1])
    assert last.startswith("**Fix round 1 (26 Nov 2026"), last[:80]
    for tag in [f"(SF{n})" for n in range(1, 7)] + [f"(N{n})" for n in range(1, 13)]:
        assert tag in last, f"the fix-round paragraph does not answer {tag}"
    for needle in ("MERGE AFTER FIXES", "not run by the builder", "independent verifier", "full suite", "mutants", "killed", "survived", "Not done"):
        assert needle.lower() in last.lower(), f"the fix-round paragraph does not say {needle!r}"


def test_the_entry_kept_a_429_stop_the_code_does_not_have():
    """He was told the extra reading "stops at once on any 'too many requests' answer". The entry says what that means in the code: ONE 429 from any request of the reader keeps
    the extras off until the process restarts, a restart brings them back, and the lasting stop is the constant."""
    entry = _entry()
    readings = _section(entry, "**Readings, said plainly.**", "**What was measured")
    for needle in ("ONE 429", "until the process restarts", "restart brings them back", "the lasting stop is the constant"):
        assert needle in readings, f"the readings do not say {needle!r}"
    changes = _section(entry, "**What changes (", "**What does not change.**")
    for needle in ("(3) The memory of a 429", "`WebullQuotes.rate_limits_seen`", "bars lanes have their own breakers", "reads it at the start of every warm pass"):
        assert needle in changes, f"the changes do not say {needle!r}"
    risks = _section(entry, "**Risks, said plainly.**", "**Not claimed.**")
    assert "(6) The memory of a 429 lasts until the process restarts" in risks
    checks = _section(entry, "**Go-live checks", "**Files and tests.**")
    assert "set the constant before the next restart" in checks


def test_the_entry_called_the_slow_read_bound_a_number_nobody_measured():
    """The bound is 4.0 s and the entry says where it comes from (the log of 24 and 25 Nov: the shares of reads over 4.0 s and over 3.0 s, an estimate), that it is ``>`` and not
    ``>=``, and what a slow read costs without it (the review's model)."""
    entry = _entry()
    for needle in ("`WARM_CLEAN_MAX_PRE_WARM_S` 4.0", "1.5 to 3.9 percent", "7.5 to 10.8 percent", "3.6 to 13.7", "12.1 to 19.8", "up to 4.7 s", "`slow_read`"):
        assert needle in entry, f"the entry does not say {needle!r}"
    import tbot.data.webull_chain as wc

    assert wc.WARM_CLEAN_MAX_PRE_WARM_S == 4.0
    source = (ROOT / "src" / "tbot" / "data" / "webull_chain.py").read_text()
    assert "if not pre_warm_s <= WARM_CLEAN_MAX_PRE_WARM_S:" in source, "the bound is not compared with > (a read at exactly the bound is clean)"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(), check=False)


def _order() -> list[str]:
    entry = _entry()
    paragraph = _section(entry, "**Rollback.**", "**Deployment.**")
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the entry states no `git revert --no-commit ...` order"
    assert "`git log --oneline -- tests/test_more_tesla_warm_batches_claude_md_entry.py`" in paragraph
    return found.group(1).split()


def test_the_entry_named_a_commit_that_does_not_exist():
    shas = _order()
    assert tuple(shas) == CODE_COMMITS, f"the entry's order {shas} is not the commits of the build {CODE_COMMITS}"
    assert len(shas) == len(set(shas)) >= 2
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the module docstring), with that commit
    reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards (the head of P1, ``1590431c``), with nothing left behind and the new
    test file gone. A sha that is not a commit FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", ENTRY_TEST)
    assert last.returncode == 0 and last.stdout.strip().startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {ENTRY_TEST}"
    entry_commit = last.stdout.strip()
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
    done = _git(clone, "revert", "--no-commit", entry_commit, *shas)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
    assert not (clone / ENTRY_TEST).exists() and not (clone / TESTS_FILE).exists()
    assert "WARM_REQUESTS_PER_CYCLE = 6" in (clone / "src/tbot/data/webull_chain.py").read_text()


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


def test_the_stated_order_was_not_newest_first():
    """Each commit in the stated order is an ancestor of the one before it, so a revert in that order never meets a later edit of the same lines first. Held to git (skipped
    with no ``.git``)."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for newer, older in itertools.pairwise(shas):
        assert _git(ROOT, "merge-base", "--is-ancestor", older, newer).returncode == 0, f"{older} is not an ancestor of {newer}: the order is not newest first"


def test_the_rollback_said_the_constants_are_the_way_back_and_p1_comes_out_second():
    """The rollback says: no settings row; ONE edit, ``WARM_REQUESTS_PER_CYCLE = 6`` (the share may stay at 7: step 1 is then off and nothing differs from the code of 25 Nov) and a
    restart while flat; by commit, the order above; and that this item sits on P1, so it comes out first."""
    paragraph = _section(_entry(), "**Rollback.**", "**Deployment.**")
    for needle in ("No settings row", "`WARM_REQUESTS_PER_CYCLE = 6`", "ONE edit", "may stay at 7", "step 1 off", "`ValueError` at boot", "restart while flat",
                   "take this item out first", "P1", "the commit that last edited the entry test", f"`{BASE}`", "`445903fe`", "`540251bb`"):
        assert needle in paragraph, f"the rollback paragraph does not say {needle!r}"


P1_ENTRY_TEST = "tests/test_remove_pyth_claude_md_entry.py"
P1_TREE = "b1c52a8e"
"""The live ``base_tsla`` before P1: P1's own order leaves its tree."""
TOP_P1 = "**Amendment of 26 Nov 2026 to the rollback sequence (P1)."
TOP_THIS = "**Amendment of 26 Nov 2026 to the rollback sequence (R1 step 1)."
P1_POINTER = "*Amended 26 Nov 2026 (R1 step 1; the rollback order)."


def _p1_order() -> list[str]:
    """The revert order that P1's own entry states, read from P1's rollback paragraph."""
    entry = _flat(_raw(CLAUDE, P1))
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "P1's entry states no `git revert --no-commit ...` order"
    return found.group(1).split()


def test_the_top_of_the_file_sent_a_reader_to_p1_first():
    """The paragraph at the top of this file ("Amendment of 26 Nov 2026 to the rollback sequence (P1)") says "With P1 joined, take P1 out first". On the head of this item that
    order stops at its second commit with a conflict in CLAUDE.md, because this entry stands in the lines right after P1's entry, which P1's commits delete. A second dated
    paragraph, right after it, says this item comes out first (its order is in its entry; it leaves ``1590431c``) and that P1's order applies after that."""
    top = CLAUDE[:CLAUDE.index("## 1. Time and dates")]
    assert TOP_P1 in top and TOP_THIS in top, "the top of the file has no dated paragraph for R1 step 1 beside P1's"
    assert top.index(TOP_P1) < top.index(TOP_THIS), "this item's paragraph is not after P1's"
    paragraph = _flat(top[top.index(TOP_THIS):].split("\n\n")[0])
    for needle in ("With R1 step 1 joined, take it out first", "its entry", f"`{BASE}`", "P1", "the amendment above", "S1", "the evening build", "the night build",
                   "conflicts in `CLAUDE.md`"):
        assert needle in paragraph, f"the top paragraph does not say {needle!r}: {paragraph}"


def test_the_pyth_entry_had_no_pointer_to_this_item_where_its_own_order_conflicts():
    """At the end of the rollback paragraph of the P1 entry stands a dated pointer: with R1 step 1 joined, take it out first, and then the order above applies as written. The
    order itself and the sentences before it are not edited."""
    entry = _flat(_raw(CLAUDE, P1))
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    assert P1_POINTER in paragraph, "P1's rollback paragraph has no dated pointer to this item"
    assert paragraph.index(P1_POINTER) > paragraph.index("199a4479"), "the pointer is not after P1's order"
    assert len(paragraph) - paragraph.index(P1_POINTER) < 800, "the pointer is not at the end of the paragraph"
    pointer = paragraph[paragraph.index(P1_POINTER):]
    for needle in ("take R1 step 1 out first", "its entry", f"`{BASE}`", "conflicts in `CLAUDE.md`", "The text above stays as the record"):
        assert needle in pointer, f"the pointer does not say {needle!r}: {pointer}"


def test_this_order_and_then_the_p1_order_did_not_apply(tmp_path):
    """In a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (never at HEAD): this item's stated order (that commit first) leaves
    ``1590431c``; committed there, P1's stated order (the commit that last edited P1's entry test first, as P1's entry says) leaves ``b1c52a8e`` with nothing left behind. And the
    premise of the top paragraph holds: P1's order applied straight on the head of this item conflicts. A sha that is not a commit FAILS when a ``.git`` exists; with no ``.git``
    (an export) the test is skipped."""
    mine, p1 = _order(), _p1_order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, P1_TREE, *mine, *p1):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", ENTRY_TEST)
    assert last.returncode == 0 and last.stdout.strip().startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {ENTRY_TEST}"
    entry_commit = last.stdout.strip()
    ident = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")

    def clone_at(name: str) -> pathlib.Path:
        clone = tmp_path / name
        made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
        assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
        assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
        return clone

    direct = clone_at("direct")
    p1_last_direct = _git(direct, "log", "-1", "--format=%H", "--", P1_ENTRY_TEST).stdout.strip()
    assert p1_last_direct, f"git knows no commit that edited {P1_ENTRY_TEST}"
    refused = _git(direct, "revert", "--no-commit", p1_last_direct, *p1)
    assert refused.returncode != 0 and "CLAUDE.md" in refused.stdout + refused.stderr, (
        "P1's order applied straight on the head of this item: the top paragraph's premise (it conflicts in CLAUDE.md) is false")

    chain = clone_at("chain")
    done = _git(chain, "revert", "--no-commit", entry_commit, *mine)
    assert done.returncode == 0, f"this item's order failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(chain, "diff", "--quiet", BASE).returncode == 0 and _git(chain, "diff", "--cached", "--quiet", BASE).returncode == 0
    committed = _git(chain, *ident, "commit", "-q", "-m", "R1 step 1 taken out")
    assert committed.returncode == 0, committed.stderr[-300:]
    p1_last = _git(chain, "log", "-1", "--format=%H", "--", P1_ENTRY_TEST).stdout.strip()
    assert p1_last, f"git knows no commit that edited {P1_ENTRY_TEST}"
    done = _git(chain, "revert", "--no-commit", p1_last, *p1)
    assert done.returncode == 0, f"P1's order failed after this item was taken out: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(chain, "diff", "--quiet", P1_TREE).returncode == 0, f"the tree is not the text of {P1_TREE} after this item's order and then P1's"
    assert _git(chain, "diff", "--cached", "--quiet", P1_TREE).returncode == 0, f"the index is not the text of {P1_TREE}"
    stray = _git(chain, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the two orders left files behind: {stray}"
