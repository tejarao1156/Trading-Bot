"""F14 (24 Nov 2026): a daily table of this week's 15% stop against the 20% stop on the same lots (hindsight, before fees).

THE MISTAKE. The review's existing paper replay scans only a lot's HELD path (``practice_splits.replay_exit``) and returns the lot's real exit
("actual") when nothing triggers. The held path ends at the real exit, so (1) a lot that really stopped at 15% has no bid after its sale: the 20%
arm finds no trigger and returns the 15% sale, and the table would show "no difference" on every lot that stopped, whatever the price did next;
(2) a lot sold by hand returns the hand sale in both arms (8 and 9 of the 19 lots), so the 20% arm read $608 too low. The new replay walks the
held path AND the option book after the real exit, never returns "actual", and leaves a lot whose path ends before the same-day sale out of
BOTH sums, counted. On the 19 real lots it gives -$240, -$275 and +$135 a day (+$381 at 15% against +$761 at 20%), the figures of the hand replay.

Each test is named after a way this could have been built wrong. No network, no file outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import importlib.util
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

import tbot.research.stop_pair as sp
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.research import eod_review as er
from tbot.research import rule_review_record as rec

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"
DAY = dt.date(2026, 11, 23)
FLATTEN = dt.datetime(2026, 11, 23, 15, 40, tzinfo=ET)
OCC = "TSLA261204C00400000"


def at(hhmm: str, day: dt.date = DAY) -> dt.datetime:
    h, m, *rest = (int(x) for x in hhmm.split(":"))
    return dt.datetime(day.year, day.month, day.day, h, m, rest[0] if rest else 0, tzinfo=ET)


def pts(*items, age=3.0, carried=None):
    """``(HH:MM[:SS], bid)`` -> path points."""
    return tuple(sp.PathPoint(at(t), bid, age, carried) for t, bid in items)


def lot(*, held=(), after=(), paid=8.00, opened="10:04", closed="10:30", net=-120.0, reason="long_term_stop", detail=None, qty=1, why=None):
    return sp.StopPairLot(OCC, qty, at(opened), at(closed), paid, 6.80, net, reason, detail, held, after, why)


def one(lt, *, stop, target=0.15, flatten=FLATTEN):
    return sp.arm_result(lt, stop=stop, target=target, flatten_at=flatten)


# ------------------------------------------------------------------------------------------------ the two traps
def test_a_replay_arm_kept_the_actual_exit_when_the_path_ended():
    """A lot sold at its real 15% stop at 10:30. The price then falls to the 20% line and later recovers. The held path ends at the sale; the
    book continues. The 20% arm must walk on and sell at ITS stop, not return the 15% sale."""
    held = pts(("10:05", 7.9), ("10:20", 7.4), ("10:30", 6.80))                       # -15% at 10:30: the real sale
    after = pts(("10:45", 6.7), ("11:00", 6.40), ("11:30", 7.0), ("15:40", 7.5))      # -20% at 11:00
    lt = lot(held=held, after=after)
    a15, a20 = one(lt, stop=0.15), one(lt, stop=0.20)
    assert (a15.reason, a15.price, a15.at) == ("stop", 6.80, at("10:30"))
    assert (a20.reason, a20.price, a20.at) == ("stop", 6.40, at("11:00")), "the 20% arm returned the 15% sale"
    assert a15.complete and a20.complete
    recovery = lot(held=held, after=pts(("10:45", 6.7), ("11:30", 7.0), ("15:40", 7.5)))
    assert one(recovery, stop=0.20).reason == "session_end" and one(recovery, stop=0.20).price == 7.5, "no -20% bid: the same-day sale"


def test_a_lot_with_no_held_path_was_replayed_from_the_sale_on():
    """The review of 24 Nov, F14 finding 1 (the mirror image of the end-of-path trap). A lot paid 8.00 really stopped at -15% at 10:12. With
    its held path present the arms differ; with the held path MISSING (a lot_paths key that did not match, a restart in the hold, a pruned row)
    the replay started after the real sale and gave ``session_end 15:40 @ 7.00`` for BOTH arms, complete, a difference of +$0.00, printed beside
    "the stop it really ran under: -15%". A path that does not reach back to the fill is not a replay of the hold."""
    after = pts(("10:45", 6.9), ("15:40", 7.0))
    full = lt = lot(held=pts(("10:02", 7.9), ("10:12", 6.80)), after=after, opened="10:00", closed="10:12")
    assert one(full, stop=0.15).reason == "stop" and one(full, stop=0.15).complete and one(lt, stop=0.20).reason == "session_end"
    missing = lot(held=(), after=after, opened="10:00", closed="10:12", detail="at or below the -15% stop")
    for stop in (0.15, 0.20):
        arm = one(missing, stop=stop)
        assert not arm.complete and arm.price is None and arm.reason == "path_started_late" and arm.starts_at == at("10:45"), arm
    day = sp.build_day(DAY, [missing, full], target=0.15, flatten_at=FLATTEN)
    assert day.counted == (day.pairs[1],) and len(day.left_out) == 1
    why = day.left_out[0].left_out_why
    assert "starts 45 min after the fill" in why and "10:45:00 ET" in why, why
    text = "\n".join(sp.render_lines(day))
    assert "1 lot(s) are left out of both sums" in text and "left out: the 15% path starts 45 min after the fill" in text
    assert "+$0.00" not in sp._row(day.pairs[0]), "no zero difference is printed for a lot with no replay"


def test_a_held_path_that_started_late_was_called_complete():
    """180 seconds after the fill (three cycles) is the bound: exactly 180 s is complete, one second more is not, and a path that starts
    inside the bound but holds only the first sample is still judged on what follows."""
    after = pts(("15:40", 7.6))
    on_time = lot(held=(sp.PathPoint(at("10:03:00"), 7.9, 3.0),), after=after, opened="10:00")
    late = lot(held=(sp.PathPoint(at("10:03:01"), 7.9, 3.0),), after=after, opened="10:00")
    assert one(on_time, stop=0.20).complete and not one(late, stop=0.20).complete
    assert sp.START_GAP_S == 180.0
    stale_head = lot(held=(sp.PathPoint(at("10:01"), 7.9, 45.0), sp.PathPoint(at("10:09"), 7.9, 3.0)), after=after, opened="10:00")
    arm = one(stale_head, stop=0.20)
    assert not arm.complete and arm.reason == "path_started_late", "the stale first sample is no bid: the path starts at 10:09"
    assert "starts 9 min after the fill" in sp.build_day(DAY, [stale_head], target=0.15, flatten_at=FLATTEN).left_out[0].left_out_why
    none_at_all = lot(held=(), after=())
    assert not one(none_at_all, stop=0.20).complete
    assert "no fresh bid at all" in sp.build_day(DAY, [none_at_all], target=0.15, flatten_at=FLATTEN).left_out[0].left_out_why


def test_a_replay_arm_called_an_unfinished_path_a_result():
    """The path ends at 11:53 with no trigger and no bid at or after the same-day sale: the arm is incomplete (never "actual", never the
    lot's real sale), the lot is left out of BOTH sums, and the day counts it."""
    lt = lot(held=pts(("10:05", 7.9)), after=pts(("11:00", 7.5), ("11:53", 7.6)))
    arm = one(lt, stop=0.20)
    assert not arm.complete and arm.price is None and arm.reason == "path_ended" and arm.covered_to == at("11:53")
    day = sp.build_day(DAY, [lt, lot(held=pts(("10:05", 7.9)), after=pts(("15:40", 7.7)))], target=0.15, flatten_at=FLATTEN)
    assert len(day.pairs) == 2 and len(day.counted) == 1 and len(day.left_out) == 1
    assert "path ends before the same-day sale" in day.left_out[0].left_out_why and "11:53:00 ET" in day.left_out[0].left_out_why
    text = "\n".join(sp.render_lines(day))
    assert "1 lot(s) are left out of both sums" in text and "left out:" in text


def test_a_replay_arm_kept_trading_after_the_same_day_sale():
    """The first fresh bid at or after 15:40 is the same-day sale. A target bid at 15:41 is never read."""
    lt = lot(held=pts(("10:05", 7.9)), after=pts(("15:40", 7.6), ("15:41", 9.5)))
    arm = one(lt, stop=0.20)
    assert (arm.reason, arm.price, arm.at) == ("session_end", 7.6, at("15:40"))
    late_only = lot(held=pts(("10:05", 7.9)), after=pts(("15:41", 9.5)))
    assert one(late_only, stop=0.20).reason == "target", "a 15:41 bid IS the first at or after the flatten when no earlier one exists"


def test_a_stale_bid_triggered_a_replay_stop():
    """A bid whose quote was 31 s old is not a bid a rule may act on (the exits' 30 s bound); 30 s is."""
    lt = lot(held=(sp.PathPoint(at("10:05"), 6.0, 31.0), sp.PathPoint(at("10:06"), 6.0, None), sp.PathPoint(at("10:07"), 6.0, -1.0),
                  sp.PathPoint(at("10:04:30"), 7.9, 3.0)), after=pts(("15:40", 7.7)))
    assert one(lt, stop=0.15).reason == "session_end"
    edge = lot(held=(sp.PathPoint(at("10:05"), 6.0, 30.0),), after=pts(("15:40", 7.7)))
    assert one(edge, stop=0.15).reason == "stop"
    assert sp.FRESH_AGE_S == er.FRESH_QUOTE_AGE_S == 30.0


def test_a_carried_book_row_triggered_a_replay_target():
    """A carried row is a copy of an older read: it never triggers. A row with the flag unknown does (an older book)."""
    lt = lot(held=pts(("10:05", 7.9)), after=(sp.PathPoint(at("10:45"), 9.5, 4.0, True), *pts(("15:40", 7.6))))
    assert one(lt, stop=0.20).reason == "session_end"
    unknown = lot(held=pts(("10:05", 7.9)), after=(sp.PathPoint(at("10:45"), 9.5, 4.0, None), *pts(("15:40", 7.6))))
    assert one(unknown, stop=0.20).reason == "target"


@pytest.mark.parametrize("paid, bid, stop, reason", [(8.00, 6.80, 0.15, "stop"), (8.00, 6.40, 0.20, "stop"), (8.00, 9.20, 0.15, "target"),
                                                       (2.52, 2.898, 0.15, "target")])
def test_a_bid_at_exactly_minus_15_percent_missed_the_replay_stop(paid, bid, stop, reason):
    """8.00 paid and a bid of 6.80 is -15% in decimals and -14.999999999999991% in binary floating point: the exits' tolerance sells it."""
    lt = lot(paid=paid, held=pts(("10:05", bid)), after=pts(("15:40", paid)))
    assert one(lt, stop=stop).reason == reason
    assert sp.EDGE_TOLERANCE == lte.EDGE_TOLERANCE
    inside = lot(paid=paid, held=pts(("10:05", round(paid * (1 - stop) + 0.01, 2))), after=pts(("15:40", paid)))
    assert one(inside, stop=stop).reason == "session_end", "one tick inside the edge holds"


def test_the_replay_read_a_bid_from_before_the_fill():
    """A held-path sample before the fill (the loader keeps one minute of margin) is not a bid of the lot."""
    lt = lot(held=pts(("09:59", 5.0), ("10:05", 7.9)), after=pts(("15:40", 7.7)))
    assert one(lt, stop=0.15).reason == "session_end"


def test_the_book_row_beside_a_held_sample_outweighed_it():
    """Where a book row and a held sample are within 20 s, the held sample is kept: a book row at 10:30:10 (bid 6.0) next to the held
    sample at 10:30:00 (bid 7.9) is dropped; one at 10:30:21 is kept."""
    held = (sp.PathPoint(at("10:30:00"), 7.9, 3.0),)
    near = lot(held=held, after=(sp.PathPoint(at("10:30:10"), 6.0, 3.0), *pts(("15:40", 7.7))), opened="10:29")
    far = lot(held=held, after=(sp.PathPoint(at("10:31:21"), 6.0, 3.0), *pts(("15:40", 7.7))), opened="10:29")
    assert one(near, stop=0.15).reason == "session_end"
    assert one(far, stop=0.15).reason == "stop"
    boundary = lot(held=held, after=(sp.PathPoint(at("10:30:20"), 6.0, 3.0), *pts(("15:40", 7.7))), opened="10:29")
    assert one(boundary, stop=0.15).reason == "session_end", "exactly 20 s apart: the held sample wins"


def test_a_target_bid_after_a_stop_bid_won():
    """At each bid the target is tested first, then the stop (the exit rule's order); the earlier trigger in time wins."""
    lt = lot(held=pts(("10:05", 6.5), ("10:10", 9.5)), after=pts(("15:40", 8.0)))
    assert (one(lt, stop=0.20).reason, one(lt, stop=0.15).reason) == ("target", "stop"), "-18.75% is a 15% stop and no 20% stop"
    l2 = lot(held=pts(("10:05", 9.5), ("10:10", 6.0)), after=pts(("15:40", 8.0)))
    assert one(l2, stop=0.15).reason == "target"


# ------------------------------------------------------------------------------------------------ the day
def _three_lots():
    dropped = lot(held=pts(("10:05", 7.5), ("10:30", 6.80)), after=pts(("10:50", 6.4), ("15:40", 6.0)), net=-130.0)        # 15% stops 10:30; 20% at 10:50
    hand = lot(held=pts(("10:05", 7.9)), after=pts(("10:50", 9.3), ("15:40", 9.0)), net=40.0, reason="operator_manual", closed="10:20")
    flat = lot(held=pts(("10:05", 7.9)), after=pts(("15:40", 7.6)), net=-35.0, reason="long_term_session_end", closed="15:39")
    return [dropped, hand, flat]


def test_the_two_arms_were_compared_on_different_lots():
    """A lot complete on one arm only is out of BOTH sums (an arm cannot be summed over more lots than the other)."""
    complete = lot(held=pts(("10:05", 7.9)), after=pts(("15:40", 7.7)))
    half = lot(held=pts(("10:05", 6.8)), after=pts(("10:40", 7.0)))             # 15% stops at 10:05; 20% never gets a same-day bid
    day = sp.build_day(DAY, [complete, half], target=0.15, flatten_at=FLATTEN)
    assert [p.complete for p in day.pairs] == [True, False]
    assert day.arm_sum(0) == day.arm_sum(1) == pytest.approx(-30.0)
    assert day.counted == (day.pairs[0],)
    assert sp.build_day(DAY, [half], target=0.15, flatten_at=FLATTEN).arm_sum(0) == 0.0


def test_the_arms_were_summed_with_the_recorded_net():
    """The real net (after fees) is its own column and its own figure; the sums are before fees and never include it."""
    day = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN)
    js = sp.to_json(day)
    assert js["day"]["sum_15"] == pytest.approx(-120.0 + 130.0 - 40.0) and js["day"]["sum_20"] == pytest.approx(-160.0 + 130.0 - 40.0), js["day"]
    assert [lot_["real_net_after_fees"] for lot_ in js["lots"]] == [-130.0, 40.0, -35.0]
    assert js["basis"] == "hindsight, before fees"
    assert all(abs(js["day"][k] - (-125.0)) > 1e-9 for k in ("sum_15", "sum_20")), "the recorded nets (-125) were summed in"


