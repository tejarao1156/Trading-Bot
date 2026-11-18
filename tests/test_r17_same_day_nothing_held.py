"""R17-SAME-DAY: nothing is held through Wednesday's report.

The operator chose "New trades allowed Tue and Wed until 14:00 and Thu; every position closes by
15:40 the same day, so nothing is held through Wednesday's report." The allowance rests on that
second clause. This file holds the clause to account, path by path:

* the clock rule: a lot opened at 13:59 ET on the report day is closed by the session-end flatten
  whatever the trend extension, the hold limit, the profit tiers and the indicator hooks say;
* the whole flow through the real engine: R17 admits the entry, the flatten sells it, the book is
  flat before the bell;
* every proposer's lot: the exit stage reads the position and nothing about who opened it, the
  one per-origin input being the two MACD/RSI hooks, and a lot that carries them is closed too;
* the exits the venue does not confirm: an unfilled flatten is offered again on the next cycle,
  and what it can NOT do (there is no exit after the bell, and none while the host sleeps) is
  pinned as a known limit, not hidden;
* the one door in: every order that can reach a venue is sent by the engine, and the engine
  sends an entry only after ``evaluate`` (R17 included).

Each test is named after the mistake it guards. Nothing here touches a venue or a network.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import replace
from pathlib import Path

import pytest

from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    MacdRsiExitVerdict,
    event_aware_rules,
    profit_target_rules,
    should_exit,
    too_late_to_open,
)
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests._host_sleep_support import VENUE, SpyVenue, healthy_ladder
from tests.test_risk_rules import quote

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"

REPORT_DAY = dt.date(2026, 10, 21)               # Wed; Tesla reports 16:05 ET
CALL = "TSLA261023C00380000"
PUT = "TSLA261023P00380000"
NEW = "TSLA261023C00405000"
EXPIRY = dt.date(2026, 10, 23)                   # lives through the report
PAID = 1.20


def at(hour: int, minute: int, second: int = 0, *, day: int = 21) -> dt.datetime:
    return dt.datetime(2026, 10, day, hour, minute, second, tzinfo=ET)


def held_quote(occ: str = CALL, *, bid: float = 1.18, ask: float = 1.22):
    return quote(occ_symbol=occ, expiry=EXPIRY, bid=bid, ask=ask,
                 last=round((bid + ask) / 2, 2), delta=0.30, theta=-0.6)


def new_quote():
    """A 2-cent spread on a $1.40 mid: it clears the cost gate that ships (see
    ``_host_sleep_support.candidate_quote``). It expires AFTER the report, as every contract that
    can be bought on a blackout day does."""
    return quote(occ_symbol=NEW, expiry=EXPIRY, bid=1.39, ask=1.41, last=1.40)


def book_holding(occ: str = CALL, *, opened: dt.datetime) -> Portfolio:
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=PAID, fees=0.04, filled_at=opened,
                       spread_at_fill=0.04, venue=VENUE), fill_key=f"opened:{occ}")
    return pf


def snap(now: dt.datetime, *quotes) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now, spot=353.0,
                         quotes=list(quotes))


def make_engine(now: dt.datetime, portfolio: Portfolio, venue, *, quotes=None, propose=None,
                rules: ExitRules | None = None, config: dict | None = None, **kw) -> Engine:
    quotes = quotes if quotes is not None else (held_quote(),)
    engine = Engine(
        ladder=healthy_ladder(now), portfolio=portfolio, broker=venue,
        config=load_config(env={}) if config is None else config,
        fetch_news=lambda t: [], fetch_chain=lambda t: snap(t, *quotes),
        propose=propose or (lambda *_: []),
        marks=lambda: {q.occ_symbol: round((q.bid + q.ask) / 2, 2) for q in quotes},
        dry_run=False, exit_rules=rules if rules is not None else ExitRules(), **kw)
    engine.reconciled = True
    return engine


def rising_trail(engine: Engine, now: dt.datetime) -> None:
    """Feed the spot trail the readings of a market still moving a call's way (353.0 is the
    snapshot's own spot, which the tick notes itself): the trend extension is earned."""
    for minutes, spot in ((14, 346.0), (9, 348.0), (4, 350.0)):
        engine.spot_trail.note(spot, now - dt.timedelta(minutes=minutes))


def entry(now: dt.datetime) -> OrderIntent:
    q = new_quote()
    return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.41,
                       submitted_at=now, profit_target=q.round_trip_friction() * 10,
                       quote_age_s=60.0, underlying_age_s=5.0)


def decide(now: dt.datetime, *, opened: dt.datetime, occ: str = CALL, trend: float | None = None,
           rules: ExitRules | None = None, mark: float = 1.20, **kw):
    """``should_exit`` on the rules the engine runs on that day (the release-aware flatten)."""
    base = rules if rules is not None else ExitRules(max_hold_hours=1.0)
    return should_exit(now=now, entry_price=PAID, mark=mark, opened_at=opened, expiry=EXPIRY,
                       theta=-0.02, sellable=mark - 0.02, occ_symbol=occ, trend=trend,
                       rules=event_aware_rules(now, base), quote_age_s=2.0,
                       printed_bid=mark - 0.02, **kw)


# ============================================================= 1. the clock rule
def test_a_lot_opened_at_13_59_on_the_report_day_was_carried_past_the_flatten_by_the_trend_extension():
    """The hold limit is one hour; the trend extends it to four. At 15:29 the extension is
    earning the lot more time (the premise: the test is not vacuous), and from 15:30 (the report
    day's lead, as the day before) the flatten sells it however favourable the trend, every minute
    until the bell and after it."""
    opened = at(13, 59)
    held = decide(at(15, 29), opened=opened, trend=+0.02)
    assert held.reason is ExitReason.HOLD and "still moving this position's way" in held.detail, (
        "fixture error: the trend extension must be in play at 15:29")
    for minute in range(30, 60):
        d = decide(at(15, minute), opened=opened, trend=+0.02)
        assert d.reason is ExitReason.SESSION_END, (minute, d)
        assert d.urgency == "immediate"
    for after in (at(16, 0), at(16, 4), at(16, 30)):
        assert decide(after, opened=opened, trend=+0.02).reason is ExitReason.SESSION_END
    # a put on a falling underlying is extended the same way and flattened the same way
    held_put = decide(at(15, 29), opened=opened, occ=PUT, trend=-0.02)
    assert held_put.reason is ExitReason.HOLD
    assert decide(at(15, 30), opened=opened, occ=PUT, trend=-0.02).reason is ExitReason.SESSION_END


