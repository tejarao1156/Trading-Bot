"""R17D-B: the session-end flatten did not know a release was coming.

The bot may now trade through the days before a Tesla deliveries or earnings
release (R17 for deliveries is intraday-only). It is flat at the bell every day,
so a position cannot be carried through a release -- but only if the flatten
actually completes. A slow or partial fill at 15:40 leaves the position open
into the night, and the release is the one night where that is the worst case.
So in the two calendar days before a release the flatten starts ten minutes
earlier (15:30 instead of 15:40). Everywhere else it is exactly today's 15:40.

The names say the mistake, not the fix.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.data.chain import ChainSnapshot
from tbot.data.events import ScheduledEvent
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    event_aware_rules,
    should_exit,
    too_late_to_open,
)
from tbot.risk.portfolio import Portfolio
from tests.test_engine import make_engine
from tests.test_risk_rules import quote

# The real schedule: Q3 2026 deliveries Fri 2 Oct 09:01 ET.
WED = dt.datetime(2026, 9, 30, 15, 35, tzinfo=ET)    # two days before
THU = dt.datetime(2026, 10, 1, 15, 35, tzinfo=ET)    # the day before
FRI = dt.datetime(2026, 10, 2, 15, 35, tzinfo=ET)    # the release day itself
EXPIRY = dt.date(2026, 10, 16)


def _decide(now, rules, expiry=EXPIRY):
    return should_exit(now=now, entry_price=1.20, mark=1.20,
                       opened_at=now - dt.timedelta(minutes=30),
                       expiry=expiry, theta=None, rules=rules)


def test_the_flatten_started_at_the_normal_time_on_the_day_before_a_release():
    """15:35 the day before the release held a position that 15:30 should have sold."""
    base = ExitRules()
    assert _decide(THU, base).reason is not ExitReason.SESSION_END, (
        "fixture error: 15:35 is before the normal 15:40 flatten")
    for day in (WED, THU):
        rules = event_aware_rules(day, base)
        decision = _decide(day, rules)
        assert decision.reason is ExitReason.SESSION_END, (day, decision)
        assert rules.close_before_end_min == 30.0
    # and the earlier start is exactly 15:30, not 15:25 or 15:35
    just_before = THU.replace(hour=15, minute=29)
    at = THU.replace(hour=15, minute=30)
    assert _decide(just_before, event_aware_rules(just_before, base)
                   ).reason is not ExitReason.SESSION_END
    assert _decide(at, event_aware_rules(at, base)
                   ).reason is ExitReason.SESSION_END


def test_the_flatten_lead_was_unchanged_when_no_release_was_near():
    """A day with no release within two days flattens at 15:40, as before."""
    base = ExitRules()
    quiet = (
        dt.datetime(2026, 9, 3, 15, 35, tzinfo=ET),     # a month from anything
        dt.datetime(2026, 9, 29, 15, 35, tzinfo=ET),    # three days before
        FRI,                                            # the release day itself
        dt.datetime(2026, 10, 5, 15, 35, tzinfo=ET),    # after it
    )
    for now in quiet:
        assert event_aware_rules(now, base) is base, now
        assert _decide(now, base).reason is not ExitReason.SESSION_END
    # and the normal start is still the normal start on those days
    at = dt.datetime(2026, 9, 3, 15, 40, tzinfo=ET)
    assert _decide(at, event_aware_rules(at, base)).reason is ExitReason.SESSION_END
    assert not too_late_to_open(quiet[0], event_aware_rules(quiet[0], base))


def test_the_earnings_release_got_the_same_lead_as_the_deliveries_one():
    """Earnings Wed 21 Oct 16:05: Mon 19 and Tue 20 are the two days before, and Wed 21 itself is
    the last session before an after-the-close report, so it gets the lead too (19 Oct 2026)."""
    base = ExitRules()
    for day in (19, 20, 21):
        now = dt.datetime(2026, 10, day, 15, 35, tzinfo=ET)
        assert event_aware_rules(now, base).close_before_end_min == 30.0, day
    for day in (16, 22):
        now = dt.datetime(2026, 10, day, 15, 35, tzinfo=ET)
        assert event_aware_rules(now, base) is base, day


def test_a_release_inside_or_before_the_session_got_the_report_day_lead():
    """Only a release at or after its own day's close is still ahead at the bell. A release at
    09:00 (before the open) or at 12:00 (inside the session) is already out when the flatten
    starts, so its own day keeps the normal lead."""
    base = ExitRules()
    day = dt.datetime(2026, 10, 21, 15, 35, tzinfo=ET)
    for hour in (9, 12):
        ev = ScheduledEvent("synthetic earnings", dt.datetime(2026, 10, 21, hour, 0, tzinfo=ET),
                            "earnings", source="test fixture", confirmed=True)
        assert event_aware_rules(day, base, [ev]) is base, hour
    after = ScheduledEvent("synthetic earnings", dt.datetime(2026, 10, 21, 16, 0, tzinfo=ET),
                           "earnings", source="test fixture", confirmed=True)
    assert event_aware_rules(day, base, [after]).close_before_end_min == 30.0


def test_the_lead_counted_trading_days_not_calendar_days_before_a_release():
    """The design says calendar days; a Monday release has no weekend lead.

    Release Mon 5 Oct: Fri 2 Oct is three calendar days before (Sat, Sun
    between), so it keeps the normal lead. Counting sessions instead would
    call Friday 'the day before' and Thursday 'two days before'. A Saturday
    release: Thu 1 and Fri 2 are two and one calendar days before.
    """
    base = ExitRules()
    monday = ScheduledEvent("synthetic deliveries",
                            dt.datetime(2026, 10, 5, 9, 1, tzinfo=ET),
                            "deliveries", source="test fixture")
    for day in (1, 2):
        now = dt.datetime(2026, 10, day, 15, 35, tzinfo=ET)
        assert event_aware_rules(now, base, schedule=[monday]) is base, day
    saturday = ScheduledEvent("synthetic deliveries",
                              dt.datetime(2026, 10, 3, 9, 1, tzinfo=ET),
                              "deliveries", source="test fixture")
    for month, day, expected in ((9, 30, False), (10, 1, True), (10, 2, True)):
        now = dt.datetime(2026, month, day, 15, 35, tzinfo=ET)
        got = event_aware_rules(now, base, schedule=[saturday])
        assert (got.close_before_end_min == 30.0) is expected, day


def test_the_lead_was_added_to_a_half_day_as_minutes_not_a_wall_clock_time():
    """Fri 27 Nov 2026 closes at 13:00; the earlier flatten is 12:30, not 15:30."""
    release = ScheduledEvent("synthetic deliveries",
                             dt.datetime(2026, 11, 28, 9, 1, tzinfo=ET),
                             "deliveries", source="test fixture")
    base = ExitRules()
    at = dt.datetime(2026, 11, 27, 12, 30, tzinfo=ET)
    before = dt.datetime(2026, 11, 27, 12, 29, tzinfo=ET)
    rules = event_aware_rules(at, base, schedule=[release])
    far = dt.date(2026, 12, 18)
    assert _decide(at, rules, far).reason is ExitReason.SESSION_END
    assert _decide(before, event_aware_rules(before, base, schedule=[release]),
                   far).reason is not ExitReason.SESSION_END


def test_a_non_release_event_moved_the_flatten():
    """Macro and product events keep today's flatten: only deliveries/earnings count."""
    macro = ScheduledEvent("synthetic CPI", dt.datetime(2026, 10, 2, 8, 30, tzinfo=ET),
                           "macro", source="test fixture")
    assert event_aware_rules(THU, ExitRules(), schedule=[macro]).close_before_end_min == 20.0


