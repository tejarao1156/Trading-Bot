"""Hunk H-S3-2 (for W3-PAGE or the integrator; RED until ``hunks/H-S3-2-features-row-stalled.patch`` is applied).

S3-2 (21 Nov 2026) keeps the mirror's link when the SERVER answers a catalogue probe with an error. So in that state
``status()["connected"]`` is True while no table can be copied (every table is in ``stalled`` with its reason). The
page's mirror cell already draws that red ("connected, STALLED on ..."). The features row "Postgres storage"
(``web/api.py``, ``_derived_feature_rows``) read ``connected`` and ``behind_rows`` only, so it would say LIVE in green.
Before S3-2 the link was closed in that state and the row said DOWN: the change must not make the page less honest.

The status is produced by the real ``PostgresMirror.status()`` against the fake server of
``test_a_failed_catalogue_select_redialled_every_cycle.py``, never typed here (docs/LESSONS.md, 20 Nov).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_a_failed_catalogue_select_redialled_every_cycle import ERROR_42501, _cycles, _setup
from test_the_mirror_disagreed_with_the_ledger_it_copies import OCC, _trade

from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for i in range(3):
        _trade(conn, OCC[i], i)
    yield conn
    conn.close()


def _row(status) -> dict:
    st = DashboardState(config={})
    st.mirror_status = status
    rows = {f["name"]: f for f in TestClient(create_app(st)).get("/api/features").json()["features"]}
    return rows["Postgres storage"]


def test_a_stalled_mirror_read_live_on_the_features_row(ledger, tmp_path, monkeypatch):
    clock, _pg, _dials, mirror = _setup(tmp_path, monkeypatch, error=ERROR_42501)
    _cycles(mirror, ledger, clock, cycle_s=60.0, cycles=2)
    status = mirror.status()
    assert status["connected"] is True and status["stalled"], "the premise: connected, and every table stalled"
    row = _row({**status, "enabled": True})
    assert row["state"] == "DOWN", row
    assert "STALLED" in row["evidence"] and "could not read what Postgres has" in row["evidence"], row["evidence"]
    assert f"{status['behind_rows']} rows behind" in row["evidence"]


def test_a_healthy_mirror_stopped_reading_live(ledger, tmp_path, monkeypatch):
    """The neighbour that must not move: nothing stalled is still LIVE."""
    clock, _pg, _dials, mirror = _setup(tmp_path, monkeypatch, scope="identity", error=ERROR_42501, heal_at=0.0)
    _cycles(mirror, ledger, clock, cycle_s=60.0, cycles=2)
    status = mirror.status()
    assert status["connected"] is True and status["stalled"] == {}
    assert _row({**status, "enabled": True})["state"] == "LIVE"
