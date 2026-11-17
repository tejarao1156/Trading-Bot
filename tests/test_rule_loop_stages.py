"""The stage gates applied to the loop's database (LEARNING-LOOP T3.2; registers R3c-B1, B3, B5, S).

No replay runs here: the sessions are rows written straight into ``rule_loop.sqlite3``, so each
test says exactly what the gates were given. Every test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import json
import random

import pytest

from tbot.market_calendar import session_for
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import gates as g
from tbot.shadow_learning.rules.research import loop_db, stage_engine

TIER = "webull_chain"
START = dt.date(2026, 12, 1)
REGISTERED = dt.datetime(2026, 11, 30, 22, 0, tzinfo=dt.UTC)        # the evening before START
CANARY = stats.CanaryResult(10_000, stats.S6_ALPHA_ONE_SIDED, 46, {}, {}, True, True, (), True)


def days(n: int, start: dt.date = START) -> list[dt.date]:
    out, day = [], start
    while len(out) < n:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def facts(rule_id="rule_a", *, origin="claude", status="candidate", overnight=True,
          paper_setting=None, version=1, registered_at=REGISTERED, max_hold=64800,
          max_open_lots=1) -> stage_engine.RuleFacts:
    return stage_engine.RuleFacts(
        rule_id=rule_id, version=version, rule_hash=f"hash-{rule_id}-{version}", origin=origin,
        status_wanted=status, base="long_term", overnight=overnight, max_hold_minutes=max_hold,
        max_open_lots=max_open_lots, paper_setting=paper_setting, registered_at=registered_at)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    # The gates refuse an S6 look at fewer than the registered 20,000 resamples (a fast, noisy p is
    # not the p the 0.05/14 level was set for). These tests run looks on small series, and 20,000
    # resamples a look would make each one slow, so they lower the floor to 1; the floor itself is
    # tested, at its real value, by test_an_s6_look_at_fewer_resamples_than_registered_...
    monkeypatch.setattr(stage_engine, "MIN_S6_RESAMPLES", 1)
    connection = loop_db.open_db(tmp_path)
    yield connection
    connection.close()


def put_sessions(conn, rule, nets, *, first=START, exposure=True, judged=True, lots_closed=True,
                 vol_cycle=True):
    """One session_result row per net, plus one closed lot a session, and the calendar rows."""
    cal = days(len(nets), first)
    rows, lot_rows = [], []
    for i, (day, net) in enumerate(zip(cal, nets, strict=True)):
        rows.append({
            "rule_id": rule.rule_id, "version": rule.version, "tier": TIER,
            "session_date": day.isoformat(), "judged": int(judged), "exposure": int(exposure),
            "lots": 1, "net": net, "closed_net": net, "carried_net": 0.0, "reason_none": None,
            "rule_hash": rule.rule_hash, "kind": "rule", "raw_net": net, "modelled_net": 0.0,
            "stale_marks": 0, "paired_json": json.dumps({}), "controls_json": "{}",
            "labels_json": "[]"})
        if lots_closed:
            lot_rows.append({
                "rule_id": rule.rule_id, "version": rule.version, "tier": TIER,
                "session_date": day.isoformat(), "lot_no": i + 1, "status": "closed",
                "counted": 1, "opened_session": day.isoformat(), "net_so_far": net})
        conn.execute("INSERT OR IGNORE INTO session(session_date, tier, recorded, judged, "
                     "coverage, realised_vol, close_price) VALUES (?, ?, 1, 1, 1.0, ?, ?)",
                     (day.isoformat(), TIER, 0.010 + 0.002 * (i % 4) if vol_cycle else 0.01,
                      300.0))
    loop_db.insert_rows(conn, "session_result", rows)
    loop_db.insert_rows(conn, "lot", lot_rows)
    return cal


def put_closes(conn, calendar):
    price = 300.0
    for i, day in enumerate(calendar):
        price += 2.0 if (i // 30) % 2 == 0 else -2.0
        conn.execute("INSERT OR REPLACE INTO daily_close(session_date, close_price) VALUES (?, ?)",
                     (day.isoformat(), price))


def ctx_for(rules, day, *, list_c=None, resamples=1500, calendar=None):
    when = session_for(day)
    return stage_engine.StageContext(
        session=day, cutoff=when.close + dt.timedelta(minutes=5), run_id=f"{day}#x",
        rules=rules, trading_days=calendar or days(400), list_c=list_c or (lambda r, v: None),
        resamples=resamples, trials_total=12)


def gate(conn, rules, day, **kw):
    with loop_db.transaction(conn):
        return stage_engine.apply_stage_gates(conn, ctx_for(rules, day, **kw), tier=TIER)


def pass_canary(conn):
    stage_engine.record_canary(conn, CANARY, now=REGISTERED,
                               seed=stage_engine.REGISTERED_CANARY_SEED)


def stage_names(conn, rule_id):
    return [r[1] for r in stage_engine.stage_rows(conn, rule_id, 1)]


# ------------------------------------------------------------------------------ S0, S3, S4
def test_a_registered_candidate_waited_for_a_slot_that_was_free(conn):
    rule = facts()
    ev = gate(conn, [rule], START)
    assert ev.entered_forward and stage_names(conn, "rule_a") == ["S4"]
    assert stage_engine.clock_instant(conn, "rule_a", 1) == REGISTERED   # the clock = registration


def test_a_watched_rules_clock_started_at_its_registration_and_not_at_its_slot(conn):
    rule = facts(status="observed")
    gate(conn, [rule], START)
    assert stage_names(conn, "rule_a") == ["S0", "S4"]          # a free slot, filled by S3
    clock = stage_engine.clock_instant(conn, "rule_a", 1)
    assert clock == session_for(START).close + dt.timedelta(minutes=5)
    assert clock > REGISTERED


def test_an_eighth_candidate_took_a_seventh_slots_place(conn):
    rules = [facts(f"rule_{i}", registered_at=REGISTERED + dt.timedelta(minutes=i))
             for i in range(8)]
    gate(conn, rules, START)
    forward = {r.rule_id for r in stage_engine.forward_rules(conn, rules)}
    assert len(forward) == g.MAX_SLOTS == 7 and "rule_7" not in forward
    assert stage_names(conn, "rule_7") == ["S0"]


def test_a_free_slot_was_filled_by_a_rule_nobody_ranked(conn):
    rules = [facts(f"rule_{i}", registered_at=REGISTERED + dt.timedelta(minutes=i))
             for i in range(7)]
    rules.append(facts("his_rule", origin="operator", status="observed",
                       registered_at=REGISTERED + dt.timedelta(minutes=30)))
    rules.append(facts("later", status="observed", registered_at=REGISTERED))
    gate(conn, rules, START)
    # rule_3 is retired by hand-written stage row; the next night the operator's rule gets the slot
    conn.execute("INSERT INTO stage(rule_id, version, rule_hash, stage, entered_at, reason) "
                 "VALUES ('rule_3', 1, 'h', 'RETIRED', ?, 'test')",
                 (loop_db.utc_iso(REGISTERED + dt.timedelta(days=1)),))
    nxt = days(2)[1]
    ev = gate(conn, rules, nxt)
    assert [e[0] for e in ev.entered_forward] == ["his_rule"]
    row = stage_engine.stage_rows(conn, "his_rule", 1)[-1]
    assert row[1] == "S4" and "operator" in row[2]


def test_a_refill_was_judged_on_the_record_that_chose_it(conn):
    # a watched rule won every session before it filled a slot and none after: the clock starts at
    # the slot, so S5 and S6 never see the winning record
    rule = facts("watched", status="observed")
    winners = put_sessions(conn, rule, [400.0] * 40, first=START)
    gate(conn, [rule], winners[-1])
    assert stage_engine.clock_instant(conn, "watched", 1) is not None       # S3 filled it
    filled_at = stage_engine.clock_instant(conn, "watched", 1)
    assert filled_at == session_for(winners[-1]).close + dt.timedelta(minutes=5)
    after = days(30, winners[-1] + dt.timedelta(days=1))
    rows = [{"rule_id": "watched", "version": 1, "tier": TIER, "session_date": d.isoformat(),
             "judged": 1, "exposure": 1, "lots": 1, "net": -5.0, "closed_net": -5.0,
             "carried_net": 0.0, "rule_hash": rule.rule_hash, "kind": "rule", "raw_net": -5.0,
             "modelled_net": 0.0, "stale_marks": 0, "paired_json": "{}", "controls_json": "{}",
             "labels_json": "[]"} for d in after]
    loop_db.insert_rows(conn, "session_result", rows)
    points = stage_engine.points_for(conn, rule, filled_at, TIER)
    assert [p.net for p in points] == [-5.0] * 30                # the 40 winning sessions are not in
    watched = stage_engine.points_for(conn, rule, None, TIER, counted_from=False)
    assert len(watched) == 70                                    # shown, never pooled


def test_the_session_a_slot_was_filled_in_counted_toward_its_own_clock(conn):
    rule = facts("watched", status="observed")
    cal = put_sessions(conn, rule, [10.0] * 3, first=START)
    gate(conn, [rule], cal[-1])
    clock = stage_engine.clock_instant(conn, "watched", 1)
    counted = [p.session for p in stage_engine.points_for(conn, rule, clock, TIER)]
    assert cal[-1] not in counted and counted == []


def test_the_slot_order_changed_when_the_run_was_repeated(conn):
    rules = [facts(f"w{i}", status="observed", registered_at=REGISTERED + dt.timedelta(minutes=i))
             for i in range(9)]
    gate(conn, rules, START)
    first = [r[0] for r in conn.execute("SELECT rule_id FROM stage WHERE stage='S4' ORDER BY "
                                        "rule_id").fetchall()]
    again = gate(conn, list(reversed(rules)), START)
    assert again.entered_forward == [] and first == sorted(first)
    assert len(first) == 7


# ------------------------------------------------------------------------------------ S5
def test_the_safety_net_retired_a_rule_whose_floor_was_registered_after_the_data(conn):
    rule = facts()
    nets = [-400.0 + 3.0 * ((-1) ** i) for i in range(60)]
    put_sessions(conn, rule, nets)
    ev = gate(conn, [rule], days(60)[-1])           # enters S4 at registration, then S5 looks
    assert ev.retired and "safety net" in ev.retired[0][2]
    assert stage_names(conn, "rule_a")[-1] == "RETIRED"


def test_a_retire_did_not_free_its_slot_the_same_night(conn):
    losing = facts("losing")
    others = [facts(f"rule_{i}", registered_at=REGISTERED + dt.timedelta(minutes=i + 1))
              for i in range(6)]
    waiting = facts("waiting", status="observed", registered_at=REGISTERED)
    put_sessions(conn, losing, [-400.0 + 3.0 * ((-1) ** i) for i in range(60)])
    ev = gate(conn, [losing, *others, waiting], days(60)[-1])
    assert stage_names(conn, "losing")[-1] == "RETIRED" and ev.retired
    assert stage_names(conn, "waiting") == ["S0", "S4"]      # S3 filled the freed slot tonight


def test_the_variance_floor_was_lowered_after_it_was_registered(conn):
    rule = facts()
    gate(conn, [rule], START)
    put_sessions(conn, rule, [1.0] * 30)
    key = "s5_variance_floor_sd:rule_a:1"
    gate(conn, [rule], days(30)[-1])
    stored = float(conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()[0])
    assert stored == 850.0
    conn.execute("UPDATE meta SET value='9999.0' WHERE key=?", (key,))
    gate(conn, [rule], days(31)[-1])
    assert float(conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()[0]) == 9999.0


# ------------------------------------------------------------------------------------ S6
def good_rule_world(conn, rule, *, n=100, mean=90.0, seed=2):
    rng = random.Random(seed)
    nets = [rng.gauss(mean, 60.0) for _ in range(n)]
    cal = put_sessions(conn, rule, nets)
    put_closes(conn, cal)
    return cal


def test_a_look_was_taken_before_the_canary_passed(conn):
    rule = facts(paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    ev = gate(conn, [rule], cal[-1])
    assert ev.judged == [] and "canary" in ev.waits["rule_a"]
    assert judgement_rows(conn) == 0


def judgement_rows(conn) -> int:
    return stage_engine.judgement_count(conn)


def test_a_look_with_too_few_closed_lots_spent_a_judgement(conn):
    rule = facts()
    nets = [random.Random(i).gauss(90.0, 60.0) for i in range(100)]
    cal = put_sessions(conn, rule, nets, lots_closed=False)
    put_closes(conn, cal)
    loop_db.insert_rows(conn, "lot", [{
        "rule_id": "rule_a", "version": 1, "tier": TIER, "session_date": d.isoformat(),
        "lot_no": i + 1, "status": "closed", "counted": 1, "opened_session": d.isoformat(),
        "net_so_far": 1.0} for i, d in enumerate(cal[:29])])             # 29 closed lots
    pass_canary(conn)
    ev = gate(conn, [rule], cal[-1])
    assert ev.judged == [] and judgement_rows(conn) == 0
    assert "29 closed lots" in ev.waits["rule_a"]


def test_a_look_at_a_hundred_sessions_that_passed_wrote_no_promotion_without_a_setting(conn):
    rule = facts(paper_setting=None)
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    ev = gate(conn, [rule], cal[-1])
    assert ev.judged == [("rule_a", 1, 1, "pass")]
    assert conn.execute("SELECT COUNT(*) FROM promotion").fetchone() == (0,)
    assert any("no paper_setting" in n for n in ev.notes)


def test_a_pass_was_approved_before_the_operator_said_so(conn):
    rule = facts(paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    ev = gate(conn, [rule], cal[-1])
    assert ev.promoted == [("rule_a", 1)]
    row = conn.execute("SELECT paper_setting_key, paper_setting_value_json, approved, "
                       "approved_words, run_id FROM promotion").fetchone()
    assert row == ("long_term_max_fires_per_day", "1", 0, None, f"{cal[-1]}#x")
    assert stage_names(conn, "rule_a")[-1] == "S6"


def test_a_judgement_was_spent_twice_by_the_same_nights_rerun(conn):
    rule = facts(paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    gate(conn, [rule], cal[-1])
    before = conn.execute("SELECT * FROM judgement").fetchall()
    promo = conn.execute("SELECT * FROM promotion").fetchall()
    gate(conn, [rule], cal[-1])
    assert conn.execute("SELECT * FROM judgement").fetchall() == before
    assert conn.execute("SELECT * FROM promotion").fetchall() == promo


def test_a_fifteenth_judgement_was_spent(conn):
    rule = facts()
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    for i in range(14):
        conn.execute("INSERT INTO judgement(rule_id, version, rule_hash, look, session_date, "
                     "result) VALUES (?, 1, 'h', 1, '2027-01-04', 'fail')", (f"other_{i}",))
    ev = gate(conn, [rule], cal[-1])
    assert ev.judged == [] and judgement_rows(conn) == 14
    assert "14 of 14" in ev.waits["rule_a"]


def test_a_look_was_taken_after_the_period_ended(conn):
    rule = facts()
    first = dt.date(2027, 8, 2)
    cal = put_sessions(conn, rule, [random.Random(i).gauss(90.0, 60.0) for i in range(100)],
                       first=first)
    put_closes(conn, cal)
    pass_canary(conn)
    late = days(1, dt.date(2028, 1, 3))[0]
    rows = [{"rule_id": "rule_a", "version": 1, "tier": TIER, "session_date": late.isoformat(),
             "judged": 1, "exposure": 1, "lots": 0, "net": 1.0, "rule_hash": rule.rule_hash,
             "kind": "rule"}]
    loop_db.insert_rows(conn, "session_result", rows)
    ev = gate(conn, [rule], late)
    assert ev.judged == [] and "ended on 31 Dec 2027" in ev.waits["rule_a"]


def test_a_slot_carried_more_than_two_judgements(conn):
    # an edge too small to pass (t about 1.7) is looked at twice and never a third time
    rule = facts()
    rng = random.Random(11)
    raw = [rng.gauss(0.0, 100.0) for _ in range(200)]
    centre = sum(raw) / len(raw)
    nets = [x - centre + 12.7 for x in raw]                  # mean exactly 12.7: t is about 1.8
    cal = put_sessions(conn, rule, nets)
    put_closes(conn, cal)
    pass_canary(conn)
    for _ in range(4):
        gate(conn, [rule], cal[-1])
    looks = conn.execute("SELECT look, result FROM judgement ORDER BY look").fetchall()
    assert [look for look, _r in looks] == [1, 2]
    assert all(result != "pass" for _l, result in looks)
    assert stage_names(conn, "rule_a")[-1] == "RETIRED"        # both looks taken, neither passed


def test_the_second_look_was_taken_though_t_at_look_1_was_under_1_28(conn):
    # integrator's decision: the second look's condition is t at LOOK 1; a rule whose look-1 t is
    # under 1.28 retires at look 1 and frees its slot, whatever t reads at 200 sessions
    rule = facts()
    rng = random.Random(5)
    nets = [rng.gauss(0.0, 60.0) for _ in range(200)]          # no edge: t is about 0
    cal = put_sessions(conn, rule, nets)
    put_closes(conn, cal)
    pass_canary(conn)
    ev = gate(conn, [rule], cal[99])                            # look 1 is due
    assert stage_engine.judgement_count(conn) == 1
    assert ev.retired and "no second look" in ev.retired[0][2] and "look 1" in ev.retired[0][2]
    assert stage_names(conn, "rule_a")[-1] == "RETIRED"


def test_a_rule_with_a_look_1_t_of_1_28_or_more_lost_its_second_look(conn):
    rule = facts()
    rng = random.Random(11)
    raw = [rng.gauss(0.0, 100.0) for _ in range(100)]
    centre = sum(raw) / len(raw)
    nets = sorted((x - centre + 18.0 for x in raw), reverse=True)   # t about 1.8; a good start
    cal = put_sessions(conn, rule, nets)
    put_closes(conn, cal)
    pass_canary(conn)
    ev = gate(conn, [rule], cal[-1])
    assert [j[2] for j in ev.judged] == [1] and ev.judged[0][3] != "pass" and not ev.retired
    assert stage_names(conn, "rule_a")[-1] == "S4"             # waits for the 200th session


def test_a_look_pending_list_c_spent_a_second_judgement_when_the_list_arrived(conn):
    rule = facts(overnight=False, max_hold=370,
                 paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    ev = gate(conn, [rule], cal[-1])
    assert ev.judged == [("rule_a", 1, 1, "pending_list_c")]
    assert conn.execute("SELECT COUNT(*) FROM promotion").fetchone() == (0,)
    ev2 = gate(conn, [rule], cal[-1], list_c=lambda r, v: g.ListC(mean=15.0, sessions=30))
    assert ev2.judged == [("rule_a", 1, 1, "pass")] and ev2.promoted == [("rule_a", 1)]
    assert judgement_rows(conn) == 1                  # the same look, completed, not a new one


def test_a_list_c_fail_was_not_final(conn):
    rule = facts(overnight=False, max_hold=370)
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    gate(conn, [rule], cal[-1])
    ev = gate(conn, [rule], cal[-1], list_c=lambda r, v: g.ListC(mean=-4.0, sessions=30))
    assert ev.retired and "list C fail is final" in ev.retired[0][2]


def test_s1_and_s2_passed_a_rule_without_their_inputs(conn):
    rule = facts()
    gate(conn, [rule], START)
    assert not any(r[1] in ("S1", "S2") for r in stage_engine.stage_rows(conn, "rule_a", 1))
    assert g.NOT_AVAILABLE["S1"].startswith("not available: needs T2.5")
    assert g.NOT_AVAILABLE["S2"].startswith("not available: needs T2.4")


def test_the_canary_passed_without_a_record_of_it(conn):
    assert stage_engine.canary_passed(conn) is False
    incomplete = stats.CanaryResult(100, stats.S6_ALPHA_ONE_SIDED, 2, {}, {}, True, False,
                                    ("series",), False)
    stage_engine.record_canary(conn, incomplete, now=REGISTERED,
                               seed=stage_engine.REGISTERED_CANARY_SEED)
    assert stage_engine.canary_passed(conn) is False
    pass_canary(conn)
    assert stage_engine.canary_passed(conn) is True


def test_a_rule_that_passed_s6_was_retired_by_the_early_checks_after_its_pass(conn):
    # S5 is an EARLY retire. After a pass the rule leaves S5; demotion is S7 (T5.4 and T5.6),
    # and a promotion row that stands is not unwritten by an early check
    rule = facts(paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    ev = gate(conn, [rule], cal[-1])
    assert ev.promoted == [("rule_a", 1)]
    later = days(80, cal[-1] + dt.timedelta(days=1))
    loop_db.insert_rows(conn, "session_result", [{
        "rule_id": "rule_a", "version": 1, "tier": TIER, "session_date": d.isoformat(),
        "judged": 1, "exposure": 1, "lots": 1, "net": -900.0 + 5.0 * ((-1) ** i),
        "rule_hash": rule.rule_hash, "kind": "rule"} for i, d in enumerate(later)])
    ev2 = gate(conn, [rule], later[-1])
    assert ev2.retired == [] and stage_names(conn, "rule_a")[-1] == "S6"
    assert conn.execute("SELECT COUNT(*) FROM promotion").fetchone() == (1,)


# ------------------------------------------------------------------ B1: the resample floor
def test_an_s6_look_at_fewer_resamples_than_registered_spent_a_judgement_or_wrote_a_promotion(
        conn, monkeypatch):
    monkeypatch.setattr(stage_engine, "MIN_S6_RESAMPLES", stats.S6_RESAMPLES)   # the real floor
    rule = facts(paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    ev = gate(conn, [rule], cal[-1], resamples=1500)
    assert ev.judged == [] and ev.promoted == []
    assert judgement_rows(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM promotion").fetchone() == (0,)
    assert (f"needs {stats.S6_RESAMPLES} resamples, this run has 1500" in ev.waits["rule_a"])


def test_the_resample_floor_was_a_constant_the_tests_could_not_reach():
    assert stage_engine.MIN_S6_RESAMPLES == stats.S6_RESAMPLES == 20_000


def test_a_pending_list_c_look_was_completed_at_fewer_resamples_than_registered(conn, monkeypatch):
    rule = facts(overnight=False, max_hold=370,
                 paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    gate(conn, [rule], cal[-1])                                  # look 1: pending list C
    assert conn.execute("SELECT result FROM judgement").fetchone() == ("pending_list_c",)
    monkeypatch.setattr(stage_engine, "MIN_S6_RESAMPLES", stats.S6_RESAMPLES)
    ev = gate(conn, [rule], cal[-1], list_c=lambda r, v: g.ListC(mean=15.0, sessions=30))
    assert ev.judged == [] and ev.promoted == []
    assert conn.execute("SELECT result FROM judgement").fetchone() == ("pending_list_c",)
    assert conn.execute("SELECT COUNT(*) FROM promotion").fetchone() == (0,)
    assert "resamples" in ev.waits["rule_a"]


def test_a_pending_list_c_look_was_completed_after_the_canary_record_was_lost(conn):
    rule = facts(overnight=False, max_hold=370,
                 paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    gate(conn, [rule], cal[-1])
    conn.execute("DELETE FROM meta WHERE key LIKE 'canary%'")
    ev = gate(conn, [rule], cal[-1], list_c=lambda r, v: g.ListC(mean=15.0, sessions=30))
    assert ev.promoted == [] and "canary" in ev.waits["rule_a"]
    assert conn.execute("SELECT result FROM judgement").fetchone() == ("pending_list_c",)


def test_a_pending_list_c_look_was_completed_after_the_period_ended(conn):
    rule = facts(overnight=False, max_hold=370,
                 paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    cal = good_rule_world(conn, rule)
    pass_canary(conn)
    gate(conn, [rule], cal[-1])
    late = days(1, dt.date(2028, 1, 3))[0]
    ev = gate(conn, [rule], late, list_c=lambda r, v: g.ListC(mean=15.0, sessions=30))
    assert ev.promoted == [] and "ended on 31 Dec 2027" in ev.waits["rule_a"]
    assert conn.execute("SELECT result FROM judgement").fetchone() == ("pending_list_c",)


# ------------------------------------------------ S1: carry from before the clock
def put_row(conn, rule, day, **over):
    row = {"rule_id": rule.rule_id, "version": rule.version, "tier": TIER,
           "session_date": day.isoformat(), "judged": 1, "exposure": 1, "lots": 1, "net": 0.0,
           "closed_net": 0.0, "carried_net": 0.0, "reason_none": None,
           "rule_hash": rule.rule_hash, "kind": "rule", "raw_net": 0.0, "modelled_net": 0.0,
           "stale_marks": 0, "paired_json": "{}", "controls_json": "{}", "labels_json": "[]"}
    row.update(over)
    loop_db.insert_rows(conn, "session_result", [row])


def test_net_carried_from_a_degraded_session_before_the_clock_entered_the_first_counted_session(
        conn):
    rule = facts("watched", status="observed")
    d = days(5)
    put_row(conn, rule, d[0], net=10.0, raw_net=10.0)
    put_row(conn, rule, d[1], judged=0, exposure=0, lots=0, net=None, carried_net=None,
            closed_net=None, raw_net=-85.0)               # degraded; the slot is filled at its close
    gate(conn, [rule], d[1])
    clock = stage_engine.clock_instant(conn, "watched", 1)
    # d2 is judged and carries the whole pending net in: -85 from before the clock, +30 of its own
    put_row(conn, rule, d[2], net=-55.0, carried_net=-85.0, raw_net=30.0)
    points = stage_engine.points_for(conn, rule, clock, TIER)
    assert [(p.session, p.net, p.carried_net, p.exposure) for p in points] == [
        (d[2], 30.0, 0.0, True)]
    assert stage_engine.pre_clock_carry(conn, rule, clock, TIER) == -85.0
    # the watched record keeps the figure as it was stored
    watched = stage_engine.points_for(conn, rule, None, TIER, counted_from=False)
    assert [p.net for p in watched if p.session == d[2]] == [-55.0]


def test_a_carried_net_with_no_lot_of_its_own_was_a_session_of_exposure(conn):
    rule = facts("watched", status="observed")
    d = days(5)
    put_row(conn, rule, d[1], judged=0, exposure=0, lots=0, net=None, carried_net=None,
            closed_net=None, raw_net=-85.0)
    gate(conn, [rule], d[1])
    clock = stage_engine.clock_instant(conn, "watched", 1)
    put_row(conn, rule, d[2], lots=0, net=-85.0, carried_net=-85.0, raw_net=0.0)
    (point,) = stage_engine.points_for(conn, rule, clock, TIER)
    assert point.net == 0.0 and point.carried_net == 0.0 and point.exposure is False
    assert g.exposure_series([point]) == []                    # never a zero nobody measured


def test_a_judged_session_before_the_clock_paid_out_an_older_degraded_net(conn):
    rule = facts("watched", status="observed")
    d = days(8)
    put_row(conn, rule, d[0], judged=0, exposure=0, lots=0, net=None, carried_net=None,
            closed_net=None, raw_net=-50.0)
    put_row(conn, rule, d[1], net=-50.0, carried_net=-50.0)         # pays the -50 out
    put_row(conn, rule, d[2], judged=0, exposure=0, lots=0, net=None, carried_net=None,
            closed_net=None, raw_net=-85.0)
    gate(conn, [rule], d[2])
    clock = stage_engine.clock_instant(conn, "watched", 1)
    put_row(conn, rule, d[3], judged=0, exposure=0, lots=0, net=None, carried_net=None,
            closed_net=None, raw_net=-20.0)                         # degraded AFTER the clock
    put_row(conn, rule, d[4], net=-75.0, carried_net=-105.0, raw_net=30.0)
    assert stage_engine.pre_clock_carry(conn, rule, clock, TIER) == -85.0   # not -135
    judged = [p for p in stage_engine.points_for(conn, rule, clock, TIER) if p.judged]
    assert [(p.net, p.carried_net) for p in judged] == [(10.0, -20.0)]   # -85 removed, -20 stays


def test_closed_net_counted_a_lot_opened_before_the_clock(conn):
    rule = facts("watched", status="observed")
    d = days(6)
    put_row(conn, rule, d[0], net=0.0)
    put_row(conn, rule, d[1], net=0.0)
    gate(conn, [rule], d[1])
    clock = stage_engine.clock_instant(conn, "watched", 1)
    put_row(conn, rule, d[2], net=40.0, closed_net=40.0)
    put_row(conn, rule, d[3], net=10.0, closed_net=10.0)
    lot = {"rule_id": "watched", "version": 1, "tier": TIER, "status": "closed", "counted": 1}
    loop_db.insert_rows(conn, "lot", [
        {**lot, "session_date": d[2].isoformat(), "lot_no": 1, "opened_session": d[0].isoformat(),
         "pnl": 40.0},                                         # opened before the clock
        {**lot, "session_date": d[3].isoformat(), "lot_no": 2, "opened_session": d[2].isoformat(),
         "pnl": 10.0}])
    points = stage_engine.points_for(conn, rule, clock, TIER)
    assert [(p.session, p.closed_net) for p in points] == [(d[2], 0.0), (d[3], 10.0)]


# ---------------------------------------------------------------------------- S2: the slots
def slot_rows(conn):
    return conn.execute("SELECT slot_no, rule_id, left_at IS NULL FROM slot "
                        "ORDER BY slot_no, entered_at").fetchall()


def seven_candidates(conn):
    rules = [facts(f"rule_{i}", registered_at=REGISTERED + dt.timedelta(minutes=i))
             for i in range(7)]
    gate(conn, rules, START)
    return rules


def retire_by_hand(conn, rule_id, day):
    conn.execute("INSERT INTO stage(rule_id, version, rule_hash, stage, entered_at, reason) "
                 "VALUES (?, 1, 'h', 'RETIRED', ?, 'test')",
                 (rule_id, loop_db.utc_iso(session_for(day).close + dt.timedelta(minutes=5))))


def spend(conn, rule_id, looks):
    for look in looks:
        conn.execute("INSERT INTO judgement(rule_id, version, rule_hash, look, session_date, "
                     "result) VALUES (?, 1, 'h', ?, '2027-01-04', 'fail')", (rule_id, look))


def test_each_s4_entry_got_the_lowest_free_slot(conn):
    seven_candidates(conn)
    assert [(n, r) for n, r, _o in slot_rows(conn)] == [(i + 1, f"rule_{i}") for i in range(7)]


def test_a_refill_used_judgements_its_predecessor_had_spent(conn):
    rules = seven_candidates(conn)
    waiting = facts("waiting", status="observed", registered_at=REGISTERED)
    spend(conn, "rule_0", [1, 2])                       # slot 1's two judgements are gone
    retire_by_hand(conn, "rule_0", START)
    nxt = days(2)[1]
    gate(conn, [*rules, waiting], nxt)
    assert stage_names(conn, "waiting") == ["S0"]       # slot 1 has none left to give: no refill
    assert all(r != "waiting" for _n, r, _o in slot_rows(conn))


def test_a_refill_was_given_the_judgements_its_predecessor_did_not_spend(conn):
    rules = seven_candidates(conn)
    waiting = facts("waiting", status="observed", registered_at=REGISTERED)
    spend(conn, "rule_0", [1])                          # one of slot 1's two is left
    retire_by_hand(conn, "rule_0", START)
    gate(conn, [*rules, waiting], days(2)[1])
    assert stage_names(conn, "waiting") == ["S0", "S4"]
    assert [n for n, r, _o in slot_rows(conn) if r == "waiting"] == [1]


def test_a_refill_took_a_second_look_the_slot_had_already_spent(conn):
    rules = seven_candidates(conn)
    refill = facts("refill", status="observed", registered_at=REGISTERED)
    spend(conn, "rule_0", [1])
    retire_by_hand(conn, "rule_0", START)
    first_night = days(2)[1]
    gate(conn, [*rules, refill], first_night)           # the refill takes slot 1
    clock = stage_engine.clock_instant(conn, "refill", 1)
    rng = random.Random(11)
    raw = [rng.gauss(0.0, 100.0) for _ in range(200)]
    centre = sum(raw) / len(raw)
    nets = [x - centre + 12.7 for x in raw]             # t about 1.8: looks 1 and 2 are both due
    after = days(200, first_night + dt.timedelta(days=1))
    cal = put_sessions(conn, refill, nets, first=after[0])
    put_closes(conn, cal)
    pass_canary(conn)
    gate(conn, [*rules, refill], cal[-1])               # look 1: slot spent 1 -> 2
    ev = gate(conn, [*rules, refill], cal[-1])          # look 2: the slot has none left
    assert clock is not None
    assert [r[2] for r in conn.execute("SELECT rule_id, version, look FROM judgement WHERE "
                                       "rule_id = 'refill'")] == [1]
    # a refill with no judgement left in its slot is retired, not left to wait for ever (N-a), and
    # the reason counts what its earlier rules spent apart from what it spent itself
    assert [r[0] for r in ev.retired] == ["refill"]
    reason = ev.retired[0][2]
    assert "no judgement left in its slot" in reason
    assert "1 spent by its earlier rules" in reason and "1 by this rule" in reason
    assert stage_names(conn, "refill")[-1] == "RETIRED"
    assert conn.execute("SELECT left_at IS NOT NULL FROM slot WHERE rule_id = 'refill'"
                        ).fetchone() == (1,)


def test_a_refill_with_no_judgement_left_in_its_slot_waited_for_ever(conn):
    # the slot's two judgements were spent by its earlier rules AFTER this one had entered it
    rules = seven_candidates(conn)
    refill = facts("refill", status="observed", registered_at=REGISTERED)
    spend(conn, "rule_0", [1])
    retire_by_hand(conn, "rule_0", START)
    first_night = days(2)[1]
    gate(conn, [*rules, refill], first_night)
    spend(conn, "rule_0", [2])                          # a late write by the predecessor's own look
    rng = random.Random(3)
    nets = [rng.gauss(90.0, 60.0) for _ in range(100)]
    cal = put_sessions(conn, refill, nets, first=days(100, first_night + dt.timedelta(days=1))[0])
    put_closes(conn, cal)
    pass_canary(conn)
    ev = gate(conn, [*rules, refill], cal[-1])
    assert [r[0] for r in ev.retired] == ["refill"] and ev.judged == []
    assert "2 spent by its earlier rules and 0 by this rule" in ev.retired[0][2]


def test_a_rule_retired_at_a_list_c_completion_took_its_second_look_the_same_night(conn):
    rule = facts(overnight=False, max_hold=370,
                 paper_setting={"key": "long_term_max_fires_per_day", "value": 1})
    rng = random.Random(2)
    first = [rng.gauss(90.0, 60.0) for _ in range(100)]
    cal = put_sessions(conn, rule, first)
    put_closes(conn, days(260))
    pass_canary(conn)
    gate(conn, [rule], cal[-1])                                 # look 1: pending list C
    assert conn.execute("SELECT result FROM judgement").fetchone() == ("pending_list_c",)
    later = [rng.gauss(-70.0, 60.0) for _ in range(150)]
    cal2 = put_sessions(conn, rule, later, first=days(101)[-1])
    ev = gate(conn, [rule], cal2[-1], list_c=lambda r, v: g.ListC(mean=15.0, sessions=30))
    # completing look 1 now reads t under 1.28 (the series turned): the rule retires at look 1 and
    # must not go on to take look 2 in the same night
    assert [r[0] for r in ev.retired] == ["rule_a"] and "no second look" in ev.retired[0][2]
    assert [j[2] for j in ev.judged] == [1]
    assert conn.execute("SELECT look FROM judgement ORDER BY look").fetchall() == [(1,)]
    assert stage_names(conn, "rule_a")[-1] == "RETIRED"


def test_a_superseded_version_kept_its_slot_without_a_word(conn):
    v1 = facts("rule_a")
    gate(conn, [v1], START)
    assert [(n, r) for n, r, _o in slot_rows(conn)] == [(1, "rule_a")]
    v2 = facts("rule_a", version=2, registered_at=REGISTERED + dt.timedelta(hours=12))
    gate(conn, [v2], days(2)[1])
    rows = stage_engine.stage_rows(conn, "rule_a", 1)
    assert rows[-1][1] == "SUPERSEDED" and "superseded by v2" in rows[-1][2]
    assert [(n, v) for n, v in conn.execute("SELECT slot_no, version FROM slot ORDER BY entered_at"
                                            ).fetchall()] == [(1, 1), (1, 2)]
    assert conn.execute("SELECT left_at IS NOT NULL FROM slot WHERE version = 1").fetchone() == (1,)
    assert stage_names(conn, "rule_a") == ["S4", "SUPERSEDED"]


# --------------------------------------------------------------------- S3: the canary seed
def canary_result(*, passed, complete=True, series=10_000):
    return stats.CanaryResult(series, stats.S6_ALPHA_ONE_SIDED, 46, {}, {}, passed, complete, (),
                              passed and complete)


def test_a_failed_canary_was_replaced_by_a_rerun_with_another_seed(conn):
    assert stage_engine.record_canary(conn, canary_result(passed=False), now=REGISTERED,
                                      seed=stage_engine.REGISTERED_CANARY_SEED) is False
    with pytest.raises(ValueError, match="reason"):
        stage_engine.record_canary(conn, canary_result(passed=True), now=REGISTERED, seed=7)
    kept = stage_engine.record_canary(conn, canary_result(passed=True), now=REGISTERED, seed=7,
                                      reason="the first run failed by chance")
    assert kept is False                                  # kept in the record, never the verdict
    assert stage_engine.canary_passed(conn) is False
    assert conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'canary_run:%'"
                        ).fetchone() == (2,)               # every run is kept


def test_a_rerun_at_the_registered_seed_replaced_the_first_complete_verdict(conn):
    seed = stage_engine.REGISTERED_CANARY_SEED
    stage_engine.record_canary(conn, canary_result(passed=False), now=REGISTERED, seed=seed)
    stage_engine.record_canary(conn, canary_result(passed=True),
                               now=REGISTERED + dt.timedelta(hours=1), seed=seed)
    assert stage_engine.canary_passed(conn) is False       # the FIRST complete run decides


def test_an_incomplete_canary_run_was_the_first_complete_one(conn):
    seed = stage_engine.REGISTERED_CANARY_SEED
    stage_engine.record_canary(conn, canary_result(passed=False, complete=False, series=12),
                               now=REGISTERED, seed=seed)
    assert stage_engine.canary_passed(conn) is False
    stage_engine.record_canary(conn, canary_result(passed=True),
                               now=REGISTERED + dt.timedelta(hours=1), seed=seed)
    assert stage_engine.canary_passed(conn) is True


# ---------------------------------------------------------------- S5: the volatility calendar
def test_the_volatility_calendar_was_chosen_by_a_chain_and_not_by_a_reading(conn):
    d = days(4)
    for i, (recorded, vol) in enumerate(((1, 0.011), (0, 0.020), (0, None), (1, None))):
        conn.execute("INSERT INTO session(session_date, tier, recorded, judged, realised_vol) "
                     "VALUES (?, ?, ?, 0, ?)", (d[i].isoformat(), TIER, recorded, vol))
    cal = stage_engine.volatility_calendar(conn, REGISTERED)
    assert [(c.session, c.realised_vol) for c in cal] == [(d[0], 0.011), (d[1], 0.020)]
