#!/usr/bin/env python
"""EA-1: replay the four pre-registered exit arms on every real round trip.

Read-only, offline and free. It reads the recorded Webull option book (parquet)
and the fill ledger (opened ``mode=ro``), or a frozen fixture of the same, and
constructs no vendor client, imports no trade client and reaches no network. It
never places, cancels, amends or previews an order.

    python scripts/replay_exit_arms.py --fixture tests/fixtures/exit_arms_eleven_paths.json
    python scripts/replay_exit_arms.py --parquet DIR --sqlite FILE [--since 2026-09-28]
    python scripts/replay_exit_arms.py --parquet DIR --sqlite FILE --write-fixture OUT.json

**One implementation.** Every trigger is ``tbot.risk.exit_arms``, imported and
called: this script holds no copy of any rule. It only loads the recorded paths
(promoted from ``docs/audit/research/exits-replay-scripts/``: ``paths.py``,
``exits_lib.py``, ``replay_lib.py``'s pricing), feeds them one observation at a
time, and prints what came out. ``docs/audit/research/exits-replay.md``
section 2.3 is the regression anchor: the ledger, the replayed actual exits,
HOLD30 / HOLD45 / HOLD60 (its B rows) and MOM3 (its D row) reproduce to the cent.
Its give-back rows C and E are the RAW-high variant, which is not an arm, and are
not reproduced here.

**What it counts.** Only ``webull`` fills against the ``webull_chain`` book
tier; tiers are never blended. Windows the desk could not exit in
(``tbot.storage.shadow.degraded_windows``) are excluded. Lots held concurrently
are ONE independent window. Until 30 independent windows over 15 trading days the
report prints INSUFFICIENT and the exit code is 4, so a cron job or a ``&&``
cannot read an insufficient run as a measurement. Both floors are imported, not
retyped.

**Pricing.** A verdict is decided on one observation and priced on the next
(``would_exit_price``, S1); the firing observation's bid (S0) is printed beside
it. The cycle clock is the snapshot's ingest time minus 6 s, measured on the 11
real exit orders (research section 2.2, E5).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research.metrics import MIN_SAMPLE
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.risk.exit_arms import (
    ALL_ARMS,
    ROUND_TRIP_FEES,
    ArmLot,
    ArmObservation,
    ArmOutcome,
    ArmSpec,
    ReportRow,
    arm_report,
    independent_window_count,
    pair_with_real,
    price_verdict,
    replay_arm,
    session_flatten_at,
)
from tbot.risk.exits import ExitRules

INSUFFICIENT_EXIT = 4
"""Deliberately not 0: an insufficient run is not a successful measurement."""

MIN_WINDOWS = MIN_SAMPLE
"""30 independent windows (CLAUDE.md section 5), imported from the repository's own floor."""

MIN_DAYS = MIN_TRADING_DAYS
"""15 trading days (the lab's readiness floor), imported."""

WEBULL = "webull"
WEBULL_BOOK_SOURCE = "webull_chain"
WEBULL_SINCE = "2026-09-28"
"""The first session with a recorded Webull chain. Earlier sessions are another
tier and are never blended in."""

CLOCK_LEAD_S = 6.0
"""Cycle clock = snapshot ingest time minus this: the decision cycle's book is
ingested about 6 s after the cycle clock (4.8 to 6.9 s, n = 11)."""

LIVE_LAG_MAX_S = 60.0
"""A snapshot is LIVE when its rows were ingested within a minute of their
snapshot time; late refetches of a past snapshot are kept out."""

SPOT_BEFORE_FILL_S = 600.0
HISTORY_WINDOW_S = 400.0
"""How much underlying history is handed to one observation. MOM3 looks 180 s
back within 40 s, so anything older than ~220 s cannot be chosen; this only
bounds the copy."""

BASELINE_HOLD45 = ArmSpec("HOLD45", "cap", 45.0, False,
                          note="research baseline only (section 2.3 B-45); not an arm")

FIXTURE_VERSION = 1


def replay_rules() -> ExitRules:
    """The ladder's rules with both config-derived defaults given, so building
    them reads no configuration. Only the trail's freshness gate (30 s), its
    pairing gap (90 s) and the flatten minutes (20, plus 10 before a release)
    are used, and those are constants of the dataclass."""
    return ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)


