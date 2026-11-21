"""LEARN-7 (gap hunt 20 Nov 2026), named after the mistake: the daily review's open
discussion treated "any non-empty text" as a usable reply. A model that answered ``{}`` or
``{"": {"": ""}}`` (valid JSON, no words) was counted in ``panel_answered``, fed to the next
round as if it had spoken, and two identical empty rounds were called "stable" so the
discussion stopped on nothing. On 20 Nov 2 of 5 macd_rsi replies had no content, on 19 Nov 1
of 6.

A reply with no word characters (after the braces, quotes, colons, commas and spaces are
taken away) is "no answer": not a reply, not counted, not fed forward, not part of the
stability test. A reply with at least one letter or digit stays, as the module's own design
says (no parser: the absence of one is the safety property).
"""
from __future__ import annotations

import datetime as dt

import pytest
from _jev_support import build_rig, drive_log
from _llm_gate_support import MON

from tbot.llm import shadow as llm_shadow
from tbot.llm.daily_review_discussion import (
    clean_reply,
    discussion_is_stable,
    has_words,
    run_discussion_rounds,
)
from tbot.llm.daily_review_discussion_board import read_board
from tbot.llm.router import ModelSpec

CONTENTLESS = ["{}", '{"": {"": ""}}', '{"": {"": ""}, "": {"": ""}, "": {"": ""}}',
               '{"": ""}', "[]", "...", " \n { } \n ", '"" : ""', "---", "{,}"]


@pytest.mark.parametrize("raw", CONTENTLESS)
def test_a_contentless_reply_counted_as_an_answer(raw):
    assert has_words(raw) is False
    assert clean_reply("model-a", raw) is None


@pytest.mark.parametrize("raw", [
    "the funnel looks fine",
    '{"": "Discussion of the funnel"}',          # a title only is still words: kept
    '{"note": "x"}',
    "RSI 71",
    "0",
])
def test_a_reply_with_words_is_still_a_reply(raw):
    reply = clean_reply("model-a", raw)
    assert reply is not None and reply.text == raw.strip()


def test_two_identical_empty_rounds_were_called_stable():
    """Defence in depth: ``discussion_is_stable`` is also handed raw mappings by callers other
    than ``clean_reply``'s own output. A contentless entry is not part of the comparison."""
    assert discussion_is_stable({"m1": "{}"}, {"m1": "{}"}) is False
    assert discussion_is_stable({"m1": '{"": {"": ""}}'}, {"m1": '{"": {"": ""}}'}) is False
    # one model with words that did not move, one with none: stable on the one that spoke
    assert discussion_is_stable({"m1": "same words", "m2": "{}"},
                                {"m1": "same words", "m2": "{}"}) is True
    # words that moved are still a change
    assert discussion_is_stable({"m1": "same words", "m2": "{}"},
                                {"m1": "other words", "m2": "{}"}) is False


def test_an_all_contentless_round_stops_the_loop_and_keeps_the_earlier_words():
    rounds = [{"m1": "real words"}, {}]       # round 2: every reply was contentless and dropped
    seen: list[int] = []

    def ask(n, prior):
        seen.append(n)
        return rounds[n - 1]

    final, ran = run_discussion_rounds(ask)
    assert final == {"m1": "real words"}
    assert ran == 2 and seen == [1, 2]


# ------------------------------------------------------------- the wiring (the real pass)
AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


class _TwoModelRouter:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return [ModelSpec("free/alpha:free", "openrouter", supports_json=True),
                ModelSpec("free/beta:free", "openrouter", supports_json=True)]


def test_a_contentless_discussion_reply_was_counted_in_the_boards_panel_answered(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)

    def ask_panel(self, panel, strategy, question, prompt, day, now, max_out_tokens=0):
        if question.startswith("discussion_r"):
            return [("free/alpha:free", "the funnel looks fine"),
                    ("free/beta:free", '{"": {"": ""}}')], (10, 10, 2)
        return [("free/alpha:free", "{}")], (1, 1, 1)

    monkeypatch.setattr(llm_shadow.Shadow, "_ask_review_panel", ask_panel)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _TwoModelRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)

    report = llm_shadow.PassReport(at=AFTER_CLOSE)
    rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    days = read_board(rig.data_dir / "llm_daily_discussion_board.json")
    assert days, "the discussion board was not written"
    today = next(d for d in days if d["market_date"] == MON.isoformat())
    assert today["strategies"], "no strategy entry on the discussion board"
    for entry in today["strategies"]:
        assert entry["panel_answered"] == 1, entry
        assert [r["model_id"] for r in entry["replies"]] == ["free/alpha:free"], entry


def test_a_night_of_contentless_replies_was_recorded_as_answered(tmp_path, monkeypatch):
    """Nothing but ``{}`` came back all night: the pass counts no answer, so it raises
    ``NoUsableDailyReviewPanel`` (retried, never written as a successful day), as a night of
    no replies at all always did."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)

    def ask_panel(self, panel, strategy, question, prompt, day, now, max_out_tokens=0):
        if question.startswith("discussion_r"):
            return [("free/alpha:free", "{}"), ("free/beta:free", '{"": {"": ""}}')], (5, 5, 2)
        return [], (0, 0, 0)

    monkeypatch.setattr(llm_shadow.Shadow, "_ask_review_panel", ask_panel)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _TwoModelRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)

    report = llm_shadow.PassReport(at=AFTER_CLOSE)
    with pytest.raises(llm_shadow.NoUsableDailyReviewPanel):
        rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)


# ------------------------------------------------ L9 of the G4 review: empty VALUES are no answer
EMPTY_VALUES = [
    '{"macd_rsi": ""}', '{"macd_rsi": null}', '{"macd_rsi": "N/A"}', '{"macd_rsi": " n/a "}',
    '{"a": {"b": ["", null, "none"]}}', "null", "N/A", "n/a", "None", "NULL", '"N/A"', '[""]',
    '{"": ""}', '{"macd_rsi": "", "signal_desk": null, "long_term": "NA"}', "--", "n.a.",
]
STILL_WORDS = [
    '{"macd_rsi": "looks fine"}', '{"rsi": 71}', '{"agree": true}', "None of the above is wrong",
    '["x"]', "0", '{"": "Discussion of the funnel"}', "N/A for the RSI, but the stop looks tight",
    '{"macd_rsi": "", "long_term": "too strict"}',
]


@pytest.mark.parametrize("raw", EMPTY_VALUES)
def test_a_reply_of_empty_values_counted_as_an_answer(raw):
    """``{"macd_rsi": ""}`` has a key with letters in it and no content: no answer, as ``{}`` is."""
    assert has_words(raw) is False, raw
    assert clean_reply("model-a", raw) is None


@pytest.mark.parametrize("raw", STILL_WORDS)
def test_a_reply_with_one_real_value_is_still_an_answer(raw):
    assert has_words(raw) is True, raw
    assert clean_reply("model-a", raw) is not None


def test_a_reply_of_empty_values_was_stable_with_itself():
    assert discussion_is_stable({"m1": '{"macd_rsi": ""}'}, {"m1": '{"macd_rsi": ""}'}) is False
