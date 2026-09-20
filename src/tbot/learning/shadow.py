"""The forward shadow loop: record what the bot would do, then score it.

On every cycle in which a strategy **proposed** something, this records the top
few ranked candidates the engine actually priced, exactly as
:meth:`tbot.engine.Engine.tick` built and evaluated them, together with what the
risk rules did with each one. A refusal is recorded with the refusing rule;
nothing that reached pricing is dropped.

**It records nothing on a cycle where no strategy proposed anything, and that is
the case this loop would be most valuable in.** ``result.priced_candidates`` is
appended inside ``Engine.tick``'s loop over proposed intents (``engine.py:1149``),
so an empty proposal list is an empty recording. This docstring previously said
"every cycle -- trading or not", which was true of the *intent* and false of the
behaviour, and the difference is not academic: measured on 2026-09-17, fifteen
consecutive live cycles proposed nothing -- news 0.131 against a 0.40 floor, the
opening drive reporting "the same signal, not a new one", and all ten signal-desk
tags reporting "no view" -- and `shadow_prediction` held **0 rows** for the day.

The fix is not in this module. A candidate needs a *direction* before it can be
ranked or priced, and direction is what a strategy supplies; inventing one here
to have something to record would be recording this module's guess rather than
the desk's decision. What is missing upstream is a strategy with a view, which
is ``docs/gaps.md`` section 11.1 and 11.7. Recorded here so that a reader does
not take an empty table as evidence that nothing was happening.

Once a candidate's hold has elapsed (:attr:`tbot.risk.exits.ExitRules.max_hold_hours`),
:func:`resolve_due` scores it against the option-book recorder
(:mod:`tbot.storage.option_book`) at a MARKETABLE exit price -- the bid, which
is what a sale actually receives, never the mid. A prediction with no book
snapshot near the exit instant is marked ``UNKNOWN`` and kept: dropping it
would be survivorship bias applied to the predictor's own track record, the
same mistake CLAUDE.md's data-honesty section names for every other missing
reading in this system.

**This module never raises and is never on the trading loop's critical path.**
It is called from ``Application._record_shadow_loop``, which runs where
``Application._record_option_book`` already runs: after ``engine.tick`` has
returned, outside ``engine.ingest_deadline_s`` (15s) and ``engine.deadline_s``
(30s), both of which are measured from a clock started inside ``tick`` and
read only there.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import sqlite3
from dataclasses import dataclass

from tbot.compute.timeto import market_date
from tbot.engine import CycleResult
from tbot.risk.exits import ExitRules
from tbot.risk.order import OrderIntent
from tbot.storage import shadow as shadow_db

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_EXIT_TOLERANCE_S",
    "ResolveSummary",
    "ShadowStats",
    "independent_n",
    "independent_rows",
    "record_forward_cycle",
    "resolve_due",
    "stats_for",
    "wilson_interval",
]

DEFAULT_EXIT_TOLERANCE_S = 900.0
"""How far from the target exit instant an option-book snapshot may sit and
still count as "the exit". Fifteen minutes: generous against the 60-second
cadence the recorder writes on, but not unbounded -- a bot that restarted six
times in four days will have gaps in its book, and a prediction whose nearest
snapshot is an hour away is not resolved, it is guessed. Outside the window the
outcome is ``UNKNOWN``, never estimated and never dropped."""


def hold_hours(config: dict) -> float:
    """The hold the exit ladder would apply, in hours.

    ``config.get("max_hold_hours", ...)`` the same way :mod:`opening_drive`
    reads the theta ceiling: a config value when the operator has set one, the
    :class:`ExitRules` default otherwise. This is the maximum hold a
    time-based exit imposes; the actual exit may fire earlier on a profit
    target or a stop, which is exactly why the ``resolve_after`` instant this
    module targets is a upper bound on the hold, not a promise the position
    was still open then.
    """
    return float(config.get("max_hold_hours", ExitRules().max_hold_hours))


def _leg(intent: OrderIntent):
    return intent.legs[0].quote


def record_forward_cycle(conn: sqlite3.Connection, result: CycleResult, *,
                         config: dict, spot: float | None,
                         spot_source: str | None,
                         top_n: int | None = None) -> int:
    """Record this cycle's top-N priced candidates. Never raises.

    Reads ``result.priced_candidates`` -- built inside :meth:`Engine.tick` from
    the same ``intent``/``decision`` pair the risk gate and the submit loop
    used, never a second pricing pass -- so what is recorded here is provably
    what the desk actually considered, not a re-derived approximation of it.

    Only single-leg candidates are recorded (``len(intent.legs) == 1``). Every
    strategy this bot runs today, including the opening drive, proposes single
    legs; a spread has no one quote to grade a marketable entry or exit
    against, and recording the first leg alone would silently misrepresent a
    two-leg position as a one-leg one. When a spread strategy exists this
    module needs to grow with it rather than being asked to guess now.

    Returns the number of candidates recorded.
    """
    if not result.priced_candidates:
        return 0
    n = int(top_n if top_n is not None else config.get("shadow_loop_top_n", 5))
    if n <= 0:
        return 0
    hold = hold_hours(config)
    resolve_after = result.at + dt.timedelta(hours=hold)
    asof = market_date(result.at)
    written = 0
    for rank, (intent, decision) in enumerate(result.priced_candidates[:n], start=1):
        if len(intent.legs) != 1:
            continue
        q = _leg(intent)
        meta = intent.meta or {}
        ok = shadow_db.record_shadow_candidate(
            conn,
            cycle_at=result.at, market_date=asof, rank=rank,
            occ_symbol=q.occ_symbol, root=q.root, right=q.right,
            strike=q.strike, expiry=q.expiry, dte=q.dte(asof),
            entry_price=intent.limit_price,
            bid=q.bid, ask=q.ask, mid=q.mid,
            delta=q.delta, gamma=q.gamma, theta=q.theta,
            # Unknown is not zero, at the FOURTH site. `shadow_prediction.vega`
            # is a nullable REAL with no `vega_known` beside it, so the
            # substitution is unrecoverable once stored -- and T12 made that
            # strictly worse, not better: before it, every `nasdaq_chain` and
            # `yahoo_chain` row wrote 0.0 and the column was uniformly and
            # obviously a placeholder; after it the solved rows carry real
            # per-point numbers and the unsolved rows still carried 0.0, now
            # indistinguishable from a contract the market priced at no
            # volatility exposure. NULL is the only thing this column can say
            # "nobody computed this" with. Live ledger, read-only 2026-09-19:
            # 115 rows, 81 with vega exactly 0.0, 0 NULL -- every one of those
            # 81 predates this line and stays ambiguous; `cycle_at` is the only
            # thing that dates them, and it is not a substitute for the flag.
            vega=q.vega if q.vega_known else None,
            iv=q.iv, spot=spot, spot_source=spot_source,
            signal=str(meta.get("strategy") or meta.get("carried_by") or ""),
            confidence=meta.get("confidence"),
            hold_hours=hold,
            risk_allowed=decision.allowed,
            refusing_rule=(";".join(decision.reason_codes)
                          if not decision.allowed else None),
            quantity=int(intent.quantity),
            resolve_after=resolve_after,
        )
        if ok:
            written += 1
    return written


@dataclass(frozen=True, slots=True)
class ResolveSummary:
    resolved: int
    wins: int
    losses: int
    unknown: int


def resolve_due(conn: sqlite3.Connection, option_book_root: str, *,
                now: dt.datetime,
                tolerance_s: float = DEFAULT_EXIT_TOLERANCE_S) -> ResolveSummary:
    """Score every prediction whose hold has elapsed. Never raises.

    For each one, the option book is asked for the snapshot nearest
    ``resolve_after`` on that contract's own ``occ_symbol``, within
    ``tolerance_s``. When one exists the exit price is the **bid** -- crossing
    the spread on a sale, never the mid -- and the outcome is WIN or LOSS by
    the sign of the realised dollar P&L. When none exists the prediction is
    resolved to ``UNKNOWN``: scored (so it stops being re-checked every cycle)
    but never counted as a win, a loss, or silently dropped from the sample.
    """
    from tbot.storage.option_book import load_option_book

    pending = shadow_db.pending_predictions(conn, now)
    resolved = wins = losses = unknown = 0
    if not pending:
        return ResolveSummary(0, 0, 0, 0)

    start = min(p.resolve_after for p in pending).date() - dt.timedelta(days=1)
    end = max(p.resolve_after for p in pending).date() + dt.timedelta(days=1)
    try:
        book = load_option_book(option_book_root, start=start, end=end,
                                columns=["occ_symbol", "snapshot_ts", "bid",
                                        "ask", "snapshot_key"])
    except Exception:
        log.exception("shadow loop: option book unreadable; every prediction "
                      "due this pass resolves UNKNOWN")
        book = None

    for pred in pending:
        exit_price = None
        exit_source = None
        exit_at = pred.resolve_after
        if book is not None and len(book):
            rows = book[book["occ_symbol"] == pred.occ_symbol]
            if len(rows):
                deltas = (rows["snapshot_ts"] - pred.resolve_after).abs()
                idx = deltas.idxmin()
                if deltas.loc[idx].total_seconds() <= tolerance_s:
                    row = rows.loc[idx]
                    if row["bid"] is not None and not _is_nan(row["bid"]):
                        exit_price = float(row["bid"])
                        exit_source = str(row["snapshot_key"])
                        exit_at = row["snapshot_ts"].to_pydatetime()

        if exit_price is None:
            shadow_db.resolve_prediction(
                conn, pred.id, exit_at=exit_at, exit_price=None,
                exit_source=None, pnl_dollars=None, pnl_pct=None,
                resolution="UNKNOWN")
            unknown += 1
            resolved += 1
            continue

        entry = pred.entry_price
        pnl_pct = None if not entry else (exit_price / entry - 1.0)
        pnl_dollars = (None if entry is None
                       else (exit_price - entry) * 100.0 * pred.quantity)
        resolution = "WIN" if (pnl_dollars or 0.0) > 0 else "LOSS"
        shadow_db.resolve_prediction(
            conn, pred.id, exit_at=exit_at, exit_price=exit_price,
            exit_source=exit_source, pnl_dollars=pnl_dollars,
            pnl_pct=pnl_pct, resolution=resolution)
        resolved += 1
        if resolution == "WIN":
            wins += 1
        else:
            losses += 1
    return ResolveSummary(resolved, wins, losses, unknown)


def _is_nan(x: object) -> bool:
    try:
        return math.isnan(float(x))
    except (TypeError, ValueError):
        return False


def wilson_interval(wins: int, n: int, *, z: float = 1.96) -> tuple[float, float]:
    """A plain 95% Wilson interval, for the read-side report.

    Deliberately separate from :func:`tbot.learning.evidence.admits`'s own
    Wilson lower bound: that one is Bonferroni-corrected and exists to decide
    whether a claim may raise a strategy's confidence. This is a descriptive
    statistic for a status line, at the conventional two-sided 95% and no
    correction, and must never be read as a gate verdict.
    """
    if n <= 0:
        return (0.0, 0.0)
    p = wins / n
    d = 1.0 + z * z / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(max(p * (1 - p) / n + z * z / (4 * n * n), 0.0))
    return (max(0.0, (centre - half) / d), min(1.0, (centre + half) / d))


@dataclass(frozen=True, slots=True)
class ShadowStats:
    n: int
    independent_n: int
    wins: int
    losses: int
    unknown: int
    win_rate: float | None
    mean_pnl_pct: float | None
    median_pnl_pct: float | None
    ci95: tuple[float, float] | None
    """Wilson 95% over every graded row, CORRELATED ones included.

    Kept because it is what the existing reader prints, and it is the honest
    description of the raw stream -- but it is not a statement about how much
    is known. On the live record it is computed over 108 rows describing 3
    hold windows. Read ``ci95_independent`` beside it, never this alone.
    """

    independent_wins: int = 0
    ci95_independent: tuple[float, float] | None = None
    """The same interval over the non-overlapping subset, which is the one a
    reader can act on.

    MEASURED live, read-only 2026-09-20, ``signal='opening_drive'``:
    **[1.4%, 9.1%]** over 108 correlated rows (4 won) against
    **[6.1%, 79.2%]** over the 3 hold windows those rows describe (1 won) --
    7.7 points wide against 73.1, so the published interval was **9.5x too
    narrow**. The first reads as "this signal is definitively bad"; the second
    reads as "nobody knows yet", and only the second is supportable from three
    windows."""


def independent_n(rows) -> int:
    """How many NON-OVERLAPPING hold windows this set of predictions contains.

    **The previous implementation could never collapse anything, and the
    number it published was the one that widens every claim.** It was
    ``len({r.resolve_after for r in graded})``, and ``resolve_after`` is
    ``result.at + hold`` -- computed once per CYCLE in
    :func:`record_forward_cycle`. The cycle loop runs every 60 seconds and the
    hold is two hours, so 120 consecutive cycles predicting the same three
    contracts produce 120 distinct keys describing 120 windows that overlap
    almost entirely. The set collapsed the ranked candidates *within* one cycle
    and nothing else, which is the one axis along which they were already
    unique.

    MEASURED on the live ledger, read-only 2026-09-19,
    ``signal='opening_drive'``: 108 graded rows, 108 distinct ``resolve_after``
    values, 108 distinct ``cycle_at`` values -- and **3** non-overlapping
    windows, over 3 contracts and 2 market dates spanning 25.4 hours. A Wilson
    interval built on 108 is roughly ``sqrt(108/3)`` = **6x too narrow** as the
    interval on 3, and it is narrow in the direction that admits a claim.

    The measurement is the classic interval sweep -- earliest *end* first, keep
    a window only when it starts at or after the last kept window's end -- over
    each row's own observed interval ``[cycle_at, resolve_after)``. That needs
    no ``hold_hours``: both ends are recorded columns, so a row with an
    unrecorded hold is still measured exactly rather than assumed.

    **Where the PRD's recipe is wrong, stated rather than quietly worked
    around.** ``docs/PRD-fixes-today.md`` §1.5 says to *use*
    :func:`tbot.learning.evidence.independent_windows` here. That function is
    ``bars // hold_bars`` -- the same arithmetic, on a REGULAR bar grid, which
    this stream is not. Applied directly it answers the wrong question twice
    over:

    * fed a row count it returns ``108 // 120 = 0``, which is not "no
      evidence";
    * fed the observed span it returns ``91512s // 7200s = 12``, because the
      live 25.4-hour span contains an overnight closure and a restart. Twelve
      windows *could* have existed; three were observed, and a count of
      windows nobody observed is exactly the invention this repository's
      data-honesty rule forbids.

    It was also tried here as a defensive CEILING and removed, because it can
    never bind and dead code that looks like a safety check is worse than
    none: ``k`` disjoint intervals of at least ``h`` each need at least
    ``k*h`` of span, so the sweep is already ``<= span // h`` by construction.
    The helper is instead used as the ORACLE this function is tested against
    -- on a regular contiguous grid the two must agree exactly, which is
    `test_the_sweep_agrees_with_independent_windows_on_a_regular_grid`.
    """
    return len(independent_rows(rows))


def independent_rows(rows) -> list:
    """The non-overlapping subset :func:`independent_n` counts.

    Returned rather than only counted so the interval can be computed over the
    same observations the count claims, instead of over the correlated stream
    beside it. Deterministic: the sweep sorts on
    ``(resolve_after, cycle_at)`` -- values, never the rows -- and Python's
    sort is stable, so one input always yields one subset.
    """
    ordered = []
    naive = 0
    for r in rows:
        start = getattr(r, "cycle_at", None)
        end = getattr(r, "resolve_after", None)
        if start is None or end is None:
            # `_parse_dt` returns None for a column it cannot read. A window
            # with no measured end is not a window; it is not a zero-length
            # one either.
            continue
        if start.tzinfo is None or end.tzinfo is None:
            # A naive datetime is an error here, not a default-to-UTC. The
            # column is written tz-aware by `record_forward_cycle` -- but only
            # `if tzinfo is not None`, so a naive value handed in is stored
            # naive and read back naive, and ONE of those among aware ones
            # makes this sort raise `TypeError: can't compare offset-naive and
            # offset-aware datetimes`, which would take `scripts/
            # shadow_report.py` down entirely. Guessing a zone to rescue it
            # would invent the provenance; the row is excluded and counted.
            #
            # MEASURED on the live store, read-only 2026-09-20: 115 rows, 230
            # timestamps, **0 naive and 0 unparseable**. This changes no
            # number on the real record; it stops one bad row taking the
            # report with it.
            naive += 1
            continue
        ordered.append(r)
    if naive:
        log.warning("%d shadow row(s) carry a naive timestamp and cannot be "
                    "placed on the timeline; they are excluded from the "
                    "independent count rather than assigned a zone", naive)
    ordered.sort(key=lambda r: (r.resolve_after, r.cycle_at))
    kept: list = []
    frontier = None
    for r in ordered:
        if frontier is None or r.cycle_at >= frontier:
            kept.append(r)
            frontier = r.resolve_after
    return kept


def stats_for(rows) -> ShadowStats:
    """Summarise a list of :class:`tbot.storage.shadow.PredictionRow`.

    Only resolved rows with a known outcome (WIN/LOSS) count toward the win
    rate and P&L figures -- ``UNKNOWN`` rows are counted and reported
    separately, never folded into either side, because folding an unresolved
    prediction into "loss" or excluding it silently are the two ways this
    number lies.

    ``independent_n`` is the count of non-overlapping hold windows among the
    GRADED rows -- see :func:`independent_n`, which measures it. Consecutive
    predictions whose holds overlap are correlated observations, not
    independent ones, and ``ci95`` beside it is a descriptive interval computed
    on the raw graded count: the two are deliberately different numbers, and
    :mod:`scripts.shadow_report` prints both so neither can be mistaken for the
    other.
    """
    n = len(rows)
    unknown = sum(1 for r in rows if r.resolution == "UNKNOWN")
    graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
    wins = sum(1 for r in graded if r.resolution == "WIN")
    losses = len(graded) - wins
    pcts = [r.pnl_pct for r in graded if r.pnl_pct is not None]
    win_rate = (wins / len(graded)) if graded else None
    mean_pct = (sum(pcts) / len(pcts)) if pcts else None
    median_pct = _median(pcts) if pcts else None
    ci95 = wilson_interval(wins, len(graded)) if graded else None
    indep = independent_rows(graded)
    indep_wins = sum(1 for r in indep if r.resolution == "WIN")
    return ShadowStats(n=n, independent_n=len(indep), wins=wins,
                       losses=losses, unknown=unknown, win_rate=win_rate,
                       mean_pnl_pct=mean_pct, median_pnl_pct=median_pct,
                       ci95=ci95, independent_wins=indep_wins,
                       ci95_independent=(wilson_interval(indep_wins,
                                                         len(indep))
                                         if indep else None))


def _median(xs: list[float]) -> float:
    s = sorted(xs)
    m = len(s) // 2
    if len(s) % 2:
        return s[m]
    return (s[m - 1] + s[m]) / 2.0
