"""The CLAUDE.md entries of the build of the two Monday rules (RL, 27 Nov 2026), held to the code and to the transcript.

Two entries in section 4 carry the build: LONG-TERM-FIRST-ENTRY (risk rule R23, after LONG-TERM-ONE-SIDE) and LONG-TERM-STOP-2READINGS (the stop's second
reading, after LONG-TERM-STOP-COUNT). Thirteen dated pointers at the ends of older entries and one paragraph at the top of the file (the rollback order)
belong to them. These tests read text, so each says what it protects, and each is named after the mistake it prevents. His words are compared with the
session transcript when it is on this machine (the repository's pattern, ``tests/test_night_21_nov_claude_md_entries.py``); otherwise those tests skip.

The revert order is applied at the commit that LAST edited this file (never at HEAD): that commit is the one that holds both entries with their gates
paragraphs and the order, so editing this file again moves the anchor and the order must be written again (the top paragraph lists every commit before it).
Written again on 27 Nov 2026 (RL) after the family run found the older entry tests red: the order starts with the commits that fixed them and the commit that first wrote the entries (and again after the second family run: the STOP-COUNT test's anchor).

RL fix round 2 (27 Nov 2026): the branch merged ``base_tsla`` at ``9c22ab19`` (merge ``507332fc``), so the order for a head that holds the build has three
steps (the commits after the merge, a commit, then ``git revert --no-commit -m 2`` of the merge) and leaves the tree of ``9c22ab19``; the order before the merge
is kept as the record and is applied at ``47ec62e3`` only. Both are applied here in throwaway shared clones, and the STOP-10 amendment's chain (RL's order, the
evening join's order, the STOP-10 merge revert) is applied end to end.
"""
from __future__ import annotations

import mmap
import os
import pathlib
import re
import subprocess
import tempfile

import pytest

import tbot.config as cfg
from tbot.storage import config_table
from tests._order_sites import assert_order_sites

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
BASE = "9911e0e6"
"""The live ``base_tsla`` this build started from (the join of 27 Nov 2026). The RECORD order in the top paragraph (the order before the merge) leaves exactly this tree."""
JOIN_BASE = "9c22ab19"
"""The live ``base_tsla`` that the branch merged in fix round 2 (the evening join: R1 step 1, option A and T-STAMP). The order for a head that holds the merge leaves exactly this tree."""
MERGE = "507332fc"
"""The merge of ``JOIN_BASE`` into this branch (``git merge --no-ff``; its first parent is the head of fix round 1, its second is ``JOIN_BASE``)."""
PRE_MERGE = "47ec62e3"
"""The head of fix round 1: the last commit that edited this test before the merge. The record order is applied here, and only here: on a head that holds the merge it conflicts."""
THIS = "tests/test_monday_rules_claude_md_entry.py"
ORDER_AT = "18bdc9a3"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""

A_START = "- **No `long_term` buy in the first 20 minutes after the open (R23, LONG-TERM-FIRST-ENTRY, 27 Nov 2026)"
A_END = "\n- **The gate-first picker, in shadow"
B_START = "- **A `long_term` stop sells at the second fresh reading in a row at or under the line, or at once at -15% (LONG-TERM-STOP-2READINGS"
B_END = "\n- **One give-back record and one trend record for each `long_term` lot"
TOP_START = "**Rollback order of the build of the two Monday rules (27 Nov 2026, RL).**"

QUOTES = {
    "I want the paper trading and all this strategy trading to be enhanced. The rules has to be enhanced, or if you're missing on something, "
    "you have to let me know, right? What all you are missing, so that we can keep on enhancing, so that we have most profitable days than the "
    "losing trades. My aim is that. So you can do any research or anything, whatever it is.": "2026-11-27 14:27:32",
    "So you are saying that if you are starting to trade before 9:50 or 10, we are losing most of it.": "2026-11-27 14:27:58",
    "main thing is making money not losing much": "2026-11-27 14:36:42",
    "keep in mind": "2026-11-27 14:36:45",
}
"""His typed messages and the Eastern time the repository's helper finds each at (the ``attachment`` record of a message typed while a turn ran)."""
ANSWER_BOX = {"i want to have enahncced paper trading, what ruels needed to be enhaced": "2026-11-27 14:26:39",
              "if you are confident build it and go live make sure you are 100% sure": "2026-11-27 14:35:44"}
"""Typed into the box of a question: the transcript holds it inside a tool result, which the helper for typed messages cannot read."""
DIALOG = (
    ("Live from Monday (Recommended)", "2026-11-27 14:27:50", "answer"),
    ("Live from Monday", "2026-11-27 14:27:50", "answer"),
    ("Watch-only first (Recommended)", "2026-11-27 14:27:03", "asked"),
    ("Paper rule 2, the first buy", "2026-11-27 14:27:03", "asked"),
    ("Paper rule 1, the stop", "2026-11-27 14:27:03", "asked"),
    ("Build it this weekend with every check. Live before Mon 30 Nov 09:30 ET only if all checks pass.", "2026-11-27 14:27:03", "asked"),
    ("otherwise the 10% stop stays", "2026-11-27 14:27:03", "asked"),
)

