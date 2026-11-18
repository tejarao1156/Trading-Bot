"""The learner's review fixes F1-F13 (LEARNING-LOOP T3.3, 18 Nov 2026).

Each test is named after the mistake the adversarial review found. The first version of the
analyser tested lots as if independent, moved its split every month, learned from lots that closed
in degraded sessions, let a child fall in a dead family its parent was not in, and superseded a
parent that was still in the forward test. The null-world rate (F1) is in
``tests/test_rule_learner_null_world.py``.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import drift, learner, loop_db, stage_engine
from tests._learner_support import (
    NOW,
    TIER,
    World,
    low_delta_loses,
    no_effect,
    sessions_from,
)
from tests._rule_loop_support import real_dead_families
from tests._rule_replay_support import make_frozen, make_rule

FIRST = dt.date(2026, 9, 14)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def build(world: World, *, pnl=low_delta_loses, sessions: int = 50, per_day: int = 6,
          seed: str = "long_term@one_a_day", **kw):
    rule = world.register(seed)
    days = sessions_from(FIRST, sessions)
    world.sessions(days)
    world.lots(rule, days, per_day=per_day, pnl=pnl, **kw)
    return rule


def learner_versions(world: World):
    return [r for r in world.registry() if r.origin == "learner"]


# =============================================================== F1: the session is the unit
def test_the_clustered_statistic_was_not_the_welch_variance_when_every_lot_is_its_own_cluster():
    """With one lot to a cluster the cluster-robust variance has a closed form from the groups'
    own variances: ``((n1 - 1) / n1 * s1 ** 2 / n1 + (n2 - 1) / n2 * s2 ** 2 / n2) * G / (G - 1)``.
    Derived apart from the code, so the code is checked against something it is not."""
    rng = random.Random(11)
    low = [(rng.gauss(5, 30), f"l{i}") for i in range(40)]
    high = [(rng.gauss(-3, 40), f"h{i}") for i in range(55)]
    n1, n2, g = len(low), len(high), len(low) + len(high)
    a, b = [y for y, _ in low], [y for y, _ in high]
    m1, m2 = sum(a) / n1, sum(b) / n2
    s1 = sum((y - m1) ** 2 for y in a) / (n1 - 1)
    s2 = sum((y - m2) ** 2 for y in b) / (n2 - 1)
    variance = ((n1 - 1) / n1 * s1 / n1 + (n2 - 1) / n2 * s2 / n2) * g / (g - 1)
    t, p, df = learner.clustered_p(low, high)
    assert df == g - 1
    assert t == pytest.approx((m1 - m2) / math.sqrt(variance))
    assert p == pytest.approx(2 * stats.student_t_sf(abs(t), g - 1))


def test_a_clustered_one_sided_p_did_not_add_up_with_its_other_side_or_its_two_sided_p():
    rng = random.Random(3)
    low = [(rng.gauss(10, 30), str(i % 20)) for i in range(60)]
    high = [(rng.gauss(0, 30), str(i % 20)) for i in range(60)]
    _t, two, _df = learner.clustered_p(low, high)
    _t, above, _df = learner.clustered_p(low, high, sign=1)
    _t, below, _df = learner.clustered_p(low, high, sign=-1)
    assert above + below == pytest.approx(1.0)
    assert two == pytest.approx(2 * min(above, below))


def test_a_shared_session_shift_was_read_as_thirty_independent_lots():
    """Two groups with the same lots-level noise: one made of whole sessions that share a large
    shift, the other of sessions that do not. The clustered p is far larger than the lot-level p
    for the same numbers, because 15 sessions are 15 observations, not 75 lots."""
    rng = random.Random(5)
    low = [(40.0 * s + rng.gauss(0, 5), f"s{s}") for s in range(15) for _ in range(5)]
    high = [(-40.0 * s + rng.gauss(0, 5), f"t{s}") for s in range(15) for _ in range(5)]
    _t, clustered, _df = learner.clustered_p(low, high)
    lots_level = stats.student_t_sf(
        abs(learner._mean(low) - learner._mean(high)) / math.sqrt(
            sum((y - learner._mean(low)) ** 2 for y, _ in low) / 74 / 75
            + sum((y - learner._mean(high)) ** 2 for y, _ in high) / 74 / 75), 148) * 2
    assert clustered > 100 * lots_level


@pytest.mark.parametrize("low,high", [
    ([(1.0, "a")], [(2.0, "b"), (3.0, "c")]),
    ([(1.0, "a"), (2.0, "a")], [(3.0, "a"), (4.0, "a")]),
    ([(1.0, "a"), (2.0, "b")], [(3.0, "a"), (4.0, "b")])])
def test_a_clustered_test_was_made_with_too_few_lots_or_clusters(low, high):
    with pytest.raises(ValueError):
        learner.clustered_p(low, high)


def test_a_series_with_no_spread_was_a_pass():
    flat = [(7.0, str(i)) for i in range(20)]
    assert learner.clustered_p(flat, flat) == (0.0, 1.0, 19)


def test_thirty_lots_of_three_sessions_were_called_enough(world):
    """The floor is 30 lots AND 15 sessions a cell: 300 lots in 5 sessions fill four cells of 30
    and are 5 observations."""
    rule = build(world, sessions=5, per_day=60, gap_minutes=1)
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    windows = learner.split_windows(lots)
    assert len(lots) == 300 and learner.testable_splits(windows, learner.allowed_variables()) == []
    out = world.run()
    assert out.status == "insufficient"
    assert any(f"{learner.CLUSTERS_PER_CELL} sessions" in line for line in out.reads), out.reads
    assert learner.CLUSTERS_PER_CELL == stats.MIN_TRADING_DAYS == 15


def test_a_cell_with_fourteen_sessions_was_tested():
    """29 lots in a cell and 14 sessions are both one short: a cell needs 30 and 15."""
    low = [(1.0, str(i % 14)) for i in range(40)]
    ok = [(1.0, str(i % 15)) for i in range(40)]
    assert not learner._cell_ok(low) and learner._cell_ok(ok)
    assert not learner._cell_ok([(1.0, str(i % 15)) for i in range(29)])


def test_a_rule_whose_lots_close_in_their_own_session_was_clustered_by_week(world):
    """No lot is held over a session: the cluster is the session itself (an ISO date)."""
    same = build(world)
    lots, _ = learner.closed_lots(world.conn, same.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    assert {lot.cluster for lot in lots} == {lot.opened_session.isoformat() for lot in lots}


def test_a_lot_held_over_a_session_was_clustered_by_its_session(tmp_path):
    w = World(tmp_path)
    try:
        rule = build(w, hold_days=1)
        lots, _ = learner.closed_lots(w.conn, rule.rule_id, 1, TIER,
                                      as_of=learner.as_of_cutoff(w.conn))
        assert lots and all(len(lot.cluster) == 8 and "-W" in lot.cluster for lot in lots)
        for lot in lots:
            year, week, _day = lot.opened_session.isocalendar()
            assert lot.cluster == f"{year}-W{week:02d}"
    finally:
        w.close()


def test_a_fit_lot_that_shared_a_week_with_a_confirm_lot_stayed_in_the_fit(tmp_path):
    w = World(tmp_path)
    try:
        rule = build(w, hold_days=1)
        lots, _ = learner.closed_lots(w.conn, rule.rule_id, 1, TIER,
                                      as_of=learner.as_of_cutoff(w.conn))
        windows = learner.split_windows(lots)
        fit_clusters = {lot.cluster for lot in windows.fit}
        confirm_clusters = {lot.cluster for lot in windows.confirm}
        assert fit_clusters.isdisjoint(confirm_clusters) and windows.purged > 0
    finally:
        w.close()


# ================================================================= F2: the split is frozen
def two_months(world: World):
    rule = world.register()
    d1 = sessions_from(FIRST, 50)
    world.sessions(d1)
    world.lots(rule, d1, per_day=6, pnl=no_effect, seed=3)
    first = world.run(now=dt.datetime(2026, 12, 3, 18, 0, tzinfo=ET))
    d2 = sessions_from(d1[-1] + dt.timedelta(days=1), 25)
    world.sessions(d2)
    world.lots(rule, d2, per_day=6, pnl=no_effect, seed=4)
    second = world.run(now=dt.datetime(2027, 1, 5, 18, 0, tzinfo=ET))
    return rule, d1, d2, first, second


def test_the_split_moved_with_the_data_every_month(world):
    """The first run set the boundary at the 30th of 50 sessions. 25 more sessions arrive; a split
    that is redrawn would put it at the 45th of 75 and fit on sessions that confirmed in month 1."""
    rule, d1, _d2, first, second = two_months(world)
    runs = world.state()["runs"]
    key = f"{rule.rule_id}.v1"
    assert len(runs) == 2, (first.reads, second.reads)
    one, two = runs[0]["windows"][key], runs[1]["windows"][key]
    assert one["boundary"] == d1[29].isoformat() and one["boundary_frozen_from_an_earlier_run"] is False
    assert two["boundary"] == one["boundary"] and two["boundary_frozen_from_an_earlier_run"] is True
    assert two["fit_sessions"] == one["fit_sessions"] == 30
    assert world.state()["frozen"][key]["boundary"] == one["boundary"]


def test_the_second_run_confirmed_on_sessions_that_had_already_confirmed(world):
    """Month 2 confirms only on sessions opened after month 1's as-of date: the 25 new ones. The 20
    that confirmed in month 1 (and the 30 that were fitted) are not confirmation again."""
    rule, d1, d2, _first, _second = two_months(world)
    key = f"{rule.rule_id}.v1"
    run1, run2 = world.state()["runs"]
    through = world.state()["frozen"][key]["confirm_through"]
    assert through == dt.datetime.fromisoformat(run2["as_of"]).astimezone(ET).date().isoformat()
    first_as_of = dt.datetime.fromisoformat(run1["as_of"]).astimezone(ET).date()
    assert first_as_of == d1[-1]
    assert run2["windows"][key]["confirm_sessions"] == 25
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    windows = learner.split_windows(lots, frozen_boundary=d1[29], confirm_after=first_as_of)
    assert {lot.opened_session for lot in windows.confirm} == set(d2)
    assert all(lot.opened_session <= d1[29] for lot in windows.fit)
    consumed = set(d1[30:])
    assert not consumed & {lot.opened_session for lot in windows.fit + windows.confirm}


def test_the_family_grew_over_the_same_fit_data_each_month(world):
    _rule, _d1, _d2, first, second = two_months(world)
    runs = world.state()["runs"]
    assert runs[1]["family_before"] == runs[0]["family_after"] == first.tested
    assert world.state()["tested_total"] == first.tested + second.tested


def test_a_thin_new_confirm_window_ran_on_old_sessions(world):
    """Five new sessions are far under 15 a cell: the second month reads insufficient, says the
    window is new since the last run, and does not spend the month."""
    rule = world.register()
    d1 = sessions_from(FIRST, 50)
    world.sessions(d1)
    world.lots(rule, d1, per_day=6, pnl=no_effect, seed=3)
    world.run(now=dt.datetime(2026, 12, 3, 18, 0, tzinfo=ET))
    d2 = sessions_from(d1[-1] + dt.timedelta(days=1), 5)
    world.sessions(d2)
    world.lots(rule, d2, per_day=6, pnl=no_effect, seed=4)
    out = world.run(now=dt.datetime(2027, 1, 5, 18, 0, tzinfo=ET))
    assert out.status == "insufficient" and len(world.state()["runs"]) == 1
    assert any("new since the last run" in line for line in out.reads), out.reads


def test_a_new_version_inherited_its_parents_frozen_boundary(world):
    """A learner version is a different rule version with its own lots: its own split, set at its
    own first run, never its parent's boundary."""
    build(world)
    world.run()
    state = world.state()
    assert list(state["frozen"]) == ["long_term@one_a_day.v1"]


