"""Canned answers for the UI-2b readers (not collected: no ``test_`` prefix).

The three endpoints UI-2b adds -- ``/api/exit_arms``, ``/api/cost_alternatives`` and
``/api/switches`` -- as the handlers serve them, so a whole-page fixture answers
them and the page's panels draw something. Shapes are copied from the payload
builders in ``tbot.web.api``; a synthetic number says so in its builder.
"""
from __future__ import annotations

from tests.ui7_support import now_et

ARM_NAMES = ("HOLD60", "HOLD30", "GB30C", "MOM3")


def arm(name: str = "HOLD60", **over) -> dict:
    base = {
        "arm": name, "primary": name == "HOLD60", "note": "60 trading minutes of the lot's own age",
        "verdict": "INSUFFICIENT", "lots": 0, "fired": 0, "fired_unpriced": 0,
        "tied_with_real": 0, "mean_diff_s0": None, "mean_diff_s1": None,
        "se_s0": None, "se_s1": None, "sessions_s1": 0, "better_s1": 0, "worse_s1": 0,
        "same_s1": 0, "s1_unpriced": 0, "independent_windows": 0, "trading_days": 0,
        "min_windows": 30, "min_days": 15, "excluded_other_venue": 0,
        "excluded_degraded": 0, "ineligible_restart": 0,
        "rows_without_a_round_trip": 0, "rows_on_lots_still_open": 0}
    base.update(over)
    return base


def exit_arms_off(**over) -> dict:
    """The arms switched off (the default): available, no rows, nothing graded."""
    body = {
        "available": True, "note": None, "enabled": False, "switched_off": True,
        "venue": "webull", "floors": {"windows": 30, "days": 15},
        "pricing": "S1 sells at the NEXT observation's bid and is the one a verdict is "
                   "judged on; S0 sells at the bid of the observation that fired. Both "
                   "after the $0.12 round-trip fee.",
        "computed_at": now_et(seconds=20), "computed_age_s": 20.0, "cycle_seconds": 60.0,
        "stale": False, "arms": [arm(n) for n in ARM_NAMES], "since": None, "rows": 0,
        "last_write_at": None, "last_write_age_s": None, "lots_before_first_write": 0}
    body.update(over)
    return body


def exit_arms_on(**over) -> dict:
    """Arms on, with rows (synthetic numbers: three sessions, a handful of lots)."""
    arms = [
        arm("HOLD60", lots=9, fired=4, mean_diff_s1=1.72, se_s1=1.9, sessions_s1=3,
            mean_diff_s0=2.4, se_s0=1.7, better_s1=3, worse_s1=1, same_s1=5,
            independent_windows=6, trading_days=3),
        arm("HOLD30", lots=9, fired=6, mean_diff_s1=-0.4, se_s1=2.2, sessions_s1=3,
            mean_diff_s0=0.1, se_s0=2.0, better_s1=2, worse_s1=4, same_s1=3,
            independent_windows=6, trading_days=3, excluded_degraded=1),
        arm("GB30C", lots=7, fired=2, fired_unpriced=1, mean_diff_s1=-3.1, se_s1=None,
            sessions_s1=1, mean_diff_s0=-2.0, better_s1=0, worse_s1=1, same_s1=5,
            independent_windows=5, trading_days=3, ineligible_restart=2, s1_unpriced=1),
        arm("MOM3", lots=7, fired=5, tied_with_real=1, mean_diff_s1=None, mean_diff_s0=None,
            independent_windows=5, trading_days=3, excluded_other_venue=2),
    ]
    return exit_arms_off(
        enabled=True, switched_off=False, arms=arms, rows=14,
        since=now_et(hours=80), last_write_at=now_et(hours=3), last_write_age_s=10800.0,
        lots_before_first_write=2, **over)


def cost_alt_missing() -> dict:
    return {"available": False, "status": "not_produced",
            "note": "no report has been written: scripts/cost_alternatives_report.py writes this file "
                    "once after the close, and nothing schedules it",
            "path": "cost_alternatives.json", "structures": None}


def switch_row(name: str, state: str = "ON", source: str = "default", **over) -> dict:
    env = "TBOT_" + name.upper()
    row = {"name": name, "env": env, "kind": "config", "state": state, "source": source,
           "default": state, "what": f"what {name} does",
           "change_line": env + ("=false" if state == "ON" else "=true"), "detail": None}
    row.update(over)
    return row


def switches_payload(rows=None, **over) -> dict:
    rows = rows if rows is not None else [
        switch_row("opening_drive_enabled"), switch_row("exit_arms_enabled", "OFF"),
        switch_row("lab_enabled", "ON", "settings table"),
        switch_row("allow_webull", "UNKNOWN", "default", kind="environment")]
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in ("ON", "OFF", "UNKNOWN")}
    body = {"available": True, "rows": rows, "counts": counts, "settings_copy_note": None,
            "computed_at": now_et(seconds=2),
            "note": "Read from the configuration this process is running with. This page "
                    "changes nothing."}
    body.update(over)
    return body
