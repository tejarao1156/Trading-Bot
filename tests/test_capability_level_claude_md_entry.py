"""The CAPABILITY-LEVEL-SRC entry of CLAUDE.md (25 Nov 2026), held to the code, the repository and the transcript.

The entry says what F1 and F3 change, what F2 is NOT, what the operator said, and which commits take the build out.
Each claim that can go stale is checked here, so the entry fails the build instead of lying quietly. They read text,
so each says what it protects. Each test is named after the mistake it prevents.

**Join-safe by construction.** The entry is cut at the first top-level bullet that follows it (or at "## 7. Interface"),
never at the heading alone, so an entry another branch files after this one is not read as part of it; and the
pointer on the market-lane entry is cut at its own paragraph break. `test_a_neighbouring_entry_was_read_as_part_of_this_one`
plants such neighbours and requires the same text. The rollback order is APPLIED in a throwaway shared clone checked out
at the newest commit of this build that edited this test, never at HEAD: a commit that another branch adds later edits
other files, and a revert of this build at that head is not a revert to the base any more.
"""
from __future__ import annotations

import datetime as dt
import json
import mmap
import os
import pathlib
import re
import shlex
import subprocess
from zoneinfo import ZoneInfo

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
LEAD = "- **A news feed that nobody could read was one cause of the capability level reading L3 for 46 days"
POINTER = "*Amended 25 Nov 2026 (CAPABILITY-LEVEL-SRC;"
MARKET_LANE = "- **A record-only market lane: SPY and QQQ one-minute bars"
BASE = "20529576"
F3, F1 = "0bddb8bd", "34e3f403"

# His words, as he typed them, with the Eastern time the transcript gives each. The three of 25 Nov were sent while a
# turn ran, are `queued_command` attachments in the transcript, and were delivered together at 01:48:00 ET (that is the
# delivery time, not the typing time). The other two are fragments of longer messages.
WORDS = (
    ("2026-11-25 01:43:41", "once all done merge and validate eedn to end befor emarket opens andv once market opens validate "
                            "end to end all featuresa re working or not. if not fix merge and safe restart"),
    ("2026-11-25 01:44:33", "i am sleeping need any from me?"),
    ("2026-11-25 01:47:18", "i am sleeping auto intelligently approve items and complete by tmw mng"),
    ("2026-11-24 16:13:18", "Fixes that need to be done"),
    ("2026-11-12 21:21:01", "Not level, it's layer 3 is working good, right?"),
)
# The seven messages of Thu 12 Nov 2026 (Eastern) in which he says "level 2" or "level 3", each with a fragment of it.
LEVEL_MESSAGES = (
    ("2026-11-12 20:18:52", "level 2 and level 3 how are they used"),
    ("2026-11-12 20:19:48", "level 1 uses these level 2 and level 3 traits"),
    ("2026-11-12 20:22:09", "they're not linked to layer 2 and level 3"),
    ("2026-11-12 20:42:15", "I mean layer 1 strategies"),
    ("2026-11-12 21:21:01", "Not level, it's layer 3 is working good, right?"),
    ("2026-11-12 21:26:26", "strategy data standardization 2026-11 level.md file"),
    ("2026-11-12 22:16:21", "the layer one from that we are removing strategy space"),
)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _bounds(claude: str, lead: str = LEAD) -> tuple[int, int]:
    """The entry runs from its lead to the first top-level bullet after it, or to the next section heading."""
    begin = claude.index(lead)
    after = claude.find("\n- **", begin + 1)
    end = claude.index("\n## 7. Interface", begin)
    return begin, min(x for x in (after, end) if x != -1)


def _raw(claude: str = CLAUDE) -> str:
    begin, end = _bounds(claude)
    return claude[begin:end]


def _entry(claude: str = CLAUDE) -> str:
    return _flat(_raw(claude))


def _pointer(claude: str = CLAUDE) -> str:
    """The dated pointer is one paragraph: it ends at the first blank line after it."""
    start = claude.index(POINTER)
    return _flat(claude[start:claude.index("\n\n", start)])


