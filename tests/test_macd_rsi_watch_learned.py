"""TSLA's SECOND, record-only profile: ``learned_15m`` (the walk-forward study's learned CALL).

The study (``docs/audit/research/macd-rsi-learned-2026-10-18.md``) learned, out of sample 2020 to
2025, +16.3 bp a trade with an interval that spans zero (135 trades), and a loss since 2023. The
operator wants to "learn as quickly as possible", so it is recorded beside the live profile as a
shadow: 15-minute bars built from closed 1-minute bars, RSI(14) at or under 20, the MACD histogram
under zero (no turn required), ADX(14) at or over 20; exit when RSI crosses back above 50, at the
shadow target, after two hours, or at the flatten. It places no order. Each test is named after the
way it goes wrong.
"""
from __future__ import annotations

import datetime as dt
import math
import random

import pytest
from macd_rsi_watch_support import PREV, FakeQuotes, et, full_session

from tbot.compute.indicators import rsi
from tbot.data.bars import Bar
from tbot.data.watch_bars import RequestGate
from tbot.shadow_learning.compute import macd_rsi as real_core
from tbot.shadow_learning.compute import macd_rsi_watch as mw
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher
from tbot.storage.watch_log import WatchLog

DAY = dt.date(2026, 10, 19)
BASE = 400.0
ONE = dt.timedelta(minutes=1)


def _warm(ts: dt.datetime) -> float:
    return BASE + 3.0 * math.sin((ts.hour * 60 + ts.minute) / 60.0)


def _tape(segments):
    """Three flat-ish sessions, then DAY as piecewise slopes: ``[(until, change_per_15_min)]``.

    The first segment whose ``until`` is after a minute sets that minute's slope; the day starts
    from the last warm-up close, so there is no overnight gap."""
    out: list[Bar] = []
    for d in PREV:
        out += full_session(d, _warm)
    price = out[-1].close
    closes: dict[dt.datetime, float] = {}
    ts = et(DAY, 9, 30)
    while ts < et(DAY, 16, 0):
        slope = next(s for until, s in segments if until is None or ts < until)
        price += slope / 15.0
        closes[ts] = price
        ts += ONE
    return out + full_session(DAY, lambda t: closes[t])


def _falling():
    return _tape([(None, -0.5)])


def _served(bars, now):
    return [b for b in bars if b.ts + ONE <= now]


def _decide(bars, close):
    now = close + dt.timedelta(seconds=10)
    return mw.learned_decision(_served(bars, now), now,
                               profile=real_core.profile_from_config({}, "TSLA"))


def _first_signal(bars):
    for k in range(1, 26):
        close = et(DAY, 9, 30) + dt.timedelta(minutes=15 * k)
        d = _decide(bars, close)
        if d["status"] == "signal":
            return close, d
    raise AssertionError("no learned signal on a steadily falling day")


# ----------------------------------------------------------------------------- the bars
def test_a_15_minute_bar_was_built_from_a_missing_minute():
    """Same rules as the 3-, 5- and 10-minute bars: buckets are anchored on the session open, a
    bucket with a missing minute is a HOLE (never an interpolation), and a bucket that ended less
    than the grace ago is not served."""
    bars = full_session(DAY, lambda ts: 100.0)
    now = et(DAY, 11, 0, 30)
    got = mw.closed_bars(_served(bars, now), 15, now)
    assert [b.ts for b in got][:2] == [et(DAY, 9, 30), et(DAY, 9, 45)]
    assert got[-1].ts == et(DAY, 10, 45)                     # the 10:45 bar closed at 11:00
    holed = [b for b in bars if b.ts != et(DAY, 9, 50)]
    assert et(DAY, 9, 45) not in [b.ts for b in mw.closed_bars(_served(holed, now), 15, now)]
    young = et(DAY, 10, 0, 3)
    assert et(DAY, 9, 45) not in [b.ts for b in mw.closed_bars(_served(bars, young), 15, young)]
    ok = et(DAY, 10, 0, 6)
    one = mw.closed_bars(_served(bars, ok), 15, ok)
    assert one[-1].ts == et(DAY, 9, 45)
    assert one[-1].open == bars[15].open and one[-1].close == bars[29].close
    with pytest.raises(ValueError):
        mw.closed_bars(bars, 15, dt.datetime(2026, 10, 19, 11, 0))


