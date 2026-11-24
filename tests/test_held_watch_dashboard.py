"""HELD-WATCH-A, what the page is told: the newer mark, with its own age, and nothing else.

The dashboard read the marks the last CYCLE published, so a position's mark was up to a minute
old (the operator, 13 Oct 2026: "in one minute, everything might change"). The held-position watch
publishes what it read between cycles and three handlers overlay it. These tests hold the overlay
to its contract: the fresher DATED mark wins per contract and says how old it is; a stopped
watch's mark is visibly stale; a mark the watch could not read is the cycle's, never a guess; and
with the watch off every row and the account still carry the age keys, because a cycle's mark is
dated by its own book (G13, 17 Nov 2026) and a stale one says so.
"""
from __future__ import annotations

import datetime as dt
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Fill
from tbot.compute.freshmark import Mark
from tbot.engine import CycleResult
from tbot.ops.health import Level, SourceRegistry
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, WatchedQuote, WatchReading, create_app
from tests.test_dashboard_render import _without_comments, script_source

OCC = "TSLA261016C00360000"
OCC2 = "TSLA261016P00340000"

BASE_POSITION_KEYS = {
    # the profit floor (wave 5, 24 Nov 2026): three additive keys on every row, set for a `long_term` lot
    "profit_floor_enabled", "profit_floor_arm_price", "profit_floor_price",
    "symbol", "dte", "quantity", "venue", "bought_at", "avg_cost", "cost_basis", "mark",
    "unrealised", "opened_at", "sold_at", "target_price", "target_gain", "target_fraction",
    "target_basis", "quick_profit_price", "quick_profit_dollars", "quick_profit_basis",
    "stop_price", "stop_fraction", "progress", "friction", "cost_floor_price", "cost_floor_gain",
    "cost_floor_clears", "cost_floor_target", "cost_floor_target_basis", "cost_floor_basis",
    "hours_held", "max_hold_hours", "exit_reason", "exit_detail",
    # F3 (28 Oct 2026): a long-term lot's own calendar-day hold ceiling, the days actually
    # held, its event-flatten lead, and which strategy's lot this is -- `None` for every
    # ordinary lot, which has none of this strategy's own dials.
    "max_hold_days", "days_held", "event_flatten_lead_days", "strategy",
    # LONG-TERM-SAME-DAY (18 Nov 2026): whether a long-term lot is sold the day it is bought, and
    # the words for the hold column -- `None` for every ordinary lot.
    "same_day_only", "hold_note",
    # OPERATOR-MANUAL-CLOSE (9 Nov 2026): read-only badge, true once an operator has run
    # `python -m tbot.ops.manual_close` for this symbol and the bot has not yet resolved it.
    "manual_close_pending",
    # N16 slice 1 (20 Nov 2026): where an operator's Sell stands, as text for the page --
    # `requested`, `sent` or `failed` (`None` with no pending request), the time the request was
    # written, and the engine's own words or the lane's reason. Display only.
    "manual_close_state", "manual_close_at", "manual_close_detail",
    # F-S8 (20 Nov 2026): when the engine's last attempt was made, for a `sent` or `failed` Sell.
    "manual_close_attempt_at",
}
WATCH_KEYS = {"marked_at", "mark_age_s", "mark_source", "mark_stale", "mark_basis",
              "received_at", "quote_stamp", "quote_age_s"}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _state(*, held=(OCC,)) -> DashboardState:
    reg = SourceRegistry()
    reg.register("webull_chain", critical=True, expected_gap_s=900)
    reg.get("webull_chain").record_success(_now(), content_ts=_now())
    pf = Portfolio(starting_cash=5000.0)
    for occ in held:
        pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.0, fees=0.1,
                           filled_at=_now() - dt.timedelta(minutes=20), spread_at_fill=0.1,
                           venue="webull"))
    return DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True, "cycle_seconds": 60,
                "daily_friction_budget_fraction": 0.025, "max_chain_staleness_s": 1200},
        portfolio=pf, registry=reg)


