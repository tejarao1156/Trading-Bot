"""What the daily review may read from the trading side, and how.

An exact mirror of :mod:`tbot.llm.jev_inputs` and :mod:`tbot.llm.param_council_inputs`'s
own pattern, for the same reasons: read-only by construction (``mode=ro``,
``PRAGMA query_only=1``, no other pragma), one short deferred-read transaction per poll,
never waits (a short connect timeout; a busy or unreadable file is :class:`Unreadable`
for this poll, never a retry and never an exception into the caller), and the columns
read with ``PRAGMA table_info`` rather than trusted.

It imports nothing from ``tbot.storage`` or ``tbot.compute`` (the
model-layer import boundary, ``tests/test_model_layer_import_boundary.py``): every table
and JSON-log shape this module reads is duplicated here as local constants and a small,
read-only parser, the same choice ``jev_inputs.py`` and ``param_council_inputs.py``
already made for the ledger's own tables. Three strategies, three fire logs, read by their
OWN plain-JSON shape rather than by importing the class that writes them
(:class:`tbot.shadow_learning.storage.macd_rsi_log.MacdRsiLog`, :class:`tbot.paper_trading.storage.long_term_log.
LongTermLog`) -- :mod:`tbot.llm.
jev_inputs`'s own :func:`~tbot.llm.jev_inputs.read_drive_log` already covers the third
(opening_drive) and is reused directly, since it already lives inside this package.

**Counts only, never a dollar figure.** :class:`ChainHealthNote` and :class:`FunnelNote`
carry small bounded counts and WORD buckets derived from the day's own spot and gamma
exposure -- never the raw spot price, strike, premium or account figure a prompt built
from them could repeat (CLAUDE.md section 3). The bucketing arithmetic is plain floats,
computed here and never sent anywhere itself; only the word it produces travels into a
prompt.

WRITER / CYCLE: the live bot's own cycle writes ``chain_summary``, ``gex_levels`` and
``shadow_prediction`` (not this process's cycle); each strategy's own proposer writes its
fire log on its own fill.
READER / VISIBLE: :mod:`tbot.llm.shadow`'s ``_ask_daily_review`` step, once a trading day,
after the session's close.
RESTART: stateless; nothing is cached across polls.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from tbot.compute.timeto import market_date
from tbot.llm.jev_inputs import Unreadable
from tbot.market_calendar import session_for

__all__ = [
    "CHAIN_REQUIRED_COLUMNS",
    "CONFIDENCE_REFUSAL_SIGNAL_TAGS",
    "CONNECT_TIMEOUT_S",
    "FUNNEL_SIGNAL_TABLE",
    "FUNNEL_SIGNAL_TABLES",
    "FUNNEL_SIGNAL_TAGS",
    "GEX_REQUIRED_COLUMNS",
    "MARKET_DETAIL_TOP_N",
    "POSTMORTEM_REQUIRED_COLUMNS",
    "SHADOW_FIRE_REQUIRED_COLUMNS",
    "SIGNAL_DESK_FUNNEL_TAGS",
    "SNAPSHOT_BUDGET_S",
    "UNREADABLE_FIRES",
    "ChainHealthNote",
    "ClosedTradeNote",
    "FunnelNote",
    "GexSeriesNote",
    "MarketDetailSummary",
    "ReviewInputsDoor",
    "ShadowFireNote",
    "Unreadable",
    "gex_regime_of",
    "last_completed_session_day",
    "market_detail_summary",
    "move_bucket_of",
    "opening_drive_fires_on",
    "signal_desk_fires_on",
    "trades_today_for",
]

CONNECT_TIMEOUT_S = 0.2
SNAPSHOT_BUDGET_S = 1.0

CHAIN_SUMMARY_TABLE = "chain_summary"
GEX_LEVELS_TABLE = "gex_levels"
SHADOW_PREDICTION_TABLE = "shadow_prediction"

# Mirrored from tbot.storage.schema.sql -- see the module docstring for why this is a
# mirror and not an import. A parity test holds these equal to the real schema and fails
# the build on drift.
CHAIN_REQUIRED_COLUMNS = frozenset({
    "snapshot_ts", "source", "spot", "contracts_seen", "contracts_usable", "data_age_s"})
GEX_REQUIRED_COLUMNS = frozenset({"snapshot_ts", "total_gex", "zero_gamma_level"})
FUNNEL_REQUIRED_COLUMNS = frozenset(
    {"cycle_at", "market_date", "signal", "risk_allowed", "refusing_rule"})
FUNNEL_SIGNAL_TABLE = SHADOW_PREDICTION_TABLE

# CONSOLE-RELIABILITY (13 Nov 2026): signal_desk's own 10 tags (5 live signals, plain
# and inverted -- e.g. "momentum"/"momentum_inverted"), DELIBERATELY duplicated here
# rather than imported from `tbot.shadow_learning.compute.signal_desk.LIVE_SIGNALS` or
# `tbot.learning.promotion.DESK_TAGS`: confirmed by reading
# `tests/test_model_layer_import_boundary.py::test_the_model_layer_imports_only_what_it_may`
# directly, nothing under `src/tbot/llm/` may import either module. A parity test
# (`tests/test_signal_desk_funnel_covers_all_ten_tags.py`) holds this equal to the real
# `DESK_TAGS` and fails the build on drift, the same pattern `FUNNEL_SIGNAL_TAGS` below
# already uses for its own 3-strategy mirror of `tier_promotion.STRATEGY_TAGS`.
SIGNAL_DESK_FUNNEL_TAGS: tuple[str, ...] = (
    "conviction", "conviction_inverted",
    "momentum", "momentum_inverted",
    "mean_reversion", "mean_reversion_inverted",
    "macd_cross", "macd_cross_inverted",
    "negative_gamma", "negative_gamma_inverted",
)

# The literal `shadow_prediction.signal` value each of these proposers stamps, mirroring
# tbot.learning.tier_promotion.STRATEGY_TAGS's own mapping for opening_drive/macd_rsi/
# long_term (confirmed 2026-11-09; a parity test holds this equal to that mapping and
# fails the build on drift). strategy_space is deliberately absent: its shadow mode never
# writes shadow_prediction at all (tier_promotion's own module docstring states this
# plainly) -- its funnel is read from its own shadow book instead, by a caller of this
# module, not from this table. signal_desk's value is a TUPLE of all 10 of its own tags,
# not a single string like the other three -- :meth:`ReviewInputsDoor.funnel` and
# :meth:`.shadow_fires` both branch on this (`isinstance(signal, tuple)`) to build an
# `IN (...)` query instead of a single `= ?`.
FUNNEL_SIGNAL_TAGS: dict[str, str | tuple[str, ...]] = {
    "opening_drive": "opening_drive",
    "macd_rsi": "macd_rsi",
    "long_term": "long_term",
    "signal_desk": SIGNAL_DESK_FUNNEL_TAGS,
}

LONG_TERM_PREDICTION_TABLE = "long_term_prediction"
FUNNEL_SIGNAL_TABLES: dict[str, str] = {
    "opening_drive": SHADOW_PREDICTION_TABLE,
    "macd_rsi": SHADOW_PREDICTION_TABLE,
    "long_term": LONG_TERM_PREDICTION_TABLE,
    "signal_desk": SHADOW_PREDICTION_TABLE,
}
"""Which table each :data:`FUNNEL_SIGNAL_TAGS` strategy's rows live in. ``long_term``'s left
``shadow_prediction`` for its own identically-shaped table in SEGREGATION Group E (11 Nov 2026);
reading only the shared table would tell the panel ``long_term`` evaluated nothing. Mirrors
``tbot.storage.shadow.prediction_table_for`` (this module may not import ``tbot.storage``);
``tests/test_long_term_prediction_readers.py`` holds the two equal."""

CONFIDENCE_REFUSAL_SIGNAL_TAGS: dict[str, str] = {
    "opening_drive": "opening_drive_confidence_refused",
}
"""The ``shadow_prediction.signal`` value of each strategy's own confidence-refusal
counterfactual (OPENING-DRIVE-SHADOW-GAP, 9 Nov 2026): mirrors
``tbot.storage.shadow.CONFIDENCE_REFUSAL_SIGNAL`` (a parity test holds them equal). Only the
opening drive records one; a strategy absent here has no such count, which is not zero.

