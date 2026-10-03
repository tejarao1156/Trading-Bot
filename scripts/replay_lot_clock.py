#!/usr/bin/env python
"""LOT-CLOCK A2: count the lots the position's clock sold early, and price what their own clock would have done.

Read-only, offline and free. It reads the fill ledger (opened ``mode=ro``) and the recorded
Webull option book (parquet), or a frozen fixture of the same, and constructs no vendor client,
imports no trade client and reaches no network. It never places, cancels, amends or previews an
order, and nothing it reports changes what the bot buys, sells or sizes.

    python scripts/replay_lot_clock.py --fixture tests/fixtures/lot_clock_webull_paths.json
    python scripts/replay_lot_clock.py --sqlite FILE --parquet DIR [--since 2026-09-28]
    python scripts/replay_lot_clock.py --sqlite FILE --parquet DIR --write-fixture OUT.json

**The question.** A position keeps the FIRST purchase's clock (``Portfolio.apply_fill`` sets
``opened_at`` only when the quantity goes up from zero), so a second lot of a contract already
held is sold on the first lot's two hours. The census (``tbot.risk.lot_clock``, from the ledger)
counts the lots and names the sales the position's clock cut short. For each such lot that has a
recorded Webull book this script prices the sale its own two hours would have made (the lot's
fill plus ``max_hold_hours`` of TRADING time, or the session-end flatten if that comes first) at
the recorded bid, against the real fill. ``docs/audit/research/lot-clock.md`` section 2 is the
regression anchor.

**What it will not say.** Below 30 independent observations over 15 trading days this is a
design decision, not a finding (CLAUDE.md section 5): the report prints INSUFFICIENT and the exit
code is 4, so a cron job or a ``&&`` cannot read an insufficient run as a measurement. Both floors
and the independence rule are imported, not retyped. The census is the ledger's own record; the
per-lot sale is MODELLED at a recorded bid and is never quoted as a recorded price.

**Degraded periods.** A clock-cut lot whose life (its buy to the later of its own limit and its real
sale) overlaps a degraded window of the ledger (a recorder or exits outage; the same strict rule as
``exit_arms.arm_report``) is listed as not replayable and counts toward no window or day of the
floor: an outage is not a market condition (CLAUDE.md section 5). The census rows stay the ledger's
own record; the count of lots inside a degraded window is printed beside them.

**Pricing.** The sale is decided on one snapshot and priced on the next as well: S0 is the bid
of the first snapshot whose cycle clock (ingest time minus 6 s) reaches the lot's own deadline, S1
the following snapshot's bid. An unreadable bid is skipped, never replaced by a mid or a zero. The
session-end flatten always wins a tie. Only the ``webull`` venue against the ``webull_chain`` book
tier is read; a lot with no recorded Webull book is listed as not replayable, never estimated.

**What it does not model.** THETA, the trailing stop and the 2-to-4-hour hold extension on the
extra minutes are not replayed (the bid's range over the lot's life is printed against the
stop and target instead). Cash, exposure and slot interactions of a longer hold are ignored.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import replay_exit_arms as exit_arms_replay

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.risk.exit_arms import (
    independent_window_count,
    price_verdict,
    session_flatten_at,
)
from tbot.risk.exits import ExitRules
from tbot.risk.lot_clock import (
    WEBULL,
    ExitDecision,
    FillRow,
    LotCensus,
    LotRecord,
    add_trading_hours,
    build_lot_census,
    decisions_from_events,
    decisions_from_rows,
    decisions_to_rows,
    fills_from_rows,
    fills_to_rows,
)

RecordedLot = exit_arms_replay.RecordedLot

INSUFFICIENT_EXIT = 4
"""Deliberately not 0: an insufficient run is not a successful measurement."""

REFUSED_EXIT = 2
"""The record could not be read (a naive time, an unreadable ledger): nothing was measured."""

MIN_WINDOWS = MIN_SAMPLE
"""30 independent windows (CLAUDE.md section 5), imported from the repository's own floor."""

