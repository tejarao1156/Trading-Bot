"""The MACD-cross hit-rate record (LEARNING-LOOP T1.5; group G12, 17 Nov 2026).

A record built from the bars and nothing else: how often the desk's ``macd_cross`` signal was right
about the stock over a stated horizon, with its count. It has no slot, spends no judgement and is
never a rule or a pass. Below 30 windows it reads "insufficient"; above it, "undecided" until it holds
about 4,000 windows, the size that can tell a 2 point edge from chance. Every test is named after the
mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import json
import math

import pytest

from tbot.compute.regime import read_regime
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.research import lab_signals
from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.research import macd_cross_record as rec
from tests._rule_replay_support import SESSIONS, make_frozen

DAY = SESSIONS[-1]
OPEN = session_for(DAY).open
STEP = dt.timedelta(minutes=5)


def _bars(day: dt.date, opens: list[float], closes: list[float] | None = None) -> list[Bar]:
    """Five-minute bars of ``day`` from its open: bar i opens at ``opens[i]``; it closes at
    ``closes[i]``, or at the next bar's open."""
    start = session_for(day).open
    closes = closes or [*opens[1:], opens[-1]]
    return [Bar(ts=(start + i * STEP).astimezone(ET), open=o, high=max(o, c) + 0.01,
                low=min(o, c) - 0.01, close=c, volume=100.0)
            for i, (o, c) in enumerate(zip(opens, closes, strict=True))]


def _day(opens: list[float]) -> list[Bar]:
    return _bars(DAY, opens)


def _event(i: int, direction: str = "up"):
    return ((OPEN + i * STEP).astimezone(ET), direction)


def _flat(n: int = 78, price: float = 380.0) -> list[float]:
    return [price] * n


def _ramp(n: int = 78, step: float = 0.1) -> list[float]:
    """Opens that rise (or, with a negative step, fall) every bar: every window moves."""
    return [380.0 + step * i for i in range(n)]


# ----------------------------------------------------------------------------- scoring one window
def test_the_cross_was_filled_on_the_signal_bar():
    """A signal fires when its bar closes and fills on the next: the entry reference is the NEXT
    bar's open, never the signal bar's own close (same-bar fills invent an edge)."""
    opens = _flat()
    closes = [*opens]
    opens[11] = 381.0          # the next bar opens a dollar above the signal bar's close
    closes[10] = 380.0         # the signal bar's own close
    closes[22] = 380.5         # an hour after the signal: above the signal bar's close, below the fill
    (window,) = rec.score_windows(_bars(DAY, opens, closes), [_event(10, "up")], session=DAY,
                                  horizon_minutes=60)
    assert window.entry == 381.0
    assert window.exit == 380.5 and window.outcome == "miss"


def test_a_window_ran_to_the_close_of_the_wrong_bar():
    """The window ends when the bar ``horizon`` minutes after the signal CLOSES: bar 10 closes at
    10:25 (the signal), bar 22 closes at 11:25 an hour later."""
    opens = _flat()
    closes = [*opens]
    closes[22] = 390.0                       # the bar that closes exactly an hour after the signal
    closes[23] = 300.0                       # one bar later: must not be read
    closes[21] = 300.0                       # one bar earlier: must not be read
    out = rec.score_windows(_bars(DAY, opens, closes), [_event(10, "up")], session=DAY,
                            horizon_minutes=60)
    assert out[0].exit == 390.0 and out[0].outcome == "hit"


def test_a_down_cross_was_scored_as_an_up_cross():
    falling = _ramp(step=-0.1)
    (window,) = rec.score_windows(_day(falling), [_event(10, "down")], session=DAY,
                                  horizon_minutes=60)
    assert window.outcome == "hit"
    (miss,) = rec.score_windows(_day(falling), [_event(10, "up")], session=DAY,
                                horizon_minutes=60)
    assert miss.outcome == "miss"


def test_a_tie_was_counted_as_a_hit_or_a_miss():
    (window,) = rec.score_windows(_day(_flat()), [_event(10, "up")], session=DAY,
                                  horizon_minutes=60)
    assert window.outcome == "tie"


def test_overlapping_windows_were_counted_as_independent():
    """A cross 20 minutes after another sits inside the first's hour: it is the same stretch of
    tape, so it is not a second observation."""
    out = rec.score_windows(_day(_ramp()), [_event(10), _event(14), _event(40)], session=DAY,
                            horizon_minutes=60)
    assert [w.outcome for w in out] == ["hit", "overlapped", "hit"]


