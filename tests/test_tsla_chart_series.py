"""The per-bar series of the Tesla chart (Part S, 7 Dec 2026): ``multi_tf_rule.timeframe_series``.

The chart draws MACD and RSI for every bar. They must be the F2 rule's OWN numbers, from the rule's own helpers and the rule's own indicators, never a second
copy. Each test is named after the mistake it prevents. Synthetic tapes (a quiet prior and a climbing today, with and without holes) and the recorded
fixture (``tests/fixtures/multi_tf``). Nothing reads the live folder.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest

from tbot.data.bars import Bar
from tbot.market_calendar import session_for
from tests import _multi_tf_support as H
from tests._tsla_chart_support import DAY, rule_mod, synthetic_world

MIN = dt.timedelta(minutes=1)
ROOT = Path(__file__).resolve().parents[1]
RULE_PATH = ROOT / "src" / "tbot" / "paper_trading" / "compute" / "multi_tf_rule.py"
PINNED = json.loads((ROOT / "tests" / "fixtures" / "multi_tf_rule_pinned_d8fd691d.json").read_text())["functions"]
KS = (1, 5, 10, 15, 30)


def _series(k, priors, s, bars, now, **kw):
    return rule_mod().timeframe_series(bars, priors, s.open, s.close, now, k, **kw)


def _reading(k, priors, s, bars, now, side=0):
    return rule_mod().timeframe_readings(bars, priors, s.open, s.close, now, side, ks=(k,))[0]


def _last_equals_reading(sr, rd):
    assert len(sr.end) >= 1
    assert sr.end[-1] == rd.bar_end
    assert sr.c[-1] == rd.close
    assert sr.vwap[-1] == rd.vwap
    assert sr.hist[-1] == rd.macd_hist
    assert sr.rsi[-1] == rd.rsi


TAPES = {
    "clean": dict(slot=200, skip=()),
    "holes": dict(slot=200, skip=(41, 42, 77, 133, 134, 135)),
    "last minute of a bucket a hole": dict(slot=200, skip=(59, 89, 149)),
    "newest minute a hole": dict(slot=200, skip=(199, 200)),
}


@pytest.mark.parametrize("name", sorted(TAPES))
@pytest.mark.parametrize("k", KS)
def test_the_chart_indicators_differed_from_the_rules_readings(name, k):
    """The newest row of the series equals ``timeframe_readings`` field for field (``==``, not ``approx``), for all five timeframes, on a clean tape, on tapes with
    holes inside and at the end. A second implementation of MACD or RSI would show here."""
    priors, s, bars, now = synthetic_world(**TAPES[name])
    _last_equals_reading(_series(k, priors, s, bars, now), _reading(k, priors, s, bars, now))


@pytest.mark.parametrize("k", KS)
def test_a_past_bars_indicator_was_not_what_the_rule_read_at_that_bar(k):
    """Widened (delta 4.2): on a tape with interior holes too, every row whose ``rule_had_bar`` is true equals ``timeframe_readings`` with now = the end of that bar,
    field for field. A one-pass series that leaked a later bar into an earlier row would differ."""
    priors, s, bars, now = synthetic_world(skip=TAPES["holes"]["skip"])
    sr = _series(k, priors, s, bars, now)
    checked = 0
    for j, end in enumerate(sr.end):
        if not sr.rule_had_bar[j]:
            continue
        rd = _reading(k, priors, s, bars, end)
        assert rd.bar_end == end, (k, j)
        assert (sr.c[j], sr.vwap[j], sr.hist[j], sr.rsi[j]) == (rd.close, rd.vwap, rd.macd_hist, rd.rsi), (k, j, end)
        checked += 1
    assert checked >= len(sr.end) - 6, "the test compared almost no rows"


@pytest.mark.parametrize("k", (1, 5, 15))
def test_a_bar_whose_last_minute_was_a_hole_was_drawn_as_a_bar_the_rule_judged(k):
    """``rule_had_bar`` is False exactly where ``timeframe_readings`` at that bar's end has another ``bar_end`` (the rule fills today only up to the newest real
    bar: a bucket whose LAST minute is missing did not exist for it then). For k = 1 and for k > 1."""
    priors, s, bars, now = synthetic_world(skip=(59, 89, 149, 41))
    sr = _series(k, priors, s, bars, now)
    flags = []
    for j, end in enumerate(sr.end):
        rd = _reading(k, priors, s, bars, end)
        had = rd.bar_end == end
        flags.append(had)
        assert sr.rule_had_bar[j] is had, (k, j, end)
    assert not all(flags), "the tape has no bucket that ends on a hole: the test cannot fail"
    assert any(flags)


def test_a_past_close_fills_the_trailing_hole_and_the_rule_had_the_bar():
    """At or after the close the rule fills to the close (``now >= session_close``): the last bar of the session is a bar the rule had even when its last minute
    was a hole. ``rule_had_bar`` follows ``timeframe_readings`` there too."""
    s = session_for(DAY)
    n = int((s.close - s.open).total_seconds() // 60)
    priors = H.synth_priors(DAY)
    bars = H.synth_bars(s.open, n, H.bull_price, skip={n - 1})
    sr = _series(30, priors, s, bars, s.close + dt.timedelta(minutes=5))
    rd = _reading(30, priors, s, bars, s.close + dt.timedelta(minutes=5))
    assert sr.end[-1] == s.close == rd.bar_end
    assert sr.rule_had_bar[-1] is True and sr.filled[-1] == 1


@pytest.mark.parametrize("k", KS)
def test_the_chart_bars_differed_from_tf_bars(k):
    """The open, high, low and close of each bucket are ``tf_bars``'s (the rule's own aggregation), and ``end`` is the bucket's open plus k minutes."""
    priors, s, bars, now = synthetic_world(skip=(41, 42, 77))
    m = rule_mod()
    sr = _series(k, priors, s, bars, now)
    ref = m.tf_bars(bars, s.open, s.close, k, now)
    assert len(sr.end) == len(ref) > 0
    for j, b in enumerate(ref):
        assert (sr.o[j], sr.h[j], sr.l[j], sr.c[j]) == (b.open, b.high, b.low, b.close), (k, j)
        assert sr.end[j] == b.ts + k * MIN


