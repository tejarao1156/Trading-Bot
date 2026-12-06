"""The CLAUDE.md entry of the decision-rows module (DECISION-ROWS, step S1a of plan row 31, 25 Nov 2026), held to this file's own convention.

CLAUDE.md says every dated entry carries the operator's words (or says he gave none), the readings, what is not claimed, the reason there
is no pin, the rollback and the files, and that a quotation of his must be his words and not a paraphrase. These tests read the entry back.
Each is named after the mistake it prevents.

JOIN-SAFE. Other items' entries and commits land beside this one at the join, so (1) the entry's text ends at the first following top-level
bullet, whatever it is called, never at a fixed next heading, and (2) the revert order is applied at the commit that last edited THIS file
(`git log -1 --format=%H -- <this file>`), where the tree is the base plus this branch's own commits, never at HEAD. A commit the entry names
that is not in the history FAILS the test whenever a `.git` exists; the test skips only where there is no git at all.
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

from tests._model_layer_removed import exists_or_removed, removed_test

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
THIS = "tests/test_decision_rows_claude_md_entry.py"
ORDER_AT = "d52d08db"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = "- **Rows, decisions and windows, counted apart: one row is not one decision (DECISION-ROWS"
BASE = "20529576"
"""The live `base_tsla` this branch was built from (the wave-5 go-live record). `src`, `scripts` and `tests` equal it once the order is applied."""
ET = ZoneInfo("America/New_York")

QUOTES = {
    "the rule of research": ("If you're picking something, we have to make sure you're 100% sure on what you're trying to fix, and you have to find "
                             "all the gaps before you start fixing it.", "2026-11-24 22:17:29"),
    "the morning": ("Okay, can you try completing by tomorrow morning and can you do that by tomorrow morning? So once I plug in, you can run "
                    "on full agent, so that by morning you can validate, verify and everything, and can get it done by tomorrow morning "
                    "before the market opens.", "2026-11-24 23:45:44"),
    "merge and validate": ("once all done merge and validate eedn to end befor emarket opens andv once market opens validate end to end all "
                           "featuresa re working or not. if not fix merge and safe restart", "2026-11-25 01:43:41"),
    "auto approve": ("i am sleeping auto intelligently approve items and complete by tmw mng", "2026-11-25 01:47:18"),
}


def _flat(text: str) -> str:
    return " ".join(text.split())


def entry_in(text: str, lead: str = LEAD) -> str:
    """The entry that starts with ``lead``, up to the first following top-level bullet (or heading, or rule): whatever lands beside it."""
    begin = text.index(lead)
    ends = [i for i in (text.find("\n- **", begin + 1), text.find("\n## ", begin + 1), text.find("\n---", begin + 1)) if i != -1]
    return _flat(text[begin:min(ends) if ends else len(text)])


def _entry() -> str:
    return entry_in(CLAUDE)


def _has_git() -> bool:
    return (ROOT / ".git").exists()


def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=300, env=_clean_env(), check=False)


# ------------------------------------------------------------------------------------------------ where it sits, what it holds
def test_the_entry_was_not_in_section_5():
    assert CLAUDE.count(LEAD) == 1
    assert CLAUDE.index("## 5. Learning integrity") < CLAUDE.index(LEAD) < CLAUDE.index("## 6. Failure and resilience")


def test_the_entry_text_ended_at_a_fixed_next_entry_heading():
    """The range is the first following top-level bullet, whatever it is called: an entry that another item lands beside it must not
    be swallowed or cut."""
    lead = "- **A first entry, the one under test"
    text = f"intro\n\n{lead} (X).** one two three.\n\n  indented paragraph.\n\n- **Another item's entry (Y).** four five.\n\n- **A third.** six."
    got = entry_in(text, lead)
    assert got.endswith("indented paragraph.") and "Another item's entry" not in got and "four five" not in got
    # a heading or the rule between sections also ends it, when no bullet follows
    assert entry_in(f"{lead} (X).** one.\n\n---\n\n## 6. Next\n\n- **First of six.** two", lead).endswith("one.")
    # and the real entry has no top-level bullet inside it that would end it early: its last words are in the range
    real = _entry()
    assert "Rollback" in real and real.rstrip().endswith("`test_the_59_rows_with_a_move_and_no_stored_sentence_were_not_in_the_figure`.")


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    text = _entry()
    for name, (words, _stamp) in QUOTES.items():
        assert f'"{words}"' in text, name
    for needle in ("24 Nov 2026, 22:17:29 ET", "23:45:44 ET", "25 Nov 2026, 01:43:41 ET", "01:47:18 ET"):
        assert needle in text, needle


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
    """A message of his: typed between turns, or sent while a turn ran (a `queue-operation` enqueue, or a `queued_command` attachment)."""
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


def _found(mm: mmap.mmap, words: str, stamp: str) -> bool:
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
            is_message = (b'"type":"user"' in head or b'"type":"queue-operation"' in head
                          or b'"queued_command"' in mm[start:min(end, start + 20000)])
            if is_message:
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
    """Each quotation is in a message of his, at the Eastern time given (a paraphrase inside quote marks reached this file as his words
    more than once: RULES-6). Skips only where the session transcript is not on the machine."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        wrong = [name for name, (words, stamp) in QUOTES.items() if not _found(mm, words, stamp)]
    assert not wrong, f"not in the transcript at the stated Eastern time: {wrong}"


