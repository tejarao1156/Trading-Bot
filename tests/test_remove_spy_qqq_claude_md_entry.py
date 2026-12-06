"""The CLAUDE.md entry of S1 (the removal of the SPY and QQQ market lane, 25 Nov 2026), held to the code, the repository and the transcript.

The entry is "The SPY and QQQ market lane was removed: every data request the bot makes is for Tesla (S1, 25 Nov 2026)", filed in section 2
right after the F16 entry it removes. Beside it stand seven dated notes on older entries (F16, N13, HELD-READ-EVERY-5S, ARMS-WHILE-REFUSED,
G4 LEARN, the half-day rehearsal and the wave-5 rollback paragraph at the top of the file). These tests read text. They keep an edit from putting
a paraphrase in his mouth, tie each claim about a file, a test, a count, a key and a rollback to the tree, and keep the dated notes where the
older entries can be found. Each test is named after the mistake it prevents.

**Join-safe by construction.** Other items' entries land beside this one at the join. So (1) the entry's text ends at the first following
top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed next-entry heading; (2) the stated revert order is APPLIED in a
throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE (``git log -1 --format=%H -- <this file>``), never at HEAD: that
commit's tree holds this build and the base and nothing of what joined later; and (3) a sha that is not a commit FAILS when a ``.git`` exists (a
skip is for an export with no git at all).
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import mmap
import os
import pathlib
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import pytest

from tests._model_layer_removed import exists_or_removed, removed_test

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
ENTRY_TEST = "tests/test_remove_spy_qqq_claude_md_entry.py"
ORDER_AT = "b1c52a8e"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = "- **The SPY and QQQ market lane was removed: every data request the bot makes is for Tesla (S1, 25 Nov 2026)"
F16 = "- **A record-only market lane: SPY and QQQ one-minute bars, one batched request a cycle (F16, 24 Nov 2026)"
N13 = "- **MACD/RSI watcher, 20 Nov 2026: SPY and QQQ removed (N13) and a wall on its bars request (N3b);"
HELD = "- **The held read keeps trying (HELD-READ-EVERY-5S, 22 Nov 2026); paper account only, and enforced.**"
ARMS = "- **The opening drive's arms (N0, L1, L2) record while the confidence gate refuses the drive (ARMS-WHILE-REFUSED, 24 Nov 2026)"
G4 = "- **Learner fixes of the 20 Nov 2026 gap hunt (G4 LEARN, built the night of 20-21 Nov)"
D12 = "- **The model layer was removed from the code and the page (D12, 25 Nov 2026)"
HALF = "- **The half-day rehearsal: every stage of a 13:00 early close on the real `Engine.tick`"
TOP = "**Amendment of 25 Nov 2026 to the wave-5 rollback order (S1)."
EVENING = "**Rollback order of the evening build of 25 Nov 2026.**"
EVENING_TREE = "d6a63a4e"
"""The night build's join head: the evening build's order leaves its tree."""
NIGHT_TREE = "20529576"
"""The live head before the night build: the night build's 18 commits, after the evening order, leave its tree."""
BASE = "58cd44ec"
"""The live ``base_tsla`` this build was made on (the go-live record of E2 and D12, 25 Nov 2026)."""
CODE_COMMITS = ("43fa964f", "c06d05de", "2e2b1328", "6a961989", "d6572adc", "aedd0b0d", "bed4eb17", "234365b5", "945aac3e", "edc4a87e", "78435200", "ec1ecd8e", "44488c94", "23609e44", "f7a2497c", "fea95976")
"""The commits of this build that are not text, newest first. The commit that adds this entry and its test comes before them."""

