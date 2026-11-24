"""The learn-from-mistakes analyser (LEARNING-LOOP T3.3, 17 Nov 2026).

Every test is named after the mistake it guards. The lots are fabricated straight into a loop
database (``tests/_learner_support.py``); the analyser reads only that database and the registry.
Nothing here touches ``~/.trading-bot``.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import random

import pytest

from tbot.market_calendar import session_for
from tbot.shadow_learning.rules import interpret, stats, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.research import learner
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
          seed: str = "long_term@one_a_day", **kw) -> sc.Rule:
    """A registered rule with ``sessions`` sessions of ``per_day`` closed lots each."""
    rule = world.register(seed)
    days = sessions_from(FIRST, sessions)
    world.sessions(days)
    world.lots(rule, days, per_day=per_day, pnl=pnl, **kw)
    return rule


def versions(world: World, rule_id: str) -> list[sc.Rule]:
    return sorted((r for r in world.registry() if r.rule_id == rule_id), key=lambda r: r.version)


# ------------------------------------------------------------------------------ the floors
def test_a_split_below_30_lots_a_side_was_tested_and_a_finding_made(world):
    """80 closed lots cannot fill four cells of 30: the analyser says so and writes only that."""
    build(world, sessions=20, per_day=4)                        # 80 lots
    out = world.run()
    assert out.status == "insufficient" and out.tested == 0
    state = world.state()
    assert state["runs"] == [] and state["tested_total"] == 0
    assert state["last_check"]["status"] == "insufficient"
    assert any("insufficient" in line for line in state["last_check"]["reads"])
    assert len(versions(world, "long_term@one_a_day")) == 1


def test_a_split_with_a_thin_cell_was_tested_though_the_total_was_enough(world):
    """150 lots in total are not enough if the cells of one split are thin: a split is tested only
    when all four cells (low or high side, fit or confirm window) hold 30."""
    rule = build(world, sessions=50, per_day=6)
    as_of = learner.as_of_cutoff(world.conn)
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, rule.version, TIER, as_of=as_of)
    windows = learner.split_windows(lots)
    splits = {(v.name, t) for v, t in learner.testable_splits(windows, learner.allowed_variables())}
    assert ("delta", 0.3) in splits and ("delta", 0.4) in splits
    assert ("delta", 0.1) not in splits and ("delta", 0.2) not in splits, \
        "0.2 puts only 24 confirm lots on its low side"
    for variable, threshold in learner.testable_splits(windows, learner.allowed_variables()):
        for window in (windows.fit, windows.confirm):
            low, high = learner._groups(window, variable.name, threshold)
            assert min(len(low), len(high)) >= learner.LOTS_PER_SIDE


def test_the_floor_is_30_lots_a_cell_not_29():
    assert learner.LOTS_PER_SIDE == stats.MIN_INDEPENDENT == 30
    assert learner.MIN_LOTS_TO_TRY == 120


# ---------------------------------------------------------------------------- a real finding
def test_a_real_split_did_not_become_an_observed_learner_version_a_third_of_the_way(world):
    parent = build(world)
    out = world.run()
    assert out.status == "finding" and out.registered, out.reads
    new = versions(world, parent.rule_id)[-1]
    assert new.version == 2 and new.origin == "learner" and new.status_wanted == "observed"
    assert new.data["paper_setting"] is None
    assert new.data["parent"] == parent.rule_hash
    # delta at or under 0.30 lost: delta_min 0.08 moves a third of the way to 0.30, then snaps to
    # the 0.05 step: 0.08 + 0.22 / 3 = 0.1533 -> 0.15. Never the whole way (0.30).
    assert new.data["instrument"]["delta_min"] == pytest.approx(0.15)
    assert new.data["instrument"]["delta_min"] != 0.30
    changed = {k: (parent.data[k], new.data[k]) for k in ("entry", "instrument", "exit", "risk")
               if parent.data[k] != new.data[k]}
    assert set(changed) == {"instrument"}, "only the one parameter moved"
    assert new.data["frozen_config"]["values"] == parent.data["frozen_config"]["values"]
    assert "Learner finding" in new.data["hypothesis"]
    # the parent's reason says it enters S4 directly as a copy of a live rule; the child does not
    assert "enters S4 directly" in parent.data["stated_reason"]
    assert "enters S4 directly" not in new.data["stated_reason"]
    assert "Learner version: observed" in new.data["stated_reason"]
    assert "Kill rule (S5, gates.py)" in new.data["stated_reason"]
    assert isinstance(interpret.plan_for(new), interpret.Plan)


def test_the_new_version_carried_a_paper_setting_or_a_candidate_status(world):
    """A learner's version may never reach paper: no paper_setting, and ``observed`` only. A
    rule that names a machine ancestor may not carry a setting later either (the store)."""
    build(world, seed="long_term@one_a_day")
    world.run()
    new = versions(world, "long_term@one_a_day")[-1]
    assert new.data["paper_setting"] is None and new.status_wanted == "observed"
    wants_setting = json.loads(json.dumps(new.data))
    wants_setting["paper_setting"] = {"key": "long_term_max_fires_per_day", "value": 1}
    assert isinstance(sc.validate_rule(wants_setting, registered=True), sc.Refusal)
    wants_candidate = json.loads(json.dumps(new.data))
    wants_candidate["status_wanted"] = "candidate"
    assert isinstance(sc.validate_rule(wants_candidate, registered=True), sc.Refusal)


def test_a_no_effect_world_produced_a_finding(world):
    build(world, pnl=no_effect)
    out = world.run()
    assert out.status == "no_finding" and out.finding is None
    state = world.state()
    assert state["runs"][-1]["status"] in ("no_finding", "not_confirmed")
    assert len(versions(world, "long_term@one_a_day")) == 1
    assert state["tested_total"] == out.tested > 0


# -------------------------------------------------------------------------------- the family
def test_a_p_just_under_the_holm_line_was_not_a_candidate_on_a_first_run(world, monkeypatch):
    """With nothing tried before, a p of 0.049 over the splits of this run adjusts to just under
    0.05: a candidate. (The next test puts 40 earlier splits in the family.)"""
    build(world)
    n_now = len(learner.testable_splits(
        learner.split_windows(learner.closed_lots(
            world.conn, "long_term@one_a_day", 1, TIER,
            as_of=learner.as_of_cutoff(world.conn))[0]), learner.allowed_variables()))
    assert n_now >= 5

    def stub(low, high, *, sign=0):
        return 4.0, 0.049 / n_now, 29

    monkeypatch.setattr(learner, "clustered_p", stub)
    out = world.run()
    assert out.family_size == n_now
    assert world.state()["runs"][-1]["candidates"], "p x family just under 0.05 is a candidate"


def test_a_split_tried_on_an_earlier_run_left_the_family(world, monkeypatch):
    build(world)
    n_now = len(learner.testable_splits(
        learner.split_windows(learner.closed_lots(
            world.conn, "long_term@one_a_day", 1, TIER,
            as_of=learner.as_of_cutoff(world.conn))[0]), learner.allowed_variables()))
    # an earlier run (October) tried 40 splits; they stay in the family as p-values of 1
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": learner.STATE_SCHEMA, "tested_total": 40,
                                "runs": [{"month": "2026-10", "tested": 40, "status": "no_finding",
                                          "at": "2026-10-31T22:00:00+00:00"}],
                                "last_check": None}))
    monkeypatch.setattr(learner, "clustered_p",
                        lambda low, high, *, sign=0: (4.0, 0.049 / n_now, 29))
    out = world.run()
    assert out.family_size == n_now + 40
    run = world.state()["runs"][-1]
    assert run["family_before"] == 40 and run["family_after"] == n_now + 40
    assert run["candidates"] == [], "0.049 / n x (n + 40) is over 0.05: the finding is lost"
    assert out.status == "no_finding" and len(versions(world, "long_term@one_a_day")) == 1


def test_a_second_run_in_the_same_month_ran_the_analysis_again(world):
    build(world)
    first = world.run()
    state_after_first = world.state()
    second = world.run(now=NOW + dt.timedelta(days=3))
    assert first.status == "finding" and second.status == "already_ran"
    assert world.state()["tested_total"] == state_after_first["tested_total"]
    assert len(world.state()["runs"]) == 1
    assert len(versions(world, "long_term@one_a_day")) == 2, "no second version"


def test_a_new_month_started_a_family_from_zero(world):
    build(world, pnl=no_effect)
    first = world.run()
    second = world.run(now=NOW + dt.timedelta(days=31))
    assert second.status != "already_ran"
    assert second.family_size == first.tested + second.tested
    assert world.state()["tested_total"] == first.tested + second.tested


def test_an_insufficient_night_used_up_the_month(world):
    """Below the floors nothing is spent: the check repeats until the floors are met."""
    rule = build(world, sessions=20, per_day=4)
    assert world.run().status == "insufficient"
    days = sessions_from(dt.date(2026, 11, 20), 30)
    world.sessions(days)
    world.lots(rule, days, per_day=6, pnl=low_delta_loses, seed=5)
    again = world.run(now=NOW + dt.timedelta(days=1))
    assert again.status in ("finding", "no_finding"), "the same month, now enough lots"


# ------------------------------------------------------------------------- the confirmation
def _drift(effect_first: float, effect_second: float, cut: dt.date):
    def pnl(_i, delta, day, rng):
        effect = effect_first if day < cut else effect_second
        return (effect if delta <= 0.30 else 20.0) + rng.gauss(0.0, 30.0)
    return pnl


def _cut(sessions: int = 50, share: float = 0.6) -> dt.date:
    return sessions_from(FIRST, sessions)[int(sessions * share)]


def test_an_effect_that_vanished_on_the_confirm_window_was_a_finding(world):
    build(world, pnl=_drift(-60.0, 20.0, _cut()))
    out = world.run()
    assert out.status == "no_finding"
    run = world.state()["runs"][-1]
    assert run["status"] == "not_confirmed" and run["confirmation"]["passed"] is False
    assert len(versions(world, "long_term@one_a_day")) == 1


def test_an_effect_of_the_opposite_sign_on_the_confirm_window_was_confirmed(world):
    build(world, pnl=_drift(-60.0, 60.0, _cut()))
    run_status = world.run().status
    conf = world.state()["runs"][-1]["confirmation"]
    assert run_status == "no_finding" and conf["same_sign"] is False and conf["passed"] is False


def test_a_confirmed_effect_under_half_the_fitted_size_was_accepted(world):
    """Fit effect about -60 a lot (low side -40 against +20); confirm about -10: the p may pass but
    the size is under half, so it is not a finding."""
    build(world, pnl=_drift(-40.0, 15.0, _cut()))
    out = world.run()
    conf = world.state()["runs"][-1].get("confirmation")
    assert conf is not None and conf["at_least_half_the_size"] is False
    assert out.status == "no_finding" and conf["passed"] is False


def test_the_confirm_window_was_used_to_fit(world):
    """An effect that exists only in the newest 40% must not be found: the fit never sees it."""
    build(world, pnl=_drift(20.0, -60.0, _cut()))
    out = world.run()
    assert out.status == "no_finding"
    run = world.state()["runs"][-1]
    assert run["candidates"] == [] or run["status"] == "not_confirmed"
    assert len(versions(world, "long_term@one_a_day")) == 1


def test_the_split_boundary_read_an_outcome(world):
    """The boundary depends on session dates only: 50 sessions give 30 fit and 20 confirm."""
    rule = build(world)
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    windows = learner.split_windows(lots)
    days = sessions_from(FIRST, 50)
    assert (windows.fit_sessions, windows.confirm_sessions) == (30, 20)
    assert windows.boundary == days[29]
    assert max(lot.opened_session for lot in windows.fit) == days[29]
    assert min(lot.opened_session for lot in windows.confirm) == days[30]
    flipped = learner.split_windows([dataclasses.replace(lot, pnl=-lot.pnl) for lot in lots])
    assert flipped.boundary == windows.boundary, "the boundary does not depend on P&L"


def test_a_fit_lot_still_open_in_the_confirm_window_was_kept_in_the_fit(world):
    """A lot opened in the fit window and closed after the first confirm session opened shares its
    price path with the confirm window, so it leaves the fit."""
    rule = build(world, hold_days=3)
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    windows = learner.split_windows(lots)
    assert windows.purged > 0
    first_confirm = min(lot.opened_session for lot in windows.confirm)
    opens = session_for(first_confirm).open
    assert all(lot.closed_at < opens for lot in windows.fit)


# ------------------------------------------------------------------- what the lots must be
def test_a_modelled_close_or_a_degraded_session_lot_was_learned_from(world):
    rule = world.register()
    days = sessions_from(FIRST, 50)
    world.sessions(days)
    world.lots(rule, days, per_day=6, pnl=low_delta_loses, basis="modelled")
    as_of = learner.as_of_cutoff(world.conn)
    lots, left = learner.closed_lots(world.conn, rule.rule_id, 1, TIER, as_of=as_of)
    assert lots == [] and left == {"closed at a modelled price": 300}
    world.conn.execute("UPDATE lot SET price_basis = 'recorded', counted = 0")
    lots, left = learner.closed_lots(world.conn, rule.rule_id, 1, TIER, as_of=as_of)
    assert lots == [] and left == {"opened in a degraded session (not counted)": 300}


def test_a_lot_closed_after_the_cutoff_was_read(world):
    rule = build(world)
    cutoff = learner.as_of_cutoff(world.conn)
    lots, left = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                     as_of=cutoff - dt.timedelta(days=20))
    assert len(lots) < 300 and left.get("closed after the analysis cut-off")


def test_an_unknown_reading_was_read_as_zero(world):
    """A lot with no entry reading is left out of that variable's groups, never put in the low
    group as a delta of zero."""
    rule = build(world)
    world.conn.execute("UPDATE exit_value SET points_json = '[{\"bid\": 1.0}]' WHERE lot_no <= 100")
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    unknown = [lot for lot in lots if lot.values["delta"] is None]
    assert len(unknown) == 100
    low, high = learner._groups(lots, "delta", 0.30)
    assert len(low) + len(high) == len(lots) - 100


def test_a_puts_negative_delta_was_read_as_a_low_delta():
    """A put's delta is negative in the book: the reading is its size, as the feature says."""
    assert learner._first_reading(json.dumps([{"delta": -0.35, "iv": 0.5}])) == (0.35, 0.5)
    assert learner._first_reading("not json") == (None, None)
    assert learner._first_reading("{}") == (None, None), "a record that is not a list of points"
    assert learner._first_reading("[]") == (None, None) and learner._first_reading(None) == (
        None, None)
    assert learner._first_reading(json.dumps([{"delta": None, "iv": float("nan")}])) == (
        None, None)


