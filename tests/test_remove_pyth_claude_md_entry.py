"""The CLAUDE.md entry of P1 (the removal of the Pyth standby price source, 26 Nov 2026), held to the code, the repository and the transcript.

The entry is "The Pyth standby price source was removed: the bot asks nobody for a TSLA price it cannot read (P1, 26 Nov 2026)", filed in section 2 right
after the S1 entry. Beside it stand a dated note on the N13 entry (the one that said the Pyth switch was "his to write") and, inside the S1 entry, the
dated note of the S1 verifier's N1. These tests read text. They keep an edit from putting a paraphrase in his mouth, tie each claim about a file, a test,
a count, a key and a rollback to the tree, and keep the dated notes where the older entries can be found. Each test is named after the mistake it
prevents.

**Join-safe by construction** (the pattern of ``tests/test_remove_spy_qqq_claude_md_entry.py``). Other items' entries land beside this one at the join. So
(1) the entry's text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the
stated revert order is APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this
file>``), never at HEAD; and (3) a sha that is not a commit FAILS when a ``.git`` exists (a skip is for an export with no git at all).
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
ENTRY_TEST = "tests/test_remove_pyth_claude_md_entry.py"
LEAD = "- **The Pyth standby price source was removed: the bot asks nobody for a TSLA price it cannot read (P1, 26 Nov 2026)"
S1 = "- **The SPY and QQQ market lane was removed: every data request the bot makes is for Tesla (S1, 25 Nov 2026)"
N13 = "- **MACD/RSI watcher, 20 Nov 2026: SPY and QQQ removed (N13) and a wall on its bars request (N3b);"
BASE = "b1c52a8e"
"""The live ``base_tsla`` this build was made on: the head of S1, which went live on Thu 26 Nov 2026 at 14:31 ET."""
CODE_COMMITS = ("154fec52", "3c090bf0", "ee839b45", "caa5bd80", "9e34ad25", "82d6441b", "e6851a4a", "c4205573", "23c33563", "0c5bc249", "754336ac", "199a4479")
"""The commits of this build that are not the entry, newest first. The commit that adds this entry and its test comes before them."""
TESTS_FILE = "tests/test_pyth_is_gone.py"

# His words, as he typed them, with the Eastern time the transcript gives each. The second and fourth are queued messages (typed while a turn ran).
WORDS = (
    ("2026-11-26 11:42:07", "it is takung in requests if we are not using it we dotn need it."),
    ("2026-11-26 12:59:43", "remove it. add to the build plan do detailed research and make sure 100% sure and you find all gaps and remove it"),
    ("2026-11-26 12:59:55", "i wnat everything to be removed"),
    ("2026-11-26 14:16:20", "So if you're okay, just follow the regular process what we follow every day. Do research, find 100% sure, find all the "
                            "gaps, then start implementation. Safe merge."),
)
S1_WORDS = ("2026-11-26 13:03:05", "remove spy and qqq no matter what")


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


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 2 (data honesty), after the S1 entry it follows and before the model boundary: the only position that survives other entries
    landing beside it."""
    at = CLAUDE.index
    assert at("## 2. Data honesty") < at(S1) < at(LEAD) < at("## 3. The model boundary")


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


