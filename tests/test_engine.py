"""The decision cycle, and the chaos tests that prove nothing stops it.

Every collaborator is injected, so each can be made to fail in turn.
"""
import datetime as dt

import pytest

from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
CLOSED = dt.datetime(2026, 9, 3, 20, 0, tzinfo=ET)
HOLIDAY = dt.datetime(2026, 7, 3, 11, 0, tzinfo=ET)


def boom(*_args, **_kwargs):
    raise RuntimeError("source exploded")


@pytest.fixture()
def registry():
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for n in r.sources:
        r.get(n).record_success(OPEN.astimezone(dt.UTC), content_ts=OPEN.astimezone(dt.UTC))
    return r


@pytest.fixture()
def ladder(registry):
    lad = CapabilityLadder(registry)
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    return lad


def make_engine(ladder, snapshot, *, propose=None, dry_run=True, **kw):
    def default_propose(snap, clusters, result):
        # Under the operator's $150 per-contract cap, with a limit that
        # actually reaches the market.
        q = quote(bid=1.39, ask=1.41, last=1.40)
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
        )]

    defaults = dict(
        ladder=ladder,
        portfolio=Portfolio(starting_cash=2000.0),
        broker=SimulatedBroker(clock=OPEN),
        config=load_config(env={}),
        fetch_news=lambda now: [],
        fetch_chain=lambda now: snapshot,
        propose=propose or default_propose,
        dry_run=dry_run,
    )
    defaults.update(kw)
    return Engine(**defaults)


def a_config_without_the_position_ceiling() -> dict:
    """The default configuration with R2's per-position dollar ceiling lifted.

    R2 caps a POSITION at ``min(25% of the float, max_cost_per_contract)`` since
    the capital ledger (design 4.8): money added to the float buys more
    positions, never a bigger one. Two tests below stack $284 on a $2,000 book to
    exercise the engine's duplicate-candidate and partial-fill paths. Their
    subject is not the dollar ceiling, and under it R2 now refuses the $284
    position before the path they are about is reached; lifting the ceiling
    here keeps each test measuring its own defect.
    """
    return {**load_config(env={}), **LEGACY_FRIDAY, "max_cost_per_contract": 1000.0}


def the_live_september_configuration() -> dict:
    """The settings the 2026-09-08 session these regressions describe really ran.

    They reproduce a live book of $345-$615 contracts against a $1,600 daily
    budget on a $5,000 account. Read from `load_config`, those numbers moved
    when the account became $1,000, and the regressions stopped reproducing
    anything: every proposal was refused by the $250 per-contract cap long
    before it reached the budget accounting the tests exist to check, and they
    failed for a reason that had nothing to do with the defect they name.

    A regression against a particular day belongs with that day's settings.
    """
    return {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0,
            "max_cost_per_contract": 800.0, "daily_trading_budget": 1600.0,
            "max_concurrent_positions": 3}


# ------------------------------------------------------------------ sessions
def test_a_closed_market_does_not_trade_but_still_ingests(ladder, snapshot):
    seen = []
    eng = make_engine(ladder, snapshot, fetch_news=lambda now: seen.append(now) or [])
    r = eng.tick(CLOSED)
    assert not r.market_open
    assert r.level is Level.L0_HALTED
    assert not r.traded
    assert seen, "ingest must continue so learning keeps receiving data"


def test_a_holiday_halts_trading(ladder, snapshot):
    r = make_engine(ladder, snapshot).tick(HOLIDAY)
    assert not r.market_open
    assert r.level is Level.L0_HALTED


def test_an_open_market_reaches_the_proposal_stage(ladder, snapshot):
    r = make_engine(ladder, snapshot).tick(OPEN)
    assert r.market_open
    assert r.candidates == 1
    assert r.decisions


# -------------------------------------------------------------- chaos tests
def test_a_news_source_exploding_does_not_stop_the_cycle(ladder, snapshot):
    r = make_engine(ladder, snapshot, fetch_news=boom).tick(OPEN)
    assert r.errors and "news" in r.errors[0]
    assert r.candidates == 1, "the cycle continued to the proposal stage"


def test_the_chain_exploding_leaves_the_cycle_running(ladder, snapshot):
    r = make_engine(ladder, snapshot, fetch_chain=boom).tick(OPEN)
    assert r.errors and "chain" in r.errors[0]
    assert not r.traded
    assert r.level is not None, "a level is still declared"


def test_a_broken_proposer_does_not_stop_the_cycle(ladder, snapshot):
    r = make_engine(ladder, snapshot, propose=boom).tick(OPEN)
    assert r.errors and "propose" in r.errors[0]
    assert r.candidates == 0


def test_broken_marks_do_not_stop_the_cycle(ladder, snapshot):
    r = make_engine(ladder, snapshot, marks=boom).tick(OPEN)
    assert any("marks" in e for e in r.errors)
    assert r.candidates == 1


def test_a_failing_reconcile_stops_trading_but_not_the_cycle(ladder, snapshot):
    class BadBroker(SimulatedBroker):
        def reconcile(self):
            raise RuntimeError("venue unreachable")

    r = make_engine(ladder, snapshot, broker=BadBroker(clock=OPEN)).tick(OPEN)
    assert any("reconcile" in e for e in r.errors)
    assert not r.traded, "must not trade with unknown venue state"


def test_every_collaborator_failing_at_once_still_returns_a_result(ladder, snapshot):
    """The worst case: nothing works, and the bot still reports its state."""
    r = make_engine(ladder, snapshot, fetch_news=boom, fetch_chain=boom,
                    propose=boom, marks=boom).tick(OPEN)
    assert isinstance(r.summary(), str)
    assert len(r.errors) >= 3


