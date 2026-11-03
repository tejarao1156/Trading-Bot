"""The strategy space's evidence: what a strategy side has earned, and whether that is enough to buy.

Three pieces, all pre-registered in docs/strategy-space.md (sections 4, 5, 6 and 14.2):

* :func:`load_backtest` reads ``evidence/backtest.json`` (written by the backtest CLI) and never
  raises: a missing file, unreadable JSON, another schema number or a missing field each give their own
  status and NO sides, so the caller can say why the evidence is absent instead of guessing.
* :func:`gate` is section 5 and nothing else. For one side's outcomes in its decisive tier it answers
  ELIGIBLE, INSUFFICIENT or NEGATIVE. The sample floor is 30 and cannot be lowered; the bound is
  ``mean - z * sd / sqrt(n)`` with the sample standard deviation (ddof 1) and the Bonferroni z of 2.77;
  the underlying tier must also be stable across folds. A statistic below the floor is reported as
  insufficient and carries no number (CLAUDE.md section 5).
* :func:`table` builds the verdict for every side. The option tier (dollars per contract) is the
  backtest's recorded-book trades plus the CLOSED, non-stale trades of the live shadow book; once it
  holds ``min_trades`` it decides, otherwise the underlying tier (basis points, already net of the
  friction hurdle) does. The tiers are never blended.

**Writer / cycle.** The backtest CLI writes the file once, offline; the shadow book
(``tbot.strategy_space.shadow``) appends a closed trade whenever the exit ladder sells one.
**Reader / visible.** ``live.py`` calls :func:`load_backtest` at boot and :func:`table` when the shadow
book changes, hands the table to ``selector.pick`` and to the page's view. **Restart.** Both inputs are
on disk, so the table is rebuilt identically; nothing here keeps state.

Unknown is not zero: a null or non-finite sample is dropped and counted in the note, never read as 0.0,
and a side with no data in either tier is ``NO_EVIDENCE``, not ``INSUFFICIENT``.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from tbot.compute.timeto import market_date
from tbot.strategy_space.types import (
    DEFAULT_BOUND_Z,
    DEFAULT_MIN_FOLD_FRACTION,
    MIN_FOLD_FIRES,
    MIN_TRADES_FLOOR,
    SIDES,
    ShadowTrade,
    Side,
    SideEvidence,
    SideKey,
    Tier,
)

log = logging.getLogger(__name__)

__all__ = [
    "BACKTEST_SCHEMA",
    "UNITS_OPTION",
    "UNITS_UNDERLYING",
    "BacktestEvidence",
    "BacktestSide",
    "gate",
    "load_backtest",
    "no_evidence",
    "table",
]

BACKTEST_SCHEMA = 1
"""The ``schema`` number of ``evidence/backtest.json`` (docs/strategy-space.md section 14.2)."""

UNITS_OPTION = "dollars per contract"
UNITS_UNDERLYING = "bp net of hurdle"

BacktestStatus = Literal["ok", "missing", "unreadable", "wrong_schema"]


# ----------------------------------------------------------------------------------- the file
@dataclass(frozen=True)
class BacktestSide:
    """One strategy side's raw outcomes from the backtest file (section 14.2), per tier."""

    strategy_id: str
    side: Side
    samples_bp: tuple[float, ...] = ()
    """Per-fire underlying outcomes, ALREADY NET of the hurdle (signed return in bp minus hurdle)."""
    fold_labels: tuple[str, ...] = ()
    fold_means: tuple[float, ...] = ()
    """Each the mean of that fold's samples. Folds are calendar years (daily/weekly) or weeks."""
    fold_counts: tuple[int, ...] | None = None
    """Fires per fold, when the file says. ``None``: every listed fold is taken to qualify."""
    underlying_first: dt.date | None = None
    underlying_last: dt.date | None = None
    samples_dollars: tuple[float, ...] = ()
    """Per-contract option P&L after fees, from the recorded books."""
    option_first: dt.date | None = None
    option_last: dt.date | None = None


@dataclass(frozen=True)
class BacktestEvidence:
    """The parsed backtest file, or the reason there is none. ``sides`` is empty unless ``status``
    is ``"ok"``."""

    status: BacktestStatus
    sides: Mapping[SideKey, BacktestSide] = field(default_factory=dict)
    generated_at: str | None = None
    git_sha: str | None = None
    hurdle_bp: float | None = None
    note: str = ""


