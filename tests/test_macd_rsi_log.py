"""The MACD/RSI strategy's durable state: fires taken today, the lots it opened, its last sale.

``tbot.shadow_learning.storage.macd_rsi_log.MacdRsiLog`` is one small JSON file that gates a position: the per-day
fires cap, the one-open-position rule, the cool-off after a sale, the signal it has already taken, and
the answer to "was this lot opened by THIS strategy?" that decides whether the indicator exit may sell
it. An in-memory flag is reset by exactly the event it exists to survive (a restart), and a lot matched
on the wrong key lets the indicator exit sell a position another strategy opened. These tests read the
log the way the application does: a fresh ``MacdRsiLog`` on the same path, the repository's own
``Position`` / ``Lot`` / ``Portfolio``, and a real migrated ledger written by ``record_order``.

Every test is named after the way it goes wrong, uses ``tmp_path`` for every file, touches no network,
and was proven by reinstating the defect in the source and watching the named test fail.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import types

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.market_calendar import ET
from tbot.risk.order import OrderIntent
from tbot.risk.portfolio import Lot, Portfolio, Position
from tbot.shadow_learning.storage import macd_rsi_log as log_module
from tbot.shadow_learning.storage.macd_rsi_log import MacdRsiLog
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order

DAY = dt.date(2026, 10, 16)
NEXT_DAY = dt.date(2026, 10, 17)
CALL = "TSLA261023C00450000"
PUT = "TSLA261023P00440000"
OTHER_CALL = "TSLA261030C00455000"
OTHER_PUT = "TSLA261030P00430000"
KEY = "2026-10-16T10:00:00-04:00|call"
KEY_2 = "2026-10-16T10:30:00-04:00|put"
T1 = dt.datetime(2026, 10, 16, 10, 5, tzinfo=ET)
T2 = T1 + dt.timedelta(minutes=40)
T3 = T1 + dt.timedelta(minutes=90)
AN_UNREACHABLE_CAP = 10_000
"""Far larger than any realistic fires-per-day cap: "already fired" must beat every cap."""


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "state" / "macd_rsi_log.json"


def entry(log: MacdRsiLog, *, occ: str = CALL, at: dt.datetime = T1, key: str = KEY,
          side: str = "call", qty: int = 1, day: dt.date = DAY) -> bool:
    return log.note_entry(day, signal_key=key, occ=occ, filled_at=at, side=side, qty=qty,
                          venue="simulator")


def held(occ: str, *fills: tuple[int, dt.datetime | None], quantity: int | None = None) -> Position:
    """A ``Position`` as the book builds one: a ``Lot`` per ``(quantity, filled_at)`` fill."""
    lots = tuple(Lot(q, 1.0, at, "simulator") for q, at in fills)
    total = sum(q for q, _ in fills) if quantity is None else quantity
    return Position(occ_symbol=occ, quantity=total, avg_cost=1.0,
                    opened_at=fills[0][1] if fills else None, lots=lots)


# --------------------------------------------------------------------------------------- restart
def test_the_fires_cap_did_not_survive_a_restart(path):
    """The cap, the taken signal, the lot and the sale all come back from the file after a restart."""
    first = MacdRsiLog(path)
    assert first.fires_on(DAY) == 0
    assert entry(first, qty=2) is True
    assert first.fires_on(DAY) == 1
    assert first.note_sale(DAY, CALL, T2) is True

    reborn = MacdRsiLog(path)                                    # the restart
    assert reborn.readable is True
    assert reborn.fires_on(DAY) == 1, "the fires count was lost across the restart"
    assert reborn.has_taken(DAY, KEY) is True, "the signal already taken was forgotten"
    assert reborn.has_taken(DAY, KEY_2) is False
    assert reborn.has_taken(NEXT_DAY, KEY) is False
    assert reborn.fires_on(NEXT_DAY) == 0
    assert reborn.last_sale_at() == T2, "the cool-off's last sale was forgotten"

    # The lot came back too: a second restart of an OPEN lot still reads it as this strategy's.
    other = MacdRsiLog(path)
    assert entry(other, occ=PUT, at=T3, key=KEY_2, side="put") is True
    again = MacdRsiLog(path)
    assert again.lot_side(held(PUT, (1, T3))) == "put"
    assert again.lot_side(held(CALL, (2, T1))) is None, "the sold lot came back open"


def test_a_log_with_no_path_raised_on_save():
    """A memory-only log (no file) works and simply does not persist."""
    log = MacdRsiLog()
    assert entry(log) is True
    assert log.fires_on(DAY) == 1
    assert log.note_sale(DAY, CALL, T2) is True
    assert log.last_sale_at() == T2


# ------------------------------------------------------------------------------- damage reads fired
@pytest.mark.parametrize("content", [
    pytest.param(b"{not json", id="garbage"),
    pytest.param(b"", id="empty-file"),
    pytest.param(b'{"days": {"2026-10-16": {"taken": {', id="truncated"),
    pytest.param(b"[]", id="a-list"),
    pytest.param(b'"text"', id="a-string"),
    pytest.param(b"null", id="null"),
    pytest.param(b'{"days": []}', id="days-not-an-object"),
    pytest.param(b'{"lots": 5}', id="lots-not-an-object"),
    pytest.param(b"\xff\xfe\x00\x01", id="not-text"),
])
def test_a_damaged_log_counted_as_no_fires(path, content):
    """Damage reads as already fired: a duplicate entry costs money, one lost observation does not."""
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    damaged = MacdRsiLog(path)
    assert damaged.readable is False
    assert damaged.fires_on(DAY) > AN_UNREACHABLE_CAP, "an unreadable log counted as no fires"
    assert damaged.fires_on(NEXT_DAY) > AN_UNREACHABLE_CAP
    assert damaged.lot_side(held(CALL, (1, T1))) is None
    assert damaged.last_sale_at() is None


def test_an_unreadable_log_path_counted_as_no_fires(path):
    """A path that cannot be read as a file (here, a directory) is damage too, not an exception."""
    path.mkdir(parents=True)
    damaged = MacdRsiLog(path)
    assert damaged.readable is False
    assert damaged.fires_on(DAY) > AN_UNREACHABLE_CAP


@pytest.mark.parametrize("days", [
    pytest.param({"2026-10-16": "oops"}, id="row-is-text"),
    pytest.param({"2026-10-16": None}, id="row-is-null"),
    pytest.param({"2026-10-16": 7}, id="row-is-a-number"),
    pytest.param({"2026-10-16": {"taken": []}}, id="taken-is-a-list"),
    pytest.param({"2026-10-16": {"taken": "x"}}, id="taken-is-text"),
])
def test_a_damaged_day_row_counted_as_no_fires(path, days):
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"days": days, "lots": {}}))
    log = MacdRsiLog(path)
    assert log.readable is True
    assert log.fires_on(DAY) > AN_UNREACHABLE_CAP, "a day row that is not a record counted as no fires"
    assert log.fires_on(NEXT_DAY) == 0, "the damage spread to a day that was never written"


def test_a_first_start_with_no_file_was_read_as_damage(path):
    """No file is a fresh start, not damage: nothing has fired."""
    fresh = MacdRsiLog(path)
    assert fresh.readable is True
    assert fresh.fires_on(DAY) == 0
    assert fresh.last_sale_at() is None
    assert fresh.open_position(Portfolio(starting_cash=1000.0)) is None


# ---------------------------------------------------------------------------------- the ledger seed
def placed(key: str, *, occ: str, qty: int, at: dt.datetime, meta: dict | None = None,
           price: float = 1.0, venue: str = "simulator") -> PlacedOrder:
    """One filled order and its single fill, as ``record_order`` receives them."""
    return PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key, status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[], quantity=abs(qty), limit_price=price, submitted_at=at,
                           meta=meta or {}),
        submitted_at=at,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.0, filled_at=at, venue=venue)],
        venue=venue)


def macd_meta(signal_key: str, side: str) -> dict:
    return {"strategy": "macd_rsi", "carried_by": "macd_rsi", "signal_key": signal_key,
            "macd_rsi": {"side": side}}


def sale_meta() -> dict:
    return {"exit": True, "reason": "target", "detail": "the target rule"}


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def book(ledger, key: str, **kw) -> None:
    assert record_order(ledger, placed(key, **kw)) is True


def test_a_fill_the_file_missed_was_lost_at_restart(ledger, path):
    """A crash between the fill and the file write is repaired from the ledger at the next start.

    The log file is missing every fill below (it was never written), and the ledger holds: a MACD/RSI
    call that was bought and sold, another strategy's put bought and sold LATER, a MACD/RSI put still
    open, and a buy with no strategy at all. Seeding must make the first and third lots, with their
    signals taken and the put's side read from its contract; close the first by its sale; and leave
    the other strategy's lot and sale out of it.
    """
    call_sold_at = T1 + dt.timedelta(minutes=35)
    book(ledger, "b-call", occ=CALL, qty=1, at=T1, meta=macd_meta(KEY, "call"))
    book(ledger, "b-drive", occ=PUT, qty=1, at=T1 + dt.timedelta(minutes=10),
         meta={"strategy": "opening_drive", "carried_by": "opening_drive", "signal_key": "drive-1"})
    book(ledger, "s-call", occ=CALL, qty=-1, at=call_sold_at, meta=sale_meta())
    book(ledger, "s-drive", occ=PUT, qty=-1, at=T1 + dt.timedelta(minutes=60), meta=sale_meta())
    book(ledger, "b-put", occ=OTHER_PUT, qty=2, at=T3, meta=macd_meta(KEY_2, "put"))
    book(ledger, "b-bare", occ=OTHER_CALL, qty=1, at=T3 + dt.timedelta(minutes=5), meta={})

    log = MacdRsiLog(path)
    assert log.fires_on(DAY) == 0, "the file the crash left already knew the fills"
    assert log.seed_from_ledger(ledger, strategy="macd_rsi") == 2

    assert log.fires_on(DAY) == 2
    assert log.has_taken(DAY, KEY) and log.has_taken(DAY, KEY_2)
    assert not log.has_taken(DAY, "drive-1"), "another strategy's entry counted as this one's"
    assert log.lot_side(held(OTHER_PUT, (2, T3))) == "put", "the open lot's side was not read from its contract"
    assert log.lot_side(held(CALL, (1, T1))) is None, "the sold lot was left open"
    assert log.lot_side(held(PUT, (1, T1 + dt.timedelta(minutes=10)))) is None, (
        "another strategy's lot became this strategy's")
    assert log.lot_side(held(OTHER_CALL, (1, T3 + dt.timedelta(minutes=5)))) is None
    assert log.last_sale_at() == call_sold_at, (
        "the cool-off was started by the sale of a lot this strategy never opened")

    # What the seed learned is on disk: the next process starts from the file alone.
    reborn = MacdRsiLog(path)
    assert reborn.fires_on(DAY) == 2 and reborn.last_sale_at() == call_sold_at
    assert reborn.lot_side(held(OTHER_PUT, (2, T3))) == "put"

    # Idempotent: seeding again adds nothing and writes nothing.
    on_disk = path.read_bytes()
    state = (json.dumps(log.days, sort_keys=True), json.dumps(log.lots, sort_keys=True))
    assert log.seed_from_ledger(ledger, strategy="macd_rsi") == 0
    assert (json.dumps(log.days, sort_keys=True), json.dumps(log.lots, sort_keys=True)) == state
    assert path.read_bytes() == on_disk

    # The strategy name is the one handed in, not a constant.
    assert MacdRsiLog().seed_from_ledger(ledger, strategy="some_other_strategy") == 0


def test_a_ledger_fill_was_filed_under_the_utc_date(ledger):
    """The fires cap is per EASTERN date: 21:30 Eastern on the 16th is the 17th in UTC."""
    late = dt.datetime(2026, 10, 17, 1, 30, tzinfo=dt.UTC)         # 21:30 Eastern on the 16th
    book(ledger, "late", occ=CALL, qty=1, at=late, meta=macd_meta("late-signal", "call"))
    log = MacdRsiLog()
    assert log.seed_from_ledger(ledger, strategy="macd_rsi") == 1
    assert log.fires_on(DAY) == 1, "the fill was filed under tomorrow's date"
    assert log.fires_on(NEXT_DAY) == 0
    assert log.has_taken(DAY, "late-signal") and not log.has_taken(NEXT_DAY, "late-signal")


def test_the_ledger_read_raised_into_the_start(tmp_path):
    """Seeding never raises: a ledger it cannot read leaves the log as its file had it."""
    bare = connect(tmp_path / "bare.sqlite3")
    try:
        log = MacdRsiLog()
        assert log.seed_from_ledger(bare, strategy="macd_rsi") == 0
        assert log.seed_from_ledger(None, strategy="macd_rsi") == 0
        assert log.fires_on(DAY) == 0
    finally:
        bare.close()


def test_a_sale_the_ledger_spelled_in_another_zone_was_replayed_before_its_buy(ledger):
    """Found by this file's author as a defect in ``seed_from_ledger`` (the ledger was read ORDER BY
    the stored TEXT): a sale spelled in Eastern ('11:30-04:00', 15:30 UTC) sorted before its own
    buy spelled in UTC ('15:00+00:00'), was replayed first, found no open lot and was dropped, so
    the lot stayed open and the cool-off's last sale was lost after a restart. Fixed by sorting on
    the instant; ``tests/test_the_ledger_was_ordered_by_spelling_not_by_instant.py`` is the
    repository's own record of the same mistake in another reader."""
    bought = dt.datetime(2026, 10, 16, 15, 0, tzinfo=dt.UTC)       # 11:00 Eastern
    sold = dt.datetime(2026, 10, 16, 11, 30, tzinfo=ET)            # 15:30 UTC, later by instant
    book(ledger, "b", occ=CALL, qty=1, at=bought, meta=macd_meta(KEY, "call"))
    book(ledger, "s", occ=CALL, qty=-1, at=sold, meta=sale_meta())
    log = MacdRsiLog()
    assert log.seed_from_ledger(ledger, strategy="macd_rsi") == 1
    assert log.last_sale_at() == sold, "the sale was replayed before the buy and lost"
    assert log.lot_side(held(CALL, (1, bought))) is None, "a sold lot was left open"


