"""LONG-TERM-STOP-COUNT (24 Nov 2026): no new ``long_term`` entry (any contract, any side) for ``long_term_pause_after_stop_min`` trading
minutes after the latest ``long_term_stop``, same session only. Every test is named after the mistake it prevents.

The pause is the narrowed form of the register's "15 minutes after any exit" (its own section 11 says that is net negative): a STOP only,
not a target, a floor sale, a same-day sale or a hand Sell. It sits in the same gate as the stop count (``Engine._long_term_stop_hold``),
and 0 is off. The research brief measured that the pause mostly DELAYS an entry (7 to 34 minutes) and on 24 Nov would have removed
lot 106; these tests prove the mechanism, not that it helps.
"""
from __future__ import annotations

import datetime as dt
import logging
from types import SimpleNamespace

import pytest

import tbot.storage.roundtrips as roundtrips
from tbot.app import _seed_long_term_stops
from tbot.engine import _is_routine_cycle_note
from tbot.market_calendar import ET
from tbot.paper_trading.risk import long_term_exits as lte
from tests.test_long_term_profit_floor_rebuy import at, occ_of
from tests.test_long_term_stop_count import (
    HALT_STEM,
    LOW,
    PAUSE_STEM,
    desk_with_lots,
    halted,
    stops_today,
)

COUNT = "long_term_max_stops_per_day"
PAUSE = "long_term_pause_after_stop_min"
STOP = lte.LongTermExitReason.STOP


def paused(errors) -> list[str]:
    return [e for e in errors if e.startswith(PAUSE_STEM)]


def stop_lot(desk, strike: float, when: dt.datetime) -> None:
    """The engine's own writer, for a lot of ``strike`` that is flat after the sale."""
    flat = SimpleNamespace(occ_symbol=occ_of(strike), opened_at=at(9, 59), is_open=False)
    assert desk.eng._note_long_term_stop(STOP, flat, when) is True


def test_a_long_term_buy_was_made_five_minutes_after_a_stop():
    """A lot is stopped at 10:05; a neighbouring strike proposed in the SAME cycle is refused with a routine note (exits run before
    entries), so is the cycle at 10:19, and at 15 trading minutes (10:20:30) the entry goes out."""
    desk = desk_with_lots((400.0,), **{PAUSE: 15.0})
    result = desk.tick(at(10, 5), LOW)
    assert result.sold == [occ_of(400.0)] and stops_today(desk) == 1, (result.sold, result.errors)
    notes = paused(result.errors)
    assert notes and all(_is_routine_cycle_note(e) for e in notes), result.errors
    assert "0 trading minutes ago" in notes[0] and "until 15 trading minutes have passed" in notes[0], notes
    assert result.bought == [] and not result.priced_candidates, "a paused candidate is dropped before it is priced"
    inside = desk.tick(at(10, 19), 1.0)
    assert inside.bought == [] and paused(inside.errors), inside.errors
    assert "14 trading minutes ago" in paused(inside.errors)[0], inside.errors
    free = desk.tick(at(10, 20, 30), 1.0)
    assert len(free.bought) == 1 and not paused(free.errors), (free.bought, free.errors)


def test_the_pause_ended_a_minute_late():
    """The pause is `minutes < pause`: at exactly 15 trading minutes the day is free again."""
    desk = desk_with_lots((400.0,), **{PAUSE: 15.0})
    stop_lot(desk, 405.0, at(10, 5))
    assert desk.eng._long_term_stop_hold(at(10, 19, 59)) is not None
    assert desk.eng._long_term_stop_hold(at(10, 20)) is None


def test_the_pause_ran_while_it_was_off():
    """0 is off, and a configuration without the key is off, whatever stops the memory holds."""
    for extra in ({PAUSE: 0.0}, {}):
        desk = desk_with_lots((400.0,), **extra)
        if not extra:
            desk.eng.config = {k: v for k, v in desk.eng.config.items() if k not in (COUNT, PAUSE)}
        stop_lot(desk, 405.0, at(10, 5))
        assert desk.eng._long_term_stop_hold(at(10, 6)) is None, extra


def test_a_stop_pause_did_not_start_from_the_latest_stop():
    """Two stops: the pause runs from the LATER one (as the floor pause does)."""
    desk = desk_with_lots((400.0,), **{PAUSE: 15.0})
    stop_lot(desk, 405.0, at(10, 5))
    stop_lot(desk, 410.0, at(10, 12))
    assert desk.eng._long_term_stop_hold(at(10, 26)) is not None
    assert desk.eng._long_term_stop_hold(at(10, 27, 30)) is None


def test_the_pause_after_a_stop_reached_into_the_next_session():
    """Same session only: a stop two trading minutes before the bell does not pause the next morning's first minutes."""
    desk = desk_with_lots((400.0,), **{PAUSE: 60.0})
    stop_lot(desk, 405.0, at(15, 58))
    assert desk.eng._long_term_stop_hold(at(15, 59)) is not None, "the premise: inside the session the pause binds"
    next_day = at(9, 31) + dt.timedelta(days=1)
    assert desk.eng._long_term_stop_hold(next_day) is None, "a night is not a thesis restarted"


