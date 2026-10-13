"""STACK-1 commit 2 (DYN-LITE) through the engine: one sell path, a peak that survives a restart.

The ladder decides in ``should_exit`` (``tests/test_dyn_lite_loser_cut.py``). What the operator was
promised is that the sale then goes out exactly as every other sale does, and that "never reached
+$5" is a fact about the whole path since the fill -- not about this process's memory. These tests
drive ``Engine._run_exits`` and ``Engine.tick`` with a REAL recorded option book (written by the
real ``OptionBookRecorder``, read by the real ``load_option_book``), because a peak nothing writes
and nothing reads is not a feature.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import pathlib

import pytest

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.risk.exits import ExitRules, exit_limit, sellable_mark
from tbot.risk.portfolio import Portfolio
from tbot.storage.option_book import OptionBookRecorder
from tests.test_exits_and_marks import NOW, _book, _engine
from tests.test_risk_rules import quote

OCC = "TSLA260925C00380000"
EXPIRY = dt.date(2026, 9, 25)
PAID = 1.20
T0 = NOW - dt.timedelta(minutes=12)           # the fill; cycle k is at T0 + k minutes
CUT = ExitRules(loser_cut_enabled=True)        # 10 trading minutes, reach $5


def at(k: float) -> dt.datetime:
    return T0 + dt.timedelta(minutes=k)


def q(bid: float, *, occ: str = OCC, quoted_at=None):
    return quote(occ_symbol=occ, expiry=EXPIRY, bid=bid, ask=round(bid + 0.04, 2), delta=0.30,
                 theta=-0.05, quoted_at=quoted_at)


class Recorder(SimulatedBroker):
    """The simulator, keeping every order it was asked to place."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sent: list = []

    def submit(self, intent, idempotency_key):
        self.sent.append((intent, idempotency_key))
        return super().submit(intent, idempotency_key)


class Rig:
    """One lot bought at $1.20 at T0, cycles a minute apart, and the book recorded after each
    cycle exactly as ``Application._record_history`` does (after the exit stage)."""

    def __init__(self, tmp_path, *, rules=CUT, started_at=None, paid=PAID):
        self.rules = rules
        self.pf = _book(OCC, price=paid, at=T0)
        self.broker = Recorder(clock=T0)
        self.root = tmp_path / "parquet"
        self.recorder = OptionBookRecorder(root=self.root)
        self.config = {**load_config(env={}), "parquet_dir": str(self.root)}
        self.engine = self.new_engine(started_at or T0 - dt.timedelta(hours=1))

    def new_engine(self, started_at):
        return _engine(self.pf, None, broker=self.broker, exit_rules=self.rules,
                       config=self.config, process_started_at=started_at)

    def cycle(self, k, bid, *, engine=None, record=True, stale_by_s=0.0):
        when = at(k)
        quoted = q(bid)
        # A stale book is one whose content was struck `stale_by_s` before it arrived.
        snap = ChainSnapshot(source="cboe", snapshot_ts=when - dt.timedelta(seconds=stale_by_s),
                             ingest_ts=when, spot=353.0, quotes=[quoted])
        lines = (engine or self.engine)._run_exits(
            when, marks={OCC: quoted.mid}, snapshot=snap)
        if record:
            self.recorder.record(snap, market_date(when))
        return lines


def _sold(rig):
    return [i for i, _k in rig.broker.sent]


# ----------------------------------------------------------------- one sell path
def test_a_loser_cut_exit_took_a_second_sell_path(tmp_path):
    """The mistake: a new reason with its own order construction, so it rounded, keyed and
    recorded differently from the exit it is a sibling of. Driven for real: the lot is under its
    price at ten minutes, goes out as ONE sell with the reason ``loser_cut``, priced by the very
    function every other reason uses and keyed by the very scheme; and the engine still contains
    exactly one place that builds a SELL leg."""
    rig = Rig(tmp_path)
    for k, bid in enumerate([1.17, 1.15, 1.14, 1.16, 1.13, 1.12, 1.15, 1.13, 1.12], start=1):
        assert rig.cycle(k, bid) == [], f"cut before its minutes at {k}"
    lines = rig.cycle(10, 1.11)
    assert len(lines) == 1 and "loser_cut" in lines[0] and "[closed]" in lines[0], lines
    (intent,) = _sold(rig)
    assert intent.meta["reason"] == "loser_cut" and intent.meta["exit"] is True
    assert intent.legs[0].side.value.lower() == "sell"
    quoted = q(1.11)
    assert intent.limit_price == exit_limit(quoted, "normal",
                                            sellable=sellable_mark(quoted.mid, quoted))
    assert rig.pf.positions[OCC].quantity == 0

    import tbot.engine as engine_mod
    src = pathlib.Path(engine_mod.__file__).read_text()
    assert src.count("side=Side.SELL") == 1, "a second place builds a sell order"
    assert "ExitReason.LOSER_CUT" not in src, "the engine names the reason: parametrise, not fork"


