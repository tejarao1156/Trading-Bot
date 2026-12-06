"""Shared builders for the UI-7 dashboard tests.

Every payload here is SYNTHETIC and says so: the live bot was flat and closed
when UI-7 was designed, so no mid-session row shape has been recorded. Shapes
are copied from what the API handlers really return
(``tests/test_a_panel_that_stopped_refreshing_kept_its_last_render.py``'s
``GOOD`` and the ``_week_row`` / ``/api/positions`` code), never invented
wider, so a test that passes here is drawing what the API can actually serve.

None of this touches the network; ``tests.page_harness.run_page`` answers every
``fetch`` from the table the test hands it.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from tbot.market_calendar import ET
from tests.page_harness import js, run_page

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "dashboard_api_pre_ui7.json"


def now_et(**delta) -> str:
    """An Eastern ISO stamp ``delta`` before now (``seconds=56`` and so on)."""
    return (dt.datetime.now(ET) - dt.timedelta(**delta)).isoformat()


def status(*, cycle_age_s: float = 5.0, snapshot_is_current: bool = True,
           market_open: bool = True, **extra) -> dict:
    return {
        "live": True, "run_state": "live", "level": "L4",
        # LEARNING-LOOP T3.5: the live tier the last cycle read. A quiet session has every
        # strategy acting; without it the strip would (rightly) say the tier is unknown.
        "strategy_tiers": {
            "tiers": {"opening_drive": "paper", "macd_rsi": "paper", "signal_desk": "paper",
                      "long_term": "paper"},
            "as_of": now_et(seconds=cycle_age_s), "age_s": cycle_age_s, "source": "test"},
        "market_open": market_open, "dry_run": False, "heartbeat_age_s": 3,
        "view": {"cycle_at": now_et(seconds=cycle_age_s),
                 "parts_agree": True, "disagreement": None,
                 "snapshot_is_current": snapshot_is_current, "published": True},
        "session": {"open": "2026-09-28T09:30:00-04:00",
                    "close": "2026-09-28T16:00:00-04:00", "early_close": False},
        **extra,
    }


def market(*, chain_age_s: float = 4.0, stale: bool = False,
           measured: bool = True, **extra) -> dict:
    return {
        "available": True, "spot": 351.11, "realtime_spot": 351.2,
        "realtime_sources": ["pyth"],
        "snapshot_ts": now_et(seconds=chain_age_s),
        "data_age_s": chain_age_s, "age_at_least_s": chain_age_s,
        "age_is_measured": measured, "stale": stale,
        "assumed_delay_s": 0.0,
        "gex": {"by_strike": [], "spot_used": 351.11, "basis": "vendor",
                "coverage": 0.9, "vendor_iv": 1, "fitted_iv": 0,
                "oi_asof": "2026-09-25", "is_floor": False, "assumptions": []},
        **extra,
    }


def account(*, open_positions: int = 0, unpriceable=(), **extra) -> dict:
    return {
        "available": True, "equity": 995.87, "cash": 995.87, "float": 1000.0,
        "float_equity": 820.76, "reserve": 175.11, "realised_pnl": -4.13,
        "fees_paid": 3.93, "realised_by_venue": [], "open_positions": open_positions,
        "unpriceable": list(unpriceable), "friction_today": 0.0,
        "friction_budget": 39.45,
        "fee_basis": {"basis": "venue_measured", "measured": True,
                      "label": "venue rate, inferred",
                      "note": "INFERRED from one figure across 24 fills"},
        **extra,
    }


def position(symbol: str = "TSLA261002P00335000", *, dte: int | None = 4,
             mark: float | None = 0.95, **extra) -> dict:
    return {
        "symbol": symbol, "dte": dte, "quantity": 1, "venue": "webull",
        "bought_at": 0.95, "avg_cost": 0.95, "cost_basis": 95.0, "mark": mark,
        "unrealised": None if mark is None else round((mark - 0.95) * 100, 2),
        "target_price": 1.43, "target_fraction": 0.5, "progress": 0.0,
        "target_basis": "+50% from the $0.95 entry -- the exit rule that fires",
        "stop_price": 0.47, "stop_fraction": -0.5,
        "cost_floor_price": 1.12, "cost_floor_clears": True,
        "cost_floor_basis": "10x measured round-trip friction -- the cost gate",
        "hours_held": 1.3, "max_hold_hours": 2.0, "exit_reason": None,
        "exit_detail": None,
        **extra,
    }


def potential_row(symbol: str = "TSLA261009C00360000", *, state: str = "WAITING",
                  confidence: float | None = None, dte: int = 11, **extra) -> dict:
    return {
        "symbol": symbol, "strike": 360, "right": "C", "dte": dte,
        "premium": 1.5, "cost": 150.0, "ask_cost": 152.0,
        "spread_fraction": 0.04, "volume": 1200, "open_interest": 5000,
        "delta": 0.42, "break_even": 0.55,
        "buy": {"state": state, "label": state, "why": f"why {state}",
                "confidence": confidence, "quantity": 0, "blockers": []},
        **extra,
    }


def potential(rows=(), *, cycle_at: str | None = None, counts=None, **extra) -> dict:
    rows = list(rows)
    return {
        "available": True, "cycle_at": cycle_at, "asof": "2026-09-28",
        "threshold": 0.40, "cap": 197.26, "dry_run": False, "may_open": True,
        "counts": counts if counts is not None else {},
        "universe": {"counted": 400, "week_table": 400, "chain": 4500,
                     "truncated": False, "week_table_limit": 400,
                     "added_outside_week_table": 0},
        "scored": 12, "learned": [], "learned_ready": 0,
        "rows": rows, "total": len(rows), **extra,
    }


def run(tmp_path: Path, routes: dict, out_js: str, *, pre: str = "") -> object:
    """Load the served script, answer ``fetch`` from ``routes``, refresh once, and
    return ``out_js`` (a JS expression) as JSON."""
    body = (f"__responses={js(routes)};\n{pre}\nawait refresh();\n"
            f"__out={out_js};")
    return run_page(body, tmp_path=tmp_path)


def load_pre_ui7_fixture() -> dict:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return doc["routes"]
