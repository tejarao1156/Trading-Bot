"""What the re-fire changes would have meant, in counts, on the recorded sessions -- and the
fades the symmetric rule bought. Read-only, in-sample, and it says so.

Two analyses, both over a COPY of the ledger and cached minute closes (see ``chart_gate_replay``):

``--fades``
    Every opening-drive entry in the ledger after the first of its session is classified against
    the entry before it, by the numbers the drive recorded (``meta.drive.move``):
    *same side, faded* (the move was closer to the open than at the previous fire), *same side,
    extended by less than 0.30%*, *same side, extended by 0.30% or more*, or *reversal* (the other
    side of the open). The symmetric rule bought all of them; the one-sided rule refuses the
    first two. The net of each class is the ledger's own ``net`` for the round trip.

``--fires``
    The drive is re-run over each session that has an official open on record (from the ledger's
    ``meta.drive.session_open``) and minute closes, one cycle a minute from 09:31:10 to the
    window's end, through the real ``read_drive`` and the real :class:`OpeningDriveLog`, under
    five rule sets. A fire is booked the instant the drive permits it -- the contract search, the
    risk rules, the cost gate and the account's cash are NOT modelled, so these counts are
    ceilings on what the drive could have proposed, not on what would have filled.

        base       the drive as 9e5245d ran: gate off, symmetric, 30 minutes, 0.30%
        directional  base plus the one-sided rule (``drive_refire_directional``)
        gate       base plus the chart gate, the standing numbers (30 minutes, 0.30%)
        relaxed    base numbers replaced by the chart-agrees ones (10 minutes, 0.15%), NO gate:
                   what the relaxed keys alone would let through
        shipped    the paper configuration: gate, one-sided, 10 minutes, 0.15% when it agrees

    Each fire of ``relaxed`` that the first session's chart would have vetoed is counted.

    python -m tests.chart_gate_fires --ledger L --par-dir D --tier u1 --fades --fires
"""
from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import math
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.opening_drive import (
    ChartInput,
    OpeningDriveLog,
    chart_agreement,
    read_drive,
)
from tests.chart_gate_replay import BOOK_SESSIONS, five_minute_series, load_minutes
from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER

OFFSET = dt.timedelta(seconds=10)
"""Cycle clocks sit 10 s after the minute: the newest one-minute bar has been final for 5 s."""

RULE_SETS = ("base", "directional", "gate", "relaxed", "shipped")


# ----------------------------------------------------------------------------- the ledger
def load_drive_entries(ledger: Path):
    """``[(trade_id, decided_at, market_date, net, move, session_open, direction)]``, oldest first,
    for the ledger's Webull opening-drive entries."""
    conn = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    out = []
    try:
        rows = conn.execute(
            "SELECT id, entry_order_id, market_date, net FROM trade_postmortem "
            "WHERE venue = 'webull' AND strategy = 'opening_drive'").fetchall()
        for r in rows:
            ev = conn.execute(
                "SELECT occurred_at, payload_json FROM order_events WHERE order_id = ? "
                "ORDER BY seq LIMIT 1", (r["entry_order_id"],)).fetchone()
            if ev is None:
                continue
            try:
                drive = ((json.loads(ev["payload_json"] or "{}").get("meta") or {})
                         .get("drive") or {})
            except ValueError:
                drive = {}
            move = drive.get("move")
            out.append((r["id"], dt.datetime.fromisoformat(ev["occurred_at"]).astimezone(ET),
                        r["market_date"], float(r["net"]),
                        float(move) if isinstance(move, (int, float)) else None,
                        drive.get("session_open"), drive.get("direction")))
    finally:
        conn.close()
    out.sort(key=lambda e: e[1])
    return out


# ------------------------------------------------------------------------------- fades
def classify_refires(entries, change: float = 0.003):
    """Per entry after the first of its decision date, the class against the entry before it."""
    by_day = defaultdict(list)
    for e in entries:
        by_day[e[1].date()].append(e)
    rows = []
    for _day, items in sorted(by_day.items()):
        items.sort(key=lambda e: e[1])
        for prev, cur in itertools.pairwise(items):
            if prev[4] is None or cur[4] is None:
                rows.append((cur, prev, "unknown", None))
                continue
            p, m = prev[4], cur[4]
            if p * m <= 0:
                rows.append((cur, prev, "reversal", m - p))
                continue
            gained = (m - p) if p > 0 else (p - m)
            if gained < 0:
                rows.append((cur, prev, "same side, faded", gained))
            elif gained + 1e-9 < change:
                rows.append((cur, prev, "same side, extended < 0.30%", gained))
            else:
                rows.append((cur, prev, "same side, extended >= 0.30%", gained))
    return rows


