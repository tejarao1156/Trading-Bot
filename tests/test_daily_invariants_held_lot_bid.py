"""INV-01 (plan row 41, box #154; 25 Nov 2026): every held ``long_term`` lot has a printed bid at most 30 s old, each cycle.

The end-of-day review judges it after the close from ``position_price_snapshot`` (one row for each held lot and cycle: the
bid and the age the exit decision used). A run of 3 or more cycles in a row without a fresh bid is BROKEN: the exit stage
was blind for the lot, and its stop, target and same-day sale act only on a fresh printed bid. Shorter runs are a WARN,
counted. On 23 Nov 2026 two lots were blind for 5 and then 3 cycles (the held read was refused with HTTP 401 and then timed out)
and both stopped later; the register said "4 times in 4 sessions", which is 4 lot-runs in two windows of ONE session.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.research import daily_invariants as di
from tbot.research import eod_review as er
from tests._daily_invariants_support import DAY, OCC_A, OCC_B, at, cycles, lot, snap, stop_order
from tests.eod_review_fixture import make_ledger, seed

SETTINGS = {"cycle_seconds": 60}
OPENED_A = at(9, 35, 53)
OPENED_B = at(9, 38, 55)


def hc(occ: str, when: dt.datetime, age: float | None, *, bid: float | None = 8.0, key: str = "L1") -> er.HeldLotCycle:
    return er.HeldLotCycle(cycle_at=when.astimezone(dt.UTC), occ_symbol=occ, opened_at=key, bid=bid, quote_age_s=age)


def run(occ: str, start: dt.datetime, ages, *, key: str = "L1", bid: float | None = 8.0, step: float = 60.0):
    return [hc(occ, start + dt.timedelta(seconds=i * step), a, bid=bid, key=key) for i, a in enumerate(ages)]


def judge(rows, *, day: dt.date = DAY, unmatched: int = 0, scope_start=di.INV01_SCOPE_START, cycle_seconds: float = 60.0):
    return di.judge_held_lot_bids(er.HeldLotCycles(day, tuple(rows), unmatched), cycle_seconds=cycle_seconds, scope_start=scope_start)


def text(result) -> str:
    return "\n".join(result.lines)


# ----------------------------------------------------------------------------------------------- the register's tests
def test_three_stale_cycles_in_a_row_raised_no_error():
    """Three cycles at 31 s or more print BROKEN with the lot, the start, the end and the length."""
    rows = run(OCC_A, at(10, 33, 8), [236.0, 296.0, 356.0])
    result = judge(rows)
    assert result.status == di.STATUS_BROKEN, text(result)
    out = text(result)
    assert out.startswith("INV-01 BROKEN:"), out
    assert OCC_A in out and "3 cycles in a row" in out, out
    assert "10:33:08" in out and "10:35:08" in out, "the run's first and last cycle are named in Eastern time"
    assert "age 236 s to 356 s" in out, out
    assert "Exposure, not a loss" in out, "the line says exposure, never loss"
    assert result.broken == 1 and result.checked == 3


def test_two_stale_cycles_raised_an_error():
    """A run of 2 is a WARN only; so is a lone stale cycle."""
    rows = run(OCC_A, at(10, 33, 8), [236.0, 296.0, 5.0, 40.0, 3.0])
    result = judge(rows)
    assert result.status == di.STATUS_WARN, text(result)
    assert text(result).startswith("INV-01 WARN:") and "BROKEN" not in text(result)
    assert "2 runs" in text(result) and "longest 2" in text(result), text(result)
    assert result.broken == 0


def test_a_run_of_three_was_not_four_and_a_run_of_two_was_not_three():
    """The threshold is exactly 3 (a mutant moved it to 4 or to 2)."""
    assert judge(run(OCC_A, at(11, 0), [40.0, 40.0, 40.0, 5.0])).status == di.STATUS_BROKEN
    assert judge(run(OCC_A, at(11, 0), [40.0, 40.0, 5.0, 40.0, 40.0, 5.0])).status == di.STATUS_WARN


def test_the_fresh_bound_was_not_the_exit_rules_bound():
    """A bid exactly 30.0 s old is fresh and one 30.5 s old is not (the exits' ``trail_max_quote_age_s``)."""
    from tbot.risk.exits import ExitRules

    assert di.FRESH_AGE_S == ExitRules().trail_max_quote_age_s == er.FRESH_QUOTE_AGE_S == 30.0
    assert judge(run(OCC_A, at(11, 0), [30.0, 30.0, 30.0])).status == di.STATUS_HELD
    assert judge(run(OCC_A, at(11, 0), [30.5, 30.5, 30.5])).status == di.STATUS_BROKEN
    assert judge(run(OCC_A, at(11, 0), [0.0, 0.0, 0.0])).status == di.STATUS_HELD, "an age of exactly 0 is fresh"


def test_a_missing_bid_or_age_was_counted_as_a_fresh_bid():
    """Unknown is not fresh: 10 cycles of 17 Nov had no bid and no age. A null age, a null bid and a zero bid each count as stale."""
    assert judge(run(OCC_A, at(11, 0), [None, None, None])).status == di.STATUS_BROKEN
    assert judge(run(OCC_A, at(11, 0), [5.0, 5.0, 5.0], bid=None)).status == di.STATUS_BROKEN
    assert judge(run(OCC_A, at(11, 0), [5.0, 5.0, 5.0], bid=0.0)).status == di.STATUS_BROKEN
    assert judge(run(OCC_A, at(11, 0), [math.nan, math.inf, 5.0], bid=8.0)).status == di.STATUS_WARN, "a non-finite age is not fresh"
    assert judge(run(OCC_A, at(11, 0), [math.nan] * 3, bid=8.0)).status == di.STATUS_BROKEN, "three NaN ages in a row are three stale cycles"
    assert judge(run(OCC_A, at(11, 0), [math.inf] * 3, bid=8.0)).status == di.STATUS_BROKEN
    assert judge(run(OCC_A, at(11, 0), [5.0] * 3, bid=math.nan)).status == di.STATUS_BROKEN, "a NaN bid is not a bid"


def test_a_negative_quote_age_was_counted_as_fresh():
    """A stamp ahead of the clock (a slow host) gives a negative age: the exit rules refuse it, so it is not fresh here either."""
    result = judge(run(OCC_A, at(11, 0), [-1.0, -5.0, -0.5]))
    assert result.status == di.STATUS_BROKEN, text(result)


def test_a_gap_in_the_cycles_was_counted_as_fresh():
    """No row for 3 minutes is "cycles with no row": never fresh, never an unmarked day. The check cannot say ``held`` over a hole."""
    rows = run(OCC_A, at(11, 0), [5.0, 5.0]) + run(OCC_A, at(11, 5), [5.0, 5.0])
    result = judge(rows)
    assert result.status == di.STATUS_WARN, text(result)
    assert "3 cycles with no row" in text(result), text(result)
    assert "every one of the 4 held-lot cycles that has a row" in text(result) and "0 of 4" not in text(result), text(result)
    assert result.detail["missing_cycles"] == 3
    # a gap of exactly 150 s is a late cycle, not a hole; 151 s is
    assert judge(run(OCC_A, at(11, 0), [5.0]) + run(OCC_A, at(11, 2, 30), [5.0])).status == di.STATUS_HELD
    assert judge(run(OCC_A, at(11, 0), [5.0]) + run(OCC_A, at(11, 2, 31), [5.0])).status == di.STATUS_WARN


def test_a_gap_hid_a_stale_run_that_the_brief_split_at_the_hole():
    """17 Nov 2026: a restart left a 197 s hole inside a 134-cycle run; the brief counts the two pieces as two runs (14 runs, 7 windows).
    A hole ends a run on each side and is counted apart."""
    rows = run(OCC_A, at(10, 0), [60.0] * 4) + run(OCC_A, at(10, 6), [60.0] * 3)
    result = judge(rows)
    assert result.status == di.STATUS_BROKEN
    assert result.broken == 2, "two runs, one on each side of the hole"
    assert result.detail["missing_cycles"] >= 1


def test_a_stale_run_was_joined_across_the_close_and_the_next_open(tmp_path):
    """The session is cut at the Eastern open and close: a lot held overnight with 2 stale cycles at 15:58 and 2 at 09:30 the next day
    has no run of 3 on either day (the rows after 16:00 and before 09:30 are not in a session)."""
    day2 = DAY + dt.timedelta(days=1)

    def fill(c):
        opened = at(15, 0)
        lot(c, OCC_A, opened)
        cycles(c, OCC_A, opened, at(15, 57), [40.0, 40.0, 40.0, 40.0, 40.0])             # 15:57, 15:58, 15:59, 16:00, 16:01
        cycles(c, OCC_A, opened, at(9, 28, day=day2), [40.0, 40.0, 40.0, 40.0])        # 09:28, 09:29, 09:30, 09:31
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        one = er.load_held_lot_cycles(ro, DAY)
        two = er.load_held_lot_cycles(ro, day2)
    finally:
        ro.close()
    assert [r.cycle_at.astimezone(di.ET).strftime("%H:%M") for r in one.rows] == ["15:57", "15:58", "15:59"], "16:00 is not in the session"
    assert [r.cycle_at.astimezone(di.ET).strftime("%H:%M") for r in two.rows] == ["09:30", "09:31"], "09:29 is not in the session"
    assert judge(one.rows, day=DAY).status == di.STATUS_BROKEN, "3 stale cycles inside one session are a run"
    assert judge(two.rows, day=day2).status == di.STATUS_WARN, "2 stale cycles on the next morning are not joined to the evening's"


def test_a_lot_that_never_closed_hid_its_stale_cycles(tmp_path):
    """The reader must not depend on a round trip: a lot with no exit fill, never sold, still shows its blind cycles."""
    def fill(c):
        opened = at(10, 0)
        lot(c, OCC_A, opened)                                   # an entry fill and nothing after it
        cycles(c, OCC_A, opened, at(10, 1), [236.0, 296.0, 356.0, 416.0, 477.0])
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        results = di.day_results(ro, DAY, SETTINGS)
    finally:
        ro.close()
    one = next(r for r in results if r.code == "INV-01")
    assert one.status == di.STATUS_BROKEN, text(one)
    assert "5 cycles in a row" in text(one) and "age 236 s to 477 s" in text(one), text(one)


def test_the_session_was_cut_at_the_utc_date(tmp_path):
    """Eastern bounds: 15:59 ET is 20:59 UTC of the SAME day; 21:30 ET of 23 Nov is already 24 Nov in UTC and belongs to neither
    session. On Fri 27 Nov 2026 the session ends at 13:00 ET, so 13:30 ET is outside it."""
    early_close = dt.date(2026, 11, 27)

    def fill(c):
        opened = at(9, 40)
        lot(c, OCC_A, opened)
        cycles(c, OCC_A, opened, at(15, 59), [5.0])                                         # in the session of 24 Nov
        cycles(c, OCC_A, opened, at(21, 30, day=DAY - dt.timedelta(days=1)), [5.0])         # 21:30 ET on 23 Nov: 02:30 UTC on 24 Nov
        opened2 = at(9, 40, day=early_close)
        lot(c, OCC_B, opened2)
        cycles(c, OCC_B, opened2, at(12, 58, day=early_close), [5.0, 5.0])                  # 12:58, 12:59
        cycles(c, OCC_B, opened2, at(13, 0, day=early_close), [5.0, 5.0])                   # 13:00, 13:01: after the early close
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        tuesday = er.load_held_lot_cycles(ro, DAY)
        monday = er.load_held_lot_cycles(ro, DAY - dt.timedelta(days=1))
        friday = er.load_held_lot_cycles(ro, early_close)
    finally:
        ro.close()
    assert len(tuesday.rows) == 1, "the 21:30 ET row of the evening before is not in 24 Nov"
    assert len(monday.rows) == 0, "an after-hours row is in no session"
    assert [r.cycle_at.astimezone(di.ET).strftime("%H:%M") for r in friday.rows] == ["12:58", "12:59"], "a 13:00 close ends the session at 13:00"


def test_a_day_before_the_held_read_was_called_a_regression():
    """No judgement before 19 Nov 2026 (the first session of the same-day regime): the same rows are BROKEN with the scope lifted."""
    rows = run(OCC_A, at(10, 0, day=dt.date(2026, 11, 17)), [300.0] * 6)
    before = judge(rows, day=dt.date(2026, 11, 17))
    assert before.status == di.STATUS_NOT_CHECKED, text(before)
    assert "19 Nov 2026" in text(before) and "BROKEN" not in text(before), text(before)
    assert judge(rows, day=dt.date(2026, 11, 17), scope_start=None).status == di.STATUS_BROKEN
    assert judge(run(OCC_A, at(10, 0, day=dt.date(2026, 11, 19)), [300.0] * 6), day=dt.date(2026, 11, 19)).status == di.STATUS_BROKEN


def test_the_invariant_check_raised_and_stopped_the_cycle(tmp_path, monkeypatch):
    """One invariant that raises leaves the report and the other two lines (the register's name for the mistake: a failing check
    stopped the cycle)."""
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda c: None)

    def boom(*args, **kwargs):
        raise RuntimeError("the INV-01 judge broke")

    monkeypatch.setattr(di, "judge_held_lot_bids", boom)
    ro = er.open_readonly(ledger)
    try:
        results = di.day_results(ro, DAY, SETTINGS)
    finally:
        ro.close()
    assert [r.code for r in results] == ["INV-01", "INV-03", "INV-04"]
    assert results[0].status == di.STATUS_NOT_CHECKED and "RuntimeError" in text(results[0]), text(results[0])
    assert results[1].status == di.STATUS_NO_CASES and results[2].status == di.STATUS_NO_CASES


