"""LONG-TERM-PROFIT-FLOOR fix round (24 Nov 2026): a floor sale is followed by no re-buy and no new ``long_term`` entry for a while.
Every test is named after the mistake. The review (`REVIEW-FLOOR`, finding 1) found two holes the floor itself opens:

(a) **The same contract.** A floor sale AT the price paid is a round trip of exactly 0.0 (gross), which the loss cool-off
(`Portfolio.closed_at_a_loss_since`, `< 0.0`) does not hold, and the floor is in neither profit re-buy set: the contract was bought
back at its ask in the same tick, paying the entry spread twice for one idea. The fix: ``REBUY_HOLD_ANY_RESULT`` (the floor), which joins
the 15-trading-minute re-buy hold whatever the result, and is NOT in the NEEDS_A_GAIN or GAIN sets (the in-cycle retry under the price
paid must stay allowed).

(b) **Any new entry.** In a 24-minute oscillation of 15% every floor sale was followed by an entry in the same cycle (5 entries and 3
floor sales against 2 entries and 0 sales with the floor off); a neighbouring strike, or the other side, was bought the moment the
sold one was held. The fix: after a floor sale no new ``long_term`` entry (any contract, any side) for ``long_term_profit_floor_pause_min``
trading minutes (default 15; 0 is off), refused where the last-entry buffer of the same-day sale is, said as a routine note, and
remembered across a restart from the ledger's floor sales of the day.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import math
import pathlib
from types import SimpleNamespace

import pytest

from tbot.app import _note_long_term
from tbot.engine import ROUTINE_CYCLE_NOTES, Engine, _is_routine_cycle_note
from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import pick_contract, profile_from_config
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_held_read_engine import SpyBroker
from tests.test_long_term_exit_isolation import bought, engine_for, ladder_at, snapshot_of
from tests.test_long_term_same_day import CFG_ON
from tests.test_risk_rules import quote

DAY = dt.date(2026, 11, 24)
EXPIRY = dt.date(2026, 12, 18)
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
ON = "long_term_profit_floor_enabled"
PAUSE = "long_term_profit_floor_pause_min"
# strike -> (bid at factor 1.0, delta): five call strikes, the held one first
BASE = {400.0: 8.00, 405.0: 7.60, 410.0: 7.20, 395.0: 8.40, 415.0: 6.80}
DELTA = {400.0: .35, 405.0: .33, 410.0: .31, 395.0: .37, 415.0: .29}


def at(hour: int, minute: int, second: int = 0) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, hour, minute, second, tzinfo=ET)


def occ_of(strike: float) -> str:
    return f"TSLA261218C{int(strike * 1000):08d}"


class Desk:
    """One paper engine over a chain of five call strikes whose bids move with ``factor`` (every strike by the same factor), a
    proposer that, as the app does, takes the first strike that is not held and not on a re-buy cool-off (through
    ``result.cooled_off``) and proposes it as a ``long_term`` BUY, and the real hook that writes the long_term log."""

    def __init__(self, *, config_extra: dict | None = None, half_spread: float = 0.10, lot: float | None = None) -> None:
        self.cfg = {**CFG_ON, **(config_extra or {})}
        self.half = half_spread
        self.now, self.factor = at(10, 0), 1.0
        self.pf = Portfolio(starting_cash=5000.0)
        self.ltlog = LongTermLog(path=None)
        self.profile = profile_from_config(self.cfg)
        self.eng = engine_for(
            self.pf, self.chain(), now=self.now, config=self.cfg, fetch_chain=lambda _n: self.chain(),
            marks=self.marks, exit_rules=ExitRules(first_concession_ticks=3), broker=SpyBroker(clock=self.now),
            long_term_lot=lambda pos: self.ltlog.lot_side(pos) is not None, propose=self.propose,
            on_order=lambda o: _note_long_term(self.ltlog, o))
        if lot is not None:                      # a lot already held in the first strike, bought at ``lot``
            bought(self.pf, occ_of(400.0), lot, at(9, 59))
            self.ltlog.note_entry(DAY, occ=occ_of(400.0), filled_at=at(9, 59), side="call", qty=1)

    def bid(self, strike: float) -> float:
        return round(BASE[strike] * self.factor - self.half, 2)

    def chain(self):
        quotes = [quote(occ_symbol=occ_of(k), expiry=EXPIRY, strike=k, bid=self.bid(k), ask=round(self.bid(k) + 2 * self.half, 2),
                        last=round(BASE[k] * self.factor, 2), delta=DELTA[k], open_interest=500, quoted_at=self.now)
                  for k in BASE]
        return snapshot_of(*quotes, at=self.now)

    def marks(self):
        return {p.occ_symbol: round(BASE[float(p.occ_symbol[-8:]) / 1000] * self.factor, 2) for p in self.pf.open_positions}

    def propose(self, snap, _clusters, result):
        held = {p.occ_symbol for p in self.pf.open_positions}
        pick = pick_contract(snap.quotes, "up", asof=self.now.date(), config=self.cfg, profile=self.profile, held=held,
                             cooled_off=result.cooled_off)
        if pick is None:
            return []
        return [OrderIntent(legs=[Leg(quote=pick, side=Side.BUY)], quantity=1, limit_price=pick.ask, submitted_at=self.now,
                            profit_target=100.0, quote_age_s=5.0, underlying_age_s=5.0,
                            meta={"strategy": "long_term", "direction": "up"})]

    def tick(self, now: dt.datetime, factor: float):
        self.now, self.factor = now, factor
        self.eng.broker._clock = now
        self.eng.ladder = ladder_at(now)
        n_before = len(self.eng.broker.submitted)
        before = {p.occ_symbol for p in self.pf.open_positions}
        result = self.eng.tick(now)
        after = {p.occ_symbol for p in self.pf.open_positions}
        # a BUY is an order the broker was handed this tick (a same-contract re-buy would hide in a set difference); a floor
        # sale is an exit line of the cycle
        return SimpleNamespace(
            result=result, errors=result.errors, exits=result.exits, cooled_off=result.cooled_off,
            priced_candidates=result.priced_candidates,
            bought=sorted(i.legs[0].quote.occ_symbol for i, _k in self.eng.broker.submitted[n_before:]
                          if i.legs[0].side is Side.BUY),
            sold=sorted(before - after),
            floor_sold=sorted(line.split()[0] for line in result.exits if " long_term_profit_floor" in line))


# ============================================================================================ (a) the same contract
def test_a_floor_sale_at_the_price_paid_was_bought_back_the_same_cycle():
    """The held lot was paid 8.00 and the bid falls to exactly 8.00: the sale is a round trip of 0.0, which the loss cool-off does
    not hold. The very same contract must be refused in the same cycle, by the re-buy hold (the pause is off here to isolate it)."""
    desk = Desk(config_extra={PAUSE: 0.0}, lot=8.00)
    desk.tick(at(10, 1), 1.10)                         # bid 8.70: +8.75%, below the arm
    desk.tick(at(10, 2), 1.12)                         # bid 8.86: +10.75%, armed
    # the bid falls to 8.00 exactly (the price paid): 8.00 * 1.0125 - 0.10 == 8.00
    result = desk.tick(at(10, 3), 8.10 / 8.00)
    occ = occ_of(400.0)
    assert occ in result.floor_sold, "the premise: the floor sold the lot"
    assert desk.eng.last_exit_look[occ][0] == "long_term_profit_floor"
    assert desk.pf.positions[occ].last_round_trip == 0.0, "the premise: a round trip of exactly zero"
    assert occ not in desk.pf.closed_at_a_loss_since(at(9, 0)), "the premise: the loss cool-off does not hold it"
    assert occ not in result.bought, "the contract was bought back in the cycle of its floor sale"
    assert not desk.pf.positions[occ].is_open
    held = desk.eng.cooled_off(at(10, 3))
    assert occ in held and held[occ].kind == "profit", held
    assert "sold by the profit floor" in held[occ].detail, held[occ].detail
    assert occ in result.cooled_off, "the proposer was not told to skip the contract (the app passes this to the picker)"


def test_the_rebuy_hold_after_a_floor_sale_ended_with_the_window():
    desk = Desk(config_extra={PAUSE: 0.0}, lot=8.00)
    desk.tick(at(10, 2), 1.12)
    desk.tick(at(10, 3), 8.10 / 8.00)
    occ = occ_of(400.0)
    assert occ in desk.eng.cooled_off(at(10, 17, 59))
    assert occ not in desk.eng.cooled_off(at(10, 18, 30)), "free after 15 trading minutes"


def test_the_floor_was_added_to_a_gain_set_by_the_rebuy_fix():
    """The fix must not put the floor in the sets that stop the in-cycle retry under the price paid (a floor sale is struck AT or
    BELOW the price paid by construction), nor in the sets that say a sale was a profit."""
    assert frozenset({lte.LongTermExitReason.PROFIT_FLOOR}) == lte.REBUY_HOLD_ANY_RESULT
    from tbot import engine as engine_module

    for reason in lte.REBUY_HOLD_ANY_RESULT:
        assert reason not in engine_module._ALL_GAIN_REASONS
        assert reason not in engine_module._ALL_COOLOFF_NEEDS_A_GAIN
        assert reason not in lte.COOLOFF_AFTER_PROFIT and reason not in lte.COOLOFF_NEEDS_A_GAIN


def test_the_retry_after_a_floor_sale_declined_remembered_nothing_for_the_rebuy():
    """The in-cycle retry (``_retry_exit_in_cycle``) has its own copy of the re-buy memory: a floor sale that fills only on the
    retry joins the hold too."""
    src = (SRC / "engine.py").read_text()
    assert src.count("or decision.reason in long_term_exits.REBUY_HOLD_ANY_RESULT") == 2, \
        "the first sale and the in-cycle retry must both write the hold"


def test_a_restart_forgot_the_contract_a_floor_sale_had_just_closed(monkeypatch):
    """The memory is in the process, so the ledger gives it back: ``_seed_profit_cooloff`` reads the floor's reason and seeds the
    re-buy hold WITHOUT the needs-a-gain test (a floor sale is at most break-even), and the pause."""
    import tbot.storage.roundtrips as roundtrips
    from tbot.app import _seed_profit_cooloff

    now = at(10, 5)
    occ = occ_of(400.0)
    trip = SimpleNamespace(occ_symbol=occ, why_sold={"reason": "long_term_profit_floor"}, closed_at=at(10, 2),
                           entry_price=8.10, exit_price=7.95)             # sold UNDER the price paid
    stop = SimpleNamespace(occ_symbol=occ_of(405.0), why_sold={"reason": "long_term_stop"}, closed_at=at(10, 3),
                           entry_price=8.0, exit_price=6.4)
    old = SimpleNamespace(occ_symbol=occ_of(410.0), why_sold={"reason": "long_term_profit_floor"},
                          closed_at=at(10, 2) - dt.timedelta(days=1), entry_price=7.0, exit_price=7.0)
    monkeypatch.setattr(roundtrips, "read_round_trips", lambda _conn: ([trip, stop, old], None))
    desk = Desk()
    assert desk.eng.cooled_off(now) == {} and desk.eng._profit_floor_pause_left(now) is None, "premise: a fresh process"
    _seed_profit_cooloff(desk.eng, object(), now=now)
    assert set(desk.eng.cooled_off(now)) == {occ}, "the floor's contract is held; a stop and yesterday's sale are not"
    assert desk.eng._profit_floor_pause_left(now) is not None


# ====================================================================================== (b) any new entry
def test_a_new_long_term_entry_was_opened_in_the_cycle_of_a_floor_sale(caplog):
    """The lot is sold by the floor at 10:03; a neighbouring strike is proposed in the same cycle and refused, with a routine note,
    and the cycle that follows 14 minutes later is refused too; at 15 trading minutes the entry goes out."""
    desk = Desk(lot=8.00)
    desk.tick(at(10, 2), 1.12)
    with caplog.at_level(logging.INFO):
        result = desk.tick(at(10, 3), 8.10 / 8.00)
    assert result.floor_sold == [occ_of(400.0)] and result.bought == [], (result.floor_sold, result.bought, result.errors)
    notes = [e for e in result.errors if "profit floor" in e and "paused" in e]
    assert notes and all(_is_routine_cycle_note(e) for e in notes), result.errors
    assert not result.priced_candidates, "a refused candidate is dropped before it is priced (no prediction row)"
    inside = desk.tick(at(10, 17), 1.0)
    assert inside.bought == [], inside.errors
    free = desk.tick(at(10, 18, 30), 1.0)
    assert len(free.bought) == 1, free.errors


def test_the_pause_after_a_floor_sale_held_back_a_candidate_of_another_strategy():
    """Only ``long_term``: another proposer's candidate in the same cycle is not refused by this gate."""
    desk = Desk(lot=8.00, config_extra={"opening_drive_mode": "act"})
    desk.tick(at(10, 2), 1.12)
    sale = desk.tick(at(10, 3), 8.10 / 8.00)
    assert sale.floor_sold, "the premise"
    assert desk.eng._profit_floor_pause_left(at(10, 3)) is not None
    cand = quote(occ_symbol=occ_of(405.0), expiry=EXPIRY, strike=405.0, bid=1.39, ask=1.41, last=1.40, delta=0.35, open_interest=500)
    intent = OrderIntent(legs=[Leg(quote=cand, side=Side.BUY)], quantity=1, limit_price=1.42, submitted_at=at(10, 4),
                         profit_target=cand.round_trip_friction() * 10, quote_age_s=60.0, underlying_age_s=5.0,
                         meta={"strategy": "opening_drive"})
    desk.eng.propose = lambda *_a: [intent]
    result = desk.tick(at(10, 4), 1.0)
    assert not any("paused" in e and "profit floor" in e for e in result.errors), result.errors


