"""The pure timeline the Trades list is drawn from (CAPITAL-CORE ships it, CAPITAL-UI serves it).

``docs/audit/research/capital-ledger.md`` section 4.7. The page draws and decides
nothing: the running amount, the order of the rows and the words on them are
built here, from the round trips and the capital table alone, so the UI cannot
add up a different number from the account's.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.storage.capital import capital_timeline
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import RoundTrip, read_round_trips
from tbot.storage.trades import rebuild_portfolio
from tests._capital_cli_support import seed_fixture_fills
from tests._capital_support import ET, SUNDAY_NOON, et, stored_event

OCC = "TSLA260925C00400000"


def _trip(*, entry: float, exit_: float, closed: dt.datetime, counted: bool = True,
          fees: float = 0.0) -> RoundTrip:
    return RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=entry, exit_price=exit_,
        entry_fees=fees, exit_fees=fees, opened_at=closed - dt.timedelta(hours=1),
        closed_at=closed, counts_toward_mandate=counted)


def test_the_running_amount_disagreed_with_the_book(tmp_path):
    """On a flat book the last balance equals the account's cash, to the cent.

    The recorded 93 fills, then tonight's migration (release 175.11, add 135.82):
    the Trades list must end at $1,000.01 where ``/api/account.cash`` reads it.
    """
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    seed_fixture_fills(conn)
    events = [stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON),
              stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)]
    pf = rebuild_portfolio(conn, 1000.0, capital_events=events)
    trips, _orphans = read_round_trips(conn)
    assert not pf.open_positions

    timeline = capital_timeline(trips, events, {c.event_key for c in pf.book.capital},
                                1000.0, complete=True)

    assert timeline["running"]["book_now"] == round(pf.cash, 2) == 1000.01
    assert timeline["running"]["starting"] == 1000.0
    texts = [e["text"] for e in timeline["timeline"] if e["kind"] != "trade"]
    assert texts[0] == "+ $135.82 added \u2192 $1,000.01"
    assert texts[1] == "$175.11 of banked profit moved back into trading (book unchanged at $864.19)"
    assert texts[-1] == "Started with $1,000.00"
    assert timeline["timeline"][-1]["kind"] == "start"
    # Before the events the same trips end at the old book.
    plain = capital_timeline(trips, [], set(), 1000.0, complete=True)
    assert plain["running"]["book_now"] == pytest.approx(864.19, abs=0.005)
    counted = [r for r in timeline["trips"] if not r["counted"]]
    assert len(counted) == 1, "the one simulator trip (Rule M) is listed and not added"


def test_a_capital_row_was_ordered_by_its_text_timestamp():
    """A text sort files an Eastern trade and a UTC event on the wrong sides of each other.

    ``2026-10-04T22:30:00-04:00`` (a trade, 02:30 UTC on the 5th) sorts BEFORE
    ``2026-10-05T01:00:00+00:00`` as text and AFTER it as an instant.
    """
    trade = _trip(entry=1.00, exit_=2.00, closed=dt.datetime(2026, 10, 4, 22, 30, tzinfo=ET))
    event = stored_event(kind="deposit", cents=10000,
                         recorded_at=dt.datetime(2026, 10, 5, 1, 0, tzinfo=dt.UTC))
    assert str(trade.closed_at.isoformat()) < event.recorded_at, "the premise: text order lies"
    out = capital_timeline([trade], [event], {event.event_key}, 1000.0, complete=True)

    kinds = [e["kind"] for e in out["timeline"]]
    assert kinds == ["trade", "deposit", "start"], kinds        # newest first
    assert out["trips"][0]["balance_after"] == 1200.0           # deposit first, then +$100 trade
    assert out["timeline"][1]["balance_before"] == 1000.0
    assert out["timeline"][1]["balance_after"] == 1100.0


def test_a_tie_put_the_event_after_the_trade_it_preceded_in_the_replay():
    """At one instant the replay applies the event first, so the list shows the trade above it."""
    at = dt.datetime(2026, 10, 4, 12, 0, tzinfo=dt.UTC)
    trade = _trip(entry=1.00, exit_=1.50, closed=at)
    event = stored_event(kind="withdrawal", cents=2000, recorded_at=at)
    out = capital_timeline([trade], [event], {event.event_key}, 1000.0, complete=True)
    assert [e["kind"] for e in out["timeline"]][:2] == ["trade", "withdrawal"]
    assert out["trips"][0]["balance_after"] == pytest.approx(1030.0)     # 1000 - 20 + 50


def test_a_row_that_was_not_applied_moved_the_running_amount():
    event = stored_event(kind="deposit", cents=50000, recorded_at=SUNDAY_NOON)
    trade = _trip(entry=1.00, exit_=1.50, closed=et(2026, 10, 2, 14, 0))
    out = capital_timeline([trade], [event], set(), 1000.0, complete=True,
                           refusals={event.event_key: "recorded inside a regular session"})
    row = next(e for e in out["timeline"] if e["kind"] == "deposit")
    assert row["applied"] is False and row["tone"] == "refused"
    assert row["text"] == "recorded, not applied: recorded inside a regular session"
    assert row["why_not_applied"] == "recorded inside a regular session"
    assert out["running"]["book_now"] == 1050.0

    off = capital_timeline([trade], [event], set(), 1000.0, enabled=False, complete=True)
    off_row = next(e for e in off["timeline"] if e["kind"] == "deposit")
    assert off_row["why_not_applied"] == "capital events are switched off"
    assert off["running"]["enabled"] is False


def test_a_withdrawal_row_was_not_drawn_in_red_by_the_server():
    event = stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON)
    out = capital_timeline([], [event], {event.event_key}, 1000.0, complete=True)
    row = out["timeline"][0]
    assert row["tone"] == "removed"
    assert row["text"] == "\u2212 $50.00 taken out \u2192 $950.00"
    assert row["amount"] == 50.0 and row["effective_date"] == "2026-10-05"
    assert out["running"]["book_now"] == 950.0


def test_an_unreadable_trade_ledger_was_served_as_zero():
    """Unknown is not zero: no trips means no balances, said so, and not $1,000."""
    event = stored_event(kind="deposit", cents=10000, recorded_at=SUNDAY_NOON)
    out = capital_timeline(None, [event], {event.event_key}, 1000.0)
    assert out["running"]["available"] is False and out["running"]["book_now"] is None
    assert out["running"]["why"]
    row = out["timeline"][0]
    assert row["balance_before"] is None and row["balance_after"] is None
    assert row["text"] == "+ $100.00 added", "the sentence must not invent a total"


def test_a_not_counted_trip_moved_the_running_amount():
    counted = _trip(entry=1.00, exit_=1.50, closed=et(2026, 10, 1, 14, 0))
    simulated = _trip(entry=1.20, exit_=0.50, closed=et(2026, 10, 2, 14, 0), counted=False)
    out = capital_timeline([simulated, counted], [], set(), 1000.0, complete=True)
    assert out["trips"][1] == {"balance_after": 1050.0, "counted": True}
    assert out["trips"][0] == {"balance_after": 1050.0, "counted": False}
    assert out["running"]["book_now"] == 1050.0


def test_the_window_stops_at_the_oldest_listed_trade_unless_the_history_fits():
    old = stored_event(kind="deposit", cents=1000, recorded_at=et(2026, 9, 20, 12, 0))
    new = stored_event(kind="deposit", cents=2000, recorded_at=SUNDAY_NOON)
    trade = _trip(entry=1.00, exit_=1.10, closed=et(2026, 10, 1, 14, 0))
    keys = {old.event_key, new.event_key}
    windowed = capital_timeline([trade], [old, new], keys, 1000.0, complete=False)
    assert [e["kind"] for e in windowed["timeline"]] == ["deposit", "trade"]
    assert windowed["timeline"][0]["amount"] == 20.0
    assert all(e["kind"] != "start" for e in windowed["timeline"])
    full = capital_timeline([trade], [old, new], keys, 1000.0, complete=True)
    assert [e["kind"] for e in full["timeline"]] == ["deposit", "trade", "deposit", "start"]
    # The running amount counts the older deposit either way: the window only hides it.
    assert windowed["running"]["book_now"] == full["running"]["book_now"] == 1030.0 + 10.0