# His words, as he typed them, with the Eastern time the transcript gives each. The second and third were typed while a turn ran: they are
# `queued_command` attachments in the transcript at the time he typed them (the bot read them at 20:03:01 and 20:03:30). The last four are
# his answers in a dialog (`toolUseResult.answers` of the transcript).
WORDS = (
    ("2026-11-25 20:02:08", "delete we dont need any of those"),
    ("2026-11-25 20:02:51", "Add this to the build status file so that we have all the data getting it for Tesla. And just like usual, do a "
                            "research, make sure 100% confirm you find all the gaps before you start removing it."),
    ("2026-11-25 20:03:02", "and if you are removing the spy and QQQ, tell me how much good data we can get for Tesla."),
    # His four answers of Thu 26 Nov 2026 to a dialog of four questions: each is the option he chose, the text the bot gave it.
    ("2026-11-26 11:40:00", "Delete them"),
    ("2026-11-26 11:40:00", "Yes, drop them (Recommended)"),
    ("2026-11-26 11:40:00", "Delete it"),
    ("2026-11-26 11:40:00", "Yes, research it"),
    # A message typed while a turn ran: a `queued_command` attachment at the time he typed it (the bot read it at 11:42:12).
    ("2026-11-26 11:42:07", "it is takung in requests if we are not using it we dotn need it."),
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


def _words_paragraph() -> str:
    entry = _entry()
    return entry[entry.index("**His words"):entry.index("**Readings, said plainly.**")]


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 2 (data honesty), after the F16 entry it removes and before the model boundary: the only position that survives other entries
    landing beside it."""
    at = CLAUDE.index
    assert at("## 2. Data honesty") < at(F16) < at(LEAD) < at("## 3. The model boundary")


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
    """Each dated note stands INSIDE the entry it amends (before the next top-level bullet), as the file's convention says: an older entry
    is found with its amendments after it, and the old text stays as the record."""
    notes = (
        (F16, "*Removed on 25 Nov 2026 (S1;", ("The whole lane is gone", "The text above stays as the record of 24 Nov.")),
        (N13, "*Amended 25 Nov 2026 (S1;", ("no longer holds", "by default no module", "`scripts/webull_stream_probe.py --symbol`",
                                            "`scripts/backfill_opening_drive.py --symbol`", "`TBOT_SYMBOL`",
                                            "The text above stays as the record of 20 and 24 Nov.")),
        (HELD, "*Amended 25 Nov 2026 (S1;", ("EIGHT SDK calls again", "The text above stays as the record of 22 Nov.")),
        (ARMS, "*Amended 25 Nov 2026 (S1;", ("take S1 out first", "`31e5c537`")),
        (G4, "*Amended 25 Nov 2026 (S1;", ("cannot be made", "0 of 8")),
        (HALF, "*Amended 25 Nov 2026 (S1;", ("13 readers", "169 reader cells", "The text above stays as the record of 25 Nov.")),
        (D12, "*Amended 25 Nov 2026 (S1;", ("208", "207", "`TBOT_MARKET_READING_ENABLED`", "their `env` is empty", "The text above stays as the record of 25 Nov.")),
    )
    for lead, marker, needles in notes:
        begin, end = _bounds(CLAUDE, lead)
        text = CLAUDE[begin:end]
        assert marker in text, f"the dated note {marker!r} is not inside the entry {lead[:50]!r}"
        note = _flat(text[text.index(marker):])
        for needle in needles:
            assert needle in note, f"the note in {lead[:50]!r} does not say {needle!r}"
    top = CLAUDE.index(TOP)
    evening = CLAUDE.index(EVENING)
    assert CLAUDE.index("**Rollback order of the night build.**") < evening < top < CLAUDE.index("## 1. Time and dates"), (
        "the evening-build paragraph or the S1 amendment is misfiled: the order is the night build, the evening build, S1")
    paragraph = _flat(CLAUDE[top:CLAUDE.index("\n\n", top)])
    for needle in ("`31e5c537`", "take S1 out first", "conflicts", "its order is in its entry", "then the evening build", "`d6a63a4e`",
                   "`58cd44ec`", "then the night build", "That was false"):
        assert needle in paragraph, f"the top paragraph does not say {needle!r}"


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


def _answers_of(record: dict) -> dict | None:
    """His answers to a dialog, `{question: answer}`, or None: a `toolUseResult` is a string for many tools, so it is checked."""
    result = record.get("toolUseResult") if record.get("type") == "user" else None
    answers = result.get("answers") if isinstance(result, dict) else None
    return answers if isinstance(answers, dict) and answers else None


def _message_text(record: dict) -> str | None:
    """The text of a message of his, or None for any other record: one typed between turns (a `user` record), his answer to a question the
    bot put to him (a `user` record whose `toolUseResult` holds `answers`), or one typed while a turn runs (a `queue-operation` `enqueue`, and
    an `attachment` of type `queued_command`)."""
    kind = record.get("type")
    answers = _answers_of(record)
    if answers:
        return "\n".join(str(v) for v in answers.values())     # his typed answer to a question the bot put to him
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
                answers = _answers_of(record)
                if answers:
                    held = words in [str(v) for v in answers.values()]     # a dialog answer is the whole answer, never a part of a longer text
                else:
                    held = text is not None and words in text
                if held and when:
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


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The entry quotes his three messages of 25 Nov 2026 and his four dialog answers of 26 Nov 2026 as he typed them, at the time he typed them,
    and quotes nothing else as his: every timed quotation in it is one of the three, and the answers come under one time. The second and third
    messages were typed while a turn ran, and the entry says so."""
    words = _words_paragraph()
    for stamp, text in WORDS:
        assert f'{stamp[11:]} ET' in words and f'"{text}"' in words, f"his words of {stamp[11:]} ET are not in the entry as he typed them"
    quoted = re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,160}: "', _entry())
    assert sorted(quoted) == sorted({stamp[11:] for stamp, _ in WORDS}), quoted
    assert "11:40:00 ET" in words and "26 Nov 2026" in words
    assert "typed while a turn ran" in words and "20:03:01 ET" in words and "20:03:30 ET" in words
    entry = _entry()
    assert entry.count("20:02:43") == 1 and "it is not the time of his answer" in entry, (
        "20:02:43 ET is the time of the coordinator's command that read his answer, and the entry may name it only to say so")
    assert "The note stored with the shared settings row `market_reading_enabled` gives the same time, and the row is kept as it is." in words, (
        "the entry does not say that the row's note carries the coordinator's time and not the time of his answer")


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: the code removal is read from his first two messages; those two did NOT cover the saved files or his settings
    row (the option he did not pick said the bars stay); his answers of 26 Nov 2026 at 11:40:00 ET cover the files, the five register ideas and
    the probe, and each reading says what it covers, that the deletion of the files cannot be undone, and that the shared row still waits for
    his word."""
    entry = _entry()
    readings = entry[entry.index("**Readings, said plainly.**"):entry.index("**The answer to his third message.**")]
    for needle in ("is read as", "did NOT cover the saved files", "112 saved SPY and QQQ files", "32,723,478 bytes", "his shared settings row",
                   "Yes, drop them (Recommended)", "#17", "#8", "#12", "#10", "Path A", "Path B", "cannot be undone", "no copy",
                   "after this removal is live", "touches no file under `~/.trading-bot`", "Yes, research it", "SEPARATE research item",
                   "Deleting the row (Path B) still waits for his word", "11:42:07 ET", "takung", "a thing that takes requests and is not used goes"):
        assert needle in readings, f"the readings do not say {needle!r}"
    assert "waits for his word" not in readings.replace("Deleting the row (Path B) still waits for his word", ""), (
        "a reading still says that the files, the register ideas or the probe wait for his word: he answered them at 11:40:00 ET")


# ---------------------------------------------------------------------------------------------- the answer to his question
def test_the_answer_to_his_third_message_was_left_out():
    """He asked how much good data the removal gives Tesla. The answer is "about none", with the measured figures of the brief and the one
    thing that would give more; they are the brief's figures (measured on 25 Nov 2026), and the entry says this build did not measure them."""
    entry = _entry()
    answer = entry[entry.index("**The answer to his third message.**"):entry.index("**What was already true with no build.**")]
    for needle in ("About none", "392 requests", "387 of 389", "34 of its 240", "2.5%", "does not give", "warm-tier",
                   "Q5 of the 20 Nov plan", "needs his word", "did not measure them again"):
        assert needle in answer, f"the answer does not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the code and the tree
