"""The Kronos watcher's import closure can reach no broker, engine, risk module or
app, defines nothing that places, cancels or previews an order, and spells no order
call -- and no row it writes carries a field that could be mistaken for a price, a
size, a strike or a limit.

Copies the exact scan ``tests/test_macd_rsi_watch_logic.py::test_a_shadow_trade_sent_an_order``
uses for the MACD/RSI watcher (itself borrowed from the
deleted pre-market probe's test, now ``tests/_order_scan_support.py``), over the Kronos module list instead.
CLAUDE.md section 3: "A model has no field in which to express a price, size, limit
or contract. This is enforced structurally by the schemas and by test, not by
convention."
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

from tbot.compute.kronos_forecast import KronosReading
from tests._order_scan_support import order_capability_findings, tbot_closure

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

KRONOS_MODULES = ("research/kronos_watcher.py", "compute/kronos_forecast.py",
                  "storage/kronos_log.py")

# The same forbidden set `test_a_shadow_row_carried_an_order_intent_field` uses for the
# MACD/RSI shadow, extended by two for Kronos specifically (a forecast is even more
# naturally mistaken for tradeable numbers than an indicator reading is).
FORBIDDEN_FIELD_TOKENS = {"price", "limit", "limit_price", "quantity", "qty", "order",
                          "order_id", "intent", "occ_symbol", "contract", "account", "tif",
                          "strike", "size"}


def test_a_kronos_forecast_sent_an_order():
    for module in KRONOS_MODULES:
        path = SRC / "tbot" / module
        assert path.exists(), path
        assert order_capability_findings(path, SRC) == [], module

    closure = tbot_closure(SRC / "tbot" / "research" / "kronos_watcher.py", SRC)
    assert "tbot.compute.kronos_forecast" in closure
    assert "tbot.storage.kronos_log" in closure
    for forbidden in ("tbot.broker", "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.app"):
        assert not any(name == forbidden or name.startswith(forbidden + ".")
                       for name in closure), (forbidden, sorted(closure))

    # and the forecast module's own closure is equally clean on its own
    fc_closure = tbot_closure(SRC / "tbot" / "compute" / "kronos_forecast.py", SRC)
    for forbidden in ("tbot.broker", "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.app"):
        assert not any(name == forbidden or name.startswith(forbidden + ".")
                       for name in fc_closure), (forbidden, sorted(fc_closure))


def test_the_kronos_scan_can_say_no(tmp_path):
    """The scanner must be able to fail: a module that imports the broker directly."""
    bad = tmp_path / "bad.py"
    bad.write_text("import tbot.broker.base\n\ndef f():\n    client.place_order(1)\n")
    assert order_capability_findings(bad, SRC)


def test_a_kronos_row_carried_a_price_or_size_field():
    names = {f.name for f in dataclasses.fields(KronosReading)}
    hit = {n for n in names if any(tok in n.lower() for tok in FORBIDDEN_FIELD_TOKENS)}
    assert hit == set(), hit


def test_a_kronos_log_row_carried_a_price_or_size_field(tmp_path):
    """Builds a real forecast row the way ``kronos_watcher`` does, and scans the keys
    actually written to disk -- not only the dataclass, which could drift from what a
    caller adds on top (``context_last_close`` and friends)."""
    import datetime as dt
    import json

    from test_kronos_forecast_point_in_time import FakePredictor, bars_ending_at, et

    from tbot.research.kronos_watcher import KronosWatcher

    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - dt.timedelta(minutes=1), 40)
    watcher = KronosWatcher(data_dir=str(tmp_path), config={"kronos_watch_enabled": True},
                            env={}, tsla_bars=lambda n: bars,
                            predictor_factory=lambda: FakePredictor(), horizons_minutes=(5,))
    watcher.run_cycle(now)
    day = now.date()
    path = watcher.log.path_for("TSLA", day)
    for line in path.read_text().splitlines():
        row = json.loads(line)
        hit = {k for k in row if any(tok in k.lower() for tok in FORBIDDEN_FIELD_TOKENS)}
        assert hit == set(), (row.get("kind"), hit)


def test_kronos_modules_do_not_import_webull_quotes():
    """Only the application reads the quotes module
    (``test_exactly_one_place_in_the_live_path_reads_this_module``'s own rule, copied):
    the watcher is handed a plain callable, never the client itself."""
    for module in KRONOS_MODULES:
        text = (SRC / "tbot" / module).read_text()
        assert "webull_quotes" not in text, module
        assert "WebullQuotes" not in text, module