def test_the_flatten_waited_for_a_quiet_trend_or_a_missing_one():
    """No extension, an unreadable trend and an adverse trend all reach the same 15:40."""
    opened = at(13, 59)
    for trend in (None, 0.0, -0.05, float("nan")):
        assert decide(at(15, 40), opened=opened, trend=trend).reason is ExitReason.SESSION_END, trend


def test_an_input_to_the_ladder_answered_hold_after_the_flatten_started():
    """Every input the ladder can be handed, at every minute from 15:40 to a half hour after the
    bell, on the report day: the answer is a CLOSE. A missing, broken or non-finite mark is
    UNPRICEABLE (immediate), never a hold; a priceable lot is SESSION_END."""
    opened = at(13, 59)
    marks = [None, float("nan"), float("inf"), 0.0, -1.0, 0.05, 0.60, 1.20, 2.40, 9.99]
    for mark in marks:
        for minute in (*range(40, 60), 60, 61, 90):
            now = at(15, 40) + dt.timedelta(minutes=minute - 40)
            d = should_exit(now=now, entry_price=PAID, mark=mark, opened_at=opened,
                            expiry=EXPIRY, theta=-0.02, sellable=None, occ_symbol=CALL, trend=0.05,
                            rules=event_aware_rules(now, ExitRules(max_hold_hours=1.0)))
            assert d.should_close, (mark, now, d)
            assert d.urgency == "immediate", (mark, now, d)
            assert d.reason in (ExitReason.SESSION_END, ExitReason.UNPRICEABLE), (mark, now, d)
    # a broken entry price is no way to hold the lot either
    for paid in (0.0, -1.0, float("nan")):
        d = should_exit(now=at(15, 45), entry_price=paid, mark=1.2, opened_at=opened,
                        expiry=EXPIRY, rules=ExitRules())
        assert d.should_close and d.reason is ExitReason.UNPRICEABLE


def test_the_flatten_was_outranked_by_a_profit_rung_a_stop_or_a_hook():
    """SESSION_END is step 4 of the ladder: it comes before TARGET, QUICK_PROFIT, STOP, GIVEBACK,
    MACD_RSI, TRAIL, TREND, LOSER_CUT, THETA and the hold. Each rung is given a reason to claim
    the lot at 15:40, and the flatten still names it."""
    opened = at(13, 59)
    now = at(15, 40)
    everything_on = ExitRules(
        max_hold_hours=1.0, trailing_enabled=True, quick_profit_enabled=True,
        quick_profit_dollars=12.0, giveback_enabled=True, trend_mode="act",
        loser_cut_enabled=True, macd_rsi_exit_enabled=True)
    for mark in (0.60, 1.05, 1.20, 1.45, 2.40):          # a stop, a loser, flat, a winner, a target
        d = decide(now, opened=opened, mark=mark, rules=everything_on, trend=+0.02,
                   trail_stop=mark + 0.5, trail_sized_this_cycle=True, peak_bid=mark + 0.10,
                   macd_rsi_exit=MacdRsiExitVerdict(
                       fired=True, bar_closes_at=at(15, 35), reason="the bars read the reversal"))
        assert d.reason is ExitReason.SESSION_END, (mark, d)


def test_the_report_day_had_a_shorter_flatten_lead_than_the_day_before():
    """The mistake: Tue 20 Oct, the day BEFORE the report, flattened from 15:30, but Wed 21 Oct, the
    report day itself -- the one evening a lot carried past the bell is held through the report --
    flattened only from 15:40: 20 one-minute tries to fill before the bell instead of 30. Both
    verifiers named it. The report day of an after-the-close report now gets the same 15:30 lead;
    Thursday (after the report) keeps 15:40."""
    base = ExitRules()
    tue, wed, thu = (at(15, 30, day=20), at(15, 30, day=21), at(15, 30, day=22))
    assert event_aware_rules(tue, base).close_before_end_min == 30.0
    assert event_aware_rules(wed, base).close_before_end_min == 30.0
    assert event_aware_rules(thu, base) is base and base.close_before_end_min == 20.0
    assert decide(tue, opened=at(13, 59, day=20)).reason is ExitReason.SESSION_END
    assert decide(wed, opened=at(13, 59)).reason is ExitReason.SESSION_END
    assert decide(at(15, 29), opened=at(13, 59)).reason is not ExitReason.SESSION_END


def test_an_entry_was_opened_inside_the_flatten_window_on_the_report_day():
    """Nothing is bought after the flatten starts: a lot opened at 15:29:30 would be sold a minute
    later for the clock's sake. The cycle counts as part of the window. The report day flattens
    from 15:30, as the day before does."""
    rules = event_aware_rules(at(15, 0), ExitRules(cycle_seconds=60.0))
    assert too_late_to_open(at(15, 29, 30), rules)
    assert too_late_to_open(at(15, 30), rules)
    assert not too_late_to_open(at(15, 20), rules)
    tue_rules = event_aware_rules(at(15, 0, day=20), ExitRules(cycle_seconds=60.0))
    assert too_late_to_open(at(15, 29, 30, day=20), tue_rules)
    assert not too_late_to_open(at(15, 20, day=20), tue_rules)


def test_the_hold_extension_outlived_its_ceiling_on_the_report_day():
    """The ceiling is four hours; a lot opened at 13:59 would reach it at 17:59 -- after the
    report -- if the flatten did not come first. The flatten is the only thing between them."""
    rules = ExitRules(max_hold_hours=1.0)
    assert rules.max_hold_hours_ceiling == 4.0
    opened = at(13, 59)
    from tbot.risk.exits import trading_hours_between
    assert trading_hours_between(opened, at(16, 0)) < rules.max_hold_hours_ceiling, (
        "the ceiling cannot be what closes a lot opened after 12:00 on this day")
    assert decide(at(15, 40), opened=opened, trend=+0.02, rules=rules).reason is ExitReason.SESSION_END


