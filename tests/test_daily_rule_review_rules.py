"""W3-REVIEW R3-2, R3-3, R3-5 (21 Nov 2026): the rules the operator decided, pinned one mistake at a time.

His words (ET, `docs/BUILD-STATUS.md`): 19:23:24 "look like last 10 days trades and what all changes you made, so that you don't
repeat the same ... You have to go with a different one"; 19:32:37 "ONE run after the close"; 19:40:04 "every day check if traded
or not if not change rules"; 19:44:20 "you have to update the parameters and rerun it again. Not stopping it."

Every text a test needs from other code comes from that code (the 20 Nov lesson): the MACD/RSI reasons are built by
`macd_rsi._why_not`, never typed here.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET, session_for
from tbot.ops import change_ledger as ledger
from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.shadow_learning.compute import macd_rsi as m
from tests.eod_review_fixture import prediction

LIVE = {  # the live shadow dials of 21 Nov 2026 after the wave-2 go-live (config_cache.json, non-secret keys)
    "macd_rsi_rsi_low": 44.3, "macd_rsi_rsi_high": 55.0, "macd_rsi_adx_flat": 5.0, "macd_rsi_cooloff_min": 0.0,
    "macd_rsi_last_signal_min": 385.0, "signal_desk_mean_reversion_rsi_low": 45.0,
    "signal_desk_mean_reversion_rsi_high": 55.0, "signal_desk_macd_cross_floor": 0.2,
    "opening_drive_move_threshold": 0.0015, "shadow_confidence_refusal_max_rows_per_day": 400,
    "opening_drive_mode": "shadow", "macd_rsi_mode": "shadow", "signal_desk_mode": "shadow",
    "opening_drive_enabled": True, "macd_rsi_enabled": True, "signal_desk_enabled": True,
    "learning_act_threshold": 0.33, "chart_cap": 0.35,
}
DAY = dt.date(2026, 11, 23)
WINDOW = rr.sessions_back(DAY)
P = m.MacdRsiProfile(symbol="XYZ", rsi_low=44.3, rsi_high=55.0, rsi_exit=50.0, adx_flat=5.0, window_start_min=5.0,
                     window_end_min=385.0, take_profit_dollars=30.0, max_fires_per_day=15, min_dte=5)


def at(day: dt.date, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET)


def _change(key="signal_desk_macd_cross_floor", strategy="signal_desk", old=0.2, new=0.214, intent="looser", kind="setting",
            day="2026-11-20", cid=None):
    return {"change_id": cid or f"{day}-{strategy}-{key}-1", "kind": kind, "strategy": strategy, "key": key, "old": old,
            "new": new, "intent": intent, "reason": "test", "expected_effect": "test", "rollback": "test",
            "proposed_at": at(dt.date.fromisoformat(day), 17, 20), "by": "daily_rule_review", "day": day,
            "condition": "test", "evidence": {}}


def _ledger_rows(tmp_path, *changes, states=("planned", "written", "live")):
    for change in changes:
        ledger.append_change(tmp_path, change)
        day = dt.date.fromisoformat(change["day"])
        for event in states:
            when = at(day, 17, 25) if event != "live" else at(rr.next_session_after(day).date, 6, 1)
            ledger.append_event(tmp_path, change["change_id"], event, when)
    return list(door.read_ledger(tmp_path).rows)


def _funnel(strategy, **stages):
    f = er.Funnel(strategy)
    f.stages.update(stages)
    f.cycles = sum(stages.values())
    return f


def _ctx(rows=(), verdicts=None, practice=None, settings=None, **kw):
    return rr.StepContext(day=DAY, settings=settings or dict(LIVE), ledger=list(rows), verdicts=verdicts or {},
                          window=WINDOW, practice=practice or {}, **kw)


# ----------------------------------------------------------------------------------------- the calendar
def test_ten_trading_days_counted_a_holiday():
    window = rr.sessions_back(dt.date(2026, 11, 27))
    assert len(window) == 10 and window[-1] == dt.date(2026, 11, 27)
    assert dt.date(2026, 11, 26) not in window, "Thanksgiving is not a session"
    assert all(session_for(d) is not None for d in window)
    assert window == sorted(window)
    assert rr.sessions_back(dt.date(2026, 11, 22))[-1] == dt.date(2026, 11, 20), "a Sunday ends at the Friday"


def test_a_thirteen_hundred_close_was_run_at_the_sixteen_hundred_literal():
    day = dt.date(2026, 11, 27)
    assert rr.minimum_run_time(day) == at(day, 13, 30)
    assert rr.minimum_run_time(dt.date(2026, 11, 23)) == at(dt.date(2026, 11, 23), 16, 30)
    snaps = [at(day, 9, 30) + dt.timedelta(minutes=i) for i in range(0, 209)]            # to 12:58
    fin = rr.day_finality(day=day, now=at(day, 13, 45), snapshot_times=snaps)
    assert fin.final, fin.reasons
    early = rr.day_finality(day=day, now=at(day, 13, 10), snapshot_times=snaps)
    assert not early.final and "13:30" in early.reasons[0]


def test_a_naive_clock_was_accepted():
    with pytest.raises(ValueError):
        rr.day_finality(day=DAY, now=dt.datetime(2026, 11, 23, 17, 20), snapshot_times=[])


# ----------------------------------------------------------------------------------------- is the day final
def _session_snaps(day, last_min=389):
    s = session_for(day)
    return [s.open + dt.timedelta(minutes=i, seconds=20) for i in range(0, last_min + 1)]


def test_a_part_day_was_judged():
    snaps = _session_snaps(DAY, 300)                        # the feed died at 14:30
    fin = rr.day_finality(day=DAY, now=at(DAY, 17, 15), snapshot_times=snaps)
    assert not fin.final and fin.tail_covered is False
    assert "last 5 minutes" in fin.reasons[0]
    assert fin.line().startswith("day not final")


def test_the_post_close_rerecord_made_an_unfinished_day_look_final():
    """Cycles after the close write NEW part files stamped at the close (21:00:00.xxx UTC). They are not the session's tail."""
    snaps = _session_snaps(DAY, 300)
    close = session_for(DAY).close
    snaps += [close + dt.timedelta(milliseconds=ms) for ms in (0, 12, 60, 119)]
    fin = rr.day_finality(day=DAY, now=at(DAY, 17, 15), snapshot_times=snaps)
    assert not fin.final and fin.in_session_snapshots == 301
    assert fin.tail_covered is False


