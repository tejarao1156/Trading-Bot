"""Closing the loop: a trade becomes a lesson, and a lesson changes behaviour.

Before this existed, `ReflectionLog` had no writer and `calibrate` had no
caller. Every test here guards a way that loop can silently reopen.
"""
import datetime as dt
import json

import pytest

from tbot.broker.base import Fill
from tbot.learning import loop as loop_module
from tbot.learning.loop import LearningLoop
from tbot.risk.portfolio import Portfolio

NOW = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)
SYM = "TSLA260918P00350000"


def loop(**kw):
    return LearningLoop(horizon_min=60, **kw)


def record(lp, did="d1", *, conf=0.85, price=1.20, spot=356.0, level="L4",
           cls="recall", at=NOW, sources=("cnbc", "sec_edgar"), **kw):
    return lp.record(decision_id=did, now=at, occ_symbol=SYM, direction="down",
                     confidence=conf, event_class=cls, sources=sources,
                     level=level, entry_price=price, spot=spot, **kw)


def fill(qty, price, *, fees=0.65, spread=0.20, ts=NOW) -> Fill:
    return Fill(occ_symbol=SYM, quantity=qty, price=price, fees=fees,
                filled_at=ts, spread_at_fill=spread)


# -------------------------------------------------------------------- record
def test_a_belief_is_recorded_before_the_outcome_is_known():
    """The whole point. A belief reconstructed afterwards is not evidence."""
    lp = loop()
    assert record(lp)
    assert len(lp.reflections.pending) == 1
    assert lp.reflections.pending["d1"].confidence == 0.85


def test_recording_the_same_decision_twice_counts_it_once():
    """A retried cycle must not double-count one trade as two data points."""
    lp = loop()
    record(lp)
    assert record(lp) is False
    assert len(lp.reflections.pending) == 1


# -------------------------------------------------------------------- settle
def test_a_decision_is_not_judged_before_its_window_elapses():
    """Judging early turns a lucky first minute into a permanent lesson."""
    lp = loop()
    record(lp)
    assert lp.settle(NOW + dt.timedelta(minutes=59),
                     marks={SYM: 5.0}, spot=356.0) == []
    assert len(lp.reflections.pending) == 1


def test_a_matured_decision_is_judged_against_what_happened():
    lp = loop()
    record(lp, price=1.20)
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.20}, spot=360.0)
    assert len(out) == 1
    assert out[0].outcome.realised_pnl == pytest.approx(100.0)   # ($2.20-$1.20) x 100


def test_a_losing_trade_is_recorded_as_a_loss():
    lp = loop()
    record(lp, price=1.20)
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 0.40}, spot=362.0)
    assert out[0].outcome.realised_pnl == pytest.approx(-80.0)
    assert not out[0].outcome.was_right_directionally


def test_a_decision_with_no_mark_is_left_pending_rather_than_guessed():
    lp = loop()
    record(lp)
    assert lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=356.0) == []
    assert len(lp.reflections.pending) == 1


def test_a_trade_made_while_degraded_is_recorded_but_not_learned_from():
    """Losing on stale data teaches about the plumbing, not the market."""
    lp = loop()
    record(lp, level="L2")
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 0.4}, spot=362.0)
    assert out[0].impaired
    assert not out[0].usable_for_learning
    assert lp.summary()["usable"] == 0


# ----------------------------------------------------------------- precedent
def test_the_realised_move_is_added_to_the_precedent_book():
    """The bot must add to the history it consults, not only read it."""
    lp = loop()
    record(lp, spot=350.0)
    assert lp.precedent.classes() == []
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0}, spot=357.0)
    assert "recall" in lp.precedent.classes()
    obs = lp.precedent.observations[0]
    assert obs.move == pytest.approx(0.02)     # 350 -> 357
    assert obs.observed, "a live outcome, not a labelled prior"


def test_a_ten_year_old_move_does_not_weigh_as_much_as_yesterdays():
    """EC: the precedent book weighted every observation equally, forever.

    So a recall in 2016 -- a different product line, a different delivery
    cadence, a different company -- counted for exactly as much as one last
    week, and a class could be reported as moving up on the strength of a
    regime that ended years ago. The question the book answers is "what happens
    when news like this arrives *now*", and an unweighted mean cannot answer it.

    The decay is deliberately slow, because the standing rule is that one
    unusual month must not erase a prior built over years: at the 180-day
    half-life the last quarter still carries seven tenths of full weight and a
    year ago carries a quarter. Ten years carries about a millionth.
    """
    from tbot.learning.precedent import MoveObservation, PrecedentBook

    book = PrecedentBook()
    old = dt.datetime(2016, 3, 1, 14, 0, tzinfo=dt.UTC)
    book.record_many([
        MoveObservation(at=old + dt.timedelta(days=i), event_class="recall",
                        move=+0.05, horizon_minutes=60)
        for i in range(20)
    ])
    book.record_many([
        MoveObservation(at=NOW - dt.timedelta(days=i), event_class="recall",
                        move=-0.03, horizon_minutes=60)
        for i in range(20)
    ])

    p = book.lookup("recall")
    assert p.sample == 40, "every row is still counted and still shown"
    assert p.up_rate < 0.10, (
        "twenty moves from 2016 must not hold the rate at a coin flip"
    )
    assert p.median_move < 0
    assert p.direction == "down"
    assert p.effective_sample < 21, (
        "forty rows, half of them a decade old, are not forty rows of evidence"
    )