def test_the_switch_off_still_moved_the_flatten():
    """Requirement zero: with the extra lead set to 0 nothing differs from before."""
    off = ExitRules(pre_release_extra_flatten_min=0.0)
    for now in (WED, THU, FRI):
        assert event_aware_rules(now, off) is off
    assert ExitRules().close_before_end_min == 20.0, "the normal lead moved"


def test_a_naive_clock_chose_the_flatten_lead():
    """A naive clock is an error with the switch on AND with it off.

    With the switch off nothing downstream touches the clock, so only the
    explicit check raises; without it a naive clock would silently return the
    rules and a guessed zone could later choose the lead.
    """
    naive = dt.datetime(2026, 10, 1, 15, 35)
    with pytest.raises(ValueError):
        event_aware_rules(naive, ExitRules())
    with pytest.raises(ValueError):
        event_aware_rules(naive, ExitRules(pre_release_extra_flatten_min=0.0))


def test_the_event_aware_lead_reads_the_market_date_not_the_utc_date():
    """At 21:34 ET the UTC date is already tomorrow; the lead follows Eastern."""
    # Tue 29 Sep 21:34 ET is Wed 30 Sep in UTC: three days before the release
    # in Eastern, two in UTC. A UTC date would wrongly start the early flatten.
    tue = dt.datetime(2026, 9, 29, 21, 34, tzinfo=ET).astimezone(dt.UTC)
    assert tue.date() == dt.date(2026, 9, 30)
    assert event_aware_rules(tue, ExitRules()).close_before_end_min == 20.0


# ------------------------------------------------------------ the engine
@pytest.fixture()
def ladder():
    """Healthy as of the day under test, so only the flatten gate can refuse."""
    now = THU
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    for name in registry.sources:
        registry.get(name).record_success(
            now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(registry)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


def _position_engine(ladder, now):
    q = quote(occ_symbol="TSLA261016C00380000", expiry=EXPIRY,
              bid=1.18, ask=1.22, theta=-0.01)
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.20, fees=0.04,
             filled_at=now - dt.timedelta(minutes=30), spread_at_fill=0.04),
        fill_key=f"k-{now:%m%d%H%M}")
    snap = ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now,
                         spot=353.0, quotes=[q])
    eng = make_engine(ladder, snap, dry_run=True, portfolio=pf,
                      exit_rules=ExitRules(), propose=lambda *_: [])
    return eng, snap, q


