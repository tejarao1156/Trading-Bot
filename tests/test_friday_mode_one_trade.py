"""FRIDAY-MODE item 3 through the engine: the one-trade-a-day MECHANISM, off by default again.

The operator, 19 Oct 2026: "max 1 new trade per day". R16, the one account-wide counter, was
given a built-in default of 1 to enforce it, across every proposer.

The operator, 27 Oct 2026, superseding that ask: "if you make $10 trades per day, we'll make
$120"; "try multiple different strategies at a time"; "even if you buy 10 contracts, you'll make
$150." A whole-bot cap of one trade a day directly contradicted that, so the built-in default of
``max_trades_per_day`` (and the matching fire caps, ``opening_drive_max_fires_per_day`` and
``macd_rsi_max_fires_per_day``, coupled with it on 19 Oct 2026 for the same reason -- "a fire cap
above the day's trade cap is unreachable, so they drop it together") moved back to 15, 15 and 10:
the pre-19-Oct cadence, exactly (``tests/test_the_operator_caps.py``,
``tests/test_macd_rsi_config.py``).

**The one-trade-a-day MECHANISM is not deleted.** R16 still counts FILLED entries account-wide,
is still re-seeded from the ledger after a restart, and still never counts an exit; a settings row
or ``TBOT_MAX_TRADES_PER_DAY=1`` still turns it on, exactly as it did on 19 Oct 2026, should the
operator ever want it again. These tests run the real ``Engine.tick`` with two proposers' intents
(the opening drive's and the MACD/RSI strategy's, tagged as they tag them) with the count
EXPLICITLY set to one in each test's own config (never read from the shipped default, which no
longer is one) and prove the mechanism still:

* refuses the second proposer's fill, in the SAME cycle, once the count is spent
  ("1 trades today, limit 1");
* does not give the day's one trade back when the position it bought is closed;
* is not forgotten across a restart (a fresh engine over the same book);
* counts a second entry in the same contract, at a moved price, as a second trade.

A separate test below proves the new default directly: with no override at all, both proposers
fill in the same cycle, because `max_trades_per_day` is 15 again.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses as dc
import datetime as dt

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.portfolio import Portfolio
from tests.legacy_real_tier import LEGACY_REAL_TIER
from tests.test_engine import OPEN, _close_everything, _priced, make_engine

# The mechanism's own config, set EXPLICITLY rather than read from the shipped default (which is
# 15 / 15 / 10 again since the operator's 27 Oct 2026 decision): a test of the mechanism must not
# silently become a test of nothing if the default ever moves again in either direction.
#
# LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): these tests assert a REAL order reached the
# broker for opening_drive and macd_rsi, which needs both strategies in the "act" tier to even
# ask the question R16's one-trade-a-day counter is about -- their shipped default is now
# "shadow". The subject here is R16, not the demotion.
ONE_TRADE_A_DAY: dict = {
    **LEGACY_REAL_TIER,
    "max_trades_per_day": 1,
    "opening_drive_max_fires_per_day": 1,
    "macd_rsi_max_fires_per_day": 1,
}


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
    """The reproduction, with the count set to one EXPLICITLY (it is not the default): two
    proposers in one cycle. Before the count was spent, both filled."""
    eng = make_engine(
        ladder, snapshot, dry_run=False, portfolio=Portfolio(starting_cash=2000.0),
        config=load_config(env={}) | ONE_TRADE_A_DAY,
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
    """Selling the lot is not un-spending the day: the next cycle's candidate is refused. The
    count is set to one explicitly; the mechanism, not the default, is the subject."""
    pf = Portfolio(starting_cash=2000.0)
    eng = make_engine(
        ladder, snapshot, dry_run=False, portfolio=pf, config=load_config(env={}) | ONE_TRADE_A_DAY,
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
    position opened today, so the day's trade is still spent. The count is one explicitly."""
    pf = Portfolio(starting_cash=2000.0)
    first = make_engine(
        ladder, snapshot, dry_run=False, portfolio=pf, config=load_config(env={}) | ONE_TRADE_A_DAY,
        propose=lambda snap, clusters, result: [_intent(DRIVE, "opening_drive")])
    assert _entries(first.tick(OPEN))
    _close_everything(pf, OPEN)

    later = OPEN + dt.timedelta(minutes=5)
    reborn = make_engine(
        ladder, snapshot, dry_run=False, portfolio=pf, config=load_config(env={}) | ONE_TRADE_A_DAY,
        propose=lambda snap, clusters, result: [_intent(MACD, "macd_rsi")])
    assert reborn.trades_today(later) == 1, "the restart forgot the day's trade"
    result = reborn.tick(later)
    assert _entries(result) == [], result.errors


def test_a_second_entry_in_the_same_contract_was_let_through(ladder, snapshot):
    """The same contract at a moved price is a second DECISION (the idempotency key carries the
    limit), and a second entry: refused at one a day (the count set to one explicitly)."""
    pf = Portfolio(starting_cash=2000.0)
    prices = iter([(1.39, 1.41), (1.49, 1.51)])

    def same_contract(snap, clusters, result):
        bid, ask = next(prices)
        return [_intent(DRIVE, "opening_drive", bid=bid, ask=ask)]

    eng = make_engine(ladder, snapshot, dry_run=False, portfolio=pf,
                      config=load_config(env={}) | ONE_TRADE_A_DAY, propose=same_contract)
    assert _entries(eng.tick(OPEN))
    _close_everything(pf, OPEN)
    later = OPEN + dt.timedelta(minutes=1)
    second = eng.tick(later)
    assert _entries(second) == [], second.errors
    assert any("1 trades today, limit 1" in str(d)
               for _i, d in second.priced_candidates if not d.allowed)


def test_the_shipped_default_is_fifteen_and_both_proposers_fill_in_one_cycle(ladder, snapshot):
    """The operator's 27 Oct 2026 decision, proved directly: with NO override at all,
    `max_trades_per_day` is 15 again (not 1), the matching fire caps are 15 and 10, and two
    proposers' intents in the SAME cycle both fill -- the thing a whole-bot cap of one trade a
    day made impossible, and which this test operationalizes without claiming either proposer
    will in fact fire ten times in a real session."""
    assert DEFAULTS["max_trades_per_day"] == 15
    assert DEFAULTS["opening_drive_max_fires_per_day"] == 15
    assert DEFAULTS["macd_rsi_max_fires_per_day"] == 10
    cfg = load_config(env={})
    assert (cfg["max_trades_per_day"], cfg["opening_drive_max_fires_per_day"],
            cfg["macd_rsi_max_fires_per_day"]) == (15, 15, 10)
    # LEGACY_REAL_TIER: this test is about R16's trade cap, not TIER-PROMOTION's own default
    # (shadow); both strategies need the "act" tier to be able to fill at all.
    cfg = cfg | LEGACY_REAL_TIER

    eng = make_engine(
        ladder, snapshot, dry_run=False, portfolio=Portfolio(starting_cash=2000.0),
        config=cfg,
        propose=lambda snap, clusters, result: [_intent(DRIVE, "opening_drive"),
                                                _intent(MACD, "macd_rsi")])
    result = eng.tick(OPEN)
    bought = [o.intent.legs[0].quote.occ_symbol for o in _entries(result)]
    assert bought == [DRIVE, MACD], (bought, result.errors)
    assert eng.trades_today(OPEN) == 2