def test_a_filled_minute_was_drawn_as_a_real_bar():
    """A missing minute is flat-filled as the rule fills it, and the series SAYS how many minutes of each bucket were filled (``filled``): O=H=L=C of a fully
    filled bar is the previous close, and the total equals the rule's own count of missing minutes."""
    priors, s, bars, now = synthetic_world(skip=(41, 42, 77))
    m = rule_mod()
    one = _series(1, priors, s, bars, now)
    assert one.filled[41] == one.filled[42] == one.filled[77] == 1 and sum(one.filled) == 3
    assert one.o[41] == one.h[41] == one.l[41] == one.c[41] == one.c[40]
    assert sum(one.filled) == m._mins(bars, s.open, s.close, now).missing
    five = _series(5, priors, s, bars, now)
    assert five.filled[8] == 2 and five.filled[15] == 1            # minutes 40-44 hold 41 and 42; 75-79 holds 77
    assert sum(five.filled) == 3


def test_an_unknown_indicator_was_drawn_as_zero():
    """During the 180-bar warm-up the indicators are None, never 0.0; ``history`` says how many closes they ran over. Three prior sessions and six 30-minute bars of
    today are 3 x 13 + 6 = 45 closes, far under 181."""
    s = session_for(DAY)
    priors = H.synth_priors(DAY, n=3)
    bars = H.synth_bars(s.open, 201, H.bull_price)
    sr = _series(30, priors, s, bars, s.open + 201 * MIN + dt.timedelta(seconds=5))
    assert len(sr.end) == 6
    assert all(x is None for x in (*sr.macd, *sr.signal, *sr.hist, *sr.rsi))
    assert sr.history == 3 * 13 + 6 < 181
    assert not any(x == 0.0 for x in (*sr.macd, *sr.hist, *sr.rsi) if x is not None)
    assert all(v is not None for v in sr.c)        # the price is still served