POINTERS = {
    "- **One side: no opposite-side `long_term` lot while one is held (LONG-TERM-ONE-SIDE, R22;": "*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY;",
    "- **The rule loop's replay applies R7 to a `long_term` rule as the live engine does (REPLAY-R7,": "*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY and LONG-TERM-STOP-2READINGS;",
    "- **The model layer was removed from the code and the page (D12, 25 Nov 2026);": "*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY).*",
    "- **Dashboard honesty, wave 2 (W2-PAGE, 21 Nov 2026), display only.**": "*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY).*",
    "- **The what-if re-grade: each graded what-if row replayed through the live exit": "*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY and LONG-TERM-STOP-2READINGS;",
    "- **A profit floor for `long_term`: an armed lot is sold back at its price paid (LONG-TERM-PROFIT-FLOOR,": "*Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS;",
    "- **`long_term` sells every lot the day it is bought (LONG-TERM-SAME-DAY, 18 Nov 2026), paper": "*Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS).*",
    "- **Paper sells AT the exact target and stop (LONG-TERM-EDGE and LADDER-EDGE),": "*Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS).*",
    "- **No new `long_term` entry after N stops in a day, and a pause after a stop (LONG-TERM-STOP-COUNT,": "*Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS).*",
    "- **The registration prep: the nine controls follow the live rows,": "*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY and LONG-TERM-STOP-2READINGS).*",
    "- **The daily review learns from trades: every trade is looked at,": "*Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS).*",
}
"""Each older bullet and the dated pointer that must stand inside it (two more pointers sit inside the big first bullet of section 4: the LONG-TERM one and the
HELD-WATCH-ACT one)."""


def _flat(text: str) -> str:
    return " ".join(text.split())


def _cut(start: str, end: str) -> str:
    return CLAUDE[CLAUDE.index(start):CLAUDE.index(end, CLAUDE.index(start))] if start in CLAUDE else ""


ENTRY_A = _cut(A_START, A_END)
ENTRY_B = _cut(B_START, B_END)


def _paragraph(entry: str, head: str, tail: str) -> str:
    return entry[entry.index(head):entry.index(tail, entry.index(head))] if head in entry and tail in entry else ""


def test_an_entry_was_missing_or_filed_in_the_wrong_place():
    """Each entry is in section 4, once, as a bullet of its own: A after the LONG-TERM-ONE-SIDE pointer and before the gate-first entry, B after the
    LONG-TERM-STOP-COUNT pointer and before the give-back entry. No other bullet starts inside either."""
    assert CLAUDE.count(A_START) == 1 and CLAUDE.count(B_START) == 1
    assert ENTRY_A and ENTRY_B
    at = CLAUDE.index
    sec4, sec5 = at("## 4. Risk and money"), at("## 5. Learning integrity")
    assert sec4 < at(A_START) < at(B_START) < sec5
    one_side = at("- **One side: no opposite-side `long_term` lot while one is held (LONG-TERM-ONE-SIDE, R22;")
    stop_count = at("- **No new `long_term` entry after N stops in a day")
    assert one_side < at("*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY; the entry after this one)") < at(A_START) < at(A_END)
    assert stop_count < at("*Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS).* Both kinds of stop sale") < at(B_START) < at(B_END)
    for entry in (ENTRY_A, ENTRY_B):
        assert "\n- **" not in entry[3:], "another entry starts inside the entry"
        assert not re.search(r"@@\w+@@", entry), "a placeholder is left in the entry"


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry ends where the next bullet starts: its last paragraph is the Files and Tests line."""
    for entry in (ENTRY_A, ENTRY_B):
        last = entry.rstrip().split("\n")[-1]
        assert last.strip().startswith("Files:") and "Tests named after the mistake:" in last, last[:120]


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Every message of his that the entries quote is quoted whole, and found at the Eastern time the entry gives; every other double-quoted span of the
    His-words and Readings paragraphs is a piece of one of them (a sentence of the bot's in quotation marks would read as his)."""
    assert ENTRY_A and ENTRY_B
    his = {**QUOTES, **ANSWER_BOX}
    for entry in (ENTRY_A, ENTRY_B):
        head = _paragraph(entry, "**His words", "**Dead family")
        assert head, "no His-words paragraph"
        for span in re.findall(r'"([^"]+)"', head):
            assert any(span in whole for whole in his), f"a quotation that is not his words, or only part of them: {span!r}"
    flat_a = _flat(ENTRY_A)
    for words, stamp in his.items():
        assert f'"{words}"' in flat_a, f"entry A does not quote {words[:50]!r} whole"
        assert stamp.split()[1] + " ET" in flat_a, f"the time {stamp} is not given in entry A"
    assert '"main thing is making money not losing much"' in _flat(ENTRY_B) and '"keep in mind"' in _flat(ENTRY_B)
    # RL fix round 1 (N2): his answer of 14:35:44 ET is quoted whole, with its time, in BOTH entries, and read as support for both go-lives only if every gate passes.
    for entry in (ENTRY_A, ENTRY_B):
        flat = _flat(entry)
        assert '"if you are confident build it and go live make sure you are 100% sure"' in flat and "14:35:44 ET" in flat
        assert "only if every gate passes" in flat and "a NEW change" in flat
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for words, stamp in QUOTES.items():
            assert _found_in_transcript(mm, words, stamp), f"{words[:60]!r} is not his message of {stamp} ET"
        for words, stamp in ANSWER_BOX.items():
            assert _in_user_record(mm, words, stamp), f"{words[:60]!r} is not in a record of his at {stamp} ET"