def test_the_engine_flattened_at_the_normal_time_on_the_day_before_a_release(ladder):
    """The call path, not the function: the engine must hand the earlier lead to the exit."""
    eng, snap, q = _position_engine(ladder, THU)
    lines = eng._run_exits(THU, marks={q.occ_symbol: 1.20}, snapshot=snap)
    assert lines and str(ExitReason.SESSION_END) in lines[0], lines


def test_the_engine_sold_at_1535_on_a_quiet_day_though_the_normal_flatten_is_1540(ladder):
    """No release near: 15:35 is before the normal 15:40 flatten, so no SESSION_END."""
    day = dt.datetime(2026, 9, 3, 15, 35, tzinfo=ET)
    eng, snap, q = _position_engine(ladder, day)
    q2 = quote(occ_symbol=q.occ_symbol, expiry=EXPIRY, bid=1.18, ask=1.22, theta=-0.01)
    snap = ChainSnapshot(source="cboe", snapshot_ts=day, ingest_ts=day,
                         spot=353.0, quotes=[q2])
    lines = eng._run_exits(day, marks={q.occ_symbol: 1.20}, snapshot=snap)
    assert not any(str(ExitReason.SESSION_END) in ln for ln in lines), lines


def test_the_engine_opened_inside_the_earlier_flatten_window(ladder, snapshot):
    """Entry side: a position opened at 15:35 would be sold at the next tick."""
    calls: list = []

    def propose(*_a):
        calls.append(1)
        return []

    eng = make_engine(ladder, snapshot, dry_run=True, propose=propose)
    result = eng.tick(THU)
    assert not calls, "the proposer ran inside the earlier flatten window"
    assert any("inside the session-end flatten window" in e for e in result.errors), \
        result.errors


def test_a_failing_release_calendar_stopped_the_exit_stage(ladder, monkeypatch):
    """A cycle never raises: if the event-aware lookup breaks, today's lead applies."""
    import tbot.engine as engine_mod

    def boom(*_a, **_k):
        raise RuntimeError("calendar exploded")

    monkeypatch.setattr(engine_mod, "event_aware_rules", boom)
    day = dt.datetime(2026, 10, 1, 15, 45, tzinfo=ET)   # after both starts
    eng, snap, q = _position_engine(ladder, day)
    lines = eng._run_exits(day, marks={q.occ_symbol: 1.20}, snapshot=snap)
    assert lines and str(ExitReason.SESSION_END) in lines[0], lines
    # and 15:35 falls back to the normal lead (HOLD), not an exception
    eng2, snap2, q2 = _position_engine(ladder, THU)
    assert not any(str(ExitReason.SESSION_END) in ln for ln in
                   eng2._run_exits(THU, marks={q2.occ_symbol: 1.20}, snapshot=snap2))


def test_the_helper_is_called_by_the_engine(ladder, snapshot, monkeypatch):
    """A component that is built, tested and never called is not a feature.

    Spies on the helper the engine module uses and drives both real sites: the
    exit stage and the entry gate in tick(). Each must reach it with the cycle's
    clock and the engine's own rules.
    """
    import tbot.engine as engine_mod

    seen: list = []
    real = engine_mod.event_aware_rules

    def spy(now, rules, *a, **k):
        seen.append((now, rules))
        return real(now, rules, *a, **k)

    monkeypatch.setattr(engine_mod, "event_aware_rules", spy)
    eng, snap, q = _position_engine(ladder, THU)
    eng._run_exits(THU, marks={q.occ_symbol: 1.20}, snapshot=snap)
    assert seen and seen[-1] == (THU, eng.exit_rules), "exit stage never asked"
    seen.clear()
    eng2 = make_engine(ladder, snapshot, dry_run=True, propose=lambda *_: [])
    eng2.tick(THU)
    assert any(n == THU for n, _ in seen), "entry gate never asked"


def test_the_lead_changed_the_verdicts_of_minutes_on_already_traded_dates():
    """Every minute of the sessions 14-29 Sep 2026 (the dates the ledger has fills on).

    This sweeps the clock over those dates with synthetic positions; it does not
    read recorded fills. For each minute the exit verdict and the entry gate under
    the event-aware rules equal those under the plain rules, so no already-traded
    date's behaviour moves. A separate read-only check of the 87 recorded fills
    found no differing verdict (reported, not part of this suite). The first date
    the lead differs is Wed 30 Sep, which has no fills.
    """
    from tbot.market_calendar import session_for

    days = [dt.date(2026, 9, d) for d in (14, 15, 16, 17, 18, 21, 22, 23, 24, 25, 28, 29)]
    base = ExitRules()
    checked = 0
    for day in days:
        session = session_for(day)
        if session is None:
            continue
        t = session.open
        while t <= session.close:
            aware = event_aware_rules(t, base)
            assert aware is base, t
            assert (_decide(t, base).reason is _decide(t, aware).reason), t
            assert too_late_to_open(t, base) == too_late_to_open(t, aware), t
            checked += 1
            t += dt.timedelta(minutes=1)
    assert checked > 4000
    # and the first day that does differ is the Wednesday before the release
    assert event_aware_rules(dt.datetime(2026, 9, 30, 10, 0, tzinfo=ET),
                             base).close_before_end_min == 30.0
