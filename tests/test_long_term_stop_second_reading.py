"""LONG-TERM-STOP-2READINGS (27 Nov 2026, the build of the two Monday rules): the `long_term` stop sells at the SECOND fresh printed bid in a row
at or under the line (-10%), or at once at the hard line (-15%). Every test is named after the mistake it prevents.

The rule needs one memory the bot did not have: the previous fresh printed bid of each held lot, kept by the engine like the profit floor's peak and
handed to `long_term_exits.decide` as `stop_previous_bid` with `stop_memory`. A stale cycle neither counts nor resets. A lot opened before this process
started gets the plain stop (the safe direction for losses). The two keys: `long_term_stop_second_reading` (bool, paper True, prod pinned False, rollback
row False) and `long_term_stop_hard_fraction` (0.15, 0.10 to 0.50). With the hard line not above the stop the rule switches itself off (the plain stop).
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import pathlib

import pytest

import tbot.config as config
from tbot.config import (
    DEFAULTS,
    ENV_RANGES,
    LONG_TERM_RANGES,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.market_calendar import ET
from tbot.paper_trading.compute import long_term as lt
from tbot.paper_trading.compute.long_term import LongTermProfile, profile_from_config
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import ExitReason
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests._order_sites import assert_order_sites
from tests.test_long_term_profit_floor_engine import OCC, Rig, at

ON, HARD = "long_term_stop_second_reading", "long_term_stop_hard_fraction"
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OPENED = dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET)
STOP_HEAD = "fresh printed bid ${bid:.2f} is {pct:+.1%} of the ${paid:.2f} paid, at or below the -10% stop"


def _profile(**kw) -> LongTermProfile:
    base = dict(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14, target_dte=28, max_dte=90, take_profit_fraction=0.15,
                stop_fraction=0.10, max_hold_days=45, max_fires_per_day=10, event_flatten_lead_days=3, same_day_only=True,
                profit_floor_enabled=True, profit_floor_arm=0.10, profit_floor_level=0.05, stop_second_reading=True, stop_hard_fraction=0.15)
    base.update(kw)
    return LongTermProfile(**base)


def call(bid, *, prev=None, memory=True, now=NOW, opened=OPENED, entry=10.0, profile=None, floor_peak=None, close_min=None, age=5.0, **kw):
    """`decide` on a lot bought at `entry` on the same day, a fresh printed bid `bid` and the previous fresh reading `prev`."""
    return lte.decide(now=now, entry_price=entry, mark=bid, sellable=bid, opened_at=opened, expiry=dt.date(2026, 10, 30), config={},
                      next_event_date=None, printed_bid=bid, quote_age_s=age, profile=profile or _profile(), close_before_end_min=close_min,
                      floor_peak=floor_peak, stop_previous_bid=prev, stop_memory=memory, **kw)


# ============================================================================================ the rule in decide
def test_one_low_reading_sold_a_lot_the_next_reading_kept():
    """The 27 Nov 450 call: bought 5.50, sold at the first fresh reading, 4.95 (-10.0%); the bid was back at the price paid 12 minutes later. A first
    reading at or under the line is a HOLD that says so, never a sale."""
    verdict = call(8.90)
    assert verdict.reason is ExitReason.HOLD and not verdict.should_close, verdict
    detail = verdict.detail
    assert detail.startswith("fresh printed bid $8.90 is -11.0% of the $10.00 paid"), detail
    assert "first fresh reading" in detail and "-10%" in detail and "-15%" in detail
    assert "no fresh printed bid" not in detail, "the page alert for a lot that cannot be sold reads these words"


def test_the_second_reading_under_the_line_did_not_sell():
    """Two fresh readings in a row at or under the line sell, as the stop: reason `long_term_stop`, the head sentence word for word."""
    verdict = call(8.85, prev=8.90)
    assert verdict.reason is lte.LongTermExitReason.STOP and verdict.should_close, verdict
    assert verdict.detail.startswith(STOP_HEAD.format(bid=8.85, pct=-0.115, paid=10.0)), verdict.detail
    assert "second fresh reading in a row" in verdict.detail and "$8.90" in verdict.detail
    assert verdict.urgency == "immediate"


@pytest.mark.parametrize("entry, bid", [(10.0, 9.00), (8.0, 7.20)])
def test_a_reading_at_exactly_minus_10_percent_was_not_a_first_reading(entry, bid):
    """Exactly -10.0% is a reading at the line (the tolerance of the stop's own comparison: 7.20 over 8.00 is -0.09999999999999998 in floating point).
    As a first reading it waits; after a first reading under the line it sells."""
    first = call(bid, entry=entry)
    assert first.reason is ExitReason.HOLD, first
    second = call(bid, entry=entry, prev=bid)
    assert second.reason is lte.LongTermExitReason.STOP, second


def test_a_reading_at_exactly_minus_15_percent_waited_for_a_second():
    """The hard line sells at once, to the same tolerance: 8.00 paid and 6.80 give -0.15000000000000002 in floating point."""
    verdict = call(6.80, entry=8.0)
    assert verdict.reason is lte.LongTermExitReason.STOP and verdict.should_close, verdict
    assert verdict.detail.startswith("fresh printed bid $6.80 is -15.0% of the $8.00 paid, at or below the -10% stop")
    assert "at or below the -15% line, sold at once" in verdict.detail
    assert call(7.00, entry=8.0).reason is ExitReason.HOLD, "-12.5% is a first reading, not the hard line"


@pytest.mark.parametrize("entry,bid", [(7.0, 5.95), (9.0, 7.65), (13.0, 11.05), (14.0, 11.9)])
def test_the_hard_line_missed_an_exact_minus_15_percent_in_floating_point(entry, bid):
    """RL mutant run (27 Nov 2026): on these 0.05-grid pairs the bid is exactly 85% of the price paid and the division gives -0.14999999999999997
    (or ...94), ABOVE -0.15: a plain compare would let the lot wait for a second reading. The hard line holds to `EDGE_TOLERANCE` like every other edge."""
    assert (bid - entry) / entry > -0.15, "the premise: a plain compare misses this pair"
    verdict = call(bid, entry=entry)
    assert verdict.reason is lte.LongTermExitReason.STOP and verdict.should_close, verdict
    assert "at or below the -15% line, sold at once" in verdict.detail, verdict.detail


def test_a_reading_back_above_the_line_did_not_end_the_wait():
    """A previous fresh reading ABOVE the line is no first reading: the next one under the line is a first reading again."""
    assert call(8.90, prev=9.50).reason is ExitReason.HOLD
    assert call(8.90, prev=9.10).reason is ExitReason.HOLD


def test_the_old_stop_text_was_lost_with_the_switch_off():
    """With the rule off in the profile, or no memory handed in, the first reading sells with the old text byte for byte: no clause."""
    expected = "fresh printed bid $8.90 is -11.0% of the $10.00 paid, at or below the -10% stop"
    assert call(8.90, profile=_profile(stop_second_reading=False)).detail == expected
    assert call(8.90, memory=False).detail == expected
    assert call(8.90, prev=8.95, memory=False).detail == expected
    plain = lte.decide(now=NOW, entry_price=10.0, mark=8.9, sellable=8.9, opened_at=OPENED, expiry=dt.date(2026, 10, 30), config={},
                       next_event_date=None, printed_bid=8.9, quote_age_s=5.0, profile=_profile())
    assert plain.detail == expected and plain.reason is lte.LongTermExitReason.STOP, "a caller that passes nothing gets today's plain stop"


def test_the_stop_detail_lost_the_words_the_invariants_parse():
    """INV-03 (`paid_of`) and the F14 table (`stop_pair.real_stop`) read the head of the STOP detail; the clause is APPENDED, never in front."""
    from tbot.research import daily_invariants, stop_pair

    for verdict in (call(8.85, prev=8.90), call(6.80, entry=8.0), call(8.90, profile=_profile(stop_second_reading=False))):
        assert verdict.reason is lte.LongTermExitReason.STOP
        assert daily_invariants.paid_of(verdict.detail) in (10.0, 8.0), verdict.detail
        assert stop_pair.real_stop(verdict.detail) == 0.10, verdict.detail


def test_the_pending_hold_raised_the_cannot_be_sold_alert():
    """The page's alert 'a held lot cannot be sold now' reads the text before the first ' | ' against four anchored openings."""
    from tests.p21_exit_texts import blocked_openings

    head = call(8.90).detail.split(" | ")[0]
    for name, opening in blocked_openings().items():
        assert not head.startswith(opening[:30]), (name, head)
    assert call(8.90).detail.count("no fresh printed bid") == 0


def test_a_stale_cycle_counted_as_a_reading():
    """A quote older than 30 s is no reading: the lot holds with today's words and no sale is made on it, whatever the previous reading was."""
    verdict = call(8.85, prev=8.90, age=120.0)
    assert verdict.reason is ExitReason.HOLD and "no fresh printed bid" in verdict.detail, verdict


def test_next_stop_reading_neither_counts_nor_resets_on_a_stale_cycle():
    """The memory after a cycle: this cycle's fresh bid, or what it was when the cycle had none (neither counts nor resets)."""
    assert lte.next_stop_reading(8.95, 8.90, 8.90, 5.0) == 8.90
    assert lte.next_stop_reading(8.95, 8.90, 8.90, 120.0) == 8.95, "a stale cycle reset the count"
    assert lte.next_stop_reading(None, 8.90, 8.90, 120.0) is None
    assert lte.next_stop_reading(8.95, None, None, None) == 8.95, "an unknown age is not fresh"
    assert lte.next_stop_reading(8.95, math.nan, 8.9, 5.0) == 8.95
    assert lte.next_stop_reading("x", 8.9, 8.9, 5.0) == 8.90, "a prior that is not a real number is unknown, never a ceiling"
    assert lte.next_stop_reading(8.95, 9.0, 8.8, 5.0) == 8.80, "the lower of the sellable and the printed bid, as decide reads it"


def test_a_pending_lot_due_for_the_same_day_sale_was_held():
    """The wait is for a lot that would otherwise be HELD: a lot due for the same-day sale is sold at once, as `long_term_session_end` (gap 8)."""
    due = call(8.90, now=dt.datetime(2026, 9, 3, 15, 45, tzinfo=ET), close_min=20.0)
    assert due.reason is lte.LongTermExitReason.SESSION_END and due.should_close, due
    earlier_day = call(8.90, opened=dt.datetime(2026, 9, 2, 10, 0, tzinfo=ET))
    assert earlier_day.reason is lte.LongTermExitReason.SESSION_END, earlier_day


def test_an_armed_lot_through_the_line_was_held_by_the_wait():
    """An armed lot (a fresh bid reached +10%) that falls through the line in one cycle is sold by the floor, at the same bid, as `long_term_profit_floor`
    (gap 7); a lot that was never armed waits."""
    armed = call(8.90, floor_peak=11.2)
    assert armed.reason is lte.LongTermExitReason.PROFIT_FLOOR and armed.should_close, armed
    assert call(8.90, floor_peak=10.5).reason is ExitReason.HOLD, "10.5 is +5%: not armed"


def test_the_target_kept_its_label_for_a_lot_in_the_wait():
    """Rung order: the target is decided before the stop, so a bid above the target sells as the target whatever the memory holds."""
    assert call(11.6, prev=8.9).reason is lte.LongTermExitReason.TARGET


def test_a_hard_line_at_or_under_the_stop_waited_anyway(caplog):
    """A hard line that is not above the stop (a later stop row of 0.15 or 0.20 with the hard line at 0.15) reads the rule OFF, with ONE ERROR that
    names both values: the plain stop runs, the safe direction. It is not a settings relation (that would refuse his stop row)."""
    cfg = load_config(env={})
    lt._REPORTED.clear()
    with caplog.at_level(logging.ERROR, logger="tbot.paper_trading.compute.long_term"):
        for stop, hard in ((0.15, 0.15), (0.20, 0.15), (0.10, 0.10), (0.12, 0.10)):
            for _ in range(2):
                profile = profile_from_config({**cfg, "long_term_stop_fraction": stop, HARD: hard, ON: True})
                assert profile.stop_second_reading is False, (stop, hard)
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 4, "one ERROR a boot for each pair, not one a cycle: " + str(messages)
    both = [m for m in messages if HARD in m and "long_term_stop_fraction" in m and "0.15" in m and "0.2" in m]
    assert len(both) == 1, messages
    lt._REPORTED.clear()
    on = profile_from_config({**cfg, "long_term_stop_fraction": 0.10, HARD: 0.15, ON: True})
    assert on.stop_second_reading is True and on.stop_hard_fraction == 0.15
    lt._REPORTED.clear()


@pytest.mark.parametrize("bad", [True, "0.15", None, math.nan, math.inf, 0.05, 0.9, -0.15])
def test_a_bad_hard_fraction_turned_the_wait_on_with_a_made_up_line(bad):
    """A hard line that is not a number from 0.10 to 0.50 switches the rule OFF (the plain stop), never to the nearest number."""
    lt._REPORTED.clear()
    profile = profile_from_config({**load_config(env={}), "long_term_stop_fraction": 0.10, HARD: bad, ON: True})
    assert profile.stop_second_reading is False, bad
    lt._REPORTED.clear()


@pytest.mark.parametrize("bad", ["True", 1, 0, None, "yes"])
def test_a_switch_that_was_not_a_bool_turned_the_wait_on(bad):
    """Only the exact boolean True turns the wait on (the rule delays a sale, so unknown restrains: the plain stop)."""
    lt._REPORTED.clear()
    assert profile_from_config({**load_config(env={}), "long_term_stop_fraction": 0.10, ON: bad}).stop_second_reading is False
    lt._REPORTED.clear()


def test_a_frozen_rule_without_the_keys_raised_in_the_profile():
    """The rule loop's frozen configuration RAISES on `.get` for a key it never recorded: a rule registered before the keys existed has none, and the
    profile reads it as the plain stop (asked with `in` first)."""
    class Frozen(dict):
        def get(self, key, default=None):
            return self[key]

        def __getitem__(self, key):
            if key not in self:
                raise LookupError(key)
            return super().__getitem__(key)

    held = Frozen({k: v for k, v in load_config(env={}).items() if k not in (ON, HARD)})
    profile = profile_from_config(held)
    assert profile.stop_second_reading is False and profile.stop_hard_fraction == 0.15


def test_the_profile_default_was_the_new_rule():
    """A profile built directly (a test, a replay's hand-made value) is the old rule: the fields default to the plain stop."""
    base = dict(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14, target_dte=28, max_dte=90, take_profit_fraction=0.15,
                stop_fraction=0.10, max_hold_days=45, max_fires_per_day=10, event_flatten_lead_days=3)
    profile = LongTermProfile(**base)
    assert profile.stop_second_reading is False and profile.stop_hard_fraction == 0.15


# ============================================================================================ the keys
def test_the_stop_keys_differed_between_the_three_doors():
    assert DEFAULTS[ON] is True and DEFAULTS[HARD] == 0.15 and isinstance(DEFAULTS[HARD], float)
    assert LONG_TERM_RANGES[HARD] == (0.10, 0.50) == BOUNDS[HARD] == lt._RANGES[HARD] == ENV_RANGES[HARD]
    base = load_config(env={})
    for good in (0.10, 0.15, 0.5, 0.25):
        accepted, complaints = validate_overlay({HARD: good}, dict(base))
        assert accepted == {HARD: good} and not complaints, (good, complaints)
    for bad in (0.09, 0.51, True, "0.15", None, math.nan, math.inf):
        assert HARD not in validate_overlay({HARD: bad}, dict(base))[0], bad
    assert validate_overlay({ON: False}, dict(base))[0] == {ON: False}
    assert ON not in validate_overlay({ON: 0}, dict(base))[0]


def test_a_hard_line_relation_refused_his_stop_row():
    """The relation is NOT a settings relation: a `config_table.RELATIONS` entry would refuse the row that breaks it, and the row that breaks it is
    his own stop row (0.15 or 0.20 after Fri 4 Dec). The stop row is accepted whatever the hard line is."""
    from tbot.storage import config_table

    base = load_config(env={})
    for stop in (0.15, 0.20, 0.25):
        accepted, complaints = validate_overlay({"long_term_stop_fraction": stop}, {**base, HARD: 0.15})
        assert accepted == {"long_term_stop_fraction": stop} and not complaints, (stop, complaints)
    related = [rel for rel in getattr(config_table, "RELATIONS", ()) if HARD in repr(rel)]
    assert not related, related


def test_a_prod_profile_waited_for_a_second_reading():
    """Paper only, and enforced: a prod profile (or real-money credentials) runs the switch False at every door, judged with `is not`."""
    assert config.LONG_TERM_STOP_SECOND_READING_PINNED == {ON: False}
    assert config.LONG_TERM_STOP_SECOND_READING_ROLLBACK == {ON: False}
    cfg = load_config(env={})
    for env in ({"TBOT_PROFILE": "prod"}, {"HOOD_USERNAME": "x", "HOOD_PASSWORD": "y"}):
        for hostile in (True, 1, "true", None):
            assert enforce_profile({**cfg, ON: hostile}, dict(env))[ON] is False, (env, hostile)
    assert enforce_profile(dict(cfg), {"TBOT_PROFILE": "paper"})[ON] is True


def test_the_stop_rollback_row_was_deleted_by_a_bare_apply():
    """The built-in default (True) is the decision, so a bare `config_sync --apply` would delete the False row and re-seed True: kept."""
    assert ON in standing_rollback_rows(DEFAULTS, {ON: False})
    assert ON not in standing_rollback_rows(DEFAULTS, {ON: True})
    assert ON not in standing_rollback_rows(DEFAULTS, {ON: 0}), "a 0 is not the operator going back"
    assert HARD not in standing_rollback_rows(DEFAULTS, {HARD: 0.2}), "the hard line has no rollback row"


def test_the_stop_rule_keys_became_tunable():
    """Neither key is a tuned key: no parameter version is bumped by a `config_sync --set`, no review proposes them."""
    from tbot.learning import tier_promotion
    from tbot.research import rule_review

    tunable = {key for keys in tier_promotion.TUNABLE_KEYS.values() for key in keys}
    assert not {ON, HARD} & tunable
    assert not {ON, HARD} & set(rule_review.PAPER_PROPOSAL_KEYS)


def test_the_switches_page_had_no_description_of_the_stop_switch():
    from tbot.web import api

    assert ON in api._SWITCH_WHAT and len(api._SWITCH_WHAT[ON]) > 40
    text = api._SWITCH_WHAT[ON]
    # 27 Nov 2026 (RL mutant run): "second" is also in the key's own name, so the first form of this check could not fail. The words themselves:
    assert "sold by the stop at the second fresh printed bid in a row" in text and "or at once at the hard line" in text, text
    assert "A prod profile always sets this switch to OFF" in text and "set the settings row long_term_stop_second_reading to false" in text, text


def test_the_boot_never_said_which_stop_rule_runs(caplog):
    """One INFO a boot, with the values, their sources and the way back; an OFF line when the rule is off, and the reason when it switched itself off."""
    from tbot.learning.long_term_entry_boot import report_long_term_stop_rule

    cfg = {**load_config(env={}), "long_term_stop_fraction": 0.10}
    with caplog.at_level(logging.INFO):
        report_long_term_stop_rule(cfg, DEFAULTS, {}, {})
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "long_term stop: sold at the second fresh reading in a row at or under -10%, or at once at -15%" in text, text
    assert ON in text and HARD in text and "default" in text and "Rollback: set long_term_stop_second_reading to false, then restart" in text
    caplog.clear()
    with caplog.at_level(logging.INFO):
        report_long_term_stop_rule({**cfg, ON: False}, DEFAULTS, {ON: False}, {})
    assert "long_term stop: plain, sold at the first fresh reading at or under -10%" in " ".join(r.getMessage() for r in caplog.records)
    caplog.clear()
    with caplog.at_level(logging.INFO):
        report_long_term_stop_rule({**cfg, "long_term_stop_fraction": 0.20}, DEFAULTS, {"long_term_stop_fraction": 0.20}, {})
    again = " ".join(r.getMessage() for r in caplog.records)
    assert "plain" in again and "0.15" in again and "0.2" in again and "not above" in again, again


# ============================================================================================ through the engine
def _rig(**extra) -> Rig:
    rig = Rig(config_extra={"long_term_stop_fraction": 0.10, **extra})
    rig.eng.process_started_at = at(9, 0)                  # a process that started before the lot was bought: the memory applies to it
    return rig


def test_the_stop_waited_for_nothing_through_the_engine():
    """Rig: 8.00 paid. A first reading at -11% (7.10) holds; a reading back above the line (7.70) holds; a first reading again (7.10) holds."""
    rig = _rig()
    rig.tick(11, 0, 7.10)
    assert rig.held and rig.look[0] == str(ExitReason.HOLD), rig.look
    assert "first fresh reading" in rig.look[1], rig.look
    rig.tick(11, 1, 7.70)
    assert rig.held
    rig.tick(11, 2, 7.10)
    assert rig.held, "the reading above the line ended the wait: the next one is a first reading again"


def test_the_second_reading_under_the_line_did_not_sell_through_the_engine():
    rig = _rig()
    rig.tick(11, 0, 7.10)
    assert rig.held
    rig.tick(11, 1, 7.05)
    assert not rig.held and rig.look[0] == "long_term_stop", rig.look
    assert "second fresh reading in a row" in rig.look[1] and "$7.10" in rig.look[1], rig.look


def test_the_memory_was_written_before_decide():
    """The memory is written AFTER `decide` with this cycle's bid: written before, the one low reading would be judged against itself and sell."""
    rig = _rig()
    rig.tick(11, 0, 7.10)
    assert rig.held, "a first reading sold the lot: the memory was written before decide"
    assert next(iter(rig.eng._stop_readings.values()))[0] == pytest.approx(7.10)


def test_a_stale_cycle_reset_the_count():
    """A cycle with no fresh printed bid neither counts nor resets: reading, blind cycle, reading = a second reading."""
    rig = _rig()
    rig.tick(11, 0, 7.10)
    rig.stale_by_s = 120.0
    rig.tick(11, 1, 7.00)
    assert rig.held, "a stale cycle counted as a reading and sold the lot"
    rig.stale_by_s = 0.0
    rig.tick(11, 2, 7.05)
    assert not rig.held and rig.look[0] == "long_term_stop", "the blind cycle reset the count: the lot waited for a third reading"


def test_a_stale_bid_above_the_line_reset_the_count_through_the_engine():
    """M42 of the verifier of 27 Nov 2026 (the engine handing age 0 to `next_stop_reading`) lived because the older stale-cycle test sells at the same cycle
    whether the blind cycle was counted or not. Here it matters: a first reading under the line, a STALE bid above it, a second fresh reading under
    the line. The stale cycle neither counts nor resets, so the lot is sold at that second fresh reading; a stale bid taken as a fresh one would have
    reset the count and the lot would have waited for a third."""
    rig = _rig()
    rig.tick(11, 0, 7.10)
    assert rig.held
    rig.stale_by_s = 120.0
    rig.tick(11, 1, 7.90)
    assert rig.held
    assert next(iter(rig.eng._stop_readings.values()))[0] == pytest.approx(7.10), "a stale bid above the line replaced the stop memory"
    rig.stale_by_s = 0.0
    rig.tick(11, 2, 7.05)
    assert not rig.held and rig.look[0] == "long_term_stop", f"the stale cycle reset the count: {rig.look}"
    assert "second fresh reading in a row" in rig.look[1] and "$7.10" in rig.look[1], rig.look


def test_a_stale_bid_under_the_line_counted_as_a_first_reading_through_the_engine():
    """The other half of M42: a fresh bid above the line, a STALE bid under it, then a fresh bid under it. The stale bid counted for nothing, so the fresh
    one is a FIRST reading and holds; the lot is sold at the next fresh one. A stale bid counted as a reading would have sold the lot at the first fresh one."""
    rig = _rig()
    rig.tick(11, 0, 7.70)
    assert rig.held
    rig.stale_by_s = 120.0
    rig.tick(11, 1, 7.00)
    assert rig.held
    assert next(iter(rig.eng._stop_readings.values()))[0] == pytest.approx(7.70), "a stale bid under the line replaced the stop memory"
    rig.stale_by_s = 0.0
    rig.tick(11, 2, 7.05)
    assert rig.held, "the stale bid counted as a first reading: the lot was sold at its first fresh reading under the line"
    rig.tick(11, 3, 7.00)
    assert not rig.held and rig.look[0] == "long_term_stop", rig.look


def test_the_hard_line_sold_at_once_through_the_engine():
    rig = _rig()
    rig.tick(11, 0, 6.80)
    assert not rig.held and rig.look[0] == "long_term_stop" and "sold at once" in rig.look[1], rig.look


def test_a_lot_opened_before_the_restart_waited_for_a_second_reading():
    """A lot opened before this process started has no measured reading path: the plain stop sells at the first reading (the safe direction)."""
    rig = Rig(config_extra={"long_term_stop_fraction": 0.10})
    rig.eng.process_started_at = at(10, 30)               # started after the lot was bought at 10:00
    rig.tick(11, 0, 7.10)
    assert not rig.held and rig.look[0] == "long_term_stop", rig.look
    assert "second fresh reading" not in rig.look[1]


def test_the_memory_was_kept_with_the_switch_off():
    """With the switch off nothing is read, kept or written: a switched-off process is byte for byte the engine that existed before."""
    rig = _rig(**{ON: False})
    rig.tick(11, 0, 7.10)
    assert not rig.held and rig.look[0] == "long_term_stop", rig.look
    assert rig.eng._stop_readings == {}
    rig = _rig(**{ON: False})
    rig.tick(11, 0, 7.70)
    assert rig.eng._stop_readings == {}


def test_a_prod_profile_kept_a_stop_memory():
    """The engine's second lock: only the exact switch True and the exact profile `paper` read or write the memory."""
    for extra in ({"profile": "prod"}, {ON: 1}, {ON: "true"}):
        rig = _rig(**extra)
        pos = next(iter(rig.pf.open_positions))
        assert rig.eng._stop_reading(pos, sellable=7.1, quote=None, quote_age_s=1.0) == (None, False), extra
        assert rig.eng._stop_readings == {}, extra


def test_the_manual_sell_verdict_line_wrote_the_memory(caplog):
    """The L-C6 line beside a manual Sell asks the strategy's own rules what they would have said and observes nothing."""
    rig = _rig()
    rig.tick(11, 0, 7.10)
    stored = dict(rig.eng._stop_readings)
    rig.eng.manual_close_requested = frozenset({OCC})
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        rig.tick(11, 1, 7.05)
    assert rig.look[0] == str(ExitReason.OPERATOR_MANUAL), rig.look
    assert rig.eng._stop_readings == stored, "a manual cycle wrote the stop memory"
    verdict = [r.getMessage() for r in caplog.records if "manual close rule verdict" in r.getMessage()]
    assert verdict and "long_term_stop" in verdict[0], verdict


def test_a_second_lot_of_one_contract_inherited_the_count():
    """The key is (venue, contract, the lot's fill time): a contract re-bought is a new lot with no first reading; the memory is forgotten when
    the lot leaves the book."""
    rig = _rig()
    rig.tick(11, 0, 7.10)
    assert len(rig.eng._stop_readings) == 1
    rig.tick(11, 1, 7.05)                                  # the second reading sells the lot
    assert not rig.held
    rig.tick(11, 2, 7.05)                                  # the next exit stage forgets a lot that left the book
    assert rig.eng._stop_readings == {}, "the memory of a lot that left the book was kept"


def test_the_engine_decided_twice_on_one_cycles_reading(monkeypatch):
    """One lot, one cycle, one `decide` call: the count moves at most once a cycle (the in-cycle retry never calls it again)."""
    rig = _rig()
    calls: list[dict] = []
    real = lte.decide

    def spy(**kw):
        calls.append(kw)
        return real(**kw)

    monkeypatch.setattr(lte, "decide", spy)
    rig.tick(11, 0, 7.10)
    assert len(calls) == 1, len(calls)
    assert calls[0]["stop_memory"] is True and calls[0]["stop_previous_bid"] is None
    rig.tick(11, 1, 7.70)
    assert len(calls) == 2 and calls[1]["stop_previous_bid"] == pytest.approx(7.10)


def test_a_fault_in_the_stop_memory_stopped_the_exit_of_a_lot(monkeypatch):
    """The per-position `try` skips a lot's whole exit check on a raise: the memory step never raises, and a fault in it is the plain stop."""
    rig = _rig()

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(lte, "next_stop_reading", boom)
    rig.tick(11, 0, 7.10)
    assert not rig.held and rig.look[0] == "long_term_stop", rig.look


def test_the_exit_snapshot_carried_no_previous_reading():
    """The parameter-candidate step reads the snapshot: it carries the previous reading `decide` saw and whether the memory applied."""
    rig = _rig()
    rig.tick(11, 0, 7.10)
    snap = rig.eng.long_term_exit_snapshots()[OCC]
    assert snap["stop_previous_bid"] is None and snap["stop_memory"] is True, snap
    rig.tick(11, 1, 7.70)
    snap = rig.eng.long_term_exit_snapshots()[OCC]
    assert snap["stop_previous_bid"] == pytest.approx(7.10) and snap["stop_memory"] is True, snap


def test_the_candidate_step_judged_a_hypothetical_stop_on_one_reading(tmp_path):
    """The hypothetical stop (a proposed `long_term_stop_fraction`) is judged on the SAME two readings the real lot had: with the previous reading
    under the proposed line it sells at the second; with the previous reading above it, nothing is recorded (a first reading is a hold)."""
    from tbot.learning import parameter_candidates as pc
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    cfg = {**load_config(env={}), "long_term_stop_fraction": 0.20, HARD: 0.15, ON: True}
    base = dict(now=NOW, asof=NOW.date(), config=cfg, occ_symbol="TSLA261030C00400000", entry_price=10.0, quantity=1, mark=8.7, sellable=8.7,
                opened_at=OPENED, expiry=dt.date(2026, 10, 30), printed_bid=8.7, quote_age_s=5.0, next_event_date=None, close_before_end_min=20.0,
                real_exit_reason="hold", stop_memory=True)
    pc._long_term_exit_candidate(conn, "long_term_stop_fraction", 0.10, pc.LongTermCandidateContext(**base, stop_previous_bid=8.9))
    assert conn.execute("SELECT count(*) FROM strategy_parameter_candidate").fetchone()[0] == 1, "the second reading under the proposed line sold nothing"
    conn2 = connect(tmp_path / "t2.sqlite3")
    migrate(conn2)
    pc._long_term_exit_candidate(conn2, "long_term_stop_fraction", 0.10, pc.LongTermCandidateContext(**base, stop_previous_bid=9.5))
    assert conn2.execute("SELECT count(*) FROM strategy_parameter_candidate").fetchone()[0] == 0, "a first reading was judged as a sale"


# ============================================================================================ the grader and S10
def test_the_grader_graded_a_monday_row_with_the_plain_stop():
    """The grader walks the previous fresh bid: a Monday row (dials row of 30 Nov 09:30: the rule on) that dips to -11% and recovers is not stopped; the
    same path under the 27 Nov row (the plain 10% stop) is. One path, two rows, two grades."""
    from tbot.research import what_if_ladder as wl
    from tests.test_what_if_ladder import path, row

    monday = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    friday = dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET)
    bids = [9.5, 8.9, 9.6, 10.6, 11.6, 11.5, 11.4, 11.3]
    plain = wl.grade_row(row(at=friday), path(friday, bids), schedule=[])
    waited = wl.grade_row(row(at=monday), path(monday, bids), schedule=[])
    assert plain.exit_reason == "long_term_stop", plain
    assert waited.exit_reason == "long_term_target", waited
    assert plain.dials_hash != waited.dials_hash


