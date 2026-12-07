"""The features panel asserted LIVE for subsystems that were off or failing.

BLIND-RUN-BCD-W5 survivor 10. "Postgres storage" was a hand-written
``("LIVE", "24 tables mirrored")`` while ``/api/resilience`` served the mirror's
own reading -- 10 tables, and on a host with no credentials, disabled. The
strategy lab read LIVE whenever a board was attached, including when its stage
raised on every cycle and ``app.py`` only logged it. The panel whose job is
"what is actually running" was reading configuration, not the process.
(5 Dec 2026, removal group G1: the lab and its row are gone; the Postgres rows stay.)
"""
from fastapi.testclient import TestClient

from tbot.web.api import DashboardState, create_app


def _rows(st):
    return {f["name"]: f for f in
            TestClient(create_app(st)).get("/api/features").json()["features"]}


def _mirror(**kw):
    base = {"enabled": True, "connected": True, "tables": ["a"] * 10,
            "last_error": None, "behind_rows": 0, "dropped": 0}
    base.update(kw)
    return base


def test_the_postgres_row_claimed_live_for_a_mirror_that_was_disabled():
    st = DashboardState(config={})
    st.mirror_status = _mirror(enabled=False, connected=False)
    row = _rows(st)["Postgres storage"]
    assert row["state"] != "LIVE", "a disabled mirror read LIVE"
    st.mirror_status = _mirror(connected=False, last_error="timeout")
    row = _rows(st)["Postgres storage"]
    assert row["state"] != "LIVE", "a disconnected mirror read LIVE"
    assert "timeout" in row["evidence"]


def test_the_postgres_row_counts_the_tables_it_actually_mirrors():
    st = DashboardState(config={})
    st.mirror_status = _mirror()
    row = _rows(st)["Postgres storage"]
    assert row["state"] == "LIVE"
    assert "10 tables" in row["evidence"] and "24 tables" not in row["evidence"]


def test_no_mirror_reading_is_not_reported_as_live():
    row = _rows(DashboardState(config={}))["Postgres storage"]
    assert row["state"] != "LIVE"
    assert "not published" in row["evidence"] or "no mirror" in row["evidence"]
