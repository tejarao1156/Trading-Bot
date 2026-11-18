"""The end-of-day review's hypotheses: no model, no value, floors, allow and deny lists, judging a change."""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.config import DEFAULTS, PROD_CEILINGS, PROD_PINNED
from tbot.market_calendar import ET, session_for
from tbot.research import eod_review as er
from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL
from tests.eod_review_fixture import DAY, OPEN, prediction

GOOD = er.DayQuality(False, ())


def _drive_stream(rows: int = 100) -> er.StreamStats:
    return er.StreamStats(
        strategy="opening_drive", kind="what_if", label=CONFIDENCE_REFUSAL_SIGNAL, rows=rows, contracts=17,
        graded=83, unknown=0, open=17, independent_n=4, independent_wins=0, independent_net=-90.0,
        raw_net=-1696.0, raw_wins=8, raw_losses=75, excluded_degraded=0, first_at=OPEN,
        last_at=OPEN + dt.timedelta(hours=4, minutes=39), refusing={}, sole={})


def _desk_funnel() -> dict[str, er.Funnel]:
    funnels = {s: er.Funnel(s) for s in er.STRATEGIES}
    funnels["signal_desk"].stages.update({"below_bar": 70, "no_signal": 200})
    return funnels


def test_a_degraded_day_produced_a_hypothesis():
    """Coverage under 90 percent, or any minute at L2 or lower, gives facts and no hypothesis."""
    session = session_for(DAY)
    low = er.Coverage(390, 300, 317, 300 / 390)
    ok = er.Coverage(390, 380, 380, 380 / 390)
    assert er.day_quality(low, {"L3": 390.0}).degraded
    assert er.day_quality(ok, {"L3": 389.0, "L2": 1.0}).degraded
    assert er.day_quality(er.Coverage(390, 0, 0, None), {"L3": 390.0}).degraded       # unknown is not healthy
    assert not er.day_quality(ok, {"L3": 390.0}).degraded                              # L3 is normal
    assert not er.day_quality(ok, {"L4": 390.0}).degraded

    bad = er.day_quality(low, {"L3": 390.0})
    args = dict(since_bump={}, refusal_cap=100)
    assert er.hypothesis_lines([_drive_stream()], _desk_funnel(), bad, **args) == []
    assert er.hypothesis_lines([_drive_stream()], _desk_funnel(), GOOD, **args)

    events = [(session.open - dt.timedelta(hours=1), "L3"), (session.open + dt.timedelta(minutes=100), "L2"),
              (session.open + dt.timedelta(minutes=110), "L3")]
    minutes = er.level_minutes(events, session)
    assert minutes == pytest.approx({"L3": 380.0, "L2": 10.0})
    assert er.level_minutes([], session) == {"unknown": 390.0}


def test_a_hypothesis_below_the_floor_named_a_value():
    hyps = er.hypothesis_lines([_drive_stream()], _desk_funnel(), GOOD, since_bump={}, refusal_cap=100)
    assert hyps
    for h in hyps:
        text = h.line()
        assert h.floor == er.INSUFFICIENT and er.INSUFFICIENT in text
        assert "nothing here sets it" in text
        for forbidden in (" to ", "->", "set to", "new value", " = "):
            assert forbidden not in text.replace("nothing here sets it", ""), (forbidden, text)
    names = {f.name for f in dataclasses.fields(er.Hypothesis)}
    assert not names & {"value", "new_value", "target", "proposed_value", "setting_value"}
    assert len(hyps) <= 5


def test_a_hypothesis_without_a_key_named_a_setting():
    h = next(x for x in er.hypothesis_lines([_drive_stream()], _desk_funnel(), GOOD, since_bump={},
                                            refusal_cap=100) if x.key is None)
    assert h.strategy == "signal_desk" and "a code change" in h.line()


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
            er.Hypothesis("opening_drive", key, "looser", "e", 0, 0, "j", "r")
    with pytest.raises(ValueError):
        er.Hypothesis("opening_drive", "not_a_setting", "looser", "e", 0, 0, "j", "r")
    with pytest.raises(ValueError):
        er.Hypothesis("opening_drive", "opening_drive_move_threshold", "sideways", "e", 0, 0, "j", "r")
    er.Hypothesis("opening_drive", "opening_drive_move_threshold", "looser", "e", 0, 0, "j", "r")


