"""Gamma exposure, computed here rather than read off a vendor's row.

    GEX_contract = gamma_per_share * open_interest * 100 * spot^2 * 0.01
                   signed +1 for calls, -1 for puts

The result is dollars of dealer hedging flow per 1% move.

**Gamma needs no premium.** It is analytic -- ``phi(d1) / (S * sigma * sqrt(T))``
-- so the only thing a quoted price is needed for is backing out ``sigma``, and
this repository already fits a surface for that. That matters because the
vendor's ``gamma`` column is struck at the **vendor's** spot, and multiplying it
by a different spot puts two prices inside one number, which is the thing
"never mix sources inside one snapshot" exists to prevent.

Measured at a $5.30 gap between a 365.48 book and a 360.18 live print,
recomputing each row's gamma from its own implied volatility rather than reading
the vendor's::

    strike   gamma@book   gamma@live   error
       345      0.00934      0.01502    +61%
       360      0.02485      0.02735    +10%
       365      0.02692      0.02619     -3%
       380      0.01748      0.01187    -32%

The gamma **peak moves from strike 365 to strike 360**, so the walls and the
flip land on the wrong strike -- which is the entire product. See
``tests/test_gex_flow.py::test_vendor_gamma_put_the_peak_on_the_wrong_strike``.

Run live against the Cboe book on 2026-09-14 (4,738 quotes, spot $365.25), the
two readings of one book::

    vendor gamma column   3,300 rows   net +$204.8M   pooled walls 400 / 350
    recomputed at spot    3,772 rows   net +$224.5M   pooled walls 370 / 350

The pooled call wall differs **at the book's own spot**, with no gap in play at
all: 3,622 of those rows price on the vendor's own implied volatility and 150 on
a fitted one, and the 472 rows the vendor published no usable gamma for turn out
to carry enough open interest around $370 to move the argmax. Hold that book
fixed and move only the spot $5.30, and the 2026-09-14 expiry's call wall goes
370 to 365 while 2026-09-21's put wall goes 365 to 345.

Three things every number here is, and says it is:

* **The sign convention is an assumption.** Calls positive and puts negative
  assumes dealers are long calls and short puts from customer flow. Nobody can
  observe real dealer positioning; every GEX product on the market makes this
  assumption and ours says so rather than implying the map is fact
  (:data:`DEALER_SIGN_ASSUMPTION`).
* **Open interest is T-1.** The OCC publishes it once daily pre-open, for the
  whole market. Today's position building is invisible here
  (:data:`OPEN_INTEREST_ASSUMPTION`).
* **A fitted implied volatility is not a vendor implied volatility.** Both are
  used where they exist, never blended silently: :class:`Coverage` reports how
  many rows came from each and how many were refused outright.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

from tbot.compute.greeks import bs_gamma
from tbot.compute.repricer import VolSurface, build_surface
from tbot.compute.timeto import expiry_moment, market_date, years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.rates import current_rate
from tbot.market_calendar import ET, is_trading_day

__all__ = [
    "DEALER_SIGN_ASSUMPTION",
    "MIN_DTE_DAYS",
    "OPEN_INTEREST_ASSUMPTION",
    "Coverage",
    "GammaBasis",
    "GammaRegime",
    "GexResult",
    "IvSource",
    "PricedRow",
    "RegimeRead",
    "StrikeGex",
    "Walls",
    "compute_gex",
    "contract_gex",
    "flip_sensitivity",
    "gamma_profile",
    "open_interest_asof",
    "priced_rows",
    "read_gamma_regime",
    "walls_for_expiry",
    "zero_gamma_level",
]

# One business day, expressed in calendar days. Near-expiry gamma diverges as
# time approaches zero (EC-22), so time to expiry is floored before pricing.
# This value is a modelling choice with a visible effect on the flip level, not
# a fact about the market — see :func:`flip_sensitivity`.
MIN_DTE_DAYS = 365.0 / 262.0

FLIP_FLOORS: tuple[float, ...] = (0.5, 1.0, MIN_DTE_DAYS, 2.0)
"""The near-expiry floors, in days, that the flip band is read across."""

DEALER_SIGN_ASSUMPTION = (
    "calls positive, puts negative, which assumes dealers are long calls and "
    "short puts from customer flow; real dealer positioning is unobservable by "
    "anyone, and on a single name heavy covered-call selling or put hedging can "
    "invert it"
)
"""The convention that turns gamma into *dealer* gamma. A model, not a reading.

It travels out on every :class:`GexResult` rather than living only in a
docstring, because the map is published to a dashboard and a reader of the
dashboard is not a reader of this module.
"""

OPEN_INTEREST_ASSUMPTION = (
    "open interest is T-1: the OCC publishes it once daily pre-open for the "
    "whole market, so today's position building is invisible in this figure"
)
"""Why a GEX map is never a picture of *now*.

