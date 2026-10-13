"""PROFIT-TURN: the old ladder and the new one, on the SAME recorded real lots.

Read-only and offline: it reads two checked-in fixtures (``tests/fixtures/exit_arms_eleven_paths.json``
and ``tests/fixtures/lot_clock_webull_paths.json``, the real Webull round trips of 28 Sep to 1 Oct
2026 and the recorded ``webull_chain`` book after each fill), builds no client and reaches no
network, and never places, cancels or previews an order. It drives the same pure functions the
engine does -- :func:`tbot.risk.exits.should_exit`, :func:`tbot.risk.exit_arms.giveback_step`,
:func:`tbot.risk.loser_cut.observe`, :func:`tbot.risk.exits.donchian_trend_verdict` -- one recorded
cycle at a time, so the numbers are the ladder's own decisions and not a re-implementation of them.

    python tests/profit_turn_replay.py

**What it can and cannot say.** Eleven real lots (fourteen with the three trimmed 1 Oct calls) on
five to seven independent windows and four session dates, against a floor of thirty windows: every
difference below is a description, not a finding (CLAUDE.md sections 5 and 8). It is in-sample for
the ladder's design. The recorded book holds ONE row per 60-second cycle, so it cannot say what the
give-back rule does at a two or three second cadence; no replay at that cadence exists.

**Pricing** (the repository's convention): a verdict is decided on one row and priced on the NEXT
row's bid (S1, the pessimistic one) with the firing row's own bid (S0) beside it; fees are the
ledger's $0.12 a round trip per contract; the entry is the ledger fill. A row with no printed bid
is skipped (the live engine falls back to a remembered quote; this replay has none).

**The trend rung** needs the underlying's closed 1-minute bars. The recorded fixtures carry the
cycle's spot reading (about one a minute), so the closes are the last spot reading in each
Eastern minute -- the same construction ``docs/audit/research/exits-replay.md`` used for its
TR-DON arms -- NOT the Webull bar book the live rung reads. Only the eleven lots with a spot
history can run it.
"""
from __future__ import annotations

import datetime as dt
import json
import math
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from tbot.market_calendar import ET
from tbot.risk.exit_arms import (
    ALL_ARMS,
    ROUND_TRIP_FEES,
    ArmState,
    downtick_trigger,
    giveback_step,
    independent_window_count,
)
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    GivebackReading,
    donchian_trend_verdict,
    should_exit,
)
from tbot.risk.loser_cut import fresh_state, observe

FIXTURES = Path(__file__).parent / "fixtures"
ELEVEN = FIXTURES / "exit_arms_eleven_paths.json"
CLOCK = FIXTURES / "lot_clock_webull_paths.json"

OLD = ExitRules(
    expiry_close_before_end_min=30.0, cycle_seconds=60.0, quick_profit_enabled=True,
    quick_profit_dollars=12.0, max_hold_hours=1.0, stop_fraction=0.50, loser_cut_enabled=False)
"""The ladder at base_tsla 9e5245d, as the live build constructs it."""

LADDERS: dict[str, tuple[ExitRules, str]] = {
    "OLD": (OLD, "none"),
    "STOP25": (replace(OLD, stop_fraction=0.25), "none"),
    "CUT10": (replace(OLD, loser_cut_enabled=True), "none"),
    "GB-D7P5": (replace(OLD, giveback_enabled=True), "d7p5"),
    "GB-LIVE": (replace(OLD, giveback_enabled=True), "live"),
    "GB-LIVE+STOP25": (replace(OLD, giveback_enabled=True, stop_fraction=0.25), "live"),
    "SHIPS": (replace(OLD, giveback_enabled=True, stop_fraction=0.25, trend_mode="act"), "live"),
    "SHIPS+CUT": (replace(OLD, giveback_enabled=True, stop_fraction=0.25, loser_cut_enabled=True,
                          trend_mode="act"), "live"),
    "OLD+TREND": (replace(OLD, trend_mode="act"), "none"),
}
"""Name -> (rules, which give-back rung feeds it). ``GB-D7P5`` is the rung fed the shadow arm's
own rule (the first reading below the previous one) so the table can show what the live rule
changed; every other give-back row is the live rule.

**``SHIPS`` is the paper ladder as it ships** (13 Oct 2026, after the lead's decision to leave the
10-minute loser cut OFF): the live give-back rule, stop 0.25, the loser cut OFF, the chart-reading
exit "act". ``GB-LIVE+STOP25`` is the same without the chart-reading exit, so the chart's part is
visible on its own. ``SHIPS+CUT`` is what the ladder would be with the cut turned on (one row), kept
so the cost the replay measured stays visible."""