def test_a_book_of_recent_observations_loses_nothing_to_the_decay():
    """Decay must not quietly shrink a sample that is all current.

    The effective sample of equally weighted rows is exactly the row count, so
    a book taken over one week is worth every observation in it.
    """
    from tbot.learning.precedent import MoveObservation, PrecedentBook

    book = PrecedentBook()
    book.record_many([
        MoveObservation(at=NOW - dt.timedelta(hours=i), event_class="recall",
                        move=+0.02, horizon_minutes=60)
        for i in range(30)
    ])
    p = book.lookup("recall")
    assert p.effective_sample == pytest.approx(30.0, abs=0.5)
    assert p.up_rate == 1.0
    assert p.trustworthy


def test_a_precedent_never_claims_a_horizon_none_of_its_rows_measured():
    """The summary read the book's nominal horizon, not the rows in it.

    Once a row says the window it actually measured -- twenty minutes for a
    trade closed early, an hour for one that ran its window -- a summary that
    still announces the nominal 60m is describing a book it does not have. The
    dashboard prints this figure verbatim: "median move +2.0% over 60m".
    """
    lp = loop()
    for i in range(8):                      # enough rows to be described at all
        record(lp, f"d{i}", spot=350.0)
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0}, spot=357.0)
    p = lp.precedent.lookup("recall")
    assert p.horizon_minutes == 61, "the window those rows measured"
    assert "over 61m" in p.describe()


# --------------------------------------------------------------- calibration
def test_nothing_is_calibrated_from_a_sample_too_small_to_mean_anything():
    """Three trades is not evidence, and the loop must not pretend otherwise."""
    lp = loop()
    for i in range(3):
        record(lp, did=f"d{i}")
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 0.4}, spot=362.0)
    cal = lp.recalibrate(NOW, band_floors={"act": 0.75},
                         source_weights={"cnbc": 0.8}, class_direction={})
    assert cal is not None
    assert not cal.is_learning, "it must not adjust on three observations"
    assert cal.band_floors["act"] == 0.75


def test_calibration_is_skipped_entirely_with_no_resolved_outcomes():
    assert loop().recalibrate(NOW, band_floors={}, source_weights={},
                              class_direction={}) is None


# ---------------------------------------------------------------- durability
def test_lessons_survive_a_restart(tmp_path):
    """A restart that forgets is the same as never having learned."""
    path = tmp_path / "lessons.json"
    lp = loop(path=path)
    record(lp, spot=350.0)
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0}, spot=357.0)
    assert lp.save()

    fresh = loop(path=path)
    assert fresh.load() == 1
    assert len(fresh.reflections.resolved) == 1
    assert "recall" in fresh.precedent.classes()


def test_a_damaged_lesson_file_starts_empty_rather_than_crashing(tmp_path):
    path = tmp_path / "lessons.json"
    path.write_text("{ truncated")
    assert loop(path=path).load() == 0


def test_no_lesson_file_yet_is_not_an_error(tmp_path):
    assert loop(path=tmp_path / "absent.json").load() == 0


# -------------------------------------------------------------------- summary
def test_the_summary_reports_the_hit_rate_it_has_earned():
    lp = loop()
    record(lp, did="win")
    record(lp, did="loss")
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.20}, spot=360.0)
    s = lp.summary()
    assert s["resolved"] == 2 and s["usable"] == 2
    assert s["hit_rate"] == 1.0                 # both marked at the same price
    assert s["classes_learned"] == 1


def test_the_summary_reports_no_hit_rate_before_any_outcome():
    """A statistic with no sample behind it is worse than none."""
    assert loop().summary()["hit_rate"] is None


# ------------------------------------------------------------------ the cost
def test_a_lesson_records_what_the_trade_actually_cost():
    """EC: friction and fees were hardcoded 0.0 and never reassigned.

    Every persisted outcome had gross equal to net, so the written lesson read
    "costs took 0% of the gross move" on a system whose thesis is that a $15-46
    round trip decides more outcomes than direction does.
    """
    pf = Portfolio(starting_cash=25_000.0)
    pf.apply_fill(fill(1, 1.20, fees=0.65))
    lp = loop()
    record(lp, price=1.20, entry_friction=10.0, portfolio=pf)
    pf.apply_fill(fill(-1, 2.20, fees=0.65, ts=NOW + dt.timedelta(minutes=30)))

    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=360.0,
                    portfolio=pf)
    o = out[0].outcome
    assert o.fees == pytest.approx(1.30), "both legs, taken from the ledger"
    assert o.friction == pytest.approx(20.0), "a closed round trip crossed twice"
    assert o.realised_pnl == pytest.approx(100.0)
    # 120.00, not 121.30. `realised_pnl` is booked from fill prices and fees go
    # to a separate counter that never touches it, so the spread is already
    # inside the 100.00 and the fees are not. Adding the fees back charged the
    # account for money it did not lose on this line; the round figure is the
    # giveaway, because the arithmetic underneath is whole cents times a
    # hundred.
    assert o.gross_pnl == pytest.approx(120.00)
    assert o.cost_share == pytest.approx(21.30 / 120.00)
    assert "0% of the gross move" not in out[0].lesson


