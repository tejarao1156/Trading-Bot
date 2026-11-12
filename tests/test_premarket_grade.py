"""How a morning is graded: the outcome, the retries, the expiry, immutability.

Build group PM-A, DESIGN-premarket-predictor-2026-09-28 sections 5 and 12
(CC14-CC21, CC39). Every test is named after the mistake it guards and was
mutation-proven.
"""
from __future__ import annotations

import datetime as dt

import pytest
from _premarket_support import (
    MON,
    SESSION,
    SOURCE,
    SYMBOL,
    BarsRead,
    Providers,
    et,
    gap_quote,
    make_db,
    minute_series,
    put_row,
    recorder,
)

from tbot.compute import premarket as pm
from tbot.market_calendar import session_for
from tbot.shadow_learning.compute.opening_drive import official_open_price
from tbot.storage import premarket_call as store


def _called(conn, p, *, gap=0.008):
    """A final UP call on Monday, then the recorder it was made with."""
    p.quote = gap_quote(gap=gap)
    r = recorder(conn, p)
    r.run(et(9, 25))
    assert store.get_row(conn, MON, SYMBOL)["final"] == 1
    return r


def test_the_outcome_was_measured_from_the_first_bar_available_rather_than_the_official_open(
        tmp_path):
    """CC14: no 09:30 bar, the 09:31-09:45 bars exist. Retried to expiry, then
    `missing_open_bar`. Never measured from 09:31."""
    series = minute_series(SESSION, skip=(0,))
    assert series.bars[0].ts == SESSION.open + dt.timedelta(minutes=1)
    outcome = pm.measure_outcome(series, SESSION, et(9, 50), symbol=SYMBOL)
    assert outcome.graded is False and outcome.why == "missing_open_bar"
    assert outcome.open_price is None

    conn = make_db(tmp_path)
    p = Providers(bars=BarsRead(series, SOURCE))
    r = _called(conn, p)
    for minute in (46, 52, 58):
        r.run(et(9, minute))
    row = store.get_row(conn, MON, SYMBOL)
    assert row["graded"] == 0 and row["move"] is None, "graded from a substitute bar"
    assert row["grade_why"] == "missing_open_bar" and row["grade_attempts"] >= 2
    r.run(et(16, 1))
    row = store.get_row(conn, MON, SYMBOL)
    assert row["excluded_reason"] == "missing_open_bar"
    assert row["graded"] == 1 and row["outcome"] is None

    # And a missing END bar is its own reason, at expiry.
    conn2 = make_db(tmp_path / "b")
    p2 = Providers(bars=BarsRead(minute_series(SESSION, skip=(14,)), SOURCE))
    r2 = _called(conn2, p2)
    r2.run(et(9, 47))
    r2.run(et(16, 1))
    assert store.get_row(conn2, MON, SYMBOL)["excluded_reason"] == "missing_end_bar"


def test_the_premarket_entry_disagreed_with_the_drives_official_open():
    """The predictor's entry IS `official_open_price` on the same series."""
    series = minute_series(SESSION, open_=380.12, end_close=381.5)
    outcome = pm.measure_outcome(series, SESSION, et(9, 50), symbol=SYMBOL)
    assert outcome.open_price == official_open_price(series, SESSION) == 380.12
    assert outcome.end_price == 381.5
    assert outcome.move == pytest.approx(381.5 / 380.12 - 1)
    # Both go missing together: there is no second opinion about the open.
    gapped = minute_series(SESSION, skip=(0,))
    assert official_open_price(gapped, SESSION) is None
    assert pm.measure_outcome(gapped, SESSION, et(9, 50)).open_price is None


def test_a_forming_bar_graded_the_morning(tmp_path):
    """CC15: at 09:45:30 the 09:44 bar is still forming. Not graded."""
    series = minute_series(SESSION)
    assert pm.measure_outcome(series, SESSION, et(9, 45, 30)).graded is False
    assert pm.measure_outcome(series, SESSION, et(9, 45, 59)).why == "missing_end_bar"
    assert pm.measure_outcome(series, SESSION, et(9, 46)).graded is True
    # The recorder does not even ask before the bar is final.
    conn = make_db(tmp_path)
    p = Providers(bars=BarsRead(series, SOURCE))
    r = _called(conn, p)
    r.run(et(9, 45, 30))
    assert p.bars_calls == 0 and store.get_row(conn, MON, SYMBOL)["graded"] == 0
    r.run(et(9, 46))
    assert p.bars_calls == 1 and store.get_row(conn, MON, SYMBOL)["graded"] == 1


