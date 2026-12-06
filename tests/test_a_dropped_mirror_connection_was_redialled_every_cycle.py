"""A statement-level drop had no hold-off (review D2, 20 Nov 2026, OPS-1).

`connect()` zeroes `failed_connects` and `_retry_at` on a dial that merely SUCCEEDS, and
`_drop_dead_link` set neither, so a link that dials fine and then kills every statement was dialled
again by `mirror_local` and by `drain` every cycle, with one WARNING every cycle (the review's run:
5 cycles, 6 dials, 5 WARNINGs). The statement-cut path already held off one `retry_base_s`; the
drop now does the same, so the promise is: at most one drop, one redial and one WARNING per
`retry_base_s` while the link keeps dying. (Not "one WARNING per episode".)
"""
from __future__ import annotations

import logging

import psycopg
import pytest
from test_the_mirror_disagreed_with_the_ledger_it_copies import (
    OCC,
    UNREACHABLE,
    SqlitePg,
    _dial,
    _trade,
)

from tbot.storage.db import connect, migrate
from tbot.storage.postgres import PostgresMirror

WIRE = "sending query and params failed: could not send data to server: Can't assign requested address"


class _DiesOnInsert(SqlitePg):
    def __init__(self, path):
        super().__init__(path)
        self.inserts = 0

    def run(self, sql, params):
        if sql.lstrip().upper().startswith("INSERT"):
            self.inserts += 1
            raise psycopg.OperationalError(WIRE)
        return super().run(sql, params)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _mirror_on(tmp_path, clock):
    return PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db", clock=lambda: clock["t"])


def _lost(caplog):
    return [r for r in caplog.records
            if r.levelno == logging.WARNING and "Postgres mirror lost" in r.getMessage()]


def test_a_dropped_mirror_connection_was_redialled_every_cycle(ledger, tmp_path, monkeypatch,
                                                              caplog):
    pg = _DiesOnInsert(tmp_path / "pg.sqlite3")
    for i in range(3):
        _trade(ledger, OCC[i], i)
    dials = _dial(monkeypatch, pg)
    clock = {"t": 0.0}
    m = _mirror_on(tmp_path, clock)

    with caplog.at_level(logging.WARNING, logger="tbot.storage.postgres"):
        for _ in range(5):                  # five 10-second cycles, inside one retry_base_s
            m.mirror_local(ledger)
            m.drain()
            clock["t"] += 10.0

    assert dials["n"] == 1, f"{dials['n']} dials in 5 cycles: a dropped link was redialled at once"
    assert len(_lost(caplog)) == 1, f"{len(_lost(caplog))} 'mirror lost' warnings in 5 cycles"
    assert m.status()["connected"] is False
    assert pg.inserts == 1, "the dead link was written to again inside its hold-off"


def test_a_held_off_mirror_dialled_again_after_the_hold_off(ledger, tmp_path, monkeypatch, caplog):
    """The other side: the hold-off ends. After `retry_base_s` the mirror dials again, and a link
    that has recovered copies the rows with no restart."""
    bad = _DiesOnInsert(tmp_path / "bad.sqlite3")
    good = SqlitePg(tmp_path / "good.sqlite3")
    for i in range(3):
        _trade(ledger, OCC[i], i)
    dials = _dial(monkeypatch, bad, good)
    clock = {"t": 0.0}
    m = _mirror_on(tmp_path, clock)

    m.mirror_local(ledger)
    assert dials["n"] == 1 and m.status()["connected"] is False
    clock["t"] += m.retry_base_s - 1.0
    m.mirror_local(ledger)
    assert dials["n"] == 1, "redialled inside the hold-off"
    clock["t"] += 2.0
    m.mirror_local(ledger)

    assert dials["n"] == 2, "never redialled after the hold-off"
    assert good.one("SELECT count(*) FROM fill")[0] == 3
    assert m.status()["connected"] is True


def test_the_retry_at_was_not_set_by_a_statement_level_drop(ledger, tmp_path, monkeypatch):
    pg = _DiesOnInsert(tmp_path / "pg.sqlite3")
    _trade(ledger, OCC[0], 0)
    _dial(monkeypatch, pg)
    clock = {"t": 100.0}
    m = _mirror_on(tmp_path, clock)

    m.mirror_local(ledger)

    assert m._retry_at == pytest.approx(100.0 + m.retry_base_s)
    assert m.status()["retry_in_s"] == pytest.approx(m.retry_base_s)