# --------------------------------------------------------------------------- recorded lots
@dataclass
class RecordedLot:
    """One real round trip and the recorded Webull book after its fill."""

    lot_id: str
    venue: str
    occ: str
    right: str
    qty: int
    entry_at: dt.datetime
    entry_price: float
    exit_at: dt.datetime | None
    exit_price: float | None
    exit_reason: str | None
    ledger_net: float | None
    actual_idx: int | None
    """Index of the first observation at or after the real exit's DECISION."""
    obs: list[tuple[dt.datetime, float | None, float | None, float | None]] = field(
        default_factory=list)
    """(cycle clock, bid, ask, quote_age_s), one per snapshot after the fill."""
    spot: list[tuple[dt.datetime, float]] = field(default_factory=list)
    """(cycle clock, underlying last) for the day's snapshots around the hold."""

    @property
    def market_day(self) -> dt.date:
        from tbot.compute.timeto import market_date
        return market_date(self.entry_at)


def _iso(t: dt.datetime) -> str:
    return t.isoformat()


def _opt(x: float | None) -> float | None:
    return None if x is None else float(x)


def fixture_dict(lots: list[RecordedLot], degraded: list[tuple[dt.datetime, dt.datetime]],
                 provenance: dict) -> dict:
    return {
        "version": FIXTURE_VERSION,
        "provenance": provenance,
        "degraded_windows": [[_iso(a), _iso(b)] for a, b in degraded],
        "lots": [{
            "lot_id": r.lot_id, "venue": r.venue, "occ": r.occ, "right": r.right, "qty": r.qty,
            "entry_at": _iso(r.entry_at), "entry_price": r.entry_price,
            "exit_at": _iso(r.exit_at) if r.exit_at else None, "exit_price": _opt(r.exit_price),
            "exit_reason": r.exit_reason, "ledger_net": _opt(r.ledger_net),
            "actual_idx": r.actual_idx,
            "obs": [[_iso(at), _opt(b), _opt(a), _opt(age)] for at, b, a, age in r.obs],
            "spot": [[_iso(at), px] for at, px in r.spot],
        } for r in lots],
    }


def fixture_text(doc: dict) -> str:
    """One lot per line, so a fixture diff points at the lot that changed."""
    head = ",\n".join(f"{json.dumps(k)}:{json.dumps(v)}" for k, v in doc.items() if k != "lots")
    body = ",\n".join(json.dumps(lot, separators=(",", ":")) for lot in doc["lots"])
    return "{\n" + head + ',\n"lots":[\n' + body + "\n]\n}\n"


def lots_from_fixture(doc: dict) -> tuple[list[RecordedLot], list[tuple[dt.datetime, dt.datetime]]]:
    if doc.get("version") != FIXTURE_VERSION:
        raise ValueError(f"unknown fixture version {doc.get('version')!r}")
    lots = [RecordedLot(
        lot_id=d["lot_id"], venue=d["venue"], occ=d["occ"], right=d["right"], qty=d["qty"],
        entry_at=dt.datetime.fromisoformat(d["entry_at"]), entry_price=d["entry_price"],
        exit_at=dt.datetime.fromisoformat(d["exit_at"]) if d["exit_at"] else None,
        exit_price=d["exit_price"], exit_reason=d["exit_reason"], ledger_net=d["ledger_net"],
        actual_idx=d["actual_idx"],
        obs=[(dt.datetime.fromisoformat(a), b, k, g) for a, b, k, g in d["obs"]],
        spot=[(dt.datetime.fromisoformat(a), p) for a, p in d["spot"]],
    ) for d in doc["lots"]]
    degraded = [(dt.datetime.fromisoformat(a), dt.datetime.fromisoformat(b))
                for a, b in doc.get("degraded_windows", [])]
    return lots, degraded