def test_a_cross_at_the_end_of_the_window_overlapped_its_neighbour():
    """The first window ends at fire + 60 minutes; a cross that fires exactly then starts a new
    one (half open interval)."""
    out = rec.score_windows(_day(_ramp()), [_event(10), _event(22)], session=DAY,
                            horizon_minutes=60)
    assert [w.outcome for w in out] == ["hit", "hit"]
    nearly = rec.score_windows(_day(_ramp()), [_event(10), _event(21)], session=DAY,
                               horizon_minutes=60)
    assert [w.outcome for w in nearly] == ["hit", "overlapped"]


def test_a_cross_late_in_the_session_was_scored_on_the_next_morning():
    """A window that runs past the close is not scored: not a miss, not a zero, not carried."""
    opens = _flat()
    out = rec.score_windows(_day(opens), [_event(70)], session=DAY, horizon_minutes=60)
    assert out[0].outcome == "unresolved" and out[0].exit is None
    assert "close" in out[0].why


def test_a_missing_bar_was_interpolated_into_a_window():
    opens = _flat()
    bars = _day(opens)
    del bars[22]                                  # the bar the window should end on
    out = rec.score_windows(bars, [_event(10)], session=DAY, horizon_minutes=60)
    assert out[0].outcome == "unresolved" and "missing" in out[0].why
    gap_at_entry = _day(opens)
    del gap_at_entry[11]
    assert rec.score_windows(gap_at_entry, [_event(10)], session=DAY,
                             horizon_minutes=60)[0].outcome == "unresolved"


def test_a_session_with_no_event_was_given_a_window():
    assert rec.score_windows(_day(_flat()), [], session=DAY, horizon_minutes=60) == []


def test_an_unresolved_cross_left_the_next_one_free_to_overlap_it():
    """An unresolvable cross still occupied its window: the next one inside it is overlapped."""
    out = rec.score_windows(_day(_flat()), [_event(70), _event(72)], session=DAY,
                            horizon_minutes=60)
    assert [w.outcome for w in out] == ["unresolved", "overlapped"]


# ------------------------------------------------------------------------- the drift of the stock
def test_a_hit_rate_ignored_the_drift_of_the_stock():
    """A stock that rises most hours makes up-crosses look right. The base rate is the share of ALL
    bars from which the stock rose over the same window."""
    opens = [380.0 + 0.2 * i for i in range(78)]          # rises all day
    counts = rec.base_moves(_day(opens), session=DAY, horizon_minutes=60)
    assert counts["down"] == 0 and counts["up"] > 0 and counts["tie"] == 0
    flat = rec.base_moves(_day(_flat()), session=DAY, horizon_minutes=60)
    assert flat["up"] == flat["down"] == 0 and flat["tie"] > 0


def test_the_base_rate_counted_a_window_that_runs_past_the_close():
    counts = rec.base_moves(_day([380.0 + 0.2 * i for i in range(78)]), session=DAY,
                            horizon_minutes=60)
    # fires at bar 1..: bar i fires at i+1, its window ends at i+13; it needs bar i+12 to exist
    # inside the session: i in 0..65 gives 66 windows
    assert counts["up"] == 66


# --------------------------------------------------------------------- one session, from the bars
def _history_and_day(seed_shift: float = 0.0) -> list[Bar]:
    """Four earlier sessions and the day, five-minute bars of a slow wave: MACD crosses often."""
    bars: list[Bar] = []
    n = 0
    for day in [*SESSIONS[:-1][-4:], DAY]:
        start = session_for(day).open
        for i in range(78):
            price = 380.0 + 3.0 * math.sin(n / 7.0) + 0.002 * n + seed_shift
            nxt = 380.0 + 3.0 * math.sin((n + 1) / 7.0) + 0.002 * (n + 1) + seed_shift
            bars.append(Bar(ts=(start + i * STEP).astimezone(ET), open=price,
                            high=max(price, nxt) + 0.05, low=min(price, nxt) - 0.05, close=nxt,
                            volume=500.0))
            n += 1
    return bars


