"""The settlement of a post-mortem on a host whose clock is not the vendor's (HOST-CLOCK, 24 Nov 2026).

The pure rule is in ``tests/test_the_postmortem_host_clock.py``. These tests run the WRITER: the send time
is read from the ledger (``order_events.payload_json -> timing.sent_at``, written since the wave-2 go-live),
judged for trust, handed to the picker and to ``explain``, and written on the row (``conditions_json ->
clock``). They prove the stage as ``Application._settle_postmortems`` runs it, on a ledger and a recorded
book on disk.

The shape is the 23 Nov one (see the pure file): the cycle's own row ingested after the VENDOR fill stamp
and before the order was sent, on a host clock about 7.9 s fast. Every test is named after the way it goes
wrong and fails when the defect it names is put back.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import os
import pathlib
import re
import sqlite3

import pytest

from tbot.learning import postmortem as pm
from tbot.storage import postmortem as store
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.postmortem_support import golden, later_row, when, write_book
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order

TRADE = golden()[0]
OCC = TRADE["occ_symbol"]
ENTRY_AT = when(TRADE["entry_fill"]["at"])      # the VENDOR's fill stamps
EXIT_AT = when(TRADE["exit_fill"]["at"])
AFTER = dt.datetime(2026, 9, 29, 14, 0, tzinfo=dt.UTC)     # the next morning: the book is complete
SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "tbot"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _forget_warned_send_times():
    store._WARNED_SEND_TIMES.clear()
    yield
    store._WARNED_SEND_TIMES.clear()


def _stamps(fill_at, *, ingest_after, quote_before=7.4, snapshot_before=23.4):
    """A webull_chain row's stamps around one fill: ``ingest_ts`` is the HOST's (``ingest_after`` seconds after
    the VENDOR fill stamp: +1.5 on 23 Nov), ``quoted_at`` and ``snapshot_ts`` are the VENDOR's (``snapshot_ts``
    is the median of the hot rows' quote times, about 17 s behind the ingest)."""
    plus = lambda s: (fill_at + dt.timedelta(seconds=s)).isoformat()      # noqa: E731
    return {"snapshot_ts": plus(-snapshot_before), "quoted_at": plus(-quote_before),
            "ingest_ts": plus(ingest_after)}


def _timing(fill_at, sent_after):
    sent = fill_at + dt.timedelta(seconds=sent_after)
    return {"sent_at": sent.isoformat(),
            "terminal_at": (sent + dt.timedelta(seconds=1.5)).isoformat(),
            "venue_status": "filled", "rested_s": 1.5}


def trade(conn, root, *, entry_sent_after=6.1, exit_sent_after=5.7, entry_ingest_after=1.5,
          exit_ingest_after=4.6, entry_timing=..., exit_timing=..., entry_quote_before=7.4,
          snapshot_before=23.4):
    """Trade #1 in the ledger and its book on disk, in the 23 Nov shape.

    ``*_sent_after``: the host send time minus the vendor fill stamp (about +6 s on 23 Nov).
    ``*_ingest_after``: the book row's host ingest stamp minus the vendor fill stamp.
    ``entry_quote_before``: how many seconds before its fill the entry row's quote was true (vendor clock).
    ``snapshot_before``: how many seconds before each fill the row's snapshot stamp (the VENDOR's median quote
    time) lies.
    ``*_timing``: the ``timing`` object the order is recorded with (``...`` = built from ``*_sent_after``;
    ``None`` = no timing at all, the way a discovered order and every pre-wave-2 order are recorded).
    """
    entry_timing = _timing(ENTRY_AT, entry_sent_after) if entry_timing is ... else entry_timing
    exit_timing = _timing(EXIT_AT, exit_sent_after) if exit_timing is ... else exit_timing
    record_order(conn, order("e1", qty=1, price=TRADE["entry_fill"]["price"], limit=1.0, venue="webull",
                             at=ENTRY_AT, occ=OCC, fees=TRADE["entry_fill"]["fees"],
                             meta=TRADE["entry_meta"]), timing=entry_timing)
    record_order(conn, order("x1", qty=-1, price=TRADE["exit_fill"]["price"], limit=0.5, venue="webull",
                             at=EXIT_AT, occ=OCC, fees=TRADE["exit_fill"]["fees"],
                             meta=TRADE["exit_meta"]), timing=exit_timing)
    entry_row = {**TRADE["entry_row"], **_stamps(ENTRY_AT, ingest_after=entry_ingest_after,
                                                 quote_before=entry_quote_before,
                                                 snapshot_before=snapshot_before)}
    exit_row = {**TRADE["exit_row"], **_stamps(EXIT_AT, ingest_after=exit_ingest_after,
                                               snapshot_before=snapshot_before)}
    write_book(root, [entry_row, exit_row, later_row(exit_row)])


