"""OPS-D1: a cycle that slept in the middle of itself kept its clock and sent.

**What happened.** Tuesday 6 Oct 2026. A cycle began at 15:47:02 ET, the Mac
went to sleep two seconds later and woke at 15:59:51. The cycle carried on from
where it had stopped, still holding the clock it began with: its session-end
rule read "13 min to close", an order was placed at about 16:00:06, after the
bell, and the venue answered 417 "Order not present". The order's fate was never
established and the position was carried overnight (-$52.12). An earlier cycle
that day had already sent an exit priced off a book 31 minutes old.

**Why nothing noticed.** Every time budget in the process -- the 30 s cycle
deadline, the 15 s ingest budget, the 300 s watchdog -- is on ``time.monotonic``,
which on macOS does not advance while the machine sleeps. A 13-minute sleep is
zero seconds long to all of them.

**What these tests pin.** A cycle whose wall clock advanced more than the limit
(20 s) beyond its monotonic clock sends *nothing*: no entry, no exit, no cancel.
The refusal is made before the order, at every point an order could be sent, and
the next cycle starts on a fresh clock and reconciles before it decides.

Nothing here touches a venue; the clocks are a fake pair a test puts to sleep.
"""
import datetime as dt

from tbot.ops.health import Level
from tests._host_sleep_support import (
    HELD,
    INCIDENT_START,
    MIDDAY,
    FakeHost,
    SpyVenue,
    an_entry,
    build_engine,
    candidate_quote,
    held_quote,
    snapshot_at,
)

SLEPT_S = 13 * 60.0           # the lid closed for thirteen minutes
AWAKE_S = 2.0                 # and the process saw two seconds of it


def _sleeping_chain(host: FakeHost, snapshot_for, seconds: float = SLEPT_S):
    """A chain fetch that the machine falls asleep inside."""
    def fetch(now):
        host.sleep(seconds, awake_s=AWAKE_S)
        return snapshot_for(now)
    return fetch


# ---------------------------------------------------------- the incident
def test_a_cycle_that_straddled_a_sleep_sends_no_order():
    """The 6 Oct cycle, in a fake host: SESSION_END is due, the machine sleeps
    in the ingest, and on waking the cycle must send nothing at all.

    Run with the defect reinstated (``_stale_cycle`` and ``_clear_to_send``
    returning "fine") the exit goes out here, priced off the book it fetched
    before waking and stamped with the clock it fell asleep on.
    """
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(
        host, venue, at=INCIDENT_START,
        fetch_chain=_sleeping_chain(
            host, lambda now: snapshot_at(now, held_quote())))
    engine.reconciled = True            # not the first cycle of the process

    result = engine.tick(INCIDENT_START)

    assert venue.sent == [], f"an order was sent on a stale clock: {venue.sent}"
    assert venue.cancelled == []
    assert result.orders == []
    assert engine.portfolio.open_positions, "the position is still held"
    assert venue.log == [], (
        "a cycle that slept asked the venue nothing at all, not even to "
        f"reconcile on a clock it no longer trusts: {venue.log}")

    notes = [e for e in result.errors if e.startswith("host_sleep_gap:")]
    assert len(notes) == 1, result.errors
    assert f"slept {SLEPT_S - AWAKE_S:.0f}s" in notes[0], notes[0]
    assert "nothing was sent" in notes[0]


def test_a_cycle_that_straddled_a_sleep_opens_nothing_either():
    """The entry half: the same sleep at midday with a buy candidate waiting."""
    host = FakeHost(MIDDAY)
    venue = SpyVenue(clock=MIDDAY)
    engine = build_engine(
        host, venue, at=MIDDAY, propose=lambda *_: [an_entry(MIDDAY)],
        fetch_chain=_sleeping_chain(
            host, lambda now: snapshot_at(now, held_quote())))
    engine.reconciled = True

    result = engine.tick(MIDDAY)

    assert venue.sent == [], f"a position was opened on a stale clock: {venue.sent}"
    assert result.orders == []
    assert result.candidates == 0, "the proposer must not run on a stale cycle"
    assert venue.log == []


def test_a_sleep_after_the_last_stage_boundary_still_sends_no_exit():
    """The send-side half. Every stage boundary has been passed; the machine
    sleeps in the instant between the decision and the order.

    This is the case a checkpoint at the top of a stage cannot see, and the
    reason the refusal also lives immediately before the send: the exit has
    been decided, priced and offered a budget, and is stopped on the way out.
    """
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    venue.before_send = lambda: host.sleep(SLEPT_S, awake_s=AWAKE_S)
    engine = build_engine(host, venue, at=INCIDENT_START)
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert venue.sent == [], f"the exit went out on a stale clock: {venue.sent}"
    assert engine.portfolio.open_positions
    assert any("immediately before an order was sent" in e
               for e in result.errors), result.errors
    assert any(e.startswith("host_sleep_gap:") for e in result.errors)
    assert engine.reconciled is False, "the next cycle must reconcile first"


def test_a_sleep_after_the_last_stage_boundary_still_opens_nothing():
    """The same send-side refusal on the entry path: the candidate has been
    proposed, gated by every risk rule and keyed, and the machine sleeps before
    the order. It is refused, and the book is not touched."""
    host = FakeHost(MIDDAY)
    venue = SpyVenue(clock=MIDDAY)
    venue.before_send = lambda: host.sleep(SLEPT_S, awake_s=AWAKE_S)
    engine = build_engine(host, venue, at=MIDDAY,
                          propose=lambda *_: [an_entry(MIDDAY)])
    engine.reconciled = True

    result = engine.tick(MIDDAY)

    assert result.candidates == 1, "the premise: the desk reached the send"
    assert venue.sent == [], f"a position was opened on a stale clock: {venue.sent}"
    assert result.orders == []
    assert len(engine.portfolio.open_positions) == 1, "only the one already held"
    assert any(e.startswith("host_sleep_gap:") for e in result.errors)
    assert len([e for e in result.errors if "host_sleep_gap" in e]) == 1, (
        f"the one refusal was recorded more than once: {result.errors}")
    assert engine.reconciled is False


