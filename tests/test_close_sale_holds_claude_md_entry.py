"""The CLAUDE.md paragraph of the close sale for the event-flatten and max-hold holds (26 Nov 2026), held to the code, the repository and the transcript.

The paragraph is a dated amendment filed INSIDE the LONG-TERM-SESSION-END-STALE entry ("A close sale off the last known bid", section 4), at its end,
and a dated pointer inside the R17-EVERY-REPORT entry. These tests read text. They keep the quotation of his answer exact (and the bot's question marked
as the bot's), tie each number to the code, keep both amendments where the older entries can be found, and APPLY the stated revert order.

**Join-safe by construction.** Other items' entries land beside this one at a join. So (1) each entry is cut at the first top-level bullet that follows it,
never at a fixed next heading; (2) the revert order is applied in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST FILE
(never at HEAD), with that commit reverted first, and afterwards only the files of THIS part are compared with the base (since the T-STAMP fix of 27 Nov 2026 that
commit is the pinned ``ORDER_AT``, not ``git log -1``, which now names the T-STAMP commit); (3) a sha that is not a commit FAILS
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
from tests._order_sites import assert_order_sites
from tests._transcript_stamp import eastern_stamp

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


def _moment(record: dict) -> str | None:
    """The record's Eastern time, or ``None`` for a record with no usable ``timestamp`` (T-STAMP, 27 Nov 2026: an ``api-request-blob`` holds the dialog and has none; it
    was ``record["timestamp"]`` and raised ``KeyError``). ``None`` never equals a stated time, so such a record is never a match."""
    return eastern_stamp(record)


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
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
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


# ---------------------------------------------------------------------------------------------- the review's text notes (fix round 1)
def test_the_entry_named_a_lead_day_that_the_last_ten_minutes_cannot_reach():
    """On Fri 2 Apr 2027 the 09:01 deliveries release has passed by 15:50, so the next event is 21 Apr and the day is not inside a lead in the last ten minutes. The lead
    that the close sale reaches ends on 1 Apr. The code says so: the next event at 15:55 on 2 Apr is the report of 21 Apr (19 days out)."""
    from tbot.data.events import TSLA_SCHEDULE, next_scheduled

    assert "30 Mar to 1 Apr 2027" in NOTE and "30 Mar to 2 Apr" not in NOTE and "30 Mar to 2 Apr" not in CLAUDE
    when = dt.datetime(2027, 4, 2, 15, 55, tzinfo=ET)
    found = next_scheduled(when, schedule=list(TSLA_SCHEDULE))
    assert found is not None and found.when.astimezone(ET).date() == dt.date(2027, 4, 21), found
    before = next_scheduled(dt.datetime(2027, 4, 1, 15, 55, tzinfo=ET), schedule=list(TSLA_SCHEDULE))
    assert before is not None and before.when.astimezone(ET).date() == dt.date(2027, 4, 2), before
    for sentence in ("In the last ten minutes of Fri 2 Apr 2027 the next event is the one of 21 Apr", "the 09:01 deliveries release has passed"):
        assert sentence in NOTE, sentence


def test_the_entry_left_out_the_lot_with_an_unknown_fill_time():
    """A lot with ``opened_at`` None is due inside the flatten window (``_same_day_due``) and flips too: 23 of the 686 flips of the review's differential. The text says so,
    and the code agrees: with no fill time the same-day sale is due inside the window."""
    assert "A lot with an unknown fill time (`opened_at` is `None`) inside a lead" in NOTE and "23 of the 686 flips" in NOTE
    src = pathlib.Path(lte.__file__).read_text()
    due = src[src.index("def _same_day_due"):src.index("def _stale_close_sale")]
    assert "opened_at" in due and "None" in due


def test_the_entry_gave_the_first_offer_as_if_no_offer_had_been_declined():
    """"Six ticks under the print" is the first offer with no declined offer just before it: the ladder is one count for the lot, so declined fresh offers carry into the
    stale ones. The text says it, with the review's figures, and says that a lot in a lead can be declined from 09:30."""
    for needle in ("**That is the first offer with no declined offer just before it.**", "declined fresh event-flatten offers from 15:45", "7.00, then 5.00 by 15:55",
                   "the same happens at the base for rung 7", "declined from 09:30", "already sit at the 50% cap"):
        assert needle in NOTE, needle


