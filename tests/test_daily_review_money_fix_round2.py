"""Fix round 2 of the money build (22 Nov 2026): the independent verifier's report `VERIFY-1.md`. Eighteen mutants survived the tests
(V17, V18, V21, V22, V23, V28, V31, V32, V35, V38, V41, V44, V45, V46, V47, V50, V56, V71); each was a gap in the tests, not a defect
in the code. One test per survivor, named after the mistake. Each passes on the branch code and fails with its mutant put back (the
record is in the hand-off). V37 is equivalent (a streak needs three clean traded sessions with a money record, so the sample is never
unknown in that branch) and has no test.

The scenarios are the verifier's probes (scratch files, not on the branch), rewritten to this suite's helpers.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tests.eod_review_fixture import prediction
from tests.test_daily_review_fix_round_script import TUE as SCRIPT_TUE
from tests.test_daily_review_fix_round_script import _run
from tests.test_daily_review_money_script import (  # noqa: F401  (the fixture)
    _step_and_next_change,
    drive,
)
from tests.test_daily_review_money_verdict import (
    CHANGE_DAY,
    FRI,
    MON,
    SESS,
    THU,
    TUE,
    WED,
    D,
    _practice,
    _story,
    _tighten_story,
)
from tests.test_daily_rule_review_rules import DAY, WINDOW, _change, _ledger_rows, at

REAL_CHANGE_LEDGER_DOOR = True          # the script tests read the real ledger door (the suite stubs it unless a module asks)
LOSING = {MON: (2, 0, -30.0), TUE: (2, 0, -20.0), WED: (2, 1, 5.0), THU: (2, 0, -10.0), FRI: (2, 0, -10.0)}
FLOOR = "signal_desk_macd_cross_floor"


def _drive_day(day, own=(0, 0, 0.0), what_if=(0, 0, 0.0), raw=None):
    return rr.DayPractice("opening_drive", day, *own, *what_if, money=rr.DayMoney("opening_drive", day, *own, *what_if, **(raw or {})))


def _floor_verdict(money, rows):
    return money[next(r.change_id for r in rows if r.key == FLOOR)]


# ------------------------------------------------------------------------------------------------------ the window (V17, V18, V21, V22, V23, V28)
def test_a_tightening_step_got_a_money_verdict(tmp_path):
    """V17. Only a LOOSENING step is judged by money (the brief). A tightening step has its own verdict (`worse` or `worked`)."""
    change = _change(key="opening_drive_move_threshold", strategy="opening_drive", old=0.0015, new=0.00153, intent="tighter",
                     day=CHANGE_DAY)
    rows = _ledger_rows(tmp_path, change)
    practice = {("opening_drive", d): _drive_day(d, own=(1, 0, -10.0), raw=dict(own_raw_n=1, own_raw_net=-10.0)) for d in SESS}
    verdicts = rr.judge_changes(rows, practice, SESS, DAY)
    assert verdicts[rows[0].change_id].verdict == "worked", verdicts
    assert rr.judge_money(rows, practice, SESS, DAY, verdicts) == {}, "a tightening step has no money verdict"


def test_a_change_in_force_after_the_run_day_closed_the_money_window(tmp_path):
    """V18. The next change of the strategy closes the window only when it is in force on a session at or before the run's day. One that
    goes live tomorrow has not changed these sessions: the window is still open (`pending`)."""
    later = _change(key="signal_desk_mean_reversion_rsi_low", old=44.0, new=44.5, day="2026-11-18")          # live from Thu 19 Nov
    rows, _p, _s, _v, money = _story(tmp_path, {MON: (2, 0, -30.0), TUE: (2, 0, -30.0), WED: (2, 0, -30.0)}, judged=WED,
                                     changes=[_change(day=CHANGE_DAY), later])
    mv = _floor_verdict(money, rows)
    assert mv.verdict == "pending" and mv.window == (MON, TUE, WED), mv


def test_a_change_of_another_strategy_closed_the_money_window(tmp_path):
    """V21. The review writes up to one step a day for EACH strategy. A step of the drive does not change the desk's sessions."""
    other = _change(key="opening_drive_move_threshold", strategy="opening_drive", old=0.0015, new=0.0012, intent="looser",
                    day="2026-11-17")
    rows, _p, _s, _v, money = _story(tmp_path, LOSING, changes=[_change(day=CHANGE_DAY), other])
    mv = _floor_verdict(money, rows)
    assert mv.window == (MON, TUE, WED, THU, FRI) and mv.verdict == "money_lost", mv


def test_a_setting_written_but_never_live_closed_the_money_window(tmp_path):
    """V22. A `setting` row is in force from its `live` event (the bot's boot), not from `written`. A step that was written and never
    went live (the bot did not read it, or it was abandoned) changed no session."""
    _ledger_rows(tmp_path, _change(day=CHANGE_DAY))
    later = _change(key="signal_desk_mean_reversion_rsi_low", old=44.0, new=44.5, day="2026-11-17")
    rows = _ledger_rows(tmp_path, later, states=("planned", "written"))                     # written, never live
    practice = _practice(LOSING)
    verdicts = rr.judge_changes(rows, practice, SESS, DAY)
    mv = _floor_verdict(rr.judge_money(rows, practice, SESS, DAY, verdicts), rows)
    assert mv.window == (MON, TUE, WED, THU, FRI), mv


