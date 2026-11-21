"""DEF-2 review finding (MAJOR): ``deliveries_coverage`` and
``macro_schedule_coverage`` closed the review findings only for a developer
who happens to run the test suite. Neither function had a caller anywhere
under ``src/tbot`` -- the operational blind spot the findings describe
("nothing notices when the calendar runs out") was unchanged for the actual
running bot, because nothing in this environment runs pytest on a schedule
(no CI workflow file, no crontab; the two launchd jobs present do not invoke
it). ``earnings_coverage`` closed the same blind spot for its half of the
calendar only because ``r17_no_premium_across_earnings`` calls it every
cycle and the refusal is recorded and served back through ``/api/refusals``
-- a real caller, not a test-only wall-clock alarm.

``Engine.tick`` now asks both functions every cycle, open or shut, the same
place the kill switch, the drawdown halt and the consecutive-loss halt are
already read and recorded, and appends what they say to
``CycleResult.errors``. That list already has a reader with nothing further
to wire: ``/api/cycles`` serves ``c.errors`` back (split from routine notes)
on every request, so the alarm reaches an operator through the running
dashboard process the moment the running trading process records it -- not
only from a test nothing schedules.

This is detection only, exactly as ``deliveries_coverage``'s and
``macro_schedule_coverage``'s own docstrings promise, and exactly as R17's
spanning refusal staying earnings-only already required
(``test_deliveries_calendar_running_out_does_not_change_what_r17_refuses``,
``test_macro_schedule_running_out_does_not_change_what_r17_refuses``).
Requirement zero applies here too: a guard that could refuse a legitimate
trade must be proven not to, in both directions --
``test_the_calendar_alarm_does_not_change_what_the_cycle_does`` is that
proof for this wiring specifically, on top of the proof the two functions
already carry for themselves.
"""
import datetime as dt

import pytest

import tbot.engine as engine_module
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.events import MACRO_SCHEDULE, TSLA_SCHEDULE, EarningsCoverage, macro_family
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)


def _deliveries_runs_out_at() -> dt.datetime:
    """Mirrors the helper in
    ``test_deliveries_calendar_running_out_had_no_coverage_check.py``: the
    real ``TSLA_SCHEDULE``'s first unconfirmed deliveries date, or the last
    entry if every one happens to be confirmed."""
    deliveries = sorted((e for e in TSLA_SCHEDULE if e.kind == "deliveries"),
                        key=lambda e: e.when)
    assert deliveries, "the calendar holds no deliveries entry at all"
    for event in deliveries:
        if not event.confirmed:
            return event.when
    return deliveries[-1].when


def _macro_runs_out_at() -> dt.datetime:
    """When the macro calendar FIRST has a family with nothing ahead (the alarm judges each of
    FOMC, CPI and the jobs report on its own). `max(e.when ...)` is the last family's end,
    long after the others were stale, so it proved nothing about any one family."""
    last_of: dict[str, dt.datetime] = {}
    for e in MACRO_SCHEDULE:
        family = macro_family(e)
        last_of[family] = max(e.when, last_of.get(family, e.when))
    return min(last_of.values())


def _fresh_ladder(now: dt.datetime) -> CapabilityLadder:
    """A ladder whose sources were last heard from at ``now``, not at some
    fixed fixture time -- so a tick run months away from ``OPEN`` is not
    confounded by every source reading DEAD from old age, which would drop
    the level and hide whatever this test is actually checking."""
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for n in r.sources:
        r.get(n).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(r)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


@pytest.fixture()
def registry():
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("news", expected_gap_s=1080)
    for n in r.sources:
        r.get(n).record_success(OPEN.astimezone(dt.UTC), content_ts=OPEN.astimezone(dt.UTC))
    return r


@pytest.fixture()
def ladder(registry):
    lad = CapabilityLadder(registry)
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    return lad


def make_engine(ladder, snapshot, *, propose=None, dry_run=True, **kw):
    def default_propose(snap, clusters, result):
        q = quote(bid=1.39, ask=1.41, last=1.40)
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
        )]

    defaults = dict(
        ladder=ladder,
        portfolio=Portfolio(starting_cash=2000.0),
        broker=SimulatedBroker(clock=OPEN),
        config=load_config(env={}),
        fetch_news=lambda now: [],
        fetch_chain=lambda now: snapshot,
        propose=propose or default_propose,
        dry_run=dry_run,
    )
    defaults.update(kw)
    return Engine(**defaults)


# ------------------------------------------------- real calendar, real cycle
def test_the_real_macro_calendar_running_out_reaches_a_live_cycle(snapshot):
    """Not a mock: the real ``MACRO_SCHEDULE``, ticked one day past its own
    last entry, must show up on the cycle the live process actually runs.
    Before ``Engine.tick`` called ``macro_schedule_coverage``, this could
    only be observed by running the test file that exercises the function
    directly -- which is exactly the finding this test closes."""
    after = _macro_runs_out_at() + dt.timedelta(days=1)
    eng = make_engine(_fresh_ladder(after), snapshot,
                      propose=lambda *a, **k: [])
    result = eng.tick(after)
    assert any(e.startswith("macro calendar:") for e in result.errors), (
        f"MACRO_SCHEDULE's real last entry is behind {after:%Y-%m-%d} and "
        f"the running cycle recorded nothing -- errors were {result.errors}")