# ======================================================== 2. the whole flow, in the engine
def run_entry(now: dt.datetime, *, config: dict | None = None):
    pf = Portfolio(starting_cash=5000.0)
    venue = SpyVenue(clock=now)
    engine = make_engine(now, pf, venue, quotes=(new_quote(),),
                         propose=lambda *_: [entry(now)], config=config)
    result = engine.tick(now)
    return pf, venue, result


def r17_detail(result) -> str:
    return " ".join(v.detail for d in result.decisions for v in d.failures if v.rule == "R17")


def test_an_entry_at_13_59_59_on_the_report_day_was_refused_by_the_blackout():
    pf, venue, result = run_entry(at(13, 59, 59))
    assert len(venue.sent) == 1, (result.errors, [str(d) for d in result.decisions])
    assert pf.open_positions and pf.open_positions[0].occ_symbol == NEW


def test_an_entry_at_14_00_00_and_14_05_on_the_report_day_was_allowed():
    for now in (at(14, 0, 0), at(14, 5)):
        pf, venue, result = run_entry(now)
        assert venue.sent == [], f"{now:%H:%M:%S}: {venue.sent}"
        assert not pf.open_positions
        assert "no new position after 14:00 ET on the day of Q3 2026 earnings" in r17_detail(result)


def test_an_entry_on_tuesday_and_thursday_was_refused_by_the_blackout():
    for now in (at(10, 30, day=20), at(10, 30, day=22)):
        pf, venue, result = run_entry(now)
        assert len(venue.sent) == 1, (now, result.errors, [str(d) for d in result.decisions])
        assert pf.open_positions


def test_a_prod_profile_opened_an_entry_inside_the_window_through_the_engine():
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    for now in (at(10, 30, day=20), at(13, 59, 59), at(10, 30, day=22)):
        pf, venue, result = run_entry(now, config=prod)
        assert venue.sent == [] and not pf.open_positions, now
        assert "inside the blackout for Q3 2026 earnings" in r17_detail(result)


def test_a_lot_opened_at_13_59_on_the_report_day_was_still_open_after_the_flatten():
    """The whole flow, through the real engine and the real risk rules: R17 admits the entry at
    13:59:30, the lot is held at 15:29, and at 15:30 the flatten sends the sell and the book is
    flat -- before the bell, with the trend extension asked to hold it and the hold limit long
    gone. The same portfolio is carried across three engines, as a restart would carry it."""
    pf = Portfolio(starting_cash=5000.0)
    opened = at(13, 59, 30)
    venue = SpyVenue(clock=opened)
    entered = make_engine(opened, pf, venue, quotes=(new_quote(),),
                          propose=lambda *_: [entry(opened)]).tick(opened)
    assert len(entered.orders) == 1 and pf.open_positions, entered.errors

    held_at = at(15, 29)
    venue = SpyVenue(clock=held_at)
    held_engine = make_engine(held_at, pf, venue, quotes=(new_quote(),),
                              rules=ExitRules(max_hold_hours=1.0))
    rising_trail(held_engine, held_at)
    held = held_engine.tick(held_at)
    assert held_engine.spot_trail.trend(held_at) >= 0.01, "fixture error: the trend is not rising"
    assert venue.sent == [] and pf.open_positions, (
        "fixture error: the extension must be holding the lot at 15:29", held.errors, held.exits)

    flat_at = at(15, 30, 5)
    venue = SpyVenue(clock=flat_at)
    sold_engine = make_engine(flat_at, pf, venue, quotes=(new_quote(),),
                              rules=ExitRules(max_hold_hours=1.0))
    rising_trail(sold_engine, flat_at)
    sold = sold_engine.tick(flat_at)
    assert len(venue.sent) == 1 and venue.sent[0].legs[0].side is Side.SELL, sold.errors
    assert not pf.open_positions, "the lot was still open after the report day's 15:30 flatten"
    assert any("session_end" in str(line).lower() or "min to close" in str(line)
               for line in sold.exits), sold.exits


# ===================================================== 3. a lot of every proposer
def macd_hooks():
    """The two per-origin inputs there are: the MACD/RSI strategy's take-profit target and its
    indicator verdict. Both claim the lot is fine to hold."""
    return dict(
        macd_rsi_take_profit=lambda pos: 30.0,
        macd_rsi_exit=lambda pos, now: MacdRsiExitVerdict(fired=False, reason="no reversal"))


@pytest.mark.parametrize("origin", ["opening drive", "signal desk", "MACD/RSI"])
def test_a_lot_of_one_proposer_was_left_open_by_the_flatten(origin):
    """The exit stage reads the position, not its author. The opening drive's lot and the signal
    desk's lot are the same object; the MACD/RSI lot also carries a $30 target and an indicator
    exit that says hold. All three are sold at 15:40 on the report day."""
    opened = at(13, 59, 30)
    pf = book_holding(opened=opened)
    flat_at = at(15, 40, 5)
    venue = SpyVenue(clock=flat_at)
    kw, rules = {}, ExitRules(max_hold_hours=1.0)
    if origin == "MACD/RSI":
        kw = macd_hooks()
        rules = replace(rules, macd_rsi_exit_enabled=True)
    engine = make_engine(flat_at, pf, venue, rules=rules, **kw)
    rising_trail(engine, flat_at)       # the trend extension is earned: only the flatten sells it
    result = engine.tick(flat_at)
    assert len(venue.sent) == 1, (origin, result.errors)
    assert not pf.open_positions, f"a {origin} lot was left open by the 15:40 flatten"
    assert any("min to close" in str(line) for line in result.exits), (
        f"the {origin} lot was sold by something other than the flatten: {result.exits}")


