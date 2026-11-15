"""MACD-RSI, the indicator exit rung (``ExitReason.MACD_RSI``, ``macd_rsi_exit``).

The operator, 18 Oct 2026, about the MACD/RSI strategy only: "when macd and rsi at lowest and buy
it will go up and sell max money and when macd and rsi in top it iwll come down" (docs/macd-rsi.md).
A lot the strategy opened is sold INTO PROFIT when the closed five-minute bars read as the reversal
against it. The repository's own evidence says a "sell when RSI/MACD reverse" exit did worse than a
plain hold (entry-timing.md: -4.77 bp, t -1.68), so this is a decision acted on, not a finding, and
the rung is built to be measured. What these tests hold it to:

* it NEVER sells at or under the price paid, on a bid nobody printed, on a bar that closed before
  the fill or had not yet closed, with its switch off, or on a verdict that did not fire;
* it converts only what would have been TRAIL, TREND, THETA, TIME or a hold -- TARGET, QUICK_PROFIT,
  STOP and GIVEBACK keep their names and their prices;
* the engine hands the verdict only for the lot the app's hook says is the strategy's, never
  calls the hook while the switch is off, and survives a hook that raises;
* a sale in profit joins the re-buy cool-off, and an in-cycle retry never turns it into a loss sale.

Every test is named after the mistake it prevents.

MUTATION RECIPES (each applied to ``src/tbot/risk/exits.py`` or ``src/tbot/engine.py``, the named
test run, the file restored and its sha256 compared with the one taken before). On the builder's
run every mutant below FAILED the test named (36 of 36) and every file came back with the same
sha256. The first line of a mutant is the defect reinstated:

* M1  ``mr_gain > 0.0`` -> ``mr_gain >= 0.0``      -> test_the_indicator_exit_sold_at_a_loss
* M2  delete the ``mr_gain > 0.0`` test (always sell) -> test_the_indicator_exit_sold_at_a_loss
* M3  ``fresh_printed_bid(sellable, printed_bid, quote_age_s, r)`` -> ``..., 0.0, r)`` (age ignored)
      -> test_the_indicator_exit_sold_on_a_bid_nobody_printed
* M4  ``mr_bid = sellable`` (the printed bid ignored) -> test_the_indicator_exit_sold_on_a_bid_nobody_printed
* M5  delete ``and printed_bid is not None``        -> test_the_indicator_exit_sold_on_a_bid_nobody_printed
* M6  ``bar_closes_at > opened_at`` -> ``>=``       -> test_the_indicator_exit_sold_on_a_bar_that_closed_before_the_fill
* M7  delete ``and macd_rsi_exit.bar_closes_at > opened_at`` -> same test
* M8  ``now >= macd_rsi_exit.bar_closes_at`` -> ``now > ...`` -> test_the_indicator_exit_sold_on_a_bar_that_had_not_closed
* M9  delete ``and now >= macd_rsi_exit.bar_closes_at`` -> same test
* M10 delete ``r.macd_rsi_exit_enabled and``        -> test_the_indicator_exit_fired_with_its_switch_off
* M11 ``fired is True`` -> ``fired is not False``  -> test_the_exit_ladder_changed_when_the_indicator_exit_was_added
* M12 move the rung above QUICK_PROFIT              -> test_the_indicator_exit_preempted_a_rung_that_already_sold
* M13 move the rung below LOSER_CUT                 -> test_the_indicator_exit_could_not_convert_the_rungs_below_it
* M14 engine: call the hook although the switch is off -> test_the_indicator_exit_sold_a_lot_another_strategy_opened
* M15 engine: return ``verdict`` whatever its type  -> test_a_producer_that_returned_the_wrong_type_sold_a_lot
* M16 engine: let a hook exception out              -> test_a_failing_indicator_producer_stopped_the_exit_stage
* M17 engine: drop ``macd_rsi_exit=`` from the should_exit call -> test_the_indicator_exit_sold_a_lot_another_strategy_opened
* M18 engine: drop the look text                    -> test_the_indicator_verdict_was_invisible_on_the_exit_look
* M19 remove MACD_RSI from COOLOFF_AFTER_PROFIT     -> test_an_indicator_sale_in_profit_was_bought_straight_back
* M20 remove MACD_RSI from COOLOFF_NEEDS_A_GAIN     -> test_an_indicator_sale_that_realised_a_loss_was_filed_as_a_profit
* M21 ``GAIN_REASONS`` without MACD_RSI              -> test_a_retry_into_a_bid_under_the_price_paid_turned_the_indicator_exit_into_a_loss
* M22 delete ``MacdRsiExitVerdict.__post_init__``'s check -> test_a_naive_indicator_bar_stamp_was_accepted
* M11b ``fired is True`` -> ``fired is not False``, the differential alone -> the same test
* M11d delete ``r.macd_rsi_exit_enabled and``, the differential alone    -> the same test
* M18b engine: leave ``macd_rsi_verdict is not None`` out of the exit-look condition
      -> test_the_indicator_verdict_was_invisible_on_the_exit_look

The $30 target (engine.py ``_rules_for_position``; T2-T5, T10 and T11 are in exits.py
``profit_target_rules``, the rest in the engine):

* T1  ``target = hook(pos)`` -> ``target = None`` (the hook ignored)
      -> test_the_twelve_dollar_tier_sold_a_macd_rsi_lot_before_its_thirty_dollar_target
* T2  the override does not switch the tier on (a prod-shaped ladder) -> same test
* T3  the override keeps the global $12 instead of the target       -> same test
* T4  a quote with no ask leaves the override standing   -> test_the_take_profit_sold_a_macd_rsi_lot_on_a_one_sided_book
* T5  drop the finite-and-positive check on the answer   -> test_a_take_profit_answer_that_was_not_a_target_moved_the_rules
* T10 let a bool through as a target                     -> same test
* T11 drop the finite-and-positive check on the ask      -> test_the_take_profit_sold_a_macd_rsi_lot_on_a_one_sided_book
* T6  let a hook exception out                           -> test_a_failing_take_profit_hook_stopped_the_exit_stage
* T7  drop the prod-profile guard                        -> test_a_prod_profile_consulted_the_take_profit_hook
* T8  every lot gets the target (the override leaks)     -> test_the_thirty_dollar_target_reached_a_drive_lot
* T9  ``should_exit(rules=self._rules_at(now))`` again   -> the $30 test and
      test_the_take_profit_had_no_production_reader_in_the_engine
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import itertools
import logging
import os
import pathlib
import time
from dataclasses import replace

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine, ExitRequote
from tbot.market_calendar import ET
from tbot.risk import exits
from tbot.risk.exits import (
    COOLOFF_AFTER_PROFIT,
    COOLOFF_NEEDS_A_GAIN,
    GAIN_REASONS,
    MUST_FILL_REASONS,
    ExitReason,
    ExitRules,
    GivebackReading,
    MacdRsiExitVerdict,
    TrendVerdict,
    should_exit,
)
from tests.test_exits_and_marks import NOW as ENGINE_NOW
from tests.test_exits_and_marks import _book, _engine
from tests.test_risk_rules import quote

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ================================================================= the pure ladder
# Mid-session on a normal trading Friday, well clear of the close (the date test_exits.py uses).
NOW = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)
PAID = 1.20
ON = ExitRules(macd_rsi_exit_enabled=True)
WORDS = "call lot, 10:55 bar: the MACD histogram turned down"


def verdict(*, fired=True, closes_at=NOW - dt.timedelta(seconds=30), reason=WORDS):
    return MacdRsiExitVerdict(fired=fired, bar_closes_at=closes_at, reason=reason)


def inputs(**kw):
    """A lot filled ten minutes ago whose bid is a fresh, printed +$3 over the price paid, with a
    fired verdict on a bar that closed after the fill: the rung's own worked example."""
    base = dict(now=NOW, entry_price=PAID, mark=1.24, opened_at=NOW - dt.timedelta(minutes=10),
                expiry=EXPIRY, theta=None, sellable=1.23, quote_age_s=5.0, printed_bid=1.23,
                rules=ON, macd_rsi_exit=verdict())
    base.update(kw)
    return base


