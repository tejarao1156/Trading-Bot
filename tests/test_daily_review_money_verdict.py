"""The daily review judges a change by money too (22 Nov 2026).

His words (Eastern time, 22 Nov 2026, from the session transcript), 11:55:47: "you can check how market performed if that
st=rategy is working or not if working good else if not worked and you already made that change and it didnt work you can try in a
diffeent way."

The first verdict (`worked`, `no_effect`) says whether the strategy TRADED. It is written once and does not move. A second verdict,
`money_ok` or `money_lost`, is written once more, when its window closes: 5 clean sessions after the step went live, or until the next
change of the same strategy is in force, whichever is first. `money_lost` = the trades after it lost money AND did worse per trade
than before it (or nothing before). Equal per trade is not worse. A `money_lost` step blocks its key and direction for the 10-session look-back.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

from tbot.learning import change_ledger_door as door
from tbot.ops import change_ledger as ledger
from tbot.research import rule_review as rr
from tests.test_daily_review_fix_round import BAND, FLOOR, SETTINGS
from tests.test_daily_rule_review_rules import DAY, _change, _ctx, _ledger_rows, at

SESS = rr.sessions_back(DAY)                        # Tue 10 Nov to Mon 23 Nov 2026
CHANGE_DAY = "2026-11-13"                           # a Friday evening: live from Mon 16 Nov, 06:01
D = dt.date
MON, TUE, WED, THU, FRI = D(2026, 11, 16), D(2026, 11, 17), D(2026, 11, 18), D(2026, 11, 19), D(2026, 11, 20)
FLOOR_SETTINGS = {**SETTINGS, "signal_desk_macd_cross_floor": 0.214}


def _desk(day, n=0, wins=0, net=0.0):
    """A desk session whose what-if money is (n, wins, net) and whose first-verdict counts agree."""
    return rr.DayPractice("signal_desk", day, 0, 0, 0.0, n, wins, net,
                          money=rr.DayMoney("signal_desk", day, 0, 0, 0.0, n, wins, net))


def _practice(per_day, sessions=SESS):
    return {("signal_desk", d): _desk(d, *per_day.get(d, (0, 0, 0.0))) for d in sessions}


def _story(tmp_path, per_day, *, judged=DAY, degraded=(), changes=None):
    sessions = rr.sessions_back(judged)
    rows = _ledger_rows(tmp_path, *(changes or [_change(day=CHANGE_DAY)]))
    practice = _practice(per_day, sessions)
    verdicts = rr.judge_changes(rows, practice, sessions, judged, degraded_days=degraded)
    money = rr.judge_money(rows, practice, sessions, judged, verdicts, degraded_days=degraded)
    return rows, practice, sessions, verdicts, money


BEFORE_GOOD = {D(2026, 11, 10): (2, 2, 30.0), D(2026, 11, 11): (2, 1, 20.0), D(2026, 11, 12): (2, 1, 10.0),
               D(2026, 11, 13): (2, 1, 10.0)}                                 # n=8, +$70, +$8.75 a trade
LOSING_WEEK = {MON: (2, 0, -30.0), TUE: (2, 0, -20.0), WED: (2, 1, 5.0), THU: (2, 0, -10.0), FRI: (2, 0, -10.0)}   # n=10, -$65


# ------------------------------------------------------------------------------------------------------ loses money
def test_a_change_that_lost_money_was_called_worked(tmp_path):
    """The first verdict says `worked` (it traded). Its trades lost money and did worse than before: the money verdict says so."""
    rows, practice, _sessions, verdicts, money = _story(tmp_path, {**BEFORE_GOOD, **LOSING_WEEK})
    cid = rows[0].change_id
    assert verdicts[cid].verdict == "worked", "the first verdict is unchanged: it traded"
    mv = money[cid]
    assert mv.verdict == "money_lost" and mv.verdict in rr.MONEY_FAILED, mv
    assert mv.session == FRI and mv.window == (MON, TUE, WED, THU, FRI), "the window is the 5 clean sessions after it went live"
    assert (mv.detail["n_before"], mv.detail["n_after"]) == (8, 10)
    assert (mv.detail["net_before"], mv.detail["net_after"]) == (70.0, -65.0)
    assert mv.detail["trade_basis"] == "what-if" and mv.detail["fees"] == "before fees" and mv.detail["basis"] == "money"
    # the key and its direction are blocked, and another key is stepped instead
    ctx = _ctx(rows, verdicts, practice, settings=FLOOR_SETTINGS, money=money)
    out = rr.choose_step("signal_desk", [FLOOR, BAND], ctx)
    assert isinstance(out, rr.StepProposal) and out.key != "signal_desk_macd_cross_floor", out
    assert any("lost money" in s for s in out.skipped), out.skipped
    only = rr.choose_step("signal_desk", [FLOOR], ctx)
    assert isinstance(only, rr.NoStep) and any("lost money" in b for b in only.blocked)
    # the same story judged `money_ok` leaves the key free (the block is the money verdict, not the first one)
    ok = {rows[0].change_id: rr.MoneyVerdict(cid, "money_ok", "x", FRI, (MON,))}
    free = rr.choose_step("signal_desk", [FLOOR], _ctx(rows, verdicts, practice, settings=FLOOR_SETTINGS, money=ok))
    assert isinstance(free, rr.StepProposal) and free.key == "signal_desk_macd_cross_floor"


def test_a_money_lost_block_outlasted_the_look_back(tmp_path):
    """A block lasts the 10 sessions of the look-back, counted from the last session of the money window. It does not last for ever."""
    rows, _p, _s, verdicts, money = _story(tmp_path, {**BEFORE_GOOD, **LOSING_WEEK})
    inside = rr._failed_in_window(rows, verdicts, rr.sessions_back(DAY), money)
    assert ("signal_desk_macd_cross_floor", "looser") in inside
    later = rr.sessions_back(D(2026, 12, 8))
    assert later[0] > FRI
    assert ("signal_desk_macd_cross_floor", "looser") not in rr._failed_in_window(rows, verdicts, later, money)


def test_a_change_that_lost_less_than_before_was_called_failed(tmp_path):
    """Lost money, but less per trade than before it: the step did not cause the loss. `money_ok`."""
    before = {d: (1, 0, -20.0) for d in (D(2026, 11, 10), D(2026, 11, 11), D(2026, 11, 12), D(2026, 11, 13))}
    after = {d: (1, 0, -10.0) for d in (MON, TUE, WED, THU, FRI)}
    rows, _p, _s, _v, money = _story(tmp_path, {**before, **after})
    mv = money[rows[0].change_id]
    assert mv.verdict == "money_ok", mv
    assert (mv.detail["net_before"], mv.detail["net_after"]) == (-80.0, -50.0)


def test_a_loss_with_no_sample_before_was_judged_against_nothing(tmp_path):
    """No trade before: nothing to compare with. The loss alone decides."""
    rows, _p, _s, _v, money = _story(tmp_path, {MON: (2, 0, -20.0), TUE: (0, 0, 0.0), WED: (0, 0, 0.0)})
    mv = money[rows[0].change_id]
    assert mv.verdict == "money_lost" and mv.detail["n_before"] == 0
    assert "nothing before" in mv.note, mv.note


def test_a_zero_net_was_called_a_loss(tmp_path):
    rows, _p, _s, _v, money = _story(tmp_path, {MON: (2, 1, 0.0)})
    assert money[rows[0].change_id].verdict == "money_ok", "exactly $0.00 is not a loss"


def test_a_profit_after_a_worse_before_was_called_a_loss(tmp_path):
    before = {d: (1, 0, -50.0) for d in (D(2026, 11, 10), D(2026, 11, 11))}
    rows, _p, _s, _v, money = _story(tmp_path, {**before, MON: (2, 2, 20.0)})
    assert money[rows[0].change_id].verdict == "money_ok"


# ------------------------------------------------------------------------------------------------------ the window
def test_a_money_window_was_judged_before_it_closed(tmp_path):
    """Three clean sessions after it went live and no later change: the window is not closed. Nothing is judged."""
    rows, _p, _s, verdicts, money = _story(tmp_path, {MON: (2, 0, -30.0), TUE: (2, 0, -30.0), WED: (2, 0, -30.0)}, judged=WED)
    cid = rows[0].change_id
    assert verdicts[cid].verdict == "worked"
    assert money[cid].verdict == "pending" and "3 of 5" in money[cid].note, money[cid]
    assert money[cid].verdict not in rr.MONEY_TERMINAL


def test_a_money_window_ran_past_the_next_change_of_the_same_strategy(tmp_path):
    """The next change of the same strategy goes live on Wed 18 Nov. The window ends the day before: later losses are its own."""
    nxt = _change(key="signal_desk_mean_reversion_rsi_low", old=44.0, new=44.5, day="2026-11-17")
    per_day = {MON: (2, 1, 10.0), TUE: (2, 1, 10.0), WED: (2, 0, -40.0), THU: (2, 0, -40.0), FRI: (2, 0, -40.0)}
    rows, _p, _s, _v, money = _story(tmp_path, per_day, changes=[_change(day=CHANGE_DAY), nxt])
    mv = money[next(r.change_id for r in rows if r.key == "signal_desk_macd_cross_floor")]
    assert mv.window == (MON, TUE) and mv.verdict == "money_ok", mv
    assert mv.detail["n_after"] == 4 and mv.detail["net_after"] == 20.0
    assert "next change" in mv.note, mv.note


def test_a_money_window_ran_past_a_hand_change_of_the_same_strategy(tmp_path):
    """A `hand` row (found by the settings diff) is a change in force too. It is dated at the time the review wrote it."""
    rows = _ledger_rows(tmp_path, _change(day=CHANGE_DAY))
    hand = _change(key="signal_desk_mean_reversion_rsi_high", old=60.0, new=59.0, intent="looser", kind="hand", day="2026-11-16")
    rows = _ledger_rows(tmp_path, hand, states=("planned", "written"))
    per_day = {MON: (2, 1, 10.0), TUE: (2, 0, -90.0)}                       # Tuesday's loss belongs to the hand change
    practice = _practice(per_day)
    verdicts = rr.judge_changes(rows, practice, SESS, DAY)
    money = rr.judge_money(rows, practice, SESS, DAY, verdicts)
    mv = money[next(r.change_id for r in rows if r.kind == "setting")]
    assert mv.window == (MON,) and mv.verdict == "money_ok", mv
    assert hand["change_id"] not in money, "a hand change is never judged by money"


def test_a_degraded_session_counted_in_the_money_window(tmp_path):
    """A degraded session is skipped, said, and not counted toward the 5: the window reaches one session further."""
    per_day = {MON: (2, 1, 10.0), TUE: (2, 0, -100.0), WED: (2, 1, 10.0), THU: (2, 1, 10.0), FRI: (2, 1, 10.0), D(2026, 11, 23): (2, 1, 10.0)}
    rows, _p, _s, _v, money = _story(tmp_path, per_day, degraded={TUE})
    mv = money[rows[0].change_id]
    assert mv.window == (MON, WED, THU, FRI, D(2026, 11, 23)) and mv.verdict == "money_ok", mv
    assert mv.detail["skipped_degraded"] == [TUE.isoformat()] and "degraded" in mv.note
    counted = _story(tmp_path / "x", per_day)[4]
    assert counted[next(iter(counted))].verdict == "money_lost", "counted, the same data would have lost: the skip decides"


def test_a_money_window_older_than_the_look_back_was_judged(tmp_path):
    """A step whose first session is before the 10-session look-back is `expired`: not judged, no block."""
    change = _change(day="2026-11-05")                                       # live Fri 6 Nov; the look-back starts Tue 10 Nov
    rows = _ledger_rows(tmp_path, change)
    cid = rows[0].change_id
    ledger.append_event(tmp_path, cid, "verdict", at(D(2026, 11, 9), 17, 20),
                        {"verdict": "worked", "note": "it traded on 2026-11-06 (what-if)", "n_before": 0, "n_after": 4,
                         "session": "2026-11-06"})
    rows = list(door.read_ledger(tmp_path).rows)
    practice = _practice({d: (2, 0, -50.0) for d in SESS})
    verdicts = rr.judge_changes(rows, practice, SESS, DAY)
    money = rr.judge_money(rows, practice, SESS, DAY, verdicts)
    assert verdicts[cid].verdict == "worked" and verdicts[cid].session == D(2026, 11, 6)
    assert money[cid].verdict == "expired" and money[cid].verdict not in rr.MONEY_TERMINAL
    assert rr._failed_in_window(rows, verdicts, SESS, money) == set(), "no block"


def test_an_old_ledger_row_with_no_money_event_was_read_as_money_ok(tmp_path):
    """A row written before this build has a `worked` verdict and no money event. It is never `money_ok` unless the window closed,
    held a trade on the money basis, and did not lose."""
    # (a) the window is not closed
    rows, _p, _s, _v, money = _story(tmp_path / "a", {MON: (2, 2, 40.0)}, judged=TUE)
    assert money[rows[0].change_id].verdict == "pending"
    # (b) the window is closed, but the strategy's first-verdict counts came from the mirror: no plain trade, no money verdict
    mirror_only = {("signal_desk", d): rr.DayPractice("signal_desk", d, 0, 0, 0.0, 2, 1, 9.0,
                                                       money=rr.DayMoney("signal_desk", d, 0, 0, 0.0, 0, 0, 0.0, mirror_n=2,
                                                                         mirror_net=9.0))
                   for d in SESS}
    rows = _ledger_rows(tmp_path / "b", _change(day=CHANGE_DAY))
    verdicts = rr.judge_changes(rows, mirror_only, SESS, DAY)
    money = rr.judge_money(rows, mirror_only, SESS, DAY, verdicts)
    assert verdicts[rows[0].change_id].verdict == "worked"
    assert money[rows[0].change_id].verdict == "insufficient", "closed, and no trade on the money basis"
    assert "insufficient" not in rr.MONEY_TERMINAL and rr._failed_in_window(rows, verdicts, SESS, money) == set()
    # (c) a step that did not trade has no money verdict at all
    rows = _ledger_rows(tmp_path / "c", _change(day=CHANGE_DAY))
    none = _practice({})
    verdicts = rr.judge_changes(rows, none, SESS, DAY)
    assert verdicts[rows[0].change_id].verdict == "no_effect"
    assert rr.judge_money(rows, none, SESS, DAY, verdicts) == {}
    # (d) a stored money verdict is the one that stands, whatever the data now say
    rows = _ledger_rows(tmp_path / "d", _change(day=CHANGE_DAY))
    cid = rows[0].change_id
    ledger.append_event(tmp_path / "d", cid, "verdict", at(D(2026, 11, 23), 17, 20),
                        {"verdict": "money_lost", "basis": "money", "note": "stored", "session": "2026-11-20", "n_before": 0, "n_after": 3})
    rows = list(door.read_ledger(tmp_path / "d").rows)
    verdicts = rr.judge_changes(rows, _practice({MON: (2, 2, 99.0)}), SESS, DAY)
    stored = rr.judge_money(rows, _practice({MON: (2, 2, 99.0)}), SESS, DAY, verdicts)[cid]
    assert stored.verdict == "money_lost" and stored.stored and stored.session == FRI and stored.note == "stored"


def test_a_pending_money_window_blocked_the_step_that_corrects_it(tmp_path):
    """While the money of a step is pending, a second LOOSER step on its key waits. The TIGHTER direction stays free: rule 6 fires
    only on the day a streak completes, and the key it must tighten is the one the step just loosened."""
    rows, practice, _s, verdicts, money = _story(tmp_path, {MON: (2, 0, -30.0)}, judged=TUE)
    cid = rows[0].change_id
    assert money[cid].verdict == "pending"
    ctx = _ctx(rows, verdicts, practice, settings=FLOOR_SETTINGS, money=money)
    looser = rr.choose_step("signal_desk", [FLOOR], ctx)
    assert isinstance(looser, rr.NoStep) and any("money" in b and "not judged yet" in b for b in looser.blocked), looser
    streak = [D(2026, 11, 18), D(2026, 11, 19), D(2026, 11, 20)]
    tighter = rr.choose_tighten("signal_desk", streak, "macd_cross", ctx)
    assert isinstance(tighter, rr.StepProposal) and tighter.intent == "tighter" and tighter.key == "signal_desk_macd_cross_floor", tighter
    other_key = rr.choose_step("signal_desk", [BAND], ctx)
    assert isinstance(other_key, rr.StepProposal), "a different key may still be loosened"


# ------------------------------------------------------------------------------------------------------ the tightening verdict
def _tighten_story(tmp_path, per_day):
    change = _change(key="opening_drive_move_threshold", strategy="opening_drive", old=0.0015, new=0.00153, intent="tighter",
                     day=CHANGE_DAY)
    rows = _ledger_rows(tmp_path, change)
    practice = {}
    for d in SESS:
        own, what_if = per_day.get(d, ((0, 0, 0.0), (0, 0, 0.0)))
        practice[("opening_drive", d)] = rr.DayPractice(
            "opening_drive", d, *own, *what_if,
            money=rr.DayMoney("opening_drive", d, *own, *what_if))
    return rows, rr.judge_changes(rows, practice, SESS, DAY)[rows[0].change_id]


def test_a_tightening_verdict_blended_own_and_what_if_rows(tmp_path):
    """Own trades before the step and what-if rows after it were one number. The money sample takes the after side's basis for both."""
    per_day = {d: ((2, 2, 10.0), (0, 0, 0.0)) for d in (D(2026, 11, 10), D(2026, 11, 11))}            # own, before
    per_day |= {d: ((0, 0, 0.0), (2, 0, -30.0)) for d in (MON, TUE, WED)}                           # what-if only, after
    verdict = _tighten_story(tmp_path, per_day)[1]
    assert verdict.verdict == "insufficient", "no what-if trade before: it is not compared with own trades"
    assert "what-if" in verdict.note and "no trade before" in verdict.note, verdict.note
    assert (verdict.n_before, verdict.n_after) == (0, 6)


