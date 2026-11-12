"""Test a parameter-tuner proposal before anyone considers promoting it (CLAUDE.md section
3/5, TRADE-LEARNING-LOOP Phase 4).

``tbot.learning.parameter_tuner`` proposes a bounded nudge to one of a strategy's own
pre-approved settings, computed from that strategy's own resolved outcomes, and never applies
it -- the nudge becomes a reviewable row in ``strategy_parameter_proposal``. Nothing tested a
proposed value against real market data before a human would consider it: the tuner could only
say "here is a nudge that looks reasonable on the record so far", never "and here is what it
would actually have done differently, measured".

This module is that test. For every ``status='proposed'`` row, a registered per-strategy
handler builds a SECOND, counterfactual copy of that strategy's own decision -- using the exact
inputs the real decision used this cycle, with ONLY the proposed key's value substituted -- and
records what that counterfactual decision would have done, recorded to its own table
(``strategy_parameter_candidate``) completely apart from the strategy's real fires and from the
shadow-prediction table's own record of them. :func:`candidate_verdict` then grades the resulting
sample exactly the way :func:`tbot.learning.tier_promotion.demotion_verdict` grades a strategy's
real shadow record, with ONE difference the operator's own choice requires: the floor to grade a
candidate is :data:`tbot.learning.tier_promotion.MIN_TRADES` (30), never
:data:`tbot.learning.parameter_tuner.MIN_TRADES_TO_PROPOSE` (20) -- the 20-trade floor is for
*proposing* a nudge be tested at all, a materially lower-stakes action than treating the test's
own result as evidence.

**The registry, so adding a second strategy is purely additive.** :data:`_CANDIDATE_HANDLERS`
maps a strategy name to a function that knows how to build and resolve ITS OWN counterfactual
decision -- the same shape :func:`tbot.learning.parameter_tuner.register_measured_target` uses
for per-key measured-target methods. Dispatch (:func:`run_tuner_candidates`) never special-cases
a strategy by name; a strategy with no registered handler is simply skipped, the same honest
"nothing exists for this yet" :mod:`tbot.learning.parameter_tuner` already ships for every
whitelisted key.

**The model boundary (CLAUDE.md section 3) applies here exactly as it does to every other
proposer, and to ``parameter_tuner`` itself.** Nothing in this module computes a price, a size,
or a contract that reaches a market: every handler is called from the main cycle thread, reads
ONLY the inputs the real decision this cycle already computed (never fetches anything of its
own), and writes only to ``strategy_parameter_candidate`` -- a reviewable row, nothing more.
Structural, in the pattern of ``tests/test_parameter_tuner_cannot_reach_the_live_desk.py``:
checked by reading imports, not by trusting this docstring
(``tests/test_parameter_candidates_cannot_reach_the_live_desk.py``).

**What the opening_drive handler does NOT do, stated plainly rather than silently
approximated.** It reuses :func:`tbot.shadow_learning.compute.opening_drive.read_drive` -- the real decision
function -- a second time with the proposed threshold, and :func:`tbot.shadow_learning.compute.opening_drive.
select_contract` to find a comparable contract off the SAME chain snapshot the real cycle
already fetched, so the fire/no-fire and the contract chosen are read off the real functions,
not re-derived. It does NOT reuse the real exit ladder's full state machine
(:func:`tbot.risk.exits.should_exit`, with its high-water mark, give-back rung and chart-trend
exit) to decide when a resolved candidate's lot should have been sold -- that needs a live
``Position`` this synthetic lot never has. Resolution instead reuses the SAME three dials the
real ladder is configured with (``quick_profit_dollars``/``quick_profit_fraction`` via
:func:`tbot.risk.exits.quick_profit_target`, ``stop_fraction``, ``max_hold_hours``) rather than
inventing new thresholds, so a candidate is graded on the real desk's own economics even though
its exact sell instant is not claimed to match. A later phase that threads a full ``Position``
through the real ladder is real, scoped work this module does not do.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from tbot.compute.contract_selection import select_contract
from tbot.compute.timeto import market_date
from tbot.config import DEFAULTS
from tbot.learning import parameter_tuner, tier_promotion
from tbot.paper_trading.compute.long_term import LONG_TERM, contract_cost, pick_contract
from tbot.paper_trading.compute.long_term import (
    profile_from_config as long_term_profile_from_config,
)
from tbot.paper_trading.risk import long_term_exits
from tbot.research.metrics import TradeResult, compute_metrics
from tbot.research.strategy import Verdict, eliminate
from tbot.risk.exits import ExitRules, fresh_printed_bid, quick_profit_target, sellable_mark
from tbot.shadow_learning.compute.macd_rsi import STRATEGY as MACD_RSI_STRATEGY
from tbot.shadow_learning.compute.macd_rsi import (
    closed_five_minute_bars as macd_rsi_closed_five_minute_bars,
)
from tbot.shadow_learning.compute.macd_rsi import evaluate_bars as macd_rsi_evaluate_bars
from tbot.shadow_learning.compute.macd_rsi import exit_reading as macd_rsi_exit_reading
from tbot.shadow_learning.compute.macd_rsi import (
    profile_from_config as macd_rsi_profile_from_config,
)
from tbot.shadow_learning.compute.macd_rsi import read_five as macd_rsi_read_five
from tbot.shadow_learning.compute.opening_drive import ChartInput, read_drive
from tbot.shadow_learning.strategy_space import evidence as strategy_space_evidence
from tbot.shadow_learning.strategy_space.live import STRATEGY as STRATEGY_SPACE_STRATEGY
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = [
    "CandidateHandlerFn",
    "candidate_verdict",
    "register_candidate_handler",
    "run_tuner_candidates",
]

CandidateHandlerFn = Callable[
    [sqlite3.Connection, dict, dt.datetime, sqlite3.Row, Mapping[str, object]], None]
"""``fn(conn, config, now, proposal_row, context) -> None``.

``proposal_row`` is one row of ``strategy_parameter_proposal`` (``status='proposed'`` --
:func:`run_tuner_candidates` never hands a handler an ``'insufficient'`` row), read with
``sqlite3.Row`` so a handler reads it by column name (``row["key"]``, ``row["proposed_value"]``,
...). ``context`` is whatever the caller (``Application._run_parameter_candidates``) has already
computed this cycle that a handler might need -- the market view, the chain snapshot, the real
``DriveReading``, the real marks -- never fetched again here. A handler that finds a key it does
not need in ``context`` ignores it; a handler that finds a key it DOES need missing returns
without acting, the same "no signal, no action" discipline every other reader of possibly-absent
cycle state in this repository already follows.