def settle(conn, root, **kw):
    kw.setdefault("now", AFTER)
    return store.settle_postmortems(conn, parquet_dir=root, **kw)


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM trade_postmortem ORDER BY id")]


# ------------------------------------------------------------ the 23 Nov defect, end to end
def test_the_settlement_never_read_the_send_time(ledger, tmp_path):
    """The whole stage: the ledger holds the send time, the book row of the cycle was ingested after the
    vendor's fill stamp. Without the send time the trip is unavailable (the 23 Nov symptom); with it, the
    trip is complete and the legs add to the ledger to the cent."""
    trade(ledger, tmp_path / "pq")

    out = settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    assert out.complete == 1 and out.unavailable == 0, out.describe()
    assert row["status"] == "complete" and row["book_source"] == "webull_chain"
    assert abs(row["identity_error"]) < 1e-9
    legs = sum(row[k] for k in ("move_usd", "volatility_usd", "decay_usd", "spread_usd",
                                "venue_fill_usd", "unexplained_usd"))
    assert legs - row["fees"] == pytest.approx(row["net"], abs=1e-9)
    assert round(row["net"], 2) == -8.12                  # the ledger's own result for trade #1


def test_a_fast_host_clock_left_the_trip_unavailable_with_no_send_time_to_judge_it_by(ledger, tmp_path):
    """The same ledger and book with NO ``timing`` on the orders (every order before the wave-2 go-live,
    a discovered order): the old rule runs, and refuses the row. This is the defect, kept visible: an
    honest 'unavailable' is better than inventing a send time."""
    trade(ledger, tmp_path / "pq", entry_timing=None, exit_timing=None)

    out = settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    assert out.unavailable == 1 and row["status"] == "unavailable", out.describe()
    assert json.loads(row["why"]) == [
        "no_webull_chain_row_at_or_before_the_fill (sources that day: webull_chain)"]
    assert row["conditions_json"] is None


def test_the_rollback_constant_did_not_stop_the_settlement_reading_the_send_time(
        ledger, tmp_path, monkeypatch):
    """``USE_HOST_SEND_TIME`` False is the one-edit rollback. The writer must not even read the send
    times, and the result is the old rule's."""
    trade(ledger, tmp_path / "pq")
    monkeypatch.setattr(pm, "USE_HOST_SEND_TIME", False)
    calls = []
    real = store._timing_by_order
    monkeypatch.setattr(store, "_timing_by_order", lambda *a, **k: calls.append(a) or real(*a, **k))

    out = settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    assert out.unavailable == 1 and row["status"] == "unavailable", out.describe()
    assert calls == [], "the send time was read with the rollback constant False"


def test_the_settlement_read_every_order_event_for_two_send_times(ledger, tmp_path):
    """One SELECT of the two orders' events, by order id, for the trip being asked: not the whole
    ledger's events, and nothing at all for a trip that already has its row."""
    trade(ledger, tmp_path / "pq")
    statements: list[str] = []
    ledger.set_trace_callback(statements.append)
    try:
        settle(ledger, tmp_path / "pq")
        mine = [s for s in statements if "payload_json FROM order_events WHERE order_id IN" in s]
        statements.clear()
        again = settle(ledger, tmp_path / "pq")
        none = [s for s in statements if "FROM order_events WHERE order_id IN" in s]
    finally:
        ledger.set_trace_callback(None)

    assert len(mine) == 1, mine
    assert "'webull-e1'" in mine[0] and "'webull-x1'" in mine[0], mine[0]
    assert again.inserted == 0 and none == [], "a settled trip read the ledger's send times again"


