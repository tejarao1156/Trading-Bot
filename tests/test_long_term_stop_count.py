"""LONG-TERM-STOP-COUNT (24 Nov 2026): no new ``long_term`` entry once ``long_term_max_stops_per_day`` stops have closed lots on the
Eastern day (R-E of the register the operator pasted on 24 Nov). Every test is named after the mistake it prevents.

The gate is the engine's own, in the entry candidate loop beside the profit floor's pause and the same-day sale's last-entry buffer
(option A of ``docs/audit/research/long-term-stop-count-and-pause-2026-11-24.md``): a refused candidate is dropped before
``priced_candidates``, so it leaves no ``long_term_prediction`` row, and it is said in ``result.errors`` as a routine note. A "stop" is
exactly the exit reason ``long_term_stop``, counted once per lot, only when the lot is flat after the sale, on the Eastern date of the
sale. Exits are never held back by it. The key is OFF (0) as shipped: with both keys at 0 the engine decides what it decided before.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import pathlib
from dataclasses import replace
from types import SimpleNamespace

import pytest

import tbot.storage.roundtrips as roundtrips
from tbot.app import _refusal_code, _seed_long_term_stops
from tbot.broker.base import OrderStatus
from tbot.engine import ROUTINE_CYCLE_NOTES, Engine, _is_routine_cycle_note
from tbot.market_calendar import ET
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_long_term_exit_isolation import bought
from tests.test_long_term_profit_floor_rebuy import BASE, DAY, Desk, at, occ_of
from tests.test_risk_rules import quote

COUNT = "long_term_max_stops_per_day"
PAUSE = "long_term_pause_after_stop_min"
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
STOP = lte.LongTermExitReason.STOP
HALT_STEM = "long_term: halted for the day, "
PAUSE_STEM = "long_term: paused, a lot was stopped out "
LOW = 0.80                      # every strike's bid falls by a fifth: every lot below is at or past its -20% stop


def desk_with_lots(strikes=(400.0,), *, lots_at=None, **extra) -> Desk:
    """A paper engine holding one ``long_term`` call lot in each of ``strikes`` (each bought at its recorded price, or at
    ``lots_at[strike]``), bought before the first tick of the session."""
    desk = Desk(config_extra=dict(extra))
    for strike in strikes:
        bought(desk.pf, occ_of(strike), (lots_at or {}).get(strike, BASE[strike]), at(9, 59))
        desk.ltlog.note_entry(DAY, occ=occ_of(strike), filled_at=at(9, 59), side="call", qty=1)
    return desk


def stops_today(desk: Desk, now: dt.datetime | None = None) -> int:
    """How many stops the engine has counted for the Eastern day of ``now``."""
    today = (now or at(10, 0)).date()
    return sum(1 for when in desk.eng._long_term_stops.values() if when.astimezone(ET).date() == today)


def halted(errors) -> list[str]:
    return [e for e in errors if e.startswith(HALT_STEM)]


# ===================================================================================== the count and the gate
def test_a_long_term_buy_was_made_after_the_third_stop_of_the_day():
    """N = 3: three lots are stopped out in one cycle; the candidate of that SAME cycle (exits run before entries) is refused with a
    routine note, leaves no priced candidate (so no prediction row), and so is the next cycle's, even after the price recovers."""
    desk = desk_with_lots((400.0, 405.0, 410.0), **{COUNT: 3})
    result = desk.tick(at(10, 5), LOW)
    assert sorted(result.sold) == sorted(occ_of(k) for k in (400.0, 405.0, 410.0)), "the premise: all three lots were stopped"
    assert all("long_term_stop" in line for line in result.exits), result.exits
    assert stops_today(desk) == 3
    assert result.bought == [], result.errors
    notes = halted(result.errors)
    assert notes and all(_is_routine_cycle_note(e) for e in notes), result.errors
    assert not result.priced_candidates, "a halted candidate is dropped before it is priced (no prediction row)"
    assert not result.result.decisions
    later = desk.tick(at(10, 40), 1.0)
    assert later.bought == [] and halted(later.errors) and not later.priced_candidates, later.errors


def test_the_stop_limit_halted_the_day_one_stop_early():
    """The same path with N = 3 and only two stops: the entry goes out (the limit is the Nth stop, not the first)."""
    desk = desk_with_lots((400.0, 405.0), **{COUNT: 3})
    result = desk.tick(at(10, 5), LOW)
    assert len(result.sold) == 2 and stops_today(desk) == 2
    assert not halted(result.errors), result.errors
    assert len(result.bought) == 1, (result.bought, result.errors)


