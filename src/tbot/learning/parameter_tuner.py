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
needs data this repository does not currently record, for two DIFFERENT reasons that
audit 2026-11-07 section 3.6 found this docstring conflating. The entry-side knobs
(``macd_rsi_rsi_low``/``_high``, ``macd_rsi_adx_flat``, ``opening_drive_move_threshold``)
would need the RAW feature value at the moment each trade fired (the actual RSI reading,
the actual ADX reading, the actual move percentage) -- ``tbot.storage.shadow.
PredictionRow`` stores only a derived ``confidence`` scalar, never the raw reading itself.
That is a missing-feature gap: those strategies already have real, resolved rows in
the shadow record; they are just missing one column of it, which the raw-feature-
capture work closes incrementally, strategy by strategy. ``strategy_space_bound_z`` is
not the same kind of gap: ``strategy_space`` tracks its fires in its own separate store
(``tbot.strategy_space``) and has never written a single row to the shadow record --
its sample is STRUCTURALLY zero, not merely small, and will stay zero after raw-feature
capture ships, because that work only adds columns to rows this strategy never writes in
the first place. The exit-side fraction knobs (``long_term_stop_fraction``,
``long_term_take_profit_fraction``) have a subtler problem: the realised ``pnl_pct`` of a
LOSS row is already shaped by the CURRENT stop fraction (that is what cut it there), so
simply averaging realised losses mostly just measures the existing setting back at itself,
not a better one -- a genuinely principled answer needs the position's maximum favourable/
adverse excursion along the way, which is not stored either. **So :func:`propose_nudge`
honestly returns :class:`Insufficient` with a stated reason for eight of the nine
whitelisted keys today** -- not a placeholder number, not a proxy computed from the wrong
data. This mirrors ``tbot.learning.model_proposed_books`` shipping with zero live proposals
because its sidecar has no credential: real, tested infrastructure that currently produces
nothing actionable for most of its keys, because what they need is not ready, is an
established, honest pattern in this repository, not a half-built feature.
:func:`register_measured_target` is how a real method gets added, per key, once the data it
needs is logged -- see that function's own docstring for exactly what each key would need.

**``opening_drive_move_threshold`` is the one exception (8 Nov 2026).** Its own raw
decision-time reading -- the actual move percentage that fired it, ``od_move`` in
``shadow_decision_features`` -- has been captured since the raw-feature-capture work
landed (commit ``488cf785``, 7 Nov). :func:`_opening_drive_move_threshold_target`, below,
reads it: the median absolute move among this strategy's own independent WINNING trades.
Chosen over a more elaborate separator (e.g. a logistic boundary between winners and
losers) because the sample is still thin -- a median is the simplest statistic that does
not pretend more precision than ~20-30 points actually support, and it is stated here as a
decision, not a validated finding: nothing has measured whether a threshold set this way
would have changed this strategy's real expectancy. ``None`` when there are zero winning
trades with a readable ``od_move`` -- never a guessed number. The other eight keys are
unaffected and still return ``Insufficient`` exactly as before.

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
)
from tbot.market_calendar import ET, session_for
from tbot.research.metrics import TradeResult, compute_metrics
from tbot.research.strategy import Verdict, eliminate
from tbot.storage.config_table import BOUNDS
from tbot.storage.db import write_lock
from tbot.storage.shadow import PredictionRow, load_decision_features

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


MeasuredTargetFn = Callable[[sqlite3.Connection, list[PredictionRow]], float | None]
"""Takes the live connection too, not just the rows: a real method needs to join each row
against its own raw decision-time reading (`shadow_decision_features`, keyed on
`(cycle_at, occ_symbol)`) -- a reading `PredictionRow` itself never carried, by design, since
it only stores what a trade DID, not what it was measured against the moment it fired. The
connection is handed over fresh on every call rather than captured at registration time,
because `register_measured_target` runs once at import, long before any real connection
exists."""

# Registry of per-key measured-target functions. Empty today -- see the module docstring's
# "What this module does NOT do yet" section for exactly why, key by key. A key not in this
# dict is not a bug to fix by guessing; it is an honest statement that no method has been
# found yet that computes a real answer from data this repository actually records.
_MEASURED_TARGET_FNS: dict[str, MeasuredTargetFn] = {}


