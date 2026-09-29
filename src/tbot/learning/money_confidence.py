"""Money confidence: how sure the ledger lets us be that a strategy makes money.

Display and computation only (MC-1, docs/audit/DESIGN-money-confidence-2026-09-29.md).
Nothing here gates, sizes, proposes or arms anything; the real-money switch stays
the operator's act (CLAUDE.md section 7).

**What the number means.** For a strategy, the probability that its true average
profit per *trading day* is above zero, after fees, given the days it has
actually traded at a REAL venue. Computed from CLOSED round trips only. It is
never a model's opinion (CLAUDE.md section 3).

* **One observation is one Eastern market date per strategy.** Six trips closed
  on 28 Sep share one market move and are one observation (net -$31.72), not
  six. The date is the market's (``market_date``), never the UTC date: at 21:34
  Eastern the UTC date is already tomorrow.
* **Real venue only, by the existing Rule M predicate.** A trip counts when the
  mandate counts it (``RoundTrip.counts_toward_mandate``), neither leg is
  positively simulated (:func:`tbot.risk.portfolio.is_positively_simulated`) and
  a real venue is named on at least one leg. A hand-built or legacy trip with no
  venue is *not evidence of a real fill*; it does not count. This module does not
  keep its own list of venue names.
* **Realised only.** A row that is not a finished round trip (no exit, no close
  time) is skipped and counted in ``skipped``, never guessed at.
* **Statistic.** Student-t posterior for the mean daily value with unknown
  variance and a flat prior: ``p = t.cdf(mean / (sd / sqrt(n)), n - 1)``.
  ``n < 2`` gives ``None`` (unknown, not 0.5); ``sd == 0`` gives 1.0 / 0.0 / 0.5
  by the sign of the mean. Never NaN.
* **The floor.** Thirty trading days (CLAUDE.md section 5). Below it the status
  is ``insufficient`` and the number is a reading, never a finding.
* **The bar.** ``REAL_MONEY_BAR``: a strategy is ``eligible_for_review`` only when
  ``p >= bar`` **and** ``n_days >= floor``. It is text for the operator to read.

Pure: no I/O, no clock, and it never raises.
"""
from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from scipy import stats

from tbot.compute.timeto import market_date
from tbot.risk.portfolio import is_positively_simulated, real_venues_named

REAL_MONEY_BAR = 0.70
"""The operator's 60-70%; the stricter end. A module constant tonight (config.py
is held); a config key follows."""

FLOOR_DAYS = 30
"""Thirty observations minimum before a statistic is a finding (CLAUDE.md 5)."""

UNATTRIBUTED = "unattributed"

INSUFFICIENT = "insufficient"
BELOW_BAR = "below_bar"
ELIGIBLE = "eligible_for_review"

_SD_ZERO = 1e-9
"""Below this a spread is float noise around identical days, not a spread."""


def counts_as_real_money(trip: Any) -> bool:
    """Is this closed round trip real-venue money that the mandate counts?

    One spelling, built from the two existing Rule M predicates. ``False`` for
    anything that cannot be shown to be a real fill.
    """
    if not getattr(trip, "counts_toward_mandate", True):
        return False
    entry = getattr(trip, "entry_venue", None)
    exit_ = getattr(trip, "exit_venue", None)
    if is_positively_simulated(entry) or is_positively_simulated(exit_):
        return False
    return bool(real_venues_named((entry, exit_)))


def strategy_of(trip: Any) -> str:
    """The strategy that opened the trip: ``strategy``, else ``carried_by``.

    ``_why_bought`` fills a missing ``carried_by`` with the word ``unknown``;
    that is the absence of an answer, so it is ``unattributed`` here.
    """
    why = getattr(trip, "why_bought", None)
    if not isinstance(why, dict):
        return UNATTRIBUTED
    for key in ("strategy", "carried_by"):
        value = why.get(key)
        if isinstance(value, str) and value.strip() and value.strip().lower() not in (
                "unknown", "none", "—"):
            return value.strip()
    return UNATTRIBUTED


