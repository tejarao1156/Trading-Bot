"""LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the engine's memory of each lot's highest fresh printed bid, and the rung through
``Engine._run_exits``. Every test is named after the mistake it prevents.

The four things CLAUDE.md asks for: *writer and cycle* ``Engine._profit_floor_peak``, once per held ``long_term`` lot per
cycle in the exit stage (never for another strategy's lot, never for a lot a manual Sell is selling); *reader*
``long_term_exits.decide(floor_peak=...)``, the snapshot of the lot, the exit look and the manual-Sell verdict line;
*across a restart* the memory is lost and NOT re-derived (a lot is not armed until a fresh printed bid reaches the arm
level in THIS process); *which venue* the key is (venue, contract, fill time), the key of the loser cut's and the give-back's
memories.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import pathlib

import pytest

from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitReason, ExitRules
from tbot.risk.portfolio import Portfolio
from tests._order_sites import assert_order_sites
from tests.test_held_read_engine import (
    OCC as HELD_OCC,
)
from tests.test_held_read_engine import (
    OPEN as HELD_OPEN,
)
from tests.test_held_read_engine import (
    PAID as HELD_PAID,
)
from tests.test_held_read_engine import (
    Clock,
    Reads,
    SpyBroker,
    build,
    held_read,
    result_of,
    sold,
)
from tests.test_long_term_exit_isolation import bought, engine_for, snapshot_of
from tests.test_long_term_same_day import CFG_ON
from tests.test_risk_rules import quote

DAY = dt.date(2026, 11, 24)
EXPIRY = dt.date(2026, 12, 18)
OCC = "TSLA261218C00400000"
PAID = 8.00
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
FLOOR_ON = "long_term_profit_floor_enabled"


def at(hour: int, minute: int, second: int = 0) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, hour, minute, second, tzinfo=ET)


class Rig:
    """One engine over one ``long_term`` lot bought at 8.00 at 10:00 ET, ticked at times and bids the test chooses. The chain
    answers a snapshot stamped at the tick, so the quote is as fresh as the tick unless a test says otherwise."""

    def __init__(self, *, config_extra: dict | None = None, opened: dt.datetime | None = None, paid: float = PAID,
                 stale_by_s: float = 0.0) -> None:
        self.now, self.bid, self.stale_by_s = at(11, 0), paid, stale_by_s
        self.pf = Portfolio(starting_cash=5000.0)
        self.opened = opened or at(10, 0)
        bought(self.pf, OCC, paid, self.opened)
        self.ltlog = LongTermLog(path=None)
        self.ltlog.note_entry(self.opened.astimezone(ET).date(), occ=OCC, filled_at=self.opened, side="call", qty=1)
        self.config = {**CFG_ON, **(config_extra or {})}
        self.eng = self._engine()

    def _snapshot(self):
        q = quote(occ_symbol=OCC, expiry=EXPIRY, strike=400.0, bid=self.bid, ask=round(self.bid + 0.10, 2),
                  last=self.bid + 0.05, delta=0.35, open_interest=500)
        if self.stale_by_s:
            # the venue's own stamp of the quote is old: the age the exit stage reads is the worse of it and the book's
            q = dataclasses.replace(q, quoted_at=self.now - dt.timedelta(seconds=self.stale_by_s))
        return snapshot_of(q, at=self.now)

    def _engine(self) -> Engine:
        return engine_for(self.pf, self._snapshot(), now=self.now, config=self.config,
                          fetch_chain=lambda _n: self._snapshot(),
                          marks=lambda: {OCC: round(self.bid + 0.05, 2)},
                          exit_rules=ExitRules(first_concession_ticks=3),
                          broker=SpyBroker(clock=self.now),
                          long_term_lot=lambda pos: self.ltlog.lot_side(pos) is not None)

    def restart(self) -> Engine:
        """A new process: the same book and the same lot, a new ``Engine`` with no memory of any peak."""
        self.eng = self._engine()
        self.eng.process_started_at = self.now + dt.timedelta(seconds=1)
        return self.eng

    def tick(self, hour: int, minute: int, bid: float, second: int = 0):
        self.now, self.bid = at(hour, minute, second), bid
        return self.eng.tick(self.now)

    @property
    def look(self):
        return self.eng.last_exit_look.get(OCC, (None, None))

    @property
    def held(self) -> bool:
        return any(p.occ_symbol == OCC and p.quantity > 0 for p in self.pf.open_positions)


# ========================================================================================= the rung through the engine
def test_a_lot_up_ten_percent_and_back_at_its_price_paid_was_held_through_the_engine():
    rig = Rig()
    rig.tick(11, 0, 8.90)                                    # +11.25%: armed, and not sold (the floor is below the arm)
    assert rig.held and rig.look[0] == str(ExitReason.HOLD), rig.look
    rig.tick(11, 1, 8.40)                                    # +5%: armed lot, above the price paid
    assert rig.held and rig.look[0] == str(ExitReason.HOLD), rig.look
    rig.tick(11, 2, 8.00)                                    # back at the price paid: the floor
    assert not rig.held, rig.look
    assert rig.look[0] == "long_term_profit_floor", rig.look
    assert "8.90" in rig.look[1], "the detail says the peak"


def test_a_lot_that_never_reached_the_arm_was_sold_by_the_floor_through_the_engine():
    rig = Rig()
    rig.tick(11, 0, 8.70)                                    # +8.75%: below the arm
    rig.tick(11, 1, 8.00)
    assert rig.held and rig.look[0] == str(ExitReason.HOLD), rig.look


def test_the_stop_and_the_target_kept_their_labels_for_an_armed_lot_through_the_engine():
    """The shipped default stop is 20% (the 15% is a settings row): an armed lot under its price paid but above the stop is the
    floor's, a lot at the stop keeps ``long_term_stop`` and a lot at the target keeps ``long_term_target``."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    rig.tick(11, 1, 6.80)                                    # -15%: under the price paid, above the 20% stop: the floor
    assert rig.look[0] == "long_term_profit_floor" and not rig.held, rig.look
    rig = Rig()
    rig.tick(11, 0, 8.90)
    rig.tick(11, 1, 6.40)                                    # exactly -20%: the stop keeps its label
    assert rig.look[0] == "long_term_stop" and not rig.held, rig.look
    rig2 = Rig(config_extra={"long_term_stop_fraction": 0.15})
    rig2.tick(11, 0, 8.90)
    rig2.tick(11, 1, 6.80)                                   # exactly -15% with the settings row of 24 Nov
    assert rig2.look[0] == "long_term_stop" and not rig2.held, rig2.look
    rig3 = Rig()
    rig3.tick(11, 0, 8.90)
    rig3.tick(11, 1, 9.20)
    assert rig3.look[0] == "long_term_target" and not rig3.held, rig3.look