def _publish_cycle(state: DashboardState, *, age_s: float, marks: dict[str, float],
                   book_age_s: float = 0.0) -> None:
    """Publish a cycle that ran ``age_s`` ago and read each mark off a book ``book_age_s`` old.

    G13 (17 Nov 2026): a cycle mark is dated by its BOOK (``Mark.effective_age_s``), read at the
    instant the cycle ran, not by the cycle. The default book is read at that instant, so a
    mark's age is the cycle's age, which is what these tests were written against.
    """
    at = _now() - dt.timedelta(seconds=age_s)
    state.marks_detail = {occ: Mark(value=m, basis="recorded", effective_age_s=book_age_s,
                                    recorded=m) for occ, m in marks.items()}
    state.marks_detail_at = at
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True, news_items=0, clusters=0,
                         candidates=0)
    state.publish_cycle(result, marks=marks, snapshot=None, clusters=[])


def _watch(state: DashboardState, *, age_s: float, marks: dict[str, float], status="on",
           reason=None, skipped=None, at_none=False, quote_age_s: float = 4.0,
           stamp: str = "stamped") -> WatchReading:
    at = _now() - dt.timedelta(seconds=age_s)
    quoted = None if stamp != "stamped" else at - dt.timedelta(seconds=quote_age_s)
    quotes = {s: WatchedQuote(bid=round(m - 0.05, 2), ask=round(m + 0.05, 2),
                              bid_size=3.0, ask_size=4.0, quoted_at=quoted, stamp=stamp)
              for s, m in marks.items()}
    return state.publish_watch(WatchReading(
        state=status, reason=reason, status_at=_now(), at=None if at_none else at, marks=marks,
        quotes=quotes, spot=351.25, spot_at=at, interval_s=5.0, ticks=7, window_used=31,
        window_cap=48, skipped=skipped))


def _client(state: DashboardState) -> TestClient:
    return TestClient(create_app(state))


# ============================================================ the minute-old mark
def test_the_mark_a_dashboard_showed_was_a_minute_old():
    """The cycle published a mark of 1.00 fifty seconds ago. The watch read the contract two
    seconds ago and it is 1.30. The position, the account's equity and its unrealised P&L must
    be priced at 1.30, and the row must say that mark is two seconds old and the watch's."""
    state = _state()
    _publish_cycle(state, age_s=50.0, marks={OCC: 1.00})
    c = _client(state)

    before_rows = c.get("/api/positions").json()
    before_equity = c.get("/api/account").json()["equity"]
    assert before_rows[0]["mark"] == pytest.approx(1.00)
    # G13: with the watch unpublished the row still says how old its mark is and whose it is.
    assert before_rows[0]["mark_source"] == "cycle", "the cycle's own mark was left unlabelled"
    assert 45.0 <= before_rows[0]["mark_age_s"] <= 56.0

    _watch(state, age_s=2.0, marks={OCC: 1.30})
    row = c.get("/api/positions").json()[0]
    assert row["mark"] == pytest.approx(1.30), f"still showing the cycle's {row['mark']}"
    assert row["unrealised"] == pytest.approx(30.0)
    assert row["mark_source"] == "watch"
    assert 1.5 <= row["mark_age_s"] <= 8.0
    assert row["mark_stale"] is False
    assert row["marked_at"] is not None and "T" in row["marked_at"]
    assert "bid 1.25 / ask 1.35" in row["mark_basis"]
    acct = c.get("/api/account").json()
    assert acct["equity"] - before_equity == pytest.approx(30.0), (
        "the account was priced off the cycle's mark while the position was priced off the "
        "watch's: two panels, two prices for one contract")
    assert acct["mark_source"] == "watch" and acct["mark_stale"] is False
    assert 1.5 <= acct["mark_age_s"] <= 8.0