def test_two_lots_stopped_in_one_cycle_were_counted_as_one():
    """The 10 and 18 Nov shape: two lots stopped in ONE cycle count 2 (the key is the lot, not the cycle), so N = 2 halts that cycle."""
    desk = desk_with_lots((400.0, 405.0), **{COUNT: 2})
    result = desk.tick(at(10, 5), LOW)
    assert len(result.sold) == 2 and stops_today(desk) == 2
    assert result.bought == [] and halted(result.errors), result.errors


def test_the_stop_count_ran_while_it_was_off():
    """0 is off, and a configuration without the key is off: the same three stops halt nothing."""
    for extra in ({COUNT: 0}, {}):
        desk = desk_with_lots((400.0, 405.0, 410.0), **extra)
        if not extra:
            desk.eng.config = {k: v for k, v in desk.eng.config.items() if k not in (COUNT, PAUSE)}
        result = desk.tick(at(10, 5), LOW)
        assert stops_today(desk) == 3, "the stops are still counted: the memory is not what the key switches"
        assert desk.eng._long_term_stop_hold(at(10, 5)) is None, extra
        assert not halted(result.errors), (extra, result.errors)
        assert len(result.bought) == 1, (extra, result.bought, result.errors)


def test_the_gate_changed_anything_with_both_keys_at_zero():
    """With both keys at 0 the engine's orders, notes and candidates are those of the code before the gate: the same scripted session
    is run with the gate's two methods replaced by what the base had (nothing), and every cycle must read the same."""
    def session(monkeypatch=None):
        desk = desk_with_lots((400.0, 405.0))
        if monkeypatch is not None:
            monkeypatch.setattr(Engine, "_note_long_term_stop", lambda self, reason, pos, now: False)
            monkeypatch.setattr(Engine, "_long_term_stop_hold", lambda self, now: None)
        trail = []
        for minute, factor in ((5, 1.0), (6, LOW), (7, 0.9), (8, 1.0), (30, 1.0)):
            r = desk.tick(at(10, minute), factor)
            trail.append((sorted(r.exits), list(r.errors), r.bought, r.sold, len(r.priced_candidates)))
        return trail, [(i.legs[0].quote.occ_symbol, i.limit_price, k) for i, k in desk.eng.broker.submitted]

    with pytest.MonkeyPatch.context() as mp:
        base = session(mp)
    assert session() == base


def test_the_stop_count_held_back_a_candidate_of_another_strategy():
    """Per intent, by its own tag: another proposer's candidate in a halted engine is not refused by this gate."""
    desk = desk_with_lots((400.0, 405.0, 410.0), **{COUNT: 3, "opening_drive_mode": "act"})
    desk.tick(at(10, 5), LOW)
    assert desk.eng._long_term_stop_hold(at(10, 6)) is not None, "the premise: the day is halted"
    cand = quote(occ_symbol=occ_of(415.0), expiry=dt.date(2026, 12, 18), strike=415.0, bid=1.39, ask=1.41, last=1.40, delta=0.35,
                 open_interest=500)
    intent = OrderIntent(legs=[Leg(quote=cand, side=Side.BUY)], quantity=1, limit_price=1.42, submitted_at=at(10, 6),
                         profit_target=cand.round_trip_friction() * 10, quote_age_s=60.0, underlying_age_s=5.0,
                         meta={"strategy": "opening_drive"})
    desk.eng.propose = lambda *_a: [intent]
    result = desk.tick(at(10, 6), 1.0)
    assert not halted(result.errors), result.errors


def test_a_stop_count_blocked_an_exit():
    """Exits are never held back: with the day halted by the first stop (N = 1), a second lot that reaches its stop later is still sold."""
    desk = desk_with_lots((400.0, 405.0), lots_at={405.0: 6.00}, **{COUNT: 1})
    first = desk.tick(at(10, 5), LOW)                  # 405's bid 5.98 against a price paid of 6.00: not at its stop
    assert first.sold == [occ_of(400.0)] and stops_today(desk) == 1 and halted(first.errors)
    second = desk.tick(at(10, 6), 0.60)                # 405's bid 4.46: past 4.80
    assert second.sold == [occ_of(405.0)], (second.sold, second.errors)
    assert stops_today(desk) == 2


