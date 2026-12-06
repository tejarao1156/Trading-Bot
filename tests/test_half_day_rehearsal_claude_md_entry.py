"""The CLAUDE.md entry of the half-day rehearsal (HALF-DAY-REHEARSAL, plan row 18, 25 Nov 2026), held to the code and to the tree.

The entry is "The half-day rehearsal: every stage of a 13:00 early close on the real ``Engine.tick``", the last entry of section 7.
These tests read text. They keep an edit from putting a paraphrase in the operator's mouth, tie the table in the entry to the table the tests
hold, and tie every claim about a flag, a file, a test, a count and a rollback to the tree.

**Join-safe by construction.** Other items' entries land beside this one at the join, and other commits land after this branch. So
(1) the entry's text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry
heading; (2) the stated revert order is applied in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE
(``git log -1 --format=%H -- tests/test_half_day_rehearsal_claude_md_entry.py``), not at HEAD: that commit's tree holds this branch and the base
and nothing of what joined later, so the order applies whatever the join head is; and (3) a sha that is not in the repository FAILS when a
``.git`` exists (a skip is for an export with no git at all).

**Moved by S1 (25 Nov 2026).** Removing the SPY and QQQ market lane took reader R6 out of the rehearsal, so this file changed (13 readers, not
14). That made "the commit that last edited this file" a commit of S1, whose tree is the live head and not the tree of the entry's own
commit, and the order below would no longer give the base. So the clone is checked out at a CONSTANT, ``ENTRY_COMMIT``: the commit that last
edited this file before S1 (the precedent of the what-if grader's entry, which moved its commit the same way when E2 edited its test).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import inspect
import os
import pathlib
import re
import subprocess

import pytest

from tests._model_layer_removed import exists_or_removed, import_if_present, removed_test

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **The half-day rehearsal: every stage of a 13:00 early close on the real `Engine.tick`"
BASE = "20529576"
"""The live ``base_tsla`` this branch was built on (the wave-5 go-live record, 24 Nov 2026)."""
ENTRY_TEST = "tests/test_half_day_rehearsal_claude_md_entry.py"
ENTRY_COMMIT = "0d979a7b2739701e6ab3bfa75491b048e2f4119c"
"""The commit that last edited this file before S1 moved it: the entry as it stood after its fix round. The order below is applied in a clone
checked out here (see the module docstring)."""
TEST_FILES = ("tests/test_rehearse_half_day_script.py", "tests/test_half_day_application_steps.py",
              "tests/test_the_drive_window_label_said_1530_on_a_1300_close.py", ENTRY_TEST)


def _raw_entry() -> str:
    """From the entry's first line to the first following top-level bullet or section heading."""
    begin = CLAUDE.index(LEAD)
    ends = [i for i in (CLAUDE.find("\n- **", begin + 1), CLAUDE.find("\n## ", begin + 1)) if i != -1]
    return CLAUDE[begin:min(ends)] if ends else CLAUDE[begin:]


def _entry() -> str:
    return " ".join(_raw_entry().split())


# ---------------------------------------------------------------------------------------------- his words
def test_the_entry_put_words_in_his_mouth():
    """He gave no words on this feature, and the entry says so. It carries no timed quotation of his, and no sentence that speaks of his
    words, his messages or what he said or wrote holds a quotation."""
    entry = _entry()
    assert "He gave none on this feature" in entry
    assert not re.search(r'\d\d:\d\d(?::\d\d)? ET: "', entry), "a timed quotation of his is in the entry"
    for sentence in re.split(r"(?<=[.;])\s+", entry):
        if re.search(r"\b(his words|his messages|he said|he wrote|he asked)\b", sentence, re.I):
            assert '"' not in sentence, sentence
    assert "the coordinator's, not his" in entry, "the brief's defaults are the coordinator's, said plainly"