def test_a_manual_sell_was_called_the_rules_result():
    """A lot sold by hand is replaced by the rule's exit in both arms, and its row says so."""
    day = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN)
    hand = next(p for p in day.pairs if p.hand_sale)
    assert hand.arms[0].reason == hand.arms[1].reason == "target" and hand.arms[0].price == 9.3
    row = sp._row(hand)
    assert "by hand (the rule's exit replaces it)" in row
    assert "the table does not judge the hand sale" in "\n".join(sp.render_lines(day))


def test_the_stop_was_compared_with_itself():
    """The pair is the two fixed values; the settings value only changes the sentence that says what the settings hold."""
    assert sp.STOP_ARMS == (0.15, 0.20) and sp.STOP_ARMS[0] != sp.STOP_ARMS[1]
    a = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN, stop_now=0.20)
    b = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN, stop_now=0.15)
    assert [p.arms for p in a.pairs] == [p.arms for p in b.pairs] and (a.arm_sum(0), a.arm_sum(1)) == (b.arm_sum(0), b.arm_sum(1))
    assert "settings hold a stop of 20%" in "\n".join(sp.render_lines(a)) and "settings hold a stop of 15%" in "\n".join(sp.render_lines(b))
    assert "not read" in "\n".join(sp.render_lines(sp.build_day(DAY, [], target=0.15, flatten_at=FLATTEN)))