MIN_DAYS = MIN_TRADING_DAYS
"""15 trading days (the lab's readiness floor), imported."""

FIXTURE_VERSION = 1

FIXTURE_TAIL_SNAPSHOTS = 3
"""Snapshots kept after the one the lot's own deadline fires on, so S1 is never cut off."""

CAVEAT = ("Below 30 independent observations this is a design decision, not a finding.")


def replay_rules() -> ExitRules:
    """The ladder's rules with no configuration read (the EA-1 pattern)."""
    return exit_arms_replay.replay_rules()


DEFAULT_MAX_HOLD_HOURS = replay_rules().max_hold_hours
"""The ladder's own limit, taken from the rules and not retyped."""


# --------------------------------------------------------------------------- the ledger
def connect_readonly(sqlite_path: Path) -> sqlite3.Connection:
    """The ledger opened for reading only: a write through this connection fails."""
    return sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)


def load_ledger_rows(sqlite_path: Path) -> tuple[list[FillRow], dict[str, ExitDecision]]:
    """Every fill (all venues, ledger order) and every order's decision, from the ledger."""
    con = connect_readonly(sqlite_path)
    try:
        fills = [
            FillRow(order_id=order, occ_symbol=occ, quantity=int(qty), price=float(price),
                    fees=float(fees), filled_at=dt.datetime.fromisoformat(at) if at else None,
                    venue=venue)
            for order, occ, qty, price, fees, at, venue in con.execute(
                "SELECT f.order_id, c.occ_symbol, f.qty, f.price, f.fees, f.filled_at, f.venue "
                "FROM fill f JOIN option_contract c USING(contract_id) "
                "ORDER BY f.filled_at, f.fill_id")]
        events = con.execute(
            "SELECT order_id, occurred_at, payload_json FROM order_events "
            "ORDER BY occurred_at, seq").fetchall()
    finally:
        con.close()
    return fills, decisions_from_events(events)


# --------------------------------------------------------------------------- the fixture
def _iso(t: dt.datetime) -> str:
    return t.isoformat()


def _own_deadline(bought_at: dt.datetime, max_hold_hours: float) -> dt.datetime:
    return add_trading_hours(bought_at, max_hold_hours)


def trim_for_fixture(rec: RecordedLot, max_hold_hours: float, rules: ExitRules) -> RecordedLot:
    """Keep the snapshots this report can read: from the fill to the snapshot the lot's own
    deadline (or the flatten) fires on, and a few more. The underlying history is not used here
    and is left out. Indices into ``obs`` are unchanged because only the tail is cut."""
    sale = per_lot_sale(rec, max_hold_hours=max_hold_hours, rules=rules)
    keep = len(rec.obs)
    if sale is not None and sale.index is not None:
        keep = min(keep, sale.index + 1 + FIXTURE_TAIL_SNAPSHOTS)
    if rec.actual_idx is not None:
        keep = max(keep, min(len(rec.obs), rec.actual_idx + 1 + FIXTURE_TAIL_SNAPSHOTS))
    return RecordedLot(
        lot_id=rec.lot_id, venue=rec.venue, occ=rec.occ, right=rec.right, qty=rec.qty,
        entry_at=rec.entry_at, entry_price=rec.entry_price, exit_at=rec.exit_at,
        exit_price=rec.exit_price, exit_reason=rec.exit_reason, ledger_net=rec.ledger_net,
        actual_idx=rec.actual_idx, obs=rec.obs[:keep], spot=[])


