"""R17-EVERY-REPORT (21 Nov 2026): the words that describe R17's same-day allowance follow the rule.

Three texts said the allowance "ended with the report of 22 Oct 2026" or covers "the one
authorised report": a typed date inside a sentence (RULES-1, P8). The allowance now covers every
report, so those sentences are false. The cure is not another typed sentence: the text is built
from the function R17 asks (``same_day_cutoff``) and from the constants the rule is made of
(``SAME_DAY_ENTRY_CUTOFF``, ``ExitRules``, ``PRE_RELEASE_DAYS``). The tests change the rule under
the text and demand that the text change with it.

Sites (the research brief, section 2.2a): T1 ``full_blackout_reason``; T2 the SAME-DAY boot and
Switches sentence; T3 the MACD/RSI switch text; T4 and T5 the mode table; T6 the strategies row.
T7, the MACD/RSI boot line in ``app.py``, is a join hunk with its own test (``hunks/``).
"""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import datetime as dt
import functools
import re
from pathlib import Path

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.data.events import (
    MACRO_SCHEDULE,
    TSLA_SCHEDULE,
    ScheduledEvent,
    earnings_coverage,
    same_day_cutoff,
)
from tbot.market_calendar import ET, session_for
from tbot.risk import r17_report
from tbot.risk.exits import ExitRules
from tbot.risk.r17_report import (
    SAME_DAY_SCOPE,
    earnings_blackout_reading,
    full_blackout_reason,
    next_report_sentence,
    same_day_scope_words,
)
from tests.test_p21_page_api_texts import _catalogue, _switch_what

SRC = Path(__file__).resolve().parents[1] / "src"
FIXED_NOW = dt.datetime(2026, 11, 22, 12, 0, tzinfo=ET)

STALE = ("ended", "authorised", "authorized", "22 Oct", "one earlier report", "approved for one",
         "until the operator renews", "the one report")
"""Words of the one-report allowance. None may stand in a text that describes the renewed rule."""


