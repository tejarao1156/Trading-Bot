"""The what-if re-grade: each graded what-if row replayed through its own strategy's exit on the recorded book (wl1).

Brief: `docs/audit/research/what-if-grading-real-exit-2026-11-24.md` (local only), step 1. The one-hour grade of
`tbot.learning.shadow.resolve_due` (wl0) takes the bid of the snapshot nearest `entry + 1 h`: no stop, no target, no
fee, no stale-quote rule. Each test below is named after a mistake that grade made, or that a first build of this one
could make, and each walks a SYNTHETIC bid path (no book on disk) through the real exit functions.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.config import DEFAULTS
from tbot.market_calendar import ET
from tbot.research import what_if_ladder as wl
from tbot.research.intraday_exit_replay import ExitLadder, long_term_decide_fn, round_trip_fees
from tbot.risk.exits import ExitRules
from tbot.storage import shadow as shadow_db

LT = shadow_db.LONG_TERM_PREDICTION_TABLE
SH = shadow_db.SHADOW_PREDICTION_TABLE
T0 = dt.datetime(2026, 11, 20, 10, 0, 0, tzinfo=ET)          # a Friday of the same-day regime; stop 0.20, no floor
T24 = dt.datetime(2026, 11, 24, 10, 0, 0, tzinfo=ET)         # after the 15% stop (06:03:58) and the floor (07:03:24)
BOOT_25_NOV = dt.datetime.fromisoformat("2026-11-26T00:00:02.671447+00:00")   # the bot's own `process start` row (capability_event 1847): 19:00:02.671447 ET
T27 = dt.datetime(2026, 11, 27, 10, 0, 0, tzinfo=ET)         # the first session after that boot (Thu 26 Nov is closed): floor level 0.05
MON30 = dt.datetime(2026, 11, 30, 10, 0, 0, tzinfo=ET)        # the first session after the restart that loads the two Monday rules (RL, 27 Nov 2026): the table's last row
OCC = "TSLA261218C00400000"


def row(*, at: dt.datetime = T0, table: str = LT, signal: str | None = None, entry: float = 10.00, qty: int = 1,
        pid: int = 1, occ: str = OCC, expiry: dt.date = dt.date(2026, 12, 18), resolution: str | None = "LOSS",
        exit_price: float | None = 9.80, theta: float | None = -0.30, risk_allowed: bool = True,
        hold_hours: float = 1.0) -> shadow_db.PredictionRow:
    """One prediction row as the ledger holds it. `entry` is the ask the row was struck at."""
    sig = signal or ("long_term" if table == LT else "opening_drive_confidence_refused")
    due = at + dt.timedelta(hours=hold_hours)
    graded = resolution in ("WIN", "LOSS")
    return shadow_db.PredictionRow(
        id=pid, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, right="C", strike=400.0, expiry=expiry, dte=(expiry - at.astimezone(ET).date()).days,
        entry_price=entry, bid=entry - 0.30, ask=entry, mid=entry - 0.15, delta=0.4, gamma=0.01, theta=theta,
        vega=0.3, iv=0.5, spot=400.0, spot_source="webull_chain", signal=sig, confidence=0.5,
        hold_hours=hold_hours, risk_allowed=risk_allowed, refusing_rule=None if risk_allowed else "R6",
        quantity=qty, resolve_after=due, resolved=resolution is not None, resolution=resolution,
        exit_at=due if graded else None, exit_price=exit_price if graded else None,
        exit_source="book" if graded else None,
        pnl_dollars=(exit_price - entry) * 100.0 * qty if graded and exit_price is not None else None,
        pnl_pct=None, table=table)


def path(start: dt.datetime, bids: list[float | None], *, step_s: float = 60.0, age: float | None = 2.0,
         spread: float = 0.30, ages: dict[int, float | None] | None = None,
         first_s: float | None = None, entry: bool = True, entry_age: float | None = 2.0) -> list[wl.Observation]:
    """One observation per `step_s` after `start`, k = 1 first. `ages` overrides the quote age of observation k.

    Observation 0 is the ENTRY's own snapshot, at `start` itself: the quote the row was struck on, which the walk skips and
    the grade reads for its `entry_quote_age_s` (25 Nov 2026, the review's S2). `entry=False` leaves it out; `entry_age`
    is its recorded quote age (`None`: a snapshot with no age)."""
    out = []
    if entry and bids:
        first = next((b for b in bids if b is not None), 10.0)
        out.append(wl.Observation(at=start.astimezone(dt.UTC), bid=first, ask=round(first + spread, 2),
                                  mid=round(first + spread / 2.0, 3), quote_age_s=entry_age, theta=None, carried=False))
    for k, bid in enumerate(bids, start=1):
        when = start + dt.timedelta(seconds=(first_s if (k == 1 and first_s is not None) else step_s * k))
        use_age = (ages or {}).get(k, age)
        out.append(wl.Observation(at=when.astimezone(dt.UTC), bid=bid,
                                  ask=None if bid is None else round(bid + spread, 2),
                                  mid=None if bid is None else round(bid + spread / 2.0, 3),
                                  quote_age_s=use_age, theta=None, carried=False))
    return out


def fees_for(day: dt.date, qty: int, exit_price: float) -> float:
    buy, sell = round_trip_fees(day, qty, exit_price)
    return buy + sell


# ----------------------------------------------------------------------------------------- the one-hour mistake
def test_a_what_if_that_hit_its_stop_at_minute_7_was_graded_at_minute_60():
    """The spec of #65. The bid crosses the -20% stop (8.00) at minute 7 and recovers by minute 60: the one-hour grade
    scored that row -$20; the lot would have been stopped out for about -$210."""
    bids = [9.95, 9.90, 9.70, 9.40, 9.10, 8.60, 7.95, 7.90, 8.60, 8.90, 9.30] + [9.80] * 50
    grade = wl.grade_row(row(exit_price=9.80), path(T0, bids), schedule=[])
    assert grade.exit_reason == "long_term_stop"
    assert grade.decided_at == (T0 + dt.timedelta(minutes=7)).astimezone(dt.UTC)
    assert grade.exit_at == (T0 + dt.timedelta(minutes=8)).astimezone(dt.UTC)
    assert grade.hold_min == pytest.approx(8.0)
    assert grade.net is not None and grade.net < -200.0, grade.net
    assert row(exit_price=9.80).pnl_dollars == pytest.approx(-20.0)           # what the one-hour grade said


def test_a_ladder_grade_filled_on_the_deciding_observation():
    """Decide on observation k, sell at the bid of observation k+1 (the ladder's own rule): the target is read at minute
    3 (11.55), the sale is the minute-4 bid (11.20). Filling on the deciding bar is how a backtest invents an edge."""
    bids = [10.50, 11.00, 11.55, 11.20, 11.90, 12.10]
    grade = wl.grade_row(row(), path(T0, bids), schedule=[])
    assert grade.exit_reason == "long_term_target"
    assert grade.exit_price == pytest.approx(11.20), "the sale took the deciding observation's bid"
    assert grade.decided_at == (T0 + dt.timedelta(minutes=3)).astimezone(dt.UTC)
    assert grade.exit_at == (T0 + dt.timedelta(minutes=4)).astimezone(dt.UTC)
    assert grade.gross == pytest.approx((11.20 - 10.00) * 100.0)


# ------------------------------------------------------------------------------- the flatten window (pitfall 1)
def test_a_long_term_lot_bought_at_15_21_never_sold_in_the_flatten_window():
    """`long_term_decide_fn` (intraday_exit_replay) passes no `close_before_end_min`, so a same-day lot walked through it
    is never sold in the flatten window (row 3302 of 24 Nov: bought 15:21, the real sale was `long_term_session_end` at
    15:40). The grader calls `decide` itself with the window: the first observation inside 20 minutes of the 16:00
    close decides, and the next one fills."""
    start = dt.datetime(2026, 11, 20, 15, 21, 48, tzinfo=ET)
    bids = [10.00] * 22                                   # 15:22:48 ... 15:43:48, all inside the band
    grade = wl.grade_row(row(at=start), path(start, bids), schedule=[])
    assert grade.exit_reason == "long_term_session_end", grade
    assert grade.decided_at == dt.datetime(2026, 11, 20, 15, 40, 48, tzinfo=ET).astimezone(dt.UTC)
    assert grade.exit_at == dt.datetime(2026, 11, 20, 15, 41, 48, tzinfo=ET).astimezone(dt.UTC)


def test_the_helper_that_omits_the_flatten_window_still_omits_it():
    """A tripwire, not a rule: the day `long_term_decide_fn` learns the window, this fails and the grader may use it."""
    start = dt.datetime(2026, 11, 20, 15, 21, 48, tzinfo=ET)
    cfg = dict(wl.dials_at(wl.LONG_TERM_LADDER, start).values)
    ladder = ExitLadder(entry_price=10.00, opened_at=start, expiry=dt.date(2026, 12, 18), occ_symbol=OCC,
                        decide_fn=long_term_decide_fn(config=cfg))
    for obs in path(start, [10.00] * 22):
        q = type("Q", (), {"bid": obs.bid, "ask": obs.ask, "mid": obs.mid})()
        ladder.observe(obs.at, q, quote_age_s=obs.quote_age_s, printed_bid=obs.bid)
    assert not ladder.closed, "the helper sold inside the flatten window: use it in the grader and delete this test"


def test_a_pre_release_flatten_window_was_read_as_the_normal_twenty_minutes():
    """`event_aware_rules` lengthens the window to 30 minutes on the day before a release: a lot bought the day before a
    deliveries release is sold from 15:30, not 15:40. One calendar feeds the window and the next event date."""
    from tbot.data.events import ScheduledEvent
    release = dt.datetime(2026, 11, 24, 9, 1, tzinfo=ET)
    sched = [ScheduledEvent(name="Q4 2026 deliveries", when=release, kind="deliveries", confirmed=True, source="test")]
    start = dt.datetime(2026, 11, 23, 14, 0, 0, tzinfo=ET)
    grade = wl.grade_row(row(at=start), path(start, [10.00] * 100), schedule=sched)
    assert grade.exit_reason == "long_term_session_end", grade
    assert grade.decided_at == dt.datetime(2026, 11, 23, 15, 30, 0, tzinfo=ET).astimezone(dt.UTC)


# ------------------------------------------------------------------------------------ the stale-quote rule (pitfall 2)
def test_a_long_term_grade_sold_into_a_quote_older_than_30_seconds():
    """Observations 5 to 9 print a bid under the stop but their quote is 45 s old: the live exit refuses it
    (`fresh_printed_bid`). The decision comes at the first FRESH observation (minute 10)."""
    bids = [9.9, 9.8, 9.7, 9.6, 7.6, 7.55, 7.5, 7.5, 7.5, 7.6, 7.6, 7.6]
    ages = {k: 45.0 for k in range(5, 10)}
    grade = wl.grade_row(row(), path(T0, bids, ages=ages), schedule=[])
    assert grade.exit_reason == "long_term_stop"
    assert grade.decided_at == (T0 + dt.timedelta(minutes=10)).astimezone(dt.UTC)


def test_a_grade_with_no_quote_age_sold_as_if_the_quote_was_fresh():
    """An unknown age is not fresh: with no age on any observation the lot is held through its stop, and the grade says so
    (unknown, no net), never a sale at an unaged price."""
    grade = wl.grade_row(row(), path(T0, [9.5, 8.5, 7.0, 6.0, 6.0], age=None), schedule=[])
    assert grade.exit_reason is None and grade.net is None
    assert grade.basis == wl.BASIS_UNKNOWN and grade.unknown_why


def test_a_stale_fill_quote_was_called_measured():
    """The sale is the NEXT observation's bid. If that quote is older than the exits' 30 s bound the live bot would not
    have sold on it: the number stays (the brief's fill rule) but the grade is `modelled`, not `measured`."""
    bids = [9.9, 9.8, 7.6, 7.5, 7.5]
    grade = wl.grade_row(row(), path(T0, bids, ages={4: 90.0}), schedule=[])
    assert grade.exit_reason == "long_term_stop" and grade.exit_price == pytest.approx(7.5)
    assert grade.basis == wl.BASIS_MODELLED


# -------------------------------------------------------------------------------------------------- the fee, the entry
def test_a_ladder_grade_left_out_the_fee():
    bids = [10.50, 11.00, 11.55, 11.20, 11.9]
    grade = wl.grade_row(row(qty=2), path(T0, bids), schedule=[])
    expected = fees_for(dt.date(2026, 11, 20), 2, 11.20)
    assert grade.fees == pytest.approx(expected) and grade.fees > 0.0
    assert grade.gross == pytest.approx((11.20 - 10.00) * 100.0 * 2)
    assert grade.net == pytest.approx(grade.gross - grade.fees)


def test_a_ladder_grade_entered_at_the_mid():
    """#66: the spread is in the grade because the row's entry is the ASK (10.00), not its mid (9.85)."""
    r = row()
    assert r.mid == pytest.approx(9.85) and r.entry_price == pytest.approx(10.00)
    grade = wl.grade_row(r, path(T0, [10.5, 11.0, 11.6, 11.6, 11.9]), schedule=[])
    assert grade.gross == pytest.approx((11.60 - 10.00) * 100.0)
    assert grade.entry_price == pytest.approx(10.00)


# --------------------------------------------------------------------------------------------- basis: never zero
def _obs(at: dt.datetime, bid: float, age: float | None = 2.0) -> wl.Observation:
    return wl.Observation(at=at.astimezone(dt.UTC), bid=bid, ask=round(bid + 0.30, 2), mid=round(bid + 0.15, 3),
                          quote_age_s=age, theta=None, carried=False)


def test_a_row_with_no_snapshot_near_a_decision_was_graded_as_measured():
    """#65. A clean walk is `measured`. A hole over 300 s before the exit, or a sale more than 120 s after its decision,
    is `modelled`. A row with no walk at all is `unknown`, with no net: never zero."""
    m = dt.timedelta(minutes=1)
    clean = wl.grade_row(row(), path(T0, [9.9, 9.8, 7.6, 7.5, 7.5]), schedule=[])
    assert clean.basis == wl.BASIS_MEASURED and clean.max_gap_s == pytest.approx(60.0)
    # a hole: observations at minutes 1, 2, then nothing until minute 9 (420 s), when the bid is under the stop
    hole = wl.grade_row(row(), [_obs(T0 + m, 9.9), _obs(T0 + 2 * m, 9.8), _obs(T0 + 9 * m, 7.6), _obs(T0 + 10 * m, 7.5)],
                        schedule=[])
    assert hole.exit_reason == "long_term_stop" and hole.basis == wl.BASIS_MODELLED
    assert hole.max_gap_s == pytest.approx(420.0)
    # a sale 150 s after its decision (no hole over 300 s): the lag alone is enough
    slow = wl.grade_row(row(), [_obs(T0 + m, 9.9), _obs(T0 + 2 * m, 9.8), _obs(T0 + 3 * m, 7.6),
                                _obs(T0 + 3 * m + dt.timedelta(seconds=150), 7.5)], schedule=[])
    assert slow.exit_reason == "long_term_stop" and slow.fill_lag_s == pytest.approx(150.0)
    assert slow.max_gap_s == pytest.approx(150.0) and slow.basis == wl.BASIS_MODELLED
    none = wl.grade_row(row(), [], schedule=[])
    assert none.basis == wl.BASIS_UNKNOWN and none.net is None and none.gross is None and none.unknown_why
    assert none.exit_at is None and none.exit_price is None


def test_the_worst_lot_of_the_day_was_left_out_because_its_one_hour_mark_had_no_snapshot():
    """Row 2825 of 23 Nov: real -$215.13 on a stop after 14 minutes, one-hour grade UNKNOWN (no snapshot at the mark), so
    it was in no count. The ladder closes it."""
    r = row(at=dt.datetime(2026, 11, 23, 9, 37, 55, tzinfo=ET), entry=10.00, resolution="UNKNOWN", exit_price=None)
    assert r.pnl_dollars is None and r.resolution == "UNKNOWN"
    bids = [9.8, 9.6, 9.4, 9.2, 9.0, 8.8, 8.6, 8.5, 8.4, 8.3, 8.2, 8.1, 7.9, 7.80, 7.80, 7.7]
    grade = wl.grade_row(r, path(r.cycle_at, bids), schedule=[])
    assert grade.exit_reason == "long_term_stop" and grade.net is not None and -230.0 < grade.net < -200.0
    assert wl.flat_net(r) is None


# ---------------------------------------------------------------------------------- dials by date (pitfall 5)
def test_a_regrade_used_todays_stop_for_last_weeks_row():
    """Stop 0.20 to 23 Nov, 0.15 from the 06:03:58 ET boot of 24 Nov (LONG-TERM-STOP-15). The same path (down 16%) is a
    hold on the 20th and a stop on the 24th."""
    bids = [9.9, 9.5, 9.0, 8.7, 8.4, 8.4, 8.4, 8.5]
    old = wl.grade_row(row(at=T0), path(T0, bids), schedule=[])
    new = wl.grade_row(row(at=T24), path(T24, bids), schedule=[])
    assert old.exit_reason is None, "the 20 Nov row was stopped at a 15% stop that was not in force"
    assert new.exit_reason == "long_term_stop"
    assert old.dials_hash and new.dials_hash and old.dials_hash != new.dials_hash


def test_the_dials_changed_at_the_boot_that_loaded_them():
    before = wl.dials_at(wl.LONG_TERM_LADDER, dt.datetime(2026, 11, 24, 6, 3, 57, tzinfo=ET))
    at = wl.dials_at(wl.LONG_TERM_LADDER, dt.datetime(2026, 11, 24, 6, 3, 58, tzinfo=ET))
    assert before.values["long_term_stop_fraction"] == 0.20 and at.values["long_term_stop_fraction"] == 0.15
    assert before.values["long_term_profit_floor_enabled"] is False and at.values["long_term_profit_floor_enabled"] is False
    floor = wl.dials_at(wl.LONG_TERM_LADDER, dt.datetime(2026, 11, 24, 7, 3, 24, tzinfo=ET))
    assert floor.values["long_term_profit_floor_enabled"] is True
    assert wl.dials_at(wl.LONG_TERM_LADDER, dt.datetime(2026, 11, 18, 10, 0, tzinfo=ET)) is None


def test_the_profit_floor_sold_the_lot_back_at_its_price_paid():
    """From 07:03:24 ET on 24 Nov a lot that reached +10% on a fresh printed bid is sold at the first later fresh bid at or
    under its price paid; before it, the same path is held."""
    bids = [10.4, 11.05, 10.6, 10.2, 9.95, 9.9, 9.9, 9.9]
    floor = wl.grade_row(row(at=T24), path(T24, bids), schedule=[])
    assert floor.exit_reason == "long_term_profit_floor", floor
    assert floor.decided_at == (T24 + dt.timedelta(minutes=5)).astimezone(dt.UTC)
    held = wl.grade_row(row(at=T0), path(T0, bids), schedule=[])
    assert held.exit_reason is None


def test_the_grader_dials_table_disagreed_with_the_live_config():
    """The table pins every key it grades with (never the shipped default of the day); its LAST row must equal the live
    configuration: `DEFAULTS`, except the settings rows the operator wrote over a default (named, with a reason, and a
    row that has become the default must leave the exception list)."""
    for ladder, rows in wl.GRADER_DIALS_BY_DATE.items():
        last = rows[-1]
        for key, value in last.values.items():
            if key in wl.SETTINGS_ROWS_OVER_DEFAULTS:
                assert value == wl.SETTINGS_ROWS_OVER_DEFAULTS[key], (ladder, key)
                assert DEFAULTS[key] != value, f"{key}: the default caught up with the settings row; drop it from the exceptions"
            elif key in DEFAULTS:
                assert DEFAULTS[key] == value, (ladder, key, DEFAULTS[key], value)
    rules = ExitRules()
    shared = wl.GRADER_DIALS_BY_DATE[wl.SHARED_LADDER][-1].values
    for key in ("close_before_end_min", "pre_release_extra_flatten_min", "target_fraction", "theta_budget",
                "trail_max_quote_age_s"):
        assert shared[key] == getattr(rules, key), key
    for key in wl.SETTINGS_ROWS_OVER_DEFAULTS:
        assert any(key in r.values for rows in wl.GRADER_DIALS_BY_DATE.values() for r in rows), key


def test_the_dials_table_hid_a_drift_from_the_live_settings_cache():
    """The script lays the data folder's settings cache over the defaults and asks the table: any key that differs is named."""
    # 27 Nov 2026 (RL): the live settings are the defaults, which carry the two Monday rules ON, so the table equals them from its Monday row on (it
    # equalled them from the 10% row of Fri 27 Nov 06:32:42 ET, the boot's own process start (LONG-TERM-STOP-10), before the Monday row existed).
    when = MON30
    live = {**DEFAULTS, **wl.SETTINGS_ROWS_OVER_DEFAULTS}
    assert wl.dials_drift(wl.LONG_TERM_LADDER, live, when) == []
    drifted = {**live, "long_term_stop_fraction": 0.25}
    lines = wl.dials_drift(wl.LONG_TERM_LADDER, drifted, when)
    assert len(lines) == 1 and "long_term_stop_fraction" in lines[0] and "0.25" in lines[0]
    assert "the grader's table says 0.1," in lines[0], "the table on Monday says the 10% stop"


# ------------------------------------------- the floor level row of 25 Nov 2026 19:00:02 ET (E2, the dated dials row)
FLOOR_PATH = [10.4, 11.05, 10.8, 10.55, 10.45, 10.4, 10.4, 10.4]     # arms at +10% (11.05); +5% is 10.50: 10.45 is at or under it


def test_a_row_after_the_25_nov_boot_was_graded_at_floor_level_zero():
    """From the boot of Wed 25 Nov 2026 19:00:02 ET the bot's profit floor sells an armed lot at +5% of the price paid
    (`long_term_profit_floor_level` 0.05, E2). The grader judged a row after that boot at level 0.0, so the same path that the
    bot sold at 10.45 was graded as held (no exit): an armed lot that came back to +4.5% was a hold in the replay."""
    after = wl.grade_row(row(at=T27), path(T27, FLOOR_PATH), schedule=[])
    assert after.exit_reason == "long_term_profit_floor", after
    assert after.decided_at == (T27 + dt.timedelta(minutes=5)).astimezone(dt.UTC), "the 10.45 bid decides, at minute 5"
    assert after.exit_price == pytest.approx(10.40), "the next observation's bid fills it"
    before = wl.grade_row(row(at=T24), path(T24, FLOOR_PATH), schedule=[])
    assert before.exit_reason is None, "a row from the 24 Nov floor (level 0.0) holds the same path: 10.45 is above the price paid"
    assert before.dials_hash != after.dials_hash


def test_the_dials_changed_at_the_boot_that_loaded_the_floor_row():
    """The row is dated from the bot's own `process start` record (19:00:02.671447 ET on 25 Nov), not from a rounded clock:
    one microsecond before it the level is 0.0, at it 0.05."""
    one_us = dt.timedelta(microseconds=1)
    before = wl.dials_at(wl.LONG_TERM_LADDER, BOOT_25_NOV - one_us)
    at = wl.dials_at(wl.LONG_TERM_LADDER, BOOT_25_NOV)
    assert before.values["long_term_profit_floor_level"] == 0.0
    assert at.values["long_term_profit_floor_level"] == 0.05
    assert at.effective_from == BOOT_25_NOV and at.effective_from.utcoffset() is not None
    assert at.effective_from.astimezone(ET).strftime("%d %b %H:%M:%S.%f") == "25 Nov 19:00:02.671447"
    assert before.effective_from == dt.datetime(2026, 11, 24, 7, 3, 24, tzinfo=ET)
    assert before.hash != at.hash


def test_the_floor_row_changed_one_key_and_moved_no_earlier_row():
    """The new row copies every key of the one before it and changes only the level: the stop stays 0.15, the floor stays on, the
    arm stays 0.10. A row before the boot keeps its dials and its hash, so no grade written before it changes. (Since 26 Nov 2026
    it is the fourth row of six: the 10% row of LONG-TERM-STOP-10 and the Monday row of the two Monday rules came after it and moved no earlier row.)"""
    rows = wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER]
    previous, last = rows[-4], rows[-3]
    assert last.effective_from == BOOT_25_NOV and previous.effective_from < last.effective_from
    assert dict(last.values) == {**previous.values, "long_term_profit_floor_level": 0.05}
    assert last.values["long_term_stop_fraction"] == 0.15 and last.values["long_term_profit_floor_enabled"] is True
    assert last.values["long_term_profit_floor_arm"] == 0.10
    morning = wl.dials_at(wl.LONG_TERM_LADDER, dt.datetime(2026, 11, 25, 10, 0, tzinfo=ET))
    assert morning.values["long_term_profit_floor_level"] == 0.0
    assert morning.hash == wl._hash_of(wl.LONG_TERM_LADDER, previous.values), "the 25 Nov session grades as before"
    assert "19:00:02" in last.source and "long_term_profit_floor_level" in last.source and "E2" in last.source
    assert len(rows) == 6 and wl.GRADER_VERSION == "wl2", "a dated row changes grades of rows after its date only: the label stays"


def test_the_dials_table_disagreed_with_the_live_settings_once_the_floor_row_existed():
    """The live settings after tonight's boot: the defaults under the operator's two rows (`tbot.config.OPERATOR_SET_ROWS`: the
    stop (0.10 since 26 Nov 2026, LONG-TERM-STOP-10; it was 0.15) and the floor level 0.05). The table's last row must be the same as
    them; the command prints STALE otherwise."""
    from tbot.config import OPERATOR_SET_ROWS

    live = {**DEFAULTS, **{key: value for key, (value, _why) in OPERATOR_SET_ROWS.items()}}
    assert live["long_term_stop_fraction"] == 0.10 and live["long_term_profit_floor_level"] == 0.05
    assert wl.dials_drift(wl.LONG_TERM_LADDER, live, MON30) == [], "STALE: the table does not say what the bot runs"   # T27 until 27 Nov 2026 (RL): the Monday rules came after
    lines = wl.dials_drift(wl.LONG_TERM_LADDER, live, dt.datetime(2026, 11, 25, 10, 0, tzinfo=ET))
    level = [ln for ln in lines if "long_term_profit_floor_level" in ln]
    assert len(level) == 1 and "0.0," in level[0] and "0.05" in level[0], (
        "before the boot the table says level 0.0 and a drift check names it")


def test_the_grader_list_of_settings_rows_disagreed_with_the_operator_list():
    """`SETTINGS_ROWS_OVER_DEFAULTS` (the grader's own list) and `tbot.config.OPERATOR_SET_ROWS` hold the same rows at the same
    values for every key the grader pins: a row set on the operator list and missing here made the last-row test read the shipped
    default (0.0) and say the table was right while the bot ran 0.05."""
    from tbot.config import OPERATOR_SET_ROWS

    pinned = {key for rows in wl.GRADER_DIALS_BY_DATE.values() for r in rows for key in r.values}
    for key, (value, _why) in OPERATOR_SET_ROWS.items():
        if key in pinned:
            assert wl.SETTINGS_ROWS_OVER_DEFAULTS.get(key) == value, f"{key}: on the operator list at {value!r}, not in the grader's list"
    for key, value in wl.SETTINGS_ROWS_OVER_DEFAULTS.items():
        assert key in OPERATOR_SET_ROWS and OPERATOR_SET_ROWS[key][0] == value, f"{key}: in the grader's list, not on the operator list"


def test_the_last_rows_level_differed_from_what_the_settings_rows_over_defaults_says():
    """The last row's level, the exception list and the shipped default are three numbers: 0.05, 0.05 and 0.0."""
    last = wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER][-1]
    assert last.values["long_term_profit_floor_level"] == wl.SETTINGS_ROWS_OVER_DEFAULTS["long_term_profit_floor_level"] == 0.05
    assert DEFAULTS["long_term_profit_floor_level"] == 0.0
    assert set(wl.SETTINGS_ROWS_OVER_DEFAULTS) == {"long_term_stop_fraction", "long_term_profit_floor_level"}


# ------------------------------------------- the 10% stop row of Fri 27 Nov 2026 06:32:42 ET (LONG-TERM-STOP-10, the dated dials row)
STOP10_FROM = dt.datetime(2026, 11, 27, 6, 32, 42, 221491, tzinfo=ET)
"""The boot's own process start (`capability_event` row 1854, 2026-11-27T11:32:42.221491+00:00). It replaced the provisional 09:30:00 ET
row of 26 Nov 2026 on 27 Nov 2026 (the build of RL, LONG-TERM-STOP-10 amendment): the boot that loads the row, not the open that follows it."""
STOP10_PATH = [9.9, 9.5, 9.2, 8.9, 8.8, 8.8, 8.8, 8.8]            # down 12%: a hold at a 15% stop, a stop at 10% (8.9 is -11%)


def test_the_grader_graded_a_friday_row_at_the_15_percent_stop():
    """The operator answered "10%" on Thu 26 Nov 2026 at 20:40:38 ET and the bot runs the 10% stop from its restart. The table
    held 0.15 in its last row, so a row of Fri 27 Nov was graded as a hold on a path the bot stopped (and the two list tests
    went red on the list change alone). The row after the boot of 06:32:42 ET on 27 Nov grades at 0.10; a row of 24 or 25 Nov still at 0.15."""
    friday = wl.grade_row(row(at=T27), path(T27, STOP10_PATH), schedule=[])
    assert friday.exit_reason == "long_term_stop", friday
    assert friday.decided_at == (T27 + dt.timedelta(minutes=4)).astimezone(dt.UTC), "the -11% bid (the fourth bid of the path) decides, at minute 4"
    for earlier in (T24, dt.datetime(2026, 11, 25, 10, 0, 0, tzinfo=ET)):
        held = wl.grade_row(row(at=earlier), path(earlier, STOP10_PATH), schedule=[])
        assert held.exit_reason is None, f"a row of {earlier:%d %b} was graded at the 10% stop that was not in force"
        assert held.dials_hash != friday.dials_hash


def test_the_stop_10_row_changed_one_key_and_moved_no_earlier_row():
    """The 27 Nov row (CLAUDE.md LONG-TERM-STOP-10: the boot's own process start, which replaced the provisional 09:30:00 ET row) copies
    every key of the 25 Nov row and changes only the stop. One microsecond before it the stop is 0.15. The rows before keep their
    values and their hash, so no grade written before it changes; the label stays `wl2`."""
    rows = wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER]
    index = next(i for i, r in enumerate(rows) if r.effective_from == STOP10_FROM)          # later rows (a later change) may follow it
    previous, last = rows[index - 1], rows[index]
    assert last.effective_from == STOP10_FROM and last.effective_from.utcoffset() is not None
    assert previous.effective_from == BOOT_25_NOV
    assert dict(last.values) == {**previous.values, "long_term_stop_fraction": 0.10}
    assert last.values["long_term_profit_floor_level"] == 0.05 and last.values["long_term_profit_floor_enabled"] is True
    one_us = dt.timedelta(microseconds=1)
    before = wl.dials_at(wl.LONG_TERM_LADDER, STOP10_FROM - one_us)
    at = wl.dials_at(wl.LONG_TERM_LADDER, STOP10_FROM)
    assert before.values["long_term_stop_fraction"] == 0.15 and at.values["long_term_stop_fraction"] == 0.10
    assert before.hash == wl._hash_of(wl.LONG_TERM_LADDER, previous.values), "the 25 Nov row grades as before"
    assert "PROVISIONAL" not in last.source and "LONG-TERM-STOP-10" in last.source and "process start" in last.source, (
        "the row is the boot's own process-start stamp now, not the provisional guess (W3 and RL, 27 Nov 2026)")
    # 27 Nov 2026 (RL fix round 1, B1): the row's text names the record without the name of the display table, because
    # `tests/test_the_capability_ladder_left_no_trace.py` scans every string under `src` for it.
    assert "event 1854" in last.source and "capability_event" not in last.source and "2026-11-27T11:32:42.221491+00:00" in last.source
    assert wl.GRADER_VERSION == "wl2", "a dated row changes grades of rows after its date only: the label stays"