# ------------------------------------------------------------------------------------- lot matching
def test_a_lot_was_matched_by_a_timezone_spelling(path):
    """Lots are keyed by contract and INSTANT: the same moment in any zone is the same lot."""
    utc = dt.datetime(2026, 10, 16, 14, 5, tzinfo=dt.UTC)           # 10:05 Eastern
    eastern = utc.astimezone(ET)
    fixed = utc.astimezone(dt.timezone(dt.timedelta(hours=-4)))     # a plain offset, no zone rules
    log = MacdRsiLog(path)
    assert entry(log, at=utc) is True
    for spelling in (utc, eastern, fixed):
        assert log.lot_side(held(CALL, (1, spelling))) == "call", (
            f"the lot filled at {utc.isoformat()} was not found by {spelling.isoformat()}")
    assert MacdRsiLog(path).lot_side(held(CALL, (1, eastern))) == "call"

    # The same fill reported again under another spelling is the same lot, not a second signal.
    assert entry(log, at=eastern) is False
    assert entry(log, at=fixed) is False
    assert log.fires_on(DAY) == 1

    # Instants are matched, not wall clocks: 14:05 Eastern is 18:05 UTC, a different moment.
    assert log.lot_side(held(CALL, (1, dt.datetime(2026, 10, 16, 14, 5, tzinfo=ET)))) is None
    assert log.lot_side(held(CALL, (1, eastern + dt.timedelta(minutes=1)))) is None

    # And the other way round: recorded in Eastern, matched from UTC.
    log2 = MacdRsiLog(path.with_name("second.json"))
    assert entry(log2, occ=PUT, at=eastern, side="put") is True
    assert log2.lot_side(held(PUT, (1, utc))) == "put"


