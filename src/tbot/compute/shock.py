"""A sudden move mid-session, detected and recorded -- and deliberately not traded.

``opening_drive`` measures ``|move from the session OPEN|``, so a 3% spike at
14:00 on an otherwise flat day produces no signal at all. That gap is real and
this closes it.

**Nothing here trades, and that is the point.** Measured over 1,518 sessions of
real one-minute bars, buying the direction of a fast move is a losing bet:

    trigger                     n     continued    median next 30m
    5min  >=1.5%              738       46.3%         -0.14%
    10min >=2.0%              629       45.3%         -0.17%
    10min >=3.0%              163       42.9%         -0.37%
    15min >=3.0%              246       47.2%         -0.08%
    30min >=3.0%              478       42.5%         -0.29%

Every variant below 50% against the ~53% an option needs, and the larger the
shock the worse it gets. Fading it does not survive either: 57.5% in-sample
collapsed to 52.7% on a holdout with a 40.7% lower bound, refused by the gate.

Nor is it conditional. Splitting 478 events by every feature available at the
trigger minute -- magnitude, volume, time of day, straightness of the path,
pump versus dump -- gives 40.1% to 45.5% in every bucket against a 42.5% base.
There is no sub-population that continues, so there is nothing for a
nearest-neighbour score to separate on.

So this emits a *reading*, graded like every other signal by
:mod:`tbot.storage.signal_reading`, and earns its way toward being believed or
refuted on live data. ``earned_confidence`` and ``learned_rate`` already refuse
any path below thirty independent observations, which is the mechanism that
decides whether this is ever worth more than a row on a page.

Shocks are frequent and slow enough to act on, which is why recording them is
worth anything at all: 309 of 1,518 sessions carry a >=3% move inside 30
minutes (~51/year), and three minutes in, 81% of the move is still ahead.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

__all__ = ["DEFAULT_THRESHOLD", "DEFAULT_WINDOW_MIN", "ShockReading", "read_shock"]

DEFAULT_WINDOW_MIN = 10.0
"""Minutes of trailing spot the move is measured over.

Ten, not thirty. `SpotTrail` retains twice its own fifteen-minute window, so
thirty is the most that could ever be asked for and would be empty for the first
half hour of every session. Ten is inside what the trail reliably holds and is
where the measured continuation is least bad (45.3% at 2%), which is the honest
place to look rather than the flattering one.
"""

DEFAULT_THRESHOLD = 0.02
"""How far the underlying must move to count as a shock.

2% over ten minutes. Chosen from the measured distribution rather than rounded
to taste: TSLA's median |move| over fifteen minutes is 0.237% and its p95 is
1.025%, so 2% over a shorter window is firmly in the tail and not a description
of ordinary noise. A lower threshold would fire constantly and each firing that
is later graded costs nothing, but a detector that fires every cycle teaches
nothing about shocks.
"""


@dataclass(frozen=True, slots=True)
class ShockReading:
    """One detection. ``direction`` is where the move went, never a prediction."""

    direction: str
    """``up`` or ``down`` -- the direction of the move that JUST happened."""
    move: float
    """Signed fraction of the reference price."""
    window_min: float
    spot: float
    reference: float

    @property
    def tag(self) -> str:
        """The grading tag. Kept distinct from the signal desk's own tags so a
        shock's record can never be blended with a strategy's."""
        return f"shock_{self.direction}"

    def describe(self) -> str:
        return (f"{self.direction} {self.move:+.2%} over {self.window_min:.0f} "
                f"min (${self.reference:.2f} -> ${self.spot:.2f})")


def read_shock(trail, now: dt.datetime, *,
               window_min: float = DEFAULT_WINDOW_MIN,
               threshold: float = DEFAULT_THRESHOLD) -> ShockReading | None:
    """Has the underlying just moved sharply? ``None`` when it has not, or when
    the answer would be invented.

    **Strictly causal.** The window ends at ``now`` and every point read is at or
    before it. A detector that needs to know the move completed is describing
    the past, and on this dimension that is the easiest mistake to make and the
    most flattering to the result: entering at the largest move inside a window
    produced a clean 60.1% "edge" in this project that collapsed to 50.5% once
    the look-ahead was removed.

    ``trail`` is a :class:`~tbot.risk.exits.SpotTrail`. Read through its public
    behaviour only -- an empty or thin trail yields ``None`` rather than a
    number, which is also what happens for the first minutes after a restart.
    """
    points = list(getattr(trail, "_points", ()) or ())
    if len(points) < 3:
        return None
    cutoff = now - dt.timedelta(minutes=float(window_min))
    window = [(at, px) for at, px in points if at >= cutoff and px > 0]
    if len(window) < 3:
        # Too thin to describe a move. Unknown is not zero, and a shock
        # declared from two ticks is a feed artefact more often than a shock.
        return None
    # **A shock read from a trail nobody fed was published as current.**
    # `SpotTrail.trend` gained this cut-off (A2-4) after a chain outage went on
    # reporting a move 13 minutes after the last reading; this reads the same
    # points and was left without it, so an outage straight after a >2% move
    # kept the dashboard's shock chip lit for up to the whole window. The
    # trail's own `STALE_AFTER_S`, not a second number, so the chip and the
    # hold logic go quiet on the same reading. On a cycle whose fetch worked
    # the engine notes and this reads on the same `now`, so it cannot bind.
    stale_after_s = float(getattr(trail, "STALE_AFTER_S", 120.0))
    if (now - window[-1][0]).total_seconds() > stale_after_s:
        return None
    reference, spot = window[0][1], window[-1][1]
    if reference <= 0:
        return None
    move = (spot - reference) / reference
    if abs(move) < float(threshold):
        return None
    return ShockReading(direction="up" if move > 0 else "down", move=move,
                        window_min=float(window_min), spot=spot,
                        reference=reference)