def test_a_loser_cut_sold_a_lot_the_process_had_watched_go_up_six_dollars(tmp_path):
    """In-process memory, through the real exit stage: +$6 at minute 3, then a slide to $1.10.
    Nothing is sold at ten minutes, or at twelve; the same slide without the touch is cut."""
    rig = Rig(tmp_path)
    path = [1.17, 1.20, 1.26, 1.22, 1.15, 1.12, 1.11, 1.10, 1.10, 1.10, 1.10, 1.10]
    for k, bid in enumerate(path, start=1):
        assert rig.cycle(k, bid) == [], (k, bid)
    assert rig.pf.positions[OCC].quantity == 1 and _sold(rig) == []

    calm = Rig(tmp_path / "calm")
    fired = [calm.cycle(k, bid) for k, bid in enumerate(
        [1.17, 1.20, 1.19, 1.18, 1.15, 1.12, 1.11, 1.10, 1.10, 1.10, 1.10, 1.10], start=1)]
    assert any("loser_cut" in line for lines in fired for line in lines), fired


# --------------------------------------------------------------------- the restart
def _recorded_then_restarted(tmp_path, bids, *, restart_at):
    """Process A runs cycles 1..len(bids), every one recorded; returns the rig and the engine B
    that starts ``restart_at`` minutes after the fill with the lot already in the book."""
    rig = Rig(tmp_path)
    for k, bid in enumerate(bids, start=1):
        rig.cycle(k, bid)
    return rig, rig.new_engine(at(restart_at) - dt.timedelta(seconds=20))


# A restart INSIDE five minutes of the fill is the case a naive "watched from the fill" seed
# gets wrong: the new process's first reading is within the gap allowance of the fill, so its
# own memory looks complete although it missed the +$6 the previous process saw. A later restart
# is held by the gap rule as well; both are asserted.
_UP_THEN_DOWN = [
    pytest.param([1.17, 1.26, 1.20], 4, id="restart-inside-five-minutes-of-the-fill"),
    pytest.param([1.17, 1.20, 1.26, 1.22, 1.15, 1.12], 7, id="restart-later"),
]
_NEVER_UP = [
    pytest.param([1.17, 1.15, 1.14], 4, id="restart-inside-five-minutes-of-the-fill"),
    pytest.param([1.17, 1.15, 1.14, 1.16, 1.13, 1.12], 7, id="restart-later"),
]


@pytest.mark.parametrize("bids, restart_at", _UP_THEN_DOWN)
def test_a_loser_cut_forgot_the_peak_after_a_restart(tmp_path, bids, restart_at):
    """The mistake the whole module exists for. The lot was up $6; the process restarted; the new
    process, with no memory, saw a lot under its price at ten minutes and sold the very lot the
    +$12 tier was waiting for. The peak is re-derived from the recorded option book instead."""
    rig, b = _recorded_then_restarted(tmp_path, bids, restart_at=restart_at)
    for k in range(restart_at, 14):
        assert rig.cycle(k, 1.10, engine=b) == [], (k, "sold a lot that had been up $6")
    assert rig.pf.positions[OCC].quantity == 1 and _sold(rig) == []


@pytest.mark.parametrize("bids, restart_at", _NEVER_UP)
def test_a_loser_cut_after_a_restart_never_fired_on_a_lot_that_never_got_up(
        tmp_path, bids, restart_at):
    """The counter-case, so the re-derivation is not 'never cut after a restart': the same
    restart on a lot whose recorded path never reached the reach IS cut at ten minutes."""
    rig, b = _recorded_then_restarted(tmp_path, bids, restart_at=restart_at)
    sold = [rig.cycle(k, 1.10, engine=b) for k in range(restart_at, 14)]
    assert any("loser_cut" in line for lines in sold for line in lines), sold
    assert _sold(rig)[0].meta["reason"] == "loser_cut"
    assert sold[10 - restart_at] and "loser_cut" in sold[10 - restart_at][0], (
        "the cut fired on the minute it is due, not before or after")