UNRECORDED = T3
"""A fill moment the log never saw: a lot some other strategy opened."""
NAIVE_T1 = T1.astimezone().replace(tzinfo=None)
"""T1 as this host's wall clock with the zone dropped: what a guessed local zone would match."""


def a_log_with_three_lots(path) -> MacdRsiLog:
    """Two call lots of CALL (T1, T2) and one put lot of PUT (T1), all recorded and open."""
    log = MacdRsiLog(path)
    assert entry(log, occ=CALL, at=T1, key=KEY, side="call") is True
    assert entry(log, occ=CALL, at=T2, key="second-call", side="call") is True
    assert entry(log, occ=PUT, at=T1, key=KEY_2, side="put") is True
    return log


@pytest.mark.parametrize(("build", "expected"), [
    pytest.param(lambda: held(CALL, (1, T1)), "call", id="recorded-call-lot"),
    pytest.param(lambda: held(PUT, (1, T1)), "put", id="recorded-put-lot"),
    pytest.param(lambda: held(CALL, (1, T1), (1, T2)), "call", id="two-recorded-lots"),
    pytest.param(lambda: held(CALL, (1, T1), (1, UNRECORDED)), None, id="second-lot-another-strategys"),
    pytest.param(lambda: held(CALL, (1, UNRECORDED), (1, T1)), None, id="first-lot-another-strategys"),
    pytest.param(lambda: held(CALL, (1, UNRECORDED)), None, id="only-lot-another-strategys"),
    pytest.param(lambda: held(OTHER_CALL, (1, T1)), None, id="same-moment-other-contract"),
    pytest.param(lambda: Position(occ_symbol="", quantity=1, lots=(Lot(1, 1.0, T1, "simulator"),)),
                 None, id="no-contract"),
    pytest.param(lambda: held(CALL, (1, NAIVE_T1)), None, id="naive-fill-time"),
    pytest.param(lambda: held(CALL, (1, None)), None, id="unknown-fill-time"),
    pytest.param(lambda: held(CALL, (1, T1), (1, None)), None, id="one-lot-unknown-fill-time"),
    pytest.param(lambda: held(CALL, (1, T1), quantity=0), None, id="flat"),
    pytest.param(lambda: held(CALL, (1, T1), quantity=-1), None, id="short"),
    pytest.param(lambda: Position(occ_symbol=CALL, quantity=1, opened_at=T1), "call",
                 id="no-lots-opened-at-recorded"),
    pytest.param(lambda: Position(occ_symbol=CALL, quantity=1, opened_at=UNRECORDED), None,
                 id="no-lots-opened-at-unrecorded"),
    pytest.param(lambda: Position(occ_symbol=CALL, quantity=1, opened_at=None), None,
                 id="no-lots-no-opened-at"),
    pytest.param(lambda: Position(occ_symbol=CALL, quantity=1, opened_at=NAIVE_T1), None,
                 id="no-lots-naive-opened-at"),
])
def test_the_indicator_exit_read_a_lot_another_strategy_opened(path, build, expected):
    """``lot_side`` answers only when EVERY lot of the position is this strategy's, open, and tz-aware.

    The indicator exit sells on a chart reading. Applied to a lot another strategy opened it would
    sell that strategy's position on this one's rule. Anything the log cannot positively match, by
    contract and fill instant, is "not mine": a missing, naive or unrecorded fill time, a short or
    flat quantity, a second lot nobody here recorded.
    """
    log = a_log_with_three_lots(path)
    assert log.lot_side(build()) == expected