def test_degraded_sessions_were_counted_toward_the_five(tmp_path):
    """V23. A degraded session is skipped and NOT counted toward the five, wherever it falls. Counted, a degraded session after four
    clean ones leaves the window at four sessions and `pending` for ever."""
    per_day = {d: (2, 1, 10.0) for d in (MON, TUE, WED, THU, FRI, D(2026, 11, 23))}
    rows, _p, _s, _v, money = _story(tmp_path, per_day, degraded={FRI})
    mv = money[rows[0].change_id]
    assert mv.window == (MON, TUE, WED, THU, D(2026, 11, 23)) and mv.verdict == "money_ok", mv


def test_the_stored_money_event_dated_its_block_from_the_first_session(tmp_path):
    """V28. The ledger event's `session` is the window's LAST session: a `money_lost` block counts from it. Written as the first
    session, every later run reads a block that ends four sessions early."""
    rows, _p, _s, _v, money = _story(tmp_path, {MON: (2, 0, -30.0), TUE: (2, 0, -20.0), WED: (2, 0, -10.0), THU: (2, 0, -10.0),
                                                 FRI: (2, 0, -10.0)})
    mv = money[rows[0].change_id]
    assert mv.verdict == "money_lost" and mv.session == FRI
    assert mv.detail["session"] == FRI.isoformat() and mv.detail["window"] == [MON.isoformat(), FRI.isoformat()]


# ------------------------------------------------------------------------------------------------------ equal and zero (V31, V32, V35, V38)
def test_an_equal_net_per_trade_was_read_as_a_worse_tighten(tmp_path):
    """V31. The tighten verdict is `worse` only when the net per trade after it is BELOW the net before it. Equal is `worked`."""
    before = {d: ((1, 0, -10.0), (0, 0, 0.0)) for d in (D(2026, 11, 10), D(2026, 11, 11))}
    after = {d: ((1, 0, -10.0), (0, 0, 0.0)) for d in (MON, TUE)}
    assert _tighten_story(tmp_path, {**before, **after})[1].verdict == "worked"


def test_a_raw_net_of_exactly_zero_counted_as_profit():
    """V32. Exactly $0.00 is not in profit, in the raw rows either."""
    practice = {("opening_drive", d): _drive_day(d) for d in WINDOW}
    practice[("opening_drive", WINDOW[3])] = _drive_day(WINDOW[3], what_if=(1, 1, 10.0), raw=dict(what_if_raw_n=3, what_if_raw_net=0.0))
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    assert lock.in_profit is False and any("raw" in why for why in lock.failed), lock.failed


def test_a_sweep_net_of_exactly_zero_counted_as_profit():
    """V35. Exactly $0.00 is not in profit, in the independent windows either (the raw rows are above zero here)."""
    practice = {("opening_drive", d): _drive_day(d) for d in WINDOW}
    practice[("opening_drive", WINDOW[3])] = _drive_day(WINDOW[3], what_if=(1, 0, 0.0), raw=dict(what_if_raw_n=2, what_if_raw_net=5.0))
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    assert lock.in_profit is False and any("net +$0.00" in why for why in lock.failed), lock.failed


def _own(day, net):
    return rr.DayPractice("macd_rsi", day, 1, 0, net, 0, 0, 0.0,
                          money=rr.DayMoney("macd_rsi", day, 1, 0, net, 0, 0, 0.0, own_raw_n=1, own_raw_net=net))


def test_a_session_with_net_exactly_zero_counted_as_a_loss():
    """V38. A losing session has a net BELOW zero. A session at exactly $0.00 between two losses breaks the streak."""
    practice = {("macd_rsi", WINDOW[-3]): _own(WINDOW[-3], -10.0), ("macd_rsi", WINDOW[-2]): _own(WINDOW[-2], 0.0),
                ("macd_rsi", WINDOW[-1]): _own(WINDOW[-1], -10.0)}
    assert rr.losing_streak(practice, "macd_rsi", WINDOW) == []


# ------------------------------------------------------------------------------------------------------ the marker and the JSON (V41, V50, V56, V71)
def test_worst_group_added_own_and_what_if_rows():
    """V41. One basis a session: when a session has own rows, its what-if rows name no side."""
    own = prediction(at=at(DAY, 10, 0), rid=1, signal="macd_cross", risk_allowed=True, pnl=-5.0, hold_h=1.0, right="C",
                     resolution="LOSS")
    what_if = prediction(at=at(DAY, 12, 0), rid=2, signal="mean_reversion_below_bar", risk_allowed=False, refusing_rule="BELOW_SHADOW_BAR",
                         pnl=-50.0, hold_h=1.0, right="P", resolution="LOSS")
    assert rr.worst_group("signal_desk", [own, what_if]) == "macd_cross", "the own rows, not the bigger what-if loss"


