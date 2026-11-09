"""Blind run W1, group W1-1: six survivors in ``Engine.tick`` and its helpers.

Every test is named after the mistake and fails against the code as it stood
at ``bdfe5db``. The finding each one closes is in
``docs/audit/BLIND-RUN-BCD-W1.json`` under the survivor index given beside it.
"""
import datetime as dt
from types import SimpleNamespace

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.data.news import NewsItem
from tbot.engine import PROTECTIVE_ORDERS_KEY, Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

# Friday 2026-09-04: the bell, and the last closed cycle before it.
PRE_OPEN = dt.datetime(2026, 9, 4, 9, 29, tzinfo=ET)
BELL = dt.datetime(2026, 9, 4, 9, 31, tzinfo=ET)
MIDDAY = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)
OCC = "TSLA260918C00380000"


# --------------------------------------------------------------- scaffolding
def registry_at(now: dt.datetime) -> SourceRegistry:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC),
                                     content_ts=now.astimezone(dt.UTC))
    return reg


def ladder_confirmed_up(now: dt.datetime) -> CapabilityLadder:
    lad = CapabilityLadder(registry_at(now))
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    assert lad.level is Level.L4_FULL
    return lad


def ladder_from_the_close(now: dt.datetime) -> CapabilityLadder:
    """A ladder as the overnight loop leaves it: L0, set by the shut market."""
    lad = CapabilityLadder(registry_at(now))
    lad.evaluate(PRE_OPEN, market_open=False)
    assert lad.level is Level.L0_HALTED
    return lad


def snapshot_of(*quotes, at: dt.datetime) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at,
                         spot=372.80, quotes=list(quotes))


def buy_intent(q, at: dt.datetime) -> OrderIntent:
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
        submitted_at=at, profit_target=q.round_trip_friction() * 10,
        quote_age_s=60.0, underlying_age_s=5.0)


def engine(ladder, snap, *, pf=None, broker=None, propose=None, dry_run=False,
           now=MIDDAY, **kw) -> Engine:
    defaults = dict(
        ladder=ladder,
        portfolio=pf or Portfolio(starting_cash=2000.0),
        broker=broker or SimulatedBroker(clock=now),
        config=load_config(env={}) | LEGACY_FRIDAY,
        fetch_news=lambda _now: [],
        fetch_chain=lambda _now: snap,
        propose=propose or (lambda *_: []),
        exit_rules=ExitRules(),
        dry_run=dry_run,
    )
    defaults.update(kw)
    return Engine(**defaults)


def held(pf: Portfolio, occ: str, price: float, at: dt.datetime) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=price, fees=0.0,
                       filled_at=at, spread_at_fill=0.04),
                  fill_key=f"buy-{occ}-{at.isoformat()}")


def answering(at: dt.datetime):
    return SimpleNamespace(connected=True, detail="", checked_at=at)


def not_answering(at: dt.datetime):
    return SimpleNamespace(connected=False, detail="socket closed",
                           checked_at=at)


# ================================= survivor 0 (E1-3): hysteresis is not a halt
def test_the_first_cycle_of_every_session_skipped_reconcile_and_exits_for_ladder_hysteresis():
    """The ladder carries L0 from the shut market into the bell.

    An upgrade needs two consecutive identical targets, so the first open
    cycle still reads L0 -- and ``tick`` returned on ``level.is_halted``,
    before reconcile, exits and the standing sells, with nothing in the cycle
    record. ``is_halted`` is documented as "a shut market, or a venue that
    cannot be reached", and this state is neither.
    """
    stopped = quote(bid=0.59, ask=0.63, theta=-0.01)
    snap = snapshot_of(stopped, at=BELL)
    pf = Portfolio(starting_cash=2000.0)
    held(pf, OCC, 1.20, dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET))
    eng = engine(ladder_from_the_close(BELL), snap, pf=pf,
                 broker=SimulatedBroker(clock=BELL),
                 marks=lambda: {OCC: 0.61})
    # The overnight loop's last shut-market cycle, as the live process runs it.
    assert not eng.tick(PRE_OPEN).market_open

    r = eng.tick(BELL)

    assert r.level is Level.L0_HALTED, "premise: the upgrade is still pending"
    assert eng.reconciled, (
        "the venue was never reconciled on the first open cycle: "
        f"{r.errors}")
    assert r.exits, (
        "a position through its stop was not even evaluated on the first "
        f"cycle of the session: {r.errors}")
    assert not pf.open_positions, f"the stop did not close it: {r.exits}"
    assert not r.orders or all((o.intent.meta or {}).get("exit")
                               for o in r.orders), "nothing may be opened"
    assert any("forbids opening" in e and "confirm" in e for e in r.errors), (
        f"the cycle did not say why it managed but did not open: {r.errors}")


