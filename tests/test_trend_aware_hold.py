"""Selling on a stopwatch, versus selling when the market says to.

The operator's instruction, 2026-09-17: "intelligently decide instead of having
2hrs hard limit look at trend and market to see when it can sell."

The danger in granting a position more time is that it is exactly the wrong
thing to do in every case where the extension is granted for a bad reason -- a
dead feed, an empty trail after a restart, a two-tick window, a position moving
against itself. So most of these tests are about when the extension must *not*
be given, and the two that matter most are
``test_the_extension_can_never_outrank_a_stop`` and
``test_an_unknown_trend_never_buys_more_time``.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    should_exit,
    trend_favours,
)

ET = dt.timezone(dt.timedelta(hours=-4))
OPENED = dt.datetime(2026, 9, 17, 10, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 21)
CALL = "TSLA260921C00382500"
PUT = "TSLA260921P00347500"


# A published theta, deliberately. With `theta=None` the decay guard charges
# the measured worst case of 119% a day, which on a $1.00 contract reaches the
# 20% budget at 1.09 trading hours -- so THETA fires and the 2h clock under test
# is never reached at all. Five cents a day keeps decay out of the way so these
# tests measure the thing they are named after. (The live path solves its own
# greeks, so a real position does carry a theta here.)
THETA = -0.05


def _exit(*, held_h: float, mark: float, entry: float = 1.00,
          occ: str = CALL, trend: float | None = None,
          rules: ExitRules | None = None, theta: float | None = THETA):
    return should_exit(
        now=OPENED + dt.timedelta(hours=held_h),
        entry_price=entry, mark=mark, sellable=mark, theta=theta,
        opened_at=OPENED, expiry=EXPIRY,
        occ_symbol=occ, trend=trend, rules=rules or ExitRules())


# --------------------------------------------------------- the trend test
def test_a_call_needs_the_underlying_up_and_a_put_needs_it_down():
    assert trend_favours(CALL, +0.004, min_move=0.002) is True
    assert trend_favours(CALL, -0.004, min_move=0.002) is False
    assert trend_favours(PUT, -0.004, min_move=0.002) is True
    assert trend_favours(PUT, +0.004, min_move=0.002) is False


def test_a_move_smaller_than_the_threshold_is_noise():
    """Extending a hold on a tick is how a time limit becomes decorative."""
    assert trend_favours(CALL, +0.0005, min_move=0.002) is False
    assert trend_favours(CALL, +0.002, min_move=0.002) is True


def test_an_unreadable_trend_is_not_favourable():
    """Unknown is not zero, and it is not yes either.

    Reading None as permission would extend every hold during exactly the
    conditions -- a dead feed, a restart -- in which a position should be
    getting less rope, not more.
    """
    assert trend_favours(CALL, None, min_move=0.002) is False
    assert trend_favours(CALL, float("nan"), min_move=0.002) is False
    assert trend_favours("", +0.5, min_move=0.002) is False
    assert trend_favours("NOTANOCCSYMBOL", +0.5, min_move=0.002) is False


# ------------------------------------------------------------ the extension
def test_a_working_position_outlives_the_two_hour_limit():
    """The whole point: a call still being carried up is not sold on a clock."""
    d = _exit(held_h=2.1, mark=1.10, trend=+0.005)
    assert d.reason is ExitReason.HOLD
    assert "moving this position's way" in d.detail


def test_the_same_position_is_sold_the_moment_the_trend_turns():
    """The extension is re-earned every cycle, never granted once."""
    d = _exit(held_h=2.1, mark=1.10, trend=-0.005)
    assert d.reason is ExitReason.TIME


def test_an_unknown_trend_never_buys_more_time():
    """A restart empties the trail; the fallback must be the SHORTER hold.

    This is the degraded mode of the whole feature, and it has to fail toward
    selling. A feature that lengthens holds and whose failure mode is a longer
    hold is not a safe feature.
    """
    assert _exit(held_h=2.1, mark=1.10, trend=None).reason is ExitReason.TIME


def test_the_hold_can_never_pass_the_ceiling():
    """However good the trend looks, the ceiling is the end of it.

    Held inside the session on purpose. An earlier draft tested this at 6.5
    hours from a 10:00 open, which is 16:30 -- past the close -- so SESSION_END
    fired and the ceiling was never what stopped it. That was the bug the
    ceiling's own docstring now records: at 6.0 it could not bind at all.
    """
    # +10%: short of the target, clear of the stop, so the ceiling is the
    # only rule left that can fire.
    d = _exit(held_h=4.5, mark=1.10, trend=+0.05)   # 14:30 ET, in session
    assert d.reason is ExitReason.TIME


def test_the_extension_is_re_earned_every_cycle_up_to_the_ceiling():
    """Every cycle the trend favours the position it holds; the ceiling ends it.

    This test used to be called ``..._granted_in_steps_not_all_at_once`` and
    asserted HOLD at 2.1h and 3.5h, which a step formula and an all-at-once
    grant answer identically, so it could not tell the documented control from
    its absence. The step never existed (see
    ``test_the_hold_detail_does_not_promise_a_step_that_never_binds``). What
    does exist is asserted here, at the edges where it could be wrong: a
    favourable reading holds anywhere below the ceiling, the ceiling itself
    sells, and an unfavourable reading sells at any point past the limit.
    """
    rules = ExitRules(max_hold_hours_ceiling=4.0)
    for held in (2.01, 2.6, 3.5, 3.95):
        assert _exit(held_h=held, mark=1.1, trend=+0.01,
                     rules=rules).reason is ExitReason.HOLD, held
    assert _exit(held_h=4.0, mark=1.1, trend=+0.01,
                 rules=rules).reason is ExitReason.TIME
    for held in (2.01, 3.5):
        assert _exit(held_h=held, mark=1.1, trend=-0.01,
                     rules=rules).reason is ExitReason.TIME, held
    # A ceiling at the limit is how the extension is switched off.
    assert _exit(held_h=2.01, mark=1.1, trend=+0.01,
                 rules=ExitRules(max_hold_hours_ceiling=2.0)).reason \
        is ExitReason.TIME


def test_the_hold_detail_does_not_promise_a_step_that_never_binds():
    """The documented step control did not exist, and the detail said it did.

    ``allowance = M + e*(1 + floor((h - M)/e))`` is greater than ``h`` for every
    ``h >= M``, because ``floor(x) > x - 1``. So ``held_h < allowance`` reduced
    to ``held_h < max_hold_hours_ceiling``, and ``hold_extension_hours`` changed
    nothing but the printed text: a call held 2.01h on one favourable reading
    was told "extended to 2.5h", the same call at 3.5h "extended to 4.0h",
    while the only bound that ever applied was the ceiling. A step cannot bind
    while the extension is re-earned every cycle -- a step could only refuse a
    hold the trend grants, which is the opposite of re-earning -- so the honest
    fix is to say what the rule is, not to invent state to make the prose true.

    The operator reads this detail on the dashboard (the ``held on trend``
    tooltip), so it must name the bound that actually applies.
    """
    import dataclasses

    names = {f.name for f in dataclasses.fields(ExitRules)}
    assert "hold_extension_hours" not in names, (
        "a rule field that changes only the printed detail is a control that "
        "does not exist")

    d = _exit(held_h=2.01, mark=1.1, trend=+0.01)
    assert d.reason is ExitReason.HOLD
    assert "extended to" not in d.detail, d.detail
    assert "4.0h ceiling" in d.detail, d.detail


# ------------------------------------------------- it outranks nothing
def test_the_extension_can_never_outrank_a_stop():
    """A favourable trend must not keep a position through its stop.

    The stop is checked before the time limit, so this is really a test that
    the new branch was added *below* the guards and not above them -- which is
    the one edit that would have made this a money bug rather than a feature.
    """
    d = _exit(held_h=2.1, mark=0.40, trend=+0.05)     # -60% against a 50% stop
    assert d.reason is ExitReason.STOP


def test_the_extension_can_never_outrank_a_target():
    d = _exit(held_h=2.1, mark=1.60, trend=+0.05)     # +60% against a 50% target
    assert d.reason is ExitReason.TARGET


def test_the_extension_can_never_outrank_the_session_end_flatten():
    """Nothing is carried overnight because a trend looked good at 15:45."""
    late = dt.datetime(2026, 9, 17, 15, 50, tzinfo=ET)
    d = should_exit(now=late, entry_price=1.0, mark=1.1, sellable=1.1,
                    opened_at=dt.datetime(2026, 9, 17, 13, 0, tzinfo=ET),
                    expiry=EXPIRY, occ_symbol=CALL, trend=+0.05)
    assert d.reason is ExitReason.SESSION_END


def test_behaviour_is_unchanged_when_no_trend_is_supplied():
    """Every existing caller passes no trend and must be unaffected."""
    d = should_exit(now=OPENED + dt.timedelta(hours=2.1), entry_price=1.0,
                    mark=1.1, sellable=1.1, opened_at=OPENED, expiry=EXPIRY,
                    theta=THETA)
    assert d.reason is ExitReason.TIME


# ------------------------------------------------------------- the wiring
def test_both_call_sites_measure_a_trend_and_hand_it_to_the_exit():
    """A component that is built, tested and never called is not a feature.

    Both halves, in both places. The engine and the Strategy Lab each feed a
    trail and each pass its trend, because a lab that graded a different exit
    rule than the desk trades would make the one comparison the funding decision
    rests on incomparable -- which is what
    ``test_the_lab_and_the_desk_close_on_the_same_predicate`` already caught
    once for this exact change.
    """
    import inspect
    import pathlib as _pl

    import tbot.engine as eng
    import tbot.shadow_learning.research.lab as lab

    eng_src = _pl.Path(eng.__file__).read_text()
    assert "trend=self.spot_trail.trend(now)" in eng_src, (
        "the engine computes a trend nobody passes to should_exit")
    assert "self.spot_trail.note(snapshot.spot, now)" in eng_src, (
        "nothing feeds the engine's trail, so the trend is always None")

    lab_src = _pl.Path(lab.__file__).read_text()
    assert "trend=self.spot_trail.trend(at)" in lab_src, (
        "the lab closes on a different predicate than the desk")
    assert "self.spot_trail.note(" in lab_src, (
        "nothing feeds the lab's trail, so its trend is always None")

    assert "trend" in inspect.signature(eng.should_exit).parameters


def test_one_trail_class_serves_both_so_there_is_no_copy_to_drift():
    from tbot.engine import Engine
    from tbot.risk.exits import SpotTrail
    from tbot.shadow_learning.research.lab import StrategyLab

    for cls in (Engine, StrategyLab):
        field = cls.__dataclass_fields__["spot_trail"]
        assert field.default_factory is SpotTrail, (
            f"{cls.__name__} holds its own trail rather than the shared one")


def test_the_trail_refuses_to_invent_a_direction():
    """Empty, thin and zeroed trails all answer None rather than a number."""
    from tbot.risk.exits import SpotTrail

    now = dt.datetime(2026, 9, 17, 12, 0, tzinfo=ET)
    trail = SpotTrail()
    assert trail.trend(now) is None, "an empty trail has no direction"

    trail._points = [(now - dt.timedelta(minutes=5), 100.0),
                     (now - dt.timedelta(minutes=1), 101.0)]
    assert trail.trend(now) is None, "two points are a line through noise"

    trail._points = [(now - dt.timedelta(minutes=m), 100.0 + m)
                     for m in (9, 6, 3, 1)]
    got = trail.trend(now)
    assert got is not None
    assert got == pytest.approx((101.0 - 109.0) / 109.0)   # falling


def test_readings_outside_the_window_do_not_count():
    """A trend must describe the market being held into, not this morning's."""
    from tbot.risk.exits import SpotTrail

    now = dt.datetime(2026, 9, 17, 12, 0, tzinfo=ET)
    trail = SpotTrail()
    trail._points = [(now - dt.timedelta(minutes=m), px)
                     for m, px in ((60, 50.0), (9, 100.0), (6, 101.0),
                                   (1, 102.0))]
    assert trail.trend(now) == pytest.approx((102.0 - 100.0) / 100.0), (
        "the hour-old reading was counted inside a 15-minute window")


