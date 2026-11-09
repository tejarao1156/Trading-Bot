"""The trade-advisory board: round-trips, is schema-gated, and never carries a
price, size or dollar figure -- there is no field for any of them here.

``entry_for`` takes plain, already-extracted values (never a
``DecisionReply``/``DecisionAnswer``), so this module's own tests build those
plain values by hand rather than through a real reply object.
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
from tbot.llm.jev_trade_view import PanelVerdict

ET = dt.timezone(dt.timedelta(hours=-5))
CYCLE_AT = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)
ASKED_AT = dt.datetime(2026, 11, 8, 10, 0, 5, tzinfo=ET)


def panel_entry(**over) -> dict:
    base = dict(subject="s1", strategy="opening_drive", occ_symbol="TSLA261120C00410000",
                right="C", dte=12, cycle_at=CYCLE_AT, panel_size=4, answered=3,
                aggregate_verdict=PanelVerdict.FAVORABLE.value,
                panel=[{"model": "free/alpha:free", "verdict": "yes", "conviction": "high"},
                       {"model": "free/beta:free", "verdict": "yes", "conviction": "medium"},
                       {"model": "free/gamma:free", "verdict": "no", "conviction": "low"}],
                asked_at=ASKED_AT)
    base.update(over)
    return entry_for(**base)


def test_an_entry_carries_every_panel_members_own_word():
    entry = panel_entry()
    assert entry["panel_size"] == 4
    assert entry["answered"] == 3
    assert entry["aggregate_verdict"] == "FAVORABLE"
    assert entry["panel"] == [
        {"model": "free/alpha:free", "verdict": "yes", "conviction": "high"},
        {"model": "free/beta:free", "verdict": "yes", "conviction": "medium"},
        {"model": "free/gamma:free", "verdict": "no", "conviction": "low"}]
    assert entry["strategy"] == "opening_drive"
    assert entry["right"] == "call"
    assert entry["dte"] == 12


def test_an_insufficient_panel_entry_carries_no_choice_from_either_model():
    entry = panel_entry(
        subject="s2", strategy="macd_rsi", occ_symbol="TSLA261120P00390000", right="P",
        dte=3, panel_size=4, answered=1,
        aggregate_verdict=PanelVerdict.INSUFFICIENT_PANEL.value,
        panel=[{"model": "free/alpha:free", "verdict": None, "conviction": None}])
    assert entry["aggregate_verdict"] == "INSUFFICIENT_PANEL"
    assert entry["answered"] == 1
    assert entry["panel"] == [{"model": "free/alpha:free", "verdict": None, "conviction": None}]


def test_no_entry_field_is_a_price_size_or_dollar_figure():
    entry = panel_entry(strategy="strategy_space")
    for forbidden in ("strike", "spot", "price", "quantity", "size", "limit", "confidence_pct",
                      "moneyness_bp", "confidence"):
        assert forbidden not in entry
    for member in entry["panel"]:
        assert set(member) == {"model", "verdict", "conviction"}


def test_the_board_round_trips_through_disk(tmp_path):
    entries = [panel_entry()]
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


def test_an_old_schema_1_board_reads_as_nothing_asked_yet(tmp_path):
    """The single-opinion version's own board shape (schema 1) must never be
    misread as a panel entry -- it is read as absent, so a restart simply
    re-asks every candidate fresh under the panel path."""
    path = tmp_path / BOARD_FILENAME
    old = {"schema": 1, "written_at": "2026-11-08T10:00:00-05:00",
           "entries": [{"subject": "s1", "verdict": {"choice": "yes", "confidence": 0.8}}]}
    import json
    path.write_text(json.dumps(old))
    assert read_board(path) is None


def test_entries_are_newest_first_and_capped(tmp_path):
    entries = [
        panel_entry(subject=f"s{i}", occ_symbol=f"OCC{i}",
                   asked_at=ASKED_AT + dt.timedelta(seconds=i))
        for i in range(5)
    ]
    path = tmp_path / BOARD_FILENAME
    write_board(path, entries, now=ASKED_AT)
    back = read_board(path)
    assert [e["subject"] for e in back] == ["s4", "s3", "s2", "s1", "s0"]
