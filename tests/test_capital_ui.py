"""The DISPLAY half of the capital ledger: what the API serves about money added (CAPITAL-UI).

``docs/audit/research/capital-ledger.md`` section 4.7 and the red team's concerns about the page.
CAPITAL-CORE put the money in the book; these tests are about what the operator READS:

* ``GET /api/trades`` gains ``balance_after``, ``counted``, ``running`` and ``timeline``, and keeps
  every key it already had;
* ``GET /api/account`` is one read of the book, serves the capital block, the per-trade cap and
  the friction budget the gate really applies;
* ``/api/webull`` and ``/api/status`` serve the float the engine sizes on, not the settings row.

Everything is read-only and every figure is computed on the server. Each test is named after the
mistake it prevents and was watched to FAIL with that mistake reinstated.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.risk.portfolio import affordable_cap
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import read_round_trips
from tbot.storage.trades import rebuild_portfolio
from tbot.web.api import DashboardState, create_app
from tests._capital_cli_support import add_open_position, make_ledger
from tests._capital_support import (
    MONDAY_MIDDAY,
    SUNDAY_NOON,
    raw_insert,
    stored_event,
)
from tests.legacy_caps import LEGACY_CAPS
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_closed_trades_panel import OCC, _pair

UTC = dt.UTC
RELEASE = stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON)
DEPOSIT = stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)
MIGRATION = (RELEASE, DEPOSIT)
"""Tonight's migration, to the cent: release the $175.11 reserve and add $135.82."""

RUNNING_LABEL = "realised book (at cost)"


def insert_events(conn: sqlite3.Connection, events) -> None:
    for e in events:
        raw_insert(conn, event_key=e.event_key, batch_key=e.batch_key, kind=e.kind,
                   amount_cents=e.amount_cents, effective_date=e.effective_date,
                   recorded_at=e.recorded_at, config_capital_cents=e.config_capital_cents)


def served(tmp_path: Path, *, events=(), fixture: bool = True, open_position: bool = False,
           config: dict | None = None, portfolio: bool = True):
    """A dashboard over a REAL ledger and the book the bot would replay from it."""
    path = make_ledger(tmp_path, fixture=fixture)
    if open_position:
        add_open_position(path)
    conn = connect(path)
    insert_events(conn, events)
    # At the position share the file's dollar figures ($172.27 on $689.08, "25% of the $1,000.01
    # trading base") were written at; the shipped share became 0.40 on 13 Oct 2026, paper only.
    # tests/legacy_caps.py; tests/test_the_operator_caps.py covers what ships.
    # And at the $250 per-contract cap the sentence "at most $250.00" names (FRIDAY-MODE, 19 Oct
    # 2026, took the paper cap to $1,500). tests/legacy_friday.py.
    cfg = {**load_config({}), **LEGACY_CAPS, **LEGACY_FRIDAY, "capital": 1000.0, **(config or {})}
    # What the boot does: with the switch off the table is not read, so the book has no events.
    replay = {} if cfg.get("capital_events_enabled", True) else {"capital_events": []}
    pf = rebuild_portfolio(conn, 1000.0, **replay) if portfolio else None
    state = DashboardState(config=cfg, portfolio=pf, conn=conn)
    return TestClient(create_app(state)), conn, pf, state


def small_ledger(tmp_path: Path, trips: int = 3):
    """A few hand-made round trips (one contract each, 20 minutes apart) and no events."""
    conn = connect(tmp_path / "small.sqlite3")
    migrate(conn)
    t0 = dt.datetime(2026, 9, 18, 9, 54, tzinfo=ET)
    for i in range(trips):
        _pair(conn, OCC, f"t{i}", buy_at=t0 + dt.timedelta(hours=i),
              sell_at=t0 + dt.timedelta(hours=i, minutes=20), buy=1.00, sell=1.50 + i)
    return conn


def small_client(conn, *, config: dict | None = None):
    pf = rebuild_portfolio(conn, 1000.0)
    cfg = {"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
           "max_chain_staleness_s": 1200, **(config or {})}
    state = DashboardState(config=cfg, portfolio=pf, conn=conn)
    return TestClient(create_app(state)), pf, state


