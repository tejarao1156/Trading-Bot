"""DR-LEARN Phase 1 (22 Nov 2026): the order of the day's checks, one mistake at a time.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:02:51 "what do you suggest on 6 it have to best and
optimized to decrease wrong trades yyou look at previous trades and chanegs adn do based on it. main goal it to make it better";
14:04:48 "yes, if no trades it have to look why no trades and try enhcing how and better we can do"; 14:13:07 "1. we asked to ignore 5 min
check right we went on with 7 to 8 per min. and yes" (the yes: no promotion to paper while daily tuning runs; freeze first);
14:27:47 "advice on all" (the second question's advice: a split acts only with 5 or more independent windows a side over 3 or more
sessions, one-sided t of 2.0, the sign held with any one session removed; the sixth: a freeze only by the operator command).

The order (`rule_review.decide`): act mode and the rest; frozen; a step written but not live; the profit lock; the evidence step; rule 6;
rule 4 (gated by reach); a keep.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json

from tbot.learning import change_ledger_door as door
from tbot.ops import change_ledger as ledger
from tbot.research import eod_review as er
from tbot.research import practice_splits as ps
from tbot.research import promotion_freeze as pf
from tbot.research import rule_review as rr
from tests.eod_review_fixture import prediction
from tests.test_daily_review_money_verdict import CHANGE_DAY, SESS, _practice
from tests.test_daily_review_profit_lock import LOCKED, MACD_SETTINGS, _macd
from tests.test_daily_rule_review_rules import DAY, LIVE, WINDOW, _change, _ctx, _ledger_rows

S = ps.SideStats


def result(sid="S2", direction="tighter", key="macd_rsi_rsi_low", old=40.0, new=39.3, *, passed=True, reach=2, widen=False, t=3.0,
           strategy="macd_rsi", failed=None):
    return ps.SplitResult(sid, strategy, direction, key, "bp", passed, failed, S(6, 4, -20.0, 5.0), S(9, 5, 10.0, 5.0), t, reach, old, new,
                          no_room=new is None, widen_for_word=widen, stats_passed=passed)


def ctx_for(*results, strategy="macd_rsi", settings=None, **kw):
    return _ctx(settings=settings or MACD_SETTINGS | {"macd_rsi_rsi_low": 40.0}, splits={strategy: list(results)}, **kw)


def today(strategy="macd_rsi", traded=False):
    if not traded:
        return rr.DayPractice(strategy, DAY, 0, 0, 0.0, 0, 0, 0.0)
    return rr.DayPractice(strategy, DAY, 1, 0, -5.0, 0, 0, 0.0)


# ---------------------------------------------------------------------------------------------------- the evidence step
def test_a_passed_split_gave_one_step_and_named_its_split():
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(result()))
    assert isinstance(out, rr.StepProposal), out
    assert (out.key, out.old, out.new, out.intent, out.condition) == ("macd_rsi_rsi_low", 40.0, 39.3, "tighter", "split:S2")
    assert out.evidence["split"] == "S2" and out.evidence["t_star"] == 2.0 and out.evidence["fees"] == "before fees"
    assert "S2" in out.reason and out.rollback.endswith("macd_rsi_rsi_low=40.0")


def test_a_step_was_chosen_from_a_split_not_on_the_list_by_decide():
    """A result with an id that is not on the fixed list never steps, even when it says it passed."""
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(result(sid="S99")))
    assert isinstance(out, rr.NoStep), out


def test_a_step_was_chosen_by_the_biggest_gap_of_many_splits():
    """S2 passes at t = 2.1 and S3 at t = 9.0. The first split of the fixed order wins, not the larger gap."""
    s2 = result("S2", t=2.1)
    s3 = result("S3", key="macd_rsi_rsi_high", old=55.0, new=55.7, t=9.0)
    settings = MACD_SETTINGS | {"macd_rsi_rsi_low": 40.0, "macd_rsi_rsi_high": 60.0}
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(s3, s2, settings=settings))
    assert isinstance(out, rr.StepProposal) and out.condition == "split:S2", out
    assert any("S3" in x and "also passed" in x for x in out.skipped), out.skipped


def test_a_failed_split_step_was_tried_again(tmp_path):
    """The same key and direction was tried and did not work in the last 10 sessions: the next split in the fixed order is tried."""
    failed_change = _change(key="macd_rsi_rsi_low", strategy="macd_rsi", old=40.0, new=39.3, intent="tighter", day="2026-11-17", cid="x-1")
    rows = _ledger_rows(tmp_path, failed_change)
    verdicts = {"x-1": rr.Verdict("x-1", "worse", "worse than before", 3, 6, dt.date(2026, 11, 19))}
    s2 = result("S2")
    s3 = result("S3", key="macd_rsi_rsi_high", old=60.0, new=60.7)
    settings = MACD_SETTINGS | {"macd_rsi_rsi_low": 40.0, "macd_rsi_rsi_high": 60.0}
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(s2, s3, settings=settings, rows=rows, verdicts=verdicts))
    assert isinstance(out, rr.StepProposal) and out.key == "macd_rsi_rsi_high", out
    assert any("S2" in b and "did not work" in b for b in out.skipped), out.skipped


def test_the_split_rule_stepped_the_operators_protected_value(tmp_path):
    """His 44.3 of 21 Nov (19:00:26 ET) is protected for ever against the LOOSER step (45.0 would undo it)."""
    seeds = [s for s in rr.SEED_CHANGES if s["key"] == "macd_rsi_rsi_low" and s["new"] == 44.3]
    for seed in seeds:
        ledger.append_change(tmp_path, seed)
        for event in ("planned", "written", "live"):
            ledger.append_event(tmp_path, seed["change_id"], event, seed["proposed_at"])
    rows = list(door.read_ledger(tmp_path).rows)
    looser = result("S2", "looser", old=44.3, new=45.0, reach=3)
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(looser, rows=rows, settings=MACD_SETTINGS | {"macd_rsi_rsi_low": 44.3}))
    assert isinstance(out, rr.NoStep), out
    assert any("outside this review" in b or "hand" in b or "either direction" in b for b in out.blocked), out.blocked


def test_a_step_for_a_dial_at_its_limit_was_proposed_by_decide():
    atlimit = result("S3", "looser", key="macd_rsi_rsi_high", old=55.0, new=None, passed=False, reach=None, widen=True,
                     failed="no room: the dial is at the end of its grid (the review never widens a limit)")
    settings = MACD_SETTINGS | {"macd_rsi_rsi_high": 55.0}
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(atlimit, settings=settings))
    assert isinstance(out, rr.NoStep)
    assert any("widen the limit of `macd_rsi_rsi_high`" in item for item in out.code_items), out.code_items


def test_a_dial_at_its_limit_was_hidden_by_another_step():
    """The evidence for a wider limit goes to his word on the day another split gave a step too: the lines are built from the results, not
    from the day's decision."""
    atlimit = result("S3", "looser", key="macd_rsi_rsi_high", old=55.0, new=None, passed=False, reach=None, widen=True)
    other = result("S2")
    assert rr.widen_items("macd_rsi", [other, atlimit]) == (f"macd_rsi: widen the limit of `macd_rsi_rsi_high`? {atlimit.line()}",)
    assert rr.widen_items("macd_rsi", [other]) == ()
    step = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(other, atlimit))
    assert isinstance(step, rr.StepProposal), "the other split still gave its step"