def test_a_13_00_close_had_a_full_afternoon_of_15_minute_bars():
    day = dt.date(2026, 11, 27)                             # the day after Thanksgiving
    bars = full_session(day, lambda ts: 100.0)
    now = dt.datetime(2026, 11, 27, 13, 5, tzinfo=et(DAY, 0, 0).tzinfo)
    got = mw.closed_bars(_served(bars, now), 15, now)
    assert len(got) == 14 and (got[-1].ts.hour, got[-1].ts.minute) == (12, 45)


# --------------------------------------------------------------------------- the entry rule
def test_the_learned_rule_asked_for_a_histogram_turn():
    """The base rule needs the histogram to have just turned up; the learned one does not. On a
    steady fall the learned rule fires, and the core's rule, asked about the same moment, does
    not."""
    bars = _falling()
    close, signal = _first_signal(bars)
    r = signal["reading"]
    assert signal["side"] == "call" and r["rsi"] <= 20.0 and r["hist"] < 0.0 and r["adx"] >= 20.0
    assert signal["signal_key"].startswith("learned_15m|") and signal["signal_key"].endswith("|call")
    assert signal["closes_at"] == close and signal["slot_ts"] == close - dt.timedelta(minutes=15)
    now = close + dt.timedelta(seconds=10)
    base = real_core.evaluate_bars(_served(bars, now), real_core.profile_from_config({}, "TSLA"),
                                   now)
    assert base.status != "signal", "the core's rule fired too: the two rules are not different"
    # the bar before it was a plain no-signal (RSI above the line), not a warm-up artefact
    before = _decide(bars, close - dt.timedelta(minutes=15))
    assert before["status"] == "no-signal" and before["reading"]["rsi"] > 20.0


def test_the_learned_rule_took_a_rising_market_or_a_flat_one():
    rising = _tape([(None, 0.5)])
    for k in range(10, 26):
        d = _decide(rising, et(DAY, 9, 30) + dt.timedelta(minutes=15 * k))
        assert d["status"] != "signal" and d["side"] is None, (k, d["status"])
    falling = _falling()
    close, _ = _first_signal(falling)

    class FlatAdx:
        """The real core, but ADX reads 5: a market with no trend."""
        def __getattr__(self, name):
            return getattr(real_core, name)

        @staticmethod
        def adx(highs, lows, closes, period=14):
            return [5.0] * len(closes)

    now = close + dt.timedelta(seconds=10)
    d = mw.learned_decision(_served(falling, now), now, core_module=FlatAdx())
    assert d["status"] == "flat-ignored" and d["side"] == "call" and "ADX 5.0" in d["reason"]
    assert mw.learned_signal_row(d) is None


def test_a_learned_signal_older_than_one_bar_was_acted_on():
    bars = _falling()
    close, _ = _first_signal(bars)
    inside = close + dt.timedelta(minutes=4, seconds=50)
    assert mw.learned_decision(_served(bars, inside), inside)["status"] == "signal"
    late = close + dt.timedelta(minutes=5, seconds=2)
    d = mw.learned_decision(_served(bars, late), late)
    assert d["status"] == "stale" and "five minutes" in d["reason"] and d["side"] == "call"
    assert mw.learned_signal_row(d) is None


def test_the_learned_rule_read_a_bar_outside_the_signal_window():
    """The learned profile uses the core's own window (09:35 to 15:00 ET by default), not its
    own: a profile that ends the window at 10:30 refuses a 14:00 bar."""
    bars = _falling()
    profile = real_core.profile_from_config({"macd_rsi_last_signal_min": 60.0}, "TSLA")
    now = et(DAY, 14, 0, 10)
    d = mw.learned_decision(_served(bars, now), now, profile=profile)
    assert d["status"] == "out-of-window" and d["side"] is None


