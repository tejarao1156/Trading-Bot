"""``tbot.compute.kronos_forecast.forecast`` never sees a future bar, never raises, and
never invents a confidence Kronos does not produce.

Each test is named after the mistake it would catch. No test here imports torch or the
vendored Kronos model code: every case uses a ``FakePredictor`` double satisfying
``SupportsPredict``, so this file (and the module it tests) runs on a host with no
``torch`` installed at all -- exactly the property ``kronos_forecast.py``'s own
docstring claims.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
from zoneinfo import ZoneInfo

import pytest

from tbot.compute.kronos_forecast import (
    MIN_CONTEXT_BARS,
    KronosReading,
    forecast,
)
from tbot.data.bars import Bar

ET = ZoneInfo("America/New_York")
ONE_MIN = dt.timedelta(minutes=1)


def et(y: int, m: int, d: int, h: int, mi: int) -> dt.datetime:
    return dt.datetime(y, m, d, h, mi, tzinfo=ET)


def bars_ending_at(last_open: dt.datetime, count: int, start_close: float = 400.0) -> list[Bar]:
    """``count`` consecutive, well-formed 1-minute bars, the last one OPENING at
    ``last_open``. Deterministic, gently walking price."""
    out = []
    px = start_close
    for i in range(count):
        ts = last_open - ONE_MIN * (count - 1 - i)
        px += 0.01
        out.append(Bar(ts=ts, open=px, high=px + 0.05, low=px - 0.05, close=px, volume=1000.0))
    return out


class FakePredictor:
    """Records exactly what it was asked, and returns a scripted forecast path."""

    def __init__(self, device: str = "cpu", forecast_closes: list[float] | None = None):
        self.device = device
        self._forecast_closes = forecast_closes
        self.calls: list[dict] = []

    def predict(self, *, df, x_timestamp, y_timestamp, pred_len, T, top_p, sample_count):
        import pandas as pd

        self.calls.append({"df": df.copy(), "x_timestamp": x_timestamp.copy(),
                           "y_timestamp": y_timestamp.copy(), "pred_len": pred_len,
                           "T": T, "top_p": top_p, "sample_count": sample_count})
        closes = self._forecast_closes
        if closes is None:
            last = float(df["close"].iloc[-1])
            closes = [last] * pred_len
        return pd.DataFrame({"open": closes, "high": closes, "low": closes, "close": closes,
                             "volume": [0.0] * pred_len, "amount": [0.0] * pred_len},
                            index=list(y_timestamp))


class RaisingPredictor:
    device = "cpu"

    def predict(self, **kwargs):
        raise RuntimeError("the model blew up (simulated OOM)")


# --------------------------------------------------------------- point-in-time gating
def test_kronos_forecast_never_sees_a_future_bar():
    """The single most important correctness property (CLAUDE.md section 5): a bar
    timestamped at or after the forecast instant must never reach the model, even if
    a buggy caller hands it over directly."""
    now = et(2026, 10, 27, 10, 0)
    good = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS + 5)
    # A "future" bar: opens exactly at `now` (so it closes at now+1, strictly after
    # `now`), with a price nothing else in the series uses, so it is easy to spot if
    # it leaks through. (A bar opening at now-1min, closing exactly AT now, is already
    # the last element of `good` -- the codebase's own convention, matching
    # `BarBook.load_bars(..., as_of=now)`'s `final_at <= as_of`, is inclusive of a bar
    # that closes in the same instant the forecast is made.)
    poisoned_price = 999999.0
    future_bar = Bar(ts=now, open=poisoned_price, high=poisoned_price, low=poisoned_price,
                     close=poisoned_price, volume=1.0)
    bars = [*good, future_bar]

    predictor = FakePredictor()
    reading = forecast(bars, now=now, horizon_minutes=5, predictor=predictor)

    assert reading.error is None, reading.error
    assert predictor.calls, "predict() was never called"
    call = predictor.calls[0]
    assert poisoned_price not in call["df"]["open"].tolist()
    assert poisoned_price not in call["df"]["close"].tolist()
    assert all(ts < now for ts in call["x_timestamp"])
    assert reading.context_to < now
    assert reading.context_to + ONE_MIN <= now


def test_kronos_forecast_future_bar_absent_even_when_it_is_the_only_new_one():
    """A single extra bar stamped at `now` must not change the reported context count
    versus the same call without it -- proves the filter, not merely that SOME bars
    got through."""
    now = et(2026, 10, 27, 10, 0)
    good = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS)
    predictor_a = FakePredictor()
    reading_a = forecast(good, now=now, horizon_minutes=5, predictor=predictor_a)

    future_bar = Bar(ts=now, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0)
    predictor_b = FakePredictor()
    reading_b = forecast([*good, future_bar], now=now, horizon_minutes=5, predictor=predictor_b)

    assert reading_a.context_bar_count == reading_b.context_bar_count == len(good)
    assert reading_a.context_to == reading_b.context_to


# --------------------------------------------------------------------- the sample floor
def test_kronos_reports_insufficient_below_the_context_floor():
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS - 1)
    reading = forecast(bars, now=now, horizon_minutes=5, predictor=FakePredictor())
    assert reading.error is not None and "insufficient" in reading.error
    assert reading.predicted_direction is None
    assert reading.predicted_close_pct is None


# ------------------------------------------------------------------- never raises
def test_a_kronos_predict_exception_escaped_the_forecast():
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS + 5)
    reading = forecast(bars, now=now, horizon_minutes=5, predictor=RaisingPredictor())  # must not raise
    assert reading.error is not None and "RuntimeError" in reading.error
    assert reading.predicted_direction is None


def test_a_naive_clock_was_silently_treated_as_eastern():
    now_naive = dt.datetime(2026, 10, 27, 10, 0)  # no tzinfo
    bars = bars_ending_at(et(2026, 10, 27, 9, 59), MIN_CONTEXT_BARS + 5)
    reading = forecast(bars, now=now_naive, horizon_minutes=5, predictor=FakePredictor())
    assert reading.error is not None and "timezone" in reading.error


def test_a_nonpositive_horizon_was_refused_not_guessed():
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS + 5)
    for horizon in (0, -5):
        reading = forecast(bars, now=now, horizon_minutes=horizon, predictor=FakePredictor())
        assert reading.error is not None


# --------------------------------------------------------------- no invented confidence
def test_kronos_never_invents_a_confidence_field():
    """Kronos's own predict() returns a point forecast, not a distribution
    (docs/audit/research/kronos-integration.md section 2.1, NOT VERIFIED item). No
    field named like a confidence or probability is ever set from thin air."""
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS + 5)
    reading = forecast(bars, now=now, horizon_minutes=5, predictor=FakePredictor())
    for banned in ("confidence", "probability", "certainty", "p_up", "p_down"):
        assert not hasattr(reading, banned), banned


# ------------------------------------------------------------------- direction + pct
def test_kronos_direction_matches_the_scripted_forecast():
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS + 5)
    last_close = bars[-1].close
    up_predictor = FakePredictor(forecast_closes=[last_close * 1.05] * 5)
    reading = forecast(bars, now=now, horizon_minutes=5, predictor=up_predictor)
    assert reading.predicted_direction == "up"
    assert reading.predicted_close_pct is not None and reading.predicted_close_pct > 0
    assert math.isclose(reading.predicted_close_pct, 5.0, rel_tol=1e-6)


def test_kronos_reading_carries_a_device_label():
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS + 5)
    reading = forecast(bars, now=now, horizon_minutes=5, predictor=FakePredictor(device="mps"))
    assert reading.device == "mps"


def test_kronos_reading_fields_are_frozen():
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, MIN_CONTEXT_BARS + 5)
    reading = forecast(bars, now=now, horizon_minutes=5, predictor=FakePredictor())
    assert isinstance(reading, KronosReading)
    with pytest.raises(dataclasses.FrozenInstanceError):
        reading.predicted_direction = "sideways"