def test_the_stop_10_row_was_dated_by_the_open_and_not_by_the_boot_that_loaded_it():
    """The row said 09:30:00 ET (the open) until 27 Nov 2026, a guess made before the restart. The bot's own `process start` row of the
    boot that loaded the 10% stop is 06:32:42.221491 ET (`capability_event` row 1854, 11:32:42.221491 UTC): a row dated between the
    boot and the open ran at 10%, and the table said 15%."""
    when = dt.datetime(2026, 11, 27, 8, 0, 0, tzinfo=ET)
    assert wl.dials_at(wl.LONG_TERM_LADDER, when).values["long_term_stop_fraction"] == 0.10
    last = next(r for r in wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER] if r.effective_from == STOP10_FROM)
    assert last.effective_from.astimezone(dt.UTC).isoformat() == "2026-11-27T11:32:42.221491+00:00"
    assert last.effective_from.astimezone(ET).strftime("%H:%M:%S.%f") == "06:32:42.221491"
    assert not any(r.effective_from == dt.datetime(2026, 11, 27, 9, 30, 0, tzinfo=ET)
                   for r in wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER]), "the provisional 09:30:00 row is still in the table"


def test_the_stop_10_row_was_not_on_the_graders_own_list_of_settings_rows():
    """`SETTINGS_ROWS_OVER_DEFAULTS` holds the 10% stop beside the floor level, and each differs from `DEFAULTS` (0.20 and 0.0)."""
    assert wl.SETTINGS_ROWS_OVER_DEFAULTS == {"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05}
    assert DEFAULTS["long_term_stop_fraction"] == 0.20


# ----------------------------------------------------------------------------------- regime and unknowns (pitfall 8)
def test_a_long_term_row_from_the_overnight_regime_was_graded_by_the_same_day_ladder():
    """Rows before the 19 Nov 2026 06:18:23 ET boot are another strategy (an overnight hold): none is graded by this ladder."""
    r = row(at=dt.datetime(2026, 11, 18, 10, 0, tzinfo=ET))
    grade = wl.grade_row(r, path(r.cycle_at, [9.9, 8.0, 7.5, 7.4]), schedule=[])
    assert grade.basis == wl.BASIS_UNKNOWN and grade.net is None
    assert "19 Nov" in grade.unknown_why and "overnight" in grade.unknown_why


def test_a_row_the_dials_table_did_not_reach_was_graded_by_todays_dials():
    r = row(table=SH, at=dt.datetime(2026, 10, 12, 10, 0, tzinfo=ET), pid=2)
    grade = wl.grade_row(r, path(r.cycle_at, [9.9, 9.8]), schedule=[])
    assert grade.basis == wl.BASIS_UNKNOWN and "dials" in grade.unknown_why


def test_a_row_with_no_entry_price_was_graded_from_a_zero():
    r = dataclasses.replace(row(), entry_price=None)
    grade = wl.grade_row(r, path(T0, [9.9, 8.0, 7.0]), schedule=[])
    assert grade.basis == wl.BASIS_UNKNOWN and grade.net is None and "entry" in grade.unknown_why


# ------------------------------------------------------------------------------------------- the shared ladder
def test_the_shared_ladder_took_the_quick_profit_at_the_dollar_tier():
    """A what-if row of a shadow strategy: `should_exit` through the ladder with the dials of the day: quick profit
    max($12, 4% of the price paid) on a fresh printed bid, one tick on the next observation."""
    r = row(table=SH, entry=1.00, pid=7)
    bids = [1.02, 1.05, 1.13, 1.10, 1.00]
    grade = wl.grade_row(r, path(T0, bids, spread=0.04), schedule=[])
    assert grade.ladder == wl.SHARED_LADDER and grade.exit_reason == "quick_profit", grade
    assert grade.exit_price == pytest.approx(1.10)
    assert grade.net == pytest.approx((1.10 - 1.00) * 100.0 - fees_for(dt.date(2026, 11, 20), 1, 1.10))


def test_a_shared_ladder_grade_said_it_was_complete():
    """No give-back, no chart-trend, no trail rung is replayed: the grade says so (R2 of the brief)."""
    r = row(table=SH, entry=1.00, pid=7)
    grade = wl.grade_row(r, path(T0, [1.02, 1.05, 1.13, 1.10]), schedule=[])
    assert grade.complete_ladder is False
    lt = wl.grade_row(row(), path(T0, [10.5, 11.0, 11.6, 11.2]), schedule=[])
    assert lt.complete_ladder is True and lt.ladder == wl.LONG_TERM_LADDER


def test_the_shared_ladder_stop_is_a_quarter_not_a_fifth():
    r = row(table=SH, entry=1.00, pid=7)
    grade = wl.grade_row(r, path(T0, [0.95, 0.85, 0.74, 0.70, 0.70], spread=0.04), schedule=[])
    assert grade.exit_reason == "stop" and grade.exit_price == pytest.approx(0.70)


# ----------------------------------------------------------------------------------------- windows (pitfall 6)
def test_independent_windows_were_counted_on_the_one_hour_hold_after_the_ladder_shortened_it():
    """Three rows ten minutes apart; each is sold on its target four minutes after entry. On the one-hour hold they
    overlap (one window); on the real exit they do not (three)."""
    rows, pairs = [], []
    for k in range(3):
        at = T0 + dt.timedelta(minutes=10 * k)
        r = row(at=at, pid=10 + k, occ=f"TSLA261218C004{k}0000")
        g = wl.grade_row(r, path(at, [10.6, 11.6, 11.6, 11.7]), schedule=[])
        assert g.exit_reason == "long_term_target", g
        rows.append(r)
        pairs.append((r, g))
    assert len(wl.one_hour_windows(rows)) == 1
    assert len(wl.ladder_windows(pairs)) == 3


def test_a_tie_in_the_ladder_windows_chose_by_load_order():
    """Two rows with the same entry and the same exit (a desk row and its mirror) keep the same one whichever order they
    come in: the total order of the review's sweep (F13)."""
    a = row(table=SH, signal="mean_reversion_below_bar", pid=1, entry=1.00, occ="TSLA261125C00395000")
    b = row(table=SH, signal="mean_reversion_inverted_below_bar", pid=2, entry=1.00, occ="TSLA261125P00395000")
    ga = wl.grade_row(a, path(T0, [1.05, 1.13, 1.10, 1.00], spread=0.04), schedule=[])
    gb = wl.grade_row(b, path(T0, [1.05, 1.13, 1.10, 1.00], spread=0.04), schedule=[])
    one = wl.ladder_windows([(a, ga), (b, gb)])
    two = wl.ladder_windows([(b, gb), (a, ga)])
    assert [w.signal for w in one] == [w.signal for w in two]


# ------------------------------------------------------------------------------------------ the one-hour control
def test_the_one_hour_grade_was_charged_no_fee_beside_the_ladder_grade():
    r = row(exit_price=11.0, resolution="WIN")
    expected = (11.0 - 10.0) * 100.0 - fees_for(dt.date(2026, 11, 20), 1, 11.0)
    assert wl.flat_net(r) == pytest.approx(expected)
    pending = row(resolution=None)
    assert wl.flat_net(pending) is None


def test_the_replay_disagreed_with_a_real_lot():
    """Four representative lots as synthetic paths (the brief's list): a stop at 21 minutes, a target at 34, a session end
    at 20, a hold of 138 minutes to a stop. The grader names the real exit's reason and lands within $15 of its net."""
    cases = []
    # stop after 21 minutes (like lot 2202: real -$190.10)
    s = dt.datetime(2026, 11, 19, 10, 0, 5, tzinfo=ET)
    cases.append((s, 9.50, [9.4, 9.3, 9.2, 9.1, 9.0, 8.9, 8.8, 8.7, 8.6, 8.5, 8.4, 8.3, 8.2, 8.1, 8.0, 7.9, 7.8,
                            7.7, 7.65, 7.6, 7.55, 7.60, 7.6], "long_term_stop", -190.10))
    # target after 34 minutes
    s = dt.datetime(2026, 11, 20, 11, 0, 5, tzinfo=ET)
    cases.append((s, 8.00, [8.1 + 0.03 * k for k in range(33)] + [9.30, 9.20, 9.20], "long_term_target", 119.87))
    # session end after 20 minutes
    s = dt.datetime(2026, 11, 23, 15, 21, 5, tzinfo=ET)
    cases.append((s, 7.50, [7.5] * 22, "long_term_session_end", -0.13))
    # a stop after 138 minutes
    s = dt.datetime(2026, 11, 23, 10, 0, 5, tzinfo=ET)
    cases.append((s, 12.00, [11.9 - 0.02 * k for k in range(138)] + [9.50, 9.55, 9.5], "long_term_stop", -240.13))
    for start, entry, bids, reason, real_net in cases:
        grade = wl.grade_row(row(at=start, entry=entry), path(start, bids), schedule=[])
        assert grade.exit_reason == reason, (start, grade.exit_reason, reason)
        assert grade.net is not None and abs(grade.net - real_net) <= 15.0, (start, grade.net, real_net)


# ------------------------------------------------------------------------------------------------- the book loader
def _write_book(root, rows):
    """Write an option book with the real recorder: `rows` = (at, occ, bid, ask, quote_age_s[, theta]). One snapshot per instant
    holds every contract of that instant (two snapshots with one stamp are one natural key and one file)."""
    from tbot.compute.timeto import market_date
    from tbot.data.chain import ChainSnapshot
    from tbot.storage.option_book import OptionBookRecorder
    from tests.test_risk_rules import quote as base_quote

    rec = OptionBookRecorder(root=root, compact_every=1000)
    by_instant: dict[dt.datetime, list] = {}
    for at, occ, bid, ask, age, *rest in rows:
        by_instant.setdefault(at, []).append(base_quote(
            occ_symbol=occ, bid=bid, ask=ask, delta=0.30, expiry=dt.date(2026, 12, 18), strike=400.0,
            theta=rest[0] if rest else -0.6,
            quoted_at=None if age is None else at - dt.timedelta(seconds=age)))
    for at, quotes in sorted(by_instant.items()):
        rec.record(ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=400.0, quotes=quotes),
                   market_date(at))


