"""G5 verifier note 7 (21 Nov 2026), named after the mistake: D1's FATAL rule has no bound of its own.

``_link_error`` calls a server answer a dead link when its severity is FATAL or PANIC (Postgres ends
the session on every FATAL, so a statement that meets one cannot be sent again on that connection).
Dropping the link and redialling it every cycle is exactly the "redialled every cycle" failure the
mirror's own ``drain`` docstring records as fixed, and the ONLY thing that stops it is D2's hold-off
(``_drop_dead_link`` sets ``_retry_at`` one ``retry_base_s`` ahead). The verifier ran a fake server
that raised FATAL on every statement for 30 cycles of 10 s: 5 dials with the hold-off, 31 without it.
The classifier tests and the hold-off tests each pass on their own; nothing ran the two together.

This runs the FATAL case through the WHOLE mirror (``mirror_local`` and ``drain`` every cycle, the
real ``PostgresMirror``, the real classifier, the real hold-off), so a change to either half fails
here:

* the FATAL rule removed -> the mirror keeps a link the server has ended (never dropped, never
  redialled, ``connected`` stays True);
* the hold-off removed -> a dial and a WARNING every cycle.

It also pins the neighbour that must not move: the same code at severity ERROR is an answer on a
live link (one dial, no drop).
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
from tbot.storage.postgres import PostgresMirror, _link_error

CYCLES = 30
CYCLE_S = 10.0
# 57P05 idle session timeout, 25P03 idle in transaction timeout, 53300 too many connections,
# 57014 the statement timeout: none is a connection class, all are FATAL when the backend is gone.
CODES = ("57P05", "25P03", "53300", "57014")


def _answer(code: str, severity: str) -> psycopg.Error:
    """A real psycopg server error of ``code`` whose own diagnostics say ``severity``."""
    base = psycopg.errors.lookup(code)

    class _WithSeverity(base):          # type: ignore[misc, valid-type]
        class diag:                      # shadows psycopg's read-only property
            severity_nonlocalized = severity

    return _WithSeverity(f"test {code} {severity}")


class _AnswersWithAnError(SqlitePg):
    """A Postgres that, once dialled, answers with one server error: every statement, or every INSERT
    (the two shapes the verifier ran; the second leaves the schema script and the catalogue probes
    to answer normally)."""

    def __init__(self, path, error: psycopg.Error, *, inserts_only: bool):
        super().__init__(path)
        self.error = error
        self.inserts_only = inserts_only
        self.refusals = 0           # not `statements`: the base fake keeps its SQL list there

    def run(self, sql, params):
        if self.inserts_only and not sql.lstrip().upper().startswith("INSERT"):
            return super().run(sql, params)
        self.refusals += 1
        raise self.error


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _lost(caplog):
    return [r for r in caplog.records
            if r.levelno == logging.WARNING and "Postgres mirror lost" in r.getMessage()]


def _run(ledger, tmp_path, monkeypatch, caplog, error, *, inserts_only):
    pg = _AnswersWithAnError(tmp_path / "pg.sqlite3", error, inserts_only=inserts_only)
    for i in range(3):
        _trade(ledger, OCC[i], i)
    dials = _dial(monkeypatch, pg)
    clock = {"t": 0.0}
    mirror = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db",
                            clock=lambda: clock["t"])
    with caplog.at_level(logging.WARNING, logger="tbot.storage.postgres"):
        for _ in range(CYCLES):
            mirror.mirror_local(ledger)
            mirror.drain()
            clock["t"] += CYCLE_S
    return mirror, pg, dials


@pytest.mark.parametrize("inserts_only", [False, True], ids=["every_statement", "every_insert"])
@pytest.mark.parametrize("code", CODES)
def test_a_fatal_answer_redialled_through_the_full_mirror(ledger, tmp_path, monkeypatch, caplog,
                                                         code, inserts_only):
    error = _answer(code, "FATAL")
    assert _link_error(error) is True, "the premise: a FATAL answer is a dead link"
    mirror, pg, dials = _run(ledger, tmp_path, monkeypatch, caplog, error,
                             inserts_only=inserts_only)

    last_cycle_start = (CYCLES - 1) * CYCLE_S
    bound = 1 + int(last_cycle_start // mirror.retry_base_s)        # one dial per hold-off, and the first
    assert dials["n"] <= bound, (
        f"{dials['n']} dials in {CYCLES} cycles of {CYCLE_S:.0f} s against a server that ended the "
        f"session on every statement (at most {bound}): the hold-off did not bound the FATAL rule")
    assert dials["n"] >= 2, (
        f"{dials['n']} dial(s): the FATAL answer was not taken for a dead link, so the mirror kept a "
        "session the server had ended and never redialled")
    assert len(_lost(caplog)) == dials["n"], "one WARNING per drop, and one drop per dial"
    assert mirror.status()["connected"] is False
    if inserts_only:
        assert pg.refusals == dials["n"], "the dead link was written to again inside its hold-off"
    assert pg.one("SELECT count(*) FROM fill")[0] == 0, "fixture: nothing may have been copied"


@pytest.mark.parametrize("code", CODES)
def test_the_same_answer_at_error_severity_kept_its_link(ledger, tmp_path, monkeypatch, caplog,
                                                        code):
    """The neighbour: a server that ANSWERS an error on a live session is not a dead link. One dial,
    no drop, no WARNING, however many cycles. (Every INSERT answers; the schema script and the
    catalogue probes answer normally. A server that fails EVERY statement at ERROR severity, schema
    script included, was measured at 31 dials in 300 s through ``drain`` and is outside this note:
    it is reported in the hand-off, not pinned.)"""
    error = _answer(code, "ERROR")
    assert _link_error(error) is False
    mirror, _pg, dials = _run(ledger, tmp_path, monkeypatch, caplog, error, inserts_only=True)
    assert dials["n"] == 1, f"{dials['n']} dials: a server answer at ERROR dropped the connection"
    assert not _lost(caplog)
    assert mirror.status()["connected"] is True
