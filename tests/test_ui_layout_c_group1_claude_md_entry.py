"""The CLAUDE.md entry of dashboard layout C, group 1 (the frame: steps 3, 4a, 4b, 7 and 8, 26 Nov 2026), held to the code, the repository and
the transcript.

The entry is "One page in two columns: the held lots and the money line first, a side column of closed sections, one line under each section
title, a header of six plain items and eight reads stopped (dashboard layout C, group 1, ...)", filed in section 7 right after the entry of
dashboard steps 1 and 2 and before section 8. These tests read text. They keep an edit from putting a paraphrase in his mouth, tie each claim
about a file, a test, a count, a constant and a rollback to the tree, and keep the entry from claiming a gate nobody ran. Each test is named
after the mistake it prevents.

**Join-safe by construction.** Other items' entries land beside this one at the join. So (1) the entry's text ends at the first following
top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the stated revert order is APPLIED in a
throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this file>``), never at HEAD:
that commit's tree holds this build and the base and nothing of what joined later; (3) the stated order is compared with the commits that
``git rev-list --no-merges <base>..<that commit>^`` lists, so a commit of the build that the order leaves out fails the test; and (4) a sha that
is not a commit FAILS when a ``.git`` exists (a skip is for an export with no git at all).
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
ENTRY_TEST = "tests/test_ui_layout_c_group1_claude_md_entry.py"
ORDER_AT = "0fef1a6d"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = "- **One page in two columns: the held lots and the money line first, a side column of closed sections"
OLD_LEAD = "- **The page stops moving on its own and keeps what the reader opened (dashboard steps 1 and 2: B1 to B4, 26 Nov 2026)"
HONESTY = "## 8. Honesty"
BASE = "9539e89f"
"""The base this build was made on: dashboard steps 1 and 2 (``bfd474b6``) joined with the night-quote change N1 (``e55fbb21``) and the Pyth
removal (``1590431c``)."""
BUILD_COMMITS = ("cba6cd18", "dc9f9d8a", "209aa25d", "f895cfa1", "a0ff6390", "ae267079", "f95383f9", "f3df4cc5", "42cfe234", "1ecabe2c",
                 "d5799671", "bfef52e6", "2001a082", "b467174d", "f985b2d9", "75f282cc", "281d175b", "cf59ec4c", "62760373", "36172f88",
                 "c5ce4f89", "1b40f7ad", "4cdde9bd", "109b19f0", "0d63a3f6", "da2ca1f4", "b7437c3d", "3b60aae9", "25b4a4c0")
"""The commits of this build, newest first, after the commit that LAST edited this test (the entry cannot name that one: a commit cannot name
itself). The test below compares this tuple with ``git rev-list --no-merges BASE..<last edit>^``."""
PAGE = ROOT / "src/tbot/web/static/index.html"
VERIFY_UI = ROOT / "scripts/verify_ui.py"
NEW_TESTS = ("tests/test_the_one_page_frame.py", "tests/test_the_section_lines.py", "tests/test_the_header_of_six.py",
             "tests/test_the_page_stopped_reading_what_nothing_draws.py", "tests/test_an_opened_side_section_covered_the_sell_buttons.py",
             "tests/test_layout_c_group1_fix_round_1.py")
SIDE = ("sec-health", "sec-money", "sec-why", "sec-learning", "sec-market", "sec-switches", "sec-logs")
WIDE = ("sec-trades", "sec-strategies")
TITLES = {"sec-trades": "Trades and results", "sec-strategies": "Strategies", "sec-why": "Why no trade right now",
          "sec-money": "Money and risk", "sec-learning": "Learning and research", "sec-health": "Health and trust",
          "sec-market": "Market data", "sec-switches": "Switches and settings", "sec-logs": "Logs"}
EIGHT = ("/api/contracts", "/api/regime", "/api/forecast", "/api/watchlist", "/api/precedent", "/api/cost_alternatives",
         "/api/event_study", "/api/research_daily")

# His words, as he typed them, with the Eastern time the transcript gives each message.
WORDS = (
    ("2026-11-26 17:23:41", "i like option c can you go from opetion a to c?"),
    ("2026-11-26 13:40:02", "Dashboard answers:"),
    ("2026-11-26 13:40:02", "Layout: A"),
    ("2026-11-26 13:40:02", "Take C's row that opens in place: yes"),
    ("2026-11-26 13:40:02", "1. Open now (held lots with Sell) at the top: yes"),
    ("2026-11-26 13:40:02", "2. Close the listed sections by default: yes"),
    ("2026-11-26 13:40:02", "3. MACD/RSI to the shadow side, long_term to the paper side: yes"),
    ("2026-11-26 13:40:02", "4. Header of 6 plain items: yes"),
    ("2026-11-26 13:40:02", "5. Filters as address links (page-lock test change): yes"),
    ("2026-11-26 13:40:02", "6. Long lists open on today, fills or practice trades: yes"),
    ("2026-11-26 13:40:02", "7. Plain words on the main view: yes"),
    ("2026-11-26 13:40:02", "8. Colour: grey, amber, red; red and green for money: yes"),
    ("2026-11-26 13:40:02", "9. Stop the 8 unused data reads: yes"),
    ("2026-11-26 14:16:20", "Once everything is done, just in sequence, I can use just start everything. Can you start everything if you have any "
                            "questions, ask me right now because I'll not be available for next 1 or 2 hours. So if you're okay, just follow the "
                            "regular process what we follow every day. Do research, find 100% sure, find all the gaps, then start implementation. "
                            "Safe merge. Once everything is done, just whatever you're doing, you have to update in the plan as well. I mean the we "
                            "have a .md file, right? Evening build.md file, right? Add in that."),
)
WHOLE_MESSAGES = frozenset({"2026-11-26 17:23:41", "2026-11-26 14:16:20"})
"""The messages the entry quotes WHOLE. The eleven lines of 13:40:02 are lines of a longer pasted message and are quoted as lines (the entry
says so); every other quotation is the whole of what he sent."""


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


def _old_entry(claude: str = CLAUDE) -> str:
    return _flat(_raw(claude, OLD_LEAD))


def _words_paragraph() -> str:
    entry = _entry()
    return entry[entry.index("**His words"):entry.index("**Readings, said plainly.**")]


def _paragraph(start: str, end: str) -> str:
    entry = _entry()
    begin = entry.index(start)
    return entry[begin:entry.index(end, begin)]


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 7 (interface), after the entry of dashboard steps 1 and 2 and before section 8: the only position that survives other entries
    landing beside it."""
    at = CLAUDE.index
    assert at("## 7. Interface") < at(OLD_LEAD) < at(LEAD) < at(HONESTY)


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
    """The entry quotes two messages WHOLE (17:23:41 and 14:16:20): the words in the entry are the message, and the message in the transcript
    is those words and nothing more, at the Eastern time the entry gives. Skipped where the transcript is not on the machine."""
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
    paragraph is one of WORDS. The last was sent while a turn ran, and the entry says so and says that it is quoted whole; the pasted block
    is quoted as lines, and the entry says that its first two lines and its nine numbered answers are all of it."""
    words = _words_paragraph()
    for _stamp, text in WORDS:
        assert f'"{text}"' in words, f"his words {text[:50]!r} are not in the entry as he typed them"
    quoted = re.findall(r'"([^"]{6,})"', words)
    assert sorted(quoted) == sorted(text for _stamp, text in WORDS), f"a quotation in the words paragraph is not one of his messages: {quoted}"
    for needle in ("Thu 26 Nov 2026, 17:23:41 ET", "13:40:02 ET", "14:16:20 ET", "a message he sent while a turn ran",
                   "not when he typed it", "quoted whole", "each line is quoted here as he wrote it",
                   "the first two lines and the nine numbered answers are all of it"):
        assert needle in words, f"the words paragraph does not say {needle!r}"


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: "option c" is mock-up C, "go from option a to c" means build C where the block said A; six of the nine
    answers are this group's contents and three are groups 2 and 3; the notes' open questions were answered with the notes' defaults by the
    coordinator and not by him; the review, the verifier and the full suite are the coordinator's; the plan file is the coordinator's."""
    entry = _entry()
    readings = entry[entry.index("**Readings, said plainly.**"):entry.index("**What changes, the frame")]
    for needle in ("is read as", "mock-up C", "Six of the nine answers", "belong to groups 2 and 3 and are NOT built here",
                   "by the coordinator's instruction and not by him", "Working practice", "Safe merge",
                   "This builder did the build and its own mutation run only", "edited no plan file"):
        assert needle in readings, f"the readings do not say {needle!r}"
    lead = entry[:entry.index("**His words")]
    assert "GROUP 1 of three" in lead and "are NOT built here" in lead, "the lead does not say that groups 2 and 3 are NOT built"


