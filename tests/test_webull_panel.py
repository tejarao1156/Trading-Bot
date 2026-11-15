"""The Webull box: what was bought, what is left, and whether the venue is up.

The operator asked for this in their own words -- "how much we bought and how
much remaining", whether Webull is working, and every trade done through it --
against a **$1,000** mandate.

Every test here is named after the specific way that goes wrong, and the one
that matters most is the balance: the Webull paper account is funded with about
$1,000,000. Every risk cap in this system is a fraction of the mandate, so a
panel in which the venue's balance can be read as the mandate is a panel that
makes every cap wrong by a factor of a thousand.
"""
import datetime as dt
import inspect
import pathlib
import re
import socket
import sqlite3

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tbot.web.api import DashboardState, VenueStatus, create_app
from tests.test_risk_rules import TRADING_TS, quote

NOW = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)
OCC = "TSLA260918C00380000"
OTHER = "TSLA260918C00385000"

# What the Webull paper account actually holds. Never the mandate.
VENUE_BALANCE = 1_000_000.0
MANDATE = 1_000.0


def _ledger(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _intent(**kw) -> OrderIntent:
    base = dict(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                limit_price=1.50, submitted_at=TRADING_TS, profit_target=1000.0)
    base.update(kw)
    return OrderIntent(**base)


def _order(venue: str, *, key: str, qty: int = 1, price: float = 1.42,
           limit: float = 1.50, occ: str = OCC,
           venue_order_id: str | None = None,
           at: dt.datetime = TRADING_TS) -> PlacedOrder:
    return PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key,
        status=OrderStatus.FILLED, intent=_intent(limit_price=limit),
        submitted_at=at,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.05,
                    filled_at=at, spread_at_fill=0.04, venue=venue)],
        venue=venue, venue_order_id=venue_order_id,
    )


def _state(conn=None, *, portfolio=None, status=None,
           capital: float = MANDATE) -> DashboardState:
    return DashboardState(
        config={"symbol": "TSLA", "capital": capital, "dry_run": True,
                "max_chain_staleness_s": 1200},
        portfolio=portfolio, conn=conn, venue_status=status)


def _client(state) -> TestClient:
    return TestClient(create_app(state))


@pytest.fixture()
def traded(tmp_path):
    """A ledger with one closed Webull round trip and one Webull position open."""
    conn = _ledger(tmp_path)
    record_order(conn, _order("webull", key="in", limit=1.50, price=1.42,
                              venue_order_id="WB-889"))
    record_order(conn, PlacedOrder(
        order_id="webull-out", idempotency_key="out", status=OrderStatus.FILLED,
        intent=_intent(limit_price=2.05), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=OCC, quantity=-1, price=2.10, fees=0.05,
                    filled_at=TRADING_TS + dt.timedelta(hours=1),
                    venue="webull")],
        venue="webull", venue_order_id="WB-890"))
    pf = Portfolio(starting_cash=MANDATE)
    pf.apply_fill(Fill(occ_symbol=OTHER, quantity=1, price=2.00, fees=0.05,
                       filled_at=NOW, venue="webull"), fill_key="open")
    return conn, pf


def _script() -> str:
    html = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
            / "web" / "static" / "index.html").read_text(encoding="utf-8")
    return html


def _render_webull() -> str:
    fn = re.search(r"function renderWebull\(.*?\n\}", _script(), re.S)
    assert fn, "renderWebull is gone"
    return fn.group(0)


# ------------------------------------------------------------- read-only
def test_the_webull_panel_opens_a_second_path_to_trading():
    """An interface that can act on the bot bypasses the risk engine.

    The dashboard-wide guard lives in `test_web.py`; this one is scoped to the
    route being added, so a later "just one cancel button" on the Webull panel
    fails here by name rather than somewhere general.
    """
    app = create_app(_state())
    routes = [r for r in app.routes
              if getattr(r, "path", "").startswith("/api/webull")]
    assert routes, "/api/webull is not served"
    for route in routes:
        methods = set(getattr(route, "methods", set()) or set())
        assert not (methods & {"POST", "PUT", "PATCH", "DELETE"}), methods
        assert type(route).__name__ not in {"WebSocketRoute", "APIWebSocketRoute"}


