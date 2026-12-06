"""The rule interpreter: one rule file as one decision procedure (LEARNING-LOOP T1.3).

Registers R2a-F4, R2a-F22, R3a-F9, R3a-F10, R3a-F11, R2b-S7, R2b-S15. Every test is named after
the mistake it guards, and each was run against the reinstated mistake before it was committed.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

import pytest

from tbot.config import DEFAULTS
from tbot.market_calendar import session_for
from tbot.paper_trading.compute.long_term import profile_from_config as long_term_profile
from tbot.risk.exits import ExitRules
from tbot.shadow_learning.compute import macd_rsi
from tbot.shadow_learning.rules import adapters, exit_rules, interpret, vocabulary
from tests._rule_replay_support import (
    SESSIONS,
    book_snapshot,
    chain,
    down_then_flat,
    history_bars,
    history_end,
    make_frozen,
    make_rule,
    path_bars,
    rising_open,
)

DAY = SESSIONS[-1]
OPEN = session_for(DAY).open


def _view(frozen, closes, minute: float, *, second: float = 5.0, **chain_over):
    bars = history_bars() + path_bars(DAY, closes, history_end())
    now = OPEN + dt.timedelta(minutes=minute, seconds=second)
    at = now - dt.timedelta(seconds=3)
    snap = adapters.chain_snapshot_from_book(book_snapshot(at, chain(at, **chain_over)))
    return interpret.build_view(now=now, one_minute=bars, snapshot=snap, frozen=frozen)


FLOAT = 5000.0
"""The virtual float the replay says out loud (the live float since the 19 Oct 2026 deposit)."""


def _plan(seed: str, frozen=None, **blocks):
    frozen = frozen or make_frozen()
    return interpret.plan_for(make_rule(seed, frozen, **blocks), float_dollars=FLOAT)


# ------------------------------------------------------------------- the fixtures hold
def test_the_down_path_is_still_a_macd_rsi_call_signal():
    """The fixture the tests below lean on: if the strategy's own rule moves, this says so
    instead of every test failing for a reason nobody can see."""
    closes = down_then_flat()
    bars = history_bars() + path_bars(DAY, closes, history_end())
    now = OPEN + dt.timedelta(minutes=45, seconds=100)
    profile = macd_rsi.profile_from_config(DEFAULTS, "TSLA")
    decision = macd_rsi.evaluate_bars([b for b in bars if b.ts + dt.timedelta(minutes=1) <= now],
                                      profile, now)
    assert decision.is_signal and decision.side == "call"


# ------------------------------------------------------------------ the long_term base
def test_the_long_term_base_read_a_direction_that_was_not_its_own():
    plan = _plan("long_term@base")
    view = _view(plan.frozen, rising_open(), 25)
    reading = interpret.read_base(plan, view)
    assert reading.direction == "up"
    assert "long_term's own" in reading.why


def test_the_long_term_direction_was_read_on_a_forming_bar():
    plan = _plan("long_term@base")
    closes = rising_open()
    closes[25] = closes[24] - 3.0                   # the minute still forming at 25:05 is a drop
    now_view = _view(plan.frozen, closes, 25, second=5)
    assert interpret.read_base(plan, now_view).direction == "up"


def test_the_long_term_base_entered_with_no_move_from_the_open():
    plan = _plan("long_term@base")
    flat = [history_end()] * 60
    reading = interpret.read_base(plan, _view(plan.frozen, flat, 25))
    assert reading.direction is None


def test_a_long_term_entry_bought_a_contract_the_picker_would_not_have_bought():
    plan = _plan("long_term@base")
    view = _view(plan.frozen, rising_open(), 25)
    decision = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert decision.enters, decision.reason
    assert decision.quote.right == "C" and decision.quote.strike == 395.0
    assert decision.quote.expiry == dt.date(2026, 12, 18)         # near 28 days, not 4 days


def test_a_put_was_bought_for_a_falling_market():
    plan = _plan("long_term@base")
    start = history_end()
    falling = [start - start * 0.005 * min(i + 1, 20) / 20 for i in range(60)]
    decision = interpret.decide_entry(plan, _view(plan.frozen, falling, 25), interpret.RuleBook())
    assert decision.enters, decision.reason
    assert decision.quote.right == "P" and decision.bet == "down"


def test_a_contract_the_rules_own_book_holds_was_picked_again():
    plan = _plan("long_term@base")
    view = _view(plan.frozen, rising_open(), 25)
    first = interpret.decide_entry(plan, view, interpret.RuleBook())
    held = interpret.RuleBook(open_occ=frozenset({first.quote.occ_symbol}), open_lots=1)
    second = interpret.decide_entry(plan, view, held)
    assert second.quote is None or second.quote.occ_symbol != first.quote.occ_symbol


def test_a_contract_in_a_rules_cooloff_was_picked_again():
    plan = _plan("long_term@base")
    view = _view(plan.frozen, rising_open(), 25)
    first = interpret.decide_entry(plan, view, interpret.RuleBook())
    cooled = interpret.RuleBook(cooled={first.quote.occ_symbol: view.now + dt.timedelta(hours=1)})
    again = interpret.decide_entry(plan, view, cooled)
    assert again.quote is None or again.quote.occ_symbol != first.quote.occ_symbol
    expired = interpret.RuleBook(cooled={first.quote.occ_symbol: view.now - dt.timedelta(seconds=1)})
    assert interpret.decide_entry(plan, view, expired).quote.occ_symbol == first.quote.occ_symbol


def test_the_rules_cost_cap_was_ignored_by_the_picker():
    plan = _plan("long_term@base", instrument={"cost_cap": 500.0})
    decision = interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                      interpret.RuleBook())
    assert decision.stage == "no_contract"          # the 395 call costs $980
    roomy = _plan("long_term@base", instrument={"cost_cap": 1200.0})
    assert interpret.decide_entry(roomy, _view(roomy.frozen, rising_open(), 25),
                                  interpret.RuleBook()).enters


def test_a_cost_cap_above_long_terms_own_setting_was_cut_back_to_the_setting():
    wide = _plan("long_term@base", instrument={"cost_cap": 1500.0})
    dear = _view(wide.frozen, rising_open(), 25, price_scale=1.3)       # the 395 call: $1,274
    assert interpret.decide_entry(wide, dear, interpret.RuleBook()).enters
    narrow = _plan("long_term@base")                                    # cost_cap 1000
    assert interpret.decide_entry(narrow, _view(narrow.frozen, rising_open(), 25,
                                                price_scale=1.3),
                                  interpret.RuleBook()).stage == "no_contract"


def test_the_rules_expiry_band_was_ignored_by_the_picker():
    gap = _plan("long_term@base", instrument={"dte_min": 5, "dte_max": 13})
    assert interpret.decide_entry(gap, _view(gap.frozen, rising_open(), 25),
                                  interpret.RuleBook()).stage == "no_contract"   # 4 and 32 days
    near = _plan("long_term@base", instrument={"dte_min": 2, "dte_max": 13})
    assert interpret.decide_entry(near, _view(near.frozen, rising_open(), 25),
                                  interpret.RuleBook()).quote.expiry == dt.date(2026, 11, 20)
    far = _plan("long_term@base", instrument={"dte_min": 14, "dte_max": 90})
    assert interpret.decide_entry(far, _view(far.frozen, rising_open(), 25),
                                  interpret.RuleBook()).quote.expiry == dt.date(2026, 12, 18)


def test_the_rules_delta_band_was_ignored_by_the_picker():
    plan = _plan("long_term@base", instrument={"delta_min": 0.5, "delta_max": 0.65})
    assert interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                  interpret.RuleBook()).stage == "no_contract"


def test_a_book_condition_on_the_chosen_contract_was_read_from_another_contract():
    cond = {"feature": "delta", "op": ">=", "value": 0.5}
    plan = _plan("long_term@base", entry={"conditions": [cond]})
    decision = interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                      interpret.RuleBook())
    assert decision.stage == "book_conditions"        # the chosen call has delta 0.36
    ok = {"feature": "delta", "op": ">=", "value": 0.3}
    plan = _plan("long_term@base", entry={"conditions": [ok]})
    assert interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                  interpret.RuleBook()).enters


def test_an_unknown_iv_passed_a_condition_on_the_iv_of_the_contract():
    cond = {"feature": "iv", "op": "<", "value": 1.3}
    plan = _plan("long_term@base", entry={"conditions": [cond]})
    view = _view(plan.frozen, rising_open(), 25, iv=None, iv_known=False)
    assert interpret.decide_entry(plan, view, interpret.RuleBook()).stage == "book_conditions"


# ------------------------------------------------------------------ directions and sides
def test_an_inverse_rule_bet_the_same_way_as_its_base():
    plan = _plan("long_term@base", entry={"direction": "inverse"}, rule_id="lt_inverse")
    decision = interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                      interpret.RuleBook())
    assert decision.bet == "down" and decision.quote.right == "P"


def test_a_fixed_direction_rule_bet_when_its_base_said_nothing():
    plan = _plan("long_term@base", entry={"direction": "down"}, rule_id="lt_down")
    flat = [history_end()] * 60
    decision = interpret.decide_entry(plan, _view(plan.frozen, flat, 25), interpret.RuleBook())
    assert decision.stage == "signal"                  # the base is a trigger, not a mood
    moving = interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                    interpret.RuleBook())
    assert moving.bet == "down"


def test_a_call_only_rule_bought_a_call_for_a_down_bet():
    plan = _plan("long_term@base", instrument={"side": "call"}, rule_id="lt_calls")
    start = history_end()
    falling = [start - start * 0.005 * min(i + 1, 20) / 20 for i in range(60)]
    decision = interpret.decide_entry(plan, _view(plan.frozen, falling, 25), interpret.RuleBook())
    assert decision.stage == "side" and "only calls" in decision.reason
    assert interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                  interpret.RuleBook()).enters


# -------------------------------------------------------------------------- the window
def test_a_rules_window_was_open_outside_its_minutes():
    plan = _plan("long_term@base", entry={"window": {"start_minute": 60, "end_minute": 120}})
    view = _view(plan.frozen, rising_open(), 25)
    decision = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert decision.stage == "window" and "outside" in decision.reason
    inside = _plan("long_term@base", entry={"window": {"start_minute": 20, "end_minute": 30}})
    assert interpret.decide_entry(inside, _view(inside.frozen, rising_open(), 25),
                                  interpret.RuleBook()).enters


def test_the_end_minute_of_a_window_was_inside_it():
    plan = _plan("long_term@base", entry={"window": {"start_minute": 10, "end_minute": 25}})
    view = _view(plan.frozen, rising_open(), 25, second=0.0)
    assert interpret.decide_entry(plan, view, interpret.RuleBook()).stage == "window"


# ----------------------------------------------------------------------- the conditions
def test_a_condition_on_an_unknown_feature_let_the_rule_enter():
    cond = {"feature": "rsi5", "op": "<", "value": 70.0}
    plan = _plan("long_term@base", entry={"conditions": [cond]})
    # Only a few minutes of bars today and none of the earlier sessions: the chart is unread.
    bars = path_bars(DAY, rising_open(), history_end())
    now = OPEN + dt.timedelta(minutes=25, seconds=5)
    snap = adapters.chain_snapshot_from_book(
        book_snapshot(now, chain(now - dt.timedelta(seconds=3))))
    view = interpret.build_view(now=now, one_minute=bars, snapshot=snap, frozen=plan.frozen)
    assert view.features.values["rsi5"] is None
    decision = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert decision.stage == "conditions" and "unknown" in decision.reason


def test_a_bar_condition_that_holds_did_not_let_the_rule_enter():
    cond = {"feature": "move_from_open_pct", "op": ">", "value": 0.0}
    plan = _plan("long_term@base", entry={"conditions": [cond]})
    assert interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                  interpret.RuleBook()).enters
    cond = {"feature": "move_from_open_pct", "op": ">", "value": 2.0}
    plan = _plan("long_term@base", entry={"conditions": [cond]})
    assert interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                  interpret.RuleBook()).stage == "conditions"


# --------------------------------------------------------------------------- the risk block
def test_a_rules_own_limits_were_not_applied_to_its_book():
    plan = _plan("long_term@base", risk={"max_open_lots": 2, "entries_per_day": 3,
                                          "cooloff_minutes": 30})
    view = _view(plan.frozen, rising_open(), 25)
    assert interpret.decide_entry(plan, view, interpret.RuleBook(open_lots=2)).stage == "risk"
    assert interpret.decide_entry(plan, view, interpret.RuleBook(fires_today=3)).stage == "risk"
    recent = interpret.RuleBook(last_sale_at=view.now - dt.timedelta(minutes=10))
    assert interpret.decide_entry(plan, view, recent).stage == "risk"
    old = interpret.RuleBook(last_sale_at=view.now - dt.timedelta(minutes=31))
    assert interpret.decide_entry(plan, view, old).enters
    assert interpret.decide_entry(plan, view, interpret.RuleBook(open_lots=1,
                                                                 fires_today=2)).enters


def test_one_a_day_was_not_one_a_day():
    plan = _plan("long_term@one_a_day")
    view = _view(plan.frozen, rising_open(), 25)
    assert interpret.decide_entry(plan, view, interpret.RuleBook(fires_today=0)).enters
    assert interpret.decide_entry(plan, view, interpret.RuleBook(fires_today=1)).stage == "risk"


# ----------------------------------------------------------------------- opening drive
def test_the_opening_drive_base_read_a_window_the_frozen_config_did_not_state():
    frozen = make_frozen(opening_drive_end_min=28.0)
    plan = _plan("opening_drive@base", frozen)
    inside = interpret.read_base(plan, _view(frozen, rising_open(), 25))
    assert inside.direction == "up" and inside.drive is not None and inside.drive.fires
    outside = interpret.read_base(plan, _view(frozen, rising_open(), 40))
    assert outside.direction is None and "window" in outside.why


def test_an_opening_drive_entry_was_made_with_the_drive_log_left_to_the_bot():
    frozen = make_frozen(opening_drive_end_min=28.0)
    plan = _plan("opening_drive@base", frozen)
    view = _view(frozen, rising_open(), 25)
    decision = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert decision.enters, decision.reason
    assert decision.quote.right == "C"
    just_fired = interpret.RuleBook(last_fire=(view.now - dt.timedelta(minutes=0.5),
                                               decision.fire_move), fires_today=1)
    refire = interpret.decide_entry(plan, view, just_fired)
    assert refire.stage == "risk" and "refire gap" in refire.reason
    later = interpret.RuleBook(last_fire=(view.now - dt.timedelta(minutes=10),
                                          decision.fire_move), fires_today=1)
    same_move = interpret.decide_entry(plan, view, later)
    assert same_move.stage == "risk" and "move has changed" in same_move.reason
    moved = interpret.RuleBook(last_fire=(view.now - dt.timedelta(minutes=10),
                                          decision.fire_move - 0.01), fires_today=1)
    assert interpret.decide_entry(plan, view, moved).enters


# --------------------------------------------------------------------------- macd_rsi
def test_the_macd_rsi_base_did_not_read_the_strategys_own_signal():
    plan = _plan("macd_rsi@base")
    reading = interpret.read_base(plan, _view(plan.frozen, down_then_flat(), 45, second=100))
    assert reading.direction == "up" and reading.signal_key is not None
    quiet = interpret.read_base(plan, _view(plan.frozen, down_then_flat(), 35, second=100))
    assert quiet.direction is None


def test_a_macd_rsi_signal_was_taken_twice_by_one_rules_book():
    plan = _plan("macd_rsi@base")
    view = _view(plan.frozen, down_then_flat(), 45, second=100)
    first = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert first.enters, first.reason
    assert first.quote.right == "C" and first.signal_key
    again = interpret.decide_entry(
        plan, view, interpret.RuleBook(taken_signals=frozenset({first.signal_key})))
    assert again.stage == "risk" and "already taken" in again.reason


def test_the_macd_rsi_pick_ignored_the_rules_expiry_floor():
    plan = _plan("macd_rsi@base", instrument={"dte_min": 5})
    decision = interpret.decide_entry(plan, _view(plan.frozen, down_then_flat(), 45, second=100),
                                      interpret.RuleBook())
    assert decision.enters
    assert (decision.quote.expiry - dt.date(2026, 11, 16)).days >= 5     # not the 4 day expiry


# ----------------------------------------------------------------------- the signal desk
def test_the_signal_desk_base_asked_for_a_signal_it_has_no_view_on():
    plan = _plan("macd_rsi@base", entry={"base": "signal_desk:mean_reversion"},
                 rule_id="sd_meanrev", instrument={"dte_min": 5})
    view = _view(plan.frozen, down_then_flat(), 45, second=100)
    reading = interpret.read_base(plan, view)
    assert reading.direction == "up"                  # RSI at the bottom: buy the oversold
    flipped = _plan("macd_rsi@base", entry={"base": "signal_desk:mean_reversion",
                                              "direction": "inverse"},
                    rule_id="sd_meanrev_inv", instrument={"dte_min": 5})
    decision = interpret.decide_entry(flipped, view, interpret.RuleBook())
    assert decision.bet == "down"
    assert any("not as live" in text for text in flipped.not_as_live)


def test_the_desk_accuracy_was_a_measurement():
    assert interpret.DESK_ACCURACY_SCORE >= 0.60       # it must clear the desk's own bar
    plan = _plan("macd_rsi@base", entry={"base": "signal_desk:momentum"}, rule_id="sd_mom",
                 instrument={"dte_min": 5})
    assert any(str(interpret.DESK_ACCURACY_SCORE) in text for text in plan.not_as_live)


# ------------------------------------------------------------------------ none and clock
def test_a_clock_rule_entered_without_its_window_opening():
    plan = _plan("long_term@base", entry={"base": "clock", "direction": "up",
                                           "window": {"start_minute": 5, "end_minute": 60}},
                 rule_id="clock_up", exit={"overnight": False, "max_hold_minutes": 60})
    flat = [history_end()] * 60
    decision = interpret.decide_entry(plan, _view(plan.frozen, flat, 25), interpret.RuleBook())
    assert decision.enters and decision.quote.right == "C"
    second = interpret.decide_entry(plan, _view(plan.frozen, flat, 26),
                                    interpret.RuleBook(fires_today=1))
    assert second.stage == "risk"
    before = interpret.decide_entry(plan, _view(plan.frozen, flat, 2), interpret.RuleBook())
    assert before.stage == "window"


def test_a_none_rule_entered_on_a_condition_that_did_not_hold():
    cond = {"feature": "move_from_open_pct", "op": ">", "value": 0.0}
    plan = _plan("long_term@base", entry={"base": "none", "direction": "up",
                                           "conditions": [cond]},
                 rule_id="none_up", exit={"overnight": False, "max_hold_minutes": 60})
    assert interpret.decide_entry(plan, _view(plan.frozen, rising_open(), 25),
                                  interpret.RuleBook()).enters
    flat = [history_end()] * 60
    assert interpret.decide_entry(plan, _view(plan.frozen, flat, 25),
                                  interpret.RuleBook()).stage == "conditions"


# -------------------------------------------------------------- shared readings, per-rule books
def test_two_rules_of_one_base_read_the_base_twice():
    a = _plan("long_term@base")
    b = _plan("long_term@one_a_day", a.frozen)
    view = _view(a.frozen, rising_open(), 25)
    interpret.decide_entry(a, view, interpret.RuleBook())
    interpret.decide_entry(b, view, interpret.RuleBook())
    assert len(view.readings) == 1


def test_rules_frozen_apart_shared_one_reading():
    a = _plan("long_term@base", make_frozen())
    b = _plan("long_term@base", make_frozen(opening_drive_move_threshold=0.002))
    view = _view(a.frozen, rising_open(), 25)
    interpret.decide_entry(a, view, interpret.RuleBook())
    interpret.decide_entry(b, view, interpret.RuleBook())
    assert len(view.readings) == 2


def test_the_pick_of_one_rule_moved_the_pick_of_another():
    a = _plan("long_term@base")
    b = _plan("long_term@one_a_day", a.frozen)
    view = _view(a.frozen, rising_open(), 25)
    pick_a = interpret.decide_entry(a, view, interpret.RuleBook())
    held_a = interpret.RuleBook(open_occ=frozenset({pick_a.quote.occ_symbol}), open_lots=1)
    pick_b = interpret.decide_entry(b, view, interpret.RuleBook())
    interpret.decide_entry(a, view, held_a)
    assert pick_b.quote.occ_symbol == pick_a.quote.occ_symbol
    assert interpret.decide_entry(b, view, interpret.RuleBook()).quote.occ_symbol == (
        pick_a.quote.occ_symbol)


# -------------------------------------------------------------- what the interpreter refuses
def test_a_rule_that_needs_two_rungs_to_agree_was_run_on_the_first_to_fire():
    rule = make_rule("macd_rsi@base", exit={"agree": 2}, rule_id="agree_two")
    with pytest.raises(interpret.NotReplayable, match="agree"):
        interpret.plan_for(rule)
    assert "agree" in interpret.unsupported_reason(rule)


def test_a_decay_budget_rung_was_mapped_onto_a_different_rule():
    rule = make_rule("macd_rsi@base", rule_id="decay_rung",
                     exit={"rungs": [{"kind": "target", "fraction": "base"},
                                     {"kind": "decay_budget", "per_day": 0.75}]})
    with pytest.raises(interpret.NotReplayable, match="decay_budget"):
        interpret.plan_for(rule)


def test_an_overnight_hold_was_run_through_an_exit_that_flattens_at_the_close():
    rule = make_rule("macd_rsi@base", rule_id="macd_overnight",
                     exit={"overnight": True, "max_hold_minutes": 2000})
    with pytest.raises(interpret.NotReplayable, match="overnight"):
        interpret.plan_for(rule)
    assert interpret.unsupported_reason(make_rule("long_term@base")) is None


def test_a_rule_with_no_frozen_config_was_run_on_the_live_one():
    raw_rule = make_rule("long_term@base")
    bare = dataclasses.replace(raw_rule, frozen=None)
    with pytest.raises(interpret.NotReplayable, match="frozen"):
        interpret.plan_for(bare)


def test_a_model_rule_with_no_blocks_was_run_with_none():
    raw = make_rule("long_term@base", rule_id="model_lt", origin="model", status_wanted="observed",
                    instrument=None, risk=None)
    plan = interpret.plan_for(raw)
    assert plan.instrument["dte_min"] == DEFAULTS["long_term_min_dte"]
    assert plan.instrument["cost_cap"] == DEFAULTS["long_term_max_cost_per_contract"]
    assert plan.risk["entries_per_day"] == DEFAULTS["long_term_max_fires_per_day"]


def test_a_model_rule_on_a_desk_base_was_filled_with_values_that_do_not_exist():
    raw = make_rule("macd_rsi@base", rule_id="model_desk", origin="model",
                    status_wanted="observed", entry={"base": "signal_desk:momentum"},
                    instrument=None, risk=None)
    with pytest.raises(interpret.NotReplayable, match="cannot be filled"):
        interpret.plan_for(raw)


def test_a_loser_cut_in_the_frozen_config_ran_without_being_said():
    off = _plan("long_term@base")
    assert not any("loser cut" in label for label in off.not_as_live)
    on = interpret.plan_for(make_rule("long_term@base", make_frozen(loser_cut_enabled=True)),
                            float_dollars=FLOAT)
    assert any("loser cut" in label and "NOT replayed" in label for label in on.not_as_live)


def test_the_virtual_float_was_the_declared_capital_without_being_said():
    plan = interpret.plan_for(make_rule("long_term@base"), float_dollars=5000.0)
    assert plan.plain["capital"] == 5000.0
    assert interpret.plan_for(make_rule("long_term@base")).plain["capital"] == DEFAULTS["capital"]
    with pytest.raises(interpret.NotReplayable, match="float"):
        interpret.plan_for(make_rule("long_term@base"), float_dollars=0.0)
    with pytest.raises(interpret.NotReplayable, match="float"):
        interpret.plan_for(make_rule("long_term@base"), float_dollars=float("nan"))


# ----------------------------------------------------- the exit block against the live rules
NOW = OPEN + dt.timedelta(hours=2)


@pytest.mark.parametrize("seed", ["opening_drive@base", "macd_rsi@base"])
def test_a_control_copy_ran_exit_rules_that_were_not_the_live_ones(seed):
    plan = _plan(seed)
    strategy = "macd_rsi" if seed.startswith("macd") else None
    live = exit_rules.exit_rules_at(NOW, plan.frozen)
    live = exit_rules.exit_rules_for_position(
        live, exit_rules.LotFields(strategy=strategy, ask=2.0), plan.frozen)
    mine = interpret.exit_rules_for_plan(plan, NOW, lot_strategy=strategy, ask=2.0)
    assert mine == live


def test_the_long_term_control_ran_a_profile_that_was_not_the_live_one():
    plan = _plan("long_term@base")
    # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the live profile now carries the floor (ON on paper) and a replay keeps no floor
    # memory, so a rule's profile says the floor is OFF: equal to the live one in every other field.
    from dataclasses import replace

    assert interpret.long_term_profile_for(plan) == replace(long_term_profile(plan.plain), profit_floor_enabled=False)


def test_a_stop_in_the_rule_was_not_the_stop_in_the_rules():
    plan = _plan("macd_rsi@base", exit={"stop_fraction": 0.35}, rule_id="stop35")
    rules = interpret.exit_rules_for_plan(plan, NOW, lot_strategy=None, ask=2.0)
    assert rules.stop_fraction == 0.35
    assert interpret.long_term_profile_for(
        _plan("long_term@base", exit={"stop_fraction": 0.3}, rule_id="lt30")).stop_fraction == 0.3


def test_a_rung_left_out_of_the_rule_stayed_on_in_the_exit_rules():
    base = ExitRules(trend_mode="act", giveback_enabled=True)
    spec = interpret.ExitSpec(0.25, 60, False, None, None, "base", None)
    out = interpret.apply_exit_block(base, spec)
    assert out.trend_mode == "off" and out.giveback_enabled is False
    both = interpret.ExitSpec(0.25, 60, False, 15, 0.4, "base", None)
    out = interpret.apply_exit_block(base, both)
    assert out.trend_mode == "act" and out.trend_donchian_n == 15
    assert out.giveback_enabled is True and out.giveback_fraction == 0.4


def test_a_rule_with_no_target_rung_kept_the_ladders_take_profit():
    out = interpret.apply_exit_block(
        ExitRules(quick_profit_enabled=True), interpret.ExitSpec(0.25, 60, False, None, None,
                                                                 None, None))
    assert math.isinf(out.target_fraction) and out.quick_profit_enabled is False
    out = interpret.apply_exit_block(
        ExitRules(), interpret.ExitSpec(0.25, 60, False, None, None, 0.2, None))
    assert out.target_fraction == 0.2


def test_the_hold_limit_cut_the_trend_extension_short():
    out = interpret.apply_exit_block(
        ExitRules(), interpret.ExitSpec(0.25, 60, False, None, None, "base", None))
    assert out.max_hold_hours == 1.0 and out.max_hold_hours_ceiling == 4.0
    long = interpret.apply_exit_block(
        ExitRules(), interpret.ExitSpec(0.25, 600, False, None, None, "base", None))
    assert long.max_hold_hours == 10.0 and long.max_hold_hours_ceiling == 10.0


def test_the_release_flatten_was_not_passed_to_a_rules_lot():
    release_eve = dt.datetime(2026, 10, 20, 11, 0, tzinfo=dt.UTC).astimezone(OPEN.tzinfo)
    plan = _plan("opening_drive@base")
    on_eve = interpret.exit_rules_for_plan(plan, release_eve, lot_strategy=None, ask=2.0)
    plain_day = interpret.exit_rules_for_plan(plan, NOW, lot_strategy=None, ask=2.0)
    assert on_eve.close_before_end_min > plain_day.close_before_end_min


def test_an_overnight_rule_was_flattened_and_a_flat_rule_was_not():
    flat = _plan("long_term@flat1540")
    held = _plan("long_term@base")
    rules = ExitRules()
    assert interpret.flatten_at(held, NOW, rules) is None
    when = interpret.flatten_at(flat, NOW, rules)
    assert when == session_for(DAY).close - dt.timedelta(minutes=rules.close_before_end_min)
    assert interpret.flatten_at(flat, dt.datetime(2026, 11, 14, 15, 0, tzinfo=dt.UTC),
                                rules) is None                     # a Saturday


# ------------------------------------------------------------------------- hold_while
def test_a_target_was_held_when_the_trend_had_turned():
    plan = _plan("long_term@trendhold")
    rising = _view(plan.frozen, rising_open(), 25)
    # the 5-minute chart of a rising open: what does the regime say?
    holds_call, _ = interpret.hold_while_holds(plan, rising, "C")
    holds_put, _ = interpret.hold_while_holds(plan, rising, "P")
    regime = rising.features.regime.momentum.value
    if regime == "rising":
        assert holds_call is True and holds_put is False
    elif regime == "falling":
        assert holds_call is False and holds_put is True
    else:
        assert holds_call is False and holds_put is False


def test_a_rule_that_sells_at_its_target_held_past_it():
    plan = _plan("long_term@base")
    view = _view(plan.frozen, rising_open(), 25)
    assert interpret.hold_while_holds(plan, view, "C")[0] is False


def test_an_unreadable_chart_held_a_target():
    plan = _plan("long_term@trendhold")
    bars = path_bars(DAY, rising_open(), history_end())          # no earlier sessions
    now = OPEN + dt.timedelta(minutes=25, seconds=5)
    snap = adapters.chain_snapshot_from_book(
        book_snapshot(now, chain(now - dt.timedelta(seconds=3))))
    view = interpret.build_view(now=now, one_minute=bars, snapshot=snap, frozen=plan.frozen)
    holds, why = interpret.hold_while_holds(plan, view, "C")
    assert holds is False and "unknown" in why


def test_a_trend_hold_was_fed_a_trend_for_the_wrong_side():
    rule = make_rule("long_term@trendhold")
    plan = interpret.plan_for(rule)
    assert plan.exit.hold_while is not None
    assert plan.exit.hold_while.feature == "trend5_with_position"


@pytest.mark.parametrize("reason", ["target", "quick_profit", "long_term_target"])
def test_a_take_profit_was_not_known_as_one(reason):
    assert interpret.is_target_reason(reason)


@pytest.mark.parametrize("reason", ["stop", "giveback", "trend", "time", "long_term_stop",
                                    "session_end", "hold"])
def test_a_stop_was_held_as_if_it_were_a_target(reason):
    assert not interpret.is_target_reason(reason)


# ------------------------------------------------------------------------ gate tables
def test_a_base_had_no_table_of_the_live_gates_it_drops():
    required = {"earned confidence", "accuracy", "capability ceiling", "kill switch",
                "drawdown gate", "cooling-off", "losing-streak halt", "R14 buying power"}
    for base in vocabulary.BASES:
        table = interpret.gate_table(base)
        names = {g.gate for g in table}
        assert required <= names | {"earned confidence", "accuracy"}, base
        assert {g.status for g in table} <= {"replayed", "dropped", "approximated"}
        assert all(g.note for g in table)


def test_the_opening_drive_confidence_gate_was_called_replayed():
    table = {g.gate: g for g in interpret.gate_table("opening_drive")}
    assert table["earned confidence"].status == "dropped"
    assert table["picker"].status == "approximated"


def test_r17_was_applied_to_sessions_the_calendar_cannot_answer_for():
    assert dt.date(2026, 10, 2) == interpret.R17_APPLIED_FROM
    table = {g.gate: g for g in interpret.gate_table("long_term")}
    assert "2026-10-02" in table["R17 earnings blackout"].note