def _asleep_inside_the_exit_stage(host, venue):
    """A held-quote fallback the machine falls asleep inside: it is called from
    the exit stage, after the reconcile and after every stage boundary, and
    before the interlock that cancels a standing sell and the send."""
    def held_quotes(missing):
        if "reconcile" in venue.log:
            host.sleep(SLEPT_S, awake_s=AWAKE_S)
        return {occ: held_quote() for occ in missing}
    return held_quotes


def test_a_sleep_before_the_standing_sell_interlock_cancels_and_sends_nothing():
    """The exit has been decided and the machine sleeps before the interlock
    that would take a standing sell off the lot. Nothing is cancelled and
    nothing is sent, and the line says it was the clock, not a standing sell."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(
        host, venue, at=INCIDENT_START,
        held_quotes=_asleep_inside_the_exit_stage(host, venue),
        fetch_chain=lambda now: snapshot_at(now, candidate_quote()))
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert venue.sent == [] and venue.cancelled == []
    assert "budget" not in venue.log[venue.log.index("reconcile"):], (
        "the exit went on to be offered a budget for a send after the sleep: "
        f"{venue.log}")
    assert any("host_sleep_gap" in line and "submit failed" not in line
               for line in result.exits), result.exits
    assert HELD not in engine._deferred_exit_cycles


def test_repeated_refusals_by_the_guard_never_read_as_a_standing_sell_that_stuck():
    """``EXIT NOT SENT: ... could not be confirmed withdrawn`` is a finding
    about a protective order the venue would not cancel. A run of cycles the
    machine slept through is not that, however long the run."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(
        host, venue, at=INCIDENT_START,
        held_quotes=_asleep_inside_the_exit_stage(host, venue),
        fetch_chain=lambda now: snapshot_at(now, candidate_quote()))
    engine.reconciled = True

    for n in range(6):
        at = INCIDENT_START + dt.timedelta(minutes=n)
        engine.begin_cycle(at)
        result = engine.tick(at)
        assert not any("EXIT NOT SENT" in e for e in result.errors), (
            n, result.errors)

    assert venue.sent == []
    assert HELD not in engine._deferred_exit_cycles
    assert HELD not in engine._unsent_exit_cycles


def test_an_exit_the_guard_refused_does_not_count_as_an_exit_of_unknown_outcome():
    """Nothing was sent, so nothing is unknown, and the next flatten must not
    wait on a question about an order that does not exist.

    ``_run_exits`` marks a contract whose submit raised, and a marked contract
    is not sold again until the venue's open orders have been read and show
    nothing resting. For a refusal made before the send that is a cycle's delay
    on a flatten, and longer when the read fails.
    """
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    venue.before_send = lambda: host.sleep(SLEPT_S, awake_s=AWAKE_S)
    engine = build_engine(host, venue, at=INCIDENT_START)
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert venue.sent == []
    assert HELD not in engine._exit_outcome_unknown, (
        "an exit that was never sent was marked as one whose outcome is unknown")
    assert HELD not in engine._unsent_exit_cycles
    assert not any("EXIT NOT SENT" in e for e in result.errors), result.errors


# -------------------------------------------- the next cycle starts fresh
def test_the_cycle_after_a_straddle_reconciles_before_it_decides_and_then_sends():
    """Recovery is the existing path: a fresh clock from the loop, the venue
    asked what exists, and only then the decision -- here the flatten that the
    straddled cycle refused to send, now priced and timed on the present."""
    nap = 4 * 60.0                      # woke at 15:51, nine minutes to the bell
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(
        host, venue, at=INCIDENT_START,
        fetch_chain=_sleeping_chain(
            host, lambda now: snapshot_at(now, held_quote()), seconds=nap))
    engine.reconciled = True
    engine.tick(INCIDENT_START)
    assert venue.sent == [] and engine.reconciled is False

    # The loop's next cycle: a new clock, made after the machine woke.
    woke = INCIDENT_START + dt.timedelta(seconds=nap + 2.0)
    host.run(5.0)
    engine.fetch_chain = lambda now: snapshot_at(now, held_quote())
    engine.begin_cycle(woke)
    result = engine.tick(woke)

    calls = [k for k in venue.log if k != "budget"]
    assert calls == ["reconcile", "submit"], (
        f"the fresh cycle did not ask the venue what exists before it "
        f"decided: {venue.log}")
    assert len(venue.sent) == 1, "the flatten the stale cycle refused is sent now"
    assert not engine.portfolio.open_positions
    assert engine.reconciled is True
    assert not any(e.startswith("host_sleep_gap:") for e in result.errors), (
        "the sleep was reported on the cycle that slept, and only there")


def test_a_straddled_cycle_is_recorded_at_the_halted_level():
    """The record of a cycle in which nothing could be sent says so in the one
    field the learning loop reads to exclude a degraded period."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(
        host, venue, at=INCIDENT_START,
        fetch_chain=_sleeping_chain(
            host, lambda now: snapshot_at(now, held_quote())))

    result = engine.tick(INCIDENT_START)

    assert result.level is Level.L0_HALTED
