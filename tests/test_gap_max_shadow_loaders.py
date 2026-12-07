"""The four read-only loaders of the gap-max practice copy, on small real-shaped fixtures: the bar book's own files, and a migrated ledger with the real schema (fix round 1, 7 Dec 2026).

Nothing is patched: the bars are written through ``BarBook`` and the ledger through its own migration, so a loader that reads the wrong column, the wrong tier or the wrong strategy fails here.
No file outside ``tmp_path`` is read and the live data folder is never opened.
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET, session_for
from tests._gap_max_support import D7, add_fill, add_order, gm, ledger, write_bars

RULE = {"readings": [{"k": 5, "bar_end": "2026-12-07T10:00:00-05:00", "macd_hist": 0.5, "rsi": 55.0}]}


# ---------------------------------------------------------------------------- load_finals
def test_a_lot_older_than_45_sessions_lost_its_bars(tmp_path):
    """From about 5 Feb 2027 a lot of 7 Dec was read with no bars (``sessions=45``, and the bar book looks back at most 60 calendar days): it must still have its bars."""
    last = dt.date(2027, 3, 15)
    write_bars(tmp_path, D7)
    write_bars(tmp_path, last)
    got = gm().load_finals(tmp_path, last)
    assert D7 in got and last in got
    assert len(got[D7]) == 30 and all(f.final_at is not None for f in got[D7])


def test_the_bars_are_read_from_the_first_counted_day_and_not_before(tmp_path):
    write_bars(tmp_path, dt.date(2026, 12, 4))
    write_bars(tmp_path, D7)
    write_bars(tmp_path, dt.date(2026, 12, 8))
    got = gm().load_finals(tmp_path, dt.date(2026, 12, 8))
    assert set(got) == {D7, dt.date(2026, 12, 8)}


def test_a_day_before_the_first_counted_day_reads_no_bars(tmp_path):
    write_bars(tmp_path, dt.date(2026, 12, 4))
    assert gm().load_finals(tmp_path, dt.date(2026, 12, 4)) == {}


def test_a_delayed_bar_was_read_as_real_time(tmp_path):
    """A 15-minute delayed vendor tier is another tier: never blended, never read (R15)."""
    write_bars(tmp_path, D7, delay=15.0)
    assert gm().load_finals(tmp_path, D7) == {}


def test_a_bar_never_served_final_was_read_as_final(tmp_path):
    write_bars(tmp_path, D7, final=False)
    assert gm().load_finals(tmp_path, D7) == {}


# ---------------------------------------------------------------------------- load_prior
def test_the_prior_sessions_are_the_gates_and_none_is_today_or_later(tmp_path):
    m = gm()
    days = []
    d = dt.date(2026, 12, 4)
    while len(days) < 22:
        if session_for(d) is not None:
            days.append(d)
        d -= dt.timedelta(days=1)
    for i, d in enumerate(days):
        write_bars(tmp_path, d, minutes=session_for(d).minutes, base=380.0 + i)
    write_bars(tmp_path, D7, minutes=60)
    o = session_for(D7).open
    prior = m.load_prior(tmp_path, D7, o)
    assert prior and all(s.session_open.astimezone(ET).date() < D7 for s in prior)
    assert [s.session_open for s in prior] == sorted(s.session_open for s in prior)


# ---------------------------------------------------------------------------- load_entry_rules
def test_the_entry_rules_are_those_of_long_term_entry_orders_on_the_webull_venue_only(tmp_path):
    conn = ledger(tmp_path)
    try:
        lt = {"strategy": "long_term", "long_term": {"rule": RULE}}
        add_order(conn, "lt-entry", lt)
        add_order(conn, "od-entry", {"strategy": "opening_drive", "long_term": {"rule": RULE}})
        add_order(conn, "lt-exit", {**lt, "exit": True})
        add_order(conn, "sim-entry", lt, venue="simulator")
        add_order(conn, "no-rule", {"strategy": "long_term", "long_term": {"cost": 1}})
        got = gm().load_entry_rules(conn, D7)
    finally:
        conn.close()
    assert set(got) == {"lt-entry"} and got["lt-entry"] == RULE


# ---------------------------------------------------------------------------- load_fills
def _fills_ledger(tmp_path):
    conn = ledger(tmp_path)
    lt = {"strategy": "long_term", "long_term": {"rule": RULE}}
    add_order(conn, "lt-entry", lt)
    add_order(conn, "lt-exit", {"exit": True, "reason": "long_term_stop"})
    add_order(conn, "od-entry", {"strategy": "opening_drive"})
    add_order(conn, "lt-est", lt)
    add_order(conn, "lt-next", lt)
    add_fill(conn, "lt-entry", qty=1, price=8.10, filled_at="2026-12-07T15:20:05+00:00")
    add_fill(conn, "lt-exit", qty=-1, price=7.00, filled_at="2026-12-07T16:30:00+00:00", touch=7.05)
    add_fill(conn, "od-entry", qty=1, price=3.00, filled_at="2026-12-07T15:21:00+00:00")
    add_fill(conn, "lt-est", qty=1, price=8.20, filled_at="2026-12-07T15:22:00+00:00", spread=0.30, spread_estimated=1)
    add_fill(conn, "lt-next", qty=1, price=8.30, filled_at="2026-12-08T15:20:00+00:00")
    return conn


def test_the_fills_are_the_long_term_lots_fills_of_the_day_only(tmp_path):
    """The line says ``long_term``: a fill of another strategy, of another day or of another venue is not in it."""
    conn = _fills_ledger(tmp_path)
    try:
        got = gm().load_fills(conn, D7)
    finally:
        conn.close()
    assert sorted(f["order_id"] for f in got) == ["lt-entry", "lt-est", "lt-exit"]
    by = {f["order_id"]: f for f in got}
    assert by["lt-entry"]["side"] == "BUY" and by["lt-exit"]["side"] == "SELL" and by["lt-exit"]["qty"] == 1


def test_an_estimated_spread_was_read_as_measured(tmp_path):
    conn = _fills_ledger(tmp_path)
    try:
        by = {f["order_id"]: f for f in gm().load_fills(conn, D7)}
    finally:
        conn.close()
    assert by["lt-est"]["spread_at_fill"] is None
    assert by["lt-entry"]["spread_at_fill"] == 0.20


def test_the_touch_provenance_travels_with_the_fill(tmp_path):
    conn = _fills_ledger(tmp_path)
    try:
        by = {f["order_id"]: f for f in gm().load_fills(conn, D7)}
    finally:
        conn.close()
    f = by["lt-entry"]
    assert f["touch_price"] == 8.10 and f["touch_gap_s"] == 1.0 and f["touch_source"] == "webull_chain"
