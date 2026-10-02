"""The replay script's loader, run on a book and a ledger built here (EA-1).

``test_exit_arms_replay_fixture.py`` replays a FROZEN fixture, so it never reaches
``load_recorded_lots``: the cycle clock (ingest time minus 6 s), the live-snapshot
filter and the tier filter could all be wrong and every fixture number would still
reproduce. These tests write a small recorded Webull book (parquet) and a ledger
(sqlite) into ``tmp_path`` and read them back through the script's own loader.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_rejection
from tests.test_option_book_replay import OCC, OPEN, SESSION, _row, _write

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_exit_arms.py"

ENTRY = OPEN + dt.timedelta(minutes=5)                 # 13:35:00 UTC
REAL_DECIDED = OPEN + dt.timedelta(minutes=10, seconds=20)
REAL_EXIT = OPEN + dt.timedelta(minutes=10, seconds=30)
INGEST_LAG = dt.timedelta(seconds=8)


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("replay_exit_arms_loader_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.modules.pop(spec.name, None)


def _snap(at_min: float, bid: float, *, spot: float, source="webull_chain",
          lag: dt.timedelta = INGEST_LAG, occ: str = OCC) -> dict:
    """A recorded row whose snapshot_ts is ``at_min`` after the open and whose
    ingest_ts is ``lag`` later (``_row`` stamps them equal)."""
    row = _row(true_at=OPEN + dt.timedelta(minutes=at_min), bid=bid, ask=round(bid + 0.02, 2),
               occ=occ, source=source, spot=spot, age_s=0.0, quote_age_s=3.0)
    row["ingest_ts"] = row["snapshot_ts"] + lag
    return row


def _book(tmp_path, *, near_the_decision: bool = False, ingested_at_s: tuple = (),
          late_by_s: tuple = ()):
    """The recorded book. ``near_the_decision`` adds one snapshot taken at 10m10s and
    ingested at 10m19s: after the 10m18s that is twelve seconds before the fill, and
    before the exit order's first event at 10m20s. ``ingested_at_s`` adds one snapshot
    for each number of seconds after the open at which it is INGESTED (taken 8 s
    earlier), each at its own bid: 0.931, 0.932, ... in the order given."""
    rows = [
        _snap(-10, 0.99, spot=369.0),               # 13:20 - before the spot window
        _snap(3, 0.99, spot=370.0),                 # 13:33 - before the fill, inside the window
        _snap(6, 0.98, spot=371.0),                 # the observations after the fill
        _snap(7, 0.97, spot=372.0),
        _snap(8, 0.95, spot=373.0),
        _snap(9, 0.93, spot=374.0),
        # snapshot 10:15, ingested 10:23: the first cycle AFTER the exit order's first
        # event (10:20) and BEFORE the fill (10:30). The real exit was priced here.
        _snap(10.25, 0.92, spot=374.5),
        _snap(11, 0.90, spot=375.0),
        _snap(12, 0.88, spot=376.0),
        # a late refetch of a past snapshot: ingested five minutes after its stamp
        _snap(8.5, 0.01, spot=999.0, lag=dt.timedelta(minutes=5)),
        # a different tier at an in-between instant: another book, never merged in
        _snap(7.5, 0.50, spot=998.0, source="cboe_delayed"),
    ]
    if near_the_decision:
        rows.append(_snap(610 / 60, 0.925, spot=374.2, lag=dt.timedelta(seconds=9)))
    for n, lag_s in enumerate(late_by_s):
        # taken 8m05s, 8m10s... after the open, ingested ``lag_s`` seconds later, each at
        # its own bid 0.811, 0.812...: refetches of a past snapshot, never observations
        rows.append(_snap(8 + 5 * (n + 1) / 60, round(0.811 + 0.001 * n, 3), spot=997.0,
                          lag=dt.timedelta(seconds=lag_s)))
    for n, ingest_s in enumerate(ingested_at_s):
        rows.append(_snap((ingest_s - INGEST_LAG.total_seconds()) / 60, round(0.931 + 0.001 * n, 3),
                          spot=374.3 + 0.01 * n))
    _write(tmp_path, rows)
    return tmp_path


def _ledger(tmp_path, *, later_buy: bool = False, events: bool = True, sell_events=None,
            buy_qty: int = 1, buy_fee: float = 0.05, sell_fee: float = 0.07,
            extra_fills: tuple = ()):
    """One Webull round trip (buy 1.00, sell 0.90), a simulator buy that must be left
    out and, with ``later_buy``, a second Webull buy at 1.20 half a minute after the
    first that the sell must NOT be paired with (FIFO)."""
    path = tmp_path / "ledger.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (?, 'TSLA', '2026-09-21', 375.0, 'C', "
        "'TSLA', ?, ?)", (OCC, ENTRY.isoformat(), ENTRY.isoformat()))
    cid = conn.execute("SELECT contract_id FROM option_contract").fetchone()[0]
    for n, (order, qty, price, fees, at, venue) in enumerate([
            ("o-buy", buy_qty, 1.00, buy_fee, ENTRY, "webull"),
            ("o-sell", -buy_qty, 0.90, sell_fee, REAL_EXIT, "webull"),
            ("o-sim", 1, 5.00, 0.00, ENTRY, "simulator")]
            + ([("o-buy2", 1, 1.20, 0.05, ENTRY + dt.timedelta(seconds=30), "webull")]
               if later_buy else []) + list(extra_fills)):
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (order, cid, qty, price, fees, at.isoformat(), f"k{n}", venue))
    # the exit order's FIRST event is the decision (10:20); the fill it ends in is 10:30
    if sell_events is not None:
        for seq, (event_type, payload, at) in enumerate(sell_events, start=1):
            conn.execute(
                "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
                "recorded_at, idempotency_key, venue) VALUES ('o-sell', ?, ?, ?, ?, ?, ?, "
                "'webull')", (seq, event_type, payload, at.isoformat(), at.isoformat(), f"sev{seq}"))
    elif events:
        conn.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
            "recorded_at, idempotency_key, venue) VALUES ('o-sell', 1, 'submitted', '{}', ?, "
            "?, 'ev0', 'webull')", (REAL_DECIDED.isoformat(), REAL_DECIDED.isoformat()))
        conn.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
            "recorded_at, idempotency_key, venue) VALUES ('o-sell', 2, 'filled', ?, ?, ?, "
            "'ev1', 'webull')",
            (json.dumps({"meta": {"exit": True, "reason": "stop"}}),
             REAL_EXIT.isoformat(), REAL_EXIT.isoformat()))
    for i in range(3):
        record_rejection(conn, as_of=OPEN + dt.timedelta(minutes=60 + i), rule_code="NO_CANDIDATE",
                         detail=f"EXIT NOT SENT: {OCC} held back #{i}")
    conn.close()
    return path


@pytest.fixture()
def loaded(script, tmp_path):
    book = _book(tmp_path / "pq")
    ledger = _ledger(tmp_path)
    return script.load_recorded_lots(book, ledger, since=SESSION.isoformat())


def test_the_loader_put_the_cycle_clock_at_the_snapshot_ingest_time(loaded, script):
    """The decision cycle's clock is the snapshot's ingest time minus 6 s (E5, measured
    on the 11 real exit orders). Taking the ingest time itself, or the snapshot stamp,
    moves every observation off the cycle it belongs to."""
    lots, _ = loaded
    assert len(lots) == 1
    lot = lots[0]
    ingest = [OPEN + dt.timedelta(minutes=m) + INGEST_LAG for m in (6, 7, 8, 9, 10.25, 11, 12)]
    assert script.CLOCK_LEAD_S == 6.0
    assert [at for at, *_ in lot.obs] == [t - dt.timedelta(seconds=6) for t in ingest]


def test_the_loader_kept_a_late_refetch_and_another_tier_in_the_book(loaded):
    """Only live webull_chain snapshots are observations: a past snapshot refetched five
    minutes late and a cboe_delayed row are other books, never merged in."""
    lots, _ = loaded
    bids = [b for _at, b, _a, _age in lots[0].obs]
    assert bids == [0.98, 0.97, 0.95, 0.93, 0.92, 0.90, 0.88]
    assert all(px < 900 for _at, px in lots[0].spot)


def test_the_loader_took_the_underlying_from_outside_the_fill_window(loaded):
    """The underlying history starts 600 s before the fill and not before."""
    lots, _ = loaded
    spots = [px for _at, px in lots[0].spot]
    assert spots == [370.0, 371.0, 372.0, 373.0, 374.0, 374.5, 375.0, 376.0]


def test_the_loader_paired_a_buy_with_the_wrong_sell_or_venue(loaded):
    """One Webull round trip: the simulator buy is left out (so exactly one lot), the
    sell is paired to the Webull buy, the net is the ledger's (price difference less
    both fees), and the real exit's DECISION is the first observation ingested after
    the exit order's FIRST event (10:20), which is the 10:23 ingest of the 10:15
    snapshot at 0.92, not the snapshot after the fill (10:30) at 0.90."""
    lots, degraded = loaded
    assert len(lots) == 1                              # the simulator's 5.00 buy is no lot
    lot = lots[0]
    assert lot.venue == "webull" and lot.entry_price == 1.00 and lot.exit_price == 0.90
    assert lot.exit_reason == "stop"
    assert lot.ledger_net == pytest.approx(-10.12)
    assert lot.obs[lot.actual_idx][1] == 0.92          # the 10:15 snapshot, not the 11:00 one
    assert lot.actual_idx == 4
    assert lot.entry_at.tzinfo is not None and lot.exit_at.tzinfo is not None
    assert len(degraded) == 1 and all(t.tzinfo for t in degraded[0])


def test_the_loader_paired_a_sell_with_the_newest_buy_not_the_oldest(script, tmp_path):
    """FIFO: with two Webull buys open the sell closes the OLDER one (entry 1.00) and the
    newer (1.20) stays open. Pairing the newest first would price the round trip, and
    the arm replay with it, on the wrong entry."""
    book = _book(tmp_path / "pq")
    ledger = _ledger(tmp_path, later_buy=True)
    lots, _ = script.load_recorded_lots(book, ledger, since=SESSION.isoformat())
    assert [lot.entry_price for lot in lots] == [1.00, 1.20]
    closed, still_open = lots
    assert closed.exit_price == 0.90 and closed.ledger_net == pytest.approx(-10.12)
    assert still_open.exit_price is None and still_open.ledger_net is None


def test_the_loaded_lots_replayed_through_the_arms_as_the_fixture_ones_do(loaded, script):
    lots, degraded = loaded
    res = script.run(lots, degraded)
    assert res.lots == 1 and res.ledger_net == pytest.approx(-10.12)
    assert res.obs_rows_to_actual_exit == 5


def test_the_loader_dated_a_real_exit_decision_from_the_fill_when_the_order_had_events(script, tmp_path):
    """With the order's events recorded, the decision is the first observation ingested
    after the FIRST event (10m20s). A snapshot ingested at 10m19s -- after the fill
    minus twelve seconds (10m18s), before the first event -- is not it: dating every
    decision 'fill minus 12 s' would pick it and price the real exit on a book the
    order had not yet been sent against."""
    book = _book(tmp_path / "pq", near_the_decision=True)
    lots, _ = script.load_recorded_lots(book, _ledger(tmp_path), since=SESSION.isoformat())
    lot = lots[0]
    assert [b for _at, b, _a, _age in lot.obs][4:6] == [0.925, 0.92]
    assert lot.obs[lot.actual_idx][1] == 0.92 and lot.actual_idx == 5


def test_the_loader_had_no_fallback_for_an_exit_order_with_no_recorded_events(script, tmp_path):
    """With no order event at all the decision falls back to twelve seconds before the
    fill (10m18s): the 10m19s ingest is then the first observation after it."""
    book = _book(tmp_path / "pq", near_the_decision=True)
    ledger = _ledger(tmp_path, events=False)
    lots, _ = script.load_recorded_lots(book, ledger, since=SESSION.isoformat())
    lot = lots[0]
    assert lot.obs[lot.actual_idx][1] == 0.925 and lot.actual_idx == 4


def _exit_reasons(script, tmp_path, sell_events):
    """What the loader records as the sell's exit reason, and which snapshot it dated the
    decision from, for an exit order carrying exactly ``sell_events``."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    book = _book(tmp_path / "pq", near_the_decision=True)
    ledger = _ledger(tmp_path, sell_events=sell_events)
    lots, _ = script.load_recorded_lots(book, ledger, since=SESSION.isoformat())
    return lots[0].exit_reason, lots[0].obs[lots[0].actual_idx][1]


