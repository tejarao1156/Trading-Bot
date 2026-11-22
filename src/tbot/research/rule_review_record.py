"""The day record of the daily rule review: what is written to `<data_dir>/rules-daily/<date>.md` and `.json` (W3-REVIEW).

Pure: it takes the decisions of `tbot.research.rule_review` and the facts the script read, and returns text and a dict. It writes
nothing. The session copies the files into `docs/rules-daily/` and commits them when the operator says so (his decision D3,
about 19:34 ET on 21 Nov 2026: "go with a").

Every figure carries its label (M measured, I inferred, O opinion). Under 30 independent observations a figure is "insufficient"
and under 10 it is "noisy" (CLAUDE.md section 5). What-if grades are provisional: 14.2% of the 19 Nov grades flip on the next fresh
bid (`LESSONS.md`, 19 Nov). Nothing here is a finding.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.learning.change_ledger_door import LedgerRow
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import rule_review as rr

__all__ = ["DayRecord", "StrategyDay", "record_json", "render_markdown"]

NOT_CLAIMED = (
    "Not claimed: that looser rules give good trades (the ten-session results judge that); that a step has an effect; that any "
    "lever exists for a condition with no dial; any edge. What-if grades are provisional (carried copies of quotes: 14.2% of the "
    "19 Nov grades flip on the next fresh bid). A daily step restarts a strategy's learning window; the look-back reads across "
    "versions and marks each change from the ledger. Promotion to paper stays blocked while daily tuning runs (plan decision 68)."
)


@dataclass(frozen=True, slots=True)
class StrategyDay:
    strategy: str
    today: rr.DayPractice
    conditions: tuple[rr.Condition, ...]
    decision: rr.StepProposal | rr.NoStep
    change_id: str | None = None
    window: tuple[rr.DayPractice, ...] = ()


@dataclass(frozen=True, slots=True)
class DayRecord:
    day: dt.date
    generated_at: dt.datetime
    finality: rr.Finality
    quality_text: str
    sessions: tuple[dt.date, ...]
    strategies: tuple[StrategyDay, ...]
    ledger: tuple[LedgerRow, ...]
    verdicts: Mapping[str, rr.Verdict]
    paper_lines: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    week: tuple[str, ...] = ()
    events_written: tuple[str, ...] = ()
    code_items: tuple[str, ...] = field(default=())


def _money(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _clock(at: dt.datetime) -> str:
    return f"{at.astimezone(ET):%a %d %b %Y, %H:%M} ET"


def _step_text(decision: rr.StepProposal | rr.NoStep) -> list[str]:
    if isinstance(decision, rr.StepProposal):
        return [f"**{decision.intent.upper()} one step (proposed, not yet applied):** `{decision.key}` {decision.old} -> {decision.new}.",
                f"Condition: {decision.condition} (n={decision.condition_count}). Why: {decision.reason}.",
                f"Expected effect: {decision.expected_effect}. Direction: {decision.cite}.",
                f"Rollback: `{decision.rollback}`. Evidence label: {decision.evidence.get('label', 'I')}.",
                "Applied only by `scripts/apply_shadow_step.py <change id>` (one writer), which recomputes the value."]
    lines = [f"**No step:** {decision.reason}."]
    if decision.no_lever:
        lines.append("No lever: " + " | ".join(decision.no_lever))
    if decision.blocked:
        lines.append("Blocked: " + " | ".join(decision.blocked))
    return lines


def render_markdown(rec: DayRecord) -> str:
    out: list[str] = []
    w = out.append
    w(f"# Rule review, {rec.day:%A %d %B %Y}")
    w("")
    w(f"Written {_clock(rec.generated_at)} by `scripts/daily_rule_review.py` (clock read by the script). Read-only on the bot's data. "
      "Labels: M measured, I inferred, O opinion. Under 30 independent observations a figure is \"insufficient\", under 10 \"noisy\".")
    w("")
    w("## 0. Is the day final?")
    w("")
    w(f"- {rec.finality.line()}.")
    w(f"- {rec.quality_text}")
    for note in rec.notes:
        w(f"- {note}")
    w("")
    w(f"## 1. The last {len(rec.sessions)} sessions of each shadow strategy (read across parameter versions; each change marked)")
    w("")
    w("Session counts are independent windows (`independent_rows`), never raw rows. `own` = risk-allowed graded rows of the strategy; "
      "`what-if` = counterfactual or risk-refused graded rows, counted as practice trades for the drive and the desk only.")
    w("")
    w("| Strategy | " + " | ".join(f"{d:%d %b}" for d in rec.sessions) + " |")
    w("|---|" + "---|" * len(rec.sessions))
    for sd in rec.strategies:
        cells = []
        by_day = {p.day: p for p in sd.window}
        for d in rec.sessions:
            p = by_day.get(d)
            cells.append("-" if p is None else (f"{p.label} n={p.n} {_money(p.net)}" if p.label != "none" else "no trade"))
        w(f"| `{sd.strategy}` | " + " | ".join(cells) + " |")
    w("")
    w("## 2. Changes in the window, and what each did")
    w("")
    window_start = rec.sessions[0] if rec.sessions else rec.day
    mine = [r for r in rec.ledger if r.strategy in er.SHADOW_STRATEGIES and r.day >= window_start.isoformat()]
    if not mine:
        w("No change of a shadow strategy is in the ledger for this window (the ledger was started on 23 Nov 2026 with the seed of "
          "the changes of 18 to 21 Nov; a change made by hand with no ledger row is listed below as undocumented).")
    else:
        w("| Change | Strategy | Key | Old -> new | Kind | State | Verdict | Why |")
        w("|---|---|---|---|---|---|---|---|")
        for r in mine:
            v = rec.verdicts.get(r.change_id)
            w(f"| `{r.change_id}` | `{r.strategy}` | `{r.key}` | {r.old} -> {r.new} | {r.kind} ({r.intent}) | {r.state} | "
              f"{(v.verdict + ': ' + v.note) if v else '-'} | {r.reason[:140]} |")
    w("")
    w("## 3. Each shadow strategy today")
    for sd in rec.strategies:
        w("")
        w(f"### `{sd.strategy}`")
        w("")
        p = sd.today
        w(f"- Practice trade today: **{p.label}** (own n={p.own_n}, net {_money(p.own_net)}; what-if n={p.what_if_n}, "
          f"net {_money(p.what_if_net)}; {p.pending} still open or ungraded; {p.excluded_rows} row(s) left out as degraded).")
        if sd.conditions:
            w("- What refused it, most first:")
            for c in sd.conditions:
                dial = ", ".join(f"`{k}`" for k in c.keys) if c.keys else f"**no dial** ({c.no_lever_reason})"
                reach = "; ".join(f"`{k}`: at most {n} bar(s)" for k, n in c.reach.items() if n is not None)
                w(f"  - {c.label} (`{c.cid}`): n={c.count}; dial: {dial}" + (f"; {reach}" if reach else "") + (f". {c.note}" if c.note else ""))
        else:
            w("- No refusal condition was recorded for it today.")
        for line in _step_text(sd.decision):
            w(f"- {line}")
        if sd.change_id:
            w(f"- Ledger row written BEFORE any change: `{sd.change_id}` (state `proposed`).")
    w("")
    w("## 4. Needs code, or your word (conditions with no shadow dial)")
    w("")
    items = list(rec.code_items)
    if items:
        for i, item in enumerate(items, 1):
            w(f"{i}. {item}")
    else:
        w("None today.")
    w("")
    w("## 5. Paper (`long_term`): read only; each change needs your yes, one setting at a time")
    w("")
    for line in rec.paper_lines or ("No paper line was built (see the notes).",):
        w(f"- {line}")
    w("")
    if rec.week:
        w("## 6. The week (Friday, or the last session of the week by the exchange calendar)")
        w("")
        for line in rec.week:
            w(f"- {line}")
        w("")
    if rec.events_written:
        w("## Ledger events written by this run")
        w("")
        for line in rec.events_written:
            w(f"- {line}")
        w("")
    w("## Not claimed")
    w("")
    w(NOT_CLAIMED)
    w("")
    return "\n".join(out)


def record_json(rec: DayRecord) -> dict[str, Any]:
    def step(d: rr.StepProposal | rr.NoStep) -> dict[str, Any]:
        if isinstance(d, rr.StepProposal):
            return {"kind": "step", "strategy": d.strategy, "key": d.key, "old": d.old, "new": d.new, "intent": d.intent,
                    "condition": d.condition, "condition_count": d.condition_count, "reason": d.reason,
                    "expected_effect": d.expected_effect, "rollback": d.rollback, "cite": d.cite}
        return {"kind": "no_step", "strategy": d.strategy, "reason": d.reason, "no_lever": list(d.no_lever),
                "blocked": list(d.blocked), "code_items": list(d.code_items)}

    return {
        "day": rec.day.isoformat(), "generated_at": rec.generated_at.astimezone(dt.UTC).isoformat(),
        "final": rec.finality.final, "finality": rec.finality.line(), "quality": rec.quality_text,
        "sessions": [d.isoformat() for d in rec.sessions],
        "strategies": [{
            "strategy": s.strategy, "practice_today": s.today.label, "own_n": s.today.own_n, "what_if_n": s.today.what_if_n,
            "conditions": [{"cid": c.cid, "count": c.count, "keys": list(c.keys), "no_lever": None if c.keys else c.no_lever_reason}
                           for c in s.conditions],
            "decision": step(s.decision), "change_id": s.change_id,
            "window": [{"day": p.day.isoformat(), "label": p.label, "n": p.n, "net": p.net} for p in s.window]}
            for s in rec.strategies],
        "verdicts": {k: {"verdict": v.verdict, "note": v.note} for k, v in rec.verdicts.items()},
        "code_items": list(rec.code_items), "events": list(rec.events_written), "not_claimed": NOT_CLAIMED,
    }


def default_window(practice: Mapping[tuple[str, dt.date], rr.DayPractice], strategy: str,
                   sessions: Sequence[dt.date]) -> tuple[rr.DayPractice, ...]:
    return tuple(practice[(strategy, d)] for d in sessions if (strategy, d) in practice)