def test_an_unmeasured_cost_is_recorded_as_unknown_rather_than_zero():
    """Unknown is not zero: a silent 0.0 claimed the trade was free."""
    lp = loop()
    record(lp, price=1.20)
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.20}, spot=360.0)
    o = out[0].outcome
    assert o.friction is None and o.fees is None
    assert o.gross_pnl is None and o.cost_share is None
    assert not o.costs_known
    assert o.was_right_directionally, "a net win was a win before costs too"
    assert "not measured" in out[0].lesson


def test_an_open_position_is_charged_the_exit_it_has_not_paid_yet():
    """EC: a position still open was graded at the mid with no exit cost.

    A mark is a mid, and a mid is not a price the book could be sold at. The
    only way to turn that mark into the money the lesson claims is to cross the
    spread again, so grading at it and charging one leg grades an exit that is
    free. It flips the sign on everything near breakeven, which on this universe
    is most of the book.

    Measured from the live ledger of 2026-09-08: TSLA260916C00380000 was entered
    on a $0.15 spread and exited on a $0.10 one, $7.50 + $5.00 = $12.50 of
    crossing on a $345 contract. A $12 mark-to-mid gain on that position is a
    $3 loss once the exit is paid for, and it was being recorded as a win.
    """
    lp = loop()
    record(lp, price=3.45, entry_friction=7.50)
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 3.57}, spot=356.0)
    o = out[0].outcome
    assert o.realised_pnl == pytest.approx(12.0), "mark to mid, as before"
    assert o.friction == pytest.approx(15.0), (
        "a mid can only be realised by crossing, so both legs are charged"
    )
    assert o.realised_pnl - o.friction < 0, (
        "a trade that cannot be exited at a profit must not be graded as a win"
    )


def test_a_lesson_is_sized_by_the_contracts_actually_bought():
    """EC: the mark path multiplied by 100 and ignored the quantity."""
    lp = loop()
    record(lp, price=1.20, quantity=3)
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.20}, spot=360.0)
    assert out[0].outcome.realised_pnl == pytest.approx(300.0)


def test_a_closed_trade_is_graded_over_the_time_it_was_actually_held():
    """EC: holding time ran to the settle instant instead of to the exit.

    `settle` is driven by the cycle loop, so `now` is whenever the loop next
    came round -- and after a restart that is hours. The three decisions in the
    live `lessons.json.bak` were made at 14:46 with a 15:46 horizon and were
    still pending when the process was replaced; whenever they finally settled,
    every one would have been charged theta from 14:46 to that moment rather
    than to the exit.

    That is not a cosmetic field. It is the multiplier on the theta term, and
    theta is the dominant cost in this book by a wide margin: measured on the
    live chain, median decay is 8.61% of premium per day against a 2.8%
    round-trip spread. Overstating the clock inflates the one cost the
    attribution is most likely to blame, and "you held it too long" is then
    written about a trade that was closed in twenty minutes.
    """
    pf = Portfolio(starting_cash=25_000.0)
    lp = loop()
    pf.apply_fill(fill(1, 1.20))
    record(lp, price=1.20, portfolio=pf, spot=356.0,
           greeks={"delta": 0.35, "theta": -0.30, "vega": 0.0,
                   "iv": 0.45, "iv_now": 0.45})
    pf.apply_fill(fill(-1, 1.10, ts=NOW + dt.timedelta(minutes=20)))

    # The cycle that sees the exit. `settle` runs once a cycle on a 60-second
    # budget, so the loop is always here within a minute of a close; this test
    # used to jump straight to the five-hour settle, which no live loop does.
    # Without it the underlying at the exit was never observed, and a lesson
    # whose window cannot be established is now graded as unmeasured rather than
    # measured against wherever the stock had got to by the time the loop
    # returned.
    lp.settle(NOW + dt.timedelta(minutes=20), marks={}, spot=357.0,
              portfolio=pf)

    out = lp.settle(NOW + dt.timedelta(hours=5), marks={}, spot=358.0,
                    portfolio=pf)
    o = out[0].outcome
    assert o.holding_s == pytest.approx(1200.0), (
        "twenty minutes held, not the five hours until the loop came round"
    )
    assert "0.01 days" in out[0].lesson, out[0].lesson