def test_a_slow_host_clock_refused_the_cycles_own_row_by_its_vendor_snapshot_stamp(ledger, tmp_path):
    """The writer, end to end, on a host clock 25 s SLOW: the order is sent 1.5 s before the vendor's fill stamp
    (host stamp 26.5 s before it), the cycle's row was ingested 4.6 s before that (host stamp), and its
    ``snapshot_ts`` is the vendor's median quote time, 17.1 s behind the ingest. The old rule priced this trip;
    a rule that compares the snapshot stamp with the host send time refuses the row (review finding 1)."""
    trade(ledger, tmp_path / "pq", entry_sent_after=-26.5, exit_sent_after=-26.5,
          entry_ingest_after=-31.1, exit_ingest_after=-31.1, snapshot_before=23.2)

    out = settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    assert out.complete == 1 and row["status"] == "complete", out.describe()
    clock = json.loads(row["conditions_json"])["clock"]
    assert clock["fill_instant"] == "host_send_time"
    assert clock["entry_host_lead_s"] == pytest.approx(-26.5, abs=1e-3)      # the host LAGS: a negative lead


# ------------------------------------------------------------ which clock priced it
def test_the_row_did_not_say_which_clock_priced_it(ledger, tmp_path):
    """``conditions_json.clock``: which clock priced each fill and the host's lead at each (the send time
    minus the vendor fill stamp: a LOWER bound of the host offset, since the venue fills after the send)."""
    trade(ledger, tmp_path / "pq")

    settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    clock = json.loads(row["conditions_json"])["clock"]
    assert clock["fill_instant"] == "host_send_time"
    assert clock["entry_fill_instant"] == clock["exit_fill_instant"] == "host_send_time"
    assert clock["entry_host_lead_s"] == pytest.approx(6.1, abs=1e-3)
    assert clock["exit_host_lead_s"] == pytest.approx(5.7, abs=1e-3)
    assert "notes" not in clock


def test_a_trip_priced_by_the_old_rule_said_the_send_time_priced_it(ledger, tmp_path):
    """No timing anywhere (rows ingested BEFORE the vendor stamps, so the old rule can price them): the
    row must say the vendor fill stamp priced it and carry no lead. It must not read as 'host_send_time'."""
    trade(ledger, tmp_path / "pq", entry_timing=None, exit_timing=None,
          entry_ingest_after=-1.4, exit_ingest_after=-1.4)

    settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    clock = json.loads(row["conditions_json"])["clock"]
    assert row["status"] == "complete"
    assert clock == {"fill_instant": "vendor_fill_stamp", "entry_fill_instant": "vendor_fill_stamp",
                     "exit_fill_instant": "vendor_fill_stamp", "entry_host_lead_s": None,
                     "exit_host_lead_s": None}


def test_a_discovered_order_was_priced_with_a_send_time_nobody_recorded(ledger, tmp_path):
    """An order found at the venue after a restart has no ``timing`` (``order_timing`` is None for an order
    this process never sent). Both orders here are that case: the old rule prices the trip, the row says
    ``vendor_fill_stamp``, and no send time is invented for either half. A row the old rule refuses stays
    unavailable (the defect, kept visible)."""
    trade(ledger, tmp_path / "pq", entry_timing=None, exit_timing=None,
          entry_ingest_after=-1.4, exit_ingest_after=-1.4)

    settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    clock = json.loads(row["conditions_json"])["clock"]
    assert row["status"] == "complete"
    assert clock["fill_instant"] == "vendor_fill_stamp"
    assert clock["entry_host_lead_s"] is None and clock["exit_host_lead_s"] is None


def test_a_pair_of_orders_with_one_send_time_was_labelled_as_one_clock(ledger, tmp_path):
    """The entry order is a discovered one (no ``timing``), the exit order was sent by this process: the
    entry is judged by the old rule, the exit by its send time, and the row says ``mixed`` and which half
    is which. The lead is written only for the half a send time priced."""
    trade(ledger, tmp_path / "pq", entry_timing=None, entry_ingest_after=-1.4)

    settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    clock = json.loads(row["conditions_json"])["clock"]
    assert row["status"] == "complete"
    assert clock["fill_instant"] == "mixed"
    assert (clock["entry_fill_instant"], clock["exit_fill_instant"]) == ("vendor_fill_stamp", "host_send_time")
    assert clock["entry_host_lead_s"] is None and clock["exit_host_lead_s"] == pytest.approx(5.7, abs=1e-3)