def test_the_entry_left_out_his_words_the_readings_or_what_he_has_not_decided():
    text = _entry()
    for needle in ("found no words of his about this feature", "Readings, said plainly", "names no item and no setting",
                   "What DOES wait for his word", "step S3", "Neither is decided, neither is built, and no learner reads this module",
                   "S1b, S2, S3, S4 and the steps after them (S5 to S8) are NOT built"):
        assert needle in text, needle


def test_the_entry_left_out_a_part_the_file_demands():
    text = _entry()
    for needle in ("Not claimed", "Not locked to paper in code, said plainly", "Rollback", "Files:", "Tests named after the mistake",
                   "nothing to clear at deployment", "Not passed, said plainly", "an independent verifier", "Not wired",
                   "has no setting, no pin and no profile check"):
        assert needle in text, needle


def test_the_entry_promised_profit_or_an_edge():
    text = _entry()
    assert "Any edge: these are counts." in text
    assert not re.search(r"\b(will|should|would) (make|earn|profit|win)", text)


def test_the_entry_named_the_wrong_evidence_for_the_feature():
    text = _entry()
    for needle in ("856 rows (850 graded)", "67 decisions (64 graded)", "12.78 rows to a decision", "40 independent windows",
                   "(41 if the 6 ungraded rows were swept)", "21 over the graded decision rows", "6 rows are 4 signal bars",
                   "5 rows, 3 bars, 2 windows and 2", "the 84 rows after it are the cap's", "the 59 rows of 11 and 12 Nov",
                   "hindsight", "lower bound", "a read-only backup of the live ledger taken on Wed 25 Nov 2026 at 01:55 ET"):
        assert needle in text, needle


def _named_paths(text: str) -> set[str]:
    return set(re.findall(r"`((?:src|tests|scripts)/[A-Za-z0-9_@./-]+)`", text))


def test_the_entry_named_a_file_that_does_not_exist():
    paths = _named_paths(_entry())
    assert len(paths) >= 5, paths
    missing = sorted(p for p in paths if not exists_or_removed(ROOT, p))   # G0 of the 5 Dec 2026 removal (R-F (2)): a path on the removed-names list may be absent
    assert missing == [], missing


def test_the_entry_named_a_test_that_does_not_exist():
    text = _entry()
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", text))
    assert len(names) >= 30, len(names)
    haystack = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py"))
    missing = sorted(n for n in names if f"def {n}(" not in haystack and not removed_test(n))
    assert missing == [], missing
    if not (ROOT / "tests" / "test_decision_rows.py").exists():
        assert exists_or_removed(ROOT, "tests/test_decision_rows.py"), "tests/test_decision_rows.py is gone and is not on the removed-names list"
        return                                         # the module's own test file was removed with its module (G9/G10): there is nothing left to hold the entry to
    in_file = (ROOT / "tests" / "test_decision_rows.py").read_text(encoding="utf-8")
    not_listed = sorted(n for n in re.findall(r"^def (test_[a-z0-9_]+)\(", in_file, flags=re.M) if n not in names
                        and n not in {"test_the_code_under_test_is_this_checkout", "test_the_ten_sessions_fixture_is_the_ledger_it_says_it_is"})
    assert not_listed == [], f"a test of the module that the entry does not name: {not_listed}"


