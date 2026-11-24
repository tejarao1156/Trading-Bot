"""F11 (24 Nov 2026): the text of a refused held read says what happened, and names no cause.

THE MISTAKE. After an HTTP 401 on a held read the bot wrote, on the log, in the engine's finding and on the page:
"Webull refused access (HTTP 401, the credentials: no price check can work until the API key is fixed)". The second half is
a claim about the cause. The code cannot know the cause. On 23 Nov 2026 it was false: the key had answered a held read 43 s
before the first 401 (10:32:16 ET) and answered again at 10:38:14 ET; the 401 came inside a spell of read timeouts and HTTP
500. The operator read a dead key off a red row.

The new words state only facts the reader holds: the status, the vendor's own short error code, the kind of request, the
wall-clock time of the last held answer (Eastern time) or "none in this run", and what the bot does next. They claim no
cause and ask for no repair. The head words (``HELD_REFUSED_WORDS``) are unchanged, so the page's RED rule needs no edit.

Every test is named after a way this could have been built wrong. No network, no sleeping: the SDK client and both clocks
are fakes (the helpers of ``test_the_open_time_breaker.py`` and ``test_held_keep_trying_*``).
"""
from __future__ import annotations

import datetime as dt
import logging
import re

import pytest

import tbot.data.webull_quotes as wq
from tbot.data.held_read import HELD_REFUSED_WORDS, held_refusal_words
from tbot.web.api import DashboardState, WatchReading, _watch_health_row
from tests.test_held_keep_trying_quotes import _held_lines, _on, _symbols
from tests.test_held_keep_trying_reader import _held
from tests.test_held_read_engine import OCC
from tests.test_held_read_through_timeout_pause import consumer_hits

LOGGER = "tbot.data.webull_quotes"

# Words that name a cause or ask for a repair. None may appear in the text of a refusal.
CLAIM_WORDS = ("credential", "api key", "fixed", "permission", "a block", "block of", "restored", "a key", "your key")


class _Refused(Exception):
    """A venue answer the SDK raises as ``ServerException``: a status, the vendor's code and its message."""

    def __init__(self, status: int = 401, code: object = "UNAUTHORIZED",
                 msg: str = "Invalid credentials. Please verify your credentials"):
        super().__init__(f"HTTP Status: {status}, Code: {code}, Msg: {msg}")
        self.http_status = status
        self.error_code = code
        self.error_msg = msg


def _claims(text: str) -> list[str]:
    """The claim words in OUR words: what sits between the quotes is the vendor's own message, quoted, and is not ours."""
    low = re.sub(r'"[^"]*"', '""', text).lower()
    return [w for w in CLAIM_WORDS if w in low]


def _row(**over):
    now = dt.datetime(2026, 11, 23, 15, 0, 0, tzinfo=dt.UTC)
    state = DashboardState()
    state.watch = WatchReading(**{"state": "on", "reason": None, "status_at": now, "at": now, **over})
    return _watch_health_row(state, now)


# ==================================================================== the pure function
def test_a_401_on_a_held_read_told_the_operator_to_fix_the_key(caplog):
    """The ERROR line, the hold sentence the idle watch publishes and the text the engine's ``HELD READ:`` finding
    wraps (``HeldReadResult.skipped``) name no cause and ask for no repair."""
    q, _api, _clock = _on(lambda n, c: _Refused() if n == 1 else None)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(2))
    errors = [r.getMessage() for r in _held_lines(caplog) if r.levelno >= logging.ERROR]
    assert errors, "a refusal of access left no ERROR line"
    for text in (*errors, q.held_hold_reason()):
        assert HELD_REFUSED_WORDS in text and "HTTP 401" in text, text
        assert _claims(text) == [], (text, _claims(text))
    held, _q, _venue, _limiter, _clk, _log = _held(lambda n: _Refused() if n == 1 else None)
    held([OCC])
    second = held([OCC])                       # the engine's next read is held back: its finding wraps this text
    assert second.skipped and HELD_REFUSED_WORDS in second.skipped and _claims(second.skipped) == [], second.skipped


def test_the_401_text_did_not_say_when_the_key_last_answered(caplog):
    """Two answers, then a 401: the words carry the time of the LATER answer, in Eastern time. The fake wall clock
    reads 13:30:00 UTC + t seconds on 1 Oct 2026, which is 09:30:00 ET + t."""
    q, _api, clock = _on(lambda n, c: _Refused() if n == 3 else None, t=100.0)
    q.held_snapshot(_symbols(1))                         # answered at t=100  -> 09:31:40 ET
    clock.t = 150.0
    q.held_snapshot(_symbols(1))                         # answered at t=150  -> 09:32:30 ET
    clock.t = 160.0
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(1))                     # refused at t=160
    why = q.held_hold_reason()
    assert why is not None and "last held answer 09:32:30 ET" in why, why
    assert "09:31:40" not in why
    errors = [r.getMessage() for r in _held_lines(caplog) if r.levelno >= logging.ERROR]
    assert errors and "last held answer 09:32:30 ET" in errors[0], errors


