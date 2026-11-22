"""DR-LEARN Phase 1 (22 Nov 2026): the fixed list of splits S1 to S11 and the test of one split, one mistake at a time.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:02:51 "what do you suggest on 6 it have to best and
optimized to decrease wrong trades yyou look at previous trades and chanegs adn do based on it. main goal it to make it better";
14:04:48 "yes, if no trades it have to look why no trades and try enhcing how and better we can do"; 14:27:47 "advice on all" (the
brief's eight questions answered with the advice; the second: a split acts only with 5 or more independent windows a side over
3 or more sessions, a one-sided t of 2.0, and the sign holds with any one session removed).

Every text a test needs from other code comes from that code: the MACD/RSI rows are made by the real rule (`macd_rsi.evaluate_bars`).
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import replace

import pytest

from tbot.research import eod_review as er
from tbot.research import practice_splits as ps
from tbot.shadow_learning.compute import macd_rsi as m
from tests.macd_rsi_support import (
    SIGNAL_DAY,
    now_after_close,
    one_minute,
    served_at,
    signal_tape,
    tape_through,
)

D = [dt.date(2026, 11, 9) + dt.timedelta(days=i) for i in range(0, 14) if (dt.date(2026, 11, 9) + dt.timedelta(days=i)).weekday() < 5]
DAYS = tuple(D[:10])


def _at(day: dt.date, hh: int = 10, mm: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hh, mm), tzinfo=er.ET)


def obs(day_index: int, value: float, reading: float = 0.0, *, minute: int = 0, side: str = "") -> ps.Obs:
    day = DAYS[day_index]
    return ps.Obs(day, _at(day, 10 + minute // 60, minute % 60), reading, value, side)


def zone_and_rest(zone_vals, rest_vals, *, zone_days=(0, 1, 2, 3, 4, 5), rest_days=(0, 1, 2, 3, 4, 5, 6, 7, 8, 9)):
    zone = [obs(zone_days[i % len(zone_days)], v, 1.0, minute=i * 2) for i, v in enumerate(zone_vals)]
    rest = [obs(rest_days[i % len(rest_days)], v, 2.0, minute=60 + i * 2) for i, v in enumerate(rest_vals)]
    return zone, rest


# ---------------------------------------------------------------------------------------------------- the list is fixed
FIXED_LIST = [
    ("S1", "opening_drive", "opening_drive_move_threshold", None),
    ("S2", "macd_rsi", "macd_rsi_rsi_low", "macd_rsi_rsi_low"),
    ("S3", "macd_rsi", "macd_rsi_rsi_high", "macd_rsi_rsi_high"),
    ("S4", "macd_rsi", "macd_rsi_adx_flat", "macd_rsi_adx_flat"),
    ("S5", "macd_rsi", "macd_rsi_last_signal_min", None),
    ("S6", "macd_rsi", "macd_rsi_cooloff_min", None),
    ("S7", "signal_desk", "signal_desk_mean_reversion_rsi_low", "signal_desk_mean_reversion_rsi_low"),
    ("S8", "signal_desk", "signal_desk_mean_reversion_rsi_high", "signal_desk_mean_reversion_rsi_high"),
    ("S9", "signal_desk", "signal_desk_macd_cross_floor", None),
]


def test_a_step_was_chosen_from_a_split_not_on_the_list():
    """The list is one table. A split added, removed or re-ordered without a dated entry fails here. (The money brief's rule: a
    list written before the data is read, so the review cannot go looking for a split that passes.)"""
    got = [(s.sid, s.strategy, s.tighter_key, s.looser_key) for s in ps.SPLITS if not s.proposal_only]
    assert got == FIXED_LIST
    assert [s.sid for s in ps.SPLITS if s.proposal_only] == ["S10", "S11"]
    assert tuple(f"S{i}" for i in range(1, 12)) == ps.SPLIT_IDS


def test_the_review_tightened_a_dial_that_guards_paper():
    """Every key a shadow split can move is on the shadow allow-list and is on no deny list. The only exceptions are the two the
    review's own table names (a prod floor and the way to switch a failed strategy off): neither is a split key."""
    for spec in ps.SPLITS:
        if spec.proposal_only:
            assert spec.tighter_key is None or spec.tighter_key.startswith("long_term_")
            continue
        for key in (spec.tighter_key, spec.looser_key):
            if key is None:
                continue
            assert key in er.shadow_allow_list(), key
            assert key in er.LOOSER_SIGN, key
            assert not er.is_denied(key) or key in er.PINNED_KEYS_THE_REVIEW_MAY_TUNE, key
            assert key not in {"learning_act_threshold", "chart_cap", "target_friction_multiple"}
            assert not key.endswith(("_mode", "_enabled")), key


