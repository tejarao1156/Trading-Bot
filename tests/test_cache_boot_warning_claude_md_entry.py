"""The CLAUDE.md entry of CACHE-BOOT-WARNING (25 Nov 2026), held to the code and to the repository.

The entry says what the operator said (and that no words of his name this feature), what the watch writes and when, which readers
stay silent by design, what is not built, and how to put it back. These tests read text, so each says what it protects: every number
the entry states is the constant in the code, every test it names exists, the words it quotes are the ones the transcript holds, and
the revert order it states is APPLIED in a throwaway shared clone of this repository (skipped when git cannot do it).
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess

import pytest

from tbot.config import DEFAULTS
from tbot.storage import config_table as ct

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()


def _flat(text: str) -> str:
    return " ".join(text.split())


START = "- **A settings load that came from the local copy is named, with the copy's age;"


def _entry_text() -> str:
    """From this entry's heading to the first top-level bullet or heading after it. Not to a fixed next heading: at a join other items'
    entries land beside this one, and their text is not this entry's."""
    begin = CLAUDE.index(START)
    stops = [i for i in (CLAUDE.find("\n- **", begin + 1), CLAUDE.find("\n## ", begin + 1)) if i != -1]
    return _flat(CLAUDE[begin:min(stops) if stops else len(CLAUDE)])


ENTRY = _entry_text()
THIS_TEST = "tests/test_cache_boot_warning_claude_md_entry.py"
ORDER_AT = "78eb0af8"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
# The names this item added to src: after its revert order none of them may be left anywhere under src.
MY_NAMES = ("_SourceWatch", "WARN_ON_CACHE_SPELL", "settings_status_reader", "_publish_settings_status", "_settings_source_status",
            "_settings_copy_clause", "settingsCell", "settings_status", "SPELL_WARN_AFTER_S")
MY_SRC_FILES = ("src/tbot/storage/config_table.py", "src/tbot/app.py", "src/tbot/web/api.py", "src/tbot/web/static/index.html")
BASE = "20529576"
TEST_FILES = ("tests/test_a_boot_on_the_settings_cache_looked_like_a_normal_boot.py",
              "tests/test_the_page_said_nothing_about_the_settings_source.py",
              "tests/_settings_source_support.py",
              "tests/test_cache_boot_warning_claude_md_entry.py")


def test_the_operators_words_were_paraphrased_inside_quote_marks():
    """He gave no words about this feature, and the entry says so. The sentences it does quote are the ones copied from the session transcript
    (22:17:29 ET on 24 Nov 2026, and the delegation typed at 01:47:18 ET on 25 Nov, a message he sent while a turn ran), and the rule of 22 Nov
    is quoted as CLAUDE.md quotes it elsewhere. The approval is a delegation recorded in section 5b of the night plan, row 15 (review N8: the
    first form of the entry pointed at row Q9, which is the build step, in the other plan file)."""
    assert "No words of his name this feature" in ENTRY
    assert "22:17:29 ET" in ENTRY
    assert '"add all these caps into that"' in ENTRY
    assert ('"If you\'re picking something, we have to make sure you\'re 100% sure on what you\'re trying to fix, and you have to find '
            'all the gaps before you start fixing it."') in ENTRY
    rule = '"dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go ahead"'
    assert rule in ENTRY and "23:40:52 ET" in ENTRY
    assert _flat(CLAUDE).count(rule) >= 2, "the rule of 22 Nov is quoted in the entry as it is quoted in the DR-LEARN entry"
    assert "Readings" in ENTRY
    assert '"i am sleeping auto intelligently approve items and complete by tmw mng"' in ENTRY and "01:47:18 ET" in ENTRY
    assert "section 5b" in ENTRY and "row 15 of that section" in ENTRY and "approve if VERIFIED with extra care (boot path)" in ENTRY
    assert "Q9 of `docs/PLAN-2026-11-24-NIGHT-BUILD-DONE.md`" in ENTRY and "the night's row Q9" not in ENTRY
    assert "That is a delegation, not his word on this feature" in ENTRY
    assert "Q4" in ENTRY and "is NOT built" in ENTRY and "Not built, on purpose" in ENTRY