def test_the_stop_count_reached_into_the_next_session():
    """Three stops yesterday do not halt today (the count is per Eastern date); the memory drops other days' entries."""
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    yesterday = at(10, 5) - dt.timedelta(days=1)
    for i, strike in enumerate((405.0, 410.0, 395.0)):
        desk.eng._long_term_stops[(occ_of(strike), yesterday - dt.timedelta(minutes=i))] = yesterday
    assert desk.eng._long_term_stop_hold(at(10, 5)) is None


# ===================================================================================== what is a stop
@pytest.mark.parametrize("reason", [r for r in lte.LongTermExitReason if r is not lte.LongTermExitReason.STOP]
                         + ["operator_manual", "stop", "trail", "time"])
def test_a_session_end_sale_at_a_loss_counted_as_a_stop(reason):
    """Only the exit reason `long_term_stop` is a stop: not the same-day sale at a loss, the profit floor, the target, max hold,
    the event flatten, a manual Sell, nor any reason of the shared ladder."""
    desk = desk_with_lots((400.0,), **{COUNT: 1})
    occ = occ_of(400.0)
    bought_out = SimpleNamespace(occ_symbol=occ, opened_at=desk.pf.positions[occ].opened_at, is_open=False)
    assert desk.eng._note_long_term_stop(reason, bought_out, at(10, 5)) is False
    assert stops_today(desk) == 0


def test_a_manual_sell_below_its_stop_counted_as_a_stop():
    """A hand Sell of a lot that is below its stop line is `operator_manual`, not a stop (the verdict line the engine writes for a
    hand-sold lot is a record only)."""
    desk = desk_with_lots((400.0,), **{COUNT: 1})
    desk.eng.manual_close_requested = frozenset({occ_of(400.0)})
    result = desk.tick(at(10, 5), LOW)
    assert result.sold == [occ_of(400.0)], (result.sold, result.errors)
    assert "operator_manual" in " ".join(result.exits) or "OPERATOR_MANUAL" in " ".join(result.exits).upper(), result.exits
    assert stops_today(desk) == 0 and not halted(result.errors)


def test_a_session_end_sale_at_a_real_loss_counted_as_a_stop():
    """The same-day sale at 15:40 of a lot that is down 5% (not at its stop) is `long_term_session_end`: no stop."""
    desk = desk_with_lots((400.0,), **{COUNT: 1})
    result = desk.tick(at(15, 41), 0.95)
    assert result.sold == [occ_of(400.0)], (result.sold, result.errors)
    assert "long_term_session_end" in " ".join(result.exits), result.exits
    assert stops_today(desk, at(15, 41)) == 0


def test_a_stop_that_did_not_fill_counted_as_a_stop():
    """A lot still open after the sale (a resting order, a partial fill) is not a stop yet: nothing is counted until it is flat."""
    desk = desk_with_lots((400.0,), **{COUNT: 1})
    occ = occ_of(400.0)
    pos = desk.pf.positions[occ]
    assert pos.is_open
    assert desk.eng._note_long_term_stop(STOP, pos, at(10, 5)) is False and stops_today(desk) == 0
    flat = SimpleNamespace(occ_symbol=occ, opened_at=pos.opened_at, is_open=False)
    assert desk.eng._note_long_term_stop(STOP, flat, at(10, 5)) is True and stops_today(desk) == 1


def test_one_stop_was_counted_twice_by_the_exit_and_its_in_cycle_retry():
    """The exit and its in-cycle retry both write the count (two sites); one lot is one stop (the key is the contract and its open)."""
    desk = desk_with_lots((400.0, 405.0), **{COUNT: 3})
    occ, other = occ_of(400.0), occ_of(405.0)
    opened = desk.pf.positions[occ].opened_at
    flat = SimpleNamespace(occ_symbol=occ, opened_at=opened, is_open=False)
    assert desk.eng._note_long_term_stop(STOP, flat, at(10, 5)) is True
    assert desk.eng._note_long_term_stop(STOP, flat, at(10, 5)) is False, "the retry counted the same lot again"
    assert desk.eng._note_long_term_stop(STOP, flat, at(10, 6)) is False, "the key was the cycle's clock, not the lot"
    assert stops_today(desk) == 1
    # another lot, or the same contract bought again, is another stop
    again = SimpleNamespace(occ_symbol=occ, opened_at=opened + dt.timedelta(minutes=30), is_open=False)
    assert desk.eng._note_long_term_stop(STOP, again, at(10, 40)) is True
    assert desk.eng._note_long_term_stop(STOP, SimpleNamespace(occ_symbol=other, opened_at=opened, is_open=False),
                                         at(10, 41)) is True
    assert stops_today(desk) == 3


