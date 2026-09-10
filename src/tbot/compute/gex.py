"""Gamma exposure.

    GEX_contract = gamma_per_share * open_interest * 100 * spot^2 * 0.01
                   signed +1 for calls, -1 for puts

The result is dollars of dealer hedging flow per 1% move under the convention
that dealers are short calls and long puts.

**That convention is a model, not an observation.** For a single name it can
invert: heavy covered-call selling or put hedging by customers flips the sign of
real dealer positioning. Every output of this module is labelled model output,
and nothing downstream treats it as measured fact (EC, sign-convention ambiguity).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

from tbot.compute.greeks import bs_gamma
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.rates import current_rate

__all__ = [
    "MIN_DTE_DAYS",
    "GammaRegime",
    "GexResult",
    "RegimeRead",
    "StrikeGex",
    "Walls",
    "compute_gex",
    "contract_gex",
    "flip_sensitivity",
    "gamma_profile",
    "read_gamma_regime",
    "walls_for_expiry",
    "zero_gamma_level",
]

# One business day, expressed in calendar days. Near-expiry gamma diverges as
# time approaches zero (EC-22), so time to expiry is floored before pricing.
# This value is a modelling choice with a visible effect on the flip level, not
# a fact about the market — see :func:`flip_sensitivity`.
MIN_DTE_DAYS = 365.0 / 262.0


def contract_gex(q: OptionQuote, spot: float) -> float:
    sign = 1.0 if q.right == "C" else -1.0
    return sign * q.gamma * q.open_interest * 100.0 * spot * spot * 0.01


@dataclass(frozen=True, slots=True)
class StrikeGex:
    strike: float
    call_gex: float
    put_gex: float

    @property
    def net(self) -> float:
        return self.call_gex + self.put_gex


@dataclass(frozen=True, slots=True)
class GexResult:
    spot: float
    total: float
    call_total: float
    put_total: float
    call_oi: float
    put_oi: float
    by_strike: list[StrikeGex]
    by_expiry: dict[object, float]
    contracts_used: int
    contracts_seen: int

    @property
    def call_wall(self) -> float | None:
        """Strike with the largest positive call gamma concentration."""
        if not self.by_strike:
            return None
        return max(self.by_strike, key=lambda s: s.call_gex).strike

    @property
    def put_wall(self) -> float | None:
        """Strike with the most negative put gamma concentration."""
        if not self.by_strike:
            return None
        return min(self.by_strike, key=lambda s: s.put_gex).strike

    @property
    def coverage(self) -> float:
        return self.contracts_used / self.contracts_seen if self.contracts_seen else 0.0


def compute_gex(snap: ChainSnapshot, spot: float | None = None) -> GexResult:
    """Aggregate gamma exposure from a snapshot's vendor greeks."""
    spot = snap.spot if spot is None else spot
    rows = snap.usable_for_gex()

    by_strike: dict[float, list[float]] = {}
    by_expiry: dict[object, float] = {}
    call_total = put_total = call_oi = put_oi = 0.0

    for q in rows:
        g = contract_gex(q, spot)
        cp = by_strike.setdefault(q.strike, [0.0, 0.0])
        if q.right == "C":
            cp[0] += g
            call_total += g
            call_oi += q.open_interest
        else:
            cp[1] += g
            put_total += g
            put_oi += q.open_interest
        by_expiry[q.expiry] = by_expiry.get(q.expiry, 0.0) + g

    strikes = [StrikeGex(k, v[0], v[1]) for k, v in sorted(by_strike.items())]
    return GexResult(
        spot=spot,
        total=call_total + put_total,
        call_total=call_total,
        put_total=put_total,
        call_oi=call_oi,
        put_oi=put_oi,
        by_strike=strikes,
        by_expiry=by_expiry,
        contracts_used=len(rows),
        contracts_seen=len(snap.quotes),
    )


