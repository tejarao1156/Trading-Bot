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
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW",
    "DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW",
    "DEFAULT_PREMARKET_VOLUME_RATIO_THRESHOLD",
    "DEFAULT_THRESHOLD",
    "DEFAULT_WINDOW_MIN",
    "IntradayVolumeFlag",
    "PremarketVolumeFlag",
    "ShockReading",
    "intraday_volume_baseline",
    "premarket_volume_baseline",
    "read_intraday_volume_flag",
    "read_premarket_volume_flag",
    "read_shock",
]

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


# --------------------------------------------------- BACKLOG.md 5c.2 (PRD A.2)

DEFAULT_PREMARKET_VOLUME_RATIO_THRESHOLD = 8.0
"""Pre-market volume at or above this multiple of "normal" is flagged.

From `docs/PRD-shock-detector.md` section 3: the one precursor out of 316
tested that survived an out-of-sample split -- pre-market volume >= 8x normal
lifts shock-day probability from 9.8% to 42.8% (48.1% -> 35.9% out of sample).
It predicts THAT a large move happens, never WHICH WAY, which is why this is a
separate daily flag rather than a `shock_up`/`shock_down` reading.
"""

DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW = 20
"""Trailing sessions averaged for "normal".

ASSUMPTION, not specified by the backlog item or by the PRD, which measured its
9.8%->42.8% lift without stating a window. Twenty (about a calendar month of
sessions) is chosen to smooth one unusual morning without reaching back into a
regime that no longer applies -- CLAUDE.md section 5's "any rate fitted across
the whole sample is a blend of regimes that no longer exist" applies here too,
and PRD section 6.5 measured a 31x swing in this bot's own shock rate between
2019 and 2020. Below this many valid prior sessions there is no "normal" yet,
so :func:`premarket_volume_baseline` returns ``None`` rather than averaging a
handful of days.
"""


@dataclass(frozen=True, slots=True)
class PremarketVolumeFlag:
    """One day's pre-market-volume-versus-normal reading.

    Carries no direction -- it predicts THAT a shock happens, never WHICH WAY --
    so it is recorded by :mod:`tbot.storage.premarket_volume_flag` as its own
    daily row beside the shock detector's `signal_reading` grading, never
    inside it.
    """

    premarket_volume: float
    baseline_volume: float
    ratio: float
    threshold: float

    @property
    def flagged(self) -> bool:
        """Never stored independently of ``ratio``, so it cannot disagree with it."""
        return self.ratio >= self.threshold

    def describe(self) -> str:
        return (f"{self.ratio:.1f}x normal ({self.premarket_volume:,.0f} vs "
                f"{self.baseline_volume:,.0f} shares) "
                f"{'FLAGGED' if self.flagged else 'normal'}")


def premarket_volume_baseline(
        history: Sequence[float | None], *,
        window: int = DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW) -> float | None:
    """The trailing mean "normal" pre-market volume, or ``None`` below the window.

    ``history`` is the caller's own trailing slice of prior sessions' recorded
    pre-market volume -- order does not matter to a mean. Every missing or
    non-positive entry is dropped before counting: a zero pre-market volume is
    almost always a feed gap, not a quiet morning, and must not drag "normal"
    down (the same reasoning :mod:`tbot.data.bars` applies to a zero volume bar).

    Fewer than ``window`` valid entries is reported as ``None`` ("insufficient"),
    never as a number computed from whatever happened to be on disk -- unknown
    is not zero, and a "normal" asserted from three days is not normal.
    """
    values = [float(v) for v in history if v is not None and v > 0]
    if len(values) < max(1, int(window)):
        return None
    return sum(values) / len(values)


