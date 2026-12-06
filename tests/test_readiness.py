"""The gate between virtual money, paper money and real money."""
import datetime as dt
from dataclasses import dataclass

import pytest

from tbot.research.readiness import (
    MIN_TRADING_DAYS,
    breakeven_win_rate,
    trades_needed,
)
from tbot.research.readiness import assess_readiness as _assess_readiness


def assess_readiness(trades, **kw):
    """`assess_readiness` with an account size, because it now requires one.

    ``starting_capital`` has no default in the module. It used to be 5,000.0,
    and that is what let the live desk's $500 float be judged against the
    account as it stood two weeks earlier. The tests below are about the
    arithmetic rather than about the float, so the size is named once here and
    every one of them means exactly what it did before.
    """
    kw.setdefault("starting_capital", 5000.0)
    return _assess_readiness(trades, **kw)


@dataclass
class T:
    net: float
    opened: dt.date
    @property
    def won(self) -> bool:
        return self.net > 0


def _book(n=40, win_rate=0.7, win=120.0, loss=-60.0, days=20, start=None):
    d0 = start or dt.date(2026, 8, 3)
    out = []
    for i in range(n):
        net = win if (i % 10) < (win_rate * 10) else loss
        out.append(T(net, d0 + dt.timedelta(days=i % days)))
    return out


# ------------------------------------------------------- the breakeven bar
def test_breakeven_is_not_fifty_percent_unless_the_payoff_is_symmetric():
    """50% is only breakeven when wins and losses are the same size and trading
    is free. Neither holds: the exits take profit at +50% and stop at -50%, and
    every round trip pays a spread. Judging against 50% would pass a strategy
    that loses money on every trade it wins.
    """
    assert breakeven_win_rate(100.0, 100.0) == pytest.approx(0.50)
    # A smaller average win needs a higher hit rate.
    assert breakeven_win_rate(50.0, 100.0) == pytest.approx(2 / 3)
    # Costs push it higher again.
    with_cost = breakeven_win_rate(100.0, 100.0, cost_per_trade=20.0)
    assert with_cost > 0.50


def test_a_payoff_that_can_never_break_even_returns_none():
    """None means "not determined", and the gate treats it as a failure."""
    assert breakeven_win_rate(10.0, 100.0, cost_per_trade=50.0) is None
    assert breakeven_win_rate(0.0, 100.0) is None


# ------------------------------------------------------------- the six gates
def test_a_genuinely_good_book_is_ready():
    r = assess_readiness(_book())
    assert r.ready, r.failures
    assert "READY" in r.summary()


def test_thirty_trades_in_two_sessions_is_not_thirty_samples():
    """The condition that most often fails quietly, because a trade count on its
    own looks respectable and says nothing about how many days produced it."""
    r = assess_readiness(_book(n=40, days=2))
    assert not r.ready
    assert any("trading days" in f for f in r.failures)
    assert r.trading_days == 2


def test_below_the_sample_floor_nothing_is_concluded():
    r = assess_readiness(_book(n=12, days=12))
    assert not r.ready
    assert any("floor" in f for f in r.failures)


def test_a_losing_book_is_refused_however_often_it_wins():
    """Right more often than not and still losing money is the common case on
    this universe, not the exception: a day of theta costs three times the
    round-trip spread."""
    losing = _book(n=40, win_rate=0.8, win=10.0, loss=-100.0)
    r = assess_readiness(losing)
    assert not r.ready
    assert r.win_rate == pytest.approx(0.8)
    assert r.net_after_costs < 0


def test_an_edge_thinner_than_a_bad_fill_is_refused():
    """Modelled fills are a median; a real fill is a draw. A strategy profitable
    only at the median has not shown it can pay for a bad day."""
    thin = [T(1.0 if i % 2 else -0.6, dt.date(2026, 8, 3) + dt.timedelta(days=i % 20))
            for i in range(40)]
    r = assess_readiness(thin, haircut=0.50)
    assert not r.ready
    assert any("haircut" in f for f in r.failures)


