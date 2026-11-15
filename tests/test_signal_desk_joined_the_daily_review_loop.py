"""CONSOLE-RELIABILITY (13 Nov 2026): signal_desk is now a 4th member of
``Shadow._run_daily_review``'s own strategy loop, alongside opening_drive/macd_rsi/
long_term -- only safe to add once `FUNNEL_SIGNAL_TAGS`/`FUNNEL_SIGNAL_TABLES` (and the
new `signal_desk_fires_on`) actually know about it; confirmed by
``tests/test_a_strategys_own_failure_did_not_cost_the_other_strategies_review.py``'s own
per-strategy isolation fix that even a crash here would no longer cost the other 3.
"""
from __future__ import annotations

import datetime as dt

from _jev_support import build_rig
from _llm_gate_support import MON

from tbot.llm import shadow as llm_shadow
from tbot.llm.daily_review_board import read_board
from tbot.llm.router import ModelSpec

AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


class _OneModelRouter:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return [ModelSpec("free/alpha:free", "openrouter", supports_json=True)]


def test_signal_desk_is_asked_and_appears_in_the_board_on_a_quiet_day(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    # Deliberately no shadow_prediction rows for any strategy -- a genuinely quiet day.
    sent: list[tuple[str, str, str]] = []

    def capture(self, panel, strategy, question, prompt, day, now, max_out_tokens=0):
        sent.append((strategy, question, prompt))
        return [], (0, 0, 0)

    monkeypatch.setattr(llm_shadow.Shadow, "_ask_review_panel", capture)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _OneModelRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)

    report = llm_shadow.PassReport(at=AFTER_CLOSE)
    rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    strategies_asked = {s for s, _q, _p in sent}
    assert "signal_desk" in strategies_asked, "signal_desk must be asked like the other 3"

    board_path = rig.data_dir / "llm_daily_review_board.json"
    days = read_board(board_path)
    assert days is not None
    today = next(d for d in days if d["market_date"] == MON.isoformat())
    strategies_in_board = {row["strategy"] for row in today["strategies"]}
    assert strategies_in_board == {"opening_drive", "macd_rsi", "long_term", "signal_desk"}
