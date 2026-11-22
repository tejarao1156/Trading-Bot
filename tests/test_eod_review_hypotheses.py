"""The end-of-day review's tuning lines: daily, from that day's trades whatever their number, each with
its sample, a noise label, one action and a value on the key's grid; the allow and deny lists; judging a
change; a degraded day. The operator, 18 Nov 2026: "i have asked you to remove 30 trade limit right it
have to do it daily with what it got"."""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json

import pytest

from tbot.config import DEFAULTS, PROD_CEILINGS, PROD_PINNED
from tbot.learning.parameter_tuner import DEAD_ZONE_FRACTION
from tbot.market_calendar import ET, session_for
from tbot.research import eod_review as er
from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED
from tbot.storage.config_table import BOUNDS
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL, DegradedWindow
from tests.eod_review_fixture import DAY, OPEN, prediction

GOOD = er.DayQuality(False, (), 390, 0)
SETTINGS = {k: DEFAULTS[k] for k in er.shadow_allow_list()}
NOISE_WORDS = ("noisy", "no trades yet", "less noisy")


def _drive_stream(rows: int = 100) -> er.StreamStats:
    return er.StreamStats(
        strategy="opening_drive", kind="what_if", label=CONFIDENCE_REFUSAL_SIGNAL, rows=rows, contracts=17,
        graded=83, unknown=0, open=17, independent_n=5, independent_wins=0, independent_net=-112.0,
        raw_net=-1696.0, raw_wins=8, raw_losses=75, excluded_degraded=0, first_at=OPEN,
        last_at=OPEN + dt.timedelta(hours=4, minutes=39), refusing={}, sole={})


def _funnels(**stages: dict[str, int]) -> dict[str, er.Funnel]:
    funnels = {s: er.Funnel(s) for s in er.STRATEGIES}
    for name, counts in stages.items():
        funnels[name].stages.update(counts)
        funnels[name].cycles = sum(counts.values())
    return funnels


def _sample(strategy: str, *, n=0, wins=0, net=0.0, what_if=(0, 0, 0.0), sessions=1, recent=(), worst=None):
    return er.DaySample(strategy, n, wins, net, *what_if, sessions, tuple(recent), 0, 0, worst)


def _samples(**overrides: er.DaySample) -> dict[str, er.DaySample]:
    base = {s: _sample(s) for s in er.SHADOW_STRATEGIES}
    base.update(overrides)
    return base


def _by_strategy(lines):
    return {h.strategy: h for h in lines}


def _minutes(first: int, last: int) -> list[dt.datetime]:
    """Snapshot times, one per session minute from index ``first`` to ``last`` (exclusive)."""
    return [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(first, last)]


def _quality(snapshots, *, events=(), windows=()):
    session = session_for(DAY)
    return er.day_quality(session, er.snapshot_minute_set(snapshots, session), windows,
                          er.bad_level_windows(list(events), session))


def test_a_day_with_three_bad_minutes_gave_no_tuning_lines():
    """18 Nov 2026: 346 of 390 minutes had a book snapshot and 3 minutes sat at L0 and 3 at L2, and the review
    wrote no tuning line. The operator: "it have to do it daily with what it got". Left-out minutes stay out of
    the counts and each line says how many; only a day with under half its minutes usable gives facts only."""
    session = session_for(DAY)
    snapshots = _minutes(0, 390)
    del snapshots[200:244]                                                  # 44 minutes with no snapshot
    events = [(session.open - dt.timedelta(hours=1), "L3"), (session.open + dt.timedelta(minutes=10), "L0"),
              (session.open + dt.timedelta(minutes=13), "L2"), (session.open + dt.timedelta(minutes=16), "L3")]
    window = DegradedWindow(start=OPEN + dt.timedelta(minutes=300), end=OPEN + dt.timedelta(minutes=306),
                            cycles=1, markers=("HOST GAP",), source="host_gap")
    q = _quality(snapshots, events=events, windows=[window])
    assert (q.no_snapshot_minutes, q.bad_level_minutes, q.window_minutes) == (44, 6, 6)
    assert q.excluded_minutes == 56 and q.usable_minutes == 334 and not q.degraded
    lines = er.hypothesis_lines(_samples(opening_drive=_sample("opening_drive", what_if=(5, 0, -112.0))),
                                _funnels(), [_drive_stream()], q, settings=SETTINGS)
    assert len(lines) == len(er.SHADOW_STRATEGIES)
    for h in lines:
        text = er.Hypothesis.line(h)
        assert "Left out of the day: 56 of 390 session minutes left out" in text
        assert "44 with no book snapshot, 6 at capability L0-L2, 6 inside a degraded window" in text
        assert "prediction row(s) of this strategy" in text
    # the rows inside the windows are left out of the strategy's own sample, and counted
    rows = [prediction(at=OPEN + dt.timedelta(minutes=238 + 4 * i), rid=i + 1, pnl=-9.0, resolution="LOSS")
            for i in range(3)]
    sample = er.strategy_samples(rows, DAY, [window])["opening_drive"]
    assert sample.excluded_rows == 2 and sample.n == 1


