"""The entry record of a ``long_term`` buy, the pure part (LONG-TERM-ENTRY-RECORD, 24 Nov 2026): the day's
tape, the move the target and the stop need, the call and put IV of one window, and the record's shape.

The record is built from values the cycle already holds and read by nobody who decides. These tests pin the
numbers and the way each one can go wrong: a gap read off the wrong close, a forming bar in the day's high, a
put that needed a rise, a gamma that was invented, a stop with no real root, a difference of two windows, a
NaN in an order payload.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import statistics
import time

import pytest

from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term_entry_record import (
    build_entry_record,
    needed_moves,
    session_context,
    window_iv,
)
from tests.test_risk_rules import quote


def _day_bars(day: dt.date, closes, *, start=dt.time(9, 30), open_px=None) -> list[Bar]:
    """One-minute bars from ``start`` ET: bar i opens at the previous close (the first at ``open_px``) and closes at
    ``closes[i]``; the high and low are the two."""
    t0 = dt.datetime.combine(day, start, tzinfo=ET)
    bars, prev = [], closes[0] if open_px is None else open_px
    for i, close in enumerate(closes):
        bars.append(Bar(ts=t0 + dt.timedelta(minutes=i), open=prev, high=max(prev, close),
                        low=min(prev, close), close=close, volume=1000.0))
        prev = close
    return bars


def _series(*groups: list[Bar]) -> BarSeries:
    return BarSeries("TSLA", "1m", [b for g in groups for b in g])


MON = dt.date(2026, 11, 23)
FRI = dt.date(2026, 11, 20)


# ------------------------------------------------------------------------------------------------------- the tape


def test_the_gap_used_the_wrong_close():
    """The previous close is the close of the newest REGULAR-session bar of an EARLIER Eastern date. A bar after
    16:00 on Friday (an extended-hours print) is not a close, and the series is not cut to today."""
    friday = _day_bars(FRI, [345.0] * 389 + [345.82])                       # 09:30 .. 15:59, close 345.82
    after_hours = [Bar(ts=dt.datetime(2026, 11, 20, 16, 5, tzinfo=ET), open=350.0, high=351.0, low=349.0,
                       close=999.0, volume=1.0)]
    monday = _day_bars(MON, [374.84] * 30, open_px=374.84)
    at = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    out = session_context(_series(friday, after_hours, monday), at=at)
    assert out["prev_close"] == pytest.approx(345.82)
    assert out["prev_close_date"] == "2026-11-20"
    assert out["open_px"] == pytest.approx(374.84)
    assert out["gap"] == pytest.approx(374.84 / 345.82 - 1.0, abs=1e-6)


def test_the_official_open_was_the_first_bar_there_is():
    """The open is the bar stamped exactly at the exchange's open. A tape that begins at 09:32 has no open: the open, the gap
    and the move from the open are unknown (never the first bar there is, which is 09:32's), the rest is still read."""
    friday = _day_bars(FRI, [345.0] * 389 + [345.82])
    late = _day_bars(MON, [376.0, 377.0, 378.0, 379.0, 380.0], start=dt.time(9, 32), open_px=375.5)
    out = session_context(_series(friday, late), at=dt.datetime(2026, 11, 23, 9, 38, tzinfo=ET))
    assert out["open_px"] is None and out["gap"] is None and out["from_open"] is None
    assert out["prev_close"] == pytest.approx(345.82) and out["last_close"] == pytest.approx(380.0)
    assert out["high_so_far"] is not None and out["off_high"] == pytest.approx(0.0)


def test_a_one_session_series_gave_a_gap_of_zero():
    """No earlier session in the series: the previous close and the gap are unknown, never 0."""
    out = session_context(_series(_day_bars(MON, [374.84] * 30)), at=dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET))
    assert out["prev_close"] is None and out["prev_close_date"] is None and out["gap"] is None
    assert out["open_px"] == pytest.approx(374.84)


