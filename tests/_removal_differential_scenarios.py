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
    history_tape,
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
    """At 09:49 the first-entry rule (no long_term buy before open + 20 minutes) refuses a candidate that HAS a direction (the tape is up +0.5% by 09:40);
    at 09:50 the buy goes."""
    w = build_world(tmp, tape="early_up")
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


def s_other_proposers_ahead(tmp: pathlib.Path) -> dict:
    """The drive (a call), MACD/RSI (a put) and ``long_term`` (a call) all propose at 10:00 on one tape, in that order; the first two stay shadow (their tier
    holds the order), so only ``long_term`` buys. ``long_term``'s rows must be the same with the other two proposers gone."""
    w = build_world(tmp, cash=2000.0, others=True, tape=history_tape(DAY))
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1))
            cycle(w, at(DAY, 10, 5), bids={occ: round(paid * 1.16, 2)})
    out = collect(w)
    out["_other_proposers"] = w.other                                     # what the others put forward (read by a test that is tolerant of removal)
    return out


def s_drive_on_the_same_contract(tmp: pathlib.Path) -> dict:
    """The drive and ``long_term`` nominate the SAME contract (the three nearer calls are not in the book): the drive's intent comes first and is held by its
    tier; ``long_term``'s is evaluated after it, allowed and sent. At the next cycle the held contract is out of both lists."""
    w = build_world(tmp, cash=2000.0, others=True, tape=history_tape(DAY))
    w.chain_drop = tuple(occ_for(expiry_for(DAY), k) for k in (425.0, 430.0, 435.0))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1))
    out = collect(w)
    out["_other_proposers"] = w.other
    return out


def s_r20_daily_cap(tmp: pathlib.Path) -> dict:
    """``long_term_max_fires_per_day`` is 1: the first buy is made and sold; a buy of another contract after the cooling-off is refused by R20."""
    w = build_world(tmp, cash=2000.0, extra_rows={"long_term_max_fires_per_day": 1})
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 1.16, 2)})
            cycle(w, at(DAY, 10, 2))
            cycle(w, at(DAY, 10, 30))
    return collect(w)


def s_stop_count_halts_the_day(tmp: pathlib.Path) -> dict:
    """``long_term_max_stops_per_day`` is 1: after the hard stop of the first lot, no new ``long_term`` entry is made that day (the gate drops the candidate)."""
    w = build_world(tmp, cash=2000.0, extra_rows={"long_term_max_stops_per_day": 1})
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 0.84, 2)})
            cycle(w, at(DAY, 10, 2))
            cycle(w, at(DAY, 10, 40))
    return collect(w)


def s_pause_after_a_stop(tmp: pathlib.Path) -> dict:
    """``long_term_pause_after_stop_min`` is 20: after a stop no entry is made for 20 trading minutes, then the next contract is bought."""
    w = build_world(tmp, cash=2000.0, extra_rows={"long_term_pause_after_stop_min": 20.0})
    with patched_engine_time(w):
        occ, paid = _bought(w)
        if occ:
            cycle(w, at(DAY, 10, 1), bids={occ: round(paid * 0.84, 2)})
            cycle(w, at(DAY, 10, 5))
            cycle(w, at(DAY, 10, 25))
    return collect(w)


def s_expiry_exit(tmp: pathlib.Path) -> dict:
    """A lot of a contract that expired yesterday is still in the book (its expiry date has passed): ``long_term``'s first rung sells it as expired."""
    w = build_world(tmp, tape="flat", lots=({"strike": 435.0, "right": "C", "paid": 8.40, "expiry": dt.date(2026, 12, 1), "bid": 0.05},))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1))
    return collect(w)


def _untagged(strike: float, paid: float, **extra) -> dict:
    return {"strike": strike, "right": "C", "paid": paid, "tagged": False, "bid": paid, **extra}


def s_untagged_quick_profit(tmp: pathlib.Path) -> dict:
    """An untagged lot is up $40 (the shared ladder's quick profit: the larger of $12 and 4% of the price paid, $33.60 here): sold as quick_profit."""
    w = build_world(tmp, tape="flat", lots=(_untagged(435.0, 8.40),))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1), bids={occ_for(expiry_for(DAY), 435.0): 8.80})
        cycle(w, at(DAY, 10, 2))
    return collect(w)