def test_the_entry_left_out_a_part_of_the_file_style():
    entry = _entry()
    for text in ("**The operator's words.**", "**Why.**", "**What it is.**", "**The commands", "**The expected table",
                 "**The five defects of the brief, and their state.**", "**Evidence, with its labels.**",
                 "**What the brief had wrong or incomplete", "**Not claimed.**",
                 "**Not locked to paper in code, said plainly.**", "**Rollback.**", "Files: `", "Tests: `", "Tests named after the mistake",
                 "The four things"):
        assert text in entry, text
    low = entry.lower()
    for bad in ("guarantee", "will make money", "proves an edge", "is safer than"):
        assert bad not in low, bad
    assert "any edge or profit" in low


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_filed_in_the_wrong_section():
    """Section 7, before section 8: the only position that survives other items' entries landing beside it."""
    at = CLAUDE.index
    assert at("## 7. Interface") < at(LEAD) < at("## 8. Honesty")


# ---------------------------------------------------------------------------------------------- the table
def _block_rows(raw: str, first: str) -> dict[str, list[str]]:
    """The rows of the fenced block that begins with the stage ``first``: ``{stage: [codes...]}``."""
    out: dict[str, list[str]] = {}
    for line in raw.splitlines():
        m = re.match(r"^\s{2}(S\d+[a-z]*)\s+([A-Z_ ]+)$", line)
        if m:
            out[m.group(1)] = m.group(2).split()
    assert first in out, "no table block in the entry"
    return out


def test_the_entry_table_differs_from_the_typed_golden_table():
    """The block in the entry is the table the tests hold, row for row (and the clocks are the tool's)."""
    from tests.test_rehearse_half_day_script import (
        CLOCKS,
        GOLDEN_STAGES,
        GOLDEN_STAGES_WHEN_PRESENT,
    )

    rows = _block_rows(_raw_entry(), "S2")
    assert rows == {**GOLDEN_STAGES, **GOLDEN_STAGES_WHEN_PRESENT}, rows
    assert all(len(v) == len(CLOCKS) == 13 for v in rows.values())
    entry = _entry()
    assert "Thirteen clocks, in this order: " + ", ".join(CLOCKS) + "." in entry


# ---------------------------------------------------------------------------------------------- the code
def _flags_of(path: pathlib.Path) -> set[str]:
    return set(re.findall(r'"(--[a-z][a-z-]*)"', path.read_text()))


def test_the_entry_named_a_flag_or_an_exit_code_the_script_does_not_have():
    entry = _entry()
    script = ROOT / "scripts" / "rehearse_half_day.py"
    have = _flags_of(script)
    named = set(re.findall(r"(--[a-z][a-z-]*)", entry))
    named -= {"--no-commit", "--oneline", "--shared", "--format", "--detach"}      # git's, not the script's
    assert {"--date", "--edges", "--out", "--strict", "--require-stages"} <= named, named
    assert named <= have, f"the entry names flags the script does not define: {sorted(named - have)}"
    source = script.read_text()
    for name, value in (("EXIT_DIFFERENT", 1), ("EXIT_USAGE", 2), ("EXIT_MISSING", 3)):
        assert re.search(rf"^{name} = {value}$", source, re.M), name
    for words in ("0 every row as expected", "1 a row differs", "2 usage", "3 the date is not an early close"):
        assert words in entry, words
    assert "PASS: 0 row(s) differ from the calendar's expectation; 3 known defect row(s)" in entry
    assert "N stage cell(s) ABSENT, not rehearsed: S8, S8d, S9" in entry, "the entry does not say what the verdict line says about absent stages"
    assert "row(s) differ from the calendar's expectation" in source and "known defect row(s)" in source, "the script prints another last line"