def test_a_win_rate_that_does_not_clear_its_own_breakeven_is_refused():
    """Wilson's lower bound against the breakeven rate, not against 50%."""
    marginal = _book(n=40, win_rate=0.5, win=60.0, loss=-55.0)
    r = assess_readiness(marginal)
    assert not r.ready
    assert any("breakeven" in f for f in r.failures)


def test_a_drawdown_a_person_would_have_stopped_is_refused():
    """Measured against capital, not against cumulative profit.

    Built from profit alone the curve starts at zero, and a book that lost
    $2,400 before recovering reported a drawdown of 0.0 -- with no positive peak
    to fall from there is nothing to divide by, so a run that would have halved
    the account measured as flawless.
    """
    losses_first = ([T(-200.0, dt.date(2026, 8, 3) + dt.timedelta(days=i)) for i in range(12)]
                    + [T(300.0, dt.date(2026, 8, 20) + dt.timedelta(days=i)) for i in range(28)])
    r = assess_readiness(losses_first, starting_capital=5000.0)
    assert r.max_drawdown > 0.30, f"lost $2,400 of $5,000 and measured {r.max_drawdown:.1%}"
    assert not r.ready
    assert any("drawdown" in f for f in r.failures)


def test_every_failure_is_named_so_a_person_can_check_it():
    """A verdict nobody can check is not much better than no verdict."""
    r = assess_readiness(_book(n=5, days=1, win_rate=0.2, win=5.0, loss=-200.0))
    assert not r.ready
    assert len(r.failures) >= 3
    assert all(isinstance(f, str) and len(f) > 20 for f in r.failures)


def test_the_number_of_configurations_tried_is_reported_not_hidden():
    """A result chosen from thirty attempts is a different claim from the same
    result produced by one, and hiding the count makes a searched result look
    like a discovered one."""
    r = assess_readiness(_book(), n_trials=30)
    assert r.n_trials == 30
    assert any("configurations" in n for n in r.notes)
    assert r.ready, "context, not a veto -- the gate still judges the evidence"


def test_no_trades_at_all_is_refused_without_raising():
    r = assess_readiness([])
    assert not r.ready
    assert r.trades == 0
    assert "NOT READY" in r.summary()


# --------------------------------------------------- what a fortnight can show
def test_a_two_week_run_cannot_establish_a_realistic_edge():
    """The arithmetic that decides what the learning run is for. At a true 55%
    it takes roughly 780 trades; at 52%, about 4,900. Thirty trades can only
    detect an edge so large nobody would need statistics to see it."""
    assert trades_needed(0.55) == pytest.approx(783, abs=40)
    assert trades_needed(0.52) > 4000
    assert trades_needed(0.70) < 60
    assert MIN_TRADING_DAYS >= 15


def test_the_bound_widens_for_the_number_of_configurations_tried():
    """Testing thirty variants and reporting the best is not the same evidence
    as testing one, and a 95% bound computed as though only one had been tried
    is the single most common way an overfit result passes a gate.

    Sidak: a nominal 5% becomes 1 - 0.95 ** (1/k). At thirty configurations that
    is 0.17%, giving z = 3.14 -- close to the t >= 3.0 Harvey, Liu and Zhu argue
    is the real bar once the number of trials in the *published literature* is
    counted. They were describing a literature, not an afternoon's sweep.
    """
    from tbot.research.readiness import _z_for_trials

    assert _z_for_trials(1) == pytest.approx(1.96)
    assert _z_for_trials(30) == pytest.approx(3.14, abs=0.02)
    assert _z_for_trials(100) > _z_for_trials(30) > _z_for_trials(5) > _z_for_trials(1)


def test_a_marginal_result_passes_at_one_trial_and_fails_at_thirty():
    """The same trades, the same profit, a different claim -- because the search
    that found them was different."""
    marginal = [T(80.0 if i % 100 < 55 else -70.0,
                  dt.date(2026, 6, 1) + dt.timedelta(days=i % 40))
                for i in range(100)]
    alone = assess_readiness(marginal, n_trials=1)
    searched = assess_readiness(marginal, n_trials=200)

    assert searched.wilson_low < alone.wilson_low, (
        "the bound must widen when more was tried"
    )
    assert any("widened" in n for n in searched.notes)