# =====================================================================  /api/trades: the contract
def test_the_trades_contract_broke_the_page_it_was_built_against(tmp_path):
    """Every key the page already read is still there, in its place, with its value.

    The new fields are APPENDED: a row keeps its old keys byte for byte, in order, and gains
    ``balance_after`` and ``counted`` after ``postmortem``, then ``post_exit_trace``
    (OPERATOR-MANUAL-CLOSE part B) last; the answer gains ``running`` and ``timeline``. No route
    was added: the page still reads the same two endpoints.
    """
    conn = small_ledger(tmp_path)
    client, _pf, _state = small_client(conn)
    body = client.get("/api/trades").json()
    trips, _orphans = read_round_trips(conn)
    expected = [t.as_row() for t in sorted(trips, key=lambda t: t.closed_at, reverse=True)]

    for key in ("available", "trades", "count", "unmatched_sells", "postmortem_summary",
                "postmortem_note", "running", "timeline"):
        assert key in body, f"/api/trades lost or never gained {key!r}"
    for row, old in zip(body["trades"], expected, strict=True):
        keys = list(row)
        assert keys[-4:] == ["postmortem", "balance_after", "counted", "post_exit_trace"], (
            keys[-5:])
        for k, v in old.items():
            if k == "clock_note":
                continue                        # depends on the exit rules the state carries
            assert row[k] == v, f"the served {k!r} changed"
    assert body["count"] == 3

    app = create_app(DashboardState(config={}))
    paths = {r.path for r in app.routes if hasattr(r, "path")}
    assert not [p for p in paths if "capital" in p], "a capital route was added: the page reads /api/trades"
    # The 3 routes LLM-CONSOLE pinned (long_term apply/dismiss, manual_close request) are the
    # only ones allowed a write method; every other route stays GET/HEAD only.
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    for route in app.routes:
        methods = getattr(route, "methods", None) or set()
        if route.path in pinned_write_paths:
            assert methods - {"GET", "HEAD", "OPTIONS"} == {"POST"}, route.path
            continue
        assert methods <= {"GET", "HEAD"}, route.path


def test_the_running_balance_changed_the_trades_with_no_events(tmp_path):
    """Zero events: the balance is the starting capital plus each trip's net, nothing else moves."""
    conn = small_ledger(tmp_path)
    client, pf, _state = small_client(conn)
    body = client.get("/api/trades").json()
    trips = sorted(read_round_trips(conn)[0], key=lambda t: t.closed_at)
    running = 1000.0
    expected = []
    for t in trips:
        running += t.net
        expected.append(round(running, 2))
    got = [r["balance_after"] for r in reversed(body["trades"])]
    assert got == expected
    assert all(r["counted"] is True for r in body["trades"])
    assert body["running"]["available"] is True
    assert body["running"]["book_now"] == expected[-1] == round(pf.cash, 2)
    assert [e["kind"] for e in body["timeline"]] == ["trade", "trade", "trade", "start"]
    assert body["timeline"][-1]["text"] == "Started with $1,000.00"


# =====================================================================  ordering and the book
def test_a_capital_row_was_ordered_by_its_text_timestamp(tmp_path):
    """A text sort files an Eastern trade and a UTC event on the wrong sides of each other.

    The deposit is stamped ``2026-10-05T01:10:00+00:00`` (Sunday 21:10 Eastern) and the trade
    closed Sunday 22:30 Eastern, ``2026-10-04T22:30:00-04:00``. As TEXT the trade sorts first;
    as instants the deposit does. The trade's balance must therefore already contain the deposit.
    """
    conn = connect(tmp_path / "order.sqlite3")
    migrate(conn)
    buy = dt.datetime(2026, 10, 4, 21, 0, tzinfo=ET)
    sell = dt.datetime(2026, 10, 4, 22, 30, tzinfo=ET)
    _pair(conn, OCC, "late", buy_at=buy, sell_at=sell, buy=1.00, sell=1.50)
    deposit = stored_event(kind="deposit", cents=10000,
                           recorded_at=dt.datetime(2026, 10, 5, 1, 10, tzinfo=UTC))
    assert sell.isoformat() < deposit.recorded_at, "the premise: text order lies here"
    insert_events(conn, [deposit])
    client, pf, _state = small_client(conn)

    body = client.get("/api/trades").json()
    kinds = [e["kind"] for e in body["timeline"]]
    assert kinds == ["trade", "deposit", "start"], kinds
    trip = read_round_trips(conn)[0][0]
    assert body["trades"][0]["balance_after"] == round(1000.0 + 100.0 + trip.net, 2)
    assert body["timeline"][1]["balance_before"] == 1000.0
    assert body["timeline"][1]["balance_after"] == 1100.0
    assert body["running"]["book_now"] == round(pf.cash, 2)


