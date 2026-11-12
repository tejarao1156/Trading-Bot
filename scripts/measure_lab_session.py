#!/usr/bin/env python
"""Replay one real chain across a whole session and count what each book does.

**Why this exists.** "Twelve scheduled books should produce twelve observations
a session" is a claim, and five real bugs in this repository were invisible to
review and obvious on the first live run. A fixture chain is built to give every
book something to buy; a live chain is not, and the difference is exactly where
a band with no candidate, a repricer veto or a risk refusal shows up.

**What it measures, and what it does not.** It reads one recorded chain
(``--chain``, required: there is no live fetch, because Cboe is no longer a
source this project calls), then
ticks the lab once a minute across a full session with that chain **restamped**
at each minute. So the *entry and exit counts are a measurement* -- every gate,
every risk rule, every fill and every fee is the live path -- and the **profit
and loss is not**. Prices are frozen, so nothing moves, every position exits on
its own clock at roughly minus the round trip, and a number read off that column
would be a statement about a market that did not happen. It is reported anyway,
labelled as the friction floor it actually is: the cost of doing this twelve
times a session, which is a real and useful figure on its own.

Nothing here writes to the live journal, places an order or touches the desk.
Run it with a data directory of its own::

    python scripts/measure_lab_session.py --chain tsla-2026-09-14.json
    python scripts/measure_lab_session.py --day 2026-09-14 --chain tsla-2026-09-14.json

The payload is a saved Cboe response (the recorded history is Cboe's, and the
parser is ``chain.parse_cboe``). Replaying it onto a session other than the one
it was saved on restamps a market that did not happen, so read the entry and
exit counts as a measurement of the roster, not of that day.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.marketview import build_view
from tbot.config import load_config
from tbot.data.chain import parse_cboe
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.research.lab import BOOKS, StrategyLab


def _fetch(path: Path) -> bytes:
    """Read the recorded payload. There is no live fetch: see the module docstring."""
    return path.read_bytes()


def _today_eastern() -> dt.date:
    """The market's date: Eastern, never UTC."""
    return dt.datetime.now(ET).date()


def _session_at_or_before(day: dt.date):
    """The most recent session on or before ``day``, looking back ten days."""
    for _ in range(10):
        session = session_for(day)
        if session is not None:
            return session
        day -= dt.timedelta(days=1)
    return None


def _positive_int(text: str) -> int:
    value = int(text)
    if value <= 0:
        # `while at < session.close: at += step` never ends on a step of zero
        # or less, so it is refused here rather than discovered as a hang.
        raise argparse.ArgumentTypeError(f"must be a positive number of "
                                         f"minutes, not {value}")
    return value


def _restamp(snapshot, at: dt.datetime):
    """The same book, dated at ``at``.

    Both stamps move together, so the snapshot reads as freshly fetched at every
    simulated minute. Moving only one would make the book look progressively
    staler and the data-quality gate would shut every book down by mid-morning
    -- which would be measuring the restamp rather than the roster.
    """
    import dataclasses
    return dataclasses.replace(snapshot, snapshot_ts=at, ingest_ts=at)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--day", default=None,
                    help="session to replay, YYYY-MM-DD; default is the most "
                         "recent trading day at or before today (Eastern)")
    ap.add_argument("--chain", type=Path, required=True,
                    help="a saved Cboe payload (required; there is no live fetch)")
    ap.add_argument("--step", type=_positive_int, default=1,
                    help="minutes between cycles; the live loop ticks at 1")
    args = ap.parse_args(argv)

    # The market's date is Eastern, never UTC: after 20:00 ET the UTC date is
    # already tomorrow, and the walk below would then start from a session that
    # has not happened.
    today = _today_eastern()
    session = _session_at_or_before(
        dt.date.fromisoformat(args.day) if args.day else today)
    if session is None:
        print("no trading session found in the last ten days", file=sys.stderr)
        return 2
    day = session.date
    raw = _fetch(args.chain)
    snapshot = parse_cboe(raw, ingest_ts=dt.datetime.now(dt.UTC))
    print(f"chain: {snapshot.source}  spot ${snapshot.spot:,.2f}  "
          f"{len(snapshot.quotes)} quotes")
    print(f"session: {day} {session.open:%H:%M}-{session.close:%H:%M} ET, "
          f"stepping {args.step} minute(s)")

    probe = build_view(_restamp(snapshot, session.open), [], now=session.open)
    acc = probe.accuracy
    print(f"view: {len(probe.rows)} rows, data accuracy "
          f"{acc.score:.3f} ({acc.label})" if acc else "view: no accuracy")
    if probe.sigma_hourly is None:
        # Stated rather than left to be discovered. `app.publish_view` passes
        # `state.daily_closes`, so the live path has a baseline and reachability
        # reorders a DTE-aware book's candidates; this script fetches no bars,
        # so reachability scores a neutral 1.0 for every contract and the
        # ordering here is flow and the volatility surface alone. It changes
        # *which* contract is bought, never *whether* -- which is what this
        # script measures.
        print("view: no realised-volatility baseline, so reachability is "
              "neutral here and the contract choice is flow-ordered; the live "
              "path has daily closes and reorders")

    with tempfile.TemporaryDirectory() as tmp:
        cfg = load_config({"TBOT_DATA_DIR": tmp})
        lab = StrategyLab.build(cfg, journal_path=Path(tmp) / "lab.jsonl",
                                now=session.open)
        at = session.open
        cycles = 0
        while at < session.close:
            view = build_view(_restamp(snapshot, at), [], now=at)
            lab.run_cycle(view, now=at)
            cycles += 1
            at += dt.timedelta(minutes=args.step)
        lab.flush_heartbeat()

        print(f"\n{cycles} cycles run\n")
        header = (f"{'book':<22}{'trigger':<9}{'in':>4}{'out':>5}"
                  f"{'net $':>10}  why")
        print(header)
        print("-" * len(header))
        totals = Counter()
        for spec in BOOKS:
            book = lab.book(spec.book_id)
            opened = len(book.trades) + len(book.portfolio.open_positions)
            closed = len(book.trades)
            net = sum(t.net for t in book.trades)
            diag = lab.book_diagnosis(spec.book_id)
            outcomes = diag.get("outcomes") or {}
            top = ", ".join(f"{n} {name}" for name, n in
                            sorted(outcomes.items(), key=lambda kv: -kv[1])[:3])
            totals["opened"] += opened
            totals["closed"] += closed
            if spec.trigger == "clock":
                totals["clock_opened"] += opened
                totals["clock_closed"] += closed
            print(f"{spec.book_id:<22}{spec.trigger:<9}{opened:>4}{closed:>5}"
                  f"{net:>10,.2f}  {top}")

        scheduled = [s for s in BOOKS if s.trigger == "clock"]
        print(f"\nOBSERVATIONS THIS SESSION: {totals['closed']} closed round "
              f"trips from {totals['opened']} entries")
        print(f"  clock-triggered: {totals['clock_closed']} closed of "
              f"{totals['clock_opened']} entries, across "
              f"{len(scheduled)} books")
        print(f"  signal-triggered: {totals['closed'] - totals['clock_closed']} "
              f"closed, across {len(BOOKS) - len(scheduled)} books")
        instants = {(s.schedule.minutes_after_open, s.schedule.side)
                    for s in scheduled}
        print(f"  those clock entries came from {len(instants)} distinct "
              f"instants; observations sharing one are correlated and are "
              f"never pooled")
        print("\nprices are frozen across the replay, so every net figure above "
              "is the friction floor -- what this roster costs to run -- and "
              "not a result.")
        print(json.dumps({"cycles": cycles, **totals}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