def test_a_mark_older_than_the_cycle_s_own_replaced_it():
    """The cycle that published AFTER the watch's last tick carries a later mark and wins by
    that comparison alone: the watch's mark is never allowed to be an OLDER one."""
    state = _state()
    _watch(state, age_s=70.0, marks={OCC: 1.30})
    _publish_cycle(state, age_s=10.0, marks={OCC: 1.12}, book_age_s=5.0)
    row = _client(state).get("/api/positions").json()[0]
    assert row["mark"] == pytest.approx(1.12)
    assert row["mark_source"] == "cycle"
    # G13: dated by the book the cycle read (5 s old when it ran, 10 s ago), not by the cycle.
    assert 13.0 <= row["mark_age_s"] <= 18.0


def test_a_stopped_watch_s_last_mark_was_left_looking_live():
    """"Stale data is always visibly stale." A watch that stopped (a breaker, a sleep) leaves its
    last mark standing with its TRUE and growing age, flagged stale past 15 s, and the health row
    says it is not ticking and why."""
    state = _state()
    _publish_cycle(state, age_s=90.0, marks={OCC: 1.00})
    _watch(state, age_s=40.0, marks={OCC: 1.30}, status="stopped",
           reason="api.webull.com: breaker open (640s)")
    c = _client(state)
    row = c.get("/api/positions").json()[0]
    assert row["mark"] == pytest.approx(1.30)
    assert row["mark_source"] == "watch" and row["mark_stale"] is True
    assert 40.0 <= row["mark_age_s"] <= 50.0, (
        "the mark is dated by the older of its receipt (40 s) and the venue's stamp (44 s)")
    health = {h["source"]: h for h in c.get("/api/health").json()}
    assert health["held_watch"]["status"] == "unknown"
    assert "breaker open (640s)" in health["held_watch"]["detail"]
    assert health["held_watch"]["critical"] is False


def test_a_ticking_watch_that_went_quiet_was_painted_healthy():
    state = _state()
    _publish_cycle(state, age_s=90.0, marks={OCC: 1.00})
    _watch(state, age_s=2.0, marks={OCC: 1.30})
    c = _client(state)
    assert {h["source"]: h for h in c.get("/api/health").json()}["held_watch"][
        "status"] == "healthy"
    _watch(state, age_s=75.0, marks={OCC: 1.30}, status="on")        # says on; silent for 75 s
    row = {h["source"]: h for h in c.get("/api/health").json()}["held_watch"]
    assert row["status"] == "degraded", row
    assert row["staleness_s"] >= 70.0


def test_a_contract_the_watch_could_not_price_took_the_cycle_s_mark():
    """A one-sided blink is a gap, never a price: the contract the watch published no mark for
    keeps the cycle's, labelled the cycle's, beside one the watch did price."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle(state, age_s=50.0, marks={OCC: 1.00, OCC2: 2.00})
    _watch(state, age_s=2.0, marks={OCC: 1.30})                      # OCC2 absent: one-sided
    rows = {r["symbol"]: r for r in _client(state).get("/api/positions").json()}
    assert rows[OCC]["mark_source"] == "watch" and rows[OCC]["mark"] == pytest.approx(1.30)
    assert rows[OCC2]["mark_source"] == "cycle" and rows[OCC2]["mark"] == pytest.approx(2.00)
    assert 45.0 <= rows[OCC2]["mark_age_s"] <= 56.0


def test_the_account_was_as_old_as_its_freshest_mark_instead_of_its_oldest():
    """A book is exactly as old as its OLDEST mark. The account says that one."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle(state, age_s=50.0, marks={OCC: 1.00, OCC2: 2.00})
    _watch(state, age_s=2.0, marks={OCC: 1.30})
    acct = _client(state).get("/api/account").json()
    assert acct["mark_source"] == "cycle"
    assert 45.0 <= acct["mark_age_s"] <= 56.0


