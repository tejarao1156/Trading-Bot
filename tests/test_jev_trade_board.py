"""The trade-advisory board: round-trips, is schema-gated, and never carries a
price, size or dollar figure -- there is no field for any of them here.

``entry_for`` takes plain, already-extracted values (never a
``DecisionReply``/``DecisionAnswer``): the extraction by name happens in
``tbot.llm.shadow`` (tests/test_llm_decision_client.py's own
``test_a_model_probability_became_an_input`` enforces, across the whole
repository, that only ``tbot.llm.decision`` and files named ``shadow*``
inside ``tbot.llm`` may name ``claimed_confidence``/``claimed_probabilities``/
``claimed_noul`` at all), so this module's own tests build those plain values
by hand rather than through a real reply object.
"""
from __future__ import annotations

import datetime as dt

from tbot.llm.jev_trade_board import (
    BOARD_FILENAME,
    SCHEMA,
    entry_for,
    read_board,
    write_board,
)

ET = dt.timezone(dt.timedelta(hours=-5))
CYCLE_AT = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)
ASKED_AT = dt.datetime(2026, 11, 8, 10, 0, 5, tzinfo=ET)


def answered_entry(**over) -> dict:
    base = dict(subject="s1", strategy="opening_drive", occ_symbol="TSLA261120C00410000",
                right="C", dte=12, cycle_at=CYCLE_AT, status="ANSWERED", review=None,
                verdict_choice="yes", verdict_confidence=0.82,
                conviction_choice="medium", conviction_confidence=0.6, asked_at=ASKED_AT)
    base.update(over)
    return entry_for(**base)


def test_an_answered_entry_carries_both_closed_words_and_both_confidences():
    entry = answered_entry()
    assert entry["verdict"] == {"choice": "yes", "confidence": 0.82}
    assert entry["conviction"] == {"choice": "medium", "confidence": 0.6}
    assert entry["strategy"] == "opening_drive"
    assert entry["right"] == "call"
    assert entry["dte"] == 12
    assert entry["status"] == "ANSWERED"
    assert entry["review"] is None


def test_a_review_reply_carries_no_choice_and_names_the_review_reason():
    entry = answered_entry(subject="s2", strategy="macd_rsi", occ_symbol="TSLA261120P00390000",
                          right="P", dte=3, status="REVIEW", review="MISSING_ANSWER",
                          verdict_choice=None, verdict_confidence=None,
                          conviction_choice=None, conviction_confidence=None)
    assert entry["verdict"] == {"choice": None, "confidence": None}
    assert entry["conviction"] == {"choice": None, "confidence": None}
    assert entry["status"] == "REVIEW"
    assert entry["review"] == "MISSING_ANSWER"


def test_a_refused_reply_carries_no_choice_either():
    entry = answered_entry(subject="s3", strategy="long_term", occ_symbol="TSLA261120C00400000",
                          right="C", dte=20, status="REFUSED", review=None,
                          verdict_choice=None, verdict_confidence=None,
                          conviction_choice=None, conviction_confidence=None)
    assert entry["status"] == "REFUSED"
    assert entry["verdict"]["choice"] is None


def test_no_entry_field_is_a_price_size_or_dollar_figure():
    entry = answered_entry(strategy="strategy_space")
    for forbidden in ("strike", "spot", "price", "quantity", "size", "limit", "confidence_pct",
                      "moneyness_bp"):
        assert forbidden not in entry


def test_the_board_round_trips_through_disk(tmp_path):
    entries = [answered_entry()]
    path = tmp_path / BOARD_FILENAME
    write_board(path, entries, now=ASKED_AT)
    back = read_board(path)
    assert back is not None
    assert len(back) == 1
    assert back[0]["subject"] == "s1"


def test_read_board_is_none_for_anything_it_cannot_trust(tmp_path):
    missing = tmp_path / "nope.json"
    assert read_board(missing) is None

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("not json")
    assert read_board(bad_json) is None

    wrong_schema = tmp_path / "wrong.json"
    wrong_schema.write_text(f'{{"schema": {SCHEMA + 1}, "entries": []}}')
    assert read_board(wrong_schema) is None

    malformed = tmp_path / "malformed.json"
    malformed.write_text(f'{{"schema": {SCHEMA}, "entries": "not-a-list"}}')
    assert read_board(malformed) is None


def test_entries_are_newest_first_and_capped(tmp_path):
    entries = [
        answered_entry(subject=f"s{i}", occ_symbol=f"OCC{i}",
                       asked_at=ASKED_AT + dt.timedelta(seconds=i))
        for i in range(5)
    ]
    path = tmp_path / BOARD_FILENAME
    write_board(path, entries, now=ASKED_AT)
    back = read_board(path)
    assert [e["subject"] for e in back] == ["s4", "s3", "s2", "s1", "s0"]