def fixture_dict(fills: list[FillRow], decisions: dict[str, ExitDecision],
                 lots: list[RecordedLot], degraded: list[tuple[dt.datetime, dt.datetime]],
                 provenance: dict, *, max_hold_hours: float, rules: ExitRules) -> dict:
    # Order ids are the venue's and carry nothing the report needs: they are replaced by a
    # position in the ledger so the fixture holds no identifier.
    keys = {}
    for f in fills:
        keys.setdefault(f.order_id, f"o{len(keys) + 1}")
    anon_fills = [FillRow(keys[f.order_id], f.occ_symbol, f.quantity, f.price, f.fees,
                          f.filled_at, f.venue) for f in fills]
    anon_decisions = {keys[o]: d for o, d in decisions.items() if o in keys}
    trimmed = [trim_for_fixture(r, max_hold_hours, rules) for r in lots]
    arms = exit_arms_replay.fixture_dict(trimmed, degraded, provenance)
    return {
        "version": FIXTURE_VERSION,
        "provenance": provenance,
        "degraded_windows": arms["degraded_windows"],
        "fills": fills_to_rows(anon_fills),
        "decisions": decisions_to_rows(anon_decisions),
        "lots": arms["lots"],
    }


def fixture_text(doc: dict) -> str:
    """One fill, one decision and one lot per line, so a fixture diff points at what changed."""
    def block(name: str, rows: list) -> str:
        body = ",\n".join(json.dumps(r, separators=(",", ":")) for r in rows)
        return f'"{name}":[\n{body}\n]'
    head = ",\n".join(f"{json.dumps(k)}:{json.dumps(v)}" for k, v in doc.items()
                      if k not in ("fills", "decisions", "lots"))
    return ("{\n" + head + ",\n" + block("fills", doc["fills"]) + ",\n"
            + block("decisions", doc["decisions"]) + ",\n" + block("lots", doc["lots"]) + "\n}\n")


def from_fixture(doc: dict):
    """(fills, decisions, recorded lots, degraded windows) from a frozen fixture."""
    if doc.get("version") != FIXTURE_VERSION:
        raise ValueError(f"unknown fixture version {doc.get('version')!r}")
    lots, degraded = exit_arms_replay.lots_from_fixture({
        "version": exit_arms_replay.FIXTURE_VERSION, "lots": doc["lots"],
        "degraded_windows": doc.get("degraded_windows", [])})
    return (fills_from_rows(doc["fills"]), decisions_from_rows(doc["decisions"]), lots, degraded)


# --------------------------------------------------------------------------- the counterfactual
@dataclass(frozen=True)
class PerLotSale:
    """What a lot's OWN clock would have sold, at the recorded bid (modelled, not recorded)."""

    deadline: dt.datetime
    """The lot's fill plus the limit, in trading time."""
    stop_at: dt.datetime
    """The earlier of that and the session-end flatten: the moment the sale is decided."""
    reason: str
    """``time`` (its own limit) or ``session_end`` (the flatten came first)."""
    index: int | None
    fired_at: dt.datetime | None
    bid_s0: float | None
    bid_s1: float | None
    net_s0: float | None
    net_s1: float | None
    bid_low: float | None
    bid_high: float | None
    """Lowest and highest readable bid from the fill to the sale, for the other-rules check."""


def _usable(bid: float | None) -> bool:
    return bid is not None and bid > 0


def per_lot_sale(rec: RecordedLot, *, max_hold_hours: float, rules: ExitRules) -> PerLotSale | None:
    """Walk the recorded book after the fill to the first snapshot whose CYCLE clock reaches the
    lot's own deadline (or the flatten, whichever is first) and has a readable bid. ``None`` when
    the market was shut on the lot's day or the deadline cannot be placed."""
    deadline = _own_deadline(rec.entry_at, max_hold_hours)
    flatten = session_flatten_at(rec.entry_at, rules)
    stop = deadline if flatten is None else min(deadline, flatten)
    reason = "session_end" if flatten is not None and flatten < deadline else "time"
    index = next((k for k, (clock, bid, _ask, _age) in enumerate(rec.obs)
                  if clock >= stop and _usable(bid)), None)
    seen = [bid for _clock, bid, _a, _g in (rec.obs if index is None else rec.obs[: index + 1])
            if _usable(bid)]
    low, high = (min(seen), max(seen)) if seen else (None, None)
    if index is None:
        return PerLotSale(deadline, stop, reason, None, None, None, None, None, None, low, high)
    nxt = rec.obs[index + 1][1] if index + 1 < len(rec.obs) else None
    priced = price_verdict(lot_price=rec.entry_price, bid_at_signal=rec.obs[index][1],
                           next_bid=nxt, qty=rec.qty)
    return PerLotSale(deadline, stop, reason, index, rec.obs[index][0], priced.bid_at_signal,
                      priced.would_exit_price, priced.net_at_signal, priced.net_at_next, low, high)