def probability_positive(values: list[float]) -> float | None:
    """P(true mean daily value > 0) from the observed days, or ``None``.

    Student-t posterior, flat prior. ``None`` below two days; a zero spread is
    decided by the sign of the mean; the result is always within [0, 1].
    """
    n = len(values)
    if n < 2:
        return None
    mean = math.fsum(values) / n
    var = math.fsum((v - mean) ** 2 for v in values) / (n - 1)
    sd = math.sqrt(var)
    if sd <= _SD_ZERO * max(1.0, abs(mean)):
        return 1.0 if mean > _SD_ZERO else 0.0 if mean < -_SD_ZERO else 0.5
    p = float(stats.t.cdf(mean / (sd / math.sqrt(n)), n - 1))
    if math.isnan(p):
        return None
    return min(1.0, max(0.0, p))


def _entry(days: dict[dt.date, float], *, bar: float, floor_days: int) -> dict:
    values = list(days.values())
    n = len(values)
    total = math.fsum(values)
    p = probability_positive(values)
    if p is not None:
        # Decided on the number the reader is shown, so "p >= bar" is true of
        # what is printed and not of a digit beyond it.
        p = round(p, 6)
    if n < floor_days or p is None:
        status = INSUFFICIENT
    elif p >= bar:
        status = ELIGIBLE
    else:
        status = BELOW_BAR
    return {
        "n_days": n,
        "days_needed": max(0, floor_days - n),
        "floor_days": floor_days,
        "mean_per_day": round(total / n, 4) if n else None,
        "total": round(total, 2),
        "p": p,
        "status": status,
    }


def _empty(bar: float, floor_days: int, skipped: int = 0,
           error: str | None = None) -> dict:
    out = {"bar": bar, "floor_days": floor_days, "strategies": {},
           "all": _entry({}, bar=bar, floor_days=floor_days),
           "skipped": skipped}
    if error:
        out["error"] = error
    return out


def money_confidence(round_trips: Iterable[Any], *, bar: float = REAL_MONEY_BAR,
                     floor_days: int = FLOOR_DAYS) -> dict:
    """Per-strategy and overall money confidence from closed round trips.

    ``round_trips`` are :class:`~tbot.storage.roundtrips.RoundTrip` objects. Rows
    that are not counted real-venue money are ignored (they are history, not
    malformed); rows that cannot be read as a finished trip are counted in
    ``skipped``. Returns ``{"bar", "floor_days", "strategies": {name: entry},
    "all": entry, "skipped"}``; each entry has ``n_days``, ``days_needed``,
    ``mean_per_day``, ``total``, ``p`` and ``status``. Never raises.
    """
    try:
        by_strategy: dict[str, dict[dt.date, float]] = defaultdict(dict)
        overall: dict[dt.date, float] = {}
        skipped = 0
        for trip in round_trips:
            try:
                if not counts_as_real_money(trip):
                    continue
                closed_at = getattr(trip, "closed_at", None)
                exit_price = getattr(trip, "exit_price", None)
                if closed_at is None or exit_price is None:
                    raise ValueError("not a finished round trip")
                net = float(trip.net)
                if not math.isfinite(net):
                    raise ValueError("net is not a finite number")
                day = market_date(closed_at)     # raises on a naive timestamp
                name = strategy_of(trip)
            except Exception:
                skipped += 1
                continue
            by_strategy[name][day] = by_strategy[name].get(day, 0.0) + net
            overall[day] = overall.get(day, 0.0) + net
        return {
            "bar": bar, "floor_days": floor_days,
            "strategies": {name: _entry(days, bar=bar, floor_days=floor_days)
                           for name, days in sorted(by_strategy.items())},
            "all": _entry(overall, bar=bar, floor_days=floor_days),
            "skipped": skipped,
        }
    except Exception as exc:
        return _empty(bar, floor_days, error=type(exc).__name__)