def test_a_same_day_sale_inside_the_flatten_window_was_labelled_a_floor_sale_through_the_engine():
    rig = Rig()
    rig.tick(15, 20, 8.90)
    rig.tick(15, 41, 8.00)                                   # inside the 15:40 window: the same-day sale, must-fill
    assert rig.look[0] == "long_term_session_end" and not rig.held, rig.look


# ========================================================================================= the memory, the switch, the restart
def test_a_floor_state_was_kept_with_the_switch_off():
    """Switch off, or not the exact paper profile: nothing is read, kept or written, and the exit look is the old one."""
    for extra in ({FLOOR_ON: False}, {"profile": "prod"}, {"profile": "Paper"}, {"profile": None}):
        rig = Rig(config_extra=extra)
        rig.tick(11, 0, 8.90)
        rig.tick(11, 1, 8.00)
        assert rig.eng._profit_floor_peaks == {}, (extra, rig.eng._profit_floor_peaks)
        assert rig.held and rig.look[0] == str(ExitReason.HOLD), (extra, rig.look)
        assert "profit floor" not in rig.look[1], (extra, rig.look)
        assert "floor_peak" in rig.eng.long_term_exit_snapshots()[OCC]
        assert rig.eng.long_term_exit_snapshots()[OCC]["floor_peak"] is None, extra


def test_a_stale_quote_armed_a_lot():
    """A quote older than 30 s arms nothing and a lot is not sold off one: the memory reads the very bid ``decide`` reads."""
    rig = Rig(stale_by_s=600.0)
    rig.tick(11, 0, 8.90)
    assert rig.eng._profit_floor_peaks.get((rig.pf.positions[OCC].venue or "unknown", OCC, rig.opened)) is None
    rig.stale_by_s = 0.0
    rig.tick(11, 1, 8.00)                                    # fresh, at the price paid, but never armed by a fresh bid
    assert rig.held and rig.look[0] == str(ExitReason.HOLD), rig.look