def test_the_cross_events_were_not_the_desks_own_macd_cross():
    bars = _history_and_day()
    events = rec.cross_events(bars, session=DAY)
    assert events, "the fixture wave must cross"
    by_open = {ts: d for ts, d in events}
    cfg = interpret.bases.config_for(None)
    for i, bar in enumerate(bars):
        if bar.ts.astimezone(ET).date() != DAY:
            continue
        regime = read_regime(BarSeries("TSLA", "5m", bars[: i + 1]), now=bar.ts + STEP,
                             source="webull")
        desk = interpret._DeskView(chart=regime, accuracy=interpret._desk_accuracy())
        live = lab_signals.reading_for(
            desk, "macd_cross", macd_cross_floor=float(cfg["signal_desk_macd_cross_floor"]))
        want = live.direction if live is not None else None
        assert by_open.get(bar.ts) == want, bar.ts


def test_a_cross_event_read_a_bar_that_had_not_closed():
    """Changing every bar after bar i changes nothing at bar i."""
    bars = _history_and_day()
    events = rec.cross_events(bars, session=DAY)
    first_i = next(i for i, b in enumerate(bars) if b.ts == events[0][0])
    warped = bars[: first_i + 1] + [
        Bar(ts=b.ts, open=b.open + 40.0, high=b.high + 40.0, low=b.low + 40.0,
            close=b.close + 40.0, volume=b.volume) for b in bars[first_i + 1:]]
    assert rec.cross_events(warped, session=DAY)[0] == events[0]


def test_a_cross_event_came_from_another_session():
    bars = _history_and_day()
    other = [e for e in rec.cross_events(bars, session=DAY) if e[0].astimezone(ET).date() != DAY]
    assert other == []
    assert rec.cross_events(bars, session=dt.date(2026, 11, 14)) == []     # a Saturday


def test_a_session_too_short_for_the_chart_was_given_a_cross():
    """The chart needs 200 five-minute bars to converge; with fewer there is no reading, so no
    event, and the record says how many bars it read."""
    short = _day([380.0 + 2.0 * math.sin(i / 5.0) for i in range(78)])
    assert rec.cross_events(short, session=DAY) == []


# ------------------------------------------------------------------------ the session's record
def _one_minute_of(five: list[Bar]) -> list[Bar]:
    out = []
    for b in five:
        for m in range(5):
            f = m / 5.0
            o = b.open + (b.close - b.open) * f
            c = b.open + (b.close - b.open) * (f + 0.2)
            out.append(Bar(ts=b.ts + dt.timedelta(minutes=m), open=o, high=max(o, c) + 0.01,
                           low=min(o, c) - 0.01, close=c, volume=100.0))
    return out


def test_the_session_record_was_not_plain_json_or_changed_on_a_rerun():
    one_minute = _one_minute_of(_history_and_day())
    cutoff = session_for(DAY).close + dt.timedelta(minutes=5)
    first = rec.session_record(one_minute, session=DAY, cutoff=cutoff)
    again = rec.session_record(one_minute, session=DAY, cutoff=cutoff)
    assert json.dumps(first, sort_keys=True) == json.dumps(again, sort_keys=True)
    assert first["session"] == DAY.isoformat() and first["horizon_minutes"] == 60
    assert first["bars_read"] > 200 and first["error"] is None
    assert {"crosses", "base"} <= set(first)
    for cross in first["crosses"]:
        assert cross["outcome"] in ("hit", "miss", "tie", "unresolved", "overlapped")
        assert dt.datetime.fromisoformat(cross["at"]).tzinfo is not None


def test_a_session_record_hid_that_the_bars_were_too_few():
    short = _one_minute_of(_day([380.0 + math.sin(i / 5.0) for i in range(78)]))
    got = rec.session_record(short, session=DAY,
                             cutoff=session_for(DAY).close + dt.timedelta(minutes=5))
    assert got["crosses"] == [] and got["bars_read"] < 200
    assert "needs" in got["note"] or "bars" in got["note"]


def test_a_session_record_raised_into_the_nightly():
    """A record that cannot be built is a stated gap, never an exception in the loop."""
    got = rec.session_record(None, session=DAY, cutoff=session_for(DAY).close)  # type: ignore[arg-type]
    assert got["error"] and got["crosses"] == []


def test_a_naive_cutoff_was_guessed_to_be_utc():
    with pytest.raises(ValueError, match="timezone"):
        rec.session_record([], session=DAY, cutoff=dt.datetime(2026, 11, 16, 21, 5))