def test_the_real_stop_was_read_from_the_settings_of_today():
    """The stop a lot REALLY ran under is read from its own sale detail, not from the setting at the time of the run."""
    assert sp.real_stop("fresh printed bid $6.20 is -20.0% of the $7.75 paid, at or below the -20% stop") == 0.20
    assert sp.real_stop("... at or below the -15% stop") == 0.15
    assert sp.real_stop("fresh printed bid is +15% ... at or above the 15% target") is None
    assert sp.real_stop(None) is None and sp.real_stop("") is None
    day = sp.build_day(DAY, [lot(held=pts(("10:05", 7.9)), after=pts(("15:40", 7.7)), detail="... at or below the -20% stop")],
                       target=0.15, flatten_at=FLATTEN)
    assert day.pairs[0].real_stop == 0.20 and "the stop it really ran under: -20%" in sp._row(day.pairs[0])


def test_the_replay_flattened_at_1540_on_a_half_day(tmp_path):
    """Fri 27 Nov closes at 13:00: the same-day sale is 12:40, and a bid at 12:40 ends the walk."""
    script = _script()
    half = dt.date(2026, 11, 27)
    flatten, note = script._flatten(session_for(half))
    assert flatten == dt.datetime(2026, 11, 27, 12, 40, tzinfo=ET) and note is None
    assert script._flatten(session_for(DAY))[0] == FLATTEN
    lt = sp.StopPairLot(OCC, 1, at("10:00", half), at("10:30", half), 8.0, 7.6, -40.0, "long_term_session_end", None,
                       (sp.PathPoint(at("10:01", half), 7.9, 3.0),), (sp.PathPoint(at("12:40", half), 7.7, 3.0), sp.PathPoint(at("12:41", half), 9.5, 3.0)))
    arm = sp.arm_result(lt, stop=0.15, target=0.15, flatten_at=flatten)
    assert (arm.reason, arm.price) == ("session_end", 7.7)


