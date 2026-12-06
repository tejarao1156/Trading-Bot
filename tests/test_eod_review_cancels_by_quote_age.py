"""RD20-4, the review's reader (rule review of 20 Nov 2026, gap G18): 16 of 24 entry orders were cancelled on 20 Nov and
the order event carried no quote age, so "cancels against quote age" (L-C1's acceptance line) could not be read from
the ledger. G2's writer adds ``quote_age_s``, ``quote_stamp``, ``carried`` and ``book_tier`` to ``meta.long_term`` of an
entry order; this reader counts entry orders, fills and cancels by quote-age bucket and by band, and reads an older
order that has none of the keys as "unknown", never as zero or as fresh."""
from __future__ import annotations

import datetime as dt
import json

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, make_ledger, seed


def _order(conn, n: int, *, event: str, long_term: dict | None, strategy: str = "long_term", exit_: bool = False,
           day: dt.date = DAY, venue: str = "webull", seq: int = 0, with_meta: bool = True) -> None:
    at = dt.datetime.combine(day, dt.time(9, 40), tzinfo=ET) + dt.timedelta(minutes=n)
    meta: dict = {"strategy": strategy}
    if exit_:
        meta["exit"] = True
    if long_term is not None:
        meta["long_term"] = long_term
    payload = {"quantity": 1, "limit_price": 8.1, "meta": meta} if with_meta else {"quantity": 1, "limit_price": 8.1}
    conn.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key, "
        "venue) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (f"o{day}-{n}", seq, event, json.dumps(payload),
         (at + dt.timedelta(seconds=seq)).isoformat(), (at + dt.timedelta(seconds=seq)).astimezone(dt.UTC).isoformat(),
         f"k{day}-{n}-{event}-{seq}", venue))


def _keys(age: float | None, tier: str | None, carried: bool | None = False) -> dict:
    return {"direction": "put", "dte": 28, "quote_age_s": age, "quote_stamp": "2026-11-18T14:40:00+00:00",
            "carried": carried, "book_tier": tier}


def _lines(tmp_path, fill):
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))
    try:
        return er.cancel_lines(er.load_entry_orders(ro, DAY))
    finally:
        ro.close()


def test_the_review_could_not_read_cancels_by_quote_age(tmp_path):
    def fill(conn):
        n = 0
        for event, age, tier in (("filled", 12.0, "hot"), ("filled", 20.0, "warm"), ("cancelled", 25.0, "hot"),
                                 ("cancelled", 150.0, "warm"), ("cancelled", 200.0, "warm"), ("filled", 140.0, "warm"),
                                 ("cancelled", 400.0, "warm"), ("cancelled", 420.0, "warm"), ("cancelled", 310.0, "warm")):
            _order(conn, n, event=event, long_term=_keys(age, tier))
            n += 1
        _order(conn, n, event="cancelled", long_term=_keys(None, None, None))        # no age: unknown, not fresh
        _order(conn, n + 1, event="cancelled", long_term=None)                       # an older order: no key at all
        _order(conn, n + 2, event="filled", long_term=_keys(5.0, "hot"), exit_=True)   # an exit order: not an entry
        _order(conn, n + 3, event="filled", long_term=_keys(5.0, "hot"), strategy="opening_drive")
        _order(conn, n + 4, event="cancelled", long_term=_keys(5.0, "hot"), day=DAY - dt.timedelta(days=1))
        _order(conn, n + 5, event="cancelled", long_term=_keys(5.0, "hot"), venue="simulator")
    text = "\n".join(_lines(tmp_path, fill))
    assert "11 entry orders" in text and "3 filled" in text and "8 cancelled" in text, text
    assert "2.7 cancels a fill" in text, text
    assert "30 s or less: 3 orders, 2 filled, 1 cancelled" in text, text
    assert "31 to 120 s: 0 orders" in text, text
    assert "121 to 300 s: 3 orders, 1 filled, 2 cancelled" in text, text
    assert "over 300 s: 3 orders, 0 filled, 3 cancelled" in text, text
    assert "unknown: 2 orders, 0 filled, 2 cancelled" in text, text
    assert "hot: 2 orders, 1 filled, 1 cancelled" in text and "warm: 7 orders, 2 filled, 5 cancelled" in text, text
    assert "band unknown: 2 orders, 0 filled, 2 cancelled" in text, text
    assert "carried" in text


def test_an_older_ledger_with_no_quote_keys_read_unknown_not_zero(tmp_path):
    def fill(conn):
        for n, event in enumerate(("filled", "cancelled", "cancelled")):
            _order(conn, n, event=event, long_term=None)
    text = "\n".join(_lines(tmp_path, fill))
    assert "3 entry orders" in text and "1 filled" in text and "2 cancelled" in text, text
    assert "none of the 3 entry orders carries quote_age_s or book_tier" in text, text
    assert "unknown, not zero" in text and "30 s or less" not in text, text


def test_a_day_with_no_entry_order_said_so(tmp_path):
    text = "\n".join(_lines(tmp_path, lambda conn: None))
    assert "no long_term entry order" in text


def test_an_unreadable_order_table_said_unread(tmp_path):
    import sqlite3

    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: conn.execute("DROP TABLE order_events")))
    try:
        try:
            er.load_entry_orders(ro, DAY)
        except sqlite3.Error:
            raised = True
        else:
            raised = False
    finally:
        ro.close()
    assert raised, "the reader must raise sqlite3.Error so build_review can name the source"
    assert "could not be read" in "\n".join(er.cancel_lines(None))


