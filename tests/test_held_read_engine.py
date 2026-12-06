"""HELD-WATCH-ACT (17 Nov 2026): the stop and the target of a held ``long_term`` lot act on a read of
the held contract sent inside the cycle, when the chain book has no fresh quote for it.

On 17 Nov 2026 two ``long_term`` lots could neither stop out nor take profit for 69 cycles in a
row: the chain scan was refused, the exit stage found only a quote 4,929 s old, and
``long_term_exits.decide`` sells only off a fresh PRINTED bid. Every test here is named after a way
the in-cycle read could have sold on a price nobody could date, paired a stale level with a fresh
spread, spent a request it did not need, or become a second way to send an order. Everything runs
against fakes and a fake clock: no network, no sleeping.

NOT measured here, and said so: no edge, and no live latency. The one lot the research replayed on
17 Nov is not evidence. These tests prove the wiring, the refusals and the seams.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.data.held_read import HeldRead, HeldReadResult
from tbot.data.webull_chain import _RollingRequestLimiter
from tbot.data.webull_held_read import HeldReader
from tbot.data.webull_quotes import WebullQuotes
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules, exit_limit
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote
from tests.test_webull_quotes import LIVE_ROW

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)               # 15:00 UTC, in session
WALL = dt.datetime(2026, 9, 3, 15, 0, 20, tzinfo=dt.UTC)       # the host's clock, 20 s into the cycle
OCC = "TSLA261030C00400000"
EXPIRY = dt.date(2026, 10, 30)
PAID = 9.00
# long_term's own numbers at their shipped values: target +15% (10.35), stop -20% (7.20).
CFG = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0, "long_term_enabled": True,
       # LONG-TERM-SAME-DAY (18 Nov 2026): the lot below is five days old by construction, so with
       # the rule on (its paper default) it is sold at the first fresh bid whatever the stop and the
       # target say. These tests are about the read feeding the STOP and the TARGET, so they keep the
       # rollback row; the same-day sale off a read is pinned at the end of this file.
       "long_term_same_day_only": False}


class Clock:
    """The host's wall and monotonic clocks, moving together and only when told to."""

    def __init__(self, wall: dt.datetime = WALL) -> None:
        self.wall, self.mono = wall, 1000.0

    def __call__(self):
        return self.wall, self.mono

    def advance(self, seconds: float) -> None:
        self.wall += dt.timedelta(seconds=seconds)
        self.mono += seconds


class SpyBroker(SimulatedBroker):
    """The simulator, counting every order it is handed."""

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.submitted: list = []

    def submit(self, intent, key):
        self.submitted.append((intent, key))
        return super().submit(intent, key)


class Reads:
    """A fake ``held_reads``: records every call and answers with what it was given."""

    def __init__(self, result: HeldReadResult | None = None, *, clock: Clock | None = None,
                 delay_s: float = 0.0, raises: Exception | None = None) -> None:
        self.result = result
        self.calls: list[list[str]] = []
        self.clock, self.delay_s, self.raises = clock, delay_s, raises

    def __call__(self, symbols):
        self.calls.append(list(symbols))
        if self.clock is not None and self.delay_s:
            self.clock.advance(self.delay_s)     # the request takes time, as a real one does
        if self.raises is not None:
            raise self.raises
        return self.result if self.result is not None else HeldReadResult(requests=1)


def ladder_at(now: dt.datetime) -> CapabilityLadder:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(reg)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


def bought(pf: Portfolio, occ: str, price: float, at: dt.datetime, *,
           venue: str = "simulator") -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=price, fees=0.0, filled_at=at,
                       spread_at_fill=0.04, venue=venue),
                  fill_key=f"buy-{occ}-{at.isoformat()}")


def chain_quote(occ: str = OCC, **kw):
    base = dict(occ_symbol=occ, expiry=EXPIRY, strike=400.0, bid=10.00, ask=10.10, last=10.05,
                delta=0.35, open_interest=500)
    base.update(kw)
    return quote(**base)


def snapshot_of(*quotes, at: dt.datetime = OPEN) -> ChainSnapshot:
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=372.80,
                         quotes=list(quotes))


def held_read(bid: float, ask: float, *, stamp_age_s: float = 2.0,
              received: dt.datetime = WALL, occ: str = OCC, mark: float | None = ...,
              stamp: bool = True) -> HeldRead:
    """What the in-cycle read returns for one contract: the venue's own answer."""
    stamped = received - dt.timedelta(seconds=stamp_age_s)
    q = dataclasses.replace(chain_quote(occ, bid=bid, ask=ask, last=(bid + ask) / 2),
                            quoted_at=stamped if stamp else None)
    return HeldRead(occ_symbol=occ, received_at=received, quote=q,
                    mark=(bid + ask) / 2 if mark is ... else mark,
                    stamp_at=stamped if stamp else None)


def result_of(read: HeldRead) -> HeldReadResult:
    return HeldReadResult(reads={read.occ_symbol: read}, requests=1, latency_ms=800.0)