@pytest.mark.parametrize(("build", "expected"), [
    pytest.param(lambda: held(CALL, (1, T1)), None, id="sold-lot"),
    pytest.param(lambda: held(CALL, (1, T1), (1, T2)), None, id="both-lots-sold"),
    pytest.param(lambda: Position(occ_symbol=CALL, quantity=1, opened_at=T1), None,
                 id="no-lots-sold"),
    pytest.param(lambda: held(PUT, (1, T1)), "put", id="another-contracts-lot-stays-open"),
])
def test_the_indicator_exit_read_a_lot_this_strategy_had_sold(path, build, expected):
    log = a_log_with_three_lots(path)
    assert log.note_sale(DAY, CALL, T3) is True
    assert log.lot_side(build()) == expected


def test_a_naive_fill_time_was_recorded_as_a_lot(path):
    """A fill or sale time with no zone is an error, not a guess at this host's zone.

    The naive stamp below is the right moment's wall clock on THIS host with the zone dropped, so a
    log that guessed local time would record a perfectly plausible lot. It must raise instead, and
    leave the lot book exactly as it was (a sale must not close a lot on a guessed time either).
    """
    naive = T1.astimezone().replace(tzinfo=None)
    log = MacdRsiLog(path)
    with pytest.raises(ValueError, match="timezone-aware"):
        entry(log, at=naive)
    assert log.fires_on(DAY) == 0 and log.lots == {}
    assert not path.exists(), "a naive entry reached the file"

    assert entry(log, at=T1) is True
    on_disk = path.read_bytes()
    with pytest.raises(ValueError, match="timezone-aware"):
        log.note_sale(DAY, CALL, naive)
    assert log.last_sale_at() is None
    assert log.lot_side(held(CALL, (1, T1))) == "call", "a sale on a naive time closed the lot"
    assert path.read_bytes() == on_disk