def test_the_gap_after_a_holiday_read_a_closed_days_bar():
    """Mon 28 Dec 2026: Fri 25 Dec is shut (a bar stamped 10:00 there is not a session bar) and Thu 24 Dec closes at
    13:00 (its 13:00 bar is not either). The previous close is Thursday's 12:59 bar."""
    thursday = _day_bars(dt.date(2026, 12, 24), [400.0] * 209 + [401.5])      # 09:30 .. 12:59
    after_close = [Bar(ts=dt.datetime(2026, 12, 24, 13, 0, tzinfo=ET), open=402.0, high=403.0, low=401.0,
                       close=777.0, volume=1.0)]
    christmas = [Bar(ts=dt.datetime(2026, 12, 25, 10, 0, tzinfo=ET), open=500.0, high=501.0, low=499.0,
                     close=888.0, volume=1.0)]
    monday = _day_bars(dt.date(2026, 12, 28), [410.0] * 30, open_px=410.0)
    out = session_context(_series(thursday, after_close, christmas, monday),
                          at=dt.datetime(2026, 12, 28, 10, 0, tzinfo=ET))
    assert out["prev_close"] == pytest.approx(401.5)
    assert out["prev_close_date"] == "2026-12-24"


def test_the_forming_bar_was_counted_in_the_session_high():
    """Closed bars only: the bar stamped 09:59 is still forming at 10:00:30 and its spike is not the day's high."""
    closes = [400.0 + (i % 3) * 0.2 for i in range(29)]                        # 09:30 .. 09:58
    bars = _day_bars(MON, closes, open_px=400.0)
    spike = Bar(ts=dt.datetime(2026, 11, 23, 9, 59, tzinfo=ET), open=bars[-1].close, high=470.0, low=399.0,
                close=450.0, volume=1.0)
    at = dt.datetime(2026, 11, 23, 9, 59, 30, tzinfo=ET)                        # the 09:59 bar closes at 10:00:00
    out = session_context(_series(bars, [spike]), at=at)
    assert out["high_so_far"] < 401.0, out
    assert out["last_close"] == pytest.approx(bars[-1].close)
    # once it has closed, it counts
    later = session_context(_series(bars, [spike]), at=dt.datetime(2026, 11, 23, 10, 0, 30, tzinfo=ET))
    assert later["high_so_far"] == pytest.approx(470.0)


def test_the_climb_fields_are_the_points_in_time_ones():
    """from_open, off_high, off_low and range_pos, from closed bars at the cycle's clock; off_high is never positive and
    off_low never negative."""
    closes = [400.0, 402.0, 405.0, 404.0, 403.0]                               # 09:30 .. 09:34
    out = session_context(_series(_day_bars(MON, closes, open_px=400.0)),
                          at=dt.datetime(2026, 11, 23, 9, 35, 30, tzinfo=ET))
    assert out["high_so_far"] == pytest.approx(405.0) and out["low_so_far"] == pytest.approx(400.0)
    assert out["from_open"] == pytest.approx(403.0 / 400.0 - 1.0, abs=1e-6)
    assert out["off_high"] == pytest.approx(403.0 / 405.0 - 1.0, abs=1e-6) and out["off_high"] <= 0.0
    assert out["off_low"] == pytest.approx(403.0 / 400.0 - 1.0, abs=1e-6) and out["off_low"] >= 0.0
    assert out["range_pos"] == pytest.approx((403.0 - 400.0) / (405.0 - 400.0), abs=1e-4)
    assert out["last_bar_age_s"] == pytest.approx(90.0)


def test_a_flat_tape_gave_a_range_position():
    """high equals low: the position in the range is unknown, not 0 or 1."""
    flat = [Bar(ts=dt.datetime(2026, 11, 23, 9, 30 + i, tzinfo=ET), open=400.0, high=400.0, low=400.0,
                close=400.0, volume=1.0) for i in range(3)]
    out = session_context(_series(flat), at=dt.datetime(2026, 11, 23, 9, 34, 30, tzinfo=ET))
    assert out["range_pos"] is None and out["from_open"] == 0.0


def test_minutes_since_open_ignored_the_early_close():
    """Fri 27 Nov 2026 closes at 13:00 (the exchange calendar's): at 12:00 there are 60 minutes left, not 240."""
    day = dt.date(2026, 11, 27)
    out = session_context(_series(_day_bars(day, [400.0] * 150)), at=dt.datetime(2026, 11, 27, 12, 0, tzinfo=ET))
    assert out["minutes_since_open"] == pytest.approx(150.0)
    assert out["minutes_to_close"] == pytest.approx(60.0)


