"""The reachable range of a ``long_term`` buy, for the paper trade card and the end-of-day review (REACHABLE-RANGE, option B,
26 Nov 2026). Record only; not loaded by the bot.

The entry record of a ``long_term`` buy (``meta.long_term.entry_record``) carries a ``reach`` group: how far TSLA usually moves in the time the
lot has left today, set beside the move the target and the stop need (``tbot.paper_trading.compute.long_term_entry_record.reachable_range``).
This module turns that group into words in two places and changes nothing:

* :func:`reach_text` is the clause the paper trade card appends to its entry context (``trade_book._paper_card``; the day file, section 1c);
* :func:`day_lines` is one line for each entry order of the day, which ``scripts/eod_review.py`` adds under "Entry context of the day's
  long_term buys".

**A description, not a forecast.** Every sentence says so, says IV flat and before fees, and never speaks of probability. The research of
25 Nov found, on four sessions of one regime, that entries whose target looked easy (a ratio under 0.5) lost the most: a lead about the stop
against the day's noise, not a finding. The section head says that.

**Unknown is not zero.** A field that is not a number is left out; a reason for an unknown (``why``) is printed, never dropped; an order from
before the field reads "not recorded (the order is older than the field)"; a group that faulted says so.

**Why a module of its own.** As the desk's fates and the host clock's lines are: ``eod_review.py`` is not edited, so the stated rollback orders
that restore it still apply. The command (``scripts/eod_review.py``) adds this module's lines in a ``try`` of their own and writes a "not built"
line if the import or the call fails. Nothing here writes, derives a step or a setting, or reads a ledger table but the review's own reader of the
entry orders.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping
from typing import Any

from tbot.market_calendar import ET
from tbot.research import eod_review as er

__all__ = ["day_lines", "reach_text"]

HEAD = "Reachable range of the day's long_term buys"
LEAD = "reachable range (a description, not a forecast; IV flat, before fees)"
NOTE = ("a description, not a forecast, IV flat, before fees. The research of 25 Nov (four sessions, one regime) found that entries whose "
        "target looked easy, a ratio under 0.5, lost the most: a lead about the stop against the day's noise, not a finding")


def _num(value: object) -> float | None:
    """A finite number, else ``None`` (a bool, a string, NaN and infinity are not numbers here)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _dollars(value: float) -> str:
    """A signed dollar amount: ``+$39.81`` or ``-$34.47``."""
    return f"{'-' if value < 0 else '+'}${abs(value):.2f}"


def _clock(value: object) -> str | None:
    """``HH:MM`` of an aware ISO stamp in Eastern time, else ``None``."""
    if not isinstance(value, str):
        return None
    try:
        stamp = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return stamp.astimezone(ET).strftime("%H:%M") if stamp.tzinfo is not None else None