def test_the_macd_rsi_target_changed_the_flatten():
    """``profit_target_rules`` replaces the quick-profit fields of ONE lot's rules and nothing
    else: the flatten's lead is the same object before and after."""
    base = ExitRules(max_hold_hours=1.0)
    for target, ask in ((30.0, 1.22), (30.0, None), (None, 1.22), (float("nan"), 1.22)):
        rules = profit_target_rules(base, target, ask)
        assert rules.close_before_end_min == base.close_before_end_min
        assert rules.max_hold_hours_ceiling == base.max_hold_hours_ceiling
        assert decide(at(15, 40), opened=at(13, 59), rules=rules).reason is ExitReason.SESSION_END


def _code_words(source: str, *, strings: bool = True) -> set[str]:
    """The identifiers (and short string literals) of ``source``, comments and prose excluded."""
    import io
    import tokenize

    words: set[str] = set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.NAME:
            words.add(tok.string)
        elif strings and tok.type == tokenize.STRING and len(tok.string) < 60:
            words.add(tok.string.strip("\"'"))
    return words


def test_the_exit_stage_branched_on_who_opened_a_lot():
    """No branch on an author in ``Engine._run_exits``: the only per-origin inputs are the MACD/RSI
    hooks, and ``should_exit`` reads none of them before the flatten."""
    src = (SRC / "engine.py").read_text()
    body = src[src.index("    def _run_exits("):src.index("    def _unpriceable_notice(")]
    names = _code_words(body)
    for word in ("proposer", "origin", "strategy", "opened_by", "authored", "drive_lot",
                 "desk_lot", "signal_desk", "opening_drive"):
        assert word not in names, f"_run_exits reads {word!r}"
    per_origin = {n for n in _code_words(body, strings=False) if "macd" in n}
    assert per_origin == {"macd_rsi_verdict", "_macd_rsi_verdict", "macd_rsi_exit"}, per_origin
    exits = (SRC / "risk" / "exits.py").read_text()
    fn = exits[exits.index("def should_exit("):exits.index("EXIT_CONCESSION_PER_UNFILLED = ")]
    session_end = fn.index("ExitDecision(ExitReason.SESSION_END")
    for hook in ("macd_rsi_exit.fired", "trend_verdict.fired", "giveback.fired", "peak_bid is not None"):
        assert fn.index(hook) > session_end, f"{hook} is read before the flatten"


# ============================================ 4. the exits the venue does not confirm
class DecliningVenue(SpyVenue):
    """A venue that takes an exit order and leaves it unfilled, ``declines`` times, then fills."""

    def __init__(self, declines: int, **kw) -> None:
        super().__init__(**kw)
        self.declines = declines
        self.limits: list[float] = []

    def submit(self, intent, idempotency_key):
        self.log.append("submit")
        self.sent.append(intent)
        self.limits.append(intent.limit_price)
        if len(self.sent) <= self.declines:
            return PlacedOrder(order_id=f"declined-{len(self.sent)}",
                               idempotency_key=idempotency_key, status=OrderStatus.CANCELLED,
                               intent=intent, submitted_at=intent.submitted_at,
                               venue=self.venue, fills=[])
        return super(SpyVenue, self).submit(intent, idempotency_key)


def test_an_unconfirmed_flatten_was_not_offered_again_on_the_next_cycle():
    """15:40 the venue declines the sell; the lot is still open. The next cycle offers it again,
    lower (the concession grows with each unfilled cycle), and when the venue fills it the book is
    flat. Nothing here pretends the first offer worked."""
    pf = book_holding(opened=at(13, 59, 30))
    limits: list[float] = []
    for cycle, minute in enumerate((40, 41, 42)):
        now = at(15, minute, 5)
        venue = DecliningVenue(declines=0 if minute == 42 else 99, clock=now)
        engine = make_engine(now, pf, venue, rules=ExitRules(max_hold_hours=1.0))
        rising_trail(engine, now)
        engine._unfilled_exit_cycles[CALL] = cycle      # the process's own count of declined offers
        engine.tick(now)
        limits += venue.limits
        assert venue.sent, f"{now:%H:%M}: the flatten was not offered"
        assert all(i.legs[0].side is Side.SELL for i in venue.sent)
        if minute < 42:
            assert pf.open_positions, "the venue declined: the lot is still open"
    assert not pf.open_positions, "the third offer filled and the book is flat"
    assert limits[0] > limits[-1], f"each unfilled cycle concedes more: {limits}"


def test_a_flatten_the_venue_never_confirmed_was_reported_as_closed():
    """Three unfilled cycles raise the EXIT NOT FILLING finding: a lot that cannot be closed is
    said out loud on the cycle record, the dashboard's reader, not logged and forgotten."""
    pf = book_holding(opened=at(13, 59, 30))
    last = None
    for i in range(4):
        now = at(15, 40 + i, 5)
        venue = DecliningVenue(declines=99, clock=now)
        engine = make_engine(now, pf, venue, rules=ExitRules(max_hold_hours=1.0))
        rising_trail(engine, now)
        engine._unfilled_exit_cycles[CALL] = i
        last = engine.tick(now)
    assert pf.open_positions
    assert any("EXIT NOT FILLING" in e for e in last.errors), last.errors


class AskableVenue(SpyVenue):
    """A venue whose first exit raises with an unknown outcome, and which can be asked what rests."""

    def __init__(self, *, raise_first: bool, answer, **kw) -> None:
        super().__init__(**kw)
        self.raise_first = raise_first
        self.answer = answer            # False, True, or an Exception to raise
        self.asked = 0

    def resting_sell_on_contract(self, occ):
        self.asked += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def submit(self, intent, idempotency_key):
        if self.raise_first and not self.sent:
            self.sent.append(intent)
            raise BrokerError("webull: order was sent and its outcome is unknown")
        return super().submit(intent, idempotency_key)


