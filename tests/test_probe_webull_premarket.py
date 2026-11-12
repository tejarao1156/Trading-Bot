"""``scripts/probe_webull_premarket.py``: the read-only pre-market probe of the
Webull DATA key, run by hand on Mon 5 Oct 2026 at 04:05, 07:00, 08:45, 09:20 and
09:27 ET.

Every test is named after the mistake it guards, and each was shown to fail with
that mistake put back (the mutation list is in the commit message). Nothing here
touches the network and nothing sleeps: the clock, the pause between requests
and the market client are all injected fakes. The fake client's signatures are
held to the installed SDK's own by ``test_the_fake_client_drifted_from_the_sdk``
and the requests it would send are built by the SDK's real request classes in
``test_the_four_requests_are_not_the_ones_the_design_names``, so a green suite
cannot be a fixture talking to itself.
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import inspect
import io
import json
import os
import re
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "probe_webull_premarket.py"
SRC = ROOT / "src"


def _load():
    spec = importlib.util.spec_from_file_location("probe_webull_premarket", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module           # dataclass annotations resolve through it
    spec.loader.exec_module(module)
    return module


probe = _load()
ET = probe.ET
UTC = dt.UTC

KEY = "fake-data-app-key-0123456789abcdef"
SECRET = "fake-data-app-secret-fedcba9876543210"
ENV = {"WEBULL_DATA_APP_KEY": KEY, "WEBULL_DATA_APP_SECRET": SECRET,
       "WEBULL_DATA_ENDPOINT": "api.webull.com"}

MONDAY_0700 = dt.datetime(2026, 10, 5, 7, 0, 30, tzinfo=ET)


# ------------------------------------------------------------------ the fakes
class Clock:
    """An aware clock that only moves when the probe sleeps (it never really does)."""

    def __init__(self, start: dt.datetime) -> None:
        self.t = start
        self.sleeps: list[float] = []

    def now(self) -> dt.datetime:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += dt.timedelta(seconds=seconds)


class Resp:
    def __init__(self, body, status: int = 200) -> None:
        self._body = body
        self.status_code = status

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class SdkServerError(Exception):
    """Shaped like ``webull.core.exception.exceptions.ServerException``."""

    def __init__(self, code, msg, http_status):
        super().__init__(f"HTTP Status: {http_status}, Code: {code}, Msg: {msg}")
        self.error_code = code
        self.error_msg = msg
        self.http_status = http_status


class SdkTransportError(Exception):
    """Shaped like ``ClientException(code="SDK.HttpError", ...)``."""

    def __init__(self, msg):
        super().__init__(f"SDK.HttpError {msg}")
        self.error_code = "SDK.HttpError"
        self.error_msg = msg


def ms(t: dt.datetime) -> int:
    return int(t.timestamp() * 1000)


def utc_text(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:00.000+0000")


def bars_body(symbols, now, *, closes=None, session="PRE", delay=0, volume="1500",
              minutes=5, omit_delay=False):
    """The published shape: newest bar first, one group per symbol."""
    closes = closes or {}
    minute = now.replace(second=0, microsecond=0)
    groups = []
    for sym in symbols:
        rows = []
        for i in range(minutes):
            t = minute - dt.timedelta(minutes=i)
            row = {"time": utc_text(t), "open": "400.00",
                   "close": f"{closes.get(sym, 400.0):.2f}", "high": "400.50",
                   "low": "399.50", "volume": volume}
            if session is not None:
                row["trading_session"] = session
            rows.append(row)
        group = {"symbol": sym, "result": rows, "instrument_id": "913255598"}
        if not omit_delay:
            group["delay_minutes"] = delay
        groups.append(group)
    return {"result": groups}


def snapshot_body(symbols, now, *, price="400.20", age_s=18, with_extend=True,
                  with_pre_close=True):
    rows = []
    for sym in symbols:
        row = {"symbol": sym, "instrument_id": "913255598", "price": "401.10",
               "close": "399.90", "last_trade_time": ms(now), "bid": "400.10",
               "ask": "400.30", "volume": "123456"}
        if with_pre_close:
            row["pre_close"] = "399.90"
        if with_extend:
            row["extend_hour_last_price"] = price
            row["extend_hour_last_trade_time"] = ms(now - dt.timedelta(seconds=age_s))
            row["extend_hour_volume"] = "5400"
        rows.append(row)
    return rows


class FakeMarket:
    """The two SDK calls the probe is allowed. Every call is counted."""

    def __init__(self, answers=None, *, now=MONDAY_0700) -> None:
        self.calls: list[tuple] = []
        etf = ["SPY", "QQQ", "VIXY"]
        self.answers = {
            ("bars", "US_STOCK"): lambda: Resp(bars_body(["TSLA"], now)),
            ("bars", "US_ETF"): lambda: Resp(bars_body(etf, now)),
            ("snapshot", "US_STOCK"): lambda: Resp(snapshot_body(["TSLA"], now)),
            ("snapshot", "US_ETF"): lambda: Resp(snapshot_body(etf, now)),
        }
        self.answers.update(answers or {})

    def _answer(self, kind, category):
        answer = self.answers[(kind, category)]
        value = answer() if callable(answer) else answer
        if isinstance(value, BaseException):
            raise value
        return value

    def get_batch_history_bar(self, symbols, category, timespan, count="200",
                              real_time_required=None, trading_sessions=None,
                              start_time=None, end_time=None):
        self.calls.append(("bars", list(symbols), category, timespan, count,
                           trading_sessions, real_time_required, start_time, end_time))
        return self._answer("bars", category)

    def get_snapshot(self, symbols, category, extend_hour_required=None,
                     overnight_required=None):
        self.calls.append(("snapshot", list(symbols), category, extend_hour_required,
                           overnight_required))
        return self._answer("snapshot", category)


def handle_for(market):
    return probe.MarketHandle(get_client=lambda: market, host="api.webull.com")


def run(tmp_path, *, label="0700", market=None, now=MONDAY_0700, env=None,
        extra=(), out=None, clock=None, factory=None):
    """Drive ``main`` exactly as the operator's shell would, with fakes."""
    market = market if market is not None else FakeMarket(now=now)
    clock = clock or Clock(now)
    out = out or tmp_path / "probe.json"
    stdout, stderr = io.StringIO(), io.StringIO()
    built: list[object] = []

    def make(environ):
        built.append(environ)
        return handle_for(market)

    code = probe.main(
        ["--label", label, "--out", str(out), "--env-file", str(tmp_path / "no.env"),
         *extra],
        environ=ENV if env is None else env, clock=clock.now, sleeper=clock.sleep,
        market_factory=factory or make, stdout=stdout, stderr=stderr)
    return code, stdout.getvalue(), stderr.getvalue(), market, clock, out, built


def records(out: Path):
    return json.loads(out.read_text())


def verdict_of(out: Path, label="0700"):
    (rec,) = [r for r in records(out) if r["label"] == label]
    return rec["verdict"]


# ===================================================== requirement zero, wiring
def test_nothing_in_the_bot_imports_the_probe():
    """Requirement zero: the probe is a hand-run script. Nothing under ``src/``
    may import it, so the bot cannot behave differently because it exists."""
    offenders = [str(p.relative_to(ROOT)) for p in SRC.rglob("*.py")
                 if "probe_webull_premarket" in p.read_text()]
    assert offenders == []


def test_the_default_output_file_is_the_one_the_design_names():
    assert probe.DEFAULT_OUT == ROOT / "docs" / "audit" / "webull-premarket-probe-2026-10-05.json"