# --------------------------------------------------------------------------- loading the record
def _load_ledger(sqlite_path: Path, since: str):
    """FIFO-paired Webull lots from the ledger, opened read-only. The pairing is
    the one ``/api/trades`` shows (research ``01_build_paths.py``)."""
    uri = f"file:{sqlite_path}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        rows = con.execute(
            "SELECT f.fill_id, f.order_id, c.occ_symbol, f.qty, f.price, f.fees, f.filled_at, "
            "f.venue FROM fill f JOIN option_contract c USING(contract_id) "
            "ORDER BY f.filled_at, f.fill_id").fetchall()
        events = con.execute(
            "SELECT order_id, occurred_at, event_type, payload_json FROM order_events "
            "ORDER BY occurred_at").fetchall()
        # Not caught: a ledger whose degraded windows cannot be read is a run whose
        # exclusions were not applied, and that must stop, not print as clean.
        from tbot.storage.shadow import all_degraded_windows
        con.row_factory = sqlite3.Row
        degraded = [(w.start, w.end) for w in all_degraded_windows(con)]
    finally:
        con.close()

    fills = []
    for fill_id, order_id, occ, qty, price, fees, filled_at, venue in rows:
        if venue != WEBULL:
            continue
        at = dt.datetime.fromisoformat(filled_at)
        if at.tzinfo is None:
            raise ValueError("a ledger fill has no timezone")
        if _market_day(at).isoformat() < since:
            continue
        fills.append((fill_id, order_id, occ, qty, price, fees, at))

    first_event: dict[str, dt.datetime] = {}
    reason: dict[str, str | None] = {}
    for order_id, occurred_at, event_type, payload in events:
        at = dt.datetime.fromisoformat(occurred_at)
        first_event.setdefault(order_id, at)
        try:
            meta = (json.loads(payload) if payload else {}).get("meta") or {}
        except (ValueError, AttributeError):
            continue
        if meta.get("exit") and event_type in ("filled", "partially_filled"):
            reason[order_id] = meta.get("reason")

    lots: list[dict] = []
    by_occ: dict[str, list] = {}
    for f in fills:
        by_occ.setdefault(f[2], []).append(f)
    for occ, group in by_occ.items():
        buys: list[dict] = []
        for _fid, order_id, _, qty, price, fees, at in sorted(group, key=lambda f: (f[6], f[0])):
            if qty > 0:
                for _ in range(int(qty)):
                    buys.append(dict(occ=occ, entry_at=at, entry=float(price),
                                     entry_fee=float(fees) / abs(qty), exit_at=None,
                                     exit=None, exit_fee=None, exit_order=None))
            else:
                for _ in range(int(abs(qty))):
                    if not buys:
                        continue
                    b = buys.pop(0)
                    b.update(exit_at=at, exit=float(price), exit_fee=float(fees) / abs(qty),
                             exit_order=order_id)
                    lots.append(b)
        lots.extend(buys)
    lots.sort(key=lambda b: b["entry_at"])
    for b in lots:
        b["exit_reason"] = reason.get(b["exit_order"])
        b["decided_at"] = first_event.get(b["exit_order"]) if b["exit_order"] else None
    return lots, degraded


def _market_day(at: dt.datetime) -> dt.date:
    from tbot.compute.timeto import market_date
    return market_date(at)


def _load_book(parquet_dir: Path, day: str):
    """One day's ``webull_chain`` rows and the day's snapshot series. Other
    tiers are left out, never merged."""
    import glob

    import pandas as pd
    import pyarrow.parquet as pq

    cols = ["occ_symbol", "bid", "ask", "snapshot_ts", "ingest_ts", "source",
            "underlying_last", "quote_age_s"]
    frames = []
    for f in sorted(glob.glob(str(parquet_dir / "option_book" / f"date={day}" / "*.parquet"))):
        try:
            frames.append(pq.read_table(f, columns=cols).to_pandas())
        except Exception as exc:  # a file still being written: skip it, say so
            print(f"  [skip unreadable {Path(f).name}: {type(exc).__name__}]", file=sys.stderr)
    if not frames:
        return None, None
    df = pd.concat(frames, ignore_index=True)
    df = df[df["source"] == WEBULL_BOOK_SOURCE].copy()
    if df.empty:
        return None, None
    df["lag_s"] = (df["ingest_ts"] - df["snapshot_ts"]).dt.total_seconds()
    snaps = (df.groupby("snapshot_ts")
               .agg(ingest_ts=("ingest_ts", "median"), underlying_last=("underlying_last", "first"),
                    lag_med=("lag_s", "median"))
               .reset_index().sort_values("ingest_ts"))
    snaps = snaps[snaps["lag_med"] < LIVE_LAG_MAX_S].reset_index(drop=True)
    book = df[df["snapshot_ts"].isin(set(snaps["snapshot_ts"]))]
    return book, snaps