def test_the_loader_read_the_book_by_contract_and_day(tmp_path):
    t = T0.astimezone(dt.UTC)
    _write_book(tmp_path, [(t + dt.timedelta(minutes=k), OCC, 10.0 - 0.1 * k, 10.3 - 0.1 * k, 3.0) for k in range(1, 6)]
                + [(t + dt.timedelta(minutes=k), "TSLA261218C00410000", 5.0, 5.2, 3.0) for k in range(1, 6)])
    r = row()
    found = wl.load_observations(tmp_path, [r])
    obs = found[(OCC, dt.date(2026, 11, 20))]
    assert [round(o.bid, 2) for o in obs] == [9.9, 9.8, 9.7, 9.6, 9.5]
    assert all(o.quote_age_s == pytest.approx(3.0) for o in obs)
    assert [o.at for o in obs] == sorted(o.at for o in obs)
    assert all(o.at.tzinfo is not None for o in obs)
    assert (("TSLA261218C00410000", dt.date(2026, 11, 20)) not in found), "the loader read a contract nobody asked about"


def test_a_book_root_one_folder_too_deep_read_as_an_empty_book(tmp_path):
    """The root is the `parquet` folder; the loader adds `option_book` itself. Given `parquet/option_book` it finds no day
    and returns an empty frame without a word: this loader says so."""
    _write_book(tmp_path, [(T0.astimezone(dt.UTC) + dt.timedelta(minutes=1), OCC, 10.0, 10.3, 3.0)])
    assert wl.load_observations(tmp_path, [row()])
    with pytest.raises(ValueError, match="option_book"):
        wl.load_observations(tmp_path / "option_book", [row()])
    with pytest.raises(ValueError, match="option_book"):
        wl.load_observations(tmp_path / "nowhere", [row()])


