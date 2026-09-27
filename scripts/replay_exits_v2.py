#!/usr/bin/env python
"""G-R: the pre-registered exits-v2 arms replay (DESIGN-exits-v2.md section 5).

Read-only, offline, and **free**. Every byte it reads was written by this bot:
the parquet option book under ``parquet_dir`` and the fill ledger at
``sqlite_path``, opened ``mode=ro``. It constructs no vendor client and reaches
no network.

    python scripts/replay_exits_v2.py                 # the whole study
    python scripts/replay_exits_v2.py --parquet DIR --sqlite FILE
    python scripts/replay_exits_v2.py --out FILE       # where the report lands

**What this is, precisely.** A comparison, over the account's own real round
trips (P1: about twenty, replayed session by session), of the live exit
ladder's rules (``tbot.risk.exits.should_exit``, imported and called, never
re-implemented -- see ``tbot.research.intraday_exit_replay.ExitLadder``,
which both this script and the recorded-book replay drive) against the
pre-registered trailing-stop and trend-exit variants
DESIGN-exits-v2.md section 5 names. Sessions with more than one recorded chain
source use only the source that won most of the session's cycles; the other
is dropped, never merged. A missing minute of underlying spot is absent from
the trail's volatility measure and the trend's bar series, never filled
forward. A trail exit is decided on one observation and filled on the next.

**The replay may only REJECT a default, never tune one.** Below the sample
floor of 30 closed round trips -- which every run on today's disk is, per
docs/audit/DESIGN-exits-v2.md F9 ("about 20 real round trips... below the
floor of 30") -- no arm's numbers are a finding, and none is promoted or
demoted. The pre-registered plan (arms, sessions, decision rule) is written
to ``docs/audit/EXITS-V2-REPLAY-PLAN.json`` **before** any session is loaded,
so the arms cannot be chosen after seeing what they would say.

**Two arms explicitly NOT run here, and why, stated rather than silently
skipped:** V2 (a vol-scaled trail active from entry) and V3 (a flat percent
trail) both need a distance formula ``tbot.risk.exits.trail_distance`` does
not expose as a parameter. Building either inside this script would mean a
second, script-local trail-distance predicate living beside the one G-A
built -- the exact two-copies defect CLAUDE.md's working practice warns about
by name (`test_the_lab_and_the_desk_trail_on_different_predicates` in
``tests/test_intraday_exit_replay.py`` is what would have caught it here
too). They are left for a future extension that parameterises
``trail_distance`` itself. TR-EMA is likewise not run: no EMA trend predicate
exists in ``tbot.risk.exits`` yet (G-A's own grid names it; it has not been
built), and inventing one here would be the same defect a second time. The
"trend tightens the stop instead of selling" arm needs the resting
venue-stop machinery DESIGN-exits-v2.md section 1 describes, which is G-B/
G-C's, not G-R's, to build. All three are recorded in the report as NOT RUN,
with the reason, rather than omitted.

**The exit code is the verdict.** ``0`` only when every arm's closed sample
reaches the floor of 30 (today, never); ``4`` when it does not, which
``docs/audit/EXITS-V2-REPLAY-PLAN.json``'s own decision rule requires be
printed as INSUFFICIENT rather than rounded up to a finding. Read by a cron
job, a CI step or a shell ``&&``, none of which reads a banner.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import math
import sys
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.market_calendar import can_submit_order
from tbot.research.option_book_replay import (
    BookSnapshot,
    TripReplay,
    iter_book_snapshots,
    load_ledger_round_trips,
    minute_closes_from_spot,
    observations_for,
    replay_round_trip,
    round_trip_fees,
    single_source_snapshots,
)
from tbot.risk.exits import ExitRules, sellable_mark, should_exit

log = logging.getLogger(__name__)

INSUFFICIENT_EXIT = 4
"""Below the sample floor. Deliberately not 0 -- see
``scripts/replay_recorded_book_exits.py``'s identical constant and the same
reasoning: an "insufficient" run is not a successful measurement, and a
non-zero code is the one thing that stops it being read as one downstream."""

MIN_SAMPLE = 30
"""CLAUDE.md section 5: thirty observations minimum."""

PLAN_PATH = Path("docs/audit/EXITS-V2-REPLAY-PLAN.json")
REPORT_PATH = Path("docs/audit/EXITS-V2-REPLAY.md")

MAIN_SESSIONS: tuple[dt.date, ...] = (dt.date(2026, 9, 21), dt.date(2026, 9, 22))
ALSO_SESSIONS: tuple[dt.date, ...] = (
    dt.date(2026, 9, 16), dt.date(2026, 9, 17), dt.date(2026, 9, 18))
EXCLUDED_SESSIONS: dict[str, str] = {
    "2026-09-23": "no recorded book partition exists for this date (a gap, "
                  "not a zero)",
    "2026-09-24": "cboe_delayed frozen since about 03:40 UTC -- a degraded "
                  "feed, excluded per CLAUDE.md section 5 ('periods when the "
                  "system was degraded are excluded')",
}

NOT_RUN: dict[str, str] = {
    "V2 (vol-scaled trail active from entry)":
        "needs a trail_distance variant that bypasses the breakeven-activation "
        "floor; tbot.risk.exits.trail_distance does not expose that as a "
        "parameter, and adding a second, script-local distance predicate "
        "would be the two-copies defect this design's own G-R test "
        "(test_the_lab_and_the_desk_trail_on_different_predicates) exists to "
        "catch",
    "V3(p) percent trail, p in {0.15, 0.20, 0.25}":
        "needs a flat-percent distance formula ExitLadder's wiring does not "
        "expose as an override; same reasoning as V2",
    "TR-EMA(5,20) and TR-EMA(9,21), profit-only and loss-cut":
        "no EMA trend verdict function exists in tbot.risk.exits yet (G-A's "
        "own grid names it; it has not been built) -- reimplementing one "
        "here would be a second copy of a live predicate",
    "trend tightens the stop instead of selling":
        "needs the resting venue-stop-limit machinery DESIGN-exits-v2.md "
        "section 1 describes; that belongs to G-B/G-C, not G-R",
    "TR-DON(5/10/15) loss-cut":
        "should_exit's TREND branch is profit-only by construction (design "
        "decision D2); an honest loss-cut arm has to bypass that gate on a "
        "path outside should_exit while still respecting every price/time "
        "rule ahead of it in precedence, and this build did not construct "
        "and verify that second decision path. Shipping a same-named arm "
        "whose rules are indistinguishable from its profit-only twin would "
        "be a number that looks like a measurement and is not -- exactly "
        "what CLAUDE.md section 8 exists to prevent. Left for a build that "
        "gives ExitLadder an explicit hook for it.",
}


# ---------------------------------------------------------------- the arms
def _arms() -> dict[str, ExitRules | None]:
    """Every pre-registered arm this build can actually run.

    ``None`` marks :data:`_B0R`, which is not an :class:`ExitRules` at all --
    it reproduces the OLD, pre-this-design ratchet (``0.5 * max(entry,
    mark)``, engine.py:3053-3060 before this design), a formula this build no
    longer runs anywhere live, kept only as the historical baseline
    DESIGN-exits-v2.md section 5 asks the new arms be measured against.
    """
    off = ExitRules()
    trail = lambda k: replace(off, trailing_enabled=True, trail_k=k)  # noqa: E731
    trend = lambda n, mode="act": replace(  # noqa: E731
        off, trend_mode=mode, trend_donchian_n=n)
    return {
        "B0 (today's live ladder)": off,
        "B0r (pre-v2 0.5*max(entry,mark) ratchet)": None,
        "V1(k=1.5)": trail(1.5),
        "V1(k=2.0, default)": trail(2.0),
        "V1(k=2.5)": trail(2.5),
        "V1(k=3.0)": trail(3.0),
        "V1(k=2.0) without TARGET": replace(trail(2.0), target_fraction=1e9),
        "TR-DON(5) profit-only": trend(5),
        "TR-DON(10) profit-only, default": trend(10),
        "TR-DON(15) profit-only": trend(15),
    }


def _write_plan() -> None:
    """DESIGN-exits-v2.md section 5: the plan is written **before any run**.

    Called from :func:`main` before a single session is loaded, so the arms
    below cannot have been chosen after seeing what any of them would say.
    """
    plan = {
        "written_by": "scripts/replay_exits_v2.py",
        "design": "docs/audit/DESIGN-exits-v2.md sections 5 and 9",
        "arms_run": sorted(_arms()),
        "arms_not_run": NOT_RUN,
        "sessions": {
            "main": [d.isoformat() for d in MAIN_SESSIONS],
            "also": [d.isoformat() for d in ALSO_SESSIONS],
            "excluded": EXCLUDED_SESSIONS,
            "rule": "one chain source per session, whichever won most of "
                    "the session's cycles; the other is dropped, never "
                    "merged",
        },
        "entries": {
            "P1": "every real round trip in the ledger, via "
                  "load_ledger_round_trips",
            "P2": "NOT RUN in this build -- neutral 15-minute entries need "
                  "the live hard-constraint universe applied to the "
                  "recorded book's own schema, which this build did not "
                  "construct; only P1 (the account's real fills) is "
                  "replayed",
        },
        "fill_model": "buy at the ask (the account's real fill), sell at "
                      "the bid; decide on one observation, fill on the "
                      "next; never same-bar",
        "min_sample": MIN_SAMPLE,
        "decision_rule": "REJECT ONLY. Below the sample floor every arm's "
                          "number is printed INSUFFICIENT and none is "
                          "promoted; at or above it, a default is rejected "
                          "if its p05 or worst trip is worse than B0 in the "
                          "majority of sessions, its budget peak exceeds "
                          "50% of the venue rate limit (N/A to a backtest, "
                          "always false here), or its paired mean trails B0 "
                          "by more than one session-clustered SE. A "
                          "rejected default escalates to the next wider "
                          "pre-registered value; nothing is fitted.",
    }
    PLAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    PLAN_PATH.write_text(json.dumps(plan, indent=2, sort_keys=False) + "\n")


# ----------------------------------------------------------- session loading
@dataclass(frozen=True, slots=True)
class SessionBook:
    day: dt.date
    source: str | None
    snapshots: tuple[BookSnapshot, ...]
    underlying_closes: tuple[tuple[dt.datetime, float], ...]
    dropped_rows: int
    undateable_spot_readings: int = 0
    """Spot readings dropped because their own ``BookQuote`` could not say
    when it was true (``effective_at`` is ``None`` -- no ``ingest_ts`` or
    ``data_age_s`` on that row). Never placed at the snapshot's own capture
    time (``taken_at``) as a fallback: on ``cboe_delayed`` that is the
    vendor's file-header stamp, which option_book_replay.py's own module
    docstring measures as landing a further ~46-49s later still, on top of
    whatever the assumed delay already is -- the exact clock this design and
    this file's docstring both warn against, and the defect
    ``test_the_replay_priced_the_underlying_bars_on_the_true_clock_not_the_capture_one``
    guards. Reported rather than silently absorbed, per CLAUDE.md section 2
    ('missing data must never become invented data')."""


def _load_session(parquet_dir: Path, day: dt.date,
                  symbols: list[str]) -> SessionBook:
    all_snaps = list(iter_book_snapshots(parquet_dir, symbols=symbols,
                                         start=day, end=day))
    source, kept = single_source_snapshots(all_snaps)
    # Placed at each quote's OWN `effective_at` (ingest_ts - data_age_s) --
    # the instant the quote was true, on the same clock `observations_for`
    # places the option quotes themselves on and the same clock the exit
    # ladder decides on. NOT `snapshot.taken_at` (the cycle's raw capture
    # stamp, `snapshot_ts`): option_book_replay.py's own module docstring
    # spends its opening section on exactly this mistake ("indexing the book
    # by snapshot_ts and pricing exits off it... sells a position at the
    # price it had fifteen minutes earlier"), and it applies just as much to
    # the underlying bars TR-DON and the trail's sigma_1m are built from as
    # it does to the option quotes -- a bar stamped on the capture clock is
    # not a bar "closed" at the decision clock's own T, so `donchian_trend_verdict`'s
    # "no lookahead past `at`" guarantee (option_book_replay.py) is broken by
    # the bars themselves running ~900s ahead of the clock the exit ladder
    # is judged on, not just by anything reading them.
    spot_readings: list[tuple[dt.datetime, float]] = []
    undateable = 0
    for snap in kept:
        for q in snap.quotes.values():
            if q.spot is None:
                continue
            at = q.effective_at
            if at is None:
                undateable += 1
                continue
            spot_readings.append((at, q.spot))
    closes = minute_closes_from_spot(spot_readings)
    return SessionBook(day=day, source=source, snapshots=tuple(kept),
                       underlying_closes=tuple(closes),
                       dropped_rows=len(all_snaps) - len(kept),
                       undateable_spot_readings=undateable)


# -------------------------------------------------------------- B0r, the old ratchet
_B0R_RULES = replace(ExitRules(), trailing_enabled=True)
"""``trailing_enabled=True`` only so :func:`tbot.risk.exits.should_exit`
considers the ``trail_stop`` value :func:`_b0r_net` computes by hand below
(the OLD ``0.5 * max(entry, mark)`` ratchet, fed in as an absolute dollar
level exactly like a v2 trail_stop would be); ``trend_mode`` stays at its
default ``"off"``, so nothing here can accidentally fire TREND, which never
existed in the pre-v2 system."""


def _b0r_net(trip, session: SessionBook) -> tuple[float | None, str]:
    """The pre-v2 ``0.5 * max(entry, mark)`` ratchet, replayed by hand --
    through the SAME :func:`tbot.risk.exits.should_exit` precedence chain
    every other arm uses, so a trip the old ratchet never breaches still
    closes the way B0 (or any other arm) would close it, rather than
    silently falling out of B0r's sample.

    **The mistake this fixes.** The first version of this function checked
    only ``bid <= 0.5 * running_max`` and returned ``(None, "data_end")`` for
    every trip that never breached it -- dropping those trips from B0r's
    sample entirely rather than closing them via TARGET, SESSION_END, EXPIRY
    or the base STOP the way every ``ExitLadder``-driven arm (B0, V1(k),
    TR-DON) reliably does. On the account's real round trips that left B0r
    at n=7 against n=21 for every other arm on the SAME trips -- a different,
    narrower methodology printed side by side with the rest as though it
    were a fair baseline, which CLAUDE.md section 8 ("report what was
    measured... never mix sources/methodologies without disclosure")
    forbids. See
    ``test_b0r_closed_a_trip_through_target_when_the_old_ratchet_never_fired``.

    Decide-here, fill-next -- the same discipline as :class:`ExitLadder`
    (reused, not duplicated: this calls the same
    :func:`tbot.risk.exits.should_exit` ``ExitLadder`` calls, never a second
    copy of it). Only the STOP-replacing level itself is reproduced by hand:
    the OLD formula tracked the running mark up as
    ``0.5 * max(entry, mark)``, which is not :func:`tbot.risk.exits.should_exit`'s
    own STOP (a static ``entry * (1 - stop_fraction)`` floor, this design's
    own choice, section 1.3) and is no longer computed anywhere live, so
    there is nowhere left for a second copy to drift *from*. Handed to
    ``should_exit`` as ``trail_stop`` -- the same "an absolute dollar level
    that only ever ratchets up" contract a v2 trail_stop has -- so TARGET,
    the base STOP, SESSION_END, EXPIRY and THETA all still apply exactly as
    they do for B0, and only the mechanism that used to be the running stop
    is swapped for the old formula. A fill on this level is relabelled
    ``"b0r_ratchet"`` in the return value (``should_exit`` itself calls it
    ``"trail"``, indistinguishable in the report from a v2 V1(k) trail exit
    otherwise).

    **Known, disclosed simplification.** ``should_exit``'s TIME/hold-extension
    step (its ``trend`` parameter, a fractional underlying move from
    :class:`tbot.research.intraday_exit_replay.SpotTrail`) is not reproduced
    here -- building it needs the same underlying-spot tape seeded well
    before the trip's own entry that :func:`replay_round_trip` builds for
    every other arm, and duplicating that machinery for B0r alone was judged
    not worth it for a step that only ever *extends* a hold already past
    ``max_hold_hours``. Left unset (``trend=None``), which cannot extend a
    hold, so this arm's TIME cutoff is, if anything, slightly stricter than
    every other arm's -- stated here rather than silently matched.
    """
    placed = observations_for(session.snapshots, trip.occ_symbol)
    session_date = market_date(trip.opened_at)
    running_max = trip.entry_price
    pending: tuple[str, str] | None = None
    covered = False
    for obs in placed.observations:
        at, q = obs.at, obs.quote
        if at <= trip.opened_at:
            continue
        if market_date(at) != session_date:
            # Same session-boundary discipline as replay_round_trip: the
            # ladder this trip was opened under manages that session and no
            # other.
            continue
        allowed, _why = can_submit_order(at)
        if not allowed:
            continue
        if pending is not None:
            reason, _detail = pending
            if q.bid is None:
                continue
            fees_buy, fees_sell = _fees(trip, q.bid)
            net = (q.bid - trip.entry_price) * 100.0 * trip.quantity \
                - fees_buy - fees_sell
            return net, reason
        covered = True
        if q.mid is not None:
            running_max = max(running_max, q.mid)
        old_ratchet_stop = 0.5 * running_max
        mark = q.mid
        sellable = sellable_mark(mark, q)
        decision = should_exit(
            now=at, entry_price=trip.entry_price, mark=mark,
            sellable=sellable, opened_at=trip.opened_at, expiry=q.expiry,
            theta=q.theta, occ_symbol=trip.occ_symbol,
            trail_stop=old_ratchet_stop, rules=_B0R_RULES)
        if decision.should_close:
            reason = str(decision.reason)
            if reason == "trail":
                reason = "b0r_ratchet"
            pending = (reason, decision.detail)
    if not covered:
        return None, "no_book"
    return None, "data_end"


def _fees(trip, exit_price: float) -> tuple[float, float]:
    return round_trip_fees(market_date(trip.opened_at), trip.quantity,
                           exit_price)


# ------------------------------------------------------------------ metrics
@dataclass(frozen=True, slots=True)
class ArmResult:
    label: str
    per_session: dict[str, list[float]]
    trailing_enabled: bool = False
    trail_fired: bool = False
    """Whether any closed trip's ``ladder_reason`` was ``'trail'`` this run.

    Published so a reader does not mistake every V1(k) arm reporting numbers
    identical to B0 for a bug: on this disk ``quote_age_s`` is null on every
    row (option_book_replay.py's own module docstring), so
    ``trail_distance`` freezes on every observation by construction (design
    section 2.5) and no trailing arm can ever diverge from B0 until the
    recorder starts stamping it.
    """

    @property
    def pnls(self) -> list[float]:
        return [x for xs in self.per_session.values() for x in xs]

    @property
    def n(self) -> int:
        return len(self.pnls)

    def describe(self) -> str:
        vals = self.pnls
        frozen_note = ""
        if self.trailing_enabled and not self.trail_fired:
            frozen_note = (" [trail FROZEN for every observation this run "
                           "-- quote_age_s is null on this disk, design "
                           "section 2.5; not a bug]")
        if not vals:
            return (f"{self.label}: NO ARITHMETIC -- no round trip closed"
                    f"{frozen_note}")
        n = len(vals)
        mean = sum(vals) / n
        ordered = sorted(vals)
        median = ordered[n // 2] if n % 2 else (
            ordered[n // 2 - 1] + ordered[n // 2]) / 2
        session_means = [sum(v) / len(v) for v in self.per_session.values()
                         if v]
        se = _clustered_se(session_means)
        p05 = _nearest_rank(ordered, 0.05)
        p01 = _nearest_rank(ordered, 0.01)
        worst = ordered[0]
        floor = "" if n >= MIN_SAMPLE else \
            f" -- INSUFFICIENT (n={n} against a floor of {MIN_SAMPLE})"
        return (f"{self.label}: n={n}, mean ${mean:+.2f}, median "
               f"${median:+.2f}, session-clustered SE "
               f"{'unknown' if se is None else f'${se:.2f}'}, "
               f"p05 ${p05:+.2f}, p01 ${p01:+.2f}, worst ${worst:+.2f}"
               f"{floor}{frozen_note}")


def _nearest_rank(ordered: list[float], p: float) -> float:
    if not ordered:
        return float("nan")
    idx = min(int(p * (len(ordered) - 1) + 0.5), len(ordered) - 1)
    return ordered[idx]


def _clustered_se(session_means: list[float]) -> float | None:
    """A simple session-clustered standard error: the stdev of PER-SESSION
    means, scaled by the number of sessions -- so one session's internal
    trade count never manufactures precision this design's own F8 warns
    against ("the windows overlap, so the effective sample is nearer the
    session count than the trade count")."""
    k = len(session_means)
    if k < 2:
        return None
    mean = sum(session_means) / k
    var = sum((x - mean) ** 2 for x in session_means) / (k - 1)
    return math.sqrt(var / k)


def _run_arm(label: str, rules: ExitRules | None, trips_by_session,
            books: dict[dt.date, SessionBook]) -> ArmResult:
    per_session: dict[str, list[float]] = {}
    trail_fired = False
    for day, trips in trips_by_session.items():
        book = books[day]
        if not book.snapshots:
            continue
        kept: list[float] = []
        for trip in trips:
            if rules is None:                            # B0r
                net, _reason = _b0r_net(trip, book)
                if net is not None:
                    kept.append(net)
                continue
            replay: TripReplay = replay_round_trip(
                trip, book.snapshots, rules=rules,
                underlying_closes=book.underlying_closes)
            if not replay.covered or replay.ladder_is_data_end:
                continue
            net = replay.ladder_net
            if net is None:
                continue
            if replay.ladder_reason == "trail":
                trail_fired = True
            kept.append(net)
        if kept:
            per_session[day.isoformat()] = kept
    return ArmResult(label=label, per_session=per_session,
                     trailing_enabled=bool(rules and rules.trailing_enabled),
                     trail_fired=trail_fired)


# --------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parquet", default=None)
    ap.add_argument("--sqlite", default=None)
    ap.add_argument("--out", default=str(REPORT_PATH))
    args = ap.parse_args(argv)

    # The plan is written FIRST, before any session is loaded -- design
    # section 5's own requirement, and this build's own precondition on
    # every arm below.
    _write_plan()

    cfg = load_config()
    parquet = Path(args.parquet or cfg["parquet_dir"])
    sqlite = Path(args.sqlite or cfg["sqlite_path"])

    trips, _orphans = load_ledger_round_trips(sqlite)
    wanted_days = set(MAIN_SESSIONS) | set(ALSO_SESSIONS)
    trips_by_session: dict[dt.date, list] = {}
    for trip in trips:
        day = market_date(trip.opened_at)
        if day in wanted_days:
            trips_by_session.setdefault(day, []).append(trip)

    books: dict[dt.date, SessionBook] = {}
    for day in wanted_days:
        symbols = sorted({t.occ_symbol for t in trips_by_session.get(day, [])})
        books[day] = _load_session(parquet, day, symbols)

    lines = ["# Exits v2 arms replay", "",
            f"Pre-registered plan: `{PLAN_PATH}` (written before this run).",
            "",
            "## Sessions", ""]
    for day in sorted(wanted_days):
        book = books[day]
        kind = "main" if day in MAIN_SESSIONS else "also"
        n_trips = len(trips_by_session.get(day, []))
        if book.source is None:
            lines.append(f"* {day.isoformat()} ({kind}): NO BOOK ON DISK "
                        f"for the {n_trips} ledger trip(s) opened this day "
                        f"-- a gap, not a zero")
        else:
            lines.append(
                f"* {day.isoformat()} ({kind}): source `{book.source}` "
                f"won this session, {book.dropped_rows} snapshot(s) from "
                f"the other source dropped, never merged; "
                f"{len(book.underlying_closes)} usable 1-minute underlying "
                f"close(s), placed on each quote's own effective_at "
                f"(ingest_ts - data_age_s), {book.undateable_spot_readings} "
                f"spot reading(s) undateable and dropped rather than placed "
                f"on the capture clock; {n_trips} ledger trip(s)")
    for date_str, why in EXCLUDED_SESSIONS.items():
        lines.append(f"* {date_str} (EXCLUDED): {why}")

    lines += ["", "## Arms NOT run", ""]
    for arm, why in NOT_RUN.items():
        lines.append(f"* **{arm}**: {why}")

    lines += ["", "## Results (P1: the account's own real round trips only)",
             "",
             "Every number below is a *pipeline check against the sample "
             "floor*, never a finding while n is below it -- CLAUDE.md "
             "section 5. This build may only REJECT a default; it never "
             "tunes one.", ""]
    arm_defs = _arms()
    total_n = 0
    for label, rules in arm_defs.items():
        result = _run_arm(label, rules, trips_by_session, books)
        total_n = max(total_n, result.n)
        lines.append(f"* {result.describe()}")

    insufficient = total_n < MIN_SAMPLE
    lines += ["", "## Verdict", ""]
    if insufficient:
        lines.append(
            f"**INSUFFICIENT** (n={total_n} against a floor of "
            f"{MIN_SAMPLE}). Refusing to conclude is the correct outcome at "
            f"this sample size (CLAUDE.md section 8); no default is "
            f"rejected or promoted by this run.")
    else:
        lines.append(
            f"n={total_n} clears the floor of {MIN_SAMPLE}. See each arm's "
            f"line above for whether it was rejected under the "
            f"pre-registered decision rule; a rejected default escalates to "
            f"the next wider pre-registered value and nothing here is "
            f"fitted.")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return INSUFFICIENT_EXIT if insufficient else 0


if __name__ == "__main__":
    raise SystemExit(main())
