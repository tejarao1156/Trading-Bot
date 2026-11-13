"""``signal_desk``'s own per-cycle decision-feature capture (SIGNAL-DESK-MAXIMAL-CAPTURE,
13 Nov 2026, ``docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md`` Tier 1 item 6).

A standalone sibling of :mod:`tbot.storage.shadow`'s ``_write_long_term_decision_features`` --
same contract (never raises, additive, unknown is never invented), but NOT threaded through
``tbot.learning.shadow.record_prediction``'s own arm-slot/resolution machinery, because most
``signal_desk`` readings never reach a contract at all: :func:`tbot.shadow_learning.compute.
signal_desk.propose_signal_desk` collects a row for every directional reading, cleared or not
(the same universe its own ``readings_out`` parameter already collects for ``signal_reading``),
and only a cleared, priced one ever has an ``occ_symbol``. The table this writes to,
``signal_desk_decision_features``, is therefore keyed on ``(cycle_at, signal_name)``, not
``(cycle_at, occ_symbol)`` -- see ``schema.sql``'s own comment on that table for the storage-
architecture reasoning (``docs/LAYER-CLEANUP-PLAN-2026-11-12.md``'s "Agent 3" section).

WRITE-ONLY INFRASTRUCTURE, like its siblings: nothing reads this table into any decision.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
from collections.abc import Mapping, Sequence

from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = ["record_signal_desk_decision_features"]


def _number(raw: object) -> float | None:
    """A finite float, or ``None``. Unknown is not zero, and NaN is not a number."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    return value if value == value and value not in (float("inf"), float("-inf")) else None


def _int(raw: object) -> int | None:
    """A real int (bars/counts), or ``None``. A bool is not a count."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return int(value)


def _text(raw: object) -> str | None:
    """A non-empty string, verbatim, or ``None``. Unknown is not an empty string."""
    return raw if isinstance(raw, str) and raw else None


def _json_list(raw: object) -> str | None:
    """A list of strings, serialised as JSON text -- the same convention
    ``tbot.storage.postmortem``/``tbot.storage.promotion`` already use for a list-of-strings
    column -- or ``None`` when the list is empty or absent, never ``"[]"``."""
    if not raw:
        return None
    try:
        return json.dumps(list(raw))
    except (TypeError, ValueError):
        return None


def record_signal_desk_decision_features(
    conn: sqlite3.Connection, *, cycle_at: dt.datetime, market_date: dt.date,
    rows: Sequence[Mapping[str, object]], now: str | None = None,
) -> int:
    """Write every ``signal_desk`` reading this cycle to its own table. Never raises.

    ``rows`` is the list :func:`tbot.shadow_learning.compute.signal_desk.propose_signal_desk`
    builds via its ``decision_features_out`` parameter -- one dict per directional reading this
    cycle, keyed by the fields named in ``schema.sql``'s own
    ``signal_desk_decision_features`` comment. Idempotent on ``(cycle_at, signal_name)``: a
    retried cycle replaces the row rather than duplicating it, the same convention every other
    table in this package uses.

    A naive ``cycle_at`` is refused, not defaulted to UTC -- the same rule
    ``tbot.storage.signal_reading.record_reading`` already enforces for the identical reason.
    Returns how many rows were written, for a caller that wants to log or count it; never
    raises, so a caller that does not check the count loses nothing but visibility.
    """
    if not rows:
        return 0
    if cycle_at.tzinfo is None:
        log.warning("signal_desk decision features not recorded: naive cycle_at (%s)",
                    cycle_at.isoformat())
        return 0
    cycle_utc = cycle_at.astimezone(dt.UTC)
    recorded_at = now or dt.datetime.now(dt.UTC).isoformat(timespec="microseconds")
    market_date_text = market_date.isoformat()
    written = 0
    with write_lock():
        for row in rows:
            signal_name = row.get("signal_name")
            if not isinstance(signal_name, str) or not signal_name:
                # An ungradeable row (no tag) is indistinguishable later from one that was
                # written and found to carry no signal -- refused rather than stored.
                continue
            try:
                conn.execute(
                    """INSERT INTO signal_desk_decision_features
                         (cycle_at, market_date, signal_name, direction, confidence, why,
                          reasons, blockers, carried_by, chart_rsi, chart_macd_line,
                          chart_macd_signal, chart_macd_histogram, chart_momentum,
                          chart_extension, chart_just_crossed, chart_bars_used,
                          gamma_regime, gamma_flip, net_gex, quote_age_s, underlying_age_s,
                          recorded_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(cycle_at, signal_name) DO UPDATE SET
                         market_date=excluded.market_date,
                         direction=excluded.direction,
                         confidence=excluded.confidence,
                         why=excluded.why,
                         reasons=excluded.reasons,
                         blockers=excluded.blockers,
                         carried_by=excluded.carried_by,
                         chart_rsi=excluded.chart_rsi,
                         chart_macd_line=excluded.chart_macd_line,
                         chart_macd_signal=excluded.chart_macd_signal,
                         chart_macd_histogram=excluded.chart_macd_histogram,
                         chart_momentum=excluded.chart_momentum,
                         chart_extension=excluded.chart_extension,
                         chart_just_crossed=excluded.chart_just_crossed,
                         chart_bars_used=excluded.chart_bars_used,
                         gamma_regime=excluded.gamma_regime,
                         gamma_flip=excluded.gamma_flip,
                         net_gex=excluded.net_gex,
                         quote_age_s=excluded.quote_age_s,
                         underlying_age_s=excluded.underlying_age_s""",
                    (cycle_utc.isoformat(), market_date_text, signal_name,
                     _text(row.get("direction")), _number(row.get("confidence")),
                     _text(row.get("why")), _json_list(row.get("reasons")),
                     _json_list(row.get("blockers")), _text(row.get("carried_by")),
                     _number(row.get("chart_rsi")), _number(row.get("chart_macd_line")),
                     _number(row.get("chart_macd_signal")),
                     _number(row.get("chart_macd_histogram")),
                     _text(row.get("chart_momentum")), _text(row.get("chart_extension")),
                     _text(row.get("chart_just_crossed")), _int(row.get("chart_bars_used")),
                     _text(row.get("gamma_regime")), _number(row.get("gamma_flip")),
                     _number(row.get("net_gex")), _number(row.get("quote_age_s")),
                     _number(row.get("underlying_age_s")), recorded_at),
                )
                written += 1
            except sqlite3.Error as exc:
                log.warning("signal_desk decision features for %r not recorded: %s",
                            signal_name, exc)
    return written
