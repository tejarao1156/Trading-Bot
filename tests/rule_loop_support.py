"""Canned loop reports and pause records, shaped exactly as ``CONTRACT-wave3.md`` section 3
and the T5.6 plan entry describe them.

Group G8 writes the real report in parallel with this group, so the dashboard is built and
tested against fixtures of that exact schema, never against G8's code.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

REPORT_SCHEMA = "rule_loop_report/1"
PAUSE_SCHEMA = "paper_auto_switch/1"


def rule(rule_id: str = "long_term@one_a_day", **over: Any) -> dict[str, Any]:
    row = {"rule_id": rule_id, "version": 1, "origin": "claude", "kind": "rule", "stage": "S4",
           "exposure_sessions": 0, "judged_sessions": 0, "lots_today": 1, "net_today": -12.40,
           "net_total": None, "vs_arm_s": None, "vs_arm_r": None,
           "next_judgement": "at 100 exposure sessions", "reason_none": None,
           # The watched record (R3c-B1): shown, never judged.
           "watched_exposure_sessions": 3, "watched_net": -4.0,
           "labels": ["virtual replay, not paper"]}
    row.update(over)
    return row


def report(session_date: str = "2026-11-16", **over: Any) -> dict[str, Any]:
    """A complete, healthy report for ``session_date``."""
    doc: dict[str, Any] = {
        "schema": REPORT_SCHEMA, "session_date": session_date,
        "written_at": f"{session_date}T17:05:00-05:00", "run_id": "run-1", "run_complete": True,
        "coverage": {"tier": "webull_chain", "minutes": 312, "share": 0.80, "judged": False,
                     "reason": "coverage 80% under the 90% line"},
        "registry": {"registered": 12, "candidates": 3, "observed": 5, "controls": 4,
                     "trials_total": 101, "judgements_spent": 2, "judgements_cap": 14},
        "funnel": {"S0": 12, "S1": 0, "S2": 0, "S3": 0, "S4": 3, "S5": 0, "S6": 0, "S7": 0},
        "rules": [rule()],
        "retirements": [],
        "mistakes": [{"rule_id": "long_term@one_a_day",
                      "text": "insufficient: 3 closed lots, floor 30"}],
        "spend": {"counted_dollars": 33.0, "guard_dollars": 100.0},
        # The FLAT shape the contract pins (CONTRACT-wave3.md, "Pinned shape"): about long_term only.
        "failure_check": {"status": "insufficient", "sessions": 9, "floor": 30,
                          "strategy": "long_term", "detail": "9 of 30 sessions with an open lot"},
        "notes": [],
    }
    doc.update(over)
    return doc


def pause_record(**over: Any) -> dict[str, Any]:
    """An automatic-pause state file: the pause fired and its setting was written."""
    doc: dict[str, Any] = {
        "schema": PAUSE_SCHEMA, "action": "pause", "strategy": "long_term",
        "fired_at": "2026-11-17T16:25:00-05:00",
        "check": "confidence-sequence upper bound under zero",
        "numbers": {"sessions": 31, "upper_bound": -4.2}, "written": True}
    doc.update(over)
    return doc


def write_report(data_dir: Path, doc: dict[str, Any] | str | bytes) -> Path:
    path = Path(data_dir) / "rule_loop" / "latest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(doc, bytes):
        path.write_bytes(doc)
    else:
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return path


def write_pause(data_dir: Path, doc: dict[str, Any] | str) -> Path:
    path = Path(data_dir) / "paper_auto_switch_state.json"
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return path


def served(doc: dict[str, Any] | None = None, *, pause: dict[str, Any] | None = None,
           stale: bool = False, available: bool = True, note: str | None = None,
           pause_state: str | None = None, pause_note: str | None = None) -> dict[str, Any]:
    """``/api/rule_loop`` as the route serves it, for the page tests.

    ``doc`` is the report; ``pause`` the pause record, or ``None`` for no file. The staleness
    fields are set directly, because the page draws what the server decided.
    """
    body = copy.deepcopy(doc) if doc is not None else None
    out: dict[str, Any] = {
        "labels": ["virtual replay, not paper"], "available": available,
        "status": "ok" if available else "missing", "note": note,
        "stale": stale if available else None,
        "age_s": 3600.0 if available else None,
        "session_date": body["session_date"] if body else None,
        "written_at": body["written_at"] if body else None,
        "latest_completed_session": "2026-11-16" if available else None,
        "fresh_until": "2026-11-17T10:00:00-05:00" if available else None,
        "due_session": "2026-11-16" if available else None,
        "due_by": "2026-11-17T10:00:00-05:00" if available else None,
        "stale_reason": "the report covers the 2026-11-16 session" if available else None,
        "report": body if available else None,
    }
    if pause is not None:
        record = {**pause, "numbers_text": _numbers_text(pause.get("numbers"))}
        out["auto_pause"] = {"state": "recorded", "record": record, "note": None}
    elif pause_state:
        out["auto_pause"] = {"state": pause_state, "record": None, "note": pause_note}
    else:
        out["auto_pause"] = {"state": "none", "record": None, "note": None}
    return out


def _numbers_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return "; ".join(f"{k} {v}" for k, v in value.items())
    return str(value)