def test_a_401_after_a_restart_named_a_time_it_never_saw(caplog):
    """No held answer since the process started: the words say so and name no time (unknown is not a time)."""
    q, _api, _clock = _on(lambda n, c: _Refused() if n == 1 else None)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(1))
    why = q.held_hold_reason()
    assert why is not None and "last held answer none in this run" in why, why
    assert " ET" not in why.split("last held answer")[1].split(";")[0], why
    assert q._held_last_answer_at is None


def test_the_401_stamp_was_written_in_utc():
    """A UTC stamp of 15:32:16 on 23 Nov is 10:32:16 Eastern (EST). One of 02:00 UTC on Sat 21 Nov is Fri 20 Nov 21:00 ET:
    a stamp that is not today in Eastern time carries its Eastern day and date (CLAUDE.md section 1)."""
    now = dt.datetime(2026, 11, 23, 15, 40, 0, tzinfo=dt.UTC)
    same_day = held_refusal_words(401, "UNAUTHORIZED", 2, dt.datetime(2026, 11, 23, 15, 32, 16, tzinfo=dt.UTC), now)
    assert "last held answer 10:32:16 ET)" in same_day, same_day
    earlier = held_refusal_words(401, "UNAUTHORIZED", 2, dt.datetime(2026, 11, 21, 2, 0, 0, tzinfo=dt.UTC), now)
    assert "last held answer Fri 20 Nov 21:00:00 ET)" in earlier, earlier
    # 02:00 UTC on the 24th is still the 23rd in Eastern time: the UTC date must not be the reading
    late = held_refusal_words(401, "UNAUTHORIZED", 2, dt.datetime(2026, 11, 24, 2, 0, 0, tzinfo=dt.UTC),
                              dt.datetime(2026, 11, 24, 2, 5, 0, tzinfo=dt.UTC))
    assert "last held answer 21:00:00 ET)" in late, late
    # an answer from before midnight Eastern, read just after it
    after = held_refusal_words(401, "UNAUTHORIZED", 2, dt.datetime(2026, 11, 24, 4, 59, 0, tzinfo=dt.UTC),
                               dt.datetime(2026, 11, 24, 5, 1, 0, tzinfo=dt.UTC))
    assert "Mon 23 Nov 23:59:00 ET" in after, after


def test_a_naive_stamp_was_read_as_a_time():
    """A naive stamp is an error, not a time (section 1): the words say the time is unknown."""
    text = held_refusal_words(401, "UNAUTHORIZED", 1, dt.datetime(2026, 11, 23, 10, 0, 0),
                              dt.datetime(2026, 11, 23, 15, 0, 0, tzinfo=dt.UTC))
    assert "10:00:00" not in text and "unknown" in text, text


def test_the_401_text_matched_a_log_parser(caplog):
    """No consumer of the log may match the refusal's ERROR line or its hold sentence: not the monitor's
    ``HTTP Status: (401|403)`` (that reads the VENDOR's text on the WARNING line), not the digest's ``breaker`` /
    ``consecutive`` / ``not asking again`` / ``no chain snapshot`` / ``Traceback``, and the line does not start
    ``held read:`` (the board counts those)."""
    q, _api, _clock = _on(lambda n, c: _Refused() if n == 1 else None)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(2))
    lines = [r.getMessage() for r in _held_lines(caplog) if r.levelno >= logging.ERROR]
    lines.append(q.held_hold_reason())
    assert len(lines) == 2
    for text in lines:
        assert consumer_hits(text) == [], (text, consumer_hits(text))
        assert "HTTP Status:" not in text and not text.startswith("held read:"), text
        for word in ("breaker", "consecutive", "not asking again", "no chain snapshot", "Traceback"):
            assert word not in text, (word, text)


def test_the_page_drew_the_new_401_words_as_alive():
    """The producer and the page share ``HELD_REFUSED_WORDS``: the words the reader writes now still draw the idle-gap
    watch RED. A test that builds its own sentence would pass for any text; this one takes the producer's."""
    q, _api, _clock = _on(lambda n, c: _Refused() if n == 1 else None)
    q.held_snapshot(_symbols(1))
    why = q.held_hold_reason()
    row = _row(skipped=why)
    assert row["status"] == "dead", row
    assert HELD_REFUSED_WORDS in row["detail"]


