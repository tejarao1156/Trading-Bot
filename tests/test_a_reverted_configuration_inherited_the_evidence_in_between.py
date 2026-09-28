"""A configuration that was changed away and later reverted must not inherit
the evidence earned under the configuration in between.

DESIGN-real-money-switch.md sec 3.2: "Changing a path's parameters restarts
its evidence." Round-3 note (docs/audit/fix-RM-B-round3-required.md, RB1):
the evidence cutoff is the start of the CURRENT CONTIGUOUS RUN of a path's
fingerprint, never the first day that fingerprint was ever seen.

The independent verifier's probe R (docs/audit/fix-RM-B-verify-round2.md,
RB1), driven here through the shipped storage-to-verdict round trip rather
than by handing `evaluate` a date:

1. Config A is recorded on Jan 1-3, with no trades.
2. Config B is in force from Jan 10 to Feb 23. 40 good trades are taken
   under B, and B is recorded daily.
3. The operator reverts to A on Mar 1.

At `5aa0927` the cutoff came from `MIN(market_date)` over every row A was
ever recorded under -- Jan 1 -- so all 40 of B's trades counted toward A and
A was promoted on evidence it never earned: "trades counted toward A=40 (all
40 were taken under B) ready=True ADMITTED=True".
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.learning import promotion as p
from tbot.learning.reflection import Outcome, Reflection
from tbot.storage import promotion as sp

ET = dt.timezone(dt.timedelta(hours=-4))
OD = p.OPENING_DRIVE

_KEY = sorted(p.PATH_KEYS[OD])[0]
FA = p.fingerprint_of(OD, {_KEY: "config-A"})
FB = p.fingerprint_of(OD, {_KEY: "config-B"})


def _good_trades(first: dt.date, n: int):
    """``n`` independent, priced, ledgered round trips, one a day from
    ``first``: 2 of every 3 win $30, 1 loses $20 -- a book that clears every
    readiness floor on its own."""
    refs, rtn, opened = [], {}, {}
    for i in range(n):
        day = first + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        did = f"{OD}-{day.isoformat()}"
        net = -20.0 if i % 3 == 0 else 30.0
        refs.append(Reflection(
            decision_id=did, resolved_at=at + dt.timedelta(seconds=600),
            direction="up", event_class="x", sources=(OD,),
            outcome=Outcome(realised_pnl=net, friction=5.0, fees=1.0,
                            holding_s=600.0),
            lesson="", venue="webull", carried_by=OD))
        rtn[did] = net
        opened[did] = day
    return refs, rtn, opened


def _session(conn, *, day: dt.date, running_fp: str, book):
    """One boot/first-cycle promotion pass, exactly as RM-H is to wire it:
    storage -> cutoff -> evaluate -> record -> load -> from_verdicts.

    Only lessons opened BEFORE ``day`` are passed in: a lesson opened today
    has not resolved by the pre-open pass, and handing it in would be the
    look-ahead CLAUDE.md sec 5 forbids.
    """
    refs, rtn, opened = book
    known = [r for r in refs if opened[r.decision_id] < day]
    running = {OD: running_fp}
    cutoffs = sp.evidence_cutoffs(
        conn, running_fingerprint_of=running, market_date=day)
    verdict = p.evaluate(
        known, starting_capital=1000.0, round_trip_net=rtn, opened_of=opened,
        evidence_since=cutoffs, paths=frozenset({OD}))[OD]
    assert sp.record_promotion_verdict(
        conn, market_date=day, path=OD, fingerprint=running_fp,
        verdict=verdict, independent_windows=verdict.independent_windows,
        evaluated_at=dt.datetime(day.year, day.month, day.day, 11, 0,
                                 tzinfo=dt.UTC))
    record = sp.load_promotion_verdict(conn, market_date=day, path=OD)
    assert record is not None
    promotions = p.PromotionBook.from_verdicts(
        {OD: record}, running_fingerprint_of=running,
        frozen_fingerprint_of={OD: record.fingerprint})
    return cutoffs, record, promotions


def _probe_r_history(conn):
    """Steps 1 and 2 of probe R. Returns the lesson book and B's last
    session's result, so the positive control is the SAME pipeline."""
    assert FA != FB
    book = _good_trades(dt.date(2026, 1, 12), 40)       # Jan 12 - Feb 20
    empty = ([], {}, {})
    for day in (dt.date(2026, 1, 1), dt.date(2026, 1, 2), dt.date(2026, 1, 3)):
        _session(conn, day=day, running_fp=FA, book=empty)
    last = None
    day = dt.date(2026, 1, 10)
    while day <= dt.date(2026, 2, 23):
        last = _session(conn, day=day, running_fp=FB, book=book)
        day += dt.timedelta(days=1)
    return book, last


def test_a_reverted_configuration_inherited_the_evidence_in_between():
    conn = sqlite3.connect(":memory:")
    book, (b_cutoffs, b_record, b_promotions) = _probe_r_history(conn)

    # Positive control, through the identical pipeline: B earned its
    # promotion, so the refusal below is about WHOSE evidence it is, not a
    # gate that refuses everything.
    assert b_cutoffs == {OD: dt.date(2026, 1, 10)}
    assert b_record.trades == 40 and b_record.ready, b_record.summary
    assert b_promotions.admits(OD)

    # Step 3: the operator reverts to A on Mar 1.
    revert = dt.date(2026, 3, 1)
    cutoffs, record, promotions = _session(
        conn, day=revert, running_fp=FA, book=book)

    assert cutoffs == {OD: revert}, (
        "A's current run starts on the revert date; Jan 1 is a PREVIOUS run "
        "of A, and everything between belongs to B")
    assert record.fingerprint == FA
    assert record.trades == 0, (
        "all 40 trades were taken under B and were counted toward A")
    assert not record.ready
    assert not promotions.admits(OD), (
        "A reverted configuration inherited the evidence of the "
        "configuration in between and was promoted on it")


def test_the_day_after_a_revert_still_excludes_the_evidence_in_between():
    """The row written on the revert date must not become a doorway: the
    next session reads A's run as starting Mar 1, not as the Jan 1 row that
    the Mar 1 row now joins by fingerprint."""
    conn = sqlite3.connect(":memory:")
    book, _ = _probe_r_history(conn)
    _session(conn, day=dt.date(2026, 3, 1), running_fp=FA, book=book)

    cutoffs, record, promotions = _session(
        conn, day=dt.date(2026, 3, 2), running_fp=FA, book=book)

    assert cutoffs == {OD: dt.date(2026, 3, 1)}
    assert record.trades == 0
    assert not promotions.admits(OD)
