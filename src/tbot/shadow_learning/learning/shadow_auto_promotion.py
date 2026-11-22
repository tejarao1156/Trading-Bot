"""Shadow-only auto-promotion -- the ONE mechanism in this codebase that may write a live
settings row with no human approval step (CLAUDE.md section 5, SHADOW-AUTO-PROMOTE, 9 Nov
2026, paper account only).

The operator, asked whether shadow auto-promotion should wait for the originally-designed
20-trade floor or react faster: "we can do the end of the day for shadow for now. So
whatever trade it has done, you can do it so that it can improve on it. Don't wait on
20-30 trades for now." Offered a structured choice ("no floor at all" / "a low floor like
5" / "keep the original 20"), he chose **"Low floor, e.g. 5 trades."** Scope confirmed
explicitly: shadow only, end-of-day cadence (never real-time, never per-trade), and paper
trading's own promotion (``long_term``, which places real paper orders) stays a human
pop-up regardless of trade count -- a separate, not-yet-built backlog item this module
never touches.

**What this module does.** Once a trading day, after that day's shadow/learning pipeline
has already run (:mod:`tbot.learning.parameter_tuner`'s own nightly proposal pass, then
:mod:`tbot.learning.parameter_candidates`'s own live, every-cycle test of each proposal),
this module looks at every currently ``status='proposed'`` row for the three SHADOW-ONLY
strategies and, when that EXACT proposed value has been tested as a candidate and cleared
:data:`MIN_INDEPENDENT_TRADES` (5) independent trades with a genuinely positive verdict, it
writes the new value to the real settings table -- the same validated, one-transaction,
read-back-and-verified path ``python -m tbot.storage.config_sync --set`` itself uses
(:func:`tbot.storage.config_sync.apply_tuned_row`), never a second, divergent write path --
bumps the strategy's own parameter version (the same A4 fix, 8 Nov 2026, every *human*
promotion through ``config_sync --set`` already gets, so this mechanism cannot reintroduce
the exact "promoting a tuned parameter never reset the learning window" defect CLAUDE.md's
working-practice section names), and logs the change loudly. It is never silent: a switch
that is not applied is reasoned about and skipped for a stated reason, and a switch that IS
applied is a ``log.warning`` line plus a permanent row in
``strategy_parameter_auto_promotion``, read by ``GET /api/shadow_auto_promotions`` and the
dashboard panel of the same name.

**The floor is 5, not this bot's usual 30, and not the original plan's 20 -- a dated,
explicit operator decision, stated plainly rather than dressed up as a finding.** Five
independent trades is genuinely noisy evidence: CLAUDE.md section 5's own TRADE-LEARNING-LOOP
entry computes that even at 20 trades a true coin-flip strategy's observed win rate can land
anywhere across roughly a 22-point band purely by luck, and at 10 that band widens to about
31 points -- 5 is noisier still. **Nothing here claims this floor is validated; it is the
operator's own choice, made once, dated, and reversible by one settings row (see
"Rollback" below).** The verdict itself is not a new statistical test invented for this
occasion: it is the EXACT ``independent_rows`` -> ``compute_metrics`` -> ``eliminate``
pipeline :func:`tbot.learning.tier_promotion.demotion_verdict` and
:func:`tbot.learning.parameter_candidates.candidate_verdict` already use for "is this a
clear loser, or not enough evidence yet" -- called here with ``min_sample=5`` instead of
their own 30, never a bespoke definition of "positive."

**Why this module does not simply import and call ``parameter_candidates.candidate_verdict``
itself, even though that function already exists and already does the right thing at a
different floor.** ``tbot.learning.parameter_candidates`` imports
``tbot.paper_trading.compute.long_term`` directly, at module level, to build long_term's own counterfactual
candidate fire -- so importing that module at all, for ANY reason, pulls ``tbot.compute.
long_term`` into this module's transitive import closure. That is precisely the property
this module must never have (see "The long_term exclusion" below): a module that can write a
live settings row must not be able to reach, even by one import hop it never actually calls,
the one strategy whose own promotion is explicitly NOT this mechanism's to make. So this
module reads ``strategy_parameter_candidate`` directly with the SAME query
``parameter_candidates._resolved_candidate_rows`` uses, and re-runs the SAME grading
primitives (:func:`tbot.learning.shadow.independent_rows`,
:func:`tbot.research.metrics.compute_metrics`, :func:`tbot.research.strategy.eliminate`)
``candidate_verdict`` itself is built from -- confirmed, by reading each one's own imports,
to be clean of ``tbot.paper_trading.compute.long_term`` (and of the live/paper order path generally):
:mod:`tbot.learning.shadow`, :mod:`tbot.learning.tier_promotion`,
:mod:`tbot.learning.parameter_tuner`, :mod:`tbot.research.metrics`,
:mod:`tbot.research.strategy` and :mod:`tbot.storage.config_sync` all reach no module under
``tbot.paper_trading.compute.long_term``, ``tbot.paper_trading.risk.long_term_exits``, ``tbot.paper_trading.storage.long_term_log`` or
``tbot.paper_trading.web.long_term_view`` -- checked with the exact transitive-closure walk
``tests/test_shadow_auto_promotion_cannot_reach_long_term.py`` runs, not merely asserted here.
This is duplication of about twenty lines of query/grading glue, deliberately, over the
alternative of an import that would make a structural guarantee this module exists to provide
impossible to state truthfully.

**The long_term exclusion, three ways, none of them alone.** (1) :data:`SHADOW_STRATEGIES`
is computed as ``frozenset(tier_promotion.TUNABLE_KEYS) - {"long_term"}`` -- the literal
string, never an imported constant from ``tbot.paper_trading.compute.long_term`` (the same choice
``tier_promotion.STRATEGY_TAGS``'s own docstring makes, for the same reason: importing a
whole proposer module just to re-read a one-word string this module already names is the
heavier, not the safer, choice), so the loop in :func:`evaluate_candidates` never once
considers ``long_term``. (2) A runtime assertion immediately before any settings write,
checking the exact strategy name, so a future edit that widened the loop by mistake fails
loudly rather than quietly writing a long_term key. (3) This module's own source -- not just
its claim about itself -- never imports anything under ``tbot.paper_trading.compute.long_term``,
``tbot.paper_trading.risk.long_term_exits``, ``tbot.paper_trading.storage.long_term_log`` or ``tbot.paper_trading.web.long_term_view``,
directly or transitively, enforced by
``tests/test_shadow_auto_promotion_cannot_reach_long_term.py``, mirroring the AST-based
import-closure pattern ``tests/test_parameter_tuner_cannot_reach_the_live_desk.py`` and
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py`` already use.

**Paper only, and enforced.** ``shadow_auto_promotion_enabled`` (default ``True`` on paper)
is pinned ``False`` on a prod profile, or on any real-money venue's credentials, by
:data:`tbot.config.SHADOW_AUTO_PROMOTION_PINNED`, applied in ``enforce_profile`` the same
way :data:`tbot.config.LONG_TERM_PINNED` already is -- checked here too, defensively, inside
:func:`maybe_run_nightly`, not only trusted at the call site.

**Rollback needs no deploy and is one row to SET, not a row to clear:**
``shadow_auto_promotion_enabled`` ``false`` (or ``TBOT_SHADOW_AUTO_PROMOTION_ENABLED=false``),
then a restart. The key is new, so no stale settings row from an old default can outrank it.
A value this mechanism already wrote stands until a human changes it again -- turning the
switch off stops FUTURE automatic writes; it is not itself an undo of one already made (the
same "the switch is the off switch, not a time machine" property every other section 4/5
override in this file already has).

Files: this module (new); ``tbot.storage.config_sync.apply_tuned_row`` (new, the write path);
``tbot.storage.schema.sql`` (new table, ``strategy_parameter_auto_promotion``); ``tbot.config``
(``shadow_auto_promotion_enabled``, ``SHADOW_AUTO_PROMOTION_PINNED``,
``SHADOW_AUTO_PROMOTION_ROLLBACK``); ``tbot.app`` (the nightly wiring, right after
``_run_parameter_tuner_nightly``); ``tbot.web.api`` (``GET /api/shadow_auto_promotions``);
``tbot.web.static.index.html`` (the panel).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import math
import os
import sqlite3
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.learning import tier_promotion
from tbot.learning.parameter_tuner import proposal_rows
from tbot.learning.shadow import independent_rows
from tbot.market_calendar import ET, session_for
from tbot.research.metrics import TradeResult, compute_metrics
from tbot.research.strategy import Verdict, eliminate
from tbot.storage.db import write_lock
from tbot.storage.run_now_request import latest_request_id, strategy_for_request

log = logging.getLogger(__name__)

__all__ = [
    "CROSS_STRATEGY_READ_KEYS",
    "MIN_INDEPENDENT_TRADES",
    "NIGHTLY_STATE_FILENAME",
    "SHADOW_STRATEGIES",
    "Applied",
    "NotApplied",
    "auto_promotion_rows",
    "candidate_auto_promotion_verdict",
    "evaluate_candidates",
    "last_nightly_run_date",
    "maybe_run_nightly",
]

CROSS_STRATEGY_READ_KEYS: frozenset[str] = frozenset({"opening_drive_move_threshold"})
"""Keys that belong to a `SHADOW_STRATEGIES` member but are also read by `long_term`'s own
real-order decision path, so auto-applying them would change what `long_term` buys with no
human approval -- the exact bypass `SHADOW_STRATEGIES` excluding `"long_term"` by name was
meant to prevent, just reached through a shared setting instead of a strategy name
(INTEGRATION-AUDIT-9NOV, found 9 Nov 2026).

