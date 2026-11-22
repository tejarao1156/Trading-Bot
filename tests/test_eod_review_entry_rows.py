"""L3-6 (21 Nov 2026): the review's lines for rows 16 to 19 and the expiry label, in a module of their own.

Plan rows 16 (fresh-quote entry and one re-send), 17 (gate-first picker, shadow first), 18 (no opposite-side
lot) and 19 (held read through a timeout pause) each name a pass line in the 19 Nov review. These lines
REPORT facts for those pass lines. They never judge, set nothing and read the ledger through values the
caller loaded. Every test is named after a mistake the lines could make.

The module is fed values, so these tests need no ledger: orders as ``load_entry_orders`` returns them,
prediction rows, lots, the ``long_term_gate_first`` rows, recorded book rows and the bot's log lines.
"""
from __future__ import annotations

import datetime as dt
import inspect

import pytest

from tbot.market_calendar import ET, session_for
from tbot.research import eod_review as er
from tbot.research import eod_review_entry_rows as rows_mod
from tests.eod_review_fixture import DAY, prediction

BASE = dt.datetime(2026, 11, 18, 9, 40, tzinfo=ET)


def _order(n: int, event: str, tier: str | None = "hot", *, entry_read=None, occ: str | None = None,
           age: float | None = 10.0) -> dict:
    return {"order_id": f"o{n}", "at": BASE + dt.timedelta(minutes=n), "event": event, "quote_age_s": age,
            "quote_stamp": None, "carried": False, "book_tier": tier, "entry_read": entry_read, "occ": occ}


def _joined(lines: list[str]) -> str:
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------- (a) row 16
def test_the_review_counted_a_cancelled_order_as_a_trade():
    orders = [_order(1, "filled"), _order(2, "cancelled"), _order(3, "cancelled"), _order(4, "rejected")]
    text = _joined(rows_mod.entry_order_lines(orders, None))
    assert "4 orders" in text or "hot: 4 orders" in text
    assert "1 filled" in text and "2 cancelled" in text
    assert "2.0 cancels a fill" in text
    assert "1 rejected" in text, "a rejected order is neither a fill nor a cancel"


def test_the_review_hid_the_hot_band_inside_the_warm_one():
    orders = ([_order(i, "filled", "hot") for i in range(5)] + [_order(9, "cancelled", "hot")]
              + [_order(10 + i, "cancelled", "warm") for i in range(3)] + [_order(20, "filled", "warm")])
    text = _joined(rows_mod.entry_order_lines(orders, None))
    assert "hot: 6 orders, 5 filled, 1 cancelled (0.2 cancels a fill)" in text
    assert "warm: 4 orders, 1 filled, 3 cancelled (3.0 cancels a fill)" in text


def test_an_order_with_no_band_was_called_hot():
    text = _joined(rows_mod.entry_order_lines([_order(1, "filled", None), _order(2, "cancelled", "warm")], None))
    assert "band unknown: 1 order, 1 filled, 0 cancelled" in text


def test_the_orders_could_not_be_read_but_the_line_said_zero():
    assert "could not be read" in _joined(rows_mod.entry_order_lines(None, None))
    assert "no long_term entry order" in _joined(rows_mod.entry_order_lines([], None))


def test_a_resend_pair_counted_two_cancels_per_decision():
    """After M3-4 an entry decision can make two orders: a cancelled one and its re-send. Per ORDER a
    cancel then a fill is 1.0 cancels a fill, so "under 1" could never be met. Per DECISION the pair is one
    decision that filled."""
    first = {"asked": True, "usable": True, "attempt": 1}
    second = {"asked": True, "usable": True, "attempt": 2, "first_order_id": "o1"}
    orders = [_order(1, "cancelled", entry_read=first), _order(2, "filled", entry_read=second),
              _order(3, "cancelled", entry_read={"asked": True, "usable": True, "attempt": 1})]
    text = _joined(rows_mod.entry_order_lines(orders, None))
    assert "Per decision" in text
    assert "2 decisions, 1 filled, 1 never filled" in text


