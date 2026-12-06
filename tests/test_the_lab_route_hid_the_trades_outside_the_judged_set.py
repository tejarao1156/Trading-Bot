"""S8 of the Shadow-tab fixes (22 Nov 2026), the served side: `/api/lab` rows.

The mistake. The route served `trades` and `net` (the judged trades) beside `equity` (the
whole portfolio) with nothing to say which trades the first two left out. The page drew
TRADES 21, NET -$63.64 and EQUITY $5,111.27 on a $5,000 book.

The standing carries `unjudged_trades` and `unjudged_net` (tests/test_a_lab_row_showed_net_
and_equity_over_different_trades.py). The route must serve them, additively, beside the
three figures, and the three must reconcile for a book with no open position.
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.shadow_learning.research.lab import BookSpec, LabBook, StrategyLab
from tbot.shadow_learning.research.lab_journal import LabJournal
from tbot.web.api import DashboardState, create_app

T0 = dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC)


def _trip(lab, book_id, i, *, entry, exit, level):
    occ = f"TSLA261218C{300000 + 1000 * i:08d}"
    opened = T0 + dt.timedelta(minutes=10 * i)
    closed = opened + dt.timedelta(minutes=5)
    common = {"book": book_id, "occ": occ, "dte": 30, "delta": 0.4, "confidence": 0.6,
              "carried_by": "chart", "unusual": False, "theo": None, "act_threshold": 0.0,
              "gates": "live", "trigger": "signal", "scheduled_at": "",
              "capability_level": level, "spread": 0.05}
    lab.journal.append({**common, "key": f"{book_id}|open|{occ}|{opened:%Y%m%dT%H%M}",
                        "event": "open", "ts": opened.isoformat(), "entry": entry,
                        "quantity": 1, "fees": 0.65, "friction": 0.0})
    lab.journal.append({**common, "key": f"{book_id}|close|{occ}|{closed:%Y%m%dT%H%M}",
                        "event": "close", "ts": closed.isoformat(),
                        "opened_at": opened.isoformat(), "entry": entry, "exit": exit,
                        "quantity": 1, "fees": 1.30, "exit_fees": 0.65, "friction": 0.0,
                        "net": round((exit - entry) * 100 - 1.30, 2), "held_hours": 0.083,
                        "reason": "target"})


def test_the_lab_route_hid_the_trades_outside_the_judged_set():
    cfg = load_config({"TBOT_DATA_DIR": "/tmp/p22-shadowtab-lab-unused"})
    spec = BookSpec(book_id="T_a", name="a fixture book", dte_min=1, dte_max=45,
                    max_cost_per_contract=800.0, max_hold_hours=2.0, target_fraction=0.50,
                    hypothesis="a fixture", capital=5000.0)
    lab = StrategyLab(config=cfg, books=[LabBook.build(spec)], journal=LabJournal(path=None))
    _trip(lab, "T_a", 0, entry=2.00, exit=2.60, level="L4")
    _trip(lab, "T_a", 1, entry=1.00, exit=2.75, level="L2")
    lab.replay()
    state = DashboardState()
    state.lab = lab

    body = TestClient(create_app(state)).get("/api/lab").json()
    row = body["books"][0]

    assert row["trades"] == 1
    assert row["unjudged_trades"] == 1, "the route did not serve what the row left out"
    assert row["unjudged_net"] == pytest.approx(173.70, abs=0.005)
    assert row["equity"] - row["capital"] - row["net"] == pytest.approx(
        row["unjudged_net"], abs=0.01), "TRADES, NET and EQUITY do not reconcile"
