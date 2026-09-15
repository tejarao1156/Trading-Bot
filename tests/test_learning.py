"""Reflection: deferred, point-in-time gated, and honest about sample size."""
import datetime as dt

import pytest

from tbot.learning.reflection import (
    Outcome,
    PendingDecision,
    ReflectionLog,
)

T0 = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)


def decision(did="d1", *, made=T0, hold_hours=4, level="L4",
             direction="up", event="DELIVERIES") -> PendingDecision:
    return PendingDecision(
        decision_id=did, made_at=made, direction=direction, confidence=0.8,
        event_class=event, sources=("sec_edgar",), occ_symbol="TSLA260918C00380000",
        capability_level=level, resolve_after=made + dt.timedelta(hours=hold_hours),
    )


def outcome(pnl=100.0, friction=15.0, fees=0.1) -> Outcome:
    return Outcome(realised_pnl=pnl, friction=friction, fees=fees, holding_s=3600)


@pytest.fixture()
def log():
    return ReflectionLog()


# ------------------------------------------------------------------ deferred
def test_storing_a_decision_costs_nothing(log):
    """No model call is made to record an intention."""
    assert log.store(decision())
    assert log.resolved == []


def test_storing_is_idempotent(log):
    assert log.store(decision())
    assert not log.store(decision())
    assert len(log.pending) == 1


def test_a_decision_cannot_be_resolved_early(log):
    """Judging a trade early is how a lucky first hour becomes a lesson."""
    log.store(decision(hold_hours=4))
    assert log.resolve("d1", outcome(), T0 + dt.timedelta(hours=1)) is None
    assert "d1" in log.pending, "it must stay pending, not vanish"


def test_a_decision_resolves_once_the_window_has_elapsed(log):
    log.store(decision(hold_hours=4))
    r = log.resolve("d1", outcome(), T0 + dt.timedelta(hours=5))
    assert r is not None
    assert "d1" not in log.pending


def test_resolvable_lists_only_matured_decisions(log):
    log.store(decision("early", hold_hours=1))
    log.store(decision("late", hold_hours=10))
    ready = log.resolvable(T0 + dt.timedelta(hours=2))
    assert [d.decision_id for d in ready] == ["early"]


def test_resolving_an_unknown_decision_returns_none(log):
    assert log.resolve("nope", outcome(), T0) is None


# ------------------------------------------------------------------ outcome
def test_direction_and_profit_are_judged_separately():
    """A correct call that lost to friction is a different lesson."""
    o = Outcome(realised_pnl=-5.0, friction=20.0, fees=0.1, holding_s=60)
    assert o.realised_pnl < 0
    assert o.was_right_directionally, "gross was positive"


def test_cost_share_shows_where_the_move_went():
    o = Outcome(realised_pnl=10.0, friction=30.0, fees=0.1, holding_s=60)
    assert o.cost_share > 0.7


def test_the_written_lesson_is_measurement_not_opinion(log):
    log.store(decision())
    r = log.resolve("d1", outcome(pnl=-5.0, friction=20.0),
                    T0 + dt.timedelta(hours=5))
    assert "directionally right" in r.lesson
    assert "$-5" in r.lesson


# -------------------------------------------------------------- impairment
def test_a_trade_made_while_degraded_is_excluded_from_learning(log):
    """An outage must never be mistaken for a market condition."""
    log.store(decision(level="L2"))
    r = log.resolve("d1", outcome(), T0 + dt.timedelta(hours=5))
    assert r.impaired
    assert not r.usable_for_learning


def test_a_trade_at_reduced_capability_still_counts(log):
    log.store(decision(level="L3"))
    r = log.resolve("d1", outcome(), T0 + dt.timedelta(hours=5))
    assert r.usable_for_learning


# ----------------------------------------------------------- point in time
def test_a_lesson_is_invisible_before_it_resolved(log):
    """This is what stops memory leaking the future into a backtest."""
    log.store(decision())
    resolved_at = T0 + dt.timedelta(days=6)
    log.resolve("d1", outcome(), resolved_at)

    assert log.lessons_asof(dt.date(2026, 9, 9)) == []
    assert len(log.lessons_asof(resolved_at.date())) == 1


def test_lessons_are_returned_newest_first_and_capped(log):
    for i in range(8):
        log.store(decision(f"d{i}", made=T0 + dt.timedelta(days=i)))
        log.resolve(f"d{i}", outcome(), T0 + dt.timedelta(days=i, hours=5))
    got = log.lessons_asof(dt.date(2026, 9, 30), limit=3)
    assert len(got) == 3
    assert got[0].resolved_at > got[-1].resolved_at


