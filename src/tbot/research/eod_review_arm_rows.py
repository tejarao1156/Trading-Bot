"""The end-of-day review's arm-versus-control lines (L3-7, 21 Nov 2026).

The 18 Nov pre-registration (``docs/research/arms-preregistration-2026-11-18.md``, section 3) judges each shadow
arm by "the arm's net minus the control's net, per session, on sessions both were judged". The nightly loop
does not compute that difference: its report prints each rule's own nets and S6 judges against matched random
controls. This module reads the loop's own database, **read only** (``mode=ro`` and ``query_only``), and
prints the bar of the intelligent-sell brief (``docs/audit/research/intelligent-sell-2026-11-18.md``, section
6.3) for each arm: the running difference is above zero, it is still above zero without the best day, the
days better are at least the days worse, and at least 10 sessions differ.

**It judges nothing.** The label is INSUFFICIENT (under 15 judged sessions with a lot) or UNDECIDED, never
SUPPORTED: no reviewed always-valid p-value exists (18 Nov note, section 3). Degraded sessions are not judged
by the loop and are not here. An unknown net is unknown, not zero; a session with no lot is the note's zero.
Two tiers are never blended: a session counts only when both rules were judged in the same tier.

Until the nightly loop runs there is no database and the lines say so. Not claimed: any edge.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from pathlib import Path

__all__ = ["ARM_PAIRS", "FLOOR_SESSIONS", "MIN_DIFFERING_SESSIONS", "arm_versus_control_lines"]

ARM_PAIRS: tuple[tuple[str, str], ...] = (
    ("long_term@stop25", "long_term@base"),
    ("long_term@dte21", "long_term@base"),
    ("long_term@floor_ride", "long_term@base"),
)
"""The arms of the 21 Nov addendum and the control each is compared with."""

FLOOR_SESSIONS = 15
"""Judged sessions with a lot before the lines say UNDECIDED instead of INSUFFICIENT (the 18 Nov note's floor:
``readiness.MIN_TRADING_DAYS``; a test holds the two equal). This module does not import the readiness code."""
MIN_DIFFERING_SESSIONS = 10
"""The brief's bar: at least this many sessions where the arm and the control differ."""
_EPS = 1e-9


def _signed(value: float) -> str:
    return f"{'+' if value >= 0 else '-'}${abs(value):,.0f}"


def _yes(ok: bool) -> str:
    return "yes" if ok else "no"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _rows(conn: sqlite3.Connection, rule_id: str) -> dict[tuple[str, str], tuple[int, int, float | None]]:
    """``{(tier, session_date): (judged, exposure, net)}`` of the newest version of ``rule_id``."""
    cur = conn.execute(
        "SELECT tier, session_date, judged, exposure, net FROM session_result WHERE rule_id = ? AND version = "
        "(SELECT max(version) FROM session_result WHERE rule_id = ?)", (rule_id, rule_id))
    return {(tier, day): (int(judged), int(exposure), None if net is None else float(net))
            for tier, day, judged, exposure, net in cur.fetchall()}


def _net(row: tuple[int, int, float | None]) -> float | None:
    _judged, exposure, net = row
    if net is not None:
        return net
    return 0.0 if not exposure else None


def _pair_lines(conn: sqlite3.Connection, arm_id: str, control_id: str) -> list[str]:
    arm, control = _rows(conn, arm_id), _rows(conn, control_id)
    head = f"{arm_id} against {control_id}"
    if not arm:
        return [f"{head}: no session of {arm_id} in the loop database (not registered, or not yet replayed)."]
    diffs: list[float] = []
    with_lot = 0
    not_compared = unknown = 0
    for key in sorted(arm):
        other = control.get(key)
        if other is None or not (arm[key][0] and other[0]):
            not_compared += 1
            continue
        a, c = _net(arm[key]), _net(other)
        if a is None or c is None:
            unknown += 1
            continue
        diffs.append(a - c)
        if arm[key][1] or other[1]:
            with_lot += 1
    n = len(diffs)
    out = [f"{head}: {_plural(n, 'judged session')} compared ({with_lot} with a lot)."]
    if not_compared:
        out.append(f"  - {_plural(not_compared, 'session')} not compared (one of the two not judged, or no row "
                   "of the other in the same tier).")
    if unknown:
        out.append(f"  - {_plural(unknown, 'session')} with a net not stored (unknown, not zero).")
    if not diffs:
        return out
    total = sum(diffs)
    without_best = total - max(diffs)
    better = sum(1 for d in diffs if d > _EPS)
    worse = sum(1 for d in diffs if d < -_EPS)
    equal = n - better - worse
    differ = better + worse
    out.append(f"  - Totals: running difference {_signed(total)}; without the best day {_signed(without_best)}; days better "
               f"{better}, worse {worse}, equal {equal}; sessions where the two differ {differ}.")
    out.append("  - Bar of the 18 Nov brief (section 6.3; a line, not a verdict): running above 0: "
               f"{_yes(total > _EPS)}; still above 0 without the best day: {_yes(without_best > _EPS)}; days better "
               f"at least days worse: {_yes(better >= worse)}; at least {MIN_DIFFERING_SESSIONS} sessions where the "
               f"two differ: {_yes(differ >= MIN_DIFFERING_SESSIONS)}.")
    label = "INSUFFICIENT" if with_lot < FLOOR_SESSIONS else "UNDECIDED"
    floor = (f"under {FLOOR_SESSIONS} judged sessions with a lot" if label == "INSUFFICIENT"
             else f"{FLOOR_SESSIONS} or more judged sessions with a lot")
    out.append(f"  - Label: {label} ({floor}); never SUPPORTED (no reviewed always-valid p-value exists, 18 Nov "
               "note section 3). A shadow result is a hypothesis, not a finding.")
    return out


def arm_versus_control_lines(db_path: str | Path | None,
                             pairs: Sequence[tuple[str, str]] = ARM_PAIRS) -> list[str]:
    """One block per ``(arm, control)`` pair, from the loop database at ``db_path``. ``None`` or a missing file
    says the loop has not run. Never raises."""
    head = "Arms against their control (pre-registered bar, label only)"
    if db_path is None or not Path(db_path).is_file():
        return [f"{head}: no loop database, so no arm result (the nightly loop has not run, or is not installed)."]
    try:
        conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        return [f"{head}: the loop database could not be read ({type(exc).__name__})."]
    try:
        conn.execute("PRAGMA query_only=ON")
        out = [f"{head}:"]
        for arm_id, control_id in pairs:
            out += _pair_lines(conn, arm_id, control_id)
        return out
    except sqlite3.Error as exc:
        return [f"{head}: the loop database could not be read ({type(exc).__name__})."]
    finally:
        conn.close()