def test_the_constants_are_the_ones_he_advised():
    assert (ps.MIN_SIDE_WINDOWS, ps.MIN_SIDE_SESSIONS, ps.T_STAR, ps.ZONE_STEPS, ps.UNDERLYING_COST_BP) == (5, 3, 2.0, 3, 18.0)


# ---------------------------------------------------------------------------------------------------- the test of one split
LOSERS = [-40.0, -30.0, -50.0, -35.0, -45.0, -38.0]
WINNERS = [10.0, 15.0, 5.0, 12.0, 8.0, 11.0, 14.0, 6.0, 9.0, 13.0]


def test_a_split_acted_on_one_trade():
    zone, rest = zone_and_rest([-200.0], WINNERS)
    out = ps.tighten_test(zone, rest, DAYS)
    assert not out.passed and "zone" in out.failed and "needs 5" in out.failed, out.failed


def test_a_split_acted_on_four_windows():
    zone, rest = zone_and_rest(LOSERS[:4], WINNERS)
    assert not ps.tighten_test(zone, rest, DAYS).passed


def test_a_split_acted_on_one_session():
    """Six losing windows, all on one session: a bad hour, not a pattern."""
    zone, rest = zone_and_rest(LOSERS, WINNERS, zone_days=(3,))
    out = ps.tighten_test(zone, rest, DAYS)
    assert not out.passed and "on 1 session(s): needs 5 on 3" in out.failed, out.failed


def test_a_split_acted_on_noise():
    """The gap is real in the sample but not 2.0 standard errors wide."""
    zone, rest = zone_and_rest([-5.0, 12.0, -30.0, 20.0, -25.0, 15.0], [10.0, -40.0, 30.0, -20.0, 25.0, -35.0, 20.0, 5.0])
    out = ps.tighten_test(zone, rest, DAYS)
    assert not out.passed
    assert out.t is not None and 0.0 < out.t < ps.T_STAR, "the rest is a little above the zone, by far less than 2.0 standard errors"


def test_a_clear_cluster_of_losers_passed():
    zone, rest = zone_and_rest(LOSERS, WINNERS)
    out = ps.tighten_test(zone, rest, DAYS)
    assert out.passed, out.failed
    assert out.t is not None and out.t >= ps.T_STAR
    assert out.zone.n == 6 and out.zone.sessions == 6 and out.zone.mean < 0 < out.other.mean


def test_a_zone_that_was_not_losing_passed_because_the_rest_won_more():
    """Tighten needs the zone to LOSE (mean under zero), not only to win less than the rest."""
    zone, rest = zone_and_rest([2.0, 3.0, 1.0, 2.5, 1.5, 2.0], [40.0, 45.0, 50.0, 42.0, 48.0, 44.0, 41.0])
    out = ps.tighten_test(zone, rest, DAYS)
    assert not out.passed and "under zero" in out.failed, out.failed


def test_a_loss_that_hung_on_one_session_was_acted_on():
    """One session holds a big loss in the zone; every other zone window is about flat. The t is large and every count is met, but with that
    session removed the zone no longer loses: the leave-one-session-out refuses it."""
    zone_vals = [-300.0, -2.0, 1.0, 1.0, -1.0, 2.0, 1.0]
    zone = [obs(i, v, 1.0, minute=2 * i) for i, v in enumerate(zone_vals)]
    rest = [obs(i % 10, 200.0 + i, 2.0, minute=60 + i) for i in range(10)]
    out = ps.tighten_test(zone, rest, DAYS)
    assert out.t is not None and out.t >= ps.T_STAR, "the t alone would have passed it"
    assert not out.passed and "leave-one-session-out" in out.failed and str(DAYS[0]) in out.failed, out.failed