def test_a_flapping_mark_no_longer_holds_the_ladder_at_L0_but_exits_still_ran_throughout():
    """The pending count used to reset whenever the target changed.

    A held contract whose mark is present on one cycle and absent the next
    alternates the target between L4 and L1. Both are upgrades from L0. This
    test's original premise, before REST3-12
    (survivors[51]/ops-time-config#0), was that an exact-match confirmation
    rule kept the level pinned at L0_HALTED for the whole flap -- reproducing
    that same bug this file's ``CapabilityLadder`` now fixes: the streak
    survives any target that is still an upgrade over the level held, and
    confirms to the most conservative rung actually observed. Under the fix
    the level rises to L1_FROZEN (the more conservative of L1/L4) after
    ``upgrade_confirmations`` (2) cycles and stays there for the rest of the
    flap, rather than sitting at L0 forever.

    The substantive claim this test guards is unchanged by that fix: stops,
    theta exits and the session-end flatten must keep running throughout the
    flap, whatever the exact level, because the market is open and the venue
    answers. Dry run, so the position survives to be looked at on every cycle.
    """
    stopped = quote(bid=0.59, ask=0.63, theta=-0.01)
    snap = snapshot_of(stopped, at=BELL)
    pf = Portfolio(starting_cash=2000.0)
    held(pf, OCC, 1.20, dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET))
    cycle = {"n": 0}

    def flapping():
        cycle["n"] += 1
        return {OCC: 0.61} if cycle["n"] % 2 else {}

    eng = engine(ladder_from_the_close(BELL), snap, pf=pf, dry_run=True,
                 marks=flapping, now=BELL)
    assert not eng.tick(PRE_OPEN).market_open
    for n in range(8):
        r = eng.tick(BELL + dt.timedelta(minutes=n))
        # Cycle 0 is the flap's first reading, not yet confirmed: L0 still
        # holds. From cycle 1 on, upgrade_confirmations=2 has been reached
        # and the ladder is confirmed to L1_FROZEN, the more conservative of
        # the two targets the flap offers -- never back down to L0, and
        # never past L1 to L4 while the mark keeps flapping.
        expected = Level.L0_HALTED if n == 0 else Level.L1_FROZEN
        assert r.level is expected, (
            f"cycle {n}: expected {expected} under the confirmed-upgrade "
            f"fix, got {r.level}")
        assert r.exits, (
            f"cycle {n}: an open market and an answering venue, and the exit "
            f"stage never ran: {r.errors}")


def test_a_venue_that_answered_once_after_a_halt_still_waits_one_cycle():
    """The other direction, and the ladder's own design kept intact.

    ``CapabilityLadder.evaluate`` holds a recovered venue shut for one more
    cycle -- "a venue that answers once does not re-open it". Releasing the
    hysteresis hold must not become a way to send exits to a socket on its
    first answer; the release needs the venue to have answered on the cycle
    before as well.
    """
    stopped = quote(bid=0.59, ask=0.63, theta=-0.01)
    snap = snapshot_of(stopped, at=MIDDAY)
    pf = Portfolio(starting_cash=2000.0)
    held(pf, OCC, 1.20, dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET))
    broker = SimulatedBroker(clock=MIDDAY)
    eng = engine(ladder_confirmed_up(MIDDAY), snap, pf=pf, broker=broker,
                 dry_run=True, marks=lambda: {OCC: 0.61})

    broker.last_health = not_answering(MIDDAY)
    down = eng.tick(MIDDAY)
    assert down.venue_halt and not down.exits, "a dead venue gets no exit"
    assert any(e.startswith("VENUE HALTED") for e in down.errors)

    t1 = MIDDAY + dt.timedelta(minutes=1)
    broker.last_health = answering(t1)
    first_answer = eng.tick(t1)
    assert first_answer.level is Level.L0_HALTED
    assert not first_answer.exits, (
        "a venue on its first answer after a halt was sent an exit; the "
        "ladder's one-cycle confirmation was bypassed")

    t2 = MIDDAY + dt.timedelta(minutes=2)
    broker.last_health = answering(t2)
    assert eng.tick(t2).exits, "confirmed on the second answer, exits resume"