def _rollback(claude: str = CLAUDE) -> str:
    raw = _raw(claude)
    return _flat(raw[raw.index("**Rollback.**"):raw.index("**Deployment.**")])


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """The brief puts it in section 6 (the ladder), before the interface."""
    assert CLAUDE.index("## 6. Failure and resilience") < CLAUDE.index(LEAD) < CLAUDE.index("## 7. Interface")


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The first build cut the entry at "## 7. Interface", so any entry filed after it (another night-build branch merged
    into the join) was read as part of this one: `rindex("Files:")` found the neighbour's, and the count of backticked test
    names read the neighbour's names. The trial merge of 25 Nov 2026 failed exactly there. Plant a neighbour after the entry
    and a second pointer paragraph after the pointer, and require the same text."""
    _begin, end = _bounds(CLAUDE)
    neighbour = ("\n\n- **ZZPLANTED-NEIGHBOUR (join test).** Not this entry.\n\n"
                 "  Files: `src/tbot/zz_not_this.py`. Tests: `tests/test_zz_not_this.py`. Tests named after the mistake: "
                 "`test_zz_not_this_one`, `test_zz_nor_this_one`.\n")
    planted = CLAUDE[:end] + neighbour + CLAUDE[end:]
    assert _entry(planted) == _entry(CLAUDE)
    assert "ZZPLANTED" not in _entry(planted) and "zz_not_this" not in _entry(planted)
    assert _rollback(planted) == _rollback(CLAUDE)

    after_pointer = CLAUDE.index("\n\n", CLAUDE.index(POINTER))
    second = "\n\n  *Amended 25 Nov 2026 (ANOTHER BRANCH; ZZPLANTED).* Not this pointer.\n"
    two = CLAUDE[:after_pointer] + second + CLAUDE[after_pointer:]
    assert _pointer(two) == _pointer(CLAUDE)
    assert "ZZPLANTED" not in _pointer(two)


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of this change, and every file in its
    Files line is on the tree."""
    entry = _entry()
    tail = entry[entry.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) >= 20, names
    assert len(names) == len(set(names)), "a test name is listed twice"
    bodies = " ".join((ROOT / "tests" / n).read_text() for n in (
        "test_a_dead_news_feed_capped_every_strategy_at_l3_for_seven_weeks.py",
        "test_a_signal_reading_never_said_the_level_it_was_made_at.py",
        "test_capability_level_claude_md_entry.py"))
    for name in names:
        assert f"def {name}(" in bodies, f"{name} is not a test of this change"
    files = entry[entry.rindex("Files:"):]
    listed = re.findall(r"`((?:tests|src)/[A-Za-z0-9_/]+\.py)`", files)
    assert len(listed) == 5, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel


# ---------------------------------------------------------------------------------------------- F2 is not built
def test_the_entry_said_f2_was_not_built_after_f2_was_built():
    """F2 needs his word. The entry says it is not built; if its key or its field appears in the code, the entry's
    "Not built" paragraph is stale and must be rewritten with the new facts."""
    entry = _entry()
    assert "**F2 of the same research brief is NOT built**" in entry
    assert "F2 of the brief is not built" in entry
    for rel in ("src/tbot/config.py", "src/tbot/ops/health.py", "src/tbot/app.py",
                "src/tbot/storage/config_table.py", "src/tbot/web/api.py"):
        text = (ROOT / rel).read_text()
        for name in ("capability_ignores_idle_news_feeds", "counts_toward_level", "not_counted_because"):
            assert name not in text, f"{rel} names {name}: F2 was built, so the entry is stale"


def test_the_entry_claimed_a_lock_to_paper_the_code_does_not_have():
    """The entry says plainly the change is not locked to paper in code, and that no key was added. Hold it to the
    code: no pin, no setting and no profile test names the spec or the recorder."""
    entry = _entry()
    assert "**Not locked to paper in code, said plainly.**" in entry
    assert "no `DEFAULTS` key was added" in entry
    config = (ROOT / "src/tbot/config.py").read_text()
    assert "globe_newswire" not in config and "_level_label" not in config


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
    """The text of a message of his, or None for any other record. He sends one typed between turns (a `user` record)
    or while a turn runs (a `queue-operation` `enqueue`, and an `attachment` of type `queued_command`)."""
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
    """True when a message of his holds ``words`` and its Eastern time is ``stamp``."""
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
                        return True
        at = mm.find(needle, end)
    return False