def test_a_dated_note_was_filed_outside_the_entry_it_amends():
    """The note on the N13 entry stands INSIDE that entry, after S1's note (before the next top-level bullet), and says what no longer holds. The
    S1 entry holds its own dated note (the verifier's N1, with his 13:03:05 ET words)."""
    begin, end = _bounds(CLAUDE, N13)
    text = CLAUDE[begin:end]
    s1_note = text.index("*Amended 25 Nov 2026 (S1;")
    marker = "*Amended 26 Nov 2026 (P1;"
    assert marker in text and text.index(marker) > s1_note, "the P1 note is not after S1's note on the N13 entry"
    note = _flat(text[text.index(marker):])
    for needle in ("N14 (the dead pyth source) has no entry here", "`TBOT_STANDBY_PYTH=0` is his to write (plan decision Q1)", "no longer holds",
                   "IGNORED", "The text above stays as the record of 20 Nov."):
        assert needle in note, f"the note on the N13 entry does not say {needle!r}"
    s1_begin, s1_end = _bounds(CLAUDE, S1)
    assert "*Amended 26 Nov 2026 (P1;" in CLAUDE[s1_begin:s1_end], "the verifier's N1 note is not inside the S1 entry"
    assert CLAUDE[s1_begin:s1_end].count("remove spy and qqq no matter what") == 1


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
    """The text of a message of his: one typed between turns (a ``user`` record), or one typed while a turn runs (a ``queue-operation`` ``enqueue``
    and an ``attachment`` of type ``queued_command``)."""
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
    """True when a message of his holds ``words`` and its Eastern time is ``stamp``. A record that merely QUOTES his words (the coordinator's relay
    of them, an agent's report) has another time and does not count."""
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


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation of his in the entry (and in the N1 note on the S1 entry) is in a message of his, at the time the entry gives (Eastern). A
    paraphrase inside quote marks reached this file as his words more than once (RULES-6). Skipped where the session transcript is not on the machine
    (set TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    missing = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in (*WORDS, S1_WORDS):
            if not _found_in_transcript(mm, words, stamp):
                missing.append((stamp, words[:60]))
    assert not missing, f"a message of his is not in the transcript at the time the entry gives: {missing}"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The entry quotes his four messages as he typed them, at the time he typed them, and quotes nothing else as his: every timed quotation in it is
    one of the four. The 12:59:55 ET and 14:16:20 ET messages were sent while a turn ran, and the entry says so."""
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly.**")
    for stamp, text in WORDS:
        assert f"{stamp[11:]} ET" in words and f'"{text}"' in words, f"his words of {stamp[11:]} ET are not in the entry as he typed them"
    quoted = re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,160}: "', entry)
    assert sorted(quoted) == sorted(stamp[11:] for stamp, _ in WORDS), quoted
    assert words.count("while a turn ran") >= 2 and "Thu 26 Nov 2026" in words


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: "everything" is read as Pyth and S1 and NOT as every other request source (his 11:42:07 ET words make that list a
    matter for his word, source by source); the brief's defaults answered its open questions; the entry says what each reading covers."""
    entry = _entry()
    readings = _section(entry, "**Readings, said plainly.**", "**What was measured")
    for needle in ("is read as", "remove it", "everything", "S1", "SEPARATE list for his word", "source by source", "nothing beyond Pyth is removed",
                   "Q1", "never written", "the brief's defaults", "not by him", "his action"):
        assert needle in readings, f"the readings do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the code and the tree
def _files_line() -> str:
    entry = _entry()
    return entry[entry.rindex("Files:"):]


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of this build, none is listed twice, every test the new file defines is
    listed, and every file in the Files line is on the tree."""
    entry = _entry()
    tail = entry[entry.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) >= 24, names
    assert len(names) == len(set(names)), "a test name is listed twice"
    files = ("test_pyth_is_gone.py", "test_remove_pyth_claude_md_entry.py", "test_macd_rsi_watch_wiring.py", "test_measure_webull_chain.py")
    corpus = " ".join((ROOT / "tests" / n).read_text() for n in files)
    for name in names:
        assert f"def {name}(" in corpus, f"{name} is not a test of this build"
    defined = set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / TESTS_FILE).read_text(), re.M))
    assert len(defined) == 20, sorted(defined)
    assert defined <= set(names), f"the entry leaves out tests of the removal: {sorted(defined - set(names))}"
    listed = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/.]+\.(?:py|json))`", _files_line())
    assert len(listed) >= 8, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel


def test_the_entry_called_a_deleted_file_a_file_that_stays():
    """The entry lists what is deleted and what stays. A deleted file must be gone; a file said to stay must be there, and the removed-names list
    holds exactly the deleted files."""
    entry = _entry()
    deleted = entry[entry.index("Deleted: "):entry.index("Changed: ")]
    gone = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py)`", deleted)
    assert gone == ["tests/test_pyth_spot.py", "tests/test_pyth_stamp_out_of_range.py"], gone
    for rel in gone:
        assert not (ROOT / rel).exists(), f"{rel} is said to be deleted and is on the tree"
    stays = _section(entry, "**What stays, and why.**", "**Not claimed.**")
    kept = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py)`", stays)
    assert len(kept) >= 3, kept
    for rel in kept:
        assert (ROOT / rel).exists(), f"{rel} is said to stay and is not on the tree"
    listed = json.loads((ROOT / "tests" / "fixtures" / "removed_with_pyth.json").read_text())
    assert listed["files"] == gone and f"{len(listed['tests'])} test names" in entry


def test_the_entry_claimed_a_key_the_config_does_not_have():
    """The entry says the settings key stays at 120.0 with its ``TBOT_*`` name, that eight registered rules froze it, and that nothing reads the Pyth
    names. Hold it to the code."""
    entry = _entry()
    for needle in ("`spot_poll_min_interval_s`", "120.0", "eight registered rule files", "`FrozenConfig` raises", "`MAX_STOCK_PRINT_REALTIME_AGE_S`",
                   "30.0 s", "30.001 s", "`TBOT_STANDBY_PYTH`", "`PYTH_API_KEY`"):
        assert needle in entry, f"the entry does not say {needle!r}"
    from tbot.config import DEFAULTS, ENV_OVERRIDES

    assert DEFAULTS["spot_poll_min_interval_s"] == 120.0 and ENV_OVERRIDES["TBOT_SPOT_POLL_MIN_INTERVAL_S"] == "spot_poll_min_interval_s"
    import tbot.data.webull_chain as wc

    assert wc.MAX_STOCK_PRINT_REALTIME_AGE_S == 30.0
    fixtures = ROOT / "tests" / "fixtures" / "registered_rules_25_nov"
    assert len(list(fixtures.glob("*.json"))) == 8
    spot = ast.parse((ROOT / "src" / "tbot" / "data" / "spot.py").read_text())
    kept = {n.name for n in spot.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))}
    assert kept == {"SpotReading", "RotatingSpot"}, kept


def test_the_entry_counted_the_new_tests_wrongly():
    """The entry says the new file holds 20 test functions (30 items with their parameters) and that 19 of the 30 failed on ``b1c52a8e``."""
    entry = _entry()
    text = (ROOT / TESTS_FILE).read_text()
    assert len(re.findall(r"^def test_", text, re.M)) == 20
    for needle in ("20 test functions", "30 items", "19 of the 30"):
        assert needle in entry, f"the entry does not say {needle!r}"


def test_the_entry_said_the_gates_it_did_not_run_as_run():
    """The builder ran its own mutants and the guard family; it did not run the adversarial review, the independent verifier or the full suite. The
    entry says so, claims no verdict, and says that nothing ran against the live bot, the vendor or the data folder."""
    entry = _entry()
    gates = _section(entry, "**Gates, said plainly.**", "**Rollback.**")
    for needle in ("Not run by the builder", "adversarial review", "independent verifier", "full suite", "mutants", "Nothing ran against"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"
    assert "VERIFIED" not in gates and "MERGE AFTER FIXES" not in gates, "the entry claims a verdict that nobody has given"


def test_the_entry_lead_said_paper_only_for_a_removal_that_applies_on_every_profile():
    """The removal has no switch and no profile test: the code is gone on every profile. The lead must not say "paper account only"."""
    lead = _entry()[:_entry().index("**His words")]
    assert "paper account only" not in lead.lower(), "the lead says paper account only for a change that applies on every profile"
    assert "it applies on every profile" in lead and "not locked to paper in code" in lead


def test_the_go_live_checks_left_out_a_check_of_the_brief():
    """The brief's section 6.7 lists eight checks after the restart. The entry lists the same eight, in the same order."""
    entry = _entry()
    checks = _section(entry, "**Go-live checks", "**Files and tests.**")
    for number in range(1, 9):
        assert f"({number})" in checks, f"the go-live checks do not hold ({number})"
    for needle in ("hermes.pyth.network", "pyth returned", "IGNORED", "standby_stockanalysis", "spot:", "live, 1 source, not cross-checked",
                   "capability", "marks not corrected"):
        assert needle in checks, f"the go-live checks do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(), check=False)


def _order() -> list[str]:
    entry = _entry()
    paragraph = _section(entry, "**Rollback.**", "**Deployment.**")
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the entry states no `git revert --no-commit ...` order"
    assert "`git log --oneline -- tests/test_remove_pyth_claude_md_entry.py`" in paragraph
    return found.group(1).split()


def test_the_entry_named_a_commit_that_does_not_exist():
    shas = _order()
    assert tuple(shas) == CODE_COMMITS, f"the entry's order {shas} is not the commits of the build {CODE_COMMITS}"
    assert len(shas) == len(set(shas)) >= 6
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the module
    docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards (the head of
    S1, ``b1c52a8e``), with nothing left behind, the Pyth client back in ``spot.py`` and the two deleted test files back. A sha that is not a commit
    FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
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
    for path in ("tests/test_pyth_spot.py", "tests/test_pyth_stamp_out_of_range.py"):
        assert (clone / path).exists(), f"{path} did not come back with the revert order"
    assert "class PythSpotClient" in (clone / "src/tbot/data/spot.py").read_text()
    assert not (clone / ENTRY_TEST).exists() and not (clone / TESTS_FILE).exists()


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order test must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test_the_stated_revert_order_did_not_apply")
    calls = [[a.value if isinstance(a, ast.Constant) else None for a in c.args[1:]]
             for c in ast.walk(func) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_git"]
    assert ["log", "-1", "--format=%H", "--", None] in calls, "the order is not applied at the commit that last edited this test"
    assert ["checkout", "--detach", "-q", None] in calls
    assert not [c for c in calls if "HEAD" in c], "the order was tried at HEAD"


def test_the_rollback_said_a_revert_brings_pyth_back_to_a_feed_that_answers():
    """A rollback brings back requests that answer 403, so the entry says to do it only for a defect found in P1, that S1 comes out after P1 and not
    before, and that no settings row is involved."""
    entry = _entry()
    paragraph = _section(entry, "**Rollback.**", "**Deployment.**")
    for needle in ("No settings row", "answer 403", "only for a defect found in P1", "take P1 out first", "S1", "paid plan"):
        assert needle in paragraph, f"the rollback paragraph does not say {needle!r}"