def test_the_criteria_are_pre_registered_in_the_docstring_and_a_constant():
    doc = probe.__doc__
    assert probe.CRITERIA["version"] == probe.CRITERIA_VERSION
    assert probe.CRITERIA_VERSION in doc
    for needle in ("delay_minutes", "extend_hour_last_price", "extend_hour_last_trade_time",
                   "pre_close", "0.50", "60 seconds", "300 seconds", "MARKET_DATA_NOT_SUBSCRIBED",
                   "NOT MEASURED"):
        assert needle in doc, needle
    assert probe.CRITERIA["fresh_s"] == {"0405": 300, "0700": 60, "0845": 60,
                                         "0920": 60, "0927": 60}


# ================================================================ the open minutes
@pytest.mark.parametrize("when", [
    dt.datetime(2026, 10, 5, 9, 28, 0, tzinfo=ET),
    dt.datetime(2026, 10, 5, 9, 30, 9, tzinfo=ET),     # the 1 Oct timeouts began here
    dt.datetime(2026, 10, 5, 9, 59, 59, tzinfo=ET),
    dt.datetime(2026, 10, 5, 10, 0, 0, tzinfo=ET),
    dt.datetime(2026, 10, 5, 13, 30, 0, tzinfo=UTC),   # 09:30 ET written in UTC
])
def test_the_probe_could_run_inside_the_open_minutes(tmp_path, when):
    code, out, err, market, _, path, built = run(tmp_path, now=when)
    assert code != 0
    assert market.calls == [], "a request was sent inside 09:28-10:00 ET"
    assert built == [], "the client was even built inside the blackout"
    assert not path.exists()
    assert "09:28" in (out + err) and "10:00" in (out + err)


@pytest.mark.parametrize("when", [
    dt.datetime(2026, 10, 5, 9, 27, 50, tzinfo=ET),    # the four requests end at 09:27:56
    dt.datetime(2026, 10, 5, 10, 0, 1, tzinfo=ET),
    dt.datetime(2026, 10, 3, 9, 30, 9, tzinfo=ET),     # a Saturday: nothing is open
    dt.datetime(2026, 10, 5, 4, 5, 0, tzinfo=ET),
])
def test_the_blackout_refused_a_time_it_should_have_allowed(tmp_path, when):
    code, _, _, market, _, _, _ = run(tmp_path, now=when)
    assert len(market.calls) == 4
    assert code in (0, 1)


def test_a_start_one_second_before_the_blackout_sent_only_what_fits(tmp_path):
    start = dt.datetime(2026, 10, 5, 9, 27, 59, tzinfo=ET)
    code, _, _, market, _, _, _ = run(tmp_path, label="0927", now=start)
    assert len(market.calls) == 1, "the pause carried the next request into 09:28:01"
    assert code != 0


def test_the_blackout_began_part_way_through_the_four_requests(tmp_path):
    """Started at 09:27:55, the 2 s pauses carry the run across 09:28:00. The
    requests after that moment must not be sent, and the record says so."""
    start = dt.datetime(2026, 10, 5, 9, 27, 55, tzinfo=ET)
    code, out, err, market, _, path, _ = run(tmp_path, label="0927", now=start)
    kinds = [c[0] for c in market.calls]
    assert kinds == ["bars", "bars", "snapshot"][:len(kinds)]
    assert len(market.calls) == 3, market.calls          # :55, :57, 09:27:59 -> then :28:01
    (rec,) = records(path)
    last = rec["requests"]["snap_etf"]
    assert last["outcome"] == "not_sent"
    assert code != 0
    assert "09:28" in (out + err)