# --------------------------------------------------- the walk's edges (a rule with no test is a rule a change can drop)
def test_the_entry_own_snapshot_was_walked():
    """The walk starts after the entry plus ENTRY_SKIP_S: a snapshot at or just after the instant the row was struck is the
    entry's own price, not a later one the exit rules may read (here a bid under the stop, 5 s in)."""
    early = wl.Observation(at=(T0 + dt.timedelta(seconds=5)).astimezone(dt.UTC), bid=7.0, ask=7.3, mid=7.15, quote_age_s=2.0)
    grade = wl.grade_row(row(), [early, *path(T0, [9.9, 9.8, 9.7])], schedule=[])
    assert grade.exit_reason is None and grade.observations_read == 3
    just_after = wl.Observation(at=(T0 + dt.timedelta(seconds=wl.ENTRY_SKIP_S + 1)).astimezone(dt.UTC), bid=7.0, ask=7.3,
                                mid=7.15, quote_age_s=2.0)
    stopped = wl.grade_row(row(), [just_after, *path(T0, [9.9, 9.8, 9.7])], schedule=[])
    assert stopped.exit_reason == "long_term_stop" and stopped.decided_at == just_after.at


def test_a_lot_was_sold_at_the_next_sessions_bid():
    """A same-day ladder reads the entry's own session and no other: a lot still open at the end of its day's book is
    unknown, not sold on Monday's bid (its own flatten window is the only sale it has on Friday)."""
    start = dt.datetime(2026, 11, 20, 14, 0, tzinfo=ET)                 # a Friday
    monday = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    book = [*path(start, [10.0] * 30), _obs(monday + dt.timedelta(minutes=1), 7.5), _obs(monday + dt.timedelta(minutes=2), 7.4)]
    grade = wl.grade_row(row(at=start), book, schedule=[])
    assert grade.exit_reason is None and grade.basis == wl.BASIS_UNKNOWN and grade.net is None
    assert grade.observations_read == 30


