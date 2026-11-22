"""W3-REVIEW (21 Nov 2026), named after the mistake: the review's `off` action switched a shadow strategy off after three
losing sessions, and every `<strategy>_enabled` key sat on the shadow allow-list.

The operator, 21 Nov 2026, 19:44:20 ET (line 11, D8): "So give me another shadow that if you're doing it in the shadow,
then you have to update the parameters and rerun it again. Not stopping it. Anyway, we'll be doing every day, right? We'll
be changing every day. We'll be enhancing the parameters every day." A shadow strategy is NEVER switched off by the review.
Three losing sessions in a row is a line in the report AND a step aimed at the losses.
"""
from __future__ import annotations

import pytest

from tbot.research import eod_review as er
from tests.test_eod_review_hypotheses import (
    GOOD,
    SETTINGS,
    _by_strategy,
    _funnels,
    _sample,
    _samples,
)


def test_a_shadow_strategy_was_switched_off_after_three_losing_days():
    assert "off" not in er.ACTIONS
    with pytest.raises(ValueError):
        er.Hypothesis("macd_rsi", "off", "macd_rsi_enabled", True, False, 3, 0, -9.0, 3, "e", "r", "j", "x")
    losing = _sample("macd_rsi", n=2, wins=0, net=-9.0, sessions=3, recent=(-4.0, -5.0, -9.0), worst=("macd_rsi", "C"))
    lines = _by_strategy(er.hypothesis_lines(_samples(macd_rsi=losing), _funnels(), [], GOOD, settings=SETTINGS))
    line = lines["macd_rsi"]
    assert line.action == "tighten", "three losing sessions give a step aimed at the losses"
    assert line.key == "macd_rsi_rsi_low" and not line.key.endswith("_enabled")
    assert "SWITCH OFF" not in er.Hypothesis.line(line)
    assert "three" in line.reason or "3" in line.reason, "the line says the streak is why"


def test_three_losing_sessions_with_no_trade_today_still_made_no_off_line():
    """The streak counts the last three TRADED sessions. A day with no trade (and so no side that lost today) cannot
    name a side, so it is a keep that says why, never an off line."""
    losing = _sample("macd_rsi", n=0, sessions=3, recent=(-4.0, -5.0, -9.0))
    lines = _by_strategy(er.hypothesis_lines(_samples(macd_rsi=losing), _funnels(), [], GOOD, settings=SETTINGS))
    assert lines["macd_rsi"].action in ("tighten", "keep", "loosen")
    assert lines["macd_rsi"].key is None or not lines["macd_rsi"].key.endswith("_enabled")


def test_an_enabled_key_was_on_the_shadow_allow_list():
    assert not [k for k in er.shadow_allow_list() if k.endswith("_enabled")]
    for key in ("macd_rsi_enabled", "opening_drive_enabled", "signal_desk_enabled", "macd_rsi_mode", "signal_desk_mode"):
        assert er.is_denied(key), key                    # a tuning line may never name a switch or a tier
    assert set(er.PINNED_KEYS_THE_REVIEW_MAY_TUNE) == {"opening_drive_move_threshold"}
    assert set(er.LOOSER_SIGN) == er.shadow_allow_list(), "every allow-listed key has a looser direction, and no more"


def test_the_off_streak_constant_and_text_are_gone():
    assert not hasattr(er, "OFF_AFTER_LOSING_SESSIONS") or er.OFF_AFTER_LOSING_SESSIONS == 3, \
        "the streak length may stay as the length of the losing run that triggers a step"
    text = " ".join(er.Hypothesis.line(h) for h in er.hypothesis_lines(
        _samples(macd_rsi=_sample("macd_rsi", n=2, net=-9.0, sessions=3, recent=(-4.0, -5.0, -9.0),
                                  worst=("macd_rsi", "P"))), _funnels(), [], GOOD, settings=SETTINGS))
    assert "SWITCH OFF" not in text and "_enabled" not in text.replace("`<strategy>_enabled`", "")