def _meta(**kw):
    return json.dumps({"meta": kw})


def test_the_loader_took_an_exit_reason_from_an_event_that_was_not_the_exit_fill(script, tmp_path):
    """The reason is the one the exit order's FILL event carries (``filled`` or
    ``partially_filled``, with ``meta.exit`` set). A ``submitted`` event that says it is
    an exit, a fill that says it is not, and a payload with no meta all leave the reason
    unknown -- ``None``, never the neighbouring event's."""
    at = REAL_DECIDED
    later = REAL_EXIT
    cases = {
        "a submitted event is not the fill": ([("submitted", _meta(exit=True, reason="early"), at)], None),
        "a fill that is not an exit": ([("submitted", "{}", at), ("filled", _meta(exit=False, reason="no"), later)], None),
        "a fill with no exit flag": ([("submitted", "{}", at), ("filled", _meta(reason="no"), later)], None),
        "a fill with no meta": ([("submitted", "{}", at), ("filled", "{}", later)], None),
        "a fill with a null meta": ([("submitted", "{}", at), ("filled", '{"meta": null}', later)], None),
        "a fill with no payload": ([("submitted", "{}", at), ("filled", "", later)], None),
        "a partial exit fill counts": ([("submitted", "{}", at),
                                        ("partially_filled", _meta(exit=True, reason="partial"), later)],
                                       "partial"),
        "the exit fill wins over a submitted event": ([("submitted", _meta(exit=True, reason="early"), at),
                                                      ("filled", _meta(exit=True, reason="stop"), later)],
                                                      "stop"),
        "a later non-exit event does not erase it": ([("submitted", "{}", at),
                                                     ("filled", _meta(exit=True, reason="stop"), later),
                                                     ("filled", _meta(exit=False, reason="no"),
                                                      later + dt.timedelta(seconds=1))], "stop"),
    }
    for label, (events, expected) in cases.items():
        reason, _bid = _exit_reasons(script, tmp_path / label.replace(" ", "_"), events)
        assert reason == expected, label