def load_recorded_lots(parquet_dir: Path, sqlite_path: Path, since: str = WEBULL_SINCE):
    """The record -> :class:`RecordedLot`. Read-only on both sources."""
    import pandas as pd

    ledger_lots, degraded = _load_ledger(sqlite_path, since)
    out: list[RecordedLot] = []
    days = sorted({str(_market_day(b["entry_at"])) for b in ledger_lots})
    book_by_day = {d: _load_book(parquet_dir, d) for d in days}
    skipped = 0
    for b in ledger_lots:
        day = str(_market_day(b["entry_at"]))
        book, snaps = book_by_day[day]
        if book is None:
            skipped += 1
            continue
        occ = b["occ"]
        rows = book[book["occ_symbol"] == occ].drop_duplicates("snapshot_ts").set_index("snapshot_ts")
        entry_at = b["entry_at"]
        ing_all = [t.to_pydatetime() for t in snaps["ingest_ts"]]
        keep = [j for j, t in enumerate(ing_all)
                if t > entry_at and snaps["snapshot_ts"].iloc[j] in rows.index]
        if not keep:
            skipped += 1
            continue
        lead = dt.timedelta(seconds=CLOCK_LEAD_S)
        obs = []
        for j in keep:
            r = rows.loc[snaps["snapshot_ts"].iloc[j]]
            bid, ask, age = r["bid"], r["ask"], r["quote_age_s"]
            obs.append((ing_all[j] - lead,
                        None if pd.isna(bid) else float(bid),
                        None if pd.isna(ask) else float(ask),
                        None if pd.isna(age) else float(age)))
        last_clock = obs[-1][0]
        spot = []
        for j, t in enumerate(ing_all):
            clock = t - lead
            px = snaps["underlying_last"].iloc[j]
            if (entry_at - dt.timedelta(seconds=SPOT_BEFORE_FILL_S) <= clock <= last_clock
                    and not pd.isna(px)):
                spot.append((clock, float(px)))
        actual_idx = None
        if b["exit_at"] is not None:
            decided = b["decided_at"] or (b["exit_at"] - dt.timedelta(seconds=12))
            after = [k for k, j in enumerate(keep) if ing_all[j] > decided]
            actual_idx = after[0] if after else len(keep) - 1
        net = None
        if b["exit"] is not None:
            net = round((b["exit"] - b["entry"]) * 100.0 - (b["entry_fee"] + b["exit_fee"]), 2)
        out.append(RecordedLot(
            lot_id=f"{day}-{entry_at.astimezone(_ET()).strftime('%H%M')}-{occ[4:]}",
            venue=WEBULL, occ=occ, right=occ[len("TSLA"):][6:7], qty=1, entry_at=entry_at,
            entry_price=b["entry"], exit_at=b["exit_at"], exit_price=b["exit"],
            exit_reason=b["exit_reason"], ledger_net=net, actual_idx=actual_idx,
            obs=obs, spot=spot))
    if skipped:
        print(f"  [{skipped} lot(s) have no recorded {WEBULL_BOOK_SOURCE} book and are "
              "left out, not estimated]", file=sys.stderr)
    return out, degraded


def _ET():
    from tbot.market_calendar import ET
    return ET


# --------------------------------------------------------------------------- the replay
def arm_inputs(rec: RecordedLot) -> tuple[ArmLot, list[ArmObservation]]:
    lot = ArmLot(venue=rec.venue, occ=rec.occ, right=rec.right, opened_at=rec.entry_at,
                 price=rec.entry_price, qty=rec.qty)
    spot_at = dict(rec.spot)
    window = dt.timedelta(seconds=HISTORY_WINDOW_S)
    observations = []
    for at, bid, _ask, age in rec.obs:
        history = tuple((t, p) for t, p in rec.spot if at - window <= t < at)
        observations.append(ArmObservation(
            venue=rec.venue, occ=rec.occ, at=at, sellable=bid, quote_age_s=age,
            underlying=spot_at.get(at), spot_history=history))
    return lot, observations


def replay_lot(rec: RecordedLot, arm: ArmSpec, rules: ExitRules) -> ArmOutcome:
    lot, observations = arm_inputs(rec)
    return replay_arm(arm, lot, observations, flatten_at=session_flatten_at(rec.entry_at, rules),
                      process_started_at=rec.entry_at, rules=rules)


def replayed_actual(rec: RecordedLot):
    """The real exit's decision observation, priced at the recorded bid (A' in
    research section 2.3) and one observation later."""
    if rec.actual_idx is None:
        return None
    k = rec.actual_idx
    nxt = rec.obs[k + 1][1] if k + 1 < len(rec.obs) else None
    return price_verdict(lot_price=rec.entry_price, bid_at_signal=rec.obs[k][1],
                         next_bid=nxt, qty=rec.qty)


@dataclass
class Results:
    lots: int
    ledger_net: float
    actual_s0: float
    actual_s1: float | None
    ledger_windows: int
    standalone: dict[str, dict]
    rows: list[ReportRow]
    reports: dict
    trading_days: int
    obs_rows_to_actual_exit: int