def test_the_indicator_exit_read_lots_that_disagree_about_the_side(path):
    """Recorded lots that disagree about the side give no answer: one is not chosen."""
    log = MacdRsiLog(path)
    assert entry(log, at=T1, key=KEY, side="call") is True
    assert entry(log, at=T2, key="second", side="put") is True
    assert log.lot_side(held(CALL, (1, T1))) == "call"
    assert log.lot_side(held(CALL, (1, T2))) == "put"
    assert log.lot_side(held(CALL, (1, T1), (1, T2))) is None, "two lots disagreed and one was chosen"


def test_the_indicator_exit_read_a_side_that_is_not_call_or_put(path):
    log = MacdRsiLog(path)
    assert entry(log, occ=PUT, at=T1, key="odd", side="long") is True
    assert log.lot_side(held(PUT, (1, T1))) is None, "a side that is not call or put was returned"


# ------------------------------------------------------------------------------------- the cool-off
def test_a_sale_of_another_strategys_lot_started_the_cooloff(path):
    """``note_sale`` is this strategy's sale only when it holds an open lot of that contract."""
    log = MacdRsiLog(path)
    assert log.note_sale(DAY, CALL, T2) is False
    assert log.last_sale_at() is None
    assert not path.exists(), "a sale this strategy never made wrote the file"

    assert entry(log, occ=CALL, at=T1, key=KEY, side="call") is True
    on_disk = path.read_bytes()
    assert log.note_sale(DAY, PUT, T2) is False, "the sale of a contract it does not hold counted"
    assert log.last_sale_at() is None
    assert path.read_bytes() == on_disk, "a sale that was not this strategy's changed the file"

    assert log.note_sale(DAY, CALL, T2) is True
    assert log.last_sale_at() == T2
    assert path.read_bytes() != on_disk


