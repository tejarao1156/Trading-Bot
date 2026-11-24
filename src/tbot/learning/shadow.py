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

**One narrow exception, added 14 Oct 2026 (LEARN-RICH-SHADOW):** when the opening
drive FIRED -- so a direction exists, the drive's own -- and its rich-expiry skip
removed every contract, the drive's funnel already holds the contracts that
passed every other stage. :func:`record_rich_lifted` writes the top few of those
as rows of their own signal, so the loop is no longer silent on exactly the days
the bot refuses most. It is a counterfactual and says so in its signal name and
its refusing rule; see ``docs/learn-rich-shadow.md``.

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

import contextlib
import datetime as dt
import logging
import math
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field

from tbot.compute.timeto import market_date
from tbot.data.chain import OptionQuote
from tbot.engine import CycleResult
from tbot.market_calendar import ET, session_for
from tbot.risk.exits import ExitRules
from tbot.risk.order import OrderIntent
from tbot.storage import shadow as shadow_db
from tbot.storage import signal_silence

log = logging.getLogger(__name__)

__all__ = [
    "ARMS_DAILY_CEILING_KEY",
    "ARMS_ENABLED_KEY",
    "ARM_KEY_OFFSET_US",
    "CONFIDENCE_REFUSAL_DAILY_CEILING_KEY",
    "CONFIDENCE_REFUSAL_ENABLED_KEY",
    "DEFAULT_EXIT_TOLERANCE_S",
    "DESK_SHADOW_BAR_KEY",
    "DESK_SHADOW_DAILY_CEILING_KEY",
    "DESK_SHADOW_ENABLED_KEY",
    "EXIT_EARLY_GRACE_S",
    "LATE_BOOK_GRACE_S",
    "LIFTED_DAILY_CEILING_KEY",
    "LIFTED_ENABLED_KEY",
    "WHATIF_CEILING_ZERO",
    "WHATIF_COLLIDED",
    "WHATIF_NOT_PRICED",
    "WHATIF_NO_CONTRACT",
    "WHATIF_OVER_CEILING",
    "WHATIF_RECORDER_DID_NOT_RUN",
    "WHATIF_RECORDER_FAILED",
    "WHATIF_STAGE_ERROR",
    "WHATIF_SWITCH_OFF",
    "ArmBatch",
    "ArmRow",
    "ArmStats",
    "ConfidenceRefusalBatch",
    "ConfidenceRefusalStats",
    "DeskShadowBatch",
    "DeskShadowRow",
    "DeskShadowStats",
    "NoRowLine",
    "ResolveSummary",
    "RichLiftedBatch",
    "RichLiftedRow",
    "RichLiftedStats",
    "ShadowStats",
    "build_arm_batch",
    "decision_features",
    "desk_shadow_bar",
    "exit_instant",
    "format_no_row_line",
    "independent_n",
    "independent_rows",
    "independent_windows",
    "note_confidence_fire",
    "note_confidence_no_row",
    "parse_no_row_line",
    "record_arm_batch",
    "record_confidence_refusal",
    "record_desk_shadow",
    "record_forward_cycle",
    "record_rich_lifted",
    "resolve_due",
    "stage_confidence_refusal",
    "stage_desk_shadow",
    "stage_rich_lifted",
    "stats_for",
    "wilson_interval",
]

LATE_BOOK_GRACE_S = 4 * 3600.0
"""How long a prediction may stay pending while the book catches up.

**The book is written lazily and the resolver read it eagerly.** The option
book recorder compacts every ``option_book_compact_every`` cycles -- 30 by
config, so up to half an hour of snapshots sit in a buffer -- while
`resolve_due` runs on the very next cycle after a hold elapses, finds nothing
in parquet, and writes ``resolution="UNKNOWN", resolved=1``. That row is never
re-checked, and the snapshot it needed lands minutes later.

MEASURED on the live store, read-only 2026-09-20. All **7** resolved-UNKNOWN
rows have a usable bid in the book within tolerance, and every one of them
lives in a parquet part written AFTER the resolution pass could have run:

    id resolution instant   nearest snapshot   part written    lag
     3  11:54:00 ET          20.2s  bid 1.34   11:55:48 ET    +1.8 min
     4  12:12:03 ET          48.8s  bid 0.72   12:28:47 ET   +16.7 min
     5  12:16:04 ET           9.6s  bid 1.56   12:28:47 ET   +12.7 min
     8  12:23:05 ET          21.4s  bid 1.02   12:28:47 ET    +5.7 min
     9  12:24:05 ET          21.3s  bid 0.80   12:28:47 ET    +4.7 min

Seven predictions were scored unknowable against data that existed the whole
time, three of them on the contract the account actually bought that morning.

The wait is not a timer. A prediction is held ONLY while the book has not yet
recorded anything past the window its exit could still arrive in -- a precise,
measurable condition -- and this is the backstop for the case where the book
never advances for that contract at all (it expired, or recording stopped).
Four hours is generous against the 30-cycle compaction and a restart, and
still well inside one session, so nothing waits overnight for a snapshot that
is never coming."""

DEFAULT_EXIT_TOLERANCE_S = 900.0
"""How far AFTER the target exit instant an option-book snapshot may sit and
still count as "the exit". Fifteen minutes: generous against the 60-second
cadence the recorder writes on, but not unbounded -- a bot that restarted six
times in four days will have gaps in its book, and a prediction whose nearest
snapshot is an hour away is not resolved, it is guessed. Before the instant the
window is :data:`EXIT_EARLY_GRACE_S` (two cycles), not this (LEARN-5, 20 Nov
2026: it was symmetric, and a "1-hour hold" was graded up to 15 minutes early).
Outside the window the outcome is ``UNKNOWN``, never estimated and never
dropped."""

EXIT_EARLY_GRACE_S = shadow_db.EXIT_EARLY_GRACE_S
"""How far BEFORE the due time a snapshot may sit and still count as "the exit" (LEARN-5, 20 Nov 2026): two cycles at
the 60 s cadence. The value lives in :mod:`tbot.storage.shadow` beside :attr:`PredictionRow.graded_before_hold_ended`,
which reads the same constant; this is the same object under the grader's name. The tolerance above still holds for a
snapshot AFTER the due time. Without this a "1-hour hold" was graded on a snapshot up to 15 minutes before the hold
ended (``long_term_prediction`` row 1595: due 15:32:02, graded on 15:20:13, +110%, the largest what-if win in the
sample). A snapshot earlier than this is not the exit: the prediction waits for the book to reach the due time, as it
does for a book not yet written, and is scored ``UNKNOWN`` when the book has passed the window with nothing in it."""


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


def exit_instant(at: dt.datetime, config: dict) -> dt.datetime:
    """The instant the exit ladder would have closed a position opened at ``at``.

    The EARLIER of the hold and the session flatten. It used to be
    ``at + hold`` on a wall clock, and the ladder never holds that long late in
    the day: :func:`tbot.risk.exits.should_exit` step 4 flattens every
    position ``close_before_end_min`` before the close and nothing is carried
    overnight. So every candidate recorded after 13:40 ET was graded at an
    instant the desk could not still be holding it, on an after-close bid the
    option-book recorder goes on writing. MEASURED read-only on the live store
    2026-09-23: **33 of 145** rows were due past their session's 15:40 flatten
    (ids 98-115 cycled 14:25-14:47 and were graded 16:25-16:47).

    Inside one session, trading hours and wall-clock hours are the same
    thing, and the flatten means a hold never leaves the session, so the
    ladder's trading-hours clock needs no walk across nights here. The close
    comes from the exchange calendar: the two 13:00 closes of 2026 flatten at
    12:40. A candidate already inside the flatten window is due at ``at``
    itself -- the ladder sells on the next cycle -- never before it.

    Outside any session there is no flatten to cap at, and the engine records
    no such candidate today (0 of 145 live rows); the plain hold stands rather
    than an invented close.
    """
    # `market_date` refuses a naive `at` -- it would otherwise be placed in
    # the host's zone -- and it is the same refusal `record_forward_cycle`
    # already made on the line after this one used to run.
    session = session_for(market_date(at))
    due = at + dt.timedelta(hours=hold_hours(config))
    if session is None or not session.contains(at):
        return due
    flatten_min = float(config.get("close_before_end_min",
                                   ExitRules().close_before_end_min))
    flatten = session.close - dt.timedelta(minutes=flatten_min)
    return max(at, min(due, flatten))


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
    resolve_after = exit_instant(result.at, config)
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
            features=decision_features(meta, q, quote_age_s=intent.quote_age_s,
                                       underlying_age_s=intent.underlying_age_s),
            sizing_overlay=_sizing_overlay(q, int(intent.quantity)),
        )
        if ok:
            written += 1
    return written


_SIZING_REFERENCE_IV = 0.50
"""The implied-volatility level :func:`_sizing_overlay` treats as "ordinary", so the fixed
actual quantity is neither scaled up nor down at exactly this reading.

VOL-SIZING-OVERLAY, 8 Nov 2026. Stated rather than fit: not derived from this strategy's own
contracts' historical IV distribution (that would be tuning the reference to the data the
overlay is meant to grade against), and not the underlying's trailing realised volatility
either -- :class:`tbot.compute.marketview.MarketView`'s own ``realised_vol`` field is computed
upstream of this write site and does not reach it without new plumbing, which this measurement-
only overlay does not add. 0.50 sits inside the broad range TSLA options have actually priced at
on this chain; it is a first, honestly-arbitrary anchor, not a measured one.
"""

_SIZING_MAX_RATIO = 5.0
"""Caps how far :func:`_sizing_overlay` may scale the actual quantity in either direction.

Without a cap, a near-zero IV reading (data noise, not a real quiet market) would imply an
enormous hypothetical size, and the overlay exists to measure a sizing RULE, not to amplify a
single bad reading into a number nobody would actually size a trade at.
"""