def test_a_shut_market_still_returns_before_reconcile():
    """Requirement zero: the release is for an open market only.

    Warmed, not fresh. A fresh engine's ``_venue_answered_last_cycle`` starts
    ``False``, so ``venue_confirmed`` is ``False`` on its very first tick no
    matter what the code does with it -- a mutation that drops ``market_open``
    from ``hysteresis_hold`` (so it reduces to ``level.is_halted and
    venue_confirmed``) and drops ``not market_open or`` from the halt return
    (so it reduces to ``if acting.is_halted``) still passed the original,
    one-tick version of this test, because ``venue_confirmed`` being ``False``
    made ``hysteresis_hold`` ``False`` either way (BLIND-RUN-BCD-W1 review,
    W1-1: mutation M3). The simulator publishes no ``last_health``, so it
    always answers (see ``_venue_answered_last_cycle``'s docstring); one tick
    on the shut pre-open session is enough to warm the confirmation without
    the market ever opening, so the second tick is the one that can actually
    tell the mutation from the fix.
    """
    snap = snapshot_of(quote(), at=PRE_OPEN)
    eng = engine(ladder_from_the_close(PRE_OPEN), snap, now=PRE_OPEN)

    warm = eng.tick(PRE_OPEN)
    assert not warm.market_open, "premise: still the shut pre-open session"
    assert eng._venue_answered_last_cycle, (
        "premise: the simulator answers even with the market shut, so the "
        "second tick below has venue_confirmed True -- the case the "
        "mutation needs to slip past")
    assert not eng.reconciled, "premise: the warm-up tick did not reconcile"

    r = eng.tick(PRE_OPEN)

    assert not r.market_open and not eng.reconciled and not r.exits, (
        f"a shut market ran reconcile or exits with a confirmed venue: "
        f"reconciled={eng.reconciled} exits={r.exits}")


# ======================= survivor 1 (E1-6): a buy that bought nothing is no buy
class Refuses(SimulatedBroker):
    """A venue that refuses every entry, with its reason."""

    def submit(self, intent, idempotency_key):
        self._seq += 1
        order = PlacedOrder(
            order_id=f"rej-{self._seq:06d}", idempotency_key=idempotency_key,
            status=OrderStatus.REJECTED, intent=intent,
            submitted_at=intent.submitted_at or self.now(),
            reject_reason="option buying power is insufficient",
            venue=self.venue)
        self._record(order)
        return order


def test_a_rejected_entry_was_reported_as_an_order_and_its_reason_was_lost():
    """``ORDERS 1 @venue`` for an order that bought nothing.

    ``result.orders.append`` was unconditional, so a REJECTED entry printed as
    a trade, ``traded`` was True, ``app._record_refusals`` wrote a ``buy``
    decision row for it, and the venue's ``reject_reason`` reached nothing. A
    venue refusing every entry looked like a desk that was trading.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=MIDDAY)
    eng = engine(ladder_confirmed_up(MIDDAY), snap,
                 broker=Refuses(clock=MIDDAY),
                 propose=lambda *_: [buy_intent(q, MIDDAY)])

    r = eng.tick(MIDDAY)

    assert r.decisions and r.decisions[0].allowed, "premise: the rules allowed it"
    assert not r.orders, f"a rejected entry was reported as an order: {r.orders}"
    assert not r.traded
    assert "ORDERS" not in r.summary(), r.summary()
    assert any("option buying power is insufficient" in e for e in r.errors), (
        f"the venue's own reason never reached the cycle record: {r.errors}")


def test_an_entry_cancelled_unfilled_was_reported_as_an_order():
    """The same false positive through the cancel-the-remainder path."""

    class NothingFills(SimulatedBroker):
        def submit(self, intent, idempotency_key):
            self._seq += 1
            order = PlacedOrder(
                order_id=f"rest-{self._seq:06d}",
                idempotency_key=idempotency_key, status=OrderStatus.ACCEPTED,
                intent=intent, submitted_at=intent.submitted_at or self.now(),
                venue=self.venue)
            self._record(order)
            return order

    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=MIDDAY)
    eng = engine(ladder_confirmed_up(MIDDAY), snap,
                 broker=NothingFills(clock=MIDDAY),
                 propose=lambda *_: [buy_intent(q, MIDDAY)])

    r = eng.tick(MIDDAY)

    assert not r.orders, f"an unfilled, cancelled entry was reported: {r.orders}"
    assert any("filled nothing" in e for e in r.errors), r.errors


def test_a_filled_entry_is_still_reported_as_an_order():
    """Requirement zero: the ordinary fill is untouched."""
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=MIDDAY)
    eng = engine(ladder_confirmed_up(MIDDAY), snap,
                 propose=lambda *_: [buy_intent(q, MIDDAY)])
    r = eng.tick(MIDDAY)
    assert len(r.orders) == 1 and r.orders[0].fills, r.errors
    assert "ORDERS 1" in r.summary()
    assert eng.portfolio.open_positions


# ======== survivor 2 (E1-7): the venue's dedupe handed back yesterday's news
def test_the_venues_dedupe_handed_back_the_old_filled_order_and_it_was_reported_as_new():
    """Buy, close at a profit, and propose the identical contract again.

    ``_attempt_settled`` keeps a filled decision's key for the session, so
    ``submit`` returns the order that already filled. Nothing is placed --
    that part is deliberate -- but the cycle reported it as ``ORDERS 1`` and
    handed the old order to the decision and learning path on every cycle
    while the book was flat.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=MIDDAY)
    pf = Portfolio(starting_cash=2000.0)
    eng = engine(ladder_confirmed_up(MIDDAY), snap, pf=pf,
                 propose=lambda *_: [buy_intent(q, MIDDAY)])

    first = eng.tick(MIDDAY)
    assert len(first.orders) == 1 and first.orders[0].fills, first.errors
    original = first.orders[0].order_id

    # Closed at a profit, so no cooling-off applies to the contract.
    later = MIDDAY + dt.timedelta(minutes=5)
    pf.apply_fill(Fill(occ_symbol=q.occ_symbol, quantity=-1, price=1.80,
                       fees=0.0, filled_at=later, spread_at_fill=0.04),
                  fill_key="closed-by-hand")
    assert not pf.open_positions

    again = eng.tick(later + dt.timedelta(minutes=1))
    assert again.decisions and again.decisions[-1].allowed, (
        f"premise: the rules allow the re-proposal: {again.errors}")
    assert not again.orders, (
        f"order {original}, filled an hour of cycles ago, was reported as this "
        f"cycle's order: {[o.order_id for o in again.orders]}")
    assert not pf.open_positions, "and nothing may be booked from it"
    assert any("already filled" in e for e in again.errors), again.errors