STARTED = dt.datetime(2026, 9, 1, 9, 0, tzinfo=ET)
"""A moment before every lot: this process was already running at each fill."""


@dataclass(frozen=True)
class Lot:
    lot_id: str
    occ: str
    entry_at: dt.datetime
    paid: float
    obs: tuple[tuple[dt.datetime, float, float | None, float | None], ...]
    spot: tuple[tuple[dt.datetime, float], ...]
    ledger_reason: str | None
    ledger_net: float | None


@dataclass(frozen=True)
class Outcome:
    lot_id: str
    ladder: str
    reason: str
    at: dt.datetime | None
    minutes: float | None
    bid_s0: float | None
    bid_s1: float | None
    net_s0: float | None
    net_s1: float | None
    open_at_end: bool
    detail: str


def _net(paid: float, bid: float | None) -> float | None:
    if bid is None:
        return None
    return round((bid - paid) * 100.0 - ROUND_TRIP_FEES, 2)


def load_lots(*, full_paths_only: bool = False) -> list[Lot]:
    """The recorded real lots: the eleven full-session paths (with their spot readings) and, unless
    ``full_paths_only``, the three 1 Oct lots the lot-clock fixture adds (trimmed to a few rows
    after each lot's own deadline; no spot history)."""
    out: list[Lot] = []
    seen: set[str] = set()
    for path in (ELEVEN, CLOCK):
        if full_paths_only and path is CLOCK:
            continue
        for rec in json.loads(path.read_text())["lots"]:
            if rec["lot_id"] in seen or rec.get("venue", "webull") != "webull":
                continue
            seen.add(rec["lot_id"])
            obs = tuple(
                (dt.datetime.fromisoformat(a), float(b), None if k is None else float(k),
                 None if g is None else float(g))
                for a, b, k, g in rec["obs"] if b is not None and b > 0)
            spot = tuple((dt.datetime.fromisoformat(a), float(p)) for a, p in rec.get("spot") or [])
            out.append(Lot(rec["lot_id"], rec["occ"], dt.datetime.fromisoformat(rec["entry_at"]),
                           float(rec["entry_price"]), obs, spot, rec.get("exit_reason"),
                           rec.get("ledger_net")))
    return out


def minute_closes(spot: tuple[tuple[dt.datetime, float], ...]) -> list[tuple[dt.datetime, float]]:
    """``(bar_ts, close)``: the last spot reading in each Eastern minute, stamped at the minute's
    open (the vendor convention), oldest first."""
    last: dict[dt.datetime, float] = {}
    for at, price in sorted(spot):
        if math.isfinite(price) and price > 0:
            last[at.astimezone(ET).replace(second=0, microsecond=0)] = price
    return sorted(last.items())


def _expiry(occ: str) -> dt.date:
    return dt.date(2000 + int(occ[4:6]), int(occ[6:8]), int(occ[8:10]))


