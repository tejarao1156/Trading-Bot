"""The measured-quotes reader, the one time it was armed on the live host.

On 2026-09-19 ``TBOT_WEBULL_QUOTES`` was set from 16:18:53 to 20:04:38 against a
malformed endpoint, and every request failed fast. Read back afterwards from the
host's own logs:

* ``logs/tbot.out.log`` carried **136** ``x-app-key`` occurrences, all from that
  window, and ``./webull_data_sdk.log`` in the repository root held a request
  dump with ``x-app-key`` and ``x-signature`` in clear. The SDK's
  ``DataClient._init_logger`` attaches a stdout handler and a file handler to
  any client that has not already said it has loggers, and
  ``webull.core.client`` logs the whole request dict, headers included, on
  every HTTP error. ``broker/webull.py`` silences its own client; the quotes
  reader did not.
* The ERROR lines per hour were 6, 22, 38, 54, 16 -- that is 1+2+3,
  4+..+7, 8+..+11, 12+..+15, 16: **one extra handler per attempt**, because
  ``_api`` is cached only on success, so every failure built a fresh
  ``DataClient`` and a fresh stdout handler. The leak grew quadratically.
* 16 consecutive ``snapshot failed ... (ClientException)`` lines, one per
  attempt, no breaker, and the cause -- a DNS failure on
  ``api.webull.com%20...`` -- named only in the leaked dump, never in the bot's
  own line.

And one not exercised live, found by reading the SDK: ``ApiClient`` defaults
``token_check_duration_seconds`` to **300**, and a PENDING data token makes
``DataClient.__init__`` sit in a ``time.sleep`` loop for all of it -- on the
cycle thread, since ``fetch_chain`` is synchronous.

Every test here is named after one of those, and none reaches a network: each
SDK call that would is replaced at its seam.
"""
from __future__ import annotations

import logging
import types

import pytest

from tbot.data.quote_overlay import Overlay
from tbot.data.webull_quotes import (
    WebullQuotes,
    overlay_from_snapshot,
    quote_from_snapshot,
)
from tests.test_webull_quotes import LIVE_ROW

SENTINEL_KEY = "APPKEY-SENTINEL-7Q2"
SENTINEL_SECRET = "SECRET-SENTINEL-9Z4"
SYMBOL = "TSLA260921C00370000"


