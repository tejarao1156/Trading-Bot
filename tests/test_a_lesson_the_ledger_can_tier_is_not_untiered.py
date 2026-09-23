"""46% of the evidence never reached the learner, and the ledger knew why.

`calibrate` grades each evidence path on one tier only, and reads that tier
from `Reflection.venue`. That field was added on 2026-09-17 and the RESOLVED
payload learned to persist it a day later, so every lesson written before then
carries `None` -- and `None` was read as "untiered forever".

MEASURED on the live store, read-only 2026-09-20:

    round trips in the fill ledger                          13
    resolved lessons joining one of them                    13
    lessons carrying venue=None                              6
    graded outcomes reaching a path's record                 7   (46% lost)

The six break into two groups that must never be treated alike:

    1  CORRECTLY EXCLUDED -- 2026-09-14, tier `simulated`. A venue that was
       its own counterparty is not evidence about live money.
    5  SILENTLY DROPPED   -- tier `recorded`, venue `webull` in the ledger.
       Unknown only in `lessons.json`; the authoritative record had it all
       along.

Three lessons more are set aside and stay set aside: 2026-09-09, 09-10 and
09-11 have no round trip in the ledger at all, so neither their venue nor
their money can be established, and inventing either is the failure this file
exists to stop.

With the ledger consulted, measured through `LearningLoop.recalibrate` on a
byte-identical copy of the live record:

    graded outcomes reaching a path      7 -> 12   of 13 round trips
    opening_drive                     n=3 -> n=8, wins 1 -> 2
    opening_drive net_after_costs   -56.24 -> -59.64  (source: ledger)
    mean_reversion                          n=4, net 228.67 (unchanged)
    set_aside_untiered                   9 -> 4
    venue_recovered                      0 -> 5     venue_disagreed 0

Every test here is named after the specific way that goes wrong.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning.calibration import calibrate, grade_paths
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.storage.db import connect, migrate
from tbot.storage.ledger_join import join_round_trips, tier_of
from tests.test_readiness_reads_the_ledger import FEES, OCC, _fill

NOW = dt.datetime(2026, 9, 18, 20, 0, tzinfo=dt.UTC)
BASE = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _round_trip(conn, did, *, entry_venue="webull", exit_venue=None,
                buy=1.96, sell=2.75, minute=0):
    """One buy matched to one sell, filed under `did`."""
    _fill(conn, occ=OCC, key=did, qty=1, price=buy,
          at=BASE + dt.timedelta(minutes=minute), venue=entry_venue)
    _fill(conn, occ=OCC, key=f"exit|{did}", qty=-1, price=sell,
          at=BASE + dt.timedelta(hours=1, minutes=minute),
          venue=exit_venue or entry_venue)


def _lesson(did, *, venue=None, path="opening_drive", realised=79.0):
    """A resolved lesson shaped as `LearningLoop.save` writes it."""
    return Reflection(
        decision_id=did, resolved_at=NOW, direction="up",
        event_class="opening_drive", sources=("chart",), venue=venue,
        outcome=Outcome(realised_pnl=realised, friction=4.0, fees=FEES * 2,
                        holding_s=3600.0, benchmark_move=0.01),
        lesson="", carried_by=path)


# --------------------------------------------------------------------------
def test_a_lesson_the_ledger_can_tier_is_not_set_aside_as_untiered(ledger):
    """The five that were dropped: venue=None in the file, `webull` in fills.

    This is 5 of the 6 missing round trips, and the only reason they were
    missing is that the store consulted was the one that did not know.
    """
    did = "entry|2026-09-15|TSLA260916C00372500:buy:1|1|0.97#0"
    _round_trip(ledger, did)
    rows = [_lesson(did, venue=None)]

    # Before: the venue is unknown to `lessons.json`, so the lesson teaches
    # nothing and no path exists at all.
    before = grade_paths(rows, round_trip_net=None, venue_of=None)
    assert before == {}, "a lesson with no venue must be set aside"

    venues = LearningLoop.recorded_venues(ledger)
    assert venues == {did: "webull"}

    after = grade_paths(rows, round_trip_net=None, venue_of=venues,
                        ledger_tier_of=LearningLoop.ledger_tiers(ledger))
    assert after["opening_drive"]["n"] == 1
    assert after["opening_drive"]["set_aside"] == 0
    # Provenance travels: a reader can tell a path graded on what was written
    # from one graded on what was recovered.
    assert after["opening_drive"]["venue_recovered"] == 1
    assert after["opening_drive"]["venue_disagreed"] == 0


def test_a_simulated_round_trip_is_never_recovered_into_the_learning_record(
        ledger):
    """The 1 of the 6 that must stay out. Tiers are never blended.

    A venue that was its own counterparty is not evidence about live money:
    measured 2026-09-17, the drive read 2 wins from 6 and BOTH wins came
    before the Webull cutover -- at the real venue it was 0 from 3.
    """
    did = "entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0"
    _round_trip(ledger, did, entry_venue="simulator")

    trip = join_round_trips(ledger).by_decision[did]
    assert tier_of(trip) == "simulated"
    assert LearningLoop.recorded_venues(ledger) == {}, (
        "a simulated venue must never be handed back as a tier")

    rows = [_lesson(did, venue=None)]
    graded = grade_paths(rows, round_trip_net=None,
                         venue_of=LearningLoop.recorded_venues(ledger))
    assert graded == {}


def test_a_round_trip_split_across_two_venues_is_never_recovered(ledger):
    """Bought at one venue, sold at another: evidence about neither.

    `RoundTrip.venue` renders this as `"simulator->webull"`, which is not a
    venue name -- and is not in `SIMULATED_VENUES` either, so a filter that
    merely checked the string would have admitted it as though it were real.
    """
    did = "entry|2026-09-16|TSLA260921C00380000:buy:1|1|1.50#0"
    _round_trip(ledger, did, entry_venue="simulator", exit_venue="webull")

    trip = join_round_trips(ledger).by_decision[did]
    assert tier_of(trip) == "mixed"
    assert "->" in str(trip.venue)
    assert LearningLoop.recorded_venues(ledger) == {}

    graded = grade_paths([_lesson(did, venue=None)], round_trip_net=None,
                         venue_of=LearningLoop.recorded_venues(ledger))
    assert graded == {}


def test_the_lesson_is_kept_when_the_two_stores_disagree_about_the_venue(
        ledger):
    """A contradiction is a finding, not something to resolve silently.

    Recovery fills an unknown. It never overwrites a venue the lesson already
    records, because two stores disagreeing about where money was executed is
    exactly the kind of thing that must reach a reader.

    **Across tiers, because within one tier this test proved nothing.** Its
    first version used `alpaca` against `webull` and asserted only `n == 1`,
    `venue_disagreed == 1`, `venue_recovered == 0`. Both venues are
    `recorded`, so mutating `grade_paths` to let the LEDGER override the
    lesson -- exactly the behaviour this test's name forbids -- changed none
    of the three and the test PASSED. The direction that can actually hurt is
    a lesson recorded at a SIMULATED venue being promoted to live evidence by
    a ledger row that says otherwise: tiers are never blended, and an override
    blends them.
    """
    did = "entry|2026-09-18|TSLA260921P00355000:buy:1|1|0.93#0"
    _round_trip(ledger, did, entry_venue="webull")
    venues = LearningLoop.recorded_venues(ledger)
    assert venues == {did: "webull"}

    # The lesson says the trade was simulated. The ledger says webull. Keeping
    # the lesson means the evidence stays OUT; taking the ledger would admit a
    # simulated lesson into the live-venue record.
    graded = grade_paths([_lesson(did, venue="simulator")],
                         round_trip_net=None, venue_of=venues,
                         ledger_tier_of=LearningLoop.ledger_tiers(ledger))
    assert graded == {}, (
        "the ledger overrode a lesson's own venue and promoted a simulated "
        "trade into the live-venue record; the lesson is kept and the "
        "disagreement is counted, never resolved by preferring one store")

    # And the same-tier case, where the disagreement is recorded beside a
    # lesson that still grades.
    same_tier = grade_paths([_lesson(did, venue="alpaca")],
                            round_trip_net=None, venue_of=venues,
                            ledger_tier_of=LearningLoop.ledger_tiers(ledger))
    assert same_tier["opening_drive"]["n"] == 1
    assert same_tier["opening_drive"]["venue_disagreed"] == 1
    assert same_tier["opening_drive"]["venue_recovered"] == 0


def test_recovery_never_invents_a_venue_for_a_trip_the_ledger_does_not_have(
        ledger):
    """The other three set-aside lessons, and why they stay set aside.

    2026-09-09, 09-10 and 09-11 have no round trip in the ledger at all.
    Neither their venue nor their money can be established, so they teach
    nothing -- and that is the correct outcome, not a shortfall to be papered
    over. Missing data must never become invented data.
    """
    orphan = "entry|2026-09-09|TSLA260911C00382500:buy:1|1|2.83#0"
    assert LearningLoop.recorded_venues(ledger) == {}
    graded = grade_paths([_lesson(orphan, venue=None)], round_trip_net=None,
                         venue_of=LearningLoop.recorded_venues(ledger))
    assert graded == {}


def test_recorded_venues_reports_unknown_rather_than_empty_with_no_ledger():
    """`None` and `{}` are opposite claims and only one can ever be true.

    `{}` says "the ledger knows no venue for any decision"; `None` says
    nobody could ask. Unknown is not zero at the map level too.
    """
    assert LearningLoop.recorded_venues(None) is None


def test_calibrate_passes_the_recovered_venue_through_to_the_path_record(
        ledger):
    """End to end through the public entry point, not just the helper."""
    did = "entry|2026-09-17|TSLA260921P00347500:buy:1|1|1.09#0"
    _round_trip(ledger, did)
    cal = calibrate([_lesson(did, venue=None)], prior_band_floors={},
                    prior_source_weights={}, prior_class_direction={},
                    now=NOW, venue_of=LearningLoop.recorded_venues(ledger))
    assert cal.path_performance["opening_drive"]["n"] == 1
    assert cal.path_performance["opening_drive"]["venue_recovered"] == 1


def test_recalibrate_asks_the_ledger_for_the_venue_not_only_for_the_money(
        ledger):
    """`recalibrate` is the only caller the live loop has. It must ask both.

    `round_trip_net` was wired and `recorded_venues` was not, so the money was
    joined while the tier -- which decides whether the money is looked at at
    all -- was left at whatever `lessons.json` happened to hold.
    """
    did = "entry|2026-09-17|TSLA260921C00382500:buy:1|1|1.48#0"
    _round_trip(ledger, did)
    loop = LearningLoop(conn=ledger)
    loop.reflections.resolved.append(_lesson(did, venue=None))
    loop._entry[did] = {"at": BASE, "price": 1.48, "spot": 361.67,
                        "confidence": 0.55, "occ": OCC, "quantity": 1,
                        "friction": 4.0}

    cal = loop.recalibrate(NOW, band_floors={}, source_weights={},
                           class_direction={})
    assert cal.path_performance["opening_drive"]["n"] == 1, (
        "recalibrate must hand `calibrate` the ledger's venues")
    assert cal.path_performance["opening_drive"]["net_source"] == "ledger"


def test_build_hands_the_learning_loop_the_trade_ledger(ledger, tmp_path):
    """Built, tested and never called is not a feature.

    `LearningLoop.conn` has been a supported field since it was written and
    `recalibrate` falls back to it -- and `build()` constructed the loop
    without one, so `round_trip_net(None)` returned `None` on every live
    cycle and `recorded_venues` could not tier a single lesson. Three modules
    of ledger-join code, full docstrings, passing tests, zero callers.

    This used to be asserted on the source: every `LearningLoop(...)` call
    had to carry a keyword NAMED `conn`. That read the name and never the
    value, so `conn=None` -- the exact defect above, spelled differently --
    passed it. It now runs `build()` against a ledger holding one real round
    trip and asks the loop it built what it can read: the same connection
    the application records fills to, and through it that round trip.
    """
    did = "entry|2026-09-18|TSLA260928C00390000:buy:1|1|1.96#0"
    _round_trip(ledger, did)

    from tbot.app import build
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                 "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3")})
    try:
        loop = app.learning
        assert loop is not None, "build() no longer constructs a LearningLoop"
        assert app.conn is not None, "build() opened no trade ledger"
        assert loop.conn is app.conn, (
            "LearningLoop must be handed the trade ledger: build() gave it "
            f"{loop.conn!r}, so round_trip_net and recorded_venues both "
            "return None and the entire ledger join is a subsystem with no "
            "caller")
        assert did in join_round_trips(loop.conn).by_decision, (
            "the loop's ledger cannot see the round trip the ledger holds")
    finally:
        app.close()


# ------------------------------------------- provenance is per path or false
def test_a_paths_provenance_counters_are_its_own_and_not_the_calibrations(
        ledger):
    """`venue_recovered: 5` on a path that recovered nothing.

    `set_aside`, `recovered` and `disagreed` were totalled across ALL usable
    lessons and then stamped into EVERY per-path entry, so each row carried a
    per-path-looking provenance field that was false for that path.

    MEASURED on a copy of the live record 2026-09-20: `mean_reversion` goes
    n=4 -> n=4 -- it recovered nothing, all five recoveries were
    `opening_drive` -- and its stored row read `venue_recovered: 5`. A reader
    asking "was this path's sample recovered from the ledger or recorded in
    its own lessons?" got 5 where the answer is 0. Those rows are written to
    `lessons.json` and passed straight through to `/api/learning`.

    Here, in miniature: the drive recovers one from the ledger, the reversion
    recovers none.
    """
    recovered = "entry|2026-09-15|TSLA260916C00372500:buy:1|1|0.97#0"
    written = "entry|2026-09-16|TSLA260921C00380000:buy:1|1|1.50#0"
    _round_trip(ledger, recovered, minute=0)
    _round_trip(ledger, written, minute=5)

    graded = grade_paths(
        [_lesson(recovered, venue=None, path="opening_drive"),
         _lesson(written, venue="webull", path="mean_reversion")],
        round_trip_net=None,
        venue_of=LearningLoop.recorded_venues(ledger),
        ledger_tier_of=LearningLoop.ledger_tiers(ledger))

    assert graded["opening_drive"]["venue_recovered"] == 1
    assert graded["mean_reversion"]["venue_recovered"] == 0, (
        "a path that recovered nothing published another path's recoveries "
        "as its own provenance")
    assert graded["mean_reversion"]["set_aside"] == 0
    assert graded["opening_drive"]["set_aside"] == 0


def test_a_correctly_excluded_trip_is_not_counted_as_fills_nobody_supplied(
        ledger):
    """One counter said "correctly excluded" and "nobody supplied the fills".

    The review asked for the six missing round trips split between the two,
    with BOTH counts reported. A single `set_aside` counter incremented for
    every reason at once and only the combined figure was published, as
    `set_aside_untiered` -- a name that is wrong twice over, because it
    counted rows that ARE tiered (the simulated trip) and correctly excluded.

    MEASURED on the live record after this fix, `opening_drive`::

        set_aside              4
        set_aside_simulated    1   the 2026-09-14 trip: out for ever
        set_aside_no_fills     3   2026-09-09/10/11: the only ones anybody
                                   could ever supply
        set_aside_split_venue  0
        set_aside_unasked      0

    Before it, all four were one number and the operator could not tell how
    much of the set-aside evidence is recoverable -- which is precisely the
    decision they are being asked to make.

    It needs the ledger's TIERS as well as its venues. `recorded_venues`
    deliberately withholds simulated trips, so without `ledger_tier_of` the
    2026-09-14 simulator round trip arrives at `grade_paths` looking exactly
    like a lesson with no round trip at all.
    """
    simulated = "entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0"
    no_fills = "entry|2026-09-09|TSLA260911C00382500:buy:1|1|2.83#0"
    real = "entry|2026-09-15|TSLA260916C00372500:buy:1|1|0.97#0"
    _round_trip(ledger, simulated, entry_venue="simulator", minute=0)
    _round_trip(ledger, real, minute=5)

    rows = [_lesson(simulated, venue=None), _lesson(no_fills, venue=None),
            _lesson(real, venue=None)]
    graded = grade_paths(rows, round_trip_net=None,
                         venue_of=LearningLoop.recorded_venues(ledger),
                         ledger_tier_of=LearningLoop.ledger_tiers(ledger))
    drive = graded["opening_drive"]

    assert drive["n"] == 1
    assert drive["set_aside"] == 2
    assert drive["set_aside_simulated"] == 1, (
        "the simulated round trip was not reported as correctly excluded")
    assert drive["set_aside_no_fills"] == 1, (
        "the lesson with no round trip in the ledger was merged with the one "
        "the ledger correctly excludes; only one of the two is something an "
        "operator can supply")
    assert drive["set_aside_split_venue"] == 0
    assert drive["set_aside_unasked"] == 0


def test_a_split_venue_trip_is_not_counted_as_fills_nobody_supplied(ledger):
    """Bought at one venue, sold at another: excluded, and not missing.

    `RoundTrip.venue` renders it `"simulator->webull"`, which is not a venue
    name. The ledger HAS the fills; they just cannot say which venue this is
    evidence about. Filing it under `no_fills` would ask the operator to
    supply fills that are already there.
    """
    split = "entry|2026-09-16|TSLA260921C00380000:buy:1|1|1.50#0"
    real = "entry|2026-09-15|TSLA260916C00372500:buy:1|1|0.97#0"
    _round_trip(ledger, split, entry_venue="simulator", exit_venue="webull",
                minute=0)
    _round_trip(ledger, real, minute=5)

    graded = grade_paths(
        [_lesson(split, venue=None), _lesson(real, venue=None)],
        round_trip_net=None, venue_of=LearningLoop.recorded_venues(ledger),
        ledger_tier_of=LearningLoop.ledger_tiers(ledger))
    drive = graded["opening_drive"]
    assert drive["n"] == 1
    assert drive["set_aside_split_venue"] == 1
    assert drive["set_aside_no_fills"] == 0


def test_with_no_ledger_the_set_aside_reason_is_unasked_and_never_no_fills():
    """Nobody looked is not the same claim as nobody supplied them.

    With no ledger there is no basis for saying a decision has no round trip.
    Unknown is not zero, and it is not `no_fills` either.
    """
    graded = grade_paths(
        [_lesson("entry|2026-09-09|x:buy:1|1|2.83#0", venue=None),
         _lesson("entry|2026-09-15|y:buy:1|1|0.97#0", venue="webull")],
        round_trip_net=None, venue_of=None, ledger_tier_of=None)
    drive = graded["opening_drive"]
    assert drive["set_aside_unasked"] == 1
    assert drive["set_aside_no_fills"] == 0, (
        "with no ledger to ask, a lesson was reported as having no fills")


def test_ledger_tiers_reports_unknown_rather_than_empty_with_no_ledger():
    """`None` and `{}` are opposite claims at the map level too."""
    assert LearningLoop.ledger_tiers(None) is None


def test_ledger_tiers_never_admits_a_simulated_venue_into_the_measurement(
        ledger):
    """It explains an exclusion. It must never cause an inclusion.

    `ledger_tiers` returns every tier, simulated included, which is the whole
    point -- and a reading of it that fed the venue back in would re-admit
    exactly what the tier filter exists to exclude.
    """
    did = "entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0"
    _round_trip(ledger, did, entry_venue="simulator")
    assert LearningLoop.ledger_tiers(ledger) == {did: "simulated"}
    assert grade_paths([_lesson(did, venue=None)], round_trip_net=None,
                       venue_of=LearningLoop.recorded_venues(ledger),
                       ledger_tier_of=LearningLoop.ledger_tiers(ledger)) == {}