def run(lots: list[RecordedLot], degraded: list[tuple[dt.datetime, dt.datetime]],
        rules: ExitRules | None = None) -> Results:
    rules = rules or replay_rules()
    closed = [r for r in lots if r.venue == WEBULL and r.actual_idx is not None
              and r.ledger_net is not None and r.exit_at is not None]
    ledger = sum(r.ledger_net for r in closed)
    a0 = a1 = 0.0
    a1_known = True
    for r in closed:
        v = replayed_actual(r)
        a0 += v.net_at_signal
        if v.net_at_next is None:
            a1_known = False
        else:
            a1 += v.net_at_next

    standalone: dict[str, dict] = {}
    rows: list[ReportRow] = []
    # Every arm the module can evaluate, the five the live shadow runs and the three studied
    # only here (`OFFLINE_ARMS`): this walks each lot's whole recorded bid path, which the live
    # shadow cannot once the tier has sold the lot at +$12.
    for arm in [*ALL_ARMS.values(), BASELINE_HOLD45]:
        per = []
        for r in closed:
            out = replay_lot(r, arm, rules)
            per.append((r, out))
            if arm.name in ALL_ARMS:
                rows.append(pair_with_real(
                    out, venue=r.venue, lot_key=r.lot_id, market_day=r.market_day,
                    opened_at=r.entry_at, closed_at=r.exit_at,
                    real_decided_at=r.obs[r.actual_idx][0], real_net=r.ledger_net))
        done = [(r, o) for r, o in per if o.verdict is not None]
        s0 = sum(o.verdict.net_at_signal for _, o in done if o.verdict.net_at_signal is not None)
        s1 = [o.verdict.net_at_next for _, o in done]
        windows = [(r.entry_at, o.at) for r, o in done if o.at is not None]
        standalone[arm.name] = {
            "n": len(done), "unresolved": len(per) - len(done),
            "ineligible": sum(1 for _, o in per if o.status == "ineligible_restart"),
            "total_s0": s0,
            "total_s1": None if any(x is None for x in s1) else sum(s1),
            "wins": sum(1 for _, o in done if _is_win(o)),
            "by_arm": sum(1 for _, o in done if o.status == "fired"),
            "flatten": sum(1 for _, o in done if o.status == "session_end"),
            "mean_hold_min": (sum((o.at - r.entry_at).total_seconds() for r, o in done)
                              / 60.0 / len(done)) if done else None,
            "independent_windows": independent_window_count(windows),
            "unevaluable_cycles": sum(o.unevaluable_cycles for _, o in per),
        }
    ledger_windows = independent_window_count([(r.entry_at, r.exit_at) for r in closed])
    reports = arm_report(rows, degraded, min_windows=MIN_WINDOWS, min_days=MIN_DAYS, venue=WEBULL)
    return Results(
        lots=len(closed), ledger_net=ledger, actual_s0=a0, actual_s1=a1 if a1_known else None,
        ledger_windows=ledger_windows, standalone=standalone, rows=rows, reports=reports,
        trading_days=len({r.market_day for r in closed}),
        obs_rows_to_actual_exit=sum(r.actual_idx + 1 for r in closed))


def _is_win(outcome: ArmOutcome) -> bool:
    """A positive S0 net. An unknown net (the firing bid was unreadable) is not a win and
    is not a loss: it is left out of the count, not read as zero."""
    net = outcome.verdict.net_at_signal if outcome.verdict else None
    return net is not None and net > 0


def _f(x: float | None, nd: int = 2) -> str:
    if x is None:
        return "n/a"
    return f"{round(x, nd) + 0.0:+.{nd}f}"


def _hold(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.1f}"


