"""W3-REVIEW fix round (22 Nov 2026): the decision logic of the daily review, one test per mistake the adversarial review found.

The operator's rules as recorded in `docs/BUILD-STATUS.md` (21 Nov 2026, ET): 19:23:24 "last 10 days trades and what all changes
you made ... which didn't work, so you shouldn't be writing the same thing ... a different one"; 19:40:04 "every day check if
traded or not if not change rules", then: no practice trade -> the next day one rule is loosened one step; "still no trade the next
day -> that change is marked did not work, kept, and a DIFFERENT rule is loosened"; "never a step tried and failed in the last 10
trading days"; 19:44:20 "Not stopping it": 3 losing days is a trigger to change parameters, "a step aimed at the losses, never a
failed step from the last 10 days".

The review (`REVIEW.md`, branch head `52d24ee5`) proved with probe scripts that three of these rules did not hold. Each test below
fails on that head and passes with the fix.
"""
from __future__ import annotations

import datetime as dt

from tbot.learning import change_ledger_door as door
from tbot.ops import change_ledger as ledger
from tbot.research import rule_review as rr
from tests.test_daily_rule_review_rules import DAY, LIVE, WINDOW, _change, _ctx, _ledger_rows, at

TWO_KEYS = ("signal_desk_mean_reversion_rsi_low", "signal_desk_mean_reversion_rsi_high")
BAND = rr.Condition("desk.mean_reversion_rsi_band", "RSI band", 40, TWO_KEYS, {k: 3 for k in TWO_KEYS})
FLOOR = rr.Condition("desk.below_act_bar", "views under the bar", 300, ("signal_desk_macd_cross_floor",),
                     {"signal_desk_macd_cross_floor": 3})
SETTINGS = {**LIVE, "signal_desk_mean_reversion_rsi_low": 44.5, "signal_desk_mean_reversion_rsi_high": 60.0}


def _none(strategy, days):
    return {(strategy, d): rr.DayPractice(strategy, d, 0, 0, 0.0, 0, 0, 0.0) for d in days}


def _lost(strategy, day, net=-10.0):
    """One own trade that lost. It carries its money record: since fix round 1 of the money build (22 Nov 2026) the losing streak
    reads the money sample, and a `DayPractice` with no money record is unknown, not a loss."""
    return rr.DayPractice(strategy, day, 1, 0, net, 0, 0, 0.0,
                          money=rr.DayMoney(strategy, day, 1, 0, net, 0, 0, 0.0, own_raw_n=1, own_raw_net=net))


# ------------------------------------------------------------------------------------------------------ B1
def test_a_live_step_not_yet_judged_was_stepped_again(tmp_path):
    """B1, second half: a step that is live but whose first full session is not judged yet must not be stepped again on the SAME
    key. A DIFFERENT rule may still be loosened that day (his 19:40:04 words: "a DIFFERENT rule is loosened")."""
    rows = _ledger_rows(tmp_path, _change(key=TWO_KEYS[0], old=44.0, new=44.5))
    pending = {rows[0].change_id: rr.Verdict(rows[0].change_id, "pending", "the first full session after it is not judged yet")}
    out = rr.choose_step("signal_desk", [BAND], _ctx(rows, pending, settings=SETTINGS))
    assert isinstance(out, rr.StepProposal) and out.key == TWO_KEYS[1], "a different key of the same condition is stepped"
    assert any("not judged yet" in b for b in out.skipped), out.skipped
    only = rr.Condition("desk.mean_reversion_rsi_band", "RSI band", 40, (TWO_KEYS[0],), {TWO_KEYS[0]: 3})
    held = rr.choose_step("signal_desk", [only], _ctx(rows, pending, settings=SETTINGS))
    assert isinstance(held, rr.NoStep) and any("not judged yet" in b for b in held.blocked)
    # a live step that is judged (worked) does not hold its key
    worked = {rows[0].change_id: rr.Verdict(rows[0].change_id, "worked", "it traded")}
    again = rr.choose_step("signal_desk", [only], _ctx(rows, worked, settings=SETTINGS))
    assert isinstance(again, rr.StepProposal) and again.key == TWO_KEYS[0]