Must never raise out of :func:`run_tuner_candidates`'s own try/except, but a handler is free to
raise -- the dispatcher is what guarantees one strategy's bug cannot stop another's."""

_CANDIDATE_HANDLERS: dict[str, CandidateHandlerFn] = {}
"""Registry of per-strategy candidate handlers. Empty until a strategy registers one
(:func:`register_candidate_handler`) -- a strategy absent from this dict is not a bug to fix by
guessing at its inputs; it simply has no candidate test built for it yet."""


def register_candidate_handler(strategy: str, fn: CandidateHandlerFn) -> None:
    """Register ``fn`` as the candidate handler for ``strategy``.

    Replaces any handler already registered for ``strategy`` -- re-registering is how a module
    reloaded in a test gets a fresh function object, never an error.
    """
    _CANDIDATE_HANDLERS[strategy] = fn


def run_tuner_candidates(conn: sqlite3.Connection, config: dict, now: dt.datetime,
                         context: Mapping[str, object] | None = None) -> None:
    """For every ``status='proposed'`` row, call that strategy's registered candidate handler.

    ``context`` carries whatever the cycle has already computed that a handler might need (see
    :data:`CandidateHandlerFn`); an absent context (the default, ``None``) is read as empty,
    which every handler must treat as "nothing to compare against this cycle" rather than raise
    on. ``status='insufficient'`` rows are skipped outright -- there is no proposed value to
    test, and :func:`tbot.learning.parameter_tuner.propose_nudge` already states the reason that
    row exists at all. A strategy with no registered handler is skipped the same way a key with
    no registered measured-target method is in ``parameter_tuner``: silently, because the
    absence is the honest, already-stated answer, not a defect this function should complain
    about on every cycle.

    Never raises: a handler's own exception is logged and the next row is tried, so one
    strategy's bug can never stop another's candidate test, and can never reach the main cycle
    that called this.
    """
    if now.tzinfo is None:
        raise ValueError("run_tuner_candidates: now must be tz-aware")
    ctx: Mapping[str, object] = context if context is not None else {}
    for row in parameter_tuner.proposal_rows(conn):
        if row["status"] != "proposed":
            continue
        strategy = row["strategy"]
        handler = _CANDIDATE_HANDLERS.get(strategy)
        if handler is None:
            continue
        try:
            handler(conn, config, now, row, ctx)
        except Exception:
            log.exception(
                "parameter-candidate handler for %r failed; other strategies' candidate "
                "tests are unaffected", strategy)


# --------------------------------------------------------------------- grading


def _parse_iso(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _resolved_candidate_rows(conn: sqlite3.Connection, strategy: str, key: str,
                             proposed_value: float) -> list:
    """Every ``resolved`` row for this EXACT ``(strategy, key, proposed_value)`` triple.

    Objects carry only ``cycle_at``/``resolve_after``/``pnl_dollars`` -- the attributes
    ``tbot.learning.shadow.independent_rows`` reads by duck typing (it does not require a
    :class:`tbot.storage.shadow.PredictionRow` specifically). ``resolve_after`` here is the
    row's own ``resolved_at`` -- a candidate has no separately-scheduled due time the way a
    shadow prediction does; the window it occupied, for overlap purposes, is exactly
    ``[cycle_at, resolved_at]``.
    """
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
        out.append(_CandidateRow(cycle_at=cycle_at, resolve_after=resolve_after,
                                 pnl_dollars=r["pnl_dollars"]))
    return out


class _CandidateRow:
    """Minimal, duck-typed stand-in for ``tbot.learning.shadow.independent_rows``'s own
    expected shape. Not a public type: only this module's grading path constructs one."""

    __slots__ = ("cycle_at", "pnl_dollars", "resolve_after")

    def __init__(self, *, cycle_at: dt.datetime, resolve_after: dt.datetime,
                pnl_dollars: float | None) -> None:
        self.cycle_at = cycle_at
        self.resolve_after = resolve_after
        self.pnl_dollars = pnl_dollars


def _to_trade_results(rows: list) -> list[TradeResult]:
    """Independent, resolved candidate rows as ``TradeResult``s for ``compute_metrics``.

    Mirrors ``parameter_tuner._to_trade_results`` exactly: ``gross_pnl`` set equal to ``pnl``
    (friction/fees are not broken out here either), provenance always ``"M"`` (modelled) -- the
    conservative, weakest-tier reading, never overstated as a recorded, real-money fill.
    """
    return [
        TradeResult(pnl=r.pnl_dollars, gross_pnl=r.pnl_dollars, friction=0.0, fees=0.0,
                   held_s=(r.resolve_after - r.cycle_at).total_seconds(), provenance="M")
        for r in rows if r.pnl_dollars is not None
    ]


def candidate_verdict(conn: sqlite3.Connection, strategy: str, key: str,
                      proposed_value: float) -> tuple[Verdict, list[str], int]:
    """Is this EXACT proposed value, tested as a candidate, a clear loser -- or not enough
    evidence yet?

    Mirrors :func:`tbot.learning.tier_promotion.demotion_verdict` exactly (the same
    ``independent_rows`` -> ``compute_metrics`` -> ``eliminate`` pipeline on the same shape of
    rows), with ONE deliberate difference: the sample floor passed to both
    ``compute_metrics`` and ``eliminate`` is :data:`tbot.learning.tier_promotion.MIN_TRADES`
    (30) -- explicitly, not ``eliminate``'s own default (which happens to equal 30 today but is
    not sourced from the same name) and never
    :data:`tbot.learning.parameter_tuner.MIN_TRADES_TO_PROPOSE` (20, the lower floor for
    *proposing* a nudge be tested at all, a materially lower-stakes action than treating a
    test's own result as evidence of whether the nudge should be promoted).
    """
    rows = _resolved_candidate_rows(conn, strategy, key, proposed_value)
    independent = _independent(rows)
    metrics = compute_metrics(_to_trade_results(independent), min_sample=tier_promotion.MIN_TRADES)
    verdict, reasons = eliminate(metrics, min_sample=tier_promotion.MIN_TRADES)
    return verdict, reasons, len(independent)


def _independent(rows: list) -> list:
    """The non-overlapping subset, by the same rule
    ``tbot.learning.shadow.independent_rows`` applies -- imported lazily so this module's own
    import list stays the one place that function is read from."""
    from tbot.learning.shadow import independent_rows
    return independent_rows(rows)


# ----------------------------------------------------------------- opening_drive's own handler