def test_a_tightening_verdict_on_one_basis_says_it(tmp_path):
    before = {d: ((0, 0, 0.0), (2, 2, 20.0)) for d in (D(2026, 11, 10), D(2026, 11, 11))}            # what-if, +$10 a trade
    after = {d: ((0, 0, 0.0), (2, 0, -60.0)) for d in (MON, TUE)}                                     # what-if, -$30 a trade
    verdict = _tighten_story(tmp_path, {**before, **after})[1]
    assert verdict.verdict == "worse"
    for words in ("what-if", "before fees", "n=4", "-30.00", "+10.00", "noisy"):
        assert words in verdict.note, (words, verdict.note)
    better = {d: ((0, 0, 0.0), (2, 2, 40.0)) for d in (MON, TUE)}                                    # +$20 a trade
    assert _tighten_story(tmp_path / "b", {**before, **better})[1].verdict == "worked"


def test_a_tightening_verdict_with_no_money_record_was_read_as_zero(tmp_path):
    """A `DayPractice` built with no money record (an older caller) has an unknown sample. Unknown is not zero: `insufficient`."""
    change = _change(key="opening_drive_move_threshold", strategy="opening_drive", old=0.0015, new=0.00153, intent="tighter",
                     day=CHANGE_DAY)
    rows = _ledger_rows(tmp_path, change)
    practice = {("opening_drive", d): rr.DayPractice("opening_drive", d, 0, 0, 0.0, 2, 0, -20.0) for d in SESS}
    verdict = rr.judge_changes(rows, practice, SESS, DAY)[rows[0].change_id]
    assert verdict.verdict == "insufficient" and "not computed" in verdict.note, verdict