def test_the_widened_bound_can_change_the_verdict():
    """Otherwise the correction is decoration."""
    # 440 wins of $30 against 360 losses of $29 -- a 55% hit rate on a nearly
    # symmetric payoff, whose breakeven is 49.2%. The sample has to be this
    # large for the correction to be what decides it: at fifty trades the bound
    # is too wide to clear breakeven however few configurations were tried,
    # which is the same arithmetic that says a fortnight cannot establish an
    # edge.
    # Interleaved rather than all wins then all losses: the order is not part
    # of the claim being tested, and a sorted book fails on drawdown instead,
    # which would hide whether the correction did anything.
    d0 = dt.date(2026, 6, 1)
    thin = [T(30.0 if (i % 20) < 11 else -29.0, d0 + dt.timedelta(days=i % 60))
            for i in range(800)]
    alone = assess_readiness(thin, n_trials=1)
    searched = assess_readiness(thin, n_trials=500)
    assert alone.wilson_low > searched.wilson_low
    assert alone.ready and not searched.ready, (
        f"one trial {alone.ready} / five hundred {searched.ready}"
    )


def test_a_few_huge_wins_cannot_lower_the_bar_they_are_judged_against():
    """The circularity this gate would otherwise contain.

    Breakeven is computed from the same sample it judges, so a payoff dominated
    by outliers lowers its own bar. Measured on this project's 6,216-trade
    backtest, the top five trades produced 57% of all gross profit and the mean
    they generate implies a 33.9% breakeven -- which almost anything clears.

    Medians fix it: a strategy has to pay for its typical loss out of its
    typical win, not out of its best one.
    """
    d0 = dt.date(2026, 6, 1)
    # Forty trades: 18 wins of $20, two enormous ones, twenty losses of $40.
    book = ([T(20.0, d0 + dt.timedelta(days=i)) for i in range(18)]
            + [T(5000.0, d0 + dt.timedelta(days=18 + i)) for i in range(2)]
            + [T(-40.0, d0 + dt.timedelta(days=20 + i)) for i in range(20)])
    r = assess_readiness(book)
    # On means the breakeven would be tiny; on medians the typical win is $20
    # against a typical $40 loss, so two thirds of trades must win.
    assert r.breakeven == pytest.approx(2 / 3, abs=0.01)
    assert not r.ready
    assert any("breakeven" in f for f in r.failures)


def test_an_edge_that_stopped_working_is_not_ready():
    """The failure this project has already measured.

    The chart rules returned +$238,827 across 2020-2021 and -$31,069 across
    2025-2026. Pooled, the total looks like an edge and describes a market that
    no longer exists. The recent period is the one that resembles tomorrow.
    """
    d0 = dt.date(2026, 1, 5)
    was_good = [T(150.0, d0 + dt.timedelta(days=i)) for i in range(40)]
    then_bad = [T(-120.0, d0 + dt.timedelta(days=40 + i)) for i in range(20)]
    r = assess_readiness(was_good + then_bad)
    assert r.net_after_costs > 0, "the pooled total still looks profitable"
    assert not r.ready
    assert any("recent" in f for f in r.failures)


def test_a_consistently_good_book_is_not_penalised_by_the_recency_check():
    r = assess_readiness(_book())
    assert r.ready, r.failures


def test_the_recency_check_needs_enough_recent_trades_to_mean_anything():
    """Below ten it would fire on noise, which would make the gate refuse good
    strategies for having had a quiet fortnight."""
    d0 = dt.date(2026, 6, 1)
    tiny_tail = ([T(200.0, d0 + dt.timedelta(days=i)) for i in range(28)]
                 + [T(-10.0, d0 + dt.timedelta(days=28 + i)) for i in range(2)])
    r = assess_readiness(tiny_tail)
    assert not any("recent" in f for f in r.failures)


