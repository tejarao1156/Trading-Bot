"""The F2 entry gate of ``long_term`` (G-W, 6 Dec 2026): when ``long_term`` may buy.

**What it is.** The operator's new rule (R-D's pre-registered F2, with the timeframes 1, 5 and 15 minutes and the F2-d choice of
prior days; the pure rule is :mod:`tbot.paper_trading.compute.multi_tf_rule`, its two data inputs are
:mod:`tbot.paper_trading.data.multi_tf_inputs`) runs INSIDE ``long_term`` as a gate on its own buy. ``long_term`` keeps its name,
its tables, its picker, its exits and its money limits (R2 to R23). Only the decision to buy changes: a ``long_term`` buy is built
only when this gate says ``buy``. It is called from ONE place, ``tbot.app._long_term_intents``, before the picker, and it never
builds an order.

**The setting.** ``long_term_entry_gate``: ``multi_tf`` (the default: this gate decides) or ``legacy_1m`` (the old one-minute rule,
which the operator STOPPED on 6 Dec 2026; it is not the way to stop buying: ``long_term_mode`` = ``shadow`` is, from the next cycle,
with no restart). A value that is neither word, or no value at all (a hand-built mapping), reads ``multi_tf``: **unknown restrains**,
because the gate only refuses. There is no rollback row for this key on purpose (a row for ``legacy_1m`` would be a rollback to the
rule he stopped), and no prod pin (``long_term`` is pinned off on a prod profile).

**Fail closed, everywhere.** The gate says ``buy`` only on a full pass. Every other case is ``buy=False`` with a reason: no runtime
(``inputs_not_wired``), a bar book that is not ``on`` (``bars_off``) or gave no usable series (``bars_unusable``), a buy already made
today (``already_bought_today``: F2's one buy a day, in this code and not only in a settings row), inputs that are not for today's
Eastern date (``inputs_stale``), any fault (``fault:<Class>``), a verdict that is not a pass, and a pass whose side is not the side
``long_term``'s own direction read gave (``side_mismatch``). Outside today's exchange session the gate is silent (no note).

**The inputs** (:class:`EntryGateRuntime`) are prepared once per Eastern date, from the session's open, by ``Application``'s own step
before the tick (never inside ``Engine.tick``), and the daily closes for D2 are taken from the hourly daily-history fetch the bot
already makes (``get_regime``): this module sends no request and reads no file by itself. Two bounded retries (G-W fix round 1): while D2 is
unknown only because the newest daily row is older than the previous session, the next daily-history fetch is due 5 minutes later instead of an
hour, from 06:00 ET to the end of the buy window, at most 12 extra fetches for an Eastern date (``daily_retry_wanted``, asked by ``get_regime``
through ``tbot.app._gate_daily_retry_due``); and if the first build of the prior sessions raises, ``prepare`` tries again after 5 minutes, at
most 6 times for an Eastern date. Both leave the rest unchanged, and the gate refuses (``inputs_stale``) while there are no inputs.

**Not claimed.** Any edge. R-D's own figures for this rule (F2, 1-, 5- and 15-minute bars; ``RD/REPORT.md`` section 5): +8.9 bp gross a
trade on its training years (388 trades) and +5.7 bp gross on its validation years (306 trades). Both are under the round-trip cost: about
-5.7 bp a day net on training and -8.7 bp a day net on validation, at a 25 bp cost. On 20 recent trades the partial rule (the volatility
label was unknown there) made +13.5 bp a day net at 25 bp: that is insufficient, not a finding. This module says when the rule's conditions
hold. It is paper only in effect (``long_term`` is pinned off on a prod profile), and not locked to paper in code.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.compute.timeto import market_date
from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import multi_tf_rule as rule
from tbot.paper_trading.data import multi_tf_inputs as inputs

log = logging.getLogger(__name__)

__all__ = [
    "ENTRY_GATE_KEY",
    "ENTRY_GATE_VALUES",
    "FAILED_PREFIX",
    "GATE_LEGACY_1M",
    "GATE_MULTI_TF",
    "NOTE_PREFIX",
    "EntryGateRuntime",
    "GateDecision",
    "GateInputs",
    "entry_gate_mode",
    "entry_gate_verdict",
]

ENTRY_GATE_KEY = "long_term_entry_gate"
GATE_MULTI_TF = "multi_tf"
GATE_LEGACY_1M = "legacy_1m"
ENTRY_GATE_VALUES = (GATE_MULTI_TF, GATE_LEGACY_1M)
"""The values the key may hold, from ANY source. The default (first) is ``multi_tf``."""

NOTE_PREFIX = "F2 gate: "
"""The stem of a routine note (after the strategy's own ``long_term: ``): a refusal and a pass. On both note lists."""
FAILED_PREFIX = "F2 GATE FAILED"
"""The stem of a fault in the gate's own code. NOT on a note list: a fault is drawn red and filed ``STAGE_ERROR``."""

NOTE_MAX_CHARS = 900
"""A note is at most this long (the refusal row keeps 1,000 characters; a note of exactly 1,000 reads as clipped)."""
MAX_BUYS_PER_DAY = 1
"""F2's one buy a day. Held here as well as in ``long_term_max_fires_per_day``: it does not depend on a settings row."""

EARLY_RETRY_S = 300.0
"""While D2 is unknown only because the newest daily row is older than the previous session, the next daily-history fetch is due this many seconds
after the last one instead of an hour (G-W fix round 1, F5)."""
EARLY_RETRY_MAX_PER_DAY = 12
"""At most this many extra daily-history fetches for one Eastern date."""
EARLY_RETRY_FROM = dt.time(6, 0)
"""The early retry starts at 06:00 ET (the bot's own restart time)."""
PRIOR_RETRY_S = 300.0
"""After a fault in the first build of the prior sessions the next try is due this many seconds later (G-W fix round 1, F6)."""
PRIOR_RETRY_MAX_PER_DAY = 6
"""At most this many more tries after the first one, for one Eastern date."""

_BAD_VALUE_SAID: set[str] = set()


# ----------------------------------------------------------------------------------------------- the setting
def entry_gate_mode(config: Mapping[str, Any] | None) -> str:
    """``multi_tf`` or ``legacy_1m``. Only the exact word ``legacy_1m`` reads legacy. A missing key, a missing configuration or any other
    value reads ``multi_tf`` (unknown restrains), with one ERROR for a value that is present and unreadable. Never raises."""
    try:
        if config is None or ENTRY_GATE_KEY not in config:
            return GATE_MULTI_TF
        value = config[ENTRY_GATE_KEY]
    except Exception:
        return GATE_MULTI_TF
    if value == GATE_LEGACY_1M and isinstance(value, str):
        return GATE_LEGACY_1M
    if value == GATE_MULTI_TF and isinstance(value, str):
        return GATE_MULTI_TF
    marker = repr(value)
    if marker not in _BAD_VALUE_SAID:
        _BAD_VALUE_SAID.add(marker)
        log.error("%s=%r is not one of %s; read as %r (the gate only refuses)", ENTRY_GATE_KEY, value,
                  list(ENTRY_GATE_VALUES), GATE_MULTI_TF)
    return GATE_MULTI_TF


# ----------------------------------------------------------------------------------------------- types
@dataclass(frozen=True, slots=True)
class GateDecision:
    """What the gate says this cycle. ``note`` is the routine text (None: say nothing), ``record`` is the JSON-safe dict that goes
    into ``meta["long_term"]["rule"]`` on a buy (None otherwise)."""

    buy: bool
    reason: str
    note: str | None = None
    record: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class GateInputs:
    """The prepared inputs for ONE Eastern date: the prior sessions (one tuple, built once, the same object every cycle), the D2 result
    and what was chosen, for the record."""

    day: dt.date
    prior: tuple[rule.SessionBars, ...]
    d2: inputs.D2Result
    info: Mapping[str, Any]


@dataclass(slots=True)
class _DayState:
    day: dt.date
    prior: tuple[rule.SessionBars, ...] | None = None
    info: dict[str, Any] = field(default_factory=dict)
    d2: inputs.D2Result | None = None
    d2_version: int = -1
    inputs_line_said: bool = False
    passes: int = 0
    first_pass_t: str | None = None
    prior_failures: int = 0
    prior_retry_at: dt.datetime | None = None


def _unknown_d2(reason: str) -> inputs.D2Result:
    return inputs.D2Result(inputs.UNKNOWN, None, None, None, None, None, 0, None, reason)


# ----------------------------------------------------------------------------------------------- the runtime
class EntryGateRuntime:
    """The gate's memory: today's prepared inputs and the day's pass bookkeeping. ONE object per process, shared by three users: the
    ``get_regime`` hook (``note_daily_closes``), ``Application``'s pre-tick step (``prepare``) and the proposer (``inputs_for``,
    ``note_pass``). In memory only: a restart prepares it again, from the same sets (the open is the fixed ``as_of``)."""

    def __init__(self, loader: Any | None = None) -> None:
        self._loader = loader
        self._lock = threading.Lock()
        self._state: _DayState | None = None
        self._closes: tuple[tuple, dt.datetime] | None = None
        self._closes_version = 0
        self._extra: dict[dt.date, int] = {}
        self._hook_key: tuple | None = None

    # -- the daily closes (the hourly fetch of get_regime) --
    def note_daily_closes(self, rows: Sequence, *, fetched_at: dt.datetime) -> None:
        """Keep the dated closes the daily-history fetch just returned, and WHEN it was fetched. Sends nothing. Writes ONE INFO line for each
        change of the state (the newest row's date, the row count, the previous session the gate expects, D2's label or its reason): the
        hourly fetch of an unchanged state writes none. A fault in that line never costs the closes."""
        if fetched_at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")
        kept = tuple(tuple(r) if isinstance(r, (tuple, list)) else r for r in rows)
        with self._lock:
            self._closes = (kept, fetched_at)
            self._closes_version += 1
        try:
            self._say_closes_state(kept, fetched_at)
        except Exception:
            log.exception("multi_tf gate: the daily-closes line could not be written; the closes are kept")

    def _say_closes_state(self, rows: tuple, fetched_at: dt.datetime) -> None:
        day = market_date(fetched_at)
        newest = _newest_row_date(rows, day)
        prev = _previous_session_date(day)
        d2 = self._d2_from(day)
        key = (newest, len(rows), prev, d2.label, d2.reason if not d2.known else None)
        if key == self._hook_key:
            return
        self._hook_key = key
        log.info("multi_tf gate: daily closes noted at %s ET: newest row %s, %d rows, previous session %s, D2 %s",
                 f"{fetched_at.astimezone(ET):%Y-%m-%d %H:%M}", newest.isoformat() if newest else "none", len(rows),
                 prev.isoformat() if prev else "unknown", _d2_text(d2)[:300])

    # -- the early retry of the daily-history fetch (F5) --
    def daily_retry_wanted(self, now: dt.datetime) -> bool:
        """True while D2 is unknown only because the newest daily row is older than the previous session AND the clock is inside the early
        window AND fewer than ``EARLY_RETRY_MAX_PER_DAY`` extra fetches were made for this Eastern date. The window is 06:00 ET to the gate's
        own last buy minute (the close minus ``CUT_BEFORE_CLOSE_MIN``, from the exchange calendar), on a trading day only. The caller adds the
        5-minute spacing. Never raises: any fault says False (the normal hourly cadence stays)."""
        try:
            if now.tzinfo is None:
                return False
            day = market_date(now)
            session = session_for(day)
            if session is None:
                return False
            local = now.astimezone(ET)
            if local.time() < EARLY_RETRY_FROM or now >= session.close - dt.timedelta(minutes=rule.CUT_BEFORE_CLOSE_MIN):
                return False
            with self._lock:
                closes = self._closes
                used = self._extra.get(day, 0)
            if closes is None or used >= EARLY_RETRY_MAX_PER_DAY:
                return False
            newest = _newest_row_date(closes[0], day)
            prev = _previous_session_date(day)
            if newest is None or prev is None:
                return False
            return newest < prev
        except Exception:
            return False

    def note_extra_daily_fetch(self, now: dt.datetime) -> None:
        """Count one extra daily-history fetch for the Eastern date of ``now``. Only the newest date is kept."""
        day = market_date(now)
        with self._lock:
            self._extra = {day: self._extra.get(day, 0) + 1}

    # -- the pre-tick step --
    def prepare(self, at: dt.datetime) -> None:
        """Prepare today's inputs once, from the session's open, and keep D2 up to date. Does nothing before the open, at or after the
        close and on a closed day. Never raises. The prior sessions are read ONCE per Eastern date with ``as_of`` = the session's open:
        a restart in the middle of the day reads the same sets, and a hole the bot refills at 09:31 is not used that day."""
        try:
            day = market_date(at)
            session = session_for(day)
            if session is None or not (session.open <= at < session.close):
                return
            with self._lock:
                st = self._state
                if st is None or st.day != day:
                    st = self._state = _DayState(day)
            if st.prior is None and self._prior_try_due(st, at):
                try:
                    self._build_prior(st, at, session)
                except Exception:
                    st.prior_failures += 1
                    st.prior_retry_at = at + dt.timedelta(seconds=PRIOR_RETRY_S)
                    left = PRIOR_RETRY_MAX_PER_DAY - (st.prior_failures - 1)
                    log.exception("multi_tf gate: building the prior sessions failed (try %d of today); %s", st.prior_failures,
                                  f"the next try is due in {PRIOR_RETRY_S / 60:.0f} minutes ({left} left)" if left > 0
                                  else "no more tries today: the gate refuses until tomorrow")
            self._update_d2(st, day)
            if st.prior is not None and not st.inputs_line_said and st.d2 is not None:
                st.inputs_line_said = True
                log.info("multi_tf gate inputs for %s: %s", day.isoformat(), self._inputs_line(st))
        except Exception:
            log.exception("multi_tf gate: preparing today's inputs failed; the gate refuses until it succeeds")

    @staticmethod
    def _prior_try_due(st: _DayState, at: dt.datetime) -> bool:
        """The first build is due at once. After a FAULT the next try is due ``PRIOR_RETRY_S`` later, at most ``PRIOR_RETRY_MAX_PER_DAY``
        more times; then the date stays without inputs (fail closed). A loader that answers (even with no usable days) is not a fault."""
        if st.prior_failures == 0:
            return True
        if st.prior_failures > PRIOR_RETRY_MAX_PER_DAY:
            return False
        return st.prior_retry_at is None or at >= st.prior_retry_at

    def _build_prior(self, st: _DayState, at: dt.datetime, session) -> None:
        if self._loader is None:
            st.info = {"reason": "no bar book to read the prior sessions from"}
            return
        found = self._loader.prior_sessions(at, as_of=session.open)
        union: dict[dt.date, Any] = {}
        for rec in (*found.usable, *found.first20):
            union.setdefault(rec.day, rec)
        built: list[rule.SessionBars] = []
        for day in sorted(union):
            s = session_for(day)
            if s is None:
                continue
            built.append(rule.SessionBars(s.open, s.close, union[day].bars))
        st.info = {
            "usable_dates": [r.day for r in found.usable],
            "first20_dates": [r.day for r in found.first20],
            "usable_reason": found.usable_reason,
            "first20_reason": found.first20_reason,
            "skipped_usable": [(s.day, s.reason) for s in found.skipped_usable],
            "skipped_first20": [(s.day, s.reason) for s in found.skipped_first20],
        }
        st.prior = tuple(built)

    def _d2_from(self, day: dt.date) -> inputs.D2Result:
        with self._lock:
            closes = self._closes
        if closes is None:
            return _unknown_d2("no daily closes have been fetched yet in this process")
        rows, fetched_at = closes
        prev = _previous_session_close(day)
        if prev is None:
            return _unknown_d2("the exchange calendar has no previous session")
        if fetched_at < prev:
            return _unknown_d2(f"the daily closes were fetched at {fetched_at.astimezone(ET):%Y-%m-%d %H:%M} ET, before the previous "
                               f"session's close ({prev.astimezone(ET):%Y-%m-%d %H:%M} ET): the newest row may be a forming bar")
        return inputs.d2_label(rows, day)

    def _update_d2(self, st: _DayState, day: dt.date) -> None:
        with self._lock:
            version = self._closes_version
        if st.d2 is not None and st.d2_version == version:
            return
        first_time = st.d2 is None
        st.d2_version = version
        new = self._d2_from(day)
        if st.d2 is None or not st.d2.known:
            was_known = st.d2 is not None and st.d2.known
            st.d2 = new
            if new.known and not first_time and not was_known:
                log.info("multi_tf gate: D2 for %s became known: %s", day.isoformat(), _d2_text(new))
        elif new.label != st.d2.label:
            log.warning("multi_tf gate: D2 recomputed on newer daily closes reads %s where the first known label of %s was %s; the first "
                        "label is kept for the day", new.label, day.isoformat(), st.d2.label)

    @staticmethod
    def _inputs_line(st: _DayState) -> str:
        info = st.info
        usable = info.get("usable_dates") or []
        first20 = info.get("first20_dates") or []

        def span(ds):
            return f"{ds[0].isoformat()} to {ds[-1].isoformat()}" if ds else "none"

        skipped = "; ".join(f"{d.isoformat()} ({why})" for d, why in (info.get("skipped_usable") or [])[:6])
        text = (f"{len(usable)} usable prior sessions ({span(usable)}), {len(first20)} with all of 09:30-09:49 ({span(first20)}); "
                f"skipped for the indicators: {skipped or 'none'}; "
                f"{info.get('usable_reason') or info.get('first20_reason') or 'both sets hold 20'}; "
                f"D2 {_d2_text(st.d2) if st.d2 is not None else 'not computed'}")
        return text[:NOTE_MAX_CHARS]

    # -- the proposer's reads --
    def inputs_for(self, day: dt.date) -> GateInputs | None:
        """The prepared inputs, or None when they are not for ``day`` (the Eastern date of the cycle): nothing prepared, a prepare of
        another date, or no D2 result for this date."""
        with self._lock:
            st = self._state
        if st is None or st.day != day or st.prior is None or st.d2 is None:
            return None
        return GateInputs(day, st.prior, st.d2, dict(st.info))

    def note_pass(self, day: dt.date, t_text: str) -> tuple[int, str | None]:
        """Count one passing cycle of ``day``. Returns (passing cycles BEFORE this one, the time of the day's first pass)."""
        with self._lock:
            st = self._state
            if st is None or st.day != day:
                return 0, None
            before = st.passes
            st.passes += 1
            if st.first_pass_t is None:
                st.first_pass_t = t_text
            return before, st.first_pass_t


def _previous_session_date(day: dt.date) -> dt.date | None:
    d = day
    for _ in range(20):
        d -= dt.timedelta(days=1)
        if session_for(d) is not None:
            return d
    return None


def _newest_row_date(rows: Sequence, day: dt.date) -> dt.date | None:
    """The date of the newest daily row BEFORE ``day`` (today's row is a forming bar and is ignored, as D2 ignores it)."""
    best: dt.date | None = None
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            continue
        d = row[0]
        if isinstance(d, dt.datetime):
            if d.tzinfo is None:
                continue
            d = d.astimezone(ET).date()
        if not isinstance(d, dt.date) or d >= day:
            continue
        if best is None or d > best:
            best = d
    return best


def _previous_session_close(day: dt.date) -> dt.datetime | None:
    d = day
    for _ in range(20):
        d -= dt.timedelta(days=1)
        s = session_for(d)
        if s is not None:
            return s.close
    return None


def _d2_text(d2: inputs.D2Result) -> str:
    if not d2.known:
        return f"unknown ({d2.reason})"
    return (f"{d2.label} (rv20 {d2.rv20:.5f}, q33 {d2.q33:.5f}, q67 {d2.q67:.5f}, {d2.n_closes} closes "
            f"{d2.first_date} to {d2.last_date})")


# ----------------------------------------------------------------------------------------------- the verdict
def _safe(value: Any) -> Any:
    """JSON-safe: no NaN, no infinity, no datetime or date object."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value]
    return str(value)


def _clip(text: str) -> str:
    return text if len(text) <= NOTE_MAX_CHARS else text[:NOTE_MAX_CHARS - 3] + "..."


def _tf_text(readings: Sequence[rule.TfReading]) -> str:
    out = []
    for r in readings:
        out.append(f"{r.k}m " + ("ok" if r.passed else f"x:{r.first_failure()}"))
    return ", ".join(out)


def _readings_text(v: rule.Verdict, at: dt.datetime) -> str:
    bits = []
    if v.t is not None:
        side = v.side_name or "no side"
        bits.append(f"t {v.t.astimezone(ET):%H:%M} {side}")
    if v.a_move is not None:
        bits.append(f"move {v.a_move:+.2%}")
    if v.readings:
        bits.append(_tf_text(v.readings))
    bits.append(f"D2 {v.d2_label}")
    if v.d5a_label != "unknown" or v.r20 is not None:
        r20 = "n/a" if v.r20 is None else f"{v.r20:.2%}"
        med = "n/a" if v.r20_median is None else f"{v.r20_median:.2%}"
        bits.append(f"D5a {v.d5a_label} r20 {r20} median {med}")
    else:
        bits.append("D5a unknown")
    if v.t is not None:
        bits.append(f"bar age {max(0.0, (at - v.t).total_seconds()):.0f}s")
    return ", ".join(bits)


def _note(reason: str, v: rule.Verdict | None, at: dt.datetime, extra: str = "") -> str:
    detail = _readings_text(v, at) if v is not None else ""
    if extra:
        detail = f"{extra}; {detail}" if detail else extra
    return _clip(f"{NOTE_PREFIX}{reason}" + (f" ({detail})" if detail else ""))


def _record(v: rule.Verdict, inp: GateInputs, before: int, first_t: str | None) -> dict[str, Any]:
    d2 = inp.d2
    return _safe({
        "version": v.rule_version,
        "d5a_variant": v.d5a_variant,
        "passed": v.passed,
        "reason": v.reason,
        "side": v.side_name,
        "t": v.t,
        "move": v.a_move,
        "readings": [{"k": r.k, "bar_end": r.bar_end, "close": r.close, "vwap": r.vwap, "macd_hist": r.macd_hist, "rsi": r.rsi,
                      "above_open": r.above_open, "above_vwap": r.above_vwap, "macd": r.macd, "rsi_ok": r.rsi_ok}
                     for r in v.readings],
        "d2": {"label": d2.label, "rv20": d2.rv20, "q33": d2.q33, "q67": d2.q67, "first_date": d2.first_date,
               "last_date": d2.last_date, "n_closes": d2.n_closes, "closes_sha256": d2.closes_sha256, "reason": d2.reason},
        "d5a": {"label": v.d5a_label, "r20": v.r20, "median": v.r20_median, "dates": v.prior_dates,
                "skipped": [f"{d.isoformat()}: {why}" for d, why in (inp.info.get("skipped_first20") or [])[:10]]},
        "indicator_dates": v.indicator_dates,
        "indicator_skipped": [f"{d.isoformat()}: {why}" for d, why in (inp.info.get("skipped_usable") or [])[:10]],
        "first_pass_t": first_t,
        "passing_cycles_before": before,
    })


def entry_gate_verdict(config: Mapping[str, Any], runtime: EntryGateRuntime | None, *, bar_mode: str | None,
                       series: Any, at: dt.datetime, direction: str | None,
                       fires_today: Callable[[], int]) -> GateDecision | None:
    """The gate's answer for this cycle, or ``None`` when the switch is ``legacy_1m`` (nothing is evaluated, nothing is read, today's
    exact path). Never raises: any exception is ``buy=False`` with a FAILED note.

    ``series`` is the one-minute tape ``long_term``'s own direction read was made from (the same object: the bar book is not asked
    twice). ``fires_today`` is called only after the switch check, and only when the cycle is inside the session with a usable tape.
    """
    try:
        return _verdict(config, runtime, bar_mode, series, at, direction, fires_today)
    except Exception as exc:
        log.exception("multi_tf gate: the gate raised; no long_term buy this cycle")
        return GateDecision(False, f"fault:{type(exc).__name__}", _clip(f"{FAILED_PREFIX}: {type(exc).__name__}: {exc}"), None)


def _verdict(config, runtime, bar_mode, series, at, direction, fires_today) -> GateDecision | None:
    if entry_gate_mode(config) == GATE_LEGACY_1M:
        return None
    if at.tzinfo is None:
        raise ValueError("the cycle clock must be timezone-aware")
    day = market_date(at)
    session = session_for(day)
    if session is None or not (session.open <= at < session.close):
        return GateDecision(False, "outside_session")
    if runtime is None:
        return GateDecision(False, "inputs_not_wired", _note("inputs_not_wired", None, at, "the gate has no inputs object"))
    if bar_mode != "on":
        return GateDecision(False, "bars_off", _note("bars_off", None, at, f"the Webull bar book is {bar_mode!r}, not 'on'"))
    if series is None or not getattr(series, "bars", None):
        return GateDecision(False, "bars_unusable", _note("bars_unusable", None, at, "the bar book gave no usable one-minute series"))
    fires = fires_today()
    if fires >= MAX_BUYS_PER_DAY:
        return GateDecision(False, "already_bought_today", _note("already_bought_today", None, at, f"{fires} fill(s) today"))
    inp = runtime.inputs_for(day)
    if inp is None:
        return GateDecision(False, "inputs_stale", _note("inputs_stale", None, at, "the prepared inputs are not for today's date"))
    today: list[Bar] = [b for b in series.bars if b.is_regular_session and b.ts.astimezone(ET).date() == day]
    v = rule.evaluate(today, inp.prior, session.open, session.close, at, inp.d2.label)
    if v.reason.startswith("fault:"):
        return GateDecision(False, v.reason, _clip(f"{FAILED_PREFIX}: the rule raised ({v.reason})"), None)
    if not v.passed:
        return GateDecision(False, v.reason, _note(v.reason, v, at))
    t_text = f"{v.t.astimezone(ET):%H:%M}" if v.t is not None else "?"
    before, first_t = runtime.note_pass(day, t_text)
    side_word = "up" if v.side > 0 else "down"
    if direction != side_word:
        return GateDecision(False, "side_mismatch", _note(
            "side_mismatch", v, at, f"the rule says {side_word}, long_term's own direction read says {direction}"))
    record = _record(v, inp, before, first_t)
    return GateDecision(True, "candidate", _note("passed", v, at, f"passing cycle {before + 1} of the day, first at {first_t}"), record)
