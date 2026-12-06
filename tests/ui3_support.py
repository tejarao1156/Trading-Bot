"""Builders and readers for the UI-3 tests (the tabs and the Graphs tab).

Every payload here is SYNTHETIC and says so. The shapes are copied from what
``/api/pnl``, ``/api/trades``, ``/api/drawdown`` and ``/api/money_confidence``
really serve (read-only, from the live bot, after the 2026-10-01 close), never
invented wider, so a chart that draws here draws what the API can serve.

The tests run the SERVED script in node (``tests/page_harness.py``) and read the
SVG it drew; nothing here touches the network.
"""
from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from tbot.market_calendar import ET as EASTERN
from tests.ui7_support import account, market, now_et, status

TODAY = "2026-10-01"
WEEK_STARTS = "2026-09-28"

OPEN_MS = int(dt.datetime(2026, 10, 1, 9, 30, tzinfo=EASTERN).timestamp() * 1000)


def _iso(day: str, hhmm: str) -> str:
    h, m = hhmm.split(":")
    d = dt.date.fromisoformat(day)
    return dt.datetime(d.year, d.month, d.day, int(h), int(m), tzinfo=EASTERN).isoformat()


def legs(net: float, *, fees: float = 0.12) -> list[dict]:
    """Six measured legs plus the unexplained remainder; they sum to ``net``."""
    move = round(net * 0.7, 2)
    vol = round(net * 0.2 - 0.5, 2)
    decay = -1.8
    spread = -3.0
    fill = 0.0
    unexplained = round(net - (move + vol + decay + spread + fill - fees), 2)
    return [
        {"key": "move", "label": "TSLA's move", "usd": move},
        {"key": "volatility", "label": "implied-volatility change", "usd": vol},
        {"key": "decay", "label": "time decay", "usd": decay},
        {"key": "spread", "label": "spread crossed", "usd": spread},
        {"key": "venue_fill", "label": "paper venue filled inside the quote", "usd": fill},
        {"key": "unexplained", "label": "unexplained", "usd": unexplained},
        {"key": "fees", "label": "fees", "usd": -fees},
    ]


def trade(day: str = TODAY, opened: str = "10:30", closed: str = "11:45", *,
          net: float = -15.12, venue: str = "webull", pm: str | dict | None = "complete",
          occ: str = "TSLA261007P00330000", artifact=None, fees: float = 0.12,
          reason: str = "time") -> dict:
    gross = round(net + fees, 2)
    row = {
        "occ_symbol": occ, "quantity": 1,
        "opened_at": _iso(day, opened), "closed_at": _iso(day, closed),
        "opened_on": day, "closed_on": day,
        "entry_price": 0.74, "exit_price": round(0.74 + gross / 100, 2),
        "gross": gross, "fees": fees, "net": net, "won": net > 0, "held_minutes": 75.0,
        "why_bought": {"headline": "opening drive", "strategy": "opening_drive",
                       "carried_by": "opening_drive", "confidence": 0.55},
        "why_sold": {"reason": reason, "detail": "held 2.0 trading hours"},
        "venue": venue, "entry_venue": venue, "exit_venue": venue,
        "artifact": artifact, "why_held_apart": None,
    }
    if pm == "complete":
        row["postmortem"] = {"status": "complete", "late": False, "legs": legs(net, fees=fees),
                             "net": net, "net_at_the_quote": net, "state": "explained",
                             "why": [], "chip": "move", "chip_title": ""}
    elif pm is None:
        row["postmortem"] = None
    elif pm == "absent":
        pass
    elif isinstance(pm, dict):
        row["postmortem"] = pm
    else:
        row["postmortem"] = {"status": pm, "late": False, "legs": None, "state": f"{pm}",
                             "why": [f"the book was not recorded at {closed}"]}
    return row


def partial_with_legs(net: float = -24.6, *, fees: float = 0.12) -> dict:
    """A post-mortem as the server really serves a PARTIAL one: ``legs`` present
    (``_served_postmortem`` returns early only for ``unavailable``), two of them
    unmeasured, and the chip/state that say it is only partly explained."""
    ls = legs(net, fees=fees)
    ls[0]["usd"] = None                       # the move was not measured
    ls[1]["usd"] = None                       # nor the volatility change
    return {"status": "partial", "late": False, "legs": ls, "net": net,
            "net_at_the_quote": None, "state": "partly explained",
            "why": ["the exit book was not recorded"], "chip": "partial", "chip_title": ""}


def by_day(day: str, *, trades: int, wins: int, net: float, fees: float = 0.5,
           tier: str | None = "recorded", tiers=None) -> dict:
    return {"day": day, "trades": trades, "wins": wins, "net": net, "fees": fees,
            "gross": round(net + fees, 2),
            "tiers": tiers if tiers is not None else ([tier] if tier else ["recorded", "simulated"]),
            "tier": tier}


