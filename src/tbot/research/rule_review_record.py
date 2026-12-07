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
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.learning.change_ledger_door import LedgerRow
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import fair_price_null as fp
from tbot.research import pnl_summary as pnl
from tbot.research import practice_splits as ps
from tbot.research import rule_review as rr
from tbot.research import stop_pair as sp
from tbot.research import trade_book as tb

__all__ = ["DayRecord", "StrategyDay", "WhyFacts", "freeze_lines", "long_term_why", "progress_json", "progress_text", "record_json", "render_markdown", "why_facts", "why_lines"]

NOT_CLAIMED = (
    "Not claimed: that looser rules give good trades (the ten-session results judge that); that a step has an effect; that any "
    "lever exists for a condition with no dial; any edge. What-if grades are provisional (carried copies of quotes: 14.2% of the "
    "19 Nov grades flip on the next fresh bid). A daily step restarts a strategy's learning window; the look-back reads across "
    "versions and marks each change from the ledger. Promotion to paper stays blocked while daily tuning runs (plan decision 68). "
    "Also, a money verdict is not a finding: its dollars are modelled and hold no fee, it is one regime, and no trade is traced to one "
    "setting. A strategy in profit over ten sessions is not shown to work; the figures and their n are the whole claim. The profit "
    "lock and the money verdict only decide whether the review steps a strategy: they never undo a step and never touch paper. "
    "\"Better\" here means fewer wrong trades on the recorded evidence, with its noise label: it is not \"more profitable\". A split "
    "that passes found a pattern in a small sample, not an edge; the constants (5 windows on 3 sessions a side, t of 2.0) were set by a "
    "simulation of noise, not by the data. A trade card's sentence says what the recorded prices show, never a cause they do not show. "
    "Every paper proposal is a hypothesis for his word and is never applied by the review."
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
    splits: tuple[ps.SplitResult, ...] = ()
    """The fixed split list's results for this strategy (DR-LEARN): every split and direction, with its first failed condition."""
    why: WhyFacts | None = None
    """The "why no trade" facts (nearest miss, data gaps, the recorders' own lines)."""
    progress: Any = None
    """The promotion progress (`tier_promotion.EligibilitySnapshot`, duck-typed) or ``None`` when it could not be read."""
    freeze: Any = None
    """The strategy's `promotion_freeze.FreezeEntry`, or ``None`` when it is not frozen."""
    freeze_reason: str | None = None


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
    book: tb.TradeBook | None = None
    """The trade book of the day (:mod:`tbot.research.trade_book`): every paper lot, every practice window, every raw MACD/RSI signal."""
    paper_results: tuple[ps.LongTermResult, ...] = ()
    paper_proposals: tuple[rr.PaperProposal, ...] = ()
    paper_notes: tuple[str, ...] = ()
    freeze_lines: tuple[str, ...] = ()
    """Lines about the freeze file (unreadable, FREEZE BROKEN, the auto-promotion row to set)."""
    splits_k: int = 0
    fair_price: fp.FairPriceDay | None = None
    """The day's paper lots against a modelled fair-price null (F12, :mod:`tbot.research.fair_price_null`); ``None`` = not built."""
    stop_pair: sp.StopPairDay | None = None
    """The day's paper lots replayed at a 15% stop and at a 20% stop (F14, :mod:`tbot.research.stop_pair`); ``None`` = not built."""
    arms: Any | None = None
    """The evening arms table (W3, 27 Nov 2026: ``scripts/daily_rule_review.py`` ``ArmsReport``): the lines of sections 5b and 5c and their JSON keys; ``None`` = not built.
    It replaces F14's 15%-against-20% table, which stays importable and is no longer drawn."""
    gap_max: Any | None = None
    """The gap-max practice copy (7 Dec 2026: :class:`tbot.research.gap_max_shadow.GapMaxReport`): section 5e and the JSON key ``gap_max``; ``None`` = not built."""
    gap_max_versions: Mapping[str, str] | None = None
    """The versions of the gap-max practice copy the evening ran under (``{"gm": ..., "tp": ...}``), written even when its block faulted; ``None`` = not known."""
    kill3_lines: tuple[str, ...] = ()
    """The Kill-3 report (MONEY-FIGURES, 25 Nov 2026): the lines of :func:`tbot.research.eod_review.kill3_lines`, the SAME lines the
    end-of-day review prints. A report: it stops nothing."""


@dataclass(frozen=True, slots=True)
class WhyFacts:
    """What the day file says about WHY a strategy did not trade (or traded little), beside the refusing conditions."""

    nearest: str = "not recorded"
    gaps: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    """The recorders' own lines (the drive's "no row" reasons, the desk's silence and attribution lines)."""


def _money(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


MIRROR_WORDS = "mirror (the opposite bet; not the desk's trade)"
"""How the desk's ``_inverted`` rows are named wherever they are printed (F13)."""


def practice_cell(p: rr.DayPractice) -> str:
    """One cell of the section 1 table. The desk's plain and mirror rows are printed apart (F13, 24 Nov 2026), each with its windows,
    wins and dollars, and NO pooled desk figure exists: ``what-if n=6 w0 -$162.00; mirror (the opposite bet; not the desk's trade)
    n=4 w4 +$547.00``. Every other strategy keeps its cell. ``n`` of a desk's what-if cell is its PLAIN stream's windows (the union's
    count, which answers "did it trade", is in the JSON as ``pooled_n``)."""
    if p.label == "none":
        return "no trade"
    if p.strategy != "signal_desk" or p.pooled_n is None:
        return f"{p.label} n={p.n} {_money(p.net)}"
    if p.label == "own":
        head = f"own n={p.own_n} w{p.own_wins} {_money(p.own_net)}"
    elif p.what_if_n == 0:
        # a stream with no window has no net: "none", never a measured-looking "n=0 w0 +$0.00" (review of 24 Nov, F13 finding 1)
        head = "what-if: none (no plain window)"
    else:
        head = f"what-if n={p.what_if_n} w{p.what_if_wins} {_money(p.what_if_net)}"
    if p.mirror_n:
        # "; " and never " | ": the cell sits inside the markdown table of section 1, where a pipe ends the cell and shifts every
        # later column (the verifier of 24 Nov, F13-S1: 12 to 14 cells against a header of 11)
        head += f"; {MIRROR_WORDS} n={p.mirror_n} w{p.mirror_wins} {_money(p.mirror_net)}"
    return head


def _desk_streams(p: rr.DayPractice) -> bool:
    """True for the signal desk's what-if basis with its two streams (an own trade, or another strategy, has one count)."""
    return p.strategy == "signal_desk" and p.pooled_n is not None and p.own_n == 0


def practice_count_words(p: rr.DayPractice) -> str:
    """What the ``n`` of a day's practice trade counts, in words (F13, the review of 24 Nov, finding 2). The desk's ``n`` is the union of its
    plain and mirror windows (the first verdict's "did it trade" count) while its ``net`` is the plain stream's: on 23 Nov the cell said
    plain 3 and mirror 4 and the week line said 5. So the week line says ``n=7 windows of both streams (plain 3, mirror 4)``. Every other
    strategy keeps ``n=<count>``."""
    if _desk_streams(p) and p.mirror_n:
        return f"n={p.n} windows of both streams (plain {p.what_if_n}, mirror {p.mirror_n})"
    return f"n={p.n}"


def _n_words(p: rr.DayPractice) -> tuple[str, str]:
    """``(what the JSON's n counts, what its net is)`` for one day of one strategy."""
    if p.label == "none":
        return "no window", "no window"
    if p.label == "own":
        return "the strategy's own windows", "the strategy's own windows"
    if _desk_streams(p):
        return "windows of both streams (plain and mirror): the first verdict's count", "the plain stream"
    return "what-if windows", "what-if windows"


def _mirror_json(p: rr.DayPractice) -> dict[str, Any] | None:
    """The desk's mirror stream of one session (``n``, ``wins``, ``net``); ``None`` for every other strategy."""
    if p.strategy != "signal_desk" or p.pooled_n is None:
        return None
    return {"n": p.mirror_n, "wins": p.mirror_wins, "net": p.mirror_net, "what": "the opposite bet; not the desk's trade"}


def why_facts(strategy: str, *, review: er.DayReview, settings: Mapping[str, Any], bars_today: Sequence[Mapping[str, Any]] = (),
              rows_today: Sequence[Any] = ()) -> WhyFacts:
    """The nearest miss, the data gaps and the recorders' own lines for ``strategy`` (DR-LEARN, brief section 4). Pure.

    * the drive: the largest ``|move|`` of the day that stayed inside the trigger (parsed from its own notes), against the trigger;
    * `macd_rsi`: for each side the bar with the smallest distance of RSI to its line, and whether the histogram turn held;
    * the desk: the highest contract score of a view that stayed under the act bar, against the act bar and the shadow bar;
    * `long_term`: the refusing rules (the conditions) and the entry orders that were cancelled; its nearest miss is not computed here."""
    funnel = review.funnels.get(strategy)
    gaps: list[str] = []
    if funnel is not None:
        for stage, label in (("no_chain", "cycles with no chain snapshot"), ("no_note", "cycles with no note from it"),
                             (er.UNKNOWN_CLIPPED, "notes cut at the ledger's limit before their stage")):
            if funnel.stages.get(stage):
                gaps.append(f"{funnel.stages[stage]} {label}")
    if strategy == "opening_drive":
        moves = funnel.drive_moves if funnel is not None else []
        if moves:
            at, move, thr = max(moves, key=lambda m: abs(m[1]))
            nearest = (f"{move:+.2%} against the +/-{thr:.2%} trigger at {at.astimezone(ET):%H:%M} ET ({thr - abs(move):.2%} of the open "
                       f"away; read from the drive's own notes)")
        else:
            nearest = "not recorded (no note said how far the move stayed inside the trigger)"
        return WhyFacts(nearest, tuple(gaps), tuple(review.what_if_silence))
    if strategy == "macd_rsi":
        low, high, flat = (settings.get(k) for k in ("macd_rsi_rsi_low", "macd_rsi_rsi_high", "macd_rsi_adx_flat"))
        if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (low, high, flat)) or not bars_today:
            return WhyFacts("not recorded (no readable bar reading today)", tuple(gaps))
        replay = ps.replay_macd_bars(bars_today, rsi_low=float(low), rsi_high=float(high), adx_flat=float(flat))
        parts: list[str] = []
        for side, shape, dist in (("calls", "call_shape", lambda b: b.rsi - float(low)), ("puts", "put_shape", lambda b: float(high) - b.rsi)):
            cands = [b for b in replay if b.rsi is not None and dist(b) > 0 and getattr(b, shape)]
            turn = "the histogram turn held" if cands else "the histogram turn did not hold"
            if not cands:
                cands = [b for b in replay if b.rsi is not None and dist(b) > 0]
            if cands:
                best = min(cands, key=dist)
                parts.append(f"{side}: RSI {best.rsi:.1f} at {best.closes_at.astimezone(ET):%H:%M} ET, {dist(best):.1f} point(s) from the "
                             f"{low if side == 'calls' else high:g} line, {turn}")
        statuses = Counter(str(b.get("status") or "") for b in bars_today)
        for st, label in (("warming", "bars still warming"), ("stale", "stale bars"), ("gap", "bars with a hole"), ("no-bars", "slots with no bar")):
            if statuses.get(st):
                gaps.append(f"{statuses[st]} {label}")
        degraded = sum(m for lvl, m in review.levels.items() if lvl in er.DEGRADED_LEVELS)
        if degraded:
            gaps.append(f"{degraded:.0f} minute(s) at capability L0 to L2")
        return WhyFacts("; ".join(parts) or "not recorded (no bar had an RSI beyond a line)", tuple(gaps))
    if strategy == "signal_desk":
        below = [r for r in rows_today if r.signal in er.DESK_BELOW_BAR_SIGNALS and "_inverted" not in str(r.signal) and r.confidence is not None]
        act, shadow = settings.get("learning_act_threshold"), settings.get("signal_desk_shadow_act_threshold")
        if below:
            best = max(below, key=lambda r: r.confidence)
            nearest = (f"the highest contract score of a view under the act bar was {best.confidence:.3f} ({best.signal}) against the "
                       f"act bar {act} and the shadow bar {shadow}")
        else:
            nearest = "no view reached the shadow bar today, so no contract score exists to compare"
        return WhyFacts(nearest, tuple(gaps), (*review.desk_silence, *review.desk_also))
    return WhyFacts("the cheapest friction of a refused pick against the R6 line is not computed by this review", tuple(gaps),
                    tuple(review.cancels))


def _clock(at: dt.datetime) -> str:
    return f"{at.astimezone(ET):%a %d %b %Y, %H:%M} ET"


def _figure_json(f: rr.BasisFigure, summary: pnl.PnlSummary | None = None) -> dict[str, Any]:
    return {"n": f.n, "wins": f.wins, "net": f.net, "per_trade": None if f.per_trade is None else round(f.per_trade, 2),
            "raw_n": f.raw_n, "raw_net": f.raw_net,
            "summary": None if summary is None else pnl.summary_json(summary)}


def _sample_json(s: rr.MoneySample) -> dict[str, Any]:
    chosen = s.summary()
    return {"basis": s.basis, "known": s.known, "n": s.n, "wins": s.wins, "net": s.net,
            "per_trade": None if s.per_trade is None else round(s.per_trade, 2),
            # MONEY-FIGURES (25 Nov 2026): the chosen basis's SE and one-sided 95% t bound, or why it has none (None = not recorded).
            "se": None if chosen is None or chosen.se is None else round(chosen.se, 2),
            "lower": None if chosen is None or chosen.lower is None else round(chosen.lower, 2),
            "summary": None if chosen is None else pnl.summary_json(chosen),
            "se_why": "the windows' dollars were not recorded" if chosen is None and s.known and s.n else (
                None if chosen is None else chosen.se_why),
            "own": _figure_json(s.own, s.summary("own")), "what_if": _figure_json(s.what_if, s.summary("what-if")),
            "sessions": [d.isoformat() for d in s.sessions], "skipped_degraded": [d.isoformat() for d in s.skipped],
            "clean_sessions": len(s.sessions), "asked_sessions": s.asked,
            "old_window_n": s.old_window_n, "old_window_rows": s.old_window_rows, "experiment_rows": s.experiment_rows,
            "mirror_n": s.mirror_n, "mirror_wins": s.mirror_wins, "mirror_net": s.mirror_net, "fees": "before fees",
            "noise": er.noise_label(s.n),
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
            "mirror_wins": m.mirror_wins, "old_window_n": m.old_window_n, "old_window_rows": m.old_window_rows,
            "experiment_rows": m.experiment_rows, "own_raw_n": m.own_raw_n, "own_raw_net": m.own_raw_net, "what_if_raw_n": m.what_if_raw_n,
            "what_if_raw_net": m.what_if_raw_net}


def _step_text(decision: rr.StepProposal | rr.NoStep) -> list[str]:
    if isinstance(decision, rr.StepProposal):
        return [f"**{decision.intent.upper()} one step (proposed, not yet applied):** `{decision.key}` {decision.old} -> {decision.new}.",
                f"Condition: {decision.condition} (n={decision.condition_count}). Why: {decision.reason}.",
                f"Expected effect: {decision.expected_effect}. Direction: {decision.cite}.",
                f"Rollback: `{decision.rollback}`. Evidence label: {decision.evidence.get('label', 'I')}.",
                "Not applied until he approves this day's list (his words, Sun 22 Nov 2026, 23:40:52 ET: \"dont make any changes "
                "doreclty tell me what changes you are planning to make once i apoiorve go ahead\"): he records it in his own terminal "
                "with `scripts/approve_shadow_steps.py <change id> --words \"...\"`; only then `scripts/apply_shadow_step.py <change id>` "
                "(one writer, dry run first) applies it, and it recomputes the value."]
    lines = [f"**No step:** {decision.reason}."]
    if decision.no_lever:
        lines.append("No lever: " + " | ".join(decision.no_lever))
    if decision.blocked:
        lines.append("Blocked: " + " | ".join(decision.blocked))
    return lines


def freeze_lines(freeze: Any, progress: Mapping[str, Any], settings: Mapping[str, Any]) -> list[str]:
    """Lines for section 4 about the freeze (DR-LEARN): an unreadable file, a broken freeze, and the one settings row the review lists for
    his yes while any strategy is frozen. **The review never writes any of it.**"""
    out: list[str] = []
    if freeze is None:
        return out
    if freeze.unreadable is not None:
        out.append(f"The freeze file could not be read ({freeze.unreadable}): no shadow strategy was stepped this evening. Fix or remove "
                   f"`{freeze.path}` (only `scripts/review_freeze.py` writes it).")
        return out
    for strategy, entry in freeze.entries.items():
        snap = progress.get(strategy)
        if snap is not None and entry.version_at_freeze is not None and snap.parameter_version > entry.version_at_freeze:
            started = getattr(snap, "window_started_at", None)
            out.append(f"FREEZE BROKEN for `{strategy}` at {'an unknown time' if started is None else started.astimezone(ET).strftime('%d %b %H:%M ET')}: "
                       f"its parameter version is {snap.parameter_version}, newer than {entry.version_at_freeze} at the freeze, so the "
                       "promotion clock restarted. It stays frozen until you decide (`scripts/review_freeze.py unfreeze`).")
    if freeze.entries and settings.get("shadow_auto_promotion_enabled") is True:
        names = ", ".join(f"`{s}`" for s in freeze.entries)
        out.append(f"{names} is frozen for promotion, but `shadow_auto_promotion_enabled` is true: after 5 independent trades it can write "
                   "a tuned value with a version bump and restart the promotion clock. For your one-row yes: `python -m "
                   "tbot.storage.config_sync --set shadow_auto_promotion_enabled=false` (dry run first). The review never writes it.")
    return out


def long_term_why(review: er.DayReview, facts: WhyFacts) -> list[str]:
    """The same block for `long_term` (paper): what refused its picks, the nearest miss and the data gaps. A paper strategy has no step."""
    f = review.funnels.get("long_term")
    if f is not None and f.refusing:
        refused = ", ".join(f"{k} {n}" for k, n in sorted(f.refusing.items()))
        sole = "" if not f.sole else "; sole blocker " + ", ".join(f"{k} {n}" for k, n in sorted(f.sole.items()))
        refused = f"{refused}{sole}"
    else:
        refused = "no refusing rule was recorded for it today (a rule that said no and left no note is not counted as zero)"
    gaps = "; ".join(facts.gaps) if facts.gaps else "none recorded (\"not recorded\" is not zero)"
    out = ["Why no trade (or why few): `long_term` (paper: no step, only a proposal for your word)",
           f"  - Refused by: {refused}.", f"  - Nearest miss: {facts.nearest}.", f"  - Data gaps: {gaps}."]
    out.extend(f"  - {line.strip().removeprefix('- ').strip()}" for line in facts.extra)
    return out


def why_lines(sd: StrategyDay) -> list[str]:
    """The block that comes BEFORE any step (his 14:04:48 ET words: "if no trades it have to look why no trades"): what refused the strategy
    and how often, the nearest miss, the data gaps, then the step or why none. **A day with no practice trade never gets a loosen step
    unless the refusing rule has a dial with room and a reach of at least one recorded near-miss** (README rule 4, amended 22 Nov 2026)."""
    refusals = [c for c in sd.conditions if c.cid not in rr.DATA_GAP_CONDITIONS]
    gaps = [c for c in sd.conditions if c.cid in rr.DATA_GAP_CONDITIONS]
    out = [f"Why no trade (or why few): `{sd.strategy}`"]
    if refusals:
        parts = []
        for c in refusals:
            lever = "" if c.keys else f" (no lever: {c.no_lever_reason})"
            parts.append(f"{c.label} (n={c.count}){lever}")
        out.append("  - Refused by: " + "; ".join(parts) + ".")
    else:
        out.append("  - Refused by: no refusing rule was recorded for it today (a rule that said no and left no note is not counted as zero).")
    why = sd.why or WhyFacts()
    out.append(f"  - Nearest miss: {why.nearest}.")
    clipped_said = any(c.cid == "drive.unknown_clipped" for c in gaps)
    gap_parts = [f"{c.label} (n={c.count})" for c in gaps] + [g for g in why.gaps if not (clipped_said and "cut at the ledger's limit" in g)]
    out.append("  - Data gaps: " + ("; ".join(gap_parts) if gap_parts else "none recorded (\"not recorded\" is not zero)") + ".")
    for line in why.extra:
        out.append(f"  - {line.strip().removeprefix('- ').strip()}")
    d = sd.decision
    if isinstance(d, rr.StepProposal):
        out.append(f"  - Step: {d.intent} `{d.key}` {d.old} -> {d.new} ({d.condition}).")
    else:
        out.append(f"  - Step: no step because {d.reason}.")
    return out


def progress_json(snap: Any, entry: Any = None, reason: str | None = None) -> dict[str, Any] | None:
    """The promotion progress of one strategy as plain JSON (duck-typed `tier_promotion.EligibilitySnapshot`), with the freeze."""
    if snap is None:
        return None
    started = getattr(snap, "window_started_at", None)
    version_at = getattr(entry, "version_at_freeze", None) if entry is not None else None
    broken = entry is not None and version_at is not None and getattr(snap, "parameter_version", 0) > version_at
    return {"trades": snap.trades, "trading_days": snap.trading_days, "win_rate": snap.win_rate, "avg_pnl_dollars": snap.avg_pnl_dollars,
            "version": snap.parameter_version, "window_started_at": None if started is None else started.astimezone(dt.UTC).isoformat(),
            "eligible": snap.eligible, "reasons": list(snap.reasons), "bar": {"trades": er.FLOOR_TRADES, "days": 5, "win_rate": 0.80, "avg": 0.0},
            "frozen": entry is not None, "freeze_reason": reason, "freeze_broken": bool(broken),
            "frozen_at_version": version_at}


def progress_text(strategy: str, snap: Any, entry: Any = None, reason: str | None = None) -> str:
    """The line of each shadow strategy: how far it is from the promotion bar (30 trades, 5 days, 80% wins, an average of $0 or better), the
    version, and what a freeze would do. It never promotes: promotion is his word and the `<strategy>_mode` setting."""
    if snap is None:
        return f"Promotion progress of `{strategy}`: could not be read (unknown, not zero)."
    win = "no win rate yet" if snap.win_rate is None else f"win rate {snap.win_rate:.0%} against 80%"
    avg = "no average yet" if snap.avg_pnl_dollars is None else f"average {_money(snap.avg_pnl_dollars)} against $0"
    started = "no window yet" if snap.window_started_at is None else f"since {snap.window_started_at.astimezone(ET):%d %b %H:%M} ET"
    head = (f"Promotion progress of `{strategy}` (version {snap.parameter_version}, {started}): {snap.trades} trades of 30, "
            f"{snap.trading_days} days of 5, {win}, {avg}")
    if reason is not None:
        broken = (entry is not None and getattr(entry, "version_at_freeze", None) is not None
                  and snap.parameter_version > entry.version_at_freeze)
        tail = (f"; **FREEZE BROKEN**: its parameter version is {snap.parameter_version}, newer than {entry.version_at_freeze} at the freeze "
                f"(a hand `--set` or shadow auto-promotion): the promotion clock restarted, and it stays frozen until you decide"
                if broken else f"; FROZEN ({reason})")
        return head + tail + ". The review never promotes: promotion is your word."
    return (head + ". If you freeze it now, the clock starts at this version's start and every step of the review restarts it; "
            "the review never freezes by itself (`scripts/review_freeze.py`, with your words).")


def render_gap_max_section(report: Any | None) -> list[str]:
    """Section 5e: the practice exit at the gap's maximum (watch only). ``None``: not built (unknown, not zero)."""
    head = "## 5e. Practice exit: sell at the gap's maximum (watch only)"
    if report is None:
        return [head, "The gap-max practice copy was not built for this record (unknown, not zero).", ""]
    return [head, "", *report.lines, ""]


def gap_max_json(report: Any | None) -> dict[str, Any] | None:
    return None if report is None else report.json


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
      "`what-if` = counterfactual or risk-refused graded rows, counted as practice trades for the drive and the desk only. The desk's "
      "`mirror` rows are the OPPOSITE bet of its plain rows: they are printed apart, never added to the desk's figure, and are not the "
      "desk's trades (a day with only mirror rows still counts as a day the desk traded). Note: this table counts the drive's experiment "
      "arms and the rows graded by the old window, adds own and what-if rows, and skips no degraded session; section 1b is the money.")
    w("")
    w("| Strategy | " + " | ".join(f"{d:%d %b}" for d in rec.sessions) + " |")
    w("|---|" + "---|" * len(rec.sessions))
    for sd in rec.strategies:
        cells = []
        by_day = {p.day: p for p in sd.window}
        for d in rec.sessions:
            p = by_day.get(d)
            cells.append("-" if p is None else practice_cell(p))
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
                         f"reads {reads}. Section 1 counts rows that the money sample leaves out (the drive's "
                         "arms, rows graded by the old window), adds own and what-if rows, and skips no degraded session.")
    if split:
        w("**Sections 1 and 1b disagree in sign for:**")
        w("")
        for line in split:
            w(line)
        w("")
    w("## 1b. Money of the look-back (the sample the money verdict and the profit lock use)")
    w("")
    w("Own shadow trades and what-if windows are never added together (one basis a window). The desk's mirror rows (`_inverted`, the "
      "opposite bet) are shown apart and never counted. Rows graded by the old window and the drive's experiment arms are left out and counted. Every dollar "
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
    w("## 1c. Every trade of the day (all four strategies)")
    w("")
    if rec.book is None:
        w("The trade book was not built for this record.")
    else:
        for line in tb.render_cards(rec.book):
            w(line)
    w("")
    w("## 1d. Paper lots against a fair-price null (modelled)")
    w("")
    if rec.fair_price is None:
        w("The fair-price null was not built for this record (unknown, not zero).")
    else:
        for line in fp.render_lines(rec.fair_price):
            w(line)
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
        mirror_today = ("" if not (p.strategy == "signal_desk" and p.pooled_n is not None and p.mirror_n)
                        else f"; {MIRROR_WORDS} n={p.mirror_n}, {p.mirror_wins} right, net {_money(p.mirror_net)}")
        what_if_today = ("what-if: no plain window" if p.strategy == "signal_desk" and p.pooled_n is not None and p.what_if_n == 0
                         else f"what-if n={p.what_if_n}, net {_money(p.what_if_net)}")
        w(f"- Practice trade today: **{p.label}** (own n={p.own_n}, net {_money(p.own_net)}; {what_if_today}"
          f"{mirror_today}; {p.pending} still open or ungraded; {p.excluded_rows} row(s) left out as degraded).")
        if sd.lock is not None:
            w(f"- Profit lock: {sd.lock.text()}.")
        if sd.progress is not None or sd.freeze_reason is not None:
            w(f"- {progress_text(sd.strategy, sd.progress, sd.freeze, sd.freeze_reason)}")
        elif sd.strategy in er.SHADOW_STRATEGIES:
            w(f"- {progress_text(sd.strategy, None)}")
        w("")
        for line in why_lines(sd):
            w(line)
        w("")
        if sd.conditions:
            w("- What refused it, most first (with each dial and its reach):")
            for c in sd.conditions:
                dial = ", ".join(f"`{k}`" for k in c.keys) if c.keys else f"**no dial** ({c.no_lever_reason})"
                reach = "; ".join(f"`{k}`: at most {n} bar(s)" for k, n in c.reach.items() if n is not None)
                w(f"  - {c.label} (`{c.cid}`): n={c.count}; dial: {dial}" + (f"; {reach}" if reach else "") + (f". {c.note}" if c.note else ""))
        else:
            w("- No refusal condition was recorded for it today.")
        if sd.splits:
            w("- The fixed split list (evidence for a step; first pass in the fixed order wins):")
            w("")
            for line in ps.render_results(sd.strategy, sd.splits).splitlines():
                w(f"  {line}")
            if not isinstance(sd.decision, rr.StepProposal) and any(r.passed for r in sd.splits):
                for r in sd.splits:
                    if r.passed:
                        w(f"  - {r.sid} {r.direction}: would have stepped; not applied: {sd.decision.reason}")
            w("")
        for line in _step_text(sd.decision):
            w(f"- {line}")
        if sd.change_id:
            w(f"- Ledger row written BEFORE any change: `{sd.change_id}` (state `proposed`).")
    w("")
    w("## 4. Needs code, or your word (conditions with no shadow dial)")
    w("")
    items = list(rec.code_items) + list(rec.freeze_lines)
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
    if rec.kill3_lines:
        # MONEY-FIGURES (25 Nov 2026): the Kill-3 report, the SAME lines the end-of-day review prints (one function, two callers).
        for line in rec.kill3_lines:
            w(line if line.startswith("  ") else f"- {line}")
        w("")
    w("### Paper proposals (the same analysis as the shadow strategies; proposals only, never applied, never a ledger row)")
    w("")
    for note in rec.paper_notes:
        w(note if note.startswith((" ", "Why no trade")) else f"- {note}")
    if rec.paper_proposals:
        for prop in rec.paper_proposals:
            w("")
            for line in prop.lines():
                w(f"    {line}")
    else:
        w("- No paper proposal today: no split of `long_term` passed the test (a sample under 5 lots on 3 sessions is never enough).")
    for r in rec.paper_results:
        w(f"- {r.line()}" + (f" ({r.note})" if r.note and not r.passed else ""))
    held = "; ".join(f"`{k}` ({why})" for k, why in rr.PAPER_HELD_KEYS.items())
    w(f"- Not proposed, held by you: {held}.")
    w("")
    version = "not built" if rec.arms is None else rec.arms.version
    w(f"## 5b. The arms against the live rules (arms version {version}); his target first")
    w("")
    if rec.arms is None:
        w("The arms table was not built for this record (unknown, not zero).")
    else:
        for line in rec.arms.lines:
            w(line)
    w("")
    w("## 5c. Paper changes and how each responded")
    w("")
    if rec.arms is None:
        w("The change log was not built for this record (unknown, not zero).")
    else:
        for line in rec.arms.change_lines:
            w(line)
    w("")
    for line in render_gap_max_section(rec.gap_max):
        w(line)
    if rec.stop_pair is not None:
        w("## 5d. The 15% and the 20% stop on the same lots (F14, kept for a caller that builds it; the arms table above supersedes it)")
        w("")
        for line in sp.render_lines(rec.stop_pair):
            w(line)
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


def _finite_or_none(value: float | None) -> float | None:
    """A t of +/-infinity (no spread at all) is not strict JSON: it is written as null, never as the word Infinity."""
    return None if value is None or value != value or abs(value) == float("inf") else round(value, 3)


def _split_json(r: ps.SplitResult) -> dict[str, Any]:
    return {"sid": r.sid, "direction": r.direction, "key": r.key, "basis": r.basis, "passed": r.passed, "failed": r.failed,
            "old": r.old, "new": r.new, "reach": r.reach, "t": _finite_or_none(r.t),
            "zone": {"n": r.zone.n, "sessions": r.zone.sessions, "mean": r.zone.mean}, "other": {"n": r.other.n,
            "sessions": r.other.sessions, "mean": r.other.mean}, "no_room": r.no_room, "widen_for_word": r.widen_for_word,
            "note": r.note, "left_out": r.left_out}


def _why_json(sd: StrategyDay) -> dict[str, Any]:
    why = sd.why or WhyFacts()
    refusing = [c for c in sd.conditions if c.cid not in rr.DATA_GAP_CONDITIONS]
    gaps = [c for c in sd.conditions if c.cid in rr.DATA_GAP_CONDITIONS]
    return {"refused_by": [{"cid": c.cid, "label": c.label, "n": c.count, "keys": list(c.keys), "reach": dict(c.reach),
                            "no_lever": None if c.keys else c.no_lever_reason} for c in refusing],
            "nearest_miss": why.nearest, "data_gaps": [{"cid": c.cid, "label": c.label, "n": c.count} for c in gaps] + list(why.gaps),
            "recorders": list(why.extra)}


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
            "mirror_today": _mirror_json(s.today),
            "conditions": [{"cid": c.cid, "count": c.count, "keys": list(c.keys), "no_lever": None if c.keys else c.no_lever_reason}
                           for c in s.conditions],
            "decision": step(s.decision), "change_id": s.change_id,
            "window": [{"day": p.day.isoformat(), "label": p.label, "n": p.n, "net": p.net, "money": _day_money_json(p),
                        "mirror": _mirror_json(p), "pooled_n": p.pooled_n,
                        "plain_n": p.what_if_n if _desk_streams(p) else None,
                        "n_counts": _n_words(p)[0], "net_counts": _n_words(p)[1]}
                       for p in s.window],
            "money": {"ten_sessions": None if s.ten is None else _sample_json(s.ten), "lock": _lock_json(s.lock)}}
            for s in rec.strategies],
        "verdicts": {k: {"verdict": v.verdict, "note": v.note} for k, v in rec.verdicts.items()},
        "money_verdicts": {k: {"verdict": v.verdict, "note": v.note, "session": v.session.isoformat() if v.session else None,
                               "window": [d.isoformat() for d in v.window], "stored": v.stored, "detail": v.detail}
                           for k, v in rec.money.items()},
        "code_items": list(rec.code_items), "events": list(rec.events_written), "not_claimed": NOT_CLAIMED,
        "trades": [tb.card_json(c) for c in rec.book.cards] if rec.book is not None else None,
        "trade_counts": dict(rec.book.counts) if rec.book is not None else None,
        "trade_notes": list(rec.book.notes) if rec.book is not None else [],
        "splits": {s.strategy: {"k": ps.splits_tested(s.splits), "results": [_split_json(r) for r in s.splits]} for s in rec.strategies},
        "why_no_trade": {s.strategy: _why_json(s) for s in rec.strategies},
        "promotion": {s.strategy: progress_json(s.progress, s.freeze, s.freeze_reason) for s in rec.strategies},
        "freeze": list(rec.freeze_lines),
        "paper_proposals": [{"pid": p.pid, "key": p.key, "old": p.old, "new": p.new, "meaning": p.meaning, "evidence": list(p.evidence),
                             "rollback": p.rollback, "if_yes": p.if_yes, "label": p.label} for p in rec.paper_proposals],
        "paper_results": [{"sid": r.sid, "key": r.key, "move": r.move, "old": r.old, "new": r.new, "passed": r.passed, "failed": r.failed,
                           "n": r.n, "sessions": r.sessions, "mean": r.mean, "t": _finite_or_none(r.t), "net_now": r.net_now, "net_with": r.net_with,
                           "changed": r.changed, "worst": r.worst, "note": r.note} for r in rec.paper_results],
        "paper_held": dict(rr.PAPER_HELD_KEYS),
        "fair_price": None if rec.fair_price is None else fp.to_json(rec.fair_price),
        "stop_pair": None if rec.stop_pair is None else sp.to_json(rec.stop_pair),
        "arms": None if rec.arms is None else rec.arms.json["arms"],
        "paper_changes": None if rec.arms is None else rec.arms.json["paper_changes"],
        "before_after": None if rec.arms is None else rec.arms.json["before_after"],
        "target": None if rec.arms is None else rec.arms.json["target"],
        "judging": None if rec.arms is None else rec.arms.json["judging"],
        "arms_history": None if rec.arms is None else rec.arms.json["history"],
        "gap_max": gap_max_json(rec.gap_max),
        "gap_max_versions": None if rec.gap_max_versions is None else dict(rec.gap_max_versions),
        "kill3": list(rec.kill3_lines),
    }


def default_window(practice: Mapping[tuple[str, dt.date], rr.DayPractice], strategy: str,
                   sessions: Sequence[dt.date]) -> tuple[rr.DayPractice, ...]:
    return tuple(practice[(strategy, d)] for d in sessions if (strategy, d) in practice)