def test_a_403_text_still_claimed_a_cause(caplog):
    """HTTP 403 gets the same facts and no cause: it used to say "a key, a permission or a block of the source address"."""
    q, _api, _clock = _on(lambda n, c: _Refused(403, "FORBIDDEN", "forbidden") if n == 1 else None)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(3))
    why = q.held_hold_reason()
    assert why is not None and HELD_REFUSED_WORDS in why, why
    assert "HTTP 403 FORBIDDEN on a held read of 3 symbol(s)" in why, why
    assert _claims(why) == [], why
    assert 'the vendor\'s own message, quoted: "forbidden"' in why and "does not know the cause" in why
    errors = [r.getMessage() for r in _held_lines(caplog) if r.levelno >= logging.ERROR]
    assert errors and _claims(errors[0]) == [] and "HTTP 403 FORBIDDEN" in errors[0], errors


@pytest.mark.parametrize("code", ["A" * 25, "NOT A WORD", "UN\nAUTHORIZED", "UNAUTH;DROP", "", None, 401, b"X"],
                         ids=["25 chars", "space", "newline", "punctuation", "empty", "none", "int", "bytes"])
def test_a_long_vendor_code_reached_the_log_line(code):
    """The vendor's code is shown only when it is a short word of at most 24 ASCII letters, digits and underscores;
    anything else is left out (unknown is not a guess), and nothing the vendor wrote can break a log line."""
    text = held_refusal_words(401, code, 2, None, dt.datetime(2026, 11, 23, 15, 0, 0, tzinfo=dt.UTC))
    assert text.startswith(f"{HELD_REFUSED_WORDS} (HTTP 401 on a held read of 2 symbol(s)"), text
    assert "\n" not in text and "DROP" not in text and "A" * 25 not in text


def test_a_vendor_code_of_24_characters_was_left_out():
    now = dt.datetime(2026, 11, 23, 15, 0, 0, tzinfo=dt.UTC)
    assert "HTTP 401 " + "A" * 24 + " on" in held_refusal_words(401, "A" * 24, 1, None, now)
    assert "HTTP 401 UNAUTHORIZED on" in held_refusal_words(401, "UNAUTHORIZED", 1, None, now)
    assert "HTTP 401 on" in held_refusal_words(401, "Msg: Invalid credentials", 1, None, now)


def test_the_401_text_said_the_answer_does_not_say_why_beside_a_message(caplog):
    """23 Nov 2026: the vendor's answer was ``HTTP Status: 401, Code: UNAUTHORIZED, Msg: Invalid credentials. ...``. The first fix said
    "the answer does not say why", which is false when the answer carries a message (the review of 24 Nov, F11 finding 1). The words now
    print the vendor's own message, quoted, and say that the bot does not know the cause. The test fixture carries that message."""
    q, _api, _clock = _on(lambda n, c: _Refused() if n == 1 else None)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(2))
    why = q.held_hold_reason()
    quoted = '"Invalid credentials. Please verify your credentials"'
    assert quoted in why and "the vendor's own message, quoted:" in why and "the bot does not know the cause" in why, why
    assert "does not say why" not in why and _claims(why) == [], why
    errors = [r.getMessage() for r in _held_lines(caplog) if r.levelno >= logging.ERROR]
    assert errors and quoted in errors[0] and "does not say why" not in errors[0], errors
    held, _q, _venue, _limiter, _clk, _log = _held(lambda n: _Refused() if n == 1 else None)
    held([OCC])
    assert quoted in held([OCC]).skipped, "the engine's finding wraps the same words"


def test_a_refusal_with_no_message_claimed_the_answer_said_something():
    """No message on the answer (the 401 of the older tests carries none): the words say so, and still claim no cause."""
    text = held_refusal_words(401, "UNAUTHORIZED", 1, None, dt.datetime(2026, 11, 23, 15, 0, tzinfo=dt.UTC))
    assert "the answer carried no message" in text and "does not know the cause" in text and "quoted" not in text, text
    for blank in ("", "   ", None, 7, "\n\t"):
        text = held_refusal_words(401, "X", 1, None, None, message=blank)
        assert "the answer carried no message" in text, (blank, text)


def test_a_long_vendor_message_reached_the_log_line():
    """The vendor's message is quoted and cut to 80 characters; control characters, newlines and non-ASCII become spaces, double
    quotes become single quotes (one pair of quotes only), and nothing the vendor wrote can end the quote or the line."""
    now = dt.datetime(2026, 11, 23, 15, 0, tzinfo=dt.UTC)
    long = "Invalid credentials. " + "x" * 300
    text = held_refusal_words(401, "UNAUTHORIZED", 1, None, now, message=long)
    quoted = re.search(r'quoted: "([^"]*)"', text).group(1)
    assert len(quoted) == 80 and quoted.endswith("...") and quoted.startswith("Invalid credentials."), quoted
    nasty = 'bad "quote"\nsecond line\x00\x1b[31m caf\u00e9 \u2028 end'
    text = held_refusal_words(401, "UNAUTHORIZED", 1, None, now, message=nasty)
    assert "\n" not in text and "\x00" not in text and "\x1b" not in text and "\u2028" not in text and "\u00e9" not in text, repr(text)
    assert text.count('"') == 2, text
    assert "bad 'quote' second line" in text, text
    exact = held_refusal_words(401, "X", 1, None, now, message="a" * 80)
    assert 'quoted: "' + "a" * 80 + '"' in exact and "..." not in exact