# ============================================================== F3: degraded closes are left out
def test_a_lot_that_closed_in_a_degraded_session_was_learned_from(world):
    rule = build(world, sessions=12, per_day=2, hold_days=1, pnl=no_effect)
    days = sessions_from(FIRST, 12)
    world.conn.execute("UPDATE session SET judged = 0, coverage = 0.40 WHERE session_date > ?",
                       (days[0].isoformat(),))
    lots, left = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                     as_of=learner.as_of_cutoff(world.conn))
    assert lots == [], "every close is in a degraded session"
    assert left.get("opened or closed in a degraded session (not judged)", 0) > 0
    assert not any(lot.closed_at.astimezone(ET).date() > days[0] for lot in lots)


def test_a_lot_opened_in_a_degraded_session_with_no_not_counted_flag_was_learned_from(world):
    rule = build(world, sessions=12, per_day=2, pnl=no_effect)
    days = sessions_from(FIRST, 12)
    world.conn.execute("UPDATE session SET judged = 0 WHERE session_date = ?", (days[3].isoformat(),))
    lots, left = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                     as_of=learner.as_of_cutoff(world.conn))
    assert len(lots) == 22 and left == {"opened or closed in a degraded session (not judged)": 2}
    assert days[3] not in {lot.opened_session for lot in lots}