def test_the_json_lock_of_an_unknown_sample_said_locked():
    """V50. An unknown money sample is no lock: the JSON says `locked` false (and `in_profit` null), never true."""
    practice = {("opening_drive", d): rr.DayPractice("opening_drive", d, 0, 0, 0.0, 2, 1, 9.0) for d in WINDOW}
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    figure = rec._lock_json(lock)
    assert lock.in_profit is None and figure["locked"] is False and figure["in_profit"] is None


def test_unrecorded_raw_rows_counted_as_profit():
    """V56. A basis whose raw rows were not recorded cannot be confirmed in profit: not in profit, and the line says why. (An older
    caller; unknown is not zero, and it is not a profit either.)"""
    practice = {("opening_drive", d): _drive_day(d) for d in WINDOW}
    practice[("opening_drive", WINDOW[3])] = _drive_day(WINDOW[3], what_if=(1, 1, 10.0))                 # raw rows not recorded (None)
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    assert lock.in_profit is False and any("not recorded" in why for why in lock.failed), lock.failed
    assert "raw rows not recorded" in rr.money_text(lock.sample)


def test_worst_group_counted_an_own_row_graded_by_the_old_window():
    """V71. A row graded by the old window names no side, for an OWN row as for a what-if row."""
    old = prediction(at=at(DAY, 10, 0), rid=1, signal="macd_rsi", risk_allowed=True, pnl=-80.0, hold_h=1.0, right="P",
                     resolution="LOSS")
    old = dataclasses.replace(old, exit_at=old.resolve_after - dt.timedelta(minutes=15))
    assert old.graded_before_hold_ended
    fresh = prediction(at=at(DAY, 13, 0), rid=2, signal="macd_rsi", risk_allowed=True, pnl=-5.0, hold_h=1.0, right="C",
                       resolution="LOSS")
    assert rr.worst_group("macd_rsi", [old, fresh]) == "C", "the row the old window graded names no side"


# ------------------------------------------------------------------------------------------------------ the script's wiring (V44, V45, V46, V47)
DEGRADED = frozenset({dt.date(2026, 11, 12)})


def _spy(monkeypatch):
    """What `scripts/daily_rule_review.py` hands to the review functions when a session is degraded. The functions are spied (and the
    real ones still run); the real script runs on the small ledger of the money script tests."""
    calls: dict = {}
    monkeypatch.setattr(rr, "degraded_session_days", lambda sessions, windows: set(DEGRADED))
    real = {name: getattr(rr, name) for name in ("judge_money", "profit_lock", "StepContext", "worst_group")}

    def judge_money(*args, **kwargs):
        calls["judge_money"] = kwargs.get("degraded_days")
        return real["judge_money"](*args, **kwargs)

    def profit_lock(*args, **kwargs):
        calls.setdefault("profit_lock", []).append(kwargs.get("degraded_days"))
        return real["profit_lock"](*args, **kwargs)

    def step_context(**kwargs):
        calls["ctx_degraded"] = kwargs.get("degraded_days")
        calls["ctx_money"] = kwargs.get("money")
        return real["StepContext"](**kwargs)

    def losing_streak(*args, **kwargs):
        return [FRI]                                                  # force the marker to be asked for

    def worst_group(*args, **kwargs):
        calls["worst_group_args"] = len(args)
        return real["worst_group"](*args, **kwargs)

    monkeypatch.setattr(rr, "judge_money", judge_money)
    monkeypatch.setattr(rr, "profit_lock", profit_lock)
    monkeypatch.setattr(rr, "StepContext", step_context)
    monkeypatch.setattr(rr, "losing_streak", losing_streak)
    monkeypatch.setattr(rr, "worst_group", worst_group)
    return calls


def _run_spied(drive, monkeypatch):  # noqa: F811
    _step_and_next_change(drive)
    calls = _spy(monkeypatch)
    assert _run(drive, SCRIPT_TUE) == 0
    return calls


def test_the_script_judged_the_money_window_without_the_degraded_days(drive, monkeypatch):  # noqa: F811
    """V44. The script hands the degraded days to `judge_money`: a degraded session is skipped and not counted toward the five."""
    assert set(_run_spied(drive, monkeypatch)["judge_money"]) == DEGRADED


def test_the_script_asked_the_losing_side_without_the_degraded_windows(drive, monkeypatch):  # noqa: F811
    """V45. The script hands the degraded windows to `worst_group` (the third argument): a degraded row names no side."""
    assert _run_spied(drive, monkeypatch)["worst_group_args"] == 3


def test_the_script_showed_a_lock_that_counted_the_degraded_sessions(drive, monkeypatch):  # noqa: F811
    """V46. The lock the day file shows (and the one inside `decide`) skips the degraded days, as the decision does."""
    calls = _run_spied(drive, monkeypatch)
    assert calls["profit_lock"] and all(set(days) == DEGRADED for days in calls["profit_lock"])


def test_the_decision_context_got_no_degraded_days_or_no_money_verdicts(drive, monkeypatch):  # noqa: F811
    """V47. `StepContext` carries the degraded days (the lock and the streak inside `decide` read them) and the money verdicts."""
    calls = _run_spied(drive, monkeypatch)
    assert set(calls["ctx_degraded"]) == DEGRADED and calls["ctx_money"] is not None
