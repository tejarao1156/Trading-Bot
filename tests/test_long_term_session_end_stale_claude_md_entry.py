"""The CLAUDE.md entry of LONG-TERM-SESSION-END-STALE (24 Nov 2026), and its dated pointer, held to the code.

The entry says what the operator said and did not say, what was read into it, the exception it makes to a rule of this file, what it
changes, what it does not cover, how to put it back. These tests read text, so each says what it protects, and each number the entry
states is held to the constant in the code. Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import datetime as dt
import os
import pathlib
import re
import subprocess

import pytest

from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import (
    EXIT_CONCESSION_CAP,
    EXIT_CONCESSION_FLOOR_FRACTION,
    EXIT_CONCESSION_PER_UNFILLED,
    LONG_TERM_SESSION_END_STALE,
    exit_concession_ticks,
    exit_limit,
)
from tests.test_risk_rules import quote

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
THIS = "tests/test_long_term_session_end_stale_claude_md_entry.py"
BASE = "20529576"
"""The live ``base_tsla`` the item was built on. The revert order is applied at the entry's own commit and must give this tree."""


def _flat(text: str) -> str:
    return " ".join(text.split())


START = "- **A close sale off the last known bid"
END = "- **One give-back record and one trend record for each `long_term` lot"
ENTRY = _flat(CLAUDE[CLAUDE.index(START):CLAUDE.index(END)])
SAME_DAY = _flat(CLAUDE[CLAUDE.index("- **`long_term` sells every lot the day it is bought (LONG-TERM-SAME-DAY"):
                       CLAUDE.index("- **No loss-triggered halt on paper, and R7 off for `long_term` buys")])
POINTER = '*Amended 24 Nov 2026 (LONG-TERM-SESSION-END-STALE; the entry "A close sale off the last known bid" below in this section).*'

# His words behind the same-day rule, copied from the LONG-TERM-SAME-DAY entry of this file (18 Nov 2026, 10:32 ET).
HIS_RULE = "write a rule where it has to be sold in that day"
# The gap register he supplied (documents, not sentences typed in the session): copied from `docs/research/fixes-to-be-done-2026-11-24.md`.
REGISTER = ("Same-day sale with no fresh bid holds: a lot can pass the bell",
            "Session-end fires on the last known bid at 15:50 regardless of age",
            "reason long_term_session_end_stale",
            "Rollback: setting long_term_session_end_stale_ok false")


def test_the_operators_words_were_paraphrased_inside_quote_marks():
    """His 18 Nov words are quoted exactly, and they are in the LONG-TERM-SAME-DAY entry as he wrote them. The four register texts are
    quoted exactly and are said to be a document and not a sentence of his; where the file is on this machine they are found in it."""
    assert f'"{HIS_RULE}"' in ENTRY and HIS_RULE in SAME_DAY and "18 Nov 2026, 10:32 ET" in ENTRY
    for text in REGISTER:
        assert f'"{text}"' in ENTRY or text in ENTRY, text
    assert "That is a document of rows, not a sentence of his in the session transcript" in ENTRY
    register = ROOT / "docs" / "research" / "fixes-to-be-done-2026-11-24.md"
    if register.exists():
        source = _flat(register.read_text())
        for text in REGISTER:
            assert text in source, f"the entry quotes {text!r}, which the register does not hold"


def test_the_entry_said_the_operator_gave_words_about_the_rung():
    """He has given no words about this rung and no yes to building or running it. The entry says so, in those words, and names the
    defaults as the coordinator's and not his."""
    assert "**The operator's words: none about this rung.**" in ENTRY
    assert "he has said no yes to building or running this rung" in ENTRY
    assert "the coordinator's defaults, not his words" in ENTRY
    assert "Readings, said plainly" in ENTRY