# ------------------------------------------------------------- reconciliation
def test_reconcile_happens_before_the_first_decision(ladder, snapshot):
    calls = []

    class Watching(SimulatedBroker):
        def reconcile(self):
            calls.append("reconcile")
            return super().reconcile()

        def submit(self, intent, idempotency_key):
            calls.append("submit")
            return super().submit(intent, idempotency_key)

    eng = make_engine(ladder, snapshot, broker=Watching(clock=OPEN), dry_run=False)
    eng.tick(OPEN)
    assert calls[0] == "reconcile"


def test_reconcile_ran_once_per_process_so_a_venue_fill_was_never_found(
        ladder, snapshot):
    """EC: once per process is the wrong cadence for "what does the venue hold".

    ``Engine.tick`` asked the venue exactly once, behind ``if not
    self.reconciled``, and the flag was cleared only by a restart. A venue does
    not fill between our restarts -- it fills between our cycles -- so an
    execution this process did not submit could not be found until somebody
    bounced the service, and "reconcile with the venue before any new decision"
    was a rule with no cadence attached to it.

    Every cycle now, before the exits and before the entries.
    """
    calls = []

    class Watching(SimulatedBroker):
        def reconcile(self):
            calls.append(1)
            return super().reconcile()

    eng = make_engine(ladder, snapshot, broker=Watching(clock=OPEN))
    eng.tick(OPEN)
    eng.tick(OPEN)
    assert len(calls) == 2


def test_a_cycle_with_no_time_left_skips_discovery_rather_than_overrunning(
        ladder, snapshot):
    """Discovery is two HTTP calls and must never be what costs the exits.

    The first reconcile is the gate and is never skipped -- without it the desk
    does not open at all. A later one is discovery, and a cycle that has already
    spent its deadline says so and leaves the book as it was.
    """
    calls = []

    class Watching(SimulatedBroker):
        def reconcile(self):
            calls.append(1)
            return super().reconcile()

    eng = make_engine(ladder, snapshot, broker=Watching(clock=OPEN))
    eng.tick(OPEN)
    assert len(calls) == 1, "the gating reconcile always runs"

    eng.discovery_floor_s = eng.deadline_s + 1.0     # no cycle can ever afford it
    second = eng.tick(OPEN)

    assert len(calls) == 1, "discovery ran with no budget for it"
    assert any(e.startswith("discovery skipped") for e in second.errors), \
        "a skipped stage that says nothing is indistinguishable from a quiet one"


# ------------------------------------------------------------------ dry run
def test_dry_run_evaluates_but_never_submits(ladder, snapshot):
    eng = make_engine(ladder, snapshot, dry_run=True)
    r = eng.tick(OPEN)
    assert r.decisions
    assert not r.orders, "dry run must not place an order"


def test_live_mode_submits_an_allowed_order(ladder, snapshot):
    eng = make_engine(ladder, snapshot, dry_run=False)
    r = eng.tick(OPEN)
    assert r.orders, str([str(d) for d in r.decisions])
    assert eng.portfolio.positions


def test_a_rejected_order_is_recorded_with_its_reason(ladder, snapshot):
    def bad_propose(snap, clusters, result):
        q = quote(bid=1.39, ask=1.41, last=1.40)
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=1.0,      # far below 10x friction
            quote_age_s=60.0, underlying_age_s=5.0,
        )]

    r = make_engine(ladder, snapshot, propose=bad_propose, dry_run=False).tick(OPEN)
    assert not r.orders
    assert "R6" in r.rejections


# --------------------------------------------------------------- idempotency
def test_the_idempotency_key_is_stable_across_the_whole_session(ladder, snapshot):
    """It used to be stable only within a minute, which is shorter than the
    cycle, so a retry never arrived while it still held."""
    eng = make_engine(ladder, snapshot)
    q = quote()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.42, submitted_at=OPEN, profit_target=1000.0)
    a = eng._idempotency_key(intent, OPEN)
    b = eng._idempotency_key(intent, OPEN + dt.timedelta(hours=4))
    assert a == b, "a retry anywhere in the session must reuse the key"


def test_a_fresh_attempt_after_a_finished_one_gets_a_fresh_key(ladder, snapshot):
    """The counterweight to stability, and what stops it becoming a lock-out.

    A decision the venue finished without filling has not been spent. Without
    the attempt counter, a cancelled exit re-proposed at an unchanged bid would
    carry the key of the cancelled order for ever, the venue would hand that
    order straight back, and the position could never be closed.
    """
    eng = make_engine(ladder, snapshot)
    q = quote()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.42, submitted_at=OPEN, profit_target=1000.0)
    key = eng._idempotency_key(intent, OPEN)

    filled = PlacedOrder(order_id="o1", idempotency_key=key,
                         status=OrderStatus.FILLED, intent=intent, submitted_at=OPEN,
                         fills=[Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.42,
                                     fees=0.05, filled_at=OPEN)])
    eng._attempt_settled(key, filled)
    assert eng._idempotency_key(intent, OPEN) == key, \
        "a decision that filled is spent; proposing it again is the duplicate"

    empty = PlacedOrder(order_id="o2", idempotency_key=key,
                        status=OrderStatus.CANCELLED, intent=intent, submitted_at=OPEN)
    eng._attempt_settled(key, empty)
    assert eng._idempotency_key(intent, OPEN) != key, \
        "a decision the venue finished without filling is retried, not refused"