def test_a_live_step_with_too_little_evidence_was_stepped_again(tmp_path):
    """A tightening step judged `insufficient` (no trade on one side yet) is not judged either: its key waits."""
    rows = _ledger_rows(tmp_path, _change(key=TWO_KEYS[1], old=60.0, new=59.5, intent="tighter"))
    thin = {rows[0].change_id: rr.Verdict(rows[0].change_id, "insufficient", "n before 0, n after 0")}
    only = rr.Condition("desk.mean_reversion_rsi_band", "RSI band", 40, (TWO_KEYS[1],), {})
    out = rr.choose_step("signal_desk", [only], _ctx(rows, thin, settings={**SETTINGS, TWO_KEYS[1]: 59.5}))
    assert isinstance(out, rr.NoStep) and any("not judged yet" in b for b in out.blocked)


# ------------------------------------------------------------------------------------------------------ B2
def test_a_failed_tighten_was_proposed_again(tmp_path):
    """B2: the step aimed at the losses is also "never a failed step from the last 10 days"."""
    rows = _ledger_rows(tmp_path, _change(key="opening_drive_move_threshold", strategy="opening_drive", old=0.0015, new=0.00165,
                                          intent="tighter", day="2026-11-17"))
    failed = {rows[0].change_id: rr.Verdict(rows[0].change_id, "worse", "net per trade fell", session=dt.date(2026, 11, 18))}
    days = WINDOW[-3:]
    practice = {("opening_drive", d): _lost("opening_drive", d) for d in days}
    today = practice[("opening_drive", DAY)]
    settings = {**LIVE, "opening_drive_move_threshold": 0.0015}
    out = rr.decide("opening_drive", today=today, conditions=[], ctx=_ctx(rows, failed, practice=practice, settings=settings), marker="*")
    assert isinstance(out, rr.NoStep) and any("did not work" in b for b in out.blocked), out
    ok = {rows[0].change_id: rr.Verdict(rows[0].change_id, "worked", "net per trade rose")}
    fine = rr.decide("opening_drive", today=today, conditions=[], ctx=_ctx(rows, ok, practice=practice, settings=settings), marker="*")
    assert isinstance(fine, rr.StepProposal) and fine.intent == "tighter" and fine.new > fine.old


def test_the_day_the_losing_streak_is_completed_still_gets_the_step_aimed_at_the_losses():
    days = WINDOW[-3:]
    practice = {("macd_rsi", d): _lost("macd_rsi", d) for d in days}
    settings = {**LIVE, "macd_rsi_rsi_high": 60.0}
    out = rr.decide("macd_rsi", today=practice[("macd_rsi", DAY)], conditions=[], ctx=_ctx(practice=practice, settings=settings),
                    marker="P")
    assert isinstance(out, rr.StepProposal) and out.intent == "tighter" and out.key == "macd_rsi_rsi_high"


def test_a_no_trade_day_after_a_streak_was_tightened_again():
    """B2: once the last three TRADED sessions lost, every later no-trade day tightened again until they left the window. His rule
    for a day with no practice trade is: loosen one step (a different rule); it never tightens."""
    lost = WINDOW[-6:-3]
    practice = {("opening_drive", d): _lost("opening_drive", d) for d in lost}
    practice.update(_none("opening_drive", WINDOW[-3:]))               # no trade on the three days since
    today = practice[("opening_drive", DAY)]
    cond = rr.Condition("drive.move_inside_threshold", "the move stayed inside the trigger", 60,
                        ("opening_drive_move_threshold",), {"opening_drive_move_threshold": 3})
    assert rr.losing_streak(practice, "opening_drive", WINDOW) == lost, "the streak itself is still there"
    out = rr.decide("opening_drive", today=today, conditions=[cond], ctx=_ctx(practice=practice), marker="*")
    assert isinstance(out, rr.StepProposal) and out.intent == "looser" and out.new < out.old, out
    bare = rr.decide("opening_drive", today=today, conditions=[], ctx=_ctx(practice=practice), marker="*")
    assert not (isinstance(bare, rr.StepProposal) and bare.intent == "tighter"), "a no-trade day never tightens"