def test_per_decision_said_zero_when_no_order_carried_the_attempt():
    text = _joined(rows_mod.entry_order_lines([_order(1, "filled"), _order(2, "cancelled")], None))
    assert "Per decision: not available" in text
    assert "meta.long_term.entry_read.attempt" in text


def test_an_unusable_fresh_read_was_counted_as_usable():
    reads = [
        _order(1, "filled", entry_read={"asked": True, "usable": True, "book_ask": 8.00, "fresh_ask": 8.10}),
        _order(2, "filled", entry_read={"asked": True, "usable": True, "book_ask": 8.00, "fresh_ask": 8.20}),
        _order(3, "cancelled", entry_read={"asked": True, "usable": False, "why": "the stamp is 40s old"}),
        _order(4, "filled", entry_read={"asked": False, "usable": False, "why": "mode off"}),
    ]
    text = _joined(rows_mod.entry_order_lines(reads, None))
    assert "asked on 3 of 4" in text
    assert "usable on 2 of 3" in text
    assert "+$0.15" in text
    assert "the stamp is 40s old" in text


def test_an_order_with_no_entry_read_was_read_as_not_asked():
    text = _joined(rows_mod.entry_order_lines([_order(1, "filled")], None))
    assert "no order carries entry_read" in text and "unknown, not zero" in text


def test_the_pick_to_fill_minutes_used_a_pick_from_another_contract():
    pick_at = BASE - dt.timedelta(minutes=4)
    picks = [{"occ": "TSLA261204C00400000", "cycle_at": pick_at},
             {"occ": "TSLA261204P00390000", "cycle_at": BASE - dt.timedelta(minutes=90)}]
    orders = [_order(1, "filled", occ="TSLA261204C00400000"),
              _order(2, "filled", occ="TSLA261204C00999000"),
              _order(3, "cancelled", occ="TSLA261204C00400000")]
    text = _joined(rows_mod.entry_order_lines(orders, picks))
    assert "median 5.0" in text          # order 1: filled 1 minute after BASE, pick 4 minutes before BASE
    assert "unknown for 1 filled" in text, "a fill whose contract has no allowed pick is unknown"


def test_the_pick_to_fill_minutes_were_shown_with_no_contract_on_the_order():
    text = _joined(rows_mod.entry_order_lines([_order(1, "filled")], [{"occ": "X", "cycle_at": BASE}]))
    assert "Minutes from the first allowed pick" in text and "not available" in text


def test_the_pass_line_was_a_verdict_under_twenty_orders():
    orders = [_order(i, "filled") for i in range(3)]
    text = _joined(rows_mod.entry_order_lines(orders, None))
    assert "insufficient" in text and "under 20 orders" in text
    many = [_order(i, "filled", "hot") for i in range(24)] + [_order(40, "cancelled", "hot")]
    text = _joined(rows_mod.entry_order_lines(many, None))
    assert "hot-band fill share" in text and "96%" in text and "insufficient" not in text.split("Pass line")[1]


def test_the_module_constants_follow_the_review():
    assert rows_mod.ENTRY_FILLED == er._ENTRY_FILLED
    assert rows_mod.ENTRY_CANCELLED == er._ENTRY_CANCELLED


def test_first_allowed_picks_kept_a_refused_row():
    a = prediction(at=BASE, occ="TSLA261204C00400000", risk_allowed=True, rid=1)
    b = prediction(at=BASE + dt.timedelta(minutes=2), occ="TSLA261204C00400000", risk_allowed=True, rid=2)
    c = prediction(at=BASE - dt.timedelta(minutes=5), occ="TSLA261204C00400000", risk_allowed=False,
                   refusing_rule="R9", rid=3)
    picks = rows_mod.first_allowed_picks([a, b, c])
    assert picks == [{"occ": "TSLA261204C00400000", "cycle_at": BASE}]


# ------------------------------------------------------------------------------------------- (b) row 18
def _lot(occ: str, opened_min: int, closed_min: int | None) -> rows_mod.Lot:
    return rows_mod.Lot(occ=occ, right=occ[len("TSLA261204"):][0],
                        opened_at=BASE + dt.timedelta(minutes=opened_min),
                        closed_at=None if closed_min is None else BASE + dt.timedelta(minutes=closed_min))