def test_the_learned_warmup_was_not_measured():
    """The default 180-bar warm-up cannot be met by 15-minute bars (the book holds 130). Seventy
    bars give an RSI within a point of a 700-bar run on random walks: the measurement the
    constant's docstring quotes."""
    rng = random.Random(7)
    worst = 0.0
    for _ in range(150):
        px = [400.0]
        for _ in range(700):
            px.append(px[-1] * (1 + rng.gauss(0, 0.0035) * (3 if rng.random() < 0.03 else 1)))
        full = rsi(px, 14, warmup=180)[-1]
        short = rsi(px[-(mw.LEARNED_WARMUP_BARS + 1):], 14, warmup=mw.LEARNED_WARMUP_BARS)[-1]
        worst = max(worst, abs(short - full))
    assert worst < 1.0, worst
    assert mw.LEARNED_WARMUP_BARS < 130
    # fewer bars than that is "warming", never a number: one session is 26 bars
    few = full_session(DAY, lambda ts: 100.0)
    now = et(DAY, 15, 59, 30)
    assert mw.learned_reading(_served(few, now), now)["state"] == "warming"


# --------------------------------------------------------------------------------- the exit
def _trade(bars, entry):
    px = next(b.open for b in bars if b.ts == entry)
    return {"side": "call", "entry_ts": entry.isoformat(), "entry_px": px}


def _scan(bars, entry, params=None):
    params = params or mw.ShadowParams()
    return mw.scan_exit(
        _trade(bars, entry), bars, real_core.profile_from_config({}, "TSLA"), params,
        et(DAY, 16, 5), core_module=real_core,
        spec=mw.learned_spec(params, core_module=real_core))


def test_the_learned_exit_stopped_a_trade_the_study_never_stopped():
    """No stop: a fall after the entry leaves the trade open until the two-hour limit, and the exit
    is then the time limit, filled at the next open. The worst excursion is on the record."""
    spec = mw.learned_spec(mw.ShadowParams(), core_module=real_core)
    assert spec.stop_bp is None and spec.max_hold_min == 120.0 and spec.indicator_every_min == 15
    assert spec.indicator_in_profit_only is False
    bars = _tape([(et(DAY, 11, 0), 0.0), (None, -0.3)])
    done = _scan(bars, et(DAY, 11, 0))
    assert done is not None and done["exit_reason"] == "max-hold", done
    assert done["exit_ts"] == et(DAY, 13, 0).isoformat()       # 2 h after the fill
    assert done["decision_bar_ts"] == et(DAY, 12, 59).isoformat()
    assert done["ret_bp"] < -15.0, "a stop of 15 bp would have sold this earlier"
    assert done["mae_bp"] <= done["ret_bp"] + 1e-9


def test_the_learned_exit_never_sold_on_a_cross_of_50_or_sold_it_twice():
    """RSI(14) on 15-minute bars crossing back up through 50 sells, in profit or not, on a 15-minute
    boundary, at the next minute's open. The first boundary at which the reading says "crossed" is
    the exit. (A wide shadow target keeps the target from selling first.)"""
    bars = _tape([(et(DAY, 10, 0), 0.0), (et(DAY, 13, 0), -0.2), (None, 0.4)])
    entry = et(DAY, 13, 0)
    wide = mw.ShadowParams(target_bp=100.0)
    expected = None
    for k in range(1, 12):
        boundary = entry + dt.timedelta(minutes=15 * k)
        now = boundary + dt.timedelta(seconds=11)
        r = mw.learned_reading(_served(bars, now), now, core_module=real_core)
        if r["state"] == "ok" and r["closes_at"] > entry and r["rsi_prev"] <= 50.0 < r["rsi"]:
            expected = boundary
            break
    assert expected is not None, "the tape never crossed 50 inside two hours"
    done = _scan(bars, entry, wide)
    assert done is not None and done["exit_reason"] == "indicator", done
    assert dt.datetime.fromisoformat(done["decision_bar_ts"]) == expected - ONE
    assert dt.datetime.fromisoformat(done["exit_ts"]) == expected
    by_ts = {b.ts: b for b in bars}
    assert done["exit_px"] == by_ts[expected].open
    # a reading that does not cross sells nothing: the same entry on a tape that keeps falling
    assert _scan(_tape([(et(DAY, 10, 0), 0.0), (None, -0.2)]), entry, wide)["exit_reason"] \
        == "max-hold"


