"""INV-04 (plan row 41, box #157; 25 Nov 2026): every entry order carries its why, its entry record, its quote stamp and its open.

Judged after the close from ``order_events.payload_json -> meta.long_term``. Each field has its OWN "live from" instant: ``why`` from
13 Nov 2026, ``quote_stamp`` from the wave-1 restart of 21 Nov 15:37:12 ET, ``entry_record`` from the wave-5 restart of 24 Nov
07:03:24 ET. An order sent before a field existed is never read as a failure (the register said "so the invariant holds on its first
day": that is true of 24 Nov only). ``open_source`` is NOT a stored field: the line states it as a constant, and a test pins the
premise (``long_term`` reads the open from the Webull 1-minute bar book and from nothing else). The order is still sent in every case:
the check records, it stops nothing.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import datetime as dt
import math
import pathlib

import pytest

from tbot.research import daily_invariants as di
from tbot.research import eod_review as er
from tests._daily_invariants_support import (
    DAY,
    GOOD_RECORD,
    at,
    entry_order,
    good_long_term,
)
from tests.eod_review_fixture import make_ledger, seed

ROOT = pathlib.Path(__file__).resolve().parents[1]
SETTINGS = {"cycle_seconds": 60, "long_term_entry_record_enabled": True}
SWITCH_OFF = {"cycle_seconds": 60, "long_term_entry_record_enabled": False}


def eo(when: dt.datetime, event: str = "filled", **changes) -> di.EntryOrder:
    return di.EntryOrder(order_id=f"o-{when:%H%M%S}-{len(changes)}", at=when, event=event, long_term=good_long_term(**changes))


def judge(orders, *, day: dt.date = DAY, settings=SETTINGS, untagged: int = 0):
    return di.judge_entry_orders(di.EntryOrders(tuple(orders), untagged), day=day, settings=settings)


def text(result) -> str:
    return "\n".join(result.lines)


def record(**groups):
    """A copy of the good entry record with groups replaced (``...`` removes a key)."""
    import copy

    out = copy.deepcopy(GOOD_RECORD)
    for key, value in groups.items():
        if value is ...:
            out.pop(key, None)
        else:
            out[key] = value
    return out


# -------------------------------------------------------------------------------------------------- a complete day
def test_a_complete_day_was_not_held():
    result = judge([eo(at(9, 34, 53)), eo(at(10, 15, 0)), eo(at(12, 46, 30), event="cancelled")])
    assert result.status == di.STATUS_HELD and result.checked == 3 and result.broken == 0, text(result)
    out = text(result)
    assert out.startswith("INV-04 held:") and "3 of 3 entry orders carry why, entry record, quote stamp and open 383.89" in out, out
    assert "Webull 1-minute bar book" in out and "constant" in out, "the open source is said, as a constant, not as a stored field"
    assert "0 unknown stamps" in out, out


def test_two_opens_on_one_day_were_printed_as_one():
    other = record(tape={"open_px": 384.5, "prev_close": 385.0})
    out = text(judge([eo(at(10, 0)), eo(at(11, 0), entry_record=other)]))
    assert "383.89" in out and "384.5" in out, out


# -------------------------------------------------------------------------------------------------- the entry record
@pytest.mark.parametrize("bad,words", [
    ({"v": 1, "fault": "ValueError: no bars"}, "fault"),
    (record(tape={"fault": "KeyError: 'open'"}), "tape"),
    (record(needed={"fault": "ZeroDivisionError"}), "needed"),
    (record(iv={"fault": "TypeError"}), "iv"),
    (record(readings={"drive": {"fault": "AttributeError"}, "donchian": {"why": "not computed"}}), "readings"),
    (record(v=2), "version"),
    ("not a record", "not a table"),
    ([1, 2], "not a table"),
])
def test_an_entry_order_with_a_faulted_entry_record_passed_the_check(bad, words):
    """A top-level fault, a fault in a group, a fault in a sub-reading, a version that is not 1 and a record that is not a table each fail."""
    result = judge([eo(at(10, 0), entry_record=bad)])
    assert result.status == di.STATUS_BROKEN, text(result)
    assert result.broken == 1 and words in text(result), text(result)


def test_an_unread_group_was_called_a_failure():
    """A group that holds only ``why`` is information, never a failure: ``donchian`` is unread by design for every entry."""
    unread = record(iv={"why": "no IV history was given"})
    result = judge([eo(at(10, 0), entry_record=unread)])
    assert result.status == di.STATUS_HELD, text(result)
    assert "unread" in text(result), "an unread group is named as information"


def test_an_order_with_no_entry_record_after_the_go_live_was_held():
    result = judge([eo(at(8, 0), entry_record=...)])
    assert result.status == di.STATUS_BROKEN and "entry_record" in text(result), text(result)


# ----------------------------------------------------------------------------------------- each field has its live instant
def test_an_order_from_before_the_entry_record_was_counted_as_a_failure():
    """23 Nov: why and quote stamp, no record: held. The same order on 24 Nov after 07:03:24 ET: BROKEN."""
    before = judge([eo(at(9, 37, day=dt.date(2026, 11, 23)), entry_record=...)], day=dt.date(2026, 11, 23))
    assert before.status == di.STATUS_HELD, text(before)
    assert "not live" in text(before) or "not yet live" in text(before), text(before)
    after = judge([eo(at(8, 0), entry_record=...)])
    assert after.status == di.STATUS_BROKEN


def test_the_live_from_instants_are_the_exact_ones_each_field_needs():
    """One instant for each field, to the second: removing one, or reading them as a date, changes a verdict here."""
    pins = di.LIVE_FROM
    assert pins["why"] == dt.datetime(2026, 11, 13, 0, 0, tzinfo=di.ET)
    assert pins["quote_stamp"] == dt.datetime(2026, 11, 21, 15, 37, 12, tzinfo=di.ET)
    assert pins["entry_record"] == dt.datetime(2026, 11, 24, 7, 3, 24, tzinfo=di.ET)
    day = dt.date(2026, 11, 24)
    assert judge([eo(at(7, 3, 23, day=day), entry_record=...)], day=day).status != di.STATUS_BROKEN, "one second before the restart"
    assert judge([eo(at(7, 3, 25, day=day), entry_record=...)], day=day).status == di.STATUS_BROKEN, "one second after"
    d21 = dt.date(2026, 11, 21)
    assert judge([eo(at(15, 37, 11, day=d21), quote_stamp=..., entry_record=...)], day=d21).status != di.STATUS_BROKEN
    assert judge([eo(at(15, 37, 13, day=d21), quote_stamp=..., entry_record=...)], day=d21).status == di.STATUS_BROKEN
    d13 = dt.date(2026, 11, 13)
    assert judge([eo(at(0, 0, 1, day=d13), why=..., quote_stamp=..., entry_record=...)], day=d13).status == di.STATUS_BROKEN
    d12 = dt.date(2026, 11, 12)
    assert judge([eo(at(23, 59, day=d12), why=..., quote_stamp=..., entry_record=...)], day=d12).status == di.STATUS_NOT_CHECKED


def test_a_day_before_every_field_existed_was_called_held():
    """12 Nov: 5 orders, none of the four fields existed yet: nothing to check, said so; never ``held``."""
    day = dt.date(2026, 11, 12)
    orders = [eo(at(10, i, day=day), why=..., quote_stamp=..., entry_record=...) for i in range(5)]
    result = judge(orders, day=day)
    assert result.status == di.STATUS_NOT_CHECKED, text(result)
    assert "none of the" in text(result) and "13 Nov 2026" in text(result), text(result)


def test_the_open_was_given_a_live_from_of_its_own():
    """The open sits in the entry record: it is judged from the record's instant and has no instant of its own."""
    assert set(di.LIVE_FROM) == {"why", "quote_stamp", "entry_record"}