def _diff(net: float | None, real: float | None) -> float | None:
    if net is None or real is None:
        return None
    return round(net - real, 4) + 0.0


@dataclass(frozen=True)
class CutLot:
    """One lot the position's clock cut short, with whatever could be replayed for it."""

    lot: LotRecord
    recorded: RecordedLot | None
    sale: PerLotSale | None
    real_net: float | None
    diff_s0: float | None
    diff_s1: float | None
    not_replayable: str | None
    """Why there is no replay (no Webull book, an open lot, the market shut) or ``None``."""
    degraded: bool = False
    """The lot's life, buy to its own limit, overlaps a degraded window: listed, never replayed."""

    @property
    def replayed(self) -> bool:
        return self.not_replayable is None and self.diff_s0 is not None


def overlaps_degraded(start: dt.datetime, end: dt.datetime,
                      degraded: Sequence[tuple[dt.datetime, dt.datetime]]) -> bool:
    """The rule ``exit_arms.arm_report`` applies to a lot: a holding window that overlaps a
    degraded span (a recorder or exits outage) is excluded. An outage is not a market condition
    (CLAUDE.md section 5). A zero-width span excludes every lot it falls strictly inside."""
    return any(start < d_end and end > d_start for d_start, d_end in degraded)


def lot_span(lot: LotRecord, max_hold_hours: float) -> tuple[dt.datetime, dt.datetime]:
    """The time a lot's replay depends on: its buy to the later of its own deadline and its real
    sale. The counterfactual reads the book up to the deadline, so a hole in the record anywhere
    in it spoils the replay, not only a hole before the real sale."""
    end = _own_deadline(lot.bought_at, max_hold_hours)
    if lot.sold_at is not None and lot.sold_at > end:
        end = lot.sold_at
    return lot.bought_at, end


def _grade(lot: LotRecord, recorded: RecordedLot | None, max_hold_hours: float,
           rules: ExitRules, degraded: Sequence[tuple[dt.datetime, dt.datetime]]) -> CutLot:
    if overlaps_degraded(*lot_span(lot, max_hold_hours), degraded):
        return CutLot(lot, recorded, None, None, None, None,
                      "the lot's life overlaps a degraded window (an outage is not a market "
                      "condition)", degraded=True)
    if recorded is None:
        return CutLot(lot, None, None, None, None, None,
                      f"no recorded {exit_arms_replay.WEBULL_BOOK_SOURCE} book for this lot")
    if recorded.exit_at is None or recorded.ledger_net is None:
        return CutLot(lot, recorded, None, None, None, None, "the real sale is not recorded")
    sale = per_lot_sale(recorded, max_hold_hours=max_hold_hours, rules=rules)
    if sale is None or sale.index is None:
        return CutLot(lot, recorded, sale, recorded.ledger_net, None, None,
                      "the recorded book ends before the lot's own deadline")
    return CutLot(lot, recorded, sale, recorded.ledger_net,
                  _diff(sale.net_s0, recorded.ledger_net), _diff(sale.net_s1, recorded.ledger_net),
                  None)


def lot_id(lot: LotRecord) -> str:
    return (f"{market_date(lot.bought_at)}-{lot.bought_at.astimezone(ET):%H%M}-"
            f"{lot.occ_symbol[4:]}")


