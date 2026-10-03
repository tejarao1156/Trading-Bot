"""CA-1-FOLLOW: the cost-alternatives verdict must count INDEPENDENT windows.

``summarise`` decides "REFUSED TO CONCLUDE" from the control's ``independent_n``
(non-overlapping hold windows), never from its raw trade count ``n``. Entries a
few minutes apart on one session hold the same position through the same move:
four of them are one observation. ``test_overlapping_entries_were_counted_as_
independent_observations`` pins the independent count itself; nothing pinned that
the *verdict* is built on it, so replacing it with the raw count would have
lifted "refusing to conclude" early, exactly near the 30-window floor where it
matters.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

from tbot.market_calendar import ET
from tbot.research import cost_alternatives as ca

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cost_alternatives_report.py"

RULE = {"single_leg_delta_min": 0.15, "single_leg_delta_max": 0.30,
        "max_spread_fraction": 0.2, "min_open_interest": 100, "min_premium": 0.25}
"""The five numbers ``render_report`` prints in its header; their values do not matter."""


def _load_script():
    spec = importlib.util.spec_from_file_location("cost_alternatives_report_ci", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cost_alternatives_report_ci"] = mod
    spec.loader.exec_module(mod)
    return mod


car = _load_script()

SESSION_DAYS = [dt.date(2026, 9, 14) + dt.timedelta(days=d)
                for d in (0, 1, 2, 3, 4, 7, 8, 9, 10, 11)]      # ten weekdays
assert all(d.weekday() < 5 for d in SESSION_DAYS) and len(SESSION_DAYS) == ca.GATE_SESSIONS


def _rec(day: dt.date, fill: dt.datetime, hold_min: int) -> dict:
    """A priced, fresh, built control record whose real hold lasts ``hold_min``."""
    end = fill + dt.timedelta(minutes=hold_min)
    ex = {"at": end.isoformat(), "priced": True, "fresh": True, "pnl_usd": 1.0,
          "stale_legs": [], "cut_by_flatten": False,
          "carry": {"pnl": 1.0, "direction": 2.0, "carry": -1.0, "bid_ask": -3.0,
                    "fees": -0.12, "time_and_vol": 2.12}}
    return {"key": f"{day}|{fill.isoformat()}|single_191", "structure": "single_191",
            "status": "built", "market_date": day.isoformat(),
            "entry_fill_ts": fill.isoformat(), "net_delta": 0.2,
            "atm_iv": {"status": "insufficient"},
            "exits": {"real": {**ex, "cut_by_flatten": None}, "120": ex}}


def _overlapping(per_session: int) -> list[dict]:
    """``per_session`` entries ten minutes apart, each held 90 minutes: one window a day."""
    out = []
    for day in SESSION_DAYS:
        for k in range(per_session):
            fill = (dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET)
                    + dt.timedelta(minutes=10 * k))
            out.append(_rec(day, fill.astimezone(dt.UTC), 90))
    return out


def _spaced() -> list[dict]:
    """Three entries a session, a clear hour apart, each held 30 minutes: all independent."""
    out = []
    for day in SESSION_DAYS:
        for k in range(3):
            fill = (dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET)
                    + dt.timedelta(hours=k))
            out.append(_rec(day, fill.astimezone(dt.UTC), 30))
    return out


def test_the_cost_alternatives_verdict_counted_raw_trades_as_independent():
    summary = ca.summarise(_overlapping(per_session=4))     # 40 trades, ten sessions
    control = summary["structures"]["single_191"]["real_exit"]
    # the raw count is over the floor on its own; the independent count is not
    assert control["n"] == 40 >= ca.GATE_WINDOWS
    assert control["independent_n"] == len(SESSION_DAYS) < ca.GATE_WINDOWS
    assert summary["sessions"] == ca.GATE_SESSIONS          # the session floor is met too
    # so the only thing between this and "FLOOR REACHED" is the independent count
    assert summary["independent_n"] == control["independent_n"]
    assert summary["verdict"].startswith("REFUSED TO CONCLUDE")
    assert f"{control['independent_n']} independent windows" in summary["verdict"]
    assert "FLOOR REACHED" not in summary["verdict"]
    # and the report script prints that same refusal, not a floor
    text = car.render_report(summary, [], RULE)
    assert "VERDICT: REFUSED TO CONCLUDE" in text and "FLOOR REACHED" not in text


def test_the_cost_alternatives_floor_is_reached_on_thirty_real_independent_windows():
    """The control for the test above: the refusal is the count's doing, not a stuck verdict."""
    summary = ca.summarise(_spaced())
    control = summary["structures"]["single_191"]["real_exit"]
    assert control["n"] == control["independent_n"] == 30
    assert summary["verdict"].startswith("FLOOR REACHED")
    assert "VERDICT: FLOOR REACHED" in car.render_report(summary, [], RULE)