def test_a_lot_from_a_session_whose_bars_were_late_was_learned_from(world):
    rule = build(world, sessions=12, per_day=2, pnl=no_effect)
    days = sessions_from(FIRST, 12)
    world.conn.execute("UPDATE session SET not_point_in_time = 1 WHERE session_date IN (?, ?)",
                       (days[0].isoformat(), days[1].isoformat()))
    lots, left = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                     as_of=learner.as_of_cutoff(world.conn))
    assert len(lots) == 20
    assert left == {"opened or closed in a session whose bars were not point-in-time": 4}


def test_a_lot_whose_session_had_no_row_was_learned_from(world):
    rule = build(world, sessions=12, per_day=2, pnl=no_effect)
    days = sessions_from(FIRST, 12)
    world.conn.execute("DELETE FROM session WHERE session_date = ?", (days[5].isoformat(),))
    lots, left = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                     as_of=learner.as_of_cutoff(world.conn))
    assert days[5] not in {lot.opened_session for lot in lots}
    assert left == {"opened or closed in a session with no row": 2}


def test_the_mistake_report_counted_a_degraded_close(world):
    rule = build(world, sessions=30, per_day=2, hold_days=1, pnl=no_effect)
    days = sessions_from(FIRST, 30)
    world.conn.execute("UPDATE session SET judged = 0 WHERE session_date > ?", (days[0].isoformat(),))
    text = learner.mistake_text(world.conn, rule.rule_id, 1, TIER)
    assert text.startswith("insufficient: 0 closed lots, floor 30")
    assert "degraded session" in text