def test_the_entry_hid_the_exception_to_the_fresh_bid_rule():
    """It says first, in capitals of the kind this file uses, that a LIMIT is struck from an OLD print, why, what bounds the price and
    what the rung cannot do."""
    assert "A stated exception to a rule of this file, said first." in ENTRY
    for words in ("sells only off a FRESH, PRINTED bid (30 s)", "strikes a LIMIT from an OLD print", "breaks the operator's same-day rule",
                  "What bounds the price", "What it cannot do", "it cannot fill a sale after 16:00",
                  "the venue fills at ITS bid, never at the print"):
        assert words in ENTRY, words


def test_the_numbers_in_the_entry_were_not_the_constants():
    """Each number the entry states is the constant or the arithmetic in the code."""
    assert lte.STALE_SALE_LEAD_MIN == 10.0 and "a fixed ten minutes before the calendar's close" in ENTRY
    assert "15:50 on a full day, 12:50 on a 13:00 close" in ENTRY
    assert exit_concession_ticks(lte.LongTermExitReason.SESSION_END_STALE, 3) == 6 and "six ticks for a must-fill reason" in ENTRY
    assert EXIT_CONCESSION_PER_UNFILLED == 0.05 and EXIT_CONCESSION_CAP == 0.50 and "(5% of the book a cycle, up to 50%" in ENTRY
    assert EXIT_CONCESSION_FLOOR_FRACTION == 0.85 and "never under 85% of the bid on the tick term" in ENTRY
    q = quote(occ_symbol="TSLA261218C00400000", expiry=dt.date(2026, 12, 18), strike=400.0, bid=10.00, ask=10.10, last=10.05,
              delta=0.35, open_interest=500)
    ladder = [exit_limit(q, "immediate", sellable=10.00, unfilled=n, concession_ticks=6) for n in range(10)]
    assert [round(x, 2) for x in ladder[:5]] == [9.70, 9.50, 9.00, 8.50, 8.00] and round(ladder[9], 2) == 5.50, ladder
    assert "9.70, 9.50, 9.00, 8.50, 8.00 ... 5.50" in ENTRY and "limit 9.70 on a 10.00 print" in ENTRY
    assert LONG_TERM_SESSION_END_STALE == "long_term_session_end_stale"
    assert "`long_term_session_end_stale_ok`" in ENTRY


def test_the_entry_said_the_rung_was_locked_to_paper_when_the_lead_is_not():
    """The key is pinned and the engine checks the profile again; the lead is a module constant, with no settings key of its own."""
    assert "**Not locked to paper in code beyond those pins, said plainly:**" in ENTRY
    import tbot.config as cfg

    assert "LONG_TERM_SESSION_END_STALE_PINNED" in ENTRY and "LONG_TERM_SESSION_END_STALE_ROLLBACK" in ENTRY
    assert cfg.LONG_TERM_SESSION_END_STALE_PINNED == {"long_term_session_end_stale_ok": False}
    assert [k for k in cfg.DEFAULTS if "session_end_stale" in k] == ["long_term_session_end_stale_ok"], "the lead has a settings key"
    assert "STALE_SALE_LEAD_MIN` (10) is a module constant, not a setting" in ENTRY
    assert cfg.DEFAULTS["long_term_session_end_stale_ok"] is True and "(3) The paper default is ON" in ENTRY


def test_the_known_limits_were_left_out_of_the_entry():
    """The gaps the brief found are said: the event-flatten and max-hold holds, a venue with no two-sided market, a sale that does not
    fill, the page alert that goes, the sandbox-only evidence, and the one thing not built for want of room."""
    for words in ("The event-flatten and max-hold rungs return their own HOLD", "the brief's question 4",
                  "A held read that answered \"no two-sided market\" this cycle is invisible to `decide`",
                  "A sale that does not fill leaves the lot overnight",
                  "from 15:50 the alert goes for a lot the rung is selling", "nothing is known of a deep limit on a real venue",
                  "42 characters under its 1,600-character prompt budget",
                  "Any edge: the effect is whether a lot is carried overnight"):
        assert words in ENTRY, words