def _top(minute: int, right: str, rid: int):
    return prediction(at=BASE + dt.timedelta(minutes=minute), right=right, rid=rid,
                      occ=f"TSLA261204{right}00400000", signal="long_term")


def test_the_review_called_a_flip_across_a_gap_a_flip():
    rows = [_top(0, "C", 1), _top(1, "C", 2), _top(2, "P", 3)]
    text = _joined(rows_mod.one_side_lines(rows, []))
    assert "changed side 1 time" in text
    assert "a cycle with no candidate writes no row" in text


def test_a_flip_with_no_lot_open_was_counted_as_a_flip_with_a_lot():
    rows = [_top(0, "C", 1), _top(5, "P", 2), _top(10, "C", 3)]
    lots = [_lot("TSLA261204C00400000", 3, 7)]
    text = _joined(rows_mod.one_side_lines(rows, lots))
    assert "changed side 2 times" in text
    assert "1 of them while a long_term lot was open" in text


def test_a_call_beside_a_put_was_not_counted_as_a_pair():
    lots = [_lot("TSLA261204C00400000", 0, 30), _lot("TSLA261204P00390000", 10, 20),
            _lot("TSLA261204C00410000", 25, 40)]
    text = _joined(rows_mod.one_side_lines([], lots))
    assert "1 opposite pair" in text
    assert "Pass line: zero opposite pairs" in text


def test_lots_that_touched_end_to_start_were_called_overlapping():
    lots = [_lot("TSLA261204C00400000", 0, 10), _lot("TSLA261204P00390000", 10, 20)]
    assert "0 opposite pairs" in _joined(rows_mod.one_side_lines([], lots))


def test_a_lot_still_open_was_dropped_from_the_pairs():
    lots = [_lot("TSLA261204C00400000", 0, None), _lot("TSLA261204P00390000", 50, 60)]
    assert "1 opposite pair" in _joined(rows_mod.one_side_lines([], lots))


def test_the_round_trips_could_not_be_read_but_the_line_said_no_pairs():
    text = _joined(rows_mod.one_side_lines([_top(0, "C", 1)], None))
    assert "lots could not be read" in text and "0 opposite pairs" not in text


def test_lots_from_trips_read_the_side_from_the_contract():
    class Trip:
        def __init__(self, occ, a, b):
            self.occ_symbol, self.opened_at, self.closed_at = occ, a, b
    lots = rows_mod.lots_from_trips([Trip("TSLA261204P00390000", BASE, BASE + dt.timedelta(hours=1))])
    assert lots[0].right == "P" and lots[0].occ == "TSLA261204P00390000"
    assert rows_mod.lots_from_trips(None) is None


# ------------------------------------------------------------------------------------------- (c) row 17
FLATTEN = session_for(DAY).close - dt.timedelta(minutes=20)


def _gf(cycle: int, live_ok: int, first: str | None, ask: float | None = 8.0) -> dict:
    return {"cycle_at": (BASE + dt.timedelta(minutes=cycle)).isoformat(), "market_date": DAY.isoformat(),
            "direction": "up", "live_occ": "TSLA261204C00400000", "live_allowed": live_ok,
            "live_refusing": None if live_ok else "R6", "n_ranked": 5, "n_examined": 3,
            "first_allowed_occ": first, "first_allowed_rank": None if first is None else 2,
            "first_allowed_ask": ask, "first_allowed_quote_age_s": 12.0}


def pick_time(record: dict) -> dt.datetime:
    return dt.datetime.fromisoformat(record["cycle_at"])


def _book(occ: str, minute_before_flatten: int, bid: float, carried: bool | None) -> rows_mod.BookRow:
    return rows_mod.BookRow(occ=occ, at=FLATTEN - dt.timedelta(minutes=minute_before_flatten), bid=bid,
                            carried=carried)


def test_the_gate_first_line_called_a_hindsight_bid_a_result():
    gf = [_gf(0, 0, "TSLA261204C00410000", 8.00), _gf(1, 0, "TSLA261204C00410000", 8.00)]
    book = {"TSLA261204C00410000": [_book("TSLA261204C00410000", 3, 9.50, False)]}
    text = _joined(rows_mod.gate_first_lines(gf, book, FLATTEN))
    assert "hindsight, not a trade" in text
    assert "1 distinct alternative" in text and "2 cycles" in text
    assert "+$150" in text, "(9.50 - 8.00) * 100"