def test_the_loader_lost_the_decision_time_of_an_order_with_an_unreadable_payload(script, tmp_path):
    """The decision is the order's FIRST event whatever its payload says: a payload that
    is not JSON, or JSON that is not an object, still dates the decision (10m20s, so the
    0.92 snapshot) and only costs the reason."""
    for n, junk in enumerate(("{not json", "[1, 2]", '"text"')):
        reason, bid = _exit_reasons(script, tmp_path / f"j{n}", [("submitted", junk, REAL_DECIDED),
                                                                 ("filled", junk, REAL_EXIT)])
        assert reason is None and bid == 0.92, junk


def test_the_loader_dated_a_decision_at_the_instant_of_an_ingest_to_the_cycle_before_it(script, tmp_path):
    """'The first observation ingested AFTER the decision': a snapshot ingested at the
    very instant of the decision belongs to the cycle that was already running, so the
    decision is priced on the next one. Events at 10m20s; ingests at 10m19.5s, exactly
    10m20s and 10m20.5s; the pick is 10m20.5s (bid 0.933)."""
    book = _book(tmp_path / "pq", ingested_at_s=(619.5, 620.0, 620.5))
    lots, _ = script.load_recorded_lots(book, _ledger(tmp_path), since=SESSION.isoformat())
    lot = lots[0]
    assert [b for _at, b, _a, _age in lot.obs][4:8] == [0.931, 0.932, 0.933, 0.92]
    assert lot.obs[lot.actual_idx][1] == 0.933


