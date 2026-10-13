"""OPS-D1, the standing-sell half: the send gate must be on the send.

The verifier of the first build found that the guard stopped entries and exits at
the one line before ``broker.submit`` -- and stopped the **standing sell** only at
a stage boundary, before the stage began. A host that fell asleep *inside* the
maintain stage (the held-quote fallback is a network call, and so are the venue
reads before ``protect``) sent a ``reprice_protection`` priced from a mark 598
seconds old, from a cycle the guard declared stale one checkpoint later.

The standing sell is off on the live host (``protective_orders_enabled`` is
false, and no standing sell has ever been placed through this adapter), so this
was dormant -- but it is exactly the class of hole the group exists to close: a
send path that can fire in a straddled cycle with no guard of its own.

Four calls are now gated at the call, each refusing and recording once, and the
four stage-boundary checks that the first build left unpinned are pinned by one
test each (the mutations the verifier named V31 to V34).

Everything is a scripted venue and a fake clock pair; nothing here touches a
network. The day is Tuesday 8 Sep 2026, 11:00 ET, the one
``tests/test_protection_engine.py`` uses.
"""
import datetime as dt

from tbot.market_calendar import ET
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests._host_sleep_support import FakeHost, candidate_quote, snapshot_at
from tests.test_engine import make_engine
from tests.test_protection_engine import (
    _UNSUPPLIED,
    NOW,
    OPENED,
    StandingSellVenue,
    armed,
    book,
    ladder,  # noqa: F401 -- the fixture, by name
    resting_at,
)
from tests.test_risk_rules import quote

NAP_S = 600.0
AWAKE_S = 2.0


class ClockedVenue(StandingSellVenue):
    """The standing-sell venue, with a host that can fall asleep inside a call.

    ``sleep_in`` names the one call after which the machine sleeps, once:
    ``"release"`` (after a ``release_protection`` returns), ``"submit"`` (after
    an order has been sent) or ``"read_after_submit"`` (inside the first venue
    read made after an order was sent, which is the read ``protect`` waits on).
    """

    def __init__(self, host: FakeHost, **kw):
        super().__init__(**kw)
        self.host = host
        self.sleep_in: str | None = None

    def _nap(self, where: str) -> None:
        if self.sleep_in == where:
            self.sleep_in = None
            self.host.sleep(NAP_S, awake_s=AWAKE_S)

    def release_protection(self, occ_symbol, opened_at):
        out = super().release_protection(occ_symbol, opened_at)
        self._nap("release")
        return out

    def submit(self, intent, idempotency_key):
        out = super().submit(intent, idempotency_key)
        self._nap("submit")
        return out

    def protection_state(self, occ_symbol, opened_at, open_rows=_UNSUPPLIED):
        if "submit" in self.kinds():
            self._nap("read_after_submit")
        return super().protection_state(occ_symbol, opened_at, open_rows)


def _held_quote():
    return quote(bid=1.18, ask=1.22, last=1.20)


def _sleeping_fallback(host: FakeHost, quote_for_held, *, on_call: int, calls: list):
    """The held-quote fallback the engine calls from the exit stage (call 1) and
    from the maintain stage (call 2): a network call, in life, and where the
    machine falls asleep here."""
    def fallback(missing):
        calls.append(list(missing))
        if len(calls) == on_call:
            host.sleep(NAP_S, awake_s=AWAKE_S)
        return {occ: quote_for_held for occ in missing}
    return fallback


def _engine(cap_ladder, host, venue, pf, *, marks, propose=None, snapshot=None,
            held_quotes=None, config=None):
    engine = make_engine(
        cap_ladder,
        snapshot if snapshot is not None else snapshot_at(NOW, candidate_quote()),
        dry_run=False, portfolio=pf, broker=venue,
        config=config if config is not None else armed(),
        exit_rules=ExitRules(), propose=propose or (lambda *_: []),
        marks=lambda: dict(marks),
        **({"held_quotes": held_quotes} if held_quotes is not None else {}))
    engine.host_clock = host
    return engine


def _count_calls(engine, *names: str) -> dict[str, int]:
    """Wrap engine methods with a counter; the wrapped method still runs."""
    counts = {name: 0 for name in names}
    for name in names:
        real = getattr(engine, name)

        def wrapped(*a, _real=real, _name=name, **k):
            counts[_name] += 1
            return _real(*a, **k)

        setattr(engine, name, wrapped)
    return counts


def _kinds(venue, kind):
    return [row for row in venue.log if row[0] == kind]


def _records(result):
    return [e for e in result.errors if e.startswith("host_sleep_gap:")]


