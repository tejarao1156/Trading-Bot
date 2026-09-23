"""Three ways the ledger's two readers disagreed about the same fills.

BLIND-RUN-A 2026-09-22, survivors 59, 60 and 61. Each test below is named after
the mistake it catches and was watched failing on the code before the fix.

59. ``load_round_trips`` paired first-in-first-out by CONTRACT, ignoring the
    venue, while ``rebuild_portfolio`` refuses a fill from a venue that does not
    hold the position. MEASURED on the live store, read-only 2026-09-23: six
    Webull buys on 2026-09-21; three simulator sells at 13:32:41Z on 09-22 (the
    phantom closes); six real Webull sells 17:28-17:52Z. The replayed book was
    flat. The round-trip reader paired the Webull buys with the SIMULATOR sells
    -- six MIXED trips at prices nobody paid, -$61.72 -- and reported every one
    of the six real Webull sells as "a sell with no recorded buy". The real
    round trips were in no tier at all: 23 trips (16 recorded, 6 mixed,
    1 simulated), 6 orphans.

60. ``join_round_trips`` kept the FIRST one-contract trip of a multi-contract
    entry under its decision and pushed the rest to ``unkeyed`` with a false
    "matches more than one round trip" warning, so a decision was credited
    with 1/N of its realised money.

61. ``load_round_trips`` and ``_decision_of_order`` each swallowed
    ``sqlite3.Error`` and returned empty, so ``join_round_trips`` reported an
    unreadable ledger as ``available=True`` with no trips: unknown as zero.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3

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
from tbot.storage.roundtrips import CROSS_VENUE, load_round_trips
from tbot.storage.trades import rebuild_portfolio
from tests.test_readiness_reads_the_ledger import FEES, _fill

OCC = "TSLA260925C00402500"
BOUGHT = dt.datetime(2026, 9, 21, 13, 49, 10, tzinfo=dt.UTC)
PHANTOM = dt.datetime(2026, 9, 22, 13, 32, 41, tzinfo=dt.UTC)
REAL_SELL = dt.datetime(2026, 9, 22, 17, 28, 16, tzinfo=dt.UTC)
DID = "entry|2026-09-21|TSLA260925C00402500:buy:1|1|0.86#0"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _live_shape(conn):
    """The 2026-09-22 order of events on one contract, at the live prices.

    A Webull entry, a simulator "close" the venue never received, and then the
    real Webull close the operator placed that afternoon.
    """
    _fill(conn, occ=OCC, key=DID, qty=1, price=0.86, at=BOUGHT, venue="webull")
    _fill(conn, occ=OCC, key="exit|phantom", qty=-1, price=0.62, at=PHANTOM,
          venue="simulator")
    _fill(conn, occ=OCC, key="exit|real", qty=-1, price=0.60, at=REAL_SELL,
          venue="webull")


# =============================================================== finding 59
def test_round_trips_pair_by_the_venue_the_replay_uses(ledger):
    """The Webull buy is closed by the Webull sell, as the replayed book says.

    Before the fix: one MIXED trip exiting at the simulator's 0.62, and the
    real 0.60 Webull sell reported as a sell with no recorded buy.
    """
    _live_shape(ledger)
    trips, orphans = load_round_trips(ledger)

    (trip,) = trips
    assert tier_of(trip) == "recorded", (
        "a real Webull round trip was paired with a simulator sell")
    assert (trip.entry_venue, trip.exit_venue) == ("webull", "webull")
    assert trip.exit_price == pytest.approx(0.60)
    assert trip.exit_order_id == "webull-exit|real"

    # The phantom sell is the orphan, NAMED as the cross-venue artifact, and
    # the real sell is not accused of having no buy.
    (orphan,) = orphans
    assert orphan["order_id"] == "simulator-exit|phantom"
    assert orphan["reason"] == CROSS_VENUE
    assert orphan["venue"] == "simulator"
    assert orphan["held_at"] == ["webull"]

    # The two readers of one ledger now agree: the book replay refuses the
    # simulator's fill and closes the lot on the Webull sell, and so does this.
    book = rebuild_portfolio(ledger, 1000.0)
    assert book.open_positions == []


def test_the_real_close_prices_the_trip_and_the_phantom_still_withholds_the_lesson(
        ledger):
    """Downstream, both readers at once: money from the real close, and the
    lesson the phantom close settled still held out of grading.

    `round_trip_net` is the decision's MONEY, and the ledger now says what the
    venue paid. But the lesson in `lessons.json` was resolved at the phantom
    instant on the simulator's price, so the decision is still a cross-venue
    artifact for LEARNING, and `recorded_venues` must not hand its venue back
    to `_classify` either. An earlier version of this test asserted
    ``cross_venue_artifacts == {}`` here, which locked in the regression the
    review found (finding 1 on e49813e).
    """
    _live_shape(ledger)
    net = LearningLoop.round_trip_net(ledger)
    assert net[DID] == pytest.approx((0.60 - 0.86) * 100 - 2 * FEES)
    artifacts = LearningLoop.cross_venue_artifacts(ledger)
    assert set(artifacts) == {DID}
    assert "simulator-exit|phantom" in artifacts[DID]
    assert LearningLoop.recorded_venues(ledger) == {}, (
        "a venue recovered from the ledger would re-grade the lesson the "
        "withholding step just set aside")


def _phantom_lesson(did, *, realised):
    """The lesson as the live file holds it: filed at the ENTRY venue and
    resolved at the phantom instant, on the simulator's price."""
    return Reflection(
        decision_id=did, resolved_at=PHANTOM, direction="up",
        event_class="opening_drive", sources=("chart",), venue="webull",
        outcome=Outcome(realised_pnl=realised, friction=4.0, fees=FEES * 2,
                        holding_s=85_000.0, benchmark_move=0.01),
        lesson="", carried_by="opening_drive")


