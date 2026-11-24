"""Storage for the forward shadow loop's predictions (tbot.learning.shadow).

One row per (cycle instant, occ_symbol): what the bot would have done, whether
the risk rules allowed it, and -- once the hold has elapsed and the
option-book recorder (``tbot.storage.option_book``) has a snapshot near the
exit instant -- what actually happened.

Idempotent on the natural key ``(cycle_at, occ_symbol)``, the same way every
other write in this repository is: a retried cycle or a restart replaces the
row rather than duplicating it (``INSERT ... ON CONFLICT DO UPDATE``, not
``DO NOTHING``, because a resolved row must be able to record its outcome on
a second pass).

Local disk (SQLite) is the primary store, matching the rest of this module's
package. Nothing here reaches Postgres; the mirror is a separate, optional
concern and this table is small enough (a double handful of rows a session)
that it does not need one to be useful.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "ARM_SIGNALS",
    "CONFIDENCE_REFUSAL_RULE",
    "CONFIDENCE_REFUSAL_SIGNAL",
    "COUNTERFACTUAL_SIGNALS",
    "DEGRADED_JOIN_S",
    "DESK_BELOW_BAR_RULE",
    "DESK_BELOW_BAR_SIGNALS",
    "DESK_BLOCKED_MARKERS",
    "DETECTS",
    "EXIT_EARLY_GRACE_S",
    "HOST_GAP_DETECTS",
    "HOST_GAP_MARKER",
    "LONG_TERM_FEATURES_TABLE",
    "LONG_TERM_PREDICTION_TABLE",
    "LONG_TERM_SIGNAL",
    "LONG_TERM_SIZING_TABLE",
    "PREDICTION_TABLES",
    "REFUSAL_DETAIL_CHARS",
    "RICH_LIFTED_SIGNAL",
    "RICH_SKIP_RULE",
    "SHADOW_PREDICTION_TABLE",
    "DegradedWindow",
    "GradedShadowRecord",
    "LongTermSplit",
    "PredictionRow",
    "SignalRecord",
    "TimestampRepair",
    "UnresolvedRows",
    "all_degraded_windows",
    "arm_rows_by_market_date",
    "arm_slot_taken",
    "candidate_columns",
    "count_arm_rows",
    "count_signal_rows",
    "degraded_windows",
    "desk_below_bar_signal",
    "graded_by_signal",
    "has_prediction",
    "load_arm_sessions",
    "load_context",
    "load_decision_features",
    "load_shadow_predictions",
    "load_sizing_overlay",
    "move_long_term_rows",
    "normalise_prediction_timestamps",
    "pending_predictions",
    "prediction_table_for",
    "record_resolved_shadow_prediction",
    "record_shadow_candidate",
    "resolve_prediction",
    "rows_by_market_date",
    "unresolved_due_times",
]

# ---------------------------------------------------------------- which table a row belongs in
#
# SEGREGATION Group E (11 Nov 2026, docs/SEGREGATION-PLAN-2026-11-11.md): `long_term`, the one
# strategy placing real (paper) orders, keeps its own forward record in its own tables, and the
# shadow strategies keep theirs in `shadow_prediction` and its siblings -- the operator's ask,
# "separate tables, no overlap, each side only ever touches its own". Every write and every
# per-signal read in this module goes through :func:`prediction_table_for`, so there is one place
# that decides, never a second copy of the rule.

LONG_TERM_SIGNAL = "long_term"
"""``tbot.paper_trading.compute.long_term.LONG_TERM``, spelled here rather than imported: importing the live
proposer would put it into the import closure of every shadow-learning module that reads this
storage, which ``tests/test_shadow_auto_promotion_cannot_reach_long_term.py`` forbids.
``tests/test_long_term_prediction_readers.py`` holds the two equal."""

SHADOW_PREDICTION_TABLE = "shadow_prediction"
LONG_TERM_PREDICTION_TABLE = "long_term_prediction"
PREDICTION_TABLES = (SHADOW_PREDICTION_TABLE, LONG_TERM_PREDICTION_TABLE)
"""Every table a :class:`PredictionRow` can be read from. A table name reaches SQL text only
after it has been checked against this tuple."""

LONG_TERM_FEATURES_TABLE = "long_term_decision_features"
LONG_TERM_SIZING_TABLE = "long_term_sizing_overlay"

_INSERT_INTO: dict[str, str] = {
    SHADOW_PREDICTION_TABLE: "INSERT INTO shadow_prediction (",
    LONG_TERM_PREDICTION_TABLE: "INSERT INTO long_term_prediction (",
}
"""The head of every row-creating statement into each prediction table, spelled out per table
rather than formatted from a variable: the writer guard
(``tests/test_every_table_the_schema_creates_has_a_writer_the_bot_reaches.py``) reads a table's
writers from literal SQL, and a table name held in a variable reads as no writer at all."""

_SIZING_INSERT_INTO: dict[str, str] = {
    "shadow_sizing_overlay": "INSERT INTO shadow_sizing_overlay (",
    LONG_TERM_SIZING_TABLE: "INSERT INTO long_term_sizing_overlay (",
}
"""The same, for the two sizing-overlay tables; also the set a sizing write may name."""


def prediction_table_for(signal: str | None) -> str:
    """The one table a prediction of ``signal`` is written to and read from.

    ``long_term`` -> ``long_term_prediction``; every other signal, an unknown one and ``None``
    included -> ``shadow_prediction``, the table every shadow reader already reads.
    """
    return LONG_TERM_PREDICTION_TABLE if signal == LONG_TERM_SIGNAL else SHADOW_PREDICTION_TABLE


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    """Does the ledger hold this table? ``False`` on any error: a reader opened on a store
    that has not been migrated onto this build reads what it can, never raises."""
    try:
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                           (name,)).fetchone()
    except sqlite3.Error:
        return False
    return row is not None

RICH_LIFTED_SIGNAL = "opening_drive_rich_lifted"
"""The ``signal`` of a counterfactual row: a contract the opening drive WOULD have proposed with
its rich-expiry skip lifted (LEARN-RICH-SHADOW).

It is its own signal name and never ``opening_drive``, so :func:`graded_by_signal`, the report
and every other per-signal reader keeps it apart from the strategy's own record by construction.
A reader that must NOT see it (a count of what the risk rules refused, the age of the newest
real candidate) excludes it by this name; ``tests/test_learn_rich_shadow.py`` lists every
reader of ``shadow_prediction`` and holds each to one of the two."""

RICH_SKIP_RULE = "RICH_SKIP"
"""The ``refusing_rule`` of a counterfactual row. Not a risk rule's code: nothing in
``tbot.risk`` can emit it, so a row carrying it can never be mistaken for a candidate a risk rule
refused."""

CONFIDENCE_REFUSAL_SIGNAL = "opening_drive_confidence_refused"
"""The ``signal`` of a counterfactual row: the contract the opening drive would have proposed
had its ``earned_confidence`` cleared the acting threshold (OPENING-DRIVE-SHADOW-GAP, 9 Nov
2026). ``_opening_drive_intents`` returns ``[]`` the instant this gate refuses -- before
``select_contract`` ever runs -- so on a cycle (or, as confirmed live 9 Nov, every cycle for 11
straight days) where this is the reason nothing was proposed, the forward shadow loop recorded
nothing at all: `shadow_prediction` and `shadow_decision_features` went dark for a reason that
was never a data problem, just an unrecorded one. Its own signal name, never ``opening_drive``,
for the same reason :data:`RICH_LIFTED_SIGNAL` is one: so every per-signal reader of this table
keeps the real strategy's record apart from this counterfactual by construction."""

EXIT_EARLY_GRACE_S = 120.0
"""How far BEFORE the due time a book snapshot may sit and still be "the exit" of a graded what-if (LEARN-5, 20 Nov
2026). Two cycles at the 60 s cadence. ``tbot.learning.shadow.resolve_due`` grades only inside
``[-EXIT_EARLY_GRACE_S, +tolerance]`` seconds of the due time; :attr:`PredictionRow.graded_before_hold_ended` reads
the same constant. It lives here, beside the row, so the grading window and the marker cannot drift apart.
Rollback: set it to ``DEFAULT_EXIT_TOLERANCE_S`` (900), which restores the old symmetric window exactly."""

REFUSAL_DETAIL_CHARS = 1000
"""How much of a refusal or stage sentence the ledger's ``rejection.detail`` keeps (S-C3, 20 Nov 2026).

It was 400, and 72% of the drive's notes (259 of 361 cycles on 20 Nov, 227 of 335 on 19 Nov) were longer, so the
end-of-day review read them as "unknown, text clipped". The longest drive sentence in the log of 18 to 20 Nov
was 685 characters, so 1,000 keeps the whole sentence with room for a longer chart clause. **One value, named
once:** ``tbot.app._REFUSAL_DETAIL_CHARS`` is this constant (hunk H5) and the review's ``CLIP_LIMIT`` is this
constant. ``rejection``'s natural key holds ``as_of`` (the cycle's own clock) beside the detail, so a longer cut
cannot duplicate a row: a retry cuts at one length and writes the same key, and a restart does not re-emit an earlier
cycle's notes. Every ledger written before the raise holds notes cut at exactly 400, which the
review still reads as clipped (``eod_review.LEGACY_CLIP_LIMIT``)."""

CONFIDENCE_REFUSAL_RULE = "CONFIDENCE_BELOW_THRESHOLD"
"""The ``refusing_rule`` of a :data:`CONFIDENCE_REFUSAL_SIGNAL` row. Not a risk rule's code --
nothing in ``tbot.risk`` can emit it -- so a row carrying it can never be mistaken for a
candidate a risk rule refused; it was refused one stage earlier, by the proposer's own
calibrated confidence, before a risk decision was ever evaluated."""

ARM_SIGNALS = ("opening_drive_arm_N0", "opening_drive_arm_L1", "opening_drive_arm_L2")
"""The ``signal`` of an ARM row (LEARN-RICH-SHADOW 2): the contract the opening drive WOULD have
taken, on the cycle it first fired in a session, with the cost gate, the spread rule and the
rich-expiry skip lifted. One row per arm per session per direction. Never ``opening_drive``;
every reader that must not see them excludes them by these names."""

DESK_BELOW_BAR_SIGNALS = (
    "conviction_below_bar", "conviction_inverted_below_bar",
    "momentum_below_bar", "momentum_inverted_below_bar",
    "mean_reversion_below_bar", "mean_reversion_inverted_below_bar",
    "macd_cross_below_bar", "macd_cross_inverted_below_bar",
    "negative_gamma_below_bar", "negative_gamma_inverted_below_bar",
)
"""The ``signal`` of a signal-desk WHAT-IF row (DESK-SHADOW-BAR, 18 Nov 2026): the contract the
desk would have picked for a view whose actable reading is at or over the shadow bar and under
the shared acting bar. One name per desk tag and per mirror, ``f"{tag}_below_bar"``.

Literal here, never built from ``tbot.shadow_learning.compute.signal_desk.LIVE_SIGNALS``: the
desk imports ``tier_promotion``, which imports the engine, so a storage import of the desk is a
cycle waiting to happen. ``tests/test_desk_what_if_rows_are_counterfactual.py`` pins the ten
names to the desk's own roster, so a signal added to the desk fails the build until it is added
here. Never a name in any ``tier_promotion.STRATEGY_TAGS`` list: a what-if graded at a bar of
0.08 must not count toward a desk that trades only at 0.33."""

DESK_BELOW_BAR_RULE = "BELOW_SHADOW_BAR"
"""The ``refusing_rule`` of a :data:`DESK_BELOW_BAR_SIGNALS` row. Not a risk rule's code --
nothing in ``tbot.risk`` can emit it -- so a row carrying it can never be mistaken for a
candidate a risk rule refused; it was never offered to a risk rule, because the desk's own
shared bar stopped it one stage earlier."""

COUNTERFACTUAL_SIGNALS = (RICH_LIFTED_SIGNAL, *ARM_SIGNALS, CONFIDENCE_REFUSAL_SIGNAL,
                          *DESK_BELOW_BAR_SIGNALS)
"""Every signal that is a counterfactual: written, graded and read apart from the bot's own
record. A reader of ``shadow_prediction`` that computes a statement about what the bot proposed
excludes exactly these."""


def desk_below_bar_signal(tag: str) -> str | None:
    """The what-if signal name for one desk tag (``macd_cross`` -> ``macd_cross_below_bar``), or
    ``None`` for a tag that is not one of the desk's ten. Never builds a name that is not in
    :data:`DESK_BELOW_BAR_SIGNALS`."""
    name = f"{tag}_below_bar"
    return name if name in DESK_BELOW_BAR_SIGNALS else None