def test_an_unavailable_trip_carried_a_clock_record(ledger, tmp_path):
    """``conditions_json`` is written only for a row that is not unavailable (the existing rule); the clock
    record is part of it. This trip reaches ``explain`` (the send times priced both rows) and is refused
    there, because the entry quote is 130 s old, over the 120 s ceiling (vendor against vendor)."""
    trade(ledger, tmp_path / "pq", entry_quote_before=130.0)

    out = settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    assert out.unavailable == 1 and row["status"] == "unavailable", out.describe()
    assert "over the 120s ceiling" in json.loads(row["why"])[0], row["why"]
    assert row["conditions_json"] is None


# ------------------------------------------------------------ a send time that cannot be trusted
@pytest.mark.parametrize("delta,trusted", [
    (-60.0, True),       # the host leads the vendor by 60 s: the most a stamp may say
    (-60.01, False),
    (-6.1, True),        # the 23 Nov shape
    (0.0, True),
    (120.0, True),       # a fill 120 s after the send: the most a stamp may say
    (120.01, False),
    (600.0, False),      # a stamp that does not belong to this fill
    (-600.0, False),
])
def test_a_send_time_far_from_the_fill_stamp_was_trusted(delta, trusted):
    """``filled_at - sent_at`` outside ``[-MAX_HOST_LEAD_S, +MAX_SEND_TO_FILL_S]`` is a clock fault or a
    stamp from another order: the old rule runs. (The brief's formula wrote the two constants the other
    way round; the names and its prose say which is which, and this test pins the names.)"""
    assert store.MAX_HOST_LEAD_S == 60.0 and store.MAX_SEND_TO_FILL_S == 120.0
    filled = dt.datetime(2026, 11, 23, 14, 38, 8, 997000, tzinfo=dt.UTC)
    sent = filled - dt.timedelta(seconds=delta)

    got = store._trusted_send_time(sent, filled)

    assert (got == sent) is trusted and (got is None) is (not trusted), (delta, got)


def test_no_send_time_was_trusted_as_the_fill_stamp_itself():
    assert store._trusted_send_time(None, dt.datetime(2026, 11, 23, 14, 38, tzinfo=dt.UTC)) is None


def test_a_send_time_600_seconds_from_the_fill_priced_the_trip_by_its_own_clock(ledger, tmp_path):
    """A stamp 600 s from the fill is ignored: the old rule runs, the row says the send time was
    ignored and why, and the trip is not priced by a clock that does not describe it."""
    trade(ledger, tmp_path / "pq", entry_sent_after=600.0, exit_sent_after=5.7,
          entry_ingest_after=-1.4, exit_ingest_after=4.6)

    settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    clock = json.loads(row["conditions_json"])["clock"]
    assert row["status"] == "complete"
    assert clock["entry_fill_instant"] == "vendor_fill_stamp" and clock["entry_host_lead_s"] is None
    assert clock["exit_fill_instant"] == "host_send_time"
    assert len(clock["notes"]) == 1 and "entry" in clock["notes"][0] and "ignored" in clock["notes"][0]


def test_a_far_send_time_priced_a_row_the_old_rule_refuses(ledger, tmp_path):
    """The other face of the bound: a send time 600 s from the fill must not rescue a row that the old
    rule refuses (this is how a wrong stamp would have let the future in)."""
    trade(ledger, tmp_path / "pq", entry_sent_after=600.0, exit_sent_after=600.0)

    out = settle(ledger, tmp_path / "pq")

    (row,) = rows(ledger)
    assert out.unavailable == 1 and row["status"] == "unavailable", out.describe()
    # The refusal comes from the PICKER, which was handed no send time: a picker handed the far stamp would
    # take the row and leave ``explain`` to refuse it with another sentence.
    assert json.loads(row["why"]) == [
        "no_webull_chain_row_at_or_before_the_fill (sources that day: webull_chain)"], row["why"]