Not a defect of this feed or this bot -- it is how the OCC publishes, so every
GEX product anywhere shares it. Stated because a map that does not say this
implies a completeness it does not have.
"""


class GammaBasis(StrEnum):
    """Where the gamma in a result came from."""

    RECOMPUTED = "recomputed"
    """Black-Scholes at the spot that was passed in, from each row's own IV.

    The only basis that is correct at a spot other than the book's own.
    """

    VENDOR = "vendor"
    """The vendor's published gamma, struck at the **vendor's** spot.

    Kept so the recorded Appendix F figures stay reproducible and so the gap
    between the two can be measured, never as a default. Passing a spot other
    than ``snap.spot`` with this basis puts two prices in one number, and the
    result says so in :attr:`GexResult.assumptions`.
    """


class IvSource(StrEnum):
    """Where the implied volatility behind a recomputed gamma came from."""

    VENDOR = "vendor"
    """The row's own published implied volatility."""

    FITTED = "fitted"
    """Interpolated from a surface fitted to this same snapshot.

    A modelled input, never quoted as a recorded one. It exists because the
    vendor publishes a usable gamma on only part of the book: on the
    2026-09-03 Cboe capture, 3,288 of 4,720 rows (69.7%), against 3,806 rows
    that carry open interest and therefore carry exposure. Filling the gap from
    the surface prices all 3,806 -- 3,503 on the vendor's own volatility and
    303 on a fitted one.
    """


def _previous_session(day: dt.date) -> dt.date | None:
    """The trading day before ``day``, from the exchange calendar.

    Never a hard-coded list: July 3 2026 is a full closure, not the half day a
    casual reading assumes. ``None`` when the calendar cannot answer, which is
    reported as unknown rather than filled with ``day - 1``.
    """
    probe = day - dt.timedelta(days=1)
    try:
        for _ in range(10):
            if is_trading_day(probe):
                return probe
            probe -= dt.timedelta(days=1)
    except Exception:                      # a calendar failure is not a date
        return None
    return None


OPRA_OPEN_INTEREST_ET = dt.time(6, 30)
"""When OPRA publishes the day's open interest, Eastern. Once, and only once.

**Provenance, because a constant nobody sourced is a constant nobody can
check.** The 6:30 a.m. cycle is DOCUMENTED in OPRA's own interface
specification (Appendix C, "6:30 a.m. Open Interest messages"), quoted here
from ``docs/PRD-databento-realtime-and-today.md`` T9 -- **the OPRA document
itself was not re-read in this session and that is stated rather than
implied**. It is corroborated by a measurement that was free to take: priced
through ``metadata.get_cost``, OPRA.PILLAR ``statistics`` for TSLA.OPT on
2026-09-18 costs **$0.000000 across the entire 13:30-20:00Z session** and
**$0.057616 in the 10:30-10:35Z window**, which is 06:30-06:35 Eastern. Nothing
arrives intraday, at any price.

The one thing this constant must never become is ``today - 1``. Open interest
is T-1 by the exchange's design and no feed and no amount of money changes
that; what CAN be told truthfully is *which* session's close it describes, and
that is what this exists for.
"""


def open_interest_asof(at: dt.datetime) -> dt.date | None:
    """The session whose close this instant's open interest describes.

    Two defects this replaces, and the PRD named one of them.

    **(a) Before the publication boundary** (PRD T9). ``at`` at 02:00 Eastern
    on a Tuesday sits after midnight and before OPRA's 06:30 cycle, so the
    freshest open interest on the wire is still Monday morning's -- which
    describes **Friday's** close, not Monday's. Reading it as
    ``previous_session(market_date(at))`` claimed Monday, one whole session too
    recent, on every GEX computed in those six and a half hours.

    **(b) Any non-trading day**, which the PRD does not mention and which is
    the same error with a different cause. At 10:00 Eastern on a Saturday there
    has been no publication since Friday 06:30, so the open interest describes
    **Thursday's** close; the old arithmetic answered Friday. This matters here
    rather than being academic: the bot recorded 332 ``cboe_delayed`` snapshots
    across 2026-09-16..19, and it runs at weekends.

    Both fall out of asking the question the right way round. Find the most
    recent 06:30 Eastern publication at or before ``at``; the session it
    describes is the one before the day it was published on.

    ``None`` when the exchange calendar cannot answer. Unknown is not a date,
    and :func:`_assumptions` prints nothing rather than a guess when it is
    ``None`` -- which is the whole point of the field.

    ``at`` must be timezone-aware; :func:`tbot.compute.timeto.market_date`
    raises on a naive one and that raise is caught here, because a cycle never
    raises for a provenance label.
    """
    try:
        local = at.astimezone(ET)
        day = market_date(at)
        published_on: dt.date | None = day
        if not is_trading_day(day) or local.time() < OPRA_OPEN_INTEREST_ET:
            # No cycle has run on `day` yet -- either the market is shut or the
            # clock has not reached 06:30 -- so the last one ran on the
            # previous session.
            published_on = _previous_session(day)
        if published_on is None:
            return None
        return _previous_session(published_on)
    except Exception:                      # a calendar failure is not a date
        return None


@dataclass(frozen=True, slots=True)
class PricedRow:
    """One contract with everything needed to compute its exposure, and where it came from."""

    quote: OptionQuote
    gamma: float
    iv: float
    iv_source: IvSource
    t: float | None
    """Years to expiry this gamma was computed at. ``None`` on the vendor basis,
    which is a number with no stated tenor at all."""
    rate: float | None
    """The rate it was discounted at, or ``None`` on the vendor basis."""