@contextlib.contextmanager
def _clock():
    """The texts read the clock to find the next report; the tests hold it still."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(r17_report, "_now", lambda: FIXED_NOW)
        yield


def _held(fn):
    """Run a test with the clock held. A decorator and not an autouse fixture, because the January
    edit check calls every test of this module as a plain function, with no fixture."""
    @functools.wraps(fn)
    def wrapper():
        with _clock():
            return fn()
    return wrapper


def _next_event() -> ScheduledEvent:
    event = earnings_coverage(FIXED_NOW, quiet=True).event
    assert event is not None
    return event


def _stamp(moment: dt.datetime) -> str:
    return moment.astimezone(ET).strftime("%a %d %b %Y %H:%M ET")


def _reading(mode: str = "same_day") -> dict:
    config = {**load_config(env={}), "earnings_blackout_mode": mode}
    return earnings_blackout_reading(config, DEFAULTS, {}, {}, now=FIXED_NOW)


def _macd_text(mode: str = "same_day") -> str:
    return _switch_what({"macd_rsi_enabled": True, "macd_rsi_mode": "shadow",
                         "earnings_blackout_mode": mode})


def _assert_not_stale(text: str, where: str) -> None:
    low = text.lower()
    for word in STALE:
        assert word.lower() not in low, f"{where} still says {word!r}: {text}"


@_held
def test_the_switch_text_said_the_allowance_ended_while_the_rule_allowed_it():
    """T2, T3: the next report is a 16:05 ET report dated after 22 Oct 2026. ``same_day_cutoff``
    gives it a cut-off, so the switch text and the boot reading must say that cut-off, from that
    function. Then the rule is changed under them (a later limit, as a stand-in): a text that does
    not change with it fails. The old P8 test asserted a typed date instead."""
    event = _next_event()
    cutoff = same_day_cutoff(event)
    assert cutoff is not None, "the premise: the renewed rule gives the next report a cut-off"
    stamp = _stamp(cutoff)

    switch, reading = _macd_text(), _reading()
    assert stamp in switch, switch
    assert stamp in reading["text"], reading["text"]
    _assert_not_stale(switch, "the MACD/RSI switch text")
    _assert_not_stale(reading["text"], "the boot and Switches sentence")
    assert "event blackout" in switch and "earnings and deliveries" in switch

    # the rule changes: the same renderers must now say the full blackout, and its reason
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(r17_report, "same_day_cutoff", lambda _event: None)
        changed_switch, changed = _macd_text(), _reading()
    reason = full_blackout_reason(event)
    assert stamp not in changed_switch and reason in changed_switch, changed_switch
    assert stamp not in changed["text"] and reason in changed["text"], changed["text"]


@_held
def test_the_next_report_sentence_was_typed_not_read_from_the_rule():
    """The one builder: it says the cut-off the function returns, the confirmation of the row, and
    the full-blackout reason when the function returns ``None``. A calendar that cannot answer is
    said as that, never as a date."""
    event = _next_event()
    sentence = next_report_sentence()
    assert event.name in sentence and _stamp(event.when) in sentence
    assert _stamp(same_day_cutoff(event)) in sentence
    assert ("NOT confirmed" in sentence) == (not event.confirmed)
    # a guess names its cliff: nobody has confirmed the date, so R17 refuses everything from it
    assert ("If nobody confirms that date" in sentence) == (not event.confirmed), sentence
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(r17_report, "same_day_cutoff", lambda _e: None)
        assert full_blackout_reason(event) in next_report_sentence()
    far = dt.datetime(2040, 1, 1, tzinfo=ET)          # past every row: the calendar cannot answer
    assert "cannot name the next" in next_report_sentence(now=far)
    assert not re.search(r"\b20\d\d\b", next_report_sentence(now=far).split("(")[0])


@_held
def test_the_allowance_text_said_a_scope_the_rule_does_not_have():
    """The generic lines (T2, T4 to T6) say "every Tesla earnings report that lands at or after
    the close of its own day". That claim is checked against the rule, by a sweep built by code:
    every weekday of 2027 to 2035 as an after-the-close report, confirmed or not, gets a cut-off;
    a report one minute before its own close, a deliveries row and a macro row get none. If a
    later change adds a limit (a date, a confirmed-only rule), this fails until the phrase moves."""
    assert SAME_DAY_SCOPE == ("every Tesla earnings report that lands at or after the close of its "
                              "own day")
    day, covered = dt.date(2027, 1, 1), 0
    while day <= dt.date(2035, 12, 31):
        session = session_for(day)
        if session is not None:
            for confirmed in (True, False):
                after = ScheduledEvent("sweep", dt.datetime.combine(day, dt.time(16, 5), tzinfo=ET),
                                       "earnings", source="test fixture", confirmed=confirmed)
                assert same_day_cutoff(after) is not None, (day, confirmed)
                covered += 1
            inside = ScheduledEvent("sweep inside", session.close - dt.timedelta(minutes=1),
                                    "earnings", source="test fixture", confirmed=True)
            assert same_day_cutoff(inside) is None, day
        day += dt.timedelta(days=1)
    assert covered > 4000
    for row in (*[e for e in TSLA_SCHEDULE if e.kind == "deliveries"], MACRO_SCHEDULE[0]):
        assert same_day_cutoff(row) is None, row.name

    from tbot.web.api import _MODE_VALUE_SAYS, _MODE_WHAT

    for where, text in (
            ("the generic words", same_day_scope_words()),
            ("the mode table, whole", _MODE_WHAT["earnings_blackout_mode"]),
            ("the mode table, same_day", _MODE_VALUE_SAYS["earnings_blackout_mode"]["same_day"]),
            ("the strategies row", _catalogue({"earnings_blackout_mode": "same_day"})[
                "r17_same_day"]["description"])):
        assert SAME_DAY_SCOPE in text, (where, text)
        _assert_not_stale(text, where)


@_held
def test_the_mode_page_said_one_authorised_report():
    """T4 and T5: the Switches page's mode lines. The old words were "for the one authorised
    report (paper only)"; the full line keeps its other half."""
    from tbot.web.api import _MODE_VALUE_SAYS, _MODE_WHAT

    whole = _MODE_WHAT["earnings_blackout_mode"]
    assert whole.startswith("full: R17 refuses every new position inside the earnings window.")
    assert "paper only" in whole
    said = _MODE_VALUE_SAYS["earnings_blackout_mode"]
    assert said["full"] == "R17 refuses every new position inside the earnings window."
    assert "paper only" in said["same_day"]
    for text in (whole, said["same_day"]):
        _assert_not_stale(text, "the mode table")


@_held
def test_the_strategies_row_said_the_report_day_only():
    """T6: "on the report's own trading day" described the cut-off, not the allowance. The allowance
    is the days before and after the report; the report day is its exception."""
    row = _catalogue({"earnings_blackout_mode": "same_day"})["r17_same_day"]
    assert "own trading day, as long as" not in row["description"]
    assert same_day_scope_words() in row["description"] or SAME_DAY_SCOPE in row["description"]
    off = _catalogue({"earnings_blackout_mode": "full"})["r17_same_day"]
    assert off["status"] != row["status"]


@_held
def test_the_boot_line_called_the_allowance_one_report():
    """T2 on the boot line: it names the renewed scope and no dated limit."""
    text = _reading()["text"]
    assert SAME_DAY_SCOPE in text
    _assert_not_stale(text, "the boot line")
    assert "To go back: set earnings_blackout_mode full and restart" in text
    full = _reading("full")["text"]
    assert full.startswith("FULL.") and SAME_DAY_SCOPE not in full


@_held
def test_the_scope_words_said_covers_for_allows_and_closes_for_tries():
    """Review N2. "In same-day mode, R17 covers every Tesla earnings report" read as "blocks": the
    allowance is said as an allowance, as the mode table says it. And "the session-end flatten
    closes every lot the same day" is stronger than ``long_term`` can keep (it sells only off a fresh
    printed bid), so the flatten is said to try."""
    words = same_day_scope_words()
    assert f"R17 allows a same-day entry for {SAME_DAY_SCOPE}." in words, words
    assert "R17 covers" not in words
    assert "tries to sell every lot the same day" in words and "closes every lot" not in words, words


