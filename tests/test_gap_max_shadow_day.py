"""A whole recorded session through ``evaluate_day`` and ``buy_readings``: the bot's own bars of 28 Sep to 4 Dec 2026 (``tests/fixtures/multi_tf``). Nothing reads the live folder (7 Dec 2026)."""
from __future__ import annotations

import datetime as dt
import math

from tbot.paper_trading.compute import multi_tf_rule as rule
from tests import _multi_tf_support as H
from tests._evening_arms_support import lot as arm_lot
from tests._gap_max_support import gm


def _day():
    day = H.days()[30]
    o, c = H.fixture()[1][day]
    m = gm()
    finals = tuple(m.FinalBar(b, f) for b, f in H.fixture()[0][day])
    return day, o, c, finals, tuple(H.priors_at(day, o))


def test_the_buy_readings_use_one_continuous_atr_series_and_the_bar_the_bot_had():
    """HG5 is side x histogram / ATR14 of the 5-minute bars: the last three prior sessions then today, up to the bar the bot HAD at the fill (known by the fill)."""
    _day_, o, c, finals, prior = _day()
    m = gm()
    fill = o + dt.timedelta(minutes=95)
    r = m.buy_readings(finals, prior, o, c, fill, 1)
    series = m.HistSeries.build(finals, prior, o, c, 5)
    j = 95 // 5 - 1
    while series.point(j).known_at > fill:
        j -= 1
    p = series.point(j)
    chain = []
    for s in sorted(prior, key=lambda s: s.date)[-3:]:
        chain.extend(rule.tf_bars(s.bars, s.session_open, s.session_close, 5, None))
    chain.extend(rule.tf_bars(m.bars_known_at(finals, p.known_at), o, c, 5, p.bar_end))
    atr = m.atr14(chain)
    assert atr is not None and atr > 0
    assert math.isclose(r["HG5"], p.hist / atr, rel_tol=1e-9)
    assert math.isclose(r["RG5"], p.rsi - 50.0, rel_tol=1e-9)
    assert math.isclose(r["HP5"], p.hist / p.close, rel_tol=1e-9)
    put = m.buy_readings(finals, prior, o, c, fill, -1)
    assert math.isclose(put["HG5"], -r["HG5"], rel_tol=1e-12)


def test_a_reading_before_the_first_bar_is_unknown_and_never_zero():
    _day_, o, c, finals, prior = _day()
    r = gm().buy_readings(finals, prior, o, c, o + dt.timedelta(seconds=30), 1)
    assert all(v is None for v in r.values())


def test_a_whole_session_evaluates_and_a_lot_with_no_record_is_not_judged():
    """The lot is not on the order's record, so it is not judged; the target arms are empty for it; nothing raises."""
    day, o, c, finals, prior = _day()
    x = arm_lot(day=day, opened="10:20", closed="15:41")
    practice, targets = gm().evaluate_day([(x, "no-such-order")], finals, prior, o, c, {})
    assert len(practice) == 1 and len(targets) == 1
    assert practice[0].judged is False and targets[0].judged is False and targets[0].outcomes == {}
