"""CONSOLE-RELIABILITY (13 Nov 2026), named after the mistake: before this fix, ANY
exception raised while processing ONE strategy inside ``Shadow._run_daily_review``'s own
loop aborted the WHOLE function -- both board writes (the discussion board and the main
board) happen only once, after the entire loop finishes, so a single strategy's own bug
(a bad fire-log read, a KeyError from a lookup that does not yet know a 4th strategy)
silently discarded every OTHER strategy's already-obtained answers for that day too,
while the outer gate (CONSOLE-RELIABILITY's own retry fix) still only retries the WHOLE
attempt from scratch.

This mirrors the existing resilience CLAUDE.md section 6 already requires elsewhere in
this codebase ("A cycle never raises. A failing stage is recorded and the loop
continues") -- and the exact pattern already used two lines above the loop body's own
``trades &gt;= UNREADABLE_FIRES: continue``, just not previously applied to the WHOLE
per-strategy block.
"""
from __future__ import annotations

import datetime as dt

from _jev_support import build_rig, drive_log
from _llm_gate_support import MON

from tbot.llm import shadow as llm_shadow
from tbot.llm.router import ModelSpec

AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


class _OneModelRouter:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return [ModelSpec("free/alpha:free", "openrouter", supports_json=True)]


def test_one_strategys_exception_does_not_discard_the_others_rows(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)   # opening_drive: 1 real trade today
    sent: list[tuple[str, str, str]] = []

    def capture(self, panel, strategy, question, prompt, day, now, max_out_tokens=0):
        sent.append((strategy, question, prompt))
        return [], (0, 0, 0)

    real_trades_today_for = llm_shadow.trades_today_for

    def raises_for_opening_drive(strategy, data_dir, day, *, ledger_path=None):
        if strategy == "opening_drive":
            raise KeyError("opening_drive")       # simulates the Feature-3 crash risk
        return real_trades_today_for(strategy, data_dir, day, ledger_path=ledger_path)

    monkeypatch.setattr(llm_shadow.Shadow, "_ask_review_panel", capture)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _OneModelRouter)
    monkeypatch.setattr(llm_shadow, "trades_today_for", raises_for_opening_drive)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)

    report = llm_shadow.PassReport(at=AFTER_CLOSE)
    rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    strategies_asked = {s for s, _q, _p in sent}
    assert "opening_drive" not in strategies_asked, "the failing strategy itself was skipped"
    assert "macd_rsi" in strategies_asked, "macd_rsi's own review must still have run"
    assert "long_term" in strategies_asked, "long_term's own review must still have run"
    assert "signal_desk" in strategies_asked, "signal_desk's own review must still have run"
    assert any("opening_drive" in e for e in report.errors), (
        "the failure must be named on the report, not swallowed silently")

    from tbot.llm.daily_review_board import read_board
    board_path = rig.data_dir / "llm_daily_review_board.json"
    days = read_board(board_path)
    assert days is not None, "the board must still be written despite one strategy failing"
    today = next(d for d in days if d["market_date"] == MON.isoformat())
    strategies_in_board = {row["strategy"] for row in today["strategies"]}
    assert strategies_in_board == {"macd_rsi", "long_term", "signal_desk"}, (
        "opening_drive is absent (it failed), the other two are present (they succeeded)")