def test_the_freeze_ripple_of_the_new_key_was_not_said():
    """A new ``DEFAULTS`` key moves the rule-loop freeze: the entry says the pin step runs again before any registration."""
    assert "A new `DEFAULTS` key moves the rule-loop freeze" in ENTRY
    assert "`scripts/registration_pin_step.py`) must run again before any registration" in ENTRY
    assert (ROOT / "scripts" / "registration_pin_step.py").exists()


def test_the_pointer_at_the_same_day_entry_was_missing():
    """The LONG-TERM-SAME-DAY entry says a due lot with no fresh printed bid HOLDS: a dated pointer says that no longer holds in the lead."""
    assert POINTER in SAME_DAY
    assert "no longer holds in the last ten minutes before the close" in SAME_DAY
    assert "The text above stays as the record of 18 Nov" in SAME_DAY


def _named(path: pathlib.Path) -> set[str]:
    return {n.name for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.FunctionDef)}


def test_the_entry_cited_a_file_or_a_test_that_does_not_exist():
    """Every ``src/``, ``tests/`` and tracked ``docs/`` path the entry names exists; every test it names is a function in one of the three
    test files the item added."""
    paths = set(re.findall(r"`((?:src/tbot|tests|scripts)/[A-Za-z0-9_./]+\.(?:py|html))`", ENTRY))
    paths |= set(re.findall(r"`(docs/long-term\.md)`", ENTRY))
    assert paths, "the entry names no file"
    for path in sorted(paths):
        assert (ROOT / path).exists(), f"the entry names {path}, which does not exist"
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", ENTRY))
    assert len(named) >= 20, named
    have = set()
    for name in ("tests/test_long_term_session_end_stale.py", "tests/test_long_term_session_end_stale_config.py", THIS):
        have |= _named(ROOT / name)
    assert not (named - have), f"the entry names tests that do not exist: {sorted(named - have)}"


def test_the_entry_order_sites_were_not_the_counts_the_code_has():
    """The entry says no order site was added: the counts are the engine's and the app's."""
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in ENTRY
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    app = (ROOT / "src" / "tbot" / "app.py").read_text()
    assert (engine.count("broker.submit("), engine.count("OrderIntent(")) == (3, 2)
    assert (app.count("broker.submit("), app.count("OrderIntent(")) == (0, 4)


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway shared clone, checked out at the commit that added this entry (found from this file's own history), with
    that commit reverted FIRST as the entry says: it applies with no conflict, and the whole tree is then the text of ``BASE``."""
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", ENTRY)
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 4, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    log = _git(ROOT, "log", "-1", "--format=%H", "--", THIS)
    item_head = log.stdout.strip()
    if log.returncode != 0 or not item_head:
        pytest.skip("this test file has no history here: the order is not applied")
    for sha in (BASE, *shas):
        if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            pytest.skip(f"{sha} is not a commit in this repository (a rebased or squashed history)")
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    if made.returncode != 0:
        pytest.skip(f"git clone --shared failed: {made.stderr.strip()[:120]}")
    if _git(clone, "checkout", "--detach", "-q", item_head).returncode != 0:
        pytest.skip("could not check out the entry commit in the clone")
    done = _git(clone, "revert", "--no-commit", item_head, *shas)
    assert done.returncode == 0, f"git revert --no-commit {item_head} {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
    same = _git(clone, "diff", "--quiet", BASE)
    assert same.returncode == 0, f"the tree is not the text of {BASE} after the revert order: {_git(clone, 'diff', '--stat', BASE).stdout[-400:]}"
    for path in ("tests/test_long_term_session_end_stale.py", "tests/test_long_term_session_end_stale_config.py", THIS,
                 "src/tbot/learning/long_term_session_end_stale_boot.py"):
        assert not (clone / path).exists(), f"{path} is still there after the revert order"
