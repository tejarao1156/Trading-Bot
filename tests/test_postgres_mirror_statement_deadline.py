"""A mirror statement with no deadline held the trading loop in ``recv``.

``connect`` bounded the dial and nothing else. Once a Supabase connection was
open, every statement -- ``mirror_local``'s schema probes and batch inserts,
``drain``'s replays, ``write`` -- waited as long as the socket did, and they run
inline on the trading loop thread (``run_once`` -> ``_record_history`` ->
``_mirror_ledger``). Measured on this machine against the live pooler
2026-09-23: libpq's socket carries the OS keepalive of 7,200 seconds idle, so a
connection that goes silent mid-statement (laptop sleep, Wi-Fi roam, a NAT or
pooler drop) blocks the loop for up to two hours. The watchdog's only remedy is
a flag the blocked thread never reads. For that long no exit is evaluated.

The obvious guard -- ``options='-c statement_timeout=...'`` at connect -- does
nothing here: measured the same day, the Supavisor pooler on port 6543 accepts
the startup option and ignores it, and ``SHOW statement_timeout`` still answers
``2min``. So the deadline is kept on this side of the wire, where it does not
depend on the far end agreeing to it.

These tests stand up a local socket that speaks just enough of the Postgres
protocol to let libpq connect, and then either never answers or answers late.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import socket
import struct
import threading
import time

import pytest

from tbot.storage.postgres import PostgresMirror

NOW = dt.datetime(2026, 9, 23, 13, 0, tzinfo=dt.UTC).isoformat()


class _FakePostgres:
    """Completes the startup handshake, then stalls or answers after a delay.

    ``reply_after=None`` never answers a statement: the shape of a connection
    that went silent after the query left this machine.
    """

    def __init__(self, reply_after: float | None) -> None:
        self.reply_after = reply_after
        self.connections = 0
        self.statements = 0
        self._clients: list[socket.socket] = []
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(8)
        self.port = self._server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    @property
    def dsn(self) -> str:
        return (f"postgresql://u:p@127.0.0.1:{self.port}/db"
                "?sslmode=disable&gssencmode=disable")

    def close(self) -> None:
        # Closing the client sockets is what releases a thread still blocked in
        # a statement, so a failing test cannot hang the suite behind it.
        for s in [self._server, *self._clients]:
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)
            s.close()

    # ---------------------------------------------------------------- server
    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._server.accept()
            except OSError:
                return
            self.connections += 1
            self._clients.append(client)
            threading.Thread(target=self._serve, args=(client,),
                             daemon=True).start()

    @staticmethod
    def _read(client: socket.socket, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = client.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("client went away")
            buf += chunk
        return buf

    @staticmethod
    def _msg(kind: bytes, body: bytes = b"") -> bytes:
        return kind + struct.pack("!I", len(body) + 4) + body

    def _serve(self, client: socket.socket) -> None:
        try:
            while True:                              # SSL/GSS requests, then startup
                (length,) = struct.unpack("!I", self._read(client, 4))
                body = self._read(client, length - 4)
                (code,) = struct.unpack("!I", body[:4])
                if code in (80877103, 80877104):
                    client.sendall(b"N")
                    continue
                break
            params = [(b"server_version", b"16.4"), (b"client_encoding", b"UTF8"),
                      (b"server_encoding", b"UTF8"),
                      (b"standard_conforming_strings", b"on"),
                      (b"integer_datetimes", b"on"), (b"DateStyle", b"ISO, MDY"),
                      (b"TimeZone", b"UTC")]
            out = self._msg(b"R", struct.pack("!I", 0))
            for k, v in params:
                out += self._msg(b"S", k + b"\0" + v + b"\0")
            out += self._msg(b"K", struct.pack("!II", 4242, 1234))
            out += self._msg(b"Z", b"I")
            client.sendall(out)
            pending: list[bytes] = []
            while True:
                kind = self._read(client, 1)
                (length,) = struct.unpack("!I", self._read(client, 4))
                self._read(client, length - 4)
                if kind == b"X":
                    return
                pending.append(kind)
                if kind not in (b"S", b"Q"):
                    continue
                self.statements += 1
                if self.reply_after is None:
                    continue                       # silent: never answers
                time.sleep(self.reply_after)
                reply = b""
                for k in pending:
                    reply += {b"P": self._msg(b"1"), b"B": self._msg(b"2"),
                              b"D": self._msg(b"n"),
                              b"E": self._msg(b"C", b"INSERT 0 1\0")}.get(k, b"")
                if kind == b"Q":
                    reply += self._msg(b"C", b"INSERT 0 1\0")
                reply += self._msg(b"Z", b"I")
                pending.clear()
                client.sendall(reply)
        except (ConnectionError, OSError):
            return


@pytest.fixture
def silent():
    server = _FakePostgres(reply_after=None)
    yield server
    server.close()


def _run_bounded(fn, limit_s: float):
    """Run ``fn`` on a daemon thread; return (finished, result, seconds)."""
    box: dict = {}

    def target():
        try:
            box["result"] = fn()
        except BaseException as exc:            # reported by the assert below
            box["raised"] = exc

    t0 = time.monotonic()
    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(limit_s)
    took = time.monotonic() - t0
    assert "raised" not in box, f"the mirror raised into its caller: {box.get('raised')!r}"
    return not worker.is_alive(), box.get("result"), took


def _row(i: int = 0) -> dict:
    return {"rejection_id": f"r{i}", "as_of": NOW, "rule_code": "R",
            "detail": "t", "recorded_at": NOW}


# --------------------------------------------------------------- the defect
def test_a_mirror_statement_that_never_answers_cannot_hold_the_trading_loop(
        tmp_path, silent):
    """The loop's own path: ``_mirror_ledger`` calls ``mirror_local`` inline.

    Its first statement is the schema probe. Against a connection that has gone
    silent it must give up inside the deadline, drop the connection so nothing
    later reads a half-finished reply from it, and say why.
    """
    import sqlite3

    m = PostgresMirror(dsn=silent.dsn, queue_path=tmp_path / "q.db",
                       statement_deadline_s=0.5)
    ledger = sqlite3.connect(":memory:", check_same_thread=False)
    finished, copied, took = _run_bounded(lambda: m.mirror_local(ledger), 10.0)
    assert finished, (
        "mirror_local was still blocked on a silent connection after 10s; on "
        "the loop thread that is a cycle that never ends")
    assert took < 5.0, f"{took:.1f}s against a 0.5s statement deadline"
    assert copied == 0
    status = m.status()
    assert status["connected"] is False, "a connection left mid-reply was kept"
    assert "no answer" in (status["last_error"] or ""), status["last_error"]


def test_a_stalled_mirror_is_not_redialled_in_the_same_cycle(tmp_path, silent):
    """One silent statement must cost one deadline, not one per call site.

    ``_mirror_ledger`` calls ``drain`` straight after ``mirror_local``. Without
    the breaker, the drain redials and stalls again, and ``write`` from the
    settings table would do the same.
    """
    clock = {"t": 0.0}
    m = PostgresMirror(dsn=silent.dsn, queue_path=tmp_path / "q.db",
                       statement_deadline_s=0.5, clock=lambda: clock["t"])
    finished, ok, _ = _run_bounded(lambda: m.write("rejection", _row(),
                                                   conflict_key="rejection_id"),
                                   10.0)
    assert finished, "write() blocked on a silent connection"
    assert ok is True and m.pending() == 1, "the row must be kept locally"
    finished, sent, took = _run_bounded(m.drain, 10.0)
    assert finished and sent == 0
    assert took < 0.4, f"drain waited {took:.1f}s on a mirror that just stalled"
    assert silent.connections == 1, (
        f"{silent.connections} dials in one cycle after a stall")
    assert m.status()["retry_in_s"] > 0


def test_a_queued_row_whose_replay_never_answers_stays_queued(tmp_path, silent):
    """``drain`` deletes a row only after Postgres accepts it. A stalled replay
    must end inside the deadline with the row still on local disk."""
    clock = {"t": 0.0}
    m = PostgresMirror(dsn=silent.dsn, queue_path=tmp_path / "q.db",
                       statement_deadline_s=0.5, clock=lambda: clock["t"])
    m._enqueue("rejection", _row(), "rejection_id")
    finished, sent, took = _run_bounded(m.drain, 10.0)
    assert finished, "drain blocked on a silent connection"
    assert took < 5.0
    assert sent == 0 and m.pending() == 1, "a stalled replay lost the row"
    # The breaker reopens: after it, a recovered endpoint is dialled again.
    clock["t"] += 24 * 3600.0
    _run_bounded(m.drain, 10.0)
    assert silent.connections == 2


# ------------------------------------------- requirement zero, other side
def test_a_statement_answered_inside_the_deadline_is_not_cut_off(tmp_path):
    """The deadline must not refuse a mirror write that is merely slow.

    Scaled: a reply after 0.3s against a 2s deadline. The live figures it
    stands for are a 55 ms round trip and a largest statement of ~343 KiB,
    against the 15 s default.
    """
    server = _FakePostgres(reply_after=0.3)
    try:
        m = PostgresMirror(dsn=server.dsn, queue_path=tmp_path / "q.db",
                           statement_deadline_s=2.0)
        finished, ok, _ = _run_bounded(
            lambda: m.write("rejection", _row(), conflict_key="rejection_id"),
            10.0)
        assert finished and ok is True
        assert server.statements == 1
        assert m.pending() == 0, "an answered write was queued as if it failed"
        assert m.status()["connected"] is True, "a healthy connection was dropped"
        assert m.last_error is None
        # And the connection keeps working for the next statement.
        _run_bounded(lambda: m.write("rejection", _row(1),
                                     conflict_key="rejection_id"), 10.0)
        assert server.statements == 2 and m.pending() == 0
    finally:
        server.close()


def test_the_default_deadline_clears_the_largest_measured_statement():
    """15 s: well inside a 60 s cycle, and far above any statement measured.

    Measured 2026-09-23: schema probes 0.06 s median, 0.19 s worst; the largest
    statement the tail can build from the live ledger is ~343 KiB
    (``order_events``, 500 rows), under 3 s even on a 1 Mbit/s uplink.
    """
    m = PostgresMirror(dsn=None)
    assert 10.0 <= m.statement_deadline_s <= 20.0


# ------------------------------------------------ a silent idle connection
def test_a_silent_connection_is_found_by_keepalive_not_the_two_hour_default(
        tmp_path):
    """Measured on the live pooler socket: SO_KEEPALIVE on, idle 7,200 s.

    Between cycles the connection is idle, and a peer that vanished then is
    found only when the next cycle's statement runs into the deadline. With
    keepalive probes it is found within a minute, before the cycle needs it.
    """
    server = _FakePostgres(reply_after=0.0)
    try:
        m = PostgresMirror(dsn=server.dsn, queue_path=tmp_path / "q.db")
        assert m.connect()
        fd = m._conn.pgconn.socket
        s = socket.socket(fileno=fd)
        try:
            idle_opt = getattr(socket, "TCP_KEEPALIVE", None) or socket.TCP_KEEPIDLE
            on = s.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
            idle = s.getsockopt(socket.IPPROTO_TCP, idle_opt)
            interval = s.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL)
            count = s.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT)
        finally:
            s.detach()
        assert on
        worst = idle + interval * count
        assert worst <= 60, (
            f"a dead idle connection is noticed after {worst}s "
            f"(idle {idle} + {interval} x {count})")
        m.close()
    finally:
        server.close()
