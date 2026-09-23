"""A vendor HTTP failure escaped the operator CLI as a raw traceback.

``databento_cli price`` and ``fetch`` caught ``DatabentoUnavailable`` and
``BudgetExceeded`` and nothing else. But ``DatabentoClient.free`` calls
``raise_for_status`` -- a 401 for a bad key, a 422 for a malformed range --
and ``_get`` raises ``httpx.ConnectError`` or ``httpx.TimeoutException`` when
the vendor is unreachable. Every one of those is an ``httpx.HTTPError``, and
every one left the CLI as a stack trace with no exit code chosen by this
module, where every other failure it knows about gets a message and a code.

The fix catches ``httpx.HTTPError`` in both subcommands and returns 5. It must
not change what ``billable`` does with the ledger: a request that failed after
it was reserved leaves its row ``RESERVED``, because whether the vendor served
it is unknown and unknown is not zero. The last test here holds that line.

**No money is at risk in this file.** ``DatabentoClient._get`` -- the only
socket in the module -- is replaced for every test, so nothing reaches the
vendor, and each ledger is a throwaway SQLite file under ``tmp_path``.
``TBOT_ALLOW_DATABENTO`` is set only inside ``monkeypatch`` for the ``fetch``
cases, and there the socket it would arm is the stub.
"""
import argparse

import httpx
import pytest

from tbot.data import databento as dbmod
from tbot.data import databento_cli as cli
from tbot.storage.db import connect

ARGS = argparse.Namespace(
    dataset="OPRA.PILLAR", symbols="TSLA.OPT", schema="cbbo-1m",
    stype_in="parent", start="2026-09-18T13:30:00Z",
    end="2026-09-18T20:00:00Z", out=None)


def _config(tmp_path) -> dict:
    return {"sqlite_path": str(tmp_path / "bot.db"), "data_dir": str(tmp_path),
            "databento_budget_usd": 10.0}


@pytest.fixture(autouse=True)
def _no_dotenv(monkeypatch):
    """``_open`` calls ``load_dotenv()``, which on the operator's machine reads
    real credentials into ``os.environ``. A test has no business doing that."""
    import tbot.storage.postgres as pg
    monkeypatch.setattr(pg, "load_dotenv", lambda *a, **k: 0)
    monkeypatch.delenv("DATABENTO_API_KEY", raising=False)


def _vendor_answers(monkeypatch, status: int) -> None:
    """The vendor replies, with a non-2xx status."""
    def fake_get(self, endpoint, params):
        req = httpx.Request("GET", f"{dbmod.HIST_BASE}/{endpoint}")
        return httpx.Response(status, request=req, json={"detail": "no"})
    monkeypatch.setattr(dbmod.DatabentoClient, "_get", fake_get)


def _vendor_unreachable(monkeypatch, exc_type=httpx.ConnectError) -> None:
    def fake_get(self, endpoint, params):
        req = httpx.Request("GET", f"{dbmod.HIST_BASE}/{endpoint}")
        raise exc_type("vendor unreachable", request=req)
    monkeypatch.setattr(dbmod.DatabentoClient, "_get", fake_get)


# ------------------------------------------------------------------- price
@pytest.mark.parametrize("status", [401, 422, 503])
def test_price_turns_a_vendor_error_status_into_exit_code_5(
        tmp_path, monkeypatch, capsys, status):
    _vendor_answers(monkeypatch, status)
    rc = cli._price(_config(tmp_path), ARGS)
    err = capsys.readouterr().err
    assert rc == 5
    assert "HTTPStatusError" in err and str(status) in err, err


@pytest.mark.parametrize("exc_type", [httpx.ConnectError, httpx.ReadTimeout])
def test_price_turns_an_unreachable_vendor_into_exit_code_5(
        tmp_path, monkeypatch, capsys, exc_type):
    _vendor_unreachable(monkeypatch, exc_type)
    rc = cli._price(_config(tmp_path), ARGS)
    err = capsys.readouterr().err
    assert rc == 5
    assert exc_type.__name__ in err, err


def test_price_reached_from_main_returns_5_rather_than_a_traceback(
        tmp_path, monkeypatch, capsys):
    """The operator's actual entry point, not the function behind it."""
    cfg = _config(tmp_path)
    monkeypatch.setattr(cli, "load_config", lambda *a, **k: cfg)
    _vendor_answers(monkeypatch, 401)
    rc = cli.main(["price", "--start", ARGS.start, "--end", ARGS.end])
    assert rc == 5
    assert "401" in capsys.readouterr().err