def print_fades(entries) -> None:
    rows = classify_refires(entries)
    first = len({e[1].date() for e in entries})
    print(f"drive entries: {len(entries)} over {first} decision dates; "
          f"re-fires (every entry after the first of its date): {len(rows)}")
    print("| id | decided (ET) | prior id | prior move | move | change | class | net $ |")
    print("|---|---|---|---|---|---|---|---|")
    for cur, prev, cls, gained in rows:
        pm = "?" if prev[4] is None else f"{prev[4]:+.2%}"
        cm = "?" if cur[4] is None else f"{cur[4]:+.2%}"
        gs = "?" if gained is None else f"{gained:+.2%}"
        print(f"| {cur[0]} | {cur[1]:%Y-%m-%d %H:%M:%S} | {prev[0]} | {pm} | {cm} | {gs} | "
              f"{cls} | {cur[3]:+.2f} |")
    print()
    print("| class | n | net $ | mean $ | wins |")
    print("|---|---|---|---|---|")
    tally = defaultdict(list)
    for cur, _prev, cls, _g in rows:
        tally[cls].append(cur[3])
    for cls in ("same side, faded", "same side, extended < 0.30%",
                "same side, extended >= 0.30%", "reversal", "unknown"):
        v = tally.get(cls, [])
        if v:
            print(f"| {cls} | {len(v)} | {sum(v):+.2f} | {sum(v) / len(v):+.2f} | "
                  f"{sum(1 for x in v if x > 0)} |")
    firsts = [e[3] for e in entries
              if e[0] not in {cur[0][0] for cur in rows}]
    print(f"| first of its date | {len(firsts)} | {sum(firsts):+.2f} | "
          f"{(sum(firsts) / len(firsts)) if firsts else float('nan'):+.2f} | "
          f"{sum(1 for x in firsts if x > 0)} |")


# ------------------------------------------------------------------------------- fires
def _config(rule_set: str) -> dict:
    cfg = load_config({}) | {"opening_drive_max_fires_per_day": 15,
                             "opening_drive_end_min": 360.0,
                             # pinned: this tool's rule sets are "the drive as 9e5245d ran" at
                             # 0.30% and a thirty-minute gap; the shipped trigger is 0.15% and
                             # one minute since 13 Oct (DRIVE-TRIGGER). One definition, shared
                             # with the tests that pin the same two numbers.
                             **LEGACY_DRIVE_TRIGGER,
                             "drive_refire_min_move_change": 0.003,
                             # pinned: the "gate" and "shipped" rule sets are the gate that
                             # REFUSES (`veto`, the behaviour of 4453217). The paper default
                             # since 14 Oct is `record`, which refuses nothing and would make
                             # both columns the same as their gate-off twins. What `record`
                             # fires is `base` / `directional` plus a recorded verdict.
                             "chart_gate_mode": "veto",
                             "learning_mode": True}
    cfg["profile"] = "paper"
    standing = {"drive_refire_gap_chart_agrees_min": 30.0,
                "drive_refire_min_move_change_when_chart_agrees": 0.003}
    if rule_set == "base":
        return cfg | {"chart_gate_enabled": False, "drive_refire_directional": False}
    if rule_set == "directional":
        return cfg | {"chart_gate_enabled": False, "drive_refire_directional": True}
    if rule_set == "gate":
        return cfg | {"chart_gate_enabled": True, "drive_refire_directional": False} | standing
    if rule_set == "relaxed":
        return cfg | {"chart_gate_enabled": False, "drive_refire_directional": False,
                      "drive_refire_min_gap_min": 10.0, "drive_refire_min_move_change": 0.0015}
    if rule_set == "shipped":
        return cfg | {"chart_gate_enabled": True, "drive_refire_directional": True}
    raise ValueError(rule_set)