def test_the_real_deliveries_calendar_running_out_reaches_a_live_cycle(snapshot):
    """Same proof, the other half of ``TSLA_SCHEDULE`` (BLIND-RUN-DEFERRED
    survivor 18): a real, unconfirmed deliveries date passing must reach the
    cycle the bot actually runs, not only a test file nothing schedules."""
    after = _deliveries_runs_out_at() + dt.timedelta(seconds=1)
    eng = make_engine(_fresh_ladder(after), snapshot,
                      propose=lambda *a, **k: [])
    result = eng.tick(after)
    assert any(e.startswith("deliveries calendar:") for e in result.errors), (
        f"the deliveries calendar's real trusted date is behind "
        f"{after:%Y-%m-%d} and the running cycle recorded nothing -- "
        f"errors were {result.errors}")


# ------------------------------------------------------------------- N2
def test_the_calendar_alarm_does_not_masquerade_as_no_candidate(snapshot):
    """DEF-2, round 2, N2: a calendar that has stopped covering the present
    is a different problem from an ordinary quiet cycle, and must not be
    filed the same way.

    ``_record_refusals`` (app.py) files every ``CycleResult.errors`` entry
    through ``_refusal_code``, which falls through to ``NO_CANDIDATE`` --
    "the cycle produced nothing worth buying" -- for anything it does not
    recognise by a distinct prefix. Before round 2 the calendar lines
    (``"deliveries calendar: ..."``, ``"macro calendar: ..."``) carried no
    such prefix, so a stale hand-written list and an ordinary quiet session
    would land in the same bucket, exactly the ambiguity this repository has
    already split ``VENUE_HALT``, ``EXIT_BLOCKED`` and others out of
    ``NO_CANDIDATE`` to avoid.

    ``app.py`` belongs to another group and is untouched here (mapping the
    prefix to its own ``CALENDAR_STALE`` code is recorded as a follow-up in
    the commit message); this proves the prefix a future ``_refusal_code``
    branch there needs is actually present in what the running cycle
    records, on the real calendar, through the real call path -- not only
    on a synthetic ``EarningsCoverage`` in a unit test.
    """
    after = _deliveries_runs_out_at() + dt.timedelta(seconds=1)
    eng = make_engine(_fresh_ladder(after), snapshot,
                      propose=lambda *a, **k: [])
    result = eng.tick(after)
    stale = [e for e in result.errors if e.startswith("deliveries calendar:")]
    assert stale, f"expected a deliveries calendar alarm -- errors were {result.errors}"
    assert "CALENDAR_STALE:" in stale[0], (
        f"the calendar alarm's detail carries no distinct marker, so a "
        f"future app.py branch could not tell it apart from an ordinary "
        f"NO_CANDIDATE cycle: {stale[0]!r}")


def test_a_calendar_that_still_covers_the_present_records_no_alarm(
        ladder, snapshot):
    """The other direction of the same regression, against the real
    calendars: a cycle run while both still cover the present (as they do
    at ``OPEN``, 2026-09-03) must not manufacture a phantom alarm."""
    eng = make_engine(ladder, snapshot)
    result = eng.tick(OPEN)
    alarms = [e for e in result.errors
             if e.startswith("deliveries calendar:") or
                e.startswith("macro calendar:")]
    assert not alarms, (
        f"OPEN ({OPEN}) is covered by both calendars -- the alarm fired "
        f"anyway: {alarms}")


# --------------------------------------------------------- requirement zero
def test_the_calendar_alarm_does_not_change_what_the_cycle_does(
        ladder, snapshot, monkeypatch):
    """A guard that could refuse a legitimate trade must be proven not to,
    in both directions. Forcing both coverage functions to report
    "not covered" -- with everything else about the cycle held fixed at
    ``OPEN``, so R17's own earnings-coverage and blackout-window checks are
    untouched -- must change nothing but ``errors``: same capability level,
    same number of orders out of the same candidate. If the alarm ever grew
    a second effect this comparison is where it would show up.
    """
    not_covered = EarningsCoverage(None, "forced not-covered for this test")

    baseline = make_engine(ladder, snapshot, dry_run=False)
    before = baseline.tick(OPEN)

    monkeypatch.setattr(engine_module, "deliveries_coverage",
                        lambda now: not_covered)
    monkeypatch.setattr(engine_module, "macro_schedule_coverage",
                        lambda now: not_covered)
    alarmed = make_engine(ladder, snapshot, dry_run=False)
    after = alarmed.tick(OPEN)

    assert any(e.startswith("deliveries calendar:") for e in after.errors)
    assert any(e.startswith("macro calendar:") for e in after.errors)
    assert after.level == before.level, (
        "the calendar alarm changed the capability level -- it must be "
        "observational only")
    assert len(after.orders) == len(before.orders) == 1, (
        f"the calendar alarm changed how many orders the identical "
        f"candidate produced: forced-not-covered={len(after.orders)} "
        f"baseline={len(before.orders)}")