def test_the_running_amount_disagreed_with_the_book(tmp_path):
    """On a flat book the last balance equals ``/api/account.cash``, to the cent.

    The recorded 93 fills, then tonight's migration: the Trades list must end at $1,000.01 where the
    account reads its cash, and the Account panel's book must say the same.
    """
    client, _conn, pf, _state = served(tmp_path, events=MIGRATION)
    assert not pf.open_positions
    trades = client.get("/api/trades").json()
    account = client.get("/api/account").json()

    assert trades["running"]["book_now"] == round(account["cash"], 2) == 1000.01
    assert trades["timeline"][0]["text"] == "+ $135.82 added → $1,000.01"
    assert trades["timeline"][0]["tone"] == "added"
    assert trades["timeline"][1]["tone"] == "neutral"
    assert trades["timeline"][1]["text"] == (
        "$175.11 of banked profit moved back into trading (book unchanged at $864.19)")
    assert trades["trades"][0]["balance_after"] == 864.19      # the newest trade, before the money
    assert account["capital"]["book"] == 1000.01
    assert account["capital"]["book"] == round(account["capital"]["contributed"]
                                               + account["capital"]["trading_net"], 2)
    counted = [r for r in trades["trades"] if not r["counted"]]
    assert len(counted) == 1, "the one simulator trip (Rule M) is listed, and not added"


def test_the_running_balance_was_called_cash_while_a_position_was_open(tmp_path):
    """Red team, medium: the per-row balance is neither cash nor marked equity.

    It is the realised book AT COST. On the recorded ledger another position was open at 29 of 44
    closes and the running total exceeded the book's cash by $74 to $784. A flat fixture cannot see
    that, so this one holds a $200 contract: the balance must exceed ``/api/account.cash`` by what
    the position cost, and the answer must call it by its name, not "cash".
    """
    client, _conn, pf, _state = served(tmp_path, events=MIGRATION, open_position=True)
    assert len(pf.open_positions) == 1
    trades = client.get("/api/trades").json()
    account = client.get("/api/account").json()

    gap = trades["running"]["book_now"] - account["cash"]
    assert gap == pytest.approx(200.05, abs=0.011), (
        f"the balance exceeds the cash by {gap:.4f}: the position's cost plus its entry fee")
    assert trades["running"]["label"] == RUNNING_LABEL
    assert account["capital"]["label"] == RUNNING_LABEL
    assert "not marked to market" in trades["running"]["basis"]
    assert "cash" not in trades["running"]["label"].lower()
    # The Account panel's own book line counts the entry fee the balance column does not, and
    # says "at cost": it is cash plus the position's cost, not the equity of a marked position.
    assert account["capital"]["book"] == pytest.approx(account["cash"] + 200.0, abs=0.01)


# =====================================================================  unknown is not zero
def test_an_unreadable_capital_table_was_served_as_zero(tmp_path):
    """A capital table that cannot be read is not an empty one.

    A withdrawal that is missing would overstate every balance, so the running amount says it is
    UNKNOWN: ``available`` false with the reason, every balance ``None`` (never ``0.0``), no
    ``start`` row claiming a figure. The trades themselves are still listed.
    """
    client, conn, _pf, _state = served(tmp_path, events=MIGRATION)
    conn.execute("ALTER TABLE capital_event RENAME TO capital_event_unreadable")
    body = client.get("/api/trades").json()

    assert body["available"] is True and len(body["trades"]) == 45
    run = body["running"]
    assert run["available"] is False
    assert "capital table could not be read" in run["why"]
    assert run["book_now"] is None
    assert all(r["balance_after"] is None for r in body["trades"])
    assert all(e.get("balance_after") is None for e in body["timeline"])
    assert "start" not in [e["kind"] for e in body["timeline"]]


