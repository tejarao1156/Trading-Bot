"""A base rate or break-even that could not be measured must print as
unknown, never as a fabricated zero or a fabricated coin flip.

When ``_fetch_daily_bars`` returns nothing (an empty ``200``), Part 2b's
fallback ``detail`` set ``"base_rate": 0.0`` and printed "base rate ...
0.0%" unconditionally -- an unmeasured quantity became a measured zero
(CLAUDE.md 2, "Unknown is not zero"). Separately, ``main()`` fed
``detail.get("base_rate", 0.5)`` and ``detail.get("break_even") or 0.5`` to
``claim_from_real_ledger`` whenever either was ``None`` (no bars fetched, or
a one-sided fired sample), silently gating the real ledger against an
invented 50% coin flip instead of refusing to gate at all.

Survivor W6 scripts#14 (docs/audit/BLIND-RUN-BCD-W6.json, array index 82).
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import pathlib

import pytest

from tbot.learning import backfill as bf
from tbot.storage.db import connect, migrate
from tests.test_backfill_pairs_an_exit_with_an_entry_from_another_venue import _fill


def _load_script():
    script = (pathlib.Path(bf.__file__).resolve().parents[3]
              / "scripts" / "backfill_opening_drive.py")
    spec = importlib.util.spec_from_file_location(
        "backfill_opening_drive_unknown_base_rate", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_claim_from_drive_replay_reports_none_base_rate_not_zero_on_empty_input():
    """The source of the number, not just the script's own fallback copy of
    it: an empty replay has no measured base rate at all."""
    claim, detail = bf.claim_from_drive_replay([])
    assert claim is None
    assert detail["base_rate"] is None, (
        "an unmeasured base rate must be None, not a fabricated 0.0")


@pytest.fixture()
def real_ledger_db(tmp_path):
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


def test_an_unmeasured_base_rate_prints_as_unknown_not_zero_percent(
        real_ledger_db, monkeypatch, capsys):
    mod = _load_script()
    monkeypatch.setattr(mod, "_fetch_daily_bars", lambda *_a, **_k: [])

    rc = mod.main(["--db", str(real_ledger_db)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "base rate (SAME BS replay, unconditioned, every day): 0.0%" not in out, (
        "an unmeasured base rate was printed as a measured 0.0%")
    assert "base rate (SAME BS replay, unconditioned, every day): n/a" in out


def test_an_unmeasured_base_rate_skips_the_real_ledger_gate_instead_of_assuming_half(
        real_ledger_db, monkeypatch, capsys):
    """No bars fetched means no base rate and no break-even to gate against --
    the real-ledger comparison must say so, not silently assume a 50% coin
    flip on both sides of the gate."""
    mod = _load_script()
    monkeypatch.setattr(mod, "_fetch_daily_bars", lambda *_a, **_k: [])

    rc = mod.main(["--db", str(real_ledger_db)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "gate would read n=" not in out, (
        "the real ledger was gated against a fabricated base_rate=0.5, "
        "break_even=0.5 although Part 2b measured neither")
    assert "SKIPPED" in out