@pytest.mark.parametrize("extra, why", [
    ({PAUSE: 0.0}, "pause 0 is off"),
    ({ON: False}, "the floor is off: the pause is active only while the floor is"),
    ({"profile": "prod"}, "not the paper profile"),
])
def test_the_pause_ran_while_it_was_off(extra, why):
    desk = Desk(lot=8.00, config_extra=extra)
    desk.eng._profit_floor_sales[occ_of(400.0)] = at(10, 3)             # as if the floor had just sold the lot
    assert desk.eng._profit_floor_pause_left(at(10, 3)) is None, why


def test_the_pause_after_a_floor_sale_reached_into_the_next_session():
    desk = Desk()
    desk.eng._profit_floor_sales[occ_of(400.0)] = at(15, 58)       # 2 trading minutes before the bell
    next_day = at(9, 31) + dt.timedelta(days=1)                   # 1 trading minute after the next open: 3 trading minutes apart
    assert desk.eng._profit_floor_pause_left(next_day) is None, "a night is not a thesis restarted: same session only"


def test_the_pause_was_not_the_latest_floor_sale():
    """Two floor sales, the pause runs from the LATER one (the 10:21 and 10:22 sales of the review)."""
    desk = Desk()
    desk.eng._profit_floor_sales[occ_of(405.0)] = at(10, 21)
    desk.eng._profit_floor_sales[occ_of(400.0)] = at(10, 22)
    assert desk.eng._profit_floor_pause_left(at(10, 36)) is not None
    assert desk.eng._profit_floor_pause_left(at(10, 37, 30)) is None


