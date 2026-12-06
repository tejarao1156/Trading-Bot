"""Every trade the bot made or would have made, in one read-only view (item 17, 18 Nov 2026).

The operator's words (18 Nov 2026, 14:38 ET): "whatever trade it has done, it has to show in the
UI. This my trade, good trades, bad trades, and at the end of the day, you can assist on what all
trades and you can update the strategy."

**Four kinds, never blended.** Each is its own block under its own strategy, and no number is ever
summed across two of them:

* ``paper``   -- a real fill at the Webull paper venue, closed into a round trip. After fees, from
  the ledger. Simulator fills are not shown (a count says how many were left out).
* ``shadow``  -- a strategy's own pick that the risk rules allowed, graded on the recorded book
  (``shadow_prediction``, ``risk_allowed`` 1). Before fees, modelled, not a fill.
* ``what_if`` -- a trade a named gate stopped, or a counterfactual: the opening drive's confidence
  refusals, the rich-expiry lifted rows and the arms, a risk-refused own pick (``risk_allowed``
  0), and every ``long_term_prediction`` row. Graded the same way as ``shadow`` and read apart.
* ``blocked`` -- a MACD/RSI signal that never reached a priced row (``macd_rsi_bar`` outcome
  ``no-contract`` or ``blocked:*``). No dollars: the underlying's move in basis points.

**What this module does not do.** It writes nothing: no ``INSERT``, ``UPDATE``, ``DELETE`` or commit
(``tests/test_all_trades_view_cannot_reach_the_live_desk.py`` reads its source), and nothing on
the order path imports it. It never takes ``write_lock()`` itself. It does not read the Strategy
Lab journal (a 30 MB file; the Lab has its own section), the ``decision`` table (a dead writer) or
the exit-arm tables (phase 2).

**The rules this view holds, each paid for elsewhere in this repository.**

* *A row count is not a sample size* (CLAUDE.md section 5). The opening drive's confidence
  refusals wrote 100 rows on 18 Nov: 17 contracts, 4 independent trades, raw sum -$1,696 against
  -$90 independent. Independence is :func:`tbot.learning.shadow.independent_rows`, applied per
  Eastern day inside each block. The raw sum is never served. Below 30 independent trades a block
  says "insufficient" and carries no win rate.
* *An outage is not a market condition.* A row whose outcome landed inside a degraded window
  (:func:`tbot.storage.shadow.all_degraded_windows`) is left out of the shadow, what-if and blocked
  counts and counted in ``excluded_degraded``. Paper fills are real money and are never excluded.
* *The market's date is Eastern.* Days come from the exchange calendar; a timestamp is placed with
  ``market_date``. A refusal stamped 00:30 UTC belongs to the evening before.
* *Unknown is not zero.* A table that cannot be read is ``ok: false`` with a note, never an empty
  list. An ungraded row has ``pnl_dollars`` ``None``, and is in neither wins nor losses. A
  ceiling nobody could read has ``max`` ``None``.
* *A source that answers is not a source that is fresh.* ``sources`` is keyed per
  ``(table, kind)``: ``shadow_prediction`` holds the bot's own rows and the counterfactual rows,
  and counting one as the other made a dead loop look alive
  (``test_a_confidence_refusal_row_made_the_shadow_page_look_fresh``). Only a source with a
  measured cadence is ever called stale; the rest say "cadence not measured".
* *A capped writer looks like no picks.* The confidence-refusal writer stops at 100 rows a day.
  ``ceilings`` says ``used``, ``max`` and the instant it was reached.

The payload is bounded: 60 rows per kind per strategy per day, repeats (same contract and gate
inside one hold window) collapsed into one row that says how many rows it holds. The page polls
every five seconds through a public tunnel.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.compute.timeto import market_date
from tbot.data.chain import parse_occ_symbol
from tbot.learning.shadow import (
    ARMS_DAILY_CEILING_KEY,
    CONFIDENCE_REFUSAL_DAILY_CEILING_KEY,
    DESK_SHADOW_DAILY_CEILING_KEY,
    LIFTED_DAILY_CEILING_KEY,
    independent_rows,
    independent_windows,
)
from tbot.learning.tier_promotion import STRATEGY_TAGS, strategy_group_of
from tbot.market_calendar import ET, session_for
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.pnl_summary import METHOD_SENTENCE, summarize, summary_json
from tbot.storage.shadow import (
    ARM_SIGNALS,
    CONFIDENCE_REFUSAL_SIGNAL,
    COUNTERFACTUAL_SIGNALS,
    DESK_BELOW_BAR_SIGNALS,
    LONG_TERM_PREDICTION_TABLE,
    LONG_TERM_SIGNAL,
    RICH_LIFTED_SIGNAL,
    SHADOW_PREDICTION_TABLE,
    PredictionRow,
    all_degraded_windows,
    load_shadow_predictions,
)

log = logging.getLogger(__name__)

KINDS = ("paper", "shadow", "what_if", "blocked")
"""The four kinds, in the order a block is drawn."""

ROW_CAP = 60
"""Rows kept per kind per strategy per day, newest first. The rest are counted in ``rows_omitted``."""

FLOOR = MIN_SAMPLE
"""Independent observations below which a block says "insufficient" and serves no win rate
(CLAUDE.md section 5)."""

STRATEGIES = tuple(STRATEGY_TAGS)
"""The strategies that always get a block, so an empty day reads as a measured zero from a
readable source and not as a missing strategy."""

UNLABELLED = "(unlabelled)"

PNL_BASIS = {
    "paper": "after fees, from the ledger",
    "shadow": "before fees, modelled from the recorded book; not a fill",
    "what_if": "before fees, modelled from the recorded book; not a fill",
    "blocked": "no dollars: the underlying's move in basis points",
}
"""What each kind's money means. Served on every row so a figure never travels without it."""

BLOCKED_OUTCOME_PREFIX = "blocked:"
BLOCKED_OUTCOMES = ("no-contract",)
"""The ``macd_rsi_bar.outcome`` values that mean "a signal, and no priced row". ``refused-by-*``,
``proposed`` and ``filled`` already have a row elsewhere (``shadow_prediction`` or the ledger) and
are never listed twice."""

REFUSAL_RULES_SHOWN = 8
"""How many rules the day's refusal count line names."""