def test_the_grader_graded_an_old_row_with_the_second_reading():
    """An older row keeps the plain stop: the rows of 24 and 25 Nov (stop 0.15) are not graded by a rule that was not in force."""
    from tbot.research import what_if_ladder as wl
    from tests.test_what_if_ladder import T24, path, row

    grade = wl.grade_row(row(at=T24), path(T24, [9.5, 8.4, 9.6, 10.6, 11.6, 11.5]), schedule=[])
    assert grade.exit_reason == "long_term_stop", "the 15% stop of 24 Nov sold at the first reading under it"


def test_the_grader_second_reading_followed_the_decide_it_walks():
    """Two readings in a row under the line sell on the second, at the bid of the observation after it (decide on k, sell on k+1)."""
    from tbot.research import what_if_ladder as wl
    from tests.test_what_if_ladder import path, row

    monday = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    grade = wl.grade_row(row(at=monday), path(monday, [9.5, 8.9, 8.8, 8.7, 8.6]), schedule=[])
    assert grade.exit_reason == "long_term_stop"
    assert grade.decided_at == (monday + dt.timedelta(minutes=3)).astimezone(dt.UTC), "the second reading (minute 3) decides"
    assert grade.exit_price == pytest.approx(8.7)


@pytest.mark.parametrize("stale_age", [30.01, 120.0, None], ids=["just_over_30s", "two_minutes", "age_unknown"])
def test_a_stale_reading_reset_the_graders_stop_count(stale_age):
    """RL delta verify 2, note W5 (28 Nov 2026): "a stale cycle neither counts nor resets" (`next_stop_reading`) holds for the grader's walk only if the
    grader hands the memory step the observation's own age. Handed an age of 0 it read a stale bid as a fresh one: a stale bid ABOVE the line between two
    fresh readings under it reset the count (the second reading was taken for a first one), moving the grade one reading later than the live bot's.
    Monday dials row (the rule on): the line is 9.00, the hard line 8.50. Bids 9.5, 8.9 (a first reading), 9.6 STALE, 8.8 (the second reading in a row:
    it decides, and the sale is at the NEXT observation, 8.7)."""
    from tbot.research import what_if_ladder as wl
    from tests.test_what_if_ladder import path, row

    monday = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    grade = wl.grade_row(row(at=monday), path(monday, [9.5, 8.9, 9.6, 8.8, 8.7, 8.6, 9.0], ages={3: stale_age}), schedule=[])
    assert grade.exit_reason == "long_term_stop", grade
    assert grade.decided_at == (monday + dt.timedelta(minutes=4)).astimezone(dt.UTC), "the second fresh reading (minute 4) decides, the stale bid at minute 3 moved nothing"
    assert grade.exit_price == pytest.approx(8.7), "the sale is at the observation after the decision"


