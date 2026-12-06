"""The CLAUDE.md pointer of the settings copy that is not an object (26 Nov 2026), held to the code, the repository and the transcript.

The pointer is a dated amendment filed INSIDE the CACHE-BOOT-WARNING entry (section 6), at its end, where that entry said, under "Found on the way, not changed",
that ``ConfigTable.load`` raises ``AttributeError`` for a copy that is valid JSON and not an object, and that the change waited for his word. His answer of 26 Nov 2026
gives it. These tests read text. They keep his answer quoted exactly (the question and the option are the bot's words), tie the numbers and the lines to the code, and
APPLY the stated revert order. The older entry test of CACHE-BOOT-WARNING is not edited (it checks out "the commit that last edited THIS test", and an edit would move that
commit past later items): it reads this pointer as part of its entry, so every test name in backticks here is one of the four files it searches.

**Join-safe by construction.** (1) The entry is cut at the first top-level bullet or section heading after it; (2) the revert order is applied in a throwaway
``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST FILE (never at HEAD), with that commit reverted first, and afterwards only the files of THIS part
are compared with the base (since the T-STAMP fix of 27 Nov 2026 that commit is the pinned ``ORDER_AT``, not ``git log -1``, which now names the T-STAMP commit); (3) a sha that is not a commit FAILS when a ``.git`` exists.
"""
from __future__ import annotations

import contextlib
import json
import logging
import mmap
import os
import pathlib
import re
import subprocess
from zoneinfo import ZoneInfo

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.storage import config_table as ct
from tests._transcript_stamp import eastern_stamp

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
THIS = "tests/test_bad_settings_copy_claude_md_entry.py"
BASE = "1590431c"
START = "- **A settings load that came from the local copy is named, with the copy's age;"
POINTER = "*Amended 26 Nov 2026 (a settings copy that is not an object; his answer of 20:33:21 ET).*"
MY_FILES = ("src/tbot/storage/config_table.py", "scripts/rehearse_half_day.py", "tests/test_a_boot_on_the_settings_cache_looked_like_a_normal_boot.py")
OLDER_TEST_FILES = ("tests/test_a_boot_on_the_settings_cache_looked_like_a_normal_boot.py", "tests/test_the_page_said_nothing_about_the_settings_source.py",
                    "tests/_settings_source_support.py", "tests/test_cache_boot_warning_claude_md_entry.py")
QUESTION = ("Decision 2 of 4: if the local settings copy is hand-edited into something that is not a set of rows (for example `[]`) AND the shared database is down "
            "at the same boot, the bot crashes at boot and restarts in a loop. Very rare: no code writes such a file. Which is better?")
OPTION = ("The bot runs and manages its open lots, with a loud ERROR line. But until the database answers, the built-in values rule: the stop is 0.20, not your "
          "0.15, and the profit floor sells at the price paid, not +5%.")
ANSWER = "Boot on built-in defaults (Recommended)"
ROWS_BACK = {"long_term_stop_fraction": (0.15, 0.2), "long_term_profit_floor_level": (0.05, 0.0), "news_cluster_enabled": (False, True),
             "macd_rsi_rsi_low": (44.3, 30.0), "macd_rsi_rsi_high": (55.0, 70.0), "macd_rsi_adx_flat": (5.0, 20.0), "macd_rsi_cooloff_min": (0.0, 15.0),
             "macd_rsi_last_signal_min": (385.0, 330.0), "macd_rsi_max_fires_per_day": (15, 10),
             "signal_desk_mean_reversion_rsi_low": (45.0, 30.0), "signal_desk_mean_reversion_rsi_high": (55.0, 70.0),
             "shadow_confidence_refusal_max_rows_per_day": (400, 100)}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(claude: str = CLAUDE) -> str:
    begin = claude.index(START)
    stops = [i for i in (claude.find("\n- **", begin + 1), claude.find("\n## ", begin + 1)) if i != -1]
    return _flat(claude[begin:min(stops) if stops else len(claude)])


