"""The CLAUDE.md entry of the daily invariants (DAILY-INVARIANTS, 25 Nov 2026), held to the code and to the tree.

The entry is "Three of the register's invariants as daily checks of the end-of-day review", in section 5 beside the review entries. These
tests read text. They tie every claim about a file, a test, a constant and a rollback to the tree, and they keep a quotation of his from being
invented or credited with more than it says: **no message of his names these invariants**, the entry says so, and the five messages it does
quote (the ones that ask for the register to be built, and the one that delegates the night's list) are compared with the session transcript,
character for character, at the Eastern time given, when the transcript is on the machine.

* The entry's text ends at the FIRST following top-level bullet, never at a fixed next heading: other items' entries land beside this one at
  the join.
* The rollback order is APPLIED, in a throwaway shared clone checked out at the commit that LAST edited this test (never HEAD: a later
  build may edit the files the order reverts), the commits sorted by the history of that commit (an older commit is never reverted before a
  newer one that edited the same lines). With no ``.git`` here (an export) the test skips; with ``.git`` a sha that is missing is a
  FAILURE, so a rebase or a squash that renames a commit is found, not skipped.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import mmap
import os
import pathlib
import re
import subprocess

import pytest

from tbot.research import daily_invariants as di

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
THIS = "tests/test_daily_invariants_claude_md_entry.py"
ENTRY_COMMITS = ("acc15250", "c6aab11e", "39ec1905", "f830b35f", "f9581f57")
"""The commits that edited this test before the 5 Dec 2026 removal (plan X13), newest first. The stated revert order reverts every one of them, so the
list is pinned and not read from ``git log -- THIS``: the removal edits this file, and a read list would grow with every edit
(``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = "- **Three of the register's invariants as daily checks of the end-of-day review: INV-01, INV-03 and INV-04"
BASE = "20529576"
"""The head this build was made from (the wave-5 go-live record): ``src``, ``scripts`` and ``tests`` equal it after the revert order."""
NEW_FILES = ("src/tbot/research/daily_invariants.py", "tests/_daily_invariants_support.py",
             "tests/test_daily_invariants_held_lot_bid.py", "tests/test_daily_invariants_stop_sales.py",
             "tests/test_daily_invariants_entry_orders.py", "tests/test_a_broken_invariant_left_no_line_in_the_daily_record.py",
             "tests/test_daily_invariants_cannot_reach_the_live_desk.py", THIS)
TEST_FILES = tuple(f for f in NEW_FILES if f.startswith("tests/test_"))


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(text: str = CLAUDE) -> str:
    """From the entry's heading to the FIRST following top-level bullet (or the end of the file), flattened."""
    begin = text.index(LEAD)
    after = text.find("\n- **", begin + 1)
    return _flat(text[begin:after if after != -1 else len(text)])


def _paragraph(name: str) -> str:
    entry = _entry()
    start = entry.index(name)
    end = entry.find("**", start + len(name) + 2)
    return entry[start:end if end != -1 else len(entry)]


# ---------------------------------------------------------------------------------------------------------- where it sits
def test_the_entry_was_filed_outside_section_5_or_twice():
    assert CLAUDE.count(LEAD) == 1
    assert CLAUDE.index("## 5. Learning integrity") < CLAUDE.index(LEAD) < CLAUDE.index("## 6. Failure and resilience")
    assert CLAUDE.index("- **Texts of wave 5:") < CLAUDE.index(LEAD), "it sits after the wave-5 review entries"


def test_the_entry_range_was_cut_at_a_fixed_heading():
    """The text of the entry ends at the first following top-level bullet: a bullet that lands beside it at the join (planted here, right after
    the entry) ends the range, and nothing of it is read as this entry's."""
    entry = _entry()
    assert "opening_drive lock: a path judged at 30 windows" not in entry
    assert "**Rollback.**" in entry and "Tests named after the mistake" in entry, "the whole entry is inside the range"
    marker = "\n- **opening_drive lock: a path judged at 30 windows"
    assert CLAUDE.count(marker) == 1
    planted = CLAUDE.replace(marker, "\n- **An entry of another item that lands beside this one at the join.** Its own words.\n" + marker, 1)
    assert _entry(planted) == entry, "a following bullet changed the range"
    assert "lands beside" not in _entry(planted)


def test_the_entry_left_out_a_part_of_the_file_style():
    entry = _entry()
    for text in ("**His words for this feature (Eastern time, copied from the session transcript on 25 Nov 2026).**", "**Readings, said plainly",
                 "**What changes.**", "**INV-01.**", "**INV-03.**", "**INV-04.**",
                 "**Not claimed.**", "**Not locked to paper in code, said plainly.**", "**Rollback.**", "Files: `", "Tests: `",
                 "Tests named after the mistake", "**What the real ledger says (hindsight", "**Four statements of the register",
                 "**Gates still to run (the coordinator's):**", "**The review and the fix round (25 Nov 2026",
                 "**The verifier's findings, folded in (fix round 1b"):
        assert text in entry, text
    assert "confident: yes" in entry and "tests written first" in entry
    assert "34 planted defects" in entry and "Not the full suite." in entry, "the entry says what was run and what was not"
    assert "27 planted defects of the new logic" in entry and "15 more planted defects, all killed" in entry, "the fix rounds' mutants are counted"
    assert "the table did not change" in entry and "0 unmatched rows and 0 silent lots" in entry, "the real-data check of the fix round is said"
    assert "record only" in entry and "not locked to paper in code" in entry


# ------------------------------------------------------------------------------------------------------------- his words
QUOTES = (
    ('his request to put the register in a file of boxes', '2026-11-24 16:13:18',
     (
      'So I found too many gaps for whatever you have given. The strategy full report, I found too many'
      " gaps that need to be fixed. So first thing, whatever I gave you, maybe I'll just remove this "
      'particular file, strategy full report. Or under it, I will add one by one. Divided by a thing, '
      'let me add it. Fixes that need to be done. So okay, look at all these, whatever I gave you. In '
      'that strategies and the fixes need to be done under that particular line, big line. So create a '
      'new file, go line by line, create a box and add. Under it, come down and add detailed '
      'description, whatever I gave you. Once everything you write in that file, go one by one. and '
      'understand it, map it to the application which we have, how we can enhance it. In the other box,'
      " how we can enhance it, right in that box, so that you don't miss anything. Create a new file, "
      'just told you, right? Just understand it, okay? You got it? Yes or no? First, give me all the '
      'features, whatever I gave you. Number, give me that number so that I have a count, then you can '
      'start.'
     )),
    ('his request to research it, and to build the important ones by the morning', '2026-11-24 22:17:29',
     (
      "If not, can you do a deep research on this? And once you're done with this particular research "
      'on how do I fix this, just make and build the file, build status file, and add all these caps '
      'into that. All these caps into that in a box, and order it by importance until tomorrow morning.'
      ' By tomorrow morning, we have to fix most of the important issues, something like trading '
      "issues. So that we have to make it profitable. That's the first thing. And the second thing is "
      'whenever you just like yesterday or day before yesterday we build, right, where we iteratively '
      "build once we pick up one thing, it has to run multiple agents. If you're picking something, we "
      "have to make sure you're 100% sure on what you're trying to fix, and you have to find all the "
      "gaps before you start fixing it. Once fixing safely merged, that's the thing, right? Can you do "
      'on that? First, I need the file, and you need to ping every 1 minute and update the status over '
      'that particular file. And just look at the rules which we are following for last 2 or 3 days on '
      'updating these things, and just do that. Okay,'
     )),
    ('his word to run it on full agents by the morning', '2026-11-24 23:45:44',
     (
      'Okay, can you try completing by tomorrow morning and can you do that by tomorrow morning? So '
      'once I plug in, you can run on full agent, so that by morning you can validate, verify and '
      'everything, and can get it done by tomorrow morning before the market opens.'
     )),
    ('his go', '2026-11-25 01:43:02',
     'start at full scale'),
    ("his delegation of the night's list", '2026-11-25 01:47:18',
     'i am sleeping auto intelligently approve items and complete by tmw mng'),
)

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
    """The text of one of his messages, or ``None`` for any other record: typed between turns (a ``user`` record), or typed while a turn ran,
    which the harness records as a ``queue-operation`` and as an ``attachment`` of type ``queued_command`` stamped at the instant he typed it."""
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


def _found_in_transcript(mm: mmap.mmap, words: str, stamp: str) -> bool:
    """True when a message of his holds ``words`` and was sent at ``stamp`` (Eastern, ``YYYY-MM-DD HH:MM:SS``)."""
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
            if (b'"type":"user"' in head or b'"type":"queue-operation"' in head or b'"queued_command"' in mm[start:min(end, start + 20000)]):
                try:
                    record = json.loads(mm[start:end])
                except ValueError:
                    record = {}
                text, when = _message_text(record), record.get("timestamp")
                if text is not None and words in text and when:
                    moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(di.ET)
                    if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                        return True
        at = mm.find(needle, end)
    return False


def test_a_quotation_of_his_was_not_copied_character_for_character():
    """Each of the five messages is in the entry between double quotes, character for character, with the Eastern time of its sending. A
    paraphrase inside quote marks reached this file as his words more than once (RULES-6)."""
    entry = _entry()
    for name, stamp, words in QUOTES:
        day = dt.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
        label = f"{day.day} Nov 2026, {day:%H:%M:%S} ET"
        assert label in entry, f"{name}: the entry does not give the time {label}"
        assert f'"{words}"' in entry, f"{name}: the words are not in the entry character for character"


def test_a_quotation_of_his_is_not_in_the_transcript():
    """The same five messages are found in the session transcript in a message of his, at the Eastern time the entry gives."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine (set TBOT_TRANSCRIPT to another copy)")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for name, stamp, words in QUOTES:
            if not _found_in_transcript(mm, words, stamp):
                wrong.append((name, stamp))
    assert not wrong, f"not in the transcript at the stated Eastern time: {wrong}"


def test_a_message_of_his_was_credited_with_naming_the_invariants():
    """None of his chat messages names INV-01, INV-03 or INV-04: the entry says so, says where the register is, and does not present a
    sentence of the bot's as his. The approval is a reading and is called one."""
    entry = _entry()
    assert "None of his chat messages names INV-01, INV-03, INV-04 or the invariants" in entry
    assert "None. No message of his" not in entry, "the first build's sentence (it quoted nothing) is replaced"
    assert "the register he gave" in entry and "fixes that needed to be done:" in entry
    assert "docs/research/strategies-full-report-2026-11-24.md" in entry and "docs/research/fixes-to-be-done-2026-11-24.md" in entry
    assert "auto intelligently approve items" in entry and "row 16 of `docs/PLAN-2026-11-24-NIGHT-BUILD.md` section 5b" in entry
    assert "a reading, not his word about this item" in entry
    assert "the coordinator's defaults" in entry and "none is his word" in entry
    for number in range(1, 9):
        assert f"({number})" in entry, f"reading ({number}) is missing"
    for _name, _stamp, words in QUOTES:
        for code in ("INV-01", "INV-03", "INV-04"):
            assert code not in words, "a quoted message of his names an invariant: the entry's sentence that none does is false"


def test_a_statement_of_the_bot_was_called_his_error():
    paragraph = _paragraph("**Four statements of the register that the brief found wrong**")
    assert "none is an error of his" in paragraph and "findings of the brief" in paragraph
    for words in ("4 times in 4 sessions", "`open_source` is not a stored field", "holds on its first day", "INV-03 covers stops that were SENT"):
        assert words in paragraph, words


def test_the_entry_promised_profit():
    entry = _entry().lower()
    for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge", "is safer than"):
        assert bad not in entry, bad
    assert "no edge, no profit" in entry and "makes the bot safer by itself" in entry


# --------------------------------------------------------------------------------------------------------------- the tree
def test_a_file_the_entry_names_does_not_exist():
    entry = _entry()
    named = set(re.findall(r"`((?:src|scripts|tests)/[A-Za-z0-9_./-]+\.(?:py|sql|html|json))`", entry))
    assert len(named) >= 8, named
    missing = sorted(p for p in named if not (ROOT / p).exists())
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    for path in NEW_FILES:
        assert (ROOT / path).exists(), path


def test_a_test_the_entry_names_does_not_exist():
    paragraph = _paragraph("Tests named after the mistake")
    names = re.findall(r"`(test_[a-z0-9_]+)`", paragraph)
    assert len(names) >= 30, len(names)
    source = "\n".join((ROOT / f).read_text(encoding="utf-8") for f in TEST_FILES)
    missing = [n for n in names if f"def {n}(" not in source]
    assert not missing, f"the entry names tests that do not exist: {missing}"


def test_the_entry_numbers_were_not_the_codes():
    """Every constant the entry states is the module's."""
    entry = _entry()
    assert di.STALE_RUN_CYCLES == 3 and "A run of 3 or more cycles in a row is BROKEN" in entry
    assert di.GAP_CYCLES * 60 == 150 and "more than 2.5 cycles (150 s)" in entry
    assert di.STOP_LATE_LIMIT_CYCLES == 2 and "more than 2 or never filled is BROKEN" in entry
    assert di.FRESH_AGE_S == 30.0 and "from 0 to 30 s inclusive" in entry
    assert dt.date(2026, 11, 19) == di.INV01_SCOPE_START and "from 19 Nov 2026" in entry
    assert di.OPEN_SOURCE_TEXT == "Webull 1-minute bar book, the 09:30 bar" and f'"{di.OPEN_SOURCE_TEXT}"' in entry
    assert "`why` 13 Nov 2026" in entry and "`quote_stamp` 21 Nov 2026 15:37:12" in entry and "`entry_record` 24 Nov 2026 07:03:24" in entry
    assert di.LIVE_FROM["why"] == dt.datetime(2026, 11, 13, 0, 0, tzinfo=di.ET)
    assert di.LIVE_FROM["quote_stamp"] == dt.datetime(2026, 11, 21, 15, 37, 12, tzinfo=di.ET)
    assert di.LIVE_FROM["entry_record"] == dt.datetime(2026, 11, 24, 7, 3, 24, tzinfo=di.ET)
    for prefix in di.LINE_PREFIXES:
        assert f"`{prefix}`" in entry, prefix


# ----------------------------------------------------------------------------------------------------------- the rollback
def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway shared clone checked out at the commit that LAST edited this test: clean, and ``src``, ``scripts``
    and ``tests`` equal the head this build was made from afterwards, with every new file gone. The commits (those that edited this test and
    the ones the entry names) are reverted in the order of the history, newest first. A sha that is missing fails when there is a ``.git`` (a
    rebase or a squash renamed it); with no ``.git`` (an export) the test skips."""
    rollback = _paragraph("**Rollback.**")
    order = rollback.split("`tests/test_daily_invariants_claude_md_entry.py` applies it")[0]
    assert order != rollback, "the entry no longer says that its test applies the order"
    stated = re.findall(r"`([0-9a-f]{8})`", order)          # only the order: later sentences name other commits (the base, `c349e90f`)
    assert stated == ["fef957f1", "63df5f05", "473bb5d8", "6157456e", "bbe5eeb7"], (
        f"the entry names the commits of the fix rounds, the guard, the tests and the code, newest first: {stated}")
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    entry_commits = []
    for sha in ENTRY_COMMITS:
        found = _git(ROOT, "log", "-1", "--format=%H", sha, "--", THIS)
        assert found.returncode == 0 and found.stdout.strip().startswith(sha), f"{sha} is not a commit that edited {THIS} (a rebase or a squash renamed it?)"
        entry_commits.append(found.stdout.strip())
    full = []
    for sha in (BASE, *stated):
        found = _git(ROOT, "rev-parse", "--verify", "-q", f"{sha}^{{commit}}")
        assert found.returncode == 0, f"{sha} is not a commit in this repository (a rebase or a squash renamed it?)"
        full.append(found.stdout.strip())
    wanted = {*entry_commits, *full[1:]}
    history = _git(ROOT, "rev-list", entry_commits[0]).stdout.split()
    ordered = [sha for sha in history if sha in wanted]
    assert len(ordered) == len(wanted), f"commits the order names are not behind {entry_commits[0][:8]}: {sorted(wanted - set(ordered))}"
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commits[0]).returncode == 0, f"could not check out {entry_commits[0]} in the clone"
    done = _git(clone, "revert", "--no-commit", *ordered)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(c[:8] for c in ordered)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    same = _git(clone, "diff", "--quiet", BASE, "--", "src", "scripts", "tests")
    assert same.returncode == 0, f"src, scripts and tests are not the text of {BASE} after the revert order"
    for path in NEW_FILES:
        assert not (clone / path).exists(), f"{path} is still there after the revert order"
