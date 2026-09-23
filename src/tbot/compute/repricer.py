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
from tbot.data.rates import DEFAULT_RATE, merge_source, rate_basis

__all__ = ["RepricedQuote", "SurfacePoint", "VolSurface", "build_surface", "reprice"]

# 252 sessions of 390 minutes. Intraday moves are measured on trading time,
# which is the clock on which the $2.05 one-sigma 15-minute TSLA move quoted
# above reproduces from 44.5% implied volatility.
_TRADING_MINUTES_PER_YEAR = 252.0 * 390.0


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

    def __init__(self, points: list[SurfacePoint], asof: dt.date, *,
                 solved_rates: dict[dt.date, float] | None = None,
                 solved_rate_source: str | None = None):
        self.asof = asof
        self.solved_rates = dict(solved_rates or {})
        """The rate each expiry's implied volatility was solved at, if known.

        Empty when the volatilities are a vendor's own, solved at a rate the
        vendor does not publish. :func:`reprice` prices back at this number
        wherever it exists, which is what keeps the solve and the price on one
        rate even though the live curve moves under them.
        """
        self.solved_rate_source = solved_rate_source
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
    snap: ChainSnapshot, asof: dt.date, *, recompute: bool = False,
    r: float | None = None
) -> VolSurface:
    """Extract a volatility surface from a chain snapshot.

    By default the vendor's implied volatility is used. With ``recompute`` the
    value is solved from the quoted mid instead, which is slower but does not
    inherit whatever convention the vendor used.

    ``r`` is the rate the implied volatility is *solved* at, and ``None`` means
    the measured Treasury curve at each contract's own tenor
    (:func:`tbot.data.rates.rate_basis`), falling back to the documented 4.00%
    default when no curve is loaded. Whatever this solves at, :func:`reprice`
    must price back at, and the surface carries the rate out so that it can:
    measured on the 2026-09-03 capture rebuilt the way ``nasdaq_chain`` builds
    a book, solving and pricing at the same rate makes the choice between 4.00%
    and the 3.81% curve worth a median **$0.0001 per contract**, while solving
    at one and pricing at the other is worth **$1.50** -- of pure error, since
    the pair no longer reproduces the market's own mid at all ($0.05 per
    contract away from it, against $1.52 mismatched). The rate is the same
    class of hazard as the American-put branch below, and for the same reason.

    Without ``recompute`` the volatilities are the vendor's own and this
    function has nothing to solve. It then carries out whatever rate the
    *source* recorded on the snapshot -- ``nasdaq_chain`` solves its own book
    and says at what rate -- and nothing at all for a vendor that solved its
    own volatilities and did not publish a rate.
    """
    points: list[SurfacePoint] = []
    solved: dict[dt.date, float] = {}
    source: str | None = None
    if not (math.isfinite(snap.spot) and snap.spot > 0.0):
        # No price for the stock is no surface, not a ZeroDivisionError out of
        # `build_view`. `parse_cboe` now refuses such a book where it is made;
        # this covers every other parser. An empty surface is the existing
        # "cannot supply a volatility" answer, and `reprice` returns None on it.
        return VolSurface([], asof)
    if recompute:
        # One resolution per expiry rather than per contract: the tenor, and so
        # the rate, depends on the expiry alone.
        source = "caller" if r is not None else None
        for expiry in {q.expiry for q in snap.usable_for_repricing()}:
            t = years_to_expiry(snap.snapshot_ts, expiry)
            if r is not None:
                solved[expiry] = r
            else:
                basis = rate_basis(t, now=snap.snapshot_ts)
                solved[expiry] = basis.rate
                source = merge_source(source, basis.source)
    else:
        solved, source = dict(snap.solved_rates), snap.solved_rate_source
    for q in snap.usable_for_repricing():
        if not q.is_standard:
            continue
        iv = q.iv
        if recompute:
            t = years_to_expiry(snap.snapshot_ts, q.expiry)
            iv = implied_vol(q.mid, snap.spot, q.strike, t, q.right,
                             solved[q.expiry]) or 0.0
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
    return VolSurface(points, asof, solved_rates=solved,
                      solved_rate_source=source)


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

    rate_used: float = DEFAULT_RATE
    """The risk-free rate this value was discounted at."""

    rate_source: str = "default"
    """Where that rate came from.

    ``"treasury"`` for a published curve point, ``"default"`` for the
    documented constant, ``"caller"`` for a rate the caller passed in, and
    ``"mixed"`` for a surface whose expiries did not all resolve the same way.

    Provenance travels with the result. A theoretical value built on the
    documented constant is not the same claim as one built on the published
    curve, and nothing downstream should have to guess which it received.
    """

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
        Rounded to the valid tick: $0.01 below $3.00, $0.05 at or above (EC-19),
        and in the direction that fills -- a buy up, a sell down, exactly as
        :meth:`marketable_limit` does. The nearest tick can land a buy a cent
        short, and that order rests forever while the strategy believes it is
        in the market. A price already on a tick is not moved.
        """
        lo, hi = self.band
        px = lo + (hi - lo) * (aggression if side == "buy" else 1.0 - aggression)
        return round_to_tick(px, "up" if side == "buy" else "down")

    def marketable_limit(self, side: str, *, crossing: float = 1.0) -> float | None:
        """The limit needed to actually fill, or ``None`` if that is above fair value.

        This is where the model earns its keep. To buy, you must pay the mid plus
        the half-spread -- the displayed ask. If that price sits outside the
        repriced band, the market is asking more than the contract is worth and
        the honest answer is not to trade, rather than to pay up and call it a
        fill.

        ``crossing`` multiplies the *half* spread, the same meaning it carries in
        ``SimulatedBroker`` and in ``OptionQuote.round_trip_friction()``. It
        defaulted to 0.5 here while the simulator charges 1.0, so the limit asked
        for the mid plus a quarter of the spread against a fill at the ask and
        landed short. Measured across the 4,505 repriceable contracts in the
        2026-09-03 Cboe capture: 4,369 were issued a limit and 113 of them, 2.6%,
        reached the ask. The other 4,256 rest forever while the strategy believes
        it is in the market, so they never fill, never resolve, never become
        lessons, and never reach the thirty-observation sample floor.

        The simulator is not the side that moves. Its 1.0 is what every cost gate
        is calibrated against; lowering it would rebate half the spread, which is
        the flattery the simulator exists to refuse. Nor does crossing more mean
        paying more than fair value: the band below is what stops that, and on
        the same capture it turned away 337 contracts at 1.0 against 136 at 0.5.

        Returning ``None`` is a normal outcome, not an error. On a thin book it
        will happen often.
        """
        if self.stale_bid <= 0 or self.stale_ask <= 0:
            return None

        # Uncertainty wider than the price is not a wide band, it is no price.
        #
        # Raising `crossing` to 1.0 was right -- the limit has to reach what the
        # simulator fills at -- and honestly sizing the staleness term was right
        # too. Together they killed the guard this method exists to be: measured
        # on the 2026-09-03 capture, **0 of 4,505** repriceable contracts were
        # refused as overpriced, with a median buffer of $5.03 against contracts
        # routinely worth $3. A band wider than the premium cannot be exceeded
        # by any market price, so "the market is asking more than this is worth"
        # became unsayable.
        #
        # The honest reading of a buffer that large is not licence: it is that
        # the contract cannot be priced from this data at all, and an
        # unpriceable contract is refused, which is what the rest of this system
        # already does with one. On the same capture this refuses 604 of 4,505
        # and leaves 3,901 tradeable, so the gate bites without closing the book.
        if self.theo <= 0 or self.buffer > self.theo:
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

    A price already on a tick is returned unchanged in every direction. That has
    to be forced, because ``0.29 / 0.01`` is 28.999999999999996 in binary
    floating point: ``math.floor`` took an on-tick $0.29 sell limit to $0.28, a
    full tick and $1 a contract, and ``math.ceil`` took a $0.28 buy limit to
    $0.29. Swept over the valid grid, 145 of the 299 penny and nickel prices
    below $20 moved a full tick down and 10 moved a full tick up.
    """
    t = tick_size(price)
    n = price / t
    # A thousandth of a tick: far tighter than anything an exchange can quote,
    # far wider than the representation error above.
    if abs(n - round(n)) < 1e-3:
        n = float(round(n))
    if direction == "up":
        return round(math.ceil(n) * t, 2)
    if direction == "down":
        return round(math.floor(n) * t, 2)
    return round(round(n) * t, 2)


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
    r: float | None = None,
    buffer_floor: float = 0.02,
    staleness_sigmas: float = 1.0,
    model_error_abs: float = 0.20,
    model_error_relative: float = 0.02,
    american_puts: bool = False,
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

    ``staleness_sigmas`` is how many standard deviations of underlying move the
    band must carry for the age of the snapshot. One is the size this module,
    PRD 6.6 and PRD-decision-loop 3.3 all measure and quote.

    ``r`` of ``None`` -- the default, and what every caller in ``app.py`` uses
    -- prices at **the rate this surface's implied volatilities were solved
    at**, when the surface knows it, and otherwise at the measured Treasury
    curve for this contract's own tenor, or at the documented 4.00% default
    when no curve is loaded. Which it was travels out on ``rate_used`` and
    ``rate_source``.

    Preferring the surface's own rate is the whole point rather than a detail.
    Re-reading the live curve here instead was worth a median $1.50 a contract
    of pure model error on a Nasdaq book solved at a different rate, and it
    reappears as a race even when both sides read the same curve, because the
    curve is refreshed on a background thread and moves at least twice a day.
    A rate the caller passes explicitly still wins over both: that is the
    escape hatch a research script needs, and it is also the one way left to
    reintroduce the mismatch, which is why it is labelled ``"caller"``.
    """
    if not (math.isfinite(live_spot) and live_spot > 0.0):
        # Measured unguarded on the 2026-09-03 capture: zero raised
        # ZeroDivisionError, a negative or infinite spot raised ValueError in
        # `math.log`, and NaN was worse -- it returned a RepricedQuote with
        # theo, buffer and delta all NaN, which every comparison guard passes.
        # None is this function's word for "cannot price this", never a guess.
        return None
    log_m = math.log(quote.strike / live_spot)
    iv = surface.iv_for(quote.expiry, log_m, quote.right)
    if not iv or iv <= 0:
        return None

    at = now or _as_datetime(asof)
    t = years_to_expiry(at, quote.expiry)
    if r is not None:
        rate_source = "caller"
    elif quote.expiry in surface.solved_rates:
        r = surface.solved_rates[quote.expiry]
        rate_source = surface.solved_rate_source or "caller"
    else:
        basis = rate_basis(t, now=at)
        r, rate_source = basis.rate, basis.source
    if quote.right == "P" and american_puts:
        # Off by default, and the reason is a measurement rather than a
        # preference.
        #
        # **The pricing model must match the model the volatility was solved
        # with.** Every implied vol on this surface was produced by inverting
        # the *European* `bs_price` -- `nasdaq_chain.py:181` and the Cboe path
        # both call `implied_vol`, which has no American branch. Pricing a put
        # back through an American binomial therefore adds the early-exercise
        # premium to a number that never had it removed, and the error is not
        # small.
        #
        # Measured on a live chain by repricing every quote at its *own* spot,
        # where the only correct answer is its own mid (877 puts, 919 calls):
        #
        #     american_puts=True    puts  median +$0.157  mean +$0.487
        #                                 p90 +$1.40      max +$3.63
        #     american_puts=False   puts  median +$0.000  mean +$0.015
        #     calls, either way           median +$0.000
        #
        # That is **+$15.65 per contract at the median** and up to +$363 on the
        # deep in-the-money puts where early exercise is worth most -- an
        # identity operation returning a number the market never printed, in
        # the direction that makes every put look cheap to sell and dear to
        # hold. It also broke the comparison the repricer exists for: scored
        # against the market's own later print, the full reprice lost to a
        # one-line delta shift on puts, $20.83 against $11.66.
        #
        # An American put genuinely is worth more than a European one -- this
        # repository's own greeks tests assert exactly that. The defect is the
        # *mismatch*, not the binomial. Pass True only with a surface solved by
        # American inversion, which nothing here currently produces.
        theo = binomial_put(live_spot, quote.strike, t, iv, r)
    else:
        theo = bs_price(live_spot, quote.strike, t, iv, quote.right, r)

    delta = bs_delta(live_spot, quote.strike, t, iv, quote.right, r)

    half_spread = (quote.ask - quote.bid) / 2.0 if quote.mid is not None else 0.0
    # Clamped, because Cboe once stamped a snapshot 26 seconds ahead of this
    # machine and a negative age would have *narrowed* the band on stale data.
    age_min = max(staleness_s, 0.0) / 60.0
    # Three sources of uncertainty, all of which must fit inside the band:
    #   1. the spread itself
    #   2. staleness: where the underlying went while the snapshot aged
    #   3. the model's own error against the market
    # Leaving out the third made the bot reject contracts it was mispricing by
    # less than its own measured accuracy. Measured on 255 liquid TSLA contracts:
    # median absolute error $0.21, 75th percentile $0.39, or about 2% of premium.
    #
    # The second is the contract's own exposure to a one-sigma move of the
    # underlying over that age, which is the quantity this module's opening
    # paragraph, PRD 6.6 and PRD-decision-loop 3.3 all measure: at 44.5%
    # implied volatility a 15-minute TSLA move is $2.05, so a delta-0.50
    # contract is wrong by about $103. It was written as
    # `theo * 0.02 * age_min / 100`, which reads 0.02 as a percentage while
    # naming the argument per-minute, and delivered $2.82 on the fixture's ATM
    # 375 call -- 37x short of the $103 the same page claims. No fraction of
    # premium can stand in for it either: across the 4,505 repriceable
    # contracts in the 2026-09-03 capture the fraction this measurement implies
    # runs 0.0005 to 0.0094 per minute between the 10th and 90th percentiles,
    # because staleness scales with delta, not with premium.
    #
    # Trading minutes, 252 sessions of 390, not calendar minutes: that is the
    # clock on which the documented $2.05 reproduces, and it is how intraday
    # realised moves are measured. Time to expiry stays a calendar-year figure;
    # the two clocks answer different questions.
    sigma_move = live_spot * iv * math.sqrt(age_min / _TRADING_MINUTES_PER_YEAR)
    model_error = max(model_error_abs, theo * model_error_relative)
    buffer = (
        max(half_spread, buffer_floor)
        + abs(delta) * sigma_move * staleness_sigmas
        + model_error
    )

    return RepricedQuote(
        occ_symbol=quote.occ_symbol,
        theo=theo,
        delta=delta,
        gamma=bs_gamma(live_spot, quote.strike, t, iv, r),
        iv_used=iv,
        spot_used=live_spot,
        stale_bid=quote.bid,
        stale_ask=quote.ask,
        staleness_s=staleness_s,
        buffer=buffer,
        rate_used=r,
        rate_source=rate_source,
    )