def test_a_lot_armed_by_a_held_read_was_not_armed():
    """The in-cycle held read (HELD-WATCH-ACT) supplies the exit stage's quote when the chain has none: its fresh printed bid
    arms the lot exactly like a chain bid, and a later read at the price paid sells it."""
    clock = Clock()
    first = Reads(result_of(held_read(bid=HELD_PAID * 1.11, ask=HELD_PAID * 1.11 + 0.20)))
    eng, pf, broker, _ = build(reads=first, clock=clock, long_term_profit_floor_enabled=True)
    eng.tick(HELD_OPEN)
    assert first.calls == [[HELD_OCC]] and not sold(broker), "armed, not sold"
    assert any(v is not None for v in eng._profit_floor_peaks.values()), "the held read did not arm the lot"
    # a minute later: the venue's own read says the bid is back at the price paid
    clock.advance(60.0)
    later = HELD_OPEN + dt.timedelta(minutes=1)
    eng.held_reads = Reads(result_of(held_read(bid=HELD_PAID, ask=HELD_PAID + 0.20,
                                               received=clock.wall)))
    eng.tick(later)
    assert sold(broker), eng.last_exit_look
    intent, _key = broker.submitted[0]
    assert intent.meta["reason"] == "long_term_profit_floor", intent.meta["reason"]
    assert pf.positions[HELD_OCC].is_open is False


def test_a_stale_held_history_quote_armed_a_lot():
    """The chain book carries only an old quote (4,929 s) of the contract: it arms nothing."""
    clock = Clock()
    reads = Reads(None, clock=clock)
    eng, _pf, broker, _ = build(reads=reads, clock=clock, long_term_profit_floor_enabled=True,
                                mode="off")
    eng.tick(HELD_OPEN)
    assert not any(v is not None for v in eng._profit_floor_peaks.values())
    assert not sold(broker)


def test_a_restart_invented_an_armed_lot(caplog):
    """The memory is lost across a restart and NOT re-derived: the lot was armed at +11% by the previous process, the new one
    reads the price paid and HOLDS (today's rules: the target and the stop). It says so once, at INFO. A fresh printed bid at
    the arm level in the new process arms it again."""
    rig = Rig()
    rig.tick(11, 0, 8.90)                                    # armed by the old process
    assert rig.eng._profit_floor_peaks
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        rig.restart()
        rig.tick(11, 2, 8.00)
        rig.tick(11, 3, 8.00)
    assert rig.held and rig.look[0] == str(ExitReason.HOLD), rig.look
    assert "not armed" in rig.look[1], rig.look
    said = [r.getMessage() for r in caplog.records if "before this process started" in r.getMessage()]
    assert len(said) == 1 and OCC in said[0] and "unknown" in said[0], said
    rig.tick(11, 4, 8.90)                                    # the new process sees the arming bid itself
    rig.tick(11, 5, 8.00)
    assert not rig.held and rig.look[0] == "long_term_profit_floor", rig.look


def test_a_reopened_contract_inherited_the_peak():
    """A contract that leaves the book and is bought again is a NEW lot with its own fill time: it starts with no peak."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    assert rig.eng._profit_floor_peaks
    from tbot.broker.base import Fill

    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=8.90, fees=0.0, filled_at=at(11, 1), spread_at_fill=0.04),
                      fill_key="sell-x")
    rig.tick(11, 1, 8.90)                                    # the exit stage runs on an empty book and prunes
    assert rig.eng._profit_floor_peaks == {}, rig.eng._profit_floor_peaks
    bought(rig.pf, OCC, PAID, at(11, 2))
    rig.ltlog.note_entry(DAY, occ=OCC, filled_at=at(11, 2), side="call", qty=1)
    rig.tick(11, 3, 8.00)
    assert rig.held and rig.look[0] == str(ExitReason.HOLD), "the new lot inherited the old lot's peak"


def test_another_strategys_lot_was_given_a_peak():
    """The floor is this strategy's. A lot the long_term hook does not claim is decided by ``should_exit`` and has no memory."""
    rig = Rig()
    rig.eng.long_term_lot = None
    rig.tick(11, 0, 8.90)
    assert rig.eng._profit_floor_peaks == {}


