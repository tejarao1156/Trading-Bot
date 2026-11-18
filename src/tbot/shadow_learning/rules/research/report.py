"""The nightly report file, schema ``rule_loop_report/1`` (LEARNING-LOOP T3.1, T3.5; CONTRACT-wave3
section 3).

One file per session, ``<out_dir>/rule_loop/<YYYY-MM-DD>.json`` (the Eastern session date), and
``latest.json``, a copy of the newest. Both are written through a temporary file and a rename, so
a reader (the dashboard route of task T3.5, cached by modified time) never sees half a file.

**Shape.** The contract's keys are all here, with the contract's meaning; nothing is added to the
inside of a contract object except where noted in ``notes`` of the report. ``net_*`` are dollars for
one contract a lot, fees charged; ``null`` is "no value", never 0. ``kind`` is ``rule`` or
``control``; a control is labelled and never counted as a rule. ``failure_check`` is the loop's
verdict for the paper failure check (T5.6, not built): until it exists it is
``{"status": "not_run", "detail": "T5.6 not built"}``.

**Size.** The file is capped at 512 KB. Past it, the longest of the lists ``notes``,
``mistakes``, ``retirements``, ``rules`` is halved until it fits, and a note says what was cut.

**Funnel words.** ``funnel`` counts, for each stage, the non-control rule versions that have
REACHED it (so a rule retired at S5 stays counted at S4): S0 registered; S1 and S2 are 0 because
they need tasks T2.5 and T2.4 (they never pass); S3 filled a slot from the watched pool; S4 in the
forward test; S5 retired by an early-retire check; S6 judged; S7 is 0 (needs T5.4 and T5.6).

``macd_cross_record`` is one more key (task T1.5, group G12): the MACD-cross hit-rate record, a count
from the bars with no slot, no rule and no judgement. The contract's keys are unchanged; the key is
left out when no record was given.

``learner`` and ``tier_drift`` are two more optional keys (tasks T3.3 and T3.8, group L8a), left out
when none was given: ``learner`` is what the monthly learn-from-mistakes step has done (its last
check, its last run, the number of splits ever tried), and ``tier_drift`` is the tier drift check
(sessions held in the own book and in bought data, and how many the controls could be compared on;
``insufficient`` under 30). ``mistakes`` is the nightly mistake report: a description of each rule's
closed lots, or ``insufficient`` under 30 (``learner.mistake_text``).

Nothing here reads the clock or opens a socket: ``now`` is passed in.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.market_calendar import ET
from tbot.shadow_learning.rules.research import gates, learner, stage_engine

__all__ = [
    "REPORT_DIR", "REPORT_SCHEMA", "SIZE_CAP_BYTES", "ReportInputs", "build_report",
    "report_dir", "write_report",
]

REPORT_SCHEMA = "rule_loop_report/1"
REPORT_DIR = "rule_loop"
SIZE_CAP_BYTES = 512 * 1024
LABEL_VIRTUAL = "virtual replay, not paper"
FAILURE_CHECK = {"status": "not_run", "detail": "T5.6 not built"}


@dataclass
class ReportInputs:
    """What the report needs besides the database."""

    session: dt.date
    run_id: str | None
    run_complete: bool
    rules: Sequence[stage_engine.RuleFacts]
    """The latest registered version of each non-control rule, as of the session."""
    controls: Sequence[stage_engine.RuleFacts]
    trials_total: int | None
    canary_ok: bool
    waits: Mapping[str, str] = field(default_factory=dict)
    not_replayable: Mapping[str, str] = field(default_factory=dict)
    coverage: Mapping[str, Any] | None = None
    spend: Mapping[str, Any] | None = None
    notes: Sequence[str] = ()
    growth: Mapping[str, Any] | None = None
    tier: str = "webull_chain"
    macd_cross_record: Mapping[str, Any] | None = None
    """The MACD-cross hit-rate record (``macd_cross_record.summarise``, T1.5): one more key of the
    report, a record with no slot and no judgement. ``None`` leaves the key out."""
    learner: Mapping[str, Any] | None = None
    """What the monthly learner step has done (``learner.summary``, T3.3): its last check, its last
    run and the number of splits ever tried. ``None`` leaves the key out."""
    tier_drift: Mapping[str, Any] | None = None
    """The tier drift check (``drift.check``, T3.8): sessions held in both tiers and how many the
    controls could be compared on; ``insufficient`` under 30. ``None`` leaves the key out."""


def report_dir(out_dir: str | Path) -> Path:
    return Path(out_dir) / REPORT_DIR


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_report(out_dir: str | Path, report: dict[str, Any]) -> tuple[Path, Path, list[str]]:
    """Write ``<session>.json`` and ``latest.json``; returns both paths and the trimming notes.

    The cap is applied here, last, so every writer obeys it."""
    trimmed = _fit(report)
    text = json.dumps(trimmed, sort_keys=True, indent=1, default=str) + "\n"
    folder = report_dir(out_dir)
    dated = folder / f"{report['session_date']}.json"
    latest = folder / "latest.json"
    _write_atomic(dated, text)
    _write_atomic(latest, text)
    return dated, latest, [n for n in trimmed.get("notes", []) if n.startswith("trimmed:")]


def _size(report: Mapping[str, Any]) -> int:
    return len((json.dumps(report, sort_keys=True, indent=1, default=str) + "\n").encode("utf-8"))


def _fit(report: dict[str, Any]) -> dict[str, Any]:
    out = dict(report)
    for name in ("notes", "mistakes", "retirements", "rules"):
        out[name] = list(out.get(name, []))
    cut: dict[str, int] = {}
    while _size(out) > SIZE_CAP_BYTES:
        name = max(("notes", "mistakes", "retirements", "rules"), key=lambda n: len(out[n]))
        if not out[name]:
            break
        before = len(out[name])
        out[name] = out[name][: max(before // 2, 0)]
        cut[name] = cut.get(name, 0) + (before - len(out[name]))
    if cut:
        out["notes"] = [*out["notes"], "trimmed: " + ", ".join(
            f"{k} lost {v} item(s)" for k, v in sorted(cut.items())) +
            f" to keep the file under {SIZE_CAP_BYTES // 1024} KB"]
    return out


# --------------------------------------------------------------------------------- building
def _iso_et(when: dt.datetime) -> str:
    return when.astimezone(ET).isoformat()


def build_report(conn, inputs: ReportInputs, *, now: dt.datetime) -> dict[str, Any]:
    """The report of one session from the loop database and the night's facts."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    session_iso = inputs.session.isoformat()
    tier = inputs.tier
    gone = stage_engine.retired_ids(conn)
    spent = stage_engine.judgement_count(conn)
    rows = [_rule_row(conn, r, "rule", inputs, tier, gone, spent) for r in inputs.rules]
    rows += [_rule_row(conn, r, "control", inputs, tier, gone, spent) for r in inputs.controls]
    cutoff_iso = _cutoff_iso(conn, session_iso)
    retirements = [
        {"rule_id": rid, "version": ver, "reason": reason} for rid, ver, reason in conn.execute(
            "SELECT rule_id, version, reason FROM stage WHERE stage = ? AND entered_at = ? "
            "ORDER BY rule_id, version", (stage_engine.RETIRED, cutoff_iso)).fetchall()
    ] if cutoff_iso else []
    mistakes = []
    for row in rows:
        if row["kind"] == "rule":
            # the nightly mistake report (T3.3): a description, "insufficient" under 30 closed lots
            mistakes.append({"rule_id": row["rule_id"], "text": learner.mistake_text(
                conn, row["rule_id"], row["version"], tier)})
    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "session_date": session_iso,
        "written_at": _iso_et(now),
        "run_id": inputs.run_id,
        "run_complete": inputs.run_complete,
        "coverage": dict(inputs.coverage) if inputs.coverage else {
            "tier": tier, "minutes": None, "share": None, "judged": False,
            "reason": "no coverage was measured for this session"},
        "registry": {
            "registered": len(inputs.rules) + len(inputs.controls),
            "candidates": sum(1 for r in rows if r["kind"] == "rule" and r["stage"] in ("S4", "S6")),
            "observed": sum(1 for r in rows if r["kind"] == "rule" and r["stage"] == "S0"),
            "controls": len(inputs.controls),
            "trials_total": inputs.trials_total,
            "judgements_spent": spent,
            "judgements_cap": gates.JUDGEMENT_CAP,
        },
        "funnel": _funnel(conn, inputs),
        "rules": rows,
        "retirements": retirements,
        "mistakes": mistakes,
        "spend": dict(inputs.spend) if inputs.spend else None,
        "failure_check": dict(FAILURE_CHECK),
        "notes": [
            *inputs.notes,
            "carry rule (T3.1): a degraded session adds nothing to the clock and drops no P&L; "
            "its change is carried into the next judged session's net. Decided 17 Nov 2026 "
            "(D5, decision P28): keep as built, read from the operator's \"yes to all\"; the "
            "dated entry is in CLAUDE.md section 5, and it does not claim the rule is right",
            "stale_marks counts lots valued with no fresh bid: their change that session is taken "
            "as zero, never an invented price, so the dollars that came from stale prices are "
            "not separable; modelled_net is the dollars from modelled closes (intrinsic value)",
            "funnel counts the rule versions that have reached each stage; S1, S2 and S7 are 0 "
            "because they are not available (" + "; ".join(
                f"{k}: {v}" for k, v in gates.NOT_AVAILABLE.items()) + ")",
        ],
        "stages_not_available": dict(gates.NOT_AVAILABLE),
        "canary_passed": inputs.canary_ok,
    }
    if inputs.growth is not None:
        report["growth"] = dict(inputs.growth)
    if inputs.macd_cross_record is not None:
        report["macd_cross_record"] = copy.deepcopy(dict(inputs.macd_cross_record))
    if inputs.learner is not None:
        report["learner"] = copy.deepcopy(dict(inputs.learner))
    if inputs.tier_drift is not None:
        report["tier_drift"] = copy.deepcopy(dict(inputs.tier_drift))
    return report


