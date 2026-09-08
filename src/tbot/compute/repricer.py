"""Repricing stale option quotes against a live underlying.

The problem this exists to solve, measured on real data: at 44.5% at-the-money
implied volatility a one-sigma TSLA move over 15 minutes is $2.05. On a
delta-0.50 contract with a $0.35 bid-ask, a 15-minute-stale quote is wrong by
about $103 per contract, which is roughly three times the entire spread. Trading
off the stale chain directly is therefore not viable.

The fix separates what decays fast from what decays slowly. Price moves in
minutes; implied volatility does not. So the volatility surface is taken from
the delayed chain and re-applied to a *live* spot.

Nothing here invents a quote. Every output carries the staleness it was derived
from and a widened band, and a caller that cannot meet its tolerance is expected
to refuse the trade rather than guess.
"""

from __future__ import annotations

import bisect
import datetime as dt
import math
from dataclasses import dataclass

from tbot.compute.greeks import binomial_put, bs_delta, bs_gamma, bs_price, implied_vol
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote

__all__ = ["RepricedQuote", "SurfacePoint", "VolSurface", "build_surface", "reprice"]


@dataclass(frozen=True, slots=True)
class SurfacePoint:
    expiry: dt.date
    right: str
    log_moneyness: float
    iv: float


class VolSurface:
    """Implied volatility by expiry and log-moneyness.

    Interpolation is linear in log-moneyness within an expiry, and nearest-expiry
    outside. Deliberately simple: a fancier fit would imply a precision the
    inputs do not support, since the source quotes are already 15 minutes old.
    """

    def __init__(self, points: list[SurfacePoint], asof: dt.date):
        self.asof = asof
        # Keyed by (expiry, right). Calls and puts at the same strike carry
        # materially different implied vols — observed up to a full volatility
        # point apart on TSLA wings — so averaging them drags every value toward
        # the other side's skew.
        self._by_key: dict[tuple[dt.date, str], list[tuple[float, float]]] = {}
        for p in points:
            self._by_key.setdefault((p.expiry, p.right), []).append((p.log_moneyness, p.iv))
        for k in self._by_key:
            self._by_key[k].sort()
        self._expiries = sorted({e for e, _ in self._by_key})

    @property
    def expiries(self) -> list[dt.date]:
        return list(self._expiries)

    def __len__(self) -> int:
        return sum(len(v) for v in self._by_key.values())

    def _nearest_expiry(self, expiry: dt.date) -> dt.date | None:
        if not self._expiries:
            return None
        return min(self._expiries, key=lambda e: abs((e - expiry).days))

    def iv_for(
        self, expiry: dt.date, log_moneyness: float, right: str = "C"
    ) -> float | None:
        """Interpolated implied volatility for one side, or ``None``.

        Calls and puts are looked up separately. At the same strike their
        implied volatilities differ materially, observed up to a full volatility
        point apart on TSLA wings, so blending them drags every value toward the
        other side's skew.
        """
        key = (expiry, right)
        if key not in self._by_key:
            nearest = self._nearest_expiry(expiry)
            if nearest is None:
                return None
            key = (nearest, right)
            if key not in self._by_key:
                return None
        curve = self._by_key[key]
        if not curve:
            return None
        xs = [x for x, _ in curve]
        if log_moneyness <= xs[0]:
            return curve[0][1]
        if log_moneyness >= xs[-1]:
            return curve[-1][1]
        i = bisect.bisect_left(xs, log_moneyness)
        x0, y0 = curve[i - 1]
        x1, y1 = curve[i]
        if x1 == x0:
            return y0
        w = (log_moneyness - x0) / (x1 - x0)
        return y0 + w * (y1 - y0)


def build_surface(
    snap: ChainSnapshot, asof: dt.date, *, recompute: bool = False, r: float = 0.04
) -> VolSurface:
    """Extract a volatility surface from a chain snapshot.

    By default the vendor's implied volatility is used. With ``recompute`` the
    value is solved from the quoted mid instead, which is slower but does not
    inherit whatever convention the vendor used.
    """
    points: list[SurfacePoint] = []
    for q in snap.usable_for_repricing():
        if not q.is_standard:
            continue
        iv = q.iv
        if recompute:
            t = years_to_expiry(snap.snapshot_ts, q.expiry)
            iv = implied_vol(q.mid, snap.spot, q.strike, t, q.right, r) or 0.0
        if iv <= 0:
            continue
        points.append(
            SurfacePoint(
                expiry=q.expiry,
                right=q.right,
                log_moneyness=math.log(q.strike / snap.spot),
                iv=iv,
            )
        )
    return VolSurface(points, asof)