# ------------------------------------------------------------------- fetch
def test_fetch_turns_a_failed_price_check_into_exit_code_5_and_reserves_nothing(
        tmp_path, monkeypatch, capsys):
    """``get_cost`` fails before any reservation: the ledger stays empty."""
    monkeypatch.setenv("TBOT_ALLOW_DATABENTO", "1")
    _vendor_answers(monkeypatch, 422)
    cfg = _config(tmp_path)
    rc = cli._fetch(cfg, ARGS)
    assert rc == 5
    assert "HTTPStatusError" in capsys.readouterr().err
    conn = connect(cfg["sqlite_path"])
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM databento_spend").fetchone()[0] == 0
    finally:
        conn.close()


def test_fetch_returns_5_and_the_reservation_still_counts_as_spent(
        tmp_path, monkeypatch, capsys):
    """The price check succeeds, the reservation is written, then the data
    request dies. The CLI must exit cleanly *and* the row must stay RESERVED
    at the full margin: catching the error in the CLI is not licence to treat
    a request of unknown outcome as free. The operator is shown the ledger's
    own summary, which counts it."""
    monkeypatch.setenv("TBOT_ALLOW_DATABENTO", "1")
    monkeypatch.setattr(dbmod.DatabentoClient, "estimate_usd",
                        lambda self, **params: 2.0)
    _vendor_unreachable(monkeypatch, httpx.ReadTimeout)
    cfg = _config(tmp_path)
    rc = cli._fetch(cfg, ARGS)
    err = capsys.readouterr().err
    assert rc == 5
    assert "ReadTimeout" in err, err
    assert "$2.5000 unsettled (counted as spent)" in err, err
    conn = connect(cfg["sqlite_path"])
    try:
        rows = conn.execute(
            "SELECT state, reserved_usd, settled_usd FROM databento_spend"
        ).fetchall()
    finally:
        conn.close()
    assert [(r["state"], r["reserved_usd"], r["settled_usd"]) for r in rows] \
        == [("RESERVED", 2.5, 2.5)]


@pytest.mark.parametrize("second_estimate, expected_rc", [
    # $7.00 reserves $8.75. On an empty ledger that fits the $10 ceiling, so
    # only the $2.50 the failed request still holds can push it over.
    (7.0, 4),
    # $5.00 reserves $6.25: $2.50 + $6.25 = $8.75 fits, so it must go through.
    # The refusal above has to come from the ledger, not from the CLI having
    # become unable to fetch after a vendor error.
    (5.0, 0),
])
def test_a_vendor_error_does_not_free_its_reservation_so_the_ceiling_still_holds(
        tmp_path, monkeypatch, capsys, second_estimate, expected_rc):
    """The failed request's reservation must keep counting at the ceiling.

    Catching the HTTP error is the fix; releasing or zeroing the reservation
    while doing it would be the mistake that makes the ceiling advisory -- the
    vendor may have served the request, and unknown is not zero. So the
    operator runs ``fetch``, it dies after the reservation, and they run it
    again. The second run must be refused with exit code 4 exactly when the
    failed request's $2.50 is what tips it over, and allowed when it is not.

    Fails with the fix removed (the first run raises), with a clause that
    frees the reservation (the second run is allowed), and with an over-broad
    clause placed ahead of ``BudgetExceeded`` (the second run returns 5).
    """
    monkeypatch.setenv("TBOT_ALLOW_DATABENTO", "1")
    cfg = _config(tmp_path)
    estimates = iter([2.0, second_estimate])
    monkeypatch.setattr(dbmod.DatabentoClient, "estimate_usd",
                        lambda self, **params: next(estimates))

    # First run: priced at $2.00, reserved at $2.50, then the vendor times out.
    _vendor_unreachable(monkeypatch, httpx.ReadTimeout)
    assert cli._fetch(cfg, ARGS) == 5
    capsys.readouterr()

    # Second run: the vendor now answers. On a refusal the socket must never
    # open; on an allowed run it serves a body.
    opened = []

    def vendor_serves(self, endpoint, params):
        opened.append(endpoint)
        req = httpx.Request("GET", f"{dbmod.HIST_BASE}/{endpoint}")
        return httpx.Response(200, request=req, content=b"ts,bid,ask\n")
    monkeypatch.setattr(dbmod.DatabentoClient, "_get", vendor_serves)
    out = tmp_path / "range.csv"
    rc = cli._fetch(cfg, argparse.Namespace(**{**vars(ARGS), "out": str(out)}))
    err = capsys.readouterr().err
    assert rc == expected_rc, err

    conn = connect(cfg["sqlite_path"])
    try:
        states = [r["state"] for r in conn.execute(
            "SELECT state FROM databento_spend ORDER BY id").fetchall()]
    finally:
        conn.close()
    if expected_rc == 4:
        assert "refused" in err, err
        assert opened == [], "the socket opened past the ceiling"
        assert states == ["RESERVED", "REFUSED"]
        assert not out.exists()
    else:
        assert opened == ["timeseries.get_range"]
        assert states == ["RESERVED", "SETTLED"]
        assert out.read_bytes() == b"ts,bid,ask\n"