# ------------------------------------------------------------------------------------------------------------- the why
@pytest.mark.parametrize("why", ["", "   ", None, ...])
def test_an_empty_why_passed(why):
    result = judge([eo(at(10, 0), why=why)])
    assert result.status == di.STATUS_BROKEN and "why" in text(result), text(result)


# ------------------------------------------------------------------------------------------------------------ the stamp
def test_a_null_quote_stamp_was_called_a_stamp():
    """A carried warm row whose arrival is unknown writes ``quote_stamp: null``. The key is there: UNKNOWN, a WARN, counted apart.
    An absent key is the real defect."""
    unknown = judge([eo(at(10, 0), quote_stamp=None), eo(at(10, 5))])
    assert unknown.status == di.STATUS_WARN and unknown.broken == 0, text(unknown)
    assert "1 unknown stamp" in text(unknown), text(unknown)
    assert judge([eo(at(10, 0), quote_stamp=...)]).status == di.STATUS_BROKEN
    assert judge([eo(at(10, 0), quote_stamp="soon")]).status == di.STATUS_BROKEN, "text that is not a stamp"
    assert judge([eo(at(10, 0), quote_stamp="2026-11-24T14:34:58")]).status == di.STATUS_BROKEN, "a stamp with no zone is an error"
    assert judge([eo(at(10, 0), quote_stamp="2026-11-24T14:34:58Z")]).status == di.STATUS_HELD
    assert judge([eo(at(10, 0), quote_stamp=12345)]).status == di.STATUS_BROKEN


