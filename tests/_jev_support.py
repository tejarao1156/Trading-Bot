"""Shared builders for the Jev view's tests (build group LLM-JEV).

Nothing here talks to a network or reads a credential. A test that wants the whole
sidecar builds a :class:`Rig`: a REAL ``Shadow`` with the REAL ``LiveGate`` over a
real ``SpendLedger`` on a temporary file, the wall clock replaced by a settable
fake, a temporary trading ledger built from the repository's own schema, and a
plain ``environ`` mapping handed straight to ``load_key`` (8 Nov 2026: the
dedicated ``llm.env`` file is gone -- see ``shadow.load_key``'s own docstring).
``respx`` stands in for the one host, so a test can see what would have been
sent and prove what was not.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from _llm_gate_support import JEV, MON, Clock, et

from tbot.config import load_config
from tbot.llm import hours
from tbot.llm.budget import LlmSettings
from tbot.llm.shadow import Shadow, load_key
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate

__all__ = ["JEV", "MON", "Rig", "add_cluster", "add_spot", "build_rig", "decision_answers",
           "drive_log", "et", "make_ledger"]

KEY = "or-test-shadow-key-1234567890abcdef"
"""A made-up value that no real provider issued. Tests assert it never appears."""


def make_ledger(tmp_path: Path) -> Path:
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def add_cluster(path: Path, cluster_id: str, *, confidence: float, recorded_at: dt.datetime,
                members: list[tuple[str, str, str, dt.datetime]]) -> None:
    """A cluster and its members. ``members``: (source, title, origin, published)."""
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO news_cluster (cluster_id, first_seen, event_class,"
            " r_component, c_component, d_component, confidence, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (cluster_id, recorded_at.astimezone(dt.UTC).isoformat(), "other", 0.5, 0.5, 0.5,
             confidence, recorded_at.astimezone(dt.UTC).isoformat()))
        for n, (source, title, origin, published) in enumerate(members):
            news_id = f"{source}:{cluster_id}-{n}"
            conn.execute(
                "INSERT OR REPLACE INTO news_item (news_id, source, origin_domain, url, title,"
                " published_ts, ts_kind, ts_precision, title_hash, recorded_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (news_id, source, origin, None, title,
                 published.astimezone(dt.UTC).isoformat(), "published", "second",
                 hashlib.sha1(title.encode()).hexdigest()[:16],
                 recorded_at.astimezone(dt.UTC).isoformat()))
            conn.execute("INSERT OR REPLACE INTO news_cluster_member (cluster_id, news_id)"
                         " VALUES (?,?)", (cluster_id, news_id))
        conn.commit()
    finally:
        conn.close()


def add_spot(path: Path, at: dt.datetime, spot: float, *, age_s: int = 4,
             measured: bool = True, source: str = "webull_chain") -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO chain_summary (snapshot_key, snapshot_ts, source, spot,"
            " contracts_seen, contracts_usable, data_age_s, age_is_measured, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (f"{source}|{at.isoformat()}", at.astimezone(dt.UTC).isoformat(), source, spot,
             100, 90, age_s, int(measured), at.astimezone(dt.UTC).isoformat()))
        conn.commit()
    finally:
        conn.close()


def drive_log(data_dir: Path, day: dt.date, *, fires: int, at: dt.datetime | None = None
              ) -> None:
    """Write ``opening_drive.json`` the way ``OpeningDriveLog`` does."""
    row = {"occ_symbol": "TSLA261016C00440000", "direction": "up", "move": 0.004,
           "at": (at or et(9, 50, day=day)).astimezone(ET).isoformat(), "fires": fires}
    (data_dir / "opening_drive.json").write_text(json.dumps({day.isoformat(): row}))


def decision_answers(word: str = "yes", confidence: float = 0.8, **over) -> dict:
    """The ``answers`` map a Jev reply carries for the view's one question."""
    others = [w for w in ("yes", "no", "unclear") if w != word]
    probabilities = {word: 0.7, others[0]: 0.2, others[1]: 0.1}
    answer = {"type": "choice", "choice": word, "probabilities": probabilities,
              "confidence": confidence}
    answer.update(over)
    return {"higher": answer}


@dataclass
class Rig:
    shadow: Shadow
    clock: Clock
    data_dir: Path
    ledger_path: Path
    cfg: dict

    @property
    def board_path(self) -> Path:
        return self.data_dir / "llm_board.json"

    def board(self) -> dict:
        return json.loads(self.board_path.read_text())

    def at(self, hh: int, mm: int, ss: int = 0, day: dt.date = MON) -> dt.datetime:
        self.clock.set(et(hh, mm, ss, day))
        return self.clock.now


def build_rig(tmp_path: Path, monkeypatch, *, now: dt.datetime | None = None,
              key: str | None = KEY, start: bool = True, **cfg) -> Rig:
    """A real sidecar on temporary files. ``key=None`` builds one with no shadow key
    in the environment at all (the ``load_key`` call below sees an empty mapping)."""
    clock = Clock(now or et(8, 0))
    monkeypatch.setattr(hours, "wall_now", clock)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    ledger_path = make_ledger(tmp_path)
    config = {**load_config(env={}), "data_dir": str(data_dir),
              "sqlite_path": str(ledger_path), **cfg}
    environ = {} if key is None else {"OPENROUTER_SHADOW_KEY": key}
    got_key, problem = load_key(environ=environ)
    shadow = Shadow(
        data_dir=data_dir, ledger_path=ledger_path,
        settings_fn=lambda: LlmSettings.from_config(config), key=got_key,
        key_problem=problem)
    if start:
        assert shadow.start() == ""
    return Rig(shadow, clock, data_dir, ledger_path, config)