# ------------------------------------------- the request thread never trades
def test_a_dashboard_refresh_asks_webull_and_stalls_the_trading_loop(traded):
    """`_serve` runs the loop and the server on one process sharing only state.

    A live venue call per dashboard refresh puts a network round trip on the
    critical path of a 60-second cycle -- and the page polls every five seconds,
    so the trading loop would depend on an open browser tab. This repository has
    already paid for that shape once: a `Crawl-delay: 600` honoured with
    `time.sleep` took 8 of 22 live cycles past 601 seconds and had the dashboard
    reporting the bot as not running.

    Proved by removing the network rather than by reading the code: every
    outbound socket raises for the duration of the request.
    """
    conn, pf = traded
    client = _client(_state(conn, portfolio=pf, status=VenueStatus(
        venue="webull", connected=True, checked_at=dt.datetime.now(dt.UTC),
        detail="account endpoint answered", balance=VENUE_BALANCE)))

    real = socket.socket.connect

    def refuse(self, *a, **kw):
        raise AssertionError("/api/webull opened a socket from the request thread")

    socket.socket.connect = refuse
    try:
        body = client.get("/api/webull").json()
    finally:
        socket.socket.connect = real
    assert body["connected"] is True
    assert body["broker_balance"] == VENUE_BALANCE


def test_the_handler_reaches_past_the_cache_into_a_broker():
    """The state the API may see is written by the bot, never pulled by the API.

    A source check as well as the socket one above, because the failure it
    guards is a *call*, and the call that matters most -- `broker.reconcile()`,
    `broker.get_account()` -- might be answered from a process-local cache on
    the day someone writes it and from the network the day after.
    """
    app = create_app(_state())
    handler = next(r.endpoint for r in app.routes
                   if getattr(r, "path", "") == "/api/webull")
    src = inspect.getsource(handler)
    for forbidden in (".submit(", ".reconcile(", ".get_order(", ".cancel(",
                      "httpx", "requests.", "urlopen", "socket"):
        assert forbidden not in src, f"the handler calls {forbidden}"
    assert "state.venue_status" in src, \
        "the handler does not read the cached venue status"


def test_a_stale_venue_check_is_reported_as_a_fresh_one(traded):
    """A check taken twenty minutes ago is twenty minutes old on the page.

    If the endpoint re-checked, `checked_at` would move on every refresh and the
    panel could never be stale -- which is the dashboard looking fine while the
    venue is dead, the thing house rule 7 exists to forbid.
    """
    conn, pf = traded
    taken = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=20)
    client = _client(_state(conn, portfolio=pf, status=VenueStatus(
        venue="webull", connected=True, checked_at=taken, detail="ok")))
    first = client.get("/api/webull").json()
    second = client.get("/api/webull").json()
    assert first["checked_at"] == second["checked_at"] == taken.isoformat()
    assert first["checked_age_s"] > 1_000


# --------------------------------------------------- the 1000x mandate error
def test_the_mandate_shows_the_venues_million_dollar_balance(traded):
    """$1,000 is ours. About $1,000,000 is the paper venue's.

    Every risk cap in this system is a fraction of the first. If the second ever
    reaches a field a cap is computed from, the cap is wrong by three orders of
    magnitude -- a 25% per-position limit becomes $250,000 on a $1,000 account.
    The two are served under separate keys and no mandate field may ever carry
    the venue's figure.
    """
    conn, pf = traded
    client = _client(_state(conn, portfolio=pf, status=VenueStatus(
        venue="webull", connected=True, checked_at=dt.datetime.now(dt.UTC),
        balance=VENUE_BALANCE, account="PAPER-1")))
    body = client.get("/api/webull").json()

    assert body["mandate"]["capital"] == MANDATE
    assert body["broker_balance"] == VENUE_BALANCE
    for key, value in body["mandate"].items():
        assert value != VENUE_BALANCE, f"mandate.{key} is the venue's balance"
    # And the page must say which is which where the number is read.
    assert "NOT the mandate" in _render_webull()


