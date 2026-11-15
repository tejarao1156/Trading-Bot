"""``scripts/webull_stream_probe.py``: the read-only probe of Webull's PUSH
market-data stream, run by the operator after the close.

The probe answers one question no document can: is this account's DATA key
entitled to push quotes for US_STOCK and US_OPTION, and at what message rate.
Every test is named after the mistake it guards, and each was shown to fail with
that mistake put back (the mutation list is in the commit message). Nothing here
touches the network and no test holds a credential: the stream client is a fake
that runs its callbacks on a real thread, the way the SDK's paho loop does, and
its signatures are held to the installed SDK's own by
``test_the_fake_client_drifted_from_the_sdk`` so that a green suite cannot be a
fixture talking to itself. The real decoders are driven by
``test_the_probe_could_not_read_the_sdks_own_decoded_messages``.
"""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import datetime as dt
import importlib.util
import inspect
import io
import json
import logging
import os
import re
import stat
import sys
import threading
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "webull_stream_probe.py"
SRC = ROOT / "src"
DOC = ROOT / "docs" / "realtime-feed-probe.md"


def _load():
    spec = importlib.util.spec_from_file_location("webull_stream_probe", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module           # dataclass annotations resolve through it
    spec.loader.exec_module(module)
    return module


probe = _load()
ET = probe.ET

KEY = "sentinel-app-key-7f3a9c1e5b2d4a60"
SECRET = "sentinel-app-secret-0b8d6f4e2a1c9375"
BEARER = "Bearer sentinel-token-abcdef0123456789"
ENV = {"WEBULL_DATA_APP_KEY": KEY, "WEBULL_DATA_APP_SECRET": SECRET}
OPTION = "TSLA261014C00380000"

# 2026-10-14 is a Wednesday and a full session; 2026-10-17 is a Saturday.
OPEN = dt.datetime(2026, 10, 14, 11, 0, tzinfo=ET)
BEFORE_OPEN = dt.datetime(2026, 10, 14, 9, 29, 30, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 10, 14, 17, 0, tzinfo=ET)
SATURDAY = dt.datetime(2026, 10, 17, 12, 0, tzinfo=ET)
THANKSGIVING = dt.datetime(2026, 11, 26, 11, 0, tzinfo=ET)
EARLY_CLOSE_BEFORE = dt.datetime(2026, 11, 27, 12, 30, tzinfo=ET)
EARLY_CLOSE_AFTER = dt.datetime(2026, 11, 27, 14, 0, tzinfo=ET)


# --------------------------------------------------------------- SDK-shaped fakes
class ConnectException(Exception):
    """Named and shaped like ``webull.data.internal.exceptions.ConnectException``."""

    def __init__(self, rc_code, msg=""):
        super().__init__(f"rc code: {rc_code}, msg: {msg}")
        self.error_code = rc_code
        self.error_msg = msg


class LoopException(Exception):
    def __init__(self, code):
        super().__init__(f"loop ack code: {code}")
        self.error_code = code
        self.error_msg = ""


class SdkServerError(Exception):
    """Shaped like ``webull.core.exception.exceptions.ServerException``."""

    def __init__(self, code, msg, http_status):
        super().__init__(f"HTTP Status: {http_status}, Code: {code}, Msg: {msg}")
        self.error_code = code
        self.error_msg = msg
        self.http_status = http_status


class ClientException(Exception):
    """Named and shaped like ``webull.core.exception.exceptions.ClientException``:
    ``str`` is ``"<code> <message>"``."""

    def __init__(self, code, msg=""):
        super().__init__(f"{code} {msg}")
        self.error_code = code
        self.error_msg = msg


class SdkTransportError(Exception):
    """Shaped like ``ClientException(code="SDK.HttpError", ...)``."""

    def __init__(self, msg):
        super().__init__(f"SDK.HttpError {msg}")
        self.error_code = "SDK.HttpError"
        self.error_msg = msg


def now_ms(age_s: float = 0.0) -> int:
    return int((time.time() - age_s) * 1000)


def quote(symbol, bid, ask, *, ts_ms=None, bid_size="100", ask_size="200", stamp=True):
    basic = SimpleNamespace(
        symbol=symbol, instrument_id="1", trading_session="REGULAR",
        timestamp=(now_ms() if ts_ms is None else ts_ms) if stamp else 0)
    return SimpleNamespace(
        basic=basic,
        bids=[SimpleNamespace(price=None if bid is None else Decimal(str(bid)), size=bid_size)],
        asks=[SimpleNamespace(price=None if ask is None else Decimal(str(ask)), size=ask_size)])


def snapshot(symbol, price, *, ts_ms=None):
    return SimpleNamespace(
        basic=SimpleNamespace(symbol=symbol, instrument_id="1", trading_session="REGULAR",
                              timestamp=now_ms() if ts_ms is None else ts_ms),
        price=Decimal(str(price)))


def stock_msgs(n=6, *, age_s=0.0, symbol="TSLA"):
    ts = now_ms(age_s)
    out = [("quote", quote(symbol, 401.00 + 0.01 * i, 401.02 + 0.01 * i, ts_ms=ts))
           for i in range(n)]
    out.append(("snapshot", snapshot(symbol, 401.01, ts_ms=ts)))
    return out


def option_msgs(n=5, *, age_s=0.0, symbol=OPTION):
    ts = now_ms(age_s)
    return [("quote", quote(symbol, 4.10 + 0.05 * i, 4.20 + 0.05 * i, ts_ms=ts))
            for i in range(n)]


@dataclasses.dataclass
class Script:
    """What the fake stream does. ``connect``: 0 accepts, an int refuses with
    that rc, ``"hang"`` never answers, an exception is raised by the loop."""

    connect: Any = 0
    messages: list = dataclasses.field(default_factory=list)
    subscribe_errors: dict = dataclasses.field(default_factory=dict)
    confirm: bool = True
    end_with: BaseException | None = None
    reconnect: bool = False
    on_subscribe: Callable[[], None] | None = None
    token: str | None = None                  # what the client's get_token() returns
    late_connack: bool = False                # the CONNACK lands after the disconnect


class _FakeDecoder:
    def register_payload_decoder(self, payload_type, decoder):
        return None

    def decode(self, message):
        if isinstance(message.payload, Exception):
            raise message.payload
        return (message.topic, message.payload)


class FakeStream:
    """The ``DataStreamingClient`` surface the probe uses, with the SDK's own
    parameter names. ``connect_and_loop_forever`` blocks until ``disconnect`` the
    way paho's loop does, and runs the connect callback on this thread."""

    def __init__(self, script: Script, **kw):
        self.script = script
        self.kw = kw
        self.events: list[str] = []
        self.subscribe_calls: list[tuple] = []
        self.unsubscribe_calls: list[dict] = []
        self.disconnect_calls = 0
        self.logger_enable_seen: Any = "never called"
        self.api_client = SimpleNamespace(
            _connect_timeout=None, _read_timeout=None,
            _token_check_duration_seconds=300, _token_check_interval_seconds=5,
            get_token=lambda: script.token)
        self._quotes_decoder = _FakeDecoder()
        self._on_connect = None
        self._on_message = None
        self._on_subscribed = None
        self._stop = threading.Event()
        self._delivered = False
        self.loop_finished = threading.Event()

    on_connect_success = property(lambda s: s._on_connect,
                                  lambda s, f: setattr(s, "_on_connect", f))
    on_quotes_message = property(lambda s: s._on_message,
                                 lambda s, f: setattr(s, "_on_message", f))
    on_subscribe_success = property(lambda s: s._on_subscribed,
                                    lambda s, f: setattr(s, "_on_subscribed", f))

    def subscribe(self, symbols, category, sub_types, depth=None, overnight_required=None):
        self.events.append("subscribe")
        self.subscribe_calls.append((tuple(symbols), category, tuple(sub_types)))
        if self.script.on_subscribe is not None:
            self.script.on_subscribe()
        error = self.script.subscribe_errors.get(category)
        if error is not None:
            raise error
        if self.script.confirm and self._on_subscribed is not None:
            self._on_subscribed(self, self.api_client, "session")
        # The scripted messages arrive on the first accepted subscribe, on this
        # same network thread, so they are in the collector before the probe's
        # listen window opens: a loaded machine cannot make a test miss them.
        if not self._delivered:
            self._delivered = True
            for topic, payload in self.script.messages:
                self.deliver(topic, payload)

    def unsubscribe(self, symbols=None, category=None, sub_types=None, unsubscribe_all=False):
        self.events.append("unsubscribe")
        self.unsubscribe_calls.append({"symbols": symbols, "category": category,
                                       "sub_types": sub_types, "unsubscribe_all": unsubscribe_all})

    def disconnect(self, reasoncode=None, properties=None):
        self.events.append("disconnect")
        self.disconnect_calls += 1
        self._stop.set()

    def set_token_dir(self, token_dir):
        self.token_dir = token_dir

    def deliver(self, topic, payload):
        decoded = self._quotes_decoder.decode(SimpleNamespace(topic=topic, payload=payload))
        if decoded and self._on_message is not None:
            self._on_message(self, decoded[0], decoded[1])

    def connect_and_loop_forever(self, timeout=1, logger_enable=True, customer_logger=None):
        self.logger_enable_seen = logger_enable
        try:
            connect = self.script.connect
            if connect == "hang":
                self._stop.wait()
                if self.script.late_connack:
                    self._on_connect(self, self.api_client, "session")
                return
            if isinstance(connect, BaseException):
                raise connect
            if isinstance(connect, int) and connect != 0:
                raise ConnectException(connect, "refused")
            self._on_connect(self, self.api_client, "session")
            if self.script.reconnect:
                self._on_connect(self, self.api_client, "session")
            if self.script.end_with is not None:
                raise self.script.end_with
            self._stop.wait()
            raise LoopException(4)        # what the SDK raises after a disconnect
        finally:
            self.loop_finished.set()


class Factory:
    def __init__(self, script: Script):
        self.script = script
        self.made: list[FakeStream] = []

    def __call__(self, **kw):
        stream = FakeStream(self.script, **kw)
        self.made.append(stream)
        return stream


@dataclasses.dataclass
class Result:
    code: int
    summary: dict | None
    stdout: str
    stderr: str
    factory: Factory

    @property
    def stream(self) -> FakeStream:
        assert self.factory.made, "no stream client was built"
        return self.factory.made[0]


def run(argv=(), *, script=None, now=AFTER_CLOSE, env=None, loader=None,
        listen="0.05") -> Result:
    factory = Factory(script or Script())
    stdout, stderr = io.StringIO(), io.StringIO()
    code = probe.main(
        ["--seconds", listen, "--connect-timeout", "1", *argv],
        environ=dict(ENV if env is None else env), clock=lambda: now,
        client_factory=factory, env_loader=loader, stdout=stdout, stderr=stderr)
    text = stdout.getvalue()
    summary = json.loads(text) if text.strip() else None
    return Result(code, summary, text, stderr.getvalue(), factory)


def streaming(*, option=True, **kw) -> Script:
    messages = stock_msgs() + (option_msgs() if option else [])
    return Script(messages=messages, **kw)


# =================================================== requirement zero, the wiring
def test_nothing_in_the_bot_imports_the_probe():
    """The probe is a hand-run script. Nothing under ``src/`` may import it, so
    the bot cannot behave differently because it exists."""
    offenders = [str(p.relative_to(ROOT)) for p in SRC.rglob("*.py")
                 if "webull_stream_probe" in p.read_text()]
    assert offenders == []


# ================================================================ no order client
#
# What the probe may reach is not "nothing under tbot.broker". The bot's own
# `.env` loader lives in `tbot.storage.postgres`, which imports `tbot.storage.db`,
# which imports the order MODEL (`tbot.broker.base`: the abstract `Broker`, its
# `submit` and `cancel` abstract methods, `OrderStatus`) and the risk and engine
# modules that the storage layer's own tables are built from. Reading the
# credentials through the bot's loader, as the brief requires, therefore drags
# those in; the alternative is a second parser that opens the file itself, which
# the brief forbids. So the invariant is the one that matters: no VENUE client is
# reachable. No module in the closure imports the SDK's trade package or a
# `TradeClient`; the only module under `tbot.broker` reached is the abstract base
# (and its fee table); no concrete broker, no registry and no app module; and the
# only order verbs defined anywhere in the closure are that base's two abstract
# methods. A concrete broker entering the closure fails this.
_ALLOWED_BROKER_MODULES = frozenset({"tbot.broker", "tbot.broker.base", "tbot.broker.fees"})
_ALLOWED_ORDER_DEFS = frozenset({("tbot.broker.base", "submit"), ("tbot.broker.base", "cancel")})
_FORBIDDEN_PREFIXES = ("tbot.broker", "tbot.app")
_ORDER_DEF = re.compile(
    r"^(place|submit|cancel|amend|replace|modify|preview)(_|$)|"
    r"^order_(preview|place|submit|cancel|amend)")
_ORDER_SOURCE_TOKENS = (
    "TradeClient", "webull.trade", "trade_client", "place_order", "cancel_order",
    "replace_order", "preview_order", "/openapi/trade", "/trade/", "/orders", "/order/",
    "tbot.broker", "WebullBroker", "broker_from_env")


def _imports(path: Path) -> list[str]:
    out: list[str] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.append(node.module)
            out += [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level:
            out.append("<relative>" + (node.module or ""))
    return out


def _module_file(root: Path, name: str) -> Path | None:
    base = root / Path(*name.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


def tbot_closure(entry: Path, root: Path) -> dict[str, Path]:
    """Every ``tbot`` module the entry file can reach by an import statement
    anywhere in it (function bodies included), and the files they live in."""
    seen: dict[str, Path] = {}
    todo = [m for m in _imports(entry) if m.split(".")[0] == "tbot"]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        path = _module_file(root, name)
        if path is None:
            continue                     # `from tbot.x import Name`: Name is not a module
        seen[name] = path
        parts = name.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]
        todo += [m for m in _imports(path) if m.split(".")[0] == "tbot"]
    return seen


def order_capability_findings(
        entry: Path, root: Path, *, allowed_modules: frozenset[str] = frozenset(),
        allowed_defs: frozenset[tuple[str, str]] = frozenset()) -> list[str]:
    """Why ``entry`` can reach an order path, or ``[]`` when nothing says so.

    ``allowed_modules`` and ``allowed_defs`` are the abstract order model a
    caller has decided is acceptable to reach (see the note above); by default
    nothing is."""
    found: list[str] = []
    text = entry.read_text()
    for token in _ORDER_SOURCE_TOKENS:
        if token.lower() in text.lower():
            found.append(f"{entry.name} contains {token!r}")
    for name in _imports(entry):
        if name.startswith("webull.trade") or name.endswith(".TradeClient"):
            found.append(f"{entry.name} imports {name}")
        if name.startswith(_FORBIDDEN_PREFIXES):
            found.append(f"{entry.name} imports {name}")
    for name, path in tbot_closure(entry, root).items():
        if name.startswith(_FORBIDDEN_PREFIXES) and name not in allowed_modules:
            found.append(f"reaches {name}")
        for imported in _imports(path):
            if imported.startswith("webull.trade") or imported.endswith(".TradeClient"):
                found.append(f"{name} imports {imported}")
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                    and _ORDER_DEF.search(node.name)
                    and (name, node.name) not in allowed_defs):
                found.append(f"{name} defines {node.name}()")
    return found


def test_the_probe_imported_the_trade_client():
    """No venue client is reachable: not named in the file, not imported by any
    module the file can reach, no concrete broker, no order verb defined but the
    abstract base's two (see the note above for why that base is reached)."""
    assert order_capability_findings(
        SCRIPT, SRC, allowed_modules=_ALLOWED_BROKER_MODULES,
        allowed_defs=_ALLOWED_ORDER_DEFS) == []
    # the file's OWN imports name nothing of the order side at all
    own = _imports(SCRIPT)
    assert not [m for m in own if m.startswith(("webull.trade", "tbot.broker", "tbot.engine",
                                                 "tbot.risk", "tbot.paper_trading.risk", "tbot.app"))
                or m.endswith(".TradeClient")], own
    closure = tbot_closure(SCRIPT, SRC)
    # the scan is not vacuous: it reads the reader and the loader the probe uses,
    # and it sees the abstract order model it has to allow
    assert "tbot.data.webull_quotes" in closure, sorted(closure)
    assert "tbot.storage.postgres" in closure, sorted(closure)
    assert "tbot.broker.base" in closure, sorted(closure)
    assert not {n for n in closure if n.startswith(_FORBIDDEN_PREFIXES)} - _ALLOWED_BROKER_MODULES
    # and the SDK imports the probe names are only the data side
    sdk = [m for m in own if m.startswith("webull")]
    assert sdk and all(m.startswith(("webull.data", "webull.core")) for m in sdk), sdk


def test_the_order_scan_could_pass_on_a_script_that_reaches_an_order_client(tmp_path):
    """The scanner above must be able to say no. Build a fake tree where the
    probe's reader imports the broker, and scripts that spell a trade call."""
    src = tmp_path / "src" / "tbot"
    (src / "data").mkdir(parents=True)
    (src / "broker").mkdir()
    for pkg in (src, src / "data", src / "broker"):
        (pkg / "__init__.py").write_text("")
    (src / "broker" / "webull.py").write_text("class WebullBroker:\n    def submit(self): ...\n")
    (src / "data" / "reader.py").write_text("from tbot.broker.webull import WebullBroker\n")
    script = tmp_path / "s.py"
    script.write_text("from tbot.data.reader import x\n")
    found = order_capability_findings(script, tmp_path / "src")
    assert any("reaches tbot.broker" in f for f in found), found
    # the allowance for the abstract base is not an allowance for a concrete broker
    allowed = order_capability_findings(
        script, tmp_path / "src", allowed_modules=_ALLOWED_BROKER_MODULES,
        allowed_defs=_ALLOWED_ORDER_DEFS)
    assert any("reaches tbot.broker.webull" in f for f in allowed), allowed
    assert any("tbot.broker.webull defines submit()" in f for f in allowed), allowed
    script.write_text("from webull.trade.trade_client import TradeClient\n")
    assert any("TradeClient" in f for f in order_capability_findings(script, tmp_path / "src"))
    script.write_text('URL = "/openapi/trade/order/place"\n')
    assert order_capability_findings(script, tmp_path / "src")
    script.write_text("def cancel_order():\n    pass\n")
    assert order_capability_findings(script, tmp_path / "src")


def test_the_probe_started_the_stream_through_the_sdk_thread_helper():
    """``connect_and_loop_async`` and ``connect_and_loop_start`` ignore their own
    ``logger_enable`` argument: the SDK's thread target is called with the
    timeout only, so a stdout handler and a ``webull_data_streaming_sdk.log``
    file in the working directory are attached whatever the caller asked for.
    The probe runs ``connect_and_loop_forever`` on its own thread instead."""
    called = {n.func.attr for n in ast.walk(ast.parse(SCRIPT.read_text()))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "connect_and_loop_async" not in called
    assert "connect_and_loop_start" not in called
    assert "connect_and_loop_forever" in called


def test_the_probe_let_the_sdk_log_to_stdout_and_to_a_file():
    result = run(script=streaming())
    assert result.stream.logger_enable_seen is False


def test_the_probe_added_an_identity_to_a_request():
    """The SDK's own headers only. The script builds no header, no user agent,
    no URL, imports no HTTP or socket library of its own, and names no person."""
    text = SCRIPT.read_text()
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            for name in names:
                assert name.split(".")[0] not in {
                    "requests", "httpx", "urllib", "http", "socket", "aiohttp", "paho",
                    "ssl"}, name
        if isinstance(node, ast.keyword):
            assert node.arg not in {"headers", "user_agent", "auth"}, node.arg
        if isinstance(node, ast.Attribute):
            assert node.attr not in {"headers", "add_header", "set_header",
                                     "add_query_param", "add_body_params",
                                     "username_pw_set"}, node.attr
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert not node.value.lower().startswith("user-agent"), node.value
            assert "@" not in node.value, node.value
    assert not re.search(r"aiteam|wybe|tejarao", text, re.I)


def test_the_probe_wrote_a_file_it_was_not_asked_to(tmp_path, monkeypatch):
    """Stdout, and the optional ``--out`` file. The SDK's token file is the
    SDK's, behind the factory the fake replaces; nothing the script does itself
    may create a file."""
    monkeypatch.chdir(tmp_path)
    run(script=streaming())
    assert sorted(os.listdir(tmp_path)) == []
    out = tmp_path / "result.json"
    result = run(["--out", str(out)], script=streaming())
    assert sorted(os.listdir(tmp_path)) == ["result.json"]
    assert json.loads(out.read_text()) == result.summary
    writers: set[str] = set()
    for fn in ast.walk(ast.parse(SCRIPT.read_text())):
        if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for call in ast.walk(fn):
            if not isinstance(call, ast.Call):
                continue
            target = call.func
            name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")
            os_call = (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                       and target.value.id == "os")           # os.replace, os.rename, os.open
            if (name in {"open", "fdopen", "write_text", "write_bytes", "mkdir", "unlink",
                         "symlink_to", "touch"}
                    or (os_call and name in {"replace", "rename", "remove", "chmod"})):
                writers.add(fn.name)
    assert writers == {"write_out"}, f"one write path, and it is write_out: {writers}"


# =================================================================== credentials
def test_the_probe_printed_the_app_secret(tmp_path):
    """The key and the secret go in through the loader seam and come back from
    every place a venue or the SDK would echo them: a refused connect, a refused
    subscribe, a notice, a transport error. None may reach stdout, stderr or the
    ``--out`` file, and neither may a bearer token."""
    echo = f"app_key={KEY} app_secret={SECRET} {BEARER} x-app-key: {KEY}"
    scripts = {
        "connect error": Script(connect=RuntimeError(f"dns failed {echo}")),
        "refused connect": Script(connect=ConnectException(104, echo)),
        "subscribe refused": Script(subscribe_errors={
            "US_STOCK": SdkServerError("UNAUTHORIZED", echo, 401)}),
        "subscribe transport": Script(subscribe_errors={
            "US_STOCK": SdkTransportError(f"read timed out {echo}")}),
        "notice": Script(messages=[
            *stock_msgs(), ("notice", {"type": "1002", "content": echo, "rtt": 3})]),
        "unknown symbol": Script(messages=[
            ("quote", quote(f"{KEY}", 1, 2))]),
    }
    for label, script in scripts.items():
        out = tmp_path / f"{label.replace(' ', '_')}.json"
        result = run(["--out", str(out), "--option", OPTION], script=script)
        everything = result.stdout + result.stderr + out.read_text()
        for secret in (KEY, SECRET, "sentinel-token-abcdef0123456789"):
            assert secret not in everything, (label, secret)
        assert result.summary is not None, label


def test_the_probe_printed_a_secret_from_an_exception(tmp_path):
    """The catch-all in ``main`` scrubs what it prints: a clock that dies with
    the key in its message, after the credentials were read."""
    calls = {"n": 0}

    def clock():
        calls["n"] += 1
        if calls["n"] >= 2:                  # the clock read after the stream was torn down
            raise RuntimeError(f"clock failed for {KEY} and {SECRET}")
        return AFTER_CLOSE

    stdout, stderr = io.StringIO(), io.StringIO()
    code = probe.main(["--seconds", "0.05", "--connect-timeout", "1"], environ=dict(ENV),
                      clock=clock, client_factory=Factory(streaming()),
                      stdout=stdout, stderr=stderr)
    assert code == probe.EXIT_ERROR
    for secret in (KEY, SECRET):
        assert secret not in stdout.getvalue() + stderr.getvalue()
    assert "probe aborted" in stderr.getvalue()


def test_the_probe_read_a_trading_credential_from_the_env_file(tmp_path, monkeypatch):
    """Through the bot's REAL loader, on a scratch file: only the four data-key
    names come out, and no other name the loader added stays in the process."""
    names = ("WEBULL_APP_KEY_PAPER", "WEBULL_APP_SECRET_PAPER", "WEBULL_ACCOUNT_ID_PAPER",
             *probe.DATA_ENV_NAMES)
    for name in names:
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / "dot.env"
    env_file.write_text(
        "WEBULL_APP_KEY_PAPER=trading-key-must-not-stay\n"
        "WEBULL_APP_SECRET_PAPER=trading-secret-must-not-stay\n"
        "WEBULL_ACCOUNT_ID_PAPER=acct-must-not-stay\n"
        "# a comment\n"
        'WEBULL_DATA_APP_KEY="from-file-key-0123456789"\n'
        "WEBULL_DATA_APP_SECRET=from-file-secret-0123456789\n"
        "WEBULL_DATA_ENDPOINT=api.webull.com\n")
    got = probe.data_environment(os.environ, env_file, probe.default_env_loader)
    assert got == {"WEBULL_DATA_APP_KEY": "from-file-key-0123456789",
                   "WEBULL_DATA_APP_SECRET": "from-file-secret-0123456789",
                   "WEBULL_DATA_ENDPOINT": "api.webull.com"}
    for name in names:
        assert name not in os.environ, f"{name} was left in the process environment"
    # the process environment wins over the file, as the bot's own loader does
    monkeypatch.setenv("WEBULL_DATA_APP_KEY", "shell-key-0123456789")
    got = probe.data_environment(os.environ, env_file, probe.default_env_loader)
    assert got["WEBULL_DATA_APP_KEY"] == "shell-key-0123456789"
    assert os.environ["WEBULL_DATA_APP_KEY"] == "shell-key-0123456789"
    assert "WEBULL_APP_KEY_PAPER" not in os.environ


def test_the_probe_took_credentials_from_a_loader_that_added_a_trading_key():
    """The same, through ``main``: the injected loader plays the bot's, adding a
    trading key beside the data pair. The pair reaches the stream client; the
    trading key does not stay in the environment the probe was given."""
    environ: dict[str, str] = {}

    def loader(path):
        environ.update({"WEBULL_DATA_APP_KEY": KEY, "WEBULL_DATA_APP_SECRET": SECRET,
                        "WEBULL_APP_KEY_PAPER": "paper-trading-key-value"})
        return 3

    factory = Factory(streaming())
    stdout, stderr = io.StringIO(), io.StringIO()
    code = probe.main(["--seconds", "0.05", "--connect-timeout", "1"], environ=environ,
                      clock=lambda: AFTER_CLOSE, client_factory=factory, env_loader=loader,
                      stdout=stdout, stderr=stderr)
    assert code == 0
    assert factory.made[0].kw["app_key"] == KEY
    assert factory.made[0].kw["app_secret"] == SECRET
    assert "WEBULL_APP_KEY_PAPER" not in environ
    assert "paper-trading-key-value" not in stdout.getvalue() + stderr.getvalue()


@pytest.mark.parametrize("env", [
    {"WEBULL_DATA_APP_KEY": KEY, "WEBULL_DATA_APP_SECRET": SECRET},
    {"WEBULL_DATA_APP_KEY": KEY, "WEBULL_DATA_APP_SECRET": SECRET,
     "WEBULL_DATA_ENDPOINT": "api.webull.com", "WEBULL_DATA_REGION": "hk"},
    {"WEBULL_DATA_APP_KEY": f"  {KEY}  ", "WEBULL_DATA_APP_SECRET": SECRET,
     "WEBULL_DATA_ENDPOINT": "  api.sandbox.webull.com  "},
])
def test_the_probe_read_a_different_credential_than_the_adapter(env):
    """What the stream client is built from is what the bot's own quotes reader
    would be built from, for the same environment."""
    from tbot.data.webull_quotes import ARM_KEY, WebullQuotes

    reader = WebullQuotes.from_env({**env, ARM_KEY: "1"})
    result = run(env=env, script=streaming())
    kw = result.stream.kw
    assert kw["app_key"] == reader._app_key
    assert kw["app_secret"] == reader._app_secret
    assert kw["http_host"] == reader._endpoint
    assert kw["region_id"] == reader._region
    assert result.summary["config"]["http_host"] == reader._endpoint


def test_a_malformed_endpoint_was_dialled():
    """``.env`` values are literal, so a trailing comment becomes part of the
    host. The adapter refuses it by name; so must the probe, before any client."""
    env = {**ENV, "WEBULL_DATA_ENDPOINT": "api.webull.com      # only if y"}
    result = run(env=env)
    assert result.code == probe.EXIT_REFUSED
    assert result.factory.made == []
    assert result.summary["refused"] is True and result.summary["network_used"] is False
    assert "hostname" in result.summary["cause"]


@pytest.mark.parametrize("missing", ["WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET"])
def test_missing_credentials_sent_nothing_and_said_which_names(missing):
    env = {k: v for k, v in ENV.items() if k != missing}
    result = run(env=env)
    assert result.code == probe.EXIT_REFUSED
    assert result.factory.made == []
    assert missing in result.summary["config"]["env_names_missing"]
    assert missing in result.summary["cause"]
    assert KEY not in result.stdout and SECRET not in result.stdout


def test_the_probe_reported_the_values_of_the_variables_it_found():
    result = run(script=streaming())
    config = result.summary["config"]
    assert config["env_names_present"] == ["WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET"]
    assert config["env_names_missing"] == ["WEBULL_DATA_ENDPOINT", "WEBULL_DATA_REGION"]
    assert KEY not in result.stdout and SECRET not in result.stdout


def test_a_credential_shaped_key_kept_its_value():
    """A future field named like a credential is blanked by name, even when its
    value is not a secret the probe knows."""
    tree = probe.scrub_tree({"app_key": "x", "headers": {"x-access-token": "y"},
                             "note": f"has {KEY} inside"}, [KEY])
    assert tree["app_key"] == "<redacted>"
    assert tree["headers"]["x-access-token"] == "<redacted>"
    assert KEY not in tree["note"]


# ===================================================================== market hours
def test_the_probe_ran_while_the_market_was_open():
    result = run(now=OPEN, script=streaming())
    assert result.code == probe.EXIT_REFUSED
    assert result.factory.made == []
    assert result.summary["refused"] is True
    assert result.summary["verdict"] == probe.ERROR
    assert "--allow-market-hours" in result.summary["cause"]


def test_the_probe_started_a_minute_before_the_open_and_ran_into_it():
    """The bot trades from 09:30. A run that starts at 09:29:30 and listens past
    the bell is a second session on the key while it does."""
    result = run(now=BEFORE_OPEN, script=streaming())
    assert result.code == probe.EXIT_REFUSED
    assert result.factory.made == []


def test_the_allow_flag_did_not_allow_market_hours():
    result = run(["--allow-market-hours"], now=OPEN, script=streaming())
    assert result.code == 0
    assert len(result.factory.made) == 1
    assert result.summary["market"]["open_at_start"] is True


@pytest.mark.parametrize("when", [SATURDAY, THANKSGIVING, AFTER_CLOSE, EARLY_CLOSE_AFTER])
def test_the_market_was_called_open_when_it_was_closed(when):
    """Weekend, a full holiday and an early close come from the exchange
    calendar: 14:00 on the day after Thanksgiving is after the 13:00 close."""
    result = run(now=when, script=streaming())
    assert result.code == 0, result.stderr
    assert result.summary["market"]["window_touches_session"] is False


def test_an_early_close_was_treated_as_a_16_00_close():
    result = run(now=EARLY_CLOSE_BEFORE, script=streaming())
    assert result.code == probe.EXIT_REFUSED


def test_a_naive_clock_was_guessed():
    stdout, stderr = io.StringIO(), io.StringIO()
    factory = Factory(streaming())
    code = probe.main(["--seconds", "0.05"], environ=dict(ENV),
                      clock=lambda: dt.datetime(2026, 10, 17, 12, 0),
                      client_factory=factory, stdout=stdout, stderr=stderr)
    assert code == probe.EXIT_REFUSED
    assert factory.made == []
    assert "naive" in stderr.getvalue()


def test_the_dry_run_connected():
    loader_calls = []
    result = run(["--dry-run", "--option", OPTION], now=OPEN,
                 loader=lambda p: loader_calls.append(p))
    assert result.code == 0
    assert result.factory.made == [] and loader_calls == []
    assert result.summary["dry_run"] is True and result.summary["network_used"] is False
    assert result.summary["would_refuse"] is True
    assert result.summary["verdict"] is None


# ===================================================================== the connect
def test_an_invalid_app_key_was_reported_as_a_generic_error():
    result = run(script=Script(connect=104))
    assert result.code == probe.EXIT_JUDGED
    assert result.summary["verdict"] == probe.AUTH_FAILED
    connect = result.summary["connect"]
    assert connect["result"] == "refused" and connect["rc"] == 104
    assert "invalid app key" in connect["meaning"]
    assert result.stream.subscribe_calls == []


@pytest.mark.parametrize("rc", [3, 103])
def test_a_refused_credential_was_called_an_error(rc):
    assert run(script=Script(connect=rc)).summary["verdict"] == probe.AUTH_FAILED


def test_a_connection_limit_was_called_an_auth_failure():
    """Code 105 is the session limit: the key is fine and another session holds
    it. That is the answer to 'does a second session displace another'."""
    result = run(script=Script(connect=105))
    assert result.summary["verdict"] == probe.ERROR
    assert result.code == probe.EXIT_ERROR
    assert "limit" in result.summary["cause"].lower()


def test_a_token_prefix_reached_the_output():
    """The SDK's token step raises before the stream is dialled, and its message
    carries the first and last six characters of the access token
    (``token:abcdef******uvwxyz``): a prefix of a credential. The probe puts the
    code in plain words and prints none of the SDK's text for it."""
    masked = "abcdef******uvwxyz"
    pending = ClientException(
        "ERROR_INIT_TOKEN",
        f"init_token status not verified error. token:{masked} expires:1790000000 "
        "status:PENDING")
    result = run(script=Script(connect=pending))
    assert result.summary["verdict"] == probe.AUTH_FAILED
    assert result.summary["connect"]["result"] == "token_failed"
    assert "two-factor" in result.summary["connect"]["meaning"]
    for part in (masked, "abcdef", "uvwxyz", "expires", "1790000000"):
        assert part not in result.stdout + result.stderr, part
    assert result.stream.subscribe_calls == []
    assert result.stream.disconnect_calls == 1


@pytest.mark.parametrize("text", [
    "boom token:abcdef******uvwxyz trailing",
    "boom access_token=abcdef******uvwxyz trailing",
    "boom abcdef******uvwxyz trailing",
    "boom Bearer abcdef.uvwxyz-0123456789 trailing",
])
def test_a_masked_token_in_an_unknown_error_was_printed(text):
    result = run(script=Script(connect=RuntimeError(text)))
    assert result.summary["verdict"] == probe.ERROR
    assert "abcdef" not in result.stdout and "uvwxyz" not in result.stdout


def test_an_http_401_before_the_stream_was_called_a_generic_error():
    """The SDK's config and token requests run first. A 401 there is the venue
    not accepting the key for this environment, and it never reaches MQTT."""
    refused = SdkServerError("UNAUTHORIZED", "Invalid credentials", 401)
    result = run(script=Script(connect=refused))
    assert result.summary["verdict"] == probe.AUTH_FAILED
    assert result.summary["connect"]["result"] == "http_refused"
    assert result.summary["connect"]["http_status"] == 401
    blocked = run(script=Script(connect=SdkServerError("SERVER_BUSY", "try later", 503)))
    assert blocked.summary["verdict"] == probe.ERROR


def test_a_connect_code_the_sdk_defines_had_no_plain_words():
    ack = pytest.importorskip("webull.data.common.connect_ack")
    for member in ack.ConnectAck:
        code, text = member.value
        assert code in probe.CONNECT_MEANINGS, (code, text)


def test_a_token_step_code_the_sdk_raises_had_no_plain_words():
    """Every ``ClientException("ERROR_...")`` the SDK's token step can raise is
    described in words by the probe, because its own text names the token."""
    init = pytest.importorskip("webull.core.http.initializer.client_initializer")
    codes: set[str] = set()
    for path in Path(init.__file__).parent.rglob("*.py"):
        codes |= set(re.findall(r'ClientException\(\s*"(ERROR_[A-Z_]+)"', path.read_text()))
    assert codes, "the scan found no codes: the SDK layout changed"
    missing = codes - set(probe.TOKEN_STEP_MEANINGS)
    assert not missing, missing


def test_the_probe_left_the_stream_open_after_a_timeout():
    """The stream never answers. The probe reports a timeout, and the finally
    block still disconnects and waits for the thread, so nothing is left
    holding a session on the key."""
    result = run(script=Script(connect="hang"))
    assert result.summary["verdict"] == probe.ERROR
    assert result.summary["connect"]["result"] == "timeout"
    # a slow token step is not the stream's fault, and the report must not say so
    assert "token" in result.summary["connect"]["meaning"]
    stream = result.stream
    assert stream.disconnect_calls == 1
    assert stream.loop_finished.wait(2.0), "the stream thread was left running"
    assert result.summary["teardown"]["stream_thread_stopped"] is True
    assert result.summary["teardown"]["disconnected"] is True
    assert stream.unsubscribe_calls == [], "unsubscribed from a subscription never made"


def test_the_probe_left_the_stream_open_after_a_finished_listen():
    result = run(["--option", OPTION], script=streaming())
    stream = result.stream
    assert stream.events == ["subscribe", "subscribe", "unsubscribe", "disconnect"]
    assert stream.unsubscribe_calls[0]["unsubscribe_all"] is True
    assert stream.loop_finished.wait(2.0)
    assert result.summary["teardown"] == {
        "unsubscribed": True, "unsubscribe_error": None, "disconnected": True,
        "disconnect_error": None, "stream_thread_stopped": True}


def test_a_probe_that_raised_left_the_stream_open():
    """An exception in the waiting thread, and an interrupt, both go through the
    same teardown."""
    cfg = probe.ProbeConfig(app_key=KEY, app_secret=SECRET, http_host="h", region="us",
                            stock_symbol="TSLA", option_symbol=None, listen_s=5.0,
                            connect_timeout_s=5.0)
    for boom in (RuntimeError(f"boom {KEY}"), KeyboardInterrupt()):
        factory = Factory(Script(connect="hang"))
        ticks = {"n": 0}

        def monotonic(boom=boom, ticks=ticks):
            ticks["n"] += 1
            if ticks["n"] == 3:             # once, in the waiting thread, as a signal is
                raise boom
            return float(ticks["n"]) * 0.001

        result = probe.run_stream_probe(cfg, client_factory=factory, monotonic=monotonic)
        stream = factory.made[0]
        assert stream.disconnect_calls == 1, boom
        assert stream.loop_finished.wait(2.0), boom
        assert result["teardown"]["disconnected"] is True
        assert KEY not in json.dumps(result, default=str)
        verdict, cause = probe.judge(result, market_closed=True)
        assert verdict == probe.ERROR, boom
        assert KEY not in cause
    assert result["interrupted"] is True
    assert "interrupted" in cause


def _build_the_real_client():
    """The factory the real run uses, called with credentials that are not
    credentials, offline."""
    return probe.sdk_client_factory(
        app_key=KEY, app_secret=SECRET, region_id="us", session_id="a" * 32,
        http_host="api.sandbox.webull.com", mqtt_host=None, mqtt_port=1883,
        tls_enable=True, transport="tcp", token_dir=None)


def _assert_the_sdk_loggers_are_silent(before: dict[str, set[int]]) -> None:
    """What the factory did to the SDK's loggers, as a delta: it added no handler
    of its own to any of them, and it left every one of them silent and cut from
    the root. Nothing here depends on the state they were in before."""
    names = sdk_logger_names()
    assert "webull" in names and "webull.core.http.response" in names
    parent = logging.getLogger("webull")
    assert parent.level == logging.CRITICAL and parent.propagate is False
    for name in names:
        lg = logging.getLogger(name)
        added = {id(h) for h in lg.handlers} - before.get(name, set())
        assert not added, f"the factory attached a handler to {name}"
        assert lg.handlers == [], f"{name} still has a handler: {lg.handlers}"
        assert lg.getEffectiveLevel() >= logging.CRITICAL, f"{name} can still log an error"
        assert not reaches_the_root(lg), f"{name} still propagates to the root logger"


def test_the_real_client_was_built_with_retries_or_logging_on(sdk_loggers):
    """The factory the real run uses builds the REAL SDK client, offline: no
    retry loop that could hold a session open, bounded HTTP timeouts, the token
    poll cut to one second, and nothing attached to the SDK's loggers.

    Independent of whatever an earlier test left on the SDK's loggers: the
    ``sdk_loggers`` fixture snapshots every ``webull`` logger on the way in and
    puts it back on the way out, and the assertions are about what the factory
    CHANGED, never about the list that was there before. An earlier version
    compared the handler list with the one it had read first, and failed after a
    test file that left the ``webull`` logger non-propagating: pytest attaches its
    capture handlers to every non-propagating logger at the start of each phase,
    so the list it had read held two of them, and the factory strips handlers."""
    pytest.importorskip("webull.data.data_streaming_client")
    from webull.core.retry.retry_policy import NO_RETRY_POLICY

    before = {name: {id(h) for h in state.handlers} for name, state in sdk_loggers.items()}
    client = _build_the_real_client()
    assert type(client).__name__ == "DataStreamingClient"
    assert client._retry_policy is NO_RETRY_POLICY
    api = client.api_client
    assert api._connect_timeout == probe.HTTP_CONNECT_TIMEOUT_S
    assert api._read_timeout == probe.HTTP_READ_TIMEOUT_S
    assert api._token_check_duration_seconds == 1
    assert api._token_check_interval_seconds == 1
    _assert_the_sdk_loggers_are_silent(before)


def test_the_real_client_logger_test_assumed_a_pristine_sdk_logger(sdk_loggers):
    """The order-dependence itself, pinned. Start from the state an earlier test
    in the same process can leave: the ``webull`` logger non-propagating (the
    bot's own quote reader does that, and a test that builds one does not put it
    back), with capture handlers on it, which pytest attaches to every
    non-propagating logger. The invariants must hold from there exactly as they
    do from a pristine logger, and the fixture must put the dirty state back."""
    pytest.importorskip("webull.data.data_streaming_client")

    class Foreign(logging.NullHandler):
        """Stands in for pytest's capture handlers."""

    lg = logging.getLogger("webull")
    dirty = (lg.level, lg.propagate, [Foreign(), Foreign()])
    lg.setLevel(logging.CRITICAL)
    lg.propagate = False
    for handler in dirty[2]:
        lg.addHandler(handler)
    before = {name: {id(h) for h in logging.getLogger(name).handlers}
              for name in sdk_logger_names()}
    assert len(before["webull"]) >= 2
    _build_the_real_client()
    _assert_the_sdk_loggers_are_silent(before)
    assert not set(dirty[2]) & set(lg.handlers)          # stripped, not kept


def test_the_probe_gave_the_sdk_a_token_dir_it_was_not_given():
    result = run(["--token-dir", "/scratch/tokens"], script=streaming())
    assert result.stream.kw["token_dir"] == "/scratch/tokens"
    assert run(script=streaming()).stream.kw["token_dir"] is None


def test_the_probe_subscribed_more_than_it_was_asked():
    """One stock, one contract, QUOTE and SNAPSHOT, once each: no trade ticks
    (a high-rate topic nobody asked for), and a second connect callback does not
    subscribe again."""
    result = run(["--option", OPTION], script=streaming(reconnect=True))
    assert result.stream.subscribe_calls == [
        (("TSLA",), "US_STOCK", ("QUOTE", "SNAPSHOT")),
        ((OPTION,), "US_OPTION", ("QUOTE", "SNAPSHOT"))]
    only_stock = run(script=streaming(option=False))
    assert only_stock.stream.subscribe_calls == [
        (("TSLA",), "US_STOCK", ("QUOTE", "SNAPSHOT"))]


# ================================================================== the verdicts
def test_streaming_stock_and_option_was_not_entitled():
    result = run(["--option", OPTION], script=streaming())
    summary = result.summary
    assert summary["verdict"] == probe.ENTITLED
    assert result.code == probe.EXIT_JUDGED
    assert summary["legs"]["US_STOCK"]["verdict"] == probe.ENTITLED
    assert summary["legs"]["US_OPTION"]["verdict"] == probe.ENTITLED
    assert summary["legs"]["US_STOCK"]["messages_by_type"] == {"quote": 6, "snapshot": 1}
    assert summary["legs"]["US_OPTION"]["messages_by_type"] == {"quote": 5}
    assert summary["messages"]["messages_by_type"] == {"quote": 11, "snapshot": 1}
    assert summary["subscribe"]["US_STOCK"]["status"] == "accepted"


def test_the_option_leg_was_judged_when_it_was_not_asked_for():
    result = run(script=streaming(option=False))
    assert result.summary["verdict"] == probe.ENTITLED
    assert "US_OPTION" not in result.summary["legs"]
    assert "NOT tested" in result.summary["cause"]
    assert result.summary["requested"]["option"] is None


def test_a_refused_subscription_was_called_a_connection_failure():
    script = streaming(subscribe_errors={
        "US_OPTION": SdkServerError("MARKET_DATA_NOT_SUBSCRIBED", "no OPRA", 403)})
    result = run(["--option", OPTION], script=script)
    assert result.summary["verdict"] == probe.NOT_ENTITLED
    assert result.summary["legs"]["US_STOCK"]["verdict"] == probe.ENTITLED
    option = result.summary["legs"]["US_OPTION"]
    assert option["verdict"] == probe.NOT_ENTITLED
    assert result.summary["subscribe"]["US_OPTION"]["http_status"] == 403
    assert result.summary["subscribe"]["US_OPTION"]["error_code"] == "MARKET_DATA_NOT_SUBSCRIBED"
    assert result.code == probe.EXIT_JUDGED


@pytest.mark.parametrize(("status", "code", "kind"), [
    (401, "UNAUTHORIZED", "auth"),
    (401, "UNAUTHORIZED_STREAM_DATA", "entitlement"),
    (403, "MARKET_DATA_NOT_SUBSCRIBED", "entitlement"),
    (403, "SOMETHING_NEW", "entitlement"),
    (401, None, "auth"),
    (417, "ILLEGAL_PARAMETER", "other"),
    (429, "TOO_MANY_REQUESTS", "other"),
    (403, "SUBSCRIPTION_LIMIT_EXCEEDED", "other"),
    (500, "INTERNAL", "other"),
    (404, "NOT_FOUND", "other"),
    (None, "SDK.HttpError", "other"),
])
def test_a_refusal_was_classified_as_the_wrong_kind(status, code, kind):
    """Only a permission answer is an entitlement finding. A bad parameter, a
    rate limit and a limit on subscriptions are not."""
    assert probe.classify_refusal(status, code)[0] == kind


def test_an_unknown_refusal_was_called_not_entitled():
    script = streaming(subscribe_errors={
        "US_OPTION": SdkServerError("ILLEGAL_PARAMETER", "symbols size", 417)})
    result = run(["--option", OPTION], script=script)
    assert result.summary["verdict"] == probe.ERROR
    assert result.summary["legs"]["US_OPTION"]["verdict"] == probe.ERROR
    assert result.code == probe.EXIT_ERROR


def test_a_plain_unauthorized_was_called_an_entitlement_refusal():
    script = streaming(subscribe_errors={
        "US_STOCK": SdkServerError("UNAUTHORIZED", "Invalid credentials", 401)})
    result = run(script=script)
    assert result.summary["verdict"] == probe.AUTH_FAILED


def test_a_subscribe_that_was_never_confirmed_was_called_accepted():
    """No exception and no 200 confirmation (the SDK calls the success hook only
    on status 200) is not an accepted subscription."""
    result = run(script=streaming(confirm=False))
    assert result.summary["subscribe"]["US_STOCK"]["status"] == "unconfirmed"
    assert result.summary["verdict"] == probe.ERROR


def test_a_transport_failure_on_subscribe_was_called_an_entitlement_refusal():
    script = streaming(subscribe_errors={
        "US_STOCK": SdkTransportError("Read timed out. (read timeout=10)")})
    result = run(script=script)
    assert result.summary["subscribe"]["US_STOCK"]["status"] == "error"
    assert result.summary["verdict"] == probe.ERROR


def test_a_silent_option_leg_was_called_entitled():
    """The venue accepts the subscription and pushes nothing for the contract
    while the session is open: not entitled, and the cause says to try a nearer
    strike before concluding. The stock leg keeps its own verdict."""
    result = run(["--option", OPTION, "--allow-market-hours"], now=OPEN,
                 script=Script(messages=stock_msgs()))
    assert result.summary["legs"]["US_STOCK"]["verdict"] == probe.ENTITLED
    assert result.summary["legs"]["US_OPTION"]["verdict"] == probe.NOT_ENTITLED
    assert result.summary["verdict"] == probe.NOT_ENTITLED
    assert "nearer strike" in result.summary["legs"]["US_OPTION"]["cause"]


def test_a_closed_market_with_no_data_was_called_a_failure():
    result = run(["--option", OPTION], script=Script())
    assert result.summary["verdict"] == probe.NO_DATA_CLOSED
    assert result.code == probe.EXIT_JUDGED
    assert result.summary["market"]["closed_throughout"] is True


def test_one_snapshot_image_was_called_a_stream():
    """The venue may push an initial image on subscribe. One or two messages is
    not a stream, and with the market closed it is not a finding either."""
    script = Script(messages=[("snapshot", snapshot("TSLA", 401.0)),
                              ("quote", quote("TSLA", 400.9, 401.1))])
    result = run(script=script)
    assert result.summary["verdict"] == probe.NO_DATA_CLOSED
    assert result.summary["legs"]["US_STOCK"]["data_messages"] == 2


def test_a_silent_stock_leg_while_the_market_was_open_was_called_closed():
    result = run(["--allow-market-hours"], now=OPEN, script=Script())
    assert result.summary["verdict"] == probe.NOT_ENTITLED
    assert result.summary["market"]["closed_throughout"] is False


def test_delayed_data_was_called_real_time():
    """Data that arrives 15 minutes old is entitlement to delayed data. Judged
    only while the market is open: after the close the last stamp is hours old
    by nature."""
    delayed = Script(messages=stock_msgs(age_s=900.0) + option_msgs(age_s=900.0))
    open_run = run(["--option", OPTION, "--allow-market-hours"], now=OPEN, script=delayed)
    assert open_run.summary["verdict"] == probe.NOT_ENTITLED
    assert "delayed" in open_run.summary["cause"]
    lag = open_run.summary["legs"]["US_STOCK"]["lag_ms"]["median"]
    assert 890_000 <= lag <= 960_000
    closed_run = run(["--option", OPTION], script=delayed)
    assert closed_run.summary["verdict"] == probe.ENTITLED


def test_a_padded_option_symbol_was_not_attributed_to_the_option_leg():
    """The venue may pad or re-case a symbol. Both legs are matched on the
    symbol with whitespace removed and upper-cased: the option by that match (a
    contract-shaped symbol is also attributed by form, so a padded stock symbol
    is what pins the normalisation itself)."""
    padded = "TSLA  261014C00380000"
    script = Script(messages=[*stock_msgs(symbol=" tsla "), *option_msgs(symbol=padded)])
    result = run(["--option", OPTION], script=script)
    assert result.summary["legs"]["US_OPTION"]["data_messages"] == 5
    assert result.summary["legs"]["US_STOCK"]["data_messages"] == 7
    assert result.summary["messages"]["unmatched_messages"] == 0
    assert result.summary["verdict"] == probe.ENTITLED


def test_messages_that_could_not_be_attributed_were_called_not_entitled():
    """The option contract is silent but a message for a symbol that matches no
    subscription arrived. That is a mapping question, not an entitlement
    finding: ERROR, with the count."""
    script = Script(messages=[*stock_msgs(), ("quote", quote("MSFT", 1.0, 1.1))])
    result = run(["--option", OPTION, "--allow-market-hours"], now=OPEN, script=script)
    assert result.summary["messages"]["unmatched_messages"] == 1
    assert result.summary["messages"]["unmatched_symbols"] == ["MSFT"]
    assert result.summary["legs"]["US_OPTION"]["verdict"] == probe.ERROR
    assert result.summary["verdict"] == probe.ERROR


def test_a_preemption_notice_was_ignored():
    script = Script(messages=[
        *stock_msgs(),
        ("notice", {"type": "1002", "content": "permission preempted by another session"})])
    result = run(script=script, listen="30")
    assert result.summary["verdict"] == probe.ERROR
    assert result.summary["messages"]["notices"]["preempted"] is True
    assert "preempt" in result.summary["cause"]
    assert result.summary["listened_s"] < 5, "the probe kept listening on a lost permission"


def test_a_status_notice_was_counted_as_data():
    script = Script(messages=[
        ("notice", {"type": "1001", "rtt": 12, "drop": 0, "sent": 345, "ip": "10.0.0.1"}),
        *stock_msgs()])
    result = run(script=script)
    messages = result.summary["messages"]
    assert result.summary["legs"]["US_STOCK"]["data_messages"] == 7
    assert messages["notices"]["by_type"] == {"1001": 1}
    assert messages["notices"]["last_status"] == {"rtt": 12.0, "drop": 0.0, "sent": 345.0}
    assert "10.0.0.1" not in result.stdout


def test_a_payload_that_did_not_decode_ended_the_stream():
    """The SDK's decoder raises on a payload it cannot parse (an empty
    timestamp is ``int('')``), and an exception in the callback ends paho's loop
    for every message after it. The probe counts the failure and goes on."""
    script = Script(messages=[("quote", ValueError("invalid literal for int()")),
                              *stock_msgs()])
    result = run(script=script)
    assert result.summary["messages"]["decode_errors"] == {"quote": 1}
    assert result.summary["messages"]["decode_error_types"] == {"ValueError": 1}
    assert result.summary["legs"]["US_STOCK"]["data_messages"] == 7
    assert result.summary["verdict"] == probe.ENTITLED


def test_a_lost_connection_was_not_reported():
    script = Script(messages=stock_msgs() + option_msgs(), end_with=LoopException(7))
    result = run(["--option", OPTION], script=script, listen="30")
    summary = result.summary
    assert summary["connection_lost_after_s"] is not None
    assert summary["listened_s"] < 5
    assert "lost" in summary["cause"]
    assert summary["stream_end"]["exception"] == "LoopException"
    assert summary["stream_end"]["code"] == 7


@pytest.mark.parametrize(("verdict_script", "code"), [
    (Script(connect=104), 0),
    (Script(connect=105), 1),
    (Script(connect="hang"), 1),
    (Script(), 0),
])
def test_the_exit_code_did_not_follow_the_verdict(verdict_script, code):
    assert run(script=verdict_script).code == code


def test_a_verdict_outside_the_five_was_printed():
    for script in (streaming(), Script(), Script(connect=104), Script(connect=105)):
        assert run(script=script).summary["verdict"] in probe.VERDICTS


# ============================================================== what was measured
def _collector():
    return probe.Collector({"US_STOCK": "TSLA", "US_OPTION": OPTION})


def test_the_median_gap_was_the_mean():
    c = _collector()
    for mono in (0.0, 0.1, 0.2, 0.5, 1.5):
        c.record("quote", quote("TSLA", 400, 401, ts_ms=1), mono=mono, wall_ms=1.0)
    gap = c.leg_summary("US_STOCK", 10.0)["gap_ms"]
    assert gap == {"n": 4, "median": 200.0, "p90": 1000.0, "min": 100.0, "max": 1000.0}
    skewed = _collector()
    for mono in (0.0, 0.01, 0.02, 0.03, 5.03):
        skewed.record("quote", quote("TSLA", 400, 401), mono=mono, wall_ms=1.0)
    assert skewed.leg_summary("US_STOCK", 10.0)["gap_ms"]["median"] == 10.0   # mean is 1257.5


def test_the_p90_was_the_maximum():
    c = _collector()
    # 20 gaps: nearest rank p90 is the 18th value, not the 20th
    mono = 0.0
    for i in range(21):
        c.record("quote", quote("TSLA", 400, 401), mono=mono, wall_ms=1.0)
        mono += 0.001 * (i + 1)
    gap = c.leg_summary("US_STOCK", 10.0)["gap_ms"]
    assert gap["n"] == 20
    assert gap["p90"] == pytest.approx(18.0)
    assert gap["max"] == pytest.approx(20.0)


def test_the_rate_was_taken_over_the_wrong_window():
    c = _collector()
    for i in range(11):
        c.record("quote", quote("TSLA", 400, 401), mono=i * 0.1, wall_ms=1000.0 + i * 100.0)
    rate = c.leg_summary("US_STOCK", 20.0)["messages_per_second"]
    assert rate["over_listen_window"] == pytest.approx(0.55)      # 11 messages in 20 s
    assert rate["first_to_last"] == pytest.approx(10.0)           # 10 intervals in 1.0 s


def test_a_zero_price_was_counted_as_a_bid():
    c = _collector()
    c.record("quote", quote("TSLA", 0, 401.0, bid_size="", ask_size="200"), mono=0, wall_ms=1.0)
    c.record("quote", quote("TSLA", None, 401.0, bid_size=None), mono=0.1, wall_ms=1.0)
    c.record("quote", quote("TSLA", 400.0, 401.0, bid_size="5", ask_size=None),
             mono=0.2, wall_ms=1.0)
    bid_ask = c.leg_summary("US_STOCK", 1.0)["bid_ask"]
    assert bid_ask["distinct_bids"] == 1
    assert bid_ask["quotes_with_bid"] == 1 and bid_ask["quotes_with_ask"] == 3
    assert bid_ask["quotes_with_both"] == 1
    assert bid_ask["non_positive_prices"] == 1
    assert bid_ask["bid_size_present"] == 1, "an absent size was counted present"
    assert bid_ask["ask_size_present"] == 2


def test_distinct_bid_ask_counted_repeats():
    c = _collector()
    for bid, ask in [(400.10, 400.12), (400.1, 400.12), (400.11, 400.12),
                     (400.10, 400.12), (400.10, 400.13)]:
        c.record("quote", quote("TSLA", bid, ask), mono=0.0, wall_ms=1.0)
    bid_ask = c.leg_summary("US_STOCK", 1.0)["bid_ask"]
    assert bid_ask["distinct_bids"] == 2          # 400.10 and 400.1 are one price
    assert bid_ask["distinct_asks"] == 2
    assert bid_ask["distinct_bid_ask_pairs"] == 3
    assert bid_ask["top_of_book_changes"] == 3


@pytest.mark.parametrize(("raw", "expected"), [
    (1_760_000_000_000, 1_760_000_000_000),
    ("1760000000000", 1_760_000_000_000),
    (1_760_000_000, 1_760_000_000_000),
    (1_760_000_000_000_000, None),          # microseconds are not a time
    (0, None), ("", None), (None, None), ("abc", None), (True, None),
    (float("nan"), None), (4_000_000, None),
])
def test_the_epoch_unit_was_assumed_not_checked(raw, expected):
    assert probe._epoch_ms(raw) == expected


def test_lag_used_the_wrong_sign():
    c = _collector()
    c.record("quote", quote("TSLA", 400, 401, ts_ms=1_760_000_000_000),
             mono=0.0, wall_ms=1_760_000_001_500.0)
    c.record("quote", quote("TSLA", 400, 401, ts_ms=1_760_000_002_000),
             mono=0.1, wall_ms=1_760_000_001_000.0)
    c.record("quote", quote("TSLA", 400, 401, stamp=False), mono=0.2, wall_ms=1.0)
    lag = c.leg_summary("US_STOCK", 1.0)["lag_ms"]
    assert lag["n"] == 2 and lag["max"] == 1500.0 and lag["min"] == -1000.0
    assert lag["negative"] == 1
    assert lag["without_exchange_stamp"] == 1, "a missing stamp was counted as a lag"


def test_first_and_last_times_were_naive_or_not_eastern():
    c = _collector()
    first = 1_760_000_000_000.0                       # 2025-10-09 08:53:20 UTC
    c.record("quote", quote("TSLA", 400, 401, ts_ms=1_760_000_000_000), mono=0, wall_ms=first)
    c.record("quote", quote("TSLA", 400, 401, ts_ms=1_760_000_005_000), mono=1,
             wall_ms=first + 5000)
    leg = c.leg_summary("US_STOCK", 10.0)
    assert leg["first_message_at_et"].endswith("-04:00")
    assert leg["last_message_at_et"].startswith("2025-10-09T04:53:25")
    assert leg["first_exchange_stamp_et"].startswith("2025-10-09T04:53:20")
    assert leg["last_exchange_stamp_et"].startswith("2025-10-09T04:53:25")


def test_the_summary_started_at_a_naive_time():
    result = run(script=streaming())
    for key in ("started_at_et", "finished_at_et"):
        assert re.search(r"[+-]\d\d:\d\d$", result.summary[key]), result.summary[key]


def test_the_probe_could_not_read_the_sdks_own_decoded_messages():
    """The real decoders, on real protobuf bytes, into the real collector."""
    pb = pytest.importorskip("webull.data.quotes.subscribe.message_pb2")
    from webull.data.quotes.subscribe.quote_decoder import QuoteDecoder
    from webull.data.quotes.subscribe.snapshot_decoder import SnapshotDecoder
    from webull.data.quotes.subscribe.tick_decoder import TickDecoder

    ts = str(now_ms(2.0))
    q = pb.Quote()
    q.basic.symbol = "TSLA"
    q.basic.timestamp = ts
    q.bids.add(price="401.10", size="300")
    q.asks.add(price="401.12", size="100")
    s = pb.Snapshot()
    s.basic.symbol = OPTION
    s.basic.timestamp = ts
    s.price = "4.15"
    t = pb.Tick()
    t.basic.symbol = "TSLA"
    t.basic.timestamp = ts
    t.price = "401.11"
    c = _collector()
    c.record("quote", QuoteDecoder().parse(q.SerializeToString()), mono=0.0, wall_ms=now_ms())
    c.record("snapshot", SnapshotDecoder().parse(s.SerializeToString()), mono=0.1,
             wall_ms=now_ms())
    c.record("tick", TickDecoder().parse(t.SerializeToString()), mono=0.2, wall_ms=now_ms())
    stock = c.leg_summary("US_STOCK", 1.0)
    assert stock["messages_by_type"] == {"quote": 1, "tick": 1}
    assert stock["bid_ask"]["distinct_bids"] == 1
    assert stock["bid_ask"]["bid_size_present"] == 1
    assert 1500 <= stock["lag_ms"]["median"] <= 5000
    assert c.leg_summary("US_OPTION", 1.0)["messages_by_type"] == {"snapshot": 1}
    assert c.totals()["unmatched_messages"] == 0


def test_the_fake_client_drifted_from_the_sdk():
    sdk = pytest.importorskip("webull.data.data_streaming_client")
    cls = sdk.DataStreamingClient

    def params(fn):
        return [p for p in inspect.signature(fn).parameters if p != "self"]

    for name in ("subscribe", "unsubscribe", "connect_and_loop_forever", "disconnect"):
        assert params(getattr(FakeStream, name)) == params(getattr(cls, name)), name
    for name in ("on_connect_success", "on_quotes_message", "on_subscribe_success",
                 "set_token_dir", "api_client"):
        assert hasattr(cls, name), name
    # the live token is read through the client's ApiClient
    from webull.core.client import ApiClient
    assert hasattr(ApiClient, "get_token")
    # and the keywords the real factory passes to the constructor exist there
    tree = ast.parse(SCRIPT.read_text())
    used: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "DataStreamingClient"):
            used = {k.arg for k in node.keywords if k.arg}
    assert used and used <= set(params(cls.__init__)), used - set(params(cls.__init__))


def test_the_probes_constants_drifted_from_the_sdk():
    category = pytest.importorskip("webull.data.common.category")
    sub_type = pytest.importorskip("webull.data.common.subscribe_type")
    payload = pytest.importorskip("webull.data.quotes.subscribe.payload_type")
    assert category.Category.US_STOCK.name == probe.STOCK_CATEGORY
    assert category.Category.US_OPTION.name == probe.OPTION_CATEGORY
    names = {m.name for m in sub_type.SubscribeType}
    assert set(probe.SUB_TYPES) <= names
    assert "TICK" in names and "TICK" not in probe.SUB_TYPES
    assert payload.PAYLOAD_TYPE_QUOTE in probe.DATA_TOPICS
    assert payload.PAYLOAD_TYPE_SHAPSHOT in probe.DATA_TOPICS
    assert payload.PAYLOAD_TYPE_TICK in probe.DATA_TOPICS
    assert payload.PAYLOAD_TYPE_NOTICE == probe.NOTICE_TOPIC


# ================================================================== the output
def test_the_output_was_more_than_one_json_object():
    result = run(["--option", OPTION], script=streaming())
    assert json.loads(result.stdout) == result.summary          # exactly one document
    assert result.stdout.startswith("{") and result.stdout.endswith("}\n")
    assert "verdict:" in result.stderr and "{" not in result.stderr
    for refused in (run(now=OPEN), run(env={}), run(["--dry-run"])):
        assert refused.stdout.startswith("{")
        assert isinstance(json.loads(refused.stdout), dict)


def test_the_out_file_overwrote_a_file_that_was_not_a_probe_result(tmp_path):
    target = tmp_path / ".env"
    target.write_text("WEBULL_DATA_APP_KEY=keep-me\n")
    result = run(["--out", str(target)], script=streaming())
    assert result.code == probe.EXIT_REFUSED
    assert result.factory.made == []
    assert target.read_text() == "WEBULL_DATA_APP_KEY=keep-me\n"
    # a previous probe result may be replaced
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps({"verdict": "ERROR"}))
    assert run(["--out", str(previous)], script=streaming()).code == 0
    assert json.loads(previous.read_text())["verdict"] == probe.ENTITLED


