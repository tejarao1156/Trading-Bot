"""The spot price the option chain already contains.

Put-call parity is an arbitrage identity, not a model::

    C - P = S - K * exp(-r * T)

so a call and a put on the same strike and expiry pin the underlying::

    S = C - P + K * exp(-r * T)

No volatility, no distributional assumption, nothing to fit. If it does not
hold, someone is being paid to make it hold.

**Why this exists.** The Nasdaq chain endpoint requires a spot to be supplied,
and the only one available was the close of the last five-minute bar. That
price is used for every implied volatility and every greek in the snapshot, so
its staleness is not a comparison error -- it corrupts the book. Measured on
297 of one session's five-minute bars, TSLA's median absolute move over five
minutes is $0.38, which mis-prices a delta-0.50 contract by $19: the same order
as the entire $15-46 round-trip friction. The bot was buying on that and telling
its own freshness rule the spot was zero seconds old.

The quotes are the fix. They arrive in the same payload as the chain, so a spot
derived from them is exactly as fresh as the book it prices, and it costs no
request.

**Measured against the publisher.** On the live Cboe chain, 2026-09-08 14:05 ET:
77 paired near-the-money strikes gave $365.48 against a published $365.35 -- a
difference of $0.13, or 3.4 basis points, with an interquartile range of $0.16.
That is the agreement of two independent readings of the same instant, and it is
what licenses using this where no publisher spot exists.

**The median, never the mean.** One crossed or stale pair moves a mean and does
not move a median, and a chain always has some. The estimate is refused outright
when too few pairs agree, because a spot invented from two wide quotes would
mis-solve the implied volatility of every contract in the book -- which is the
failure this is here to prevent, not to relocate.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import statistics as st

from tbot.compute.timeto import years_to_expiry
from tbot.data.rates import current_rate

log = logging.getLogger(__name__)

__all__ = ["MIN_PAIRS", "implied_spot"]

MIN_PAIRS = 8
"""Paired strikes required before an estimate is returned.

Below this the median is not a median of anything. Measured on a live chain the
near-the-money window yields 77 pairs on Cboe and 30 on Nasdaq, so this refuses
only when the book is genuinely thin -- which is exactly when a derived spot
would be least trustworthy.
"""

_MAX_YEARS = 0.25
"""Only the front three months.

Parity holds at every tenor, but a long-dated pair carries the discount factor's
error and the dividend assumption with it, and this underlying pays none. The
front months are where the quotes are tight anyway.
"""

_WINDOWS = (0.03, 0.10, 1.00)
"""Strike windows, widening until enough pairs are found.

At the money the spread is a tick and the estimate is tightest, so 3% is tried
first. Deep wings are dominated by their own spread -- a $0.02 bid against a
$0.30 ask prices that pair to nothing useful -- so they are a fallback and not
the first choice.

The fallback is what makes the result independent of the reference. The window
is centred on a *seed* that may itself be stale, and a fixed narrow window would
therefore fail exactly when the seed is worst -- which is when this is most
needed. Widening removes that: measured on a live chain, seeding the reference
$25 wrong still returned the same spot to within three cents, because parity
holds at every strike and the median does not care which ones were chosen.
"""


def implied_spot(quotes, now: dt.datetime, *, reference: float,
                 r: float | None = None) -> float | None:
    """The underlying implied by the chain's own paired quotes, or ``None``.

    ``reference`` only selects which strikes are near the money; it is not
    averaged in and cannot pull the answer toward itself. A reference that is
    wrong by a few dollars selects a slightly different window of strikes and
    returns the same spot.

    ``r`` of ``None`` discounts each pair at the measured Treasury curve for
    that pair's own tenor, or at the documented default when no curve is
    loaded. It was a literal ``0.0383`` -- the one-month rate as it stood on
    2026-09-03, correct on the day it was typed and frozen ever since, which is
    this module's own sin in miniature. The stake is small and stated: at $370
    and two weeks, ``K * T * dr`` is $0.0015 per basis point, so the entire
    17bp between that constant and the 4.00% default is worth two and a half
    cents on a $370 estimate. It was never going to be badly wrong; it was
    going to be quietly and permanently a little wrong, which is worse.

    ``None`` when too few pairs agree. That is a refusal, not a fallback: the
    caller keeps whatever it had, because a spot guessed from thin quotes would
    mis-solve every greek in the snapshot.
    """
    if not quotes or reference <= 0:
        return None

    for window in _WINDOWS:
        pairs: dict[tuple, dict] = {}
        for q in quotes:
            if not q.is_standard:
                # An adjusted series (root ``TSLA1``) delivers something other
                # than 100 shares, so its ``C - P`` prices that deliverable,
                # not the underlying. Keyed on (expiry, strike) alone it
                # overwrote the standard mid or completed a standard pair. The
                # audit reported a synthetic adjusted series moving a $370
                # spot to $355.53 (not re-measured here), a 3.9% error inside
                # the caller's 5% band, and the caller re-solves every greek
                # in the book at this answer. The repricer, the surface and
                # the broker already refuse these.
                continue
            mid = getattr(q, "mid", None)
            if mid is None or mid <= 0 or not math.isfinite(mid):
                continue
            if abs(q.strike - reference) / reference > window:
                continue
            pairs.setdefault((q.expiry, q.strike), {})[q.right] = mid

        estimates: list[float] = []
        for (expiry, strike), sides in pairs.items():
            if "C" not in sides or "P" not in sides:
                continue
            t = years_to_expiry(now, expiry)
            if t <= 0.002 or t > _MAX_YEARS:
                # Under a day the parity residual is dominated by the tick, and
                # the discount factor is doing nothing anyway.
                continue
            rr = r if r is not None else current_rate(t, now=now)
            estimates.append(sides["C"] - sides["P"] + strike * math.exp(-rr * t))
        if len(estimates) >= MIN_PAIRS:
            break
    else:
        log.debug("only %d parity pairs at the widest window; no estimate",
                  len(estimates))
        return None
    spot = st.median(estimates)
    if not math.isfinite(spot) or spot <= 0:
        return None
    return spot
