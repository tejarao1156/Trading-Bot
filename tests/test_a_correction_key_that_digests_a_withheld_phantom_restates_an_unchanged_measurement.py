"""A correction key fed the unwithheld lessons restates an unchanged measurement.

WHAT THE INVARIANT IS. `LearningLoop.restate_path_performance` withholds the
entry venue from every cross-venue trip ONCE, into ``usable``, and hands that
same list to both `grade_paths` (the measurement) and `_correction_key` (the
natural key that tells a replay from a new measurement). Its own comment says
why: "Two filters would be two answers, and a key that moves on evidence the
measurement never saw cannot tell a replay from a new measurement."

WHY IT NEEDED A GUARD. It had none. The blind audit of 2026-09-22 (W3,
learning-core, survivor 24) mutated the key's argument from ``usable`` to
``self.reflections.resolved`` -- the population BEFORE withholding -- and ran
the full suite: **3,890 passed, 0 failed**. Every existing restatement test
either had no phantom lesson or asserted only on the measurement, never on the
key, so the key could digest a superset of the evidence and nothing noticed.

WHAT THE REGRESSION WOULD DO. A phantom lesson carries ``venue="webull"`` (the
ENTRY venue) while the ledger holds its exit at ``simulator``. Unwithheld, it is
GRADED by `_classify` on its own venue, so `graded_for_path` puts its decision
id and ledger net into the key. The measurement never sees it. Then:

* the phantom lesson RESOLVING moves the key, and
* any change to the phantom trip's ledger figure moves the key,

and either one makes the next boot fire a restatement that rewrites
``net_correction.was`` and ``net_correction.at`` for a measurement that did not
change. `restate_path_performance` runs from `load`, inside `build()`, on every
start -- so the false restatement is written into the primary learning store.

SEVERITY, stated honestly. A regression gap, not a live defect: HEAD passes the
right list. What a regression would corrupt is the audit trail of the stored
path record, not a size, price or gate -- `earned_confidence` reads ``n`` and
``wins``, never the correction.

Both directions are proven. A key that moves on NOTHING would pass the two
"unchanged" tests below, so the control proves a change to the evidence the
measurement DOES grade still restates.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning.calibration import Calibration
from tbot.learning.loop import LearningLoop
from tbot.storage.db import connect, migrate
from tests.test_a_phantom_close_at_the_simulator_graded_a_webull_entry import (
    DID as PHANTOM,
)
from tests.test_a_phantom_close_at_the_simulator_graded_a_webull_entry import (
    NOW,
    _honest_round_trip,
    _lesson,
    _phantom_close,
)

HONEST = "entry|2026-09-18|TSLA260921P00355000:buy:1|1|0.93#0"
LATER = NOW + dt.timedelta(hours=1)


def _ledger(tmp_path, name, *, honest_sell=1.91, phantom_sell=0.62):
    """One honest Webull round trip and one phantom close, in a fresh store.

    Two stores rather than an in-place UPDATE: the ledger is append-only in
    production, and what the test needs is "the same evidence, except the
    phantom trip's figure", which two stores state exactly.
    """
    conn = connect(tmp_path / f"{name}.sqlite3")
    migrate(conn)
    _honest_round_trip(conn, HONEST, sell=honest_sell)
    _phantom_close(conn, PHANTOM, sell=phantom_sell, minute=3)
    return conn


def _loop(tmp_path, conn, *, with_phantom=True):
    loop = LearningLoop(path=tmp_path / "lessons.json", conn=conn)
    loop.reflections.resolved.append(_lesson(HONEST, realised=108.92))
    if with_phantom:
        loop.reflections.resolved.append(_lesson(PHANTOM, realised=-24.12))
    loop.calibration = Calibration(
        band_floors={}, source_weights={}, class_direction={},
        observations=2, updated_at=NOW.isoformat())
    # A pre-ledger figure, so the first restatement has something to correct.
    loop.calibration.path_performance["opening_drive"] = {
        "n": 2, "wins": 1, "net_after_costs": 999.0,
        "net_source": "stale_precorrection"}
    return loop


def _first_restatement(loop, conn):
    report = loop.restate_path_performance(conn, now=NOW)
    assert [r["path"] for r in report["restated"]] == ["opening_drive"], (
        "the fixture must restate once, or nothing below is being tested")
    row = loop.calibration.path_performance["opening_drive"]
    assert row["n"] == 1, "the phantom is withheld from the measurement"
    return dict(row["net_correction"])


@pytest.fixture()
def ledgers(tmp_path):
    made = []

    def make(name, **kw):
        conn = _ledger(tmp_path, name, **kw)
        made.append(conn)
        return conn

    yield make
    for conn in made:
        conn.close()


# =========================================================================
# THE ANCHOR. Fails when `_correction_key` is handed the unwithheld lessons.
# =========================================================================
def test_a_correction_key_that_digests_a_withheld_phantom_restates_an_unchanged_measurement(
        tmp_path, ledgers):
    """The phantom trip's ledger figure changes; the measurement does not.

    So the key must not move, and a second restatement must not fire.
    """
    before = ledgers("before")
    loop = _loop(tmp_path, before)
    correction = _first_restatement(loop, before)
    measured = loop.calibration.path_performance["opening_drive"][
        "net_after_costs"]

    # Same honest trip, same lessons; only the simulator's invented sale
    # price differs -- money no venue paid, which the measurement never sees.
    after = ledgers("after", phantom_sell=0.11)
    assert (LearningLoop.round_trip_net(after)[PHANTOM]
            != LearningLoop.round_trip_net(before)[PHANTOM]), (
        "the phantom trip's ledger figure really did change")

    report = loop.restate_path_performance(after, now=LATER)
    assert report["restated"] == [], (
        "a figure the measurement withholds moved the key, so an unchanged "
        "measurement was restated")
    assert report["unchanged"] == ["opening_drive"]
    row = loop.calibration.path_performance["opening_drive"]
    assert row["net_after_costs"] == measured
    assert row["net_correction"] == correction, (
        "net_correction.was/at rewritten for a measurement that did not move")


def test_a_phantom_lesson_resolving_does_not_move_the_correction_key(
        tmp_path, ledgers):
    """The phantom's LESSON appearing is not new evidence either.

    The ledger already holds the phantom trip; only the lesson file gains it,
    as happens when its holding window closes. The measurement withholds it,
    so the key must not see it.
    """
    conn = ledgers("appearance")
    loop = _loop(tmp_path, conn, with_phantom=False)
    correction = _first_restatement(loop, conn)

    loop.reflections.resolved.append(_lesson(PHANTOM, realised=-24.12))
    report = loop.restate_path_performance(conn, now=LATER)
    assert report["restated"] == [], (
        "a withheld phantom resolving moved the key")
    assert loop.calibration.path_performance["opening_drive"][
        "net_correction"] == correction


# =========================================================================
# THE OTHER DIRECTION. The guard must not freeze a real re-measurement.
# =========================================================================
def test_a_change_to_the_graded_trip_still_restates_the_record(
        tmp_path, ledgers):
    """Evidence the measurement DOES grade still moves the key.

    Without this, a key that digested nothing -- constant for every input --
    would pass both tests above, and a real correction to the stored record
    would never be written again.
    """
    before = ledgers("graded_before")
    loop = _loop(tmp_path, before)
    correction = _first_restatement(loop, before)

    after = ledgers("graded_after", honest_sell=2.40)
    report = loop.restate_path_performance(after, now=LATER)
    assert [r["path"] for r in report["restated"]] == ["opening_drive"]
    row = loop.calibration.path_performance["opening_drive"]
    assert row["net_correction"]["key"] != correction["key"]
    assert row["net_correction"]["was"] == correction["now"], (
        "a re-measurement records what it superseded")
    assert row["n"] == 1, "and the phantom is still withheld"