def test_impaired_lessons_are_excluded_by_default(log):
    log.store(decision("clean", level="L4"))
    log.store(decision("dirty", level="L1"))
    for d in ("clean", "dirty"):
        log.resolve(d, outcome(), T0 + dt.timedelta(hours=5))
    assert len(log.lessons_asof(dt.date(2026, 9, 30))) == 1
    assert len(log.lessons_asof(dt.date(2026, 9, 30), include_impaired=True)) == 2


# ------------------------------------------------------------ sample floor
def test_a_hit_rate_below_the_floor_is_refused(log):
    """A hit rate from six trades is noise, and would be quoted as a finding."""
    for i in range(6):
        log.store(decision(f"d{i}"))
        log.resolve(f"d{i}", outcome(), T0 + dt.timedelta(hours=5))
    rate, n = log.hit_rate()
    assert rate is None
    assert n == 6


def test_a_hit_rate_is_published_at_the_floor(log):
    for i in range(30):
        log.store(decision(f"d{i}"))
        log.resolve(f"d{i}", outcome(pnl=100 if i % 2 else -100),
                    T0 + dt.timedelta(hours=5))
    rate, n = log.hit_rate()
    assert n == 30
    assert rate is not None


def test_hit_rate_can_be_filtered_by_event_class(log):
    for i in range(40):
        cls = "RECALL" if i < 35 else "DELIVERIES"
        log.store(decision(f"d{i}", event=cls))
        log.resolve(f"d{i}", outcome(), T0 + dt.timedelta(hours=5))
    assert log.hit_rate(event_class="RECALL")[1] == 35
    assert log.hit_rate(event_class="DELIVERIES")[0] is None, "5 is below the floor"


def test_impaired_trades_do_not_inflate_the_sample(log):
    for i in range(40):
        log.store(decision(f"d{i}", level="L1"))
        log.resolve(f"d{i}", outcome(), T0 + dt.timedelta(hours=5))
    assert log.hit_rate()[1] == 0


def test_the_gross_move_does_not_add_back_a_fee_the_fill_never_paid():
    """`gross_pnl` claimed an identity it did not hold, by exactly the fees.

    Its docstring reads "the move before costs", and `cost_share` and
    `was_right_directionally` both rest on it. It returned
    ``realised_pnl + friction + fees`` -- but `Portfolio` books
    ``gain = (price - avg_cost) * 100 * closing * direction`` and sends fees to
    a *separate* ``fees_paid`` counter, so ``realised_pnl`` never had fees
    deducted and adding them back charges the account for money it did not lose
    on that line.

    Measured on the live ledger, where the giveaway is that the corrected
    figures are round and the old ones are not -- because the underlying
    arithmetic is whole cents times a hundred:

        realised -143.00  friction 11.00  fees 0.0812
            old  -131.9188        corrected  -132.00
        realised  133.00  friction  7.00  fees 0.1739
            old   140.1739        corrected   140.00

    The direction of the error is not neutral. Gross is overstated on a loss
    and understated on a win, so `was_right_directionally` credited a losing
    trade to friction slightly too often -- and a hit rate that is too high
    LOWERS band floors and RAISES source weights in the calibrator. The fix
    tightens both.
    """
    from tbot.learning.reflection import Outcome

    o = Outcome(realised_pnl=-143.0, holding_s=300.0, friction=11.0, fees=0.0812)

    assert o.gross_pnl == pytest.approx(-132.0), (
        "the gross move must be the fill prices plus the crossing inside them, "
        "and nothing else")
    # The defect stated as an equation: the old answer and the new one differ
    # by exactly the fees, and by nothing else.
    assert o.realised_pnl + o.total_cost - o.gross_pnl == pytest.approx(o.fees)


def test_an_unmeasured_cost_still_refuses_to_state_a_gross_move():
    """Unknown is not zero, and this half was already right.

    A reflection whose friction or fees were never measured has no knowable
    gross move, and saying so is what stops `cost_share` inventing a ratio out
    of a cost nobody recorded.
    """
    from tbot.learning.reflection import Outcome

    assert Outcome(realised_pnl=-143.0, holding_s=300.0, friction=None, fees=0.08).gross_pnl is None
    assert Outcome(realised_pnl=-143.0, holding_s=300.0, friction=11.0, fees=None).gross_pnl is None