# ---------------------------------------------------------------------------------------------- the code and the tree
def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def _aside(page: str) -> str:
    return page[page.index('<aside class="cside"'):page.index("</aside>")]


def test_the_entry_stated_a_constant_the_page_does_not_hold(snapshot, tmp_path):
    """The numbers the entry gives for the page are the page's: the side column and its seven sections in order, the two wide sections, the
    nine titles, the order of `SECTIONS`, the storage key, the slow-read interval, the widths and the heights the CSS holds, and the 42 reads."""
    entry, page = _entry(), _page()
    side_ids = re.findall(r'<details class="sec" id="(sec-[a-z]+)"', _aside(page))
    assert tuple(side_ids) == SIDE, f"the side column holds {side_ids}"
    assert "`sec-health`, `sec-money`, `sec-why`, `sec-learning`, `sec-market`, `sec-switches`, `sec-logs`" in entry
    wide = page[page.index('<div class="cwide" id="cwide">'):]
    # 7 Dec 2026 (the Tesla chart): `sec-chart` is the first section of the wide area; this entry names the other two, and its dated note says there are ten.
    assert tuple(i for i in re.findall(r'<details class="sec" id="(sec-[a-z]+)"', wide) if i != "sec-chart")[:2] == WIDE
    assert "`sec-trades` (\"Trades and results\") and `sec-strategies` (\"Strategies\")" in entry
    for sid, title in TITLES.items():
        assert f'<h2 class="big">{title}</h2>' in page, f"{sid} has no heading {title!r} on the page"
    match = re.search(r"const SECTIONS=\[([^\]]*)\];", page)
    assert match and [i for i in re.findall(r'"([^"]+)"', match.group(1)) if i != "sec-chart"] == list(WIDE[:1] + WIDE[1:] + ("sec-why", "sec-money", "sec-learning", "sec-health",
                                                                                                "sec-market", "sec-switches", "sec-logs"))
    assert ("`sec-trades`, `sec-strategies`, `sec-why`, `sec-money`, `sec-learning`, `sec-health`, `sec-market`, `sec-switches`, `sec-logs`"
            in entry)
    assert 'const OPEN_KEY="tbot.open";' in page and "`tbot.open`" in entry
    assert "const SLOW_EVERY_MS=60000;" in page and "(`SLOW_EVERY_MS`, 60,000)" in entry
    for css in ("grid-template-columns:minmax(0,1fr) 380px", ".cside details.sec[open]>.secbody{overflow-x:auto}", "max-width:1100px"):
        assert css in page, f"the page's CSS lacks {css!r}"
    assert "var(--sbw" not in page and "100vw" not in page[page.index("<style>"):page.index("</style>")], "the overlay's margin is back"
    assert "`minmax(0,1fr) 380px`" in entry and ".cside details.sec[open]>.secbody{overflow-x:auto}" in entry
    assert "margin-left:calc(398px - 100vw + var(--sbw,0px))" not in _paragraph("**What changes, the frame", "**What changes, step 3")
    assert "45vh" in page and "60vh" in page and "45% of the screen high (60% under 1,100 px)" in entry
    reads = set(re.findall(r'get\("(/api/[a-z_/]+)', page))
    # 5 Dec 2026 (removal, group G1): the count of reads changes from group to group (R-F (1)): the page reads 42 routes on the tree of 26 Nov and
    # fewer after the removal. So the pin is "every route the page reads is served" (here: by the app itself) and "none of the eight stopped routes is read".
    # The entry's 42 stays the record of 26 Nov.
    assert reads and "reads 42 routes at each poll where it read 50" in entry
    from fastapi.routing import APIRoute

    from tbot.config import load_config
    from tbot.ops.health import SourceRegistry
    from tbot.risk.portfolio import Portfolio
    from tbot.web.api import DashboardState, create_app

    served = {r.path for r in create_app(DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), registry=SourceRegistry(), snapshot=snapshot)).routes if isinstance(r, APIRoute)}
    for read in sorted(reads):
        assert read in served, f"the page reads {read}, which the API does not serve"
    for path in EIGHT:
        assert f"`{path}`" in entry, f"the entry does not name the stopped read {path}"
        assert not any(read.endswith(path.split("/api/", 1)[1]) for read in reads), f"the page still reads {path}"


