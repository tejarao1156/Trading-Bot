"""Six sells that never reached a venue graded 43% of a path's record.

WHAT HAPPENED. Yesterday 18:16 ET a launchd plist edit removed
``TBOT_PROTECTIVE_ORDERS_ENABLED``, and the bootout/bootstrap that applied it
also dropped ``TBOT_ALLOW_WEBULL``, which had never been in the plist. From
19:17 the process ran the in-process ``SimulatedBroker`` while the BOOK held
six calls opened at Webull. At **09:32:41 on 2026-09-22** the theta exit fired
and ``SimulatedBroker.submit`` filled all three orders instantly. The venue
never received a sell. Webull still holds the calls.

MEASURED on the live store, read-only, 2026-09-22:

    fills stamped venue=simulator on 2026-09-22            3  (qty -1, -2, -3)
    FIFO round trips they close                            6
    every one of those six: entry venue=webull, exit venue=simulator

THE CLAIM THIS FILE REFUTES. A prior audit said these were already excluded,
because `roundtrips.tier_of` returns MIXED when the halves disagree and
`LearningLoop.recorded_venues` admits only RECORDED. Both halves of that are
TRUE and the conclusion does not follow, because `calibration._classify` never
reaches the ledger tier when the LESSON carries a venue of its own::

    venue = (getattr(r, "venue", None) or "").strip().lower()
    ...
    if venue and venue not in SIMULATED_VENUES:
        return GRADED, recovered, disagreed        # <-- taken, every time
    ...
    tier = ledger_tier_of.get(r.decision_id)       # <-- never reached
    return SET_ASIDE_SPLIT_VENUE, ...

`Reflection.venue` records where the decision was FILLED AT ENTRY. All six
carry ``"webull"``, which is true of the entry and says nothing about the exit.
`recorded_venues` correctly withholds them, so ``ledger_venue`` is empty, so
the disagreement branch does not fire either -- the lesson's own venue stands
unchallenged and the trip is graded as live evidence.

MEASURED through `grade_paths` on the live record, read-only, before this fix:

    opening_drive          n=14, of which 6 are cross-venue artifacts  (43%)
    set_aside_split_venue   0    -- the bucket that exists for exactly this
    net_after_costs        -121.36, money the venue never paid

`grade_paths`'s own docstring states the invariant the code does not honour:
"A trip split across two venues is not evidence about either one and stays
unknown." It does not stay unknown. It is graded.

WHY THE EXISTING GUARD DID NOT CATCH IT.
`test_a_round_trip_split_across_two_venues_is_never_recovered` builds its
lesson with ``venue=None`` -- the one input for which `_classify` DOES consult
the ledger tier. It proves the recovery path refuses a mixed trip and says
nothing about the live shape, where the lesson carries its own venue. It is
green today and it was green through all six phantom grades.

SEVERITY, stated honestly. This is a sample-integrity defect, not a traced
money loss. `earned_confidence` returns the prior unchanged below
``MIN_INDEPENDENT = 30`` and `opening_drive` stands at n=14, so no threshold
moved today. What moved is the path 6/14 of the way toward a floor that does
gate money, on outcomes no market produced.

CLAUDE.md: "Periods when the system was degraded are excluded. An outage is
not a market condition." And: "Data provenance travels with every result and
tiers are never blended."
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning.calibration import (
    SET_ASIDE_SPLIT_VENUE,
    grade_paths,
    tier_by_path,
)
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.storage.db import connect, migrate
from tbot.storage.ledger_join import join_round_trips, tier_of
from tbot.storage.roundtrips import (
    CROSS_VENUE,
    cross_venue_note,
    is_cross_venue,
    pnl_summary,
)
from tests.test_readiness_reads_the_ledger import FEES, OCC, _fill

# The live instants, Eastern, kept as the record has them.
ENTRY_AT = dt.datetime(2026, 9, 21, 13, 49, 10, tzinfo=dt.UTC)
PHANTOM_CLOSE_AT = dt.datetime(2026, 9, 22, 13, 32, 41, tzinfo=dt.UTC)
NOW = dt.datetime(2026, 9, 22, 16, 0, tzinfo=dt.UTC)

# The first of the six, verbatim from the live store.
DID = "entry|2026-09-21|TSLA260925C00402500:buy:1|1|1.10#0"

# A SECOND contract for the sound round trips. `load_round_trips` pairs FIFO
# **per contract**, so a phantom close and an honest one on the same symbol
# cross-match: the honest buy takes the simulator's sell and the phantom buy
# takes the venue's. That is correct FIFO and a fixture that leans on it is
# not saying what it means.
OCC_SOUND = "TSLA260921P00355000"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _phantom_close(conn, did=DID, *, buy=0.86, sell=0.62, minute=0):
    """A Webull entry closed by a fill the venue never saw."""
    _fill(conn, occ=OCC, key=did, qty=1, price=buy,
          at=ENTRY_AT + dt.timedelta(minutes=minute), venue="webull")
    _fill(conn, occ=OCC, key=f"exit|{did}", qty=-1, price=sell,
          at=PHANTOM_CLOSE_AT + dt.timedelta(seconds=minute), venue="simulator")


def _honest_round_trip(conn, did, *, buy=0.82, sell=1.91, minute=0):
    """Both halves at the same real venue. The control."""
    _fill(conn, occ=OCC_SOUND, key=did, qty=1, price=buy,
          at=ENTRY_AT + dt.timedelta(minutes=minute), venue="webull")
    _fill(conn, occ=OCC_SOUND, key=f"exit|{did}", qty=-1, price=sell,
          at=ENTRY_AT + dt.timedelta(hours=1, minutes=minute), venue="webull")


def _lesson(did, *, venue="webull", path="opening_drive", realised=-24.12):
    """A resolved lesson shaped exactly as `LearningLoop.save` writes it.

    ``venue="webull"`` is the default because it is what the live file holds
    for all six: the ENTRY venue, recorded when the decision was filled.
    """
    return Reflection(
        decision_id=did, resolved_at=PHANTOM_CLOSE_AT, direction="up",
        event_class="opening_drive", sources=("chart",), venue=venue,
        outcome=Outcome(realised_pnl=realised, friction=4.0, fees=FEES * 2,
                        holding_s=85_000.0, benchmark_move=0.01),
        lesson="", carried_by=path)


def _graded(conn, rows):
    """`grade_paths` fed exactly what `LearningLoop` feeds it.

    Through the loop's own withholding step rather than around it: a guard
    proven only on a hand-built argument says nothing about whether the caller
    passes it, and this repository has five components that were built, tested
    and never called.
    """
    return grade_paths(
        LearningLoop.withhold_cross_venue(
            rows, LearningLoop.cross_venue_artifacts(conn)),
        round_trip_net=LearningLoop.round_trip_net(conn),
        venue_of=LearningLoop.recorded_venues(conn),
        ledger_tier_of=LearningLoop.ledger_tiers(conn),
    )


# =========================================================================
# THE DEFECT ITSELF. This is the anchor: it fails on HEAD with n == 1.
# =========================================================================
def test_a_phantom_close_at_the_simulator_graded_a_webull_entry(ledger):
    """The whole bug in one assertion, at the live shape.

    Entry at Webull, exit at the simulator, and the lesson carrying the entry
    venue because that is what the writer had when the decision was filled.
    Before this fix `grade_paths` returned ``opening_drive n=1`` for it.
    """
    _phantom_close(ledger)
    trip = join_round_trips(ledger).by_decision[DID]
    assert tier_of(trip) == "mixed", "the ledger does tier it correctly"
    assert LearningLoop.recorded_venues(ledger) == {}, (
        "and `recorded_venues` does withhold it -- both halves of the prior "
        "audit's claim are true")

    graded = _graded(ledger, [_lesson(DID, venue="webull")])
    assert graded == {}, (
        "a sell the venue never received is not an outcome, and the lesson's "
        "own venue describes the ENTRY only")


def test_the_reason_a_cross_venue_trip_is_held_out_is_named_not_incidental(
        ledger):
    """It lands in the bucket built for it, instead of vanishing.

    Dropping the six would have been silent. `set_aside_split_venue` exists,
    is rendered per path, and read 0 through every one of the phantom grades.
    """
    _phantom_close(ledger)
    buckets = tier_by_path(
        LearningLoop.withhold_cross_venue(
            [_lesson(DID, venue="webull")],
            LearningLoop.cross_venue_artifacts(ledger)),
        venue_of=LearningLoop.recorded_venues(ledger),
        ledger_tier_of=LearningLoop.ledger_tiers(ledger),
    )
    assert buckets["opening_drive"][SET_ASIDE_SPLIT_VENUE] == 1
    assert buckets["opening_drive"]["graded"] == []


def test_an_honest_round_trip_is_not_withheld_by_the_cross_venue_guard(ledger):
    """The guard must not cost real evidence.

    A one-venue trip with the same shape keeps grading. Without this the fix
    could silently empty the learner and every assertion above would still
    pass.
    """
    did = "entry|2026-09-18|TSLA260921P00355000:buy:1|1|0.93#0"
    _honest_round_trip(ledger, did)
    graded = _graded(ledger, [_lesson(did, venue="webull", realised=108.92)])
    assert graded["opening_drive"]["n"] == 1
    assert graded["opening_drive"][SET_ASIDE_SPLIT_VENUE] == 0


def test_a_lesson_whose_venue_the_ledger_cannot_check_is_still_graded(ledger):
    """The withholding is keyed on the LEDGER, never on the lesson's venue.

    A decision with no round trip in the ledger at all is not a cross-venue
    artifact, and must not be swept out by a guard aimed at one. Without this
    the fix would quietly widen into "distrust every lesson venue".
    """
    did = "entry|2026-09-09|TSLA260911C00382500:buy:1|1|2.83#0"
    graded = _graded(ledger, [_lesson(did, venue="webull")])
    assert graded["opening_drive"]["n"] == 1, (
        "no round trip is not the same finding as a cross-venue one")


# =========================================================================
# The named definition, and its one home.
# =========================================================================
def test_the_cross_venue_artifact_has_one_definition(ledger):
    """`is_cross_venue` is the rule; nothing else re-spells it.

    `RoundTrip.venue` renders a mismatch as ``"webull->simulator"``. A caller
    matching that string would be a second place the rule lives, and the two
    would drift -- the defect `SIMULATED_VENUES` was created to end.
    """
    _phantom_close(ledger)
    trip = join_round_trips(ledger).by_decision[DID]
    assert is_cross_venue(trip) is True
    assert trip.venue == "webull->simulator"
    note = cross_venue_note(trip)
    assert note is not None
    # The sentence names BOTH halves. Naming one would be a false statement
    # about the other.
    assert "webull" in note and "simulator" in note


def test_a_one_venue_round_trip_is_not_a_cross_venue_artifact(ledger):
    """The predicate says no when it should. Otherwise it excludes everything."""
    did = "entry|2026-09-18|TSLA260921P00355000:buy:1|1|0.93#0"
    _honest_round_trip(ledger, did)
    trip = join_round_trips(ledger).by_decision[did]
    assert is_cross_venue(trip) is False
    assert cross_venue_note(trip) is None


def test_a_half_with_no_venue_is_unknown_and_never_a_cross_venue_artifact(
        ledger):
    """Unknown is not the favourable value and it is not this finding either.

    A ledger row written before the `venue` column existed carries `None`.
    That is UNKNOWN, which has its own tier and its own reason; calling it a
    cross-venue artifact would invent a venue disagreement nobody observed.
    """
    did = "entry|2026-09-08|TSLA260911C00380000:buy:1|1|2.00#0"
    _fill(ledger, occ=OCC, key=did, qty=1, price=1.0, at=ENTRY_AT, venue=None)
    _fill(ledger, occ=OCC, key=f"exit|{did}", qty=-1, price=1.2,
          at=ENTRY_AT + dt.timedelta(hours=1), venue="webull")
    trip = join_round_trips(ledger).by_decision[did]
    assert tier_of(trip) == "unknown"
    assert is_cross_venue(trip) is False
    assert cross_venue_note(trip) is None
    assert LearningLoop.cross_venue_artifacts(ledger) == {}


# =========================================================================
# Legible where the record is READ, not only where it is computed.
# =========================================================================
def test_the_money_panel_says_why_the_mixed_tier_is_held_apart(ledger):
    """`/api/pnl` serves `pnl_summary` verbatim, so the reason reaches a page.

    `held_apart` already named WHICH tier. It never said why, and a tier name
    is not a reason -- an operator reading "mixed" has to go and find out that
    it means a fill their venue never made.
    """
    _phantom_close(ledger)
    _honest_round_trip(ledger, "entry|2026-09-18|X:buy:1|1|0.93#0", minute=5)
    from tbot.storage.roundtrips import load_round_trips
    trips, _ = load_round_trips(ledger)
    out = pnl_summary(trips, now=NOW)

    assert "mixed" in out["all_time"]["held_apart"]
    row = next(t for t in out["all_time"]["tiers"] if t["tier"] == "mixed")
    assert row["artifact"] == CROSS_VENUE
    assert row["why_held_apart"], "a tier name is not a reason"
    assert "webull->simulator" in row["venues"]

    # And the tier that IS the headline is not accused of anything.
    head = next(t for t in out["all_time"]["tiers"] if t["tier"] == "recorded")
    assert head["artifact"] is None
    assert head["why_held_apart"] is None


def test_the_trade_row_carries_the_artifact_so_a_reader_sees_it(ledger):
    """`/api/trades` renders `as_row`. The row is where a human looks first."""
    _phantom_close(ledger)
    from tbot.storage.roundtrips import load_round_trips
    trips, _ = load_round_trips(ledger)
    row = trips[0].as_row()
    assert row["venue"] == "webull->simulator"
    assert row["artifact"] == CROSS_VENUE
    assert row["why_held_apart"]


# =========================================================================
# The loop is the caller. A definition nothing calls is not a guard.
# =========================================================================
def test_the_cross_venue_artifacts_reader_finds_every_one_and_nothing_else(
        ledger):
    """`LearningLoop.cross_venue_artifacts` is what the calibrator is handed."""
    _phantom_close(ledger, DID)
    _phantom_close(ledger, DID + "b", minute=1)
    _honest_round_trip(ledger, "entry|2026-09-18|Y:buy:1|1|0.93#0", minute=7)

    found = LearningLoop.cross_venue_artifacts(ledger)
    assert set(found) == {DID, DID + "b"}
    assert all(v for v in found.values()), "each one carries its own reason"


def test_no_ledger_is_not_the_claim_that_nothing_is_cross_venue():
    """`None`, never `{}`. Unknown is not zero.

    `{}` would say "the ledger holds no cross-venue trip", and no ledger says
    nothing at all. The same convention as `recorded_venues` beside it.
    """
    assert LearningLoop.cross_venue_artifacts(None) is None


def test_recalibrate_does_not_grade_a_phantom_close(ledger, tmp_path):
    """End to end, through the method `app.py` actually calls.

    A guard proven only at `grade_paths` would not prove the loop passes it.
    """
    _phantom_close(ledger)
    loop = LearningLoop(path=tmp_path / "lessons.json", conn=ledger)
    loop.reflections.resolved.append(_lesson(DID, venue="webull"))
    cal = loop.recalibrate(
        NOW, band_floors={}, source_weights={}, class_direction={},
        conn=ledger)
    assert cal is not None
    assert cal.path_performance == {}, (
        "the only lesson is a phantom close, so no path has a record")


def test_restate_path_performance_does_not_restate_from_a_phantom_close(
        ledger, tmp_path):
    """The record AT REST is corrected by the same rule as the live one.

    `restate_path_performance` runs from `load`, on every boot, and writes
    `net_after_costs` into the primary learning store. It measures through
    `grade_paths` -- so without the guard it would stamp the simulator's
    money into `lessons.json` and keep it there across restarts.
    """
    _phantom_close(ledger)
    loop = LearningLoop(path=tmp_path / "lessons.json", conn=ledger)
    loop.reflections.resolved.append(_lesson(DID, venue="webull"))
    from tbot.learning.calibration import Calibration
    loop.calibration = Calibration(
        band_floors={}, source_weights={}, class_direction={},
        observations=1, updated_at=NOW.isoformat())
    loop.calibration.path_performance["opening_drive"] = {
        "n": 4, "wins": 2, "net_after_costs": 12.0, "net_source": "ledger"}

    report = loop.restate_path_performance(ledger, now=NOW)
    assert report["restated"] == [], (
        "a phantom close must never restate a stored figure")
    assert loop.calibration.path_performance["opening_drive"][
        "net_after_costs"] == 12.0


def test_repair_from_ledger_never_reprices_a_lesson_from_a_phantom_close(
        ledger, tmp_path):
    """The operator repair script writes the lessons file. Same rule.

    `repair_from_ledger` rewrites `realised_pnl` and `fees` on a resolved
    lesson from its round trip. For the six, that round trip's exit price is
    the simulator's, so an `--apply` run would import an invented sale price
    into the primary learning store as though the venue had paid it.
    """
    _phantom_close(ledger)
    loop = LearningLoop(path=tmp_path / "lessons.json", conn=ledger)
    loop.reflections.resolved.append(_lesson(DID, venue="webull", realised=0.0))

    report = loop.repair_from_ledger(ledger, apply=True)
    assert report["changed"] == []
    assert [r["decision_id"] for r in report["cross_venue"]] == [DID]
    assert loop.reflections.resolved[0].outcome.realised_pnl == 0.0, (
        "the lesson is left exactly as it was")
