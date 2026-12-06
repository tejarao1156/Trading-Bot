"""GA-C17 (gap audit of 19 Nov 2026): the exit spread was 1.8 times the entry spread ($0.386 against $0.214, n=21 each;
1.35 times without the three open-gap exits the same-day rule removes) and nothing reported it each night. The review
prints the mean spread at the fill of the Webull buys and sells for the day and through the day (``fill.spread_at_fill``,
dollars a share; an estimated spread is left out), with the half-spread a round trip pays. Report only: a passive order,
the one way to pay less, is a dead family (``passive_limit_orders``) and nothing here proposes it."""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, make_ledger, seed


def _fill(conn, n: int, *, qty: int, spread: float | None, day: dt.date = DAY, venue: str | None = "webull",
          estimated: int | None = None) -> None:
    at = dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET) + dt.timedelta(minutes=n)
    conn.execute("INSERT OR IGNORE INTO option_contract (occ_symbol, underlying, expiry, strike, right, root_symbol, "
                 "first_seen, last_seen) VALUES ('TSLA261218P00300000', 'TSLA', '2026-12-18', 300, 'P', 'TSLA', ?, ?)",
                 (at.astimezone(dt.UTC).isoformat(), at.astimezone(dt.UTC).isoformat()))
    cid = conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = 'TSLA261218P00300000'").fetchone()[0]
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, spread_at_fill, filled_at, idempotency_key, venue, "
        "spread_estimated) VALUES (?, ?, ?, 5.0, 0.06, ?, ?, ?, ?, ?)",
        (f"o{day}-{n}", cid, qty, spread, at.astimezone(dt.UTC).isoformat(), f"k{day}-{n}", venue, estimated))


def _spread(ro, order_ids=None) -> list[str]:
    return er.spread_lines(er.load_fill_spreads(ro, DAY), DAY, order_ids)


def _lines(tmp_path, fill, name: str = "t"):
    ro = er.open_readonly(seed(make_ledger(tmp_path / f"{name}.sqlite3"), fill))
    try:
        return _spread(ro)
    finally:
        ro.close()


def test_the_review_did_not_report_exit_against_entry_spread(tmp_path):
    def fill(conn):
        for n, (qty, spread) in enumerate(((1, 0.20), (-1, 0.40), (1, 0.30), (-1, 0.60))):  # today: 0.25 | 0.50
            _fill(conn, n, qty=qty, spread=spread)
        _fill(conn, 10, qty=1, spread=0.10, day=DAY - dt.timedelta(days=1))      # an earlier day: entry only
        _fill(conn, 11, qty=-1, spread=0.20, day=DAY - dt.timedelta(days=1))
        _fill(conn, 12, qty=1, spread=0.90, estimated=1)                          # an estimated spread: left out
        _fill(conn, 13, qty=-1, spread=None)                                      # no spread: left out, not zero
        _fill(conn, 14, qty=-1, spread=0.99, venue="simulator")                   # not the paper venue
    text = "\n".join(_lines(tmp_path, fill))
    assert "entry mean $0.25 (n=2), exit mean $0.50 (n=2), exit 2.0 times entry" in text, text
    assert "Through Wed 18 Nov" in text, text
    assert "entry mean $0.20 (n=3), exit mean $0.40 (n=3), exit 2.0 times entry" in text, text   # 0.20 0.30 0.10 | 0.40 0.60 0.20
    assert "half of each side" in text and "$37.50 a round trip" in text, text      # (0.25 + 0.50) / 2 * 100
    assert "2 estimated or missing spread(s) left out" in text, text
    assert "report only" in text.lower(), text


def test_a_day_with_no_fill_said_so_and_a_zero_entry_spread_gave_no_ratio(tmp_path):
    text = "\n".join(_lines(tmp_path, lambda conn: None, "empty"))
    assert "no Webull fill with a spread" in text

    def fill(conn):
        _fill(conn, 0, qty=1, spread=0.0)
        _fill(conn, 1, qty=-1, spread=0.3)
    zero = "\n".join(_lines(tmp_path, fill, "zero"))
    assert "no ratio" in zero or "ratio not shown" in zero, zero


def test_the_report_carried_the_fill_spread_line(tmp_path):
    def fill(conn):
        _fill(conn, 0, qty=1, spread=0.2)
        _fill(conn, 1, qty=-1, spread=0.4)
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()
    assert "Fill spreads" in er.render_markdown(review)


def test_a_spread_of_another_strategys_fill_counted_in_the_long_term_figure(tmp_path):
    def fill(conn):
        _fill(conn, 0, qty=1, spread=0.20)          # order o<day>-0: a long_term lot's entry
        _fill(conn, 1, qty=-1, spread=0.40)         # order o<day>-1: its exit
        _fill(conn, 2, qty=1, spread=0.02)          # another strategy's cheap entry
        _fill(conn, 3, qty=-1, spread=0.04)
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))
    try:
        mine = {f"o{DAY}-0", f"o{DAY}-1"}
        restricted = "\n".join(_spread(ro, mine))
        every = "\n".join(_spread(ro))
    finally:
        ro.close()
    assert "the paper long_term lots' fills" in restricted and "entry mean $0.20 (n=1), exit mean $0.40 (n=1)" in restricted
    assert "every Webull paper fill" in every and "entry mean $0.11 (n=2), exit mean $0.22 (n=2)" in every


def test_the_long_term_order_ids_came_from_the_round_trips():
    from tbot.storage.roundtrips import RoundTrip

    def trip(strategy, venue, entry, exit_):
        return RoundTrip(occ_symbol="X", quantity=1, entry_price=1.0, exit_price=1.0, entry_fees=0.0, exit_fees=0.0,
                         opened_at=dt.datetime(2026, 11, 18, 10, 0, tzinfo=ET),
                         closed_at=dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET), why_bought={"strategy": strategy},
                         why_sold={}, entry_venue=venue, exit_venue=venue, entry_order_id=entry, exit_order_id=exit_)
    ids = er.long_term_order_ids([trip("long_term", "webull", "e1", "x1"), trip("opening_drive", "webull", "e2", "x2"),
                                  trip("long_term", "simulator", "e3", "x3"), trip("long_term", "webull", "e4", None)])
    assert ids == {"e1", "x1", "e4"}
    assert er.long_term_order_ids(None) is None
