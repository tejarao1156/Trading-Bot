"""The exit value record (LEARNING-LOOP T3.1): per lot, per observation, bounded, in its own table.

Synthetic lots and quotes; no replay. Every test is named after the mistake it guards: a record that
holds a zero where nothing was measured, that grows without a bound, that stops at the sale instead
of the close, or that would not end, would each mislead the learner that reads it later.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.rules.research import exit_record as er
from tbot.shadow_learning.rules.research import loop_db
from tbot.shadow_learning.rules.research.replay import Lot
from tests._rule_replay_support import book_quote

D1 = dt.date(2026, 11, 13)
D2 = dt.date(2026, 11, 16)
KEY = "rule_a.v1.abc123abc123"
EXPIRY = dt.date(2026, 12, 18)


def at(day: dt.date, minute: int) -> dt.datetime:
    return session_for(day).open + dt.timedelta(minutes=minute)


def lot(day=D1, **over) -> Lot:
    base = dict(rule_key=KEY, lot_no=1, occ="TSLA261218C00395000", right="C", strike=395.0,
                expiry=EXPIRY, opened_at=at(day, 10), opened_session=day, entry_ask=9.8,
                entry_mid=9.75, entry_spread=0.1, buy_fees=0.65, entry_spot=380.0)
    base.update(over)
    return Lot(**base)


def quote(day, minute, *, bid=9.9, ask=10.0, **over):
    return book_quote(at=at(day, minute), expiry=EXPIRY, right="C", strike=395.0, bid=bid, ask=ask,
                      **over)


def recorder(day=D1, **kw):
    kw.setdefault("key_map", {KEY: ("rule_a", 1)})
    kw.setdefault("hold_minutes", {KEY: 64800})
    return er.ExitRecorder(session=day, tier="webull_chain", **kw)


FEATURES = {"rsi5": 61.5, "macd_hist5": 0.21, "macd_hist_slope5": 0.03, "adx5": 24.0}


def point(rec, lt, minute, *, bid, sold=False, day=D1, features=FEATURES, **over):
    row = quote(day, minute, bid=bid, ask=bid + 0.1, **over)
    rec.lot_point(rule_key=KEY, lot=lt, row=row, features=features, now=at(day, minute), sold=sold)
    return row


def test_a_point_lacked_a_reading_the_exit_could_have_read():
    rec, lt = recorder(), lot()
    point(rec, lt, 15, bid=10.4)
    (row,), _watch = rec.finish(session_for(D1).close)
    p = json.loads(row["points_json"])[0]
    for name in ("bid", "peak_bid", "gain", "giveback", "rsi5", "macd_hist5", "macd_hist_change5",
                 "adx5", "stock_move_pct", "iv", "delta", "decay_per_hour", "dte",
                 "minutes_held"):
        assert name in p, name
    assert p["gain"] == pytest.approx((10.4 - 9.8) * 100.0)
    assert p["giveback"] == 0.0 and p["peak_bid"] == 10.4
    assert p["minutes_held"] == pytest.approx(5.0)
    assert p["dte"] == (EXPIRY - D1).days
    assert p["decay_per_hour"] == pytest.approx(0.05 * 100.0 / 6.5)
    assert p["stock_move_pct"] == pytest.approx(0.0)       # the quote's spot equals the entry spot


def test_the_giveback_was_measured_from_the_last_bid_and_not_the_peak():
    rec, lt = recorder(), lot()
    for minute, bid in ((11, 10.0), (12, 11.0), (13, 10.5)):
        point(rec, lt, minute, bid=bid)
    (row,), _w = rec.finish(session_for(D1).close)
    third = json.loads(row["points_json"])[2]
    assert third["peak_bid"] == 11.0 and third["giveback"] == pytest.approx(50.0)
    assert lt.peak_bid == 11.0                      # kept on the lot, so it survives the night


def test_an_unknown_reading_was_recorded_as_a_zero():
    rec, lt = recorder(), lot(entry_spot=None)
    point(rec, lt, 15, bid=10.0, theta=None, iv=None, iv_known=False, delta=None,
          features={"rsi5": None, "macd_hist5": None, "macd_hist_slope5": None, "adx5": None})
    (row,), _w = rec.finish(session_for(D1).close)
    p = json.loads(row["points_json"])[0]
    for name in ("rsi5", "macd_hist5", "macd_hist_change5", "adx5", "iv", "delta",
                 "decay_per_hour", "stock_move_pct"):
        assert p[name] is None, name


def test_the_unknown_implied_volatility_flag_was_ignored():
    rec, lt = recorder(), lot()
    point(rec, lt, 15, bid=10.0, iv=0.0, iv_known=False)    # the recorder's absent-data zero
    (row,), _w = rec.finish(session_for(D1).close)
    assert json.loads(row["points_json"])[0]["iv"] is None


def test_the_best_and_the_worst_point_were_not_kept():
    rec, lt = recorder(), lot()
    for minute, bid in ((11, 10.0), (12, 12.0), (13, 8.0), (14, 9.0)):
        point(rec, lt, minute, bid=bid)
    (row,), _w = rec.finish(session_for(D1).close)
    assert json.loads(row["best_json"])["bid"] == 12.0
    assert json.loads(row["worst_json"])["bid"] == 8.0


def test_the_record_grew_without_a_bound_and_lost_its_best_point():
    rec, lt = recorder(max_points=20), lot()
    bids = [10.0 + 0.001 * i for i in range(300)]
    bids[137] = 20.0                                         # the best point, mid-session
    bids[211] = 1.0                                          # the worst
    for i, bid in enumerate(bids):
        point(rec, lt, 11 + (i % 370), bid=bid)
    (row,), _w = rec.finish(session_for(D1).close)
    kept = json.loads(row["points_json"])
    assert row["n_points"] == len(kept) <= 20 and row["n_seen"] == 300 and row["truncated"] == 1
    assert kept[0]["bid"] == bids[0] and kept[-1]["bid"] == bids[-1]
    assert {20.0, 1.0} <= {p["bid"] for p in kept}


def test_a_short_record_was_marked_as_cut():
    rec, lt = recorder(), lot()
    for minute in range(11, 16):
        point(rec, lt, minute, bid=10.0)
    (row,), _w = rec.finish(session_for(D1).close)
    assert row["n_points"] == row["n_seen"] == 5 and row["truncated"] == 0


def test_a_lot_the_recorder_was_never_told_of_got_a_record():
    rec = recorder()
    rec.lot_point(rule_key="someone.v1.else", lot=lot(), row=quote(D1, 15), features=FEATURES,
                  now=at(D1, 15), sold=False)
    assert rec.finish(session_for(D1).close) == ([], [])


# ------------------------------------------------------------------ after the sale
def test_the_record_stopped_at_the_sale_and_did_not_go_on_to_the_close():
    rec, lt = recorder(), lot()
    point(rec, lt, 15, bid=11.5, sold=True)
    for minute in (18, 21, 24):
        rec.after_observation(at(D1, minute), {lt.occ: quote(D1, minute, bid=11.0, ask=11.1)})
    values, watches = rec.finish(session_for(D1).close)
    phases = {v["phase"]: v for v in values}
    assert set(phases) == {"held", "after_sale"}
    after = json.loads(phases["after_sale"]["points_json"])
    assert [round(p["vs_sale"], 2) for p in after] == [-50.0] * 3
    assert after[0]["gain_if_held"] == pytest.approx((11.0 - 9.8) * 100.0)
    assert watches[0]["active"] == 1 and watches[0]["ended_on"] is None


def test_the_record_followed_a_sale_that_had_not_happened_yet():
    rec, lt = recorder(), lot()
    rec.after_observation(at(D1, 15), {lt.occ: quote(D1, 15)})
    point(rec, lt, 16, bid=11.5, sold=True)
    rec.after_observation(at(D1, 16), {lt.occ: quote(D1, 16)})           # the sale's own instant
    values, _w = rec.finish(session_for(D1).close)
    assert [v["phase"] for v in values] == ["held"]


def test_a_sold_lot_was_not_followed_on_the_next_night():
    first, lt = recorder(), lot()
    point(first, lt, 15, bid=11.5, sold=True)
    _values, rows = first.finish(session_for(D1).close)
    watch = er.watch_from_row(rows[0])
    second = recorder(D2, watches=[watch])
    second.after_observation(at(D2, 30), {lt.occ: quote(D2, 30, bid=12.5, ask=12.6)})
    values, rows2 = second.finish(session_for(D2).close)
    assert [(v["phase"], v["session_date"]) for v in values] == [("after_sale", D2.isoformat())]
    assert rows2[0]["active"] == 1
    assert json.loads(values[0]["points_json"])[0]["minutes_since_sale"] > 24 * 60


def test_the_record_followed_a_contract_the_book_no_longer_carried():
    first, lt = recorder(), lot()
    point(first, lt, 15, bid=11.5, sold=True)
    watch = er.watch_from_row(first.finish(session_for(D1).close)[1][0])
    second = recorder(D2, watches=[watch])
    second.after_observation(at(D2, 30), {})                 # the contract is not in the book
    _values, rows = second.finish(session_for(D2).close)
    assert rows[0]["active"] == 0 and rows[0]["ended_on"] == D2.isoformat()


def test_the_record_followed_a_lot_past_its_hold_limit():
    first, lt = recorder(hold_minutes={KEY: 60}), lot()
    point(first, lt, 15, bid=11.5, sold=True)
    _values, rows = first.finish(session_for(D1).close)
    assert rows[0]["active"] == 0 and rows[0]["ended_on"] == D1.isoformat()    # 60 min < the close


def test_the_after_sale_record_stopped_at_the_hold_limit_and_not_at_the_close():
    # a one-hour hold limit, a sale 15 minutes in: the record still runs to the session's close
    rec, lt = recorder(hold_minutes={KEY: 60}), lot()
    point(rec, lt, 15, bid=11.5, sold=True)
    for minute in (30, 90, 200, 389):                        # 90, 200, 389 are past the hold limit
        rec.after_observation(at(D1, minute), {lt.occ: quote(D1, minute, bid=11.0, ask=11.1)})
    values, rows = rec.finish(session_for(D1).close)
    after = next(v for v in values if v["phase"] == "after_sale")
    assert after["n_points"] == 4
    assert rows[0]["until_at"] >= dt.datetime.combine(D1, dt.time(21, 0),
                                                      tzinfo=dt.UTC).isoformat()   # 16:00 ET


def test_the_record_followed_a_lot_past_its_expiry():
    first, lt = recorder(), lot(expiry=D2)
    point(first, lt, 15, bid=11.5, sold=True)
    watch = er.watch_from_row(first.finish(session_for(D1).close)[1][0])
    second = recorder(D2, watches=[watch])
    second.after_observation(at(D2, 30), {lt.occ: quote(D2, 30)})
    _values, rows = second.finish(session_for(D2).close)
    assert rows[0]["active"] == 0


def test_more_watches_than_the_bound_were_kept():
    rec = recorder()
    for no in range(er.MAX_WATCHES + 3):
        lt = lot(lot_no=no + 1)
        point(rec, lt, 15, bid=11.5, sold=True)
    _v, rows = rec.finish(session_for(D1).close)
    assert len(rows) == er.MAX_WATCHES and len(rec.unwatched) == 3


def test_a_rerun_found_the_watch_its_first_run_had_made():
    # the loader for a re-run takes watches that existed BEFORE the session; the nightly filters by
    # sold_at and ended_on, and the recorder makes the same watch again from the lot's sale
    rec, lt = recorder(), lot()
    point(rec, lt, 15, bid=11.5, sold=True)
    one = rec.finish(session_for(D1).close)
    rec2, lt2 = recorder(), lot()
    point(rec2, lt2, 15, bid=11.5, sold=True)
    assert rec2.finish(session_for(D1).close) == one


# ------------------------------------------------------------------------ its table
def test_the_exit_value_rows_did_not_fit_their_table(tmp_path):
    conn = loop_db.open_db(tmp_path)
    rec, lt = recorder(), lot()
    point(rec, lt, 15, bid=11.5, sold=True)
    rec.after_observation(at(D1, 18), {lt.occ: quote(D1, 18)})
    values, watches = rec.finish(session_for(D1).close)
    assert loop_db.insert_rows(conn, "exit_value", values) == 2
    assert loop_db.insert_rows(conn, "exit_watch", watches) == 1
    assert conn.execute("SELECT phase, n_points FROM exit_value ORDER BY phase").fetchall() == [
        ("after_sale", 1), ("held", 1)]
    # an instant in a watch row sorts and round-trips in UTC
    back = conn.execute("SELECT sold_at FROM exit_watch").fetchone()[0]
    assert dt.datetime.fromisoformat(back) == at(D1, 15) and back.endswith("+00:00")
    assert at(D1, 15).astimezone(ET).tzinfo is not None