@pytest.mark.parametrize("stale_age", [30.01, 120.0, None], ids=["just_over_30s", "two_minutes", "age_unknown"])
def test_a_stale_reading_counted_in_the_graders_stop_count(stale_age):
    """The other way (note W5): a stale bid UNDER the line must not count as a reading. After a fresh bid above the line, a stale 8.9 and a fresh 8.8 are
    ONE fresh reading under the line, a first one: the lot is held, the bid recovers and the walk ends with the lot open (no grade, not a stop).
    Handed an age of 0 the stale 8.9 counted and the 8.8 sold it."""
    from tbot.research import what_if_ladder as wl
    from tests.test_what_if_ladder import path, row

    monday = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    grade = wl.grade_row(row(at=monday), path(monday, [9.5, 9.6, 8.9, 8.8, 9.7, 9.8, 9.9], ages={3: stale_age}), schedule=[])
    assert grade.exit_reason is None and grade.basis == "unknown", f"a stale reading under the line counted as the first of two: {grade}"


def test_a_30_second_old_reading_was_not_stale_in_the_graders_stop_count():
    """The bound is the exits' own, 30 s: a reading exactly 30 s old is FRESH (`fresh_printed_bid`: stale only above it), so it counts and resets in the grader
    as in the engine. Pins the two sides of the bound next to the tests above."""
    from tbot.research import what_if_ladder as wl
    from tests.test_what_if_ladder import path, row

    monday = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    grade = wl.grade_row(row(at=monday), path(monday, [9.5, 8.9, 9.6, 8.8, 8.7, 8.6, 9.0], ages={3: 30.0}), schedule=[])
    assert grade.decided_at == (monday + dt.timedelta(minutes=5)).astimezone(dt.UTC), "a fresh 9.6 at exactly 30 s resets the count: the second reading is at minute 5"


