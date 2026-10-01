"""Shared builders for the trade post-mortem WIRING tests (not collected: no ``test_`` prefix).

PM-1 built and tested the writer, the reader and the pure module. These helpers
build what PM-2 has to prove: a real ``Application`` whose ``run_once`` is the
entry point the operator's process starts at, a ledger holding trade #1 of
28 Sep 2026 (the real one, from ``postmortem_golden_trades.json``), the recorded
book on disk, and a dashboard reading the same ledger file.
"""
from __future__ import annotations

import datetime as dt
import pathlib

from fastapi.testclient import TestClient

from tbot import app as app_mod
from tbot.storage.trades import rebuild_portfolio, record_order
from tbot.web.api import DashboardState, create_app
from tests.postmortem_support import golden, later_row, when, write_book
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order

TRADE = golden()[0]
OCC = TRADE["occ_symbol"]
EXIT_AT = when(TRADE["exit_fill"]["at"])
AFTER = dt.datetime(2026, 9, 29, 14, 0, tzinfo=dt.UTC)
"""The morning after trade #1: its session is over, so the book is complete."""


def make_app(tmp_path, *, env: dict | None = None):
    """A real application on a temporary data directory, with the cycle's
    network stages replaced by nothing. ``run_once`` is the real one."""
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path / "data"), "TBOT_DRY_RUN": "true",
                         **(env or {})})
    app.engine.fetch_chain = lambda now: None
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {}
    app.engine.reconciled = True
    app.quote_reader = None
    app.spot_rotation = None
    if app.dashboard is not None:
        app.dashboard.regime_reader = None
    app.config["parquet_dir"] = str(tmp_path / "pq")
    return app


def trade_one(conn, *, venue="webull", exit_venue=None, suffix="1", occ=None, n=0):
    """Trade ``n`` of the eleven real ones (default #1) in the ledger: one buy order, one
    sell order. ``n`` picks the golden trade; the contract is its own unless ``occ`` says."""
    t = golden()[n]
    occ = occ or t["occ_symbol"]
    record_order(conn, order(f"e{suffix}", qty=1, price=t["entry_fill"]["price"], limit=1.0,
                             venue=venue, at=when(t["entry_fill"]["at"]), occ=occ,
                             fees=t["entry_fill"]["fees"], meta=t["entry_meta"]))
    record_order(conn, order(f"x{suffix}", qty=-1, price=t["exit_fill"]["price"], limit=0.5,
                             venue=exit_venue or venue, at=when(t["exit_fill"]["at"]), occ=occ,
                             fees=t["exit_fill"]["fees"], meta=t["exit_meta"]))


def second_trip_on_the_same_contract(conn, *, suffix="2"):
    """A later round trip on the SAME contract: two trips, one symbol."""
    start = when("2026-09-28T12:10:00-04:00")
    record_order(conn, order(f"e{suffix}", qty=1, price=1.00, limit=1.0, at=start, occ=OCC))
    record_order(conn, order(f"x{suffix}", qty=-1, price=1.10, limit=0.5,
                             at=start + dt.timedelta(minutes=20), occ=OCC))


def book(root):
    """Both book rows of trade #1 and the next minute's snapshot (the book has caught up)."""
    rows = [dict(TRADE["entry_row"]), dict(TRADE["exit_row"]), later_row(TRADE["exit_row"])]
    return write_book(root, rows)


def book_of(root, *ns, mutate=None):
    """The recorded book of golden trades ``ns``: both rows of each and the next minute's
    snapshot. ``mutate(n, entry_row, exit_row)`` may edit a copy of the rows first."""
    out = []
    for n in ns:
        t = golden()[n]
        entry, exit_ = dict(t["entry_row"]), dict(t["exit_row"])
        if mutate is not None:
            mutate(n, entry, exit_)
        out += [entry, exit_, later_row(exit_)]
    return write_book(root, out)


def book_behind(root):
    """The book as it is a moment after the exit: no snapshot later than the fill yet."""
    return write_book(root, [dict(TRADE["entry_row"]), dict(TRADE["exit_row"])])


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM trade_postmortem ORDER BY id")]


def client(conn, *, config: dict | None = None) -> TestClient:
    """The dashboard over a real ledger FILE: the private read-only connection
    needs a path, which an in-memory ledger does not have."""
    pf = rebuild_portfolio(conn, 1000.0)
    return TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
                "max_chain_staleness_s": 1200, **(config or {})},
        portfolio=pf, conn=conn)))


def source(*parts: str) -> str:
    return (pathlib.Path(app_mod.__file__).parent.joinpath(*parts)).read_text()


def other_contract(i: int) -> str:
    """A different strike of the same expiry: its own position, so FIFO cannot pair across trades."""
    return OCC[:-8] + f"{335000 + 5000 * i:08d}"
