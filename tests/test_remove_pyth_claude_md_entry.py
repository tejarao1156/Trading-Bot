"""The CLAUDE.md entry of P1 (the removal of the Pyth standby price source, 26 Nov 2026), held to the code, the repository and the transcript.

The entry is "The Pyth standby price source was removed: the bot asks nobody for a TSLA price it cannot read (P1, 26 Nov 2026)", filed in section 2 right
after the S1 entry. Beside it stand a dated note on the N13 entry (the one that said the Pyth switch was "his to write") and, inside the S1 entry, the
dated note of the S1 verifier's N1. These tests read text. They keep an edit from putting a paraphrase in his mouth, tie each claim about a file, a test,
a count, a key and a rollback to the tree, and keep the dated notes where the older entries can be found. Each test is named after the mistake it
prevents.

**Join-safe by construction** (the pattern of ``tests/test_remove_spy_qqq_claude_md_entry.py``). Other items' entries land beside this one at the join. So
(1) the entry's text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the
stated revert order is APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this
file>``), never at HEAD; and (3) a sha that is not a commit FAILS when a ``.git`` exists (a skip is for an export with no git at all).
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
ENTRY_TEST = "tests/test_remove_pyth_claude_md_entry.py"
ORDER_AT = "1590431c"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = "- **The Pyth standby price source was removed: the bot asks nobody for a TSLA price it cannot read (P1, 26 Nov 2026)"
S1 = "- **The SPY and QQQ market lane was removed: every data request the bot makes is for Tesla (S1, 25 Nov 2026)"
N13 = "- **MACD/RSI watcher, 20 Nov 2026: SPY and QQQ removed (N13) and a wall on its bars request (N3b);"
BASE = "b1c52a8e"
"""The live ``base_tsla`` this build was made on: the head of S1, which went live on Thu 26 Nov 2026 at 14:31 ET."""
CODE_COMMITS = ("824e795e", "57f203e4", "139b5f99", "6f74600d", "154fec52", "3c090bf0", "ee839b45", "caa5bd80", "9e34ad25", "82d6441b", "e6851a4a", "c4205573", "23c33563", "0c5bc249", "754336ac", "199a4479")
"""The commits of this build before the commit that last edited this test, newest first: the three of fix round 1, then the commit that first added the entry and
this test (``6f74600d``), then the others. The commit that last edited this test is reverted first and is not named (it cannot name itself)."""
TESTS_FILE = "tests/test_pyth_is_gone.py"

# His words, as he typed them, with the Eastern time the transcript gives each. The second and fourth are queued messages (typed while a turn ran).
WORDS = (
    ("2026-11-26 11:42:07", "it is takung in requests if we are not using it we dotn need it."),
    ("2026-11-26 12:59:43", "remove it. add to the build plan do detailed research and make sure 100% sure and you find all gaps and remove it"),
    ("2026-11-26 12:59:55", "i wnat everything to be removed"),
    ("2026-11-26 14:16:20", "Once everything is done, just in sequence, I can use just start everything. Can you start everything if you have any "
                            "questions, ask me right now because I'll not be available for next 1 or 2 hours. So if you're okay, just follow the "
                            "regular process what we follow every day. Do research, find 100% sure, find all the gaps, then start implementation. "
                            "Safe merge. Once everything is done, just whatever you're doing, you have to update in the plan as well. I mean the we "
                            "have a .md file, right? Evening build.md file, right? Add in that."),
)
"""The whole of each message (fix round 1, the review's SF2: the first text of the entry quoted the middle of the 14:16:20 ET message as if it were
all of it)."""
S1_WORDS = ("2026-11-26 13:03:05", "remove spy and qqq no matter what")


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
    """Section 2 (data honesty), after the S1 entry it follows and before the model boundary: the only position that survives other entries
    landing beside it."""
    at = CLAUDE.index
    assert at("## 2. Data honesty") < at(S1) < at(LEAD) < at("## 3. The model boundary")


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry is cut at the first top-level bullet that follows it. Plant a neighbour after it (another build merged into the join) and
    require the same text, the same names and the same revert order."""
    _begin, end = _bounds(CLAUDE)
    neighbour = ("\n- **ZZPLANTED-NEIGHBOUR (join test).** Not this entry.\n\n"
                 "  Files: `src/tbot/zz_not_this.py`. Tests: `tests/test_zz_not_this.py`. Tests named after the mistake: "
                 "`test_zz_not_this_one`, `test_zz_nor_this_one`.\n")
    planted = CLAUDE[:end] + neighbour + CLAUDE[end:]
    assert _entry(planted) == _entry(CLAUDE)
    assert "ZZPLANTED" not in _entry(planted) and "zz_not_this" not in _entry(planted)