def test_the_numbers_in_the_entry_were_not_the_constants():
    assert ct.SPELL_WARN_AFTER_S == 300.0 and "`SPELL_WARN_AFTER_S` (300 s" in ENTRY
    assert ct.SPELL_REWARN_EVERY_S == 3600.0 and "`SPELL_REWARN_EVERY_S`, 3,600 s" in ENTRY
    assert ct.NAMED_ROWS_MAX == 10 and "`NAMED_ROWS_MAX` (10)" in ENTRY
    assert ct.NAMED_TEXT_CHARS == 40 and "`NAMED_TEXT_CHARS` (40)" in ENTRY
    assert ct.WARN_ON_CACHE_SPELL is True and "`WARN_ON_CACHE_SPELL` (True)" in ENTRY
    source = pathlib.Path(ct.__file__).read_text()
    assert re.search(r"^WARN_ON_CACHE_SPELL = True$", source, re.M), "the switch is a module constant"


def test_the_switch_was_made_a_settings_key():
    """The entry says why it is a constant: a key read through the table the watch judges is circular, and a new DEFAULTS key moves the
    settings freeze. No key of this feature is in DEFAULTS, and the entry says none was added."""
    assert not [k for k in DEFAULTS if "cache_spell" in k or "settings_status" in k or "settings_source" in k], "a key was added"
    assert "a new `DEFAULTS` key moves the settings freeze" in ENTRY and "not a settings key on purpose" in ENTRY


def test_the_entry_quoted_a_line_the_code_does_not_write():
    source = pathlib.Path(ct.__file__).read_text()
    for words in ("this process started on the LOCAL COPY of the settings (config_cache.json", "is NOT in force",
                  "the settings-source watch failed", "loading is unaffected and this note is written",
                  "BUILT-IN defaults", "no row differs from what the copy served", "restart while flat to apply the rows above"):
        assert words in source, words
    for words in ("this process started on the LOCAL COPY of the settings (config_cache.json, N rows",
                  "the settings-source watch failed (Name); loading is unaffected and this note is written once"):
        assert words in ENTRY, words


def test_the_entry_named_a_test_that_no_file_defines():
    corpus = "".join((ROOT / path).read_text() for path in TEST_FILES)
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", ENTRY))
    assert len(names) >= 20, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus)
    assert not absent, f"the entry names tests that no listed file defines: {absent}"


def test_the_entry_was_filed_in_the_wrong_place():
    """After the section's last entry before it and before the Interface section; other items' entries may sit beside it."""
    archive = "- **Learning archive: a locked, versioned copy of every strategy's learning state"
    assert CLAUDE.index(archive) < CLAUDE.index(START) < CLAUDE.index("\n## 7. Interface")
    assert CLAUDE.index("## 6. Failure and resilience") < CLAUDE.index(START)
    assert CLAUDE.count(START) == 1


def test_the_page_limit_was_left_in_the_entry():
    """The first form of the entry said the page's quiet filter could drop the end of a spell. It cannot: an announced spell is closed at
    WARNING. The sentence must not come back."""
    assert "dropped by that filter when the page's read is the one that sees Postgres return" not in ENTRY
    assert "at WARNING whenever the spell had already been announced" in ENTRY


def test_the_entry_claimed_a_review_that_has_not_run():
    assert "no independent verifier yet" in ENTRY and "no review and" not in ENTRY
    assert "MERGE AFTER FIXES: 0 blocking, 2 should-fix, 9 notes" in ENTRY and "the reviewer's figures, not the builder's" in ENTRY
    assert "it has not. An adversarial review has run" in ENTRY
    assert "Nothing ran against the vendor, the live Postgres or the live bot" in ENTRY


