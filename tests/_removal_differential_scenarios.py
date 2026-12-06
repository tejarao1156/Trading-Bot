"""The scenarios of the removal's differential test (see ``tests/_removal_differential_support.py`` for the helper and what a scenario returns).

Each scenario is a function of a scratch folder that builds one world, drives it through real ticks on a fake clock and returns ``collect(world)``.
The golden (``tests/fixtures/removal_differential_golden.json``) holds what each returned on an export of ``34d2eecf``; every later group must
give the same values for ``long_term``'s rows.

In every scenario no order is sent for a name that is not ``long_term`` (a shadow strategy sends none: its tier holds the order; the news path
and the desk clear no bar), except the scenarios of the untagged lots, which hold lots opened elsewhere (their exits are the shared ladder's).
"""
from __future__ import annotations

import datetime as dt
import pathlib
from collections.abc import Callable

from tests._removal_differential_support import (
    HALF_DAY,
    NORMAL_DAY,
    at,
    build_world,
    collect,
    cycle,
    expiry_for,
    occ_for,
    patched_engine_time,
)

DAY = NORMAL_DAY


def lot_of(world):
    """The one open position's contract and its price paid per share."""
    positions = list(world.engine.portfolio.open_positions)
    return (positions[0].occ_symbol, positions[0].avg_cost) if positions else (None, None)


def _bought(world, **kwargs):
    """Cycle at 10:00 (the tape is up, the buy is made); returns the lot ``(occ, paid)``."""
    cycle(world, at(DAY, 10, 0), **kwargs)
    return lot_of(world)


def s_buy_then_target(tmp: pathlib.Path) -> dict:
    """A buy off a fresh entry read, the floor arms at +10%, the target sells at +15%. The drive and MACD/RSI propose beside it."""
    w = build_world(tmp)
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 5), bids={occ: round(paid * 1.105, 2)})
            cycle(w, at(DAY, 10, 6), bids={occ: round(paid * 1.16, 2)})
            cycle(w, at(DAY, 10, 8))
    return collect(w)


def s_second_reading_stop(tmp: pathlib.Path) -> dict:
    """-11% at one reading holds; the second reading in a row sells it (the live stop rule)."""
    w = build_world(tmp)
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 0.89, 2)})
            cycle(w, at(DAY, 10, 2), bids={occ: round(paid * 0.89, 2)})
            cycle(w, at(DAY, 10, 3))
    return collect(w)


def s_hard_stop(tmp: pathlib.Path) -> dict:
    """-16% sells at the first reading (the hard line)."""
    w = build_world(tmp)
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 0.84, 2)})
    return collect(w)


def s_stop_reading_reset(tmp: pathlib.Path) -> dict:
    """-11%, then back to -3% (the wait ends), then -11% again: a first reading again, so the lot is held."""
    w = build_world(tmp)
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 0.89, 2)})
            cycle(w, at(DAY, 10, 2), bids={occ: round(paid * 0.97, 2)})
            cycle(w, at(DAY, 10, 3), bids={occ: round(paid * 0.89, 2)})
    return collect(w)


def s_profit_floor_sale_and_pause(tmp: pathlib.Path) -> dict:
    """The floor arms at +10.5% and sells when a fresh bid is at or under +5%; then the entry loop is paused for 15 trading minutes, then buys again."""
    w = build_world(tmp)
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 1.105, 2)})
            cycle(w, at(DAY, 10, 2), bids={occ: round(paid * 1.07, 2)})
            cycle(w, at(DAY, 10, 3), bids={occ: round(paid * 1.04, 2)})
            cycle(w, at(DAY, 10, 8))
            cycle(w, at(DAY, 10, 20))
    return collect(w)


def s_cooled_off_contract_next_one_bought(tmp: pathlib.Path) -> dict:
    """After a target sale the contract is held out of re-entry for 15 trading minutes: the next contract is bought (and the cooled one is not)."""
    w = build_world(tmp, cash=2000.0)
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 1.16, 2)})
            cycle(w, at(DAY, 10, 2))
            cycle(w, at(DAY, 10, 30))
    return collect(w)


