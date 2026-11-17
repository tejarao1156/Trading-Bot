"""The stage gates applied to the loop's database (LEARNING-LOOP T3.2, 17 Nov 2026).

``gates.py`` holds the questions as pure functions; this module reads ``rule_loop.sqlite3``,
asks them, and writes the stage, judgement and promotion rows. It runs inside the nightly's
transaction for one session, after that session's results are written, so a run that dies leaves
neither results nor verdicts.

**Order each night** (one session): enter registered candidates into the forward test (S4, no
S1-S3: copies of a live rule and the operator's rules); apply S5 and S6 to every rule in a
forward slot; fill the slots that are free (S3). A retire frees its slot the same night.

**The clock (R3c-B1).** A rule version's S5 and S6 count only the sessions that open AFTER the
instant it filled a slot. A candidate's clock starts at its registration; a watched rule's, at the
cutoff of the session at whose end S3 filled the slot. Everything before is its *watched record*:
stored, shown, never pooled. Learner and council versions go through the same slot.

**Deterministic.** Every instant written here is derived from the session being processed (its
frozen-input cutoff) or from the registry log, never from the wall clock, and every write is
``INSERT OR IGNORE`` on its key: a re-run of the same session on the same input finds its earlier
verdicts in place and writes nothing different.

**Judgements** are spent only by a look that is DUE (100 and 200 exposure sessions), whose rule has
at least 30 closed lots, while fewer than 14 are spent and the period (to 31 Dec 2027) is open and
the canary has passed. A look that is not yet possible waits and spends nothing, and the reason is
returned for the report. A pass writes a ``promotion`` row only when the rule has a
``paper_setting``; ``approved`` stays 0 until the operator runs ``approve``.
"""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import gates, loop_db

__all__ = [
    "RETIRED", "S0", "S4", "S6", "RuleFacts", "StageContext", "StageEvents", "apply_stage_gates",
    "canary_passed", "clock_instant", "closed_lots", "forward_rules", "judgement_count",
    "points_for", "record_canary", "retired_ids", "stage_rows",
]

S0, S4, S6, RETIRED = "S0", "S4", "S6", "RETIRED"
CANARY_KEY = "canary"
FLOOR_KEY = "s5_variance_floor_sd"


@dataclass(frozen=True)
class RuleFacts:
    """What the gates need to know about one registered, non-control rule version."""

    rule_id: str
    version: int
    rule_hash: str
    origin: str
    status_wanted: str
    base: str
    overnight: bool
    max_hold_minutes: int
    max_open_lots: int
    paper_setting: Mapping[str, Any] | None
    registered_at: dt.datetime


@dataclass(frozen=True)
class StageContext:
    """One night's inputs to the gates."""

    session: dt.date
    cutoff: dt.datetime
    """The frozen input's cutoff of ``session``: every stage instant written tonight."""
    run_id: str
    rules: Sequence[RuleFacts]
    """The latest registered version of each non-control rule, as of the session's open."""
    trading_days: Sequence[dt.date]
    list_c: gates.ListCProvider
    resamples: int = stats.S6_RESAMPLES
    trials_total: int | None = None


@dataclass
class StageEvents:
    """What the gates did tonight, for the report and the registry log."""

    entered_s0: list[str] = field(default_factory=list)
    entered_forward: list[tuple[str, int, str]] = field(default_factory=list)
    retired: list[tuple[str, int, str]] = field(default_factory=list)
    judged: list[tuple[str, int, int, str]] = field(default_factory=list)
    promoted: list[tuple[str, int]] = field(default_factory=list)
    waits: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------ reading
def stage_rows(conn, rule_id: str, version: int) -> list[tuple[str, str, str]]:
    """``(entered_at, stage, reason)`` of one rule version, oldest first."""
    return conn.execute(
        "SELECT entered_at, stage, reason FROM stage WHERE rule_id = ? AND version = ? "
        "ORDER BY entered_at", (rule_id, version)).fetchall()


def clock_instant(conn, rule_id: str, version: int) -> dt.datetime | None:
    """When the rule version filled a slot (its first S4 row), or ``None``: its clock has not
    started and every session is watched record."""
    for entered_at, stage, _reason in stage_rows(conn, rule_id, version):
        if stage == S4:
            return dt.datetime.fromisoformat(entered_at)
    return None


