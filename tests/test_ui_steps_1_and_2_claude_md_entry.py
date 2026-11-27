"""The CLAUDE.md entry of dashboard steps 1 and 2 (the page stops moving on its own and keeps what the reader opened, 26 Nov 2026), held to
the code, the repository and the transcript.

The entry is "The page stops moving on its own and keeps what the reader opened (dashboard steps 1 and 2: B1 to B4, 26 Nov 2026)", filed in
section 7 after the half-day rehearsal entry and its dated note. These tests read text. They keep an edit from putting a paraphrase in his
mouth, tie each claim about a file, a test, a count, a constant and a rollback to the tree, and keep the entry from claiming a gate nobody
ran. Each test is named after the mistake it prevents.

**Join-safe by construction.** Other items' entries land beside this one at the join. So (1) the entry's text ends at the first following
top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the stated revert order is APPLIED in
a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this file>``), never at
HEAD: that commit's tree holds this build and the base and nothing of what joined later; and (3) a sha that is not a commit FAILS when a
``.git`` exists (a skip is for an export with no git at all).
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import mmap
import os
import pathlib
import re
import subprocess
from zoneinfo import ZoneInfo

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
ENTRY_TEST = "tests/test_ui_steps_1_and_2_claude_md_entry.py"
LEAD = "- **The page stops moving on its own and keeps what the reader opened (dashboard steps 1 and 2: B1 to B4, 26 Nov 2026)"
HALF = "- **The half-day rehearsal: every stage of a 13:00 early close on the real `Engine.tick`"
BASE = "b1c52a8e"
"""The live ``base_tsla`` this build was made on (the SPY and QQQ removal went live on it, 26 Nov 2026)."""
CODE_COMMITS = ("e666ad34", "6b32395a", "621c1cc4", "d3b38f5d", "ce2d5400", "0b96ed39", "e0669a3c", "c0792562", "332ab310", "c1d8a7e2", "be1d5d91")
"""The commits of this build, newest first, after the commit that LAST edited this test (the entry cannot name that one: a commit cannot name
itself): the fix round's tests and its fix (``e666ad34``, ``6b32395a``, ``621c1cc4``, ``d3b38f5d``, ``ce2d5400``), the commit that added this
entry and its test (``0b96ed39``), step 2 and step 1."""
STEP2_COMMITS = ("e666ad34", "6b32395a", "621c1cc4", "d3b38f5d", "ce2d5400", "0b96ed39", "e0669a3c", "c0792562", "332ab310")
"""What takes step 2 out alone, newest first, after the commit that last edited this test: the entry goes with it (a revert of step 2's three
commits by themselves leaves an entry that names the test file they took out: review S2)."""
STEP1_HEAD = "c1d8a7e2"
"""The commit of step 1's page. The tree after the step 2 order is this commit's tree."""
PAGE = ROOT / "src/tbot/web/static/index.html"
NEW_TESTS = ("tests/test_the_page_moved_on_its_own.py", "tests/test_what_the_reader_opened_stayed_open.py")

# His words, as he typed them, with the Eastern time the transcript gives each message.
WORDS = (
    ("2026-11-25 19:34:14", "i want to enhance the ui it is so confusing what do you suggest do a research on this and expandable, collasable, and "
                            "give me sample screenhots so that i can choose. and what all features are you showing in ui from the is there where i "
                            "can merge or add filters so that it donot cluster etc"),
    ("2026-11-26 13:34:06", "i have added my answers to the claude tab you look and add in this. and add to the build plan and before you do make "
                            "sure you are 100% sure, do research and make sure you find all gaps make sure ni mistakes before you start builidng "
                            "just like you do it for all features"),
    ("2026-11-26 13:40:02", "Layout: A"),
    ("2026-11-26 13:40:02", "Take C's row that opens in place: yes"),
    ("2026-11-26 14:16:20", "Once everything is done, just in sequence, I can use just start everything. Can you start everything if you have any "
                            "questions, ask me right now because I'll not be available for next 1 or 2 hours. So if you're okay, just follow the "
                            "regular process what we follow every day. Do research, find 100% sure, find all the gaps, then start implementation. "
                            "Safe merge. Once everything is done, just whatever you're doing, you have to update in the plan as well. I mean the we "
                            "have a .md file, right? Evening build.md file, right? Add in that."),
)
WHOLE_MESSAGES = frozenset({"2026-11-25 19:34:14", "2026-11-26 13:34:06", "2026-11-26 14:16:20"})
"""The messages the entry quotes WHOLE. The two answers of 13:40:02 are single lines of a longer pasted message and are quoted as lines
(the entry says so); every other quotation is the whole of what he sent. A quotation of the middle of a message, given as if it were the
whole, passed the first check of this file because it asked only whether the words are INSIDE a message of his (review note 1, 26 Nov 2026)."""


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


def _words_paragraph() -> str:
    entry = _entry()
    return entry[entry.index("**His words"):entry.index("**Readings, said plainly.**")]


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 7 (interface), after the half-day rehearsal entry (the last entry of the section when this was written) and before section 8:
    the only position that survives other entries landing beside it."""
    at = CLAUDE.index
    assert at("## 7. Interface") < at(HALF) < at(LEAD) < at("## 8. Honesty")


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
    """The text of a message of his, or None for any other record: one typed between turns (a `user` record), or one typed while a turn runs
    (a `queue-operation` `enqueue`, and an `attachment` of type `queued_command`)."""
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


