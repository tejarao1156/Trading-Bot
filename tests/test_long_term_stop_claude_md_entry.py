"""The CLAUDE.md entry of LONG-TERM-STOP-COUNT (24 Nov 2026), held to his words and to the code.

The entry says what he wrote, what he did NOT write (he named neither R-E nor a pause after a stop, and his earlier words point the other way),
what the two keys do, that both ship OFF, what the evidence is and is not, and how to put it back. These tests read text and tie each claim to
the tree. Each test is named after the mistake it prevents.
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

from tbot.config import DEFAULTS
from tbot.engine import ROUTINE_CYCLE_NOTES
from tbot.paper_trading.risk import long_term_exits as lte

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
BASE = "20529576"
ORDER_AT = "5e4c5bd6"
"""The commit of this entry's own last edit (LONG-TERM-STOP-COUNT, fix round 3): the revert order is applied there, not at the commit that last edited this file."""


def _flat(text: str) -> str:
    return " ".join(text.split())


START = "- **No new `long_term` entry after N stops in a day, and a pause after a stop (LONG-TERM-STOP-COUNT, 24 Nov 2026)"
END = "- **One give-back record and one trend record for each `long_term` lot"
# 27 Nov 2026 (RL, the build of the two Monday rules): the entry LONG-TERM-STOP-2READINGS now sits right after this one, before the entry that used to follow it, so the
# range ends at whichever of the two headings comes first.
NEXT_ENTRY = "- **A `long_term` stop sells at the second fresh reading in a row"
_ends = [i for i in (CLAUDE.index(END), CLAUDE.find(NEXT_ENTRY)) if i > 0]
RAW = CLAUDE[CLAUDE.index(START):min(_ends)]
ENTRY = _flat(RAW)

# his words, each with the Eastern time of the message that holds it: (words, "YYYY-MM-DD HH:MM:SS")
QUOTES = {
    "request": ("By tomorrow morning, we have to fix most of the important issues, something like trading issues. So that we have to make "
                "it profitable. That's the first thing.", "2026-11-24 22:17:29"),
    "research": ("If you're picking something, we have to make sure you're 100% sure on what you're trying to fix, and you have to find all "
                 "the gaps before you start fixing it. Once fixing safely merged, that's the thing, right?", "2026-11-24 22:17:29"),
    "opening": ("If not, can you do a deep research on this?", "2026-11-24 22:17:29"),
    "shouldnt_stop": ("And other thing is that paper trading is just for trading, right? It shouldn't stop. When we can remove that "
                      "particular rule saying that two consecutive days something, right? Losing or some money,", "2026-11-18 10:32:52"),
    "no_rules": ("I've told you in paper trading we don't need to write all these rules, but maybe for the real money we can have these "
                 "rules.", "2026-11-18 12:00:54"),
    "trade_whatever": ("anyway we look at all the values right it shouldnt stop trading it have to trade whateevr it is",
                       "2026-11-21 19:47:11"),
}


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
    """The text of one of his messages (typed between turns, or sent while a turn ran), or None for any other record."""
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
    at = mm.find(needle)
    seen: set[int] = set()
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen:
            seen.add(start)
            try:
                record = json.loads(mm[start:end])
            except ValueError:
                record = {}
            text, when = _message_text(record), record.get("timestamp")
            if text is not None and words in text and when:
                moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET)
                if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                    return True
        at = mm.find(needle, end)
    return False


def test_a_quotation_of_his_was_paraphrased_inside_quote_marks():
    """Every quotation of his is in the entry character for character, in quote marks, and (when the session transcript is on this machine)
    is in a message of his sent at the time the entry gives. A paraphrase inside quote marks is how an operator's words were once invented."""
    for name, (words, _stamp) in QUOTES.items():
        assert f'"{words}' in ENTRY or f'"{words[:60]}' in ENTRY, f"{name}: his words are not in the entry"
    for stamp in ("22:17:29 ET", "10:32:52 ET", "12:00:54 ET", "19:47:11 ET"):
        assert stamp in ENTRY, stamp
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine: his words cannot be compared with it")
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for name, (words, stamp) in QUOTES.items():
            assert _found(mm, words, stamp), f"{name}: no message of his at {stamp} ET holds these words"