def test_a_lot_with_no_fill_time_or_no_price_or_no_quantity_was_given_a_peak():
    """Only a long lot with a known fill time and a price paid is watched; anything else is unknown and nothing is kept."""
    from types import SimpleNamespace

    rig = Rig()
    q = quote(occ_symbol=OCC, expiry=EXPIRY, strike=400.0, bid=8.90, ask=9.00, last=8.95, delta=0.35,
              open_interest=500)
    for pos in (SimpleNamespace(occ_symbol=OCC, venue="v", opened_at=None, avg_cost=8.0, quantity=1),
                SimpleNamespace(occ_symbol=OCC, venue="v", opened_at=at(10, 0), avg_cost=0.0, quantity=1),
                SimpleNamespace(occ_symbol=OCC, venue="v", opened_at=at(10, 0), avg_cost=8.0, quantity=-1),
                SimpleNamespace(occ_symbol=OCC, venue="v", opened_at=at(10, 0), avg_cost=8.0, quantity=0)):
        assert rig.eng._profit_floor_reading(pos, sellable=8.90, quote=q, quote_age_s=2.0) == (None, None)
    assert rig.eng._profit_floor_peaks == {}


def test_the_floor_build_added_an_order_site():
    """The money-path structural counts at ``c349e90f``: engine `broker.submit(` 3 and `OrderIntent(` 2, app 0 and 4. The
    floor sale is a decision of ``decide`` that goes into the existing SELL leg."""
    engine = (SRC / "engine.py").read_text()
    app = (SRC / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)


def test_the_floor_reason_was_filed_as_a_profit_sale():
    """In neither re-buy cool-off set (the engine's union of the two modules' sets), so an in-cycle retry may be offered
    under the price paid: a sale AT the floor realises a loss of the spread and the fees."""
    from tbot import engine as engine_module

    assert lte.LongTermExitReason.PROFIT_FLOOR not in engine_module._ALL_GAIN_REASONS
    assert lte.LongTermExitReason.PROFIT_FLOOR not in engine_module._ALL_COOLOFF_AFTER_PROFIT
    assert lte.LongTermExitReason.PROFIT_FLOOR not in engine_module._ALL_COOLOFF_NEEDS_A_GAIN


def test_a_floor_sale_was_bought_back_in_the_same_tick():
    """A floor sale that realises a LOSS (the bid fell through the price paid before the cycle read it: lot 17 of 23 Nov
    sold at 7.10 on 7.25) is held by the loss cool-off (``closed_at_a_loss_since``), and the floor is not in the PROFIT
    cool-off, and it is in the floor's own re-buy hold."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    rig.tick(11, 1, 7.60)                                    # -5%: under the price paid, above the 20% stop
    assert not rig.held and rig.look[0] == "long_term_profit_floor"
    assert OCC in rig.pf.closed_at_a_loss_since(at(9, 0)), "the sale is not a loss, so the loss cool-off would not hold it"
    # the floor's own re-buy hold (REBUY_HOLD_ANY_RESULT, fix round): the contract is in the re-buy memory whatever the result,
    # and the floor is still in none of the profit-sale sets (`test_the_floor_reason_was_filed_as_a_profit_sale`)
    assert OCC in rig.eng._profit_taken_at


def test_a_floor_sale_at_exactly_the_price_paid_was_not_held_by_the_loss_cooloff():
    """The loss cool-off reads the round trip's GROSS result (``Position.last_round_trip``, fill prices, fees left out), and a sale
    filled exactly at the price paid is 0.0, which is not below zero: it does not hold that contract. The floor therefore carries its own
    re-buy hold, whatever the result (``REBUY_HOLD_ANY_RESULT``, ``tests/test_long_term_profit_floor_rebuy.py``): this pins the premise
    the fix rests on, so that a change in the loss cool-off's reading is a decision and not an accident."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    rig.tick(11, 1, 8.00)
    assert not rig.held and rig.look[0] == "long_term_profit_floor"
    assert rig.pf.positions[OCC].last_round_trip == 0.0
    assert OCC not in rig.pf.closed_at_a_loss_since(at(9, 0))
    assert OCC in rig.eng.cooled_off(at(11, 1)), "the floor's own re-buy hold must hold what the loss cool-off does not"