def test_a_flatten_with_an_unknown_outcome_was_never_sent_again():
    """The 6 Oct shape: the sell is sent and the answer is lost. The engine does not send a second
    sell beside one that may be live; the next cycle asks the venue what rests, and when the venue
    says nothing does, the sell goes out again and the book is flat. The same engine object is
    kept across the two cycles, as the process keeps it."""
    pf = book_holding(opened=at(13, 59, 30))
    first = at(15, 40, 5)
    venue = AskableVenue(raise_first=True, answer=False, clock=first)
    engine = make_engine(first, pf, venue, rules=ExitRules(max_hold_hours=1.0))
    rising_trail(engine, first)
    engine.tick(first)
    assert pf.open_positions and CALL in engine._exit_outcome_unknown
    second = at(15, 41, 5)
    venue._clock = second
    engine.fetch_chain = lambda t: snap(t, held_quote())
    rising_trail(engine, second)
    result = engine.tick(second)
    assert not pf.open_positions, ("the retry was not sent", result.errors, result.exits)
    assert len(venue.sent) == 2


def test_a_flatten_the_venue_could_not_be_asked_about_was_reported_as_sent():
    """KNOWN LIMIT, pinned: when the venue cannot say what rests on the contract the engine will
    not send a second sell (two sells against one long lot is a naked short). The lot stays open,
    and from the third cycle the record says so in words an operator reads: EXIT NOT SENT."""
    pf = book_holding(opened=at(13, 59, 30))
    venue = AskableVenue(raise_first=True, answer=RuntimeError("open orders unreadable"),
                         clock=at(15, 40, 5))
    engine = make_engine(at(15, 40, 5), pf, venue, rules=ExitRules(max_hold_hours=1.0))
    last = None
    for minute in range(40, 45):
        now = at(15, minute, 5)
        engine.fetch_chain = lambda t: snap(t, held_quote())
        rising_trail(engine, now)
        last = engine.tick(now)
    assert pf.open_positions, "no second sell was sent beside one that may be live"
    assert len(venue.sent) == 1
    assert any("EXIT NOT SENT" in e and CALL in e for e in last.errors), last.errors


def test_there_is_no_exit_after_the_bell_known_limit():
    """KNOWN LIMIT, pinned so nobody assumes otherwise (docs/r17-same-day.md): a cycle after the
    close sends nothing, so a flatten the venue never confirmed by 16:00 leaves the lot open
    through the 16:05 report. The guard is the margin (14:00 cut-off, 15:40 flatten with the
    cycle's 60 s retries) and the host staying awake -- not a code path."""
    pf = book_holding(opened=at(13, 59, 30))
    now = at(16, 0, 30)
    venue = SpyVenue(clock=now)
    result = make_engine(now, pf, venue, rules=ExitRules(max_hold_hours=1.0)).tick(now)
    assert venue.sent == [] and pf.open_positions
    assert result.market_open is False


# ================================================================= 5. the one door in
def test_an_order_reached_a_venue_without_passing_through_the_engine():
    """Every ``.submit(`` that can send an order to a venue is in ``engine.py``. The Strategy Lab
    sends to its own paper books, never to the venue. A new caller anywhere else fails here, so
    that a new path to a venue is read before it is trusted with the report-day promise."""
    callers = set()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith("broker/") or rel in ("llm/egress.py", "data/sources.py"):
            continue
        text = path.read_text()
        if ".submit(" in text:
            package = ".".join(["tbot", *rel.split("/")[:-1]])
            if rel in THREAD_POOL_ONLY and not _venue_submit_problems(text, package):
                continue
            callers.add(rel)
    assert callers == {"engine.py", "shadow_learning/research/lab.py"}, callers


# R4 (17 Nov 2026): the option-chain reader sends its price requests on a thread pool,
# ``self._pool.submit(fn, *args)`` on a ``concurrent.futures.ThreadPoolExecutor``. That is
# Python's executor starting a thread, not an order. The file is exempt only while every
# ``.submit(`` in it is on ``self._pool``, exactly one class owns an attribute named ``_pool`` and
# builds it as a ThreadPoolExecutor, every submit sits in that class, and the file imports nothing
# from ``tbot.broker`` in any spelling (absolute, ``from tbot import broker``, relative, dynamic).
# Anything else puts it back in the set above. (Tightened 18 Nov 2026, item 13: the first version
# let a relative or ``from tbot import broker`` import and a second class with a ``_pool`` through.)
THREAD_POOL_ONLY = frozenset({"data/webull_chain.py"})


def _is_broker_module(name):
    return name == "tbot.broker" or name.startswith("tbot.broker.")


def _dotted(node):
    """``a.b.c`` for a chain of attribute reads on a name, else ``None``."""
    import ast
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _import_problems(node, package):
    """What an import statement could bring in from ``tbot.broker``, by name or by position.

    Judged on the ABSOLUTE module: a relative import is resolved against ``package`` (the dotted
    package of the file the text came from, ``tbot.data`` for ``data/webull_chain.py``), and every
    imported NAME is joined to its module (``from tbot import broker`` is ``tbot.broker``). A relative
    import that leaves the package, and any star import, cannot be read and is a problem. So is the
    ``tbot`` package object itself (``import tbot``, ``import tbot as t``: ``t.broker`` and
    ``getattr(t, 'broker')`` need no further import) and anything from ``importlib`` (an aliased
    ``import_module`` is a name the call check cannot see)."""
    import ast
    problems = []
    if isinstance(node, ast.Import):
        for a in node.names:
            if _is_broker_module(a.name):
                problems.append("imports tbot.broker")
            elif a.name == "tbot":
                problems.append("imports the tbot package object (t.broker needs no import of its own)")
            elif a.name == "importlib" or a.name.startswith("importlib."):
                problems.append("imports importlib")
        return problems
    base = node.module or ""
    if node.level:
        parts = package.split(".") if package else []
        keep = len(parts) - (node.level - 1)
        if keep < 1:
            return [f"a relative import ({'.' * node.level}{node.module or ''}) leaves the package"]
        base = ".".join(parts[:keep] + ([node.module] if node.module else []))
    elif base == "importlib" or base.startswith("importlib."):
        return ["imports from importlib"]
    for alias in node.names:
        if alias.name == "*":
            problems.append(f"a star import from {'.' * node.level}{node.module or ''}")
            continue
        if _is_broker_module(base) or _is_broker_module(f"{base}.{alias.name}"):
            problems.append("imports tbot.broker")
    return problems


