"""R17-EVERY-REPORT (21 Nov 2026), join hunk H-R17-app-text: the MACD/RSI boot line's R17 clause.

The clause said "Rule R17 guards the TSLA report of 21 Oct 2026, after the close. In full mode it
refuses all orders from 19 to 22 Oct. In same-day mode (the paper default) it refuses only from
14:00 ET on 21 Oct until the report": a typed report and its dates, false since 22 Oct 2026. It is
printed only while ``macd_rsi_mode`` is ``act``, and no test read it. Now it is built from the rule
(`tbot.risk.r17_report`), as the other R17 texts are (`tests/test_r17_texts_follow_the_rule.py`).
"""
from __future__ import annotations

import datetime as dt
import re

import pytest

from tbot import app as app_module
from tbot.config import load_config
from tbot.data.events import earnings_coverage, same_day_cutoff
from tbot.market_calendar import ET
from tbot.risk import r17_report

FIXED_NOW = dt.datetime(2026, 11, 22, 12, 0, tzinfo=ET)


def _line(**extra) -> str:
    config = {**load_config(env={}), "macd_rsi_enabled": True, "macd_rsi_mode": "act", **extra}
    return app_module._report_macd_rsi(config, dict(config), {}, {}, bar_stage_mode="on")


def test_the_macd_boot_line_named_a_date_that_had_passed():
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(r17_report, "_now", lambda: FIXED_NOW)
        line = _line()
        event = earnings_coverage(FIXED_NOW, quiet=True).event
        stamp = same_day_cutoff(event).astimezone(ET).strftime("%a %d %b %Y %H:%M ET")
        assert "Rule R17 is the event blackout." in line, line
        assert stamp in line, line
        assert "every Tesla earnings report that lands at or after the close of its own day" in line
        for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", line.split("Rule R17", 1)[1].split("To stop", 1)[0]):
            assert len(sentence.split()) <= 25, (len(sentence.split()), sentence)
        for stale in ("21 Oct", "19 to 22 Oct", "refuses all orders", "guards the TSLA report"):
            assert stale not in line, (stale, line)
        # the rule changes under the line: the line follows
        mp.setattr(r17_report, "same_day_cutoff", lambda _event: None)
        changed = _line()
        assert stamp not in changed and "full blackout" in changed, changed


def test_the_macd_boot_line_in_shadow_said_nothing_about_r17():
    """Guard. In the shipped shadow mode the clause is empty, as before."""
    line = _line(macd_rsi_mode="shadow")
    assert "Rule R17" not in line
    assert not re.search(r"21 Oct", line)