# The ceilings of the capped counterfactual writers: (label, settings key, signals counted).
# One row each; the arms share ONE ceiling over all three arm signals, as the writer counts them.
CEILINGS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("opening_drive confidence refusals", CONFIDENCE_REFUSAL_DAILY_CEILING_KEY,
     (CONFIDENCE_REFUSAL_SIGNAL,)),
    ("opening_drive rich-expiry lifted", LIFTED_DAILY_CEILING_KEY, (RICH_LIFTED_SIGNAL,)),
    ("opening_drive arms", ARMS_DAILY_CEILING_KEY, tuple(ARM_SIGNALS)),
    # DESK-SHADOW-BAR (item 19, 18 Nov 2026): ONE ceiling over the ten `<tag>_below_bar` names.
    ("signal_desk what-if rows (below the shadow bar)", DESK_SHADOW_DAILY_CEILING_KEY,
     tuple(DESK_BELOW_BAR_SIGNALS)),
)

MACD_BAR_CADENCE_S = 300.0
"""A MACD/RSI bar is five minutes; the writer writes one row per closed bar inside its signal
window, whatever the rule concluded (``schema.sql``, ``macd_rsi_bar``). The only source here whose
cadence is a fact and not a hope; every other source says "cadence not measured"."""

DESK_RESULT_NOTE = ("Desk readings are readings, not trades: a count line, never rows. 'With an "
                    "intent' is the readings that carried an order intent.")
LAB_NOTE = ("Strategy Lab trades are not listed here; they are on the Strategy Lab section of "
            "the Shadow / Learning tab.")
SHADOW_TOTALS_NOTE = ("These totals differ from the Shadow stats table above: a strategy's own pick "
                      "that a risk rule refused is listed here as a what-if, not as a shadow trade.")
REFUSALS_NOTE = "Market-wide: the refusal table records no strategy, so these are not split by one."


# --------------------------------------------------------------------------- reading the record

@dataclass
class _Read:
    """One source read: its value, or the reason it could not be read. Never both."""

    ok: bool
    value: Any = None
    note: str | None = None


def _try(label: str, fn: Callable[[], Any]) -> _Read:
    """``fn()`` as a :class:`_Read`. A read that fails is ``ok: False`` with words, never empty."""
    try:
        return _Read(True, fn())
    except sqlite3.Error as exc:
        log.warning("all trades: %s could not be read: %s", label, exc)
        return _Read(False, None, f"{label} could not be read: {exc}")
    except Exception as exc:                        # a panel never raises
        log.exception("all trades: %s could not be read", label)
        return _Read(False, None, f"{label} could not be read: {type(exc).__name__}")


@dataclass
class Facts:
    """Everything the view reads from the ledger, as rows, instants and counts.

    Held by the route per (published view, Eastern date). It holds INSTANTS and rows, never an
    age: an age is computed per request in :func:`assemble`, so a stalled loop cannot freeze one.
    """

    days: tuple[dt.date, ...]
    shadow: _Read = field(default_factory=lambda: _Read(False))
    long_term: _Read = field(default_factory=lambda: _Read(False))
    bars: _Read = field(default_factory=lambda: _Read(False))
    desk: _Read = field(default_factory=lambda: _Read(False))
    refusals: _Read = field(default_factory=lambda: _Read(False))
    windows: _Read = field(default_factory=lambda: _Read(False))
    newest: dict[tuple[str, str], _Read] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        """Every source answered. A read with a failed source is not held for the cycle: the route
        reads again on the next request, so a transient failure does not stay (item 17 review, S3)."""
        reads = (self.shadow, self.long_term, self.bars, self.desk, self.refusals, self.windows,
                 *self.newest.values())
        return bool(self.newest) and all(r.ok for r in reads)


def session_days(now: dt.datetime, count: int) -> list[dt.date]:
    """The last ``count`` exchange sessions up to the market date of ``now``, newest first.

    From the exchange calendar (``session_for``), never a weekday guess: a holiday is not a day,
    and July 3 2026 is a full closure. The market date is Eastern, never UTC.
    """
    day = market_date(now)
    out: list[dt.date] = []
    for _ in range(max(60, count * 4)):
        if session_for(day) is not None:
            out.append(day)
            if len(out) >= count:
                break
        day -= dt.timedelta(days=1)
    return out


def _utc_text(moment: dt.datetime) -> str:
    return moment.astimezone(dt.UTC).isoformat()


def _et_midnight(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(0), tzinfo=ET)


def _parse(raw: Any) -> dt.datetime | None:
    """An aware instant from stored text, or None. A naive stamp is not placed by guessing UTC."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        moment = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _newest_instant(ro: sqlite3.Connection, sql: str, column: str) -> dt.datetime | None:
    row = ro.execute(sql).fetchone()
    return _parse(row[column]) if row is not None else None


_BARS_SQL = (
    "SELECT day, bar_ts, closes_at, status, side, reason, outcome, outcome_detail, "
    "occ_symbol, ret_30m_bp, ret_60m_bp, grade_30m, grade_60m "
    "FROM macd_rsi_bar WHERE day >= ? AND day <= ? ORDER BY bar_ts")
_BARS_SQL_WITH_BEST = (
    "SELECT day, bar_ts, closes_at, status, side, reason, outcome, outcome_detail, "
    "occ_symbol, ret_30m_bp, ret_60m_bp, grade_30m, grade_60m, best_outcome "
    "FROM macd_rsi_bar WHERE day >= ? AND day <= ? ORDER BY bar_ts")
"""The two ways the bar rows are read: with ``best_outcome`` (v23 and later) and without (a read-only ledger a build before
v23 migrated). Whole constants, so the view's guard still sees only SELECTs."""


def _has_best_outcome(ro: sqlite3.Connection) -> bool:
    """Whether the ledger has ``macd_rsi_bar.best_outcome`` (S-C8). Asked with a SELECT that names the column; the
    dashboard may start before the bot migrates, and the page then reads by ``outcome``."""
    try:
        ro.execute("SELECT best_outcome FROM macd_rsi_bar LIMIT 0")
    except sqlite3.OperationalError:
        return False
    return True