@dataclass(frozen=True, slots=True)
class Coverage:
    """How much of a book a gamma reading actually covers, and on what.

    Every count here was a number the old result could not answer. ``coverage``
    was ``used / seen`` and nothing said whether a row was dropped because it
    has no open interest (contributes nothing, correctly), because the vendor
    published no volatility (excluded, and the total is then a floor), or
    because the vendor published no open interest at all (unknown, which is not
    zero).
    """

    quotes: int
    """Rows in the snapshot."""

    positionable: int
    """Rows carrying a published open interest above zero -- the exposure that exists."""

    priced: int
    """Rows an exposure was computed for."""

    vendor_iv: int
    """Priced from the row's own published implied volatility."""

    fitted_iv: int
    """Priced from a volatility interpolated off this snapshot's own surface."""

    no_iv: int
    """Carried open interest but could not be priced.

    Almost always no usable volatility from either source; also a non-positive
    spot or strike, which is malformed rather than merely missing.

    Excluded, never defaulted: a zero implied volatility divides by zero in the
    gamma formula (EC-29), and substituting one would be inventing the number
    the row is missing. Where this is above zero the totals are a **floor**.
    """

    oi_unpublished: int
    """Rows whose open interest the source did not publish.

    Measured on the live Nasdaq chain of 2026-09-09, 28.9% of rows with a usable
    two-sided quote carry ``--`` for open interest. Their exposure is unknown,
    not zero, so they are excluded and counted rather than priced at zero.
    """

    oi_zero: int
    """Rows the source published a genuine zero open interest for. No exposure exists."""

    expired: int = 0
    """Rows with open interest whose expiration moment had already passed.

    A snapshot taken after the close on an expiry day still carries that day's
    series until the vendor drops it overnight. Those contracts no longer exist,
    so they carry no exposure and are left out of :attr:`positionable` -- they
    are not a gap in the map, and the reading is not a floor on their account.
    Counted rather than dropped silently. Measured on the 2026-09-03 capture
    re-stamped to 17:00 ET on 2026-09-04: 211 rows, which had been priced as if
    ``MIN_DTE_DAYS`` remained and were half the net, $741.8M against $377.4M.
    """

    @property
    def fraction_of_quotes(self) -> float:
        """Priced rows over every row in the book, the historic ``coverage``."""
        return self.priced / self.quotes if self.quotes else 0.0

    @property
    def fraction_of_positionable(self) -> float:
        """Priced rows over the rows that can carry exposure at all.

        The honest denominator. A row with no open interest contributes exactly
        zero and is not a gap in the map.
        """
        return self.priced / self.positionable if self.positionable else 0.0

    @property
    def complete(self) -> bool:
        """Whether every row that can carry exposure was priced."""
        return self.no_iv == 0 and self.oi_unpublished == 0

    def describe(self) -> str:
        parts = [
            f"{self.priced} of {self.positionable} rows with open interest priced "
            f"({self.fraction_of_positionable:.1%}; {self.fraction_of_quotes:.1%} of "
            f"the {self.quotes}-row book)",
            f"{self.vendor_iv} on vendor IV, {self.fitted_iv} on a fitted IV",
        ]
        if self.no_iv:
            parts.append(f"{self.no_iv} excluded with no usable IV, so the total is a floor")
        if self.oi_unpublished:
            parts.append(f"{self.oi_unpublished} excluded with unpublished open interest")
        if self.expired:
            parts.append(f"{self.expired} expired before this reading and excluded")
        return "; ".join(parts)


def contract_gex(
    q: OptionQuote,
    spot: float,
    *,
    t: float | None = None,
    now: dt.datetime | None = None,
    iv: float | None = None,
    r: float | None = None,
    min_dte_days: float = MIN_DTE_DAYS,
) -> float | None:
    """Dollars of dealer hedging flow per 1% move, for one contract at ``spot``.

    **Gamma is recomputed at ``spot``** whenever the tenor can be resolved --
    from ``t`` directly, or from ``now`` and the contract's expiry. That is the
    whole point: the vendor's ``gamma`` column is struck at the vendor's own
    spot, so ``vendor_gamma * live_spot^2`` is two prices in one number. At a
    $5.30 gap the per-strike error runs -32% to +61% and the gamma peak moves a
    whole strike (see the module docstring).

    Returns ``None`` when the row cannot be priced: a zero or absent implied
    volatility divides by zero in ``phi(d1) / (S * sigma * sqrt(T))`` (EC-29),
    and there is no conservative substitute for a missing volatility. ``None``,
    never ``0.0`` -- a zero here is indistinguishable from a contract with no
    exposure, and this one has unknown exposure.

    With neither ``t`` nor ``now`` the vendor's own gamma is used, because
    nothing else can be: ``OptionQuote`` carries no clock. **That reading is
    only valid at the book's own spot.** It stays for the two call sites in
    ``compute/contracts.py``, both of which pass ``snap.spot``, and the fix
    there is one argument -- ``now=snap.snapshot_ts`` -- not a different
    function.

    ``r`` of ``None`` prices at the measured Treasury curve for this contract's
    tenor, or at the documented default when no curve is loaded. The rate barely
    moves gamma -- 19 basis points is worth 4.7 cents on the flip against the
    dollar the ``min_dte_days`` floor is worth -- but it is read from one place
    rather than typed as a literal that cannot correct itself.
    """
    if t is None and now is not None:
        t = max(years_to_expiry(now, q.expiry), min_dte_days / 365.0)
    if t is None:
        if q.gamma <= 0:
            return None
        return _dollars(q, spot, q.gamma)
    sigma = q.iv if iv is None else iv
    if not sigma or sigma <= 0 or spot <= 0 or q.strike <= 0:
        return None
    rate = current_rate(t, now=now) if r is None else r
    return _dollars(q, spot, bs_gamma(spot, q.strike, t, sigma, rate))