def test_the_loader_fell_back_to_the_wrong_number_of_seconds_before_the_fill(script, tmp_path):
    """No order events: the decision is 12 s before the fill (10m18s) and the pick is the
    first ingest strictly after it. Ingests at 10m17.5s (a 13 s or 30 s fallback would
    pick it), exactly 10m18s (a decision that includes its own instant would) and
    10m18.5s, the right pick; an 11 s fallback skips all three for the 10m23s snapshot."""
    book = _book(tmp_path / "pq", ingested_at_s=(617.5, 618.0, 618.5))
    lots, _ = script.load_recorded_lots(book, _ledger(tmp_path, events=False),
                                        since=SESSION.isoformat())
    lot = lots[0]
    assert [b for _at, b, _a, _age in lot.obs][4:8] == [0.931, 0.932, 0.933, 0.92]
    assert lot.obs[lot.actual_idx][1] == 0.933

def test_the_loader_admitted_a_refetch_ingested_a_minute_or_more_late(script, tmp_path):
    """LIVE means ingested within a minute of the snapshot's own time. A refetch 75 s
    late and one exactly 60 s late are both kept out (the limit is exclusive); 59 s late
    is live. Each has its own bid, so the observations say which were admitted."""
    book = _book(tmp_path / "pq", late_by_s=(75, 60, 59))
    lots, _ = script.load_recorded_lots(book, _ledger(tmp_path), since=SESSION.isoformat())
    bids = [b for _at, b, _a, _age in lots[0].obs]
    assert 0.811 not in bids and 0.812 not in bids
    assert 0.813 in bids and len(bids) == 8