ENTRY = _entry()
NOTE = ENTRY[ENTRY.index(POINTER):]


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_pointer_was_filed_outside_the_entry_it_amends():
    """Inside the CACHE-BOOT-WARNING entry, after its last paragraph ("What the review and the builder's mutation run found"), and before the Interface section; the old
    sentences stay as the record."""
    assert CLAUDE.count(POINTER) == 1
    assert ENTRY.index("What the review and the builder's mutation run found") < ENTRY.index(POINTER)
    assert CLAUDE.index(START) < CLAUDE.index(POINTER) < CLAUDE.index("\n## 7. Interface")
    old = ENTRY[:ENTRY.index(POINTER)]
    for sentence in ("raises `AttributeError` out of `ConfigTable.load` at boot", "It is left as it is on purpose", "no code of this repository writes a non-object copy",
                     "its own row, with its own test and his word"):
        assert sentence in old, sentence


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """Plant a neighbour after the entry (another build merged into the join): the entry's text is the same."""
    begin = CLAUDE.index(START)
    end = min(i for i in (CLAUDE.find("\n- **", begin + 1), CLAUDE.find("\n## ", begin + 1)) if i != -1)
    neighbour = "\n- **ZZPLANTED-NEIGHBOUR (join test).** Not this entry. Tests: `test_zz_not_this_one`.\n"
    planted = CLAUDE[:end] + neighbour + CLAUDE[end:]
    assert _entry(planted) == ENTRY and "ZZPLANTED" not in ENTRY


def test_the_pointer_did_not_say_the_old_note_no_longer_holds():
    for needle in ('**"Found on the way, not changed" above no longer holds**', "The text above stays as the record of 25 Nov.",
                   "This changes what `ConfigTable.load` returns and raises for that input", "`{}` through its existing no-source path, where it raised `AttributeError`",
                   "The coordinator had held the change for his word, and his answer gives it.", "`load` itself is not edited"):
        assert needle in NOTE, needle


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _dialog_records(path: pathlib.Path):
    needle = b"Decision 2 of 4"
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        at = mm.find(needle)
        seen = set()
        while at != -1:
            start = mm.rfind(b"\n", 0, at) + 1
            end = mm.find(b"\n", at)
            end = len(mm) if end == -1 else end
            if start not in seen:
                seen.add(start)
                with contextlib.suppress(ValueError):
                    yield json.loads(mm[start:end])
            at = mm.find(needle, end)


def _moment(record: dict) -> str | None:
    """The record's Eastern time, or ``None`` for a record with no usable ``timestamp`` (T-STAMP, 27 Nov 2026: an ``api-request-blob`` holds the dialog and has none; it
    was ``record["timestamp"]`` and raised ``KeyError``). ``None`` never equals a stated time, so such a record is never a match."""
    return eastern_stamp(record)


