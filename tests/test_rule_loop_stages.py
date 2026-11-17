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
def conn(tmp_path):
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
    stage_engine.record_canary(conn, CANARY, now=REGISTERED, seed=1)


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


def test_the_second_look_was_taken_though_t_was_under_1_28(conn):
    rule = facts()
    cal = days(200)
    rng = random.Random(5)
    nets = [rng.gauss(0.0, 60.0) for _ in range(200)]          # no edge: t is about 0
    put_sessions(conn, rule, nets)
    put_closes(conn, cal)
    pass_canary(conn)
    gate(conn, [rule], cal[99])                                # look 1 is due
    assert stage_engine.judgement_count(conn) == 1
    ev = gate(conn, [rule], cal[-1])
    assert stage_engine.judgement_count(conn) == 1             # no second look was spent
    assert ev.retired and "no second look" in ev.retired[0][2]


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
    stage_engine.record_canary(conn, incomplete, now=REGISTERED, seed=1)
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