def _cutoff_iso(conn, session_iso: str) -> str | None:
    """The instant the session's stage rows carry (its frozen-input cutoff), from the session
    table, or ``None`` when the session was never replayed."""
    row = conn.execute("SELECT notes_json FROM session WHERE session_date = ?",
                       (session_iso,)).fetchone()
    if row is None or not row[0]:
        return None
    return json.loads(row[0]).get("cutoff_utc")


def _closed_lots_all(conn, rule_id: str, version: int, tier: str) -> int:
    return int(conn.execute(
        "SELECT COUNT(DISTINCT lot_no) FROM lot WHERE rule_id = ? AND version = ? AND tier = ? "
        "AND status = 'closed' AND counted = 1", (rule_id, version, tier)).fetchone()[0])


def _funnel(conn, inputs: ReportInputs) -> dict[str, int]:
    ids = {(r.rule_id, r.version) for r in inputs.rules}
    reached = {s: set() for s in ("S0", "S3", "S4", "S5", "S6")}
    for rid, ver, stage, reason in conn.execute(
            "SELECT rule_id, version, stage, reason FROM stage").fetchall():
        if (rid, ver) not in ids:
            continue
        if stage in ("S0", "S4", "S6"):
            reached[stage].add((rid, ver))
        if stage == "S4" and str(reason).startswith("S3"):
            reached["S3"].add((rid, ver))
        if stage == stage_engine.RETIRED and str(reason).startswith("S5"):
            reached["S5"].add((rid, ver))
    reached["S0"] |= ids
    # S4 and S6 are reached cumulatively: a rule in S6 has been in S4, a rule retired has been
    # wherever its rows say
    reached["S4"] |= reached["S6"]
    judged = {(rid, ver) for rid, ver in conn.execute(
        "SELECT DISTINCT rule_id, version FROM judgement").fetchall() if (rid, ver) in ids}
    return {"S0": len(reached["S0"]), "S1": 0, "S2": 0, "S3": len(reached["S3"]),
            "S4": len(reached["S4"]), "S5": len(reached["S5"]), "S6": len(judged), "S7": 0}