def run_lot(lot: Lot, name: str) -> Outcome:
    """One lot through one ladder, one recorded cycle at a time, until its first sale."""
    rules, rule_kind = LADDERS[name]
    arm_state: ArmState | None = None          # the live step's, or the D7P5 arm's, memory
    peak = fresh_state(lot.entry_at)
    closes = minute_closes(lot.spot)
    prev_read: tuple[dt.datetime, float] | None = None
    for i, (at, bid, ask, age) in enumerate(lot.obs):
        mark = (bid + ask) / 2.0 if (ask is not None and ask >= bid) else bid
        reading: GivebackReading | None = None
        if rules.giveback_enabled:
            if rule_kind == "live":
                arm_state, reading = giveback_step(
                    arm_state, price_paid=lot.paid, opened_at=lot.entry_at, now=at, sellable=bid,
                    printed_bid=bid, quote_age_s=age, gate_dollars=rules.giveback_gate_dollars,
                    fraction=rules.giveback_fraction, process_started_at=STARTED, rules=rules)
            else:      # the shadow arm's own rule, handed to the same rung
                arm_state, fired = downtick_trigger(
                    arm_state, price_paid=lot.paid, now=at, sellable=bid, quote_age_s=age,
                    gate_dollars=ALL_ARMS["D7P5"].param, rules=rules)
                reading = GivebackReading(
                    fired=fired, bid=bid, previous_bid=None if prev_read is None else prev_read[1],
                    peak_bid=arm_state.high, armed=bool(arm_state.high is not None and round(
                        (arm_state.high - lot.paid) * 100.0, 4) >= ALL_ARMS["D7P5"].param))
            prev_read = (at, bid)
        peak_bid = None
        if rules.loser_cut_enabled:
            peak = observe(peak, now=at, bid=bid, age_s=age,
                           max_age_s=rules.trail_max_quote_age_s)
            peak_bid = peak.peak if peak.established else None
        verdict = None
        if rules.trend_mode == "act" and closes:
            verdict = donchian_trend_verdict(
                occ_symbol=lot.occ, closes=[c for c in closes if c[0] + dt.timedelta(minutes=1) <= at],
                opened_at=lot.entry_at, rules=rules)
        d = should_exit(
            now=at, entry_price=lot.paid, mark=mark, opened_at=lot.entry_at,
            expiry=_expiry(lot.occ), theta=None, sellable=bid, quote_age_s=age, printed_bid=bid,
            occ_symbol=lot.occ, rules=rules, giveback=reading, peak_bid=peak_bid,
            trend_verdict=verdict)
        if d.should_close:
            nxt = lot.obs[i + 1][1] if i + 1 < len(lot.obs) else bid
            return Outcome(lot.lot_id, name, str(d.reason), at,
                           (at - lot.entry_at).total_seconds() / 60.0, bid, nxt, _net(lot.paid, bid),
                           _net(lot.paid, nxt), False, d.detail)
    last = lot.obs[-1][1] if lot.obs else None
    return Outcome(lot.lot_id, name, "open", None, None, None, last, None, _net(lot.paid, last),
                   True, "the recorded path ended before any rung sold it")


def table(lots: list[Lot], names: list[str] | None = None) -> dict[str, list[Outcome]]:
    return {n: [run_lot(lot, n) for lot in lots] for n in (names or list(LADDERS))}


def summary(outcomes: list[Outcome]) -> dict:
    nets = [o.net_s1 for o in outcomes if o.net_s1 is not None]
    s0 = [o.net_s0 if o.net_s0 is not None else o.net_s1 for o in outcomes if o.net_s1 is not None]
    return {
        "lots": len(outcomes), "wins": sum(1 for x in nets if x > 0),
        "losses": sum(1 for x in nets if x < 0), "flat": sum(1 for x in nets if x == 0),
        "total_s1": round(sum(nets), 2), "total_s0": round(sum(x for x in s0 if x is not None), 2),
        "mean_s1": round(sum(nets) / len(nets), 2) if nets else None,
        "reasons": dict(Counter(o.reason for o in outcomes)),
        "open_at_end": sum(1 for o in outcomes if o.open_at_end),
    }


def giveback_vs_old(lots: list[Lot], old: list[Outcome], new: list[Outcome]) -> dict:
    """On the lots where the give-back rung sold: how much better or worse than the old ladder's
    own exit on the SAME lot (S1 net), and which lots it cut that the old ladder later did better
    on ("sold a winner that would have run")."""
    rows = []
    for lot, o, n in zip(lots, old, new, strict=True):
        if n.reason == str(ExitReason.GIVEBACK) and o.net_s1 is not None and n.net_s1 is not None:
            rows.append((lot.lot_id, o.reason, o.net_s1, n.net_s1, round(n.net_s1 - o.net_s1, 2)))
    better = [r for r in rows if r[4] > 0]
    worse = [r for r in rows if r[4] < 0]
    return {"sold_by_giveback": len(rows), "better": len(better), "worse": len(worse),
            "same": len(rows) - len(better) - len(worse),
            "sum_better": round(sum(r[4] for r in better), 2),
            "sum_worse": round(sum(r[4] for r in worse), 2), "rows": rows}


def windows(lots: list[Lot], old: list[Outcome]) -> tuple[int, int]:
    """Independent holding windows (the arm report's sweep) and distinct session dates."""
    spans = [(lot.entry_at, o.at or lot.obs[-1][0]) for lot, o in zip(lots, old, strict=True)]
    days = {lot.entry_at.astimezone(ET).date() for lot in lots}
    return independent_window_count(spans), len(days)


def _money(x: float | None) -> str:
    return "-" if x is None else f"{'+' if x >= 0 else '-'}${abs(x):.2f}"