def test_the_minutes_were_given_outside_the_session():
    out = session_context(_series(_day_bars(MON, [400.0] * 30)), at=dt.datetime(2026, 11, 23, 17, 0, tzinfo=ET))
    assert out["minutes_since_open"] is None and out["minutes_to_close"] is None


def test_a_naive_clock_was_read_as_a_zone():
    with pytest.raises(ValueError):
        session_context(_series(_day_bars(MON, [400.0] * 30)), at=dt.datetime(2026, 11, 23, 10, 0))


def test_no_series_is_a_why_not_a_zero():
    out = session_context(None, at=dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET))
    assert out["why"] and out["open_px"] is None and out["gap"] is None and out["from_open"] is None


def test_a_closed_day_gave_a_session_context():
    sat = dt.datetime(2026, 11, 21, 10, 0, tzinfo=ET)
    out = session_context(_series(_day_bars(FRI, [400.0] * 30)), at=sat)
    assert out["why"] == "the market is closed today" and out["minutes_since_open"] is None


# --------------------------------------------------------------------------------------------- the needed move

# The four lots of 23 Nov 2026, from the recorded book row of each cycle (spot, bid, ask, delta, gamma) and the
# figures of the day review (R3), to the cent. The fill equals the ask on three of them; the third filled at 8.60
# under the row's 8.70 ask, and the review's figure is on the fill, so its ask here is the fill.
LOTS = [
    # (name, spot, bid, ask, delta, gamma, target, stop)
    ("TSLA261218C00420000", 388.39, 9.50, 9.85, 0.3104, 0.0068, 5.55, -5.56),
    ("TSLA261211C00420000", 389.10, 7.05, 7.25, 0.2750, 0.0075, 4.42, -4.87),
    ("TSLA261211C00415000", 388.92, 8.40, 8.60, 0.3206, 0.0079, 4.41, -5.06),
    ("TSLA261218C00415000", 387.13, 9.35, 9.65, 0.3225, 0.0073, 5.12, -5.38),
]


@pytest.mark.parametrize(("name", "spot", "bid", "ask", "delta", "gamma", "target", "stop"), LOTS)
def test_the_needed_move_did_not_match_the_lots_of_23_nov(name, spot, bid, ask, delta, gamma, target, stop):
    out = needed_moves(spot=spot, bid=bid, ask=ask, delta=delta, gamma=gamma, tp_fraction=0.15, stop_fraction=0.20)
    assert out["needed_target_usd"] == pytest.approx(target, abs=0.01), name
    assert out["needed_stop_usd"] == pytest.approx(stop, abs=0.01), name
    assert out["needed_target_pct"] == pytest.approx(out["needed_target_usd"] / spot, abs=1e-6)
    assert out["method"] == "delta_gamma" and out["stop_method"] == "delta_gamma"
    assert out["spot"] == spot and out["bid"] == bid and out["ask"] == ask       # the inputs are echoed


def test_a_put_needed_a_rise_to_reach_its_target():
    """A put gains when the stock FALLS: its target needs a negative move and its stop a positive one. Mirror image of
    a call of the same size."""
    call = needed_moves(spot=400.0, bid=4.0, ask=4.1, delta=0.35, gamma=0.01, tp_fraction=0.15, stop_fraction=0.20)
    put = needed_moves(spot=400.0, bid=4.0, ask=4.1, delta=-0.35, gamma=0.01, tp_fraction=0.15, stop_fraction=0.20)
    assert call["needed_target_usd"] > 0 > call["needed_stop_usd"]
    assert put["needed_target_usd"] < 0 < put["needed_stop_usd"]
    assert put["needed_target_usd"] == pytest.approx(-call["needed_target_usd"])
    assert put["needed_stop_usd"] == pytest.approx(-call["needed_stop_usd"])


def test_the_needed_move_invented_a_gamma():
    """Gamma None, 0, negative or NaN is the plain linear move and says so; delta None, 0 or NaN gives no number at all."""
    base = dict(spot=400.0, bid=4.0, ask=4.1, tp_fraction=0.15, stop_fraction=0.20)
    linear_target = (4.1 * 1.15 - 4.0) / 0.35
    for gamma in (None, 0.0, -0.01, float("nan")):
        out = needed_moves(delta=0.35, gamma=gamma, **base)
        assert out["method"] == "delta_only" and out["stop_method"] == "delta_only", gamma
        assert out["needed_target_usd"] == pytest.approx(linear_target, abs=1e-3), gamma
    gamma_not_published = needed_moves(delta=0.35, gamma=0.02, gamma_known=False, **base)
    assert gamma_not_published["method"] == "delta_only" and gamma_not_published["gamma"] is None
    for delta in (None, 0.0, float("nan"), float("inf")):
        out = needed_moves(delta=delta, gamma=0.01, **base)
        assert out["needed_target_usd"] is None and out["needed_stop_usd"] is None and out["method"] is None, delta
    assert needed_moves(delta=0.35, gamma=0.01, delta_known=False, **base)["needed_target_usd"] is None