def _dollars(q: OptionQuote, spot: float, gamma: float) -> float:
    """The formula itself, written once.

    ``+1`` for calls and ``-1`` for puts is :data:`DEALER_SIGN_ASSUMPTION`, not
    arithmetic.
    """
    sign = 1.0 if q.right == "C" else -1.0
    return sign * gamma * q.open_interest * 100.0 * spot * spot * 0.01


def priced_rows(
    snap: ChainSnapshot,
    spot: float,
    *,
    quotes: list[OptionQuote] | None = None,
    now: dt.datetime | None = None,
    r: float | None = None,
    min_dte_days: float = MIN_DTE_DAYS,
    surface: VolSurface | None = None,
    fill_missing_iv: bool = True,
    basis: GammaBasis = GammaBasis.RECOMPUTED,
) -> tuple[list[PricedRow], Coverage]:
    """Every row that can carry exposure, priced at ``spot``, with its provenance.

    One row population for the exposure total, the walls and the flip. They used
    to be three: ``compute_gex`` read the vendor's gamma column, ``gamma_profile``
    recomputed from ``usable_for_gex()`` **and** ``iv > 0``, and
    ``walls_for_expiry`` read the vendor column again. ``RegimeRead.agrees``
    then compared two of them and reported a disagreement that was partly an
    artefact of the populations differing.

    The implied volatility is the row's own where the vendor published one, and
    otherwise -- with ``fill_missing_iv`` -- one interpolated from a surface
    fitted to **this same snapshot**, never another source. Which was used is
    recorded per row and counted in the :class:`Coverage`; the two are never
    silently blended.

    The lookup is at ``log(strike / snap.spot)``, the moneyness the smile was
    *observed* at, rather than at the live spot the way :func:`repricer.reprice`
    does. The two answer different questions: ``reprice`` asks what a contract
    is worth now and slides the whole smile with spot, while this asks what the
    volatility of *that strike in this book* was, to fill a hole in the book it
    was fitted to. Keeping the fitted rows on the same convention as the vendor
    rows is what makes them comparable at all.

    ``surface`` is built on demand and only when a row actually needs it, so a
    book the vendor covers completely never pays for the fit. A caller looping
    over expiries should build one surface and pass it: it costs 3.7 ms on the
    4,720-row capture and ``walls_for_expiry`` would otherwise refit it per
    expiry, 21 times on this book.
    """
    at = snap.snapshot_ts if now is None else now
    rows = snap.quotes if quotes is None else quotes

    oi_unpublished = sum(1 for q in rows if not q.open_interest_known)
    oi_zero = sum(1 for q in rows if q.open_interest_known and q.open_interest <= 0)
    held = [q for q in rows if q.open_interest_known and q.open_interest > 0]
    # A contract past its expiration moment no longer exists. `years_to_expiry`
    # floors it to an hour and the floor below lifts that to `min_dte_days`, so
    # without this it was priced as if a whole business day remained. Both
    # bases, because an expired contract has no exposure on either. `at` is
    # aware wherever a production path reaches here -- the recomputed basis
    # already raises on a naive one through `years_to_expiry`.
    live = [q for q in held if expiry_moment(q.expiry) > at]
    expired = len(held) - len(live)

    if basis is GammaBasis.VENDOR:
        out = [
            PricedRow(q, q.gamma, q.iv, IvSource.VENDOR, None, None)
            for q in live if q.gamma > 0
        ]
        return out, Coverage(
            quotes=len(rows), positionable=len(live), priced=len(out),
            vendor_iv=len(out), fitted_iv=0, no_iv=len(live) - len(out),
            oi_unpublished=oi_unpublished, oi_zero=oi_zero, expired=expired,
        )

    # The tenor and the rate depend on the expiry alone, never on the strike or
    # the side, so they are resolved once per expiry rather than once per row:
    # 22 resolutions against 3,806 rows on this book.
    floor_years = min_dte_days / 365.0
    by_expiry: dict[dt.date, tuple[float, float]] = {}
    for q in live:
        if q.expiry in by_expiry:
            continue
        t = max(years_to_expiry(at, q.expiry), floor_years)
        if r is not None:
            rate = r
        elif q.expiry in snap.solved_rates:
            # The rate this book's own volatilities were solved at. Solving at
            # one rate and pricing at another is worth a median $1.50 a
            # contract; solving and pricing at the same one is worth $0.0001.
            rate = snap.solved_rates[q.expiry]
        else:
            rate = current_rate(t, now=at)
        by_expiry[q.expiry] = (t, rate)

    # A non-positive spot cannot price anything and cannot even form a
    # moneyness, so the fill is off rather than raising out of a cycle.
    can_fill = fill_missing_iv and snap.spot > 0
    fitted: VolSurface | None = surface
    out: list[PricedRow] = []
    vendor_iv = fitted_iv = no_iv = 0
    for q in live:
        if spot <= 0 or q.strike <= 0:
            no_iv += 1                     # unpriceable, and not priced at zero
            continue
        t, rate = by_expiry[q.expiry]
        if q.iv > 0:
            iv, source = q.iv, IvSource.VENDOR
        elif not can_fill:
            no_iv += 1
            continue
        else:
            if fitted is None:
                fitted = build_surface(snap, market_date(snap.snapshot_ts))
            found = fitted.iv_for(q.expiry, math.log(q.strike / snap.spot), q.right)
            if not found or found <= 0:
                no_iv += 1                 # EC-29: excluded, never defaulted
                continue
            iv, source = found, IvSource.FITTED
        out.append(PricedRow(q, bs_gamma(spot, q.strike, t, iv, rate), iv, source, t, rate))
        if source is IvSource.VENDOR:
            vendor_iv += 1
        else:
            fitted_iv += 1

    return out, Coverage(
        quotes=len(rows), positionable=len(live), priced=len(out),
        vendor_iv=vendor_iv, fitted_iv=fitted_iv, no_iv=no_iv,
        oi_unpublished=oi_unpublished, oi_zero=oi_zero, expired=expired,
    )