def test_the_replay_used_the_utc_date_for_the_flatten():
    """A bid stamped 20:40:00 UTC is 15:40 ET (the sale); one at 20:39:59 UTC is not. The walk compares aware instants, never the UTC date."""
    held = (sp.PathPoint(at("10:05"), 7.9, 3.0),)
    sale = sp.PathPoint(dt.datetime(2026, 11, 23, 20, 40, 0, tzinfo=dt.UTC), 7.7, 3.0)
    early = sp.PathPoint(dt.datetime(2026, 11, 23, 20, 39, 59, tzinfo=dt.UTC), 7.6, 3.0)
    lt = lot(held=held, after=(early, sale, sp.PathPoint(at("15:41"), 9.5, 3.0)))
    arm = one(lt, stop=0.15)
    assert (arm.reason, arm.price) == ("session_end", 7.7)
    naive = sp.PathPoint(dt.datetime(2026, 11, 23, 15, 41), 9.5, 3.0)
    assert not sp._fresh(naive), "a naive time is no point (section 1)"
    late = _script()._day_lots([_trip(closed_utc=dt.datetime(2026, 11, 24, 2, 0, tzinfo=dt.UTC))], DAY)
    assert len(late) == 1, "02:00 UTC on the 24th is 21:00 ET on the 23rd"


