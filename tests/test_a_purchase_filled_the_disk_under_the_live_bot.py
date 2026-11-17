"""A purchase must not fill the disk the live bot writes to.

LEARNING-LOOP T2.1. The cache sits on the same disk as the bot's database and
its logs. A full-chain session is about 225 MB of CSV and a backfill buys many.
With no check the Nth purchase fills the disk, and then the bot cannot write a
fill, a cycle record or a ledger row. The bill is already settled by then.

The guard sits where the money guard sits: inside
:meth:`tbot.data.databento.DatabentoClient.billable`, after the free price
check and before the reservation. A refusal is written to the ledger as a
``REFUSED`` row, like a refusal at the ceiling, and nothing is requested.

The free space is read by ``tbot.data.databento._free_bytes``, which calls
``shutil.disk_usage``. The suite replaces that reader for every other test
(``tests/conftest.py``), so no other test depends on how full the host disk is.
These tests are about the floor, so they opt out with the ``real_disk_floor``
fixture and replace ``shutil.disk_usage`` themselves.
"""
from __future__ import annotations

import datetime as dt
import math
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from tbot.data import databento as dbmod
from tbot.data.databento import (
    FREE_ENDPOINTS,
    BudgetExceeded,
    DatabentoClient,
    DiskFloorRefused,
    spent_usd,
    timeseries_params,
)
from tbot.storage.db import connect, migrate

pytestmark = pytest.mark.usefixtures("real_disk_floor")

ENDPOINT = "timeseries.get_range"
GIB = 1024**3
FLOOR = 15 * GIB
DAY = dbmod.SCHEMA_BYTES_PER_DAY["cbbo-1m"]

_Usage = namedtuple("usage", "total used free")


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


class _Disk:
    """A disk with a stated amount free. Remembers which path was asked about."""

    def __init__(self, free: int):
        self.free = free
        self.asked: list[Path] = []

    def __call__(self, path):
        self.asked.append(Path(path))
        return _Usage(10**13, 10**13 - self.free, self.free)


class _Recorder:
    def __init__(self, cost=1.0, body=b"x" * 100):
        self.cost, self.body = cost, body
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, endpoint, params):
        self.calls.append((endpoint, dict(params)))
        req = httpx.Request("GET", f"https://hist.databento.com/v0/{endpoint}")
        if endpoint == "metadata.get_cost":
            return httpx.Response(200, json=self.cost, request=req)
        if endpoint in FREE_ENDPOINTS:
            return httpx.Response(200, json=["OPRA.PILLAR"], request=req)
        return httpx.Response(200, content=self.body, request=req)

    @property
    def billable_calls(self):
        return [e for e, _ in self.calls if e not in FREE_ENDPOINTS]


def _client(conn, rec, tmp_path, *, cache=True, budget=10.0):
    c = DatabentoClient(conn, budget_usd=budget, key="db-test",
                        cache_dir=(tmp_path / "cache") if cache else None)
    c._get = rec
    return c


def _one_day(**over):
    return timeseries_params("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m",
                             "2026-09-16T13:30:00Z", "2026-09-16T20:00:00Z",
                             stype_in="parent", **over)


def _days(n: int):
    return timeseries_params("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m",
                             "2026-09-14T00:00:00Z",
                             f"2026-09-{14 + n}T00:00:00Z", stype_in="parent")


def _rows(conn):
    return conn.execute("SELECT * FROM databento_spend").fetchall()


# ------------------------------------------------------------ the named mistake
def test_a_purchase_filled_the_disk_under_the_live_bot(conn, tmp_path, monkeypatch):
    """15 GiB and a bit free; one session would leave less than 15 GiB.

    The purchase must be refused before the socket opens, with a reason, and
    nothing may be written to the cache.
    """
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + DAY // 2))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)

    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **_one_day())

    assert rec.billable_calls == [], "a download that fills the disk was requested"
    assert list((tmp_path / "cache").iterdir()) == []
    assert spent_usd(conn) == 0.0