def test_a_record_the_boot_could_not_read_was_served_as_a_known_balance(tmp_path):
    """``capital_record_unknown`` is set when the boot read of the capital table failed: the book
    was built WITHOUT the events, so nothing derived from it may be presented as a balance."""
    client, _conn, _pf, _state = served(tmp_path, events=MIGRATION,
                                        config={"capital_record_unknown": True})
    trades = client.get("/api/trades").json()
    account = client.get("/api/account").json()

    assert trades["running"]["available"] is False
    assert "could not be read when the bot started" in trades["running"]["why"]
    assert all(r["balance_after"] is None for r in trades["trades"])
    assert account["capital"]["available"] is False
    assert "starting" not in account["capital"] and "book" not in account["capital"]
    assert "could not be read when the bot started" in account["capital"]["why"]


def test_a_book_nobody_published_served_a_balance_with_events_unknown(tmp_path):
    """No book on the page and a deposit on record: which events were applied is unknown, so the
    balance is. With NO events on record the balance is well defined and is still served."""
    client, _conn, _pf, _state = served(tmp_path, events=MIGRATION, portfolio=False)
    body = client.get("/api/trades").json()
    assert body["running"]["available"] is False
    assert "no book is published" in body["running"]["why"]
    assert all(r["balance_after"] is None for r in body["trades"])
    capital_rows = [e for e in body["timeline"] if e["kind"] not in ("trade", "start")]
    assert len(capital_rows) == 2
    for e in capital_rows:
        # The sentence that says WHETHER the row was applied is itself unknown. The reason that
        # follows also contains the word "unknown", so only the exact lead-in proves the override.
        assert e["text"].startswith("recorded, whether it was applied is unknown: "), e["text"]
        assert "no book is published" in e["text"]
        assert not e["text"].startswith("recorded, not applied"), "it was never said to be refused"
        assert e["balance_after"] is None and e["balance_before"] is None

    client, _conn, _pf, _state = served(tmp_path / "plain", events=(), portfolio=False)
    body = client.get("/api/trades").json()
    assert body["running"]["available"] is True
    assert body["running"]["book_now"] == 864.19


def test_a_capital_row_was_counted_as_a_trade(tmp_path):
    """Money added is not a trade: the count, the post-mortem summary, the win rate and the
    P&L the operator judges the strategy by are the same with and without events."""
    plain, _c1, _p1, _s1 = served(tmp_path / "a", events=())
    moved, _c2, _p2, _s2 = served(tmp_path / "b", events=MIGRATION)
    a, b = plain.get("/api/trades").json(), moved.get("/api/trades").json()

    assert a["count"] == b["count"]
    assert len(a["trades"]) == len(b["trades"])
    assert a["postmortem_summary"] == b["postmortem_summary"]
    assert [r["won"] for r in a["trades"]] == [r["won"] for r in b["trades"]]
    assert [r["net"] for r in a["trades"]] == [r["net"] for r in b["trades"]]
    assert plain.get("/api/pnl").json() == moved.get("/api/pnl").json()
    non_trade = [e for e in b["timeline"] if e["kind"] not in ("trade", "start")]
    assert len(non_trade) == 2 and len(a["timeline"]) == len(a["trades"]) + 1


def test_the_limit_cut_the_balance_off_from_where_it_starts(tmp_path):
    """A balance computed over only the newest rows would start from the wrong place.

    ``?limit=5`` shows five trades, but each carries the balance of the WHOLE history; the window of
    capital rows is those at or after the oldest listed trade, and there is no ``start`` row.
    """
    client, _conn, _pf, _state = served(tmp_path, events=MIGRATION)
    full = client.get("/api/trades?limit=500").json()
    cut = client.get("/api/trades?limit=5").json()

    assert [r["balance_after"] for r in cut["trades"]] == \
        [r["balance_after"] for r in full["trades"][:5]]
    trade_entries = [e for e in cut["timeline"] if e["kind"] == "trade"]
    assert sorted(e["trade"] for e in trade_entries) == [0, 1, 2, 3, 4]
    assert "start" not in [e["kind"] for e in cut["timeline"]]
    assert [e["text"] for e in cut["timeline"] if e["kind"] == "deposit"] == \
        ["+ $135.82 added → $1,000.01"]
    assert full["timeline"][-1]["kind"] == "start"
    # The index a timeline entry carries is the index into the SERVED list.
    for e in cut["timeline"]:
        if e["kind"] == "trade":
            assert cut["trades"][e["trade"]]["balance_after"] == e["balance_after"]

    old = client.get("/api/trades?limit=500").json()
    assert old["timeline"][-1]["kind"] == "start", "the whole history fits: it has a start"