def _in_user_record(mm, snippet: str, stamp: str) -> bool:
    import datetime as dt
    import json
    from zoneinfo import ZoneInfo

    needle = json.dumps(snippet)[1:-1].encode()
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
            if when and record.get("type") == "user":
                moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
                if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                    return True
        at = mm.find(needle, end)
    return False


def test_a_dialog_answer_of_his_is_not_in_the_transcript():
    """The dialog answers and the dialog's own texts are named WITHOUT quotation marks (the helper for typed messages cannot read tool results), each beside
    its time, and each is found in the transcript at that time. The entries say that he chose against the recommended option for the first buy."""
    flat_a, flat_b = _flat(ENTRY_A), _flat(ENTRY_B)
    assert "`Live from Monday`" in flat_a and "`Watch-only first (Recommended)`" in flat_a and "chose against it" in flat_a
    assert "`Live from Monday (Recommended)`" in flat_b
    for flat in (flat_a, flat_b):
        assert "14:27:50 ET" in flat and "14:27:03 ET" in flat
    from tests.test_long_term_stop_10_claude_md_entry import _dialog_in_transcript
    from tests.test_night_21_nov_claude_md_entries import _transcript

    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for snippet, stamp, kind in DIALOG:
            assert _dialog_in_transcript(mm, snippet, stamp, kind), f"{snippet!r} is not in a {kind} record at {stamp} ET"


def test_the_entry_said_a_reading_was_his_word():
    """Each entry says plainly that its readings are the bot's (the repository's rule since RULES-6), and that his dialog answer is the stated reason."""
    for entry in (ENTRY_A, ENTRY_B):
        flat = _flat(entry)
        assert "**Readings, said plainly (mine; for him to correct).**" in flat
        assert "**His dialog answer of 14:27:50 ET is the stated reason for building it anyway.**" in flat
        assert "Dead family, said plainly." in flat and "a hypothesis, not a measured edge" in flat


def test_the_dated_pointers_were_missing():
    """Thirteen older entries say, at their ends, that this build changed what they say; the text above each pointer stays as the record."""
    big_first = CLAUDE.index("- **Cost gates everything.**")
    big_end = CLAUDE.index("\n- **", big_first + 5)
    big = CLAUDE[big_first:big_end]
    assert "*Amended 27 Nov 2026 (LONG-TERM-FIRST-ENTRY and LONG-TERM-STOP-2READINGS; the two entries of those names in this section, built on `ll/p27-rules`).*" in big
    assert "*Amended 27 Nov 2026 (LONG-TERM-STOP-2READINGS).* A stop that is decided off a held read waits for a second fresh reading" in big
    for marker, pointer in POINTERS.items():
        assert CLAUDE.count(marker) == 1, marker
        start = CLAUDE.index(marker)
        end = CLAUDE.index("\n## 6. Failure and resilience", start) if "what-if re-grade" in marker else CLAUDE.index("\n- **", start + 5)
        assert pointer in CLAUDE[start:end], f"no dated pointer {pointer!r} inside {marker[:60]!r}"
        assert "The text above stays as the record" in CLAUDE[start:end]


def test_the_stop_10_entry_still_says_what_the_build_replaced():
    """RL's first commit replaced the grader's provisional 27 Nov row; the STOP-10 texts say so and name the two entries of this build."""
    assert "2026-11-27T06:32:42.221491-05:00" in CLAUDE
    assert "(the entry LONG-TERM-FIRST-ENTRY and the entry LONG-TERM-STOP-2READINGS in this section)" in CLAUDE