def _sizing_overlay(q: OptionQuote, actual_quantity: int) -> dict[str, object]:
    """What a simple IV-inverse sizing rule would have sized this candidate at.

    VOL-SIZING-OVERLAY, 8 Nov 2026 (docs/AUDIT-2026-11-07-full-system-review.md,
    professional-practice comparison: "every live strategy sizes with a fixed integer... never
    by volatility"). This changes no live or paper quantity anywhere -- it is a measurement
    recorded beside the real decision, logged for every candidate regardless of which proposer
    fired, the same way ``volume``/``open_interest`` already are in :func:`decision_features`.

    Uses the candidate's own contract-level implied volatility (``q.iv``, already fetched for
    this exact candidate -- the same number ``shadow_prediction.iv`` stores), scaled inversely
    against :data:`_SIZING_REFERENCE_IV`: a richer-than-reference IV implies a smaller
    hypothetical size, a cheaper one a larger one, clamped to
    :data:`_SIZING_MAX_RATIO` either way. ``vol_aware_quantity`` is ``None`` -- never a
    fabricated number -- whenever ``q.iv_known`` is false, exactly as ``shadow_prediction.iv``
    itself stores ``None`` for an unsolved contract.
    """
    if not q.iv_known or q.iv is None or q.iv <= 0.0:
        return {"iv_used": None, "vol_aware_quantity": None, "basis": "iv_inverse_v1"}
    ratio = _SIZING_REFERENCE_IV / q.iv
    ratio = max(1.0 / _SIZING_MAX_RATIO, min(ratio, _SIZING_MAX_RATIO))
    return {
        "iv_used": q.iv,
        "vol_aware_quantity": max(1.0, actual_quantity * ratio),
        "basis": "iv_inverse_v1",
    }


def decision_features(meta: dict, q: OptionQuote, *,
                      quote_age_s: float | None = None,
                      underlying_age_s: float | None = None) -> dict[str, object]:
    """Flatten ``intent.meta``'s ``drive``/``macd_rsi``/``strategy_space`` sub-dicts into
    :mod:`tbot.storage.shadow`'s flat ``shadow_decision_features`` column names
    (RAW-FEATURE-CAPTURE, 7 Nov 2026; ``ss_*`` added RAW-FEATURE-CAPTURE-SS, 8 Nov 2026).

    Always returns a dict, even for a signal that is none of the three -- ``volume``/
    ``open_interest`` are read for every candidate regardless of which proposer fired, and the
    ``od_*``/``mr_*``/``ss_*`` keys are simply absent (``None``) rather than this function being
    skipped, so the one pair every candidate quote carries is never lost to a signal this table
    does not yet describe.

    ``ss_*`` reads ``meta["strategy_space"]`` exactly as ``live._build_intent`` already builds
    it (``strength`` from the firing ``Fire``, ``bound``/``mean``/``sd``/``n``/``score`` from the
    ``SideEvidence`` that earned the pick) -- never re-derived, the same rule ``od_*``/``mr_*``
    already follow.

    ``lt_*`` reads ``meta["long_term"]`` exactly as ``app._long_term_intents`` builds it
    (``docs/audit/research/long-term-decision-features-2026-11-11.md``; SEGREGATION Group E,
    11 Nov 2026). Those keys are written to ``long_term``'s OWN table,
    ``long_term_decision_features``, never to the shared ``shadow_decision_features``
    (:func:`tbot.storage.shadow.record_shadow_candidate` routes by signal).

    ``lt_why`` (STRATEGY-DATA-MAXIMAL-CAPTURE, 13 Nov 2026) is ``LongTermDirection.why`` --
    this strategy's own reasoning sentence, surfaced from ``meta["long_term"]`` exactly as
    ``od_why`` is from ``meta["drive"]``. ``lt_quote_age_s``/``lt_underlying_age_s`` are the
    SAME ``quote_age_s``/``underlying_age_s`` parameters below, reused rather than read a
    second time off ``meta`` -- one real ``OrderIntent`` has exactly one of each, whichever
    strategy it belongs to.

    ``quote_age_s``/``underlying_age_s`` (OD-MAXIMAL-CAPTURE, 13 Nov 2026) are the real
    ``OrderIntent``'s own fields of the same name -- already computed for every strategy's
    order (:mod:`tbot.risk.order`) -- passed in by the caller rather than read off ``meta``,
    because they live on the intent itself, not inside its ``drive`` sub-dict. ``None`` by
    default: the confidence-refusal counterfactual (:func:`record_confidence_refusal`) builds
    no real ``OrderIntent`` and has neither to give, which is the honest reading, not an
    invented zero.

    ``mr_reason``/``mr_bar_ts``/``mr_closes_at``/``mr_age_s``/``mr_holes``/``mr_in_window``/
    ``mr_slot_ts`` (MR-MAXIMAL-CAPTURE, 13 Nov 2026) read ``meta["macd_rsi"]`` exactly as
    ``app._macd_rsi_intents`` already builds it. ``mr_reason`` is ``Decision.reason``, already
    present in that dict under the key ``"reason"`` since RAW-FEATURE-CAPTURE -- the fuller of
    the two text fields `macd_rsi` computes at this write site (``BarReading.why`` is the empty
    string whenever a signal actually fires, since it is populated only on a non-``ok`` chart
    state, so it is not surfaced as its own column). No ``mr_quote_age_s``/
    ``mr_underlying_age_s`` key: ``quote_age_s``/``underlying_age_s`` above already write
    ``od_quote_age_s``/``od_underlying_age_s`` for every signal's row in this table, macd_rsi
    included (those two parameters are not gated by which strategy fired), so a second,
    ``mr_``-prefixed copy of the identical two numbers would be pure duplication.
    """
    drive = meta.get("drive") or {}
    chart = drive.get("chart") or {}
    trend = drive.get("trend") or {}
    mr = meta.get("macd_rsi") or {}
    ss = meta.get("strategy_space") or {}
    lt = meta.get("long_term") or {}
    return {
        "od_move": drive.get("move"),
        "od_session_open": drive.get("session_open"),
        "od_last": drive.get("last"),
        "od_why": drive.get("why"),
        "od_bar_age_s": drive.get("bar_age_s"),
        "od_in_window": drive.get("in_window"),
        "od_quote_age_s": quote_age_s,
        "od_underlying_age_s": underlying_age_s,
        "od_macd_hist": chart.get("macd_hist"),
        "od_ema": chart.get("ema"),
        "od_rsi": chart.get("rsi"),
        "od_close": chart.get("close"),
        "od_bars": chart.get("bars"),
        "od_adx": trend.get("adx"),
        "mr_rsi": mr.get("rsi"),
        "mr_rsi_prev": mr.get("rsi_prev"),
        "mr_macd": mr.get("macd"),
        "mr_signal": mr.get("macd_signal"),
        "mr_hist": mr.get("hist"),
        "mr_hist_prev": mr.get("hist_prev"),
        "mr_hist_prev2": mr.get("hist_prev2"),
        "mr_adx": mr.get("adx"),
        "mr_move_pct": mr.get("move_pct"),
        "mr_move_mult": mr.get("move_mult"),
        "mr_reason": mr.get("reason"),
        "mr_bar_ts": mr.get("bar_ts"),
        "mr_closes_at": mr.get("closes_at"),
        "mr_age_s": mr.get("age_s"),
        "mr_holes": mr.get("holes"),
        "mr_in_window": mr.get("in_window"),
        "mr_slot_ts": mr.get("slot_ts"),
        "ss_strength": ss.get("strength"),
        "ss_bound": ss.get("bound"),
        "ss_mean": ss.get("mean"),
        "ss_sd": ss.get("sd"),
        "ss_n": ss.get("n"),
        "ss_score": ss.get("score"),
        "lt_direction": lt.get("direction"),
        "lt_dte": lt.get("dte"),
        "lt_target_dte": lt.get("target_dte"),
        "lt_delta": lt.get("delta"),
        "lt_cost": lt.get("cost"),
        "lt_spread_fraction": lt.get("spread_fraction"),
        "lt_fires_today": lt.get("fires_today"),
        "lt_fires_cap": lt.get("fires_cap"),
        "lt_why": lt.get("why"),
        "lt_quote_age_s": quote_age_s,
        "lt_underlying_age_s": underlying_age_s,
        "volume": q.volume if q.volume_known else None,
        "open_interest": q.open_interest if q.open_interest_known else None,
    }


# =========================================================================
# The rich-expiry-lifted counterfactual (LEARN-RICH-SHADOW)
# =========================================================================
#
# `record_forward_cycle` records `result.priced_candidates`, which `Engine.tick` appends to inside
# its loop over the intents the proposer PRODUCED. On a day the opening drive fires and the
# rich-expiry skip removes every contract, the proposer returns no intent, so nothing was
# recorded: the learning loop sat downstream of the very filter that refuses, and on the days the
# bot refused most it learned least. 14 Oct 2026: 75+ consecutive firing cycles, about 1,060
# contracts reaching that stage, `shadow_prediction` newest market date 13 Oct.
#
# What follows is RECORD-ONLY. It places no order, builds no intent, imports no broker and moves
# no decision, price, size or refusal: it takes the contracts the drive's own funnel found
# refused by the rich skip ALONE (`DriveFunnel.rich_alone`), ranks them as the drive ranks, prices
# each at the limit the drive would have offered, and writes them as shadow rows of their own
# signal so the existing resolver grades them with no new grading code.

LIFTED_ENABLED_KEY = "shadow_rich_lifted_enabled"
LIFTED_DAILY_CEILING_KEY = "shadow_rich_lifted_max_rows_per_day"
LIFTED_DEFAULT_DAILY_CEILING = 600


@dataclass(frozen=True, slots=True)
class RichLiftedRow:
    """One contract the drive would have proposed with its rich-expiry skip lifted."""

    quote: OptionQuote
    rank: int
    """1-based position among the PRICEABLE lifted contracts, in the drive's own order."""
    limit_price: float
    """The limit the drive would have offered: its own ``entry_limit``, never a second model."""
    limit_basis: str | None
    limit_shift: float | None
    premium: float | None
    """The expiry's premium over the 21-day realised baseline, a fraction of vol. ``None`` when
    the surface gave none -- unknown is not zero."""
    richness: str | None