def test_a_day_with_most_minutes_unusable_still_gives_facts_only():
    """Under half of the session minutes usable (the line is `USABLE_MINUTES_FLOOR`): facts only."""
    assert er.USABLE_MINUTES_FLOOR == 0.5
    half = _quality(_minutes(0, 195))                                       # exactly half usable
    assert half.usable_minutes == 195 and not half.degraded
    under = _quality(_minutes(0, 194))
    assert under.usable_minutes == 194 and under.degraded and "only 194 of 390" in under.reasons[0]
    args = (_samples(), _funnels(), [_drive_stream()])
    assert er.hypothesis_lines(*args, under, settings=SETTINGS) == []
    assert len(er.hypothesis_lines(*args, half, settings=SETTINGS)) == len(er.SHADOW_STRATEGIES)
    # no snapshot at all is zero usable minutes: unknown is not healthy
    assert _quality([]).degraded and _quality([]).usable_minutes == 0
    # a whole session at capability L2 is unusable even with a snapshot every minute
    session = session_for(DAY)
    low = _quality(_minutes(0, 390), events=[(session.open - dt.timedelta(hours=1), "L2")])
    assert low.bad_level_minutes == 390 and low.usable_minutes == 0 and low.degraded
    # an overlap of three causes is counted once
    window = DegradedWindow(start=OPEN, end=OPEN + dt.timedelta(minutes=60), cycles=1, markers=("X",),
                            source="desk")
    both = _quality(_minutes(30, 390), events=[(session.open - dt.timedelta(hours=1), "L2"),
                                               (session.open + dt.timedelta(minutes=45), "L3")], windows=[window])
    assert both.excluded_minutes == 60 and both.no_snapshot_minutes == 30 and both.bad_level_minutes == 45
    # L3 and L4 are normal levels
    assert er.bad_level_windows([(session.open - dt.timedelta(hours=1), "L3")], session) == []
    assert er.bad_level_windows([(session.open - dt.timedelta(hours=1), "L4")], session) == []
    events = [(session.open - dt.timedelta(hours=1), "L3"), (session.open + dt.timedelta(minutes=100), "L2"),
              (session.open + dt.timedelta(minutes=110), "L3")]
    assert er.level_minutes(events, session) == pytest.approx({"L3": 380.0, "L2": 10.0})
    assert er.level_minutes([], session) == {"unknown": 390.0}


def test_a_shadow_line_was_written_without_its_sample_or_value():
    """Every shadow line, whatever the day's trade count, carries its sample and a noise label; a loosen or
    tighten line names the key, its value now and its next value on the grid, moved the right way."""
    scenarios = [
        (_samples(opening_drive=_sample("opening_drive", what_if=(5, 0, -112.0))),
         _funnels(opening_drive={"refused_confidence": 110, "no_signal": 31}, signal_desk={"below_bar": 82}),
         [_drive_stream()]),
        (_samples(macd_rsi=_sample("macd_rsi", n=2, wins=0, net=-30.0, recent=(-30.0,), worst=("macd_rsi", "C"))),
         _funnels(macd_rsi={"no-signal": 70}), []),
        (_samples(signal_desk=_sample("signal_desk", n=1, wins=1, net=12.0, recent=(12.0,))), _funnels(), []),
        (_samples(), _funnels(), []),
    ]
    seen_actions = set()
    for samples, funnels, streams in scenarios:
        lines = er.hypothesis_lines(samples, funnels, streams, GOOD, settings=SETTINGS)
        assert [h.strategy for h in lines] == list(er.SHADOW_STRATEGIES), "one line per shadow strategy"
        for h in lines:
            text = er.Hypothesis.line(h)
            seen_actions.add(h.action)
            assert "Sample: n=" in text and any(w in h.sample for w in NOISE_WORDS), text
            assert er.INSUFFICIENT not in text, "the 30-trade floor word must not block or label a shadow line"
            assert "This review sets nothing." in text
            if h.action in ("loosen", "tighten"):
                lo, hi, step, _ = er.key_grid(h.key)
                assert lo <= h.value <= hi and h.value != h.current
                assert f"from {h.current} to {h.value}" in text and "config_sync --set" in text
                assert abs(h.value - h.current) <= step * 1.0001
                assert (h.value - h.current) * er.LOOSER_SIGN[h.key] * (1 if h.action == "loosen" else -1) > 0
            if h.action == "keep":
                assert h.key is None and h.value is None
    assert {"loosen", "tighten", "keep"} <= seen_actions