def test_a_replay_time_was_printed_in_utc():
    """The book stamps its rows in UTC; the table prints every time in Eastern time, with the zone named (found on the real ledger: a
    replayed stop of 09:42 ET read 14:42)."""
    sale = sp.PathPoint(dt.datetime(2026, 11, 23, 20, 40, 3, tzinfo=dt.UTC), 7.7, 3.0)
    lt = lot(held=pts(("10:05", 7.9)), after=(sale,), detail="at or below the -20% stop")
    day = sp.build_day(DAY, [lt], target=0.15, flatten_at=FLATTEN)
    row = sp._row(day.pairs[0])
    assert "session_end 15:40:03 ET @ 7.70" in row and "20:40" not in row, row
    assert "long_term_stop 10:30:00 ET" in row
    stuck = lot(held=pts(("10:05", 7.9)), after=(dataclasses.replace(sale, at=dt.datetime(2026, 11, 23, 16, 53, 0, tzinfo=dt.UTC)),))
    why = sp.build_day(DAY, [stuck], target=0.15, flatten_at=FLATTEN).pairs[0].left_out_why
    assert "11:53:00 ET" in why, why


# ------------------------------------------------------------------------------------------------ the page of the day
def test_the_table_was_printed_without_hindsight_and_before_fees():
    day = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN, stop_now=0.15)
    text = "\n".join(sp.render_lines(day))
    for need in ("Hindsight on recorded fresh bids", "before fees", "A replay is not a fill model", "insufficient", "a comparison, not a vote",
                 "Not an edge, not a finding"):
        assert need.lower() in text.lower(), need
    for verdict in (" better", " worse", " best", " wins", "winner", "should", "recommend", "skill"):
        assert verdict not in text.lower(), verdict
    assert sp.HEADER in text
    js = sp.to_json(day)
    assert js["basis"] == "hindsight, before fees" and "insufficient" in js["day"]["insufficient"]


