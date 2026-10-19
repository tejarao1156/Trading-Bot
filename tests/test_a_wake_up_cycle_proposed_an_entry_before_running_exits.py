"""CADENCE-GUARD: the cycle after a sleep must run the exit and must not open.

**The mistake.** The host slept for an hour. The first cycle after the wake holds
a book, marks and a list of venue orders from before the sleep, and the bot's own
reading of "how long has this lot been held" has jumped by an hour. If that cycle
proposes an entry it is deciding to put new money at risk on the first minute
after a machine that was not running came back, in a 45-second dark wake that may
close again before the order is acknowledged. Three of the six lost sessions
opened a position minutes before the host went dark (6 Oct 09:45, 9 Oct 10:23 and
11:14).

**What the engine already did, and what is added.** The order inside
``Engine.tick`` is: ingest a fresh book -> the capability ladder -> reconcile with
the venue -> exits -> entries (the proposer is not reached unless the ladder may
open). ``test_the_wake_up_cycle_runs_in_the_order_the_guard_relies_on`` pins that
order from the source, so a proof that depends on it fails the build when it moves.
The guard adds one input to the ladder -- the ``host_cadence`` row -- and nothing
else: on the cycle that closes a gap of two cadences or more the row reads dead,
the ladder reads L2 (manage and exit only), the exit runs (``may_close``), and the
proposer is never called. Entries come back through the ladder's own
two-confirmation upgrade, not through a rule of the guard's.

Nothing here touches a venue; the clocks are a fake pair a test puts to sleep.
"""
import ast
import pathlib

from tbot.ops.health import Level
from tests._cadence_support import NOON, Rig

ENGINE = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "engine.py"


def _hour_asleep(rig: Rig) -> None:
    rig.host.sleep(3600.0, awake_s=1.0)          # the lid closes, then a dark wake


def test_a_wake_up_cycle_proposed_an_entry_before_running_exits():
    """12:00 is an ordinary cycle (the lot is an hour old, nothing is due). The host
    sleeps an hour. The 13:00 cycle has the time exit due and a candidate waiting:
    it must send the exit, never reach the proposer, and read L2."""
    rig = Rig(NOON, guard=True, hours_held=1.0)
    first = rig.cycle(offer=False)
    assert rig.sent() == [] and first.level is Level.L4_FULL, (
        "the premise: nothing is due and the ordinary cycle is untouched",
        rig.sent(), first.level, first.errors)
    proposed_before = rig.proposed

    _hour_asleep(rig)
    wake = rig.cycle(offer=True)                 # a candidate is waiting

    sides = [side for side, *_ in rig.sent()]
    assert sides == ["sell"], (
        "the wake-up cycle must send the exit and nothing else: " f"{rig.sent()}")
    assert rig.proposed == proposed_before, (
        "the proposer was reached on the cycle that closed a one-hour gap")
    assert wake.level is Level.L2_DEFENSIVE, wake.level
    why = rig.engine.ladder.describe()
    assert "host_cadence" in why, f"the ladder does not name the cause: {why!r}"
    assert wake.exits, "the exit did not run"


def test_entries_come_back_through_the_ladder_not_through_a_rule_of_the_guard():
    """The ladder's own upgrade: two on-time cycles confirm L4. The cycle after the
    wake is still held down; the one after that may open."""
    rig = Rig(NOON, guard=True, hours_held=1.0)
    rig.cycle(offer=False)
    _hour_asleep(rig)
    rig.cycle(offer=True)                        # the wake: L2, exit sent
    sent_at_wake = len(rig.venue.sent)

    rig.host.run(60.0)
    one = rig.cycle()
    assert one.level is Level.L2_DEFENSIVE and len(rig.venue.sent) == sent_at_wake, (
        "an entry went out one on-time cycle after the wake", one.level, rig.sent())

    rig.host.run(60.0)
    two = rig.cycle()
    assert two.level is Level.L4_FULL, two.level
    assert [s for s, *_ in rig.sent()][-1] == "buy", (
        "entries never resumed: the guard has become a permanent halt", rig.sent())


def test_a_wake_up_cycle_still_exits_with_the_guard_off_and_also_opens():
    """The control. Without the guard the same cycle sends the exit AND the entry,
    which is why the first test is a test of the guard and not of the harness."""
    rig = Rig(NOON, guard=False, hours_held=1.0)
    rig.cycle(offer=False)
    _hour_asleep(rig)
    rig.cycle(offer=True)
    assert [s for s, *_ in rig.sent()] == ["sell", "buy"], rig.sent()


def test_the_wake_up_cycle_runs_in_the_order_the_guard_relies_on():
    """``Engine.tick``: fetch a fresh book, evaluate the ladder, run the exits, and only
    then reach the proposer -- by position in the source, so a reordering that put
    the proposer ahead of the ladder, or the exits behind it, fails here and not in
    a live session. The claim "an entry cannot be proposed off a book older than the
    freshness rules already allow" rests on this order plus ``may_open``."""
    tree = ast.parse(ENGINE.read_text())
    tick = next(n for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "Engine"
                for n in c.body if isinstance(n, ast.FunctionDef) and n.name == "tick")

    def first_line(attr: str) -> int:
        lines = [n.lineno for n in ast.walk(tick)
                 if isinstance(n, ast.Attribute) and n.attr == attr]
        assert lines, f"Engine.tick no longer refers to {attr}"
        return min(lines)

    fetch, ladder, exits, propose = (first_line("fetch_chain"),
                                     first_line("evaluate"),
                                     first_line("_run_exits"),
                                     first_line("propose"))
    assert fetch < ladder < exits < propose, (
        "Engine.tick no longer runs ingest -> ladder -> exits -> proposer",
        dict(fetch=fetch, ladder=ladder, exits=exits, propose=propose))
    gate = [n for n in ast.walk(tick) if isinstance(n, ast.Attribute) and n.attr == "may_open"]
    assert gate, "Engine.tick no longer consults the ladder's may_open before proposing"
    assert min(g.lineno for g in gate) < propose


def test_the_cycle_after_a_sixty_second_gap_is_not_held_down():
    """A healthy cadence (60, 61 and 72 s gaps, the measured worst) never reads
    anything but L4, and the proposer runs every cycle."""
    rig = Rig(NOON, guard=True, hours_held=1.0)
    for step in (None, 60.0, 61.0, 72.0, 60.0):
        if step is not None:
            rig.host.run(step)
        result = rig.cycle()
        assert result.level is Level.L4_FULL, (step, result.level)
    assert rig.proposed == 5
    assert rig.monitor.snapshot().last_gap is None
    assert rig.monitor.th.late_after_s > 72.0