def _graded(conn, rows):
    """`grade_paths` fed exactly what `LearningLoop` feeds it."""
    return grade_paths(
        LearningLoop.withhold_cross_venue(
            rows, LearningLoop.cross_venue_artifacts(conn)),
        round_trip_net=LearningLoop.round_trip_net(conn),
        venue_of=LearningLoop.recorded_venues(conn),
        ledger_tier_of=LearningLoop.ledger_tiers(conn),
    )


def test_a_real_close_after_a_phantom_one_re_admitted_the_phantom_graded_lesson(
        ledger):
    """The review's unit repro, verbatim (finding 1 and 2 on e49813e).

    Webull buy 1.01, simulator sell 1.04, Webull sell 0.93. The lesson was
    resolved on the simulator's +$3.00, so it reads as a WIN, and the real
    Webull round trip lost $8.10. Pairing the Webull sell with the Webull buy
    made the trip RECORDED, which emptied `cross_venue_artifacts` and let the
    lesson's own venue grade it: ``opening_drive n=1 wins=1``, a phantom win
    in the stored record. The guard the merged fix built for exactly this
    decision was undone by the reader that was meant to report it better.
    """
    did = "entry|2026-09-21|TSLA260925C00397500:buy:1|1|1.01#0"
    occ = "TSLA260925C00397500"
    _fill(ledger, occ=occ, key=did, qty=1, price=1.01, at=BOUGHT,
          venue="webull")
    _fill(ledger, occ=occ, key="exit|phantom", qty=-1, price=1.04, at=PHANTOM,
          venue="simulator")
    _fill(ledger, occ=occ, key="exit|real", qty=-1, price=0.93, at=REAL_SELL,
          venue="webull")
    lesson = _phantom_lesson(did, realised=3.0)
    assert lesson.outcome.was_right_directionally, "the phantom win itself"

    graded = _graded(ledger, [lesson])
    path = graded.get("opening_drive", {})
    assert path.get("n", 0) == 0, (
        f"a lesson settled on a phantom close was graded: {path}")
    assert path.get("wins", 0) == 0
    # Set aside BY NAME, so a reader can see it, never dropped in silence.
    tiers = tier_by_path(
        LearningLoop.withhold_cross_venue(
            [lesson], LearningLoop.cross_venue_artifacts(ledger)),
        venue_of=LearningLoop.recorded_venues(ledger),
        ledger_tier_of=LearningLoop.ledger_tiers(ledger))
    assert tiers["opening_drive"][SET_ASIDE_SPLIT_VENUE] == 1
    # And the MONEY reader still has the real trip, recorded.
    (trip,) = load_round_trips(ledger)[0]
    assert tier_of(trip) == "recorded"
    assert trip.exit_price == pytest.approx(0.93)