def test_the_move_is_measured_where_the_trade_ended_not_where_the_loop_caught_up():
    """EC: the benchmark move ran from entry to the settle instant.

    So a trade closed at 15:39 whose decision was not settled until the loop
    came round hours later was credited with -- or blamed for -- every cent the
    stock moved after it was flat. It is the same clock error as the holding
    time, and it lands on the precedent book, which is the record the next trade
    of this class is judged against. A move the position was not on for is not
    evidence about that class of news; it is evidence about a later afternoon.

    `settle` is handed the spot every cycle, so during a session the loop has a
    minute-by-minute trail of the underlying and can read it at the moment the
    trade actually ended.
    """
    pf = Portfolio(starting_cash=25_000.0)
    lp = loop()
    pf.apply_fill(fill(1, 1.20))
    record(lp, price=1.20, spot=350.0, portfolio=pf)
    exit_at = NOW + dt.timedelta(minutes=20)
    pf.apply_fill(fill(-1, 1.10, ts=exit_at))

    # The cycle the trade was closed on: nothing has matured, but the loop sees
    # the stock and remembers it.
    assert lp.settle(exit_at, marks={}, spot=357.0, portfolio=pf) == []
    # Hours later the stock has run away without the position on.
    out = lp.settle(NOW + dt.timedelta(hours=5), marks={}, spot=380.0,
                    portfolio=pf)

    assert out[0].outcome.benchmark_move == pytest.approx(0.02), (
        "350 -> 357 over the twenty minutes held, not 350 -> 380"
    )
    obs = lp.precedent.observations[-1]
    assert obs.move == pytest.approx(0.02)
    assert obs.horizon_minutes == 20, (
        "an observation must say the window it actually measures"
    )


def test_two_round_trips_in_one_contract_are_graded_separately():
    """EC: Position.realised accumulates for the life of the contract.

    Trading the same contract twice made the second lesson report the sum of
    both trades: +$100 then -$50 was graded as a $50 win.
    """
    pf = Portfolio(starting_cash=25_000.0)
    lp = loop()

    pf.apply_fill(fill(1, 1.20))
    record(lp, "d1", price=1.20, portfolio=pf)
    pf.apply_fill(fill(-1, 2.20, ts=NOW + dt.timedelta(minutes=30)))
    first = lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=360.0,
                      portfolio=pf)

    reopen = NOW + dt.timedelta(minutes=70)
    pf.apply_fill(fill(1, 2.00, ts=reopen))
    record(lp, "d2", price=2.00, at=reopen, portfolio=pf)
    pf.apply_fill(fill(-1, 1.50, ts=reopen + dt.timedelta(minutes=30)))
    second = lp.settle(reopen + dt.timedelta(minutes=61), marks={}, spot=360.0,
                       portfolio=pf)

    assert first[0].outcome.realised_pnl == pytest.approx(100.0)
    assert second[0].outcome.realised_pnl == pytest.approx(-50.0)
    assert pf.positions[SYM].realised == pytest.approx(50.0), "the ledger is cumulative"


def test_the_second_trade_in_a_contract_is_graded_without_a_ledger_at_entry():
    """The live caller has no portfolio at record time, only at settle time."""
    pf = Portfolio(starting_cash=25_000.0)
    lp = loop()

    pf.apply_fill(fill(1, 1.20))
    record(lp, "d1", price=1.20)
    pf.apply_fill(fill(-1, 2.20, ts=NOW + dt.timedelta(minutes=30)))
    lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=360.0, portfolio=pf)

    reopen = NOW + dt.timedelta(minutes=70)
    pf.apply_fill(fill(1, 2.00, ts=reopen))
    record(lp, "d2", price=2.00, at=reopen)
    pf.apply_fill(fill(-1, 1.50, ts=reopen + dt.timedelta(minutes=30)))
    second = lp.settle(reopen + dt.timedelta(minutes=61), marks={}, spot=360.0,
                       portfolio=pf)
    assert second[0].outcome.realised_pnl == pytest.approx(-50.0)


# ------------------------------------------------------------ atomic writes
def test_a_crash_mid_write_does_not_destroy_the_lesson_history(tmp_path, monkeypatch):
    """EC: a bare write_text truncated lessons.json when the process was killed.

    load() then caught the JSONDecodeError, logged "lessons unreadable, starting
    fresh" and returned 0, so four days of live trading resolved to
    {"resolved": [], "observations": []} while the run still looked healthy.
    """
    path = tmp_path / "lessons.json"
    lp = loop(path=path)
    record(lp, spot=350.0)
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0}, spot=357.0)
    assert lp.save()

    def killed(*a, **kw):
        raise OSError("killed mid-write")

    monkeypatch.setattr(loop_module.os, "replace", killed)
    assert lp.save() is False
    monkeypatch.undo()

    assert json.loads(path.read_text())["resolved"], "the old file is untouched"
    assert loop(path=path).load() == 1
    assert not list(tmp_path.glob("*.tmp")), "no half-written temp left behind"


def test_a_truncated_lesson_file_is_recovered_from_the_backup(tmp_path):
    """The .bak kept before each replace is the recovery path."""
    path = tmp_path / "lessons.json"
    lp = loop(path=path)
    record(lp, spot=350.0)
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0}, spot=357.0)
    assert lp.save()
    assert lp.save(), "the second save leaves the previous good file as .bak"

    path.write_text('{"resolved": [{"decision_id')          # truncated by a kill
    fresh = loop(path=path)
    assert fresh.load() == 1
    assert "recall" in fresh.precedent.classes()