**Context, never a grading signal** (DAILY-REVIEW-CONFIDENCE-COUNT, 10 Nov 2026). These rows
have ``risk_allowed`` false and are correctly kept out of :data:`FUNNEL_SIGNAL_TAGS`,
``tier_promotion`` and the parameter tuner. But on a day the confidence gate refused ~100
checks, the review then told the panel "opening_drive evaluated no candidates at all today".
:meth:`ReviewInputsDoor.confidence_refusals` reads this count SEPARATELY, so a prompt can say
it under its own label; :data:`FUNNEL_SIGNAL_TAGS` and :meth:`ReviewInputsDoor.funnel` are
unchanged."""

POSTMORTEM_TABLE = "trade_postmortem"
POSTMORTEM_REQUIRED_COLUMNS = frozenset({
    "market_date", "strategy", "occ_symbol", "opened_at", "net", "move_usd",
    "volatility_usd", "decay_usd", "spread_usd", "venue_fill_usd", "unexplained_usd",
    "status", "delta_in", "gamma_in", "theta_in", "vega_in", "iv_in"})
"""``delta_in``/``gamma_in``/``theta_in``/``vega_in``/``iv_in`` (RAW-GREEKS-DAILY-
REVIEW, 9 Nov 2026): the entry-time raw Greek reading `tbot.storage.db`'s own
``_migrate_v12`` added (four of the five) and `iv_in` already had -- read here for
the first time so :class:`ClosedTradeNote` can carry it. Required, not optional:
once this ships, a store that has not migrated yet is honestly ``Unreadable``
rather than silently always reading these five as ``None``."""

SHADOW_FEATURES_TABLE = "shadow_decision_features"
SHADOW_FEATURES_REQUIRED_COLUMNS = frozenset({"cycle_at", "occ_symbol", "signal"})
# Which of that table's own columns are this strategy's raw reading -- never all of
# them for every strategy: an opening_drive row's own mr_*/ss_* columns are NULL by
# that table's own design (one proposer's reading per row), so asking for them here
# would just be asking for a column of nulls. Picked to match what `parameter_tuner`'s
# own `register_measured_target` functions already tune for each strategy (od_move,
# mr_rsi/mr_adx, ss_bound/ss_score), not an arbitrary subset.
ENTRY_FEATURE_COLUMNS: dict[str, tuple[str, ...]] = {
    "opening_drive": ("od_move", "od_rsi", "od_adx", "od_macd_hist"),
    "macd_rsi": ("mr_rsi", "mr_rsi_prev", "mr_macd", "mr_hist", "mr_adx", "mr_move_pct"),
}

SHADOW_FIRE_REQUIRED_COLUMNS = frozenset({
    "cycle_at", "market_date", "signal", "occ_symbol", "right", "strike", "dte",
    "risk_allowed", "refusing_rule", "resolved", "resolution"})

MARKET_DETAIL_TOP_N = 3
"""How many strikes/contracts :func:`market_detail_summary` keeps from the day's own
LAST recorded cycle for its "where things stand now" lists -- bounded on purpose. The
JSONL file this reads can hold hundreds of cycles a day, each with dozens of strikes;
sending all of it would be the raw-dump CLAUDE.md section 3's "every prompt is public"
rule is a reason to keep small, not a reason this module has to pay for in cost or in
context the panel cannot usefully read anyway. Three is enough to show magnitude and
direction without being a data export."""

UNREADABLE_FIRES = 1 << 30
"""Mirrors `tbot.shadow_learning.storage.macd_rsi_log._UNCOUNTABLE` / `tbot.paper_trading.storage.long_term_log.
_UNCOUNTABLE`'s own value: an unreadable
fire log counts as "do not guess zero", never as zero trades."""


def _aware(text: object) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _aware_instant(text: object) -> dt.datetime | None:
    """An aware datetime from ISO text, or ``None``. A naive stamp is not a time (CLAUDE.md
    section 1: it is an error, never a default-to-UTC), so a row carrying one is skipped."""
    if not isinstance(text, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def last_completed_session_day(now: dt.datetime) -> dt.date | None:
    """The date of the last regular session that is COMPLETE at ``now``, from the exchange
    calendar, or ``None`` when none is found within two weeks (L1 of the G4 review, 20 Nov 2026).

    ``now`` is today's session once ``now`` is at or after its close; before the open and during
    the session it is the session before (a Monday gives the Friday, the day after a holiday gives
    the session before it, a half day closes at 13:00). The council runs once a trading day on the
    first pass after midnight Eastern, and ``price_action(today)`` read a day that had not
    happened: no row, no market line. A caller that runs outside the session asks this for the day
    to summarise and names that day in what it says. A naive ``now`` is an error, never UTC
    (CLAUDE.md section 1)."""
    if now.tzinfo is None:
        raise ValueError("last_completed_session_day: now must be tz-aware")
    today = market_date(now)
    session = session_for(today)
    if session is not None and now >= session.close:
        return today
    cursor = today - dt.timedelta(days=1)
    for _ in range(14):
        if session_for(cursor) is not None:
            return cursor
        cursor -= dt.timedelta(days=1)
    return None


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number == number and abs(number) != float("inf") else None


@dataclass(frozen=True, slots=True)
class ChainHealthNote:
    """Today's chain health, as word buckets only -- never a dollar figure.

    ``spot_open``/``spot_last`` are read to COMPUTE :attr:`move_bucket` and are not part
    of this dataclass's own public shape beyond that computation: nothing downstream
    reads a float off this type.
    """

    move_bucket: str
    gex_regime: str
    contracts_seen: int
    contracts_usable: int
    data_age_s: int


@dataclass(frozen=True, slots=True)
class FunnelNote:
    """One strategy's entry funnel for one day: counts only."""

    candidates_seen: int
    risk_passed: int
    top_refusing_rule: str | None