def stale_history(age_s: float = 4929.0):
    """The history layer's answer on 17 Nov: the 09:16 book's quote, carried for 69 cycles."""
    old = dataclasses.replace(chain_quote(bid=8.00, ask=9.50, last=8.75),
                              quoted_at=OPEN - dt.timedelta(seconds=age_s))
    return lambda missing: {occ: old for occ in missing if occ == OCC}


def build(*, reads: Reads | None, mode: str = "act", clock: Clock | None = None,
          long_term: bool = True, venue: str = "simulator", marks=None, snap=None,
          history=None, exit_rules: ExitRules | None = None, **cfg_extra) -> tuple[Engine, Portfolio, SpyBroker, dict]:
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, OCC, PAID, opened, venue=venue)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=OCC, filled_at=opened, side="call", qty=1)
    broker = SpyBroker(clock=OPEN)
    cycle_marks = dict(marks if marks is not None else {OCC: 8.75})
    if snap is None:
        snap = snapshot_of(chain_quote("TSLA261030C00500000", strike=500.0))   # not the lot
    eng = Engine(
        ladder=ladder_at(OPEN), portfolio=pf, broker=broker,
        config={**CFG, "held_read_mode": mode, **cfg_extra},
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap, propose=lambda *_: [],
        exit_rules=exit_rules or ExitRules(), dry_run=False, marks=lambda: cycle_marks,
        held_quotes=history if history is not None else stale_history(),
        held_reads=reads, host_clock=clock or Clock(),
        long_term_lot=((lambda pos: ltlog.lot_side(pos) is not None) if long_term else None))
    return eng, pf, broker, cycle_marks


def sold(broker: SpyBroker) -> bool:
    return len(broker.submitted) > 0


# =================================================================== the mistake itself
def test_a_stop_could_not_sell_for_eighty_minutes_because_the_chain_was_refused():
    """17 Nov 2026, 09:30 to 10:38: the lot's stop was true on a fresh bid and nothing sold,
    because the only quote the exit stage held was 4,929 s old. With the in-cycle read the stop
    sells, once, off the read's printed bid; with the mode ``off`` the same cycle holds."""
    clock = Clock()
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))       # -22.2% on a $9.00 lot
    eng, pf, broker, _ = build(reads=reads, clock=clock)
    result = eng.tick(OPEN)
    assert reads.calls == [[OCC]], "the lot had no fresh chain quote and was not read"
    assert sold(broker), f"the stop did not sell off a fresh read: {result.errors}"
    assert pf.positions[OCC].is_open is False

    off_reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, pf, broker, _ = build(reads=off_reads, mode="off")
    eng.tick(OPEN)
    assert off_reads.calls == [] and not sold(broker) and pf.positions[OCC].is_open


def test_a_target_could_not_sell_for_eighty_minutes_because_the_chain_was_refused():
    """The other half of "stop and target": +15% is $10.35 on $9.00, and a printed bid of 10.50
    sells it."""
    reads = Reads(result_of(held_read(bid=10.50, ask=10.70)))
    eng, pf, broker, _ = build(reads=reads)
    eng.tick(OPEN)
    assert sold(broker) and pf.positions[OCC].is_open is False
    intent, _key = broker.submitted[0]
    assert intent.meta["reason"].lower().endswith("target"), intent.meta["reason"]


def test_every_sale_off_a_held_read_named_its_book():
    """Provenance travels (CLAUDE.md section 4 "Not claimed" and VAL-3): the order says it was
    priced off the held read, how old the quote was, and the exit line on the page says the same."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20, stamp_age_s=3.0)))
    eng, _pf, broker, _ = build(reads=reads)
    eng.tick(OPEN)
    intent, _key = broker.submitted[0]
    assert intent.meta["book"] == "webull held read 3s measured", intent.meta["book"]
    assert intent.meta["printed_bid"] == 7.00
    assert intent.legs[0].quote.bid == 7.00, "the order was struck off a different quote"
    _reason, detail = eng.last_exit_look[OCC]
    assert "priced off webull held read 3s measured" in detail, detail


# ===================================================== the sources must not be mixed
def test_a_stale_mark_was_paired_with_a_fresh_spread():
    """The mark and the quote must come from ONE read. ``sellable = mark - (mid - bid)`` took the
    LEVEL from the carried mark and the SPREAD from the read: a stale mark of 6.00 against a fresh
    8.00 / 8.40 gave 5.80 and a false stop at -35.6% on a lot whose true bid is -11%."""
    reads = Reads(result_of(held_read(bid=8.00, ask=8.40)))
    eng, _pf, broker, cycle_marks = build(reads=reads, marks={OCC: 6.00})
    result = eng.tick(OPEN)
    assert not sold(broker), (
        f"the lot sold off a stale mark beside a fresh spread: {result.exits} "
        f"{[i.meta for i, _ in broker.submitted]}")
    _reason, detail = eng.last_exit_look[OCC]
    assert "$8.00" in detail, f"the decision was not priced off the read's own bid: {detail}"
    assert cycle_marks == {OCC: 6.00}, "the cycle's own marks were rewritten by the held read"


def test_the_cycle_s_own_marks_were_rewritten_by_a_held_read():
    """The exit stage prices a lot off the read, and ONLY there. The marks dict the cycle hands it
    is the one the protective stage, the drawdown gate, the kill switch and the entry rules read
    next, and it must come back as it went in: equity and the halts are a separate step."""
    reads = Reads(result_of(held_read(bid=8.00, ask=8.40)))
    eng, _pf, _broker, _ = build(reads=reads, marks={OCC: 6.00})
    marks = {OCC: 6.00}
    eng._run_exits(OPEN, marks, snapshot_of(chain_quote("TSLA261030C00500000", strike=500.0)),
                   None)
    assert reads.calls == [[OCC]], "the read was not sent, so this proved nothing"
    assert marks == {OCC: 6.00}, f"the cycle's marks were rewritten by the held read: {marks}"


# ======================================================= what the read may not be sold on
def test_a_held_read_stamped_in_the_future_was_sold_on():
    """A stamp ahead of the machine's clock reads as age 0, the freshest quote there could be, from
    a clock that is wrong. Past the 2 s bound the read has NO age, and no age is no sale."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20, stamp_age_s=-20.0)))
    eng, pf, broker, _ = build(reads=reads)
    result = eng.tick(OPEN)
    assert reads.calls and not sold(broker) and pf.positions[OCC].is_open
    assert any("HELD READ" in e and "ahead" in e for e in result.errors), result.errors