def _files_line() -> str:
    entry = _entry()
    return entry[entry.rindex("Files:"):]


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of this build, none is listed twice, and every file in the Files
    line is on the tree."""
    entry = _entry()
    tail = entry[entry.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) >= 17, names
    assert len(names) == len(set(names)), "a test name is listed twice"
    corpus = " ".join((ROOT / "tests" / n).read_text() for n in ("test_spy_and_qqq_are_gone.py", "test_remove_spy_qqq_claude_md_entry.py",
                                                                         "test_order_scan_support.py") if (ROOT / "tests" / n).exists())
    for name in names:
        assert f"def {name}(" in corpus or removed_test(name), f"{name} is not a test of this build"
    new_path = ROOT / "tests" / "test_spy_and_qqq_are_gone.py"
    if new_path.exists():
        defined = set(re.findall(r"^def (test_[a-z0-9_]+)\(", new_path.read_text(), re.M))
        assert defined <= set(names), f"the entry leaves out tests of the removal: {sorted(defined - set(names))}"
    listed = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py)`", _files_line())
    assert len(listed) >= 8, listed
    for rel in listed:
        assert exists_or_removed(ROOT, rel), rel


def test_the_entry_called_a_deleted_file_a_file_that_stays():
    """The entry lists what is deleted and what stays. A deleted file must be gone; a file said to stay must be there (the twelve dials, the
    watcher's guards and the ETF fixture). The probe and its test are deleted, so they are in the deleted list, not in the one that stays."""
    entry = _entry()
    deleted = entry[entry.index("Deleted: "):entry.index("Changed: ")]
    gone = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py)`", deleted)
    assert len(gone) == 7, gone
    for rel in gone:
        assert not (ROOT / rel).exists(), f"{rel} is said to be deleted and is on the tree"
    stays = entry[entry.index("**What stays, and why.**"):entry.index("**Not claimed.**")]
    kept = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/]+\.py)`", stays)
    assert len(kept) >= 3, kept
    for rel in kept:
        assert (ROOT / rel).exists(), f"{rel} is said to stay and is not on the tree"
    from tbot.config import DEFAULTS

    assert {f"macd_rsi_{sym}_{dial}" for sym in ("spy", "qqq")
            for dial in ("rsi_low", "rsi_high", "rsi_exit", "adx_flat", "first_signal_min", "last_signal_min")} <= set(DEFAULTS)
    assert "`macd_rsi_spy_*`" in stays and "`macd_rsi_qqq_*`" in stays