def _candidate_exit_verdict(entry_price: float, mark: float, held_hours: float | None,
                            config: dict) -> tuple[str, float] | None:
    """``(resolution, pnl_per_share)`` for one open candidate lot, or ``None`` when it is not
    due to resolve yet.

    A deliberately simplified stand-in for the real exit ladder
    (:func:`tbot.risk.exits.should_exit`), which needs a live ``Position`` and a stored
    high-water mark this synthetic lot never has. Reuses the SAME three dials the real ladder
    reads rather than inventing new thresholds: the quick-profit tier
    (:func:`tbot.risk.exits.quick_profit_target`, gated on ``quick_profit_enabled``),
    ``stop_fraction`` and ``max_hold_hours``. **Not claimed:** this does not reproduce the real
    ladder's give-back rung or its chart-trend exit, and so will not sell at the exact instant
    the real ladder would -- only the same target/stop/hold economics, stated here rather than
    silently approximated (CLAUDE.md section 2).

    ``pnl_per_share`` is ``mark - entry_price`` (never multiplied by the option multiplier or by
    quantity -- the caller does that, since this function does not know the lot's size).
    """
    if not math.isfinite(mark) or mark < 0 or not math.isfinite(entry_price) or entry_price <= 0:
        return None
    gain_per_share = mark - entry_price
    if config.get("quick_profit_enabled", DEFAULTS["quick_profit_enabled"]) is True:
        target_dollars = quick_profit_target(
            float(config.get("quick_profit_dollars", DEFAULTS["quick_profit_dollars"])),
            float(config.get("quick_profit_fraction", DEFAULTS["quick_profit_fraction"])),
            entry_price)
        if gain_per_share * 100.0 >= target_dollars:
            return "WIN", gain_per_share
    stop_fraction = float(config.get("stop_fraction", DEFAULTS["stop_fraction"]))
    if mark <= entry_price * (1.0 - stop_fraction):
        return "LOSS", gain_per_share
    max_hold_hours = float(config.get("max_hold_hours", DEFAULTS["max_hold_hours"]))
    if held_hours is not None and held_hours >= max_hold_hours:
        return ("WIN" if gain_per_share > 0 else "LOSS"), gain_per_share
    return None


def _resolve_open_opening_drive_candidates(conn: sqlite3.Connection, config: dict,
                                           now: dt.datetime,
                                           marks: Mapping[str, float]) -> None:
    """Re-check every ``status='open'`` opening_drive candidate against ``marks`` -- the real
    book's own current mark for each ``occ_symbol``, never a modelled or invented price (the
    same ``Engine.marks()`` the real exit ladder is priced off).

    A row with no mark yet (the contract is not in this cycle's book) or no entry price on
    record is left ``open`` -- unresolved is a real, kept state, never guessed at.
    """
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, cycle_at, occ_symbol, entry_price, quantity "
        "FROM strategy_parameter_candidate WHERE strategy = 'opening_drive' AND status = 'open'"
    ).fetchall()
    for row in rows:
        occ_symbol, entry_price, quantity = row["occ_symbol"], row["entry_price"], row["quantity"]
        if occ_symbol is None or entry_price is None:
            continue
        mark = marks.get(occ_symbol)
        if mark is None:
            continue
        cycle_at = _parse_iso(row["cycle_at"])
        if cycle_at is None:
            continue
        held_hours = (now - cycle_at).total_seconds() / 3600.0
        verdict = _candidate_exit_verdict(float(entry_price), float(mark), held_hours, config)
        if verdict is None:
            continue
        resolution, gain_per_share = verdict
        pnl_dollars = gain_per_share * 100.0 * int(quantity or 1)
        with write_lock():
            conn.execute(
                "UPDATE strategy_parameter_candidate SET status = 'resolved', "
                "resolution = ?, pnl_dollars = ?, resolved_at = ? "
                "WHERE id = ? AND status = 'open'",
                (resolution, pnl_dollars, now.astimezone(dt.UTC).isoformat(), int(row["id"])))
            conn.commit()


def _record_opening_drive_fire(conn: sqlite3.Connection, *, key: str, proposed_value: float,
                               cycle_at: dt.datetime, occ_symbol: str, direction: str,
                               entry_price: float, quantity: int = 1) -> None:
    """Write one opening_drive candidate fire row. Idempotent on
    ``(strategy, key, proposed_value, cycle_at)`` -- a retried cycle or a restart replaces the
    row rather than duplicating it, and a row already ``resolved`` is never clobbered back to
    ``open`` by a later replay of the same cycle (the ``WHERE`` on the conflict update)."""
    if cycle_at.tzinfo is None:
        raise ValueError("_record_opening_drive_fire: cycle_at must be tz-aware")
    recorded_at = dt.datetime.now(dt.UTC).isoformat()
    with write_lock():
        conn.execute(
            "INSERT INTO strategy_parameter_candidate "
            "(strategy, key, proposed_value, cycle_at, market_date, occ_symbol, direction, "
            "entry_price, quantity, status, recorded_at) "
            "VALUES ('opening_drive', ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?) "
            "ON CONFLICT(strategy, key, proposed_value, cycle_at) DO UPDATE SET "
            "market_date=excluded.market_date, occ_symbol=excluded.occ_symbol, "
            "direction=excluded.direction, entry_price=excluded.entry_price, "
            "quantity=excluded.quantity, recorded_at=excluded.recorded_at "
            "WHERE strategy_parameter_candidate.status = 'open'",
            (key, proposed_value, cycle_at.isoformat(), market_date(cycle_at).isoformat(),
             occ_symbol, direction, entry_price, quantity, recorded_at))
        conn.commit()