def test_a_dated_note_was_filed_outside_the_entry_it_amends():
    """The note on the N13 entry stands INSIDE that entry, after S1's note (before the next top-level bullet), and says what no longer holds. The
    S1 entry holds its own dated note (the verifier's N1, with his 13:03:05 ET words)."""
    begin, end = _bounds(CLAUDE, N13)
    text = CLAUDE[begin:end]
    s1_note = text.index("*Amended 25 Nov 2026 (S1;")
    marker = "*Amended 26 Nov 2026 (P1;"
    assert marker in text and text.index(marker) > s1_note, "the P1 note is not after S1's note on the N13 entry"
    note = _flat(text[text.index(marker):])
    for needle in ("N14 (the dead pyth source) has no entry here", "`TBOT_STANDBY_PYTH=0` is his to write (plan decision Q1)", "no longer holds",
                   "IGNORED", "The text above stays as the record of 20 Nov."):
        assert needle in note, f"the note on the N13 entry does not say {needle!r}"
    s1_begin, s1_end = _bounds(CLAUDE, S1)
    assert "*Amended 26 Nov 2026 (P1;" in CLAUDE[s1_begin:s1_end], "the verifier's N1 note is not inside the S1 entry"
    assert CLAUDE[s1_begin:s1_end].count("remove spy and qqq no matter what") == 1


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _text_of(content) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(x, dict) and x.get("type") == "text" for x in content):
        return "\n".join(x.get("text", "") for x in content)
    return None


def _message_text(record: dict) -> str | None:
    """The text of a message of his: one typed between turns (a ``user`` record), or one typed while a turn runs (a ``queue-operation`` ``enqueue``
    and an ``attachment`` of type ``queued_command``)."""
    kind = record.get("type")
    if kind == "queue-operation":
        content = record.get("content")
        return content if record.get("operation") == "enqueue" and isinstance(content, str) else None
    if kind == "attachment":
        attachment = record.get("attachment") or {}
        return _text_of(attachment.get("prompt")) if attachment.get("type") == "queued_command" else None
    if kind != "user":
        return None
    return _text_of((record.get("message") or {}).get("content"))


def _message_at(mm: mmap.mmap, words: str, stamp: str) -> str | None:
    """The WHOLE text of a message of his that holds ``words`` and whose Eastern time is ``stamp``, or ``None``. A record that merely QUOTES his words
    (the coordinator's relay of them, an agent's report) has another time and does not count."""
    needle = json.dumps(words, ensure_ascii=False)[1:-1].encode()
    seen: set[int] = set()
    at = mm.find(needle)
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen:
            seen.add(start)
            head = mm[start:start + 3000]
            if (b'"type":"user"' in head or b'"type":"queue-operation"' in head
                    or b'"queued_command"' in mm[start:min(end, start + 20000)]):
                try:
                    record = json.loads(mm[start:end])
                except ValueError:
                    record = {}
                text = _message_text(record)
                when = record.get("timestamp")
                if text is not None and words in text and when:
                    moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET)
                    if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                        return text
        at = mm.find(needle, end)
    return None