@pytest.mark.parametrize("poison", ["HTTP Status: 401, Code: X", "breaker open", "3 consecutive failures", "not asking again for 900s",
                                    "no chain snapshot", "Traceback (most recent call last)", "BREAKER", "Not Asking Again"])
def test_a_vendor_message_matched_a_log_parser(poison):
    """A vendor message that holds a phrase a consumer of the log reads (the monitor's ``HTTP Status:``, the digest's ``breaker``,
    ``consecutive``, ``not asking again``, ``no chain snapshot``, ``Traceback``) is LEFT OUT whole (unknown is not a guess), and the
    same words as a vendor error code are left out too."""
    now = dt.datetime(2026, 11, 23, 15, 0, tzinfo=dt.UTC)
    text = held_refusal_words(401, "UNAUTHORIZED", 1, None, now, message=f"Invalid credentials. {poison}")
    assert poison.lower() not in text.lower() and "the answer carried no message" in text, text
    assert consumer_hits(text) == []


@pytest.mark.parametrize("code", ["breaker", "BREAKER", "consecutive", "Traceback", "Breaker_open"])
def test_a_vendor_code_matched_a_log_parser(code):
    """The review's note 3: a vendor ERROR CODE spelled like a phrase the digest reads would reach the ERROR line as a one-word code.
    It is left out like a message that holds one."""
    text = held_refusal_words(401, code, 1, None, dt.datetime(2026, 11, 23, 15, 0, tzinfo=dt.UTC))
    assert code.lower() not in text.lower() and text.startswith(f"{HELD_REFUSED_WORDS} (HTTP 401 on a held read of 1 symbol(s)"), text


def test_the_held_success_stamp_was_kept_after_the_mode_was_switched_off():
    """Switching the mode off forgets the stamp; switching it on again says "none in this run", not the old time."""
    q, _api, clock = _on(lambda n, c: _Refused() if n == 2 else None)
    q.held_snapshot(_symbols(1))
    assert q._held_last_answer_at is not None
    q.set_held_keep_trying(False)
    assert q._held_last_answer_at is None
    q.set_held_keep_trying(True)
    clock.t += 5.0
    q.held_snapshot(_symbols(1))                         # the 2nd request: refused
    assert "last held answer none in this run" in q.held_hold_reason()


def test_the_stamp_was_the_scans_answer_not_the_held_paths():
    """A scan answer says nothing about the held request: only the held path's answer is "the last held answer"."""
    q, _api, _clock = _on(lambda n, c: _Refused() if n == 2 else None)
    q.snapshot(_symbols(1))                              # the scan's request (n=1) is answered
    assert q._held_last_answer_at is None, "a scan answer was stamped as a held answer"
    q.held_snapshot(_symbols(1))                         # held request (n=2): refused
    assert "last held answer none in this run" in q.held_hold_reason()


def test_a_failed_held_request_moved_the_last_answer():
    """Only an answer moves the stamp: a timeout after an answer leaves it where it was."""
    q, _api, clock = _on(lambda n, c: wq_timeout() if n == 2 else (_Refused() if n == 3 else None), t=100.0)
    q.held_snapshot(_symbols(1))
    first = q._held_last_answer_at
    clock.t += 30.0
    q.held_snapshot(_symbols(1))                         # a timeout
    assert q._held_last_answer_at == first
    clock.t += 30.0
    q.held_snapshot(_symbols(1))                         # refused
    assert "last held answer 09:31:40 ET" in q.held_hold_reason(), q.held_hold_reason()


def wq_timeout():
    from tests.test_the_open_time_breaker import _timeout
    return _timeout()


def test_the_words_have_one_spelling():
    """The producer builds its words through ``held_refusal_words`` (one function, one spelling): the hold sentence
    carries exactly what the function returns for the stored facts."""
    q, _api, _clock = _on(lambda n, c: _Refused() if n == 1 else None)
    q.held_snapshot(_symbols(2))
    expected = held_refusal_words(401, "UNAUTHORIZED", 2, None, wq.dt.datetime(2026, 10, 1, 13, 31, 40, tzinfo=wq.dt.UTC),
                                  message="Invalid credentials. Please verify your credentials")
    assert expected in q.held_hold_reason(), (expected, q.held_hold_reason())