def read_facts(ro: sqlite3.Connection, days: Sequence[dt.date]) -> Facts:
    """Read every source for ``days`` on the read-only connection ``ro``. Writes nothing.

    Each source is read on its own: one that fails is ``ok: False`` with a note and the others
    are still drawn. ``ro`` is the dashboard's PRIVATE read-only connection (``_ro_read``).
    """
    first, last = min(days), max(days)
    facts = Facts(days=tuple(days))
    facts.shadow = _try("shadow_prediction", lambda: load_shadow_predictions(
        ro, start=first, end=last, table=SHADOW_PREDICTION_TABLE))
    facts.long_term = _try("long_term_prediction", lambda: load_shadow_predictions(
        ro, start=first, end=last, table=LONG_TERM_PREDICTION_TABLE))
    facts.bars = _try("macd_rsi_bar", lambda: [dict(r) for r in ro.execute(
        _BARS_SQL_WITH_BEST if _has_best_outcome(ro) else _BARS_SQL,
        (first.isoformat(), last.isoformat())).fetchall()])
    facts.desk = _try("signal_desk_decision_features", lambda: [dict(r) for r in ro.execute(
        "SELECT market_date, cycle_at, signal_name, confidence, quote_age_s "
        "FROM signal_desk_decision_features WHERE market_date >= ? AND market_date <= ?",
        (first.isoformat(), last.isoformat())).fetchall()])
    # `as_of` is UTC text. The text range is only a coarse pre-filter, a day wide on each side, so
    # that no stamp in another offset is lost; the Eastern day of each row is decided in Python.
    low = _utc_text(_et_midnight(first - dt.timedelta(days=1)))
    high = _utc_text(_et_midnight(last + dt.timedelta(days=2)))
    facts.refusals = _try("rejection", lambda: [(r["as_of"], r["rule_code"]) for r in ro.execute(
        "SELECT as_of, rule_code FROM rejection WHERE as_of >= ? AND as_of < ?",
        (low, high)).fetchall()])
    facts.windows = _try("the degraded windows", lambda: list(all_degraded_windows(ro)))
    facts.newest = {
        (SHADOW_PREDICTION_TABLE, "shadow"): _try("shadow_prediction",
                                                  lambda: _newest_own_shadow(ro)),
    }
    facts.newest[(SHADOW_PREDICTION_TABLE, "what_if")] = _try(
        "shadow_prediction", lambda: _newest_what_if(ro))
    facts.newest[(LONG_TERM_PREDICTION_TABLE, "what_if")] = _try(
        "long_term_prediction", lambda: _newest_of(
            ro, "SELECT cycle_at AS at FROM long_term_prediction "
                "ORDER BY market_date DESC, cycle_at DESC LIMIT 1"))
    facts.newest[("macd_rsi_bar", "blocked")] = _try(
        "macd_rsi_bar", lambda: _newest_of(
            ro, "SELECT closes_at AS at FROM macd_rsi_bar ORDER BY day DESC, bar_ts DESC LIMIT 1"))
    facts.newest[("signal_desk_decision_features", "desk_readings")] = _try(
        "signal_desk_decision_features", lambda: _newest_of(
            ro, "SELECT cycle_at AS at FROM signal_desk_decision_features "
                "ORDER BY market_date DESC, cycle_at DESC LIMIT 1"))
    facts.newest[("rejection", "refusals")] = _try(
        "rejection", lambda: _newest_of(
            ro, "SELECT as_of AS at FROM rejection ORDER BY rejection_id DESC LIMIT 1"))
    return facts


def _newest_of(ro: sqlite3.Connection, sql: str) -> dt.datetime | None:
    return _newest_instant(ro, sql, "at")


def _newest_own_shadow(ro: sqlite3.Connection) -> dt.datetime | None:
    """The newest own-tag row the risk rules allowed: ``shadow``, never a counterfactual."""
    marks = ",".join("?" for _ in COUNTERFACTUAL_SIGNALS)
    row = ro.execute(
        "SELECT cycle_at AS at FROM shadow_prediction WHERE risk_allowed = 1 "
        f"AND signal != '{LONG_TERM_SIGNAL}' AND (signal IS NULL OR signal NOT IN ({marks})) "
        "ORDER BY market_date DESC, cycle_at DESC LIMIT 1", COUNTERFACTUAL_SIGNALS).fetchone()
    return _parse(row["at"]) if row is not None else None


def _newest_what_if(ro: sqlite3.Connection) -> dt.datetime | None:
    marks = ",".join("?" for _ in COUNTERFACTUAL_SIGNALS)
    row = ro.execute(
        f"SELECT cycle_at AS at FROM shadow_prediction WHERE signal != '{LONG_TERM_SIGNAL}' "
        f"AND (signal IN ({marks}) OR risk_allowed = 0) "
        "ORDER BY market_date DESC, cycle_at DESC LIMIT 1", COUNTERFACTUAL_SIGNALS).fetchone()
    return _parse(row["at"]) if row is not None else None


# ------------------------------------------------------------------------------- shaping rows

def _et(moment: dt.datetime | None) -> str | None:
    return moment.astimezone(ET).isoformat() if moment is not None else None