def test_the_entry_named_a_chip_the_header_does_not_hold():
    """The chips the entry says are shown, hidden and gone are the page's: the shown ones have ids in the header, the hidden-while-normal
    ones are hidden by the script, and the gone ones are gone."""
    entry, page = _entry(), _page()
    header = page[page.index("<header"):page.index("</header>")]
    for chip in ("c-live", "c-session", "c-spot", "c-ext", "c-open", "c-pnl-day", "c-updated", "c-mode", "c-profile", "c-chain", "c-acc"):
        assert f'id="{chip}"' in header, f"{chip} is not in the header"
        assert f"`{chip}`" in entry, f"the entry does not name {chip}"
    for gone in ("c-level", "c-pnl-week", "c-pnl-all"):
        assert f'id="{gone}"' not in page, f"{gone} is still on the page"
        assert f"`{gone}`" in entry
    assert "running · paper money · trading: normal" in entry
    assert re.search(r'LEVEL_WORDS=\{L4:"trading: normal"', page)


def test_the_page_gained_a_control_a_route_or_a_listener():
    """The entry says no count of the page is higher than at the base. Compared with the base page (git); the page lock's own test is the
    authority, this one keeps the entry from saying it without the numbers."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    shown = _git(ROOT, "show", f"{BASE}:src/tbot/web/static/index.html")
    assert shown.returncode == 0, f"{BASE} is not a commit here"
    base, page = shown.stdout, _page()
    for pattern in ("<button", "<form", "<input", "addEventListener(", "fetch(", "method:", "body:", "headers:", "<a ", "href="):
        assert page.count(pattern) <= base.count(pattern), f"the count of {pattern!r} rose since {BASE}"
    for pattern in ("<button", "<form", "<input", "addEventListener(", "fetch(", "method:"):
        assert page.count(pattern) == base.count(pattern), f"the count of {pattern!r} moved since {BASE}"
    assert re.search(r"function onHashChange\(\)\{\s*applyTab\(\);\s*if\(lastD\) paint\(lastD\);\s*\}", page)
    entry = _entry()
    for needle in ("`<button` (2)", "`<form` (1)", "`<input` (1)", "`addEventListener(` (1)", "`fetch(` (2)", "`method:` (1)",
                   "`<a ` (5 to 2)", "`href=` (5 to 2)", "`body:` (1 to 0"):
        assert needle in entry, f"the entry does not give the count {needle!r}"


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of the four new test files (or of this file), none is listed
    twice, all of the new files' tests are listed, and every file in the Files line is on the tree."""
    entry = _entry()
    tail = entry[entry.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) >= 59, len(names)
    assert len(names) == len(set(names)), "a test name is listed twice"
    defined: set[str] = set()
    for rel in (*NEW_TESTS, ENTRY_TEST):
        defined |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / rel).read_text(), re.M))
    for name in names:
        assert name in defined, f"{name} is not a test of this build"
    new_only: set[str] = set()
    for rel in NEW_TESTS:
        new_only |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / rel).read_text(), re.M))
    assert new_only <= set(names), f"the entry leaves out tests of the new files: {sorted(new_only - set(names))}"
    files = entry[entry.rindex("Files:"):]
    listed = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py|src/tbot/web/static/index\.html)`", files)
    assert len(listed) >= 7, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel
    for rel in NEW_TESTS:
        assert f"`{rel}`" in files, f"the Files line does not name {rel}"


def test_the_entry_named_a_pinned_test_file_that_is_not_there():
    """Every test file the entry names in its text (the pinned tests that changed, the files of the Files line) is on the tree, and the
    paragraph of the pinned tests names no file twice."""
    entry = _entry()
    named = sorted(set(re.findall(r"`(tests/[A-Za-z0-9_/]+\.py)`", entry)))
    assert len(named) >= 40, len(named)
    from tests._model_layer_removed import exists_or_removed

    for rel in named:
        assert exists_or_removed(ROOT, rel), f"{rel} is named by the entry and is not on the tree"
    pinned = _paragraph("**Pinned tests that changed", "**Gates, said plainly.**")
    files = re.findall(r"`(tests/[A-Za-z0-9_/]+\.py)`", pinned)
    assert len(files) == len(set(files)), "a pinned test file is listed twice"
    for needle in ("No lock test and no escape test is weakened", "dated comment"):
        assert needle in pinned


def test_the_entry_claimed_a_gate_nobody_ran():
    """The adversarial review, the independent verifier and the full suite are the coordinator's. The entry says so, and says of this
    builder's runs that they are its own."""
    entry = _entry()
    # The fix round paragraph names the review's verdict (it is the review's own words, given by the coordinator); nothing else may.
    rest = entry.replace(_paragraph("**Fix round 1 (", "**Rollback.**"), "")
    assert "VERIFIED" not in rest.replace("NOT claimed", ""), "the entry claims a verdict that nobody has given"
    assert "MERGE AFTER FIXES" not in rest, "the entry claims a review verdict that nobody has given"
    fix = _paragraph("**Fix round 1 (", "**Rollback.**")
    assert "MERGE AFTER FIXES" in fix and "VERIFIED" not in fix.replace("NOT claimed", ""), "the fix round paragraph says more than the review said"
    assert "the independent verifier and the full suite are the coordinator's" in fix
    claimed = _paragraph("**Not claimed.**", "**Not locked to paper in code, said plainly.**")
    for needle in ("The independent verifier and the full suite are the coordinator's and are NOT claimed here",
                   "the full suite passes: it was not run", "the repaint times hold on the live answers"):
        assert needle in claimed, f"the not-claimed paragraph does not say {needle!r}"
    gates = _paragraph("**Gates, said plainly.**", "**Rollback.**")
    assert "That is this builder's own run, not an independent verifier's" in gates
    assert "No request was made to the live dashboard" in gates and "nothing was written under `~/.trading-bot`" in gates


def test_the_entry_called_the_page_locked_to_paper_in_code():
    """The page has no switch and no profile check; the entry says it runs on every profile."""
    paragraph = _paragraph("**Not locked to paper in code, said plainly.**", "**Pinned tests that changed")
    assert "no setting, no pin and no profile check" in paragraph and "every profile" in paragraph and "a prod profile included" in paragraph
    assert "display only; not locked to paper in code" in _entry()[:400]


def test_the_entry_left_out_a_limit_it_knew():
    """The limits the builder met are in the entry: the side section that covers the main column, the big sections that move down, the
    repaint of closed sections, the held cell, the remembered open sections, the wrapped header on a phone, the classic scrollbar, the long
    page and the ten-lot money line."""
    limits = _paragraph("**What the page does not do, said plainly.**", "**Not claimed.**")
    for needle in ("never covers the main column", "wider than the 362 px of the section", "move DOWN when a side section opens", "a closed section too", "NOT built",
                   "marked, not realised", "`localStorage` key `tbot.open`", "7 rows at 390 px", "classic scrollbar",
                   "15,000 px long", "1,074 px down", "scroll box at most 45% of the screen high", "759 px of an 844 px screen"):
        assert needle in limits, f"the limits do not say {needle!r}"


def test_the_entry_gave_a_measurement_without_its_conditions():
    """The measured paragraph says who measured, where, on what, how (GET only, load), that the live figures are the notes', and gives the
    first Sell position before and after at the three widths."""
    measured = _paragraph("**Measured, before and after", "**The page lock holds.**")
    for needle in ("by this builder", "Chromium 151.0.7922.34", "`routes_for_the_tabs()`", "GET only", "the builder made no request to the live dashboard",
                   "are the notes' and were not measured again", "1440 x 900 / 1280 x 800 / 390 x 844", "4,823", "4,952", "10,001"):
        assert needle in measured, f"the measured paragraph does not say {needle!r}"
    assert re.search(r"\b182\b[^.]*\b182\b[^.]*\b379\b", measured), "the measured paragraph does not give the three first-Sell positions after"


def test_the_older_entry_had_no_dated_note_for_layout_c():
    """The entry of dashboard steps 1 and 2 said the layout was later steps and NOT built, that `applyTab()` scrolls for a tab, that the
    counts of the page are the base's and that its tests follow tab links. Four of those no longer hold, so it carries a dated note at its
    end. The note adds no test name and no file path (the older entry's own tests read its tail for both), and claims no verdict."""
    old = _old_entry()
    assert "*Amended 26 Nov 2026 (dashboard layout C, group 1; the entry below).*" in old
    note = old[old.index("*Amended 26 Nov 2026 (dashboard layout C, group 1; the entry below).*"):]
    for needle in ("(1)", "(2)", "(3)", "(4)", "is built", "returns nothing", "no count is higher", "has no tabs",
                   "The text above stays as the record of steps 1 and 2"):
        assert needle in note, f"the dated note does not say {needle!r}"
    assert not re.findall(r"`test_[a-z0-9_]+`", note), "the note names a test: the older entry's tests read its tail for test names"
    assert not re.findall(r"`(?:tests|src|scripts)/", note), "the note names a path: the older entry's tests read its tail for paths"
    assert "VERIFIED" not in note and "Files:" not in note