def _docstring_ids(tree):
    """The ids of every docstring constant (module, class, function): prose, not code."""
    import ast
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                ids.add(id(first.value))
    return ids


def _venue_submit_problems(text, package="tbot.data"):
    """Why a file's ``.submit(`` calls might reach a venue; empty when every one is a thread pool.

    Three things must all hold. (1) The file reaches nothing in ``tbot.broker``, in any spelling:
    absolute, ``from tbot import broker``, relative (resolved against ``package``); and it has none of
    the ways round an ``import`` statement: ``import tbot`` / ``import tbot as t``, ``importlib`` in any
    form, ``__import__``, ``import_module``, ``exec``, ``eval``, ``compile``, ``getattr(x, 'broker')``,
    a ``tbot.broker...`` attribute chain, or the string ``tbot.broker`` / ``tbot/broker`` anywhere but a
    docstring (``sys.modules['tbot.broker']``). (2) Exactly ONE class owns the attribute ``_pool``, which
    means it holds ``self._pool = ThreadPoolExecutor(...)``; ``self._pool = None`` (a shutdown) and a
    bare annotation are allowed in that class and only there, a local variable named ``_pool`` is
    nothing, and a second class with a ``_pool`` of any value, a ``_pool`` set on anything but ``self``
    or to anything else, in a tuple, a loop or by ``setattr`` is a problem. (3) Every ``.submit(`` is on
    ``self._pool`` and sits inside the class that owns it."""
    import ast
    tree = ast.parse(text)
    problems = []
    docstrings = _docstring_ids(tree)

    def kind_of(value):
        if value is None or (isinstance(value, ast.Constant) and value.value is None):
            return "none"
        fn = value.func if isinstance(value, ast.Call) else None
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
        return "pool" if name == "ThreadPoolExecutor" else "other"

    def flatten(target):
        if isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                yield from flatten(element)
        elif isinstance(target, ast.Starred):
            yield from flatten(target.value)
        else:
            yield target

    class Walk(ast.NodeVisitor):
        def __init__(self):
            self.scope = []          # every enclosing class and function, innermost last
            self.classes = []        # the enclosing classes only
            self.pool_classes = set()
            self.none_classes = set()
            self.handled = set()     # ids of `_pool` store targets an assignment already judged
            self.submit_classes = []

        def _enter(self, node, is_class):
            self.scope.append(node)
            if is_class:
                self.classes.append(node)
            self.generic_visit(node)
            if is_class:
                self.classes.pop()
            self.scope.pop()

        def visit_ClassDef(self, node):
            self._enter(node, True)

        def visit_FunctionDef(self, node):
            self._enter(node, False)

        visit_AsyncFunctionDef = visit_Lambda = visit_FunctionDef

        def _assigned(self, targets, value):
            """Judge one assignment. ``value`` is ``None`` for a bare annotation. A tuple of targets
            is never a single ThreadPoolExecutor, so its kind is "other"."""
            single = len(targets) == 1 and not isinstance(targets[0], (ast.Tuple, ast.List, ast.Starred))
            kind = kind_of(value) if single else "other"
            for target in (t for top in targets for t in flatten(top)):
                if isinstance(target, ast.Attribute) and target.attr == "_pool":
                    self.handled.add(id(target))
                    if getattr(target.value, "id", "") != "self":
                        problems.append("_pool is set on something other than self")
                        continue
                elif not (isinstance(target, ast.Name) and target.id == "_pool"
                          and self.scope and isinstance(self.scope[-1], ast.ClassDef)):
                    continue            # not `_pool`, or a local variable of that name: nothing
                if not self.classes:
                    problems.append("_pool is set outside a class")
                elif kind == "pool":
                    self.pool_classes.add(id(self.classes[-1]))
                elif kind == "none":
                    self.none_classes.add(id(self.classes[-1]))
                else:
                    problems.append("a _pool attribute is not a ThreadPoolExecutor")

        def visit_Assign(self, node):
            self._assigned(node.targets, node.value)
            self.generic_visit(node)

        def visit_AnnAssign(self, node):
            self._assigned([node.target], node.value)
            self.generic_visit(node)

        def visit_Import(self, node):
            problems.extend(_import_problems(node, package))

        def visit_ImportFrom(self, node):
            problems.extend(_import_problems(node, package))

        def visit_Attribute(self, node):
            dotted = _dotted(node)
            if dotted is not None and _is_broker_module(dotted):
                problems.append(f"reads {dotted}")
            if (node.attr == "_pool" and isinstance(node.ctx, (ast.Store, ast.Del))
                    and id(node) not in self.handled):
                problems.append("_pool is assigned in a way this guard does not read (loop, with, +=)")
            self.generic_visit(node)

        def visit_Constant(self, node):
            if (isinstance(node.value, str) and id(node) not in docstrings
                    and ("tbot.broker" in node.value or "tbot/broker" in node.value)):
                problems.append(f"the string {node.value[:40]!r} names tbot.broker")

        def visit_Call(self, node):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in ("__import__", "import_module"):
                problems.append(f"a dynamic import ({name})")
            if isinstance(fn, ast.Name) and name in ("exec", "eval", "compile"):
                problems.append(f"dynamic code ({name})")
            if (name == "getattr" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
                    and node.args[1].value == "broker"):
                problems.append("getattr(..., 'broker')")
            if (name == "setattr" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
                    and node.args[1].value == "_pool"):
                problems.append("_pool is set with setattr")
            if isinstance(fn, ast.Attribute) and fn.attr == "submit":
                recv = fn.value
                if (isinstance(recv, ast.Attribute) and recv.attr == "_pool"
                        and getattr(recv.value, "id", "") == "self"):
                    self.submit_classes.append(id(self.classes[-1]) if self.classes else None)
                else:
                    problems.append(f"submit on {ast.dump(recv)[:60]}")
            self.generic_visit(node)

    walk = Walk()
    walk.visit(tree)
    if not walk.pool_classes:
        problems.append("self._pool is not built as a ThreadPoolExecutor")
    elif len(walk.pool_classes) > 1:
        problems.append("more than one class has an attribute named _pool")
    owner = next(iter(walk.pool_classes)) if len(walk.pool_classes) == 1 else None
    if walk.none_classes - {owner}:
        problems.append("a class other than the one that owns _pool has an attribute named _pool")
    if any(c != owner for c in walk.submit_classes):
        problems.append("self._pool.submit sits outside the one class that owns _pool")
    return problems