def _found_in_transcript(mm: mmap.mmap, words: str, stamp: str, whole: bool = False) -> bool:
    """True when a message of his holds ``words`` and its Eastern time is ``stamp``; with ``whole`` the message IS ``words`` and nothing more."""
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
                if text is not None and ((text.strip() == words) if whole else (words in text)) and when:
                    moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET)
                    if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                        return True
        at = mm.find(needle, end)
    return False


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation of his in the entry is in a message of his, at the time the entry gives (Eastern). A paraphrase inside quote marks
    reached this file as his words more than once (RULES-6). Skipped where the session transcript is not on the machine (set
    TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    missing = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in WORDS:
            if not _found_in_transcript(mm, words, stamp):
                missing.append((stamp, words[:60]))
    assert not missing, f"a message of his is not in the transcript at the time the entry gives: {missing}"


def test_a_quotation_of_part_of_a_message_was_given_as_the_whole_of_it():
    """The entry quotes each of these messages WHOLE (review note 1): the words in the entry are the message, and the message in the
    transcript is those words and nothing more, at the Eastern time the entry gives. A quotation of the middle of a longer message, in
    quote marks and with nothing to say it is a part, reads as the whole of what he wrote. Skipped where the transcript is not on the machine."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    words_paragraph = _words_paragraph()
    not_whole, not_in_entry = [], []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in WORDS:
            if stamp not in WHOLE_MESSAGES:
                continue
            if f'"{words}"' not in words_paragraph:
                not_in_entry.append((stamp, words[:50]))
            if not _found_in_transcript(mm, words, stamp, whole=True):
                not_whole.append((stamp, words[:50]))
    assert not not_in_entry, f"the entry does not quote the whole message: {not_in_entry}"
    assert not not_whole, f"a message is not in the transcript as the whole of these words at the time the entry gives: {not_whole}"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The entry quotes his messages as he typed them, at the time he typed them, and quotes nothing else as his: every quotation in the words
    paragraph is one of WORDS, each time named once, and the last was typed while a turn ran, and says so."""
    words = _words_paragraph()
    for _stamp, text in WORDS:
        assert f'"{text}"' in words, f"his words {text[:50]!r} are not in the entry as he typed them"
    stamps = {(s[:10], s[11:]) for s, _ in WORDS}
    assert "Wed 25 Nov 2026, 19:34:14 ET" in words and "Thu 26 Nov 2026, 13:34:06 ET" in words
    assert "13:40:02 ET" in words and "14:16:20 ET" in words and len(stamps) == 4
    quoted = re.findall(r'"([^"]{6,})"', words)
    allowed = [text for _stamp, text in WORDS]
    assert sorted(quoted) == sorted(allowed), f"a quotation in the words paragraph is not one of his messages: {quoted}"
    assert "a message he sent while a turn ran" in words and "not when he typed it" in words and "quoted whole" in words, (
        "the entry does not say that the last message was sent while a turn ran, that its time is the delivery time and that it is quoted whole")
    assert "two of them are quoted here" in words, "the entry does not say that only two of the nine answers are quoted"


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: his answers chose a layout and said yes to nine questions; this build is the part that fixes how the page
    moves; the defaults of the notes' open questions are the coordinator's, not his; the layout is later steps and NOT built."""
    entry = _entry()
    readings = entry[entry.index("**Readings, said plainly.**"):entry.index("**What changes, step 1")]
    for needle in ("is read as", "steps 1 and 2", "by the coordinator's instruction and not by him", "a reload opens at the top",
                   "does nothing", "no per-tab depth memory", "NOT kept open across a reload", "Working practice", "Safe merge",
                   "This builder did the build and its own mutation run only"):
        assert needle in readings, f"the readings do not say {needle!r}"
    assert "is NOT built here" in entry[:entry.index("**His words")], "the lead does not say that the layout is NOT built"


# ---------------------------------------------------------------------------------------------- the code and the tree
def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def test_the_entry_stated_a_constant_the_page_does_not_hold():
    """The numbers the entry gives for the page are the page's: the cap of kept keys, the new id, the panels the helper wraps and the
    attributes it reads."""
    entry, page = _entry(), _page()
    cap = re.search(r"const OPEN_KEEP_MAX=(\d+);", page)
    assert cap and f"`OPEN_KEEP_MAX` ({cap.group(1)})" in entry, "the entry's cap is not the page's"
    assert 'id="top-picks"' in page and "`id=\"top-picks\"`" in entry
    for panel in ("trades", "strategy-boxes-paper", "strategy-boxes-shadow", "lab", "switches", "switch-modes", "shadow-stats",
                  "shadow-auto-promotions"):
        assert f'keepOpen("{panel}"' in page, f"the entry says {panel} is wrapped and the page does not wrap it"
        assert f"`{panel}`" in entry, f"{panel} is wrapped by the page and the entry does not name it"
    for attribute in ("data-keep", "data-keep-scroll"):
        assert attribute in entry and attribute in page
    assert "`tradeKeys`" in entry and "function tradeKeys(" in page


def test_the_entry_named_a_renderer_that_has_a_caller():
    """The three renderers the entry says build scroll boxes and are never drawn are on the page, and nothing on the page calls them
    (``esTable`` is the table helper of ``renderEventStudy`` and of the helpers only that renderer uses)."""
    page = _page()
    for name in ("renderCostAlt", "renderResearchDaily", "renderEventStudy"):
        assert f"function {name}(" in page, f"{name} is not on the page"
        assert not re.search(rf"(?<!function )\b{name}\(", page), f"{name} has a caller: the entry says it is never drawn"
        assert f"`{name}`" in _entry()
    assert "function esTable(" in page and "`esTable`" in _entry()
    callers = {m.start() for m in re.finditer(r"(?<!function )\besTable\(", page)}
    event_study = (page.index("function esKind("), page.index("function renderEventStudy("))
    assert callers and all(event_study[0] <= at < event_study[1] for at in callers), (
        "esTable is called from outside the event-study helpers the entry names")


def test_the_page_gained_a_control_a_route_or_a_listener():
    """The entry says the counts of the page are those of the base. Compared with the base page (git), and the page lock's own test is the
    authority; this one keeps the entry from saying it without the numbers."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    shown = _git(ROOT, "show", f"{BASE}:src/tbot/web/static/index.html")
    assert shown.returncode == 0, f"{BASE} is not a commit here"
    base = shown.stdout
    for pattern in ("<button", "<form", "<input", "addEventListener(", "fetch(", "method:", "body:", "headers:", "<a ", "href="):
        # DASHBOARD LAYOUT C, group 1 (26 Nov 2026): the three tab links left the page, so the counts of `<a ` and `href=` fell (5 to 2), and
        # `body:` fell from 1 to 0 (a CSS comment about the tab rule went with the tab rules). No count may be HIGHER than at the base: this
        # entry said "equal" as a proxy for "no new control, link, route or listener", and the page-lock test is the authority for that.
        assert _page().count(pattern) <= base.count(pattern), f"the count of {pattern!r} rose since {BASE}"
        if pattern not in ("<a ", "href=", "body:"):
            assert _page().count(pattern) == base.count(pattern), f"the count of {pattern!r} moved since {BASE}"
    assert re.search(r"function onHashChange\(\)\{\s*applyTab\(\);\s*if\(lastD\) paint\(lastD\);\s*\}", _page())


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of the two new test files (or of this file), none is listed twice,
    all of the new files' tests are listed, and every file in the Files line is on the tree."""
    entry = _entry()
    tail = entry[entry.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) >= 30, names
    assert len(names) == len(set(names)), "a test name is listed twice"
    defined: set[str] = set()
    for rel in (*NEW_TESTS, ENTRY_TEST):
        defined |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / rel).read_text(), re.M))
    for name in names:
        assert name in defined, f"{name} is not a test of this build"
    new_only: set[str] = set()
    for rel in NEW_TESTS:
        new_only |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / rel).read_text(), re.M))
    assert new_only <= set(names), f"the entry leaves out tests of the two new files: {sorted(new_only - set(names))}"
    files = entry[entry.rindex("Files:"):]
    listed = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py|src/tbot/web/static/index\.html)`", files)
    assert len(listed) >= 8, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel


def test_the_entry_claimed_a_gate_nobody_ran():
    """The adversarial review, the independent verifier and the full suite are the coordinator's. The entry says so, and says of the run
    that it is the builder's own."""
    entry = _entry()
    assert "VERIFIED" not in entry.replace("NOT claimed", ""), "the entry claims a verdict that nobody has given"
    assert entry.count("MERGE AFTER FIXES") == 1 and "MERGE AFTER FIXES" in _fix_round_paragraph(), (
        "the review's verdict is claimed outside the fix-round paragraph, or more than once")
    claimed = entry[entry.index("**Not claimed.**"):entry.index("**Not locked to paper in code, said plainly.**")]
    for needle in ("The independent verifier and the full suite are the coordinator's and are NOT claimed here",
                   "the adversarial review has run and the fix round below answers it",
                   "That is this builder's own run, not an independent verifier's", "the full suite passes: it was not run",
                   "no live request was made"):
        assert needle in claimed, f"the not-claimed paragraph does not say {needle!r}"


def test_the_entry_called_the_page_locked_to_paper_in_code():
    """The page has no switch and no profile check; the entry says it runs on every profile."""
    entry = _entry()
    paragraph = entry[entry.index("**Not locked to paper in code, said plainly.**"):entry.index("**Rollback.**")]
    assert "no setting, no pin and no profile check" in paragraph and "every profile" in paragraph


def test_the_entry_left_out_a_limit_it_knew():
    """The limits the builder met are in the entry: the hidden pane, the cap, the shared key, what is left out, the link of the tab shown and
    the first reload."""
    entry = _entry()
    limits = entry[entry.index("**What the page does not do, said plainly.**"):entry.index("**Not claimed.**")]
    for needle in ("whose pane is hidden", "More than 200 folds", "share one fold state", "`overflow-x:auto`", "`renderCostAlt`",
                   "static scroll containers", "does nothing now", "restores once", "Back and Forward were not measured"):
        assert needle in limits, f"the limits do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the fix round (review of 26 Nov 2026)
FIX_ROUND_LEAD = "**Fix round 1 (26 Nov 2026, after the adversarial review).**"
FIX_ROUND_TESTS = (
    "test_rows_that_had_left_the_page_closed_a_row_the_reader_had_just_opened",
    "test_the_cap_dropped_the_key_that_left_last_and_kept_the_one_that_left_first",
    "test_the_cap_with_more_than_200_open_on_the_page_closed_the_wrong_ones",
    "test_the_step_two_order_left_the_entry_naming_a_test_file_it_took_out",
    "test_a_server_string_in_a_key_reached_the_page_as_markup",
    "test_a_reopened_row_showed_the_caret_of_a_closed_row",
    "test_a_list_scrolled_a_few_pixels_was_put_back_at_its_top",
    "test_two_switch_groups_shared_one_scroll_key",
    "test_a_lab_book_list_scrolled_lost_its_place",
    "test_a_quotation_of_part_of_a_message_was_given_as_the_whole_of_it",
)
"""The tests the fix round added, each named in the fix-round paragraph."""


def _fix_round_paragraph() -> str:
    entry = _entry()
    assert FIX_ROUND_LEAD in entry, "the entry has no paragraph for the fix round that answered the review"
    begin = entry.index(FIX_ROUND_LEAD)
    return entry[begin:entry.index("**Rollback.**", begin)]


def test_the_entry_had_no_fix_round_paragraph_for_the_review():
    """The review of 26 Nov 2026 said MERGE AFTER FIXES. The entry says what it found (S1 the cap, S2 the step 2 order, S3 the tests that could
    not fail, and the notes), what was done and each new test by name, says which notes were not changed and why, and says that nothing in
    the fix round was reviewed again."""
    para = _fix_round_paragraph()
    for name in FIX_ROUND_TESTS:
        assert f"`{name}`" in para, f"the fix-round paragraph does not name {name}"
    for needle in ("(S1)", "(S2)", "(S3)", "MERGE AFTER FIXES", "Not changed, said plainly", "has not been reviewed again",
                   "the independent verifier and the full suite are the coordinator's"):
        assert needle in para, f"the fix-round paragraph does not say {needle!r}"


def test_the_entry_gave_the_cap_a_limit_the_page_does_not_have():
    """Limit (2) said 'the oldest keys are dropped at the next refresh and those folds close', and the page's comment said a key that never
    returns ages out: both false of the first build (S1). The entry now says which keys the cap drops, in both places."""
    entry = _entry()
    limits = entry[entry.index("**What the page does not do, said plainly.**"):entry.index("**Not claimed.**")]
    assert "the oldest keys are dropped at the next refresh and those folds close" not in limits
    for needle in ("More than 200 folds open in one panel at once", "the ones drawn first (highest in the panel) close",
                   "no key that has left the page is kept in their place", "left the page longest ago are dropped first"):
        assert needle in limits, f"the cap's limit does not say {needle!r}"
    step2 = entry[entry.index("**What changes, step 2"):entry.index("**Measured, before and after")]
    assert "the one that left longest ago first" in step2 and "never closed for one that left" in step2, \
        "the step 2 text does not say which keys the cap drops"
    page = _page()
    comment = page[page.index("// ---- B3 and B3b"):page.index("const OPEN_KEEP_MAX=")]
    assert "the one that left longest ago first" in comment and "AT ONCE: then the ones drawn first close" in comment


def test_the_entry_called_a_real_shadow_cost_noise():
    """The reviewer measured about +5 ms (+8%) on the Shadow tab's paint in two runs. The entry called the difference the noise of a loaded
    host. It says the Shadow cost is small and real, gives the reviewer's figures as the reviewer's, and says Paper is within noise."""
    entry = _entry()
    cost = entry[entry.index("Cost, the median of 15 calls"):entry.index("The notes measured on the LIVE page")]
    assert "noise of a loaded host" not in cost, "the entry still calls the Shadow cost the noise of a loaded host"
    for needle in ("The reviewer's own run", "about +5 ms (+8%) in both runs", "small and real, not only noise", "on Paper it is within noise"):
        assert needle in cost, f"the cost paragraph does not say {needle!r}"


def test_the_entry_left_out_what_a_reload_does_after_a_rollback():
    """After a rollback a tab that already had the new page open still opens at the top on a reload, because its history entry stays on
    `manual` (measured: new page, then the old page, in one tab). The rollback paragraph says so and says it was measured."""
    entry = _entry()
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    for needle in ("After a rollback, a reload in a browser tab that already had the new page open still opens at the top",
                   "its history entry stays on `manual`", "until the tab is closed or opened again", "measured"):
        assert needle in paragraph, f"the rollback paragraph does not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(), check=False)


def _orders() -> tuple[list[str], list[str]]:
    entry = _entry()
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    assert f"`git log -1 --format=%H -- {ENTRY_TEST}`" in paragraph
    whole = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert whole, "the entry states no `git revert --no-commit ...` order for the whole build"
    prefixed, step2 = _stated_step_two()
    assert prefixed, "the entry's order for step 2 alone does not start with the commit that last edited this test"
    return whole.group(1).split(), step2


def test_the_entry_named_a_commit_that_does_not_exist():
    whole, step2 = _orders()
    assert tuple(whole) == CODE_COMMITS, f"the entry's order {whole} is not the commits of the build {CODE_COMMITS}"
    assert tuple(step2) == STEP2_COMMITS and set(step2) <= set(whole) and tuple(whole[:len(step2)]) == tuple(step2)
    assert len(whole) == len(set(whole)) >= 4
    assert tuple(whole[len(step2):]) == ("c1d8a7e2", "be1d5d91"), "the whole order is the step 2 order and then step 1"
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, STEP1_HEAD, *whole):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


LAST_EDIT_BEFORE_LAYOUT_C = "bfd474b6"
"""The commit that last edited this test before dashboard layout C, group 1 (26 Nov 2026) edited it (the counts of the page, above, and this
pin). The orders below are applied at THIS commit, as they were: group 1 rewrote the page and two of this entry's test files, so the
orders of steps 1 and 2 no longer revert cleanly on a head that holds it (the S1 entry in section 2 pinned its orders the same way). The
entry's rollback paragraph names `git log -1 --format=%H -- tests/test_ui_steps_1_and_2_claude_md_entry.py`; since group 1 that command
names a later commit, and this one is the commit it named."""


def _clone_at_the_last_edit(tmp_path):
    entry_commit = LAST_EDIT_BEFORE_LAYOUT_C
    assert _git(ROOT, "cat-file", "-e", f"{entry_commit}^{{commit}}").returncode == 0, (
        f"{entry_commit} (the commit that last edited this test before layout C) is not a commit here")
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
    return clone, entry_commit


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the
    module docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards,
    with nothing left behind. A sha that is not a commit FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    whole, _ = _orders()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *whole):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    clone, entry_commit = _clone_at_the_last_edit(tmp_path)
    done = _git(clone, "revert", "--no-commit", entry_commit, *whole)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(whole)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
    for rel in (*NEW_TESTS, ENTRY_TEST):
        assert not (clone / rel).exists(), f"{rel} is still there after the revert order"
    assert 'id="shadow"' in (clone / "src/tbot/web/static/index.html").read_text(encoding="utf-8")


def test_the_step_two_revert_order_did_not_apply(tmp_path):
    """Step 2 alone comes out clean WITH the entry and its test, and leaves exactly the tree of step 1's head: the Top picks id is renamed, the
    scroll restoration is set, the keep-open helper is gone, step 2's test file is gone, and no entry is left to describe code that is not there."""
    prefixed, step2 = _stated_step_two()
    assert prefixed
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    clone, entry_commit = _clone_at_the_last_edit(tmp_path)
    done = _git(clone, "revert", "--no-commit", entry_commit, *step2)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(step2)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", STEP1_HEAD).returncode == 0, f"the tree is not the tree of {STEP1_HEAD} after the step 2 order"
    assert _git(clone, "diff", "--cached", "--quiet", STEP1_HEAD).returncode == 0
    assert not _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split(), "the step 2 order left files behind"
    page = (clone / "src/tbot/web/static/index.html").read_text(encoding="utf-8")
    assert 'id="top-picks"' in page and "function keepOpen(" not in page and 'scrollRestoration="manual"' in page
    assert not (clone / "tests/test_what_the_reader_opened_stayed_open.py").exists()
    assert (clone / "tests/test_the_page_moved_on_its_own.py").exists() and not (clone / ENTRY_TEST).exists()
    assert LEAD not in (clone / "CLAUDE.md").read_text(), "the entry is still in CLAUDE.md after the step 2 order"


def _stated_step_two() -> tuple[bool, list[str]]:
    """The entry's own words for taking step 2 out alone: whether the commit that last edited this test is reverted first (the entry cannot
    name it: a commit cannot name itself), and the commits it names after that."""
    entry = _entry()
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    found = re.search(r"Step 2 alone[^`]*?(?P<first>the commit that last edited [^`]*?)?`(?:git revert --no-commit )?(?P<shas>(?:[0-9a-f]{8} ?)+)`",
                      paragraph)
    assert found, "the entry states no order for step 2 alone"
    return bool(found.group("first")), found.group("shas").split()


def _paths_the_entry_names(claude: str) -> list[str]:
    """Every file path the entry names in its Files line, and every test file it names in its text (a path under tests/, src/ or scripts/)."""
    raw = _raw(claude)
    return sorted(set(re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/.\-]+\.(?:py|html))`", raw)))


def test_the_step_two_order_left_the_entry_naming_a_test_file_it_took_out(tmp_path):
    """The review of 26 Nov 2026 (S2): the stated order for step 2 alone applied cleanly, and then the entry and its test still named step 2's
    test file and its cap, so two tests of this file failed on the tree it left. After the stated order is applied (in a clone checked out at the
    commit that last edited this test), every file the entry still names must be on the tree, or the entry must be gone from CLAUDE.md with it:
    an entry never describes code that is not there."""
    prefixed, step2 = _stated_step_two()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    clone, entry_commit = _clone_at_the_last_edit(tmp_path)
    order = ([entry_commit] if prefixed else []) + step2
    done = _git(clone, "revert", "--no-commit", *order)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(order)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    claude = (clone / "CLAUDE.md").read_text()
    if LEAD not in claude:
        return                                                  # the entry went with step 2: nothing left to name a missing file
    missing = [rel for rel in _paths_the_entry_names(claude) if not (clone / rel).exists()]
    assert not missing, f"the stated order for step 2 alone leaves an entry that names files it took out: {missing}"


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order test must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_clone_at_the_last_edit")
    calls = [[a.value if isinstance(a, ast.Constant) else None for a in c.args[1:]]
             for c in ast.walk(func) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_git"]
    # Layout C, group 1 (26 Nov 2026): the commit is pinned (LAST_EDIT_BEFORE_LAYOUT_C), not found with `git log`, because this file was
    # edited after it; HEAD is still never used.
    assert re.fullmatch(r"[0-9a-f]{8}", LAST_EDIT_BEFORE_LAYOUT_C)
    assert ["checkout", "--detach", "-q", None] in calls, "the order is not applied at a named commit"
    assert not [c for c in calls if "HEAD" in c], "the order was tried at HEAD"
