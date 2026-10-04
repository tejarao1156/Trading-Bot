"""Shared fixtures for the capital-ledger tests (CAPITAL-CORE).

Not a test module. Everything here is a plain function so a test names what it
builds, and none of it touches the network, the clock or the operator's real
``~/.trading-bot``.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import sqlite3
from pathlib import Path

from tbot.broker.base import Fill
from tbot.market_calendar import ET
from tbot.risk.portfolio import CapitalApplied, Portfolio

FIXTURES = Path(__file__).parent / "fixtures"
UTC = dt.UTC
OCC_A = "TSLA260925C00400000"
OCC_B = "TSLA260925C00402500"

# A Sunday, a Monday after the close, and a Monday morning before the open:
# the three places a command can run, in Eastern. 2026-10-05 is a Monday.
SUNDAY_NOON = dt.datetime(2026, 10, 4, 12, 0, tzinfo=ET)
MONDAY_PREOPEN = dt.datetime(2026, 10, 5, 8, 0, tzinfo=ET)
MONDAY_MIDDAY = dt.datetime(2026, 10, 5, 11, 0, tzinfo=ET)
MONDAY_AFTER_CLOSE = dt.datetime(2026, 10, 5, 17, 0, tzinfo=ET)


def et(y: int, m: int, d: int, hh: int = 12, mm: int = 0) -> dt.datetime:
    return dt.datetime(y, m, d, hh, mm, tzinfo=ET)


def applied(kind: str, cents: int, *, recorded_at: dt.datetime,
            effective: dt.date | None = None, key: str | None = None) -> CapitalApplied:
    """A ``CapitalApplied`` as the storage layer would hand the book."""
    from tbot.storage.capital import next_session_date

    return CapitalApplied(
        event_key=key or f"{kind}:{cents}:{recorded_at.isoformat()}",
        kind=kind, amount_cents=cents,
        effective_date=effective or next_session_date(recorded_at),
        recorded_at=recorded_at)


def fill(symbol: str, qty: int, price: float, at: dt.datetime, *,
         fees: float = 0.0, venue: str = "webull", spread: float | None = None) -> Fill:
    return Fill(occ_symbol=symbol, quantity=qty, price=price, fees=fees,
                filled_at=at, spread_at_fill=spread, venue=venue)


def round_trip(pf: Portfolio, occ: str, *, paid: float, sold: float,
               day: dt.date, tag: str = "", fees: float = 0.0) -> None:
    """Buy one contract and sell it later the same day (Eastern session hours)."""
    buy = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
    sell = dt.datetime(day.year, day.month, day.day, 14, 0, tzinfo=ET)
    pf.apply_fill(fill(occ, 1, paid, buy, fees=fees), fill_key=f"buy-{occ}-{day}{tag}")
    pf.apply_fill(fill(occ, -1, sold, sell, fees=fees), fill_key=f"sell-{occ}-{day}{tag}")


def fixture_fill_rows() -> list:
    """The 93 recorded fills (``tests/fixtures/ledger_fills_2026-10-03.json``)."""
    from tests.test_capital_identity import fixture_rows

    return fixture_rows()


def stored_event(*, kind: str = "deposit", cents: int = 13582,
                 recorded_at: dt.datetime = SUNDAY_NOON, effective: str | None = None,
                 batch: str | None = None, index: int = 0, note: str | None = "test",
                 source: str = "test", capital_cents: int | None = 100000):
    """A ``CapitalEvent`` row exactly as ``load_capital_events`` would return it."""
    from tbot.storage.capital import CapitalEvent, next_session_date

    eff = effective or next_session_date(recorded_at).isoformat()
    bk = batch or f"{eff}:{kind}:{cents}"
    return CapitalEvent(
        event_key=f"{bk}:{index}", batch_key=bk, kind=kind, amount_cents=cents,
        effective_date=eff, recorded_at=recorded_at.astimezone(UTC).isoformat(),
        note=note, source=source, config_capital_cents=capital_cents)


def raw_insert(conn: sqlite3.Connection, **row) -> None:
    """Insert a capital_event row verbatim: how a hand-edited row is made."""
    cols = ["event_key", "batch_key", "kind", "amount_cents", "effective_date",
            "recorded_at", "note", "source", "config_capital_cents"]
    values = {"note": None, "source": "test", "config_capital_cents": None, **row}
    conn.execute(
        f"INSERT INTO capital_event ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' for _ in cols)})", [values[c] for c in cols])


def load_fixture_json() -> list[dict]:
    return json.loads((FIXTURES / "ledger_fills_2026-10-03.json").read_text())


def engine_for(portfolio: Portfolio, *, config: dict | None = None, **kw):
    """A dry-run ``Engine`` over ``portfolio``: enough to call ``_account_state``."""
    from tbot.broker.simulator import SimulatedBroker
    from tbot.config import load_config
    from tbot.engine import Engine
    from tbot.ops.health import CapabilityLadder, SourceRegistry

    open_ = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    for name in registry.sources:
        registry.get(name).record_success(open_.astimezone(UTC), content_ts=open_.astimezone(UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(open_, market_open=True)
    ladder.evaluate(open_, market_open=True)
    args = dict(
        ladder=ladder, portfolio=portfolio, broker=SimulatedBroker(clock=open_),
        config=config or load_config(env={}), fetch_news=lambda now: [],
        fetch_chain=lambda now: None, propose=lambda snap, clusters, result: [],
        dry_run=True)
    args.update(kw)
    return Engine(**args)


ACCOUNT_AT = dt.datetime(2026, 9, 3, 15, 0, tzinfo=UTC)


@contextlib.contextmanager
def tbot_logs(level: int = logging.INFO):
    """Collect every ``tbot.*`` record, surviving ``app.build``'s ``configure_logging``.

    ``build`` calls ``logging.basicConfig(force=True)``, which strips every ROOT
    handler -- including the one ``caplog`` installs -- so a test that builds an
    application cannot use ``caplog`` for what happens after. A handler on the
    ``tbot`` logger itself survives it.
    """
    records: list[logging.LogRecord] = []

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("tbot")
    handler = _Collect(level)
    previous = logger.level
    logger.addHandler(handler)
    logger.setLevel(level)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)