def test_a_switched_off_ledger_still_drew_money_added(tmp_path):
    """With ``capital_events_enabled`` off the table is listed and NOT counted, and says so."""
    client, _conn, _pf, _state = served(tmp_path, events=MIGRATION,
                                        config={"capital_events_enabled": False})
    body = client.get("/api/trades").json()
    rows = [e for e in body["timeline"] if e["kind"] not in ("trade", "start")]
    assert len(rows) == 2
    for e in rows:
        assert e["applied"] is False
        assert e["why_not_applied"] == "capital events are switched off"
        assert e["tone"] == "refused"
    assert body["running"]["enabled"] is False
    account = client.get("/api/account").json()
    assert account["capital"]["enabled"] is False
    assert account["capital"]["not_applied"] is None, "unknown, not a reassuring zero"


def test_a_row_the_book_refused_was_hidden_from_the_list(tmp_path):
    """A row recorded and NOT applied is listed, in amber, with the reason the book gave.

    Two refusals: a deposit stamped inside a session (the row itself is invalid), and a release larger
    than the reserve (the row is fine; only the BOOK knows it cannot be absorbed). The second reason
    exists nowhere but in ``Portfolio.capital_refusals``, so a list that drops that mapping prints a
    generic line instead of what the replay said.
    """
    bad = stored_event(kind="deposit", cents=5000, recorded_at=MONDAY_MIDDAY, effective="2026-10-05")
    too_big = stored_event(kind="reserve_release", cents=100000, recorded_at=SUNDAY_NOON)
    client, _conn, pf, _state = served(tmp_path, events=[DEPOSIT, bad, too_big])
    assert bad.event_key in pf.capital_refusals and too_big.event_key in pf.capital_refusals
    body = client.get("/api/trades").json()
    by_key = {e["event_key"]: e for e in body["timeline"] if "event_key" in e}

    refused = by_key[bad.event_key]
    assert refused["applied"] is False and refused["tone"] == "refused"
    assert refused["text"].startswith("recorded, not applied: ")
    assert "inside a regular session" in refused["why_not_applied"]

    big = by_key[too_big.event_key]
    assert big["applied"] is False and big["tone"] == "refused"
    assert big["why_not_applied"] == pf.capital_refusals[too_big.event_key]
    assert "refused a reserve release of $1,000.00" in big["text"]
    assert by_key[DEPOSIT.event_key]["applied"] is True
    assert client.get("/api/account").json()["capital"]["not_applied"] == 2


def test_the_trades_endpoint_wrote_to_the_ledger(tmp_path):
    """The dashboard reads the capital table and never writes it."""
    client, conn, _pf, _state = served(tmp_path, events=MIGRATION)
    before = conn.execute("SELECT * FROM capital_event ORDER BY event_id").fetchall()
    for _ in range(3):
        client.get("/api/trades")
        client.get("/api/account")
    after = conn.execute("SELECT * FROM capital_event ORDER BY event_id").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]
    for verb in (client.post, client.put, client.delete, client.patch):
        assert verb("/api/trades").status_code in (404, 405)


# =====================================================================  /api/account
class _Racy:
    """A portfolio whose dashboard thread is overtaken by the loop between two reads.

    ``.book`` answers the book as it stood when the request began; every OTHER attribute read
    answers from the book AFTER a deposit, as it would if the loop thread had rebound it in the
    meantime. A handler that asks the portfolio several questions in a row pairs the old
    cash with the new float; one that takes ``.book`` once cannot.
    """

    def __init__(self, before, after):
        self._before, self._after = before, after

    @property
    def book(self):
        return self._before.book

    def __getattr__(self, name):
        return getattr(self._after, name)


