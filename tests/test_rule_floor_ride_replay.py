"""The ``floor_ride`` rung inside the loop's replay (L3-3, 21 Nov 2026).

``replay._long_term_exit`` wraps the live ``long_term`` exit. For a rule with the ``floor_ride`` rung it
keeps the peak of each lot in the lot's own context (NOT on ``Lot``: the carry-state JSON must read the same
under the old and the new code), reinterprets only the base's TARGET and HOLD, and passes every other
decision through. A lot carried from an earlier night has no known peak and sells at the fixed +15% target.
Every test is named after a mistake the rung could make.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.research import floor_ride, replay
from tests._rule_replay_support import make_frozen, make_rule

FLOAT = 5000.0
DAY = dt.date(2026, 11, 16)
OPEN = session_for(DAY).open
PAID = 10.0
EXPIRY = dt.date(2026, 12, 18)
RIDE = [{"kind": "target", "fraction": "base"}, {"kind": "floor_ride", "profile": "g1"}]
OPENED = OPEN + dt.timedelta(minutes=30)


def _plan(rungs=RIDE, **exit_over) -> interpret.Plan:
    exit_block = {"overnight": False, "max_hold_minutes": 370, "rungs": rungs, "agree": 1,
                  "on_target": "sell", **exit_over}
    rule = make_rule("long_term@base", make_frozen(long_term_same_day_only=True), rule_id="long_term@fr_test",
                     status_wanted="observed", vocabulary=2 if any(r["kind"] == "floor_ride" for r in rungs) else 1,
                     hypothesis="a floor and a ride", stated_reason="a stated reason", exit=exit_block)
    return interpret.plan_for(rule, float_dollars=FLOAT)


def _hook(plan, *, known: bool = True, bars=()):
    ctx = replay._LotCtx()
    ctx.ride_known = known
    ctx.view = SimpleNamespace(features=SimpleNamespace(closed_five_minute=tuple(bars), values={}),
                               closes=lambda: [])
    lot = replay.Lot(rule_key="k", lot_no=1, occ="TSLA261218C00400000", right="C", strike=400.0, expiry=EXPIRY,
                     opened_at=OPENED, opened_session=DAY if known else DAY - dt.timedelta(days=3),
                     entry_ask=PAID, entry_mid=None, entry_spread=None, buy_fees=0.06)
    return ctx, replay._long_term_exit(plan, ctx, lot, lambda: [])


def _step(plan, ctx, decide, minute: int, bid: float, *, age: float = 5.0, printed=None):
    now = OPEN + dt.timedelta(minutes=minute)
    ctx.rules = interpret.exit_rules_for_plan(plan, now, lot_strategy=None, ask=None)
    return decide(now=now, entry_price=PAID, mark=bid, sellable=bid, opened_at=OPENED, expiry=EXPIRY,
                  printed_bid=bid if printed is None else printed, quote_age_s=age)


def _reason(decision) -> str:
    return str(decision.reason)


def test_the_floor_sold_back_at_plus_eight_after_plus_twelve():
    plan = _plan()
    ctx, decide = _hook(plan)
    assert not _step(plan, ctx, decide, 40, PAID * 1.13).should_close
    got = _step(plan, ctx, decide, 41, PAID * 1.075)
    assert got.should_close and _reason(got) == "long_term_floor"


def test_the_ride_held_at_plus_fifteen_and_sold_at_plus_ten():
    plan = _plan()
    ctx, decide = _hook(plan)
    held = _step(plan, ctx, decide, 40, PAID * 1.20)
    assert not held.should_close, "the fixed target would have sold here"
    assert not _step(plan, ctx, decide, 41, PAID * 1.12).should_close
    got = _step(plan, ctx, decide, 42, PAID * 1.099)
    assert got.should_close and _reason(got) == "long_term_ride"


def test_the_ride_sold_at_plus_fifteen_like_the_fixed_target():
    """A lot carried from an earlier night has no known peak: the base's +15% target stands."""
    plan = _plan()
    ctx, decide = _hook(plan, known=False)
    got = _step(plan, ctx, decide, 40, PAID * 1.20)
    assert got.should_close and _reason(got) == "long_term_target"
    assert ctx.ride_peak is None, "a carried lot's peak was invented"


def test_a_modelled_bid_raised_the_ride_peak():
    """A stale quote never raises the peak: a +30% stale bid, then a fresh +7% bid, is not a floor sale."""
    plan = _plan()
    ctx, decide = _hook(plan)
    assert not _step(plan, ctx, decide, 40, PAID * 1.05).should_close
    assert not _step(plan, ctx, decide, 41, PAID * 1.30, age=200.0).should_close
    assert ctx.ride_peak == pytest.approx(PAID * 1.05)
    assert not _step(plan, ctx, decide, 42, PAID * 1.07).should_close