# ------------------------------------------------------------------------------------------------------ B3
def test_a_change_older_than_the_window_was_judged_on_the_window_start(tmp_path):
    """B3: a step that went live on 4 Nov, judged on 23 Nov, had its "first full session" taken from the window's first day (10 Nov):
    `no_effect` for a step that had worked, and the block on its key lasted for ever."""
    rows = _ledger_rows(tmp_path, _change(day="2026-11-03"))
    sessions = rr.sessions_back(DAY)
    verdict = rr.judge_changes(rows, _none("signal_desk", sessions), sessions, DAY)[rows[0].change_id]
    assert verdict.verdict == "expired" and verdict.verdict not in rr.FAILED, verdict
    assert "look-back" in verdict.note
    out = rr.choose_step("signal_desk", [FLOOR], _ctx(rows, {rows[0].change_id: verdict}))
    assert isinstance(out, rr.StepProposal), "an expired step does not block its key"


def test_a_second_verdict_contradicted_the_first(tmp_path):
    """B3: a verdict is written once, from the sessions after the change, and kept."""
    rows = _ledger_rows(tmp_path, _change(day="2026-11-20"))
    cid = rows[0].change_id
    ledger.append_event(tmp_path, cid, "verdict", at(DAY, 17, 20),
                        {"verdict": "worked", "note": "it traded on 2026-11-23", "session": "2026-11-23", "n_before": 0, "n_after": 1})
    rows = list(door.read_ledger(tmp_path).rows)
    sessions = rr.sessions_back(dt.date(2026, 12, 8))
    later = rr.judge_changes(rows, _none("signal_desk", sessions), sessions, dt.date(2026, 12, 8))[cid]
    assert later.verdict == "worked" and later.session == dt.date(2026, 11, 23), "the stored verdict stands"
    ledger.append_event(tmp_path, cid, "verdict", at(DAY, 17, 21), {"verdict": "no_effect", "note": "x", "session": "2026-11-24"})
    rows = list(door.read_ledger(tmp_path).rows)
    first_wins = rr.judge_changes(rows, _none("signal_desk", sessions), sessions, dt.date(2026, 12, 8))[cid]
    assert first_wins.verdict == "worked", "the FIRST terminal verdict stands"


def test_a_failed_block_lasted_for_ever(tmp_path):
    """B3: a "did not work" block lasts the 10 sessions of his rule, not for ever."""
    rows = _ledger_rows(tmp_path, _change(day="2026-11-04"))
    cid = rows[0].change_id
    old = {cid: rr.Verdict(cid, "no_effect", "still no trade", session=dt.date(2026, 11, 5))}
    assert dt.date(2026, 11, 5) < WINDOW[0]
    assert isinstance(rr.choose_step("signal_desk", [FLOOR], _ctx(rows, old)), rr.StepProposal)
    recent = {cid: rr.Verdict(cid, "no_effect", "still no trade", session=WINDOW[-2])}
    blocked = rr.choose_step("signal_desk", [FLOOR], _ctx(rows, recent))
    assert isinstance(blocked, rr.NoStep) and any("did not work" in b for b in blocked.blocked)


def test_a_reversed_step_was_not_a_failed_step_for_ever(tmp_path):
    rows = _ledger_rows(tmp_path, _change(day="2026-11-04"))
    ledger.append_event(tmp_path, rows[0].change_id, "reversed", at(dt.date(2026, 11, 5), 9, 0), {"by": "hand"})
    rows = list(door.read_ledger(tmp_path).rows)
    verdict = rr.judge_changes(rows, {}, WINDOW, DAY)[rows[0].change_id]
    assert verdict.verdict == "reversed" and verdict.session == dt.date(2026, 11, 5)
    assert isinstance(rr.choose_step("signal_desk", [FLOOR], _ctx(rows, {rows[0].change_id: verdict})), rr.StepProposal)