# --------------------------------------------------------------------------- dead families
def test_a_dead_family_feature_was_searched():
    dead = learner.dead_features()
    # 22 Nov 2026 (vocabulary 3): the drive's own ADX is in the same dead family as adx5, so the learner may not split on it
    # 24 Nov 2026 (vocabulary 4): the 15- and 30-minute returns and the overnight gap are in direction_filters_on_tape
    assert dead == {"rsi5", "macd_hist5", "macd_hist_slope5", "adx5", "drive_adx5", "momentum_regime",
                    "move_from_open_pct", "vwap_gap_pct", "session_range_pos", "minute_of_day",
                    "ret15_pct", "ret30_pct", "gap_pct"}
    names = {v.name for v in learner.allowed_variables()}
    assert names == {"delta", "iv", "dte", "cost"}
    for variable in learner.VARIABLES.values():
        assert variable.vocabulary_feature not in dead


def test_a_feature_that_became_dead_was_still_searched(monkeypatch):
    """The dead set is read from the family predicates, so a new family that takes ``iv`` out
    takes it out of the search without an edit here."""
    patched = dict(vocab.DEAD_FAMILY_MATCH)
    patched["iv_is_dead"] = lambda rule: any(
        c["feature"] == "iv" for c in (rule.get("entry") or {}).get("conditions") or [])
    monkeypatch.setattr(vocab, "DEAD_FAMILY_MATCH", patched)
    assert "iv" in learner.dead_features()
    assert "iv" not in {v.name for v in learner.allowed_variables()}


