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
  backtest's recorded-book trades plus the CLOSED, non-stale trades of the live shadow book that count
  (see "Changes" below); once it holds ``min_trades`` it decides, otherwise the underlying tier (basis
  points, already net of the friction hurdle) does. The tiers are never blended.

**Writer / cycle.** The backtest CLI writes the file once, offline; the shadow book
(``tbot.shadow_learning.strategy_space.shadow``) appends a closed trade whenever the exit ladder sells one.
**Reader / visible.** ``live.py`` calls :func:`load_backtest` at boot and :func:`table` when the shadow
book changes, hands the table to ``selector.pick`` and to the page's view. **Restart.** Both inputs are
on disk, so the table is rebuilt identically; nothing here keeps state.

Unknown is not zero: a null or non-finite sample is dropped and counted in the note, never read as 0.0,
and a side with no data in either tier is ``NO_EVIDENCE``, not ``INSUFFICIENT``. A closed shadow trade
that is not counted is counted in the note too, with the reason.

**Changes to sections 5 and 6, 3 Nov 2026.** Section 6 pools every closed, fresh shadow trade into the
option tier, and section 5 counts each one as an observation. The first review of this group found two
flaws in that. Both changes below make the gate stricter, never looser. No backtest result and no
shadow result was read to make them; whoever did read one must say so in docs/strategy-space.md.

1. *A fire is counted once.* The recorded books the backtest reads are the live quotes the shadow book
   grades, so for each session the books cover a fire is in the backtest samples AND in the shadow
   book. Pooled twice, ``n`` and the bound's ``sqrt(n)`` are too big and the floor of 30 is met with
   about 15 fires. A shadow trade entered on or before the end of the backtest's books is not pooled.
   The end is the later of ``data.option_books.last`` (``BacktestEvidence.option_books_last``) and the
   side's last sample date. A side with samples and no date for either has none of its shadow trades
   pooled: nothing says which ones the samples hold, and pooling them is the optimistic guess.
   A side with no samples has nothing to duplicate and pools all of them. ``table(...,
   exclude_shadow_through=...)`` overrides the date for every side.
2. *A session is one observation.* Fires of one session ride the same underlying move, and the gate
   takes ``n`` at face value, so ten of them are not ten observations. With a daily move as large as a
   trade's own noise, a side with NO edge was called ELIGIBLE 14.9% of the time from 30 fires in 3
   sessions (31.7% from 30 in one), against the designed 0.28% (1,000 to 2,000 trials a row, the real
   gate). So at most one closed shadow trade of a side counts per Eastern session: the first one
   ENTERED (a fact known before the trade had a result; choosing by close time or by P&L would favour
   the quick winners). A rule that only forbids two trades open at once is not enough: short trades
   follow each other inside a session and share its move all the same (3.05% called ELIGIBLE at 10
   sessions of 6 fires, 2.60% at 30 sessions of 6). One a session gave 0.00% below 30 sessions and
   0.30% to 0.40% at 30. The cost is time: a side's shadow trades alone need 30 sessions. While an
   earlier trade of a session is still open, a later one that has already closed stands in for it, and
   the table changes when the earlier one closes.

The backtest's own recorded-book samples are used as the file gives them. The file does not date them,
so the same rule cannot be applied to them here; the writer's ``n_non_overlapping`` is not used by the
gate (it is reported, not pre-registered).