def retired_ids(conn, *, before: dt.datetime | None = None) -> set[str]:
    """The rule ids that have a RETIRED stage row (entered before ``before`` when given)."""
    if before is None:
        rows = conn.execute("SELECT DISTINCT rule_id FROM stage WHERE stage = ?",
                            (RETIRED,)).fetchall()
    else:
        rows = conn.execute("SELECT DISTINCT rule_id FROM stage WHERE stage = ? AND entered_at < ?",
                            (RETIRED, loop_db.utc_iso(before))).fetchall()
    return {r[0] for r in rows}


def forward_rules(conn, rules: Sequence[RuleFacts]) -> list[RuleFacts]:
    """The rule versions in a forward slot now: an S4 row and no RETIRED row."""
    gone = retired_ids(conn)
    return [r for r in rules if r.rule_id not in gone
            and clock_instant(conn, r.rule_id, r.version) is not None]


def judgement_count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM judgement").fetchone()[0])


def canary_passed(conn) -> bool:
    """Whether a COMPLETE canary run passed (``rule_loop.py canary``). No record is no pass."""
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (CANARY_KEY,)).fetchone()
    if row is None:
        return False
    try:
        return bool(json.loads(row[0]).get("passed") is True)
    except (ValueError, AttributeError):
        return False


def record_canary(conn, result: stats.CanaryResult, *, now: dt.datetime, seed: int,
                  resamples: int = stats.S6_RESAMPLES) -> bool:
    """Keep a canary run (the registration of its seed and counts) and say whether it passed.

    Only a COMPLETE run at the registered level passes: all four shapes, 10,000 series a shape,
    the S6 alpha, and the S6 resample count. A run with fewer resamples is kept and never passes,
    because it does not test the decision S6 will make."""
    passed = bool(result.passed and resamples >= stats.S6_RESAMPLES)
    body = {"passed": passed, "complete": result.complete, "rule_met": result.rule_met,
            "series_per_shape": result.series_per_shape, "resamples": resamples,
            "allowance": result.allowance, "false_passes": result.false_passes,
            "incomplete_reasons": list(result.incomplete_reasons), "seed": seed,
            "at": loop_db.utc_iso(now)}
    if resamples < stats.S6_RESAMPLES:
        body["incomplete_reasons"].append(
            f"resamples: {resamples} a decision, the registered level is {stats.S6_RESAMPLES}")
    with loop_db.transaction(conn):
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                     (CANARY_KEY, json.dumps(body, sort_keys=True)))
    return passed


def _floor_sd(conn, rule: RuleFacts) -> float:
    """The pre-registered S5 variance floor of a rule: the stored value, raised if the code's own
    has risen, never lowered (R3c-B5: register the floor before any data is read and do not lower
    it afterwards)."""
    key = f"{FLOOR_KEY}:{rule.rule_id}:{rule.version}"
    code = gates.variance_floor_sd(overnight=rule.overnight, max_open_lots=rule.max_open_lots)
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    stored = float(row[0]) if row is not None else None
    chosen = code if stored is None else max(stored, code)
    if stored is None or chosen != stored:
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, repr(chosen)))
    return chosen


def points_for(conn, rule: RuleFacts, clock: dt.datetime | None, tier: str, *,
            counted_from: bool = True) -> list[gates.Point]:
    """The rule version's sessions, after its clock when ``counted_from`` (S5 and S6), or all of
    them (the watched record)."""
    rows = conn.execute(
        "SELECT session_date, judged, exposure, net, closed_net, carried_net, paired_json "
        "FROM session_result WHERE rule_id = ? AND version = ? AND tier = ? "
        "ORDER BY session_date", (rule.rule_id, rule.version, tier)).fetchall()
    out: list[gates.Point] = []
    for day, judged, exposure, net, closed, carried, paired_json in rows:
        date = dt.date.fromisoformat(day)
        if counted_from and (clock is None or not gates.session_open_after(date, clock)):
            continue
        paired = json.loads(paired_json) if paired_json else {}

        def arm(name: str, paired: dict = paired) -> float | None:
            part = paired.get(name) or {}
            return part.get("paired") if part.get("lots_paired") else None

        out.append(gates.Point(session=date, judged=bool(judged), exposure=bool(exposure),
                               net=net, closed_net=closed, carried_net=carried,
                               paired_s=arm("S"), paired_r=arm("R")))
    return out


def closed_lots(conn, rule: RuleFacts, clock: dt.datetime, tier: str) -> int:
    """Counted lots of the rule version, opened after its clock started, that have closed."""
    rows = conn.execute(
        "SELECT DISTINCT lot_no, opened_session FROM lot WHERE rule_id = ? AND version = ? "
        "AND tier = ? AND status = 'closed' AND counted = 1", (rule.rule_id, rule.version, tier)
    ).fetchall()
    return sum(1 for _no, opened in rows
               if gates.session_open_after(dt.date.fromisoformat(opened), clock))