def s_untagged_giveback_before_at_and_after_the_start(tmp: pathlib.Path) -> dict:
    """Three untagged lots of one shape (a peak of +$20, then back $10): opened BEFORE the process started (no peak was observed by this process: held),
    AT the start instant, and AFTER it. The give-back rung's own arm state decides which of them is sold."""
    start = at(DAY, 9, 45)
    lots = (_untagged(430.0, 9.10, opened_at=at(DAY, 9, 30)), _untagged(435.0, 8.40, opened_at=start), _untagged(440.0, 7.70, opened_at=at(DAY, 9, 50)))
    w = build_world(tmp, tape="flat", lots=lots, process_started=start, cash=3000.0)
    a, b, c = (occ_for(expiry_for(DAY), k) for k in (430.0, 435.0, 440.0))
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1), bids={a: 9.30, b: 8.60, c: 7.90})
        cycle(w, at(DAY, 10, 2), bids={a: 9.20, b: 8.50, c: 7.80})
        cycle(w, at(DAY, 10, 3))
    return collect(w)


def s_untagged_giveback_rebought_contract(tmp: pathlib.Path) -> dict:
    """An untagged lot is sold by the give-back rung; the SAME contract is bought again at the venue (a new fill, a new lot): its peak starts afresh and the
    rung sells it again after its own peak and fall."""
    from tbot.broker.base import Fill
    w = build_world(tmp, tape="flat", lots=(_untagged(435.0, 8.40, opened_at=at(DAY, 9, 50)),), process_started=at(DAY, 9, 45))
    occ = occ_for(expiry_for(DAY), 435.0)
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0))
        cycle(w, at(DAY, 10, 1), bids={occ: 8.60})
        cycle(w, at(DAY, 10, 2), bids={occ: 8.50})
        cycle(w, at(DAY, 10, 3))
        w.portfolio.apply_fill(Fill(occ_symbol=occ, quantity=1, price=8.40, fees=0.0, filled_at=at(DAY, 10, 4), spread_at_fill=0.04), fill_key="rebuy-435")
        w.untagged.add(occ)
        cycle(w, at(DAY, 10, 5), bids={occ: 8.40})
        cycle(w, at(DAY, 10, 6), bids={occ: 8.60})
        cycle(w, at(DAY, 10, 7), bids={occ: 8.50})
        cycle(w, at(DAY, 10, 8))
    return collect(w)


def s_untagged_trend_exit(tmp: pathlib.Path) -> dict:
    """An untagged call lot is in profit (+$20) while the one-minute tape falls through its channel: the trend rung (``exit_trend_mode`` act) sells it."""
    w = build_world(tmp, tape="down", lots=(_untagged(435.0, 8.40),))
    occ = occ_for(expiry_for(DAY), 435.0)
    with patched_engine_time(w):
        cycle(w, at(DAY, 10, 0), bids={occ: 8.60})
        cycle(w, at(DAY, 10, 1), bids={occ: 8.60})
        cycle(w, at(DAY, 10, 2), bids={occ: 8.60})
    return collect(w)


def s_untagged_trail_exit(tmp: pathlib.Path) -> dict:
    """An untagged lot opened after the process started: 31 quiet cycles give the trail its minimum volatility sample, the bid then rises to +$120
    (a high-water mark high enough for the trail to sit above the price paid, the give-back and quick-profit rungs off) and falls back by more than the trailing stop allows: sold as trail."""
    w = build_world(tmp, tape="flat", lots=(_untagged(435.0, 8.40, opened_at=at(DAY, 9, 50)),), process_started=at(DAY, 9, 45),
                    extra_rows={"giveback_enabled": False, "quick_profit_enabled": False})
    occ = occ_for(expiry_for(DAY), 435.0)
    with patched_engine_time(w):
        for minute in range(0, 36):
            cycle(w, at(DAY, 9, 55) + dt.timedelta(minutes=minute))
        cycle(w, at(DAY, 10, 31), bids={occ: 9.60})
        cycle(w, at(DAY, 10, 32), bids={occ: 9.60})
        cycle(w, at(DAY, 10, 33), bids={occ: 8.50})
        cycle(w, at(DAY, 10, 34), bids={occ: 8.20})
        cycle(w, at(DAY, 10, 35))
    return collect(w)


