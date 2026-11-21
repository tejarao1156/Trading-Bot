"""S-C10 (gap hunt, 20 Nov 2026): the review's desk sentence said a shadow-only act threshold "needs a code
change". It was built on 18 Nov 2026 (DESK-SHADOW-BAR): ``signal_desk_shadow_bar_enabled`` and
``signal_desk_shadow_act_threshold`` are settings, and a view under the act bar that reaches the shadow bar
is recorded as a what-if row."""
from __future__ import annotations

from tbot.config import DEFAULTS
from tbot.research import eod_review as er
from tests.test_eod_review_hypotheses import GOOD, SETTINGS, _funnels, _samples

HELD = _funnels(signal_desk={"below_bar": 82, "no_signal": 200})
WITH_BAR = {**SETTINGS, "learning_act_threshold": 0.33, "chart_cap": 0.35}


def _desk(settings):
    lines = er.hypothesis_lines(_samples(), HELD, [], GOOD, settings=settings)
    return {h.strategy: h for h in lines}["signal_desk"]


def test_the_review_said_a_shadow_bar_needed_code():
    on = _desk({**WITH_BAR, "signal_desk_shadow_bar_enabled": True, "signal_desk_shadow_act_threshold": 0.08})
    assert on.action == "keep" and on.key is None
    assert "code change" not in on.reason
    assert "signal_desk_shadow_act_threshold" in on.reason and "0.08" in on.reason
    assert "what-if" in on.reason and "ON" in on.reason
    assert "0.264" in on.reason                       # the chart cap's figure is still said


def test_the_desk_sentence_says_what_the_switch_does_when_it_is_off_or_unread():
    off = _desk({**WITH_BAR, "signal_desk_shadow_bar_enabled": False, "signal_desk_shadow_act_threshold": 0.08})
    assert "code change" not in off.reason
    assert "signal_desk_shadow_bar_enabled" in off.reason and "OFF" in off.reason
    assert "a setting" in off.reason
    unread = {k: v for k, v in WITH_BAR.items()
              if k not in ("signal_desk_shadow_bar_enabled", "signal_desk_shadow_act_threshold")}
    nothing = _desk(unread)
    assert "code change" not in nothing.reason
    assert "signal_desk_shadow_bar_enabled" in nothing.reason and "not read" in nothing.reason


def test_the_desk_sentence_follows_the_code_defaults_the_review_reads():
    defaults = _desk({**DEFAULTS})
    assert defaults.action == "keep" and "code change" not in defaults.reason
    assert str(DEFAULTS["signal_desk_shadow_act_threshold"]) in defaults.reason
