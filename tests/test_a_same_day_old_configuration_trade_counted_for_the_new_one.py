"""A trade opened under the old configuration earlier on the change date
must not count toward the new configuration's evidence.

Round-3 note (docs/audit/fix-RM-B-round3-required.md, RN1), the verifier's
probe S: config A is recorded at 09:00, a trade is opened under A that
morning, the configuration changes, and a restart records the new
fingerprint on the SAME market date -- design sec 3.5 allows the pass "at
boot", so the new fingerprint's first row can be written mid-session. At
`5aa0927` the boundary was inclusive (`opened >= since`), so the A trade
counted toward the new fingerprint: `trades=1`.

**The decision, from the design's intent.** Sec 3.2 counts only round trips
"opened after the path's fingerprint froze". Evidence is dated to the
Eastern market date (`opened_of` is a date), so a date on which the
fingerprint changed holds trades from BOTH configurations and nothing
recorded can tell them apart. Unknown is not the favourable value: the
boundary is EXCLUSIVE, and a change date's trades never count toward the
new fingerprint -- including, as the counter-case, a trade genuinely opened
after the change on that date. The cost is at most one session of evidence
per configuration change; the alternative is admitting another
configuration's trades.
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

CHANGE_DAY = dt.date(2026, 3, 2)


def _trade(did: str, *, day: dt.date, hour: int):
    at = dt.datetime(day.year, day.month, day.day, hour, 0, tzinfo=ET)
    ref = Reflection(
        decision_id=did, resolved_at=at + dt.timedelta(seconds=600),
        direction="up", event_class="x", sources=(OD,),
        outcome=Outcome(realised_pnl=30.0, friction=5.0, fees=1.0,
                        holding_s=600.0),
        lesson="", venue="webull", carried_by=OD)
    return ref, {did: 30.0}, {did: day}


def _record(conn, *, day: dt.date, hour_utc: int, fingerprint: str) -> None:
    empty = p.evaluate([], starting_capital=1000.0, evidence_since={},
                       paths=frozenset({OD}))[OD]
    assert sp.record_promotion_verdict(
        conn, market_date=day, path=OD, fingerprint=fingerprint,
        verdict=empty, independent_windows=0,
        evaluated_at=dt.datetime(day.year, day.month, day.day, hour_utc, 0,
                                 tzinfo=dt.UTC))


def _trades_counted_for_b(conn, *, as_of: dt.date, trade) -> int:
    """storage -> cutoff -> evaluate, for the NEW fingerprint, as of
    ``as_of``: how many of ``trade`` count as B's evidence."""
    ref, rtn, opened = trade
    cutoffs = sp.evidence_cutoffs(
        conn, running_fingerprint_of={OD: FB}, market_date=as_of)
    verdict = p.evaluate(
        [ref], starting_capital=1000.0, round_trip_net=rtn, opened_of=opened,
        evidence_since=cutoffs, paths=frozenset({OD}))[OD]
    return verdict.trades


def _change_mid_session(conn) -> None:
    """A recorded at 09:00 ET, then a restart after a config change records
    B at 12:00 ET on the same market date."""
    _record(conn, day=CHANGE_DAY, hour_utc=13, fingerprint=FA)
    _record(conn, day=CHANGE_DAY, hour_utc=16, fingerprint=FB)


def test_a_same_day_old_configuration_trade_counted_for_the_new_one():
    conn = sqlite3.connect(":memory:")
    _change_mid_session(conn)
    old = _trade("under-A-10am", day=CHANGE_DAY, hour=10)

    assert sp.evidence_cutoffs(
        conn, running_fingerprint_of={OD: FB},
        market_date=CHANGE_DAY + dt.timedelta(days=1),
    ) == {OD: CHANGE_DAY}, "B's run began on the change date, mid-session"

    # Probe S, read on the change date itself and on every later date.
    for as_of in (CHANGE_DAY, CHANGE_DAY + dt.timedelta(days=1),
                  CHANGE_DAY + dt.timedelta(days=10)):
        assert _trades_counted_for_b(conn, as_of=as_of, trade=old) == 0, (
            f"as of {as_of}: a trade opened under A on the change date "
            f"counted toward B")


def test_a_trade_opened_after_the_change_on_the_change_date_is_excluded_too():
    """The counter-case, decided conservatively: a trade opened under B on
    the change date is indistinguishable, at date granularity, from one
    opened under A that morning -- so it is excluded as well."""
    conn = sqlite3.connect(":memory:")
    _change_mid_session(conn)
    new = _trade("under-B-2pm", day=CHANGE_DAY, hour=14)

    assert _trades_counted_for_b(
        conn, as_of=CHANGE_DAY + dt.timedelta(days=1), trade=new) == 0


def test_a_trade_opened_the_day_after_the_change_counts():
    """The boundary excludes exactly the change date and nothing after it:
    B's first full session is B's evidence."""
    conn = sqlite3.connect(":memory:")
    _change_mid_session(conn)
    next_day = _trade("under-B-next-day", day=CHANGE_DAY + dt.timedelta(days=1),
                      hour=10)

    assert _trades_counted_for_b(
        conn, as_of=CHANGE_DAY + dt.timedelta(days=2), trade=next_day) == 1