def test_a_lot_already_sold_was_sold_again(path):
    """A sold lot is closed: a repeat report of the sale is not a second sale, a new lot opens afresh."""
    log = MacdRsiLog(path)
    assert entry(log, occ=CALL, at=T1, key=KEY, side="call") is True
    assert log.note_sale(DAY, CALL, T2) is True
    sold = path.read_bytes()
    assert log.note_sale(DAY, CALL, T3) is False, "a lot already sold was sold again"
    assert log.last_sale_at() == T2
    assert path.read_bytes() == sold

    # A new lot of the same contract opens again and its sale counts.
    assert entry(log, occ=CALL, at=T3, key="again", side="call") is True
    assert log.note_sale(DAY, CALL, T3 + dt.timedelta(minutes=10)) is True
    assert log.last_sale_at() == T3 + dt.timedelta(minutes=10)


def test_the_last_sale_was_not_the_latest_one(path):
    """``last_sale_at`` is the latest sale across days, in process and after a restart."""
    mon, tue, wed = dt.date(2026, 10, 12), dt.date(2026, 10, 13), dt.date(2026, 10, 14)
    mon_at = dt.datetime(2026, 10, 12, 15, 30, tzinfo=ET)
    tue_at = dt.datetime(2026, 10, 13, 10, 30, tzinfo=ET)
    wed_at = dt.datetime(2026, 10, 14, 9, 40, tzinfo=ET)
    log = MacdRsiLog(path)
    # Days are created latest first (Wed, Mon, Tue), so in this process the latest sale is on the
    # FIRST day written and after a restart (the file is sorted by day) on the LAST one.
    for day, occ, at in ((wed, OTHER_CALL, wed_at), (mon, CALL, mon_at), (tue, PUT, tue_at)):
        assert entry(log, occ=occ, at=at - dt.timedelta(minutes=30), key=f"k-{day}", day=day) is True
    assert log.note_sale(wed, OTHER_CALL, wed_at) is True
    assert log.note_sale(mon, CALL, mon_at) is True
    assert log.note_sale(tue, PUT, tue_at) is True
    assert log.last_sale_at() == wed_at
    assert MacdRsiLog(path).last_sale_at() == wed_at