def test_two_ticks_in_the_same_minute_do_not_double_position(ladder, snapshot):
    """The cycle-level guarantee against duplicates.

    Counted on the *entries*, not on the net position. The second tick has no
    mark for the contract the first one opened, which drives the ladder to
    L1_FROZEN and now correctly closes it as unpriceable -- so the net position
    is zero for a reason that has nothing to do with duplication. Asserting the
    net would make this test fail whenever the exit rules work.
    """
    eng = make_engine(ladder, snapshot, dry_run=False)
    first = eng.tick(OPEN)
    second = eng.tick(OPEN)
    entries = [o for r in (first, second) for o in r.orders
               if not (o.intent.meta or {}).get("exit")]
    assert len(entries) == 1
    assert sum(f.quantity for o in entries for f in o.fills) == 1


def test_two_candidates_in_one_cycle_describing_the_same_decision_do_not_double_position(
        ladder, snapshot):
    """The within-cycle counterpart to the test above it, and the one the live
    signal desk (`tbot.shadow_learning.compute.signal_desk`) made reachable for the first
    time: `propose` can now return several independent candidates from
    several independent proposers in ONE call, and two of them -- most often
    the news path and the desk's own `conviction`, which is the news path's
    own reading scored on its own evidence and therefore often IS it -- can
    describe the identical decision: same contract, side, size and limit.

    `_idempotency_key` is deliberately built from exactly those four things
    and nothing about which proposer asked (`tbot.engine.Engine.
    _idempotency_key`'s own docstring: "what identifies a decision is the
    session, the contracts, the size and the limit"), so the second candidate
    must not reach the venue at all: `Portfolio.apply_order` would refuse the
    duplicate fill anyway, but not before `result.orders` had already carried
    the same fill twice and a belief had been attributed to whichever
    candidate happened to be evaluated second.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)

    def two_identical(snap, clusters, result):
        intent = OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0)
        # Two DIFFERENT OrderIntent objects -- as two different proposers
        # would build -- describing the identical decision, tagged as two
        # different strategies would tag them so a bug that instead
        # deduplicated on `meta` rather than on the decision itself would not
        # accidentally pass this test.
        from dataclasses import replace as _replace
        return [_replace(intent, meta={"strategy": "news"}),
               _replace(intent, meta={"strategy": "conviction"})]

    # LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): this collision is specifically between the
    # news path and signal_desk's own `conviction`, by design (see the docstring above) --
    # `signal_desk_mode` defaults to "shadow" now, so it is set back to "act" here rather than
    # changing which strategies the test deliberately collides.
    cfg = {**a_config_without_the_position_ceiling(), "signal_desk_mode": "act"}
    eng = make_engine(ladder, snapshot, propose=two_identical, dry_run=False, config=cfg)
    result = eng.tick(OPEN)
    entries = [o for o in result.orders if not (o.intent.meta or {}).get("exit")]
    assert len(entries) == 1, (
        f"two candidates for the identical decision produced {len(entries)} "
        f"orders instead of one")
    assert sum(f.quantity for o in entries for f in o.fills) == 1
    assert any("already asked for" in e for e in result.errors), (
        "the collision was silently dropped rather than reported")


# ---------------------------------------------------------------- reporting
def test_the_summary_is_readable_in_every_state(ladder, snapshot):
    eng = make_engine(ladder, snapshot)
    assert "market closed" in eng.tick(CLOSED).summary()
    assert "L" in eng.tick(OPEN).summary()


def test_a_cycle_records_its_elapsed_time(ladder, snapshot):
    r = make_engine(ladder, snapshot).tick(OPEN)
    assert r.elapsed_s >= 0.0


def test_confidence_ceiling_follows_the_capability_level(ladder, registry, snapshot):
    from tbot.data.news import NewsItem

    def news(now):
        return [NewsItem(news_id="sec:1", source="sec_edgar",
                         title="Tesla files 8-K", published_ts=now)]

    full = make_engine(ladder, snapshot, fetch_news=news).tick(OPEN).top_confidence

    for _ in range(3):
        registry.get("news").record_failure(OPEN.astimezone(dt.UTC), "dead")
    reduced = make_engine(ladder, snapshot, fetch_news=news).tick(OPEN)
    assert reduced.level is Level.L3_REDUCED
    assert reduced.top_confidence < full


# ------------------------------------------------- intra-tick budget accrual
def test_the_friction_budget_bites_within_a_single_tick(ladder, snapshot):
    """Regression, found in a live run. Account state was computed once per
    tick, so six orders went through on a budget with room for fewer. Cash and
    the day's friction move as orders fill, so the state must be recomputed for
    every candidate.
    """
    def many(snap, clusters, result):
        out = []
        for i in range(12):
            # 4.3% spread so the liquidity gate passes and the friction budget
            # is the binding constraint: $20 per round trip against a $125 day.
            # 2.9% spread so the liquidity gate passes; $4 round-trip friction.
            q = quote(bid=1.39, ask=1.41, last=1.40,
                      occ_symbol=f"TSLA260918C0038{i:04d}")
            out.append(OrderIntent(
                legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
                submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
                quote_age_s=60.0, underlying_age_s=5.0,
            ))
        return out

    eng = make_engine(ladder, snapshot, propose=many, dry_run=False)
    # Relax the portfolio limits so the friction budget is what binds; the
    # concurrent-exposure rule is covered separately below.
    # Relax every other limit so the friction budget is what binds. Friction on
    # the fixture contract is $4 per round trip, so a $20 budget allows five.
    eng.config = {**eng.config, "max_concurrent_positions": 99,
                  "max_total_exposure_fraction": 0.99,
                  "daily_trading_budget": 100000.0, "max_trades_per_day": 999,
                  "daily_friction_budget_fraction": 0.004}
    r = eng.tick(OPEN)
    # R7 sizes the day's budget off **float equity**, which is what
    # `AccountState.equity` carries, not off the configured float. The two are
    # equal only at the moment a book is seeded, and this engine's book is
    # seeded at $2,000 while `load_config` now declares a $500 float -- so
    # reading `config["capital"]` here measured a budget the rule never used
    # and the assertion was about the wrong number.
    budget = (eng.portfolio.float_amount
              * eng.config["daily_friction_budget_fraction"])
    spent = eng.portfolio.friction_spent(OPEN.date())
    assert r.candidates == 12
    assert len(r.orders) < 12, "the budget must stop the run"
    assert spent <= budget * 1.5, f"spent ${spent:.0f} against a ${budget:.0f} budget"
    assert "R7" in r.rejections, "the friction rule is what should stop it"


def test_concurrent_exposure_stops_the_account_being_fully_deployed(ladder, snapshot):
    """Regression, found in a live dry run. Four positions each inside the 25%
    per-position cap together committed 88% of a $5,000 account.
    """
    def many(snap, clusters, result):
        out = []
        for i in range(12):
            q = quote(bid=1.39, ask=1.41, last=1.40,
                      occ_symbol=f"TSLA260918C0039{i:04d}")
            out.append(OrderIntent(
                legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
                submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
                quote_age_s=60.0, underlying_age_s=5.0,
            ))
        return out

    eng = make_engine(ladder, snapshot, propose=many, dry_run=False)
    # Relax the cost limits so the position count is what binds.
    eng.config = {**eng.config, "daily_friction_budget_fraction": 0.99,
                  "daily_trading_budget": 100000.0, "max_trades_per_day": 999,
                  "max_total_exposure_fraction": 0.99}
    r = eng.tick(OPEN)
    assert "R15" in r.rejections
    assert len(eng.portfolio.open_positions) <= eng.config["max_concurrent_positions"]


def test_the_engine_stamps_the_submission_time(ladder, snapshot):
    """A proposer's timestamp comes from whenever its data was fetched, which
    books the fill on the wrong day near midnight."""
    stale = OPEN - dt.timedelta(hours=6)

    def old_stamp(snap, clusters, result):
        q = quote(bid=1.39, ask=1.41, last=1.40)
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=stale, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
        )]

    eng = make_engine(ladder, snapshot, propose=old_stamp, dry_run=False)
    r = eng.tick(OPEN)
    assert r.orders
    assert r.orders[0].fills[0].filled_at == OPEN, "engine time, not proposer time"


# ----------------------------------------- what the venue is left holding
def two_lots(snap, clusters, result):
    """Two contracts, so the simulator has a remainder to leave behind."""
    q = quote(bid=1.39, ask=1.41, last=1.40)
    return [OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=2, limit_price=1.42,
        submitted_at=OPEN, profit_target=q.round_trip_friction() * 20,
        quote_age_s=60.0, underlying_age_s=5.0,
    )]


def test_a_partially_filled_order_does_not_leave_its_remainder_working(ladder, snapshot):
    """One contract filled, one left working at the venue, and nothing ever
    touched it again.

    The remainder was neither re-submitted nor cancelled: it simply vanished
    from the bot's view while still being live at the broker, so the book said
    one contract and the venue said one filled and one working. That remainder
    can fill at any later moment -- after the kill switch has tripped, after the
    day's friction budget is exhausted, after the position cap is reached -- and
    it has been through no gate at all, because the risk engine sized it against
    account state from an instant that has passed.
    """
    eng = make_engine(ladder, snapshot, propose=two_lots, dry_run=False,
                      config=a_config_without_the_position_ceiling(),
                      broker=SimulatedBroker(clock=OPEN, partial_fill_ratio=0.5))
    r = eng.tick(OPEN)

    assert r.orders, "the order must have gone out"
    assert r.orders[0].filled_quantity == 1, "and must have partially filled"
    working = [o for o in eng.broker.reconcile() if not o.is_terminal]
    assert not working, (
        f"{len(working)} order(s) still working at the venue after the cycle: "
        f"{[o.order_id for o in working]}"
    )
    assert eng.portfolio.positions["TSLA260918C00380000"].quantity == 1, \
        "the book keeps what actually filled"


def test_an_order_that_never_reached_the_market_is_not_left_resting(ladder, snapshot):
    """A limit that does not reach the market rests at the venue for ever.

    Same disagreement as the partial fill and the same fix: the bot re-proposes
    every cycle from fresh quotes, so an order left resting on a limit derived
    from a snapshot that is already stale is a second, ungated way into the
    market. It is cancelled, and the next cycle decides again.
    """
    class NothingFills(SimulatedBroker):
        def submit(self, intent, idempotency_key):
            if idempotency_key in self._by_key:
                return self._orders[self._by_key[idempotency_key]]
            self._seq += 1
            order = PlacedOrder(
                order_id=f"rest-{self._seq:06d}", idempotency_key=idempotency_key,
                status=OrderStatus.ACCEPTED, intent=intent,
                submitted_at=intent.submitted_at or self.now(),
            )
            self._record(order)
            return order

    broker = NothingFills(clock=OPEN)
    eng = make_engine(ladder, snapshot, dry_run=False, broker=broker)
    eng.tick(OPEN)
    eng.tick(OPEN + dt.timedelta(minutes=1))

    assert not [o for o in broker.reconcile() if not o.is_terminal]
    assert len(broker.reconcile()) == 2, (
        "an attempt the venue finished without filling must be retried under a "
        "fresh key, or a cancelled exit could never be re-sent and the position "
        "could never be closed"
    )


# --------------------------------------------------------------- idempotency
def test_the_idempotency_key_could_never_collide_at_a_fixed_cycle_rate(ladder, snapshot):
    """The key existed to stop a retry becoming a second order, and could not.

    It was stamped with the wall-clock minute, so at the configured 60-second
    cadence every cycle landed in a different minute and one unchanged proposal
    produced a different key on every one of them. The dedupe in
    ``Broker.submit`` was unreachable on the only path that reaches it: 20
    consecutive cycles gave 20 distinct keys.
    """
    eng = make_engine(ladder, snapshot)
    q = quote()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.42, submitted_at=OPEN, profit_target=1000.0)
    cadence = float(eng.config["cycle_seconds"])
    keys = {eng._idempotency_key(intent, OPEN + dt.timedelta(seconds=cadence * i))
            for i in range(20)}
    assert len(keys) == 1, (
        f"{len(keys)} distinct keys across 20 cycles at {cadence:.0f}s: the key "
        "cannot deduplicate anything it is asked to deduplicate"
    )


def test_a_retry_after_an_unknown_outcome_does_not_become_a_second_order(ladder, snapshot):
    """The duplicate the key exists to prevent, and the only one it can see.

    The order reached the venue; the reply did not reach us. The next cycle
    re-proposes the same trade, and the key must be the same one so the venue
    hands back the order it already has instead of creating a second position.
    """
    class LostReply(SimulatedBroker):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.lose_next = True

        def submit(self, intent, idempotency_key):
            order = super().submit(intent, idempotency_key)
            if self.lose_next:
                self.lose_next = False
                raise BrokerError("timed out waiting for the venue's reply")
            return order

    broker = LostReply(clock=OPEN)
    eng = make_engine(ladder, snapshot, dry_run=False, broker=broker)
    first = eng.tick(OPEN)
    assert any(e.startswith("submit:") for e in first.errors), \
        "the first submission's outcome must be unknown to the bot"

    eng.tick(OPEN + dt.timedelta(minutes=1))
    entries = [o for o in broker.reconcile()
               if o.idempotency_key.startswith("entry|")]
    assert len(entries) == 1, (
        "the venue holds one entry; a second would be a duplicate position "
        "bought on a decision that was only ever made once"
    )
    # And the position that decision bought is now in the book, which it was
    # not before venue fill discovery existed: the submit raised, so nothing
    # applied the fill, and the contract sat at the venue owned by a book that
    # had never heard of it. The next cycle's reconcile finds it and books it
    # under the very key the lost submit would have used -- which is why the
    # entry above is still one order and not two.
    #
    # Qualified by the fill's own quantity (`:1`), not the bare
    # "...#0:0": `Portfolio.apply_order` and `Engine._book_discovered` both
    # book under `"{key}:{leg}:{quantity:g}"` (REST2-1, survivor 101), so a
    # key asserted without the qualifier is asserting a shape nothing writes
    # any more.
    assert eng.portfolio.has_fill(
        "entry|2026-09-03|TSLA260918C00380000:buy:1|1|1.42#0:0:1"), \
        "the lost fill was never booked"


def test_the_idempotency_key_is_the_market_date_not_the_utc_one(ladder, snapshot):
    """21:34 Eastern is already tomorrow in UTC.

    A key stamped with the UTC date would change in the middle of a session, so
    the last half-hour of an evening's trading could not deduplicate against the
    rest of it.
    """
    eng = make_engine(ladder, snapshot)
    q = quote()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.42, submitted_at=OPEN, profit_target=1000.0)
    morning = dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET)
    evening = dt.datetime(2026, 9, 3, 21, 34, tzinfo=ET)   # 2026-09-04 in UTC
    assert eng._idempotency_key(intent, morning) == eng._idempotency_key(intent, evening)


def test_one_unmanageable_position_does_not_abort_the_whole_exit_stage(
        ladder, snapshot):
    """`_run_exits` iterates every open position in one unguarded loop.

    A single position whose quote is malformed -- a non-finite bid, an OCC the
    parser cannot read -- raises out of the loop, and `tick` catches it as
    "exits: ValueError". Every *other* position then goes unmanaged for that
    cycle, including ones sitting on a stop.

    The engine already states this principle for the cycle as a whole: a failing
    stage is recorded and the loop continues. It has to hold per position too,
    because the whole point of the exit stage is that it runs when things are
    going wrong.
    """
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.market_calendar import ET
    from tbot.risk.exits import ExitRules
    from tbot.risk.portfolio import Portfolio

    now = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)
    pf = Portfolio(starting_cash=5000.0)
    for occ in ("TSLA260918C00380000", "NOT-AN-OCC-SYMBOL"):
        pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=3.0, fees=0.04,
                           filled_at=now - dt.timedelta(hours=4)),
                      fill_key=f"k-{occ}")

    eng = make_engine(ladder, snapshot, dry_run=True, portfolio=pf,
                      exit_rules=ExitRules())
    # No snapshot, so both fall back to parsing the expiry out of the symbol --
    # and one of them cannot be parsed.
    closed = eng._run_exits(now, marks={"TSLA260918C00380000": 1.0}, snapshot=None)

    held = {p.occ_symbol for p in pf.open_positions}
    assert "TSLA260918C00380000" in held or closed, (
        "the good position was never even evaluated because the bad one raised")


# --------------------------------------------------------- the cycle's budget
def test_a_slow_ingest_stage_consumes_the_whole_cycle(ladder, snapshot):
    """EC-92's deadline guarded order submission and nothing before it.

    Ingest ran unbudgeted, so one slow feed could spend the whole 60-second
    cadence before a single gate had been evaluated. This repository has
    already paid for it once: a `Crawl-delay: 600` honoured with `time.sleep`
    put 8 of 22 live cycles at 601 seconds against a 60-second budget, and
    because a failing stage is recorded rather than raised, nothing looked
    wrong.

    The chain is fetched first because every price comes from it; news only
    modulates. When the ingest budget is already gone the news poll is skipped
    and said so, rather than the cycle running on into the next tick.
    """
    import time as _time

    polled: list[dt.datetime] = []

    def slow_chain(now):
        _time.sleep(0.20)
        return snapshot

    eng = make_engine(ladder, snapshot, fetch_chain=slow_chain,
                      fetch_news=lambda now: polled.append(now) or [],
                      ingest_deadline_s=0.05)
    r = eng.tick(OPEN)

    assert r.chain_contracts, "the chain trading is priced from still arrived"
    assert not polled, ("news was polled after the ingest budget was already "
                        "spent, so the cycle ran on into the next tick")
    assert any("ingest" in e for e in r.errors), \
        "an overrun that nothing records is an overrun nobody can see"


def test_a_truncated_cycle_silently_drops_what_it_never_reached(ladder, snapshot):
    """`truncated` was a single flag and the unreached intents vanished.

    A cycle that ran out of time recorded one boolean, no decision and no
    rejection, so the refusal log -- the entire dataset of a dry run -- showed
    a candidate count of three and no decision at all, with nothing saying what
    happened to the rest. "Nothing qualified" and "we ran out of time" are
    different facts and looked identical.
    """
    from tests.test_risk_rules import quote as _quote

    def three(snap, clusters, result):
        return [
            OrderIntent(legs=[Leg(quote=_quote(bid=1.39, ask=1.41, last=1.40),
                                  side=Side.BUY)],
                        quantity=1, limit_price=1.42, submitted_at=OPEN,
                        profit_target=100.0, quote_age_s=60.0,
                        underlying_age_s=5.0)
            for _ in range(3)
        ]

    r = make_engine(ladder, snapshot, propose=three, deadline_s=0.0).tick(OPEN)

    assert r.truncated
    assert r.candidates == 3
    assert r.rejections.count("TRUNCATED") == 3, (
        "every intent the deadline stopped the cycle reaching must leave a "
        "rejection behind; app._record_refusals writes one row per failure")


# ------------------------------------------------- the operator's day limits
def _priced(occ: str, *, bid: float, ask: float) -> OrderIntent:
    """One affordable, liquid, in-band single leg at a given price."""
    q = quote(occ_symbol=occ, bid=bid, ask=ask, last=(bid + ask) / 2)
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=ask,
        submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
        quote_age_s=60.0, underlying_age_s=5.0,
    )


def _close_everything(pf, at):
    """Sell every open position back at its cost, the way an exit does."""
    for pos in list(pf.open_positions):
        pf.apply_fill(
            Fill(occ_symbol=pos.occ_symbol, quantity=-pos.quantity,
                 price=pos.avg_cost, fees=0.05, filled_at=at),
            fill_key=f"close-{pos.occ_symbol}-{at.isoformat()}")


def test_the_daily_budget_counts_todays_spend_not_open_exposure(ladder, snapshot):
    """Regression, measured on the live book for 2026-09-08.

    Three positions were opened at 10:26:59 at $3.45, $3.45 and $6.15 -- $1,305
    of premium against a $1,600 ``daily_trading_budget`` -- and all three were
    closed by 12:27:58 on the two-hour time exit. `/api/account` then reported
    cash $5,539.73 and equity $5,539.73, so ``equity - cash`` was $0.

    R16 reads ``spent_today`` and nothing supplied it, so it fell back to that
    $0 of open exposure: the whole day's budget was handed back the moment the
    positions closed, and the loop could spend it again, and again, inside one
    session. The budget is money *spent* today; closing a position does not
    unspend it.
    """
    pf = Portfolio(starting_cash=5000.0)
    eng = make_engine(
        ladder, snapshot, dry_run=False, portfolio=pf,
        config=the_live_september_configuration(),
        propose=lambda snap, clusters, result: [
            _priced(f"TSLA260918C0038{i:04d}", bid=4.38, ask=4.40)
            for i in range(3)
        ])
    first = eng.tick(OPEN)
    spent = sum(f.price * 100.0 * f.quantity
                for o in first.orders for f in o.fills)
    budget = eng.config["daily_trading_budget"]
    assert spent > budget / 2, f"the day has to reach the budget: ${spent:.0f}"

    # The exits the live session took at 12:28. Exposure is now zero again.
    _close_everything(pf, OPEN)
    assert pf.equity({}) == pytest.approx(pf.cash)

    r = eng.tick(OPEN + dt.timedelta(minutes=1))
    entries = [o for o in r.orders if not (o.intent.meta or {}).get("exit")]
    assert not entries, (
        f"${spent:.0f} of a ${budget:.0f} budget was already spent today")
    assert "R16" in r.rejections


def test_a_closed_position_does_not_give_back_the_days_budget(ladder, snapshot):
    """The same defect stated as one number, without a whole cycle around it.

    ``spent_today`` must not fall when a position is closed, and it must be
    supplied at all: while it is ``None`` R16 measures mark-to-market exposure
    under the name of the day's spend.
    """
    pf = Portfolio(starting_cash=5000.0)
    eng = make_engine(ladder, snapshot, dry_run=False, portfolio=pf,
                      config=the_live_september_configuration(),
                      propose=lambda snap, clusters, result: [
                          _priced("TSLA260918C00380000", bid=4.38, ask=4.40)])
    eng.tick(OPEN)
    opened = eng._account_state(OPEN, {}).spent_today
    assert opened == pytest.approx(440.0), "the entry debit, in dollars"

    _close_everything(pf, OPEN)
    assert eng._account_state(OPEN, {}).spent_today == pytest.approx(opened), (
        "closing a position does not unspend the money it cost")


def test_an_empty_day_has_spent_nothing_and_an_inherited_one_is_unknown(
        ladder, snapshot):
    """Unknown is not zero, and zero is not unknown.

    A process that has been running all day and has bought nothing *knows* the
    day's spend is zero. A process that started at noon and found positions
    already opened today in the replayed book does not: that money was spent by
    a process that is gone. Reporting zero there would hand back a whole budget
    nobody measured, so it is ``None``, and R16 keeps enforcing exposure and
    says that is what it measured.
    """
    fresh = make_engine(ladder, snapshot, portfolio=Portfolio(starting_cash=5000.0))
    assert fresh._account_state(OPEN, {}).spent_today == 0.0

    replayed = Portfolio(starting_cash=5000.0)
    replayed.apply_fill(
        Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=4.40,
             fees=0.05, filled_at=OPEN - dt.timedelta(hours=1)),
        fill_key="from-the-ledger")
    restarted = make_engine(ladder, snapshot, portfolio=replayed)
    assert restarted._account_state(OPEN, {}).spent_today is None

    # Yesterday's position says nothing about today.
    old = Portfolio(starting_cash=5000.0)
    old.apply_fill(
        Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=4.40,
             fees=0.05, filled_at=OPEN - dt.timedelta(days=7)),
        fill_key="last-week")
    assert make_engine(ladder, snapshot,
                       portfolio=old)._account_state(OPEN, {}).spent_today == 0.0


def test_a_second_entry_in_the_same_contract_counts_as_a_second_trade(
        ladder, snapshot):
    """``trades_today`` counted positions, and positions are keyed by symbol.

    This bot trades one underlying and the affordable, liquid, in-band universe
    is a handful of contracts, so re-entering a contract the same session is
    ordinary rather than exotic -- the live exits close on a two-hour timer and
    hand the proposer back the same shortlist. Counted by symbol, ten round
    trips in one contract are one trade, and ``max_trades_per_day`` cannot bind.

    The second entry is proposed at a moved price, which is what makes it a
    second *decision*: the idempotency key carries the limit, so re-proposing
    the same contract at the same limit is the duplicate it exists to refuse.
    """
    pf = Portfolio(starting_cash=5000.0)
    prices = iter([(4.38, 4.40), (4.58, 4.60)])

    def same_contract(snap, clusters, result):
        bid, ask = next(prices)
        return [_priced("TSLA260918C00380000", bid=bid, ask=ask)]

    eng = make_engine(ladder, snapshot, dry_run=False, portfolio=pf,
                      config=the_live_september_configuration(),
                      propose=same_contract)
    eng.tick(OPEN)
    assert eng.trades_today(OPEN) == 1
    _close_everything(pf, OPEN)

    # The same contract again, a cycle later: a second trade by any reading.
    later = OPEN + dt.timedelta(minutes=1)
    r = eng.tick(later)
    assert [o for o in r.orders if not (o.intent.meta or {}).get("exit")], (
        "the second entry has to reach the market for the count to matter")
    assert len(pf.positions) == 1, "one symbol, so the book holds one position"
    assert eng.trades_today(later) == 2


def test_buying_power_and_maintenance_excess_are_not_the_same_number(
        ladder, snapshot):
    """R14 asks two questions and was handed one answer twice.

    Both fields were ``max(portfolio.cash, 0.0)``, so the maintenance check
    could not fire unless the buying-power check already had. They coincide for
    a fully paid long-premium book -- a long option has no loan value, so the
    maintenance requirement is 100% of its market value and the excess reduces
    to cash -- but they are not the same fact, and the clamp is where the
    duplication did harm: an account already in deficit reported zero spare
    rather than a deficit.
    """
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=4.40,
                       fees=0.05, filled_at=OPEN), fill_key="held")
    eng = make_engine(ladder, snapshot, portfolio=pf)
    acct = eng._account_state(OPEN, {"TSLA260918C00380000": 6.00})
    assert acct.buying_power == pytest.approx(pf.cash)
    assert acct.maintenance_excess == pytest.approx(pf.cash), (
        "equity minus a 100% requirement on the long option is cash")

    # A book carrying a debit: the two now say different things.
    broke = Portfolio(starting_cash=100.0)
    broke.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=1,
                          price=4.40, fees=0.05, filled_at=OPEN),
                     fill_key="on-credit")
    assert broke.cash < 0
    deficit = make_engine(ladder, snapshot,
                          portfolio=broke)._account_state(OPEN, {})
    assert deficit.buying_power == 0.0, "no power is not negative power"
    assert deficit.maintenance_excess < 0, (
        "a deficit reported as zero is a deficit nobody can see")


# ------------------------------------- the stop is measured on a price to sell at
def test_the_engine_measures_the_stop_against_the_bid_not_the_mid(ladder):
    """Trace the call path, because a rule nothing calls is not a rule.

    ``sellable_mark`` lives in ``risk/exits.py`` and the argument on
    ``should_exit`` is optional, so the whole change is inert unless the engine
    actually passes it. This is the test that says it does, through ``tick``
    rather than through ``_run_exits``, so the exit stage's own gates -- level,
    reconcile, may_close -- are on the path too.

    The position is entered at 1.20 and the book has fallen to a 0.59/0.63
    quote: a mid of 0.61 is **-49%**, inside the -50% stop, and a bid of 0.59
    is **-51%**, through it. Under the old rule the cycle held; under this one
    it sells, at a price the market is actually offering.
    """
    from tbot.broker.base import Fill
    from tbot.data.chain import ChainSnapshot
    from tbot.risk.exits import ExitRules

    now = dt.datetime(2026, 9, 8, 11, 0, tzinfo=ET)
    q = quote(bid=0.59, ask=0.63, last=0.61)
    assert q.mid == pytest.approx(0.61)
    snap = ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now,
                         spot=353.0, quotes=[q])

    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
             filled_at=now - dt.timedelta(minutes=20), spread_at_fill=0.04),
        fill_key="entered-before-the-fall")

    eng = make_engine(ladder, snap, dry_run=True, portfolio=pf,
                      exit_rules=ExitRules(),
                      marks=lambda: {q.occ_symbol: 0.61},
                      propose=lambda *_: [])
    result = eng.tick(now)

    assert result.exits, "the exit stage never reached the position"
    line = result.exits[0]
    assert "stop" in line, line
    assert "on the bid" in line, (
        "the engine is still measuring the stop on the mid, or is not passing "
        f"a sellable price at all: {line}")
    assert "-51%" in line and "the mark shows -49%" in line, line


def test_the_engine_still_holds_when_the_bid_is_unreadable(ladder):
    """An unreadable spread falls back to the mark, and never to silence.

    A one-sided or NaN quote has no mid, so there is no spread to apply. The
    stop then reads the mark exactly as it did before -- the fallback must be
    the old behaviour, not an exit that cannot be evaluated and not a position
    that stops being managed.
    """
    from tbot.broker.base import Fill
    from tbot.data.chain import ChainSnapshot
    from tbot.risk.exits import ExitRules

    now = dt.datetime(2026, 9, 8, 11, 0, tzinfo=ET)
    q = quote(bid=0.0, ask=0.63, last=0.61)
    assert q.mid is None, "a one-sided quote has no spread to read"
    snap = ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now,
                         spot=353.0, quotes=[q])

    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
             filled_at=now - dt.timedelta(minutes=20), spread_at_fill=0.04),
        fill_key="entered-before-the-quote-went-one-sided")

    # A mark of 0.55 is -54% and stops on the mark alone; 0.61 is -49% and does
    # not. Both have to behave exactly as they did before the bid was involved.
    for mark, expect in ((0.55, True), (0.61, False)):
        pf2 = Portfolio(starting_cash=5000.0)
        pf2.apply_fill(
            Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
                 filled_at=now - dt.timedelta(minutes=20), spread_at_fill=0.04),
            fill_key=f"k-{mark}")
        eng = make_engine(ladder, snap, dry_run=True, portfolio=pf2,
                          exit_rules=ExitRules(),
                          marks=lambda mark=mark: {q.occ_symbol: mark},
                          propose=lambda *_: [])
        result = eng.tick(now)
        fired = any("stop" in line for line in result.exits)
        assert fired is expect, (mark, result.exits)
        if fired:
            assert "on the mark" in result.exits[0], result.exits


# ------------------------------------ every reason still reaches the venue
def test_every_exit_reason_still_fires_through_the_engine(ladder):
    """A guard that cannot fire is not a guard, and the call path is the proof.

    ``test_every_exit_reason_can_actually_fire`` proves the ladder inside
    ``should_exit``. This proves that the engine, which is what the live loop
    calls, still reaches every one of them now that it passes a sellable price
    on every position -- because the failure mode of an optional argument is
    that it silently changes which branch is reachable.

    Driven through ``_run_exits`` with a real quote in the snapshot, so the
    exit is priced as well as decided.
    """
    from tbot.broker.base import Fill
    from tbot.data.chain import ChainSnapshot
    from tbot.risk.exits import ExitReason, ExitRules

    bell = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    midday = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)

    def run(*, now, opened_at, mark, q):
        pf = Portfolio(starting_cash=5000.0)
        pf.apply_fill(
            Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
                 filled_at=opened_at, spread_at_fill=0.04),
            fill_key=f"k-{now:%H%M}-{mark}-{q.occ_symbol}")
        snap = ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now,
                             spot=353.0, quotes=[q])
        eng = make_engine(ladder, snap, dry_run=True, portfolio=pf,
                          exit_rules=ExitRules(), propose=lambda *_: [])
        marks = {} if mark is None else {q.occ_symbol: mark}
        return eng._run_exits(now, marks=marks, snapshot=snap)

    normal = quote(bid=1.18, ask=1.22, theta=-0.01)
    fast = quote(bid=1.18, ask=1.22, theta=-1.128)
    expiring = quote(occ_symbol="TSLA260904C00380000",
                     expiry=dt.date(2026, 9, 4), bid=1.18, ask=1.22, theta=-0.01)

    cases = {
        ExitReason.UNPRICEABLE: run(now=midday, opened_at=midday, mark=None,
                                    q=normal),
        ExitReason.EXPIRY: run(now=dt.datetime(2026, 9, 4, 15, 35, tzinfo=ET),
                               opened_at=midday, mark=1.20, q=expiring),
        ExitReason.SESSION_END: run(now=dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET),
                                    opened_at=midday, mark=1.20, q=normal),
        ExitReason.TARGET: run(now=midday, opened_at=midday, mark=1.80, q=normal),
        ExitReason.STOP: run(now=midday, opened_at=midday, mark=0.61,
                             q=quote(bid=0.59, ask=0.63, theta=-0.01)),
        ExitReason.THETA: run(now=midday, opened_at=bell, mark=1.20, q=fast),
        ExitReason.TIME: run(now=dt.datetime(2026, 9, 4, 13, 0, tzinfo=ET),
                             opened_at=bell, mark=1.20, q=normal),
    }
    for reason, lines in cases.items():
        assert lines, f"{reason} produced no exit at all through the engine"
        assert str(reason) in lines[0], (f"{reason} did not fire through the "
                                         f"engine; got {lines}")

    # HOLD is the one that is proved by absence: the exit stage records only
    # what it decided to close, so a held position leaves no line.
    assert run(now=midday, opened_at=midday, mark=1.20, q=normal) == []
