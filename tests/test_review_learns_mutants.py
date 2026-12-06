"""DR-LEARN Phase 1 (22 Nov 2026): each named regression test goes RED when its defect is put back.

A test that cannot fail guards nothing (the 21 Nov lesson). For each named test of the build, this file reinstates the defect it is named after,
in memory with `monkeypatch`, runs the test body and requires it to fail. The independent verifier does the same on the source files; this is
the permanent form of that check, so a later edit that makes a test blind turns this file red.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.ops import change_ledger as ledger
from tbot.research import eod_review as er
from tbot.research import practice_splits as ps
from tbot.research import promotion_freeze as pf
from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tbot.research import trade_book as tb
from tests import test_review_decide_order as decide
from tests import test_review_paper_proposals as paper
from tests import test_review_practice_splits as splits
from tests import test_review_promotion_freeze as freeze
from tests import test_review_trade_book as book
from tests import test_review_why_no_trade as why


def red(test, *args, **kwargs):
    """The test body fails (an assertion, or any error the defect causes)."""
    with pytest.raises(Exception):  # noqa: B017 -- any failure is "red": the defect may raise instead of assert
        test(*args, **kwargs)


# ------------------------------------------------------------------------------------------------------------ the splits
def test_a_split_acted_on_one_trade_goes_red_with_no_minimum(monkeypatch):
    monkeypatch.setattr(ps, "MIN_SIDE_WINDOWS", 1)
    monkeypatch.setattr(ps, "MIN_SIDE_SESSIONS", 1)
    red(splits.test_a_split_acted_on_one_trade)
    red(splits.test_a_split_acted_on_four_windows)


def test_a_split_acted_on_one_session_goes_red_with_no_session_minimum(monkeypatch):
    monkeypatch.setattr(ps, "MIN_SIDE_SESSIONS", 1)
    red(splits.test_a_split_acted_on_one_session)


def test_a_split_acted_on_noise_goes_red_with_a_soft_t(monkeypatch):
    monkeypatch.setattr(ps, "T_STAR", 0.0)
    red(splits.test_a_split_acted_on_noise)


def test_a_loss_that_hung_on_one_session_goes_red_without_the_leave_one_out(monkeypatch):
    monkeypatch.setattr(ps, "_loso_tighten", lambda z, r: None)
    red(splits.test_a_loss_that_hung_on_one_session_was_acted_on)


def test_the_halves_disagreed_goes_red_without_the_halves_check(monkeypatch):
    monkeypatch.setattr(ps, "_halves", lambda days: (set(), set()))
    red(splits.test_the_halves_of_the_look_back_disagreed_and_it_acted)


def test_the_list_was_changed_and_the_pin_stayed_green(monkeypatch):
    extra = ps.SplitSpec("S12", "macd_rsi", "x", "x", "bp", "macd_rsi_rsi_low", None)
    monkeypatch.setattr(ps, "SPLITS", (*ps.SPLITS, extra))
    red(splits.test_a_step_was_chosen_from_a_split_not_on_the_list)
    bad = ps.SplitSpec("S2", "macd_rsi", "x", "x", "bp", "learning_act_threshold", None)
    monkeypatch.setattr(ps, "SPLITS", (bad, *ps.SPLITS[1:]))
    red(splits.test_the_review_tightened_a_dial_that_guards_paper)


def test_a_split_with_reach_zero_goes_red_without_the_reach_check(monkeypatch):
    monkeypatch.setattr(ps, "_reach_tighter", lambda key, value, new, zone: 99)
    red(splits.test_a_split_with_reach_zero_was_proposed)


def test_the_macd_replay_goes_red_with_a_wrong_rule(monkeypatch):
    real = ps.replay_macd_bars

    def wrong(bars, *, rsi_low, rsi_high, adx_flat):
        return real(bars, rsi_low=rsi_low + 5.0, rsi_high=rsi_high, adx_flat=adx_flat)

    monkeypatch.setattr(ps, "replay_macd_bars", wrong)
    red(splits.test_the_macd_replay_disagreed_with_the_bars_it_replays)


# ------------------------------------------------------------------------------------------------------------ decide
def test_a_step_from_a_split_off_the_list_goes_red_when_the_list_check_is_gone(monkeypatch):
    monkeypatch.setattr(ps, "SPLIT_IDS", (*ps.SPLIT_IDS, "S99"))
    red(decide.test_a_step_was_chosen_from_a_split_not_on_the_list_by_decide)


def test_the_biggest_gap_wins_goes_red_without_the_fixed_order(monkeypatch):
    monkeypatch.setattr(ps, "SPLIT_IDS", tuple(reversed(ps.SPLIT_IDS)))
    red(decide.test_a_step_was_chosen_by_the_biggest_gap_of_many_splits)


def test_a_guarded_dial_goes_red_when_the_key_check_is_gone(monkeypatch):
    monkeypatch.setattr(rr, "_why_not_this_key", lambda *a, **k: None)
    red(decide.test_the_review_tightened_a_dial_that_guards_paper_by_decide)


def test_a_frozen_strategy_goes_red_when_the_freeze_is_not_read(monkeypatch, tmp_path):
    monkeypatch.setattr(pf.Freeze, "reason_for", lambda self, strategy: None)
    red(decide.test_a_frozen_strategy_was_stepped)
    red(decide.test_an_unreadable_freeze_file_read_as_not_frozen, tmp_path)


def test_a_failed_split_goes_red_when_the_failed_block_is_gone(monkeypatch, tmp_path):
    monkeypatch.setattr(rr, "_failed_in_window", lambda *a, **k: set())
    red(decide.test_a_failed_split_step_was_tried_again, tmp_path)


def test_the_profit_lock_goes_red_when_it_is_not_read(monkeypatch):
    monkeypatch.setattr(rr.ProfitLock, "locked", property(lambda self: False))
    red(decide.test_the_split_rule_stepped_a_strategy_in_profit)


def test_a_one_trade_tightening_goes_red_with_the_early_verdict(monkeypatch, tmp_path):
    monkeypatch.setattr(rr, "_is_split_tighten", lambda row: False)
    red(decide.test_a_tightening_step_was_judged_on_one_trade, tmp_path)


def test_an_uncounted_reach_goes_red_when_rule_four_allows_it(monkeypatch):
    real = rr.choose_step

    def lax(strategy, conditions, ctx):
        fixed = [dataclasses.replace(c, reach={k: 1 for k in c.keys}) for c in conditions]
        return real(strategy, fixed, ctx)

    monkeypatch.setattr(rr, "choose_step", lax)
    red(decide.test_a_step_with_an_uncounted_reach_was_proposed_by_rule_four)


# ------------------------------------------------------------------------------------------------------------ the book
def test_a_missing_trade_goes_red_when_a_stream_is_cut(monkeypatch):
    monkeypatch.setattr(tb.er, "independent_rows", lambda rows: list(rows)[:1])
    red(book.test_a_trade_was_missing_from_the_cards)


def test_a_refused_signal_goes_red_when_the_rule_is_dropped(monkeypatch):
    real = tb._signal_card
    monkeypatch.setattr(tb, "_signal_card", lambda bar: dataclasses.replace(real(bar), refusing_rule=None))
    red(book.test_a_refused_signal_was_not_explained)


def test_a_cause_goes_red_when_the_split_is_guessed(monkeypatch):
    real = tb._paper_clauses

    def guess(**kw):
        kw["split"] = {"move_usd": -90.0, "volatility_usd": 0.0, "decay_usd": 0.0, "spread_usd": 0.0, "venue_fill_usd": 0.0,
                       "unexplained_usd": 0.0}
        return real(**kw)

    monkeypatch.setattr(tb, "_paper_clauses", guess)
    red(book.test_a_trade_verdict_named_a_cause_the_prices_do_not_show)


def test_a_net_goes_red_when_the_fee_basis_is_dropped(monkeypatch):
    real = tb._practice_card
    monkeypatch.setattr(tb, "_practice_card", lambda *a, **k: dataclasses.replace(real(*a, **k), fee_basis="after fees"))
    red(book.test_a_net_was_shown_without_saying_before_or_after_fees)


def test_a_repeat_goes_red_when_every_row_is_a_trade(monkeypatch):
    monkeypatch.setattr(tb.er, "independent_rows", lambda rows: list(rows))
    red(book.test_a_repeat_row_was_counted_as_a_trade)


# ------------------------------------------------------------------------------------------------------------ why no trade
def test_a_missing_why_goes_red_when_the_block_is_only_the_step(monkeypatch):
    monkeypatch.setattr(rec, "why_lines", lambda sd: ["  - Step: x"])
    red(why.test_the_review_loosened_without_saying_why_there_was_no_trade)


def test_a_data_refusal_goes_red_when_it_is_a_rule(monkeypatch):
    from tbot.config import load_config

    for name in [k for k in __import__("os").environ if k.startswith("TBOT_")]:
        monkeypatch.delenv(name)
    cfg = load_config({}) | {"opening_drive_max_fires_per_day": 15, "opening_drive_end_min": 360.0}
    monkeypatch.setattr(rr, "DATA_GAP_CONDITIONS", frozenset())
    red(why.test_a_data_refusal_was_called_the_rule_saying_no, cfg)


def test_a_step_with_reach_zero_goes_red_when_the_reach_is_not_read(monkeypatch):
    real = rr.drive_conditions

    def blind(funnel, settings=None):
        return real(funnel, None)

    monkeypatch.setattr(rr, "drive_conditions", blind)
    red(why.test_the_review_loosened_without_saying_why_there_was_no_trade)


# ------------------------------------------------------------------------------------------------------------ paper, freeze
def test_a_paper_change_goes_red_when_a_ledger_row_is_written(monkeypatch, tmp_path, capsys):
    real = rec.render_markdown

    def writes(record):
        ledger.append_change(tmp_path / "data", {
            "change_id": "x-long_term-1", "kind": "setting", "strategy": "long_term", "key": "long_term_stop_fraction", "old": 0.2,
            "new": 0.192, "intent": "tighter", "reason": "t", "expected_effect": "t", "rollback": "t", "condition": "t", "evidence": {},
            "proposed_at": dt.datetime(2026, 11, 20, 17, 20, tzinfo=er.ET), "by": "daily_rule_review", "day": "2026-11-20"})
        return real(record)

    monkeypatch.setattr(rec, "render_markdown", writes)
    red(paper.test_a_long_term_proposal_was_applied, tmp_path, monkeypatch, capsys)


def test_a_held_paper_key_goes_red_when_the_held_table_is_empty(monkeypatch):
    monkeypatch.setattr(rr, "PAPER_HELD_KEYS", {})
    red(paper.test_a_held_paper_key_was_proposed_again)


def test_a_stale_bid_goes_red_when_the_age_is_not_read(monkeypatch):
    monkeypatch.setattr(ps.er, "FRESH_QUOTE_AGE_S", 1e9)
    red(paper.test_the_replay_sold_off_a_stale_bid)


def test_the_break_goes_red_when_old_lots_are_pooled(monkeypatch):
    monkeypatch.setattr(ps, "LONG_TERM_BREAK", dt.date(2026, 1, 1))
    red(paper.test_long_term_lots_before_the_19_nov_break_were_pooled_with_the_same_day_lots)


def test_the_unreadable_file_goes_red_when_it_reads_as_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(pf, "parse_freeze", lambda text: pf.Freeze())
    red(decide.test_an_unreadable_freeze_file_read_as_not_frozen, tmp_path)


def test_the_applier_goes_red_when_it_ignores_the_freeze(monkeypatch, tmp_path, capsys):
    real = pf.read_freeze
    monkeypatch.setattr(pf, "read_freeze", lambda data_dir: pf.Freeze())
    red(freeze.test_the_applier_wrote_a_row_for_a_frozen_strategy, tmp_path, capsys)
    assert real is not None


def test_the_freeze_command_goes_red_when_a_paper_strategy_is_accepted(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(er, "SHADOW_STRATEGIES", (*er.SHADOW_STRATEGIES, "long_term"))
    red(freeze.test_the_freeze_command_froze_a_paper_strategy, tmp_path, capsys)


def test_the_marker_of_a_broken_freeze_goes_red_when_the_version_is_not_compared(monkeypatch):
    monkeypatch.setattr(rec, "freeze_lines", lambda freeze_, progress, settings: [])
    red(freeze.test_a_broken_freeze_was_not_said)


# ------------------------------------------------------------------------------------------------------------ fix round 1 (23 Nov 2026)
def test_the_approval_gate_goes_red_when_the_applier_does_not_read_it(monkeypatch, tmp_path, capsys):
    """SHOULD-FIX-0: an applier that takes any row as approved applies a step he never approved."""
    from tbot.learning import change_ledger_door as door
    from tests import test_review_learns_fix_round1 as fix1

    fake = door.Event("note", dt.datetime(2026, 11, 23, 22, 20, tzinfo=dt.UTC), {"words": "x"})
    monkeypatch.setattr(ledger, "approval_of", lambda row: fake)
    red(fix1.test_a_step_was_applied_before_he_approved_the_list, tmp_path, capsys)


def test_his_named_value_goes_red_when_only_the_reversal_is_blocked(monkeypatch, tmp_path):
    """SHOULD-FIX-1: with only `protected_by_hand` (the reversal), a split tightens his 44.3 to 43.6."""
    from tests import test_review_learns_fix_round1 as fix1

    monkeypatch.setattr(rr, "named_by_him_rows", lambda key, rows, now_day: [])
    red(fix1.test_the_review_stepped_his_named_value_tighter, tmp_path)


def test_a_degraded_reading_goes_red_when_the_window_is_not_read(monkeypatch):
    """SHOULD-FIX-2: a placement that never finds a reading in a window lets degraded bars feed the splits and draws a clean card."""
    from tests import test_review_learns_fix_round1 as fix1

    monkeypatch.setattr(er, "reading_in_windows", lambda bar, windows: False)
    red(fix1.test_a_split_read_a_macd_reading_inside_a_degraded_window)
    red(fix1.test_a_signal_bar_inside_a_degraded_window_was_drawn_as_a_clean_card)


def test_the_edge_goes_red_with_no_tolerance(monkeypatch):
    """SHOULD-FIX-4: with no tolerance, 8.00 / 9.20 is not at the target for the card."""
    from tests import test_review_learns_fix_round1 as fix1

    monkeypatch.setattr(tb, "EDGE_TOLERANCE", 0.0)
    red(fix1.test_a_target_sale_exactly_at_the_edge_had_no_fresh_bid_at_the_target)


def test_the_long_term_readings_go_red_when_the_features_are_not_joined(monkeypatch):
    """SHOULD-FIX-5: a card that never joins the recorded features says "not recorded" beside them."""
    from tests import test_review_learns_fix_round1 as fix1

    monkeypatch.setattr(tb, "_long_term_readings", lambda win, features: {})
    red(fix1.test_a_refused_long_term_pick_said_not_recorded_beside_its_recorded_features)


def test_the_paired_replay_goes_red_without_the_t(monkeypatch):
    """SHOULD-FIX-6 (X09): a paired test with no t passes a noisy change."""
    from tests import test_review_learns_fix_round1 as fix1

    monkeypatch.setattr(ps, "T_STAR", -1e9)
    red(fix1.test_the_paired_replay_passed_with_no_t)