# ------------------------------------------------------------------------------------------------------ S4
def test_a_degraded_first_session_was_called_no_effect(tmp_path):
    """S4: a session whose rows all fell in degraded windows is not a "no trade" day (CLAUDE.md section 5: degraded periods are
    excluded). The step waits for the first full session."""
    rows = _ledger_rows(tmp_path, _change(day="2026-11-20"))                  # live Mon 23 Nov 06:01
    cid = rows[0].change_id
    nxt = rr.next_session_after(DAY).date                                       # Tue 24 Nov
    sessions = rr.sessions_back(nxt)
    practice = _none("signal_desk", sessions)
    practice[("signal_desk", DAY)] = rr.DayPractice("signal_desk", DAY, 0, 0, 0.0, 0, 0, 0.0, excluded_rows=4)
    waits = rr.judge_changes(rows, practice, sessions, DAY)[cid]
    assert waits.verdict == "pending" and "full session" in waits.note, waits
    judged = rr.judge_changes(rows, practice, sessions, nxt)[cid]
    assert judged.verdict == "no_effect" and judged.session == nxt, "judged on the first FULL session"
    flagged = rr.judge_changes(rows, _none("signal_desk", sessions), sessions, DAY, degraded_days={DAY})[cid]
    assert flagged.verdict == "pending", "a session the caller marked degraded is not judged either"
    traded = dict(practice)
    traded[("signal_desk", DAY)] = rr.DayPractice("signal_desk", DAY, 0, 0, 0.0, 2, 1, 3.0, excluded_rows=4)
    assert rr.judge_changes(rows, traded, sessions, DAY)[cid].verdict == "worked", "a degraded day that traded still counts"


def test_a_session_with_most_of_its_minutes_in_a_degraded_window_was_not_marked():
    class Window:
        def __init__(self, start, end):
            self.start, self.end = start, end

        def covers(self, stamp):
            return self.start <= stamp < self.end

    from tbot.market_calendar import session_for

    day = DAY
    session = session_for(day)
    half_plus = Window(session.open, session.open + dt.timedelta(minutes=250))
    small = Window(session.open, session.open + dt.timedelta(minutes=60))
    assert rr.degraded_session_days([day], [half_plus]) == {day}
    assert rr.degraded_session_days([day], [small]) == set()
    assert rr.degraded_session_days([day], []) == set()


# ------------------------------------------------------------------------------------------------------ S3
def _named(**over):
    """The 44.3 of his line 12: a change he decided by name (the seed carries `named_by_him`)."""
    return {**_change(key="macd_rsi_rsi_low", strategy="macd_rsi", old=45.0, new=44.3, intent="tighter", kind="retro",
                      day="2026-11-21", cid="seed-44-3"), "evidence": {"label": "O", "seed": True, "named_by_him": True}, **over}


def test_a_value_he_named_was_unprotected_after_ten_sessions(tmp_path):
    """S3 (a): "never reversed" means never, for a change he decided BY NAME. His 44.3 of 21 Nov was unprotected from about 7 Dec, when
    its ledger row left the window, because any row of the key switched off the unbounded `ACKNOWLEDGED_SHADOW_ROWS` protection."""
    ledger.append_change(tmp_path, _named())
    rows = list(door.read_ledger(tmp_path).rows)
    late = dt.date(2026, 12, 9)
    window = rr.sessions_back(late)
    assert rr.protected_by_hand("macd_rsi_rsi_low", rows, LIVE, now_day=late, window=window) == {"looser"}
    assert rr.protected_by_hand("macd_rsi_rsi_low", rows, LIVE, now_day=dt.date(2027, 3, 1), window=window) == {"looser"}