def test_a_trade_count_blocked_a_shadow_line():
    """No trades, one trade or many: a line is written, and the noise label changes with the count."""
    for n, label in ((0, "no trades yet"), (1, "noisy"), (9, "noisy"), (10, "still noisy"), (29, "still noisy"),
                     (30, "less noisy"), (120, "less noisy")):
        assert er.noise_label(n) == label
        text = er.sample_text(n, 0, -1.0, 1)
        assert f"n={n} independent" in text and "one day" in text and text.endswith(label)
    five = er.sample_text(5, 0, -112.0, 1)
    assert five == "n=5 independent, 0 wins, net -$112.00 before fees: one day, noisy"       # GA-D22
    assert er.sample_text(12, 6, 40.0, 3).endswith("3 days, still noisy")
    for n in (0, 1, 2, 5, 40):
        samples = _samples(opening_drive=_sample("opening_drive", n=n, wins=0, net=-5.0 if n else 0.0,
                                                 recent=(-5.0,) if n else ()))
        lines = er.hypothesis_lines(samples, _funnels(), [], GOOD, settings=SETTINGS)
        assert len(lines) == 3 and _by_strategy(lines)["opening_drive"].n == n


def test_a_paper_or_denied_key_was_given_a_value():
    """A paper, pinned, never-loosened or risk key never gets a value, and a paper line needs the
    operator's word and names no setting."""
    for key in ("long_term_stop_fraction", "long_term_take_profit_fraction", "chart_cap",
                "learning_act_threshold", "target_friction_multiple", "stop_fraction", "capital",
                "max_cost_per_contract", "min_sample"):
        with pytest.raises(ValueError):
            er.next_value(key, 0.5, "looser")
        with pytest.raises(ValueError):
            er.Hypothesis("opening_drive", "loosen", key, 0.5, 0.51, 0, 0, 0.0, 1, "e", "r", "j", "x")
    with pytest.raises(ValueError):
        er.next_value("opening_drive_move_threshold", 0.0015, "sideways")
    lines = er.paper_lines([{"strategy": "long_term", "net": -290.13}, {"strategy": "long_term", "net": -250.13},
                            {"strategy": "long_term", "net": None}],
                           dataclasses.replace(er.Funnel("long_term"), refusing={"R7": 281, "R6": 137},
                                               sole={"R7": 73}))
    text = " ".join(lines)
    assert "needs your word" in text and "sets nothing" in text
    assert "net -$540.26" in text and "1 with no recorded net" in text and "sole blocker R7 73" in text
    assert "`" not in text and " from " not in text and "grid step" not in text
    every = " ".join(er.Hypothesis.line(h) for h in er.hypothesis_lines(
        _samples(), _funnels(signal_desk={"below_bar": 5}), [_drive_stream()], GOOD, settings=SETTINGS))
    assert not any(key in every for key in er.deny_list() if key.startswith("long_term_") or key == "chart_cap")


def test_a_loosen_step_moved_the_wrong_way():
    """Every allow-list key has a looser direction, read from the code that uses it, and the step follows it."""
    keys = {k for k in er.shadow_allow_list() if not k.endswith("_enabled")}
    assert keys == set(er.LOOSER_SIGN)
    assert er.next_value("opening_drive_move_threshold", 0.0015, "looser") < 0.0015        # a lower threshold
    assert er.next_value("macd_rsi_rsi_low", 30.0, "looser") > 30.0
    assert er.next_value("macd_rsi_rsi_high", 70.0, "looser") < 70.0
    assert er.next_value("macd_rsi_adx_flat", 20.0, "looser") < 20.0
    assert er.next_value("macd_rsi_cooloff_min", 15.0, "looser") < 15.0
    assert er.next_value("macd_rsi_last_signal_min", 330.0, "looser") > 330.0
    assert er.next_value("signal_desk_mean_reversion_rsi_low", 30.0, "looser") > 30.0
    assert er.next_value("signal_desk_mean_reversion_rsi_high", 70.0, "looser") < 70.0
    assert er.next_value("signal_desk_macd_cross_floor", 0.2, "looser") > 0.2
    assert er.next_value("shadow_confidence_refusal_max_rows_per_day", 100, "looser") > 100
    for key in keys:
        assert er.next_value(key, DEFAULTS[key], "tighter") != er.next_value(key, DEFAULTS[key], "looser")
    with pytest.raises(ValueError):
        er.Hypothesis("opening_drive", "loosen", "opening_drive_move_threshold", 0.0015, 0.0025, 0, 0, 0.0, 1,
                      "e", "r", "j", "x")                                                # raised: that is tighter