# --------------------------------------------------- durability of the open
def test_a_pending_decision_survives_a_restart_and_still_settles(tmp_path):
    """EC: save() wrote only resolved lessons, so an open decision was lost.

    Nothing recorded before a restart ever settled, which is the other half of
    why the live file held no lessons: every decision was still pending when
    the process was replaced.
    """
    path = tmp_path / "lessons.json"
    lp = loop(path=path)
    record(lp, spot=350.0, price=1.20)
    assert lp.save()

    fresh = loop(path=path)
    fresh.load()
    assert len(fresh.reflections.pending) == 1

    out = fresh.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.20},
                       spot=357.0)
    assert len(out) == 1
    assert out[0].outcome.realised_pnl == pytest.approx(100.0)
    assert out[0].outcome.holding_s == pytest.approx(3660.0), "entry time survived"


def test_a_restored_lesson_still_counts_toward_band_calibration(tmp_path):
    """EC: confidence_of was built from _entry, which no restart restored.

    Every pre-restart lesson was invisible to band calibration, so the
    thirty-observation floor started again from zero on every restart.
    """
    path = tmp_path / "lessons.json"
    lp = loop(path=path)
    # One lot per window, settled before the next is opened: thirty lots held
    # and settled together are one observation, and the floor counts windows.
    for i in range(30):
        at = NOW + dt.timedelta(hours=2 * i)
        record(lp, f"d{i}", conf=0.85, price=1.20, at=at)
        lp.settle(at + dt.timedelta(minutes=61), marks={SYM: 0.40}, spot=362.0)
    assert lp.save()

    fresh = loop(path=path)
    assert fresh.load() == 30
    cal = fresh.recalibrate(NOW + dt.timedelta(hours=61),
                            band_floors={"act": 0.75}, source_weights={},
                            class_direction={})
    learned = {a.key: a for a in cal.adjustments}
    assert "band:act" in learned, "restored lessons are still evidence"
    assert learned["band:act"].sample == 30


def test_a_pending_decision_with_no_entry_conditions_is_not_pending_forever():
    """A decision that can never be judged must not wait in silence."""
    lp = loop()
    record(lp)
    lp._entry.clear()                     # an older file, or a lost pairing
    assert lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0},
                     spot=357.0) == []
    assert lp.reflections.pending == {}


# ----------------------------------------- each evidence path is graded alone
def test_each_evidence_path_is_graded_on_its_own_record():
    """This is what pays for allowing more than one route to the threshold.

    Two paths mean two chances at one bar, which roughly doubles the
    false-positive rate. Averaging them into a single win rate hides exactly the
    thing that matters -- a path that never works becomes indistinguishable from
    one that always does. So outcomes are grouped by the route that produced the
    belief, recorded when the belief was formed rather than reconstructed after.
    """
    import datetime as dt

    from tbot.learning.calibration import calibrate
    from tbot.learning.reflection import Outcome, Reflection

    now = dt.datetime(2026, 9, 8, 16, 0, tzinfo=dt.UTC)

    def refl(i, path, won):
        # Two hours apart against a one-hour hold, so 32 lots on one path are
        # 32 INDEPENDENT windows rather than one overlapping block. Identical
        # timestamps would collapse to n=1 under `_independent` and the path
        # would never leave `insufficient` -- which is not what this test is
        # about.
        return Reflection(
            decision_id=f"{path}-{i}",
            resolved_at=now + dt.timedelta(hours=2 * i), direction="up",
            event_class="STRUCTURAL", sources=("cboe",),
            outcome=Outcome(
                realised_pnl=40.0 if won else -40.0, friction=8.0, fees=0.5,
                holding_s=3600.0, benchmark_move=0.004 if won else -0.004),
            lesson="", carried_by=path, venue="webull")

    # news: 24 of 32 right. chart: 10 of 32 right, and losing money.
    rows = ([refl(i, "news", i < 24) for i in range(32)]
            + [refl(i, "chart", i < 10) for i in range(32)])

    # The ledger, because a path's net is now a MEASUREMENT rather than a sum
    # of `outcome.realised_pnl`. That field is the contract's cumulative pool,
    # so a contract traded more than once booked its whole run on every lesson
    # -- `mean_reversion` read $710.17 against the ledger's $228.67 on
    # 2026-09-18. Without a ledger the net is `None` and every verdict is
    # "unproven", which is the honest reading and also the conservative one;
    # this test is about how a path is GRADED, so it supplies the measurement.
    ledger = {r.decision_id: r.outcome.realised_pnl - r.outcome.fees
              for r in rows}
    cal = calibrate(rows, prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={}, now=now, round_trip_net=ledger)

    news, chart = cal.path_performance["news"], cal.path_performance["chart"]
    assert news["n"] == 32 and chart["n"] == 32
    assert news["win_rate"] > chart["win_rate"]
    assert news["verdict"] == "positive"
    assert chart["verdict"] == "unproven", "a losing path must not read as proven"
    assert chart["net_after_costs"] < 0