def test_a_floor_sale_went_out_as_an_ordinary_offer():
    """The first concession (3 ticks under the printed bid), not the doubled concession of a must-fill reason."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    rig.tick(11, 1, 8.00)
    assert rig.look[0] == "long_term_profit_floor"
    [(intent, _key)] = rig.eng.broker.submitted
    assert intent.meta["reason"] == "long_term_profit_floor", intent.meta
    assert intent.meta["concession_ticks"] == 3, intent.meta
    assert intent.limit_price == pytest.approx(7.85), intent.limit_price     # 8.00 printed bid less three nickel ticks


# ========================================================================================= the readers of the memory
def test_the_snapshot_did_not_carry_the_floor_peak():
    """The parameter-candidate test reads ``Engine.long_term_exit_snapshots``: each lot's snapshot carries its ``floor_peak``."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    assert rig.eng.long_term_exit_snapshots()[OCC]["floor_peak"] == pytest.approx(8.90)
    rig.tick(11, 1, 8.40)
    assert rig.eng.long_term_exit_snapshots()[OCC]["floor_peak"] == pytest.approx(8.90), "a lower bid kept the peak"


def test_the_hold_text_changed_for_a_lot_the_floor_did_not_touch():
    """The HOLD head of ``decide`` (read by the page's "a held lot cannot be sold now" alert, before the first ` | `) is
    byte for byte what it was; the floor's own sentence follows it after ` | `."""
    rig = Rig()
    rig.tick(11, 0, 8.70)
    _reason, detail = rig.look
    head, _, tail = detail.partition(" | ")
    assert head == "fresh printed bid $8.70 is +8.7% of the $8.00 paid; inside the target/stop band", head
    assert tail.startswith("profit floor: not armed (peak $8.70, +8.7%; arms at a fresh printed bid of $8.80)"), tail
    rig.tick(11, 1, 8.90)
    head, _, tail = rig.look[1].partition(" | ")
    assert head == "fresh printed bid $8.90 is +11.3% of the $8.00 paid; inside the target/stop band", head
    assert tail.startswith("profit floor: armed (peak $8.90, +11.3%); sells at a fresh printed bid of $8.00 or less"), tail


def test_a_manual_sell_read_the_floor_as_its_decision(caplog):
    """A lot with a pending Sell is sold by the operator's rung, which bypasses ``decide``: the floor is not asked and its
    memory is NOT written that cycle. The L-C6 line beside the sale says what the strategy's own rules (the floor included)
    would have said, read from the memory as it stands, observing nothing."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    stored = dict(rig.eng._profit_floor_peaks)
    rig.eng.manual_close_requested = frozenset({OCC})
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        rig.tick(11, 1, 8.00)
    assert not rig.held and rig.look[0] == str(ExitReason.OPERATOR_MANUAL), rig.look
    assert rig.eng._profit_floor_peaks == stored, "a manual cycle wrote the floor memory"
    verdict = [r.getMessage() for r in caplog.records if "manual close rule verdict" in r.getMessage()]
    assert verdict and "long_term_profit_floor" in verdict[0], verdict


def test_a_manual_sell_cycle_wrote_the_floor_memory():
    """The manual rung bypasses ``decide``: it neither asks the floor nor feeds its memory. A higher bid in the manual cycle
    (9.10, above the stored peak 8.90, below the 15% target) must NOT raise the stored peak: the line beside the sale reads
    the memory and observes nothing."""
    rig = Rig()
    rig.tick(11, 0, 8.90)
    stored = dict(rig.eng._profit_floor_peaks)
    assert list(stored.values()) == [pytest.approx(8.90)]
    rig.eng.manual_close_requested = frozenset({OCC})
    rig.tick(11, 1, 9.10)
    assert rig.look[0] == str(ExitReason.OPERATOR_MANUAL), rig.look
    assert rig.eng._profit_floor_peaks == stored, "a manual cycle raised the floor memory"


def test_a_floor_memory_fault_stopped_the_exit_of_a_lot(monkeypatch):
    """The per-position ``try`` skips a lot's whole exit check on a raise: the memory step never raises, and a fault in it is
    'unknown' (no peak), so the target and the stop still run."""
    rig = Rig(config_extra={"long_term_stop_fraction": 0.15})

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(lte, "next_floor_peak", boom)
    rig.tick(11, 0, 8.90)
    rig.tick(11, 1, 6.50)
    assert rig.look[0] == "long_term_stop" and not rig.held, rig.look


def test_the_prod_profile_floor_second_lock_read_the_wrong_key():
    """The engine's second lock: exactly ``True`` AND exactly the paper profile (as `_gate_first_on` does)."""
    for extra in ({FLOOR_ON: 1}, {FLOOR_ON: "true"}, {FLOOR_ON: None}):
        rig = Rig(config_extra=extra)
        rig.tick(11, 0, 8.90)
        assert rig.eng._profit_floor_peaks == {}, extra