def s_session_end_sale(tmp: pathlib.Path) -> dict:
    """The same-day sale at 15:40 (a full session's flatten window), off a fresh printed bid; the last entry before it is refused."""
    w = build_world(tmp)
    with patched_engine_time(w):
        occ, _paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 15, 20))
            cycle(w, at(DAY, 15, 30))
            cycle(w, at(DAY, 15, 40))
    return collect(w)


def s_stale_close_sale(tmp: pathlib.Path) -> dict:
    """The lot's contract leaves the book after 15:35, so from the due time (15:40) there is no fresh printed bid. Held to 15:49; from 15:50 (the last ten
    minutes) the last known print of the session sells it (long_term_session_end_stale)."""
    w = build_world(tmp)
    with patched_engine_time(w):
        occ, _paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 15, 20))
            cycle(w, at(DAY, 15, 35))
            cycle(w, at(DAY, 15, 41), drop=(occ,))
            cycle(w, at(DAY, 15, 49), drop=(occ,))
            cycle(w, at(DAY, 15, 50), drop=(occ,))
            cycle(w, at(DAY, 15, 55), drop=(occ,))
    return collect(w)


def s_entry_read_refused_falls_back_to_the_chain_row(tmp: pathlib.Path) -> dict:
    """The entry read answers nothing: the buy is priced off the chain row. Then a one-sided answer (refused), then a stale one (chain row)."""
    w = build_world(tmp, cash=5000.0)
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0), reader_mode="skipped")
        cycle(w, at(DAY, 10, 20), reader_mode="one_sided")
        cycle(w, at(DAY, 10, 40), reader_mode="stale")
    return collect(w)


def s_entry_cancelled_then_resent(tmp: pathlib.Path) -> dict:
    """The first entry order is cancelled with no fill; one re-send off a new fresh read goes out."""
    w = build_world(tmp, venue_script=["cancel", "fill"])
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 5))
    return collect(w)


def s_first_entry_cutoff_r23(tmp: pathlib.Path) -> dict:
    """At 09:49 the first-entry rule (no long_term buy before open + 20 minutes) refuses; at 09:50 the buy goes."""
    w = build_world(tmp)
    with patched_engine_time(w):
        cycle(w, at(DAY, 9, 49))
        cycle(w, at(DAY, 9, 50))
    return collect(w)


def s_one_side_r22(tmp: pathlib.Path) -> dict:
    """A call lot is held and the tape turns down: the put is refused (one side at a time)."""
    w = build_world(tmp, tape="down", cash=5000.0, lots=({"strike": 435.0, "right": "C", "paid": 8.40},))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1))
    return collect(w)


def s_capital_envelope_r21(tmp: pathlib.Path) -> dict:
    """Two lots of $900 are held: another buy would pass the $2,000 envelope and is refused."""
    w = build_world(tmp, cash=5000.0, lots=({"strike": 440.0, "right": "C", "paid": 9.0}, {"strike": 445.0, "right": "C", "paid": 9.0}))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
    return collect(w)


def s_held_top_contract_next_one_bought(tmp: pathlib.Path) -> dict:
    """The first buy takes the top-ranked contract; at the next cycle (lot open) the top contract is held, so the next one is picked and bought."""
    w = build_world(tmp, cash=2000.0)
    with patched_engine_time(w):
        _occ, _paid = _bought(w)
        cycle(w, at(DAY, 10, 2))
        cycle(w, at(DAY, 10, 4))
    return collect(w)


def s_event_flatten(tmp: pathlib.Path) -> dict:
    """A lot opened the day before, 30 Dec 2026, inside Tesla's deliveries lead (3 days): the event flatten sells it."""
    day = dt.date(2026, 12, 30)
    w = build_world(tmp, day=day, tape="flat", lots=({"strike": 440.0, "right": "C", "paid": 7.70, "opened_at": at(dt.date(2026, 12, 29), 10, 0)},))
    with patched_engine_time(w):
        cycle(w, at(day, 10, 0))
        cycle(w, at(day, 10, 1))
    return collect(w)