@pytest.mark.parametrize("argv", [
    ["--seconds", "301"], ["--seconds", "0"], ["--seconds", "-5"], ["--seconds", "nan"],
    ["--option", "TSLA 261014C380"], ["--option", "tsla"], ["--symbol", "tsla; rm"],
    ["--mqtt-port", "0"], ["--mqtt-port", "70000"], ["--mqtt-host", "bad host"],
    ["--connect-timeout", "0.1"], ["--bogus"],
])
def test_a_bad_argument_was_accepted(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    factory = Factory(streaming())
    code = probe.main([*argv], environ=dict(ENV), clock=lambda: AFTER_CLOSE,
                      client_factory=factory, stdout=stdout, stderr=stderr)
    assert code == probe.EXIT_REFUSED
    assert factory.made == []
    assert "usage error" in stderr.getvalue()


def test_the_longest_listen_was_over_the_maximum():
    assert probe.MAX_LISTEN_S == 300.0 and probe.DEFAULT_LISTEN_S == 60.0
    result = run(["--dry-run", "--seconds", "300"])
    assert result.code == 0 and result.summary["requested"]["listen_seconds"] == 300.0
    assert run(["--dry-run"], listen="60").summary["requested"]["listen_seconds"] == 60.0


def test_the_probe_listened_for_the_wrong_number_of_seconds():
    started = time.monotonic()
    run(script=streaming(), listen="0.6")
    assert 0.5 <= time.monotonic() - started < 5.0


def test_the_out_file_was_not_the_same_json(tmp_path):
    out = tmp_path / "result.json"
    result = run(["--out", str(out)], script=streaming())
    assert out.read_text().strip() == result.stdout.strip()


def test_a_write_failure_hid_the_verdict(tmp_path):
    blocked = tmp_path / "a-file"
    blocked.write_text("{}")
    out = blocked / "child.json"                 # a parent that is a file: cannot be created
    result = run(["--out", str(out)], script=streaming())
    assert result.code == probe.EXIT_WRITE_FAILED
    assert result.summary["verdict"] == probe.ENTITLED, "the verdict was lost with the file"


# ============================================ round 2: the independent review's findings
def sdk_logger_names() -> list[str]:
    """``webull`` and every ``webull.*`` logger that exists now."""
    names = {"webull"}
    names.update(n for n in list(logging.root.manager.loggerDict)
                 if n == "webull" or n.startswith("webull."))
    return sorted(names)


def reaches_the_root(lg: logging.Logger) -> bool:
    """Whether a record logged on ``lg`` would travel up to the root logger."""
    node: logging.Logger | None = lg
    while node is not None and node is not logging.root:
        if not node.propagate:
            return False
        node = node.parent
    return True


@dataclasses.dataclass
class _LoggerState:
    level: int
    propagate: bool
    disabled: bool
    handlers: list


def _pytest_owns(handler: logging.Handler) -> bool:
    """pytest's own capture handlers. Since pytest 8 it attaches its handler to
    EVERY non-propagating logger at the start of each phase of each test and
    removes it again at the end of that phase, so a handler of this kind found on
    an SDK logger is pytest's, not the SDK's, and restoring one from a snapshot
    taken in an earlier phase would leave a stale capture handler on the logger
    for every test after this one."""
    return type(handler).__module__.startswith("_pytest")


@contextlib.contextmanager
def sdk_loggers_restored():
    """Every logger the SDK owns, snapshotted now and put back as it was: the
    probe silences them (and strips their handlers, pytest's capture handlers
    included), and a silenced logger must not leak into the next test in this
    process. Yields the snapshot, ``{name: _LoggerState}``.

    Level, propagation and ``disabled`` are restored exactly. Handlers are
    restored for the SDK's own (the ``StreamHandler`` its response module
    attaches at import, a ``NullHandler``) and anything a test added; pytest's
    capture handlers are left to pytest, which removes its own at the end of each
    phase."""
    saved = {}
    for name in sdk_logger_names():
        lg = logging.getLogger(name)
        saved[name] = _LoggerState(lg.level, lg.propagate, lg.disabled, list(lg.handlers))
    try:
        yield saved
    finally:
        for name, state in saved.items():
            lg = logging.getLogger(name)
            lg.setLevel(state.level)
            lg.propagate = state.propagate
            lg.disabled = state.disabled
            kept = [h for h in state.handlers if not _pytest_owns(h)]
            for handler in list(lg.handlers):
                if handler not in kept and not _pytest_owns(handler):
                    lg.removeHandler(handler)
            for handler in kept:
                if handler not in lg.handlers:
                    lg.addHandler(handler)
        for name in sdk_logger_names():
            if name not in saved:
                lg = logging.getLogger(name)         # created inside the block
                lg.setLevel(logging.NOTSET)
                lg.propagate = True
                lg.disabled = False


@pytest.fixture
def sdk_loggers():
    """The explicit snapshot of the SDK's loggers, taken before the test body and
    restored after it, whatever the test or an earlier test did to them."""
    with sdk_loggers_restored() as saved:
        yield saved


def test_the_sdk_logger_restore_did_not_restore_anything():
    """``sdk_loggers_restored()`` is what makes every logger-touching test in this file safe to
    run before the next one, and nothing pinned its RESTORE half: a mutant whose restore loop did
    nothing survived the whole file (the FINAL-DELTA verifier's T03), because the tests that use
    it only read the state INSIDE the block. This one enters it, changes everything it promises
    to put back -- level, propagation, ``disabled``, a handler of the SDK's own that is taken
    away, a handler a test added, and a logger created inside the block -- leaves it, and
    compares."""
    sdk_own = logging.NullHandler()
    parent = logging.getLogger("webull")
    child = logging.getLogger("webull.zz_restore_probe_child")
    parent.addHandler(sdk_own)
    child.setLevel(logging.INFO)
    child.propagate = True
    parent_before = (parent.level, parent.propagate, parent.disabled)
    child_before = (child.level, child.propagate, child.disabled)
    added = logging.NullHandler()
    fresh_name = "webull.zz_restore_probe_created_inside"
    try:
        with sdk_loggers_restored() as saved:
            assert saved["webull"].handlers.count(sdk_own) == 1
            assert fresh_name not in saved, "the premise: the logger did not exist on entry"
            parent.setLevel(logging.CRITICAL)
            parent.propagate = not parent.propagate
            parent.disabled = not parent.disabled
            parent.removeHandler(sdk_own)
            parent.addHandler(added)
            child.setLevel(logging.ERROR)
            child.propagate = not child.propagate
            child.disabled = not child.disabled
            created = logging.getLogger(fresh_name)
            created.setLevel(logging.CRITICAL)
            created.propagate = False
            created.disabled = True
        assert (parent.level, parent.propagate, parent.disabled) == parent_before, (
            "level, propagation or `disabled` of an existing SDK logger was not restored")
        assert (child.level, child.propagate, child.disabled) == child_before, (
            "a child logger was not restored")
        assert sdk_own in parent.handlers, "an SDK handler taken off inside the block stayed off"
        assert added not in parent.handlers, "a handler added inside the block stayed on"
        assert (created.level, created.propagate, created.disabled) == (
            logging.NOTSET, True, False), (
            "a logger created inside the block stayed silenced for the next test")
    finally:
        # this test's own loggers and handlers go, and `webull` goes back to what it was
        # on entry (not to a default: an earlier file may have left it in a state of its own)
        for handler in (sdk_own, added):
            parent.removeHandler(handler)
        parent.setLevel(parent_before[0])
        parent.propagate = parent_before[1]
        parent.disabled = parent_before[2]
        for name in (child.name, fresh_name):
            logging.root.manager.loggerDict.pop(name, None)


def test_a_debug_variable_made_the_sdk_print_the_headers(monkeypatch):
    """``WEBULL_API_DEBUG=sdk`` in the operator's shell makes the SDK's own
    response logger, which has its OWN level (DEBUG) and its own stderr handler,
    print every request header (app key, signature, access token) and every
    response body (the create-token answer is the token) past every scrub in the
    probe. The variable is removed before the SDK is used, and every logger the
    SDK owns is silenced and stripped of handlers, so that even a variable set
    again afterwards prints nothing."""
    pytest.importorskip("webull.core.http.response")
    import requests
    from webull.core.http import protocol_type as pt
    from webull.core.http import response as sdk_response

    token_body = "tok-body-sentinel-9f8e7d6c5b4a"
    sink = io.StringIO()
    with sdk_loggers_restored():
        # where the SDK's own handler writes: if it is still attached it lands here
        monkeypatch.setattr(sdk_response.ch, "stream", sink)
        monkeypatch.setenv("WEBULL_API_DEBUG", "sdk")
        # 1. the script as run: gone before anything else happens
        result = run(script=streaming())
        assert "WEBULL_API_DEBUG" not in os.environ
        assert result.summary["config"]["sdk_debug_variable_removed"] is True
        # 2. the real client factory removes it too, whatever called it
        monkeypatch.setenv("WEBULL_API_DEBUG", "sdk")
        probe.sdk_client_factory(
            app_key=KEY, app_secret=SECRET, region_id="us", session_id="b" * 32,
            http_host="api.sandbox.webull.com", mqtt_host=None, mqtt_port=1883,
            tls_enable=True, transport="tcp", token_dir=None)
        assert "WEBULL_API_DEBUG" not in os.environ
        # 3. the worst case: something sets it again, and the SDK sends a request
        monkeypatch.setenv("WEBULL_API_DEBUG", "sdk")
        reply = requests.Response()
        reply.status_code = 200
        reply.encoding = "utf-8"
        reply._content = json.dumps({"token": token_body, "status": "NORMAL"}).encode()
        reply.headers["x-request-id"] = "request-id-sentinel"
        monkeypatch.setattr(requests.Session, "send", lambda self, prepped, **kw: reply)
        sent = sdk_response.Response(
            host="api.example.invalid", url="/auth/tokens/create", method="POST",
            headers={"x-app-key": KEY, "x-signature": "signature-sentinel-0123456789",
                     "x-access-token": token_body},
            protocol=pt.HTTPS, content="{}", port=443, read_timeout=1, connect_timeout=1)
        assert sent.get_response_object()[0] == 200
        assert sink.getvalue() == "", sink.getvalue()[:200]
        lg = logging.getLogger("webull.core.http.response")
        assert not lg.isEnabledFor(logging.DEBUG)
        assert lg.handlers == [] and lg.propagate is False


def test_a_connack_after_the_teardown_began_subscribed():
    """A CONNACK that lands after the teardown began must not subscribe: nothing
    would unsubscribe it, and the session would outlive the run."""
    result = run(script=Script(connect="hang", late_connack=True))
    stream = result.stream
    assert stream.loop_finished.wait(2.0)
    assert stream.subscribe_calls == []
    assert stream.unsubscribe_calls == []
    assert result.summary["connect"]["result"] == "timeout"
    assert result.summary["teardown"]["stream_thread_stopped"] is True


def test_the_live_access_token_was_not_in_the_scrub_list():
    """The token lives inside the SDK client, not in anything the probe is given.
    A venue error that echoes it with no ``token:`` or ``Bearer`` label passed
    every pattern; it is read from the client once it is known and scrubbed."""
    raw = "rawtok-5d4c3b2a1f0e9d8c7b6a"
    for script in (
            Script(subscribe_errors={"US_STOCK": SdkServerError(
                "SERVER_BUSY", f"echo {raw} end", 503)}, token=raw),
            Script(connect=RuntimeError(f"dns failed for {raw}"), token=raw)):
        result = run(script=script)
        assert raw not in result.stdout + result.stderr
        assert result.summary is not None


def test_the_cleartext_flag_sent_the_app_key_in_clear_without_asking():
    refused = run(["--no-tls"], script=streaming())
    assert refused.code == probe.EXIT_REFUSED
    assert refused.factory.made == []
    assert "in clear" in refused.summary["cause"]
    plan = run(["--no-tls", "--dry-run"])
    assert plan.summary["cleartext_refused"] is True and plan.summary["would_refuse"] is True
    allowed = run(["--no-tls", "--allow-cleartext"], script=streaming())
    assert allowed.code == 0
    assert allowed.stream.kw["tls_enable"] is False
    assert "in clear" in allowed.stderr
    assert run(script=streaming()).stream.kw["tls_enable"] is True


def test_the_out_file_was_world_readable(tmp_path):
    out = tmp_path / "result.json"
    run(["--out", str(out)], script=streaming())
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    # replaced in place: an earlier 0644 result does not keep its mode
    out.write_text(json.dumps({"verdict": "ERROR"}))
    out.chmod(0o644)
    run(["--out", str(out)], script=streaming())
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert json.loads(out.read_text())["verdict"] == probe.ENTITLED


def test_the_out_file_followed_a_name_somebody_else_made(tmp_path):
    """The temporary name is predictable. A symlink put there must fail the
    write, not be followed to wherever it points."""
    out = tmp_path / "result.json"
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    (tmp_path / f".result.json.tmp-{os.getpid()}").symlink_to(victim)
    result = run(["--out", str(out)], script=streaming())
    assert result.code == probe.EXIT_WRITE_FAILED
    assert victim.read_text() == "keep"
    assert not out.exists()


def test_a_credential_shaped_key_hid_the_token_location():
    result = run(["--token-dir", "/scratch/tokens"], script=streaming())
    assert result.summary["config"]["auth_file_location"] == "custom"
    plain = run(script=streaming())
    assert plain.summary["config"]["auth_file_location"] == "sdk default (conf/)"
    assert "<redacted>" not in plain.stdout, "a field of the summary was blanked by its name"


def test_a_long_unbroken_string_made_the_scrub_quadratic():
    """A venue-controlled string is not bounded, and the masked-token pattern is
    quadratic on a long unbroken alphanumeric run: the text is cut first."""
    started = time.perf_counter()
    out = probe.scrub_text("a" * 40_000, [KEY])
    assert time.perf_counter() - started < 1.0
    assert len(out) <= probe._TEXT_MAX


def test_the_listener_thread_kept_a_hung_sdk_alive():
    """A hung SDK thread must not keep the process alive: the listener is a
    daemon thread. Held at run time (a fake whose disconnect does nothing, so
    the thread is still there after the join) and in the source."""
    class Stuck(FakeStream):
        def disconnect(self, reasoncode=None, properties=None):
            self.events.append("disconnect")
            self.disconnect_calls += 1                 # and does NOT release the loop

    factory = Factory(Script(connect="hang"))
    stuck: list[Stuck] = []

    def make(**kw):
        stream = Stuck(factory.script, **kw)
        stuck.append(stream)
        factory.made.append(stream)
        return stream

    original = probe.TEARDOWN_JOIN_S
    probe.TEARDOWN_JOIN_S = 0.2
    try:
        stdout, stderr = io.StringIO(), io.StringIO()
        code = probe.main(["--seconds", "0.05", "--connect-timeout", "1"], environ=dict(ENV),
                          clock=lambda: AFTER_CLOSE, client_factory=make,
                          stdout=stdout, stderr=stderr)
        threads = [t for t in threading.enumerate() if t.name == "webull-stream-probe"]
        try:
            assert code == probe.EXIT_ERROR
            assert threads, "the listener thread was gone: the fake did not hang it"
            assert all(t.daemon for t in threads), "a hung SDK thread would keep the process"
            assert json.loads(stdout.getvalue())["teardown"]["stream_thread_stopped"] is False
        finally:
            for s in stuck:
                s._stop.set()                           # let the thread end
    finally:
        probe.TEARDOWN_JOIN_S = original
    spawned = [n for n in ast.walk(ast.parse(SCRIPT.read_text()))
               if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "Thread"]
    assert spawned
    assert all(any(k.arg == "daemon" and isinstance(k.value, ast.Constant)
                   and k.value.value is True for k in n.keywords) for n in spawned)


@pytest.mark.parametrize(("when", "seconds"), [
    (dt.datetime(2026, 10, 14, 9, 25, tzinfo=ET), "300"),        # listens through the bell
    (dt.datetime(2026, 10, 14, 9, 28, 30, tzinfo=ET), "60"),     # 56 s of overhead, 60 of listen
])
def test_the_listen_window_was_left_out_of_the_worst_case(when, seconds):
    """The worst-case window is connect deadline + subscribe wait + LISTEN +
    teardown. Without the listen term a 300 s run started at 09:25 passes (it is
    over by 09:30:00 in the overhead alone) and listens through the open."""
    result = run(now=when, listen=seconds, script=streaming())
    assert result.code == probe.EXIT_REFUSED, result.summary["market"]
    assert result.factory.made == []
    assert result.summary["market"]["window_touches_session"] is True
    short = run(now=when, listen="0.05", script=streaming())
    assert short.summary["market"]["window_touches_session"] is False


def test_a_delayed_stream_after_the_close_was_read_as_real_time_without_a_word():
    """After the close the 60 s delay test is not run (a stamp is the last
    print), so a stream delayed 15 minutes carries ENTITLED_AND_STREAMING. The
    name is kept; what must not be silent is that the delay was not judged."""
    delayed = Script(messages=[*stock_msgs(age_s=900.0), *option_msgs(age_s=900.0)])
    result = run(["--option", OPTION], script=delayed)
    summary = result.summary
    assert summary["verdict"] == probe.ENTITLED
    assert summary["lag_judged"] is False
    for leg in summary["legs"].values():
        assert leg["lag_judged"] is False
        assert "NOT judged" in leg["lag_note"]
        assert "lag_ms.median" in leg["lag_note"]
        assert 890_000 <= leg["lag_ms"]["median"] <= 960_000
    assert "NOT judged after the close" in summary["cause"]
    assert "15 minutes" in summary["verdict_note"]
    assert "legs.*.lag_ms.median" in summary["verdict_note"]
    assert "note:" in result.stderr


def test_a_leg_with_no_readable_timestamp_passed_the_delay_test():
    """Unknown is not fine: no timestamp means delay could not be tested, in the
    session as well as after it."""
    unstamped = Script(messages=[("quote", quote("TSLA", 400 + i * 0.01, 401, stamp=False))
                                 for i in range(5)])
    result = run(["--allow-market-hours"], now=OPEN, script=unstamped)
    assert result.summary["verdict"] == probe.ENTITLED
    assert result.summary["lag_judged"] is False
    leg = result.summary["legs"]["US_STOCK"]
    assert leg["lag_judged"] is False and "NOT judged" in leg["lag_note"]
    assert "could NOT be judged" in result.summary["cause"]
    assert result.summary["verdict_note"]


def test_a_judged_delay_was_called_unjudged():
    """The other half: in the session, with stamps, the delay was judged and the
    verdict carries no caveat."""
    result = run(["--option", OPTION, "--allow-market-hours"], now=OPEN, script=streaming())
    assert result.summary["verdict"] == probe.ENTITLED
    assert result.summary["lag_judged"] is True
    assert result.summary["verdict_note"] is None
    assert result.summary["legs"]["US_STOCK"]["lag_judged"] is True


def test_the_modules_the_real_path_imports_at_import_time_held_the_order_model():
    """What the real run imports when it starts: the script's own imports (at any
    level), then for every ``tbot`` module reached only the imports that run when
    that module is imported. That is 16 modules and none of the bot's broker,
    risk, engine or app. (The static test above counts function-level imports as
    well and so over-approximates; this is the stricter, runtime-shaped one.)"""
    def import_time_imports(path: Path) -> list[str]:
        out: list[str] = []

        def visit(nodes):
            for node in nodes:
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                    continue
                if isinstance(node, ast.Import):
                    out.extend(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    out.append(node.module)
                    out.extend(f"{node.module}.{a.name}" for a in node.names)
                else:
                    for field in ("body", "orelse", "finalbody", "handlers"):
                        child = getattr(node, field, None)
                        if isinstance(child, list):
                            visit(child)
        visit(ast.parse(path.read_text()).body)
        return out

    seen: dict[str, Path] = {}
    todo = [m for m in _imports(SCRIPT) if m.split(".")[0] == "tbot"]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        path = _module_file(SRC, name)
        if path is None:
            continue
        seen[name] = path
        parts = name.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]
        todo += [m for m in import_time_imports(path) if m.split(".")[0] == "tbot"]
    assert "tbot.storage.postgres" in seen and "tbot.storage.db" in seen, sorted(seen)
    reached = sorted(n for n in seen if n.startswith(
        ("tbot.broker", "tbot.risk", "tbot.paper_trading.risk", "tbot.engine", "tbot.app")))
    assert reached == [], reached


# ==================================================================== the doc
def test_the_doc_did_not_name_every_verdict_and_the_command():
    text = DOC.read_text()
    for verdict in probe.VERDICTS:
        assert verdict in text, verdict
    assert "scripts/webull_stream_probe.py --option" in text
    assert "--allow-market-hours" in text
    assert "16:05" in text
    for flag in ("--seconds", "--out", "--mqtt-host", "--token-dir", "--dry-run"):
        assert flag in text, flag
    assert not re.search(r"aiteam|wybe|tejarao", text, re.I)
    assert "ENTITLED_AND_STREAMING" in probe.__doc__


def test_the_doc_did_not_carry_the_reviewers_conditions():
    """The operator's command, as the independent review wrote it, and the
    things it said must be in front of him."""
    text = DOC.read_text()
    top = "\n".join(text.splitlines()[:30]).lower()
    assert "never run against a venue" in top or "has never run" in top
    for needle in (
            "env -u WEBULL_API_DEBUG",          # (a) and (b)
            "logs/webull-stream-probe.json",    # (b)
            "--token-dir conf/probe",           # (c)
            "WEBULL_DATA_ENDPOINT=",            # (c)
            "token_failed",                     # (d)
            "rc 104",                           # (e)
            "--mqtt-port 8883",                 # (e)
            "09:20",                            # (f)
            "conf/token.txt",                   # (g)
            "PENDING",                          # (g)
            "legs.*.lag_ms.median",             # D1
            "at least a week",                  # a live contract
            "webull_data_streaming_sdk.log",    # (h)
            "--allow-cleartext"):
        assert needle in text, needle
    # the ENTITLED verdict itself carries the delay caveat and the instruction,
    # not just some other paragraph of the doc
    section = text.split("### `ENTITLED_AND_STREAMING`")[1].split("\n### ")[0]
    for needle in ("does not mean the data is real time", "NOT judged",
                   "legs.*.lag_ms.median", "15 minutes", "lag_judged"):
        assert needle in section, needle
    # the sample contract that expires today is not the one in the command
    assert "TSLA261014C00380000" not in text
    # and the closure is described as the review found it
    assert "function-level" in text