def report(lots: list[Lot], *, names: list[str] | None = None, title: str = "") -> str:
    res = table(lots, names)
    old = res["OLD"]
    n_win, n_days = windows(lots, old)
    lines = [f"### {title}", "",
             f"{len(lots)} real lots, {n_days} session dates, {n_win} independent windows "
             f"(floor 30: INSUFFICIENT). Net after ${ROUND_TRIP_FEES:.2f} a round trip; S1 = priced "
             "on the next recorded bid, S0 on the firing row's bid.", "",
             "| ladder | wins | losses | flat | total S1 | total S0 | mean S1 | exits by reason |",
             "|---|---|---|---|---|---|---|---|"]
    for name, outs in res.items():
        s = summary(outs)
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(s["reasons"].items()))
        lines.append(f"| {name} | {s['wins']} | {s['losses']} | {s['flat']} | "
                     f"{_money(s['total_s1'])} | {_money(s['total_s0'])} | {_money(s['mean_s1'])} "
                     f"| {reasons} |")
    lines.append("")
    return "\n".join(lines)


def per_lot(lots: list[Lot], names: list[str]) -> str:
    res = table(lots, names)
    head = "| lot | paid | ledger (real) | " + " | ".join(names) + " |"
    sep = "|---|---|---|" + "---|" * len(names)
    rows = [head, sep]
    for i, lot in enumerate(lots):
        cells = []
        for n in names:
            o = res[n][i]
            cells.append(f"{o.reason}@{o.minutes:.0f}m {_money(o.net_s1)}" if o.minutes is not None
                         else f"open {_money(o.net_s1)}")
        rows.append(f"| {lot.lot_id} | {lot.paid:.2f} | "
                    f"{lot.ledger_reason} {_money(lot.ledger_net)} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def delta_vs_old(lots: list[Lot], old: list[Outcome], new: list[Outcome]) -> list[tuple]:
    """Per lot where the two ladders differ at all: ``(lot, old reason, old S1, new reason, new S1,
    new - old)``. The honest per-lot reading of what a ladder changes."""
    rows = []
    for lot, o, n in zip(lots, old, new, strict=True):
        if ((o.reason, o.net_s1) != (n.reason, n.net_s1)
                and o.net_s1 is not None and n.net_s1 is not None):
            rows.append((lot.lot_id, o.reason, o.net_s1, n.reason, n.net_s1,
                         round(n.net_s1 - o.net_s1, 2)))
    return rows


def main() -> None:
    all_lots = load_lots()
    full = load_lots(full_paths_only=True)
    print(report(full, title="A. the eleven full-session lots (28-29 Sep, puts) -- every ladder"))
    print(report(all_lots, title="B. fourteen lots (A plus three 1 Oct calls trimmed to ~2 h; the "
                                 "three have no chart, so the chart-reading exit cannot fire "
                                 "there)"))
    print("### per lot, set A (S1 net; reason@minutes held)\n")
    print(per_lot(full, ["OLD", "GB-D7P5", "GB-LIVE", "SHIPS", "SHIPS+CUT"]))
    res = table(full, ["OLD", "GB-D7P5", "GB-LIVE", "SHIPS", "SHIPS+CUT"])
    for nm in ("GB-D7P5", "GB-LIVE"):
        g = giveback_vs_old(full, res["OLD"], res[nm])
        print(f"\n{nm}: sold by the rung {g['sold_by_giveback']}; against the old ladder's own "
              f"exit on the same lot: better {g['better']} ({_money(g['sum_better'])}), worse "
              f"{g['worse']} ({_money(g['sum_worse'])}), same {g['same']}")
    res_b = table(all_lots, ["OLD", "GB-LIVE", "SHIPS", "SHIPS+CUT"])
    g = giveback_vs_old(all_lots, res_b["OLD"], res_b["GB-LIVE"])
    print(f"\nset B GB-LIVE: sold by the rung {g['sold_by_giveback']}; better {g['better']} "
          f"({_money(g['sum_better'])}), worse {g['worse']} ({_money(g['sum_worse'])})")
    print("\n### what SHIPS changes against OLD, lot by lot (set A, then set B)\n")
    for title, lots, tab in (("A", full, res), ("B", all_lots, res_b)):
        for row in delta_vs_old(lots, tab["OLD"], tab["SHIPS"]):
            print(f"{title} {row[0]}: OLD {row[1]} {_money(row[2])} -> SHIPS {row[3]} "
                  f"{_money(row[4])} ({_money(row[5])})")


if __name__ == "__main__":
    main()