def test_the_refusal_is_a_ledger_row_with_a_reason(conn, tmp_path, monkeypatch):
    """Recorded like a refusal at the ceiling: a ``REFUSED`` row, read from the table."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + DAY // 2))
    c = _client(conn, _Recorder(cost=2.0), tmp_path)

    with pytest.raises(DiskFloorRefused) as err:
        c.billable(ENDPOINT, **_one_day())

    assert "Nothing was requested" in str(err.value)
    row, = _rows(conn)
    assert row["state"] == "REFUSED"
    assert row["endpoint"] == ENDPOINT
    assert row["estimate_usd"] == pytest.approx(2.0)
    assert row["reserved_usd"] == pytest.approx(2.0 * dbmod.DEFAULT_MARGIN)
    assert row["settled_usd"] is None
    detail = row["detail"]
    assert "disk" in detail and "15.0 GiB" in detail


def test_a_disk_refusal_is_read_as_a_refusal_by_the_cli(conn, tmp_path, monkeypatch):
    """``databento_cli`` catches ``BudgetExceeded`` and exits 4 with the reason.

    The disk refusal is a subclass, so the operator sees "refused: ..." and not
    a traceback, without any change to the CLI.
    """
    assert issubclass(DiskFloorRefused, BudgetExceeded)
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR))
    c = _client(conn, _Recorder(), tmp_path)
    with pytest.raises(BudgetExceeded, match="free"):
        c.billable(ENDPOINT, **_one_day())


def test_a_refused_purchase_did_not_hold_any_budget(conn, tmp_path, monkeypatch):
    """The refusal comes before the reservation. A held row would count as spent."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR))
    c = _client(conn, _Recorder(cost=3.0), tmp_path)
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **_one_day())
    assert [r["state"] for r in _rows(conn)] == ["REFUSED"]
    assert spent_usd(conn) == 0.0


# ------------------------------------------------------------- the boundary
def test_a_purchase_that_leaves_exactly_the_floor_is_allowed(
        conn, tmp_path, monkeypatch):
    """"Under 15 GiB" refuses; exactly 15 GiB is not under."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + DAY))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    c.billable(ENDPOINT, **_one_day())
    assert len(rec.billable_calls) == 1


def test_a_purchase_one_byte_under_the_floor_is_refused(conn, tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + DAY - 1))
    c = _client(conn, _Recorder(), tmp_path)
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **_one_day())


def test_the_estimate_grows_with_the_days_in_the_window(conn, tmp_path, monkeypatch):
    """A request spanning three days is sized as three sessions, not one."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + 2 * DAY + DAY // 2))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)

    c.billable(ENDPOINT, **_days(2))            # needs 2 * DAY: fits
    assert len(rec.billable_calls) == 1
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **_days(3))        # needs 3 * DAY: does not
    assert len(rec.billable_calls) == 1


def test_the_floor_is_read_from_the_disk_the_cache_lives_on(
        conn, tmp_path, monkeypatch):
    disk = _Disk(10**13)
    monkeypatch.setattr("shutil.disk_usage", disk)
    c = _client(conn, _Recorder(), tmp_path)
    c.billable(ENDPOINT, **_one_day())
    assert disk.asked and disk.asked[0] == tmp_path / "cache"


# ------------------------------------------------------ unknown is not zero
@pytest.mark.parametrize("start,end", [
    ("not a time", "2026-09-16T20:00:00Z"),
    ("2026-09-16T13:30:00Z", ""),
    ("2026-09-16T20:00:00Z", "2026-09-16T13:30:00Z"),    # ends before it starts
])
def test_a_window_that_cannot_be_sized_is_refused_not_assumed_small(
        conn, tmp_path, monkeypatch, start, end):
    """No window, no size. A guessed size is an invented one."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(10**13))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    params = {**_one_day(), "start": start, "end": end}

    with pytest.raises(DiskFloorRefused, match="cannot size"):
        c.billable(ENDPOINT, **params)

    assert rec.billable_calls == []
    row, = _rows(conn)
    assert row["state"] == "REFUSED" and "cannot size" in row["detail"]


def test_a_bare_date_window_is_sized(conn, tmp_path, monkeypatch):
    """``2026-09-11`` to ``2026-09-12`` is the form the bar pulls use."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(10**13))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    params = timeseries_params("XNAS.ITCH", "TSLA", "ohlcv-1m",
                               "2026-09-11", "2026-09-12", stype_in="raw_symbol")
    c.billable(ENDPOINT, **params)
    assert len(rec.billable_calls) == 1