def test_the_entry_said_the_operator_spoke_about_the_ladder():
    """No message of his names the capability level, F1 or F3. The entry quotes the three messages of 25 Nov 2026 that the
    night's authority rests on, as he typed them and at the time he typed them, says the reading that holds (the coordinator
    reads them as his delegation of the night's list, superseding his rule of 22 Nov 2026, 23:40:52 ET, for this night only),
    and says that his messages say nothing about the ladder. The first build said "None." and called the delegation "the
    coordinator's statement, not a message of his", which contradicted the night runbook
    (`docs/PLAN-2026-11-24-NIGHT-BUILD.md`, section 7)."""
    entry = _entry()
    words = entry[entry.index("**The operator's words"):entry.index("**What was wrong.**")]
    assert "**The operator's words (Eastern time, copied from the session transcript on 25 Nov 2026).**" in words
    for stamp, text in WORDS[:3]:
        assert f'{stamp[11:]} ET: "{text}"' in words, f"his words of {stamp[11:]} ET are not in the entry as he typed them"
    assert "**The operator's words.** None." not in entry
    assert "the coordinator's statement, not a message of his" not in entry
    assert "His rule of 22 Nov 2026 still applies" not in entry
    for needle in ("delivered together at 01:48:00 ET", "The coordinator reads", "his delegation of the night's list",
                   "supersedes, for this night only, his rule of 22 Nov 2026, 23:40:52 ET",
                   "That is the coordinator's reading", "His messages say nothing about the ladder"):
        assert needle in words, f"the words paragraph does not say {needle!r}"


def test_the_entry_left_out_the_register_that_asked_for_f2():
    """The entry called the question "the bot's own finding" and left out the register he put into
    `docs/research/strategies-full-report-2026-11-24.md` under the line "fixes that needed to be done:", whose rows C10 and
    D6 are #46 and #52. D6's resolution, "Drop non-deciding feeds from the ladder on paper", is F2, which is NOT built.
    (The register is a file of his working folder that is not on this branch; its rows are quoted as the register's words,
    and his own message about it, at 16:13:18 ET on 24 Nov 2026, is checked against the transcript below.)"""
    entry = _entry()
    words = entry[entry.index("**The operator's words"):entry.index("**What was wrong.**")]
    for needle in ('16:13:18 ET: "Fixes that need to be done"', "fixes that needed to be done:", "C10", "D6",
                   "Capability L3 halves size, but long_term buys 1 contract so the ladder cannot reduce it; L2 stops it outright",
                   "Capability stuck at L3 since 5 Oct because of news/NHTSA feeds that choose nothing on paper",
                   '"Drop non-deciding feeds from the ladder on paper"', "D6's resolution is F2, which is NOT built",
                   "does not claim that he asked for F1 or F3 by name"):
        assert needle in words, f"the words paragraph does not say {needle!r}"
    assert "the bot's own finding" not in entry


