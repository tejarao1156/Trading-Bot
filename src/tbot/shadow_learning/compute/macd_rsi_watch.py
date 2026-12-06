"""The pure half of the MACD/RSI watcher: pre-market analysis and the shadow-trade state machine.

**What this is.** The operator (19 Oct 2026): "for each Tesla uh, QQQ and that, just create a page
with these things. And what all trades they are doing, just like the Tesla doing"; "just have a
basic ... main logic and use it for all the different things ... tweak it for each stock"; "In a
market opens, start from the pre-market, do an analysis on MACD, RSI, and what need to be buying";
"Things should be real-time data." The basic main logic is ``tbot.shadow_learning.compute.macd_rsi`` (the core:
``evaluate_bars``, ``exit_reading``, ``read_five``, one ``MacdRsiProfile`` per symbol). This module
USES it, unchanged, beside the live rule, and adds only what a record-only watcher needs around
it. It touches no network, no disk, no clock of its own and no order: it takes bars, a profile and
a ``now``, and returns plain dictionaries.

**SPY and QQQ were removed on 20 Nov 2026 (N13).** The operator, 19 Nov 2026 11:07 ET: "I don't
want that to trade for spy and qqq, right? Add to a plan, remove it." The watcher watches TSLA
alone: its pre-market look and its second, record-only profile (``learned_15m``). The stored SPY and
QQQ day files stay on disk as history. The twelve per-symbol dials (:data:`SYMBOL_DIAL_KEYS`) and
their config keys are inert and carried: their removal is a separate, reviewed change.

**The core is imported lazily** (:func:`core`), so this module can be read, tested and shipped
whether or not the core is present; every function takes an optional ``core_module`` so a test can
hand it a fake with the same names (``evaluate_bars``, ``exit_reading``, ``read_five``,
``closed_five_minute_bars``, ``window_bounds``).

**NOT CLAIMED: profit, or an edge.** ``docs/audit/research/macd-rsi-2026-10-18.md``: on 8 years of
TSLA 1-minute bars none of the 12 pre-registered forms of this rule made money net of costs, nine
lost with intervals wholly below zero, and the full rule lost 19.37 bp a trade. Everything here is a
paper experiment run because the operator decided to run it: a decision, not a finding. Every
payload carries :data:`PAPER_EXPERIMENT_LINE`.

**The shadow trade.** Record-only. A closed five-minute bar the core calls a CALL or a PUT becomes
a ``shadow_signal``; the entry is the OPEN of the one-minute bar that follows the signal bar (the
first minute after it closed), read from the real-time underlying, never the signal bar's own
close (``test_a_shadow_trade_filled_on_its_signal_bar``). Exits are decided on a CLOSED one-minute
bar and filled at the NEXT bar's open (pessimistic by construction), in this order: the 15:40 flatten
(filled at that minute's open), the stop, the target, then the core's indicator exit, which sells
only a trade in profit and is read only on a five-minute boundary. The stop and target are in basis
points of the UNDERLYING (:class:`ShadowParams`): model choices, not fitted to anything. Each trade
is also graded at fixed 30 and 60 minute horizons with no exit rule at all, the parameter-free
number to compare with the core's own grades. There is NO option price: no option chain is read
for a shadow trade, so an option estimate is ``None`` with a stated reason, never a modelled number
dressed as a quote.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_COOLOFF_MIN",
    "DEFAULT_STOP_BP",
    "DEFAULT_TARGET_BP",
    "EVIDENCE_DOC",
    "FLATTEN_BEFORE_CLOSE",
    "LEARNED_LABEL",
    "LEARNED_NAME",
    "PAPER_EXPERIMENT_LINE",
    "SHADOW_HORIZONS_MIN",
    "SHADOW_SYMBOLS",
    "SYMBOL_DIAL_KEYS",
    "WATCHED_SYMBOLS",
    "ExitSpec",
    "ShadowParams",
    "base_spec",
    "check_caps",
    "closed_bars",
    "core",
    "entry_for",
    "grade_horizon",
    "learned_decision",
    "learned_reading",
    "learned_signal_row",
    "learned_spec",
    "look_for",
    "params_from_config",
    "premarket_analysis",
    "profile_for",
    "profile_view",
    "scan_exit",
]

WATCHED_SYMBOLS = ("TSLA",)
"""The symbols that have a page and a pre-market look: TSLA alone since 20 Nov 2026 (N13; SPY and
QQQ were removed). TSLA trades (the core's path)."""

SHADOW_SYMBOLS: tuple[str, ...] = ()
"""The symbols this watcher keeps a session bar book and base-profile shadow trades for: none since
20 Nov 2026 (N13). TSLA is never here: it trades for real, on paper, through the proposer, risk
engine and engine, and a second record of it would be a rival. Its only shadow trades are the
second profile's (``learned_15m``), which reads the application's own tape and asks for nothing.
``test_the_watcher_still_asked_for_spy_and_qqq_bars`` holds both constants."""

EVIDENCE_DOC = "docs/audit/research/macd-rsi-2026-10-18.md"

PAPER_EXPERIMENT_LINE = (
    "PAPER EXPERIMENT, NOT A MEASURED EDGE. The MACD/RSI reversal rule is being run because the "
    "operator decided to run it. On 8 years of TSLA 1-minute bars none of 12 pre-registered forms "
    "of it made money net of costs (nine lost, with intervals wholly below zero; the full rule "
    "lost 19.37 bp a trade). No profit is promised."
)
"""On every payload and on every page. ``test_the_page_called_the_rule_profitable`` holds it."""

SHADOW_HORIZONS_MIN = (30, 60)
"""The two fixed horizons every shadow trade is graded at, in minutes after the entry bar opens:
the core's own grade horizons, so the numbers are comparable."""

FLATTEN_BEFORE_CLOSE = dt.timedelta(minutes=20)
"""The engine's own session-end flatten is ``close_before_end_min`` (20) before the bell: 15:40 on
a full day and 12:40 on a 13:00 early close, because it is measured from the close and not read off
a clock. A shadow trade is closed at that minute's open."""

ENTRY_MAX_WAIT_S = 600.0
"""A signal whose entry minute has not been served this long after the signal bar closed is VOID
(``entry bar never served``): unknown stays unknown, and no price is invented for it."""

DEFAULT_TARGET_BP = 15.0
DEFAULT_STOP_BP = 15.0
DEFAULT_COOLOFF_MIN = 15.0
_BOUNDS: dict[str, tuple[float, float]] = {
    "target_bp": (5.0, 100.0),
    "stop_bp": (5.0, 100.0),
    "cooloff_min": (0.0, 120.0),
}
"""Model choices of the SHADOW trade (not of the core's rule): the underlying move, in basis
points of the entry, at which a shadow trade is taken profit on or stopped, and the minutes after a
sale before the next entry (the core's ``macd_rsi_cooloff_min`` is 15). Equal and symmetric on
purpose: nothing says which is better, and the record keeps each trade's best and worst excursion
so any other pair can be re-graded offline. A hand-built value outside its range is the default."""

_ONE_MIN = dt.timedelta(minutes=1)
_FINAL_GRACE = dt.timedelta(seconds=10)


def core() -> Any:
    """The MACD/RSI core module, imported when first needed (lazily, so this file does not need
    it to exist). Tests replace this function with one returning a fake."""
    from tbot.shadow_learning.compute import macd_rsi

    return macd_rsi


# ------------------------------------------------------------------------ parameters
@dataclass(frozen=True, slots=True)
class ShadowParams:
    target_bp: float = DEFAULT_TARGET_BP
    stop_bp: float = DEFAULT_STOP_BP
    cooloff_min: float = DEFAULT_COOLOFF_MIN


def _bounded(config: Mapping, key: str, name: str, default: float) -> float:
    low, high = _BOUNDS[name]
    raw = config.get(key, default)
    if (isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw)
            or not low <= raw <= high):
        return default
    return float(raw)