def _rising_trail(base: dt.datetime):
    """The audit's probe: nine readings a minute apart, +0.2% each, then none."""
    from tbot.risk.exits import SpotTrail

    trail = SpotTrail()
    for i in range(9):
        trail.note(100.0 * (1 + 0.002 * i), base + dt.timedelta(minutes=50 + i))
    return trail, base + dt.timedelta(minutes=58)


def test_a_trail_nobody_fed_this_cycle_does_not_extend_a_hold():
    """A chain outage kept voting for the hold on readings up to 13 minutes old.

    The trail is noted only when a chain is actually fetched
    (``engine.py``: ``snapshot is not None and fetched_chain``), and in session
    a fetch is attempted every cycle, so a trail that has gone quiet means the
    fetch failed. ``trend`` checked only that three readings fell inside the
    15-minute window and never how old the newest was. Reproduced from the
    audit's probe: nine readings one a minute from +50 to +58, rising 0.2%
    each, then nothing -- ``trend`` still answered a move at +65 and +68, and
    only at +72 did it return ``None``. A call held 2.01h on that answer got
    HOLD "the underlying is still moving this position's way", where the same
    inputs with no trend give TIME.

    That contradicts this class's own degraded-mode claim: the fallback of a
    feature that lengthens holds must be the shorter hold.
    """
    trail, last = _rising_trail(dt.datetime(2026, 9, 17, 11, 0, tzinfo=ET))
    assert trail.trend(last) is not None, "a fed trail has a direction"

    for late_min in (3, 5, 7, 10, 13):
        now = last + dt.timedelta(minutes=late_min)
        assert trail.trend(now) is None, (
            f"a trail last fed {late_min} min ago still reported a trend")

    # End to end: the same position, on the outage cycle, sells on the clock.
    now = last + dt.timedelta(minutes=7)
    d = should_exit(now=now, entry_price=1.0, mark=1.1, sellable=1.1,
                    theta=THETA, opened_at=now - dt.timedelta(hours=2.01),
                    expiry=EXPIRY, occ_symbol=CALL, trend=trail.trend(now))
    assert d.reason is ExitReason.TIME, d.detail