def _racy_books(*, before_trips, after_trips, deposit=True, after_open=False):
    """The book as the request found it, and the same account a moment later.

    ``trips`` are ``(paid, sold)`` pairs, each one contract opened and closed on its own day. The
    later book has more trips, a deposit, and (optionally) a position that is still open, so it
    differs from the earlier one in every figure the panel reads.
    """
    from tbot.risk.portfolio import Portfolio
    from tests._capital_support import OCC_A, OCC_B, applied, fill, round_trip

    def build(trips, *, extra: bool):
        pf = Portfolio(starting_cash=1000.0)
        for i, (paid, sold) in enumerate(trips):
            round_trip(pf, OCC_A, paid=paid, sold=sold, day=dt.date(2026, 9, 14 + i), fees=0.65)
        if extra:
            if deposit:
                pf.apply_capital_event(applied("deposit", 50000, recorded_at=SUNDAY_NOON))
            if after_open:
                pf.apply_fill(fill(OCC_B, 1, 3.0, dt.datetime(2026, 10, 5, 10, 0, tzinfo=ET)),
                              fill_key="open-after")
        return pf

    return build(before_trips, extra=False), build(after_trips, extra=True)


def test_a_dashboard_read_paired_new_cash_with_the_old_float(tmp_path):
    """Red team, low-medium: ``/api/account`` read six fields as six separate attribute reads.

    Every field the panel serves from the book must be the value in the book the request STARTED
    with. The overtaking book differs from it in each of them (asserted first, so a field the two
    agree on cannot make this test pass), and the answer is compared with the earlier book's own
    figures, field by field.
    """
    cfg = {**load_config({}), "capital": 1000.0}

    # Winning book: reserve and realised profit differ between the two instants.
    before, after = _racy_books(before_trips=[(1.0, 2.0)], after_trips=[(1.0, 2.0), (1.0, 1.8)],
                                after_open=True)
    fields = {
        "cash": lambda b: b.cash, "equity": lambda b: b.equity({}),
        "reserve": lambda b: b.reserve, "float": lambda b: b.float_amount,
        "float_cash": lambda b: b.float_cash, "float_equity": lambda b: b.float_equity({}),
        "realised_pnl": lambda b: b.realised_pnl, "fees_paid": lambda b: b.fees_paid,
        "open_positions": lambda b: len(b.open_positions),
        "unpriceable": lambda b: b.unpriceable({}),
    }
    for name, read in fields.items():
        assert read(before) != read(after), f"the premise: {name} must differ between the two books"
    state = DashboardState(config=cfg, portfolio=_Racy(before, after))
    body = TestClient(create_app(state)).get("/api/account").json()
    for name, read in fields.items():
        assert body[name] == read(before.book), f"{name} came from a different instant of the book"

    # Drawn-down book: the friction budget is a fraction of min(float equity, capital), and a
    # deposit lifts the later book's float equity above the capital, so the two budgets differ.
    before, after = _racy_books(before_trips=[(2.0, 1.0)], after_trips=[(2.0, 1.0)])
    fraction = cfg["daily_friction_budget_fraction"]
    assert before.float_equity({}) < 1000.0 <= after.float_equity({})
    state = DashboardState(config=cfg, portfolio=_Racy(before, after))
    body = TestClient(create_app(state)).get("/api/account").json()
    assert body["friction_budget"] == pytest.approx(before.float_equity({}) * fraction)
    assert body["friction_budget"] != pytest.approx(1000.0 * fraction), (
        "the budget was worked out from the later book")


def test_the_friction_budget_followed_the_float_and_not_the_mandate(tmp_path):
    """Red team (5): the budget the page shows is the budget R7 applies, ``min(float equity, capital)``.

    After a deposit that lifts float equity above the configured ``capital``, the larger figure is
    room the gate would refuse.
    """
    from tbot.risk.portfolio import Portfolio
    from tests._capital_support import applied

    big = Portfolio(starting_cash=1000.0)
    big.apply_capital_event(applied("deposit", 100000, recorded_at=SUNDAY_NOON))
    assert big.float_equity({}) == 2000.0
    cfg = {**load_config({}), "capital": 1000.0}
    body = TestClient(create_app(DashboardState(config=cfg, portfolio=big))).get("/api/account").json()
    assert body["friction_budget"] == pytest.approx(1000.0 * cfg["daily_friction_budget_fraction"])

    # And a drawn-down book is still the lesser of the two on the other side.
    client, _conn, pf, _state = served(tmp_path)
    low = client.get("/api/account").json()
    assert pf.float_equity({}) < 1000.0
    assert low["friction_budget"] == pytest.approx(
        pf.float_equity({}) * cfg["daily_friction_budget_fraction"])