class _Clock:
    """Monotonic seconds that move only when told to, or when slept on."""

    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now

    def time(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += max(0.0, float(s))


@pytest.fixture
def sdk_logging_restored():
    """Put the SDK's loggers back exactly as the test found them.

    The unfixed code attaches handlers -- one of them an open file -- to
    ``webull.core``; the fixed code changes ``webull``'s level and
    propagation. Neither may leak into the next test.
    """
    names = ("webull", "webull.core", "webull.core.client")
    saved = {n: (list(logging.getLogger(n).handlers),
                 logging.getLogger(n).level,
                 logging.getLogger(n).propagate) for n in names}
    yield
    for n, (handlers, level, propagate) in saved.items():
        lg = logging.getLogger(n)
        for h in list(lg.handlers):
            if h not in handlers:
                lg.removeHandler(h)
                h.close()
        lg.setLevel(level)
        lg.propagate = propagate


@pytest.fixture
def sdk_sandbox(tmp_path, monkeypatch, sdk_logging_restored):
    """The SDK may write only inside ``tmp_path``: its log and its token file."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WEBULL_OPENAPI_TOKEN_DIR", str(tmp_path / "tok"))
    return tmp_path


# ------------------------------------------------------------ finding 38
def test_every_failed_quote_request_wrote_the_data_app_key_to_stdout(
        sdk_sandbox, monkeypatch, capsys, caplog):
    """The SDK logged the request headers, key included, and each retry added
    one more stdout handler.

    The initializer is replaced by what the SDK does on a failed request: log
    the request dict at ERROR from ``webull.core.client`` and raise. Nothing is
    dialled. The bot's own warning must still name the cause -- with the
    credentials cut out of it, in case a vendor ever echoes them back.
    """
    from webull.core.exception.exceptions import ClientException
    from webull.core.http.initializer.client_initializer import (
        ClientInitializer,
    )

    def failing_init(api_client):
        logging.getLogger("webull.core.client").error(
            "get_response exception. %s",
            {"headers": {"x-app-key": api_client.get_app_key(),
                         "x-signature": "sig"}})
        raise ClientException(
            "SDK.HttpError",
            f"Failed to resolve 'api.webull.com%20%20' key={SENTINEL_KEY}")

    monkeypatch.setattr(ClientInitializer, "initializer",
                        staticmethod(failing_init))
    core = logging.getLogger("webull.core")
    handlers_before = len(core.handlers)

    q = WebullQuotes(app_key=SENTINEL_KEY, app_secret=SENTINEL_SECRET)
    with caplog.at_level(logging.DEBUG):
        for _ in range(2):
            assert q.snapshot([SYMBOL]) == {}

    out = capsys.readouterr()
    assert SENTINEL_KEY not in out.out and SENTINEL_KEY not in out.err, (
        "the data App Key reached the process's stdout/stderr, which launchd "
        "writes to logs/tbot.out.log")
    assert not (sdk_sandbox / "webull_data_sdk.log").exists(), (
        "the SDK wrote its request log into the working directory -- on the "
        "live host that is the repository root")
    assert len(core.handlers) == handlers_before, (
        f"{len(core.handlers) - handlers_before} handler(s) were attached to "
        "the SDK logger; one per failed attempt is how the leak grew "
        "quadratically")
    assert SENTINEL_KEY not in caplog.text
    # And the bot's own line says WHY, which it did not on 2026-09-19.
    assert "Failed to resolve" in caplog.text


# ------------------------------------------------------------ finding 39
def test_a_pending_data_token_held_the_cycle_for_three_hundred_seconds(
        sdk_sandbox, monkeypatch):
    """``DataClient.__init__`` polls a PENDING token with ``time.sleep`` for
    ``token_check_duration_seconds`` -- 300 by default -- on the cycle thread.

    The SDK's own loop runs here for real, against a clock that moves only
    when it sleeps, with the three venue calls it makes replaced by answers a
    venue with token checking on and 2FA unapproved would give. However long
    the loop sleeps is how long a live cycle would have stood still.
    """
    from webull.core.http.initializer.config import config_operation
    from webull.core.http.initializer.token import token_manager, token_operation

    class Resp:
        def __init__(self, body):
            self.status_code = 200
            self._body = body

        def json(self):
            return self._body

    pending = {"token": "tok-pending", "expires": 9_999_999_999_000,
               "status": "PENDING"}
    monkeypatch.setattr(config_operation.ConfigOperation, "get_config",
                        lambda self: Resp({"token_check_enabled": True}))
    monkeypatch.setattr(token_operation.TokenOperation, "create_token",
                        lambda self, token: Resp(dict(pending)))
    monkeypatch.setattr(token_operation.TokenOperation, "check_token",
                        lambda self, token: Resp(dict(pending)))
    clock = _Clock()
    monkeypatch.setattr(token_manager, "time",
                        types.SimpleNamespace(time=clock.time,
                                              sleep=clock.sleep))

    from tbot.app import QUOTE_OVERLAY_BUDGET_S

    q = WebullQuotes(app_key=SENTINEL_KEY, app_secret=SENTINEL_SECRET)
    started = clock.now
    assert q.snapshot([SYMBOL]) == {}
    held = clock.now - started
    assert held <= QUOTE_OVERLAY_BUDGET_S, (
        f"building the data client slept {held:.0f}s waiting for a token "
        f"nobody approved; the whole overlay's budget is "
        f"{QUOTE_OVERLAY_BUDGET_S:.0f}s and this runs on the cycle thread")


# ------------------------------------------------------------ finding 40
class _Dead:
    """A venue that fails every request, fast, and counts how often it is asked."""

    def __init__(self) -> None:
        self.calls = 0

    def get_option_snapshot(self, symbols, category):
        self.calls += 1
        raise RuntimeError("Failed to resolve 'api.webull.com%20%20'")


class _Flaky:
    """Fails where the script says ``False``, answers where it says ``True``."""

    def __init__(self, script: list[bool]) -> None:
        self.script = list(script)
        self.calls = 0

    def get_option_snapshot(self, symbols, category):
        ok = self.script[self.calls % len(self.script)]
        self.calls += 1
        if not ok:
            raise RuntimeError("read timed out")
        return [LIVE_ROW]


def _reader(api, clock) -> WebullQuotes:
    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = api
    q._clock = clock
    return q


def test_a_host_that_failed_every_request_was_dialled_every_cycle_forever(
        caplog):
    """No breaker: a dead host -- the production host, which also takes
    real-money orders -- was asked on every chain fetch, indefinitely."""
    from tbot.data.webull_quotes import BREAKER_COOLDOWN_S, BREAKER_THRESHOLD

    dead, clock = _Dead(), _Clock()
    q = _reader(dead, clock)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_quotes"):
        for _ in range(20):
            assert q.snapshot([SYMBOL]) == {}
            clock.now += 30.0      # a cycle; 20 of them stay inside one cooldown
    assert dead.calls == BREAKER_THRESHOLD, (
        f"a host that failed {BREAKER_THRESHOLD} times running was asked "
        f"{dead.calls} times; it should have been left alone for "
        f"{BREAKER_COOLDOWN_S:.0f}s")
    assert "not asking" in caplog.text
    assert "Failed to resolve" in caplog.text, (
        "the log named the exception class and not the cause")

    # After the cooldown, one probe. It fails, so the breaker re-opens at once
    # rather than granting another three.
    clock.now += BREAKER_COOLDOWN_S + 1
    q.snapshot([SYMBOL])
    assert dead.calls == BREAKER_THRESHOLD + 1
    for _ in range(5):
        q.snapshot([SYMBOL])
    assert dead.calls == BREAKER_THRESHOLD + 1


def test_a_transient_failure_never_stops_a_working_source():
    """Requirement zero, the other direction: the breaker must not cost a
    source that works. Two failures then a success, repeated, never opens it,
    and every success is returned in full."""
    from tbot.data.webull_quotes import BREAKER_THRESHOLD

    script = [False] * (BREAKER_THRESHOLD - 1) + [True]
    flaky, clock = _Flaky(script), _Clock()
    q = _reader(flaky, clock)
    answered = 0
    rounds = 4 * len(script)
    for _ in range(rounds):
        answered += len(q.snapshot([SYMBOL]))
    assert flaky.calls == rounds, "a working source was left unasked"
    assert answered == rounds // len(script)


def test_a_host_that_recovers_is_asked_every_cycle_again():
    """Once the cooldown's probe succeeds the breaker is fully closed: the
    very next failure counts from one, not from where the outage left off."""
    from tbot.data.webull_quotes import BREAKER_COOLDOWN_S, BREAKER_THRESHOLD

    dead, clock = _Dead(), _Clock()
    q = _reader(dead, clock)
    for _ in range(BREAKER_THRESHOLD):
        q.snapshot([SYMBOL])
    clock.now += BREAKER_COOLDOWN_S + 1
    healthy = _Flaky([True])
    q._api = healthy
    for _ in range(5):
        assert set(q.snapshot([SYMBOL])) == {SYMBOL}
    assert healthy.calls == 5
    # One new failure after recovery must not re-open it.
    q._api = _Dead()
    q.snapshot([SYMBOL])
    q._api = healthy
    assert set(q.snapshot([SYMBOL])) == {SYMBOL}


# ------------------------------------------------------------ finding 42
@pytest.mark.parametrize("field, vendor_key", [
    ("iv", "imp_vol"), ("delta", "delta"), ("gamma", "gamma"),
    ("theta", "theta"), ("vega", "vega"), ("open_interest", "open_interest"),
])
def test_an_omitted_greek_or_open_interest_reached_the_overlay_as_a_vendor_zero(
        field, vendor_key):
    """The overlay is built from a quote that has already put 0.0 in every
    field the vendor left out. Only ``or None`` and the ``*_known`` flag stand
    between that zero and an overlay that fills a gap with it under the
    vendor's name -- a partial greek set completed with an invented gamma, or
    an unknown open interest turned into a real zero the liquidity rule then
    refuses. Nothing in the suite called ``overlay_from_snapshot``, so a
    refactor that dropped either guard stayed green."""
    row = dict(LIVE_ROW)
    del row[vendor_key]
    snap = quote_from_snapshot(row)
    assert snap is not None
    overlay = overlay_from_snapshot(snap)
    assert getattr(overlay, field) is None, (
        f"{vendor_key} was absent from the vendor row and the overlay offers "
        f"{getattr(overlay, field)!r} under {overlay.source!r}")
    if field in ("iv", "delta", "gamma", "theta"):
        assert overlay.greek_set is None, (
            "a greek set with a missing member was offered as complete")


def test_every_field_the_vendor_did_publish_reaches_the_overlay_unchanged():
    """The other direction: the guards must not drop anything real."""
    overlay = overlay_from_snapshot(quote_from_snapshot(LIVE_ROW))
    assert isinstance(overlay, Overlay)
    assert (overlay.iv, overlay.delta, overlay.gamma, overlay.theta,
            overlay.vega, overlay.open_interest) == (
        0.2663, 0.2627, 0.037, -0.5023, 0.1079, 3270.0)
    assert (overlay.bid_size, overlay.ask_size) == (1.0, 2.0)
    assert overlay.greek_set is not None