def _opening_drive_candidate_handler(conn: sqlite3.Connection, config: dict, now: dt.datetime,
                                     row: sqlite3.Row, context: Mapping[str, object]) -> None:
    """opening_drive's own candidate handler (TRADE-LEARNING-LOOP Phase 4).

    Resolves any of opening_drive's own ``open`` candidates against this cycle's real marks
    first (so a resolution is never skipped on a cycle with no fresh proposal), then -- if this
    cycle has the inputs the real decision needed -- calls
    :func:`tbot.shadow_learning.compute.opening_drive.read_drive` a SECOND time with
    ``opening_drive_move_threshold`` overridden to this row's ``proposed_value``, using the
    EXACT inputs ``app._opening_drive_intents`` built the real :class:`DriveReading` from this
    cycle (never fetching anything new): ``context["state"].intraday``/``venue_status`` for the
    series and the venue reading, ``context["bar_stage"]`` for the Webull transform when it is
    on, and the real ``context["drive_log"]`` -- read-only, since :func:`read_drive` only ever
    calls its ``.blocked()``, never ``.record()``/``.save()``, so calling it a second time
    cannot mutate the real daily fire state.

    Records a fire only when the candidate's reading FIRES and does so DIFFERENTLY from this
    cycle's real reading (the real reading did not fire, or fired the other direction) -- the
    identical decision is not a new observation. The contract priced is whatever
    :func:`tbot.shadow_learning.compute.opening_drive.select_contract` picks off the SAME chain snapshot the
    real cycle already fetched, under the SAME hard constraints (expiry window, rich-expiry
    skip, delta band, liquidity, decay ceiling) a real entry must clear -- but without the real
    cycle's own live-float budget cap, held-position exclusion or re-buy cool-off, none of which
    this synthetic lot is subject to. Priced off the quote's own recorded ask (or mid when no ask
    is quoted), not the desk's own repricer -- a stated simplification, never a submitted order.
    """
    key = row["key"]
    if key not in tier_promotion.TUNABLE_KEYS.get("opening_drive", ()):
        return

    marks = context.get("marks") or {}
    _resolve_open_opening_drive_candidates(conn, config, now, marks)

    state = context.get("state")
    snapshot = context.get("snapshot")
    drive_log = context.get("drive_log")
    if state is None or snapshot is None or drive_log is None:
        # Nothing to compare against this cycle -- no chain fetched, or the real proposer's
        # own inputs are not available (the dashboard is not wired up, as in some tests).
        return
    real_reading = getattr(state, "opening_drive", None)
    if real_reading is None:
        return

    proposed_value = row["proposed_value"]
    if proposed_value is None:
        return

    cfg2 = dict(config)
    cfg2[key] = float(proposed_value)

    bar_stage = context.get("bar_stage")
    base_series = getattr(state, "intraday", None)
    series, source, final_only = base_series, None, False
    if bar_stage is not None:
        series, source, final_only = bar_stage.drive_input(base_series, now)
    if bar_stage is not None:
        chart = bar_stage.chart_input(base_series, now)
    else:
        chart = ChartInput(base_series, None,
                           None if base_series is not None else "no five-minute bars this cycle")
    venue = getattr(state, "venue_status", None)
    venue_is_remote = None if venue is None else bool(getattr(venue, "remote", None))

    candidate_reading = read_drive(
        now=now, series=series, config=cfg2, drive_log=drive_log,
        venue_is_remote=venue_is_remote, final_only=final_only, source=source, chart=chart)

    if not candidate_reading.fires:
        return
    if (getattr(real_reading, "fires", False)
            and getattr(real_reading, "direction", None) == candidate_reading.direction):
        # The candidate made the identical decision the real cycle already made; nothing new
        # to measure.
        return

    view = context.get("view")
    asof = getattr(view, "asof", None) if view is not None else None
    if asof is None:
        asof = market_date(now)
    vols = getattr(view, "vols", None) if view is not None else None

    try:
        contract = select_contract(snapshot, candidate_reading, asof=asof, config=cfg2,
                                   vols=vols)
    except Exception:
        log.exception("opening_drive candidate: select_contract raised; no candidate fire "
                      "recorded this cycle")
        return
    if contract is None:
        # The candidate fired but nothing passed the same hard constraints a real entry must
        # clear (expiry window, rich-expiry skip, delta band, liquidity, decay ceiling).
        return
    entry_price = contract.ask if contract.ask is not None else contract.mid
    if entry_price is None or not math.isfinite(entry_price) or entry_price <= 0:
        return

    _record_opening_drive_fire(
        conn, key=key, proposed_value=float(proposed_value), cycle_at=now,
        occ_symbol=contract.occ_symbol, direction=candidate_reading.direction,
        entry_price=float(entry_price))


register_candidate_handler("opening_drive", _opening_drive_candidate_handler)


# ------------------------------------------------------------------ generic read/write helpers
#
# opening_drive's own fire/resolve functions above are hardcoded to its one strategy; a second
# strategy (macd_rsi below, and whoever builds strategy_space's/long_term's own handler next)
# does not need its own copy of the same idempotent-upsert/resolve SQL, so these are generic on
# `strategy` instead. The literal table name is spelled out in every statement, never an
# f-string substitution of a `TABLE` constant -- `tests/
# test_every_table_the_schema_creates_has_a_writer_the_bot_reaches.py`'s own wiring guard folds
# a variable substitution to a `{}` placeholder and cannot attribute a dynamic write to this
# table, which would make a real writer look, incorrectly, like none exists at all.


def record_candidate_fire(conn: sqlite3.Connection, *, strategy: str, key: str,
                          proposed_value: float, cycle_at: dt.datetime,
                          occ_symbol: str | None = None, direction: str | None = None,
                          entry_price: float | None = None, quantity: int = 1) -> None:
    """Write one candidate fire, idempotent on ``(strategy, key, proposed_value, cycle_at)``.

    ``ON CONFLICT ... DO UPDATE`` touches only the descriptive columns a retried write of the
    SAME trial could legitimately refresh -- never ``status``/``resolution``/``pnl_dollars``/
    ``resolved_at``, so a retry can never reopen a row that has since resolved.
    """
    if cycle_at.tzinfo is None:
        raise ValueError("record_candidate_fire: cycle_at must be tz-aware")
    recorded_at = dt.datetime.now(dt.UTC).isoformat()
    with write_lock():
        conn.execute(
            "INSERT INTO strategy_parameter_candidate (strategy, key, proposed_value, "
            "cycle_at, market_date, occ_symbol, direction, entry_price, quantity, status, "
            "recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?) "
            "ON CONFLICT(strategy, key, proposed_value, cycle_at) DO UPDATE SET "
            "market_date=excluded.market_date, occ_symbol=excluded.occ_symbol, "
            "direction=excluded.direction, entry_price=excluded.entry_price, "
            "quantity=excluded.quantity, recorded_at=excluded.recorded_at "
            "WHERE strategy_parameter_candidate.status = 'open'",
            (strategy, key, float(proposed_value), cycle_at.isoformat(),
             market_date(cycle_at).isoformat(), occ_symbol, direction, entry_price,
             int(quantity), recorded_at))
        conn.commit()


def resolve_candidate(conn: sqlite3.Connection, *, row_id: int, resolution: str | None,
                      pnl_dollars: float | None, resolved_at: dt.datetime) -> None:
    """Mark one open candidate row resolved. Never called a second time on the same row by a
    handler that only ever resolves rows it first finds ``status='open'``."""
    if resolved_at.tzinfo is None:
        raise ValueError("resolve_candidate: resolved_at must be tz-aware")
    with write_lock():
        conn.execute(
            "UPDATE strategy_parameter_candidate SET status='resolved', resolution=?, "
            "pnl_dollars=?, resolved_at=? WHERE id=? AND status='open'",
            (resolution, pnl_dollars, resolved_at.isoformat(), row_id))
        conn.commit()


def open_candidate_rows(conn: sqlite3.Connection, strategy: str, key: str,
                        proposed_value: float) -> list[sqlite3.Row]:
    """Every ``status='open'`` row for this exact trial, oldest first."""
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE strategy = ? AND key = ? AND "
        "proposed_value = ? AND status = 'open' ORDER BY cycle_at ASC",
        (strategy, key, float(proposed_value))).fetchall()


def candidate_rows(conn: sqlite3.Connection, strategy: str, key: str,
                   proposed_value: float) -> list[sqlite3.Row]:
    """Every row (open and resolved) for this exact trial, oldest first. Nothing hidden."""
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE strategy = ? AND key = ? AND "
        "proposed_value = ? ORDER BY cycle_at ASC",
        (strategy, key, float(proposed_value))).fetchall()


# ------------------------------------------------------------------------- macd_rsi's own handler