@dataclass(frozen=True, slots=True)
class PredictionRow:
    """One recorded shadow prediction, read back from disk."""

    id: int
    cycle_at: dt.datetime
    market_date: dt.date
    rank: int
    occ_symbol: str
    right: str
    strike: float
    expiry: dt.date
    dte: int | None
    entry_price: float | None
    bid: float | None
    ask: float | None
    mid: float | None
    delta: float | None
    gamma: float | None
    theta: float | None
    vega: float | None
    iv: float | None
    spot: float | None
    spot_source: str | None
    signal: str | None
    confidence: float | None
    hold_hours: float | None
    risk_allowed: bool
    refusing_rule: str | None
    quantity: int
    resolve_after: dt.datetime
    resolved: bool
    resolution: str | None
    exit_at: dt.datetime | None
    exit_price: float | None
    exit_source: str | None
    pnl_dollars: float | None
    pnl_pct: float | None
    table: str = SHADOW_PREDICTION_TABLE
    """Which table this row was read from (:data:`PREDICTION_TABLES`). ``id`` numbers each
    table on its own, so ``(table, id)`` -- never ``id`` alone -- names one row."""

    @property
    def graded_before_hold_ended(self) -> bool:
        """True when the row was graded on a snapshot more than :data:`EXIT_EARLY_GRACE_S` before its hold ended.

        **The marker of a break in the what-if series (LEARN-5, 20 Nov 2026).** Rows graded before the build that
        carries LEARN-5 were graded on the snapshot nearest the due time within plus or minus 900 s, so one could be
        graded up to 15 minutes early (``long_term_prediction`` row 1595: due 15:32:02, graded on 15:20:13, +110%). Rows
        graded after it never are. A row for which this is true was therefore graded by the OLD rule and would be graded
        differently, or ``UNKNOWN``, by the new one; a reader that pools old and new grades (tier promotion, the tuner,
        the council inputs) can filter on it instead of guessing. ``False`` when the row has no exit time: unknown is
        not early. Read-only; no learner reads it yet.
        """
        if self.exit_at is None or self.resolve_after is None:
            return False
        try:
            return self.exit_at < self.resolve_after - dt.timedelta(seconds=EXIT_EARLY_GRACE_S)
        except TypeError:                                   # a naive stamp on one side: not placed, not marked
            return False

    @property
    def outcome_at(self) -> dt.datetime | None:
        """The instant this prediction's outcome was taken from the book.

        ``exit_at`` when one was written, and the instant it was DUE when it
        was not -- an unresolved row still has a place on the timeline, and
        that place is what decides whether it landed inside a window where the
        desk could not act. ``None`` only when neither stamp parses, which the
        caller counts rather than guesses at.
        """
        return self.exit_at or self.resolve_after