def test_the_entry_claimed_a_pin_the_config_does_not_have():
    """The entry says the retired key has no prod pin, no rollback row and no TBOT name, and that nothing reads it. Hold it to the code."""
    entry = _entry()
    for needle in ("no prod pin", "no rollback row", "no `TBOT_*` name", "Retired. The market lane was removed on 25 Nov 2026",
                   "`RETIRED_MARKET_KEYS`", "false since the evening of 25 Nov 2026"):
        assert needle in entry, f"the entry does not say {needle!r}"
    import tbot.config as cfg

    assert frozenset({"market_reading_enabled"}) == cfg.RETIRED_MARKET_KEYS
    assert cfg.DEFAULTS["market_reading_enabled"] is False
    assert not hasattr(cfg, "MARKET_READING_PINNED") and not hasattr(cfg, "MARKET_READING_ROLLBACK")
    assert "TBOT_MARKET_READING_ENABLED" not in cfg.ENV_OVERRIDES


def test_the_entry_counted_a_reader_the_rehearsal_does_not_have():
    """The entry says the rehearsal has 13 readers and 169 reader cells, the SDK has eight call sites and the new test file has the number
    of tests the entry counts."""
    entry = _entry()
    assert "13 readers" in entry and "169 reader cells" in entry and "eight SDK" in entry
    spec = importlib.util.spec_from_file_location("rehearse_half_day_for_the_s1_entry", ROOT / "scripts" / "rehearse_half_day.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        spec.loader.exec_module(module)
        count = len(module.readers())
    finally:
        sys.path.remove(str(ROOT / "scripts"))
        sys.modules.pop(spec.name, None)
    assert count == 13
    quotes = ast.parse((ROOT / "src" / "tbot" / "data" / "webull_quotes.py").read_text())
    sdk = {"get_option_snapshot", "get_snapshot", "list_option_contracts", "get_batch_history_bar"}
    calls = [n for n in ast.walk(quotes) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in sdk]
    assert len(calls) == 8
    tests = len(re.findall(r"^def test_", (ROOT / "tests" / "test_spy_and_qqq_are_gone.py").read_text(), re.M))
    assert f"{tests} tests" in entry, f"the entry does not say that the new file holds {tests} tests"


def test_the_entry_said_the_gates_it_did_not_run_as_run():
    """The builder ran its own mutants and the guard family; it did not run the adversarial review, the independent verifier or the full suite.
    The entry says so, and says that nothing ran against the live bot, the vendor or the data folder. It does not say that the saved files are
    gone: the coordinator deletes them after the removal is live, and that deletion cannot be undone."""
    entry = _entry()
    gates = entry[entry.index("**Gates, said plainly.**"):entry.index("**Rollback.**")]
    for needle in ("Not run by the builder", "adversarial review", "independent verifier", "full suite", "mutants", "Nothing ran against"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"
    assert "VERIFIED" not in gates and "MERGE AFTER FIXES" not in gates, "the entry claims a verdict that nobody has given"
    not_claimed = entry[entry.index("**Not claimed.**"):entry.index("**Not locked to paper in code, said plainly.**")]
    assert ("That the 112 saved files are gone: the coordinator deletes them after the removal is live, and this entry does not record that "
            "it happened") in not_claimed, "the entry says the saved files are gone, and nothing in this build deletes them"
    rollback = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    assert "is NOT in this order and cannot be undone" in rollback and "not touched by this build" in rollback


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(), check=False)


def _order() -> list[str]:
    entry = _entry()
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the entry states no `git revert --no-commit ...` order"
    assert "`git log --oneline -- tests/test_remove_spy_qqq_claude_md_entry.py`" in paragraph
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
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the
    module docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards,
    with nothing left behind. A sha that is not a commit FAILS here when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", ENTRY_TEST)
    assert last.returncode == 0 and last.stdout.strip().startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {ENTRY_TEST}"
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
    for path in ("src/tbot/data/market_lane.py", "tests/test_market_lane.py"):
        assert (clone / path).exists(), f"{path} did not come back with the revert order"
    assert not (clone / ENTRY_TEST).exists() and not (clone / "tests/test_spy_and_qqq_are_gone.py").exists()


def _evening_order() -> list[str]:
    begin = CLAUDE.index(EVENING)
    paragraph = _flat(CLAUDE[begin:CLAUDE.index("\n\n", begin)])
    found = re.search(r"`git revert --no-commit -m 1 ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the evening-build paragraph states no `git revert --no-commit -m 1 ...` order"
    for needle in ("`ll/w7-rollback-1125e`", "`docs/BUILD-STATUS.md`", "`8ec894c2`", "`d6a63a4e`", "`20529576`", "`git rev-list --first-parent d6a63a4e..58cd44ec`",
                   "`config_sync --set long_term_profit_floor_level=0.0`"):
        assert needle in paragraph, f"the evening-build paragraph does not say {needle!r}"
    return found.group(1).split()


def _shared_clone_at_base(tmp_path):
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", BASE).returncode == 0, f"could not check out {BASE} in the clone"
    return clone


def _the_evening_step(clone, order):
    done = _git(clone, "revert", "--no-commit", "-m", "1", *order)
    assert done.returncode == 0, f"git revert --no-commit -m 1 {' '.join(order)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"


def test_the_stated_evening_build_order_did_not_apply(tmp_path):
    """The evening-build paragraph at the top says that after S1 the evening build comes out with ``git revert --no-commit -m 1`` of the first-parent
    commits ``d6a63a4e..58cd44ec``. Hold it to git: the list equals ``git rev-list --first-parent d6a63a4e..58cd44ec`` (newest first), and it is APPLIED in a
    throwaway ``git clone --shared`` checked out at the base of this build (``58cd44ec``, where S1's own order ends): no conflict, the tree equals that of
    ``d6a63a4e`` (the night build's join head), the index too, and nothing is left behind. A sha that is not a commit FAILS when a ``.git`` exists; with
    no ``.git`` (an export) the test is skipped. The first text of the S1 amendment said that the night-build order applied as written at ``58cd44ec``;
    it conflicts there."""
    order = _evening_order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, EVENING_TREE, NIGHT_TREE, *order):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    listed = _git(ROOT, "rev-list", "--first-parent", f"{EVENING_TREE}..{BASE}").stdout.split()
    assert [sha[:8] for sha in listed] == order, f"the stated order {order} is not `git rev-list --first-parent {EVENING_TREE}..{BASE}`: {listed}"
    clone = _shared_clone_at_base(tmp_path)
    _the_evening_step(clone, order)
    assert _git(clone, "diff", "--quiet", EVENING_TREE).returncode == 0, f"the tree is not the text of {EVENING_TREE} after the evening order"
    assert _git(clone, "diff", "--cached", "--quiet", EVENING_TREE).returncode == 0, f"the index is not the text of {EVENING_TREE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the evening order left files behind: {stray}"
    assert not (clone / "tests" / "test_night_25_nov_claude_md_entry.py").exists(), "the night build's CLAUDE.md step (8ec894c2) was not reverted"


def test_the_night_build_order_did_not_apply_after_the_evening_step(tmp_path):
    """The whole chain the amendment states: at ``58cd44ec`` the evening order, then the night build's 18 commits (``git rev-list --first-parent
    20529576..d6a63a4e``, ``-m 1`` each) revert clean and the tree is that of ``20529576``. A git checkout is needed, as above."""
    order = _evening_order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    clone = _shared_clone_at_base(tmp_path)
    _the_evening_step(clone, order)
    committed = _git(clone, "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "the evening step")
    assert committed.returncode == 0, committed.stderr[-300:]
    night = _git(clone, "rev-list", "--first-parent", f"{NIGHT_TREE}..{EVENING_TREE}").stdout.split()
    assert len(night) == 18, night
    done = _git(clone, "revert", "--no-commit", "-m", "1", *night)
    assert done.returncode == 0, f"the night-build order failed after the evening step: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", NIGHT_TREE).returncode == 0, f"the tree is not the text of {NIGHT_TREE} after the night-build order"
    assert _git(clone, "diff", "--cached", "--quiet", NIGHT_TREE).returncode == 0


def test_the_entry_lead_said_paper_only_for_a_removal_that_applies_on_every_profile():
    """The removal has no switch and no profile test: the code is gone on every profile. The lead must not say "paper account only"."""
    lead = _entry()[:_entry().index("**His words")]
    assert "paper account only" not in lead.lower(), "the lead says paper account only for a change that applies on every profile"
    assert "it applies on every profile" in lead and "not locked to paper in code" in lead


def test_the_rollback_left_his_settings_row_unchecked():
    """Under Path A his row equals the new default, so a named ``--apply`` deletes it silently, and the old code seeds a missing row true. The
    rollback paragraph tells the reader to look at the row first and to set it false if it is gone."""
    entry = _entry()
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    for needle in ("check his row first", "equals the new default", "without a word", "OLD default", "python -m tbot.storage.config_sync",
                   "--set market_reading_enabled=false", "dry run"):
        assert needle in paragraph, f"the rollback paragraph does not say {needle!r}"


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order test must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert. Since the 5 Dec 2026
    removal (plan X13) the anchor is the pinned commit ``ORDER_AT``, which edited this file, not whatever commit edits it last."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "test_the_stated_revert_order_did_not_apply")
    calls = [[a.value if isinstance(a, ast.Constant) else ("ORDER_AT" if isinstance(a, ast.Name) and a.id == "ORDER_AT" else None) for a in c.args[1:]]
             for c in ast.walk(func) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_git"]
    assert ["log", "-1", "--format=%H", "ORDER_AT", "--", None] in calls, "the order is not applied at the pinned commit that edited this test"
    assert ["checkout", "--detach", "-q", None] in calls
    assert not [c for c in calls if "HEAD" in c], "the order was tried at HEAD"
    assert re.fullmatch(r"[0-9a-f]{8}", ORDER_AT), "the anchor is not a pinned short sha"