def test_a_sale_was_filled_after_the_close():
    """A fill outside the regular session is not a fill. The flatten window decides at 15:40:48; the only observation after
    it is 16:01:48, after the bell: the lot is unknown, not sold at a bid nobody could hit."""
    start = dt.datetime(2026, 11, 20, 15, 21, 48, tzinfo=ET)
    book = [*path(start, [10.00] * 19), _obs(dt.datetime(2026, 11, 20, 16, 1, 48, tzinfo=ET), 10.00)]
    grade = wl.grade_row(row(at=start), book, schedule=[])
    assert grade.exit_reason is None and grade.basis == wl.BASIS_UNKNOWN and grade.observations_read == 19


def test_one_row_that_raised_stopped_the_regrade(monkeypatch):
    """A night's run grades about 1,400 rows: one that raises is an unknown with the exception named, in the report's list of
    reasons, and the other 1,399 are graded."""
    from tbot.paper_trading.risk import long_term_exits

    def boom(**_kw):
        raise RuntimeError("the calendar could not be read")

    monkeypatch.setattr(long_term_exits, "decide", boom)
    grade = wl.grade_row(row(), path(T0, [9.9, 9.8]), schedule=[])
    assert grade.basis == wl.BASIS_UNKNOWN and grade.net is None
    assert "RuntimeError" in grade.unknown_why and "calendar" in grade.unknown_why