def test_the_entry_said_he_asked_for_it():
    """He has written no word about R-E or the pause. The entry must not turn a request for the register's gaps into a decision on
    these two settings, and must say why the build ships OFF."""
    assert "It names neither R-E nor a pause after a stop" in ENTRY
    assert "I found no sentence of his that does" in ENTRY
    assert "His earlier words point the other way" in ENTRY
    assert "it reverses those words, so **it ships OFF**" in ENTRY
    assert "Coordinator's defaults of this build (not his words)" in ENTRY
    assert "The proposal comes from the register" in ENTRY
    assert "a value is his decision, one setting at a time" in ENTRY
    assert "Nothing changes in the live bot until a settings row is set" in ENTRY
    assert not re.search(r"\b(he|operator) (approved|decided|asked for|said yes to) (R-E|the pause|the stop count)\b", ENTRY, re.I)


def test_the_numbers_in_the_entry_were_not_the_constants():
    """Each number the entry states is the constant in the code."""
    assert DEFAULTS["long_term_max_stops_per_day"] == 0 and DEFAULTS["long_term_pause_after_stop_min"] == 0.0
    assert "`long_term_max_stops_per_day` (0 to 10)" in ENTRY and "`long_term_pause_after_stop_min` (0 to 60)" in ENTRY
    assert (lte.STOP_COUNT_TIGHT_VALUE, lte.STOP_PAUSE_TIGHT_VALUE_MIN) == (3, 15.0)
    assert "(3 and 15 minutes)" in ENTRY
    # 6 Dec 2026 (G-W): the F2 gate's note is an eighteenth routine note, after the stop gate's two.
    assert len(ROUTINE_CYCLE_NOTES) == 18 and "the sixteenth and seventeenth, after the floor's" in ENTRY
    assert ROUTINE_CYCLE_NOTES[15:17] == ("long_term: halted for the day, ", "long_term: paused, a lot was stopped out ")
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in ENTRY


def test_the_entry_said_the_keys_were_locked_to_paper_when_they_are_not():
    """No pin names the keys; the entry says so plainly, and says what keeps it off real money (an older pin)."""
    assert "**Not locked to paper in code, said plainly.**" in ENTRY
    assert "not locked to paper in code" in ENTRY[:400]
    assert "`LONG_TERM_PINNED`" in ENTRY and "No pin" in ENTRY
    import tbot.config as config

    for key in ("long_term_max_stops_per_day", "long_term_pause_after_stop_min"):
        for name in dir(config):
            value = getattr(config, name)
            if name.endswith(("_PINNED", "_ROLLBACK")) and isinstance(value, dict):
                assert key not in value, name


def test_the_evidence_was_written_without_its_limits():
    """The hindsight numbers come with their limits: two firing days, N chosen after seeing them, N = 2 loses, the pause mostly delays,
    and the night plan's sentence about lot 106 is not a measure of the pause."""
    for needle in ("+$175.40, from two firing days", "N = 3 was chosen after seeing those two days", '"noisy", not "finding"',
                   "N = 2 would have removed a +$394.86 winner on 10 Nov and loses $282.21 over the record",
                   "The pause mostly DELAYS an entry", "-$35.68", "is not a measure of the pause", "hindsight",
                   "Not claimed.", "Any edge"):
        assert needle in ENTRY, needle


def test_the_rollback_was_not_both_rows_to_zero():
    assert "set both rows to 0 (or clear them: the default IS the rollback" in ENTRY
    assert "never run a bare `--apply`, name rows" in ENTRY
    assert "git revert --no-commit 12b32166 312ab0b2 6b467f41 19e9011f 3e9b832d fda89cd7 3259b340 875f8134 cec9b95f 42abdd04 67026b45 cada710d" in ENTRY
    assert "Do not roll back by commit after a rule has been registered under the new keys" in ENTRY
    assert "Go-live check" in ENTRY and "long_term stop gate: OFF." in ENTRY


def test_the_entry_said_a_bad_value_restrains_when_every_real_door_leaves_the_halt_off():
    """Review fix round, note 4: a bad value reads as the tight value only in a mapping handed straight to the reader. Through every real
    door it leaves 0 = OFF, and the entry says exactly that, door by door, and that an `.env` typo switches the halt off with one ERROR."""
    assert "unknown restrains" not in ENTRY
    for needle in ("a backstop for a hand-built or frozen mapping (a test, a replay), not what a real door does",
                   "each real door leaves OFF, not tight", "the settings table refuses a bad row with a WARNING",
                   "refused with ONE ERROR and the default 0 is used", "a ConfigError and the bot does not start",
                   "and so is a NaN for the PAUSE key only (a float key)",
                   "**for the COUNT key `nan` is \"not an integer\": a ConfigError and the bot does not start, like `2.5` and `abc`",
                   "switches the halt OFF with one ERROR (or WARNING) line, or stops the boot; it never makes it tighter"):
        assert needle in ENTRY, needle


