"""The tier drift check (LEARNING-LOOP T3.8, 17 Nov 2026).

**The question.** The loop judges on the bot's own recorded Webull book. Bought OPRA data
(``cbbo-1m``) is a second tier, and a rule judged on one tier says nothing until the two are known
to agree. On the sessions held in BOTH tiers, replay the controls (the four copies of the live
strategies) on each and report the difference. Tiers are never pooled (CLAUDE.md section 2): this
reports a difference between two results, and blends nothing.

**What "held in both" means.** A session whose date is in the own book on disk AND has a full
session of bought OPRA quotes in the local data cache (a slice that spans at least 95% of the
session; a 12-minute subset of a day is not the day). Both are read from disk. **Nothing is
bought and no vendor is called**: the cache reader is the one the replay tier already uses
(``tbot.research.opra_cache``), which constructs no client and opens no socket.

**Under 30 sessions it reads "insufficient"** (CLAUDE.md section 5), and says how many were
compared. Below the floor it still lists what it found, so the reader can see why. With no bought
session in common it says ``insufficient (0 sessions)`` and that no bought data overlaps the book.

**What is not built, and the check says so.** The own-book side is the nightly's own
``session_result`` rows for the controls (a session the nightly has replayed). The BOUGHT side
needs a session loop that walks OPRA minutes through the same interpreter: open interest,
implied volatility and delta are not in the vendor's data, so they must be computed for the
picker's band, labelled computed (plan T1.4, ``bought.py``). That loop is not built, so
:func:`bought_tier_not_built` answers "not built" for every session and none is compared. The
function that WOULD compare (:func:`check`) is complete and tested with a stand-in for the missing
loop; building ``bought.py`` and passing it in is all that is left.

Because nothing can be compared yet, **the nightly does not scan the bought-data cache at all**
(``nightly._tier_drift``): a scan reads the end of every cached file, and the whole of a compressed
one, every night, to report a number that cannot move. Its report line says the scan is skipped and
why. Once a bought-tier replay exists and is passed to the check, the cache is scanned.

**Not claimed:** that the two tiers agree or disagree. Today nothing is compared.

Nothing here reads the clock, opens a socket, buys data or writes a file: it returns a report that
the nightly puts in its own report.
"""
from __future__ import annotations

import datetime as dt
import math
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.market_calendar import session_for
from tbot.research import opra_cache
from tbot.research import option_book_replay as book
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules import vocabulary as vocab

__all__ = [
    "CONTROL_IDS", "FLOOR_SESSIONS", "FULL_SESSION_SHARE", "LABEL", "TierReplay", "TierResult",
    "Unavailable", "bought_sessions", "bought_tier_not_built", "check", "held_in_both",
    "own_book_dates", "own_replay_from_db",
]

FLOOR_SESSIONS = stats.MIN_INDEPENDENT
"""Under this many compared sessions every figure reads "insufficient" (30)."""
FULL_SESSION_SHARE = 0.95
"""A bought slice is the session if it spans at least this share of the session's own minutes."""
CONTROL_IDS = tuple(sorted(vocab.CONTROL_RULE_IDS))
"""The controls replayed on both tiers: the live strategies' copies, as registered."""
LABEL = ("tier drift: a difference between two replays of the controls, never a pooled result; "
         "virtual replay, not paper")


@dataclass(frozen=True)
class TierResult:
    """One control's result on one session of one tier: the session net (one contract a lot, fees
    charged) and the lots it held. ``judged`` is False for a degraded session."""

    net: float | None
    lots: int
    judged: bool


@dataclass(frozen=True)
class Unavailable:
    """A tier that cannot give a session's controls, with the reason in words."""

    reason: str


TierReplay = Callable[[dt.date], "Mapping[str, TierResult] | Unavailable"]
"""A tier's result for one session: ``{control id: TierResult}`` or why there is none."""


def bought_tier_not_built(day: dt.date) -> Unavailable:
    """The bought side of the comparison today: the controls cannot be replayed on OPRA minutes
    because the session loop for that tier (plan T1.4 ``bought.py``) is not built."""
    return Unavailable("the controls cannot be replayed on the bought tier: its session loop "
                       "(T1.4 bought.py: OPRA minutes through the interpreter, with computed "
                       "delta and implied volatility) is not built")


# ----------------------------------------------------------------------------- the sessions
def bought_sessions(cache_dir: str | Path | None) -> tuple[dict[dt.date, float], str | None]:
    """The sessions with a full session of bought OPRA quotes in ``cache_dir``, each with the
    minutes its slice spans, and a reason when the cache could not be read or was not named.

    A slice that spans less than :data:`FULL_SESSION_SHARE` of its session is left out: a 12-minute
    subset of a day would otherwise count as the day."""
    if cache_dir is None:
        return {}, "no bought-data cache was named, so no bought session is known"
    root = Path(cache_dir)
    if not root.is_dir():
        return {}, f"the bought-data cache {root} is not there"
    try:
        found = opra_cache.opra_sessions(root)
    except (OSError, ValueError) as exc:
        return {}, f"the bought-data cache could not be read ({exc})"
    full: dict[dt.date, float] = {}
    for day, piece in found.items():
        when = session_for(day)
        if when is None:
            continue
        length = (when.close - when.open).total_seconds() / 60.0
        if piece.span_minutes >= FULL_SESSION_SHARE * length:
            full[day] = piece.span_minutes
    return full, None


def held_in_both(own_dates: Sequence[dt.date], bought: Mapping[dt.date, float]
                 ) -> list[dt.date]:
    """The dates in the own book and with a full bought session, oldest first."""
    return sorted(set(own_dates) & set(bought))