def test_a_move_into_a_dead_family_was_registered_without_a_stated_reason(tmp_path):
    parent = make_rule("opening_drive@base", make_frozen(), rule_id="od_candidate",
                       status_wanted="candidate")
    assert parent.data["stated_reason"] is None
    lots: list = []
    version, detail, why = learner.build_version(
        parent, learner.VARIABLES["dte"], 60.0, -1, lots, dead_families=real_dead_families(),
        effects=(-30.0, -25.0))
    assert version is None and "refused" in why and "dead famil" in why.lower(), (why, detail)
    assert detail["proposed"] == 20.0


# ------------------------------------------------------------------------------ the move
def test_the_nudge_was_not_one_third_of_the_way():
    assert abs(learner.NUDGE_FRACTION - 1.0 / 3.0) < 1e-12
    assert learner.nudge_toward(0.08, 0.30) == pytest.approx(0.08 + (0.30 - 0.08) / 3.0)
    # the same expression parameter_tuner.propose_nudge uses (parameter_tuner.py:654)
    current, target = 0.5, 0.2
    assert learner.nudge_toward(current, target) == current + (target - current) / 3.0


@pytest.mark.parametrize("name,value,current,expected", [
    ("delta", 0.1533, 0.08, 0.15), ("delta", 0.175, 0.08, 0.15), ("delta", 0.1751, 0.08, 0.20),
    ("dte", 11.67, 0.0, 12.0), ("cost", 610.0, 1000.0, 600.0), ("cost", 640.0, 1000.0, 650.0),
    ("iv", 0.52, 1.3, 0.50), ("iv", 0.66, 1.3, 0.60)])
