"""The learning loop's last defects, each guarded by the mistake it made.

Every test here is named after something that reached working code. Three of
them are the same failure mode in different clothes: a number nobody measured
being written into the record as though it had been.
"""
import datetime as dt
from pathlib import Path

import pytest

from tbot.broker.base import Fill
from tbot.learning.loop import LearningLoop
from tbot.risk.portfolio import Portfolio

NOW = dt.datetime(2026, 9, 14, 13, 47, 29, tzinfo=dt.UTC)
SYM = "TSLA260916C00385000"


def loop(**kw):
    return LearningLoop(horizon_min=60, **kw)


def record(lp, did="d1", *, spot=367.4676, price=1.22, portfolio=None,
           cls="opening_drive", at=NOW):
    return lp.record(decision_id=did, now=at, occ_symbol=SYM, direction="up",
                     confidence=0.55, event_class=cls, sources=("cnbc",),
                     level="L4", entry_price=price, spot=spot,
                     portfolio=portfolio)


def fill(qty, price, *, ts=NOW, fees=0.65, spread=0.10) -> Fill:
    return Fill(occ_symbol=SYM, quantity=qty, price=price, fees=fees,
                filled_at=ts, spread_at_fill=spread)


# ---------------------------------------- the exit spot across a restart
def test_a_restart_inside_the_horizon_does_not_measure_a_lesson_to_the_wrong_hour(
        tmp_path: Path):
    """EC: the exit spot lived only in memory, so a restart replaced it.

    Verified arithmetically against the live ledger. TSLA260916C00385000 was
    entered 2026-09-14T13:47:29Z at $1.22 on a spot of 367.4676 and stopped out
    at 13:52:30Z -- 300.9 seconds, five minutes. The service restarted at 10:42
    ET, which emptied `_spots`. The reflection resolved at 14:47:47Z, `_spot_at`
    found nothing within its 300-second tolerance of the exit and returned the
    *caller's current* spot, 357.9353. (367.4676 -> 357.9353) / 367.4676 =
    -0.0259406380, byte for byte the `benchmark_move` stored in lessons.json.
    The move over the five minutes the position was actually on was
    367.4676 -> 362.1530, i.e. -1.446%.

    So the precedent book -- "the record the next trade of this class is judged
    against" -- was handed {opening_drive, move -2.59%, horizon_minutes 5}: a
    number measured over an hour, filed under a five-minute window, with
    nothing in the row saying the two windows differ.
    """
    path = tmp_path / "lessons.json"
    pf = Portfolio(starting_cash=500.0)
    lp = LearningLoop(horizon_min=60, path=path)
    pf.apply_fill(fill(1, 1.22))
    record(lp, portfolio=pf, spot=367.4676)

    exit_at = NOW + dt.timedelta(seconds=301)
    pf.apply_fill(fill(-1, 0.90, ts=exit_at))
    # The cycle that sees the exit. Nothing matures; the loop simply knows
    # where the stock was, which is the whole point of the trail.
    assert lp.settle(exit_at, marks={}, spot=362.1530, portfolio=pf) == []

    # The service is replaced. `_spots` is memory only and is gone.
    after = LearningLoop(horizon_min=60, path=path)
    after.load()
    assert after._spots == [], "the trail does not survive, and need not"

    out = after.settle(NOW + dt.timedelta(minutes=60, seconds=18),
                       marks={}, spot=357.9353, portfolio=pf)
    assert out, "the decision must still settle"
    move = out[0].outcome.benchmark_move
    assert move == pytest.approx((362.1530 - 367.4676) / 367.4676, abs=1e-9), (
        f"the five minutes the position was on, not the hour the loop took to "
        f"come round; got {move}"
    )
    obs = after.precedent.observations[-1]
    assert obs.horizon_minutes == 5
    assert obs.move == pytest.approx(move)


