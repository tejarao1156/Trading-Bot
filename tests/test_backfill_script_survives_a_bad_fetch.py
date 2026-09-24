"""A network failure fetching daily bars must not crash the script before
Part 2a, the local real-ledger replay, gets a chance to run.

``_fetch_daily_bars`` had no error handling: ``resp.raise_for_status()`` and
``resp.json()`` were called with nothing to catch an ``httpx.HTTPError``, a
non-JSON body (``json.JSONDecodeError``, a ``ValueError``), or a JSON body
that parses but is a list rather than an object (``(resp.json() or {}).get``
raises ``AttributeError`` on a list). ``main()`` calls ``_fetch_daily_bars``
*before* Part 2a, so any of those exceptions killed the whole run with a
traceback and Part 2a -- which reads only the local ledger and needs no
network -- never printed anything. Only an empty ``200`` (``bars == []``) was
handled.

Survivor W6 scripts#12 (docs/audit/BLIND-RUN-BCD-W6.json, array index 80).
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import pathlib

import httpx
import pytest

from tbot.learning import backfill as bf
from tbot.storage.db import connect, migrate
from tests.test_backfill_pairs_an_exit_with_an_entry_from_another_venue import _fill


def _load_script():
    script = (pathlib.Path(bf.__file__).resolve().parents[3]
              / "scripts" / "backfill_opening_drive.py")
    spec = importlib.util.spec_from_file_location(
        "backfill_opening_drive_bad_fetch", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def real_ledger_db(tmp_path):
    """A local ledger with one resolved real trade -- exactly what Part 2a
    exists to report, and exactly what a network failure must not hide."""
    db = tmp_path / "ledger.sqlite3"
    c = connect(str(db))
    migrate(c)
    _fill(c, order_id="e1", qty=1, price=1.00,
         at=dt.datetime(2026, 9, 14, 13, 47, tzinfo=dt.UTC),
         venue="webull", strategy="opening_drive")
    _fill(c, order_id="x1", qty=-1, price=1.20,
         at=dt.datetime(2026, 9, 14, 14, 0, tzinfo=dt.UTC),
         venue="webull")
    c.commit()
    c.close()
    return db


@pytest.mark.parametrize("exc", [
    httpx.ConnectError("connection refused"),
    ValueError("Expecting value: line 1 column 1 (char 0)"),  # non-JSON body
    AttributeError("'list' object has no attribute 'get'"),   # JSON list body
])
def test_a_daily_bar_fetch_failure_does_not_crash_before_part_2a(
        real_ledger_db, exc, monkeypatch, capsys):
    mod = _load_script()

    def _raise(*_a, **_k):
        raise exc

    monkeypatch.setattr(mod, "_fetch_daily_bars", _raise)

    rc = mod.main(["--db", str(real_ledger_db)])
    assert rc == 0, "a fetch failure must degrade Part 2b, not crash the script"

    out = capsys.readouterr().out
    assert "PART 2a" in out, (
        "Part 2a needs no network and must still print after a fetch failure")
    assert "[webull] TSLA260925C00402500" in out, (
        "the real ledger's own trade must still be reported")
    assert "PART 2b" in out, "Part 2b must still print its (degraded) report"