def gamma_profile(
    snap: ChainSnapshot,
    asof,
    *,
    span: float = 0.12,
    points: int = 25,
    r: float | None = None,
    min_dte_days: float = MIN_DTE_DAYS,
    now: dt.datetime | None = None,
) -> list[tuple[float, float]]:
    """Net gamma exposure recomputed across a range of hypothetical spot levels.

    Gamma is recomputed with Black-Scholes at each level rather than reusing the
    vendor value, because vendor gamma is only valid at the current spot. Rows
    without a usable implied volatility are skipped (EC-29).

    ``r`` of ``None`` discounts at the rate the snapshot's own volatilities
    were solved at where the source recorded one, and otherwise at the measured
    Treasury curve for each contract's own tenor, or at the documented default
    when no curve is loaded. This recomputes gamma from the row's implied
    volatility, so it is exposed to the same solve/price mismatch the repricer
    is and it resolves it the same way. Measured on the 2026-09-03 book at
    09:50 ET, the 19 basis points between 4.00% and the 3.81% one-month rate
    published 2026-09-09 move the flip from $343.4511 to $343.4979: **4.7
    cents**, against the dollar of spread the ``min_dte_days`` floor produces
    on the same book. So the rate is not what decides this number -- but it is
    now read from one place rather than typed as a literal that cannot correct
    itself.

    ``min_dte_days`` floors time to expiry. This is a **modelling choice with a
    visible effect**: on the 2026-09-03 TSLA book, a 0.5-day floor puts the flip
    at $344.54 and a 1.39-day floor (one business day, the research default) puts
    it at $343.54. Near-expiry contracts carry enormous gamma, so the floor
    decides how much of tomorrow's expiry is allowed to dominate. Use
    :func:`flip_sensitivity` to report the range rather than a false-precision
    single number.

    ``now`` is the instant the profile is priced at, and supplying it is the
    correct call. Time to expiry is then continuous to the 16:00 Eastern
    expiration moment (CLAUDE.md 1), which is the only way the profile can
    express an option decaying through a session. Measured on this same
    2026-09-03 book with every quote held fixed and only the clock moved, the
    flip runs $343.77 at 09:45 ET, $344.04 at 12:00 and $344.53 at 15:55 -- 76
    cents of drift inside one session.

    Omitting it falls back to whole calendar days, which reports one figure for
    the whole session and is therefore up to six hours stale by the close. That
    fallback exists only because ``web/api.py`` and ``storage/history.py`` still
    call without a clock and one acceptance test pins the whole-day figure; it
    is not a supported reading and it should go once those three are moved over.
    :func:`read_gamma_regime` -- the read the trading loop actually consumes --
    supplies the snapshot's own observation instant.
    """
    rows = [q for q in snap.usable_for_gex() if q.iv > 0]
    spot = snap.spot
    # Time to expiry does not depend on the hypothetical spot, so it is solved
    # once per contract rather than once per contract per grid point: 25 points
    # over ~3,300 usable rows, times four floors in `flip_sensitivity`. The
    # rate is resolved on the same pass and for the same reason -- it depends
    # on the contract's tenor, never on the hypothetical spot.
    floor_years = min_dte_days / 365.0
    by_expiry: dict[dt.date, tuple[float, float]] = {}
    priced: list[tuple[OptionQuote, float, float]] = []
    for q in rows:
        if q.expiry not in by_expiry:
            t = (max(years_to_expiry(now, q.expiry), floor_years)
                 if now is not None
                 else max((q.expiry - asof).days, min_dte_days) / 365.0)
            if r is not None:
                rate = r
            elif q.expiry in snap.solved_rates:
                rate = snap.solved_rates[q.expiry]
            else:
                rate = current_rate(t, now=now)
            by_expiry[q.expiry] = (t, rate)
        t, rr = by_expiry[q.expiry]
        priced.append((q, t, rr))
    out: list[tuple[float, float]] = []
    for i in range(points):
        frac = -span + (2 * span) * i / (points - 1)
        s = spot * (1.0 + frac)
        total = 0.0
        for q, t, rr in priced:
            g = bs_gamma(s, q.strike, t, q.iv, rr)
            sign = 1.0 if q.right == "C" else -1.0
            total += sign * g * q.open_interest * 100.0 * s * s * 0.01
        out.append((s, total))
    return out


def zero_gamma_level(profile: list[tuple[float, float]]) -> float | None:
    """The spot level where net exposure crosses zero, by linear interpolation.

    Returns ``None`` when the profile does not change sign in range, which is a
    real answer, not a failure: it means the book is one-signed across the whole
    span examined.
    """
    for (s0, g0), (s1, g1) in pairwise(profile):
        if g0 == 0:
            return s0
        if g0 * g1 < 0:
            return s0 - g0 * (s1 - s0) / (g1 - g0)
    return None


