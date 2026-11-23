"""Shared helpers for the tests of the opening-drive arms reader (``tbot.research.od_arms``).

A loop database built with the loop's own tables (``loop_db.open_db``), rows of ``session_result``, lots, and the identity the
tests expect. Nothing here touches ``~/.trading-bot``: every path is under the caller's ``tmp_path``.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib

from tbot.research import od_arms
from tbot.shadow_learning.rules.adapters import JUDGING_TIER
from tbot.shadow_learning.rules.research import loop_db

ROOT = pathlib.Path(__file__).resolve().parents[1]
SEED = ROOT / "rules" / "seed"
VERSIONS = ROOT / "rules" / "versions"
ARM, OTHER, CONTROL = "opening_drive@adx20", "opening_drive@inverse", "opening_drive@base"
FIRST = dt.date(2026, 11, 24)
HASH = "ab" * 32

TEST_EXPECTED = {
    CONTROL: od_arms.Expected(1, HASH, "0" * 64),
    ARM: od_arms.Expected(1, HASH, "0" * 64),
    OTHER: od_arms.Expected(1, HASH, "0" * 64),
}
"""The identity the synthetic databases carry: one version, one hash for every rule (the real pins are in
``od_arms.PREREGISTERED``)."""


def day(i: int) -> str:
    return (FIRST + dt.timedelta(days=i)).isoformat()


def row(rule: str, i: int, net, *, judged=1, exposure=None, lots=None, tier=JUDGING_TIER, version=1, rule_hash=HASH,
        s=None, r=None) -> dict:
    lots_ = (1 if net not in (None, 0, 0.0) else 0) if lots is None else lots
    paired = {"S": {"lots_paired": 0 if s is None else 1, "paired": 0.0 if s is None else s},
              "R": {"lots_paired": 0 if r is None else 1, "paired": 0.0 if r is None else r}}
    return {"rule_id": rule, "version": version, "tier": tier, "session_date": day(i), "judged": judged,
            "exposure": (1 if lots_ else 0) if exposure is None else exposure, "lots": lots_, "net": net,
            "rule_hash": rule_hash, "paired_json": json.dumps(paired)}


def lot(rule: str, i: int, n: int, *, version=1, tier=JUDGING_TIER, status="closed", counted=1, start=0) -> list[dict]:
    """``n`` lots of one session, numbered from ``start`` (the loop's key is rule, version, tier, session and lot number)."""
    return [{"rule_id": rule, "version": version, "tier": tier, "session_date": day(i), "lot_no": k,
             "status": status, "counted": counted, "pnl": 1.0} for k in range(start, start + n)]


def build(tmp_path, results: list[dict], lots: list[dict] | None = None, stages: list[dict] | None = None,
          *, schema_version: str | None = None):
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        loop_db.insert_rows(conn, "session_result", results)
        if lots:
            loop_db.insert_rows(conn, "lot", lots)
        if stages:
            loop_db.insert_rows(conn, "stage", stages)
        if schema_version is not None:
            conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (schema_version,))
    finally:
        conn.close()
    return loop_db.db_path(tmp_path / "loop")


def winner(n: int, *, arm=ARM, lots_each: int = 1) -> tuple[list[dict], list[dict]]:
    """``n`` sessions where the arm clearly beats the control: nets 20 to 24 against 8, matched random arms positive."""
    rows, lots = [], []
    for i in range(n):
        rows.append(row(arm, i, 20.0 + i % 5, lots=lots_each, s=3.0, r=2.0))
        rows.append(row(CONTROL, i, 8.0, lots=1))
        lots += lot(arm, i, lots_each)
    return rows, lots


def read(path, arms=(ARM, OTHER), **kw):
    kw.setdefault("expected", TEST_EXPECTED)
    return od_arms.arm_results(path, arms, **kw)


def text(path, arms=(ARM, OTHER), **kw) -> str:
    kw.setdefault("expected", TEST_EXPECTED)
    return "\n".join(od_arms.report_lines(path, arms, **kw))