def test_the_entry_listed_a_nan_count_as_one_error_and_the_default():
    """Second fix round, item 3: for the COUNT key an environment `nan` is a ConfigError (an int key: "not an integer"); it is ONE ERROR and
    the default only for the PAUSE (a float key). The entry must not put a NaN beside 33 and -1 for both keys, and the facts it states are
    the code's."""
    assert "(33, -1, a NaN)" not in ENTRY
    from tbot.config import ConfigError, load_config

    with pytest.raises(ConfigError, match="not an integer"):
        load_config(env={"TBOT_LONG_TERM_MAX_STOPS_PER_DAY": "nan"})
    assert load_config(env={"TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN": "nan"})["long_term_pause_after_stop_min"] == 0.0


def test_the_entry_said_the_seed_read_a_bad_row_or_an_evening_wrongly():
    """Second fix round, items 1 and 2: the entry says that one unreadable round trip skips only itself and that the day is the Eastern
    date at every hour; the code has the per-row `try` and the Eastern date."""
    for needle in ("skips only itself, with an ERROR or a WARNING that names it", "including a restart between 19:00 ET and midnight",
                   "**The code is fixed, not only the test:**", "Mutant M09", "Mutant M24"):
        assert needle in ENTRY, needle
    app = (ROOT / "src" / "tbot" / "app.py").read_text()
    seed = app[app.index("def _seed_stop_sales"):app.index("def _seed_todays_spend")]
    assert "except Exception as row_exc:" in seed and "today = market_date(now)" in seed


def test_the_entry_hid_that_the_gate_sits_before_the_lost_order_checks():
    """Review fix round, note 5: a halt that refuses a candidate before `_lost_order_on` and `_lost_fresh_retry` keeps a lost fresh-priced
    entry's own re-read from being triggered; the entry says so, with the narrow precondition and who shares it. The order in the code is
    what the sentence says."""
    for needle in ("sits BEFORE `_lost_order_on` and `_lost_fresh_retry`", "is not triggered", "0 `submission_unknown` events exist in the ledger",
                   "the profit floor's pause and the last-entry buffer share the same position in the loop"):
        assert needle in ENTRY, needle
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    gate = engine.index("stop_hold = self._long_term_stop_hold(now)")
    assert gate < engine.index("lost = self._lost_order_on(intent, key)") < engine.index("retry = self._lost_fresh_retry(intent, offered_this_tick)")


def test_the_entry_said_the_seed_keyed_a_stop_by_the_purchase():
    """Review fix round, note 3: the seed is keyed by the position's clock, the live path's key."""
    assert "`position_opened_at` of the round trip, which is `Position.opened_at`" in ENTRY
    assert "bought in two pieces and stopped once is one stop" in ENTRY
    assert 'getattr(trip, "position_opened_at", None)' in (ROOT / "src" / "tbot" / "app.py").read_text()


def test_the_files_named_in_the_entry_exist():
    block = ENTRY[ENTRY.index("Files: "):]
    paths = set(re.findall(r"`((?:src|tests)/[A-Za-z0-9_./]+\.py)`", block))
    assert len(paths) >= 12, paths
    from tests._model_layer_removed import exists_or_removed

    # 5 Dec 2026 (removal, group G1): a test file the entry names may have been deleted on purpose (the removed-names list).
    for path in sorted(paths):
        assert (ROOT / path).is_file() or exists_or_removed(ROOT, path), f"the entry names {path}, which does not exist"


def test_the_tests_named_in_the_entry_exist():
    """Every test the entry lists as named after the mistake is defined in one of the four new test files (or the two it changed)."""
    block = ENTRY[ENTRY.index("Tests named after the mistake:"):]
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", block))
    assert len(names) >= 25, names
    defined = ""
    for name in ("test_long_term_stop_count.py", "test_long_term_stop_pause.py", "test_long_term_stop_gate_config.py",
                 "test_the_signal_desk_line_was_hidden.py", "test_a_nan_commission_fell_back_to_free_trading.py"):
        if (ROOT / "tests" / name).exists():
            defined += (ROOT / "tests" / name).read_text()
    from tests._model_layer_removed import removed_test

    for test in sorted(names):
        assert f"def {test}(" in defined or removed_test(test), f"the entry names {test}, which no test file defines"