def test_a_step_was_not_on_the_grid():
    assert er.GRID_FRACTION == DEAD_ZONE_FRACTION
    lo, hi = BOUNDS["macd_rsi_rsi_low"]
    assert er.key_grid("macd_rsi_rsi_low")[:3] == (lo, hi, pytest.approx(0.02 * (hi - lo)))
    assert er.next_value("macd_rsi_rsi_low", 30.0, "looser") == pytest.approx(30.7)
    assert er.next_value("macd_rsi_rsi_low", 30.0, "tighter") == pytest.approx(29.3)
    assert er.next_value("opening_drive_move_threshold", 0.0015, "looser") == pytest.approx(0.00135)  # a tenth
    assert er.next_value("signal_desk_macd_cross_floor", 0.2, "looser") == pytest.approx(0.214)
    cap = er.next_value("shadow_confidence_refusal_max_rows_per_day", 100, "looser")
    assert cap == 110 and isinstance(cap, int)                   # a count stays a whole number, a tenth of 100
    assert er.next_value("shadow_confidence_refusal_max_rows_per_day", 100, "tighter") == 90
    assert "this review's own grid" in er.key_grid("shadow_confidence_refusal_max_rows_per_day")[3]
    # at the end of the grid there is no next value
    assert er.next_value("macd_rsi_rsi_low", hi, "looser") is None
    assert er.next_value("macd_rsi_rsi_low", lo, "tighter") is None
    assert er.next_value("macd_rsi_rsi_low", 44.9, "looser") == 45.0                   # clamped to the bound


def test_the_line_for_each_action_and_why_it_was_chosen():
    drive = _sample("opening_drive", what_if=(5, 0, -112.0))
    lines = _by_strategy(er.hypothesis_lines(
        _samples(opening_drive=drive),
        _funnels(opening_drive={"refused_confidence": 110}, signal_desk={"below_bar": 82, "no_signal": 200},
                 macd_rsi={"no-signal": 76, "no-contract": 1}),
        [_drive_stream(100)], GOOD, settings=SETTINGS))
    # the recorder hit its cap: the cap key, with the would-be trades as evidence
    assert lines["opening_drive"].action == "loosen"
    assert lines["opening_drive"].key == "shadow_confidence_refusal_max_rows_per_day"
    assert lines["opening_drive"].value == 110
    assert "would-be trades: n=5 independent, 0 wins" in lines["opening_drive"].evidence
    # views under the act bar: the floor, and the line says what the step cannot fix
    assert lines["signal_desk"].key == "signal_desk_macd_cross_floor"
    assert "not tunable here" in lines["signal_desk"].reason
    # a signal that died at the contract stage is not something its RSI line can loosen
    assert lines["macd_rsi"].action == "keep" and "downstream" in lines["macd_rsi"].reason
    quiet = _by_strategy(er.hypothesis_lines(_samples(), _funnels(macd_rsi={"no-signal": 77}), [], GOOD,
                                             settings=SETTINGS))
    assert quiet["macd_rsi"].action == "loosen" and quiet["macd_rsi"].key == "macd_rsi_rsi_low"
    at_end = _by_strategy(er.hypothesis_lines(_samples(), _funnels(macd_rsi={"no-signal": 77}), [], GOOD,
                                              settings={**SETTINGS, "macd_rsi_rsi_low": 45.0}))
    assert at_end["macd_rsi"].action == "keep" and "end of its grid" in at_end["macd_rsi"].reason
    unread = _by_strategy(er.hypothesis_lines(_samples(), _funnels(macd_rsi={"no-signal": 77}), [], GOOD,
                                              settings={}))
    assert unread["macd_rsi"].action == "keep" and "could not be read" in unread["macd_rsi"].reason
    lost = _by_strategy(er.hypothesis_lines(
        _samples(macd_rsi=_sample("macd_rsi", n=3, wins=1, net=-20.0, recent=(5.0, -20.0), worst=("macd_rsi", "C"))),
        _funnels(), [], GOOD, settings=SETTINGS))
    assert lost["macd_rsi"].action == "tighten" and lost["macd_rsi"].value < lost["macd_rsi"].current
    won = _by_strategy(er.hypothesis_lines(
        _samples(macd_rsi=_sample("macd_rsi", n=3, wins=2, net=20.0, recent=(20.0,))), _funnels(), [], GOOD,
        settings=SETTINGS))
    assert won["macd_rsi"].action == "keep" and "did not lose" in won["macd_rsi"].reason


