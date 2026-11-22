"""Per-strategy parameter tuning -- propose, never apply (TRADE-LEARNING-LOOP, 7 Nov 2026).

The operator's own words, across several turns: "can you look for these strategies and
how we can integrate learning loop for this as well... everything has to be a different
learning loop for each and everything... it has to improve itself." Read together with
every answer already given about it (and recorded in full in
``docs/SESSION-STATUS-2026-11-06.md``, since ``docs/audit/research`` is local-only), this
module is the one safe mechanism recommended for that: it reads a strategy's OWN resolved
outcomes, proposes a bounded nudge to exactly one of its own pre-approved settings, and
never applies it -- the nudge becomes a visible, reviewable row; a human promotes it,
exactly the way every other CLAUDE.md section 4 override already gets promoted, via
``config_sync``.

**The floor is 20, not 30 -- an explicit operator decision, 7 Nov 2026.** He pushed back
on a flat 30 feeling too slow and asked why not 10: the real answer is noise, not a rule
for its own sake. At 10 independent trades, a true coin-flip strategy's observed win rate
can easily land anywhere across a band of about 31 percentage points, purely from luck; at
20 that band is about 22 points; at 30 about 18. 10 is genuinely too noisy to act on; 20 is
a real, meaningful improvement over 10 while still being faster than 30. So: **20** is the
floor to *propose* a nudge here (shadow-tested only, never live); **30**, the existing
sample floor everywhere else in this repo, stays the floor to actually *promote* a proven
nudge to a live strategy, enforced downstream of this module (by the Strategy Lab verdict
a spawned book earns, or by a human's own judgement for a live strategy with no Lab
equivalent yet -- see the module docstring's "What this module does NOT do yet" section).

**What this module does NOT do yet, stated plainly rather than faked.** Computing a
genuinely principled ``measured_target`` -- "what should this value actually become" --
needs data this repository does not currently record, or runs into a statistical problem
that no amount of data fixes, for THREE different reasons across the nine whitelisted keys
(audit 2026-11-07 section 3.6 first found two of these being conflated; investigated fully,
key by key, 8 Nov 2026).

1. **A missing-feature gap, now closed for every entry-side knob it applied to.** The
   entry-side knobs (``macd_rsi_rsi_low``/``_high``, ``macd_rsi_adx_flat``,
   ``opening_drive_move_threshold``) each need the RAW feature value at the moment a trade
   fired (the actual RSI reading, the actual ADX reading, the actual move percentage) --
   ``tbot.storage.shadow.PredictionRow`` stores only a derived ``confidence`` scalar, never
   the raw reading itself. ``opening_drive_move_threshold`` closed this gap first (8 Nov
   2026, see below); ``macd_rsi_rsi_low``, ``macd_rsi_rsi_high`` and ``macd_rsi_adx_flat``
   close it the same night, below, reading ``mr_rsi``/``mr_adx`` from
   ``shadow_decision_features`` (RAW-FEATURE-CAPTURE, 7 Nov 2026, commit ``488cf785``) the
   same way. ``long_term_target_dte`` never had this gap at all: a candidate's
   days-to-expiry is a column ``record_shadow_candidate`` has always written for every
   signal (``dte=q.dte(asof)``, ``tbot.storage.shadow.candidate_columns``), so
   :func:`_long_term_target_dte_target`, below, reads ``PredictionRow.dte`` directly, no
   ``shadow_decision_features`` lookup needed. **Four of the nine keys now have a real
   method; see "the four built tonight" below.**

2. **A strategy that no longer exists.** ``strategy_space_bound_z`` and
   ``strategy_space_min_fold_fraction`` were the ``strategy_space`` proposer's own two
   tunable keys; they are gone because ``strategy_space`` itself was removed on 12 Nov 2026
   (CLAUDE.md section 4, STRATEGY-SPACE entry) after it never cleared a real order on any of
   its 36 signal-sides. Before removal, ``tier_promotion.TUNABLE_KEYS`` had no
   ``"strategy_space"`` entry registered here either, for a reason worth recording even
   though it is now moot: its sample was STRUCTURALLY zero (it tracked fires in its own
   separate JSONL store, never in the shared shadow record ``propose_nudge`` reads), and
   separately, ``z``/``min_fold_fraction`` were the pre-registered statistical gate itself,
   not a "where do past winners cluster" feature -- nudging either from past outcomes would
   have been the exact overfitting the gate existed to prevent.

3. **A causal-circularity problem that a bigger sample does not fix either.** The exit-side
   fraction knobs (``long_term_stop_fraction``, ``long_term_take_profit_fraction``) have a
   subtler problem: the realised ``pnl_pct`` of a LOSS row is already shaped by the CURRENT
   stop fraction (that is what cut it there), and a WIN row's ``pnl_pct`` is symmetrically
   capped near the current take-profit fraction (that is what closed it there), so simply
   averaging realised outcomes mostly just measures the existing setting back at itself, not
   a better one -- a genuinely principled answer needs the position's maximum
   favourable/adverse excursion along the way, which this module confirmed (8 Nov 2026) is
   STILL not stored anywhere reachable for the shadow sample these keys would be judged on.
   Two candidate tables were checked and neither closes the gap: ``position_price_snapshot``
   records a per-cycle bid/ask/mark for a position, but only for REAL held lots inside
   ``Engine._run_exits``'s own loop (never for a shadow candidate that was never bought, so
   it cannot cover the point-in-time-gated independent sample :func:`propose_nudge` actually
   counts), and it is deliberately read by nothing today
   (``tests/test_nothing_reads_the_position_price_snapshot.py``) -- wiring a reader here
   would be the bigger, separately-scoped work of lifting that invariant, not a part of
   registering a measured-target function. ``exit_shadow`` tracks a different thing
   entirely: one hypothetical alternative-exit-rule observation per named chart rule per
   bar, keyed on ``rule`` (e.g. ``"TR-DON(10)"``), not on an arbitrary stop/take-profit
   fraction, and it is not joined to ``strategy_outcomes_since_version``'s own window
   either. **So :func:`propose_nudge` honestly returns :class:`Insufficient` with a stated
   reason for these two keys** -- not a placeholder number, not a proxy computed from the
   wrong data. This mirrors ``tbot.shadow_learning.learning.model_proposed_books`` shipping with zero live
   proposals because its sidecar has no credential: real, tested infrastructure that
   currently produces nothing actionable for these two keys, because what they need is not
   ready, is an established, honest pattern in this repository, not a half-built feature.
   :func:`register_measured_target` is how a real method gets added, once the position's own
   excursion along its hold is logged somewhere the independent shadow sample can read it --
   see that function's own docstring for exactly what each key would need.

**``opening_drive_move_threshold`` was the first (8 Nov 2026), and three more keys join it
the same night.** Its own raw decision-time reading -- the actual move percentage that
fired it, ``od_move`` in ``shadow_decision_features`` -- has been captured since the
raw-feature-capture work landed (commit ``488cf785``, 7 Nov).
:func:`_opening_drive_move_threshold_target`, below, reads it: the median absolute move
among this strategy's own independent WINNING trades. Chosen over a more elaborate
separator (e.g. a logistic boundary between winners and losers) because the sample is
still thin -- a median is the simplest statistic that does not pretend more precision than
~20-30 points actually support, and it is stated here as a decision, not a validated
finding: nothing has measured whether a threshold set this way would have changed this
strategy's real expectancy. ``None`` when there are zero winning trades with a readable
``od_move`` -- never a guessed number.

**The four built tonight (8 Nov 2026), all mirroring that exact pattern -- median of one
raw feature among independent WINS, never a fancier separator, stated as a decision rather
than a validated finding:**

* :func:`_macd_rsi_rsi_low_target` -- the median ``mr_rsi`` among ``macd_rsi``'s own
  independent WINNING **CALL** trades (``mr_rsi <= BOUNDS["macd_rsi_rsi_low"][1]``, which
  separates the call side from the put side exactly, from the bound itself, because
  ``BOUNDS["macd_rsi_rsi_low"]`` (10-45) and ``BOUNDS["macd_rsi_rsi_high"]`` (55-90) are
  disjoint with a gap between them and a CALL can only ever fire with ``mr_rsi <= rsi_low``
  -- no ``side`` column exists in ``shadow_decision_features``, and none is needed).
* :func:`_macd_rsi_rsi_high_target` -- the mirror, the median ``mr_rsi`` among independent
  WINNING **PUT** trades (``mr_rsi >= BOUNDS["macd_rsi_rsi_high"][0]``).
* :func:`_macd_rsi_adx_flat_target` -- the median ``mr_adx`` among independent WINNING
  trades, either side (``adx_flat`` is one shared floor, not a per-side threshold).
* :func:`_long_term_target_dte_target` -- the median ``dte`` (``PredictionRow.dte`` itself,
  no feature-table lookup) among ``long_term``'s own independent WINNING trades. Unlike the
  two exit-side fraction knobs in reason 3 above, this one is NOT subject to the
  current-setting-measures-itself circularity: a lot's DTE is fixed at entry, before any
  exit rule ever runs, so a WIN's ``dte`` is not mechanically shaped by
  ``long_term_target_dte`` the way a LOSS's ``pnl_pct`` is shaped by the current stop
  fraction. The contract picker (``paper_trading.compute.long_term``'s own sort) chooses the AVAILABLE
  survivor whose DTE sits closest to the target within ``[long_term_min_dte,
  long_term_max_dte]``, so a WIN's recorded ``dte`` is the nearest the market actually
  offered, not an exact copy of the target itself.

The remaining two keys (``long_term_stop_fraction``, ``long_term_take_profit_fraction``) are
unaffected by tonight's work and still return ``Insufficient`` exactly as before, for the
reasons stated in full above.

**What IS real and fully working today:** the floor gate, the bounds check, the dead zone,
the isolate-never-apply proposal table, and the shadow-tier demotion check
(:func:`demotion_verdict`), which needs none of the missing per-trade feature data -- it
reuses ``tbot.research.strategy.eliminate`` on each strategy's own aggregate win/loss/P&L
record, the exact same verdict Strategy Lab's 27 books already earn.

**The model boundary (CLAUDE.md section 3) applies to this module exactly as it does to
every other proposer.** Nothing here computes a price, a size, or a contract; nothing here
can write to a live settings row (there is no function in this file that does). A
proposal is a row in a new table, read by one dashboard panel and nothing in the real/paper
order path -- enforced structurally, not by convention, by
``tests/test_parameter_tuner_cannot_reach_the_live_desk.py``, mirroring
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py``'s own pattern.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import sqlite3
import statistics
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tbot.learning.shadow import independent_rows
from tbot.learning.tier_promotion import (
    STRATEGY_OF_TUNABLE_KEY,
    STRATEGY_TAGS,
    TUNABLE_KEYS,
    strategy_outcomes_since_version,
    strategy_unfilled_what_if_since_version,
)
from tbot.market_calendar import ET, session_for
from tbot.research.metrics import TradeResult, compute_metrics
from tbot.research.strategy import Verdict, eliminate
from tbot.storage.config_table import BOUNDS
from tbot.storage.db import write_lock
from tbot.storage.run_now_request import latest_request_id, strategy_for_request
from tbot.storage.shadow import PredictionRow, load_decision_features
from tbot.storage.signal_desk_features import load_signal_desk_decision_features

log = logging.getLogger(__name__)

__all__ = [
    "DEAD_ZONE_FRACTION",
    "MIN_TRADES_TO_PROPOSE",
    "NIGHTLY_STATE_FILENAME",
    "STRATEGY_OF_TUNABLE_KEY",
    "TUNABLE_KEYS",
    "Insufficient",
    "Proposal",
    "demotion_verdict",
    "last_nightly_run_date",
    "maybe_run_nightly",
    "proposal_rows",
    "propose_nudge",
    "record_proposal",
    "register_measured_target",
    "run_nightly_proposals",
]

MIN_TRADES_TO_PROPOSE = 20
"""The operator's own chosen floor (7 Nov 2026), not the 30 used everywhere else in this
repository for PROMOTING a result -- this is the floor for *proposing* a nudge to be
shadow-tested, a materially lower-stakes action. See the module docstring for the actual
noise-band numbers that motivated this split."""

DEAD_ZONE_FRACTION = 0.02
"""A nudge smaller than 2% of a key's own allowed range does nothing -- a tuner that fires
on a change too small to matter is worse than one that stays quiet (the same principle
``tbot.learning.calibration.calibrate``'s own fixed 0.01-0.02 dead zone applies, expressed
as a fraction of each key's own range here because these keys do not share one scale --
an RSI level and a DTE target are not comparable in absolute terms)."""

## `TUNABLE_KEYS` and `STRATEGY_OF_TUNABLE_KEY` now live in `tbot.learning.tier_promotion`
## (A4, 8 Nov 2026) -- re-exported above, unchanged in value, so nothing that already reads
## `parameter_tuner.TUNABLE_KEYS` needs to change. See that module's own docstring for why:
## `tbot.storage.config_sync` needs this mapping and must never import `parameter_tuner`
## itself (`tests/test_parameter_tuner_cannot_reach_the_live_desk.py`).


@dataclass(frozen=True, slots=True)
class Proposal:
    """A computed, bounds-clamped nudge -- never applied by this module or any other."""

    strategy: str
    key: str
    current_value: float
    proposed_value: float
    measured_target: float
    independent_n: int


@dataclass(frozen=True, slots=True)
class Insufficient:
    """Why no nudge was proposed, stated rather than silently skipped (CLAUDE.md section
    2: unknown is not zero)."""

    strategy: str
    key: str
    independent_n: int
    reason: str


MeasuredTargetFn = Callable[[sqlite3.Connection, list[PredictionRow]], tuple[float, int] | None]
"""Takes the live connection too, not just the rows: a real method needs to join each row
against its own raw decision-time reading (`shadow_decision_features`, keyed on
`(cycle_at, occ_symbol)`) -- a reading `PredictionRow` itself never carried, by design, since
it only stores what a trade DID, not what it was measured against the moment it fired. The
connection is handed over fresh on every call rather than captured at registration time,
because `register_measured_target` runs once at import, long before any real connection
exists."""

# Registry of per-key measured-target functions. Five of nine registered as of 8 Nov 2026
# -- see the module docstring's "What this module does NOT do yet" section for exactly why
# the other four are not, key by key. A key not in this dict is not a bug to fix by
# guessing; it is an honest statement that no method has been found yet that computes a
# real answer from data this repository actually records (or, for two of the four, that
# the "real answer" the key's own name suggests would be p-hacking a pre-registered
# statistical correction, not a measured target at all -- see reason 2 above).
_MEASURED_TARGET_FNS: dict[str, MeasuredTargetFn] = {}


def register_measured_target(key: str, fn: MeasuredTargetFn) -> None:
    """Register a real ``measured_target`` method for ``key``, once one exists.

    ``fn(conn, independent_rows: list[PredictionRow]) -> (target, n_used) | None`` -- return
    ``None`` when the rows on hand still do not support an answer (e.g. zero losses to measure
    a stop fraction against), never a guessed number. ``n_used`` (INTEGRATION-AUDIT-9NOV, found
    9 Nov 2026) is how many of ``independent_rows`` actually had the feature data this specific
    measurement needs -- NOT the same as ``len(independent_rows)``: `propose_nudge`'s own floor
    check runs on the full independent-trade count before this function is even called, but a
    row missing its `shadow_decision_features` entry (e.g. every row before 7 Nov, or the week
    this table's own insert was silently broken -- see `6a0bf096`) is invisible to the actual
    statistic, so a `Proposal` built from the broader count would overstate its own evidence.
    `propose_nudge` applies the SAME floor to ``n_used`` and reports it, never the broader
    count, as the `Proposal`'s own `independent_n`. Adding one here is the actual next research
    step for each entry-side knob (needs the raw feature reading logged per trade, not just
    the derived ``confidence`` scalar) and each exit-side fraction (needs the position's own
    maximum favourable/adverse excursion along its hold, not just its final realised P&L).
    """
    _MEASURED_TARGET_FNS[key] = fn


def _opening_drive_move_threshold_target(
        conn: sqlite3.Connection, independent_rows_list: list[PredictionRow]) -> float | None:
    """The median absolute move among ``opening_drive``'s own independent WINNING trades.

    Reads each row's own ``od_move`` from ``shadow_decision_features`` (RAW-FEATURE-CAPTURE,
    7 Nov 2026, commit ``488cf785``) -- the actual move away from the official open that fired
    this specific trade, never re-derived from ``PredictionRow`` itself, which does not carry
    it. ``od_move`` is signed (the direction of the move); ``opening_drive_move_threshold`` is
    compared against the *magnitude* of a move (see ``opening_drive.py``'s own "if TSLA has
    moved at least ... from the official open"), so this reads ``abs(od_move)``.

    A LOSS row says nothing about where the threshold should sit -- it is evidence the trade
    lost, not evidence about the move size itself, so only WINS are read. The median, not a
    mean or a fitted boundary, on purpose: at the sample sizes this floor admits (20-30
    independent trades), a median is the simplest statistic that does not claim more precision
    than the data can support -- a decision, not a validated finding; nothing here has measured
    whether moving the threshold this way would have improved this strategy's real expectancy.

    ``None`` -- never a guessed number -- when there are zero winning trades with a readable
    ``od_move`` (a row missing the feature, e.g. recorded before 7 Nov, is skipped, not treated
    as zero).
    """
    features = load_decision_features(conn, signal="opening_drive")
    moves = []
    for row in independent_rows_list:
        if row.resolution != "WIN" or row.cycle_at is None:
            continue
        feature_row = features.get((row.cycle_at.isoformat(), row.occ_symbol))
        if feature_row is None:
            continue
        move = feature_row.get("od_move")
        if move is None:
            continue
        moves.append(abs(move))
    if not moves:
        return None
    return statistics.median(moves), len(moves)


register_measured_target("opening_drive_move_threshold", _opening_drive_move_threshold_target)


def _macd_rsi_rsi_low_target(
        conn: sqlite3.Connection, independent_rows_list: list[PredictionRow]) -> float | None:
    """The median ``mr_rsi`` among ``macd_rsi``'s own independent WINNING **CALL** trades.

    Reads each row's own ``mr_rsi`` from ``shadow_decision_features`` (RAW-FEATURE-CAPTURE,
    7 Nov 2026, commit ``488cf785``) -- the actual RSI(14) reading on the bar that fired this
    specific trade, never re-derived from ``PredictionRow`` itself, which does not carry it.

    ``mr_rsi`` is the one shared feature column for both ``macd_rsi`` thresholds
    (``macd_rsi_rsi_low`` fires a CALL, ``macd_rsi_rsi_high`` fires a PUT -- see
    ``shadow_learning.compute.macd_rsi.evaluate``'s own ``call``/``put`` conditions), and
    ``shadow_decision_features`` has no stored ``side`` column. None is needed: a CALL can
    only ever fire with ``mr_rsi <= profile.rsi_low``, and ``BOUNDS["macd_rsi_rsi_low"]`` caps
    ``rsi_low`` itself at 45, while ``BOUNDS["macd_rsi_rsi_high"]`` floors ``rsi_high`` at 55 --
    the two ranges are disjoint with a gap between them for any configuration the bounds allow.
    So filtering on ``mr_rsi <= BOUNDS["macd_rsi_rsi_low"][1]`` (45) separates every CALL-side
    reading from every PUT-side one exactly, derived from the bound itself rather than a
    hand-picked number.

    A LOSS row says nothing about where the threshold should sit, the same reasoning as
    :func:`_opening_drive_move_threshold_target`: only WINS are read, and the median -- not a
    mean or a fitted boundary -- because at the sample sizes this floor admits (20-30
    independent trades) a median is the simplest statistic that does not claim more precision
    than the data can support. A decision, not a validated finding: nothing here has measured
    whether moving this threshold this way would improve this strategy's real expectancy.

    ``None`` -- never a guessed number -- when there are zero winning CALL trades with a
    readable ``mr_rsi``.
    """
    features = load_decision_features(conn, signal="macd_rsi")
    _, call_ceiling = BOUNDS["macd_rsi_rsi_low"]
    values = []
    for row in independent_rows_list:
        if row.resolution != "WIN" or row.cycle_at is None:
            continue
        feature_row = features.get((row.cycle_at.isoformat(), row.occ_symbol))
        if feature_row is None:
            continue
        rsi = feature_row.get("mr_rsi")
        if rsi is None or rsi > call_ceiling:
            continue
        values.append(rsi)
    if not values:
        return None
    return statistics.median(values), len(values)


register_measured_target("macd_rsi_rsi_low", _macd_rsi_rsi_low_target)


def _macd_rsi_rsi_high_target(
        conn: sqlite3.Connection, independent_rows_list: list[PredictionRow]) -> float | None:
    """The mirror of :func:`_macd_rsi_rsi_low_target`: the median ``mr_rsi`` among
    ``macd_rsi``'s own independent WINNING **PUT** trades.

    A PUT can only ever fire with ``mr_rsi >= profile.rsi_high``, and
    ``BOUNDS["macd_rsi_rsi_high"]`` floors ``rsi_high`` at 55, so filtering on
    ``mr_rsi >= BOUNDS["macd_rsi_rsi_high"][0]`` (55) separates every PUT-side reading from
    every CALL-side one exactly -- see :func:`_macd_rsi_rsi_low_target`'s own docstring for why
    this split needs no stored ``side`` column. Every other reason (WINS only, median not a
    fitted boundary, a decision rather than a validated finding) is identical to that function
    and is not repeated here.

    ``None`` -- never a guessed number -- when there are zero winning PUT trades with a
    readable ``mr_rsi``.
    """
    features = load_decision_features(conn, signal="macd_rsi")
    put_floor, _ = BOUNDS["macd_rsi_rsi_high"]
    values = []
    for row in independent_rows_list:
        if row.resolution != "WIN" or row.cycle_at is None:
            continue
        feature_row = features.get((row.cycle_at.isoformat(), row.occ_symbol))
        if feature_row is None:
            continue
        rsi = feature_row.get("mr_rsi")
        if rsi is None or rsi < put_floor:
            continue
        values.append(rsi)
    if not values:
        return None
    return statistics.median(values), len(values)


register_measured_target("macd_rsi_rsi_high", _macd_rsi_rsi_high_target)


def _macd_rsi_adx_flat_target(
        conn: sqlite3.Connection, independent_rows_list: list[PredictionRow]) -> float | None:
    """The median ``mr_adx`` among ``macd_rsi``'s own independent WINNING trades, either side.

    Reads each row's own ``mr_adx`` from ``shadow_decision_features`` -- the actual ADX(14)
    reading on the bar that fired this specific trade. Unlike ``rsi_low``/``rsi_high``,
    ``adx_flat`` is ONE shared floor for both a CALL and a PUT (a signal of either side is
    ``flat-ignored`` when ``r.adx < profile.adx_flat``, see ``shadow_learning.compute.macd_rsi.evaluate``), so
    no side split is needed or applied here: every winning trade's ``mr_adx`` counts.

    A LOSS row says nothing about where the floor should sit, the same reasoning as every
    other function in this file: only WINS are read, and the median rather than a fitted
    boundary, for the same thin-sample reason. A decision, not a validated finding: nothing
    here has measured whether moving this floor this way would improve this strategy's real
    expectancy.

    ``None`` -- never a guessed number -- when there are zero winning trades with a readable
    ``mr_adx``.
    """
    features = load_decision_features(conn, signal="macd_rsi")
    values = []
    for row in independent_rows_list:
        if row.resolution != "WIN" or row.cycle_at is None:
            continue
        feature_row = features.get((row.cycle_at.isoformat(), row.occ_symbol))
        if feature_row is None:
            continue
        adx = feature_row.get("mr_adx")
        if adx is None:
            continue
        values.append(adx)
    if not values:
        return None
    return statistics.median(values), len(values)


register_measured_target("macd_rsi_adx_flat", _macd_rsi_adx_flat_target)


def _long_term_target_dte_target(
        conn: sqlite3.Connection, independent_rows_list: list[PredictionRow]) -> float | None:
    """The median ``dte`` among ``long_term``'s own independent WINNING trades.

    Unlike every other function in this file, this reads ``PredictionRow.dte`` directly --
    never a ``shadow_decision_features`` lookup -- because a candidate's days-to-expiry has
    always been a plain column on the shared shadow record itself
    (``tbot.storage.shadow.candidate_columns``'s own ``dte=q.dte(asof)``, written for every
    signal, not just ``long_term``), so there is no missing-feature gap to close here the way
    there was for ``opening_drive``/``macd_rsi``. ``conn`` is accepted and unused, only to match
    :data:`MeasuredTargetFn`'s shared signature.

    **Why this one key, and not ``long_term_stop_fraction``/``long_term_take_profit_fraction``,
    escapes the exit-side circularity the module docstring describes (reason 3):** a lot's DTE
    is fixed the instant it is opened, before any exit rule has run, so a WIN's ``dte`` is not
    mechanically shaped by the CURRENT ``long_term_target_dte`` the way a LOSS's ``pnl_pct`` is
    shaped by the current stop fraction (which is what cuts it there). The contract picker
    (``paper_trading.compute.long_term``'s own sort, closest ``dte`` to the target then closest |delta| to
    0.35) chooses whichever AVAILABLE expiry sits nearest the configured target within
    ``[long_term_min_dte, long_term_max_dte]``, so a WIN's recorded ``dte`` is the nearest the
    market actually offered at entry, not an exact copy of the target itself -- informative
    about where winners actually sat, not a tautology.

    A LOSS row says nothing about where the target should sit, the same reasoning as every
    other function in this file: only WINS are read, and the median rather than a fitted
    boundary, for the same thin-sample reason. A decision, not a validated finding: nothing
    here has measured whether moving this target this way would improve this strategy's real
    expectancy (CLAUDE.md section 4's ``long_term`` entry: every real variant tested lost money
    on 21 sessions, below the 30-session floor -- this key's own method does not change that).

    ``None`` -- never a guessed number -- when there are zero winning trades with a readable
    ``dte``.
    """
    values = [row.dte for row in independent_rows_list
              if row.resolution == "WIN" and row.dte is not None]
    if not values:
        return None
    return statistics.median(values), len(values)


register_measured_target("long_term_target_dte", _long_term_target_dte_target)


def _signal_desk_mean_reversion_rsi_low_target(
        conn: sqlite3.Connection, independent_rows_list: list[PredictionRow]) -> float | None:
    """The median ``chart_rsi`` among ``signal_desk``'s own independent WINNING
    ``mean_reversion`` trades whose reading cleared the LOW (oversold) band.

    ``signal_desk`` grades all five sub-signals as one unit (``tier_promotion``'s own "signal_desk
    is one indivisible unit"), so ``independent_rows_list`` -- fed from ``strategy_outcomes_
    since_version(conn, "signal_desk")`` -- holds every sub-signal's rows mixed together, never
    ``mean_reversion``'s alone. Filtered here on ``row.signal == "mean_reversion"`` first, the
    same discipline ``_macd_rsi_rsi_low_target`` needs no equivalent of (``macd_rsi`` has no
    sibling sub-signals sharing its own eligibility count).

    Reads each row's own ``chart_rsi`` from ``signal_desk_decision_features`` (SIGNAL-DESK-
    MAXIMAL-CAPTURE, 13 Nov 2026) -- the actual RSI reading on the bar that fired this specific
    trade -- keyed by ``(cycle_at, signal_name)``, this table's own primary key, never
    ``(cycle_at, occ_symbol)`` as ``shadow_decision_features``'s table is (most ``signal_desk``
    readings never reach a contract at all, so most rows here have no ``occ_symbol`` to key on;
    see that module's own docstring).

    ``mean_reversion`` can only ever fire its LOW band with ``chart_rsi <= rsi_low``, and
    ``BOUNDS["signal_desk_mean_reversion_rsi_low"]`` caps ``rsi_low`` itself at 45 while
    ``BOUNDS["signal_desk_mean_reversion_rsi_high"]`` floors ``rsi_high`` at 55 -- the same
    disjoint-bounds trick :func:`_macd_rsi_rsi_low_target` uses to separate the two sides
    without a stored ``side`` column, reused here rather than re-derived.

    A LOSS row says nothing about where the threshold should sit, and the median -- not a
    fitted boundary -- for the same thin-sample reason every other function in this file gives.
    A decision, not a validated finding: nothing here has measured whether moving this
    threshold this way would improve this signal's real expectancy (this repository's own
    sweep measured ``mean_reversion`` below chance, see ``signal_desk.py``'s module docstring).

    ``None`` -- never a guessed number -- when there are zero winning ``mean_reversion`` trades
    with a readable, in-band ``chart_rsi``.
    """
    features = load_signal_desk_decision_features(conn, signal_name="mean_reversion")
    _, low_ceiling = BOUNDS["signal_desk_mean_reversion_rsi_low"]
    values = []
    for row in independent_rows_list:
        if row.signal != "mean_reversion" or row.resolution != "WIN" or row.cycle_at is None:
            continue
        feature_row = features.get((row.cycle_at.isoformat(), "mean_reversion"))
        if feature_row is None:
            continue
        rsi = feature_row.get("chart_rsi")
        if rsi is None or rsi > low_ceiling:
            continue
        values.append(rsi)
    if not values:
        return None
    return statistics.median(values), len(values)


register_measured_target("signal_desk_mean_reversion_rsi_low",
                         _signal_desk_mean_reversion_rsi_low_target)


def _signal_desk_mean_reversion_rsi_high_target(
        conn: sqlite3.Connection, independent_rows_list: list[PredictionRow]) -> float | None:
    """The mirror of :func:`_signal_desk_mean_reversion_rsi_low_target`: the median
    ``chart_rsi`` among ``signal_desk``'s own independent WINNING ``mean_reversion`` trades
    whose reading cleared the HIGH (overbought) band.

    ``chart_rsi >= BOUNDS["signal_desk_mean_reversion_rsi_high"][0]`` (55) separates every
    HIGH-band reading from every LOW-band one exactly -- see that function's own docstring for
    why this split needs no stored side column, and for why ``row.signal == "mean_reversion"``
    is filtered first (signal_desk's five sub-signals share one eligibility count). Every other
    reason (WINS only, median not a fitted boundary, a decision rather than a validated
    finding) is identical to that function and is not repeated here.

    ``None`` -- never a guessed number -- when there are zero winning trades with a readable,
    in-band ``chart_rsi``.
    """
    features = load_signal_desk_decision_features(conn, signal_name="mean_reversion")
    high_floor, _ = BOUNDS["signal_desk_mean_reversion_rsi_high"]
    values = []
    for row in independent_rows_list:
        if row.signal != "mean_reversion" or row.resolution != "WIN" or row.cycle_at is None:
            continue
        feature_row = features.get((row.cycle_at.isoformat(), "mean_reversion"))
        if feature_row is None:
            continue
        rsi = feature_row.get("chart_rsi")
        if rsi is None or rsi < high_floor:
            continue
        values.append(rsi)
    if not values:
        return None
    return statistics.median(values), len(values)


register_measured_target("signal_desk_mean_reversion_rsi_high",
                         _signal_desk_mean_reversion_rsi_high_target)
"""``signal_desk_macd_cross_floor`` stays unregistered, deliberately: it is a strength-curve
floor in confidence units (0.0-0.70), not a gate threshold in the same units as any raw feature
this repository captures (``chart_macd_histogram`` is in price units) -- there is no principled
conversion from "the median histogram value among winners" to "the floor value" any more than
there is for ``long_term_stop_fraction``/``long_term_take_profit_fraction`` (reason 3 above).
``propose_nudge`` honestly returns :class:`Insufficient` with "no measured-target method is
implemented for this key yet" for it, the same honest-absence pattern as those two keys."""


def _dead_zone_floor(key: str) -> float:
    lo, hi = BOUNDS[key]
    return DEAD_ZONE_FRACTION * (hi - lo)


def _unfilled_clause(conn: sqlite3.Connection, strategy: str) -> str:
    """What the "only N independent trade(s)" reason adds about the what-if rows left out of N
    (LEARN-3; L-5 (a), 21 Nov 2026): empty when none was, and for a strategy that places no order
    from a row; a statement that the order ledger could not be read when it could not (unknown is
    not zero). Never raises: this text must not stop a proposal pass."""
    try:
        unfilled = strategy_unfilled_what_if_since_version(conn, strategy)
    except Exception:           # a cycle never raises; the reason stands without the clause
        log.warning("parameter_tuner: could not count the what-if rows with no filled entry "
                    "order for %s", strategy, exc_info=True)
        return ""
    if unfilled is None:
        return (" (the order ledger could not be read, so no what-if row was shown to have a "
                "filled entry order)")
    if unfilled:
        return (f" ({unfilled} what-if row(s) had no filled entry order and are not counted)")
    return ""


def propose_nudge(conn: sqlite3.Connection, strategy: str, key: str, *,
                  current_value: float) -> Proposal | Insufficient:
    """Propose a bounded nudge to ``key`` for ``strategy``, or say honestly why not.

    Reads ``strategy``'s own independent, point-in-time-gated, non-degraded outcomes since
    its current parameter version began (:func:`tier_promotion.strategy_outcomes_since_version`
    -- the exact cut the promotion gate itself uses, never re-derived). Below
    :data:`MIN_TRADES_TO_PROPOSE`, or with no registered measured-target method for ``key``,
    or with a nudge inside the dead zone: :class:`Insufficient`, with the reason stated.
    Never clamps a missing answer into a guess and never applies anything -- the caller
    decides what, if anything, to do with a returned :class:`Proposal`.

    **The floor is checked twice, on two different counts** (INTEGRATION-AUDIT-9NOV, found
    9 Nov 2026): once on every independent, resolved trade (``n``, below), and again on
    however many of those a registered measured-target function ACTUALLY used
    (``n_used``) -- these differ whenever a trade is missing the raw feature row its own
    statistic needs (e.g. every trade before 7 Nov's raw-feature capture, or the week
    ``shadow_decision_features``'s own insert was silently broken, fixed in ``6a0bf096``).
    Without the second check, a ``Proposal`` could report ``independent_n=24`` while its
    ``measured_target`` was actually computed from one data point -- a real sample size
    reported as a much larger one. ``Proposal.independent_n`` is always ``n_used``, never
    the broader ``n``, once a measured-target function has actually run.
    """
    if strategy not in TUNABLE_KEYS:
        raise ValueError(f"{strategy!r} has no tunable keys registered")
    if key not in TUNABLE_KEYS[strategy]:
        raise ValueError(f"{key!r} is not a whitelisted key for {strategy!r} "
                         f"({TUNABLE_KEYS[strategy]})")

    rows = strategy_outcomes_since_version(conn, strategy)
    graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
    independent = independent_rows(graded)
    n = len(independent)

    if n < MIN_TRADES_TO_PROPOSE:
        return Insufficient(strategy, key, n,
                            f"only {n} independent trade(s); needs {MIN_TRADES_TO_PROPOSE}"
                            + _unfilled_clause(conn, strategy))

    fn = _MEASURED_TARGET_FNS.get(key)
    if fn is None:
        return Insufficient(strategy, key, n,
                            "no measured-target method is implemented for this key yet -- "
                            "see parameter_tuner's module docstring for what data it needs")

    measured = fn(conn, independent)
    if measured is None:
        return Insufficient(strategy, key, n,
                            "the measured-target method found nothing to measure in "
                            "this sample (e.g. no losses to measure a stop against)")
    target, n_used = measured
    if n_used < MIN_TRADES_TO_PROPOSE:
        return Insufficient(
            strategy, key, n_used,
            f"only {n_used} of {n} independent trade(s) had the feature data this "
            f"measurement needs; needs {MIN_TRADES_TO_PROPOSE}")

    lo, hi = BOUNDS[key]
    nudged = current_value + (target - current_value) / 3.0
    nudged = max(lo, min(hi, nudged))

    if abs(nudged - current_value) < _dead_zone_floor(key):
        return Insufficient(strategy, key, n_used,
                            f"the nudge ({nudged - current_value:+.4f}) is smaller than "
                            f"the dead zone ({_dead_zone_floor(key):.4f}); not proposing "
                            f"a change too small to matter")

    return Proposal(strategy=strategy, key=key, current_value=current_value,
                    proposed_value=nudged, measured_target=target, independent_n=n_used)


def record_proposal(conn: sqlite3.Connection, outcome: Proposal | Insufficient, *,
                     now: dt.datetime, source: str = "measured") -> None:
    """Write ``outcome`` to ``strategy_parameter_proposal``, idempotent on (strategy, key).

    A resubmission REPLACES the row (``ON CONFLICT ... DO UPDATE``), the same reason
    ``model_proposed_books.record_proposal`` does -- a later cycle's answer must land, never
    pile up beside a stale one. Never applies anything; this is the full extent of what this
    module writes anywhere.

    ``source`` (MODEL-SOURCED-NUDGE, 9 Nov 2026) is ``'measured'`` by default -- this
    function's own caller, :func:`run_nightly_proposals`, never passes anything else.
    ``tbot.learning.model_proposed_nudges`` is the one other caller, passing ``'model'`` for
    a nudge it validated: it calls THIS function rather than writing its own row, so a
    model-sourced proposal lands in the identical shape a measured one does and flows through
    candidate testing and shadow auto-promotion completely unchanged. Not validated here --
    the caller is trusted to pass one of the two values the column's own comment states.

    **A rejection never overwrites a still-live proposed row** (INTEGRATION-AUDIT-9NOV, found
    9 Nov 2026): `run_nightly_proposals` calls this unconditionally for every tunable key
    every night, regardless of source. Without this guard, the measured pass's own
    `Insufficient` for a key with no measured-target method -- exactly the keys a model
    nudge exists to help with -- would silently erase a model-sourced proposal the SAME
    night, before candidate testing or shadow auto-promotion ever sees it: the whole point
    of a model-sourced nudge would then be unreachable by construction. A new, concrete
    `Proposal` still replaces an existing one unconditionally (a newer real answer outranks
    an older one, whatever either one's source), matching this function's documented
    "a later cycle's answer must land" contract -- only a *rejection* is held back, and only
    when something proposed is already standing.

    Also appends to `strategy_parameter_proposal_history` (RUN-NOW-TRIGGER, 15 Nov 2026) --
    but only when the computed `(status, proposed_value)` actually differs from the most
    recent existing history row for this `(strategy, key)`, mirroring the council's own
    `matches_reviewed_proposal` dedup idiom. The live table above still only ever holds the
    one current row; this is a separate, append-only record so a recommendation superseded by
    a different one before anyone acts on it is never silently lost -- harmless at once-a-day
    cadence, a real gap once the pipeline can run on demand several times a day.
    """
    if now.tzinfo is None:
        raise ValueError("record_proposal: now must be tz-aware")
    recorded_at = dt.datetime.now(dt.UTC).isoformat()
    proposed_at = now.astimezone(dt.UTC).isoformat()
    if isinstance(outcome, Proposal):
        status, proposed_value, measured_target, reason = (
            "proposed", outcome.proposed_value, outcome.measured_target, None)
        strategy, key, current_value, n = (
            outcome.strategy, outcome.key, outcome.current_value, outcome.independent_n)
    else:
        status, proposed_value, measured_target = "insufficient", None, None
        reason = outcome.reason
        strategy, key, n = outcome.strategy, outcome.key, outcome.independent_n
        current_value = None
    with write_lock():
        if status == "insufficient":
            existing = conn.execute(
                "SELECT status FROM strategy_parameter_proposal WHERE strategy = ? "
                "AND key = ?", (strategy, key)).fetchone()
            if existing is not None and existing["status"] == "proposed":
                log.debug(
                    "record_proposal: %s.%s already has a proposed row; not overwriting "
                    "it with this cycle's insufficient result (%s)", strategy, key, reason)
                return
        conn.execute(
            "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
            "proposed_value, measured_target, independent_n, status, reason, "
            "proposed_at, recorded_at, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(strategy, key) DO UPDATE SET "
            "current_value=excluded.current_value, proposed_value=excluded.proposed_value, "
            "measured_target=excluded.measured_target, independent_n=excluded.independent_n, "
            "status=excluded.status, reason=excluded.reason, "
            "proposed_at=excluded.proposed_at, recorded_at=excluded.recorded_at, "
            "source=excluded.source",
            (strategy, key, current_value, proposed_value, measured_target, n,
             status, reason, proposed_at, recorded_at, source))
        last = conn.execute(
            "SELECT status, proposed_value FROM strategy_parameter_proposal_history "
            "WHERE strategy = ? AND key = ? ORDER BY id DESC LIMIT 1",
            (strategy, key)).fetchone()
        changed = last is None or (last["status"], last["proposed_value"]) != (
            status, proposed_value)
        if changed:
            conn.execute(
                "INSERT INTO strategy_parameter_proposal_history (strategy, key, "
                "current_value, proposed_value, measured_target, independent_n, status, "
                "reason, proposed_at, recorded_at, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (strategy, key, current_value, proposed_value, measured_target, n,
                 status, reason, proposed_at, recorded_at, source))
        conn.commit()


def proposal_history_for(conn: sqlite3.Connection, strategy: str, key: str, *,
                         limit: int = 6) -> list[sqlite3.Row]:
    """Every value `strategy_parameter_proposal` has held for `(strategy, key)`, newest
    first, capped at `limit` -- read by `GET /api/parameter_proposals` so a human reviewing
    a proposal on the dashboard sees the trend alongside it. The sidecar's own full-context
    council prompt (Part C) reads the SAME table through its own independent door
    (`tbot.llm.proposal_history_inputs.ProposalHistoryDoor`), never through this function --
    `tbot.llm` may not import `tbot.learning` at all. Never read by anything that acts on a
    trade or a setting."""
    return conn.execute(
        "SELECT * FROM strategy_parameter_proposal_history WHERE strategy = ? AND key = ? "
        "ORDER BY id DESC LIMIT ?", (strategy, key, limit)).fetchall()


def proposal_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every stored proposal, proposed and insufficient alike -- nothing hidden."""
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT * FROM strategy_parameter_proposal ORDER BY recorded_at DESC").fetchall()


def _to_trade_results(rows: list[PredictionRow]) -> list[TradeResult]:
    """Independent, resolved rows as ``TradeResult``s for ``compute_metrics``.

    Only ``pnl_dollars`` is real here; ``gross_pnl`` is set equal to it (friction/fees are
    not broken out on a graded ``PredictionRow``) -- stated plainly because
    :func:`eliminate` itself never reads ``gross_pnl``, only ``expectancy``/
    ``profit_factor``/``max_drawdown``/``expectancy_ci``, so nothing this function is used
    for is affected by that gap. Provenance is reported as "M" (modelled) throughout --
    the conservative, weakest-tier reading (CLAUDE.md section 5: provenance travels with
    every result) rather than overstating a shadow fire as a recorded, real-money fill.
    """
    return [
        TradeResult(pnl=r.pnl_dollars, gross_pnl=r.pnl_dollars, friction=0.0, fees=0.0,
                   held_s=(r.hold_hours or 0.0) * 3600.0, provenance="M")
        for r in rows if r.pnl_dollars is not None
    ]


def demotion_verdict(conn: sqlite3.Connection, strategy: str) -> tuple[Verdict, list[str], int]:
    """Is ``strategy``'s own shadow record, measured honestly, a clear loser?

    Reuses ``tbot.research.strategy.eliminate`` -- the exact verdict Strategy Lab's own 27
    books already earn -- on this strategy's independent, point-in-time-gated outcomes.
    Purely informational for a shadow-tier strategy: returning ``Verdict.ELIMINATE`` changes
    nothing by itself, it only surfaces what the evidence already says, the same honesty
    Strategy Lab's leaderboard already applies. An insufficient sample is always
    ``Verdict.REVIEW``, never treated as a strike against a strategy that simply has not
    traded enough yet (``eliminate``'s own stated principle).

    **One stated assumption:** ``compute_metrics``'s ``max_drawdown`` (which feeds
    ``eliminate``'s own 35% drawdown limit) is computed against its own default
    ``starting_equity=2000.0`` -- a live shadow strategy has no dedicated capital pool the
    way a Lab book does (``spec.capital``), so there is no more-principled base to pass
    here; 2000.0 happens to match this bot's own typical float, not an arbitrary number,
    but it is still a stated choice, not a measured fact about the strategy itself.
    """
    if strategy not in STRATEGY_TAGS:
        raise ValueError(f"{strategy!r} is not a known strategy ({sorted(STRATEGY_TAGS)})")
    rows = strategy_outcomes_since_version(conn, strategy)
    graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
    independent = independent_rows(graded)
    metrics = compute_metrics(_to_trade_results(independent))
    verdict, reasons = eliminate(metrics)
    return verdict, reasons, len(independent)


# --------------------------------------------------------- TRADE-LEARNING-LOOP Phase 3
# A scheduled caller for propose_nudge/record_proposal (7 Nov 2026's "not yet built"
# list, in this module's own docstring). Everything below is still "propose, never
# apply": it decides WHEN to call the two functions above, never what they compute, and
# writes nothing this module did not already write. Jev as a second, non-blocking opinion
# on a computed nudge is the other half of Phase 3 and is NOT built here -- there is no
# sidecar credential on this host to call it with (the same gap `model_proposed_books`
# already ships around), so adding a call site for it now would be wiring without
# anything on the other end. When that credential exists, the right seam
# is inside `run_nightly_proposals`, after a `Proposal` is computed and before
# `record_proposal` writes it -- Jev would see the computed nudge and could only ever
# narrow or flag it, never originate the number.

NIGHTLY_STATE_FILENAME = "parameter_tuner_nightly.json"
"""Lives beside `opening_drive.json` in `config['data_dir']` -- same directory, same
one-file-per-feature convention, not merged into that file (a different feature's state
has no reason to share a name with the drive's own fire log)."""


def _nightly_state_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / NIGHTLY_STATE_FILENAME


_NO_DATA_DIR_SAID: set[str] = set()
"""Modules that have already said, in this process, that the configuration has no ``data_dir``. The gate is called every
cycle and a standing fault must not write a line a minute. Tests replace it with a fresh set."""


def _configured_data_dir(config: dict) -> str | os.PathLike[str] | None:
    """The configured data folder, or ``None`` when the configuration has none (DATA-DIR, 21 Nov 2026).

    There is NO fallback to a default folder. ``config.get("data_dir") or Path.home() / ".trading-bot"`` stood here, and a
    configuration with no ``data_dir`` (a test, a probe) wrote the once-a-day marker into the LIVE data folder (join note
    N5 of W2-RECORDS: a file appeared in ``~/.trading-bot/`` at 14:29 ET on 21 Nov). With none, the pass is not run, nothing
    is read or written, and ONE error per process says so. A built bot always has the key: ``load_config`` derives its ledger
    path from it.
    """
    data_dir = config.get("data_dir")
    if isinstance(data_dir, (str, os.PathLike)) and str(data_dir):
        return data_dir
    if "parameter_tuner" not in _NO_DATA_DIR_SAID:
        _NO_DATA_DIR_SAID.add("parameter_tuner")
        log.error("parameter_tuner: the configuration has no data_dir; the nightly pass is not run and nothing is written "
                  "(there is no fallback to a default folder: the marker follows the configured data directory only)")
    return None


def last_consumed_run_now_id(data_dir: str | Path) -> int | None:
    """The highest ``run_now_request.id`` this gate has already acted on, or ``None``
    (RUN-NOW-TRIGGER, 15 Nov 2026) -- read from the same nightly-state file
    ``last_nightly_run_date`` reads, fail-open on anything unreadable for the identical
    reason that function already states: a duplicate run here is harmless."""
    path = _nightly_state_path(data_dir)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
        value = raw.get("last_run_now_request_id")
        return None if value is None else int(value)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("parameter-tuner nightly state at %s unreadable (%s); "
                   "treating no run-now request as consumed", path, exc)
        return None


def last_nightly_run_date(data_dir: str | Path) -> dt.date | None:
    """The trading date the nightly pass last completed on, or ``None``.

    ``None`` for an absent OR an unreadable file -- unlike `opening_drive`'s `FiredLog`,
    which fails closed (unreadable means "held off for the day") because a duplicate
    *trade* is the risk there. Here a duplicate run is harmless: `record_proposal` is
    idempotent on `(strategy, key)`, so failing open (treat unreadable as "not yet run
    today") costs at most one redundant pass, never a double-counted trade.
    """
    path = _nightly_state_path(data_dir)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
        stamped = raw["last_run_date"]
        if stamped is None:
            return None             # written on purpose: no pass has stamped a day (G11)
        return dt.date.fromisoformat(stamped)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("parameter-tuner nightly state at %s unreadable (%s); "
                   "treating as not yet run today", path, exc)
        return None


def _mark_nightly_run(data_dir: str | Path, day: dt.date | None, *,
                      run_now_request_id: int | None = None) -> None:
    """Atomic write: a temp file in the same directory, then a rename (the same
    durability `opening_drive`'s own `FiredLog.save` and the other nightly runner's
    own digest writer both use).

    ``run_now_request_id`` (RUN-NOW-TRIGGER, 15 Nov 2026) is the id the bypass path in
    :func:`maybe_run_nightly` just consumed, or ``None`` on an ordinary nightly run. A
    ``None`` here does NOT reset the stored cursor to ``None`` -- the EXISTING cursor is
    read and carried forward, so an ordinary pass immediately after a bypassed one cannot
    un-consume the id the bypass just recorded (which would otherwise let a stale,
    already-acted-on request be treated as pending again the next time this file is read).

    ``day`` ``None`` (G11, 17 Nov 2026) means "do not stamp a day": the stored
    ``last_run_date`` is carried forward as it was, and only the cursor moves. A bypass pass
    that runs BEFORE that session's close passes ``None``, so the after-close pass, the one
    that sees the whole session, still runs the same day. Stamping today there made that
    pass read as already done (found live on 16 Nov 2026: a click at 10:57 ET).
    """
    path = _nightly_state_path(data_dir)
    if run_now_request_id is None:
        run_now_request_id = last_consumed_run_now_id(data_dir)
    if day is None:
        kept = last_nightly_run_date(data_dir)
        stamped = None if kept is None else kept.isoformat()
    else:
        stamped = day.isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump({"last_run_date": stamped,
                      "last_run_now_request_id": run_now_request_id}, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def run_nightly_proposals(conn: sqlite3.Connection, config: dict, *,
                          now: dt.datetime,
                          strategy: str | None = None) -> list[Proposal | Insufficient]:
    """Call :func:`propose_nudge` then :func:`record_proposal` for every whitelisted
    ``(strategy, key)`` pair in :data:`TUNABLE_KEYS`, unconditionally.

    ``current_value`` for each key is read from ``config`` -- the same settings-table-
    aware, merged configuration every other reader of a tunable key already uses, never
    re-derived. Does not decide WHETHER to run; see :func:`maybe_run_nightly` for the
    once-a-day gate. A key whose value is missing or not a number is recorded as
    :class:`Insufficient` with that reason, the same as any other refusal this module
    makes -- never skipped silently.

    ``strategy`` (RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov 2026), when given, narrows the loop
    to just that one strategy's own keys -- the scoped on-demand click's own effect, never
    the ordinary nightly pass's, which always passes ``None`` here and covers every
    strategy exactly as before this parameter existed. An unknown strategy name iterates
    zero keys (an empty list, never an error) -- the API route is what validates the name
    is real; this function trusts its caller the same way it always has.
    """
    outcomes: list[Proposal | Insufficient] = []
    items = TUNABLE_KEYS.items() if strategy is None else (
        (s, keys) for s, keys in TUNABLE_KEYS.items() if s == strategy)
    for strategy_name, keys in items:
        for key in keys:
            raw = config.get(key)
            try:
                current_value = float(raw)
            except (TypeError, ValueError):
                outcome = Insufficient(strategy_name, key, 0,
                                       f"current value {raw!r} for {key!r} is not a number")
            else:
                outcome = propose_nudge(conn, strategy_name, key, current_value=current_value)
            record_proposal(conn, outcome, now=now)
            outcomes.append(outcome)
    return outcomes


def maybe_run_nightly(conn: sqlite3.Connection, config: dict, *,
                      now: dt.datetime) -> list[Proposal | Insufficient] | None:
    """Run :func:`run_nightly_proposals` at most once per trading day, after that day's
    session has closed. Returns the outcomes on a run, ``None`` otherwise -- including on
    a non-trading day (weekend, holiday) or before today's close, which are not failures,
    just not yet time.

    Called every cycle, the same way `opening_drive`'s own daily state is checked every
    cycle rather than on a separate timer: the cheapest correct design is "ask on every
    tick, do nothing most of them," not a second scheduler this bot would need to keep
    alive across a restart.

    **On-demand bypass (RUN-NOW-TRIGGER, 15 Nov 2026).** A pending, not-yet-consumed
    ``run_now_request`` lets this gate's "wait for the close" and "already ran today"
    checks be bypassed for exactly one pass -- it never bypasses "is this a trading day
    at all" (a click on a weekend simply stays pending until the next real trading day),
    and it never touches :func:`propose_nudge`'s own 20-trade floor, which this function
    calls exactly the same way either way. ``config["run_now_trigger_enabled"]`` (default
    ``True``) is the kill switch; a prod profile pins this to ``False`` elsewhere.

    **A bypass before the close does not use up the day (G11, 17 Nov 2026).** It records the
    consumed request id and leaves ``last_run_date`` as it was, so the ordinary after-close
    pass, the one that sees the whole session's outcomes, still runs that day. Only an
    unscoped bypass at or after the close, and every ordinary pass, stamp the date as today:
    a bypass that named one strategy never does, because it covered that strategy only.
    """
    if now.tzinfo is None:
        raise ValueError("maybe_run_nightly: now must be timezone-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return None
    data_dir = _configured_data_dir(config)
    if data_dir is None:
        return None
    pending_id = (latest_request_id(conn)
                 if config.get("run_now_trigger_enabled", True) else None)
    run_now_pending = (pending_id is not None
                       and pending_id != last_consumed_run_now_id(data_dir))
    if not run_now_pending:
        if now < session.close:
            return None
        if last_nightly_run_date(data_dir) == local.date():
            return None
    scope = strategy_for_request(conn, pending_id) if run_now_pending else None
    outcomes = run_nightly_proposals(conn, config, now=now, strategy=scope)
    # G11 (17 Nov 2026): a bypass pass before this session's close records the consumed id
    # but does NOT stamp the day, so the after-close pass still runs. A pass that NAMED one
    # strategy never stamps the day either, even after the close (G11 review F1): it covered
    # one strategy only, and the bot's first cycle after the close can come after the click
    # (or the bot was down at the close). An ordinary pass, and an unscoped bypass at or after
    # the close, cover every strategy, so they stamp today.
    stamp = None if (now < session.close or scope is not None) else local.date()
    _mark_nightly_run(data_dir, stamp, run_now_request_id=pending_id)
    return outcomes
