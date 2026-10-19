"""DRIVE-NEXT-BEST (13 Oct 2026): the opening drive buys the best contract it can ADD.

Two small pure readers the drive's selection asks, kept out of ``opening_drive.py`` so that the
module two other changes edit the same night is touched in a handful of anchored hunks. Read
``docs/drive-next-best.md`` for the evidence, the semantics and what is NOT claimed.

**1. What the book already holds** (:func:`held_contracts`). After a fill the drive re-fired and
re-nominated the SAME top-delta contract; R2 then refused ``held + new > cap``. Four R2 refusals on
13 Oct (13:47, 13:51, 13:52, 14:53), three of them a re-buy of a contract already held at a loss,
each one spending the drive's single nomination on a certain refusal while a second-best contract
that passed everything sat unexamined (``docs/audit/research/funnel-replay-2026-10-13.md``
section 5, row 3). "Rank only what you can buy" (CLAUDE.md): the held contract is taken out of the
candidate set, and the drive proposes the best of the REST.

**2. How rich an expiry the drive may buy** (:func:`drive_rich_band`). The shared line
``volatility.FAIR_BAND`` (0.05) decides what the desk, the scoring and R10 call RICH and is not
moved. The drive reads its OWN band, a key of its own: **0.25 on paper by default** (a decision to
buy through a richer expiry rather than sit out; 0.09 until DEFAULT-BAND), 0.05 on prod whatever a
row says, and at 0.05 every decision is byte-identical to the drive before the key existed.

**3. What the engine will refuse** (round 2). ``CycleResult.cooled_off`` carries the contracts the
entry loop will turn away this tick for a re-buy cool-off; the selection excludes them before
ranking, exactly as it excludes a held contract (see ``DriveFilter.not_cooled_off``).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from typing import Any

from tbot.compute.volatility import FAIR_BAND
from tbot.config import PROD, RICH_BAND_RANGES

__all__ = [
    "EXAMPLE_ASK",
    "EXAMPLE_CLOCK",
    "drive_rich_band",
    "example_reprice",
    "held_contracts",
]

log = logging.getLogger(__name__)

_refused_bands: set[str] = set()
"""Values already reported by :func:`drive_rich_band`, so a bad one is one line."""


def drive_rich_band(config: Mapping[str, Any] | None) -> float:
    """The volatility points over realised an expiry may be priced before the DRIVE skips it.

    A fraction, so ``0.05`` is "+5 points". Never below :data:`~tbot.compute.volatility.FAIR_BAND`
    (an expiry is RICH only above it, so a lower band could not skip anything more) and never above
    the key's bound.

    * **Absent** -- no key, ``None``, or no configuration at all -- reads the shared line, which is
      the behaviour that preceded the key: a protocol that pins its own picker configuration is
      not moved by a live setting.
    * **A prod profile** reads the shared line whatever the value says. The doors already pin it
      (``config.PROD_CEILINGS``, after the environment AND after the settings table); this is the
      last guard for a hand-built configuration that carries ``profile: prod`` and a wide band.
    * **A value outside** :data:`tbot.config.RICH_BAND_RANGES`, non-finite, not a number or a bool
      reads the shared line too, said once at ERROR: a band that cannot be read must not be the
      looser one. The loud refusal belongs to the doors (``load_config``, ``validate_overlay``).
    """
    if config is None:
        return FAIR_BAND
    if config.get("profile") == PROD:
        return FAIR_BAND
    # The key by its literal name, as `exits.entry_decay_horizon_hours` reads its own: the
    # "is this key read anywhere" scan (tests/test_config.py) looks for the string constant.
    # `config.RICH_BAND_KEY` is the same spelling; a test holds the two equal.
    raw = config.get("opening_drive_rich_premium_max")
    if raw is None:
        return FAIR_BAND
    low, high = RICH_BAND_RANGES["opening_drive_rich_premium_max"]
    if (not isinstance(raw, bool) and isinstance(raw, (int, float))
            and math.isfinite(raw) and low <= raw <= high):
        return max(FAIR_BAND, float(raw))
    marker = repr(raw)
    if marker not in _refused_bands:
        _refused_bands.add(marker)
        log.error("opening_drive_rich_premium_max=%r is not a number from %s to %s; the opening "
                  "drive uses the shared fair-value line of %s instead", raw, low, high, FAIR_BAND)
    return FAIR_BAND


def held_contracts(book: object | None) -> frozenset[str]:
    """The OCC symbols of every contract ``book`` holds open, or an empty set. Never raises.

    ``book`` is the engine's portfolio (``DashboardState.portfolio``), the same object R2's
    ``held_cost_by_occ`` is built from every cycle (``Engine._account_state``), so the exclusion
    and the rule that would otherwise refuse the order read one source of truth. A position is
    open when it has a non-zero quantity: **any** open lot counts, long or short, because the drive
    buys long premium only and a second order in a contract the book holds is the same bet in
    double size (the 15 Sep stacking defect, R2's own docstring).

    An unreadable book is the EMPTY set, and that is deliberate and stated: it is the behaviour
    that preceded this function, R2 still refuses ``held + new > cap`` with the book it reads
    itself, and refusing every nomination because a dashboard attribute failed would be the larger
    harm. A cycle never raises.
    """
    if book is None:
        return frozenset()
    try:
        return frozenset(str(p.occ_symbol) for p in book.open_positions  # type: ignore[attr-defined]
                         if getattr(p, "occ_symbol", None))
    except Exception:
        log.warning("drive: the book's open positions could not be read; no contract is "
                    "excluded as already held (R2 still refuses over the cap)", exc_info=True)
        return frozenset()


# --------------------------------------------------------------- the boot line's example
EXAMPLE_SPOT = 375.23
"""TSLA's last close in ``funnel-replay-2026-10-13.md`` section 4.7."""
EXAMPLE_STRIKE = 390.0
"""That note's highest-delta affordable call at spot 375.23: ``C390 d0.16 $1.16 (spread $0.03)``."""
EXAMPLE_CALENDAR_DAYS = 2.27
"""09:35 Wednesday to Friday 16:00, in calendar days (the note's own figure)."""
EXAMPLE_IMPLIED = 0.47
"""Today's closing implied volatility per strike near the money, 46 to 47% (the note, 4.7)."""
EXAMPLE_CLOCK = 0.74
"""``sqrt(calendar years / session years)`` of a 2-DTE expiry (the note, section 4): what turns
a point of published implied volatility into a point of the drive's premium, which is struck on
the session clock realised volatility is on."""
EXAMPLE_ASK = 1.16
"""The note's ask for that contract, per share."""


def _bs_call(spot: float, strike: float, years: float, sigma: float) -> float:
    """Black-Scholes call value, zero rate and dividend (a two-day option's carry is noise)."""
    if sigma <= 0.0 or years <= 0.0:
        return max(spot - strike, 0.0)
    root = sigma * math.sqrt(years)
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * years) / root
    d2 = d1 - root

    def cdf(x: float) -> float:
        return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

    return spot * cdf(d1) - strike * cdf(d2)


def example_reprice(points: float) -> tuple[float, float]:
    """``(model value, value with ``points`` fewer premium points)`` of the funnel note's example.

    ONE contract, worked arithmetic and not a measurement: a call struck at 390 on a 375.23 spot,
    2.27 calendar days out, at 47% implied volatility. ``points`` is a fraction of premium on the
    session clock (0.09 is "+9 points"), so the second value reprices the same option at an
    implied volatility ``points / EXAMPLE_CLOCK`` lower: what it would be worth if the surface
    charged ``points`` fewer over realised. The gap between the two is what the buyer pays for the
    volatility premium. A relative-value reading of one wing contract, not a forecast of loss or
    profit: trailing realised volatility does not predict future realised volatility.
    """
    years = EXAMPLE_CALENDAR_DAYS / 365.0
    now = _bs_call(EXAMPLE_SPOT, EXAMPLE_STRIKE, years, EXAMPLE_IMPLIED)
    lower = _bs_call(EXAMPLE_SPOT, EXAMPLE_STRIKE, years,
                     max(EXAMPLE_IMPLIED - float(points) / EXAMPLE_CLOCK, 1e-4))
    return now, lower