def params_from_config(config: Mapping) -> ShadowParams:
    """The shadow trade's three dials from ``config`` (keys ``macd_rsi_watch_target_bp``,
    ``macd_rsi_watch_stop_bp``, ``macd_rsi_watch_cooloff_min``). A missing, non-numeric,
    non-finite or out-of-range value is the default. Never raises."""
    return ShadowParams(
        target_bp=_bounded(config, "macd_rsi_watch_target_bp", "target_bp", DEFAULT_TARGET_BP),
        stop_bp=_bounded(config, "macd_rsi_watch_stop_bp", "stop_bp", DEFAULT_STOP_BP),
        cooloff_min=_bounded(config, "macd_rsi_watch_cooloff_min", "cooloff_min",
                             DEFAULT_COOLOFF_MIN))


SYMBOL_DIAL_KEYS: dict[str, dict[str, str]] = {
    "SPY": {"macd_rsi_rsi_low": "macd_rsi_spy_rsi_low",
            "macd_rsi_rsi_high": "macd_rsi_spy_rsi_high",
            "macd_rsi_rsi_exit": "macd_rsi_spy_rsi_exit",
            "macd_rsi_adx_flat": "macd_rsi_spy_adx_flat",
            "macd_rsi_first_signal_min": "macd_rsi_spy_first_signal_min",
            "macd_rsi_last_signal_min": "macd_rsi_spy_last_signal_min"},
    "QQQ": {"macd_rsi_rsi_low": "macd_rsi_qqq_rsi_low",
            "macd_rsi_rsi_high": "macd_rsi_qqq_rsi_high",
            "macd_rsi_rsi_exit": "macd_rsi_qqq_rsi_exit",
            "macd_rsi_adx_flat": "macd_rsi_qqq_adx_flat",
            "macd_rsi_first_signal_min": "macd_rsi_qqq_first_signal_min",
            "macd_rsi_last_signal_min": "macd_rsi_qqq_last_signal_min"},
}
"""For each watched symbol that may differ from TSLA: the TSLA dial a per-symbol key overrides.
Literal strings (not an f-string) so the config-key tests find each key as a constant in the AST;
TSLA has no entry because its profile IS the base dials.

**Inert since 20 Nov 2026 (N13).** SPY and QQQ are no longer watched, so no live cycle asks for
their profile and no setting here changes anything the bot does. The twelve keys stay, with their
``config.py`` defaults and the tests that pin them (``ZERO_MEANS_TSLA_DIAL``), because removing a
settings key is its own reviewed change (a row seeded earlier must be cleared by name). Carried."""

