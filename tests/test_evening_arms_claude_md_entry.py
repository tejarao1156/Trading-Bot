"""The CLAUDE.md entry of W3 (the evening comparison, 27 Nov 2026), held to the code, the repository and the transcript.

The entry is "The evening comparison: his target in paper days, every arm replayed through the live exit function, ..." filed in section 5 after the
WHATIF-REGRADE entry and before section 6. A dated note at the end of the WHATIF-REGRADE entry says that the grader's provisional row of 27 Nov was replaced.
These tests read text. They keep an edit from putting a paraphrase in his mouth, tie each claim about a file, a test, a count, a key and a rollback to the
tree, and keep the dated note where the older entry can be found. Each test is named after the mistake it prevents.

**Join-safe by construction** (the pattern of ``tests/test_remove_pyth_claude_md_entry.py``). Other items' entries land beside this one at the join. So
(1) the entry's text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the
stated revert order is APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this
file>``), never at HEAD; and (3) a sha that is not a commit FAILS when a ``.git`` exists (a skip is for an export with no git at all).
"""
from __future__ import annotations

import ast
import datetime as dt
import glob
import itertools
import mmap
import os
import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ENTRY_TEST = "tests/test_evening_arms_claude_md_entry.py"
LEAD = "- **The evening comparison: his target in paper days, every arm replayed through the live exit function"
WHATIF = "- **The what-if re-grade: each graded what-if row replayed through the live exit"
NOTE = "*Amended 27 Nov 2026 (W3; the entry \"The evening comparison"
BASE = "9911e0e6"
"""The live ``base_tsla`` this build was made on (the join of 27 Nov 2026)."""
CODE_COMMITS: tuple[str, ...] = tuple(["499d43d5", "b8a81866", "92bd4f5d", "55659fe8", "7cdef822", "ac773d57", "25171234", "0646c0c3", "993d89c5", "8b735785", "6818672a", "55b045cf", "55d2f982", "9f06099d", "f5ec6860", "77aa299b", "07d5bce8"])
"""The commits of this build before the commit that last edited this test, newest first. The commit that last edited this test is reverted first and is not
named (it cannot name itself)."""

# His words, as the transcript holds them (the whole of each quotation; found there by a string match).
WORDS = (
    "Can you just like every day we do it, right? You compare with the previous traits, what changes we made on the previous trait and how did it respond.",
    "Yes, build it (Recommended)",
    "what do you suggest to make less loses",
    "Yes, go with it (Recommended)",
    "Live from Monday (Recommended)",
)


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


def _section(entry: str, start: str, stop: str) -> str:
    return entry[entry.index(start):entry.index(stop)]


def _is_his(segment: str) -> bool:
    """A quoted segment is one of the five quotations of his, a part of one (``...`` joins parts), or one of the two words the entry glosses."""
    joined = " ".join(WORDS)
    return segment in ("traits", "trades") or all(part.strip() and part.strip() in joined for part in segment.split("..."))


def _module(name: str):
    import importlib

    return importlib.import_module(name)


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 5 (learning integrity), just before the WHATIF-REGRADE entry (whose dated note is the last text of the section): an entry filed after it
    would sit inside the range that ``tests/test_long_term_stop_10_claude_md_entry.py`` reads as that entry, up to section 6."""
    at = CLAUDE.index
    assert at("## 5. Learning integrity") < at("- **opening_drive lock: a path judged at 30 windows") < at(LEAD) < at(WHATIF) < at("## 6. Failure and resilience")


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry ends at the next top-level bullet or section heading: it holds no other entry's lead and no section heading."""
    raw = _raw()
    assert "\n- **" not in raw[3:] and "\n## " not in raw
    last = raw.rstrip().rsplit("\n", 1)[-1].lstrip()
    assert last.startswith("Files:") and last.count("Tests named after the mistake:") == 1, "the entry does not end with its list of files and tests"


def test_the_dated_note_was_missing_or_not_at_the_end_of_the_whatif_entry():
    """The grader's row of 27 Nov was PROVISIONAL in the LONG-TERM-STOP-10 amendment and the amendment said a research commit must replace it. A dated
    note at the END of the WHATIF-REGRADE entry says this build is that commit; the text above it stays."""
    whatif = _flat(_raw(CLAUDE, WHATIF))
    assert NOTE in whatif, "the WHATIF-REGRADE entry has no dated note for W3"
    note = whatif[whatif.index(NOTE):]
    assert len(note) < 2600, "the note is not at the end of the entry"
    for needle in ("06:32:42.221491", "process start", "PROVISIONAL", "09:30:00", "`wl2`", "The text above stays as the record"):
        assert needle in note, f"the dated note does not say {needle!r}"
    assert whatif.index("PROVISIONAL row from Fri 27 Nov 2026 09:30:00 ET") < whatif.index(NOTE), "the note is not after the amendment it corrects"


