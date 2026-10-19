"""FRIDAY-MODE item 3 through the engine: ONE new trade a day across every proposer.

The operator, 19 Oct 2026: "max 1 new trade per day". R16 is the one account-wide counter. These
tests run the real ``Engine.tick`` with two proposers' intents (the opening drive's and the
MACD/RSI strategy's, tagged as they tag them) and prove:

* the first fills and the second, in the SAME cycle, is refused by R16 ("1 trades today, limit 1");
* a position that was closed does not give the trade back;
* a restart (a fresh engine over the same book) does not forget it;
* a second entry in the same contract, at a moved price, is a second trade.

The drive's and the MACD/RSI strategy's own fire caps are 1 as well, so the counter is the same
number from every side (``tests/test_the_operator_caps.py``).

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses as dc
import datetime as dt

import pytest

from tbot.config import load_config
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.portfolio import Portfolio
from tests.test_engine import OPEN, _close_everything, _priced, make_engine


@pytest.fixture()
def ladder():
    """A capability ladder at full strength at 11:00 ET (the engine tests' own, restated)."""
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    for name in registry.sources:
        registry.get(name).record_success(OPEN.astimezone(dt.UTC),
                                          content_ts=OPEN.astimezone(dt.UTC))
    lad = CapabilityLadder(registry)
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    return lad


DRIVE = "TSLA260918C00380000"
MACD = "TSLA260918C00385000"


def _intent(occ: str, strategy: str, *, bid: float = 1.39, ask: float = 1.41):
    return dc.replace(_priced(occ, bid=bid, ask=ask), meta={"strategy": strategy})


def _entries(result):
    return [o for o in result.orders if not (o.intent.meta or {}).get("exit")]


def test_one_trade_a_day_let_a_second_proposer_in(ladder, snapshot):
    """The reproduction: two proposers in one cycle. Before the count was one, both filled."""
    eng = make_engine(
        ladder, snapshot, dry_run=False, portfolio=Portfolio(starting_cash=2000.0),
        config=load_config(env={}),
        propose=lambda snap, clusters, result: [_intent(DRIVE, "opening_drive"),
                                                _intent(MACD, "macd_rsi")])
    result = eng.tick(OPEN)
    bought = [o.intent.legs[0].quote.occ_symbol for o in _entries(result)]
    assert bought == [DRIVE], (bought, result.errors)
    refused = [(i.meta.get("strategy"), d.reason_codes, str(d))
               for i, d in result.priced_candidates if not d.allowed]
    assert len(refused) == 1 and refused[0][0] == "macd_rsi" and refused[0][1] == ["R16"], refused
    assert "1 trades today, limit 1" in refused[0][2], refused
    assert eng.trades_today(OPEN) == 1


def test_a_closed_trade_gave_the_days_one_trade_back(ladder, snapshot):
    """Selling the lot is not un-spending the day: the next cycle's candidate is refused."""
    pf = Portfolio(starting_cash=2000.0)
    eng = make_engine(
        ladder, snapshot, dry_run=False, portfolio=pf, config=load_config(env={}),
        propose=lambda snap, clusters, result: [_intent(MACD, "macd_rsi")])
    first = eng.tick(OPEN)
    assert [o.intent.legs[0].quote.occ_symbol for o in _entries(first)] == [MACD]
    _close_everything(pf, OPEN)
    assert not pf.open_positions
    later = OPEN + dt.timedelta(minutes=1)
    eng.propose = lambda snap, clusters, result: [_intent(DRIVE, "opening_drive")]
    second = eng.tick(later)
    assert _entries(second) == [], second.errors
    assert eng.trades_today(later) == 1
    reasons = [str(d) for _i, d in second.priced_candidates if not d.allowed]
    assert any("1 trades today, limit 1" in r for r in reasons), reasons


def test_a_restart_forgot_the_days_one_trade(ladder, snapshot):
    """A fresh engine over the same book (a restart replays the ledger into it) counts the
    position opened today, so the day's trade is still spent."""
    pf = Portfolio(starting_cash=2000.0)
    first = make_engine(
        ladder, snapshot, dry_run=False, portfolio=pf, config=load_config(env={}),
        propose=lambda snap, clusters, result: [_intent(DRIVE, "opening_drive")])
    assert _entries(first.tick(OPEN))
    _close_everything(pf, OPEN)

    later = OPEN + dt.timedelta(minutes=5)
    reborn = make_engine(
        ladder, snapshot, dry_run=False, portfolio=pf, config=load_config(env={}),
        propose=lambda snap, clusters, result: [_intent(MACD, "macd_rsi")])
    assert reborn.trades_today(later) == 1, "the restart forgot the day's trade"
    result = reborn.tick(later)
    assert _entries(result) == [], result.errors


def test_a_second_entry_in_the_same_contract_was_let_through(ladder, snapshot):
    """The same contract at a moved price is a second DECISION (the idempotency key carries the
    limit), and a second entry: refused at one a day."""
    pf = Portfolio(starting_cash=2000.0)
    prices = iter([(1.39, 1.41), (1.49, 1.51)])

    def same_contract(snap, clusters, result):
        bid, ask = next(prices)
        return [_intent(DRIVE, "opening_drive", bid=bid, ask=ask)]

    eng = make_engine(ladder, snapshot, dry_run=False, portfolio=pf,
                      config=load_config(env={}), propose=same_contract)
    assert _entries(eng.tick(OPEN))
    _close_everything(pf, OPEN)
    later = OPEN + dt.timedelta(minutes=1)
    second = eng.tick(later)
    assert _entries(second) == [], second.errors
    assert any("1 trades today, limit 1" in str(d)
               for _i, d in second.priced_candidates if not d.allowed)


def test_the_rollback_count_let_the_second_proposer_in_again(ladder, snapshot):
    """The way back is one row: ``max_trades_per_day`` 15 and the first cycle fills both."""
    eng = make_engine(
        ladder, snapshot, dry_run=False, portfolio=Portfolio(starting_cash=2000.0),
        config=load_config(env={}) | {"max_trades_per_day": 15},
        propose=lambda snap, clusters, result: [_intent(DRIVE, "opening_drive"),
                                                _intent(MACD, "macd_rsi")])
    result = eng.tick(OPEN)
    assert [o.intent.legs[0].quote.occ_symbol for o in _entries(result)] == [DRIVE, MACD]