# ------------------------------------------------------------------------------------------------------------ the open
@pytest.mark.parametrize("tape", [
    {"open_px": None, "why": "no one-minute bars this cycle"},
    {"open_px": 0.0}, {"open_px": -1.0}, {"open_px": math.nan}, {"open_px": math.inf}, {"open_px": "383.89"}, {"open_px": True},
    {"prev_close": 385.0},
])
def test_a_missing_open_passed(tape):
    result = judge([eo(at(10, 0), entry_record=record(tape=tape))])
    assert result.status == di.STATUS_BROKEN and "open" in text(result), text(result)


# ------------------------------------------------------------------------------------------------------------ the switch
def test_the_entry_record_switch_off_was_called_a_broken_invariant():
    orders = [eo(at(10, 0), entry_record=...), eo(at(10, 5), entry_record=...)]
    off = judge(orders, settings=SWITCH_OFF)
    assert off.status != di.STATUS_BROKEN, text(off)
    assert "entry record: switch off, not checked" in text(off), text(off)
    assert judge(orders, settings=SETTINGS).status == di.STATUS_BROKEN, "with the switch on the same orders fail"
    assert judge([eo(at(10, 0), entry_record=..., why="")], settings=SWITCH_OFF).status == di.STATUS_BROKEN, "the other fields are still checked"
    assert judge(orders, settings={}).status == di.STATUS_BROKEN, "a settings table that does not say is the default: on"


# ---------------------------------------------------------------------------------------------- cancelled and untagged
def test_a_cancelled_entry_order_was_left_out_of_the_check():
    """24 Nov: 7 entry orders, 6 filled and 1 cancelled. The cancelled one is an order too, and the record is on it."""
    orders = [eo(at(9, 35 + i)) for i in range(6)] + [eo(at(12, 46), event="cancelled", entry_record=...)]
    result = judge(orders)
    assert result.checked == 7 and result.broken == 1, text(result)
    assert "1 of 7" in text(result), text(result)


def test_an_entry_order_with_no_strategy_tag_was_left_out_silently():
    result = judge([eo(at(10, 0))], untagged=2)
    assert "2 orders with no strategy tag were left out" in text(result), text(result)
    assert "1 order with no strategy tag was left out" in text(judge([eo(at(10, 0))], untagged=1))


def test_untagged_orders_never_changed_a_status():
    """Review S1: a discovered long_term entry carries no strategy tag, so it is left out and counted; the count did not change the status. A
    day with a complete tagged order and untagged ones is at least WARN; a day with ONLY untagged orders is not checked, never "no cases"; the
    count is in ``short`` (the summary the command prints). A broken day stays broken and carries the count."""
    held = judge([eo(at(10, 0))], untagged=2)
    assert held.status == di.STATUS_WARN and held.broken == 0, text(held)
    assert held.short == "INV-04 WARN (2 orders with no strategy tag)", held.short
    assert "2 orders with no strategy tag were left out" in text(held)
    only = judge([], untagged=3)
    assert only.status == di.STATUS_NOT_CHECKED and only.checked is None, text(only)
    assert only.short == "INV-04 not checked (3 orders with no strategy tag)", only.short
    assert text(only).startswith("INV-04 not checked:") and "3 orders with no strategy tag" in text(only), text(only)
    broken = judge([eo(at(10, 0), why="")], untagged=1)
    assert broken.status == di.STATUS_BROKEN and broken.short == "INV-04 BROKEN (1 of 1, 1 order with no strategy tag)", broken.short
    unknown = judge([eo(at(10, 0), quote_stamp=None)], untagged=1)
    assert unknown.status == di.STATUS_WARN and unknown.short == "INV-04 WARN (1 unknown stamp, 1 order with no strategy tag)", unknown.short
    assert judge([eo(at(10, 0), quote_stamp=None)]).short == "INV-04 WARN (1 unknown stamp)"
    assert judge([eo(at(10, 0))]).short == "INV-04 held" and judge([]).short == "INV-04 no cases"
    before = judge([eo(at(10, 0, day=dt.date(2026, 11, 12)), why=..., quote_stamp=..., entry_record=...)], day=dt.date(2026, 11, 12), untagged=1)
    assert before.status == di.STATUS_NOT_CHECKED and "1 order with no strategy tag was left out" in text(before)