def test_the_halves_of_the_look_back_disagreed_and_it_acted():
    """The older five sessions say the zone loses; the newer five say it wins. The t over all ten is above 2.0, so only the halves refuse it."""
    zone = [obs(i, v, 1.0) for i, v in zip(range(8), (-200.0, -180.0, -220.0, -190.0, 20.0, 25.0, 30.0, 22.0), strict=True)]
    rest = [obs(i % 10, 5.0, 2.0, minute=60 + i) for i in range(20)]
    out = ps.tighten_test(zone, rest, DAYS)
    assert out.t is not None and out.t >= ps.T_STAR, "the t alone would have passed it"
    assert not out.passed and "newer half" in out.failed, out.failed


def test_a_welch_t_with_no_spread_was_not_a_number():
    assert ps.welch_t([10.0] * 5, [-10.0] * 5) == math.inf
    assert ps.welch_t([5.0] * 5, [5.0] * 5) == 0.0
    assert ps.welch_t([-10.0] * 5, [10.0] * 5) == -math.inf


def test_an_unknown_value_was_counted_as_zero():
    """A window with no graded value (NaN or None) is left out and counted, never read as a $0 trade."""
    zone, rest = zone_and_rest(LOSERS, WINNERS)
    poisoned = [*zone, replace(zone[0], value=float("nan"))]
    out = ps.tighten_test(poisoned, rest, DAYS)
    assert out.zone.n == 6 and out.left_out == 1


# ---------------------------------------------------------------------------------------------------- loosen
def test_a_near_miss_stream_that_lost_was_widened_to():
    near = [obs(i % 6, v, 1.0, minute=i) for i, v in enumerate([-5.0, -10.0, 3.0, -20.0, -8.0, -2.0])]
    out = ps.loosen_test(near, [], DAYS, hurdle=0.0)
    assert not out.passed and "hurdle" in out.failed, out.failed


def test_a_near_miss_stream_that_won_passed_and_the_taken_stream_was_too_small_to_compare():
    near = [obs(i % 6, v, 1.0, minute=i) for i, v in enumerate([20.0, 25.0, 30.0, 22.0, 28.0, 24.0])]
    taken = [obs(0, 100.0, 2.0), obs(1, 90.0, 2.0)]
    out = ps.loosen_test(near, taken, DAYS, hurdle=0.0)
    assert out.passed, out.failed
    assert "too small to compare" in out.note


def test_a_near_miss_stream_worse_than_the_taken_stream_was_widened_to():
    near = [obs(i % 6, v, 1.0, minute=i) for i, v in enumerate([20.0, 25.0, 30.0, 22.0, 28.0, 24.0])]
    taken = [obs(i % 10, 80.0 + i, 2.0, minute=60 + i) for i in range(8)]
    out = ps.loosen_test(near, taken, DAYS, hurdle=0.0)
    assert not out.passed and "taken" in out.failed, out.failed


def test_the_underlying_stream_was_judged_against_zero_and_not_the_cost_of_a_ticket():
    """A near-miss that gains 10 bp does not cover an 18 bp ticket."""
    near = [obs(i % 6, 10.0 + i * 0.1, 1.0, minute=i) for i in range(6)]
    assert not ps.loosen_test(near, [], DAYS, hurdle=ps.UNDERLYING_COST_BP).passed
    assert ps.loosen_test(near, [], DAYS, hurdle=0.0).passed


# ---------------------------------------------------------------------------------------------------- independent windows
def test_overlapping_bars_were_counted_as_independent_windows():
    """Bars 5 minutes apart with a 60-minute grade overlap are one window, not twelve."""
    day = DAYS[0]
    bars = [ps.Obs(day, _at(day, 10, 0) + dt.timedelta(minutes=5 * i), 50.0, -10.0) for i in range(24)]
    kept = ps.independent_obs(bars)
    assert [o.at for o in kept] == [_at(day, 10, 0), _at(day, 11, 0)]