def test_the_series_without_indicators_served_none_and_never_asked_the_prior():
    """``indicators=False`` (the inputs are not prepared): price and VWAP only, every indicator None, and the prior sessions are not read."""
    _priors, s, bars, now = synthetic_world()
    sr = _series(5, [], s, bars, now, indicators=False)
    assert len(sr.end) == 40 and all(v is not None for v in sr.vwap[2:])
    assert all(x is None for x in (*sr.macd, *sr.signal, *sr.hist, *sr.rsi))
    assert sr.indicators is False and sr.history == 40


def test_a_k_the_page_does_not_show_was_accepted():
    priors, s, bars, now = synthetic_world()
    with pytest.raises(ValueError):
        _series(7, priors, s, bars, now)
    with pytest.raises(ValueError):
        rule_mod().timeframe_series(bars, priors, s.open, s.close, now.replace(tzinfo=None), 5)


def test_a_session_with_no_0930_bar_got_a_series():
    """No 09:30 bar: no series (the rule cannot start one). Empty, not an error and not a made-up bar."""
    priors, s, bars, now = synthetic_world(skip=(0,))
    sr = _series(5, priors, s, bars, now)
    assert len(sr.end) == 0 and sr.k == 5


def test_a_forming_bar_was_drawn_in_the_series():
    """A bar whose end is after ``now`` is not served: the newest row ends at or before ``now``."""
    priors, s, bars, now = synthetic_world()
    forming = Bar(ts=now - dt.timedelta(seconds=10), open=100.0, high=101.0, low=99.0, close=100.5, volume=10.0)
    sr = _series(1, priors, s, [*bars, forming], now)
    assert sr.end[-1] <= now
    assert sr.end[-1] == _series(1, priors, s, bars, now).end[-1]


def test_the_series_was_computed_from_a_second_copy_of_the_indicators():
    """AST: ``timeframe_series`` calls the indicators module (``ind.macd`` and ``ind.rsi``) and holds no EMA or Wilder recursion of its own."""
    tree = ast.parse(RULE_PATH.read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "timeframe_series")
    calls = {f"{c.func.value.id}.{c.func.attr}" for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name)}
    assert {"ind.macd", "ind.rsi"} <= calls
    text = ast.get_source_segment(RULE_PATH.read_text(), fn)
    for forbidden in ("avg_gain", "avg_loss", "(1.0 - k)", "* (period - 1)", "2.0 / (", "sum(values["):
        assert forbidden not in text, forbidden


def test_the_evaluate_path_changed():
    """The AST of every function the series reuses, and of the four the gate runs, equals its hash on ``d8fd691d`` (the live base): the chart is additive."""
    tree = ast.parse(RULE_PATH.read_text())
    got = {n.name: hashlib.sha256(ast.dump(n).encode()).hexdigest() for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in PINNED}
    assert set(got) == set(PINNED)
    changed = sorted(name for name in PINNED if got[name] != PINNED[name])
    assert changed == [], f"edited: {changed}"


def test_the_series_was_not_in_the_public_list():
    m = rule_mod()
    assert "timeframe_series" in m.__all__ and "TfSeries" in m.__all__
    assert m.RULE_TIMEFRAMES == (1, 5, 15) and m.DISPLAY_TIMEFRAMES == KS


def test_the_recorded_day_series_equals_the_rule_at_sampled_bars():
    """The recorded fixture (the bot's own bars of 24 Nov 2026): the series of every timeframe, with the prior sessions the gate's own runtime prepared, equals
    ``timeframe_readings`` at sampled bar ends (every 11th bar and the newest), field for field."""
    from tests._tsla_chart_support import at, runtime, tape_bars

    inp = runtime(DAY)[1]
    s = session_for(DAY)
    now = at(DAY, "11:40")
    bars = tape_bars(DAY, now)
    m = rule_mod()
    for k in KS:
        sr = m.timeframe_series(bars, inp.prior, s.open, s.close, now, k)
        for j in sorted({*range(0, len(sr.end), 11), len(sr.end) - 1}):
            rd = m.timeframe_readings(bars, inp.prior, s.open, s.close, sr.end[j], 0, ks=(k,))[0]
            assert rd.bar_end == sr.end[j]
            assert (sr.c[j], sr.vwap[j], sr.hist[j], sr.rsi[j]) == (rd.close, rd.vwap, rd.macd_hist, rd.rsi), (k, j)