def test_the_older_entry_test_pinned_its_orders_at_a_commit_that_is_there():
    """The older entry's revert orders are applied at ``bfd474b6`` since this build (group 1 rewrote the page and two of that entry's test
    files). The pin is a commit of the tree."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    older = (ROOT / "tests/test_ui_steps_1_and_2_claude_md_entry.py").read_text()
    pinned = re.search(r'LAST_EDIT_BEFORE_LAYOUT_C = "([0-9a-f]{8})"', older)
    assert pinned, "the older entry's test does not pin the commit at which its orders apply"
    assert _git(ROOT, "cat-file", "-e", f"{pinned.group(1)}^{{commit}}").returncode == 0


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(), check=False)


def _stated_order() -> list[str]:
    entry = _entry()
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    assert f"`git log -1 --format=%H -- {ENTRY_TEST}`" in paragraph, "the rollback paragraph does not say how to find the last commit that edited this test"
    whole = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert whole, "the entry states no `git revert --no-commit ...` order"
    return whole.group(1).split()


def _last_edit() -> str:
    """The pinned commit ``ORDER_AT``: this test's own last edit before the 5 Dec 2026 removal, which the entry cannot name (a commit cannot name itself)."""
    found = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", ENTRY_TEST)
    commit = found.stdout.strip()
    assert found.returncode == 0 and commit.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited this test"
    return commit