# ----------------------------------------------------------------------------------- the one-session simulation
def osc(i: int, period: int = 24, up: float = 0.15, down: float = -0.01) -> float:
    """Rises linearly to 1+up over half the period and falls back to 1+down over the other half (the review's path)."""
    ph = i % period
    half = period / 2
    return 1 + (up * ph / half if ph <= half else up + (down - up) * (ph - half) / half)


def simulate(floor_on: bool, **extra):
    desk = Desk(config_extra={ON: floor_on, **extra})
    buys, sales = [], []
    for i in range(320):
        now = at(10, 0) + dt.timedelta(minutes=i)
        if now.time() >= dt.time(15, 20):
            break
        result = desk.tick(now, osc(i))
        buys += [(now, o) for o in result.bought]
        sales += [(now, o) for o in result.floor_sold]
    return buys, sales, desk


def test_a_floor_sale_was_followed_by_a_new_entry_in_the_same_cycle():
    """The review's one-session oscillation (five strikes, $0.20 spread, 24-minute swings of 15%, a $2,000 envelope: two lots at
    most). Floor off: 2 entries, no sale. Floor on, before this fix: 5 entries and 3 floor sales, each sale answered by an entry in its
    own cycle. Now: never an entry in the cycle of a floor sale, none inside the pause after one, and no more entries than the floor-off
    run plus the floor sales."""
    off_buys, off_sales, _ = simulate(False)
    assert off_sales == [] and len(off_buys) == 2, (off_buys, off_sales)
    buys, sales, _desk = simulate(True)
    assert sales, "the premise: the oscillation reaches the floor"
    sale_times = [t for t, _ in sales]
    for t, _occ in buys:
        assert t not in sale_times, f"an entry in the cycle of a floor sale: {t:%H:%M}"
        for s in sale_times:
            assert not (s <= t < s + dt.timedelta(minutes=15)), f"an entry {t:%H:%M} inside the pause after a sale {s:%H:%M}"
    assert len(buys) <= len(off_buys) + len(sales), (len(buys), len(off_buys), len(sales))