def test_the_entry_hid_that_a_fault_hold_does_not_say_it():
    """A fault in the helper gives the rung's own HOLD text; only the ERROR line says the close sale could not be read. The text says it, and the code agrees: the
    helper's ``except`` logs and returns None, and the caller's detail carries nothing about it."""
    assert "does not say that the close sale could not be read" in NOTE and "only the ERROR line in the log says it" in NOTE
    src = pathlib.Path(lte.__file__).read_text()
    helper = src[src.index("def _stale_sale_for_a_hold"):src.index("def decide")]
    assert "log.exception(" in helper and "return None" in helper and "unreadable" not in helper


def test_the_top_of_the_file_said_p1s_order_leaves_a_tree_it_does_not_leave():
    """The P1 paragraph says P1's order "leaves the tree of `b1c52a8e`". With decisions 1 and 2 joined it leaves their files too. A dated paragraph after it says to take them
    out first, in either sequence, then P1's order."""
    top = CLAUDE[:CLAUDE.index("\n---\n")]
    lead = "**Amendment of 26 Nov 2026 to the rollback sequence (decisions 1 and 2).**"
    assert top.count(lead) == 1 and top.index("**Amendment of 26 Nov 2026 to the rollback sequence (P1).**") < top.index(lead)
    paragraph = _flat(top[top.index(lead):top.index("\n", top.index(lead))])
    for needle in ("With decisions 1 and 2 joined that is not true", "**With decisions 1 and 2 joined, take them out first**", "in either sequence",
                   "then P1's order applies as written and leaves the tree of `b1c52a8e`", "`tests/test_close_sale_holds_claude_md_entry.py` applies both orders and then P1's"):
        assert needle in paragraph, needle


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


CODE_COMMITS = ("62a77bae", "e92b5023", "66659ec2", "b5b4609d", "c5cfbdf7", "6e673b3f", "c663ad71", "14b298f5", "aa43eb09", "6abb78f8")
"""The commits of this part, newest first, without the commit that last edited this test (the order names it by ``git log``)."""
ORDER_AT = "eba882dc"
"""T-STAMP (27 Nov 2026): the commit that last edited THIS test before the T-STAMP commit. The rollback orders are applied here and no longer at ``git log -1``, which now names the
T-STAMP commit: a clone checked out there would not have ``eba882dc`` reverted and the order would conflict (``eba882dc`` and the commits below it edit the same lines of CLAUDE.md)."""
PART2_AT = "e92b5023"
"""The same for the settings-copy part's test (``PART2_TEST``): the commit that last edited it before its own T-STAMP commit."""


def _pinned(sha: str, path: str) -> str:
    """The full hash of ``sha``, after checking that it is a commit and that it edited ``path`` (so it is the last edit of ``path`` as of itself)."""
    full = _git(ROOT, "rev-parse", f"{sha}^{{commit}}").stdout.strip()
    assert full, f"{sha} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", full, "--", path).stdout.strip()
    assert last == full, f"{sha} is not a commit that edited {path}"
    return full
PART2_TEST = "tests/test_bad_settings_copy_claude_md_entry.py"
P1_LEAD = "- **The Pyth standby price source was removed: the bot asks nobody for a TSLA price it cannot read (P1, 26 Nov 2026)"
P1_TREE = "b1c52a8e"


def test_the_stated_order_left_out_a_commit_that_edited_the_entry():
    """Every commit that edited this part's entry test or its CLAUDE.md paragraphs, other than the last one, is in the order: a commit left out conflicts when the older ones
    are reverted (the first order of fix round 1 left out the commit that first wrote the paragraph)."""
    assert tuple(_order()) == CODE_COMMITS