def register_measured_target(key: str, fn: MeasuredTargetFn) -> None:
    """Register a real ``measured_target`` method for ``key``, once one exists.

    ``fn(conn, independent_rows: list[PredictionRow]) -> float | None`` -- return ``None``
    when the rows on hand still do not support an answer (e.g. zero losses to measure a stop
    fraction against), never a guessed number. Adding one here is the actual next research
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
    return statistics.median(moves)


register_measured_target("opening_drive_move_threshold", _opening_drive_move_threshold_target)


def _dead_zone_floor(key: str) -> float:
    lo, hi = BOUNDS[key]
    return DEAD_ZONE_FRACTION * (hi - lo)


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
                            f"only {n} independent trade(s); needs {MIN_TRADES_TO_PROPOSE}")

    fn = _MEASURED_TARGET_FNS.get(key)
    if fn is None:
        return Insufficient(strategy, key, n,
                            "no measured-target method is implemented for this key yet -- "
                            "see parameter_tuner's module docstring for what data it needs")

    target = fn(conn, independent)
    if target is None:
        return Insufficient(strategy, key, n,
                            "the measured-target method found nothing to measure in "
                            "this sample (e.g. no losses to measure a stop against)")

    lo, hi = BOUNDS[key]
    nudged = current_value + (target - current_value) / 3.0
    nudged = max(lo, min(hi, nudged))

    if abs(nudged - current_value) < _dead_zone_floor(key):
        return Insufficient(strategy, key, n,
                            f"the nudge ({nudged - current_value:+.4f}) is smaller than "
                            f"the dead zone ({_dead_zone_floor(key):.4f}); not proposing "
                            f"a change too small to matter")

    return Proposal(strategy=strategy, key=key, current_value=current_value,
                    proposed_value=nudged, measured_target=target, independent_n=n)


def record_proposal(conn: sqlite3.Connection, outcome: Proposal | Insufficient, *,
                     now: dt.datetime) -> None:
    """Write ``outcome`` to ``strategy_parameter_proposal``, idempotent on (strategy, key).

    A resubmission REPLACES the row (``ON CONFLICT ... DO UPDATE``), the same reason
    ``model_proposed_books.record_proposal`` does -- a later cycle's answer must land, never
    pile up beside a stale one. Never applies anything; this is the full extent of what this
    module writes anywhere.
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
        conn.execute(
            "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
            "proposed_value, measured_target, independent_n, status, reason, "
            "proposed_at, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(strategy, key) DO UPDATE SET "
            "current_value=excluded.current_value, proposed_value=excluded.proposed_value, "
            "measured_target=excluded.measured_target, independent_n=excluded.independent_n, "
            "status=excluded.status, reason=excluded.reason, "
            "proposed_at=excluded.proposed_at, recorded_at=excluded.recorded_at",
            (strategy, key, current_value, proposed_value, measured_target, n,
             status, reason, proposed_at, recorded_at))
        conn.commit()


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
# and `strategy_space` already ship around), so adding a call site for it now would be
# wiring without anything on the other end. When that credential exists, the right seam
# is inside `run_nightly_proposals`, after a `Proposal` is computed and before
# `record_proposal` writes it -- Jev would see the computed nudge and could only ever
# narrow or flag it, never originate the number.

NIGHTLY_STATE_FILENAME = "parameter_tuner_nightly.json"
"""Lives beside `opening_drive.json` in `config['data_dir']` -- same directory, same
one-file-per-feature convention, not merged into that file (a different feature's state
has no reason to share a name with the drive's own fire log)."""


def _nightly_state_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / NIGHTLY_STATE_FILENAME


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
        return dt.date.fromisoformat(raw["last_run_date"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("parameter-tuner nightly state at %s unreadable (%s); "
                   "treating as not yet run today", path, exc)
        return None


def _mark_nightly_run(data_dir: str | Path, day: dt.date) -> None:
    """Atomic write: a temp file in the same directory, then a rename (the same
    durability `opening_drive`'s own `FiredLog.save` and the other nightly runner's
    own digest writer both use)."""
    path = _nightly_state_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump({"last_run_date": day.isoformat()}, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def run_nightly_proposals(conn: sqlite3.Connection, config: dict, *,
                          now: dt.datetime) -> list[Proposal | Insufficient]:
    """Call :func:`propose_nudge` then :func:`record_proposal` for every whitelisted
    ``(strategy, key)`` pair in :data:`TUNABLE_KEYS`, unconditionally.

    ``current_value`` for each key is read from ``config`` -- the same settings-table-
    aware, merged configuration every other reader of a tunable key already uses, never
    re-derived. Does not decide WHETHER to run; see :func:`maybe_run_nightly` for the
    once-a-day gate. A key whose value is missing or not a number is recorded as
    :class:`Insufficient` with that reason, the same as any other refusal this module
    makes -- never skipped silently.
    """
    outcomes: list[Proposal | Insufficient] = []
    for strategy, keys in TUNABLE_KEYS.items():
        for key in keys:
            raw = config.get(key)
            try:
                current_value = float(raw)
            except (TypeError, ValueError):
                outcome = Insufficient(strategy, key, 0,
                                       f"current value {raw!r} for {key!r} is not a number")
            else:
                outcome = propose_nudge(conn, strategy, key, current_value=current_value)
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
    """
    if now.tzinfo is None:
        raise ValueError("maybe_run_nightly: now must be timezone-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None or now < session.close:
        return None
    data_dir = config.get("data_dir") or str(Path.home() / ".trading-bot")
    if last_nightly_run_date(data_dir) == local.date():
        return None
    outcomes = run_nightly_proposals(conn, config, now=now)
    _mark_nightly_run(data_dir, local.date())
    return outcomes