@dataclass(frozen=True, slots=True)
class RichLiftedBatch:
    """One cycle's counterfactual rows, staged by the drive path and written after the tick."""

    cycle_at: dt.datetime
    rows: tuple[RichLiftedRow, ...]
    quantity: int
    band: float
    """The drive's own rich line at that cycle (``drive_rich_band``), a fraction of vol."""
    confidence: float | None
    spot: float | None
    spot_source: str | None
    candidates: int
    """How many contracts passed every stage but the skip (before top-N and pricing)."""
    unpriced: int
    """Of those examined, how many the drive could not have priced and so would not have bought.
    Skipped, never recorded with an invented price."""


@dataclass(slots=True)
class RichLiftedStats:
    """What the recorder did since this process started: the page's counters.

    In-process and reset by a restart, said so on the page; the durable counts are the rows.
    """

    cycles_staged: int = 0
    cycles_written: int = 0
    rows_written: int = 0
    rows_collided: int = 0
    """Declined because another strategy already holds that ``(cycle_at, occ_symbol)``."""
    rows_over_ceiling: int = 0
    unpriced: int = 0
    failures: int = 0
    last_failure: str | None = None
    last_written_at: dt.datetime | None = None

    def as_dict(self) -> dict:
        return {
            "cycles_staged": self.cycles_staged, "cycles_written": self.cycles_written,
            "rows_written": self.rows_written, "rows_collided": self.rows_collided,
            "rows_over_ceiling": self.rows_over_ceiling, "unpriced": self.unpriced,
            "failures": self.failures, "last_failure": self.last_failure,
            "last_written_at": (self.last_written_at.isoformat()
                                if self.last_written_at is not None else None),
        }


_logged_causes: set[str] = set()
"""Failure causes already logged at WARNING: one line per cause, then DEBUG (a recorder that
fails every 60 seconds must not become the log)."""


def _finite_or_none(x: object) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def stage_rich_lifted(ranked, *, price_of, vols, band: float, quantity: int,
                      cycle_at: dt.datetime, spot: float | None,
                      spot_source: str | None, confidence: float | None,
                      top_n: int) -> RichLiftedBatch:
    """Price the top ``top_n`` of ``ranked`` the way the drive would, and say what was left out.

    ``ranked`` is :func:`tbot.shadow_learning.compute.opening_drive.rank_like_the_drive` over
    ``DriveFunnel.rich_alone``. ``price_of(quote)`` is the drive's own final pricing step
    (``reprice`` then ``entry_limit`` under the drive's budget) and returns its ``EntryLimit``
    or ``None``; a contract it prices ``None`` is one the drive would have refused, so it is
    counted in ``unpriced`` and never written with a number it was not offered at. Pure: no
    I/O, and ``price_of`` is the only thing it calls.
    """
    rows: list[RichLiftedRow] = []
    unpriced = 0
    n = max(0, int(top_n))
    for q in ranked:
        if len(rows) >= n:
            break
        try:
            el = price_of(q)
        except Exception:
            el = None
        price = _finite_or_none(getattr(el, "price", None))
        if el is None or price is None or price <= 0.0:
            unpriced += 1
            continue
        vr = vols.get(q.expiry) if vols else None
        richness = getattr(vr, "richness", None)
        rows.append(RichLiftedRow(
            quote=q, rank=len(rows) + 1, limit_price=price,
            limit_basis=getattr(el, "basis", None),
            limit_shift=_finite_or_none(getattr(el, "shift", None)),
            premium=_finite_or_none(getattr(vr, "premium", None)) if vr is not None else None,
            richness=(None if richness is None
                      else str(getattr(richness, "name", richness)))))
    return RichLiftedBatch(
        cycle_at=cycle_at, rows=tuple(rows), quantity=int(quantity), band=float(band),
        confidence=_finite_or_none(confidence), spot=spot, spot_source=spot_source,
        candidates=len(ranked), unpriced=unpriced)


def record_rich_lifted(conn: sqlite3.Connection, batch: RichLiftedBatch, *,
                       config: dict, stats: RichLiftedStats | None = None) -> int:
    """Write one cycle's counterfactual rows. Never raises. Returns rows written.

    Bounded two ways, both durable across a restart because both are read from the table: at
    most ``shadow_loop_top_n`` rows a cycle, and at most
    ``shadow_rich_lifted_max_rows_per_day`` NEW rows per Eastern market date (a replay of a row
    already on disk is an update of it and is not counted). Idempotent on ``(cycle_at,
    occ_symbol)`` under the one signal, by the writer's own upsert. A row whose key another
    strategy already holds is declined by the writer and counted as ``rows_collided``: the real
    candidate keeps its attribution. Written through
    :func:`tbot.storage.shadow.record_shadow_candidate`, the same writer
    :func:`record_forward_cycle` uses, so :func:`resolve_due` grades them unchanged.
    """
    stats = stats if stats is not None else RichLiftedStats()
    try:
        if not bool(config.get(LIFTED_ENABLED_KEY, True)):
            return 0
        stats.cycles_staged += 1
        stats.unpriced += batch.unpriced
        top_n = int(config.get("shadow_loop_top_n", 5))
        ceiling = int(config.get(LIFTED_DAILY_CEILING_KEY, LIFTED_DEFAULT_DAILY_CEILING))
        if top_n <= 0 or ceiling <= 0 or not batch.rows:
            return 0
        asof = market_date(batch.cycle_at)
        used = shadow_db.count_signal_rows(conn, shadow_db.RICH_LIFTED_SIGNAL, asof)
        if used is None:
            # A ceiling that read an unreadable day as empty would be no ceiling. Nothing is
            # recorded this cycle, and it is said.
            raise RuntimeError("the day's lifted-row count could not be read")
        hold = hold_hours(config)
        resolve_after = exit_instant(batch.cycle_at, config)
        written = 0
        for row in batch.rows[:top_n]:
            q = row.quote
            is_update = shadow_db.has_prediction(
                conn, cycle_at=batch.cycle_at, occ_symbol=q.occ_symbol,
                signal=shadow_db.RICH_LIFTED_SIGNAL)
            if not is_update and used >= ceiling:
                stats.rows_over_ceiling += 1
                continue
            ok = shadow_db.record_shadow_candidate(
                conn,
                cycle_at=batch.cycle_at, market_date=asof, rank=row.rank,
                occ_symbol=q.occ_symbol,
                # the contract's columns, with `vega_known` / `iv_known` applied exactly as
                # `record_forward_cycle` applies them (a placeholder zero is not a measurement)
                **shadow_db.candidate_columns(q, asof),
                entry_price=row.limit_price,
                spot=batch.spot, spot_source=batch.spot_source,
                signal=shadow_db.RICH_LIFTED_SIGNAL,
                confidence=batch.confidence, hold_hours=hold,
                # Never confusable with a candidate a risk rule refused: `risk_allowed` is
                # false and the rule is a name nothing in tbot.risk can emit.
                risk_allowed=False, refusing_rule=shadow_db.RICH_SKIP_RULE,
                quantity=batch.quantity, resolve_after=resolve_after,
                context={"rich_premium": row.premium, "rich_band": batch.band,
                         "richness": row.richness, "limit_basis": row.limit_basis,
                         "limit_shift": row.limit_shift})
            if ok:
                written += 1
                if not is_update:
                    used += 1
            else:
                stats.rows_collided += 1
        if written:
            stats.cycles_written += 1
            stats.rows_written += written
            stats.last_written_at = batch.cycle_at
        return written
    except Exception as exc:
        cause = f"{type(exc).__name__}: {exc}"
        stats.failures += 1
        stats.last_failure = cause[:200]
        key = type(exc).__name__
        if key not in _logged_causes:
            _logged_causes.add(key)
            log.warning("shadow loop: the rich-lifted recorder failed (%s); the cycle is "
                        "unaffected and this cause is not logged again at this level", cause,
                        exc_info=True)
        else:
            log.debug("shadow loop: the rich-lifted recorder failed again: %s", cause)
        return 0


# =========================================================================
# The confidence-refusal counterfactual (OPENING-DRIVE-SHADOW-GAP, 9 Nov 2026)
# =========================================================================
#
# `_opening_drive_intents` returns `[]` the instant `earned_confidence` falls below the acting
# threshold -- before `select_contract` runs, so no `OrderIntent` ever exists for
# `Engine.tick`'s `result.priced_candidates` to hold. `record_forward_cycle` only ever sees
# what reached that list, so this refusal reached neither `shadow_prediction` nor
# `shadow_decision_features`. Measured live, 9 Nov 2026: the opening drive's last
# `shadow_prediction` row is dated 29 Oct -- 11 days of silence -- while the chart-gate log
# line it writes every cycle in between ("the drive goes ahead") proves it was still being
# evaluated the whole time. The confidence gate itself is correct and untouched by this fix
# (CLAUDE.md section 5: nothing here loosens a learned threshold); only its refusal's own
# visibility was missing, the exact gap LEARN-RICH-SHADOW already fixed once for a different
# gate (the rich-expiry skip). This follows that same stage-now/write-after-the-tick shape,
# simplified to one candidate: there is no ranked list to cut down, only the one contract the
# drive would have picked had confidence cleared.

CONFIDENCE_REFUSAL_ENABLED_KEY = "shadow_confidence_refusal_enabled"
CONFIDENCE_REFUSAL_DAILY_CEILING_KEY = "shadow_confidence_refusal_max_rows_per_day"
CONFIDENCE_REFUSAL_DEFAULT_DAILY_CEILING = 100
"""Confidence refuses on a clock, not an event -- unlike the rich-expiry skip, it can fire
every single cycle all day. Capped well under one row a minute (390 cycles/session) so the
table still gets a representative sample of the day without the noise of near-duplicate rows
that all say the same thing. A separate key from `LIFTED_DAILY_CEILING_KEY`: these are a
different signal, counted on their own, never sharing the rich-lifted ceiling's budget."""