def _parse_dt(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(raw)
    except ValueError:
        return None


def _row_to_prediction(row: sqlite3.Row,
                       table: str = SHADOW_PREDICTION_TABLE) -> PredictionRow:
    return PredictionRow(
        id=int(row["id"]),
        cycle_at=_parse_dt(row["cycle_at"]),
        market_date=dt.date.fromisoformat(row["market_date"]),
        rank=int(row["rank"]),
        occ_symbol=row["occ_symbol"],
        right=row["right"],
        strike=float(row["strike"]),
        expiry=dt.date.fromisoformat(row["expiry"]),
        dte=row["dte"],
        entry_price=row["entry_price"],
        bid=row["bid"], ask=row["ask"], mid=row["mid"],
        delta=row["delta"], gamma=row["gamma"], theta=row["theta"],
        vega=row["vega"], iv=row["iv"],
        spot=row["spot"], spot_source=row["spot_source"],
        signal=row["signal"], confidence=row["confidence"],
        hold_hours=row["hold_hours"],
        risk_allowed=bool(row["risk_allowed"]),
        refusing_rule=row["refusing_rule"],
        quantity=int(row["quantity"]),
        resolve_after=_parse_dt(row["resolve_after"]),
        resolved=bool(row["resolved"]),
        resolution=row["resolution"],
        exit_at=_parse_dt(row["exit_at"]),
        exit_price=row["exit_price"],
        exit_source=row["exit_source"],
        pnl_dollars=row["pnl_dollars"],
        pnl_pct=row["pnl_pct"],
        table=table,
    )


def record_shadow_candidate(conn: sqlite3.Connection, *,
                            cycle_at: dt.datetime, market_date: dt.date,
                            rank: int, occ_symbol: str, root: str | None,
                            right: str, strike: float, expiry: dt.date,
                            dte: int | None, entry_price: float | None,
                            bid: float | None, ask: float | None,
                            mid: float | None, delta: float | None,
                            gamma: float | None, theta: float | None,
                            vega: float | None, iv: float | None,
                            spot: float | None, spot_source: str | None,
                            signal: str | None, confidence: float | None,
                            hold_hours: float, risk_allowed: bool,
                            refusing_rule: str | None, quantity: int,
                            resolve_after: dt.datetime,
                            context: Mapping[str, object] | None = None,
                            arm_context: Mapping[str, object] | None = None,
                            features: Mapping[str, object] | None = None,
                            sizing_overlay: Mapping[str, object] | None = None) -> bool:
    """Write one ranked candidate. Idempotent on ``(cycle_at, occ_symbol)``.

    ``False`` when the key is already held by a DIFFERENT ``signal``: the
    first strategy to claim a contract in a cycle keeps it (see the comment
    at the write).

    ``context`` (LEARN-RICH-SHADOW) is what the row's own reason to exist was
    measured on -- ``rich_premium``, ``rich_band``, ``richness``,
    ``limit_basis``, ``limit_shift`` -- written to the sibling
    ``shadow_prediction_context`` in the same lock and only when this
    prediction was itself written. ``None`` (every caller before it existed)
    writes nothing there and the statement above is the statement it always
    was. A failure to write the context is logged and does NOT cost the
    prediction: the row is the evidence, the context is its annotation.

    ``features`` (RAW-FEATURE-CAPTURE, 7 Nov 2026) is the raw decision-time reading the
    proposing signal actually computed -- the `od_*`/`mr_*`/`volume`/`open_interest` keys
    ``_write_decision_features`` reads -- written to the sibling ``shadow_decision_features``
    the same way ``context`` is: same lock, same condition, same "annotation, not evidence"
    rule on a write failure.

    ``sizing_overlay`` (VOL-SIZING-OVERLAY, 8 Nov 2026) is the hypothetical volatility-aware
    quantity for this same candidate -- the ``iv_used``/``vol_aware_quantity``/``basis`` keys
    ``_write_sizing_overlay`` reads -- written to the sibling ``shadow_sizing_overlay``, same
    lock, same condition, same annotation rule. It changes no order and no quantity anywhere;
    it is a measurement recorded beside the real decision, never a substitute for it.

    ``arm_context`` (LEARN-RICH-SHADOW 2) marks an ARM row and is the opposite: the session
    slot in ``shadow_arm_session`` -- unique on ``(market_date, signal, right)`` -- is claimed
    FIRST, in the same lock, and a slot already held means the session already has this arm
    for this direction: nothing is written and ``False`` is returned, so a restart on the same
    session, or a loop that fires every minute, writes one row. The slot is released again if
    the prediction itself is then declined.

    ``ON CONFLICT ... DO UPDATE`` rather than ``DO NOTHING``: a cycle retried
    before this row's own resolution touches nothing new, but the columns
    themselves (what the candidate looked like) must be free to be rewritten
    by a cleaner replay without ever duplicating the row or disturbing a
    resolution already written by :func:`resolve_prediction`.

    **Which table** (SEGREGATION Group E, 11 Nov 2026): :func:`prediction_table_for` --
    ``long_term_prediction`` for a ``long_term`` candidate, ``shadow_prediction`` for every
    other. A ``long_term`` row's ``features`` go to ``long_term_decision_features`` and its
    ``sizing_overlay`` to ``long_term_sizing_overlay``, never to the shared siblings.
    """
    table = prediction_table_for(signal)
    long_term = table == LONG_TERM_PREDICTION_TABLE
    now = utcnow_iso()
    # STORED IN UTC. These columns are compared as TEXT by SQLite, and an ISO
    # string does not sort by instant across offsets: the engine's clock is
    # Eastern, so `2026-09-18T11:54:00-04:00` sorted before a UTC
    # `2026-09-18T14:40:00+00:00` although it is 15:54 UTC and therefore later.
    # Every prediction read as due the moment it was written and resolved inside
    # its own cycle. Found 2026-09-18 in the sibling `signal_reading` table,
    # where the same defect scored a signal and its own mirror both wrong --
    # an impossibility, which is what made it visible.
    #
    # A NAIVE stamp is refused, never stored. It used to be written through
    # unchanged, and then `pending_predictions` placed it at UTC and scored it
    # while `_placeable` called the same row undated -- one row, two answers.
    # A naive datetime is an error, not a default-to-UTC. Logged and `False`,
    # never raised: the only caller (`learning.shadow.record_forward_cycle`)
    # counts the return and must never raise. Unreachable from production --
    # `engine.tick` stamps `result.at` in Eastern -- and 0 of 145 live rows
    # carry one (read-only, 2026-09-23).
    if cycle_at.tzinfo is None or resolve_after.tzinfo is None:
        log.warning("shadow prediction %s not recorded: naive timestamp "
                    "(cycle_at=%s, resolve_after=%s) has no zone to place it "
                    "in", occ_symbol, cycle_at.isoformat(),
                    resolve_after.isoformat())
        return False
    cycle_at = cycle_at.astimezone(dt.UTC)
    resolve_after = resolve_after.astimezone(dt.UTC)
    claimed = False
    try:
        with write_lock():
            if arm_context is not None:
                claimed = _claim_arm_slot(
                    conn, cycle_at=cycle_at, occ_symbol=occ_symbol, right=right,
                    signal=signal, market_date=market_date, dte=dte, context=arm_context,
                    now=now)
                if not claimed:
                    log.info("arm %s for %s %s not recorded: the session already has it",
                             signal, market_date.isoformat(), right)
                    return False
            cur = conn.execute(
                f"""{_INSERT_INTO[table]}cycle_at, market_date, rank, occ_symbol, root, right,
                      strike, expiry, dte, entry_price, bid, ask, mid, delta,
                      gamma, theta, vega, iv, spot, spot_source, signal,
                      confidence, hold_hours, risk_allowed, refusing_rule,
                      quantity, resolve_after, resolved, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)
                   ON CONFLICT(cycle_at, occ_symbol) DO UPDATE SET
                     rank=excluded.rank, root=excluded.root,
                     right=excluded.right, strike=excluded.strike,
                     expiry=excluded.expiry, dte=excluded.dte,
                     entry_price=excluded.entry_price, bid=excluded.bid,
                     ask=excluded.ask, mid=excluded.mid, delta=excluded.delta,
                     gamma=excluded.gamma, theta=excluded.theta,
                     vega=excluded.vega, iv=excluded.iv, spot=excluded.spot,
                     spot_source=excluded.spot_source, signal=excluded.signal,
                     confidence=excluded.confidence,
                     hold_hours=excluded.hold_hours,
                     risk_allowed=excluded.risk_allowed,
                     refusing_rule=excluded.refusing_rule,
                     quantity=excluded.quantity,
                     resolve_after=excluded.resolve_after
                   WHERE {table}.signal IS excluded.signal""",
                (cycle_at.isoformat(), market_date.isoformat(), rank,
                 occ_symbol, root, right, strike, expiry.isoformat(), dte,
                 entry_price, bid, ask, mid, delta, gamma, theta, vega, iv,
                 spot, spot_source, signal, confidence, hold_hours,
                 int(bool(risk_allowed)), refusing_rule, quantity,
                 resolve_after.isoformat(), now),
            )
            # A RETRY is the same candidate from the same strategy, and it
            # still updates. A different strategy on the same (cycle_at,
            # occ_symbol) is not a retry: the opening drive's and the signal
            # desk's intents reach `priced_candidates` in one list, and the
            # second overwrote the first's signal, rank and risk verdict while
            # the caller counted two rows. The `WHERE` above makes that a
            # no-op, and zero changed rows is reported as not recorded, so the
            # higher-ranked prediction keeps its attribution.
            if cur.rowcount == 0:
                log.info("shadow prediction %s at %s not recorded for %r: "
                         "already recorded this cycle for another strategy",
                         occ_symbol, cycle_at.isoformat(), signal)
                if claimed:
                    _release_arm_slot(conn, market_date=market_date, signal=signal,
                                      right=right)
                if signal in DESK_BELOW_BAR_SIGNALS:
                    _record_displaced_desk_view(
                        conn, cycle_at=cycle_at, occ_symbol=occ_symbol, signal=str(signal),
                        market_date=market_date, confidence=confidence, table=table, now=now)
                return False
            if context is not None:
                _write_context(conn, cycle_at=cycle_at, occ_symbol=occ_symbol,
                               signal=signal, market_date=market_date,
                               context=context, now=now)
            if features is not None:
                writer = (_write_long_term_decision_features if long_term
                          else _write_decision_features)
                writer(conn, cycle_at=cycle_at, occ_symbol=occ_symbol, signal=signal,
                       market_date=market_date, features=features, now=now)
            if sizing_overlay is not None:
                _write_sizing_overlay(conn, cycle_at=cycle_at, occ_symbol=occ_symbol,
                                      signal=signal, market_date=market_date,
                                      overlay=sizing_overlay, now=now,
                                      table=(LONG_TERM_SIZING_TABLE if long_term
                                             else "shadow_sizing_overlay"))
        return True
    except sqlite3.Error as exc:
        log.warning("shadow prediction not recorded: %s", exc)
        if claimed:
            try:
                with write_lock():
                    _release_arm_slot(conn, market_date=market_date, signal=signal,
                                      right=right)
            except sqlite3.Error:
                pass
        return False


def _record_displaced_desk_view(conn: sqlite3.Connection, *, cycle_at: dt.datetime, occ_symbol: str,
                                signal: str, market_date: dt.date, confidence: float | None,
                                table: str, now: str) -> None:
    """F-19a (21 Nov 2026): a desk what-if whose ``(cycle_at, occ_symbol)`` another row already holds leaves ATTRIBUTION
    only: "this desk signal also pointed at that contract in that cycle", with the signal of the row that holds it.

    Never a second graded row (it would count one trade twice) and the key is never widened: the side table has no
    entry, exit or result and nothing resolves it. Called under the write lock from the collision branch of
    :func:`record_shadow_candidate`; it is an annotation, so its failure is logged at debug and costs nothing (the
    caller reports the collision exactly as before). Idempotent on ``(cycle_at, occ_symbol, signal)``: a retried cycle
    updates its row. ``held_by_signal`` is NULL when the holder cannot be read (unknown is not "a drive row")."""
    try:
        holder = conn.execute(
            f"SELECT signal FROM {table} WHERE cycle_at = ? AND occ_symbol = ?",
            (cycle_at.isoformat(), occ_symbol)).fetchone()
        conn.execute(
            """INSERT INTO shadow_prediction_also
                 (cycle_at, occ_symbol, signal, market_date, confidence, held_by_signal, recorded_at)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(cycle_at, occ_symbol, signal) DO UPDATE SET
                 confidence = excluded.confidence, held_by_signal = excluded.held_by_signal""",
            (cycle_at.isoformat(), occ_symbol, signal, market_date.isoformat(), _number(confidence),
             None if holder is None else holder[0], now))
    except sqlite3.Error as exc:
        log.debug("shadow prediction attribution not recorded for %s at %s: %s", occ_symbol, cycle_at.isoformat(), exc)


def _claim_arm_slot(conn: sqlite3.Connection, *, cycle_at: dt.datetime, occ_symbol: str,
                    right: str, signal: str | None, market_date: dt.date, dte: int | None,
                    context: Mapping[str, object], now: str) -> bool:
    """Claim the ``(market_date, signal, right)`` slot with the arm's measurements.

    ``True`` when this call wrote the slot, ``False`` when it was already held. Called under the
    write lock. ``cycle_at`` is the key instant the prediction is stored under; the true cycle
    instant is ``context["cycle_at"]``. A number nobody could read is NULL, never 0.0.
    """
    true_at = context.get("cycle_at")
    true_iso = (true_at.astimezone(dt.UTC).isoformat()
                if isinstance(true_at, dt.datetime) and true_at.tzinfo is not None
                else cycle_at.isoformat())
    text = context.get("same_as")
    basis = context.get("limit_basis")
    cur = conn.execute(
        """INSERT INTO shadow_arm_session
             (market_date, signal, right, arm, cycle_at, key_cycle_at, occ_symbol, dte,
              abs_delta, cost, spread_dollars, spread_fraction, friction, rich_premium,
              rich_band, stages_failed, same_as, fire_move, limit_basis, recorded_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(market_date, signal, right) DO NOTHING""",
        (market_date.isoformat(), signal or "", right, str(context.get("arm") or ""),
         true_iso, cycle_at.isoformat(), occ_symbol, dte,
         _number(context.get("abs_delta")), _number(context.get("cost")),
         _number(context.get("spread_dollars")), _number(context.get("spread_fraction")),
         _number(context.get("friction")), _number(context.get("rich_premium")),
         _number(context.get("rich_band")), str(context.get("stages_failed") or "NONE"),
         None if text is None else str(text), _number(context.get("fire_move")),
         None if basis is None else str(basis), now))
    return cur.rowcount > 0


def _release_arm_slot(conn: sqlite3.Connection, *, market_date: dt.date,
                      signal: str | None, right: str) -> None:
    conn.execute("DELETE FROM shadow_arm_session WHERE market_date = ? AND signal = ? "
                 "AND right = ?", (market_date.isoformat(), signal or "", right))


def arm_slot_taken(conn: sqlite3.Connection, *, market_date: dt.date, signal: str,
                   right: str) -> bool:
    """Does this session already hold this arm for this direction? ``False`` on any error."""
    try:
        row = conn.execute(
            "SELECT 1 FROM shadow_arm_session WHERE market_date = ? AND signal = ? "
            "AND right = ?", (market_date.isoformat(), signal, right)).fetchone()
    except sqlite3.Error:
        return False
    return row is not None


def count_arm_rows(conn: sqlite3.Connection, market_date: dt.date) -> int | None:
    """Arm rows on one Eastern market date, all arms and both directions; ``None`` if unreadable."""
    try:
        row = conn.execute("SELECT count(*) FROM shadow_arm_session WHERE market_date = ?",
                           (market_date.isoformat(),)).fetchone()
    except sqlite3.Error:
        return None
    return int(row[0]) if row is not None else None


def arm_rows_by_market_date(conn: sqlite3.Connection, signal: str) -> dict[str, int]:
    """``{market_date: rows}`` for one arm, oldest first (at most two a date: C and P)."""
    try:
        rows = conn.execute(
            "SELECT market_date, count(*) FROM shadow_arm_session WHERE signal = ? "
            "GROUP BY market_date ORDER BY market_date", (signal,)).fetchall()
    except sqlite3.Error:
        return {}
    return {str(r[0]): int(r[1]) for r in rows}


def load_arm_sessions(conn: sqlite3.Connection,
                      signal: str | None = None) -> dict[tuple[str, str], dict]:
    """``{(key_cycle_at, occ_symbol): measurements}`` for the arm rows, keyed like the
    prediction they annotate. ``{}`` on a ledger without the table."""
    sql = ("SELECT market_date, signal, right, arm, cycle_at, key_cycle_at, occ_symbol, dte, "
           "abs_delta, cost, spread_dollars, spread_fraction, friction, rich_premium, "
           "rich_band, stages_failed, same_as, fire_move, limit_basis "
           "FROM shadow_arm_session")
    params: tuple = ()
    if signal is not None:
        sql += " WHERE signal = ?"
        params = (signal,)
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return {}
    names = ("market_date", "signal", "right", "arm", "cycle_at", "key_cycle_at",
             "occ_symbol", "dte", "abs_delta", "cost", "spread_dollars", "spread_fraction",
             "friction", "rich_premium", "rich_band", "stages_failed", "same_as",
             "fire_move", "limit_basis")
    return {(r[5], r[6]): dict(zip(names, tuple(r), strict=True)) for r in rows}


def _number(raw: object) -> float | None:
    """A finite float, or ``None``. Unknown is not zero, and NaN is not a number."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    return value if value == value and value not in (float("inf"), float("-inf")) else None


def _text(raw: object) -> str | None:
    """A string, verbatim, or ``None``. Unknown is not an empty string, and a bool or a number
    stored under a text key is not something this column promises to stringify."""
    return raw if isinstance(raw, str) else None


def _flag(raw: object) -> int | None:
    """``1``/``0`` for a real ``bool``, or ``None``. Unknown is not ``False`` -- SQLite has no
    boolean type, so this is the same INTEGER-as-flag convention this schema already uses
    elsewhere (OD-MAXIMAL-CAPTURE, 13 Nov 2026: ``od_in_window``)."""
    if isinstance(raw, bool):
        return 1 if raw else 0
    return None


def _write_context(conn: sqlite3.Connection, *, cycle_at: dt.datetime,
                   occ_symbol: str, signal: str | None, market_date: dt.date,
                   context: Mapping[str, object], now: str) -> None:
    """Annotate the prediction just written. Never raises; called under the write lock.

    ``cycle_at`` is the UTC instant the prediction was stored under, so the two rows join on
    the prediction's own natural key. A row of another signal in the context is not
    overwritten (the same ``WHERE ... IS`` the prediction's own upsert carries).
    """
    basis = context.get("limit_basis")
    richness = context.get("richness")
    try:
        conn.execute(
            """INSERT INTO shadow_prediction_context
                 (cycle_at, occ_symbol, signal, market_date, rich_premium,
                  rich_band, richness, limit_basis, limit_shift, recorded_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(cycle_at, occ_symbol) DO UPDATE SET
                 rich_premium=excluded.rich_premium,
                 rich_band=excluded.rich_band, richness=excluded.richness,
                 limit_basis=excluded.limit_basis,
                 limit_shift=excluded.limit_shift
               WHERE shadow_prediction_context.signal IS excluded.signal""",
            (cycle_at.isoformat(), occ_symbol, signal or "",
             market_date.isoformat(), _number(context.get("rich_premium")),
             _number(context.get("rich_band")),
             None if richness is None else str(richness),
             None if basis is None else str(basis),
             _number(context.get("limit_shift")), now))
    except sqlite3.Error as exc:
        log.warning("shadow prediction context for %s not recorded: %s",
                    occ_symbol, exc)


_FEATURE_COLUMNS = (
    "od_move", "od_session_open", "od_last", "od_why", "od_bar_age_s", "od_in_window",
    "od_quote_age_s", "od_underlying_age_s", "od_macd_hist", "od_ema", "od_rsi",
    "od_close", "od_bars", "od_adx",
    "mr_rsi", "mr_rsi_prev", "mr_macd", "mr_signal", "mr_hist", "mr_hist_prev",
    "mr_hist_prev2", "mr_adx", "mr_move_pct", "mr_move_mult",
    "mr_reason", "mr_bar_ts", "mr_closes_at", "mr_age_s", "mr_holes", "mr_in_window",
    "mr_slot_ts",
    "ss_strength", "ss_bound", "ss_mean", "ss_sd", "ss_n", "ss_score",
    "volume", "open_interest",
)
"""The ``shadow_decision_features`` columns :func:`_write_decision_features` writes, in the
exact order its ``INSERT`` lists them. One tuple, read by both the statement and the test, so
a column added to the schema and forgotten here fails loudly instead of silently staying NULL."""

_FEATURE_COERCE: Mapping[str, object] = {
    "od_why": _text,
    "od_in_window": _flag,
    "mr_reason": _text,
    "mr_bar_ts": _text,
    "mr_closes_at": _text,
    "mr_in_window": _flag,
    "mr_slot_ts": _text,
}
"""Per-column coercion for :data:`_FEATURE_COLUMNS`, overriding the numeric default.

Every column here was ``REAL``/``INTEGER`` read through :func:`_number` until OD-MAXIMAL-
CAPTURE (13 Nov 2026) added ``od_why`` (free text, :func:`DriveReading.why`) and
``od_in_window`` (a real ``bool``, :func:`DriveReading.in_window`) -- neither is a number, and
running either through :func:`_number` would silently write NULL for every row, which is
exactly the kind of "computed and discarded at the write site" this table exists to stop.
``od_bar_age_s``/``od_quote_age_s``/``od_underlying_age_s`` are ordinary REAL columns and need
no entry here; they fall through to :func:`_number` like every column before them.

``mr_reason``/``mr_bar_ts``/``mr_closes_at``/``mr_slot_ts`` (MR-MAXIMAL-CAPTURE, 13 Nov 2026)
are the same shape of problem for ``macd_rsi``: ``mr_reason`` is ``Decision.reason`` (free
text), ``mr_bar_ts``/``mr_closes_at``/``mr_slot_ts`` are ISO timestamps stored as text (this
table has no native datetime type, matching every other ``_ts`` column in this schema).
``mr_in_window`` is a real ``bool`` (:func:`Decision.in_window`), coerced the same way
``od_in_window`` is. ``mr_age_s``/``mr_holes`` are ordinary REAL/INTEGER columns and need no
entry here, same as their ``od_`` counterparts."""


def _write_decision_features(conn: sqlite3.Connection, *, cycle_at: dt.datetime,
                             occ_symbol: str, signal: str | None, market_date: dt.date,
                             features: Mapping[str, object], now: str) -> None:
    """Annotate the prediction just written with its raw decision-time reading.

    RAW-FEATURE-CAPTURE, 7 Nov 2026. Never raises; called under the write lock, the same
    pattern as :func:`_write_context`. ``od_bars`` is the one column that is a count, not a
    reading -- read through :func:`_number` anyway, same as every other numeric column here,
    since a non-finite float is as much "nobody computed this" as a non-numeric value is.
    ``od_why``/``od_in_window`` are not numeric and are coerced through
    :data:`_FEATURE_COERCE` instead (OD-MAXIMAL-CAPTURE, 13 Nov 2026).
    """
    try:
        placeholders = ",".join("?" for _ in _FEATURE_COLUMNS)
        assignments = ",".join(f"{c}=excluded.{c}" for c in _FEATURE_COLUMNS)
        conn.execute(
            f"""INSERT INTO shadow_decision_features
                 (cycle_at, occ_symbol, signal, market_date, {",".join(_FEATURE_COLUMNS)},
                  recorded_at)
               VALUES (?,?,?,?,{placeholders},?)
               ON CONFLICT(cycle_at, occ_symbol) DO UPDATE SET
                 {assignments}
               WHERE shadow_decision_features.signal IS excluded.signal""",
            (cycle_at.isoformat(), occ_symbol, signal or "", market_date.isoformat(),
             *(_FEATURE_COERCE.get(c, _number)(features.get(c)) for c in _FEATURE_COLUMNS),
             now),
        )
    except sqlite3.Error as exc:
        log.warning("shadow decision features for %s not recorded: %s", occ_symbol, exc)


_LONG_TERM_FEATURE_COLUMNS = (
    ("dte", "lt_dte"), ("target_dte", "lt_target_dte"), ("delta", "lt_delta"),
    ("cost", "lt_cost"), ("spread_fraction", "lt_spread_fraction"),
    ("fires_today", "lt_fires_today"), ("fires_cap", "lt_fires_cap"),
    ("volume", "volume"), ("open_interest", "open_interest"),
    ("quote_age_s", "lt_quote_age_s"), ("underlying_age_s", "lt_underlying_age_s"),
)
"""``(column, features key)`` for every NUMERIC ``long_term_decision_features`` column, in the
order :func:`_write_long_term_decision_features` lists them. ``direction`` and ``why`` are text
and written beside them. The keys are the ``lt_*`` names ``tbot.learning.shadow.decision_features``
emits -- prefixed there because that one flat dict serves every strategy -- and the columns drop
the prefix, because this table is ``long_term``'s alone.

``quote_age_s``/``underlying_age_s`` (STRATEGY-DATA-MAXIMAL-CAPTURE, 13 Nov 2026) are the same
values already written to the picked candidate's own ``OrderIntent.quote_age_s``/
``underlying_age_s`` in ``app._long_term_intents`` -- surfaced here, never recomputed."""


def _write_long_term_decision_features(conn: sqlite3.Connection, *, cycle_at: dt.datetime,
                                       occ_symbol: str, signal: str | None,
                                       market_date: dt.date, features: Mapping[str, object],
                                       now: str) -> None:
    """Annotate a ``long_term`` prediction with its own decision-time reading.

    SEGREGATION Group E (11 Nov 2026): the ``long_term`` twin of :func:`_write_decision_features`,
    same contract -- never raises, called under the write lock, only after the prediction itself
    was written, a non-finite or non-numeric value stored NULL (unknown is not zero). The
    ``direction`` and ``why`` are stored only when they are text; anything else is NULL, never
    coerced. ``why`` (STRATEGY-DATA-MAXIMAL-CAPTURE, 13 Nov 2026) is
    ``LongTermDirection.why`` -- the reasoning sentence ``read_direction`` already computes every
    cycle, surfaced here, never derived anew.
    """
    direction = features.get("lt_direction")
    why = features.get("lt_why")
    try:
        columns = ",".join(c for c, _ in _LONG_TERM_FEATURE_COLUMNS)
        placeholders = ",".join("?" for _ in _LONG_TERM_FEATURE_COLUMNS)
        assignments = ",".join(f"{c}=excluded.{c}" for c, _ in _LONG_TERM_FEATURE_COLUMNS)
        conn.execute(
            f"""INSERT INTO long_term_decision_features
                 (cycle_at, occ_symbol, signal, market_date, direction, why, {columns},
                  recorded_at)
               VALUES (?,?,?,?,?,?,{placeholders},?)
               ON CONFLICT(cycle_at, occ_symbol) DO UPDATE SET
                 direction=excluded.direction, why=excluded.why, {assignments}
               WHERE long_term_decision_features.signal IS excluded.signal""",
            (cycle_at.isoformat(), occ_symbol, signal or "", market_date.isoformat(),
             direction if isinstance(direction, str) and direction else None,
             why if isinstance(why, str) and why else None,
             *(_number(features.get(key)) for _, key in _LONG_TERM_FEATURE_COLUMNS), now),
        )
    except sqlite3.Error as exc:
        log.warning("long_term decision features for %s not recorded: %s", occ_symbol, exc)


_SIZING_COLUMNS = ("iv_used", "vol_aware_quantity")
"""The numeric ``shadow_sizing_overlay`` columns :func:`_write_sizing_overlay` writes beside
``basis`` (text, written separately since :func:`_number` would reject it)."""


def _write_sizing_overlay(conn: sqlite3.Connection, *, cycle_at: dt.datetime,
                          occ_symbol: str, signal: str | None, market_date: dt.date,
                          overlay: Mapping[str, object], now: str,
                          table: str = "shadow_sizing_overlay") -> None:
    """Annotate the prediction just written with its hypothetical volatility-aware size.

    VOL-SIZING-OVERLAY, 8 Nov 2026. Never raises; called under the write lock, the same pattern
    as :func:`_write_decision_features`. Changes no order and no quantity -- this writes a
    measurement beside the real decision, never a value anything downstream acts on.
    ``table`` is ``long_term_sizing_overlay`` for a ``long_term`` prediction (SEGREGATION
    Group E), ``shadow_sizing_overlay`` for every other.
    """
    if table not in _SIZING_INSERT_INTO:
        log.warning("shadow sizing overlay for %s not recorded: %r is not a sizing table",
                    occ_symbol, table)
        return
    try:
        conn.execute(
            f"""{_SIZING_INSERT_INTO[table]}cycle_at, occ_symbol, signal, market_date, iv_used,
                  vol_aware_quantity, basis, recorded_at)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(cycle_at, occ_symbol) DO UPDATE SET
                 iv_used=excluded.iv_used, vol_aware_quantity=excluded.vol_aware_quantity,
                 basis=excluded.basis
               WHERE {table}.signal IS excluded.signal""",
            (cycle_at.isoformat(), occ_symbol, signal or "", market_date.isoformat(),
             _number(overlay.get("iv_used")), _number(overlay.get("vol_aware_quantity")),
             str(overlay.get("basis") or ""), now),
        )
    except sqlite3.Error as exc:
        log.warning("shadow sizing overlay for %s not recorded: %s", occ_symbol, exc)


def load_sizing_overlay(conn: sqlite3.Connection,
                        signal: str | None = None) -> dict[tuple[str, str], dict]:
    """``{(cycle_at, occ_symbol): overlay}`` for the rows ``shadow_sizing_overlay`` holds.

    DISPLAY/ANALYSIS READ -- never feeds a decision. ``{}``, not an error, on a ledger without
    this table yet, same as :func:`load_decision_features`.
    """
    sql = ("SELECT cycle_at, occ_symbol, signal, market_date, iv_used, vol_aware_quantity, "
           "basis FROM shadow_sizing_overlay")
    params: tuple = ()
    if signal is not None:
        sql += " WHERE signal = ?"
        params = (signal,)
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return {}
    return {(r[0], r[1]): {"signal": r[2], "market_date": r[3], "iv_used": r[4],
                           "vol_aware_quantity": r[5], "basis": r[6]} for r in rows}


def candidate_columns(q, asof: dt.date) -> dict[str, object]:
    """The contract-describing arguments of :func:`record_shadow_candidate` for one quote.

    The mapping :func:`tbot.learning.shadow.record_forward_cycle` spells out inline, kept as one
    function for the counterfactual writer (LEARN-RICH-SHADOW) rather than copied into a second
    long call: ``vega`` and ``iv`` are written only when the solve behind them is known
    (``vega_known`` / ``iv_known``), because a placeholder 0.0 in those nullable columns is
    indistinguishable from a market that priced no volatility, and NULL is the only way to say
    "nobody computed this". ``tests/test_learn_rich_shadow.py`` holds the two writers to the
    same value for every column they share.
    """
    return dict(
        root=q.root, right=q.right, strike=q.strike, expiry=q.expiry, dte=q.dte(asof),
        bid=q.bid, ask=q.ask, mid=q.mid, delta=q.delta, gamma=q.gamma, theta=q.theta,
        vega=q.vega if q.vega_known else None,
        iv=q.iv if q.iv_known else None)


def has_prediction(conn: sqlite3.Connection, *, cycle_at: dt.datetime,
                   occ_symbol: str, signal: str) -> bool:
    """Is this very row already on disk? A READ, on the writer's own normalised key.

    Used by the daily ceiling so a replay of a cycle that is already recorded is an update of
    that row and is not counted against the day (idempotent on ``(cycle_at, occ_symbol,
    signal)``). ``False`` for a naive stamp and on any database error: the caller then treats
    the row as new, which can only make the ceiling stricter, never looser.
    """
    if cycle_at.tzinfo is None:
        return False
    try:
        row = conn.execute(
            f"SELECT 1 FROM {prediction_table_for(signal)} WHERE cycle_at = ? "
            "AND occ_symbol = ? AND signal IS ?",
            (cycle_at.astimezone(dt.UTC).isoformat(), occ_symbol, signal)).fetchone()
    except sqlite3.Error:
        return False
    return row is not None


def desk_view_displaced(conn: sqlite3.Connection, *, cycle_at: dt.datetime, occ_symbol: str,
                        signal: str) -> tuple[bool, str | None]:
    """Did this desk what-if lose its row to another row, and to whom? ``(True, holder)`` when ``shadow_prediction_also``
    holds the attribution row (F-19a) of ``(cycle_at, occ_symbol, signal)``; ``holder`` is the signal of the row that holds
    the key, ``None`` when it was not recorded. ``(False, None)`` when no such row exists, for a naive stamp and on any
    database error: unknown is not "displaced" (F10 tells a displaced view from a failed write by this read). A READ only."""
    if cycle_at.tzinfo is None:
        return False, None
    try:
        row = conn.execute(
            "SELECT held_by_signal FROM shadow_prediction_also WHERE cycle_at = ? AND occ_symbol = ? AND signal = ?",
            (cycle_at.astimezone(dt.UTC).isoformat(), occ_symbol, signal)).fetchone()
    except sqlite3.Error:
        return False, None
    if row is None:
        return False, None
    return True, None if row[0] is None else str(row[0])


def count_signal_rows(conn: sqlite3.Connection, signal: str,
                      market_date: dt.date) -> int | None:
    """How many rows ``signal`` has on one Eastern market date, or ``None`` if unreadable.

    ``None`` is not zero: a ceiling that read an unreadable table as an empty day would be no
    ceiling at all, so the caller records nothing for the cycle on ``None``.
    """
    try:
        row = conn.execute(
            f"SELECT count(*) FROM {prediction_table_for(signal)} "
            "WHERE signal = ? AND market_date = ?",
            (signal, market_date.isoformat())).fetchone()
    except sqlite3.Error:
        return None
    return int(row[0]) if row is not None else None


def rows_by_market_date(conn: sqlite3.Connection,
                        signal: str) -> dict[str, int]:
    """``{market_date: rows}`` for one signal, oldest first. ``{}`` when unreadable."""
    try:
        rows = conn.execute(
            f"SELECT market_date, count(*) FROM {prediction_table_for(signal)} "
            "WHERE signal = ? GROUP BY market_date ORDER BY market_date", (signal,)).fetchall()
    except sqlite3.Error:
        return {}
    return {str(r[0]): int(r[1]) for r in rows}


def load_context(conn: sqlite3.Connection,
                 signal: str | None = None) -> dict[tuple[str, str], dict]:
    """``{(cycle_at, occ_symbol): context}`` for the rows that carry one.

    ``{}`` -- not an error -- on a ledger that has no such table yet: a reader opened on a
    store the running process has not migrated onto this build.
    """
    sql = ("SELECT cycle_at, occ_symbol, signal, market_date, rich_premium, rich_band, "
           "richness, limit_basis, limit_shift FROM shadow_prediction_context")
    params: tuple = ()
    if signal is not None:
        sql += " WHERE signal = ?"
        params = (signal,)
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return {}
    return {(r[0], r[1]): {"signal": r[2], "market_date": r[3], "rich_premium": r[4],
                           "rich_band": r[5], "richness": r[6], "limit_basis": r[7],
                           "limit_shift": r[8]} for r in rows}


def load_decision_features(conn: sqlite3.Connection,
                           signal: str | None = None) -> dict[tuple[str, str], dict]:
    """``{(cycle_at, occ_symbol): features}`` for the rows ``shadow_decision_features`` holds.

    DISPLAY READ, added for the per-trade parameter readout in ``/api/strategy_boxes``
    (RAW-FEATURE-CAPTURE-DISPLAY, 8 Nov 2026) -- this never feeds a decision; it only lets the
    dashboard show what a trade's own ``opening_drive``/``macd_rsi``/``long_term`` reading was.
    Every value is returned exactly as stored, ``None`` where the column is ``NULL`` (unknown is
    not zero); the caller decides which subset of columns to show for a given signal.

    ``{}`` -- not an error -- on a ledger that has no such table yet, same as :func:`load_context`.
    """
    sql = (f"SELECT cycle_at, occ_symbol, signal, market_date, {','.join(_FEATURE_COLUMNS)} "
           f"FROM shadow_decision_features")
    params: tuple = ()
    if signal is not None:
        sql += " WHERE signal = ?"
        params = (signal,)
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return {}
    out: dict[tuple[str, str], dict] = {}
    for r in rows:
        values = {col: r[4 + i] for i, col in enumerate(_FEATURE_COLUMNS)}
        out[(r[0], r[1])] = {"signal": r[2], "market_date": r[3], **values}
    return out


def pending_predictions(conn: sqlite3.Connection, now: dt.datetime,
                        *, limit: int = 500) -> list[PredictionRow]:
    """Predictions whose hold has elapsed and that have not yet been scored.

    **The comparison is done in Python, on parsed instants, never in SQL.**
    SQLite has no datetime type: ``resolve_after <= ?`` compares two ISO
    strings byte by byte, and an ISO string does not sort by instant across
    offsets. ``T`` is 0x54 and a space is 0x20, and an hour field is compared
    before an offset is ever reached -- so ``2026-09-18T11:54:00-04:00``, which
    is 15:54 UTC, sorted *before* a UTC ``2026-09-18T13:55:00+00:00`` and the
    row read as due four hours early.

    MEASURED on the live store: 9 of 115 rows were written with an Eastern
    offset, every one of them became due four hours early, and **7 of those 9
    resolved to UNKNOWN before the option-book snapshot they needed had been
    taken** -- which is every UNKNOWN in the table. This repository has been
    bitten by an ISO-string comparison three times; the write side already
    normalises to UTC and :func:`normalise_prediction_timestamps` repairs the
    rows written before it did, and neither of those makes the comparison safe
    on its own. A row whose offset is wrong must read correctly anyway, so the
    fix is the comparison.

    ``resolved = 0`` stays in SQL because it is an integer and the index
    ``ix_shadow_pending`` is on ``(resolved, resolve_after)``. The set it
    returns is bounded by the hold window -- a double handful of rows a
    session, and 0 on the live store right now -- so ordering and the limit are
    applied here, where they can be applied to instants.

    Read from EVERY table in :data:`PREDICTION_TABLES` (SEGREGATION Group E, 11 Nov 2026), so
    ``long_term``'s own predictions are graded by the same resolver as before; each row says
    which table it came from (:attr:`PredictionRow.table`), and :func:`resolve_prediction`
    writes the verdict back there. A table this ledger does not have yet is skipped.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    cutoff = now.astimezone(dt.UTC)
    due: list[tuple[dt.datetime, sqlite3.Row, str]] = []
    unresolved: list[tuple[sqlite3.Row, str]] = []
    for table in PREDICTION_TABLES:
        if table != SHADOW_PREDICTION_TABLE and not _has_table(conn, table):
            continue
        unresolved.extend((row, table) for row in conn.execute(
            f"SELECT * FROM {table} WHERE resolved = 0").fetchall())
    for row, table in unresolved:
        when = _parse_dt(row["resolve_after"])
        if when is None:
            # An unparseable stamp is not a due date. Kept unresolved and said
            # out loud rather than scored against a guess.
            log.warning("shadow prediction %s has an unreadable resolve_after "
                        "%r and is left pending", row["id"],
                        row["resolve_after"])
            continue
        if when.tzinfo is None:
            # Never written by this module -- `record_shadow_candidate` refuses
            # a naive stamp -- so this is a hand-edited or migrated value. It
            # is NOT guessed into UTC: `_placeable` calls the same row undated,
            # and one row must get one answer. Left pending and said out loud,
            # exactly like an unparseable stamp. 0 of 145 live rows, read-only
            # 2026-09-23, so no number on the real record moves.
            log.warning("shadow prediction %s has a naive resolve_after %r "
                        "and is left pending rather than placed at a guessed "
                        "zone", row["id"], row["resolve_after"])
            continue
        if when <= cutoff:
            due.append((when, row, table))
    due.sort(key=lambda item: item[0])
    return [_row_to_prediction(row, table) for _, row, table in due[:limit]]


def resolve_prediction(conn: sqlite3.Connection, prediction_id: int, *,
                       exit_at: dt.datetime, exit_price: float | None,
                       exit_source: str | None, pnl_dollars: float | None,
                       pnl_pct: float | None, resolution: str,
                       table: str = SHADOW_PREDICTION_TABLE) -> bool:
    """Score one prediction. ``resolution`` is ``WIN``, ``LOSS`` or ``UNKNOWN``.

    ``UNKNOWN`` is a real, kept outcome -- no option-book snapshot was found
    near the exit instant -- and is written exactly like a scored one rather
    than left pending forever or silently dropped, which would be
    survivorship bias applied to the predictor's own track record.

    ``exit_at`` is stored in UTC like the table's other two stamps, and a
    naive one is refused (logged, ``False``, never raised -- the same contract
    as a database error). Production never hands one in: it is either an
    option-book ``snapshot_ts`` (``timestamp(us, tz=UTC)``) or a
    ``resolve_after`` that :func:`pending_predictions` only returns when aware.

    ``table`` is the table the row was read from (:attr:`PredictionRow.table`): ``id`` numbers
    each prediction table on its own, so the id alone could name a different table's row. A
    name outside :data:`PREDICTION_TABLES` is refused (logged, ``False``).
    """
    if table not in PREDICTION_TABLES:
        log.warning("shadow prediction %s not resolved: %r is not a prediction table",
                    prediction_id, table)
        return False
    if exit_at.tzinfo is None:
        log.warning("shadow prediction %s not resolved: naive exit_at %s has "
                    "no zone to place it in", prediction_id,
                    exit_at.isoformat())
        return False
    exit_at = exit_at.astimezone(dt.UTC)
    try:
        with write_lock():
            conn.execute(
                f"""UPDATE {table}
                     SET resolved = 1, resolution = ?, exit_at = ?,
                         exit_price = ?, exit_source = ?, pnl_dollars = ?,
                         pnl_pct = ?
                     WHERE id = ?""",
                (resolution, exit_at.isoformat(), exit_price, exit_source,
                 pnl_dollars, pnl_pct, prediction_id),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("shadow prediction %s not resolved: %s", prediction_id, exc)
        return False


_RESOLVED_INSERT_COLUMNS = (
    "cycle_at", "market_date", "rank", "occ_symbol", "root", "right", "strike",
    "expiry", "dte", "entry_price", "bid", "ask", "mid", "delta", "gamma",
    "theta", "vega", "iv", "spot", "spot_source", "signal", "confidence",
    "hold_hours", "risk_allowed", "refusing_rule", "quantity", "resolve_after",
    "resolved", "resolution", "exit_at", "exit_price", "exit_source",
    "pnl_dollars", "pnl_pct", "recorded_at",
)
"""Every column :func:`record_resolved_shadow_prediction` writes, in the exact order its
``INSERT`` lists them -- the same self-checking pattern :data:`_FEATURE_COLUMNS` uses, so a
column added to the schema and forgotten here fails loudly instead of silently staying NULL.
``resolved`` is never bound: it is always the literal ``1``, built into the statement text by
:func:`record_resolved_shadow_prediction` itself rather than passed as a parameter, so this row
can never be observable at ``resolved = 0`` even for an instant."""


def record_resolved_shadow_prediction(conn: sqlite3.Connection, *,
                                      cycle_at: dt.datetime, market_date: dt.date,
                                      rank: int, occ_symbol: str, root: str | None,
                                      right: str, strike: float, expiry: dt.date,
                                      dte: int | None, entry_price: float | None,
                                      bid: float | None, ask: float | None,
                                      mid: float | None, delta: float | None,
                                      gamma: float | None, theta: float | None,
                                      vega: float | None, iv: float | None,
                                      spot: float | None, spot_source: str | None,
                                      signal: str | None, confidence: float | None,
                                      hold_hours: float | None, risk_allowed: bool,
                                      refusing_rule: str | None, quantity: int,
                                      resolve_after: dt.datetime,
                                      exit_at: dt.datetime, exit_price: float | None,
                                      exit_source: str | None,
                                      pnl_dollars: float | None, pnl_pct: float | None,
                                      resolution: str) -> bool:
    """Write one prediction that is ALREADY CLOSED, ``resolved = 1`` from the very first instant
    it exists on disk -- never written at ``resolved = 0`` and then updated.

    Built for a strategy (``tbot.shadow_learning.strategy_space``) whose own shadow book
    (``tbot.shadow_learning.strategy_space.shadow.ShadowBook``) simulates a DYNAMIC hold, cycle by cycle, against
    the real exit ladder, and can close a trade anywhere from minutes to its hold ceiling -- the
    opposite of the FIXED-HORIZON model every other signal uses here
    (:func:`record_shadow_candidate` writes the open row, :func:`pending_predictions` finds it
    due at exactly ``cycle_at + hold_hours``, and :func:`resolve_prediction` -- or
    ``tbot.learning.shadow.resolve_due`` -- grades it against one snapshot taken at that instant).

    Writing a strategy's own already-open dynamic trade into this table the fixed-horizon way
    would race ``resolve_due``'s generic sweep (``WHERE resolved = 0 AND resolve_after <= now``):
    if that sweep found the row before the dynamic book itself closed the trade, it would grade a
    trade still being actively managed, with a contradictory fixed-horizon number, and the two
    writers would then fight over the same row. This function avoids that race structurally rather
    than by ordering or locking: it is called only once a trade's own ladder has ALREADY decided to
    close it, and the single ``INSERT`` below bakes ``resolved = 1`` into the statement's literal
    text (never a separate ``UPDATE`` after an initial ``resolved = 0`` row), so the row is never
    observable, even for one query, in the state ``resolve_due`` watches for. ``resolve_after`` is
    still written -- the column is ``NOT NULL`` -- but it no longer schedules anything: for a
    dynamically-closed trade there was never a single instant this hold was due, so it is set to
    ``exit_at``, the realised resolution instant, the same convention
    ``tbot.learning.parameter_candidates._resolved_candidate_rows`` uses for its own
    non-fixed-horizon rows (there, ``resolve_after`` is read back as the row's own ``resolved_at``).

    ``ON CONFLICT(cycle_at, occ_symbol) DO NOTHING``, deliberately NOT the ``DO UPDATE`` pattern
    :func:`record_shadow_candidate` uses: a resolved row is evidence, already final, and this
    function's own contract is that it is never overwritten by a retry, a restart replaying the
    same closed trade, or (should the natural key ever collide) a different signal's row. ``False``
    on a conflict, the same as a database error -- the caller counts it as "not newly recorded" and
    nothing else.

    Every argument is typed exactly like :func:`record_shadow_candidate`'s own, because this
    writes to the same columns; the difference is only that the five columns a dynamic close
    ADDS (``exit_at``, ``exit_price``, ``exit_source``, ``pnl_dollars``, ``pnl_pct``) and
    ``resolution`` are required here, up front, rather than supplied later by
    :func:`resolve_prediction`. A field the caller genuinely does not have (CLAUDE.md section 2:
    unknown is not zero) is passed as ``None``; this function invents nothing and only transcribes.

    ``cycle_at``, ``resolve_after`` and ``exit_at`` must all be timezone-aware, the same rule
    :func:`record_shadow_candidate` and :func:`resolve_prediction` each enforce on their own
    stamps -- a naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1). ``resolution``
    must be ``WIN``, ``LOSS`` or ``UNKNOWN`` -- the three values this column has ever held -- or the
    row is refused rather than silently stamped with whatever text was handed in. Every failure
    mode here is logged and returns ``False``; this function never raises.
    """
    if cycle_at.tzinfo is None or resolve_after.tzinfo is None or exit_at.tzinfo is None:
        log.warning("resolved shadow prediction %s not recorded: a naive timestamp "
                    "(cycle_at=%s, resolve_after=%s, exit_at=%s) has no zone to place "
                    "it in", occ_symbol, cycle_at.isoformat(), resolve_after.isoformat(),
                    exit_at.isoformat())
        return False
    if resolution not in ("WIN", "LOSS", "UNKNOWN"):
        log.warning("resolved shadow prediction %s not recorded: resolution %r is not "
                    "WIN, LOSS or UNKNOWN", occ_symbol, resolution)
        return False
    cycle_at = cycle_at.astimezone(dt.UTC)
    resolve_after = resolve_after.astimezone(dt.UTC)
    exit_at = exit_at.astimezone(dt.UTC)
    now = utcnow_iso()
    values = (
        cycle_at.isoformat(), market_date.isoformat(), rank, occ_symbol, root, right,
        strike, expiry.isoformat(), dte, entry_price, bid, ask, mid, delta, gamma,
        theta, vega, iv, spot, spot_source, signal, confidence, hold_hours,
        int(bool(risk_allowed)), refusing_rule, quantity, resolve_after.isoformat(),
        resolution, exit_at.isoformat(), exit_price, exit_source, pnl_dollars, pnl_pct,
        now,
    )
    placeholders = ",".join(
        "1" if column == "resolved" else "?" for column in _RESOLVED_INSERT_COLUMNS)
    table = prediction_table_for(signal)
    try:
        with write_lock():
            cur = conn.execute(
                f"""{_INSERT_INTO[table]}{",".join(_RESOLVED_INSERT_COLUMNS)})
                   VALUES ({placeholders})
                   ON CONFLICT(cycle_at, occ_symbol) DO NOTHING""",
                values,
            )
        if cur.rowcount == 0:
            log.info("resolved shadow prediction %s at %s not recorded: already on "
                     "disk for this (cycle_at, occ_symbol)", occ_symbol,
                     cycle_at.isoformat())
            return False
        return True
    except sqlite3.Error as exc:
        log.warning("resolved shadow prediction not recorded: %s", exc)
        return False


@dataclass(frozen=True, slots=True)
class TimestampRepair:
    """What :func:`normalise_prediction_timestamps` actually changed.

    Returned rather than logged and dropped, because a repair whose result
    nobody reads is a repair nobody can check ran -- the same defect as
    ``reconcile()``'s discarded return value.
    """

    normalised: int
    """Rows whose stored stamps were rewritten from an offset into UTC."""

    reopened: int
    """Rows whose UNKNOWN verdict was withdrawn because it was reached early."""

    def describe(self) -> str:
        if not self.normalised and not self.reopened:
            return "shadow predictions: every stamp already UTC"
        return (f"shadow predictions: {self.normalised} row(s) restamped in "
                f"UTC, {self.reopened} UNKNOWN verdict(s) withdrawn because "
                f"they were reached before the snapshot they needed existed")


def normalise_prediction_timestamps(
        conn: sqlite3.Connection) -> TimestampRepair:
    """Rewrite non-UTC stamps as UTC, and withdraw the verdicts they cost.

    Idempotent, like every migration in this package: the condition it selects
    on is "this stamp carries an offset that is not UTC", and the repair
    removes that condition, so a second run finds nothing and a restart cannot
    apply it twice.

    **Two things, because one defect caused both.** ``pending_predictions``
    compared ``resolve_after`` as TEXT, and 9 of the 115 rows on the live store
    were written with an Eastern offset before ``record_shadow_candidate``
    began normalising. ``2026-09-18T11:54:00-04:00`` is 15:54 UTC and sorts
    before a UTC ``2026-09-18T13:55:00+00:00``, because the hour field is
    reached long before the offset is, so every one of those rows read as due
    four hours early.

    Seven of the nine were then asked for an option-book snapshot that had not
    been taken yet, found nothing, and were written down as ``UNKNOWN`` -- which
    is **every UNKNOWN in the table**. That is not an outcome, it is the
    system's own defect recorded as one, and this repository's rule is that a
    period when the system was degraded is excluded rather than learned from.
    Those rows are put back to unresolved so the next cycle scores them against
    the data that does exist: measured read-only against the recorded book on
    2026-09-20, all seven have a snapshot within **9 to 49 seconds** of their
    corrected exit instant, against a 900-second tolerance.

    A row that resolved to a WIN or a LOSS is never reopened, whatever its
    offset: the other two of the nine found a snapshot 9 seconds from their
    true exit instant and their verdicts stand. ``resolution = 'UNKNOWN'`` is
    the whole discriminator, because an UNKNOWN is the only verdict that means
    "no snapshot was found", which is the symptom of having been asked before
    one could exist. ``exit_price`` is not used as a second test: an UNKNOWN
    written by :func:`resolve_prediction` always carries a NULL price, so a
    clause on it could never discriminate anything and would be untested
    defence dressed as care.

    A correctly-timed UNKNOWN cannot be caught by this. Only rows carrying a
    non-UTC offset are candidates, every one of those read as due early under
    the TEXT comparison, and the write side has stamped UTC since 2026-09-18,
    so no new row can join the population.

    This does not make the comparison safe and is not a substitute for it. A
    row whose stamp is wrong must still read correctly, which is why
    :func:`pending_predictions` compares parsed instants in Python.

    Every table in :data:`PREDICTION_TABLES` is inspected (SEGREGATION Group E):
    ``long_term_prediction`` holds rows the shared table used to, under the same rules.
    """
    normalised = reopened = 0
    rows: list[tuple[sqlite3.Row, str]] = []
    for table in PREDICTION_TABLES:
        if table != SHADOW_PREDICTION_TABLE and not _has_table(conn, table):
            continue
        try:
            rows.extend((row, table) for row in conn.execute(
                "SELECT id, cycle_at, resolve_after, exit_at, resolved, "
                f"resolution FROM {table}").fetchall())
        except sqlite3.Error as exc:
            log.warning("shadow prediction stamps not inspected: %s", exc)
            return TimestampRepair(0, 0)

    for row, table in rows:
        stamps = {}
        for column in ("cycle_at", "resolve_after", "exit_at"):
            parsed = _parse_dt(row[column])
            if parsed is None or parsed.tzinfo is None:
                continue
            if parsed.utcoffset() != dt.timedelta(0):
                stamps[column] = parsed.astimezone(dt.UTC).isoformat()
        if not stamps:
            continue
        # Decided on the PRE-repair row: after the rewrite the offset is gone
        # and this can never match again, which is what makes it idempotent.
        withdraw = ("resolve_after" in stamps
                    and bool(row["resolved"])
                    and row["resolution"] == "UNKNOWN")
        sets = ", ".join(f"{name} = ?" for name in stamps)
        params: list[object] = list(stamps.values())
        if withdraw:
            sets += (", resolved = 0, resolution = NULL, exit_at = NULL, "
                     "exit_source = NULL, pnl_dollars = NULL, pnl_pct = NULL")
        params.append(row["id"])
        try:
            with write_lock():
                conn.execute(
                    f"UPDATE {table} SET {sets} WHERE id = ?",
                    params)
        except sqlite3.Error as exc:
            log.warning("shadow prediction %s not restamped: %s",
                        row["id"], exc)
            continue
        normalised += 1
        reopened += int(withdraw)

    repair = TimestampRepair(normalised, reopened)
    if normalised or reopened:
        log.warning("%s", repair.describe())
    return repair


@dataclass(frozen=True, slots=True)
class UnresolvedRows:
    """When every still-unresolved prediction falls due, and what cannot be dated.

    ``due_times`` are parsed, timezone-aware instants (UTC). ``unparseable``
    and ``naive`` are counted apart and never guessed into a due time: the same
    two cases `pending_predictions` leaves pending for ever by design, so a
    reader built on this and the grader agree about which rows are datable.
    """

    due_times: tuple[dt.datetime, ...]
    unparseable: int
    naive: int

    @property
    def undatable(self) -> int:
        return self.unparseable + self.naive


def unresolved_due_times(conn: sqlite3.Connection) -> UnresolvedRows:
    """The due instant of every unresolved prediction. A READ: nothing is written.

    Built for the dashboard's shadow panel, which needs to say how many rows are
    still waiting for their hold to end, how many are due and inside the grader's
    grace, how many are past it, and how many can never be graded. It uses this
    module's own `_parse_dt` and the same rules as :func:`pending_predictions`
    -- an unparseable or naive ``resolve_after`` is left out of ``due_times`` and
    counted -- so the page and the grader can never disagree about which rows
    are datable. The comparison against "now" is the CALLER's, per request, on
    these instants: a count cached with its verdict would freeze an age.

    ``shadow_prediction`` only, on purpose: the panel is the shadow side's, and ``long_term``'s
    own predictions live in ``long_term_prediction`` (SEGREGATION Group E, 11 Nov 2026).
    """
    times: list[dt.datetime] = []
    unparseable = naive = 0
    for row in conn.execute(
            "SELECT resolve_after FROM shadow_prediction "
            "WHERE resolved = 0").fetchall():
        when = _parse_dt(row["resolve_after"])
        if when is None:
            unparseable += 1
        elif when.tzinfo is None:
            naive += 1
        else:
            times.append(when.astimezone(dt.UTC))
    times.sort()
    return UnresolvedRows(tuple(times), unparseable, naive)


def load_shadow_predictions(conn: sqlite3.Connection, *,
                            start: dt.date | None = None,
                            end: dt.date | None = None,
                            table: str = SHADOW_PREDICTION_TABLE) -> list[PredictionRow]:
    """Every recorded prediction in ``[start, end]`` (Eastern market dates), from ``table``.

    ``table`` defaults to ``shadow_prediction`` -- the shadow strategies' record, which no
    longer holds ``long_term`` (SEGREGATION Group E); a reader of ``long_term``'s own record
    passes :data:`LONG_TERM_PREDICTION_TABLE` (or ``prediction_table_for("long_term")``).
    A name outside :data:`PREDICTION_TABLES` raises ``ValueError``: it is a caller's bug, and
    it never reaches SQL text.
    """
    if table not in PREDICTION_TABLES:
        raise ValueError(f"{table!r} is not a prediction table ({PREDICTION_TABLES})")
    clauses = []
    params: list[object] = []
    if start is not None:
        clauses.append("market_date >= ?")
        params.append(start.isoformat())
    if end is not None:
        clauses.append("market_date <= ?")
        params.append(end.isoformat())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM {table} {where} "
        f"ORDER BY cycle_at ASC, rank ASC",
        params,
    ).fetchall()
    return [_row_to_prediction(r, table) for r in rows]


# =========================================================================
# The one-time move of long_term's rows out of the shared shadow tables.
# =========================================================================


@dataclass(frozen=True, slots=True)
class LongTermSplit:
    """What :func:`move_long_term_rows` moved, and what it could not.

    Returned rather than logged and dropped, the same reason :class:`TimestampRepair` is: a
    move whose result nobody reads is a move nobody can check ran.
    """

    predictions: int
    """``long_term`` rows that left ``shadow_prediction`` and are in ``long_term_prediction``."""
    features: int
    """... that left ``shadow_decision_features`` for ``long_term_decision_features``."""
    sizing: int
    """... that left ``shadow_sizing_overlay`` for ``long_term_sizing_overlay``."""
    left_behind: int
    """``long_term`` rows STILL in a shared table afterwards. Zero is the only correct answer;
    anything else is said out loud at boot, never absorbed."""

    @property
    def moved(self) -> int:
        return self.predictions + self.features + self.sizing

    def describe(self) -> str:
        if not self.moved and not self.left_behind:
            return "long_term split: the shared shadow tables hold no long_term row"
        text = (f"long_term split: moved {self.predictions} prediction(s), {self.features} "
                f"decision-feature row(s) and {self.sizing} sizing row(s) out of the shared "
                f"shadow tables into long_term's own")
        if self.left_behind:
            text += (f"; {self.left_behind} long_term row(s) could NOT be moved and are still "
                     f"in a shared table")
        return text


_SHARED_TO_LONG_TERM = (
    (SHADOW_PREDICTION_TABLE, LONG_TERM_PREDICTION_TABLE),
    ("shadow_decision_features", LONG_TERM_FEATURES_TABLE),
    ("shadow_sizing_overlay", LONG_TERM_SIZING_TABLE),
)


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def _left_behind(conn: sqlite3.Connection) -> int:
    return sum(int(conn.execute(f"SELECT count(*) FROM {shared} WHERE signal = ?",
                                (LONG_TERM_SIGNAL,)).fetchone()[0])
               for shared, _ in _SHARED_TO_LONG_TERM)


def move_long_term_rows(conn: sqlite3.Connection) -> LongTermSplit:
    """Move every ``long_term`` row out of the three shared shadow tables into its own.

    SEGREGATION Group E (11 Nov 2026), run by ``tbot.storage.db._migrate_v15`` on every start.
    Measured on the live ledger the day it was written: 664 ``long_term`` rows in
    ``shadow_prediction``, 39 in ``shadow_decision_features``, 214 in ``shadow_sizing_overlay``.

    **Idempotent**, like every migration in this package: it selects on "a ``long_term`` row is
    in a shared table" and the move removes that condition, so a second run finds nothing. It is
    a COPY, then a DELETE of only what the copy verifiably landed (a row with the same natural
    key, ``(cycle_at, occ_symbol)``, is in the target), inside one savepoint -- a crash between
    the two leaves both copies, never neither, and the next start finishes the job.

    **Unchanged, ``id`` included.** A prediction keeps its ``id``, so anything that named it
    still names it; only when that number is already taken in ``long_term_prediction`` (a row a
    newer writer put there while an older process was still writing the shared table) does it
    take a fresh one rather than be dropped or left behind.

    **A feature row is moved only when it carries no shadow strategy's reading.** By
    construction a ``long_term`` row's ``od_*``/``mr_*``/``ss_*`` columns are NULL --
    ``long_term`` handed the writer none -- and only ``volume``/``open_interest`` map across.
    A row that somehow had one is left where it is and counted in ``left_behind``, never
    silently stripped of a value on the way.

    Never raises: a failure is rolled back, logged, and reported as ``left_behind``.
    """
    tables = [t for pair in _SHARED_TO_LONG_TERM for t in pair]
    with write_lock():
        missing = [t for t in tables if not _has_table(conn, t)]
        if missing:
            log.warning("long_term split not run: the ledger has no %s", ", ".join(missing))
            return LongTermSplit(0, 0, 0, 0)
        try:
            if _left_behind(conn) == 0:
                # Nothing to move: write nothing at all. Even a zero-row INSERT ... SELECT into
                # an AUTOINCREMENT table creates its `sqlite_sequence` row, and this runs on
                # every start.
                return LongTermSplit(0, 0, 0, 0)
        except sqlite3.Error as exc:
            log.error("long_term split not run: %s", exc)
            return LongTermSplit(0, 0, 0, 0)
        try:
            conn.execute("SAVEPOINT long_term_split")
        except sqlite3.Error as exc:
            log.error("long_term split not run: %s", exc)
            return LongTermSplit(0, 0, 0, 0)
        try:
            predictions = _move_predictions(conn)
            features = _move_features(conn)
            sizing = _move_sizing(conn)
            conn.execute("RELEASE long_term_split")
        except sqlite3.Error as exc:
            conn.execute("ROLLBACK TO long_term_split")
            conn.execute("RELEASE long_term_split")
            log.error("long_term split rolled back, nothing moved: %s", exc)
            predictions = features = sizing = 0
        try:
            left = _left_behind(conn)
        except sqlite3.Error:
            left = 0
    split = LongTermSplit(predictions, features, sizing, left)
    if split.left_behind:
        log.error("%s", split.describe())
    return split


def _move_predictions(conn: sqlite3.Connection) -> int:
    target = _columns(conn, LONG_TERM_PREDICTION_TABLE)
    missing = set(target) - set(_columns(conn, SHADOW_PREDICTION_TABLE))
    if missing:
        log.error("long_term predictions not moved: shadow_prediction has no %s",
                  ", ".join(sorted(missing)))
        return 0
    with_id = ",".join(target)
    without_id = ",".join(c for c in target if c != "id")
    src_with_id = ",".join(f"s.{c}" for c in target)
    src_without_id = ",".join(f"s.{c}" for c in target if c != "id")
    # Keep the id wherever it is free in the target ...
    conn.execute(
        f"INSERT OR IGNORE INTO long_term_prediction ({with_id}) "
        f"SELECT {src_with_id} FROM {SHADOW_PREDICTION_TABLE} AS s WHERE s.signal = ? "
        f"AND NOT EXISTS (SELECT 1 FROM {LONG_TERM_PREDICTION_TABLE} AS l WHERE l.id = s.id)",
        (LONG_TERM_SIGNAL,))
    # ... and take a fresh one only for a row whose id was already taken.
    conn.execute(
        f"INSERT OR IGNORE INTO long_term_prediction ({without_id}) "
        f"SELECT {src_without_id} FROM {SHADOW_PREDICTION_TABLE} AS s WHERE s.signal = ? "
        f"AND NOT EXISTS (SELECT 1 FROM {LONG_TERM_PREDICTION_TABLE} AS l "
        f"WHERE l.cycle_at = s.cycle_at AND l.occ_symbol = s.occ_symbol)",
        (LONG_TERM_SIGNAL,))
    return _delete_moved(conn, SHADOW_PREDICTION_TABLE, LONG_TERM_PREDICTION_TABLE)


def _move_features(conn: sqlite3.Connection) -> int:
    shared = set(_columns(conn, "shadow_decision_features"))
    shadow_only = [c for c in _FEATURE_COLUMNS
                   if c in shared and c not in ("volume", "open_interest")]
    unread = " AND ".join(f"{c} IS NULL" for c in shadow_only) or "1"
    keep = "cycle_at, occ_symbol, signal, market_date, volume, open_interest, recorded_at"
    conn.execute(
        f"INSERT OR IGNORE INTO long_term_decision_features ({keep}) "
        f"SELECT {keep} FROM shadow_decision_features WHERE signal = ? AND {unread}",
        (LONG_TERM_SIGNAL,))
    return _delete_moved(conn, "shadow_decision_features", LONG_TERM_FEATURES_TABLE,
                         extra=unread)


def _move_sizing(conn: sqlite3.Connection) -> int:
    keep = ("cycle_at, occ_symbol, signal, market_date, iv_used, vol_aware_quantity, basis, "
            "recorded_at")
    conn.execute(
        f"INSERT OR IGNORE INTO long_term_sizing_overlay ({keep}) "
        f"SELECT {keep} FROM shadow_sizing_overlay WHERE signal = ?", (LONG_TERM_SIGNAL,))
    return _delete_moved(conn, "shadow_sizing_overlay", LONG_TERM_SIZING_TABLE)


def _delete_moved(conn: sqlite3.Connection, shared: str, own: str, *,
                  extra: str = "1") -> int:
    """Delete from ``shared`` only the ``long_term`` rows whose natural key is now in ``own``."""
    cur = conn.execute(
        f"DELETE FROM {shared} WHERE signal = ? AND {extra} AND EXISTS ("
        f"SELECT 1 FROM {own} AS l WHERE l.cycle_at = {shared}.cycle_at "
        f"AND l.occ_symbol = {shared}.occ_symbol)", (LONG_TERM_SIGNAL,))
    return max(0, cur.rowcount)


# =========================================================================
# The graded read: what this record actually says, with what it is not.
# =========================================================================

DESK_BLOCKED_MARKERS = ("EXIT NOT SENT", "EXIT NOT FILLING")
"""The engine's own words for "the desk wanted out and could not get out".

Both are written by ``Engine`` into ``rejection.detail`` (``engine.py``, the
``EXIT NOT FILLING``/``EXIT NOT SENT`` pair). They are matched on text and not
on ``rule_code`` because the code both arrive under is ``NO_CANDIDATE``, which
carries 7,172 of the live table's 8,012 rows and is overwhelmingly benign --
"inside the session-end flatten window", "no strategy proposed". The code
cannot discriminate; the sentence can.

Matching on a sentence another module writes is a coupling, so it is guarded
the way this repository guards every other one:
`test_the_marker_this_reads_is_still_the_marker_the_engine_writes` fails the
build if the wording moves, rather than asking anybody to remember.
"""

DEGRADED_JOIN_S = 900.0
"""How long a gap between blocked cycles before the desk counts as recovered.

MEASURED on the live store read-only, 2026-09-21: 249 distinct blocked cycle
instants, and **every** gap between consecutive ones is 60 or 61 seconds. So on
today's record any threshold above 61s yields the same single window, and this
constant only matters when a cycle overruns. This repository has measured a
cycle at **601 seconds** (a ``Crawl-delay: 600`` honoured with ``time.sleep``),
so 600 would split one outage in two on a night that has already happened here.
Fifteen minutes is fifteen cycles of silence, which is a recovery rather than
an overrun, and it matches `tbot.learning.shadow.DEFAULT_EXIT_TOLERANCE_S` in
both value and reasoning.
"""


@dataclass(frozen=True, slots=True)
class DegradedWindow:
    """A span during which the desk could not act, read off the record.

    Found from the record and never from a date: a hard-coded "today" would
    have to be edited after every outage, which means it would be wrong after
    the first one nobody edited it for.
    """

    start: dt.datetime
    end: dt.datetime
    cycles: int
    """Distinct cycle instants inside it that reported the desk blocked."""
    markers: tuple[str, ...]
    """Which of `DESK_BLOCKED_MARKERS` were seen. Provenance, not decoration:
    "held back, never sent" and "sent and never filled" are different
    failures and a reader is entitled to know which one this was."""
    source: str = "desk"
    """Which detector found it: ``desk`` (the engine wrote EXIT NOT SENT / EXIT NOT
    FILLING into ``rejection``) or ``host_gap`` (the loop began no cycle for part of
    a session, written by the cycle that ended it). Defaulted, so every existing
    construction is unchanged."""

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()

    def covers(self, when: dt.datetime | None) -> bool:
        return when is not None and self.start <= when <= self.end

    def describe(self) -> str:
        if self.source == "host_gap":
            # No cycle ran, so "0 blocked cycles" would read as a desk that tried.
            return (f"{self.start.isoformat()} -> {self.end.isoformat()} "
                    f"({self.seconds / 3600.0:.2f}h, no cycle began, "
                    f"{'/'.join(self.markers)})")
        return (f"{self.start.isoformat()} -> {self.end.isoformat()} "
                f"({self.seconds / 3600.0:.2f}h, {self.cycles} blocked "
                f"cycles, {'/'.join(self.markers)})")


DETECTS = "the desk could not exit"
"""EXACTLY the failure class `degraded_windows` can find. Narrower than
"degraded", and the gap is not hypothetical.

This detector finds spans where the engine wrote `EXIT NOT SENT` or
`EXIT NOT FILLING` -- the desk wanted out and could not get out. It is
**structurally blind to the opposite failure**, where the desk gets out
instantly against the wrong counterparty.

MEASURED on the live store, read-only 2026-09-22. From 19:17 ET on 09-21 to
09:47 ET on 09-22 the process ran the in-process `SimulatedBroker` while the
book held six calls opened at Webull, because a plist edit had dropped
`TBOT_ALLOW_WEBULL`. `degraded_windows` finds **one** window that day --
11:51-15:59 ET on 09-21, 249 blocked cycles -- and **nothing** in the
venue-blind span. All 46 rejections inside it are benign `NO_CANDIDATE`
("no news cluster above the 40% floor", "no strategy proposed"). Nothing was
blocked. Everything filled, immediately, at a venue that was not the book's.

WHY IT CANNOT BE FOUND HERE, and it is not a threshold to tune. A window is
found FROM THE RECORD, and the record does not contain the fact. Only two
columns in the whole store carry a venue -- `fill.venue` and
`order_events.venue` -- and both are written only when an order happens. From
19:17 until the 09:32:41 phantom sell, no order happened, so no row anywhere
says which broker was armed. A per-cycle statement of the armed venue
(`heartbeat` or `capability_event` carries none today) is what would make this
detector able to find it; without one there is a start instant nothing can
place.

What the record DOES hold is the artifact rather than the window: a fill whose
venue disagrees with the venue that opened the position. That is a point, not
a span, and it is handled where the round trips are tiered -- see
`tbot.storage.roundtrips.is_cross_venue` and
`tbot.learning.loop.LearningLoop.withhold_cross_venue`. Inventing a span
around a point here would exclude real observations on a guess.

MEASURED exposure of that window on this record: **zero**. 0 shadow
predictions entered inside it and 0 resolved inside it; 0 `signal_reading`
rows either. The span is 14.5 hours of which 17 minutes are in session, and
nothing graded landed in it. Reported rather than fixed, because building an
exclusion that excludes nothing is machinery for a hypothesis.

`test_a_desk_that_exited_into_the_wrong_venue_was_never_a_degraded_window`
fails the build if anyone widens this name without widening the detector.
"""


def degraded_windows(conn: sqlite3.Connection, *,
                     join_s: float = DEGRADED_JOIN_S) -> list[DegradedWindow]:
    """Every span in the record where the desk could not EXIT, oldest first.

    *An outage is not a market condition.* A prediction that resolved while the
    bot was unable to place, amend or cancel anything is a fact about the
    plumbing, and counting it as evidence about a strategy is the mistake
    CLAUDE.md section 5 names.

    **One failure class, named.** See :data:`DETECTS`. This finds a desk that
    could not get out; it cannot find a desk that got out instantly at the
    wrong venue, and on 2026-09-22 that is exactly what happened for 14.5
    hours with not one row in this table to show for it.

    **Stamps are parsed, never compared as text.** ``rejection.as_of`` is an
    ISO string and SQLite compares strings byte by byte, so an Eastern
    ``2026-09-21T11:51:11-04:00`` sorts *before* a UTC
    ``2026-09-21T15:00:00+00:00`` that it actually follows. That exact
    comparison has cost this repository three separate defects, one of them in
    this very module (`pending_predictions`). Every instant here is parsed and
    converted to UTC in Python before anything is ordered or bounded.

    The ``rejection`` table is read with a SELECT of its own rather than
    through ``tbot.storage.trades``: this is a read, and the two tables are
    joined only here.
    """
    # The marker filter runs in SQL so a reader on a 60,000-row table does not
    # drag every row into Python: `instr(detail, ?) > 0` per marker, joined by
    # OR and built from `DESK_BLOCKED_MARKERS` as it stands NOW, with bound
    # parameters. `instr` is case-sensitive and has no wildcards, exactly like
    # Python's `in` below -- `LIKE` would be neither (it folds ASCII case and
    # treats `%` and `_` as wildcards), and a hard-coded clause would ignore a
    # third marker added to the tuple. The Python check stays after it, so the
    # SQL can only ever be a narrowing of what the Python already decides.
    markers = tuple(DESK_BLOCKED_MARKERS)
    if not markers:
        return []
    clause = " OR ".join("instr(detail, ?) > 0" for _ in markers)
    rows = conn.execute(
        "SELECT as_of, detail FROM rejection WHERE detail IS NOT NULL "
        f"AND ({clause})", markers
    ).fetchall()
    seen: dict[dt.datetime, set[str]] = {}
    for r in rows:
        detail = str(r["detail"])
        hit = tuple(m for m in DESK_BLOCKED_MARKERS if m in detail)
        if not hit:
            continue
        when = _parse_dt(r["as_of"])
        if when is None:
            # An unreadable stamp cannot be placed on the timeline, and a
            # window invented around a guess would exclude real observations.
            log.warning("rejection stamp %r is unreadable and cannot bound a "
                        "degraded window", r["as_of"])
            continue
        # A naive stamp is never written by `record_rejection`; if one is here
        # it was hand-edited or migrated, and UTC is the store's declared zone.
        when = (when.replace(tzinfo=dt.UTC) if when.tzinfo is None
                else when.astimezone(dt.UTC))
        seen.setdefault(when, set()).update(hit)

    out: list[DegradedWindow] = []
    if not seen:
        return out
    instants = sorted(seen)
    start = prev = instants[0]
    marks: set[str] = set(seen[start])
    cycles = 1
    for when in instants[1:]:
        if (when - prev).total_seconds() > join_s:
            out.append(DegradedWindow(start, prev, cycles,
                                      tuple(sorted(marks))))
            start, marks, cycles = when, set(), 0
        marks.update(seen[when])
        cycles += 1
        prev = when
    out.append(DegradedWindow(start, prev, cycles, tuple(sorted(marks))))
    return out


HOST_GAP_DETECTS = "the host ran no cycle for part of a session"
"""The second failure class the exclusion can see, named beside :data:`DETECTS`.

A host that slept left nothing in ``rejection``: no cycle ran, so no cycle wrote
a row, and :func:`degraded_windows` is structurally blind to it. Six of the ten
sessions to 16 Oct 2026 were that. The cycle that ends such a gap writes it
(``tbot.storage.host_gap``); this names what that detector covers so a reader of
"0 excluded as degraded" can still see the scope of the search."""

HOST_GAP_MARKER = "HOST GAP"


def all_degraded_windows(conn: sqlite3.Connection, *,
                         join_s: float = DEGRADED_JOIN_S) -> list[DegradedWindow]:
    """Every span a prediction's outcome must not be learned from, oldest first.

    :func:`degraded_windows` (the desk could not exit) plus the host-gap windows
    (the loop ran no cycle for part of a session). They are two detectors with
    two names (:data:`DETECTS`, :data:`HOST_GAP_DETECTS`), unioned here and
    nowhere else, so the exclusion rule CLAUDE.md 5 states -- "periods when the
    system was degraded are excluded" -- is one rule with two inputs and not two
    rules that can drift apart. A store with no ``host_gap`` table (an archived
    ledger no one migrated) contributes no host windows and is not an error.
    """
    from tbot.storage.host_gap import host_gaps

    out = list(degraded_windows(conn, join_s=join_s))
    for g in host_gaps(conn):
        out.append(DegradedWindow(start=g.start, end=g.end, cycles=0,
                                  markers=(f"{HOST_GAP_MARKER} {g.state.upper()}",),
                                  source="host_gap"))
    out.sort(key=lambda w: (w.start, w.end))
    return out


def _placeable(when: dt.datetime | None) -> dt.datetime | None:
    """The instant, if it can be put on a timeline at all.

    A naive stamp is not placed by guessing UTC here. `record_shadow_candidate`
    refuses a naive stamp and `resolve_prediction` likewise, and
    `pending_predictions` leaves such a row pending rather than guessing, so the
    readers in this module agree. A naive value is hand-edited or
    migrated, and assigning it a zone would invent the provenance of the one
    thing this exclusion turns on. It is counted as `SignalRecord.undated`
    instead -- the same policy `tbot.learning.shadow.independent_rows` already
    applies to the same rows, so the two do not disagree about which rows sit
    on the timeline. MEASURED read-only 2026-09-20: 115 rows, 230 timestamps,
    0 naive and 0 unparseable, so this changes no number on the real record.
    """
    return when if when is not None and when.tzinfo is not None else None


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


@dataclass(frozen=True, slots=True)
class SignalRecord:
    """One proposing signal's graded shadow record, and its real sample size."""

    signal: str
    n: int
    """Graded rows kept -- WIN or LOSS, after degraded rows are removed.

    **This is a row count and it is not a sample size.** The loop records the
    top ranked candidates every 60 seconds against a two-hour hold, so 113 of
    the live record's 136 rows land on one day and describe the same handful of
    contracts over almost the same window. Read `effective_n` and `sessions`
    beside it; neither is optional.
    """
    wins: int
    losses: int
    unknown: int
    """Resolved with no book snapshot near the exit. Counted, never folded into
    a loss and never silently dropped."""
    net_dollars: float | None
    """Summed over the SAME `independent_rows(graded)` subset `effective_n`
    counts, never over the raw `graded` list -- a still-open position is
    re-scored every cycle it stays the top pick, so summing the raw rows
    overcounted this by roughly 20x (audit 2026-11-07 section 3.4; the
    6 Nov research note that first caught it by hand:
    docs/audit/research/shadow-trade-frequency-scaling-2026-11-06.md)."""
    median_pnl_pct: float | None
    sessions: int
    """Distinct Eastern market dates the kept rows fall on. The blunt,
    unarguable answer to "is 136 a sample size": on the live record it is 3."""
    effective_n: int
    """Non-overlapping hold windows among the kept graded rows.

    Computed by `tbot.learning.shadow.independent_rows` -- the interval sweep
    already in this repository, measured and tested there -- so there is one
    definition of independence rather than two that can drift apart. It is
    imported inside the function because `tbot.learning.shadow` imports this
    module at module scope; a module-level import here would be a cycle.
    """
    resolved_from: dt.datetime | None
    resolved_to: dt.datetime | None
    """The span the kept outcomes were actually taken over."""
    excluded_degraded: int
    """Kept out because the outcome landed inside a `DegradedWindow`."""
    undated: int
    """Rows whose outcome instant will not parse, so they could not be tested
    against the degraded windows. Kept in the counts and reported here rather
    than dropped, which would be survivorship bias by another door."""
    independent_wins: int = 0
    """Wins among the ``effective_n`` non-overlapping rows -- the SAME subset
    `effective_n` counts, taken from `independent_rows(graded)` once, so no
    reader (the dashboard's shadow panel included) re-implements the grouping
    and drifts from it. Additive, with a default, so every existing
    construction is unchanged."""

    @property
    def win_rate(self) -> float | None:
        return (self.wins / self.n) if self.n else None

    def describe(self) -> str:
        rate = "—" if self.win_rate is None else f"{self.win_rate:.1%}"
        net = "—" if self.net_dollars is None else f"${self.net_dollars:,.0f}"
        med = ("—" if self.median_pnl_pct is None
               else f"{self.median_pnl_pct:.1%}")
        return (f"{self.signal}: {self.n} graded rows over {self.sessions} "
                f"session(s) = {self.effective_n} independent window(s); "
                f"{self.wins} win(s) {rate}, net {net}, median {med}; "
                f"{self.unknown} unknown, {self.excluded_degraded} excluded "
                f"as degraded")


@dataclass(frozen=True, slots=True)
class GradedShadowRecord:
    """Every signal's graded record, plus what was taken out of it and why."""

    by_signal: tuple[SignalRecord, ...]
    windows: tuple[DegradedWindow, ...]
    rows_read: int
    excluded_degraded: int

    def describe(self) -> list[str]:
        lines = [f"{self.rows_read} recorded prediction(s); "
                 f"{self.excluded_degraded} excluded as degraded across "
                 f"{len(self.windows)} window(s)"]
        # WHAT WAS LOOKED FOR, beside what was found. "0 excluded as
        # degraded" reads as "the system was healthy" and it means "no
        # window of the one kind this detector can see". On 2026-09-22 the
        # difference was 14.5 hours of a mis-armed broker that left not one
        # row in the table this searches. Stale data is always visibly
        # stale, and so is a partial search.
        lines.append(f"  searched for: {DETECTS} -- "
                     f"{'/'.join(DESK_BLOCKED_MARKERS)}; and {HOST_GAP_DETECTS} -- "
                     f"{HOST_GAP_MARKER}")
        lines += [f"  degraded: {w.describe()}" for w in self.windows]
        lines += [f"  {s.describe()}" for s in self.by_signal]
        return lines


def graded_by_signal(conn: sqlite3.Connection, *,
                     start: dt.date | None = None,
                     end: dt.date | None = None,
                     exclude_degraded: bool = True) -> GradedShadowRecord:
    """The shadow record per signal, shaped so a reader cannot overstate it.

    Three deliberate things, each of which is a rule in CLAUDE.md section 5.

    **A row count is not a sample size.** `n` is rows; `sessions` is the
    distinct market dates they fall on and `effective_n` is the number of
    non-overlapping hold windows they describe. On the live record, read-only
    2026-09-21: 136 rows, **3 sessions**, and 113 of the 136 on one day. No
    caller can read 136 as 136 independent facts, because the two numbers that
    say otherwise are returned beside it and neither is optional.

    **An outage is not a market condition.** Any prediction whose outcome
    instant lands inside a `DegradedWindow` -- a span the record itself shows
    the desk could not act in -- is removed and counted. The windows are found
    from the ``rejection`` table, never from a hard-coded date.

    **UNKNOWN is kept and never folded.** A prediction resolved with no book
    snapshot near its exit is counted in `SignalRecord.unknown` and enters
    neither the wins nor the losses.

    ``exclude_degraded=False`` returns the unfiltered record, which is what a
    reader wants when the question is "how much did the outage cost us" rather
    than "what does the market say". The windows are returned either way:
    they used to be ``()`` when unfiltered, so the very report asked for to
    price an outage printed "0 excluded as degraded across 0 window(s)" -- which
    reads as healthy. ``exclude_degraded`` now decides only what they filter.
    """
    from tbot.learning.shadow import independent_rows

    rows = load_shadow_predictions(conn, start=start, end=end)
    found = tuple(all_degraded_windows(conn))
    windows = found if exclude_degraded else ()

    by_signal: dict[str, list[PredictionRow]] = {}
    dropped: dict[str, int] = {}
    undated: dict[str, int] = {}
    excluded = 0
    for row in rows:
        name = row.signal or "(unlabelled)"
        when = _placeable(row.outcome_at)
        if when is None:
            undated[name] = undated.get(name, 0) + 1
        elif any(w.covers(when) for w in windows):
            dropped[name] = dropped.get(name, 0) + 1
            excluded += 1
            continue
        by_signal.setdefault(name, []).append(row)

    out: list[SignalRecord] = []
    # The union, not just what survived. A signal whose every row was excluded
    # must still appear, saying n=0 and why -- vanishing from the report is how
    # an exclusion stops being visible and starts being silent.
    for name in sorted(set(by_signal) | set(dropped)):
        kept = by_signal.get(name, [])
        graded = [r for r in kept if r.resolution in ("WIN", "LOSS")]
        wins = sum(1 for r in graded if r.resolution == "WIN")
        pct = [r.pnl_pct for r in graded if r.pnl_pct is not None]
        stamps = [w for w in (_placeable(r.outcome_at) for r in graded)
                  if w is not None]
        independent = independent_rows(graded)
        # Over `independent`, never the raw `graded` list: the same still-open
        # position is re-scored every cycle it stays the top pick, so summing
        # every graded row's dollars counted the same resolved trade once per
        # redundant row (audit 2026-11-07 section 3.4 -- confirmed live,
        # opening_drive's reported net was -$9,181 against a correctly
        # deduplicated -$497, roughly 20x).
        pnl = [r.pnl_dollars for r in independent if r.pnl_dollars is not None]
        out.append(SignalRecord(
            signal=name,
            n=len(graded),
            wins=wins,
            losses=len(graded) - wins,
            unknown=sum(1 for r in kept if r.resolution == "UNKNOWN"),
            # No graded row means no measured money, which is None rather than
            # a $0.00 that reads like a flat result.
            net_dollars=(sum(pnl) if pnl else None),
            median_pnl_pct=_median(pct),
            sessions=len({r.market_date for r in graded}),
            effective_n=len(independent),
            resolved_from=(min(stamps) if stamps else None),
            resolved_to=(max(stamps) if stamps else None),
            excluded_degraded=dropped.get(name, 0),
            undated=undated.get(name, 0),
            independent_wins=sum(1 for r in independent
                                 if r.resolution == "WIN")))
    return GradedShadowRecord(by_signal=tuple(out), windows=found,
                              rows_read=len(rows), excluded_degraded=excluded)
