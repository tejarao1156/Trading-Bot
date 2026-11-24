"""The entry record of a ``long_term`` buy: what the market looked like when the order was built
(LONG-TERM-ENTRY-RECORD, 24 Nov 2026), record only.

**Why it exists.** On 23 Nov 2026 the four ``long_term`` lots lost -$530.53 (three stops), and the
day review could not say why from what the bot keeps: it rebuilt the gap, the climb, the move the
target needed and the volatility context offline, from bars and the book. This module writes them
down at the moment of the decision, as ONE nested dict, ``meta["long_term"]["entry_record"]``, that
rides into the order payload the way ``entry_read`` does.

**Record only, and structurally so.** Nothing here is read back into a decision: no order, limit,
size, rule or setting depends on it, and ``tests/test_the_entry_record_reached_a_decision.py`` fails
the build if a module outside its two readers and its writer names the key. Every value is built
from what the cycle already holds (the one-minute tape ``_long_term_direction`` already fetched, the
chain row the pick came from, the profile's own dials); no request is made and no new work grows
with the book beyond one pass over its quotes. An unknown value is ``None``, never zero; a
non-finite number never leaves this module (the whole record is cleaned at the end, so ``NaN`` cannot
reach ``order_events.payload_json``).

**What it does not do.** It copies no shadow strategy's reading: the three readings of group D
(the drive's chart verdict, MACD/RSI, the regime) are collected by
:mod:`tbot.learning.long_term_entry_readings`, outside ``long_term``'s decision modules, and handed
in here as plain data that goes to ``meta`` and nowhere else (SEGREGATION, 11 Nov 2026:
``tests/test_long_term_cannot_read_a_shadow_strategys_decision.py``). This module imports no shadow
module and reads no setting but the profile it is given.

**NOT CLAIMED: any edge.** The record exists so that a later, pre-registered test has the field at
the decision. The needed move is second order (IV flat, no decay, constant spread, vendor Greeks of
the mid); the IV rank is a rank of an INDEX (the recorder's ATM IV), never of the contract, and it
is a description, not a finding, below 30 sessions.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from tbot.data.bars import BarSeries
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET, session_for

log = logging.getLogger(__name__)

__all__ = [
    "ENTRY_RECORD_VERSION",
    "WINDOW_DELTA",
    "WINDOW_DTE",
    "WINDOW_MIN_QUOTES",
    "build_entry_record",
    "needed_moves",
    "session_context",
    "window_iv",
]

ENTRY_RECORD_VERSION = 1
"""The version of the record's shape. A reader that sees another number reads named keys only."""

WINDOW_DTE = (20, 30)
"""Days to expiry of the contracts whose IV forms the call/put window (R3's window of 23 Nov 2026, so the
number checks against R3's series: put minus call +6.7 vol points that day). Not the strategy's own 14-90."""

WINDOW_DELTA = (0.20, 0.45)
"""|delta| of the contracts in the window (R3's)."""

WINDOW_MIN_QUOTES = 3
"""A side of the window with fewer quotes than this reads ``None``: three quotes are a median, two are not."""

_FAULTS_LOGGED: set[str] = set()
"""Causes of a record fault this process has logged: one line per cause, not one per cycle."""


# ---------------------------------------------------------------------------------------------- helpers