def test_the_learned_target_sold_late_or_the_flatten_did_not_win():
    bars = _tape([(et(DAY, 11, 0), 0.0), (None, 1.2)])
    done = _scan(bars, et(DAY, 11, 0))                         # the default 15 bp target
    assert done["exit_reason"] == "target"
    assert dt.datetime.fromisoformat(done["exit_ts"]) - et(DAY, 11, 0) <= dt.timedelta(minutes=10)
    late = _tape([(et(DAY, 14, 0), 0.0), (None, -0.05)])
    done = _scan(late, et(DAY, 14, 0))                         # two hours would end after 15:40
    assert done["exit_reason"] == "flatten" and done["exit_ts"] == et(DAY, 15, 40).isoformat()


# ------------------------------------------------------------------------------- the watcher
def _watcher(tmp_path, bars):
    quotes = FakeQuotes({})
    watcher = MacdRsiWatcher(
        quotes=quotes, data_dir=tmp_path, config={"macd_rsi_watch_enabled": True}, env={},
        gate=RequestGate(tmp_path / "rate"), tsla_bars=lambda now: _served(bars, now))
    return watcher, quotes


def test_the_learned_profile_ran_in_the_live_profile_s_rows_or_asked_the_venue(tmp_path):
    bars = _falling()
    close, signal = _first_signal(bars)
    watcher, quotes = _watcher(tmp_path, bars)
    now = close - dt.timedelta(minutes=3)
    while now <= close + dt.timedelta(minutes=40):
        watcher.run_cycle(now)
        now += dt.timedelta(seconds=60)
    rows = WatchLog(tmp_path).read_day("TSLA", DAY)
    learned = [r for r in rows if r.get("profile") == "learned_15m"]
    sigs = [r for r in learned if r["kind"] == "shadow_signal"]
    assert sigs and sigs[0]["signal_key"] == signal["signal_key"]
    opens = [r for r in learned if r["kind"] == "shadow_open" and r["status"] == "opened"]
    assert opens and opens[0]["entry_ts"] == close.isoformat(), "the entry is not the next minute"
    by_ts = {b.ts: b for b in bars}
    assert opens[0]["entry_px"] == by_ts[close].open
    assert opens[0]["stop_bp"] is None, "the learned profile was given a stop"
    # no row of the live profile was written for TSLA, and no venue request was made for it
    assert not [r for r in rows if r.get("profile") == "base"]
    assert [c for c in quotes.calls if c["symbol"] == "TSLA"] == [], "the unit asked the venue"
    # the TSLA page shows it as its own labelled line, never in the live profile's lists
    from tbot.web import macd_rsi_watch_view as view

    page = view.payload({}, tmp_path, "TSLA", close + dt.timedelta(minutes=10),
                        traded_provider=lambda s, d: {"available": True, "rows": []})
    assert page["learned"]["name"] == "learned_15m" and page["learned"]["shadow_only"] is True
    assert "+16.3 bp" in page["learned"]["label"] and "spans zero" in page["learned"]["label"]
    assert page["learned"]["signals"] and page["learned"]["trades"]
    assert page["learned"]["trades"][0]["entry_px"] == opens[0]["entry_px"]
    assert all("learned" not in s["signal_key"] for s in (page["signals"] or []))
    spy = view.payload({}, tmp_path, "SPY", close + dt.timedelta(minutes=10))
    assert "learned" not in spy, "SPY showed TSLA's learned profile"


def test_the_learned_profile_ran_without_a_tsla_tape(tmp_path):
    """No provider (a hand-built watcher, or the bar book is off): the learned unit does not run
    and the SPY/QQQ half is untouched. A tape that raises never escapes the cycle."""
    watcher = MacdRsiWatcher(quotes=FakeQuotes({}), data_dir=tmp_path,
                             config={"macd_rsi_watch_enabled": True}, env={},
                             gate=RequestGate(tmp_path / "rate"))
    out = watcher.run_cycle(et(DAY, 11, 0, 10))
    assert "TSLA" not in out["symbols"] and set(out["symbols"]) == {"SPY", "QQQ"}
    broken = MacdRsiWatcher(quotes=FakeQuotes({}), data_dir=tmp_path / "b",
                            config={"macd_rsi_watch_enabled": True}, env={},
                            gate=RequestGate(tmp_path / "rate"), tsla_bars=lambda now: 1 / 0)
    out = broken.run_cycle(et(DAY, 11, 0, 10))
    assert out["symbols"]["TSLA"] == {"error": "ZeroDivisionError"}