# =========================================================== F4: a child in a new dead family
def test_a_child_that_fell_in_a_dead_family_its_parent_was_not_in_was_registered():
    parent = make_rule("opening_drive@trendhold", make_frozen())
    dead = real_dead_families()
    assert dead.matching(parent.data) == ["exit_tuning_on_current_entries"]
    version, detail, why = learner.build_version(
        parent, learner.VARIABLES["dte"], 45.0, -1, [], dead_families=dead, effects=(-30.0, -25.0))
    assert version is None and detail["proposed"] == 15.0
    assert "falls in dead families" in why and "opening_drive_on_longer_contracts" in why
    assert "its parent does not" in why and "exit_tuning_on_current_entries" in why


def test_a_child_that_stayed_in_its_parents_dead_families_was_refused_with_the_new_ones():
    """The refusal is the NEW family, not the parent's own: a split that keeps dte_min under 14 gives
    a child in exactly the parent's one family, and it is written (with the parent's reason)."""
    parent = make_rule("opening_drive@trendhold", make_frozen())
    dead = real_dead_families()
    version, _detail, why = learner.build_version(
        parent, learner.VARIABLES["dte"], 28.0, -1, [], dead_families=dead, effects=(-30.0, -25.0))
    assert why is None and version is not None
    assert version.data["instrument"]["dte_min"] == 9
    assert dead.matching(version.data) == ["exit_tuning_on_current_entries"]
    assert "xit tuning on the current entries is a dead family" in version.data["stated_reason"]


# ============================================================== F5: a state of the wrong shape
GOOD = {"schema": learner.STATE_SCHEMA, "tested_total": 0, "runs": [], "last_check": None}
WRONG = [
    [], "text", 7, None, {},
    {**GOOD, "schema": "something/else"},
    {**GOOD, "tested_total": "5"}, {**GOOD, "tested_total": True}, {**GOOD, "tested_total": -1},
    {**GOOD, "tested_total": 1.5},
    {**GOOD, "runs": {}}, {**GOOD, "runs": "none"},
    {**GOOD, "tested_total": 1, "runs": [1]},
    {**GOOD, "tested_total": 0, "runs": [{"month": "2026-10", "tested": "x"}]},
    {**GOOD, "tested_total": 0, "runs": [{"month": "2026-10", "tested": None}]},
    {**GOOD, "tested_total": 0, "runs": [{"tested": 0}]},
    {**GOOD, "tested_total": 0, "runs": [{"month": "2026-10", "tested": 0, "finding": 5}]},
    {**GOOD, "last_check": 7}, {**GOOD, "last_check": []},
    {**GOOD, "frozen": []},
    {**GOOD, "frozen": {"k": 3}},
    {**GOOD, "frozen": {"k": {"boundary": "nope", "confirm_through": "2026-01-01"}}},
    {**GOOD, "frozen": {"k": {"boundary": "2026-01-01"}}},
]