def test_the_review_tightened_a_dial_that_guards_paper_by_decide():
    """A result naming the confidence bar is on no allow list: no step, whatever its statistics say."""
    bad = result("S2", key="learning_act_threshold", old=0.33, new=0.30)
    settings = {**MACD_SETTINGS, "learning_act_threshold": 0.33}
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(bad, settings=settings))
    assert isinstance(out, rr.NoStep), out
    assert any("may move" in b for b in out.blocked), out.blocked


# ---------------------------------------------------------------------------------------------------- the profit lock, the freeze
def test_the_split_rule_stepped_a_strategy_in_profit():
    practice = _macd(LOCKED)
    ctx = ctx_for(result(), practice=practice)
    out = rr.decide("macd_rsi", today=practice[("macd_rsi", DAY)], conditions=[], ctx=ctx)
    assert isinstance(out, rr.NoStep) and out.profit_lock is not None and out.profit_lock.locked, out
    assert "split S2 passed" in out.reason and "profit lock" in out.reason


def test_the_profit_lock_stopped_the_split_loosen_too():
    practice = _macd(LOCKED)
    looser = result("S2", "looser", old=40.0, new=40.7, reach=2)
    out = rr.decide("macd_rsi", today=practice[("macd_rsi", DAY)], conditions=[], ctx=ctx_for(looser, practice=practice))
    assert isinstance(out, rr.NoStep) and out.profit_lock is not None and out.profit_lock.locked