def test_an_earlier_sale_written_second_replaced_the_later_one(path):
    """Two sales on one day, the later written first: the day keeps the later one."""
    log = MacdRsiLog(path)
    assert entry(log, occ=CALL, at=T1, key=KEY) is True
    assert entry(log, occ=PUT, at=T1, key=KEY_2, side="put") is True
    assert log.note_sale(DAY, CALL, T3) is True
    assert log.note_sale(DAY, PUT, T2) is True
    assert log.last_sale_at() == T3, "an earlier sale written second replaced the later one"
    assert MacdRsiLog(path).last_sale_at() == T3


def test_a_naive_or_garbled_sale_stamp_became_the_last_sale(path):
    """A stamp in the file that is not an aware instant is skipped, never compared or returned."""
    path.parent.mkdir(parents=True)
    good = "2026-10-15T14:00:00+00:00"
    path.write_text(json.dumps({"days": {
        "2026-10-14": {"taken": {}, "last_sale_at": "2026-10-14T10:00:00"},       # naive
        "2026-10-13": {"taken": {}, "last_sale_at": "not a time"},                 # garbled
        "2026-10-12": {"taken": {}, "last_sale_at": 12345},                        # not text
        "2026-10-15": {"taken": {}, "last_sale_at": good},
        "2026-10-16": {"taken": {}},                                                # no sale
    }, "lots": {}}))
    log = MacdRsiLog(path)
    assert log.last_sale_at() == dt.datetime.fromisoformat(good)

    path.write_text(json.dumps({"days": {
        "2026-10-14": {"taken": {}, "last_sale_at": "2026-10-14T10:00:00"},
        "2026-10-13": {"taken": {}, "last_sale_at": "not a time"}}, "lots": {}}))
    assert MacdRsiLog(path).last_sale_at() is None


# ----------------------------------------------------------------------------------- idempotent fills
def test_a_signal_was_taken_twice_on_a_replayed_fill(path):
    """The same fill reported twice (a replay, a discovery) is one lot and one fire."""
    log = MacdRsiLog(path)
    assert entry(log, qty=2) is True
    assert entry(log, qty=2) is False
    assert log.fires_on(DAY) == 1
    assert len(json.loads(path.read_text())["lots"]) == 1
    assert MacdRsiLog(path).fires_on(DAY) == 1

    # A second, different fill (another moment) of another signal is its own lot and its own fire.
    assert entry(log, at=T2, key="next-signal") is True
    assert log.fires_on(DAY) == 2
    assert len(json.loads(path.read_text())["lots"]) == 2


