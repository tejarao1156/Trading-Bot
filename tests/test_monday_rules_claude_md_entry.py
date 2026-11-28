"""The CLAUDE.md entries of the build of the two Monday rules (RL, 27 Nov 2026), held to the code and to the transcript.

Two entries in section 4 carry the build: LONG-TERM-FIRST-ENTRY (risk rule R23, after LONG-TERM-ONE-SIDE) and LONG-TERM-STOP-2READINGS (the stop's second
reading, after LONG-TERM-STOP-COUNT). Thirteen dated pointers at the ends of older entries and one paragraph at the top of the file (the rollback order)
belong to them. These tests read text, so each says what it protects, and each is named after the mistake it prevents. His words are compared with the
session transcript when it is on this machine (the repository's pattern, ``tests/test_night_21_nov_claude_md_entries.py``); otherwise those tests skip.

The revert order is applied at the commit that LAST edited this file (never at HEAD): that commit is the one that holds both entries with their gates
paragraphs and the order, so editing this file again moves the anchor and the order must be written again (the top paragraph lists every commit before it).
Written again on 27 Nov 2026 (RL) after the family run found the older entry tests red: the order starts with the commits that fixed them and the commit that first wrote the entries (and again after the second family run: the STOP-COUNT test's anchor).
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

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
BASE = "9911e0e6"
"""The live ``base_tsla`` this build started from (the join of 27 Nov 2026). The order in the top paragraph leaves exactly this tree."""
THIS = "tests/test_monday_rules_claude_md_entry.py"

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
    assert (engine.count("broker.submit("), engine.count("OrderIntent(")) == (3, 2)
    assert (app.count("broker.submit("), app.count("OrderIntent(")) == (0, 4)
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
    return (ROOT / ".git").exists() and _git(ROOT, "rev-parse", "--verify", BASE + "^{commit}").returncode == 0


def test_the_top_paragraph_was_missing_or_named_no_order():
    """The rollback paragraph is at the top of the file, after the 27 Nov sequence paragraph and before the first rule, and names the order."""
    assert CLAUDE.count(TOP_START) == 1
    top = CLAUDE.index(TOP_START)
    assert CLAUDE.index("**Sequence of 27 Nov 2026 (N1 and decisions 1 and 2 both joined).**") < top < CLAUDE.index("## 1. Time and dates")
    para = CLAUDE[top:CLAUDE.index("\n\n---", top)]
    assert "git revert --no-commit " in para and not re.search(r"@@\w+@@", para), "the order is a placeholder or missing"
    assert "`9911e0e6`" in para


def _order() -> list[str]:
    para = CLAUDE[CLAUDE.index(TOP_START):CLAUDE.index("\n\n---", CLAUDE.index(TOP_START))]
    listed = re.search(r"git revert --no-commit ((?:[0-9a-f]{8} ?)+)", para)
    assert listed, "the order names no commits"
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


def test_the_stop_10_sentence_gave_an_order_that_conflicts():
    """RL fix round 1 (S1): the STOP-10 amendment says RL's own order comes FIRST (it reverts RL's first two commits last: reverting those two first conflicts
    in CLAUDE.md), then the item's order; and the anchor is "before the build of the two Monday rules", not a date (the anchor commit is dated 27 Nov)."""
    flat = _flat(CLAUDE[CLAUDE.index("By commit (newest first; the order is applied at the commit that last edited this entry's test"):])[:3000]
    assert "before the build of the two Monday rules, which is `a234f9d9`" in flat and "BEFORE 27 Nov 2026" not in flat
    assert "first RL's own order**" in flat and "reverting those two first conflicts in this file" in flat
    assert "`git revert --no-commit -m 1 1dccf805`" in flat and "applies only at `a234f9d9`" in flat


def _clone_at(tmp: str, commit: str) -> pathlib.Path:
    clone = pathlib.Path(tmp) / "clone"
    assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
    assert _git(clone, "checkout", "--quiet", commit).returncode == 0
    return clone


def test_the_stop_10_sentence_order_did_not_apply():
    """The sentence's own order, in a throwaway shared clone at the commit that last edited this test: RL's order leaves the tree of the base, and then the
    merge revert of the STOP-10 item applies clean on it. The order the sentence warns against (RL's first two commits first) conflicts."""
    if not _has_history():
        pytest.skip("no git history here")
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="rl-s1w-") as tmp:
        warned = _git(_clone_at(tmp, last), "revert", "--no-commit", *_order()[-2:])
        assert warned.returncode != 0, "reverting RL's first two commits first no longer conflicts: the sentence's warning is out of date"
    with tempfile.TemporaryDirectory(prefix="rl-s1-") as tmp:
        clone = _clone_at(tmp, last)
        assert _git(clone, "revert", "--no-commit", last, *_order()).returncode == 0
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == ""
        done = _git(clone, "-c", "user.email=rl@example.invalid", "-c", "user.name=RL", "commit", "--quiet", "-m", "after RL's order")
        assert done.returncode == 0, done.stdout + done.stderr
        merge = _git(clone, "revert", "--no-commit", "-m", "1", "1dccf805")
        assert merge.returncode == 0, merge.stdout[-300:] + merge.stderr[-300:]


def test_the_stated_order_was_not_newest_first():
    """Every commit the order names is a commit of the repository, in the history of the commit that last edited this test, newest first, and the list is
    exactly the commits of the build before that one. A missing commit fails the build when there is a history; with no history the test skips."""
    if not _has_history():
        pytest.skip("no git history here")
    order = _order()
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    assert last, "this test has no commit yet"
    history = _git(ROOT, "rev-list", "--no-merges", f"{BASE}..{last}^").stdout.split()
    assert [h[:8] for h in history] == order, f"the order does not list the build's commits newest first: {order} against {[h[:8] for h in history]}"


def test_the_stated_revert_order_did_not_apply():
    """The order, applied in a throwaway shared clone at the commit that last edited this test (never at HEAD, where a later commit of another branch
    changes the files), reverts clean and leaves exactly the tree of the base."""
    if not _has_history():
        pytest.skip("no git history here")
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="rl-order-") as tmp:
        clone = pathlib.Path(tmp) / "clone"
        assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
        assert _git(clone, "checkout", "--quiet", last).returncode == 0
        done = _git(clone, "revert", "--no-commit", last, *_order())
        assert done.returncode == 0, done.stdout + done.stderr
        left = _git(clone, "diff", "--cached", "--stat", BASE)
        assert left.stdout.strip() == "", f"the order leaves something of the build behind:\n{left.stdout}"