def _round(value: Any, places: int = 4) -> float | None:
    """A stored number to places, or None. Unknown is not zero."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = round(float(value), places)
    except (TypeError, ValueError):
        return None
    return out if out == out and out not in (float("inf"), float("-inf")) else None


def _contract(occ: str | None) -> dict[str, Any]:
    """Right, strike and expiry read from an OCC symbol; ``None`` for each when it will not parse."""
    if not occ:
        return {"right": None, "strike": None, "expiry": None}
    try:
        _root, expiry, right, strike = parse_occ_symbol(occ)
    except ValueError:
        return {"right": None, "strike": None, "expiry": None}
    return {"right": "call" if right == "C" else "put" if right == "P" else None,
            "strike": strike, "expiry": expiry.isoformat()}


def _result_of(row: PredictionRow) -> str:
    """``win``, ``loss``, ``open`` or ``unknown``. An ungraded row is none of the first two."""
    if not row.resolved:
        return "open"
    if row.resolution == "WIN":
        return "win"
    if row.resolution == "LOSS":
        return "loss"
    return "unknown"


def _classify(row: PredictionRow, table: str) -> tuple[str, str, str | None] | None:
    """``(strategy, kind, gate)`` for a prediction row, or ``None`` for a row that is not ours.

    ``long_term_prediction`` rows are all ``what_if`` (the strategy's own record is the ledger and
    ``paper``). In ``shadow_prediction`` a counterfactual signal is ``what_if`` whatever its
    ``risk_allowed``; an own-tag row is ``shadow`` when the risk rules allowed it and ``what_if``
    when one refused it (the rule ``tier_promotion`` already uses, "finding #10"). A ``long_term``
    row that is still in the shared table is a straggler the segregation left behind; it is read
    from its own table and never counted twice.
    """
    if table == LONG_TERM_PREDICTION_TABLE:
        return (row.signal or LONG_TERM_SIGNAL, "what_if", row.refusing_rule)
    if row.signal == LONG_TERM_SIGNAL:
        return None
    if row.signal in DESK_BELOW_BAR_SIGNALS:
        # DESK-SHADOW-BAR (item 19): a desk view under the shared bar. Its own strategy, never the
        # opening drive's: `COUNTERFACTUAL_SIGNALS` also holds these ten names, so this test
        # comes first.
        return ("signal_desk", "what_if", row.refusing_rule or row.signal)
    if row.signal in COUNTERFACTUAL_SIGNALS:
        return ("opening_drive", "what_if", row.refusing_rule or row.signal)
    strategy = strategy_group_of(row.signal) or row.signal or UNLABELLED
    if row.risk_allowed:
        return (strategy, "shadow", None)
    return (strategy, "what_if", row.refusing_rule)


@dataclass
class _Item:
    row: PredictionRow
    strategy: str
    kind: str
    gate: str | None


@dataclass
class _Group:
    first: _Item
    count: int = 1
    ends: dt.datetime | None = None


def _collapse(items: Sequence[_Item]) -> list[_Group]:
    """Repeats of one contract and gate inside one hold window, as one group that counts them.

    ``items`` are in time order. A row starts a new group when its instant is at or after the end
    of the open group's hold window (the first row's ``resolve_after``): the same contract on the
    next window is the next observation, not a repeat. The totals are taken over every row before
    this runs; collapsing only shortens what is listed.
    """
    open_by_key: dict[tuple[str, str | None], _Group] = {}
    groups: list[_Group] = []
    for item in items:
        key = (item.row.occ_symbol, item.gate)
        held = open_by_key.get(key)
        if (held is not None and held.ends is not None and item.row.cycle_at is not None
                and item.row.cycle_at < held.ends):
            held.count += 1
            continue
        group = _Group(first=item, ends=item.row.resolve_after)
        open_by_key[key] = group
        groups.append(group)
    return groups


def _prediction_row(group: _Group, independent_ids: set[int], graded_ids: set[int]) -> dict[str, Any]:
    item = group.first
    row = item.row
    result = _result_of(row)
    graded = id(row) in graded_ids
    return {
        "kind": item.kind, "strategy": item.strategy, "signal": row.signal,
        "source_table": row.table, "source_id": row.id,
        "at": _et(row.cycle_at), "contract": row.occ_symbol, **_contract(row.occ_symbol),
        "dte": row.dte, "quantity": row.quantity,
        "entry": _round(row.entry_price), "exit": _round(row.exit_price) if graded else None,
        "exit_at": _et(row.exit_at) if graded else None,
        "due_at": _et(row.resolve_after) if result == "open" else None,
        "pnl_dollars": _round(row.pnl_dollars, 2) if graded else None,
        "pnl_basis": PNL_BASIS[item.kind], "result": result,
        "gate": item.gate, "risk_allowed": bool(row.risk_allowed),
        "independent": (id(row) in independent_ids) if graded else None,
        "repeats": group.count,
    }


def _summary(s: Any) -> dict[str, Any]:
    """`summary_json` without its `method` sentence: the same 155 characters in every block of the payload, served once at the top
    (`summary_method`). A copy in each of 150 blocks was 10.5% of a five-day payload."""
    out = summary_json(s)
    out.pop("method", None)
    return out


def _counts(items: Sequence[_Item], *, excluded: int) -> tuple[dict[str, Any], set[int], set[int]]:
    """The block's counts, and the ids of the independent and of the graded rows.

    ``independent_*`` are taken over :func:`independent_rows` of the graded rows -- the one
    definition of "independent" in the repository. There is no raw dollar sum here, and no raw
    win count: a still-open position is re-scored every cycle, and summing those rows counts one
    trade once per cycle.
    """
    graded = [i.row for i in items if i.row.resolution in ("WIN", "LOSS") and i.row.resolved]
    independent = independent_rows(graded)
    wins = sum(1 for r in independent if r.resolution == "WIN")
    pnl = [r.pnl_dollars for r in independent if r.pnl_dollars is not None]
    priced = [r for r in independent if r.pnl_dollars is not None]
    enough = len(independent) >= FLOOR
    counts = {
        "rows": len(items), "graded": len(graded),
        "unknown": sum(1 for i in items if i.row.resolved
                       and i.row.resolution not in ("WIN", "LOSS")),
        "open": sum(1 for i in items if not i.row.resolved),
        "contracts": len({i.row.occ_symbol for i in items}),
        "independent_n": len(independent), "independent_wins": wins,
        "independent_losses": len(independent) - wins,
        "independent_net": _round(sum(pnl), 2) if pnl else None,
        "verdict": "measured" if enough else "insufficient",
        "win_rate": _round(wins / len(independent), 4) if enough else None,
        "floor": FLOOR, "excluded_degraded": excluded,
        # MONEY-FIGURES (25 Nov 2026, INV-11): the net's n, mean, SE and one-sided 95% t bound, or the reason it has no SE. A
        # block is one day's rows, so it is one session and has no SE of its own (the windows of a day are not independent).
        "summary": _summary(summarize([r.pnl_dollars for r in priced], unit="window",
                                      session_keys=[r.market_date for r in priced])),
    }
    return counts, {id(r) for r in independent}, {id(r) for r in graded}


def _prediction_block(items: list[_Item], *, excluded: int, source: _Read) -> dict[str, Any]:
    """One ``(strategy, kind)`` block from prediction rows, or the reason the source was unread."""
    if not source.ok:
        return {"ok": False, "note": source.note, "counts": None, "rows": [], "rows_omitted": 0}
    counts, independent_ids, graded_ids = _counts(items, excluded=excluded)
    groups = _collapse(items)
    groups.sort(key=lambda g: g.first.row.cycle_at or dt.datetime.min.replace(tzinfo=dt.UTC),
                reverse=True)
    shown = groups[:ROW_CAP]
    counts["rows_collapsed"] = sum(g.count - 1 for g in groups)
    return {"ok": True, "note": None, "counts": counts,
            "rows": [_prediction_row(g, independent_ids, graded_ids) for g in shown],
            "rows_omitted": len(groups) - len(shown)}


def _trip_signal(trip: Any) -> str:
    """The raw tag a round trip's opening order carried, or ``(unlabelled)``. Never dropped."""
    return str((trip.why_bought or {}).get("strategy") or UNLABELLED)


