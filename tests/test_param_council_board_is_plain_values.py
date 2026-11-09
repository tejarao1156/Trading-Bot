"""The council board round-trips through plain JSON and holds only plain values.

Mirrors ``tests/test_jev_board.py``'s own concern for ``llm_board.json``: the
board is read by processes that never import ``tbot.llm`` (a dashboard tab, a
sandbox-testing module built by a different group), so every value in it must
survive ``json.dumps``/``json.loads`` as a bare ``str``/``int``/``float``/``bool``/
``None`` -- never an enum instance, a datetime, a dataclass or anything else a
plain JSON reader could not already understand.
"""
from __future__ import annotations

import datetime as dt
import json

from tbot.llm.param_council import AggregateVerdict, Category, ParamCouncilAnswer, Severity, Verdict
from tbot.llm.param_council_board import board_text, council_entry

ET_NOW = dt.datetime(2026, 11, 9, 20, 0, tzinfo=dt.UTC)


def _sample_entry() -> dict:
    answers = [
        ("free/alpha:free", ParamCouncilAnswer(Verdict.OBJECTS, Category.SAMPLE_TOO_THIN,
                                               Severity.HIGH, "only 14 trades")),
        ("free/beta:free", ParamCouncilAnswer(Verdict.NO_OBJECTION, Category.NONE,
                                              Severity.NONE, "")),
        ("free/gamma:free", ParamCouncilAnswer(Verdict.REVIEW, Category.NONE, Severity.NONE,
                                               "reply was not a JSON object")),
    ]
    return council_entry(
        review_id="macd_rsi/macd_rsi_rsi_low/2026-11-09", strategy="macd_rsi",
        key="macd_rsi_rsi_low", current_value=12.0, proposed_value=13.5,
        proposed_at=ET_NOW, verdict=AggregateVerdict.OBJECTS, panel_asked=4,
        all_answers=answers, reviewed_at=ET_NOW)


def _only_plain(value: object) -> bool:
    if value is None or isinstance(value, (str, int, float, bool)):
        return True
    if isinstance(value, list):
        return all(_only_plain(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _only_plain(v) for k, v in value.items())
    return False


def test_council_entry_is_only_plain_values():
    entry = _sample_entry()
    assert _only_plain(entry), entry


def test_council_entry_round_trips_through_json():
    entry = _sample_entry()
    round_tripped = json.loads(json.dumps(entry))
    assert round_tripped == entry


def test_board_text_round_trips_through_json_and_is_only_plain_values():
    text = board_text([_sample_entry()], now=ET_NOW)
    doc = json.loads(text)
    assert _only_plain(doc)
    assert doc["entries"][0]["strategy"] == "macd_rsi"
    assert doc["entries"][0]["verdict"] == "OBJECTS"
    # A round trip through dumps again reproduces the identical structure.
    assert json.loads(json.dumps(doc)) == doc


def test_council_entry_objections_are_a_subset_of_all_answers():
    entry = _sample_entry()
    assert len(entry["all_answers"]) == 3
    assert len(entry["objections"]) == 1
    assert entry["objections"][0]["model_id"] == "free/alpha:free"
    assert entry["panel_answered"] == 3
    assert entry["panel_asked"] == 4
