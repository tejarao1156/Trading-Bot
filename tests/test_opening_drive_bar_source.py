"""WB-C: the consumers of the Webull bar book (DESIGN-webull-bars-2026-09-27 section 7.3).

The Opening Drive is the strategy that traded all six trades on 2026-09-28, so
this file treats it as the money path. Nothing here changes what the drive does
today: every new behaviour is behind a keyword that defaults to the old one, and
`test_the_default_drive_path_moved_when_the_bar_source_arguments_arrived`
proves that against a verbatim copy of the function as it was.

Each test is named after the mistake it guards, and each was mutation-proven:
the defect reinstated, the named test watched to fail, the fix restored.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute.regime import Extension, Momentum, Regime, read_regime
from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.opening_drive import DriveReading, latest_print, read_drive
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER

DAY = dt.date(2026, 9, 8)          # an ordinary Tuesday, 09:30-16:00 Eastern


def _et(hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, hh, mm, ss, tzinfo=ET)


def _bar(ts: dt.datetime, px: float) -> Bar:
    return Bar(ts=ts, open=px, high=px, low=px, close=px, volume=100_000)


def _tape(step_min: int, *, until: dt.time, last_px: float,
          open_px: float = 100.0, label: str | None = None) -> BarSeries:
    """Flat at the open until the last bar, which closes at ``last_px``.

    The drive reads the official open and the newest print and nothing between,
    so the path is flat on purpose: the only thing that can move the answer is
    which bar is treated as the newest.
    """
    bars: list[Bar] = []
    t = _et(9, 30)
    end = _et(until.hour, until.minute)
    while t < end:
        bars.append(_bar(t, open_px))
        t += dt.timedelta(minutes=step_min)
    bars.append(_bar(end, last_px))
    return BarSeries("TSLA", label or f"{step_min}m", bars)


@pytest.fixture()
def config():
    # Pinned to the 0.30% trigger these readings were written against, ON PURPOSE (13 Oct 2026,
    # DRIVE-TRIGGER): the sentence under test says "clears +/-0.30%". What ships is
    # `tests/test_drive_trigger.py`.
    return load_config({}) | {"opening_drive_max_fires_per_day": 1,
                              "opening_drive_end_min": 28.0, **LEGACY_DRIVE_TRIGGER}


@pytest.fixture()
def session():
    s = session_for(DAY)
    assert s is not None
    return s


# --------------------------------------------------------------------------
# final_only
# --------------------------------------------------------------------------

def test_the_drive_fired_on_a_forming_bar(config, session):
    # 09:47:30. The 09:47 one-minute bar covers [09:47, 09:48) and is still
    # forming, so its close (+1%) is a price that bar has not finished making.
    # The 09:46 bar closed at 09:47:00 and is flat.
    series = _tape(1, until=dt.time(9, 47), last_px=101.0)
    series.bars[-2] = _bar(_et(9, 46), 100.0)
    now = _et(9, 47, 30)

    # Today's behaviour, kept when the switch is off: the forming bar is read.
    legacy = read_drive(now=now, series=series, config=config)
    assert legacy.fires and legacy.last == 101.0

    # Final bars only: the forming bar is dropped and the drive sees the flat
    # print of the bar that had closed.
    final = read_drive(now=now, series=series, config=config, final_only=True)
    assert not final.fires
    assert final.last == 100.0
    assert final.bar_age_s == pytest.approx(_et(9, 47, 30).timestamp()
                                            - _et(9, 46).timestamp())


def test_a_bar_that_closed_this_instant_was_treated_as_forming(config, session):
    # A bar stamped T covers [T, T+60s); at exactly T+60s it has closed. An
    # off-by-one here would delay every decision by a whole cycle.
    series = _tape(1, until=dt.time(9, 46), last_px=100.6)
    price, age, why = latest_print(series, session, _et(9, 47), max_age_s=180.0,
                                   final_only=True)
    assert (price, age, why) == (100.6, 60.0, "")
    price, _, why = latest_print(series, session, _et(9, 46, 59), max_age_s=180.0,
                                 final_only=True)
    assert price == 100.0            # the 09:45 bar; 09:46 is still forming


def test_final_only_treated_a_series_of_unknown_interval_as_final(session):
    # Which bar has closed cannot be told without the bar width. Guessing would
    # be the same-bar fill the flag exists to prevent, so the answer is "no
    # print", with the reason, and never the newest close.
    bar = _bar(_et(9, 46), 101.0)
    series = BarSeries("TSLA", "??", [bar])          # one bar: no step to infer
    price, _, why = latest_print(series, session, _et(9, 47, 30),
                                 max_age_s=780.0, final_only=True)
    assert price is None
    assert "interval" in why
    # And without final_only the old behaviour is untouched.
    price, _, _ = latest_print(series, session, _et(9, 47, 30), max_age_s=780.0)
    assert price == 101.0


def test_final_only_left_no_reason_when_every_bar_was_still_forming(session):
    series = BarSeries("TSLA", "1m", [_bar(_et(9, 47), 101.0)])
    price, age, why = latest_print(series, session, _et(9, 47, 30),
                                   max_age_s=180.0, final_only=True)
    assert price is None and age is None
    assert "closed" in why


# --------------------------------------------------------------------------
# the interval-aware age bound
# --------------------------------------------------------------------------

def test_a_thirteen_minute_old_one_minute_bar_moved_the_drive(config, session):
    # The host's settings row carries 780 s (13 minutes), sized for a five-minute
    # bar the vendor publishes while forming. Applied to a final one-minute bar
    # it would let the drive trade on a print thirteen bars old.
    assert config["opening_drive_max_bar_age_s"] == 780.0
    series = _tape(1, until=dt.time(9, 40), last_px=101.0)     # +1%, but old
    now = _et(9, 53, 30)                                       # 13.5 min later
    reading = read_drive(now=now, series=series, config=config, final_only=True)
    assert not reading.fires
    assert reading.in_window
    assert "past the 3-minute limit" in reading.why

    # Two minutes old is inside three bars and still drives.
    fresh = _tape(1, until=dt.time(9, 46), last_px=101.0)
    reading = read_drive(now=_et(9, 48), series=fresh, config=config, final_only=True)
    assert reading.fires
    assert reading.bar_age_s == 120.0

    # Four minutes old is past it.
    reading = read_drive(now=_et(9, 50), series=fresh, config=config, final_only=True)
    assert not reading.fires and "past the 3-minute limit" in reading.why


def test_the_bound_was_clamped_even_when_final_only_was_not_asked(config, session):
    # The bound follows the bar width, not the flag: a stale one-minute series
    # must not ride on the five-minute allowance.
    series = _tape(1, until=dt.time(9, 40), last_px=101.0)
    price, age, why = latest_print(series, session, _et(9, 53, 30), max_age_s=780.0)
    assert price is None and age == 13.5 * 60
    assert "past the 3-minute limit" in why


def test_the_clamp_raised_a_bound_the_operator_set_lower(session):
    # min(), not replace. A row of 120 s on a one-minute series stays 120 s.
    series = _tape(1, until=dt.time(9, 46), last_px=101.0)
    price, _, why = latest_print(series, session, _et(9, 48, 30), max_age_s=120.0,
                                 final_only=True)
    assert price is None                 # 150 s old, past the 120 s row
    assert "past the 2-minute limit" in why


def test_the_five_minute_drive_bound_changed_when_one_minute_bars_arrived(config,
                                                                            session):
    # The stockanalysis path: five-minute bars, 780 s. Three bars is 900 s, so
    # the clamp must leave it exactly where it was.
    series = _tape(5, until=dt.time(9, 40), last_px=101.0)
    inside = read_drive(now=_et(9, 52, 40), series=series, config=config)   # 12:40
    assert inside.fires
    outside = read_drive(now=_et(9, 53, 30), series=series, config=config)  # 13:30
    assert not outside.fires
    assert "13-minute limit" in outside.why
    assert "past the 3-minute" not in outside.why


# --------------------------------------------------------------------------
# the bar source named in `why`
# --------------------------------------------------------------------------

def test_the_drive_reading_did_not_say_which_feed_it_was_read_from(config):
    series = _tape(1, until=dt.time(9, 46), last_px=101.0)
    named = read_drive(now=_et(9, 47, 30), series=series, config=config,
                       final_only=True, source="webull")
    assert named.fires
    assert "on a webull 1m bar 1.5 minutes old" in named.why
    # And unnamed, the text is what it always was.
    plain = read_drive(now=_et(9, 47, 30), series=series, config=config,
                       final_only=True)
    assert "on a bar 1.5 minutes old" in plain.why
    assert "webull" not in plain.why


def test_the_source_was_lost_on_the_refusal_that_says_the_bar_is_old(config):
    # The refusal is the reading an operator sees most; it must name the feed
    # too, or "the newest bar is 13.5 minutes old" cannot be traced to a source.
    series = _tape(1, until=dt.time(9, 40), last_px=101.0)
    reading = read_drive(now=_et(9, 53, 30), series=series, config=config,
                         final_only=True, source="webull")
    assert not reading.fires
    assert "webull" in reading.why


# --------------------------------------------------------------------------
# inert until WB-D: the default path
# --------------------------------------------------------------------------

def _legacy_latest_print(series, session, now, *, max_age_s):
    """`latest_print` exactly as it was before WB-C, verbatim."""
    if series is None or not series.bars:
        return None, None, "no intraday bars"
    today = session.open.astimezone(ET).date()
    bars = [b for b in series.bars
            if b.is_regular_session and b.ts.astimezone(ET).date() == today]
    if not bars:
        return None, None, "no bars from this session"
    visible = [b for b in bars if b.ts <= now]
    if not visible:
        return None, None, ("every bar from this session is stamped after the "
                            "decision time")
    newest = max(visible, key=lambda b: b.ts)
    age = (now - newest.ts).total_seconds()
    if age > max_age_s:
        return None, age, (f"the newest bar is {age / 60:.1f} minutes old, past "
                           f"the {max_age_s / 60:.0f}-minute limit")
    return newest.close, age, ""


def test_the_default_drive_path_moved_when_the_bar_source_arguments_arrived(session):
    # The stockanalysis path passes no new argument. Sweep the shapes it can
    # meet -- every allowed bound, five-minute bars, empty, stale, future-dated
    # and other-day series -- and demand the identical triple.
    five = _tape(5, until=dt.time(9, 45), last_px=101.0)
    future = BarSeries("TSLA", "5m", [_bar(_et(9, 30), 100.0), _bar(_et(9, 50), 101.0)])
    yesterday = BarSeries("TSLA", "5m", [
        Bar(ts=_et(9, 30) - dt.timedelta(days=1), open=1, high=1, low=1, close=1,
            volume=1)])
    shapes = [None, BarSeries("TSLA", "5m", []), five, future, yesterday]
    nows = [_et(9, 46) + dt.timedelta(seconds=s) for s in range(0, 1200, 37)]
    for shape in shapes:
        for max_age in (60.0, 300.0, 780.0, 899.0, 900.0):
            for now in nows:
                assert (latest_print(shape, session, now, max_age_s=max_age)
                        == _legacy_latest_print(shape, session, now,
                                                max_age_s=max_age)), (
                    shape, max_age, now)


def test_the_default_drive_reading_changed_with_no_new_argument(config):
    # Whole readings, not just the price: what the loop actually records.
    series = _tape(5, until=dt.time(9, 45), last_px=101.0)
    reading = read_drive(now=_et(9, 47), series=series, config=config)
    assert isinstance(reading, DriveReading)
    assert reading.fires and reading.last == 101.0
    assert reading.why == ("+1.00% from the 100.00 open clears +/-0.30% "
                           "on a bar 2.0 minutes old")


# --------------------------------------------------------------------------
# Regime.source
# --------------------------------------------------------------------------

def _five_minute_series(n: int) -> BarSeries:
    start = _et(9, 30)
    bars = [_bar(start + dt.timedelta(minutes=5 * i), 100.0 + 0.01 * i)
            for i in range(n)]
    return BarSeries("TSLA", "5m", bars)


def test_the_chart_reading_did_not_say_which_feed_it_was_drawn_from():
    # 240 bars is more than a single session holds; use three days of bars so
    # the chart is readable, and read at the close of the newest.
    bars: list[Bar] = []
    for d in (dt.date(2026, 9, 2), dt.date(2026, 9, 3), dt.date(2026, 9, 4)):
        for i in range(78):
            ts = dt.datetime(d.year, d.month, d.day, 9, 30, tzinfo=ET) \
                + dt.timedelta(minutes=5 * i)
            bars.append(_bar(ts, 100.0 + len(bars) * 0.01))
    series = BarSeries("TSLA", "5m", bars)
    now = dt.datetime(2026, 9, 4, 16, 0, tzinfo=ET)

    labelled = read_regime(series, now=now, source="webull, real time")
    assert labelled.is_known
    assert labelled.source == "webull, real time"
    assert labelled.describe().endswith("from 234 five-minute bars (webull, real time)")

    unlabelled = read_regime(series, now=now)
    assert unlabelled.source is None
    assert unlabelled.describe().endswith("from 234 five-minute bars")
    assert "(" not in unlabelled.describe().split("bars")[-1]


def test_an_unreadable_chart_lost_its_source_on_the_way_out():
    # The two refusals build their own Regime; a label that survives only on the
    # success path is provenance that vanishes exactly when it is wanted.
    now = _et(11, 0)
    few = _five_minute_series(10)
    too_few = read_regime(few, now=_et(10, 30), source="webull, real time")
    assert not too_few.is_known
    assert too_few.source == "webull, real time"
    assert "webull, real time" in too_few.describe()

    stale = read_regime(_five_minute_series(10), now=now, source="webull, real time")
    assert not stale.is_known
    assert stale.source == "webull, real time"
    assert "webull, real time" in stale.describe()

    # Unlabelled, the sentence is unchanged.
    bare = read_regime(few, now=_et(10, 30))
    assert bare.source is None
    assert bare.describe() == "chart unreadable: " + bare.notes[0]


def test_adding_a_source_field_changed_how_a_regime_compares_and_builds():
    # Every existing construction is by keyword and none names `source`, so the
    # field must default, must default to None, must not displace the positional
    # slots ahead of it, and must take part in equality: two readings of the
    # same numbers from different feeds are not the same reading.
    kw = dict(momentum=Momentum.FLAT, extension=Extension.NEUTRAL, rsi=50.0,
              macd_line=0.0, macd_signal=0.0, macd_histogram=0.0, bars_used=200)
    unlabelled = Regime(**kw)             # TypeError if `source` had no default
    assert unlabelled.source is None      # not "" and not "unknown"
    labelled = Regime(**kw, source="webull, real time")
    assert labelled.source == "webull, real time"
    assert unlabelled != labelled         # fails if source is compare=False
    assert labelled != Regime(**kw, source="stockanalysis")
    assert labelled == Regime(**kw, source="webull, real time")

    # Positional order: the fields that existed before `source` keep their
    # slots, so a positional caller's `notes` is still `notes`.
    positional = Regime(Momentum.FLAT, Extension.NEUTRAL, 50.0, 0.0, 0.0, 0.0,
                        200, "up", ["a note"])
    assert positional.just_crossed == "up"
    assert positional.notes == ["a note"]
    assert positional.source is None      # fails if source was inserted earlier

    # The label reaches nothing but the wording: an unlabelled reading is
    # described exactly as before, a labelled one names its feed.
    assert unlabelled.describe().endswith("from 200 five-minute bars")
    assert labelled.describe().endswith("from 200 five-minute bars (webull, real time)")
