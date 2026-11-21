"""GA-D17 / UI-17 (gap hunt, 20 Nov 2026), named after the mistake: ``aggregate_too_strict`` counted
only the "yes" answers, so a funnel panel that said "unclear" to everything came out
``NOT_TOO_STRICT``: unknown read as no. On 19 and 20 Nov 5 of 5 unclear answers gave two such
verdicts on the dashboard's daily-review rows. "Not too strict" is a conclusion: it needs at least
``MIN_PANEL_ANSWERED`` models that decided.
"""
from __future__ import annotations

import datetime as dt

import pytest
from _jev_support import build_rig, drive_log
from _llm_gate_support import MON

from tbot.agents.schemas import YesNo
from tbot.llm import shadow as llm_shadow
from tbot.llm.daily_review import (
    MIN_PANEL_ANSWERED,
    FunnelCheck,
    TooStrictAnswer,
    aggregate_too_strict,
    too_strict_threshold_for,
)
from tbot.llm.router import ModelSpec


def _panel(*verdicts):
    return [(f"m{i}", TooStrictAnswer(v, "")) for i, v in enumerate(verdicts)]


@pytest.mark.parametrize("strategy", ["macd_rsi", "opening_drive", "signal_desk", "long_term"])
@pytest.mark.parametrize("size", [2, 3, 4])
def test_an_all_unclear_funnel_panel_read_as_not_too_strict(strategy, size):
    verdict = aggregate_too_strict(strategy, _panel(*[YesNo.UNCLEAR] * size))
    assert verdict is FunnelCheck.INSUFFICIENT_PANEL, (
        f"{size} unclear answers were read as {verdict.value}")


def test_one_decided_answer_beside_an_unclear_one_is_not_a_conclusion():
    assert aggregate_too_strict("macd_rsi", _panel(YesNo.NO, YesNo.UNCLEAR)
                                ) is FunnelCheck.INSUFFICIENT_PANEL
    assert aggregate_too_strict("macd_rsi", _panel(YesNo.YES, YesNo.UNCLEAR)
                                ) is FunnelCheck.INSUFFICIENT_PANEL


def test_two_decided_no_answers_are_still_not_too_strict():
    assert MIN_PANEL_ANSWERED == 2
    assert aggregate_too_strict("macd_rsi", _panel(YesNo.NO, YesNo.NO, YesNo.UNCLEAR)
                                ) is FunnelCheck.NOT_TOO_STRICT
    assert aggregate_too_strict("macd_rsi", _panel(YesNo.YES, YesNo.NO)
                                ) is FunnelCheck.NOT_TOO_STRICT


def test_enough_yes_answers_still_reach_too_strict_whatever_else_was_said():
    assert aggregate_too_strict("macd_rsi", _panel(YesNo.YES, YesNo.YES, YesNo.UNCLEAR)
                                ) is FunnelCheck.TOO_STRICT
    # the higher-stakes strategy needs one yes: an unclear beside it does not take it back
    assert too_strict_threshold_for("long_term") == 1
    assert aggregate_too_strict("long_term", _panel(YesNo.YES, YesNo.UNCLEAR)
                                ) is FunnelCheck.TOO_STRICT


def test_fewer_than_the_panel_floor_is_still_insufficient_first():
    assert aggregate_too_strict("macd_rsi", _panel(YesNo.NO)) is FunnelCheck.INSUFFICIENT_PANEL


# ---------------------------------------------------------------- through the real pass
AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


class _Router:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return [ModelSpec("free/alpha:free", "openrouter", supports_json=True),
                ModelSpec("free/beta:free", "openrouter", supports_json=True)]


def test_the_board_wrote_not_too_strict_for_a_panel_that_said_unclear(tmp_path, monkeypatch):
    from tbot.llm.daily_review_board import read_board

    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)

    def ask_panel(self, panel, strategy, question, prompt, day, now, max_out_tokens=0):
        if question == "funnel_too_strict":
            reply = '{"verdict": "unclear", "reason": "not enough to say"}'
            return [("free/alpha:free", reply), ("free/beta:free", reply)], (4, 4, 2)
        if question.startswith("discussion_r"):
            return [("free/alpha:free", "some real discussion words")], (4, 4, 1)
        return [], (0, 0, 0)

    monkeypatch.setattr(llm_shadow.Shadow, "_ask_review_panel", ask_panel)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _Router)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)
    rig.shadow._run_daily_review(llm_shadow.PassReport(at=AFTER_CLOSE), AFTER_CLOSE, MON)

    days = read_board(rig.data_dir / "llm_daily_review_board.json")
    today = next(d for d in days if d["market_date"] == MON.isoformat())
    verdicts = [row["funnel_question"]["verdict"] for row in today["strategies"]
                if row["funnel_question"]["asked"]]
    assert verdicts, "no funnel question was asked: the premise of this test moved"
    assert set(verdicts) == {FunnelCheck.INSUFFICIENT_PANEL.value}, verdicts