def test_a_loser_cut_trusted_a_path_the_recorded_book_could_not_bridge(tmp_path):
    """Unknown is not zero. A restart with NO recorded book, one with a hole of more than five
    minutes in it, and one with an unreadable file are 'not established', and the cut does not
    fire on any of them: the stop is the backstop, and an absent record is not 'never reached'."""
    # 1. no book at all
    rig = Rig(tmp_path / "none")
    b = rig.new_engine(at(7))
    for k in range(7, 13):
        assert rig.cycle(k, 1.10, engine=b, record=False) == []
    assert _sold(rig) == []

    # 2. a recorded book with a hole: cycles 1-2 recorded, 3-8 not, 9 onwards
    rig = Rig(tmp_path / "hole")
    for k, bid in enumerate([1.17, 1.15], start=1):
        rig.cycle(k, bid)
    for k in range(3, 9):
        rig.cycle(k, 1.14, record=False)
    b = rig.new_engine(at(9) - dt.timedelta(seconds=20))
    for k in range(9, 14):
        assert rig.cycle(k, 1.10, engine=b) == [], k
    assert _sold(rig) == []

    # 3. an unreadable file in the book
    rig = Rig(tmp_path / "corrupt")
    for k, bid in enumerate([1.17, 1.15, 1.14, 1.16, 1.13, 1.12], start=1):
        rig.cycle(k, bid)
    day = next((rig.root / "option_book").iterdir())
    next(day.glob("*.parquet")).write_bytes(b"this is not parquet")
    b = rig.new_engine(at(7) - dt.timedelta(seconds=20))
    for k in range(7, 14):
        assert rig.cycle(k, 1.10, engine=b) == [], k
    assert _sold(rig) == []


def test_a_loser_cut_read_a_stretch_it_never_saw_as_a_peak_that_never_reached(tmp_path):
    """The in-process half of the same rule. The process watches the lot, but its quotes are
    stale for nine minutes (more than five): what the lot printed in between is unknown, so the
    cut declines it for good -- even after the quotes come back and the bid is under the price."""
    rig = Rig(tmp_path)
    assert rig.cycle(1, 1.17) == []
    for k in range(2, 11):
        assert rig.cycle(k, 1.30, stale_by_s=600.0) == [], "a stale quote must not be read"
    for k in range(11, 15):
        assert rig.cycle(k, 1.10) == [], (k, "cut on a path with a nine-minute hole")
    assert _sold(rig) == []


def test_a_lot_bought_back_inherited_the_peak_of_the_one_that_closed(tmp_path):
    """A contract that leaves the book and is bought again is a NEW lot with its own fill time.
    The old lot's +$6 touch must not protect it -- nor its absence cut it on the old clock."""
    rig = Rig(tmp_path)
    for k, bid in enumerate([1.17, 1.20, 1.26, 1.22, 1.15, 1.12], start=1):
        rig.cycle(k, bid)
    key = next(iter(rig.engine._loser_peaks))
    assert rig.engine._loser_peaks[key].peak == pytest.approx(1.26)
    # the lot closes (a sale outside the rule) and the contract is bought again at k=8
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=1.10, fees=0.0, filled_at=at(7)),
                      fill_key="sold-by-someone")
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.20, fees=0.0, filled_at=at(8),
                           spread_at_fill=0.04), fill_key="bought-again")
    rig.cycle(9, 1.10)
    assert key not in rig.engine._loser_peaks, "the closed lot's memory outlived it"
    (new_key,) = rig.engine._loser_peaks
    assert new_key[2] == at(8)
    assert rig.engine._loser_peaks[new_key].peak == pytest.approx(1.10), "inherited the old peak"


# ------------------------------------------------------------- the switch, and the shape
def test_the_switch_off_read_the_book_and_kept_a_peak(tmp_path, monkeypatch):
    """Requirement Zero at the engine: with the cut off nothing is read, kept or written -- no
    state, no option-book read -- so the loop is the one that existed before."""
    import tbot.storage.option_book as ob

    rig = Rig(tmp_path, rules=ExitRules(loser_cut_enabled=False))
    calls = []
    real = ob.load_option_book
    monkeypatch.setattr(ob, "load_option_book", lambda *a, **k: calls.append(1) or real(*a, **k))
    b = rig.new_engine(at(7))
    for k, bid in enumerate([1.17, 1.15, 1.14, 1.16, 1.13, 1.12], start=1):
        rig.cycle(k, bid)
    for k in range(7, 14):
        assert rig.cycle(k, 1.10, engine=b) == []
    assert rig.engine._loser_peaks == {} and b._loser_peaks == {}
    assert calls == [], "the book was read with the switch off"
    assert _sold(rig) == []


