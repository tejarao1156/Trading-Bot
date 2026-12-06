"""A compressed cache file the vendor client could not see was bought again.

LEARNING-LOOP T2.1. Downloads are stored compressed, because a full-chain
session is about 225 MB of CSV and the disk is the tighter limit. The cache
lookup in :class:`tbot.data.databento.DatabentoClient` only knew the plain
``.bin`` name. A cached query stored as ``.bin.gz`` was a miss, so the same
query was priced, reserved, requested and billed a second time.

Four things are pinned here, each named after the mistake it stops:

* a query cached in either form is found, and nothing reaches the vendor;
* an already-bought query keeps its fingerprint, because the fingerprint is the
  cache key and the ledger's key, and a changed one strands every file on disk;
* no request parameter is added;
* a cache file that cannot be read is an error, not a miss, because a miss
  spends money.

Everything runs on ``tmp_path``. No test here reads the operator's cache.
"""
from __future__ import annotations

import gzip
from pathlib import Path

import httpx
import pytest

from tbot.data import databento as dbmod
from tbot.data.databento import (
    FREE_ENDPOINTS,
    DatabentoClient,
    DatabentoUnavailable,
    _fingerprint,
    timeseries_params,
)
from tbot.storage.db import connect, migrate

ENDPOINT = "timeseries.get_range"

PARAMS = dict(dataset="OPRA.PILLAR", symbols="TSLA.OPT", schema="cbbo-1m",
              start="2026-09-16T13:30", end="2026-09-16T13:42",
              stype_in="parent")


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


class _Recorder:
    """Stands in for the network and remembers whether it was reached."""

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


def _client(conn, rec, cache: Path, **kw):
    c = DatabentoClient(conn, budget_usd=10.0, key="db-test", cache_dir=cache, **kw)
    c._get = rec
    return c