# ======================== survivor 4 (E1-11): a skipped poll is not a quiet day
def _item(n: int) -> NewsItem:
    at = MIDDAY - dt.timedelta(minutes=30 + n)
    return NewsItem(news_id=f"n{n}", source="reuters",
                    title=f"Tesla (TSLA) deliveries beat estimates, story {n}",
                    published_ts=at, url=f"https://example.invalid/{n}")


def test_a_news_poll_that_raised_replaced_the_news_world_with_an_empty_one():
    """``last_clusters`` was overwritten with ``[]`` whenever news was not read.

    The comment beside the skip said "the news layer replays what each feed
    last returned", but the poller that would replay was never called, so the
    dashboard and the Strategy Lab were handed an empty world on every
    degraded cycle -- and recorded it as a quiet one.
    """
    snap = snapshot_of(quote(), at=MIDDAY)
    calls = {"n": 0}

    def news(_now):
        calls["n"] += 1
        if calls["n"] > 1:
            raise TimeoutError("feed read timed out")
        return [_item(1), _item(2)]

    eng = engine(ladder_confirmed_up(MIDDAY), snap, fetch_news=news)
    eng.tick(MIDDAY)
    before = list(eng.last_clusters)
    assert before, "premise: the first poll produced clusters"

    r = eng.tick(MIDDAY + dt.timedelta(minutes=1))
    assert any(e.startswith("news:") for e in r.errors), r.errors
    assert eng.last_clusters == before, (
        "a failed poll erased the last news the process had read")


def test_a_skipped_news_poll_replaced_the_news_world_with_an_empty_one():
    """The ingest-budget skip: the chain took the budget, news was not asked."""
    snap = snapshot_of(quote(), at=MIDDAY)
    eng = engine(ladder_confirmed_up(MIDDAY), snap,
                 fetch_news=lambda _now: [_item(1), _item(2)])
    eng.tick(MIDDAY)
    before = list(eng.last_clusters)
    assert before

    eng.ingest_deadline_s = -1.0      # every chain fetch is now over budget
    r = eng.tick(MIDDAY + dt.timedelta(minutes=1))
    assert any("news was not polled" in e for e in r.errors), r.errors
    assert eng.last_clusters == before, (
        "a skipped poll erased the last news the process had read")
    assert r.clusters == 0, "this cycle's own count stays what it read: none"


def test_a_poll_that_succeeds_with_nothing_does_empty_the_news_world():
    """Requirement zero: a real empty answer is still believed."""
    snap = snapshot_of(quote(), at=MIDDAY)
    batches = iter([[_item(1), _item(2)], []])
    eng = engine(ladder_confirmed_up(MIDDAY), snap,
                 fetch_news=lambda _now: next(batches))
    eng.tick(MIDDAY)
    assert eng.last_clusters
    eng.tick(MIDDAY + dt.timedelta(minutes=1))
    assert eng.last_clusters == []