def test_the_entry_and_exit_prices_came_from_different_sources(tmp_path):
    """CC16: entry from one series and exit from another. Only ONE series is
    ever used per attempt, so a provider that would supply the open from one call
    and the end from another never gets to."""
    open_only = minute_series(SESSION, upto=5)                 # 09:30..09:34
    end_only = minute_series(SESSION, skip=tuple(range(0, 14)), open_=380.0,
                             end_close=390.0)                  # 09:44 onward

    calls = []

    def alternating(_session, _at):
        calls.append(1)
        return BarsRead(open_only if len(calls) % 2 else end_only,
                        "source_a" if len(calls) % 2 else "source_b")

    conn = make_db(tmp_path)
    p = Providers(bars_fn=alternating)
    r = _called(conn, p)
    r.run(et(9, 46))
    r.run(et(9, 52))
    row = store.get_row(conn, MON, SYMBOL)
    assert len(calls) == 2, "one request per attempt"
    assert row["graded"] == 0 and row["end_price"] is None and row["open_price"] is None
    # A graded row names the single source it was measured from.
    conn2 = make_db(tmp_path / "b")
    p2 = Providers(bars=BarsRead(minute_series(SESSION), "webull_bars_1m"))
    _called(conn2, p2).run(et(9, 46))
    assert store.get_row(conn2, MON, SYMBOL)["outcome_source"] == "webull_bars_1m"


def test_a_failing_bars_read_added_a_timeout_to_every_cycle_of_the_drive_window(tmp_path):
    """CC17: the endpoint times out at 09:46. Next attempt not before 09:51."""
    def times_out(_session, _at):
        raise TimeoutError("bars endpoint timed out")

    conn = make_db(tmp_path)
    p = Providers(bars_fn=times_out)
    r = _called(conn, p)
    r.run(et(9, 46))
    assert p.bars_calls == 1
    for minute in (47, 48, 49, 50):
        r.run(et(9, minute))
    assert p.bars_calls == 1, "the drive-window cycles gained a request each"
    row = store.get_row(conn, MON, SYMBOL)
    assert row["next_grade_after"] == store.iso_utc(et(9, 51))
    assert row["grade_attempts"] == 1
    r.run(et(9, 51))
    assert p.bars_calls == 2


def test_an_ungraded_morning_was_graded_the_next_day(tmp_path):
    """CC18: the bot is down from 09:40 to 16:30. The row is expired, and a bars
    provider that has the data is never asked."""
    conn = make_db(tmp_path)
    p = Providers(bars=BarsRead(minute_series(SESSION), SOURCE))
    _called(conn, p)
    fresh = recorder(conn, p)                     # a restart
    fresh.run(et(16, 30))
    row = store.get_row(conn, MON, SYMBOL)
    assert (row["graded"], row["excluded_reason"]) == (1, "expired_unscored")
    assert p.bars_calls == 0 and row["move"] is None

    # A row pending from a previous day is expired, not graded, on the next.
    conn2 = make_db(tmp_path / "b")
    p2 = Providers(bars=BarsRead(minute_series(SESSION), SOURCE))
    _called(conn2, p2)
    tue = dt.date(2026, 9, 29)
    recorder(conn2, p2).run(et(8, 0, day=tue))
    row = store.get_row(conn2, MON, SYMBOL)
    assert row["excluded_reason"] == "expired_unscored" and p2.bars_calls == 0


def test_a_graded_row_was_rewritten_by_a_later_cycle(tmp_path):
    """CC19: a graded row, then a retried cycle brings different bars."""
    conn = make_db(tmp_path)
    p = Providers(bars=BarsRead(minute_series(SESSION, end_close=381.0), SOURCE))
    r = _called(conn, p)
    r.run(et(9, 46))
    before = store.get_row(conn, MON, SYMBOL)
    assert before["graded"] == 1
    p.bars = BarsRead(minute_series(SESSION, end_close=400.0), SOURCE)
    r.run(et(9, 47))
    r.run(et(9, 58))
    assert store.get_row(conn, MON, SYMBOL) == before

    # The store refuses on its own, whoever calls it.
    assert store.write_grade(conn, market_date=MON, symbol=SYMBOL, at=et(9, 59),
                             fields={"move": 0.5, "end_price": 999.0}) is False
    assert store.write_exclusion(conn, market_date=MON, symbol=SYMBOL, at=et(17, 0),
                                 reason="expired_unscored") is False
    assert store.note_grade_attempt(conn, market_date=MON, symbol=SYMBOL,
                                    next_grade_after=et(10, 0), why="x") is False
    assert store.get_row(conn, MON, SYMBOL) == before