def test_an_independent_sweep_kept_the_later_of_two_overlapping_windows():
    day = DAYS[0]
    kept = ps.independent_obs([ps.Obs(day, _at(day, 10, 30), 1.0, 1.0), ps.Obs(day, _at(day, 10, 0), 1.0, 2.0)])
    assert [o.value for o in kept] == [2.0], "the earlier window ends first and is kept"


# ---------------------------------------------------------------------------------------------------- reach and the dial's room
SETTINGS = {
    "macd_rsi_rsi_low": 44.3, "macd_rsi_rsi_high": 60.0, "macd_rsi_adx_flat": 10.0, "macd_rsi_cooloff_min": 5.0,
    "macd_rsi_last_signal_min": 300.0, "signal_desk_mean_reversion_rsi_low": 40.0, "signal_desk_mean_reversion_rsi_high": 60.0,
    "signal_desk_macd_cross_floor": 0.214, "opening_drive_move_threshold": 0.0015,
}


def _desk_rsi_windows(low_zone_values, rest_values, *, side="C"):
    """Desk what-if windows with the chart RSI at the view: the zone is the three steps under the 40 line."""
    out = []
    for i, v in enumerate(low_zone_values):
        out.append(ps.Obs(DAYS[i % 6], _at(DAYS[i % 6], 10, 0), 39.5, v, side))     # inside (37.9, 40]
    for i, v in enumerate(rest_values):
        out.append(ps.Obs(DAYS[i % 10], _at(DAYS[i % 10], 12, 0), 30.0, v, side))   # far under the line
    return out


def test_a_split_with_reach_zero_was_proposed():
    """The zone is losing, but the one-step move (to 39.3) would not cut a single recorded window: no step."""
    inputs = ps.SplitInputs(days=DAYS, desk_rsi=tuple(
        ps.Obs(DAYS[i % 6], _at(DAYS[i % 6], 10, 0), 38.5, v, "C") for i, v in enumerate(LOSERS)
    ) + tuple(ps.Obs(DAYS[i % 10], _at(DAYS[i % 10], 12, 0), 30.0, v, "C") for i, v in enumerate(WINNERS)))
    res = {(r.sid, r.direction): r for r in ps.evaluate_splits("signal_desk", inputs, SETTINGS)}
    r = res[("S7", "tighter")]
    assert not r.passed and r.reach == 0 and "reach" in r.failed, (r.reach, r.failed)


def test_a_desk_split_stepped_on_a_zone_that_lost():
    inputs = ps.SplitInputs(days=DAYS, desk_rsi=tuple(_desk_rsi_windows(LOSERS, WINNERS)))
    res = {(r.sid, r.direction): r for r in ps.evaluate_splits("signal_desk", inputs, SETTINGS)}
    r = res[("S7", "tighter")]
    assert r.passed, r.failed
    assert r.key == "signal_desk_mean_reversion_rsi_low" and r.old == 40.0 and r.new < 40.0
    assert r.reach is not None and r.reach >= 1
    assert r.basis == "dollars"


def test_a_put_zone_was_read_for_the_call_dial():
    """Put windows with a losing zone move the PUT line, never the call line."""
    windows = []
    for i, v in enumerate(LOSERS):
        windows.append(ps.Obs(DAYS[i % 6], _at(DAYS[i % 6], 10, 0), 60.5, v, "P"))
    for i, v in enumerate(WINNERS):
        windows.append(ps.Obs(DAYS[i % 10], _at(DAYS[i % 10], 12, 0), 75.0, v, "P"))
    inputs = ps.SplitInputs(days=DAYS, desk_rsi=tuple(windows))
    res = {(r.sid, r.direction): r for r in ps.evaluate_splits("signal_desk", inputs, SETTINGS)}
    assert res[("S8", "tighter")].passed, res[("S8", "tighter")].failed
    assert res[("S8", "tighter")].key == "signal_desk_mean_reversion_rsi_high" and res[("S8", "tighter")].new > 60.0
    assert not res[("S7", "tighter")].passed