def _lots_not_counted_net(conn, rule: RuleFacts, clock: dt.datetime, tier: str) -> float | None:
    """The net of lots opened in a degraded session after the clock: the sensitivity, never
    pooled. The most recent figure of each lot (``net_so_far`` grows over its life)."""
    rows = conn.execute(
        "SELECT lot_no, opened_session, net_so_far, session_date FROM lot WHERE rule_id = ? "
        "AND version = ? AND tier = ? AND counted = 0 ORDER BY session_date",
        (rule.rule_id, rule.version, tier)).fetchall()
    latest: dict[int, float] = {}
    for lot_no, opened, net, _day in rows:
        if gates.session_open_after(dt.date.fromisoformat(opened), clock) and net is not None:
            latest[lot_no] = net
    return sum(latest.values()) if latest else None


# ------------------------------------------------------------------------------ writing
def _put_stage(conn, rule: RuleFacts, stage: str, entered_at: dt.datetime, reason: str) -> bool:
    """One stage row, if there is not one at this instant. ``True`` when written."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO stage(rule_id, version, rule_hash, stage, entered_at, reason) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (rule.rule_id, rule.version, rule.rule_hash, stage, loop_db.utc_iso(entered_at), reason))
    return cur.rowcount > 0


def _slots_used(conn, rules: Sequence[RuleFacts]) -> int:
    return len(forward_rules(conn, rules))


# ------------------------------------------------------------------------------ the gates
def apply_stage_gates(conn, ctx: StageContext, *, tier: str) -> StageEvents:
    """Apply S0, S4, S5, S6 and S3 for the session just written. Call inside the nightly's
    transaction. Returns what happened."""
    ev = StageEvents()
    rules = list(ctx.rules)
    _enter_registered(conn, rules, ctx, ev)
    _s5_s6(conn, rules, ctx, ev, tier)
    _fill_slots(conn, rules, ctx, ev, tier)
    return ev


def _enter_registered(conn, rules: Sequence[RuleFacts], ctx: StageContext,
                      ev: StageEvents) -> None:
    """S0 for every rule version not seen before; S4 straight away for a candidate with a slot
    free (registered candidates take S4 at their registration instant; the plan's candidates
    1-3 and the operator's rule enter S4 without S1-S3, and each row says so)."""
    gone = retired_ids(conn)
    waiting = sorted((r for r in rules if r.rule_id not in gone
                      and not stage_rows(conn, r.rule_id, r.version)),
                     key=lambda r: (r.origin != "operator", r.registered_at, r.rule_id))
    free = gates.MAX_SLOTS - _slots_used(conn, rules)
    for rule in waiting:
        if rule.status_wanted == "candidate" and free > 0:
            how = ("the operator's own rule enters S4 directly" if rule.origin == "operator"
                   else "registered as a candidate: enters S4 without S1-S3 "
                        "(S1 and S2 need T2.5 and T2.4)")
            if _put_stage(conn, rule, S4, rule.registered_at, f"S4 forward test; {how}"):
                ev.entered_forward.append((rule.rule_id, rule.version, how))
                free -= 1
            continue
        if _put_stage(conn, rule, S0, rule.registered_at,
                      f"S0 registered, wants {rule.status_wanted}; "
                      f"waits for a forward slot ({gates.MAX_SLOTS} at a time)"):
            ev.entered_s0.append(rule.rule_id)


def _s5_s6(conn, rules: Sequence[RuleFacts], ctx: StageContext, ev: StageEvents,
           tier: str) -> None:
    canary_ok = canary_passed(conn)
    for rule in forward_rules(conn, rules):
        if any(row[1] == S6 for row in stage_rows(conn, rule.rule_id, rule.version)):
            continue                     # passed S6: S5 is an EARLY retire, demotion is S7 (T5.4)
        clock = clock_instant(conn, rule.rule_id, rule.version)
        assert clock is not None
        points = points_for(conn, rule, clock, tier)
        verdict = gates.s5_check(points, floor_sd=_floor_sd(conn, rule))
        if verdict.retire:
            _retire(conn, rule, ctx, ev, verdict.reason or "S5")
            continue
        if verdict.insufficient:
            ev.waits[rule.rule_id] = (f"insufficient: {verdict.exposure_sessions} exposure "
                                      f"sessions, S5 and S6 figures start at {gates.SAFETY_FROM}")
        _s6(conn, rule, clock, points, ctx, ev, tier, canary_ok)


def _retire(conn, rule: RuleFacts, ctx: StageContext, ev: StageEvents, reason: str) -> None:
    if _put_stage(conn, rule, RETIRED, ctx.cutoff, reason):
        ev.retired.append((rule.rule_id, rule.version, reason))


def _judgement_rows(conn, rule: RuleFacts) -> dict[int, tuple[str, str | None]]:
    rows = conn.execute("SELECT look, result, detail_json FROM judgement WHERE rule_id = ? AND "
                        "version = ?", (rule.rule_id, rule.version)).fetchall()
    return {look: (result, detail) for look, result, detail in rows}


def _s6(conn, rule: RuleFacts, clock: dt.datetime, points: Sequence[gates.Point],
        ctx: StageContext, ev: StageEvents, tier: str, canary_ok: bool) -> None:
    looks = _judgement_rows(conn, rule)
    exposure = len(gates.exposure_series(points))
    # 1. a look that waits for list C is completed when the list arrives, with no new look
    for look, (result, _detail) in sorted(looks.items()):
        if result == "pending_list_c":
            c = ctx.list_c(rule.rule_id, rule.version)
            if c is not None:
                outcome = _evaluate(conn, rule, clock, points, ctx, tier, look, c)
                _store_look(conn, rule, ctx, ev, look, outcome, update=True)
                looks[look] = (outcome.result, None)
                if outcome.final:
                    _retire(conn, rule, ctx, ev, "S6: a list C fail is final")
                    return
    if any(r == "pass" for r, _ in looks.values()):
        return
    if any(r == "pending_list_c" for r, _ in looks.values()):
        ev.waits[rule.rule_id] = gates.LIST_C_NOT_BOUGHT
        return
    due = 1 if 1 not in looks else (2 if 2 not in looks else None)
    if due is None:
        _retire(conn, rule, ctx, ev, "S6 not passed at either look")
        return
    if exposure < gates.LOOK_AT[due]:
        return
    series = gates.exposure_series(points)
    if due == 2:
        t = gates.second_look_t(series)
        if t is None or t < gates.SECOND_LOOK_T:
            _retire(conn, rule, ctx, ev, f"S6: the first look did not pass and t is "
                    f"{'unknown' if t is None else f'{t:.2f}'}, under {gates.SECOND_LOOK_T} at "
                    f"{gates.LOOK_AT[2]} exposure sessions: no second look")
            return
    closed = closed_lots(conn, rule, clock, tier)
    spent = judgement_count(conn)
    why = None
    if closed < gates.CLOSED_LOT_FLOOR:
        why = f"waiting: {closed} closed lots, the floor is {gates.CLOSED_LOT_FLOOR}"
    elif ctx.session > gates.PERIOD_END:
        why = "none: the period of 14 judgements ended on 31 Dec 2027"
    elif spent >= gates.JUDGEMENT_CAP:
        why = f"none: {spent} of {gates.JUDGEMENT_CAP} judgements are spent"
    elif not canary_ok:
        why = "waiting: not available: needs the canary to have passed (rule_loop.py canary)"
    if why is not None:
        ev.waits[rule.rule_id] = f"look {due} is due but {why}"
        return
    outcome = _evaluate(conn, rule, clock, points, ctx, tier, due, ctx.list_c(rule.rule_id,
                                                                             rule.version))
    _store_look(conn, rule, ctx, ev, due, outcome, update=False)
    if outcome.final:
        _retire(conn, rule, ctx, ev, "S6: a list C fail is final")


def _evaluate(conn, rule: RuleFacts, clock: dt.datetime, points: Sequence[gates.Point],
              ctx: StageContext, tier: str, look: int, list_c: gates.ListC | None
              ) -> gates.S6Outcome:
    days = [dt.date.fromisoformat(r[0]) for r in conn.execute(
        "SELECT session_date FROM session ORDER BY session_date").fetchall()]
    closes = {dt.date.fromisoformat(d): c for d, c in conn.execute(
        "SELECT session_date, close_price FROM daily_close").fetchall()}
    calendar = [gates.CalendarDay(dt.date.fromisoformat(d), vol) for d, vol in conn.execute(
        "SELECT session_date, realised_vol FROM session WHERE recorded = 1 ORDER BY session_date"
    ).fetchall() if gates.session_open_after(dt.date.fromisoformat(d), clock)]
    return gates.s6_evaluate(
        points=points, closed_lots=closed_lots(conn, rule, clock, tier), look=look,
        rule_hash=rule.rule_hash, overnight=rule.overnight,
        max_hold_minutes=rule.max_hold_minutes, closes=closes,
        trading_days=list(ctx.trading_days) or days, calendar=calendar, list_c=list_c,
        resamples=ctx.resamples, trials_total=ctx.trials_total,
        degraded_lots_net=_lots_not_counted_net(conn, rule, clock, tier))


def _store_look(conn, rule: RuleFacts, ctx: StageContext, ev: StageEvents, look: int,
                outcome: gates.S6Outcome, *, update: bool) -> None:
    detail = dict(outcome.detail)
    detail["rule_flat_by_the_close"] = not rule.overnight
    detail["paper_setting"] = None if rule.paper_setting is None else dict(rule.paper_setting)
    if update:
        conn.execute("UPDATE judgement SET result = ?, p_value = ?, detail_json = ? WHERE "
                     "rule_id = ? AND version = ? AND look = ?",
                     (outcome.result, outcome.p, json.dumps(detail, sort_keys=True, default=str),
                      rule.rule_id, rule.version, look))
    else:
        conn.execute(
            "INSERT OR IGNORE INTO judgement(rule_id, version, rule_hash, look, session_date, "
            "result, p_value, detail_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (rule.rule_id, rule.version, rule.rule_hash, look, ctx.session.isoformat(),
             outcome.result, outcome.p, json.dumps(detail, sort_keys=True, default=str)))
    ev.judged.append((rule.rule_id, rule.version, look, outcome.result))
    if not outcome.passed:
        return
    _put_stage(conn, rule, S6, ctx.cutoff, f"S6 pass at look {look} (p {outcome.p:.5f}); an "
               "opinion at kind S, not the 70% bar; the loop writes a proposal row, never a "
               "setting")
    if rule.paper_setting is None:
        ev.notes.append(f"{rule.rule_id} v{rule.version} passed S6 and has no paper_setting: no "
                        "promotion row; the promotion path needs T5.4")
        return
    cur = conn.execute(
        "INSERT OR IGNORE INTO promotion(rule_id, version, rule_hash, paper_setting_key, "
        "paper_setting_value_json, s6_passed_at, run_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (rule.rule_id, rule.version, rule.rule_hash, rule.paper_setting["key"],
         json.dumps(rule.paper_setting["value"], sort_keys=True), loop_db.utc_iso(ctx.cutoff),
         ctx.run_id))
    if cur.rowcount > 0:
        ev.promoted.append((rule.rule_id, rule.version))