def s_a_long_term_lot_read_as_untagged(tmp: pathlib.Path) -> dict:
    """The lot-side hook raises for ``long_term``'s own lot (``_is_long_term_lot``): the engine reads it as untagged and the SHARED ladder manages it that cycle
    (quick profit at +$40), where ``long_term``'s own ladder would hold to +15%; R21 still counts it (an unreadable lot is counted)."""
    w = build_world(tmp, cash=2000.0)
    with patched_engine_time(w):
        occ, _paid = _bought(w)
        if occ:
            real = w.engine.long_term_lot

            def boom(_pos):
                raise RuntimeError("the lot hook failed")

            w.engine.long_term_lot = boom
            cycle(w, at(DAY, 10, 1), bids={occ: round(_paid + 0.40, 2)})
            w.engine.long_term_lot = real
            cycle(w, at(DAY, 10, 2))
    return collect(w)


def _free_book_at(tmp: pathlib.Path, day: dt.date, hour: int, minute: int, second: int = 0) -> dict:
    """One cycle at that time on a free book and an up tape: a ``long_term`` candidate is proposed and either bought or refused."""
    w = build_world(tmp, day=day)
    with patched_engine_time(w):
        cycle(w, at(day, hour, minute, second))
    return collect(w)


def s_last_entry_buffer_1530_full_day(tmp: pathlib.Path) -> dict:
    """15:30 on a full session (the flatten is 15:40): a candidate on a free book is refused by the last-entry buffer (ten minutes and one cycle before the
    flatten: refused from 15:29:00), with the engine's own words; no order is sent."""
    return _free_book_at(tmp, DAY, 15, 30)


def s_last_entry_buffer_1529_full_day(tmp: pathlib.Path) -> dict:
    """15:29:00, the first second of the buffer: refused. A buffer one minute shorter would let this buy go."""
    return _free_book_at(tmp, DAY, 15, 29)


def s_last_entry_buffer_1528_full_day(tmp: pathlib.Path) -> dict:
    """15:28:00, one minute before the buffer: the buy is made (a buffer longer than ten minutes would refuse it)."""
    return _free_book_at(tmp, DAY, 15, 28)


def s_last_entry_buffer_1230_half_day(tmp: pathlib.Path) -> dict:
    """24 Dec 2026 closes at 13:00 ET (the flatten is 12:40): at 12:30 a candidate on a free book is refused by the last-entry buffer (from 12:29:00)."""
    return _free_book_at(tmp, HALF_DAY, 12, 30)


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
    "other_proposers_ahead": s_other_proposers_ahead,
    "drive_on_the_same_contract": s_drive_on_the_same_contract,
    "r20_daily_cap": s_r20_daily_cap,
    "stop_count_halts_the_day": s_stop_count_halts_the_day,
    "pause_after_a_stop": s_pause_after_a_stop,
    "expiry_exit": s_expiry_exit,
    "untagged_quick_profit": s_untagged_quick_profit,
    "untagged_giveback_before_at_and_after_the_start": s_untagged_giveback_before_at_and_after_the_start,
    "untagged_giveback_rebought_contract": s_untagged_giveback_rebought_contract,
    "untagged_trend_exit": s_untagged_trend_exit,
    "untagged_trail_exit": s_untagged_trail_exit,
    "a_long_term_lot_read_as_untagged": s_a_long_term_lot_read_as_untagged,
    "last_entry_buffer_1530_full_day": s_last_entry_buffer_1530_full_day,
    "last_entry_buffer_1529_full_day": s_last_entry_buffer_1529_full_day,
    "last_entry_buffer_1528_full_day": s_last_entry_buffer_1528_full_day,
    "last_entry_buffer_1230_half_day": s_last_entry_buffer_1230_half_day,
}