def test_a_thin_margin_says_so_in_the_summary_itself():
    """A summary that says "READY" and leaves the qualifications to a field
    nobody reads is how a marginal, heavily-searched result gets quoted as a
    green light."""
    d0 = dt.date(2026, 6, 1)
    thin = [T(30.0 if (i % 20) < 11 else -29.0, d0 + dt.timedelta(days=i % 60))
            for i in range(800)]
    r = assess_readiness(thin, n_trials=12)
    assert r.ready
    assert r.margin is not None and r.margin < 0.05
    assert "MARGINALLY" in r.summary()
    assert "12 configurations" in r.summary()


def test_the_gate_measures_the_edge_against_what_the_search_alone_produces():
    """`deflated_sharpe` and the noise benchmark were built, tested and never
    called by anything that decides.

    N reached the hit rate through the Sidak-corrected Wilson bound and stopped
    there, so the *size* of the edge was judged as though one configuration had
    been tried. Bailey, Borwein, Lopez de Prado and Zhu's whole point is that
    the best of N worthless strategies has an expected in-sample Sharpe that
    grows with N, and a result below that benchmark is what searching produces
    from noise.

    The same trades, the same profit: a thin per-trade Sharpe survives one
    configuration and must not survive a hundred.
    """
    d0 = dt.date(2026, 6, 1)
    # 55% at +$30 against -$29: a per-trade Sharpe of 0.118 on 60 trades, which
    # is above what one trial produces from noise and below what a hundred do.
    thin = [T(30.0 if (i % 20) < 11 else -29.0, d0 + dt.timedelta(days=i % 40))
            for i in range(60)]
    alone = assess_readiness(thin, n_trials=1)
    searched = assess_readiness(thin, n_trials=100)

    assert alone.sharpe is not None and alone.sharpe > 0
    assert alone.noise_benchmark == 0.0, "one try searches nothing"
    assert searched.noise_benchmark > searched.sharpe
    assert any("worthless configurations" in f
               for f in searched.failures), searched.failures
    assert not any("worthless configurations" in f for f in alone.failures)
    assert searched.deflated_sharpe is not None and searched.deflated_sharpe < 0.95


def test_a_book_that_beats_the_noise_benchmark_is_not_failed_for_it():
    """Otherwise the correction is a veto on every book rather than a bar."""
    r = assess_readiness(_book(), n_trials=30)
    assert r.ready, r.failures
    assert r.sharpe > r.noise_benchmark > 0
    assert any("noise benchmark" in n for n in r.notes)


def test_a_comfortable_margin_reads_as_a_plain_verdict():
    r = assess_readiness(_book())
    assert r.ready and r.margin >= 0.05
    assert r.summary().startswith("READY on")


# ============================================================================
# The LIVE desk's gate: `web.api._readiness_view`.
#
# Everything above judges `assess_readiness` on a list of trades. These judge
# the one caller that decides whether real money moves, because a correct gate
# fed the wrong sample is not a gate.
# ============================================================================
def _reflection(did, *, net, resolved_at, friction=4.0, fees=0.08,
                provisional=False, impaired=False):
    """One resolved lesson, shaped exactly as the loop writes it."""
    from tbot.learning.reflection import Outcome, Reflection

    return Reflection(
        decision_id=did, resolved_at=resolved_at, direction="up",
        event_class="opening_drive", sources=("opening_drive",),
        outcome=Outcome(realised_pnl=net, friction=friction, fees=fees,
                        holding_s=3600.0, benchmark_move=0.01),
        lesson="", provisional=provisional, impaired=impaired,
    )


def _desk(reflections, entries, *, capital=500.0, n_trials=1):
    """A DashboardState carrying exactly what the live gate reads."""
    from tbot.learning.loop import LearningLoop
    from tbot.web.api import DashboardState

    loop = LearningLoop()
    loop.reflections.resolved.extend(reflections)
    for did, at in entries.items():
        loop._entry[did] = {"at": at, "price": 1.22, "spot": 361.67,
                            "confidence": 0.55, "occ": "TSLA260916C00385000",
                            "quantity": 1, "friction": 4.0}
    return DashboardState(config={"capital": capital}, learning_loop=loop,
                          n_trials=n_trials)