def test_a_stored_zero_theta_was_read_as_a_decay_of_nothing(tmp_path):
    """The recorder stores 0.0 where the vendor sent no theta; a position that decays for free is the optimistic reading, so
    the observation keeps only a negative number (the shared ladder then charges its own measured worst case)."""
    t = T0.astimezone(dt.UTC)
    _write_book(tmp_path, [(t + dt.timedelta(minutes=1), OCC, 9.9, 10.2, 3.0, -0.5),
                           (t + dt.timedelta(minutes=2), OCC, 9.8, 10.1, 3.0, 0.0)])
    obs = wl.load_observations(tmp_path, [row()])[(OCC, dt.date(2026, 11, 20))]
    assert [o.theta for o in obs] == [-0.5, None]


# --------------------------------------------------------------------- the version of a grade (the review, 25 Nov 2026)
def test_a_changed_grade_kept_the_old_version_label():
    """The store key has no code version, so a grader that changes what a grade SAYS and keeps its label mixes new rows with
    old ones in a file that holds both. The second round (the entry quote in the basis, the stream kinds, a new field) is
    `wl2`; `wl1` was never written to a file anyone reads."""
    assert wl.GRADER_VERSION == "wl2" and wl.CONTROL_VERSION == "wl0"


# ---------------------------------------------------------------------------- the entry quote (the review's S2)
STOP_PATH = [9.9, 9.8, 7.6, 7.5, 7.5]