@dataclass(frozen=True, slots=True)
class ConfidenceRefusalBatch:
    """One cycle's confidence-refusal counterfactual: the single contract the opening drive
    would have proposed, staged by the drive path and written after the tick."""

    cycle_at: dt.datetime
    quote: OptionQuote
    limit_price: float
    """The limit the drive would have offered: its own `entry_limit`, never a second model."""
    confidence: float
    act_threshold: float
    earned_reason: str | None
    """`EarnedConfidence.reason` -- unproven, measurably losing, or never graded."""
    drive_meta: Mapping[str, object]
    """Exactly the `drive` sub-dict the real intent's own `meta["drive"]` would carry, built the
    same way, so `decision_features` flattens it identically whether the drive bought or was
    refused here."""
    spot: float | None
    spot_source: str | None


@dataclass(slots=True)
class ConfidenceRefusalStats:
    """What the recorder did since this process started: the page's counters.

    In-process and reset by a restart, said so on the page; the durable counts are the rows.
    """

    cycles_staged: int = 0
    cycles_written: int = 0
    rows_written: int = 0
    rows_collided: int = 0
    """Declined because another strategy already holds that `(cycle_at, occ_symbol)`."""
    rows_over_ceiling: int = 0
    failures: int = 0
    last_failure: str | None = None
    last_written_at: dt.datetime | None = None
    fires_seen: int = 0
    """Cycles where the drive fired and the confidence gate refused it (S-C2, 20 Nov 2026): each is one FIRE, and
    each ends in exactly one outcome, a row written or a reason in :attr:`no_row`."""
    no_row: dict[str, int] = field(default_factory=dict)
    """Why a fire left no row: reason (the ``WHATIF_*`` names) to cycles."""
    naive_clock: int = 0
    """Fires refused because the clock they came with had no time zone (never guessed into a day)."""
    _open: dt.datetime | None = field(default=None, repr=False)
    _by_day: dict[dt.date, list[int]] = field(default_factory=dict, repr=False)
    """Eastern date to ``[fires, rows, no_row]``."""

    def _day(self, at: dt.datetime) -> list[int]:
        return self._by_day.setdefault(market_date(at), [0, 0, 0])

    def note_fire(self, at: dt.datetime) -> None:
        """A cycle where the drive fired and was refused at the confidence gate. A fire still open from an
        earlier cycle is settled first, as "the recorder did not run" (nothing ever said what became of it)."""
        if at.tzinfo is None:
            self.naive_clock += 1
            return
        if self._open == at:
            return
        if self._open is not None:
            self._settle(self._open, WHATIF_RECORDER_DID_NOT_RUN)
        self._open = at
        self.fires_seen += 1
        self._day(at)[0] += 1

    def note_no_row(self, at: dt.datetime, reason: str) -> None:
        """The fire of cycle ``at`` leaves no row, and ``reason`` is why. One INFO line says so."""
        self._settle(at, reason)

    def _settle(self, at: dt.datetime, reason: str | None) -> None:
        """Close the fire of cycle ``at`` with a row (``reason`` None) or with a reason. A cycle that never
        noted its fire (a direct call of the recorder) is opened first, so fires always equal outcomes."""
        if at.tzinfo is None:
            self.naive_clock += 1
            return
        if self._open != at:
            self.note_fire(at)
        self._open = None
        day = self._day(at)
        if reason is None:
            day[1] += 1
            return
        day[2] += 1
        self.no_row[reason] = self.no_row.get(reason, 0) + 1
        log.info("%s", format_no_row_line(at, reason, fires_today=day[0], rows_today=day[1]))

    def fires_today(self, day: dt.date) -> int:
        """Fires counted on the Eastern date ``day`` (the INFO line carries the same figure)."""
        return self._by_day.get(day, [0, 0, 0])[0]

    def as_dict(self) -> dict:
        return {
            "cycles_staged": self.cycles_staged, "cycles_written": self.cycles_written,
            "rows_written": self.rows_written, "rows_collided": self.rows_collided,
            "rows_over_ceiling": self.rows_over_ceiling,
            "failures": self.failures, "last_failure": self.last_failure,
            "last_written_at": (self.last_written_at.isoformat()
                                if self.last_written_at is not None else None),
            "fires_seen": self.fires_seen, "no_row": dict(self.no_row), "naive_clock": self.naive_clock,
        }


WHATIF_NO_CONTRACT = "no contract selected"
WHATIF_NOT_PRICED = "the contract could not be priced"
WHATIF_SWITCH_OFF = "the recorder is switched off (shadow_confidence_refusal_enabled false)"
WHATIF_STAGE_ERROR = "the stage raised"
WHATIF_OVER_CEILING = "the day's row ceiling was reached"
WHATIF_CEILING_ZERO = "the row ceiling is zero"
WHATIF_COLLIDED = "another strategy already holds that contract at that cycle"
WHATIF_RECORDER_FAILED = "the recorder failed"
WHATIF_RECORDER_DID_NOT_RUN = "the recorder did not run for that cycle"
"""Why a fire left no row (S-C2). ``WHATIF_STAGE_ERROR`` and ``WHATIF_RECORDER_FAILED`` are followed by ``: `` and the
exception's class name. Hunk H4 of ``INTEGRATOR-HUNKS.md`` raises the first four in ``app._stage_confidence_refusal``."""

_NO_ROW_TEXT = ("what-if recorder: no row for the opening_drive confidence refusal of {at:%Y-%m-%d %H:%M:%S} ET: "
                "{reason} (fires today {fires}, rows today {rows})")
_NO_ROW_PATTERN = re.compile(
    r"what-if recorder: no row for the opening_drive confidence refusal of "
    r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ET: (.+) \(fires today (\d+), rows today (\d+)\)\s*$")


def format_no_row_line(at: dt.datetime, reason: str, *, fires_today: int, rows_today: int) -> str:
    """The one INFO line a cycle with a fire and no row writes. The review parses it with
    :func:`parse_no_row_line`; both read the same template, so the two cannot drift."""
    return _NO_ROW_TEXT.format(at=at.astimezone(ET), reason=reason, fires=fires_today, rows=rows_today)


@dataclass(frozen=True, slots=True)
class NoRowLine:
    at: dt.datetime
    reason: str
    fires_today: int
    rows_today: int


def parse_no_row_line(line: str) -> NoRowLine | None:
    """The cycle, reason and day's counts of a :func:`format_no_row_line` line, or ``None`` for any other text.
    The bot's own prefix (date, ``ET``, level) before the sentence is ignored."""
    match = _NO_ROW_PATTERN.search(line or "")
    if match is None:
        return None
    try:
        at = dt.datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET)
    except ValueError:
        return None
    return NoRowLine(at, match.group(2), int(match.group(3)), int(match.group(4)))


def _funnel_stats(state) -> ConfidenceRefusalStats | None:
    """The state's recorder counters, made on first use. ``None`` when the state cannot carry them."""
    stats = getattr(state, "confidence_refused_stats", None)
    if stats is None:
        stats = ConfidenceRefusalStats()
        with contextlib.suppress(Exception):
            state.confidence_refused_stats = stats
    return stats if getattr(state, "confidence_refused_stats", None) is stats else None


def note_confidence_fire(state, *, at: dt.datetime) -> None:
    """Called by the proposer when the drive fired and the confidence gate refused it. Never raises."""
    try:
        stats = _funnel_stats(state)
        if stats is not None:
            stats.note_fire(at)
    except Exception:
        log.debug("what-if recorder: a fire could not be counted", exc_info=True)


def note_confidence_no_row(state, *, at: dt.datetime, reason: str) -> None:
    """Called by the proposer when its stage left no candidate for the cycle, with the reason. Never raises."""
    try:
        stats = _funnel_stats(state)
        if stats is not None:
            stats.note_no_row(at, reason)
    except Exception:
        log.debug("what-if recorder: a no-row reason could not be counted", exc_info=True)


def stage_confidence_refusal(quote: OptionQuote, *, price_of, cycle_at: dt.datetime,
                             confidence: float, act_threshold: float,
                             earned_reason: str | None, drive_meta: Mapping[str, object],
                             spot: float | None,
                             spot_source: str | None) -> ConfidenceRefusalBatch | None:
    """Price `quote` the way the drive would, or return `None` -- never a row with an invented
    price. `price_of(quote)` is the drive's own final pricing step (`reprice` then
    `entry_limit` under the drive's budget) and returns its `EntryLimit` or `None`; a contract
    it prices `None` is one the drive would have refused on its own terms regardless of
    confidence, so there is no counterfactual to stage. Pure: no I/O, and `price_of` is the
    only thing it calls.
    """
    try:
        el = price_of(quote)
    except Exception:
        el = None
    price = _finite_or_none(getattr(el, "price", None))
    if el is None or price is None or price <= 0.0:
        return None
    return ConfidenceRefusalBatch(
        cycle_at=cycle_at, quote=quote, limit_price=price,
        confidence=_finite_or_none(confidence) or 0.0,
        act_threshold=_finite_or_none(act_threshold) or 0.0,
        earned_reason=earned_reason, drive_meta=drive_meta, spot=spot,
        spot_source=spot_source)