def decide(**kw):
    return should_exit(**inputs(**kw))


def without_the_verdict(**kw):
    base = inputs(**kw)
    base.pop("macd_rsi_exit")
    return should_exit(**base)


def priced(bid, **kw):
    """A lot whose fresh, printed bid is exactly ``bid`` (the mark a cent over)."""
    return decide(mark=round(bid + 0.01, 2), sellable=bid, printed_bid=bid, **kw)


def test_the_rung_fires_on_a_printed_gain_and_says_why():
    """The control every refusal below is measured against: the worked example sells, under its
    own reason, and the detail carries the strategy's words, the bid and the gain a contract."""
    d = decide()
    assert d.reason is ExitReason.MACD_RSI and d.should_close and d.urgency == "normal"
    assert WORDS in d.detail and "$1.23" in d.detail and "+$3.00" in d.detail, d.detail
    assert str(ExitReason.MACD_RSI) == "macd_rsi_exit"
    # one cent over the price paid is a gain: the boundary is strict, not a margin
    one_cent = priced(1.21)
    assert one_cent.reason is ExitReason.MACD_RSI and "+$1.00" in one_cent.detail, one_cent
    # sold on the LOWER of the corrected and the printed bid (the price the order can book)
    lower = decide(mark=1.40, sellable=1.34, printed_bid=1.26)
    assert lower.reason is ExitReason.MACD_RSI and "$1.26" in lower.detail, lower
    # a verdict with no words still says what it was
    quiet = decide(macd_rsi_exit=verdict(reason=""))
    assert quiet.reason is ExitReason.MACD_RSI and "closed five-minute bars" in quiet.detail


def test_the_indicator_exit_sold_at_a_loss():
    """The mistake this rung must never make: a reversal read on a lot that is not in profit is the
    stop's and the clock's. A bid UNDER the price paid, and a bid at EXACTLY the price paid (a round
    trip that pays the spread for nothing), sell nothing -- whatever the verdict says."""
    for bid in (1.19, 1.20, 1.15, 0.95):
        d = priced(bid)
        assert d.reason is not ExitReason.MACD_RSI, (bid, d)
        assert d.reason is ExitReason.HOLD, (bid, d)
    # and at the price paid with the cents carried as floats (1.2 - 1.2 is exactly 0 here, but the
    # comparison is in whole cents, as every rung of this ladder is)
    assert priced(round(1.1 + 0.1, 2)).reason is not ExitReason.MACD_RSI


def test_the_indicator_exit_sold_on_a_bid_nobody_printed():
    """An optional sell-early rung is withheld on doubt. Not fresh (past ``trail_max_quote_age_s``),
    of unknown age (None counts as stale), a negative or NaN age; no readable bid; a printed bid
    that is NaN, zero or negative; NO printed bid supplied at all (unlike the give-back, a sale at
    the top is never struck on a price whose print is unknown); and the real shape of the mistake,
    a freshmark-shifted 'sellable' of 1.34 the book never printed (the book printed 1.14)."""
    stale = [dict(quote_age_s=31.0), dict(quote_age_s=600.0), dict(quote_age_s=None),
             dict(quote_age_s=-1.0), dict(quote_age_s=float("nan")),
             dict(quote_age_s=float("inf"))]
    unreadable = [dict(sellable=None), dict(sellable=float("nan")), dict(sellable=0.0),
                  dict(sellable=-0.5), dict(sellable=float("inf"))]
    unprinted = [dict(printed_bid=None), dict(printed_bid=float("nan")), dict(printed_bid=0.0),
                 dict(printed_bid=-1.0), dict(printed_bid=float("-inf"))]
    modelled = [dict(mark=1.36, sellable=1.34, printed_bid=1.14),
                dict(mark=1.36, sellable=1.34, printed_bid=1.20)]
    for case in stale + unreadable + unprinted + modelled:
        d = decide(**case)
        assert d.reason is not ExitReason.MACD_RSI, (case, d)
    # the boundary: fresh up to and including the 30 s limit
    assert decide(quote_age_s=30.0).reason is ExitReason.MACD_RSI


def test_the_indicator_exit_sold_on_a_bar_that_closed_before_the_fill():
    """A reversal that happened before the lot existed is not a reason to sell it (the same-bar
    fill in another costume). A bar that closed before the fill, and one that closed in the very
    instant of it, sell nothing; one that closed after it does."""
    opened = NOW - dt.timedelta(minutes=10)
    for stamp in (opened - dt.timedelta(minutes=5), opened - dt.timedelta(seconds=1), opened):
        d = decide(opened_at=opened, macd_rsi_exit=verdict(closes_at=stamp))
        assert d.reason is not ExitReason.MACD_RSI, (stamp, d)
    after = decide(opened_at=opened, macd_rsi_exit=verdict(closes_at=opened + dt.timedelta(seconds=1)))
    assert after.reason is ExitReason.MACD_RSI