def _macd_rsi_profile(config: Mapping[str, object], key: str, proposed_value: float):
    symbol = str(config.get("symbol") or DEFAULTS["symbol"])
    candidate_config = dict(config)
    candidate_config[key] = proposed_value
    return macd_rsi_profile_from_config(candidate_config, symbol)


def _settle_macd_rsi_candidate(conn: sqlite3.Connection, row: sqlite3.Row, *,
                               bars: list, now: dt.datetime, profile) -> None:
    """Resolve one open macd_rsi candidate row against the underlying's own newest closed bar.

    **Stock-move notional proxy, stated plainly (module docstring).** No real contract was ever
    selected for this row (``occ_symbol`` is always ``NULL``), so there is no real option premium
    to mark against: the P&L recorded here is ``(current close - entry close)`` signed by side,
    times a nominal 100-share multiplier -- a real, recorded underlying price move, never an
    invented option price -- graded with ``provenance="M"`` throughout :func:`candidate_verdict`,
    exactly as this module's own opening_drive rows already are. ``None``/``"UNKNOWN"`` when the
    newest reading is not ``"ok"`` (CLAUDE.md section 2: unknown is not zero).
    """
    reading = macd_rsi_read_five(macd_rsi_closed_five_minute_bars(bars, now), now, profile)
    current_close = reading.close if reading.state == "ok" else None
    entry_price = row["entry_price"]
    side = row["direction"]
    if current_close is not None and entry_price is not None and side in ("call", "put"):
        signed_move = ((current_close - entry_price) if side == "call"
                       else (entry_price - current_close))
        pnl_dollars = signed_move * 100.0 * int(row["quantity"] or 1)
        resolution = "WIN" if pnl_dollars > 0 else "LOSS"
    else:
        pnl_dollars, resolution = None, "UNKNOWN"
    resolve_candidate(conn, row_id=int(row["id"]), resolution=resolution,
                      pnl_dollars=pnl_dollars, resolved_at=now)


def _macd_rsi_candidate_handler(conn: sqlite3.Connection, config: dict, now: dt.datetime,
                                row: sqlite3.Row, context: Mapping[str, object]) -> None:
    """macd_rsi's own candidate handler (TRADE-LEARNING-LOOP Phase 4).

    Reuses the real rule's own pure functions (:func:`tbot.shadow_learning.compute.macd_rsi.profile_from_config`,
    :func:`tbot.shadow_learning.compute.macd_rsi.evaluate_bars`, :func:`tbot.shadow_learning.compute.macd_rsi.exit_reading`) on the
    SAME one-minute bars this cycle's real proposer already read
    (``context["bar_stage"].trading_series("1m", now)`` -- a second call on an already-loaded,
    in-memory bar book, never a second fetch, and refused outright when that book is not in
    ``"on"`` mode, exactly as the real proposer refuses -- CLAUDE.md section 2: Webull FINAL bars
    only, never a fallback to another provider).

    At most one open candidate position per trial, exactly as the real strategy allows at most
    one real one: any row already open for this ``(key, proposed_value)`` is resolved first
    against the same :func:`exit_reading` chart rule the real strategy's own indicator-exit hook
    uses, and a trial still holding one after that records nothing new this cycle. A fresh
    candidate decision that is not a signal, or that signals the SAME side
    ``context["macd_rsi_real_decision"]`` already did this cycle, records nothing -- there is
    nothing this trial would have done differently.
    """
    key = row["key"]
    if key not in tier_promotion.TUNABLE_KEYS.get(MACD_RSI_STRATEGY, ()):
        return
    bar_stage = context.get("bar_stage")
    if bar_stage is None or getattr(bar_stage, "mode", "off") != "on":
        return
    proposed_value = row["proposed_value"]
    if proposed_value is None:
        return
    series = bar_stage.trading_series("1m", now)
    bars = [] if series is None else list(series.bars)
    profile = _macd_rsi_profile(config, key, float(proposed_value))

    open_rows = open_candidate_rows(conn, MACD_RSI_STRATEGY, key, proposed_value)
    for open_row in open_rows:
        opened_at = _parse_iso(open_row["cycle_at"])
        side = open_row["direction"]
        if opened_at is None or side not in ("call", "put"):
            continue
        exit_read = macd_rsi_exit_reading(side, bars, opened_at=opened_at, now=now,
                                          profile=profile)
        if exit_read.fired is True:
            _settle_macd_rsi_candidate(conn, open_row, bars=bars, now=now, profile=profile)

    if open_candidate_rows(conn, MACD_RSI_STRATEGY, key, proposed_value):
        return  # still (or again) holding one; at most one open trial at a time

    candidate_decision = macd_rsi_evaluate_bars(bars, profile, now)
    if not candidate_decision.is_signal:
        return

    real_decision = context.get("macd_rsi_real_decision")
    real_fired_same_side = (
        real_decision is not None
        and bool(getattr(real_decision, "is_signal", False))
        and getattr(real_decision, "side", None) == candidate_decision.side
    )
    if real_fired_same_side:
        return  # identical decision -- this trial would have done nothing different

    record_candidate_fire(
        conn, strategy=MACD_RSI_STRATEGY, key=key, proposed_value=float(proposed_value),
        cycle_at=now, occ_symbol=None, direction=candidate_decision.side,
        entry_price=candidate_decision.reading.close, quantity=1)


register_candidate_handler(MACD_RSI_STRATEGY, _macd_rsi_candidate_handler)


# -------------------------------------------------------------------- strategy_space's own handler
#
# Different in kind from the two handlers above: strategy_space's two tunable keys
# (`strategy_space_bound_z`, `strategy_space_min_fold_fraction`) feed `tbot.shadow_learning.strategy_space.
# evidence.gate`, a STATISTICAL test over many sides' historical samples, not a contract-
# selection parameter the way opening_drive's and macd_rsi's own keys are. Nudging `z` or the
# fold fraction does not change WHICH contract a fire would buy; it can only change WHETHER a
# side clears the gate at all. So this handler re-gates every side that fired this cycle with
# the proposed value substituted, and records a fire only when a side's status FLIPS against
# the real decision's own verdict this cycle -- never a priced hypothetical trade.
#
# **A status flip is not a trade, stated plainly.** `occ_symbol`/`entry_price` are always
# `None` for this strategy's rows (CLAUDE.md section 2: unknown is not zero -- no quote is ever
# read here), and `status` stays `'open'` forever: there is no entry price and no held contract
# to mark to market and resolve to WIN/LOSS the way opening_drive's and macd_rsi's priced lots
# can. Resolving what a parameter-gated STATISTICAL verdict "would have earned" needs a
# different mechanism entirely (replaying a side's own FUTURE fires under the candidate gate and
# grading those outcomes) -- a real, scoped follow-up this module does not attempt.
# `candidate_verdict("strategy_space", ...)` will honestly stay `REVIEW` with "insufficient
# sample (0 < 30)" for both of strategy_space's keys until that exists, the same honest "ships
# real, tested infrastructure that produces nothing actionable yet" pattern `tbot.learning.
# model_proposed_books` and `tbot.learning.parameter_tuner` already establish, not a bug here.