THIS = "tests/test_long_term_stop_claude_md_entry.py"


def _git(cwd: pathlib.Path, *args: str, ceiling: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and, for a scratch clone, ``GIT_CEILING_DIRECTORIES`` set to the folder above it: this
    machine's home folder is itself a git repository, and a command that cannot find its own repository must not walk up into that one."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ceiling if ceiling is not None else ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=300, env=env)


def _not_commits(shas: list[str]) -> list[str]:
    """The named shas that are not a commit of this repository."""
    return [sha for sha in shas if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0]


def test_a_named_sha_that_is_not_a_commit_was_skipped_not_failed():
    """The check that the named commits exist must be able to FAIL: a sha that is not a commit of this repository is reported, never skipped.
    (Where there is no `.git` at all, an export, the order test skips: nothing can be looked up.)"""
    if not (ROOT / ".git").exists():
        pytest.skip("no git history here (an export)")
    assert _not_commits(["deadbeef"]) == ["deadbeef"]
    assert _not_commits([BASE]) == []


def test_the_commits_named_in_the_entry_exist_and_the_revert_applied(tmp_path):
    """The order the entry states is applied at the commit that LAST EDITED THIS TEST (the entry's own commit, found from this file's own history:
    at a join head with other items merged `HEAD` holds their changes too, and an order for this item's commits cannot leave `src` equal to the base
    there). That commit is reverted first, as the entry says, then every commit it names; the whole tree is then the text of the base `20529576`.
    A named sha that is not a commit FAILS the test when `.git` exists. It skips only where there is no git history at all (an export)."""
    hashes = re.findall(r"git revert --no-commit ((?:[0-9a-f]{8} ?)+)", ENTRY)
    assert len(hashes) == 1, ENTRY
    commits = hashes[0].split()
    assert len(commits) == 12, commits
    if not (ROOT / ".git").exists():
        pytest.skip("no git history here (an export): the commits cannot be looked up")
    # 27 Nov 2026 (RL, the build of the two Monday rules): that build edited this file (the range of the entry), so "the commit that last edited this test" moved
    # past the entry; the anchor is pinned to the entry's own last commit, the pattern of the S1, C1 and STOP-10 entries.
    item_head = ORDER_AT
    missing = _not_commits([BASE, *commits])
    assert not missing, f"the entry names {missing}, which are not commits of this repository"
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone), ceiling=tmp_path)
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", item_head, ceiling=tmp_path).returncode == 0, "cannot check out the entry's commit"
    done = _git(clone, "revert", "--no-commit", item_head, *commits, ceiling=tmp_path)
    assert done.returncode == 0, f"git revert --no-commit {item_head} {' '.join(commits)} failed: {done.stdout[-200:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE, "--", "src", ceiling=tmp_path).returncode == 0, "src is not the code of the base after the revert"
    same = _git(clone, "diff", "--quiet", BASE, ceiling=tmp_path)
    assert same.returncode == 0, f"the tree is not the text of {BASE}: {_git(clone, 'diff', '--stat', BASE, ceiling=tmp_path).stdout[-400:]}"


def test_the_entry_said_the_helpers_were_named_for_a_guard_that_reads_names():
    """Third fix round, item 1: the entry says why the two recording helpers have no `long_term` in their names, that the guard's rule is
    untouched and that no exception was added. The names in the entry are the code's, and the old names are gone."""
    for needle in ("**The helpers' names, said plainly.**", "reads callee NAMES", "`Engine._note_stop_sale` and `app._seed_stop_sales`",
                   "they record a sale that already happened", "the guard and its rule (no shadow reading reaches `long_term`'s decision) are untouched, and no exception was added to it"):
        assert needle in ENTRY, needle
    assert "_note_long_term_stop" not in ENTRY and "_seed_long_term_stops" not in ENTRY
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    app = (ROOT / "src" / "tbot" / "app.py").read_text()
    assert "def _note_stop_sale(" in engine and "def _seed_stop_sales(" in app
    assert "_note_long_term_stop" not in engine and "_seed_long_term_stops" not in app