# ===================================================== the four gated sends
def test_a_standing_sell_was_amended_on_a_clock_the_cycle_no_longer_had(ladder):  # noqa: F811
    """The verifier's probe, as a test: a ratchet is due, the machine falls
    asleep inside the maintain stage's held-quote fallback (after the stage
    boundary, before the send), and the replace must not be sent."""
    q = _held_quote()

    def run(*, on_call: int):
        host = FakeHost(NOW)
        venue = ClockedVenue(host, clock=NOW, resting=resting_at(q, 0.40))
        calls: list = []
        eng = _engine(ladder, host, venue, book(q), marks={q.occ_symbol: 1.50},
                      held_quotes=_sleeping_fallback(host, q, on_call=on_call,
                                                     calls=calls))
        eng.begin_cycle(NOW)
        result = eng.tick(NOW)
        return venue, result, calls

    control, _, control_calls = run(on_call=99)
    assert len(_kinds(control, "reprice")) == 1, (
        f"the premise: with no sleep a ratchet is sent: {control.log}")
    assert len(control_calls) == 2, "the fallback is asked in both stages"

    venue, result, calls = run(on_call=2)

    assert len(calls) == 2, "the premise: the sleep fell inside the maintain stage"
    assert _kinds(venue, "reprice") == [], (
        f"a replace was sent from a mark that was 598 s old: {venue.log}")
    assert _kinds(venue, "protect") == []
    assert len(_records(result)) == 1, result.errors
    assert any("immediately before an order was sent" in e
               for e in result.errors), result.errors


def test_a_standing_sell_was_placed_on_a_clock_the_cycle_no_longer_had(ladder):  # noqa: F811
    """The entry fills, and the machine falls asleep inside the venue read that
    ``protect`` waits on. The order that was sent stands; the standing sell is
    not placed, and the next cycle finds the lot unprotected and places it."""
    q = quote(bid=1.39, ask=1.41, last=1.40)
    host = FakeHost(NOW)
    venue = ClockedVenue(host, clock=NOW)
    venue.sleep_in = "read_after_submit"

    def propose(snap, clusters, result):
        return [OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                            limit_price=1.41, submitted_at=NOW,
                            profit_target=q.round_trip_friction() * 10,
                            quote_age_s=60.0, underlying_age_s=5.0)]

    eng = _engine(ladder, host, venue, Portfolio(starting_cash=5000.0),
                  marks={q.occ_symbol: 1.40}, propose=propose,
                  snapshot=snapshot_at(NOW, q))
    eng.begin_cycle(NOW)
    result = eng.tick(NOW)

    assert result.orders, f"the premise: the entry was sent: {result.errors}"
    assert venue.sleep_in is None, "the premise: the machine did fall asleep"
    assert _kinds(venue, "protect") == [], (
        f"a standing sell was placed on a stale clock: {venue.log}")
    assert len(_records(result)) == 1, result.errors
    assert eng.reconciled is False, "the next cycle reconciles first"


def test_a_phantom_standing_sell_was_cancelled_on_a_clock_the_cycle_no_longer_had(
        ladder):  # noqa: F811
    """Two sells rest on lots nobody holds. The first is cancelled and the
    machine falls asleep; the second is not cancelled on that clock. Both
    identities stay recorded, so the next cycle asks again."""
    qa = _held_quote()
    qb = quote(occ_symbol="TSLA260918C00410000", bid=1.18, ask=1.22, last=1.20)

    def run(*, nap: bool):
        host = FakeHost(NOW)
        venue = ClockedVenue(host, clock=NOW, resting={**resting_at(qa, 0.40),
                                                       **resting_at(qb, 0.40)})
        venue.sleep_in = "release" if nap else None
        eng = _engine(ladder, host, venue, Portfolio(starting_cash=5000.0),
                      marks={}, snapshot=snapshot_at(NOW, qa, qb))
        eng._protected_since[qa.occ_symbol] = OPENED
        eng._protected_since[qb.occ_symbol] = OPENED
        eng.begin_cycle(NOW)
        return eng, venue, eng.tick(NOW)

    _, control, _ = run(nap=False)
    assert len(_kinds(control, "release")) == 2, (
        f"the premise: with no sleep both phantoms are cancelled: {control.log}")

    eng, venue, result = run(nap=True)

    assert len(_kinds(venue, "release")) == 1, (
        f"a cancel was sent after the machine slept: {venue.log}")
    assert len(eng._protected_since) >= 1, (
        "the identity the cancel did not reach is still on file")
    assert len(_records(result)) == 1, result.errors