def simulate_session(day: dt.date, minutes: list[Bar], open_px: float, rule_set: str, *,
                     chart_cache: dict) -> list[dict]:
    """Every fire the drive would have proposed on ``day`` under ``rule_set``.

    ``minutes`` is the whole tape (all sessions) of ONE tier. Today's minutes are shown to the
    drive only once final; the chart history is the previous ``BOOK_SESSIONS - 1`` sessions and
    today. A fire is recorded in a real :class:`OpeningDriveLog` the instant it is permitted.
    """
    session = session_for(day)
    cfg = _config(rule_set)
    log = OpeningDriveLog(path=None)
    todays = [b for b in minutes if b.ts.astimezone(ET).date() == day]
    if not todays:
        return []
    earlier_days = sorted({b.ts.astimezone(ET).date() for b in minutes
                           if b.ts.astimezone(ET).date() < day})[-(BOOK_SESSIONS - 1):]
    keep = set(earlier_days) | {day}
    tape = [b for b in minutes if b.ts.astimezone(ET).date() in keep]
    fires: list[dict] = []
    end = session.open + dt.timedelta(minutes=cfg["opening_drive_end_min"])
    t = session.open + dt.timedelta(minutes=1) + OFFSET
    final_lag = dt.timedelta(seconds=65)
    while t < min(end, session.close):
        visible = [b for b in todays if b.ts + final_lag <= t]
        if visible:
            first = visible[0]
            if first.ts == session.open:
                visible[0] = Bar(ts=first.ts, open=open_px, high=max(open_px, first.high),
                                 low=min(open_px, first.low), close=first.close,
                                 volume=first.volume)
            series = BarSeries("TSLA", "1m", visible)
            bucket = int((t - session.open - dt.timedelta(seconds=5)) // dt.timedelta(minutes=5))
            ckey = (day, bucket)
            if ckey not in chart_cache:
                known = [b for b in tape if b.ts + dt.timedelta(minutes=1) <= t]
                chart_cache[ckey] = five_minute_series(known, now=t)
            chart = ChartInput(chart_cache[ckey], "webull")
            r = read_drive(now=t, series=series, config=cfg, drive_log=log,
                           venue_is_remote=False, final_only=True, source="webull",
                           chart=chart)
            if r.fires:
                log.record(day, occ_symbol="SIM", direction=r.direction, move=r.move, at=t)
                verdict = r.chart
                if verdict is None:     # gate off: ask what the chart WOULD have said
                    verdict = chart_agreement(chart_cache[ckey], r.direction, now=t,
                                              config=load_config({}), source="webull")
                fires.append({"at": t, "direction": r.direction, "move": r.move,
                              "chart": verdict.state})
        t += dt.timedelta(minutes=1)
    return fires


def print_fires(entries, minutes: list[Bar], tier_label: str) -> None:
    opens: dict[dt.date, float] = {}
    actual = Counter()
    for e in entries:
        day = e[1].date()
        actual[day] += 1
        if isinstance(e[5], (int, float)) and math.isfinite(e[5]) and e[5] > 0:
            opens.setdefault(day, float(e[5]))
    have = {b.ts.astimezone(ET).date() for b in minutes}
    days = sorted(d for d in opens if d in have)
    print(f"tier: {tier_label}; sessions with an official open on record and minute closes: "
          f"{len(days)} ({', '.join(f'{d:%m-%d}' for d in days)})")
    print("(the contract search, risk rules, cost gate and cash are NOT modelled: these are "
          "fires the DRIVE would have proposed)\n")
    cache: dict = {}
    table = {}
    for day in days:
        table[day] = {rs: simulate_session(day, minutes, opens[day], rs, chart_cache=cache)
                      for rs in RULE_SETS}
    head = "| session | actual fills | " + " | ".join(RULE_SETS) + \
           " | relaxed fires: chart pass / veto / unreadable |"
    print(head)
    print("|" + "---|" * (len(RULE_SETS) + 3))
    totals = Counter()
    for day in days:
        row = table[day]
        rel = Counter(f["chart"] for f in row["relaxed"])
        print(f"| {day:%m-%d} | {actual[day]} | " + " | ".join(str(len(row[rs])) for rs in RULE_SETS)
              + f" | {rel['pass']} / {rel['veto']} / {rel['unreadable']} |")
        totals["actual"] += actual[day]
        for rs in RULE_SETS:
            totals[rs] += len(row[rs])
        for k in ("pass", "veto", "unreadable"):
            totals[f"rel_{k}"] += rel[k]
    print(f"| total | {totals['actual']} | " + " | ".join(str(totals[rs]) for rs in RULE_SETS)
          + f" | {totals['rel_pass']} / {totals['rel_veto']} / {totals['rel_unreadable']} |")
    n = len(days)
    extra = totals["relaxed"] - totals["base"]
    print(f"\nper session over {n}: base {totals['base'] / n:.1f}, relaxed numbers alone "
          f"{totals['relaxed'] / n:.1f} (+{extra / n:.1f}), of which the chart gate would veto "
          f"{totals['rel_veto'] / n:.1f} and could not read {totals['rel_unreadable'] / n:.1f}; "
          f"shipped paper configuration {totals['shipped'] / n:.1f}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", required=True, type=Path)
    ap.add_argument("--par-dir", required=True, type=Path)
    ap.add_argument("--tier", choices=("u1", "u2"), default="u1")
    ap.add_argument("--fades", action="store_true")
    ap.add_argument("--fires", action="store_true")
    args = ap.parse_args(argv)
    entries = load_drive_entries(args.ledger)
    if args.fades:
        print_fades(entries)
    if args.fires:
        minutes, _ = load_minutes(args.par_dir, args.tier)
        label = {"u2": "webull recorded 1m closes", "u1": "parity-derived 1m (NOT recorded bars)"}[
            args.tier]
        print_fires(entries, minutes, label)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