def test_the_indicator_exit_sold_on_a_bar_that_had_not_closed():
    """A verdict stamped for a bar that closes after ``now`` read a bar still forming. Sold only
    once ``now`` has reached the bar's close (the instant itself counts)."""
    for ahead in (60, 5, 1):
        d = decide(macd_rsi_exit=verdict(closes_at=NOW + dt.timedelta(seconds=ahead)))
        assert d.reason is not ExitReason.MACD_RSI, (ahead, d)
    assert decide(macd_rsi_exit=verdict(closes_at=NOW)).reason is ExitReason.MACD_RSI
    # a verdict with no bar stamp is not a verdict about a bar
    assert decide(macd_rsi_exit=verdict(closes_at=None)).reason is not ExitReason.MACD_RSI


def test_the_indicator_exit_fired_with_its_switch_off():
    """The dataclass default is OFF, so every bare ``ExitRules()`` (every test, the replays, the Lab)
    is the ladder it was; and a fired verdict handed to a switched-off ladder changes nothing."""
    assert ExitRules().macd_rsi_exit_enabled is False
    off = ExitRules()
    assert decide(rules=off) == without_the_verdict(rules=off)
    assert decide(rules=off).reason is not ExitReason.MACD_RSI
    # also when the other price rungs are on
    busy = ExitRules(quick_profit_enabled=True, giveback_enabled=True, trailing_enabled=True)
    assert decide(rules=busy) == without_the_verdict(rules=busy)
    # and the switch alone, with no verdict, sells nothing
    assert decide(macd_rsi_exit=None).reason is ExitReason.HOLD


def test_an_unread_indicator_verdict_sold_a_lot():
    """Tri-state: fired False (read, no reversal) and fired None (could not be read: no chart,
    stale, warming, holes) sell nothing, with the switch ON and every other condition met."""
    for fired in (False, None):
        d = decide(macd_rsi_exit=verdict(fired=fired))
        assert d.reason is ExitReason.HOLD, (fired, d)
    # truthy but not True is not True
    truthy = MacdRsiExitVerdict(fired=1, bar_closes_at=NOW, reason="x")  # type: ignore[arg-type]
    assert decide(macd_rsi_exit=truthy).reason is ExitReason.HOLD


def test_a_short_leg_was_sold_by_the_indicator_exit():
    """The function's own second gate: only a long, bought lot (``qty > 0``)."""
    assert decide(qty=0).reason is not ExitReason.MACD_RSI
    assert decide(qty=-1).reason is not ExitReason.MACD_RSI
    assert decide(qty=3).reason is ExitReason.MACD_RSI


def test_the_exit_ladder_changed_when_the_indicator_exit_was_added():
    """The differential: over a grid of lots (three prices paid, bids from a loss to a large gain,
    fresh, unknown and stale quotes, two fill times, a mid-session and a flatten clock) and five
    rule sets, a verdict that is None, fired False, fired None or unstamped returns EXACTLY what the
    ladder returns without the argument -- decision, detail and urgency -- and a fired verdict
    handed to a ladder whose switch is off does too."""
    late = dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET)
    rule_sets = [
        ExitRules(),
        ON,
        ExitRules(quick_profit_enabled=True),
        ExitRules(giveback_enabled=True, macd_rsi_exit_enabled=True),
        ExitRules(trailing_enabled=True, trend_mode="act", macd_rsi_exit_enabled=True,
                  loser_cut_enabled=True),
    ]
    inert = [
        None,
        MacdRsiExitVerdict(fired=False, bar_closes_at=NOW - dt.timedelta(seconds=30), reason="no"),
        MacdRsiExitVerdict(fired=None, bar_closes_at=NOW - dt.timedelta(seconds=30), reason="?"),
        MacdRsiExitVerdict(fired=True, bar_closes_at=None, reason="unstamped"),
    ]
    fired = MacdRsiExitVerdict(fired=True, bar_closes_at=NOW - dt.timedelta(seconds=30), reason="x")
    checked = 0
    for rules, entry, offset, age, opened_h, clock in itertools.product(
            rule_sets, (0.40, 1.20, 2.00), (-0.40, -0.05, -0.01, 0.0, 0.01, 0.05, 0.30, 1.0),
            (5.0, None, 600.0), (10 / 60, 3.0), (NOW, late)):
        bid = max(round(entry + offset, 2), 0.01)
        base = dict(now=clock, entry_price=entry, mark=round(bid + 0.01, 2), sellable=bid,
                    printed_bid=bid, quote_age_s=age, expiry=EXPIRY, theta=None, rules=rules,
                    opened_at=clock - dt.timedelta(hours=opened_h))
        want = should_exit(**base)
        for v in inert:
            assert should_exit(**base, macd_rsi_exit=v) == want, (rules, entry, offset, age, v)
            checked += 1
        if not rules.macd_rsi_exit_enabled:
            assert should_exit(**base, macd_rsi_exit=fired) == want, (rules, entry, offset, age)
            checked += 1
    assert checked > 3000


def test_the_indicator_exit_preempted_a_rung_that_already_sold():
    """TARGET, QUICK_PROFIT, STOP and GIVEBACK keep their names, their details and their prices
    when a fired verdict is also passed: the rung sits below every rule that already sells."""
    on_all = ExitRules(macd_rsi_exit_enabled=True, quick_profit_enabled=True, giveback_enabled=True)
    cases = {
        ExitReason.TARGET: dict(mark=1.80, sellable=1.78, printed_bid=1.78),
        ExitReason.QUICK_PROFIT: dict(mark=1.33, sellable=1.32, printed_bid=1.32),
        ExitReason.STOP: dict(mark=0.55, sellable=0.55, printed_bid=0.55),
        ExitReason.GIVEBACK: dict(
            mark=1.24, sellable=1.23, printed_bid=1.23,
            giveback=GivebackReading(fired=True, bid=1.23, previous_bid=1.25, peak_bid=1.25,
                                     armed=True, sell_at=1.23)),
    }
    for reason, case in cases.items():
        with_it = decide(rules=on_all, **case)
        # the same input, rung removed: only the name of the switch differs
        alone = without_the_verdict(rules=on_all, **case)
        assert with_it.reason is reason, (reason, with_it)
        assert with_it == alone, (reason, with_it, alone)