**Declared refinements of section 5** (the gate's behaviour where the text of section 5 is silent or
reads differently; each is conservative, stated in the verdict's note and pinned by a test):

* Every sample identical (``sd == 0``) is INSUFFICIENT, whatever their sign. The written bound would be
  the mean, so a positive constant would be ELIGIBLE; a constant is not a P&L distribution, and the gate
  refuses until the spread can be measured.
* A failed fold check is NEGATIVE although the bound may be above 0. ``Status`` has no value of its own
  for it, so the note says "fold check failed" and the page must show the note beside the status. Both
  statuses refuse the side.
* Fold counts absent from the file: every listed fold is taken to hold 5 or more fires (the optimistic
  reading, kept because the backtest writer always gives the counts and a file that does not is not
  its output). The verdict says it was assumed.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from tbot.compute.timeto import market_date
from tbot.shadow_learning.strategy_space.types import (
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
    """Fires per fold, when the file says. ``None``: the file does not say, every listed fold is taken
    to qualify, and the verdict's note says that this was assumed (the optimistic reading, stated)."""
    underlying_first: dt.date | None = None
    underlying_last: dt.date | None = None
    samples_dollars: tuple[float, ...] = ()
    """Per-contract option P&L after fees, from the recorded books."""
    option_first: dt.date | None = None
    option_last: dt.date | None = None
    """The date of this side's last option SAMPLE, not the end of the books that were read."""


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
    option_books_last: dt.date | None = None
    """The last session of the recorded option books the backtest read (``data.option_books.last``), or
    ``None`` when the file does not say. Every fire of a session up to it is in the side samples already,
    so :func:`table` does not pool a live shadow trade entered on or before it."""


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
    # The ``data`` block is optional and never trusted: a block that is not an object, a books entry
    # that is not an object or a date that does not read is "the file does not say" (None), not a guess.
    data = doc.get("data")
    books = data.get("option_books") if isinstance(data, dict) else None
    books_last = _date(books.get("last")) if isinstance(books, dict) else None
    return BacktestEvidence(
        status="ok", sides=sides, generated_at=generated if isinstance(generated, str) else None,
        git_sha=sha if isinstance(sha, str) else None, hurdle_bp=hurdle_bp, note="",
        option_books_last=books_last)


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
    fires when counts are given; with none, every listed fold qualifies, and ``why`` says that was
    assumed (the optimistic reading, so never a silent one). A fold mean that is not a finite number is
    not a fold."""
    if fold_means is None:
        return 0, 0, "no fold data"
    means = list(fold_means)
    assumed = ""
    if fold_counts is not None:
        counts = list(fold_counts)
        if len(counts) != len(means):
            return 0, 0, "the fold counts do not line up with the fold means"
        means = [m for m, c in zip(means, counts, strict=True)
                 if isinstance(c, int) and not isinstance(c, bool) and c >= MIN_FOLD_FIRES]
    elif means:
        assumed = (f"fold counts absent: every listed fold was counted as holding {MIN_FOLD_FIRES} or "
                   "more fires")
    usable = [float(m) for m in means if _finite(m)]
    return len(usable), sum(1 for m in usable if m > 0.0), assumed


def gate(samples: Sequence[float], *, strategy_id: str, side: Side, tier: Tier, units: str,
         z: float, min_trades: int, fold_means: Sequence[float] | None, min_fold_fraction: float,
         fold_counts: Sequence[int] | None = None, window_first: dt.date | None = None,
         window_last: dt.date | None = None) -> SideEvidence:
    """The pre-registered gate (docs/strategy-space.md section 5) for one side in one tier.

    * ``n < min_trades`` (never below 30): INSUFFICIENT, and no statistic is reported.
    * Every sample identical (``sd == 0``): INSUFFICIENT, the spread cannot be measured, whatever the
      sign. Never ELIGIBLE. (A declared refinement: the written bound would be the mean.)
    * ``bound = mean - z * sd / sqrt(n)`` with ``sd`` the sample standard deviation (ddof 1);
      ``bound <= 0``: NEGATIVE.
    * Underlying tier only: fewer than 2 qualifying folds, or a positive-fold fraction under
      ``min_fold_fraction``: NEGATIVE, and the note says "fold check failed". The bound can be above 0
      in that case: ``Status`` has no value for a failed fold check, and both statuses refuse the side.
      ``fold_counts`` (fires per fold) is optional; with it only folds holding ``MIN_FOLD_FIRES`` or
      more count, without it every listed fold counts and the note says that was assumed.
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
    """What one side's closed shadow trades add to the option tier, and what was left out and why.

    Every tally is shown in the verdict's note (:func:`_shadow_note`): a trade that is dropped without a
    word makes a side whose trades were all flagged look like a side that never fired, and hides the
    selection effect (the dropped trades are the ones that met a stale or unreadable quote)."""

    pnls: list[float] = field(default_factory=list)
    first: dt.date | None = None
    last: dt.date | None = None
    flagged: int = 0          # closed, but flagged as not evidence (stale quote, restart, gap, a night)
    unreadable: int = 0       # closed, but with no readable result or a time without a zone
    covered: int = 0          # entered inside the sessions the backtest's recorded books already hold
    repeated: int = 0         # a later trade of a session whose first trade already counts
    cutoff: dt.date | None = None


def _shadow_pool(trades: Sequence[ShadowTrade], cutoff_for: Callable[[SideKey], dt.date | None]
                 ) -> dict[SideKey, _Shadow]:
    """The closed shadow trades of each side that count as option-tier evidence, and the tallies of
    those that do not.

    A trade counts when it is closed, was not flagged (docs/strategy-space.md section 6), has a readable
    result and time, was entered AFTER the side's cutoff (``cutoff_for``: the backtest's recorded books
    already hold the fires of the sessions up to it) and is the first trade of its side entered in its
    Eastern session. An open trade is not evidence yet and is not tallied.

    One trade a side a session: fires of one session ride the same underlying move, so ten of them are
    not ten observations, and the gate's sqrt(n) takes n at face value. "First" means first ENTERED
    (``entry_at``, then ``bar_end`` and contract for a tie), a fact known before the trade had a result;
    choosing by when a trade closed, or by its P&L, would favour the quick winners. While an earlier trade
    of the session is still open, a later one that has already closed stands in for it, and the table is
    rebuilt when the earlier one closes.
    """
    pool: dict[SideKey, _Shadow] = {}
    rows: dict[SideKey, list[tuple]] = {}
    for t in trades:
        if not t.closed:
            continue
        key = (t.strategy_id, t.side)
        slot = pool.setdefault(key, _Shadow())
        if t.stale_quotes:
            slot.flagged += 1
            continue
        if not _finite(t.pnl_dollars):
            slot.unreadable += 1
            continue
        try:
            opened, closed = market_date(t.entry_at), market_date(t.exit_at)  # type: ignore[arg-type]
        except ValueError:
            # A naive timestamp is an error, not a default-to-UTC: the trade has no date, so it is
            # not evidence. Skipped (never guessed at), and the rest of the table is still built.
            log.error("shadow trade %s %s %s has a naive timestamp; left out of the evidence",
                      t.strategy_id, t.side, t.bar_end)
            slot.unreadable += 1
            continue
        # The tie-breakers are TEXT: two datetimes of mixed awareness cannot be compared, and a table
        # built every cycle for whatever the book holds must not raise on a trade it can still order.
        rows.setdefault(key, []).append((t.entry_at, str(t.bar_end), str(t.contract), opened, closed,
                                         float(t.pnl_dollars)))      # type: ignore[arg-type]
    for key, entered in rows.items():
        slot, cutoff = pool[key], cutoff_for(key)
        slot.cutoff = cutoff
        counted: set[dt.date] = set()
        for _entry_at, _bar_end, _contract, opened, closed, pnl in sorted(entered):
            if cutoff is not None and opened <= cutoff:
                slot.covered += 1
            elif opened in counted:
                slot.repeated += 1
            else:
                counted.add(opened)
                slot.pnls.append(pnl)
                slot.first = opened if slot.first is None else min(slot.first, opened)
                slot.last = closed if slot.last is None else max(slot.last, closed)
    return pool


def _shadow_note(slot: _Shadow) -> str:
    """The sentence that says how many closed shadow trades of a side were not counted, and why. Empty
    when every closed trade counted."""
    parts: list[str] = []
    if slot.flagged:
        parts.append(f"{slot.flagged} flagged as not evidence (a stale quote, a restart, a gap in the "
                     "readings or a night held)")
    if slot.unreadable:
        parts.append(f"{slot.unreadable} with no readable result or time")
    if slot.covered:
        if slot.cutoff == dt.date.max:
            parts.append(f"{slot.covered} left out because the backtest file does not say which "
                         "sessions its recorded books cover")
        else:
            parts.append(f"{slot.covered} entered on or before {slot.cutoff}, a session the "
                         "backtest's recorded books already hold")
    if slot.repeated:
        parts.append(f"{slot.repeated} more than one in a session (trades of one session share its "
                     "move, so one a session counts)")
    return "closed shadow trades not counted: " + "; ".join(parts) if parts else ""


def _span(*pairs: tuple[dt.date | None, dt.date | None]) -> tuple[dt.date | None, dt.date | None]:
    firsts = [a for a, _ in pairs if a is not None]
    lasts = [b for _, b in pairs if b is not None]
    return (min(firsts) if firsts else None), (max(lasts) if lasts else None)


def table(backtest: BacktestEvidence, shadow_closed: Sequence[ShadowTrade], *, z: float,
          min_trades: int, min_fold_fraction: float, strategy_ids: Sequence[str] | None = None,
          exclude_shadow_through: dt.date | None = None) -> dict[SideKey, SideEvidence]:
    """The verdict for every known side (docs/strategy-space.md sections 4, 5 and 6).

    The option-tier pool of a side is the backtest's ``samples_dollars`` plus the ``pnl_dollars`` of the
    closed, non-stale shadow trades that count (:func:`_shadow_pool`: not already in the backtest's
    recorded books, and one a session). With ``min_trades`` or more in the pool the option tier
    decides; otherwise the underlying tier does. A side with no data in either tier is
    ``NO_EVIDENCE``. If the backtest is not ``ok`` every side present in the shadow book is judged on
    its shadow trades alone (option tier), with a note that the backtest file is not usable, and no
    sample from the unusable file is read. Each side's note says how many closed shadow trades did not
    count and why.

    ``strategy_ids`` (optional) names the strategies the caller wants a row for; every side of each
    that is not otherwise known comes back ``NO_EVIDENCE`` with the reason.

    ``exclude_shadow_through`` (optional) is a market date; a shadow trade entered on or before it is
    not pooled. By default it is worked out from the file: for a side the backtest holds option samples
    for, the later of ``BacktestEvidence.option_books_last`` (where the recorded books end) and the
    side's own last sample date; a side with samples and no date for either has none of its shadow
    trades pooled, because nothing says which of them the samples already hold. A side the backtest
    holds no option samples for has nothing to double-count and pools all of them. Pass a date to
    override it for every side, or ``datetime.date.min`` to pool every closed shadow trade as section 6
    first wrote it (with the one-a-session rule still applied).
    """
    floor, _ = _floor(min_trades)
    ok = backtest.status == "ok"
    sides = dict(backtest.sides) if ok else {}

    def cutoff_for(key: SideKey) -> dt.date | None:
        if exclude_shadow_through is not None:
            return exclude_shadow_through
        held = sides.get(key)
        if held is None or not any(_finite(x) for x in held.samples_dollars):
            return None
        known = [d for d in (backtest.option_books_last, held.option_last) if d is not None]
        return max(known) if known else dt.date.max

    pool = _shadow_pool(shadow_closed, cutoff_for)
    keys: set[SideKey] = set(sides) | set(pool)
    for sid in strategy_ids or ():
        keys.update((sid, s) for s in SIDES)
    absent = ("" if ok else f"backtest {backtest.status} ({backtest.note or 'no reason given'}); "
                            "judged on the live shadow book alone; ")
    out: dict[SideKey, SideEvidence] = {}
    for key in sorted(keys):
        strategy_id, side = key
        bt, live = sides.get(key), pool.get(key, _Shadow())
        left_out = _shadow_note(live)
        option = [*(bt.samples_dollars if bt else ()), *live.pnls]
        under = bt.samples_bp if bt else ()
        n_option = sum(1 for x in option if _finite(x))
        n_under = sum(1 for x in under if _finite(x))
        if n_option == 0 and n_under == 0:
            why = absent + "no backtest samples and no closed shadow trade that counts for this side"
            out[key] = no_evidence(strategy_id, side, "; ".join(x for x in (why, left_out) if x))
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
        extra = "; ".join(x for x in (absent.rstrip("; "), left_out) if x)
        out[key] = _with_note(result, extra) if extra else result
    return out


def _with_note(result: SideEvidence, extra: str) -> SideEvidence:
    from dataclasses import replace

    return replace(result, note="; ".join(x for x in (extra, result.note) if x))