def test_a_real_round_trip_after_the_phantom_is_still_graded(ledger):
    """The other direction: the guard names the lots the phantom sell was
    booked against, and nothing else. A later Webull entry on the SAME
    contract, bought and sold at Webull after the phantom, is sound evidence
    and must be graded -- a flag by contract instead of by lot would hold out
    every later trade in it."""
    _live_shape(ledger)
    later = "entry|2026-09-22|TSLA260925C00402500:buy:1|1|0.70#0"
    t0 = REAL_SELL + dt.timedelta(hours=1)
    _fill(ledger, occ=OCC, key=later, qty=1, price=0.70, at=t0,
          venue="webull")
    _fill(ledger, occ=OCC, key="exit|later", qty=-1, price=0.90,
          at=t0 + dt.timedelta(minutes=30), venue="webull")
    assert set(LearningLoop.cross_venue_artifacts(ledger)) == {DID}
    assert LearningLoop.recorded_venues(ledger) == {later: "webull"}
    graded = _graded(ledger, [_phantom_lesson(DID, realised=-24.0),
                              _phantom_lesson(later, realised=20.0)])
    assert graded["opening_drive"]["n"] == 1
    assert graded["opening_drive"]["wins"] == 1


def test_a_phantom_sell_shadows_only_as_many_lots_as_it_sold(ledger):
    """One simulator sell of ONE contract against TWO open Webull lots closes
    at most one of them, the oldest, as the merged guard did. The second
    decision was never touched by the phantom and is graded."""
    first = "entry|a"
    second = "entry|b"
    _fill(ledger, occ=OCC, key=first, qty=1, price=0.86, at=BOUGHT,
          venue="webull")
    _fill(ledger, occ=OCC, key=second, qty=1, price=0.90,
          at=BOUGHT + dt.timedelta(minutes=5), venue="webull")
    _fill(ledger, occ=OCC, key="exit|phantom", qty=-1, price=0.62,
          at=PHANTOM, venue="simulator")
    _fill(ledger, occ=OCC, key="exit|real", qty=-2, price=0.60,
          at=REAL_SELL, venue="webull")
    assert set(LearningLoop.cross_venue_artifacts(ledger)) == {first}
    assert LearningLoop.recorded_venues(ledger) == {second: "webull"}


def test_a_phantom_close_the_venue_never_answered_is_still_held_apart(ledger):
    """The other direction: pairing by venue must not LOSE the artifact.

    With no real sell yet, the simulator sell is the only thing that ever
    closed the lot. It stays a MIXED trip, so `cross_venue_artifacts` still
    withholds the lesson. Turning it into an orphan and leaving the lot open
    would drop the decision out of the join, and a lesson with no round trip
    is GRADED on its own venue -- the 2026-09-22 phantom grade, re-admitted.
    """
    _fill(ledger, occ=OCC, key=DID, qty=1, price=0.86, at=BOUGHT,
          venue="webull")
    _fill(ledger, occ=OCC, key="exit|phantom", qty=-1, price=0.62, at=PHANTOM,
          venue="simulator")
    trips, orphans = load_round_trips(ledger)
    (trip,) = trips
    assert tier_of(trip) == "mixed"
    assert orphans == []
    assert set(LearningLoop.cross_venue_artifacts(ledger)) == {DID}


def test_a_cross_venue_sell_never_closes_a_lot_opened_after_it(ledger):
    """A sell cannot close a buy that had not happened yet.

    The cross-venue fallback runs after the whole ledger is read, so it must
    ask when each lot was opened. Here the Webull lot open at the phantom sell
    is closed by Webull, and a LATER Webull buy is still open: the phantom
    sell has nothing it could have closed and is an orphan.
    """
    _live_shape(ledger)
    later = REAL_SELL + dt.timedelta(hours=1)
    _fill(ledger, occ=OCC, key="entry|later", qty=1, price=0.70, at=later,
          venue="webull")
    trips, orphans = load_round_trips(ledger)
    assert [tier_of(t) for t in trips] == ["recorded"]
    assert [o["reason"] for o in orphans] == [CROSS_VENUE]
    assert len(rebuild_portfolio(ledger, 1000.0).open_positions) == 1