def window(trades: int, wins: int, net: float, fees: float, *, tier="recorded") -> dict:
    return {"trades": trades, "wins": wins, "losses": trades - wins,
            "win_rate": (wins / trades) if trades else None,
            "gross": round(net + fees, 2), "fees": fees, "net": net, "tier": tier,
            "tiers": [{"tier": tier, "venues": ["webull"], "trades": trades, "wins": wins,
                       "losses": trades - wins, "gross": round(net + fees, 2),
                       "fees": fees, "net": net}],
            "held_apart": [], "book_total": {"trades": trades, "net": net, "tiers": 1}}


def pnl(days=None, *, today=None, week=None, all_time=None) -> dict:
    days = days if days is not None else [
        by_day("2026-10-01", trades=3, wins=1, net=-25.36, fees=0.36),
        by_day("2026-09-30", trades=2, wins=1, net=10.0, fees=0.24),
        by_day("2026-09-29", trades=5, wins=2, net=-24.6, fees=0.6),
    ]
    return {"available": True, "asof": TODAY, "week_starts": WEEK_STARTS,
            "today": today if today is not None else window(3, 1, -25.36, 0.36),
            "week": week if week is not None else window(10, 4, -39.96, 1.2),
            "all_time": all_time if all_time is not None else window(10, 4, -39.96, 1.2),
            "by_day": days, "unmatched_sells": [], "orphan_orders": []}


def trades_payload(rows: list[dict], *, count: int | None = None, summary=None) -> dict:
    return {"available": True, "trades": rows, "count": count if count is not None else len(rows),
            "unmatched_sells": [], "postmortem_note": None,
            "postmortem_summary": summary or {"complete": sum(
                1 for r in rows if (r.get("postmortem") or {}).get("status") == "complete"),
                "line": "Why trades won or lost: description only, not a finding."}}


def standard_trades() -> list[dict]:
    """Newest first, as the endpoint serves them: three today (one simulated is
    added by the tests that need one), two yesterday, one the day before."""
    return [
        trade(TODAY, "13:00", "14:49", net=-15.12, occ="TSLA261007P00330000"),
        trade(TODAY, "11:10", "12:05", net=10.0, occ="TSLA261002C00360000", reason="target"),
        trade(TODAY, "09:50", "10:40", net=-20.24, pm="unavailable", occ="TSLA261002P00335000"),
        trade("2026-09-30", "14:00", "15:00", net=18.0, occ="TSLA261002C00362500", reason="target"),
        trade("2026-09-30", "10:00", "11:30", net=-8.0, occ="TSLA261002P00337500"),
        trade("2026-09-29", "10:15", "12:15", net=-24.6, pm="partial", occ="TSLA260930P00340000"),
    ]


def intraday(*, day: str = TODAY, bars: int = 78, start: float = 356.0,
             gaps: tuple[int, ...] = (), missing: tuple[int, ...] = (),
             stale: bool = False, interval_s: int = 300) -> dict:
    """A 5-minute session. ``gaps`` have a null close (a bar with no price);
    ``missing`` are bars left out of the list entirely."""
    d = dt.date.fromisoformat(day)
    open_dt = dt.datetime(d.year, d.month, d.day, 9, 30, tzinfo=EASTERN)
    out = []
    for i in range(bars):
        if i in missing:
            continue
        t = open_dt + dt.timedelta(seconds=interval_s * i)
        c = None if i in gaps else round(start + 3.0 * ((i % 13) - 6) / 6 - i * 0.02, 2)
        out.append({"t": t.isoformat(), "o": c, "h": c, "l": c, "c": c})
    last = open_dt + dt.timedelta(seconds=interval_s * (bars - 1))
    age = 30.0 if not stale else 28069.5
    return {"available": True, "symbol": "TSLA", "interval": "5m",
            "session_date": day,
            "session_open": open_dt.isoformat(),
            "session_close": dt.datetime(d.year, d.month, d.day, 16, 0, tzinfo=EASTERN).isoformat(),
            "bars": out, "last_bar_at": last.isoformat(), "last_bar_age_s": age, "stale": stale,
            "note": "synthetic"}


def drawdown(**extra) -> dict:
    return {"available": True, "float": 1000.0, "reserve": 175.11, "equity": 864.19,
            "float_equity": 689.08, "realised_float_equity": 689.08,
            "halt_fraction": 0.8, "halt_level": 200.0, "distance_to_halt": 489.08,
            "drawdown_fraction": 0.31, "breached": False, "latched": False, "armed": False,
            "armed_at": None, "reason": "", "cleared_at": None, "cleared_by": "",
            "resume_below": None, "armed_state": None,
            "clear_command": "python -m tbot.risk.drawdown --clear",
            "consecutive_losses": {"days": [], "required": 2, "fraction": 0.1, "float": 1000.0,
                                   "total_lost": 0, "total_fraction": 0.0, "traded_days": 3,
                                   "breached": False, "latched": False, "armed": False,
                                   "armed_at": None, "reason": "", "acknowledged_days": [],
                                   "day_threshold_dollars": 100.0,
                                   "clear_command": "python -m tbot.risk.losing_streak --clear"},
            **extra}


