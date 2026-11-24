"""The two readers of the entry record (LONG-TERM-ENTRY-RECORD, 24 Nov 2026): the paper trade card and the end-of-day review.

Both only REPORT. Mistakes guarded: the card dropping the record, a lot with no record read as zero or as nothing, a rank
of 26 earlier sessions printed as a finding, a hindsight figure not labelled, a faulted record read as a record, the review
unable to read the record off the order's payload, and a record the review loaded but the card never saw.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.research import eod_review as er
from tbot.research import trade_book as tb
from tbot.storage.chain_iv_history import RANK_FLOOR_SESSIONS
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, make_ledger, seed
from tests.test_eod_review_cancels_by_quote_age import _order
from tests.test_review_trade_book import SETTINGS, trip

RECORD = {
    "v": 1, "at": "2026-11-23T10:04:00-05:00", "basis": "chain_row",
    "tape": {"open_px": 374.84, "prev_close": 345.82, "prev_close_date": "2026-11-20", "gap": 0.083927,
             "minutes_since_open": 34.0, "last_close": 388.4, "from_open": 0.036, "high_so_far": 389.0, "low_so_far": 374.0,
             "off_high": -0.0015, "off_low": 0.0385, "range_pos": 0.96},
    "needed": {"needed_target_usd": 5.55, "needed_target_pct": 0.0143, "needed_stop_usd": -5.56, "needed_stop_pct": -0.0143,
               "method": "delta_gamma", "stop_method": "delta_gamma"},
    "iv": {"atm_iv": 0.5321, "atm_iv_rank": 0.88, "atm_iv_prior_n": 26, "put_minus_call_pts": 6.7},
    "readings": {"drive": {"state": "veto", "failed": ["macd", "ema"], "mode": "record"},
                 "macd_rsi": {"state": "signal", "side": "put", "outcome": "proposed"},
                 "regime": {"momentum": "falling"}},
}


def book(trips, entry_records=None):
    return tb.build_cards(DAY, trips=trips, postmortems=[], lot_paths=None, rows=[], features=None, macd_bars=[],
                          desk_readings=None, long_term_features=[], settings=SETTINGS, entry_records=entry_records)


# ------------------------------------------------------------------------------------------------------- the text


def test_the_review_printed_a_rank_of_26_sessions_as_a_finding():
    text = er.entry_record_text(RECORD)
    assert "ranks 0.88 among 26 earlier sessions" in text and "insufficient (26 of 30)" in text and "not a finding" in text
    assert "gap +8.39%" in text and "the target needs +5.55 dollars (+1.43%)" in text and "the stop needs -5.56" in text
    assert "drive chart: veto (macd, ema), record mode" in text and "MACD/RSI: signal put, proposed" in text
    assert "regime: momentum falling" in text and "put minus call +6.7 vol points" in text
    enough = {**RECORD, "iv": {**RECORD["iv"], "atm_iv_prior_n": 31}}
    assert "insufficient" not in er.entry_record_text(enough)
    assert "an index rank, not the contract's" in er.entry_record_text(enough)


def test_the_two_session_floors_were_not_the_same_number():
    assert er.ENTRY_RECORD_RANK_FLOOR == RANK_FLOOR_SESSIONS == 30


def test_an_order_with_no_record_was_read_as_zero():
    for missing in (None, [], "x", 0):
        assert er.entry_record_text(missing).startswith("unknown (the order carries no entry record"), missing
    # a table with nothing readable is not "unknown order": it says so
    assert "holds nothing readable" in er.entry_record_text({"v": 1, "tape": {}, "needed": {}, "iv": {}})
    assert "holds nothing readable" in er.entry_record_text({})


def test_a_faulted_record_was_read_as_a_record():
    assert "the entry record faulted (RuntimeError: x)" in er.entry_record_text({"v": 1, "fault": "RuntimeError: x"})
    partly = {**RECORD, "tape": {"fault": "ValueError: no"}}
    text = er.entry_record_text(partly)
    assert "tape: the record faulted (ValueError: no)" in text and "the target needs +5.55" in text


def test_an_unknown_field_was_printed_as_zero():
    """A field that is not there is left out, never printed as 0.00: no open, no prior close, no IV."""
    thin = {"v": 1, "tape": {"gap": 0.05}, "needed": {"needed_target_usd": 4.0, "needed_target_pct": None,
                                                         "needed_stop_usd": None, "method": "delta_only"},
            "iv": {"atm_iv": 0.5, "atm_iv_rank": None, "atm_iv_prior_n": 0, "why": "no earlier session had a row"}}
    text = er.entry_record_text(thin)
    assert "gap +5.00%" in text and "(open" not in text and "0.00 against" not in text
    assert "the target needs +4.00 dollars, the stop unknown (IV flat, target by delta alone)" in text
    assert "ATM IV 0.500, rank unknown (no earlier session had a row)" in text


def test_the_hindsight_climb_was_not_labelled():
    class B:
        def __init__(self, hi, lo):
            self.hi, self.lo = hi, lo

    bars = [B(380.0, 374.0), B(401.0, 390.0), B(399.0, 380.0)]
    up = er._hindsight_climb(RECORD, "up", bars)
    assert up.startswith("HINDSIGHT: ") and "open-to-high" in up and "final 401.00" in up
    assert "52%" in up                              # (388.4 - 374.84) / (401.0 - 374.84) = 0.518
    assert er._hindsight_climb(RECORD, "sideways", bars) is None and er._hindsight_climb(None, "up", bars) is None
    assert er._hindsight_climb(RECORD, "up", []) is None
    down = er._hindsight_climb({**RECORD, "tape": {**RECORD["tape"], "last_close": 370.0}}, "down", [B(380.0, 360.0)])
    assert "open-to-low" in down and "final 360.00" in down


# ----------------------------------------------------------------------------------------------- the review's reader


def _ledger(tmp_path, fill):
    return er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))


def test_the_review_could_not_read_the_record_off_the_order_payload(tmp_path):
    def fill(conn):
        _order(conn, 0, event="filled", long_term={"direction": "up", "dte": 28, "entry_record": RECORD})
        _order(conn, 1, event="cancelled", long_term={"direction": "down", "dte": 28})            # an older order
    ro = _ledger(tmp_path, fill)
    try:
        orders = er.load_entry_orders(ro, DAY)
    finally:
        ro.close()
    by_id = {o["order_id"].rsplit("-", 1)[-1]: o for o in orders}
    assert by_id["0"]["entry_record"] == RECORD and by_id["0"]["direction"] == "up"
    assert by_id["1"]["entry_record"] is None and by_id["1"]["direction"] == "down"
    lines = er.entry_context_lines(orders)
    text = "\n".join(lines)
    assert lines[0].startswith("Entry context of the day's long_term buys") and "never of the contract" in lines[0]
    assert "(filled): gap +8.39%" in text and "(cancelled): unknown (the order carries no entry record" in text


def test_the_review_listed_nothing_when_the_events_could_not_be_read():
    assert "could not be read" in er.entry_context_lines(None)[0]
    assert "no long_term entry order" in er.entry_context_lines([])[0]


def test_the_entry_context_lines_added_a_hindsight_figure_without_bars():
    orders = [{"order_id": "o1", "at": dt.datetime(2026, 11, 18, 14, 40, tzinfo=dt.UTC), "event": "filled",
               "entry_record": RECORD, "direction": "up"}]
    assert "HINDSIGHT" not in "\n".join(er.entry_context_lines(orders))
    assert "HINDSIGHT" in "\n".join(er.entry_context_lines(orders, bars=[type("B", (), {"hi": 400.0, "lo": 370.0})()]))


# ------------------------------------------------------------------------------------------------------ the card


def test_the_trade_card_dropped_the_entry_record():
    out = book([trip(entry_order="a1", exit_order="a2")], entry_records={"a1": RECORD})
    (card,) = [c for c in out.cards if c.kind == "paper"]
    assert "gap +8.39%" in card.entry_context and "insufficient (26 of 30)" in card.entry_context
    assert card.entry_record == RECORD
    data = tb.card_json(card)
    assert data["entry_record"]["tape"]["gap"] == pytest.approx(0.083927) and "gap +8.39%" in data["entry_context"]
    json.dumps(data, allow_nan=False)
    text = "\n".join(tb.render_cards(out))
    assert "- Entry context of TSLA261204C00400000 (" in text and "gap +8.39%" in text


def test_the_trade_card_read_a_lot_with_no_record_as_zero():
    out = book([trip(entry_order="a1", exit_order="a2")], entry_records={"zz": RECORD})
    (card,) = [c for c in out.cards if c.kind == "paper"]
    assert card.entry_context.startswith("unknown (the order carries no entry record") and card.entry_record is None
    assert "unknown (the order carries no entry record" in "\n".join(tb.render_cards(out))
    none_given = book([trip(entry_order="a1", exit_order="a2")])
    assert none_given.cards[0].entry_context.startswith("unknown")


def test_the_trade_card_read_the_record_off_the_trips_own_why_bought():
    """A caller that carried ``meta.long_term`` into ``why_bought`` is read too (the round trip itself does not)."""
    why = {"strategy": "long_term", "long_term": {"book_tier": "hot", "entry_record": RECORD}}
    out = book([trip(why_bought=why)])
    assert "gap +8.39%" in out.cards[0].entry_context


def test_another_strategys_card_carried_an_entry_context():
    out = book([trip(strategy="opening_drive", entry_order="d1", exit_order="d2")], entry_records={"d1": RECORD})
    (card,) = [c for c in out.cards if c.kind == "paper"]
    assert card.entry_context == "" and card.entry_record is None
    assert "Entry context" not in "\n".join(tb.render_cards(out))


def test_the_review_record_never_reached_the_card(tmp_path):
    """The whole review, through ``build_review``: ``DayReview`` carries the records by order id (the script hands them to the
    trade book) and the context lines (the day file prints them); an order with no record is left out of the first and read as
    unknown in the second."""
    def fill(conn):
        _order(conn, 0, event="filled", long_term={"direction": "up", "entry_record": RECORD})
        _order(conn, 1, event="filled", long_term={"direction": "up"})
    ro = _ledger(tmp_path, fill)
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()
    assert list(review.entry_records.values()) == [RECORD]
    assert list(review.entry_records) == [f"o{DAY}-0"]
    text = "\n".join(review.entry_context)
    assert "gap +8.39%" in text and "unknown (the order carries no entry record" in text
    assert "Entry context of the day's long_term buys" in er.render_markdown(review)
    assert er.DayReview.__dataclass_fields__["entry_records"].default is None
    assert er.DayReview.__dataclass_fields__["entry_context"].default == ()


def test_the_review_text_said_a_stop_that_was_already_past_needed_a_move():
    """``already_past`` (the stop price is at or above the bid) is a known zero, but "the stop needs +0.00 dollars" reads as a
    measured move: the text says what it is. And a stop made by delta alone says so, as the target's method is said."""
    past = {**RECORD, "needed": {**RECORD["needed"], "needed_stop_usd": 0.0, "needed_stop_pct": 0.0, "stop_method": "already_past"}}
    text = er.entry_record_text(past)
    assert "the stop is already past at the bid" in text and "the stop needs +0.00" not in text
    assert "the target needs +5.55 dollars (+1.43%)" in text
    alone = {**RECORD, "needed": {**RECORD["needed"], "stop_method": "delta_only"}}
    assert "(IV flat, stop by delta alone)" in er.entry_record_text(alone)
    both = {**RECORD, "needed": {**RECORD["needed"], "method": "delta_only", "stop_method": "delta_only"}}
    assert "(IV flat, target by delta alone, stop by delta alone)" in er.entry_record_text(both)
    assert "(IV flat)" in er.entry_record_text(RECORD)