@pytest.mark.parametrize("content", WRONG, ids=lambda c: json.dumps(c)[:60])
def test_valid_json_of_the_wrong_shape_raised_a_type_error_out_of_the_analyser(world, content):
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content))
    with pytest.raises(learner.LearnerStateDamaged):
        learner.load_state(world.out_dir)
    summary = learner.summary(world.out_dir)
    assert summary["status"] == "damaged" and "damaged" in summary["reads"]
    assert path.read_text() == json.dumps(content), "a damaged state is never overwritten"
    build(world)
    with pytest.raises(learner.LearnerStateDamaged):
        world.run()


def test_the_summary_raised_on_a_state_with_a_wrong_type_instead_of_saying_it_is_damaged(world):
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**GOOD, "tested_total": 1, "runs": [None]}))
    assert learner.summary(world.out_dir)["status"] == "damaged"


def test_a_state_from_before_the_frozen_split_was_called_damaged(world):
    """A state with no ``frozen`` key (written before the key existed) is a good state."""
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(GOOD))
    assert learner.load_state(world.out_dir)["frozen"] == {}


# ===================================================================== F5/F8: the drift line
def test_the_bought_cache_was_scanned_while_the_bought_replay_is_not_built(world, monkeypatch):
    from tbot.shadow_learning.rules.research import nightly as n

    def boom(*_a, **_k):
        raise AssertionError("the bought-data cache was scanned")

    monkeypatch.setattr(drift, "bought_sessions", boom)
    cfg = n.NightlyConfig(out_dir=world.out_dir, data_dir=world.root, book_root=world.root,
                          rules_root=world.rules_root, trials_json=world.trials,
                          config_cache=world.root / "c.json", bought_cache=world.root / "cache")
    out = n._tier_drift(world.conn, cfg)
    assert out["status"] == "insufficient" and out["sessions"] == 0 and out["scanned"] is False
    assert "bought-tier replay of the controls (T1.4 bought.py) is not built" in out["reads"]
    assert "not scanned" in out["reads"]


def test_a_failing_cache_scan_stopped_the_report(world, monkeypatch):
    """With a bought replay the cache is scanned, and a failure of the scan is said in the line."""
    from tbot.shadow_learning.rules.research import nightly as n

    def boom(_cache):
        raise RuntimeError("an unreadable cache")

    monkeypatch.setattr(drift, "bought_sessions", boom)
    cfg = n.NightlyConfig(out_dir=world.out_dir, data_dir=world.root, book_root=world.root,
                          rules_root=world.rules_root, trials_json=world.trials,
                          config_cache=world.root / "c.json")
    out = n._tier_drift(world.conn, cfg, bought_replay=lambda day: {})
    assert out["status"] == "insufficient" and "RuntimeError: an unreadable cache" in out["reads"]


# ================================================================ F7: the tests that were missing
def test_a_lot_of_another_tier_was_learned_from(world):
    """The analyser reads the judging tier only: lots and exit rows of another tier for the same
    rule are not read."""
    rule = build(world, pnl=no_effect)
    as_of = learner.as_of_cutoff(world.conn)
    world.conn.execute("UPDATE lot SET tier = 'nasdaq_chain' WHERE lot_no <= 100")
    world.conn.execute("UPDATE exit_value SET tier = 'nasdaq_chain' WHERE lot_no <= 100")
    mine, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER, as_of=as_of)
    other, _ = learner.closed_lots(world.conn, rule.rule_id, 1, "nasdaq_chain", as_of=as_of)
    assert len(mine) == 200 and len(other) == 100
    assert {lot.lot_no for lot in mine}.isdisjoint({lot.lot_no for lot in other})
    assert all(lot.values["delta"] is not None for lot in mine + other)