def test_one_missed_fetch_does_not_cost_a_working_position_its_hold():
    """The other direction: the staleness guard must not sell on one blip.

    The engine notes and reads the trail on the same ``now``, so on every cycle
    whose fetch succeeded the newest reading is zero seconds old. One failed
    fetch leaves it one cycle old plus that cycle's overrun. Selling a position
    the trend still favours because a single request timed out would pay a
    round trip of spread on a transient; a second consecutive miss is an outage.
    """
    trail, last = _rising_trail(dt.datetime(2026, 9, 17, 11, 0, tzinfo=ET))
    fresh = trail.trend(last)
    for late_s in (0, 60, 90, 120):
        got = trail.trend(last + dt.timedelta(seconds=late_s))
        assert got == pytest.approx(fresh), (
            f"one missed cycle ({late_s}s) dropped a trend the window supports")

    now = last + dt.timedelta(seconds=90)
    d = should_exit(now=now, entry_price=1.0, mark=1.1, sellable=1.1,
                    theta=THETA, opened_at=now - dt.timedelta(hours=2.01),
                    expiry=EXPIRY, occ_symbol=CALL, trend=trail.trend(now))
    assert d.reason is ExitReason.HOLD, d.detail


def test_a_nonsense_spot_is_never_recorded():
    from tbot.risk.exits import SpotTrail

    now = dt.datetime(2026, 9, 17, 12, 0, tzinfo=ET)
    trail = SpotTrail()
    for bad in (None, 0.0, -1.0, float("nan"), "not a price"):
        trail.note(bad, now)
    assert trail._points == []