def record_confidence_refusal(conn: sqlite3.Connection, batch: ConfidenceRefusalBatch, *,
                              config: dict,
                              stats: ConfidenceRefusalStats | None = None) -> int:
    """Write one cycle's confidence-refusal counterfactual row. Never raises. Returns 1 if
    written, 0 otherwise.

    Bounded the same two ways `record_rich_lifted` is, on its own separate keys and its own
    separate daily count: `shadow_confidence_refusal_enabled` and
    `shadow_confidence_refusal_max_rows_per_day`, read from `shadow_prediction` itself so the
    ceiling survives a restart. Idempotent on `(cycle_at, occ_symbol)` under
    `CONFIDENCE_REFUSAL_SIGNAL`, by the writer's own upsert. Written through
    :func:`tbot.storage.shadow.record_shadow_candidate`, the same writer every other signal in
    this module uses, so `resolve_due` grades it unchanged and `decision_features` flattens its
    `drive_meta` into the real `shadow_decision_features` columns -- this row is not a second,
    lesser record, it is the same shape every real candidate gets.
    """
    stats = stats if stats is not None else ConfidenceRefusalStats()
    try:
        if not bool(config.get(CONFIDENCE_REFUSAL_ENABLED_KEY, True)):
            stats.note_no_row(batch.cycle_at, WHATIF_SWITCH_OFF)
            return 0
        stats.cycles_staged += 1
        ceiling = int(config.get(CONFIDENCE_REFUSAL_DAILY_CEILING_KEY,
                                 CONFIDENCE_REFUSAL_DEFAULT_DAILY_CEILING))
        if ceiling <= 0:
            stats.note_no_row(batch.cycle_at, WHATIF_CEILING_ZERO)
            return 0
        asof = market_date(batch.cycle_at)
        is_update = shadow_db.has_prediction(
            conn, cycle_at=batch.cycle_at, occ_symbol=batch.quote.occ_symbol,
            signal=shadow_db.CONFIDENCE_REFUSAL_SIGNAL)
        if not is_update:
            used = shadow_db.count_signal_rows(conn, shadow_db.CONFIDENCE_REFUSAL_SIGNAL, asof)
            if used is None:
                raise RuntimeError("the day's confidence-refusal row count could not be read")
            if used >= ceiling:
                stats.rows_over_ceiling += 1
                stats.note_no_row(batch.cycle_at, WHATIF_OVER_CEILING)
                return 0
        ok = shadow_db.record_shadow_candidate(
            conn,
            cycle_at=batch.cycle_at, market_date=asof, rank=1,
            occ_symbol=batch.quote.occ_symbol,
            **shadow_db.candidate_columns(batch.quote, asof),
            entry_price=batch.limit_price,
            spot=batch.spot, spot_source=batch.spot_source,
            signal=shadow_db.CONFIDENCE_REFUSAL_SIGNAL,
            confidence=batch.confidence, hold_hours=hold_hours(config),
            # Never confusable with a candidate a risk rule refused: it was refused one stage
            # earlier, by the proposer's own calibrated confidence.
            risk_allowed=False, refusing_rule=shadow_db.CONFIDENCE_REFUSAL_RULE,
            quantity=1, resolve_after=exit_instant(batch.cycle_at, config),
            context={"act_threshold": batch.act_threshold, "earned_reason": batch.earned_reason},
            features=decision_features({"drive": batch.drive_meta}, batch.quote))
        if ok:
            stats.cycles_written += 1
            stats.rows_written += 1
            stats.last_written_at = batch.cycle_at
            stats._settle(batch.cycle_at, None)
            return 1
        stats.rows_collided += 1
        stats.note_no_row(batch.cycle_at, WHATIF_COLLIDED)
        return 0
    except Exception as exc:
        cause = f"{type(exc).__name__}: {exc}"
        stats.failures += 1
        stats.last_failure = cause[:200]
        with contextlib.suppress(Exception):
            stats.note_no_row(batch.cycle_at, f"{WHATIF_RECORDER_FAILED}: {type(exc).__name__}")
        key = "confidence_refusal:" + type(exc).__name__
        if key not in _logged_causes:
            _logged_causes.add(key)
            log.warning("shadow loop: the confidence-refusal recorder failed (%s); the cycle "
                        "is unaffected and this cause is not logged again at this level", cause,
                        exc_info=True)
        else:
            log.debug("shadow loop: the confidence-refusal recorder failed again: %s", cause)
        return 0


# =========================================================================
# The signal desk's what-if rows (DESK-SHADOW-BAR, 18 Nov 2026)
# =========================================================================
#
# The desk is a SHADOW strategy and, at the shared acting bar (0.33), it can never act: on 18 Nov
# 0 of 164 desk rows reached a contract (the reading is cut by the chart cap, then the contract
# score is about half of the reading). So it produced no shadow trades and nobody could see which of
# its views would have won. The desk now stages, for each view whose actable reading is at or over a
# lower SHADOW bar and under the shared bar, a plain record of the contract it would pick at that
# lower bar (`tbot.shadow_learning.compute.signal_desk.DeskShadowView`); the recorder below writes
# it as a `shadow_prediction` row of the counterfactual signal `<tag>_below_bar`, graded by
# `resolve_due` unchanged. RECORD-ONLY, like the opening drive's confidence-refusal what-if above:
# the desk builds an `OrderIntent` in memory to price the pick and DROPS it (never returned,
# submitted or appended), so no order, no decision, price, size or refusal moves. The chart cap and the shared bar
# are not touched, and the rows are outside every strategy's own record by name.
#
# The three keys are read HERE and in `tbot.app`, never in the desk or the scoring modules: a key
# named there would join the strategy fingerprints (`promotion.PATH_KEYS`).

DESK_SHADOW_ENABLED_KEY = "signal_desk_shadow_bar_enabled"
DESK_SHADOW_BAR_KEY = "signal_desk_shadow_act_threshold"
DESK_SHADOW_DAILY_CEILING_KEY = "shadow_signal_desk_max_rows_per_day"
DESK_SHADOW_DEFAULT_DAILY_CEILING = 400
"""About one row a cycle (390 cycles a session). The ten what-if names share ONE count, read from
the table so a restart does not reset it; the day's row count is a lower bound on how often a view
sat between the two bars, never the count itself."""


FATE_VIEW_UNREADABLE = "view_unreadable"
FATE_DUPLICATE_CONTRACT = "duplicate_contract_in_cycle"
FATE_ROW_WRITTEN = "row_written"
FATE_ROW_UPDATED = "row_updated"
FATE_OVER_CEILING = "over_ceiling"
FATE_DISPLACED = "displaced"
FATE_WRITE_FAILED = "write_failed"
"""The fates this module decides (F10, 24 Nov 2026): what became of a desk reading whose what-if view was staged. The desk
decides the rest. The closed set is ``tbot.storage.signal_silence.FATE_CODES``; a test pins every code named here to it."""


def _is_paper_and_on(config: Mapping[str, object] | None) -> bool:
    """The record-only switch is on AND this is provably the paper profile.

    A second lock beside ``SIGNAL_DESK_SHADOW_BAR_PINNED`` (which holds the switch off on a prod
    profile at every door): anything that cannot be proved paper reads as off, and the switch must
    be the real boolean ``True`` (a ``1`` or a string is off).
    """
    return (config is not None and config.get("profile") == "paper"
            and config.get(DESK_SHADOW_ENABLED_KEY) is True)


def desk_shadow_bar(config: Mapping[str, object] | None, act_threshold: object) -> float | None:
    """The desk's shadow bar for this run, or ``None`` when there is none.

    ``None`` when the switch is off, when the profile is not provably paper, when the bar or the
    shared bar is not a finite number, and when the bar is not strictly between zero and the
    shared bar (a bar at or above it stages nothing: the shadow bar can only add records UNDER
    the shared bar). Pure. Read once per boot by ``tbot.app._make_proposer``.
    """
    if not _is_paper_and_on(config):
        return None
    bar = config.get(DESK_SHADOW_BAR_KEY)
    for value in (bar, act_threshold):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not math.isfinite(value):
            return None
    if not 0.0 < bar < act_threshold:
        return None
    return float(bar)


@dataclass(frozen=True, slots=True)
class DeskShadowRow:
    """One what-if row, ready to write: a desk view's contract and the limit it would carry."""

    signal: str
    """The ``<tag>_below_bar`` name (:data:`tbot.storage.shadow.DESK_BELOW_BAR_SIGNALS`)."""
    tag: str
    direction: str
    quote: OptionQuote
    limit_price: float
    confidence: float
    """The contract score the pick was actionable at, so any later bar between the shadow bar and
    the shared bar can be applied offline."""
    reading_confidence: float
    actable: float
    limit_basis: str | None
    limit_shift: float | None
    quote_age_s: float | None
    underlying_age_s: float | None


@dataclass(frozen=True, slots=True)
class DeskShadowBatch:
    """One cycle's desk what-if rows, staged by the proposer and written after the tick."""

    cycle_at: dt.datetime
    rows: tuple[DeskShadowRow, ...]
    faults: tuple[str, ...]
    """Faults the desk's what-if branch caught this cycle; the recorder counts them."""
    act_threshold: float
    shadow_bar: float
    spot: float | None
    spot_source: str | None
    silence: tuple[tuple[str, str, str | None], ...] = ()
    """``(signal, code, text)`` of every desk signal this cycle: why it read nothing, or ``read`` (S-C7). Counted per
    day by :func:`tbot.storage.signal_silence.record_cycle`; it adds no row to any prediction table."""
    fates: tuple[tuple[str, str, str | None], ...] = ()
    """``(tag, fate, text)`` of the readings whose fate was decided BEFORE a row was tried (F10): the desk's own
    (``cleared_*``, ``under_shadow_bar``, ``no_contract:<stage>``, ``stage_fault``) and the staging's (a duplicate contract in
    the cycle, an unreadable view). The fate of each row in ``rows`` is decided by :func:`record_desk_shadow`. Counted per day
    by :func:`tbot.storage.signal_silence.record_fates`; it adds no row to any prediction table, and ``silence`` is not
    touched."""


@dataclass(slots=True)
class DeskShadowStats:
    """What the desk what-if recorder did since this process started: in-process, reset by a
    restart (the durable counts are the rows)."""

    cycles_staged: int = 0
    cycles_written: int = 0
    rows_written: int = 0
    rows_collided: int = 0
    """Declined because ANOTHER strategy's row already holds that `(cycle_at, occ_symbol)` (two
    desk views on one contract are reduced to the first when the batch is staged)."""
    rows_over_ceiling: int = 0
    failures: int = 0
    last_failure: str | None = None
    last_written_at: dt.datetime | None = None
    ceiling_logged_for: dt.date | None = None
    """The market date the day's ceiling was last SAID for (once a date, never every cycle)."""
    silence_cycles: int = 0
    """Cycles whose silence entries were counted (S-C7)."""
    fate_cycles: int = 0
    """Cycles whose reading fates were counted (F10)."""