_SYMBOL_DIAL_REPORTED: set[tuple[str, float]] = set()


def profile_for(symbol: str, config: Mapping, *, core_module: Any = None) -> Any:
    """The core's profile for ``symbol``: the per-symbol key (``SYMBOL_DIAL_KEYS``) where
    ``config`` has one that is NOT zero and lies inside the TSLA dial's own range
    (``tbot.config.MACD_RSI_RANGES``), else the base ``macd_rsi_<dial>`` (so SPY and QQQ equal
    TSLA until a per-symbol key says otherwise: "tweak it for each stock"). A value outside the
    range is ignored and said once, never taken. Validation, bounds and the fall-back-to-shipped
    default of the base dials are the core's own (``profile_from_config``)."""
    from tbot.config import MACD_RSI_RANGES

    c = core_module or core()
    sym = symbol.strip().upper()
    derived = dict(config)
    for base_key, key in SYMBOL_DIAL_KEYS.get(sym, {}).items():
        value = config.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value == 0.0:
            continue                                     # absent, unreadable or "same as TSLA"
        low, high = MACD_RSI_RANGES[base_key]
        if low <= value <= high:
            derived[base_key] = value
        elif (key, float(value)) not in _SYMBOL_DIAL_REPORTED:
            _SYMBOL_DIAL_REPORTED.add((key, float(value)))
            log.error("%s=%r is outside %s to %s, the range of %s; %s uses TSLA's value instead",
                      key, value, low, high, base_key, sym)
    return c.profile_from_config(derived, sym)


def profile_view(profile: Any) -> dict[str, Any]:
    """The profile as plain numbers for a payload. Unknown attributes are simply absent."""
    try:
        return {k: v for k, v in dataclasses.asdict(profile).items()
                if isinstance(v, (int, float, str)) and not isinstance(v, bool)}
    except TypeError:
        return {}


# --------------------------------------------------------------------- small helpers
def _finite(*values: float | None) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)


def _iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(ET).isoformat()


def _parse(text: Any) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        ts = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return ts.astimezone(ET) if ts.tzinfo is not None else None


def _sign(side: str) -> float:
    return 1.0 if side == "call" else -1.0


def _bp(sign: float, px: float, entry: float) -> float:
    return sign * (px / entry - 1.0) * 1e4


# ------------------------------------------------------------------ pre-market analysis
def look_for(profile: Any, reading: Any, first_close: dt.datetime | None,
             last_close: dt.datetime | None) -> list[str]:
    """What the rule would look for at the open, in plain sentences, from the profile and the
    reading at the previous close. States conditions and distances; predicts nothing."""
    window = ""
    if first_close is not None and last_close is not None:
        window = (f" from the bar that closes at {first_close.astimezone(ET):%H:%M} to the one "
                  f"that closes at {last_close.astimezone(ET):%H:%M} ET")
    out = [
        f"The rule reads a CLOSED five-minute bar of the regular session only{window}; nothing "
        "is read before the first such bar closes.",
        f"CALL: RSI(14) at or under {profile.rsi_low:g}, the MACD(12,26,9) histogram below zero "
        f"and just turned up, and ADX(14) at or over {profile.adx_flat:g}.",
        f"PUT: RSI(14) at or over {profile.rsi_high:g}, the histogram above zero and just turned "
        f"down, and ADX(14) at or over {profile.adx_flat:g}.",
        "A signal is acted on (here: recorded) on the NEXT bar, never the bar that made it.",
    ]
    if getattr(reading, "state", None) == "ok":
        rsi, hist, prev = reading.rsi, reading.hist, reading.hist_prev
        out.append(
            f"At the last close RSI was {rsi:.1f}: {rsi - profile.rsi_low:.1f} points above the "
            f"CALL line and {profile.rsi_high - rsi:.1f} below the PUT line. The histogram was "
            f"{hist:+.3f} ({'rising' if hist > prev else 'falling'}); ADX was {reading.adx:.1f} "
            f"({'trending, so a signal would be taken' if reading.adx >= profile.adx_flat else 'flat, so a signal would be ignored'}).")
        if profile.rsi_low < rsi < profile.rsi_high:
            out.append("Neither entry condition held at the close. The rule needs RSI to reach a "
                       "line first; it does not predict that it will.")
        else:
            out.append("RSI sat at or beyond a line at the close; whether the histogram turn and "
                       "ADX conditions hold is decided only on a closed bar after the open.")
    else:
        why = getattr(reading, "why", "") or "no reading"
        out.append(f"No indicator reading is available yet: {why}.")
    return out