# ------------------------------------------------------------ a send time the ledger holds badly
@pytest.mark.parametrize("timing,warns", [
    ({"sent_at": "2026-09-28T13:47:12.700000"}, True),      # naive: a guessed zone is an error
    ({"sent_at": "not a time"}, True),
    ({"sent_at": ""}, True),
    ({"sent_at": 1790000000}, True),
    ({"sent_at": None}, False),                              # a null is "unknown", said nowhere
    ({"terminal_at": "2026-09-28T13:47:14+00:00"}, False),   # a timing object that never had a send
    ("a string, not an object", True),
    ([1, 2], True),
])
def test_a_naive_send_time_in_the_ledger_stopped_the_settlement(ledger, tmp_path, caplog, timing, warns):
    """Whatever the payload holds, the stage never raises: an unreadable or naive send time reads as
    absent (the old rule), is said once per order, and the trip is settled."""
    trade(ledger, tmp_path / "pq", entry_timing=None, exit_timing=None,
          entry_ingest_after=-1.4, exit_ingest_after=-1.4)
    ledger.execute("UPDATE order_events SET payload_json = json_set(payload_json, '$.timing', json(?))",
                   (json.dumps(timing),))
    ledger.commit()

    with caplog.at_level(logging.WARNING, logger="tbot.storage.postmortem"):
        out = settle(ledger, tmp_path / "pq")
        found = store._timing_by_order(ledger, ["webull-e1", "webull-x1"])

    assert out.errors == 0 and out.inserted == 1, out.describe()
    assert found == {}, "an unreadable send time was read as a time"
    (row,) = rows(ledger)
    assert row["status"] == "complete"
    assert json.loads(row["conditions_json"])["clock"]["fill_instant"] == "vendor_fill_stamp"
    said = [r.getMessage() for r in caplog.records if "send time" in r.getMessage()]
    assert len(said) == (2 if warns else 0), said      # one per order, not one per read


def test_a_bad_send_time_was_logged_at_every_retry(ledger, tmp_path, caplog):
    """A trip waiting for its book is asked again every five minutes. A bad stamp is said once per
    order, not once per ask."""
    trade(ledger, tmp_path / "pq", entry_timing={"sent_at": "2026-09-28T13:47:12.7"},
          exit_timing={"sent_at": "nonsense"})

    with caplog.at_level(logging.WARNING, logger="tbot.storage.postmortem"):
        for _ in range(3):
            assert store._timing_by_order(ledger, ["webull-e1", "webull-x1"]) == {}

    assert len([r for r in caplog.records if "send time" in r.getMessage()]) == 2


def test_the_newest_event_with_a_timing_object_gave_the_send_time(ledger, tmp_path):
    """An order that has two events: the newest one that carries a ``timing`` object is read. An older
    event's, or an event with none, is not preferred over it."""
    trade(ledger, tmp_path / "pq", entry_timing=None, exit_timing=None)
    first = _timing(ENTRY_AT, 6.1)
    second = _timing(ENTRY_AT, 6.3)
    for seq, (key, timing) in enumerate((("k1", first), ("k2", second), ("k3", None)), start=1):
        payload = {"quantity": 1, "meta": {}, **({"timing": timing} if timing else {})}
        ledger.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
            "recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
            ("webull-e1", seq, "accepted", json.dumps(payload), ENTRY_AT.isoformat(),
             ENTRY_AT.isoformat(), key, "webull"))
    ledger.commit()

    found = store._timing_by_order(ledger, ["webull-e1", "webull-x1"])

    assert found == {"webull-e1": dt.datetime.fromisoformat(second["sent_at"])}


def test_a_ledger_that_could_not_be_read_for_send_times_stopped_the_settlement():
    """No ``order_events`` table: the read says nothing and does not raise."""
    bare = sqlite3.connect(":memory:")
    assert store._timing_by_order(bare, ["a", "b"]) == {}
    assert store._timing_by_order(bare, []) == {}
    assert store._timing_by_order(bare, [None, ""]) == {}