def test_a_failed_shadow_strategy_was_deleted_not_switched_off():
    """Off is the strategy's own `<strategy>_enabled` row set to false, and only after it lost on each of
    its last three traded sessions; never a deletion."""
    assert not er.losing_sessions_in_a_row([-1.0, -2.0])
    assert er.losing_sessions_in_a_row([5.0, -1.0, -2.0, -3.0])
    assert not er.losing_sessions_in_a_row([-1.0, -2.0, 3.0])
    assert not er.losing_sessions_in_a_row([-1.0, 0.0, -3.0])                 # a flat session is not a loss
    with pytest.raises(ValueError):
        er.Hypothesis("macd_rsi", "off", "macd_rsi_rsi_low", None, False, 3, 0, -9.0, 3, "e", "r", "j", "x")
    with pytest.raises(ValueError):
        er.Hypothesis("macd_rsi", "off", "long_term_enabled", True, False, 3, 0, -9.0, 3, "e", "r", "j", "x")
    with pytest.raises(ValueError):
        er.Hypothesis("macd_rsi", "off", "macd_rsi_enabled", True, None, 3, 0, -9.0, 3, "e", "r", "j", "x")

    lines = _by_strategy(er.hypothesis_lines(
        _samples(macd_rsi=_sample("macd_rsi", n=2, wins=0, net=-9.0, sessions=3, recent=(-4.0, -5.0, -9.0)),
                 opening_drive=_sample("opening_drive", n=2, wins=0, net=-9.0, sessions=2, recent=(-5.0, -9.0))),
        _funnels(), [], GOOD, settings=SETTINGS))
    off = lines["macd_rsi"]
    assert (off.action, off.key, off.value) == ("off", "macd_rsi_enabled", False)
    text = er.Hypothesis.line(off)
    assert "never a deletion" in text and "a default the operator can change" in text and "last 3 traded" in text
    assert lines["opening_drive"].action != "off"                              # two losing sessions are not three


def test_a_change_was_judged_on_trades_before_its_version_bump():
    bump = OPEN + dt.timedelta(hours=3)
    before = [prediction(at=OPEN + dt.timedelta(hours=i * 2 - 8), resolution="WIN", pnl=50.0, rid=i + 1)
              for i in range(3)]
    after = [prediction(at=bump + dt.timedelta(hours=2 * i), resolution="LOSS", pnl=-7.0, rid=10 + i)
             for i in range(3)]
    judged = er.judge_change(before + after, bump)
    assert judged["independent_n"] == 3 and judged["wins"] == 0 and judged["net"] == -21.0
    assert er.judge_change(before + after, None)["wins"] == 3
    assert {r.id for r in er.after_bump(before + after, bump)} == {10, 11, 12}
    with pytest.raises(ValueError):
        er.after_bump(before, dt.datetime(2026, 11, 18, 12, 0))
    # a what-if row a risk rule refused is not a trade the strategy made
    refused = prediction(at=bump + dt.timedelta(hours=9), risk_allowed=False, refusing_rule="R7", rid=99)
    assert er.judge_change([refused], bump)["independent_n"] == 0
    # the daily sample follows the same rule: trades before the strategy's bump are not its trades
    rows = [dataclasses.replace(r, market_date=DAY) for r in before + after]
    sample = er.strategy_samples(rows, DAY, bumps={"opening_drive": bump})["opening_drive"]
    assert (sample.n, sample.wins, sample.net) == (3, 0, -21.0)
    assert er.strategy_samples(rows, DAY)["opening_drive"].wins == 3