def test_a_thread_pool_submit_was_read_as_a_path_to_a_venue():
    """R4's chain reader starts request threads with ``self._pool.submit``; that is not an order."""
    text = (SRC / "data" / "webull_chain.py").read_text()
    assert ".submit(" in text
    assert _venue_submit_problems(text, "tbot.data") == []


_POOL_CLASS = (
    "import concurrent.futures as cf\n"
    "class R:\n"
    "    def __init__(self):\n"
    "        self._pool = cf.ThreadPoolExecutor(max_workers=2)\n"
    "    def go(self, fn):\n"
    "        return self._pool.submit(fn)\n"
)


def test_a_venue_submit_hidden_in_the_chain_reader_is_still_caught():
    """The exemption holds only for the thread pool: a venue call, a broker import, or a pool that
    is not a ThreadPoolExecutor each puts the file back among the callers."""
    base = _POOL_CLASS
    assert _venue_submit_problems(base) == []
    assert _venue_submit_problems(base + "    def buy(self, venue, o):\n        return venue.submit(o)\n")
    assert _venue_submit_problems("from tbot.broker import webull\n" + base)
    assert _venue_submit_problems(base.replace("cf.ThreadPoolExecutor", "make_venue"))


def test_a_relative_broker_import_slipped_past_the_pool_guard():
    """The guard read only absolute imports of ``tbot.broker``. ``from ..broker import x`` in a file
    under ``tbot/data/`` is the same module, and it passed. The relative import is now resolved
    against the file's own package (``tbot.data``) before it is judged."""
    base = _POOL_CLASS
    for line in ("from ..broker import webull\n",
                 "from ..broker.webull import WebullBroker\n",
                 "from .. import broker\n",
                 "from .. import broker as b\n",
                 "from ... import broker\n",        # beyond the top of the package: unreadable
                 "from ..broker.base import Fill as F\n"):
        assert _venue_submit_problems(line + base), f"slipped past: {line.strip()}"
    # And the harmless relative imports stay allowed, so the guard is not a blanket ban.
    assert _venue_submit_problems("from .chain import ChainSnapshot\n" + base) == []
    assert _venue_submit_problems("from ..compute.greeks import bs_delta\n" + base) == []
    assert _venue_submit_problems("from .. import compute\n" + base) == []


def test_a_from_tbot_import_broker_slipped_past_the_pool_guard():
    """``from tbot import broker`` has the module name ``tbot`` and the broker in the imported
    NAME, which the guard did not read. Attribute access through ``import tbot`` and a dynamic
    import are the same hole by another spelling."""
    base = _POOL_CLASS
    for line in ("from tbot import broker\n",
                 "from tbot import broker as b\n",
                 "from tbot import config, broker\n",
                 "import tbot.broker as b\n",
                 "import tbot.broker.webull\n",
                 "from tbot import *\n"):
        assert _venue_submit_problems(line + base), f"slipped past: {line.strip()}"
    assert _venue_submit_problems(
        "import tbot\n" + base + "    def buy(self, o):\n        return tbot.broker.webull.go(o)\n")
    assert _venue_submit_problems(
        "import importlib\n" + base
        + "    def buy(self):\n        return importlib.import_module('tbot.broker.webull')\n")
    assert _venue_submit_problems(base + "    def buy(self):\n        return __import__('tbot.broker')\n")
    assert _venue_submit_problems("from tbot import config\n" + base) == []
    assert _venue_submit_problems("from tbot.data.chain import ChainSnapshot\n" + base) == []


def test_a_second_class_with_a_pool_attribute_slipped_past_the_pool_guard():
    """The guard saw "some class builds ``self._pool`` as a ThreadPoolExecutor" and "every submit is on
    ``self._pool``". A SECOND class with its own ``_pool`` that is a venue satisfied both: its
    ``self._pool.submit(order)`` was read as the thread pool of the first. Exactly one class may
    own an attribute named ``_pool``, and every ``self._pool.submit`` must sit in that class."""
    base = _POOL_CLASS
    venue = ("class V:\n"
             "    def __init__(self, venue):\n"
             "        self._pool = venue\n"
             "    def buy(self, o):\n"
             "        return self._pool.submit(o)\n")
    assert _venue_submit_problems(base + venue)
    # a second REAL pool is still a second class with a `_pool`
    second_pool = ("class W:\n"
                   "    def __init__(self):\n"
                   "        self._pool = cf.ThreadPoolExecutor(max_workers=1)\n"
                   "    def go(self, fn):\n"
                   "        return self._pool.submit(fn)\n")
    assert _venue_submit_problems(base + second_pool)
    # a class-level attribute and an annotated one are attributes named `_pool` too
    assert _venue_submit_problems(base + "class X:\n    _pool = make_venue()\n")
    assert _venue_submit_problems(base + "class Y:\n    _pool: object = make_venue()\n")
    # a class that only SUBMITS on a `_pool` it does not own
    assert _venue_submit_problems(base + "class Z:\n    def go(self, o):\n        return self._pool.submit(o)\n")
    # a pool set from outside any class, and one set with setattr
    assert _venue_submit_problems(base + "def wire(obj, venue):\n    obj._pool = venue\n")
    assert _venue_submit_problems(base + "def wire(obj, venue):\n    setattr(obj, '_pool', venue)\n")
    # and one class that builds the pool is still fine
    assert _venue_submit_problems(base) == []
    assert _venue_submit_problems(base + "class Other:\n    def go(self):\n        return 1\n") == []