def test_s10_replayed_a_stop_that_is_not_live():
    """The daily review's S10 replays a plain stop as 'now' and one step tighter or looser. With the rule on in the settings it models the live rule in
    both arms: a first reading under the line waits, the second sells, the hard line sells at once."""
    from tbot.research import practice_splits as ps

    day = dt.date(2026, 11, 30)
    opened = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    bids = tuple((opened + dt.timedelta(minutes=k), b, 3.0) for k, b in enumerate([9.5, 8.9, 9.6, 8.9, 8.8, 9.9], start=1))
    lot = ps.LotInput(day, "TSLA261218C00400000", opened, opened + dt.timedelta(hours=1), 10.0, 9.9, 1, -1.0, bids)
    plain = ps.replay_exit(lot, 0.10, 0.15)
    waited = ps.replay_exit(lot, 0.10, 0.15, hard=0.15)
    assert plain[1] == "stop" and plain[0] == 8.9 and plain[2] == opened + dt.timedelta(minutes=2)
    assert waited[1] == "stop" and waited[0] == 8.8 and waited[2] == opened + dt.timedelta(minutes=5), waited
    jump = ps.LotInput(day, lot.occ, opened, lot.closed_at, 10.0, 9.9, 1, -1.0, ((opened + dt.timedelta(minutes=1), 8.4, 3.0),))
    assert ps.replay_exit(jump, 0.10, 0.15, hard=0.15)[:2] == (8.4, "stop")


