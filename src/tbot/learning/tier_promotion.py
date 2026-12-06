"""The shadow-to-paper promotion gate: is a strategy eligible, computed, never flipped.

Dashboard/shadow-learning redesign (5 Nov 2026, docs/audit/research/dashboard-and-shadow-
learning-redesign-2026-11-05.md section 6). Deliberately **not**
``tbot.learning.promotion``, which already exists and means something unrelated: the
real-money-switch project's ``PROMOTED_PATHS``/``PromotionBook`` (30+ independent REAL trades
at ONE real venue, gating ``TBOT_MONEY=real``). This module never imports from, or writes to,
that one, and nothing in that module reads this one. Confirmed before this was written: the
only hit for "promotion" in ``src`` outside that module is this docstring.

**What this module does, and does not, do.** It answers one question --
:func:`compute_eligibility` -- from the strategy's own recorded shadow history: has it cleared
5 trading days AND 30 graded shadow trades (whichever takes longer), an 80% win rate, and an
average P&L of at least $0, all measured over every graded trade since its CURRENT parameter
version started. It never writes a strategy's tier, never calls a broker, and never ranks one
strategy's bid for a human's attention against another's -- those are the confirm-click/
notification/ranking pieces of the redesign (section 6, build steps 3-4), explicitly a LATER,
separate build. Calling :func:`compute_eligibility` is free of side effects; the only write in
this module is :func:`bump_parameter_version`, an explicit, auditable action -- never inferred
from a config diff -- that a human or a build script calls when a strategy's own dials change.

**Data source.** Every number comes from the EXISTING ``shadow_prediction`` table
(``tbot.storage.shadow``) -- no new table for the trade data itself, per the redesign doc.
``opening_drive``, ``macd_rsi``, ``long_term`` and ``signal_desk``'s five sub-signals all flow
through the engine's one shared candidate-evaluation loop every cycle (confirmed by reading
``engine.py``'s per-candidate loop and ``app.py``'s proposer wiring, not assumed), so every one
of their fires -- traded or not -- lands in ``shadow_prediction``, tagged by
``meta["strategy"]`` -- except ``long_term``'s, which since SEGREGATION Group E (11 Nov 2026)
land in its own identically-shaped ``long_term_prediction``; :func:`_graded_rows` reads each
strategy from the table its tags route to (``tbot.storage.shadow.prediction_table_for``).

**signal_desk is one indivisible unit.** Its five sub-signals (``conviction``, ``momentum``,
``mean_reversion``, ``macd_cross``, ``negative_gamma``) share one scoring loop with no
code-level separation (the architecture audit's finding #7), so they are graded TOGETHER here:
every row tagged with any of :data:`tbot.shadow_learning.compute.signal_desk.LIVE_SIGNALS` counts toward
``signal_desk``'s one eligibility number, never five separate ones.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import sqlite3
from collections.abc import Mapping

from tbot.compute.timeto import market_date
from tbot.market_calendar import is_trading_day
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
from tbot.storage.db import write_lock
from tbot.storage.shadow import (
    PredictionRow,
    all_degraded_windows,
    load_shadow_predictions,
    prediction_table_for,
)

log = logging.getLogger(__name__)

__all__ = [
    "ENTRY_MATCH_TOLERANCE_S",
    "FILLED_ENTRY_DEFINITION",
    "MIN_AVG_PNL_DOLLARS",
    "MIN_TRADES",
    "MIN_TRADING_DAYS",
    "MIN_WIN_RATE",
    "RISK_ALLOWED_DEFINITION",
    "STRATEGIES",
    "STRATEGY_MODE_KEYS",
    "STRATEGY_OF_TUNABLE_KEY",
    "STRATEGY_TAGS",
    "TUNABLE_KEYS",
    "EligibilitySnapshot",
    "bump_parameter_version",
    "compute_eligibility",
    "current_parameter_version",
    "definition_of",
    "promoted_strategies",
    "strategy_group_of",
    "strategy_outcomes_since_version",
    "strategy_unfilled_what_if_since_version",
    "tier_from_mode",
]

# ---------------------------------------------------------------------- strategy groups

STRATEGY_TAGS: dict[str, tuple[str, ...]] = {
    # The literal string each proposer stamps into `OrderIntent.meta["strategy"]` and
    # therefore into `shadow_prediction.signal` -- read directly from the source
    # (`shadow_learning.compute.opening_drive.STRATEGY`, `shadow_learning.compute.macd_rsi.STRATEGY`,
    # `paper_trading.compute.long_term.LONG_TERM`), not retyped from memory, except that those
    # three constants are not imported here: each is a one-word literal identical to the dict
    # key itself, and importing three whole proposer modules just to re-read a string this
    # module already names would be the heavier, not the safer, choice.
    # `LIVE_SIGNALS` is different -- five names that could change -- so that one IS imported,
    # never hand-typed, the same discipline `tbot.learning.promotion.ALL_PATHS` documents for
    # its own, unrelated, list of paths.
    "opening_drive": ("opening_drive",),
    "macd_rsi": ("macd_rsi",),
    "long_term": ("long_term",),
    "signal_desk": tuple(LIVE_SIGNALS),
}
"""Every strategy this gate knows, and which `shadow_prediction.signal` value(s) belong to it.