# ----------------------------------------------------- visible on the page
def test_a_trend_extended_hold_is_explained_on_the_dashboard():
    """`hours_held` can now exceed `max_hold_hours` legitimately.

    A reader seeing 3.1 against a 2.0 limit with nothing to explain it would
    reasonably conclude the exit was stuck, which is the opposite of what
    happened. The reason travels from the engine, through the cycle, onto the
    page -- writer, carrier and reader all asserted, because every one of the
    five defects the "built and never called" rule is named after had a working
    component at one end and nobody at the other.
    """
    import pathlib as _pl

    import tbot.app as app_mod
    import tbot.web.api as api_mod
    from tests.test_the_hold_reason_write_was_guarded_only_by_a_grep import (
        NOW,
        OCC,
        _book,
        _engine,
        _quote,
        _rising_trail,
        _snapshot,
    )

    # The writer, run rather than grepped. The substring
    # "self.last_exit_look[pos.occ_symbol]" also occurs in both VENUE MISMATCH
    # writes, so a grep for it passed with the per-decision write deleted.
    # Driving the exit stage on a trend-extended hold and reading what it wrote
    # cannot.
    snap = _snapshot(_quote(bid=1.08, ask=1.12))
    eng = _engine(_book(), snap, mark=1.10)
    _rising_trail(eng, up=True)
    assert eng._run_exits(NOW, marks={OCC: 1.10}, snapshot=snap) == []
    look = eng.last_exit_look.get(OCC)
    assert look is not None and look[0] == "hold", (
        "the engine never records the exit decision it just made")

    app_src = _pl.Path(app_mod.__file__).read_text()
    assert "self.dashboard.exit_looks = dict(self.engine.last_exit_look)" in app_src, (
        "the cycle never hands the exit reasons to the dashboard")

    api_src = _pl.Path(api_mod.__file__).read_text()
    assert '"exit_reason"' in api_src and '"exit_detail"' in api_src, (
        "/api/positions does not serve the reason")

    page = (_pl.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "exit_reason" in page and "held on trend" in page, (
        "the page serves the reason to nobody")


def test_the_dashboard_is_handed_data_and_never_the_engine():
    """The dashboard is read-only, and that is enforced rather than promised.

    Handing it the engine so it could read `last_exit_look` would also hand it
    everything else the engine can do -- a second path to trading that bypasses
    the risk rules. It gets a copy of the dict instead.
    """
    from tbot.web.api import DashboardState

    assert "exit_looks" in DashboardState.__dataclass_fields__
    assert "engine" not in DashboardState.__dataclass_fields__, (
        "the dashboard now holds the engine itself")