# -------------------------------------------------------------------------------- the summary
def _record(session: str, outcomes: list[str], direction: str = "up", base=(30, 30, 0)) -> dict:
    return {"session": session, "horizon_minutes": 60, "bars_read": 390, "error": None,
            "note": None,
            "crosses": [{"at": f"{session}T15:00:00+00:00", "direction": direction,
                         "outcome": o, "entry": 1.0, "exit": 1.1} for o in outcomes],
            "base": {"up": base[0], "down": base[1], "tie": base[2]}}


def test_a_hit_rate_below_the_floor_was_reported_as_a_number():
    records = [_record("2026-11-16", ["hit"] * 15 + ["miss"] * 14)]
    out = rec.summarise(records)
    assert out["windows"] == 29 and out["hits"] == 15 and out["misses"] == 14
    assert out["status"] == "insufficient" and out["floor"] == 30
    assert out["hit_rate"] is None and out["interval_95"] is None
    assert out["chance_hit_rate"] is None
    assert "insufficient" in out["reads"] and "29" in out["reads"]
    at_floor = rec.summarise([_record("2026-11-16", ["hit"] * 16 + ["miss"] * 14)])
    assert at_floor["status"] == "undecided" and at_floor["hit_rate"] == pytest.approx(16 / 30)


def test_the_macd_cross_record_was_judged_like_a_rule():
    """No slot, no judgement, no pass: the record carries no verdict field, no p value and no stage,
    and its label says so."""
    out = rec.summarise([_record("2026-11-16", ["hit"] * 700 + ["miss"] * 300)])
    assert out["status"] in ("insufficient", "undecided", "enough_windows")
    assert not ({"p_value", "passed", "verdict", "stage", "slot", "promotion", "judgement",
                 "retired"} & set(out))
    text = json.dumps(out).lower()
    for word in ("p_value", "passed", "failed", "promot", "retire"):
        assert word not in text, word
    assert "no slot" in out["label"] and "no rule" in out["label"]
    assert "no judgement" in out["label"] and "not a pass" in out["label"]


def test_an_interval_that_missed_chance_was_called_a_finding():
    """100 windows at 60% put the interval just off 50%. The record looks every night and corrects
    nothing for it, so the interval is shown and decides nothing: the status stays undecided and
    the sentence says why."""
    out = rec.summarise([_record("2026-11-16", ["hit"] * 60 + ["miss"] * 40)])
    lo, _hi = out["interval_95"]
    assert lo > out["chance_hit_rate"]                  # the fixture really does miss chance
    assert out["status"] == "undecided"
    assert "not corrected" in out["reads"] and "decides nothing" in out["reads"]


def test_an_undecided_hit_rate_was_reported_as_settled():
    """100 windows at 55% is not a finding: the record says it could not tell, how small an edge it
    could have seen, and how many windows it needs."""
    out = rec.summarise([_record("2026-11-16", ["hit"] * 55 + ["miss"] * 45)])
    assert out["status"] == "undecided"
    assert out["hit_rate"] == pytest.approx(0.55)
    lo, hi = out["interval_95"]
    assert lo < out["chance_hit_rate"] < hi and lo < 0.55 < hi
    detectable = out["smallest_detectable_effect"]
    assert 0.10 < detectable["points"] < 0.25 and detectable["windows"] == 100
    assert detectable["alpha_one_sided"] == 0.05 and detectable["power"] == 0.80
    need = out["windows_to_settle"]
    assert 3700 <= need["windows"] <= 4100 and need["effect"] == 0.02     # "about 4,000"
    assert "undecided" in out["reads"] and f"{need['windows']:,}" in out["reads"]