def test_the_grid_snap_went_to_a_point_off_the_grid(name, value, current, expected):
    variable = learner.VARIABLES[name]
    got = learner.snap(value, variable, current)
    assert got == pytest.approx(expected)


def test_a_snap_tie_moved_further_than_the_nudge_asked():
    """0.175 is half way between 0.15 and 0.20: the tie goes to the point nearer the current
    value (0.08), never the one further along. The same holds on the vocabulary's own grid
    (iv 0.55 is half way between 0.5 and 0.6) and on a cost step."""
    assert learner.snap(0.175, learner.VARIABLES["delta"], 0.08) == pytest.approx(0.15)
    assert learner.snap(0.175, learner.VARIABLES["delta"], 0.50) == pytest.approx(0.20)
    assert learner.snap(0.55, learner.VARIABLES["iv"], 1.3) == pytest.approx(0.60)
    assert learner.snap(0.55, learner.VARIABLES["iv"], 0.3) == pytest.approx(0.50)
    assert learner.snap(612.5, learner.VARIABLES["cost"], 1000.0) == pytest.approx(625.0)


def test_a_move_that_snapped_back_to_the_current_value_was_called_a_change(world):
    parent = world.register()
    version, _detail, why = learner.build_version(
        parent, learner.VARIABLES["dte"], 14.0 + 1.0, -1, [], dead_families=real_dead_families(),
        effects=(-30.0, -25.0))
    # dte_min is 14 already and the split is at 15: a third of one day is under a whole day
    assert version is None and "under one grid step" in why