@dataclass(frozen=True, slots=True)
class GexSeriesNote:
    """Today's own ``total_gex`` as a real series, not a sign-only bucket.

    The operator's own words, this session: "all the GEX values... how it is going
    up and down." :class:`ChainHealthNote` already answers a DIFFERENT, narrower
    question (today's net sign, for the closed trades-reasonable question); this is
    the real numbers for the open discussion, read from the same ``gex_levels`` rows.
    """

    open_total_gex: float | None
    close_total_gex: float | None
    high_total_gex: float | None
    low_total_gex: float | None
    close_zero_gamma_level: float | None
    rows_today: int


@dataclass(frozen=True, slots=True)
class PriceActionNote:
    """TSLA's own real price action for the day -- open/high/low/close of
    ``chain_summary.spot``, and the % move from the day's first reading to its last
    (RUN-COUNCIL-NOW, Part C, 15 Nov 2026).

    New: no function anywhere in this codebase produced this before. ``gex_greeks_summary.py``
    describes options/GEX metrics only (net GEX, flip side, call/put walls) and has zero
    callers today; ``move_bucket_of`` buckets spot into "flat"/"small"/"moderate"/"large" for
    the funnel prompt, never the real number. Mirrors :class:`GexSeriesNote`'s own
    min/max-over-the-day algorithm exactly, applied to ``chain_summary.spot`` (a different
    table) instead of ``gex_levels.total_gex``. ``pct_move`` is the WITHIN-SESSION move
    (first reading to last), never a comparison to the prior day's close -- that is a
    separate, more complex computation this does not attempt.
    """

    open_spot: float | None
    close_spot: float | None
    high_spot: float | None
    low_spot: float | None
    pct_move: float | None
    rows_today: int


@dataclass(frozen=True, slots=True)
class ClosedTradeNote:
    """One trade this strategy closed today, with its postmortem's own dollar legs.

    ``occ_symbol`` is carried here in full so a downstream caller has the real
    contract to work with -- it is this dataclass's consumer
    (:mod:`tbot.llm.daily_review_discussion`), not :func:`tbot.llm.client.redact`,
    that keeps it out of a prompt: that module decomposes it into expiry/right/
    strike before any prompt text is built. ``redact`` does NOT catch an OCC
    symbol's shape at all (confirmed by
    ``tests.test_daily_review_discussion_redaction.
    test_redact_itself_does_not_catch_an_occ_symbol_this_is_why_decomposition_matters``);
    the live backstop if decomposition were ever skipped is
    :func:`tbot.llm.client.leaks_account_state`, checked right before send in
    :meth:`tbot.llm.shadow.Shadow._run_daily_review` (refuse, never scrub).
    """

    occ_symbol: str
    net: float | None
    move_usd: float | None
    volatility_usd: float | None
    decay_usd: float | None
    spread_usd: float | None
    venue_fill_usd: float | None
    unexplained_usd: float | None
    status: str
    entry_features: tuple[tuple[str, float], ...]
    """The strategy's own raw decision-time reading at entry (RSI/MACD/ADX/move for
    opening_drive and macd_rsi) -- added so
    the discussion prompt can ask a causal question per trade ("what made this fire,
    and does that look right"), not just report a dollar outcome with no reading
    behind it. Empty when no matching :data:`SHADOW_FEATURES_TABLE` row exists (a
    trade placed before RAW-FEATURE-CAPTURE shipped, or a strategy this module has no
    column mapping for) -- never a fabricated reading."""
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    iv: float | None = None
    """The RAW option-Greek reading at entry (RAW-GREEKS-DAILY-REVIEW, 9 Nov 2026),
    read straight off ``trade_postmortem``'s own ``delta_in``/``gamma_in``/
    ``theta_in``/``vega_in``/``iv_in`` -- the same five numbers
    ``tbot.learning.postmortem.explain`` already computed from the recorded option
    book and the ledger previously discarded for four of the five. Distinct from
    :attr:`move_usd`/:attr:`volatility_usd`/:attr:`decay_usd` above, which are
    DOLLAR legs attributed to a Greek's own change over the whole hold; these are
    the plain Greek VALUE at the moment of entry, so the discussion prompt can ask
    "does this reading itself look right", not just "did the move it caused pay
    off". ``None`` exactly when the stored row has no reading for it (unknown is
    not zero) -- never a fabricated 0.0."""


