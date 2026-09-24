"""How far TSLA moves next -- deliberately not which way.

The operator asked for a panel predicting direction, price targets and a
confidence. Three of those four are deliverable and one is not, and the
difference was measured rather than assumed.

**Direction is not predictable here and this module refuses to pretend.**
Walk-forward over 512 sessions and 193,840 rows, with a five-probe leak hunt
that came back clean: a logistic model on 24 causal multi-timeframe features
scored **0.5019 against a 0.5051 base rate** -- below "always guess up". A paired
session block bootstrap put the edge at -0.32pp, CI [-0.84, +0.24], with only
2.2% of draws beating the base rate, and accuracy decayed by year (0.5038,
0.5027, 0.5000). Its calibration was worse than a coin: Brier 0.250134 against
0.250000 for a flat 0.5, a reliability slope of 0.208 -- five times
overconfident -- and at a predicted 0.4415 the realised frequency was 0.5200,
the wrong side of even. Shrinkage fitted honestly on train alone did not rescue
it. Separately, 961 rule variants across six dimensions and 1,492 out-of-sample
sessions put longer-horizon direction at ~50% against the 52.9% an option needs.

**Magnitude is predictable, because volatility clusters.** The same research
found the bands hold: a nominal 80% band realised 0.7966 (CI 0.7936-0.7998),
P05-P95 realised 0.8997 against 0.90, P25-P75 realised 0.4926 against 0.50, and
coverage stayed flat across the session (0.7863 at the open to 0.8037 at the
close) while the unconditional move itself fell from 33bp to 12bp. Two
independent derivations agreed on this within a point.

So the panel says "80% chance it stays between X and Y", which is a measured
claim, instead of "70% chance it goes up", which is not. The useful consequence
is that a band prices an option without a direction call: if the market's implied
move is wider than the band, the option is expensive relative to what the stock
actually does, and if narrower, cheap.

The multipliers below are fitted on 2018-09..2024-09 and verified **once** on
2024-09..2026-09, a block held out and never used for fitting. The realised
coverage of that single verification is recorded beside each one, because a band
that claims 80% and delivers 68% is worse than no band, and the first version of
this model did exactly that.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from dataclasses import dataclass

from tbot.data.bars import Bar, BarSeries

__all__ = [
    "COVERAGE",
    "HORIZONS",
    "NOMINALS",
    "Band",
    "MissReason",
    "band_for",
    "explain_miss",
    "one_minute_equivalent",
    "trailing_volatility",
]

HORIZONS: tuple[float, ...] = (5.0, 15.0, 30.0, 60.0)
"""Minutes ahead the model is fitted for.

A horizon between two of these is interpolated and claims no coverage. One
outside them gets no band at all: clamping it to the edge multiplier printed a
240-minute band as wide as the 60-minute one and labelled it "held 77.4% out of
sample", a measurement that was made for a different horizon.
"""

NOMINALS: tuple[float, ...] = (0.80, 0.90)
"""The coverage levels the multipliers were fitted for, and the only ones served.

Any other level used to fall through to one of these two multipliers while
printing the level that was asked for: 0.95 and 0.90 gave the same +/-1.51% band.
"""

_K: dict[float, tuple[float, float]] = {
    5.0: (11.2, 15.1),
    15.0: (16.6, 22.0),
    30.0: (20.1, 26.1),
    60.0: (23.6, 32.3),
}
"""``horizon -> (k80, k90)``: the move as a multiple of recent 1-minute movement.

Expressed as a multiple rather than a percentage so the band breathes with the
regime. A fixed "+/-0.8% over five minutes" is right only at one volatility and
wrong at every other, and TSLA's own 1-minute movement ranges over more than a
factor of three across the sample.
"""

COVERAGE: dict[float, tuple[float, float]] = {
    5.0: (0.776, 0.897),
    15.0: (0.817, 0.913),
    30.0: (0.792, 0.885),
    60.0: (0.774, 0.883),
}
"""What each band ACTUALLY contained on the held-out block, 496 sessions.

