"""F1 (28 Oct 2026): a long-term fill must not reduce the OTHER proposers' remaining
trade count or dollar budget for the day, at the ENGINE level, not just the rule level.

``docs/audit/fix-INTEGRATION-FINAL-verify.md``'s Q2: the rule-level carve-out
(``rules.r16_operator_limits``) correctly keeps R16 from REFUSING a long-term candidate --
``tests/test_long_term_rules.py``'s ``test_long_term_entries_did_not_consume_friday_modes_
one_trade_a_day`` proves that half. But the real ``Engine`` fed R16 a counter
(``AccountState.trades_today``/``spent_today``) that counted every entry, long-term fills
included: two $500 long-term fills left ``trades_today`` at 7 where only 5 drive fills had
happened, costing the drive 2 of its 15 daily slots and 2 of 12 possible dollar-budget fills.
This worked directly against the operator's stated reason for reverting the one-trade cap
("try multiple different strategies at a time"), and made the claim already in
``docs/long-term.md``, ``tbot.engine``'s own module docstring and (once the lead inserts it)
CLAUDE.md -- "a long-term fill does not consume... the other proposers' one trade a day, in
EITHER direction" -- false for the "does not consume" half. That test was rated decorative
for this exact claim by the independent verifier (section 5): it is killed by the R16
carve-out, but passes either way for the counter claim, because nothing in it ever looked at
``Engine.trades_today``/``spent_today``.

This file proves the FULL claim, at the engine level: through ``Engine._record_entry`` (the
real fill-charging path) and ``Engine._opened_on`` (the book-based half of
``Engine.trades_today``, which also decides whether a restart's inherited position makes the
day "unmeasured" for R16's budget).
"""
import datetime as dt

from tbot.app import _note_long_term
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # before Q3 2026 deliveries/earnings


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


def _cfg() -> dict:
    return {**load_config(env={}), "capital": 10_000.0, "max_cost_per_contract": 0,
           "daily_trading_budget": 0, "max_trades_per_day": 0,
           "long_term_max_fires_per_day": 5, "long_term_capital_dollars": 2000.0,
           "max_total_exposure_fraction": 0.95, "max_concurrent_positions": 10,
           # LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): this file's whole subject is
           # whether an "opening_drive"-tagged fill consumes the SAME engine counters a
           # long-term fill does, which needs the drive candidate to actually fill;
           # opening_drive_mode defaults to "shadow" now. tests/legacy_real_tier.py.
           "opening_drive_mode": "act"}


def _entries(result) -> list:
    return [o for o in result.orders if not (o.intent.meta or {}).get("exit")]


def _intent(occ: str, strike: float, price: float, *, strategy: str | None) -> OrderIntent:
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 25), strike=strike,
             bid=price - 0.05, ask=price, last=price - 0.02, delta=0.35, open_interest=500)
    meta = None if strategy is None else {"strategy": strategy}
    return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=price,
                       submitted_at=OPEN, profit_target=price * 15.0, quote_age_s=10.0,
                       underlying_age_s=5.0, meta=meta)


def test_two_long_term_fills_did_not_raise_trades_today_or_spent_today_beside_one_drive_fill():
    """One drive fill ($700) and two long-term fills ($500 each) in the same cycle:
    `Engine.trades_today`/`spent_today` -- what the OTHER proposers' R16 check reads -- must
    read as though ONLY the drive fill happened. Before the F1 fix this read 3 trades and
    $1,700 spent; it must now read 1 trade and $700.
    """
    drive = _intent("TSLA260925C00400000", 400.0, 7.00, strategy="opening_drive")
    lt1 = _intent("TSLA260925C00410000", 410.0, 5.00, strategy=LONG_TERM)
    lt2 = _intent("TSLA260925C00420000", 420.0, 5.00, strategy=LONG_TERM)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[drive.legs[0].quote, lt1.legs[0].quote, lt2.legs[0].quote])
    pf = Portfolio(starting_cash=10_000.0)
    ltlog = LongTermLog(path=None)

    # `on_order` wired exactly as `app.build` wires it (`Engine._record` calls it per order,
    # SYNCHRONOUSLY, right after that order's own fill is applied and before the next
    # candidate in this same cycle is evaluated) -- not a manual, after-the-fact call, which
    # would test a timing this engine never actually has.
    eng = Engine(ladder=ladder_at(OPEN), portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                config=_cfg(), fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                propose=lambda *_: [drive, lt1, lt2], exit_rules=ExitRules(), dry_run=False,
                marks=dict, long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                on_order=lambda order: _note_long_term(ltlog, order))
    result = eng.tick(OPEN)
    filled = _entries(result)
    assert len(filled) == 3, (
        f"the fixture's premise is wrong: not all three candidates filled: "
        f"{[o.intent.legs[0].quote.occ_symbol for o in filled]}; errors: {result.errors}")

    assert eng.trades_today(OPEN) == 1, (
        f"trades_today counted the long-term fills too: {eng.trades_today(OPEN)}")
    assert eng.spent_today(OPEN) == 700.0, (
        f"spent_today counted the long-term premium too: {eng.spent_today(OPEN)}")

    # The long-term strategy's OWN counter (R20's input) still sees both fills -- this fix
    # must not blind R20 to its own fires, only keep them off the OTHER proposers'.
    assert ltlog.fires_on(dt.date(2026, 9, 3)) == 2, "R20's own counter did not see both fills"