def render(res: Results) -> str:
    out = []
    w = out.append
    w("EXIT ARMS REPLAY (EA-1) - Webull only, webull_chain book, fees "
      f"${ROUND_TRIP_FEES:.2f} a round trip")
    w(f"closed real lots: {res.lots}   trading days: {res.trading_days}   "
      f"recorded bid rows up to each real exit: {res.obs_rows_to_actual_exit}")
    w("")
    w("calibration (research section 2.3)")
    w(f"  ledger net (A)                         {_f(res.ledger_net)}")
    w(f"  real exit times at the recorded bid    {_f(res.actual_s0)}  (S1 {_f(res.actual_s1)})")
    w("")
    w("each rule on its own (earliest of the rule and the session-end flatten)")
    w(f"  {'rule':8} {'n':>3} {'S0 total':>10} {'S1 total':>10} {'wins':>5} {'by rule':>8} "
      f"{'flatten':>8} {'hold min':>9} {'windows':>8} {'inelig':>7} {'unresolved':>10}")
    for name, s in res.standalone.items():
        w(f"  {name:8} {s['n']:>3} {_f(s['total_s0']):>10} {_f(s['total_s1']):>10} {s['wins']:>5} "
          f"{s['by_arm']:>8} {s['flatten']:>8} "
          f"{_hold(s['mean_hold_min']):>9} "
          f"{s['independent_windows']:>8} {s['ineligible']:>7} {s['unresolved']:>10}")
    w("  (HOLD45 is a research baseline, not an arm. Raw-high give-back rows C/E of the "
      "research are not reproduced: they are not arms.)")
    w("")
    w("paired against the real exit (arm if it fires before the real exit, else the real exit)")
    w(f"  {'arm':8} {'verdict':13} {'lots':>5} {'windows':>8} {'days':>5} {'mean S0':>9} "
      f"{'mean S1':>9} {'better':>7} {'worse':>6} {'same':>5} {'inelig':>7} {'unevaluable':>11}")
    for name, r in res.reports.items():
        w(f"  {name:8} {r.verdict:13} {r.lots:>5} {r.independent_windows:>8} "
          f"{r.trading_days:>5} {_f(r.mean_diff_s0):>9} {_f(r.mean_diff_s1):>9} {r.better_s1:>7} "
          f"{r.worse_s1:>6} {r.same_s1:>5} {r.ineligible_restart:>7} {r.unevaluable_cycles:>11}")
    w("")
    w(f"independent windows of the real holds: {res.ledger_windows} of {res.lots} lots; "
      f"floor {MIN_WINDOWS} windows over {MIN_DAYS} trading days")
    insufficient = [n for n, r in res.reports.items() if r.verdict == "INSUFFICIENT"]
    if not res.reports:
        w("NO CLOSED WEBULL ROUND TRIPS WERE RECORDED: nothing was measured, and a run that "
          "measured nothing is not a run that reached the floor.")
    elif insufficient:
        w("INSUFFICIENT: " + ", ".join(insufficient) + " are below the floor. These are "
          "descriptions of the recorded paths, not findings; nothing is promoted or rejected.")
    else:
        w("AT THE FLOOR: the decision rule is not implemented in this build; read the numbers "
          "as a description.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--fixture", default=None, help="replay a frozen fixture instead of the record")
    ap.add_argument("--parquet", default=None)
    ap.add_argument("--sqlite", default=None)
    ap.add_argument("--since", default=WEBULL_SINCE)
    ap.add_argument("--write-fixture", default=None,
                    help="write the loaded paths to this JSON file and stop")
    args = ap.parse_args(argv)

    if args.fixture:
        lots, degraded = lots_from_fixture(json.loads(Path(args.fixture).read_text()))
    else:
        parquet, sqlite = args.parquet, args.sqlite
        if not (parquet and sqlite):
            # Only the path that was not given is looked up; a run that names both reads
            # no configuration at all.
            from tbot.config import load_config
            cfg = load_config()
            parquet = parquet or cfg["parquet_dir"]
            sqlite = sqlite or cfg["sqlite_path"]
        lots, degraded = load_recorded_lots(Path(parquet), Path(sqlite), args.since)
        if args.write_fixture:
            closed = [r for r in lots if r.actual_idx is not None]
            prov = {
                "what": "the closed real Webull round trips and the recorded webull_chain book "
                        "after each fill",
                "built_by": "scripts/replay_exit_arms.py --write-fixture",
                "research": "docs/audit/research/exits-replay.md section 2",
                "clock": f"cycle clock = snapshot ingest time minus {CLOCK_LEAD_S:g} s",
                "tier": WEBULL_BOOK_SOURCE, "venue": WEBULL, "since": args.since,
                "open_lots_left_out": sum(1 for r in lots if r.actual_idx is None),
            }
            Path(args.write_fixture).write_text(
                fixture_text(fixture_dict(closed, degraded, prov)))
            print(f"wrote {len(closed)} lots to {args.write_fixture}")
            return 0

    res = run(lots, degraded)
    print(render(res))
    insufficient = any(r.verdict == "INSUFFICIENT" for r in res.reports.values())
    return INSUFFICIENT_EXIT if insufficient or not res.reports else 0


if __name__ == "__main__":
    raise SystemExit(main())
