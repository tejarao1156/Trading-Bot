"""HELD-READ-EVERY-5S (22 Nov 2026), what the page is told: a refused credential is RED, a rate-limit wait is
amber, and the words are the reader's own.

The held read no longer stops for a slow host, so the page has to say what DOES stop it. The idle-gap watch
publishes the reader's words as the reading's ``skipped`` text; ``/api/health`` draws the watch row from it.
A refused credential (HTTP 401 or 403) means no price check can work and is the one reading drawn red; a wait
after a rate limit (HTTP 429) is "degraded", like any tick that sent nothing. Display only: no new field,
route or control.
"""
from __future__ import annotations

import datetime as dt

from tbot.data.held_read import HELD_RATE_LIMIT_WAIT_WORDS, HELD_REFUSED_WORDS
from tbot.web.api import DashboardState, WatchReading, _watch_health_row

NOW = dt.datetime(2026, 11, 23, 15, 0, 0, tzinfo=dt.UTC)


def _row(**over):
    state = DashboardState()
    state.watch = WatchReading(**{"state": "on", "reason": None, "status_at": NOW, "at": NOW, **over})
    return _watch_health_row(state, NOW)


def test_a_refused_credential_was_drawn_as_a_slow_tick():
    row = _row(skipped=f"api.webull.com: {HELD_REFUSED_WORDS} (HTTP 401): no price check can work until the "
                       f"API key is fixed; trying again in 40s (at 10:02:10 ET)")
    assert row["status"] == "dead", row
    assert HELD_REFUSED_WORDS in row["detail"]
    stopped = _row(state="stopped", reason=f"{HELD_REFUSED_WORDS} (HTTP 403)")
    assert stopped["status"] == "dead", stopped


def test_a_rate_limit_wait_was_drawn_as_healthy_or_dead():
    row = _row(skipped=f"api.webull.com: {HELD_RATE_LIMIT_WAIT_WORDS}, 40s more, and then the held read goes "
                       f"back to every read (resumes at 10:02:10 ET; 1 rate limit(s) in a row)")
    assert row["status"] == "degraded", row
    assert HELD_RATE_LIMIT_WAIT_WORDS in row["detail"]


def test_a_ticking_watch_was_drawn_as_a_fault():
    assert _row()["status"] == "healthy"
    assert _row(skipped="no answer for 18s, 4 attempt(s); last: read timeout")["status"] == "degraded"


def test_a_stopped_watch_with_no_credential_words_stayed_unknown():
    """Row 19's states are what they were: a stopped watch is not drawn as a fault."""
    assert _row(state="stopped", reason="api.webull.com: breaker open (20s)")["status"] == "unknown"


def test_the_switches_page_had_no_words_for_the_new_key():
    """The Switches page says what each switch is in plain sentences (UI-N9): at most 25 words a sentence, no
    semicolon, and the words a reader needs (paper only, the 60 s wait, what stays strict, no order)."""
    import re

    from tbot.web.api import _SWITCH_WHAT

    text = _SWITCH_WHAT["held_read_keep_trying"]
    assert ";" not in text and "—" not in text
    for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()):
        limit = 20 if sentence.startswith("To ") else 25
        assert len(sentence.split()) <= limit, (len(sentence.split()), sentence)
    for part in ("paper only", "60 seconds", "chain scan", "places no order", "prod profile always sets"):
        assert part in text, part