def stage_desk_shadow(views, *, cycle_at: dt.datetime, act_threshold: float,
                      shadow_bar: float, spot: float | None,
                      spot_source: str | None) -> DeskShadowBatch | None:
    """Turn the desk's staged records into one batch, or ``None`` when there is nothing to write.

    ``views`` is the list ``propose_signal_desk(shadow_out=...)`` filled: ``DeskShadowView`` records,
    ``DeskShadowFault`` records and ``DeskSilence`` records (S-C7: why a signal read nothing, carried on the batch as
    ``silence`` and never turned into a row), read by attribute (this module may not import the desk). A
    view with no finite positive limit, no quote, or a tag outside the desk's ten is skipped, never
    written with an invented price. Pure and never raises: a record it cannot read is dropped.
    """
    rows: list[DeskShadowRow] = []
    faults: list[str] = []
    silence: list[tuple[str, str, str | None]] = []
    fates: list[tuple[str, str, str | None]] = []
    claimed: dict[str, str] = {}

    def unreadable(view, why: str) -> None:
        tag = str(getattr(view, "tag", "") or "")
        if tag:
            fates.append((tag, FATE_VIEW_UNREADABLE, why))

    try:
        for view in views:
            try:
                fate = getattr(view, "fate_code", None)
                if fate is not None:
                    text = getattr(view, "fate_text", None)
                    fates.append((str(view.tag), str(fate), None if text is None else str(text)))
                    continue
                code = getattr(view, "silence_code", None)
                if code is not None:
                    text = getattr(view, "silence_text", None)
                    silence.append((str(view.tag), str(code), None if text is None else str(text)))
                    continue
                cause = getattr(view, "cause", None)
                if cause is not None:
                    faults.append(f"{getattr(view, 'tag', '?')}: {cause}"[:200])
                    continue
                signal = shadow_db.desk_below_bar_signal(str(view.tag))
                price = _finite_or_none(view.limit_price)
                score = _finite_or_none(view.score)
                if signal is None or price is None or price <= 0.0 or score is None:
                    unreadable(view, "no what-if name, or no finite positive limit or score")
                    continue
                if getattr(view, "quote", None) is None:
                    unreadable(view, "the view carries no quote")
                    continue
                if view.quote.occ_symbol in claimed:
                    # Two views on one contract in one cycle: the table is unique on
                    # `(cycle_at, occ_symbol)`, so only the FIRST (the desk stages them in its
                    # clock-rotated order) could ever keep a row. Dropped here, so a certain
                    # collision is not written, queried or counted against the day's ceiling.
                    fates.append((str(view.tag), FATE_DUPLICATE_CONTRACT,
                                  f"{view.quote.occ_symbol} was already claimed by {claimed[view.quote.occ_symbol]}"))
                    continue
                claimed[view.quote.occ_symbol] = str(view.tag)
                rows.append(DeskShadowRow(
                    signal=signal, tag=str(view.tag), direction=str(view.direction),
                    quote=view.quote, limit_price=price, confidence=score,
                    reading_confidence=_finite_or_none(view.reading_confidence) or 0.0,
                    actable=_finite_or_none(view.actable) or 0.0,
                    limit_basis=view.limit_basis, limit_shift=_finite_or_none(view.limit_shift),
                    quote_age_s=_finite_or_none(view.quote_age_s),
                    underlying_age_s=_finite_or_none(view.underlying_age_s)))
            except Exception:
                log.debug("shadow loop: a desk what-if record could not be read", exc_info=True)
                unreadable(view, "the view could not be read")
    except Exception:
        log.debug("shadow loop: the desk what-if records could not be staged", exc_info=True)
        return None
    # F10: fates alone do not make a batch. The desk stages its silence entries (one per signal, always) beside its fates, so a
    # batch of fates with no silence cannot come from the desk; a list of views the recorder cannot read at all stays `None`,
    # as it was before the fates (`test_a_desk_view_with_no_priced_contract_became_a_row`).
    if not rows and not faults and not silence:
        return None
    return DeskShadowBatch(
        cycle_at=cycle_at, rows=tuple(rows), faults=tuple(faults),
        act_threshold=_finite_or_none(act_threshold) or 0.0,
        shadow_bar=_finite_or_none(shadow_bar) or 0.0, spot=spot, spot_source=spot_source,
        silence=tuple(silence), fates=tuple(fates))


def _count_silence(conn: sqlite3.Connection, batch: DeskShadowBatch, stats: DeskShadowStats) -> None:
    """Count this cycle's "why silent" entries per day (S-C7). Never raises and never changes the rows written: the
    store logs its own failure and returns 0, and any other fault is caught here (the count is an annotation)."""
    if not batch.silence:
        return
    try:
        if signal_silence.record_cycle(conn, batch.silence, cycle_at=batch.cycle_at):
            stats.silence_cycles += 1
    except Exception:
        log.debug("shadow loop: the desk's silence count failed", exc_info=True)


def _count_fates(conn: sqlite3.Connection, batch: DeskShadowBatch, stats: DeskShadowStats,
                 outcomes: list[tuple[str, str | None]]) -> None:
    """Count this cycle's reading fates per day (F10): the fates decided before a row was tried (``batch.fates``) and the
    outcome of each row (``outcomes``, one per row of the batch, in order). Never raises and never changes a row written: the
    store logs its own failure and returns 0, and any other fault is caught here (the count is an annotation)."""
    try:
        entries = list(batch.fates)
        entries.extend((row.tag, fate, text) for row, (fate, text) in zip(batch.rows, outcomes, strict=False))
        if entries and signal_silence.record_fates(conn, entries, cycle_at=batch.cycle_at):
            stats.fate_cycles += 1
    except Exception:
        log.debug("shadow loop: the desk's fate count failed", exc_info=True)


def record_desk_shadow(conn: sqlite3.Connection, batch: DeskShadowBatch, *, config: dict,
                       stats: DeskShadowStats | None = None) -> int:
    """Write one cycle's desk what-if rows. Never raises. Returns the rows written.

    Bounded the way the sibling recorders are, on its own keys: ``signal_desk_shadow_bar_enabled``
    (and a provably paper profile) and ``shadow_signal_desk_max_rows_per_day``, ONE count across the
    ten what-if names read from ``shadow_prediction`` itself, so the ceiling survives a restart. A
    count that cannot be read, or a ceiling that is not a whole number, writes nothing (a failure
    is recorded): unknown is not zero, and nothing here is ever looser than it can prove.
    Idempotent on ``(cycle_at, occ_symbol, signal)``: a replay updates the row and an update is
    not counted against the day. Written through :func:`tbot.storage.shadow.record_shadow_candidate`
    with ``risk_allowed=False`` and the refusing rule ``BELOW_SHADOW_BAR``, so ``resolve_due``
    grades it unchanged and no reader of the desk's own record can mistake it for a trade.
    """
    stats = stats if stats is not None else DeskShadowStats()
    written_now = 0
    outcomes: list[tuple[str, str | None]] | None = None
    try:
        if not _is_paper_and_on(config):
            return 0
        stats.cycles_staged += 1
        # F10: every staged row ends with ONE fate. A row this function never reaches (an exception, an early return) is
        # `write_failed` with the reason: unknown is not "written". Counted in the `finally`, after the rows.
        outcomes = [(FATE_WRITE_FAILED, "the recorder stopped before this row")] * len(batch.rows)
        for cause in batch.faults:
            stats.failures += 1
            stats.last_failure = cause[:200]
        _count_silence(conn, batch, stats)
        if not batch.rows:
            return 0
        ceiling = config.get(DESK_SHADOW_DAILY_CEILING_KEY, DESK_SHADOW_DEFAULT_DAILY_CEILING)
        if isinstance(ceiling, bool) or not isinstance(ceiling, int):
            raise RuntimeError(f"the daily row ceiling is not a whole number: {ceiling!r}")
        if ceiling <= 0:
            outcomes = [(FATE_OVER_CEILING, f"the daily ceiling is {ceiling}")] * len(batch.rows)
            return 0
        asof = market_date(batch.cycle_at)
        used = 0
        for name in shadow_db.DESK_BELOW_BAR_SIGNALS:
            count = shadow_db.count_signal_rows(conn, name, asof)
            if count is None:
                raise RuntimeError("the day's desk what-if row count could not be read")
            used += count
        for index, row in enumerate(batch.rows):
            is_update = shadow_db.has_prediction(
                conn, cycle_at=batch.cycle_at, occ_symbol=row.quote.occ_symbol,
                signal=row.signal)
            if not is_update and used >= ceiling:
                stats.rows_over_ceiling += 1
                outcomes[index] = (FATE_OVER_CEILING, f"{used} of {ceiling} rows already written today")
                if stats.ceiling_logged_for != asof:
                    stats.ceiling_logged_for = asof
                    log.warning(
                        "shadow loop: the desk what-if daily ceiling (%d rows, %s) was reached "
                        "for %s; no more desk what-if rows are written that day (declined so "
                        "far in this process: %d)", ceiling, DESK_SHADOW_DAILY_CEILING_KEY,
                        asof, stats.rows_over_ceiling)
                continue
            ok = shadow_db.record_shadow_candidate(
                conn,
                cycle_at=batch.cycle_at, market_date=asof, rank=1,
                occ_symbol=row.quote.occ_symbol,
                **shadow_db.candidate_columns(row.quote, asof),
                entry_price=row.limit_price,
                spot=batch.spot, spot_source=batch.spot_source,
                signal=row.signal, confidence=row.confidence, hold_hours=hold_hours(config),
                # Never confusable with a candidate a risk rule refused: the desk's own
                # shared bar stopped it one stage earlier, and no risk rule ever saw it.
                risk_allowed=False, refusing_rule=shadow_db.DESK_BELOW_BAR_RULE,
                quantity=1, resolve_after=exit_instant(batch.cycle_at, config),
                context={"limit_basis": row.limit_basis, "limit_shift": row.limit_shift},
                features=decision_features({}, row.quote, quote_age_s=row.quote_age_s,
                                           underlying_age_s=row.underlying_age_s))
            if ok:
                written_now += 1
                stats.rows_written += 1
                outcomes[index] = (FATE_ROW_UPDATED if is_update else FATE_ROW_WRITTEN, None)
                if not is_update:
                    used += 1
            else:
                stats.rows_collided += 1
                # F10: an annotation. Any fault in this read (not only an sqlite error) leaves the row `write_failed`
                # (unknown is not displaced) and must not cost the rows after it their turn.
                try:
                    displaced, holder = shadow_db.desk_view_displaced(
                        conn, cycle_at=batch.cycle_at, occ_symbol=row.quote.occ_symbol, signal=row.signal)
                except Exception:
                    log.debug("shadow loop: the displaced-view read failed", exc_info=True)
                    displaced, holder = False, None
                outcomes[index] = (
                    (FATE_DISPLACED, f"the contract is held by {holder or 'a row whose signal was not recorded'}")
                    if displaced else
                    (FATE_WRITE_FAILED, "the writer declined the row and left no attribution row"))
        if written_now:
            stats.cycles_written += 1
            stats.last_written_at = batch.cycle_at
        return written_now
    except Exception as exc:
        cause = f"{type(exc).__name__}: {exc}"
        stats.failures += 1
        stats.last_failure = cause[:200]
        key = "desk_shadow:" + type(exc).__name__
        if key not in _logged_causes:
            _logged_causes.add(key)
            log.warning("shadow loop: the desk what-if recorder failed (%s); the cycle is "
                        "unaffected and this cause is not logged again at this level", cause,
                        exc_info=True)
        else:
            log.debug("shadow loop: the desk what-if recorder failed again: %s", cause)
        return written_now
    finally:
        if outcomes is not None:
            _count_fates(conn, batch, stats, outcomes)