# ---------------------------------------------------------------------------------------------- his words
def _transcripts() -> list[str]:
    """The session transcripts under the REAL home (the guarded test runner points ``HOME`` at a scratch folder, so ``~`` would find none)."""
    import pwd

    home = pwd.getpwuid(os.getuid()).pw_dir
    return sorted(glob.glob(os.path.join(home, ".claude", "projects", "*Trading-Bot*", "*.jsonl")))


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Every quotation of his in the entry is found in the session transcript, character for character. Skipped where the transcript is not on the
    machine (an export, another host)."""
    files = _transcripts()
    if not files:
        pytest.skip("the session transcript is not on this machine")
    for quote in WORDS:
        needle = quote.encode("utf-8")
        found = False
        for path in files:
            with open(path, "rb") as handle:
                if os.fstat(handle.fileno()).st_size == 0:
                    continue
                with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                    if mm.find(needle) != -1:
                        found = True
                        break
        assert found, f"his words {quote!r} are not in the transcript"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The ``His words`` paragraph holds exactly the five quotations of ``WORDS`` in quote marks, and every quoted sentence is one of them."""
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly")
    for quote in WORDS:
        assert f'"{quote}"' in words, f"the entry does not quote {quote!r} in full"
    quoted = re.findall(r'"([^"]{6,})"', words)
    assert quoted and all(_is_his(q) for q in quoted), f"the entry quotes words that are not in WORDS: {[q for q in quoted if not _is_his(q)]}"


def test_the_entry_said_a_reading_was_his_word():
    """The readings are the coordinator's and the builder's and are said so; none is put in quotation marks."""
    entry = _entry()
    readings = _section(entry, "**Readings, said plainly", "**What was wrong.**")
    assert "not his words" in readings, "the readings do not say they are not his words"
    stray = [q for q in re.findall(r'"([^"]+)"', readings) if not _is_his(q)]
    assert not stray, f"a reading puts words in quotation marks that are not his: {stray}"
    for needle in ("(1)", "(11)", "less loses", "is still his", "stop tester", "30 independent windows AND 15 clean sessions", "Mon 30 Nov"):
        assert needle in readings, f"the readings do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the entry holds to the code
def test_the_entry_stated_a_constant_the_code_does_not_hold():
    entry = _entry()
    ea = _module("tbot.research.evening_arms")
    bi = _module("tbot.ops.build_id")
    assert ea.LOOKS == (30, 60) and "first 30 and the first 60 windows" in entry and "15 clean sessions" in entry
    assert ea.MIN_CLEAN_SESSIONS == 15 and dt.date(2026, 11, 30) == ea.FIRST_COUNTED_DAY and ea.ALPHA == 0.025 and "alpha 0.025" in entry
    assert len(ea.FAMILY) == 3 and set(ea.FAMILY) == {"P2", "CUTOFF", "P4"} and "K = 3 (P2, CUTOFF, P4)" in entry
    assert ea.CUTOFF_MINUTES == 20.0 and "open plus 20 minutes" in entry
    assert ea.P2_DIAL_KEYS == ("long_term_stop_second_reading",) and "`long_term_stop_second_reading`" in entry
    assert ea.P2_HARD_KEY == "long_term_stop_hard_fraction" and "`long_term_stop_hard_fraction`" in entry and ea.P2_HARD_FRACTION == 0.15
    assert ea.CUTOFF_DIAL_KEYS == ("long_term_first_entry_min",) and ea.CUTOFF_OFF_VALUE == 1.0 and "`long_term_first_entry_min`" in entry
    assert ea.CUTOFF_RULE_CODE == "R23" and "`R23`" in entry and "130 s" in entry and ea.NEXT_FILL_MAX_GAP_S == 130.0
    assert bi.FINGERPRINT_HEX == 12 and bi.COMMIT_HEX == 8 and "first 12 hex" in entry and "`; build <8 hex> code <12 hex>`" in entry
    assert bi.BUILD_LINE_ENABLED is True and "`BUILD_LINE_ENABLED = False`" in entry