def _spend_rows(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM databento_spend").fetchone()[0]


# ------------------------------------------------------- found in either form
def test_a_compressed_cache_file_was_not_found_so_the_query_was_bought_again(
        conn, tmp_path):
    """The cached query is stored as ``.bin.gz``; the repeat must be free.

    Nothing may reach the vendor, not even the free price check, and the ledger
    must not gain a row.
    """
    cache = tmp_path / "cache"
    rec = _Recorder()
    c = _client(conn, rec, cache)
    plain = c._path(ENDPOINT, PARAMS)
    twin = plain.with_name(plain.name + dbmod.COMPRESSED_SUFFIX)
    twin.write_bytes(gzip.compress(b"BODY-FROM-DISK"))

    got = c.billable(ENDPOINT, **PARAMS)

    assert got == b"BODY-FROM-DISK"
    assert rec.calls == [], "a cached query reached the vendor again"
    assert _spend_rows(conn) == 0


def test_a_plain_cache_file_is_still_found(conn, tmp_path):
    """The three sessions already on disk are plain ``.bin``. They stay found."""
    cache = tmp_path / "cache"
    rec = _Recorder()
    c = _client(conn, rec, cache)
    c._path(ENDPOINT, PARAMS).write_bytes(b"PLAIN-BODY")

    assert c.billable(ENDPOINT, **PARAMS) == b"PLAIN-BODY"
    assert rec.calls == []
    assert _spend_rows(conn) == 0


def test_an_empty_plain_file_did_not_hide_the_compressed_one(conn, tmp_path):
    """A zero-byte ``.bin`` is a miss, as before; the compressed twin still counts."""
    cache = tmp_path / "cache"
    rec = _Recorder()
    c = _client(conn, rec, cache)
    plain = c._path(ENDPOINT, PARAMS)
    plain.write_bytes(b"")
    plain.with_name(plain.name + dbmod.COMPRESSED_SUFFIX).write_bytes(
        gzip.compress(b"FROM-THE-TWIN"))

    assert c.billable(ENDPOINT, **PARAMS) == b"FROM-THE-TWIN"
    assert rec.calls == []


def test_a_new_download_is_stored_compressed_and_the_repeat_is_free(
        conn, tmp_path):
    """The purchase stores ``.bin.gz``, never a plain 225 MB file beside it."""
    cache = tmp_path / "cache"
    body = b"ts_recv,ts_event\n" * 5000
    rec = _Recorder(body=body)
    c = _client(conn, rec, cache)

    first = c.billable(ENDPOINT, **PARAMS)
    second = c.billable(ENDPOINT, **PARAMS)

    plain = c._path(ENDPOINT, PARAMS)
    twin = plain.with_name(plain.name + dbmod.COMPRESSED_SUFFIX)
    assert first == second == body
    assert twin.is_file() and not plain.exists()
    assert twin.stat().st_size < len(body) / 4, "the stored file was not compressed"
    assert len(rec.billable_calls) == 1, "the cached repeat reached the network"
    assert _spend_rows(conn) == 1
    assert [p.name for p in cache.iterdir()] == [twin.name], (
        "a temporary or plain file was left beside the cache file")


def test_a_damaged_compressed_cache_file_was_bought_again_instead_of_refused(
        conn, tmp_path):
    """Treating an unreadable cache file as a miss spends money to hide a fault.

    A truncated or corrupt file is raised on, by name, and nothing is bought.
    """
    cache = tmp_path / "cache"
    rec = _Recorder()
    c = _client(conn, rec, cache)
    plain = c._path(ENDPOINT, PARAMS)
    twin = plain.with_name(plain.name + dbmod.COMPRESSED_SUFFIX)

    twin.write_bytes(b"this is not gzip at all")
    with pytest.raises(DatabentoUnavailable, match=twin.name):
        c.billable(ENDPOINT, **PARAMS)

    twin.write_bytes(gzip.compress(b"A" * 100_000)[:-30])      # cut short
    with pytest.raises(DatabentoUnavailable, match=twin.name):
        c.billable(ENDPOINT, **PARAMS)

    assert rec.calls == []
    assert _spend_rows(conn) == 0


def test_the_vendor_cache_and_the_reader_agree_on_the_compressed_name(
        conn, tmp_path):
    """The two modules cannot import each other, so the suffix is written twice.

    A client that stored ``.bin.gz`` and a reader that globbed ``.bin.gzip``
    would each pass their own tests. This is the seam: what the client stores,
    the loader discovers and reads.
    """
    from tbot.research import opra_cache

    assert dbmod.COMPRESSED_SUFFIX == opra_cache.COMPRESSED_SUFFIX

    header = opra_cache.CBBO_HEADER
    row = ("1789133460000000000,18446744073709551615,193,30,7,N,"
           "9223372036854775807,0,192,980000000,1000000000,10,10,24,24")
    body = (header + "\n" + row + "\n").encode()
    cache = tmp_path / "cache"
    c = _client(conn, _Recorder(body=body), cache)
    c.billable(ENDPOINT, **PARAMS)

    found = opra_cache.discover(cache)
    assert [s.schema for s in found] == ["cbbo-1m"]
    quote, = list(opra_cache.iter_minute_quotes(found[0].path))
    assert quote.instrument_id == 7 and quote.bid == pytest.approx(0.98)


# ----------------------------------------------------- the key never changes
def test_the_fingerprint_of_an_already_bought_query_changed():
    """The fingerprint names the file on disk and the row in the ledger.

    Change how it is computed and every query already bought is a miss: the
    next run pays for all of it again. What each value is, exactly:

    * ``432bc30f...`` is a real purchase's shape: the zone-less stamps the first
      six ledger rows carry, from before ``timeseries_params`` required a zone.
    * ``f9f6db5d...`` is a real purchase from after that fix, a ``+00:00`` row
      (ledger row 8). The reviewer confirmed the prefix against the ledger. The
      parameters below, and the full value, were found by reproducing that
      prefix, not by reading the ledger: a different parameter set that shares
      those eight digits is possible but not plausible.
    * ``b2cd92e7...`` and ``0ed4209c...`` are not purchases. They are what the
      code produced for two typical queries before compression existed, kept so
      a change to the hash shows up on a bar pull and a quote pull as well.
    """
    old_style = {"dataset": "OPRA.PILLAR", "symbols": "TSLA.OPT",
                 "schema": "cbbo-1m", "start": "2026-09-16T13:30",
                 "end": "2026-09-16T20:00", "stype_in": "parent",
                 "encoding": "csv"}
    assert _fingerprint(ENDPOINT, old_style) == "432bc30f7e06065ca40a105a3aaefff3"

    row_8 = {"dataset": "OPRA.PILLAR", "symbols": "TSLA.OPT",
             "schema": "definition", "start": "2026-08-24T00:00:00+00:00",
             "end": "2026-08-29T00:00:00+00:00", "stype_in": "parent",
             "encoding": "csv"}
    assert _fingerprint(ENDPOINT, row_8) == "f9f6db5d2a471e7f7affd6079c67ddf5"
    assert timeseries_params("OPRA.PILLAR", "TSLA.OPT", "definition",
                             "2026-08-24T00:00:00Z", "2026-08-29T00:00:00Z",
                             stype_in="parent") == row_8

    quotes = timeseries_params("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m",
                               "2026-09-16T13:30:00Z", "2026-09-16T20:00:00Z",
                               stype_in="parent")
    assert _fingerprint(ENDPOINT, quotes) == "b2cd92e777bfd1c426eb413c12b05dfe"

    bars = timeseries_params("XNAS.ITCH", "TSLA", "ohlcv-1m",
                             "2026-09-11", "2026-09-12", stype_in="raw_symbol")
    assert _fingerprint(ENDPOINT, bars) == "0ed4209c0648f4dfc9e38330ce5d5edf"


def test_the_plain_cache_name_of_an_already_bought_query_changed(conn, tmp_path):
    """``<endpoint>.<fingerprint>.bin``: the name the three real files carry."""
    c = _client(conn, _Recorder(), tmp_path / "cache")
    quotes = timeseries_params("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m",
                               "2026-09-16T13:30:00Z", "2026-09-16T20:00:00Z",
                               stype_in="parent")
    assert c._path(ENDPOINT, quotes).name == (
        "timeseries.get_range.b2cd92e777bfd1c426eb413c12b05dfe.bin")


def test_a_request_parameter_was_added_to_a_query_already_bought(conn, tmp_path):
    """Compression is local. The vendor sees the same request it always saw.

    A new parameter changes the fingerprint, so this also guards the cache key.
    """
    rec = _Recorder()
    c = _client(conn, rec, tmp_path / "cache")
    params = timeseries_params("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m",
                               "2026-09-16T13:30:00Z", "2026-09-16T13:42:00Z",
                               stype_in="parent")
    assert set(params) == {"dataset", "symbols", "schema", "start", "end",
                           "stype_in", "encoding"}
    c.billable(ENDPOINT, **params)
    sent = next(p for e, p in rec.calls if e == ENDPOINT)
    assert sent == params