def test_the_hindsight_grade_took_a_carried_copy_for_a_bid():
    occ = "TSLA261204C00410000"
    gf = [_gf(0, 0, occ, 8.00)]
    book = {occ: [_book(occ, 10, 9.00, False), _book(occ, 2, 12.00, True), _book(occ, 1, 11.00, None)]}
    text = _joined(rows_mod.gate_first_lines(gf, book, FLATTEN))
    assert "+$100" in text, "the carried 12.00 and the not-stated 11.00 must not be the bid"
    assert "1 carried row left out" in text and "1 row with carried not stated" in text


def test_the_hindsight_grade_used_a_bid_from_before_the_pick():
    """S3 of the 22 Nov review. A bid four hours before the alternative was picked is not hindsight: the grade
    took the LAST non-carried row on or before the flatten and never asked whether it came after the pick. With
    the rows after the pick carried copies (about 44% of session rows on 19 Nov) the early bid was the grade."""
    occ = "TSLA261204C00410000"
    pick = {**_gf(0, 0, occ, 8.00), "cycle_at": (FLATTEN - dt.timedelta(hours=1, minutes=40)).isoformat()}
    early = rows_mod.BookRow(occ=occ, at=pick_time(pick) - dt.timedelta(hours=4), bid=11.00, carried=False)
    book = {occ: [early, _book(occ, 10, 12.00, True), _book(occ, 2, 12.50, True)]}
    text = _joined(rows_mod.gate_first_lines([pick], book, FLATTEN))
    assert "+$300" not in text and "11.00" not in text, text
    assert "grade unknown" in text, text
    assert "before the pick" in text, "the rows left out say why"
    # control: a bid at or after the pick instant is the grade
    after = rows_mod.BookRow(occ=occ, at=pick_time(pick), bid=9.00, carried=False)
    text = _joined(rows_mod.gate_first_lines([pick], {occ: [early, after]}, FLATTEN))
    assert "+$100" in text and "11.00" not in text, text


def test_the_hindsight_grade_took_the_first_record_in_the_list_for_the_first_cycle():
    """The alternative of a contract was the first record in the input order, whatever its time: with the later
    cycle listed first the grade used that cycle's ask and a later pick instant."""
    occ = "TSLA261204C00410000"
    early = {**_gf(0, 0, occ, 8.00), "cycle_at": (BASE + dt.timedelta(minutes=10)).isoformat()}
    late = {**_gf(0, 0, occ, 9.50), "cycle_at": (BASE + dt.timedelta(minutes=200)).isoformat()}
    book = {occ: [rows_mod.BookRow(occ=occ, at=BASE + dt.timedelta(minutes=60), bid=10.00, carried=False)]}
    text = _joined(rows_mod.gate_first_lines([late, early], book, FLATTEN))
    assert "ask 8.00" in text and "+$200" in text, text
    assert "ask 9.50" not in text, text


def test_the_hindsight_grade_hid_that_its_ask_was_a_carried_copy():
    """The record marks ``first_allowed_carried``; the grade used the ask without saying so."""
    occ = "TSLA261204C00410000"
    rec = {**_gf(0, 0, occ, 8.00), "first_allowed_carried": 1}
    text = _joined(rows_mod.gate_first_lines([rec], {occ: [_book(occ, 3, 9.50, False)]}, FLATTEN))
    assert "ask was a carried copy" in text, text
    fresh = {**_gf(0, 0, occ, 8.00), "first_allowed_carried": 0}
    text = _joined(rows_mod.gate_first_lines([fresh], {occ: [_book(occ, 3, 9.50, False)]}, FLATTEN))
    assert "carried copy" not in text, text