def _strategy_space_direction(side: str) -> str:
    """The same mapping ``tbot.shadow_learning.strategy_space.live._direction`` already gives every other
    reader of this concept: ``"up"`` for a call, ``"down"`` for a put."""
    return "up" if side == "call" else "down"


def _pick_strategy_space_flip(flips: list[tuple]) -> tuple:
    """When more than one side flipped status this cycle, which ONE the schema's single row
    records. An ELIGIBLE candidate outranks a non-eligible one (the more actionable finding),
    then the lowest ``(strategy_id, side)`` wins, so the same inputs always pick the same one.
    """
    def sort_key(item: tuple) -> tuple:
        fire, _real, candidate = item
        return (0 if candidate.status == "ELIGIBLE" else 1, fire.strategy_id, fire.side)

    return sorted(flips, key=sort_key)[0]


def _strategy_space_candidate_handler(conn: sqlite3.Connection, config: dict, now: dt.datetime,
                                      row: sqlite3.Row, context: Mapping[str, object]) -> None:
    """strategy_space's own candidate handler (TRADE-LEARNING-LOOP Phase 4).

    Reads only ``context["strategy_space_runtime"]`` (the process's one ``StrategySpaceRuntime``,
    wired by ``Application._run_parameter_candidates`` exactly as ``self.strategy_space`` already
    is everywhere else) and that runtime's already-computed cycle (``runtime.cycle``) and
    already-cached backtest samples (``runtime.evidence.cached_side_samples``) -- no fresh fetch,
    no refit, no live quote. A no-op when: no runtime is in context; the runtime's cached cycle
    is not THIS ``now`` (never graded against the wrong cycle's data); or nothing fired this cycle
    (nothing to re-gate).
    """
    key = row["key"]
    tunable = tier_promotion.TUNABLE_KEYS.get(STRATEGY_SPACE_STRATEGY, ())
    if key not in tunable:
        return
    runtime = context.get("strategy_space_runtime")
    if runtime is None:
        return
    cyc = getattr(runtime, "cycle", None)
    if cyc is None or cyc.at != now:
        return
    if not cyc.fires:
        return  # nothing fired this cycle; nothing to re-gate

    proposed_value = row["proposed_value"]
    if proposed_value is None:
        return
    bound_z_key, min_fold_fraction_key = tunable
    settings = cyc.settings
    z = proposed_value if key == bound_z_key else settings.bound_z
    min_fold_fraction = (proposed_value if key == min_fold_fraction_key
                         else settings.min_fold_fraction)

    flips: list[tuple] = []
    for fire in cyc.fires:
        real_ev = cyc.table.get((fire.strategy_id, fire.side))
        if real_ev is None or real_ev.tier is None:
            continue  # NO_EVIDENCE: nothing cached to re-gate against
        cached = runtime.evidence.cached_side_samples(fire.strategy_id, fire.side, real_ev.tier)
        if cached is None:
            continue
        candidate_ev = strategy_space_evidence.gate(
            cached.samples, strategy_id=fire.strategy_id, side=fire.side, tier=real_ev.tier,
            units=real_ev.units, z=z, min_trades=settings.min_trades,
            fold_means=cached.fold_means, min_fold_fraction=min_fold_fraction,
            fold_counts=cached.fold_counts, window_first=real_ev.window_first,
            window_last=real_ev.window_last)
        if candidate_ev.status != real_ev.status:
            flips.append((fire, real_ev, candidate_ev))

    if not flips:
        return

    fire, real_ev, candidate_ev = _pick_strategy_space_flip(flips)
    if len(flips) > 1:
        log.info("strategy-space candidate %s=%s: %d side(s) flipped status this cycle; "
                 "recording only %s %s (%s -> %s); the schema holds one row a cycle",
                 key, proposed_value, len(flips), fire.strategy_id, fire.side,
                 real_ev.status, candidate_ev.status)

    record_candidate_fire(
        conn, strategy=STRATEGY_SPACE_STRATEGY, key=key, proposed_value=float(proposed_value),
        cycle_at=now, occ_symbol=None, direction=_strategy_space_direction(fire.side),
        entry_price=None, quantity=1)


register_candidate_handler(STRATEGY_SPACE_STRATEGY, _strategy_space_candidate_handler)


# ------------------------------------------------------------------------- long_term's own handler
#
# The paper-trading strategy's own candidate test (TRADE-LEARNING-LOOP Phase 4). Calls
# long_term's own PURE entry/exit functions a second time (`tbot.paper_trading.compute.long_term.
# pick_contract`, `tbot.paper_trading.risk.long_term_exits.decide`) with ONLY the proposed key overridden, on
# this cycle's already-computed inputs -- never a fresh fetch, never a live order. Every
# tunable key routes to exactly one side: `long_term_target_dte` to the entry picker
# (`ENTRY_KEYS`), `long_term_stop_fraction`/`long_term_take_profit_fraction` to the exit
# ladder (`EXIT_KEYS`), matching `tier_promotion.TUNABLE_KEYS[LONG_TERM]` exactly.
#
# **Wiring (not done by this build, stated plainly rather than rushed).** Unlike
# opening_drive's and macd_rsi's own handlers, `Application._run_parameter_candidates` does
# NOT build a `context["long_term_context"]` yet: the exit-side inputs
# (`LongTermCandidateContext.mark`/`sellable`/`quote_age_s`/`real_exit_reason`, ...) are local
# variables inside `Engine._run_exits`'s own per-position loop, never stored anywhere this
# method could read back -- building them would mean either a second read of the engine's
# private position/quote-lookup internals (`Engine._held_quote_map`, `Engine._is_long_term_lot`)
# under time pressure, on the one strategy placing real paper orders, or a change to the real
# exit loop to persist them -- either is real, separately-scoped work this build does not
# attempt. Until `context["long_term_context"]` is wired, this handler is a documented no-op
# (see its own early return below), the same honest "registered so the registry's shape is
# complete and testable today, but produces nothing live yet" pattern strategy_space's own
# handler above already uses for an analogous reason.

ENTRY_KEYS: frozenset[str] = frozenset({"long_term_target_dte"})
EXIT_KEYS: frozenset[str] = frozenset(
    {"long_term_stop_fraction", "long_term_take_profit_fraction"})
"""Which of ``long_term``'s own tunable keys (``tier_promotion.TUNABLE_KEYS["long_term"]``)
route to the entry picker versus the exit ladder. A key in neither set is refused rather than
guessed into one side."""


