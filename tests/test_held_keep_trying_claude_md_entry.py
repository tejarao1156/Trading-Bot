"""The CLAUDE.md entry of HELD-READ-EVERY-5S (22 Nov 2026), and its dated pointers, held to the code.

The entry says what the operator said, what was read into it, what is NOT built, what the key does, how to put it back and
what the integrator must still do (apply ``hunks/app-py.patch``). These tests read text, so each says what it protects, and
hold each number the entry states to the constant in the code. Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

import tbot.config as cfg
import tbot.data.webull_chain as wc
import tbot.data.webull_held_read as whr
import tbot.data.webull_quotes as wq
from tests._order_sites import assert_order_sites

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()


def _flat(text: str) -> str:
    return " ".join(text.split())


START = "- **The held read keeps trying (HELD-READ-EVERY-5S, 22 Nov 2026)"
END = "- **A fresh price before a `long_term` buy, and one re-send after a cancel"
ENTRY = _flat(CLAUDE[CLAUDE.index(START):CLAUDE.index(END)])
MARK = "*Amended 22 Nov 2026 (HELD-READ-EVERY-5S"


def test_the_operators_words_were_paraphrased_inside_quote_marks():
    """His three messages are quoted exactly, each with its time from the session transcript (fix round 1, S2): 13:37:36 ET the
    order, 13:39:22 ET "yes and next item" (the rate-limit exception), 13:58:20 ET "go with your recommendation", which the
    entry reads as one loop with no worker thread and no selling between cycles and so closes the brief's Q1 and Q2. No guessed
    minute and no "not recorded" remain."""
    assert ("13:37:36 ET" in ENTRY and
            "\"it have to keep on trying never stop trying it have to try every 5 sec for holding items\"" in ENTRY)
    assert "13:39:22 ET" in ENTRY and "\"yes and next item\"" in ENTRY
    assert "13:58:20 ET" in ENTRY and "\"go with your recommendation\"" in ENTRY
    assert "13:4x" not in ENTRY and "NOT in this branch" not in ENTRY and "no answer is on record" not in ENTRY
    assert "closes the brief's questions Q1 and Q2" in ENTRY
    assert "Readings, said plainly" in ENTRY


def test_the_entry_called_a_read_every_five_seconds_a_read_every_five_seconds():
    """He said "every 5 sec". One thread cannot do it through the whole minute, and the entry says so in capitals, with the
    reason and the number, and that no second thread is built."""
    assert "It is NOT a read every 5 s through the whole minute" in ENTRY
    assert "about 22 s of each minute" in ENTRY and "5 to 6 reads a minute" in ENTRY
    assert "Not built, on purpose" in ENTRY
    for built_not in ("A worker thread for price reads", "Design B", "selling between cycles"):
        assert built_not in ENTRY, built_not


def test_the_numbers_in_the_entry_were_not_the_constants():
    """Each number the entry states is the constant in the code."""
    assert wq.HELD_RATE_LIMIT_LADDER_S == (60.0, 120.0, 300.0, 900.0)
    assert "**60 s**, then **120 s, 300 s and 900 s**" in ENTRY
    assert wq.HELD_RATE_LIMIT_FORGET_S == 1800.0 and "more than 1800 s ago" in ENTRY
    assert wq.HELD_AUTH_RETRY_S == 60.0 and "waits 60 s, writes an ERROR" in ENTRY
    assert whr.HELD_RETRY_WITHIN_S == 4.0 and "only within 4 s of the first request's start" in ENTRY
    assert wq.HELD_EPISODE_GAP_S == 300.0 and "no held read failed for 300 s" in ENTRY
    assert wc.WATCH_UNKNOWN_SCAN_REQUESTS == 40 and "as 40 requests" in ENTRY
    assert wq.HELD_EPISODE_ERROR_AFTER_S == 300.0 and "ONE ERROR after 300 s" in ENTRY
    assert wq.HELD_EPISODE_SUMMARY_S == 60.0 and "one INFO summary a minute" in ENTRY
    assert cfg.DEFAULTS["held_read_keep_trying"] is True


def test_the_entry_said_the_constants_were_locked_to_paper_when_they_are_not():
    """The key is pinned; the constants are not, and nothing in ``config.py`` names them."""
    assert "Not locked to paper in code, said plainly, for the constants" in ENTRY
    config_src = pathlib.Path(cfg.__file__).read_text()
    for name in ("HELD_RATE_LIMIT_LADDER_S", "HELD_AUTH_RETRY_S", "HELD_RETRY_WITHIN_S",
                 "WATCH_UNKNOWN_SCAN_REQUESTS", "HELD_RATE_LIMIT_FORGET_S"):
        assert name not in config_src, f"config.py now names {name}: the entry's claim is stale"
    assert "HELD_READ_KEEP_TRYING_PINNED" in ENTRY and "`is not`" in ENTRY


def test_the_entry_did_not_tell_the_integrator_about_the_app_hunk():
    """``src/tbot/app.py`` is not edited here. The entry names the patch, what it holds, the baseline lines to remove and the
    tests that fail until it is applied."""
    assert "hunks/app-py.patch" in ENTRY and "hunks/app-py-2.patch" in ENTRY and "`patch -p1`" in ENTRY
    assert "`_watch_gate` asking `builder.watch_gate_reason()`" in ENTRY
    assert "five `# pending G-HELDKEEP` lines" in ENTRY and "plain `set_held_keep_trying` line" in ENTRY
    assert "`test_JOIN_HUNK_app_py_*`" in ENTRY and "a green suite without them is not a finished join" in ENTRY
    assert (ROOT / "hunks" / "app-py.patch").is_file()


def test_the_rollback_was_not_one_row():
    assert "`held_read_keep_trying` false" in ENTRY and "`HELD_READ_KEEP_TRYING_ROLLBACK`" in ENTRY
    assert "`standing_rollback_rows` keeps it through a bare `config_sync --apply`" in ENTRY
    assert "973d15e3" in ENTRY and "newest first" in ENTRY


def test_the_commits_named_in_the_entry_exist():
    """Every 8-hex-digit commit in the rollback sentence is in this repository's history.

    In a `git archive` export there is no history and nothing to look up: the test skips there, as the other entry tests
    do (join fix D of wave 4, 23 Nov 2026: the full suite runs on an export, where `git cat-file` answers 128)."""
    block = ENTRY[ENTRY.index("**Rollback.**"):ENTRY.index("**Deployment.**")]
    hashes = re.findall(r"`([0-9a-f]{8})`", block)
    assert len(hashes) >= 3, block
    if subprocess.run(["git", "rev-parse", "--git-dir"], cwd=ROOT, capture_output=True).returncode != 0:
        pytest.skip("no git history here (an export): the commits cannot be looked up")
    for h in hashes:
        done = subprocess.run(["git", "cat-file", "-e", f"{h}^{{commit}}"], cwd=ROOT, capture_output=True)
        assert done.returncode == 0, f"{h} is not a commit of this repository"


def test_the_four_pointers_were_not_dated():
    """The row-19 entry, HELD-WATCH-ACT, N16 and R4 each carry a dated pointer to this entry; the text they amend stays."""
    assert CLAUDE.count(MARK) == 4, CLAUDE.count(MARK)
    for needle in ("a 429 opens the reader's breaker for 900 s, a quarter hour with no option book and every held position unpriced",
                   "that blinds this read too",
                   "the most one cycle sends is one request",
                   "`test_the_held_gate_gained_a_second_caller`",
                   "A Sell does not bypass a rate-limit wait"):
        assert needle in _flat(CLAUDE), needle


def test_the_entry_said_the_retry_added_an_order():
    """The retry is a request to the market-data host. The entry says the order-site counts, and they are the code's."""
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in ENTRY
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    app = (ROOT / "src" / "tbot" / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)


def test_the_entry_hid_what_the_fix_round_changed():
    """Fix round 1 declares what the review found and the choices made: the exit requote keeps trying for every paper
    strategy's lot (N1), the retry is capped at 4 s and ``LANE_MIN_ROOM_S`` is not retuned, with the worst case (N2), the
    ladder keeps the brief's "any answer resets" and a flapping vendor keeps it at 60 s (N5), a held 429 keeps the scan blind
    longer (N6), 403 is drawn as refused access, not as a key fault (N7), the failure episode ends after a quiet gap (S3)."""
    assert "exit requote" in ENTRY and "every paper strategy" in ENTRY and "only `long_term` trades on paper" in ENTRY
    assert "capped" in ENTRY and "`LANE_MIN_ROOM_S`" in ENTRY and "9 s" in ENTRY and "6.2 s" in ENTRY
    assert "flapping" in ENTRY and "any answer resets" in ENTRY
    assert "t+960" not in ENTRY and "60 s longer" in ENTRY
    assert "refused access" in ENTRY and "a block" in ENTRY
    assert "refused credential" not in ENTRY, "the entry still calls a 403 a refused credential"
    assert "an unclassified failure" in ENTRY and "new episode" in ENTRY