def test_an_aliased_tbot_import_slipped_past_the_pool_guard():
    """The guard judged the NAME of an import and the shape of an attribute chain, so every way of
    reaching ``tbot.broker`` that does not spell it out in an ``import`` statement passed (the
    adversarial review of 18 Nov 2026). Five spellings returned no problem: ``import tbot as t`` then
    ``t.broker.x``; ``from importlib import import_module as im`` then ``im('tbot.broker')``;
    ``getattr(tbot, 'broker')``; ``sys.modules['tbot.broker']``; ``exec('import tbot.broker')``. The
    rule is blunter on purpose: a file that may only start threads has no use for the ``tbot`` package
    object, for ``importlib``, for dynamic code, or for the string ``tbot.broker`` outside a docstring."""
    base = _POOL_CLASS
    method = "    def buy(self, o):\n        {}\n"
    five = {
        "an alias of the package": ("import tbot as t\n", "return t.broker.webull.go(o)"),
        "an aliased import_module": ("from importlib import import_module as im\n",
                                     "return im('tbot.broker')"),
        "getattr on the package": ("import tbot\n", "return getattr(tbot, 'broker')"),
        "sys.modules": ("import sys\n", "return sys.modules['tbot.broker']"),
        "exec": ("", "exec('import tbot.broker')"),
    }
    for what, (prefix, body) in five.items():
        assert _venue_submit_problems(prefix + base + method.format(body)), f"slipped past: {what}"
    # the pieces on their own
    for line in ("import tbot\n", "import tbot as t\n", "import importlib\n", "import importlib as il\n",
                 "from importlib import import_module\n", "from importlib import import_module as im\n",
                 "from importlib.util import find_spec\n"):
        assert _venue_submit_problems(line + base), f"slipped past: {line.strip()}"
    for body in ("return getattr(x, 'broker')", "return eval('1')", "return compile('1', 'f', 'eval')",
                 "return exec('1')", "return 'tbot.broker.webull'", "return 'tbot.broker'",
                 "return open('tbot/broker/base.py')"):
        assert _venue_submit_problems(base + method.format(body)), f"slipped past: {body}"
    # What stays allowed: a docstring that names the module, other tbot modules, getattr on other names.
    assert _venue_submit_problems('"""No ``tbot.broker`` import, ever."""\n' + base) == []
    assert _venue_submit_problems(
        base.replace("class R:\n", 'class R:\n    """Never imports tbot.broker."""\n')) == []
    assert _venue_submit_problems("from tbot.data.chain import ChainSnapshot\n" + base) == []
    assert _venue_submit_problems("import tbot.data.chain as chain\n" + base) == []
    assert _venue_submit_problems(base + method.format("return getattr(o, 'kind', None)")) == []
    assert _venue_submit_problems(base + method.format("return 'tbot.data'")) == []


def test_a_pool_shutdown_or_a_local_named_pool_failed_the_guard():
    """The other direction: the guard must not fail legitimate code. A shutdown method that sets
    ``self._pool = None`` in the class that owns the pool, and a plain local variable named ``_pool``
    in a method, are neither a second pool nor a venue. Only ``self._pool = ThreadPoolExecutor(...)``
    in a class makes that class the owner. (A second class with its own ``_pool``, even ``None``,
    stays a problem: see the test above.)"""
    base = _POOL_CLASS
    shutdown = ("    def close(self):\n"
                "        self._pool.shutdown(wait=True)\n"
                "        self._pool = None\n")
    assert _venue_submit_problems(base + shutdown) == []
    assert _venue_submit_problems(base + "    def make(self):\n        _pool = []\n        return _pool\n") == []
    assert _venue_submit_problems(base + "class Other:\n    def f(self):\n        _pool = 1\n        return _pool\n") == []
    assert _venue_submit_problems(base + "def helper():\n    _pool = []\n    return _pool\n") == []
    # a typed attribute that starts as None and is set to the pool only in the owner
    typed = ("import concurrent.futures as cf\n"
             "class R:\n"
             "    _pool: cf.ThreadPoolExecutor | None = None\n"
             "    def __init__(self):\n"
             "        self._pool = cf.ThreadPoolExecutor(max_workers=2)\n"
             "    def go(self, fn):\n"
             "        return self._pool.submit(fn)\n")
    assert _venue_submit_problems(typed) == []
    # and the same shapes in a DIFFERENT class are still a problem
    assert _venue_submit_problems(base + "class Other:\n    def __init__(self):\n        self._pool = None\n")
    assert _venue_submit_problems(base + "class Other:\n    _pool: object = None\n")
    # setting the owner's pool to something else, or to a venue by tuple, is not a shutdown
    assert _venue_submit_problems(base + "    def swap(self, venue):\n        self._pool = venue\n")
    assert _venue_submit_problems(base + "    def swap(self, venue):\n        self._pool, x = venue, 1\n")
    assert _venue_submit_problems(base + "    def swap(self, venue):\n        for self._pool in [venue]:\n            pass\n")
    # a pool with no owner at all is still not a pool
    assert _venue_submit_problems("class R:\n    def go(self, fn):\n        return self._pool.submit(fn)\n")


def test_an_entry_was_submitted_before_the_risk_rules_ran():
    """In ``Engine.tick`` the entry loop calls ``evaluate`` (R17 among its rules) before the
    entry's ``broker.submit`` and skips the candidate when it is not allowed."""
    src = (SRC / "engine.py").read_text()
    tick = src[src.index("    def tick("):src.index("    def _clear_to_send(")]
    evaluate_at = tick.index("decision = evaluate(intent, ctx)")
    refused_at = tick.index("if not decision.allowed:", evaluate_at)
    submit_at = tick.index("self.broker.submit(intent, key)", evaluate_at)
    assert evaluate_at < refused_at < submit_at
    assert "continue" in tick[refused_at:refused_at + 80]
    # and the exit stage is not behind the entry gate: exits run before it, on may_close
    assert tick.index("self._run_exits(now, marks, snapshot, started)") < evaluate_at


def test_the_flatten_lead_and_the_hold_limit_are_not_read_from_the_mode():
    """The mode changes what R17 admits and nothing about when a lot is closed: neither the
    exit module nor the engine's exit stage reads ``earnings_blackout_mode``."""
    for rel in ("risk/exits.py", "engine.py"):
        assert "earnings_blackout_mode" not in (SRC / rel).read_text(), rel