def _found_in_transcript(mm: mmap.mmap, words: str, stamp: str) -> bool:
    """True when a message of his holds ``words`` and its Eastern time is ``stamp``."""
    return _message_at(mm, words, stamp) is not None


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation of his in the entry (and in the N1 note on the S1 entry) is in a message of his, at the time the entry gives (Eastern). A
    paraphrase inside quote marks reached this file as his words more than once (RULES-6). Skipped where the session transcript is not on the machine
    (set TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    missing = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in (*WORDS, S1_WORDS):
            if not _found_in_transcript(mm, words, stamp):
                missing.append((stamp, words[:60]))
    assert not missing, f"a message of his is not in the transcript at the time the entry gives: {missing}"


def test_a_part_of_a_message_was_quoted_as_the_whole():
    """Fix round 1, the review's SF2. The first text of the entry quoted the middle of his 14:16:20 ET message ("So if you're okay ... Safe merge.") as
    if it were all of it; the message goes on with his instruction to record the work in the evening-build plan. Each timed quotation of his IN THE
    ENTRY (and in the N1 note on the S1 entry) is the WHOLE message the transcript holds at that time, as this file already marks a cut elsewhere
    ("the message goes on: ..."). Skipped where the session transcript is not on the machine."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly.**")
    quoted = [("2026-11-26 " + stamp, text) for stamp, text in re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,160}: "([^"]+)"', words)]
    assert len(quoted) == len(WORDS), quoted
    s1_begin, s1_end = _bounds(CLAUDE, S1)
    quoted.append(S1_WORDS if S1_WORDS[1] in CLAUDE[s1_begin:s1_end] else ("missing", "the S1 note does not quote his 13:03:05 ET message"))
    cut = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, text in quoted:
            whole = _message_at(mm, text, stamp)
            if whole is None:
                cut.append((stamp, "not found at that time"))
            elif whole.strip() != text.strip():
                cut.append((stamp, f"the message goes on or begins earlier: {whole[:70]!r}..."))
    assert not cut, f"a quotation of his in the entry is only part of its message: {cut}"
    assert "the message goes on" not in words, "the entry quotes the whole message and also says it goes on"


def test_a_reading_left_out_his_instruction_to_record_the_work_in_the_plan():
    """Fix round 1, the review's SF2. His 14:16:20 ET message ends with the instruction to update the evening-build plan file ("Evening build.md
    file, right? Add in that."). The third reading names it and says whose job it is; the build edits no plan file."""
    readings = _section(_entry(), "**Readings, said plainly.**", "**What was measured")
    third = readings[readings.index("(3)"):readings.index("(4)")]
    for needle in ("evening-build plan", "Evening build.md", "docs/PLAN-2026-11-25-EVENING-BUILD.md", "coordinator's", "edits no plan file"):
        assert needle in third, f"the third reading does not say {needle!r}: {third}"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The entry quotes his four messages as he typed them, at the time he typed them, and quotes nothing else as his: every timed quotation in it is
    one of the four. The 12:59:55 ET and 14:16:20 ET messages were sent while a turn ran, and the entry says so."""
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly.**")
    for stamp, text in WORDS:
        assert f"{stamp[11:]} ET" in words and f'"{text}"' in words, f"his words of {stamp[11:]} ET are not in the entry as he typed them"
    quoted = re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,160}: "', entry)
    assert sorted(quoted) == sorted(stamp[11:] for stamp, _ in WORDS), quoted
    assert words.count("while a turn ran") >= 2 and "Thu 26 Nov 2026" in words


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: "everything" is read as Pyth and S1 and NOT as every other request source (his 11:42:07 ET words make that list a
    matter for his word, source by source); the brief's defaults answered its open questions; the entry says what each reading covers."""
    entry = _entry()
    readings = _section(entry, "**Readings, said plainly.**", "**What was measured")
    for needle in ("is read as", "remove it", "everything", "S1", "SEPARATE list for his word", "source by source", "nothing beyond Pyth is removed",
                   "Q1", "never written", "the brief's defaults", "not by him", "his action"):
        assert needle in readings, f"the readings do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the code and the tree
def _files_line() -> str:
    entry = _entry()
    return entry[entry.rindex("Files:"):]


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of this build, none is listed twice, every test the new file defines is
    listed, and every file in the Files line is on the tree."""
    entry = _entry()
    tail = entry[entry.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) >= 24, names
    assert len(names) == len(set(names)), "a test name is listed twice"
    files = ("test_pyth_is_gone.py", "test_remove_pyth_claude_md_entry.py", "test_macd_rsi_watch_wiring.py", "test_measure_webull_chain.py")
    corpus = " ".join((ROOT / "tests" / n).read_text() for n in files)
    for name in names:
        assert f"def {name}(" in corpus, f"{name} is not a test of this build"
    defined = set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / TESTS_FILE).read_text(), re.M))
    assert len(defined) == 24, sorted(defined)
    assert defined <= set(names), f"the entry leaves out tests of the removal: {sorted(defined - set(names))}"
    listed = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/.]+\.(?:py|json))`", _files_line())
    assert len(listed) >= 8, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel


def test_the_entry_called_a_deleted_file_a_file_that_stays():
    """The entry lists what is deleted and what stays. A deleted file must be gone; a file said to stay must be there, and the removed-names list
    holds exactly the deleted files."""
    entry = _entry()
    deleted = entry[entry.index("Deleted: "):entry.index("Changed: ")]
    gone = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py)`", deleted)
    assert gone == ["tests/test_pyth_spot.py", "tests/test_pyth_stamp_out_of_range.py"], gone
    for rel in gone:
        assert not (ROOT / rel).exists(), f"{rel} is said to be deleted and is on the tree"
    stays = _section(entry, "**What stays, and why.**", "**Not claimed.**")
    kept = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py)`", stays)
    assert len(kept) >= 3, kept
    for rel in kept:
        assert (ROOT / rel).exists(), f"{rel} is said to stay and is not on the tree"
    listed = json.loads((ROOT / "tests" / "fixtures" / "removed_with_pyth.json").read_text())
    assert listed["files"] == gone and f"{len(listed['tests'])} test names" in entry


def test_the_entry_claimed_a_key_the_config_does_not_have():
    """The entry says the settings key stays at 120.0 with its ``TBOT_*`` name, that eight registered rules froze it, and that nothing reads the Pyth
    names. Hold it to the code."""
    entry = _entry()
    for needle in ("`spot_poll_min_interval_s`", "120.0", "eight registered rule files", "`FrozenConfig` raises", "`MAX_STOCK_PRINT_REALTIME_AGE_S`",
                   "30.0 s", "30.001 s", "`TBOT_STANDBY_PYTH`", "`PYTH_API_KEY`"):
        assert needle in entry, f"the entry does not say {needle!r}"
    from tbot.config import DEFAULTS, ENV_OVERRIDES

    assert DEFAULTS["spot_poll_min_interval_s"] == 120.0 and ENV_OVERRIDES["TBOT_SPOT_POLL_MIN_INTERVAL_S"] == "spot_poll_min_interval_s"
    import tbot.data.webull_chain as wc

    assert wc.MAX_STOCK_PRINT_REALTIME_AGE_S == 30.0
    fixtures = ROOT / "tests" / "fixtures" / "registered_rules_25_nov"
    assert len(list(fixtures.glob("*.json"))) == 8
    spot = ast.parse((ROOT / "src" / "tbot" / "data" / "spot.py").read_text())
    kept = {n.name for n in spot.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))}
    assert kept == {"SpotReading", "RotatingSpot"}, kept


def _collected_items() -> int:
    """The number of items pytest collects from the new file, with their parameters (a run of ``--collect-only``, so a parametrised case is counted)."""
    done = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", str(ROOT / TESTS_FILE)],
                          cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)
    found = re.search(rf"{re.escape(TESTS_FILE)}: (\d+)", done.stdout) or re.search(r"(\d+) tests? collected", done.stdout)
    assert found, done.stdout[-300:] + done.stderr[-300:]
    return int(found.group(1))


def test_the_entry_counted_the_new_tests_wrongly():
    """The entry says the new file held 20 test functions (30 items with their parameters) when it was committed and that 19 of the 30 failed on
    ``b1c52a8e``; fix round 1 adds four test functions, so the file holds 24 (41 items). Both counts are held to the tree."""
    entry = _entry()
    text = (ROOT / TESTS_FILE).read_text()
    assert len(re.findall(r"^def test_", text, re.M)) == 24
    assert _collected_items() == 41
    for needle in ("20 test functions", "30 items", "19 of the 30", "24 test functions", "41 items"):
        assert needle in entry, f"the entry does not say {needle!r}"


def test_a_guard_that_passes_on_the_old_head_did_not_say_so():
    """The review's N8. The entry says that the 11 items of the first file that pass on ``b1c52a8e`` pin what STAYS and that each says so in its
    docstring. Six functions make those 11 items (the stock-print label, 5 items of the first build; the spot line; the dead source; the registered
    rules; the market lane; and the leftover switch that was never set, 2 items): the docstring of every one of them says "on what STAYS", and no
    other test of the file does."""
    tree = ast.parse((ROOT / TESTS_FILE).read_text())
    saying = {n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
              and "on what STAYS" in " ".join((ast.get_docstring(n) or "").split())}
    assert saying == {
        "test_a_market_lane_line_was_written_at_boot_or_in_a_cycle",
        "test_the_stock_print_real_time_label_moved_when_the_constant_did",
        "test_a_host_that_never_set_tbot_standby_pyth_was_told_it_was_ignored",
        "test_the_spot_line_changed_shape_when_pyth_went",
        "test_a_source_that_never_answers_voted_differently_from_no_source",
        "test_the_registered_rules_lost_spot_poll_min_interval_s",
    }, sorted(saying)


def test_the_gates_paragraph_said_19_of_30_failed_for_the_tests_first_commit():
    """The review's N8. "19 of the 30 failed on ``b1c52a8e`` for the reasons they are named after" is true of the FINAL file run on that commit. At the
    tests-first commit (``199a4479``) one of the 19, the removed-names test, failed with FileNotFoundError, because its fixture came in a later commit
    (``82d6441b``). The entry says which."""
    gates = _section(_entry(), "**Gates, said plainly.**", "**Fix round 1")
    for needle in ("final", "`199a4479`", "FileNotFoundError", "`82d6441b`", "six functions", "fix round 1 added"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"


def test_the_entry_gave_a_measured_figure_as_if_it_were_pinned():
    """The review's N5. Two figures in the entry were true when measured and pinned by nothing: the line count of ``spot.py`` and the five cycles on
    ``b1c52a8e`` (4 requests, 5 lines). The first is held to git at two fixed commits (the base, and the commit of the build that last changed
    ``spot.py`` in the first build); the second is labelled as measured by the builder and checked by the reviewer, and not pinned."""
    entry = _entry()
    assert "(758 lines at `b1c52a8e`, 352 at the step-5 commit `23c33563`)" in entry, "the line count is not tied to its two commits"
    assert "measured by the builder and checked again by the reviewer; no test pins it" in entry, "the five-cycle figure is not labelled as unpinned"
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    counts = {}
    for sha in (BASE, "23c33563"):
        shown = _git(ROOT, "show", f"{sha}:src/tbot/data/spot.py")
        assert shown.returncode == 0, f"{sha} is not a commit here"
        counts[sha] = len(shown.stdout.splitlines())
    assert counts == {BASE: 758, "23c33563": 352}, counts


def test_the_entry_said_the_stockanalysis_quote_is_the_only_reading_and_how_it_votes():
    """The review's N9, said for the operator. With the Pyth source gone, the stockanalysis quote is the only independent reading: its regular-session
    price is stamped with the bot's fetch time (not the vendor's ``price_at``) and votes for up to 300 s (``MAX_READING_AGE_S``, sized for a polled
    source). The entry says it in plain words, and says that it is not new with P1."""
    entry = _entry()
    fix = entry[entry.index("**Fix round 1"):entry.index("**Rollback.**")]
    for needle in ("only independent reading", "fetch time", "`price_at`", "300 s", "`MAX_READING_AGE_S`", "not a change made by P1"):
        assert needle in fix, f"the fix-round paragraph does not say {needle!r}"


def test_the_entry_left_a_stale_comment_unsaid():
    """The review's N6, the part that is not edited: ``src/tbot/web/static/index.html`` keeps a comment that says "The bot polls two independent real-time
    sources every cycle" (line 9220 at the time). The page is being edited on another branch, so the line is left, and the entry says so."""
    fix = _entry()[_entry().index("**Fix round 1"):_entry().index("**Rollback.**")]
    for needle in ("`src/tbot/web/static/index.html`", "another branch", "left on purpose", "The bot polls two independent real-time sources every cycle"):
        assert needle in fix, f"the fix-round paragraph does not say {needle!r}"