def test_the_entry_said_a_clock_step_was_the_only_thing_the_spell_clock_survives():
    """S2 of the review: the entry said a host clock step cannot lengthen a spell and was silent about sleep. A spell is timed on the monotonic
    clock, which does not count the host's sleep (macOS), and the entry says what that does to the line, the threshold and the re-warn, and why
    the correction that exists in the repository was not imported."""
    assert "a step of the wall clock cannot lengthen or shorten it, and the host's SLEEP is not counted" in ENTRY
    assert "after a sleep the line says fewer minutes than the page's `since`" in ENTRY
    assert "the 300 s threshold and the hourly re-warn count awake seconds only" in ENTRY
    assert "`tbot.ops.hostclock.hidden_seconds`" in ENTRY and "imports `tbot.market_calendar` (pandas" in ENTRY
    assert "so a host clock step cannot lengthen it" not in ENTRY, "the first form of the sentence is back"
    hostclock = (ROOT / "src" / "tbot" / "ops" / "hostclock.py").read_text()
    assert "from tbot.market_calendar import" in hostclock, "hostclock stopped importing the calendar (pandas): re-weigh S2"


def test_the_entry_hid_what_a_flapping_mirror_writes_and_what_it_left_alone():
    """N1 (two WARNINGs per flap) and N7 (a copy that is valid JSON and not an object) are said plainly, with the reading that leaves the second."""
    assert "Flapping writes two WARNINGs per flap" in ENTRY and "a limit per spell, not per day" in ENTRY
    assert "raises `AttributeError` out of `ConfigTable.load` at boot" in ENTRY
    assert "It is left as it is on purpose" in ENTRY and "no code of this repository writes a non-object copy" in ENTRY
    assert "its own row, with its own test and his word" in ENTRY


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway shared clone checked out at the commit that last edited THIS test (the entry's own commit: it
    holds this item's code commits and nothing of any other item, so the order means the same at a join as on the branch). It applies with
    no conflict; none of the names this item added is left under ``src``; and, when ``src`` at that commit differs from ``20529576`` only
    in this item's four files, ``src`` is the text of ``20529576`` afterwards. A commit the order names that this repository does not hold
    FAILS the test (a squash or a rebase would otherwise make the rollback order a dead letter); only a tree with no git skips it."""
    found = re.search(r"checked out at ([0-9a-f]{8}):", ENTRY)
    order = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", ENTRY)
    assert found and order, "the entry states no build head or no `git revert --no-commit ...` order"
    head, shas = found.group(1), order.group(1).split()
    assert len(shas) >= 4 and shas[0] == head, shas
    if not (ROOT / ".git").exists() or shutil.which("git") is None:
        pytest.skip("no git here (an exported tree): the order cannot be applied")
    for sha in (BASE, *shas):
        probe = _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}")
        assert probe.returncode == 0, f"{sha} is not a commit in this repository: the stated revert order cannot be applied"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", THIS_TEST)
    at = last.stdout.strip()
    assert last.returncode == 0 and at.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {THIS_TEST} (git log found {at[:8]!r})"
    ancestors = _git(ROOT, "merge-base", "--is-ancestor", head, at)
    assert ancestors.returncode == 0, f"the build head {head} is not an ancestor of {at[:8]}, the commit that last edited this test"
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    checked = _git(clone, "checkout", "--detach", "-q", at)
    assert checked.returncode == 0, f"could not check out {at[:8]} in the clone: {checked.stderr.strip()[:200]}"
    changed = set(_git(clone, "diff", "--name-only", BASE, "--", "src").stdout.split())
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
    left = [name for name in MY_NAMES
            if subprocess.run(["grep", "-rl", "--include=*.py", "--include=*.html", name, str(clone / "src")],
                              capture_output=True, text=True).stdout.strip()]
    assert not left, f"names of this item are still under src after the revert order: {left}"
    if changed <= set(MY_SRC_FILES):
        same = _git(clone, "diff", "--quiet", BASE, "--", "src")
        assert same.returncode == 0, f"src is not the text of {BASE} after the revert order"
    for path in TEST_FILES[:-1]:
        assert not (clone / path).exists(), f"{path} is still there after the revert order"
