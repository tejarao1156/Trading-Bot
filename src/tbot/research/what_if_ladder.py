"""Grade each what-if row with the live exit of its strategy where one can be replayed, on the recorded book (the second grade, ``wl2``). Research only.

**The mistake it answers.** Every what-if row of the shadow tables (``shadow_prediction``, ``long_term_prediction``) is
graded by ONE function, :func:`tbot.learning.shadow.resolve_due`: the bid of the snapshot nearest ``entry + 1 hour``. No
stop, no target, no fee, no stale-quote rule. On 18 real ``long_term`` lots whose exit was the rule's own it was within
$15 of the real net on 5, and it scored the worst real lot of 23 Nov (a stop after 14 minutes, -$215.13) as ``UNKNOWN``
(brief ``docs/audit/research/what-if-grading-real-exit-2026-11-24.md``, local only, sections 2.2 and 5.1). This module
replays the exit the row's strategy would have run (all of it for a ``long_term`` row; for every other row the shared ladder,
which is only PART of what the engine runs for it: see below), on the book as it was recorded, and says what that exit would
have cost and earned. The one-hour grade is not touched and stays beside it as ``wl0``, the control: the two are never
added, and a reader must name the version of the grade it reads.

**One walk, three borrowed parts.** ``tbot.research.intraday_exit_replay.ExitLadder`` is the one copy of "decide on
observation k, sell at the bid of observation k+1"; ``round_trip_fees`` is the one fee schedule; the exit is the live
function, imported and never re-written: :func:`tbot.paper_trading.risk.long_term_exits.decide` for a ``long_term`` row
and :func:`tbot.risk.exits.should_exit` for every other. A decision taken on an observation is never filled on it.

**The pitfalls the brief found, each pinned by a test.**

1. ``long_term_decide_fn`` (``intraday_exit_replay``) passes no ``close_before_end_min``, so a same-day lot is never sold
   in the flatten window. This grader calls ``decide`` itself with the release-aware window (``event_aware_rules``: 20
   minutes, 30 on the days around a release) and with the profit floor's memory (``next_floor_peak``, updated BEFORE the
   decision, as the engine does).
2. An unknown quote age is not fresh. ``decide`` holds a lot whose quote has no age, so the walk hands it the recorded
   ``quote_age_s`` and a lot with no age on any observation is never sold (the grade is ``unknown``, never a sale).
3. The book root is the ``parquet`` folder, not ``parquet/option_book``: the loader returns an empty frame for the second
   without a word. :func:`load_observations` raises.
4. The dials change by date (stop 0.20, then 0.15 from the boot of 24 Nov; the floor from the next boot; the floor's sell level
   0.05 from the boot of 25 Nov 19:00:02 ET; the stop 0.10 from Fri 27 Nov 09:30 ET, provisionally, until the post-restart research
   commit dates it by the boot's own process start: LONG-TERM-STOP-10, 26 Nov 2026): a dated table,
   one row per change, every graded key pinned in every row, and a test that the last row equals the live
   configuration. A grade carries the hash of the dials it was made with.
5. ``independent_rows`` reads ``resolve_after``: :func:`ladder_windows` hands it rows whose ``resolve_after`` is the
   replayed exit, in the review's total order, so the window count follows the real hold and not the one-hour clock.
6. An operator's Sell is not the rule's exit: the grade is always the rule's, and a real lot sold by hand is labelled
   (:class:`RealLot.manual`) and left out of the fidelity of the rule's exit.
7. A ``long_term`` row from before the same-day sale (the 19 Nov 2026 boot) is another strategy: not graded.

**What a grade says.** ``basis`` is ``measured`` when the walk had no hole over :data:`HOLE_S`, the sale came within
:data:`FILL_LAG_S` of its decision, on a quote the exit rules would accept, and the entry itself rests on a quote of that
freshness (a row struck on a chain quote older than 30 s, or of unknown age, assumes a fill nobody saw: ``entry_quote_age_s``);
``modelled`` when the sale or the entry rests on a hole, a late fill, a stale or unaged quote or an exit that is no price decision
(``unpriceable``, ``expiry``); ``unknown`` when there is no walk or no sale: no net, never zero. The net does not move with the
label. ``max_gap_s`` measures the gaps between RECORDED instants, not quote age: a recorded instant can carry a quote far older
than the gap (16% of the 50,325 observations of the contract-days the rows of 19 to 24 Nov name are older than 30 s): the two are
different holes.

**The shared ladder is PARTIAL, and a ``macd_rsi`` row is not its own strategy's exit.** Every row that is not ``long_term`` runs
:func:`tbot.risk.exits.should_exit` as :data:`SHARED_LADDER_OMISSIONS` say: no give-back, chart-trend or trail rung, and NO TREND
HOLD (the engine hands ``should_exit`` the underlying's trend, so a lot the trend favours is held from 1 h up to the 4 h ceiling;
this replay sells at 1 h: 110 of 1,351 shared-ladder rows ended on the time rung). A ``macd_rsi`` row also runs the shared
$12 / 4% tier and not the strategy's own $30 target (``Engine._rules_for_position``) or its indicator exit
(:data:`MACD_RSI_OMISSIONS`). ``complete_ladder`` is False for all of them, no real shadow lot exists to check them against, and
the grade is a direction, not a number. **Not claimed:** any edge; that the replay is the truth for a lot (a hindsight model on
recorded rows, before the venue's own fills); that more windows are more independent evidence; that every row runs its own
strategy's exit (a ``long_term`` row does; the others run the part of the shared exit named above).

**What "imports no engine" means.** The module and the store import none (a fresh interpreter that imports them loads no order
path). :func:`ladder_windows`, :func:`one_hour_windows`, :func:`stream_kind` and :func:`summarise_streams` import
``tbot.research.eod_review`` when CALLED, and the review loads ``tbot.engine`` and ``tbot.learning.tier_promotion``: a read of
recorded rows, never an order path (no submit is called, no ``OrderIntent`` is built).

**The label of a grade (``GRADER_VERSION``) must change with ANY change to what a grade says.** The store's key holds the label
and no code version, so a changed grader that kept its label would mix new rows with old ones in a file that holds both.

Not bot-loaded: ``tests/test_what_if_ladder_cannot_reach_the_live_desk.py``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import statistics
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, can_submit_order
from tbot.paper_trading.risk import long_term_exits
from tbot.research.intraday_exit_replay import ExitLadder, round_trip_fees
from tbot.risk.exits import ExitRules, event_aware_rules
from tbot.storage import shadow as shadow_db

log = logging.getLogger(__name__)

__all__ = [
    "BASIS_MEASURED",
    "BASIS_MODELLED",
    "BASIS_UNKNOWN",
    "CONTROL_VERSION",
    "ENTRY_MATCH_TOLERANCE_S",
    "ENTRY_QUOTE_WINDOW_S",
    "FILL_LAG_S",
    "GRADER_DIALS_BY_DATE",
    "GRADER_VERSION",
    "HOLE_S",
    "LONG_TERM_LADDER",
    "MACD_RSI_OMISSIONS",
    "SAME_DAY_REGIME_START",
    "SETTINGS_ROWS_OVER_DEFAULTS",
    "SHARED_LADDER",
    "SHARED_LADDER_OMISSIONS",
    "Dials",
    "DialsRow",
    "Fidelity",
    "LadderGrade",
    "Observation",
    "RealLot",
    "StreamSummary",
    "dials_at",
    "dials_drift",
    "entry_quote_stale",
    "fidelity",
    "fidelity_lines",
    "filled_entry_keys",
    "flat_net",
    "grade_row",
    "ladder_windows",
    "load_observations",
    "match_lots",
    "one_hour_windows",
    "real_lots",
    "stream_kind",
    "stream_lines",
    "summarise_streams",
]

GRADER_VERSION = "wl2"
"""This grade: the strategy's own exit replayed on the recorded book. ``wl1`` was the first build (25 Nov 2026, never written to a
file anyone reads); ``wl2`` adds the entry quote to the basis (and its age to the grade) and the stream kinds of the review. **Bump
this label with ANY change to what a grade says**: the store's key holds the label and no code version."""

CONTROL_VERSION = "wl0"
"""The one-hour grade of ``resolve_due``, kept as the control. Never added to a ``wl2`` figure."""