def test_the_standing_sell_withdrawn_for_an_exit_was_cancelled_on_a_clock_the_cycle_no_longer_had(
        ladder):  # noqa: F811
    """``_withdraw`` is the cancel an exit makes before its own sell goes on.

    ``_release_before_exit`` checks the clock at its top, and a host that falls
    asleep between that check and the cancel -- the venue reads in between are
    network calls -- must not have the cancel sent: it would leave the lot with
    no standing sell, for an exit that is then refused at the send. Driven the
    way the exit stage drives it (``now`` is the tick's own clock), after a
    tick whose stopwatch the machine has since slept through.
    """
    q = _held_quote()

    def after_a_tick(*, nap: bool):
        host = FakeHost(NOW)
        venue = ClockedVenue(host, clock=NOW, resting=resting_at(q, 0.60))
        eng = _engine(ladder, host, venue, book(q), marks={q.occ_symbol: 1.20},
                      snapshot=snapshot_at(NOW, q))
        eng.begin_cycle(NOW)
        eng.tick(NOW)
        assert _kinds(venue, "release") == [], "the premise: the tick cancelled nothing"
        if nap:
            host.sleep(NAP_S, awake_s=AWAKE_S)
        return venue, eng

    venue, eng = after_a_tick(nap=False)
    assert eng._withdraw(venue, q.occ_symbol, OPENED, publish=False, now=NOW) is None, (
        "the premise: awake, the cancel is sent and confirmed")
    assert len(_kinds(venue, "release")) == 1

    venue, eng = after_a_tick(nap=True)
    why = eng._withdraw(venue, q.occ_symbol, OPENED, publish=False, now=NOW)

    assert why is not None and why.startswith("host_sleep_gap:"), why
    assert _kinds(venue, "release") == [], (
        f"a cancel was sent on a clock the cycle no longer had: {venue.log}")
    assert q.occ_symbol in eng._guard_refused, (
        "the exit stage would count this as a standing sell that would not come off")


# ========================================== the stage boundaries, one each
def test_nothing_was_asked_of_the_exit_stage_after_the_venue_was_reconciled_on_a_stale_clock(
        ladder):  # noqa: F811
    """V31. The machine falls asleep inside the reconcile. The boundary after
    it is the one that stops the exit stage, the standing-sell reads and the
    entry stage from starting on a clock and a book that are old."""
    q = _held_quote()
    host = FakeHost(NOW)

    class SleepsInReconcile(ClockedVenue):
        def reconcile(self):
            out = super().reconcile()
            host.sleep(NAP_S, awake_s=AWAKE_S)
            return out

    venue = SleepsInReconcile(host, clock=NOW, resting=resting_at(q, 0.40))
    eng = _engine(ladder, host, venue, book(q), marks={q.occ_symbol: 1.50},
                  snapshot=snapshot_at(NOW, q))
    counts = _count_calls(eng, "_refresh_protection", "_run_exits",
                          "_maintain_protection", "propose")
    eng.begin_cycle(NOW)

    result = eng.tick(NOW)

    assert counts == {"_refresh_protection": 0, "_run_exits": 0,
                      "_maintain_protection": 0, "propose": 0}, counts
    assert venue.kinds() == [], f"the venue was read or written to: {venue.log}"
    assert any("after the venue was reconciled" in e for e in _records(result))


def test_the_standing_sells_were_not_maintained_after_the_exit_stage_on_a_stale_clock(
        ladder):  # noqa: F811
    """V33. The machine falls asleep inside the exit stage (its held-quote
    fallback), which sends nothing because nothing is due. The boundary before
    the maintain stage is what keeps that stage from starting."""
    q = _held_quote()
    host = FakeHost(NOW)
    venue = ClockedVenue(host, clock=NOW, resting=resting_at(q, 0.40))
    calls: list = []
    eng = _engine(ladder, host, venue, book(q), marks={q.occ_symbol: 1.50},
                  held_quotes=_sleeping_fallback(host, q, on_call=1, calls=calls))
    counts = _count_calls(eng, "_maintain_protection")
    eng.begin_cycle(NOW)

    result = eng.tick(NOW)

    assert len(calls) == 1, "the premise: the sleep fell inside the exit stage"
    assert counts["_maintain_protection"] == 0, (
        "the maintain stage started on a clock the cycle no longer had")
    assert any("before the standing sells" in e for e in _records(result)), (
        result.errors)


