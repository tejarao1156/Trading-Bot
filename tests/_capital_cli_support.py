"""Ledger and command helpers for the capital-ledger tests (CAPITAL-CORE).

Not a test module. Builds a migrated ledger holding the recorded fills, and runs
``python -m tbot.capital`` in-process with an injected clock, so a test never
depends on the day it runs and never touches the operator's real
``~/.trading-bot``.
"""
from __future__ import annotations

import datetime as dt
import io
import sqlite3
import subprocess
from collections.abc import Sequence
from pathlib import Path

from tests._capital_support import load_fixture_json


def seed_fixture_fills(conn: sqlite3.Connection) -> int:
    """Write the 93 recorded fills into ``conn``'s ``fill`` table, as the bot wrote them."""
    from tbot.storage.trades import _contract_id

    n = 0
    for i, r in enumerate(load_fixture_json()):
        cid = _contract_id(conn, r["occ"], "TSLA", r["filled_at"])
        conn.execute(
            """INSERT INTO fill (order_id, contract_id, qty, price, fees, spread_at_fill,
                                 repriced_estimate, filled_at, idempotency_key, venue,
                                 spread_estimated)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (f"fixture-order-{i}", cid, r["qty"], r["price"], r["fees"], r["spread"],
             None, r["filled_at"], r["idempotency_key"], r["venue"],
             r["spread_estimated"]))
        n += 1
    return n


def make_ledger(tmp_path: Path, *, fixture: bool = True) -> Path:
    """``<tmp>/tbot.sqlite3``: migrated, and holding the recorded fills if asked."""
    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    if fixture:
        seed_fixture_fills(conn)
    conn.close()
    return path


def run_cli(tmp_path: Path, *argv: str, now: dt.datetime,
            env: dict[str, str] | None = None) -> tuple[int, str]:
    """``python -m tbot.capital`` in-process: ``(exit code, everything it printed)``."""
    from tbot import capital
    from tests.legacy_caps import LEGACY_CAPS
    from tests.legacy_friday import LEGACY_FRIDAY

    buf = io.StringIO()
    # The per-trade cap in these tests' figures ($172.2698 on $689.08, $249.9998, "$150.00 held
    # under a $155.6117 cap") was measured at a quarter of the float. The shipped share became
    # 0.40 on 13 Oct 2026 (paper only), so the share is an INPUT of every command run here, the
    # same way ``TBOT_DATA_DIR`` is. tests/legacy_caps.py; a test that means another share passes
    # ``env={"TBOT_MAX_POSITION_FRACTION": ...}``.
    # FRIDAY-MODE (19 Oct 2026) moved the contract cap ($250 -> $1,500) the same way: the figures
    # here are measured at $250, so the nine settings are an INPUT too (tests/legacy_friday.py).
    pinned = {f"TBOT_{key.upper()}": str(value)
              for key, value in {**LEGACY_CAPS, **LEGACY_FRIDAY}.items()}
    code = capital.main(list(argv), now=now, out=buf,
                        environ={"TBOT_DATA_DIR": str(tmp_path), **pinned, **(env or {})})
    return code, buf.getvalue()


def table_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT event_key, kind, amount_cents, effective_date FROM capital_event "
            "ORDER BY event_id").fetchall()
    finally:
        conn.close()


def add_open_position(path: Path, *, occ: str = "TSLA261009C00380000",
                      price: float = 2.00) -> None:
    """One more Webull buy that nothing has sold: a position held overnight."""
    from tbot.storage.db import connect
    from tbot.storage.trades import _contract_id

    conn = connect(path)
    try:
        at = "2026-10-02T14:00:00.000000+00:00"
        cid = _contract_id(conn, occ, "TSLA", at)
        conn.execute(
            """INSERT INTO fill (order_id, contract_id, qty, price, fees, spread_at_fill,
                                 filled_at, idempotency_key, venue, spread_estimated)
               VALUES ('open-order', ?, 1, ?, 0.05, 0.04, ?, ?, 'webull', 0)""",
            (cid, price, at, f"entry|2026-10-02|{occ}:buy:1|1|{price:.2f}#0:0"))
    finally:
        conn.close()


def collect_children(procs: Sequence[subprocess.Popen], *, patience_s: float = 120.0,
                     rounds: int = 5) -> list[str]:
    """Every child's output, without mistaking a PAUSED parent for a hung child.

    ``communicate(timeout=)`` is wall-clock. This suite's CPU governor stops the
    pytest process (SIGSTOP) to protect the live bot; a stop longer than the
    timeout, while the children ran on to completion, made ``communicate`` raise on
    resume although nothing had hung -- a 142 s test that failed on a 2 s command
    (``test_two_capital_commands_at_once_wrote_two_rows``, twice in a full run). A
    child that has already exited is collected whatever the clock says; one that is
    still running gets another window, up to ``rounds`` of them; only then is it
    killed and the test failed. A real hang still fails, after ``patience_s *
    rounds`` of an unresponsive child rather than of a paused test.
    """
    outputs: list[str] = []
    for proc in procs:
        for _ in range(rounds):
            try:
                outputs.append(proc.communicate(timeout=patience_s)[0].decode())
                break
            except subprocess.TimeoutExpired:
                if proc.poll() is not None:              # it finished while this process was stopped
                    outputs.append(proc.communicate()[0].decode())
                    break
        else:
            proc.kill()
            proc.communicate()
            raise AssertionError(f"a child process was still running after {rounds} x {patience_s:.0f} s")
    return outputs