def test_a_failed_shadow_strategy_was_deleted_not_switched_off():
    """Off means the strategy's own `<strategy>_enabled` row, and only at both floors."""
    with pytest.raises(ValueError):
        er.Hypothesis("macd_rsi", "macd_rsi_rsi_low", "off", "e", 30, 15, "j", "r")
    off = er.Hypothesis("macd_rsi", "macd_rsi_enabled", "off", "e", 30, 15, "j", "never deleted")
    assert "macd_rsi_enabled" in off.line() and "never deleted" in off.line()
    with pytest.raises(ValueError):
        er.Hypothesis("macd_rsi", "long_term_enabled", "off", "e", 30, 15, "j", "r")

    losers = [prediction(at=OPEN + dt.timedelta(days=d, hours=2 * k), signal="macd_rsi", resolution="LOSS",
                         pnl=-10.0, rid=d * 10 + k + 1) for d in range(15) for k in range(2)]
    assert er.off_recommended(losers, sessions=15)[0] is True
    assert er.off_recommended(losers, sessions=14) == (False, [er.INSUFFICIENT])
    assert er.off_recommended(losers[:29], sessions=15) == (False, [er.INSUFFICIENT])
    winners = [dataclasses.replace(r, resolution="WIN", pnl_dollars=15.0) for r in losers]
    assert er.off_recommended(winners, sessions=15)[0] is False

    info = {"macd_rsi": {"independent_n": 30, "sessions": 15, "off": True, "off_reasons": ["x"]}}
    lines = er.hypothesis_lines([], {s: er.Funnel(s) for s in er.STRATEGIES}, GOOD, since_bump=info)
    assert [h.key for h in lines] == ["macd_rsi_enabled"] and lines[0].direction == "off"


def test_one_change_per_strategy_per_evening():
    funnels = {s: er.Funnel(s) for s in er.STRATEGIES}
    funnels["macd_rsi"].cycles = 70
    funnels["macd_rsi"].stages["no-signal"] = 69
    info = {"macd_rsi": {"independent_n": 30, "sessions": 15, "off": True, "off_reasons": ["x"]}}
    lines = er.hypothesis_lines([], funnels, GOOD, since_bump=info)
    assert [h.strategy for h in lines].count("macd_rsi") == 1


def test_the_changes_record_was_not_read_by_the_next_review():
    when = dt.datetime(2026, 11, 18, 17, 30, tzinfo=ET)
    changes = [er.Change("macd_rsi", "macd_rsi_rsi_low", when, "revert if net not above 0 at the floors")]
    text = "# report\n\n" + er.render_changes(changes) + "\n"
    assert er.parse_changes(text) == changes
    assert er.parse_changes("no block here") == []
    broken = text.replace('"macd_rsi_rsi_low"', '"long_term_stop_fraction"')
    assert er.parse_changes(broken) == []                    # a denied key is dropped, never carried
    with pytest.raises(ValueError):
        er.Change("opening_drive", "chart_cap", when, "r")
    with pytest.raises(ValueError):
        er.Change("opening_drive", "opening_drive_move_threshold", dt.datetime(2026, 11, 18, 17, 30), "r")


def test_a_degraded_window_row_was_judged_as_a_trade_of_the_change():
    from tbot.storage.shadow import DegradedWindow

    bump = OPEN
    rows = [prediction(at=bump + dt.timedelta(hours=2 * i), resolution="LOSS", pnl=-7.0, rid=i + 1)
            for i in range(4)]
    window = DegradedWindow(start=bump + dt.timedelta(hours=1, minutes=30), end=bump + dt.timedelta(hours=5, minutes=30),
                            cycles=2, markers=("HOST GAP",), source="host_gap")
    kept = er.drop_degraded(rows, [window])
    assert [r.id for r in kept] == [1, 4]
    assert er.judge_change(kept, bump)["independent_n"] == 2