def test_the_loader_kept_the_snapshot_ingested_in_the_instant_of_the_fill(script, tmp_path):
    """Observations are the cycles AFTER the fill: a snapshot ingested at the very instant
    of the fill (300 s after the open) was already in the book the order filled against,
    and is not one of them."""
    book = _book(tmp_path / "pq", ingested_at_s=(300.0,))
    lots, _ = script.load_recorded_lots(book, _ledger(tmp_path), since=SESSION.isoformat())
    bids = [b for _at, b, _a, _age in lots[0].obs]
    assert 0.931 not in bids and bids[0] == 0.98 and len(bids) == 7


def test_the_loader_dropped_the_underlying_print_at_the_edge_of_the_window(script, tmp_path):
    """The underlying history starts 600 s before the fill and INCLUDES that instant: a
    print whose cycle clock is exactly fill minus 600 s is the first one kept."""
    book = _book(tmp_path / "pq", ingested_at_s=(-294.0,))
    lots, _ = script.load_recorded_lots(book, _ledger(tmp_path), since=SESSION.isoformat())
    first_at, first_px = lots[0].spot[0]
    assert first_at == ENTRY - dt.timedelta(seconds=600) and first_px == pytest.approx(374.3)


def test_the_loader_described_a_lot_by_the_wrong_identity(loaded):
    """The lot id is day, Eastern fill time and the contract less its root; the right is
    read from the OCC symbol (call here); a ledger fill of one contract is one lot of
    one contract."""
    lots, _ = loaded
    lot = lots[0]
    assert lot.lot_id == f"{SESSION.isoformat()}-0935-{OCC[4:]}"
    assert lot.right == "C" and lot.qty == 1 and lot.occ == OCC
    assert lot.market_day == SESSION