def test_a_window_that_cannot_be_established_is_recorded_as_unmeasured_not_as_zero():
    """EC: `_spot_at` fell back to the caller's current spot, silently.

    When the trail has nothing within tolerance of the exit there is no honest
    answer, and the fallback was the exact behaviour the guard above it was
    written to replace. An unmeasured window must read as unmeasured -- the
    convention `_friction_of` already uses, where "a lesson that says the trade
    was free is worse than one that says the cost was not measured" -- and an
    observation whose window cannot be established must not enter the precedent
    book at all.
    """
    pf = Portfolio(starting_cash=500.0)
    lp = loop()
    pf.apply_fill(fill(1, 1.22))
    record(lp, portfolio=pf, spot=367.4676)
    # The exit happens while the process is down: no cycle ever sees a spot
    # anywhere near it.
    pf.apply_fill(fill(-1, 0.90, ts=NOW + dt.timedelta(seconds=301)))

    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=357.9353,
                    portfolio=pf)
    assert out
    assert out[0].outcome.benchmark_move is None, (
        "no spot within tolerance of the exit means the window is unknown, and "
        "unknown is not the spot an hour later"
    )
    assert lp.precedent.observations == [], (
        "a move whose window cannot be established is not evidence about the "
        "event class; it must not be filed as though it were"
    )


# ------------------------------------------------ the calibrator's sources
def test_a_source_the_calibrator_has_no_prior_for_is_refused_not_invented_at_030():
    """EC: `prior_source_weights.get(source, 0.30)` manufactured sources.

    The live writer passes the five confidence-factor NAMES as a reflection's
    sources -- ('chart','data','flow','news','precedent') -- so at thirty
    observations the calibrator took a prior of 0.30 for a "source" called
    flow, moved a third of the way toward the measured hit rate, wrote
    "source:flow: raised from 0.30 to 0.42 on 34 observations", and
    `set_learned_reliability` installed it. The dashboard then reported five
    learned adjustments while not one of the five named a news source, and
    reuters_business sat at its untested 0.80 for the life of the system.

    A weight learned for a name that has no prior is by construction not a
    source. Refusing it fails visibly instead of producing a plausible number.
    """
    from tbot.data.news import SOURCE_RELIABILITY
    from tbot.learning.calibration import MIN_SOURCE_SAMPLE, calibrate
    from tbot.learning.reflection import Outcome, Reflection

    now = dt.datetime(2026, 9, 8, 16, 0, tzinfo=dt.UTC)
    rows = [
        Reflection(decision_id=f"d{i}", resolved_at=now, direction="up",
                   event_class="opening_drive",
                   sources=("chart", "data", "flow", "news", "precedent"),
                   outcome=Outcome(realised_pnl=40.0 if i < 18 else -40.0,
                                   friction=8.0, fees=0.5, holding_s=3600.0),
                   lesson="", carried_by="news")
        for i in range(MIN_SOURCE_SAMPLE)
    ]
    cal = calibrate(rows, prior_band_floors={},
                    prior_source_weights=dict(SOURCE_RELIABILITY),
                    prior_class_direction={}, now=now)

    assert set(cal.source_weights) <= set(SOURCE_RELIABILITY), (
        "every key the calibrator publishes must be a source it had a prior "
        f"for; extra: {set(cal.source_weights) - set(SOURCE_RELIABILITY)}"
    )
    assert not [a for a in cal.adjustments if a.key.startswith("source:")], (
        "no adjustment may be written about a name that is not a source"
    )
    assert cal.refused_sources, "and the refusal has to be visible, not silent"


def test_a_real_source_with_a_prior_is_still_calibrated():
    """The refusal above must not disable source learning outright."""
    from tbot.data.news import SOURCE_RELIABILITY
    from tbot.learning.calibration import MIN_SOURCE_SAMPLE, calibrate
    from tbot.learning.reflection import Outcome, Reflection

    now = dt.datetime(2026, 9, 8, 16, 0, tzinfo=dt.UTC)
    rows = [
        Reflection(decision_id=f"d{i}",
                   resolved_at=now - dt.timedelta(hours=2 * i), direction="up",
                   event_class="RECALL", sources=("electrek",),
                   outcome=Outcome(realised_pnl=-40.0, friction=8.0, fees=0.5,
                                   holding_s=3600.0),
                   lesson="", carried_by="news")
        for i in range(MIN_SOURCE_SAMPLE)
    ]
    cal = calibrate(rows, prior_band_floors={},
                    prior_source_weights=dict(SOURCE_RELIABILITY),
                    prior_class_direction={}, now=now)
    assert cal.source_weights["electrek"] < SOURCE_RELIABILITY["electrek"]
    assert not cal.refused_sources