def flip_sensitivity(
    snap: ChainSnapshot,
    asof,
    *,
    floors: tuple[float, ...] = (0.5, 1.0, MIN_DTE_DAYS, 2.0),
    **kwargs,
) -> dict[float, float | None]:
    """Flip level under several near-expiry conventions.

    Reported alongside the headline flip so a reader sees the modelling
    uncertainty instead of a number with false precision. ``kwargs`` reach
    :func:`gamma_profile` unchanged, ``now`` among them, so the whole band is
    priced on one clock.
    """
    return {
        floor: zero_gamma_level(gamma_profile(snap, asof, min_dte_days=floor, **kwargs))
        for floor in floors
    }


# ---------------------------------------------------------------- regime read
class GammaRegime(StrEnum):
    """Which side of the gamma flip the book sits on.

    ``UNKNOWN`` is a first-class answer, not a failure. Measured 2026-09-04:
    spot $353.25 with flip estimates spanning $351.41 to $354.28 depending only
    on the minimum-days-to-expiry floor. That range straddles spot, so the
    honest reading is that the regime cannot be determined, and a bot that
    picked one anyway would be inventing a signal.
    """

    POSITIVE = "positive"      # dealers dampen: moves fade, realised vol lower
    NEGATIVE = "negative"      # dealers amplify: moves extend, realised vol higher
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class RegimeRead:
    """The gamma regime, with the uncertainty that produced it.

    This is a **volatility** reading, not a directional one. Nothing here says
    whether the stock goes up. It says whether dealer hedging is likely to damp
    moves or extend them, which bears on whether buying premium makes sense and
    on how wide a target is realistic — never on which way to bet.
    """

    regime: GammaRegime
    spot: float
    flip: float | None
    flip_low: float | None
    flip_high: float | None
    net_gex: float
    coverage: float

    @property
    def distance(self) -> float | None:
        """Spot's distance from the flip, as a fraction. Negative means below."""
        if self.flip is None or not self.spot:
            return None
        return (self.spot - self.flip) / self.spot

    @property
    def uncertainty(self) -> float | None:
        """Width of the flip estimate as a fraction of spot."""
        if self.flip_low is None or self.flip_high is None or not self.spot:
            return None
        return (self.flip_high - self.flip_low) / self.spot

    @property
    def agrees(self) -> bool:
        """Whether the two independent measures of the regime agree.

        There are two, and they can disagree. The **flip level** comes from
        recomputing the gamma profile across spot levels with a minimum
        days-to-expiry floor; the **net GEX sign** is the raw sum of vendor
        gamma at the current spot. Measured 2026-09-04: spot sat 0.7% above the
        flip, implying positive gamma, while net GEX was -$101.8M, implying
        negative. Both are defensible and they cannot both be right.

        The repository rule is that a source contradicting itself has the
        contradiction recorded rather than resolved by preference, so this is
        surfaced and the reading is downgraded rather than picked.
        """
        if self.regime is GammaRegime.UNKNOWN:
            return False
        by_net = GammaRegime.POSITIVE if self.net_gex > 0 else GammaRegime.NEGATIVE
        return by_net is self.regime

    @property
    def is_certain(self) -> bool:
        """Certain only when a regime was determined AND both measures agree."""
        return self.regime is not GammaRegime.UNKNOWN and self.agrees

    def describe(self) -> str:
        if self.regime is GammaRegime.UNKNOWN:
            if self.flip is None:
                return "gamma regime unknown: no flip level in range"
            return (f"gamma regime unknown: flip ${self.flip_low:.2f}-${self.flip_high:.2f} "
                    f"straddles spot ${self.spot:.2f}")
        side = "above" if self.regime is GammaRegime.POSITIVE else "below"
        # The band goes out with every reading, not only when it straddles spot.
        # It was computed on every read and printed on none of them, so a
        # determined regime published a bare "flip at $350.00" and a reader had
        # no way to tell a tight estimate from one with a $2 modelling range
        # behind it -- which is the whole reason `flip_sensitivity` exists.
        band = ""
        if self.flip_low is not None and self.flip_high is not None:
            band = (f" [${self.flip_low:.2f}-${self.flip_high:.2f}"
                    f", {self.uncertainty or 0:.1%} of spot]")
        base = (f"{self.regime} gamma: spot ${self.spot:.2f} is {side} the flip "
                f"at ${self.flip:.2f}{band} ({abs(self.distance or 0):.1%} away), "
                f"dealers {'dampen' if self.regime is GammaRegime.POSITIVE else 'amplify'} moves")
        if not self.agrees:
            base += (f" — but net GEX is ${self.net_gex / 1e6:+.0f}M, which says the "
                     f"opposite; the two measures disagree")
        return base


