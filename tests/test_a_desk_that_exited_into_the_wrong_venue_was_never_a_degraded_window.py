"""14.5 hours of a mis-armed broker, and the outage detector saw nothing.

`degraded_windows` is the repository's answer to "an outage is not a market
condition". It reads `rejection.detail` for the engine's own words -- `EXIT NOT
SENT`, `EXIT NOT FILLING` -- and joins the blocked cycles into spans that the
shadow record then excludes.

It finds a desk that COULD NOT GET OUT. On 2026-09-22 the failure was the
opposite: the desk got out instantly, at a venue that was not the book's.

MEASURED on the live store, read-only 2026-09-22:

    degraded windows found that day                         1
      2026-09-21 11:51:11 -> 15:59:48 ET, 249 blocked cycles, EXIT NOT SENT
    windows overlapping 09-21 19:17 ET -> 09-22 09:47 ET     0
    rejection rows inside that span                         46, all NO_CANDIDATE
      "no news cluster above the 40% floor, no structural thesis, and no
       chart direction"  x15
      "signal desk: conviction: no view; ..."                x15

Nothing was blocked. Six calls opened at Webull were sold at 09:32:41 by an
in-process `SimulatedBroker` that has no holding check, the book went flat,
and the venue still holds them.

WHY IT CANNOT BE FOUND FROM THIS RECORD. A window is found FROM THE RECORD and
the record does not hold the fact. Two columns in the whole store carry a
venue -- `fill.venue` and `order_events.venue` -- and both are written only
when an order happens. Between 19:17 and the 09:32:41 phantom sell no order
happened, so nothing anywhere says which broker was armed. There is no start
instant to place.

WHY NO EXCLUSION IS BUILT FOR IT HERE. MEASURED: 0 shadow predictions entered
inside that span and 0 resolved inside it; 0 `signal_reading` rows either. The
span is 14.5 hours of which 17 minutes are in session. The exposure is zero,
and an exclusion that excludes nothing is machinery for a hypothesis.
"Refusing to conclude is a valid outcome."

WHAT THIS FILE GUARDS. That nobody reads "0 excluded as degraded" as "the
system was healthy", and that nobody widens the NAME of this detector without
widening the detector. The artifact this record cannot see is handled where
the fills are tiered, in `roundtrips.is_cross_venue` and
`LearningLoop.withhold_cross_venue`.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    DESK_BLOCKED_MARKERS,
    DETECTS,
    degraded_windows,
    graded_by_signal,
)
from tbot.storage.trades import record_rejection

# The live span, Eastern, from the plist edit to the venue being armed.
ET = dt.timezone(dt.timedelta(hours=-4))
BLIND_FROM = dt.datetime(2026, 9, 21, 19, 17, tzinfo=ET)
BLIND_TO = dt.datetime(2026, 9, 22, 9, 47, tzinfo=ET)

# The wording of the 46 rejections actually recorded inside it, verbatim.
BENIGN = ("no news cluster above the 40% floor, no structural thesis, and no "
          "chart direction")


@pytest.fixture()
def store(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _benign_cycles(conn, *, n=46):
    """The record as it really is inside the venue-blind span.

    Every minute of it the engine was alive, deciding, and declining -- for
    ordinary reasons. Nothing here is a complaint about the plumbing.
    """
    for i in range(n):
        record_rejection(conn, as_of=BLIND_FROM + dt.timedelta(minutes=i),
                         rule_code="NO_CANDIDATE", detail=BENIGN)


def test_a_desk_that_exited_into_the_wrong_venue_was_never_a_degraded_window(
        store):
    """The whole finding: a 14.5-hour outage that leaves this detector empty.

    If a future author teaches `degraded_windows` to find the venue-blind
    class, this assertion is the one that should change -- deliberately, with
    the per-cycle armed-venue row that would make it possible.
    """
    _benign_cycles(store)
    assert degraded_windows(store) == [], (
        "the record inside the span holds only benign NO_CANDIDATE rows: "
        "nothing was blocked, so nothing is found")


def test_a_blocked_desk_is_still_found_so_the_detector_is_not_merely_empty(
        store):
    """The control. Without it the test above passes on a broken detector."""
    _benign_cycles(store)
    for i in range(3):
        record_rejection(
            store, as_of=BLIND_FROM + dt.timedelta(minutes=i),
            rule_code="NO_CANDIDATE",
            detail="EXIT NOT SENT: the desk wanted out and held the order")
    windows = degraded_windows(store)
    assert len(windows) == 1
    assert windows[0].cycles == 3
    assert windows[0].markers == ("EXIT NOT SENT",)


def test_the_shadow_record_says_what_it_searched_for_not_only_what_it_found(
        store):
    """"0 excluded as degraded" must never read as "the system was healthy".

    A dashboard that looks fine while the feed is dead is worse than one that
    is obviously broken, and the same is true of an exclusion report that
    names its findings and not its scope.
    """
    _benign_cycles(store)
    lines = graded_by_signal(store).describe()
    assert any("0 excluded as degraded" in ln for ln in lines)
    scope = [ln for ln in lines if "searched for" in ln]
    assert len(scope) == 1, "the scope is stated exactly once"
    assert DETECTS in scope[0]
    for marker in DESK_BLOCKED_MARKERS:
        assert marker in scope[0], (
            "the markers are named, so a reader can check them against the "
            "engine rather than trust the sentence")


def test_the_detectors_name_matches_the_markers_it_actually_reads():
    """The name is a claim about coverage, so it is pinned to the markers.

    `DETECTS` says "the desk could not exit". Both markers are exit failures.
    A third marker of a different class added without widening the sentence
    would make the record overstate what it searched, which is the failure
    this file exists to stop.
    """
    assert DETECTS == "the desk could not exit"
    assert DESK_BLOCKED_MARKERS == ("EXIT NOT SENT", "EXIT NOT FILLING")
    assert all(m.startswith("EXIT ") for m in DESK_BLOCKED_MARKERS), (
        "every marker is an EXIT failure, which is what the name claims")


def test_the_venue_blind_span_is_stated_in_the_source_so_it_is_not_relearned():
    """The measurement lives beside the code it explains, not only here."""
    import inspect

    import tbot.storage.shadow as shadow
    text = inspect.getsource(shadow)
    assert "TBOT_ALLOW_WEBULL" in text, (
        "the cause is named where the limit is documented")
    assert "is_cross_venue" in text, (
        "and the reader is pointed at where the artifact IS handled")
    assert str(BLIND_TO.hour).zfill(2) + ":47" in text