def test_the_stop_pair_was_not_one_new_key():
    """``stop_pair`` is the one new JSON key and its table a section of its own; the record's other keys are what they were. (27 Nov 2026: W3's arms
    table took ``## 5b``; F14's is ``## 5d`` and is drawn only when a caller builds it.)"""
    from tbot.research import rule_review as rr
    from tests.test_daily_review_money_fix_round import DAY as RDAY
    from tests.test_daily_review_money_fix_round import WINDOW
    from tests.test_daily_review_money_fix_round import _row as drive_row
    practice = rr.window_practice([drive_row(RDAY, 10, 0, pnl=-20.0, rid=1)], WINDOW)
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    drive = rec.StrategyDay("opening_drive", practice[("opening_drive", RDAY)], (), rr.NoStep("opening_drive", "keep"), None,
                            rec.default_window(practice, "opening_drive", WINDOW), lock, lock.sample)
    base = rec.DayRecord(day=RDAY, generated_at=dt.datetime(2026, 11, 23, 17, 20, tzinfo=ET), finality=rr.Finality(True, ()),
                         quality_text="q", sessions=tuple(WINDOW), strategies=(drive,), ledger=(), verdicts={})
    day = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN)
    without, withit = rec.record_json(base), rec.record_json(dataclasses.replace(base, stop_pair=day))
    assert without["stop_pair"] is None and set(without) == set(withit)
    assert {k: v for k, v in withit.items() if k != "stop_pair"} == {k: v for k, v in without.items() if k != "stop_pair"}
    md = rec.render_markdown(dataclasses.replace(base, stop_pair=day))
    # W3 (27 Nov 2026): the arms table took section 5b; F14's table, when a caller builds it, is drawn as 5d and is the one thing that is not new
    assert "## 5d. The 15% and the 20% stop on the same lots" in md and md.index("## 5d.") < md.index("## Not claimed")
    bare = rec.render_markdown(base)
    assert "## 5d." not in bare and "The arms table was not built for this record (unknown, not zero)." in bare


def test_a_day_file_before_this_build_broke_the_weekly_table():
    """A day file with no ``stop_pair`` key reads "no record"; days with a record sum; only days from 24 Nov on, before the day, count."""
    records = {dt.date(2026, 11, 23): {"stop_pair": {"day": {"sum_15": 1.0, "sum_20": 2.0, "lots": 4}}},
               dt.date(2026, 11, 24): {"day": "2026-11-24"},
               dt.date(2026, 11, 25): {"stop_pair": {"day": {"sum_15": 61.0, "sum_20": 301.0, "lots": 7}}},
               dt.date(2026, 11, 27): None}
    lines = sp.trend_lines(dt.date(2026, 11, 30), records)
    assert lines[0].endswith("no record") and "Tue 24" in lines[0]
    assert "7 lot(s), 15% +$61.00, 20% +$301.00, 15% minus 20% -$240.00" in lines[1]
    assert lines[2].endswith("no record")
    assert lines[3].startswith("total over 1 day(s) with a record (7 lot(s))") and "-$240.00" in lines[3]
    assert sp.trend_lines(dt.date(2026, 11, 24), records) == (), "23 Nov is before the week"
    odd = sp.trend_lines(dt.date(2026, 11, 30), {dt.date(2026, 11, 25): {"stop_pair": {"day": {"sum_15": "x", "sum_20": 2, "lots": 1}}}})
    assert odd == ("Wed 25 Nov: no record",)


def test_a_failure_in_the_stop_pair_took_the_day_record_down(monkeypatch):
    """A lot the replay cannot compute is left out with the cause; the others and the record stand."""
    real = sp.arm_result

    def flaky(lt, **kw):
        if lt.net == -35.0:
            raise RuntimeError("replay blew up")
        return real(lt, **kw)

    monkeypatch.setattr(sp, "arm_result", flaky)
    day = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN)
    assert len(day.pairs) == 3 and len(day.counted) == 2
    failed = next(p for p in day.pairs if not p.complete)
    assert "RuntimeError" in failed.left_out_why


def test_a_failure_in_the_stop_pair_took_the_day_file_down(monkeypatch, tmp_path):
    """End to end: a failure of the whole comparison is a note, and the day file is still written with its section."""
    from tests.eod_review_fixture import fixture_log, make_ledger, seed
    from tests.test_daily_rule_review_script import CLOCK, _fill
    from tests.test_daily_rule_review_script import _book as book_fixture
    from tests.test_daily_rule_review_script import _script as real_script
    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    book_fixture(data)
    script = real_script()

    def boom(*a, **k):
        raise RuntimeError("the comparison blew up")

    monkeypatch.setattr(script.ea, "build_day", boom)             # W3 (27 Nov 2026): the arms table took the place of F14's comparison in the day file
    rc = script.main(["--data-dir", str(data), "--log", str(fixture_log(tmp_path))], now=CLOCK)
    assert rc == 0
    day = json.loads((data / "rules-daily" / "2026-11-20.json").read_text())
    assert day["stop_pair"] is None and "stop_pair" in day and day["arms"] is None
    md = (data / "rules-daily" / "2026-11-20.md").read_text()
    assert "## 5b. The arms against the live rules (arms version not built)" in md and "could not be built (RuntimeError" in md