def _assumptions(
    *,
    basis: GammaBasis,
    spot: float,
    book_spot: float | None,
    min_dte_days: float,
    oi_asof: dt.date | None,
    detail: Coverage | None,
) -> tuple[str, ...]:
    """The modelling choices behind one reading, in words.

    Written once and shared by :class:`GexResult` and :class:`Walls`, because a
    second copy is how a stated assumption and the number it describes drift
    apart.
    """
    out = [DEALER_SIGN_ASSUMPTION]
    oi = OPEN_INTEREST_ASSUMPTION
    if oi_asof is not None:
        oi += f" (these positions are as of the {oi_asof} close)"
    out.append(oi)
    if basis is GammaBasis.RECOMPUTED:
        out.append(
            f"gamma recomputed at ${spot:.2f} with Black-Scholes from each row's "
            f"implied volatility, floored at {min_dte_days:.2f} days to expiry "
            f"because near-expiry gamma diverges"
        )
    else:
        out.append(
            "gamma is the vendor's own, struck at the vendor's spot rather than "
            "recomputed"
        )
        if book_spot is not None and abs(spot - book_spot) > 1e-9:
            out.append(
                f"WARNING: two spots in one number -- vendor gamma struck at "
                f"${book_spot:.2f} is being scaled by ${spot:.2f}"
            )
    if detail is not None:
        out.append(detail.describe())
    return tuple(out)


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

    basis: GammaBasis = GammaBasis.RECOMPUTED
    """Whether the gamma was recomputed at :attr:`spot` or read off the vendor."""

    detail: Coverage | None = None
    """What was covered, on what volatility, and what was refused."""

    book_spot: float | None = None
    """The spot the snapshot itself carries, which :attr:`spot` may differ from."""

    priced_at: dt.datetime | None = None
    """The instant time to expiry was measured to. The snapshot's own, by default."""

    oi_asof: dt.date | None = None
    """The session whose close this open interest describes, per the T-1 assumption.

    ``None`` when the exchange calendar could not say. Stated rather than
    computed as ``today - 1``, which would be wrong every Monday and every
    holiday.
    """

    min_dte_days: float = MIN_DTE_DAYS
    """The near-expiry floor these gammas were computed under."""

    @property
    def call_wall(self) -> float | None:
        """Strike with the largest positive call gamma concentration.

        ``None`` when no strike carries any call exposure. An argmax over all
        zeros is the first strike: on the 2026-09-03 capture's puts alone it
        named $5.00 as the call wall, with $0.00 of call exposure behind it,
        while :func:`walls_for_expiry` on the same rows said ``None``.
        """
        calls = [s for s in self.by_strike if s.call_gex > 0]
        return max(calls, key=lambda s: s.call_gex).strike if calls else None

    @property
    def put_wall(self) -> float | None:
        """Strike with the most negative put gamma concentration, or ``None``."""
        puts = [s for s in self.by_strike if s.put_gex < 0]
        return min(puts, key=lambda s: s.put_gex).strike if puts else None

    @property
    def coverage(self) -> float:
        return self.contracts_used / self.contracts_seen if self.contracts_seen else 0.0

    @property
    def vendor_iv_contracts(self) -> int:
        return self.detail.vendor_iv if self.detail else 0

    @property
    def fitted_iv_contracts(self) -> int:
        return self.detail.fitted_iv if self.detail else 0

    @property
    def is_floor(self) -> bool:
        """Whether rows with real exposure had to be left out.

        When true the totals understate the book by an unknown amount, and a
        reader must not treat them as the whole of it.
        """
        return bool(self.detail and not self.detail.complete)

    @property
    def assumptions(self) -> tuple[str, ...]:
        """Every modelling choice inside these numbers, in words.

        Published with the result rather than kept in this module's docstring:
        the map reaches a dashboard, and a reader of the dashboard is not a
        reader of this file. A GEX map that does not carry these reads as a
        measurement of dealer positioning, which nobody can make.
        """
        return _assumptions(
            basis=self.basis, spot=self.spot, book_spot=self.book_spot,
            min_dte_days=self.min_dte_days, oi_asof=self.oi_asof, detail=self.detail,
        )

    def describe(self) -> str:
        floor = " (a floor)" if self.is_floor else ""
        return (f"net gamma exposure ${self.total / 1e6:+,.0f}M{floor} at "
                f"${self.spot:.2f}, {self.basis} gamma. " + " | ".join(self.assumptions))


