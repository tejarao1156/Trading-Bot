"""A test about something else went red because the host disk was nearly full.

The disk floor in ``DatabentoClient.billable`` reads the host's free space. Four
existing tests (the CLI's exit code on a vendor error, the arming check) buy
through a client with a cache directory. They passed on a roomy disk and failed
with "under the 15.0 GiB floor" when the host reported 2 GiB free.

``tests/conftest.py`` now replaces the floor's own reader for every test.
These two tests hold that in place: one proves a test that did not ask gets a
roomy disk whatever the host says, the other that the opt-out reaches the real
reader. Both state the host's free space themselves, so neither depends on it.
"""
from __future__ import annotations

from collections import namedtuple

import httpx
import pytest

from tbot.data import databento as dbmod
from tbot.data.databento import FREE_ENDPOINTS, DatabentoClient, DiskFloorRefused
from tbot.storage.db import connect, migrate

_Usage = namedtuple("usage", "total used free")
TWO_GIB = 2 * 1024**3
PARAMS = dbmod.timeseries_params("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m",
                                 "2026-09-16T13:30:00Z", "2026-09-16T20:00:00Z",
                                 stype_in="parent")


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _client(conn, tmp_path):
    def get(endpoint, params):
        req = httpx.Request("GET", f"https://hist.databento.com/v0/{endpoint}")
        if endpoint == "metadata.get_cost":
            return httpx.Response(200, json=1.0, request=req)
        if endpoint in FREE_ENDPOINTS:
            return httpx.Response(200, json=[], request=req)
        return httpx.Response(200, content=b"x" * 100, request=req)

    c = DatabentoClient(conn, budget_usd=10.0, key="db-test",
                        cache_dir=tmp_path / "cache")
    c._get = get
    return c


def test_a_databento_test_read_the_hosts_free_disk_space(
        conn, tmp_path, monkeypatch):
    """The host says 2 GiB free. A test that is not about the floor must not care."""
    monkeypatch.setattr("shutil.disk_usage", lambda _p: _Usage(10**13, 10**13, TWO_GIB))
    body = _client(conn, tmp_path).billable("timeseries.get_range", **PARAMS)
    assert body == b"x" * 100


def test_the_opt_out_reaches_the_real_reader(
        conn, tmp_path, monkeypatch, real_disk_floor):
    """With ``real_disk_floor`` the same host disk is read, and the floor refuses."""
    monkeypatch.setattr("shutil.disk_usage", lambda _p: _Usage(10**13, 10**13, TWO_GIB))
    with pytest.raises(DiskFloorRefused):
        _client(conn, tmp_path).billable("timeseries.get_range", **PARAMS)