def test_the_account_did_not_name_the_cap_the_proposer_ranks_under(tmp_path):
    """The per-trade cap is ``affordable_cap`` itself, with the sentence that says what it rests on."""
    client, _conn, pf, state = served(tmp_path)
    before = client.get("/api/account").json()
    assert before["per_trade_cap"] == round(affordable_cap(state.config, pf, {}), 2) == 172.27
    assert "$689.08 trading base" in before["per_trade_cap_basis"]

    client, _conn, pf, state = served(tmp_path / "moved", events=MIGRATION)
    after = client.get("/api/account").json()
    assert after["per_trade_cap"] == round(affordable_cap(state.config, pf, {}), 2) == 250.0
    assert after["per_trade_cap_basis"] == "25% of the $1,000.01 trading base, at most $250.00"


def test_the_capital_block_counted_a_deposit_as_trading(tmp_path):
    """Money added is in ``contributed`` and in no trade: trading is what is left."""
    client, _conn, _pf, _state = served(tmp_path, events=MIGRATION)
    cap = client.get("/api/account").json()["capital"]
    assert cap["available"] is True and cap["enabled"] is True
    assert (cap["starting"], cap["added"], cap["taken_out"], cap["released"]) == \
        (1000.0, 135.82, 0.0, 175.11)
    assert cap["contributed"] == 1135.82
    assert cap["trading_net"] == -135.81
    assert cap["book"] == 1000.01
    assert cap["events"] == 2 and cap["not_applied"] == 0
    assert cap["steps"] == [{"effective_date": "2026-10-05", "kind": "deposit", "cash": 135.82}]

    plain, _c, _p, _s = served(tmp_path / "plain")
    zero = plain.get("/api/account").json()["capital"]
    assert (zero["added"], zero["taken_out"], zero["released"]) == (0.0, 0.0, 0.0)
    assert zero["contributed"] == zero["starting"] == 1000.0
    assert zero["last"] is None and zero["steps"] == []


def test_the_last_capital_event_was_the_oldest_one_applied(tmp_path):
    """``capital.last`` is the NEWEST applied event by when it was recorded, whatever the order
    the rows were written or applied in. Both orders are tried, so neither "first" nor "oldest"
    nor "last in the list" can pass for "newest"."""
    saturday = dt.datetime(2026, 10, 3, 12, 0, tzinfo=ET)
    older_release = stored_event(kind="reserve_release", cents=17511, recorded_at=saturday)
    newer_deposit = stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)
    client, _conn, _pf, _state = served(tmp_path / "deposit_last", events=[older_release, newer_deposit])
    last = client.get("/api/account").json()["capital"]["last"]
    assert (last["kind"], last["amount"]) == ("deposit", 135.82)
    assert last["at"] == "2026-10-04T12:00:00-04:00", "Eastern, never UTC"
    assert last["effective_date"] == "2026-10-05"

    older_deposit = stored_event(kind="deposit", cents=13582, recorded_at=saturday)
    newer_release = stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON)
    client, _conn, _pf, _state = served(tmp_path / "release_last", events=[newer_release, older_deposit])
    last = client.get("/api/account").json()["capital"]["last"]
    assert (last["kind"], last["amount"]) == ("reserve_release", 175.11)
    assert last["at"] == "2026-10-04T12:00:00-04:00"


def test_a_withdrawal_was_served_as_money_added(tmp_path):
    """A withdrawal reduces ``contributed``, is a negative step, and reads 'taken out'."""
    taken = stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON)
    client, _conn, _pf, _state = served(tmp_path, events=[taken])
    cap = client.get("/api/account").json()["capital"]
    assert cap["taken_out"] == 50.0 and cap["added"] == 0.0
    assert cap["contributed"] == 950.0
    assert cap["steps"][0]["cash"] == -50.0
    row = next(e for e in client.get("/api/trades").json()["timeline"] if e["kind"] == "withdrawal")
    assert row["tone"] == "removed"
    assert row["text"] == "\u2212 $50.00 taken out → $814.19"
    assert row["balance_before"] == 864.19 and row["balance_after"] == 814.19