def _sixty_sessions(*, wins=58, losses=2, win=125.0, loss=-135.0):
    """Sixty graded round trips on sixty separate sessions, losses first.

    One contract at the desk's $250 cap, taken to the exit rules' own +50%
    target and -50% stop with the measured $10 round trip charged on top. The
    two stops come first, so the path dips to $230 of a $500 float -- below the
    $250 cumulative drawdown halt -- and then recovers.
    """
    d0 = dt.datetime(2026, 6, 1, 13, 45, tzinfo=dt.UTC)
    nets = [loss] * losses + [win] * wins
    refl, entries = [], {}
    for i, net in enumerate(nets):
        did = f"entry|{i}"
        at = d0 + dt.timedelta(days=i)
        # Graded seventy minutes after the entry, on the same session: the
        # horizon is sixty and the settle loop comes round a cycle later.
        refl.append(_reflection(did, net=net + 4.08,
                                resolved_at=at + dt.timedelta(minutes=70)))
        entries[did] = at
    return refl, entries


def test_readiness_never_counts_a_provisional_or_impaired_grade():
    """Two panels on one dashboard, the same trades, opposite answers.

    Every other consumer of the reflection log filters on
    `Reflection.usable_for_learning` -- `LearningLoop.summary`, `calibrate`,
    `ReflectionLog.hit_rate`, `lessons_asof`. The one consumer that decides
    whether real money moves did not. So a PROVISIONAL grade -- a mark on a
    position that is still open, which the code itself calls "learning from a
    price nobody was paid" -- counted as a completed trade, and an IMPAIRED
    grade taken at L2 counted too, against "periods when the system was
    degraded are excluded".

    Measured: `/api/learning` reported `usable: 0, hit_rate: None, net_pnl: 0`
    on this exact pair while `/api/readiness` reported `trades: 2,
    win_rate: 0.5, net_after_costs: $32.90`.
    """
    from tbot.web.api import _readiness_view

    now = dt.datetime(2026, 9, 9, 15, 30, tzinfo=dt.UTC)
    rows = [
        _reflection("open_position", net=40.0, resolved_at=now,
                    friction=None, fees=None, provisional=True),
        _reflection("degraded", net=5.0, resolved_at=now,
                    friction=12.0, fees=0.10, impaired=True),
    ]
    v = _readiness_view(_desk(rows, {"open_position": now, "degraded": now}))

    assert v["trades"] == 0, (
        f"a mark on an open position and a trade taken at L2 were counted as "
        f"settled outcomes: {v['summary']}")
    assert v["ready"] is False
    assert v.get("win_rate") is None
    assert not v.get("net_after_costs"), \
        "a provisional mark contributed money the desk was never paid"


def test_readiness_refuses_a_trade_whose_cost_was_not_measured():
    """`cost = (o.friction or 0.0) + (o.fees or 0.0)` turned an unmeasured cost
    into a free trade.

    That is the exact None-is-not-zero failure `Outcome`'s own docstring was
    written to stop: "``friction`` and ``fees`` are ``None`` when the cost of
    the trade was not measured, never 0.0". On a book whose thesis is that a
    $15-46 round trip decides more outcomes than direction does, reading the
    cost as zero is not a rounding error -- it is the whole edge.
    """
    from tbot.web.api import _readiness_view

    at = dt.datetime(2026, 9, 9, 13, 45, tzinfo=dt.UTC)
    rows = [_reflection("unpriced", net=40.0,
                        resolved_at=at + dt.timedelta(hours=1),
                        friction=None, fees=None)]
    v = _readiness_view(_desk(rows, {"unpriced": at}))

    assert v["trades"] == 0, \
        "a trade whose friction was never measured was graded as a free one"
    assert v.get("unpriced") == 1, \
        "the excluded trade has to be reported, not silently dropped"
    assert any("cost" in n for n in v.get("notes", [])), v.get("notes")