LONG_TERM_LADDER = "long_term"
SHARED_LADDER = "shared"

BASIS_MEASURED = "measured"
BASIS_MODELLED = "modelled"
BASIS_UNKNOWN = "unknown"

ENTRY_SKIP_S = 10.0
"""The entry's own snapshot is left out: the walk starts on observations after ``cycle_at`` plus this."""

ENTRY_QUOTE_WINDOW_S = 30.0
"""The entry's own snapshot, whose recorded quote age is the age of the quote the row was struck on: the recorded snapshot of the
contract nearest ``cycle_at`` from this many seconds before it to :data:`ENTRY_SKIP_S` after it. One cycle is 60 s, so an earlier
snapshot is the cycle before's, and a later one is a snapshot the walk reads."""

SHARED_LADDER_OMISSIONS = (
    "no give-back, chart-trend or trail rung",
    "no trend hold: the engine holds a lot the trend favours from 1 h up to its 4 h ceiling, this replay always sells at 1 h",
)
"""What the shared-ladder replay leaves out of every row that is not ``long_term`` (the adversarial review of 25 Nov 2026)."""

MACD_RSI_OMISSIONS = (
    "a macd_rsi row runs the shared $12 / 4% tier, not the strategy's own $30 target or its indicator exit",
)
"""What it also leaves out of a ``macd_rsi`` row: ``Engine._rules_for_position`` gives the strategy's own lot a $30 target and the
indicator exit, which a replay on the shared rules does not."""

HOLE_S = 300.0
"""A gap between two observations of the walk (the entry counts as the first) longer than this makes the grade ``modelled``."""

FILL_LAG_S = 120.0
"""A sale struck more than this after the observation that decided it makes the grade ``modelled``."""

ENTRY_MATCH_TOLERANCE_S = 2.0
"""How far apart a real lot's entry order and its prediction row may be and still be the same fire. A copy of
``tbot.learning.tier_promotion.ENTRY_MATCH_TOLERANCE_S`` (importing that module loads the engine); a test holds the two equal."""

PASS_USD = 15.0
"""The brief's yardstick for "close to the real net": within $15 of it."""

SAME_DAY_REGIME_START = dt.datetime(2026, 11, 19, 6, 18, 23, tzinfo=ET)
"""The boot that loaded the same-day sale (LONG-TERM-SAME-DAY, 19 Nov 2026 06:18:23 ET). A ``long_term`` row before it was
a lot that could be held overnight: another strategy, never graded by this ladder."""

_OVERNIGHT_WHY = ("a long_term row from before the same-day sale went live (19 Nov 2026 06:18 ET): an overnight "
                  "hold, another regime; this ladder grades the same-day regime only")


# ------------------------------------------------------------------------------------------------------ the dials
@dataclass(frozen=True, slots=True)
class DialsRow:
    """One change of the exit dials, effective from an aware instant, with the words that say why."""

    effective_from: dt.datetime
    source: str
    values: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Dials:
    """The dials in force for one ladder at one instant: a copy of a table row, with a short hash of the values."""

    ladder: str
    effective_from: dt.datetime
    source: str
    values: Mapping[str, object]
    hash: str


_LONG_TERM_BASE: dict[str, object] = {
    "profile": "paper",
    "earnings_blackout_mode": "same_day",
    "long_term_take_profit_fraction": 0.15,
    "long_term_max_hold_days": 45,
    "long_term_event_flatten_lead_days": 3,
    "long_term_same_day_only": True,
    "long_term_profit_floor_arm": 0.10,
    "long_term_profit_floor_level": 0.0,
    # LONG-TERM-STOP-2READINGS and LONG-TERM-FIRST-ENTRY (27 Nov 2026): the two Monday rules, OFF in every row before the Monday row (the
    # stop's second reading False, its hard line at the shipped 0.15, the first buy at 1.0 minute: the old rules). The what-if grader walks
    # the stop's keys; the first-buy key is pinned for the evening table (a row's entry is given), and the grader ignores it.
    "long_term_stop_second_reading": False,
    "long_term_stop_hard_fraction": 0.15,
    "long_term_first_entry_min": 1.0,
    "close_before_end_min": 20.0,
    "pre_release_extra_flatten_min": 10.0,
    "trail_max_quote_age_s": 30.0,
}
_SHARED_BASE: dict[str, object] = {
    "quick_profit_enabled": True,
    "quick_profit_dollars": 12.0,
    "quick_profit_fraction": 0.04,
    "stop_fraction": 0.25,
    "max_hold_hours": 1.0,
    "expiry_close_before_end_min": 30.0,
    "cycle_seconds": 60,
    "close_before_end_min": 20.0,
    "pre_release_extra_flatten_min": 10.0,
    "target_fraction": 0.5,
    "theta_budget": 0.2,
    "trail_max_quote_age_s": 30.0,
}

GRADER_DIALS_BY_DATE: Mapping[str, tuple[DialsRow, ...]] = {
    LONG_TERM_LADDER: (
        DialsRow(SAME_DAY_REGIME_START,
                 "the boot of Thu 19 Nov 2026 06:18:23 ET that loaded the same-day sale (LONG-TERM-SAME-DAY); stop 0.20 "
                 "(LONG-TERM, 27 Oct), target 0.15, no profit floor yet",
                 {**_LONG_TERM_BASE, "long_term_stop_fraction": 0.20, "long_term_profit_floor_enabled": False}),
        DialsRow(dt.datetime(2026, 11, 24, 6, 3, 58, tzinfo=ET),
                 "the first boot after the settings row long_term_stop_fraction 0.15 (LONG-TERM-STOP-15, written 24 Nov "
                 "03:05:51 ET; process start 06:03:58 ET)",
                 {**_LONG_TERM_BASE, "long_term_stop_fraction": 0.15, "long_term_profit_floor_enabled": False}),
        DialsRow(dt.datetime(2026, 11, 24, 7, 3, 24, tzinfo=ET),
                 "the wave-5 boot of Tue 24 Nov 07:03:24 ET that loaded the profit floor (LONG-TERM-PROFIT-FLOOR): arm 10%, "
                 "level 0%",
                 {**_LONG_TERM_BASE, "long_term_stop_fraction": 0.15, "long_term_profit_floor_enabled": True}),
        DialsRow(dt.datetime(2026, 11, 25, 19, 0, 2, 671447, tzinfo=ET),
                 "the boot of Wed 25 Nov 2026 19:00:02 ET (the bot's own process start, 2026-11-26T00:00:02.671447+00:00) that "
                 "loaded the settings row long_term_profit_floor_level 0.05 (E2, LONG-TERM-PROFIT-FLOOR amendment of 25 Nov "
                 "2026; the row was written with config_sync --set at about 18:58 ET): the floor sells an armed lot at the first "
                 "later fresh printed bid at or below its price paid plus 5%; arm 10% and the 15% stop unchanged",
                 {**_LONG_TERM_BASE, "long_term_stop_fraction": 0.15, "long_term_profit_floor_enabled": True,
                  "long_term_profit_floor_level": 0.05}),
        DialsRow(dt.datetime(2026, 11, 27, 6, 32, 42, 221491, tzinfo=ET),
                 "the boot of Fri 27 Nov 2026 06:32:42 ET (the bot's own process start, 2026-11-27T11:32:42.221491+00:00, "
                 "event 1854 of its process-start record) that loaded the settings row long_term_stop_fraction 0.10 (LONG-TERM-STOP-10, his "
                 "answer of Thu 26 Nov 2026, 20:40:38 ET): it replaces the provisional row of Fri 27 Nov 2026 09:30:00 ET, which "
                 "was the first form of this row and said so; the stop is 0.10, the floor (arm 10%, level 5%) unchanged",
                 {**_LONG_TERM_BASE, "long_term_stop_fraction": 0.10, "long_term_profit_floor_enabled": True,
                  "long_term_profit_floor_level": 0.05}),
        DialsRow(dt.datetime(2026, 11, 30, 9, 30, 0, tzinfo=ET),
                 "PROVISIONAL: the first boot that loads the two Monday rules (LONG-TERM-FIRST-ENTRY: no long_term buy before the "
                 "open plus 20 minutes; LONG-TERM-STOP-2READINGS: the stop sells at the second fresh reading in a row at or under "
                 "-10%, or at once at -15%), dated by the open of Mon 30 Nov 2026 because the boot instant is not known before the "
                 "restart. A research commit replaces it with the boot's own process start (the pattern of the 25 and 27 Nov rows); "
                 "it is REQUIRED, not optional, if the go-live slips past 09:30 ET on Mon 30 Nov. The stop 0.10 and the floor (arm "
                 "10%, level 5%) are unchanged",
                 {**_LONG_TERM_BASE, "long_term_stop_fraction": 0.10, "long_term_profit_floor_enabled": True,
                  "long_term_profit_floor_level": 0.05, "long_term_stop_second_reading": True,
                  "long_term_stop_hard_fraction": 0.15, "long_term_first_entry_min": 20.0}),
    ),
    SHARED_LADDER: (
        DialsRow(dt.datetime(2026, 10, 20, 0, 0, 0, tzinfo=ET),
                 "Tue 20 Oct 2026, the first session after FRIDAY-MODE (quick profit max($12, 4% of the price paid), "
                 "19 Oct) on the 0.25 stop of PROFIT-TURN (13 Oct) and the one-hour hold of QUICK-PROFIT (5 Oct); "
                 "unchanged to the last row of the ledger. No give-back, trend or trail rung is replayed",
                 dict(_SHARED_BASE)),
    ),
}
"""``{ladder: rows, oldest first}``. EVERY key a ladder reads is pinned in EVERY row, never left to the shipped default of
the day: the day a default moves, the table still says what was in force on the row's day, and the test that holds the last
row equal to the live configuration says the table is stale. The ``long_term`` row keys are the ones
``tbot.paper_trading.compute.long_term.profile_from_config`` reads, plus the two flatten-window fields of ``ExitRules`` and
the freshness bound of the exit rules; the shared row keys are the config-sourced fields of ``ExitRules`` as ``app.build``
builds them, plus the ``ExitRules`` defaults that no setting reaches."""