def test_the_entry_counted_the_change_rows_wrongly():
    pc = _module("tbot.research.paper_changes")
    assert len(pc.PAPER_CHANGES) == 10 and "ten rows" in _entry()
    for change_id in pc.PAPER_CHANGES:
        assert change_id.id.split("+")[0] in _entry(), f"the entry does not name the change {change_id.id}"


def test_the_entry_gave_a_figure_the_fixture_does_not_hold():
    """The reproduction against the stop tester: the entry's four totals are the fixture's, and his target's interval is what the exact method gives."""
    import json

    fixture = json.loads((ROOT / "tests" / "fixtures" / "evening_arms_2026_11_27.json").read_text())
    totals = fixture["tester_totals"]
    entry = _entry()
    assert (totals["plain10"]["net"], totals["plain15"]["net"], totals["plain20"]["net"], totals["his_2readings"]["net"]) == (-95.0, -10.0, -45.0, 35.0)
    for needle in ("plain 10% -$95", "plain 15% -$10", "plain 20% -$45", "+$35"):
        assert needle in entry, f"the entry does not give {needle!r}"
    tr = _module("tbot.research.target_record")
    low, high = tr.clopper_pearson(2, 6)
    assert round(100 * low) == 4 and round(100 * high) == 78 and "2 of 6" in entry and "4% to 78%" in entry


def test_the_entry_claimed_a_second_bot_loaded_module():
    """Only ``tbot.ops.build_id`` is loaded by the bot: exactly one module of ``src`` imports it (``app.py``), and no other new module is imported by
    anything outside ``tbot.research`` and the review script."""
    importers = []
    for path in (ROOT / "src" / "tbot").rglob("*.py"):
        text = path.read_text()
        if re.search(r"^\s*(from|import)\s+tbot\.ops\.build_id\b|^\s*from\s+tbot\.ops\s+import\s+build_id\b", text, re.M):
            importers.append(path.relative_to(ROOT).as_posix())
    assert importers == ["src/tbot/app.py"], importers
    for name in ("evening_arms", "paper_changes", "change_response", "target_record", "cycle_spots"):
        users = [p.relative_to(ROOT).as_posix() for p in (ROOT / "src" / "tbot").rglob("*.py")
                 if re.search(rf"\btbot\.research\.{name}\b|from tbot\.research import [^\n]*\b{name}\b", p.read_text()) and p.name != f"{name}.py"]
        assert all(u.startswith("src/tbot/research/") for u in users), (name, users)
    assert "Only one part is loaded by the bot" in _entry()


def test_the_entry_said_the_order_sites_moved():
    engine, app = (ROOT / "src/tbot/engine.py").read_text(), (ROOT / "src/tbot/app.py").read_text()
    assert (engine.count("broker.submit("), engine.count("OrderIntent(")) == (3, 2)
    assert (app.count("broker.submit("), app.count("OrderIntent(")) == (0, 4)
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in _entry()


def test_the_entry_claimed_a_pin_or_a_setting_the_code_does_not_have():
    entry = _entry()
    paragraph = _section(entry, "**Not locked to paper in code, said plainly.**", "**Gates, said plainly.**")
    assert "No setting, no `TBOT_*` variable, no pin and no profile check" in paragraph and "No new `DEFAULTS` key" in paragraph
    from tbot import config

    for key in ("evening_arms_enabled", "evening_table_enabled", "build_line_enabled", "paper_changes_enabled"):
        assert key not in config.DEFAULTS, f"{key} is a DEFAULTS key: the entry says this build adds none"


# ---------------------------------------------------------------------------------------------- the entry's lists
def test_the_entry_named_a_test_or_a_file_that_does_not_exist():
    entry = _entry()
    files = _section(entry, "Files:", "Tests named after the mistake:")
    for path in re.findall(r"`((?:src|tests|scripts|docs)/[^`]+)`", files):
        if path.endswith("test_evening_arms_claude_md_entry.py") or "docs/audit" in path:
            continue
        assert (ROOT / path).exists(), f"the entry names {path}, which is not in the tree"
    tests = entry[entry.index("Tests named after the mistake:"):]
    names = set(re.findall(r"`(test_\w+)`", tests))
    assert len(names) >= 90, f"the entry names {len(names)} tests"
    known: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        known |= set(re.findall(r"^def (test_\w+)", path.read_text(), re.M))
    missing = sorted(names - known)
    assert not missing, f"the entry names tests that do not exist: {missing}"