# ------------------------------------------------------------ what the stored row means
REPO = SRC.parent.parent
UNFILTERED_READS = {
    "src/tbot/research/eod_review.py": 2,                      # load_paper_cards, load_paper_closed
    "src/tbot/shadow_learning/rules/research/parity.py": 1,    # ledger_long_term_lots
    # "src/tbot/llm/daily_review_inputs.py" (ReviewInputsDoor._closed_trade_rows) was removed on 25 Nov 2026 (D12) with the model layer.
    "src/tbot/storage/db.py": 2,                               # the long_term_trades view, an EXISTS in long_term_fills
}
"""Every SQL read of ``trade_postmortem`` outside its own module that does NOT name ``method_version``: five of
them return rows (the last two of ``db.py`` are a view and an existence test), so a second method version would
make each of them count every trip twice. The first text said "three readers" (review finding 2, 24 Nov 2026)."""
VERSION_AWARE_READS = {"scripts/param_evidence_report.py": 1}
"""Reads that select ``method_version`` and skip the versions they do not want, in Python."""


def _sql_reads_of_the_table(path: pathlib.Path) -> list[str]:
    """Every string (a plain literal, an implicit concatenation or an f-string) of ``path`` that holds
    ``FROM trade_postmortem`` or ``FROM {POSTMORTEM_TABLE}``. An f-string is rebuilt with its names in braces."""
    text = path.read_text()
    if "trade_postmortem" not in text and "POSTMORTEM_TABLE" not in text:
        return []
    tree = ast.parse(text)
    inside_fstring = {id(c) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr)
                      for c in ast.walk(n) if c is not n}
    found = []
    for node in ast.walk(tree):
        if id(node) in inside_fstring:
            continue
        if isinstance(node, ast.JoinedStr):
            seg = "".join(v.value if isinstance(v, ast.Constant) else "{" + ast.unparse(v.value) + "}"
                          for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            seg = node.value
        else:
            continue
        if re.search(r"FROM\s+(?:trade_postmortem\b|\{POSTMORTEM_TABLE\})", seg):
            found.append(seg)
    return found


def test_the_method_version_moved_and_three_readers_counted_every_trip_twice():
    """``METHOD_VERSION`` stays ``pm1``. At least five reads of ``trade_postmortem`` carry NO method-version
    filter; a bump to ``pm2`` would write a second row for every trip and each of them would count every trip
    twice. The scan covers ``src`` and ``scripts``: a new reader that is on neither list fails here, and so does
    a listed one that gains the filter (take it off the list on purpose, then revisit the reason for ``pm1``)."""
    assert pm.METHOD_VERSION == "pm1"
    seen: dict[str, list[str]] = {}
    files = [*SRC.rglob("*.py"), *(REPO / "scripts").glob("*.py")]
    for path in sorted(files):
        rel = path.relative_to(REPO).as_posix()
        if rel == "src/tbot/storage/postmortem.py":          # the writer and its own reader: they filter
            continue
        reads = _sql_reads_of_the_table(path)
        if reads:
            seen[rel] = reads

    unlisted = sorted(set(seen) - set(UNFILTERED_READS) - set(VERSION_AWARE_READS))
    assert unlisted == [], f"a reader of trade_postmortem nobody listed: {unlisted}"
    for rel, expected in UNFILTERED_READS.items():
        assert len(seen.get(rel, [])) == expected, f"{rel}: {len(seen.get(rel, []))} reads, listed {expected}"
        assert not [r for r in seen[rel] if "method_version" in r], (
            f"{rel} now filters on method_version: the reason for keeping pm1 has changed; revisit it, "
            "then take this reader off the list")
    for rel, expected in VERSION_AWARE_READS.items():
        assert len(seen.get(rel, [])) == expected, rel
        assert all("method_version" in r for r in seen[rel]), f"{rel} no longer reads method_version"


def test_the_unfiltered_readers_were_counted_as_three():
    """The text said three readers; the scan above finds five reads in four files (eod_review twice, parity,
    daily_review_inputs, the view ``long_term_trades``) plus an existence test. The reason is written beside
    ``METHOD_VERSION`` and in the draft entry: it must not say three again."""
    text = (SRC / "learning" / "postmortem.py").read_text()
    reason = " ".join(text[text.index('METHOD_VERSION = "pm1"'):text.index("USE_HOST_SEND_TIME = True")].split())

    assert "at least five reads" in reason, reason
    assert "three readers" not in reason and "three reads" not in reason, reason
    # D12 (25 Nov 2026): the model layer's `daily_review_inputs` reader was removed, so 4 row-returning reads + 1 existence test.
    assert sum(1 for reads in UNFILTERED_READS.values() for _ in range(reads)) == 5


# ------------------------------------------------------------ display only
NEW_NAMES = {"USE_HOST_SEND_TIME", "host_sent_at", "_trusted_send_time", "_timing_by_order",
             "MAX_HOST_LEAD_S", "MAX_SEND_TO_FILL_S", "_WARNED_SEND_TIMES"}
OWNERS = {pathlib.Path("learning/postmortem.py"), pathlib.Path("storage/postmortem.py")}


def test_the_post_mortem_fix_reached_a_decision():
    """The send-time rule is a description of a closed trade. No module outside the two that own it
    names any of its identifiers (an import, an attribute, a keyword, a plain name): an engine, a risk
    rule, the proposer, the broker or the learning loop that read it would be a decision made on it."""
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC)
        if rel in OWNERS:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            used = set()
            if isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
            elif isinstance(node, ast.keyword) and node.arg:
                used.add(node.arg)
            elif isinstance(node, ast.alias):
                used.add(node.name)
            elif isinstance(node, ast.arg):
                used.add(node.arg)
            hit = used & NEW_NAMES
            if hit:
                offenders.append(f"{rel}:{getattr(node, 'lineno', '?')} names {sorted(hit)}")
    assert offenders == [], offenders