# ============================================================ the watch off
def test_with_the_watch_off_every_payload_was_the_payload_it_was():
    """The equivalence the rollback promises: nothing published, nothing new in any payload."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle(state, age_s=30.0, marks={OCC: 1.00, OCC2: 2.00})
    c = _client(state)
    rows = c.get("/api/positions").json()
    # G13 (17 Nov 2026): "every payload is exactly what it was" no longer holds for the age keys.
    # A cycle mark is labelled with its own age with the watch off too, so the rows gain the age
    # keys and the account gains its four; nothing else in any payload moves, and the health
    # table is still the chain's alone.
    assert {frozenset(r) for r in rows} == {frozenset(BASE_POSITION_KEYS | WATCH_KEYS)}
    assert {r["mark_source"] for r in rows} == {"cycle"}
    acct = c.get("/api/account").json()
    assert {"marked_at", "mark_age_s", "mark_source", "mark_stale"} <= set(acct)
    assert acct["mark_source"] == "cycle"
    assert not {"received_at", "quote_stamp", "quote_age_s", "mark_basis"} & set(acct)
    assert [h["source"] for h in c.get("/api/health").json()] == ["webull_chain"]
    # And the same book with the overlay in play differs ONLY by the additive keys.
    _watch(state, age_s=2.0, marks={OCC: 1.30, OCC2: 2.10})
    rows2 = c.get("/api/positions").json()
    assert {frozenset(r) for r in rows2} == {frozenset(BASE_POSITION_KEYS | WATCH_KEYS)}


def test_the_overlay_took_the_account_panel_down():
    """The overlay is display. A reading that is not a reading (a bug, a half-built object)
    must leave every panel serving the cycle's own marks."""
    state = _state()
    _publish_cycle(state, age_s=30.0, marks={OCC: 1.00})
    state.watch = SimpleNamespace(state="on")                       # not a WatchReading
    c = _client(state)
    assert c.get("/api/positions").json()[0]["mark"] == pytest.approx(1.00)
    assert c.get("/api/account").json()["available"] is True
    assert [h["source"] for h in c.get("/api/health").json()] == ["webull_chain"]


def test_a_naive_watch_stamp_was_taken_as_utc():
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1)."""
    with pytest.raises(ValueError):
        WatchReading(state="on", reason=None, status_at=dt.datetime(2026, 10, 13, 14, 0, 0))
    with pytest.raises(ValueError):
        WatchReading(state="on", reason=None, status_at=_now(),
                     at=dt.datetime(2026, 10, 13, 14, 0, 0))


# ===================================================== read-only, and read by the page
def test_the_dashboard_grew_no_way_to_act_through_the_watch():
    """No new route, no write method, and the watch's reading cannot be reached through one."""
    state = _state()
    app = create_app(state)
    paths = {getattr(r, "path", "") for r in app.routes}
    assert not [p for p in paths if "held" in p or p.rstrip("/").endswith("/watch")], (
        "the watch grew a route of its own")
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    for route in app.routes:
        methods = getattr(route, "methods", set()) or set()
        if route.path in pinned_write_paths:
            assert methods & {"POST"} and not (methods & {"PUT", "PATCH", "DELETE"}), route.path
            continue
        assert not (methods & {"POST", "PUT", "PATCH", "DELETE"}), route.path
    reading = _watch(state, age_s=1.0, marks={OCC: 1.30})
    with pytest.raises((AttributeError, TypeError)):
        reading.marks[OCC] = 9.99                                   # type: ignore[index]
    with pytest.raises((AttributeError, TypeError)):
        reading.state = "on"                                        # type: ignore[misc]


def test_every_key_the_watch_adds_has_a_reader_in_the_page():
    """A field nobody renders is a measurement nobody sees: the page reads all five."""
    src = _without_comments(script_source())
    missing = [k for k in sorted(WATCH_KEYS) if not re.search(rf"\b{k}\b", src)]
    assert not missing, f"/api/positions serves {missing} and the page reads none of them"


def test_the_health_row_had_the_keys_the_page_renders():
    """The watch's row is drawn by the one row renderer, so it carries exactly the keys of every
    other row -- no new key for the page to be told about."""
    state = _state()
    _publish_cycle(state, age_s=5.0, marks={OCC: 1.00})
    _watch(state, age_s=1.0, marks={OCC: 1.30})
    rows = _client(state).get("/api/health").json()
    assert len(rows) == 2
    assert set(rows[0]) == set(rows[1])