def _fill_slots(conn, rules: Sequence[RuleFacts], ctx: StageContext, ev: StageEvents,
                tier: str) -> None:
    """S3: free slots go to the waiting rules in ``gates.slot_order``."""
    gone = retired_ids(conn)
    free = gates.MAX_SLOTS - _slots_used(conn, rules)
    if free <= 0:
        return
    in_forward = {(r.rule_id, r.version) for r in forward_rules(conn, rules)}
    pool = [r for r in rules if r.rule_id not in gone and (r.rule_id, r.version) not in in_forward
            and r.status_wanted in ("candidate", "observed")]
    if not pool:
        return
    candidates = []
    for rule in pool:
        pts = points_for(conn, rule, None, tier, counted_from=False)
        registered_after = [p for p in pts if gates.session_open_after(p.session,
                                                                       rule.registered_at)]
        series = gates.exposure_series(registered_after)
        p = None
        if len(series) >= gates.SAFETY_FROM:
            try:
                p = stats.studentised_bootstrap_p(
                    series, resamples=ctx.resamples, seed=gates.seed_for(rule.rule_hash, 0))
            except stats.StatsRefused:
                p = None
        candidates.append(gates.SlotCandidate(
            rule_id=rule.rule_id, version=rule.version, origin=rule.origin,
            status_wanted=rule.status_wanted, registered_at=rule.registered_at,
            exposure_sessions=len(series), p=p))
    by_id = {(r.rule_id, r.version): r for r in pool}
    for cand in gates.slot_order(candidates):
        if free <= 0:
            break
        rule = by_id[(cand.rule_id, cand.version)]
        record = ("operator's rule first" if cand.origin == "operator" else
                  "candidate" if cand.status_wanted == "candidate" else
                  f"best watched record ({cand.exposure_sessions} exposure sessions, p "
                  f"{cand.p:.4f})" if cand.p is not None else "by registration date")
        reason = (f"S3 filled a free slot ({record}); the S5 and S6 clock starts with the next "
                  "session; the watched record is shown and never pooled")
        if _put_stage(conn, rule, S4, ctx.cutoff, reason):
            ev.entered_forward.append((rule.rule_id, rule.version, f"S3: {record}"))
            free -= 1