def test_the_entry_counted_a_cell_the_tool_does_not_print(tmp_path):
    """182 stage cells (14 stages x 13 clocks), 182 reader cells (14 readers x 13), 5 closed-day cells and 4 calendar rows. S1 (25 Nov 2026):
    reader R6 (the market lane's window) went with the lane, so the readers are 13 and the reader cells 169; the entry keeps the first
    counts as the record of 25 Nov and says the new ones in its dated note."""
    from tests.test_rehearse_half_day_script import CLOCKS, load_script

    rh = load_script("rehearse_half_day_entry_counts")
    from rehearsal import half_day_world as w

    entry = _entry()
    assert len(CLOCKS) == len(rh.DEFAULT_TIMES) + len(rh.EDGE_TIMES) == 13
    assert len(w.STAGES) == 14 and len(rh.readers()) == 13 and len(rh.THURSDAY_TIMES) == 5
    for words in ("182 stage cells", "182 reader cells", "5 closed-day cells", "4 calendar rows", "54 defects put back"):
        assert words in entry, words
    assert len(rh.readers()) * len(CLOCKS) == 169 and "169 reader cells" in entry, "the dated S1 note does not say the new count"
    world = w.make_world(rh.dt.date(2026, 11, 27), tmp_path / "cache.json", tmp_path / "scratch")
    assert len(rh.calendar_rows(world)) == 4
    absent = [s.id for s in w.STAGES if s.id in ("S8", "S8d", "S9")]
    assert len(absent) * 13 == 39 and "39 of them `ABSENT` on this base" in entry


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    entry = _entry()
    paths = set(re.findall(r"`((?:src|tests|scripts|docs)/[A-Za-z0-9_./-]+\.[a-z]+)`", entry))
    assert len(paths) >= 8, paths
    missing = sorted(p for p in paths if not exists_or_removed(ROOT, p) and not p.startswith("docs/audit/"))   # G0 of the 5 Dec 2026 removal (R-F (2)): a path on the removed-names list may be absent
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    corpus = "\n".join((ROOT / f).read_text() for f in TEST_FILES if (ROOT / f).exists() or not exists_or_removed(ROOT, f))
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 20, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus and not removed_test(n))
    assert not absent, f"the entry names tests that no listed file defines: {absent}"


def test_the_entry_called_a_defect_fixed_that_is_not_or_the_other_way_round():
    entry = _entry()
    five = entry[entry.index("**The five defects of the brief, and their state.**"):entry.index("**D2, what changes")]
    d1, d2, d3, d4, d5 = (five[five.index(f"{d}: "):] for d in ("D1", "D2", "D3", "D4", "D5"))
    assert "**Not fixed here;**" in d1.split("D2:")[0] and "before Thu 24 Dec 2026" in d1.split("D2:")[0]
    assert "**Fixed here**" in d2.split("D3:")[0]
    assert "**Not fixed here;**" in d3.split("D4:")[0]
    assert "**Not fixed here;**" in d4.split("D5:")[0]
    assert "Text only" in d5
    # the code agrees about D1: the Lab's books are still cut, and the tool says so
    lab = import_if_present("tbot.shadow_learning.research.lab")   # G0 of the 5 Dec 2026 removal (R-F (2)): None once the Strategy Lab is removed (G6)
    if lab is not None:
        cut = [b.book_id for b in lab.SCHEDULED_BOOKS if b.schedule is not None and b.schedule.minutes_after_open == 180]
        assert sorted(cut) == ["K1230_call", "K1230_call_dte1_7", "K1230_call_dte22_45"]
        for book in cut:
            assert f"`{book}`" in entry, book


# ---------------------------------------------------------------------------------------------- the rollback order
def test_the_entry_called_the_verdict_line_the_last_line():
    """The first text said "the last line of a good run is PASS". It is not: a log summary follows the verdict line, and the log lines
    are the engine's own text (a build with the close-sale branch prints two ERROR lines of its rung under PASS). The entry says what the
    verdict line is, that it is not last, and that the ERROR lines are normal."""
    entry = _entry()
    assert "The last line of a good" not in entry and "the last line of a good" not in entry
    assert "is the line that starts `PASS:` or `FAIL:`" in entry and "is not the last line" in entry
    assert "long_term session end on an OLD print" in entry and "the rung's own normal text" in entry
    assert entry.count("--require-stages --out") >= 2, "both `run` commands of the evening carry --require-stages"
    assert "N stage cell(s) ABSENT, not rehearsed" in entry and "(--require-stages)" in entry


def test_the_entry_gave_a_git_ceiling_that_stops_nothing():
    """``GIT_CEILING_DIRECTORIES=/`` stops git from going up into ``/``, and the home folder (itself a repository) is found long before
    it. The ceiling that stops the search is the export's PARENT."""
    entry = _entry()
    assert "GIT_CEILING_DIRECTORIES=/ " not in entry and "GIT_CEILING_DIRECTORIES=/\n" not in entry
    assert 'GIT_CEILING_DIRECTORIES="$(dirname "$PWD")"' in entry