def test_a_rule_that_already_excluded_the_bad_side_was_moved(world):
    parent = world.register()                    # delta_min 0.08
    version, _d, why = learner.build_version(
        parent, learner.VARIABLES["delta"], 0.05, -1, [], dead_families=real_dead_families(),
        effects=(-30.0, -25.0))
    assert version is None and "already excludes the low side" in why
    version, _d, why = learner.build_version(
        parent, learner.VARIABLES["delta"], 0.80, 1, [], dead_families=real_dead_families(),
        effects=(30.0, 25.0))
    assert version is None and "already excludes the high side" in why


def test_a_format_with_no_lower_cost_bound_was_given_one(world):
    parent = world.register()
    version, _d, why = learner.build_version(
        parent, learner.VARIABLES["cost"], 300.0, -1, [], dead_families=real_dead_families(),
        effects=(-30.0, -25.0))
    assert version is None and "no lower bound for cost" in why


def test_an_iv_condition_was_not_added_from_the_loosest_end(world):
    """The high-iv side was worse: ``iv <= x`` is added, starting from the highest iv seen (the
    loosest end, which excludes no lot) and moved a third of the way toward the split."""
    rule = world.register()
    days = sessions_from(FIRST, 50)
    world.sessions(days)

    def pnl(_i, _delta, _day, rng):
        return rng.gauss(0.0, 30.0)

    picker = random.Random(9)
    world.lots(rule, days, per_day=6, pnl=pnl,
               iv=lambda _rng: picker.choice([0.40, 0.50, 0.60, 0.80, 1.00]))
    lots, _ = learner.closed_lots(world.conn, rule.rule_id, 1, TIER,
                                  as_of=learner.as_of_cutoff(world.conn))
    top = max(lot.values["iv"] for lot in lots)
    assert top == 1.0
    version, detail, why = learner.build_version(
        rule, learner.VARIABLES["iv"], 0.50, 1, lots, dead_families=real_dead_families(),
        effects=(30.0, 25.0))
    assert version is not None, why
    cond = version.data["entry"]["conditions"]
    assert cond == [{"feature": "iv", "op": "<=", "value": 0.80}], cond
    assert detail["current"] == 1.0 and detail["target"] == 0.5
    assert isinstance(interpret.plan_for(version), interpret.Plan)
    assert rule.data["entry"]["conditions"] == []