def test_one_signal_filled_in_two_pieces_was_counted_as_two_fires(path):
    """The cap counts signals, not fills: a signal filled in two pieces is one fire with two lots."""
    log = MacdRsiLog(path)
    assert entry(log, at=T1, key=KEY, qty=1) is True
    assert entry(log, at=T1 + dt.timedelta(seconds=40), key=KEY, qty=1) is True
    assert log.fires_on(DAY) == 1
    assert len(json.loads(path.read_text())["lots"]) == 2
    assert log.lot_side(held(CALL, (1, T1), (1, T1 + dt.timedelta(seconds=40)))) == "call"


# ----------------------------------------------------------------------------------- durable writes
def test_the_log_wrote_a_half_file(path, monkeypatch):
    """The file is replaced whole: a save that cannot finish leaves the previous good file in place."""
    log = MacdRsiLog(path)
    assert entry(log) is True
    assert entry(log, occ=PUT, at=T2, key=KEY_2, side="put") is True
    assert [p.name for p in path.parent.iterdir()] == [path.name], "a temporary file was left behind"
    on_disk = json.loads(path.read_text())
    assert set(on_disk) == {"days", "lots"}
    assert on_disk["days"][DAY.isoformat()]["taken"].keys() == {KEY, KEY_2}
    assert len(on_disk["lots"]) == 2
    round_trip = MacdRsiLog(path)
    assert (round_trip.days, round_trip.lots) == (log.days, log.lots)

    def crash_before_the_rename(*_args, **_kwargs):
        raise OSError("the process died between the write and the rename")

    good = path.read_bytes()
    monkeypatch.setattr(log_module, "os", types.SimpleNamespace(
        fdopen=os.fdopen, fsync=os.fsync, replace=crash_before_the_rename))
    assert entry(log, occ=OTHER_CALL, at=T3, key="third", side="call") is True    # kept in memory
    assert path.read_bytes() == good, "a save that did not finish changed the file in place"
    survivor = MacdRsiLog(path)
    assert survivor.readable is True and survivor.fires_on(DAY) == 2

    # The next save that can finish writes everything, including the entry the failed save held.
    monkeypatch.setattr(log_module, "os", os)
    assert entry(log, occ=OTHER_PUT, at=T3 + dt.timedelta(minutes=5), key="fourth", side="put") is True
    final = MacdRsiLog(path)
    assert final.readable is True and final.fires_on(DAY) == 4


# ------------------------------------------------------------------------------- the book it is read in
def portfolio_with(*fills: tuple[str, int, dt.datetime]) -> Portfolio:
    book_ = Portfolio(starting_cash=10_000.0)
    for i, (occ, qty, at) in enumerate(fills):
        applied = book_.apply_fill(
            Fill(occ_symbol=occ, quantity=qty, price=1.0, fees=0.0, filled_at=at),
            fill_key=f"fill-{i}")
        assert applied is True
    return book_


def test_the_open_position_was_found_in_the_wrong_book(path):
    """``open_position`` names the open position THIS strategy opened, and nothing else in the book."""
    log = MacdRsiLog(path)
    assert log.open_position(Portfolio(starting_cash=1000.0)) is None, "a flat book had a position"

    assert entry(log, occ=CALL, at=T1) is True
    mine = portfolio_with((CALL, 1, T1))
    assert log.open_position(mine) == CALL

    # The strategy's lot is on record but the book is flat (sold): there is no open position.
    sold = portfolio_with((CALL, 1, T1), (CALL, -1, T2))
    assert log.open_position(sold) is None, "a closed position was reported open"

    # An open position this strategy did not open is not its position, even when it is the only one.
    theirs = portfolio_with((PUT, 1, T2))
    assert log.open_position(theirs) is None, "another strategy's position was taken for this one's"

    # With both in the book the other's comes first; the answer is still this strategy's.
    both = portfolio_with((PUT, 1, T2), (CALL, 1, T1))
    assert [p.occ_symbol for p in both.open_positions] == [PUT, CALL]
    assert log.open_position(both) == CALL

    # A lot the log has closed is not an open position, whatever the book still holds.
    assert log.note_sale(DAY, CALL, T3) is True
    assert log.open_position(mine) is None

    # Never raises: a book it cannot read is "no position".
    assert log.open_position(object()) is None
    assert log.open_position(None) is None
