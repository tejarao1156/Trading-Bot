"""G-D storage: the protective stop's event writer, order_key_for, and the
reader skips DESIGN-exits-v2.md §1.2 requires -- each test named after the
mistake it guards.

Every test here goes straight at ``tbot.storage.trades``, with no engine and
no adapter: G-D owns exactly ``schema.sql`` and ``trades.py``, and these four
are the section's own list.
"""
import datetime as dt
import json
import sqlite3

import pytest

from tbot.storage.db import connect, migrate, utcnow_iso
from tbot.storage.trades import (
    backfill_fill_limits,
    next_protective_generation,
    order_key_for,
    protective_base_key,
    record_protective_event,
)

VENUE = "webull"
OCC = "TSLA260918C00390000"
OPENED = dt.datetime(2026, 9, 24, 14, 30, tzinfo=dt.UTC)
ORDER_ID = "c0ffee00" * 4


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _insert_contract(conn, occ=OCC):
    now = utcnow_iso()
    conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike,"
        " right, root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?)",
        (occ, "TSLA", "2026-09-18", 390.0, "C", "TSLA", now, now),
    )
    return conn.execute(
        "SELECT contract_id FROM option_contract WHERE occ_symbol = ?", (occ,)
    ).fetchone()[0]


def _events_for(conn, order_id):
    return conn.execute(
        "SELECT seq, event_type, idempotency_key FROM order_events "
        "WHERE order_id = ? ORDER BY seq", (order_id,),
    ).fetchall()


# --------------------------------------------------------------------------
# test_a_generation_was_written_after_the_place_it_named
# --------------------------------------------------------------------------
def test_a_generation_was_written_after_the_place_it_named(ledger):
    """The write-ahead ``created`` row is what reserves a generation, not the
    venue's later ``accepted`` confirmation.

    DESIGN-exits-v2.md §1.2: ``place_order`` for generation N is sent only
    *after* ``created g{N}`` is committed, precisely so that a crash between
    the write and the send only burns a number -- it can never let the same
    generation, and so the same venue client order id
    (``base.protective_client_order_id``, a pure function of venue, occ,
    opened_at and gen), be offered to the venue twice.

    That promise depends on :func:`next_protective_generation` counting
    ``created`` rows. If it counted ``accepted`` rows instead -- confirmation
    that arrives *after* the placement it names, rather than the write-ahead
    that precedes it -- a process that died between sending gen 0 and reading
    its accept back would report "no generation has ever been used" on
    restart, and would place gen 0 a second time under an id the venue may
    already be holding: the exact collision F3 says the venue enforces
    ("must be unique per account").

    Reinstating that defect (filtering on ``accepted`` rather than
    ``created``) must fail this test: with only the write-ahead recorded and
    no accept ever received, the wrong count reads as 0 generations used
    instead of 1.
    """
    now = utcnow_iso()
    assert next_protective_generation(ledger, VENUE, OCC, OPENED) == 0, (
        "a lot with no protective history at all must start at generation 0")

    # Write-ahead only: `created g0` is committed, but the process crashes
    # before the venue's `accepted` ever arrives -- exactly the gap F3 needs
    # covered.
    ok = record_protective_event(
        ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=0,
        event_type="created", order_id=ORDER_ID,
        occurred_at=dt.datetime.fromisoformat(now), stop=190.0, limit=188.0,
        qty=1,
    )
    assert ok

    rows = _events_for(ledger, ORDER_ID)
    assert [r["event_type"] for r in rows] == ["created"], (
        "no accept was ever recorded -- this is the crash window itself")

    assert next_protective_generation(ledger, VENUE, OCC, OPENED) == 1, (
        "a generation the write-ahead named must count as used even though "
        "the venue never confirmed it back -- otherwise a restart reissues "
        "gen 0 under an id the venue may already hold")


def test_a_generation_was_written_after_the_place_it_named_scopes_to_the_lot(
        ledger):
    """A second lot's generations must never bleed into this one's count."""
    now = dt.datetime.fromisoformat(utcnow_iso())
    other_opened = OPENED + dt.timedelta(hours=1)
    record_protective_event(
        ledger, venue=VENUE, occ_symbol=OCC, opened_at=other_opened, gen=0,
        event_type="created", order_id="deadbeef" * 4,
        occurred_at=now, stop=1.0, limit=0.9, qty=1,
    )
    assert next_protective_generation(ledger, VENUE, OCC, OPENED) == 0, (
        "a different opened_at is a different lot; its generation 0 must "
        "not make this lot look like it already has one"
    )


