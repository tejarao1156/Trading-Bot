"""The CLAUDE.md entry of the what-if re-grade (WHATIF-REGRADE, 25 Nov 2026), held to his words, to the tree and to git.

The entry is "The what-if re-grade: each graded what-if row replayed through the live exit of its strategy where one can be replayed", in section 5. These tests
read text. They keep an edit from turning a quotation into a paraphrase and tie every claim about a constant, a file, a test and a
rollback to the tree.

* The operator's words are compared with the session transcript (the same reader as `tests/test_night_21_nov_claude_md_entries.py`);
  skipped when the transcript is not on this machine.
* **The entry's text range ends at the first top-level bullet after its heading** (`"\\n- **"`), never at a fixed next heading: other
  items' entries land beside this one at the join.
* **The rollback order is applied at the commit it was written for** (`ORDER_WRITTEN_AT`), not at HEAD: later items' commits edit the
  lines this branch wrote, so a later head may not take the order, and a later build comes out first (the rollback paragraphs at the
  top of CLAUDE.md). Until 25 Nov 2026 the anchor was "the commit that last edited THIS test" (`git log -1 --format=%H -- <this
  file>`). The dated dials row of 25 Nov 2026 (E2) edits this test (its table assertion) in a commit that is NOT in the order, so
  "last edited" moved past the entry and the order could no longer be read as the commit's own: the anchor is pinned to the commit
  the order was written for. Where `.git` exists a missing sha FAILS (a squash or a rebase makes the shas of the order vanish, and a
  skip would hide it); with no git (an export) the test skips.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import mmap
import os
import pathlib
import re
import subprocess

import pytest

from tbot.research import what_if_grade_store as store
from tbot.research import what_if_ladder as wl
from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **The what-if re-grade: each graded what-if row replayed through the live exit of its strategy where one can be replayed"
BASE_HEAD = "20529576"
"""The head the entry's order was written for: the live branch of 24 Nov 2026 (the wave-5 go-live record). `src` and `scripts` equal it
after the order."""
THIS = "tests/test_what_if_ladder_claude_md_entry.py"
ORDER_WRITTEN_AT = "f4b5d770"
"""The commit the rollback order was written for: the entry as it stood after its fix round (25 Nov 2026). The order applies there."""
REGISTRIES = ("tests/test_long_term_prediction_readers.py", "tests/test_learn_rich_shadow.py")
"""Two guards that list every reader of the prediction tables. The commits of the order add this feature's two readers to them (a revert
takes the lines out); at a later head another item's lines may sit beside them, so these two are checked for the ABSENCE of this feature's
names, not for equality with the base."""
TEST_FILES = ("tests/test_what_if_ladder.py", "tests/test_what_if_ladder_fidelity.py", "tests/test_what_if_grade_store.py",
              "tests/test_what_if_regrade_script.py", "tests/test_what_if_ladder_cannot_reach_the_live_desk.py", THIS)

# His whole messages are in the transcript; each quotation is a substring of one, at the Eastern time given.
QUOTES = {
    "gaps": ("you have to find all the gaps before you start fixing it", "2026-11-24 22:17:29"),
    "morning": ("By tomorrow morning, we have to fix most of the important issues, something like trading issues.",
                "2026-11-24 22:17:29"),
    "sleeping": ("i am sleeping auto intelligently approve items and complete by tmw mng", "2026-11-25 01:47:18"),
    "research": ("Can you do a detailed research on today's trades from paper trading and shadow trading, and can you try finding gaps?",
                 "2026-11-23 16:39:02"),
}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:after if after != -1 else len(CLAUDE)])


# ---------------------------------------------------------------------------------------------- his words
def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation is in a message of his at the time given. A paraphrase inside quote marks reached this file as his words
    more than once (RULES-6)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for name, (words, stamp) in QUOTES.items():
            if not _found_in_transcript(mm, words, stamp):
                wrong.append(name)
    assert not wrong, f"not in the transcript at the stated Eastern time: {wrong}"


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    entry = _entry()
    for name, (words, stamp) in QUOTES.items():
        assert f'"{words}"' in entry, f"{name} is not quoted exactly in the entry"
        assert stamp.split(" ")[1] + " ET" in entry, f"{stamp} is missing from the entry"
    assert "He named neither this feature nor the one-hour grade" in entry
    assert "not his word about this item" in entry, "the approval is the coordinator's reading, and the entry says so"


# ---------------------------------------------------------------------------------------------- the style of the file
def test_the_entry_left_out_a_section_of_the_file_style():
    entry = _entry()
    for text in ("**The operator's words", "**Readings, said plainly", "**What changes.**", "**Not claimed.**",
                 "**Not locked to paper in code, said plainly.**", "**Rollback.**", "Files: `", "Tests: `",
                 "Tests named after the mistake", "**What the figures are.**", "confident: yes"):
        assert text in entry, text
    assert "hindsight" in entry and "in sample" in entry, "every figure is labelled"


def test_the_entry_promised_profit():
    entry = _entry().lower()
    for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge", "is safer than"):
        assert bad not in entry, bad
    assert "any edge" in entry, "the Not claimed paragraph says it"


def test_the_entry_was_filed_in_the_wrong_place():
    assert CLAUDE.index("## 5. Learning integrity") < CLAUDE.index(LEAD) < CLAUDE.index("## 6. Failure and resilience")


# ---------------------------------------------------------------------------------------------- the code
def test_the_entry_named_a_constant_or_a_function_the_code_does_not_have():
    entry = _entry()
    for module, names in ((wl, ("GRADER_VERSION", "CONTROL_VERSION", "HOLE_S", "FILL_LAG_S", "ENTRY_SKIP_S", "SAME_DAY_REGIME_START",
                                "GRADER_DIALS_BY_DATE", "SETTINGS_ROWS_OVER_DEFAULTS", "grade_row", "dials_at", "dials_drift",
                                "load_observations", "flat_net", "ladder_windows", "one_hour_windows", "real_lots", "match_lots",
                                "fidelity", "summarise_streams", "ENTRY_QUOTE_WINDOW_S", "SHARED_LADDER_OMISSIONS",
                                "MACD_RSI_OMISSIONS", "filled_entry_keys")),
                          (store, ("open_store", "write_grades", "read_grades", "FILE_NAME", "SCHEMA_VERSION"))):
        for name in names:
            assert re.search(rf"`(?:[A-Za-z_]+\.)*{re.escape(name)}(?:\.[A-Za-z_]+)?`", entry), f"the entry does not name {name}"
            assert hasattr(module, name), f"the code has no {name}"
    assert (wl.GRADER_VERSION, wl.CONTROL_VERSION, wl.HOLE_S, wl.FILL_LAG_S, wl.ENTRY_SKIP_S) == ("wl2", "wl0", 300.0, 120.0, 10.0)
    assert (wl.ENTRY_QUOTE_WINDOW_S, store.SCHEMA_VERSION) == (30.0, "2")
    for text in ("300 s", "120 s", "10 s", "30 s before it to 10 s after it", "`wl2`", "`wl0`", "06:18:23 ET", "06:03:58 ET", "07:03:24 ET"):
        assert text in entry, text
    assert wl.SAME_DAY_REGIME_START.strftime("%H:%M:%S") == "06:18:23"
    assert [r.effective_from.strftime("%d %b %H:%M:%S") for r in wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER]] == [
        # 27 Nov 2026 (W3): the provisional 09:30:00 row of 26 Nov is replaced by the bot's own start of that day, the research commit its amendment called required
        # 27 Nov 2026 (RL, the build of the two Monday rules): the Monday row, provisional, is the sixth
        "19 Nov 06:18:23", "24 Nov 06:03:58", "24 Nov 07:03:24", "25 Nov 19:00:02", "27 Nov 06:32:42",
        "30 Nov 09:30:00"]


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    entry = _entry()
    paths = set(re.findall(r"`((?:src|tests|scripts|docs)/[A-Za-z0-9_./-]+\.[a-z0-9]+)`", entry))
    assert len(paths) >= 8, paths
    missing = sorted(p for p in paths if not (ROOT / p).exists() and not p.startswith("docs/audit/"))
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    corpus = "\n".join((ROOT / f).read_text() for f in TEST_FILES)
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 20, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus)
    assert not absent, f"the entry names tests that no listed file defines: {absent}"
    for needed in ("test_a_what_if_that_hit_its_stop_at_minute_7_was_graded_at_minute_60",
                   "test_a_long_term_lot_bought_at_15_21_never_sold_in_the_flatten_window",
                   "test_the_regrade_wrote_into_the_ledger", "test_two_grader_versions_were_pooled"):
        assert f"`{needed}`" in entry, needed


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """Applied in a throwaway shared clone, at the commit the order was written for (`ORDER_WRITTEN_AT`, see the header): the order applies with no
    conflict; the files this branch added are gone and the files it changed read as the base's (the two reader guards: without this
    feature's names); `src` and `scripts` equal the live head of 24 Nov (`20529576`) in every path the order touches; no commit that
    touches those paths is missing from the order."""
    entry = _entry()
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", entry)
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 6, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    where = _git(ROOT, "rev-parse", "--verify", f"{ORDER_WRITTEN_AT}^{{commit}}")
    assert where.returncode == 0 and where.stdout.strip(), (
        f"{ORDER_WRITTEN_AT} is not a commit of this repository: history was squashed or rebased; restate the order and its anchor: "
        f"{where.stderr[-200:]}")
    entry_head = where.stdout.strip()
    assert _git(ROOT, "merge-base", "--is-ancestor", entry_head, "HEAD").returncode == 0, f"{entry_head[:8]} is not under HEAD"
    for sha in (BASE_HEAD, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, (
            f"{sha} is not a commit of this repository: a squash or a rebase makes the order of the entry vanish; "
            "restate it with the new shas")
    for sha in shas:
        assert _git(ROOT, "merge-base", "--is-ancestor", sha, entry_head).returncode == 0, f"{sha} is not under {entry_head[:8]}"
    listed = _git(ROOT, "rev-list", "--no-merges", f"{BASE_HEAD}..{entry_head}").stdout.split()

    def files(sha: str) -> set[str]:
        return set(_git(ROOT, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha).stdout.split())

    mine: set[str] = set()
    for sha in shas:
        mine |= files(sha)
    entry_only = {THIS, "CLAUDE.md"}
    unlisted = [sha[:8] for sha in listed if files(sha) & mine and sha[:8] not in shas]
    assert not unlisted, f"commits that touch the files of this order and are not in it (take them out first): {unlisted}"
    pure = all(sha[:8] in shas or files(sha) <= entry_only for sha in listed)
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_head).returncode == 0, f"could not check out {entry_head[:8]}"
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    for path in sorted(mine - {*REGISTRIES, *entry_only}):
        if _git(clone, "cat-file", "-e", f"{BASE_HEAD}:{path}").returncode == 0:
            assert _git(clone, "diff", "--quiet", BASE_HEAD, "--", path).returncode == 0, f"{path} is not the base's after the order"
        else:
            assert not (clone / path).exists(), f"{path} is still there after the order"
    for path in REGISTRIES:
        text = (clone / path).read_text()
        assert "what_if_regrade" not in text and "what_if_ladder" not in text, f"{path} still lists the re-grade"
    if pure:                                    # this branch alone: the whole of `src` and `scripts` is the live head's again
        for tree in ("src", "scripts"):
            assert _git(clone, "diff", "--quiet", BASE_HEAD, "--", tree).returncode == 0, f"{tree} differs from {BASE_HEAD}"


# ---------------------------------------------------------------------------------------- the fix round (25 Nov 2026)
def test_the_entry_dropped_a_finding_of_the_review_or_the_verifier():
    """The fix round's findings stay in the entry: the selection effect with its figures, the create-only report, the omissions of
    the shared ladder, the lazy import, the notes, and the slip of the one-hour sum. A later edit that shortens the entry fails here."""
    entry = _entry()
    for text in ("25 of the 26", "+$3,901.42", "+$372.62", "-$104.23", "-$285.28", "filter on a filled entry", "LEARN-3",
                 "24 of the 51", "create-only", "`wl0` -$327.42", "no trend hold", "$30 target", "indicator exit", "sums of overlapping rows",
                 "is true of the import only", "`frame.attrs[\"skipped_files\"]`", "no code version", "M03, M04 and M34",
                 "true of a `long_term` row only", "VERIFIED WITH NOTES", "MERGE AFTER FIXES"):
        assert text in entry, f"the entry no longer says {text!r}"
    assert "writes only a file it creates, and only when asked: `--out` is refused" in entry, "the sentence the verifier found false is back"


# ------------------------------------------------------------- the dials row of 25 Nov 2026 19:00:02 ET (E2, the amendment)
AMENDMENT_LEAD = "*Amended 25 Nov 2026 (E2, the grader's dials gain a row from the boot of 25 Nov 2026 19:00:02 ET with the floor level 0.05"


def test_the_dials_row_amendment_was_missing_or_said_what_the_code_does_not_hold():
    """The amendment is the last paragraph of the entry (after its Files line, before section 6), and every figure and name it gives
    is the code's: the boot instant, the level, the list, the label that stays, the anchor of the order."""
    assert CLAUDE.index(LEAD) < CLAUDE.index("Files: `src/tbot/research/what_if_ladder.py`") < CLAUDE.index(AMENDMENT_LEAD) < CLAUDE.index(
        "## 6. Failure and resilience"), "the amendment is not at the end of the entry"
    text = _flat(CLAUDE[CLAUDE.index(AMENDMENT_LEAD):CLAUDE.index("## 6. Failure and resilience")])
    # 26 Nov 2026 (LONG-TERM-STOP-10): a fifth row (the 10% stop of Fri 27 Nov, first dated 09:30 ET as a provisional row and since 27 Nov 2026 06:32:42 ET, the boot's own process start) came after the 25 Nov row, so the E2 row is
    # the second from last now; this amendment still describes it.
    # 27 Nov 2026 (RL): the Monday row of the two Monday rules came after the 10% row, so the E2 row is the third from last now.
    last = wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER][-3]
    assert last.effective_from.astimezone(dt.UTC).isoformat() == "2026-11-26T00:00:02.671447+00:00"
    assert last.effective_from.astimezone(wl.ET).strftime("%H:%M:%S.%f") == "19:00:02.671447"
    assert last.values["long_term_profit_floor_level"] == 0.05 and wl.SETTINGS_ROWS_OVER_DEFAULTS["long_term_profit_floor_level"] == 0.05
    assert wl.GRADER_VERSION == "wl2" and ORDER_WRITTEN_AT in text
    for words in ("2026-11-26T00:00:02.671447+00:00", "19:00:02.671447 ET", "`capability_event` row 1847", "`long_term_profit_floor_level` 0.05",
                  "`SETTINGS_ROWS_OVER_DEFAULTS`", "`tbot.config.OPERATOR_SET_ROWS`", "The label stays `wl2`", "the builder's reading",
                  "A break, said plainly", "Not claimed", "Rollback", "Never delete the 25 Nov row", "Fri 27 Nov",
                  "join fix J2 (`43bdd09a`"):
        assert words in text, f"the amendment no longer says {words!r}"
    assert not re.search(r"git revert --no-commit [0-9a-f]{8}", text), (
        "the entry's order is the first one (the test reads the first); this amendment names its own commit by search")