def test_the_live_readiness_gate_sizes_drawdown_off_the_float():
    """`assess_readiness` defaulted `starting_capital` to $5,000 and the live
    desk's call passed nothing.

    The float has been $500 since 2026-09-14 (`config.py:74`, confirmed in the
    live `config_cache.json`). Dividing the desk's drawdown by $5,000 makes the
    one condition whose job is to refuse "a path a person would have stopped"
    structurally unreachable: losing the entire $500 float registers as a 10.0%
    drawdown against a 30% limit, so no path this account can produce can ever
    fail it.

    The path below takes float equity to $230 -- below the $250 cumulative
    drawdown halt, which latches until an operator runs `drawdown --clear` --
    and then recovers to a 96.7% win rate over sixty sessions.
    """
    from tbot.web.api import _readiness_view

    refl, entries = _sixty_sessions()
    v = _readiness_view(_desk(refl, entries, capital=500.0))

    assert v["trades"] == 60 and v["trading_days"] == 60
    assert v["max_drawdown"] > 0.30, (
        f"the float went to $230 of $500 and the gate measured "
        f"{v['max_drawdown']:.1%}")
    assert v["ready"] is False
    assert any("drawdown" in f for f in v["failures"]), v["failures"]


def test_a_restart_does_not_merge_three_sessions_into_one_trading_day():
    """`self.opened = refl.resolved_at.date()` dated a trade by when it was
    graded, not by when it was taken.

    `loop.save`'s own docstring records the case: "the three decisions in the
    live lessons.json.bak were made at 14:46 with a 15:46 horizon and were
    still pending when the process was replaced". On restart `load()` restores
    all three and the first `settle` grades all three at the same `now`, so
    three trades from three different sessions reported one trading day. This
    bot restarted six times in four days, and the fifteen-session floor recedes
    at the rate the supervisor restarts.
    """
    from tbot.web.api import _readiness_view

    days = [dt.datetime(2026, 9, d, 13, 46, tzinfo=dt.UTC) for d in (9, 10, 11)]
    graded_together = dt.datetime(2026, 9, 14, 13, 5, tzinfo=dt.UTC)
    rows = [_reflection(f"entry|{i}", net=12.0, resolved_at=graded_together)
            for i, _ in enumerate(days)]
    entries = {f"entry|{i}": at for i, at in enumerate(days)}

    v = _readiness_view(_desk(rows, entries))
    assert v["trading_days"] == 3, (
        "three sessions settled in one call reported as one trading day; the "
        "floor moves away from the operator at the rate of restarts")


def test_the_desk_is_not_deflated_by_the_labs_search():
    """The Sidak correction is right for a result SELECTED as the best of N.

    The live desk was not selected: it ran one configuration continuously.
    `dashboard.n_trials` is the whole `TrialRegistry` count, which on the live
    machine is 81 keys -- 24 lab books plus 57 rows left behind by earlier
    rosters, which `TrialRegistry.record` deliberately never collapses. So the
    desk's own record was penalised for a search it did not run, and every book
    the lab gains raised the bar for the desk too.
    """
    from tbot.web.api import _readiness_view

    refl, entries = _sixty_sessions()
    v = _readiness_view(_desk(refl, entries, capital=5000.0, n_trials=81))

    # P-10 (LEARN-10, 21 Nov 2026): the desk is no longer judged at ONE trial (the rules have changed more than six
    # times since 5 Oct); it is judged at the paths the promotion gate counts. The lab's 81 is still not the desk's.
    from tbot.learning.promotion import ALL_PATHS
    assert v["n_trials"] == len(ALL_PATHS) != 81, (
        "the desk's record was deflated by the lab's 81 configurations")
    assert any("not corrected for the rule changes" in n for n in v.get("notes", [])), v.get("notes")


def test_the_readiness_gate_cannot_inherit_a_capital_figure_from_a_previous_era():
    """`starting_capital` has no default, so no caller can silently take one.

    It defaulted to 5,000.0 -- the account as it was, not as it is -- and the
    live desk's call passed nothing for it. A default account size is a number
    that goes stale silently, which is the whole failure.
    """
    with pytest.raises(TypeError):
        _assess_readiness([], n_trials=1)