def test_an_unstamped_held_read_was_sold_on():
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20, stamp=False, mark=7.10)))
    eng, pf, broker, _ = build(reads=reads)
    eng.tick(OPEN)
    assert reads.calls and not sold(broker) and pf.positions[OCC].is_open


def test_a_one_sided_held_read_was_sold_on():
    """A zero bid is a printed nothing: not a price to sell at, and not a mark."""
    one_sided = held_read(bid=0.0, ask=5.0, mark=2.5)
    reads = Reads(result_of(one_sided))
    eng, pf, broker, _ = build(reads=reads)
    eng.tick(OPEN)
    assert not sold(broker) and pf.positions[OCC].is_open
    gap = HeldRead(occ_symbol=OCC, received_at=WALL, quote=one_sided.quote, mark=None,
                   stamp_at=one_sided.stamp_at, gap="no two-sided quote")
    reads = Reads(result_of(gap))
    eng, pf, broker, _ = build(reads=reads)
    result = eng.tick(OPEN)
    assert not sold(broker) and any("no two-sided quote" in e for e in result.errors)


def test_a_held_read_older_than_thirty_seconds_at_the_exit_stage_was_sold_on():
    """The stamp was 25 s old when the answer arrived and the request took 8 s to come back: at
    the instant the order is built the quote is 33 s old, past the exits' own 30 s bound."""
    clock = Clock()
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20, stamp_age_s=25.0)),
                  clock=clock, delay_s=8.0)
    eng, pf, broker, _ = build(reads=reads, clock=clock)
    result = eng.tick(OPEN)
    assert reads.calls and not sold(broker) and pf.positions[OCC].is_open
    assert any("HELD READ" in e and "33s old" in e for e in result.errors), result.errors


def test_the_age_was_measured_at_the_cycle_start_and_not_at_the_exit_stage():
    """The exit stage runs 15 to 28 s after the cycle's own ``now`` (measured on 17 Nov). A read
    that was 20 s old when it arrived, with the clock then 15 s on, is 35 s old: aged from its
    receipt, or from the cycle's start, it would have passed."""
    clock = Clock()
    received = clock.wall                                       # the read's own receipt
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20, stamp_age_s=20.0, received=received)),
                  clock=clock, delay_s=15.0)
    eng, pf, broker, _ = build(reads=reads, clock=clock)
    eng.tick(OPEN)
    assert not sold(broker) and pf.positions[OCC].is_open


def test_a_read_that_raised_stopped_the_exit_stage():
    reads = Reads(raises=RuntimeError("boom"))
    eng, pf, broker, _ = build(reads=reads)
    result = eng.tick(OPEN)
    assert reads.calls and not sold(broker) and pf.positions[OCC].is_open
    assert any("HELD READ FAILED" in e and "RuntimeError" in e for e in result.errors)
    assert not any(e.startswith("exits:") for e in result.errors), result.errors


def test_a_skipped_read_was_called_a_held_lot_with_a_price():
    """A read that asked nothing (a breaker, a full window) says why, on the cycle's own record."""
    reads = Reads(HeldReadResult(skipped="the shared option window has no request to spare"))
    eng, _pf, broker, _ = build(reads=reads)
    result = eng.tick(OPEN)
    assert not sold(broker)
    assert any("nothing was asked" in e and "no request to spare" in e for e in result.errors)