@dataclass(frozen=True, slots=True)
class LongTermCandidateContext:
    """Everything the ``long_term`` candidate handler may read about ONE real cycle.
    Read-only: every field is a value the real cycle already computed, handed through
    unchanged. The handler builds its OWN config copy (``dict(context.config)``) before
    touching any key, exactly as ``tbot.learning.parameter_tuner`` never mutates the config it
    reads either.

    Entry-side fields mirror what ``app._long_term_intents`` already computes for its own
    cycle; exit-side fields mirror what ``Engine._run_exits`` already computes per open
    position before calling ``tbot.paper_trading.risk.long_term_exits.decide``. Unused fields default to
    ``None``/empty so a caller that only has one side's inputs this cycle need not fabricate
    the other.
    """

    now: dt.datetime
    asof: dt.date
    config: Mapping[str, object]

    # Entry side.
    snapshot: object = None
    direction: str | None = None
    held: Collection[str] = ()
    cooled_off: Mapping[str, object] | None = None
    real_entry_occ_symbol: str | None = None
    """The OCC symbol the REAL cycle's own picker chose this cycle (with the SHIPPED config),
    or ``None`` if it chose nothing. A read-only comparison value."""

    # Exit side: one already-open long_term lot, if any.
    occ_symbol: str | None = None
    entry_price: float | None = None
    quantity: int = 1
    mark: float | None = None
    sellable: float | None = None
    opened_at: dt.datetime | None = None
    expiry: dt.date | None = None
    printed_bid: float | None = None
    quote_age_s: float | None = None
    next_event_date: dt.date | None = None
    real_exit_reason: str | None = None
    """``str(decision.reason)`` from the REAL cycle's own ``long_term_exits.decide`` call for
    this lot this cycle, or ``None`` when the book holds no long_term lot. A read-only
    comparison value."""


def _long_term_record_fire(conn: sqlite3.Connection, *, key: str, proposed_value: float,
                           cycle_at: dt.datetime, occ_symbol: str | None,
                           direction: str | None, entry_price: float | None, quantity: int,
                           status: str, resolution: str | None = None,
                           pnl_dollars: float | None = None,
                           resolved_at: dt.datetime | None = None) -> None:
    """Idempotent write to ``strategy_parameter_candidate`` for ``long_term``. A resubmitted
    fire for the same ``(strategy, key, proposed_value, cycle_at)`` REPLACES the row, never
    piling up beside it. Separate from :func:`record_candidate_fire` above because an exit-side
    fire resolves IMMEDIATELY (status, resolution, pnl_dollars and resolved_at all set in the
    same write) where that generic helper always writes ``status='open'``."""
    if cycle_at.tzinfo is None:
        raise ValueError("_long_term_record_fire: cycle_at must be timezone-aware")
    cycle_at_iso = cycle_at.astimezone(dt.UTC).isoformat()
    recorded_at = dt.datetime.now(dt.UTC).isoformat()
    resolved_iso = None if resolved_at is None else resolved_at.astimezone(dt.UTC).isoformat()
    with write_lock():
        conn.execute(
            "INSERT INTO strategy_parameter_candidate (strategy, key, proposed_value, "
            "cycle_at, market_date, occ_symbol, direction, entry_price, quantity, status, "
            "resolution, pnl_dollars, resolved_at, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(strategy, key, proposed_value, cycle_at) DO UPDATE SET "
            "occ_symbol=excluded.occ_symbol, direction=excluded.direction, "
            "entry_price=excluded.entry_price, quantity=excluded.quantity, "
            "status=excluded.status, resolution=excluded.resolution, "
            "pnl_dollars=excluded.pnl_dollars, resolved_at=excluded.resolved_at, "
            "recorded_at=excluded.recorded_at",
            (LONG_TERM, key, float(proposed_value), cycle_at_iso,
             market_date(cycle_at).isoformat(), occ_symbol, direction,
             entry_price, int(quantity), status, resolution, pnl_dollars, resolved_iso,
             recorded_at))
        conn.commit()


def _long_term_find_quote(quotes: Sequence[object], occ_symbol: str) -> object | None:
    for q in quotes:
        if getattr(q, "occ_symbol", None) == occ_symbol:
            return q
    return None


def _long_term_entry_candidate(conn: sqlite3.Connection, key: str, proposed_value: float,
                               context: LongTermCandidateContext) -> None:
    """Would a different ``long_term_target_dte`` have picked a DIFFERENT contract this
    cycle, out of the SAME survivors the real picker saw?

    ``target_dte`` affects only :func:`pick_contract`'s ranking among contracts that already
    cleared every hard constraint (dte band, side, delta band, liquidity, cost cap) -- never
    which contracts survive those constraints. An entry fire stays ``status='open'``: there is
    no real fill to price it against yet, only a hypothetical one, so it is checked again on a
    LATER cycle by :func:`_resolve_long_term_candidates`, against that later cycle's own fresh
    chain.
    """
    if context.direction not in ("up", "down"):
        return
    quotes = list(getattr(context.snapshot, "quotes", None) or ())
    if not quotes:
        return
    hypothetical_config = dict(context.config)
    hypothetical_config[key] = proposed_value
    hypothetical_profile = long_term_profile_from_config(hypothetical_config)
    hyp_quote = pick_contract(
        quotes, context.direction, asof=context.asof, config=hypothetical_config,
        profile=hypothetical_profile, held=context.held, cooled_off=context.cooled_off)
    hyp_occ = getattr(hyp_quote, "occ_symbol", None)
    if hyp_quote is None or hyp_occ == context.real_entry_occ_symbol:
        # No pick, or the identical pick the real cycle already made: nothing this
        # candidate would have done differently, so nothing to record.
        return
    cost = contract_cost(hyp_quote)
    if cost is None:
        return
    _long_term_record_fire(
        conn, key=key, proposed_value=proposed_value, cycle_at=context.now,
        occ_symbol=hyp_occ, direction=context.direction, entry_price=hyp_quote.ask,
        quantity=1, status="open")