def test_a_step_for_a_dial_at_its_limit_was_proposed():
    """`macd_rsi_rsi_high` at 55 cannot loosen (the grid ends at 55): the evidence is listed for his word, never stepped."""
    settings = {**SETTINGS, "macd_rsi_rsi_high": 55.0}
    bars = _put_bars_with_near_misses(settings["macd_rsi_rsi_high"])
    inputs = ps.SplitInputs(days=DAYS, macd_bars=tuple(bars))
    res = {(r.sid, r.direction): r for r in ps.evaluate_splits("macd_rsi", inputs, settings)}
    r = res[("S3", "looser")]
    assert r.no_room is True and r.new is None
    assert not r.passed, "a dial with no room is never a step"
    assert r.widen_for_word is True, "the evidence for a wider limit goes to 'needs your word'"


def _bar(day, minute_of_day, *, rsi, hist, hist_prev, adx, close, status="no-signal"):
    bar_ts = _at(day, 9, 35) + dt.timedelta(minutes=minute_of_day)
    return {"day": day, "bar_ts": bar_ts, "closes_at": bar_ts + dt.timedelta(minutes=5), "status": status, "rsi": rsi,
            "hist": hist, "hist_prev": hist_prev, "adx": adx, "close": close}


def _put_bars_with_near_misses(high: float):
    """For each of 8 sessions, 16 five-minute bars on a falling tape. Bar 2 has a PUT shape (the histogram over zero and just turned
    down, after a bar that did not) and an RSI just under the put line, and the close an hour later is lower: a near miss that WON."""
    rows = []
    for day in DAYS[:8]:
        for k in range(16):
            put_shape = k == 2
            rows.append(_bar(day, 5 * k, rsi=high - 0.5 if put_shape else 50.0, hist=0.3 if put_shape else 0.1,
                             hist_prev=0.5 if put_shape else 0.1, adx=25.0, close=400.0 - 0.1 * k))
    return rows


# ---------------------------------------------------------------------------------------------------- the MACD replay
def test_the_macd_replay_disagreed_with_the_bars_it_replays():
    """The replay re-applies the strategy's own rule to the stored readings. Run the REAL rule over a tape, take the rows it would have stored
    (`Decision.record()`), replay them at the same dials, and the statuses must agree on every bar the replay can read (a bar needs its
    predecessor's `hist_prev` for `hist_prev2`). The tape holds ONE real signal on each side (RSI 18.6 and 81.4, ADX 46.2), so four profiles are
    run: the signal stands; a line just inside it refuses it; a flat line above its ADX makes it `flat-ignored`; a loose pair keeps it."""
    profiles = [(30.0, 70.0, 12.0), (18.0, 82.0, 12.0), (30.0, 70.0, 50.0), (40.0, 60.0, 12.0)]
    seen: set[tuple[str, str]] = set()
    for rsi_low, rsi_high, adx_flat in profiles:
        profile = m.MacdRsiProfile(symbol="XYZ", rsi_low=rsi_low, rsi_high=rsi_high, rsi_exit=50.0, adx_flat=adx_flat, window_start_min=5.0,
                                   window_end_min=385.0, take_profit_dollars=30.0, max_fires_per_day=15, min_dte=5)
        for side in ("call", "put"):
            tape = signal_tape(side)
            bars = one_minute(tape_through(tape, 30))
            stored = []
            for k in range(8, 31):
                now = now_after_close(SIGNAL_DAY, k, 30.0)
                decision = m.evaluate_bars(served_at(bars, now), profile, now)
                row = decision.record()
                if not row or "rsi" not in row:
                    continue
                stored.append({"day": SIGNAL_DAY, "bar_ts": row["bar_ts"], "closes_at": row["closes_at"], "status": decision.status,
                               "rsi": row["rsi"], "hist": row["hist"], "hist_prev": row["hist_prev"], "adx": row["adx"],
                               "close": row["close"]})
            replayed = {r.bar_ts: r for r in ps.replay_macd_bars(stored, rsi_low=rsi_low, rsi_high=rsi_high, adx_flat=adx_flat)}
            compared = 0
            for row in stored:
                rep = replayed[row["bar_ts"]]
                if rep.status == "unknown":
                    continue
                compared += 1
                assert rep.status == row["status"], (profile, side, row["bar_ts"], rep.status, row["status"])
                if row["status"] != "no-signal":
                    seen.add((side, row["status"]))
            assert compared >= 10
    assert {("call", "signal"), ("put", "signal"), ("call", "flat-ignored"), ("put", "flat-ignored")} <= seen, \
        f"the profiles must exercise both a signal and a flat-ignored bar on each side: {seen}"