def _bad(status: BacktestStatus, note: str) -> BacktestEvidence:
    return BacktestEvidence(status=status, note=note)


def _number(x: Any) -> float:
    """A sample as a float. Anything that is not a real number is NaN: unknown, never zero."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return math.nan
    return float(x)


def _date(x: Any) -> dt.date | None:
    if not isinstance(x, str) or len(x) < 10:
        return None
    try:
        return dt.date.fromisoformat(x[:10])
    except ValueError:
        return None


def _list(node: Any, key: str, where: str, problems: list[str]) -> list[Any] | None:
    if not isinstance(node, dict) or key not in node:
        problems.append(f"{where}.{key} is missing")
        return None
    if not isinstance(node[key], list):
        problems.append(f"{where}.{key} is not a list")
        return None
    return node[key]


def _parse_side(raw: Any, index: int, problems: list[str]) -> BacktestSide | None:
    where = f"sides[{index}]"
    if not isinstance(raw, dict):
        problems.append(f"{where} is not an object")
        return None
    sid, side = raw.get("strategy_id"), raw.get("side")
    if not isinstance(sid, str) or not sid:
        problems.append(f"{where}.strategy_id is missing")
    if side not in SIDES:
        problems.append(f"{where}.side is {side!r}, not 'call' or 'put'")
    under, option = raw.get("underlying"), raw.get("option")
    if not isinstance(under, dict):
        problems.append(f"{where}.underlying is missing")
    if not isinstance(option, dict):
        problems.append(f"{where}.option is missing")
    if problems:
        return None
    bp = _list(under, "samples_bp", f"{where}.underlying", problems)
    labels = _list(under, "fold_labels", f"{where}.underlying", problems)
    means = _list(under, "fold_means", f"{where}.underlying", problems)
    dollars = _list(option, "samples_dollars", f"{where}.option", problems)
    if problems or bp is None or labels is None or means is None or dollars is None:
        return None
    counts: tuple[int, ...] | None = None
    if isinstance(under.get("fold_counts"), list):
        # A count that is not a whole number cannot qualify a fold: -1 is below every floor.
        counts = tuple(c if isinstance(c, int) and not isinstance(c, bool) and c >= 0 else -1
                       for c in under["fold_counts"])
    return BacktestSide(
        strategy_id=sid, side=side, samples_bp=tuple(_number(x) for x in bp),
        fold_labels=tuple(str(x) for x in labels), fold_means=tuple(_number(x) for x in means),
        fold_counts=counts, underlying_first=_date(under.get("first")),
        underlying_last=_date(under.get("last")), samples_dollars=tuple(_number(x) for x in dollars),
        option_first=_date(option.get("first")), option_last=_date(option.get("last")))


def _parse(doc: Any) -> BacktestEvidence:
    if not isinstance(doc, dict):
        return _bad("wrong_schema", "the backtest file is not a JSON object")
    schema = doc.get("schema")
    if isinstance(schema, bool) or not isinstance(schema, int) or schema != BACKTEST_SCHEMA:
        return _bad("wrong_schema", f"the backtest file has schema {schema!r}; this reader knows "
                                    f"schema {BACKTEST_SCHEMA}")
    problems: list[str] = []
    for key in ("generated_at", "git_sha", "hurdle", "sides"):
        if key not in doc:
            problems.append(f"{key} is missing")
    hurdle = doc.get("hurdle")
    if "hurdle" in doc and (not isinstance(hurdle, dict) or "bp" not in hurdle):
        problems.append("hurdle.bp is missing")
    if "sides" in doc and not isinstance(doc["sides"], list):
        problems.append("sides is not a list")
    if problems:
        return _bad("wrong_schema", "the backtest file is incomplete: " + "; ".join(problems[:4]))
    sides: dict[SideKey, BacktestSide] = {}
    for index, raw in enumerate(doc["sides"]):
        side_problems: list[str] = []
        parsed = _parse_side(raw, index, side_problems)
        if parsed is None:
            return _bad("wrong_schema", "the backtest file is incomplete: "
                        + "; ".join(side_problems[:4]))
        key = (parsed.strategy_id, parsed.side)
        if key in sides:
            return _bad("wrong_schema", f"the backtest file lists {key[0]} {key[1]} twice")
        sides[key] = parsed
    bp = hurdle.get("bp")
    hurdle_bp = float(bp) if isinstance(bp, (int, float)) and not isinstance(bp, bool) \
        and math.isfinite(bp) else None
    generated, sha = doc.get("generated_at"), doc.get("git_sha")
    return BacktestEvidence(
        status="ok", sides=sides, generated_at=generated if isinstance(generated, str) else None,
        git_sha=sha if isinstance(sha, str) else None, hurdle_bp=hurdle_bp, note="")


def load_backtest(path: str | os.PathLike[str]) -> BacktestEvidence:
    """Read ``evidence/backtest.json``. Never raises; the status says what happened.

    ``missing`` (no file), ``unreadable`` (not bytes of UTF-8 JSON, or the OS refused), ``wrong_schema``
    (another schema number, not an object, or a field of section 14.2 absent), or ``ok``. Anything but
    ``ok`` carries no sides: a half-read file is not evidence.
    """
    try:
        p = Path(path)
        if not p.exists():
            return _bad("missing", f"no backtest file at {p}")
        try:
            text = p.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return _bad("unreadable", f"the backtest file could not be read: {type(exc).__name__}")
        try:
            doc = json.loads(text)
        except ValueError as exc:          # JSONDecodeError is a ValueError
            return _bad("unreadable", f"the backtest file is not valid JSON: {exc}")
        return _parse(doc)
    except Exception as exc:               # the last line of defence: a stage never raises
        log.exception("the backtest file could not be loaded")
        return _bad("unreadable", f"the backtest file raised {type(exc).__name__} while loading")


# ------------------------------------------------------------------------------------- the gate
def _floor(min_trades: Any) -> tuple[int, bool]:
    """The sample floor: ``min_trades`` but never below 30. The bool says it was raised."""
    try:
        asked = int(min_trades)
    except (TypeError, ValueError, OverflowError):
        return MIN_TRADES_FLOOR, True
    return (asked, False) if asked >= MIN_TRADES_FLOOR else (MIN_TRADES_FLOOR, True)


def _finite(x: Any) -> bool:
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)


def _clean(samples: Sequence[Any]) -> tuple[list[float], int]:
    kept = [float(x) for x in samples if _finite(x)]
    return kept, len(samples) - len(kept)


def _folds(fold_means: Sequence[Any] | None, fold_counts: Sequence[Any] | None
           ) -> tuple[int, int, str]:
    """``(qualifying folds, positive folds, why)``. Counts only folds with MIN_FOLD_FIRES or more
    fires when counts are given; with none, every listed fold qualifies. A fold mean that is not a
    finite number is not a fold."""
    if fold_means is None:
        return 0, 0, "no fold data"
    means = list(fold_means)
    if fold_counts is not None:
        counts = list(fold_counts)
        if len(counts) != len(means):
            return 0, 0, "the fold counts do not line up with the fold means"
        means = [m for m, c in zip(means, counts, strict=True)
                 if isinstance(c, int) and not isinstance(c, bool) and c >= MIN_FOLD_FIRES]
    usable = [float(m) for m in means if _finite(m)]
    return len(usable), sum(1 for m in usable if m > 0.0), ""


def gate(samples: Sequence[float], *, strategy_id: str, side: Side, tier: Tier, units: str,
         z: float, min_trades: int, fold_means: Sequence[float] | None, min_fold_fraction: float,
         fold_counts: Sequence[int] | None = None, window_first: dt.date | None = None,
         window_last: dt.date | None = None) -> SideEvidence:
    """The pre-registered gate (docs/strategy-space.md section 5) for one side in one tier.

    * ``n < min_trades`` (never below 30): INSUFFICIENT, and no statistic is reported.
    * Every sample identical (``sd == 0``): INSUFFICIENT, the spread cannot be measured. Never ELIGIBLE.
    * ``bound = mean - z * sd / sqrt(n)`` with ``sd`` the sample standard deviation (ddof 1);
      ``bound <= 0``: NEGATIVE.
    * Underlying tier only: fewer than 2 qualifying folds, or a positive-fold fraction under
      ``min_fold_fraction``: NEGATIVE, the note names the fold check. ``fold_counts`` (fires per fold)
      is optional; with it only folds holding ``MIN_FOLD_FIRES`` or more count.
    * Otherwise ELIGIBLE, ``score = mean / sd - z / sqrt(n)``.

    NaN and infinite samples are dropped and counted in the note. Never raises on bad numbers.
    """
    floor, raised = _floor(min_trades)
    notes: list[str] = []
    if raised:
        notes.append(f"min_trades raised to {MIN_TRADES_FLOOR}, the floor")
    if not (_finite(z) and z > 0.0):
        notes.append(f"z {z!r} is not usable; the pre-registered {DEFAULT_BOUND_Z} was used")
        z = DEFAULT_BOUND_Z
    if not (_finite(min_fold_fraction) and 0.0 < min_fold_fraction <= 1.0):
        notes.append(f"min_fold_fraction {min_fold_fraction!r} is not usable; "
                     f"{DEFAULT_MIN_FOLD_FRACTION} was used")
        min_fold_fraction = DEFAULT_MIN_FOLD_FRACTION
    clean, dropped = _clean(samples)
    if dropped:
        notes.append(f"{dropped} non-finite sample(s) dropped")
    n = len(clean)
    base: dict[str, Any] = dict(strategy_id=strategy_id, side=side, tier=tier, units=units, n=n,
                                window_first=window_first, window_last=window_last)

    def verdict(status: str, why: str, **stats: Any) -> SideEvidence:
        return SideEvidence(status=status, note="; ".join([why, *notes]), **base, **stats)

    if n < floor:
        return verdict("INSUFFICIENT",
                       f"n={n} of the {floor} the sample floor needs; no statistic is reported below it")
    mean = math.fsum(clean) / n
    if max(clean) == min(clean):
        return verdict("INSUFFICIENT",
                       f"all {n} samples are identical, so their spread cannot be measured")
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in clean) / (n - 1))      # ddof = 1
    bound = mean - z * sd / math.sqrt(n)
    score = mean / sd - z / math.sqrt(n)
    stats: dict[str, Any] = dict(mean=mean, sd=sd, bound=bound, score=score)
    qualifying = positive = 0
    if tier == "underlying":
        qualifying, positive, why_folds = _folds(fold_means, fold_counts)
        stats.update(folds_positive=positive, folds_counted=qualifying)
        if why_folds:
            notes.append(why_folds)
    if bound <= 0.0:
        return verdict("NEGATIVE", f"the lower bound {bound:+.3f} {units} (mean {mean:+.3f}, "
                                   f"sd {sd:.3f}, z {z:g}, n {n}) is not above 0", **stats)
    if tier == "underlying":
        if qualifying < 2:
            return verdict("NEGATIVE",
                           f"fold check failed: {qualifying} fold(s) with {MIN_FOLD_FIRES}+ fires, "
                           "at least 2 are needed", **stats)
        if positive / qualifying < min_fold_fraction:
            return verdict("NEGATIVE",
                           f"fold check failed: {positive} of {qualifying} folds positive "
                           f"({positive / qualifying:.0%}), {min_fold_fraction:.0%} are needed",
                           **stats)
    return verdict("ELIGIBLE", f"the lower bound {bound:+.3f} {units} is above 0 "
                               f"(mean {mean:+.3f}, sd {sd:.3f}, z {z:g}, n {n})", **stats)


# ------------------------------------------------------------------------------------ the table
def no_evidence(strategy_id: str, side: Side, note: str) -> SideEvidence:
    """A side nothing is known about: no backtest samples and no closed shadow trade."""
    return SideEvidence(strategy_id=strategy_id, side=side, status="NO_EVIDENCE", tier=None,
                        units="", n=0, note=note)


@dataclass
class _Shadow:
    pnls: list[float] = field(default_factory=list)
    first: dt.date | None = None
    last: dt.date | None = None


def _shadow_pool(trades: Sequence[ShadowTrade], through: dt.date | None = None
                 ) -> dict[SideKey, _Shadow]:
    """The closed, fresh-quote trades by side. An open trade, a trade flagged stale and a trade with no
    readable result are not evidence (docs/strategy-space.md section 6). With ``through``, a trade
    entered on or before that market date is left out too (see :func:`table`)."""
    pool: dict[SideKey, _Shadow] = {}
    for t in trades:
        if not t.closed or t.stale_quotes or not _finite(t.pnl_dollars):
            continue
        try:
            opened, closed = market_date(t.entry_at), market_date(t.exit_at)  # type: ignore[arg-type]
        except ValueError:
            # A naive timestamp is an error, not a default-to-UTC: the trade has no date, so it is
            # not evidence. Skipped (never guessed at), and the rest of the table is still built.
            log.error("shadow trade %s %s %s has a naive timestamp; left out of the evidence",
                      t.strategy_id, t.side, t.bar_end)
            continue
        if through is not None and opened <= through:
            continue
        slot = pool.setdefault((t.strategy_id, t.side), _Shadow())
        slot.pnls.append(float(t.pnl_dollars))               # type: ignore[arg-type]
        slot.first = opened if slot.first is None else min(slot.first, opened)
        slot.last = closed if slot.last is None else max(slot.last, closed)
    return pool


def _span(*pairs: tuple[dt.date | None, dt.date | None]) -> tuple[dt.date | None, dt.date | None]:
    firsts = [a for a, _ in pairs if a is not None]
    lasts = [b for _, b in pairs if b is not None]
    return (min(firsts) if firsts else None), (max(lasts) if lasts else None)


def table(backtest: BacktestEvidence, shadow_closed: Sequence[ShadowTrade], *, z: float,
          min_trades: int, min_fold_fraction: float, strategy_ids: Sequence[str] | None = None,
          exclude_shadow_through: dt.date | None = None) -> dict[SideKey, SideEvidence]:
    """The verdict for every known side (docs/strategy-space.md sections 4, 5 and 6).

    The option-tier pool of a side is the backtest's ``samples_dollars`` plus the ``pnl_dollars`` of
    every CLOSED, non-stale shadow trade for that side. With ``min_trades`` or more in the pool the
    option tier decides; otherwise the underlying tier does. A side with no data in either tier is
    ``NO_EVIDENCE``. If the backtest is not ``ok`` every side present in the shadow book is judged on
    its shadow trades alone (option tier), with a note that the backtest file is not usable, and no
    sample from the unusable file is read.

    ``strategy_ids`` (optional) names the strategies the caller wants a row for; every side of each
    that is not otherwise known comes back ``NO_EVIDENCE`` with the reason.

    ``exclude_shadow_through`` (optional, default: none) is a market date; a shadow trade entered on
    or before it is not pooled. The spec pools every closed non-stale shadow trade, and that stays the
    default. Use it when the backtest file was generated over days the shadow book also graded: the
    recorded books hold those very fires, so pooling both counts each fire twice. Pass the last date
    of the backtest's option window (``BacktestSide.option_last``).
    """
    floor, _ = _floor(min_trades)
    ok = backtest.status == "ok"
    sides = dict(backtest.sides) if ok else {}
    pool = _shadow_pool(shadow_closed, exclude_shadow_through)
    keys: set[SideKey] = set(sides) | set(pool)
    for sid in strategy_ids or ():
        keys.update((sid, s) for s in SIDES)
    absent = ("" if ok else f"backtest {backtest.status} ({backtest.note or 'no reason given'}); "
                            "judged on the live shadow book alone; ")
    out: dict[SideKey, SideEvidence] = {}
    for key in sorted(keys):
        strategy_id, side = key
        bt, live = sides.get(key), pool.get(key, _Shadow())
        option = [*(bt.samples_dollars if bt else ()), *live.pnls]
        under = bt.samples_bp if bt else ()
        n_option = sum(1 for x in option if _finite(x))
        n_under = sum(1 for x in under if _finite(x))
        if n_option == 0 and n_under == 0:
            out[key] = no_evidence(strategy_id, side, absent + "no backtest samples and no closed "
                                                              "shadow trade for this side")
            continue
        window_option = _span((bt.option_first if bt else None, bt.option_last if bt else None),
                              (live.first, live.last))
        if n_option >= floor or n_under == 0:
            result = gate(option, strategy_id=strategy_id, side=side, tier="option",
                          units=UNITS_OPTION, z=z, min_trades=min_trades, fold_means=None,
                          min_fold_fraction=min_fold_fraction, window_first=window_option[0],
                          window_last=window_option[1])
        else:
            result = gate(under, strategy_id=strategy_id, side=side, tier="underlying",
                          units=UNITS_UNDERLYING, z=z, min_trades=min_trades,
                          fold_means=bt.fold_means if bt else None,
                          min_fold_fraction=min_fold_fraction,
                          fold_counts=bt.fold_counts if bt else None,
                          window_first=bt.underlying_first if bt else None,
                          window_last=bt.underlying_last if bt else None)
            if n_option:
                result = _with_note(result, f"option tier holds {n_option} of the {floor} trades "
                                            "it needs to decide")
        out[key] = _with_note(result, absent.rstrip("; ")) if absent else result
    return out


def _with_note(result: SideEvidence, extra: str) -> SideEvidence:
    from dataclasses import replace

    return replace(result, note="; ".join(x for x in (extra, result.note) if x))