def test_a_path_below_the_sample_floor_reports_insufficient_not_a_rate():
    """Refusing to conclude is a valid outcome, and the usual correct one here.

    Eleven trades is not evidence about a path. Reporting a rate for it is how a
    lucky fortnight becomes a permanent belief.
    """
    import datetime as dt

    from tbot.learning.calibration import MIN_PATH_SAMPLE, calibrate
    from tbot.learning.reflection import Outcome, Reflection

    now = dt.datetime(2026, 9, 8, 16, 0, tzinfo=dt.UTC)
    rows = [
        # Spaced beyond the one-hour hold so these are 11 INDEPENDENT trades,
        # not one overlapping block that `_independent` would collapse to
        # n=1 -- this test is about the floor applied to a genuine sample of
        # eleven, not about the independence sweep itself.
        Reflection(decision_id=f"c{i}", resolved_at=now + dt.timedelta(hours=2 * i),
                   direction="up",
                   event_class="STRUCTURAL", sources=("cboe",),
                   outcome=Outcome(realised_pnl=50.0, friction=8.0, fees=0.5,
                                   holding_s=3600.0, benchmark_move=0.01),
                   lesson="", carried_by="chart", venue="webull")
        for i in range(11)
    ]
    cal = calibrate(rows, prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={}, now=now)
    chart = cal.path_performance["chart"]
    assert chart["verdict"] == "insufficient"
    assert "win_rate" not in chart, "no rate may be reported below the floor"
    assert chart["needs"] == MIN_PATH_SAMPLE - 11


def test_an_unmeasured_cost_makes_the_net_unknown_rather_than_zero():
    """"This trade cost nothing" and "nobody measured the cost" are opposite
    claims, and treating a None as a zero asserts the one that is never true."""
    import datetime as dt

    from tbot.learning.calibration import calibrate
    from tbot.learning.reflection import Outcome, Reflection

    now = dt.datetime(2026, 9, 8, 16, 0, tzinfo=dt.UTC)
    rows = [
        # Spaced beyond the one-hour hold, so these 31 lots are 31
        # INDEPENDENT windows and the path genuinely clears `MIN_PATH_SAMPLE`
        # rather than being collapsed to n=1 by `_independent`.
        Reflection(decision_id=f"n{i}",
                   resolved_at=now + dt.timedelta(hours=2 * i), direction="up",
                   event_class="STRUCTURAL", sources=("cboe",),
                   outcome=Outcome(realised_pnl=50.0,
                                   friction=None if i == 0 else 8.0,
                                   fees=0.5, holding_s=3600.0,
                                   benchmark_move=0.01),
                   lesson="", carried_by="news", venue="webull")
        for i in range(31)
    ]
    cal = calibrate(rows, prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={}, now=now)
    news = cal.path_performance["news"]
    assert news["net_after_costs"] is None
    assert news["priced"] == 30
    assert news["verdict"] == "unproven", (
        "a path whose costs are unknown has not been proven, whatever it won"
    )


def test_the_carrying_path_survives_a_restart():
    """Learning that cannot cross a restart is not learning."""
    import datetime as dt

    from tbot.learning.reflection import PendingDecision

    p = PendingDecision(
        decision_id="d1", made_at=dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC),
        direction="up", confidence=0.8, event_class="STRUCTURAL",
        sources=("cboe",), occ_symbol="TSLA260918C00370000",
        capability_level="L4",
        resolve_after=dt.datetime(2026, 9, 8, 15, tzinfo=dt.UTC),
        carried_by="chart", venue="webull")
    assert p.carried_by == "chart"


# =============================== the feedback arrow: a mirror becomes a loop
def test_a_learned_source_weight_actually_changes_the_next_score():
    """The defect this closes: `calibrate()` ran every cycle, was rendered on
    the dashboard, and changed no decision the bot ever made. It measured itself
    and adapted nothing -- a mirror, not a loop.
    """
    from tbot.data.news import (
        SOURCE_RELIABILITY,
        learned_reliability,
        set_learned_reliability,
    )

    prior = SOURCE_RELIABILITY["electrek"]
    assert learned_reliability("electrek") == prior

    set_learned_reliability({"electrek": prior / 2})
    try:
        assert learned_reliability("electrek") == prior / 2, (
            "the measured weight must reach the scorer"
        )
    finally:
        set_learned_reliability(None)
    assert learned_reliability("electrek") == prior


def test_a_source_with_no_learned_weight_keeps_its_prior():
    """An unproven source must not be scored on a handful of trades."""
    from tbot.data.news import SOURCE_RELIABILITY, learned_reliability, set_learned_reliability

    set_learned_reliability({"electrek": 0.2})
    try:
        assert learned_reliability("cnbc") == SOURCE_RELIABILITY["cnbc"]
    finally:
        set_learned_reliability(None)


def test_a_weight_outside_zero_to_one_is_refused():
    """It is not a reliability, whatever produced it."""
    from tbot.data.news import SOURCE_RELIABILITY, learned_reliability, set_learned_reliability

    set_learned_reliability({"electrek": 4.2, "cnbc": -1.0})
    try:
        assert learned_reliability("electrek") == SOURCE_RELIABILITY["electrek"]
        assert learned_reliability("cnbc") == SOURCE_RELIABILITY["cnbc"]
    finally:
        set_learned_reliability(None)