def money_conf(**extra) -> dict:
    e = {"n_days": 3, "days_needed": 27, "floor_days": 30, "mean_per_day": -13.0,
         "total": -39.96, "p": 0.31, "status": "insufficient"}
    return {"available": True, "as_of": now_et(seconds=5), "bar": 0.7, "floor_days": 30,
            "skipped": 0, "strategies": {"opening_drive": dict(e),
                                         "mean_reversion": {**e, "n_days": 1, "p": None}},
            "all": dict(e), **extra}


def webull_ok(**extra) -> dict:
    return {"venue": "webull", "is_webull": True, "connected": True,
            "connection": "connected", "halted": False, "halt_reason": None,
            "stranded": [], **extra}


def quiet_rule_loop() -> dict:
    """``/api/rule_loop`` in a quiet session: a complete report that covers the latest session,
    nothing retired, no automatic pause on record."""
    from tests import rule_loop_support as RL

    return RL.served(RL.report("2026-10-01"))


def routes(**over) -> dict:
    """The reads a tab-drawing refresh needs, all current and quiet."""
    r = {
        "/api/status": status(),
        "/api/account": account(equity=864.19, float_equity=689.08),
        "/api/pnl": pnl(),
        "/api/trades": trades_payload(standard_trades()),
        "/api/drawdown": drawdown(),
        "/api/money_confidence": money_conf(),
        "/api/webull": webull_ok(),
        "/api/intraday": intraday(),
        "/api/positions": [],
        "/api/blockers": {"binding_factor": "news", "verdict": "News is the binding factor.",
                          "factors": []},
        "/api/market": market(chain_age_s=5.0),
        # LEARNING-LOOP T3.5: a quiet session has a fresh, complete loop report and no pause.
        "/api/rule_loop": quiet_rule_loop(),
        # 5 Dec 2026 (removal, group G1): with the market open the page says when long_term cannot read a direction
        # (the Webull bar feed off, in shadow, or not healthy), and says "unknown" when it was not told. A quiet
        # session tells it: the bar feed is on and healthy.
        "/api/switches": {"available": True, "rows": [{"env": "TBOT_WEBULL_BARS", "state": "ON", "detail": "on"}]},
        "/api/health": [{"source": "webull_bars", "status": "healthy"}],
    }
    r.update(over)
    return r


# ----------------------------------------------------------------- SVG readers
def all_svgs(html: str) -> list[ET.Element]:
    return [ET.fromstring(m) for m in re.findall(r"<svg\b.*?</svg>", html, re.S)]


def one_svg(html: str, index: int = 0) -> ET.Element:
    found = all_svgs(html)
    assert len(found) > index, f"no <svg> #{index} in {html[:200]!r}"
    return found[index]


def cls(el: ET.Element) -> list[str]:
    return (el.get("class") or "").split()


def with_class(root: ET.Element, tag: str, name: str) -> list[ET.Element]:
    return [e for e in root.iter(tag) if name in cls(e)]


LABEL_BASELINE = 3.0
"""A y-axis label sits LABEL_BASELINE below its gridline so it centres on it."""


def y_ticks(root: ET.Element) -> list[tuple[float, float, str]]:
    """(value, y of its gridline, label text) per y-axis tick; the label must sit
    on the gridline of the SAME value, a fixed offset below it."""
    lines = {float(e.get("data-v")): float(e.get("y1")) for e in root.iter("line")
             if ({"ch-grid", "ch-zero"} & set(cls(e))) and e.get("data-v") is not None
             and e.get("y1") == e.get("y2")}
    out = []
    for t in with_class(root, "text", "ch-ytick"):
        if t.get("data-v") is None:
            continue
        v = float(t.get("data-v"))
        assert v in lines, f"label {t.text!r} has no gridline"
        assert abs(float(t.get("y")) - lines[v] - LABEL_BASELINE) < 0.05, "label off its gridline"
        out.append((v, lines[v], (t.text or "").strip()))
    return out


def y_scale(root: ET.Element):
    """The linear map value -> y that the axis declares, as a function.

    Fitted from the first and last tick, and every other tick must lie on it."""
    ticks = sorted(y_ticks(root))
    assert len(ticks) >= 2, "an axis with fewer than two labelled ticks"
    (v0, y0, _), (v1, y1, _) = ticks[0], ticks[-1]
    slope = (y1 - y0) / (v1 - v0)

    def f(v: float) -> float:
        return y0 + slope * (v - v0)

    for v, y, label in ticks:
        assert abs(f(v) - y) < 0.05, f"tick {v} ({label}) is off the axis' own line"
    return f


def path_points(d: str) -> list[list[tuple[float, float]]]:
    """Subpaths of an M/L path as lists of (x, y). A new ``M`` starts a new run."""
    runs: list[list[tuple[float, float]]] = []
    for m in re.finditer(r"([ML])\s*(-?[\d.]+)[ ,](-?[\d.]+)", d):
        pt = (float(m.group(2)), float(m.group(3)))
        if m.group(1) == "M" or not runs:
            runs.append([pt])
        else:
            runs[-1].append(pt)
    return runs


def viewbox(root: ET.Element) -> tuple[float, float]:
    _x, _y, w, h = (float(v) for v in root.get("viewBox").split())
    return w, h


STATIC = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"