def _trip_strategy(trip: Any) -> str:
    """The strategy GROUP of a round trip: a signal_desk fill is tagged "mean_reversion" and lands
    in the signal_desk block beside its shadow rows, which are grouped the same way (item 17
    review, S2). A tag no group claims keeps its own name."""
    signal = _trip_signal(trip)
    return strategy_group_of(signal) or signal


def _paper_block(trips: Sequence[Any] | None, strategy: str, day: dt.date) -> dict[str, Any]:
    """Real Webull round trips closed on ``day`` for ``strategy``. After fees, never excluded.

    **Lots and independent windows are two numbers (RD20-1, 20 Nov 2026).** ``lots`` is every closed real lot and
    ``lots_wins``, ``lots_losses`` and ``lots_net`` are the real money. ``independent_n`` counts WINDOWS: a lot is
    independent only when its hold window does not overlap the previous kept lot's, by the repository's own
    :func:`tbot.learning.shadow.independent_rows` (8 lots were called "8 independent trades" on 20 Nov). The
    ``independent_wins``, ``independent_losses`` and ``independent_net`` are those windows' lots, and the floor word
    ("insufficient" under 30) is judged on the windows."""
    if trips is None:
        return {"ok": False, "note": "the trade ledger could not be read", "counts": None,
                "rows": [], "rows_omitted": 0, "other_venue": None}
    mine = [t for t in trips if _trip_strategy(t) == strategy and t.closed_on == day]
    real = [t for t in mine if t.venue == "webull"]
    mine.sort(key=lambda t: t.closed_at, reverse=True)
    real.sort(key=lambda t: t.closed_at, reverse=True)
    kept = independent_windows(real, opened=lambda t: t.opened_at, closed=lambda t: t.closed_at)
    kept_ids = {id(t) for t in kept}
    lots_wins = sum(1 for t in real if t.won)
    wins = sum(1 for t in kept if t.won)
    enough = len(kept) >= FLOOR
    counts = {
        "rows": len(real), "graded": len(real), "unknown": 0, "open": 0,
        "contracts": len({t.occ_symbol for t in real}),
        "lots": len(real), "lots_wins": lots_wins, "lots_losses": len(real) - lots_wins,
        "lots_net": _round(sum(t.net for t in real), 2) if real else None,
        "independent_n": len(kept), "independent_wins": wins,
        "independent_losses": len(kept) - wins,
        "independent_net": _round(sum(t.net for t in kept), 2) if kept else None,
        "verdict": "measured" if enough else "insufficient",
        "win_rate": _round(wins / len(kept), 4) if enough else None,
        "floor": FLOOR, "excluded_degraded": 0, "rows_collapsed": 0,
        # MONEY-FIGURES (25 Nov 2026, INV-11): the windows' summary (beside `independent_net`) and the lots' (beside `lots_net`).
        # One day's block is one session: no SE of its own, and the reason is served.
        "summary": _summary(summarize([t.net for t in kept], session_keys=[t.closed_on for t in kept], unit="window")),
        "lots_summary": _summary(summarize([t.net for t in real], session_keys=[t.closed_on for t in real], unit="lot")),
    }
    rows = []
    for t in real[:ROW_CAP]:
        rows.append({
            "kind": "paper", "strategy": strategy, "signal": _trip_signal(t),
            "source_table": "fill", "source_id": t.exit_order_id,
            "at": _et(t.closed_at), "opened_at": _et(t.opened_at),
            "contract": t.occ_symbol, **_contract(t.occ_symbol), "dte": None,
            "quantity": t.quantity, "entry": _round(t.entry_price), "exit": _round(t.exit_price),
            "exit_at": _et(t.closed_at), "due_at": None,
            "pnl_dollars": _round(t.net, 2), "pnl_basis": PNL_BASIS["paper"],
            "result": "win" if t.won else "loss",
            "gate": (t.why_sold or {}).get("reason"), "risk_allowed": True,
            "independent": id(t) in kept_ids, "repeats": 1,
            "held_minutes": _round(t.held_minutes, 1),
        })
    return {"ok": True, "note": None, "counts": counts, "rows": rows,
            "rows_omitted": len(real) - len(rows), "other_venue": len(mine) - len(real)}


BLOCKED_BAR_WINDOW_AFTER_CLOSE = dt.timedelta(minutes=5)
"""A signal fires on its bar's close and a later cycle may still price it for one more bar (an older signal is dropped
by the strategy), so a shadow row of the same contract written from the bar's open to five minutes after its close
belongs to that bar."""


def _bar_outcome(bar: Mapping[str, Any]) -> str:
    """The furthest outcome of a bar (``best_outcome``); a row written before the column existed has only its latest
    word, which is what it is read by (S-C8: unknown is not "never blocked")."""
    return str(bar.get("best_outcome") or bar.get("outcome") or "")


def _macd_rsi_rows_by_contract(shadow: _Read | None) -> dict[str, list[dt.datetime]]:
    """``occ_symbol -> cycle_at`` of every ``macd_rsi`` prediction row (any kind), or empty when the table could not
    be read (nothing is then taken out, and the page already says the source did not answer)."""
    out: dict[str, list[dt.datetime]] = defaultdict(list)
    if shadow is None or not shadow.ok:
        return out
    for row in shadow.value:
        got = _classify(row, SHADOW_PREDICTION_TABLE)
        if got is not None and got[0] == "macd_rsi" and row.cycle_at is not None:
            out[row.occ_symbol].append(row.cycle_at)
    return out


def _has_shadow_row(bar: Mapping[str, Any], rows: Mapping[str, Sequence[dt.datetime]]) -> bool:
    """The bar's contract has a ``macd_rsi`` prediction row written inside the bar's window: it is a trade in the shadow
    box, and listing it as blocked too counts one signal twice (finding UI-N19)."""
    occ_symbol = bar.get("occ_symbol")
    start, closes = _parse(bar.get("bar_ts")), _parse(bar.get("closes_at"))
    if not occ_symbol or start is None or closes is None:
        return False
    end = closes + BLOCKED_BAR_WINDOW_AFTER_CLOSE
    return any(start <= at <= end for at in rows.get(occ_symbol, ()))