def test_the_fix_round_paragraph_was_missing_or_claimed_a_gate_not_run():
    """The review of the first build said MERGE AFTER FIXES (no blocking finding). The fix-round paragraph says what the review found (SF1 to SF3 and
    N1 to N9), what was done, and names each new test; and it says that the independent verifier and the full suite on the exact commit are not run
    by the builder."""
    entry = _entry()
    fix = _section(entry, "**Fix round 1", "**Rollback.**")
    for needle in ("MERGE AFTER FIXES", "SF1", "SF2", "SF3", "N1", "N2", "N3", "N4", "N5", "N6", "N8", "N9", "Not run by the builder", "independent verifier",
                   "full suite", "mutants", "killed"):
        assert needle in fix, f"the fix-round paragraph does not say {needle!r}"
    for name in ("test_the_boot_did_not_say_what_an_empty_spot_rotation_means", "test_a_poll_interval_row_stopped_reaching_the_spot_rotation",
                 "test_a_text_still_described_the_pyth_source_as_live", "test_a_part_of_a_message_was_quoted_as_the_whole",
                 "test_the_p1_order_and_then_the_s1_order_did_not_apply", "test_the_top_of_the_file_sent_a_reader_to_s1_first"):
        assert f"`{name}`" in fix, f"the fix-round paragraph does not name {name}"


