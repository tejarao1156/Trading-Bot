"""The CLAUDE.md entries written for the night build of 20-21 Nov 2026, held to his words and to the code.

Five groups built that night (G1 page, G2 money, G3 review, G4 learn, G5 data). Each change that
ships has a dated entry, or a dated amendment to an older entry; the older text stays as the record,
as the file does everywhere. Seven corrections of the gap hunt (RULES-5, RULES-6, RULES-11,
RULES-12, RULES-7 and the 126 s sentence of the chain entry) are tested here too.

These tests read text. They keep an edit from turning a quotation into a paraphrase, and they tie
every claim about a file, a test, a constant, a pin or a rollback to the tree. Three kinds of check
need more than the text:

* The operator's words are compared with the session transcript (the JSONL of this session). The
  check finds each quotation in a message of his and compares the Eastern time. It is skipped when
  the transcript is not on this machine. Set TBOT_TRANSCRIPT to another path to use another copy.
* A claim about the code of group G1 (page) or G2 (money) waits for that group: the test is skipped
  and its reason names the group. At the join head run this file with ``-rs`` and expect no skip.
* ``test_every_group_the_night_entries_describe_is_on_this_tree`` is RED on any tree where a group
  is not joined. It is the signal that the join is incomplete.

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
from zoneinfo import ZoneInfo

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(lead: str, *, section_end: str) -> str:
    """From ``lead`` to the next top-level bullet (or the section's end), flattened."""
    begin = CLAUDE.index(lead)
    after = CLAUDE.find("\n- **", begin + 1)
    end = CLAUDE.index(section_end, begin)
    return _flat(CLAUDE[begin:min(x for x in (after, end) if x != -1)])


def _para(lead: str) -> str:
    """From ``lead`` to the end of its paragraph (a blank line or the next top-level bullet)."""
    begin = CLAUDE.index(lead)
    stops = [x for x in (CLAUDE.find("\n\n", begin), CLAUDE.find("\n- **", begin + 1)) if x != -1]
    return _flat(CLAUDE[begin:min(stops)])


def _source(path: str) -> str:
    return (ROOT / path).read_text()


# A group's code is on this tree when its marker is. Before the join the tests that tie a claim to
# that code are skipped, with the group named; the join head must run them all.
def _joined(path: str, marker: str) -> bool:
    try:
        return marker in (ROOT / path).read_text()
    except FileNotFoundError:
        return False


JOINED = {
    "G1": _joined("src/tbot/web/static/index.html", "sellReplyBySymbol"),
    "G2": (ROOT / "src/tbot/risk/long_term_take_profit.py").exists(),
    "G3": _joined("src/tbot/learning/shadow.py", "EXIT_EARLY_GRACE_S"),
    "G4": _joined("src/tbot/learning/tier_promotion.py", "ENTRY_MATCH_TOLERANCE_S"),
    "G5": _joined("src/tbot/storage/postgres.py", "_LINK_SQLSTATES"),
}


def needs(group: str):
    return pytest.mark.skipif(not JOINED[group],
                              reason=f"{group} is not joined on this tree: run this at the join head")


# ---------------------------------------------------------------------------------------------
# The operator's words. Every quotation is a whole message of his, or a stretch of one, with the
# Eastern time of the message. The text is what the transcript holds, typos included. QUOTES maps a
# name to (the words, the Eastern time "YYYY-MM-DD HH:MM:SS"). The entries below hold the words
# character for character. The transcript check proves the words and the time.
# ---------------------------------------------------------------------------------------------
QUOTES: dict[str, tuple[str, str]] = {}


def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(
        ".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _message_text(record: dict) -> str | None:
    """The text of one of his typed messages, or None for any other record."""
    kind = record.get("type")
    if kind == "queue-operation":
        content = record.get("content")
        return content if record.get("operation") == "enqueue" and isinstance(content, str) else None
    if kind != "user":
        return None
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(x, dict) and x.get("type") == "text" for x in content):
        return "\n".join(x.get("text", "") for x in content)
    return None


def _found_in_transcript(mm: mmap.mmap, words: str, stamp: str) -> bool:
    """True when a message of his holds ``words`` and was sent at ``stamp`` (Eastern)."""
    needle = json.dumps(words, ensure_ascii=False)[1:-1].encode()
    seen_lines: set[int] = set()
    at = mm.find(needle)
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen_lines:
            seen_lines.add(start)
            head = mm[start:start + 3000]
            if b'"type":"user"' in head or b'"type":"queue-operation"' in head:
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


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation the night entries rely on is in a message of his, at the time given. A
    paraphrase inside quote marks reached this file as his words more than once (RULES-6)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for name, (words, stamp) in QUOTES.items():
            if not _found_in_transcript(mm, words, stamp):
                wrong.append(name)
    assert not wrong, f"not in the transcript at the stated Eastern time: {wrong}"


# ---------------------------------------------------------------------------------------------
# RULES-5: a cited file that is not on the tree.
# ---------------------------------------------------------------------------------------------
# Files the entries of the night name that a group adds. They are on the tree once the group joins.
NEW_IN_G1: set[str] = set()
NEW_IN_G2: set[str] = {"src/tbot/risk/long_term_take_profit.py"}


def _named(pattern: str) -> set[str]:
    return set(re.findall(pattern, CLAUDE))


def test_the_file_named_a_source_file_that_does_not_exist():
    """Six sources moved into `paper_trading` and `shadow_learning` and the Files lines still gave
    the old path (RULES-5). Every `src/` file CLAUDE.md names exists, except one a group adds."""
    named = _named(r"`(src/[A-Za-z0-9_./-]+\.(?:py|sql|html|json))`")
    assert len(named) >= 50, len(named)
    pending = (NEW_IN_G1 if not JOINED["G1"] else set()) | (NEW_IN_G2 if not JOINED["G2"] else set())
    missing = sorted(p for p in named if not (ROOT / p).exists() and p not in pending)
    assert not missing, f"CLAUDE.md names source files that are not on the tree: {missing}"


def test_the_moved_sources_were_still_named_at_their_old_place():
    """The six files RULES-5 found, each now named at its real path and not at the old one."""
    for old, new in (
            ("src/tbot/compute/long_term.py", "src/tbot/paper_trading/compute/long_term.py"),
            ("src/tbot/learning/long_term_giveback_shadow.py",
             "src/tbot/paper_trading/learning/long_term_giveback_shadow.py"),
            ("src/tbot/learning/long_term_trend_shadow.py",
             "src/tbot/paper_trading/learning/long_term_trend_shadow.py"),
            ("src/tbot/learning/shadow_auto_promotion.py",
             "src/tbot/shadow_learning/learning/shadow_auto_promotion.py"),
            ("src/tbot/learning/drive_earn_back.py",
             "src/tbot/shadow_learning/learning/drive_earn_back.py"),
            ("src/tbot/learning/model_proposed_books.py",
             "src/tbot/shadow_learning/learning/model_proposed_books.py")):
        assert f"`{old}`" not in CLAUDE, f"CLAUDE.md still names {old}"
        assert f"`{new}`" in CLAUDE, f"CLAUDE.md does not name {new}"
        assert (ROOT / new).exists(), new


def test_the_citation_note_was_not_written():
    """Two facts a reader of an older entry needs: files under `docs/audit/` are local only, and an
    older dotted module name names the module's old place."""
    note = _para("**Two notes on citations (21 Nov 2026).**")
    for words in ("Files under `docs/audit/` are local only", "`.gitignore` excludes that folder",
                  "`src/tbot/paper_trading/` and `src/tbot/shadow_learning/`",
                  "`tbot.compute.long_term`", "`tbot.risk.long_term_exits`",
                  "names the module by its old place",
                  "`tests/test_night_21_nov_claude_md_entries.py` fails if a cited `src/` file is missing"):
        assert words in note, words


def test_a_path_the_citation_note_names_does_not_exist():
    assert (ROOT / "tests/test_night_21_nov_claude_md_entries.py").exists()
    assert (ROOT / "src/tbot/paper_trading/risk/long_term_exits.py").exists()
    assert (ROOT / ".gitignore").read_text().count("docs/audit/") >= 1


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _commit_exists(sha: str) -> bool | None:
    """True or False when git can say, None when this is not a git checkout that holds the object."""
    if _git("rev-parse", "--git-dir") is None:
        return None
    kind = _git("cat-file", "-t", sha)
    return kind == "commit" if kind is not None else None