def own_replay_from_db(conn: sqlite3.Connection, tier: str) -> TierReplay:
    """The own-book side: the controls' ``session_result`` rows the nightly stored for a session.
    A session the nightly has not replayed (they start at the first registration) is unavailable,
    never an empty result."""
    rows: dict[dt.date, dict[str, TierResult]] = {}
    for day, rule_id, judged, net, lots in conn.execute(
            "SELECT session_date, rule_id, judged, net, lots FROM session_result "
            "WHERE kind = 'control' AND tier = ? ORDER BY session_date, rule_id",
            (tier,)).fetchall():
        rows.setdefault(dt.date.fromisoformat(day), {})[rule_id] = TierResult(
            None if net is None else float(net), int(lots or 0), bool(judged))

    def replay(day: dt.date) -> Mapping[str, TierResult] | Unavailable:
        found = rows.get(day)
        if not found:
            return Unavailable("the nightly has not replayed this session on the own tier "
                               "(it starts at the first rule's registration)")
        return found

    return replay


# ---------------------------------------------------------------------------------- the check
def _interval(diffs: Sequence[float]) -> dict[str, float | int | None]:
    n = len(diffs)
    mean = math.fsum(diffs) / n
    if n < 2:
        return {"n": n, "mean": mean, "sd": None, "low": None, "high": None}
    sd = math.sqrt(math.fsum((d - mean) ** 2 for d in diffs) / (n - 1))
    half = stats.student_t_quantile(0.975, n - 1) * sd / math.sqrt(n)
    return {"n": n, "mean": mean, "sd": sd, "low": mean - half, "high": mean + half}


def check(*, own_dates: Sequence[dt.date], bought: Mapping[dt.date, float],
          bought_note: str | None, own: TierReplay,
          bought_replay: TierReplay = bought_tier_not_built,
          controls: Sequence[str] = CONTROL_IDS, floor: int = FLOOR_SESSIONS) -> dict[str, Any]:
    """The drift report: how many sessions are held in both tiers, how many could be compared, and
    (at the floor or above) the mean difference per control with a 95% interval.

    A session is compared only when BOTH tiers return a judged result for EVERY control; a tier
    that has none, or a degraded session, is listed with its reason and left out. Below ``floor``
    compared sessions every figure reads "insufficient" and no mean is shown."""
    held = held_in_both(own_dates, bought)
    compared: list[dt.date] = []
    not_compared: dict[str, str] = {}
    per_control: dict[str, list[tuple[float, float]]] = {c: [] for c in controls}
    for day in held:
        mine, theirs = own(day), bought_replay(day)
        why = None
        if isinstance(mine, Unavailable) or isinstance(theirs, Unavailable):
            why = "; ".join(f"{tier} tier: {r.reason}" for tier, r in
                            (("own", mine), ("bought", theirs)) if isinstance(r, Unavailable))
        else:
            for control in controls:
                a, b = mine.get(control), theirs.get(control)
                if a is None or b is None:
                    why = f"{control} has no result on the {'own' if a is None else 'bought'} tier"
                elif not (a.judged and b.judged and a.net is not None and b.net is not None):
                    why = f"{control} was degraded on at least one tier (not counted)"
                if why:
                    break
        if why is not None:
            not_compared[day.isoformat()] = why
            continue
        compared.append(day)
        for control in controls:
            per_control[control].append((mine[control].net, theirs[control].net))
    n = len(compared)
    report: dict[str, Any] = {
        "label": LABEL, "floor": floor, "sessions": n,
        "held_in_both": [d.isoformat() for d in held],
        "own_book_dates": len(own_dates), "bought_sessions": len(bought),
        "not_compared": not_compared, "bought_note": bought_note, "controls": list(controls),
    }
    if n < floor:
        report["status"] = "insufficient"
        if not held:
            why = bought_note or ("no bought OPRA session overlaps the own book "
                                  f"({len(own_dates)} own-book dates, {len(bought)} bought "
                                  "sessions, none in common)")
            report["reads"] = f"insufficient (0 sessions): {why}"
        else:
            reasons = sorted(set(not_compared.values()))
            report["reads"] = (
                f"insufficient ({n} sessions compared, floor {floor}): {len(held)} session(s) are "
                f"held in both tiers ({', '.join(d.isoformat() for d in held[:3])}"
                f"{', ...' if len(held) > 3 else ''}); "
                + ("; ".join(reasons[:2]) if reasons else "none could be compared"))
        return report
    report["status"] = "measured"
    report["difference"] = {}
    for control, pairs in per_control.items():
        own_nets = [a for a, _ in pairs]
        bought_nets = [b for _, b in pairs]
        report["difference"][control] = {
            "own_mean": math.fsum(own_nets) / len(own_nets),
            "bought_mean": math.fsum(bought_nets) / len(bought_nets),
            "own_minus_bought": _interval([a - b for a, b in pairs])}
    worst = max(report["difference"].items(),
                key=lambda kv: abs(kv[1]["own_minus_bought"]["mean"]))
    report["reads"] = (f"{n} sessions compared: the control with the widest gap is {worst[0]}, "
                       f"own minus bought ${worst[1]['own_minus_bought']['mean']:+,.2f} a session "
                       "(a difference between two tiers, not a pooled result)")
    return report


def own_book_dates(book_root: str | Path) -> list[dt.date]:
    """The dates the own recorded book holds on disk."""
    return list(book.book_dates_on_disk(book_root))