def test_the_storage_module_imports_no_order_path_for_the_send_time():
    text = (SRC / "storage" / "postmortem.py").read_text()
    assert not re.search(r"^\s*(from|import)\s+tbot\.broker", text, re.M)
    assert "order_timing" not in text, "the writer must read the ledger's copy, not ask the broker"


# ------------------------------------------------------------ the real 23 Nov ledger (skipped without a copy)
REAL_LEDGER = os.environ.get("TBOT_PM_LEDGER_COPY")
REAL_PARQUET = os.environ.get("TBOT_PM_PARQUET")
NETS_23_NOV = {
    "TSLA261218C00420000": -215.13, "TSLA261211C00420000": -150.13,
    "TSLA261211C00415000": -175.13, "TSLA261218C00415000": 9.86,
}


@pytest.mark.skipif(not (REAL_LEDGER and REAL_PARQUET),
                    reason="needs a copy of the ledger of 23 Nov 2026 (TBOT_PM_LEDGER_COPY) and the "
                           "recorded book (TBOT_PM_PARQUET, read only)")
def test_the_four_lots_of_23_nov_were_three_unavailable_for_the_clock_alone(tmp_path):
    """The real ledger and the real recorded book. The ledger is COPIED (sqlite backup, opened
    ``mode=ro``) and the three 'unavailable' rows of 23 Nov are deleted from the COPY; nothing is
    written to the real ledger or the real book."""
    src = sqlite3.connect(f"file:{REAL_LEDGER}?mode=ro", uri=True)
    src.execute("PRAGMA query_only=ON")
    dest = sqlite3.connect(tmp_path / "copy.sqlite3")
    src.backup(dest)
    src.close()
    dest.execute("DELETE FROM trade_postmortem WHERE market_date = '2026-11-23'")
    dest.commit()

    out = store.settle_postmortems(dest, parquet_dir=REAL_PARQUET,
                                   now=dt.datetime(2026, 11, 24, 14, 0, tzinfo=dt.UTC), max_trips=50)

    dest.row_factory = sqlite3.Row
    got = {r["occ_symbol"]: dict(r) for r in dest.execute(
        "SELECT * FROM trade_postmortem WHERE market_date = '2026-11-23'")}
    assert set(got) == set(NETS_23_NOV), (out.describe(), sorted(got))
    for occ, net in NETS_23_NOV.items():
        row = got[occ]
        assert row["status"] == "complete", (occ, row["why"])
        assert row["net"] == pytest.approx(net, abs=0.005), occ
        assert abs(row["identity_error"]) < 1e-6, occ
        clock = json.loads(row["conditions_json"])["clock"]
        assert clock["fill_instant"] == "host_send_time"
        assert 5.0 < clock["entry_host_lead_s"] < 8.0 and 5.0 < clock["exit_host_lead_s"] < 8.0
    assert sum(r["net"] for r in got.values()) == pytest.approx(-530.53, abs=0.01)
    dest.close()