def test_a_venue_that_reports_no_balance_reads_as_an_empty_account(traded):
    """Unknown is not zero. An account rendered as $0 reads as a funding
    failure that has not happened."""
    conn, pf = traded
    client = _client(_state(conn, portfolio=pf, status=VenueStatus(
        venue="webull", connected=True, checked_at=dt.datetime.now(dt.UTC))))
    body = client.get("/api/webull").json()
    assert body["broker_balance"] is None
    assert "not reported" in _render_webull()


def test_a_capital_the_dashboard_never_saw_is_reported_as_zero():
    """An unconfigured mandate is unknown, and `money(null)` prints a dash.

    Zero would read as "you have no money to trade with", which is a different
    and actionable claim from "nobody told this dashboard the mandate".
    """
    state = DashboardState(config={"symbol": "TSLA"})
    body = _client(state).get("/api/webull").json()
    assert body["mandate"]["capital"] is None
    assert body["mandate"]["remaining"] is None


# ------------------------------------------------------- three link states
def test_a_venue_nobody_has_checked_reads_as_connected():
    """Never checked is not connected, and it is not a measured failure either.

    Defaulting the unchecked case to `connected: true` would be a claim on no
    evidence; collapsing it into a plain `false` would report a venue nobody
    asked about as one that answered and refused. It gets its own state.
    """
    body = _client(_state()).get("/api/webull").json()
    assert body["connected"] is False
    assert body["connection"] == "unknown"
    assert "unknown" in body["detail"]


def test_a_disconnected_venue_renders_like_a_healthy_one():
    """A panel that looks fine while the venue is dead is worse than one that
    is obviously broken.

    The chip is the established pattern, and the only state that may ever be
    painted `live` is `connected`.
    """
    body = _client(_state(status=VenueStatus(
        venue="webull", connected=False,
        checked_at=dt.datetime.now(dt.UTC),
        detail="login rejected"))).get("/api/webull").json()
    assert body["connected"] is False
    assert body["connection"] == "disconnected"

    fn = _render_webull()
    assert '"NOT CONNECTED","dead"' in fn, \
        "a venue that answered and refused is not painted dead"
    assert '"never checked","warn"' in fn, \
        "an unchecked venue is not visibly distinguished"
    # `live` is reachable from exactly one branch, and it is the connected one.
    live_branches = re.findall(r'chip\(chipEl,[^;]*?"live"', fn, re.S)
    assert len(live_branches) == 1
    assert 'connection==="connected"' in fn.split('"live"')[0]


def test_a_venue_check_that_stopped_updating_still_reads_live():
    """A cached reading that has stopped being refreshed is stale data, and
    stale data is always visibly stale."""
    fn = _render_webull()
    assert "WEBULL_CHECK_STALE_S" in fn and '"warn"' in fn, \
        "an ageing venue check never changes how the chip reads"


# ------------------------------------------------------ the venue in play
def test_the_dashboard_invents_a_broker_field_nobody_writes():
    """`DashboardState` holds no broker, and this endpoint does not pretend one.

    The engine owns the broker and `app.build` publishes it nowhere. Two answers
    are possible and they are not equally good, so the basis travels with the
    name: the venue naming itself to the loop, or the labels already on the book.
    """
    pf = Portfolio(starting_cash=MANDATE)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.0, fees=0.05,
                       filled_at=NOW, venue="webull"), fill_key="a")
    inferred = _client(_state(portfolio=pf)).get("/api/webull").json()
    assert inferred["venue"] == "webull"
    assert "inferred" in inferred["venue_basis"]

    named = _client(_state(portfolio=pf, status=VenueStatus(
        venue="webull-paper", connected=True))).get("/api/webull").json()
    assert named["venue"] == "webull-paper"
    assert "named itself" in named["venue_basis"]
    assert named["is_webull"] is True