def test_a_lot_with_no_open_time_was_counted_twice_by_the_retry():
    """A position replayed off an old ledger may have no `opened_at`: the cycle's own clock keys it, so the exit and its retry of one
    cycle are still one stop."""
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    flat = SimpleNamespace(occ_symbol=occ_of(400.0), opened_at=None, is_open=False)
    assert desk.eng._note_long_term_stop(STOP, flat, at(10, 5)) is True
    assert desk.eng._note_long_term_stop(STOP, flat, at(10, 5)) is False
    assert stops_today(desk) == 1


def test_both_exit_sites_wrote_the_stop():
    """The first sale and the in-cycle retry each call the writer (`_note_floor_sale` has the same two sites)."""
    src = (SRC / "engine.py").read_text()
    assert src.count("self._note_long_term_stop(decision.reason, self.portfolio.positions.get(") == 2, \
        "the first sale and the in-cycle retry must both write the stop count"


def test_a_stop_filled_by_the_in_cycle_retry_was_not_counted(monkeypatch):
    """The stop's first offer is declined at the venue (cancelled, no fill) and the in-cycle retry fills it: the lot is flat only after
    the SECOND site, so that site must write the stop. With a source-text pin alone the retry's call could be `if False:` and every test
    stayed green (review fix round, mutant M08). N = 1 here: the stop is counted, and the day is halted in the same cycle."""
    desk = desk_with_lots((400.0,), **{COUNT: 1})
    desk.eng.exit_rules = ExitRules(first_concession_ticks=3, retry_max_in_cycle=1)
    broker_class = type(desk.eng.broker)
    real_submit = broker_class.submit
    sells: list[str] = []

    def decline_the_first_sell(self, intent, key):
        order = real_submit(self, intent, key)
        if intent.legs[0].side is Side.SELL:
            sells.append(key)
            if len(sells) == 1:
                return replace(order, fills=[], status=OrderStatus.CANCELLED)
        return order

    monkeypatch.setattr(broker_class, "submit", decline_the_first_sell)
    calls: list[bool] = []
    real_note = Engine._note_long_term_stop

    def spy(self, reason, after, now):
        counted = real_note(self, reason, after, now)
        calls.append(counted)
        return counted

    monkeypatch.setattr(Engine, "_note_long_term_stop", spy)
    result = desk.tick(at(10, 5), LOW)
    assert len(sells) == 2, "the premise: the first offer was declined and the in-cycle retry went"
    assert result.sold == [occ_of(400.0)], (result.sold, result.errors)
    assert calls == [False, True], f"the first site saw an open lot, the retry site the flat one: {calls}"
    assert stops_today(desk) == 1
    assert halted(result.errors) and result.bought == [], result.errors


def test_the_stop_count_used_the_utc_date_in_the_evening():
    """Eastern date, not UTC: a stop at 10:00 ET counts for an engine at 19:30 ET (00:30 UTC the next day), and a stop at 20:30 ET
    yesterday (01:30 UTC today) does not count today."""
    desk = desk_with_lots((400.0,), **{COUNT: 1})
    evening = dt.datetime(2026, 11, 24, 19, 30, tzinfo=ET)
    assert evening.astimezone(dt.UTC).date() != evening.date()
    ten = dt.datetime(2026, 11, 24, 10, 0, tzinfo=ET)
    desk.eng._long_term_stops[(occ_of(405.0), ten - dt.timedelta(minutes=5))] = ten
    assert desk.eng._long_term_stop_hold(evening) is not None, "a stop of this Eastern day was dropped on the UTC date"
    desk.eng._long_term_stops.clear()
    last_night = dt.datetime(2026, 11, 23, 20, 30, tzinfo=ET)
    assert last_night.astimezone(dt.UTC).date() == dt.date(2026, 11, 24)
    desk.eng._long_term_stops[(occ_of(405.0), last_night - dt.timedelta(minutes=5))] = last_night
    assert desk.eng._long_term_stop_hold(ten) is None, "last night's stop counted today because its UTC date is today"


# ===================================================================================== a restart
def _trip(strike, reason, closed, *, opened=None):
    return SimpleNamespace(occ_symbol=occ_of(strike), why_sold={"reason": reason}, closed_at=closed,
                           opened_at=opened if opened is not None else closed - dt.timedelta(minutes=20),
                           entry_price=8.0, exit_price=6.4)