def _blocked_block(bars: _Read, day: dt.date, shadow: _Read | None = None) -> dict[str, Any]:
    """MACD/RSI signals that never reached a priced row, from ``macd_rsi_bar``. No dollars.

    A bar is counted by its FURTHEST outcome (``best_outcome``), not by its latest word: a signal that was proposed
    and a cycle later read ``no-contract`` is one signal that reached the order (S-C8). A bar whose contract also
    has a ``macd_rsi`` prediction row inside its window is left out, because that row is its trade (a row written
    before ``best_outcome`` existed has only the latest word)."""
    if not bars.ok:
        return {"ok": False, "note": bars.note, "counts": None, "rows": [], "rows_omitted": 0}
    today = [b for b in bars.value if b["day"] == day.isoformat()]
    rows_by_contract = _macd_rsi_rows_by_contract(shadow)
    blocked = [b for b in today
               if (_bar_outcome(b) in BLOCKED_OUTCOMES
                   or _bar_outcome(b).startswith(BLOCKED_OUTCOME_PREFIX))
               and not _has_shadow_row(b, rows_by_contract)]
    blocked.sort(key=lambda b: b["bar_ts"], reverse=True)
    rows = []
    for b in blocked[:ROW_CAP]:
        best, latest = _bar_outcome(b), str(b.get("outcome") or "")
        detail = f" ({b['outcome_detail']})" if b.get("outcome_detail") and best == latest else ""
        also = f" (latest: {latest})" if best != latest else ""
        rows.append({
            "kind": "blocked", "strategy": "macd_rsi", "signal": "macd_rsi",
            "source_table": "macd_rsi_bar", "source_id": f"{b['day']}|{b['bar_ts']}",
            "at": _et(_parse(b["closes_at"])), "contract": b.get("occ_symbol"),
            **_contract(b.get("occ_symbol")), "side": b.get("side"), "dte": None,
            "quantity": None, "entry": None, "exit": None, "exit_at": None, "due_at": None,
            "pnl_dollars": None, "pnl_basis": PNL_BASIS["blocked"], "result": "blocked",
            "gate": f"{best}{detail}{also}", "risk_allowed": False,
            "independent": None, "repeats": 1,
            "und_30m_bp": _round(b.get("ret_30m_bp"), 1),
            "und_60m_bp": _round(b.get("ret_60m_bp"), 1),
            "grade_30m": b.get("grade_30m"), "grade_60m": b.get("grade_60m"),
        })
    counts = {"rows": len(blocked), "bars": len(today),
              "signals": sum(1 for b in today if b["status"] == "signal")}
    return {"ok": True, "note": None, "counts": counts, "rows": rows,
            "rows_omitted": len(blocked) - len(rows)}


def _covered(when: dt.datetime | None, windows: Sequence[Any]) -> bool:
    return when is not None and when.tzinfo is not None and any(w.covers(when) for w in windows)


def _split_by_day(read: _Read, table: str, days: Sequence[dt.date], windows: _Read
                  ) -> tuple[dict[dt.date, list[_Item]], dict[dt.date, dict[tuple[str, str], int]]]:
    """Prediction rows as :class:`_Item` per Eastern day, with degraded rows taken out and counted.

    The exclusion is the one ``graded_by_signal`` applies: a row whose outcome instant (or, while
    open, the instant it is due) lies inside a degraded window is left out. When the windows could
    not be read nothing is excluded, and ``degraded.ok`` says so.
    """
    wanted = set(days)
    kept: dict[dt.date, list[_Item]] = defaultdict(list)
    dropped: dict[dt.date, dict[tuple[str, str], int]] = defaultdict(lambda: defaultdict(int))
    spans = windows.value if windows.ok else []
    for row in (read.value if read.ok else []):
        if row.market_date not in wanted:
            continue
        got = _classify(row, table)
        if got is None:
            continue
        strategy, kind, gate = got
        if _covered(row.outcome_at, spans):
            dropped[row.market_date][(strategy, kind)] += 1
            continue
        kept[row.market_date].append(_Item(row, strategy, kind, gate))
    return kept, dropped


def _day_ceilings(rows: Sequence[PredictionRow], config: Mapping[str, Any] | None
                  ) -> list[dict[str, Any]]:
    """For each capped writer: rows used that day, its ceiling, and when it was reached."""
    out = []
    for label, key, signals in CEILINGS:
        mine = [r for r in rows if r.signal in signals]
        raw = (config or {}).get(key)
        ceiling = raw if isinstance(raw, int) and not isinstance(raw, bool) else None
        reached = None if ceiling is None else len(mine) >= ceiling
        last = max((r.cycle_at for r in mine if r.cycle_at is not None), default=None)
        out.append({"label": label, "key": key, "used": len(mine), "max": ceiling,
                    "reached": reached,
                    "reached_at": _et(last) if reached else None})
    return out


def _desk_line(desk: _Read, day: dt.date) -> dict[str, Any]:
    """The signal desk's readings for the day: a count line, never trade rows."""
    if not desk.ok:
        return {"ok": False, "note": desk.note, "readings": None, "with_intent": None,
                "highest_confidence": None, "highest_signal": None, "cycles": None}
    mine = [r for r in desk.value if r["market_date"] == day.isoformat()]
    scored = [r for r in mine if r.get("confidence") is not None]
    top = max(scored, key=lambda r: r["confidence"], default=None)
    return {"ok": True, "note": DESK_RESULT_NOTE, "readings": len(mine),
            "with_intent": sum(1 for r in mine if r.get("quote_age_s") is not None),
            "highest_confidence": _round(top["confidence"], 3) if top else None,
            "highest_signal": top["signal_name"] if top else None,
            "cycles": len({r["cycle_at"] for r in mine})}


