"""The exit path against a book that is stale, narrow, or gone.

Four separate defects, all of them reached through one held position that the
current cycle cannot price the way the decision was taken.

* An expired contract was reported as a *pricing* fault, so the branch written
  for it -- ``EXPIRY`` "already expired" -- was unreachable, and the position
  was carried in ``equity()`` at what was paid for it for ever.
* The exit *limit* was the 900-second-old bid while the exit *trigger* and the
  simulated *fill* were both freshness-corrected, so a stop fired on a falling
  tape could not fill by construction.
* The quote fallback is bounded at four snapshots and the live ledger has runs
  of 7 and 13 consecutive narrow ones, so a held contract had no quote anywhere
  in the process and no sell order could be built at all.
* None of that was counted. An exit that is cancelled unfilled every cycle
  produced the same line as one that closed the position.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.risk.exits import ExitReason, ExitRules, exit_limit, sellable_mark, should_exit
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

# Mid-session on a normal trading Monday, well clear of both bells.
NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)

# The contract this desk actually bought on 2026-09-11, at $2.28, with a book
# delta of 0.30071118 -- inside the correction band.
HELD = "TSLA260914C00370000"


def _registry(at: dt.datetime = NOW) -> SourceRegistry:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    return r


def _ladder(at: dt.datetime = NOW) -> CapabilityLadder:
    lad = CapabilityLadder(_registry(at))
    lad.evaluate(at, market_open=True)
    return lad


def _book(occ: str = HELD, *, price: float = 2.28, at: dt.datetime | None = None,
          cash: float = 500.0) -> Portfolio:
    pf = Portfolio(starting_cash=cash)
    pf.apply_fill(
        Fill(occ_symbol=occ, quantity=1, price=price, fees=0.04,
             filled_at=at or (NOW - dt.timedelta(hours=1)), spread_at_fill=0.10),
        fill_key=f"entry:{occ}")
    return pf


def _engine(portfolio: Portfolio, snapshot: ChainSnapshot | None, **kw) -> Engine:
    defaults = dict(
        ladder=_ladder(), portfolio=portfolio,
        broker=SimulatedBroker(clock=NOW), config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: snapshot,
        propose=lambda *_: [], dry_run=False, exit_rules=ExitRules(),
    )
    defaults.update(kw)
    return Engine(**defaults)


class _AcceptsButNeverFills:
    """A venue that takes the order and leaves it resting, every time.

    Exactly what a real one does with a sell limit above the best bid, and what
    ``SimulatedBroker`` does once the correction prices the contract below the
    limit. The engine cancels the remainder and re-places an identical order on
    the next cycle, for ever.
    """

    # The venue that holds the book this double is used against. It used to
    # name itself "resting", which describes its *behaviour* and made it, to
    # the engine's venue interlock, a second venue -- so every exit in this
    # file was refused as cross-venue. That refusal is correct and the fixture
    # was wrong: a stand-in for "the venue that takes the order and leaves it
    # resting" is a stand-in for the venue holding the position, not another
    # one. `_book` opens at the `Fill.venue` default, which is this.
    venue = "simulator"
    last_health = None

    def __init__(self):
        self.placed = 0

    def submit(self, intent, idempotency_key):
        from tbot.broker.base import PlacedOrder

        self.placed += 1
        return PlacedOrder(
            order_id=f"rest-{self.placed}", idempotency_key=idempotency_key,
            status=OrderStatus.ACCEPTED, intent=intent,
            submitted_at=intent.submitted_at, venue=self.venue)

    def cancel(self, order_id):
        from tbot.broker.base import PlacedOrder

        return PlacedOrder(
            order_id=order_id, idempotency_key=order_id,
            status=OrderStatus.CANCELLED,
            intent=OrderIntent(legs=[], quantity=0, limit_price=0.0,
                               submitted_at=NOW),
            submitted_at=NOW, venue=self.venue)

    def set_cycle_budget(self, seconds):
        return None

    def reconcile(self):
        return []


def _snap(quotes, at: dt.datetime | None = None) -> ChainSnapshot:
    at = at or NOW
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at,
                         spot=353.0, quotes=list(quotes))


# ----------------------------------------------- 1. the contract that expired
def test_an_expired_contract_is_written_off_and_does_not_freeze_the_desk():
    """Guard 1 won every race, so the expiry branch was dead code.

    ``should_exit`` returned UNPRICEABLE for anything with no mark, and an
    expired contract is by definition unmarkable -- it has dropped out of the
    chain, both mark producers skip a quote with no mid, and no snapshot on any
    later cycle will ever carry it again. So "already expired" could not be
    reached, the reason recorded was a transient data fault rather than a
    permanent fact about the contract, and the position stayed in
    ``Portfolio.unpriceable`` for the life of the process: the ladder returned
    L1_FROZEN, ``may_open`` was False, and no entry was proposed again.

    Worse than the freeze: ``Portfolio.equity`` prices a position with no mark
    at ``avg_cost``, so a $500 float holding a $228 husk reported $499.96 of
    equity against $271.96 of real money. The kill switch, the drawdown halt
    and ``affordable_cap`` all kept sizing off money that was gone.
    """
    # The rule itself: a contract past its expiry is an expiry, not a mystery.
    gone = should_exit(now=NOW, entry_price=2.28, mark=None,
                       opened_at=NOW - dt.timedelta(days=3),
                       expiry=dt.date(2026, 9, 11), theta=None)
    assert gone.reason is ExitReason.EXPIRY, (
        "an expired contract is unmarkable by construction, so an unpriceable "
        "guard ahead of the expiry guard makes 'already expired' dead code")
    assert gone.urgency == "immediate"

    # A live contract with no mark is still UNPRICEABLE: the reorder must not
    # take an exit away from the case it was written for.
    blind = should_exit(now=NOW, entry_price=2.28, mark=None, opened_at=NOW,
                        expiry=dt.date(2026, 9, 18), theta=None)
    assert blind.reason is ExitReason.UNPRICEABLE

    # And the book: an expired husk is carried at nothing, not at cost.
    pf = _book()
    eng = _engine(pf, None)
    at_cost = pf.equity({})
    assert at_cost == pytest.approx(499.96, abs=0.01), (
        "the unmarked position is priced at avg_cost, which is the bug")

    marks, lines = eng._mark_the_expired({}, NOW + dt.timedelta(days=1))
    assert marks.get(HELD) == 0.0, (
        "an expired contract is worth nothing to a holder who did not "
        "exercise, and zero is the conservative reading of an absent price")
    assert pf.unpriceable(marks) == [], (
        "a contract nobody will ever quote again must not pin the ladder at "
        "L1_FROZEN for the life of the process")
    assert pf.equity(marks) == pytest.approx(271.96, abs=0.01), (
        "equity must show the money that is actually there")
    assert lines and HELD in lines[0] and "expired" in lines[0].lower()

    # Before the expiry it is left alone -- the contract is tradeable until
    # 16:00 on its own expiry day, and writing it off early would book a loss
    # that had not happened.
    same_day, _ = eng._mark_the_expired({}, NOW)
    assert HELD not in same_day
    assert pf.unpriceable(same_day) == [HELD]

    # The moment, not the date: from the bell on its own expiry day, not from
    # midnight. A date comparison carried the husk at cost for eight hours,
    # which is the overnight the whole module exists to avoid.
    after_the_bell = dt.datetime(2026, 9, 14, 16, 1, tzinfo=ET)
    closed, _ = eng._mark_the_expired({}, after_the_bell)
    assert closed.get(HELD) == 0.0

    # And a stale mark does not defer the write-off. A price for a contract
    # that no longer exists is not evidence about it, and zero is the
    # conservative direction.
    stale, _ = eng._mark_the_expired({HELD: 2.20}, after_the_bell)
    assert stale[HELD] == 0.0

    # Through `tick`, because a component that is built, tested and never
    # called is not a feature, and this one sits between `_safe_marks` and the
    # ladder in the live cycle.
    tomorrow = dt.datetime(2026, 9, 15, 11, 0, tzinfo=ET)
    live = _engine(_book(), None, ladder=_ladder(tomorrow), dry_run=True)
    result = live.tick(tomorrow)
    assert any("EXPIRED" in e and HELD in e for e in result.errors), result.errors
    assert not any(e.startswith("unpriceable") for e in result.errors), result.errors


def test_the_ladder_no_longer_freezes_for_ever_on_an_expired_position():
    """The freeze is correct for a missing feed and wrong for a dead contract.

    ``CapabilityLadder`` is told one thing -- "an open position cannot be
    priced" -- and it is reached by two facts with opposite remedies. A feed
    that did not answer is a transient and freezing is right. A contract that
    expired last Friday will never be quoted again by anybody, so the freeze is
    permanent and the desk never trades again on a condition no cycle can clear.
    """
    tomorrow = NOW + dt.timedelta(days=1)
    pf = _book()
    eng = _engine(pf, None, ladder=_ladder(tomorrow))

    # Three cycles, because an upgrade off L0 needs two confirmations: this is
    # the state the live loop settles into and stays in.
    frozen = None
    for _ in range(3):
        frozen = eng.ladder.evaluate(
            tomorrow, market_open=True,
            has_unpriceable_position=bool(pf.unpriceable({})))
    assert frozen is Level.L1_FROZEN and not frozen.may_open

    marks, _ = eng._mark_the_expired({}, tomorrow)
    assert not pf.unpriceable(marks)
    assert marks[HELD] == 0.0


# ------------------------------------------- 2. the stop that could not fill
def test_a_corrected_stop_is_offered_at_a_limit_that_can_fill():
    """Three numbers, two clocks, and the exit fell into the gap.

    The *trigger* is the freshness-corrected mark and the simulated *fill* is
    ``min(recorded, corrected)`` on a sell -- but the *limit* was
    ``round_to_tick(quote.bid)``, the bid printed in a book measured at 900
    seconds old. With ``crossing=1.0`` the recorded sell price is exactly the
    bid, so the order filled only when ``corrected_mid >= recorded_mid`` --
    only when the underlying had **not** fallen since the book was captured.
    A stop fires precisely when it has. The two conditions are exact
    complements, so a stop could not fill, by construction, on the cycles it
    exists for.

    Reproduced on 2026-09-11's own position: TSLA260914C00370000 entered at
    $2.28, book mid 2.20 / bid 2.15 / ask 2.25, TSLA $4.50 lower than the book
    was captured at, shifted mark $1.059. The order came back ACCEPTED with
    zero fills, was cancelled, and the identical order was placed and cancelled
    again on every following cycle.
    """
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18),
              bid=2.15, ask=2.25, delta=0.30071118, theta=-0.6)
    corrected = 1.059
    sellable = sellable_mark(corrected, q)
    assert sellable == pytest.approx(1.009)

    decision = should_exit(now=NOW, entry_price=2.28, mark=corrected,
                           opened_at=NOW - dt.timedelta(minutes=30),
                           expiry=q.expiry, theta=q.theta, sellable=sellable)
    assert decision.reason is ExitReason.STOP

    limit = exit_limit(q, decision.urgency, sellable=sellable)
    assert limit <= sellable + 1e-9, (
        "a sell limit above the corrected bid cannot be reached by a fill "
        "priced at the corrected bid")
    assert limit == pytest.approx(1.00)

    intent = OrderIntent(
        legs=[Leg(quote=q, side=Side.SELL)], quantity=1, limit_price=limit,
        submitted_at=NOW, profit_target=100.0, quote_age_s=900.0,
        underlying_age_s=900.0)
    order = SimulatedBroker(clock=NOW,
                            corrected_marks=lambda: {HELD: corrected}).submit(
        intent, "exit-key")
    assert order.status is OrderStatus.FILLED, (
        "the stop that fired on the corrected mark has to be reachable at the "
        "corrected bid")
    assert order.fills[0].price == pytest.approx(1.009)


def test_a_corrected_exit_limit_is_never_offered_above_the_printed_bid():
    """The correction may only ever lower a sell limit, never raise one.

    The inverse wiring is the same defect pointed the other way: when the
    underlying has *risen* since the book was captured, the corrected bid is
    above the printed one, and the simulator still prices the fill at the
    **worse** of the two views -- the printed bid. A limit at the corrected bid
    would then rest above a market that can reach only the recorded one, which
    is the non-fill this change exists to remove, reintroduced on the other
    side.
    """
    q = quote(occ_symbol=HELD, bid=2.15, ask=2.25)
    up = sellable_mark(3.20, q)                      # TSLA a dollar higher
    assert up > q.bid
    assert exit_limit(q, sellable=up) == pytest.approx(2.15)

    # And with nothing corrected the limit is exactly what it always was.
    assert exit_limit(q) == pytest.approx(2.15)
    assert exit_limit(q, sellable=None) == pytest.approx(2.15)
    assert exit_limit(q, sellable=float("nan")) == pytest.approx(2.15)
    assert exit_limit(q, sellable=0.0) == pytest.approx(2.15)


def test_the_engine_prices_the_exit_on_the_same_clock_it_triggered_on():
    """End to end, because the trigger and the limit are computed 20 lines apart.

    ``_run_exits`` already builds the sellable price for ``should_exit``. It
    then threw it away and handed ``exit_limit`` the raw quote, so the one
    number that says where the market really is reached the decision and not
    the order.
    """
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18),
              bid=2.15, ask=2.25, delta=0.30071118, theta=-0.6)
    corrected = 1.059
    pf = _book()
    eng = _engine(pf, _snap([q]),
                  broker=SimulatedBroker(clock=NOW,
                                         corrected_marks=lambda: {HELD: corrected}))
    lines = eng._run_exits(NOW, marks={HELD: corrected}, snapshot=_snap([q]))
    assert lines, "the stop did not fire at all"
    assert "stop" in lines[0], lines
    assert "[closed]" in lines[0], (
        f"the stop fired and the order could not fill: {lines}")
    assert not pf.open_positions, "the position is still on the book"


# ------------------------------------------ 3. the run of narrow snapshots
def test_a_run_of_narrow_snapshots_does_not_make_an_open_position_unsellable():
    """Four snapshots of fallback against measured runs of 7 and 13.

    ``_publish`` keeps the last four winning snapshots and that list is the
    sole fallback for the sell quote. Counted over every ``chain_summary`` row
    in both live ledgers, runs of consecutive *winning* snapshots carrying
    fewer than 500 usable contracts: 13 cycles from 2026-09-08T13:30:00Z (the
    opening bell), 7 from 12:24:51Z, 7 from 12:03:47Z, and runs of exactly 4 on
    09-09, 09-11 and 09-14. From the fourth cycle of any such run every entry
    in the fallback is a narrow book, and a held contract none of them carries
    has no quote anywhere in the process: ``_run_exits`` logged "no quote to
    sell against" and closed nothing, on every cycle, including a triggered
    stop and including the session-end flatten.

    The engine keeps the last quote it saw for each contract the book holds --
    O(open positions), not O(chain) -- so the sell order can still be built.
    """
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18),
              bid=2.15, ask=2.25, delta=0.30071118, theta=-0.6)
    narrow = quote(occ_symbol="TSLA260918C00999000", strike=999.0,
                   bid=0.01, ask=0.02)
    pf = _book()
    eng = _engine(pf, None)

    # Cycle 1: the wide book quotes it.
    assert HELD in eng._held_quote_map(_snap([q], NOW))

    # Cycles 2..n: the narrow book wins and carries 96 contracts, none of them
    # this one, and the four-snapshot fallback has been flushed.
    later = NOW + dt.timedelta(minutes=5)
    found = eng._held_quote_map(_snap([narrow], later))
    assert HELD in found, (
        "a held contract the winning source does not quote must still have a "
        "quote to sell against")
    assert found[HELD].bid == pytest.approx(2.15)

    # Bounded: a memory with no age limit is a price that is minutes old with
    # nobody noticing, which is what the four-snapshot bound was reaching for.
    stale = NOW + dt.timedelta(minutes=45)
    assert HELD not in eng._held_quote_map(_snap([narrow], stale))


def test_the_unpriceable_line_says_how_long_rather_than_only_which():
    """One cycle and thirteen got the same sentence.

    ``unpriceable: TSLA260914C00370000`` was served on the first cycle of a
    source switch and on the thirteenth of the run measured from the
    2026-09-08 opening bell, when 13 consecutive winning snapshots carried 96
    usable contracts against Cboe's 4,510 -- no entry proposed, a triggered
    stop that could not be sent, and ``equity()`` carrying the position at
    cost, for thirteen minutes. The level cannot tell those apart and neither
    could the line.
    """
    pf = _book()
    eng = _engine(pf, None)

    first = eng._unpriceable_notice([HELD])
    assert HELD in first and "1 consecutive" in first
    for _ in range(12):
        last = eng._unpriceable_notice([HELD])
    assert "13 consecutive" in last, last

    # A contract that is priced again starts from zero the next time it is not.
    eng._unpriceable_notice([])
    assert "1 consecutive" in eng._unpriceable_notice([HELD])


def test_a_remembered_quote_buys_an_execution_and_not_a_gentler_decay():
    """The memory restores a sell order; it must not relax the decay guard.

    ``theta`` used to come straight off whatever quote the exit stage found,
    and with no quote at all it was ``None`` -- which charges
    ``assumed_daily_decay``, the measured worst case of 118.8% a day, reaching
    the 20% budget after 1.09 trading hours against a 2.0h clock. That field's
    own reasoning names this exact case: "a contract that has dropped out of
    the chain is the one most in need of managing."

    Handing the remembered quote's theta to the rules would therefore have
    lengthened the leash on precisely those positions, as a side effect of
    making them sellable. The memory supplies a spread and a bid ceiling and
    nothing else.
    """
    slow = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18),
                 bid=2.15, ask=2.25, delta=0.30071118, theta=-0.01)
    bell = dt.datetime(2026, 9, 14, 9, 30, tzinfo=ET)
    pf = _book(at=bell)
    eng = _engine(pf, None, dry_run=True)

    # Held 1.5 trading hours, and last quoted five minutes ago -- so the memory
    # is well inside its age bound and the hold is past the 1.09h the worst
    # case reaches the budget at, but short of the 2.0h clock.
    at = bell + dt.timedelta(hours=1, minutes=30)
    eng._held_quote_map(_snap([slow], at - dt.timedelta(minutes=5)))
    lines = eng._run_exits(at, marks={HELD: 2.20}, snapshot=_snap([], at))
    assert lines and "theta" in lines[0], (
        f"the worst-case decay charge must still apply: {lines}")
    assert "assumed at the measured worst case" in lines[0], lines

    # The quote itself is still used, and it is what makes the exit sendable:
    # the position was closed rather than logged "no quote to sell against".
    assert "[dry run]" in lines[0], lines


def test_a_remembered_quote_never_strands_a_position_by_itself():
    """Writing a position down to $0.00 lifts the L1 freeze, so it needs a
    book fetched this cycle.

    ``_mark_the_unsellable`` marks a bid-less contract at nothing after five
    consecutive cycles, which is the loosening direction -- it is what lets the
    desk open again. Counting a *remembered* quote towards that would decide a
    contract is unsellable from one reading repeated five times, which is the
    "a rule that asks the same frozen book the same question four times learns
    nothing from the repetition" failure this repository has already recorded.
    """
    dead = quote(occ_symbol=HELD, bid=0.0, ask=0.05)
    pf = _book()
    eng = _engine(pf, None)

    # Seen once, with no bid.
    eng._held_quote_map(_snap([dead], NOW))

    # Now the source stops carrying it entirely. Five cycles of memory must not
    # add up to a stranding.
    at = NOW
    for _ in range(6):
        at += dt.timedelta(minutes=1)
        marks, lines = eng._mark_the_unsellable({}, _snap([], at), market_open=True)
    assert marks.get(HELD) is None, (
        "a contract with no quote at all this cycle is a data failure, and a "
        "data failure must keep the desk frozen rather than write the "
        "position off")
    assert not lines


# --------------------------------- 3a. the collapsed bid resurrected from 2011
def test_a_collapsed_bid_is_not_back_filled_from_an_older_book(
        tmp_path, monkeypatch):
    """The back-fill answered a question the chosen source had already answered.

    ``get_marks`` documents its own rule -- "any contract it does not quote
    falls back to the most recent snapshot that did" -- and the code asked a
    different one: *any held contract with no Mark* fell back, and a contract
    the chosen snapshot **does** carry has no Mark whenever its quote is
    one-sided, because ``OptionQuote.mid`` is None for a zero or crossed bid
    and ``shift_marks`` skips a quote with no mid.

    So the one state the whole stranding path exists for -- a live market where
    somebody is offering and nobody is bidding, 215 of 4,720 contracts on the
    captured chain -- was papered over with a mid from a book minutes old.
    ``Engine._mark_the_unsellable`` only ever looks at positions whose mark is
    ``None``, so the resurrected mark kept the position out of it entirely: the
    $0.00 write-down never happened, ``equity()`` carried the husk at a price
    nobody was bidding, and the kill switch and the drawdown halt saw no loss.

    Two different facts. "The chosen source does not carry this contract" is a
    gap and the older book is the nearest honest answer. "The chosen source
    carries it and says nobody is bidding" is the answer, and overriding it
    with an older one is reading the book we chose *against* the book we
    rejected.
    """
    from tests.test_freshmark import _loop_marks
    from tests.test_freshmark import _snap as loop_snap

    dead = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18), strike=370.0,
                 bid=0.0, ask=0.05, delta=0.30071118)
    alive = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18), strike=370.0,
                  bid=2.15, ask=2.25, delta=0.30071118)
    other = quote(occ_symbol="TSLA260918C00390000", strike=390.0,
                  bid=1.10, ask=1.14, delta=0.22)

    marks, _detail, said = _loop_marks(
        tmp_path, monkeypatch, snap=loop_snap([dead]), held=[HELD],
        recent=[loop_snap([alive])])
    assert HELD not in marks, (
        "the chosen source is quoting this contract and saying nobody bids; a "
        f"mid from an older book is not an answer to that, got {marks}")
    assert any(HELD in line for line in said)

    # The gap it *was* written for still falls back: the chosen snapshot does
    # not carry the contract at all.
    marks, _detail, _said = _loop_marks(
        tmp_path, monkeypatch, snap=loop_snap([other]), held=[HELD],
        recent=[loop_snap([alive])])
    assert marks.get(HELD) == pytest.approx(2.20), (
        "a held contract the winning source does not quote must still be "
        "priced from the most recent book that did")


# ------------------------------------------------ 4. the exit that never fills
def test_an_exit_cancelled_unfilled_every_cycle_is_counted_rather_than_logged():
    """The non-fill was silent, so nothing anywhere escalated.

    ``_log_exit`` appends its line to ``closed`` whether or not the order
    filled, and ``CycleResult.summary`` prints ``EXITS n`` off ``len(exits)``.
    So a position whose stop fired, whose order came back ACCEPTED with zero
    fills, and which was cancelled and re-placed identically on every following
    cycle, reported one exit a cycle for ever -- indistinguishable in the
    record from a position that was closed. ``result.exits`` has no other
    reader in the codebase.

    A clean exit is a failure: the loop has to supervise for silence, not only
    for exceptions.
    """
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18),
              bid=2.15, ask=2.25, delta=0.30071118, theta=-0.6)
    pf = _book()
    # The dangerous shape: the session-end flatten, inside the last twenty
    # minutes, against a venue that accepts the offer and never fills it.
    # `quote_size_that_absorbs_nothing` is not the cause here -- the limit is
    # simply unreachable, which is what a venue does with a resting order.
    eng = _engine(pf, _snap([q]), broker=_AcceptsButNeverFills())
    at = dt.datetime(2026, 9, 14, 15, 44, tzinfo=ET)
    seen: list[str] = []
    for _ in range(4):
        at += dt.timedelta(minutes=1)
        seen = eng._run_exits(at, marks={HELD: 2.20}, snapshot=_snap([q], at))
    assert pf.open_positions, "the position should still be open in this case"
    assert seen and "session_end" in seen[0], seen
    assert any("did not fill" in line for line in seen), seen

    findings = eng.exit_findings()
    assert findings, (
        "an exit cancelled unfilled on every cycle has to become a finding "
        "that names the contract, not the same log line for ever")
    assert HELD in findings[0]

    # And the alarm stops when the condition does. A run that ends -- the rules
    # no longer want out, or the order finally fills -- must not go on being
    # reported, which is how an alarm stops being read.
    midday = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
    assert eng._run_exits(midday, marks={HELD: 2.20},
                          snapshot=_snap([q], midday)) == []
    assert eng.exit_findings() == []