def read_premarket_volume_flag(
        premarket_volume: float | None, baseline_volume: float | None, *,
        threshold: float = DEFAULT_PREMARKET_VOLUME_RATIO_THRESHOLD
        ) -> PremarketVolumeFlag | None:
    """Is today's pre-market volume unusual against "normal"? ``None`` when it
    cannot be answered, never a number invented to fill the gap.

    Pure arithmetic: no clock, no trail and no look-ahead -- unlike
    :func:`read_shock` this never reads a point series, so there is no "ends
    now" boundary to get wrong. ``None`` when either input is missing or not a
    positive number: unknown is not zero, and a ratio computed against an
    invented volume would misreport exactly the mornings this flag exists to
    catch.
    """
    if premarket_volume is None or baseline_volume is None:
        return None
    if premarket_volume <= 0 or baseline_volume <= 0 or threshold <= 0:
        return None
    return PremarketVolumeFlag(
        premarket_volume=float(premarket_volume),
        baseline_volume=float(baseline_volume),
        ratio=float(premarket_volume) / float(baseline_volume),
        threshold=float(threshold))


# ---------------------------------------------------- VOLUME-ADX-29-OCT (research, not yet wired)

DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW = 20
"""Trailing sessions averaged for the intraday "normal", mirroring
:data:`DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW`'s own reasoning: a month smooths one unusual
morning without reaching into a regime that no longer applies."""


@dataclass(frozen=True, slots=True)
class IntradayVolumeFlag:
    """One cycle's cumulative-volume-so-far-today versus "normal" at the same point in the
    session -- the research idea in
    docs/audit/research/integration-design-volume-adx-2026-10-29.md (an opening-range breakout
    gated on an unusually busy day), not :class:`PremarketVolumeFlag`'s question. Kept as its
    own, separately named type rather than reusing the premarket pair for a different quantity,
    because "premarket" in that pair's name would then be a lie.

    **Not wired into the live cycle as of 29 Oct 2026.** This is the reusable arithmetic a future
    pre-registered test needs; nothing in :mod:`tbot.app` or :mod:`tbot.shadow_learning.compute.opening_drive`
    calls it yet. Wiring it in needs a new historical-volume reader threaded through the live
    cycle (``app.py``, the highest-stakes file in this repository), which is deliberately a
    separate, later, reviewed change -- not rushed in beside this one.
    """

    cumulative_volume: float
    baseline_volume: float
    ratio: float
    threshold: float

    @property
    def flagged(self) -> bool:
        """Never stored independently of ``ratio``, so it cannot disagree with it."""
        return self.ratio >= self.threshold

    def describe(self) -> str:
        return (f"{self.ratio:.1f}x normal ({self.cumulative_volume:,.0f} vs "
                f"{self.baseline_volume:,.0f} shares) "
                f"{'FLAGGED' if self.flagged else 'normal'}")


def intraday_volume_baseline(
        history: Sequence[float | None], *,
        window: int = DEFAULT_INTRADAY_VOLUME_BASELINE_WINDOW) -> float | None:
    """The trailing mean "normal" cumulative volume by this point in the session, or ``None``
    below the window.

    ``history`` is the caller's own trailing slice of prior sessions' cumulative volume AT THE
    SAME MINUTE OF SESSION as today's reading -- aligning that is the caller's job, not this
    function's; order does not matter to a mean. Every missing or non-positive entry is dropped
    before counting, the same reasoning :func:`premarket_volume_baseline` and
    :mod:`tbot.data.bars` both apply to a zero volume. Fewer than ``window`` valid entries is
    ``None`` ("insufficient"), never a number computed from whatever happened to be on disk.
    """
    values = [float(v) for v in history if v is not None and v > 0]
    if len(values) < max(1, int(window)):
        return None
    return sum(values) / len(values)


def read_intraday_volume_flag(
        cumulative_volume: float | None, baseline_volume: float | None, *,
        threshold: float) -> IntradayVolumeFlag | None:
    """Is today's volume so far unusual against "normal" at this point in the session? ``None``
    when it cannot be answered, never a number invented to fill the gap.

    Pure arithmetic, mirroring :func:`read_premarket_volume_flag` exactly: ``None`` when either
    input is missing or not a positive number, or when ``threshold`` is not positive.
    """
    if cumulative_volume is None or baseline_volume is None:
        return None
    if cumulative_volume <= 0 or baseline_volume <= 0 or threshold <= 0:
        return None
    return IntradayVolumeFlag(
        cumulative_volume=float(cumulative_volume),
        baseline_volume=float(baseline_volume),
        ratio=float(cumulative_volume) / float(baseline_volume),
        threshold=float(threshold))