def test_a_pick_whose_time_could_not_be_read_was_graded():
    """Unknown is not zero: with no readable pick instant no bid can be called "after" it."""
    occ = "TSLA261204C00410000"
    for bad in (None, "", "not a time", "2026-11-18T09:40:00"):          # the last is naive
        rec = {**_gf(0, 0, occ, 8.00), "cycle_at": bad}
        text = _joined(rows_mod.gate_first_lines([rec], {occ: [_book(occ, 3, 9.50, False)]}, FLATTEN))
        assert "grade unknown" in text and "+$150" not in text, (bad, text)


def test_a_grade_with_no_usable_row_said_zero():
    occ = "TSLA261204C00410000"
    gf = [_gf(0, 0, occ, 8.00)]
    text = _joined(rows_mod.gate_first_lines(gf, {occ: [_book(occ, 2, 12.00, True)]}, FLATTEN))
    assert "grade unknown" in text and "+$0" not in text


def test_a_row_after_the_flatten_graded_the_alternative():
    occ = "TSLA261204C00410000"
    late = rows_mod.BookRow(occ=occ, at=FLATTEN + dt.timedelta(minutes=5), bid=20.0, carried=False)
    text = _joined(rows_mod.gate_first_lines([_gf(0, 0, occ, 8.0)], {occ: [late]}, FLATTEN))
    assert "grade unknown" in text


def test_a_live_pick_that_was_allowed_was_counted_as_refused():
    gf = [_gf(0, 1, "TSLA261204C00400000"), _gf(1, 0, None), _gf(2, 0, "TSLA261204C00410000")]
    text = _joined(rows_mod.gate_first_lines(gf, {}, FLATTEN))
    assert "3 cycles" in text
    assert "live pick refused in 2" in text
    assert "a later ranked contract was allowed in 1" in text


def test_the_gate_first_rows_could_not_be_read():
    assert "could not be read" in _joined(rows_mod.gate_first_lines(None, {}, FLATTEN))
    assert "no cycle" in _joined(rows_mod.gate_first_lines([], {}, FLATTEN))


# ------------------------------------------------------------------------------------------- (d) row 19
HELD = ("2026-11-19 11:%02d:%02d ET INFO held read (act): %d lot(s) short of a fresh quote, %d request(s), "
        "%s ms, %d usable%s")
PAUSE = ("2026-11-19 11:06:16 ET WARNING webull quotes: 3 consecutive timeouts against api.webull.com; "
         "not asking again for 60s. The chain")


def _held(minute: int, second: int, requests: int, usable: int, skipped: str | None) -> str:
    return HELD % (minute, second, 1, requests, "-" if requests == 0 else "812", usable,
                   "" if skipped is None else f"; skipped: {skipped}")


def test_the_held_read_log_line_no_longer_matches_the_review():
    """The review reads the engine's own sentence. If the engine's format moves, this fails."""
    import pathlib
    engine = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "engine.py").read_text()
    assert rows_mod.HELD_READ_FORMAT in engine
    quotes = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "data" / "webull_quotes.py").read_text()
    assert rows_mod.PAUSE_FORMAT in quotes


def test_the_held_reads_were_counted_inside_a_pause_that_had_ended():
    lines = [PAUSE, _held(6, 20, 0, 0, "the shared breaker is open"),     # inside 11:06:16 to 11:07:16
             _held(7, 12, 1, 1, None),                                    # a request went through the pause
             _held(7, 30, 0, 0, "the window is full"),                    # after the pause: outside
             _held(5, 50, 1, 1, None)]                                    # before the pause
    text = _joined(rows_mod.held_read_lines(lines))
    assert "4 held-read cycles" in text
    assert "2 sent, 2 skipped" in text
    assert "inside a timeout pause: 2 (1 sent, 1 skipped)" in text
    assert "outside: 2 (1 sent, 1 skipped)" in text
    assert "the shared breaker is open" in text


def test_a_held_read_that_went_through_a_pause_was_called_skipped():
    lines = [PAUSE, _held(6, 40, 1, 1, None)]
    text = _joined(rows_mod.held_read_lines(lines))
    assert "1 held-read cycle:" in text and "1 sent, 0 skipped" in text
    assert "inside a timeout pause: 1 (1 sent, 0 skipped)" in text