SETTINGS_ROWS_OVER_DEFAULTS: Mapping[str, object] = {"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05}
"""The keys whose live value is a settings row the operator set, not the shipped default: the last row of the table holds the
row's value and the test holds ``DEFAULTS`` different from it, so the entry leaves this list the day the default catches up."""


def _hash_of(ladder: str, values: Mapping[str, object]) -> str:
    text = json.dumps({"ladder": ladder, "values": dict(values)}, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def dials_at(ladder: str, when: dt.datetime) -> Dials | None:
    """The dials of ``ladder`` in force at ``when``, or ``None`` before the table's first row (or for an unknown ladder).

    ``when`` must be timezone-aware: a naive time is an error, never a default to UTC (CLAUDE.md section 1)."""
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError("when must be timezone-aware")
    chosen: DialsRow | None = None
    for row in GRADER_DIALS_BY_DATE.get(ladder, ()):
        if row.effective_from <= when:
            chosen = row
    if chosen is None:
        return None
    return Dials(ladder=ladder, effective_from=chosen.effective_from, source=chosen.source,
                 values=dict(chosen.values), hash=_hash_of(ladder, chosen.values))


def dials_drift(ladder: str, live: Mapping[str, object], when: dt.datetime) -> list[str]:
    """One line per key whose value in the table at ``when`` differs from ``live`` (the settings cache laid over the
    defaults). A key the live configuration does not carry (an ``ExitRules`` default no setting reaches) is not compared."""
    dials = dials_at(ladder, when)
    if dials is None:
        return [f"the table has no {ladder} row at {when.astimezone(ET):%d %b %Y %H:%M} ET"]
    return [f"{key}: the grader's table says {value!r}, the live settings say {live[key]!r}"
            for key, value in sorted(dials.values.items()) if key in live and live[key] != value]


# ------------------------------------------------------------------------------------------------ the observations
@dataclass(frozen=True, slots=True)
class Observation:
    """One contract at one recorded snapshot. ``at`` is ``snapshot_ts`` (aware). Absent is ``None``, never zero.

    ``quote_age_s`` is the recorded age of the vendor's own stamp against the snapshot's ingest (it carries the host
    clock's lead, about 8 s on 23 Nov, so the 30 s freshness bound is stricter than the vendor's age). ``mid`` is the
    recorded mid: ``None`` on a one-sided or crossed quote. ``theta`` is kept only when it is a negative finite number
    the vendor published; a stored 0.0 is the recorder's placeholder, not a measurement."""

    at: dt.datetime
    bid: float | None
    ask: float | None = None
    mid: float | None = None
    quote_age_s: float | None = None
    theta: float | None = None
    carried: bool | None = None


def _number(value: object) -> float | None:
    try:
        number = float(value)                                   # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _flag(value: object) -> bool | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    try:
        import pandas as pd

        if value is pd.NA:
            return None
    except ImportError:                                         # pragma: no cover
        pass
    return bool(value)


_BOOK_COLUMNS = ["occ_symbol", "snapshot_ts", "bid", "ask", "mid", "quote_age_s", "theta", "theta_known", "carried"]


def load_observations(book_root: str | Path, rows: Iterable[shadow_db.PredictionRow]
                      ) -> dict[tuple[str, dt.date], tuple[Observation, ...]]:
    """``{(occ_symbol, Eastern market date): observations in time order}`` for every contract-day the rows ask about.

    One read of the book per market date, with the contracts of that date pushed into the parquet read. ``book_root`` is
    the ``parquet`` folder (it holds ``option_book/``); a root with no ``option_book`` folder under it raises, because the
    loader would otherwise return an empty frame without a word and every grade would read "no quote". An asked contract-day
    the book holds nothing for is in the answer with an empty tuple. Read only."""
    from tbot.storage.option_book import DIR_NAME, load_option_book

    root = Path(book_root)
    if not (root / DIR_NAME).is_dir():
        raise ValueError(f"no {DIR_NAME} folder under {root}: the book root is the parquet folder that holds {DIR_NAME}/, "
                         f"not {DIR_NAME}/ itself")
    asked: dict[dt.date, set[str]] = {}
    for row in rows:
        asked.setdefault(row.market_date, set()).add(row.occ_symbol)
    found: dict[tuple[str, dt.date], list[Observation]] = {(occ, day): [] for day, occs in asked.items() for occ in occs}
    for day, occs in sorted(asked.items()):
        frame = load_option_book(root, start=day, end=day, columns=_BOOK_COLUMNS, occ_symbols=sorted(occs))
        if frame is None or not len(frame):
            continue
        frame = frame.sort_values(["occ_symbol", "snapshot_ts"], kind="stable")
        for rec in frame.itertuples(index=False):
            stamp = rec.snapshot_ts
            if stamp is None or stamp != stamp:                 # NaT
                continue
            theta = _number(rec.theta)
            usable_theta = theta if (theta is not None and theta < 0.0 and _flag(rec.theta_known) is not False) else None
            found[(rec.occ_symbol, day)].append(Observation(
                at=stamp.to_pydatetime(), bid=_number(rec.bid), ask=_number(rec.ask), mid=_number(rec.mid),
                quote_age_s=_number(rec.quote_age_s), theta=usable_theta, carried=_flag(rec.carried)))
    return {key: tuple(value) for key, value in found.items()}


# ------------------------------------------------------------------------------------------------------ the grade
@dataclass(frozen=True, slots=True)
class LadderGrade:
    """One what-if row graded by the live exit of its strategy (``wl2``): all of it for ``long_term``, the shared ladder (PARTIAL)
    for every other row. ``None`` is unknown and is never zero."""

    grader_version: str
    source_table: str
    prediction_id: int
    signal: str
    occ_symbol: str
    market_date: dt.date
    cycle_at: dt.datetime
    ladder: str
    complete_ladder: bool
    """False for the shared ladder: see :data:`SHARED_LADDER_OMISSIONS` and :data:`MACD_RSI_OMISSIONS`."""
    basis: str
    unknown_why: str | None
    note: str | None
    """Why a ``modelled`` grade is not ``measured``."""
    quantity: int
    entry_price: float | None
    risk_allowed: bool
    refusing_rule: str | None
    decided_at: dt.datetime | None = None
    exit_at: dt.datetime | None = None
    exit_price: float | None = None
    exit_reason: str | None = None
    gross: float | None = None
    fees: float | None = None
    net: float | None = None
    hold_min: float | None = None
    max_gap_s: float | None = None
    """The longest gap between two RECORDED instants of the walk (the entry counts as the first). Not quote age."""
    fill_lag_s: float | None = None
    fill_quote_age_s: float | None = None
    entry_quote_age_s: float | None = None
    """The recorded age of the quote the entry was struck on (:data:`ENTRY_QUOTE_WINDOW_S`); ``None`` is unknown."""
    observations_read: int = 0
    dials_hash: str | None = None


def _ladder_of(pred: shadow_db.PredictionRow) -> str:
    return LONG_TERM_LADDER if pred.table == shadow_db.LONG_TERM_PREDICTION_TABLE else SHARED_LADDER


def _entry_quote_age(cycle_at: dt.datetime, observations: Sequence[Observation]) -> float | None:
    """The recorded quote age of the entry's own snapshot: the observation nearest ``cycle_at`` from
    :data:`ENTRY_QUOTE_WINDOW_S` before it to :data:`ENTRY_SKIP_S` after it (the walk reads every later one). ``None`` is
    unknown: no such snapshot, or one with no age. Of two equally near, the earlier."""
    low = cycle_at - dt.timedelta(seconds=ENTRY_QUOTE_WINDOW_S)
    high = cycle_at + dt.timedelta(seconds=ENTRY_SKIP_S)
    near = [o for o in observations if low <= o.at <= high]
    if not near:
        return None
    return min(near, key=lambda o: (abs((o.at - cycle_at).total_seconds()), o.at)).quote_age_s


def _fresh_bound(grade: LadderGrade) -> float | None:
    dials = dials_at(grade.ladder, grade.cycle_at)
    return None if dials is None else float(dials.values["trail_max_quote_age_s"])           # type: ignore[arg-type]


def entry_quote_stale(grade: LadderGrade) -> bool | None:
    """True when the entry rests on a quote older than the dials' freshness bound or of unknown age (unknown is not fresh);
    ``None`` for a grade that has no walk (no dials, no entry price: nothing was read)."""
    bound = _fresh_bound(grade)
    if bound is None or grade.dials_hash is None:
        return None
    return grade.entry_quote_age_s is None or grade.entry_quote_age_s > bound


def _base_grade(pred: shadow_db.PredictionRow, **fields: object) -> LadderGrade:
    ladder = _ladder_of(pred)
    return LadderGrade(
        grader_version=GRADER_VERSION, source_table=pred.table, prediction_id=pred.id, signal=pred.signal or "",
        occ_symbol=pred.occ_symbol, market_date=pred.market_date, cycle_at=pred.cycle_at, ladder=ladder,
        complete_ladder=ladder == LONG_TERM_LADDER, quantity=pred.quantity, entry_price=pred.entry_price,
        risk_allowed=pred.risk_allowed, refusing_rule=pred.refusing_rule,
        **{"basis": BASIS_UNKNOWN, "unknown_why": None, "note": None, **fields})        # type: ignore[arg-type]


def _unknown(pred: shadow_db.PredictionRow, why: str, **fields: object) -> LadderGrade:
    return _base_grade(pred, basis=BASIS_UNKNOWN, unknown_why=why, **fields)


def _calendar(schedule: Sequence[object] | None) -> list:
    """The Tesla event calendar the engine reads for the flatten window and the next event date. ``None`` is the real one."""
    if schedule is not None:
        return list(schedule)
    from tbot.data.events import TSLA_SCHEDULE

    return list(TSLA_SCHEDULE)


def _next_event_date(now: dt.datetime, schedule: list) -> dt.date | None:
    from tbot.data.events import next_scheduled

    event = next_scheduled(now, schedule=schedule)
    return event.when.astimezone(ET).date() if event is not None else None


def _shared_rules(values: Mapping[str, object]) -> ExitRules:
    """``ExitRules`` as ``app.build`` builds them from these dials, with every rung that needs per-lot state left OFF."""
    return ExitRules(
        expiry_close_before_end_min=float(values["expiry_close_before_end_min"]),     # type: ignore[arg-type]
        cycle_seconds=float(values["cycle_seconds"]),                                  # type: ignore[arg-type]
        close_before_end_min=float(values["close_before_end_min"]),                    # type: ignore[arg-type]
        pre_release_extra_flatten_min=float(values["pre_release_extra_flatten_min"]),  # type: ignore[arg-type]
        target_fraction=float(values["target_fraction"]),                              # type: ignore[arg-type]
        theta_budget=float(values["theta_budget"]),                                    # type: ignore[arg-type]
        trail_max_quote_age_s=float(values["trail_max_quote_age_s"]),                  # type: ignore[arg-type]
        quick_profit_enabled=bool(values["quick_profit_enabled"]),
        quick_profit_dollars=float(values["quick_profit_dollars"]),                    # type: ignore[arg-type]
        quick_profit_fraction=float(values["quick_profit_fraction"]),                  # type: ignore[arg-type]
        stop_fraction=float(values["stop_fraction"]),                                  # type: ignore[arg-type]
        max_hold_hours=float(values["max_hold_hours"]),                                # type: ignore[arg-type]
        trailing_enabled=False, trend_mode="off", loser_cut_enabled=False, giveback_enabled=False,
        macd_rsi_exit_enabled=False)


def grade_row(pred: shadow_db.PredictionRow, observations: Sequence[Observation], *,
              dials: Dials | None = None, schedule: Sequence[object] | None = None,
              extra_rung: Callable[..., object | None] | None = None) -> LadderGrade:
    """The what-if row ``pred`` replayed through the live exit of its strategy (:data:`SHARED_LADDER_OMISSIONS` for a row that is
    not ``long_term``) over ``observations``.

    ``observations`` are this contract's recorded snapshots of the entry's session (any order; the walk sorts them). The
    walk starts after ``cycle_at`` plus :data:`ENTRY_SKIP_S`, reads only observations inside the entry's regular session,
    and ends on the first sale: the ladder decides on one observation and sells at the bid of the next. ``dials`` defaults
    to the table's row for the row's own entry instant. ``schedule`` is the Tesla event calendar (``None``: the real one;
    a list, empty included, is used as given) and feeds both the release-aware flatten window and the next event date,
    as the engine reads one calendar for both.

    ``extra_rung`` (keyword only, default ``None``: the grade is then byte for byte what it was before the keyword existed, label ``wl2``) is a callable
    ``extra_rung(now=, entry_price=, printed_bid=, quote_age_s=)`` returning an ``ExitDecision`` or ``None``. It is asked only for a ``long_term`` row, AFTER the live
    ``decide`` and only when that held (a closing decision of ``decide`` stands, the rung is not asked), at every observation the walk reads. It exists for the
    take-profit shadow's trail (``tbot.research.take_profit_shadow``), which used to patch ``long_term_exits.decide`` in a research script. A row of the shared ladder
    has no such hook: ``extra_rung`` with one is a ``ValueError`` (a programming error is never swallowed into an "unknown" grade).

    **A row that raises is an unknown, with the exception named in ``unknown_why``** (and logged): a night's run grades about
    1,400 rows and one bad row must not take the other 1,399 with it. The report lists every reason, so it is not silent."""
    if extra_rung is not None and _ladder_of(pred) != LONG_TERM_LADDER:
        raise ValueError("extra_rung is the long_term walk's hook: a row of the shared ladder has none")
    try:
        return _grade_row(pred, observations, dials=dials, schedule=schedule, extra_rung=extra_rung)
    except Exception as exc:                                    # one row must not stop the run
        log.warning("what-if re-grade: row %s of %s raised %s", pred.id, pred.table, type(exc).__name__, exc_info=True)
        return _unknown(pred, f"the replay raised {type(exc).__name__}: {exc}")


def _grade_row(pred: shadow_db.PredictionRow, observations: Sequence[Observation], *,
               dials: Dials | None, schedule: Sequence[object] | None,
               extra_rung: Callable[..., object | None] | None = None) -> LadderGrade:
    """The walk itself (see :func:`grade_row`)."""
    ladder_name = _ladder_of(pred)
    entry = pred.entry_price
    if pred.cycle_at is None or pred.cycle_at.tzinfo is None:
        return _unknown(pred, "the row carries no timezone-aware entry time")
    if entry is None or not math.isfinite(entry) or entry <= 0.0:
        return _unknown(pred, "no entry price is recorded for the row")
    if ladder_name == LONG_TERM_LADDER and pred.cycle_at < SAME_DAY_REGIME_START:
        return _unknown(pred, _OVERNIGHT_WHY)
    dials = dials or dials_at(ladder_name, pred.cycle_at)
    if dials is None:
        first = GRADER_DIALS_BY_DATE[ladder_name][0].effective_from
        return _unknown(pred, f"the grader's dials table has no {ladder_name} row at "
                              f"{pred.cycle_at.astimezone(ET):%d %b %Y %H:%M} ET (it starts {first:%d %b %Y %H:%M} ET)")
    calendar = _calendar(schedule)
    values = dials.values
    long_term = ladder_name == LONG_TERM_LADDER
    peak: list[float | None] = [None]
    if long_term:
        profile = _long_term_profile(values)
        flatten_rules = ExitRules(close_before_end_min=float(values["close_before_end_min"]),          # type: ignore[arg-type]
                                  pre_release_extra_flatten_min=float(values["pre_release_extra_flatten_min"]))  # type: ignore[arg-type]

        stop_prev: list[float | None] = [None]

        def decide_fn(*, now: dt.datetime, entry_price: float, mark: float | None, sellable: float | None,
                      opened_at: dt.datetime, expiry: dt.date | None, printed_bid: float | None,
                      quote_age_s: float | None):
            decision = long_term_exits.decide(
                now=now, entry_price=entry_price, mark=mark, sellable=sellable, opened_at=opened_at, expiry=expiry,
                config=values, next_event_date=_next_event_date(now, calendar), printed_bid=printed_bid,
                quote_age_s=quote_age_s, profile=profile,
                close_before_end_min=event_aware_rules(now, flatten_rules, calendar).close_before_end_min,
                floor_peak=peak[0],
                # The grader walks the lot from its entry, so the engine's memory applies to the whole walk: the previous fresh bid is
                # the one before this observation (LONG-TERM-STOP-2READINGS), and `profile.stop_second_reading` says whether the
                # dials row had the rule on.
                stop_previous_bid=stop_prev[0], stop_memory=True)
            if extra_rung is not None and not decision.should_close:
                extra = extra_rung(now=now, entry_price=entry_price, printed_bid=printed_bid, quote_age_s=quote_age_s)
                if extra is not None:
                    return extra
            return decision

        walker = ExitLadder(entry_price=entry, opened_at=pred.cycle_at, expiry=pred.expiry,
                            occ_symbol=pred.occ_symbol, decide_fn=decide_fn)
        base_rules = None
    else:
        base_rules = _shared_rules(values)
        walker = ExitLadder(entry_price=entry, opened_at=pred.cycle_at, expiry=pred.expiry,
                            occ_symbol=pred.occ_symbol, rules=base_rules)
    fresh_s = float(values["trail_max_quote_age_s"])                                                   # type: ignore[arg-type]
    entry_age = _entry_quote_age(pred.cycle_at, observations)
    session_day = market_date(pred.cycle_at)
    earliest = pred.cycle_at + dt.timedelta(seconds=ENTRY_SKIP_S)
    last_at = pred.cycle_at
    max_gap = 0.0
    read = 0
    pending_since: dt.datetime | None = None
    decided_at: dt.datetime | None = None
    fill: Observation | None = None
    reason: str | None = None
    for obs in sorted(observations, key=lambda o: o.at):
        if obs.at <= earliest or market_date(obs.at) != session_day:
            continue                                            # the entry's own snapshot, or another session
        if not can_submit_order(obs.at)[0]:
            continue                                            # outside the regular session there is no fill
        read += 1
        max_gap = max(max_gap, (obs.at - last_at).total_seconds())
        last_at = obs.at
        quote = SimpleNamespace(bid=obs.bid, ask=obs.ask, mid=obs.mid)
        if long_term:
            # The engine updates the floor's memory with this cycle's reading BEFORE it asks `decide`.
            peak[0] = long_term_exits.next_floor_peak(peak[0], obs.bid, obs.bid, obs.quote_age_s)
            step = walker.observe(obs.at, quote, quote_age_s=obs.quote_age_s, printed_bid=obs.bid)
            # ... and the stop's memory AFTER it: `decide` is handed the PREVIOUS fresh bid, never its own reading.
            stop_prev[0] = long_term_exits.next_stop_reading(stop_prev[0], obs.bid, obs.bid, obs.quote_age_s)
        else:
            walker.rules = event_aware_rules(obs.at, base_rules, calendar)       # type: ignore[arg-type]
            theta = obs.theta if obs.theta is not None else _usable_theta(pred.theta)
            step = walker.observe(obs.at, quote, theta=theta, quote_age_s=obs.quote_age_s, printed_bid=obs.bid)
        if step.filled:
            fill, reason, decided_at = obs, step.reason, pending_since
            break
        if step.decided:
            pending_since = obs.at
        elif step.managed:
            pending_since = None                                # a decision the rules withdrew does not persist
    common = dict(observations_read=read, dials_hash=dials.hash, max_gap_s=max_gap if read else None,
                  entry_quote_age_s=entry_age)
    if read == 0:
        return _unknown(pred, "the recorded book places no quote of this contract inside the regular session after the "
                              "entry", **common)
    if fill is None or fill.bid is None:
        last = last_at.astimezone(ET)
        return _unknown(pred, f"the walk ended with the lot open ({read} observation(s), the last at {last:%H:%M} ET): "
                              "no exit rule sold it on a quote it accepts", **common)
    quantity = pred.quantity
    gross = (fill.bid - entry) * 100.0 * quantity
    buy, sell = round_trip_fees(market_date(fill.at), quantity, fill.bid)
    fees = buy + sell
    lag = (fill.at - decided_at).total_seconds() if decided_at is not None else None
    why = []
    if reason in ("unpriceable", "expiry"):
        why.append(f"the exit was {reason}, not a price decision")
    if max_gap > HOLE_S:
        why.append(f"a hole of {max_gap:.0f} s in the walk (over {HOLE_S:.0f} s)")
    if lag is None or lag > FILL_LAG_S:
        why.append("the sale came " + ("with no recorded decision" if lag is None else f"{lag:.0f} s after its decision")
                   + f" (over {FILL_LAG_S:.0f} s)")
    if fill.quote_age_s is None or fill.quote_age_s > fresh_s:
        why.append("the sale rests on a quote " + ("of unknown age" if fill.quote_age_s is None
                                                   else f"{fill.quote_age_s:.0f} s old") + f" (over {fresh_s:.0f} s)")
    if entry_age is None or entry_age > fresh_s:
        why.append("the entry rests on a quote " + ("of unknown age" if entry_age is None else f"{entry_age:.0f} s old")
                   + f" (over {fresh_s:.0f} s): the replay assumes a fill at the row's ask that nobody saw")
    return _base_grade(
        pred, basis=BASIS_MODELLED if why else BASIS_MEASURED, note="; ".join(why) or None,
        decided_at=decided_at, exit_at=fill.at, exit_price=fill.bid, exit_reason=str(reason), gross=gross, fees=fees,
        net=gross - fees, hold_min=(fill.at - pred.cycle_at).total_seconds() / 60.0, fill_lag_s=lag,
        fill_quote_age_s=fill.quote_age_s, **common)


def _usable_theta(theta: float | None) -> float | None:
    value = _number(theta)
    return value if value is not None and value < 0.0 else None


def _long_term_profile(values: Mapping[str, object]):
    """The ``LongTermProfile`` of the dials, built by the live reader (``profile_from_config``): never a copy of its rules."""
    from tbot.paper_trading.compute.long_term import profile_from_config

    return profile_from_config(values)


def flat_net(pred: shadow_db.PredictionRow) -> float | None:
    """The one-hour grade's money after the SAME fees the ladder grade pays, or ``None`` when the row has no one-hour grade.

    ``resolve_due`` charges no fee; the comparison column does, so the two differ in the exit and not in the bill."""
    if pred.resolution not in ("WIN", "LOSS") or pred.exit_price is None or pred.entry_price is None:
        return None
    day = market_date(pred.exit_at) if pred.exit_at is not None and pred.exit_at.tzinfo is not None else pred.market_date
    buy, sell = round_trip_fees(day, pred.quantity, pred.exit_price)
    return (pred.exit_price - pred.entry_price) * 100.0 * pred.quantity - buy - sell


# ------------------------------------------------------------------------------------------------------- windows
@dataclass(frozen=True, slots=True)
class _Window:
    """A row shaped the way the review's sweep reads one: ``resolve_after`` is where the hold really ended."""

    cycle_at: dt.datetime
    resolve_after: dt.datetime
    signal: str
    occ_symbol: str
    table: str
    id: int
    net: float | None


def ladder_windows(pairs: Iterable[tuple[shadow_db.PredictionRow, LadderGrade]]) -> list[_Window]:
    """The non-overlapping windows of the rows' REAL holds: the sweep of the review (its total order, so a tie is settled by
    the rows and not by the load order) over ``[cycle_at, exit_at)``. A row with no sale is not a window."""
    from tbot.research.eod_review import independent_rows_in_total_order

    windows = [_Window(cycle_at=pred.cycle_at, resolve_after=grade.exit_at, signal=pred.signal or "",
                       occ_symbol=pred.occ_symbol, table=pred.table, id=pred.id, net=grade.net)
               for pred, grade in pairs if grade.exit_at is not None and grade.net is not None]
    return independent_rows_in_total_order(windows)


def one_hour_windows(rows: Iterable[shadow_db.PredictionRow]) -> list[shadow_db.PredictionRow]:
    """The windows of the one-hour hold (``wl0``): the same sweep over the graded rows as the ledger holds them."""
    from tbot.research.eod_review import independent_rows_in_total_order

    return independent_rows_in_total_order([r for r in rows if r.resolution in ("WIN", "LOSS")])


def stream_kind(pred: shadow_db.PredictionRow) -> str:
    """``mirror`` for the desk's row of the OPPOSITE bet (found by name, as the review's own readers find it), else the
    review's own kind (:func:`tbot.research.eod_review.kind_of_row`: ``what_if`` for a counterfactual signal, a row a risk rule
    refused and EVERY ``long_term_prediction`` row, ``shadow`` otherwise): one definition, imported when called. The three kinds
    are never added."""
    if "_inverted_below_bar" in (pred.signal or ""):
        return "mirror"
    from tbot.research.eod_review import kind_of_row

    return kind_of_row(pred)


# ---------------------------------------------------------------------------------------- the real lots (fidelity)
@dataclass(frozen=True, slots=True)
class RealLot:
    """One real (paper) ``long_term`` round trip, from the order ledger's fills. ``net`` is after both fills' fees."""

    occ_symbol: str
    quantity: int
    opened_at: dt.datetime
    """The entry order's own clock (the cycle's ``now``): the instant a prediction row's ``cycle_at`` is matched to."""
    filled_at: dt.datetime
    entry_price: float
    closed_at: dt.datetime
    exit_price: float
    net: float
    exit_reason: str | None
    manual: bool
    """The operator's Sell closed it: not the rule's exit, left out of the rule's fidelity."""


_REAL_LOTS_SQL = (
    "SELECT f.fill_id, f.order_id, c.occ_symbol, f.qty, f.price, f.fees, f.filled_at, "
    "       (SELECT e.occurred_at FROM order_events e WHERE e.order_id = f.order_id AND e.seq = 0) AS ordered_at, "
    "       (SELECT json_extract(e.payload_json, '$.meta.reason') FROM order_events e "
    "         WHERE e.order_id = f.order_id AND e.seq = 0 AND json_valid(e.payload_json)) AS reason "
    "  FROM long_term_fills f JOIN option_contract c ON c.contract_id = f.contract_id "
    " WHERE f.filled_at >= ? ORDER BY f.filled_at, f.fill_id")


def _aware(raw: object) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else None


def real_lots(conn, *, since: dt.date) -> list[RealLot]:
    """The real ``long_term`` round trips whose entry filled on or after ``since`` (Eastern date), from the order ledger.

    Fills are paired first in, first out per contract, one entry to one exit of the same quantity; anything else is left
    out (this is a fidelity sample, not a book). ``conn`` is read only (the caller opens it ``mode=ro``) and is only ever
    asked ``SELECT``. A fill with no readable clock is skipped."""
    start = dt.datetime.combine(since, dt.time(0), tzinfo=ET).astimezone(dt.UTC).isoformat()
    open_entries: dict[str, list[tuple]] = {}
    lots: list[RealLot] = []
    for rec in conn.execute(_REAL_LOTS_SQL, (start,)).fetchall():
        _fill_id, _order_id, occ, qty, price, fees, filled, ordered, reason = tuple(rec)
        filled_at, ordered_at = _aware(filled), _aware(ordered)
        if filled_at is None or ordered_at is None or not qty or price is None:
            continue
        if qty > 0:
            open_entries.setdefault(occ, []).append((ordered_at, filled_at, float(price), float(fees or 0.0), int(qty)))
            continue
        queue = open_entries.get(occ) or []
        if not queue or queue[0][4] != -int(qty):
            continue
        opened_at, entry_filled, entry_price, entry_fees, quantity = queue.pop(0)
        net = (float(price) - entry_price) * 100.0 * quantity - entry_fees - float(fees or 0.0)
        lots.append(RealLot(occ_symbol=occ, quantity=quantity, opened_at=opened_at, filled_at=entry_filled,
                            entry_price=entry_price, closed_at=filled_at, exit_price=float(price), net=net,
                            exit_reason=None if reason is None else str(reason), manual=reason == "operator_manual"))
    return lots


def match_lots(lots: Iterable[RealLot], rows: Iterable[shadow_db.PredictionRow]
               ) -> list[tuple[RealLot, shadow_db.PredictionRow]]:
    """``(lot, the prediction row it was bought from)``: the same contract, the row's ``cycle_at`` within
    :data:`ENTRY_MATCH_TOLERANCE_S` of the entry order's clock, the nearest first, one row to one lot (LEARN-3's rule)."""
    pool = sorted(rows, key=lambda r: r.cycle_at)
    taken: set[int] = set()
    pairs = []
    for lot in sorted(lots, key=lambda lot_: lot_.opened_at):
        best = None
        for index, row in enumerate(pool):
            if index in taken or row.occ_symbol != lot.occ_symbol:
                continue
            gap = abs((row.cycle_at - lot.opened_at).total_seconds())
            if gap <= ENTRY_MATCH_TOLERANCE_S and (best is None or gap < best[0]):
                best = (gap, index)
        if best is not None:
            taken.add(best[1])
            pairs.append((lot, pool[best[1]]))
    return pairs


_FILLED_ENTRY_ORDERS_SQL = (
    "SELECT e.order_id, c.occ_symbol, e.occurred_at FROM fill f "
    "JOIN order_events e ON e.order_id = f.order_id AND e.seq = 0 "
    "JOIN option_contract c ON c.contract_id = f.contract_id "
    "WHERE f.qty > 0 AND json_valid(e.payload_json) AND json_extract(e.payload_json, '$.meta.strategy') = 'long_term'")


def filled_entry_keys(conn, rows: Iterable[shadow_db.PredictionRow]) -> set[tuple[str, int]]:
    """``{(table, id)}`` of the ``long_term_prediction`` rows that had a FILLED ENTRY ORDER: LEARN-3's own rule
    (``tbot.learning.tier_promotion._split_by_filled_entry``, held equal to it by a test): an order of the strategy
    (``meta.strategy``) with an entry fill, the same contract, its clock within :data:`ENTRY_MATCH_TOLERANCE_S` of the row's
    ``cycle_at``, the nearest first, one order to one row (one order is one entry however many partial fills it has).

    A row of another table has no entry order and is never in the answer. ``conn`` is read only and is only asked ``SELECT``;
    a ledger that cannot be read raises ``sqlite3.Error`` (the caller says "unknown", never zero)."""
    orders: dict[str, list[dt.datetime]] = {}
    seen: set[str] = set()
    for order_id, occ, occurred in conn.execute(_FILLED_ENTRY_ORDERS_SQL).fetchall():
        if order_id in seen:
            continue
        seen.add(order_id)
        at = _aware(occurred)
        if at is not None:
            orders.setdefault(occ, []).append(at)
    keys: set[tuple[str, int]] = set()
    wanted = (row for row in rows if row.table == shadow_db.LONG_TERM_PREDICTION_TABLE)
    for row in sorted(wanted, key=lambda r: r.cycle_at):
        candidates = orders.get(row.occ_symbol, [])
        best = None
        for index, at in enumerate(candidates):
            gap = abs((at - row.cycle_at).total_seconds())
            if gap <= ENTRY_MATCH_TOLERANCE_S and (best is None or gap < best[0]):
                best = (gap, index)
        if best is not None:
            del candidates[best[1]]
            keys.add((row.table, row.id))
    return keys


@dataclass(frozen=True, slots=True)
class Fidelity:
    """The replay against the real lots whose exit was the rule's own. Hindsight, one regime, a small sample."""

    lots: int
    """Rule-exit lots with a ladder grade (``wl2`` net known)."""
    manual: int
    """Real lots the operator sold by hand: left out of every figure below."""
    ungraded: int
    """Rule-exit lots the ladder could not grade (unknown)."""
    mean_abs_error: float | None
    median_abs_error: float | None
    max_abs_error: float | None
    within: int
    """Lots whose ladder net is within $15 of the real net."""
    same_sign: int
    same_reason: int
    sum_real: float
    sum_ladder: float
    with_one_hour: int
    """Of those lots, how many have a one-hour grade (the second block is over them)."""
    one_hour_mean_abs_error: float | None
    one_hour_within: int
    one_hour_same_sign: int
    ladder_mean_abs_error_same_lots: float | None
    ladder_within_same_lots: int
    ladder_same_sign_same_lots: int


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)


def fidelity(triples: Iterable[tuple[RealLot, shadow_db.PredictionRow, LadderGrade]]) -> Fidelity:
    """How close the ladder grade lands to the real net, lot by lot, beside the one-hour grade on the same lots."""
    manual = ungraded = 0
    graded: list[tuple[RealLot, shadow_db.PredictionRow, LadderGrade]] = []
    for lot, row, grade in triples:
        if lot.manual:
            manual += 1
        elif grade.net is None:
            ungraded += 1
        else:
            graded.append((lot, row, grade))
    errors = [abs(g.net - lot.net) for lot, _r, g in graded]                       # type: ignore[operator]
    both = [(lot, flat_net(row), g) for lot, row, g in graded if flat_net(row) is not None]
    flat_errors = [abs(flat - lot.net) for lot, flat, _g in both]                  # type: ignore[operator]
    same_errors = [abs(g.net - lot.net) for lot, _flat, g in both]                 # type: ignore[operator]
    return Fidelity(
        lots=len(graded), manual=manual, ungraded=ungraded,
        mean_abs_error=statistics.fmean(errors) if errors else None,
        median_abs_error=statistics.median(errors) if errors else None,
        max_abs_error=max(errors) if errors else None,
        within=sum(1 for e in errors if e <= PASS_USD),
        same_sign=sum(1 for lot, _r, g in graded if _sign(g.net) == _sign(lot.net)),     # type: ignore[arg-type]
        same_reason=sum(1 for lot, _r, g in graded if g.exit_reason == lot.exit_reason),
        sum_real=sum(lot.net for lot, _r, _g in graded),
        sum_ladder=sum(g.net for _l, _r, g in graded),                                   # type: ignore[misc]
        with_one_hour=len(both),
        one_hour_mean_abs_error=statistics.fmean(flat_errors) if flat_errors else None,
        one_hour_within=sum(1 for e in flat_errors if e <= PASS_USD),
        one_hour_same_sign=sum(1 for lot, flat, _g in both if _sign(flat) == _sign(lot.net)),   # type: ignore[arg-type]
        ladder_mean_abs_error_same_lots=statistics.fmean(same_errors) if same_errors else None,
        ladder_within_same_lots=sum(1 for e in same_errors if e <= PASS_USD),
        ladder_same_sign_same_lots=sum(1 for lot, _flat, g in both if _sign(g.net) == _sign(lot.net)))  # type: ignore[arg-type]


# ----------------------------------------------------------------------------------------------- the stream summary
@dataclass(frozen=True, slots=True)
class StreamSummary:
    """One stream (a prediction table, a signal, a kind and whether the risk rules allowed it) graded both ways. Streams are
    never added to each other, and a stream's nets are sums of ROWS that overlap in time: the windows count the independent ones."""

    table: str
    signal: str
    kind: str
    risk_allowed: bool
    complete_ladder: bool
    omissions: tuple[str, ...]
    """What the replay of this stream leaves out of the strategy's exit (empty for the complete ladder)."""
    rows: int
    one_hour_graded: int
    one_hour_wins: int
    one_hour_net: float
    ladder_graded: int
    measured: int
    modelled: int
    unknown: int
    ladder_wins: int
    ladder_net: float
    both: int
    """Rows graded both ways: the base of ``same_sign`` and ``mean_abs_diff``."""
    same_sign: int
    mean_abs_diff: float | None
    median_hold_min: float | None
    windows_one_hour: int
    windows_ladder: int
    reasons: tuple[tuple[str, int], ...]
    unknown_whys: tuple[tuple[str, int], ...]
    entry_stale: int
    """Rows with a net whose entry rests on a quote older than ``fresh_s`` or of unknown age."""
    fresh_s: float | None
    stands_for_an_order: bool
    """True for a ``long_term_prediction`` stream: its rows stand for an entry order (LEARN-3); a shadow row places none."""
    filled_entries: int | None
    """How many rows had a filled entry order (``None``: not read, unknown, never zero; also ``None`` for a shadow stream)."""
    filled_one_hour_graded: int | None
    filled_one_hour_wins: int | None
    filled_one_hour_net: float | None
    filled_ladder_graded: int | None
    filled_ladder_wins: int | None
    filled_ladder_net: float | None
    """The subtotals of the rows a lot was bought from (``None`` when ``filled_entries`` is)."""


def summarise_streams(pairs: Iterable[tuple[shadow_db.PredictionRow, LadderGrade]], *,
                      filled_entry_keys: Collection[tuple[str, int]] | None = None) -> list[StreamSummary]:
    """One :class:`StreamSummary` for each ``(table, signal, kind, risk_allowed)`` among ``pairs``, in that order: an allowed
    and a refused row of one signal are two streams (their money is never added), and so are the desk's plain and mirror rows.
    The one-hour columns are the ledger's own grade after the fees the ladder pays (:func:`flat_net`); a row with no sale has
    no ladder net and adds nothing to the ladder's money (it is counted as ``unknown``, never as a zero).

    ``filled_entry_keys`` (:func:`filled_entry_keys`) says which ``long_term_prediction`` rows had a filled entry order; with it
    a ``long_term`` stream also carries the count and the subtotals of those rows. ``None`` is "not read": unknown."""
    groups: dict[tuple[str, str, str, bool], list[tuple[shadow_db.PredictionRow, LadderGrade]]] = {}
    for pred, grade in pairs:
        groups.setdefault((pred.table, pred.signal or "", stream_kind(pred), bool(pred.risk_allowed)), []).append((pred, grade))
    out = []
    for (table, signal, kind, allowed), items in sorted(groups.items()):
        graded = [(p, g) for p, g in items if g.net is not None]
        flats = [(p, flat_net(p)) for p, _g in items]
        flats_known = [(p, f) for p, f in flats if f is not None]
        both = [(f, g.net) for (p, g), (_p2, f) in zip(items, flats, strict=True) if f is not None and g.net is not None]
        diffs = [abs(g_net - f) for f, g_net in both]
        holds = [g.hold_min for _p, g in graded if g.hold_min is not None]
        reasons: dict[str, int] = {}
        for _p, g in graded:
            reasons[g.exit_reason or "?"] = reasons.get(g.exit_reason or "?", 0) + 1
        whys: dict[str, int] = {}
        for _p, g in items:
            if g.net is None:
                key = (g.unknown_why or "no reason given").split(" (")[0]
                whys[key] = whys.get(key, 0) + 1
        complete = items[0][1].complete_ladder
        omissions: tuple[str, ...] = ()
        if not complete:
            from tbot.research.eod_review import strategy_of_row

            omissions = (*SHARED_LADDER_OMISSIONS, *(MACD_RSI_OMISSIONS if strategy_of_row(items[0][0]) == "macd_rsi" else ()))
        bounds = sorted({b for _p, g in graded if (b := _fresh_bound(g)) is not None})
        stands = table == shadow_db.LONG_TERM_PREDICTION_TABLE
        filled = ([(p, g) for p, g in items if (p.table, p.id) in filled_entry_keys]
                  if stands and filled_entry_keys is not None else None)
        filled_flats = None if filled is None else [f for p, _g in filled if (f := flat_net(p)) is not None]
        filled_graded = None if filled is None else [g for _p, g in filled if g.net is not None]
        out.append(StreamSummary(
            table=table, signal=signal, kind=kind, risk_allowed=allowed, complete_ladder=complete, omissions=omissions,
            rows=len(items), one_hour_graded=len(flats_known), one_hour_wins=sum(1 for _p, f in flats_known if f > 0),
            one_hour_net=sum(f for _p, f in flats_known), ladder_graded=len(graded),
            measured=sum(1 for _p, g in items if g.basis == BASIS_MEASURED),
            modelled=sum(1 for _p, g in items if g.basis == BASIS_MODELLED),
            unknown=sum(1 for _p, g in items if g.basis == BASIS_UNKNOWN),
            ladder_wins=sum(1 for _p, g in graded if g.net > 0), ladder_net=sum(g.net for _p, g in graded),
            both=len(both), same_sign=sum(1 for f, g_net in both if _sign(f) == _sign(g_net)),
            mean_abs_diff=statistics.fmean(diffs) if diffs else None,
            median_hold_min=statistics.median(holds) if holds else None,
            windows_one_hour=len(one_hour_windows(p for p, _g in items)), windows_ladder=len(ladder_windows(items)),
            reasons=tuple(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
            unknown_whys=tuple(sorted(whys.items(), key=lambda kv: (-kv[1], kv[0]))),
            entry_stale=sum(1 for _p, g in graded if entry_quote_stale(g)), fresh_s=bounds[0] if bounds else None,
            stands_for_an_order=stands, filled_entries=None if filled is None else len(filled),
            filled_one_hour_graded=None if filled_flats is None else len(filled_flats),
            filled_one_hour_wins=None if filled_flats is None else sum(1 for f in filled_flats if f > 0),
            filled_one_hour_net=None if filled_flats is None else sum(filled_flats),
            filled_ladder_graded=None if filled_graded is None else len(filled_graded),
            filled_ladder_wins=None if filled_graded is None else sum(1 for g in filled_graded if g.net > 0),
            filled_ladder_net=None if filled_graded is None else sum(g.net for g in filled_graded)))
    return out


def _usd(value: float | None) -> str:
    return "unknown" if value is None else f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def stream_lines(summaries: Sequence[StreamSummary]) -> list[str]:
    """The streams as text: each graded both ways, side by side, never added. Every figure is hindsight on recorded rows. A
    stream's nets are sums of ALL its rows, which overlap in time: they are labelled so, beside the windows line."""
    lines = [f"Streams: {CONTROL_VERSION} is the one-hour grade after the same fees, {GRADER_VERSION} is the strategy's own "
             "exit replayed on the recorded book (decide on one observation, sell at the bid of the next). All of it is hindsight "
             "on recorded rows, before the venue's own fills; the two grades and the streams are never added. A net below is "
             "the sum of every row of its stream, and the rows of one stream overlap in time: it is not the money of independent "
             "trades (the independent windows line counts those)."]
    for s in summaries:
        ladder_note = ("complete ladder" if s.complete_ladder else
                       "PARTIAL ladder: " + "; ".join(s.omissions) + ": a direction, not a number")
        head = f"  rows {s.rows}"
        if s.stands_for_an_order:
            head += ("; whether a filled entry order followed is unknown (the order ledger was not read)"
                     if s.filled_entries is None else
                     f"; {s.filled_entries} of {s.rows} rows had a filled entry order (LEARN-3); the others are what-ifs "
                     "that no order followed")
        bound = "the freshness bound" if s.fresh_s is None else f"{s.fresh_s:g} s"
        lines += [
            "",
            f"{s.table} / {s.signal} ({s.kind}; risk_allowed {'true' if s.risk_allowed else 'false'}; {ladder_note})",
            head,
            f"  entry quote older than {bound} or of unknown age on {s.entry_stale} of the {s.ladder_graded} graded rows",
            f"  {CONTROL_VERSION}: graded {s.one_hour_graded}, wins {s.one_hour_wins}, net {_usd(s.one_hour_net)}"
            f" | {GRADER_VERSION}: graded {s.ladder_graded} (measured {s.measured}, modelled {s.modelled}, unknown "
            f"{s.unknown}), wins {s.ladder_wins}, net {_usd(s.ladder_net)}  [sums of overlapping rows]",
        ]
        if s.filled_entries:
            lines.append(
                f"  of the {s.filled_entries} rows with a filled entry order (the rows a real lot was bought from; the figure "
                f"to read for what was traded, with the fidelity block): {CONTROL_VERSION}: graded {s.filled_one_hour_graded}, "
                f"wins {s.filled_one_hour_wins}, net {_usd(s.filled_one_hour_net)} | {GRADER_VERSION}: graded "
                f"{s.filled_ladder_graded}, wins {s.filled_ladder_wins}, net {_usd(s.filled_ladder_net)}")
        lines += [
            f"  same sign as {CONTROL_VERSION} on {s.same_sign} of {s.both} rows graded both ways; mean difference "
            f"{_usd(s.mean_abs_diff).lstrip('+')}; median hold {'unknown' if s.median_hold_min is None else f'{s.median_hold_min:.1f} min'}",
            f"  independent windows: {CONTROL_VERSION} {s.windows_one_hour}, {GRADER_VERSION} {s.windows_ladder}",
            "  exits: " + (", ".join(f"{reason} {n}" for reason, n in s.reasons) or "none"),
        ]
        if s.unknown_whys:
            lines.append("  no sale (unknown, not zero): " + "; ".join(f"{n} x {why}" for why, n in s.unknown_whys[:3]))
    return lines


def fidelity_lines(f: Fidelity) -> list[str]:
    """The fidelity block as text. Counts, never a percentage: a few lots of one regime support no rate."""
    head = ("Fidelity against the real long_term lots whose exit was the rule's own (hindsight; one regime, one vendor; "
            "a small sample)")
    if f.lots == 0:
        return [head, f"  no lot to compare ({f.manual} sold by hand, {f.ungraded} the ladder could not grade)"]

    def money(value: float | None) -> str:
        return "unknown" if value is None else f"${value:,.2f}"

    return [
        head,
        f"  lots with a {GRADER_VERSION} grade: {f.lots} (the operator sold {f.manual} by hand: left out; {f.ungraded} the "
        "ladder could not grade)",
        f"  {GRADER_VERSION} net against the real net: mean error {money(f.mean_abs_error)}, median "
        f"{money(f.median_abs_error)}, largest {money(f.max_abs_error)}; within ${PASS_USD:.0f} on {f.within} of {f.lots}; "
        f"same sign {f.same_sign} of {f.lots}; same exit reason {f.same_reason} of {f.lots}",
        f"  sum of the real nets {_usd(f.sum_real)}, of the {GRADER_VERSION} nets {_usd(f.sum_ladder)}",
        f"  on the {f.with_one_hour} lots that also have a {CONTROL_VERSION} grade: {GRADER_VERSION} mean error "
        f"{money(f.ladder_mean_abs_error_same_lots)}, within ${PASS_USD:.0f} on {f.ladder_within_same_lots} of "
        f"{f.with_one_hour}, same sign {f.ladder_same_sign_same_lots} of {f.with_one_hour}; {CONTROL_VERSION} mean error "
        f"{money(f.one_hour_mean_abs_error)}, within ${PASS_USD:.0f} on {f.one_hour_within} of {f.with_one_hour}, same sign "
        f"{f.one_hour_same_sign} of {f.with_one_hour}",
    ]

