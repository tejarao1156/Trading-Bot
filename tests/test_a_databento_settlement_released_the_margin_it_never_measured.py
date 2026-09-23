"""Settling a request released the margin, and reported a ratio nobody measured.

``billable`` reserved ``estimate * DEFAULT_MARGIN`` and then, on success,
settled the row at ``estimate``. Databento returns no per-request charge, so
nothing had been measured: the settlement copied the estimate back into the
``settled_usd`` column. Two consequences, both found by the blind audit (REST
survivor 31) and both on the operator's real grant:

* The ceiling counted estimates, not charges, the moment a request settled.
  The margin exists because ``get_cost`` can under-price the bytes delivered,
  and settling handed that headroom back before anything proved it unneeded.
* ``summarise_spend`` divided the copied value by the estimate and printed
  ``estimates ran 1.00x`` -- a measurement that was never taken.

Measured on the live ledger, read-only, on 2026-09-23: all six rows are
``SETTLED`` with ``settled_usd == estimate_usd``, $1.9564 counted against the
$2.4455 their reservations held.
"""
from __future__ import annotations

import httpx
import pytest

from tbot.data.databento import (
    FREE_ENDPOINTS,
    BudgetExceeded,
    DatabentoClient,
    spent_usd,
    summarise_spend,
)
from tbot.storage.db import connect, migrate

PARAMS = {"dataset": "OPRA.PILLAR", "symbols": "TSLA.OPT", "schema": "cbbo-1m",
          "start": "2026-09-16T13:30:00+00:00",
          "end": "2026-09-16T13:42:00+00:00", "stype_in": "parent"}


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _client(conn, cost: float, *, budget: float) -> DatabentoClient:
    c = DatabentoClient(conn, budget_usd=budget, key="db-test")

    def fake_get(endpoint, params):
        req = httpx.Request("GET", f"https://hist.databento.com/v0/{endpoint}")
        if endpoint == "metadata.get_cost":
            return httpx.Response(200, json=cost, request=req)
        assert endpoint not in FREE_ENDPOINTS
        return httpx.Response(200, content=b"x" * 1000, request=req)

    c._get = fake_get
    return c


def test_a_settled_request_released_the_margin_it_never_measured(conn):
    """$4 estimated, $5 reserved: the ceiling must go on counting $5."""
    c = _client(conn, 4.0, budget=10.0)
    c.billable("timeseries.get_range", **PARAMS)
    assert spent_usd(conn) == pytest.approx(5.0), (
        "settling at the estimate handed the margin back without any charge "
        "having been read")
    # The row itself, because `databento_cli status` prints `settled_usd`
    # per row: a row holding the estimate would show the operator $4 while
    # the guard counts $5.
    settled, = conn.execute("SELECT settled_usd FROM databento_spend").fetchone()
    assert settled == pytest.approx(5.0)


def test_estimates_ran_1_00x_was_reported_without_a_measurement(conn):
    """No vendor charge is read, so no realised ratio exists to report."""
    c = _client(conn, 4.0, budget=10.0)
    c.billable("timeseries.get_range", **PARAMS)
    c.billable("timeseries.get_range", **{**PARAMS, "end": "2026-09-16T13:43:00+00:00"})
    s = summarise_spend(conn, 10.0)
    assert s.margin_realised is None
    assert "estimates ran" not in s.describe(), s.describe()
    assert s.spent_usd == pytest.approx(10.0)
    assert s.remaining_usd == pytest.approx(0.0)


def test_a_row_settled_at_the_estimate_before_the_fix_still_counts_its_margin(conn):
    """The live ledger's six rows were written the old way; they count too."""
    conn.execute(
        "INSERT INTO databento_spend (requested_at, endpoint, fingerprint, "
        "estimate_usd, reserved_usd, settled_usd, state, detail) VALUES "
        "('2026-09-17T16:50:00+00:00','timeseries.get_range','legacy',"
        "0.290870219469, 0.36358777433625, 0.290870219469, 'SETTLED',"
        "'settled at the estimate; the vendor returns no per-request charge "
        "to read')")
    assert spent_usd(conn) == pytest.approx(0.36358777433625)
    s = summarise_spend(conn, 100.0)
    assert s.spent_usd == pytest.approx(spent_usd(conn)), (
        "the summary an operator reads must total what the guard enforces")
    assert s.margin_realised is None


def test_a_request_that_fits_with_its_margin_is_still_granted(conn):
    """Requirement zero: $5 held + $5 reserved against $10 is inside the ceiling.

    The third is refused, as it would have been before: the fix changes what a
    settled row counts, not where the ceiling is.
    """
    c = _client(conn, 4.0, budget=10.0)
    c.billable("timeseries.get_range", **PARAMS)
    c.billable("timeseries.get_range", **{**PARAMS, "end": "2026-09-16T13:43:00+00:00"})
    with pytest.raises(BudgetExceeded):
        c.billable("timeseries.get_range",
                   **{**PARAMS, "end": "2026-09-16T13:44:00+00:00"})
    states = [r[0] for r in conn.execute(
        "SELECT state FROM databento_spend ORDER BY id")]
    assert states == ["SETTLED", "SETTLED", "REFUSED"]