def test_s10_modelled_the_live_rule_in_both_arms(monkeypatch):
    """RL mutant run (27 Nov 2026): through `evaluate_long_term` the current-stop arm and the stepped arm each get the hard line the bot reads from the
    settings (`stop_rule_hard`), so the paired difference compares two live rules; with the switch off both arms are the plain stop."""
    from tbot.research import practice_splits as ps

    day = dt.date(2026, 11, 30)
    opened = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    lot = ps.LotInput(day, "TSLA261218C00400000", opened, opened + dt.timedelta(hours=1), 10.0, 9.9, 1, -1.0,
                      tuple((opened + dt.timedelta(minutes=k), b, 3.0) for k, b in enumerate([9.5, 8.9, 9.6, 8.9, 8.8], start=1)))
    calls: list[tuple[float, float | None]] = []
    real = ps.replay_exit

    def spy(lot_, stop, target, hard=None):
        calls.append((round(stop, 4), hard))
        return real(lot_, stop, target, hard=hard)

    monkeypatch.setattr(ps, "replay_exit", spy)
    settings = {"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15, "long_term_target_dte": 28, ON: True, HARD: 0.15}
    ps.evaluate_long_term([lot], settings, [day])
    arms = {stop: hard for stop, hard in calls}
    assert arms and all(hard == 0.15 for _stop, hard in calls), calls
    assert 0.1 in arms, "the current-stop arm is replayed with the hard line"
    calls.clear()
    ps.evaluate_long_term([lot], {**settings, ON: False}, [day])
    assert calls and all(hard is None for _stop, hard in calls), calls


def test_the_app_dropped_the_stop_memory_of_a_lot_from_the_candidate_context(tmp_path):
    """RL fix round 1 (S2, 27 Nov 2026): `Application._build_long_term_candidate_context` copies the engine's exit snapshot of each lot into the context the
    candidate step judges a hypothetical stop on. A snapshot that carries the previous fresh bid and the memory flag reaches the context with both, flat and
    per lot; the flag is the exact `True` (a truthy 1 or a missing key is no memory), so a hypothetical stop is judged on the SAME two readings the live lot had."""
    from tbot.app import build
    from tests.test_run_parameter_candidates_long_term_wiring import (
        NOW,
        OPEN_RESULT,
        _near_far_quotes,
        _snapshot,
        _up_tape,
    )

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        near, far = _near_far_quotes()
        app.engine.last_snapshot = _snapshot(near, far)
        app.bar_stage = _up_tape()
        base = {"occ_symbol": near.occ_symbol, "entry_price": 8.0, "quantity": 1, "mark": 7.0, "sellable": 7.0, "opened_at": NOW,
                "expiry": near.expiry, "printed_bid": 7.0, "quote_age_s": 4.0, "next_event_date": None, "real_exit_reason": None}
        snaps = {"a": {**base, "stop_previous_bid": 7.10, "stop_memory": True},
                 "b": {**base, "occ_symbol": far.occ_symbol, "stop_previous_bid": 6.90, "stop_memory": 1},      # a truthy 1 is no memory
                 "c": dict(base)}                                                                                  # an older snapshot: neither key
        app.engine.long_term_exit_snapshots = lambda: snaps
        ctx = app._build_long_term_candidate_context(NOW, OPEN_RESULT)
        got = [(lot.occ_symbol, lot.stop_previous_bid, lot.stop_memory) for lot in ctx.lots]
        assert got == [(near.occ_symbol, 7.10, True), (far.occ_symbol, 6.90, False), (near.occ_symbol, None, False)], got
        assert (ctx.stop_previous_bid, ctx.stop_memory) == (None, False), "the flat fields are the LAST lot's"
    finally:
        app.close()


def test_the_daily_review_read_the_hard_line_from_a_stale_place():
    """`evaluate_long_term` models the rule from the settings the bot runs on: switch True and a hard line above the stop; otherwise the plain stop."""
    from tbot.research import practice_splits as ps

    assert ps.stop_rule_hard({"long_term_stop_second_reading": True, HARD: 0.15}, 0.10) == 0.15
    assert ps.stop_rule_hard({"long_term_stop_second_reading": False, HARD: 0.15}, 0.10) is None
    assert ps.stop_rule_hard({"long_term_stop_second_reading": True, HARD: 0.15}, 0.15) is None, "a hard line not above the stop: the rule is off"
    assert ps.stop_rule_hard({}, 0.10) is None


def test_the_stop_second_reading_build_added_an_order_site():
    engine = (SRC / "engine.py").read_text()
    app = (SRC / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)


def test_the_replay_figures_moved():
    """The replay of the brief, on the 36 recorded paths, is hindsight and lives in the entry; the code's own rule is pinned here on a miniature of
    the 27 Nov 450 call: bought 5.50, first reading 4.95 (-10.0%) held, the bid back at the price paid, the target at +15% sold."""
    entry = 5.50
    first = call(4.95, entry=entry)
    assert first.reason is ExitReason.HOLD, first
    later = call(6.35, entry=entry, prev=4.95)
    assert later.reason is lte.LongTermExitReason.TARGET and later.should_close, later
    plain = call(4.95, entry=entry, profile=_profile(stop_second_reading=False))
    assert plain.reason is lte.LongTermExitReason.STOP and plain.detail.startswith("fresh printed bid $4.95 is -10.0% of the $5.50 paid")
