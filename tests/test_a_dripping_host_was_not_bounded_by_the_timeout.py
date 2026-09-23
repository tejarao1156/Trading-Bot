"""A host that sent one byte at a time was never timed out.

Audit finding DS-4 (BLIND-RUN-BCD-W2 survivor 3). ``Fetcher`` built its client
with ``httpx.Client(timeout=timeout_s)``, and httpx applies that figure to each
socket phase separately -- connect, each read, each write -- never to the whole
request. A host that sends a byte inside every read window never trips it. The
triager's loopback server sent 12 bytes 0.5 s apart and
``Fetcher(timeout_s=1.0, max_retries=0).get()`` returned 200 after 5.55 s.

``fetch_chain`` runs on the trading loop, so a trickling Cboe CDN would have held
the whole cycle -- exits included -- for as long as it cared to trickle.

The body is now read against a wall-clock deadline of ``timeout_s`` per attempt.
The check runs as each chunk lands, so the worst case is the deadline plus one
read-phase timeout: bounded, where it was not bounded at all.
"""
from __future__ import annotations

import datetime as dt
import gzip
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from tbot.data.fetch import Fetcher
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 23, 14, 0, tzinfo=dt.UTC)


def _serve(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    server.daemon_threads = True
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


class _Drip(BaseHTTPRequestHandler):
    """200, then one byte every 0.2 s for 12 s. Each gap is inside any read timeout."""

    def do_GET(self):
        n = 60
        self.send_response(200)
        self.send_header("Content-Length", str(n))
        self.end_headers()
        try:
            for _ in range(n):
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(0.2)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):                  # keep the test output clean
        pass


class _Steady(BaseHTTPRequestHandler):
    """A normal body in quick chunks: the case that must keep working."""

    BODY = b"y" * 200_000

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.BODY)))
        self.end_headers()
        for i in range(0, len(self.BODY), 20_000):
            self.wfile.write(self.BODY[i:i + 20_000])
            self.wfile.flush()
            time.sleep(0.01)

    def log_message(self, *a):
        pass


@pytest.fixture()
def registry():
    r = SourceRegistry()
    r.register("cboe_delayed", critical=True, expected_gap_s=900)
    return r


def test_a_dripping_host_was_not_bounded_by_the_timeout(registry):
    """The named regression: timeout_s=1.0 must bound the request, not each byte."""
    server = _serve(_Drip)
    f = Fetcher(registry=registry, timeout_s=1.0, max_retries=0)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/chain.json"
        started = time.monotonic()
        r = f.get(url, source="cboe_delayed", now=T0)
        spent = time.monotonic() - started
    finally:
        f.close()
        server.shutdown()
        server.server_close()

    # Deadline (1.0 s) plus at most one read-phase timeout (1.0 s), plus slack
    # for a loaded CI box. The unfixed code takes the full 12 s drip.
    assert spent < 2.75, f"a 1.0 s timeout let one request run {spent:.2f}s"
    assert not r.ok, "a body cut off at the deadline was handed back as a 200"
    assert registry.get("cboe_delayed").consecutive_failures == 1


def test_a_body_that_arrives_steadily_is_still_read_whole(registry):
    """Requirement zero: a normal response is not cut short by the deadline."""
    server = _serve(_Steady)
    f = Fetcher(registry=registry, timeout_s=5.0, max_retries=0)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/chain.json"
        r = f.get(url, source="cboe_delayed", now=T0)
    finally:
        f.close()
        server.shutdown()
        server.server_close()
    assert r.ok and r.status == 200
    assert r.body == _Steady.BODY


def test_a_gzip_body_is_still_handed_back_decoded(registry):
    """The client sends ``Accept-Encoding: gzip``; a streamed read must decode
    exactly as ``resp.content`` did, or every parser reads compressed bytes."""
    raw = b'{"data": "' + b"z" * 50_000 + b'"}'
    packed = gzip.compress(raw)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=packed,
                              headers={"Content-Encoding": "gzip", "ETag": '"e1"'})

    f = Fetcher(registry=registry, max_retries=0,
                _client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = f.get("https://cdn.example.test/c.json", source="cboe_delayed", now=T0)
    assert r.ok and r.body == raw
    # And the cache kept the decoded body and the validator, as before.
    assert f._cache["https://cdn.example.test/c.json"].body == raw
    assert f._cache["https://cdn.example.test/c.json"].etag == '"e1"'