def test_a_bid_the_book_never_printed_raised_the_ride_peak():
    """``fresh_printed_bid`` takes the lower of the mark and the printed bid."""
    plan = _plan()
    ctx, decide = _hook(plan)
    _step(plan, ctx, decide, 40, PAID * 1.30, printed=PAID * 1.04)
    assert ctx.ride_peak == pytest.approx(PAID * 1.04)


def test_the_stop_was_dropped_before_the_floor_armed():
    plan = _plan()
    ctx, decide = _hook(plan)
    assert not _step(plan, ctx, decide, 40, PAID * 1.13).should_close
    got = _step(plan, ctx, decide, 41, PAID * 0.75)
    assert got.should_close and _reason(got) == "long_term_stop"


def test_the_1540_sale_waited_for_the_ride():
    """Inside the flatten window the ride does not hold: the lot is sold as the same-day sale."""
    plan = _plan()
    ctx, decide = _hook(plan)
    close = session_for(DAY).close
    minute = int((close - OPEN).total_seconds() // 60) - 15          # 15:45, past the 15:40 flatten
    got = _step(plan, ctx, decide, minute, PAID * 1.25)
    assert got.should_close and "session_end" in _reason(got), _reason(got)


def test_the_ride_carried_a_lot_overnight():
    """A rule that holds a ridden lot past the flatten would carry it overnight."""
    plan = _plan()
    ctx, decide = _hook(plan)
    _step(plan, ctx, decide, 100, PAID * 1.20)
    close = session_for(DAY).close
    minute = int((close - OPEN).total_seconds() // 60) - 5
    assert _step(plan, ctx, decide, minute, PAID * 1.22).should_close


def test_the_turn_sold_the_ride_on_a_five_minute_break():
    plan = _plan()
    bars = [Bar(ts=(OPEN + dt.timedelta(minutes=5 * i)).astimezone(ET), open=h, high=h + 0.5, low=lo,
                close=c, volume=1.0)
            for i, (h, lo, c) in enumerate([(100.9, 100.4, 100.6), (100.9, 100.2, 100.5), (100.9, 100.6, 100.7)],
                                           start=6)]
    bars.append(Bar(ts=(OPEN + dt.timedelta(minutes=45)).astimezone(ET), open=100.6, high=100.7, low=99.5,
                    close=99.9, volume=1.0))
    ctx, decide = _hook(plan, bars=bars)
    got = _step(plan, ctx, decide, 50, PAID * 1.18)
    assert got.should_close and _reason(got) == "long_term_ride" and "turn" in got.detail


def test_a_plan_with_no_floor_ride_changed_a_long_term_verdict():
    """Differential: with no ``floor_ride`` rung the hook returns exactly the live ``decide``'s verdict."""
    plan = _plan(rungs=[{"kind": "target", "fraction": "base"}])
    ctx, decide = _hook(plan)
    base = replay.long_term_decide_fn(config=plan.plain, next_event_date=replay.inputs.next_event_date,
                                      profile=interpret.long_term_profile_for(plan))
    for minute in (40, 90, 200):
        for gain in (-0.35, -0.21, -0.19, 0.0, 0.07, 0.09, 0.11, 0.13, 0.149, 0.15, 0.2, 0.5):
            bid = PAID * (1.0 + gain)
            got = _step(plan, ctx, decide, minute, bid)
            now = OPEN + dt.timedelta(minutes=minute)
            want = base(now=now, entry_price=PAID, mark=bid, sellable=bid, opened_at=OPENED, expiry=EXPIRY,
                        printed_bid=bid, quote_age_s=5.0)
            assert _reason(got) == _reason(want), (minute, gain)
    assert ctx.ride_peak is None, "a rule with no ride kept a peak"


def test_a_fault_in_the_ride_skipped_the_stop(monkeypatch):
    plan = _plan()
    ctx, decide = _hook(plan)
    _step(plan, ctx, decide, 40, PAID * 1.13)

    def boom(*_a, **_k):
        raise RuntimeError("boom")
    monkeypatch.setattr(floor_ride, "decide", boom)
    got = _step(plan, ctx, decide, 41, PAID * 0.70)
    assert got.should_close and _reason(got) == "long_term_stop", "the stop must survive a fault in the rung"
    again = _step(plan, ctx, decide, 42, PAID * 1.25)
    assert _reason(again) == "long_term_target", "a fault falls back to the fixed target, never to no target"


def test_a_ride_sale_was_bought_straight_back():
    for reason in ("long_term_floor", "long_term_ride", "long_term_target"):
        assert reason in replay.PROFIT_COOLOFF_REASONS, reason


def test_the_peak_was_kept_on_the_lot():
    """The carry-state JSON must read the same under the old and the new code: no new field on ``Lot``."""
    assert not any("peak" in name and name != "peak_bid" for name in replay.Lot.__dataclass_fields__)
    assert "ride_peak" not in replay.Lot.__dataclass_fields__


def test_the_plan_ran_on_a_take_profit_g1_does_not_assume():
    """G1 arms at +15%. A frozen take-profit of 18% would make the numbers another rule: not replayable."""
    rule = make_rule("long_term@base", make_frozen(long_term_same_day_only=True, long_term_take_profit_fraction=0.18),
                     rule_id="long_term@fr_test", status_wanted="observed", vocabulary=2, hypothesis="x",
                     stated_reason="y", exit={"overnight": False, "max_hold_minutes": 370, "rungs": RIDE,
                                              "agree": 1, "on_target": "sell"})
    with pytest.raises(interpret.NotReplayable, match="15%"):
        interpret.plan_for(rule, float_dollars=FLOAT)


def test_the_interpreter_ran_a_floor_ride_rung_beside_a_give_back_or_trend_rung():
    """S4 of the 22 Nov review, the interpreter's own lock (the validator refuses these first): a plan whose exit
    spec carries a give-back or a trend rung beside the ride is not replayable, whatever built the spec."""
    base = _plan()
    for extra in ({"kind": "give_back", "fraction": 0.25}, {"kind": "trend_turn", "bars": 10}):
        block = {"stop_fraction": 0.2, "max_hold_minutes": 370, "overnight": False, "agree": 1,
                 "on_target": "sell", "rungs": [*RIDE, extra]}
        spec = interpret._exit_spec(block)
        assert spec.floor_ride == "g1"
        with pytest.raises(interpret.NotReplayable, match=extra["kind"]):
            interpret._check_floor_ride(spec, "long_term", base.plain)
    interpret._check_floor_ride(interpret._exit_spec({**block, "rungs": RIDE}), "long_term", base.plain)


# ------------------------------------------------------------------- one session, end to end
def _hump(top: float, *, up=(40, 50), hold_until: int = 100, down_end: int = 140, bottom: float = 1.0):
    """A global price scale: 1.0 to ``up[0]``, a straight line to ``top`` at ``up[1]``, flat to ``hold_until``,
    a straight line down to ``bottom`` at ``down_end``."""
    def scale(m: int) -> float:
        if m <= up[0]:
            return 1.0
        if m <= up[1]:
            return 1.0 + (top - 1.0) * (m - up[0]) / (up[1] - up[0])
        if m <= hold_until:
            return top
        if m >= down_end:
            return bottom
        return top + (bottom - top) * (m - hold_until) / (down_end - hold_until)
    return scale


def _session(tmp_path, rungs):
    from tests._rule_replay_support import rising_open
    from tests.test_rule_replay_session import EVERY, World
    world = World(tmp_path)
    world.path(DAY, rising_open() + [rising_open()[-1]] * 330)
    world.book(DAY, EVERY, scale=_hump(1.30))
    world.write()
    plan = _plan(rungs=rungs)
    state = replay.CarryState()
    result = replay.replay_session(world.freeze(DAY), [plan], state)
    return state, plan, result.rules[replay.rule_key(plan)]


def test_a_ride_sold_later_and_for_a_different_reason_than_the_fixed_target(tmp_path):
    """The same synthetic day through two rules that differ only in the rung: the fixed +15% target sells the
    first lot on the way up, the ride holds it and sells on the way down, labelled as the ride."""
    _s, _p, fixed = _session(tmp_path / "fixed", [{"kind": "target", "fraction": "base"}])
    _s, _p, ridden = _session(tmp_path / "ride", RIDE)
    assert fixed.lots_closed and ridden.lots_closed
    one = min(fixed.lots_closed, key=lambda lot: lot["lot_no"])
    two = min(ridden.lots_closed, key=lambda lot: lot["lot_no"])
    assert one["exit_reason"] == "long_term_target"
    assert two["exit_reason"] == "long_term_ride", two["exit_reason"]
    assert two["closed_at"] > one["closed_at"], "the ride sold on the way down, after the target sold on the way up"
    assert one["opened_at"] == two["opened_at"], "the same entry: only the exit differs"
    assert two["exit_bid"] > two["entry_ask"], "a ride sold at a gain on this path"


def test_the_carry_state_of_a_floor_ride_rule_read_under_the_old_lot_fields(tmp_path):
    """No new field on ``Lot`` and none in the saved state: the JSON of a run-out lot has exactly the keys the
    old code wrote."""
    state = _session(tmp_path, RIDE)[0]
    path = tmp_path / "state.json"
    replay.save_state(state, path)
    again = replay.load_state(path)
    assert again.last_session == state.last_session
    old_fields = {"rule_key", "lot_no", "occ", "right", "strike", "expiry", "opened_at", "opened_session",
                  "entry_ask", "entry_mid", "entry_spread", "buy_fees", "counted", "mark_bid", "mark_at",
                  "sessions_out_of_band", "arm_high", "net_so_far", "arm", "parent_lot_no", "status",
                  "closed_at", "closed_session", "exit_bid", "exit_reason", "exit_detail", "sell_fees",
                  "price_basis", "entry_spot", "peak_bid"}
    assert set(replay.Lot.__dataclass_fields__) == old_fields