def _named_tests(entry: str) -> list[str]:
    tail = entry[entry.index("Tests named after the mistake:"):]
    return re.findall(r"`(test_[a-z0-9_]+)`", tail)


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test the entries name is a function of a file under tests/."""
    found: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        found.update(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(), re.M))
    for entry in (ENTRY_A, ENTRY_B):
        names = _named_tests(entry)
        assert len(names) >= 15, len(names)
        assert not [n for n in names if n not in found], [n for n in names if n not in found]


def test_the_entry_named_a_file_that_does_not_exist():
    """Every path in the Files and Tests lines is a file of the tree."""
    for entry in (ENTRY_A, ENTRY_B):
        tail = entry[entry.rindex("Files:"):]
        for path in re.findall(r"`((?:src|tests|docs|scripts)/[A-Za-z0-9_./-]+\.[a-z]+)`", tail):
            if path.startswith("tests/") and path.endswith("claude_md_entry.py"):
                continue
            assert (ROOT / path).exists(), path


def test_the_entry_stated_a_constant_the_code_does_not_hold():
    """The numbers the entries give for the keys are the code's: defaults, ranges, the pin and the rollback rows, and the statement that the first-buy key
    has no pin where the switch has one."""
    d = cfg.DEFAULTS
    assert d["long_term_first_entry_min"] == 20.0 and d["long_term_stop_second_reading"] is True and d["long_term_stop_hard_fraction"] == 0.15
    assert cfg.LONG_TERM_RANGES["long_term_first_entry_min"] == (1.0, 60.0) == config_table.BOUNDS["long_term_first_entry_min"]
    assert cfg.LONG_TERM_RANGES["long_term_stop_hard_fraction"] == (0.10, 0.50) == config_table.BOUNDS["long_term_stop_hard_fraction"]
    assert cfg.LONG_TERM_FIRST_ENTRY_ROLLBACK == {"long_term_first_entry_min": 1.0}
    assert cfg.LONG_TERM_STOP_SECOND_READING_PINNED == {"long_term_stop_second_reading": False}
    assert cfg.LONG_TERM_STOP_SECOND_READING_ROLLBACK == {"long_term_stop_second_reading": False}
    pins = [value for name, value in vars(cfg).items() if name.endswith("_PINNED") and isinstance(value, dict)] + [cfg.PROD_CEILINGS]
    assert not any("long_term_first_entry_min" in pin for pin in pins), "the entry says the first-buy key has no pin"
    flat_a, flat_b = _flat(ENTRY_A), _flat(ENTRY_B)
    assert "The key has no pin" in flat_a and "`LONG_TERM_FIRST_ENTRY_ROLLBACK`" in flat_a and "20.0 as shipped" in flat_a
    assert "`LONG_TERM_STOP_SECOND_READING_PINNED`" in flat_b and "`LONG_TERM_STOP_SECOND_READING_ROLLBACK`" in flat_b
    assert "Not locked to paper in code, said plainly." in flat_a and "Paper only, and enforced." in flat_b


def test_the_entry_gave_a_replay_figure_without_its_label():
    """Each replay figure sits in a paragraph that names its labels (H, M), says before fees, one regime and insufficient, and says the build did not run it."""
    for entry in (ENTRY_A, ENTRY_B):
        para = _paragraph(entry, "**The replay", "**Not claimed")
        flat = _flat(para)
        assert "H hindsight" in flat and "M measured" in flat and "before fees" in flat and "insufficient" in flat and "did not run again" in flat, flat[:200]
    assert "+$266 / +$286" in _flat(ENTRY_B) and "+$500 in both fills" in _flat(ENTRY_B) and "+$25 / +$20 without the 450 call" in _flat(ENTRY_B)
    assert "+$275 / +$290" in _flat(ENTRY_A) and "-$560.66" in _flat(ENTRY_A) and "The forking path" in _flat(ENTRY_A)


def test_the_entry_hid_what_the_rule_costs():
    """Both entries say what the rule costs: A that it skips a winner and that the freed room can buy a loser, B that each real faller is sold a reading
    later and that the hard line bounds the wait and not the price."""
    flat_a, flat_b = _flat(ENTRY_A), _flat(ENTRY_B)
    assert "skips winners" in flat_a and "can buy a loser at 09:50" in flat_a and "not the best cell in sample" in flat_a
    assert "deepens a loss" in flat_b and "The hard line bounds the wait, not the price." in flat_b and "-20.8%" in flat_b


def test_the_entry_called_the_order_sites_changed():
    """No order site was added by this build: the counts of CLAUDE.md hold in the files, and the entries say so."""
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    app = (ROOT / "src" / "tbot" / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
    for entry in (ENTRY_A, ENTRY_B):
        assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in _flat(entry)


def test_the_entry_left_out_the_go_live_steps():
    """Each entry has a rollback by row first, a deployment with the restart rule, the checks, the break and the parameter-version bump."""
    for entry in (ENTRY_A, ENTRY_B):
        flat = _flat(entry)
        for words in ("**Rollback.**", "**Deployment and go-live checks.**", "outside 09:30 to 16:00 ET and outside 05:45 to 06:15 ET", "never run a bare `--apply`",
                      "parameter version once at the boot instant", "scripts/registration_pin_step.py check", "a break", "Mon 30 Nov 09:30 ET"):
            assert words.lower() in flat.lower(), words


def test_the_entry_had_no_gates_paragraph():
    """Each entry says which gates ran and which did not (tests first, the mutant run, the families) and leaves the review, the verifier and the full suite
    to the coordinator."""
    for entry in (ENTRY_A, ENTRY_B):
        flat = _flat(entry)
        assert "**Gates, said plainly.**" in flat
        gates = _paragraph(flat, "**Gates, said plainly.**", "**Rollback.**")
        assert "Tests first" in gates and "mutants" in gates.lower() and "the full suite" in gates and "coordinator" in gates, gates[:300]


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and ``GIT_CEILING_DIRECTORIES`` set to the folder above the repository: this machine's home folder is
    itself a git repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env)


def _has_history() -> bool:
    return (ROOT / ".git").exists() and all(_git(ROOT, "rev-parse", "--verify", c + "^{commit}").returncode == 0 for c in (BASE, JOIN_BASE, MERGE, PRE_MERGE))


def _top() -> str:
    return CLAUDE[CLAUDE.index(TOP_START):CLAUDE.index("\n\n---", CLAUDE.index(TOP_START))]


def test_the_top_paragraph_was_missing_or_named_no_order():
    """The rollback paragraph is at the top of the file, after the 27 Nov sequence paragraphs and before the first rule, and names both orders: the one for a head that
    holds the merge of ``base_tsla`` (three steps, leaving ``9c22ab19``) and the record of the order before it (leaving ``9911e0e6``)."""
    assert CLAUDE.count(TOP_START) == 1
    top = CLAUDE.index(TOP_START)
    assert CLAUDE.index("**Sequence of 27 Nov 2026 (N1 and decisions 1 and 2 both joined).**") < top < CLAUDE.index("## 1. Time and dates")
    assert CLAUDE.index("**Sequence of 27 Nov 2026, evening (R1 step 1, option A and T-STAMP joined onto the live head `9911e0e6`).**") < top
    para = _top()
    assert "git revert --no-commit " in para and not re.search(r"@@\w+@@", para), "the order is a placeholder or missing"
    for words in ("`9911e0e6`", "`9c22ab19`", "`507332fc`", "`git revert --no-commit -m 2 507332fc`", "(1) first the commit that last edited the entry test",
                  "(2) `git commit`", "(3) `git revert --no-commit -m 2 507332fc`", "kept as the record", "applies only at `47ec62e3`"):
        assert words in para, words


def _order() -> list[str]:
    """The commits after the merge, newest first (step 1 of the order for a head that holds the merge)."""
    listed = re.search(r"\(1\) first the commit that last edited the entry test.*?then `git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", _top(), re.S)
    assert listed, "the order names no commits after the merge"
    return listed.group(1).split()


def _record_order() -> list[str]:
    """The order before the merge, kept as the record (applied at ``47ec62e3``): its commits, newest first."""
    listed = re.search(r"kept as the record.*?then `git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", _top(), re.S)
    assert listed, "the record order names no commits"
    return listed.group(1).split()


def _entry(start: str, end: str) -> str:
    return CLAUDE[CLAUDE.index(start):CLAUDE.index(end, CLAUDE.index(start))]


def test_the_rollback_text_said_nothing_of_the_seeded_rows():
    """RL fix round 1 (N3): each entry's rollback paragraph says that the blue-green candidate seeds the three new rows into the shared settings table, that the old
    live process then logs a refused-row WARNING for each at every settings load, and that the first boot of the old code purges them (a rollback row too), so a
    later re-deploy brings both rules back ON. A reader who rolls back and then re-deploys would otherwise think the rollback row still stands."""
    for start, end in ((A_START, A_END), (B_START, B_END)):
        flat = " ".join(_entry(start, end).split())
        for need in ("`long_term_first_entry_min`, `long_term_stop_second_reading` and `long_term_stop_hard_fraction`) into the shared settings table",
                     "seeds the three new rows (",
                     "`config row refused (postgres): ... no such setting` WARNING", "first boot of the old code purges the three rows, a rollback row too",
                     "both rules come back ON, whatever rollback row was set before the revert"):
            assert need in flat, f"a rollback paragraph left out: {need}"


def test_the_first_buy_line_was_described_as_built_from_a_typed_clock():
    """RL fix round 1 (N5): the entry says the first-buy boot line reads the exchange calendar's open (not a typed 09:30), and that a switched-off process decides
    as before while its exit snapshot carries two more keys (it does not say byte for byte)."""
    flat = " ".join(_entry(A_START, A_END).split())
    assert "calendar" in flat and "typed 09:30" in flat
    flat_b = " ".join(_entry(B_START, B_END).split())
    assert "byte for byte with the switch off" not in flat_b and "two more keys" in flat_b


def test_the_first_buy_text_said_r23_refuses_nothing_at_1_0():
    """RL fix round 2 (the verifier's note): "at 1.0 R23 refuses nothing" was true of the live proposer only. The entry says exactly what holds, and the code agrees: the
    proposer's direction window opens at the open plus ``DIRECTION_FIRST_ENTRY_MIN`` (1.0 minute), the instant R23's cut then falls on, while a buy stamped earlier from
    another source is still refused."""
    from tbot.config import load_config
    from tbot.paper_trading.compute import long_term as lt
    from tests.test_long_term_first_entry import KEY, _candidate, _r23, at

    flat = _flat(_entry(A_START, A_END))
    assert "At 1.0 R23 refuses nothing (the direction window opens at the same minute)" not in flat
    for words in ("At 1.0 the live proposer can make no buy that R23 refuses", "`DIRECTION_FIRST_ENTRY_MIN`", "It is not true of every buy that can be BUILT",
                  "a `long_term` BUY stamped inside the first minute from another source", "three such synthetic buys (stamped 09:30:07 to 09:30:52)",
                  "The first text said that R23 refuses nothing at 1.0."):
        assert words in flat, words
    assert lt.DIRECTION_FIRST_ENTRY_MIN == 1.0
    assert _r23(_candidate(now=at(9, 30, 30)), at(9, 30, 30), **{KEY: 1.0}).passed is False, "a buy built inside the first minute is refused at 1.0"
    assert _r23(_candidate(now=at(9, 31)), at(9, 31), **{KEY: 1.0}).passed is True, "and at the open plus 1.0 minute the rule passes it"
    config = load_config(env={})
    before = lt.read_direction(None, now=at(9, 30, 59, 999_999), config=config, venue_is_remote=False)
    after = lt.read_direction(None, now=at(9, 31), config=config, venue_is_remote=False)
    assert before.direction is None and "direction window" in before.why, before.why
    assert "direction window" not in after.why, after.why


def test_the_stop_entry_left_out_when_the_rule_is_on_and_what_the_record_describes():
    """RL fix round 2 (the verifier's notes): the entry says the second reading is ON only while the stop row is under the hard line (his row of 0.10), that a boot on
    the built-in 0.20 reads it OFF with one ERROR and why, and that the entry record's needed and reach figures describe a ONE-reading stop at -10% (record only)."""
    from tbot.paper_trading.compute.long_term import profile_from_config

    flat = _flat(_entry(B_START, B_END))
    for words in ("**When the rule is on, and what still describes the plain stop (fix round 2).**",
                  "The rule is ON only while the stop row is under the hard line, which today is his row of 0.10",
                  "A boot on the built-in defaults", "the stop at the built-in 0.20", "the rule reads OFF: the plain stop runs, at 20%",
                  "with one ERROR a boot, naming both values", "the hard line must be the DEEPER of the two", "BEFORE the stop line",
                  "describe a ONE-reading stop at -10%", "`needed_stop_usd`", "`stop_reach_ratio`", "record only", "the distance to the line where the wait STARTS"):
        assert words in flat, words
    base = {**cfg.DEFAULTS, "profile": "paper"}
    assert cfg.DEFAULTS["long_term_stop_fraction"] == 0.20 and cfg.DEFAULTS["long_term_stop_hard_fraction"] == 0.15
    assert profile_from_config({**base, "long_term_stop_fraction": 0.10}).stop_second_reading is True
    assert profile_from_config(base).stop_second_reading is False, "the built-in 0.20 against the hard line 0.15: the rule reads OFF"
    assert profile_from_config({**base, "long_term_stop_fraction": 0.15}).stop_second_reading is False, "a stop row of 0.15 is not under the hard line either"


def test_the_option_a_entry_had_no_note_on_the_stop_memory_and_the_count():
    """RL fix round 2: the dated note at the end of the entry of option A says its real-lot walk keeps the engine's stop memory, and that the three new keys change the
    control's dials hash from the Mon 30 Nov boot, so the count restarts there and Fri 27 Nov stays outside the new count. The code agrees: the hash differs between the
    two rows and the first counted session is Fri 27 Nov."""
    import datetime as dt

    from tbot.market_calendar import ET
    from tbot.research import take_profit_shadow as tps
    from tbot.research import what_if_ladder as wl

    start = CLAUDE.index("- **The offline take-profit shadow: seven take-profit rules")
    entry = _flat(CLAUDE[start:CLAUDE.index("\n\n\n## 6. Failure and resilience", start)])
    note = entry[entry.index("*Amended 27 Nov 2026 (RL fix round 2;"):]
    assert note.endswith("The text above stays as the record of 26 and 27 Nov."), note[-120:]
    for words in ("**The real-lot walk of this entry drove the live `decide` with no memory of the stop's earlier readings", "a fresh one for each lot and each rule",
                  "**A break of the count, said plainly.**", "(`_control_hash`) CHANGES", "**the count restarts at the first session on the new hash, and Fri 27 Nov 2026 stays "
                  "outside the new count**", "`long_term_stop_second_reading` True, `long_term_stop_hard_fraction` 0.15 and `long_term_first_entry_min` 20.0"):
        assert words in note, words
    friday = wl.dials_at(wl.LONG_TERM_LADDER, dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET))
    monday = wl.dials_at(wl.LONG_TERM_LADDER, dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET))
    assert tps._control_hash(friday) != tps._control_hash(monday), "the Monday row must move the control's dials hash: the note says so"
    assert tps.COUNTED_FROM.isoformat() == "2026-11-27"