def s_max_hold(tmp: pathlib.Path) -> dict:
    """A lot held 53 days (past the 45-day ceiling) on an ordinary day: the max-hold rung sells it."""
    w = build_world(tmp, tape="flat", lots=({"strike": 445.0, "right": "C", "paid": 7.00, "opened_at": at(dt.date(2026, 10, 10), 10, 0)},))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1))
    return collect(w)


def s_untagged_lots_shared_ladder(tmp: pathlib.Path) -> dict:
    """Lots opened elsewhere (no long_term tag): the shared ladder's stop (-30%) and a take-profit (+60%) sell them; long_term buys nothing from a flat tape."""
    w = build_world(tmp, tape="flat",
                    lots=({"strike": 430.0, "right": "C", "paid": 9.0, "tagged": False, "bid": 9.0},
                          {"strike": 435.0, "right": "C", "paid": 5.0, "tagged": False, "bid": 5.0}))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1), bids={occ_for(expiry_for(DAY), 430.0): 6.0, occ_for(expiry_for(DAY), 435.0): 8.5})
        cycle(w, at(DAY, 10, 2))
    return collect(w)


def s_half_day_session_end(tmp: pathlib.Path) -> dict:
    """24 Dec 2026 closes at 13:00 ET: a held lot is sold by the same-day sale at 12:40, and the last entry is refused from 12:29."""
    w = build_world(tmp, day=HALF_DAY, tape="flat", lots=({"strike": 435.0, "right": "C", "paid": 8.40, "opened_at": at(HALF_DAY, 10, 0)},))
    with patched_engine_time(w):
        cycle(w, at(HALF_DAY, 12, 20))
        cycle(w, at(HALF_DAY, 12, 40))
    return collect(w)


def s_restart_seeds(tmp: pathlib.Path) -> dict:
    """A lot is bought and sold at its target; a NEW engine over the same ledger runs the four restart seeds and is ticked inside the cooling-off."""
    w = build_world(tmp, cash=2000.0)
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 1.16, 2)})
    again = build_world(tmp / "restarted", cash=2000.0, conn=w.conn, now=at(DAY, 10, 10), process_started=at(DAY, 10, 9), seed_restart=True)
    with patched_engine_time(again):
        cycle(again, at(DAY, 10, 10))
    out = collect(w)
    out["after_restart"] = collect(again)
    return out


SCENARIOS: dict[str, Callable[[pathlib.Path], dict]] = {
    "buy_then_target": s_buy_then_target,
    "second_reading_stop": s_second_reading_stop,
    "hard_stop": s_hard_stop,
    "stop_reading_reset": s_stop_reading_reset,
    "profit_floor_sale_and_pause": s_profit_floor_sale_and_pause,
    "cooled_off_contract_next_one_bought": s_cooled_off_contract_next_one_bought,
    "session_end_sale": s_session_end_sale,
    "stale_close_sale": s_stale_close_sale,
    "entry_read_refused_falls_back_to_the_chain_row": s_entry_read_refused_falls_back_to_the_chain_row,
    "entry_cancelled_then_resent": s_entry_cancelled_then_resent,
    "first_entry_cutoff_r23": s_first_entry_cutoff_r23,
    "one_side_r22": s_one_side_r22,
    "capital_envelope_r21": s_capital_envelope_r21,
    "held_top_contract_next_one_bought": s_held_top_contract_next_one_bought,
    "event_flatten": s_event_flatten,
    "max_hold": s_max_hold,
    "untagged_lots_shared_ladder": s_untagged_lots_shared_ladder,
    "half_day_session_end": s_half_day_session_end,
    "restart_seeds": s_restart_seeds,
}