# --------------------------------------------------------------------------- the run
@dataclass
class Results:
    census: LotCensus
    max_hold_hours: float
    cut: list[CutLot]
    windows_all: int
    windows_with_book: int
    windows_add_ons: int
    windows_cut: int
    lots_with_book: int
    degraded_windows: int
    """How many degraded windows the run was given."""
    counted_in_degraded: int
    """Counted lots whose life overlaps one: kept in the census, left out of the replay."""
    cut_in_degraded: int
    """Clock-cut lots inside one: listed, never replayed, never counted toward the floor."""
    replayed: list[CutLot]
    replayed_windows: int
    replayed_days: int
    sum_s0: float | None
    sum_s1: float | None
    n_s1: int
    insufficient: bool


def run(fills: list[FillRow], decisions: dict[str, ExitDecision], recorded: list[RecordedLot], *,
        degraded: Sequence[tuple[dt.datetime, dt.datetime]],
        max_hold_hours: float = DEFAULT_MAX_HOLD_HOURS, rules: ExitRules | None = None) -> Results:
    """``degraded`` has no default on purpose: a caller that has not loaded the degraded windows
    must say so with an empty list, not by leaving the argument out."""
    rules = rules or replay_rules()
    census = build_lot_census(fills, decisions, max_hold_hours=max_hold_hours)
    book = {(r.occ, r.entry_at): r for r in recorded if r.venue == WEBULL}

    def has_book(lot: LotRecord) -> bool:
        return (lot.occ_symbol, lot.bought_at) in book

    counted = census.counted
    cut = [_grade(lot, book.get((lot.occ_symbol, lot.bought_at)), max_hold_hours, rules, degraded)
           for lot in counted if lot.clock_was_cut_short]
    replayed = [c for c in cut if c.replayed]

    def windows(lots) -> int:
        return independent_window_count([(r.bought_at, r.sold_at) for r in lots
                                         if r.sold_at is not None])

    cut_windows = [(c.lot.bought_at, _own_deadline(c.lot.bought_at, max_hold_hours))
                   for c in cut if not c.degraded]
    replay_windows = [(c.lot.bought_at, c.sale.deadline) for c in replayed]
    known_s1 = [c.diff_s1 for c in replayed if c.diff_s1 is not None]
    windows_replayed = independent_window_count(replay_windows)
    days = len({market_date(c.lot.bought_at) for c in replayed})
    return Results(
        census=census, max_hold_hours=max_hold_hours, cut=cut,
        windows_all=windows(counted),
        windows_with_book=windows([r for r in counted if has_book(r)]),
        windows_add_ons=windows([r for r in counted if r.is_add_on]),
        windows_cut=independent_window_count(cut_windows),
        lots_with_book=sum(1 for r in counted if has_book(r)),
        degraded_windows=len(degraded),
        counted_in_degraded=sum(1 for r in counted
                                if overlaps_degraded(*lot_span(r, max_hold_hours), degraded)),
        cut_in_degraded=sum(1 for c in cut if c.degraded),
        replayed=replayed, replayed_windows=windows_replayed, replayed_days=days,
        sum_s0=sum(c.diff_s0 for c in replayed) if replayed else None,
        sum_s1=sum(known_s1) if known_s1 else None, n_s1=len(known_s1),
        insufficient=windows_replayed < MIN_WINDOWS or days < MIN_DAYS or not replayed,
    )


# --------------------------------------------------------------------------- the report
def _f(x: float | None, nd: int = 2) -> str:
    return "n/a" if x is None else f"{round(x, nd) + 0.0:+.{nd}f}"