def test_a_trial_setting_was_protected_for_ever(tmp_path):
    """The coordinator's reading (22 Nov 2026, option B): the 18 Nov lenient trial rows are meant to be tuned daily. They get the
    10-session window; once out of it they are neither blocked nor brought back by the `ACKNOWLEDGED_SHADOW_ROWS` fallback."""
    ledger.append_change(tmp_path, _change(key="signal_desk_mean_reversion_rsi_low", old=30.0, new=45.0, intent="looser", kind="retro",
                                           day="2026-11-18", cid="seed-trial"))
    rows = list(door.read_ledger(tmp_path).rows)
    key = "signal_desk_mean_reversion_rsi_low"
    assert rr.protected_by_hand(key, rows, LIVE, now_day=DAY, window=WINDOW) == {"tighter"}, "inside the window: his direction is kept"
    late = dt.date(2026, 12, 9)
    assert rr.protected_by_hand(key, rows, LIVE, now_day=late, window=rr.sessions_back(late)) == set(), "out of the window: tuned daily"
    assert rr.protected_by_hand(key, [], LIVE, now_day=late, window=rr.sessions_back(late)) == {"looser", "tighter"}, \
        "no ledger row at all: the dated value in `ACKNOWLEDGED_SHADOW_ROWS` is still his, direction unknown"
    # the one constant turns the reading back to option A
    rr.TRIAL_ROWS_PROTECTED_FOR_EVER = True
    try:
        assert rr.protected_by_hand(key, rows, LIVE, now_day=late, window=rr.sessions_back(late)) == {"tighter"}
    finally:
        rr.TRIAL_ROWS_PROTECTED_FOR_EVER = False


def test_the_seeds_name_only_the_forty_four_three_as_his_decision():
    named = [s["change_id"] for s in rr.SEED_CHANGES if s["evidence"]["named_by_him"] is True]
    assert named == ["seed-2026-11-21-macd_rsi_rsi_low"], named


def test_the_latest_hand_change_decides_the_protected_direction(tmp_path):
    """His last word on a key stands: a later change the other way moves the block with it."""
    ledger.append_change(tmp_path, _change(key="macd_rsi_rsi_low", strategy="macd_rsi", old=30.0, new=45.0, intent="looser",
                                           kind="retro", day="2026-11-18", cid="seed-a"))
    ledger.append_change(tmp_path, _named(change_id="seed-b"))
    rows = list(door.read_ledger(tmp_path).rows)
    late = dt.date(2026, 12, 9)
    assert rr.protected_by_hand("macd_rsi_rsi_low", rows, LIVE, now_day=late, window=rr.sessions_back(late)) == {"looser"}
    assert rr.protected_by_hand("macd_rsi_rsi_low", rows, LIVE, now_day=dt.date(2026, 11, 19),
                                window=rr.sessions_back(dt.date(2026, 11, 19))) == {"tighter"}


def _step_then_rollback(tmp_path):
    ledger.append_change(tmp_path, _change(old=0.0, new=0.2, kind="retro", day="2026-11-19", cid="seed-floor"))
    ledger.append_event(tmp_path, "seed-floor", "planned", at(dt.date(2026, 11, 19), 6, 17))
    ledger.append_event(tmp_path, "seed-floor", "written", at(dt.date(2026, 11, 19), 6, 17))
    rows = _ledger_rows(tmp_path, _change(old=0.2, new=0.214, day="2026-11-20"))
    return rows


def test_a_hand_rollback_to_an_old_ledger_value_was_not_seen(tmp_path):
    """S3 (b): he runs a step's own `rollback` text (0.214 back to 0.2). 0.2 is a value an older ledger row (the 19 Nov seed) once
    wrote, so the diff called it documented, wrote no `hand` row, kept the stepped change `live` and never blocked the looser
    direction he turned away from."""
    rows = _step_then_rollback(tmp_path)
    previous = {"signal_desk_macd_cross_floor": 0.214}
    found = rr.detect_hand_changes(previous, {"signal_desk_macd_cross_floor": 0.2}, rows, day=dt.date(2026, 11, 24),
                                   at=at(dt.date(2026, 11, 24), 17, 20))
    assert [(c["key"], c["old"], c["new"], c["intent"]) for c in found] == [("signal_desk_macd_cross_floor", 0.214, 0.2, "tighter")]
    step = next(r for r in rows if r.change_id != "seed-floor")
    assert rr.reversals_by_hand(rows, found[0]) == [(step.change_id, found[0]["change_id"])]
    # and a value the LATEST ledger row wrote is still documented
    assert rr.detect_hand_changes({"signal_desk_macd_cross_floor": 0.2}, {"signal_desk_macd_cross_floor": 0.214}, rows,
                                  day=dt.date(2026, 11, 24), at=at(dt.date(2026, 11, 24), 17, 20)) == []