def test_a_replayed_bar_without_its_predecessor_was_read():
    day = DAYS[0]
    row = _bar(day, 30, rsi=30.0, hist=-0.2, hist_prev=-0.4, adx=30.0, close=400.0)
    out = ps.replay_macd_bars([row], rsi_low=40.0, rsi_high=60.0, adx_flat=12.0)
    assert out[0].status == "unknown", "hist_prev2 needs the bar before: unknown is not a signal"


def test_the_macd_replay_graded_on_a_bar_that_was_not_an_hour_later():
    day = DAYS[0]
    rows = [_bar(day, 5 * k, rsi=50.0, hist=0.1, hist_prev=0.1, adx=25.0, close=400.0 + k) for k in range(14)]
    out = ps.replay_macd_bars(rows, rsi_low=40.0, rsi_high=60.0, adx_flat=12.0)
    assert out[0].up_bp == pytest.approx((412.0 / 400.0 - 1.0) * 1e4), "12 bars later, the same table"
    assert out[1].up_bp == pytest.approx((413.0 / 401.0 - 1.0) * 1e4)
    assert out[2].up_bp is None and out[-1].up_bp is None, "no bar an hour later: ungraded, never zero"
    gap = [r for i, r in enumerate(rows) if i != 6]
    out = ps.replay_macd_bars(gap, rsi_low=40.0, rsi_high=60.0, adx_flat=12.0)
    assert out[0].up_bp == pytest.approx((412.0 / 400.0 - 1.0) * 1e4)
    assert [r.up_bp for r in out][-2:] == [None, None]


# ---------------------------------------------------------------------------------------------------- the day-file lines and K
def test_the_review_hid_how_many_splits_it_tried():
    inputs = ps.SplitInputs(days=DAYS, desk_rsi=tuple(_desk_rsi_windows(LOSERS, WINNERS)))
    results = ps.evaluate_splits("signal_desk", inputs, SETTINGS)
    text = ps.render_results("signal_desk", results)
    assert "K = " in text and "split(s) tested" in text and "S7" in text and "S8" in text and "S9" in text
    assert ps.splits_tested(results) == len({r.sid for r in results})
    assert "PASS" in text and "no: " in text


def test_a_dollar_window_and_a_basis_point_proxy_were_pooled_as_one_near_miss_stream():
    """The desk's windows recorded under an OLDER, looser line are refused by the line now: a RECORDED near-miss stream in DOLLARS, preferred when
    it has the minimum. Otherwise the RSI proxy (basis points) stands alone. The two are never added."""
    older = [ps.Obs(DAYS[i], _at(DAYS[i], 10, 0), 40.4, 500.0, "C") for i in range(6)]             # above the 40 line, inside one step (40.7)
    inputs = ps.SplitInputs(days=DAYS, desk_rsi=tuple(older), macd_bars=())
    loose = {(r.sid, r.direction): r for r in ps.evaluate_splits("signal_desk", inputs, SETTINGS)}[("S7", "looser")]
    assert loose.basis == "dollars" and loose.zone.n == 6 and loose.passed, (loose.basis, loose.zone, loose.failed)
    bars = [_bar(DAYS[i], 5 * k, rsi=40.3, hist=0.1, hist_prev=0.1, adx=25.0, close=400.0 + (0.5 if k < 3 else 0.0) * k) for i in range(6)
            for k in range(14)]
    thin = ps.SplitInputs(days=DAYS, desk_rsi=tuple(older[:2]), macd_bars=tuple(bars))
    loose2 = {(r.sid, r.direction): r for r in ps.evaluate_splits("signal_desk", thin, SETTINGS)}[("S7", "looser")]
    assert loose2.basis == "bp", "two dollar windows are under the minimum: the proxy stands alone, in its own unit"