def test_an_entry_on_a_stale_quote_was_called_measured():
    """24 of the 51 allowed `long_term` rows of 19 to 24 Nov were struck on a chain quote older than 30 s (a warm-band copy
    carried from cycle to cycle; 5 of the 23 `measured` rows among them). The replay assumes the entry filled at the row's
    ask; on a quote that old the assumption is the model's, not the book's. The net does not move: the label does, and it
    says why."""
    fresh = wl.grade_row(row(), path(T0, STOP_PATH, entry_age=3.0), schedule=[])
    stale = wl.grade_row(row(), path(T0, STOP_PATH, entry_age=125.0), schedule=[])
    unaged = wl.grade_row(row(), path(T0, STOP_PATH, entry_age=None), schedule=[])
    absent = wl.grade_row(row(), path(T0, STOP_PATH, entry=False), schedule=[])
    assert fresh.basis == wl.BASIS_MEASURED, fresh
    for name, grade in (("stale", stale), ("unaged", unaged), ("absent", absent)):
        assert grade.basis == wl.BASIS_MODELLED, f"{name}: the entry rested on a quote the grade could not call fresh"
        assert grade.exit_reason == "long_term_stop" and grade.net == pytest.approx(fresh.net), "only the label moves"
        assert "entry" in (grade.note or ""), name
    assert fresh.entry_quote_age_s == pytest.approx(3.0) and stale.entry_quote_age_s == pytest.approx(125.0)
    assert unaged.entry_quote_age_s is None and absent.entry_quote_age_s is None
    assert "125 s old" in stale.note and "unknown age" in unaged.note and "unknown age" in absent.note


def test_a_shared_ladder_entry_on_a_stale_quote_was_called_measured():
    r = row(table=SH, entry=1.00, pid=7)
    bids = [1.02, 1.05, 1.13, 1.10, 1.00]
    fresh = wl.grade_row(r, path(T0, bids, spread=0.04), schedule=[])
    stale = wl.grade_row(r, path(T0, bids, spread=0.04, entry_age=90.0), schedule=[])
    assert fresh.basis == wl.BASIS_MEASURED and stale.basis == wl.BASIS_MODELLED
    assert stale.net == pytest.approx(fresh.net) and stale.entry_quote_age_s == pytest.approx(90.0)


def test_a_later_snapshot_stood_for_the_entry_quote():
    """The entry's own snapshot is the one recorded from `ENTRY_QUOTE_WINDOW_S` before the row to `ENTRY_SKIP_S` after it. A
    snapshot the walk itself reads (any later one) is not the entry's quote: a fresh quote 20 s on must not make a stale
    entry look fresh."""
    stale_entry = _obs(T0 - dt.timedelta(seconds=25), 10.0, 125.0)
    fresh_later = _obs(T0 + dt.timedelta(seconds=wl.ENTRY_SKIP_S + 2.0), 9.95, 2.0)      # nearer the row than the entry's own
    grade = wl.grade_row(row(), [stale_entry, fresh_later, *path(T0, STOP_PATH, entry=False)], schedule=[])
    assert grade.basis == wl.BASIS_MODELLED
    assert grade.entry_quote_age_s == pytest.approx(125.0)


def test_a_snapshot_from_the_cycle_before_stood_for_the_entry_quote():
    """A snapshot more than `ENTRY_QUOTE_WINDOW_S` (30 s) before the row belongs to the cycle before: the entry has none, and
    the nearest snapshot inside the window is the one read when there are two."""
    old = _obs(T0 - dt.timedelta(seconds=wl.ENTRY_QUOTE_WINDOW_S + 5.0), 10.0, 3.0)
    grade = wl.grade_row(row(), [old, *path(T0, STOP_PATH, entry=False)], schedule=[])
    assert grade.basis == wl.BASIS_MODELLED and grade.entry_quote_age_s is None and "unknown age" in grade.note
    far = _obs(T0 - dt.timedelta(seconds=20), 10.0, 100.0)
    near = _obs(T0 + dt.timedelta(seconds=2), 10.0, 3.0)
    both = wl.grade_row(row(), [far, near, *path(T0, STOP_PATH, entry=False)], schedule=[])
    assert both.entry_quote_age_s == pytest.approx(3.0) and both.basis == wl.BASIS_MEASURED


# ---------------------------------------------------------------- the review's surviving mutants (test gaps, 25 Nov 2026)
def test_the_shared_ladder_flattened_at_the_normal_time_on_the_eve_of_a_release():
    """M02. The shared ladder reads the same release-aware window as the `long_term` one: the day before a deliveries release
    a flat book is sold from 15:30, not 15:40 (`event_aware_rules`, one calendar for the window and for the event)."""
    from tbot.data.events import ScheduledEvent
    release = dt.datetime(2026, 11, 24, 9, 1, tzinfo=ET)
    sched = [ScheduledEvent(name="Q4 2026 deliveries", when=release, kind="deliveries", confirmed=True, source="test")]
    start = dt.datetime(2026, 11, 23, 14, 45, 0, tzinfo=ET)
    r = row(table=SH, at=start, entry=10.00, pid=9)
    flat = path(start, [10.00] * 60, spread=0.04)
    normal = wl.grade_row(r, flat, schedule=[])
    eve = wl.grade_row(r, flat, schedule=sched)
    assert normal.exit_reason == "session_end" and normal.decided_at == dt.datetime(2026, 11, 23, 15, 40, tzinfo=ET).astimezone(dt.UTC)
    assert eve.exit_reason == "session_end", eve
    assert eve.decided_at == dt.datetime(2026, 11, 23, 15, 30, tzinfo=ET).astimezone(dt.UTC), "the shared ladder ignored the window"


def test_an_unknown_age_fill_quote_was_counted_fresh():
    """M05. The deciding observation is fresh; the NEXT one, where the sale is struck, has no recorded age: an unknown age is
    not fresh, so the number stays and the grade is `modelled`."""
    grade = wl.grade_row(row(), path(T0, STOP_PATH, ages={4: None}), schedule=[])
    assert grade.exit_reason == "long_term_stop" and grade.exit_price == pytest.approx(7.5)
    assert grade.fill_quote_age_s is None
    assert grade.basis == wl.BASIS_MODELLED and "unknown age" in grade.note


def test_the_gap_from_the_entry_to_the_first_snapshot_was_not_counted_as_a_hole():
    """M06. The entry counts as the first instant of the walk: the book's first snapshot 400 s after the entry is a hole of
    400 s, whatever the gaps after it."""
    book = [_obs(T0, 10.0, 3.0), _obs(T0 + dt.timedelta(seconds=400), 9.9), _obs(T0 + dt.timedelta(seconds=460), 7.6),
            _obs(T0 + dt.timedelta(seconds=520), 7.5)]
    grade = wl.grade_row(row(), book, schedule=[])
    assert grade.exit_reason == "long_term_stop"
    assert grade.max_gap_s == pytest.approx(400.0)
    assert grade.basis == wl.BASIS_MODELLED and "400 s" in grade.note


def test_the_profit_floor_armed_on_the_ask():
    """M21. The floor's memory is the highest FRESH PRINTED BID: bids that never reach +10% leave it unarmed even when every
    ask is over +10%, and a later bid at the price paid is then held, not sold."""
    bids = [10.4, 10.6, 10.8, 10.7, 10.3, 10.0, 9.95, 9.9]
    grade = wl.grade_row(row(at=T24), path(T24, bids, spread=1.0), schedule=[])
    assert grade.exit_reason is None, f"the floor sold a lot whose bids never reached the arm: {grade.exit_reason}"
    assert grade.basis == wl.BASIS_UNKNOWN and grade.net is None