def test_the_entries_had_no_fix_round_2_paragraph():
    """RL fix round 2: both entries carry the paragraph, with the merge, the three conflicts, the T-STAMP failures that clear, the verifier's findings, what ran and the
    mutants; no placeholder is left in the file."""
    assert "[[" not in CLAUDE, "a placeholder of the fix round 2 text was left"
    for entry in (ENTRY_A, ENTRY_B):
        flat = _flat(entry)
        assert "**Fix round 2 (27 Nov 2026, after the independent verifier: VERIFIED WITH NOTES).**" in flat
        for words in ("merge `507332fc`", "`src/tbot/research/what_if_ladder.py` (the grader's `decide_fn` COMBINES both sides", "`KeyError: 'timestamp'`",
                      "44 of its 44 mutants were killed", "M42", "**What ran for fix round 2**", "**Mutants of this round**", "the full suite on the exact commit"):
            assert words in flat, words
    flat_b = _flat(ENTRY_B)
    for words in ("**(Option A's real-lot control)**", "`_stop_memory_applies`", "**(M42)**", "**(The grader's combination)**"):
        assert words in flat_b, words


def test_the_stop_10_sentence_gave_an_order_that_conflicts():
    """RL fix rounds 1 and 2: the STOP-10 amendment says RL's own order comes FIRST (it leaves ``9c22ab19``), then the evening join's order (it leaves ``9911e0e6``),
    then the item's order; and the anchor is "before the build of the two Monday rules", not a date (the anchor commit is dated 27 Nov)."""
    flat = _flat(CLAUDE[CLAUDE.index("By commit (newest first; the order is applied at the commit that last edited this entry's test"):])[:4500]
    assert "before the build of the two Monday rules, which is `a234f9d9`" in flat and "BEFORE 27 Nov 2026" not in flat
    assert "first RL's own order**" in flat and "it leaves the tree of `9c22ab19`" in flat
    assert "then the order of the evening join**" in flat and "it leaves the tree of `9911e0e6`" in flat
    assert "`git revert --no-commit -m 1 1dccf805`" in flat and "applies only at `a234f9d9`" in flat
    assert "reverting those two first conflicts in this file" in flat, "the record of the older order's warning"