def _order_in(paragraph_start: str, marker_test: str) -> list[str]:
    text = _flat(CLAUDE[CLAUDE.index(paragraph_start):])
    rollback = text[text.index("**Rollback.**"):text.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", rollback)
    assert found and f"`git log --oneline -- {marker_test}`" in rollback, paragraph_start
    return found.group(1).split()


def test_the_two_orders_and_then_p1s_order_did_not_apply(tmp_path):
    """The review's note 6, applied. In a throwaway ``git clone --shared`` (with ``GIT_CEILING_DIRECTORIES`` set: the home folder is a git repository) checked out at the commit that
    LAST EDITED THIS TEST: the order of this part (that commit first), committed; the order of decision 2 (the commit that last edited ITS test first, when that is not the
    same commit), committed; then P1's stated order (the commit that last edited P1's entry test first). The tree equals ``b1c52a8e``, with nothing left behind. A sha that
    is not a commit FAILS when a ``.git`` exists."""
    part1 = _order()
    part2 = _order_in("*Amended 26 Nov 2026 (a settings copy that is not an object; his answer of 20:33:21 ET).*", PART2_TEST)
    p1_text = _flat(CLAUDE[CLAUDE.index(P1_LEAD):])
    p1_text = p1_text[:p1_text.index("**Deployment.**", p1_text.index("**Rollback.**"))]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", p1_text[p1_text.index("**Rollback.**"):])
    assert found, "P1's entry states no order"
    p1 = found.group(1).split()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, P1_TREE, *part1, *part2, *p1):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    at = _pinned(ORDER_AT, THIS)
    at2 = _pinned(PART2_AT, PART2_TEST)
    clone = tmp_path / "clone"
    ceiling = tmp_path.parent
    ident = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
    assert _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone), ceiling=ceiling).returncode == 0
    assert _git(clone, "checkout", "--detach", "-q", at, ceiling=ceiling).returncode == 0
    done = _git(clone, "revert", "--no-commit", at, *part1, ceiling=ceiling)
    assert done.returncode == 0, f"this part's order failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, *ident, "commit", "-q", "-m", "decision 1 taken out", ceiling=ceiling).returncode == 0
    rest = [x for x in ([at2] if at2 != at and at2[:8] not in part1 else []) + part2 if _git(clone, "merge-base", "--is-ancestor", x, "HEAD", ceiling=ceiling).returncode == 0]
    done = _git(clone, "revert", "--no-commit", *rest, ceiling=ceiling)
    assert done.returncode == 0, f"the order of decision 2 failed after decision 1 was taken out: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE, ceiling=ceiling).returncode == 0 and _git(clone, "diff", "--cached", "--quiet", BASE, ceiling=ceiling).returncode == 0, \
        f"the tree is not the text of {BASE} after both orders"
    assert _git(clone, *ident, "commit", "-q", "-m", "decision 2 taken out", ceiling=ceiling).returncode == 0
    p1_test = _git(clone, "log", "-1", "--format=%H", "--", "tests/test_remove_pyth_claude_md_entry.py", ceiling=ceiling).stdout.strip()
    assert p1_test
    done = _git(clone, "revert", "--no-commit", p1_test, *p1, ceiling=ceiling)
    assert done.returncode == 0, f"P1's order failed after decisions 1 and 2 were taken out: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", P1_TREE, ceiling=ceiling).returncode == 0, f"the tree is not the text of {P1_TREE} after the three orders"
    assert _git(clone, "diff", "--cached", "--quiet", P1_TREE, ceiling=ceiling).returncode == 0
    stray = _git(clone, "ls-files", "--others", "--exclude-standard", ceiling=ceiling).stdout.split()
    assert not stray, f"the orders left files behind: {stray}"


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
    at = _pinned(ORDER_AT, THIS)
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
# (26 Nov 2026, join prep: the close-sale order reverts e92b5023, which also edited the settings-copy entry test, once; the sequence test skips it for part 2.)
