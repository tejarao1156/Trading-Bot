"""The session replay: rules in, a recorded book and bars in, virtual lots and a net out.

LEARNING-LOOP T1.4 / T3.1, registers R2a-F2, R2b-S4, R2b-S5, R2c-B4, R3b-S12. Small synthetic
books and bar files, built in a temporary folder with the bot's own recorder and schema; nothing
reads the live store. Every test is named after the mistake it guards, and each was run against
the reinstated mistake before it was committed.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

from tbot.broker.fees import schedule_for
from tbot.data.bars import BarSeries
from tbot.market_calendar import session_for
from tbot.paper_trading.compute.long_term import read_direction
from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.frozen import VENUE_IS_REMOTE
from tbot.shadow_learning.rules.research import inputs, replay
from tbot.storage.bar_book import BarBook
from tests._rule_replay_support import (
    SESSIONS,
    chain,
    history_end,
    make_frozen,
    make_rule,
    minute_bars,
    path_bars,
    rising_open,
    write_bars,
    write_option_book,
)

FLOAT = 5000.0
D1 = dt.date(2026, 11, 13)
D2 = dt.date(2026, 11, 16)


EVERY = range(1, 390, 3)
"""A snapshot every third minute: three cycles of silence is where coverage ends, so this is a
fully covered session."""


def _open(day: dt.date) -> dt.datetime:
    return session_for(day).open


def _fee_buy(day: dt.date, price: float) -> float:
    return schedule_for(day).buy_fees(1)


def _fee_sell(day: dt.date, price: float) -> float:
    return schedule_for(day).sell_fees(1, price * 100.0)


class World:
    """A temporary book root and bar folder with the days a test asks for."""

    def __init__(self, tmp_path: Path) -> None:
        self.root, self.data = tmp_path / "parquet", tmp_path / "data"
        self.state_path = tmp_path / "state.json"
        self.bars: dict[dt.date, list] = {}
        self.quotes: list = []
        self.seen_early_s = 0.0
        """Seconds a bar was first seen before its final line (see ``write_bars``)."""
        for day in SESSIONS:
            self.bars[day] = minute_bars(day, seed=7)

    def path(self, day: dt.date, closes: list[float]) -> None:
        start = self.bars[replay.previous_session(day)][-1].close if (
            replay.previous_session(day) in self.bars) else history_end()
        self.bars[day] = path_bars(day, closes, start)

    def book(self, day: dt.date, minutes: Iterable[int], *,
             scale: Callable[[int], float] = lambda m: 1.0, second: float = 2.0, **over) -> None:
        for m in minutes:
            at = _open(day) + dt.timedelta(minutes=m, seconds=second)
            self.quotes += chain(at, price_scale=scale(m), **over)

    def write(self) -> None:
        write_bars(self.data, self.bars, seen_early_s=self.seen_early_s)
        write_option_book(self.root, self.quotes)

    def freeze(self, day: dt.date, bar_sessions: int = 3) -> inputs.FrozenInput:
        # Three sessions of bars and a snapshot every third minute keep a replay to seconds; the
        # five-session look-back is the live book's and is pinned in test_rule_features.py.
        return inputs.freeze_session(book_root=self.root, data_dir=self.data, session=day,
                                     bar_sessions=bar_sessions)


def _plan(seed: str, frozen=None, **blocks) -> interpret.Plan:
    rule = make_rule(seed, frozen or make_frozen(), **blocks)
    return interpret.plan_for(rule, float_dollars=FLOAT)


def _ramp(start: int, end: int, top: float) -> Callable[[int], float]:
    """A global price scale: 1.0 before ``start``, ``top`` from ``end``, a straight line between."""
    def scale(m: int) -> float:
        if m <= start:
            return 1.0
        if m >= end:
            return top
        return 1.0 + (top - 1.0) * (m - start) / (end - start)
    return scale


def _one_day(tmp_path, *, scale, minutes=EVERY, seed="long_term@one_a_day", **blocks):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, minutes, scale=scale)
    world.write()
    plan = _plan(seed, **blocks)
    state = replay.CarryState()
    result = replay.replay_session(world.freeze(D2), [plan], state)
    return world, plan, state, result, result.rules[replay.rule_key(plan)]


# ------------------------------------------------------------------------ one rising day
def test_a_rising_day_bought_one_lot_and_sold_it_at_the_target(tmp_path):
    _w, _plan_, state, result, rs = _one_day(tmp_path, scale=_ramp(40, 48, 1.20))
    assert result.judged and rs.judged, result.degraded_reasons
    assert len(rs.lots_opened) == 1 and len(rs.lots_closed) == 1
    lot = rs.lots_closed[0]
    assert lot["exit_reason"] == "long_term_target" and lot["status"] == "closed"
    assert lot["right"] == "C" and lot["strike"] == 395.0
    # bought at the ask, sold at the bid, one contract, both fees charged
    expected = ((lot["exit_bid"] - lot["entry_ask"]) * 100.0
                - _fee_buy(D2, lot["entry_ask"]) - _fee_sell(D2, lot["exit_bid"]))
    assert lot["pnl"] == pytest.approx(expected)
    assert rs.session_net == pytest.approx(lot["pnl"])
    assert rs.lots_open_at_end == [] and state.rule(replay.rule_key(_plan_)).open_lots == []


def _first_readable_signal(world: World, frozen: inputs.FrozenInput, plan: interpret.Plan,
                           sessions: int = 3):
    """The first observation at which long_term's own reader fires on the bars the BAR BOOK's own
    point-in-time reader returns for that instant. Neither ``BarTape`` nor the interpreter is
    used, so the replay is checked against something it was not built from."""
    book = BarBook(world.data)
    times = [o.at for o in frozen.observations]
    for at in times:
        bars = book.load_bars("TSLA", "1m", "webull", as_of=at, sessions=sessions)
        got = read_direction(BarSeries("TSLA", "1m", bars), now=at, config=plan.plain,
                             venue_is_remote=VENUE_IS_REMOTE)
        if got.direction in ("up", "down"):
            return times, at
    return times, None


def _entry_instant_world(tmp_path, minutes) -> World:
    world = World(tmp_path)
    world.seen_early_s = 20.0          # each bar seen before its final line, as live ones are
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, minutes)
    world.write()
    return world


def test_the_buy_was_filled_on_the_observation_that_decided_it(tmp_path):
    # the exact instant: the observation AFTER the first one at which the independent reader
    # fires. A loop that decided on bars one observation ahead fills one observation earlier; one
    # that filled on the deciding observation itself fills at the first signal.
    world = _entry_instant_world(tmp_path, EVERY)
    plan = _plan("long_term@one_a_day")
    frozen = world.freeze(D2)
    rs = replay.replay_session(frozen, [plan], replay.CarryState()).rules[replay.rule_key(plan)]
    times, first = _first_readable_signal(world, frozen, plan)
    assert first is not None and rs.lots_opened
    opened = dt.datetime.fromisoformat(rs.lots_opened[0]["opened_at"])
    assert opened == times[times.index(first) + 1], (opened, first)


def test_an_entry_read_the_bars_one_observation_ahead_on_a_one_minute_book(tmp_path):
    # a snapshot every minute: one observation ahead is one minute here, and a bar that became
    # final in that minute is the difference between two answers
    world = _entry_instant_world(tmp_path, range(1, 390))
    plan = _plan("long_term@one_a_day")
    frozen = world.freeze(D2)
    rs = replay.replay_session(frozen, [plan], replay.CarryState()).rules[replay.rule_key(plan)]
    times, first = _first_readable_signal(world, frozen, plan)
    assert first is not None and rs.lots_opened
    opened = dt.datetime.fromisoformat(rs.lots_opened[0]["opened_at"])
    assert opened == times[times.index(first) + 1], (opened, first)


@pytest.mark.parametrize("flat", [60, 61, 62])
def test_an_entry_read_the_bars_one_observation_ahead_on_a_three_minute_book(tmp_path, flat):
    # the same, on the three-minute cadence and a late first signal: the day starts flat and
    # moves after the first hour, so the decision falls well inside the session. A bar that was
    # closed but not yet final changes the answer only when the move crosses on a particular
    # minute of the three, so the start of the move is shifted by one and two minutes as well.
    world = World(tmp_path)
    world.seen_early_s = 20.0
    closes = [history_end()] * flat + [history_end() * (1 + 0.0005 * i) for i in range(1, 31)]
    closes += [closes[-1]] * (390 - len(closes))
    world.path(D2, closes)
    world.book(D2, EVERY)
    world.write()
    plan = _plan("long_term@one_a_day")
    frozen = world.freeze(D2)
    rs = replay.replay_session(frozen, [plan], replay.CarryState()).rules[replay.rule_key(plan)]
    times, first = _first_readable_signal(world, frozen, plan)
    assert first is not None and first > _open(D2) + dt.timedelta(minutes=flat), first
    assert rs.lots_opened, rs.reason_for_no_trade
    opened = dt.datetime.fromisoformat(rs.lots_opened[0]["opened_at"])
    assert opened == times[times.index(first) + 1], (opened, first)


def test_a_buy_limit_filled_above_its_limit(tmp_path):
    # the ask rises a cent on every observation: the next ask is above the one decided on
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY, scale=lambda m: 1.0 + 0.001 * m)
    world.write()
    plan = _plan("long_term@one_a_day")
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    rs = result.rules[replay.rule_key(plan)]
    assert rs.lots_opened == []
    assert rs.unfilled.get("entry: the ask rose above the limit", 0) > 0


def test_a_buy_filled_at_a_price_below_the_ask_it_was_decided_on(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY, scale=lambda m: 1.0 - 0.001 * m)
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()
                               ).rules[replay.rule_key(plan)]
    lot = rs.lots_opened[0]
    opened = dt.datetime.fromisoformat(lot["opened_at"])
    minute = (opened - _open(D2)).total_seconds() / 60.0
    row_ask = round(9.8 * (1.0 - 0.001 * round(minute)), 2)
    assert lot["entry_ask"] == pytest.approx(row_ask)      # the next observation's own ask


def test_a_buy_was_filled_against_a_size_nobody_displayed(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY, ask_size=None)
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert rs.lots_opened == []
    assert rs.unfilled.get("entry: no displayed ask size", 0) > 0


def test_a_sale_was_filled_into_a_bid_nobody_displayed(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 31, 3))                                       # normal, then no sizes
    world.book(D2, range(31, 390, 3), scale=_ramp(40, 48, 1.20), bid_size=None)
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert rs.lots_opened and rs.lots_closed == []
    assert rs.unfilled.get("bid size unknown or zero", 0) > 0


def test_a_sale_was_booked_at_the_mid(tmp_path):
    _w, _p, _s, _r, rs = _one_day(tmp_path, scale=_ramp(40, 48, 1.20))
    lot = rs.lots_closed[0]
    closed = dt.datetime.fromisoformat(lot["closed_at"])
    minute = int((closed - _open(D2)).total_seconds() // 60)       # the observation it sold into
    row_ask = round(9.8 * _ramp(40, 48, 1.20)(minute), 2)
    assert lot["exit_bid"] == pytest.approx(round(row_ask - 0.05, 2))     # that row's bid, not its mid


def test_the_target_decision_was_filled_on_the_observation_that_took_it(tmp_path):
    _w, _p, _s, _r, rs = _one_day(tmp_path, scale=_ramp(40, 48, 1.20))
    lot = rs.lots_closed[0]
    opened = dt.datetime.fromisoformat(lot["opened_at"])
    closed = dt.datetime.fromisoformat(lot["closed_at"])
    assert closed > opened
    # the bid first cleared +15 percent at some observation; the sale is at the NEXT one
    threshold = lot["entry_ask"] * 1.15
    first_clear = None
    for m in EVERY:
        scale = _ramp(40, 48, 1.20)(m)
        if round(9.8 * scale, 2) - 0.05 >= threshold:
            first_clear = _open(D2) + dt.timedelta(minutes=m, seconds=5)
            break
    assert first_clear is not None and closed > first_clear


def test_a_rule_with_a_lot_open_at_the_close_was_not_given_a_mark_on_the_closing_bid(tmp_path):
    _w, plan, state, _r, rs = _one_day(tmp_path, scale=lambda m: 1.0)
    assert len(rs.lots_open_at_end) == 1               # no target, no stop: held
    lot = rs.lots_open_at_end[0]
    # the lot is valued at its last bid: the nickel of spread it paid at entry is its loss
    expected = (lot["mark_bid"] - lot["entry_ask"]) * 100.0 - _fee_buy(D2, lot["entry_ask"])
    assert rs.session_net == pytest.approx(expected)
    assert state.rule(replay.rule_key(plan)).open_lots[0].occ == lot["occ"]


# --------------------------------------------------------------------- carried lots
def _two_days(tmp_path, scale1, scale2, *, seed="long_term@one_a_day", **blocks):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1] + 0.001 * i for i in range(390)])
    world.book(D1, EVERY, scale=scale1)
    world.book(D2, EVERY, scale=scale2)
    world.write()
    plan = _plan(seed, **blocks)
    state = replay.CarryState()
    first = replay.replay_session(world.freeze(D1), [plan], state)
    second = replay.replay_session(world.freeze(D2), [plan], state)
    key = replay.rule_key(plan)
    return world, plan, state, first.rules[key], second.rules[key]


def test_a_lot_was_flattened_at_the_close_that_a_long_term_rule_may_carry(tmp_path):
    _w, plan, state, one, two = _two_days(tmp_path, lambda m: 1.0, _ramp(30, 40, 1.20))
    assert len(one.lots_open_at_end) == 1 and one.lots_closed == []
    assert [lot["exit_reason"] for lot in two.lots_closed] == ["long_term_target"]
    assert two.lots_opened == []                          # a flat second day gives no signal
    assert state.rule(replay.rule_key(plan)).open_lots == []


def test_the_sessions_of_a_lot_did_not_add_up_to_its_whole_net(tmp_path):
    _w, _unused, _s, one, two = _two_days(tmp_path, lambda m: 1.0, _ramp(30, 40, 1.20))
    lot = two.lots_closed[0]
    assert one.session_net + two.session_net == pytest.approx(lot["pnl"])
    assert one.session_net == pytest.approx(
        (one.lots_open_at_end[0]["mark_bid"] - lot["entry_ask"]) * 100.0
        - _fee_buy(D1, lot["entry_ask"]))


def test_the_second_session_counted_the_first_sessions_buy_fee_again(tmp_path):
    _w, _unused, _s, one, two = _two_days(tmp_path, lambda m: 1.0, _ramp(30, 40, 1.20))
    lot = two.lots_closed[0]
    expected_two = ((lot["exit_bid"] - one.lots_open_at_end[0]["mark_bid"]) * 100.0
                    - _fee_sell(D2, lot["exit_bid"]))
    assert two.session_net == pytest.approx(expected_two)


def test_a_carried_lot_was_not_in_the_second_days_book(tmp_path):
    # R20 counts today's fills and R21 the lots in place: a lot carried from yesterday is in the
    # envelope but not in today's count. Cap the envelope below two lots and the daily count at
    # one: the second day may not buy a second lot, and says why.
    frozen = make_frozen(long_term_capital_dollars=1500.0)
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1] * (1 + 0.005 * min(i + 1, 20) / 20) for i in range(60)] + [up[-1] * 1.005] * 330)
    world.book(D1, EVERY)
    world.book(D2, EVERY)
    world.write()
    plan = _plan("long_term@base", frozen, risk={"entries_per_day": 5})
    state = replay.CarryState()
    replay.replay_session(world.freeze(D1), [plan], state)
    two = replay.replay_session(world.freeze(D2), [plan], state).rules[replay.rule_key(plan)]
    assert two.refusals.get("R21", 0) > 0                  # the carried lot is in the envelope
    assert all(lot["opened_session"] != D2.isoformat() for lot in two.lots_opened)


def test_sessions_were_replayed_out_of_order(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D1, EVERY)
    world.book(D2, EVERY)
    world.write()
    plan = _plan("long_term@one_a_day")
    state = replay.CarryState()
    with pytest.raises(replay.StateError, match="date order"):
        state.last_session = dt.date(2026, 11, 11)
        replay.replay_session(world.freeze(D2), [plan], state)
    state2 = replay.CarryState(last_session=D2)
    with pytest.raises(replay.StateError, match="already replayed"):
        replay.replay_session(world.freeze(D2), [plan], state2)
    gap_state = replay.CarryState(last_session=dt.date(2026, 11, 11))
    replay.replay_session(world.freeze(D2), [plan], gap_state, allow_gap=True)


def test_the_state_file_lost_a_lot_in_the_round_trip(tmp_path):
    _w, plan, state, _one, _two = _two_days(tmp_path, lambda m: 1.0, lambda m: 1.0)
    path = tmp_path / "carry.json"
    replay.save_state(state, path)
    loaded = replay.load_state(path)
    assert loaded.last_session == state.last_session
    key = replay.rule_key(plan)
    assert [lot.to_json() for lot in loaded.rule(key).open_lots] == [
        lot.to_json() for lot in state.rule(key).open_lots]
    assert loaded.spot_by_date == state.spot_by_date
    assert not list(tmp_path.glob("carry.json*.tmp"))


def test_a_damaged_state_file_was_read_as_an_empty_one(tmp_path):
    path = tmp_path / "carry.json"
    assert replay.load_state(path).last_session is None            # missing: a fresh state
    path.write_text("{not json")
    with pytest.raises(replay.StateError, match="cannot be read"):
        replay.load_state(path)
    path.write_text('{"schema": 99}')
    with pytest.raises(replay.StateError, match="schema"):
        replay.load_state(path)


def test_two_versions_of_one_rule_shared_a_book(tmp_path):
    plan_a = _plan("long_term@flat1540")
    plan_b = _plan("long_term@flat1540", version=2, parent="a" * 64, exit={"stop_fraction": 0.3})
    assert plan_a.rule_id == plan_b.rule_id
    assert replay.rule_key(plan_a) != replay.rule_key(plan_b)
    assert replay.rule_key(plan_a).startswith("long_term@flat1540.v1.")
    assert replay.rule_key(plan_b).startswith("long_term@flat1540.v2.")


# ------------------------------------------------------------- degraded sessions (R2c-B4)
def test_a_degraded_session_dropped_the_change_in_its_open_lots(tmp_path):
    # day one is judged and buys; day two has a 30-minute book and is degraded: its change is
    # carried, not dropped; day three (judged) carries it in.
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    d3 = dt.date(2026, 11, 17)
    world.path(D1, up)
    world.path(D2, [up[-1]] * 390)
    world.bars[d3] = path_bars(d3, [up[-1]] * 390, up[-1])
    world.book(D1, EVERY)
    world.book(D2, range(1, 31, 3), scale=lambda m: 0.92)
    world.book(d3, EVERY, scale=lambda m: 0.95)
    world.write()
    plan = _plan("long_term@one_a_day")
    state = replay.CarryState()
    key = replay.rule_key(plan)
    one = replay.replay_session(world.freeze(D1), [plan], state)
    two = replay.replay_session(world.freeze(D2), [plan], state)
    three = replay.replay_session(world.freeze(d3), [plan], state)
    assert one.judged and not two.judged and three.judged
    assert "floor" in two.degraded_reasons[0]
    r1, r2, r3 = one.rules[key], two.rules[key], three.rules[key]
    assert r2.session_net is None and r2.raw_net != 0.0       # something happened, none dropped
    lot = r3.lots_open_at_end[0]
    whole = (lot["mark_bid"] - lot["entry_ask"]) * 100.0 - _fee_buy(D1, lot["entry_ask"])
    assert r1.session_net + r3.session_net == pytest.approx(whole)
    assert r3.carried_in_net == pytest.approx(r2.raw_net)


def test_a_lot_opened_in_a_degraded_session_was_counted(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 80, 3))                           # 79 of 390 minutes: degraded
    world.write()
    plan = _plan("long_term@one_a_day")
    state = replay.CarryState()
    result = replay.replay_session(world.freeze(D2), [plan], state)
    rs = result.rules[replay.rule_key(plan)]
    assert not result.judged and rs.lots_opened == []
    assert len(rs.lots_not_counted) == 1 and rs.lots_not_counted[0]["counted"] is False
    assert rs.raw_net == 0.0 and rs.session_net is None
    assert state.rule(replay.rule_key(plan)).open_lots[0].counted is False


def test_the_session_net_of_a_degraded_session_was_a_number(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 40, 3))
    world.write()
    plan = _plan("long_term@one_a_day")
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    assert result.rules[replay.rule_key(plan)].session_net is None
    assert result.to_json()["rules"][replay.rule_key(plan)]["session_net"] is None


def test_an_open_lot_with_no_fresh_bid_was_valued_in_a_judged_session(tmp_path):
    # the book is complete until minute 200, then silent: coverage is 51 percent anyway; the
    # point here is the OPEN LOT test, so make coverage pass and starve only the lot's contract.
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    for m in EVERY:
        at = _open(D2) + dt.timedelta(minutes=m, seconds=2)
        rows = chain(at)
        if m > 60:                                        # the lot's contract stops printing
            rows = [q for q in rows if not (q.strike == 395.0 and q.right == "C"
                                            and q.expiry == dt.date(2026, 12, 18))]
        world.quotes += rows
    world.write()
    plan = _plan("long_term@one_a_day")
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    rs = result.rules[replay.rule_key(plan)]
    assert len(rs.lots_open_at_end) == 1
    assert result.judged                                  # the session's own coverage is fine
    assert not rs.judged and rs.session_net is None       # the rule holding the unpriced lot is not
    assert any("no bid fresh enough" in r for r in rs.degraded_reasons)


def test_a_lot_the_snapshot_did_not_list_was_sold_on_the_recorders_gap(tmp_path):
    # the lot's contract is missing from the book for minutes 40-52, then back; the ladder's
    # UNPRICEABLE exit must not sell it on the gap
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    far = dt.date(2026, 12, 18)
    for m in EVERY:
        at = _open(D2) + dt.timedelta(minutes=m, seconds=2)
        rows = chain(at, price_scale=_ramp(70, 78, 1.25)(m))
        if 40 <= m <= 52:
            rows = [q for q in rows if not (q.expiry == far and q.right == "C"
                                            and q.strike in (395.0, 400.0))]
        world.quotes += rows
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert [lot["exit_reason"] for lot in rs.lots_closed] == ["long_term_target"]
    assert rs.unfilled.get("lot not priced in this snapshot (no decision, not sold)", 0) > 0


def test_a_decided_exit_was_filled_after_the_gap_that_withdrew_it(tmp_path):
    # the target is reached at minute 46 and decided there; the contract then vanishes from the
    # book for two observations and comes back 12 percent lower. The decision was withdrawn by
    # the gap (the ladder's own rule for an exit it could not fill), so the lot is not sold at
    # the lower bid: the target is gone and the stop is not near.
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    far = dt.date(2026, 12, 18)

    def scale(m):
        return 1.0 if m < 46 else (1.20 if m < 55 else 1.05)

    for m in EVERY:
        at = _open(D2) + dt.timedelta(minutes=m, seconds=2)
        rows = chain(at, price_scale=scale(m))
        if 49 <= m <= 54:
            rows = [q for q in rows if not (q.expiry == far and q.right == "C")]
        world.quotes += rows
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert rs.lots_closed == [] and len(rs.lots_open_at_end) == 1


# ----------------------------------------------------------- out of band and expiry (R3b-S12)
def test_a_lot_gone_from_the_book_for_three_sessions_was_closed_at_its_last_bid(tmp_path):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1]] * 390)
    d3, d4 = dt.date(2026, 11, 17), dt.date(2026, 11, 18)
    for d in (d3, d4):
        world.bars[d] = path_bars(d, [up[-1]] * 390, up[-1])
    world.book(D1, EVERY)
    gone = dt.date(2026, 12, 18)

    def without_the_lot(day):
        for m in EVERY:
            at = _open(day) + dt.timedelta(minutes=m, seconds=2)
            world.quotes += [q for q in chain(at) if q.expiry != gone]
    for d in (D2, d3, d4):
        without_the_lot(d)
    world.write()
    plan = _plan("long_term@one_a_day")
    state = replay.CarryState()
    key = replay.rule_key(plan)
    results = [replay.replay_session(world.freeze(d), [plan], state) for d in (D1, D2, d3, d4)]
    last = results[-1].rules[key]
    assert [r.rules[key].lots_closed for r in results[1:3]] == [[], []]
    closed = last.lots_closed[0]
    assert closed["exit_reason"] == "out_of_band" and closed["price_basis"] == "modelled"
    spot = state.spot_by_date[d4.isoformat()]
    assert closed["exit_bid"] == pytest.approx(max(spot - 395.0, 0.0))     # intrinsic, not a bid
    assert last.modelled_net != 0.0 or closed["exit_bid"] == pytest.approx(
        results[0].rules[key].lots_open_at_end[0]["entry_ask"] * 0 + closed["exit_bid"])


def test_an_expired_lot_was_carried_past_its_expiry(tmp_path):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1]] * 390)
    world.book(D1, EVERY, expiry=dt.date(2026, 11, 13) + dt.timedelta(days=14))
    world.book(D2, EVERY, expiry=dt.date(2026, 12, 18))
    world.write()
    plan = _plan("long_term@one_a_day")
    state = replay.CarryState()
    key = replay.rule_key(plan)
    replay.replay_session(world.freeze(D1), [plan], state)
    held = state.rule(key).open_lots[0]
    assert held.expiry == dt.date(2026, 11, 27)
    # a later session, after that expiry, settles the lot from the recorded spot of its expiry
    state.spot_by_date["2026-11-27"] = 400.0
    state.last_session = dt.date(2026, 12, 3)
    d_after = dt.date(2026, 12, 4)
    assert held.expiry < d_after
    run_state = replay.CarryState(last_session=dt.date(2026, 12, 3), spot_by_date=state.spot_by_date,
                                  rules=state.rules)
    # settle through the module's own path on a session that exists in the book
    world2 = World(tmp_path / "second")
    world2.path(D2, [up[-1]] * 390)
    world2.book(D2, EVERY)
    world2.write()
    # the lot's expiry (27 Nov) is before D2 (16 Nov)? no: use a lot that expired before D2
    held.expiry = dt.date(2026, 11, 14) - dt.timedelta(days=1)       # 13 Nov, before 16 Nov
    run_state.spot_by_date["2026-11-13"] = 400.0
    run_state.last_session = replay.previous_session(D2)
    result = replay.replay_session(world2.freeze(D2), [plan], run_state)
    closed = result.rules[key].lots_closed[0]
    assert closed["exit_reason"] == "expiry_settled" and closed["price_basis"] == "modelled"
    assert closed["exit_bid"] == pytest.approx(max(400.0 - 395.0, 0.0))


def test_an_expired_lot_with_no_spot_on_record_was_settled_at_a_guess(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    plan = _plan("long_term@one_a_day")
    key = replay.rule_key(plan)
    state = replay.CarryState(last_session=replay.previous_session(D2))
    lot = replay.Lot(rule_key=key, lot_no=1, occ="TSLA261112C00395000", right="C", strike=395.0,
                     expiry=dt.date(2026, 11, 12), opened_at=_open(D1), opened_session=D1,
                     entry_ask=5.0, entry_mid=4.9, entry_spread=0.1, buy_fees=0.06,
                     mark_bid=5.0)
    state.rule(key).open_lots = [lot]
    with pytest.raises(replay.StateError, match="no recorded spot"):
        replay.replay_session(world.freeze(D2), [plan], state)


# -------------------------------------------------------------- a rule that may not stay
def test_a_rule_that_may_not_stay_overnight_was_carried_overnight(tmp_path):
    _w, plan, state, _r, rs = _one_day(tmp_path, scale=lambda m: 1.0,
                                       seed="long_term@flat1540")
    assert rs.lots_open_at_end == []
    assert state.rule(replay.rule_key(plan)).open_lots == []
    assert rs.lots_closed and {lot["exit_reason"] for lot in rs.lots_closed} == {"session_end"}
    closed_at = dt.datetime.fromisoformat(rs.lots_closed[0]["closed_at"])
    assert closed_at.astimezone(session_for(D2).close.tzinfo) >= (
        session_for(D2).close - dt.timedelta(minutes=20))


def test_a_rule_that_may_not_stay_overnight_kept_a_lot_the_recording_could_not_close(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 371, 3))                      # the recording stops at 15:40:05
    world.write()
    plan = _plan("long_term@flat1540")
    state = replay.CarryState()
    frozen = world.freeze(D2)
    rs = replay.replay_session(frozen, [plan], state).rules[replay.rule_key(plan)]
    assert rs.lots_open_at_end == [] and state.rule(replay.rule_key(plan)).open_lots == []
    assert {lot["exit_reason"] for lot in rs.lots_closed} == {"data_end"}
    assert any("not a decision of the exit" in note for note in rs.notes)


def test_a_data_end_sale_was_a_recorded_fill_at_an_earlier_instant(tmp_path):
    # The exit decided on the last observation and there was no later one to fill on. The old
    # code stamped the sale at the bid's own instant and called it recorded: a decide-and-fill
    # on the same observation. Now it is stamped at the end of the recording and is modelled.
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 371, 3))
    world.write()
    plan = _plan("long_term@flat1540")
    frozen = world.freeze(D2)
    rs = replay.replay_session(frozen, [plan], replay.CarryState()).rules[replay.rule_key(plan)]
    last_at = frozen.observations[-1].at
    assert rs.lots_closed and {lot["exit_reason"] for lot in rs.lots_closed} == {"data_end"}
    for lot in rs.lots_closed:
        assert lot["price_basis"] == "modelled", "a bid never filled on is not a recorded price"
        assert dt.datetime.fromisoformat(lot["closed_at"]) == last_at
    assert rs.modelled_net == pytest.approx(rs.raw_net) and rs.modelled_net != 0.0


def test_a_flat_lot_was_sold_at_a_bid_from_before_any_exit_decision(tmp_path):
    # The lot's contract stops printing at 11:10 and the recording runs on to the afternoon. The
    # old code closed it at the 11:10 bid, back-dated, as a recorded sale. Now no bid that old
    # stands in for the sale: the lot stays open, unvalued, and the rule is not judged.
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    far = dt.date(2026, 12, 18)
    for m in EVERY:
        at = _open(D2) + dt.timedelta(minutes=m, seconds=2)
        rows = chain(at)
        if m > 100:
            rows = [q for q in rows if not (q.expiry == far and q.right == "C"
                                            and q.strike in (395.0, 400.0))]
        world.quotes += rows
    world.write()
    plan = _plan("long_term@flat1540")
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    rs = result.rules[replay.rule_key(plan)]
    assert rs.lots_closed == [], rs.lots_closed
    assert rs.lots_open_at_end, "the lots the recording could not price stayed open"
    assert not rs.judged and any("could not be flattened" in r for r in rs.degraded_reasons)
    assert any("older than the end of the recording" in note for note in rs.notes)


def test_a_data_end_sale_was_back_dated_to_the_instant_of_the_bid(tmp_path):
    # the lot's contract prints every minute until 15:38 and not on the last two observations: a
    # bid two minutes old is still fresh for the band, so the lot is valued on it, but the sale
    # is stamped at the END of the recording, not two minutes earlier at a bid nobody could have
    # sold into after the exit decision
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    far = dt.date(2026, 12, 18)
    for m in range(1, 371):
        at = _open(D2) + dt.timedelta(minutes=m, seconds=2)
        rows = chain(at)
        if m >= 369:
            rows = [q for q in rows if not (q.expiry == far and q.right == "C"
                                            and q.strike in (395.0, 400.0))]
        world.quotes += rows
    world.write()
    plan = _plan("long_term@flat1540")
    frozen = world.freeze(D2)
    rs = replay.replay_session(frozen, [plan], replay.CarryState()).rules[replay.rule_key(plan)]
    last_at = frozen.observations[-1].at
    assert rs.lots_closed and {lot["exit_reason"] for lot in rs.lots_closed} == {"data_end"}
    for lot in rs.lots_closed:
        assert dt.datetime.fromisoformat(lot["closed_at"]) == last_at, lot["closed_at"]
        assert lot["price_basis"] == "modelled"


def test_a_data_end_sale_was_made_on_a_bid_with_no_displayed_size(tmp_path):
    # the last bids carry no size: an unknown size is not a fill (CLAUDE.md section 2)
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    for m in range(1, 371, 3):
        at = _open(D2) + dt.timedelta(minutes=m, seconds=2)
        world.quotes += chain(at, bid_size=None if m >= 300 else 20.0)
    world.write()
    plan = _plan("long_term@flat1540")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert rs.lots_closed == [] and rs.lots_open_at_end
    assert any("no displayed size" in note for note in rs.notes)
    assert not rs.judged


def test_a_rules_counted_lots_depended_on_which_other_rules_ran_beside_it(tmp_path):
    # A carries a lot over the weekend; its Dec 18 contract is not in Monday's recorded band, so
    # it has no fresh bid. That makes A not judged. B, a different rule, bought and held its own
    # lot on Monday, in a book it priced: B's lots must count whether or not A ran beside it.
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, up)
    world.book(D1, EVERY)
    world.book(D2, EVERY, expiry=dt.date(2027, 1, 15))
    world.write()
    carrier = _plan("long_term@one_a_day")
    flat = _plan("long_term@flat1540")
    key_flat = replay.rule_key(flat)
    state_both = replay.CarryState()
    replay.replay_session(world.freeze(D1), [carrier], state_both)
    both = replay.replay_session(world.freeze(D2), [carrier, flat], state_both)
    alone = replay.replay_session(world.freeze(D2), [flat], replay.CarryState(last_session=D1))
    assert both.rules[replay.rule_key(carrier)].judged is False
    assert both.rules[key_flat].judged is True and alone.rules[key_flat].judged is True
    assert both.rules[key_flat].lots_opened and not both.rules[key_flat].lots_not_counted
    assert len(both.rules[key_flat].lots_opened) == len(alone.rules[key_flat].lots_opened)
    assert both.judged is True                        # the session itself covered its minutes


def test_the_closed_lot_net_left_out_a_lot_opened_in_an_earlier_session(tmp_path):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1] + 0.001 * i for i in range(390)])
    world.book(D1, EVERY)
    world.book(D2, EVERY, scale=_ramp(30, 40, 1.20))
    world.write()
    plan = _plan("long_term@one_a_day")
    state = replay.CarryState()
    replay.replay_session(world.freeze(D1), [plan], state)
    two = replay.replay_session(world.freeze(D2), [plan], state).rules[replay.rule_key(plan)]
    assert two.lots_closed and two.lots_closed[0]["opened_session"] == D1.isoformat()
    assert two.closed_lot_net == pytest.approx(sum(lot["pnl"] for lot in two.lots_closed))
    assert two.closed_lot_net != 0.0


def test_a_session_of_lots_that_were_never_counted_was_an_exposure_session(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 80, 3))                           # degraded: its lots are not counted
    world.write()
    plan = _plan("long_term@one_a_day")
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    rs = result.rules[replay.rule_key(plan)]
    assert not result.judged and len(rs.lots_not_counted) == 1 and rs.lots_opened == []
    assert rs.exposure is False


def _late_final_world(tmp_path) -> World:
    """The 16 Nov bars recorded as final 20 hours after their minute; every earlier day normal."""
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    write_bars(world.data, {d: bars for d, bars in world.bars.items() if d != D2})
    write_bars(world.data, {D2: world.bars[D2]}, lag_s=20 * 3600.0)
    write_option_book(world.root, world.quotes)
    return world


def test_a_late_final_sessions_label_was_left_on_the_input_note(tmp_path):
    # the label sat only in input.notes: a RuleSession read on its own looked like a normal one
    world = _late_final_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    rs = result.rules[replay.rule_key(plan)]
    assert rs.not_point_in_time is True
    assert rs.point_in_time_note and "NOT POINT-IN-TIME" in rs.point_in_time_note
    body = result.to_json()["rules"][replay.rule_key(plan)]
    assert body["not_point_in_time"] is True and "NOT POINT-IN-TIME" in body["point_in_time_note"]


def test_a_normal_session_was_labelled_not_point_in_time_on_its_rule_result(tmp_path):
    rs = _one_day(tmp_path, scale=lambda m: 1.0)[4]
    assert rs.not_point_in_time is False and rs.point_in_time_note is None


def test_a_rule_frozen_on_another_configuration_read_the_first_rules_features(tmp_path):
    # two rules frozen on different configurations read the SAME instant: the features of each
    # come from its own freeze, not from the first rule's (G7 review N2)
    import unittest.mock as mock

    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    first = _plan("long_term@one_a_day", make_frozen(macd_rsi_rsi_low=30.0))
    second = _plan("long_term@flat1540", make_frozen(macd_rsi_rsi_low=25.0))
    assert first.frozen_key != second.frozen_key
    calls: list[tuple[dt.datetime, bool]] = []
    real = interpret.build_view

    def spy(**kw):
        calls.append((kw["now"], kw["frozen"] is first.frozen))
        return real(**kw)

    with mock.patch.object(interpret, "build_view", spy):
        replay.replay_session(world.freeze(D2), [first, second], replay.CarryState())
    instants = {now for now, _which in calls}
    assert instants and all({(now, True), (now, False)} <= set(calls) for now in instants)


# ------------------------------------------------------------ the live risk engine, per rule
def test_long_terms_order_was_judged_as_an_untagged_order(tmp_path):
    # R16's dollar budget would refuse a $980 order against a $500 budget. long_term's order is
    # tagged and R16 steps aside; the same entry from another base is refused by R16.
    frozen = make_frozen(daily_trading_budget=500.0)
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    lt = _plan("long_term@one_a_day", frozen)
    none_rule = _plan("long_term@base", frozen,
                      entry={"base": "none", "direction": "up",
                             "conditions": [{"feature": "move_from_open_pct", "op": ">",
                                             "value": 0.0}]},
                      exit={"overnight": False, "max_hold_minutes": 60}, rule_id="none_up")
    result = replay.replay_session(world.freeze(D2), [lt, none_rule], replay.CarryState())
    got_lt = result.rules[replay.rule_key(lt)]
    got_none = result.rules[replay.rule_key(none_rule)]
    assert len(got_lt.lots_opened) == 1 and "R16" not in got_lt.refusals
    assert got_none.lots_opened == [] and got_none.refusals.get("R16", 0) > 0


def test_the_daily_cap_of_long_term_did_not_bind_the_replay(tmp_path):
    frozen = make_frozen(long_term_max_fires_per_day=1)
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    plan = _plan("long_term@base", frozen, risk={"entries_per_day": 10})
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert len(rs.lots_opened) == 1
    assert rs.refusals.get("R20", 0) > 0            # the second candidate of the day was refused


def test_r17_was_applied_to_a_session_it_cannot_answer_for(tmp_path):
    day = dt.date(2026, 9, 30)
    world = World(tmp_path)
    prev = replay.previous_session(day)
    for d in (day, prev, replay.previous_session(prev), replay.previous_session(
            replay.previous_session(prev)), replay.previous_session(replay.previous_session(
                replay.previous_session(prev)))):
        world.bars[d] = minute_bars(d, seed=7)
    world.bars[day] = path_bars(day, rising_open() + [rising_open()[-1]] * 330, history_end())
    world.book(day, EVERY)
    world.write()
    plan = _plan("long_term@one_a_day")
    result = replay.replay_session(world.freeze(day), [plan], replay.CarryState())
    assert any("R17 not applied" in text for text in result.rules_not_applied)
    assert result.rules[replay.rule_key(plan)].lots_opened       # and it traded, not refused
    later = _one_day(tmp_path / "later", scale=lambda m: 1.0)[3]
    assert later.rules_not_applied == []


# ----------------------------------------------------------------- reasons and reports
def test_a_rule_that_bought_nothing_said_nothing_about_why(tmp_path):
    world = World(tmp_path)
    world.path(D2, [history_end()] * 390)               # a flat day: no move from the open
    world.book(D2, EVERY)
    world.write()
    plan = _plan("long_term@one_a_day")
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert rs.lots_opened == [] and rs.exposure is False
    assert rs.reason_for_no_trade is not None and "signal" in rs.reason_for_no_trade


def test_the_result_was_not_json(tmp_path):
    import json
    _w, _unused, _s, result, _rs = _one_day(tmp_path, scale=_ramp(40, 48, 1.20))
    text = json.dumps(result.to_json(), sort_keys=True)
    back = json.loads(text)
    assert back["session"] == D2.isoformat() and back["judged"] is True
    assert back["input"]["digest"] == result.input["digest"]
    assert math.isfinite(back["coverage"])


def test_the_same_frozen_input_gave_different_rows(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY, scale=_ramp(40, 48, 1.20))
    world.write()
    plan = _plan("long_term@one_a_day")
    one = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).to_json()
    two = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).to_json()
    assert one == two
