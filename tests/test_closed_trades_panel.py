"""Why the Closed trades panel showed eight of thirteen.

(UI-7 retired the panel and its `/api/closed` route: it listed the same round
trips as "Every trade", from the same call, in the same order. These guards now
run against `/api/trades`, the one list -- the mistake they name is unchanged.)

The operator held Webull's order export beside the dashboard and asked why not
all the trades were showing. They were all in the ledger; the panel was reading
somewhere else.

`/api/closed` read `portfolio.positions`, which is `Mapping[str, Position]` --
**keyed by symbol**. A contract traded more than once keeps only its latest
round trip, and the `realised` on it is cumulative over every round trip that
contract ever had, so the surviving row silently carries its predecessors' P&L
under its own timestamp. Measured on the live book on 2026-09-18: **13 round
trips, 8 rows**.

The filter made it worse. `not p.is_open` meant re-entering a contract removed
its *finished* history from the page entirely; replayed against the real fill
sequence, three completed round trips were invisible at once -- at 14:54 on the
busiest day of the week, which is exactly when someone looks.

`/api/trades` read `load_round_trips` all along, so one page showed 13 in one
panel and 8 in another and neither cited the other.

Every test here is named after the specific way that goes wrong.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
from tbot.web.api import DashboardState, create_app
from tests.test_risk_rules import TRADING_TS, quote

OCC = "TSLA260921P00355000"
OTHER = "TSLA260928P00355000"
"""Same right, same strike, different expiry -- the pair the panel rendered
identically, because it printed only the last nine characters of the symbol."""


def _pair(conn, occ, key, *, buy_at, sell_at, buy=1.00, sell=1.50,
          venue="webull"):
    """One complete round trip in the ledger: bought, then sold."""
    for tag, qty, px, at in (("in", 1, buy, buy_at), ("out", -1, sell, sell_at)):
        record_order(conn, PlacedOrder(
            order_id=f"{venue}-{key}-{tag}", idempotency_key=f"{key}-{tag}",
            status=OrderStatus.FILLED,
            intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                               quantity=1, limit_price=px,
                               submitted_at=TRADING_TS, profit_target=1000.0),
            submitted_at=TRADING_TS,
            fills=[Fill(occ_symbol=occ, quantity=qty, price=px, fees=0.05,
                        filled_at=at, venue=venue)],
            venue=venue))


def _open(conn, occ, key, *, at, px=1.00):
    """A buy with no sell: the contract is open again."""
    record_order(conn, PlacedOrder(
        order_id=f"webull-{key}-in", idempotency_key=f"{key}-in",
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                           quantity=1, limit_price=px,
                           submitted_at=TRADING_TS, profit_target=1000.0),
        submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=1, price=px, fees=0.05,
                    filled_at=at, venue="webull")],
        venue="webull"))


def _client(conn):
    pf = rebuild_portfolio(conn, 1000.0)
    return TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
                "max_chain_staleness_s": 1200},
        portfolio=pf, conn=conn)))


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def test_a_contract_traded_three_times_is_not_collapsed_into_one_closed_row(
        ledger):
    """The defect, at the size it actually occurred.

    `TSLA260921P00355000` was traded three times on 2026-09-18 and the panel
    showed it once, carrying all three trips' P&L on the last one's timestamp.
    """
    t0 = dt.datetime(2026, 9, 18, 9, 54, tzinfo=ET)
    for i in range(3):
        _pair(ledger, OCC, f"t{i}",
              buy_at=t0 + dt.timedelta(hours=i),
              sell_at=t0 + dt.timedelta(hours=i, minutes=20))

    rows = _client(ledger).get("/api/trades").json()["trades"]
    assert len(rows) == 3, (
        "three round trips on one contract rendered as "
        f"{len(rows)} row(s): the symbol-keyed book is back")
    # Distinct closes, not one row wearing three trips' P&L.
    assert len({r["closed_at"] for r in rows}) == 3
    assert all(r["gross"] == pytest.approx(50.0) for r in rows), \
        "realised is cumulative on a Position; each row must be its own trip"


def test_a_reopened_contract_does_not_hide_the_round_trips_it_already_finished(
        ledger):
    """`not p.is_open` removed finished trades from the page while a contract
    was held again. Three were missing at once on the live book."""
    t0 = dt.datetime(2026, 9, 18, 9, 54, tzinfo=ET)
    _pair(ledger, OCC, "done", buy_at=t0, sell_at=t0 + dt.timedelta(minutes=20))
    _open(ledger, OCC, "again", at=t0 + dt.timedelta(hours=1))

    rows = _client(ledger).get("/api/trades").json()["trades"]
    assert len(rows) == 1, \
        "buying a contract again erased the round trip it had already finished"


def test_the_one_list_counts_every_round_trip_the_ledger_holds(ledger):
    """Two panels on one page, two different answers, neither citing the other.

    This is the assertion that would have failed on 2026-09-18: 13 against 8.
    With one list there is nothing to disagree with, so the guard is that the
    list is the whole count: every trip, no more and no fewer.
    """
    t0 = dt.datetime(2026, 9, 18, 9, 54, tzinfo=ET)
    for i, occ in enumerate((OCC, OCC, OTHER)):
        _pair(ledger, occ, f"t{i}",
              buy_at=t0 + dt.timedelta(hours=i),
              sell_at=t0 + dt.timedelta(hours=i, minutes=20))

    trades = _client(ledger).get("/api/trades").json()
    assert len(trades["trades"]) == trades["count"] == 3


def test_the_trade_list_stamps_eastern_like_the_venues_own_statements(ledger):
    """It served UTC while `/api/trades` beside it served Eastern, so one trade
    appeared on the same page four hours apart and neither could be checked
    against the export the operator was holding.

    Stamped in **UTC**, because that is how the venue's fills arrive and how all
    26 of them are stored -- an Eastern-stamped fixture would have passed
    against the broken endpoint and guarded nothing.
    """
    t0 = dt.datetime(2026, 9, 18, 13, 54, tzinfo=dt.UTC)   # 09:54 Eastern
    _pair(ledger, OCC, "t0", buy_at=t0, sell_at=t0 + dt.timedelta(minutes=20))

    (row,) = _client(ledger).get("/api/trades").json()["trades"]
    assert dt.datetime.fromisoformat(row["closed_at"]).utcoffset() == \
        dt.timedelta(hours=-4), "the trade list is not stamping Eastern"
    # The page draws this through `etStamp`, so this string is what the
    # operator compares against the venue's export.
    assert row["closed_at"][11:19] == "10:14:00"


def test_a_trade_row_says_when_it_was_bought(ledger):
    """`bought_at` and `sold_at` were served as a literal `None` on every row
    from the day `/api/closed` was written. `/api/trades` names them
    `opened_at` and `closed_at`."""
    t0 = dt.datetime(2026, 9, 18, 9, 54, tzinfo=ET)
    _pair(ledger, OCC, "t0", buy_at=t0, sell_at=t0 + dt.timedelta(minutes=20))

    (row,) = _client(ledger).get("/api/trades").json()["trades"]
    assert row["opened_at"] and row["closed_at"]
    assert row["opened_at"][11:19] == "09:54:00"


# ------------------------------------------- the headline nobody could check
def test_realised_pnl_is_reported_per_venue_and_never_summed_across_them(ledger):
    """The operator compared Webull's account screen with this panel and they
    could not be reconciled: the headline added ONE simulator round trip from
    before the venue went live to twelve real ones, so the number on the page
    described no account that exists.

    "Data provenance travels with every result and tiers are never blended."
    """
    t0 = dt.datetime(2026, 9, 18, 13, 54, tzinfo=dt.UTC)
    _pair(ledger, OCC, "sim", buy_at=t0, sell_at=t0 + dt.timedelta(minutes=20),
          buy=1.00, sell=0.50, venue="simulator")
    _pair(ledger, OTHER, "real", buy_at=t0 + dt.timedelta(hours=1),
          sell_at=t0 + dt.timedelta(hours=1, minutes=20), buy=1.00, sell=2.00,
          venue="webull")

    body = _client(ledger).get("/api/account").json()
    split = {r["venue"]: r for r in body["realised_by_venue"]}
    assert set(split) == {"simulator", "webull"}, \
        "the two tiers are not being carried separately"
    assert split["webull"]["net"] == pytest.approx(100.0 - 0.10)
    assert split["simulator"]["net"] == pytest.approx(-50.0 - 0.10)
    assert split["simulator"]["simulated"] is True
    assert split["webull"]["simulated"] is False
    # The real venue leads, because it is the only figure a statement can be
    # checked against.
    assert body["realised_by_venue"][0]["venue"] == "webull"


def test_the_simulator_venue_name_matches_the_broker(ledger):
    """`SIMULATED_VENUES` is spelled out once. If `SimulatedBroker.venue`
    were ever renamed, the split would silently start reporting the simulator
    as a real venue -- which is the exact blending this exists to prevent.

    **Equality as well as membership.** The set was widened from
    ``{"simulator"}`` to five members so that the API and the calibrator could
    not disagree about ``paper_sim``, and that widening made this guard five
    times looser without anyone saying so: a rename to "sim", "lab",
    "backtest" or "paper_sim" would still have passed it. MEASURED -- setting
    ``SimulatedBroker.venue = "paper_sim"`` left the membership-only assertion
    green. The widening is in the conservative direction for the panels; the
    weakened pin was not, so the name is pinned outright and a rename has to be
    a deliberate edit in both places.
    """
    from tbot.broker.simulator import SimulatedBroker
    from tbot.storage.roundtrips import SIMULATED_VENUES as CANONICAL
    from tbot.web.api import SIMULATED_VENUES

    assert SimulatedBroker.venue == "simulator"
    assert SimulatedBroker.venue in SIMULATED_VENUES
    # One definition, not a copy per panel.
    assert SIMULATED_VENUES is CANONICAL
    assert all(v == v.strip().lower() for v in SIMULATED_VENUES), (
        "`tier_of` lower-cases before it compares, so an upper-case member "
        "would never match a fill")