def test_a_restart_forgot_the_stops_of_the_day(monkeypatch):
    """The memory is in the process, so the ledger gives it back: the round trips whose reason is `long_term_stop` and whose close
    has today's Eastern date are seeded, and the day stays halted after a restart. Other reasons, other days and a naive stamp are not."""
    now = at(14, 0)
    trips = [_trip(400.0, "long_term_stop", at(10, 5)), _trip(405.0, "long_term_stop", at(11, 5)),
             _trip(410.0, "long_term_stop", at(12, 5)),
             _trip(395.0, "operator_manual", at(12, 6)), _trip(415.0, "long_term_session_end", at(12, 7)),
             _trip(400.0, "long_term_profit_floor", at(12, 8)),
             _trip(420.0, "long_term_stop", at(12, 9) - dt.timedelta(days=1))]
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (trips, None))
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    assert desk.eng._long_term_stop_hold(now) is None, "premise: a fresh process"
    _seed_long_term_stops(desk.eng, object(), now=now)
    assert stops_today(desk, now) == 3
    assert len(desk.eng._long_term_stops) == 3, "a stop of another day, a hand Sell or a floor sale was seeded"
    held = desk.eng._long_term_stop_hold(now)
    assert held is not None and held[0] == "count", held
    desk.eng.config = {**desk.eng.config, COUNT: 4}
    assert desk.eng._long_term_stop_hold(now) is None, "three stops are under a limit of four"


def test_a_restart_seeded_a_stop_twice(monkeypatch):
    """Seeding is idempotent: the same round trip read twice (a second boot step, a replay) is one stop."""
    trips = [_trip(400.0, "long_term_stop", at(10, 5))]
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (trips, None))
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    _seed_long_term_stops(desk.eng, object(), now=at(14, 0))
    _seed_long_term_stops(desk.eng, object(), now=at(14, 0))
    assert stops_today(desk, at(14, 0)) == 1


def test_a_restart_counted_two_stops_of_one_contract_as_one(monkeypatch):
    """The real ledger has this shape (C00420000 opened 09:38 and 10:04 on 23 Nov, C00415000 09:34 and 12:45 on 24 Nov): two LOTS of one
    contract stopped on one day are two stops. A seed keyed by the contract and the day collapsed them (review fix round, mutant M29), so a
    restart after the third stop counted 2 and reopened the day."""
    trips = [_trip(420.0, "long_term_stop", at(10, 52), opened=at(9, 38)),
             _trip(420.0, "long_term_stop", at(12, 49), opened=at(10, 4)),
             _trip(415.0, "long_term_stop", at(13, 36), opened=at(10, 11))]
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (trips, None))
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    _seed_long_term_stops(desk.eng, object(), now=at(14, 0))
    assert stops_today(desk, at(14, 0)) == 3, "two lots of one contract collapsed into one stop"
    held = desk.eng._long_term_stop_hold(at(14, 0))
    assert held is not None and held[0] == "count", held


def test_a_restart_counted_one_stop_per_purchase_of_a_position_bought_in_two_pieces(monkeypatch):
    """The live path keys a stop by the POSITION's open time (`Position.opened_at` stays the first purchase's), and the ledger splits a
    position bought in two pieces into two round trips, one per purchase, each with its own `opened_at` and both with the position's
    `position_opened_at`. A seed keyed by the purchase's own time counted that one stop twice after a restart (review fix round, note 3)."""
    first_buy, second_buy, sold_at = at(9, 50), at(10, 20), at(10, 30)
    occ = occ_of(400.0)
    pieces = [SimpleNamespace(occ_symbol=occ, why_sold={"reason": "long_term_stop"}, closed_at=sold_at, opened_at=first_buy,
                              position_opened_at=first_buy, entry_price=8.0, exit_price=6.3),
              SimpleNamespace(occ_symbol=occ, why_sold={"reason": "long_term_stop"}, closed_at=sold_at, opened_at=second_buy,
                              position_opened_at=first_buy, entry_price=7.8, exit_price=6.3)]
    # what the live path keys the same stop by: the position's own clock, from a real book bought twice and sold flat
    live = desk_with_lots((405.0,), **{COUNT: 3})
    bought(live.pf, occ, 8.0, first_buy)
    bought(live.pf, occ, 7.8, second_buy)
    held_position = live.pf.positions[occ]
    assert held_position.opened_at == first_buy, "the premise: a second purchase keeps the first purchase's clock"
    flat = SimpleNamespace(occ_symbol=occ, opened_at=held_position.opened_at, is_open=False)
    assert live.eng._note_long_term_stop(STOP, flat, sold_at) is True
    live_keys = {key for key in live.eng._long_term_stops if key[0] == occ}
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (pieces, None))
    restarted = desk_with_lots((405.0,), **{COUNT: 3})
    _seed_long_term_stops(restarted.eng, object(), now=at(14, 0))
    assert set(restarted.eng._long_term_stops) == live_keys, "the seed and the live path keyed one stop differently"
    assert stops_today(restarted, at(14, 0)) == 1, "a position bought in two pieces and stopped once counted twice"
    # a trip with no position clock (an old row) falls back to its own `opened_at`, never to nothing
    old = SimpleNamespace(occ_symbol=occ, why_sold={"reason": "long_term_stop"}, closed_at=sold_at, opened_at=first_buy,
                          position_opened_at=None, entry_price=8.0, exit_price=6.3)
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: ([old], None))
    fallback = desk_with_lots((405.0,), **{COUNT: 3})
    _seed_long_term_stops(fallback.eng, object(), now=at(14, 0))
    assert set(fallback.eng._long_term_stops) == {(occ, first_buy)}