def test_a_lot_with_no_recorded_venue_is_still_closed_by_any_sell(ledger):
    """Unknown is not a disagreement -- the rule `venues_disagree` settled.

    A lot replayed off a ledger written before the venue column existed must
    stay closable IN ITS PLACE IN THE QUEUE. The fixture puts the unknown lot
    FIRST and a Webull lot behind it, so the first Webull sell must take the
    unknown one. Treating unknown as a disagreement jumps the queue -- the
    first sell closes the Webull lot, and the unknown lot falls through to
    the end-of-ledger fallback and is paired with the SECOND sell. (An
    earlier version of this test had one lot and one sell, which the fallback
    pairs either way, so it survived that exact mutation: decorative.)
    """
    _fill(ledger, occ=OCC, key=DID, qty=1, price=0.86, at=BOUGHT, venue=None)
    _fill(ledger, occ=OCC, key="entry|wb", qty=1, price=0.90,
          at=BOUGHT + dt.timedelta(minutes=1), venue="webull")
    _fill(ledger, occ=OCC, key="exit|1", qty=-1, price=0.60,
          at=REAL_SELL, venue="webull")
    _fill(ledger, occ=OCC, key="exit|2", qty=-1, price=0.70,
          at=REAL_SELL + dt.timedelta(minutes=1), venue="webull")
    trips, orphans = load_round_trips(ledger)
    assert [(t.entry_price, t.exit_price) for t in trips] == [(0.86, 0.60),
                                                              (0.90, 0.70)]
    assert [tier_of(t) for t in trips] == ["unknown", "recorded"]
    assert orphans == []
    # Unknown is not a phantom close either: no lot here was shadowed.
    assert LearningLoop.cross_venue_artifacts(ledger) == {}


def test_same_venue_trips_keep_their_first_in_first_out_order(ledger):
    """No regression on the ordinary case: two lots, two sells, FIFO, oldest
    first, and a lot at another venue does not jump the queue."""
    _fill(ledger, occ=OCC, key="a", qty=1, price=1.00, at=BOUGHT,
          venue="webull")
    _fill(ledger, occ=OCC, key="s", qty=1, price=5.00,
          at=BOUGHT + dt.timedelta(minutes=1), venue="simulator")
    _fill(ledger, occ=OCC, key="b", qty=1, price=2.00,
          at=BOUGHT + dt.timedelta(minutes=2), venue="webull")
    _fill(ledger, occ=OCC, key="x1", qty=-1, price=3.00, at=REAL_SELL,
          venue="webull")
    _fill(ledger, occ=OCC, key="x2", qty=-1, price=4.00,
          at=REAL_SELL + dt.timedelta(minutes=1), venue="webull")
    trips, orphans = load_round_trips(ledger)
    assert [(t.entry_price, t.exit_price) for t in trips] == [(1.0, 3.0),
                                                              (2.0, 4.0)]
    assert all(tier_of(t) == "recorded" for t in trips)
    assert orphans == []


# =============================================================== finding 60
def test_a_two_lot_entry_joins_all_of_its_money_to_its_decision(ledger,
                                                                  caplog):
    """Buy 2 at 1.00, sell 2 at 1.50: the decision made $99.90, not $49.95."""
    did = "entry|2026-09-22|TSLA260925C00402500:buy:2|2|1.00#0"
    _fill(ledger, occ=OCC, key=did, qty=2, price=1.00, at=BOUGHT)
    _fill(ledger, occ=OCC, key="exit|two", qty=-2, price=1.50, at=REAL_SELL)

    with caplog.at_level(logging.WARNING, logger="tbot.storage.ledger_join"):
        join = join_round_trips(ledger)
    trip = join.by_decision[did]
    assert trip.quantity == 2
    assert trip.net == pytest.approx(100.0 - 2 * FEES)
    assert join.unkeyed == [], "a second lot is not an unkeyed trip"
    assert "more than one round trip" not in caplog.text, (
        "one order split into lots is not a duplicate")
    # And the reader that grades path money sees the whole of it.
    assert LearningLoop.round_trip_net(ledger)[did] == pytest.approx(
        100.0 - 2 * FEES)