def test_a_day_with_only_untagged_orders_read_as_no_cases(tmp_path):
    """Through the ledger: the one entry order of the day carries no strategy tag (found at the venue)."""
    def fill(c):
        entry_order(c, when=at(10, 0), long_term=None, strategy=None)
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        results = di.day_results(ro, DAY, SETTINGS)
    finally:
        ro.close()
    result = next(r for r in results if r.code == "INV-04")
    assert result.status == di.STATUS_NOT_CHECKED and result.short == "INV-04 not checked (1 order with no strategy tag)", text(result)
    assert "INV-04 not checked (1 order with no strategy tag)" in di.summary_line(results)


def test_a_day_with_no_entry_order_was_called_a_pass():
    result = judge([])
    assert result.status == di.STATUS_NO_CASES and text(result).startswith("INV-04 no cases:"), text(result)


def test_an_order_with_no_meta_long_term_was_dropped():
    """An order tagged ``long_term`` that carries no ``meta.long_term`` at all lacks every field: BROKEN, not skipped."""
    order = di.EntryOrder("o1", at(10, 0), "filled", None)
    result = di.judge_entry_orders(di.EntryOrders((order,), 0), day=DAY, settings=SETTINGS)
    assert result.status == di.STATUS_BROKEN, text(result)


# ------------------------------------------------------------------------------------------------------------- the ledger
def test_the_loader_and_the_reviews_entry_reader_disagreed_on_which_orders_are_entries(tmp_path):
    """The same orders as ``eod_review.load_entry_orders`` (an exit order, another strategy's order, a simulator order and another day's
    order are left out; a cancelled entry counts), and the untagged ones counted."""
    def fill(c):
        entry_order(c, when=at(9, 35), long_term=good_long_term(), order_id="a")
        entry_order(c, when=at(10, 5), long_term=good_long_term(), event="cancelled", order_id="b")
        entry_order(c, when=at(10, 6), long_term=good_long_term(), strategy="opening_drive", order_id="c")
        entry_order(c, when=at(10, 7), long_term=good_long_term(), venue="simulator", order_id="d")
        entry_order(c, when=at(10, 8), long_term=good_long_term(), exit_=True, order_id="e")
        entry_order(c, when=at(10, 9, day=DAY - dt.timedelta(days=1)), long_term=good_long_term(), order_id="f")
        entry_order(c, when=at(10, 10), long_term=None, strategy=None, order_id="g")           # no tag at all
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        raw = di.load_entry_orders_raw(ro, DAY)
        reviews = er.load_entry_orders(ro, DAY)
    finally:
        ro.close()
    assert sorted(o.order_id for o in raw.orders) == sorted(o["order_id"] for o in reviews) == ["a", "b"]
    assert raw.untagged == 1


def test_an_order_event_with_no_meta_hid_the_record_of_its_earlier_event(tmp_path):
    """One order, two events: ``accepted`` with the meta, then ``filled`` with none. The order's fields are the latest ones that carry a
    ``meta.long_term``, its end is its last event (the review's own rule V10)."""
    from tests._daily_invariants_support import _event

    def fill(c):
        order_id = entry_order(c, when=at(10, 0), long_term=good_long_term(), event="accepted", order_id="two")
        _event(c, order_id, 1, "filled", {"quantity": 1}, at(10, 0, 5), "webull")
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        raw = di.load_entry_orders_raw(ro, DAY)
    finally:
        ro.close()
    assert len(raw.orders) == 1 and raw.orders[0].event == "filled" and raw.orders[0].long_term is not None
    assert di.judge_entry_orders(raw, day=DAY, settings=SETTINGS).status == di.STATUS_HELD


