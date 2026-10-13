"""DATA-AGE: the ledger is replayed in the order things HAPPENED, not in the
order their timestamps happen to be spelled.

``fill.filled_at`` is TEXT, and four readers ordered it with SQL
(``ORDER BY f.filled_at, f.fill_id``): ``trades.load_fills`` (the boot replay),
``trades.fill_residuals``, ``roundtrips.read_round_trips`` and
``learning.backfill.replay_real_ledger``. A text sort is chronological only
while every stamp is spelled in one offset. ``10:45:00-04:00`` (14:45 UTC) sorts
BEFORE ``14:30:00+00:00`` because ``'1' < '1'`` and then ``'0' < '4'`` -- the
hour field is compared before the offset is looked at -- so a sell replays
before the buy it closes, ``Portfolio`` refuses it ("a sell with no position
open"), and the book boots holding a position the venue does not, short the
sale's whole proceeds.

Latent: every producer on record stamps ``+00:00`` (the simulator's engine
clock; ``WebullBroker._filled_at`` turns a ``Z`` or an epoch into UTC), and the
fixture ledger below is 93 of 93 ``+00:00``. It fires the first time a venue
answers an ISO stamp with another offset, or a hand-edited row appears. Found by
the blind audit of 2026-10-13 and confirmed by an independent refuter; fixed
before it can fire.

The fix sorts the PARSED instant in Python. It does **not** normalise the
stored spelling: ``broker.base.protective_client_order_id`` hashes the
``opened_at`` spelling into the protective order's id, so a converted copy
would give a position a second identity and a second standing sell.

Every test is named after the mistake and was proven red by reinstating it.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import random
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.storage import db as db_module
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import read_round_trips
from tbot.storage.trades import (
    fill_residuals,
    load_fills,
    rebuild_portfolio,
    record_order,
)
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    order,
)

OCC = "TSLA261016C00400000"
BUY_AT = dt.datetime(2026, 10, 13, 14, 30, tzinfo=dt.UTC)              # 14:30Z
SELL_AT = dt.datetime(2026, 10, 13, 10, 45, tzinfo=ET)                 # 14:45Z
FIXTURE = Path(__file__).parent / "fixtures" / "ledger_fills_2026-10-03.json"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


@pytest.fixture(autouse=True)
def _fresh_warning_memory(monkeypatch):
    """The readers log an unusable stamp once per process; a test must see its
    own line, whatever ran before it."""
    monkeypatch.setattr(db_module, "_UNUSABLE_STAMPS_LOGGED", set())


def _book(conn, *, buy_at, sell_at, buy_key="buy-1", sell_key="sell-1",
          sell_first=False):
    """Record one buy and the sell that closes it. ``sell_first`` records the
    sell FIRST (a lower ``fill_id``): a fill the venue reported late, as a
    venue-discovered one is, so the ledger's own insertion order is not the order
    things happened in either."""
    buy = order(buy_key, qty=1, price=2.00, limit=2.00, at=buy_at, occ=OCC,
                fees=0.5)
    sell = order(sell_key, qty=-1, price=7.00, limit=7.00, at=sell_at, occ=OCC,
                 fees=0.5)
    for placed in ((sell, buy) if sell_first else (buy, sell)):
        assert record_order(conn, placed)


def _stored(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT filled_at FROM fill ORDER BY fill_id").fetchall()]


def _text_order_ids(conn) -> list[str]:
    """The ORACLE: the order the four readers used to produce -- text order on
    the stored spelling, then ``fill_id``. Used only to show that on an
    all-UTC ledger the new order is the same sequence."""
    return [r[0] for r in conn.execute(
        "SELECT order_id FROM fill ORDER BY filled_at, fill_id").fetchall()]


# ----------------------------------------------------------- the mistake
@pytest.mark.parametrize("sell_first", [False, True],
                         ids=["buy_recorded_first", "sell_recorded_first"])
def test_mixed_utc_offsets_replayed_a_phantom_open_position(
        ledger, tmp_path, sell_first):
    """The mistake, exactly: a buy stamped ``14:30:00+00:00`` and the sell that
    closed it stamped ``10:45:00-04:00`` (14:45 UTC). Text order puts the sell
    first; the book refuses it and boots OPEN, $699.50 short of the same
    ledger spelled in one offset.

    Run twice, because the fix has two halves and each needs a case only it can
    pass: with the buy recorded first, ``fill_id`` order is already right and
    only the TEXT sort is wrong; with the sell recorded first (a venue-discovered
    fill lands late), ``fill_id`` order is wrong too, so a reader that merely
    stopped sorting on the text would still fail."""
    _book(ledger, buy_at=BUY_AT, sell_at=SELL_AT, sell_first=sell_first)
    spellings = ["2026-10-13T14:30:00+00:00", "2026-10-13T10:45:00-04:00"]
    assert _stored(ledger) == (spellings[::-1] if sell_first else spellings), (
        "the fixture's own premise: two spellings of one afternoon")

    # --- the boot replay
    fills = load_fills(ledger, strict=True)
    assert [f.quantity for _o, _k, f in fills] == [1, -1], (
        "the sell replayed before the buy it closes: ledger order followed the "
        "spelling of the stamp, not the instant it names")
    book = rebuild_portfolio(ledger, 1000.0, fills=fills)
    assert book.positions[OCC].quantity == 0, (
        f"phantom open position: {book.positions[OCC].quantity} contract(s) held "
        f"that the venue does not")

    # --- the same afternoon spelled in ONE offset is the control
    control = connect(tmp_path / "control.sqlite3")
    migrate(control)
    _book(control, buy_at=BUY_AT, sell_at=SELL_AT.astimezone(dt.UTC),
          sell_first=sell_first)
    control_book = rebuild_portfolio(control, 1000.0)
    assert control_book.positions[OCC].quantity == 0
    assert book.cash == pytest.approx(control_book.cash) == pytest.approx(1499.0), (
        f"cash {book.cash}: the sale's proceeds never reached the book")
    assert book.realised_pnl == pytest.approx(control_book.realised_pnl)

    # --- the other two readers of the same ledger agree with the replay
    assert [r["quantity"] for r in fill_residuals(ledger)] == [1, -1]
    trips, orphans = read_round_trips(ledger)
    assert len(trips) == 1 and not orphans, (
        f"{len(trips)} trip(s), {len(orphans)} orphan(s): the sell was "
        "reported as a sell with no recorded buy")
    assert trips[0].exit_price == pytest.approx(7.00)

    # --- and the stored spelling was NOT normalised: the protective order's id
    # is a digest of `opened_at`'s spelling (broker.base), so a converted copy
    # would give the position a second identity.
    assert _stored(ledger) == (spellings[::-1] if sell_first else spellings)
    spelled = [f.filled_at.isoformat() for _o, _k, f in fills]
    assert spelled == spellings, (
        "a reader converted the stamp it handed the book; the offset it was "
        "written in must survive the round trip")


def test_a_naive_filled_at_stopped_the_boot(ledger, caplog):
    """The mistake a Python-side sort invites: comparing a naive datetime with
    an aware one raises ``TypeError``, and ``load_fills`` runs in ``build()``,
    which has no ``try`` -- a raise there is a process launchd relaunches every
    thirty seconds. A stamp with no zone, and one that is not a time at all,
    name no instant. They are not "now" and they are not "then": each is placed
    by what the fill DID -- an undated buy before the dated rows (it may be the
    one that opened the position), an undated sell after them -- logged once,
    and never raises.

    The naive buy below is textually LATER than every aware stamp and the naive
    sell textually EARLIER, so the old SQL order put them on the wrong ends: a
    reader that goes on placing undated stamps by their text fails here. The
    unreadable one used to raise ``ValueError`` out of ``fromisoformat`` inside
    ``load_fills``."""
    _book(ledger, buy_at=BUY_AT, sell_at=SELL_AT)
    # Naive buy, LATE in the text order ('23' > '14').
    assert record_order(ledger, order(
        "naive-1", qty=1, price=1.00, limit=1.00,
        at=dt.datetime(2026, 10, 13, 23, 0, 0), occ=OCC, fees=0.0))
    # Naive sell, EARLY in the text order ('08' < '10').
    assert record_order(ledger, order(
        "naive-sell-1", qty=-1, price=1.00, limit=1.00,
        at=dt.datetime(2026, 10, 13, 8, 0, 0), occ=OCC, fees=0.0))
    # Not a timestamp at all: SQLite is untyped and TEXT holds whatever it is given.
    assert record_order(ledger, order(
        "garbage-1", qty=1, price=1.00, limit=1.00, at=BUY_AT, occ=OCC, fees=0.0))
    ledger.execute("UPDATE fill SET filled_at = 'not-a-time' "
                   "WHERE order_id LIKE '%garbage-1'")

    with caplog.at_level(logging.WARNING, logger="tbot.storage.db"):
        fills = load_fills(ledger, strict=True)          # must not raise
        book = rebuild_portfolio(ledger, 1000.0, fills=fills)  # nor this
        residuals = fill_residuals(ledger)                # nor this
        read = read_round_trips(ledger)                   # nor this

    order_ids = [o for o, _k, _f in fills]
    assert order_ids == ["webull-naive-1", "webull-buy-1", "webull-sell-1",
                         "webull-naive-sell-1"], (
        f"aware fills are not in instant order, or an undated stamp was placed "
        f"by its text instead of by what the fill did: {order_ids}")
    assert "webull-garbage-1" not in order_ids, (
        "an unreadable stamp was given an instant it does not have")
    # The aware pair booked exactly as it would have without the bad rows; the
    # naive fills are refused by `Portfolio.apply_fill` (a naive stamp has no day).
    assert book.positions[OCC].quantity == 0
    assert book.cash == pytest.approx(1499.0)
    assert [r["order_id"] for r in residuals] == [
        "webull-naive-1", "webull-garbage-1", "webull-buy-1", "webull-sell-1",
        "webull-naive-sell-1"], "fill_residuals placed an undated stamp by its text"
    assert residuals[-1]["filled_at"] == "2026-10-13T08:00:00", (
        "a stamp is returned exactly as stored")
    assert read is not None

    said = [r.getMessage() for r in caplog.records]
    assert any("webull-garbage-1" in m or "not-a-time" in m for m in said), (
        f"the unreadable stamp was dropped without a word: {said}")
    assert not any("webull-buy-1" in m or "webull-sell-1" in m
                   for m in said), (
        f"a dated, readable fill was reported as undated: {said}")
    # Logged ONCE per process, not once per read: the dashboard reads this
    # ledger on every request.
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="tbot.storage.db"):
        load_fills(ledger, strict=True)
        fill_residuals(ledger)
        read_round_trips(ledger)
    assert not [r for r in caplog.records
                if r.name == "tbot.storage.db"], (
        "the same undated stamp was logged again on every read: "
        f"{[r.getMessage() for r in caplog.records]}")


def test_the_sort_key_orders_by_instant_and_never_raises_on_what_sqlite_hands_back():
    """The key itself, on every shape a TEXT column can hold. Aware stamps
    order by instant whatever their offset; everything else is undated and is
    placed by what the fill did; nothing raises, and a datetime is never
    compared with a non-datetime."""
    from tbot.storage.db import instant_sort_key, stamp_instant

    aware = [
        "2026-10-13T10:45:00-04:00",            # 14:45Z
        "2026-10-13T14:30:00+00:00",            # 14:30Z
        "2026-10-13T14:30:00.000001+00:00",     # 14:30:00.000001Z
        dt.datetime(2026, 10, 13, 16, 0, tzinfo=ET),   # 20:00Z, a datetime
    ]
    by_instant = sorted(aware, key=instant_sort_key)
    assert [str(x) for x in by_instant] == [
        "2026-10-13T14:30:00+00:00", "2026-10-13T14:30:00.000001+00:00",
        "2026-10-13T10:45:00-04:00", "2026-10-13 16:00:00-04:00"]

    undated = [None, "", "not-a-time", 1.5, b"2026-10-13", object(),
               "2026-10-13T09:00:00", dt.datetime(2026, 10, 13, 9, 0)]
    for value in undated:
        assert stamp_instant(value) is None, value
        assert instant_sort_key(value, 1)[0] == 0, "an undated buy is not first"
        assert instant_sort_key(value, -1)[0] == 2, "an undated sell is not last"
        assert instant_sort_key(value, None)[0] == 2
        assert instant_sort_key(value, "not-a-number")[0] == 2
    # And they all sort together with dated ones without a TypeError.
    mixed = [*aware, *undated]
    assert len(sorted(mixed, key=lambda v: instant_sort_key(v, 1))) == len(mixed)
    assert len(sorted(mixed, key=lambda v: instant_sort_key(v, -1))) == len(mixed)


# ------------------------------------------- the counter-case: nothing moves
@pytest.mark.parametrize("seed", range(8))
def test_an_all_utc_ledger_replays_in_exactly_the_order_the_text_sort_gave(
        ledger, seed):
    """The change must be a no-op on every ledger the bot has ever written. For
    a ledger spelled in one offset the text order IS chronological (``'+'``
    0x2B sorts before ``'.'`` 0x2E, so ``HH:MM:SS+00:00`` precedes
    ``HH:MM:SS.ffffff+00:00``); ties fall to ``fill_id`` in both. Random stamps
    with and without microseconds, several to a second, are replayed through the
    three readers and compared with the SQL order they replaced."""
    rng = random.Random(seed)
    base = dt.datetime(2026, 9, 14, 13, 30, tzinfo=dt.UTC)
    for i in range(40):
        at = base + dt.timedelta(seconds=rng.randrange(0, 600))
        if rng.random() < 0.5:
            at = at.replace(microsecond=rng.randrange(1, 999_999))
        qty = 1 if i % 2 == 0 else -1
        assert record_order(ledger, order(
            f"k{i:02d}", qty=qty, price=1.0 + (i % 5) / 10.0, limit=1.0,
            at=at, occ=f"TSLA2610{16 + (i % 3):02d}C00400000", fees=0.05))
    expected = _text_order_ids(ledger)
    assert len(expected) == 40

    assert [o for o, _k, _f in load_fills(ledger, strict=True)] == expected
    assert [r["order_id"] for r in fill_residuals(ledger)] == expected


def test_the_recorded_ledger_replays_in_the_order_the_text_sort_gave(ledger):
    """The same counter-case on the 93 fills actually recorded
    (``ledger_fills_2026-10-03.json``: 93 of 93 stamped ``+00:00``), so the
    claim "no event changes" is a measurement on real rows and not only on
    generated ones."""
    rows = json.loads(FIXTURE.read_text())
    assert len(rows) == 93
    assert all(r["filled_at"].endswith("+00:00") for r in rows)
    for i, r in enumerate(rows):
        assert record_order(ledger, order(
            f"fx{i:03d}", qty=int(r["qty"]), price=float(r["price"]),
            limit=float(r["price"]), venue=r["venue"] or "webull",
            at=dt.datetime.fromisoformat(r["filled_at"]), occ=r["occ"],
            fees=float(r["fees"])))
    expected = _text_order_ids(ledger)
    assert len(expected) == 93

    assert [o for o, _k, _f in load_fills(ledger, strict=True)] == expected
    assert [r["order_id"] for r in fill_residuals(ledger)] == expected


# ---------------------------------------------------- the fourth reader
@pytest.mark.parametrize("sell_first", [False, True],
                         ids=["buy_recorded_first", "sell_recorded_first"])
def test_the_backfill_replay_paired_a_sell_with_a_buy_from_its_future(
        ledger, sell_first):
    """``learning.backfill.replay_real_ledger`` paired FIFO off
    ``ORDER BY f.filled_at ASC``, with no ``fill_id`` tie-break at all. Mixed
    offsets put the sell ahead of the buy it closes, so the exit closed nothing
    and the buy was reported as a still-open position."""
    from tbot.learning.backfill import replay_real_ledger

    _book(ledger, buy_at=BUY_AT, sell_at=SELL_AT, sell_first=sell_first)
    # `strategy=""`: the orders here carry no strategy in their meta, and an
    # entry whose meta names none is "mine" for the empty string.
    trades = replay_real_ledger(ledger, strategy="")
    assert [(t.resolved, t.quantity, t.exit_price) for t in trades] == [
        (True, 1, 7.0)], (
        f"the sell did not close the buy: {trades} -- backfill still orders by "
        "the stamp's spelling")