def read_gamma_regime(
    snap: ChainSnapshot, asof: dt.date, *, spot: float | None = None,
) -> RegimeRead:
    """Determine the gamma regime, refusing to guess when the flip is imprecise.

    The flip level moves with the minimum-days-to-expiry floor, which is a
    modelling choice rather than a market fact. ``flip_sensitivity`` measures how
    much. When the resulting range straddles spot the regime is genuinely
    undetermined and ``UNKNOWN`` is returned.

    This is the canonical flip: one level, one band, priced at the instant the
    quotes were observed rather than at a whole-day granularity. ``web/api.py``
    and ``storage/history.py`` each still run their own ``zero_gamma_level``
    call, on a different grid and a whole-day clock, so three different flip
    numbers exist for one book; both should read this instead.
    """
    s = spot if spot is not None else snap.spot
    g = compute_gex(snap, s)
    # The snapshot's own timestamp, not the wall clock: the profile has to be
    # priced at the instant the quotes were observed, or a delayed feed is
    # decayed by however long it took to arrive.
    levels = [v for v in flip_sensitivity(snap, asof, now=snap.snapshot_ts).values()
              if v is not None]
    if not levels:
        return RegimeRead(GammaRegime.UNKNOWN, s, None, None, None, g.total, g.coverage)
    lo, hi = min(levels), max(levels)
    mid = sorted(levels)[len(levels) // 2]
    if lo <= s <= hi:
        regime = GammaRegime.UNKNOWN          # the estimate straddles spot
    elif s > hi:
        regime = GammaRegime.POSITIVE
    else:
        regime = GammaRegime.NEGATIVE
    return RegimeRead(regime, s, mid, lo, hi, g.total, g.coverage)


# ------------------------------------------------------------------- walls
@dataclass(frozen=True, slots=True)
class Walls:
    """Gamma concentration for **one** expiry.

    Pooling expiries destroys this. Measured 2026-09-04 at spot $353.25: pooled
    over all 21 expiries the call wall and the put wall were *both* $350, which
    says nothing at all, while the individual expiries gave call walls of $360
    (0 days), $400 (5 days) and $370 (7 days). A trade expiring this week does
    not care where January's gamma sits.
    """

    expiry: dt.date
    spot: float
    call_wall: float | None
    put_wall: float | None
    net: float

    @property
    def upside_room(self) -> float | None:
        """Fraction to the call wall, a natural take-profit ceiling."""
        if self.call_wall is None or not self.spot:
            return None
        return (self.call_wall - self.spot) / self.spot

    @property
    def downside_room(self) -> float | None:
        if self.put_wall is None or not self.spot:
            return None
        return (self.put_wall - self.spot) / self.spot


def walls_for_expiry(
    snap: ChainSnapshot, expiry: dt.date, *, spot: float | None = None,
) -> Walls:
    """Call and put walls for a single expiry."""
    s = spot if spot is not None else snap.spot
    calls: dict[float, float] = {}
    puts: dict[float, float] = {}
    net = 0.0
    for q in snap.usable_for_gex():
        if q.expiry != expiry:
            continue
        v = contract_gex(q, s)
        net += v
        (calls if q.right == "C" else puts)[q.strike] = (
            (calls if q.right == "C" else puts).get(q.strike, 0.0) + v
        )
    return Walls(
        expiry=expiry, spot=s,
        call_wall=max(calls, key=lambda k: calls[k]) if calls else None,
        put_wall=min(puts, key=lambda k: puts[k]) if puts else None,
        net=net,
    )