# ------------------------------------------------------------------------------------------------ the script's reads
def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_f14", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _trip(day=DAY, *, occ=OCC, closed_utc=None, reason="long_term_stop", detail="at or below the -20% stop"):
    opened = dt.datetime(day.year, day.month, day.day, 10, 0, 20, tzinfo=ET)
    closed = closed_utc or dt.datetime(day.year, day.month, day.day, 10, 30, 20, tzinfo=ET)
    return SimpleNamespace(occ_symbol=occ, venue="webull", why_bought={"strategy": "long_term"},
                           why_sold={"reason": reason, "detail": detail}, opened_at=opened, closed_at=closed,
                           closed_on=closed.astimezone(ET).date(), entry_price=8.0, exit_price=6.4, quantity=1, fees=1.3, net=-129.3)


SETTINGS = {"long_term_take_profit_fraction": 0.15, "long_term_stop_fraction": 0.20}


def test_the_book_was_read_twice_for_one_report(tmp_path, monkeypatch):
    """F12 and F14 share ONE filtered book read: neither of them reads the book itself."""
    script = _script()
    monkeypatch.setattr(script, "_read_lot_book", lambda *a, **k: pytest.fail("a second read of the option book"))
    trip = _trip()
    paths = {(OCC, trip.closed_at): er.LotPath(samples=((at("10:02"), 7.9, 3.0),))}
    book = {OCC: [{"snapshot_ts": at("15:40"), "bid": 7.7, "quote_age_s": 3.0, "carried": False, "source": "webull_chain"}]}
    out = script._stop_pair(DAY, [trip], paths, SETTINGS, session_for(DAY), book, None, tmp_path)
    assert out is not None and len(out.counted) == 1 and out.stop_now == 0.20 and out.target == 0.15
    assert out.pairs[0].arms[0].reason == "session_end" and out.pairs[0].real_stop == 0.20


def test_a_lot_with_no_recorded_path_was_replayed(tmp_path):
    """The review of 24 Nov, F14 finding 1, second half: ``_stop_pair`` said nothing when ``lot_paths`` had no entry for a lot (a mismatch
    of the key, a restart) or could not be read at all; the lot was replayed from the book alone. Now it is left out, with the reason."""
    script = _script()
    trip = _trip()
    book = {OCC: [{"snapshot_ts": at("10:45"), "bid": 6.9, "quote_age_s": 3.0, "carried": False, "source": "webull_chain"},
                  {"snapshot_ts": at("15:40"), "bid": 7.0, "quote_age_s": 3.0, "carried": False, "source": "webull_chain"}]}
    none_entry = script._stop_pair(DAY, [trip], {}, SETTINGS, session_for(DAY), book, None, tmp_path)
    assert not none_entry.pairs[0].complete and "no held path was recorded for this lot" in none_entry.pairs[0].left_out_why
    unreadable = script._stop_pair(DAY, [trip], None, SETTINGS, session_for(DAY), book, None, tmp_path)
    assert not unreadable.pairs[0].complete and "the held paths could not be read" in unreadable.pairs[0].left_out_why
    empty = {(OCC, trip.closed_at): er.LotPath(samples=())}
    short = script._stop_pair(DAY, [trip], empty, SETTINGS, session_for(DAY), book, None, tmp_path)
    assert not short.pairs[0].complete and "starts" in short.pairs[0].left_out_why, "a recorded path with no sample is a late start"


def test_a_lot_with_no_readable_book_was_filled_from_the_trace(tmp_path):
    """An unreadable book leaves every lot out with the reason; the 120-minute post-exit trace is NOT a fallback (it has no age column and
    ends two hours after the sale)."""
    script = _script()
    trip = _trip()
    paths = {(OCC, trip.closed_at): er.LotPath(samples=((at("10:02"), 7.9, 3.0),), after=((5.0, 7.0), (60.0, 6.0)))}
    out = script._stop_pair(DAY, [trip], paths, SETTINGS, session_for(DAY), None, "the book is gone", tmp_path)
    assert not out.pairs[0].complete and "could not be read" in out.pairs[0].left_out_why and "the book is gone" in "\n".join(out.notes)
    no_rows = script._stop_pair(DAY, [trip], paths, SETTINGS, session_for(DAY), {}, None, tmp_path)
    assert not no_rows.pairs[0].complete and "ends before the same-day sale" in no_rows.pairs[0].left_out_why