def test_the_entry_named_a_commit_that_does_not_exist():
    order = _stated_order()
    assert tuple(order) == BUILD_COMMITS, f"the entry's order {order} is not the commits of the build {BUILD_COMMITS}"
    assert len(order) == len(set(order)) >= 15
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *order):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


def test_a_commit_of_the_build_was_left_out_of_the_order():
    """The stated order is every commit between the base and the commit that last edited this test, newest first: no commit of the build is
    left out and none of another build is named. (That commit's own first parent is where the list ends, because the entry's commit is
    reverted first and cannot name itself.)"""
    order = _stated_order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    last = _last_edit()
    listed = _git(ROOT, "rev-list", "--no-merges", f"{BASE}..{last}^")
    assert listed.returncode == 0, f"git rev-list failed: {listed.stderr.strip()[:200]}"
    full = [sha[:8] for sha in listed.stdout.split()]
    assert order == full, f"the stated order {order} is not the commits of the build {full}"


def _clone_at_the_last_edit(tmp_path):
    entry_commit = _last_edit()
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
    return clone, entry_commit


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the
    module docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards,
    with nothing left behind. A sha that is not a commit FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    order = _stated_order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *order):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    clone, entry_commit = _clone_at_the_last_edit(tmp_path)
    done = _git(clone, "revert", "--no-commit", entry_commit, *order)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(order)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
    for rel in (*NEW_TESTS, ENTRY_TEST):
        assert not (clone / rel).exists(), f"{rel} is still there after the revert order"
    old_page = (clone / "src/tbot/web/static/index.html").read_text(encoding="utf-8")
    assert '<a class="tab" data-tab="shadow" href="#shadow">' in old_page and 'class="cside"' not in old_page, (
        "the page after the order is not the tabbed page")
    claude = (clone / "CLAUDE.md").read_text()
    assert LEAD not in claude and "*Amended 26 Nov 2026 (dashboard layout C, group 1; the entry below).*" not in claude


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order test must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert. Since the 5 Dec 2026
    removal (plan X13) the anchor is the pinned commit ``ORDER_AT``, which edited this file, not whatever commit edits it last."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    clone = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_clone_at_the_last_edit")
    calls = [[a.value if isinstance(a, ast.Constant) else None for a in c.args[1:]]
             for c in ast.walk(clone) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_git"]
    assert ["checkout", "--detach", "-q", None] in calls, "the order is not applied at a commit"
    assert not [c for c in calls if "HEAD" in c], "the order was tried at HEAD"
    last = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_last_edit")
    constants = [a.value for c in ast.walk(last) if isinstance(c, ast.Call) for a in c.args if isinstance(a, ast.Constant)]
    assert "log" in constants and "-1" in constants and "HEAD" not in constants
    assert any(isinstance(n, ast.Name) and n.id == "ORDER_AT" for n in ast.walk(last)), "the anchor is not the pinned commit"
    assert re.fullmatch(r"[0-9a-f]{8}", ORDER_AT), "the anchor is not a pinned short sha"


# ---------------------------------------------------------------------------------------------- fix round 1 (the review of 26 Nov 2026)
def _fix_round() -> str:
    return _paragraph("**Fix round 1 (", "**Rollback.**")


def test_the_entry_had_no_fix_round_paragraph_for_the_layout_c_review():
    """The review's findings and what was done: B1, S1 to S6 and the notes, the tests first, the mutants, what was run, and what is not
    claimed. It says that the independent verifier and the full suite are the coordinator's."""
    fix = _fix_round()
    assert fix.startswith("**Fix round 1 (26 Nov 2026, after the adversarial review).**")
    for needle in ("B1", "S1", "S2", "S3", "S4", "S5", "S6", "N1", "N6", "N7", "never draws over the main column", "`d5799671`",
                   "`document.elementFromPoint`", "committed first", "Not claimed for the fix round", "has not been reviewed again",
                   "Mutants, put back one at a time", "What this builder ran", "@@" ):
        if needle == "@@":
            assert "@@" not in fix, "a placeholder was left in the fix round paragraph"
        else:
            assert needle in fix, f"the fix round paragraph does not say {needle!r}"


def test_the_entry_kept_saying_a_side_section_covers_the_main_column():
    """B1 of the review: the first build lifted an opened side section over the main column. The entry says it does not, in the frame
    paragraph and in the first limit, and the old words are not in it."""
    entry = _entry()
    for old in ("widens to the left, over the main column", "An opened side section covers the main column beside it", "position:relative; z-index:6",
                "is 15 px narrower than the viewport"):
        assert old not in entry, f"the entry still says {old!r}"
    assert "An opened side section stays in its column and grows down" in entry
    assert "An opened side section never covers the main column" in _paragraph("**What the page does not do, said plainly.**", "**Not claimed.**")


def test_the_paper_loss_entry_had_no_note_for_the_hidden_profile_chip():
    """S6 (c): the PAPER-LOSS-HALTS-OFF entry names a limits chip that is hidden on a paper profile since step 7. It has a dated note."""
    at = CLAUDE.index("- **No loss-triggered halt on paper, and R7 off for `long_term` buys (PAPER-LOSS-HALTS-OFF")
    end = CLAUDE.index("\n- **", at + 10)
    block = _flat(CLAUDE[at:end])
    note = "*Amended 26 Nov 2026 (dashboard layout C, group 1, fix round 1; the entry \"One page in two columns\" in section 7).*"
    assert note in block, "the PAPER-LOSS-HALTS-OFF entry has no dated note for the profile chip"
    assert "profile chip (`c-profile`" in block and "loss halts off on paper" in block[block.index(note):]


def test_the_fix_round_named_a_commit_that_does_not_exist():
    """Every commit the fix round paragraph names is a commit of the tree."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    shas = re.findall(r"`([0-9a-f]{8})`", _fix_round())
    assert shas, "the fix round paragraph names no commit"
    for sha in shas:
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