def test_a_rollback_by_hand_left_the_stepped_change_live(tmp_path):
    """S3 (b): the `reversed` verdict was dead code: nothing ever wrote the event. After his rollback the stepped change is
    `reversed` (a failed step, blocked for its window) and his hand row blocks the looser direction for ever."""
    rows = _step_then_rollback(tmp_path)
    step = next(r for r in rows if r.change_id != "seed-floor")
    found = rr.detect_hand_changes({"signal_desk_macd_cross_floor": 0.214}, {"signal_desk_macd_cross_floor": 0.2}, rows,
                                   day=dt.date(2026, 11, 24), at=at(dt.date(2026, 11, 24), 17, 20))[0]
    assert rr.reversals_by_hand(rows, found) == [(step.change_id, found["change_id"])]
    ledger.append_change(tmp_path, found)
    ledger.append_event(tmp_path, found["change_id"], "planned", at(dt.date(2026, 11, 24), 17, 20))
    ledger.append_event(tmp_path, found["change_id"], "written", at(dt.date(2026, 11, 24), 17, 20))
    ledger.append_event(tmp_path, step.change_id, "reversed", at(dt.date(2026, 11, 24), 17, 20), {"by": found["change_id"]})
    rows = list(door.read_ledger(tmp_path).rows)
    day = dt.date(2026, 11, 24)
    verdicts = rr.judge_changes(rows, {}, rr.sessions_back(day), day)
    assert verdicts[step.change_id].verdict == "reversed"
    assert rr.protected_by_hand("signal_desk_macd_cross_floor", rows, {**LIVE, "signal_desk_macd_cross_floor": 0.2}, now_day=day,
                                window=rr.sessions_back(day)) == {"looser"}


# ------------------------------------------------------------------------------------------------------ S5
def test_an_unexplained_desk_silence_was_offered_a_dial():
    """S5: "no view, reason not recorded" is an unknown, not the rule saying no. It had the mean-reversion RSI dials."""
    funnel = rr.er.Funnel("signal_desk")
    funnel.stages.update({"no_signal": 30})
    conds = rr.desk_conditions(funnel, None, LIVE)
    unexplained = next(c for c in conds if c.cid == "desk.no_view_unexplained")
    assert unexplained.keys == () and "not recorded" in unexplained.no_lever_reason
    out = rr.choose_step("signal_desk", conds, _ctx())
    assert isinstance(out, rr.NoStep) and any("not recorded" in line for line in out.no_lever)


# ------------------------------------------------------------------------------------------------------ N11
def test_the_allow_list_was_widened_without_a_named_change():
    """N11: 51 bounded keys are neither denied nor allow-listed, among them paper-relevant ones. The allow-list is pinned EXACTLY, so
    a widening is a named, reviewed change (this test is edited with it), not a side effect of one more table entry."""
    assert rr.er.shadow_allow_list() == frozenset({
        "macd_rsi_adx_flat", "macd_rsi_cooloff_min", "macd_rsi_last_signal_min", "macd_rsi_rsi_high", "macd_rsi_rsi_low",
        "opening_drive_move_threshold", "shadow_confidence_refusal_max_rows_per_day", "signal_desk_macd_cross_floor",
        "signal_desk_mean_reversion_rsi_high", "signal_desk_mean_reversion_rsi_low"})