def _rule_row(conn, rule: stage_engine.RuleFacts, kind: str, inputs: ReportInputs, tier: str,
              gone: set[str], spent: int) -> dict[str, Any]:
    key = (rule.rule_id, rule.version)
    session_iso = inputs.session.isoformat()
    today = conn.execute(
        "SELECT lots, net, reason_none, labels_json, judged FROM session_result WHERE "
        "rule_id = ? AND version = ? AND tier = ? AND session_date = ?", (*key, tier, session_iso)
    ).fetchone()
    labels = [LABEL_VIRTUAL]
    if kind == "control":
        labels.append("control copy of a live strategy; not counted as a rule")
    if today is not None and today[3]:
        labels.extend(x for x in json.loads(today[3]) if x not in labels)
    clock = stage_engine.clock_instant(conn, *key) if kind == "rule" else None
    all_points = stage_engine.points_for(conn, rule, None, tier, counted_from=False)
    points = stage_engine.points_for(conn, rule, clock, tier) if clock is not None else []
    series = gates.exposure_series(points)
    watched = [p for p in all_points
               if clock is None or not gates.session_open_after(p.session, clock)]
    watched_series = gates.exposure_series(watched)
    judged_nets = [p.net for p in points if p.judged and p.net is not None]
    paired_s = [p.paired_s for p in points if p.judged and p.exposure and p.paired_s is not None]
    paired_r = [p.paired_r for p in points if p.judged and p.exposure and p.paired_r is not None]
    if kind == "control":
        stage = "control"
    elif rule.rule_id in gone:
        stage = "RETIRED"
    elif clock is None:
        stage = "S0"
    else:
        passed = conn.execute("SELECT 1 FROM stage WHERE rule_id = ? AND version = ? AND "
                              "stage = 'S6'", key).fetchone()
        stage = "S6" if passed else "S4"
    looks = conn.execute("SELECT look, result FROM judgement WHERE rule_id = ? AND version = ? "
                         "ORDER BY look", key).fetchall()
    if kind == "control":
        next_text = "none: a control is never judged"
    else:
        next_text = gates.next_judgement_text(
            exposure_sessions=len(series),
            closed_lots=stage_engine.closed_lots(conn, rule, clock, tier) if clock else 0,
            looks_done=len(looks), last_result=looks[-1][1] if looks else None, spent=spent,
            today=inputs.session, canary_ok=inputs.canary_ok, in_slot=clock is not None,
            retired=rule.rule_id in gone)
    reason = None
    if (today is not None and today[1] is None) or (today is not None and today[0] == 0):
        reason = today[2]
    elif today is None:
        reason = inputs.not_replayable.get(rule.rule_id) or "no result for this session"
    row = {
        "rule_id": rule.rule_id, "version": rule.version, "origin": rule.origin, "kind": kind,
        "stage": stage, "exposure_sessions": len(series),
        "judged_sessions": sum(1 for p in points if p.judged),
        "lots_today": None if today is None else today[0],
        "net_today": None if today is None else today[1],
        "net_total": sum(judged_nets) if judged_nets else None,
        "vs_arm_s": (sum(paired_s) / len(paired_s)) if paired_s else None,
        "vs_arm_r": (sum(paired_r) / len(paired_r)) if paired_r else None,
        "next_judgement": next_text, "reason_none": reason, "labels": labels,
        "watched_exposure_sessions": len(watched_series),
        "watched_net": _sum_or_none([p.net for p in watched if p.judged and p.net is not None]),
        "watched_carried_in_net": (None if clock is None else
                                   stage_engine.pre_clock_carry(conn, rule, clock, tier)),
        "wait": inputs.waits.get(rule.rule_id),
    }
    row.update(_composition(conn, rule, tier, points))
    return row


