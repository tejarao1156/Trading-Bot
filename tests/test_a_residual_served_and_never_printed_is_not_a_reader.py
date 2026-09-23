"""A field the page never prints is not a feature, however green its tests are.

The standing rule here, and it has been paid for five times in one day:
*refresh_rates* merged with zero callers, *venue_status* served and rendered
with nothing writing it, restored learning loaded but never published to the
view, ``reconcile()``'s return value discarded, GEX provenance computed and read
by nobody. All five passed their own tests. Tests prove a component works; they
do not prove anyone calls it.

So the limit-versus-fill residual is not finished when ``/api/webull`` serves
it. It is finished when the page prints it, and this file is the guard that
fails the build rather than asking anyone to remember.

**The reader is ``#webullnote``.** ``renderWebull`` pushes ``w.trades_note``
into it verbatim, and it sits directly beneath the trades table whose own
*Limit* and *Fill* columns are the two numbers each residual is the difference
of. The figure goes where the page already reads rather than into a new panel:
``web/static/index.html`` is owned by another group tonight, and a number in a
panel that does not exist yet is the defect above with extra steps.

Both halves are asserted, because either alone is satisfiable by nothing:

* the served numbers really appear in the string the page prints -- a block
  under ``slippage`` that never reaches ``trades_note`` is unread surface;
* the page really prints ``trades_note`` -- checked against ``index.html``
  itself with its comments stripped, because this repository has already had a
  reader-guard that a ``//`` comment satisfied.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio
from tbot.web.api import DashboardState, create_app
from tests.test_dashboard_render import script_source, strip_comments
from tests.test_five_fills_landed_at_the_limit_so_it_is_not_thirty_two_of_thirty_two import (
    replay,
)


@pytest.fixture()
def client(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    replay(conn)
    pf = rebuild_portfolio(conn, 1000.0)
    return TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
                "max_chain_staleness_s": 1200},
        portfolio=pf, conn=conn)))


def test_the_page_prints_the_note_the_residual_is_served_inside():
    """The reader, pinned lexically so it cannot quietly stop being one.

    Not `"trades_note" in index.html`: a comment naming it would satisfy that,
    which is exactly how 17 of 33 routes once passed the endpoint-reader guard
    on comment text alone.
    """
    code = strip_comments(script_source())
    assert "w.trades_note" in code, (
        "the page no longer reads trades_note, so the residual is printed nowhere")
    assert "webullnote" in code, "the element the note is printed into is gone"


def test_the_residual_served_by_the_endpoint_is_the_one_the_note_prints(client):
    """A block nobody folded into the note is unread surface.

    Every headline number under ``slippage`` has to be findable in the sentence
    the page renders. Reinstating the defect is deleting one concatenation in
    ``_webull_trades``, and this is what catches it.
    """
    body = client.get("/api/webull").json()
    s = body["slippage"]
    note = body["trades_note"]
    assert s and s["fills"] == 32
    for fragment in (
            f"{s['favourable']} of {s['fills']}",
            f"{s['at_limit']} filled exactly",
            f"${s['limit_residual_usd']:,.2f}",
            f"${s['paired_residual_usd']:,.2f}",
            f"${s['buy_residual_mean_usd']:,.2f}",
            f"${s['sell_residual_mean_usd']:,.2f}"):
        assert fragment in note, f"{fragment!r} is served but never printed"


def test_the_printed_sentence_states_both_populations_rather_than_one(client):
    """The $729.00 and the per-side means are different denominators.

    A sentence that gives a total and a mean without saying they cover
    different sets is a ratio published without its denominator, which this
    repository has a named test for elsewhere and had got wrong here again.
    """
    body = client.get("/api/webull").json()
    note = body["trades_note"]
    s = body["slippage"]
    assert f"{s['paired_contracts']} contracts closed into round trips" in note
    assert f"{s['unpaired_contracts']} still open" in note
    assert f"{s['buys']} buys" in note and f"{s['sells']} sells" in note
    assert "different population" in note


def test_the_printed_sentence_separates_the_limit_from_the_touch(client):
    """The correction that must never be lost again.

    Limit-minus-fill is not slippage: ``exit_limit`` offers the worse of the
    printed and the corrected bid and ``entry_limit`` takes the higher of the
    recorded and the corrected ask, so the limit is placed away from the touch
    deliberately. A note that reports the residual without that sentence
    publishes an execution-quality claim the number does not support.

    Asserted on a ledger whose touch is entirely **unresolved**, on purpose.
    Making the caveat conditional on the book having answered is the exact
    shape of the regression: a session with no recorded book would then print
    the bare residual with nothing qualifying it.
    """
    note = client.get("/api/webull").json()["trades_note"]
    assert "This is NOT slippage" in note
    assert "ask for a buy, bid for a sell" in note
    assert "says what the venue gave us" in note


def test_a_leg_with_an_unknown_reference_serves_none_and_not_zero(client):
    """Every leg on the panel, and no invented zero among them.

    This ledger has a limit for all 32 fills and a touch for none of them --
    it has no recorded option book of its own -- so the two halves of the
    assertion cover both states at once: a known reference must be the
    arithmetic the panel's own Limit and Fill columns imply, and an unknown one
    must stay ``None`` all the way out to the wire.
    """
    trades = client.get("/api/webull").json()["trades"]
    assert trades, "no round trip reached the panel"
    for trade in trades:
        for half in ("entry", "exit"):
            leg = trade[half]
            assert leg["limit"] is not None
            assert leg["residual_usd"] is not None
            # Recomputed from what the panel itself shows, so a residual that
            # drifted from the limit and fill beside it fails here.
            sign = 1 if leg["side"] == "buy" else -1
            expected = round(sign * (leg["limit"] - leg["fill"]) * 100.0
                             * leg["quantity"], 2)
            assert leg["residual_usd"] == pytest.approx(expected, abs=0.01)
            # The book was never asked, so there is no touch and no residual
            # against one. `0.0` here would say the fill landed exactly on the
            # touch, which is a measurement nobody took.
            assert leg["touch"] is None
            assert leg["touch_residual_usd"] is None, (
                "an unknown touch was summed into a dollar figure as zero")


def test_a_round_trip_whose_sell_the_venue_discovered_has_no_limit_on_the_panel(
        tmp_path):
    """The unknown reference at the shape it actually arrives in.

    A position closed by an order this process never placed -- found at the
    venue after a restart -- pairs into a round trip like any other, and its
    sell leg has no limit of ours. The panel must print a dash there and serve
    ``None``, not a residual computed against ``WebullBroker._describe``'s
    ``0.01`` placeholder, which on a $1.05 sell would read as $104 of
    execution skill on an order nobody here decided.
    """
    from tbot.storage.trades import record_order
    from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
        order,
    )

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    bought = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
    record_order(conn, order("in", qty=1, price=1.00, limit=1.10, at=bought))
    record_order(conn, order("out", qty=-1, price=1.05, limit=0.01,
                             discovered=True, meta={"reconciled": True},
                             at=bought + dt.timedelta(minutes=30)))
    client = TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True},
        portfolio=rebuild_portfolio(conn, 1000.0), conn=conn)))

    body = client.get("/api/webull").json()
    trade = body["trades"][0]
    assert trade["entry"]["residual_usd"] == pytest.approx(10.0)
    assert trade["exit"]["limit"] == 0.01, (
        "the ledger records what the order event said, placeholder and all")
    assert trade["exit"]["residual_usd"] is None, (
        "a discovered sell was credited with a residual against a placeholder")
    s = body["slippage"]
    assert s["limit_unknown"] == 1 and s["limit_known"] == 1
    assert s["limit_residual_usd"] == 10.0
    assert "carry no limit of ours" in body["trades_note"]


def test_an_empty_ledger_says_so_instead_of_printing_a_zero(tmp_path):
    """No fills is not a $0.00 improvement.

    An empty book that renders as a measured zero is the "unknown is not zero"
    rule inverted, and the note is the most-read line on the panel.
    """
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    client = TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True},
        portfolio=rebuild_portfolio(conn, 1000.0), conn=conn)))
    body = client.get("/api/webull").json()
    assert body["slippage"]["fills"] == 0
    assert "no limit-versus-fill residual to measure" in body["trades_note"]
    assert "$0.00" not in body["trades_note"]


def test_the_dashboard_settles_nothing_and_writes_nothing(client, tmp_path):
    """The panel reads. It does not settle, backfill or migrate.

    ``settle_fill_touch`` writes, and it would have been convenient to call it
    from the handler so the figure improved while a tab was open. The dashboard
    is read-only, and a request that writes to the trade ledger is a second
    writer on a book whose only serialisation is the trading loop's. The touch
    settles at the next start instead, and the note says how many fills are
    still waiting so the gap is visible rather than hidden.

    Asserted two ways: the ledger is byte-identical across repeated requests,
    and no writer is even named in the module that serves them.
    """
    import hashlib
    import inspect
    import pathlib

    from tbot.web import api

    ledger = pathlib.Path(tmp_path / "tbot.sqlite3")

    def digest():
        return hashlib.sha256(ledger.read_bytes()).hexdigest()

    client.get("/api/webull")          # the WAL settles after the first read
    before = digest()
    for _ in range(3):
        assert client.get("/api/webull").status_code == 200
    assert digest() == before, "a dashboard request changed the trade ledger"

    source = inspect.getsource(api)
    for writer in ("settle_fill_touch", "backfill_fill_limits", "record_order",
                   "migrate("):
        assert writer not in source, (
            f"{writer} is reachable from the dashboard, which must only read")


def test_a_fill_the_book_has_not_been_asked_about_is_visibly_pending(client):
    """Stale is always visible. "Not asked yet" is not "no improvement"."""
    body = client.get("/api/webull").json()
    s = body["slippage"]
    assert s["touch_unasked"] == 32, (
        "this ledger has no book of its own, so nothing can have been asked")
    assert "have not been asked about yet" in body["trades_note"]


# ------------------------------------------- BLIND-RUN-BCD-W5, survivors 57/58
def _one_order_client(tmp_path, *orders):
    from tbot.storage.trades import record_order

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    for o in orders:
        record_order(conn, o)
    return TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True},
        portfolio=rebuild_portfolio(conn, 1000.0), conn=conn)))


def test_a_two_lot_order_charged_each_one_lot_leg_the_whole_orders_residual(
        tmp_path):
    """``load_round_trips`` splits a 2-lot order into two 1-lot round trips;
    ``_residual_usd`` summed every fill of the whole ORDER onto each leg, so the
    rows summed to twice the served total. A 2-lot buy at 1.00 against a 1.10
    limit is $20 of residual, $10 per contract."""
    from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
        order,
    )

    bought = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
    client = _one_order_client(
        tmp_path, order("in", qty=2, price=1.00, limit=1.10, at=bought),
        order("out", qty=-2, price=1.50, limit=1.40,
              at=bought + dt.timedelta(minutes=30)))
    body = client.get("/api/webull").json()
    trades = body["trades"]
    assert len(trades) == 2 and all(t["quantity"] == 1 for t in trades)
    for t in trades:
        assert t["entry"]["residual_usd"] == pytest.approx(10.0), \
            "a one-contract leg carried the two-contract order's residual"
        assert t["exit"]["residual_usd"] == pytest.approx(10.0)
    total = sum(t[h]["residual_usd"] for t in trades for h in ("entry", "exit"))
    assert total == pytest.approx(body["slippage"]["limit_residual_usd"]), (
        "the per-leg rows do not add up to the served total")


def test_a_one_lot_order_keeps_its_whole_residual(tmp_path):
    """The other direction: pro-rating a 1-lot order changes nothing."""
    from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
        order,
    )

    bought = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
    client = _one_order_client(
        tmp_path, order("in", qty=1, price=1.00, limit=1.10, at=bought),
        order("out", qty=-1, price=1.50, limit=1.40,
              at=bought + dt.timedelta(minutes=30)))
    t = client.get("/api/webull").json()["trades"][0]
    assert t["entry"]["residual_usd"] == pytest.approx(10.0)
    assert t["exit"]["residual_usd"] == pytest.approx(10.0)


def test_fills_with_no_limit_of_ours_printed_a_measured_zero_residual(tmp_path):
    """Straight after a restart that adopted venue positions every fill can be
    venue-discovered: fills > 0 and limit_known == 0. The note printed "0 of 1
    recorded fills bettered the limit ... for $0.00 in total" -- an unmeasured
    residual printed as a measured zero."""
    from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
        order,
    )

    client = _one_order_client(
        tmp_path, order("found", qty=1, price=1.05, limit=0.01,
                        discovered=True, meta={"reconciled": True}))
    body = client.get("/api/webull").json()
    s = body["slippage"]
    assert s["fills"] == 1 and s["limit_known"] == 0
    note = body["trades_note"]
    assert "$0.00" not in note, "no measurable residual was printed as $0.00"
    assert "carries a limit of ours" in note