def test_the_take_profit_setting_was_a_constant(tmp_path):
    script = _script()
    assert script._stop_pair(DAY, [_trip()], {}, {}, session_for(DAY), {}, None, tmp_path) is None
    out = script._stop_pair(DAY, [], {}, {"long_term_take_profit_fraction": 0.10}, session_for(DAY), {}, None, tmp_path)
    assert out.target == 0.10 and out.stop_now is None


def test_the_release_flatten_was_not_said_on_the_replay(tmp_path):
    script = _script()
    out = script._stop_pair(dt.date(2026, 12, 31), [], {}, SETTINGS, session_for(dt.date(2026, 12, 31)), {}, None, tmp_path)
    assert out.flatten_note and "30 minutes before the close" in out.flatten_note


# ------------------------------------------------------------------------------------------------ real data
LEDGER_COPY = os.environ.get("TBOT_F14_LEDGER_COPY") or (
    "/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/"
    "bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/research-day-1123/tbot-copy.sqlite3")
HOME_DATA = pathlib.Path.home() / ".trading-bot"


@pytest.mark.skipif(not (os.path.exists(LEDGER_COPY) and (HOME_DATA / "parquet").is_dir()),
                    reason="the read-only ledger copy or the recorded book is not on this machine")
def test_the_pair_disagreed_with_the_direction_review():
    """Data test: on the 19 real same-day lots the per-day differences are -$240, -$275 and +$135 and the totals +$381 (15%) and +$761 (20%),
    the figures of the direction review and of the hand replay. The ledger copy is opened ``mode=ro`` with ``query_only``; the recorded book
    is read through the loader's own filtered read."""
    from tbot.storage.roundtrips import read_round_trips
    script = _script()
    conn = sqlite3.connect(f"file:{LEDGER_COPY}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        trips = read_round_trips(conn)[0]
        paths = er.load_lot_paths(conn, [t for t in trips if getattr(t, "venue", None) == "webull"])
    finally:
        conn.close()
    got = {}
    for day in (dt.date(2026, 11, 19), dt.date(2026, 11, 20), dt.date(2026, 11, 23)):
        lots = script._day_lots(trips, day)
        book, _ = script._read_lot_book(HOME_DATA / "parquet", day, [t.occ_symbol for t in lots])
        out = script._stop_pair(day, trips, paths, SETTINGS, session_for(day), book, None, pathlib.Path("/nonexistent"))
        got[day] = (len(out.counted), len(out.pairs), out.arm_sum(0), out.arm_sum(1), out.difference)
    assert got[dt.date(2026, 11, 19)] == (7, 7, 61.0, 301.0, -240.0), got
    assert got[dt.date(2026, 11, 20)] == (8, 8, 705.0, 980.0, -275.0), got
    assert got[dt.date(2026, 11, 23)] == (4, 4, -385.0, -520.0, 135.0), got
    assert sum(v[2] for v in got.values()) == 381.0 and sum(v[3] for v in got.values()) == 761.0


def test_the_pair_fixture_of_three_lots_disagreed_with_the_direction_review():
    """The always-run shape: three lots in the pattern of 20 Nov (one stops at 15% and keeps falling to 20%, one recovers, one sold by hand)."""
    day = sp.build_day(DAY, _three_lots(), target=0.15, flatten_at=FLATTEN)
    assert (day.arm_sum(0), day.arm_sum(1), day.difference, day.differing) == (-30.0, -70.0, 40.0, 1)


# ------------------------------------------------------------------------------------------------ not loaded by the bot
def test_the_stop_pair_module_was_loaded_by_the_bot():
    code = ("import sys, tbot.app, tbot.web.api\n"
            "print(','.join(m for m in ('tbot.research.stop_pair', 'tbot.research.fair_price_null') if m in sys.modules))\n")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT, check=True)
    assert out.stdout.strip() == "", out.stdout


def test_the_stop_pair_imported_what_a_review_may_not():
    tree = ast.parse((ROOT / "src" / "tbot" / "research" / "stop_pair.py").read_text())
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    for name in names:
        for banned in ("tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.app", "tbot.web", "tbot.storage.config_sync",
                       "random", "numpy",
                       "tbot.research.eod_review", "tbot.learning.shadow"):
            assert not (name == banned or name.startswith(banned + ".")), name