def _premarket_block(pre: Sequence[Bar], prev_close: float | None,
                     now: dt.datetime) -> dict[str, Any]:
    if not pre:
        return {"served": False, "n": 0,
                "note": "the venue served no pre-market bars for this symbol before this "
                        "request; nothing about the pre-market is known (this is not a flat "
                        "pre-market)"}
    closes = [b.close for b in pre if _finite(b.close)]
    highs = [b.high for b in pre if _finite(b.high)]
    lows = [b.low for b in pre if _finite(b.low)]
    vols = [b.volume for b in pre if _finite(b.volume)]
    last = pre[-1]
    last_close = last.close if _finite(last.close) else None
    change = (None if last_close is None or prev_close is None or prev_close <= 0.0
              else (last_close / prev_close - 1.0) * 100.0)
    return {
        "served": True, "n": len(pre),
        "first_ts": _iso(pre[0].ts), "last_ts": _iso(last.ts),
        "age_s": max(0.0, (now - (last.ts + _ONE_MIN)).total_seconds()),
        "last_close": last_close, "prev_close": prev_close, "change_pct": change,
        "high": max(highs) if highs else None, "low": min(lows) if lows else None,
        "volume": sum(vols) if vols else None, "n_closes": len(closes),
        "note": (f"{len(pre)} extended-hours minute bars, shown for context only: the rule "
                 "reads regular-session bars and none of these enter RSI, MACD or ADX"),
    }