def test_a_day_with_a_gap_at_the_close_was_waited_on_for_ever():
    """The next morning (06:15) waiting will not write a snapshot that was never taken: judged, with the gap said."""
    snaps = _session_snaps(DAY, 300)
    fin = rr.day_finality(day=DAY, now=at(dt.date(2026, 11, 24), 6, 20), snapshot_times=snaps)
    assert fin.final and fin.gap_at_close and "gap at the close" in fin.line()
    evening = rr.day_finality(day=DAY, now=at(DAY, 20, 0), snapshot_times=snaps)
    assert not evening.final


def test_a_due_row_still_ungraded_was_judged_as_a_loss_or_ignored():
    snaps = _session_snaps(DAY)
    due = prediction(at=at(DAY, 15, 10), resolved=False, resolution=None, pnl=None, hold_h=1.0)
    fin = rr.day_finality(day=DAY, now=at(DAY, 17, 15), snapshot_times=snaps, rows=[due])
    assert not fin.final and fin.pending_due == 1 and "not graded" in fin.reasons[0]
    not_due = prediction(at=at(DAY, 15, 59), resolved=False, resolution=None, pnl=None, hold_h=2.0)
    assert rr.day_finality(day=DAY, now=at(DAY, 17, 15), snapshot_times=snaps, rows=[not_due]).final
    morning = rr.day_finality(day=DAY, now=at(dt.date(2026, 11, 24), 6, 20), snapshot_times=snaps, rows=[due])
    assert morning.final and morning.pending_due == 1, "ungraded, not a loss: still counted, said"


def test_a_table_that_could_not_be_read_made_an_empty_day_final():
    fin = rr.day_finality(day=DAY, now=at(DAY, 17, 15), snapshot_times=_session_snaps(DAY), unreadable=["rejection"])
    assert not fin.final and "rejection could not be read" in fin.reasons