def test_the_log_was_not_read_but_the_held_line_said_zero():
    assert "log was not read" in _joined(rows_mod.held_read_lines(None))
    assert "no held read" in _joined(rows_mod.held_read_lines(["2026-11-19 11:00:00 ET INFO something else"]))


def test_a_pause_line_for_another_host_opened_a_window():
    other = PAUSE.replace("api.webull.com", "example.org")
    text = _joined(rows_mod.held_read_lines([other, _held(6, 20, 0, 0, "the shared breaker is open")]))
    assert "inside a timeout pause: 0 (0 sent, 0 skipped)" in text


# ------------------------------------------------------------------------------------------- (e) DATA-7
class _Tags:
    """Stand-ins for the four ``tbot.market_calendar`` labels, so this file does not need W3-CAL."""
    def __init__(self, monthly: set[dt.date]):
        self.monthly = monthly

    def is_monthly_opex(self, day):
        return day in self.monthly

    def is_quad_witching(self, day):
        return day in self.monthly and day.month % 3 == 0

    def days_to_monthly_opex(self, day):
        return min(((m - day).days for m in self.monthly if m >= day), default=-1)

    def expiry_is_monthly(self, expiry):
        return expiry in self.monthly


def test_the_expiry_line_drew_a_conclusion():
    tags = _Tags({dt.date(2026, 12, 18)})
    text = _joined(rows_mod.expiry_label_lines(dt.date(2026, 12, 18), [], tags))
    assert "monthly expiry" in text and "quad witching" in text and "0 days to the next monthly expiry" in text
    assert "label only" in text and "n = 3" in text and "no rule reads it" in text
    for word in ("better", "worse", "edge", "should"):
        assert word not in text


def test_the_expiry_line_tagged_a_lot_with_a_monthly_that_was_a_weekly():
    tags = _Tags({dt.date(2026, 12, 18)})
    lots = [_lot("TSLA261218C00400000", 0, 5), _lot("TSLA261211C00400000", 0, 5)]
    text = _joined(rows_mod.expiry_label_lines(DAY, lots, tags))
    assert "TSLA261218C00400000 expires 2026-12-18: monthly" in text
    assert "TSLA261211C00400000 expires 2026-12-11: not a monthly" in text


def test_an_unreadable_contract_was_given_an_expiry_tag():
    tags = _Tags(set())
    bad = rows_mod.Lot(occ="NOT-AN-OCC", right="C", opened_at=BASE, closed_at=None)
    assert "expiry unknown" in _joined(rows_mod.expiry_label_lines(DAY, [bad], tags))


def test_the_review_tagged_a_closed_third_friday_as_an_expiry_day():
    """Fri 19 Jun 2026 is closed (Juneteenth); the tag is on Thu 18 Jun. Needs W3-CAL's labels."""
    from tbot import market_calendar
    if not hasattr(market_calendar, "is_monthly_opex"):
        pytest.skip("the DATA-7 labels (W3-CAL, C3-2) are not in this build yet")
    text = _joined(rows_mod.expiry_label_lines(dt.date(2026, 6, 18), []))
    assert "is a monthly expiry day" in text and "quad witching" in text
    assert "not a monthly expiry day" in _joined(rows_mod.expiry_label_lines(dt.date(2026, 6, 19), []))


# --------------------------------------------------------------------------------------------- the whole
def test_a_failed_section_took_the_report_down():
    """Each section is built behind a guard: a fault in one says so and the others still print."""
    class Boom:
        def __iter__(self):
            raise RuntimeError("boom")
    out = rows_mod.entry_rows(day=DAY, orders=Boom(), picks=None, prediction_rows=[], lots=[],
                              gate_first=[], book={}, flatten_at=FLATTEN, log_lines=[], tags=_Tags(set()))
    text = _joined(out)
    assert "could not be built (RuntimeError)" in text
    assert "Direction and sides" in text and "Expiry tags" in text


def test_the_new_review_module_names_no_table_and_no_write():
    source = inspect.getsource(rows_mod)
    assert "long_term_prediction" not in source.lower() and "LONG_TERM_PREDICTION_TABLE" not in source
    for word in ("INSERT", "UPDATE ", "DELETE", ".execute(", "open(", "write_text"):
        assert word not in source, word