def test_a_restart_read_a_naive_stop_stamp(monkeypatch, caplog):
    """A naive datetime is an error, not a default-to-UTC: refused with an ERROR, not counted, and the boot goes on."""
    naive = dt.datetime(2026, 11, 24, 10, 5)
    trips = [_trip(400.0, "long_term_stop", naive)]
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (trips, None))
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    with caplog.at_level(logging.ERROR):
        _seed_long_term_stops(desk.eng, object(), now=at(14, 0))
        desk.eng.seed_long_term_stops({(occ_of(405.0), naive): naive})
    assert stops_today(desk, at(14, 0)) == 0
    assert any("naive" in r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)


@pytest.mark.parametrize("hour, minute", [(19, 30), (23, 59)])
@pytest.mark.parametrize("zone", ["ET", "UTC"])
def test_an_evening_restart_seeded_no_stops_of_the_day(monkeypatch, hour, minute, zone):
    """A restart between 19:00 ET and midnight happens when UTC is already the next day (verifier mutant M09: the seed's "today" taken
    as the UTC date seeded 0 stops of the Eastern day). The application passes `now` in UTC, so both spellings of the same instant are
    tried. At 00:30 ET the next day the same ledger seeds nothing: those stops are yesterday's."""
    # the last stop is at 19:10 ET: its UTC date is already the 25th, so a seed that read the STOP's date in UTC would drop it
    trips = [_trip(400.0, "long_term_stop", at(10, 5)), _trip(405.0, "long_term_stop", at(11, 5)),
             _trip(410.0, "long_term_stop", at(12, 5)), _trip(395.0, "long_term_stop", at(19, 10))]
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (trips, None))

    def instant(moment: dt.datetime) -> dt.datetime:
        return moment if zone == "ET" else moment.astimezone(dt.UTC)

    evening = dt.datetime(2026, 11, 24, hour, minute, tzinfo=ET)
    assert evening.astimezone(dt.UTC).date() == dt.date(2026, 11, 25), "the premise: UTC is already the next day"
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    _seed_long_term_stops(desk.eng, object(), now=instant(evening))
    assert len(desk.eng._long_term_stops) == 4, "an evening restart forgot the day's stops (the UTC date was read as a date of the day)"
    held = desk.eng._long_term_stop_hold(evening)
    assert held is not None and held[0] == "count", held
    next_day = dt.datetime(2026, 11, 25, 0, 30, tzinfo=ET)
    tomorrow = desk_with_lots((400.0,), **{COUNT: 3})
    _seed_long_term_stops(tomorrow.eng, object(), now=instant(next_day))
    assert len(tomorrow.eng._long_term_stops) == 0, "yesterday's stops were seeded into the next Eastern day"