def test_the_loader_read_the_since_date_the_wrong_way_round(script, tmp_path):
    """Fills on days before ``since`` are left out; a fill on ``since`` itself is kept."""
    book = _book(tmp_path / "pq")
    ledger = _ledger(tmp_path)
    day = SESSION
    kept, _ = script.load_recorded_lots(book, ledger, since=(day - dt.timedelta(days=1)).isoformat())
    on, _ = script.load_recorded_lots(book, ledger, since=day.isoformat())
    after, _ = script.load_recorded_lots(book, ledger, since=(day + dt.timedelta(days=1)).isoformat())
    assert (len(kept), len(on), len(after)) == (1, 1, 0)


def test_the_loader_paired_two_buys_of_one_instant_by_order_name_not_by_fill(script, tmp_path):
    """Two Webull buys with the same fill time: the sell closes the one that was FILLED
    first (lower fill id: 1.00), whatever the order ids sort like ("o-a" sorts before
    "o-buy"). Sorting by order id would close the 1.20 buy."""
    ledger = _ledger(tmp_path, extra_fills=(("o-a", 1, 1.20, 0.05, ENTRY, "webull"),))
    lots, _ = script.load_recorded_lots(_book(tmp_path / "pq"), ledger, since=SESSION.isoformat())
    assert [(lot.entry_price, lot.exit_price) for lot in lots] == [(1.00, 0.90), (1.20, None)]


def test_the_loader_charged_a_two_contract_fill_the_whole_fee_per_contract(script, tmp_path):
    """A fill of 2 contracts is two lots, each carrying half of the fill's fees on the way
    in and half on the way out: 2 x $0.05 and 2 x $0.07 are 2 x -$10.12 in all, never
    -$10.12 less $0.10 more fee per lot."""
    ledger = _ledger(tmp_path, buy_qty=2, buy_fee=0.10, sell_fee=0.14)
    lots, _ = script.load_recorded_lots(_book(tmp_path / "pq"), ledger, since=SESSION.isoformat())
    assert [lot.qty for lot in lots] == [1, 1]
    assert [lot.ledger_net for lot in lots] == [pytest.approx(-10.12)] * 2


def test_the_loader_rounded_a_lot_net_to_something_other_than_the_cent(script, tmp_path):
    """The ledger net is to the cent: $0.056 + $0.07 of fees on a -$10.00 price move is
    -$10.126, which is -$10.13."""
    ledger = _ledger(tmp_path, buy_fee=0.056)
    lots, _ = script.load_recorded_lots(_book(tmp_path / "pq"), ledger, since=SESSION.isoformat())
    assert lots[0].ledger_net == -10.13


def test_the_loader_did_not_say_how_many_lots_it_left_out(script, tmp_path, capsys):
    """A lot with no recorded book that day, and a lot filled after the last snapshot,
    are each left out and COUNTED on stderr, not silently dropped and not estimated.
    One of each, in separate runs, says '[1 lot(s)'; both together say 2."""
    book = _book(tmp_path / "pq")
    no_book_day = ("o-day", 1, 1.30, 0.05, OPEN + dt.timedelta(days=1), "webull")
    after_close = ("o-late", 1, 1.40, 0.05, OPEN + dt.timedelta(minutes=30), "webull")
    cases = (((), None), ((no_book_day,), 1), ((after_close,), 1), ((no_book_day, after_close), 2))
    for n, (fills, expected) in enumerate(cases):
        tmp = tmp_path / f"l{n}"
        tmp.mkdir()
        lots, _ = script.load_recorded_lots(book, _ledger(tmp, extra_fills=fills),
                                            since=SESSION.isoformat())
        err = capsys.readouterr().err
        assert len(lots) == 1
        if expected is None:
            assert "left out" not in err
        else:
            assert f"[{expected} lot(s) have no recorded webull_chain book" in err, err