def test_an_unlabelled_position_is_claimed_as_a_webull_one():
    """A row whose provenance was never recorded is not evidence of a venue.

    `VENUE_UNKNOWN` means "no label recorded", not "the simulator" and not
    "Webull". A panel that counted unknown rows as its own would report
    committed capital the venue never saw.
    """
    pf = Portfolio(starting_cash=MANDATE)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.0, fees=0.05,
                       filled_at=NOW, venue="unknown"), fill_key="a")
    body = _client(_state(portfolio=pf)).get("/api/webull").json()
    assert body["positions"] == []
    assert body["mandate"]["committed"] == 0
    assert body["mandate"]["committed_elsewhere"] == pytest.approx(100.0)


def test_a_simulator_position_is_counted_against_the_webull_mandate():
    """Two venues on one book is not one venue's risk.

    Folding the simulator's cost basis into `committed` would attribute risk to
    a venue that never saw it; dropping it entirely would make `remaining`
    overstate what is free. It is counted, separately, and named.
    """
    pf = Portfolio(starting_cash=MANDATE)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=2.0, fees=0.05,
                       filled_at=NOW, venue="webull"), fill_key="w")
    pf.apply_fill(Fill(occ_symbol=OTHER, quantity=1, price=1.0, fees=0.05,
                       filled_at=NOW, venue="simulator"), fill_key="s")
    body = _client(_state(portfolio=pf)).get("/api/webull").json()

    assert [p["symbol"] for p in body["positions"]] == [OCC]
    assert body["mandate"]["committed"] == pytest.approx(200.0)
    assert body["mandate"]["committed_elsewhere"] == pytest.approx(100.0)
    assert body["mandate"]["remaining"] == pytest.approx(800.0)


def test_the_remaining_mandate_ignores_what_is_already_bought(traded):
    """"How much we bought and how much remaining", in the operator's words.

    `remaining` is the part of the $1,000 not in the market. It is deliberately
    not `cash`, which also carries realised profit and every fee paid -- serving
    one and labelling it the other answers a question about the mandate with a
    number about the account.
    """
    conn, pf = traded
    body = _client(_state(conn, portfolio=pf)).get("/api/webull").json()
    m = body["mandate"]
    assert m["committed"] == pytest.approx(200.0)      # 1 x $2.00 x 100
    assert m["remaining"] == pytest.approx(800.0)
    assert m["cash"] != m["remaining"], \
        "spendable cash and the uncommitted mandate are being shown as one number"


# ------------------------------------------------------------ every trade
def test_the_venues_own_order_id_never_reaches_the_operator(traded):
    """Webull cancels and queries by *its* identifier, not ours.

    It was written onto the order event so a later session could read it back,
    and the round-trip reader dropped the order id that joins the two -- so the
    limit that was offered and the venue's reference were on disk and
    unreachable from the panel that exists to show them.
    """
    conn, pf = traded
    body = _client(_state(conn, portfolio=pf)).get("/api/webull").json()
    (trip,) = body["trades"]
    assert trip["entry"]["venue_order_id"] == "WB-889"
    assert trip["exit"]["venue_order_id"] == "WB-890"
    assert trip["entry"]["limit"] == pytest.approx(1.50)
    assert trip["exit"]["limit"] == pytest.approx(2.05)
    assert trip["entry"]["fill"] == pytest.approx(1.42)
    assert trip["exit"]["fill"] == pytest.approx(2.10)
    assert trip["entry"]["side"] == "buy" and trip["exit"]["side"] == "sell"
    assert trip["entry"]["status"] == "filled"
    assert trip["wholly_at_venue"] is True