def test_a_session_result_of_another_tier_was_read_as_the_own_book(tmp_path):
    conn = loop_db.open_db(tmp_path)
    with loop_db.transaction(conn):
        loop_db.insert_rows(conn, "session_result", [{
            "rule_id": c, "version": 1, "tier": "nasdaq_chain", "session_date": "2026-09-29",
            "judged": 1, "exposure": 1, "lots": 3, "net": 99.0, "kind": "control"}
            for c in drift.CONTROL_IDS])
    own = drift.own_replay_from_db(conn, TIER)
    assert isinstance(own(dt.date(2026, 9, 29)), drift.Unavailable)
    other = drift.own_replay_from_db(conn, "nasdaq_chain")(dt.date(2026, 9, 29))
    assert other["long_term@base"].net == 99.0
    conn.close()


def test_the_mistake_report_drew_its_line_at_30_lots_not_29(tmp_path):
    for count, text_start in ((29, "insufficient: 29 closed lots, floor 30"),
                              (30, "30 closed lots (descriptive, not a finding)")):
        w = World(tmp_path / f"n{count}")
        try:
            rule = build(w, sessions=count, per_day=1, pnl=no_effect)
            assert learner.mistake_text(w.conn, rule.rule_id, 1, TIER).startswith(text_start)
        finally:
            w.close()


def test_a_family_of_thousands_cleared_for_want_of_a_p_value_that_small(world):
    """5,000 splits already tried: a Holm family of 5,000 needs an adjusted p under 0.05, so a p of
    1e-5. A permutation test with 2,000 resamples cannot give a p under 5e-4; the t does."""
    build(world)
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        **GOOD, "tested_total": 5000,
        "runs": [{"month": "2026-10", "tested": 5000, "status": "no_finding",
                  "at": "2026-10-31T22:00:00+00:00"}]}))
    out = world.run()
    best = world.state()["runs"][-1]["best_fit"]
    assert out.family_size > 5000 and best["p_fit"] < 1e-5, best
    assert out.status == "finding", out.reads


def test_a_lot_with_no_exit_value_row_was_given_a_delta_of_zero(world):
    rule = build(world, pnl=no_effect)
    world.conn.execute("DELETE FROM exit_value WHERE lot_no <= 50")
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    unknown = [lot for lot in lots if lot.lot_no <= 50]
    assert len(unknown) == 50
    assert all(lot.values["delta"] is None and lot.values["iv"] is None for lot in unknown)
    assert all(lot.values["dte"] is not None and lot.values["cost"] is not None
               for lot in unknown)
    low, high = learner._groups(lots, "delta", 0.30)
    assert len(low) + len(high) == len(lots) - 50


# ===================================================== F9: a parent in the forward test is held
def test_a_finding_superseded_a_parent_that_was_still_in_the_forward_test(world):
    parent = build(world)
    world.stage(parent, stage_engine.S4)
    out = world.run()
    assert out.status == "finding" and out.registered is False
    assert out.finding["pending"].startswith("held:") and "forward test" in out.finding["pending"]
    assert learner_versions(world) == []
    assert [r.version for r in world.registry() if r.rule_id == parent.rule_id] == [1]
    rows = stage_engine.stage_rows(world.conn, parent.rule_id, 1)
    assert [r[1] for r in rows] == [stage_engine.S4], "the parent's stage rows were not touched"
    assert any("held:" in line for line in out.reads)
    assert world.state()["runs"][-1]["finding"]["raw"] is not None


def test_a_second_call_registered_a_finding_whose_parent_was_still_in_the_forward_test(world):
    parent = build(world)
    world.stage(parent, stage_engine.S4)
    world.run()
    again = world.run(now=NOW + dt.timedelta(days=2))
    assert again.status == "already_ran" and not again.registered and learner_versions(world) == []


def test_a_finding_stayed_held_after_its_parent_left_the_forward_test(world):
    parent = build(world)
    world.stage(parent, stage_engine.S4)
    world.run()
    world.conn.execute("DELETE FROM stage WHERE rule_id = ?", (parent.rule_id,))
    again = world.run(now=NOW + dt.timedelta(days=2))
    assert again.registered is True
    assert [(r.rule_id, r.version) for r in learner_versions(world)] == [(parent.rule_id, 2)]
    assert world.state()["runs"][-1]["finding"]["pending"] is None


