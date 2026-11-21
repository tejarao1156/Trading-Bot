"""PAPER-6, GA-C4 and the SPY/QQQ comment (gap hunt, 20 Nov 2026), named after the mistake.

``LONG_TERM_ROLLBACK`` is described in ``config.py`` as "the entry off, its capital at zero". R21
(``tbot.risk.rules.r21_long_term_capital_envelope``) reads a zero or a missing
``long_term_capital_dollars`` as NO envelope, so that one row, set to 0, REMOVES the cap; it does
not stop the strategy. The one off switch is ``long_term_enabled`` false, then a restart. The same
text named a daily cap of 2 (the shipped default is 10 since LONG-TERM-FIRES-10), and the comment
above the watcher's dials still said the watcher reads SPY and QQQ bars (it reads TSLA only since
N13, 20 Nov 2026, and the twelve per-symbol dials are inert).

The truths are taken from the code that produces them (R21 itself, ``DEFAULTS``,
``WATCHED_SYMBOLS``); only the words in ``config.py`` are read as text.
"""
from __future__ import annotations

import re
from pathlib import Path

from tbot import config as config_module
from tbot.config import DEFAULTS, LONG_TERM_ROLLBACK
from tbot.risk.rules import r21_long_term_capital_envelope
from tbot.shadow_learning.compute.macd_rsi_watch import WATCHED_SYMBOLS
from tests.test_long_term_capital_envelope import _candidate
from tests.test_risk_rules import account, ctx

SOURCE = Path(config_module.__file__).read_text(encoding="utf-8")


def _between(start: str, end: str) -> str:
    i = SOURCE.index(start)
    j = SOURCE.index(end, i)
    return SOURCE[i:j]


def _rollback_text() -> str:
    """The rollback docstring and the DEFAULTS comment that restates it."""
    docstring = _between("LONG_TERM_ROLLBACK: dict[str, Any] = {", "LONG_TERM_SAME_DAY_PINNED")
    comment_at = SOURCE.index("is four rows to SET")
    comment = SOURCE[comment_at:comment_at + 700]
    return docstring + "\n" + comment


def test_the_capital_row_at_zero_is_no_envelope_in_r21_not_a_stop():
    """The truth the text must say, from R21 itself: capital 0 with $99,999 already open still
    passes, so the row set to zero removes the cap."""
    c = ctx(account=account(long_term_open_cost=99_999.0),
            config={"long_term_capital_dollars": LONG_TERM_ROLLBACK["long_term_capital_dollars"]})
    verdict = r21_long_term_capital_envelope(_candidate("TSLA260925C00440000", 440.0), c)
    assert verdict.passed, "R21 stopped an entry on a capital of 0; the premise of this test moved"


def test_the_long_term_rollback_text_named_the_capital_row_as_a_stop():
    text = _rollback_text()
    flat = " ".join(text.replace("#", " ").split())
    assert "capital at zero" not in flat, "the capital row at zero is still described as a stop"
    assert "no envelope" in flat, "the text must say R21 reads a capital of 0 as no envelope"
    assert re.search(r"`?long_term_enabled`?\s+false", flat), flat
    assert "only" in flat.lower() and "off switch" in flat.lower(), (
        "the text must name long_term_enabled false as the ONLY off switch")


def test_the_rollback_text_gave_a_daily_cap_of_two_where_the_default_is_ten():
    docstring = _between("LONG_TERM_ROLLBACK: dict[str, Any] = {", "LONG_TERM_SAME_DAY_PINNED")
    fires = DEFAULTS["long_term_max_fires_per_day"]
    capital = DEFAULTS["long_term_capital_dollars"]
    cost = DEFAULTS["long_term_max_cost_per_contract"]
    assert f"(ON, ${capital:,.0f}, ${cost:,.0f}, {fires})" in docstring, (
        "the defaults the rollback names must be the shipped ones")


def test_a_comment_still_said_the_watcher_reads_spy_and_qqq_bars():
    assert WATCHED_SYMBOLS == ("TSLA",), "N13 moved: this comment test must be read again"
    comment = _between("# --- the MACD/RSI pages and the",
                       '"macd_rsi_watch_enabled": True,')
    flat = " ".join(comment.replace("#", " ").split())
    assert "TSLA only" in flat, "the comment must say the watcher reads TSLA only (N13)"
    assert "inert" in flat.lower(), "the comment must say the SPY/QQQ per-symbol dials are inert"
    assert "reads SPY and QQQ one-minute bars" not in flat, (
        "the present-tense claim that the watcher reads SPY and QQQ bars is still there")
    dials = _between('"macd_rsi_watch_cooloff_min": 15.0,', '"macd_rsi_spy_rsi_low": 0.0,')
    assert "inert" in " ".join(dials.replace("#", " ").split()).lower(), (
        "the comment above the twelve per-symbol dials must say they are inert")