def test_the_indicator_exit_could_not_convert_the_rungs_below_it():
    """The other direction: it sits ABOVE TRAIL, TREND, THETA and the clock, so a lot in profit that
    one of those would have sold on the same bar is sold as the indicator exit (named, with the
    strategy's words) -- and without the verdict each of them is still what it was."""
    open_bell = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    closes = verdict(closes_at=NOW - dt.timedelta(seconds=30))
    scenes = {
        ExitReason.TRAIL: dict(
            entry_price=2.00, mark=2.90, sellable=2.30, printed_bid=2.30, trail_stop=2.35,
            rules=ExitRules(trailing_enabled=True, macd_rsi_exit_enabled=True)),
        ExitReason.TREND: dict(
            entry_price=2.00, mark=2.60, sellable=2.60, printed_bid=2.60,
            opened_at=NOW - dt.timedelta(minutes=5), occ_symbol="TSLA260925C00380000",
            trend_verdict=TrendVerdict(fired=True, bar_ts=NOW - dt.timedelta(seconds=90),
                                       reason="TR-DON(10) adverse edge, still holding"),
            rules=ExitRules(trend_mode="act", macd_rsi_exit_enabled=True)),
        ExitReason.THETA: dict(
            mark=1.22, sellable=1.21, printed_bid=1.21, theta=-1.128, opened_at=open_bell,
            rules=ON),
        ExitReason.TIME: dict(
            now=dt.datetime(2026, 9, 4, 13, 0, tzinfo=ET), mark=1.22, sellable=1.21,
            printed_bid=1.21, theta=-0.01, opened_at=open_bell, rules=ON,
            macd_rsi_exit=verdict(closes_at=dt.datetime(2026, 9, 4, 12, 55, tzinfo=ET))),
    }
    for would_be, scene in scenes.items():
        scene.setdefault("macd_rsi_exit", closes)
        assert without_the_verdict(**scene).reason is would_be, (
            would_be, without_the_verdict(**scene))
        got = decide(**scene)
        assert got.reason is ExitReason.MACD_RSI, (would_be, got)


def test_a_naive_indicator_bar_stamp_was_accepted():
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1): refused where the
    verdict is built, not left to a bare TypeError inside ``should_exit`` or, worse, silently read
    as the host's zone."""
    with pytest.raises(ValueError, match="timezone-aware"):
        MacdRsiExitVerdict(fired=True, bar_closes_at=dt.datetime(2026, 9, 4, 10, 55), reason="x")
    MacdRsiExitVerdict(fired=True, bar_closes_at=NOW, reason="aware is fine")
    MacdRsiExitVerdict(fired=None)                       # no stamp is fine: it says nothing
    assert "MacdRsiExitVerdict" in exits.__all__
    frozen = MacdRsiExitVerdict(fired=True, bar_closes_at=NOW)
    with pytest.raises(dataclasses.FrozenInstanceError):  # a verdict is not edited later
        frozen.fired = False  # type: ignore[misc]


# ================================================================= the engine
E_A = "TSLA260925C00380000"
E_B = "TSLA260925C00385000"
E_EXPIRY = dt.date(2026, 9, 25)
E_PAID = 1.20
E_T0 = ENGINE_NOW - dt.timedelta(minutes=12)           # the fill; cycle k is at E_T0 + k minutes
E_RULES = ExitRules(macd_rsi_exit_enabled=True, expiry_close_before_end_min=30.0,
                    cycle_seconds=60.0, max_hold_hours=1.0, stop_fraction=0.25)
E_WORDS = "call lot, 10:50 bar: the MACD histogram turned down"


def _at(k: float) -> dt.datetime:
    return E_T0 + dt.timedelta(minutes=k)


def _q(occ: str, bid: float, ask: float | None = None):
    return quote(occ_symbol=occ, expiry=E_EXPIRY, bid=bid,
                 ask=round(bid + 0.04, 2) if ask is None else ask, delta=0.30, theta=-0.05)


