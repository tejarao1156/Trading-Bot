"""Closed round trips, and the reasoning at both ends of each one."""
import datetime as dt
import json
import sqlite3

import pytest

from tbot.market_calendar import ET
from tbot.storage.roundtrips import (
    RoundTrip,
    load_round_trips,
    pnl_summary,
    strategy_window_counts,
)


def _db():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE option_contract (contract_id INTEGER PRIMARY KEY,
                                      occ_symbol TEXT);
        CREATE TABLE fill (fill_id INTEGER PRIMARY KEY, order_id TEXT,
                           contract_id INTEGER, qty INTEGER, price REAL,
                           fees REAL, filled_at TEXT);
        CREATE TABLE order_events (event_id INTEGER PRIMARY KEY, order_id TEXT,
                                   payload_json TEXT);
    """)
    conn.execute("INSERT INTO option_contract VALUES (1, 'TSLA260918C00385000')")
    return conn


def _fill(conn, order_id, qty, price, fees, at, meta=None):
    conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, "
                 "filled_at) VALUES (?,1,?,?,?,?)",
                 (order_id, qty, price, fees, at.isoformat()))
    conn.execute("INSERT INTO order_events (order_id, payload_json) VALUES (?,?)",
                 (order_id, json.dumps({"meta": meta or {}})))


def test_a_round_trip_carries_why_it_was_opened_and_why_it_was_closed():
    """Both halves were already on the order events and nothing read them back.

    A trade is only a lesson if you can say what you believed when you opened it
    and what made you close it. The entry rationale and the exit rule were both
    recorded from the first live fill; there was no way to see either.
    """
    conn = _db()
    t0 = dt.datetime(2026, 9, 8, 14, 26, tzinfo=dt.UTC)
    _fill(conn, "o1", 1, 3.45, 0.0375, t0,
          {"headline": "market structure, no news", "carried_by": "news+chart",
           "confidence": 0.5264, "event_class": "structural"})
    _fill(conn, "o2", -1, 4.55, 0.0502, t0 + dt.timedelta(hours=2),
          {"exit": True, "reason": "time",
           "detail": "held 2.0 trading hours against a 2.0h limit"})

    trips, orphans = load_round_trips(conn)
    assert not orphans
    assert len(trips) == 1
    t = trips[0]
    assert t.why_bought["headline"] == "market structure, no news"
    assert t.why_bought["carried_by"] == "news+chart"
    assert t.why_sold["reason"] == "time"
    assert "2.0h limit" in t.why_sold["detail"]
    assert t.gross == pytest.approx(110.0)
    assert t.net == pytest.approx(110.0 - 0.0877)
    assert t.won


def test_a_trade_that_made_money_gross_and_lost_it_to_fees_is_a_loss():
    """Net of every cost is the only definition that means anything.

    Counting a $9 gain that paid $10 of friction as a win is how a strategy with
    no edge reports one.
    """
    conn = _db()
    t0 = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    _fill(conn, "o1", 1, 3.00, 6.0, t0)
    _fill(conn, "o2", -1, 3.09, 6.0, t0 + dt.timedelta(hours=1))
    trips, _ = load_round_trips(conn)
    assert trips[0].gross == pytest.approx(9.0)
    assert not trips[0].won


def test_two_lots_of_one_contract_are_two_round_trips():
    """Not one averaged position.

    The repository has already paid for the blended version: `open_meta` keyed
    by symbol was overwritten by the second entry, so the closed trade carried
    the first entry's price beside the second entry's confidence.
    """
    conn = _db()
    t0 = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    _fill(conn, "a", 1, 3.00, 0.04, t0, {"headline": "first"})
    _fill(conn, "b", 1, 4.00, 0.04, t0 + dt.timedelta(minutes=5), {"headline": "second"})
    _fill(conn, "c", -1, 5.00, 0.04, t0 + dt.timedelta(hours=1), {"reason": "target"})
    _fill(conn, "d", -1, 5.00, 0.04, t0 + dt.timedelta(hours=2), {"reason": "time"})

    trips, _ = load_round_trips(conn)
    assert len(trips) == 2
    # First in, first out: the $3.00 lot is closed first and keeps its own belief.
    assert trips[0].entry_price == 3.00
    assert trips[0].why_bought["headline"] == "first"
    assert trips[1].entry_price == 4.00
    assert trips[1].why_bought["headline"] == "second"


def test_three_buys_and_three_sells_in_one_session_are_three_round_trips():
    """Named after a claim this repository published and had to withdraw.

    Contract 38 in the live ledger was bought three times in a row -- 1.52,
    1.55, 1.59 at 14:16, 14:17 and 14:18 -- and sold three times -- 2.27, 2.44,
    2.36. An ad-hoc pairing written for the exit-replay report aggregated that
    *contiguous run of same-side fills* into one lot of three and closed it with
    one averaged sale, which turned three wins into one and reported the whole
    book as 11 round trips, 2 wins (18.2%), average win $174.83. The ledger's
    own answer is 13 round trips, 4 wins (30.8%), average win $87.42 -- and
    $174.83 is exactly twice $87.42, because two wins had been folded into a
    third.

    The tell was that the **total** agreed to the cent (+$103.95, which
    ``/api/account`` corroborates as $1,103.95 equity against a $1,000 float).
    Same fills, wrong pairing, and a correct total is what let it survive a
    look. ``load_round_trips`` had the right answer the whole time; the mistake
    was writing a second pairing rather than reusing it.

    ``test_two_lots_of_one_contract_are_two_round_trips`` is not idle against
    a run-collapsing pairing -- its two buys are contiguous too, so collapsing
    them blends $3.00 and $4.00 into a $3.50 entry and it fails. What it does
    not reach is the arithmetic that made the published figure look right: with
    two lots the collapsed version returns one trip and one leftover sell, and
    with three it returns one trip whose profit is the sum of three while the
    TOTAL over the book stays correct to the cent. That is the shape asserted
    below -- the count, the unmatched sells, and the fact that no single trip
    may carry more than half the run's profit -- and none of it is expressible
    in two lots.
    """
    conn = _db()
    t0 = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    # Three buys with nothing between them -- the shape that was collapsed.
    for i, (oid, px) in enumerate((("b1", 1.52), ("b2", 1.55), ("b3", 1.59))):
        _fill(conn, oid, 1, px, 0.0375, t0 + dt.timedelta(minutes=i),
              {"headline": oid})
    for i, (oid, px) in enumerate((("s1", 2.27), ("s2", 2.44), ("s3", 2.36))):
        _fill(conn, oid, -1, px, 0.0455, t0 + dt.timedelta(minutes=30 + i),
              {"reason": "target"})

    trips, orphans = load_round_trips(conn)
    assert len(trips) == 3, "a run of three same-side fills is three lots"
    assert not orphans, "collapsing the run leaves its later sells unmatched"
    # First in, first out, lot by lot: 1.52 closes against 2.27, not against an
    # average of the three sales.
    assert [t.entry_price for t in trips] == [1.52, 1.55, 1.59]
    assert [t.exit_price for t in trips] == [2.27, 2.44, 2.36]
    assert [t.why_bought["headline"] for t in trips] == ["b1", "b2", "b3"]
    assert all(t.quantity == 1 for t in trips)
    # Three wins, not one. The collapsed version reported one win worth the sum.
    assert sum(1 for t in trips if t.won) == 3
    collapsed = sum(t.net for t in trips)
    assert max(t.net for t in trips) < collapsed / 2, (
        "one round trip carries more than half the run's profit, which is what "
        "an aggregated lot looks like")
    # The total is the thing that agreed under the defect, so it is asserted
    # here too: it must still agree, or this test would pass a pairing that
    # fixed the count by losing money.
    assert collapsed == pytest.approx(240.75, abs=0.01)


def test_a_sell_with_no_recorded_buy_is_reported_not_dropped():
    """It means the ledger and the venue disagree about what was open.

    Silently discarding the row hides exactly the thing reconciliation exists
    to find.
    """
    conn = _db()
    t0 = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    _fill(conn, "only", -1, 5.00, 0.04, t0, {"reason": "target"})
    trips, orphans = load_round_trips(conn)
    assert trips == []
    assert len(orphans) == 1
    assert "no recorded buy" in orphans[0]["note"]


@pytest.mark.parametrize("bad", [None, 1757342819, 1757342819.5, b"2026-09-08",
                                 "", "not a timestamp"])
def test_one_unusable_filled_at_does_not_take_the_whole_endpoint_down(bad):
    """It took `/api/pnl` and `/api/trades` down three times on 2026-09-13/14.

    `TypeError: fromisoformat: argument must be str`, straight out of a handler,
    so both panels returned 500 and rendered blank. SQLite does not enforce
    column types: a column declared TEXT holds whatever was written to it, and
    every value here raises rather than returning something wrong.

    A row that cannot be dated is reported as an orphan, the same treatment a
    sell with no buy gets and for the same reason -- a ledger disagreeing with
    itself is a finding, not a row to drop in silence. The good rows around it
    must still produce their round trip, because one bad stamp losing a day of
    P&L is the failure this guards.
    """
    conn = _db()
    t0 = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    _fill(conn, "good-buy", 1, 3.00, 0.04, t0)
    _fill(conn, "good-sell", -1, 4.00, 0.04, t0 + dt.timedelta(hours=1))
    conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, "
                 "filled_at) VALUES ('broken',1,1,9.99,0.04,?)", (bad,))

    trips, orphans = load_round_trips(conn)

    assert len(trips) == 1, "the healthy round trip must survive the bad row"
    assert trips[0].gross == pytest.approx(100.0)
    assert any(o.get("reason") == "unusable filled_at" for o in orphans), orphans


def test_the_windows_are_measured_on_the_markets_date():
    """Eastern, never UTC.

    At 21:34 Eastern the UTC date is already tomorrow, so a UTC "today" shows
    an empty day beside a session that has just closed.
    """
    conn = _db()
    # 20:30 Eastern on 8 September is 00:30 UTC on the 9th.
    entry = dt.datetime(2026, 9, 8, 19, 0, tzinfo=ET)
    exit_ = dt.datetime(2026, 9, 8, 20, 30, tzinfo=ET)
    _fill(conn, "o1", 1, 3.00, 0.04, entry)
    _fill(conn, "o2", -1, 4.00, 0.04, exit_, {"reason": "target"})
    trips, _ = load_round_trips(conn)
    assert trips[0].closed_on == dt.date(2026, 9, 8)
    assert trips[0].closed_at.astimezone(dt.UTC).date() == dt.date(2026, 9, 9)

    s = pnl_summary(trips, now=exit_)
    assert s["today"]["trades"] == 1, "the UTC date would have shown an empty day"


def test_the_week_runs_from_monday():
    """A rolling seven days moves the boundary under the reader every time they
    look."""
    conn = _db()
    tue = dt.datetime(2026, 9, 8, 12, 0, tzinfo=ET)          # a Tuesday
    _fill(conn, "o1", 1, 3.00, 0.04, tue - dt.timedelta(days=1))
    _fill(conn, "o2", -1, 4.00, 0.04, tue - dt.timedelta(days=1, hours=-1),
          {"reason": "target"})
    trips, _ = load_round_trips(conn)
    s = pnl_summary(trips, now=tue)
    assert s["week_starts"] == "2026-09-07"
    assert s["week"]["trades"] == 1, "Monday's trade is in this week"
    assert s["today"]["trades"] == 0


def test_the_summary_states_the_sample_floor_beside_the_win_rate():
    """A win rate over three trades is a fact about three trades."""
    conn = _db()
    t0 = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    _fill(conn, "o1", 1, 3.00, 0.04, t0)
    _fill(conn, "o2", -1, 4.00, 0.04, t0 + dt.timedelta(hours=1), {"reason": "target"})
    trips, _ = load_round_trips(conn)
    s = pnl_summary(trips, now=t0)
    assert s["sample_floor"] == 30
    assert s["all_time"]["win_rate"] == 1.0
    assert s["all_time"]["trades"] == 1


# ------------------------------- strategy_window_counts (STRATEGIES-PAGE-SUMMARY, 13 Nov 2026)

def _rt(*, won, closed_at) -> RoundTrip:
    """A minimal round trip, won or lost by construction, closed at `closed_at`.
    Only `closed_on`/`won` are read by `strategy_window_counts`, so every other
    field is a placeholder."""
    entry, exit_ = (1.00, 2.00) if won else (2.00, 1.00)
    return RoundTrip(
        occ_symbol="TSLA260918C00385000", quantity=1,
        entry_price=entry, exit_price=exit_, entry_fees=0.0, exit_fees=0.0,
        opened_at=closed_at - dt.timedelta(hours=1), closed_at=closed_at)


def test_strategy_window_counts_splits_today_this_week_and_all_time():
    """Today, this week (Monday on) and all time, each the market's own date
    (CLAUDE.md section 1: never UTC) -- the exact windows `pnl_summary` uses."""
    now = dt.datetime(2026, 11, 11, 15, 0, tzinfo=ET)        # a Wednesday
    monday = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)      # this week, not today
    last_week = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)   # outside this week
    rows = [
        _rt(won=True, closed_at=now),                 # today, win
        _rt(won=False, closed_at=now),                # today, loss
        _rt(won=True, closed_at=monday),               # this week, win
        _rt(won=False, closed_at=last_week),           # all-time only, loss
    ]
    counts = strategy_window_counts(
        rows, now=now, closed_on=lambda t: t.closed_on, won=lambda t: t.won)
    assert counts["today"] == {"trades": 2, "wins": 1, "losses": 1}
    assert counts["week"] == {"trades": 3, "wins": 2, "losses": 1}
    assert counts["all_time"] == {"trades": 4, "wins": 2, "losses": 2}


def test_strategy_window_counts_all_time_applies_no_date_filter():
    """A genuinely separate count from the 30-day slice a strategy's own box
    serves under a similar name -- a trade from 60 days ago still counts here,
    where it would already have fallen out of that window."""
    now = dt.datetime(2026, 11, 11, 15, 0, tzinfo=ET)
    old = now - dt.timedelta(days=60)
    rows = [_rt(won=True, closed_at=old)]
    counts = strategy_window_counts(
        rows, now=now, closed_on=lambda t: t.closed_on, won=lambda t: t.won)
    assert counts["all_time"] == {"trades": 1, "wins": 1, "losses": 0}
    assert counts["today"] == {"trades": 0, "wins": 0, "losses": 0}
    assert counts["week"] == {"trades": 0, "wins": 0, "losses": 0}


def test_strategy_window_counts_on_an_empty_row_set():
    now = dt.datetime(2026, 11, 11, 15, 0, tzinfo=ET)
    counts = strategy_window_counts(
        [], now=now, closed_on=lambda t: t.closed_on, won=lambda t: t.won)
    zero = {"trades": 0, "wins": 0, "losses": 0}
    assert counts == {"today": zero, "week": zero, "all_time": zero}


def test_strategy_window_counts_accepts_a_dict_shaped_row_via_its_accessors():
    """A shadow strategy's own graded row is a plain dict, not a `RoundTrip` --
    the same function must count either without a second implementation of
    the day/week arithmetic."""
    now = dt.datetime(2026, 11, 11, 15, 0, tzinfo=ET)
    rows = [
        {"closed_at": now.isoformat(), "won": True},
        {"closed_at": now.isoformat(), "won": False},
    ]

    def closed_on(e):
        return dt.datetime.fromisoformat(e["closed_at"]).astimezone(ET).date()

    counts = strategy_window_counts(
        rows, now=now, closed_on=closed_on, won=lambda e: e["won"])
    assert counts["today"] == {"trades": 2, "wins": 1, "losses": 1}
