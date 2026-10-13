"""G-L1: an untiered lesson never teaches.

``docs/audit/DESIGN-webull-only-trades-2026-09-28.md`` Section 2.6 and T-L1.

``LearningLoop.recalibrate`` is the ONE production caller of ``calibrate``,
and it always hands the ledger to both ``recorded_venues`` and
``ledger_tiers``. ``set_aside_unasked`` -- no venue on the lesson itself and
no ledger tier either -- is ``calibrate``'s honest bucket for "nobody could
be asked", and the two ways to reach it are opposite claims:

* no connection was ever configured for this loop -- unchanged behaviour,
  ``calibrate`` sets the lesson aside exactly as it always has; and
* a connection WAS configured, and reading it this cycle raised or came back
  unavailable -- a cycle whose ledger read FAILED. That is a degraded period,
  and CLAUDE.md Section 5 excludes degraded periods from learning.

Before this fix, ``recalibrate`` could not tell the two apart at its own call
site and always called through to ``calibrate``, which cannot tell them apart
either -- both read as ``ledger_tier_of=None``. So a cycle whose ledger read
failed still taught the source, class and band arms from every lesson with no
venue of its own, which is exactly the shape a simulated round trip takes
once its own venue field cannot be confirmed. Measured on the live record:
the 2026-09-14 simulated trade carries ``venue: null`` in ``lessons.json``.

``recalibrate`` is the only place that knows whether a connection existed to
fail, so the skip sits there: on a cycle whose ledger read failed it returns
the PRIOR cycle's ``Calibration`` unchanged, rather than call ``calibrate``
at all.
"""
import datetime as dt

from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.storage.db import connect, migrate

NOW = dt.datetime(2026, 9, 28, 20, 0, tzinfo=dt.UTC)
BANDS = {"none": 0.0, "watch": 0.40, "lean": 0.60, "act": 0.75, "strong": 0.90}
SOURCES = {"cnbc": 0.75}
CLASSES = {"RECALL": "down"}
N = 30  # MIN_BAND_SAMPLE == MIN_SOURCE_SAMPLE == MIN_CLASS_SAMPLE, this repo


def _lesson(did, *, venue, right=False, path="opening_drive", at=NOW):
    return Reflection(
        decision_id=did, resolved_at=at, direction="down",
        event_class="RECALL", sources=("cnbc",),
        outcome=Outcome(realised_pnl=100.0 if right else -100.0,
                        friction=4.0, fees=0.1, holding_s=3600.0),
        lesson="", venue=venue, carried_by=path)


def _loop_with_live_evidence(conn):
    """A loop carrying N losing, live-venue lessons -- real teaching evidence."""
    lp = LearningLoop(conn=conn, horizon_min=60)
    for i in range(N):
        did = f"d{i}"
        # Each lesson its own window: the arms count independent windows.
        lp.reflections.resolved.append(
            _lesson(did, venue="webull", at=NOW - dt.timedelta(hours=2 * i)))
        lp._entry[did] = {"confidence": 0.95}
    return lp


def test_a_simulated_lesson_taught_the_desk_when_the_ledger_could_not_be_read(
        tmp_path, caplog):
    """T-L1.

    Cycle 1: a healthy, empty ledger (readable, simply has no fills yet).
    Thirty live-venue losers move the band floor, the source weight and the
    class prior -- "the last good cycle". Cycle 2: one more lesson arrives,
    shaped exactly like the 14 Sep simulated round trip (no venue of its
    own), and the ledger connection is broken before the cycle runs, so
    `join_round_trips` cannot read it -- the ledger read fails, it is not
    merely unconsulted.
    """
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    lp = _loop_with_live_evidence(conn)

    good = lp.recalibrate(NOW, band_floors=dict(BANDS),
                          source_weights=dict(SOURCES),
                          class_direction=dict(CLASSES))
    assert good is not None and good.is_learning, (
        "fixture is broken: the last good cycle must actually have learned "
        "something, or its being unchanged afterward proves nothing")
    assert lp.calibration is good

    # The 14 Sep shape: a lesson with no venue of its own, and (as on that
    # date) no round trip the ledger could ever have supplied for it either
    # -- the ledger is about to stop answering at all.
    lp.reflections.resolved.append(_lesson("sim-fake", venue=None))
    lp._entry["sim-fake"] = {"confidence": 0.95}

    conn.close()  # the read now FAILS; this is not "nobody asked"

    caplog.clear()
    with caplog.at_level("WARNING"):
        degraded = lp.recalibrate(NOW + dt.timedelta(hours=1),
                                  band_floors=dict(BANDS),
                                  source_weights=dict(SOURCES),
                                  class_direction=dict(CLASSES))

    assert degraded is good, (
        "a cycle whose ledger read failed must hand back the last good "
        "cycle's calibration, not compute a fresh one")
    assert lp.calibration is good, (
        "the stored calibration moved on a cycle whose ledger read failed")
    assert any("could not be read" in r.message for r in caplog.records), (
        "the cycle must say why calibration did not move")


def test_a_healthy_but_empty_ledger_is_not_a_failed_read(tmp_path):
    """A ledger with no fills YET must still be consulted, not skipped.

    The mutation this guards: treating ``ledger_tier_of`` as a failure
    whenever it holds no entries, rather than only when it is ``None``. A
    fresh, healthy ledger reads back ``{}`` (available, empty), never
    ``None`` -- see ``LedgerJoin.available`` and ``read_round_trips``. If the
    skip fired here too, the bot would never calibrate on its first live
    trades.
    """
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    lp = _loop_with_live_evidence(conn)

    cal = lp.recalibrate(NOW, band_floors=dict(BANDS),
                         source_weights=dict(SOURCES),
                         class_direction=dict(CLASSES))
    assert cal is not None and cal.is_learning, (
        "a healthy, merely empty ledger must not be treated as a read "
        "failure -- the first cycle would never learn anything")


def test_no_ledger_at_all_still_learns_from_an_unasked_lesson(tmp_path):
    """No connection configured is "nobody asked", not "the read failed".

    The mutation this guards: collapsing "no ledger was ever configured"
    (unchanged behaviour -- ``calibrate`` sets an unasked lesson aside as it
    always has, and every venue-bearing lesson still teaches) into the same
    skip as a failed read on a real connection.
    """
    lp = LearningLoop(conn=None, horizon_min=60)
    for i in range(N):
        did = f"d{i}"
        lp.reflections.resolved.append(
            _lesson(did, venue="webull", at=NOW - dt.timedelta(hours=2 * i)))
        lp._entry[did] = {"confidence": 0.95}

    cal = lp.recalibrate(NOW, band_floors=dict(BANDS),
                         source_weights=dict(SOURCES),
                         class_direction=dict(CLASSES))
    assert cal is not None and cal.is_learning, (
        "with no ledger ever configured, live-venue lessons must still "
        "teach -- that is unchanged behaviour, not a degraded cycle")