def test_the_loader_priced_a_real_exit_decision_at_the_wrong_row(script, tmp_path):
    """With the decision after the last recorded snapshot, the real exit is priced on the
    LAST observation and its next-row price is unknown (``None``, so the run reports the
    S1 total as unknown, never a partial sum). With the decision in the middle, S0 is
    that row's bid and S1 is the next row's."""
    book = _book(tmp_path / "pq")
    late = [("submitted", "{}", OPEN + dt.timedelta(seconds=800)),
            ("filled", _meta(exit=True, reason="stop"), OPEN + dt.timedelta(seconds=810))]
    lots, degraded = script.load_recorded_lots(book, _ledger(tmp_path, sell_events=late),
                                               since=SESSION.isoformat())
    lot = lots[0]
    assert lot.actual_idx == len(lot.obs) - 1 == 6 and lot.obs[6][1] == 0.88
    last = script.replayed_actual(lot)
    assert last.bid_at_signal == 0.88 and last.would_exit_price is None
    assert last.net_at_next is None
    assert script.run(lots, degraded).actual_s1 is None
    second_to_last = [("submitted", "{}", OPEN + dt.timedelta(seconds=650)),
                      ("filled", _meta(exit=True, reason="stop"), OPEN + dt.timedelta(seconds=660))]
    pen_dir = tmp_path / "pen"
    pen_dir.mkdir()
    pen, _ = script.load_recorded_lots(book, _ledger(pen_dir, sell_events=second_to_last),
                                       since=SESSION.isoformat())
    assert pen[0].actual_idx == len(pen[0].obs) - 2 == 5
    v = script.replayed_actual(pen[0])                  # the next row is the last one: priced
    assert (v.bid_at_signal, v.would_exit_price) == (0.90, 0.88)
    mid_dir = tmp_path / "mid"
    mid_dir.mkdir()
    mid, mid_deg = script.load_recorded_lots(book, _ledger(mid_dir), since=SESSION.isoformat())
    v = script.replayed_actual(mid[0])
    assert (v.bid_at_signal, v.would_exit_price) == (0.92, 0.90)
    assert script.run(mid, mid_deg).actual_s1 == pytest.approx((0.90 - 1.00) * 100 - 0.12)


def test_the_script_wrote_the_wrong_fixture_or_looked_up_config_it_was_given(script, tmp_path, monkeypatch):
    """``--write-fixture`` writes the CLOSED round trips only and says how many open lots it
    left out; it exits 0. A run that names both paths reads no configuration; one that names
    one path takes only the other from configuration, never the other way round."""
    import tbot.config

    book = _book(tmp_path / "pq")
    # one closed lot, two still open (so 'open' and 'closed' cannot be swapped unseen)
    ledger = _ledger(tmp_path, later_buy=True, extra_fills=(
        ("o-buy3", 1, 1.30, 0.05, ENTRY + dt.timedelta(seconds=60), "webull"),))
    out = tmp_path / "fixture.json"

    def boom(*_a, **_k):
        raise AssertionError("a run that named both paths read the configuration")

    monkeypatch.setattr(tbot.config, "load_config", boom)
    code = script.main(["--parquet", str(book), "--sqlite", str(ledger), "--since",
                        SESSION.isoformat(), "--write-fixture", str(out)])
    assert code == 0
    doc = json.loads(out.read_text())
    assert len(doc["lots"]) == 1 and doc["lots"][0]["exit_price"] == 0.90
    assert doc["provenance"]["open_lots_left_out"] == 2
    assert doc["provenance"]["tier"] == "webull_chain" and doc["provenance"]["since"] == SESSION.isoformat()
    again, _ = script.lots_from_fixture(doc)
    assert [(r.entry_price, r.exit_price, r.actual_idx) for r in again] == [(1.00, 0.90, 4)]

    bogus = tmp_path / "does-not-exist"
    for given, cfg in ((("--sqlite", str(ledger)), {"parquet_dir": str(book), "sqlite_path": str(bogus)}),
                       (("--parquet", str(book)), {"parquet_dir": str(bogus), "sqlite_path": str(ledger)})):
        monkeypatch.setattr(tbot.config, "load_config", lambda cfg=cfg: cfg)
        out.unlink()
        assert script.main([*given, "--since", SESSION.isoformat(), "--write-fixture", str(out)]) == 0
        assert len(json.loads(out.read_text())["lots"]) == 1