def test_no_entry_was_built_after_the_maintain_stage_on_a_stale_clock(
        ladder):  # noqa: F811
    """V32. The machine falls asleep inside the maintain stage, which has
    nothing to send (the stop already rests where the rules want it). The
    boundary before the entry stage is what keeps the proposer from running."""
    q = _held_quote()
    host = FakeHost(NOW)
    venue = ClockedVenue(host, clock=NOW, resting=resting_at(q, 0.60))
    calls: list = []
    proposed: list = []

    def propose(snap, clusters, result):
        proposed.append(1)
        return []

    eng = _engine(ladder, host, venue, book(q), marks={q.occ_symbol: 1.20},
                  propose=propose,
                  held_quotes=_sleeping_fallback(host, q, on_call=2, calls=calls))
    eng.begin_cycle(NOW)

    result = eng.tick(NOW)

    assert len(calls) == 2, "the premise: the sleep fell inside the maintain stage"
    assert _kinds(venue, "reprice") == [] and _kinds(venue, "submit") == []
    assert proposed == [], "the proposer ran on a clock the cycle no longer had"
    assert result.candidates == 0
    assert any("before the entry stage" in e for e in _records(result)), (
        result.errors)


def test_a_standing_sell_was_armed_after_an_entry_on_a_stale_clock(
        ladder):  # noqa: F811
    """V34. The entry is sent and fills; the machine falls asleep before the
    stage that arms it. The boundary before arming is what keeps the arming
    from starting -- nothing is read from the venue for it, nothing placed."""
    q = quote(bid=1.39, ask=1.41, last=1.40)
    host = FakeHost(NOW)
    venue = ClockedVenue(host, clock=NOW)
    venue.sleep_in = "submit"

    def propose(snap, clusters, result):
        return [OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                            limit_price=1.41, submitted_at=NOW,
                            profit_target=q.round_trip_friction() * 10,
                            quote_age_s=60.0, underlying_age_s=5.0)]

    eng = _engine(ladder, host, venue, Portfolio(starting_cash=5000.0),
                  marks={q.occ_symbol: 1.40}, propose=propose,
                  snapshot=snapshot_at(NOW, q))
    counts = _count_calls(eng, "_arm_protection")
    eng.begin_cycle(NOW)

    result = eng.tick(NOW)

    assert result.orders, f"the premise: the entry was sent: {result.errors}"
    assert counts["_arm_protection"] == 0, (
        "the standing sell was armed on a clock the cycle no longer had")
    assert _kinds(venue, "read") == [] and _kinds(venue, "protect") == [], (
        f"the venue was asked about, or given, a standing sell: {venue.log}")
    assert any("before its standing sell" in e for e in _records(result)), (
        result.errors)


# ============================================================ counter-cases
def test_an_awake_cycle_still_ratchets_and_arms_its_standing_sells(ladder):  # noqa: F811
    """The gates refuse a send on a clock the cycle no longer has and nothing
    else: with both clocks running, the ratchet goes and the entry is armed."""
    q = _held_quote()
    host = FakeHost(NOW)
    venue = ClockedVenue(host, clock=NOW, resting=resting_at(q, 0.40))
    calls: list = []

    def awake_fallback(missing):
        calls.append(missing)
        host.run(8.0)                      # a slow call, with the machine up
        return {occ: q for occ in missing}

    eng = _engine(ladder, host, venue, book(q), marks={q.occ_symbol: 1.50},
                  held_quotes=awake_fallback)
    eng.begin_cycle(NOW)
    result = eng.tick(NOW)

    assert len(_kinds(venue, "reprice")) == 1, venue.log
    assert not _records(result), result.errors
    assert not any(e.startswith("stale_clock:") for e in result.errors)


def test_the_standing_sell_gates_do_not_apply_to_a_stage_driven_directly(
        ladder):  # noqa: F811
    """A stage called by a test or a tool with a clock of its own is not part of
    the cycle the stopwatch measures, and is cleared as it was before the guard
    existed: ``_clear_to_send(now)`` with a different ``now`` is None."""
    q = _held_quote()
    host = FakeHost(NOW)
    venue = ClockedVenue(host, clock=NOW, resting=resting_at(q, 0.40))
    eng = _engine(ladder, host, venue, book(q), marks={q.occ_symbol: 1.50},
                  snapshot=snapshot_at(NOW, q))
    eng.begin_cycle(NOW)
    eng.tick(NOW)
    host.sleep(NAP_S, awake_s=AWAKE_S)       # the tick's stopwatch now reads asleep

    assert eng._clear_to_send(NOW) is not None, "the premise: that cycle slept"
    other = dt.datetime(2026, 9, 9, 11, 0, tzinfo=ET)
    assert eng._clear_to_send(other) is None, (
        "a stage driven with a clock of its own was refused on another's sleep")