# --------------------------------------------------------------------------
# test_the_protective_log_wrote_one_event_twice
# --------------------------------------------------------------------------
def test_the_protective_log_wrote_one_event_twice(ledger):
    """A retried write of the identical ratchet must land once, not twice.

    A ratchet is the one protective event that legitimately repeats many
    times over a lot's life (DESIGN-exits-v2.md §2.4), so its idempotency key
    must include the caller's own decision instant (``occurred_at``) to tell
    "the same replace, retried" from "the next replace, a new fact" apart.

    The mistake this guards is building that key from ``seq`` instead:
    ``seq`` is recomputed fresh -- ``1 + MAX(seq)`` for this order id -- on
    *every* call, including a bare retry of one that already committed, so a
    key that embedded it would mint a brand-new row on every retry. That is
    "the protective log wrote one event twice" -- literally one ratchet
    decision, filed as two rows -- and it corrupts the ratchet's own history
    (``payload.stop``/``high_water_mark``) with a phantom second move that
    was never sent to the venue.
    """
    now = dt.datetime.fromisoformat(utcnow_iso())
    for attempt in range(2):
        ok = record_protective_event(
            ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=0,
            event_type="replaced", order_id=ORDER_ID, occurred_at=now,
            stop=191.5, limit=189.5, qty=1, high_water_mark=200.0,
        )
        assert ok, f"attempt {attempt} should report success"

    rows = _events_for(ledger, ORDER_ID)
    assert len(rows) == 1, (
        f"one ratchet decision, retried once, landed as {len(rows)} rows: "
        f"{[dict(r) for r in rows]}")
    assert rows[0]["idempotency_key"] == (
        f"{protective_base_key(VENUE, OCC, OPENED, 0)}:replaced:"
        f"{now.isoformat()}")


def test_a_second_distinct_ratchet_is_not_absorbed_by_the_first(ledger):
    """The companion case: two *different* replaces must both survive.

    Guards the other side of the same key design -- if ``occurred_at`` were
    dropped from a repeatable event's key entirely, every ratchet on one lot
    would collapse onto the first and the ratchet's history (and the
    high-water mark it carries) would be lost from generation 0 onward.
    """
    t0 = dt.datetime.fromisoformat(utcnow_iso())
    t1 = t0 + dt.timedelta(minutes=2)
    record_protective_event(
        ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=0,
        event_type="replaced", order_id=ORDER_ID, occurred_at=t0,
        stop=191.0, limit=189.0, qty=1, high_water_mark=195.0,
    )
    record_protective_event(
        ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=0,
        event_type="replaced", order_id=ORDER_ID, occurred_at=t1,
        stop=192.0, limit=190.0, qty=1, high_water_mark=197.0,
    )
    rows = _events_for(ledger, ORDER_ID)
    assert len(rows) == 2, "two distinct ratchets must both be on file"


# --------------------------------------------------------------------------
# test_a_protective_row_was_read_as_an_entry_limit
# --------------------------------------------------------------------------
def test_a_protective_row_was_read_as_an_entry_limit(ledger):
    """``backfill_fill_limits`` must never price a fill off a protective row.

    DESIGN-exits-v2.md §1.2's reader audit names this exact function. Today
    the two payload shapes use different field names (an entry's
    ``limit_price`` versus a protective row's ``stop``/``limit``), so the
    naive read already comes back empty by accident -- but a guard that only
    works because of today's spelling is not a guard. This writes a
    protective row whose payload ALSO carries a ``limit_price`` key (the
    exact collision a future rename of "limit" to "limit_price" for
    consistency would recreate) and checks the skip is unconditional on
    ``kind``, not on which keys happen to be present.

    Reinstating the defect (removing the ``kind == "protective"`` skip) must
    make this fail: the fill would come back priced at the decoy
    ``limit_price`` instead of staying NULL.
    """
    contract_id = _insert_contract(ledger)
    now = utcnow_iso()
    decoy_limit = 999.99
    payload = {
        "kind": "protective",
        "occ": OCC,
        "opened_at": OPENED.isoformat(),
        "gen": 0,
        "stop": 190.0,
        "limit": 188.0,
        "qty": 1,
        # The adversarial collision: a future protective payload that also
        # spells its price "limit_price", exactly like an entry order's.
        "limit_price": decoy_limit,
    }
    ledger.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json,"
        " occurred_at, recorded_at, idempotency_key, venue) VALUES"
        " (?,?,?,?,?,?,?,?)",
        (ORDER_ID, 0, "created", json.dumps(payload), now, now,
         f"{protective_base_key(VENUE, OCC, OPENED, 0)}:created", VENUE),
    )
    ledger.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees,"
        " filled_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
        (ORDER_ID, contract_id, 1, 190.05, 0.05, now, f"{ORDER_ID}:0", VENUE),
    )

    filled = backfill_fill_limits(ledger)

    row = ledger.execute(
        "SELECT limit_price FROM fill WHERE order_id = ?", (ORDER_ID,)
    ).fetchone()
    assert row["limit_price"] is None, (
        f"a protective row's payload was read as an entry's limit price: "
        f"got {row['limit_price']!r}, wanted it to stay NULL")
    assert filled == 0


