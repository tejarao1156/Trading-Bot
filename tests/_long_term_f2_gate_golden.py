"""The scenarios of the F2 gate's "off is today" golden (G-W, 6 Dec 2026).

``scenarios()`` runs the REAL ``app._long_term_intents`` on a handful of cycles and returns plain JSON-able dicts. It uses only what the function
had before the gate (no ``long_term_gate`` argument), so the SAME file runs on the base commit ``34d2eecf`` (where it wrote the golden file
``tests/fixtures/long_term_f2_gate_off_golden.json``: ``python -m tests._long_term_f2_gate_golden > file``) and on the head with
``long_term_entry_gate`` ``legacy_1m`` (the test compares the two).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import sys

from tbot.app import _long_term_intents
from tbot.config import DEFAULTS, load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.web.api import DashboardState
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import tape
from tests.test_risk_rules import quote

DAY = dt.date(2026, 11, 10)


def _quotes(day):
    expiry = day + dt.timedelta(days=28)
    return [quote(occ_symbol=f"TSLA{expiry:%y%m%d}C00410000", expiry=expiry, strike=410.0, right="C", delta=0.35, bid=4.00, ask=4.10),
            quote(occ_symbol=f"TSLA{expiry:%y%m%d}P00390000", expiry=expiry, strike=390.0, right="P", delta=-0.35, bid=4.00, ask=4.10)]


def _dump(intents, result):
    out = []
    for i in intents:
        d = dataclasses.asdict(i)
        out.append(d)
    return {"intents": json.loads(json.dumps(out, default=str, sort_keys=True)), "errors": list(result.errors)}


def scenarios() -> dict:
    out = {}
    for name, hour, minute, last in (("up_1000", 10, 0, 401.0), ("down_1000", 10, 0, 399.0), ("flat_1000", 10, 0, 400.2),
                                     ("up_0935", 9, 35, 401.0), ("down_1500", 15, 0, 399.0)):
        at = dt.datetime(2026, 11, 10, hour, minute, tzinfo=ET)
        config = load_config({"TBOT_LONG_TERM_ENABLED": "true"})
        if "long_term_entry_gate" in DEFAULTS:
            config["long_term_entry_gate"] = "legacy_1m"
        state = DashboardState()
        result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
        snapshot = ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=400.0, quotes=_quotes(DAY))
        intents = _long_term_intents(snapshot, result, config=config, state=state, log=LongTermLog(path=None), asof=DAY,
                                     bar_stage=tape(DAY, at, last))
        out[name] = _dump(intents, result)
    return out


if __name__ == "__main__":
    json.dump(scenarios(), sys.stdout, indent=1, sort_keys=True)
