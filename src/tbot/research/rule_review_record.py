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
    "versions and marks each change from the ledger. Promotion to paper stays blocked while daily tuning runs (plan decision 68). "
    "Also, a money verdict is not a finding: its dollars are modelled and hold no fee, it is one regime, and no trade is traced to one "
    "setting. A strategy in profit over ten sessions is not shown to work; the figures and their n are the whole claim. The profit "
    "lock and the money verdict only decide whether the review steps a strategy: they never undo a step and never touch paper."
)


@dataclass(frozen=True, slots=True)
class StrategyDay:
    strategy: str
    today: rr.DayPractice
    conditions: tuple[rr.Condition, ...]
    decision: rr.StepProposal | rr.NoStep
    change_id: str | None = None
    window: tuple[rr.DayPractice, ...] = ()
    lock: rr.ProfitLock | None = None
    """The profit lock over the look-back (22 Nov 2026), shown for every strategy whether or not it fired; ``None`` = not built."""
    ten: rr.MoneySample | None = None
    """The money sample of the whole look-back (one basis, before fees)."""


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
    money: Mapping[str, rr.MoneyVerdict] = field(default_factory=dict)
    """The money verdicts of the ledger's loosening steps (:func:`tbot.research.rule_review.judge_money`), by change id."""


def _money(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _clock(at: dt.datetime) -> str:
    return f"{at.astimezone(ET):%a %d %b %Y, %H:%M} ET"


def _figure_json(f: rr.BasisFigure) -> dict[str, Any]:
    return {"n": f.n, "wins": f.wins, "net": f.net, "per_trade": None if f.per_trade is None else round(f.per_trade, 2),
            "raw_n": f.raw_n, "raw_net": f.raw_net}


def _sample_json(s: rr.MoneySample) -> dict[str, Any]:
    return {"basis": s.basis, "known": s.known, "n": s.n, "wins": s.wins, "net": s.net,
            "per_trade": None if s.per_trade is None else round(s.per_trade, 2),
            "own": _figure_json(s.own), "what_if": _figure_json(s.what_if),
            "sessions": [d.isoformat() for d in s.sessions], "skipped_degraded": [d.isoformat() for d in s.skipped],
            "clean_sessions": len(s.sessions), "asked_sessions": s.asked,
            "old_window_n": s.old_window_n, "old_window_rows": s.old_window_rows, "experiment_rows": s.experiment_rows,
            "mirror_n": s.mirror_n, "mirror_net": s.mirror_net, "fees": "before fees", "noise": er.noise_label(s.n),
            "text": rr.money_text(s)}


def _lock_json(lock: rr.ProfitLock | None) -> dict[str, Any] | None:
    if lock is None:
        return None
    return {"in_profit": lock.in_profit, "locked": lock.locked, "min_trades": rr.PROFIT_LOCK_MIN_TRADES,
            "covers_loosen": rr.PROFIT_LOCK_COVERS_LOOSEN, "failed": list(lock.failed), "text": lock.text()}


def _day_money_json(p: rr.DayPractice) -> dict[str, Any] | None:
    m = p.money
    if m is None:
        return None
    return {"own_n": m.own_n, "own_wins": m.own_wins, "own_net": m.own_net, "what_if_n": m.what_if_n,
            "what_if_wins": m.what_if_wins, "what_if_net": m.what_if_net, "mirror_n": m.mirror_n, "mirror_net": m.mirror_net,
            "old_window_n": m.old_window_n, "old_window_rows": m.old_window_rows, "experiment_rows": m.experiment_rows,
            "own_raw_n": m.own_raw_n, "own_raw_net": m.own_raw_net, "what_if_raw_n": m.what_if_raw_n,
            "what_if_raw_net": m.what_if_raw_net}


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
      "`what-if` = counterfactual or risk-refused graded rows, counted as practice trades for the drive and the desk only. Note: this "
      "table counts the mirror rows, the drive's experiment arms and the rows graded by the old window, adds own and what-if rows, and "
      "skips no degraded session; section 1b is the money.")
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
    split = []
    for sd in rec.strategies:
        if sd.ten is None or not sd.ten.known:
            continue
        blended = round(sum(p.net for p in sd.window), 2)
        money = sd.ten.net
        if (blended > 0) - (blended < 0) != (money > 0) - (money < 0):
            reads = _money(money) if sd.ten.n else "no independent trade counted"
            split.append(f"- `{sd.strategy}`: section 1 (blended) reads {_money(blended)} over these sessions; section 1b (money) "
                         f"reads {reads}. Section 1 counts rows that the money sample leaves out (the desk's mirror rows, the drive's "
                         "arms, rows graded by the old window), adds own and what-if rows, and skips no degraded session.")
    if split:
        w("**Sections 1 and 1b disagree in sign for:**")
        w("")
        for line in split:
            w(line)
        w("")
    w("## 1b. Money of the look-back (the sample the money verdict and the profit lock use)")
    w("")
    w("Own shadow trades and what-if windows are never added together (one basis a window). The desk's mirror rows (`_inverted`) are "
      "shown apart and never counted. Rows graded by the old window and the drive's experiment arms are left out and counted. Every dollar "
      "is modelled and holds no fee (\"before fees\"). Under 10 independent trades a figure is \"noisy\", under 30 \"still noisy\".")
    w("")
    for sd in rec.strategies:
        if sd.ten is None:
            w(f"- `{sd.strategy}`: money was not computed for this record.")
            continue
        w(f"- `{sd.strategy}`: {rr.money_text(sd.ten)}")
        if sd.lock is not None:
            w(f"  - Profit lock: {sd.lock.word} (the figures are the line above).")
    w("- The older report `scripts/eod_review.py` prints its own tighten line after any losing day and does not know the profit lock: "
      "this review decides (README, procedure).")
    w("")
    w("## 2. Changes in the window, and what each did")
    w("")
    window_start = rec.sessions[0] if rec.sessions else rec.day
    mine = [r for r in rec.ledger if r.strategy in er.SHADOW_STRATEGIES and r.day >= window_start.isoformat()]
    if not mine:
        w("No change of a shadow strategy is in the ledger for this window (the ledger was started on 23 Nov 2026 with the seed of "
          "the changes of 18 to 21 Nov; a change made by hand with no ledger row is listed below as undocumented).")
    else:
        w("| Change | Strategy | Key | Old -> new | Kind | State | Verdict | Money | Why |")
        w("|---|---|---|---|---|---|---|---|---|")
        for r in mine:
            v = rec.verdicts.get(r.change_id)
            mv = rec.money.get(r.change_id)
            w(f"| `{r.change_id}` | `{r.strategy}` | `{r.key}` | {r.old} -> {r.new} | {r.kind} ({r.intent}) | {r.state} | "
              f"{(v.verdict + ': ' + v.note) if v else '-'} | {(mv.verdict + ': ' + mv.note) if mv else '-'} | {r.reason[:140]} |")
        lost = [r for r in mine if (rec.money.get(r.change_id) is not None and rec.money[r.change_id].verdict in rr.MONEY_FAILED)]
        for r in lost:
            w("")
            w(f"- `{r.change_id}` is `money_lost`: its trades lost money and did worse than before it (or nothing is before it). Its key and direction are "
              f"blocked for the 10-session look-back and the review tries a different step. **The review never undoes a step:** "
              f"undoing it is his decision. Its rollback line: `{r.rollback}`.")
    w("")
    w("## 3. Each shadow strategy today")
    for sd in rec.strategies:
        w("")
        w(f"### `{sd.strategy}`")
        w("")
        p = sd.today
        w(f"- Practice trade today: **{p.label}** (own n={p.own_n}, net {_money(p.own_net)}; what-if n={p.what_if_n}, "
          f"net {_money(p.what_if_net)}; {p.pending} still open or ungraded; {p.excluded_rows} row(s) left out as degraded).")
        if sd.lock is not None:
            w(f"- Profit lock: {sd.lock.text()}.")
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
                "blocked": list(d.blocked), "code_items": list(d.code_items), "profit_lock": _lock_json(d.profit_lock)}

    return {
        "day": rec.day.isoformat(), "generated_at": rec.generated_at.astimezone(dt.UTC).isoformat(),
        "final": rec.finality.final, "finality": rec.finality.line(), "quality": rec.quality_text,
        "sessions": [d.isoformat() for d in rec.sessions],
        "strategies": [{
            "strategy": s.strategy, "practice_today": s.today.label, "own_n": s.today.own_n, "what_if_n": s.today.what_if_n,
            "conditions": [{"cid": c.cid, "count": c.count, "keys": list(c.keys), "no_lever": None if c.keys else c.no_lever_reason}
                           for c in s.conditions],
            "decision": step(s.decision), "change_id": s.change_id,
            "window": [{"day": p.day.isoformat(), "label": p.label, "n": p.n, "net": p.net, "money": _day_money_json(p)}
                       for p in s.window],
            "money": {"ten_sessions": None if s.ten is None else _sample_json(s.ten), "lock": _lock_json(s.lock)}}
            for s in rec.strategies],
        "verdicts": {k: {"verdict": v.verdict, "note": v.note} for k, v in rec.verdicts.items()},
        "money_verdicts": {k: {"verdict": v.verdict, "note": v.note, "session": v.session.isoformat() if v.session else None,
                               "window": [d.isoformat() for d in v.window], "stored": v.stored, "detail": v.detail}
                           for k, v in rec.money.items()},
        "code_items": list(rec.code_items), "events": list(rec.events_written), "not_claimed": NOT_CLAIMED,
    }


def default_window(practice: Mapping[tuple[str, dt.date], rr.DayPractice], strategy: str,
                   sessions: Sequence[dt.date]) -> tuple[rr.DayPractice, ...]:
    return tuple(practice[(strategy, d)] for d in sessions if (strategy, d) in practice)