def test_the_entry_check_through_the_ledger_found_a_broken_day(tmp_path):
    def fill(c):
        entry_order(c, when=at(9, 35), long_term=good_long_term())
        entry_order(c, when=at(10, 5), long_term=good_long_term(entry_record={"v": 1, "fault": "RuntimeError: x"}))
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        results = di.day_results(ro, DAY, SETTINGS)
    finally:
        ro.close()
    result = next(r for r in results if r.code == "INV-04")
    assert result.status == di.STATUS_BROKEN and result.broken == 1 and result.checked == 2, text(result)
    assert "10:05" in text(result), "the broken order is named by its time"


# ------------------------------------------------------------------------------------- what the check says about the writer
def test_the_open_source_was_assumed_while_a_second_source_could_feed_long_term():
    """Option A of the brief: the open's source is a constant, true while ``_long_term_direction`` reads the Webull 1-minute bar book and
    NOTHING else. If a second provider may feed ``long_term`` the line would lie: this test then fails and says to store the source."""
    tree = ast.parse((ROOT / "src" / "tbot" / "app.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_long_term_direction")
    attribute_calls = {c.func.attr for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
    assert attribute_calls == {"trading_series"}, f"a second source was added to the open: {attribute_calls}"
    names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    assert "long_term_read_direction" in names
    first = next(s for s in fn.body if isinstance(s, ast.If))
    assert ast.unparse(first.test) == "mode != 'on'", "any mode but `on` gives no direction"
    assert isinstance(first.body[0], ast.Return) and "direction=None" in ast.unparse(first.body[0])
    assert "1-minute bar book" in di.OPEN_SOURCE_TEXT and "09:30" in di.OPEN_SOURCE_TEXT


def test_a_required_key_was_renamed_in_the_writer_and_the_check_went_on():
    """The check reads ``why``, ``quote_stamp`` and ``entry_record`` of ``meta.long_term`` and ``tape.open_px`` of the record: the writer
    still writes them under those names."""
    app = (ROOT / "src" / "tbot" / "app.py").read_text(encoding="utf-8")
    for needle in ('"why": direction_reading.why', '"quote_stamp": (quote.fetched_at.isoformat()', '{"entry_record": entry_record}'):
        assert needle in app, needle
    record_source = (ROOT / "src" / "tbot" / "paper_trading" / "compute" / "long_term_entry_record.py").read_text(encoding="utf-8")
    assert 'TAPE_FIELDS = ("open_px"' in record_source
    assert di.FIELD_NAMES == ("why", "quote_stamp", "entry_record", "open_px")


def test_an_entry_order_at_nine_in_the_evening_was_dated_by_its_utc_day(tmp_path):
    """Review C16: 21:00 ET is 02:00 UTC of the next day. The order belongs to the Eastern date it was sent on."""
    ledger = seed(make_ledger(tmp_path / "e.sqlite3"), lambda c: entry_order(c, when=at(21, 0), long_term=good_long_term()))
    ro = er.open_readonly(ledger)
    try:
        today = di.load_entry_orders_raw(ro, DAY)
        tomorrow = di.load_entry_orders_raw(ro, DAY + dt.timedelta(days=1))
    finally:
        ro.close()
    assert len(today.orders) == 1 and len(tomorrow.orders) == 0, (len(today.orders), len(tomorrow.orders))


def test_an_order_sent_at_the_exact_live_from_instant_escaped_the_check():
    """Review C20: a field is required from its live-from instant INCLUDED, and not from a microsecond earlier."""
    instant = di.LIVE_FROM["entry_record"]
    on_it = judge([eo(instant, entry_record=...)])
    assert on_it.status == di.STATUS_BROKEN and "entry_record is absent" in text(on_it), text(on_it)
    before = judge([eo(instant - dt.timedelta(microseconds=1), entry_record=...)])
    assert before.status == di.STATUS_HELD, text(before)


def test_an_entry_record_with_a_whole_group_missing_passed_the_check():
    """Review C22: a record that lacks a whole group (here the IV group) is a failure, named."""
    result = judge([eo(at(10, 0), entry_record=record(iv=...))])
    assert result.status == di.STATUS_BROKEN and "group iv is missing" in text(result), text(result)