def test_the_stop_had_no_real_root_and_raised():
    """With gamma above zero the model price has a floor: a stop below it has no real root. It falls back to the linear
    move, says so, and raises nothing."""
    out = needed_moves(spot=400.0, bid=1.0, ask=1.05, delta=0.05, gamma=2.0, tp_fraction=0.15, stop_fraction=0.80)
    # price floor 1.0 - 0.05**2 / (4 * 1.0) = 0.99937 > the stop price 0.21: no root
    assert out["stop_method"] == "delta_only"
    assert out["needed_stop_usd"] == pytest.approx((1.05 * 0.2 - 1.0) / 0.05, abs=1e-3)
    assert out["method"] == "delta_gamma"                       # the target still had a root: the two are told apart


def test_a_stop_already_past_at_the_bid_needed_a_move():
    """A stop price at or above the bid (a spread wider than the stop) is already past: zero move, said so."""
    out = needed_moves(spot=400.0, bid=3.0, ask=4.0, delta=0.35, gamma=0.01, tp_fraction=0.15, stop_fraction=0.20)
    assert out["needed_stop_usd"] == 0.0 and out["stop_method"] == "already_past"
    assert out["needed_target_usd"] > 0


def test_the_needed_move_dropped_a_dial_it_was_not_given():
    """No take-profit or stop fraction: that half is None, the other still computed."""
    out = needed_moves(spot=400.0, bid=4.0, ask=4.1, delta=0.35, gamma=0.01, tp_fraction=None, stop_fraction=0.20)
    assert out["needed_target_usd"] is None and out["needed_stop_usd"] is not None
    out = needed_moves(spot=400.0, bid=4.0, ask=4.1, delta=0.35, gamma=0.01, tp_fraction=0.15, stop_fraction=1.5)
    assert out["needed_stop_usd"] is None and out["needed_target_usd"] is not None


def test_a_zero_spot_gave_a_share_of_infinity():
    out = needed_moves(spot=0.0, bid=4.0, ask=4.1, delta=0.35, gamma=0.01, tp_fraction=0.15, stop_fraction=0.20)
    assert out["needed_target_usd"] is not None and out["needed_target_pct"] is None


def test_an_iv_the_vendor_did_not_publish_was_echoed_as_a_number():
    out = needed_moves(spot=400.0, bid=4.0, ask=4.1, delta=0.35, gamma=0.01, iv=0.0, iv_known=False,
                       tp_fraction=0.15, stop_fraction=0.20)
    assert out["iv"] is None and out["iv_known"] is False


# --------------------------------------------------------------------------------------------------- window IV

ASOF = dt.date(2026, 11, 23)
EXPIRY = ASOF + dt.timedelta(days=25)


def _wq(right: str, iv: float, *, delta: float | None = None, days: int = 25, **kw):
    delta = (0.30 if right == "C" else -0.30) if delta is None else delta
    return quote(occ_symbol=f"TSLA2612{days:02d}{right}00400000", expiry=ASOF + dt.timedelta(days=days),
                 right=right, strike=400.0, iv=iv, delta=delta, **kw)


def test_put_minus_call_was_the_difference_of_two_different_windows():
    """Calls and puts are read on the SAME window; a quote outside it (dte 35, |delta| 0.60, a one-sided book) moves nothing."""
    calls = [_wq("C", iv) for iv in (0.50, 0.52, 0.54)]
    puts = [_wq("P", iv) for iv in (0.58, 0.60, 0.62)]
    outside = [_wq("C", 0.90, days=35), _wq("P", 0.90, days=35), _wq("C", 0.90, delta=0.60),
               _wq("P", 0.90, delta=-0.10), quote(right="P", iv=0.90, bid=0.0, ask=1.0, delta=-0.3,
                                                  expiry=EXPIRY, occ_symbol="TSLA261218P00400001")]
    out = window_iv(calls + puts + outside, asof=ASOF)
    assert out["window_call_iv"] == pytest.approx(0.52) and out["window_put_iv"] == pytest.approx(0.60)
    assert out["put_minus_call_pts"] == pytest.approx(8.0, abs=1e-3)
    assert out["window_n_call"] == 3 and out["window_n_put"] == 3