def test_the_entry_ran_a_market_hours_check_without_nice_or_the_rule():
    """The first text said to run ``check`` on Friday at 12:35, in the market hours, with no ``nice``: the rule of Working practice keeps
    builds, reviews and runs out of 09:30 to 16:00 ET unless he allows one named item."""
    entry = _entry()
    assert "at 12:35" not in entry
    assert "before 09:20 ET" in entry and "`nice -n 19`" in entry and "unless he allows that run by name" in entry


def test_the_entry_said_the_tool_reads_the_live_folder_only_as_a_copy():
    """The tool reads the settings cache as a COPY. It also opens the live ledger read-only (through ``live_config``) and its helper loads
    the adapter as a MODULE (``tbot.app`` is imported for one constant). The entry says both, and the code still has those lines."""
    entry = _entry()
    for words in ("`mode=ro`", "`query_only`", "tbot.sqlite3`", "`rehearse_config.py`", "imports `tbot.app` for one constant",
                  "`tbot.broker.webull`, `tbot.llm.*` and `tbot.storage.postgres` as modules", "nothing is built, connected or written",
                  "also in the in-process tests"):
        assert words in entry, words
    assert "from tbot.app import WEBULL_ENTRY_MAX_AGE_S" in (ROOT / "scripts" / "rehearsal" / "rehearse_config.py").read_text()
    sync = (ROOT / "src" / "tbot" / "storage" / "config_sync.py").read_text()
    assert '?mode=ro' in sync and "PRAGMA query_only=1" in sync and "def read_auto_promotions" in sync


def test_the_entry_called_box_90_built():
    """Box #90 (F11) is the window of ``read_drive`` (shadow compute), which this branch does not touch; D2 is the page's label only. The
    header said "boxes #97 and #90"."""
    entry = _entry()
    assert "boxes #97 and #90" not in entry and "box #97" in entry
    assert "box #90 (F11) stays open" in entry.replace("**", "") and "read_drive" in entry and "outside the 09:31-15:30 ET window" in entry
    assert "boxes #97 and #90" not in pathlib.Path(ROOT / "tests" / "test_rehearse_half_day_script.py").read_text()


def test_the_entry_said_the_only_independent_calendar_row_was_one_of_four():
    """Of the four S1 rows only "session seconds" can differ from the calendar's close by an independent reading; the entry says so."""
    entry = _entry()
    assert 'the only independent reading of the close is "session seconds"' in entry