def test_a_frozen_strategy_was_stepped():
    freeze = pf.Freeze({"macd_rsi": pf.FreezeEntry("macd_rsi", None, 3, None, "his words", "operator")})
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(result(), freeze=freeze))
    assert isinstance(out, rr.NoStep) and "frozen for promotion" in out.reason, out
    other = rr.decide("opening_drive", today=today("opening_drive"), conditions=[],
                      ctx=_ctx(settings=LIVE, freeze=freeze))
    assert "frozen" not in other.reason, "a strategy that is not in the file is not frozen"


def test_an_unreadable_freeze_file_read_as_not_frozen(tmp_path):
    folder = tmp_path / "rules-daily"
    folder.mkdir()
    (folder / pf.FREEZE_NAME).write_text("{not json", encoding="utf-8")
    freeze = pf.read_freeze(tmp_path)
    assert freeze.unreadable is not None
    for strategy in ("opening_drive", "macd_rsi", "signal_desk"):
        assert freeze.reason_for(strategy) is not None, strategy
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(result(), freeze=freeze))
    assert isinstance(out, rr.NoStep) and "could not be read" in out.reason
    (folder / pf.FREEZE_NAME).write_text(json.dumps({"schema": 1, "frozen": {"x": "not an object"}}), encoding="utf-8")
    assert pf.read_freeze(tmp_path).unreadable is not None
    (folder / pf.FREEZE_NAME).write_text(json.dumps({"schema": 2, "frozen": {}}), encoding="utf-8")
    assert pf.read_freeze(tmp_path).unreadable is not None, "another schema is not read as an empty freeze"


def test_a_missing_freeze_file_froze_everything(tmp_path):
    assert pf.read_freeze(tmp_path).any_frozen is False
    assert pf.read_freeze(None).any_frozen is False


def test_a_second_evidence_step_was_taken_while_one_was_not_live(tmp_path):
    waiting = _change(key="macd_rsi_rsi_high", strategy="macd_rsi", old=60.0, new=59.3, intent="tighter", day="2026-11-20", cid="w-1")
    rows = _ledger_rows(tmp_path, waiting, states=("planned", "written"))
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(result(), rows=rows))
    assert isinstance(out, rr.NoStep) and "not live yet" in out.reason, out


# ---------------------------------------------------------------------------------------------------- rule 4 needs a reach
def test_a_step_with_reach_zero_was_proposed_by_rule_four():
    cond = rr.Condition("macd.rsi_band", "RSI inside the band", 9, ("macd_rsi_rsi_high",), {"macd_rsi_rsi_high": 0})
    out = rr.choose_step("macd_rsi", [cond], _ctx(settings=MACD_SETTINGS))
    assert isinstance(out, rr.NoStep) and any("none of today's bars" in b for b in out.blocked), out