def test_a_fourth_entry_condition_was_added(world):
    parent = make_rule("long_term@trendhold", make_frozen(), entry={"conditions": [
        {"feature": "delta", "op": ">=", "value": 0.1}, {"feature": "delta", "op": "<=", "value": 0.7},
        {"feature": "iv", "op": ">=", "value": 0.3}]})
    lot = learner.ClosedLot(1, dt.date(2026, 10, 1), NOW, NOW, 1.0, {"iv": 0.5})
    version, _d, why = learner.build_version(
        parent, learner.VARIABLES["iv"], 0.50, 1, [lot], dead_families=real_dead_families(),
        effects=(30.0, 25.0))
    assert version is None and "3 entry conditions" in why


# --------------------------------------------------------------------- one a month, ordering
def test_two_rules_with_a_finding_each_made_two_versions_in_one_month(world):
    """Only the best candidate is confirmed: at most one finding, one new version, a month."""
    days = sessions_from(FIRST, 50)
    world.sessions(days)
    a = world.register("long_term@one_a_day")
    b = world.register("long_term@trendhold")
    world.lots(a, days, per_day=6, pnl=low_delta_loses, seed=1)
    world.lots(b, days, per_day=6, pnl=low_delta_loses, seed=2)
    out = world.run()
    assert out.status == "finding"
    new = [r for r in world.registry() if r.origin == "learner"]
    assert len(new) == 1
    assert len(world.state()["runs"][-1]["candidates"]) >= 2


def test_a_candidate_the_format_could_not_write_took_the_months_one_confirmation(world):
    """The rule's delta_min is 0.25, so a third of the way to the strongest split (at 0.30) is
    under one 0.05 step and cannot be written. It is skipped before the confirm window is read,
    and the next best split (at 0.40) is confirmed."""
    rule = world.register("long_term@trendhold", instrument={"delta_min": 0.25})
    days = sessions_from(FIRST, 50)
    world.sessions(days)
    world.lots(rule, days, per_day=6, pnl=low_delta_loses)
    out = world.run()
    run = world.state()["runs"][-1]
    assert run["skipped_candidates"], "the split at 0.30 was a candidate and could not be written"
    assert any("under one grid step" in c["cannot_be_written"]
               for c in run["skipped_candidates"])
    assert out.status == "finding", (out.reads, run.get("confirmation"))
    new = versions(world, rule.rule_id)[-1]
    assert new.version == 2 and new.data["instrument"]["delta_min"] == pytest.approx(0.30)


def test_a_retired_rule_was_analysed(world):
    build(world)
    out = world.run(retired={"long_term@one_a_day"})
    assert out.status == "insufficient"
    assert len(versions(world, "long_term@one_a_day")) == 1


def test_a_control_was_analysed(world):
    ctrl = world.register("long_term@base")
    days = sessions_from(FIRST, 50)
    world.sessions(days)
    world.lots(ctrl, days, per_day=6, pnl=low_delta_loses)
    assert world.run().status == "insufficient"


# ---------------------------------------------------------------------------- the state file
def test_a_damaged_state_file_reset_the_family_count(world, tmp_path):
    build(world)
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    with pytest.raises(learner.LearnerStateDamaged):
        world.run()
    assert path.read_text() == "{not json", "a damaged file is left as it is, never overwritten"
    assert len(versions(world, "long_term@one_a_day")) == 1
    summary = learner.summary(world.out_dir)
    assert summary["status"] == "damaged"


def test_a_state_whose_count_does_not_match_its_runs_was_trusted(world):
    build(world)
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": learner.STATE_SCHEMA, "tested_total": 5,
                                "runs": [{"month": "2026-10", "tested": 40}],
                                "last_check": None}))
    with pytest.raises(learner.LearnerStateDamaged):
        learner.load_state(world.out_dir)