def test_one_bad_round_trip_dropped_every_stop_of_the_day(monkeypatch, caplog):
    """One row the seed cannot read must skip only itself (verifier mutant M24): two aware stops, one trip with a NAIVE close stamp and one
    that is missing its close stamp altogether. The two good stops are seeded; each bad row is said at WARNING or above and skipped."""
    naive = _trip(415.0, "long_term_stop", dt.datetime(2026, 11, 24, 11, 30))
    broken = SimpleNamespace(occ_symbol=occ_of(420.0), why_sold={"reason": "long_term_stop"})          # no `closed_at` at all
    trips = [_trip(400.0, "long_term_stop", at(10, 5)), naive, broken, _trip(405.0, "long_term_stop", at(11, 5))]
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: (trips, None))
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    with caplog.at_level(logging.WARNING):
        _seed_long_term_stops(desk.eng, object(), now=at(14, 0))
    assert stops_today(desk, at(14, 0)) == 2 and len(desk.eng._long_term_stops) == 2, desk.eng._long_term_stops
    said = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("naive close time" in m and occ_of(415.0) in m for m in said), said
    assert any("could not be read" in m and occ_of(420.0) in m for m in said), said
    assert not any("starts at 0" in m for m in said), "one bad row was reported as the whole read failing"


@pytest.mark.parametrize("failure", ["none", "raises"])
def test_an_unreadable_ledger_stopped_the_boot(monkeypatch, caplog, failure):
    """The seed never raises: a ledger that cannot be read seeds nothing (the halt is off for the rest of the day after a restart: the
    fail-open direction of the floor pause's seed) and says so in plain words at WARNING."""
    if failure == "none":
        monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: None)
    else:
        def boom(_conn):
            raise RuntimeError("database is locked")
        monkeypatch.setattr(roundtrips, "read_round_trips", boom)
    desk = desk_with_lots((400.0,), **{COUNT: 3})
    with caplog.at_level(logging.WARNING):
        _seed_long_term_stops(desk.eng, object(), now=at(14, 0))
    assert stops_today(desk, at(14, 0)) == 0
    assert any(r.levelno >= logging.WARNING and "the stop count starts at 0" in r.getMessage() for r in caplog.records), caplog.text