# ------------------------------------------------------------------------------------------------------ fix round 1 (review of 22 Nov 2026)
def test_an_equal_loss_per_trade_was_called_worse_than_before(tmp_path):
    """N-1 and F-4 (mutant J). The operator was told "did worse than before". An equal loss per trade is not worse: `money_ok`.
    A slightly bigger loss per trade is."""
    before = {d: (1, 0, -10.0) for d in (D(2026, 11, 10), D(2026, 11, 11))}
    equal = {d: (2, 0, -20.0) for d in (MON, TUE, WED)}
    rows, _p, _s, _v, money = _story(tmp_path / "equal", {**before, **equal})
    mv = money[rows[0].change_id]
    assert mv.verdict == "money_ok", mv
    assert mv.detail["net_before"] / mv.detail["n_before"] == mv.detail["net_after"] / mv.detail["n_after"] == -10.0
    worse = {d: (2, 0, -20.2) for d in (MON, TUE, WED)}
    rows, _p, _s, _v, money = _story(tmp_path / "worse", {**before, **worse})
    assert money[rows[0].change_id].verdict == "money_lost"


def test_two_changes_live_at_once_were_each_judged_alone(tmp_path):
    """F-4 (mutant B). Two steps of one strategy that go live at the same boot cannot be told apart: each is the "next change" of
    the other, the window of each is empty and the verdict is `insufficient`: nothing is written and no key is held."""
    other = _change(key="signal_desk_mean_reversion_rsi_low", old=44.0, new=44.5, day=CHANGE_DAY)
    per_day = {d: (2, 0, -30.0) for d in (MON, TUE, WED, THU, FRI)}
    _rows, _p, _s, verdicts, money = _story(tmp_path, per_day, changes=[_change(day=CHANGE_DAY), other])
    assert {v.verdict for v in verdicts.values()} == {"worked"}
    assert len(money) == 2
    for mv in money.values():
        assert mv.verdict == "insufficient" and mv.window == (), mv
    assert not any(mv.verdict in rr.MONEY_TERMINAL for mv in money.values())