def test_the_last_snapshots_were_read_as_unwritten_until_a_restart(tmp_path):
    """The premise of README rule 1 and `nightly.py` was false: a day directory that holds only part files (the loose,
    not yet compacted snapshots) is read WHOLE by the review's own index."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    folder = tmp_path / "option_book" / f"date={DAY.isoformat()}"
    folder.mkdir(parents=True)
    stamps = [session_for(DAY).close - dt.timedelta(minutes=k, seconds=40) for k in range(20, 0, -1)]
    for i, ts in enumerate(stamps):
        table = pa.table({"snapshot_key": [f"k{i}"], "snapshot_ts": pa.array([ts.astimezone(dt.UTC)], pa.timestamp("us", tz="UTC"))})
        pq.write_table(table, folder / f"part-webull_chain-{i:04d}.parquet")
    index = er.book_snapshot_index(tmp_path, DAY)
    assert len(index) == 20 and index[-1][0] == stamps[-1].astimezone(dt.UTC)
    assert rr.day_finality(day=DAY, now=at(DAY, 17, 15), snapshot_times=[t for t, _ in index]).tail_covered is True


# ----------------------------------------------------------------------------------------- the look-back
def _rows_over(days, pnl=-5.0, signal="opening_drive"):
    return [prediction(at=at(d, 10, 0), rid=i + 1, pnl=pnl, resolution="WIN" if pnl > 0 else "LOSS", signal=signal)
            for i, d in enumerate(days)]


def test_the_look_back_cut_the_window_at_the_latest_bump():
    """`eod_review.strategy_samples` judges only rows after the strategy's latest parameter-version bump, and `--set` bumps it on
    every tuned key: with a daily step the ten sessions would be cut to one (plan decision 68). The window reads across versions."""
    days = WINDOW[:3]
    rows = _rows_over(days)
    bump = at(days[-1], 9, 0)
    cut = er.strategy_samples(rows, days[-1], (), {"opening_drive": bump})["opening_drive"]
    assert cut.sessions == 1, "the old reading really does cut the window"
    practice = rr.window_practice(rows, days)
    assert [practice[("opening_drive", d)].own_n for d in days] == [1, 1, 1]
    assert all(practice[("opening_drive", d)].net == -5.0 for d in days)


def test_a_what_if_row_was_called_a_practice_trade():
    drive = rr.DayPractice("opening_drive", DAY, 0, 0, 0.0, 2, 1, 3.0)
    macd = rr.DayPractice("macd_rsi", DAY, 0, 0, 0.0, 2, 1, 3.0)
    own = rr.DayPractice("macd_rsi", DAY, 1, 0, -15.0, 0, 0, 0.0)
    assert drive.traded and drive.label == "what-if" and drive.n == 2
    assert not macd.traded and macd.label == "none", "MACD/RSI can have own rows: a what-if row is not its trade"
    assert own.traded and own.label == "own"
    assert not rr.DayPractice("signal_desk", DAY, 0, 0, 0.0, 0, 0, 0.0).traded


def test_a_two_overlapping_rows_were_two_trades():
    rows = [prediction(at=at(DAY, 10, 0), rid=1, pnl=-5.0, resolution="LOSS"),
            prediction(at=at(DAY, 10, 20), rid=2, pnl=-6.0, resolution="LOSS")]
    p = rr.window_practice(rows, [DAY])[("opening_drive", DAY)]
    assert p.own_n == 1, "independent windows, never raw rows"


# ----------------------------------------------------------------------------------------- the conditions
def test_the_macd_classifier_missed_the_real_reason_texts():
    """The classifier's phrases are pieces of `macd_rsi._why_not`; build the real texts from it."""
    def reading(rsi, hist, hist_prev, hist_prev2):
        return m.BarReading(state="ok", why="", rsi=rsi, hist=hist, hist_prev=hist_prev, hist_prev2=hist_prev2, adx=20.0)

    band = m._why_not(reading(50.0, -0.3, -0.2, -0.1), P)
    turn_low = m._why_not(reading(40.0, 0.1, -0.2, -0.3), P)
    turn_high = m._why_not(reading(60.0, -0.1, 0.2, 0.3), P)
    assert rr.BAND_PHRASE in band and not any(p in band for p in rr.TURN_PHRASES)
    assert any(p in turn_low for p in rr.TURN_PHRASES) and any(p in turn_high for p in rr.TURN_PHRASES)
    bars = [{"status": "no-signal", "reason": band}, {"status": "no-signal", "reason": band},
            {"status": "no-signal", "reason": turn_low}, {"status": "no-signal", "reason": turn_high},
            {"status": "flat-ignored", "reason": "x"}, {"status": "warming", "reason": "x"},
            {"status": "signal", "outcome": "no-contract", "best_outcome": "no-contract"},
            {"status": "signal", "outcome": "blocked:the desk did not reach the proposer this cycle (L3)"},
            {"status": "signal", "outcome": "no-contract", "best_outcome": "priced"}]
    counts = {c.cid: c.count for c in rr.macd_conditions(bars, LIVE)}
    assert counts == {"macd.rsi_band": 2, "macd.histogram_turn": 2, "macd.flat_adx": 1, "macd.cost_gate": 1, "macd.blocked": 1}
    assert "warming" not in str(counts), "missing data is not a refusal"