# ============================================================== what it may not cost
def test_a_healthy_cycle_spent_a_request_on_a_lot_the_book_already_quoted():
    """The book quotes the lot fresh (stamped two seconds before the cycle): no request is sent
    and the exit is decided off the book, exactly as it was."""
    fresh = dataclasses.replace(chain_quote(bid=7.00, ask=7.20, last=7.10),
                                quoted_at=OPEN - dt.timedelta(seconds=2))
    reads = Reads(result_of(held_read(bid=10.50, ask=10.70)))
    eng, _pf, broker, _ = build(reads=reads, snap=snapshot_of(fresh), marks={OCC: 7.10})
    eng.tick(OPEN)
    assert reads.calls == [], "a request was spent on a lot the chain already quoted"
    assert sold(broker), "the stop did not sell off the book's own fresh bid"
    intent, _key = broker.submitted[0]
    assert intent.legs[0].quote.bid == 7.00
    assert "webull held read" not in str(intent.meta["book"])


def test_the_read_was_sent_for_a_lot_another_strategy_opened():
    """Only a ``long_term`` lot is read: the shared ladder's own exit stays exactly as it was."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, _pf, _broker, _ = build(reads=reads, long_term=False)
    eng.tick(OPEN)
    assert reads.calls == []
    # asked directly too, so the answer does not rest on where `tick` happens to return:
    assert eng._held_read_picks(OPEN, {}, {}, {}, {}, set()) == {} and reads.calls == []


def test_a_lot_at_another_venue_was_read_and_sold():
    """The venue interlock refuses the sell; the read must not be spent on a lot this broker
    cannot sell."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, pf, broker, _ = build(reads=reads, venue="webull")
    eng.tick(OPEN)
    assert reads.calls == [] and not sold(broker) and pf.positions[OCC].is_open
    assert eng._held_read_picks(OPEN, {}, {}, {}, {}, set()) == {} and reads.calls == []


def test_two_exit_orders_went_out_for_one_lot():
    """One lot, one SELL, through the one ``broker.submit`` the exit loop has: the held read
    prices the order, it is not a second way to send one."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, _pf, broker, _ = build(reads=reads)
    eng.tick(OPEN)
    assert len(broker.submitted) == 1, f"{len(broker.submitted)} orders for one lot"
    intent, _key = broker.submitted[0]
    assert intent.legs[0].side.name == "SELL" and intent.meta["exit"] is True
    # and a second cycle on the now-flat book reads and sends nothing:
    reads.calls.clear()
    eng.tick(OPEN + dt.timedelta(minutes=1))
    assert reads.calls == [] and len(broker.submitted) == 1


def test_the_read_was_sent_outside_the_session():
    """Quotes are frozen after the bell and nothing is sold: no request."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, _pf, _broker, _ = build(reads=reads)
    after = OPEN.replace(hour=17, minute=30)
    assert eng._held_read_picks(after, {}, {}, {}, {}, set()) == {}
    assert reads.calls == []
    # the control: the same call inside the session does read, so the line above proves the clock
    # and not a lot that was never going to be read
    assert eng._held_read_picks(OPEN, {}, {}, {}, {}, set()) and reads.calls == [[OCC]]


# ==================================================================== the modes and pins
def test_shadow_sent_the_request_and_sold_off_it():
    """``shadow`` is the way to watch the read without trusting it: the request goes out and the
    answer is logged, and the exit stage holds exactly as it did with the mode ``off``."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, pf, broker, _ = build(reads=reads, mode="shadow")
    eng.tick(OPEN)
    assert reads.calls == [[OCC]]
    assert not sold(broker) and pf.positions[OCC].is_open


def test_a_prod_profile_read_the_venue_in_the_engine():
    """The second lock behind the config pin: a dict that says ``act`` on a prod profile reads
    nothing, because the engine itself will not."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, pf, broker, _ = build(reads=reads, profile="prod")
    eng.tick(OPEN)
    assert reads.calls == [] and not sold(broker) and pf.positions[OCC].is_open
    assert eng._held_read_picks(OPEN, {}, {}, {}, {}, set()) == {} and reads.calls == []


def test_an_unreadable_held_read_mode_in_the_engine_was_read_as_a_real_mode():
    for bad in ("Act", "on", "publish", "", None, True, 1):
        reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
        eng, _pf, broker, _ = build(reads=reads, mode=bad)
        eng.tick(OPEN)
        assert reads.calls == [] and not sold(broker), f"mode {bad!r} read the venue"


def test_a_missing_reader_changed_the_exit_stage():
    """No ``held_reads`` wired: every construction that never heard of the read."""
    eng, pf, broker, _ = build(reads=None)
    result = eng.tick(OPEN)
    assert not sold(broker) and pf.positions[OCC].is_open
    assert not any("HELD READ" in e for e in result.errors)


def test_a_restart_left_a_held_lot_with_a_remembered_read():
    """Nothing is carried in memory: a brand-new engine on the same book asks again, and prices
    off the new answer. (The give-back and trail memory a restart loses is not this read's.)"""
    first = Reads(result_of(held_read(bid=8.20, ask=8.60)))             # a hold: -8.9%
    eng, _pf, broker, _ = build(reads=first)
    eng.tick(OPEN)
    assert first.calls == [[OCC]] and not sold(broker)
    second = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, pf, broker, _ = build(reads=second)
    eng.tick(OPEN)
    assert second.calls == [[OCC]] and sold(broker) and pf.positions[OCC].is_open is False