def test_a_held_finding_was_registered_in_a_later_month(world):
    parent = build(world)
    world.stage(parent, stage_engine.S4)
    world.run()
    world.conn.execute("DELETE FROM stage WHERE rule_id = ?", (parent.rule_id,))
    world.run(now=NOW + dt.timedelta(days=40))
    assert [(r.rule_id, r.version) for r in learner_versions(world)] == [(parent.rule_id, 2)]


def test_a_finding_on_a_retired_parent_was_registered_over_the_retired_rule(world):
    parent = build(world)
    world.stage(parent, stage_engine.S4)
    world.run()
    out = world.run(retired={parent.rule_id}, now=NOW + dt.timedelta(days=2))
    finding = world.state()["runs"][-1]["finding"]
    assert finding["moot"] is True and finding["pending"] is None
    assert learner_versions(world) == []
    assert any("is moot" in line and "retired" in line for line in out.reads)


def test_a_parent_that_passed_s6_was_not_held(world):
    parent = build(world)
    world.stage(parent, stage_engine.S6)
    out = world.run()
    assert out.registered is False and "forward test" in out.finding["pending"]


def test_a_finding_was_held_though_its_parent_was_never_in_the_forward_test(world):
    """An observed rule waiting in S0 is not in the forward test: its child is registered at once."""
    parent = build(world, seed="long_term@trendhold")
    world.stage(parent, stage_engine.S0)
    out = world.run()
    assert out.registered is True and len(learner_versions(world)) == 1


def test_a_parent_the_stage_gates_superseded_was_read_as_in_the_forward_test(world):
    parent = build(world)
    world.stage(parent, stage_engine.S4)
    world.stage(parent, stage_engine.SUPERSEDED, at=NOW)
    assert stage_engine.stage_rows(world.conn, parent.rule_id, 1)
    assert learner._in_forward_test(world.conn, parent.rule_id, 1) is False


# =================================================== F10: the family count may not start from zero
def test_the_state_was_lost_and_the_analyser_started_the_family_again_from_zero(world):
    build(world)
    assert world.run().registered
    learner.state_path(world.out_dir).unlink()
    with pytest.raises(learner.LearnerStateDamaged) as info:
        world.run()
    assert "records no run" in str(info.value) and "learner versions" in str(info.value)
    assert len(learner_versions(world)) == 1


def test_a_fresh_install_with_no_state_was_refused(world):
    """The refusal is for a registry that holds learner versions: a fresh install has neither."""
    build(world, pnl=no_effect, sessions=20, per_day=4)
    assert world.run().status == "insufficient"


# ================================================================ F11: the flag names its limit
def test_the_flag_said_a_version_could_be_judged_in_the_period_when_it_could_only_at_best(world):
    build(world)
    finding = world.run().finding
    assert "judgeable_in_period" not in finding
    assert finding["judgeable_in_period_at_best"] is True
    assert finding["last_judgeable_registration"].startswith("2027-08")


# ==================================================================== F12: no dead helper
def test_an_unused_report_helper_was_left_in_the_module():
    from tbot.shadow_learning.rules.research import report
    assert not hasattr(report, "_closed_lots_all")


# ================================================ the statistic never saw the confirm window
def test_a_candidate_chosen_with_the_confirm_window_in_view(world):
    """A fit that is only noise but a confirm window that shows a big effect must not be confirmed:
    the fit chooses, the confirm window only tests."""
    def pnl(_i, delta, day, rng):
        effect = -60.0 if (delta <= 0.30 and day >= sessions_from(FIRST, 50)[30]) else 20.0
        return effect + rng.gauss(0.0, 30.0)

    build(world, pnl=pnl)
    out = world.run()
    assert out.status == "no_finding" and learner_versions(world) == []


def test_the_confirm_test_ran_more_than_once_or_before_the_fit_tests_were_done(world, monkeypatch):
    seen: list[str] = []
    real = learner.clustered_p

    def spy(low, high, *, sign=0):
        seen.append("confirm" if sign else "fit")
        return real(low, high, sign=sign)

    monkeypatch.setattr(learner, "clustered_p", spy)
    build(world)
    world.run()
    assert seen.count("confirm") == 1, "one confirmation a run"
    assert seen.index("confirm") == len(seen) - 1, "after every fit test"
