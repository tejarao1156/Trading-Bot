"""On the first day a new configuration is in force, a path has earned
nothing under it, and must not be promoted.

Round-3 note (docs/audit/fix-RM-B-round3-required.md, RB2): "Unknown is
never 'unrestricted'." At `5aa0927` three pieces combined into round-1's
probe A, verbatim, for a whole frozen session:

* `fingerprint_first_seen` returned `None` for a fingerprint never recorded
  -- ALWAYS the case on the first evaluation after a change, because the row
  is written only after `evaluate` runs;
* `evaluate` judged a path absent from `evidence_since` "on all its
  evidence, unrestricted";
* sec 3.5 freezes the first verdict of a date for the whole date.

The verifier's run: "A' first day under fb: first_seen(fb)=None trades=40
B-era trades=0 ready=True ADMITTED=True". The same was true of the default
`evidence_since=None` (probe D) and of a SQLite error reading the history
(probe E), which was indistinguishable from "never seen". Design sec 3.5:
"Missing or unreadable evidence promotes nothing that day."

Every test here drives the whole round trip -- storage -> cutoff ->
`evaluate` -> record -> load -> `from_verdicts` -- because the round-2 test
handed `evaluate` the date directly and so could see none of this.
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

CHANGE_DAY = dt.date(2026, 3, 1)


def _good_trades(first: dt.date, n: int):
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


def _session(conn, *, day: dt.date, running_fp: str, book,
             history_conn=None):
    """One boot/first-cycle promotion pass: storage -> cutoff -> evaluate ->
    record -> load -> from_verdicts. ``history_conn`` is where the cutoff is
    read from (the same store unless a test breaks that read)."""
    refs, rtn, opened = book
    known = [r for r in refs if opened[r.decision_id] < day]
    running = {OD: running_fp}
    cutoffs = sp.evidence_cutoffs(
        history_conn or conn, running_fingerprint_of=running, market_date=day)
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


def _a_earned_its_promotion(conn):
    """Config A in force from Jan 1, 40 good trades Jan 2 - Feb 10 under it,
    and A's own pre-open pass on Feb 28 admits it -- the positive control,
    through the identical pipeline."""
    assert FA != FB
    book = _good_trades(dt.date(2026, 1, 2), 40)
    _session(conn, day=dt.date(2026, 1, 1), running_fp=FA, book=book)
    cutoffs, record, promotions = _session(
        conn, day=dt.date(2026, 2, 28), running_fp=FA, book=book)
    assert cutoffs == {OD: dt.date(2026, 1, 1)}
    assert record.trades == 40 and record.ready, record.summary
    assert promotions.admits(OD)
    return book


def test_a_strategy_was_promoted_on_the_first_day_of_a_new_configuration():
    conn = sqlite3.connect(":memory:")
    book = _a_earned_its_promotion(conn)

    # Mar 1: the operator changed the drive's parameters overnight. B has
    # never been recorded -- the row is written only after this evaluation.
    cutoffs, record, promotions = _session(
        conn, day=CHANGE_DAY, running_fp=FB, book=book)

    assert cutoffs == {OD: CHANGE_DAY}, (
        "an unrecorded fingerprint's cutoff is the evaluation's own market "
        "date -- never 'unrestricted'")
    assert record.fingerprint == FB
    assert record.trades == 0, (
        "all 40 trades were earned under A; not one was taken under B")
    assert not record.ready
    assert not promotions.admits(OD), (
        "promoted on the first day of a new configuration, on evidence "
        "earned under the old one")


def test_the_first_day_verdict_stays_refused_after_a_same_day_restart():
    """Sec 3.5 freezes the first verdict of a date. A restart on the change
    date re-runs the pass; B is now recorded (today), and must still read
    as having earned nothing."""
    conn = sqlite3.connect(":memory:")
    book = _a_earned_its_promotion(conn)
    _session(conn, day=CHANGE_DAY, running_fp=FB, book=book)

    cutoffs, record, promotions = _session(
        conn, day=CHANGE_DAY, running_fp=FB, book=book)

    assert cutoffs == {OD: CHANGE_DAY}
    assert record.trades == 0
    assert not promotions.admits(OD)


class _HistoryUnreadable:
    """A connection whose history reads fail, as a corrupt page or a locked
    file would. Everything else passes through to the real connection."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def execute(self, sql: str, *args):
        if sql.lstrip().upper().startswith("SELECT"):
            raise sqlite3.DatabaseError("database disk image is malformed")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_a_read_error_on_the_fingerprint_history_promotes_nothing():
    """Probe E. Design sec 3.5: "Missing or unreadable evidence promotes
    nothing that day." Under an UNCHANGED configuration that has earned its
    promotion, an unreadable history must still promote nothing -- and must
    read as unreadable, not as "never seen"."""
    conn = sqlite3.connect(":memory:")
    book = _a_earned_its_promotion(conn)

    cutoffs, record, promotions = _session(
        conn, day=CHANGE_DAY, running_fp=FA, book=book,
        history_conn=_HistoryUnreadable(conn))

    assert cutoffs is None, (
        "an unreadable history must be reported as unreadable, not as a "
        "cutoff for every path")
    assert record.trades == 0
    assert not record.ready
    assert not promotions.admits(OD), (
        "an unreadable fingerprint history promoted a path")


def test_evaluate_with_no_evidence_since_at_all_admits_nothing():
    """Probe D: the default `evidence_since=None` is "no cutoff known for
    any path", which is no evidence -- never all of it."""
    book = _good_trades(dt.date(2026, 1, 2), 40)
    refs, rtn, opened = book
    verdicts = p.evaluate(refs, starting_capital=1000.0, round_trip_net=rtn,
                          opened_of=opened, paths=frozenset({OD}))
    assert verdicts[OD].trades == 0
    assert not verdicts[OD].ready
    fps = {OD: FA}
    promotions = p.PromotionBook.from_verdicts(
        verdicts, running_fingerprint_of=fps, frozen_fingerprint_of=fps)
    assert not promotions.admits(OD)
    assert "no evidence cutoff" in promotions.reason(OD)