`test_strategy_tags_is_the_only_place_a_shadow_signal_is_mapped_to_a_strategy_group` is the
guard that nothing else in this codebase re-derives this mapping by hand.
"""

STRATEGIES: tuple[str, ...] = tuple(STRATEGY_TAGS)

_TAG_TO_STRATEGY: dict[str, str] = {
    tag: strategy for strategy, tags in STRATEGY_TAGS.items() for tag in tags
}

TUNABLE_KEYS: dict[str, tuple[str, ...]] = {
    "opening_drive": ("opening_drive_move_threshold",),
    "macd_rsi": ("macd_rsi_rsi_low", "macd_rsi_rsi_high", "macd_rsi_adx_flat"),
    "long_term": ("long_term_stop_fraction", "long_term_take_profit_fraction",
                  "long_term_target_dte"),
    "signal_desk": ("signal_desk_mean_reversion_rsi_low", "signal_desk_mean_reversion_rsi_high",
                     "signal_desk_macd_cross_floor"),
}
"""Which single knob(s) each strategy may ever receive a parameter-tuner proposal for.

Lives here, not in ``tbot.learning.parameter_tuner`` where it originated (7 Nov 2026), because
``tbot.storage.config_sync`` -- a module reachable from the live/paper order path through
``tbot.capital`` (A4, 8 Nov 2026; audit 2026-11-07 section 3.5) -- needs to know which settings
keys these are, and ``parameter_tuner`` itself must stay structurally unreachable from that
path (``tests/test_parameter_tuner_cannot_reach_the_live_desk.py``). ``tier_promotion`` is
already imported from the live order path (``tbot.engine``) and imports nothing back from
``parameter_tuner``, so this is the one place both sides can read it from without creating
that edge. ``parameter_tuner`` re-exports this name unchanged, so nothing that already reads
``parameter_tuner.TUNABLE_KEYS`` needs to change.

Never a key outside this list, and never a key in ``lab_gates.NEVER_LOOSENED``'s category (the
cost gate, the fill model, the fee schedule, R6, the sample floor, the kill switch) for ANY
strategy, by construction: none of those keys appear here. Every key here already has an
operator-reviewed bound in ``tbot.storage.config_table.BOUNDS`` -- checked by
``test_every_tunable_key_has_a_bound``, not assumed.

