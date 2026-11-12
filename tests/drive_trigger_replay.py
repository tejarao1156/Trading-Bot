"""What an earlier trigger and a shorter re-entry gap would have meant, in counts, on the recorded
sessions. Read-only, in-sample, below the 30-window floor, and it says so (DRIVE-TRIGGER).

Input is a directory of the Webull bar book's own recording (``bars/webull-<YYYY-MM-DD>.jsonl``,
one-minute ``version`` lines with their ``final`` lines). Nothing is fetched and nothing is
written. A minute is used only when its ``final`` line exists (a version that was only ever held
is not a bar anyone had), and where one stamp has several finalised versions the earliest-final is
used, as ``shadow_learning.research.entry_arms.minute_bars_from_book`` does.

Each session is run through the REAL ``read_drive`` and the REAL ``OpeningDriveLog``, one cycle a
minute from 09:31:10 to the window's end, with the drive's own five-minute chart built by the
book's aggregator from the recorded minutes (``tests.chart_gate_replay.five_minute_series``) and
the book's own five-session history limit. A fire is booked the instant the drive permits it. The
contract search, the risk rules, the cost gate and the account's cash are NOT modelled: these are
fires the DRIVE would have proposed, never fills.

    python -m tests.drive_trigger_replay --bars-dir ~/.trading-bot/bars

Two analyses:

``first``  the first fire minute at each trigger (gate OFF: the trigger by itself; gate ON: the
           trigger and the chart), against the 0.30% trigger, and a noise count: a fire after
           which the next 30 minutes moved against its direction.
``refire`` fires per session over a grid of (trigger, re-entry gap, move change), gate OFF
           and symmetric (the drive alone) and gate ON and one-sided (the shipped paper rule),
           with the share of the gate-OFF fires the chart would have vetoed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

if __name__ == "__main__":      # a harness outside pytest: scratch HOME, never the operator's
    _scratch = tempfile.mkdtemp(prefix="drive-trigger-replay-")
    os.environ["HOME"] = _scratch
    os.environ["TBOT_CHAIN_RATE_DIR"] = _scratch

from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.opening_drive import (
    ChartInput,
    OpeningDriveLog,
    chart_agreement,
    read_drive,
)
from tests.chart_gate_replay import BOOK_SESSIONS, five_minute_series

OFFSET = dt.timedelta(seconds=10)
"""Cycle clocks sit 10 s after the minute: the newest one-minute bar has been final for 5 s."""

FINAL_LAG = dt.timedelta(seconds=65)
"""A minute is shown to the drive once it had been final: bar stamp + 60 s + 5 s."""

TRIGGERS = (0.0030, 0.0020, 0.0015, 0.0010)
GAPS = (30.0, 10.0, 1.0)
CHANGES = (0.0030, 0.0015)
MIN_READABLE_BARS = 200
"""The chart gate's own floor (``tbot.compute.regime.MIN_BARS``): fewer closed five-minute bars
and the gate cannot read the chart, so a session this early is a REFUSAL under the gate."""


# ---------------------------------------------------------------------------- the recording
def load_minutes(bars_dir: Path) -> list[Bar]:
    """One-minute ``Bar`` s from the book's recording: finalised versions only, oldest first."""
    finals: dict[tuple[str, str], dt.datetime] = {}
    versions: list[dict] = []
    for f in sorted(Path(bars_dir).glob("webull-*.jsonl")):
        for line in f.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("symbol") not in (None, "TSLA"):
                continue
            kind = r.get("kind")
            if kind == "final" and r.get("interval") == "1m" and r.get("content_hash"):
                k = (str(r["bar_ts"]), str(r["content_hash"]))
                at = dt.datetime.fromisoformat(r["final_at"])
                if k not in finals or at < finals[k]:
                    finals[k] = at
            elif kind == "version" and r.get("interval") == "1m" and r.get("source") == "webull":
                versions.append(r)
    chosen: dict[str, tuple[dt.datetime, Bar]] = {}
    for r in versions:
        k = (str(r["bar_ts"]), str(r.get("content_hash")))
        if k not in finals:
            continue
        try:
            bar = Bar(ts=dt.datetime.fromisoformat(r["bar_ts"]), open=float(r["o"]),
                      high=float(r["h"]), low=float(r["l"]), close=float(r["c"]),
                      volume=float(r.get("v") or 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if not all(x > 0 for x in (bar.open, bar.high, bar.low, bar.close)):
            continue
        at = finals[k]
        if r["bar_ts"] not in chosen or at < chosen[r["bar_ts"]][0]:
            chosen[r["bar_ts"]] = (at, bar)
    return sorted((b for _at, b in chosen.values()), key=lambda b: b.ts)


def sessions(minutes: list[Bar]) -> list[dt.date]:
    """The dates that hold a recorded 09:30 minute (the official open) and most of a session."""
    by_day: dict[dt.date, list[Bar]] = defaultdict(list)
    for b in minutes:
        by_day[b.ts.astimezone(ET).date()].append(b)
    out = []
    for day, bars in sorted(by_day.items()):
        session = session_for(day)
        if session is None:
            continue
        has_open = any(b.ts == session.open for b in bars)
        if has_open and len(bars) >= 300:
            out.append(day)
    return out


# ---------------------------------------------------------------------------- the drive
def config_for(*, trigger: float, gap: float, change: float, gate: bool, directional: bool,
               fires_per_day: int = 15) -> dict:
    """The shipped paper configuration with the grid's numbers, gate and rule shape."""
    cfg = load_config({}) | {
        "opening_drive_move_threshold": trigger,
        "drive_refire_min_gap_min": gap,
        "drive_refire_min_move_change": change,
        "drive_refire_min_move_change_when_chart_agrees": change,
        "drive_refire_gap_chart_agrees_min": max(gap, 5.0),
        "drive_refire_directional": directional,
        "chart_gate_enabled": gate,
        "opening_drive_max_fires_per_day": fires_per_day,
        "opening_drive_end_min": 360.0,
        "learning_mode": True,
    }
    cfg["profile"] = "paper"
    return cfg


OPENS: dict[dt.date, float] = {}
"""Official opens to use instead of the 09:30 bar's own open (the derived tier has closes only;
its opens are the ledger's ``meta.drive.session_open``). Empty on the recorded tier."""


def simulate(day: dt.date, minutes: list[Bar], cfg: dict, *, chart_cache: dict) -> list[dict]:
    """Every fire the drive would have proposed on ``day`` under ``cfg``, with what happened next.

    ``minutes`` is the whole recording (all sessions). Today's minutes are shown only once final,
    and the chart history is the previous ``BOOK_SESSIONS - 1`` sessions and today.
    """
    session = session_for(day)
    todays = [b for b in minutes if b.ts.astimezone(ET).date() == day]
    if not todays or session is None:
        return []
    earlier = sorted({b.ts.astimezone(ET).date() for b in minutes
                      if b.ts.astimezone(ET).date() < day})[-(BOOK_SESSIONS - 1):]
    keep = set(earlier) | {day}
    tape = [b for b in minutes if b.ts.astimezone(ET).date() in keep]
    log = OpeningDriveLog(path=None)
    fires: list[dict] = []
    end = session.open + dt.timedelta(minutes=cfg["opening_drive_end_min"])
    t = session.open + dt.timedelta(minutes=1) + OFFSET
    while t < min(end, session.close):
        visible = [b for b in todays if b.ts + FINAL_LAG <= t]
        if visible:
            first = visible[0]
            if first.ts == session.open and day in OPENS:
                visible = [Bar(ts=first.ts, open=OPENS[day], high=max(OPENS[day], first.high),
                               low=min(OPENS[day], first.low), close=first.close,
                               volume=first.volume), *visible[1:]]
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
                if verdict is None:     # gate off: what the chart WOULD have said
                    verdict = chart_agreement(chart_cache[ckey], r.direction, now=t,
                                              config=load_config({}), source="webull")
                fires.append({"at": t, "direction": r.direction, "move": r.move,
                              "last": r.last, "open": r.session_open, "chart": verdict.state,
                              "after": _after(todays, t, 30)})
        t += dt.timedelta(minutes=1)
    return fires


def _after(todays: list[Bar], t: dt.datetime, minutes: int) -> float | None:
    """The close of the newest minute that had ended by ``t + minutes``, or ``None``."""
    stop = t + dt.timedelta(minutes=minutes)
    done = [b for b in todays if b.ts + dt.timedelta(minutes=1) <= stop]
    return done[-1].close if done and done[-1].ts + dt.timedelta(minutes=1) > t else None


def noise(fire: dict) -> bool | None:
    """Did the next 30 minutes move AGAINST the fire's direction (from the fire's own print)?

    ``None`` when the 30 minutes were not recorded. One definition, stated: the close 30 minutes
    after the fire against the print it fired on. A fire is "noise" when that is the other way.
    """
    if fire["after"] is None or fire["last"] is None:
        return None
    delta = fire["after"] - fire["last"]
    return (delta < 0) if fire["direction"] == "up" else (delta > 0)


def _pct(x: float) -> str:
    return f"{x:.2%}"


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    k = (len(ordered) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def readable_days(minutes: list[Bar], days: list[dt.date]) -> set[dt.date]:
    """Sessions whose chart the gate can read at 09:31: it needs ``MIN_READABLE_BARS`` closed
    five-minute bars from the previous sessions of the book's five-session history."""
    out = set()
    for day in days:
        earlier = sorted({b.ts.astimezone(ET).date() for b in minutes
                          if b.ts.astimezone(ET).date() < day})[-(BOOK_SESSIONS - 1):]
        n = sum(1 for b in minutes if b.ts.astimezone(ET).date() in set(earlier)) // 5
        if n >= MIN_READABLE_BARS:
            out.add(day)
    return out


# ---------------------------------------------------------------------------- the analyses
def print_first(minutes: list[Bar], days: list[dt.date]) -> None:
    cache: dict = {}
    base_cfg = config_for(trigger=0.0030, gap=30.0, change=0.0030, gate=False, directional=False,
                          fires_per_day=1)
    ok = readable_days(minutes, days)
    print(f"sessions with a recorded 09:30 open and >=300 final minutes: {len(days)} "
          f"({', '.join(f'{d:%m-%d}' for d in days)}); chart readable at 09:31 on {len(ok)} "
          f"({', '.join(f'{d:%m-%d}' for d in sorted(ok))})\n")
    results: dict[tuple[float, bool], dict[dt.date, dict | None]] = {}
    for trig in TRIGGERS:
        for gate in (False, True):
            cfg = config_for(trigger=trig, gap=30.0, change=0.0030, gate=gate, directional=False,
                             fires_per_day=1)
            row = {}
            for day in days:
                f = simulate(day, minutes, cfg, chart_cache=cache)
                row[day] = f[0] if f else None
            results[(trig, gate)] = row
    del base_cfg
    for gate in (False, True):
        label = "gate OFF (the trigger by itself)" if gate is False else \
            "gate ON, chart from closed bars (the shipped second filter)"
        print(f"### First fire minute, {label}\n")
        head = "| session | " + " | ".join(f"{_pct(t)}" for t in TRIGGERS) + " |"
        print(head)
        print("|" + "---|" * (len(TRIGGERS) + 1))
        for day in days:
            cells = []
            for trig in TRIGGERS:
                f = results[(trig, gate)][day]
                cells.append("none" if f is None else
                             f"{f['at']:%H:%M} {f['direction'][0]}{abs(f['move']):.2%}"
                             + ("" if noise(f) is None else (" N" if noise(f) else "")))
            print(f"| {day:%m-%d} | " + " | ".join(cells) + " |")
        print("\n(N = noise: the 30 minutes after the fire moved against its direction)\n")
        print("| trigger | sessions that fire | earlier than 0.30% | minutes earlier "
              "(median / p90 / max) | fired where 0.30% did not | noise fires "
              "(of those with 30 min recorded) | opposite direction to the 0.30% fire |")
        print("|---|---|---|---|---|---|---|")
        for trig in TRIGGERS:
            base = results[(0.0030, gate)]
            fired = [d for d in days if results[(trig, gate)][d] is not None]
            earlier, deltas, new_only, opp = [], [], [], []
            for d in days:
                a, b = results[(trig, gate)][d], base[d]
                if a is None:
                    continue
                if b is None:
                    new_only.append(d)
                    continue
                gap_min = (b["at"] - a["at"]).total_seconds() / 60.0
                if gap_min > 0:
                    earlier.append(d)
                    deltas.append(gap_min)
                if a["direction"] != b["direction"]:
                    opp.append(d)
            ns = [noise(results[(trig, gate)][d]) for d in fired]
            n_known = [x for x in ns if x is not None]
            med = f"{statistics.median(deltas):.0f} / {_quantile(deltas, 0.9):.0f} / " \
                  f"{max(deltas):.0f}" if deltas else "-"
            print(f"| {_pct(trig)} | {len(fired)} | {len(earlier)} | {med} | "
                  f"{len(new_only)} | {sum(1 for x in n_known if x)} of {len(n_known)} | "
                  f"{len(opp)} |")
        print()
    # the noise of the NEWLY-EARLIER fires only, gate OFF, 0.15% against 0.30%
    print("### Fires the lower trigger adds EARLIER than the 0.30% one (gate OFF), and the chart\n")
    print("| trigger | session | fire (ET) | 0.30% fire (ET) | minutes earlier | direction "
          "| next 30 min against it | chart at the fire |")
    print("|---|---|---|---|---|---|---|---|")
    for trig in TRIGGERS[1:]:
        for d in days:
            a, b = results[(trig, False)][d], results[(0.0030, False)][d]
            if a is None:
                continue
            if b is None or (b["at"] - a["at"]).total_seconds() > 0:
                gap_txt = "never fires" if b is None else \
                    f"{(b['at'] - a['at']).total_seconds() / 60:.0f}"
                base_at = "-" if b is None else b["at"].strftime("%H:%M")
                n = noise(a)
                against = "unknown" if n is None else ("yes" if n else "no")
                print(f"| {_pct(trig)} | {d:%m-%d} | {a['at']:%H:%M} {a['direction']} "
                      f"{_pct(a['move'])} | {base_at} | {gap_txt} | "
                      f"{a['direction']} | {against} | {a['chart']} |")
    print()


def print_refire(minutes: list[Bar], days: list[dt.date]) -> None:
    cache: dict = {}
    ok = readable_days(minutes, days)
    print(f"(15 fires a day cap; window 09:31 to 15:30; contract search, risk rules, cost gate "
          f"and cash NOT modelled; chart readable on {len(ok)} of {len(days)} sessions)\n")
    for gate, directional, label in ((False, False, "the drive alone (gate OFF, symmetric)"),
                                     (True, True, "the shipped paper rule (gate ON, one-sided)")):
        print(f"### Fires per session, {label}\n")
        cols = [(tr, gp, ch) for tr in (0.0030, 0.0015) for gp in GAPS for ch in CHANGES]
        print("| session | " + " | ".join(
            f"T{tr * 100:.2f} G{gp:g} C{ch * 100:.2f}" for tr, gp, ch in cols) + " |")
        print("|" + "---|" * (len(cols) + 1))
        totals = Counter()
        chart_split: dict[tuple, Counter] = defaultdict(Counter)
        for day in days:
            cells = []
            for col in cols:
                tr, gp, ch = col
                cfg = config_for(trigger=tr, gap=gp, change=ch, gate=gate, directional=directional)
                f = simulate(day, minutes, cfg, chart_cache=cache)
                cells.append(str(len(f)))
                totals[col] += len(f)
                for x in f:
                    chart_split[col][x["chart"]] += 1
            print(f"| {day:%m-%d} | " + " | ".join(cells) + " |")
        n = len(days)
        print("| **total** | " + " | ".join(f"**{totals[c]}**" for c in cols) + " |")
        print("| per session | " + " | ".join(f"{totals[c] / n:.1f}" for c in cols) + " |")
        if not gate:
            print("| chart pass / veto / unreadable | " + " | ".join(
                f"{chart_split[c]['pass']}/{chart_split[c]['veto']}/{chart_split[c]['unreadable']}"
                for c in cols) + " |")
        print("\n(T = trigger %, G = re-entry gap minutes, C = move change %)\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars-dir", type=Path, help="the bar book's own recording (recorded tier)")
    ap.add_argument("--par-dir", type=Path,
                    help="cached minute closes (par_<day>.npz); needs --ledger for the opens")
    ap.add_argument("--tier", choices=("u1", "u2"), default="u1")
    ap.add_argument("--ledger", type=Path, help="a COPY of the ledger, for session opens")
    ap.add_argument("--first", action="store_true")
    ap.add_argument("--refire", action="store_true")
    args = ap.parse_args(argv)
    if args.par_dir:
        from tests.chart_gate_fires import load_drive_entries
        from tests.chart_gate_replay import load_minutes as load_par

        minutes, _per_day = load_par(args.par_dir, args.tier)
        for e in load_drive_entries(args.ledger):
            if isinstance(e[5], (int, float)) and e[5] > 0:
                OPENS.setdefault(e[1].date(), float(e[5]))
        have = {b.ts.astimezone(ET).date() for b in minutes}
        days = sorted(d for d in OPENS if d in have)
        label = {"u2": "Webull recorded 1-minute closes (cached)",
                 "u1": "parity-derived underlying (NOT recorded bars)"}[args.tier]
        print(f"tier: {label}; official opens from the ledger; {len(minutes)} minutes over "
              f"{len(days)} sessions with an open on record\n")
    else:
        minutes = load_minutes(args.bars_dir)
        days = sessions(minutes)
        print(f"tier: Webull recorded 1-minute bars (final versions only), the 09:30 bar's own "
              f"open; {len(minutes)} minutes over {len(days)} usable sessions\n")
    if args.first:
        print_first(minutes, days)
    if args.refire:
        print_refire(minutes, days)
    return 0


if __name__ == "__main__":
    sys.exit(main())