# =========================================================================
# The arms (LEARN-RICH-SHADOW 2): what the cost gate and the spread rule hide
# =========================================================================
#
# Measured 14 Oct 2026 (a read-only replay of 12 recorded fire sessions): a $330 cap and
# unbounded delta bought the SAME contract as the drive in 9 of 9 sessions; the $3.00 friction
# ceiling plus the 5% spread rule decide the buy, and under them a 5-9 DTE contract was eligible
# in 2 of 12 fire sessions and a 10+ DTE contract in 0 of 12. The operator wants the other deals
# found; the ceiling is his section-4 decision and has not been made, so the evidence is
# collected RECORD-ONLY: on the first cycle the drive fires in a session, for each direction,
# the contract three arms would have taken with those rules lifted, one row per arm per session.
# The independent unit is the SESSION: a 75-cycle day must not look like 75 observations.

ARMS_ENABLED_KEY = "shadow_arms_enabled"
ARMS_DAILY_CEILING_KEY = "shadow_arms_max_rows_per_day"
ARMS_DEFAULT_DAILY_CEILING = 6
"""Three arms times two directions: the most the one-row-per-arm-per-session-per-direction key
can ever write in a day. The ceiling is a stated backstop, not the thing that binds."""

ARM_SIGNAL_OF = {"N0": "opening_drive_arm_N0", "L1": "opening_drive_arm_L1",
                 "L2": "opening_drive_arm_L2"}
ARM_KEY_OFFSET_US = {"N0": 1, "L1": 2, "L2": 3}
"""Microseconds added to the cycle's instant to make each arm's prediction key.

``shadow_prediction`` is unique on ``(cycle_at, occ_symbol)`` and two arms (or an arm and the
drive's own pick, written by ``record_forward_cycle`` at the cycle's own instant) may name the
same contract on the same cycle: the label is the point, so each must be recordable. The table's
key cannot be widened without a rebuild; the offset is deterministic (a replay writes the same
instants), far below anything a grader reads, and the TRUE cycle instant is in
``shadow_arm_session.cycle_at``."""


@dataclass(frozen=True, slots=True)
class ArmRow:
    """One arm's contract on the cycle the drive first fired."""

    arm: str
    signal: str
    quote: OptionQuote
    limit_price: float
    limit_basis: str | None
    limit_shift: float | None
    failed: tuple[str, ...]
    """The lifted stages it would have failed (COST_GATE, SPREAD, RICH_SKIP); empty = NONE."""
    same_as: tuple[str, ...]
    """Other arms (and ``DRIVE``, the contract the drive selected) naming the same contract."""
    premium: float | None
    richness: str | None
    eligible: int


@dataclass(frozen=True, slots=True)
class ArmBatch:
    """One session-direction's arms, staged by the drive path and written after the tick."""

    cycle_at: dt.datetime
    right: str
    direction: str
    fire_move: float | None
    rows: tuple[ArmRow, ...]
    missing: tuple[str, ...]
    """Arms that had no priceable contract on this book (a fact, not an omission)."""
    quantity: int
    band: float
    confidence: float | None
    spot: float | None
    spot_source: str | None
    candidates: int
    unpriced: int


@dataclass(slots=True)
class ArmStats:
    """What the arm recorder did since this process started (the page's counters)."""

    sessions_staged: int = 0
    rows_written: int = 0
    rows_duplicate: int = 0
    """Declined because the session already holds the arm for that direction (a restart)."""
    rows_collided: int = 0
    rows_over_ceiling: int = 0
    unpriced: int = 0
    arms_missing: int = 0
    failures: int = 0
    last_failure: str | None = None
    last_written_at: dt.datetime | None = None

    def as_dict(self) -> dict:
        return {
            "sessions_staged": self.sessions_staged, "rows_written": self.rows_written,
            "rows_duplicate": self.rows_duplicate, "rows_collided": self.rows_collided,
            "rows_over_ceiling": self.rows_over_ceiling, "unpriced": self.unpriced,
            "arms_missing": self.arms_missing, "failures": self.failures,
            "last_failure": self.last_failure,
            "last_written_at": (self.last_written_at.isoformat()
                                if self.last_written_at is not None else None),
        }


def build_arm_batch(result, *, limits: dict, vols, band: float, quantity: int,
                    cycle_at: dt.datetime, right: str, direction: str,
                    fire_move: float | None, spot: float | None,
                    spot_source: str | None, confidence: float | None,
                    drive_occ: str | None) -> ArmBatch:
    """Turn :func:`tbot.shadow_learning.compute.opening_drive.arm_picks`'s result into one batch. Pure.

    ``limits`` maps an OCC symbol to the ``EntryLimit`` the drive's own pricing returned for it
    (basis and shift travel with the row: a modelled limit is never quoted as a recorded one).
    ``drive_occ`` is the contract ``select_contract`` returned this cycle, or ``None``.
    """
    by_occ: dict[str, list[str]] = {}
    for pick in result.picks:
        by_occ.setdefault(pick.candidate.quote.occ_symbol, []).append(pick.arm)
    rows: list[ArmRow] = []
    for pick in result.picks:
        q = pick.candidate.quote
        el = limits.get(q.occ_symbol)
        vr = vols.get(q.expiry) if vols else None
        richness = getattr(vr, "richness", None)
        same = [a for a in by_occ.get(q.occ_symbol, []) if a != pick.arm]
        if drive_occ is not None and q.occ_symbol == drive_occ:
            same.append("DRIVE")
        rows.append(ArmRow(
            arm=pick.arm, signal=ARM_SIGNAL_OF[pick.arm], quote=q,
            limit_price=float(pick.candidate.price),
            limit_basis=getattr(el, "basis", None),
            limit_shift=_finite_or_none(getattr(el, "shift", None)),
            failed=tuple(pick.candidate.failed), same_as=tuple(same),
            premium=_finite_or_none(getattr(vr, "premium", None)) if vr is not None else None,
            richness=(None if richness is None
                      else str(getattr(richness, "name", richness))),
            eligible=pick.eligible))
    got = {r.arm for r in rows}
    return ArmBatch(
        cycle_at=cycle_at, right=right, direction=direction,
        fire_move=_finite_or_none(fire_move), rows=tuple(rows),
        missing=tuple(a for a in ARM_SIGNAL_OF if a not in got), quantity=int(quantity),
        band=float(band), confidence=_finite_or_none(confidence), spot=spot,
        spot_source=spot_source, candidates=int(result.candidates),
        unpriced=int(result.unpriced))


def record_arm_batch(conn: sqlite3.Connection, batch: ArmBatch, *, config: dict,
                     stats: ArmStats | None = None) -> int:
    """Write one session-direction's arms. Never raises. Returns rows written.

    One row per arm per ``(market_date, direction)``: the slot is the table's own primary key
    (``shadow_arm_session``), so a restart on the same session, or a loop that fires every
    minute, writes once. Bounded by ``shadow_arms_max_rows_per_day`` NEW rows (a stated
    backstop: the key already caps a day at six). Written through
    :func:`tbot.storage.shadow.record_shadow_candidate`, the same writer every other row uses,
    graded by :func:`resolve_due` unchanged. ``risk_allowed`` is false and the refusing rule
    names the lifted stages the contract would have failed (``NONE`` when it passes them all).
    """
    stats = stats if stats is not None else ArmStats()
    try:
        if not bool(config.get(ARMS_ENABLED_KEY, True)):
            return 0
        stats.sessions_staged += 1
        stats.unpriced += batch.unpriced
        stats.arms_missing += len(batch.missing)
        ceiling = int(config.get(ARMS_DAILY_CEILING_KEY, ARMS_DEFAULT_DAILY_CEILING))
        if ceiling <= 0 or not batch.rows:
            return 0
        asof = market_date(batch.cycle_at)
        used = shadow_db.count_arm_rows(conn, asof)
        if used is None:
            raise RuntimeError("the day's arm-row count could not be read")
        hold = hold_hours(config)
        written = 0
        for idx, row in enumerate(batch.rows, start=1):
            q = row.quote
            if shadow_db.arm_slot_taken(conn, market_date=asof, signal=row.signal,
                                        right=batch.right):
                stats.rows_duplicate += 1
                continue
            if used >= ceiling:
                stats.rows_over_ceiling += 1
                continue
            key_at = batch.cycle_at + dt.timedelta(microseconds=ARM_KEY_OFFSET_US[row.arm])
            spread = (q.ask - q.bid) if (q.ask is not None and q.bid is not None) else None
            ok = shadow_db.record_shadow_candidate(
                conn,
                cycle_at=key_at, market_date=asof, rank=idx,
                occ_symbol=q.occ_symbol,
                **shadow_db.candidate_columns(q, asof),
                entry_price=row.limit_price,
                spot=batch.spot, spot_source=batch.spot_source,
                signal=row.signal, confidence=batch.confidence, hold_hours=hold,
                risk_allowed=False,
                refusing_rule=";".join(row.failed) if row.failed else "NONE",
                quantity=batch.quantity,
                resolve_after=exit_instant(key_at, config),
                arm_context={
                    "arm": row.arm, "cycle_at": batch.cycle_at,
                    "abs_delta": abs(q.delta), "cost": row.limit_price * 100.0,
                    "spread_dollars": None if spread is None else spread * 100.0,
                    "spread_fraction": q.spread_fraction,
                    "friction": q.round_trip_friction(),
                    "rich_premium": row.premium, "rich_band": batch.band,
                    "stages_failed": ";".join(row.failed) if row.failed else "NONE",
                    "same_as": ",".join(row.same_as) if row.same_as else None,
                    "fire_move": batch.fire_move, "limit_basis": row.limit_basis})
            if ok:
                written += 1
                used += 1
            else:
                stats.rows_collided += 1
        if written:
            stats.rows_written += written
            stats.last_written_at = batch.cycle_at
        return written
    except Exception as exc:
        cause = f"{type(exc).__name__}: {exc}"
        stats.failures += 1
        stats.last_failure = cause[:200]
        key = "arms:" + type(exc).__name__
        if key not in _logged_causes:
            _logged_causes.add(key)
            log.warning("shadow loop: the arm recorder failed (%s); the cycle is unaffected "
                        "and this cause is not logged again at this level", cause,
                        exc_info=True)
        else:
            log.debug("shadow loop: the arm recorder failed again: %s", cause)
        return 0