def test_a_simulator_trade_appears_in_the_webull_trade_list(tmp_path):
    """Every trade done through Webull -- and nothing else."""
    conn = _ledger(tmp_path)
    record_order(conn, _order("simulator", key="in", occ=OTHER))
    record_order(conn, PlacedOrder(
        order_id="sim-out", idempotency_key="out", status=OrderStatus.FILLED,
        intent=_intent(), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=OTHER, quantity=-1, price=1.9, fees=0.05,
                    filled_at=TRADING_TS + dt.timedelta(hours=1),
                    venue="simulator")],
        venue="simulator"))
    body = _client(_state(conn)).get("/api/webull").json()
    assert body["trades"] == []


def test_a_half_webull_round_trip_vanishes_from_the_panel(tmp_path):
    """A trade opened at one venue and closed at another is half this venue's.

    Dropping it because the two halves disagree would hide exactly the
    disagreement `entry_venue` and `exit_venue` exist to surface. It is listed,
    the row names both, and `wholly_at_venue` is false.
    """
    conn = _ledger(tmp_path)
    record_order(conn, _order("simulator", key="in"))
    record_order(conn, PlacedOrder(
        order_id="webull-out", idempotency_key="out", status=OrderStatus.FILLED,
        intent=_intent(), submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=OCC, quantity=-1, price=2.10, fees=0.05,
                    filled_at=TRADING_TS + dt.timedelta(hours=1),
                    venue="webull")],
        venue="webull"))
    body = _client(_state(conn)).get("/api/webull").json()
    (trip,) = body["trades"]
    assert trip["venue"] == "simulator->webull"
    assert trip["wholly_at_venue"] is False
    assert "only one half" in _render_webull()


def test_a_venue_with_no_trades_renders_as_a_failure():
    """An empty table reads as a broken panel. Nothing traded yet is a fact
    about the account, not about the dashboard -- and a missing ledger is a
    third thing again, which the panel distinguishes."""
    body = _client(_state()).get("/api/webull").json()
    assert body["trades"] == []
    assert body["trades_available"] is False
    fn = _render_webull()
    assert "nothing has traded at this venue yet" in fn
    assert "no trade ledger is attached" in fn


def test_an_archived_ledger_without_the_venue_column_blanks_the_panel(traded):
    """A missing column must not take the whole panel down with it.

    `order_details` reads `order_events.venue`, which archived ledgers predate.
    Asked rather than assumed, like `load_round_trips` beside it.
    """
    conn, pf = traded
    conn.execute("ALTER TABLE order_events DROP COLUMN venue")
    body = _client(_state(conn, portfolio=pf)).get("/api/webull").json()
    (trip,) = body["trades"]
    # The fill still carries the venue, so the trip is still this venue's, and
    # the payload still carries the venue's order id.
    assert trip["entry"]["venue_order_id"] == "WB-889"


# ------------------------------------------------------------- the page
def test_the_webull_route_is_served_and_never_read():
    """An endpoint with no panel is a subsystem nobody looks at.

    `/api/signals`, `/api/precedent` and `/api/router` all shipped that way.
    `tests/test_dashboard_render.py` enumerates every route; this names the one.
    """
    src = _script()
    assert '"/api/data/webull"' in src, "the page never asks for /api/webull"
    assert "function renderWebull(" in src
    assert "renderWebull(" in src.split("async function refresh(")[1], \
        "renderWebull is defined and never called from the refresh loop"
    assert 'id="webullpos"' in src and 'id="webulltrades"' in src, \
        "the renderer has no tbody to render into"


def test_a_venue_string_reaches_innerhtml_unescaped():
    """The venue, its detail and its order ids are strings this process did not
    author: once a real adapter is wired in they come off the wire.

    The suite-wide guard in `test_dashboard_render.py` covers the field names it
    knows about; this pins the ones this panel added.
    """
    fn = _render_webull()
    for field in ("p.venue", "t.venue", "x.status", "x.venue_order_id",
                  "t.closed_by", "w.broker_balance_account"):
        assert f"esc({field}" in fn, f"{field} reaches innerHTML unescaped"
    # `detail` goes to textContent, which never parses markup.
    assert "det.textContent=w.detail" in fn.replace(" ", "")
