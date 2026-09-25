"""REST3 survivor ``data-feeds#14``: arming was correct by line order alone.

``databento_cli._fetch`` checked ``allow_databento(os.environ)`` *before*
calling ``_open(config)``, which calls ``load_dotenv()`` and merges the
operator's ``.env`` into ``os.environ``. That ordering was correct on the day
it was written and stayed correct only because nothing ever reordered the two
statements or added a second path to ``DatabentoClient.billable`` that did not
go through the same check first. ``DatabentoClient.billable`` itself never
checked arming at all -- only the CLI's early return did -- so a caller that
built the client directly reached the vendor regardless of the environment,
and a caller that (by accident of a future edit) called ``_open`` before
checking would have read ``TBOT_ALLOW_DATABENTO`` from a process whose
``os.environ`` already carried whatever ``.env`` says, arming real spend from
a file alone on an unattended restart -- the exact failure mode this
repository already paid for once, for the venue adapter (``webull_armed``,
``app._WEBULL_ARMED_AT_START``).

The fix makes the property hold by construction:

* ``_open`` reads the verdict as its own first statement, in the same breath
  as the ``load_dotenv()`` call it must precede, so no caller can put the two
  the wrong way round -- only editing ``_open`` itself could.
* The verdict is threaded into ``DatabentoClient`` (``armed=``), and
  ``billable`` refuses with ``DatabentoUnavailable`` whenever it was built
  disarmed, so the guarantee lives at the one door regardless of what any
  caller, present or future, remembered to check.

Nothing here reaches the vendor: every ``_get`` is replaced, and every ledger
is a throwaway SQLite file under ``tmp_path``.
"""
from __future__ import annotations

import argparse
import os

import httpx
import pytest

from tbot.data import databento as dbmod
from tbot.data import databento_cli as cli
from tbot.data.databento import DatabentoClient, DatabentoUnavailable
from tbot.storage.db import connect, migrate

PARAMS = dict(dataset="OPRA.PILLAR", symbols="TSLA.OPT", schema="cbbo-1m",
              start="2026-09-16T13:30", end="2026-09-16T13:42",
              stype_in="parent")

ARGS = argparse.Namespace(
    dataset="OPRA.PILLAR", symbols="TSLA.OPT", schema="cbbo-1m",
    stype_in="parent", start="2026-09-18T13:30:00Z",
    end="2026-09-18T20:00:00Z", out=None)


def _config(tmp_path) -> dict:
    return {"sqlite_path": str(tmp_path / "bot.db"), "data_dir": str(tmp_path),
            "databento_budget_usd": 10.0}


class _Recorder:
    """Stands in for the vendor and remembers whether it was reached.

    Assigned to an *instance* attribute (``client._get = rec``), the same
    convention ``tests/test_databento_spend.py`` uses, so it is called as
    ``rec(endpoint, params)`` with no bound ``self``.
    """

    def __init__(self, cost: float = 1.0, body: bytes = b"x" * 10):
        self.cost, self.body = cost, body
        self.calls: list[str] = []

    def __call__(self, endpoint, params):
        self.calls.append(endpoint)
        req = httpx.Request("GET", f"{dbmod.HIST_BASE}/{endpoint}")
        if endpoint == "metadata.get_cost":
            return httpx.Response(200, json=self.cost, request=req)
        return httpx.Response(200, content=self.body, request=req)


def _vendor_serves(monkeypatch, calls: list[str], *, cost: float = 1.0,
                   body: bytes = b"ts,bid,ask\n") -> None:
    """The class-level equivalent of ``_Recorder``, for calls made inside
    ``databento_cli`` functions that construct their own client."""
    def fake_get(self, endpoint, params):
        calls.append(endpoint)
        req = httpx.Request("GET", f"{dbmod.HIST_BASE}/{endpoint}")
        if endpoint == "metadata.get_cost":
            return httpx.Response(200, json=cost, request=req)
        return httpx.Response(200, content=body, request=req)
    monkeypatch.setattr(dbmod.DatabentoClient, "_get", fake_get)


def _dotenv_would_merge_the_var(monkeypatch) -> None:
    """Stands in for the operator's real ``.env``, which carries
    ``TBOT_ALLOW_DATABENTO=1`` (``databento_cli.py`` docstring at audit
    time). ``monkeypatch.setenv`` inside the fake keeps the mutation scoped
    to this test, exactly as a real ``load_dotenv()`` would mutate
    ``os.environ`` for the life of the process."""
    import tbot.storage.postgres as pg

    def fake_load_dotenv(*a, **k):
        monkeypatch.setenv("TBOT_ALLOW_DATABENTO", "1")
        return 1
    monkeypatch.setattr(pg, "load_dotenv", fake_load_dotenv)


def _no_dotenv(monkeypatch) -> None:
    import tbot.storage.postgres as pg
    monkeypatch.setattr(pg, "load_dotenv", lambda *a, **k: 0)