@pytest.mark.parametrize("simulator_first", [False, True],
                         ids=["webull-then-simulator", "simulator-then-webull"])
def test_a_two_lot_entry_closed_at_two_venues_is_held_apart(ledger,
                                                           simulator_first):
    """Summing the lots must not launder a cross-venue half into RECORDED.

    BOTH orders of the two exits. With only the simulator exit last, taking
    the LAST lot's exit venue happened to name the simulator and the trip
    stayed MIXED, so that laundering mutation survived; the reversed order is
    what catches it. The joined label names both venues, never one.
    """
    did = "entry|2026-09-22|TSLA260925C00402500:buy:2|2|1.00#0"
    _fill(ledger, occ=OCC, key=did, qty=2, price=1.00, at=BOUGHT)
    first, second = REAL_SELL, REAL_SELL + dt.timedelta(minutes=1)
    sim_at, wb_at = (first, second) if simulator_first else (second, first)
    _fill(ledger, occ=OCC, key="exit|wb", qty=-1, price=1.50, at=wb_at)
    _fill(ledger, occ=OCC, key="exit|sim", qty=-1, price=1.40, at=sim_at,
          venue="simulator")
    trip = join_round_trips(ledger).by_decision[did]
    assert trip.quantity == 2
    assert tier_of(trip) == "mixed"
    assert (trip.entry_venue, trip.exit_venue) == ("webull",
                                                   "simulator+webull")
    assert set(LearningLoop.cross_venue_artifacts(ledger)) == {did}


def test_one_phantom_shadowed_lot_withholds_its_whole_two_lot_decision(
        ledger):
    """Summing lots must not lose the phantom mark either.

    A two-contract Webull entry, a one-contract simulator sell, then Webull
    sells both. Only the first lot was shadowed, but the book went flat on
    part of the position at the simulator's price, and the decision is one
    lesson. Joining the mark the way venues are joined -- unknown if any lot
    has none -- would read the sound lot's ``None`` as "no phantom" and
    grade the lesson.
    """
    did = "entry|2026-09-21|TSLA260925C00402500:buy:2|2|0.86#0"
    _fill(ledger, occ=OCC, key=did, qty=2, price=0.86, at=BOUGHT)
    _fill(ledger, occ=OCC, key="exit|phantom", qty=-1, price=0.62,
          at=PHANTOM, venue="simulator")
    _fill(ledger, occ=OCC, key="exit|real", qty=-2, price=0.60,
          at=REAL_SELL)
    trip = join_round_trips(ledger).by_decision[did]
    assert trip.quantity == 2 and tier_of(trip) == "recorded"
    assert set(LearningLoop.cross_venue_artifacts(ledger)) == {did}
    assert LearningLoop.recorded_venues(ledger) == {}