@dataclass(frozen=True, slots=True)
class RepricedQuote:
    """A theoretical value derived from a live spot and a stale surface."""

    occ_symbol: str
    theo: float
    delta: float
    gamma: float
    iv_used: float
    spot_used: float
    stale_bid: float
    stale_ask: float
    staleness_s: float
    buffer: float

    @property
    def band(self) -> tuple[float, float]:
        """The price range a limit order should stay inside."""
        return (self.theo - self.buffer, self.theo + self.buffer)

    @property
    def drift_from_stale_mid(self) -> float | None:
        """How far the repriced value moved from the stale quote.

        This is the number that justifies the whole module: when it exceeds the
        spread, the stale quote was unusable.
        """
        if self.stale_bid <= 0 or self.stale_ask <= 0:
            return None
        return self.theo - (self.stale_bid + self.stale_ask) / 2.0

    def limit_price(self, side: str, aggression: float = 0.5) -> float:
        """A limit price inside the band.

        ``aggression`` 0 sits at the passive edge, 1 at the aggressive edge.
        Rounded to the valid tick: $0.01 below $3.00, $0.05 at or above (EC-19).
        """
        lo, hi = self.band
        px = lo + (hi - lo) * (aggression if side == "buy" else 1.0 - aggression)
        return round_to_tick(px)

    def marketable_limit(self, side: str, *, crossing: float = 0.5) -> float | None:
        """The limit needed to actually fill, or ``None`` if that is above fair value.

        This is where the model earns its keep. To buy, you must pay roughly the
        mid plus part of the half-spread. If that price sits outside the
        repriced band, the market is asking more than the contract is worth and
        the honest answer is not to trade, rather than to pay up and call it a
        fill.

        Returning ``None`` is a normal outcome, not an error. On a thin book it
        will happen often.
        """
        if self.stale_bid <= 0 or self.stale_ask <= 0:
            return None
        mid = (self.stale_bid + self.stale_ask) / 2.0
        half = (self.stale_ask - self.stale_bid) / 2.0
        needed = mid + half * crossing if side == "buy" else mid - half * crossing
        lo, hi = self.band
        if side == "buy" and needed > hi:
            return None
        if side == "sell" and needed < lo:
            return None
        # Round in the direction that preserves executability, then re-check the
        # band: rounding up must not push a buy above fair value.
        px = round_to_tick(needed, "up" if side == "buy" else "down")
        if side == "buy" and px > hi:
            return None
        if side == "sell" and px < lo:
            return None
        return px


def tick_size(price: float) -> float:
    """US option tick: $0.01 below $3.00, $0.05 at or above (EC-19)."""
    return 0.01 if price < 3.00 else 0.05


def round_to_tick(price: float, direction: str = "nearest") -> float:
    """Round to a valid tick.

    ``direction`` matters for a limit that must actually execute. Rounding a buy
    limit to the *nearest* tick can land it a cent below the price needed to
    fill, so the order rests forever while the strategy believes it is in the
    market. A buy rounds up and a sell rounds down.
    """
    import math

    t = tick_size(price)
    if direction == "up":
        return round(math.ceil(price / t) * t, 2)
    if direction == "down":
        return round(math.floor(price / t) * t, 2)
    return round(round(price / t) * t, 2)


def _as_datetime(day: dt.date) -> dt.datetime:
    """Midday Eastern, used only when a caller supplies a date and no instant."""
    from tbot.market_calendar import ET as _ET

    return dt.datetime.combine(day, dt.time(12), tzinfo=_ET)


def reprice(
    quote: OptionQuote,
    *,
    surface: VolSurface,
    live_spot: float,
    asof: dt.date,
    staleness_s: float,
    now: dt.datetime | None = None,
    r: float = 0.04,
    buffer_floor: float = 0.02,
    staleness_penalty_per_min: float = 0.02,
    model_error_abs: float = 0.20,
    model_error_relative: float = 0.02,
    american_puts: bool = True,
) -> RepricedQuote | None:
    """Reprice one contract at ``live_spot`` using the stale surface.

    Returns ``None`` when the surface cannot supply a volatility, rather than
    falling back to a guess.

    The buffer covers three uncertainties: the spread, the staleness of the
    snapshot, and the model's own error against the market. The third matters:
    without it the bot rejected contracts it was mispricing by less than its own
    measured accuracy, which is not conservatism but noise.

    ``model_error_abs`` and ``model_error_relative`` default to the measured
    values, a $0.20 median absolute error or 2% of premium across 255 liquid TSLA
    contracts. These are the numbers the live calibration loop updates as real
    fills accumulate.
    """
    log_m = math.log(quote.strike / live_spot)
    iv = surface.iv_for(quote.expiry, log_m, quote.right)
    if not iv or iv <= 0:
        return None

    t = years_to_expiry(now or _as_datetime(asof), quote.expiry)
    if quote.right == "P" and american_puts:
        theo = binomial_put(live_spot, quote.strike, t, iv, r)
    else:
        theo = bs_price(live_spot, quote.strike, t, iv, quote.right, r)

    half_spread = (quote.ask - quote.bid) / 2.0 if quote.mid is not None else 0.0
    age_min = max(staleness_s, 0.0) / 60.0
    # Three sources of uncertainty, all of which must fit inside the band:
    #   1. the spread itself
    #   2. staleness, which grows with the age of the snapshot
    #   3. the model's own error against the market
    # Leaving out the third made the bot reject contracts it was mispricing by
    # less than its own measured accuracy. Measured on 255 liquid TSLA contracts:
    # median absolute error $0.21, 75th percentile $0.39, or about 2% of premium.
    model_error = max(model_error_abs, theo * model_error_relative)
    buffer = (
        max(half_spread, buffer_floor)
        + theo * staleness_penalty_per_min * age_min / 100.0
        + model_error
    )

    return RepricedQuote(
        occ_symbol=quote.occ_symbol,
        theo=theo,
        delta=bs_delta(live_spot, quote.strike, t, iv, quote.right, r),
        gamma=bs_gamma(live_spot, quote.strike, t, iv, r),
        iv_used=iv,
        spot_used=live_spot,
        stale_bid=quote.bid,
        stale_ask=quote.ask,
        staleness_s=staleness_s,
        buffer=buffer,
    )