# ============= survivor 11: a switch turned off does not take the stop away
class Resting(SimulatedBroker):
    """A venue that reports what sells rest on a contract, and nothing else.

    It has ``resting_sell_on_contract`` and none of the four protective
    methods, which is exactly what ``_protective_venue`` sees at Webull with
    the switch off.
    """

    def __init__(self, answer, **kw):
        super().__init__(**kw)
        self.answer = answer
        self.asked: list[str] = []

    def resting_sell_on_contract(self, occ):
        self.asked.append(occ)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _stopped_position():
    stopped = quote(bid=0.59, ask=0.63, theta=-0.01)
    snap = snapshot_of(stopped, at=MIDDAY)
    pf = Portfolio(starting_cash=2000.0)
    held(pf, OCC, 1.20, dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET))
    return snap, pf


def test_switching_protection_off_let_an_exit_go_out_beside_the_stop_it_left_resting():
    """The switch off, the process restarted, a DAY stop still at the venue.

    ``_release_before_exit`` returned ``None`` the moment
    ``_protective_venue()`` was ``None``, so the SELL_TO_CLOSE was sent beside
    a resting sell on the same lot. Once one fills the other is a naked short,
    and with the switch off ``_maintain_protection`` returns early too, so
    nothing ever releases the orphan.
    """
    snap, pf = _stopped_position()
    broker = Resting(True, clock=MIDDAY)
    cfg = {**load_config(env={}), **LEGACY_FRIDAY, PROTECTIVE_ORDERS_KEY: False}
    eng = engine(ladder_confirmed_up(MIDDAY), snap, pf=pf, broker=broker,
                 config=cfg, marks=lambda: {OCC: 0.61})

    r = eng.tick(MIDDAY)

    assert broker.asked == [OCC], "the lot was never asked about"
    assert pf.open_positions, (
        f"an exit was sold beside a resting sell on a one-lot: {r.exits}")
    assert r.exits and "resting" in r.exits[0], r.exits


def test_with_the_switch_off_an_exit_on_a_clear_or_unreadable_lot_still_goes():
    """Requirement zero, both ways: only a positive reading holds an exit.

    With the switch off nothing this process places can be resting, so an
    unreadable open-order book is not held against the exit the way it is when
    the feature is armed -- that would strand every exit on a broken read.
    """
    for answer in (False, None, RuntimeError("list_order_open timed out")):
        snap, pf = _stopped_position()
        broker = Resting(answer, clock=MIDDAY)
        cfg = {**load_config(env={}), **LEGACY_FRIDAY, PROTECTIVE_ORDERS_KEY: False}
        eng = engine(ladder_confirmed_up(MIDDAY), snap, pf=pf, broker=broker,
                     config=cfg, marks=lambda: {OCC: 0.61})
        r = eng.tick(MIDDAY)
        assert not pf.open_positions, (
            f"answer {answer!r} held a legitimate exit: {r.exits}")


def test_a_simulator_exit_asks_nothing_and_goes():
    """A broker with no such read is this process; nothing can rest there."""
    snap, pf = _stopped_position()
    eng = engine(ladder_confirmed_up(MIDDAY), snap, pf=pf,
                 marks=lambda: {OCC: 0.61})
    eng.tick(MIDDAY)
    assert not pf.open_positions


# ============ survivor 12: one acknowledged breach, one line per cycle
def test_an_acknowledged_drawdown_was_written_twice_into_one_cycle(monkeypatch):
    """``_drawdown_gate`` runs at step 2 and again after the exits.

    Both calls pass ``result``, and the ACKNOWLEDGED line was appended by
    each, so one fact appeared twice in the cycle's errors and was logged
    twice as a cycle error.
    """
    snap = snapshot_of(quote(), at=MIDDAY)
    eng = engine(ladder_confirmed_up(MIDDAY), snap)

    class Acknowledged:
        def arm(self, *_a, **_k):
            pass

        def expire_acknowledgement(self, *_a, **_k):
            pass

        def record(self):
            return SimpleNamespace(halted=False, resume_below=None,
                                   cleared_by="operator",
                                   cleared_at="2026-09-04T10:00:00Z",
                                   reason=None)

    eng.drawdown_halt = Acknowledged()
    breached = SimpleNamespace(breached=True, describe=lambda: "float $200")
    monkeypatch.setattr("tbot.engine.float_state", lambda *_a, **_k: breached)
    r = eng.tick(MIDDAY)

    acknowledged = [e for e in r.errors if e.startswith("DRAWDOWN ACKNOWLEDGED")]
    assert len(acknowledged) == 1, acknowledged