def test_the_stop_seed_was_called_by_the_build():
    """A seed nothing calls is not a feature: `app.build` calls it right after the profit cool-off seed, in a call of its own."""
    app = ast.parse((SRC / "app.py").read_text())
    names = [n.func.id for n in ast.walk(app) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "_seed_long_term_stops" in names


# ===================================================================================== faults
def test_a_stop_count_fault_stopped_the_exit_of_a_lot():
    """A raise in the writer or the reader costs nothing else: the lot is still sold and the cycle completes (a check that could fail
    the cycle would be a new way to stop trading)."""
    class Broken(dict):
        def __setitem__(self, key, value):
            raise RuntimeError("broken memory")

        def values(self):
            raise RuntimeError("broken memory")

    desk = desk_with_lots((400.0,), **{COUNT: 1})
    desk.eng._long_term_stops = Broken()
    result = desk.tick(at(10, 5), LOW)
    occ = occ_of(400.0)
    assert result.sold == [occ], (result.sold, result.errors)
    # the writer's fault was absorbed where it happened: it did not reach the exit's own handler, which would have called the sale
    # "submit failed" and marked its outcome unknown (and held the next exit of the contract back)
    assert occ not in desk.eng._exit_outcome_unknown and occ not in desk.eng._unsent_exit_cycles
    assert not any("submit failed" in line for line in result.exits), result.exits
    # the reader's fault: a memory that holds a stop and cannot be read holds nothing back, and says so rather than raising
    dict.__setitem__(desk.eng._long_term_stops, (occ_of(405.0), at(9, 59)), at(10, 5))
    assert len(dict.values(desk.eng._long_term_stops)) == 1, "the premise: the memory holds a stop the reader cannot read"
    assert desk.eng._long_term_stop_hold(at(10, 6)) is None, "a fault in the reader holds nothing"
    after = desk.tick(at(10, 7), 1.0)
    assert not halted(after.errors), after.errors


# ===================================================================================== what the reader sees
def test_a_halted_candidate_wrote_a_prediction_row_or_a_decision():
    """No priced candidate, no decision, no entry read request and no order for a halted candidate."""
    desk = desk_with_lots((400.0,), **{COUNT: 1})
    desk.tick(at(10, 5), LOW)
    asked = []
    desk.eng.entry_reads = lambda symbols: asked.append(list(symbols))              # type: ignore[assignment]
    result = desk.tick(at(10, 6), 1.0)
    assert halted(result.errors) and result.bought == []
    assert not result.priced_candidates and not result.result.decisions and not result.result.orders
    assert not asked


def test_the_stop_note_was_drawn_red():
    """Both stems are on BOTH lists, in the same order, and read off the producer's own sentence (a producer that changes its wording
    fails here, not silently on the page)."""
    from tbot.web.api import NORMAL_CYCLE_NOTES

    producer = ast.parse((SRC / "engine.py").read_text())
    texts = [n.value for n in ast.walk(producer) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    for stem in (HALT_STEM, PAUSE_STEM):
        assert any(stem in t for t in texts), f"{stem!r} is not a part of a sentence in engine.py"
        assert stem in ROUTINE_CYCLE_NOTES and stem in NORMAL_CYCLE_NOTES
    assert ROUTINE_CYCLE_NOTES == NORMAL_CYCLE_NOTES
    assert ROUTINE_CYCLE_NOTES.index(PAUSE_STEM) == ROUTINE_CYCLE_NOTES.index(HALT_STEM) + 1
    assert ROUTINE_CYCLE_NOTES.index(HALT_STEM) == ROUTINE_CYCLE_NOTES.index("long_term: paused, a lot was sold by the profit floor") + 1
    assert not _is_routine_cycle_note("long_term: halted by something else"), "the stem is wider than the producer"


def test_a_halt_was_filed_as_nothing_worth_buying():
    """A deliberate halt has its own refusal code and a plain name for it; the floor pause keeps the code it has (out of scope)."""
    from tbot.web.api import _SYNTHETIC_REFUSALS, _refusal_plain

    halt = f"{HALT_STEM}3 stop(s) today reached the limit of 3 (long_term_max_stops_per_day); no new long_term entry until the next session"
    pause = f"{PAUSE_STEM}5 trading minutes ago; no new long_term entry (any contract, any side) until 15 trading minutes have passed"
    assert _refusal_code(halt) == _refusal_code(pause) == "LONG_TERM_STOP_HOLD"
    assert "LONG_TERM_STOP_HOLD" in _SYNTHETIC_REFUSALS and _refusal_plain("LONG_TERM_STOP_HOLD")
    assert _refusal_code("long_term: paused, a lot was sold by the profit floor 3 trading minutes ago") == "NO_CANDIDATE"
    assert _refusal_code("long_term: no contract in the delta band") == "NO_CANDIDATE"


# ===================================================================================== the review
def test_the_review_counted_a_halted_day_as_a_full_day():
    """The end-of-day review says how many stops the day had and when, and, from the refusal rows, that the day was cut short:
    'halted after the Nth stop' with the cycles refused. A reader of the day must not take what the strategy did after that as its
    own record."""
    from tbot.research.eod_review import Rejection, stop_hold_lines

    day = DAY
    trips = [SimpleNamespace(venue="webull", why_bought={"strategy": "long_term"}, why_sold={"reason": "long_term_stop"},
                             closed_at=at(h, m), closed_on=day, occ_symbol=occ_of(k))
             for (h, m, k) in ((10, 7, 400.0), (12, 12, 405.0), (12, 40, 410.0))]
    trips.append(SimpleNamespace(venue="webull", why_bought={"strategy": "long_term"}, why_sold={"reason": "operator_manual"},
                                 closed_at=at(11, 0), closed_on=day, occ_symbol=occ_of(395.0)))
    other_day = SimpleNamespace(venue="webull", why_bought={"strategy": "long_term"}, why_sold={"reason": "long_term_stop"},
                                closed_at=at(10, 0) - dt.timedelta(days=1), closed_on=day - dt.timedelta(days=1),
                                occ_symbol=occ_of(415.0))
    refusals = [Rejection(as_of=at(12, 41 + i), rule_code="NO_CANDIDATE",
                          detail=f"{HALT_STEM}3 stop(s) today reached the limit of 3 (long_term_max_stops_per_day); no new long_term entry "
                                 f"until the next session (no entry in {occ_of(395.0)})", contract_id=None) for i in range(4)]
    text = "\n".join(stop_hold_lines([*trips, other_day], refusals, day))
    assert "3 stops" in text and "10:07" in text and "12:12" in text and "12:40" in text, text
    assert "halted after the 3rd stop at 12:40" in text and "4 cycles refused" in text, text
    assert "not the strategy's own record" in text, text
    quiet = "\n".join(stop_hold_lines([trips[0]], [], day))
    assert "1 stop" in quiet and "halted" not in quiet, quiet
    unread = "\n".join(stop_hold_lines(None, None, day))
    assert "not read" in unread, unread
    assert "halted" not in "\n".join(stop_hold_lines(trips, None, day)).replace("not read", ""), \
        "a refusal table that could not be read was reported as no halt"