def test_the_entry_said_the_gates_it_did_not_run_as_run():
    """The builder ran its own mutants and the guard family; the gates paragraph is the builder's own account of the first build, and claims no
    verdict: the review's verdict is in the fix-round paragraph that follows it. It says that nothing ran against the live bot, the vendor or the
    data folder."""
    entry = _entry()
    gates = _section(entry, "**Gates, said plainly.**", "**Fix round 1")
    for needle in ("Not run by the builder", "adversarial review", "independent verifier", "full suite", "mutants", "Nothing ran against"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"
    assert "VERIFIED" not in gates and "MERGE AFTER FIXES" not in gates, "the gates paragraph claims a verdict that nobody has given"


def test_the_entry_lead_said_paper_only_for_a_removal_that_applies_on_every_profile():
    """The removal has no switch and no profile test: the code is gone on every profile. The lead must not say "paper account only"."""
    lead = _entry()[:_entry().index("**His words")]
    assert "paper account only" not in lead.lower(), "the lead says paper account only for a change that applies on every profile"
    assert "it applies on every profile" in lead and "not locked to paper in code" in lead


def test_the_go_live_checks_left_out_a_check_of_the_brief():
    """The brief's section 6.7 lists eight checks after the restart. The entry lists the same eight, in the same order."""
    entry = _entry()
    checks = _section(entry, "**Go-live checks", "**Files and tests.**")
    for number in range(1, 9):
        assert f"({number})" in checks, f"the go-live checks do not hold ({number})"
    for needle in ("hermes.pyth.network", "pyth returned", "IGNORED", "standby_stockanalysis", "spot:", "live, 1 source, not cross-checked",
                   "capability", "marks not corrected"):
        assert needle in checks, f"the go-live checks do not say {needle!r}"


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
    assert "`git log --oneline -- tests/test_remove_pyth_claude_md_entry.py`" in paragraph
    return found.group(1).split()


def test_the_entry_named_a_commit_that_does_not_exist():
    shas = _order()
    assert tuple(shas) == CODE_COMMITS, f"the entry's order {shas} is not the commits of the build {CODE_COMMITS}"
    assert len(shas) == len(set(shas)) >= 6
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the module
    docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards (the head of
    S1, ``b1c52a8e``), with nothing left behind, the Pyth client back in ``spot.py`` and the two deleted test files back. A sha that is not a commit
    FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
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
    for path in ("tests/test_pyth_spot.py", "tests/test_pyth_stamp_out_of_range.py"):
        assert (clone / path).exists(), f"{path} did not come back with the revert order"
    assert "class PythSpotClient" in (clone / "src/tbot/data/spot.py").read_text()
    assert not (clone / ENTRY_TEST).exists() and not (clone / TESTS_FILE).exists()


S1_ENTRY_TEST = "tests/test_remove_spy_qqq_claude_md_entry.py"
S1_TREE = "58cd44ec"
"""The live ``base_tsla`` before S1: S1's own order leaves its tree."""
TOP_S1 = "**Amendment of 25 Nov 2026 to the wave-5 rollback order (S1)."
TOP_P1 = "**Amendment of 26 Nov 2026 to the rollback sequence (P1)."
S1_POINTER = "*Amended 26 Nov 2026 (P1; the rollback order)."


def _s1_order() -> list[str]:
    """The revert order that S1's own entry states, read from S1's rollback paragraph."""
    entry = _flat(_raw(CLAUDE, S1))
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "S1's entry states no `git revert --no-commit ...` order"
    return found.group(1).split()


def test_the_top_of_the_file_sent_a_reader_to_s1_first():
    """The review's SF3. The paragraph at the top of this file ("Amendment of 25 Nov 2026 to the wave-5 rollback order (S1)") says "With S1 joined, take
    S1 out first". On the P1 head that order stops at its first commit with a conflict in CLAUDE.md, because P1's entry and its dated notes sit in the
    lines S1 wrote. A second dated paragraph, right after it, says P1 comes out first (its order is in its entry; it leaves ``b1c52a8e``) and that S1's
    order applies after that."""
    top = CLAUDE[:CLAUDE.index("## 1. Time and dates")]
    assert TOP_S1 in top and TOP_P1 in top, "the top of the file has no dated paragraph for P1 beside S1's"
    assert top.index(TOP_S1) < top.index(TOP_P1), "P1's paragraph is not after S1's"
    paragraph = _flat(top[top.index(TOP_P1):].split("\n\n")[0])
    for needle in ("With P1 joined, take P1 out first", "its entry", "`b1c52a8e`", "S1", "the amendment above", "the evening build", "the night build",
                   "conflicts in `CLAUDE.md`"):
        assert needle in paragraph, f"the top paragraph does not say {needle!r}: {paragraph}"


def test_the_s1_entry_had_no_pointer_to_p1_where_its_own_order_conflicts():
    """The review's SF3. At the end of the rollback paragraph of the S1 entry stands a dated pointer: with P1 joined, take P1 out first, and then the
    order above applies as written. The order itself and the sentences before it are not edited."""
    entry = _flat(_raw(CLAUDE, S1))
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    assert S1_POINTER in paragraph, "S1's rollback paragraph has no dated pointer to P1"
    assert paragraph.index(S1_POINTER) > paragraph.index("fea95976"), "the pointer is not after S1's order"
    assert len(paragraph) - paragraph.index(S1_POINTER) < 800, "the pointer is not at the end of the paragraph"
    pointer = paragraph[paragraph.index(S1_POINTER):]
    for needle in ("take P1 out first", "its entry", "`b1c52a8e`", "conflicts in `CLAUDE.md`", "The text above stays as the record"):
        assert needle in pointer, f"the pointer does not say {needle!r}: {pointer}"


def test_the_p1_order_and_then_the_s1_order_did_not_apply(tmp_path):
    """The review's SF3, applied. In a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (never at HEAD): P1's
    stated order (that commit first) leaves ``b1c52a8e``; committed there, S1's stated order (the commit that last edited S1's entry test first, as S1's
    entry says) leaves ``58cd44ec`` with nothing left behind. And the premise of the top paragraph holds: S1's order applied straight on the P1 head
    conflicts. A sha that is not a commit FAILS when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    p1, s1 = _order(), _s1_order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, S1_TREE, *p1, *s1):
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
    s1_last_direct = _git(direct, "log", "-1", "--format=%H", "--", S1_ENTRY_TEST).stdout.strip()
    assert s1_last_direct, f"git knows no commit that edited {S1_ENTRY_TEST}"
    refused = _git(direct, "revert", "--no-commit", s1_last_direct, *s1)
    assert refused.returncode != 0 and "CLAUDE.md" in refused.stdout + refused.stderr, (
        "S1's order applied straight on the P1 head: the top paragraph's premise (it conflicts in CLAUDE.md) is false")

    chain = clone_at("chain")
    done = _git(chain, "revert", "--no-commit", entry_commit, *p1)
    assert done.returncode == 0, f"P1's order failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(chain, "diff", "--quiet", BASE).returncode == 0 and _git(chain, "diff", "--cached", "--quiet", BASE).returncode == 0
    committed = _git(chain, *ident, "commit", "-q", "-m", "P1 taken out")
    assert committed.returncode == 0, committed.stderr[-300:]
    s1_last = _git(chain, "log", "-1", "--format=%H", "--", S1_ENTRY_TEST).stdout.strip()
    assert s1_last, f"git knows no commit that edited {S1_ENTRY_TEST}"
    done = _git(chain, "revert", "--no-commit", s1_last, *s1)
    assert done.returncode == 0, f"S1's order failed after P1 was taken out: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(chain, "diff", "--quiet", S1_TREE).returncode == 0, f"the tree is not the text of {S1_TREE} after P1's order and then S1's"
    assert _git(chain, "diff", "--cached", "--quiet", S1_TREE).returncode == 0, f"the index is not the text of {S1_TREE}"
    stray = _git(chain, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the two orders left files behind: {stray}"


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


def test_the_rollback_said_a_revert_brings_pyth_back_to_a_feed_that_answers():
    """A rollback brings back requests that answer 403, so the entry says to do it only for a defect found in P1, that S1 comes out after P1 and not
    before, and that no settings row is involved."""
    entry = _entry()
    paragraph = _section(entry, "**Rollback.**", "**Deployment.**")
    for needle in ("No settings row", "answer 403", "only for a defect found in P1", "take P1 out first", "S1", "paid plan",
                   "fix round 1", "the commit that last edited the entry test", "then S1's own order applies", "`58cd44ec`"):
        assert needle in paragraph, f"the rollback paragraph does not say {needle!r}"


def test_the_stated_order_was_not_newest_first():
    """Each commit in the stated order is an ancestor of the one before it, so a revert in that order never meets a later edit of the same lines first.
    Held to git (skipped with no ``.git``)."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for newer, older in itertools.pairwise(shas):
        assert _git(ROOT, "merge-base", "--is-ancestor", older, newer).returncode == 0, f"{older} is not an ancestor of {newer}: the order is not newest first"