# ----------------------------------------------------- the precedent book
def test_a_precedent_made_only_of_trades_the_bot_chose_may_not_raise_a_score():
    """EC: the book holds only the instances the bot traded, and then boosts.

    `PrecedentBook.record` has exactly one caller -- the tail of `settle`, after
    a FINAL grade -- so an instance of a class the bot classified and declined
    is never observed. The book cannot answer "how has this kind of news moved
    the stock"; it answers "on the occasions I traded this class, how did the
    stock move", which is a statement about the bot's own selection. Once
    `observed_effective` reached thirty, `_precedent_factor` multiplied the next
    matching contract's confidence by up to 1.15 -- and the six real trades
    scored 0.5264-0.5500 against a 0.44 bar, so 15% of the product is decisive.
    The evidence raising the score had been selected by the score.
    """
    from tbot.learning.precedent import MoveObservation, PrecedentBook

    book = PrecedentBook()
    book.record_many([
        MoveObservation(at=NOW - dt.timedelta(hours=i), event_class="recall",
                        move=+0.02, horizon_minutes=60, traded=True)
        for i in range(30)
    ])
    p = book.lookup("recall")
    assert p.direction == "up" and p.trustworthy, "the setup, not the finding"
    assert p.confidence_adjustment == 1.0, (
        "a book made only of the trades the bot took may inform an operator; "
        "it may not raise the score that chose them"
    )
    assert "chose to trade" in p.describe()


def test_a_precedent_pooled_over_incomparable_windows_may_not_raise_a_score():
    """EC: the window was chosen by the outcome, and then pooled anyway.

    `horizon_minutes=max(1, round(holding_s / 60.0))` is the realised hold, and
    the hold ends when the symmetric target or stop fires -- so a large move
    exits fast and a flat tape runs to the cap. The live holds already span
    301s to 6,639s, a factor of 22. `lookup` pooled every row's move regardless
    and reported the median of the horizons as though one number described them.
    """
    from tbot.learning.precedent import MoveObservation, PrecedentBook

    book = PrecedentBook()
    # Untraded rows, so the self-selection gate is not what fires here.
    book.record_many([
        MoveObservation(at=NOW - dt.timedelta(hours=i), event_class="recall",
                        move=+0.02, horizon_minutes=5 if i % 2 else 111)
        for i in range(30)
    ])
    p = book.lookup("recall")
    assert p.direction == "up" and p.trustworthy, "the setup, not the finding"
    assert not p.horizons_comparable
    assert p.confidence_adjustment == 1.0, (
        "a median over windows that differ by a factor of 22 describes none of "
        "them, and must not be worth 15% of a contract's confidence"
    )
    assert "5m-111m" in p.describe(), "the operator has to see the spread"


def test_a_precedent_over_one_window_of_unselected_rows_still_raises_a_score():
    """The two tightenings above must not disable the feature outright."""
    from tbot.learning.precedent import MoveObservation, PrecedentBook

    book = PrecedentBook()
    book.record_many([
        MoveObservation(at=NOW - dt.timedelta(hours=i), event_class="recall",
                        move=+0.02, horizon_minutes=60, traded=False)
        for i in range(30)
    ])
    p = book.lookup("recall")
    assert p.horizons_comparable
    assert p.confidence_adjustment > 1.0


def test_a_row_written_before_the_traded_flag_existed_reads_as_traded(tmp_path: Path):
    """Every row the book already holds was written by `settle`, after a fill.

    Reading an older row as untraded would let the history the defect produced
    be the very evidence that unlocks the boost the defect made unsafe.
    """
    import json

    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [], "pending": [], "entry": {},
        "observations": [
            {"at": (NOW - dt.timedelta(hours=i)).isoformat(),
             "event_class": "recall", "move": 0.02, "horizon_minutes": 60,
             "observed": True, "note": ""}
            for i in range(30)
        ],
    }))
    lp = LearningLoop(horizon_min=60, path=path)
    lp.load()
    p = lp.precedent.lookup("recall")
    assert p.confidence_adjustment == 1.0
