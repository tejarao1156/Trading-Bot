"""One summary of a set of money figures: n, mean, SD, standard error, a lower bound, and the session-clustered figures.

**What was missing (plan row 30, E7 #70, V5 #112, INV-11 #164, Kill 3 #150; 25 Nov 2026).** A money total on the page and in the
review carried a count and a noise word and, in one place only (the exit-arms report), a standard error. The record cannot tell an
edge from none: on the 39 closed ``long_term`` lots no figure is 2 standard errors from zero, and the lots of one day are not
independent draws (Friday 20 Nov alone is 8 lots and +$768.94). This module is the one place that does the arithmetic, so the
page, the end-of-day review and the day file print the same numbers with the same words.

**One method, pinned, said in every sentence.** The lower bound is ``mean - t(0.95; n - 1) x SE`` with ``SE = sd / sqrt(n)`` and
``sd`` the sample standard deviation: a ONE-SIDED 95% bound from Student's t with n - 1 degrees of freedom (the lower end of a
two-sided 90% interval), never the normal value. On the 39 lots that is -$27.99 (38 df, crit 1.686); the same-day era's 25 lots
-$54.88 (24 df). (The fixes file of 24 Nov gave -$28.10 and -$54.35: both used a multiplier of 1.690, right for neither sample.)
The ``compute_metrics`` interval (``expectancy_ci``, a two-sided 95% percentile bootstrap that needs 30 trades) is a different
number for the same sample: every figure here names its method, so the page never shows two bounds that look alike.

**The session-clustered figure.** Lots of one session share one market. When session keys are given the module also returns the
CR1 standard error of the pooled mean, clustered on the session (the formula ``api._clustered_se`` always used: each session's
deviations are summed before they are squared, with the ``G / (G - 1)`` small-sample factor), and the lower bound from t with
``G - 1`` degrees of freedom. **A one-session block has no SE** (open question 3, default): its lots are not independent, so a
per-lot SE would be small and false; the summary says so in ``se_why``. Below 10 sessions the words say the clustered figure is
rough (CR1 is biased low for few clusters).

**This module decides nothing.** Nothing reads ``lower`` to refuse, size, exit or switch a strategy: it is a reading, never a
finding. No I/O, no clock, no random numbers, no strategy name and no venue name. ``scipy`` is imported when a bound is first asked
for.

**Not claimed:** that money per lot is normal (it is skewed, so the t bound is approximate); that the clustered SE is right for
four sessions; any edge.
"""
from __future__ import annotations

import math
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from tbot.research.metrics import MIN_SAMPLE

__all__ = [
    "FLOOR",
    "INSUFFICIENT",
    "MEASURED",
    "METHOD_SENTENCE",
    "METHOD_WORDS",
    "ONE_SESSION_WHY",
    "TOO_FEW_SESSIONS",
    "PnlSummary",
    "clustered_se",
    "se_text",
    "summarize",
    "summary_json",
    "summary_text",
    "usd",
]

FLOOR = MIN_SAMPLE
"""Observations below which a summary is "insufficient" (CLAUDE.md section 5). The repository's one floor, never typed again."""

INSUFFICIENT = "insufficient"
MEASURED = "measured"
"""``measured`` says the sample reached the floor: a statement about its size, never about the money."""

CONFIDENCE = 0.95
METHOD_WORDS = "one-sided 95%, t"
METHOD_SENTENCE = (f"{METHOD_WORDS}: mean - t(0.95; n - 1) x SE with SE = sd / sqrt(n), values counted as independent; "
                   "by session: CR1 clustered SE and t with sessions - 1 df")
"""The method in one sentence (155 characters). ``summary_json`` carries it as ``method``; a payload that serves many summaries (the
all-trades view) serves it once and leaves it out of each block (the review of 25 Nov 2026: 150 copies were 10.5% of the payload)."""
"""The words every lower bound is written with."""

TOO_FEW_SESSIONS = 10
"""Under this many sessions the clustered figure is called rough in words. The hard minimum stays 2 (as ``eaMean``)."""

ONE_SESSION_WHY = "one session: the lots of one day are not independent"

_UNITS = {"lot": "lots", "window": "windows", "session": "sessions"}


def clustered_se(by_session: Mapping[Any, Sequence[float]]) -> float | None:
    """Standard error of the pooled mean, clustered on the session.

    Lots opened the same day share one market, so they are not independent draws: the sum of each session's deviations is
    squared, not each lot's (CR1, with the ``G / (G - 1)`` small-sample factor). ``None`` below two sessions or two values -- an
    unknown, never a zero. ``tbot.web.api._clustered_se`` is this function.
    """
    groups = [list(v) for v in by_session.values() if len(v)]
    g = len(groups)
    n = sum(len(v) for v in groups)
    if g < 2 or n < 2:
        return None
    mean = sum(sum(v) for v in groups) / n
    spread = sum(sum(x - mean for x in v) ** 2 for v in groups)
    return math.sqrt(spread * g / (g - 1)) / n


