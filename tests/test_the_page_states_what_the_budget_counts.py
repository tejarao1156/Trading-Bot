"""The page says what the mandate counts, and where orders go (G-D1).

G-M1 made the mandate count REAL-venue fills only (Rule M): the simulated 14 Sep
round trip (-$65.08) stopped being booked, and the exclusion is recorded on the
Portfolio (``pf.mandate_exclusion``). This is the page half, and the whole of it
is display: it reads what the record says and prints it.

Three things the page must not do, each named by a test below:

* label the simulated trip "(paper)" -- it is not paper money, it is a trip that
  no longer counts;
* say ORDERS GO TO WEBULL while the desk is halted -- the desk sends nothing;
* explain a float that did not move with text it worked out for itself instead
  of the record's own ``shift`` figures.
"""
import datetime as dt
import re

import pytest
from fastapi.testclient import TestClient

from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio
from tbot.web.api import DashboardState, create_app
from tests.test_closed_trades_panel import OCC, OTHER, _pair
from tests.ui7_support import account, run, status

T0 = dt.datetime(2026, 9, 14, 13, 54, tzinfo=dt.UTC)


def _split():
    return [
        {"venue": "webull", "trips": 30, "net": -4.13, "gross": -1.0, "fees": 3.13,
         "simulated": False, "cross_venue": False, "counted": True},
        {"venue": "simulator", "trips": 1, "net": -65.08, "gross": -65.0, "fees": 0.08,
         "simulated": True, "cross_venue": False, "counted": False}]


def test_the_simulated_trip_was_labelled_paper(tmp_path):
    out = run(tmp_path, {"/api/status": status(),
                         "/api/account": account(realised_by_venue=_split())},
              "__els['account'].innerHTML")
    assert "(paper)" not in out and "paper" not in out.replace("Webull paper", "")
    assert "simulated, not counted" in out
    # The amount cell of the simulated row, read out of its own <dd>: the span
    # holding -$65.08 carries the class "muted" and NOTHING that colours it as
    # profit ("pos") or loss ("neg"). The label above it contains "muted" too,
    # so the class is matched on the amount's span, not on the row as a whole.
    dd = re.search(r"Realised in the simulator.*?<dd[^>]*>(.*?)</dd>", out, re.S).group(1)
    amount = re.search(r'<span class="([^"]*)">-\$65\.08</span>', dd)
    assert amount, dd
    assert amount.group(1).split() == ["muted"], (
        f"the simulated row is coloured as profit or loss: class={amount.group(1)!r}")
    # The real-venue row beside it IS coloured: the rule is 'simulated is muted',
    # not 'nothing is coloured'.
    real = re.search(r'<span class="([^"]*)">-\$4\.13</span>', out)
    assert real and real.group(1) == "neg", real
    # A simulated row a real-venue-less ledger DOES count is not called "not counted".
    counted = _split()
    counted[1]["counted"] = True
    out = run(tmp_path, {"/api/status": status(),
                         "/api/account": account(realised_by_venue=counted)},
              "__els['account'].innerHTML")
    assert "(simulated)" in out and "not counted" not in out


