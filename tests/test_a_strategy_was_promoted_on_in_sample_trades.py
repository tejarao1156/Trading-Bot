"""A path admitted on evidence earned under an ABANDONED fingerprint is
promoted on trades it never actually ran under.

DESIGN-real-money-switch.md sec 3.2: "Point in time. Only round trips...
opened after the path's fingerprint froze (sec 3.4) count. Changing a path's
parameters restarts its evidence."

The independent verifier's probe A (docs/audit/fix-RM-B-verify.md, finding
B1): build 40 good `opening_drive` trades under config A, change
`opening_drive_move_threshold` so a DIFFERENT fingerprint (`fb`) is now in
force, then evaluate. Every one of the 40 trades was opened under fingerprint
A -- none under `fb` -- so a verdict frozen under `fb` must be judged on ZERO
trades, and the path must NOT be admitted. Before this fix `evaluate` had no
per-path evidence cutoff at all, so the 40 trades counted regardless of which
fingerprint the verdict was frozen under: "the path is promoted under B on
zero trades taken under B" -- exactly the in-sample promotion this test is
named after. (The verifier also found that the test THIS name used to belong
to could never fail for that mistake, because it only ever asserted the
positive case; that assertion now lives, honestly named, in
`test_a_ready_path_with_a_matching_fingerprint_is_admitted.py`.)
"""

from __future__ import annotations

import datetime as dt

from tbot.learning import promotion as p
from tbot.learning.reflection import Outcome, Reflection

ET = dt.timezone(dt.timedelta(hours=-4))


def _reflection(decision_id: str, *, at: dt.datetime, net: float,
               path: str | None = None) -> Reflection:
    path = path or p.OPENING_DRIVE
    outcome = Outcome(realised_pnl=net, friction=5.0, fees=1.0,
                      holding_s=600.0)
    return Reflection(
        decision_id=decision_id, resolved_at=at + dt.timedelta(seconds=600),
        direction="up", event_class="x", sources=(path,), outcome=outcome,
        lesson="", venue="webull", carried_by=path)


def _book_before(path: str, n: int, *, before: dt.date):
    """``n`` independent, priced, ledgered round trips, all opened strictly
    BEFORE ``before``."""
    refs, rtn, opened = [], {}, {}
    start = before - dt.timedelta(days=n)
    for i in range(n):
        did = f"{path}-{i}"
        day = start + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        assert at.date() < before
        net = -20.0 if i % 3 == 0 else 30.0
        refs.append(_reflection(did, at=at, net=net, path=path))
        rtn[did] = net
        opened[did] = at.date()
    return refs, rtn, opened


def test_a_strategy_was_promoted_on_in_sample_trades():
    fingerprint_changed_on = dt.date(2026, 3, 1)
    # 40 trades, every one of them opened under the ABANDONED configuration,
    # strictly before the day the current fingerprint came into force.
    refs, rtn, opened = _book_before(
        p.OPENING_DRIVE, 40, before=fingerprint_changed_on)

    verdicts = p.evaluate(
        refs, starting_capital=1000.0, round_trip_net=rtn, opened_of=opened,
        evidence_since={p.OPENING_DRIVE: fingerprint_changed_on},
        paths=frozenset({p.OPENING_DRIVE}))
    verdict = verdicts[p.OPENING_DRIVE]

    assert verdict.trades == 0, (
        "all 40 trades were opened before the current fingerprint came into "
        "force and must not count as its evidence")
    assert not verdict.ready

    config_b = {"capital": 1000.0}
    fingerprint_b = p.fingerprint_of(p.OPENING_DRIVE, config_b)
    fps = {p.OPENING_DRIVE: fingerprint_b}
    book = p.PromotionBook.from_verdicts(
        verdicts, running_fingerprint_of=fps, frozen_fingerprint_of=fps)

    assert not book.admits(p.OPENING_DRIVE), (
        "promoted on in-sample trades: zero trades were taken under the "
        "fingerprint this verdict was frozen under")


def test_a_config_change_did_not_retroactively_admit_old_evidence():
    """The other half of the same guarantee, stated as a before/after so the
    cutoff's own effect (not just the end verdict) is pinned: the SAME book
    is READY with no cutoff and NOT READY once `evidence_since` names a date
    after every trade in it.
    """
    refs, rtn, opened = _book_before(
        p.OPENING_DRIVE, 40, before=dt.date(2026, 3, 1))

    unrestricted = p.evaluate(
        refs, starting_capital=1000.0, round_trip_net=rtn, opened_of=opened,
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]
    assert unrestricted.trades == 40
    assert unrestricted.ready, unrestricted.summary()

    restricted = p.evaluate(
        refs, starting_capital=1000.0, round_trip_net=rtn, opened_of=opened,
        evidence_since={p.OPENING_DRIVE: dt.date(2026, 3, 1)},
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]
    assert restricted.trades == 0
    assert not restricted.ready


def test_an_undated_trade_is_excluded_from_point_in_time_evidence_not_admitted():
    """"Unknown is not the favourable value" (round-2 note): a trade with no
    recorded opening date cannot prove it was taken under the current
    fingerprint, so once a cutoff applies it is EXCLUDED, never counted in
    the favourable direction.
    """
    since = dt.date(2026, 3, 1)
    at = dt.datetime(2026, 2, 1, 10, 0, tzinfo=ET)
    did = f"{p.OPENING_DRIVE}-undated"
    refs = [_reflection(did, at=at, net=30.0)]
    verdicts = p.evaluate(
        refs, starting_capital=1000.0, round_trip_net={did: 30.0},
        opened_of={},  # no entry at all for `did`: the open date is unknown
        evidence_since={p.OPENING_DRIVE: since},
        paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].trades == 0


def test_a_trade_opened_the_same_day_the_fingerprint_changed_counts_as_evidence():
    """The design's stated boundary, decided here because the design leaves it
    implicit: evidence is Eastern-market-date granular (`opened_of` is a
    date, sec 3.2; a verdict freezes per market date, sec 3.5), never finer,
    so a trade opened ON the date a fingerprint came into force already ran
    under that fingerprint for every purpose this table can see -- the
    cutoff is inclusive, not the exclusive "the same minute" a sub-day clock
    might otherwise suggest.
    """
    since = dt.date(2026, 3, 1)
    at = dt.datetime(since.year, since.month, since.day, 10, 0, tzinfo=ET)
    did = f"{p.OPENING_DRIVE}-same-day"
    refs = [_reflection(did, at=at, net=30.0)]
    verdicts = p.evaluate(
        refs, starting_capital=1000.0, round_trip_net={did: 30.0},
        opened_of={did: since}, evidence_since={p.OPENING_DRIVE: since},
        paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].trades == 1


def test_a_path_with_no_evidence_since_entry_is_judged_unrestricted():
    """A path `evidence_since` says nothing about is judged on all its
    evidence -- the caller has not wired a fingerprint history for it yet,
    which must read as "no cutoff", not as "exclude everything".
    """
    refs, rtn, opened = _book_before(
        p.OPENING_DRIVE, 40, before=dt.date(2026, 3, 1))
    verdicts = p.evaluate(
        refs, starting_capital=1000.0, round_trip_net=rtn, opened_of=opened,
        evidence_since={"news": dt.date(2026, 9, 1)},  # a DIFFERENT path
        paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].trades == 40
