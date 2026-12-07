"""The golden payload of the Tesla chart (Part S, 7 Dec 2026): ``python -m tests._tsla_chart_golden`` writes ``tests/fixtures/tsla_chart_payload_2026_12_07.json``.

The input is fixed and recorded-shaped: the bot's own Webull bars of Tue 24 Nov 2026 up to 10:15 ET (``tests/fixtures/multi_tf``), the inputs the F2 gate's own runtime
prepares for that day, five gate notes written by the REAL ``entry_gate_verdict`` over that morning, and a small real-schema ledger with one buy and one sale. The page
tests (builder B, Part P1) run on the fixture file; ``tests/test_tsla_chart_payload.py::test_the_golden_payload_moved`` holds it equal to this builder's output.
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path

from tbot.market_calendar import session_for
from tbot.paper_trading.compute import long_term_entry_gate as gate
from tests import _long_term_f2_gate_support as gsup
from tests._daily_invariants_support import OCC_A, lot, stop_order
from tests._tsla_chart_support import (
    DAY,
    GOLDEN,
    at,
    cycle_view,
    ledger,
    minute_tape,
    read_only,
    runtime,
    view_mod,
)
from tests.eod_review_fixture import add_rejection

FIN = at(DAY, "10:15") + dt.timedelta(seconds=20)
WALL = FIN + dt.timedelta(seconds=25)


def golden_payload() -> dict:
    m = view_mod()
    s = session_for(DAY)
    rt, inp = runtime(DAY)
    notes = []
    for hhmm, direction in (("09:40", "down"), ("09:55", "down"), ("10:00", "up"), ("10:05", "down"), ("10:12", "down")):
        when = at(DAY, hhmm) + dt.timedelta(seconds=20)
        d = gate.entry_gate_verdict({"long_term_entry_gate": "multi_tf"}, rt, bar_mode="on", series=gsup.cycle_at(DAY, when), at=when, direction=direction,
                                    fires_today=lambda: 0)
        if d is not None and d.note:
            notes.append((when + dt.timedelta(seconds=18), "LONG_TERM_F2_GATE", "long_term: " + d.note))
    notes.append((at(DAY, "10:13") + dt.timedelta(seconds=18), "STAGE_ERROR", "long_term: F2 GATE FAILED: RuntimeError: a planted fault"))
    with tempfile.TemporaryDirectory() as tmp:
        conn, path = ledger(Path(tmp))
        for when, code, detail in notes:
            add_rejection(conn, at=when, code=code, detail=detail)
        lot(conn, OCC_A, at(DAY, "10:12") + dt.timedelta(seconds=7), price=8.00, order_id="golden-buy")
        stop_order(conn, when=at(DAY, "10:14"), occ=OCC_A, printed_bid=6.80, fill_price=6.80, order_id="golden-sell", fill_delay_s=2.0)
        conn.close()
        ro = read_only(path)
        reads = m.read_chart_ledger(ro, DAY, s.open, s.close)
        ro.close()
    view = cycle_view(minute_tape(DAY, FIN), inp)
    return m.tsla_chart_payload(view, WALL, reads, cycle_seconds=60.0, long_term_enabled=True, gate_mode="multi_tf")


if __name__ == "__main__":
    out = json.loads(json.dumps(golden_payload()))
    GOLDEN.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(f"wrote {GOLDEN} ({GOLDEN.stat().st_size} bytes)")