def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(), check=False)


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway clone at the commit that LAST EDITED THIS TEST (not at HEAD: see the module docstring), with
    that commit reverted first as the entry says. It applies with no conflict and the tree is the base's afterwards. A sha that is not in
    the repository FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped, since nothing can be applied."""
    entry = _entry()
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", entry)
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 5 and len(set(shas)) == len(shas), shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    assert _git(ROOT, "rev-parse", "--verify", f"{BASE}^{{commit}}").returncode == 0, f"the base {BASE} is not in this repository"
    for sha in shas:
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named in the entry) is not a commit here"
    assert _git(ROOT, "cat-file", "-e", f"{ENTRY_COMMIT}^{{commit}}").returncode == 0, f"{ENTRY_COMMIT} (the pinned entry commit) is not a commit here"
    entry_commit = ENTRY_COMMIT
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
    done = _git(clone, "revert", "--no-commit", entry_commit, *shas)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    for path in ("src", "scripts", "tests", "CLAUDE.md"):
        same = _git(clone, "diff", "--quiet", BASE, "--", path)
        assert same.returncode == 0, f"{path} is not the text of {BASE} after the revert order"
    for path in ("scripts/rehearse_half_day.py", "scripts/rehearsal/half_day_world.py", *TEST_FILES):
        assert not (clone / path).exists(), f"{path} is still there after the revert order"


def test_the_stated_d2_only_revert_did_not_apply(tmp_path):
    """"D2 alone is `<sha> <sha>`": the two commits of the label (its test of the configured cycle, then the fix), applied newest first in
    a scratch clone at the commit that last edited this test. Clean; ``src`` is the base's again, the D2 test file is gone, the scripts
    and the rest stay. A sha that is not a commit FAILS here when a ``.git`` exists (skip: an export with no ``.git``)."""
    entry = _entry()
    found = re.search(r"D2 alone is `((?:[0-9a-f]{8} ?)+)`", entry)
    assert found, "the entry states no D2-only order"
    shas = found.group(1).split()
    assert len(shas) == 2 and len(set(shas)) == 2, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in shas:
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named in the entry) is not a commit here"
    assert _git(ROOT, "cat-file", "-e", f"{ENTRY_COMMIT}^{{commit}}").returncode == 0, f"{ENTRY_COMMIT} (the pinned entry commit) is not a commit here"
    entry_commit = ENTRY_COMMIT
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE, "--", "src").returncode == 0, f"src is not the text of {BASE} after the D2-only order"
    assert not (clone / "tests/test_the_drive_window_label_said_1530_on_a_1300_close.py").exists()
    for path in ("scripts/rehearse_half_day.py", "scripts/rehearsal/half_day_world.py", "tests/test_rehearse_half_day_script.py"):
        assert (clone / path).exists(), f"{path} went with the D2-only order"


ORDER_TESTS = ("test_the_stated_revert_order_did_not_apply", "test_the_stated_d2_only_revert_did_not_apply")


def _git_calls_of(test) -> list[list]:
    """The constant arguments of every ``_git(...)`` call in a test function's source, the first argument (the folder) left out; a
    name or an expression in an argument position reads as ``None``. This reads the CALLS, not the text of this file: a search of this
    file's text finds the strings it looks for in its own assertions (the first build of this check did, and failed on itself)."""
    tree = ast.parse(inspect.getsource(test))
    return [[a.value if isinstance(a, ast.Constant) else None for a in call.args[1:]]
            for call in ast.walk(tree) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "_git"]


def test_the_revert_order_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order test must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert. It must not use "the
    commit that last edited this file" either, since S1 edited this file (module docstring): it uses the pinned ``ENTRY_COMMIT``. A check of
    that test's own calls, since the harm shows only after the join."""
    assert re.fullmatch(r"[0-9a-f]{40}", ENTRY_COMMIT), ENTRY_COMMIT
    for name in ORDER_TESTS:
        calls = _git_calls_of(globals()[name])
        assert ["checkout", "--detach", "-q", None] in calls, f"{name}: the clone is not checked out at the entry commit"
        assert ["cat-file", "-e", None] in calls, f"{name}: the pinned entry commit is not checked to exist"
        assert not [c for c in calls if "HEAD" in c], f"{name}: the order was tried at HEAD"
        assert not [c for c in calls if c[:1] == ["log"]], f"{name}: the clone commit is read from the history of this file again"
        assert "entry_commit = ENTRY_COMMIT" in inspect.getsource(globals()[name]), f"{name}: the clone is not at the pinned entry commit"


def test_a_sha_that_was_not_in_the_repository_was_skipped_instead_of_failing():
    """A sha that is not a commit FAILS the order test when a ``.git`` exists. The one ``pytest.skip`` of that test answers a tree with
    no ``.git`` at all (an export) and nothing else: a skip anywhere else would let a missing sha pass as a skipped test."""
    for name in ORDER_TESTS:
        tree = ast.parse(inspect.getsource(globals()[name]))
        skips = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "skip"]
        assert len(skips) == 1, f"{name} has {len(skips)} skips, not one"
        guards = [n for n in ast.walk(tree) if isinstance(n, ast.If) and skips[0] in list(ast.walk(n))]
        assert [ast.unparse(g.test) for g in guards] == ["not (ROOT / '.git').exists()"], [ast.unparse(g.test) for g in guards]
        assert any(isinstance(n, ast.Assert) and "is not a commit here" in ast.unparse(n) for n in ast.walk(tree)), (
            f"{name}: a missing sha is not a failure")