@lru_cache(maxsize=512)
def _t_crit(df: int) -> float | None:
    """The one-sided 95% Student t value with ``df`` degrees of freedom, or ``None`` when it cannot be computed (no bound is then
    shown: unknown, never a guessed multiplier)."""
    if df < 1:
        return None
    try:
        from scipy import stats

        value = float(stats.t.ppf(CONFIDENCE, df))
    except Exception:                                     # a missing or broken scipy gives no bound, never a wrong one
        return None
    return value if math.isfinite(value) else None


def _is_number(value: object) -> bool:
    """A finite real number. A boolean, a string and ``None`` are not money."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True, slots=True)
class PnlSummary:
    """The summary of one set of dollar figures. ``None`` is unknown, never zero.

    ``se`` treats the values as independent draws (the per-lot figure); ``se_sessions`` is the session-clustered one. ``lower`` and
    ``lower_sessions`` are one-sided 95% bounds from Student t (``n - 1`` and ``sessions - 1`` degrees of freedom). ``label`` is
    ``insufficient`` under :data:`FLOOR` observations of this summary's own unit. ``skipped`` counts the values left out because they
    were not finite numbers."""

    unit: str
    n: int
    skipped: int
    total: float
    mean: float | None
    sd: float | None
    se: float | None
    lower: float | None
    sessions: int | None
    se_sessions: float | None
    lower_sessions: float | None
    label: str
    se_why: str | None = None
    """Why ``se`` is ``None`` (an SE is never left out without a reason: INV-11)."""
    se_sessions_why: str | None = None
    """Why ``se_sessions`` is ``None``."""

    @property
    def df(self) -> int | None:
        return self.n - 1 if self.n >= 2 else None

    @property
    def df_sessions(self) -> int | None:
        return self.sessions - 1 if self.sessions is not None and self.sessions >= 2 else None


def summarize(values: Iterable[object], *, session_keys: Iterable[Hashable | None] | None = None, unit: str = "lot") -> PnlSummary:
    """The summary of ``values`` (dollars). ``session_keys`` (one per value, such as the Eastern date a lot closed) switches on the
    session-clustered figures; ``None`` says the sessions are not known.

    A value that is not a finite number (``None``, NaN, an infinity, a boolean, a string) is left out and counted in ``skipped``:
    unknown is not zero. ``unit`` is ``lot``, ``window`` or ``session``."""
    vals = list(values)
    keys = None if session_keys is None else list(session_keys)
    if keys is not None and len(keys) != len(vals):
        raise ValueError("session_keys must hold one key for each value")
    kept: list[float] = []
    kept_keys: list[Hashable | None] = []
    for i, value in enumerate(vals):
        if not _is_number(value):
            continue
        kept.append(float(value))                          # type: ignore[arg-type]
        if keys is not None:
            kept_keys.append(keys[i])
    skipped = len(vals) - len(kept)
    n = len(kept)
    if n == 0:
        return PnlSummary(unit, 0, skipped, 0.0, None, None, None, None, None, None, None, INSUFFICIENT, "no value", "no value")
    total = math.fsum(kept)
    mean = total / n
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in kept) / (n - 1)) if n >= 2 else None

    # ---- which sessions the values fall in
    sessions: int | None = None
    sessions_why: str | None = None
    if keys is None:
        sessions_why = "the sessions were not given"
    elif any(k is None for k in kept_keys):
        sessions_why = "a value had no session date"
    else:
        sessions = len(set(kept_keys))

    # ---- the per-value figure (values counted as independent draws)
    se: float | None = None
    lower: float | None = None
    se_why: str | None = None
    if n < 2:
        se_why = "fewer than 2 values"
    elif sessions == 1:
        se_why = ONE_SESSION_WHY
    else:
        se = (sd or 0.0) / math.sqrt(n)
        crit = _t_crit(n - 1)
        lower = None if crit is None else mean - crit * se

    # ---- the session-clustered figure
    se_sessions: float | None = None
    lower_sessions: float | None = None
    se_sessions_why = sessions_why
    if sessions_why is None:
        if n < 2:
            se_sessions_why = "fewer than 2 values"
        elif sessions is not None and sessions < 2:
            se_sessions_why = ONE_SESSION_WHY
        else:
            by: dict[Hashable, list[float]] = {}
            for value, key in zip(kept, kept_keys, strict=True):
                by.setdefault(key, []).append(value)       # type: ignore[arg-type]
            se_sessions = clustered_se(by)
            if se_sessions is None:
                se_sessions_why = "fewer than 2 sessions"
            elif sessions is not None:
                crit_sessions = _t_crit(sessions - 1)
                lower_sessions = None if crit_sessions is None else mean - crit_sessions * se_sessions
    return PnlSummary(unit, n, skipped, total, mean, sd, se, lower, sessions, se_sessions, lower_sessions,
                      MEASURED if n >= FLOOR else INSUFFICIENT, se_why, se_sessions_why)


# ---------------------------------------------------------------------------------------------------- words
def usd(value: float | None, *, signed: bool = False) -> str:
    """``$28.51``, or ``+$20.07`` / ``-$27.99`` when ``signed``. ``unknown`` for ``None``. A figure that rounds to zero has no sign."""
    if value is None:
        return "unknown"
    cents = round(value, 2) + 0.0
    sign = "-" if cents < 0 else ("+" if signed and cents > 0 else "")
    return f"{sign}${abs(cents):,.2f}"


def _plural(unit: str, n: int) -> str:
    return unit if n == 1 else _UNITS.get(unit, unit + "s")


def se_text(s: PnlSummary) -> str:
    """The standard-error part of the sentence, for a line that already says the count and the net: the mean, the SE (or why there
    is none), the lower bound with its method, and the session-clustered figures. The same words on every surface.

    **One reading, said on every surface (the review of 25 Nov 2026).** The net beside this text is a SUM; the SE and the bounds
    are of the MEAN of one :attr:`PnlSummary.unit`. So the mean is "a lot", the SE follows it, and every bound says "per lot":
    a bound of -$54.88 per lot beside a net of -$285.28 is two figures of two things, and a bare number would read as a lower
    bound above its own estimate."""
    if s.n == 0:
        return f"no {s.unit}: nothing to summarise (unknown, never read as zero)"
    parts = [f"mean {usd(s.mean, signed=True)} a {s.unit}"]
    if s.se is None:
        parts.append(f"SE n/a ({s.se_why})")
    elif s.sd == 0:
        parts.append(f"SE {usd(s.se)} (no spread: every {s.unit} was the same)")
    else:
        parts.append(f"SE {usd(s.se)} ({_plural(s.unit, 2)} counted as independent)")
    if s.lower is not None and s.df is not None:
        parts.append(f"lower bound {usd(s.lower, signed=True)} per {s.unit} ({METHOD_WORDS}, {s.df} df)")
    if s.se_sessions is not None and s.lower_sessions is not None and s.df_sessions is not None:
        rough = f", {s.sessions} sessions: too few to trust" if (s.sessions or 0) < TOO_FEW_SESSIONS else ""
        parts.append(f"by session: SE {usd(s.se_sessions)}, lower bound {usd(s.lower_sessions, signed=True)} per {s.unit} "
                     f"({METHOD_WORDS}, {s.df_sessions} df{rough})")
    return "; ".join(parts)


def summary_text(s: PnlSummary, *, fees: str, with_label: bool = True) -> str:
    """The ONE sentence, with the same words on every surface that prints it. ``fees`` is ``after fees`` (the ledger's real
    lots) or ``before fees`` (a modelled row). It states a reading and never a verdict: under :data:`FLOOR` it says so.
    ``with_label=False`` leaves out the closing word about the sample size, for a caller that judges it on another unit (the
    Kill-3 line judges on independent windows, because the lots overlap)."""
    if s.n == 0:
        return (f"no {s.unit}: nothing to summarise (unknown, never read as zero)"
                + (f"; {s.skipped} left out as not a number" if s.skipped else ""))
    where = f" on {s.sessions} {_plural('session', s.sessions)}" if s.sessions is not None else ""
    parts = [f"n={s.n} {_plural(s.unit, s.n)}{where}", f"net {usd(s.total, signed=True)} {fees}", se_text(s)]
    if s.skipped:
        parts.append(f"{s.skipped} left out as not a number")
    if with_label:
        if s.label == INSUFFICIENT:
            parts.append(f"insufficient: n={s.n} of {FLOOR}, a reading, not a finding")
        else:
            parts.append(f"{s.label}: n={s.n} reaches the floor of {FLOOR}; a bound under zero says the data cannot exclude a mean "
                         "under zero, not that it loses")
    return "; ".join(parts)


def _cent(value: float | None) -> float | None:
    return None if value is None else round(value, 2) + 0.0


def summary_json(s: PnlSummary) -> dict[str, Any]:
    """The served form: fixed keys, dollars rounded to the cent, ``None`` for an unknown. Holds no verdict word and no colour."""
    return {"unit": s.unit, "n": s.n, "skipped": s.skipped, "total": _cent(s.total) if s.n else None,
            "mean": _cent(s.mean), "sd": _cent(s.sd), "se": _cent(s.se), "lower": _cent(s.lower), "df": s.df,
            "sessions": s.sessions, "se_sessions": _cent(s.se_sessions), "lower_sessions": _cent(s.lower_sessions),
            "df_sessions": s.df_sessions, "label": s.label, "floor": FLOOR, "se_why": s.se_why,
            "se_sessions_why": s.se_sessions_why,
            "method": METHOD_SENTENCE}
