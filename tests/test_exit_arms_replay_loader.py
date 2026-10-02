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


def _book(tmp_path, *, near_the_decision: bool = False):
    """The recorded book. ``near_the_decision`` adds one snapshot taken at 10m10s and
    ingested at 10m19s: after the 10m18s that is twelve seconds before the fill, and
    before the exit order's first event at 10m20s."""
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
    _write(tmp_path, rows)
    return tmp_path


def _ledger(tmp_path, *, later_buy: bool = False, events: bool = True):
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
            ("o-buy", 1, 1.00, 0.05, ENTRY, "webull"),
            ("o-sell", -1, 0.90, 0.07, REAL_EXIT, "webull"),
            ("o-sim", 1, 5.00, 0.00, ENTRY, "simulator")]
            + ([("o-buy2", 1, 1.20, 0.05, ENTRY + dt.timedelta(seconds=30), "webull")]
               if later_buy else [])):
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (order, cid, qty, price, fees, at.isoformat(), f"k{n}", venue))
    # the exit order's FIRST event is the decision (10:20); the fill it ends in is 10:30
    if events:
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