def test_a_degraded_window_row_was_judged_as_a_trade_of_the_change():
    bump = OPEN
    rows = [prediction(at=bump + dt.timedelta(hours=2 * i), resolution="LOSS", pnl=-7.0, rid=i + 1)
            for i in range(4)]
    window = DegradedWindow(start=bump + dt.timedelta(hours=1, minutes=30),
                            end=bump + dt.timedelta(hours=5, minutes=30), cycles=2,
                            markers=("HOST GAP",), source="host_gap")
    kept = er.drop_degraded(rows, [window])
    assert [r.id for r in kept] == [1, 4]
    assert er.judge_change(kept, bump)["independent_n"] == 2
    assert er.strategy_samples(rows, DAY, [window])["opening_drive"].n == 2


def test_a_shadow_change_named_a_paper_or_pinned_key():
    allow, deny = er.shadow_allow_list(), er.deny_list()
    assert allow and deny and not (allow & deny)
    assert not any(k.startswith("long_term_") for k in allow)
    assert all(k in DEFAULTS for k in allow), sorted(k for k in allow if k not in DEFAULTS)
    must_deny = (set(NEVER_LOOSENED) | set(PROD_PINNED) | set(PROD_CEILINGS)
                 | {"learning_act_threshold", "chart_cap", "target_friction_multiple", "max_trades_per_day"}
                 | {k for k in DEFAULTS if k.startswith("long_term_")})
    assert must_deny <= deny
    for key in ("long_term_stop_fraction", "chart_cap", "learning_act_threshold", "target_friction_multiple",
                "stop_fraction", "max_cost_per_contract", "capital"):
        with pytest.raises(ValueError):
            er.Hypothesis("opening_drive", "loosen", key, 0.5, 0.6, 0, 0, 0.0, 1, "e", "r", "j", "x")
    with pytest.raises(ValueError):
        er.Hypothesis("opening_drive", "loosen", "not_a_setting", 0.5, 0.6, 0, 0, 0.0, 1, "e", "r", "j", "x")
    with pytest.raises(ValueError):
        er.Hypothesis("opening_drive", "sideways", "opening_drive_move_threshold", 0.5, 0.6, 0, 0, 0.0, 1,
                      "e", "r", "j", "x")
    ok = er.Hypothesis("opening_drive", "loosen", "opening_drive_move_threshold", 0.0015, 0.001, 0, 0, 0.0, 1,
                       "e", "r", "j", "x")
    assert ok.action == "loosen"


def test_the_changes_record_was_not_read_by_the_next_review():
    when = dt.datetime(2026, 11, 18, 17, 30, tzinfo=ET)
    changes = [er.Change("macd_rsi", "macd_rsi_rsi_low", when, "revert if net is below zero tomorrow")]
    text = "# report\n\n" + er.render_changes(changes) + "\n"
    assert er.parse_changes(text) == changes
    assert er.parse_changes("no block here") == []
    broken = text.replace('"macd_rsi_rsi_low"', '"long_term_stop_fraction"')
    assert er.parse_changes(broken) == []                    # a denied key is dropped, never carried
    with pytest.raises(ValueError):
        er.Change("opening_drive", "chart_cap", when, "r")
    with pytest.raises(ValueError):
        er.Change("opening_drive", "opening_drive_move_threshold", dt.datetime(2026, 11, 18, 17, 30), "r")


def test_the_settings_cache_was_written_by_the_review(tmp_path):
    """The values a line steps from are read from the bot's local settings cache; the cache is not changed,
    and an unreadable one is the code defaults, said in the note."""
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"macd_rsi_rsi_low": 40.0}))
    before = hashlib.sha256(cache.read_bytes()).hexdigest()
    settings, note = er.load_effective_settings(tmp_path)
    assert settings["macd_rsi_rsi_low"] == 40.0 and settings["macd_rsi_rsi_high"] == DEFAULTS["macd_rsi_rsi_high"]
    assert "local settings cache" in note and "TBOT_*" in note
    assert hashlib.sha256(cache.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config_cache.json"]
    absent, note = er.load_effective_settings(tmp_path / "nowhere")
    assert absent["macd_rsi_rsi_low"] == DEFAULTS["macd_rsi_rsi_low"] and "0 row(s)" in note
    cache.write_text("{not json")
    broken, note = er.load_effective_settings(tmp_path)
    assert broken["macd_rsi_rsi_low"] == DEFAULTS["macd_rsi_rsi_low"]
    defaults, note = er.default_settings()
    assert defaults["macd_rsi_rsi_low"] == DEFAULTS["macd_rsi_rsi_low"] and "code defaults" in note
