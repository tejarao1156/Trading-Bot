"""The CLAUDE.md paragraph of the close sale for the event-flatten and max-hold holds (26 Nov 2026), held to the code, the repository and the transcript.

The paragraph is a dated amendment filed INSIDE the LONG-TERM-SESSION-END-STALE entry ("A close sale off the last known bid", section 4), at its end,
and a dated pointer inside the R17-EVERY-REPORT entry. These tests read text. They keep the quotation of his answer exact (and the bot's question marked
as the bot's), tie each number to the code, keep both amendments where the older entries can be found, and APPLY the stated revert order.

**Join-safe by construction.** Other items' entries land beside this one at a join. So (1) each entry is cut at the first top-level bullet that follows it,
never at a fixed next heading; (2) the revert order is applied in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST FILE
(never at HEAD), with that commit reverted first, and afterwards only the files of THIS part are compared with the base; (3) a sha that is not a commit FAILS
when a ``.git`` exists (a skip is for an export with no git at all). The older entry test of LONG-TERM-SESSION-END-STALE is not edited: it reads this paragraph as
part of its entry, so every test name written in backticks here is one that it can find.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import mmap
import os
import pathlib
import re
import subprocess
from zoneinfo import ZoneInfo

import pytest

from tbot.config import DEFAULTS
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import exit_concession_ticks

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
THIS = "tests/test_close_sale_holds_claude_md_entry.py"
BASE = "1590431c"
"""The live ``base_tsla`` this part was built on (the head of P1's fix round 1)."""
STALE = "- **A close sale off the last known bid"
R17 = "- **R17 same-day for every Tesla report on paper, and a `long_term` lot opened today is not event-flattened"
POINTER = "*Amended 26 Nov 2026 (the close sale covers the event-flatten and max-hold holds; his answer of 20:33:21 ET).*"
R17_POINTER = ('*Amended 26 Nov 2026 (the close sale covers the event-flatten and max-hold holds; the entry "A close sale off the last known bid" '
               'below in this section).*')
MY_FILES = ("src/tbot/paper_trading/risk/long_term_exits.py", "src/tbot/learning/long_term_session_end_stale_boot.py", "src/tbot/config.py",
            "docs/long-term.md", "tests/test_long_term_session_end_stale.py", "tests/test_long_term_session_end_stale_config.py")
QUESTION = ("Decision 1 of 4: a long_term lot bought on an earlier day, with no fresh bid, is held past the bell when it is inside a Tesla event lead "
            "(3 days) or past 45 days. Today's 'old-print close sale' (in the last 10 minutes) only covers the same-day sale. Should it also cover "
            "these two holds, so such a lot is offered off its last printed bid instead of being carried overnight? Rare: the next event lead starts "
            "30 Dec. Paper only; it changes when a lot can be sold.")
OPTION = ("Fits your rule that a lot is sold the day it is bought. A lot that missed its sale is offered off its last printed bid in the last 10 "
          "minutes, at a limit under it, never above it.")
ANSWER = "Yes, cover both (Recommended)"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(lead: str) -> str:
    """From ``lead`` to the first top-level bullet or section heading after it."""
    begin = CLAUDE.index(lead)
    stops = [i for i in (CLAUDE.find("\n- **", begin + 1), CLAUDE.find("\n## ", begin + 1)) if i != -1]
    return _flat(CLAUDE[begin:min(stops) if stops else len(CLAUDE)])


ENTRY = _entry(STALE)
R17_ENTRY = _entry(R17)
NOTE = ENTRY[ENTRY.index(POINTER):]


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_amendment_was_filed_outside_the_entry_it_amends():
    """The paragraph stands INSIDE the entry it amends, after that entry's own last paragraph, and the pointer inside the R17 entry, so an older entry is found with
    its amendments after it and its old text stays as the record."""
    assert CLAUDE.count(POINTER) == 1 and CLAUDE.count(R17_POINTER) == 1
    assert ENTRY.index("test_declined_stale_offers_changed_the_ladder_of_the_next_fresh_cycle") < ENTRY.index(POINTER)
    assert CLAUDE.index(R17) < CLAUDE.index(R17_POINTER) < CLAUDE.index("- **One side: no opposite-side `long_term` lot while one is held")
    assert R17_POINTER in R17_ENTRY and POINTER in ENTRY
    assert CLAUDE.index(R17) < CLAUDE.index(STALE), "the R17 entry stands before the entry its pointer calls 'below'"


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry is cut at the first top-level bullet after it. Plant a neighbour after it (another build merged into the join): the text, the names and
    the order stay the same."""
    begin = CLAUDE.index(STALE)
    end = CLAUDE.find("\n- **", begin + 1)
    neighbour = ("\n- **ZZPLANTED-NEIGHBOUR (join test).** Not this entry. Files: `src/tbot/zz_not_this.py`. Tests: `test_zz_not_this_one`.\n")
    planted = CLAUDE[:end] + neighbour + CLAUDE[end:]
    cut = planted[planted.index(STALE):planted.index("\n- **ZZPLANTED")]
    assert _flat(cut) == ENTRY and "ZZPLANTED" not in ENTRY


def test_the_old_limit_was_not_marked_as_replaced():
    """Reading (5) and Known limit (1) of the entry say the close sale does not cover the two holds; the amendment says they no longer hold and that the text above
    stays as the record. The old sentences stay in the entry (an older test reads them)."""
    assert "**Reading (5) above and Known limit (1) no longer hold:**" in NOTE
    assert "The text above stays as the record of 24 Nov." in NOTE
    assert "The event-flatten and max-hold rungs return their own HOLD" in ENTRY[:ENTRY.index(POINTER)]
    assert "the brief's question 4" in ENTRY[:ENTRY.index(POINTER)]


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _dialog_records(path: pathlib.Path):
    """The records of the transcript that hold the dialog: the question (a tool use) and his answers (a user record whose ``toolUseResult`` has ``answers``)."""
    needle = b"Decision 1 of 4"
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        at = mm.find(needle)
        seen = set()
        while at != -1:
            start = mm.rfind(b"\n", 0, at) + 1
            end = mm.find(b"\n", at)
            end = len(mm) if end == -1 else end
            if start not in seen:
                seen.add(start)
                with contextlib.suppress(ValueError):
                    yield json.loads(mm[start:end])
            at = mm.find(needle, end)


def _moment(record: dict) -> str:
    when = dt.datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00")).astimezone(ET)
    return when.strftime("%Y-%m-%d %H:%M:%S")


def test_a_quotation_of_his_is_not_in_the_transcript():
    """His answer is in a message of his at 20:33:21 ET on 26 Nov 2026, as a whole answer to the question the bot asked at 20:31:37 ET; the question and the option are the
    bot's words and are found in the dialog the bot put to him. Skipped where the session transcript is not on the machine (set TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    answered = asked = False
    for record in _dialog_records(path):
        result = record.get("toolUseResult") if record.get("type") == "user" else None
        answers = result.get("answers") if isinstance(result, dict) else None
        if answers:
            if QUESTION in answers and answers[QUESTION] == ANSWER and _moment(record) == "2026-11-26 20:33:21":
                answered = True
        else:
            blob = json.dumps(record, ensure_ascii=False)
            if json.dumps(QUESTION, ensure_ascii=False)[1:-1] in blob and json.dumps(OPTION, ensure_ascii=False)[1:-1] in blob \
                    and _moment(record) == "2026-11-26 20:31:37":
                asked = True
    assert answered, "his answer is not in the transcript at 20:33:21 ET, as the whole answer to the bot's first question"
    assert asked, "the bot's question and option are not in the transcript at 20:31:37 ET"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The question and the option are quoted exactly and marked as the bot's words; his answer is quoted exactly, with its time; nothing else in the paragraph is
    quoted as his (a timed quotation)."""
    words = NOTE[NOTE.index("**His words"):NOTE.index("**Readings, said plainly")]
    assert f'"{QUESTION}"' in words and f'"{OPTION}"' in words and f'"{ANSWER}"' in words
    assert "20:31:37 ET" in words and "20:33:21 ET" in words
    assert "The question text and the option texts are the bot's words; the answer is the option he chose." in words
    assert re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,60}: "', NOTE) == ["20:33:21"], "a timed quotation other than his answer"


def test_the_entry_said_a_reading_was_his_word():
    """The readings are the coordinator's and the builder's: two of them are readings of an option text, and the brief's defaults are not his answers."""
    readings = NOTE[NOTE.index("**Readings, said plainly"):NOTE.index("**What changes")]
    for needle in ("for him to confirm", '"cover both" is read as both holds', "DUE for the same-day sale", "Option 1 of the brief",
                   "Option 2, with no same-day gate", "met for this item by this dialog", "answered with its defaults, not by him",
                   "Q1-1", "Q1-2", "Q1-3", "Q1-4"):
        assert needle in readings, needle


# ---------------------------------------------------------------------------------------------- the numbers are the code's
def test_the_numbers_in_the_entry_were_not_the_constants():
    """Ten minutes, six ticks, 9.70 on a 10.00 print, the three-day lead, the 45-day ceiling, the reason, and the two calls of the helper."""
    assert lte.STALE_SALE_LEAD_MIN == 10.0 and "last ten minutes" in NOTE
    assert exit_concession_ticks(lte.LongTermExitReason.SESSION_END_STALE, 3) == 6 and "six ticks" in NOTE and "limit 9.70 on a 10.00 print" in NOTE
    assert "the first offer is six ticks under the print (limit 9.70 on a 10.00 print" in NOTE and "three ticks under the print" not in NOTE
    assert DEFAULTS["long_term_event_flatten_lead_days"] == 3 and DEFAULTS["long_term_max_hold_days"] == 45
    assert "78.2 calendar days held" in NOTE
    assert lte.LongTermExitReason.SESSION_END_STALE.value == "long_term_session_end_stale" and "`long_term_session_end_stale`" in NOTE
    source = pathlib.Path(lte.__file__).read_text()
    assert source.count("_stale_sale_for_a_hold(") == 3, "one definition and two calls"
    assert "the event flatten is due (" in source and "the max hold is reached (" in source
    for key in ("long_term_session_end_stale_ok", "long_term_same_day_only"):
        assert f"`{key}`" in NOTE
    assert "540 scenes" in NOTE


def test_the_entry_claimed_a_pin_or_a_constant_the_code_does_not_have():
    """No new setting, pin or constant, and no order site: the entry says so and the code agrees."""
    assert "No new setting, pin or constant" in NOTE
    assert [k for k in DEFAULTS if "session_end_stale" in k] == ["long_term_session_end_stale_ok"]
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    app = (ROOT / "src" / "tbot" / "app.py").read_text()
    assert (engine.count("broker.submit("), engine.count("OrderIntent(")) == (3, 2) and (app.count("broker.submit("), app.count("OrderIntent(")) == (0, 4)
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in NOTE
    assert not [n for n in dir(lte) if n.startswith("STALE_SALE_COVERS")], "a module constant that switches this part alone came back (Q1-3)"


def test_the_amendment_left_out_what_it_does_not_claim():
    for needle in ("**Not claimed.**", "Any edge.", "That it will ever fire", "nothing can be sold after 16:00",
                   "**Not locked to paper in code, said plainly.**", "**Rollback.**", "stops the WHOLE close sale", "**Deployment.**",
                   "one restart while flat, outside 09:30 to 16:00 ET and outside 05:45 to 06:15 ET", "**Go-live check:**", "30 and 31 Dec 2026"):
        assert needle in NOTE, needle


def test_the_r17_pointer_said_a_lot_can_still_be_carried_through_the_report():
    """The R17 entry said a lot with no fresh bid is held and can be carried through the report. The pointer says it no longer holds in full, since when, and what is
    still true. It names no test and nothing that claims profit."""
    pointer = R17_ENTRY[R17_ENTRY.index(R17_POINTER):]
    for needle in ("no longer hold in full", "`long_term_session_end_stale_ok`", "Since 24 Nov 2026", "since 26 Nov 2026", "last ten minutes before the close",
                   "still carries the lot through the report", "nothing can be sold after 16:00", "The text above stays as the record of 22 Nov."):
        assert needle in pointer, needle
    assert "On the report day a `long_term` lot is sold only off a fresh printed bid, and with none it is held" in R17_ENTRY[:R17_ENTRY.index(R17_POINTER)]
    assert not re.search(r"`test_[a-z0-9_]+`", pointer)
    for banned in ("guarantee", "will make money", "profitable strategy", "proves an edge"):
        assert banned not in pointer


def test_the_entry_cited_a_file_or_a_test_that_does_not_exist():
    """Every ``src/``, ``tests/``, ``scripts/`` path the amendment names exists; every test it names is a function of a test file the older entry test also searches;
    this file's own tests are not named in backticks (that older test cannot see them)."""
    for path in sorted(set(re.findall(r"`((?:src/tbot|tests|scripts)/[A-Za-z0-9_./]+\.(?:py|html))`", NOTE)) | set(re.findall(r"`(docs/long-term\.md)`", NOTE))):
        assert (ROOT / path).exists(), path
    assert (ROOT / "tests" / "fixtures" / "long_term_decide_body_1590431c.txt").exists()
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", NOTE))
    corpus = "".join((ROOT / "tests" / name).read_text() for name in ("test_long_term_session_end_stale.py", "test_long_term_session_end_stale_config.py"))
    assert len(named) >= 12, named
    assert not sorted(n for n in named if f"def {n}(" not in corpus), "the amendment names a test that the older entry test cannot find"
    own = set(re.findall(r"^def (test_[a-z0-9_]+)\(", pathlib.Path(__file__).read_text(), re.M))
    assert not (own & named), f"this file's own tests are named in the amendment: {sorted(own & named)}"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env(ceiling=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if ceiling is not None:
        env["GIT_CEILING_DIRECTORIES"] = str(ceiling)
    return env


def _git(cwd, *args, timeout=300, ceiling=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(ceiling), check=False)


def _order() -> list[str]:
    paragraph = NOTE[NOTE.index("**Rollback.**"):NOTE.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the amendment states no `git revert --no-commit ...` order"
    assert "`git log --oneline -- tests/test_close_sale_holds_claude_md_entry.py`" in paragraph
    return found.group(1).split()


def test_the_entry_named_a_commit_that_does_not_exist():
    shas = _order()
    assert len(shas) == len(set(shas)) >= 3, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the amendment) is not a commit here"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST (never at HEAD: other items land beside this part at a
    join), with that commit reverted first, as the amendment says. It applies with no conflict, and afterwards the files of THIS part are the base's (the rest of the
    tree is not compared)."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit in this repository"
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS)
    at = last.stdout.strip()
    assert last.returncode == 0 and at, f"git log found no commit that edited {THIS}"
    clone = tmp_path / "clone"
    ceiling = tmp_path.parent
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone), ceiling=ceiling)
    assert made.returncode == 0, made.stderr[:200]
    assert _git(clone, "checkout", "--detach", "-q", at, ceiling=ceiling).returncode == 0
    done = _git(clone, "revert", "--no-commit", at, *shas, ceiling=ceiling)
    assert done.returncode == 0, f"git revert --no-commit {at[:8]} {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    for path in MY_FILES:
        same = _git(clone, "diff", "--quiet", BASE, "--", path, ceiling=ceiling)
        assert same.returncode == 0, f"{path} is not the text of {BASE} after the revert order"
    assert not (clone / "tests" / "fixtures" / "long_term_decide_body_1590431c.txt").exists()
    assert POINTER not in (clone / "CLAUDE.md").read_text() and R17_POINTER not in (clone / "CLAUDE.md").read_text()