class _Rec(SimulatedBroker):
    """The paper venue, recording what the engine sends it."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sent: list = []

    def submit(self, intent, idempotency_key):
        self.sent.append(intent)
        return super().submit(intent, idempotency_key)


class _Slips(_Rec):
    """A venue that fills ten cents under the printed bid."""

    def submit(self, intent, idempotency_key):
        order = super().submit(intent, idempotency_key)
        return replace(order, fills=[replace(f, price=round(f.price - 0.10, 2))
                                     for f in order.fills])


class Scene:
    """Two long lots (A and B) bought at $1.20 at E_T0, a fresh book each cycle, an engine whose
    data directories point into ``tmp_path`` (the default is the live bot's own, which a test must
    never read)."""

    def __init__(self, tmp_path, *, rules=E_RULES, hook=None, broker=None, occs=(E_A, E_B),
                 take_profit=None, config=None):
        self.pf = _book(occs[0], price=E_PAID, at=E_T0, cash=1000.0)
        for occ in occs[1:]:
            self.pf.apply_fill(
                Fill(occ_symbol=occ, quantity=1, price=E_PAID, fees=0.04, filled_at=E_T0,
                     spread_at_fill=0.04), fill_key=f"entry:{occ}")
        self.broker = broker or _Rec(clock=E_T0)
        self.config = {**load_config(env={}), "data_dir": str(tmp_path),
                       "parquet_dir": str(tmp_path / "parquet"),
                       "sqlite_path": str(tmp_path / "tbot.sqlite3"), **(config or {})}
        self.engine = _engine(self.pf, None, broker=self.broker, exit_rules=rules,
                              config=self.config, macd_rsi_exit=hook,
                              macd_rsi_take_profit=take_profit,
                              process_started_at=E_T0 - dt.timedelta(hours=1))
        self.occs = occs

    def cycle(self, k, bids, *, started=None, asks=None, marks=None):
        when = _at(k)
        quoted = [_q(occ, bid, (asks or {}).get(occ)) for occ, bid in bids.items()]
        snap = ChainSnapshot(source="cboe", snapshot_ts=when, ingest_ts=when, spot=353.0,
                             quotes=quoted)
        extra = {} if started is None else {"started": started}
        # A mark from the quote's own mid, unless the test says where else it came from (a
        # one-sided book has no mid: its mark is a model or a last trade, not the quote's).
        marks = {q.occ_symbol: (q.mid if (marks or {}).get(q.occ_symbol) is None
                                else marks[q.occ_symbol]) for q in quoted}
        return self.engine._run_exits(when, marks=marks, snapshot=snap, **extra)

    def sold(self):
        return [(i.legs[0].quote.occ_symbol, i.meta["reason"]) for i in self.broker.sent]

    def held(self, occ):
        return self.pf.positions[occ].quantity


def _fired(closes_at):
    def make(reason=E_WORDS):
        return MacdRsiExitVerdict(fired=True, bar_closes_at=closes_at, reason=reason)
    return make


def _hook_for(occ, calls=None, *, reason=E_WORDS):
    """The app's producer, in miniature: a verdict for the ONE lot the strategy opened, ``None``
    for every other (the engine cannot tell whose a lot is; the hook can)."""
    def hook(pos, now):
        if calls is not None:
            calls.append((pos.occ_symbol, now))
        if pos.occ_symbol == occ:
            return MacdRsiExitVerdict(fired=True, bar_closes_at=_at(2), reason=reason)
        return None
    return hook


def test_the_indicator_exit_sold_a_lot_another_strategy_opened(tmp_path):
    """Two lots, both a fresh printed +$3, the hook answers a fired verdict for A (the strategy's)
    and ``None`` for B (another strategy's): only A is sold, under ``macd_rsi_exit``, and B is held.
    With the switch off nothing is sold AND the hook is not even called."""
    calls: list = []
    scene = Scene(tmp_path / "on", hook=_hook_for(E_A, calls))
    lines = scene.cycle(4, {E_A: 1.23, E_B: 1.23})
    assert scene.sold() == [(E_A, "macd_rsi_exit")], scene.sold()
    assert scene.held(E_A) == 0 and scene.held(E_B) == 1
    assert len(lines) == 1 and "macd_rsi_exit" in lines[0] and "[closed]" in lines[0], lines
    assert {occ for occ, _ in calls} == {E_A, E_B}, "the hook is asked about every held lot"
    assert E_WORDS in scene.engine.last_exit_look[E_A][1]
    assert "macd_rsi" not in scene.engine.last_exit_look[E_B][1], "B is not the strategy's lot"

    calls_off: list = []
    off = Scene(tmp_path / "off", rules=replace(E_RULES, macd_rsi_exit_enabled=False),
                hook=_hook_for(E_A, calls_off))
    assert off.cycle(4, {E_A: 1.23, E_B: 1.23}) == []
    assert off.sold() == [] and off.held(E_A) == 1 and off.held(E_B) == 1
    assert calls_off == [], "the producer was called while its switch was off"
    # and a process with no hook wired at all is the same
    none = Scene(tmp_path / "none", hook=None)
    assert none.cycle(4, {E_A: 1.23, E_B: 1.23}) == [] and none.sold() == []


def test_the_indicator_exit_sold_into_a_loss_through_the_engine(tmp_path):
    """The real exit stage: a fired verdict on a lot whose fresh printed bid is exactly the price
    paid, then a cent under it, sells nothing; a cent over it sells."""
    scene = Scene(tmp_path, hook=_hook_for(E_A), occs=(E_A,))
    assert scene.cycle(3, {E_A: 1.20}) == [] and scene.cycle(4, {E_A: 1.19}) == []
    assert scene.sold() == []
    assert len(scene.cycle(5, {E_A: 1.21})) == 1
    assert scene.sold() == [(E_A, "macd_rsi_exit")]


def test_a_failing_indicator_producer_stopped_the_exit_stage(tmp_path, caplog):
    """A cycle never raises, and a producer that fails is 'no verdict this cycle': both lots are
    under their stop (25% on this ladder) and BOTH are sold by the rungs that were never in doubt,
    with the failure logged."""
    def boom(pos, now):
        raise RuntimeError("the producer blew up")

    scene = Scene(tmp_path, hook=boom)
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        lines = scene.cycle(3, {E_A: 0.88, E_B: 0.88})
    assert sorted(scene.sold()) == [(E_A, "stop"), (E_B, "stop")], (scene.sold(), lines)
    assert any("producer failed" in r.getMessage() for r in caplog.records), caplog.text
    # and the producer's failure never stands in for the verdict on a lot in profit
    scene2 = Scene(tmp_path / "again", hook=boom)
    assert scene2.cycle(4, {E_A: 1.23, E_B: 1.23}) == [] and scene2.sold() == []


def test_a_producer_that_returned_the_wrong_type_sold_a_lot(tmp_path):
    """Whatever the hook hands back that is not a ``MacdRsiExitVerdict`` (a bare bool, a dict, a
    TrendVerdict) is no verdict: nothing is read from it and nothing is sold."""
    for junk in (True, {"fired": True}, TrendVerdict(True, bar_ts=_at(2), reason="x"), "sell"):
        scene = Scene(tmp_path / f"junk-{id(junk)}", hook=lambda pos, now, j=junk: j, occs=(E_A,))
        assert scene.engine._macd_rsi_verdict(scene.pf.positions[E_A], now=_at(4)) is None
        assert scene.cycle(4, {E_A: 1.23}) == [] and scene.sold() == []


def test_the_indicator_verdict_was_invisible_on_the_exit_look(tmp_path):
    """The reader: ``/api/positions`` serves ``last_exit_look``'s text as ``exit_detail``. A verdict
    that did not fire (read, no reversal) is said where the operator looks, appended after the
    ordinary look; with the switch off the look is byte for byte the one an engine with no hook
    has."""
    def quiet(pos, now):
        return MacdRsiExitVerdict(
            fired=False, bar_closes_at=_at(2),
            reason="call lot, 10:50 bar: no reversal against the lot")

    scene = Scene(tmp_path / "on", hook=quiet, occs=(E_A,))
    assert scene.cycle(4, {E_A: 1.23}) == [] and scene.sold() == []
    reason, detail = scene.engine.last_exit_look[E_A]
    assert detail.endswith(" | macd_rsi: call lot, 10:50 bar: no reversal against the lot"), detail
    plain = Scene(tmp_path / "plain", hook=None, occs=(E_A,))
    plain.cycle(4, {E_A: 1.23})
    assert plain.engine.last_exit_look[E_A][0] == reason
    assert detail.startswith(plain.engine.last_exit_look[E_A][1])
    assert "macd_rsi" not in plain.engine.last_exit_look[E_A][1]
    off = Scene(tmp_path / "off", rules=replace(E_RULES, macd_rsi_exit_enabled=False), hook=quiet,
                occs=(E_A,))
    off.cycle(4, {E_A: 1.23})
    assert off.engine.last_exit_look[E_A] == plain.engine.last_exit_look[E_A]
    # an unreadable verdict is also said (it is the operator's only clue that the chart is blind)
    def unreadable(pos, now):
        return MacdRsiExitVerdict(fired=None, bar_closes_at=None, reason="no chart to read: warming")

    blind = Scene(tmp_path / "blind", occs=(E_A,), hook=unreadable)
    blind.cycle(4, {E_A: 1.23})
    assert blind.engine.last_exit_look[E_A][1].endswith(" | macd_rsi: no chart to read: warming")
    assert blind.sold() == []


def test_an_indicator_sale_in_profit_was_bought_straight_back(tmp_path):
    """A sale in profit joins the re-buy cool-off, as the other profit sales do: sold at the bid,
    and the strategy's own proposer would otherwise buy the same contract back next bar at the ask
    and pay the spread twice for one thesis. Only the contract that was sold."""
    scene = Scene(tmp_path, hook=_hook_for(E_A))
    scene.cycle(4, {E_A: 1.23, E_B: 1.23})
    assert scene.held(E_A) == 0
    assert E_A in scene.engine._profit_cooloff(_at(4))
    assert E_B not in scene.engine._profit_cooloff(_at(4))
    assert E_A not in scene.engine._cooling_off(_at(4)), "a profit sale is not a loss cool-off"
    assert ExitReason.MACD_RSI in COOLOFF_AFTER_PROFIT
    assert ExitReason.MACD_RSI in GAIN_REASONS


def test_an_indicator_sale_that_realised_a_loss_was_filed_as_a_profit(tmp_path):
    """The rung never fires on a bid at or under the price paid, but a fill is struck at the venue's
    price (a pessimistic simulator, a real venue's slippage) and a sale one tick over the price paid
    can book a loss. That is not a profit sale, so it is not remembered as one -- the refusal would
    say 'sold for a profit' about a loss -- and the loss cooling-off holds the contract instead."""
    scene = Scene(tmp_path, hook=_hook_for(E_A), broker=_Slips(clock=E_T0), occs=(E_A,))
    scene.cycle(4, {E_A: 1.23})
    assert scene.sold() == [(E_A, "macd_rsi_exit")]
    assert scene.pf.positions[E_A].last_round_trip < 0
    assert E_A not in scene.engine._profit_cooloff(_at(4)), "a loss was filed as a profit sale"
    assert E_A in scene.engine._cooling_off(_at(4)), "the loss cooling-off did not hold it"
    assert ExitReason.MACD_RSI in COOLOFF_NEEDS_A_GAIN


# --------------------------------------------------------------- the in-cycle retry
class _Venue(SimulatedBroker):
    """A venue that declines an offer above its live bid (the order rests and is cancelled at the
    deadline) and otherwise fills at the live bid; ``live_bids`` is the live bid at each successive
    submit, the last repeating."""

    def __init__(self, live_bids, **kw):
        super().__init__(**kw)
        self.live_bids = list(live_bids)
        self.offers: list[float] = []

    def resting_sell_on_contract(self, occ):
        return False

    def submit(self, intent, idempotency_key):
        n = len(self.offers)
        self.offers.append(intent.limit_price)
        live = self.live_bids[min(n, len(self.live_bids) - 1)]
        if intent.limit_price > live + 1e-9:
            return PlacedOrder(
                order_id=f"declined-{n}", idempotency_key=idempotency_key,
                status=OrderStatus.CANCELLED, intent=intent, submitted_at=intent.submitted_at,
                venue=self.venue, fills=[])
        leg = intent.legs[0]
        return PlacedOrder(
            order_id=f"filled-{n}", idempotency_key=idempotency_key, status=OrderStatus.FILLED,
            intent=intent, submitted_at=intent.submitted_at, venue=self.venue,
            fills=[Fill(occ_symbol=leg.quote.occ_symbol, quantity=-intent.quantity, price=live,
                        fees=0.04, filled_at=intent.submitted_at, venue=self.venue)])


def _retry_scene(tmp_path, live_bids, requote_bid):
    rules = replace(E_RULES, first_concession_ticks=3, retry_max_in_cycle=1)
    scene = Scene(tmp_path, rules=rules, hook=_hook_for(E_A), broker=_Venue(live_bids, clock=E_T0),
                  occs=(E_A,))

    def ask(occ):
        return ExitRequote(bid=requote_bid, ask=round(requote_bid + 0.02, 2), bid_size=20.0,
                           ask_size=20.0, quoted_at=_at(4) + dt.timedelta(seconds=15))

    scene.engine.exit_requote = ask
    return scene


def test_a_retry_into_a_bid_under_the_price_paid_turned_the_indicator_exit_into_a_loss(tmp_path):
    """A rung that sells a GAIN is not re-offered into a fresh bid under the price paid: that sale
    is a loss the rung did not decide, and the next cycle re-decides. The first offer (printed
    bid $1.26, +$6) is declined by a venue whose live bid is $1.15; the freshest read is $1.18,
    under the $1.20 paid: no second offer. A freshest bid of $1.25 is over the price paid: it goes."""
    under = _retry_scene(tmp_path / "under", [1.15], requote_bid=1.18)
    lines = under.cycle(4, {E_A: 1.26}, started=time.monotonic())
    assert len(under.broker.offers) == 1, under.broker.offers
    assert under.held(E_A) == 1
    assert any("not at or above the $1.20 paid" in ln for ln in lines), lines

    over = _retry_scene(tmp_path / "over", [1.15, 1.25], requote_bid=1.25)
    over.cycle(4, {E_A: 1.26}, started=time.monotonic())
    assert len(over.broker.offers) == 2, over.broker.offers
    assert over.held(E_A) == 0


def test_the_indicator_exit_is_a_gain_rung_not_a_must_fill_rung():
    """It exists to bank a gain, not to be out: it is offered at the ordinary concession and is
    never retried into a loss, the opposite of a stop."""
    assert ExitReason.MACD_RSI not in MUST_FILL_REASONS
    assert ExitReason.MACD_RSI in GAIN_REASONS


# --------------------------------------------------------------- the wiring, by scan
def test_the_indicator_exit_had_no_production_producer_in_the_engine():
    """The engine side of 'built, tested and never called is not a feature': the engine's one
    ``should_exit`` call passes ``macd_rsi_exit`` from something other than a constant, the producer
    method exists and is called, ``Engine.macd_rsi_exit`` is a declared field defaulting to None,
    and the engine names no reason (it parametrises, it does not fork). The app side -- the one
    ``ExitRules(...)`` setting the switch from configuration and the one ``Engine(...)`` passing
    the hook -- is held by ``test_every_exit_reason_the_ladder_can_return_has_a_production_producer``."""
    tree = ast.parse((SRC / "engine.py").read_text())
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "should_exit"]
    assert len(calls) == 1
    kw = {k.arg: k.value for k in calls[0].keywords}
    assert "macd_rsi_exit" in kw and not isinstance(kw["macd_rsi_exit"], ast.Constant)
    methods = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "_macd_rsi_verdict" in methods
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "_macd_rsi_verdict" in attrs, "nothing calls the producer"
    assert "ExitReason.MACD_RSI" not in (SRC / "engine.py").read_text()
    field = Engine.__dataclass_fields__["macd_rsi_exit"]
    assert field.default is None
    sig = inspect.signature(should_exit).parameters["macd_rsi_exit"]
    assert sig.default is None


# ================================================================= the $30 target (take-profit)
# The operator, 18 Oct 2026, about the MACD/RSI strategy's lots only: "if it sees $30 or $40, it has
# to sell it". For those lots the existing quick-profit tier runs at that target in place of the
# global $12 one -- no new reason, no new rung, every safeguard of the tier kept.
GLOBAL_TIER = replace(E_RULES, macd_rsi_exit_enabled=False, quick_profit_enabled=True,
                      quick_profit_dollars=12.0)
TARGET = 30.0


def _target_for(occ, dollars=TARGET, calls=None):
    """The app's closure in miniature: the dollar target for the strategy's lot, ``None`` for
    every other lot."""
    def hook(pos):
        if calls is not None:
            calls.append(pos.occ_symbol)
        return dollars if pos.occ_symbol == occ else None
    return hook


def test_the_twelve_dollar_tier_sold_a_macd_rsi_lot_before_its_thirty_dollar_target(tmp_path):
    """The global tier sells at paid + $12. For the strategy's lot it is replaced by paid + $30:
    at +$15 the lot is HELD (the control, an unmarked lot, sells there), at +$30 it is sold as
    ``quick_profit`` with the $30 named in the detail -- and the same holds when the global tier is
    switched OFF (a lot whose hook names a target brings its own tier)."""
    control = Scene(tmp_path / "control", rules=GLOBAL_TIER, occs=(E_A,))
    control.cycle(4, {E_A: 1.35})
    assert control.sold() == [(E_A, "quick_profit")], "the control: $12 sells a lot at +$15"

    marked = Scene(tmp_path / "marked", rules=GLOBAL_TIER, take_profit=_target_for(E_A),
                   occs=(E_A,))
    assert marked.cycle(4, {E_A: 1.35}) == [] and marked.sold() == [], "sold at +$15 on a $30 target"
    assert marked.cycle(5, {E_A: 1.49}) == [] and marked.sold() == []
    lines = marked.cycle(6, {E_A: 1.50})
    assert marked.sold() == [(E_A, "quick_profit")], marked.sold()
    assert len(lines) == 1 and "[closed]" in lines[0], lines
    assert "$30.00 quick profit" in marked.broker.sent[0].meta["detail"], marked.broker.sent[0].meta

    # the global tier OFF (a prod-shaped ladder): the lot brings its own tier
    bare = replace(GLOBAL_TIER, quick_profit_enabled=False)
    alone = Scene(tmp_path / "alone", rules=bare, take_profit=_target_for(E_A), occs=(E_A,))
    assert alone.cycle(4, {E_A: 1.35}) == [] and alone.sold() == []
    alone.cycle(5, {E_A: 1.50})
    assert alone.sold() == [(E_A, "quick_profit")]
    # and the dial it was given is the dial it used, not the global one
    forty = Scene(tmp_path / "forty", rules=GLOBAL_TIER, take_profit=_target_for(E_A, 40.0),
                  occs=(E_A,))
    assert forty.cycle(4, {E_A: 1.50}) == [] and forty.sold() == []
    forty.cycle(5, {E_A: 1.60})
    assert forty.sold() == [(E_A, "quick_profit")]


def test_the_thirty_dollar_target_reached_a_drive_lot(tmp_path):
    """Two lots in one cycle, both at +$15: the hook names a target for A only. A is held for its
    $30; B (another strategy's lot, the hook answers ``None``) still sells at the global $12 tier.
    With the global tier OFF, B is not sold at +$15 either -- the override is per lot and does not
    leak to a lot the hook did not name, nor edit the engine's own rules."""
    calls: list = []
    scene = Scene(tmp_path / "on", rules=GLOBAL_TIER, take_profit=_target_for(E_A, calls=calls))
    scene.cycle(4, {E_A: 1.35, E_B: 1.35})
    assert scene.sold() == [(E_B, "quick_profit")], scene.sold()
    assert scene.held(E_A) == 1 and scene.held(E_B) == 0
    assert set(calls) == {E_A, E_B}, "the hook is asked about every held lot"
    assert scene.engine.exit_rules is GLOBAL_TIER and GLOBAL_TIER.quick_profit_dollars == 12.0

    off = Scene(tmp_path / "off", rules=replace(GLOBAL_TIER, quick_profit_enabled=False),
                take_profit=_target_for(E_A))
    assert off.cycle(4, {E_A: 1.35, E_B: 1.35}) == [] and off.sold() == []
    # at +$30 only the marked lot is sold: the other has no tier to sell it
    off.cycle(5, {E_A: 1.50, E_B: 1.50})
    assert off.sold() == [(E_A, "quick_profit")], off.sold()


def test_a_failing_take_profit_hook_stopped_the_exit_stage(tmp_path, caplog):
    """A cycle never raises: a hook that fails is 'no override', logged, and every exit rule still
    runs -- both lots under their stop are sold by it, and a lot at +$15 keeps the ordinary global
    $12 tier."""
    def boom(pos):
        raise RuntimeError("the take-profit producer blew up")

    scene = Scene(tmp_path / "stop", rules=GLOBAL_TIER, take_profit=boom)
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        scene.cycle(3, {E_A: 0.88, E_B: 0.88})
    assert sorted(scene.sold()) == [(E_A, "stop"), (E_B, "stop")], scene.sold()
    assert any("take-profit: the producer failed" in r.getMessage() for r in caplog.records)

    ordinary = Scene(tmp_path / "ordinary", rules=GLOBAL_TIER, take_profit=boom, occs=(E_A,))
    ordinary.cycle(4, {E_A: 1.35})
    assert ordinary.sold() == [(E_A, "quick_profit")]


def test_the_take_profit_sold_a_macd_rsi_lot_on_a_one_sided_book(tmp_path):
    """No target sale on a one-sided book, and the global $12 tier must not sell a lot whose target
    is higher. Two layers, both pinned. Through the whole exit stage, with the ask missing (zero,
    NaN, negative) the marked lot is held at +$15 AND at +$30 (the engine's ``sellable`` is
    ``None`` on a quote with no mid, so the tier is withheld for every lot -- the existing
    safeguard). And the override's OWN guard, read where it is made: for the marked lot on a
    one-sided quote the rules say the tier is OFF (not the global $12, not the $30), while a lot
    the hook did not name keeps exactly the rules that stood."""
    for ask in (0.0, float("nan"), -1.0):
        scene = Scene(tmp_path / f"ask-{ask}", rules=GLOBAL_TIER, take_profit=_target_for(E_A))
        scene.cycle(4, {E_A: 1.35, E_B: 1.35}, asks={E_A: ask, E_B: ask},
                    marks={E_A: 1.36, E_B: 1.36})
        scene.cycle(5, {E_A: 1.50, E_B: 1.50}, asks={E_A: ask, E_B: ask},
                    marks={E_A: 1.51, E_B: 1.51})
        assert scene.sold() == [], (ask, "sold the marked lot on a book with one side")
        one_sided = _q(E_A, 1.50, ask)
        rules = scene.engine._rules_for_position(scene.pf.positions[E_A], now=_at(5),
                                                 quote=one_sided)
        assert rules.quick_profit_enabled is False, (ask, "the tier stayed on for the marked lot")
        other = scene.engine._rules_for_position(scene.pf.positions[E_B], now=_at(5),
                                                 quote=_q(E_B, 1.50, ask))
        assert other is scene.engine._rules_at(_at(5)), "the unmarked lot's rules moved"
    # a missing quote altogether is no two-sided book either
    scene = Scene(tmp_path / "no-quote", rules=GLOBAL_TIER, take_profit=_target_for(E_A))
    assert scene.engine._rules_for_position(
        scene.pf.positions[E_A], now=_at(4), quote=None).quick_profit_enabled is False
    # and the same lot on a two-sided book is sold at +$30 (the control for the three above)
    two = Scene(tmp_path / "two", rules=GLOBAL_TIER, take_profit=_target_for(E_A), occs=(E_A,))
    two.cycle(4, {E_A: 1.50})
    assert two.sold() == [(E_A, "quick_profit")]


def test_a_take_profit_answer_that_was_not_a_target_moved_the_rules(tmp_path):
    """The hook answers a finite number over zero, or nothing. ``None``, zero, a negative, NaN,
    infinity, a bool and a string are no target: the rules handed to ``should_exit`` are EXACTLY the
    ones that stood (the same object), not a copy with a nonsense dial in it."""
    for n, junk in enumerate((None, 0.0, -5.0, float("nan"), float("inf"), True, "30", [30.0])):
        scene = Scene(tmp_path / f"junk-{n}", rules=GLOBAL_TIER, occs=(E_A,),
                      take_profit=lambda pos, j=junk: j)
        now = _at(4)
        pos = scene.pf.positions[E_A]
        got = scene.engine._rules_for_position(pos, now=now, quote=_q(E_A, 1.35))
        assert got is scene.engine._rules_at(now), (junk, got)
    scene = Scene(tmp_path / "ok", rules=GLOBAL_TIER, occs=(E_A,), take_profit=_target_for(E_A, 25))
    got = scene.engine._rules_for_position(scene.pf.positions[E_A], now=_at(4),
                                           quote=_q(E_A, 1.35))
    assert got.quick_profit_enabled and got.quick_profit_dollars == 25.0   # an int is a number


def test_a_prod_profile_consulted_the_take_profit_hook(tmp_path):
    """The tier is paper-only (CLAUDE.md section 4): an engine whose configuration is the prod
    profile never asks the hook and never changes a lot's rules, whatever the app wired in."""
    calls: list = []
    scene = Scene(tmp_path, rules=GLOBAL_TIER, occs=(E_A,), config={"profile": "prod"},
                  take_profit=_target_for(E_A, calls=calls))
    scene.cycle(4, {E_A: 1.35})
    assert calls == [], "the hook was consulted on a prod profile"
    assert scene.sold() == [(E_A, "quick_profit")], "the ordinary $12 tier is the prod ladder"


def test_the_take_profit_hook_changed_a_lot_it_did_not_name(tmp_path):
    """The engine-level differential: a process whose hook names no lot (answers ``None`` for
    every position) decides EXACTLY as one with no hook, over a path of bids that crosses the $12
    tier, the stop and a hold: the same orders, the same reasons, the same details, the same exit
    look. And with no hook the rules handed to ``should_exit`` are the ones that always were."""
    path = [1.20, 1.25, 1.30, 1.34, 1.40, 1.00, 0.88, 1.22]
    runs = {}
    for name, hook in (("none", None), ("silent", lambda pos: None)):
        scene = Scene(tmp_path / name, rules=GLOBAL_TIER, take_profit=hook)
        for k, bid in enumerate(path, start=1):
            scene.cycle(k, {occ: bid for occ in scene.occs if scene.held(occ)})
        runs[name] = (
            [(i.legs[0].quote.occ_symbol, i.meta["reason"], i.meta["detail"], i.limit_price)
             for i in scene.broker.sent],
            dict(scene.engine.last_exit_look))
    assert runs["none"] == runs["silent"]
    assert runs["none"][0], "the path sold nothing: the comparison compared nothing"
    scene = Scene(tmp_path / "identity", rules=GLOBAL_TIER, take_profit=None)
    pos = scene.pf.positions[E_A]
    got = scene.engine._rules_for_position(pos, now=_at(4), quote=_q(E_A, 1.35))
    assert got is scene.engine._rules_at(_at(4))


def test_the_take_profit_hid_the_stop_and_the_indicator_exit_of_a_macd_rsi_lot(tmp_path):
    """The target replaces ONLY the quick-profit tier: the stop (25% here) still sells the lot under
    it, and the indicator exit still sells it at +$15 on a fired verdict instead of waiting for the
    $30 -- the two together are the strategy's whole ladder."""
    both = Scene(tmp_path / "both", rules=replace(GLOBAL_TIER, macd_rsi_exit_enabled=True),
                 hook=_hook_for(E_A), take_profit=_target_for(E_A), occs=(E_A,))
    both.cycle(4, {E_A: 1.35})
    assert both.sold() == [(E_A, "macd_rsi_exit")], both.sold()

    stop = Scene(tmp_path / "stop", rules=GLOBAL_TIER, take_profit=_target_for(E_A), occs=(E_A,))
    stop.cycle(3, {E_A: 0.88})
    assert stop.sold() == [(E_A, "stop")], stop.sold()


def test_the_take_profit_had_no_production_reader_in_the_engine():
    """The engine side of the same scan as the indicator exit's: ``should_exit``'s ``rules`` is the
    per-position method (not ``_rules_at`` and not a constant), the method exists, and the hook is
    a declared field defaulting to None. The ladder gained no reason for it. The app side -- the
    ``Engine(...)`` call passing the hook -- belongs to ``app.py``'s own tests."""
    tree = ast.parse((SRC / "engine.py").read_text())
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "should_exit"]
    assert len(calls) == 1
    rules = {k.arg: k.value for k in calls[0].keywords}["rules"]
    assert isinstance(rules, ast.Call) and rules.func.attr == "_rules_for_position", ast.dump(rules)
    assert Engine.__dataclass_fields__["macd_rsi_take_profit"].default is None
    assert [r.value for r in ExitReason].count("macd_rsi_exit") == 1
    # 15, not 14: OPERATOR-MANUAL-CLOSE (9 Nov 2026) added ExitReason.OPERATOR_MANUAL, a reason
    # should_exit itself never returns (Engine._run_exits constructs it directly, before either
    # should_exit or long_term_exits.decide is called) -- unrelated to the take-profit this test
    # guards, but the exhaustive count has to move together with the real enum.
    assert len(list(ExitReason)) == 15, "the take-profit added an exit reason"