def _num(value: object) -> float | None:
    """A finite float, else ``None`` (a bool, a string, NaN and infinity are not numbers here)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _rd(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _clean(value: Any) -> Any:
    """The record with every non-finite number replaced by ``None`` and every stamp as ISO text, so that
    ``json.dumps(..., allow_nan=False)`` always works (a bare ``NaN`` in an order payload is not JSON)."""
    if isinstance(value, bool) or value is None or isinstance(value, str | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, bytes | bytearray):
        return [_clean(v) for v in value]
    return str(value)


def _why(text: str) -> dict[str, Any]:
    """A group that could not be read: its reason, and nothing else (an absent key is an unknown)."""
    return {"why": text}


# ---------------------------------------------------------------------------------------------- A. tape

TAPE_FIELDS = ("open_px", "prev_close", "prev_close_date", "gap", "minutes_since_open", "minutes_to_close",
               "last_close", "last_bar_age_s", "from_open", "high_so_far", "low_so_far", "off_high",
               "off_low", "range_pos")


def session_context(series: BarSeries | None, *, at: dt.datetime) -> dict[str, Any]:
    """Where the day stands at ``at``: the gap, the climb and the distance from the day's high and low.

    Read off the one-minute series the direction read already used this cycle (never a second ask), with
    ``read_direction``'s own rules: the official open is the bar stamped exactly at the exchange's open;
    a bar is CLOSED when ``ts + width <= at`` (a forming bar is never counted in a high or a low); the
    session is the exchange calendar's, so a 13:00 close is right. The previous close is the close of the
    newest regular-session bar of an EARLIER Eastern date: the series is not cut to today, so a bar after
    16:00 is not used, and a series of one session gives ``None``, never zero.

    ``from_open`` is ``last / open - 1``; ``off_high`` ``last / high - 1`` (zero or negative); ``off_low``
    ``last / low - 1`` (zero or positive); ``range_pos`` ``(last - low) / (high - low)`` (``None`` when high
    equals low). **The share of the open-to-high climb already made is not here on purpose: it needs the
    day's final high, which is hindsight at the buy; the review adds it after the close and labels it.**
    ``last_bar_age_s`` is ``at`` minus the newest closed bar's OPEN stamp, the number
    ``read_direction``'s sentence states. Raises ``ValueError`` on a naive ``at``.
    """
    if at.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    out: dict[str, Any] = dict.fromkeys(TAPE_FIELDS)
    local = at.astimezone(ET)
    today = local.date()
    session = session_for(today)
    if session is None:
        out["why"] = "the market is closed today"
        return out
    if session.open <= local < session.close:
        out["minutes_since_open"] = _rd((at - session.open).total_seconds() / 60.0, 3)
        out["minutes_to_close"] = _rd((session.close - at).total_seconds() / 60.0, 3)
    if series is None or not series.bars:
        out["why"] = "no one-minute bars this cycle"
        return out

    day_bars = []
    earlier = []
    for bar in series.bars:
        bar_day = bar.ts.astimezone(ET).date()
        if bar_day == today:
            if bar.is_regular_session:
                day_bars.append(bar)
        elif bar_day < today:
            earlier.append(bar)

    open_bar = next((b for b in day_bars if b.ts.astimezone(ET) == session.open.astimezone(ET)), None)
    open_px = _num(None if open_bar is None else open_bar.open)
    if open_px is not None and open_px <= 0.0:
        open_px = None
    out["open_px"] = _rd(open_px, 4)

    for bar in sorted(earlier, key=lambda b: b.ts, reverse=True):
        if not bar.is_regular_session:
            continue
        prev = _num(bar.close)
        if prev is not None and prev > 0.0:
            out["prev_close"] = _rd(prev, 4)
            out["prev_close_date"] = bar.ts.astimezone(ET).date().isoformat()
            break
        # a bar with no usable close is not a close: the search goes on to the bar before it
    if open_px is not None and out["prev_close"] is not None:
        out["gap"] = _rd(open_px / out["prev_close"] - 1.0, 6)

    width = series.interval_s()
    if width is None or width <= 0:
        out["why"] = "the bar interval is unknown, so it cannot be told which bar has closed"
        return out
    closed = [b for b in day_bars if b.ts + dt.timedelta(seconds=width) <= at]
    if not closed:
        out["why"] = "no closed bar from this session yet"
        return out
    newest = max(closed, key=lambda b: b.ts)
    last = _num(newest.close)
    out["last_bar_age_s"] = _rd((at - newest.ts).total_seconds(), 1)
    if last is None or last <= 0.0:
        out["why"] = "the newest closed bar has no usable close"
        return out
    out["last_close"] = _rd(last, 4)
    highs = [v for v in (_num(b.high) for b in closed) if v is not None]
    lows = [v for v in (_num(b.low) for b in closed) if v is not None]
    high = max(highs) if highs else None
    low = min(lows) if lows else None
    out["high_so_far"], out["low_so_far"] = _rd(high, 4), _rd(low, 4)
    if open_px is not None:
        out["from_open"] = _rd(last / open_px - 1.0, 6)
    if high is not None and high > 0.0:
        out["off_high"] = _rd(last / high - 1.0, 6)
    if low is not None and low > 0.0:
        out["off_low"] = _rd(last / low - 1.0, 6)
    if high is not None and low is not None and high > low:
        out["range_pos"] = _rd((last - low) / (high - low), 4)
    return out


# ---------------------------------------------------------------------------------------------- B. needed move


def _quadratic_move(bid: float, delta: float, gamma: float | None, price: float) -> tuple[float | None, str]:
    """The TSLA dollar move ``x`` (signed) that takes ``bid + delta*x + 0.5*gamma*x**2`` to ``price``, and
    which model said so (``delta_gamma`` or ``delta_only``). ``price`` above the bid needs the move of
    ``delta``'s sign, below it the other sign; of the roots with the right sign the nearer to zero wins.

    ``delta_only`` is the plain linear move ``(price - bid) / delta``. It is the answer when gamma is
    unknown, zero or negative (never an invented gamma), and the fallback when the quadratic has no real root
    with the right sign (with gamma above zero the model price has a floor, so a deep stop can be out of its
    reach)."""
    linear = (price - bid) / delta
    if gamma is None or gamma <= 0.0:
        return linear, "delta_only"
    a = 0.5 * gamma
    c = bid - price
    disc = delta * delta - 4.0 * a * c
    if disc < 0.0:
        return linear, "delta_only"
    root = math.sqrt(disc)
    want = math.copysign(1.0, delta) if price > bid else -math.copysign(1.0, delta)
    roots = [x for x in ((-delta + root) / (2.0 * a), (-delta - root) / (2.0 * a)) if x * want > 0.0]
    if not roots:
        return linear, "delta_only"
    return min(roots, key=abs), "delta_gamma"


def needed_moves(*, spot: object, bid: object, ask: object, delta: object, gamma: object, theta: object = None,
                 vega: object = None, iv: object = None, iv_known: object = None, tp_fraction: object,
                 stop_fraction: object, gamma_known: object = None, delta_known: object = None) -> dict[str, Any]:
    """The TSLA move, in dollars and as a share of spot, that the target and the stop need (IV flat).

    The model is the book row's own: the price a sale would get is ``bid + delta*x + 0.5*gamma*x**2`` for a
    move ``x`` of the stock, vendor delta and gamma of the mid, IV flat, no decay, the spread constant. The
    target is the ask (what a buy pays at its limit) times ``1 + tp_fraction``, the stop the ask times
    ``1 - stop_fraction``. Signed: a call's target needs a rise (``+``) and its stop a fall; a put's target
    needs a FALL. On the four lots of 23 Nov 2026 it gives 5.55, 4.42, 4.41 and 5.12 dollars to the target,
    the figures of the day review to the cent.

    ``method`` is how the target's number was made and ``stop_method`` the stop's: ``delta_gamma``,
    ``delta_only`` (gamma unknown or zero, or no real root for the quadratic), or ``None`` when delta is
    unknown or zero (nothing is invented). A stop price at or above the bid is already past, so the move
    needed is 0.0 and ``stop_method`` says ``already_past``. A vendor gamma or delta that the book says was
    not published (``*_known`` False) is read as unknown. The inputs are echoed so a reader can recompute.
    """
    spot_v, bid_v, ask_v = _num(spot), _num(bid), _num(ask)
    delta_v = None if delta_known is False else _num(delta)
    gamma_v = None if gamma_known is False else _num(gamma)
    tp, sf = _num(tp_fraction), _num(stop_fraction)
    iv_v = _num(iv) if iv_known is not False else None
    out: dict[str, Any] = {
        "spot": _rd(spot_v, 4), "bid": _rd(bid_v, 4), "ask": _rd(ask_v, 4), "delta": _rd(delta_v, 5),
        "gamma": _rd(gamma_v, 6), "theta": _rd(_num(theta), 5), "vega": _rd(_num(vega), 5),
        "iv": _rd(iv_v, 5), "iv_known": iv_known if isinstance(iv_known, bool) else None,
        "tp_fraction": tp, "stop_fraction": sf,
        "needed_target_usd": None, "needed_target_pct": None, "needed_stop_usd": None,
        "needed_stop_pct": None, "method": None, "stop_method": None,
    }
    if bid_v is None or ask_v is None or delta_v is None or delta_v == 0.0 or bid_v < 0.0 or ask_v <= 0.0:
        return out

    def share(move: float | None) -> float | None:
        return None if move is None or spot_v is None or spot_v <= 0.0 else _rd(move / spot_v, 6)

    if tp is not None and tp > 0.0:
        move, method = _quadratic_move(bid_v, delta_v, gamma_v, ask_v * (1.0 + tp))
        out["needed_target_usd"], out["needed_target_pct"], out["method"] = _rd(move, 4), share(move), method
    if sf is not None and 0.0 < sf < 1.0:
        stop_price = ask_v * (1.0 - sf)
        if stop_price >= bid_v:
            out["needed_stop_usd"], out["needed_stop_pct"], out["stop_method"] = 0.0, 0.0, "already_past"
        else:
            move, method = _quadratic_move(bid_v, delta_v, gamma_v, stop_price)
            out["needed_stop_usd"], out["needed_stop_pct"], out["stop_method"] = _rd(move, 4), share(move), method
    return out


# ---------------------------------------------------------------------------------------------- C. IV


def window_iv(quotes: Sequence[OptionQuote], *, asof: dt.date) -> dict[str, Any]:
    """Call and put implied volatility on the SAME window, and the difference in vol points.

    The window is R3's: quotable (two-sided) standard contracts with 20 to 30 days to expiry and |delta| of
    0.20 to 0.45, an IV the vendor published (``iv_known`` is not False) and above zero. Calls and puts are
    taken from the same window on both sides, so the difference is not the difference of two windows. A side
    with fewer than three quotes reads ``None``, and so does the difference. ``put_minus_call_pts`` is in vol
    points (``put - call`` times 100: ``+6.7`` is 0.067 of IV)."""
    calls: list[float] = []
    puts: list[float] = []
    lo_d, hi_d = WINDOW_DTE
    lo_x, hi_x = WINDOW_DELTA
    for q in quotes:
        if q.mid is None or not q.is_standard or q.iv_known is False:
            continue
        iv, delta = _num(q.iv), _num(q.delta)
        if iv is None or iv <= 0.0 or delta is None:
            continue
        if not (lo_d <= q.dte(asof) <= hi_d and lo_x <= abs(delta) <= hi_x):
            continue
        if q.right == "C":
            calls.append(iv)
        elif q.right == "P":
            puts.append(iv)
    call = statistics.median(calls) if len(calls) >= WINDOW_MIN_QUOTES else None
    put = statistics.median(puts) if len(puts) >= WINDOW_MIN_QUOTES else None
    return {
        "window_call_iv": _rd(call, 5), "window_put_iv": _rd(put, 5),
        "put_minus_call_pts": None if call is None or put is None else _rd((put - call) * 100.0, 3),
        "window_n_call": len(calls), "window_n_put": len(puts),
        "window": f"dte {lo_d}-{hi_d}, |delta| {lo_x:.2f}-{hi_x:.2f}",
    }


# ---------------------------------------------------------------------------------------------- the record


def _fault(group: str, exc: Exception) -> dict[str, Any]:
    cause = f"{type(exc).__name__}: {exc}"
    if f"{group}|{cause}" not in _FAULTS_LOGGED:
        _FAULTS_LOGGED.add(f"{group}|{cause}")
        log.exception("long_term entry record: the %s group could not be built (%s); the order is unchanged "
                      "and the record says so", group, cause)
    return {"fault": cause}


def build_entry_record(*, at: dt.datetime, series: BarSeries | None, snapshot: ChainSnapshot,
                       quote: OptionQuote, profile: Any, asof: dt.date, atm_iv: float | None = None,
                       iv_rank: Mapping[str, Any] | None = None,
                       readings: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The whole record, for the pick ``quote`` of this cycle: ``{v, at, basis, tape, needed, iv, readings}``.

    Every group is built inside its own guard: a group that raises says ``{"fault": ...}`` (one log line per
    cause) and the others are still written, so a fault never costs the order and rarely costs the rest of the
    record. The caller wraps this once more. ``atm_iv`` and ``iv_rank`` are the recorder's own ATM IV of this
    book and its rank among earlier sessions (:mod:`tbot.storage.chain_iv_history`), computed by the caller;
    ``readings`` is the already-collected copy of the other readings, passed through untouched. The chain row
    is the basis (``basis`` says so): a fresh read that re-prices the order later leaves this record as it
    was, and its own read is in ``entry_read``. No value is ever non-finite."""
    record: dict[str, Any] = {"v": ENTRY_RECORD_VERSION, "at": at, "basis": "chain_row"}
    try:
        record["tape"] = session_context(series, at=at)
    except Exception as exc:
        record["tape"] = _fault("tape", exc)
    try:
        record["needed"] = needed_moves(
            spot=snapshot.spot, bid=quote.bid, ask=quote.ask, delta=quote.delta, gamma=quote.gamma,
            theta=quote.theta if quote.theta_known is not False else None,
            vega=quote.vega if quote.vega_known else None, iv=quote.iv, iv_known=quote.iv_known,
            tp_fraction=getattr(profile, "take_profit_fraction", None),
            stop_fraction=getattr(profile, "stop_fraction", None),
            gamma_known=quote.gamma_known, delta_known=quote.delta_known)
    except Exception as exc:
        record["needed"] = _fault("needed", exc)
    try:
        record["iv"] = {"atm_iv": _rd(_num(atm_iv), 5), "source": snapshot.source,
                        **dict(iv_rank or {"atm_iv_rank": None, "atm_iv_prior_n": None,
                                           "why": "no IV history was given"}),
                        **window_iv(snapshot.quotes, asof=asof)}
    except Exception as exc:
        record["iv"] = _fault("iv", exc)
    record["readings"] = dict(readings) if isinstance(readings, Mapping) else _why("the other readings were not collected")
    return _clean(record)