def test_a_move_smaller_than_the_toll_was_counted_as_a_right_call():
    """CC20: UP called, move +0.10%, toll 0.24%. `flat`: not right, counted in n."""
    cost = pm.cost_fraction(380.0)
    assert cost == pytest.approx(46.0 / (100 * 0.5 * 380.0))
    assert 0.0023 < cost < 0.0025
    outcome = pm.classify_move(0.0010, cost)
    assert outcome == "flat"
    assert pm.result_for("up", outcome) == "flat"
    assert pm.classify_move(cost, cost) == "up" and pm.classify_move(-cost, cost) == "down"
    assert pm.result_for("up", "up") == "right"
    assert pm.result_for("up", "down") == "wrong"
    assert pm.result_for("down", "down") == "right"


def test_a_no_call_was_counted_as_a_miss(tmp_path):
    """CC21: NO CALL, move -1.2%. `not_scored`: not in n, and not a miss."""
    assert pm.result_for("no_call", "down") == "not_scored"
    assert pm.result_for("missed", "down") == "not_scored"
    assert pm.result_for("up", None) == "not_scored"
    conn = make_db(tmp_path)
    put_row(conn, MON, call="no_call", move=-0.012)
    row = store.get_row(conn, MON, SYMBOL)
    assert row["outcome"] == "down" and row["result"] == "not_scored"
    from tbot.learning.premarket import analyze
    report = analyze(store.rows_for(conn, SYMBOL))
    assert (report.graded_calls, report.right, report.wrong, report.flat) == (0, 0, 0, 0)
    assert report.process.sessions_observed == 1


def test_the_grading_bar_stayed_on_daylight_time_after_the_clocks_changed(tmp_path):
    """CC39: the end bar is 13:44Z on Fri 30 Oct and 14:44Z on Mon 2 Nov; nothing
    is graded before 14:45Z on 2 Nov, and the 08:44 ET pre-market bar is never used."""
    utc = dt.UTC
    fri, mon = dt.date(2026, 10, 30), dt.date(2026, 11, 2)
    s_fri, s_mon = session_for(fri), session_for(mon)
    assert s_fri.open + dt.timedelta(minutes=14) == dt.datetime(
        2026, 10, 30, 13, 44, tzinfo=utc)
    assert s_mon.open + dt.timedelta(minutes=14) == dt.datetime(
        2026, 11, 2, 14, 44, tzinfo=utc)
    assert pm.grade_due_at(s_fri) == dt.datetime(2026, 10, 30, 13, 46, tzinfo=utc)
    assert pm.grade_due_at(s_mon) == dt.datetime(2026, 11, 2, 14, 46, tzinfo=utc)

    good_fri = minute_series(s_fri, end_close=381.0)
    out = pm.measure_outcome(good_fri, s_fri, dt.datetime(2026, 10, 30, 13, 46, tzinfo=utc))
    assert out.graded and out.end_price == 381.0
    # On 2 Nov a series stamped on the OLD clock (13:30Z-13:44Z is 08:30-08:44 ET,
    # pre-market) has no bar at 14:30Z or 14:44Z: it must not grade.
    from tbot.data.bars import Bar, BarSeries
    old_clock = BarSeries(SYMBOL, "1m", [
        Bar(ts=dt.datetime(2026, 11, 2, 13, 30, tzinfo=utc) + dt.timedelta(minutes=m),
            open=380.0, high=380.0, low=380.0, close=999.0 if m == 14 else 380.0,
            volume=1.0) for m in range(45)])
    stale_clock = old_clock
    late = dt.datetime(2026, 11, 2, 15, 0, tzinfo=utc)
    assert pm.measure_outcome(stale_clock, s_mon, late).graded is False
    # Nothing is asked for before 14:46Z on 2 Nov.
    conn = make_db(tmp_path)
    p = Providers(quote_fn=lambda at: gap_quote(gap=0.008, at=at - dt.timedelta(seconds=30),
                                                day=mon),
                  bars=BarsRead(minute_series(s_mon), SOURCE))
    r = recorder(conn, p)
    r.run(dt.datetime(2026, 11, 2, 14, 26, tzinfo=utc))
    r.run(dt.datetime(2026, 11, 2, 14, 45, 30, tzinfo=utc))
    assert p.bars_calls == 0
    r.run(dt.datetime(2026, 11, 2, 14, 46, tzinfo=utc))
    assert p.bars_calls == 1 and store.get_row(conn, mon, SYMBOL)["graded"] == 1