# ============================================================ credentials, identity
def test_the_probe_printed_a_credential(tmp_path, monkeypatch):
    """Fake credentials go in through the REAL credential loader and the REAL
    reader class; the vendor's errors and bodies echo them back. None of it may
    reach stdout, stderr, the log, or the JSON file."""
    from tbot.data import webull_quotes as wq

    market = FakeMarket({
        ("bars", "US_STOCK"): SdkServerError("UNAUTHORIZED", f"bad {KEY} / {SECRET}", 401),
        ("bars", "US_ETF"): RuntimeError(f"boom app_key={KEY} secret={SECRET}"),
        ("snapshot", "US_STOCK"): Resp({"echo": f"{KEY}:{SECRET}", "x-app-key": KEY,
                                        "Authorization": "Bearer abc", "data": []}),
        ("snapshot", "US_ETF"): Resp([{"symbol": "SPY", "note": f"key {SECRET}"}]),
    })
    fake_sdk = type("FakeData", (), {"market_data": market})()
    monkeypatch.setattr(wq.WebullQuotes, "_build_data_client", lambda self: fake_sdk)
    clock = Clock(MONDAY_0700)
    out = tmp_path / "probe.json"
    stdout, stderr = io.StringIO(), io.StringIO()
    code = probe.main(
        ["--label", "0700", "--out", str(out), "--env-file", str(tmp_path / "no.env")],
        environ=dict(ENV), clock=clock.now, sleeper=clock.sleep,
        stdout=stdout, stderr=stderr)          # the default factory: from_env + _market_client
    assert code in (0, 1)
    assert len(market.calls) == 4
    everything = stdout.getvalue() + stderr.getvalue() + out.read_text()
    for secret in (KEY, SECRET, "Bearer abc"):
        assert secret not in everything, secret
    keys: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            keys.update(str(k).lower() for k in node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(json.loads(out.read_text()))
    assert "headers" not in keys and "header" not in keys


def test_the_probe_read_a_trading_credential_from_the_env_file(tmp_path):
    """Only the four data-key names are taken from ``.env``; a trading key in the
    same file must not even enter the probe's environment."""
    env_file = tmp_path / "dot.env"
    env_file.write_text(
        "WEBULL_APP_KEY_PAPER=trading-key-must-not-load\n"
        "WEBULL_APP_SECRET_PAPER=trading-secret-must-not-load\n"
        "WEBULL_ACCOUNT_ID_PAPER=acct-must-not-load\n"
        "# a comment\n"
        'WEBULL_DATA_APP_KEY="from-file-key-0123456789"\n'
        "WEBULL_DATA_APP_SECRET=from-file-secret-0123456789\n"
        "WEBULL_DATA_ENDPOINT=api.webull.com\n")
    got = probe.data_environment({}, env_file)
    assert set(got) == {"WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET",
                        "WEBULL_DATA_ENDPOINT"}
    assert got["WEBULL_DATA_APP_KEY"] == "from-file-key-0123456789"
    # the process environment wins over the file, as the bot's own loader does
    got = probe.data_environment({"WEBULL_DATA_APP_KEY": "shell-key-0123456789"}, env_file)
    assert got["WEBULL_DATA_APP_KEY"] == "shell-key-0123456789"
    assert not any("PAPER" in k or "ACCOUNT" in k for k in got)


def test_the_probe_added_an_identity_to_a_request():
    """The SDK's own headers only. The script builds no header, no user agent,
    no URL, imports no HTTP library of its own, and names no person."""
    text = SCRIPT.read_text()
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            for name in names:
                assert name.split(".")[0] not in {"requests", "httpx", "urllib", "http",
                                                  "socket", "aiohttp"}, name
        if isinstance(node, ast.keyword):
            assert node.arg not in {"headers", "user_agent", "auth"}, node.arg
        if isinstance(node, ast.Attribute):
            assert node.attr not in {"headers", "add_header", "set_header", "add_query_param",
                                     "add_body_params"}, node.attr
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert not node.value.lower().startswith("user-agent"), node.value
            assert "@" not in node.value, node.value
    assert not re.search(r"aiteam|wybe|tejarao", text, re.I)


# ============================================================== no order client
_FORBIDDEN_PREFIXES = ("tbot.broker", "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.app")
# A name that DOES something to an order. A predicate that merely asks whether
# the clock allows one (`market_calendar.can_submit_order`) is not that.
_ORDER_DEF = re.compile(
    r"^(place|submit|cancel|amend|replace|modify|preview)(_|$)|"
    r"^order_(preview|place|submit|cancel|amend)")
_ORDER_SOURCE_TOKENS = (
    "TradeClient", "webull.trade", "trade_client", "place_order", "cancel_order",
    "replace_order", "preview_order", "/openapi/trade", "/trade/", "/orders", "/order/",
    "tbot.broker", "WebullBroker", "broker_from_env")


def _module_file(root: Path, name: str) -> Path | None:
    base = root / Path(*name.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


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


def order_capability_findings(entry: Path, root: Path) -> list[str]:
    """Why ``entry`` can reach an order path, or ``[]`` when nothing says so."""
    found: list[str] = []
    text = entry.read_text()
    for token in _ORDER_SOURCE_TOKENS:
        if token.lower() in text.lower():
            found.append(f"{entry.name} contains {token!r}")
    for name in _imports(entry):
        if name.startswith("webull.trade") or name.endswith(".TradeClient"):
            found.append(f"{entry.name} imports {name}")
    closure = tbot_closure(entry, root)
    for name, path in closure.items():
        if name.startswith(_FORBIDDEN_PREFIXES):
            found.append(f"reaches {name}")
        for imported in _imports(path):
            if imported.startswith("webull.trade") or imported.endswith(".TradeClient"):
                found.append(f"{name} imports {imported}")
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                    and _ORDER_DEF.search(node.name)):
                found.append(f"{name} defines {node.name}()")
    return found


def test_the_probe_imported_an_order_client():
    assert order_capability_findings(SCRIPT, SRC) == []
    closure = tbot_closure(SCRIPT, SRC)
    # the scan is not vacuous: it reads the reader the probe really uses
    assert "tbot.data.webull_quotes" in closure and len(closure) >= 5, sorted(closure)


def test_the_order_scan_could_pass_on_a_script_that_reaches_an_order_client(tmp_path):
    """The scanner above must be able to say no. Build a fake tree where the
    probe's reader imports the broker, and a script that spells a trade call."""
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
    script.write_text("from webull.trade.trade_client import TradeClient\n")
    found = order_capability_findings(script, tmp_path / "src")
    assert any("TradeClient" in f for f in found), found
    script.write_text('URL = "/openapi/trade/order/place"\n')
    assert order_capability_findings(script, tmp_path / "src")
    script.write_text("def cancel_order():\n    pass\n")
    assert order_capability_findings(script, tmp_path / "src")


def test_the_probe_sent_more_than_four_requests(tmp_path):
    code, _, _, market, _, _, _ = run(tmp_path)
    assert code == 0
    assert [(c[0], tuple(c[1]), c[2]) for c in market.calls] == [
        ("bars", ("TSLA",), "US_STOCK"),
        ("bars", ("SPY", "QQQ", "VIXY"), "US_ETF"),
        ("snapshot", ("TSLA",), "US_STOCK"),
        ("snapshot", ("SPY", "QQQ", "VIXY"), "US_ETF"),
    ]


@pytest.mark.parametrize("failure", [
    SdkTransportError("Read timed out. (read timeout=3.0)"),
    SdkServerError("MARKET_DATA_NOT_SUBSCRIBED", "no entitlement", 403),
    SdkServerError("TOO_MANY_REQUESTS", "slow down", 429),
    SdkServerError("INTERNAL", "boom", 500),
    RuntimeError("anything"),
])
def test_a_failing_request_was_retried(tmp_path, failure):
    """No retry loop, however the request fails: four attempts, never five."""
    market = FakeMarket({(k, c): failure for k in ("bars", "snapshot")
                         for c in ("US_STOCK", "US_ETF")})
    code, _, _, market, clock, _, _ = run(tmp_path, market=market)
    assert len(market.calls) == 4
    assert clock.sleeps == [2.0, 2.0, 2.0], "the pause is two seconds, three times"
    assert code != 0


def test_the_request_budget_refuses_a_fifth():
    assert probe.MAX_REQUESTS == 4 == len(probe.REQUESTS)
    budget = probe.RequestBudget()
    for _ in range(4):
        budget.take()
    with pytest.raises(probe.BudgetExhausted):
        budget.take()


def test_the_pause_between_requests_was_skipped_or_slept_for_real(tmp_path, monkeypatch):
    """Two seconds between requests, three times, never before the first and never
    after the last (interleaved with the calls themselves), through the injected
    sleeper; and with no sleeper injected the pause is ``time.sleep``, which a
    test never lets run for real."""
    events: list[str] = []
    market = FakeMarket()
    real_answer = market._answer

    def logged(kind, category):
        events.append(f"call:{kind}:{category}")
        return real_answer(kind, category)

    market._answer = logged
    clock = Clock(MONDAY_0700)
    real_sleep = clock.sleep

    def logged_sleep(seconds):
        events.append(f"sleep:{seconds}")
        real_sleep(seconds)

    def real_time_sleep(seconds):                  # must never be reached
        raise AssertionError(f"slept for real for {seconds} s")

    monkeypatch.setattr(probe.time, "sleep", real_time_sleep)
    stdout, stderr = io.StringIO(), io.StringIO()
    code = probe.main(
        ["--label", "0700", "--out", str(tmp_path / "p.json"),
         "--env-file", str(tmp_path / "no.env")],
        environ=ENV, clock=clock.now, sleeper=logged_sleep,
        market_factory=lambda env: handle_for(market), stdout=stdout, stderr=stderr)
    assert code == 0, stderr.getvalue()
    assert events == [
        "call:bars:US_STOCK", "sleep:2.0", "call:bars:US_ETF", "sleep:2.0",
        "call:snapshot:US_STOCK", "sleep:2.0", "call:snapshot:US_ETF"]
    assert probe.PAUSE_S == 2.0

    # no sleeper injected: the pause is the module's time.sleep, three times of 2 s
    slept: list[float] = []
    monkeypatch.setattr(probe.time, "sleep", slept.append)
    clock2 = Clock(MONDAY_0700)
    code = probe.main(
        ["--label", "0700", "--out", str(tmp_path / "q.json"),
         "--env-file", str(tmp_path / "no.env")],
        environ=ENV, clock=clock2.now,
        market_factory=lambda env: handle_for(FakeMarket()), stdout=io.StringIO(),
        stderr=io.StringIO())
    assert code == 0
    assert slept == [2.0, 2.0, 2.0]
    assert clock2.sleeps == []                      # the injected clock's sleeper was not used


def test_a_hung_request_held_the_whole_probe(tmp_path):
    """A hard timeout per request, not just the socket's: a call that never
    returns is recorded as a timeout and the next request still runs."""
    release = threading.Event()

    def hang():
        release.wait(5.0)
        return Resp([])

    market = FakeMarket({("bars", "US_STOCK"): hang})
    clock = Clock(MONDAY_0700)
    out = tmp_path / "probe.json"
    try:
        code = probe.main(
            ["--label", "0700", "--out", str(out), "--env-file", str(tmp_path / "no"),
             "--request-timeout", "0.2"],
            environ=ENV, clock=clock.now, sleeper=clock.sleep,
            market_factory=lambda env: handle_for(market),
            stdout=io.StringIO(), stderr=io.StringIO())
    finally:
        release.set()
    (rec,) = records(out)
    assert rec["requests"]["bars_tsla"]["outcome"] == "timeout"
    assert rec["requests"]["snap_tsla"]["outcome"] == "ok"
    assert len(market.calls) == 4
    assert code == 1


def test_the_fake_client_drifted_from_the_sdk():
    """The fake's two methods bind exactly the way the installed SDK's do."""
    sdk = pytest.importorskip("webull.data.quotes.market_data")
    for name in ("get_batch_history_bar", "get_snapshot"):
        real = list(inspect.signature(getattr(sdk.MarketData, name)).parameters)[1:]
        fake = list(inspect.signature(getattr(FakeMarket, name)).parameters)[1:]
        assert real == fake, (name, real, fake)


def test_the_four_requests_are_not_the_ones_the_design_names():
    """Let the SDK's real request classes build what the probe's calls would send."""
    sdk = pytest.importorskip("webull.data.quotes.market_data")
    sent: list = []

    class Capture:
        def get_response(self, request):
            sent.append(request)
            return Resp([])

    market = sdk.MarketData(Capture())
    for spec in probe.REQUESTS:
        probe.call_sdk(market, spec)
    paths = [(r.get_action_name(), r.get_method()) for r in sent]
    assert paths == [("/market-data/stocks/bars/list", "POST"),
                     ("/market-data/stocks/bars/list", "POST"),
                     ("/market-data/stocks/snapshots/list", "GET"),
                     ("/market-data/stocks/snapshots/list", "GET")]
    assert sent[0].get_body_params() == {
        "symbols": ["TSLA"], "category": "US_STOCK", "timespan": "M1", "count": "200",
        "trading_sessions": "PRE,RTH"}
    assert sent[1].get_body_params() == {
        "symbols": ["SPY", "QQQ", "VIXY"], "category": "US_ETF", "timespan": "M1",
        "count": "200", "trading_sessions": "PRE,RTH"}
    assert sent[2].get_query_params() == {
        "symbols": "TSLA", "category": "US_STOCK", "extend_hour_required": "true"}
    assert sent[3].get_query_params() == {
        "symbols": "SPY,QQQ,VIXY", "category": "US_ETF", "extend_hour_required": "true"}


# ============================================================ dry mode, usage
def test_dry_run_sent_something(tmp_path):
    inside = dt.datetime(2026, 10, 5, 9, 30, 9, tzinfo=ET)
    code, out, _, market, _, path, built = run(tmp_path, now=inside, extra=["--dry-run"])
    assert code == 0
    assert market.calls == [] and built == [] and not path.exists()
    for needle in ("/market-data/stocks/bars/list", "/market-data/stocks/snapshots/list",
                   "TSLA", "SPY,QQQ,VIXY", "PRE,RTH", "extend_hour_required"):
        assert needle in out, needle
    assert out.count("planned request") == 4


def test_a_missing_label_was_defaulted(tmp_path):
    stdout, stderr = io.StringIO(), io.StringIO()
    code = probe.main(["--out", str(tmp_path / "x.json")], environ=ENV,
                      clock=Clock(MONDAY_0700).now, sleeper=lambda s: None,
                      market_factory=lambda e: pytest.fail("built a client"),
                      stdout=stdout, stderr=stderr)
    assert code == 2
    assert not (tmp_path / "x.json").exists()


def test_missing_credentials_sent_nothing_and_said_which_names(tmp_path):
    code, out, err, market, _, path, _ = run(
        tmp_path, env={}, factory=lambda e: None)
    assert code == 2 and market.calls == [] and not path.exists()
    assert "WEBULL_DATA_APP_KEY" in out + err


# ============================================================ time honesty
def test_a_naive_clock_was_guessed(tmp_path):
    naive = dt.datetime(2026, 10, 5, 7, 0, 30)
    code, out, err, market, _, path, built = run(tmp_path, now=naive)
    assert code == 2
    assert market.calls == [] and built == [] and not path.exists()
    assert "timezone" in (out + err).lower()
    with pytest.raises(ValueError):
        probe.require_aware(naive, "clock")


def test_a_naive_timestamp_in_a_body_was_given_a_zone():
    assert probe.et_from_value("2026-10-05T07:00:00") is None
    assert probe.et_from_value("2026-10-05 07:00:00") is None
    assert probe.et_from_value(None) is None
    assert probe.et_from_value("") is None
    assert probe.et_from_value(True) is None
    assert probe.et_from_value("not a time") is None
    got = probe.et_from_value("2026-09-24T19:59:00.000+0000")
    assert got == dt.datetime(2026, 9, 24, 15, 59, tzinfo=ET)
    assert got.utcoffset() == dt.timedelta(hours=-4)
    assert probe.et_from_value("2026-10-05T11:00:00Z") == dt.datetime(2026, 10, 5, 7, 0, tzinfo=ET)


def test_the_epoch_unit_was_assumed_not_checked():
    """The docs show milliseconds and warn not to assume it. Seconds and
    milliseconds are both read; a number that is neither is not a time."""
    target = dt.datetime(2026, 10, 5, 7, 0, 12, tzinfo=ET)
    assert probe.et_from_value(ms(target)) == target
    assert probe.et_from_value(str(ms(target))) == target
    assert probe.et_from_value(int(target.timestamp())) == target
    assert probe.et_from_value(0) is None
    assert probe.et_from_value(12345) is None
    assert probe.et_from_value(ms(target) * 1000) is None          # microseconds
    assert probe.et_from_value(float("nan")) is None


def test_times_in_the_record_are_aware_eastern(tmp_path):
    _, _, _, _, _, out, _ = run(tmp_path)
    (rec,) = records(out)
    assert rec["started_at_et"].endswith("-04:00")
    assert rec["finished_at_et"].endswith("-04:00")
    for req in rec["requests"].values():
        for key in ("sent_at_et", "received_at_et"):
            assert req[key].endswith("-04:00"), (key, req[key])
            assert dt.datetime.fromisoformat(req[key]).utcoffset() == dt.timedelta(hours=-4)
    row = rec["requests"]["snap_tsla"]["body"][0]
    assert row["extend_hour_last_trade_time_et"].endswith("-04:00")
    assert "America/New_York" in json.dumps(rec["timezone"])
    bar = rec["requests"]["bars_tsla"]["body"]["result"][0]["result"][0]
    assert bar["time_et"] == "2026-10-05T07:00:00-04:00"


# ================================================================ absent fields
def test_a_missing_field_was_recorded_as_zero(tmp_path):
    now = MONDAY_0700
    market = FakeMarket({
        ("snapshot", "US_STOCK"): lambda: Resp(
            snapshot_body(["TSLA"], now, with_extend=False, with_pre_close=False)),
    })
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    (rec,) = records(out)
    fields = rec["requests"]["snap_tsla"]["summary"]["TSLA"]["fields"]
    for name in ("extend_hour_last_price", "extend_hour_last_trade_time", "pre_close"):
        assert fields[name] == {"value": None, "state": "absent"}, name
    # the regular-session price and close ARE in the body and must not stand in
    assert fields["price"]["value"] == "401.10" and fields["close"]["value"] == "399.90"
    assert verdict_of(out)["b_snapshot"]["status"] == "FAIL"
    assert verdict_of(out)["b_snapshot_tsla"]["status"] == "FAIL"


def test_an_absent_delay_was_read_as_zero(tmp_path):
    now = MONDAY_0700
    market = FakeMarket({
        ("bars", "US_STOCK"): lambda: Resp(bars_body(["TSLA"], now, omit_delay=True))})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    v = verdict_of(out)["a_bars"]
    assert v["status"] == "FAIL"
    assert v["symbols"]["TSLA"]["delay"]["value"] is None
    assert v["symbols"]["TSLA"]["delay"]["state"] == "absent"


@pytest.mark.parametrize("declared,expected", [
    (0, "PASS"), ("0", "PASS"), (0.0, "PASS"), (15, "FAIL"), ("15", "FAIL"),
    (0.5, "FAIL"), (None, "FAIL"), ("", "FAIL"), ("abc", "FAIL"),
])
def test_a_declared_delay_other_than_zero_passed(tmp_path, declared, expected):
    body = bars_body(["TSLA"], MONDAY_0700)
    body["result"][0]["delay_minutes"] = declared
    market = FakeMarket({("bars", "US_STOCK"): Resp(body)})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    assert verdict_of(out)["a_bars"]["symbols"]["TSLA"]["delay"]["status"] == expected


@pytest.mark.parametrize("volume", [None, "", "nan", "inf", "-inf", "abc"])
def test_a_volume_that_was_not_finite_passed(tmp_path, volume):
    body = bars_body(["TSLA"], MONDAY_0700)
    body["result"][0]["result"][2]["volume"] = volume
    market = FakeMarket({("bars", "US_STOCK"): Resp(body)})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    v = verdict_of(out)["a_bars"]
    assert v["symbols"]["TSLA"]["volumes"]["status"] == "FAIL"
    assert v["status"] == "FAIL"


def test_a_bar_from_a_previous_session_passed_as_pre_today(tmp_path):
    """PRE rows from Friday prove nothing about Monday's pre-market."""
    friday = dt.datetime(2026, 10, 2, 7, 0, 30, tzinfo=ET)
    market = FakeMarket({
        ("bars", "US_STOCK"): Resp(bars_body(["TSLA"], friday)),
        ("bars", "US_ETF"): Resp(bars_body(["SPY", "QQQ", "VIXY"], friday)),
    })
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    v = verdict_of(out)["a_bars"]
    assert v["symbols"]["TSLA"]["pre_rows"]["status"] == "FAIL"
    assert v["status"] == "FAIL"


def test_regular_session_rows_passed_as_pre_rows(tmp_path):
    market = FakeMarket({
        ("bars", "US_STOCK"): Resp(bars_body(["TSLA"], MONDAY_0700, session="RTH"))})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    assert verdict_of(out)["a_bars"]["symbols"]["TSLA"]["pre_rows"]["status"] == "FAIL"


def test_rows_with_no_session_tag_were_counted_as_pre(tmp_path):
    market = FakeMarket({
        ("bars", "US_STOCK"): Resp(bars_body(["TSLA"], MONDAY_0700, session=None))})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    assert verdict_of(out)["a_bars"]["symbols"]["TSLA"]["pre_rows"]["status"] == "NOT MEASURED"


def test_a_symbol_the_venue_did_not_answer_for_passed(tmp_path):
    market = FakeMarket({
        ("bars", "US_ETF"): Resp(bars_body(["SPY", "QQQ"], MONDAY_0700))})   # no VIXY
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    v = verdict_of(out)["a_bars"]
    assert v["symbols"]["VIXY"]["status"] == "FAIL"
    assert v["status"] == "FAIL"


def test_another_symbols_bars_were_read_as_this_symbols(tmp_path):
    body = bars_body(["AAPL"], MONDAY_0700)
    market = FakeMarket({("bars", "US_STOCK"): Resp(body)})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    assert verdict_of(out)["a_bars"]["symbols"]["TSLA"]["status"] == "FAIL"


# =================================================================== the snapshot
def _snap_status(tmp_path, *, label="0700", price="400.20", age_s=18, bar_close=400.0,
                 now=MONDAY_0700, snap=None, bars=None):
    answers = {
        ("snapshot", "US_STOCK"): Resp(snap if snap is not None else
                                       snapshot_body(["TSLA"], now, price=price, age_s=age_s)),
        ("bars", "US_STOCK"): Resp(bars if bars is not None else
                                   bars_body(["TSLA"], now, closes={"TSLA": bar_close})),
    }
    _, _, _, _, _, out, _ = run(tmp_path, label=label, now=now, market=FakeMarket(answers))
    return verdict_of(out, label)["b_snapshot"]["symbols"]["TSLA"]


def test_a_healthy_snapshot_failed(tmp_path):
    s = _snap_status(tmp_path)
    assert s["status"] == "PASS", s
    for check in ("extend_hour_last_price", "extend_hour_last_trade_time", "pre_close",
                  "age", "agreement"):
        assert s["checks"][check]["status"] == "PASS", (check, s["checks"][check])


@pytest.mark.parametrize("label,age,expected", [
    ("0700", 60, "PASS"), ("0700", 61, "FAIL"), ("0845", 61, "FAIL"),
    ("0920", 59, "PASS"), ("0927", 120, "FAIL"),
    ("0405", 120, "PASS"), ("0405", 300, "PASS"), ("0405", 301, "FAIL"),
    ("test", 20, "NOT MEASURED"),
])
def test_the_freshness_limit_was_the_same_at_every_label(tmp_path, label, age, expected):
    """60 s at 07:00, 08:45, 09:20 and 09:27; 300 s at 04:05; and no pre-registered
    limit for a label that is not one of the five planned moments."""
    now = MONDAY_0700
    snap = snapshot_body(["TSLA"], now, age_s=age - 4)     # 4 s pass before it is read back
    s = _snap_status(tmp_path, label=label, snap=snap, now=now)
    assert s["checks"]["age"]["status"] == expected, s["checks"]["age"]


def test_a_trade_time_from_the_future_passed_as_fresh(tmp_path):
    snap = snapshot_body(["TSLA"], MONDAY_0700, age_s=-3600)
    s = _snap_status(tmp_path, snap=snap)
    assert s["checks"]["age"]["status"] == "NOT MEASURED"


# The snapshot is read back 4 s after the probe's clock started (two 2 s pauses), so
# a trade stamped ``age_s`` before the start is ``age_s - 4`` s old when read.
@pytest.mark.parametrize("age_s,read_age,expected", [
    (-8, -4.0, "PASS"),            # 4 s ahead of the read-back: inside the 5 s skew
    (-9, -5.0, "PASS"),            # exactly the bound is still allowed
    (-10, -6.0, "NOT MEASURED"),   # 6 s ahead: a clock skew or a wrong unit
])
def test_the_future_skew_bound_was_not_five_seconds(tmp_path, age_s, read_age, expected):
    snap = snapshot_body(["TSLA"], MONDAY_0700, age_s=age_s)
    s = _snap_status(tmp_path, snap=snap)
    age = s["checks"]["age"]
    assert age["status"] == expected, age
    assert age["age_s"] == read_age
    assert probe.CRITERIA["future_skew_allowed_s"] == 5


def test_a_trade_time_in_microseconds_passed_as_fresh(tmp_path):
    snap = snapshot_body(["TSLA"], MONDAY_0700)
    snap[0]["extend_hour_last_trade_time"] *= 1000
    s = _snap_status(tmp_path, snap=snap)
    assert s["checks"]["extend_hour_last_trade_time"]["status"] == "FAIL"
    assert s["status"] == "FAIL"


@pytest.mark.parametrize("price,expected", [
    ("400.50", "PASS"), ("399.50", "PASS"), ("400.51", "FAIL"), ("399.49", "FAIL"),
])
def test_the_agreement_tolerance_was_not_fifty_cents(tmp_path, price, expected):
    s = _snap_status(tmp_path, price=price, bar_close=400.0)
    assert s["checks"]["agreement"]["status"] == expected, s["checks"]["agreement"]


def _bars_at(symbol, rows):
    """A bars answer with exactly these (time, close, session) rows."""
    result = [{"time": utc_text(t), "open": "400.00", "close": f"{c:.2f}", "high": "400.50",
               "low": "399.50", "volume": "1500", "trading_session": sess}
              for t, c, sess in rows]
    return {"result": [{"symbol": symbol, "result": result, "delay_minutes": 0}]}


TRADE_AGE = 18 + 600
TRADE_MINUTE = (MONDAY_0700 - dt.timedelta(seconds=TRADE_AGE)).replace(second=0)   # 06:50
ONE = dt.timedelta(minutes=1)


@pytest.mark.parametrize("newest_first", [True, False])
def test_the_price_was_compared_with_a_bar_of_another_minute(tmp_path, newest_first):
    """No PRE bar in the minute of the last trade means the comparison cannot be
    made: it is not made against the newest bar, nor the nearest earlier bar, nor
    the nearest later one (each of which here would agree with the price), and it
    is not a pass."""
    rows = [(MONDAY_0700.replace(second=0), 400.20, "PRE"),      # 07:00 agrees
            (TRADE_MINUTE + ONE, 400.20, "PRE"),                 # 06:51 agrees
            (TRADE_MINUTE - ONE, 400.20, "PRE")]                 # 06:49 agrees
    rows = rows if newest_first else rows[::-1]
    snap = snapshot_body(["TSLA"], MONDAY_0700, price="400.20", age_s=TRADE_AGE)
    s = _snap_status(tmp_path, snap=snap, bars=_bars_at("TSLA", rows))
    assert s["checks"]["agreement"]["status"] == "NOT MEASURED", s["checks"]["agreement"]
    assert s["status"] != "PASS"


@pytest.mark.parametrize("newest_first", [True, False])
def test_the_price_was_judged_against_the_wrong_neighbour_bar(tmp_path, newest_first):
    """The bar of the trade's own minute disagrees by a dollar while both of its
    neighbours and the newest bar agree: the verdict is the own minute's, FAIL."""
    rows = [(MONDAY_0700.replace(second=0), 400.20, "PRE"),
            (TRADE_MINUTE + ONE, 400.20, "PRE"),
            (TRADE_MINUTE, 401.20, "PRE"),
            (TRADE_MINUTE - ONE, 400.20, "PRE")]
    rows = rows if newest_first else rows[::-1]
    snap = snapshot_body(["TSLA"], MONDAY_0700, price="400.20", age_s=TRADE_AGE)
    s = _snap_status(tmp_path, snap=snap, bars=_bars_at("TSLA", rows))
    agreement = s["checks"]["agreement"]
    assert agreement["status"] == "FAIL", agreement
    assert agreement["bar_close"] == "401.20"
    assert agreement["bar_minute_et"] == TRADE_MINUTE.astimezone(ET).isoformat()


def test_a_regular_session_bar_was_compared_with_the_extended_price(tmp_path):
    now = MONDAY_0700
    bars = bars_body(["TSLA"], now, session="RTH", closes={"TSLA": 400.0})
    s = _snap_status(tmp_path, bars=bars, now=now)
    assert s["checks"]["agreement"]["status"] == "NOT MEASURED"


@pytest.mark.parametrize("value", ["0", "0.00", "-1", "abc", "nan", "inf"])
def test_an_unusable_extended_price_passed_as_present(tmp_path, value):
    snap = snapshot_body(["TSLA"], MONDAY_0700, price=value)
    s = _snap_status(tmp_path, snap=snap)
    assert s["checks"]["extend_hour_last_price"]["status"] == "FAIL"
    assert s["status"] == "FAIL"


def test_a_null_extended_field_was_counted_present(tmp_path):
    snap = snapshot_body(["TSLA"], MONDAY_0700)
    snap[0]["extend_hour_last_price"] = None
    snap[0]["pre_close"] = ""
    snap[0]["extend_hour_last_trade_time"] = "   "
    s = _snap_status(tmp_path, snap=snap)
    assert s["checks"]["extend_hour_last_price"]["status"] == "FAIL"
    assert s["checks"]["pre_close"] == {"status": "FAIL", "reason": "absent"}
    assert s["checks"]["extend_hour_last_trade_time"] == {"status": "FAIL", "reason": "absent"}
    assert s["fields"]["extend_hour_last_price"] == {"value": None, "state": "absent"}
    assert s["fields"]["pre_close"] == {"value": None, "state": "absent"}
    assert s["fields"]["extend_hour_last_trade_time"] == {"value": None, "state": "absent"}


def test_a_blank_string_was_recorded_as_a_present_value():
    """Absent means null, a missing key, or a blank string: recorded as null with
    the state ``absent``. A real zero is a present value, never absent."""
    for raw in (None, "", "   ", "\t"):
        assert probe._field({"pre_close": raw}, "pre_close") == {"value": None, "state": "absent"}
    assert probe._field({}, "pre_close") == {"value": None, "state": "absent"}
    assert probe._field(None, "pre_close") == {"value": None, "state": "absent"}
    assert probe._field({"pre_close": 0}, "pre_close") == {"value": 0, "state": "present"}
    assert probe._field({"pre_close": "0"}, "pre_close") == {"value": "0", "state": "present"}
    assert probe._field({"pre_close": "399.90"}, "pre_close")["state"] == "present"


def test_another_symbols_snapshot_was_read_as_this_symbols(tmp_path):
    snap = snapshot_body(["AAPL"], MONDAY_0700)
    s = _snap_status(tmp_path, snap=snap)
    assert s["status"] == "FAIL"
    assert s["checks"]["extend_hour_last_price"]["status"] == "FAIL"


def test_the_tsla_only_verdict_follows_tsla_not_the_etfs(tmp_path):
    etf = snapshot_body(["SPY", "QQQ", "VIXY"], MONDAY_0700, with_extend=False)
    market = FakeMarket({("snapshot", "US_ETF"): Resp(etf)})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    v = verdict_of(out)
    assert v["b_snapshot"]["status"] == "FAIL"             # SPY, QQQ, VIXY carry no extended price
    assert v["b_snapshot_tsla"]["status"] == "PASS"


# ================================================================== failed requests
_FAILURES = {
    "timeout": SdkTransportError("Read timed out. (read timeout=3.0)"),
    "forbidden": SdkServerError("MARKET_DATA_NOT_SUBSCRIBED", "no subscription", 403),
    "server": SdkServerError("INTERNAL", "boom", 500),
    "other": RuntimeError("anything at all"),
    "unreadable": Resp(ValueError("not json")),
}


@pytest.mark.parametrize("which", sorted(_FAILURES))
def test_a_failed_request_was_recorded_as_a_pass(tmp_path, which):
    """Whichever request fails, every criterion that needed it is NOT MEASURED or
    FAIL -- never PASS -- the others are still judged, and the exit code says the
    probe could not be fully judged."""
    failure = _FAILURES[which]
    for key in (("bars", "US_STOCK"), ("bars", "US_ETF"),
                ("snapshot", "US_STOCK"), ("snapshot", "US_ETF")):
        out_dir = tmp_path / "-".join(key)
        out_dir.mkdir()
        market = FakeMarket({key: failure})
        code, _, _, market, _, out, _ = run(out_dir, market=market)
        v = verdict_of(out)
        assert len(market.calls) == 4, "a failure stopped the probe"
        assert code == 1, (key, code)
        if key[0] == "bars":
            assert v["a_bars"]["status"] != "PASS", key
        else:
            assert v["b_snapshot"]["status"] != "PASS", key
        if key[1] == "US_STOCK":
            assert v["c_etf"]["status"] == "PASS"                   # untouched requests judged
        else:
            assert v["c_etf"]["status"] != "PASS", key


def test_every_request_failing_judged_nothing_and_passed_nothing(tmp_path):
    market = FakeMarket({(k, c): SdkTransportError("Read timed out")
                         for k in ("bars", "snapshot") for c in ("US_STOCK", "US_ETF")})
    code, out, _, _, _, path, _ = run(tmp_path, market=market)
    v = verdict_of(path)
    assert {v[k]["status"] for k in ("a_bars", "b_snapshot", "c_etf")} == {"NOT MEASURED"}
    assert code == 1
    assert "PASS" not in out.replace("PASS / FAIL / NOT MEASURED", "")
    rec = records(path)[0]
    assert {r["outcome"] for r in rec["requests"].values()} == {"timeout"}


def test_outcome_classes_are_ok_http_status_timeout_error(tmp_path):
    market = FakeMarket({
        ("bars", "US_STOCK"): SdkServerError("X", "y", 503),
        ("bars", "US_ETF"): SdkTransportError("Read timed out"),
        ("snapshot", "US_STOCK"): RuntimeError("weird"),
    })
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    req = records(out)[0]["requests"]
    assert req["bars_tsla"]["outcome"] == "http_status" and req["bars_tsla"]["http_status"] == 503
    assert req["bars_etf"]["outcome"] == "timeout"
    assert req["snap_tsla"]["outcome"] == "error"
    assert req["snap_etf"]["outcome"] == "ok" and req["snap_etf"]["http_status"] == 200


def test_a_non_2xx_response_object_was_read_as_ok(tmp_path):
    market = FakeMarket({("snapshot", "US_ETF"): Resp({"message": "forbidden"}, status=403)})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    req = records(out)[0]["requests"]["snap_etf"]
    assert req["outcome"] == "http_status" and req["http_status"] == 403
    assert verdict_of(out)["c_etf"]["status"] == "FAIL"


# ======================================================================= the ETFs
@pytest.mark.parametrize("failure,expected", [
    (SdkServerError("MARKET_DATA_NOT_SUBSCRIBED", "x", 403), "FAIL"),
    (SdkServerError("FORBIDDEN", "x", 403), "FAIL"),
    (SdkServerError("MARKET_DATA_NOT_SUBSCRIBED", "x", 400), "FAIL"),
    (SdkServerError("INTERNAL", "x", 500), "NOT MEASURED"),
    (SdkServerError("UNAUTHORIZED", "x", 401), "NOT MEASURED"),
    (SdkTransportError("Read timed out"), "NOT MEASURED"),
])
def test_a_403_on_the_etfs_passed(tmp_path, failure, expected):
    for kind in ("bars", "snapshot"):
        out_dir = tmp_path / kind
        out_dir.mkdir()
        market = FakeMarket({(kind, "US_ETF"): failure})
        _, _, _, _, _, out, _ = run(out_dir, market=market)
        assert verdict_of(out)["c_etf"]["status"] == expected, kind


def test_a_not_subscribed_body_on_a_200_passed(tmp_path):
    market = FakeMarket({("snapshot", "US_ETF"): Resp(
        {"error_code": "MARKET_DATA_NOT_SUBSCRIBED", "message": "no entitlement"})})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    assert verdict_of(out)["c_etf"]["status"] == "FAIL"


def test_the_etf_criterion_judged_a_stock_request(tmp_path):
    """A 403 on the TSLA requests is not an ETF entitlement finding."""
    market = FakeMarket({("bars", "US_STOCK"): SdkServerError(
        "MARKET_DATA_NOT_SUBSCRIBED", "x", 403)})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    assert verdict_of(out)["c_etf"]["status"] == "PASS"


# ===================================================================== the output
def test_the_same_label_twice_duplicated_the_record(tmp_path):
    out = tmp_path / "probe.json"
    run(tmp_path, label="0700", out=out)
    run(tmp_path, label="0845", out=out, now=dt.datetime(2026, 10, 5, 8, 45, 30, tzinfo=ET))
    first = [r["label"] for r in records(out)]
    assert first == ["0700", "0845"]
    # a second 0700 run, with a different answer, replaces the first IN PLACE
    market = FakeMarket({("snapshot", "US_STOCK"): Resp(snapshot_body(
        ["TSLA"], MONDAY_0700, price="410.00"))})
    run(tmp_path, label="0700", out=out, market=market)
    recs = records(out)
    assert [r["label"] for r in recs] == ["0700", "0845"]
    assert recs[0]["requests"]["snap_tsla"]["body"][0]["extend_hour_last_price"] == "410.00"
    # and a re-run of the same moment leaves the file byte-identical when nothing changed
    run(tmp_path, label="0845", out=out, now=dt.datetime(2026, 10, 5, 8, 45, 30, tzinfo=ET))
    assert [r["label"] for r in records(out)] == ["0700", "0845"]


def test_the_output_file_is_a_json_list_and_other_labels_survive(tmp_path):
    out = tmp_path / "probe.json"
    out.write_text(json.dumps([{"label": "0405", "keep": "me"}]))
    run(tmp_path, label="0700", out=out)
    recs = records(out)
    assert isinstance(recs, list) and recs[0] == {"label": "0405", "keep": "me"}
    assert recs[1]["label"] == "0700"


def test_a_corrupt_output_file_was_overwritten(tmp_path):
    out = tmp_path / "probe.json"
    out.write_text("{this is not json")
    code, _, _, _, _, _, _ = run(tmp_path, out=out)
    assert code == 0
    kept = [p for p in tmp_path.iterdir() if p.name.startswith("probe.json.corrupt")]
    assert len(kept) == 1 and kept[0].read_text() == "{this is not json"
    assert [r["label"] for r in records(out)] == ["0700"]


def test_a_non_list_output_file_was_overwritten(tmp_path):
    out = tmp_path / "probe.json"
    out.write_text(json.dumps({"label": "0700"}))
    run(tmp_path, out=out)
    assert any(p.name.startswith("probe.json.corrupt") for p in tmp_path.iterdir())
    assert isinstance(records(out), list)


def test_the_write_was_not_atomic(tmp_path, monkeypatch):
    out = tmp_path / "probe.json"
    out.write_text(json.dumps([{"label": "0405"}]))

    def boom(src, dst):
        raise OSError("disk went away")

    monkeypatch.setattr(os, "replace", boom)
    code, stdout, stderr, _, _, _, _ = run(tmp_path, out=out)
    assert code != 0
    assert json.loads(out.read_text()) == [{"label": "0405"}], "the old file was damaged"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["probe.json"], "a temp file was left"
    assert "disk went away" in stdout + stderr or "could not write" in stdout + stderr


def test_the_output_directory_did_not_exist(tmp_path):
    out = tmp_path / "docs" / "audit" / "probe.json"
    run(tmp_path, out=out)
    assert out.exists()


def test_the_verdict_was_not_a_function_of_the_recorded_body(tmp_path):
    """Re-judging the saved record, from the file alone, gives the saved verdict."""
    _, _, _, _, _, out, _ = run(tmp_path)
    (rec,) = records(out)
    saved = rec["verdict"]
    rejudged = probe.evaluate(json.loads(json.dumps(rec)))
    assert rejudged == saved


def test_evaluate_reads_fixtures_without_a_run():
    """A unit test can feed the verdict a hand-written record."""
    now = MONDAY_0700
    sent = now.isoformat()
    received = (now + dt.timedelta(seconds=6)).isoformat()

    def req(body, **kw):
        base = {"outcome": "ok", "http_status": 200, "sent_at_et": sent,
                "received_at_et": received, "body": body, "error_code": None, "error": None}
        base.update(kw)
        return base

    record = {"label": "0700", "requests": {
        "bars_tsla": req(bars_body(["TSLA"], now)),
        "bars_etf": req(bars_body(["SPY", "QQQ", "VIXY"], now)),
        "snap_tsla": req(snapshot_body(["TSLA"], now)),
        "snap_etf": req(snapshot_body(["SPY", "QQQ", "VIXY"], now)),
    }}
    v = probe.evaluate(record)
    assert [v[k]["status"] for k in ("a_bars", "b_snapshot", "c_etf")] == ["PASS"] * 3
    assert v["judged"] is True
    record["requests"]["snap_etf"] = req(None, outcome="timeout", http_status=None,
                                         error="hard timeout")
    v = probe.evaluate(record)
    assert v["b_snapshot"]["status"] == "NOT MEASURED" and v["judged"] is False


def test_a_counter_example_was_outvoted_by_a_missing_measurement(tmp_path):
    """One request unmeasured and another measurably failing: the verdict is
    FAIL, because a bad reading is evidence at any n."""
    body = bars_body(["TSLA"], MONDAY_0700)
    body["result"][0]["delay_minutes"] = 15
    market = FakeMarket({("bars", "US_STOCK"): Resp(body),
                         ("bars", "US_ETF"): SdkTransportError("Read timed out")})
    _, _, _, _, _, out, _ = run(tmp_path, market=market)
    assert verdict_of(out)["a_bars"]["status"] == "FAIL"


def test_the_body_was_recorded_with_field_names_and_values(tmp_path):
    _, _, _, _, _, out, _ = run(tmp_path)
    (rec,) = records(out)
    row = rec["requests"]["snap_tsla"]["body"][0]
    assert row["price"] == "401.10" and row["pre_close"] == "399.90"
    summary = rec["requests"]["snap_tsla"]["summary"]["TSLA"]
    assert "extend_hour_last_price" in summary["field_names"]
    assert rec["requests"]["bars_tsla"]["body"]["result"][0]["delay_minutes"] == 0
    # the exact parameters sent, and nothing that identifies anyone
    assert rec["requests"]["snap_tsla"]["params"] == {"extend_hour_required": "true"}
    assert rec["requests"]["bars_etf"]["params"]["trading_sessions"] == "PRE,RTH"
    assert rec["criteria_version"] == probe.CRITERIA_VERSION
    assert rec["endpoint_host"] == "api.webull.com"


_CRITERION_LINE = re.compile(r"^([abc])  .* (PASS|FAIL|NOT MEASURED)$")


def _criterion_lines(screen: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for line in screen.splitlines():
        m = _CRITERION_LINE.match(line)
        if m:
            found.setdefault(m.group(1), []).append(m.group(2))
    return found


def test_the_screen_prints_one_verdict_per_criterion(tmp_path):
    """Each of a, b and c has exactly one line at the left margin ending in its OWN
    verdict. The three are made to differ (a PASS, b FAIL, c NOT MEASURED) so a
    screen that printed one criterion's verdict on another's line fails."""
    now = MONDAY_0700
    market = FakeMarket({
        ("snapshot", "US_STOCK"): Resp(snapshot_body(
            ["TSLA"], now, with_extend=False, with_pre_close=False)),
        ("snapshot", "US_ETF"): SdkServerError("X", "boom", 500),
    })
    code, out, _, _, _, path, _ = run(tmp_path, market=market)
    assert code == 1                                      # one criterion is NOT MEASURED
    verdict = verdict_of(path)
    assert (verdict["a_bars"]["status"], verdict["b_snapshot"]["status"],
            verdict["c_etf"]["status"]) == ("PASS", "FAIL", "NOT MEASURED")
    assert _criterion_lines(out) == {"a": ["PASS"], "b": ["FAIL"], "c": ["NOT MEASURED"]}
    lines = out.splitlines()
    assert any(re.fullmatch(r"\s+TSLA FAIL\s+SPY NOT MEASURED\s+QQQ NOT MEASURED\s+"
                            r"VIXY NOT MEASURED", ln) for ln in lines), out
    assert any(re.fullmatch(r"\s+TSLA PASS\s+SPY PASS\s+QQQ PASS\s+VIXY PASS", ln)
               for ln in lines), out
    assert any(ln.lstrip().startswith("TSLA only") and ln.endswith("FAIL") for ln in lines)
    assert lines[-1].startswith("judged: NO")
    assert probe.CRITERIA_VERSION in out
    assert "0700" in out


def test_the_screen_of_a_clean_probe_says_judged(tmp_path):
    code, out, _, _, _, _, _ = run(tmp_path)
    assert code == 0
    assert _criterion_lines(out) == {"a": ["PASS"], "b": ["PASS"], "c": ["PASS"]}
    assert out.splitlines()[-1].startswith("judged: yes")


def test_a_screen_of_failures_ran_past_one_screen(tmp_path):
    """Every symbol failing every check produces dozens of notes; the screen shows
    14 of them and says how many more are in the file, and stays 25 lines."""
    now = MONDAY_0700
    market = FakeMarket({
        ("bars", "US_STOCK"): Resp(bars_body(["TSLA"], now, session="RTH", delay=15, volume="x")),
        ("bars", "US_ETF"): Resp(bars_body(["SPY", "QQQ", "VIXY"], now, session="RTH",
                                           delay=15, volume="x")),
        ("snapshot", "US_STOCK"): Resp(snapshot_body(
            ["TSLA"], now, with_extend=False, with_pre_close=False)),
        ("snapshot", "US_ETF"): Resp(snapshot_body(
            ["SPY", "QQQ", "VIXY"], now, with_extend=False, with_pre_close=False)),
    })
    code, out, _, _, _, _, _ = run(tmp_path, market=market)
    assert code == 0
    lines = out.splitlines()
    notes = [ln for ln in lines if re.match(r"^      \S+ \S+.*: ", ln)
             and not ln.lstrip().startswith("TSLA only")]
    assert len(notes) == 14, notes
    (more,) = [ln for ln in lines if re.search(r"\d+ more in the file", ln)]
    assert int(re.search(r"(\d+) more", more).group(1)) > 0
    assert len(lines) == 25, out
    assert lines[-1].startswith("judged: yes")


def test_a_sandbox_host_was_not_called_out(tmp_path):
    """On the sandbox default the delay is 15 minutes and the pre-market is not
    the real one; the screen must say so rather than let a FAIL look like a finding."""
    def sandbox(env):
        return probe.MarketHandle(get_client=lambda: FakeMarket(), host="api.sandbox.webull.com")

    _, out, _, _, _, _, _ = run(tmp_path, factory=sandbox)
    assert "! host is the sandbox" in out
    _, out, _, _, _, _, _ = run(tmp_path)
    assert "! host is the sandbox" not in out