`opening_drive_move_threshold` is `opening_drive`'s own tunable key (`tier_promotion.
TUNABLE_KEYS["opening_drive"]`), legitimately eligible for shadow auto-promotion on its own
terms -- but `tbot.paper_trading.compute.long_term.direction_from_drive` reads `opening_drive`'s own
`DriveReading.direction`, and `tbot.shadow_learning.compute.opening_drive.read_drive` returns direction
`"none"` whenever the day's move is under THIS threshold. Raising it from, say, 0.15% to
0.30% silently turns off every day `long_term` would otherwise have had a direction to buy
on; lowering it does the opposite -- either way, a value this mechanism chose with no human
in the loop would be deciding whether `long_term` places a real paper order that day. The
AST import-closure tests this module already has (`tests/
test_shadow_auto_promotion_cannot_reach_long_term.py`) cannot see this: there is no import
anywhere, only two strategies reading the same settings key.

Checked once, by hand, not assumed: today this is dormant, because `opening_drive_move_
threshold`'s own measured-nudge proposal is still `insufficient` (zero `shadow_decision_
features` rows existed before tonight's v13 fix). It will stop being dormant the first night
`opening_drive` accumulates 5 independent candidate trades once those rows exist -- which is
exactly why this is fixed now rather than left for "when it becomes a real problem".

Any key added here in the future needs the same kind of proof this one got: a real coupling
in `long_term`'s own decision code, read directly, not assumed from a name.

**Update, SEGREGATION Group B (11 Nov 2026).** The coupling described above is cut:
`direction_from_drive` is deleted, and `long_term` now reads its own direction
(`tbot.paper_trading.compute.long_term.read_direction`) with its own frozen copy of this threshold
(`DIRECTION_MOVE_THRESHOLD`, 0.0015), so a change to `opening_drive_move_threshold` no longer
moves what `long_term` buys. The key is deliberately LEFT in this set: removing it would let
this mechanism start auto-applying the drive's trigger, a change to shadow learning's own
behaviour that is the operator's decision, not part of a decoupling fix. Keeping it excluded
is the conservative state; nothing about `long_term` depends on it any more."""

SHADOW_STRATEGIES: frozenset[str] = frozenset(tier_promotion.TUNABLE_KEYS) - {"long_term"}
"""Every strategy this mechanism may ever touch -- currently `opening_drive`, `macd_rsi`,
`signal_desk` (confirmed live, 15 Nov 2026: this is `tier_promotion.TUNABLE_KEYS` minus
`long_term`, computed fresh, never a hand-maintained list that can drift as `TUNABLE_KEYS`
itself changes). EXCEPT `long_term`, which places real paper orders and whose own promotion
is a separate, not-yet-built, human-approved mechanism. The literal string `"long_term"`,
never an import from `tbot.paper_trading.compute.long_term` -- see the module docstring's
"long_term exclusion" section for why an import of that module anywhere in this file is
exactly the property this module must not have."""

MIN_INDEPENDENT_TRADES = 5
"""The operator's own chosen floor (9 Nov 2026), far noisier than the 20 used to *propose* a
nudge be tested at all or the 30 used everywhere else in this repository to *promote* a
result. A decision, not a finding -- see the module docstring."""

NIGHTLY_STATE_FILENAME = "shadow_auto_promotion_nightly.json"
"""Lives beside `parameter_tuner_nightly.json` in `config['data_dir']` -- same directory,
same one-file-per-feature convention. A third copy of the exact atomic-write once-a-day
gate idiom `tbot.learning.parameter_tuner.NIGHTLY_STATE_FILENAME`/`last_nightly_run_date`
already uses (itself mirrored a second time by `tbot.llm.shadow`'s own `_ask_council` gate,
`COUNCIL_STATE_FILENAME`, for the identical reason: that module's own docstring explains it
could not import `parameter_tuner`'s file at the time it was written, since the two modules
landed through separate merges). A fourth copy here, rather than an import of either
existing one, for the SAME reason `parameter_candidates` is not imported for its grading
pipeline: `tbot.llm.shadow` is not reachable from this module's own import list today, but
guaranteeing it NEVER becomes reachable is not this module's job to take on, and
`parameter_tuner`'s own state-file helpers are private (`_mark_nightly_run`,
`_nightly_state_path`) -- reaching into another module's private names to save twenty lines
is a worse coupling than one more copy of an already-proven, already-tested pattern."""


# ------------------------------------------------------------------ once-a-day gate state

def _nightly_state_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / NIGHTLY_STATE_FILENAME


_NO_DATA_DIR_SAID: set[str] = set()
"""Modules that have already said, in this process, that the configuration has no ``data_dir``. The gate is called every
cycle and a standing fault must not write a line a minute. Tests replace it with a fresh set."""


def _configured_data_dir(config: dict[str, Any]) -> str | os.PathLike[str] | None:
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
    if "shadow_auto_promotion" not in _NO_DATA_DIR_SAID:
        _NO_DATA_DIR_SAID.add("shadow_auto_promotion")
        log.error("shadow_auto_promotion: the configuration has no data_dir; the nightly pass is not run and nothing is written "
                  "(there is no fallback to a default folder: the marker follows the configured data directory only)")
    return None


def last_nightly_run_date(data_dir: str | Path) -> dt.date | None:
    """The trading date this mechanism last completed a pass on, or ``None``.

    ``None`` for an absent OR an unreadable file -- fail OPEN, the same choice
    ``parameter_tuner.last_nightly_run_date`` makes and for the identical reason: a
    duplicate pass here is harmless. Every write this mechanism makes is independently
    idempotent (the settings row is written to the SAME value either time, and
    :func:`evaluate_candidates` refuses to re-apply an exact ``(strategy, key, new_value)``
    already recorded in ``strategy_parameter_auto_promotion`` -- see
    :func:`_already_applied`), so failing open costs at most one redundant pass, never a
    double-applied change.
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
        log.warning("shadow-auto-promotion nightly state at %s unreadable (%s); "
                   "treating as not yet run today", path, exc)
        return None


def last_consumed_run_now_id(data_dir: str | Path) -> int | None:
    """The highest ``run_now_request.id`` this gate has already acted on, or ``None``
    (RUN-NOW-TRIGGER, 15 Nov 2026). Mirrors ``parameter_tuner.last_consumed_run_now_id``'s
    own pattern exactly, over this module's own state file."""
    path = _nightly_state_path(data_dir)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
        value = raw.get("last_run_now_request_id")
        return None if value is None else int(value)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("shadow-auto-promotion nightly state at %s unreadable (%s); "
                   "treating no run-now request as consumed", path, exc)
        return None


def _mark_nightly_run(data_dir: str | Path, day: dt.date | None, *,
                      run_now_request_id: int | None = None) -> None:
    """Atomic write: a temp file in the same directory, then a rename -- the same durability
    `opening_drive.FiredLog.save` and `parameter_tuner._mark_nightly_run` both use.

    ``run_now_request_id`` (RUN-NOW-TRIGGER, 15 Nov 2026): a ``None`` here does NOT reset
    the stored cursor -- the existing one is read and carried forward, mirroring
    `parameter_tuner._mark_nightly_run`'s own fix for the identical mistake (an ordinary
    pass must never un-consume an id a bypass already recorded).

    ``day`` ``None`` (G11, 17 Nov 2026) means "do not stamp a day": the stored
    ``last_run_date`` is carried forward as it was and only the cursor moves. A bypass that
    runs before that session's close passes ``None``, so the after-close pass still runs the
    same day -- the identical fix `parameter_tuner._mark_nightly_run` carries.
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


# ------------------------------------------------------------------------- candidate grading
#
# Deliberately NOT `tbot.learning.parameter_candidates.candidate_verdict`: see the module
# docstring's "Why this module does not simply import..." section. This re-implements the
# same query and the same grading pipeline, at a different floor, over modules confirmed
# clean of `tbot.paper_trading.compute.long_term`.

class _GradingRow:
    """Minimal, duck-typed stand-in for `tbot.learning.shadow.independent_rows`'s own
    expected shape (`.cycle_at`, `.resolve_after`, `.pnl_dollars`). Mirrors
    `parameter_candidates._CandidateRow` exactly; not a public type."""

    __slots__ = ("cycle_at", "pnl_dollars", "resolve_after")

    def __init__(self, *, cycle_at: dt.datetime, resolve_after: dt.datetime,
                pnl_dollars: float | None) -> None:
        self.cycle_at = cycle_at
        self.resolve_after = resolve_after
        self.pnl_dollars = pnl_dollars


def _parse_iso(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _resolved_candidate_rows(conn: sqlite3.Connection, strategy: str, key: str,
                             proposed_value: float) -> list[_GradingRow]:
    """Every `resolved` candidate row for this EXACT `(strategy, key, proposed_value)`
    triple -- the identical query `parameter_candidates._resolved_candidate_rows` runs
    against the same table, reproduced rather than imported (module docstring)."""
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT cycle_at, resolved_at, pnl_dollars FROM strategy_parameter_candidate "
        "WHERE strategy = ? AND key = ? AND proposed_value = ? AND status = 'resolved'",
        (strategy, key, proposed_value)).fetchall()
    out = []
    for r in rows:
        cycle_at = _parse_iso(r["cycle_at"])
        resolve_after = _parse_iso(r["resolved_at"])
        if cycle_at is None or resolve_after is None:
            continue
        out.append(_GradingRow(cycle_at=cycle_at, resolve_after=resolve_after,
                               pnl_dollars=r["pnl_dollars"]))
    return out


def _to_trade_results(rows: list[_GradingRow]) -> list[TradeResult]:
    """Mirrors `parameter_candidates._to_trade_results` exactly: `gross_pnl` equal to `pnl`,
    provenance always `"M"` (modelled) -- the conservative, weakest-tier reading, never
    overstated as a recorded, real-money fill."""
    return [
        TradeResult(pnl=r.pnl_dollars, gross_pnl=r.pnl_dollars, friction=0.0, fees=0.0,
                   held_s=(r.resolve_after - r.cycle_at).total_seconds(), provenance="M")
        for r in rows if r.pnl_dollars is not None
    ]


def candidate_auto_promotion_verdict(
        conn: sqlite3.Connection, strategy: str, key: str, proposed_value: float, *,
        min_sample: int = MIN_INDEPENDENT_TRADES) -> tuple[Verdict, list[str], int]:
    """Is this EXACT proposed value, tested as a candidate, genuinely positive at
    `min_sample` independent trades -- the SAME `independent_rows` -> `compute_metrics` ->
    `eliminate` pipeline `tier_promotion.demotion_verdict` and
    `parameter_candidates.candidate_verdict` already use for "is this a clear loser, or not
    enough evidence yet", called here with the operator's 5-trade floor instead of their own
    30, never a different definition of positive.

    `Verdict.KEEP` is "genuinely positive": a sufficient sample, a positive expectancy, a
    profit factor at or above 1.2, a drawdown at or below 35%, and an expectancy confidence
    interval whose lower bound is itself above zero -- `tbot.research.strategy.eliminate`'s
    own bar, unmodified. Below `min_sample`: always `Verdict.REVIEW`, never a strike against a
    candidate that has simply not fired enough yet.
    """
    rows = _resolved_candidate_rows(conn, strategy, key, proposed_value)
    independent = independent_rows(rows)
    metrics = compute_metrics(_to_trade_results(independent), min_sample=min_sample)
    verdict, reasons = eliminate(metrics, min_sample=min_sample)
    return verdict, reasons, len(independent)


# --------------------------------------------------------------------------- the audit trail

@dataclass(frozen=True, slots=True)
class Applied:
    """One automatic switch-over this mechanism actually made."""

    strategy: str
    key: str
    old_value: float
    new_value: float
    independent_n: int
    reasons: tuple[str, ...]
    applied_at: dt.datetime


@dataclass(frozen=True, slots=True)
class NotApplied:
    """Why no switch-over happened for this `(strategy, key)` this pass -- stated, never
    silent (CLAUDE.md section 2: unknown is not zero, and a refusal is not a non-event)."""

    strategy: str
    key: str
    independent_n: int
    reason: str


def _already_applied(conn: sqlite3.Connection, strategy: str, key: str,
                     new_value: float) -> bool:
    row = conn.execute(
        "SELECT 1 FROM strategy_parameter_auto_promotion "
        "WHERE strategy = ? AND key = ? AND new_value = ? LIMIT 1",
        (strategy, key, new_value)).fetchone()
    return row is not None


def _record_auto_promotion(conn: sqlite3.Connection, applied: Applied, *,
                           note: str, now: dt.datetime) -> None:
    recorded_at = dt.datetime.now(dt.UTC).isoformat()
    with write_lock():
        conn.execute(
            "INSERT INTO strategy_parameter_auto_promotion "
            "(strategy, key, old_value, new_value, independent_n, reasons, note, "
            "applied_at, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (applied.strategy, applied.key, applied.old_value, applied.new_value,
             applied.independent_n, json.dumps(list(applied.reasons)), note,
             applied.applied_at.astimezone(dt.UTC).isoformat(), recorded_at))
        conn.commit()


def auto_promotion_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every automatic switch-over ever made, newest first -- nothing hidden. Read by
    `GET /api/shadow_auto_promotions` and nothing in the real/paper order path."""
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT * FROM strategy_parameter_auto_promotion ORDER BY recorded_at DESC").fetchall()


# ------------------------------------------------------------------------------- the pass

ApplyRowFn = Callable[[str, Any, str], Any]
"""`fn(key, value, note) -> AppliedRow` (`tbot.storage.config_sync.AppliedRow`): writes ONE
settings row the exact way `--set` does. Taken as a parameter, never imported and called
directly against a hand-built table, so a test can supply a fake and the live process
supplies a closure built in `app.build()` over the real `ConfigTable` -- the identical shape
`Engine.refresh_promoted_strategies` already uses for read access to the same table."""


def _current_value(row: Mapping[str, Any] | None) -> float | None:
    if row is None:
        return None
    raw = row["current_value"]
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def evaluate_candidates(conn: sqlite3.Connection, config: Mapping[str, Any], *,
                        now: dt.datetime,
                        apply_row: ApplyRowFn,
                        strategy: str | None = None) -> list[Applied | NotApplied]:
    """For every `status='proposed'` row belonging to a `SHADOW_STRATEGIES` strategy, grade
    its tested candidate at the operator's 5-trade floor and auto-apply it when, and only
    when, every one of these holds:

    1. The strategy is in `SHADOW_STRATEGIES` -- `long_term` is never even considered (the
       loop below does not iterate into it; see the module docstring's "long_term exclusion").
    2. The proposal's own `current_value` (what the live setting read when the nudge was
       computed) still matches what `config` reads for that key RIGHT NOW. A mismatch means
       something -- very possibly a human -- has already changed this key since the proposal
       was computed, and auto-applying over that would silently clobber an unrelated,
       possibly deliberate, change; refused and stated, never applied anyway.
    3. This EXACT `(strategy, key, proposed_value)` has not already been auto-applied before
       (`_already_applied`) -- idempotent, so a duplicate pass (the nightly gate fails open on
       an unreadable state file) never writes the same row twice or double-bumps a parameter
       version.
    4. `candidate_auto_promotion_verdict` returns `Verdict.KEEP` at
       `MIN_INDEPENDENT_TRADES` -- genuinely positive, by the SAME pipeline
       `tier_promotion.demotion_verdict` already uses, never a bespoke test.

    Every refusal is a stated `NotApplied`, never a silent skip. On a real apply: writes the
    settings row through `apply_row`, bumps the strategy's own parameter version (resetting
    its learning window, the A4 fix every HUMAN promotion already gets), records a permanent
    `strategy_parameter_auto_promotion` row, and logs a `log.warning` line naming the
    strategy, the key, the old and new values and the trade count -- never silent.

    ``strategy`` (RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov 2026), when given, narrows the outer
    loop to just that one strategy. Naming a strategy that is not in `SHADOW_STRATEGIES`
    (`long_term`, or any typo) yields zero outcomes here -- the SAME exclusion this function
    already enforces unconditionally, never a special case for the scoped click.
    """
    if now.tzinfo is None:
        raise ValueError("evaluate_candidates: now must be tz-aware")
    proposals_by_key: dict[tuple[str, str], sqlite3.Row] = {}
    for row in proposal_rows(conn):
        if row["status"] == "proposed":
            proposals_by_key[(row["strategy"], row["key"])] = row

    strategies = sorted(SHADOW_STRATEGIES) if strategy is None else (
        [strategy] if strategy in SHADOW_STRATEGIES else [])
    outcomes: list[Applied | NotApplied] = []
    for strategy_name in strategies:
        for key in sorted(tier_promotion.TUNABLE_KEYS.get(strategy_name, ())):
            row = proposals_by_key.get((strategy_name, key))
            if row is None:
                continue
            if key in CROSS_STRATEGY_READ_KEYS:
                outcomes.append(NotApplied(
                    strategy_name, key, int(row["independent_n"] or 0),
                    f"{key!r} is also read by long_term's own real-order decision path "
                    f"(CROSS_STRATEGY_READ_KEYS); auto-applying it would change what "
                    f"long_term buys with no human approval, so it is never auto-applied "
                    f"regardless of verdict"))
                continue
            proposed_value = row["proposed_value"]
            if proposed_value is None:
                continue
            proposed_value = float(proposed_value)
            proposal_current_value = _current_value(row)

            live_raw = config.get(key)
            try:
                live_value = float(live_raw)
            except (TypeError, ValueError):
                outcomes.append(NotApplied(
                    strategy_name, key, 0,
                    f"the live configuration value {live_raw!r} for {key!r} is not a "
                    f"number; not auto-applying"))
                continue

            if (proposal_current_value is not None
                    and not math.isclose(live_value, proposal_current_value,
                                        rel_tol=1e-9, abs_tol=1e-9)):
                outcomes.append(NotApplied(
                    strategy_name, key, 0,
                    f"the live value ({live_value}) has moved since this proposal was "
                    f"computed against {proposal_current_value}; something else has already "
                    f"changed this key, so it is left alone rather than overwritten"))
                continue

            if math.isclose(live_value, proposed_value, rel_tol=1e-9, abs_tol=1e-9):
                outcomes.append(NotApplied(
                    strategy_name, key, 0,
                    "the live value already equals the proposed value; nothing to apply"))
                continue

            if _already_applied(conn, strategy_name, key, proposed_value):
                outcomes.append(NotApplied(
                    strategy_name, key, 0,
                    f"{proposed_value} was already auto-applied for this key before; "
                    f"not applying it again"))
                continue

            verdict, reasons, n = candidate_auto_promotion_verdict(
                conn, strategy_name, key, proposed_value, min_sample=MIN_INDEPENDENT_TRADES)
            if verdict is not Verdict.KEEP:
                outcomes.append(NotApplied(
                    strategy_name, key, n,
                    f"candidate verdict is {verdict.value}, not keep "
                    f"({'; '.join(reasons) if reasons else 'insufficient sample'})"))
                continue

            # Defence in depth, belt and braces over `SHADOW_STRATEGIES` itself: this must
            # never fire for `long_term`, by construction AND by assertion (module docstring,
            # "the long_term exclusion"). `strategy_name` can only be a `SHADOW_STRATEGIES`
            # member at this point -- the outer loop already guarantees it, whether scoped by
            # the caller's own `strategy` or not -- so this can only ever trip if a future
            # edit widens the loop by mistake.
            if strategy_name == "long_term":
                raise AssertionError(
                    "SHADOW-AUTO-PROMOTE must never apply to long_term; this strategy places "
                    "real paper orders and its own promotion is a separate, human-approved "
                    "mechanism")

            note = (f"shadow-auto-promote: {strategy_name}.{key} {live_value!r} -> "
                   f"{proposed_value!r}, n={n} independent trades, "
                   f"{now.astimezone(ET).date().isoformat()}")
            applied_row = apply_row(key, proposed_value, note)
            if not getattr(applied_row, "written", False):
                problems = list(getattr(applied_row, "problems", ()) or ())
                outcomes.append(NotApplied(
                    strategy_name, key, n,
                    f"the settings write was refused: {'; '.join(problems) or 'unknown reason'}"
                    "; will be reconsidered on the next scheduled pass"))
                log.warning(
                    "shadow-auto-promote: could not write %s=%s for %s (%s); will "
                    "retry on the next scheduled pass", key, proposed_value, strategy_name,
                    "; ".join(problems) or "unknown reason")
                continue

            version = tier_promotion.bump_parameter_version(
                conn, strategy_name, now=now,
                reason=f"shadow-auto-promote: {key} {live_value!r} -> {proposed_value!r}, "
                       f"n={n} independent trades")
            applied = Applied(strategy=strategy_name, key=key, old_value=live_value,
                              new_value=proposed_value, independent_n=n,
                              reasons=tuple(reasons), applied_at=now)
            _record_auto_promotion(conn, applied, note=note, now=now)
            log.warning(
                "SHADOW-AUTO-PROMOTE: %s.%s changed from %s to %s automatically, backed by "
                "%d independent shadow trades (parameter version now %d). No human approved "
                "this write; see CLAUDE.md section 5 (SHADOW-AUTO-PROMOTE, 9 Nov 2026). "
                "Rollback: set shadow_auto_promotion_enabled false, then restart.",
                strategy_name, key, live_value, proposed_value, n, version)
            outcomes.append(applied)
    return outcomes


def maybe_run_nightly(conn: sqlite3.Connection, config: Mapping[str, Any], *,
                      now: dt.datetime,
                      apply_row: ApplyRowFn) -> list[Applied | NotApplied] | None:
    """Run :func:`evaluate_candidates` at most once per trading day, after that day's
    session has closed, and only when `shadow_auto_promotion_enabled` is true -- checked
    here too, defensively, not only trusted at the call site (`enforce_profile` already
    pins this false on a prod profile or any real-money venue's credentials;
    `SHADOW_AUTO_PROMOTION_PINNED`).

    Mirrors `tbot.learning.parameter_tuner.maybe_run_nightly`'s own gate exactly -- the
    same pattern `tbot.llm.shadow`'s `_ask_council` once-a-day gate uses too (module
    docstring; `_ask_council` itself lacked the actual non-trading-day check until the
    WEEKEND-GATE fix, 14 Nov 2026 -- this function's own check was correct from the
    start). Returns the outcomes on a run, `None` otherwise, including on a non-trading
    day or before today's close, which are not failures, just not yet time.

    Called from `tbot.app.Application._run_shadow_auto_promotion`, right after
    `_run_parameter_tuner_nightly` in the SAME cycle -- so by construction this pass always
    sees today's freshly-computed proposals before they are a day old, satisfying "after the
    shadow/learning pipeline's own nightly pass has run" procedurally rather than through a
    second, separate scheduler this bot would need to keep alive across a restart.

    **On-demand bypass (RUN-NOW-TRIGGER, 15 Nov 2026).** This module's own docstring states
    "shadow only, end-of-day cadence (never real-time, never per-trade)" -- a dated operator
    scope commitment this one trigger deliberately, explicitly supersedes: a pending,
    not-yet-consumed ``run_now_request`` lets the "wait for the close" and "already ran
    today" checks be bypassed for exactly one pass. It never bypasses "is this a trading day
    at all", the `shadow_auto_promotion_enabled` switch (checked first, unconditionally,
    above), or :func:`candidate_auto_promotion_verdict`'s own 5-trade floor, which this
    function calls exactly the same way either way.

    **A bypass before the close does not use up the day (G11, 17 Nov 2026).** It records the
    consumed request id and leaves ``last_run_date`` as it was, so the ordinary after-close
    pass, the one that sees the whole session's outcomes, still runs that day. Only an
    unscoped bypass at or after the close, and every ordinary pass, stamp the date as today:
    a bypass that named one strategy never does, because it covered that strategy only.
    """
    if now.tzinfo is None:
        raise ValueError("maybe_run_nightly: now must be tz-aware")
    if not config.get("shadow_auto_promotion_enabled", False):
        return None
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
    outcomes = evaluate_candidates(conn, config, now=now, apply_row=apply_row, strategy=scope)
    # G11 (17 Nov 2026): a bypass pass before this session's close records the consumed id
    # but does NOT stamp the day, so the after-close pass still runs. A pass that NAMED one
    # strategy never stamps the day either, even after the close (G11 review F1): it covered
    # one strategy only, and the bot's first cycle after the close can come after the click
    # (or the bot was down at the close). An ordinary pass, and an unscoped bypass at or after
    # the close, cover every strategy, so they stamp today.
    stamp = None if (now < session.close or scope is not None) else local.date()
    _mark_nightly_run(data_dir, stamp, run_now_request_id=pending_id)
    return outcomes