# ============================== the age is the quote's own, not the receipt's (B2)
def test_a_quote_the_venue_last_changed_three_hours_ago_read_live_zero_seconds():
    """The verifier's B2 at the endpoint: even if a quote with an old stamp reached a reading
    (it does not: ``judge_held_quote`` makes it a gap), the age served is the OLDER of the
    receipt and the venue's stamp -- "a measurement makes the book look older, never younger"
    -- so the row is three hours old and stale, never "0 s"."""
    state = _state()
    # G13: the cycle's mark is from a book FIVE hours old, so the watch's three-hour-old mark is
    # still the fresher dated one and is the one shown (a cycle mark from a fresh book would win:
    # see test_a_watch_mark_the_venue_last_changed_three_hours_ago_lost_to_a_fresh_cycle_mark).
    _publish_cycle(state, age_s=50.0, marks={OCC: 1.00}, book_age_s=5 * 3600.0)
    _watch(state, age_s=0.5, marks={OCC: 1.30}, quote_age_s=3 * 3600.0)
    row = _client(state).get("/api/positions").json()[0]
    assert row["mark_source"] == "watch"
    assert row["mark_age_s"] >= 3 * 3600.0, row["mark_age_s"]
    assert row["mark_stale"] is True
    assert row["quote_age_s"] >= 3 * 3600.0 and row["quote_stamp"] == "stamped"
    assert row["marked_at"] != row["received_at"], "the mark is dated by the stamp, not receipt"
    acct = _client(state).get("/api/account").json()
    assert acct["mark_age_s"] >= 3 * 3600.0 and acct["mark_stale"] is True


def test_the_page_drew_a_three_hour_old_quote_as_live_zero_seconds(tmp_path):
    """The real renderer in node, on the real endpoint's rows: a 4 s old quote is "live 4 s", the
    three-hour one is drawn old and stale, and an unstamped or future-stamped quote says what it
    is beside its age."""
    import json

    from tests.page_harness import js, run_page

    state = _state(held=(OCC, OCC2, "TSLA261016C00370000", "TSLA261016C00380000"))
    _publish_cycle(state, age_s=50.0, marks={s: 1.0 for s in (
        OCC, OCC2, "TSLA261016C00370000", "TSLA261016C00380000")}, book_age_s=5 * 3600.0)
    at = _now() - dt.timedelta(seconds=1.0)
    quotes = {
        OCC: WatchedQuote(bid=1.25, ask=1.35, quoted_at=at - dt.timedelta(seconds=4)),
        OCC2: WatchedQuote(bid=1.25, ask=1.35, quoted_at=at - dt.timedelta(hours=3)),
        "TSLA261016C00370000": WatchedQuote(bid=1.25, ask=1.35, stamp="unstamped"),
        "TSLA261016C00380000": WatchedQuote(bid=1.25, ask=1.35, stamp="future"),
    }
    state.publish_watch(WatchReading(
        state="on", reason=None, status_at=_now(), at=at, marks={s: 1.3 for s in quotes},
        quotes=quotes, interval_s=5.0, ticks=3))
    rows = {r["symbol"]: r for r in _client(state).get("/api/positions").json()}

    def drawn(symbol: str) -> str:
        out = run_page(f"""
          renderPositions([{js(rows[symbol])}], {{available:true}}, null, null, null);
          __out=__els["positions"].innerHTML;
        """, tmp_path=tmp_path)
        return out

    fresh, old = drawn(OCC), drawn(OCC2)
    import re

    assert re.search(r"live [4-7] s", fresh), fresh[-400:]
    assert "live 0 s" not in old and "live 3 h old" in old, old[-400:]
    assert "own stamp is 3 h old" in old, "the quote's own age is in the cell's tooltip"
    assert "own stamp" in fresh and "stamp is 3 h" not in fresh
    assert "not stamped" in drawn("TSLA261016C00370000")
    assert "stamped in the future" in drawn("TSLA261016C00380000")
    assert json.dumps(sorted(rows[OCC2])) != "", "the row carries the new keys"