# ---------------------------------------------------- what the floor must not stop
def test_a_cached_repeat_is_not_refused_on_a_full_disk(conn, tmp_path, monkeypatch):
    """A cache hit writes nothing and costs nothing, so the floor does not apply."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(10**13))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    c.billable(ENDPOINT, **_one_day())

    monkeypatch.setattr("shutil.disk_usage", _Disk(0))
    again = c.billable(ENDPOINT, **_one_day())

    assert again == b"x" * 100
    assert len(rec.billable_calls) == 1


def test_a_client_with_no_cache_directory_writes_nothing_and_is_not_floored(
        conn, tmp_path, monkeypatch):
    """Without ``cache_dir`` this class stores nothing. The CLI always sets one."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(0))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path, cache=False)
    c.billable(ENDPOINT, **_one_day())
    assert len(rec.billable_calls) == 1


def test_the_money_ceiling_still_refuses_when_the_disk_is_fine(
        conn, tmp_path, monkeypatch):
    """Both guards still hold. A purchase over the ceiling is not bought."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(10**13))
    rec = _Recorder(cost=50.0)
    c = _client(conn, rec, tmp_path, budget=10.0)
    with pytest.raises(BudgetExceeded) as err:
        c.billable(ENDPOINT, **_one_day())
    assert not isinstance(err.value, DiskFloorRefused)
    assert rec.billable_calls == []


def test_the_floor_is_fifteen_gibibytes():
    """15 GiB, the larger reading of "15 GB", so a refusal errs on the safe side."""
    assert dbmod.DISK_FLOOR_BYTES == 15 * 1024**3


# ----------------------------------------------- the size is per schema (S1)
def test_the_size_table_was_built_from_the_ledger_maxima_with_a_margin():
    """Bytes a day, per schema, from what the ledger recorded as received.

    ``bytes_received`` in ``databento_spend``, read 17 Nov 2026 by the reviewer.
    ``cbbo-1m``: 44 single-day pulls, mean 232 MB, largest 376.6 MB.
    ``definition``: mean 3.0 MB, largest 4.9 MB. ``ohlcv-1m``: pulls of 730 and
    2,208 calendar days were 40.7 MB and 110.8 MB; the larger bytes a day is
    used. Each is multiplied by 1.25, the margin the money reservation uses.
    """
    table = dbmod.SCHEMA_BYTES_PER_DAY
    assert set(table) == {"cbbo-1m", "definition", "ohlcv-1m"}
    assert table["cbbo-1m"] == math.ceil(376_600_000 * 1.25) == 470_750_000
    assert table["definition"] == math.ceil(4_900_000 * 1.25) == 6_125_000
    assert table["ohlcv-1m"] == math.ceil(
        max(40_700_000 / 730, 110_800_000 / 2208) * 1.25)


def test_a_cbbo_day_was_sized_below_the_largest_day_the_ledger_recorded(
        conn, tmp_path, monkeypatch):
    """11 of 44 single-day pulls were over the old 300 MB. None may pass the new figure.

    The edge is exact: free space of the floor plus 376.6 MB x 1.25 buys one day,
    and one byte less does not.
    """
    need = math.ceil(376_600_000 * 1.25)
    assert need == DAY
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + need))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    c.billable(ENDPOINT, **_one_day())
    assert len(rec.billable_calls) == 1

    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + need - 1))
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **{**_one_day(), "end": "2026-09-16T20:00:01Z"})


def _bars(days: int):
    start = dt.date(2024, 9, 12)
    return timeseries_params("XNAS.ITCH", "TSLA", "ohlcv-1m", start.isoformat(),
                             (start + dt.timedelta(days=days)).isoformat(),
                             stype_in="raw_symbol")


@pytest.mark.parametrize("days,received", [(730, 40_700_000), (2208, 110_800_000)])
def test_the_two_real_ohlcv_pulls_were_sized_in_hundreds_of_gigabytes(
        conn, tmp_path, monkeypatch, days, received):
    """The ledger holds two real bar pulls, of 730 and 2,208 calendar days.

    They were 40.7 MB and 110.8 MB. Sized as 300 MB a day they were 219 GB and
    662 GB, and a host with any normal free space refused both. Now both pass,
    and the estimate is not below what the ledger measured.
    """
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + 2 * GIB))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    c.billable(ENDPOINT, **_bars(days))
    assert len(rec.billable_calls) == 1

    # Not below the measured size: the same pull is refused when the free space
    # is the floor plus the measured bytes, minus one.
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + received - 1))
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **{**_bars(days), "end": (
            dt.date(2024, 9, 12) + dt.timedelta(days=days + 1)).isoformat()})


def test_a_definition_pull_is_sized_from_the_definition_figure(
        conn, tmp_path, monkeypatch):
    five_days = timeseries_params("OPRA.PILLAR", "TSLA.OPT", "definition",
                                  "2026-08-24T00:00:00Z", "2026-08-29T00:00:00Z",
                                  stype_in="parent")
    need = math.ceil(5 * 4_900_000 * 1.25)
    assert need == 5 * dbmod.SCHEMA_BYTES_PER_DAY["definition"]
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + need))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    c.billable(ENDPOINT, **five_days)
    assert len(rec.billable_calls) == 1

    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR + need - 1))
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **{**five_days, "end": "2026-08-29T00:00:01Z"})


@pytest.mark.parametrize("schema", ["statistics", "trades", "mbp-1", "", None])
def test_a_schema_with_no_stated_size_is_refused_as_cannot_size(
        conn, tmp_path, monkeypatch, schema):
    """An unknown schema has no size. A guessed one is an invented one.

    Refused with a ledger row that names the schema, even on a host with all
    the disk in the world, and nothing is requested.
    """
    monkeypatch.setattr("shutil.disk_usage", _Disk(10**13))
    rec = _Recorder()
    c = _client(conn, rec, tmp_path)
    params = {**_one_day(), "schema": schema}

    with pytest.raises(DiskFloorRefused, match="cannot size"):
        c.billable(ENDPOINT, **params)

    assert rec.billable_calls == []
    row, = _rows(conn)
    assert row["state"] == "REFUSED"
    assert "cannot size" in row["detail"] and repr(schema) in row["detail"]
    assert spent_usd(conn) == 0.0


# --------------------------------------------- the refusal row is locked (S4)
def test_a_disk_refusal_was_written_outside_the_write_lock(
        conn, tmp_path, monkeypatch):
    """``_reserve`` and ``_settle`` write under ``write_lock``. So does this.

    The lock is process-wide and re-entrant. Without it a refusal row could
    interleave with another thread's reservation on the shared connection.
    """
    held = {"now": False, "at_insert": None}

    @contextmanager
    def recording_lock():
        held["now"] = True
        try:
            yield
        finally:
            held["now"] = False

    monkeypatch.setattr(dbmod, "write_lock", recording_lock)
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR))
    c = _client(conn, _Recorder(), tmp_path)
    real_insert = c._insert_refused

    def watching_insert(row, detail):
        held["at_insert"] = held["now"]
        return real_insert(row, detail)

    monkeypatch.setattr(c, "_insert_refused", watching_insert)
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **_one_day())
    assert held["at_insert"] is True


# ------------------------------------------ the summary tells them apart (N2)
def test_a_disk_refusal_was_counted_as_a_refusal_at_the_ceiling(
        conn, tmp_path, monkeypatch):
    """A refusal for disk is not a refusal for money, and the summary says which."""
    monkeypatch.setattr("shutil.disk_usage", _Disk(FLOOR))
    c = _client(conn, _Recorder(cost=2.0), tmp_path, budget=10.0)
    with pytest.raises(DiskFloorRefused):
        c.billable(ENDPOINT, **_one_day())

    summary = c.summary()
    assert summary.refused_disk == 1
    assert summary.refused == 0
    text = summary.describe()
    assert "1 refused for disk" in text
    assert "refused at the ceiling" not in text

    monkeypatch.setattr("shutil.disk_usage", _Disk(10**13))
    dear = _client(conn, _Recorder(cost=50.0), tmp_path, budget=10.0)
    with pytest.raises(BudgetExceeded):
        dear.billable(ENDPOINT, **{**_one_day(), "end": "2026-09-16T20:00:01Z"})
    both = dear.summary()
    assert (both.refused, both.refused_disk) == (1, 1)
    assert "1 refused at the ceiling" in both.describe()
    assert "1 refused for disk" in both.describe()


def test_the_floor_has_no_accounting_for_requests_in_flight():
    """Stated, not hidden: two fetches started together can both pass.

    Each reads the free space before either has written. The docstring says so,
    so nobody reads the floor as a lock.
    """
    doc = dbmod.DatabentoClient._check_disk_floor.__doc__
    assert "in flight" in doc and "both pass" in doc