def test_the_macd_reach_counts_only_bars_a_step_could_turn():
    near = m._why_not(m.BarReading(state="ok", why="", rsi=44.5, hist=-0.3, hist_prev=-0.4, hist_prev2=-0.5, adx=20.0), P)
    far = m._why_not(m.BarReading(state="ok", why="", rsi=50.0, hist=-0.3, hist_prev=-0.4, hist_prev2=-0.5, adx=20.0), P)
    cond = {c.cid: c for c in rr.macd_conditions([{"status": "no-signal", "reason": near},
                                                  {"status": "no-signal", "reason": far}], LIVE)}["macd.rsi_band"]
    assert cond.count == 2 and cond.reach["macd_rsi_rsi_low"] == 1 and cond.reach["macd_rsi_rsi_high"] == 0


def test_the_drive_confidence_gate_got_a_dial():
    conds = rr.drive_conditions(_funnel("opening_drive", refused_confidence=64, no_signal=10, no_chain=22, no_note=29,
                                        **{er.UNKNOWN_CLIPPED: 264}))
    by = {c.cid: c for c in conds}
    assert by["drive.confidence_gate"].keys == () and "learning_act_threshold" in by["drive.confidence_gate"].no_lever_reason
    assert by["drive.move_inside_threshold"].keys == ("opening_drive_move_threshold",)
    assert "no_chain" not in str(conds) and "no_note" not in str(conds), "missing data is not a refusal"
    assert by["drive.unknown_clipped"].keys == ()


def test_an_unknown_desk_reason_was_called_the_rule_saying_no():
    rows = [type("S", (), {"signal": "momentum", "code": "momentum_not_rising", "n": 40})(),
            type("S", (), {"signal": "mean_reversion", "code": "rsi_inside_band", "n": 300})(),
            type("S", (), {"signal": "conviction", "code": "chart_unknown", "n": 7})(),
            type("S", (), {"signal": "macd_cross", "code": "read", "n": 9})()]
    by = {c.cid: c for c in rr.desk_conditions(_funnel("signal_desk"), rows, LIVE)}
    assert by["desk.mean_reversion_rsi_band"].count == 300 and by["desk.mean_reversion_rsi_band"].keys
    assert by["desk.silent_constant"].keys == () and by["desk.unknown_reason"].keys == ()
    assert "read" not in " ".join(by), "a signal that had a reading is not silent"


def test_the_desk_floor_was_offered_while_the_chart_cap_held_every_view():
    held = rr.desk_conditions(_funnel("signal_desk", below_bar=341), [], LIVE)
    assert held[0].cid == "desk.below_act_bar" and held[0].keys == () and "chart cap" in held[0].note
    unread = {k: v for k, v in LIVE.items() if k != "learning_act_threshold"}      # no readable bar: the cap cannot be shown to hold
    assert er._act_bar_holds_every_view(unread) is None
    offered = rr.desk_conditions(_funnel("signal_desk", below_bar=341), [], unread)
    assert offered[0].keys == ("signal_desk_macd_cross_floor",)


def test_every_lever_in_the_table_is_a_shadow_dial_with_a_direction():
    allow = er.shadow_allow_list()
    for cid, keys in rr.CONDITION_KEYS.items():
        for key in keys:
            assert key in allow and key in er.LOOSER_SIGN and not er.is_denied(key), (cid, key)
    for cid in rr.NO_KEY_REASONS:
        assert cid not in rr.CONDITION_KEYS, f"{cid} says no dial and also has one"


# ----------------------------------------------------------------------------------------- the step
def test_the_loosening_step_moved_a_key_already_at_its_bound():
    cond = rr.Condition("macd.rsi_band", "RSI inside the band", 70, ("macd_rsi_rsi_high",), {"macd_rsi_rsi_high": 3})
    out = rr.choose_step("macd_rsi", [cond], _ctx())
    assert isinstance(out, rr.NoStep)
    assert any("no room to go looser" in b for b in out.blocked), out