# =====================================================================  the other readers of `capital`
def test_the_mandate_panel_served_the_stale_setting_after_money_moved(tmp_path):
    """Red team (3): ``/api/webull`` showed config ``capital`` as 'Float (ours)' whatever happened."""
    client, _conn, pf, _state = served(tmp_path, events=MIGRATION)
    mandate = client.get("/api/webull").json()["mandate"]
    assert pf.float_amount == 1310.93
    assert mandate["capital"] == 1310.93
    assert mandate["capital_configured"] == 1000.0, "the setting stays visible beside it"
    assert client.get("/api/status").json()["float"] == 1310.93
    assert client.get("/api/status").json()["capital"] == 1000.0
    assert client.get("/api/account").json()["float"] == mandate["capital"]


def test_with_no_events_the_mandate_panel_was_not_byte_identical(tmp_path):
    """Requirement zero: nothing applied means the figures are exactly what they were.

    With no capital event the panel serves the configured ``capital`` AS IT DID, even where the
    setting and the book's opening float differ (a setting changed after boot): only an applied event
    moves the figure to the book's float.
    """
    client, _conn, pf, state = served(tmp_path, config={"capital": 1200.0})
    assert pf.float_amount == 1000.0 and state.config["capital"] == 1200.0
    mandate = client.get("/api/webull").json()["mandate"]
    assert mandate["capital"] == 1200.0
    assert client.get("/api/status").json()["float"] == 1200.0
    account = client.get("/api/account").json()
    for key, expected in (("cash", pf.cash), ("reserve", pf.reserve), ("float", pf.float_amount),
                          ("float_cash", pf.float_cash), ("float_equity", pf.float_equity({})),
                          ("realised_pnl", pf.realised_pnl), ("fees_paid", pf.fees_paid)):
        assert account[key] == expected, key


def test_the_switches_table_hid_the_capital_switch():
    """The capital ledger's rollback switch has a row in Switches, with what it does."""
    from tbot.web import api as api_mod

    now = dt.datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    body = api_mod._switches_payload(DashboardState(config=load_config({})), now)
    row = next(r for r in body["rows"] if r["name"] == "capital_events_enabled")
    assert row["state"] == "ON"
    assert row["change_line"] == "TBOT_CAPITAL_EVENTS_ENABLED=false"
    assert "Capital ledger" in row["what"]


def test_the_book_total_was_reconciled_to_the_float_and_not_to_what_was_contributed(tmp_path):
    """Red team (6): once money moves, ``book_total.net == equity - contributed``, not ``equity - float``.

    After tonight's migration the float is $1,310.93 and the account holds $1,000.01. Trading made
    -$135.81 (the book total, which a deposit is not part of); measured against the float it would
    read -$310.92. The Account panel's ``trading_net`` is the same number, so the two panels
    reconcile to the cent, and neither is the float's difference.
    """
    from tbot.storage.roundtrips import pnl_summary

    client, _conn, _pf, _state = served(tmp_path, events=MIGRATION)
    account = client.get("/api/account").json()
    book_total = client.get("/api/pnl").json()["all_time"]["book_total"]
    contributed = account["capital"]["contributed"]

    assert account["float"] == 1310.93, "the premise: the float moved"
    assert book_total["net"] == round(account["equity"] - contributed, 2) == -135.81
    assert book_total["net"] == account["capital"]["trading_net"]
    assert book_total["net"] != round(account["equity"] - account["float"], 2)
    assert "book_total.net == equity - contributed" in pnl_summary.__doc__


def test_a_failing_capital_block_took_the_account_panel_down(tmp_path, monkeypatch):
    """The capital block is an addition. If it cannot be built the rest of ``/api/account`` still is,
    and the block says so instead of vanishing (a panel never raises; unknown is not absent)."""
    from tbot.web import api as api_mod

    def broken(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(api_mod, "_capital_block", broken)
    client, _conn, pf, _state = served(tmp_path)
    response = client.get("/api/account")
    assert response.status_code == 200
    body = response.json()
    assert body["cash"] == pf.cash and body["float"] == pf.float_amount
    assert body["capital"]["available"] is False
    assert body["capital"]["why"] == "the capital block could not be built"