def test_a_quotation_of_his_is_not_in_the_transcript():
    """His answer is a message of his at 20:33:21 ET on 26 Nov 2026, the whole answer to the second question; the question and the option are the bot's words, in the dialog it put
    to him at 20:31:37 ET. Skipped where the session transcript is not on the machine (set TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    answered = asked = False
    for record in _dialog_records(path):
        result = record.get("toolUseResult") if record.get("type") == "user" else None
        answers = result.get("answers") if isinstance(result, dict) else None
        if answers:
            if answers.get(QUESTION) == ANSWER and _moment(record) == "2026-11-26 20:33:21":
                answered = True
        else:
            blob = json.dumps(record, ensure_ascii=False)
            if (json.dumps(QUESTION, ensure_ascii=False)[1:-1] in blob and json.dumps(OPTION, ensure_ascii=False)[1:-1] in blob
                    and _moment(record) == "2026-11-26 20:31:37"):
                asked = True
    assert answered, "his answer is not in the transcript at 20:33:21 ET, as the whole answer to the bot's second question"
    assert asked, "the bot's question and option are not in the transcript at 20:31:37 ET"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    words = NOTE[NOTE.index("**His words"):NOTE.index("**Readings, said plainly")]
    assert f'"{QUESTION}"' in words and f'"{OPTION}"' in words and f'"{ANSWER}"' in words
    assert "20:31:37 ET" in words and "20:33:21 ET" in words
    assert "The question text and the option texts are the bot's words; the answer is the option he chose." in words
    assert re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,60}: "', NOTE) == ["20:33:21", "23:07:16", "23:07:16", "23:10:10"], "a timed quotation other than his answers"


def test_the_entry_said_the_option_text_was_what_the_code_does():
    """His option said "until the database answers, the built-in values rule". The code does less: the process keeps the built-in values until a restart while flat. The pointer says so,
    and says no code change is built for it."""
    readings = NOTE[NOTE.index("**Readings, said plainly"):NOTE.index("**What changes")]
    for needle in ("**The option text says more than the code does.**", "KEEPS them after the database answers, until the next restart while flat",
                   "only the strategy tiers follow Postgres again at once", "No code change is built for it", "a paper decision",
                   "met for this item by this dialog", "answered with its defaults, not by him", "Q2-2", "Q2-3", "Q2-4", "Q2-5", "Q2-6"):
        assert needle in readings, needle
    assert "until the database answers" in NOTE and "until a restart while flat once Postgres answers" in NOTE


# ---------------------------------------------------------------------------------------------- the code's numbers and lines
def test_the_twelve_rows_in_the_entry_were_not_the_built_in_values():
    """Each of the twelve rows the pointer names, with the value that comes back, is the built-in default of the code (the row values are the operator's, on the host)."""
    built_in = load_config(env={})
    for key, (_row, back) in ROWS_BACK.items():
        assert built_in[key] == back and DEFAULTS[key] == back, (key, built_in[key], back)
        assert f"`{key}`" in NOTE, key
    assert "Twelve rows differ from the built-in values" in NOTE
    for text in ("0.15 to 0.2", "0.05 to 0.0", "False to True", "44.3 to 30.0", "55.0 to 70.0", "5.0 to 20.0", "0.0 to 15.0", "385.0 to 330.0", "15 to 10", "45.0 to 30.0", "400 to 100"):
        assert text in NOTE, text


def test_the_lines_in_the_entry_were_not_the_ones_the_code_writes(tmp_path, caplog):
    """The WARNING the pointer quotes and the ERROR it describes are the code's own words, from a real load of a list copy with the database down."""
    from tests._settings_source_support import FakeMirror, install_clock

    cache = tmp_path / "config_cache.json"
    cache.write_text("[]")
    with pytest.MonkeyPatch.context() as mp:
        install_clock(mp)
        table = ct.ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
        with caplog.at_level(logging.DEBUG, logger="tbot.storage.config_table"):
            assert table.load(dict(DEFAULTS)) == {}
    warning = next(r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    error = next(r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)
    assert warning == "last-known-good settings are not a table of settings rows (the file holds a JSON list, not an object); the copy is not used"
    assert f'"{warning}"' in NOTE
    for words in ("Postgres could not be read and there is no readable local copy", "this process runs on the BUILT-IN defaults",
                  "long_term_stop_fraction reads 0.2 here", "Restart while flat, once Postgres answers"):
        assert words in error and words in NOTE, words


def test_the_entry_left_out_the_news_path_trace():
    """The brief left one question open: can the untagged news path reach a paper order on the built-in values? The pointer answers it from the code, gives the evidence, and says that neither untagged order was a proposer buy."""
    section = NOTE[NOTE.index("**Can the untagged news path reach a paper order"):NOTE.index("**Readers of the copy")]
    for needle in ("Yes", "`Engine._tier_blocks_submission` returns False", "structural thesis", "0.80", "at least 0.40", "`learning_act_threshold` (0.33)",
                   "chart-only reading cannot act", "does not open a path that is shut today", "2 untagged entry orders ever, and neither is a proposer buy",
                   "`meta.reconciled` is true", "29 Sep 2026 order was cancelled", "7 Oct 2026 order was accepted and never filled",
                   "No untagged proposer buy was ever recorded"):
        assert needle in section, needle
    assert "is for him to weigh" not in NOTE, "he has answered: the paragraph must not say it is still for him to weigh"
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    assert "An intent this gate does not recognise" in engine and "return False" in engine[engine.index("def _tier_blocks_submission"):engine.index("def _rule_context")]
    assert DEFAULTS["learning_act_threshold"] == 0.33
    from tbot.compute import marketview

    assert marketview.NEWS_FLOOR == 0.40


UNTAGGED_QUESTION = ("Decision 2 (a broken settings copy while the database is down): the build boots the bot on its built-in settings, as you chose. The check found that on such a "
                     "boot, news reading turns back on, and a news-driven trade with no strategy name is NOT blocked by the shadow switch, so it could place a paper order. This "
                     "can only happen if the database is down AND the settings copy is broken at the same time. How do you want it?")
UNTAGGED_ANSWER = "Boot, but no untagged buys (Recommended)"
RESEARCH_QUESTION = ("Separately, not caused by tonight's work: today the bot can already place a paper buy that has no strategy name (a news or structure reading over the "
                     "confidence bar). It has done so twice ever, last on 7 Oct. Only long_term is meant to trade on paper. What should happen?")
RESEARCH_ANSWER = "Research blocking them (Recommended)"
IGNORE = "maybe ignore it for now next time when happends we can see"


def test_his_later_answers_about_untagged_buys_are_not_in_the_transcript():
    """The two answers of 23:07:16 ET (a dialog of two questions: the first is the bot's second decision, the second is "Separately ...") and the message of 23:10:10 ET,
    each found in the transcript at that Eastern time, exactly. Skipped where the transcript is not on the machine (set TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    answered = typed = False
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for needle, kind in ((b"Boot, but no untagged buys", "answers"), (b"maybe ignore it for now next time when happends", "typed")):
            at, seen = mm.find(needle), set()
            while at != -1:
                start = mm.rfind(b"\n", 0, at) + 1
                end = mm.find(b"\n", at)
                end = len(mm) if end == -1 else end
                if start not in seen:
                    seen.add(start)
                    with contextlib.suppress(ValueError):
                        record = json.loads(mm[start:end])
                        if kind == "answers" and record.get("type") == "user":
                            result = record.get("toolUseResult")
                            answers = result.get("answers") if isinstance(result, dict) else None
                            if answers and answers.get(UNTAGGED_QUESTION) == UNTAGGED_ANSWER and answers.get(RESEARCH_QUESTION) == RESEARCH_ANSWER \
                                    and _moment(record) == "2026-11-26 23:07:16":
                                answered = True
                        if kind == "typed" and record.get("type") == "user" and _moment(record) == "2026-11-26 23:10:10":
                            content = (record.get("message") or {}).get("content")
                            texts = [content] if isinstance(content, str) else [c.get("text") for c in content or [] if isinstance(c, dict)]
                            if IGNORE in texts:
                                typed = True
                at = mm.find(needle, end)
    assert answered, "his two answers are not in the transcript at 23:07:16 ET"
    assert typed, "his message is not in the transcript at 23:10:10 ET, as a whole message"


def test_the_entry_left_out_his_later_answers_or_called_a_reading_his_word():
    """The paragraph quotes both answers and the message exactly with their times, says the reading is the coordinator's and not certain (the bot's message of 23:09 ET listed
    two items), and says that nothing builds or removes a refusal of untagged buys."""
    section = NOTE[NOTE.index("**His later answers, and the reading"):NOTE.index("**Readers of the copy")]
    for quoted in (UNTAGGED_ANSWER, RESEARCH_ANSWER, IGNORE):
        assert f'"{quoted}"' in section, quoted
    for needle in ("At 23:07:16 ET", "His first answer, at 23:07:16 ET", "His second answer, at 23:07:16 ET", "at 23:10:10 ET, a message of his", "The question and option texts are the bot's words",
                   'the coordinator reads "it" as the untagged-buy refusal and the research on it', "decision 2 goes as built", "**That reading is not certain:**",
                   "the bot's message of 23:09 ET listed two items", "Nothing here builds a refusal of untagged buys, and nothing here removes one"):
        assert needle in section, needle
    assert '"It has done so twice ever, last on 7 Oct."' in NOTE and "It has done so twice ever, last on 7 Oct." in RESEARCH_QUESTION, "the bot's wording is quoted inexactly"


def test_the_entry_called_the_bots_question_words_his_answer():
    """His answer to the dialog of 20:31:37 ET is the option "Boot on built-in defaults (Recommended)"; "not a set of rows" is the bot's question wording."""
    readings = NOTE[NOTE.index("**Readings, said plainly"):NOTE.index("**What changes")]
    assert 'his answer ("not a set of rows")' not in NOTE
    for needle in ('**His answer is the option "Boot on built-in defaults (Recommended)"; "not a set of rows" is the bot\'s own question wording, not his.**',
                   "That the option covers a copy that nests too deep is a reading."):
        assert needle in readings, needle
    assert "not a set of rows" in QUESTION and ANSWER == "Boot on built-in defaults (Recommended)"


def test_the_entry_said_the_other_readers_already_refuse_a_deeply_nested_copy():
    """`_read_settings_rows` (api.py) and `read_settings_copy` (the rehearsal) catch only ``(OSError, ValueError)``: a deeply nested copy raises ``RecursionError`` there. The text
    says it, and the code agrees. It also says what a dry run of config_sync, a mid-run bad copy and the repeated WARNING do."""
    section = NOTE[NOTE.index("**Readers of the copy"):NOTE.index("**What does not change")]
    assert "because they already refuse such a copy" not in section and "already refuse such a copy" not in section
    for needle in ("`_read_settings_rows` (`src/tbot/web/api.py`) and `read_settings_copy` (`scripts/rehearse_half_day.py`) catch only `(OSError, ValueError)`",
                   "a deeply nested copy raises `RecursionError` there", "the Switches route has a guard", 'reads "not readable"', "nothing here edits either file",
                   "**A dry run of `python -m tbot.storage.config_sync` with the database down and a bad copy prints that the settings table agrees with the built-in configuration and exits 0**",
                   "**Mid-run, with the database down and a bad copy, the tiers come from the built-in values and not from the boot snapshot**",
                   "**The new WARNING repeats at every load that the database does not serve**"):
        assert needle in section, needle
    for rel, name in (("src/tbot/web/api.py", "def _read_settings_rows"), ("scripts/rehearse_half_day.py", "def read_settings_copy")):
        text = (ROOT / rel).read_text()
        body = text[text.index(name):]
        nxt = body.find("\ndef ", 10)
        body = body[:nxt] if nxt != -1 else body
        assert "(OSError, ValueError)" in body and "RecursionError" not in body, rel


def test_the_entry_named_a_test_that_no_file_defines():
    """Every test name in the pointer is defined in one of the four files the older entry test searches; this file's own tests are not named in backticks. Every path it names
    exists."""
    corpus = "".join((ROOT / path).read_text() for path in OLDER_TEST_FILES)
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", NOTE))
    assert len(named) >= 8, named
    assert not sorted(n for n in named if f"def {n}(" not in corpus), "the pointer names a test that the older entry test cannot find"
    own = set(re.findall(r"^def (test_[a-z0-9_]+)\(", pathlib.Path(__file__).read_text(), re.M))
    assert not (own & named)
    for path in sorted(set(re.findall(r"`((?:src/tbot|tests|scripts)/[A-Za-z0-9_./]+\.(?:py|html))`", NOTE))):
        assert (ROOT / path).exists(), path


def test_the_pointer_wrote_a_pattern_the_older_entry_test_would_read():
    """The older entry test reads the FIRST "checked out at <8 hex>:" and the FIRST `git revert --no-commit ...` of the entry with a search. The pointer stands after the entry's own,
    and it must not write the first pattern at all (it would be read as the entry's build head)."""
    assert not re.search(r"checked out at [0-9a-f]{8}:", NOTE)
    assert ENTRY.index("`git revert --no-commit") < ENTRY.index(POINTER)


def test_the_amendment_left_out_what_it_does_not_claim():
    for needle in ("**Not claimed.**", "That a non-object copy was ever seen", "That a boot on the built-in values is safe for money", "**Not locked to paper in code, said plainly.**",
                   "**Rollback.**", "**Deployment.**", "one restart while flat, outside 09:30 to 16:00 ET and outside 05:45 to 06:15 ET", "**Go-live check:**",
                   "**Readers of the copy, and what each does after the fix.**", "`scripts/validate_requirements.py`"):
        assert needle in NOTE, needle


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env(ceiling=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if ceiling is not None:
        env["GIT_CEILING_DIRECTORIES"] = str(ceiling)
    return env


def _git(cwd, *args, timeout=300, ceiling=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(ceiling), check=False)


def _order() -> list[str]:
    paragraph = NOTE[NOTE.index("**Rollback.**"):NOTE.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the pointer states no `git revert --no-commit ...` order"
    assert "`git log --oneline -- tests/test_bad_settings_copy_claude_md_entry.py`" in paragraph
    return found.group(1).split()


CODE_COMMITS = ("b3830f0b", "08d1cf48", "97c09f38", "7644f4e3", "53dc3b29", "72c714fb", "6028b3fe")
"""The commits of this part, newest first, without the commit that last edited this test (the order names it by ``git log``)."""
ORDER_AT = "e92b5023"
"""T-STAMP (27 Nov 2026): the commit that last edited THIS test before the T-STAMP commit. The rollback order is applied here and no longer at ``git log -1``, which now names the
T-STAMP commit: a clone checked out there would not have ``e92b5023`` reverted first and the order would conflict. ``tests/test_close_sale_holds_claude_md_entry.py`` pins the same
commit for this test (``PART2_AT``)."""


def test_the_stated_order_left_out_a_commit_that_edited_the_pointer():
    """Every commit that edited this part's pointer or its test, other than the last one, is in the order (the first order of fix round 1 left out ``08d1cf48``, which first
    wrote the pointer)."""
    assert tuple(_order()) == CODE_COMMITS


def test_the_entry_named_a_commit_that_does_not_exist():
    shas = _order()
    assert len(shas) == len(set(shas)) >= 3, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the pointer) is not a commit here"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST (never at HEAD), with that commit reverted first. It applies with no
    conflict, and afterwards the files of THIS part are the base's."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit in this repository"
    at = _git(ROOT, "rev-parse", f"{ORDER_AT}^{{commit}}").stdout.strip()
    assert at, f"{ORDER_AT} is not a commit here"
    assert _git(ROOT, "log", "-1", "--format=%H", at, "--", THIS).stdout.strip() == at, f"{ORDER_AT} is not a commit that edited {THIS}"
    clone = tmp_path / "clone"
    ceiling = tmp_path.parent
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone), ceiling=ceiling)
    assert made.returncode == 0, made.stderr[:200]
    assert _git(clone, "checkout", "--detach", "-q", at, ceiling=ceiling).returncode == 0
    done = _git(clone, "revert", "--no-commit", at, *shas, ceiling=ceiling)
    assert done.returncode == 0, f"git revert --no-commit {at[:8]} {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    for path in MY_FILES:
        assert _git(clone, "diff", "--quiet", BASE, "--", path, ceiling=ceiling).returncode == 0, f"{path} is not the text of {BASE} after the revert order"
    assert POINTER not in (clone / "CLAUDE.md").read_text()