@dataclass(frozen=True, slots=True)
class ShadowFireNote:
    """One candidate this strategy's own proposer evaluated today, traded or not --
    the funnel's own detail rows, not just :class:`FunnelNote`'s counts. ``occ_symbol``
    is redacted the same way as :class:`ClosedTradeNote`'s own."""

    occ_symbol: str
    right: str
    strike: float | None
    dte: int | None
    risk_allowed: bool
    refusing_rule: str | None
    resolved: bool
    resolution: str | None


@dataclass(frozen=True, slots=True)
class MarketDetailSummary:
    """A bounded same-day summary of :mod:`tbot.storage.market_detail_log`'s own
    JSONL file -- its first reader (the module's own docstring states this plainly:
    "Reader / visible. Nothing reads this file today"). Built from the day's LAST
    recorded cycle only, never every row: see :data:`MARKET_DETAIL_TOP_N`.

    ``top_gex_strikes`` is ``(strike, net_gex)`` pairs ranked by ``|net_gex|``.
    ``top_flow_contracts`` is ``(strike, right, volume)`` triples ranked by volume --
    neither carries an OCC symbol (``market_detail_log``'s own ``gex_by_strike``/
    ``flow_top`` rows never did; they are already strike+right, not a contract
    string), so nothing here needs :func:`tbot.llm.client.redact`'s OCC pattern to
    stay safe.
    """

    rows_today: int
    last_spot: float | None
    last_chain_dte: int | None
    top_gex_strikes: tuple[tuple[float, float], ...]
    top_flow_contracts: tuple[tuple[float, str, float], ...]


def move_bucket_of(spot_open: float | None, spot_last: float | None) -> str:
    """``"flat"``, ``"small"``, ``"moderate"`` or ``"large"``, from the day's own percent
    move -- never the spot prices themselves, which are not part of this function's
    return value. ``"unknown"`` when either price is missing (unknown is not zero)."""
    if spot_open is None or spot_last is None or spot_open == 0:
        return "unknown"
    pct = abs(spot_last - spot_open) / abs(spot_open)
    if pct < 0.002:
        return "flat"
    if pct < 0.01:
        return "small"
    if pct < 0.025:
        return "moderate"
    return "large"


def gex_regime_of(total_gex: float | None) -> str:
    """``"net_positive"``, ``"net_negative"`` or ``"unknown"`` -- never the raw number."""
    if total_gex is None:
        return "unknown"
    if total_gex > 0:
        return "net_positive"
    if total_gex < 0:
        return "net_negative"
    return "flat"