def test_a_condition_with_no_dial_was_given_a_step_on_another_key():
    """The top condition of every shadow strategy has no dial (20 Nov 2026). The review says so; it never substitutes a dial."""
    conds = [rr.Condition("drive.confidence_gate", "refused by the confidence gate", 64),
             rr.Condition("drive.move_inside_threshold", "the move stayed inside the trigger", 10,
                          ("opening_drive_move_threshold",), {"opening_drive_move_threshold": None})]
    out = rr.choose_step("opening_drive", conds, _ctx())
    assert isinstance(out, rr.StepProposal) and out.key == "opening_drive_move_threshold"
    assert out.condition == "drive.move_inside_threshold" and out.new < out.old
    assert any("drive.confidence_gate" in line for line in out.evidence["no_lever"]), "the gate is reported by name"
    only = rr.choose_step("opening_drive", conds[:1], _ctx())
    assert isinstance(only, rr.NoStep) and "no shadow dial" in only.reason and only.code_items
    assert "confidence" in only.no_lever[0]


def test_a_step_that_would_turn_no_bar_into_a_signal_was_written():
    cond = rr.Condition("macd.rsi_band", "RSI inside the band", 70, ("macd_rsi_rsi_low",), {"macd_rsi_rsi_low": 0})
    out = rr.choose_step("macd_rsi", [cond], _ctx(settings={**LIVE, "macd_rsi_rsi_low": 30.0}))
    assert isinstance(out, rr.NoStep) and any("none of today's bars" in b for b in out.blocked)


def test_a_hand_change_was_undone_by_the_review(tmp_path):
    """44.3 is his decision of 21 Nov 2026, 19:00:26 ET (line 12). From 44.3 the only looser step is back to 45.0. It is never taken."""
    ledger.append_change(tmp_path, _change(key="macd_rsi_rsi_low", strategy="macd_rsi", old=45.0, new=44.3, intent="tighter",
                                           kind="retro", day="2026-11-21", cid="seed-44-3"))
    cond = rr.Condition("macd.rsi_band", "RSI inside the band", 70, ("macd_rsi_rsi_low",), {"macd_rsi_rsi_low": 2})
    rows = list(door.read_ledger(tmp_path).rows)
    out = rr.choose_step("macd_rsi", [cond], _ctx(rows))
    assert isinstance(out, rr.NoStep) and any("never reverses a hand change" in b for b in out.blocked)
    # his tighter change blocks only the LOOSER direction
    assert rr.protected_by_hand("macd_rsi_rsi_low", rows, LIVE, now_day=DAY, window=WINDOW) == {"looser"}


def test_a_value_he_set_with_no_ledger_row_was_reversed():
    """A value that stands in `ACKNOWLEDGED_SHADOW_ROWS` (dated words) and has no ledger row is his decision, direction unknown."""
    assert rr.protected_by_hand("macd_rsi_rsi_low", [], LIVE, now_day=DAY, window=WINDOW) == {"looser", "tighter"}
    assert rr.protected_by_hand("macd_rsi_rsi_low", [], {**LIVE, "macd_rsi_rsi_low": 43.0}, now_day=DAY, window=WINDOW) == set()
    assert rr.protected_by_hand("signal_desk_macd_cross_floor", [], LIVE, now_day=DAY, window=WINDOW) == set()


def test_a_failed_step_was_proposed_again_within_ten_sessions(tmp_path):
    rows = _ledger_rows(tmp_path, _change())                      # a looser floor step on 20 Nov, written and live
    verdicts = {rows[0].change_id: rr.Verdict(rows[0].change_id, "no_effect", "still no practice trade")}
    cond = rr.Condition("desk.below_act_bar", "views under the bar", 300, ("signal_desk_macd_cross_floor",),
                        {"signal_desk_macd_cross_floor": None})
    out = rr.choose_step("signal_desk", [cond], _ctx(rows, verdicts))
    assert isinstance(out, rr.NoStep) and any("did not work" in b for b in out.blocked)
    fine = rr.choose_step("signal_desk", [cond], _ctx(rows, {rows[0].change_id: rr.Verdict(rows[0].change_id, "worked", "")}))
    assert isinstance(fine, rr.StepProposal) and fine.new > fine.old