def test_a_second_money_event_replaced_the_first(tmp_path):
    """F-4 (mutant L). A money verdict is written once and the FIRST stands. A ledger that holds two money events (a hand edit, a
    second writer) is read by the first."""
    rows = _ledger_rows(tmp_path, _change(day=CHANGE_DAY))
    cid = rows[0].change_id
    for word, when in (("money_ok", at(D(2026, 11, 23), 17, 20)), ("money_lost", at(D(2026, 11, 24), 17, 20))):
        ledger.append_event(tmp_path, cid, "verdict", when,
                            {"verdict": word, "basis": "money", "note": f"the {word} event", "session": "2026-11-20",
                             "n_before": 0, "n_after": 3})
    rows = list(door.read_ledger(tmp_path).rows)
    stored = rr._stored_money(rows[0])
    assert stored is not None and stored.verdict == "money_ok" and stored.note == "the money_ok event"
    verdicts = rr.judge_changes(rows, _practice({MON: (2, 2, 99.0)}), SESS, DAY)
    assert rr.judge_money(rows, _practice({MON: (2, 2, 99.0)}), SESS, DAY, verdicts)[cid].verdict == "money_ok"


def test_a_step_with_no_session_before_it_was_judged_against_nothing(tmp_path):
    """N-5. When the look-back holds no session before the step, "the before side" is not "no trade": it is unknown. The loss alone
    does not decide: `insufficient`, nothing written. (With sessions before it and no trade there, the loss alone still decides.)"""
    sessions = [d for d in SESS if d >= MON]
    rows = _ledger_rows(tmp_path, _change(day=CHANGE_DAY))
    practice = _practice({d: (2, 0, -30.0) for d in sessions}, sessions)
    verdicts = rr.judge_changes(rows, practice, sessions, DAY)
    assert verdicts[rows[0].change_id].verdict == "worked" and verdicts[rows[0].change_id].session == MON == sessions[0]
    mv = rr.judge_money(rows, practice, sessions, DAY, verdicts)[rows[0].change_id]
    assert mv.verdict == "insufficient" and "no session of the look-back before it" in mv.note, mv