@_held
def test_the_flatten_clocks_in_the_texts_were_typed():
    """The 15:40 and 15:30 of the sentence come from ``ExitRules`` and ``PRE_RELEASE_DAYS``. With
    other values in a copy the sentence follows. It also names the report day, which the typed
    sentence left out although the flatten has started at 15:30 there since 19 Oct 2026."""
    words = same_day_scope_words()
    assert "15:40 ET" in words and "15:30 ET" in words
    assert "day of an after-the-close release" in words
    assert "14:00 ET" in words
    other = same_day_scope_words(ExitRules(close_before_end_min=30.0, pre_release_extra_flatten_min=20.0))
    assert "15:30 ET" in other and "15:10 ET" in other and "15:40" not in other
    assert dataclasses.replace(ExitRules(), close_before_end_min=30.0).close_before_end_min == 30.0


@_held
def test_a_text_site_kept_a_typed_report_date():
    """No site types a report date. Every date a rendered text carries is the date of a row of the
    calendar, its cut-off or its window; and no string constant of the edited builders matches a
    date at all."""
    day = re.compile(r"\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) 20\d\d\b")
    allowed: set[str] = set()
    for row in TSLA_SCHEDULE:
        for moment in (row.when, *row.window()):
            allowed.add(f"{moment.astimezone(ET).day} {moment.astimezone(ET):%b %Y}")
    event = _next_event()
    renderings = {
        "T1": full_blackout_reason(event),
        "T2": _reading()["text"],
        "T3": _macd_text(),
        "T6": _catalogue({"earnings_blackout_mode": "same_day"})["r17_same_day"]["description"],
        "scope": same_day_scope_words(),
        "next": next_report_sentence(),
    }
    for where, text in renderings.items():
        for match in day.findall(text):
            assert match in allowed, f"{where} types the date {match!r}: {text}"

    typed = []
    for rel, names in (("tbot/risk/r17_report.py",
                        {"full_blackout_reason", "earnings_blackout_reading", "next_report_sentence",
                         "same_day_scope_words"}),
                       ("tbot/web/api.py", {"_macd_rsi_switch_text"})):
        tree = ast.parse((SRC / rel).read_text())
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in names]:
            body = fn.body[1:] if (fn.body and isinstance(fn.body[0], ast.Expr)
                                   and isinstance(getattr(fn.body[0], "value", None), ast.Constant)) else fn.body
            for stmt in body:
                for node in ast.walk(stmt):
                    if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                            and (day.search(node.value) or "22 Oct" in node.value)):
                        typed.append(f"{rel}:{node.lineno}: {node.value[:60]}")
    assert not typed, typed


@_held
def test_the_r17_texts_were_not_simple_technical_english():
    """The operator's standing rule for a text meant for people (ASD-STE100): at most 25 words in a
    sentence, no semicolon, no long dash. The sentences this build moved into the MACD/RSI switch
    text, the mode table, the strategies row and the generic words stay inside it, for a report
    that has a cut-off, for one that has none, and for a calendar that cannot answer. (The
    existing ``test_the_built_switch_text_was_not_simple_technical_english`` reads the switch text
    at the real clock only.)"""
    def check(where: str, text: str) -> None:
        assert ";" not in text and "—" not in text, (where, text)
        assert ".." not in text, ("a sentence ends twice", where, text)
        for sentence in re.split(r"(?<=\.)\s+", text.strip()):   # any word after a full stop starts one
            limit = 20 if sentence.startswith("To ") else 25
            assert len(sentence.split()) <= limit, (where, len(sentence.split()), sentence)

    from tbot.web.api import _MODE_VALUE_SAYS, _MODE_WHAT

    event = _next_event()
    far = dt.datetime(2040, 1, 1, tzinfo=ET)
    inside = dataclasses.replace(event, when=dt.datetime(2027, 6, 9, 10, 0, tzinfo=ET))
    check("the generic words", same_day_scope_words())
    check("the next report", next_report_sentence())
    check("a calendar that cannot answer", next_report_sentence(now=far))
    check("the mode table", _MODE_WHAT["earnings_blackout_mode"])
    check("the mode value", _MODE_VALUE_SAYS["earnings_blackout_mode"]["same_day"])
    check("the strategies row",
          _catalogue({"earnings_blackout_mode": "same_day"})["r17_same_day"]["description"])
    check("the switch text", _macd_text("same_day"))
    check("the switch text in full mode", _macd_text("full"))
    check("the reasons", ". ".join((full_blackout_reason(event), full_blackout_reason(inside))))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(r17_report, "same_day_cutoff", lambda _event: None)
        check("the switch text with no cut-off", _macd_text("same_day"))