def test_a_step_with_an_uncounted_reach_was_proposed_by_rule_four():
    """"Not counted" is not "at least one": no recorded near-miss stream, no step on a no-trade day."""
    cond = rr.Condition("macd.flat_adx", "a signal ignored for a flat ADX", 4, ("macd_rsi_adx_flat",), {"macd_rsi_adx_flat": None})
    settings = MACD_SETTINGS | {"macd_rsi_adx_flat": 10.0}
    out = rr.choose_step("macd_rsi", [cond], _ctx(settings=settings))
    assert isinstance(out, rr.NoStep) and any("reach" in b for b in out.blocked), out
    counted = rr.Condition("macd.flat_adx", "a signal ignored for a flat ADX", 4, ("macd_rsi_adx_flat",), {"macd_rsi_adx_flat": 2})
    step = rr.choose_step("macd_rsi", [counted], _ctx(settings=settings))
    assert isinstance(step, rr.StepProposal) and step.key == "macd_rsi_adx_flat"


# ---------------------------------------------------------------------------------------------------- a tightening step waits
def _split_tighten_story(tmp_path, per_day, *, judged=DAY):
    change = _change(key="signal_desk_macd_cross_floor", strategy="signal_desk", old=0.214, new=0.2, intent="tighter", day=CHANGE_DAY)
    change["condition"] = "split:S9"
    rows = _ledger_rows(tmp_path, change)
    sessions = rr.sessions_back(judged)
    practice = _practice(per_day, sessions)
    verdicts = rr.judge_changes(rows, practice, sessions, judged)
    money = rr.judge_money(rows, practice, sessions, judged, verdicts)
    return rows, verdicts, money


def test_a_tightening_step_was_judged_on_one_trade(tmp_path):
    """The first clean session after the step has ONE trade that lost; the early verdict would be `worse` and would block the key for ten
    sessions. A step from the evidence list waits for the window of five clean sessions."""
    D = dt.date
    before = {d: (2, 2, 20.0) for d in (D(2026, 11, 10), D(2026, 11, 11))}
    after = {D(2026, 11, 16): (1, 0, -30.0)}
    rows, verdicts, money = _split_tighten_story(tmp_path, {**before, **after}, judged=D(2026, 11, 18))     # 3 clean sessions in the window
    v = verdicts[rows[0].change_id]
    assert v.verdict == "pending" and "3 of 5 clean sessions" in v.note, v
    assert rows[0].change_id not in money, "no money verdict for a first verdict that is still pending"
    # the same step judged the way a rule-6 step is (no `split:` condition) WAS judged on that one trade: the window rule is the new one
    change = _change(key="signal_desk_macd_cross_floor", strategy="signal_desk", old=0.214, new=0.2, intent="tighter", day=CHANGE_DAY)
    (tmp_path / "old").mkdir()
    old_rows = _ledger_rows(tmp_path / "old", change)
    sessions = rr.sessions_back(D(2026, 11, 18))
    early = rr.judge_changes(old_rows, _practice({**before, **after}, sessions), sessions, D(2026, 11, 18))[old_rows[0].change_id]
    assert early.verdict == "worse" and early.n_after == 1, early


def test_a_tightening_step_from_a_split_was_judged_when_its_window_closed(tmp_path):
    D = dt.date
    before = {d: (2, 2, 20.0) for d in (D(2026, 11, 10), D(2026, 11, 11), D(2026, 11, 12), D(2026, 11, 13))}
    after = {d: (2, 0, -30.0) for d in (D(2026, 11, 16), D(2026, 11, 17), D(2026, 11, 18), D(2026, 11, 19), D(2026, 11, 20))}
    rows, verdicts, money = _split_tighten_story(tmp_path, {**before, **after})
    v = verdicts[rows[0].change_id]
    assert v.verdict == "worse" and v.session == D(2026, 11, 20), v
    mv = money[rows[0].change_id]
    assert mv.verdict == "money_lost", mv