def _sum_or_none(values: Sequence[float]) -> float | None:
    return sum(values) if values else None


def _composition(conn, rule: stage_engine.RuleFacts, tier: str,
                 points: Sequence[gates.Point]) -> dict[str, Any]:
    """The share of the counted net that came from carried, modelled or stale prices (T3.1)."""
    days = [p.session.isoformat() for p in points if p.judged]
    if not days:
        return {"carried_net": None, "modelled_net": None, "stale_marks": None,
                "carried_share": None, "modelled_share": None}
    marks = ",".join("?" for _ in days)
    modelled, stale, raw = conn.execute(
        f"SELECT COALESCE(SUM(modelled_net), 0.0), COALESCE(SUM(stale_marks), 0), "
        f"COALESCE(SUM(raw_net), 0.0) FROM session_result "
        f"WHERE rule_id = ? AND version = ? AND tier = ? AND session_date IN ({marks})",
        (rule.rule_id, rule.version, tier, *days)).fetchone()
    # the carried net of the COUNTED sessions: what came from before the clock is not in it
    carried = sum(p.carried_net for p in points if p.judged and p.carried_net is not None)
    net = sum(p.net for p in points if p.judged and p.net is not None)
    denominator = abs(net) if net else None
    return {"carried_net": carried, "modelled_net": modelled, "stale_marks": int(stale),
            "carried_share": None if not denominator else abs(carried) / denominator,
            "modelled_share": None if not denominator else abs(modelled) / denominator,
            "raw_net_total": raw}