def _clone_at(tmp: str, commit: str) -> pathlib.Path:
    clone = pathlib.Path(tmp) / "clone"
    assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
    assert _git(clone, "checkout", "--quiet", commit).returncode == 0
    return clone


def _commit(clone: pathlib.Path, message: str) -> subprocess.CompletedProcess:
    return _git(clone, "-c", "user.email=rl@example.invalid", "-c", "user.name=RL", "commit", "--quiet", "-m", message)


def _last() -> str:
    last = _git(ROOT, "log", "-1", "--no-merges", "--format=%H", ORDER_AT, "--", THIS).stdout.strip()
    assert last.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {THIS}"
    return last


def _rl_order(clone: pathlib.Path, last: str) -> None:
    """The three steps of the order for a head that holds the merge, in a clone checked out at ``last``: the commits, a commit, the merge revert with ``-m 2``."""
    first = _git(clone, "revert", "--no-commit", last, *_order())
    assert first.returncode == 0, first.stdout + first.stderr
    assert _commit(clone, "after RL's commits").returncode == 0
    merge = _git(clone, "revert", "--no-commit", "-m", "2", MERGE)
    assert merge.returncode == 0, merge.stdout[-300:] + merge.stderr[-300:]


def test_the_stop_10_sentence_order_did_not_apply():
    """The sentence's own chain, in a throwaway shared clone at the commit that last edited this test: RL's order leaves the tree of ``9c22ab19``, the evening join's
    order (the join-fix commits of its subject, then the five ``-m 1`` reverts its paragraph names) leaves the tree of ``9911e0e6``, and then the merge revert of the
    STOP-10 item applies clean."""
    if not _has_history():
        pytest.skip("no git history here")
    last = _last()
    with tempfile.TemporaryDirectory(prefix="rl-s1-") as tmp:
        clone = _clone_at(tmp, last)
        _rl_order(clone, last)
        assert _git(clone, "diff", "--cached", "--stat", JOIN_BASE).stdout.strip() == ""
        assert _commit(clone, "after RL's order").returncode == 0
        fixes = _git(clone, "log", "--format=%h", "--grep=^Join fix (27 Nov evening, CLAUDE.md").stdout.split()
        assert fixes, "the evening join's text commits are not in the history"
        evening = _git(clone, "revert", "--no-commit", "-m", "1", *fixes, "9068670f", "4cdf9ebd", "2d0a632c", "5158ece4", "44a44f59")
        assert evening.returncode == 0, evening.stdout[-300:] + evening.stderr[-300:]
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == "", "the evening join's order does not leave the tree of 9911e0e6"
        assert _commit(clone, "after the evening order").returncode == 0
        stop10 = _git(clone, "revert", "--no-commit", "-m", "1", "1dccf805")
        assert stop10.returncode == 0, stop10.stdout[-300:] + stop10.stderr[-300:]