def _bare_ledger_two_orders_one_key():
    """A schema without the UNIQUE key, so two orders can claim one decision.

    The migrated store forbids this; an archived or hand-built one does not,
    and the join's duplicate guard exists for exactly that.
    """
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE option_contract (contract_id INTEGER PRIMARY KEY,
                                      occ_symbol TEXT);
        CREATE TABLE fill (fill_id INTEGER PRIMARY KEY, order_id TEXT,
                           contract_id INTEGER, qty INTEGER, price REAL,
                           fees REAL, filled_at TEXT, venue TEXT);
        CREATE TABLE order_events (event_id INTEGER PRIMARY KEY, order_id TEXT,
                                   idempotency_key TEXT, payload_json TEXT);
        INSERT INTO option_contract VALUES (1, 'TSLA260925C00402500');
    """)
    rows = [("o1", 1, 1.00, BOUGHT), ("o2", 1, 1.10, BOUGHT),
            ("x1", -1, 1.50, REAL_SELL), ("x2", -1, 1.60, REAL_SELL)]
    for oid, qty, px, at in rows:
        conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, "
                     "fees, filled_at, venue) VALUES (?,1,?,?,0.05,?,'webull')",
                     (oid, qty, px, at.isoformat()))
    for oid in ("o1", "o2"):
        conn.execute("INSERT INTO order_events (order_id, idempotency_key, "
                     "payload_json) VALUES (?, 'same-decision', '{}')", (oid,))
    return conn


def test_two_entry_orders_under_one_decision_are_still_a_duplicate(caplog):
    """The other direction: lots of ONE order are summed; two ORDERS are not.

    Two orders filed under one idempotency key is the ledger losing track of
    which decision placed what. That stays reported and is never summed into
    one decision's money.
    """
    conn = _bare_ledger_two_orders_one_key()
    with caplog.at_level(logging.WARNING, logger="tbot.storage.ledger_join"):
        join = join_round_trips(conn)
    assert join.by_decision["same-decision"].entry_order_id == "o1"
    assert join.by_decision["same-decision"].quantity == 1
    assert [t.entry_order_id for t in join.unkeyed] == ["o2"]
    assert "more than one round trip" in caplog.text


def test_summing_a_decisions_lots_never_raises_out_of_the_join():
    """The readiness view calls `join_round_trips` outside any `try`.

    Summing lots compares their stamps, and SQLite hands back whatever was
    written: an aware close beside a naive one raises `TypeError` on `max`.
    The join must answer "unknown", never raise.
    """
    conn = _bare_ledger_two_orders_one_key()
    conn.execute("DELETE FROM fill")
    conn.execute("DELETE FROM order_events WHERE order_id = 'o2'")
    rows = [("o1", 2, 1.00, BOUGHT.isoformat()),
            ("x1", -1, 1.50, REAL_SELL.isoformat()),
            ("x2", -1, 1.60, "2026-09-22T18:00:00")]      # naive, as written
    for oid, qty, px, at in rows:
        conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, "
                     "fees, filled_at, venue) VALUES (?,1,?,?,0.05,?,'webull')",
                     (oid, qty, px, at))
    assert join_round_trips(conn).available is False


# =============================================================== finding 61
def test_an_unreadable_ledger_is_not_a_ledger_with_no_trips(ledger):
    """A missing table is "the money is unknown", never "there was none"."""
    _fill(ledger, occ=OCC, key=DID, qty=1, price=0.86, at=BOUGHT)
    _fill(ledger, occ=OCC, key="exit|real", qty=-1, price=0.60, at=REAL_SELL)
    assert join_round_trips(ledger).available is True

    ledger.execute("ALTER TABLE fill RENAME TO fill_gone")
    join = join_round_trips(ledger)
    assert join.available is False
    assert join.by_decision == {}
    # Downstream: the loop's reader says "unknown", not "no ledgered money".
    assert LearningLoop.round_trip_net(ledger) is None
    assert LearningLoop.ledger_tiers(ledger) is None


def test_unreadable_order_keys_are_not_a_ledger_with_no_decisions(ledger):
    """The key half of the join, too: trips with no readable keys are not
    'unkeyed', they are unjoinable, and the join says so."""
    _fill(ledger, occ=OCC, key=DID, qty=1, price=0.86, at=BOUGHT)
    _fill(ledger, occ=OCC, key="exit|real", qty=-1, price=0.60, at=REAL_SELL)
    ledger.execute("ALTER TABLE order_events RENAME TO order_events_gone")
    assert join_round_trips(ledger).available is False


def test_a_closed_connection_is_not_an_empty_ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    conn.close()
    assert join_round_trips(conn).available is False


def test_a_readable_empty_ledger_is_still_an_honest_zero(ledger):
    """The other direction: nothing traded yet is available with no trips."""
    join = join_round_trips(ledger)
    assert join.available is True
    assert join.by_decision == {}
    assert LearningLoop.round_trip_net(ledger) == {}


def test_load_round_trips_still_never_raises_on_an_unreadable_ledger(ledger):
    """Its direct callers are dashboard handlers; their contract is unchanged."""
    ledger.execute("ALTER TABLE fill RENAME TO fill_gone")
    assert load_round_trips(ledger) == ([], [])