def test_a_side_with_two_quotes_gave_a_difference():
    out = window_iv([_wq("C", 0.5), _wq("C", 0.52), *[_wq("P", 0.6)] * 3], asof=ASOF)
    assert out["window_call_iv"] is None and out["put_minus_call_pts"] is None
    assert out["window_put_iv"] == pytest.approx(0.6) and out["window_n_call"] == 2


def test_an_iv_nobody_solved_entered_the_window():
    calls = [_wq("C", 0.0), _wq("C", 0.5), _wq("C", 0.5), _wq("C", 0.5, iv_known=False), _wq("C", 0.5)]
    out = window_iv(calls + [_wq("P", 0.6)] * 3, asof=ASOF)
    assert out["window_n_call"] == 3 and out["window_call_iv"] == pytest.approx(0.5)


# ------------------------------------------------------------------------------------------------------ the record


def _snapshot(quotes, spot=388.0):
    at = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=spot, quotes=list(quotes))


class _Profile:
    take_profit_fraction = 0.15
    stop_fraction = 0.20


def _record(**kw):
    at = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    pick = quote(occ_symbol="TSLA261218C00420000", expiry=dt.date(2026, 12, 18), strike=420.0, right="C",
                 bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068, iv=0.55, theta=-0.21, vega=0.4)
    base = dict(at=at, series=_series(_day_bars(FRI, [345.0] * 389 + [345.82]),
                                      _day_bars(MON, [374.84] * 30, open_px=374.84)),
                snapshot=_snapshot([pick]), quote=pick, profile=_Profile(), asof=ASOF)
    base.update(kw)
    return build_entry_record(**base)


def test_the_record_holds_every_group_it_promises():
    out = _record(atm_iv=0.5321, iv_rank={"atm_iv_rank": 0.88, "atm_iv_prior_n": 26}, readings={"drive": {"why": "x"}})
    assert out["v"] == 1 and out["basis"] == "chain_row" and out["at"] == "2026-11-23T10:00:00-05:00"
    # "reach" is the fifth group (REACHABLE-RANGE, option B, 26 Nov 2026): additive, the version stays 1
    assert set(out) == {"v", "at", "basis", "tape", "needed", "iv", "readings", "reach"}
    assert out["tape"]["gap"] == pytest.approx(374.84 / 345.82 - 1.0, abs=1e-6)
    assert out["needed"]["method"] == "delta_gamma" and out["needed"]["iv"] == pytest.approx(0.55)
    assert out["iv"]["atm_iv"] == pytest.approx(0.5321) and out["iv"]["atm_iv_rank"] == 0.88
    assert out["iv"]["atm_iv_prior_n"] == 26 and out["iv"]["source"] == "webull_chain"
    assert out["readings"] == {"drive": {"why": "x"}}


def test_a_nan_reached_the_order_payload():
    """Every number is finite or None, whatever the book carried: the record loads with ``allow_nan=False``."""
    nan, inf = float("nan"), float("inf")
    bad = quote(occ_symbol="TSLA261218C00420000", expiry=dt.date(2026, 12, 18), strike=420.0, right="C",
                bid=9.5, ask=9.85, delta=nan, gamma=inf, iv=nan, theta=nan, vega=inf)
    out = _record(quote=bad, snapshot=_snapshot([bad], spot=nan), atm_iv=nan,
                  iv_rank={"atm_iv_rank": nan, "atm_iv_prior_n": 3}, readings={"drive": {"adx": nan}})
    text = json.dumps(out, allow_nan=False)                       # raises ValueError on a NaN or an infinity
    back = json.loads(text)
    assert back["needed"]["needed_target_usd"] is None and back["iv"]["atm_iv"] is None
    assert back["iv"]["atm_iv_rank"] is None and back["readings"]["drive"]["adx"] is None