def _refusal_days(refusals: _Read) -> dict[dt.date, dict[str, int]]:
    """Refusal counts per Eastern day per rule. The day of a stamp is its Eastern date."""
    out: dict[dt.date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for as_of, rule in (refusals.value if refusals.ok else []):
        when = _parse(as_of)
        if when is None:
            continue
        out[market_date(when)][str(rule)] += 1
    return out


def _refusal_line(refusals: _Read, by_day: dict[dt.date, dict[str, int]], day: dt.date
                  ) -> dict[str, Any]:
    if not refusals.ok:
        return {"ok": False, "note": refusals.note, "total": None, "by_rule": []}
    rules = sorted(by_day.get(day, {}).items(), key=lambda kv: (-kv[1], kv[0]))
    return {"ok": True, "note": REFUSALS_NOTE, "total": sum(n for _, n in rules),
            "by_rule": [{"rule": r, "n": n} for r, n in rules[:REFUSAL_RULES_SHOWN]]}


def _strategy_order(names: set[str]) -> list[str]:
    return list(STRATEGIES) + sorted(n for n in names if n not in STRATEGIES)


@dataclass
class _Prepared:
    """The prediction rows sorted into days, kinds and strategies once, for every day."""

    shadow_items: dict[dt.date, list[_Item]]
    shadow_dropped: dict[dt.date, dict[tuple[str, str], int]]
    lt_items: dict[dt.date, list[_Item]]
    lt_dropped: dict[dt.date, dict[tuple[str, str], int]]
    refusal_days: dict[dt.date, dict[str, int]]
    rows_read: dict[tuple[str, str], int]


def _prepare(facts: Facts) -> _Prepared:
    shadow_items, shadow_dropped = _split_by_day(
        facts.shadow, SHADOW_PREDICTION_TABLE, facts.days, facts.windows)
    lt_items, lt_dropped = _split_by_day(
        facts.long_term, LONG_TERM_PREDICTION_TABLE, facts.days, facts.windows)
    rows_read: dict[tuple[str, str], int] = defaultdict(int)
    for table, items, dropped in ((SHADOW_PREDICTION_TABLE, shadow_items, shadow_dropped),
                                  (LONG_TERM_PREDICTION_TABLE, lt_items, lt_dropped)):
        for day_items in items.values():
            for item in day_items:
                rows_read[(table, item.kind)] += 1
        for per_day in dropped.values():
            for (_strategy, kind), n in per_day.items():
                rows_read[(table, kind)] += n
    return _Prepared(shadow_items, shadow_dropped, lt_items, lt_dropped,
                     _refusal_days(facts.refusals), rows_read)


def assemble_day(facts: Facts, prepared: _Prepared, trips: Sequence[Any] | None,
                 day: dt.date, *, config: Mapping[str, Any] | None,
                 is_today: bool) -> dict[str, Any]:
    """One Eastern day's block. Pure: it reads ``facts`` and ``trips``, never the ledger."""
    day_items = {SHADOW_PREDICTION_TABLE: prepared.shadow_items.get(day, []),
                 LONG_TERM_PREDICTION_TABLE: prepared.lt_items.get(day, [])}
    dropped: dict[tuple[str, str], int] = defaultdict(int)
    for table_dropped in (prepared.shadow_dropped, prepared.lt_dropped):
        for key, n in table_dropped.get(day, {}).items():
            dropped[key] += n
    sources = {SHADOW_PREDICTION_TABLE: facts.shadow, LONG_TERM_PREDICTION_TABLE: facts.long_term}
    names = {i.strategy for items in day_items.values() for i in items} | set(STRATEGIES)
    names |= {strategy for strategy, _kind in dropped}
    # A round trip is a trade whatever strategy name it carries: one nobody listed still shows.
    names |= {_trip_strategy(t) for t in (trips or []) if t.closed_on == day}
    strategies = []
    for name in _strategy_order(names):
        kinds: dict[str, Any] = {"paper": _paper_block(trips, name, day)}
        for kind in ("shadow", "what_if"):
            if name == LONG_TERM_SIGNAL and kind == "shadow":
                continue                    # long_term's own record is the ledger and its what-ifs
            table = (LONG_TERM_PREDICTION_TABLE if name == LONG_TERM_SIGNAL
                     else SHADOW_PREDICTION_TABLE)
            items = [i for i in day_items[table] if i.strategy == name and i.kind == kind]
            kinds[kind] = _prediction_block(items, excluded=dropped.get((name, kind), 0),
                                            source=sources[table])
        if name == "macd_rsi":
            kinds["blocked"] = _blocked_block(facts.bars, day, facts.shadow)
        strategies.append({"name": name, "kinds": kinds})
    # The ceilings count what the writer WROTE that day, before any degraded row is set aside.
    written = ([r for r in facts.shadow.value if r.market_date == day]
               if facts.shadow.ok else [])
    return {
        "date": day.isoformat(), "is_today": is_today, "strategies": strategies,
        "excluded_degraded": sum(dropped.values()),
        "ceilings": _day_ceilings(written, config) if facts.shadow.ok else [],
        "desk": _desk_line(facts.desk, day),
        "refusals": _refusal_line(facts.refusals, prepared.refusal_days, day),
    }


# ------------------------------------------------------------------------------------ sources

def _macd_window(now: dt.datetime, config: Mapping[str, Any] | None
                 ) -> tuple[dt.datetime, dt.datetime] | None:
    """When the MACD/RSI bar writer is expected to be writing today: first to last bar close."""
    session = session_for(market_date(now))
    cfg = config or {}
    first, last = cfg.get("macd_rsi_first_signal_min"), cfg.get("macd_rsi_last_signal_min")
    numbers = (isinstance(first, (int, float)) and not isinstance(first, bool)
               and isinstance(last, (int, float)) and not isinstance(last, bool))
    if session is None or not numbers:
        return None
    return (session.open + dt.timedelta(minutes=float(first)),
            min(session.open + dt.timedelta(minutes=float(last)), session.close))


def _cadence(key: tuple[str, str], newest: dt.datetime | None, now: dt.datetime,
             stale_cycles: int, config: Mapping[str, Any] | None
             ) -> tuple[float | None, str, bool | None]:
    """``(cadence_s, note, stale)`` for one source.

    Only a source whose writer runs on a clock has a cadence; the rest are event-driven (a row
    exists when a candidate or a refusal does), and a quiet hour is not a dead writer. Those say
    "cadence not measured" and are never called stale. The MACD/RSI bar writer writes one row per
    closed five-minute bar inside its signal window, so it is judged only inside that window.
    """
    if key != ("macd_rsi_bar", "blocked"):
        return None, "cadence not measured", None
    window = _macd_window(now, config)
    if window is None:
        return None, "cadence not measured: the signal window is not readable", None
    grace = dt.timedelta(seconds=MACD_BAR_CADENCE_S * stale_cycles)
    if not (window[0] + grace <= now <= window[1] + dt.timedelta(seconds=MACD_BAR_CADENCE_S)):
        return (MACD_BAR_CADENCE_S,
                "one row per closed five-minute bar; judged only inside the signal window", None)
    limit = stale_cycles * MACD_BAR_CADENCE_S
    stale = True if newest is None else (now - newest).total_seconds() > limit
    return (MACD_BAR_CADENCE_S,
            f"one row per closed five-minute bar; stale after {stale_cycles} bars", stale)


def _source(table: str, kind: str, label: str, read: _Read | None, newest: _Read | None,
            rows_read: int | None, now: dt.datetime, stale_cycles: int,
            config: Mapping[str, Any] | None) -> dict[str, Any]:
    ok = bool(read.ok) if read is not None else bool(newest is not None and newest.ok)
    note = (read.note if read is not None and not read.ok else
            newest.note if newest is not None and not newest.ok else None)
    when = newest.value if newest is not None and newest.ok else None
    cadence_s, cadence_note, stale = _cadence((table, kind), when, now, stale_cycles, config)
    return {
        "table": table, "kind": kind, "label": label, "ok": ok, "note": note,
        "newest_row_at": _et(when),
        "age_s": _round(max(0.0, (now - when).total_seconds()), 1) if when else None,
        "rows_read": rows_read if ok else None,
        "cadence_s": cadence_s, "cadence_note": cadence_note, "stale": stale,
    }


def _sources(facts: Facts, prepared: _Prepared, trips: Sequence[Any] | None, now: dt.datetime,
             stale_cycles: int, config: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    def newest(key: tuple[str, str]) -> _Read:
        return facts.newest.get(key, _Read(False, None, "the newest row was not read"))

    out = [
        _source(SHADOW_PREDICTION_TABLE, "shadow", "own picks the risk rules allowed",
                facts.shadow, newest((SHADOW_PREDICTION_TABLE, "shadow")),
                prepared.rows_read.get((SHADOW_PREDICTION_TABLE, "shadow"), 0),
                now, stale_cycles, config),
        _source(SHADOW_PREDICTION_TABLE, "what_if",
                "counterfactuals and picks a risk rule refused",
                facts.shadow, newest((SHADOW_PREDICTION_TABLE, "what_if")),
                prepared.rows_read.get((SHADOW_PREDICTION_TABLE, "what_if"), 0),
                now, stale_cycles, config),
        _source(LONG_TERM_PREDICTION_TABLE, "what_if", "long_term proposals, graded",
                facts.long_term, newest((LONG_TERM_PREDICTION_TABLE, "what_if")),
                prepared.rows_read.get((LONG_TERM_PREDICTION_TABLE, "what_if"), 0),
                now, stale_cycles, config),
        _source("macd_rsi_bar", "blocked", "MACD/RSI bars (blocked signals)",
                facts.bars, newest(("macd_rsi_bar", "blocked")),
                len(facts.bars.value) if facts.bars.ok else None, now, stale_cycles, config),
        _source("signal_desk_decision_features", "desk_readings", "signal desk readings",
                facts.desk, newest(("signal_desk_decision_features", "desk_readings")),
                len(facts.desk.value) if facts.desk.ok else None, now, stale_cycles, config),
        _source("rejection", "refusals", "refusals, market-wide",
                facts.refusals, newest(("rejection", "refusals")),
                sum(n for d in facts.days for n in prepared.refusal_days.get(d, {}).values())
                if facts.refusals.ok else None, now, stale_cycles, config),
    ]
    paper = _Read(trips is not None, None,
                  None if trips is not None else "the trade ledger could not be read")
    last_close = max((t.closed_at for t in trips), default=None) if trips else None
    in_view = set(facts.days)
    paper_rows = (sum(1 for t in trips if t.venue == "webull" and t.closed_on in in_view)
                  if trips is not None else None)
    out.append(_source("fill", "paper", "Webull paper round trips, after fees", paper,
                       _Read(paper.ok, last_close, paper.note), paper_rows, now, stale_cycles,
                       config))
    return out


# --------------------------------------------------------------------------------------- build

def assemble(facts: Facts, trips: Sequence[Any] | None, *, now: dt.datetime,
             stale_cycles: int = 3, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The payload, from facts already read. Pure: ages are computed here, from ``now``."""
    prepared = _prepare(facts)
    today = market_date(now)
    windows = facts.windows.value if facts.windows.ok else []
    lo = _et_midnight(min(facts.days)) if facts.days else None
    hi = _et_midnight(max(facts.days) + dt.timedelta(days=1)) if facts.days else None
    days = [assemble_day(facts, prepared, trips, d, config=config, is_today=(d == today))
            for d in facts.days]
    return {
        "available": True, "as_of": now.astimezone(ET).isoformat(), "today": today.isoformat(),
        "days": days, "floor": FLOOR, "row_cap": ROW_CAP, "kinds": list(KINDS),
        "pnl_basis": dict(PNL_BASIS),
        "summary_method": METHOD_SENTENCE,
        "degraded": {
            "ok": facts.windows.ok, "note": facts.windows.note,
            "excluded_rows": sum(d["excluded_degraded"] for d in days),
            "windows": [{"start": _et(w.start), "end": _et(w.end), "source": w.source,
                         "describe": w.describe()}
                        for w in windows if lo is not None and w.end >= lo and w.start < hi],
        },
        "sources": _sources(facts, prepared, trips, now, stale_cycles, config),
        "lab_note": LAB_NOTE, "shadow_totals_note": SHADOW_TOTALS_NOTE,
        "paper_note": ("Paper rows are closed Webull round trips, after fees, and are never "
                       "excluded as degraded. Open lots are on the Current trades panel."),
    }


def build(ro: sqlite3.Connection | None, trips: Sequence[Any] | None, *, now: dt.datetime,
          days: int = 5, stale_cycles: int = 3, config: Mapping[str, Any] | None = None,
          facts: Facts | None = None) -> dict[str, Any]:
    """The whole payload: the last ``days`` sessions, newest first.

    ``ro`` is a read-only connection (the dashboard's private one). ``trips`` are the ledger's
    round trips, read by the CALLER outside any read-only block (``read_round_trips`` takes
    ``write_lock()``), or ``None`` when the ledger could not be read. ``facts`` lets the route
    pass what it already read and cached for this published view; then ``ro`` is not touched.
    ``stale_cycles`` is the staleness rule the exit-arms panel uses, passed in so this module
    never imports ``tbot.web.api``.
    """
    if facts is None:
        if ro is None:
            raise ValueError("a read-only connection or already-read facts are needed")
        facts = read_facts(ro, session_days(now, days))
    return assemble(facts, trips, now=now, stale_cycles=stale_cycles, config=config)


def build_day(ro: sqlite3.Connection, trips: Sequence[Any] | None, day: dt.date, *,
              now: dt.datetime, stale_cycles: int = 3,
              config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One Eastern day, in the same shape as :func:`build` with one entry in ``days``.

    The end-of-day review (item 18) calls this, so the page and the report cannot disagree: they
    run one function.
    """
    return assemble(read_facts(ro, [day]), trips, now=now, stale_cycles=stale_cycles,
                    config=config)