def test_a_loosening_step_was_judged_by_the_new_window_rule(tmp_path):
    """The window rule is for steps from the evidence list only: a rule-6 tightening keeps its early verdict (nothing else changed)."""
    D = dt.date
    change = _change(key="signal_desk_macd_cross_floor", strategy="signal_desk", old=0.214, new=0.2, intent="tighter", day=CHANGE_DAY)
    rows = _ledger_rows(tmp_path, change)
    per_day = {D(2026, 11, 10): (2, 2, 20.0), D(2026, 11, 16): (1, 0, -30.0)}
    practice = _practice(per_day, SESS)
    verdict = rr.judge_changes(rows, practice, SESS, DAY)[rows[0].change_id]
    assert verdict.verdict in ("worse", "insufficient", "worked"), verdict


# ---------------------------------------------------------------------------------------------------- the windows of a split
def _row(day, signal, risk_allowed, pnl, hh=10, *, right="C", early=False, rid=1):
    at = dt.datetime.combine(day, dt.time(hh, 0), tzinfo=er.ET)
    row = prediction(at=at, signal=signal, risk_allowed=risk_allowed, pnl=pnl, right=right, rid=rid,
                     resolution="WIN" if pnl > 0 else "LOSS")
    return dataclasses.replace(row, exit_at=row.resolve_after - dt.timedelta(minutes=10)) if early else row


def test_a_split_added_own_and_what_if_windows():
    d = WINDOW[-3]
    rows = [_row(d, "macd_rsi", True, 10.0, 10, rid=1), _row(d, "opening_drive_confidence_refused", False, -50.0, 12, rid=2)]
    got, basis = rr.split_windows("opening_drive", rows, [d])
    assert basis == "what-if" and len(got) == 1
    own = [_row(d, "opening_drive", True, 5.0, 14, rid=3), _row(d, "opening_drive_confidence_refused", False, -50.0, 12, rid=4)]
    got, basis = rr.split_windows("opening_drive", own, [d])
    assert basis == "own" and [r.pnl_dollars for r in got] == [5.0], "one basis, never both"


def test_a_split_counted_the_desks_mirror_rows():
    d = WINDOW[-3]
    rows = [_row(d, "mean_reversion_below_bar", False, 12.0, 10, rid=1),
            _row(d, "mean_reversion_inverted_below_bar", False, -12.0, 12, right="P", rid=2)]
    got, basis = rr.split_windows("signal_desk", rows, [d])
    assert basis == "what-if" and [r.signal for r in got] == ["mean_reversion_below_bar"]


def test_a_split_counted_a_row_graded_by_the_old_window_first():
    d = WINDOW[-3]
    early = _row(d, "opening_drive_confidence_refused", False, 90.0, 10, early=True, rid=1)
    fresh = _row(d, "opening_drive_confidence_refused", False, -20.0, 10, rid=2)
    fresh = dataclasses.replace(fresh, cycle_at=fresh.cycle_at + dt.timedelta(minutes=30), resolve_after=fresh.resolve_after + dt.timedelta(minutes=30),
                                exit_at=fresh.exit_at + dt.timedelta(minutes=30))
    assert early.graded_before_hold_ended and not fresh.graded_before_hold_ended
    got, _basis = rr.split_windows("opening_drive", [early, fresh], [d])
    assert [r.pnl_dollars for r in got] == [-20.0], "the cut comes first, the sweep after: the fresh row survives its early neighbour"


def test_a_split_read_a_degraded_session():
    d = WINDOW[-3]
    rows = [_row(d, "opening_drive_confidence_refused", False, -20.0, 10)]
    got, basis = rr.split_windows("opening_drive", rows, [])
    assert got == [] and basis == "none", "a session that is not in the clean days is not read"