def test_a_fault_in_one_group_cost_the_other_groups(monkeypatch):
    import tbot.paper_trading.compute.long_term_entry_record as rec

    def boom(*_a, **_k):
        raise RuntimeError("tape fault")

    monkeypatch.setattr(rec, "session_context", boom)
    out = _record()
    assert out["tape"] == {"fault": "RuntimeError: tape fault"}
    assert out["needed"]["method"] == "delta_gamma" and "fault" not in out["iv"]
    for name in ("needed_moves", "window_iv"):
        monkeypatch.undo()
        monkeypatch.setattr(rec, name, boom)
        out = _record()
        assert any(isinstance(g, dict) and g.get("fault") for g in out.values()), name


def test_the_entry_record_slowed_the_proposer():
    """The whole record on a live-sized book (1,400 quotes, 390 bars of one session and the earlier one) takes a few
    milliseconds: the design says about 1 ms, the bound here is generous for a loaded host."""
    quotes = [quote(occ_symbol=f"TSLA2612{n % 28 + 1:02d}{'C' if n % 2 else 'P'}{n:08d}", right="C" if n % 2 else "P",
                    strike=300.0 + n % 150, iv=0.4 + (n % 17) / 100.0, delta=0.05 + (n % 60) / 100.0,
                    expiry=ASOF + dt.timedelta(days=n % 45 + 1)) for n in range(1400)]
    series = _series(_day_bars(FRI, [345.0] * 389 + [345.82]), _day_bars(MON, [374.84] * 120, open_px=374.84))
    pick = quotes[0]
    snap = _snapshot(quotes)
    times = []
    for _ in range(7):
        start = time.process_time()                  # CPU time of this process: a loaded host does not make the record slow
        build_entry_record(at=dt.datetime(2026, 11, 23, 11, 30, tzinfo=ET), series=series, snapshot=snap, quote=pick,
                           profile=_Profile(), asof=ASOF, atm_iv=0.5, iv_rank={"atm_iv_rank": 0.5}, readings={})
        times.append(time.process_time() - start)
    assert statistics.median(times) < 0.020, times


def test_the_numbers_are_finite_for_a_real_looking_book():
    out = _record()

    def walk(value):
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, float):
            assert math.isfinite(value)

    walk(out)


def test_an_unknown_vega_theta_or_atm_iv_was_written_as_a_confident_zero():
    """A greek nobody computed, and an ATM IV the caller did not have, read back as ``None``.

    The first build handed ``quote.vega`` and ``quote.theta`` on with no flag, so an unsolved vega (0.0 with
    ``vega_known`` False) and an unpublished theta (``theta_known`` False) were written into the order payload as
    0.0: a confident zero (`tests/test_an_unknown_greek_is_not_a_confident_zero.py`). ``_num(None)`` must stay
    ``None`` too: a mutant that turns it into 0.0 passed every other test of this file (verifier, 24 Nov 2026).
    """
    pick = quote(occ_symbol="TSLA261218C00420000", expiry=dt.date(2026, 12, 18), strike=420.0, right="C",
                 bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068, iv=0.55, theta=0.0, vega=0.0,
                 vega_known=False, theta_known=False)
    out = _record(quote=pick, snapshot=_snapshot([pick]), atm_iv=None)
    assert out["needed"]["vega"] is None and out["needed"]["theta"] is None
    assert out["iv"]["atm_iv"] is None
    known = quote(occ_symbol="TSLA261218C00420000", expiry=dt.date(2026, 12, 18), strike=420.0, right="C",
                  bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068, iv=0.55, theta=-0.21, vega=0.4,
                  vega_known=True, theta_known=True)
    solved = _record(quote=known, snapshot=_snapshot([known]), atm_iv=0.5)
    assert solved["needed"]["vega"] == pytest.approx(0.4) and solved["needed"]["theta"] == pytest.approx(-0.21)
    assert solved["iv"]["atm_iv"] == pytest.approx(0.5)
    unflagged = quote(occ_symbol="TSLA261218C00420000", expiry=dt.date(2026, 12, 18), strike=420.0, right="C",
                      bid=9.5, ask=9.85, delta=0.3104, gamma=0.0068, iv=0.55, theta=-0.21, vega=0.4)
    assert _record(quote=unflagged, snapshot=_snapshot([unflagged]))["needed"]["theta"] == pytest.approx(-0.21)