def compute_gex(
    snap: ChainSnapshot,
    spot: float | None = None,
    *,
    now: dt.datetime | None = None,
    r: float | None = None,
    min_dte_days: float = MIN_DTE_DAYS,
    surface: VolSurface | None = None,
    fill_missing_iv: bool = True,
    basis: GammaBasis = GammaBasis.RECOMPUTED,
) -> GexResult:
    """Aggregate gamma exposure at ``spot``, recomputing every gamma there.

    ``spot`` of ``None`` is the snapshot's own. Anything else is a **live**
    price, and the whole reason this function no longer reads the vendor's
    gamma column: that column is struck at the vendor's spot, so scaling it by
    a live one mixes two prices. Measured on the 2026-09-03 Cboe capture at its
    own spot, where the defect is not in play and only the model differs, the
    recomputed net is $734.6M against the vendor's $724.4M -- 1.4%. At a $5.30
    spot gap the per-strike error runs -32% to +61% and moves the peak a strike.

    ``fill_missing_iv`` prices the rows the vendor publishes no usable gamma or
    volatility for, from this snapshot's own fitted surface. On the same
    capture that takes the reading from 3,288 rows to 3,806 -- every row in the
    book that carries open interest -- of which 3,503 are on the vendor's own
    volatility and 303 on a fitted one. Which is which travels out on
    :attr:`GexResult.detail`; the two are never blended silently.

    ``basis=GammaBasis.VENDOR`` reproduces the pre-fix reading, and exists to
    keep the recorded Appendix F figures reproducible and to measure the gap.
    It is never the default.

    ``now`` defaults to the snapshot's own observation instant, so time to
    expiry is continuous to the 16:00 Eastern expiration moment rather than a
    whole number of days.
    """
    s = snap.spot if spot is None else spot
    rows, detail = priced_rows(
        snap, s, now=now, r=r, min_dte_days=min_dte_days, surface=surface,
        fill_missing_iv=fill_missing_iv, basis=basis,
    )

    by_strike: dict[float, list[float]] = {}
    by_expiry: dict[object, float] = {}
    call_total = put_total = call_oi = put_oi = 0.0

    for row in rows:
        q = row.quote
        g = _dollars(q, s, row.gamma)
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
    at = snap.snapshot_ts if now is None else now
    return GexResult(
        spot=s,
        total=call_total + put_total,
        call_total=call_total,
        put_total=put_total,
        call_oi=call_oi,
        put_oi=put_oi,
        by_strike=strikes,
        by_expiry=by_expiry,
        contracts_used=len(rows),
        contracts_seen=len(snap.quotes),
        basis=basis,
        detail=detail,
        book_spot=snap.spot,
        priced_at=at,
        oi_asof=open_interest_asof(at),
        min_dte_days=min_dte_days,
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
    surface: VolSurface | None = None,
    fill_missing_iv: bool = True,
) -> list[tuple[float, float]]:
    """Net gamma exposure recomputed across a range of hypothetical spot levels.

    Gamma is recomputed with Black-Scholes at each level rather than reusing the
    vendor value, because vendor gamma is only valid at the current spot. Rows
    without a usable implied volatility are skipped (EC-29) unless
    ``fill_missing_iv`` can interpolate one from this snapshot's own surface.

    ``fill_missing_iv`` takes this book from 3,158 rows to 3,806 -- every row
    carrying open interest -- and moves the flip 24 cents, from $343.5372 to
    $343.2969 on the 2026-09-03 capture under the default floor. It defaults on
    so that this profile and :func:`compute_gex` read the *same* book: they did
    not, and ``RegimeRead.agrees`` was comparing two populations as well as two
    methods. Pass ``False`` to reproduce the recorded figure.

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
    at $344.29 and a 1.39-day floor (one business day, the research default) puts
    it at $343.30. Near-expiry contracts carry enormous gamma, so the floor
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
    spot = snap.spot
    # One population and one provenance rule, shared with `compute_gex`. The
    # gamma it returns is discarded: the whole point of a profile is that gamma
    # is recomputed at each hypothetical level, inside the loop below.
    rows, _ = priced_rows(
        snap, spot, now=now if now is not None else snap.snapshot_ts, r=r,
        min_dte_days=min_dte_days, surface=surface, fill_missing_iv=fill_missing_iv,
    )
    # Time to expiry does not depend on the hypothetical spot, so it is solved
    # once per contract rather than once per contract per grid point: 25 points
    # over ~3,800 usable rows, times four floors in `flip_sensitivity`. The
    # rate is resolved on the same pass and for the same reason -- it depends
    # on the contract's tenor, never on the hypothetical spot.
    floor_years = min_dte_days / 365.0
    by_expiry: dict[dt.date, tuple[float, float]] = {}
    priced: list[tuple[OptionQuote, float, float, float]] = []
    for row in rows:
        q = row.quote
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
        priced.append((q, t, rr, row.iv))

    out: list[tuple[float, float]] = []
    for i in range(points):
        frac = -span + (2 * span) * i / (points - 1)
        s = spot * (1.0 + frac)
        total = 0.0
        for q, t, rr, iv in priced:
            g = bs_gamma(s, q.strike, t, iv, rr)
            sign = 1.0 if q.right == "C" else -1.0
            total += sign * g * q.open_interest * 100.0 * s * s * 0.01
        out.append((s, total))
    return out


def zero_gamma_level(profile: list[tuple[float, float]]) -> float | None:
    """The spot level where net exposure crosses zero, by linear interpolation.

    Returns ``None`` when the profile does not change sign in range, which is a
    real answer, not a failure: it means the book is one-signed across the whole
    span examined.

    A profile that is zero at every point is also ``None``: that is a book in
    which nothing could be priced, not a flip. It used to return the first grid
    point, because that point's exposure was exactly zero. Measured on the
    2026-09-03 capture with every open interest unpublished, that published a
    flip of $328.07 -- ``spot * 0.88`` -- with a zero-width band, and
    ``storage/history.py`` and ``/api/market`` both carried it.
    """
    if all(g == 0 for _, g in profile):
        return None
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
    floors: tuple[float, ...] = FLIP_FLOORS,
    **kwargs,
) -> dict[float, float | None]:
    """Flip level under several near-expiry conventions.

    Reported alongside the headline flip so a reader sees the modelling
    uncertainty instead of a number with false precision. ``kwargs`` reach
    :func:`gamma_profile` unchanged, ``now`` among them, so the whole band is
    priced on one clock.

    The surface is fitted once and shared across the floors. It does not depend
    on the floor, and refitting it four times cost 3.7 ms each on the
    4,720-row capture for four identical answers.
    """
    return {
        floor: zero_gamma_level(profile)
        for floor, profile in _profiles_by_floor(snap, asof, floors, **kwargs).items()
    }


def _profiles_by_floor(
    snap: ChainSnapshot, asof, floors: tuple[float, ...], **kwargs,
) -> dict[float, list[tuple[float, float]]]:
    """One gamma profile per near-expiry floor, sharing one fitted surface."""
    if kwargs.get("surface") is None and kwargs.get("fill_missing_iv", True):
        kwargs["surface"] = build_surface(snap, market_date(snap.snapshot_ts))
    return {floor: gamma_profile(snap, asof, min_dte_days=floor, **kwargs)
            for floor in floors}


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

    And it is a reading under an assumption nobody can verify: that dealers are
    long calls and short puts. :attr:`assumptions` carries that out with the
    number rather than leaving it in a module docstring.
    """

    regime: GammaRegime
    spot: float
    flip: float | None
    flip_low: float | None
    flip_high: float | None
    net_gex: float
    coverage: float

    assumptions: tuple[str, ...] = ()
    """The modelling choices behind the number, from :attr:`GexResult.assumptions`."""

    is_floor: bool = False
    """Whether rows with real exposure could not be priced, making ``net_gex`` a floor."""

    no_flip_floors: tuple[float, ...] = ()
    """The near-expiry floors under which no flip was found inside the profile's range.

    They are not in :attr:`flip_low`..:attr:`flip_high`, so the band is made of
    the other floors alone, and the reading names them rather than letting a
    band of one convention pass for a band of four.
    """

    floors_examined: int = 0
    """How many floors the band was read across, for "no flip under 3 of 4"."""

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
        days-to-expiry floor; the **net GEX sign** is the sum of the same
        recomputed gammas at the current spot. Measured 2026-09-04: spot sat
        0.7% above the flip, implying positive gamma, while net GEX was
        -$101.8M, implying negative. Both are defensible and they cannot both
        be right.

        They are now at least computed from the same rows on the same
        volatilities -- before this they were not, and part of any disagreement
        was the two populations differing rather than the two methods.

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
        dropped = ""
        if self.no_flip_floors:
            names = ", ".join(f"{f:.2f}" for f in self.no_flip_floors)
            of = f" of {self.floors_examined}" if self.floors_examined else ""
            dropped = (f"; no flip in range under {len(self.no_flip_floors)}{of} "
                       f"near-expiry floors ({names} days)")
        if self.regime is GammaRegime.UNKNOWN:
            if self.flip is None:
                return "gamma regime unknown: no flip level in range"
            if (self.no_flip_floors and self.flip_low is not None
                    and self.flip_high is not None
                    and not self.flip_low <= self.spot <= self.flip_high):
                return (f"gamma regime unknown: the near-expiry floors disagree -- flip "
                        f"${self.flip_low:.2f}-${self.flip_high:.2f} under some, while "
                        f"the others find no flip and do not read the book the same "
                        f"way at spot ${self.spot:.2f}{dropped}")
            return (f"gamma regime unknown: flip ${self.flip_low:.2f}-${self.flip_high:.2f} "
                    f"straddles spot ${self.spot:.2f}{dropped}")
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
                f"dealers {'dampen' if self.regime is GammaRegime.POSITIVE else 'amplify'} moves"
                f"{dropped}")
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

    ``spot`` is the price the exposure is struck at. Passing a **live** one is
    now correct rather than corrupting: every gamma is recomputed there. It used
    to scale the vendor's gamma, struck at the vendor's spot, by whatever was
    handed in.

    This is the canonical flip: one level, one band, priced at the instant the
    quotes were observed rather than at a whole-day granularity. ``web/api.py``
    and ``storage/history.py`` each still run their own ``zero_gamma_level``
    call, on a different grid and a whole-day clock, so three different flip
    numbers exist for one book; both should read this instead.
    """
    s = spot if spot is not None else snap.spot
    # One surface, fitted once from this snapshot, shared by the exposure total
    # and by all four floors of the sensitivity band. Five fits of the same
    # 4,057 points would be five identical answers at 3.7 ms each.
    surface = build_surface(snap, market_date(snap.snapshot_ts))
    g = compute_gex(snap, s, surface=surface)
    # The snapshot's own timestamp, not the wall clock: the profile has to be
    # priced at the instant the quotes were observed, or a delayed feed is
    # decayed by however long it took to arrive.
    profiles = _profiles_by_floor(snap, asof, FLIP_FLOORS, now=snap.snapshot_ts,
                                  surface=surface)
    flips = {floor: zero_gamma_level(p) for floor, p in profiles.items()}
    levels = [v for v in flips.values() if v is not None]
    no_flip = tuple(floor for floor, v in flips.items() if v is None)
    if not levels:
        return RegimeRead(GammaRegime.UNKNOWN, s, None, None, None, g.total, g.coverage,
                          assumptions=g.assumptions, is_floor=g.is_floor,
                          no_flip_floors=no_flip, floors_examined=len(flips))
    lo, hi = min(levels), max(levels)
    mid = sorted(levels)[len(levels) // 2]
    if lo <= s <= hi:
        regime = GammaRegime.UNKNOWN          # the estimate straddles spot
    elif s > hi:
        regime = GammaRegime.POSITIVE
    else:
        regime = GammaRegime.NEGATIVE
    # A floor with no flip in range is not a blank to filter out: its book is
    # one-signed across the whole grid, which reads the regime at spot
    # directly. The band used to be the floors that crossed and nothing else,
    # so "three of four conventions find no flip" published as a tight,
    # determined band of one. Where a one-signed floor contradicts the band --
    # or cannot say -- the conventions disagree and the regime is not
    # determined. Where it agrees, the regime stands. This can only move a
    # reading to UNKNOWN, never create one, and it leaves a book on which every
    # floor crosses exactly as it was.
    if regime is not GammaRegime.UNKNOWN and any(
            _one_signed_regime(profiles[floor], s) is not regime for floor in no_flip):
        regime = GammaRegime.UNKNOWN
    return RegimeRead(regime, s, mid, lo, hi, g.total, g.coverage,
                      assumptions=g.assumptions, is_floor=g.is_floor,
                      no_flip_floors=no_flip, floors_examined=len(flips))


def _one_signed_regime(profile: list[tuple[float, float]], spot: float) -> GammaRegime:
    """The regime at ``spot`` read off a profile that never crosses zero.

    No crossing in range means the book is one-signed across the whole grid,
    which is a reading of the regime at ``spot`` in its own right -- provided
    ``spot`` lies on the grid and the profile is not zero throughout. Anything
    else is ``UNKNOWN``.
    """
    if not profile or not (profile[0][0] <= spot <= profile[-1][0]):
        return GammaRegime.UNKNOWN
    if all(g > 0 for _, g in profile):
        return GammaRegime.POSITIVE
    if all(g < 0 for _, g in profile):
        return GammaRegime.NEGATIVE
    return GammaRegime.UNKNOWN


# ------------------------------------------------------------------- walls
@dataclass(frozen=True, slots=True)
class Walls:
    """Gamma concentration for **one** expiry.

    Pooling expiries destroys this. Measured 2026-09-04 at spot $353.25: pooled
    over all 21 expiries the call wall and the put wall were *both* $350, which
    says nothing at all, while the individual expiries gave call walls of $360
    (0 days), $400 (5 days) and $370 (7 days). A trade expiring this week does
    not care where January's gamma sits.

    The walls are the part of this module the vendor-gamma defect hit hardest:
    a wall is an argmax over strikes, so it does not care about a scale error,
    only about the *shape*, and recomputing at a spot $5.30 from the book's own
    moves the peak a whole strike.
    """

    expiry: dt.date
    spot: float
    call_wall: float | None
    put_wall: float | None
    net: float

    assumptions: tuple[str, ...] = ()
    """The modelling choices behind these walls."""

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
    snap: ChainSnapshot,
    expiry: dt.date,
    *,
    spot: float | None = None,
    now: dt.datetime | None = None,
    r: float | None = None,
    min_dte_days: float = MIN_DTE_DAYS,
    surface: VolSurface | None = None,
    fill_missing_iv: bool = True,
    basis: GammaBasis = GammaBasis.RECOMPUTED,
) -> Walls:
    """Call and put walls for a single expiry, recomputed at ``spot``.

    A caller walking every expiry should fit one surface and pass it; otherwise
    each call may fit its own.
    """
    s = snap.spot if spot is None else spot
    at = snap.snapshot_ts if now is None else now
    rows, detail = priced_rows(
        snap, s, quotes=[q for q in snap.quotes if q.expiry == expiry],
        now=now, r=r, min_dte_days=min_dte_days, surface=surface,
        fill_missing_iv=fill_missing_iv, basis=basis,
    )
    calls: dict[float, float] = {}
    puts: dict[float, float] = {}
    net = 0.0
    for row in rows:
        q = row.quote
        v = _dollars(q, s, row.gamma)
        net += v
        side = calls if q.right == "C" else puts
        side[q.strike] = side.get(q.strike, 0.0) + v
    return Walls(
        expiry=expiry, spot=s,
        call_wall=max(calls, key=lambda k: calls[k]) if calls else None,
        put_wall=min(puts, key=lambda k: puts[k]) if puts else None,
        net=net,
        assumptions=_assumptions(
            basis=basis, spot=s, book_spot=snap.spot, min_dte_days=min_dte_days,
            oi_asof=open_interest_asof(at), detail=detail,
        ),
    )