def premarket_analysis(symbol: str, one_minute: Sequence[Bar], profile: Any, now: dt.datetime,
                       *, core_module: Any = None) -> dict[str, Any]:
    """The state of RSI / MACD / ADX at the previous close, and what the rule would look for at
    the open. ``one_minute`` is whatever the venue served (previous sessions' regular minutes and
    today's ``PRE`` minutes); ``now`` is aware. Pure; never raises on data (only ``ValueError`` on
    a naive ``now``).

    **No bar from the future.** A minute whose last second is after ``now`` is dropped before
    anything is counted (``test_the_premarket_block_used_a_bar_from_the_future``). Today's regular
    minutes are ignored: this block describes the state AT the open, so one computed after the
    bell says ``computed_after_open`` rather than quietly changing meaning.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    c = core_module or core()
    local = now.astimezone(ET)
    today = local.date()
    session = session_for(today)
    base: dict[str, Any] = {
        "symbol": symbol, "now": _iso(now), "session_date": today.isoformat(),
        "paper_experiment": PAPER_EXPERIMENT_LINE, "profile": profile_view(profile),
    }
    if session is None:
        return {**base, "status": "closed", "why": "the market is closed today",
                "indicators": None, "premarket": None, "look_for": [], "bars": None,
                "computed_after_open": False}
    bars = sorted((b for b in one_minute if b.ts.tzinfo is not None and b.ts + _ONE_MIN <= now),
                  key=lambda b: b.ts)
    previous: list[Bar] = []
    pre: list[Bar] = []
    for b in bars:
        day = b.ts.astimezone(ET).date()
        if day < today:
            s = session_for(day)
            if s is not None and s.open <= b.ts < s.close:
                previous.append(b)
        elif day == today and b.ts < session.open:
            pre.append(b)
    prev_close = previous[-1].close if previous and _finite(previous[-1].close) else None
    block = _premarket_block(pre, prev_close, now)
    out = {**base, "premarket": block, "computed_after_open": now >= session.open,
           "bars": {"previous_regular_minutes": len(previous),
                    "newest_previous_minute": _iso(previous[-1].ts) if previous else None}}
    if not previous:
        return {**out, "status": "no-history",
                "why": "no regular-session minute bar from a previous session was served",
                "indicators": None, "look_for": look_for(profile, None, None, None)}
    as_of = previous[-1].ts + _ONE_MIN + _FINAL_GRACE
    five = c.closed_five_minute_bars(previous, as_of)
    reading = c.read_five(five, as_of, profile)
    first, last = c.window_bounds(session, profile)
    indicators = None
    if reading.state == "ok":
        indicators = {
            "as_of_bar": _iso(reading.bar_ts), "closes_at": _iso(reading.closes_at),
            "close": reading.close, "rsi": reading.rsi, "rsi_prev": reading.rsi_prev,
            "macd": reading.macd, "signal": reading.signal, "hist": reading.hist,
            "hist_prev": reading.hist_prev, "hist_prev2": reading.hist_prev2,
            "adx": reading.adx, "n_five": reading.n_bars}
    return {**out, "status": reading.state, "why": reading.why, "indicators": indicators,
            "look_for": look_for(profile, reading, first, last)}


# ------------------------------------------------------------------- the shadow trade
def entry_for(signal: Mapping[str, Any], one_minute: Sequence[Bar],
              now: dt.datetime) -> tuple[str, dict[str, Any]]:
    """Resolve one pending signal to its entry: ``("open", fields)``, ``("void", {reason})`` or
    ``("wait", {})``.

    **The entry is the OPEN of the one-minute bar stamped at the signal bar's CLOSE**, the first
    minute after the signal bar ended. It is never the signal bar's own close or any minute inside
    it (the same-bar fill is the commonest way a backtest invents an edge). While that minute has
    not been served the answer is ``wait``; once it is overdue by :data:`ENTRY_MAX_WAIT_S` it is
    ``void`` with the reason, not a price from somewhere else.
    """
    closes_at = _parse(signal.get("closes_at"))
    if closes_at is None:
        return "void", {"reason": "the signal carries no readable close time"}
    entry = next((b for b in one_minute if b.ts == closes_at), None)
    if entry is None:
        if (now - closes_at).total_seconds() > ENTRY_MAX_WAIT_S:
            return "void", {"reason": "the entry minute (the one after the signal bar) was "
                                      "never served, so no entry price is known"}
        return "wait", {}
    if not (_finite(entry.open) and entry.open > 0.0):
        return "void", {"reason": "the entry minute carries no usable open"}
    return "open", {"entry_ts": _iso(entry.ts), "entry_px": float(entry.open),
                    "entry_bar_ts": _iso(entry.ts)}


def check_caps(opens: Sequence[Mapping[str, Any]], exits: Mapping[str, Mapping[str, Any]],
               entry_ts: dt.datetime, max_fires: int, cooloff_min: float) -> str | None:
    """Why a signal that has an entry may not become a trade, or ``None``. ``opens`` are the day's
    ``shadow_open`` rows with status ``opened``; ``exits`` maps signal key to its exit row.
    One position at a time, the day's fires cap, and the cool-off after a sale (the core's three
    entry caps, mirrored)."""
    for o in opens:
        if o.get("signal_key") not in exits:
            return "a shadow position is already open (one at a time)"
    if len(opens) >= max_fires:
        return f"the day's cap of {max_fires} entries is reached"
    latest = None
    for x in exits.values():
        ts = _parse(x.get("exit_ts"))
        if ts is not None and (latest is None or ts > latest):
            latest = ts
    if latest is not None and entry_ts < latest + dt.timedelta(minutes=cooloff_min):
        return f"within the {cooloff_min:g}-minute cool-off after the last sale"
    return None


def _boundary(b: Bar, session_open: dt.datetime, every_min: int = 5) -> bool:
    """Whether minute ``b`` is the last minute of a bar of ``every_min`` minutes (anchored on the
    session open)."""
    minutes = (b.ts - session_open).total_seconds() / 60.0 + 1.0
    return minutes > 0 and abs(minutes % float(every_min)) < 1e-9


@dataclass(frozen=True, slots=True)
class ExitSpec:
    """How one shadow profile leaves a trade, apart from the flatten (which every profile has).

    ``stop_bp`` ``None`` means no stop. ``indicator`` is asked only on a closed bar of its own
    interval (``indicator_every_min`` minutes, anchored on the session open) and returns ``True``
    (leave), ``False`` (stay) or ``None`` (unreadable: stay). ``indicator_in_profit_only`` is the
    core's rule for its own exit (it never sells at or under the entry); the learned profile's exit
    is the study's, with no such condition. ``max_hold_min`` ``None`` means no time limit.
    """

    target_bp: float
    stop_bp: float | None
    indicator: Any = None
    indicator_every_min: int = 5
    indicator_in_profit_only: bool = True
    max_hold_min: float | None = None


def base_spec(side: str, profile: Any, params: ShadowParams, c: Any) -> ExitSpec:
    """The core profile's exit: the stop, the target and the core's own indicator exit."""

    def indicator(upto: Sequence[Bar], opened_at: dt.datetime, now: dt.datetime) -> bool | None:
        return c.exit_reading(side, upto, opened_at=opened_at, now=now, profile=profile).fired

    return ExitSpec(target_bp=params.target_bp, stop_bp=params.stop_bp, indicator=indicator,
                    indicator_every_min=5, indicator_in_profit_only=True, max_hold_min=None)


def scan_exit(trade: Mapping[str, Any], one_minute: Sequence[Bar], profile: Any,
              params: ShadowParams, now: dt.datetime, *, core_module: Any = None,
              spec: ExitSpec | None = None) -> dict[str, Any] | None:
    """The exit of one open shadow trade if it has been decided and filled, else ``None``.

    Bars are the served FINAL minutes. Walking them from the entry minute: at the first minute
    stamped at or after the flatten (twenty minutes before the bell) the trade is flattened at that
    minute's open; otherwise, on each CLOSED minute, in order: the stop (the side-adjusted close is
    ``stop_bp`` or more under the entry), the target (``target_bp`` or more over it), the profile's
    indicator exit on a bar boundary of its own interval, and the time limit. The fill is the NEXT
    minute's open (the decision was made on the close); with no next minute served the trade stays
    open (the flatten always comes first). Best and worst excursions are kept for offline
    re-grading. Pure: the same bars give the same exit after any restart.
    """
    entry_ts, entry_px = _parse(trade.get("entry_ts")), trade.get("entry_px")
    side = trade.get("side")
    if entry_ts is None or side not in ("call", "put") or not _finite(entry_px) or entry_px <= 0:
        return None
    if spec is None:
        spec = base_spec(side, profile, params, core_module or core())
    sign = _sign(side)
    session = session_for(entry_ts.astimezone(ET).date())
    if session is None:
        return None
    bars = sorted(one_minute, key=lambda b: b.ts)
    after = [b for b in bars if b.ts >= entry_ts]
    if not after or after[0].ts != entry_ts:
        return None
    flatten_ts = session.close - FLATTEN_BEFORE_CLOSE
    mfe = mae = 0.0

    def result(reason: str, px: float, ts: dt.datetime, decided: dt.datetime) -> dict[str, Any]:
        return {"exit_reason": reason, "exit_ts": _iso(ts), "exit_px": float(px),
                "decision_bar_ts": _iso(decided), "ret_bp": _bp(sign, px, entry_px),
                "mfe_bp": mfe, "mae_bp": mae}

    for i, b in enumerate(after):
        if b.ts >= flatten_ts:
            px = b.open if _finite(b.open) else b.close
            if not _finite(px):
                return None
            return result("flatten", px, b.ts, b.ts)
        if b.ts + _ONE_MIN + _FINAL_GRACE > now:
            return None                                  # this minute is not final yet
        if not _finite(b.close):
            continue
        favourable, adverse = (b.high, b.low) if sign > 0 else (b.low, b.high)
        if _finite(favourable):
            mfe = max(mfe, _bp(sign, favourable, entry_px))
        if _finite(adverse):
            mae = min(mae, _bp(sign, adverse, entry_px))
        move = _bp(sign, b.close, entry_px)
        reason = None
        if spec.stop_bp is not None and move <= -spec.stop_bp:
            reason = "stop"
        elif move >= spec.target_bp:
            reason = "target"
        elif (spec.indicator is not None and (move > 0.0 or not spec.indicator_in_profit_only)
              and _boundary(b, session.open, spec.indicator_every_min)):
            upto = [x for x in bars if x.ts <= b.ts]
            if spec.indicator(upto, entry_ts, b.ts + _ONE_MIN + _FINAL_GRACE) is True:
                reason = "indicator"
        if reason is None and spec.max_hold_min is not None \
                and (b.ts + _ONE_MIN - entry_ts).total_seconds() >= spec.max_hold_min * 60.0:
            reason = "max-hold"
        if reason is None:
            continue
        nxt = after[i + 1] if i + 1 < len(after) else None
        if nxt is not None and _finite(nxt.open):
            return result(reason, nxt.open, nxt.ts, b.ts)
        return None                                      # decided; the next minute is not served
    return None


def grade_horizon(trade: Mapping[str, Any], horizon_min: int, one_minute: Sequence[Bar],
                  now: dt.datetime) -> dict[str, Any] | None:
    """The fixed-horizon grade of one trade, or ``None`` while it is not due.

    ``done`` with the side-adjusted move in bp from the entry to the CLOSE of the last minute
    before ``entry + horizon``; ``NA`` when that moment is at or after the session's close (the
    horizon runs past it); ``UNKNOWN`` when it is due and the minute was never served. No exit rule
    applies: this is the parameter-free number.
    """
    entry_ts, entry_px = _parse(trade.get("entry_ts")), trade.get("entry_px")
    side = trade.get("side")
    if entry_ts is None or side not in ("call", "put") or not _finite(entry_px) or entry_px <= 0:
        return None
    session = session_for(entry_ts.astimezone(ET).date())
    if session is None:
        return None
    due = entry_ts + dt.timedelta(minutes=horizon_min)
    if due > session.close:
        return {"grade": "NA", "horizon_min": horizon_min, "px": None, "ret_bp": None}
    if now < due + _FINAL_GRACE:
        return None
    last = next((b for b in one_minute if b.ts == due - _ONE_MIN), None)
    if last is None or not _finite(last.close):
        return {"grade": "UNKNOWN", "horizon_min": horizon_min, "px": None, "ret_bp": None}
    return {"grade": "done", "horizon_min": horizon_min, "px": float(last.close),
            "ret_bp": _bp(_sign(side), last.close, entry_px)}


LEARNED_NAME = "learned_15m"
LEARNED_BAR_MIN = 15
LEARNED_RSI_ENTER = 20.0
LEARNED_ADX_MIN = 20.0
LEARNED_RSI_EXIT = 50.0
LEARNED_MAX_HOLD_MIN = 120.0
LEARNED_WARMUP_BARS = 70
"""15-minute bars before RSI and the MACD histogram are published. The repository's own default
(``RSI_WARMUP``, 180) is sized for five-minute bars; on 15-minute bars it would need seven sessions,
and the bar book holds five (130 bars), so the learned profile would never publish. Seventy bars is
2.7 sessions, which the first day's 1,200-minute fetch (about 78 bars) and every later day supply.
Measured on 400 random walks against a 700-bar run (``test_the_learned_warmup_...`` repeats it):
the RSI error is median 0.18, 95th percentile 0.61 and worst 1.06 points at 61 bars, worst 0.30 at
78 bars and 0.006 at 130 bars, so at 70 bars it is well under one RSI point. The line is 20."""
LEARNED_LABEL = (
    "Learned profile, shadow only. Out of sample 2020 to 2025: +16.3 bp a trade (135 trades, "
    "interval -17.2 to +57.3, so it spans zero). It loses since 2023 (-38 bp). Nothing here is "
    "traded. Source: docs/audit/research/macd-rsi-learned-2026-10-18.md."
)


def closed_bars(one_minute: Sequence[Bar], minutes_per_bar: int, now: dt.datetime
                ) -> list[Bar]:
    """Closed ``minutes_per_bar``-minute bars from FINAL one-minute bars, oldest first.

    Same rules as ``tbot.data.bar_aggregate`` (which serves only 3, 5 and 10 minutes): buckets are
    anchored on the session open; a bucket is served only when every one of its minutes is
    present and finite, it ends inside the session, and it ended at least ``FINAL_GRACE_S`` before
    ``now``. A missing minute is a hole, never an interpolation. Pure.
    """
    from tbot.data.bar_aggregate import FINAL_GRACE_S

    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    per_day: dict[dt.date, dict[dt.datetime, Bar]] = {}
    for b in one_minute:
        if b.ts.tzinfo is None or not _finite(b.close):
            continue
        per_day.setdefault(b.ts.astimezone(ET).date(), {})[b.ts] = b
    out: list[Bar] = []
    step = dt.timedelta(minutes=minutes_per_bar)
    for day in sorted(per_day):
        session = session_for(day)
        if session is None:
            continue
        minute_bars = per_day[day]
        start = session.open
        while start + step <= session.close:
            end = start + step
            if now >= end + dt.timedelta(seconds=FINAL_GRACE_S):
                parts = [minute_bars.get(start + dt.timedelta(minutes=i))
                         for i in range(minutes_per_bar)]
                if all(p is not None for p in parts):
                    highs = [p.high for p in parts]
                    lows = [p.low for p in parts]
                    out.append(Bar(
                        ts=start, open=parts[0].open,
                        high=max(highs) if all(_finite(h) for h in highs) else math.nan,
                        low=min(lows) if all(_finite(x) for x in lows) else math.nan,
                        close=parts[-1].close,
                        volume=math.fsum(p.volume for p in parts) if all(
                            _finite(p.volume) for p in parts) else math.nan))
            start = end
    return out


def learned_reading(one_minute: Sequence[Bar], now: dt.datetime, *, core_module: Any = None
                    ) -> dict[str, Any]:
    """RSI(14), the MACD histogram and ADX(14) on the newest closed 15-minute bar.

    ``state`` is ``ok`` only when every number is real; ``warming`` (not enough bars), ``stale``
    (the newest closed bar is more than two bar periods old) and ``no-bars`` are said as such,
    never as a neutral reading. Indicators run on the series with the overnight gap differenced
    out, like the core's.
    """
    from tbot.compute.indicators import macd, rsi
    from tbot.data.bars import BarSeries

    c = core_module or core()
    bars = closed_bars(one_minute, LEARNED_BAR_MIN, now)
    if not bars:
        return {"state": "no-bars", "why": "no closed 15-minute bar has been served"}
    newest = bars[-1]
    closes_at = newest.ts + dt.timedelta(minutes=LEARNED_BAR_MIN)
    age = (now - closes_at).total_seconds()
    base = {"bar_ts": newest.ts, "closes_at": closes_at, "age_s": age, "n_bars": len(bars)}
    if age > 2 * LEARNED_BAR_MIN * 60:
        return {"state": "stale", "why": f"the newest closed 15-minute bar closed {age / 60:.0f} "
                                         "minutes ago", **base}
    series = BarSeries("", "15m", list(bars)).regular_session().gap_adjusted()
    adj = series.bars
    closes = [b.close for b in adj]
    r = rsi(closes, 14, warmup=LEARNED_WARMUP_BARS)
    m = macd(closes, warmup=LEARNED_WARMUP_BARS)
    a = c.adx([b.high for b in adj], [b.low for b in adj], closes, 14)
    if len(r) < 2 or not m.histogram or not a:
        # one or no closed bar: there is no previous RSI to read. Warming, never an exception
        # (a reading with too few bars used to raise IndexError every cycle until a second bar).
        return {"state": "warming", "why": f"{len(adj)} closed 15-minute bars; the indicators "
                                           "publish nothing before their warm-up", **base}
    values = (r[-1], r[-2], m.histogram[-1], a[-1])
    if not _finite(*values):
        return {"state": "warming", "why": f"{len(adj)} closed 15-minute bars; the indicators "
                                           "publish nothing before their warm-up", **base}
    return {"state": "ok", "why": "", "close": float(adj[-1].close), "rsi": float(r[-1]),
            "rsi_prev": float(r[-2]), "hist": float(m.histogram[-1]), "adx": float(a[-1]), **base}


def learned_decision(one_minute: Sequence[Bar], now: dt.datetime, *, profile: Any = None,
                     core_module: Any = None) -> dict[str, Any]:
    """The learned profile's entry reading for the newest closed 15-minute bar.

    CALL only: RSI(14) at or under :data:`LEARNED_RSI_ENTER` (20), the MACD histogram under zero
    (no turn is asked for), ADX(14) at or over :data:`LEARNED_ADX_MIN` (20). A signal is acted on
    (recorded) within ONE 15-minute bar's first five minutes after its close, never later and
    never on the bar that made it; the entry is the next minute's open, as for every shadow trade.
    With a ``profile`` the bar must close inside the core's own signal window (``window_bounds``).
    """
    c = core_module or core()
    r = learned_reading(one_minute, now, core_module=c)
    out: dict[str, Any] = {"profile": LEARNED_NAME, "reading": r, "side": None,
                           "status": r["state"], "reason": r.get("why", "")}
    if r["state"] != "ok":
        return out
    closes_at = r["closes_at"]
    out["slot_ts"], out["closes_at"] = r["bar_ts"], closes_at
    session = session_for(closes_at.astimezone(ET).date())
    if profile is not None and session is not None:
        first, last = c.window_bounds(session, profile)
        if not first <= closes_at <= last:
            out["status"] = "out-of-window"
            out["reason"] = (f"the bar closed at {closes_at.astimezone(ET):%H:%M}, outside the "
                             f"{first.astimezone(ET):%H:%M}-{last.astimezone(ET):%H:%M} ET window")
            return out
    if not (r["rsi"] <= LEARNED_RSI_ENTER and r["hist"] < 0.0):
        out["status"], out["reason"] = "no-signal", (
            f"RSI {r['rsi']:.1f} against the {LEARNED_RSI_ENTER:g} line, histogram {r['hist']:+.3f}")
        return out
    if r["adx"] < LEARNED_ADX_MIN:
        out["status"], out["side"] = "flat-ignored", "call"
        out["reason"] = f"ADX {r['adx']:.1f} is under {LEARNED_ADX_MIN:g}"
        return out
    age = (now - closes_at).total_seconds()
    if age > 300.0:
        out["status"], out["side"] = "stale", "call"
        out["reason"] = "the signal bar closed more than five minutes ago"
        return out
    out["status"], out["side"] = "signal", "call"
    out["reason"] = (f"RSI {r['rsi']:.1f} is at or under {LEARNED_RSI_ENTER:g}, the histogram "
                     f"{r['hist']:+.3f} is under zero and ADX {r['adx']:.1f} is over "
                     f"{LEARNED_ADX_MIN:g}")
    out["signal_key"] = f"{LEARNED_NAME}|{_iso(r['bar_ts'])}|call"
    return out


def learned_signal_row(decision: Mapping[str, Any]) -> dict[str, Any] | None:
    """The ``shadow_signal`` payload of a learned-profile decision that is a signal, else None."""
    if decision.get("status") != "signal" or not decision.get("signal_key"):
        return None
    r = decision["reading"]
    return {"signal_key": decision["signal_key"], "side": "call",
            "slot_ts": _iso(decision["slot_ts"]), "closes_at": _iso(decision["closes_at"]),
            "reason": decision["reason"], "rsi": r["rsi"], "hist": r["hist"], "adx": r["adx"],
            "close": r["close"]}


def learned_spec(params: ShadowParams, *, core_module: Any = None) -> ExitSpec:
    """The learned profile's exit: RSI(14) on 15-minute bars crossing back above 50 (asked on a
    15-minute boundary, in profit or not, as the study had it), the shadow target, a time limit of
    two hours and the flatten. NO stop: the study had none, so the record keeps the worst excursion
    instead and a stop can be graded offline."""
    c = core_module or core()

    def indicator(upto: Sequence[Bar], opened_at: dt.datetime, now: dt.datetime) -> bool | None:
        r = learned_reading(upto, now, core_module=c)
        if r["state"] != "ok":
            return None
        if r["closes_at"] <= opened_at:
            return False
        return bool(r["rsi_prev"] <= LEARNED_RSI_EXIT < r["rsi"])

    return ExitSpec(target_bp=params.target_bp, stop_bp=None, indicator=indicator,
                    indicator_every_min=LEARNED_BAR_MIN, indicator_in_profit_only=False,
                    max_hold_min=LEARNED_MAX_HOLD_MIN)