def test_the_entry_missed_a_test_of_the_build():
    """Every test function of the build's own test files is named in the entry."""
    entry = _entry()
    for name in ("test_build_id", "test_paper_changes", "test_evening_arms_replay", "test_evening_before_after", "test_evening_arms_script",
                 "test_evening_target_record", "test_evening_arms_cannot_reach_the_live_desk"):
        for func in re.findall(r"^def (test_\w+)", (ROOT / "tests" / f"{name}.py").read_text(), re.M):
            assert f"`{func}`" in entry, f"{name}.py::{func} is not named in the entry"


def test_the_entry_left_a_placeholder_or_a_verdict_nobody_gave():
    raw = _raw()
    for marker in ("{{", "}}", "TODO", "TBD", "XXX"):
        assert marker not in raw, f"the entry holds {marker!r}"
    gates = _section(_entry(), "**Gates, said plainly.**", "**Rollback.**")
    assert "VERIFIED" not in gates and "MERGE AFTER FIXES" not in gates, "the gates paragraph claims a verdict that nobody has given"
    for needle in ("Not run by the builder", "independent verifier", "full suite"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"


def test_the_entry_left_out_a_part_of_its_form():
    entry = _entry()
    for part in ("**His words", "**Readings, said plainly", "**What was wrong.**", "**What changes.**", "**What the real ledger says", "**Not claimed.**",
                 "**Not locked to paper in code, said plainly.**", "**Gates, said plainly.**", "**Rollback.**", "**Deployment.**", "Files:",
                 "Tests named after the mistake:"):
        assert part in entry, f"the entry has no {part}"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    env = _clean_env()
    env["GIT_CEILING_DIRECTORIES"] = str(pathlib.Path(cwd).resolve().parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env, check=False)


def _order() -> list[str]:
    entry = _entry()
    paragraph = _section(entry, "**Rollback.**", "**Deployment.**")
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the entry states no `git revert --no-commit ...` order"
    assert "`git log --oneline -- tests/test_evening_arms_claude_md_entry.py`" in paragraph
    return found.group(1).split()


def test_the_entry_named_a_commit_that_does_not_exist():
    shas = _order()
    assert tuple(shas) == CODE_COMMITS, f"the entry's order {shas} is not the commits of the build {CODE_COMMITS}"
    assert len(shas) == len(set(shas)) >= 8
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


def test_a_commit_of_the_build_was_left_out_of_the_order():
    """The order names EVERY commit between the base and the commit that last edited this test, nothing more."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    last = _git(ROOT, "log", "-1", "--format=%H", "--", ENTRY_TEST).stdout.strip()
    assert last, f"git knows no commit that edited {ENTRY_TEST}"
    listed = _git(ROOT, "rev-list", "--no-merges", f"{BASE}..{last}^").stdout.split()
    assert {s[:8] for s in listed} == set(shas), f"the order and the history of the build differ: {sorted({s[:8] for s in listed} ^ set(shas))}"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the module
    docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards, with nothing
    left behind. A sha that is not a commit FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", "--", ENTRY_TEST)
    assert last.returncode == 0 and last.stdout.strip(), f"git knows no commit that edited {ENTRY_TEST}: commit this test before running it"
    entry_commit = last.stdout.strip()
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit).returncode == 0, f"could not check out {entry_commit} in the clone"
    done = _git(clone, "revert", "--no-commit", entry_commit, *shas)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
    assert not (clone / "src/tbot/ops/build_id.py").exists() and not (clone / "src/tbot/research/evening_arms.py").exists()


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order test must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test_the_stated_revert_order_did_not_apply")
    calls = [[a.value if isinstance(a, ast.Constant) else None for a in c.args[1:]]
             for c in ast.walk(func) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_git"]
    assert ["log", "-1", "--format=%H", "--", None] in calls, "the order is not applied at the commit that last edited this test"
    assert ["checkout", "--detach", "-q", None] in calls
    assert not [c for c in calls if "HEAD" in c], "the order was tried at HEAD"


def test_the_stated_order_was_not_newest_first():
    """Each commit in the stated order is an ancestor of the one before it, so a revert in that order never meets a later edit of the same lines first.
    Held to git (skipped with no ``.git``)."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for newer, older in itertools.pairwise(shas):
        assert _git(ROOT, "merge-base", "--is-ancestor", older, newer).returncode == 0, f"{older} is not an ancestor of {newer}: the order is not newest first"