def test_a_decision_the_read_did_not_touch_changed_with_the_mode():
    """With the mode ``off`` or no reader, and with the read changing no lot, the exit stage's
    decisions are the same bytes: ``act`` only ever changes a lot it actually read."""
    for mode, reads in (("off", Reads(result_of(held_read(bid=8.20, ask=8.60)))),
                        ("act", None)):
        eng, _pf, broker, _ = build(reads=reads, mode=mode)
        result = eng.tick(OPEN)
        assert not sold(broker)
        assert not any("HELD READ" in e for e in result.errors)
        _reason, detail = eng.last_exit_look[OCC]
        assert "priced off" not in detail


# ============================================== the whole path, with the real classes
class _VenueApi:
    """The SDK's option-snapshot call, answering from a table and counting every request."""

    def __init__(self, rows: dict[str, dict]) -> None:
        self.rows, self.calls = rows, []

    def get_option_snapshot(self, symbols, category):
        self.calls.append(list(symbols))
        return [self.rows[s] for s in symbols if s in self.rows]


def _venue_row(bid: str, ask: str, *, stamp_age_s: float = 2.0) -> dict:
    stamped = WALL - dt.timedelta(seconds=stamp_age_s)
    return dict(LIVE_ROW, symbol=OCC, bid=bid, ask=ask, price=bid,
                quote_time=int(stamped.timestamp() * 1000))


def _real_path(rows: dict[str, dict], *, window_left: int | None = None):
    """A real ``WebullQuotes`` over a fake SDK client, a real rolling request window, a real
    ``HeldReader``, handed to a real ``Engine`` as ``held_reads``."""
    api = _VenueApi(rows)
    reader = WebullQuotes(app_key="k", app_secret="s")
    reader._api = reader._instrument_api = reader._market_api = api
    reader._clock = lambda: 1000.0
    reader._wall_clock = lambda: WALL
    limiter = _RollingRequestLimiter(60, None)
    for _ in range(0 if window_left is None else 60 - window_left):
        limiter.record(WALL)
    held = HeldReader(reader, limiter, max_age_s=ExitRules().trail_max_quote_age_s,
                      wall_clock=lambda: WALL, clock=lambda: 1000.0)
    return api, reader, limiter, held


def test_the_real_reader_and_the_real_window_sold_a_stop_end_to_end():
    """The call path from the engine to the SDK and back, with nothing in it faked but the SDK's
    own client: ``Engine._held_read_picks`` -> ``HeldReader`` -> the shared window ->
    ``WebullQuotes.held_snapshot`` -> ``judge_held_quote`` -> ``held_read_age_s`` -> the exit."""
    api, _reader, limiter, held = _real_path({OCC: _venue_row("7.00", "7.20")})
    eng, pf, broker, _ = build(reads=held)
    eng.tick(OPEN)
    assert api.calls == [[OCC]], "the venue was not asked for the held contract, once"
    assert limiter.remaining(WALL) == 59, "the request was not counted on the shared window"
    assert len(broker.submitted) == 1 and pf.positions[OCC].is_open is False
    intent, _key = broker.submitted[0]
    assert intent.meta["printed_bid"] == 7.00 and intent.legs[0].quote.bid == 7.00
    assert intent.meta["book"] == "webull held read 2s measured", intent.meta["book"]


def test_a_full_window_or_an_open_breaker_sold_off_a_read_it_could_not_send():
    """With no request to spare, or the shared breaker open, nothing is asked and nothing sells:
    the lot is held, and the cycle's record says why."""
    api, _reader, limiter, held = _real_path({OCC: _venue_row("7.00", "7.20")}, window_left=0)
    eng, pf, broker, _ = build(reads=held)
    result = eng.tick(OPEN)
    assert api.calls == [] and not sold(broker) and pf.positions[OCC].is_open
    assert any("no request to spare" in e for e in result.errors), result.errors

    api, reader, limiter, held = _real_path({OCC: _venue_row("7.00", "7.20")})
    reader._open_until = 1000.0 + 300.0
    eng, pf, broker, _ = build(reads=held)
    result = eng.tick(OPEN)
    assert api.calls == [] and not sold(broker) and pf.positions[OCC].is_open
    assert limiter.remaining(WALL) == 60, "a request that was never sent was counted"
    assert any("breaker open" in e for e in result.errors), result.errors


def test_a_quote_the_venue_stamped_a_minute_ago_was_sold_on():
    """The venue answered at once, with a quote whose OWN stamp is 61 s old: a quiet contract.
    Not a price the exit rules accept, so no sale -- and the reason is on the record."""
    api, _reader, _limiter, held = _real_path({OCC: _venue_row("7.00", "7.20", stamp_age_s=61.0)})
    eng, pf, broker, _ = build(reads=held)
    result = eng.tick(OPEN)
    assert api.calls == [[OCC]] and not sold(broker) and pf.positions[OCC].is_open
    assert any("61s" in e for e in result.errors), result.errors


# ===================================== one lot's trouble must stay that lot's (review F2, F3)
OCC2 = "TSLA261030C00410000"