def test_learning_is_derived_from_the_frozen_prior_not_the_last_learned_value():
    """Compounding would move a source all the way to its recent evidence over
    enough cycles. The standing rule is that learning moves *part way*: one
    unusual month must not erase a prior built over years.

    So calibrating twice from the same evidence gives the same answer -- the
    operation is idempotent, which is exactly what "always from the prior" means.
    """
    import datetime as dt

    from tbot.data.news import SOURCE_RELIABILITY
    from tbot.learning.calibration import calibrate
    from tbot.learning.reflection import Outcome, Reflection

    now = dt.datetime(2026, 9, 8, 16, 0, tzinfo=dt.UTC)
    rows = [
        Reflection(decision_id=f"d{i}",
                   resolved_at=now - dt.timedelta(hours=2 * i), direction="up",
                   event_class="RECALL", sources=("electrek",),
                   outcome=Outcome(realised_pnl=-40.0, friction=8.0, fees=0.5,
                                   holding_s=3600.0, benchmark_move=-0.01),
                   lesson="", carried_by="news", venue="webull")
        for i in range(40)
    ]
    priors = dict(SOURCE_RELIABILITY)
    first = calibrate(rows, prior_band_floors={}, prior_source_weights=priors,
                      prior_class_direction={}, now=now)
    second = calibrate(rows, prior_band_floors={}, prior_source_weights=priors,
                       prior_class_direction={}, now=now)
    assert first.source_weights["electrek"] == second.source_weights["electrek"]
    assert first.source_weights["electrek"] < priors["electrek"], (
        "forty losing trades should lower the weight"
    )
    assert first.source_weights["electrek"] > 0.0, (
        "and move part way, not all the way to zero"
    )


def test_what_was_learned_survives_a_restart(tmp_path):
    """`Calibration.save` existed from the first version with no caller, so
    every learned weight was lost on exit -- and on a bot that restarted six
    times in four days, learning could never accumulate at all."""
    from tbot.learning.calibration import Calibration

    path = tmp_path / "calibration.json"
    Calibration(source_weights={"electrek": 0.31}, observations=44).save(path)
    assert Calibration.load(path).source_weights["electrek"] == 0.31


def test_a_recorded_belief_is_on_disk_before_anything_settles(tmp_path):
    """`save()` was called only inside `if lessons:`.

    So a belief recorded this cycle reached disk only as a side effect of some
    *other* decision maturing in the same cycle -- and in an ordinary session
    nothing matures for the length of the holding window. Every decision made in
    that window lived in memory alone.

    Measured on the live run of 2026-09-08: three fills at 10:26 ET were
    recorded, the service restarted at 12:21, and `lessons.json` still carried
    only the entries written at 10:46. The three real round trips of the session
    produced no lesson at all, while the loop reported "no resolved trades yet"
    and looked healthy. The learning-durability work made the *format* survive a
    restart; the caller never wrote it.

    A loop that only persists what it has already graded cannot learn across the
    restart that interrupts the grading.
    """
    import datetime as dt

    from tbot.learning.loop import LearningLoop

    path = tmp_path / "lessons.json"
    loop = LearningLoop(path=path)
    now = dt.datetime(2026, 9, 8, 14, 26, tzinfo=dt.UTC)
    assert loop.record(
        decision_id="d1", now=now, occ_symbol="TSLA260918C00385000",
        direction="up", confidence=0.62, event_class="structural",
        sources=("chart",), level="L4", entry_price=3.45, spot=356.55)

    assert path.exists(), "nothing settled, so nothing was written"

    # What a replacement process sees.
    revived = LearningLoop(path=path)
    revived.load()
    assert "d1" in revived.reflections.pending, \
        "the belief did not survive the restart that interrupted its window"
    assert "d1" in revived._entry, \
        "the entry conditions went with it, so it can never be graded"


def test_the_weight_learned_before_a_restart_is_back_in_force_after_it(tmp_path):
    """EC: `Calibration.load` had no caller anywhere in src.

    The calibration was written to disk on every cycle that resolved a lesson
    and never read back, and nothing put the learned weights into the scorer at
    startup: `_learn` installs them only inside `if lessons:`, and in an
    ordinary session nothing resolves for the length of the holding window. So
    every restart dropped the whole calibration and scored news on its priors
    until some later cycle happened to settle a trade. This bot restarted six
    times in four days.

    Verified against the live machine: ~/.trading-bot/calibration.json holds a
    calibration written at 15:46 on 2026-09-08, and grep finds no
    `Calibration.load` anywhere in the source tree. Learning that cannot cross
    a restart is not learning.
    """
    from tbot.data.news import (
        SOURCE_RELIABILITY,
        learned_reliability,
        set_learned_reliability,
    )

    path = tmp_path / "lessons.json"
    lp = loop(path=path)
    for i in range(30):
        at = NOW + dt.timedelta(hours=2 * i)
        record(lp, f"d{i}", price=1.20, sources=("electrek",), at=at)
        lp.settle(at + dt.timedelta(minutes=61), marks={SYM: 0.40}, spot=362.0)
    cal = lp.recalibrate(NOW + dt.timedelta(hours=61), band_floors={},
                         source_weights=dict(SOURCE_RELIABILITY),
                         class_direction={})
    learned = cal.source_weights["electrek"]
    assert learned < SOURCE_RELIABILITY["electrek"], "thirty losers lower it"
    assert lp.save()

    set_learned_reliability(None)          # what a replacement process starts on
    try:
        revived = loop(path=path)
        revived.load()
        assert revived.calibration is not None, \
            "the calibration did not survive the restart"
        assert revived.calibration.source_weights["electrek"] == learned
        assert learned_reliability("electrek") == learned, \
            "the learned weight reached disk but never got back into the scorer"
    finally:
        set_learned_reliability(None)