def _resolve_long_term_candidates(conn: sqlite3.Connection,
                                  context: LongTermCandidateContext) -> None:
    """Check every OPEN entry-side ``long_term`` candidate against THIS cycle's real chain,
    and close out any whose own (real-config, never the hypothetical one) exit rule would now
    sell it.

    Resolved with the real exit profile, deliberately: an entry-side candidate's hypothesis is
    only "a different contract would have been picked", never "a different exit rule would
    apply to it" -- once hypothetically bought, it is held exactly as the live strategy holds
    anything else. A contract no longer in this cycle's chain, or a row with no readable
    cycle_at, is left ``open`` for a later cycle, exactly as a real held position with no quote
    this cycle holds rather than exits blind.
    """
    quotes = list(getattr(context.snapshot, "quotes", None) or ())
    if not quotes:
        return
    rows = conn.execute(
        "SELECT id, cycle_at, occ_symbol, entry_price, quantity "
        "FROM strategy_parameter_candidate "
        "WHERE strategy = ? AND key = ? AND status = 'open'",
        (LONG_TERM, "long_term_target_dte")).fetchall()
    for row in rows:
        occ = row["occ_symbol"]
        entry_price = row["entry_price"]
        if not occ or entry_price is None:
            continue
        opened_at = _parse_iso(row["cycle_at"])
        if opened_at is None:
            continue
        quote = _long_term_find_quote(quotes, occ)
        if quote is None:
            continue
        mark = quote.mid
        sellable = sellable_mark(mark, quote)
        # Exit-side: the whole book's age, never the band (DATA-AGE-BAND; CLASSIFIED in
        # tests/test_an_exit_was_aged_over_the_neighbours_of_an_unstamped_row.py).
        quote_age_s = context.snapshot.quote_age_for(quote, unstamped_scope="whole_book")
        decision = long_term_exits.decide(
            now=context.now, entry_price=float(entry_price), mark=mark, sellable=sellable,
            opened_at=opened_at, expiry=quote.expiry, config=context.config,
            next_event_date=context.next_event_date, printed_bid=quote.bid,
            quote_age_s=quote_age_s)
        if not decision.should_close:
            continue
        bid_used = fresh_printed_bid(sellable, quote.bid, quote_age_s, ExitRules())
        resolution = pnl = None
        if bid_used is not None:
            pnl = (bid_used - float(entry_price)) * 100.0 * int(row["quantity"] or 1)
            resolution = "WIN" if pnl > 0 else "LOSS"
        with write_lock():
            conn.execute(
                "UPDATE strategy_parameter_candidate SET status = 'resolved', "
                "resolution = ?, pnl_dollars = ?, resolved_at = ? WHERE id = ?",
                (resolution, pnl, context.now.astimezone(dt.UTC).isoformat(), row["id"]))
            conn.commit()


def _long_term_exit_already_fired(conn: sqlite3.Connection, *, key: str,
                                  proposed_value: float, occ_symbol: str) -> bool:
    """Has a hypothetical exit already been recorded for THIS held lot, at this key and
    value, on any earlier cycle?

    INTEGRATION-AUDIT-9NOV (found 9 Nov 2026): without this check,
    :func:`_long_term_exit_candidate` resolved immediately on every cycle the hypothetical
    exit condition held, with ``cycle_at`` (unique per cycle) as part of its idempotency key --
    so one lot held across 30 consecutive cycles where a tighter hypothetical stop stayed
    breached wrote 30 separate ``resolved`` rows, each counted as its own independent trade.
    The 30-trade Phase 4 floor would then be cleared by ONE held lot in about 30 minutes,
    never by 30 real, separate trades. Scoped to ``occ_symbol``, not just ``(key,
    proposed_value)``: a genuinely later, different lot must still get its own fresh chance
    to fire -- this only suppresses repeats of the SAME lot's own scenario."""
    row = conn.execute(
        "SELECT 1 FROM strategy_parameter_candidate WHERE strategy = ? AND key = ? "
        "AND proposed_value = ? AND occ_symbol = ? AND status = 'resolved' LIMIT 1",
        (LONG_TERM, key, float(proposed_value), occ_symbol)).fetchone()
    return row is not None


def _long_term_exit_candidate(conn: sqlite3.Connection, key: str, proposed_value: float,
                              context: LongTermCandidateContext) -> None:
    """Would a different ``long_term_stop_fraction``/``long_term_take_profit_fraction`` have
    sold the strategy's OWN currently-open lot THIS cycle, when the real one did not (or vice
    versa)?

    Resolves IMMEDIATELY, never ``status='open'``: unlike an entry pick, a hypothetical sale's
    price is already this cycle's own fresh printed bid -- there is nothing a later cycle could
    add. A hypothetical verdict that would also HOLD is not recorded: there is no hypothetical
    fill to price, so nothing is independently testable about it yet.

    Fires AT MOST ONCE per held lot per (key, proposed_value) -- see
    :func:`_long_term_exit_already_fired`. The condition staying true for as long as the lot
    is held is the SAME scenario playing out again, not 30 independent trades.
    """
    if context.occ_symbol is None or context.entry_price is None:
        return
    if _long_term_exit_already_fired(conn, key=key, proposed_value=proposed_value,
                                     occ_symbol=context.occ_symbol):
        return
    hypothetical_config = dict(context.config)
    hypothetical_config[key] = proposed_value
    hyp_decision = long_term_exits.decide(
        now=context.now, entry_price=context.entry_price, mark=context.mark,
        sellable=context.sellable, opened_at=context.opened_at, expiry=context.expiry,
        config=hypothetical_config, next_event_date=context.next_event_date,
        printed_bid=context.printed_bid, quote_age_s=context.quote_age_s)
    if not hyp_decision.should_close:
        return
    hyp_reason = str(hyp_decision.reason)
    if hyp_reason == context.real_exit_reason:
        return
    bid_used = fresh_printed_bid(context.sellable, context.printed_bid, context.quote_age_s,
                                 ExitRules())
    if bid_used is None:
        return
    quantity = context.quantity or 1
    pnl = (bid_used - context.entry_price) * 100.0 * quantity
    resolution = "WIN" if pnl > 0 else "LOSS"
    _long_term_record_fire(
        conn, key=key, proposed_value=proposed_value, cycle_at=context.now,
        occ_symbol=context.occ_symbol, direction=None, entry_price=context.entry_price,
        quantity=quantity, status="resolved", resolution=resolution, pnl_dollars=pnl,
        resolved_at=context.now)


def _long_term_candidate_handler(conn: sqlite3.Connection, config: dict, now: dt.datetime,
                                 row: sqlite3.Row, context: Mapping[str, object]) -> None:
    """long_term's own candidate handler (TRADE-LEARNING-LOOP Phase 4).

    Dispatches internally by ``key``: an entry-side key tests the picker
    (:func:`_long_term_entry_candidate`), an exit-side key tests the exit ladder
    (:func:`_long_term_exit_candidate`); either way, this strategy's own open entry
    candidates are checked for resolution first. A no-op when ``context["long_term_context"]``
    is absent (this cycle built no long_term inputs to compare against) or ``key`` is not one
    of ``long_term``'s own tunable keys.
    """
    key = row["key"]
    if key not in tier_promotion.TUNABLE_KEYS.get(LONG_TERM, ()):
        return
    ctx = context.get("long_term_context")
    if ctx is None:
        return
    proposed_value = row["proposed_value"]
    if proposed_value is None:
        return
    try:
        _resolve_long_term_candidates(conn, ctx)
    except Exception:
        log.exception("long_term candidate resolution failed; no real position or order is "
                      "affected")
    try:
        if key in ENTRY_KEYS:
            _long_term_entry_candidate(conn, key, float(proposed_value), ctx)
        elif key in EXIT_KEYS:
            _long_term_exit_candidate(conn, key, float(proposed_value), ctx)
    except Exception:
        log.exception("long_term candidate handler failed for key=%r; no real position or "
                      "order is affected", key)


register_candidate_handler(LONG_TERM, _long_term_candidate_handler)