class SlowBroker(SpyBroker):
    """The simulator; every order it is handed takes 8 s of the host's clock to come back."""

    def __init__(self, hostclock, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.hostclock = hostclock

    def submit(self, intent, key):
        result = super().submit(intent, key)
        self.hostclock.advance(8.0)
        return result


def _two_lot_engine(*, snapshot, marks, long_term_occs=(), reads=None, mode="act", clock=None,
                    broker=None, held_quotes=None):
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    ltlog = LongTermLog(path=None)
    for occ in (OCC, OCC2):
        bought(pf, occ, PAID, opened)
    for occ in long_term_occs:
        ltlog.note_entry(opened.date(), occ=occ, filled_at=opened, side="call", qty=1)
    broker = broker or SpyBroker(clock=OPEN)
    eng = Engine(
        ladder=ladder_at(OPEN), portfolio=pf, broker=broker,
        config={**CFG, "held_read_mode": mode}, fetch_news=lambda _now: [],
        fetch_chain=lambda _now: snapshot, propose=lambda *_: [], exit_rules=ExitRules(),
        dry_run=False, marks=lambda: dict(marks),
        held_quotes=held_quotes or (lambda missing: {}), held_reads=reads,
        host_clock=clock or Clock(),
        long_term_lot=((lambda pos: ltlog.lot_side(pos) is not None) if long_term_occs else None))
    return eng, pf, broker


def test_one_lot_s_malformed_quote_took_the_whole_exit_stage_down():
    """The age of each lot's quote is worked out once, at the top of the exit stage (so the held read
    and the loop read one number). It used to be worked out inside the per-position ``try``, so a
    malformed quote skipped ONE lot; moved up, a naive stamp on lot 1 raised out of the whole stage
    and lot 2's stop never sold -- with the read OFF, not only on. Lot 1 is skipped and said so; lot
    2, whose bid is -67%, sells."""
    naive = dt.datetime(2026, 9, 3, 10, 59, 50)                       # no zone: not a datetime
    q1 = dataclasses.replace(chain_quote(OCC, bid=7.0, ask=7.2, last=7.1), quoted_at=naive)
    q2 = dataclasses.replace(chain_quote(OCC2, strike=410.0, bid=3.0, ask=3.2, last=3.1),
                             quoted_at=OPEN - dt.timedelta(seconds=2))
    for mode in ("off", "act"):
        eng, _pf, broker = _two_lot_engine(snapshot=snapshot_of(q1, q2),
                                           marks={OCC: 7.1, OCC2: 3.1}, mode=mode)
        result = eng.tick(OPEN)
        sold = [i.legs[0].quote.occ_symbol for i, _k in broker.submitted]
        assert not any(e.startswith("exits:") for e in result.errors), (mode, result.errors)
        assert sold == [OCC2], (
            f"mode {mode}: one lot's malformed quote took the whole exit stage down; lot 2's stop "
            f"did not sell: {sold}")
        assert any(OCC in line and "exit check raised" in line for line in result.exits), (
            mode, result.exits)


def test_a_read_that_broke_while_choosing_took_the_exit_stage_down():
    """The read is a network call and new code. It raising anywhere, here in the code that sorts its
    answer, must leave every lot priced as it was and say so: lot 2 (a shared-ladder lot at -67%)
    still sells."""
    q2 = dataclasses.replace(chain_quote(OCC2, strike=410.0, bid=3.0, ask=3.2, last=3.1),
                             quoted_at=OPEN - dt.timedelta(seconds=2))
    reads = Reads(HeldReadResult(reads=None, requests=1))             # `.get` on None: raises
    eng, _pf, broker = _two_lot_engine(
        snapshot=snapshot_of(q2), marks={OCC: 8.75, OCC2: 3.1}, long_term_occs=(OCC,), reads=reads)
    result = eng.tick(OPEN)
    sold = [i.legs[0].quote.occ_symbol for i, _k in broker.submitted]
    assert reads.calls == [[OCC]], "the read was not sent, so this proved nothing"
    assert not any(e.startswith("exits:") for e in result.errors), result.errors
    assert sold == [OCC2], f"the read's failure took lot 2's stop down with it: {sold}"
    assert any("HELD READ FAILED" in e for e in result.errors), result.errors


def test_a_second_lot_was_sold_on_a_read_that_aged_while_the_first_lots_order_was_out():
    """The age at the decision protects every lot, not only the first. Lot 1's read is 2 s old and
    lot 2's 25 s old on arrival; lot 1's order takes 8 s to come back, so lot 2's quote is 33 s old
    when ITS decision is made, past the exits' 30 s. (Review F3: the loop's own per-lot age was the
    only thing that stopped lot 2 selling, and no test pinned it.)"""
    clock = Clock()
    reads = Reads(HeldReadResult(
        reads={OCC: held_read(bid=7.00, ask=7.20, stamp_age_s=2.0, occ=OCC),
               OCC2: held_read(bid=7.00, ask=7.20, stamp_age_s=25.0, occ=OCC2)},
        requests=1, latency_ms=100.0))
    eng, _pf, broker = _two_lot_engine(
        snapshot=snapshot_of(chain_quote("TSLA261030C00500000", strike=500.0)),
        marks={OCC: 8.75, OCC2: 8.75}, long_term_occs=(OCC, OCC2), reads=reads, clock=clock,
        broker=SlowBroker(clock, clock=OPEN))
    eng.tick(OPEN)
    sold = [i.legs[0].quote.occ_symbol for i, _k in broker.submitted]
    assert sold == [OCC], f"the second lot was sold off a quote that was 33 s old: {sold}"


# ================================== the sale itself: its limit and its interlock (verifier N1, N2)
def test_a_read_filed_under_one_contract_but_quoting_another_sold_the_other_one():
    """The order is built from the read's quote and ``broker.submit`` reads the symbol off the quote.
    A read filed under OCC whose quote is for OCC2 must send no SELL at all: not of OCC2, which the
    engine was never asked about, and not of OCC, whose real price it does not hold."""
    wrong = held_read(bid=7.00, ask=7.20, occ=OCC2)                   # a quote for OCC2
    reads = Reads(HeldReadResult(reads={OCC: wrong}, requests=1))
    eng, pf, broker, _ = build(reads=reads)
    result = eng.tick(OPEN)
    assert reads.calls == [[OCC]], "the read was not sent, so this proved nothing"
    assert not sold(broker), f"a SELL went out off a read for another contract: {broker.submitted}"
    assert pf.positions[OCC].is_open
    assert any("another contract" in e for e in result.errors), result.errors
    # and the lot's own key disagreeing with its quote's, the other way round:
    # the read's own key and its quote disagreeing, each way round:
    key_only = dataclasses.replace(held_read(bid=7.00, ask=7.20, occ=OCC), occ_symbol=OCC2)
    quote_only = dataclasses.replace(held_read(bid=7.00, ask=7.20, occ=OCC),
                                     quote=held_read(bid=7.00, ask=7.20, occ=OCC2).quote)
    for odd in (key_only, quote_only):
        eng, pf, broker, _ = build(reads=Reads(HeldReadResult(reads={OCC: odd}, requests=1)))
        eng.tick(OPEN)
        assert not sold(broker) and pf.positions[OCC].is_open, odd


def test_the_limit_of_a_sale_off_a_read_was_struck_off_the_bid_by_a_different_rule():
    """A sale off a read goes through ``exit_limit`` like every other exit: the printed bid, rounded
    in the direction that fills, with the SHIPPED concession (3 ticks, doubled on a must-fill rung)
    -- not a bid minus a fraction of a cent, and not an unrounded number (verifier mutant E10)."""
    rules = ExitRules(first_concession_ticks=3)                       # the paper default
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, _pf, broker, _ = build(reads=reads, exit_rules=rules)
    eng.tick(OPEN)
    intent, _key = broker.submitted[0]
    limit = intent.limit_price
    ticks = intent.meta["concession_ticks"]
    assert ticks >= 3, f"the shipped concession was not applied: {ticks}"
    assert intent.meta["printed_bid"] == 7.00
    assert abs(limit * 100 - round(limit * 100)) < 1e-9, f"limit {limit} is not on a cent"
    assert 0.85 * 7.00 <= limit < 7.00, f"limit {limit} is not under the printed bid by the concession"
    assert limit == exit_limit(intent.legs[0].quote, "immediate", sellable=7.00, unfilled=0,
                               concession_ticks=ticks), "the limit was not struck by exit_limit"


def test_a_sale_off_a_read_did_not_release_the_standing_sell_first():
    """Every exit takes the venue-resident standing sell off the lot BEFORE its own goes on (two
    sells against one long contract is a naked short the moment the first fills). A sale off a read
    is an exit like any other: it asks the release first, and a release the venue will not confirm
    stops it for the cycle (verifier mutant E11)."""
    order: list[str] = []

    class Ordered(SpyBroker):
        def submit(self, intent, key):
            order.append("submit")
            return super().submit(intent, key)

    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, pf, broker, _ = build(reads=reads)
    broker = Ordered(clock=OPEN)
    eng.broker = broker
    original = eng._release_before_exit

    def spy(pos, now):
        order.append("release")
        return original(pos, now)

    eng._release_before_exit = spy
    eng.tick(OPEN)
    assert order[:2] == ["release", "submit"], f"the standing sell was not released first: {order}"
    assert pf.positions[OCC].is_open is False

    # and a release that cannot be confirmed stops the sale: nothing is sent, the cycle says so
    order.clear()
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, pf, _broker, _ = build(reads=reads)
    broker = Ordered(clock=OPEN)
    eng.broker = broker
    eng._release_before_exit = lambda pos, now: "the standing sell could not be confirmed withdrawn"
    eng.tick(OPEN)
    assert order == [], f"a sale went out beside a standing sell that would not come off: {order}"
    assert pf.positions[OCC].is_open


# ================================================== the same-day sale off a held read (item 4)
def test_a_due_same_day_sale_could_not_sell_off_a_held_read():
    """LONG-TERM-SAME-DAY needs L2: the rung sells off the same fresh PRINTED bid the stop reads,
    so when the chain book has no fresh quote the in-cycle read (``_held_read_picks``) can sell
    it. The lot is five days old, so with the rule on it is overdue at +3% -- inside the target and
    stop band -- and is sold once, labelled ``long_term_session_end``, at the read's printed bid. The
    rule off (the rollback row) holds the identical cycle."""
    reads = Reads(result_of(held_read(bid=9.30, ask=9.50)))        # +3.3% on $9.00: in the band
    eng, pf, broker, _ = build(reads=reads, long_term_same_day_only=True,
                               exit_rules=ExitRules(first_concession_ticks=3))
    eng.tick(OPEN)
    assert reads.calls == [[OCC]], "the overdue lot had no fresh chain quote and was not read"
    assert sold(broker) and pf.positions[OCC].is_open is False
    intent, _key = broker.submitted[0]
    assert intent.meta["reason"] == "long_term_session_end", intent.meta
    assert intent.meta["printed_bid"] == 9.30 and intent.meta["book"].startswith("webull held read")
    assert intent.meta["concession_ticks"] == 6, "a must-fill sale: twice the shipped 3 ticks"

    off = Reads(result_of(held_read(bid=9.30, ask=9.50)))
    eng, pf, broker, _ = build(reads=off, long_term_same_day_only=False)
    eng.tick(OPEN)
    assert not sold(broker) and pf.positions[OCC].is_open


def test_a_due_same_day_sale_with_no_fresh_read_sold_or_stayed_silent():
    """No read answers and the only quote the exit stage holds is 4,929 s old: the due lot HOLDS,
    and the cycle record (``last_exit_look``, served as ``exit_detail``) says a same-day sale is
    due and why it did not go. Never a SESSION_END off the stale book."""
    reads = Reads(HeldReadResult(requests=1))                       # the read came back empty
    eng, pf, broker, _ = build(reads=reads, long_term_same_day_only=True)
    eng.tick(OPEN)
    assert not sold(broker) and pf.positions[OCC].is_open
    reason, detail = eng.last_exit_look[OCC]
    assert reason == "hold" and "same-day sale due" in detail and "no fresh printed bid" in detail


# ============================== a Sell lot of any strategy is read in the cycle (N16, 20 Nov 2026)
def test_a_manual_lot_of_another_strategy_was_not_read_in_the_cycle():
    """19 Nov 12:02: a Sell on a shared-ladder lot was struck from a 119 s old history quote, because
    only a ``long_term`` lot got the in-cycle read. With ``manual_close_fast_lane`` on, a lot with a
    PENDING Sell request is read too, whatever strategy opened it; a lot without one is not (the
    test at ``test_the_read_was_sent_for_a_lot_another_strategy_opened`` stays true for it); and the
    switch off, the ``shadow`` mode, a prod profile and no request each leave it unread."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, _pf, _broker, _ = build(reads=reads, long_term=False)
    eng.manual_close_requested = frozenset({OCC})
    assert eng._held_read_picks(OPEN, {}, {}, {}, {}, set()) != {} and reads.calls == [[OCC]]

    for name, kw, requested in (
            ("no request", {}, frozenset()),
            ("the switch off", {"manual_close_fast_lane": False}, frozenset({OCC})),
            ("shadow mode", {"mode": "shadow"}, frozenset({OCC})),
            ("a prod profile", {"profile": "prod"}, frozenset({OCC})),
            ("manual close off", {"manual_close_enabled": False}, frozenset({OCC})),
            ("another symbol", {}, frozenset({OCC2}))):
        reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
        eng, _pf, _broker, _ = build(reads=reads, long_term=False, **kw)
        eng.manual_close_requested = requested
        assert eng._held_read_picks(OPEN, {}, {}, {}, {}, set()) == {} and reads.calls == [], name


def test_a_cycle_sold_a_sell_lot_off_the_old_book_when_the_read_was_allowed():
    """The whole cycle: a pending Sell on a shared-ladder lot whose only quote is 4,929 s old is
    sold off the in-cycle read (bid 7.00, labelled as a held read), once. With the switch off the same
    cycle sells off the OLD quote and reads nothing: the rollback is exactly the old behaviour."""
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, _pf, broker, _ = build(reads=reads, long_term=False)
    eng.manual_close_requested = frozenset({OCC})
    eng.tick(OPEN)
    assert reads.calls == [[OCC]] and len(broker.submitted) == 1
    intent, _key = broker.submitted[0]
    assert intent.meta["reason"] == "operator_manual"
    assert intent.meta["printed_bid"] == 7.00 and intent.meta["book"].startswith("webull held read")

    reads = Reads(result_of(held_read(bid=7.00, ask=7.20)))
    eng, _pf, broker, _ = build(reads=reads, long_term=False, manual_close_fast_lane=False)
    eng.manual_close_requested = frozenset({OCC})
    eng.tick(OPEN)
    assert reads.calls == [] and len(broker.submitted) == 1
    intent, _key = broker.submitted[0]
    assert intent.meta["printed_bid"] == 8.00, "the switch off did not price off the old book"