def test_the_pause_of_zero_gave_back_the_review_s_churn():
    """The control: with the pause at 0 (and the re-buy hold only) the same path buys in the cycles of floor sales, which is what the
    pause is for. A test of the test: it must see the churn when the pause is off."""
    buys, sales, _desk = simulate(True, **{PAUSE: 0.0})
    sale_times = {t for t, _ in sales}
    assert sales and any(t in sale_times for t, _ in buys), "the control path no longer shows the churn the pause prevents"


# ---------------------------------------------------------------------------------- the reader, the key, the texts
def test_the_pause_reader_read_a_bad_value_as_no_pause():
    f = lte.profit_floor_pause_min
    assert f({}) == 0.0, "a configuration without the key (a frozen rule from before) has no pause"
    assert f({PAUSE: 15.0}) == 15.0 and f({PAUSE: 0.0}) == 0.0 and f({PAUSE: 60}) == 60.0
    for bad in (-1.0, 61.0, math.nan, math.inf, True, "15", None):
        assert f({PAUSE: bad}) == lte.PROFIT_FLOOR_PAUSE_DEFAULT_MIN, bad          # unknown restrains: the shipped value


def test_the_pause_default_drifted_from_the_reentry_window():
    from tbot.config import DEFAULTS

    assert DEFAULTS[PAUSE] == 15.0 == lte.PROFIT_FLOOR_PAUSE_DEFAULT_MIN == DEFAULTS["reentry_after_profit_cooloff_minutes"]


def test_the_pause_note_was_drawn_red():
    """A routine note on both lists (the engine's and the page's), read off the producer: a producer that changes its wording fails."""
    from tbot.web.api import NORMAL_CYCLE_NOTES

    producer = ast.parse((SRC / "engine.py").read_text())
    texts = [n.value for n in ast.walk(producer) if isinstance(n, ast.Constant) and isinstance(n.value, str)
             and "was sold by the profit floor" in n.value]
    assert texts, "the producer's sentence is not in engine.py"
    stem = "long_term: paused, a lot was sold by the profit floor"
    assert stem in ROUTINE_CYCLE_NOTES and stem in NORMAL_CYCLE_NOTES
    assert any(stem in t for t in texts), "the stem is not a part of the producer's sentence"
    assert ROUTINE_CYCLE_NOTES == NORMAL_CYCLE_NOTES


def test_the_pause_was_not_a_field_of_the_engine():
    assert "_profit_floor_sales" in {f.name for f in dataclasses.fields(Engine)}