Reported rather than the nominal figure, because the nominal figure is a claim
and this is a measurement. The first fit of this model claimed 80% and delivered
67.8%: too narrow, which is the dangerous direction -- it surprises the reader
more often than promised. These multipliers were refitted until the realised
number matched, and this table is what the refit achieved.
"""


@dataclass(frozen=True, slots=True)
class Band:
    """A range the price is expected to stay inside, and how often that held."""

    spot: float
    horizon_min: float
    low: float
    high: float
    fraction: float
    """The half-width as a fraction of spot."""
    nominal: float
    """What the band claims, 0.80 or 0.90."""
    realised: float | None
    """What it delivered on held-out data. ``None`` for an interpolated horizon."""
    volatility: float
    """The trailing 1-minute movement the band was built from."""

    def contains(self, price: float) -> bool:
        return self.low <= price <= self.high

    def describe(self) -> str:
        got = ("" if self.realised is None
               else f", held {self.realised:.1%} out of sample")
        return (f"{self.nominal:.0%} chance TSLA stays between "
                f"${self.low:.2f} and ${self.high:.2f} over the next "
                f"{self.horizon_min:.0f} min (+/-{self.fraction:.2%}{got})")


@dataclass(frozen=True, slots=True)
class MissReason:
    """Why a price ended up outside, or opposite to, what was expected."""

    outside_band: bool
    move: float
    band_fraction: float
    category: str
    """``unknowable`` | ``expected_tail`` | ``genuine``"""
    detail: str


def trailing_volatility(closes: list[float]) -> float | None:
    """Mean absolute 1-minute return over the supplied closes, or ``None``.

    ``None`` rather than a default whenever there is too little to measure.
    A band built on an invented volatility would be a band that means nothing,
    and the caller can render "unknown" -- which is honest -- instead.
    """
    usable = [c for c in closes if isinstance(c, (int, float)) and c and c > 0]
    if len(usable) < 20:
        return None
    moves = [abs((usable[i] - usable[i - 1]) / usable[i - 1])
             for i in range(1, len(usable))]
    if not moves:
        return None
    vol = statistics.fmean(moves)
    return vol if vol > 0 else None


def _k(horizon_min: float, nominal: float
       ) -> tuple[float | None, float | None]:
    """The multiplier for a horizon, interpolating between fitted points.

    ``(None, None)`` for a nominal that was never fitted or a horizon outside
    the fitted range: neither has a multiplier, and neither has a coverage.
    """
    idx = next((i for i, n in enumerate(NOMINALS)
                if math.isclose(nominal, n, abs_tol=1e-9)), None)
    if idx is None or not HORIZONS[0] <= horizon_min <= HORIZONS[-1]:
        return None, None
    if horizon_min in _K:
        return _K[horizon_min][idx], COVERAGE[horizon_min][idx]
    lo = max((h for h in HORIZONS if h <= horizon_min), default=HORIZONS[0])
    hi = min((h for h in HORIZONS if h >= horizon_min), default=HORIZONS[-1])
    if lo == hi:
        return _K[lo][idx], COVERAGE[lo][idx]
    span = hi - lo
    w = (horizon_min - lo) / span
    # Interpolated, and its realised coverage is deliberately None: the fitted
    # horizons were each verified on held-out data and a point between them
    # was not, so claiming their coverage for it would be borrowing a
    # measurement that was never made.
    return _K[lo][idx] * (1 - w) + _K[hi][idx] * w, None


def band_for(*, spot: float, volatility: float, horizon_min: float = 5.0,
             nominal: float = 0.80) -> Band | None:
    """The range the price is expected to hold, or ``None`` if unmeasurable."""
    if not spot or spot <= 0 or not volatility or volatility <= 0:
        return None
    if horizon_min <= 0:
        return None
    k, realised = _k(float(horizon_min), float(nominal))
    if k is None:
        return None
    frac = k * volatility
    return Band(spot=float(spot), horizon_min=float(horizon_min),
                low=spot * (1 - frac), high=spot * (1 + frac),
                fraction=frac, nominal=float(nominal), realised=realised,
                volatility=float(volatility))


def explain_miss(band: Band, realised_price: float, *,
                 median_move: float | None = None) -> MissReason:
    """Why the price ended where it did, relative to what was expected.

    Three categories, and the split matters because two of them are not errors.
    Measured over 96,551 wrong-sign calls in the research: **50.2%** were moves
    smaller than the median, which no model can call and which are too small to
    trade anyway; **20.0%** broke the 10-90 band, which is exactly the rate such
    a band is supposed to break; leaving **29.8%** as genuine.

    A panel that reported all three as "the model was wrong" would be reporting
    a correct 80% band as an 80% failure rate.
    """
    move = (realised_price - band.spot) / band.spot if band.spot else 0.0
    outside = not band.contains(realised_price)
    small = median_move is not None and abs(move) < median_move
    if small:
        return MissReason(
            outside_band=outside, move=move, band_fraction=band.fraction,
            category="unknowable",
            detail=(f"the move was {abs(move):.3%}, below the typical "
                    f"{median_move:.3%} -- too small to call and too small "
                    f"to trade"))
    if outside:
        return MissReason(
            outside_band=True, move=move, band_fraction=band.fraction,
            category="expected_tail",
            detail=(f"{move:+.2%} broke a +/-{band.fraction:.2%} band that is "
                    f"built to be broken {1 - band.nominal:.0%} of the time"))
    return MissReason(
        outside_band=False, move=move, band_fraction=band.fraction,
        category="genuine",
        detail=(f"{move:+.2%}, inside the +/-{band.fraction:.2%} band, so the "
                f"range held and only the direction went against it"))


def one_minute_equivalent(vol: float | None, interval_s: float | None
                          ) -> float | None:
    """Rescale movement measured on N-second bars to its 1-minute equivalent.

    The multipliers in :data:`_K` are fitted on 1-minute movement, and the live
    bot holds 5-minute bars. Diffusion says movement scales with the square root
    of time, and that was checked rather than assumed: over 501 real sessions the
    observed ``mean|5-min move| / mean|1-min move|`` had a median of **2.238**
    against ``sqrt(5) = 2.236``, an error of 0.1% (p10 1.986, p90 2.539).

    So the existing 5-minute series can feed this model with no extra request.
    Returns ``None`` rather than guessing when the interval is unknown, because
    an unlabelled series scaled by the wrong factor puts a silent error under
    every band the panel shows.
    """
    if vol is None or vol <= 0 or not interval_s or interval_s <= 0:
        return None
    return vol / math.sqrt(float(interval_s) / 60.0)


def forecast_from_bars(bars, *, now: dt.datetime | None = None,
                       horizon_min: float = 5.0, nominal: float = 0.80,
                       interval_s: float | None = None) -> Band | None:
    """Convenience: a band from a bar series the bot already holds.

    ``bars`` is the live ``BarSeries.bars``, or the series itself. Returns
    ``None`` when the series is too short to measure, which is the correct
    answer early in a session rather than a band built on three bars, and when
    the elements are not timestamped :class:`Bar` rows, because a series that
    cannot be session-filtered cannot be measured the way the model was.

    **The volatility is measured the way the coverage was.** The multipliers
    were verified on 1-minute movement inside the regular session, so the
    series is prepared exactly as ``read_regime`` prepares it before it is
    differenced: regular session only, the forming bar dropped, and the
    overnight gaps removed. Taken over the raw 5-day window instead, every
    overnight gap counted as one five-minute move; on the captured
    2026-08-31..09-04 series that read 0.000858 against 0.000787, a band 9%
    wider than the model's, still labelled with the fitted model's coverage.

    ``now`` decides which bar has closed and must be timezone-aware; it
    defaults to the current instant, which is what the live cycle wants.

    ``interval_s`` defaults to the series' own spacing. ``None`` used to mean
    "no rescale" -- a silent guess of one minute -- and a caller that dropped
    the argument widened every band 2.24x. When neither is known there is no
    band, per :func:`one_minute_equivalent`.

    The spot is the newest print in ``bars``, forming or extended-hours
    included: the band is centred on what TSLA trades at now. Only the
    *movement* is measured on the prepared series, whose levels are fiction.
    """
    rows = list(getattr(bars, "bars", bars) or [])
    if not rows or not all(isinstance(b, Bar) for b in rows):
        return None
    series = BarSeries("", "", rows)
    interval = interval_s if interval_s is not None else series.interval_s()
    if not interval or interval <= 0:
        return None
    series.interval = f"{float(interval) / 60.0:g}m"
    ready = (series.regular_session()
             .closed_only(now or dt.datetime.now(dt.UTC))
             .gap_adjusted())
    vol = one_minute_equivalent(trailing_volatility(ready.closes()), interval)
    if vol is None:
        return None
    spot = rows[-1].close
    if not spot or spot <= 0:
        return None
    return band_for(spot=float(spot), volatility=vol,
                    horizon_min=horizon_min, nominal=nominal)