def test_a_spread_leg_was_loser_cut(tmp_path):
    """A long lot beside a short in the book is a spread's leg (or a ledger inconsistency this
    stage refuses to manage): selling one leg alone leaves the other naked. No cut on any lot of
    that book, however far under its price and however long held."""
    rig = Rig(tmp_path)
    other = "TSLA260925C00400000"
    # The only way a short exists in this book: an over-sell replayed off a ledger (a sell with
    # no position open is refused outright), here a long 1 sold twice.
    rig.pf.apply_fill(Fill(occ_symbol=other, quantity=1, price=0.50, fees=0.0,
                           filled_at=T0, spread_at_fill=0.04), fill_key="the-other-leg-bought")
    rig.pf.apply_fill(Fill(occ_symbol=other, quantity=-2, price=0.50, fees=0.0,
                           filled_at=at(1), spread_at_fill=0.04), fill_key="the-other-leg-oversold")
    assert rig.pf.positions[other].quantity == -1
    for k, bid in enumerate([1.17, 1.15, 1.14, 1.16, 1.13, 1.12, 1.15, 1.13, 1.12, 1.11, 1.10],
                            start=1):
        lines = rig.cycle(k, bid)
        assert all("loser_cut" not in ln for ln in lines), (k, lines)
    assert not [i for i in _sold(rig) if i.meta.get("reason") == "loser_cut"]
    assert rig.pf.positions[OCC].quantity == 1


def test_a_short_leg_was_loser_cut_through_the_engine(tmp_path):
    """The engine-level half of the short-leg guard: a book SHORT a contract is a ledger
    inconsistency this bot never closes by selling. Whatever the bid does, nothing goes out."""
    rig = Rig(tmp_path)
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=-2, price=1.20, fees=0.0,
                           filled_at=at(2), spread_at_fill=0.04), fill_key="an-over-sell")
    assert rig.pf.positions[OCC].quantity == -1
    for k in range(3, 14):
        rig.cycle(k, 1.10)
    assert rig.broker.sent == [], "an order went out against a short book"


# --------------------------------------------------------------------- the same tick
def test_a_loser_cut_lot_was_bought_back_in_the_same_tick(tmp_path):
    """Exits run before entries inside one tick. A loser cut sells at the bid and a proposer that
    still likes the thesis would buy the identical contract at the ask in the SAME tick, paying
    the spread twice for one falsified thesis. The existing LOSS cooling-off covers it -- it keys
    on a realised loss, not on a reason -- and this is the proof, through ``Engine.tick``."""
    from tests.test_blind_w1_engine import (
        MIDDAY,
        buy_intent,
        engine,
        held,
        ladder_confirmed_up,
        snapshot_of,
    )

    occ = "TSLA260918C00380000"
    fresh = MIDDAY - dt.timedelta(seconds=5)
    qt = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 18), bid=1.10, ask=1.14,
               last=1.12, quoted_at=fresh)
    snap = snapshot_of(qt, at=MIDDAY)
    pf = Portfolio(starting_cash=2000.0)
    held(pf, occ, 1.20, MIDDAY - dt.timedelta(minutes=30))

    # the record of the thirty minutes the lot has been held: never above $1.15
    recorder = OptionBookRecorder(root=tmp_path / "parquet")
    for m in range(30, 0, -1):
        when = MIDDAY - dt.timedelta(minutes=m)
        past = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 18), bid=1.12, ask=1.16,
                     last=1.14, quoted_at=when - dt.timedelta(seconds=5))
        s = snapshot_of(past, at=when)
        recorder.record(s, market_date(when))

    broker = Recorder(clock=MIDDAY)
    eng = engine(ladder_confirmed_up(MIDDAY), snap, pf=pf, broker=broker, exit_rules=CUT,
                 propose=lambda *_: [buy_intent(qt, MIDDAY)], now=MIDDAY,
                 marks=lambda: {occ: qt.mid},
                 config=load_config(env={}) | {"parquet_dir": str(tmp_path / "parquet")})
    r = eng.tick(MIDDAY)
    assert len(r.exits) == 1 and "loser_cut" in r.exits[0] and "[closed]" in r.exits[0], r.exits
    assert r.orders == [], f"the contract was bought straight back: {r.orders}"
    assert not pf.open_positions
    assert [i.legs[0].side.value for i, _k in broker.sent] == ["sell"]
    refusal = [e for e in r.errors if e.startswith(f"no entry in {occ}")]
    assert refusal, r.errors
    assert eng._profit_taken_at == {}, "a loser cut is not a profit take"