def test_the_review_read_the_held_cycles_outside_its_allowed_reader():
    """``tests/test_nothing_reads_the_position_price_snapshot.py`` allows ONE reader, ``eod_review.py``. The new module reads the table
    through it and names it in no SQL."""
    import pathlib
    import re

    source = pathlib.Path(di.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\bSELECT\b[^;]*?\bFROM\s+[\"'`]?position_price_snapshot\b", source, re.IGNORECASE | re.DOTALL)
    assert "load_held_lot_cycles" in source and hasattr(er, "load_held_lot_cycles")


# ------------------------------------------------------------------------------------------------ counting and the line
def test_the_register_counted_lots_where_windows_were_the_event():
    """23 Nov 2026: two lots held together, blind in the same two windows (10:33 to 10:37, five cycles; 10:45 to 10:47, three). The
    register called it "4 times in 4 sessions": it is 4 lot-runs in 2 windows of one session."""
    rows = []
    for occ, key in ((OCC_A, "A"), (OCC_B, "B")):
        rows += run(occ, at(10, 0), [5.0] * 33, key=key)
        rows += run(occ, at(10, 33, 8), [236.0, 296.0, 356.0, 416.0, 477.0], key=key)
        rows += run(occ, at(10, 38, 8), [5.0] * 7, key=key)
        rows += run(occ, at(10, 45, 8), [200.0, 260.0, 320.0], key=key)
    result = judge(rows, day=dt.date(2026, 11, 23))
    assert result.status == di.STATUS_BROKEN
    assert (result.detail["runs"], result.detail["windows"], result.detail["longest"], result.detail["lots"]) == (4, 2, 5, 2)
    assert "4 lot-runs" in text(result) and "2 windows" in text(result) and "2 lots" in text(result), text(result)
    assert result.broken == 4
    assert sum(1 for line in result.lines if line.startswith("  - ")) == 4, "one line for each run"


def test_two_lots_blind_one_cycle_apart_were_two_windows():
    """Windows merge runs that overlap or touch within one cycle; a pause of two cycles between them makes two windows."""
    near = run(OCC_A, at(10, 0), [60.0] * 3, key="A") + run(OCC_B, at(10, 3), [60.0] * 3, key="B")          # B starts one cycle after A ends
    far = run(OCC_A, at(10, 0), [60.0] * 3, key="A") + run(OCC_B, at(10, 4), [60.0] * 3, key="B")           # two cycles after
    assert judge(near).detail["windows"] == 1
    assert judge(far).detail["windows"] == 2


def test_a_held_day_said_every_cycle_was_fresh_and_named_the_lots_and_the_session():
    rows = run(OCC_A, at(10, 0), [5.0] * 6, key="A") + run(OCC_B, at(11, 0), [3.0] * 4, key="B")
    result = judge(rows)
    assert result.status == di.STATUS_HELD and result.broken == 0 and result.checked == 10
    out = text(result)
    assert out.startswith("INV-01 held:") and "10 of 10 held-lot cycles" in out and "2 lots" in out, out
    assert "09:30 to 16:00 ET" in out and "at most 30 s old" in out and "Longest stale run: 0" in out, out


def test_a_day_with_no_held_lot_was_called_a_pass():
    result = judge([])
    assert result.status == di.STATUS_NO_CASES and result.checked == 0
    assert text(result).startswith("INV-01 no cases:"), text(result)


def test_rows_with_no_lot_match_were_dropped_without_a_number():
    """The join is a match of the lot's key with an entry fill; a row it does not name is left out AND counted, and the count is in the
    line, in the result and in the summary the command prints."""
    result = judge(run(OCC_A, at(10, 0), [5.0] * 3), unmatched=7)
    assert "rows with no lot match: 7" in text(result), text(result)
    assert result.detail["unmatched"] == 7 and "7 rows with no lot match" in result.short


def test_an_unmatched_row_never_changed_a_status():
    """Review S1: a lot whose entry fill the join cannot name is blind for 20 cycles and every row is unmatched; the day read "no cases"
    (or "held" beside a second, matched lot) and the summary line carried no number. Now: a matched day with rows left out is at least WARN;
    a day where NO row matched is not checked; the number is in ``short``."""
    fresh = run(OCC_A, at(10, 0), [5.0] * 6)
    warn = judge(fresh, unmatched=7)
    assert warn.status == di.STATUS_WARN and warn.broken == 0, text(warn)
    assert warn.short == "INV-01 WARN (7 rows with no lot match)", warn.short
    assert text(warn).startswith("INV-01 WARN:") and "6 held-lot cycles" in text(warn), text(warn)
    broken = judge(run(OCC_A, at(10, 0), [60.0] * 4), unmatched=7)
    assert broken.status == di.STATUS_BROKEN and broken.short == "INV-01 BROKEN (1 run, 7 rows with no lot match)", broken.short
    nothing = judge([], unmatched=20)
    assert nothing.status == di.STATUS_NOT_CHECKED and nothing.checked is None, text(nothing)
    assert nothing.short == "INV-01 not checked (20 rows with no lot match)", nothing.short
    assert text(nothing).startswith("INV-01 not checked:") and "rows with no lot match: 20" in text(nothing), text(nothing)
    assert judge([]).status == di.STATUS_NO_CASES and judge([]).short == "INV-01 no cases", "no row and no unmatched row is still no cases"
    assert judge(fresh).status == di.STATUS_HELD and judge(fresh).short == "INV-01 held", "nothing left out is still held"


@pytest.mark.parametrize("how", ["naive stamp", "no strategy tag"])
def test_a_lot_the_join_could_not_name_was_a_day_of_no_cases(tmp_path, how):
    """A lot blind for 20 cycles whose entry fill carries a stamp with no zone, or whose entry order carries no strategy tag (a lot found at
    the venue): every row is unmatched. The day was "no cases", or "held" beside a second lot that was matched."""
    opened = at(10, 0)
    blind = [300.0] * 20

    def fill(c):
        if how == "naive stamp":
            lot(c, OCC_A, opened, stamp=opened.replace(tzinfo=None).isoformat())
        else:
            lot(c, OCC_A, opened, strategy=None)
        cycles(c, OCC_A, opened, at(10, 1), blind)
    ledger = seed(make_ledger(tmp_path / "a.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        alone = di.day_results(ro, DAY, SETTINGS)
    finally:
        ro.close()
    one = alone[0]
    assert one.status == di.STATUS_NOT_CHECKED, text(one)
    assert one.short == "INV-01 not checked (20 rows with no lot match)", one.short
    assert di.summary_line(alone).startswith("invariants: INV-01 not checked (20 rows with no lot match)"), di.summary_line(alone)

    def beside(c):
        fill(c)
        second = at(10, 30)
        lot(c, OCC_B, second)
        cycles(c, OCC_B, second, at(10, 31), [4.0] * 5)
    ledger2 = seed(make_ledger(tmp_path / "b.sqlite3"), beside)
    ro = er.open_readonly(ledger2)
    try:
        two = di.day_results(ro, DAY, SETTINGS)[0]
    finally:
        ro.close()
    assert two.status == di.STATUS_WARN and two.checked == 5, text(two)
    assert two.short == "INV-01 WARN (20 rows with no lot match)", two.short


def test_a_window_ended_before_the_longest_run_in_it_did():
    """Mutant X06 of the review: a run that lies inside an earlier, longer run must not shorten the window. Lot A is blind from 10:00 to 10:10,
    lot B from 10:02 to 10:04 (inside it), lot C from 10:08 to 10:10: one window, not two."""
    third = "TSLA261218C00500000"
    rows = (run(OCC_A, at(10, 0), [90.0] * 11, key="A") + run(OCC_B, at(10, 2), [90.0] * 3, key="B")
            + run(third, at(10, 8), [90.0] * 3, key="C"))
    result = judge(rows)
    assert result.detail["runs"] == 3 and result.detail["windows"] == 1, result.detail
    assert "1 window" in text(result) and "3 lots" in text(result), text(result)


# ------------------------------------------------------------------------------------------ a lot with no rows (review N2)
def _silent(tmp_path, fill, *, name="s", day=DAY):
    ledger = seed(make_ledger(tmp_path / f"{name}.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        results = di.day_results(ro, day, SETTINGS)
    finally:
        ro.close()
    return results[0]


def test_a_lot_with_no_rows_for_its_held_time_was_a_day_that_held(tmp_path):
    """Review N2: the lots are read from the entry fills, so a lot that was held and has no row at all is seen. It reads WARN, never "no cases"
    and never "held": "no rows recorded for lot X (held HH:MM-HH:MM)"."""
    def fill(c):
        lot(c, OCC_A, at(9, 35, 53))                     # never sold, never recorded
    one = _silent(tmp_path, fill)
    assert one.status == di.STATUS_WARN and one.checked == 0, text(one)
    assert f"no rows recorded for lot {OCC_A} (held 09:35-16:00 ET)" in text(one), text(one)
    assert one.short == "INV-01 WARN (1 lot with no rows)", one.short
    assert one.detail["silent_lots"] == 1


def test_the_held_time_of_a_lot_with_no_rows_ended_at_its_sale_or_the_close(tmp_path):
    def sold(c):
        lot(c, OCC_A, at(10, 0))
        stop_order(c, when=at(10, 30), reason="long_term_target", occ=OCC_A, fill_delay_s=0.0)
    assert f"no rows recorded for lot {OCC_A} (held 10:00-10:30 ET)" in text(_silent(tmp_path, sold, name="sold"))

    def overnight(c):
        lot(c, OCC_B, at(15, 0, day=DAY - dt.timedelta(days=1)))
    assert f"no rows recorded for lot {OCC_B} (held 09:30-16:00 ET)" in text(_silent(tmp_path, overnight, name="over"))

    def second_of_two(c):                                 # the same contract bought twice: FIFO pairs each sale with its own lot
        lot(c, OCC_A, at(9, 40))
        stop_order(c, when=at(10, 0), reason="long_term_target", occ=OCC_A, fill_delay_s=0.0)
        lot(c, OCC_A, at(12, 0))
        stop_order(c, when=at(13, 0), reason="long_term_target", occ=OCC_A, fill_delay_s=0.0)
    out = text(_silent(tmp_path, second_of_two, name="two"))
    assert "(held 09:40-10:00 ET)" in out and "(held 12:00-13:00 ET)" in out, out

    def overlapping(c):                                   # first in, first out: the first sale closes the OLDER lot
        lot(c, OCC_A, at(9, 40))
        lot(c, OCC_A, at(9, 50))
        stop_order(c, when=at(10, 0), reason="long_term_target", occ=OCC_A, fill_delay_s=0.0)
        stop_order(c, when=at(13, 0), reason="long_term_target", occ=OCC_A, fill_delay_s=0.0)
    fifo = text(_silent(tmp_path, overlapping, name="fifo"))
    assert "(held 09:40-10:00 ET)" in fifo and "(held 09:50-13:00 ET)" in fifo, fifo


def test_a_simulator_lot_with_no_rows_was_called_silent(tmp_path):
    """The cross-check reads the Webull paper venue's lots only: a lot of the simulator venue has no row in the table by design."""
    def fill(c):
        lot(c, OCC_A, at(9, 40), venue="simulator")
    assert _silent(tmp_path, fill, name="sim").status == di.STATUS_NO_CASES


def test_a_lot_with_rows_or_held_for_under_two_cycles_was_called_silent(tmp_path):
    def fill(c):
        opened = at(10, 0)
        lot(c, OCC_A, opened)
        cycles(c, OCC_A, opened, at(10, 1), [4.0] * 5)    # recorded: not silent
        lot(c, OCC_B, at(11, 0))                          # bought and sold inside one and a half cycles: no row is due
        stop_order(c, when=at(11, 1, 30), reason="long_term_target", occ=OCC_B, fill_delay_s=0.0)
    one = _silent(tmp_path, fill)
    assert one.status == di.STATUS_HELD and one.detail["silent_lots"] == 0, text(one)


def test_rows_that_stopped_early_before_the_sale_were_seen():
    """A LIMIT, pinned so that a change is noticed: rows that stop early BEFORE a lot's sale or the close are not seen (only a lot with no row
    at all is). A lot held from 10:00 to 15:00 whose rows end at 10:05 reads held."""
    result = judge(run(OCC_A, at(10, 0), [4.0] * 6))
    assert result.status == di.STATUS_HELD, "the module does not know the lot was held to 15:00 (the entry says so)"


def test_the_join_missed_a_lot_whose_stamp_was_written_in_another_form(tmp_path):
    """The entry fill's stamp and the snapshot's ``opened_at`` are two texts of one instant. They are matched as instants, not as
    strings: a 'Z' suffix or an offset of -05:00 on one side does not drop the lot (the brief's risk 3)."""
    opened = at(10, 0)

    def fill(c):
        lot(c, OCC_A, opened, stamp=opened.isoformat())                    # written in Eastern time with an offset
        cycles(c, OCC_A, opened, at(10, 1), [5.0, 5.0])                     # the snapshot key is the UTC text
        lot(c, OCC_B, at(10, 5), stamp=at(10, 5).astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        cycles(c, OCC_B, at(10, 5), at(10, 6), [5.0])
        # a snapshot of a lot no entry fill names
        cycles(c, "TSLA261218C00500000", at(10, 7), at(10, 8), [5.0, 5.0, 5.0])
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        held = er.load_held_lot_cycles(ro, DAY)
    finally:
        ro.close()
    assert sorted({r.occ_symbol for r in held.rows}) == [OCC_A, OCC_B]
    assert len(held.rows) == 3 and held.unmatched == 3, (len(held.rows), held.unmatched)


def test_a_simulator_row_was_judged_as_a_held_lot(tmp_path):
    def fill(c):
        opened = at(10, 0)
        lot(c, OCC_A, opened)
        cycles(c, OCC_A, opened, at(10, 1), [5.0, 5.0], venue="simulator")
        cycles(c, OCC_A, opened, at(10, 3), [5.0, 5.0])
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        held = er.load_held_lot_cycles(ro, DAY)
    finally:
        ro.close()
    assert len(held.rows) == 2, "only the Webull paper venue's rows are judged"


def test_a_lot_reopened_the_same_day_was_blended_with_its_first_run(tmp_path):
    """24 Nov: the 415 call was bought, sold and bought again. The lot's key is its ``opened_at``: two lots, never one run."""
    first, second = at(9, 35, 53), at(12, 46, 30)

    def fill(c):
        lot(c, OCC_A, first)
        lot(c, OCC_A, second)
        cycles(c, OCC_A, first, at(9, 36), [40.0, 40.0])
        cycles(c, OCC_A, second, at(12, 47), [40.0])
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        held = er.load_held_lot_cycles(ro, DAY)
    finally:
        ro.close()
    assert judge(held.rows).status == di.STATUS_WARN, "2 stale cycles of one lot and 1 of the next are not a run of 3"


def _held(tmp_path, fill, *, name="h"):
    ledger = seed(make_ledger(tmp_path / f"{name}.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        return er.load_held_lot_cycles(ro, DAY)
    finally:
        ro.close()


def test_two_lots_of_one_contract_close_together_were_one_run(tmp_path):
    """Review A17 (the verifier): the lots of the test above are three hours apart, so the rule for a hole hid the merge. Here the second lot of
    the contract is bought half a minute after the first one's last row: by the contract the rows are one unbroken line of 4 stale cycles
    (BROKEN), by the lot (its key is its ``opened_at``) they are two runs of 2 (a WARN)."""
    first, second = at(10, 0), at(10, 2, 30)

    def fill(c):
        lot(c, OCC_A, first)
        lot(c, OCC_A, second)
        cycles(c, OCC_A, first, at(10, 1), [40.0, 40.0])      # 10:01 and 10:02: the first lot
        cycles(c, OCC_A, second, at(10, 3), [40.0, 40.0])     # 10:03 and 10:04: the second lot
    held = _held(tmp_path, fill)
    result = judge(held.rows)
    assert held.unmatched == 0 and result.detail["lots"] == 2, result.detail
    assert result.status == di.STATUS_WARN and result.detail["runs"] == 0 and result.detail["warn_runs"] == 2, text(result)


def test_a_row_of_another_lot_of_the_same_contract_was_matched_by_the_contract_alone(tmp_path):
    """Review L10: a row is matched to a lot by the contract AND the instant of the entry fill. A row whose key no entry fill names (another
    strategy's lot, a stale key) is left out and counted even when another lot of the same contract exists."""
    def fill(c):
        lot(c, OCC_A, at(10, 0))
        snap(c, OCC_A, at(10, 0), at(10, 1))                  # the lot's own row
        snap(c, OCC_A, at(11, 0), at(11, 1))                  # a row of a lot no entry fill names
    held = _held(tmp_path, fill)
    assert len(held.rows) == 1 and held.unmatched == 1, (len(held.rows), held.unmatched)


def test_a_null_age_or_a_null_bid_was_read_as_zero_by_the_loader(tmp_path):
    """Review L11 and L12: a NULL in the table is unknown, never 0.0. Through the loader: a bid with no age, an age with no bid and neither
    are three stale cycles in a row (BROKEN), and only the row with neither is "no bid and no age at all" (17 Nov: 10 such rows)."""
    opened = at(10, 0)

    def fill(c):
        lot(c, OCC_A, opened)
        snap(c, OCC_A, opened, at(10, 1), bid=8.0, age=None)
        snap(c, OCC_A, opened, at(10, 2), bid=None, age=5.0)
        snap(c, OCC_A, opened, at(10, 3), bid=None, age=None)
    held = _held(tmp_path, fill)
    assert [(r.bid, r.quote_age_s) for r in held.rows] == [(8.0, None), (None, 5.0), (None, None)]
    result = judge(held.rows)
    assert result.status == di.STATUS_BROKEN and result.detail["not_fresh"] == 3, text(result)
    assert result.detail["unknown_rows"] == 1 and "1 of them with no bid and no age at all" in text(result), text(result)


def test_the_cycle_length_was_a_constant_where_the_settings_hold_it():
    """A gap is 2.5 cycles: with a 30 s cycle a hole of 80 s is a gap, with the 60 s default it is not."""
    rows = run(OCC_A, at(11, 0), [5.0]) + run(OCC_A, at(11, 1, 20), [5.0])
    assert judge(rows, cycle_seconds=60.0).status == di.STATUS_HELD
    assert judge(rows, cycle_seconds=30.0).status == di.STATUS_WARN


@pytest.mark.parametrize("bad", [0, -5, None, "x", math.nan, True])
def test_an_unreadable_cycle_length_was_used_as_the_cycle_length(bad, tmp_path):
    """The settings' ``cycle_seconds`` that is not a positive finite number falls back to 60 s, said nowhere and breaking nothing."""
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda c: None)
    ro = er.open_readonly(ledger)
    try:
        results = di.day_results(ro, DAY, {"cycle_seconds": bad})
    finally:
        ro.close()
    assert [r.code for r in results] == ["INV-01", "INV-03", "INV-04"]


def test_the_invariant_line_prefixes_changed_under_a_reader():
    """A later reader (box #166) parses the line; the five prefixes are pinned."""
    assert di.LINE_PREFIXES == ("held:", "WARN:", "BROKEN:", "no cases:", "not checked:")
    for status, prefix in zip((di.STATUS_HELD, di.STATUS_WARN, di.STATUS_BROKEN, di.STATUS_NO_CASES, di.STATUS_NOT_CHECKED),
                              di.LINE_PREFIXES, strict=True):
        assert f"{status}:" == prefix