def test_the_record_declared_itself_settled_at_a_count_it_could_not_settle_on():
    need = rec.windows_to_settle(rec.SETTLE_EDGE)
    short = rec.summarise([_record("2026-11-16", ["hit"] * (need // 2) + ["miss"] * (need - 1
                                                                                    - need // 2))])
    assert short["windows"] == need - 1 and short["status"] == "undecided"
    enough = rec.summarise([_record("2026-11-16", ["hit"] * (need // 2)
                                    + ["miss"] * (need - need // 2))])
    assert enough["windows"] == need and enough["status"] == "enough_windows"
    assert "not a pass" in enough["reads"]


def test_overlapped_and_unresolved_crosses_entered_the_count():
    out = rec.summarise([_record("2026-11-16", ["hit"] * 20 + ["miss"] * 12 + ["tie"] * 3
                                 + ["unresolved"] * 4 + ["overlapped"] * 6)])
    assert (out["windows"], out["hits"], out["misses"], out["ties"], out["unresolved"],
            out["overlapped"], out["crosses"]) == (32, 20, 12, 3, 4, 6, 45)


def test_a_hit_rate_was_pooled_across_sessions_it_was_not_given():
    rows = [_record("2026-11-13", ["hit"] * 10, base=(5, 5, 0)),
            _record("2026-11-16", ["miss"] * 25, base=(5, 5, 0)), None,
            {"session": "2026-11-17", "error": "boom", "crosses": [], "base": {}}]
    out = rec.summarise(rows)
    assert out["sessions"] == 2 and out["sessions_without_record"] == 1
    assert out["sessions_with_an_error"] == 1 and out["windows"] == 35


def test_the_chance_rate_took_no_account_of_the_sides_of_the_crosses():
    """Up-crosses in a stock that rose in 80% of windows are right 80% of the time by chance."""
    up = _record("2026-11-16", ["hit"] * 24 + ["miss"] * 6, direction="up", base=(80, 20, 0))
    out = rec.summarise([up])
    assert out["chance_hit_rate"] == pytest.approx(0.8)
    down = _record("2026-11-16", ["hit"] * 24 + ["miss"] * 6, direction="down", base=(80, 20, 0))
    assert rec.summarise([down])["chance_hit_rate"] == pytest.approx(0.2)
    mixed = rec.summarise([up, down])
    assert mixed["chance_hit_rate"] == pytest.approx(0.5)


def test_the_chance_rate_was_invented_where_there_is_no_base():
    out = rec.summarise([_record("2026-11-16", ["hit"] * 20 + ["miss"] * 10, base=(0, 0, 0))])
    assert out["chance_hit_rate"] is None


def test_a_summary_of_nothing_was_a_hit_rate_of_zero():
    out = rec.summarise([])
    assert out["windows"] == 0 and out["status"] == "insufficient" and out["hit_rate"] is None
    assert out["smallest_detectable_effect"] is None
    assert rec.summarise([None, None])["sessions_without_record"] == 2


def test_the_horizon_of_the_record_was_not_stated():
    out = rec.summarise([])
    assert out["horizon_minutes"] == rec.HORIZON_MINUTES == 60
    assert "an hour" in out["window_rule"] or "60" in out["window_rule"]
    assert "next bar" in out["window_rule"]


def test_a_record_of_another_horizon_was_pooled():
    other = _record("2026-11-16", ["hit"] * 40)
    other["horizon_minutes"] = 30
    out = rec.summarise([other, _record("2026-11-13", ["miss"] * 31)])
    assert out["windows"] == 31 and out["sessions_other_horizon"] == 1


def test_the_windows_to_settle_did_not_follow_the_edge():
    assert rec.windows_to_settle(0.02) > rec.windows_to_settle(0.04) > 500
    assert rec.windows_to_settle(0.05) < rec.windows_to_settle(0.02) / 4
    with pytest.raises(ValueError):
        rec.windows_to_settle(0.0)
    with pytest.raises(ValueError):
        rec.windows_to_settle(0.6)


def test_the_floor_was_not_the_repositorys_thirty():
    from tbot.learning.evidence import MIN_INDEPENDENT
    assert rec.MIN_WINDOWS == MIN_INDEPENDENT == 30


def test_the_desk_reading_the_record_used_was_not_the_one_the_control_runs():
    """One definition of the signal: the interpreter's helper, which the control also reads."""
    chart = read_regime(BarSeries("TSLA", "5m", _history_and_day()), now=OPEN + 8 * STEP,
                        source="webull")
    cfg = make_frozen()
    a = interpret.desk_signal_reading("macd_cross", chart, cfg)
    desk = interpret._DeskView(chart=chart, accuracy=interpret._desk_accuracy())
    b = lab_signals.reading_for(
        desk, "macd_cross", macd_cross_floor=float(cfg["signal_desk_macd_cross_floor"]))
    assert (a is None) == (b is None)
    if a is not None:
        assert a.direction == b.direction