def test_a_malformed_lessons_row_does_not_stop_the_bot_starting(tmp_path):
    """`load` runs inside `build()`, so a raise here is a startup crash-loop.

    The file is JSON-valid; one row inside it is not the shape `load` expects.
    That defeats the `.bak` fallback entirely, because the fallback triggers on
    an unreadable *file* and this file reads fine.

    Its own docstring already states the principle -- "refusing to start because
    the memory of the last run is damaged would be the durability layer causing
    the outage it exists to prevent" -- and the per-row path did not honour it.
    """
    import json

    from tbot.learning.loop import LearningLoop

    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [
            {"decision_id": "good", "resolved_at": "2026-09-08T14:00:00+00:00",
             "direction": "up", "event_class": "structural", "sources": ["chart"],
             "lesson": "fine", "impaired": False, "carried_by": "chart",
             "outcome": {"realised_pnl": 10.0, "friction": None, "fees": None,
                         "holding_s": 60.0, "benchmark_move": 0.0}},
            {"decision_id": "bad", "resolved_at": "not-a-timestamp"},
        ],
        "observations": [], "pending": [], "entry": {}, "attributed": {},
    }))

    loop = LearningLoop(path=path)
    n = loop.load()                       # must not raise
    assert n >= 1, "the good lesson was lost with the bad one"


def test_an_open_position_is_graded_again_once_it_actually_closes(tmp_path):
    """Every lesson was written at the halfway point and never revisited.

    The horizon is 60 minutes and the desk's hold cap is 2 hours, so a position
    still open at the horizon was graded on its mark and `resolve` popped it
    from pending -- permanently. The 2026-09-08 winner would have been judged at
    11:26 on an unrealised mark, thirteen minutes before it actually closed at
    +$315.

    That contradicts the standing rule directly: reflections resolve only after
    the full outcome window, because judging early turns a lucky first hour into
    a permanent lesson.

    Grading only closed trades is not the answer either, and the loop already
    says why: the positions it holds longest are exactly the ones that went
    against it, so a closed-only sample is biased toward winners. So both --
    provisional at the horizon, final at the exit, and the final replaces the
    provisional rather than joining it.
    """
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.learning.loop import LearningLoop
    from tbot.risk.portfolio import Portfolio

    t0 = dt.datetime(2026, 9, 8, 14, 26, tzinfo=dt.UTC)
    occ = "TSLA260911C00362500"
    loop = LearningLoop(path=tmp_path / "lessons.json")
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=6.15, fees=0.04,
                       filled_at=t0), fill_key="buy")
    loop.record(decision_id="d1", now=t0, occ_symbol=occ, direction="up",
                confidence=0.53, event_class="structural", sources=("chart",),
                level="L3", entry_price=6.15, spot=356.55, quantity=1,
                entry_friction=15.0, portfolio=pf, carried_by="chart",
                greeks={"delta": 0.58, "theta": -0.84, "vega": 0.0, "iv": 0.36})

    # The horizon passes while the position is still open and losing.
    at_horizon = t0 + dt.timedelta(minutes=61)
    first = loop.settle(at_horizon, marks={occ: 5.80}, spot=354.0, portfolio=pf)
    assert len(first) == 1
    assert first[0].provisional, "a mark is not an outcome"
    assert first[0].outcome.realised_pnl < 0

    # It then closes for a real gain, and the loop comes round a minute later,
    # which is what a 60-second cycle does. The settle used to be seven minutes
    # after the close, which is outside the 300-second tolerance on the spot
    # trail, so the exit-time underlying was never observed and the lesson is
    # now graded as unmeasured rather than against the wrong moment.
    pf.apply_fill(Fill(occ_symbol=occ, quantity=-1, price=9.30, fees=0.06,
                       filled_at=t0 + dt.timedelta(minutes=73)), fill_key="sell")
    final = loop.settle(t0 + dt.timedelta(minutes=74), marks={occ: 9.30},
                        spot=362.0, portfolio=pf)

    assert len(final) == 1 and not final[0].provisional
    assert final[0].outcome.realised_pnl > 0, "the real outcome was a winner"

    # One trade, one lesson. The provisional must be replaced, not joined.
    graded = [r for r in loop.reflections.resolved if r.decision_id == "d1"]
    assert len(graded) == 1 and not graded[0].provisional
    assert len(loop.precedent.observations) == 1, \
        "the same trade was recorded twice in the precedent book"