def test_the_analyser_wrote_a_file_other_than_its_state_and_the_registry(world):
    build(world)
    def files() -> set[str]:
        return {p.relative_to(world.root).as_posix() for p in world.root.rglob("*") if p.is_file()}
    before = files()
    world.run()
    new = files() - before
    assert new and all(name.startswith(("out/rule_loop/learner_state.json", "out/rules/"))
                       for name in new), new


def test_a_missing_dead_family_list_was_read_as_an_empty_one(world):
    build(world)
    for dead in (None, vocab.DeadFamilies()):
        out = world.run(dead=dead)
        assert out.status == "insufficient"
        assert any("dead-family list is not loaded" in r for r in out.reads)
    assert world.state()["runs"] == []
    assert len(versions(world, "long_term@one_a_day")) == 1


def test_a_finding_whose_registration_crashed_was_left_unregistered_for_good(world, monkeypatch):
    """The finding is written to the state before the registration; a crash between the two is
    finished by the next call in the same month, once and only once."""
    build(world)
    real = store.register
    monkeypatch.setattr(store, "register",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        world.run()
    assert world.state()["runs"][-1]["finding"]["registered"] is False
    monkeypatch.setattr(store, "register", real)
    again = world.run(now=NOW + dt.timedelta(days=1))
    assert again.status == "already_ran" and again.registered
    assert len([r for r in world.registry() if r.origin == "learner"]) == 1
    third = world.run(now=NOW + dt.timedelta(days=2))
    assert third.registered and len([r for r in world.registry() if r.origin == "learner"]) == 1


def test_a_naive_instant_was_read_as_a_month(world):
    build(world)
    with pytest.raises(ValueError):
        world.run(now=dt.datetime(2026, 12, 3, 18, 0))


# -------------------------------------------------------------------- the period and exits
def test_the_last_judgeable_registration_was_not_about_10_aug_2027():
    last = learner.last_judgeable_registration()
    assert dt.date(2027, 8, 5) <= last <= dt.date(2027, 8, 12), last


def test_a_finding_after_the_last_judgeable_date_said_it_could_be_judged_in_the_period_at_best(world):
    build(world)
    late = dt.datetime(2027, 9, 1, 18, 0, tzinfo=NOW.tzinfo)
    # the lots are the same; only the month differs
    out = world.run(now=late)
    assert out.finding is not None and out.finding["judgeable_in_period_at_best"] is False


def test_a_finding_before_the_last_judgeable_date_said_it_could_not_be_judged_in_the_period_at_best(world):
    build(world)
    out = world.run()
    assert out.finding["judgeable_in_period_at_best"] is True


def test_the_run_record_did_not_say_why_no_exit_was_analysed(world):
    build(world, pnl=no_effect)
    world.run()
    windows = world.state()["runs"][-1]["windows"]["long_term@one_a_day.v1"]
    assert "exit parameters are not analysed" in windows["exit_grid"]
    assert "not built" in windows["exit_grid"]


def test_an_exit_grid_was_replayed_without_a_stated_reason():
    assert "stated_reason" in learner.exit_grid_status(False)
    assert "not built" in learner.exit_grid_status(True)
    parameters = {slot for v in learner.VARIABLES.values() for slot in (v.lower, v.upper) if slot}
    assert all(block == "instrument" or block == "condition" for block, _ in parameters)
    assert not any(field in ("stop_fraction", "max_hold_minutes") for _, field in parameters)


# ------------------------------------------------------------------------ the mistake report
def test_the_mistake_report_below_30_lots_did_not_say_insufficient(world):
    rule = build(world, sessions=5, per_day=4)                  # 20 lots
    text = learner.mistake_text(world.conn, rule.rule_id, 1, TIER)
    assert text.startswith("insufficient: 20 closed lots, floor 30")


def test_the_mistake_report_called_a_description_a_finding(world):
    rule = build(world, sessions=10, per_day=6)                 # 60 lots
    text = learner.mistake_text(world.conn, rule.rule_id, 1, TIER)
    assert text.startswith("60 closed lots (descriptive, not a finding)")
    assert "net $" in text and "exits" in text and "30 lots and 15 sessions a side" in text


def test_the_mistake_report_with_no_session_did_not_say_so(world):
    rule = world.register()
    text = learner.mistake_text(world.conn, rule.rule_id, 1, TIER)
    assert text.startswith("insufficient: 0 closed lots, floor 30") and "no session" in text