def test_the_profit_floor_armed_on_a_stale_bid():
    """M35. A bid at +13% on a quote 120 s old arms nothing (`next_floor_peak` reads the very bid `decide` may sell on): the
    fresh bids that follow never reach the arm, so the lot is held when they fall to the price paid."""
    bids = [10.4, 11.3, 11.4, 10.3, 10.0, 9.95, 9.9]
    grade = wl.grade_row(row(at=T24), path(T24, bids, ages={2: 120.0, 3: 120.0}), schedule=[])
    assert grade.exit_reason is None, f"a stale bid armed the floor: {grade.exit_reason}"
    assert grade.basis == wl.BASIS_UNKNOWN


def test_a_one_sided_quote_was_sold_as_priced():
    """M36. A sale is struck only on a two-sided quote (`ExitLadder`: no ask, no mid, no fill). Observation 4 prints a bid
    and no ask: the lot is not sold on it, whatever the mid fallback would say."""
    obs = path(T0, [9.9, 9.8, 7.6, 7.5, 7.4, 7.3])
    one_sided_at = (T0 + dt.timedelta(minutes=4)).astimezone(dt.UTC)
    obs = [dataclasses.replace(o, ask=None, mid=None) if o.at == one_sided_at else o for o in obs]
    grade = wl.grade_row(row(), obs, schedule=[])
    assert grade.exit_at != one_sided_at, "the sale was struck on a quote with no ask"
    assert grade.exit_price != pytest.approx(7.5)
    # the live rule reads a lot it cannot mark as `unpriceable` and sells it on the next two-sided bid: no price decision,
    # so the grade is modelled (and says so)
    assert grade.exit_reason == "unpriceable" and grade.basis == wl.BASIS_MODELLED and "unpriceable" in grade.note


def test_a_window_ended_at_the_decision_and_not_at_the_sale():
    """M01. Row A is stopped: decided at 10:05, sold at 10:06. Row B is bought at 10:05:30, between the two: the lot of A was
    still held, so B overlaps it and is not a second window. A window that ended at the decision would count both."""
    a = row(pid=1)
    b_start = T0 + dt.timedelta(minutes=5, seconds=30)
    b = row(pid=2, at=b_start, occ="TSLA261218C00410000")
    ga = wl.grade_row(a, path(T0, [9.9, 9.5, 9.0, 8.5, 7.9, 7.8, 7.7]), schedule=[])
    gb = wl.grade_row(b, path(b_start, [10.6, 11.6, 11.6, 11.7]), schedule=[])
    assert ga.decided_at == (T0 + dt.timedelta(minutes=5)).astimezone(dt.UTC)
    assert ga.exit_at == (T0 + dt.timedelta(minutes=6)).astimezone(dt.UTC)
    assert gb.exit_reason == "long_term_target"
    windows = wl.ladder_windows([(a, ga), (b, gb)])
    assert [w.id for w in windows] == [1], "B was bought while A's lot was still held"


# ---------------------------------------------------- the verifier's surviving mutants (test gaps, 25 Nov 2026)
def test_the_floors_memory_was_shared_across_rows():
    """The profit floor's memory belongs to one row's walk. Row A arms it and is sold at the price paid; row B, graded next in
    the same process, falls to the price paid without ever reaching the arm: it is held. (Both orders, so that the test does not
    depend on which row the suite grades first.)"""
    arms = [10.4, 11.05, 10.6, 10.2, 9.95, 9.9]
    never = [10.3, 10.2, 10.1, 10.0, 9.95, 9.9]

    def a():
        return wl.grade_row(row(at=T24, pid=1), path(T24, arms), schedule=[])

    def b():
        return wl.grade_row(row(at=T24, pid=2, occ="TSLA261218C00410000"), path(T24, never), schedule=[])

    first_a, then_b = a(), b()
    first_b, then_a = b(), a()
    assert first_a.exit_reason == then_a.exit_reason == "long_term_profit_floor"
    assert then_b.exit_reason is None and first_b.exit_reason is None, "row B was sold by a floor row A had armed"


def test_the_observations_were_not_sorted_before_the_walk():
    """The book's rows come in the order of the files; the walk is in time. A reversed or shuffled list is the same grade."""
    obs = path(T0, [9.9, 9.8, 7.6, 7.5, 7.5, 7.4])
    forward = wl.grade_row(row(), obs, schedule=[])
    for order in (list(reversed(obs)), [obs[3], obs[0], obs[5], obs[2], obs[1], obs[4], obs[6]]):
        other = wl.grade_row(row(), order, schedule=[])
        assert (other.exit_at, other.exit_price, other.exit_reason, other.decided_at, other.max_gap_s) == (
            forward.exit_at, forward.exit_price, forward.exit_reason, forward.decided_at, forward.max_gap_s)


def test_an_unknown_quote_age_was_read_as_fresh_by_the_loader(tmp_path):
    """A book row the recorder wrote with no vendor stamp has no age: the observation says `None`, never 0.0 (a quote of age
    zero is the freshest there is, and every freshness rule would pass it)."""
    t = T0.astimezone(dt.UTC)
    _write_book(tmp_path, [(t + dt.timedelta(minutes=1), OCC, 9.9, 10.2, None), (t + dt.timedelta(minutes=2), OCC, 9.8, 10.1, 3.0)])
    obs = wl.load_observations(tmp_path, [row()])[(OCC, dt.date(2026, 11, 20))]
    assert [o.quote_age_s for o in obs] == [None, pytest.approx(3.0)]


def test_the_shared_stop_was_a_fifth_and_not_a_quarter():
    """The shared ladder's stop is 0.25 (PROFIT-TURN, 13 Oct). A bid at -23% holds; a bid at -26% stops, on the observation
    that first reaches -25%. (A stop of 0.20 stops the first path at -22% and the second at -20%.)"""
    r = row(table=SH, entry=1.00, pid=7)
    held = wl.grade_row(r, path(T0, [0.95, 0.90, 0.85, 0.80, 0.78, 0.77, 0.77, 0.78], spread=0.04), schedule=[])
    assert held.exit_reason is None and held.basis == wl.BASIS_UNKNOWN, held
    stopped = wl.grade_row(r, path(T0, [0.95, 0.90, 0.85, 0.80, 0.76, 0.75, 0.74, 0.73], spread=0.04), schedule=[])
    assert stopped.exit_reason == "stop"
    assert stopped.decided_at == (T0 + dt.timedelta(minutes=6)).astimezone(dt.UTC)
    assert stopped.exit_price == pytest.approx(0.74)


def test_the_shared_quick_profit_lost_its_four_percent():
    """Quick profit is max($12, 4% of the price paid): on a $5.00 contract the target is $20, not $12. A bid at +$15 holds; a
    bid at +$22 sells."""
    r = row(table=SH, entry=5.00, pid=8)
    held = wl.grade_row(r, path(T0, [5.05, 5.10, 5.15, 5.14, 5.12, 5.10], spread=0.04), schedule=[])
    assert held.exit_reason is None, f"a $15 gain sold a $5.00 contract whose target is $20: {held.exit_reason}"
    sold = wl.grade_row(r, path(T0, [5.05, 5.10, 5.22, 5.20, 5.10], spread=0.04), schedule=[])
    assert sold.exit_reason == "quick_profit" and sold.exit_price == pytest.approx(5.20)


def test_the_shared_hold_was_read_as_two_hours():
    """The shared ladder's hold is one hour on paper (QUICK-PROFIT, 5 Oct): a flat book is sold on the time rung at the first
    observation an hour after the entry, not two."""
    r = row(table=SH, entry=1.00, pid=9)
    grade = wl.grade_row(r, path(T0, [1.00] * 75, spread=0.04), schedule=[])
    assert grade.exit_reason == "time", grade
    assert grade.decided_at == (T0 + dt.timedelta(minutes=60)).astimezone(dt.UTC)
    assert grade.hold_min == pytest.approx(61.0)