@dataclass(frozen=True, slots=True)
class ResolveSummary:
    resolved: int
    wins: int
    losses: int
    unknown: int
    deferred: int = 0
    """Held pending because the book has not yet reached their exit instant.

    Not resolved and not unknown -- a third answer, and the honest one. See
    :data:`LATE_BOOK_GRACE_S`."""
    early_skipped: int = 0
    """Predictions whose only snapshot inside the tolerance was more than :data:`EXIT_EARLY_GRACE_S` before the due
    time. They are not graded on it (they wait, or score ``UNKNOWN``); the count says how often that happened."""


def _book_has_passed(rows, resolve_after: dt.datetime,
                     tolerance_s: float) -> bool:
    """Has the book recorded anything past the window this exit could be in?

    ``True`` means waiting cannot help: the recorder has written snapshots for
    this contract later than ``resolve_after + tolerance_s``, and none of them
    was close enough, so the exit really is unknowable. ``False`` means the
    book simply has not got there yet, which is not the same claim.

    No rows at all for the contract is ``False``: an unrecorded contract may
    start being recorded, and "the book holds nothing for this symbol" is not
    evidence that the exit is unknowable. :data:`LATE_BOOK_GRACE_S` bounds it.
    """
    if rows is None or not len(rows):
        return False
    latest = rows["snapshot_ts"].max()
    try:
        return (latest - resolve_after).total_seconds() > tolerance_s
    except TypeError:
        # A naive stamp on one side and an aware one on the other. Guessing a
        # zone to rescue the comparison would invent the provenance of the one
        # thing the window is measured in; the row is scored rather than held.
        return True


def resolve_due(conn: sqlite3.Connection, option_book_root: str, *,
                now: dt.datetime,
                tolerance_s: float = DEFAULT_EXIT_TOLERANCE_S) -> ResolveSummary:
    """Score every prediction whose hold has elapsed. Never raises.

    For each one, the option book is asked for the snapshot nearest
    ``resolve_after`` on that contract's own ``occ_symbol`` **inside the
    one-sided window** from :data:`EXIT_EARLY_GRACE_S` (120 s) before it to
    ``tolerance_s`` (900 s) after it (LEARN-5, 20 Nov 2026; the window was
    symmetric, plus or minus ``tolerance_s``, and graded a "1-hour hold" on a
    snapshot up to 15 minutes before the hold ended). A snapshot earlier than
    the grace is not the exit: the prediction waits for the book, or scores
    ``UNKNOWN`` once the book has passed the window, and is counted in
    :attr:`ResolveSummary.early_skipped`. **Rows graded before this rule keep
    their grade**; :attr:`tbot.storage.shadow.PredictionRow.graded_before_hold_ended`
    marks them. When one exists the exit price is the **bid** -- crossing
    the spread on a sale, never the mid -- and the outcome is WIN or LOSS by
    the sign of the realised dollar P&L. When none exists the prediction is
    resolved to ``UNKNOWN``: scored (so it stops being re-checked every cycle)
    but never counted as a win, a loss, or silently dropped from the sample.

    **Unless the book has simply not been written that far yet.** The recorder
    compacts every 30 cycles and this runs on the next one, so a prediction
    was being scored unknowable against data that arrived minutes later and
    was never looked at again -- all 7 live UNKNOWN rows, measured. Such a
    prediction is now DEFERRED, not scored: left pending and re-checked, while
    the book has recorded nothing past the window its exit could be in and for
    at most :data:`LATE_BOOK_GRACE_S`. Deferred is a third answer and it is
    reported as one -- it is neither resolved nor unknown.

    Grades ``shadow_prediction`` and ``long_term_prediction`` alike (SEGREGATION Group E,
    11 Nov 2026); each verdict is written back to the table its row was read from.
    """
    from tbot.storage.option_book import load_option_book

    pending = shadow_db.pending_predictions(conn, now)
    resolved = wins = losses = unknown = deferred = early_skipped = 0
    # One row that cannot be placed on the timeline must not stop the rest
    # being scored. `min`/`max` below compared every `resolve_after` at once,
    # so a single naive (or unparsed, None) stamp among aware ones raised
    # TypeError before the loop, on every cycle, and no prediction was ever
    # scored again. `pending_predictions` no longer returns one (W4-13), and
    # this function's own contract -- never raises -- must not rest on that.
    # Set aside and left pending, never guessed into UTC; 0 of 145 live rows.
    placeable = [p for p in pending
                 if p.resolve_after is not None
                 and p.resolve_after.tzinfo is not None]
    if len(placeable) != len(pending):
        log.warning("shadow loop: %d due prediction(s) carry a resolve_after "
                    "with no zone and are left pending rather than placed at "
                    "a guessed one", len(pending) - len(placeable))
    pending = placeable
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
                # Signed seconds from the due time. The window is one-sided where it matters (LEARN-5): at most
                # EXIT_EARLY_GRACE_S before the due time, at most `tolerance_s` after it.
                signed = (rows["snapshot_ts"] - pred.resolve_after).dt.total_seconds()
                # ... and never before the entry: a hold shorter than the grace (``exit_instant`` returns the entry
                # itself inside the flatten window) reaches back at most to the cycle that made the prediction.
                try:
                    early_s = min(EXIT_EARLY_GRACE_S, max((pred.resolve_after - pred.cycle_at).total_seconds(), 0.0))
                except TypeError:                       # a naive entry stamp: the grace alone (never raise)
                    early_s = EXIT_EARLY_GRACE_S
                inside = signed[(signed >= -early_s) & (signed <= tolerance_s)]
                if len(inside):
                    idx = inside.abs().idxmin()
                    row = rows.loc[idx]
                    if row["bid"] is not None and not _is_nan(row["bid"]):
                        exit_price = float(row["bid"])
                        exit_source = str(row["snapshot_key"])
                        exit_at = row["snapshot_ts"].to_pydatetime()
                elif (signed.abs() <= tolerance_s).any():
                    early_skipped += 1                  # only a snapshot too early to be the exit was near

        if exit_price is None:
            # "The book has nothing for this instant" and "the book has not
            # been written this far yet" are opposite claims, and the second
            # one was being recorded as the first -- permanently, because a
            # scored row is never re-checked. See `LATE_BOOK_GRACE_S`: all 7
            # live UNKNOWN rows have a usable bid in a parquet part written
            # 1.8 to 16.7 minutes after the pass that gave up on them.
            symbol_rows = (book[book["occ_symbol"] == pred.occ_symbol]
                           if book is not None and len(book) else None)
            try:
                waited = (now - pred.resolve_after).total_seconds()
            except TypeError:
                # Mixed naive/aware: how long this has waited is unknowable,
                # so it is scored now rather than held for ever on a stamp
                # nobody can place.
                waited = LATE_BOOK_GRACE_S + 1.0
            if (waited <= LATE_BOOK_GRACE_S
                    and not _book_has_passed(symbol_rows, pred.resolve_after,
                                             tolerance_s)):
                deferred += 1
                continue
            shadow_db.resolve_prediction(
                conn, pred.id, exit_at=exit_at, exit_price=None,
                exit_source=None, pnl_dollars=None, pnl_pct=None,
                resolution="UNKNOWN", table=pred.table)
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
            pnl_pct=pnl_pct, resolution=resolution, table=pred.table)
        resolved += 1
        if resolution == "WIN":
            wins += 1
        else:
            losses += 1
    if early_skipped:
        log.info("shadow loop: %d prediction(s) had only a snapshot more than %.0f s before their hold ended; "
                 "not graded on it (LEARN-5)", early_skipped, EXIT_EARLY_GRACE_S)
    return ResolveSummary(resolved, wins, losses, unknown, deferred, early_skipped)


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


@dataclass(frozen=True, slots=True)
class _HoldWindow:
    """One item's hold window, shaped the way :func:`independent_rows` reads a row."""

    cycle_at: object
    resolve_after: object
    item: object


def independent_windows(items, *, opened, closed) -> list:
    """The items whose hold windows are independent, by the SAME rule as :func:`independent_rows`.

    RD20-1 (20 Nov 2026): a paper lot is independent only when its hold window does not overlap the previous
    kept lot's. ``opened`` and ``closed`` say how to read an item's window (a round trip's ``opened_at`` and
    ``closed_at``, a post-mortem row's two stamps); the sweep itself is :func:`independent_rows`, never a second
    copy of it. An item whose window cannot be read (a missing stamp, a naive one) is left out of the kept set
    and is never read as a zero-length window; it is still an item of the caller's own count of lots.
    Returns the kept items themselves, in the sweep's order (earliest end first).
    """
    windows = []
    for item in items:
        try:
            windows.append(_HoldWindow(opened(item), closed(item), item))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue                                    # an item that cannot say when it was held
    return [w.item for w in independent_rows(windows)]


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