def test_the_older_order_warning_did_not_hold_at_its_own_head():
    """The record of the order before the merge: reverting its last two commits (the ones that replaced the grader's provisional row) FIRST conflicts at
    ``47ec62e3``, which is why the order names them last. The sentence in the STOP-10 amendment says so."""
    if not _has_history():
        pytest.skip("no git history here")
    with tempfile.TemporaryDirectory(prefix="rl-s1w-") as tmp:
        warned = _git(_clone_at(tmp, PRE_MERGE), "revert", "--no-commit", *_record_order()[-2:])
        assert warned.returncode != 0, "reverting RL's first two commits first no longer conflicts: the sentence's warning is out of date"


def test_the_stated_order_was_not_newest_first():
    """Every commit the orders name is a commit of the repository, newest first, and each list is exactly the commits of its range: the commits after the merge up
    to the one before the commit that last edited this test, and the commits of the branch before the merge up to ``47ec62e3``. A missing commit fails the build
    when there is a history; with no history the test skips."""
    if not _has_history():
        pytest.skip("no git history here")
    last = _last()
    assert _git(ROOT, "merge-base", "--is-ancestor", MERGE, last).returncode == 0, "the commit that last edited this test is not after the merge"
    parents = _git(ROOT, "rev-list", "--parents", "-n", "1", MERGE).stdout.split()
    assert len(parents) == 3 and parents[1].startswith(PRE_MERGE) and parents[2].startswith(JOIN_BASE), f"the merge is not of {JOIN_BASE} into {PRE_MERGE}: {parents}"
    assert _git(ROOT, "rev-list", "--merges", f"{MERGE}..{last}").stdout.split() == [], "a merge sits after the merge: -m 1 would be needed for it"
    after = _git(ROOT, "rev-list", "--no-merges", f"{MERGE}..{last}^").stdout.split()
    assert [h[:8] for h in after] == _order(), f"the order does not list the commits after the merge newest first: {_order()} against {[h[:8] for h in after]}"
    before = _git(ROOT, "rev-list", "--no-merges", f"{BASE}..{PRE_MERGE}^").stdout.split()
    assert [h[:8] for h in before] == _record_order(), f"the record order is not the commits before the merge, newest first: {_record_order()} against {[h[:8] for h in before]}"