# --------------------------------------------------------- _open's ordering
def test_open_reads_arming_before_its_own_load_dotenv_call(tmp_path, monkeypatch):
    """The named mistake: reading ``os.environ`` after ``load_dotenv()`` has
    already merged ``.env`` into it arms spend from a file alone.

    The host never set ``TBOT_ALLOW_DATABENTO``; only the fake ``.env`` would.
    ``_open`` must report ``armed=False`` regardless, because it reads the
    verdict *before* the merge -- not merely before whatever statement a
    caller happens to write next.
    """
    monkeypatch.delenv("TBOT_ALLOW_DATABENTO", raising=False)
    monkeypatch.delenv("DATABENTO_API_KEY", raising=False)
    _dotenv_would_merge_the_var(monkeypatch)

    conn, client, armed = cli._open(_config(tmp_path))
    try:
        # The fake `.env` really did merge -- otherwise the assertion below
        # would pass for the wrong reason, because nothing ever set the var.
        assert os.environ.get("TBOT_ALLOW_DATABENTO") == "1", (
            "the fake load_dotenv never ran, so this test proves nothing")
        assert armed is False, (
            "_open reported the host armed from a variable only `.env` set -- "
            "it read os.environ after load_dotenv() had already merged it in")
        assert client._armed is False, (
            "the client was not handed the same verdict _open computed, so "
            "billable() would still spend despite _open's correct answer")
    finally:
        conn.close()


def test_status_and_price_still_work_with_no_arming_state_at_all(tmp_path, monkeypatch):
    """Requirement zero, the other direction: subcommands that never spend
    must not be broken by a check that exists for the one that does.
    ``status`` and ``price`` never call ``billable``, so an unarmed host, or
    one where ``.env`` will eventually carry the key, must not stop them
    reading the ledger or pricing a query."""
    monkeypatch.delenv("TBOT_ALLOW_DATABENTO", raising=False)
    monkeypatch.delenv("DATABENTO_API_KEY", raising=False)
    _no_dotenv(monkeypatch)

    conn, client, armed = cli._open(_config(tmp_path))
    try:
        assert armed is False
        # `_status`'s and `_price`'s own read paths never touch `billable`,
        # so an unarmed, keyless client must still answer the ledger and the
        # free endpoint without raising.
        assert client.summary().budget_usd == 10.0
        client._get = _Recorder(cost=1.0)
        assert client.estimate_usd(**PARAMS) == 1.0
    finally:
        conn.close()


# ------------------------------------------------------- the client's door
def test_billable_refuses_a_client_built_disarmed(tmp_path):
    """The second half of the finding: ``billable`` never checked arming, so
    any caller that built ``DatabentoClient`` directly -- not merely one that
    reordered the CLI's two statements -- reached the vendor regardless of
    the environment. The one door for the ceiling must be the one door for
    arming too."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    try:
        rec = _Recorder(cost=1.0)
        client = DatabentoClient(conn, budget_usd=10.0, key="db-test",
                                 armed=False)
        client._get = rec
        with pytest.raises(DatabentoUnavailable, match="not armed"):
            client.billable("timeseries.get_range", **PARAMS)
        assert rec.calls == [], (
            "a disarmed client reached the vendor: arming is not enforced "
            "at the one door billable() is supposed to be")
        n, = conn.execute("SELECT COUNT(*) FROM databento_spend").fetchone()
        assert n == 0, "a disarmed refusal must not write a reservation row"
    finally:
        conn.close()


def test_billable_still_spends_when_armed_is_unspecified(tmp_path):
    """Requirement zero: every caller before this parameter existed
    constructed ``DatabentoClient`` with no ``armed`` argument at all
    (``tests/test_databento_spend.py``'s whole suite does). The new
    parameter must not turn every one of those into a refusal."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    try:
        rec = _Recorder(cost=1.0)
        client = DatabentoClient(conn, budget_usd=10.0, key="db-test")
        client._get = rec
        client.billable("timeseries.get_range", **PARAMS)
        assert "timeseries.get_range" in rec.calls, (
            "adding the armed parameter silently disarmed every caller that "
            "does not know about it")
    finally:
        conn.close()


# ------------------------------------------------------------- end to end
def test_fetch_refuses_a_key_that_only_dotenv_would_have_set(tmp_path, monkeypatch):
    """``fetch`` reached through its real entry point, not the unit-level
    check: the host never armed this process, and the fix must hold even
    though ``_fetch`` now calls ``_open`` -- which runs ``load_dotenv`` --
    before it prints anything."""
    monkeypatch.delenv("TBOT_ALLOW_DATABENTO", raising=False)
    monkeypatch.delenv("DATABENTO_API_KEY", raising=False)
    _dotenv_would_merge_the_var(monkeypatch)
    calls: list[str] = []
    _vendor_serves(monkeypatch, calls)

    rc = cli._fetch(_config(tmp_path), ARGS)
    assert rc == 3, "a .env-only TBOT_ALLOW_DATABENTO armed a real fetch"
    assert calls == [], "the vendor was reached despite the refusal"
    conn = connect(_config(tmp_path)["sqlite_path"])
    try:
        n, = conn.execute("SELECT COUNT(*) FROM databento_spend").fetchone()
        assert n == 0
    finally:
        conn.close()


def test_fetch_still_spends_when_the_host_itself_set_the_variable(tmp_path, monkeypatch):
    """Requirement zero, end to end: a host genuinely armed by
    ``launchctl setenv`` / an ``export`` -- not by ``.env`` -- must still be
    able to spend. The guard closes one door; it must not close both."""
    monkeypatch.setenv("TBOT_ALLOW_DATABENTO", "1")
    monkeypatch.delenv("DATABENTO_API_KEY", raising=False)
    _no_dotenv(monkeypatch)
    calls: list[str] = []
    _vendor_serves(monkeypatch, calls, cost=1.0)

    rc = cli._fetch(_config(tmp_path), ARGS)
    assert rc == 0, "a genuinely armed host was refused"
    assert "timeseries.get_range" in calls, (
        "the fix blocked a legitimately armed fetch from reaching the vendor")
