"""A mirror statement the server never answers must not stop the trading loop.

``_mirror_ledger`` runs ``mirror_local`` and ``drain`` inline on the loop thread
at the end of every cycle. ``PostgresMirror.connect`` bounded the *dial* with
``connect_timeout`` and nothing after it: psycopg 3.3.6 waits on every
``execute`` with ``timeout=None``. Against a peer that completes the handshake
and then goes silent -- a pooler holding the query, a half-open socket after a
Wi-Fi change -- ``mirror_local`` was still blocked after 40 seconds with no
return and no exception (BLIND-RUN-A-2026-09-22 survivors[43]). The watchdog
only sets a flag the blocked thread never reads, so no further cycle ran and no
exit was evaluated. This Mac's TCP keepalive (keepidle 7,200,000 ms) puts the
first probe two hours out.

These tests use the real driver against a real socket. A stubbed connection
cannot hang, which is exactly why the suite never saw this.
"""

from __future__ import annotations

import contextlib
import socket
import sqlite3
import struct
import threading
import time

import pytest

from tbot.storage.postgres import PostgresMirror

psycopg = pytest.importorskip("psycopg")

_SSL_REQUEST = 80877103
_GSS_REQUEST = 80877104


def _recv_exact(c: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = c.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("peer closed")
        buf += chunk
    return buf


def _msg(kind: bytes, body: bytes = b"") -> bytes:
    return kind + struct.pack("!I", len(body) + 4) + body


class FakePostgres:
    """Speaks just enough of the v3 protocol to be a server psycopg trusts.

    ``answer=False`` completes the handshake and then reads every query without
    ever replying: the peer gone silent. ``answer=True`` replies to each query
    with an empty two-column result, after ``delay`` seconds.
    """

    def __init__(self, *, answer: bool, delay: float = 0.0):
        self.answer, self.delay = answer, delay
        self.accepts = 0
        self.queries = 0
        self._conns: list[socket.socket] = []
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port = self._sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    @property
    def dsn(self) -> str:
        return (f"postgresql://u:p@127.0.0.1:{self.port}/d"
                "?sslmode=disable&gssencmode=disable")

    def close(self) -> None:
        # Closing the server's side is what lets a still-blocked client (the
        # defect reinstated) see EOF and finish, so no thread outlives the test.
        for c in list(self._conns):
            with contextlib.suppress(OSError):
                c.close()
        with contextlib.suppress(OSError):
            self._sock.close()

    def _serve(self) -> None:
        while True:
            try:
                c, _ = self._sock.accept()
            except OSError:
                return
            self.accepts += 1
            self._conns.append(c)
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _handle(self, c: socket.socket) -> None:
        with contextlib.suppress(ConnectionError, OSError):
            while True:
                (n,) = struct.unpack("!I", _recv_exact(c, 4))
                body = _recv_exact(c, n - 4)
                (code,) = struct.unpack("!I", body[:4])
                if code in (_SSL_REQUEST, _GSS_REQUEST):
                    c.sendall(b"N")
                    continue
                break
            out = _msg(b"R", struct.pack("!I", 0))
            for k, v in (("server_version", "16.0"), ("client_encoding", "UTF8"),
                         ("standard_conforming_strings", "on"),
                         ("DateStyle", "ISO, MDY"), ("TimeZone", "UTC"),
                         ("integer_datetimes", "on")):
                out += _msg(b"S", k.encode() + b"\0" + v.encode() + b"\0")
            out += _msg(b"K", struct.pack("!II", 1, 2))
            out += _msg(b"Z", b"I")
            c.sendall(out)
            seen: list[bytes] = []
            while True:
                kind = _recv_exact(c, 1)
                (n,) = struct.unpack("!I", _recv_exact(c, 4))
                _recv_exact(c, n - 4)
                if kind == b"X":
                    return
                if kind in (b"P", b"B", b"D", b"E", b"Q"):
                    seen.append(kind)
                if kind not in (b"S", b"Q"):
                    continue
                self.queries += 1
                if not self.answer:
                    seen.clear()
                    continue                     # read it, never reply
                time.sleep(self.delay)
                reply = b""
                for k in seen:
                    if k == b"P":
                        reply += _msg(b"1")
                    elif k == b"B":
                        reply += _msg(b"2")
                    elif k in (b"D", b"Q"):
                        fields = b""
                        for name in (b"table_name", b"column_name"):
                            fields += name + b"\0" + struct.pack(
                                "!IhIhih", 0, 0, 25, -1, -1, 0)
                        reply += _msg(b"T", struct.pack("!h", 2) + fields)
                    if k in (b"E", b"Q"):
                        reply += _msg(b"C", b"SELECT 0\0")
                reply += _msg(b"Z", b"I")
                seen.clear()
                c.sendall(reply)


@pytest.fixture
def ledger():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    yield conn
    conn.close()


def _run_bounded(fn, wait: float):
    """Run ``fn`` on a thread; return (finished, result, seconds)."""
    box: dict = {}

    def go():
        box["result"] = fn()

    started = time.monotonic()
    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(wait)
    return (not th.is_alive(), box.get("result"),
            time.monotonic() - started)


def test_a_mirror_query_the_server_never_answers_does_not_hang_the_loop(
        tmp_path, ledger):
    """The mistake: only the dial had a timeout, so a silent peer held the loop.

    Measured on the unfixed code: ``mirror_local`` still blocked after 40s. The
    bound here is one second, so ten seconds is generous for the fixed code and
    far short of the two hours the operating system would take.
    """
    server = FakePostgres(answer=False)
    try:
        mirror = PostgresMirror(dsn=server.dsn,
                                queue_path=tmp_path / "q.db")
        mirror.statement_timeout_s = 1.0
        finished, copied, took = _run_bounded(
            lambda: mirror.mirror_local(ledger), wait=10.0)
        assert finished, "mirror_local was still blocked on a silent server"
        assert copied == 0
        assert took < 8.0
        assert server.queries >= 1, "the query must have reached the server"
        # Said, not absorbed: the panel reads `last_error`.
        assert mirror.last_error and "exceeded" in mirror.last_error
        assert mirror.status()["connected"] is False
    finally:
        server.close()


def test_a_severed_mirror_is_not_redialled_in_the_same_cycle(tmp_path, ledger):
    """The mistake: a bounded hang redialled at once, and paid the bound again.

    ``_mirror_ledger`` calls ``drain`` straight after ``mirror_local``, and
    ``config_table`` writes on the same mirror. Without the breaker a severed
    statement is followed by a fresh dial to the same silent host, which costs
    the connect timeout and then another full statement bound.
    """
    server = FakePostgres(answer=False)
    try:
        mirror = PostgresMirror(dsn=server.dsn,
                                queue_path=tmp_path / "q.db")
        mirror.statement_timeout_s = 1.0
        # Something queued, so `drain` has a reason to dial.
        mirror._enqueue("bot_config", {"key": "k", "value": "v"}, "key")

        def cycle():
            mirror.mirror_local(ledger)
            return mirror.drain(limit=200), mirror.write(
                "bot_config", {"key": "k2", "value": "v"}, conflict_key="key")

        finished, result, took = _run_bounded(cycle, wait=15.0)
        assert finished
        assert result == (0, True), "drain sends nothing; the write is queued"
        assert server.accepts == 1, "the silent host was dialled again"
        assert took < 5.0
        assert mirror.pending() == 2
    finally:
        server.close()


def test_a_slow_answer_inside_the_bound_is_not_severed(tmp_path, ledger):
    """Requirement zero: the bound must not cut a Supabase that is merely slow.

    The server answers every query after 0.4s against a 2s bound, three cycles
    running. The same connection must serve all of them -- one dial, no error --
    because a guard that severed a working mirror would stop it copying the
    trade record at all.
    """
    server = FakePostgres(answer=True, delay=0.4)
    try:
        mirror = PostgresMirror(dsn=server.dsn,
                                queue_path=tmp_path / "q.db")
        mirror.statement_timeout_s = 2.0
        # A slow server spends the whole stage budget on the first cycle (the
        # schema apply), so the wait follows the budget: a fixed 15 s was the
        # old 12 s budget plus room, and failed at 15.05 s when it became 15 s.
        wait = mirror.stage_budget_s + 5.0
        for _ in range(3):
            finished, copied, _took = _run_bounded(
                lambda: mirror.mirror_local(ledger), wait=wait)
            assert finished
            assert copied == 0
            # Each cycle re-asks nothing: the probes are cached per connection,
            # so force them again to put a query on the wire every time.
            mirror._pg_columns = mirror._pg_unique = None
        time.sleep(2.5)            # longer than the bound: no late severing
        assert mirror.last_error is None
        assert mirror.status()["connected"] is True
        assert server.accepts == 1
        assert server.queries >= 6
        # "no such table" is what an empty information_schema means; it proves
        # the answer was read rather than timed out.
        assert mirror.unkeyed.get("option_contract") == "no such table in Postgres"
    finally:
        mirror.close()
        server.close()