def test_the_stated_revert_order_did_not_apply():
    """The order for a head that holds the merge, applied in a throwaway shared clone at the commit that last edited this test (never at HEAD, where a later commit of
    another branch changes the files): the commits, a commit, the merge revert with ``-m 2``; the whole tree, index and files, is then the tree of ``9c22ab19``."""
    if not _has_history():
        pytest.skip("no git history here")
    last = _last()
    with tempfile.TemporaryDirectory(prefix="rl-order-") as tmp:
        clone = _clone_at(tmp, last)
        _rl_order(clone, last)
        left = _git(clone, "diff", "--cached", "--stat", JOIN_BASE)
        assert left.stdout.strip() == "", f"the order leaves something of the build behind (the index):\n{left.stdout}"
        files = _git(clone, "diff", "--stat", JOIN_BASE)
        assert files.stdout.strip() == "", f"the order leaves something of the build behind (the files):\n{files.stdout}"


def test_the_order_before_the_merge_did_not_apply_at_its_own_head():
    """The record of the order before the merge: at ``47ec62e3`` that commit is reverted first, then its list, and the tree is ``9911e0e6``."""
    if not _has_history():
        pytest.skip("no git history here")
    with tempfile.TemporaryDirectory(prefix="rl-record-") as tmp:
        clone = _clone_at(tmp, PRE_MERGE)
        done = _git(clone, "revert", "--no-commit", PRE_MERGE, *_record_order())
        assert done.returncode == 0, done.stdout + done.stderr
        left = _git(clone, "diff", "--cached", "--stat", BASE)
        assert left.stdout.strip() == "", f"the record order leaves something of the build behind:\n{left.stdout}"


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The anchor is the pinned commit ``ORDER_AT``, this file's own last edit before the 5 Dec 2026 removal (plan X13), found with ``git log -1 --no-merges ORDER_AT -- THIS``;
    a clone is checked out there, never at HEAD."""
    text = pathlib.Path(__file__).read_text()
    assert '"log", "-1", "--no-merges", "--format=%H", ORDER_AT, "--", THIS' in text
    assert re.fullmatch(r"[0-9a-f]{8}", ORDER_AT), "the anchor is not a pinned short sha"
    assert "_clone_at(tmp, last)" in text and ('checkout", "--quiet", "' + 'HEAD"') not in text, "the clone was checked out at HEAD"