def test_the_same_key_was_stepped_on_the_next_no_trade_day(tmp_path):
    """The first step (the floor) failed; the next no-trade day takes the NEXT key of the same condition."""
    rows = _ledger_rows(tmp_path, _change(key="signal_desk_mean_reversion_rsi_low", old=44.0, new=44.5))
    verdicts = {rows[0].change_id: rr.Verdict(rows[0].change_id, "no_effect", "x")}
    cond = rr.Condition("desk.mean_reversion_rsi_band", "RSI band", 40,
                        ("signal_desk_mean_reversion_rsi_low", "signal_desk_mean_reversion_rsi_high"),
                        {k: None for k in ("signal_desk_mean_reversion_rsi_low", "signal_desk_mean_reversion_rsi_high")})
    settings = {**LIVE, "signal_desk_mean_reversion_rsi_low": 44.5, "signal_desk_mean_reversion_rsi_high": 60.0}
    out = rr.choose_step("signal_desk", [cond], _ctx(rows, verdicts, settings=settings))
    assert isinstance(out, rr.StepProposal) and out.key == "signal_desk_mean_reversion_rsi_high" and out.new < 60.0


def test_a_second_step_was_proposed_while_the_first_was_not_live(tmp_path):
    rows = _ledger_rows(tmp_path, _change(), states=("planned", "written"))
    cond = rr.Condition("desk.below_act_bar", "views under the bar", 300, ("signal_desk_macd_cross_floor",), {})
    out = rr.choose_step("signal_desk", [cond], _ctx(rows))
    assert isinstance(out, rr.NoStep) and "not live yet" in out.reason


def test_a_degraded_day_with_no_trade_got_a_step():
    cond = rr.Condition("drive.move_inside_threshold", "x", 10, ("opening_drive_move_threshold",), {})
    out = rr.choose_step("opening_drive", [cond], _ctx(degraded=True))
    assert isinstance(out, rr.NoStep) and "facts only" in out.reason


def test_a_strategy_in_act_mode_was_tuned_by_the_review():
    cond = rr.Condition("drive.move_inside_threshold", "x", 10, ("opening_drive_move_threshold",), {})
    out = rr.choose_step("opening_drive", [cond], _ctx(settings={**LIVE, "opening_drive_mode": "act"}))
    assert isinstance(out, rr.NoStep) and "paper strategy" in out.reason


def test_a_shadow_strategy_was_switched_off_by_the_review():
    cond = rr.Condition("drive.move_inside_threshold", "x", 10, ("opening_drive_move_threshold",), {})
    out = rr.choose_step("opening_drive", [cond], _ctx(settings={**LIVE, "opening_drive_enabled": False}))
    assert isinstance(out, rr.NoStep) and "never switches a strategy off" in out.reason


def _own_day(day, n, wins, net):
    """One own session of `macd_rsi`. It carries its money record: since fix round 1 of the money build (22 Nov 2026) the losing
    streak reads the money sample, and a `DayPractice` with no money record is unknown, not a loss."""
    return rr.DayPractice("macd_rsi", day, n, wins, net, 0, 0, 0.0,
                          money=rr.DayMoney("macd_rsi", day, n, wins, net, 0, 0, 0.0, own_raw_n=n, own_raw_net=net))


def test_three_losing_days_switched_the_strategy_off_instead_of_a_step():
    days = WINDOW[-3:]                                    # the streak is completed TODAY (a no-trade day loosens: fix round B2)
    practice = {("macd_rsi", d): _own_day(d, 1, 0, -10.0) for d in days}
    today = practice[("macd_rsi", DAY)]
    assert rr.losing_streak(practice, "macd_rsi", WINDOW) == days
    settings = {**LIVE, "macd_rsi_rsi_high": 60.0}                     # not his value of 18 Nov (55.0), so not protected
    out = rr.decide("macd_rsi", today=today, conditions=[], ctx=_ctx(practice=practice, settings=settings), marker="P")
    assert isinstance(out, rr.StepProposal) and out.intent == "tighter" and out.key == "macd_rsi_rsi_high"
    assert out.new > out.old, "tighter for a high RSI line is a higher value"
    assert not out.key.endswith("_enabled")
    held = rr.decide("macd_rsi", today=today, conditions=[], ctx=_ctx(practice=practice), marker="P")
    assert isinstance(held, rr.NoStep) and "never reverses a hand change" in held.reason, "55.0 is his value (18 Nov 14:19 ET)"