def test_control_an_ordinary_fill_alone_still_raises_both_counters():
    """The control: with no long-term candidate at all, one ordinary fill raises
    `trades_today` to 1 and `spent_today` by its own premium -- proving the exclusion above is
    long-term-specific, not a blanket bug that stopped counting anything."""
    drive = _intent("TSLA260925C00400000", 400.0, 7.00, strategy="opening_drive")
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[drive.legs[0].quote])
    pf = Portfolio(starting_cash=10_000.0)

    eng = Engine(ladder=ladder_at(OPEN), portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                config=_cfg(), fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                propose=lambda *_: [drive], exit_rules=ExitRules(), dry_run=False, marks=dict)
    result = eng.tick(OPEN)
    assert _entries(result), f"the control candidate did not fill: {result.errors}"
    assert eng.trades_today(OPEN) == 1
    assert eng.spent_today(OPEN) == 700.0


def test_a_long_term_only_fill_left_trades_today_and_spent_today_at_zero():
    """The other control: with ONLY a long-term fill (no ordinary entry at all), the OTHER
    proposers' counters stay at zero -- not "at least the long-term fill"."""
    lt = _intent("TSLA260925C00410000", 410.0, 5.00, strategy=LONG_TERM)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[lt.legs[0].quote])
    pf = Portfolio(starting_cash=10_000.0)
    ltlog = LongTermLog(path=None)

    eng = Engine(ladder=ladder_at(OPEN), portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                config=_cfg(), fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                propose=lambda *_: [lt], exit_rules=ExitRules(), dry_run=False, marks=dict,
                long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
                on_order=lambda order: _note_long_term(ltlog, order))
    result = eng.tick(OPEN)
    assert _entries(result), f"the long-term candidate did not fill: {result.errors}"
    assert eng.trades_today(OPEN) == 0
    assert eng.spent_today(OPEN) == 0.0


def test_a_long_term_position_already_in_the_book_did_not_mark_the_day_unmeasured():
    """The book-count half of the fix (`Engine._opened_on`): a long-term lot already open from
    BEFORE this process started (the restart case `_observe_day` exists for) must not make
    `spent_today` return `None` ("unmeasured") for the OTHER proposers -- only a position
    `_opened_on` reads as NOT long-term should do that.

    Mutation reproduced directly: with the `long_term_lot` hook left unwired (the engine
    cannot tell the inherited position is this strategy's own), the SAME book makes the day
    unmeasured, proving the exclusion above -- not some other change -- is what fixes it.
    """
    lt_occ = "TSLA260925C00430000"
    pf = Portfolio(starting_cash=10_000.0)
    from tbot.broker.base import Fill
    pf.apply_fill(Fill(occ_symbol=lt_occ, quantity=1, price=5.00, fees=0.0, filled_at=OPEN,
                       spread_at_fill=0.04), fill_key=f"buy-{lt_occ}")
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(dt.date(2026, 9, 3), occ=lt_occ, filled_at=OPEN, side="call", qty=1)

    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(OPEN.astimezone(dt.UTC), content_ts=OPEN.astimezone(dt.UTC))
    ladder = CapabilityLadder(reg)
    ladder.evaluate(OPEN, market_open=True)
    ladder.evaluate(OPEN, market_open=True)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80, quotes=[])

    fixed = Engine(ladder=ladder, portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                   config=_cfg(), fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                   propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False,
                   marks=lambda: {lt_occ: 5.00},
                   long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    assert fixed.spent_today(OPEN) == 0.0, (
        "an inherited long-term lot wrongly marked the day unmeasured for the other proposers")

    # The mutation: the identical book, with no long_term_lot hook wired.
    mutant = Engine(ladder=ladder, portfolio=pf, broker=SimulatedBroker(clock=OPEN),
                    config=_cfg(), fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                    propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False,
                    marks=lambda: {lt_occ: 5.00})
    assert mutant.spent_today(OPEN) is None, (
        "the mutation's premise is wrong: an inherited position should mark the day "
        "unmeasured when the engine cannot tell it is long-term")