def test_a_nonsense_age_was_a_bucket(tmp_path):
    def fill(conn):
        for n, age in enumerate((-5.0, float("nan"), "soon", True, 10.0)):
            _order(conn, n, event="cancelled", long_term=_keys(age, "warm"))
    text = "\n".join(_lines(tmp_path, fill))
    assert "30 s or less: 1 order, 0 filled, 1 cancelled" in text, text
    assert "unknown: 4 orders, 0 filled, 4 cancelled" in text, text


def test_the_report_carried_the_cancel_table(tmp_path):
    def fill(conn):
        _order(conn, 0, event="cancelled", long_term=_keys(25.0, "hot"))
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()
    text = er.render_markdown(review)
    assert "Entry orders (long_term)" in text and "1 entry order" in text


def test_every_quote_age_bucket_edge_is_where_the_rules_put_it():
    """30 s (the exits' bound on a bid they sell off), 120 s (two cycles), 300 s (R9): each edge belongs to the lower
    bucket, and a value just past it to the next. A 60 s edge or a 45 s age in the first bucket passed before (review
    finding V6)."""
    cases = [(0.0, "30 s or less"), (30.0, "30 s or less"), (30.01, "31 to 120 s"), (45.0, "31 to 120 s"),
             (60.0, "31 to 120 s"), (120.0, "31 to 120 s"), (120.01, "121 to 300 s"), (300.0, "121 to 300 s"),
             (300.01, "over 300 s"), (5000, "over 300 s"), (-0.01, "unknown"), (None, "unknown"), ("30", "unknown")]
    for age, label in cases:
        assert er._age_bucket(age) == label, (age, label)
    assert [bound for bound, _ in er.QUOTE_AGE_BUCKETS[:3]] == [30.0, 120.0, 300.0]


def test_one_order_with_two_events_counted_as_two_orders(tmp_path):
    """The reader counted ``order_events`` rows. An order that is written more than once (a partial fill, then the
    fill; an acceptance, then the fill) is one order, and its end is its LAST event (review finding V10: today only the
    terminal event carries meta, so the count was right by accident)."""
    def fill(conn):
        _order(conn, 0, event="partially_filled", long_term=_keys(12.0, "hot"), seq=0)
        _order(conn, 0, event="filled", long_term=_keys(12.0, "hot"), seq=1)                       # both carry meta
        _order(conn, 1, event="accepted", long_term=_keys(150.0, "warm"), seq=0)
        _order(conn, 1, event="filled", long_term=None, seq=1, with_meta=False)                    # the end has no meta
        _order(conn, 2, event="cancel_requested", long_term=_keys(400.0, "warm"), seq=0)
        _order(conn, 2, event="cancelled", long_term=_keys(400.0, "warm"), seq=1)
        _order(conn, 3, event="filled", long_term=_keys(5.0, "hot"), seq=0)                        # a plain one-event order
    orders = _lines_orders(tmp_path, fill)
    assert len(orders) == 4, [(o["order_id"], o["event"]) for o in orders]
    ends = {o["order_id"].rsplit("-", 1)[-1]: o["event"] for o in orders}
    assert ends == {"0": "filled", "1": "filled", "2": "cancelled", "3": "filled"}
    text = "\n".join(er.cancel_lines(orders))
    assert "4 entry orders, 3 filled, 1 cancelled" in text, text
    # the keys come from the event that carried them
    by_id = {o["order_id"].rsplit("-", 1)[-1]: o for o in orders}
    assert by_id["1"]["quote_age_s"] == 150.0 and by_id["1"]["book_tier"] == "warm"


def test_an_expired_entry_order_was_neither_filled_nor_cancelled(tmp_path):
    """RD20-4, the reader (verifier note 3 of G3): ``_ENTRY_CANCELLED`` held only ``cancelled``, so an entry order the
    venue let expire counted as neither filled nor cancelled: it sat in the total and in no column. An order that
    ended ``expired`` was never filled and its resting offer is gone, so it is a cancel in the header line, in its
    quote-age bucket and in its band. The sets come from the reader, so a state added there is checked here too."""
    assert "expired" in er._ENTRY_CANCELLED and "cancelled" in er._ENTRY_CANCELLED
    assert not er._ENTRY_CANCELLED & er._ENTRY_FILLED, "one end state cannot be a fill and a cancel"

    def fill(conn):
        _order(conn, 0, event="filled", long_term=_keys(12.0, "hot"))
        _order(conn, 1, event="expired", long_term=_keys(25.0, "hot"))
        _order(conn, 2, event="expired", long_term=_keys(200.0, "warm"))
        _order(conn, 3, event="cancelled", long_term=_keys(200.0, "warm"))
    text = "\n".join(_lines(tmp_path, fill))
    assert "4 entry orders, 1 filled, 3 cancelled, 0 rejected" in text, text
    assert "3.0 cancels a fill" in text, text
    assert "30 s or less: 2 orders, 1 filled, 1 cancelled" in text, text
    assert "121 to 300 s: 2 orders, 0 filled, 2 cancelled" in text, text
    assert "hot: 2 orders, 1 filled, 1 cancelled" in text and "warm: 2 orders, 0 filled, 2 cancelled" in text, text


def _lines_orders(tmp_path, fill):
    ro = er.open_readonly(seed(make_ledger(tmp_path / "events.sqlite3"), fill))
    try:
        return er.load_entry_orders(ro, DAY)
    finally:
        ro.close()