def _market_detail_rows(path: Path) -> list[dict] | None:
    """Every parseable line of one day's ``market_detail`` JSONL file, oldest first,
    or ``None`` for a missing file (never a crash, never a guessed empty day --
    the caller tells those two apart itself). A torn or malformed line is skipped,
    mirroring :class:`tbot.storage.market_detail_log.MarketDetailLog`'s own
    tolerance for a half-written last line, read here by hand rather than by
    importing that class (the model-layer import boundary)."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return None
    rows: list[dict] = []
    for line in raw.decode("utf-8", errors="replace").split("\n"):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            rows.append(rec)
    return rows


def market_detail_summary(data_dir: str | Path, day: dt.date,
                          *, top_n: int = MARKET_DETAIL_TOP_N
                          ) -> MarketDetailSummary | Unreadable:
    """A bounded summary of ``market_detail/<day>.jsonl`` -- the GEX-by-strike,
    flow-top and near-the-money-chain detail the live cycle already writes once a
    cycle (:mod:`tbot.storage.market_detail_log`) and that nothing has read until
    this function. :class:`Unreadable` when the file does not exist yet (that
    recorder's own ``record()`` declines to write with no chain snapshot, e.g.
    before the open) or holds no parseable rows -- never a fabricated empty summary
    presented as a real reading of a day that had data.
    """
    path = Path(data_dir) / "market_detail" / f"{day.isoformat()}.jsonl"
    rows = _market_detail_rows(path)
    if rows is None:
        return Unreadable("NO_MARKET_DETAIL_FILE")
    if not rows:
        return Unreadable("MARKET_DETAIL_FILE_EMPTY")
    last = rows[-1]
    spot = _finite(last.get("spot"))
    chain_dte = last.get("chain_dte")
    chain_dte = chain_dte if isinstance(chain_dte, int) and not isinstance(chain_dte, bool) else None

    gex_rows = last.get("gex_by_strike")
    strikes: list[tuple[float, float]] = []
    if isinstance(gex_rows, list):
        for row in gex_rows:
            if not isinstance(row, dict):
                continue
            strike = _finite(row.get("strike"))
            net = _finite(row.get("net"))
            if strike is not None and net is not None:
                strikes.append((strike, net))
    strikes.sort(key=lambda pair: abs(pair[1]), reverse=True)

    flow_rows = last.get("flow_top")
    contracts: list[tuple[float, str, float]] = []
    if isinstance(flow_rows, list):
        for row in flow_rows:
            if not isinstance(row, dict):
                continue
            strike = _finite(row.get("strike"))
            right = row.get("right")
            volume = _finite(row.get("volume"))
            if (strike is not None and isinstance(right, str) and right
                    and volume is not None):
                contracts.append((strike, right, volume))
    contracts.sort(key=lambda triple: triple[2], reverse=True)

    return MarketDetailSummary(
        rows_today=len(rows), last_spot=spot, last_chain_dte=chain_dte,
        top_gex_strikes=tuple(strikes[:top_n]), top_flow_contracts=tuple(contracts[:top_n]))


def opening_drive_fires_on(data_dir: str | Path, day: dt.date, *,
                          ledger_path: str | Path | None = None) -> int:
    """Real fills today for the opening drive. Reuses
    :func:`tbot.llm.jev_inputs.read_drive_log` directly (already inside this package, so
    importing it does not cross the model-layer boundary).

    ``ledger_path`` is accepted and ignored -- this reader's own fire log is a plain
    JSON file under ``data_dir``, never the sqlite ledger. Accepted only so
    :func:`trades_today_for` can call every reader through the same uniform signature
    (see :func:`signal_desk_fires_on`, the one reader that actually needs it)."""
    from tbot.llm.jev_inputs import DRIVE_LOG_FILENAME, read_drive_log

    state = read_drive_log(Path(data_dir) / DRIVE_LOG_FILENAME, day)
    return state.fires if state.readable else UNREADABLE_FIRES


def _taken_style_fires_on(path: Path, day: dt.date, *, taken_key: str) -> int:
    """Real fills today for a `{"days": {iso: {"taken": <map or list>}}}`-shaped fire
    log -- the exact on-disk shape `tbot.shadow_learning.storage.macd_rsi_log.MacdRsiLog` and
    `tbot.paper_trading.storage.long_term_log.LongTermLog` already use, read here by its own JSON
    shape rather than by importing either class (the model-layer import boundary)."""
    if not path.exists():
        return 0
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return UNREADABLE_FIRES
    if not isinstance(doc, dict) or not isinstance(doc.get("days"), dict):
        return UNREADABLE_FIRES
    row = doc["days"].get(day.isoformat())
    if row is None:
        return 0
    if not isinstance(row, dict):
        return UNREADABLE_FIRES
    taken = row.get(taken_key)
    if not isinstance(taken, (dict, list)):
        return UNREADABLE_FIRES
    return len(taken)


def macd_rsi_fires_on(data_dir: str | Path, day: dt.date, *,
                      ledger_path: str | Path | None = None) -> int:
    """``ledger_path`` is accepted and ignored -- see :func:`opening_drive_fires_on`'s
    own docstring for why."""
    return _taken_style_fires_on(Path(data_dir) / "macd_rsi.json", day, taken_key="taken")


def long_term_fires_on(data_dir: str | Path, day: dt.date, *,
                       ledger_path: str | Path | None = None) -> int:
    """``ledger_path`` is accepted and ignored -- see :func:`opening_drive_fires_on`'s
    own docstring for why."""
    return _taken_style_fires_on(Path(data_dir) / "long_term.json", day, taken_key="taken")


def signal_desk_fires_on(data_dir: str | Path, day: dt.date, *,
                        ledger_path: str | Path | None = None) -> int:
    """Real fires today for signal_desk: `shadow_prediction` rows for any of its 10
    own tags (:data:`SIGNAL_DESK_FUNNEL_TAGS`) with `risk_allowed=1` and `market_date`
    matching `day` -- NEVER a UTC-parsed `cycle_at` (CLAUDE.md's own rule: the market's
    date is Eastern, never UTC), the same reason :meth:`ReviewInputsDoor.funnel` already
    filters by `market_date`, not by parsing a timestamp. `risk_allowed=1` matches the
    other 3 strategies' own ENTRIES-TAKEN convention: a candidate the cost gate refused
    was never a real trade, only an evaluated one.

    **Found live, not assumed**: unlike the other 3 readers (each a plain JSON file
    under `data_dir`, no database involved), this one needs the SQLITE LEDGER --
    `data_dir` and the ledger's own path are NOT reliably the same directory. Confirmed
    by this repo's own test rig (`tests/_jev_support.build_rig`): `data_dir` is
    `tmp_path/"data"` while the ledger is `tmp_path/"tbot.sqlite3"` -- a sibling, not a
    child. `ledger_path`, when given, is used directly; the `data_dir/tbot.sqlite3`
    guess is only a fallback for a caller that genuinely has no better path (none do,
    once `tbot.llm.shadow._run_daily_review`'s own call site passes `self.ledger.path`).

    Returns :data:`UNREADABLE_FIRES`, never a guessed zero, when the ledger cannot be
    opened or read (CLAUDE.md section 2).
    """
    path = Path(ledger_path) if ledger_path is not None else Path(data_dir) / "tbot.sqlite3"
    if not path.exists():
        return UNREADABLE_FIRES
    placeholders = ",".join("?" * len(SIGNAL_DESK_FUNNEL_TAGS))
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=CONNECT_TIMEOUT_S)
        try:
            row = conn.execute(
                f"SELECT COUNT(*) FROM {SHADOW_PREDICTION_TABLE} "
                f"WHERE market_date = ? AND risk_allowed = 1 AND signal IN ({placeholders})",
                (day.isoformat(), *SIGNAL_DESK_FUNNEL_TAGS)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return UNREADABLE_FIRES
    return row[0] if row is not None else UNREADABLE_FIRES


_FIRES_READERS = {
    "opening_drive": opening_drive_fires_on,
    "macd_rsi": macd_rsi_fires_on,
    "long_term": long_term_fires_on,
    "signal_desk": signal_desk_fires_on,
}


def trades_today_for(strategy: str, data_dir: str | Path, day: dt.date, *,
                     ledger_path: str | Path | None = None) -> int:
    """Real fills today for ``strategy``, or :data:`UNREADABLE_FIRES` when its own log
    cannot be read -- never a guessed zero (CLAUDE.md section 2).

    ``ledger_path``, when given, is passed through to whichever reader actually needs
    it (today, only :func:`signal_desk_fires_on` -- see its own docstring for why
    ``data_dir`` alone is not reliably where its ledger lives). The other 3 readers
    accept and ignore it.

    Raises :class:`KeyError` for a strategy this module does not know; a caller must
    name one of :data:`tbot.llm.daily_review.ReviewQuestion`'s own four.
    """
    return _FIRES_READERS[strategy](data_dir, day, ledger_path=ledger_path)


class ReviewInputsDoor:
    """A read-only door to the trading ledger, for the daily review alone.

    Holds no connection between calls, exactly like
    :class:`tbot.llm.jev_inputs.Ledger` and :class:`tbot.llm.param_council_inputs.
    ProposalDoor`.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.long_reads = 0
        self.last_read_s = 0.0

    @contextlib.contextmanager
    def _snapshot(self) -> Iterator[sqlite3.Connection]:
        started = time.monotonic()
        uri = self.path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT_S, isolation_level=None)
        try:
            conn.execute("PRAGMA query_only=1")
            conn.execute("BEGIN")
            try:
                yield conn
            finally:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("COMMIT")
        finally:
            conn.close()
            self.last_read_s = time.monotonic() - started
            if self.last_read_s > SNAPSHOT_BUDGET_S:
                self.long_reads += 1

    @staticmethod
    def _missing(conn: sqlite3.Connection, table: str, required: frozenset[str]) -> str | None:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        missing = sorted(required - have)
        return f"COLUMN_MISSING {table}.{missing[0]}" if missing else None

    @staticmethod
    def _session_rows(conn: sqlite3.Connection, table: str, columns: str,
                      day: dt.date) -> list[tuple]:
        """Rows ``(snapshot_ts, *columns)`` of ``table`` recorded DURING ``day``'s regular session
        (open to close, both inclusive), oldest first. ``[]`` for a day with no session.

        DATA-1 (gap hunt, 20 Nov 2026): these readers filtered ``snapshot_ts`` on the UTC DATE of
        ``day``, which from 19:00 EST (20:00 EDT) is already tomorrow and starts at 19:00 EST
        (20:00 EDT) the day before, so a day's open, high, low and close came from the 07:30 pre-open book and from
        the after-close and evening partial books (the hot band plus 120 warm contracts). The
        window is the Eastern session, never a UTC date, read as ``gex_greeks_summary`` reads it:
        rows are fetched on a padded date range and kept by their PARSED instant, so the offset a
        row was written with cannot move it. A row whose stamp is not an aware time is skipped.
        """
        session = session_for(day)
        if session is None:
            return []
        floor = (session.open.astimezone(dt.UTC) - dt.timedelta(days=1)).date().isoformat()
        ceiling = (session.close.astimezone(dt.UTC) + dt.timedelta(days=2)).date().isoformat()
        rows = conn.execute(
            f"SELECT snapshot_ts, {columns} FROM {table} "
            f"WHERE snapshot_ts >= ? AND snapshot_ts < ? ORDER BY snapshot_ts ASC",
            (floor, ceiling)).fetchall()
        placed: list[tuple[dt.datetime, tuple]] = []
        for row in rows:
            at = _aware_instant(row[0])
            if at is not None and session.open <= at <= session.close:
                placed.append((at, tuple(row)))
        placed.sort(key=lambda pair: pair[0])
        return [row for _, row in placed]

    def chain_health(self, day: dt.date) -> ChainHealthNote | Unreadable:
        """Today's chain/GEX health, bucketed into words only.

        The earliest and latest ``chain_summary`` rows recorded DURING ``day``'s regular session
        give the move bucket; the latest ``gex_levels`` row of the session gives the gamma
        regime (DATA-1: never the pre-open or after-close partial books). A day with no
        session rows at all is :class:`Unreadable`, never a fabricated "flat"/"unknown" pair
        presented as a real reading.
        """
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, CHAIN_SUMMARY_TABLE, CHAIN_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                chain_rows = self._session_rows(
                    conn, CHAIN_SUMMARY_TABLE,
                    "spot, contracts_seen, contracts_usable, data_age_s", day)
                gex_problem = self._missing(conn, GEX_LEVELS_TABLE, GEX_REQUIRED_COLUMNS)
                gex_rows = () if gex_problem else self._session_rows(
                    conn, GEX_LEVELS_TABLE, "total_gex", day)
        except sqlite3.Error as exc:
            return Unreadable(f"CHAIN_UNREADABLE {type(exc).__name__}")
        if not chain_rows:
            return Unreadable("NO_CHAIN_ROWS_TODAY")
        spots = [_finite(r[1]) for r in chain_rows]
        spot_open = next((s for s in spots if s is not None), None)
        spot_last = next((s for s in reversed(spots) if s is not None), None)
        last = chain_rows[-1]
        seen = last[2] if isinstance(last[2], int) else 0
        usable = last[3] if isinstance(last[3], int) else 0
        age = last[4] if isinstance(last[4], int) else 0
        total_gex = _finite(gex_rows[-1][1]) if gex_rows else None
        return ChainHealthNote(
            move_bucket=move_bucket_of(spot_open, spot_last),
            gex_regime=gex_regime_of(total_gex),
            contracts_seen=max(0, int(seen)), contracts_usable=max(0, int(usable)),
            data_age_s=max(0, int(age)))

    def funnel(self, day: dt.date, strategy: str) -> FunnelNote | Unreadable:
        """``strategy``'s entry funnel for ``day``, read from ``shadow_prediction``'s
        own ``signal`` tag. Every fire this strategy's own proposer made today lands
        there, traded or not (`tbot.learning.tier_promotion`'s own module docstring,
        confirmed by reading `engine.py`'s candidate loop, not assumed).

        Raises :class:`KeyError` for ``strategy_space``, whose shadow mode never writes
        this table -- a caller must read its funnel from its own shadow book instead.
        ``long_term``'s rows are read from its own ``long_term_prediction``
        (:data:`FUNNEL_SIGNAL_TABLES`). ``signal_desk``'s own tag is a TUPLE of all 10
        of its live signals (plain and inverted) -- every one of them counts, not just
        the first.
        """
        signal = FUNNEL_SIGNAL_TAGS[strategy]
        table = FUNNEL_SIGNAL_TABLES[strategy]
        market_date = day.isoformat()
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, table, FUNNEL_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                if isinstance(signal, tuple):
                    placeholders = ",".join("?" * len(signal))
                    rows = conn.execute(
                        f"SELECT risk_allowed, refusing_rule FROM {table} "
                        f"WHERE market_date = ? AND signal IN ({placeholders})",
                        (market_date, *signal)).fetchall()
                else:
                    rows = conn.execute(
                        f"SELECT risk_allowed, refusing_rule FROM {table} "
                        f"WHERE market_date = ? AND signal = ?",
                        (market_date, signal)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"FUNNEL_UNREADABLE {type(exc).__name__}")
        seen = len(rows)
        passed = sum(1 for allowed, _ in rows if allowed)
        refusals: dict[str, int] = {}
        for allowed, rule in rows:
            if not allowed and isinstance(rule, str) and rule:
                refusals[rule] = refusals.get(rule, 0) + 1
        top_rule = max(refusals, key=refusals.get) if refusals else None
        return FunnelNote(candidates_seen=seen, risk_passed=passed, top_refusing_rule=top_rule)

    def confidence_refusals(self, day: dt.date, strategy: str) -> int | Unreadable | None:
        """How many confidence-refusal counterfactual rows ``strategy`` recorded on ``day``:
        CONTEXT for the panel, never part of :meth:`funnel`'s counts and never graded
        (:data:`CONFIDENCE_REFUSAL_SIGNAL_TAGS`).

        ``None`` for a strategy that records no such row (it has no such count; that is not
        zero). The recorder keeps at most a daily ceiling of these rows and skips a contract
        it cannot price, so the count is a LOWER bound on how often the gate refused, and a
        caller must say so. :class:`Unreadable` when the table cannot be read.
        """
        signal = CONFIDENCE_REFUSAL_SIGNAL_TAGS.get(strategy)
        if signal is None:
            return None
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, FUNNEL_SIGNAL_TABLE, FUNNEL_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                row = conn.execute(
                    f"SELECT count(*) FROM {FUNNEL_SIGNAL_TABLE} "
                    f"WHERE market_date = ? AND signal = ?",
                    (day.isoformat(), signal)).fetchone()
        except sqlite3.Error as exc:
            return Unreadable(f"CONFIDENCE_REFUSALS_UNREADABLE {type(exc).__name__}")
        return int(row[0] or 0) if row is not None else 0

    def gex_series(self, day: dt.date) -> GexSeriesNote | Unreadable:
        """Today's real ``total_gex`` series (open/high/low/close) and the close's
        own zero-gamma level -- the real numbers behind :class:`ChainHealthNote`'s
        own sign-only bucket, for the open discussion the operator asked for by
        name ("all the GEX values... how it is going up and down"). Read from the regular
        session only (DATA-1, 20 Nov 2026): the pre-open and after-close partial books are not
        the day's open and close."""
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, GEX_LEVELS_TABLE, GEX_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                rows = [row[1:] for row in self._session_rows(
                    conn, GEX_LEVELS_TABLE, "total_gex, zero_gamma_level", day)]
        except sqlite3.Error as exc:
            return Unreadable(f"GEX_UNREADABLE {type(exc).__name__}")
        if not rows:
            return Unreadable("NO_GEX_ROWS_TODAY")
        totals = [_finite(r[0]) for r in rows]
        known = [t for t in totals if t is not None]
        if not known:
            return Unreadable("NO_READABLE_GEX_TOTAL_TODAY")
        open_total = next(t for t in totals if t is not None)
        close_total = next(t for t in reversed(totals) if t is not None)
        close_zero_gamma = _finite(rows[-1][1])
        return GexSeriesNote(
            open_total_gex=open_total, close_total_gex=close_total,
            high_total_gex=max(known), low_total_gex=min(known),
            close_zero_gamma_level=close_zero_gamma, rows_today=len(rows))

    def price_action(self, day: dt.date) -> PriceActionNote | Unreadable:
        """TSLA's own real price action for ``day`` -- mirrors :meth:`gex_series`'s own
        min/max-over-the-day algorithm exactly, read from ``chain_summary.spot`` instead of
        ``gex_levels.total_gex``. Read from the regular session only (DATA-1, 20 Nov 2026): the
        day's open is the session's first book, never the 07:30 pre-open one, and its close the
        session's last, never an after-close or evening partial book."""
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, CHAIN_SUMMARY_TABLE, CHAIN_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                rows = [row[1:] for row in self._session_rows(
                    conn, CHAIN_SUMMARY_TABLE, "spot", day)]
        except sqlite3.Error as exc:
            return Unreadable(f"CHAIN_UNREADABLE {type(exc).__name__}")
        if not rows:
            return Unreadable("NO_CHAIN_ROWS_TODAY")
        spots = [_finite(r[0]) for r in rows]
        known = [s for s in spots if s is not None]
        if not known:
            return Unreadable("NO_READABLE_SPOT_TODAY")
        open_spot = next(s for s in spots if s is not None)
        close_spot = next(s for s in reversed(spots) if s is not None)
        pct_move = ((close_spot - open_spot) / open_spot * 100.0) if open_spot else None
        return PriceActionNote(
            open_spot=open_spot, close_spot=close_spot,
            high_spot=max(known), low_spot=min(known),
            pct_move=pct_move, rows_today=len(rows))

    def closed_trades(self, day: dt.date, strategy: str) -> list[ClosedTradeNote] | Unreadable:
        """Every trade ``strategy`` closed on ``day``, with its postmortem's own
        dollar legs -- ``trade_postmortem.market_date`` is the Eastern date of the
        CLOSE (its own schema comment), the correct date semantics for "what did
        this strategy's trading look like today", which is why this reads that
        table directly rather than approximating from a fire log the way
        :func:`trades_today_for` deliberately does for a different question (a
        still-open multi-week `long_term` position must not vanish from THIS
        read just because it has not closed yet)."""
        return self._closed_trade_rows(strategy, where="market_date = ?", params=(day.isoformat(),))

    def recent_closed_trades(self, strategy: str, *,
                             limit: int = 8) -> list[ClosedTradeNote] | Unreadable:
        """The last ``limit`` trades ``strategy`` has EVER closed, any date, newest first --
        ``closed_trades``'s sibling for a prompt that needs trend across days, not one day
        (RUN-COUNCIL-NOW, Part C, 15 Nov 2026). Confirmed before adding this:
        ``trade_postmortem`` carries real rows for all 4 live strategies whenever one
        actually fires a real paper order, never only ``long_term`` -- the same reason
        ``closed_trades`` already accepts any of them, this needs no per-strategy
        special-casing either. Reuses the exact same row-building logic (same Greek
        columns, same entry-feature join), ordered by ``id DESC`` rather than filtered by
        ``market_date``."""
        return self._closed_trade_rows(strategy, where="1=1", params=(), order="id DESC",
                                       limit=limit)

    def _closed_trade_rows(self, strategy: str, *, where: str, params: tuple,
                           order: str = "id ASC",
                           limit: int | None = None) -> list[ClosedTradeNote] | Unreadable:
        feature_cols = ENTRY_FEATURE_COLUMNS.get(strategy, ())
        limit_sql = f" LIMIT {int(limit)}" if limit is not None else ""
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, POSTMORTEM_TABLE, POSTMORTEM_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                rows = conn.execute(
                    f"SELECT occ_symbol, opened_at, net, move_usd, volatility_usd, decay_usd, "
                    f"spread_usd, venue_fill_usd, unexplained_usd, status, "
                    f"delta_in, gamma_in, theta_in, vega_in, iv_in "
                    f"FROM {POSTMORTEM_TABLE} WHERE {where} AND strategy = ? "
                    f"ORDER BY {order}{limit_sql}", (*params, strategy)).fetchall()
                features_problem = (
                    None if not feature_cols else
                    self._missing(conn, SHADOW_FEATURES_TABLE,
                                  SHADOW_FEATURES_REQUIRED_COLUMNS | frozenset(feature_cols)))
                out: list[ClosedTradeNote] = []
                for (occ, opened_at, net, move, vol, decay, spread, venue_fill, unexplained,
                     status, delta_in, gamma_in, theta_in, vega_in, iv_in) in rows:
                    if not isinstance(occ, str) or not occ or not isinstance(status, str):
                        continue
                    entry: tuple[tuple[str, float], ...] = ()
                    if feature_cols and not features_problem and isinstance(opened_at, str):
                        cols_sql = ", ".join(feature_cols)
                        feat_row = conn.execute(
                            f"SELECT {cols_sql} FROM {SHADOW_FEATURES_TABLE} "
                            f"WHERE occ_symbol = ? AND signal = ? AND cycle_at <= ? "
                            f"ORDER BY cycle_at DESC LIMIT 1",
                            (occ, strategy, opened_at)).fetchone()
                        if feat_row is not None:
                            entry = tuple(
                                (name, value) for name, raw in
                                zip(feature_cols, feat_row, strict=True)
                                if (value := _finite(raw)) is not None)
                    out.append(ClosedTradeNote(
                        occ_symbol=occ, net=_finite(net), move_usd=_finite(move),
                        volatility_usd=_finite(vol), decay_usd=_finite(decay),
                        spread_usd=_finite(spread), venue_fill_usd=_finite(venue_fill),
                        unexplained_usd=_finite(unexplained), status=status,
                        entry_features=entry,
                        delta=_finite(delta_in), gamma=_finite(gamma_in),
                        theta=_finite(theta_in), vega=_finite(vega_in), iv=_finite(iv_in)))
        except sqlite3.Error as exc:
            return Unreadable(f"POSTMORTEM_UNREADABLE {type(exc).__name__}")
        return out

    def shadow_fires(self, day: dt.date, strategy: str) -> list[ShadowFireNote] | Unreadable:
        """Every candidate ``strategy``'s own proposer evaluated on ``day``, traded
        or not -- :class:`FunnelNote`'s own counts, broken back out into rows, so a
        zero-trade day still shows WHAT was looked at and WHY each one was refused.

        Raises :class:`KeyError` for ``strategy_space``, exactly like :meth:`funnel`
        and for the same reason (its shadow fires live in its own shadow book, never
        in ``shadow_prediction``) -- a caller must already special-case it the same
        way it already special-cases :meth:`funnel`. ``long_term``'s rows are read from its
        own ``long_term_prediction`` (:data:`FUNNEL_SIGNAL_TABLES`). ``signal_desk``'s own
        tag is a TUPLE of all 10 of its live signals, exactly like :meth:`funnel`.
        """
        signal = FUNNEL_SIGNAL_TAGS[strategy]
        table = FUNNEL_SIGNAL_TABLES[strategy]
        market_date = day.isoformat()
        try:
            with self._snapshot() as conn:
                problem = self._missing(conn, table, SHADOW_FIRE_REQUIRED_COLUMNS)
                if problem:
                    return Unreadable(problem)
                if isinstance(signal, tuple):
                    placeholders = ",".join("?" * len(signal))
                    rows = conn.execute(
                        f"SELECT occ_symbol, right, strike, dte, risk_allowed, refusing_rule, "
                        f"resolved, resolution FROM {table} "
                        f"WHERE market_date = ? AND signal IN ({placeholders}) "
                        f"ORDER BY cycle_at ASC", (market_date, *signal)).fetchall()
                else:
                    rows = conn.execute(
                        f"SELECT occ_symbol, right, strike, dte, risk_allowed, refusing_rule, "
                        f"resolved, resolution FROM {table} "
                        f"WHERE market_date = ? AND signal = ? ORDER BY cycle_at ASC",
                        (market_date, signal)).fetchall()
        except sqlite3.Error as exc:
            return Unreadable(f"SHADOW_FIRES_UNREADABLE {type(exc).__name__}")
        out: list[ShadowFireNote] = []
        for occ, right, strike, dte, allowed, rule, resolved, resolution in rows:
            if not isinstance(occ, str) or not occ or not isinstance(right, str):
                continue
            out.append(ShadowFireNote(
                occ_symbol=occ, right=right, strike=_finite(strike),
                dte=dte if isinstance(dte, int) and not isinstance(dte, bool) else None,
                risk_allowed=bool(allowed),
                refusing_rule=rule if isinstance(rule, str) and rule else None,
                resolved=bool(resolved),
                resolution=resolution if isinstance(resolution, str) and resolution else None))
        return out