@pytest.mark.parametrize("webull,expect,cls,forbidden", [
    ({"venue": "webull", "is_webull": True, "connection": "connected", "halted": True},
     "NOT TRADING: Webull unavailable (no other venue is used)", "dead",
     ("orders →", "Webull paper")),
    # Layout C, step 7 (26 Nov 2026, his answer 4: "Header of 6 plain items: yes"): when the orders go to Webull paper, the chip is normal, so
    # it is hidden and grey (it was amber "orders → Webull paper"; amber is for "look", and there is nothing to look at). The text stays in
    # the chip, in plain words, for the day it shows.
    ({"venue": "webull", "is_webull": True, "connection": "connected", "halted": False},
     "orders go to: Webull paper", "", ("NOT",)),
    ({"venue": "webull", "is_webull": True, "connection": "unknown", "halted": False},
     "(venue not confirmed)", "warn", ("NOT TRADING",)),
    ({"venue": "simulator", "is_webull": False, "connection": "connected",
      "halted": False}, "NOT WEBULL: orders → simulator", "dead",
     ("simulated fills", "Webull paper")),
])
def test_the_header_said_orders_go_to_webull_while_the_desk_was_halted(
        tmp_path, webull, expect, cls, forbidden):
    out = run(tmp_path, {"/api/status": status(), "/api/webull": webull},
              "{t:__els['c-mode'].textContent, c:__els['c-mode'].className, h:__els['c-mode'].hidden}")
    assert expect in out["t"], out
    if cls:
        assert cls in out["c"].split(), out
    else:
        assert out["c"].split() == ["chip"], f"a normal chip carries a colour class: {out}"
    assert out["h"] is expect.startswith("orders go to:"), f"the chip is hidden only while it is normal: {out}"
    for word in forbidden:
        assert word not in out["t"], f"{word!r} on a chip that reads {out['t']!r}"


def test_a_halt_is_read_from_the_venue_status_not_from_the_dry_run_flag(tmp_path):
    """Dry run still reads "dry run": nothing is sent and the chip says why. A
    live desk with no venue named is a red 'venue unknown', never a guess."""
    out = run(tmp_path, {"/api/status": status(dry_run=True),
                         "/api/webull": {"venue": "webull", "is_webull": True,
                                         "halted": True}},
              "__els['c-mode'].textContent")
    assert out == "dry run"
    out = run(tmp_path, {"/api/status": status()}, "__els['c-mode'].textContent")
    assert out == "venue unknown"


def _basis(*, float_shift=0.0, reserve_shift=65.08):
    return {"real_desk": True, "counts": "real_venue_fills_only",
            "not_counted": {"fills": 5, "round_trips": 1, "net": -65.08,
                            "cross_venue_sells": 3,
                            "real_fills_without_counted_lot": 0},
            "shift": {"cash": 65.08, "reserve": reserve_shift,
                      "float_equity": float_shift},
            "as_of": "2026-09-28T07:00:00-04:00"}


def test_the_cash_rose_and_the_page_did_not_say_the_float_did_not(tmp_path):
    """The float line is FED from ``mandate_basis.shift.*`` by that name: two
    different served shifts must give two different lines. A line the page worked
    out for itself would be the same in both."""
    def line(**kw):
        return run(tmp_path, {"/api/status": status(), "/api/account": account(
            mandate_basis=_basis(**kw))},
            "{t:__els['floatbasis'].textContent, c:__els['floatbasis'].style.color}")

    calm = line(float_shift=0.0, reserve_shift=65.08)
    assert "Tradable (float equity) $820.76, unchanged when simulated fills stopped counting" \
        in calm["t"]
    assert "reserve (profit banked at the high) is now $175.11, moved by +$65.08" in calm["t"]
    assert "5 simulated fills in 1 round trip (net -$65.08) are kept as history and not counted" \
        in calm["t"]
    assert calm["c"] == ""
    moved = line(float_shift=12.5, reserve_shift=-3.25)
    assert "Tradable (float equity) moved by $12.50 when simulated fills stopped counting" \
        in moved["t"]
    assert "moved by -$3.25" in moved["t"]
    assert moved["c"] == "var(--warn)", "a moved float is not in the warning style"
    assert moved["t"] != calm["t"]
    # What the mandate does NOT do is said, not omitted.
    not_real = run(tmp_path, {"/api/status": status(), "/api/account": account(
        mandate_basis={"real_desk": False, "counts": "every_fill"})},
        "__els['floatbasis'].textContent")
    assert "counts every fill" in not_real
    none = run(tmp_path, {"/api/status": status(), "/api/account": account(
        mandate_basis=None)}, "__els['floatbasis'].textContent")
    assert "not known" in none
    # And the Equity row carries the note only where the record says so.
    out = run(tmp_path, {"/api/status": status(), "/api/account": account(
        mandate_basis=_basis())}, "__els['account'].innerHTML")
    assert "counts Webull paper fills only" in out
    out = run(tmp_path, {"/api/status": status(), "/api/account": account(
        mandate_basis={"real_desk": False, "counts": "every_fill"})},
        "__els['account'].innerHTML")
    assert "counts Webull paper fills only" not in out