``signal_desk``'s three keys (CONSOLE-RELIABILITY, 13 Nov 2026) are its first ever: three of its
five sub-signals (``momentum``, ``negative_gamma``, ``conviction``) still have no independent
knob of their own and stay out of this list for the reason this module's own docstring gives
(finding #7) -- but ``mean_reversion``'s own RSI band and ``macd_cross``'s own strength floor
are signal_desk-only numbers nothing else reads (unlike the shared ``Regime`` object
``momentum``/``negative_gamma`` depend on), so a per-strategy nudge has a real, independent knob
to attach to for these two. A proposal for any of the three is still graded against
``signal_desk``'s one shared eligibility number (:data:`STRATEGY_TAGS`'s own "one indivisible
unit" rule, above) -- these keys change what one of the five sub-signals computes, never which
rows count toward the strategy's own promotion gate.
"""

STRATEGY_OF_TUNABLE_KEY: dict[str, str] = {
    key: strategy for strategy, keys in TUNABLE_KEYS.items() for key in keys
}
"""The reverse of :data:`TUNABLE_KEYS`: which strategy a settings key belongs to, or absent
if the key is not one of these strategies' own tunable knobs. Used by
``tbot.storage.config_sync`` to decide, when a settings row is actually written, whether that
key's strategy needs :func:`bump_parameter_version` called."""


def strategy_group_of(tag: str | None) -> str | None:
    """Which strategy group a raw `shadow_prediction.signal` / `OrderIntent.meta["strategy"]`
    tag belongs to, or ``None`` for a tag this gate does not recognise.

    The one function that knows signal_desk's five sub-signal tags all mean "signal_desk" --
    every other reader of this fact (the engine's real-order gate included) calls this rather
    than re-deriving it, which is what makes signal_desk's indivisibility a structural property
    instead of a convention five different call sites could drift apart on.
    """
    return _TAG_TO_STRATEGY.get(tag) if tag else None


# ---------------------------------------------------------------------- the shared tier mechanism
#
# Section 10 finding #8: ONE mechanism, not two. The tier (shadow/paper) a strategy is in lives
# nowhere but the settings-row config system every other dial in this project already uses --
# `opening_drive_mode`, `macd_rsi_mode`, `signal_desk_mode`, `long_term_mode`
# (`config.PROPOSER_TIER_MODES`, new, TIER-PROMOTION). There is no second table recording
# "which strategy is promoted": reading
# `config` fresh IS reading the tier fresh, because `config` itself is rebuilt from the
# settings table, the environment and the built-in defaults at every boot
# (`tbot.config.load_config`) -- never cached in memory across a restart, which is exactly
# what `Engine.promoted_strategies` (`engine.py`) needs and gets for free by calling
# :func:`promoted_strategies` below rather than holding a dict of its own.

STRATEGY_MODE_KEYS: dict[str, str] = {
    "opening_drive": "opening_drive_mode",
    "macd_rsi": "macd_rsi_mode",
    "signal_desk": "signal_desk_mode",
    "long_term": "long_term_mode",
}
"""Every strategy's own config key for its act/shadow mode. One key each, `signal_desk`
included -- its five sub-signals share this ONE key, never five, which is what makes "one
sub-signal places real orders while the others stay shadow" structurally impossible rather
than merely undocumented."""


def tier_from_mode(mode: object) -> str:
    """``"paper"`` for the mode that may place a real order, ``"shadow"`` for everything else.

    Mirrors every mode-reading pattern already in this codebase (`exit_trend_mode`, ...): an
    unreadable value is never read as the nearest permissive one.
    Only the exact string ``"act"`` reads as ``"paper"``; anything else -- ``"shadow"``, a typo,
    ``None``, a number -- reads as ``"shadow"``, the reading that cannot order.
    """
    return "paper" if mode == "act" else "shadow"


def promoted_strategies(config: Mapping[str, object]) -> dict[str, str]:
    """Every strategy's current tier (``"shadow"`` or ``"paper"``), read fresh from ``config``.

    The one function `Engine.promoted_strategies` calls. Takes the config dict directly rather
    than a connection, because the tier lives in settings rows / `TBOT_*` lines / built-in
    defaults -- the same config system every other dial in this project reads -- not in a
    database this module would otherwise need to be handed.
    """
    return {strategy: tier_from_mode(config.get(key))
            for strategy, key in STRATEGY_MODE_KEYS.items()}


# ---------------------------------------------------------------------- the gate's own numbers

MIN_TRADING_DAYS = 5
"""CLAUDE.md section 5's point-in-time floor meets the operator's own "5 trading days" --
whichever of this and :data:`MIN_TRADES` takes longer binds (redesign doc section 6)."""

MIN_TRADES = 30
"""CLAUDE.md section 5: "nothing adapts below its sample floor. Thirty observations minimum.\""""

MIN_WIN_RATE = 0.80
"""The operator's own number, stated three times (redesign doc section 6)."""

MIN_AVG_PNL_DOLLARS = 0.0
"""The builder's safety floor under the win-rate rule (redesign doc section 6): an 80% win rate
whose losers are catastrophic is not promoted on the win rate alone. Resolved by this build's own
brief at exactly $0.00, not a fuzzy "strongly negative" -- a strategy breaking even or better,
on average, over its whole graded window."""


@dataclasses.dataclass(frozen=True, slots=True)
class EligibilitySnapshot:
    """One strategy's promotion eligibility, computed fresh -- never stored, never cached.

    **``trades`` for ``long_term`` changed meaning (LEARN-3).** From Mon 23 Nov 2026 16:00 ET (the
    first tuner pass after the 20/21 Nov go-live restart) a ``long_term`` graded trade is a
    prediction row whose entry order FILLED; before it, every risk-allowed resolved row counted.
    On the live ledger of 20 Nov that is 59 graded rows becoming 29 (win rate 67.8% becoming
    55.2%) and the tuner's independent windows 18 becoming 17, so a series of ``trades`` or of
    ``independent_n`` is NOT visibly broken across the date, and the proposal history keeps no
    definition version. ``trade_definition`` says which definition this count was made under;
    ``unfilled_what_if`` how many rows were left out.
    """

    strategy: str
    parameter_version: int
    window_started_at: dt.datetime | None
    """The instant the current window's clock starts counting from. ``None`` only when the
    strategy has never had a single graded shadow fire yet -- there is no clock to read."""
    trading_days: int
    trades: int
    wins: int
    losses: int
    unknown: int
    win_rate: float | None
    avg_pnl_dollars: float | None
    eligible: bool
    reasons: tuple[str, ...]
    """Why NOT eligible, one sentence per unmet criterion. Empty when eligible."""
    unfilled_what_if: int = 0
    """How many resolved ``long_term`` what-if rows of this window had no filled entry order and
    are NOT in ``trades`` (LEARN-3). 0 for a strategy that places no real order from a shadow
    row. A count of rows, never of trades."""
    trade_definition: str = "risk_allowed_resolved"
    """What ``trades`` counts: :data:`FILLED_ENTRY_DEFINITION` for a strategy that places an order
    from its prediction row (``long_term``, from the 23 Nov 2026 break), else
    :data:`RISK_ALLOWED_DEFINITION`."""


def current_parameter_version(conn: sqlite3.Connection, strategy: str
                              ) -> tuple[int, dt.datetime | None]:
    """The strategy's current (version, started_at), or ``(1, None)`` if never bumped.

    Version 1 with no ``started_at`` means "every graded row this strategy has ever produced
    counts" -- there is no sibling row yet to cut the window at.
    """
    row = conn.execute(
        "SELECT version, started_at FROM strategy_parameter_version "
        "WHERE strategy = ? ORDER BY version DESC LIMIT 1",
        (strategy,),
    ).fetchone()
    if row is None:
        return 1, None
    version, started_at_raw = row[0], row[1]
    started_at = _parse_iso(started_at_raw)
    return int(version), started_at


def bump_parameter_version(conn: sqlite3.Connection, strategy: str, *,
                           now: dt.datetime, reason: str | None = None) -> int:
    """Record a new parameter version for ``strategy``, starting its eligibility window over.

    CLAUDE.md section 1: ``now`` must be tz-aware -- a naive datetime is an error, not a
    default-to-UTC. Returns the new version number. Idempotent in effect, not in call count:
    calling this twice records two version bumps (two real parameter changes an operator meant
    to make), never collapses into one -- a caller that only wants "bump once for this change"
    is responsible for not calling it twice, the same discipline every other write path in this
    project leaves to its one caller rather than guessing at from here.
    """
    if strategy not in STRATEGY_TAGS:
        raise ValueError(f"{strategy!r} is not a known strategy ({sorted(STRATEGY_TAGS)})")
    if now.tzinfo is None:
        raise ValueError("bump_parameter_version: now must be tz-aware")
    current, _ = current_parameter_version(conn, strategy)
    new_version = current + 1
    conn.execute(
        "INSERT INTO strategy_parameter_version "
        "(strategy, version, started_at, reason, recorded_at) VALUES (?, ?, ?, ?, ?)",
        (strategy, new_version, now.isoformat(), reason,
         dt.datetime.now(dt.UTC).isoformat()),
    )
    conn.commit()
    return new_version


def _parse_iso(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    try:
        value = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return value if value.tzinfo is not None else None


def strategy_outcomes_since_version(conn: sqlite3.Connection,
                                     strategy: str) -> list[PredictionRow]:
    """Every row counted toward ``strategy``'s CURRENT parameter version's own evidence --
    point-in-time-gated at that version's ``started_at``, degraded periods excluded, fires
    that could never have been bought for real excluded. The exact same cut
    :func:`compute_eligibility` uses, exposed publicly (TRADE-LEARNING-LOOP, 7 Nov 2026) so a
    second reader -- ``tbot.learning.parameter_tuner`` -- reuses it rather than re-deriving
    point-in-time gating a second time, which CLAUDE.md section 5 treats as the one rule a
    second implementation is most likely to get subtly wrong.

    **A break in the ``long_term`` series (LEARN-3).** From Mon 23 Nov 2026 16:00 ET (the first
    tuner pass after the 20/21 Nov go-live restart) a ``long_term`` graded trade here is a row
    whose entry order FILLED; before it, every risk-allowed row counted, filled or not. Measured
    on the live ledger on 20 Nov, the same rows give 18 independent windows and 8 wins under the old
    definition and 17 windows and 9 wins under the new one (59 graded rows become 29; 31 resolved
    rows are left out): the series is NOT visibly broken, and ``strategy_parameter_proposal_history``
    keeps no definition version, so a later reader cannot tell the two apart. Read nothing across
    that date as one series. ``compute_eligibility(...).trade_definition`` says which definition a
    count was made under. The other strategies are unchanged.
    """
    if strategy not in STRATEGY_TAGS:
        raise ValueError(f"{strategy!r} is not a known strategy ({sorted(STRATEGY_TAGS)})")
    _, started_at = current_parameter_version(conn, strategy)
    return _graded_rows(conn, strategy, window_start=started_at)


def strategy_unfilled_what_if_since_version(conn: sqlite3.Connection,
                                            strategy: str) -> int | None:
    """How many resolved, risk-allowed rows of ``strategy``'s CURRENT window had NO filled entry
    order, and so are not in :func:`strategy_outcomes_since_version` (LEARN-3; L-5 (a), 21 Nov 2026).

    The same window and the same rows as that function, split the other way, so a reader that says
    "N independent trades" can say beside it how many what-if rows were left out. A count of ROWS,
    never of trades or windows. ``0`` for a strategy that places no order from a prediction row
    (its rows are what-ifs by design: there is nothing to leave out). ``None`` when the order
    ledger cannot be read: unknown is not zero, and the rows are then not KNOWN to be unfilled.
    Record only: nothing that gates anything reads it."""
    if strategy not in STRATEGY_TAGS:
        raise ValueError(f"{strategy!r} is not a known strategy ({sorted(STRATEGY_TAGS)})")
    if strategy not in ORDER_PLACING_STRATEGIES:
        return 0                # no entry order exists for its rows: nothing to leave out, no read
    if _filled_entry_orders(conn, strategy) is None:
        return None
    _, started_at = current_parameter_version(conn, strategy)
    return len(_split_graded_rows(conn, strategy, window_start=started_at)[1])


ENTRY_MATCH_TOLERANCE_S = 2.0
"""How far apart, in seconds, a ``long_term`` prediction row and its entry order may be and still
be the same fire (LEARN-3). Measured on the live ledger on 20 Nov 2026: all 29 filled entry orders
matched a row at exactly 0.0 s (the row and the order are written from one cycle's clock), and so
did 30 cancelled ones; the one risk-allowed row that had no order of its own was 60.16 s from
another order for the same contract."""

FILLED_ENTRY_DEFINITION = "filled_entry"
"""``EligibilitySnapshot.trade_definition`` of a strategy whose graded trade is a prediction row
with a filled entry order (:data:`ORDER_PLACING_STRATEGIES`, from the 23 Nov 2026 break)."""

RISK_ALLOWED_DEFINITION = "risk_allowed_resolved"
"""``EligibilitySnapshot.trade_definition`` of every other strategy, and of ``long_term`` before the
break: a resolved prediction row that cleared the risk rules."""

ORDER_PLACING_STRATEGIES: frozenset[str] = frozenset({"long_term"})
"""The strategies whose prediction rows stand for a real (paper) entry order, so a row is a trade
only if that order filled. Spelled out, not imported from ``tbot.paper_trading.compute.long_term``
(see :data:`STRATEGY_TAGS`). The shadow strategies place no order from a shadow row: their rows
are what-ifs by design and are counted as they always were."""


def definition_of(strategy: str) -> str:
    """The definition of a graded trade ``strategy``'s counts are made under (LEARN-3)."""
    return FILLED_ENTRY_DEFINITION if strategy in ORDER_PLACING_STRATEGIES else (
        RISK_ALLOWED_DEFINITION)


def _filled_entry_orders(conn: sqlite3.Connection, strategy: str
                         ) -> dict[str, list[dt.datetime]] | None:
    """``{occ_symbol: [submitted_at, ...]}`` of every order of ``strategy`` that has an entry fill
    (a fill of quantity above zero), or ``None`` when the ledger cannot be read.

    One order is one entry, however many partial fills it has. The contract comes from the fill's
    own contract row, never from a headline text. The strategy is the order's own
    ``meta.strategy`` (an exit order carries none, and another strategy's order is not this
    one's). ``None`` is "unknown", which the caller must not read as "filled"."""
    try:
        # Under the write lock, as every other reader of the ledger's shared connection is
        # (`ledger_join._decision_of_order`: two statements on one connection at once gave rows
        # with the wrong shape). Reentrant, so a caller that holds it already is not blocked.
        with write_lock():
            found = conn.execute(
                "SELECT e.order_id, c.occ_symbol, e.occurred_at "
                "  FROM fill f "
                "  JOIN order_events e ON e.order_id = f.order_id AND e.seq = 0 "
                "  JOIN option_contract c ON c.contract_id = f.contract_id "
                " WHERE f.qty > 0 AND json_valid(e.payload_json) "
                "   AND json_extract(e.payload_json, '$.meta.strategy') = ?",
                (strategy,)).fetchall()
    except sqlite3.Error:
        log.warning("tier_promotion: the order ledger could not be read, so no %s prediction "
                    "row can be shown to have had a filled entry order; none is counted",
                    strategy, exc_info=True)
        return None
    by_occ: dict[str, list[dt.datetime]] = {}
    seen: set[str] = set()
    for order_id, occ, occurred_at in found:
        if order_id in seen:
            continue
        seen.add(order_id)
        try:
            at = dt.datetime.fromisoformat(occurred_at)
        except (TypeError, ValueError):
            continue
        if at.tzinfo is None:
            continue
        by_occ.setdefault(occ, []).append(at)
    return by_occ


def _split_by_filled_entry(conn: sqlite3.Connection, strategy: str,
                           rows: list[PredictionRow]
                           ) -> tuple[list[PredictionRow], list[PredictionRow]]:
    """``(rows that had a filled entry order, rows that did not)``, for a strategy that places
    orders from its prediction rows; every row is "filled" for one that does not.

    A row matches an order for the same contract no more than :data:`ENTRY_MATCH_TOLERANCE_S`
    away, and one order is the entry of one row (the nearest first), so two what-if rows of one
    cycle cannot both be one order's trade. An unreadable ledger matches nothing: unknown is not
    a trade. Cancelled orders and rows with no order at all are the second list."""
    if strategy not in ORDER_PLACING_STRATEGIES:
        return rows, []
    orders = _filled_entry_orders(conn, strategy)
    if orders is None:
        return [], list(rows)
    kept: list[PredictionRow] = []
    unfilled: list[PredictionRow] = []
    for row in sorted(rows, key=lambda r: r.cycle_at):
        candidates = orders.get(row.occ_symbol, [])
        best = None
        for index, at in enumerate(candidates):
            gap = abs((at - row.cycle_at).total_seconds())
            if gap <= ENTRY_MATCH_TOLERANCE_S and (best is None or gap < best[0]):
                best = (gap, index)
        if best is None:
            unfilled.append(row)
        else:
            del candidates[best[1]]
            kept.append(row)
    return kept, unfilled


def _graded_rows(conn: sqlite3.Connection, strategy: str, *,
                 window_start: dt.datetime | None) -> list[PredictionRow]:
    """See :func:`_split_graded_rows`: the rows that count."""
    return _split_graded_rows(conn, strategy, window_start=window_start)[0]


def _split_graded_rows(conn: sqlite3.Connection, strategy: str, *,
                       window_start: dt.datetime | None
                       ) -> tuple[list[PredictionRow], list[PredictionRow]]:
    """Every row counted toward ``strategy``'s eligibility: this strategy's own tag(s), inside
    the current parameter window, cleared the same entry gates a real order would, resolved,
    and not inside a period CLAUDE.md section 5 says is excluded (an outage is not a market
    condition). For ``long_term``, the one strategy that places a real order from a prediction
    row, a row is a trade only if its entry order FILLED (LEARN-3, 20 Nov 2026); the second list
    returned is the rows that passed every other test and had no filled entry order.

    Pre-filtered at the SQL/date layer by ``load_shadow_predictions(start=...)`` for the common
    case (a window spanning many days), then cut exactly at ``window_start``'s own instant here
    -- the date-level pre-filter alone would admit a few hours of the cutoff day BEFORE the
    parameter change, which is exactly the leak CLAUDE.md section 5's point-in-time rule exists
    to stop.
    """
    tags = STRATEGY_TAGS[strategy]
    # One calendar day EARLIER than the window's own Eastern market date, never the UTC
    # instant's bare `.date()` -- `load_shadow_predictions`'s `start` filters on the Eastern
    # `market_date` column, and a UTC cutoff near midnight Eastern can read a day early or
    # late. This is only ever a coarse, SAFE pre-filter: erring a day early can only admit a
    # few extra rows, which the exact `row.cycle_at < window_start` check below still removes;
    # erring a day late could silently drop real ones, which is the mistake this margin exists
    # to rule out.
    start_date = (market_date(window_start) - dt.timedelta(days=1)
                  if window_start is not None else None)
    # Each tag's rows live in ONE table (SEGREGATION Group E, 11 Nov 2026): `long_term`'s in
    # `long_term_prediction`, every other strategy's in `shadow_prediction`. Read from the
    # table(s) this strategy's own tags route to, never only the shared one -- reading only that
    # would report `long_term` as zero graded trades, not as unread.
    rows = [row for table in sorted({prediction_table_for(tag) for tag in tags})
            for row in load_shadow_predictions(conn, start=start_date, table=table)]
    windows = all_degraded_windows(conn)
    kept: list[PredictionRow] = []
    for row in rows:
        if row.signal not in tags:
            continue
        if not row.risk_allowed:
            # Finding #10: a fire that could never have been bought for real is not a graded
            # trade for promotion purposes, win or lose.
            continue
        if not row.resolved:
            # Excluded, never counted as a loss and never left pending (finding #5's intent for
            # this gate specifically): an unresolved row simply is not in `kept` yet.
            continue
        if window_start is not None and row.cycle_at < window_start:
            continue
        when = row.outcome_at
        if when is not None and when.tzinfo is not None and any(w.covers(when) for w in windows):
            # An outage is not a market condition (CLAUDE.md section 5).
            continue
        kept.append(row)
    return _split_by_filled_entry(conn, strategy, kept)


def _trading_days_elapsed(window_start_date: dt.date, today: dt.date) -> int:
    """Distinct exchange trading days from ``window_start_date`` through ``today``, inclusive.

    From the exchange calendar (`tbot.market_calendar.is_trading_day`), never a hard-coded
    list (CLAUDE.md section 1) -- a quiet day with no fire still advances this clock; only a
    graded trade advances :data:`EligibilitySnapshot.trades`.
    """
    if today < window_start_date:
        return 0
    count = 0
    day = window_start_date
    one_day = dt.timedelta(days=1)
    while day <= today:
        if is_trading_day(day):
            count += 1
        day += one_day
    return count


def compute_eligibility(conn: sqlite3.Connection, strategy: str, *,
                        now: dt.datetime) -> EligibilitySnapshot:
    """Is ``strategy`` eligible for promotion right now, computed fresh from its shadow record.

    Re-run this every cycle (section 11: "the eligibility check re-runs every cycle, not once")
    -- it is a pure read, no state of its own, so calling it again costs a query and nothing
    else. ``now`` must be tz-aware.
    """
    if strategy not in STRATEGY_TAGS:
        raise ValueError(f"{strategy!r} is not a known strategy ({sorted(STRATEGY_TAGS)})")
    if now.tzinfo is None:
        raise ValueError("compute_eligibility: now must be tz-aware")

    version, bumped_at = current_parameter_version(conn, strategy)

    # The window starts at the LATER of the current parameter version's own start and the
    # strategy's first-ever graded fire -- a version never bumped has no cutoff of its own, so
    # the clock starts at the first graded row this strategy has, not at "registration"
    # (section 11). Found from the SAME filtered set `_graded_rows` otherwise returns, for one
    # self-consistent definition of "this strategy's activity has begun" rather than two that
    # could disagree.
    probe_start = bumped_at
    probe_rows, probe_unfilled = _split_graded_rows(conn, strategy, window_start=probe_start)
    if not probe_rows and probe_start is None:
        window_start = None
    elif probe_start is not None:
        window_start = probe_start
    else:
        window_start = min(r.cycle_at for r in probe_rows)
        probe_rows, probe_unfilled = _split_graded_rows(conn, strategy,
                                                        window_start=window_start)

    if window_start is None:
        return EligibilitySnapshot(
            strategy=strategy, parameter_version=version, window_started_at=None,
            trading_days=0, trades=0, wins=0, losses=0, unknown=0, win_rate=None,
            avg_pnl_dollars=None, eligible=False,
            reasons=("no graded shadow fire has been recorded for this strategy yet",),
            unfilled_what_if=len(probe_unfilled), trade_definition=definition_of(strategy))

    graded = [r for r in probe_rows if r.resolution in ("WIN", "LOSS")]
    unknown = len(probe_rows) - len(graded)
    wins = sum(1 for r in graded if r.resolution == "WIN")
    losses = len(graded) - wins
    trades = len(graded)
    win_rate = (wins / trades) if trades else None
    pnl_values = [r.pnl_dollars if r.pnl_dollars is not None else 0.0 for r in graded]
    avg_pnl = (sum(pnl_values) / len(pnl_values)) if pnl_values else None

    # Both ends on the Eastern market date (CLAUDE.md section 1; LEARN-9, 20 Nov 2026). The
    # window start is a tz-aware instant stored in UTC or Eastern; its bare ``.date()`` is the
    # UTC date when it is stored in UTC, which is the NEXT day from 19:00 EST (20:00 EDT) on, and
    # the clock started a day late for any bump or first fire after that hour.
    today = market_date(now)
    trading_days = _trading_days_elapsed(market_date(window_start), today)

    reasons: list[str] = []
    if trading_days < MIN_TRADING_DAYS:
        reasons.append(f"only {trading_days} of {MIN_TRADING_DAYS} trading days since this "
                       "window started")
    if trades < MIN_TRADES:
        reasons.append(f"only {trades} of {MIN_TRADES} graded shadow trades")
    if win_rate is None or win_rate < MIN_WIN_RATE:
        rate_text = "no graded trades" if win_rate is None else f"{win_rate:.1%}"
        reasons.append(f"win rate {rate_text} is below the {MIN_WIN_RATE:.0%} bar")
    if avg_pnl is None or avg_pnl < MIN_AVG_PNL_DOLLARS:
        avg_text = "no graded trades" if avg_pnl is None else f"${avg_pnl:,.2f}"
        reasons.append(f"average P&L {avg_text} is below the "
                       f"${MIN_AVG_PNL_DOLLARS:,.2f} floor")

    return EligibilitySnapshot(
        strategy=strategy, parameter_version=version, window_started_at=window_start,
        trading_days=trading_days, trades=trades, wins=wins, losses=losses, unknown=unknown,
        win_rate=win_rate, avg_pnl_dollars=avg_pnl, eligible=not reasons,
        reasons=tuple(reasons), unfilled_what_if=len(probe_unfilled),
        trade_definition=definition_of(strategy))