def test_an_evening_decision_is_not_dated_to_the_next_utc_day():
    """`entry_date` dates a decision by its Eastern session, and nothing pinned it.

    The loop stamps `_entry[did]["at"]` with the cycle's UTC `now`, and at
    21:34 Eastern the UTC date is already tomorrow. Written as `at.date()`, a
    decision taken the evening of 2026-09-09 and one taken the next morning at
    09:40 both land on 2026-09-10 and report ONE trading day where there were
    two. Mutation-confirmed by the blind audit: 215 readiness and dashboard
    tests stayed green with `return at.date()` in place.

    Both directions, because UTC dating errs both ways. A 10:00 and a 20:30
    Eastern decision on the same day are one session; UTC splits them across
    two dates and would credit the fifteen-session go-live floor with a day
    nobody traded -- the loosening direction, on the gate that decides whether
    real money moves.
    """
    from tbot.web.api import _readiness_view

    utc = dt.UTC
    # 21:34 EDT on 9 Sep, then 09:40 EDT on 10 Sep: two sessions, one UTC date.
    two_sessions = {"evening": dt.datetime(2026, 9, 10, 1, 34, tzinfo=utc),
                    "morning": dt.datetime(2026, 9, 10, 13, 40, tzinfo=utc)}
    rows = [_reflection(did, net=12.0, resolved_at=at + dt.timedelta(hours=1))
            for did, at in two_sessions.items()]
    v = _readiness_view(_desk(rows, two_sessions))
    assert v["trades"] == 2 and v["undated"] == 0
    assert v["trading_days"] == 2, (
        f"a 21:34 Eastern decision was dated to the next UTC day and merged "
        f"with the next morning's session: {v['trading_days']} trading day(s)")

    # 10:00 EDT and 20:30 EDT on 9 Sep: one session, two UTC dates.
    one_session = {"open": dt.datetime(2026, 9, 9, 14, 0, tzinfo=utc),
                   "late": dt.datetime(2026, 9, 10, 0, 30, tzinfo=utc)}
    rows = [_reflection(did, net=12.0, resolved_at=at + dt.timedelta(hours=1))
            for did, at in one_session.items()]
    v = _readiness_view(_desk(rows, one_session))
    assert v["trading_days"] == 1, (
        "one Eastern session was counted as two because its evening decision "
        "fell on the next UTC date; the go-live floor was credited a day "
        "nobody traded")


def test_a_naive_entry_time_is_undated_not_guessed_into_a_zone():
    """A naive entry timestamp is an error, not a default zone.

    `entry_date` refuses one (`at.tzinfo is None` -> ``None``), so the trade
    counts toward the sample and toward no trading day -- the conservative
    direction, which can only make the floor harder to clear. Without the
    refusal `astimezone` silently reads a naive value in the MACHINE's local
    zone, which is a guess, and a guessed zone is how a session ends up on the
    wrong date. Nothing pinned it: the blind audit found no test that would
    fail if the check were dropped.

    The aware twin beside it is counted, so the guard is proven not to refuse a
    legitimate, correctly stamped entry.
    """
    from tbot.web.api import _readiness_view

    aware = dt.datetime(2026, 9, 9, 13, 45, tzinfo=dt.UTC)
    naive = dt.datetime(2026, 9, 10, 13, 45)
    entries = {"aware": aware, "naive": naive}
    rows = [_reflection("aware", net=12.0, resolved_at=aware),
            _reflection("naive", net=12.0,
                        resolved_at=naive.replace(tzinfo=dt.UTC))]
    v = _readiness_view(_desk(rows, entries))

    assert v["trades"] == 2, "an undated trade must still count toward the sample"
    assert v["undated"] == 1, (
        "a naive entry time was dated by guessing a zone instead of being "
        "reported as undated")
    assert v["trading_days"] == 1, (
        "a naive entry time was credited a trading day it cannot be shown "
        "to have been taken on")
    assert any("no recorded entry time" in n for n in v["notes"]), v["notes"]