def test_the_entry_gave_a_date_in_utc_for_messages_he_typed_in_the_evening():
    """The seven messages in which he says "level 2" and "level 3" are Thu 12 Nov 2026 in Eastern time (20:18:52 to
    22:16:21 ET); the first build dated them 13 Nov, which is the UTC date (CLAUDE.md section 1: the market's date is
    Eastern, never UTC). They are about the layers of the architecture, and at 21:21:01 ET he says so himself."""
    entry = _entry()
    words = entry[entry.index("**The operator's words"):entry.index("**What was wrong.**")]
    assert "13 Nov 2026" not in words
    assert "Thu 12 Nov 2026" in words
    for stamp, _fragment in LEVEL_MESSAGES:
        assert f"{stamp[11:]} ET" in words, f"the entry does not list the time {stamp[11:]} ET"
    assert '21:21:01 ET he says "Not level, it\'s layer 3 is working good, right?"' in words


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation of his in the entry is in a message of his, at the time the entry gives (Eastern); so are the seven
    messages of 12 Nov by a fragment each. A paraphrase inside quote marks reached this file as his words more than once
    (RULES-6). Skipped where the session transcript is not on the machine (set TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    missing = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in (*WORDS, *LEVEL_MESSAGES):
            if not _found_in_transcript(mm, words, stamp):
                missing.append((stamp, words[:60]))
    assert not missing, f"a message of his is not in the transcript at the time the entry gives: {missing}"


# ---------------------------------------------------------------------------------------------- facts tied to the code
def test_the_entry_left_out_a_reader_that_still_sees_the_old_dead_event():
    """`scripts/rehearse_open.py` (`RecordedRegistry._status_at`) takes each source's status from the last recorded
    `source_health_event`. `record_source_health` never writes UNKNOWN, so the 9 Oct `dead` event for `globe_newswire`
    stays last, and a rehearsal of any session after the go-live reads it DEAD and L3 where the live ladder reads L4.
    "Nothing in `src` reads `source_health`" is true of `src` and not of this script."""
    script = (ROOT / "scripts/rehearse_open.py").read_text()
    assert "class RecordedRegistry(SourceRegistry)" in script and "def _status_at" in script
    assert "from source_health_event" in script
    from tbot.ops.health import Status
    from tbot.storage.health_log import RECORDED_STATUSES

    assert Status.UNKNOWN not in RECORDED_STATUSES
    entry = _entry()
    for needle in ("`scripts/rehearse_open.py`", "`RecordedRegistry._status_at`", "last `source_health_event`",
                   "a rehearsal of any session after the go-live reads `globe_newswire` DEAD and the level L3",
                   "where the live ladder reads L4"):
        assert needle in entry, f"the entry does not say {needle!r}"


def test_a_model_egress_list_kept_a_feed_whose_terms_are_unread():
    """`FAIL_CLOSED_SOURCES` in `src/tbot/llm/jev_inputs.py` (sidecar-loaded, NOT edited by this build) lists the sources
    whose headlines may go to a third-party model, and it still lists `globe_newswire`, while the note now says its terms
    are unread. Inert (the feed is disabled and no new item arrives); to be changed if the feed is ever re-enabled. If a
    later change edits the list, this entry's sentence is stale."""
    # D12 (25 Nov 2026): `src/tbot/llm/jev_inputs.py` was removed with the model layer, so the list is gone and the
    # sentence is history; the entry carries a dated note that says so.
    from tests._model_layer_removed import removed_path

    assert removed_path("src/tbot/llm/jev_inputs.py")
    assert not (ROOT / "src/tbot/llm/jev_inputs.py").exists()
    entry = _entry()
    for needle in ("`FAIL_CLOSED_SOURCES`", "`src/tbot/llm/jev_inputs.py`", "still lists `globe_newswire`",
                   "inert", "change that list in the same commit"):
        assert needle in entry, f"the entry does not say {needle!r}"


def test_the_entry_left_out_a_reader_of_the_level():
    """`Application._record_news` passes the cycle's ceiling to `news_store.record_cycle`, which stores
    `news_cluster.confidence` capped by it. At L4 a cluster whose raw confidence is above 0.75 is stored uncapped. None
    exists in the L3 era (since 9 Oct: 15,841 clusters, maximum raw R x C x D 0.5822, maximum stored 0.4761, read only on
    25 Nov 2026), so no stored value changes yet; the entry's reader list names it."""
    src = (ROOT / "src/tbot/app.py").read_text()
    body = src[src.index("def _record_news"):]
    body = body[:body.index("    def _record_shadow_loop")]
    assert "confidence_ceiling" in body and "news_store.record_cycle(" in body and "ceiling=ceiling" in body
    entry = _entry()
    for needle in ("`Application._record_news`", "`news_cluster.confidence`", "stored uncapped",
                   "15,841 clusters", "0.5822", "0.4761"):
        assert needle in entry, f"the entry does not say {needle!r}"


def test_the_note_overstated_what_the_entry_says_about_section_8():
    """The first build said, in the note and in the entry, that section 8 says a source whose terms cannot be read is
    shipped off. Section 8 says sources that prohibit automated access are disabled by default with the reason stated in
    code. The unread-terms standard is the first-party block of `sources.py` and the `ir_tesla` and StockTwits precedents."""
    entry = _entry()
    assert "section 8 says a source whose terms cannot be read is shipped off" not in entry
    assert "does not say that for an unread policy" in entry
    assert "necessary cause, not a sufficient one" in entry


# ---------------------------------------------------------------------------------------------- the pointer
def test_the_market_lane_sentence_was_left_overstating_what_l3_does():
    """The F16 entry said a dead record-only lane "would have shrunk real trades". L3 shrinks no order. The brief asked for
    a dated pointer, once, and the entry carries it: inside the market-lane entry (before the next top-level bullet), as one
    paragraph, with the old sentence left as the record."""
    assert "so a dead record-only lane would have shrunk real trades" in CLAUDE
    pointer = _pointer()
    assert "overstates what L3 does" in pointer and "L3 shrinks no order today" in pointer
    assert "The text above stays as the record of 24 Nov." in pointer
    assert LEAD[len("- **"):] in pointer, "the pointer does not name this entry by its title"
    lane = CLAUDE.index(MARKET_LANE)
    lane_end = CLAUDE.find("\n- **", lane + 1)
    assert lane < CLAUDE.index(POINTER) < lane_end, "the pointer is not inside the market-lane entry"


# ---------------------------------------------------------------------------------------------- the rollback
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def _has_git() -> bool:
    return (ROOT / ".git").exists()


def test_the_entry_named_a_commit_that_does_not_exist():
    """The rollback sentence names F3 and F1 by commit, newest first. They must stand INSIDE that sentence (the first test
    looked for them anywhere in the entry), in that order, and be commits of this repository. A squash or a rebase makes
    these hashes vanish; then the order must be written again and tried again. Skipped only where there is no `.git`; where
    there is one, a missing commit FAILS."""
    paragraph = _rollback()
    assert F3 in paragraph and F1 in paragraph, "the rollback sentence does not name F3 and F1"
    assert paragraph.index(F3) < paragraph.index(F1), "newest first: F3 was built after F1"
    if not _has_git():
        pytest.skip("no .git here: the rollback order is checked at a checkout")
    for sha in (BASE, F3, F1):
        found = _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}")
        assert found.returncode == 0, f"the entry names {sha} and this repository has no such commit: {found.stderr.strip()}"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order the Rollback paragraph states is APPLIED, in a throwaway `git clone --shared` checked out at the newest
    commit of this build that edited this test (never at HEAD), and the whole tree equals the base afterwards.

    The paragraph gives the command that lists this build's commits that edit the entry's test, newest first
    (`git log --format=%h --fixed-strings --grep=CAPABILITY-LEVEL-SRC -- <this test>`, so a join fix that another person
    makes to this file is not part of the build), and then names F3 and F1. The test runs that command, appends the named
    hashes, and reverts them all with no commit. A missing commit FAILS when there is a `.git`; the test skips only without
    one."""
    paragraph = _rollback()
    stated_log = re.search(r"`(git log [^`]*)`", paragraph)
    assert stated_log, "the rollback sentence states no `git log ...` command that lists this build's commits"
    tail = re.search(r"then `((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert tail, "the rollback sentence states no `then <hashes>` tail"
    named = tail.group(1).split()
    assert named == [F3, F1], named
    if not _has_git():
        pytest.skip("no .git here: the rollback order is applied at a checkout")
    listed = subprocess.run(shlex.split(stated_log.group(1)), cwd=ROOT, capture_output=True, text=True, env=_clean_env())
    assert listed.returncode == 0, f"the stated `git log` failed: {listed.stderr.strip()}"
    edits = listed.stdout.split()
    assert edits, "no commit of this build has edited the entry's test yet: commit it first"
    for sha in (BASE, *edits, *named):
        found = _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}")
        assert found.returncode == 0, f"{sha} is not a commit in this repository (a rebased or squashed history?)"
    last = _git(ROOT, "rev-parse", f"{edits[0]}^{{commit}}").stdout.strip()
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", last).returncode == 0, f"could not check out {last} in the clone"
    order = [*edits, *named]
    done = _git(clone, "revert", "--no-commit", *order)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(order)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