# ------------------------------------------------------------------------------------------------ the rollback
def _rollback_commits() -> list[str]:
    text = _entry()
    section = text[text.index("**Rollback.**"):text.index("Files:")]
    revert = re.search(r"`git revert --no-commit ([0-9a-f ]+)`", section)
    assert revert, section
    return revert.group(1).split()


def test_the_rollback_named_a_commit_that_is_not_in_the_history():
    shas = _rollback_commits()
    assert len(shas) == 5 and all(re.fullmatch(r"[0-9a-f]{8}", s) for s in shas), shas
    if not _has_git():
        pytest.skip("no .git here (an export): the history cannot be asked")
    for sha in [*shas, BASE]:
        assert _git(ROOT, "cat-file", "-t", sha).stdout.strip() == "commit", f"{sha} is not a commit of this repository"


def test_the_stated_revert_order_did_not_apply_at_the_last_commit_that_edited_the_entry_test(tmp_path):
    """The order is applied on a clean clone at the commit that last edited THIS file (the tree there is the base plus this branch's own
    commits), not at HEAD, where the join's other commits sit. Afterwards `src`, `scripts` and `tests` equal the base, except this file."""
    if not _has_git():
        pytest.skip("no .git here (an export): the order cannot be applied")
    where = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", THIS).stdout.strip()
    assert where.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {THIS} (a .git exists, so this is a failure)"
    clone = tmp_path / "clone"
    made = subprocess.run(["git", "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone)], capture_output=True, text=True,
                          timeout=300, env=_clean_env(), check=False)
    assert made.returncode == 0, made.stderr[:200]
    assert _git(clone, "checkout", "--detach", "-q", where).returncode == 0
    shas = _rollback_commits()
    missing = [s for s in shas if _git(clone, "cat-file", "-e", f"{s}^{{commit}}").returncode != 0]
    assert not missing, f"the entry names commits that are not in the history: {missing}"
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"the stated order did not apply at {where[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
    changed = set(_git(clone, "diff", "--name-only", BASE, "--", "src", "scripts", "tests").stdout.split())
    assert changed <= {THIS}, f"the tree is not the base's after the revert: {sorted(changed - {THIS})}"
    assert _git(clone, "diff", "--quiet", BASE, "--", "src").returncode == 0, "src is not the base's after the revert"
    assert not (clone / "src" / "tbot" / "research" / "decision_rows.py").exists()


def test_the_revert_order_was_applied_at_head_and_not_at_the_commit_that_edited_the_entry_test():
    """A guard on the guard: this file must find its commit by the pinned commit ``ORDER_AT`` (its own last edit before the 5 Dec 2026 removal, plan
    X13), and must not clone or reset at HEAD. The needles are built from pieces so that this assertion does not contain them."""
    source = pathlib.Path(__file__).read_text(encoding="utf-8")
    assert '"log", "-1", ' + '"--format=%H", ORDER_AT, "--", THIS' in source
    assert re.fullmatch(r"[0-9a-f]{8}", ORDER_AT), "the anchor is not a pinned short sha"
    assert '"checkout", "--detach", ' + '"-q", where' in source
    assert not re.search(r"""["']rev-parse["'],\s*["']HEAD["']""", source)


def test_the_entry_left_out_the_rows_replayed_as_a_chart_that_did_not_agree():
    """The figure counts the rows that have a stored move and no stored sentence (`rows_without_chart_sentence`); the entry must say what
    that count is and what it changes (59 rows; 69 decisions where 67 print), and what the review and the verifier found, so that a reader
    of the figure is not left to the module's docstring."""
    text = _entry()
    assert "rows_without_chart_sentence" in text and "59 rows" in text and "69 decisions where 67 print" in text
    assert "MERGE AFTER FIXES" in text and "VERIFIED WITH NOTES" in text and "Not fixed, said plainly" in text