# --------------------------------------------------------------------------
# test_a_stop_that_filled_while_the_bot_was_down_was_booked_as_a_strangers_fill
# --------------------------------------------------------------------------
def test_a_stop_that_filled_while_the_bot_was_down_was_booked_as_a_strangers_fill(
        ledger):
    """A protective fill discovered after a restart must resolve to a known
    key, whichever one of its several event rows happens to be read first.

    ``order_key_for`` picks the earliest-``seq`` row for an order id. For an
    entry or exit that row IS the order's own key (:func:`record_order`
    writes exactly one). For a protective generation it is one event out of
    several -- here, only ``accepted`` is on file (the write-ahead ``created``
    row is simulated as lost, e.g. an archived ledger opened after a schema
    change dropped it, or a row written by a future event type this test
    does not need to name). Returning that row's own
    ``idempotency_key`` (``...:accepted``) verbatim would key the fill
    to one event rather than to the generation, and a caller comparing it
    against what the *next* discovery of the same order resolves to (say,
    the row landing on ``created`` instead) would see two different keys for
    the one generation -- indistinguishable, to ``engine.VENUE_FILL_KEY_PREFIX``,
    from a fill this ledger has never heard of, which is exactly how a
    known order gets booked as a stranger's.

    Reinstating that defect (returning the raw row key instead of
    rebuilding the generation's base key from its payload) must fail this
    test.
    """
    now = dt.datetime.fromisoformat(utcnow_iso())
    ok = record_protective_event(
        ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=0,
        event_type="accepted", order_id=ORDER_ID, occurred_at=now,
        stop=190.0, limit=188.0, qty=1,
    )
    assert ok

    resolved = order_key_for(ledger, ORDER_ID)

    expected = protective_base_key(VENUE, OCC, OPENED, 0)
    assert resolved == expected, (
        f"order_key_for returned {resolved!r} for a stop discovered while "
        f"the bot was down; wanted the generation's own base key {expected!r}")
    assert not resolved.startswith("venue-fill|"), (
        "a known protective generation resolved to the stranger's-fill "
        "namespace")

    # And the fill the engine would book under it lands where a later
    # discovery of the *same* generation -- via a different row, e.g. once
    # `cancelled` or `filled` lands too -- would also compute it: the base
    # key does not depend on which single event row happened to answer the
    # query.
    fill_key = f"{resolved}:0"
    assert fill_key == f"{expected}:0"


def test_a_stop_discovered_via_a_later_event_resolves_to_the_same_key(ledger):
    """Whichever event row is on file, the same generation resolves alike."""
    t0 = dt.datetime.fromisoformat(utcnow_iso())
    other_order = "feedface" * 4
    record_protective_event(
        ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=1,
        event_type="filled", order_id=other_order, occurred_at=t0,
        stop=193.0, limit=191.0, qty=1,
    )
    resolved = order_key_for(ledger, other_order)
    assert resolved == protective_base_key(VENUE, OCC, OPENED, 1)


def test_an_order_id_with_no_history_still_resolves_to_none(ledger):
    """The ordinary miss is unchanged: a genuinely unknown id stays None."""
    assert order_key_for(ledger, "never-seen") is None


def test_an_entry_orders_key_is_unaffected_by_the_protective_change(ledger):
    """order_key_for's existing contract for a non-protective order id holds."""
    now = utcnow_iso()
    ledger.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json,"
        " occurred_at, recorded_at, idempotency_key, venue) VALUES"
        " (?,?,?,?,?,?,?,?)",
        ("entry-order-1", 0, "filled", json.dumps({"limit_price": 1.22}),
         now, now, "entry|2026-09-24|TSLA…|1|1.22#0", "webull"),
    )
    assert order_key_for(ledger, "entry-order-1") == (
        "entry|2026-09-24|TSLA…|1|1.22#0")


def test_protective_base_key_refuses_a_naive_opened_at():
    with pytest.raises(ValueError):
        protective_base_key(VENUE, OCC, dt.datetime(2026, 9, 24, 14, 30), 0)


def test_record_protective_event_refuses_a_naive_occurred_at(ledger):
    with pytest.raises(ValueError):
        record_protective_event(
            ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=0,
            event_type="created", order_id=ORDER_ID,
            occurred_at=dt.datetime(2026, 9, 24, 14, 30),
        )


def test_record_protective_event_refuses_an_unknown_event_type(ledger):
    now = dt.datetime.fromisoformat(utcnow_iso())
    with pytest.raises(ValueError):
        record_protective_event(
            ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=0,
            event_type="submitted", order_id=ORDER_ID, occurred_at=now,
        )


def test_the_protective_event_type_is_in_the_order_events_check_list(ledger):
    """Every verb §1.2 uses must already satisfy the schema's own CHECK."""
    now = dt.datetime.fromisoformat(utcnow_iso())
    for i, event_type in enumerate(sorted(
            {"created", "accepted", "replaced", "cancel_requested",
             "cancelled", "filled"})):
        ok = record_protective_event(
            ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED, gen=i,
            event_type=event_type, order_id=f"order-{i}", occurred_at=now,
        )
        assert ok, event_type
    with pytest.raises(sqlite3.IntegrityError):
        ledger.execute(
            "INSERT INTO order_events (order_id, seq, event_type,"
            " occurred_at, recorded_at, idempotency_key) VALUES"
            " (?,?,?,?,?,?)",
            ("x", 0, "not-a-real-event", now.isoformat(), now.isoformat(),
             "k"),
        )