def _px(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def _m(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.1f}"


def _hm(t: dt.datetime | None) -> str:
    return "n/a" if t is None else t.astimezone(ET).strftime("%d %b %H:%M:%S")


def render(res: Results, rules: ExitRules | None = None) -> str:
    rules = rules or replay_rules()
    s = res.census.summary()
    out: list[str] = []
    w = out.append
    w(f"LOT CLOCK (LOT-CLOCK A2) - Webull only, limit {res.max_hold_hours:g} trading hours, "
      f"fees modelled at the ledger's round trip")
    w(CAVEAT)
    w("")
    w("census (recorded: the ledger's fills, first in first out)")
    w(f"  lots {s.lots}   positions {s.positions}   sessions with a buy {s.sessions}")
    w(f"  second or later lots {s.add_ons} ({s.second_lots} second, {s.third_lots} third)")
    w(f"  positions with more than one lot {s.multi_lot_positions}   lots inside them "
      f"{s.lots_in_multi_lot_positions}")
    w(f"  lots sold by the position's clock before their own limit {s.clock_cut}")
    w(f"  left out and not counted: {s.excluded_other_venue} lot(s) of another venue, "
      f"{s.skipped_no_fill_time} with no fill time, {s.unmatched_sells} sell(s) with nothing open")
    w(f"  lots with a recorded Webull book (replayable): {res.lots_with_book}")
    w(f"  degraded windows loaded: {res.degraded_windows}; counted lots overlapping one: "
      f"{res.counted_in_degraded} (kept in this census, left out of the replay); clock-cut lots "
      f"overlapping one: {res.cut_in_degraded}")
    w("")
    if not res.cut:
        w("not measured: no add-on was sold by the position clock")
    else:
        w("lots the position's clock sold early (a TIME sale before the lot's own limit)")
        w(f"  {'lot':27} {'no':>3} {'position opened':>16} {'own min':>8} {'position min':>13} "
          f"{'short by':>9}  sold")
        for c in res.cut:
            lot = c.lot
            w(f"  {lot_id(lot):27} {lot.lot_no:>3} {_hm(lot.position_opened_at):>16} "
              f"{_m(lot.own_age_trading_min):>8} {_m(lot.position_age_trading_min):>13} "
              f"{_m(lot.clock_cut_short_minutes):>9}  {_hm(lot.sold_at)} at "
              f"{_px(lot.sold_price)}")
        w("")
        w("what the lot's own clock would have sold, at the recorded bid, against the real fill "
          "(modelled prices, not recorded ones)")
        w(f"  {'lot':27} {'own deadline':>16} {'S0 bid':>7} {'S1 bid':>7} {'real net':>9} "
          f"{'diff S0':>9} {'diff S1':>9}")
        for c in res.cut:
            if not c.replayed:
                w(f"  {lot_id(c.lot):27} not replayable: {c.not_replayable}")
                continue
            sale = c.sale
            w(f"  {lot_id(c.lot):27} {_hm(sale.deadline):>16} {_px(sale.bid_s0):>7} "
              f"{_px(sale.bid_s1):>7} {_f(c.real_net):>9} {_f(c.diff_s0):>9} {_f(c.diff_s1):>9}"
              + ("" if sale.reason == "time" else "   [session-end flatten came first]"))
        w(f"  replayed {len(res.replayed)} of {len(res.cut)}; difference = the lot's own clock minus "
          f"the real sale, net of fees")
        w(f"  sum S0 {_f(res.sum_s0)}   sum S1 {_f(res.sum_s1)} (over {res.n_s1} with a next snapshot)")
        w("")
        w(f"other rules over the replayed lots (stop {-rules.stop_fraction:+.0%}, target "
          f"{rules.target_fraction:+.0%} of the premium)")
        for c in res.replayed:
            lo, hi = c.sale.bid_low, c.sale.bid_high
            price = c.recorded.entry_price
            if lo is None or hi is None:
                w(f"  {lot_id(c.lot):27} no readable bid")
                continue
            lo_c, hi_c = (lo - price) / price, (hi - price) / price
            touched = lo_c <= -rules.stop_fraction or hi_c >= rules.target_fraction
            w(f"  {lot_id(c.lot):27} bid moved {lo_c:+.0%} to {hi_c:+.0%} from the lot's price; "
              + ("a stop or target level WAS reached" if touched else "no stop or target level reached"))
        w("  THETA, the trailing stop and the 2-to-4-hour hold extension: not modelled")
    w("")
    w("independent windows (the repository's sweep; lots held concurrently are one window)")
    w(f"  all counted lots, buy to sale   {res.windows_all}")
    w(f"  lots with a recorded Webull book {res.windows_with_book}")
    w(f"  second or later lots             {res.windows_add_ons}")
    w(f"  clock-cut lots, buy to own limit {res.windows_cut}")
    w(f"  clock-cut lots replayed          {res.replayed_windows} windows over "
      f"{res.replayed_days} trading day(s)")
    w(f"  floor {MIN_WINDOWS} windows over {MIN_DAYS} trading days")
    w("")
    if not res.replayed:
        w("NOTHING WAS REPLAYED: a run that measured nothing is not a run that reached the floor.")
    elif res.insufficient:
        w("INSUFFICIENT: the replayed lots are below the floor. " + CAVEAT + " These are "
          "descriptions of the recorded paths; nothing is promoted or rejected.")
    else:
        w("AT THE FLOOR: the decision rule is not implemented in this build; read the numbers as "
          "a description.")
    return "\n".join(out)


# --------------------------------------------------------------------------- the entry point
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--fixture", default=None, help="replay a frozen fixture instead of the record")
    ap.add_argument("--parquet", default=None)
    ap.add_argument("--sqlite", default=None)
    ap.add_argument("--since", default=exit_arms_replay.WEBULL_SINCE,
                    help="first session whose recorded book is replayed (the census is the whole ledger)")
    ap.add_argument("--max-hold-hours", type=float, default=DEFAULT_MAX_HOLD_HOURS)
    ap.add_argument("--write-fixture", default=None,
                    help="write the loaded record to this JSON file and stop")
    args = ap.parse_args(argv)

    try:
        if args.fixture:
            fills, decisions, recorded, degraded = from_fixture(
                json.loads(Path(args.fixture).read_text()))
        else:
            parquet, sqlite = args.parquet, args.sqlite
            if not (parquet and sqlite):
                # Only the path that was not given is looked up; a run that names both reads
                # no configuration at all.
                from tbot.config import load_config
                cfg = load_config()
                parquet = parquet or cfg["parquet_dir"]
                sqlite = sqlite or cfg["sqlite_path"]
            fills, decisions = load_ledger_rows(Path(sqlite))
            recorded, degraded = exit_arms_replay.load_recorded_lots(
                Path(parquet), Path(sqlite), args.since)
            if args.write_fixture:
                prov = {
                    "what": "the ledger's fills and exit decisions, and the closed real Webull "
                            "lots with the recorded webull_chain book after each fill",
                    "built_by": "scripts/replay_lot_clock.py --write-fixture",
                    "research": "docs/audit/research/lot-clock.md section 2",
                    "clock": f"cycle clock = snapshot ingest time minus "
                             f"{exit_arms_replay.CLOCK_LEAD_S:g} s",
                    "tier": exit_arms_replay.WEBULL_BOOK_SOURCE, "venue": WEBULL,
                    "since": args.since,
                    "trimmed": "each lot keeps the snapshots from its fill to a few after its "
                               "own deadline; the underlying history is left out",
                    "order_ids": "replaced by a position in the ledger",
                }
                doc = fixture_dict(fills, decisions, recorded, degraded, prov,
                                   max_hold_hours=args.max_hold_hours, rules=replay_rules())
                Path(args.write_fixture).write_text(fixture_text(doc))
                print(f"wrote {len(doc['fills'])} fills, {len(doc['decisions'])} decisions and "
                      f"{len(doc['lots'])} lots to {args.write_fixture}")
                return 0
        res = run(fills, decisions, recorded, degraded=degraded,
                  max_hold_hours=args.max_hold_hours)
    except (ValueError, OSError, sqlite3.Error, KeyError) as exc:
        print(f"LOT CLOCK REFUSED TO RUN: {type(exc).__name__}: {exc}. Nothing was measured.",
              file=sys.stderr)
        return REFUSED_EXIT
    print(render(res))
    return INSUFFICIENT_EXIT if res.insufficient else 0


if __name__ == "__main__":
    raise SystemExit(main())