# ---------------------------------------------------------------------------------------------------- end to end, through the script
def test_a_losing_desk_zone_stepped_the_rsi_line_through_the_script(tmp_path, capsys):
    """The whole path on a real-schema ledger: the desk's what-if windows are joined to the chart RSI of their view, the zone just under the
    RSI line lost on 3 sessions and the rest won, the fixed list passes S7, and the day record carries ONE step with its split. Nothing is
    written to the ledger or to a setting (`--no-propose`)."""
    import importlib.util
    from pathlib import Path

    from tests.eod_review_fixture import add_prediction, make_ledger, seed
    from tests.test_daily_review_fix_round_script import FRI, MON, TUE, _at, _book

    days = [dt.date(2026, 11, 17), dt.date(2026, 11, 18), dt.date(2026, 11, 19), FRI, MON, TUE]

    def fill(conn):
        n = 0
        for day in days:
            for slot, (rsi, pnl) in enumerate(((29.6, -30.0), (20.0, 12.0))):        # the zone loses, the rest wins; hours apart: independent
                at = _at(day, 10 + 2 * slot, 0)
                add_prediction(conn, at=at, signal="mean_reversion_below_bar", risk_allowed=False, right="C", occ="TSLA261218C00400000",
                               resolve=("WIN" if pnl > 0 else "LOSS", pnl))
                conn.execute("INSERT INTO signal_desk_decision_features (cycle_at, market_date, signal_name, direction, confidence, "
                             "chart_rsi, recorded_at) VALUES (?, ?, 'mean_reversion', 'up', 0.2, ?, ?)",
                             (at.astimezone(dt.UTC).isoformat(), day.isoformat(), rsi, at.astimezone(dt.UTC).isoformat()))
                n += 1
        assert n == 12

    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), fill)
    for day in (FRI, MON, TUE):
        _book(root, day)
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "daily_rule_review.py"
    spec = importlib.util.spec_from_file_location("daily_rule_review_e2e", script_path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    log = tmp_path / "bot.err.log"
    log.write_text("2026-11-18 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    code = script.main(["--data-dir", str(root), "--log", str(log), "--date", TUE.isoformat(), "--no-propose"], now=_at(TUE, 17, 20))
    assert code == 0, capsys.readouterr().out
    out = json.loads((root / "rules-daily" / f"{TUE}.json").read_text())
    desk = next(s for s in out["strategies"] if s["strategy"] == "signal_desk")
    assert desk["decision"]["kind"] == "step", desk["decision"]
    assert (desk["decision"]["key"], desk["decision"]["intent"], desk["decision"]["condition"]) == (
        "signal_desk_mean_reversion_rsi_low", "tighter", "split:S7")
    assert desk["decision"]["new"] < desk["decision"]["old"]
    s7 = next(r for r in out["splits"]["signal_desk"]["results"] if r["sid"] == "S7" and r["direction"] == "tighter")
    assert s7["passed"] and s7["zone"]["n"] == 6 and s7["zone"]["sessions"] == 6 and s7["zone"]["mean"] == -30.0 and s7["reach"] >= 1
    text = (root / "rules-daily" / f"{TUE}.md").read_text()
    assert "split:S7" in text and "K = 3 split(s) tested for `signal_desk`" in text and "S7 tighter" in text
    assert not (root / door.LEDGER_NAME).exists(), "--no-propose wrote a ledger row"


def test_a_step_from_a_split_was_written_to_the_ledger_without_its_split(tmp_path):
    """The change row the script writes BEFORE any change keeps the split (`condition` `split:<id>`) and its evidence, so that the next run
    judges it by the window rule and the day file can say where it came from. The evidence is strict JSON (no infinity, no object)."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("daily_rule_review_propose", Path(__file__).resolve().parents[1] / "scripts" / "daily_rule_review.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    step = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(result(t=float("inf"))))
    assert isinstance(step, rr.StepProposal) and step.condition == "split:S2"
    cid = script._propose(tmp_path, DAY, dt.datetime(2026, 11, 23, 17, 20, tzinfo=er.ET), step, [])
    row = door.read_ledger(tmp_path).by_id[cid]
    assert row.condition == "split:S2" and row.intent == "tighter" and row.kind == "setting" and row.state == "proposed"
    assert row.evidence["split"] == "S2" and row.evidence["t"] is None, "an infinite t is stored as null"
    assert rr._is_split_tighten(row), "the next run judges it by the window rule"
    text = (tmp_path / door.LEDGER_NAME).read_text()
    assert "Infinity" not in text and "NaN" not in text
