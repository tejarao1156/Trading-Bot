"""CONSOLE-RELIABILITY (13 Nov 2026), named after the mistake: an all-day chain-data
outage and a genuinely boring, quiet market day both reached the model as the identical
word, ``"unknown"`` -- collapsed by ``Shadow._run_daily_review`` the moment
``ReviewInputsDoor.chain_health`` returned :class:`~tbot.llm.jev_inputs.Unreadable`
instead of a real :class:`~tbot.llm.daily_review_inputs.ChainHealthNote`.

13 Nov 2026 was a real instance: Webull's option-chain snapshot never once cleared the
required 90% coverage floor all day, so ``chain_summary`` has zero rows for that date.
Once the daily review's own reliability fix lets it catch up on a day like that, it must
not conclude "quiet day, nothing happened" when the truth is "the data feed was down."

This only matters on a day where the TRADES_REASONABLE question is actually asked
(``trades_today > 0`` for at least one strategy) -- the move/gex bucket words only ever
reach ``build_trades_prompt``, never the funnel question. A pure zero-trade day (no
strategy fired at all) is a separate, already-flagged gap in ``door.funnel()``'s own
Unreadable handling, not this one.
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


def test_an_all_day_chain_outage_reads_as_data_unavailable_not_unknown(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)        # opening_drive: 1 real trade today
    # Deliberately no chain_summary rows written for MON -- a real all-day outage.
    sent: list[tuple[str, str, str]] = []

    def capture(self, panel, strategy, question, prompt, day, now, max_out_tokens=0):
        sent.append((strategy, question, prompt))
        return [], (0, 0, 0)

    monkeypatch.setattr(llm_shadow.Shadow, "_ask_review_panel", capture)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _OneModelRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)

    report = llm_shadow.PassReport(at=AFTER_CLOSE)
    rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)

    by = {(s, q): p for s, q, p in sent}
    trades_prompt = by[("opening_drive", "trades_reasonable")]
    assert "bucketed: data_unavailable" in trades_prompt, trades_prompt
    assert "bucketed: unknown" not in trades_prompt, trades_prompt