def test_a_flat_session_between_losses_counted_as_a_streak():
    d = WINDOW[-4:-1]
    practice = {("macd_rsi", d[0]): _own_day(d[0], 1, 0, -10.0),
                ("macd_rsi", d[1]): _own_day(d[1], 0, 0, 0.0),                                    # no trade: skipped
                ("macd_rsi", d[2]): _own_day(d[2], 1, 1, 4.0)}
    assert rr.losing_streak(practice, "macd_rsi", WINDOW) == []


def test_a_strategy_that_traded_was_loosened_again():
    today = rr.DayPractice("opening_drive", DAY, 0, 0, 0.0, 3, 1, 5.0)
    out = rr.decide("opening_drive", today=today, conditions=[], ctx=_ctx())
    assert isinstance(out, rr.NoStep) and "keep" in out.reason


# ----------------------------------------------------------------------------------------- the verdicts
def test_a_failed_change_was_called_worked(tmp_path):
    """A loosening step is judged on the FIRST full session after it went live (his 19:40:04 rule)."""
    rows = _ledger_rows(tmp_path, _change(day="2026-11-20"))
    sessions = rr.sessions_back(dt.date(2026, 11, 24))
    nxt = dt.date(2026, 11, 23)
    none = {("signal_desk", d): rr.DayPractice("signal_desk", d, 0, 0, 0.0, 0, 0, 0.0) for d in sessions}
    assert rr.judge_changes(rows, none, sessions, nxt)[rows[0].change_id].verdict == "no_effect"
    traded = dict(none)
    traded[("signal_desk", nxt)] = rr.DayPractice("signal_desk", nxt, 0, 0, 0.0, 4, 1, 2.0)
    assert rr.judge_changes(rows, traded, sessions, nxt)[rows[0].change_id].verdict == "worked"
    not_yet = rr.judge_changes(rows, none, sessions, dt.date(2026, 11, 20))
    assert not_yet[rows[0].change_id].verdict == "pending"


def test_a_change_that_was_not_live_was_judged(tmp_path):
    rows = _ledger_rows(tmp_path, _change(), states=("planned", "written"))
    sessions = rr.sessions_back(dt.date(2026, 11, 24))
    verdict = rr.judge_changes(rows, {}, sessions, dt.date(2026, 11, 24))[rows[0].change_id]
    assert verdict.verdict == "pending" and "not read by a boot" in verdict.note


def test_a_hand_change_was_judged_a_failure(tmp_path):
    rows = _ledger_rows(tmp_path, _change(kind="retro", intent="operator", day="2026-11-19"))
    out = rr.judge_changes(rows, {}, rr.sessions_back(DAY), DAY)
    assert out[rows[0].change_id].verdict == "operator" and "never reversed" in out[rows[0].change_id].note
    assert "operator" not in rr.FAILED


def test_a_lenient_row_moved_the_strict_way(tmp_path):
    """18 Nov 14:19 ET: a floor of 0.0 was set as "lenient"; the code adds the floor, so 0.0 is the strictest value."""
    bad = _change(old=0.2, new=0.0, intent="looser")
    rows = _ledger_rows(tmp_path, bad)
    out = rr.judge_changes(rows, {}, rr.sessions_back(DAY), DAY)
    assert out[rows[0].change_id].verdict == "wrong_way"
    assert "wrong_way" in rr.FAILED


def test_the_review_module_names_no_typed_close_time():
    text = Path(rr.__file__).read_text()
    for literal in ("16, 5)", "dt.time(16", "16:05"):
        assert literal not in text.replace("`", ""), literal.strip()


# ----------------------------------------------------------------------------------------- the other writers
def test_a_hand_set_row_left_no_trace(tmp_path):
    """A hand-run `config_sync --set` bypasses the ledger. The day-over-day diff of the watched settings is the only enforcement."""
    previous = rr.watched_settings(LIVE)
    now = {**previous, "macd_rsi_adx_flat": 5.5, "signal_desk_mode": "act"}
    found = {c["key"]: c for c in rr.detect_hand_changes(previous, now, [], day=DAY, at=at(DAY, 17, 20))}
    assert set(found) == {"macd_rsi_adx_flat", "signal_desk_mode"}
    assert found["macd_rsi_adx_flat"]["kind"] == "hand" and found["macd_rsi_adx_flat"]["intent"] == "tighter"
    assert found["signal_desk_mode"]["strategy"] == "signal_desk" and found["signal_desk_mode"]["intent"] == "operator"
    for change in found.values():
        ledger.append_change(tmp_path, change)                           # the writer accepts what the diff found
    assert rr.detect_hand_changes(None, now, [], day=DAY, at=at(DAY, 17, 20)) == [], "nothing is invented on the first run"