def _parts(reach: Mapping[str, Any]) -> list[str]:
    parts: list[str] = []
    sigma, count = _num(reach.get("sigma_1m")), reach.get("sigma_n")
    if sigma is not None:
        shown = int(count) if isinstance(count, int) and not isinstance(count, bool) else None
        parts.append(f"TSLA's one-minute volatility so far today is {sigma:.3%}" + ("" if shown is None else f" over {shown} returns"))
    minutes, sale = _num(reach.get("minutes_left")), _clock(reach.get("sale_at"))
    if minutes is not None and minutes > 0.0:
        parts.append(f"{minutes:.0f} minutes to the same-day sale" + ("" if sale is None else f" at {sale} ET"))
    move_usd, move_pct, one_usd = _num(reach.get("reach_move_usd")), _num(reach.get("reach_move_pct")), _num(reach.get("sigma_move_usd"))
    if move_usd is not None or move_pct is not None:
        size = f"${move_usd:.2f}" if move_usd is not None else f"{move_pct:.2%} of spot"
        extra = []
        if move_usd is not None and move_pct is not None:
            extra.append(f"{move_pct:.2%} of spot")
        if one_usd is not None:
            extra.append(f"one sigma ${one_usd:.2f}")
        parts.append("its median largest move to then is " + size + (f" ({'; '.join(extra)})" if extra else ""))
    gain_pct, gain_usd = _num(reach.get("gain_at_reach_pct")), _num(reach.get("gain_at_reach_usd"))
    loss_pct, loss_usd = _num(reach.get("loss_at_reach_pct")), _num(reach.get("loss_at_reach_usd"))
    moved = []
    if gain_pct is not None:
        moved.append(f"{gain_pct:+.1%}" + ("" if gain_usd is None else f" ({_dollars(gain_usd)} a contract)") + " in the target's direction")
    if loss_pct is not None:
        moved.append(f"{loss_pct:+.1%}" + ("" if loss_usd is None else f" ({_dollars(loss_usd)} a contract)") + " against it")
    if moved:
        parts.append("at that move the option would be " + " and ".join(moved)
                     + (" (by delta alone)" if reach.get("model") == "delta_only" else ""))
    target, stop = _num(reach.get("target_reach_ratio")), _num(reach.get("stop_reach_ratio"))
    if target is not None and stop is not None:
        parts.append(f"the target needs {target:.2f} of that move and the stop {stop:.2f}")
    elif target is not None:
        parts.append(f"the target needs {target:.2f} of that move")
    elif stop is not None:
        parts.append(f"the stop needs {stop:.2f} of that move")
    return parts


def _reach_text(record: object) -> str | None:
    if not isinstance(record, Mapping) or record.get("fault"):
        return None
    if "reach" not in record:
        return f"{LEAD}: not recorded (the order is older than the field)"
    reach = record["reach"]
    if not isinstance(reach, Mapping):
        return f"{LEAD}: unreadable (the group is not a table)"
    if "fault" in reach:
        return f"{LEAD}: the group faulted ({str(reach['fault'])[:80]}), so nothing is known of how far TSLA could go before the sale"
    parts = _parts(reach)
    why = reach.get("why")
    reason = str(why)[:200] if why else None
    if not parts:
        return f"{LEAD}: no number recorded ({reason or 'no reason recorded'})"
    if reason:
        parts.append(f"not all of it is known: {reason}")
    return f"{LEAD}: " + "; ".join(parts)


def reach_text(record: object) -> str | None:
    """The reach clause of one entry record, for the card's entry context and the evening line.

    ``None`` when there is nothing to add: ``record`` is not a table, or it faulted as a whole (the entry context already says so). A
    record with no ``reach`` key is "not recorded (the order is older than the field)"; a group that faulted says so; a field that is not
    a finite number is left out and the reason for the unknown (``why``) is printed. **Never raises.**"""
    try:
        return _reach_text(record)
    except Exception as exc:                               # a report must not take the day file down
        return f"{LEAD}: could not be read ({type(exc).__name__})"


def day_lines(conn: Any, day: dt.date) -> list[str]:
    """The section "Reachable range of the day's long_term buys": one line for each ``long_term`` entry order of the Eastern ``day``
    (cancelled ones too), from the reach group of the record on its payload, in time order. An older order reads "not recorded"; an
    order with no record reads "unknown". Reads the order events through the review's own reader and never raises: if they cannot be
    read, the section says so."""
    try:
        orders = er.load_entry_orders(conn, day)
    except Exception:
        return [f"{HEAD}: the order events could not be read, so no reachable range is shown."]
    if not orders:
        return [f"{HEAD}: no long_term entry order on this day."]
    out = [f"{HEAD} (from the entry record on each order; {NOTE}):"]
    for order in sorted(orders, key=lambda o: o["at"]):
        text = reach_text(order.get("entry_record"))
        if text is None:
            text = "unknown (the order carries no entry record, or the record faulted as a whole)"
        out.append(f"  - {order['at'].astimezone(ET):%H:%M:%S} ET ({order.get('event')}): {text}.")
    return out
