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

from tbot.data.held_read import HELD_RATE_LIMIT_WAIT_WORDS, HELD_REFUSED_WORDS, held_refusal_words
from tbot.web.api import DashboardState, WatchReading, _watch_health_row

NOW = dt.datetime(2026, 11, 23, 15, 0, 0, tzinfo=dt.UTC)


def _row(**over):
    state = DashboardState()
    state.watch = WatchReading(**{"state": "on", "reason": None, "status_at": NOW, "at": NOW, **over})
    return _watch_health_row(state, NOW)


def test_a_refused_access_was_drawn_as_a_slow_tick():
    """F11: the fixture is the producer's own sentence (``held_refusal_words``), not a hand-typed one, so the test
    reads what the reader writes. The old name said "credential": the claim the words no longer make."""
    row = _row(skipped=f"api.webull.com: {held_refusal_words(401, 'UNAUTHORIZED', 2, None, NOW)}; "
                       f"trying again in 40s (at 10:02:10 ET)")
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


def test_the_dead_feed_text_said_row_19s_rule_while_the_key_was_on():
    """Fix round 1, S1. The red DEAD FEED strip is the operator's answer to "why is my lot not priced". It said which pauses
    skip the held read as row 19 left them, which is false with ``held_read_keep_trying`` on (the paper default). Both states
    are said, each under its own condition, and the pins of row 19 and of P6 stay true."""
    import pathlib

    html = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text()
    start = html.index("const deadFeedStops=")
    block = html[start:html.index(";", html.index("See \\\"A HELD LOT CANNOT BE SOLD NOW", start))]
    assert "With held_read_keep_trying off" in block and "With held_read_keep_trying on" in block, block
    off_half = block[block.index("With held_read_keep_trying off"):block.index("With held_read_keep_trying on")]
    on_half = block[block.index("With held_read_keep_trying on"):]
    for must in ("its own pause is open", "rate limit (HTTP 429)", "a server error", "a 401", "an unclassified error",
                 "a connection error"):
        assert must in off_half, must
    for must in ("rate-limit wait (HTTP 429)", "refused-access hold (HTTP 401 or 403)", "asks once more"):
        assert must in on_half, must
    assert "its own pause is open" not in on_half, "the key-on half repeated row 19's rule"
    assert "one request for all held lots that need a quote" in block and "only while held_read_mode is act" in block