def test_a_half_day_stop_paused_the_next_morning():
    """Fri 27 Nov 2026 closes at 13:00: a stop at 12:55 with a 60-minute pause binds to the bell and not into Monday."""
    friday = dt.datetime(2026, 11, 27, 12, 55, tzinfo=ET)
    monday = dt.datetime(2026, 11, 30, 9, 31, tzinfo=ET)
    desk = desk_with_lots((400.0,), **{PAUSE: 60.0})
    flat = SimpleNamespace(occ_symbol=occ_of(405.0), opened_at=friday - dt.timedelta(minutes=30), is_open=False)
    assert desk.eng._note_long_term_stop(STOP, flat, friday) is True
    assert desk.eng._long_term_stop_hold(friday + dt.timedelta(minutes=2)) is not None
    assert desk.eng._long_term_stop_hold(monday) is None


@pytest.mark.parametrize("reason", [lte.LongTermExitReason.TARGET, lte.LongTermExitReason.PROFIT_FLOOR,
                                    lte.LongTermExitReason.SESSION_END, "operator_manual"])
def test_a_pause_after_a_stop_was_cut_by_a_target_sale(reason):
    """Only a stop starts the pause, and nothing else moves it: a target sale, a floor sale, the same-day sale or a hand Sell after
    the stop neither extends the pause nor starts one of its own."""
    desk = desk_with_lots((400.0,), **{PAUSE: 15.0})
    stop_lot(desk, 405.0, at(10, 5))
    flat = SimpleNamespace(occ_symbol=occ_of(410.0), opened_at=at(9, 59), is_open=False)
    assert desk.eng._note_long_term_stop(reason, flat, at(10, 12)) is False
    assert desk.eng._long_term_stop_hold(at(10, 19)) is not None
    assert desk.eng._long_term_stop_hold(at(10, 21)) is None, "a later non-stop sale extended the pause"
    quiet = desk_with_lots((400.0,), **{PAUSE: 15.0})
    assert quiet.eng._note_long_term_stop(reason, flat, at(10, 12)) is False
    assert quiet.eng._long_term_stop_hold(at(10, 13)) is None, "a non-stop sale started a pause"


def test_the_pause_and_the_floor_pause_disagreed_about_who_refused():
    """Both pauses stand (a stop at 10:05, a floor sale at 10:10, 15 minutes each): the candidate is refused ONCE per cycle, by the
    first gate that fires, and the LATER end governs: free at 10:25, not at 10:20."""
    desk = desk_with_lots((400.0,), **{PAUSE: 15.0})
    stop_lot(desk, 405.0, at(10, 5))
    desk.eng._profit_floor_sales[occ_of(410.0)] = at(10, 10)

    def refusals(result):
        return [e for e in result.errors if e.startswith((PAUSE_STEM, HALT_STEM, "long_term: paused, a lot was sold by the profit floor"))]

    both = desk.tick(at(10, 12), 1.0)
    assert both.bought == [] and len(refusals(both)) == 1, both.errors
    only_floor = desk.tick(at(10, 22), 1.0)
    assert only_floor.bought == [] and len(refusals(only_floor)) == 1 and not paused(only_floor.errors), only_floor.errors
    free = desk.tick(at(10, 26), 1.0)
    assert len(free.bought) == 1 and not refusals(free), (free.bought, free.errors)


def test_the_stop_count_and_the_pause_both_spoke():
    """When both keys bind, the day's halt is the one said (the stronger restraint), and once: no second note for the pause."""
    desk = desk_with_lots((400.0,), **{COUNT: 1, PAUSE: 15.0})
    result = desk.tick(at(10, 5), LOW)
    assert len(halted(result.errors)) == 1 and not paused(result.errors), result.errors
    held = desk.eng._long_term_stop_hold(at(10, 6))
    assert held is not None and held[0] == "count"


def test_a_restart_forgot_the_last_stop(monkeypatch):
    """The pause continues across a restart: the seed gives the latest stop of the day back from the ledger's close time."""
    trips = [SimpleNamespace(occ_symbol=occ_of(405.0), why_sold={"reason": "long_term_stop"}, closed_at=at(10, 5),
                             opened_at=at(9, 40), entry_price=7.6, exit_price=6.0)]
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (trips, None))
    desk = desk_with_lots((400.0,), **{PAUSE: 15.0})
    assert desk.eng._long_term_stop_hold(at(10, 10)) is None, "premise: a fresh process"
    _seed_long_term_stops(desk.eng, object(), now=at(10, 10))
    held = desk.eng._long_term_stop_hold(at(10, 10))
    assert held is not None and held[0] == "pause", held
    assert "5 trading minutes ago" in held[1], held
    assert desk.eng._long_term_stop_hold(at(10, 21)) is None


def test_a_stop_pause_was_read_from_a_bad_row_as_no_pause(caplog):
    """The reader, handed a hand-built mapping with a bad value (no real door delivers one), reads the tight value (15): the pause
    binds, with one ERROR. A backstop only; the real doors leave the default 0 = OFF."""
    desk = desk_with_lots((400.0,), **{PAUSE: float("nan")})
    stop_lot(desk, 405.0, at(10, 5))
    with caplog.at_level(logging.ERROR):
        held = desk.eng._long_term_stop_hold(at(10, 8))
    assert held is not None and held[0] == "pause", held
    assert any(PAUSE in r.getMessage() for r in caplog.records)