@pytest.fixture()
def desk(tmp_path):
    """A real desk's ledger: one simulated round trip and one Webull one."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    _pair(conn, OCC, "sim", buy_at=T0, sell_at=T0 + dt.timedelta(minutes=20),
          buy=1.00, sell=0.50, venue="simulator")
    _pair(conn, OTHER, "real", buy_at=T0 + dt.timedelta(hours=1),
          sell_at=T0 + dt.timedelta(hours=1, minutes=20), buy=1.00, sell=2.00,
          venue="webull")
    yield conn
    conn.close()


def test_the_float_shift_was_served_under_a_name_nobody_reads(desk):
    """`/api/account.mandate_basis` has EXACTLY the documented keys, is served from
    the Portfolio's exclusion record, and is `None` -- not zero -- for a book the
    ledger replay did not build."""
    pf = rebuild_portfolio(desk, 1000.0)
    ex = pf.mandate_exclusion
    assert ex is not None and ex.real_desk and ex.fills == 2
    client = TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0}, portfolio=pf, conn=desk)))
    body = client.get("/api/account").json()
    basis = body["mandate_basis"]
    assert set(basis) == {"real_desk", "counts", "not_counted", "shift", "as_of"}
    assert basis["real_desk"] is True and basis["counts"] == "real_venue_fills_only"
    assert set(basis["not_counted"]) == {
        "fills", "round_trips", "net", "cross_venue_sells",
        "real_fills_without_counted_lot"}
    assert set(basis["shift"]) == {"cash", "reserve", "float_equity"}
    # Served from the record, never recomputed in the handler.
    assert basis["not_counted"]["fills"] == ex.fills
    assert basis["not_counted"]["net"] == ex.net
    assert basis["shift"]["float_equity"] == ex.shift_float_equity
    assert basis["shift"]["reserve"] == ex.shift_reserve
    assert basis["as_of"] == ex.as_of.isoformat()
    # The venue split says which row the mandate counts.
    split = {r["venue"]: r for r in body["realised_by_venue"]}
    assert split["simulator"]["counted"] is False and split["webull"]["counted"] is True

    # A store that is not a real desk: exactly two keys, nothing zero-filled.
    lab = Portfolio(starting_cash=1000.0)
    lab.mandate_exclusion = type(ex)(real_desk=False)
    body = TestClient(create_app(DashboardState(portfolio=lab))).get("/api/account").json()
    assert body["mandate_basis"] == {"real_desk": False, "counts": "every_fill"}
    # A book with no record at all is unknown, not "counts every fill".
    bare = TestClient(create_app(DashboardState(portfolio=Portfolio(starting_cash=1.0))))
    assert bare.get("/api/account").json()["mandate_basis"] is None


def test_the_webull_mandate_basis_names_what_is_not_counted(desk):
    pf = rebuild_portfolio(desk, 1000.0)
    n = pf.mandate_exclusion.fills
    client = TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0}, portfolio=pf, conn=desk)))
    basis = client.get("/api/webull").json()["mandate"]["basis"]
    assert f"realised and fees are Webull's alone; {n} simulated fills are kept as " \
           f"history and not counted" in basis
    assert "whole book across every venue" not in basis
    # Where the mandate counts everything, the old sentence stands.
    lab = Portfolio(starting_cash=1000.0)
    basis = TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0}, portfolio=lab))).get(
        "/api/webull").json()["mandate"]["basis"]
    assert "whole book across every venue" in basis


def test_the_page_names_the_shift_by_the_name_the_api_serves_it_under():
    from tests.test_dashboard_render import script_code

    code = script_code()
    assert "ma.shift" in code and "s.float_equity" in code and "s.reserve" in code
    assert "mandate_basis" in code
