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
            # `iv_known` for the same reason the line above reads
            # `vega_known`: a refused solve writes iv=0.0, and a 0.0 in this
            # column is indistinguishable from a market that priced no
            # volatility. NULL is the only thing it can say "nobody solved
            # this" with.
            iv=q.iv if q.iv_known else None,
            spot=spot, spot_source=spot_source,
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


def stats_for(rows) -> ShadowStats:
    """Summarise a list of :class:`tbot.storage.shadow.PredictionRow`.

    Only resolved rows with a known outcome (WIN/LOSS) count toward the win
    rate and P&L figures -- ``UNKNOWN`` rows are counted and reported
    separately, never folded into either side, because folding an unresolved
    prediction into "loss" or excluding it silently are the two ways this
    number lies.

    ``independent_n`` is the count of non-overlapping cycles: consecutive
    predictions from the same signal whose holds overlap are correlated
    observations, not independent ones, exactly as
    :func:`tbot.learning.evidence.independent_windows` treats overlapping bars.
    Approximated here by keeping one observation per
    ``resolve_after`` (i.e. one per hold-window that has actually closed)
    rather than one per cycle, since two cycles a minute apart before the same
    hold elapses are reporting the *same* window, not two of them.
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
    independent_n = len({r.resolve_after for r in graded})
    return ShadowStats(n=n, independent_n=independent_n, wins=wins,
                       losses=losses, unknown=unknown, win_rate=win_rate,
                       mean_pnl_pct=mean_pct, median_pnl_pct=median_pct,
                       ci95=ci95)


def _median(xs: list[float]) -> float:
    s = sorted(xs)
    m = len(s) // 2
    if len(s) % 2:
        return s[m]
    return (s[m - 1] + s[m]) / 2.0