def test_a_documented_change_was_called_a_hand_change(tmp_path):
    rows = _ledger_rows(tmp_path, _change())
    previous = rr.watched_settings(LIVE)
    now = {**previous, "signal_desk_macd_cross_floor": 0.214}
    assert rr.detect_hand_changes(previous, now, rows, day=DAY, at=at(DAY, 17, 20)) == []
    other = {**previous, "signal_desk_macd_cross_floor": 0.3}
    assert [c["key"] for c in rr.detect_hand_changes(previous, other, rows, day=DAY, at=at(DAY, 17, 20))] == [
        "signal_desk_macd_cross_floor"]


def test_an_auto_promotion_write_was_missing_from_the_look_back(tmp_path):
    table = [{"id": 7, "strategy": "macd_rsi", "key": "macd_rsi_rsi_high", "old_value": 55.0, "new_value": 56.0, "independent_n": 6,
              "applied_at": "2026-11-20T21:10:00+00:00"},
             {"id": 8, "strategy": "macd_rsi", "key": "macd_rsi_rsi_high", "old_value": 56.0, "new_value": 57.0, "independent_n": 6,
              "applied_at": "not a time"}]
    changes = rr.auto_changes(table)
    assert [c["change_id"] for c in changes] == ["auto-7"], "a row with no readable stamp is left out, never guessed"
    ledger.append_change(tmp_path, changes[0])
    assert ledger.append_change(tmp_path, changes[0]) is False, "idempotent by the table's id"
    row = door.read_ledger(tmp_path).rows[0]
    assert row.kind == "auto" and row.intent == "tighter" and row.by == "shadow_auto_promotion"
    # it blocks the opposite direction on that key, like a hand change
    ledger.append_event(tmp_path, "auto-7", "planned", at(DAY, 1, 0))
    ledger.append_event(tmp_path, "auto-7", "written", at(DAY, 1, 0))
    rows = list(door.read_ledger(tmp_path).rows)
    assert rr.protected_by_hand("macd_rsi_rsi_high", rows, {**LIVE, "macd_rsi_rsi_high": 56.0}, now_day=DAY, window=WINDOW) == {"looser"}


def test_a_crash_between_plan_and_write_left_the_row_unreconciled(tmp_path):
    rows = _ledger_rows(tmp_path, _change(), states=("planned",))
    wrote = rr.reconcile_planned(rows, {**LIVE, "signal_desk_macd_cross_floor": 0.214})
    assert [(c, e) for c, e, _ in wrote] == [(rows[0].change_id, "written")]
    lost = rr.reconcile_planned(rows, {**LIVE, "signal_desk_macd_cross_floor": 0.2})
    assert [(c, e) for c, e, _ in lost] == [(rows[0].change_id, "abandoned")]


def test_the_boot_check_called_a_write_live_with_no_boot(tmp_path):
    rows = _ledger_rows(tmp_path, _change(), states=("planned", "written"))
    settings = {**LIVE, "signal_desk_macd_cross_floor": 0.214}
    assert rr.reconcile_live(rows, None, settings) == [], "unknown is not live"
    before = rows[0].written_at - dt.timedelta(hours=1)
    assert rr.reconcile_live(rows, before, settings) == [], "a boot before the write read nothing of it"
    after = rows[0].written_at + dt.timedelta(hours=13)
    assert [(c, e) for c, e, _ in rr.reconcile_live(rows, after, settings)] == [(rows[0].change_id, "live")]
    assert [(c, e) for c, e, _ in rr.reconcile_live(rows, after, LIVE)] == [(rows[0].change_id, "not_live")]
    assert [e for _, e, _ in rr.reconcile_live(rows, after, {**LIVE, "signal_desk_macd_cross_floor": 0})] == ["not_live"], \
        "0 is not 0.214, and an int is not the float the row holds"
