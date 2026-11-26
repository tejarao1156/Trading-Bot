"""S1 (25 Nov 2026): the SPY and QQQ market lane is gone, so every data request the bot makes is for Tesla.

His words (Eastern time, copied from the session transcript on 25 Nov 2026): 20:02:08 ET, "delete we dont need any of those";
typed 20:02:51 ET, "Add this to the build status file so that we have all the data getting it for Tesla. And just like usual, do a
research, make sure 100% confirm you find all the gaps before you start removing it."; typed 20:03:02 ET, "and if you are removing the
spy and QQQ, tell me how much good data we can get for Tesla." The brief is ``docs/audit/research/remove-spy-qqq-2026-11-25.md``
(local only, ``docs/audit/`` is git-ignored).

What was there: the record-only market lane of F16 (24 Nov 2026), ``tbot.data.market_lane``, one batched ``US_ETF`` bars request for SPY
and QQQ a cycle in session, the ninth SDK call of ``webull_quotes.py``, a class-B tail step of ``run_once``, a prod pin and a rollback
row for the switch ``market_reading_enabled``, and a reader (R6) in the half-day rehearsal.

What these guards pin, each named after the mistake it catches:

* a string constant in the bot's code (or in a script) names SPY, QQQ or ``US_ETF``, so a request for one can be sent;
* a real in-session cycle, over a recording fake of the SDK, asks a symbol that is not Tesla;
* the lane module, its methods on the reader, its field and step on the application, or its switch's pin come back;
* ``webull_quotes.py`` makes a ninth SDK call, or the bars endpoint is asked by anything but the TSLA bar book and the TSLA-only
  watcher door;
* the eight registered rule files stop loading, because one of the twelve inert SPY/QQQ dials left ``DEFAULTS`` (they froze the twelve:
  ``FrozenConfig`` raises for a stored key that ``DEFAULTS`` lacks; none of the eight holds the retired switch, which they were
  registered before the lane existed, so it stays for the purge guard and for a freeze made now);
* the live rule-loop freeze moves because the switch went (Path A of the brief: it stays in ``DEFAULTS``, at false, retired, read by
  nothing, with no ``TBOT_*`` name, no prod pin and no rollback row, and the shared settings row is never purged);
* the Switches page still says a prod profile pins a lane that no longer exists;
* the half-day rehearsal still reads the lane's window.

Every guard was run against ``58cd44ec`` (the live head before the removal); the ones that pin what STAYS (the eight rules, the twelve
dials, the purge) pass there on purpose and are marked in their docstring.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import importlib.util
import inspect
import json
import logging
import pathlib
import re
import subprocess
import sys
import textwrap

import pytest

import tbot.app as app_mod
import tbot.config as cfg
import tbot.data.webull_quotes as wq
from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config
from tbot.market_calendar import ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "tbot"
SCRIPTS = ROOT / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "registered_rules_25_nov"
KEY = "market_reading_enabled"
QUOTES = SRC / "data" / "webull_quotes.py"

#: The ONE place SPY and QQQ stay as string constants: the keys of the inert per-symbol dial map. All eight registered rule files froze the
#: twelve dials ``macd_rsi_spy_*`` and ``macd_rsi_qqq_*``, so they cannot leave ``DEFAULTS`` (G1 of the brief); the map is read only for a
#: symbol the watcher passes to ``profile_for``, and the watcher passes TSLA alone.
DIAL_MAP_FILE = "src/tbot/shadow_learning/compute/macd_rsi_watch.py"
DIAL_MAP_NAME = "SYMBOL_DIAL_KEYS"
#: The hand-run ETF probe of 5 Oct 2026 and its test (deleted on his "Delete it" of 26 Nov 2026, 11:40:00 ET: O1 of the brief).
PROBE = "scripts/probe_webull_premarket.py"
PROBE_TEST = "tests/test_probe_webull_premarket.py"

TWELVE_DIALS = {f"macd_rsi_{sym}_{dial}" for sym in ("spy", "qqq")
                for dial in ("rsi_low", "rsi_high", "rsi_exit", "adx_flat", "first_signal_min", "last_signal_min")}

EIGHT_SDK_OWNERS = {"snapshot", "snapshot_attempt", "list_contracts", "stock_snapshot", "_held_request",
                    "watch_stock_snapshot", "stock_bars_fetch", "shadow_bars_fetch"}
SDK_METHODS = {"get_option_snapshot", "get_snapshot", "list_option_contracts", "get_batch_history_bar"}


def _py(*roots: pathlib.Path):
    for root in roots:
        yield from sorted(root.rglob("*.py"))


def _folded(node: ast.AST) -> str | None:
    """The string a node stands for when it is a constant, or constants joined with ``+`` (``"S" + "PY"``); None for anything else. A name built at run
    time (``"".join(...)``, ``chr``, a format string, a lookup) is NOT folded: only a test that runs the code can see it."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _folded(node.left), _folded(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _code_constants(path: pathlib.Path, *, skip_docstrings: bool = True) -> list[tuple[int, str]]:
    """Every string constant of ``path`` that is part of the code, and every string folded from constants joined with ``+``: a docstring (a bare
    string statement) is history, not a request."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    if skip_docstrings:
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                docs.add(id(node.value))
    return [(n.lineno, value) for n in ast.walk(tree)
            if isinstance(n, (ast.Constant, ast.BinOp)) and id(n) not in docs and (value := _folded(n)) is not None]


def _rel(path: pathlib.Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _dial_map_lines() -> set[int]:
    """The line numbers inside the ``SYMBOL_DIAL_KEYS`` assignment: the one allowed home of the two symbols."""
    path = ROOT / DIAL_MAP_FILE
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lines: set[int] = set()
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else (node.targets[0] if isinstance(node, ast.Assign) else None)
        if isinstance(target, ast.Name) and target.id == DIAL_MAP_NAME:
            lines |= set(range(node.lineno, node.end_lineno + 1))
    return lines


def _constants_equal_to(values: set[str]) -> list[str]:
    allowed_lines = _dial_map_lines()
    found = []
    for path in _py(SRC, SCRIPTS):
        rel = _rel(path)
        for line, value in _code_constants(path):
            if value in values:
                if rel == DIAL_MAP_FILE and line in allowed_lines:
                    continue
                found.append(f"{rel}:{line}: {value!r}")
    return found


# =====================================================================================  no way to ask for them
def test_a_spy_or_qqq_request_was_sent():
    """No string constant equal to ``"SPY"`` or ``"QQQ"`` stands in the bot's code or its scripts (exact match: a log sentence that
    names them is not one, and a docstring is history), and none is folded from constants joined with ``+`` (``"S" + "PY"``). A name built at run
    time (``"".join(...)``, ``chr``, a format) is not seen here: the in-session guard below sees it for the code a cycle reaches, and nothing sees it
    in a script that is not run. The one exception is the inert dial map. On ``58cd44ec`` the constants stood in
    ``market_lane.py`` (``MARKET_SYMBOLS``, ``MARKET_SOURCES``) and ``webull_quotes.py`` (``MARKET_BARS_SYMBOLS``)."""
    assert _dial_map_lines(), "the dial map moved: this guard names it by file and name"
    found = _constants_equal_to({"SPY", "QQQ"})
    assert not found, "\n".join(found)


def test_a_us_etf_request_was_sent():
    """No string constant equal to ``"US_ETF"`` stands in the bot's code or its scripts (the scripts too, with no exception). On ``58cd44ec`` it stood in
    ``market_lane.py`` (``MARKET_CATEGORY``) and ``webull_quotes.py`` (``MARKET_BARS_CATEGORY``)."""
    found = _constants_equal_to({"US_ETF"})
    assert not found, "\n".join(found)


class _Market:
    """A fake of the SDK's market-data client: it records every request that would leave the machine."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def get_batch_history_bar(self, symbols, category, timespan, count="200", real_time_required=None,
                              trading_sessions=None, start_time=None, end_time=None):
        self.calls.append((list(symbols), category))
        return {"result": []}


def test_the_watcher_door_still_refuses_an_etf_symbol_and_category():
    """A guard on what STAYS (it passes on ``58cd44ec`` too): ``shadow_bars_fetch``, the one bars door the MACD/RSI watcher has, is
    TSLA-only and ``US_STOCK``-only, whoever calls: SPY, QQQ and ``US_ETF`` send nothing and count nothing against the breaker."""
    q = wq.WebullQuotes(app_key="k", app_secret="s")
    market = _Market()
    q._market_api = market
    now = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
    for symbol, category in (("SPY", "US_STOCK"), ("QQQ", "US_STOCK"), ("TSLA", "US_ETF"), ("SPY", "US_ETF")):
        assert q.shadow_bars_fetch(symbol, 10, now=now, category=category) is None, (symbol, category)
    assert market.calls == []
    assert wq.SHADOW_BARS_SYMBOLS == ("TSLA",) and wq.SHADOW_BARS_CATEGORIES == ("US_STOCK",)


# =====================================================================================  a whole in-session day
SDK_OWNERS = ("snapshot", "snapshot_attempt", "list_contracts", "stock_snapshot", "_held_request", "watch_stock_snapshot",
              "stock_bars_fetch", "shadow_bars_fetch")
"""The eight methods of ``WebullQuotes`` that own an SDK call (one each, the eight sites the entry counts). A test below reads them from the
source, so a ninth cannot be added without this list moving."""
HELD_OCC = "TSLA261218C00400000"


def _occ(expiry: str, right: str, strike: int) -> str:
    return f"TSLA{expiry}{right}{strike * 1000:08d}"


class _Sdk:
    """The SDK as the bot reaches it: three clients in one fake, answering as a working venue does (a TSLA listing, a TSLA print, option rows for
    every contract asked, no bars). Every request is recorded with the symbols and the category it carries."""

    EXPIRIES = ("261204", "261211", "261218")
    STRIKES = (370, 380, 390, 400, 410, 420, 430)

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str], str | None]] = []

    def _record(self, method: str, args: tuple, kwargs: dict) -> None:
        first = args[0] if args else kwargs.get("symbols", kwargs.get("underlying_symbols", ""))
        symbols = [str(s) for s in first] if isinstance(first, (list, tuple)) else [str(first)]
        category = args[1] if len(args) > 1 else kwargs.get("category")
        self.calls.append((method, symbols, category))

    def list_option_contracts(self, *args, **kwargs):
        self._record("list_option_contracts", args, kwargs)
        rows = [{"symbol": _occ(e, r, k), "root_symbol": "TSLA", "def_type": "STANDARD", "multiplier": 100, "status": "LISTING"}
                for e in self.EXPIRIES for r in "CP" for k in self.STRIKES]
        return {"instruments": rows}

    def get_snapshot(self, *args, **kwargs):
        self._record("get_snapshot", args, kwargs)
        return {"data": [{"symbol": "TSLA", "price": 400.0, "bid": 399.95, "ask": 400.05, "open": 399.0}]}

    def get_option_snapshot(self, *args, **kwargs):
        self._record("get_option_snapshot", args, kwargs)
        symbols = args[0] if args else kwargs.get("symbols", [])
        now_ms = int(dt.datetime.now(dt.UTC).timestamp() * 1000)
        return [{"symbol": s, "bid": 5.0, "ask": 5.2, "price": 5.1, "bid_size": 10, "ask_size": 10, "volume": 100, "open_interest": 1000,
                 "imp_vol": 0.6, "delta": 0.5 if "C" in s[4:] else -0.5, "gamma": 0.01, "theta": -0.1, "vega": 0.2,
                 "quote_time": now_ms, "last_trade_time": now_ms} for s in symbols]

    def get_batch_history_bar(self, *args, **kwargs):
        self._record("get_batch_history_bar", args, kwargs)
        return {}


def _session(day: dt.date, hour: int, minute: int, second: int = 8) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ET)


def _spy_on_the_owners(quotes) -> list[str]:
    """Wrap each SDK-owning method of ``quotes`` so that a call is noted, then made as before. The names noted are the methods reached."""
    reached: list[str] = []

    def noting(original, name):
        def noted(*args, **kwargs):
            reached.append(name)
            return original(*args, **kwargs)

        return noted

    for name in SDK_OWNERS:
        setattr(quotes, name, noting(getattr(quotes, name), name))
    return reached


def _a_tesla_day(tmp_path, monkeypatch, concurrency: int) -> tuple[_Sdk, list[str]]:
    """One real ``Application`` over a real ``WebullQuotes`` whose SDK is the fake above: two pre-market cycles, eight in-session cycles with
    one held ``long_term`` lot, one held-watch tick between cycles, and one entry read of the held contract (the callable ``Engine._entry_read``
    calls, over the real reader). The chain reads ``concurrency`` requests at a time."""
    import tbot.data.webull_chain as webull_chain
    from tbot.broker.base import Fill

    monkeypatch.setattr(webull_chain, "CHAIN_CONCURRENCY", concurrency)
    sdk = _Sdk()
    quotes = wq.WebullQuotes(app_key="k", app_secret="s")
    quotes._api = quotes._instrument_api = quotes._market_api = sdk
    reached = _spy_on_the_owners(quotes)
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false", "TBOT_WEBULL_BARS": "on",
                         "TBOT_WEBULL_CHAIN": "on"}, quotes_source=quotes)
    try:
        app.engine.reconciled = True
        app.engine.fetch_news = lambda now: []
        app.engine.long_term_lot = lambda pos: True        # the held lot below is a `long_term` lot for the held read
        day = dt.date(2026, 11, 24)
        for clock in (_session(day, 8, 5), _session(day, 8, 10)):
            app.run_once(clock)
        app.engine.portfolio.apply_fill(Fill(occ_symbol=HELD_OCC, quantity=1, price=5.0, fees=0.0, filled_at=_session(day, 9, 31),
                                             spread_at_fill=0.2, venue="simulator"))     # the venue this broker is
        for minute in range(1, 9):
            app.run_once(_session(day, 9, 30 + minute))
        assert app.held_watch is not None and app.engine.entry_reads is not None and app.engine.held_reads is not None, (
            "the application built no held watch, held reader or entry reader: the guard would prove nothing")
        app._watch_tick()
        app.engine.entry_reads([HELD_OCC])
    finally:
        app.close()
    return sdk, reached


def test_the_session_guard_listed_the_sdk_owners_by_hand():
    """``SDK_OWNERS`` is the set of ``WebullQuotes`` methods that hold an SDK call, read from the source: a method that gains one (a ninth site)
    or loses one changes the set, and the in-session guard below must be told."""
    tree = ast.parse(QUOTES.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "WebullQuotes")
    sdk = {"get_option_snapshot", "get_snapshot", "list_option_contracts", "get_batch_history_bar"}
    owners = sorted(f.name for f in cls.body if isinstance(f, ast.FunctionDef)
                    and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in sdk for c in ast.walk(f)))
    assert owners == sorted(SDK_OWNERS), owners


def test_a_symbol_other_than_tsla_was_requested_in_a_session(tmp_path, monkeypatch, offline_world):
    """A real ``Application`` over a real ``WebullQuotes`` whose SDK is a recording fake that answers as a working venue (a TSLA listing and
    print, option rows for every contract asked). It runs two days of calls: the chain read one request at a time (``snapshot``) and six at a
    time (``snapshot_attempt``). Each day is two pre-market cycles, eight in-session cycles with one held ``long_term`` lot, one held-watch
    tick and one entry read. **First it asserts that EACH of the eight SDK-owning methods of the reader was reached** (the listing, the stock
    print, both option-snapshot calls, the held request, the watch's stock print, the bar book and the watcher's door), **then that every symbol
    asked is TSLA or a TSLA option and every category is ``US_STOCK`` or ``US_OPTION``.**

    What it covers: every request the chain scan, the held read, the held watch, the entry read, the TSLA bar book and the watcher send.
    What it does not cover: a name built at run time that no cycle reaches (a request behind a branch these cycles do not take), the
    entry read called through a candidate (it is called as the engine calls it, with one contract), and the scripts (the constant scans do that,
    and they cannot see a computed name). On ``58cd44ec`` the market lane asked ``["SPY", "QQQ"]`` in ``US_ETF`` once a cycle after the tick."""
    for name in [n for n in __import__("os").environ if n.startswith("TBOT_") and n != "TBOT_CHAIN_RATE_DIR"]:
        monkeypatch.delenv(name)
    one_at_a_time_sdk, one_at_a_time = _a_tesla_day(tmp_path / "one", monkeypatch, 1)
    six_at_a_time_sdk, six_at_a_time = _a_tesla_day(tmp_path / "six", monkeypatch, 6)
    reached = set(one_at_a_time) | set(six_at_a_time)
    assert reached == set(SDK_OWNERS), (
        f"the guard did not reach {sorted(set(SDK_OWNERS) - reached)}: a request sent from there is invisible to it")
    asked = [(m, s, cat) for sdk in (one_at_a_time_sdk, six_at_a_time_sdk) for m, symbols, cat in sdk.calls for s in symbols]
    assert {m for m, _s, _c in asked} == {"get_option_snapshot", "get_snapshot", "list_option_contracts", "get_batch_history_bar"}, (
        "the guard did not see all four SDK calls")
    not_tsla = sorted({(m, s, cat) for m, s, cat in asked if not (s == "TSLA" or re.fullmatch(r"TSLA\d{6}[CP]\d{8}", s))})
    assert not_tsla == [], not_tsla
    assert {cat for _m, _s, cat in asked} <= {"US_STOCK", "US_OPTION"}, {cat for _m, _s, cat in asked}


# =====================================================================================  the code is gone
def test_the_market_lane_code_came_back():
    """The lane module, its methods on the venue reader, its field and step on the application and its pin in the configuration are gone,
    and a fresh interpreter that imports the bot loads no module with ``market_lane`` in its name."""
    assert not (SRC / "data" / "market_lane.py").exists(), "src/tbot/data/market_lane.py is back"
    assert importlib.util.find_spec("tbot.data.market_lane") is None
    for name in ("market_bars_fetch", "market_bars_breaker_reason", "_market_bars_breaker_open", "_market_bars_failed",
                 "_market_bars_answered"):
        assert not hasattr(wq.WebullQuotes, name), name
    for name in ("MARKET_BARS_SYMBOLS", "MARKET_BARS_CATEGORY", "MARKET_BARS_FAILURES", "MARKET_BARS_FAILURE_HOLD_S",
                 "MARKET_BARS_RATE_LIMIT_HOLD_S"):
        assert not hasattr(wq, name), name
    fields = {f.name for f in dataclasses.fields(app_mod.Application)}
    assert "market_lane" not in fields, "Application has a market_lane field"
    for name in ("_run_market_lane", "_build_market_lane", "MarketLane", "MarketLaneGate", "market_lane_allowed"):
        assert not hasattr(app_mod, name), name
    for name in ("MARKET_READING_PINNED", "MARKET_READING_ROLLBACK"):
        assert not hasattr(cfg, name), name
        assert name not in cfg.__all__, name
    run_once = textwrap.dedent(inspect.getsource(app_mod.Application.run_once))
    assert "market_lane" not in run_once and "market lane" not in run_once
    code = ("import sys, tbot.app, tbot.web.api, tbot.engine\n"
            "print(','.join(sorted(m for m in sys.modules if 'market_lane' in m)))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(ROOT),
                         env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin", "HOME": str(ROOT)}, timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "", f"a market lane module was loaded: {out.stdout.strip()}"


def _sdk_calls_by_owner() -> list[tuple[str, str]]:
    """``(method, name of the function that holds the call)`` for every SDK request site of ``webull_quotes.py``."""
    tree = ast.parse(QUOTES.read_text(encoding="utf-8"))
    out: list[tuple[str, str]] = []

    def visit(node: ast.AST, owner: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else owner
            if (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and child.func.attr in SDK_METHODS):
                out.append((child.func.attr, owner or "<module>"))
            visit(child, name)

    visit(tree, None)
    return out


def test_the_sdk_request_sites_were_not_eight():
    """``webull_quotes.py`` makes exactly eight SDK calls, held by the eight functions that were there before F16: the option snapshot (three
    sites), the listing, the stock print (two), and the bars (two). ``market_bars_fetch`` was the ninth."""
    sites = _sdk_calls_by_owner()
    assert len(sites) == 8, sites
    assert {owner for _m, owner in sites} == EIGHT_SDK_OWNERS, sorted({owner for _m, owner in sites} ^ EIGHT_SDK_OWNERS)


def test_the_bars_endpoint_was_asked_for_a_symbol_other_than_tsla():
    """``get_batch_history_bar`` is called only in ``stock_bars_fetch`` (the TSLA bar book) and ``shadow_bars_fetch`` (the TSLA-only watcher
    door): the endpoint has no third caller, so no request for another symbol can leave."""
    owners = sorted(owner for method, owner in _sdk_calls_by_owner() if method == "get_batch_history_bar")
    assert owners == ["shadow_bars_fetch", "stock_bars_fetch"], owners


# =====================================================================================  what stays, and does not move
@pytest.mark.skipif(not FIXTURES.exists(), reason="no registered-rule fixtures")
def test_the_eight_registered_rules_stopped_loading_after_the_removal():
    """A guard on what STAYS (it passes on ``58cd44ec`` too). Each of the eight registered rule files froze the twelve inert SPY/QQQ dials;
    ``FrozenConfig`` raises for a stored key that ``DEFAULTS`` lacks, and a stale rule is dropped from the nightly loop. So the twelve dials
    stay in ``DEFAULTS`` (G1 of the brief), and every file loads with the hash its name carries. **None of the eight holds the switch
    ``market_reading_enabled``** (they were registered on 19 Nov 2026, before the lane of 24 Nov): the switch stays for another reason, the purge
    guard of the shared settings row (``test_the_boot_purged_the_lane_row_without_his_yes``), and so that a freeze made now reads it."""
    from tbot.shadow_learning.rules import schema as sc
    from tbot.shadow_learning.rules.frozen import FrozenConfig

    assert set(DEFAULTS) >= TWELVE_DIALS, sorted(TWELVE_DIALS - set(DEFAULTS))
    files = sorted(FIXTURES.glob("*.json"))
    assert len(files) == 8, [f.name for f in files]
    for path in files:
        raw = sc.parse_rule_text(path.read_text(encoding="utf-8"))
        values = raw["frozen_config"]["values"]
        assert set(values) >= TWELVE_DIALS, f"{path.name}: the premise is wrong (it froze no SPY/QQQ dial)"
        assert KEY not in values, f"{path.name}: the premise is wrong (it holds the retired switch, which the docstring says none does)"
        FrozenConfig.from_record(raw["frozen_config"])
        rule = sc.validate_rule(raw, registered=True)
        assert isinstance(rule, sc.Rule), (path.name, getattr(rule, "reasons", rule))
        assert sc.rule_hash(raw) in path.name, path.name


def _freeze(rows: dict) -> dict:
    from tbot.shadow_learning.rules.frozen import resolve_config

    return dict(resolve_config({}, rows).merged)


def test_the_removal_moved_the_live_freeze():
    """The rule loop freezes the configuration the bot runs on. The live settings table holds the row ``market_reading_enabled`` = false
    (the coordinator's ``config_sync --set`` of the evening of 25 Nov 2026, run on his answer of 20:02:08 ET: his 20:02:51 ET message is the
    research-first rule, not a command to set a row); a cache without the row must freeze to the SAME values, or every seed's live hash moves with
    the removal. On ``58cd44ec`` the built-in default was true, so the two differed in this one key. Path A: the default is false."""
    with_row = _freeze({KEY: False})
    without_row = _freeze({})
    assert with_row == without_row, {k: (with_row.get(k), without_row.get(k)) for k in set(with_row) | set(without_row)
                                      if with_row.get(k) != without_row.get(k)}
    assert with_row[KEY] is False
    assert set(with_row) >= TWELVE_DIALS, "a dial left the freeze"


def test_the_retired_market_switch_was_true_by_default():
    """Path A keeps the key, at false. With the default left true and the rollback dict gone (gap G5), the shared false row (set by the coordinator on his answer) would be a drift
    row warned about at every settings refresh, and a bare ``config_sync --apply`` would delete it. With the default false the row equals
    the default: no warning, nothing to clear."""
    assert KEY in DEFAULTS, "the key left DEFAULTS: the first boot of the code would purge the shared row"
    assert DEFAULTS[KEY] is False
    from tbot.storage import config_sync

    config_sync._NAMED_ONCE.clear()
    assert KEY not in cfg.standing_rollback_rows(load_config(env={}), {KEY: False}), "a rollback clause for the removed lane came back"
    import logging as _logging

    records: list[_logging.LogRecord] = []

    class _Keep(_logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = _Keep(level=_logging.DEBUG)
    logger = _logging.getLogger("tbot.storage.config_sync")
    logger.addHandler(handler)
    old = logger.level
    logger.setLevel(_logging.DEBUG)
    try:
        merged = config_sync.apply_overlay(load_config(env={}), {KEY: False}, env={})
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)
    assert merged[KEY] is False
    said = [r.getMessage() for r in records if KEY in r.getMessage() and r.levelno >= logging.WARNING]
    assert said == [], said


def test_the_retired_market_switch_was_read():
    """Nothing reads the key: it exists so that the shared row survives. A subscript or a ``.get`` of the literal name anywhere in the bot or
    its scripts is a reader, ``config.py`` and ``config_table.py`` included (the first form of this guard skipped both files). On ``58cd44ec`` the
    lane's ``market_lane_allowed`` read it."""
    readers = []
    for path in _py(SRC, SCRIPTS):
        rel = _rel(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            name = None
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                name = node.slice.value
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in {"get", "pop", "setdefault"} and node.args
                  and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                name = node.args[0].value
            if name == KEY:
                readers.append(f"{rel}:{node.lineno}")
    assert not readers, "\n".join(readers)


#: The only places the literal name of the retired key may stand in the bot's code or its scripts: where it is declared (``DEFAULTS`` and
#: ``RETIRED_MARKET_KEYS`` in ``config.py``) and where the Switches page says it is retired (``_SWITCH_WHAT`` in ``web/api.py``).
KEY_SITES = {("src/tbot/config.py", "DEFAULTS"), ("src/tbot/config.py", "RETIRED_MARKET_KEYS"), ("src/tbot/web/api.py", "_SWITCH_WHAT")}


def _key_literals() -> list[tuple[str, str | None, int]]:
    """Every string constant equal to the key's name, as ``(file, the module-level name it sits under or None, line)``."""
    found = []
    for path in _py(SRC, SCRIPTS):
        rel = _rel(path)
        for stmt in ast.parse(path.read_text(encoding="utf-8")).body:
            owner = None
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                owner = stmt.targets[0].id
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                owner = stmt.target.id
            for node in ast.walk(stmt):
                if isinstance(node, (ast.Constant, ast.BinOp)) and _folded(node) == KEY:
                    found.append((rel, owner, node.lineno))
    return found


def test_the_retired_market_switch_was_named_where_it_may_not_be():
    """The key's literal name stands only where it is declared or described. A module that reads the key through a named constant
    (``_KEY = "market_reading_enabled"; config.get(_KEY)``) passes the subscript and ``.get`` scan above, so this one looks for the literal
    itself in every module of ``src/`` and ``scripts/``, ``config_table.py`` included, and a name folded from constants joined with ``+``
    (``"market_" + "reading_enabled"``) is seen too. **A stated limit:** a name built at run time (``"".join(...)``, a format, a lookup) is not
    a constant and is not seen; only a test that runs the code can catch it."""
    sites = _key_literals()
    assert {(rel, owner) for rel, owner, _line in sites} == KEY_SITES, sites
    stray = [f"{rel}:{line}" for rel, owner, line in sites if (rel, owner) not in KEY_SITES]
    assert not stray, "\n".join(stray)


def test_a_host_variable_reached_the_retired_market_switch():
    """A retired key has no ``TBOT_*`` name (the pattern of D12's ``RETIRED_MODEL_KEYS``): a host variable set for a lane that is gone must
    not pin a settings row, write a WARNING at every read or reach a rule's freeze."""
    name = f"TBOT_{KEY.upper()}"
    assert name not in ENV_OVERRIDES
    assert KEY not in set(ENV_OVERRIDES.values())
    assert load_config(env={name: "true"})[KEY] is False
    assert load_config(env={name: "true"}) == load_config(env={})
    assert not cfg.env_set_keys({name: "true"}) & {KEY}


class _PurgeSpy:
    """A mirror whose cursor holds the shared settings table's keys and records the keys ``purge_excluded`` deletes: it reads every stored
    key (``SELECT key``), and deletes the NEVER_SHARED ones and every stored key that ``DEFAULTS`` lacks (``DELETE ... ANY``)."""

    enabled = True

    def __init__(self, stored: list[str]) -> None:
        self.deleted: list[str] = []
        spy = self
        keys = list(stored)

        class _Cur:
            rowcount = 0
            last = ""

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=None):
                self.last = sql
                if sql.startswith("DELETE"):
                    spy.deleted = list(params[0])

            def fetchall(self):
                return [(k,) for k in keys] if self.last.startswith("SELECT") else []

        from types import SimpleNamespace

        self._conn = SimpleNamespace(cursor=_Cur)

    def connect(self):
        return True


def test_the_boot_purged_the_lane_row_without_his_yes():
    """A guard on what STAYS (it passes on ``58cd44ec`` too): the first boot of the new code that reaches the shared database calls
    ``purge_excluded``, which deletes every ``bot_config`` row whose key is not in ``DEFAULTS`` (G2 of the brief). Path A keeps the key, so
    his shared row ``market_reading_enabled`` = false survives, and so do the twelve dial rows."""
    from tbot.storage.config_table import ConfigTable

    spy = _PurgeSpy([KEY, *sorted(TWELVE_DIALS), "max_cost_per_contract", "a_key_no_build_ever_had"])
    ConfigTable(mirror=spy).purge_excluded(DEFAULTS)
    assert "a_key_no_build_ever_had" in spy.deleted, "the spy never saw the stored keys: this test proves nothing"
    assert KEY not in spy.deleted, sorted(spy.deleted)
    assert not TWELVE_DIALS & set(spy.deleted), sorted(TWELVE_DIALS & set(spy.deleted))


def test_a_pin_for_the_retired_switch_came_back_under_another_name():
    """The retired key has no prod pin, whatever the pin dictionary is called: a prod profile leaves the key as it was given (the name test
    ``test_the_market_lane_code_came_back`` sees ``MARKET_READING_PINNED`` and not a pin under another name). A key that prod does pin
    (``long_term_enabled``) is clamped in the same call, so the call proves it ran."""
    for env, profile in (({}, "paper"), ({"TBOT_PROFILE": "prod"}, "prod")):
        base = load_config(env=env)
        assert base["profile"] == profile, base["profile"]
        out = cfg.enforce_profile({**base, KEY: True, "long_term_enabled": True}, env)
        assert out[KEY] is True, f"a {profile} profile pinned the retired switch"
        assert out["long_term_enabled"] is (profile == "paper"), "the profile clamp did not run, so the check above proves nothing"


def test_a_retired_switch_offered_a_line_that_does_nothing():
    """A retired key has no ``TBOT_*`` name (``ENV_OVERRIDES`` leaves it out), so a Switches row that offers ``TBOT_<KEY>=true`` offers a line that
    changes nothing. The row of every retired key, the model layer's (``RETIRED_MODEL_KEYS``) and the market lane's (``RETIRED_MARKET_KEYS``),
    names no ``TBOT_`` variable in its env, its change line or anywhere else. Every other config row still names a line that exists."""
    import datetime as dt

    from tbot.web.api import DashboardState, _switches_payload

    body = _switches_payload(DashboardState(config=load_config({})), dt.datetime(2026, 11, 26, 12, 0, tzinfo=dt.UTC))
    by_name = {r["name"]: r for r in body["rows"]}
    booleans = {k for k, v in DEFAULTS.items() if isinstance(v, bool)}
    retired = (cfg.RETIRED_MODEL_KEYS | cfg.RETIRED_MARKET_KEYS) & booleans
    assert KEY in retired and "llm_enabled" in retired and "run_now_trigger_enabled" in retired, sorted(retired)
    for key in sorted(retired):
        row = by_name[key]
        assert "TBOT_" not in json.dumps(row), (key, row)
        assert row["env"] == "" and "retired" in row["change_line"], (key, row)
        assert row["what"].startswith("Retired."), (key, row["what"])
    for row in body["rows"]:
        if row["kind"] == "config" and row["name"] not in retired and row["mirror_of"] is None:
            assert row["env"] in ENV_OVERRIDES, f"{row['name']} offers {row['env']}, which no environment reader holds"


def test_the_switches_page_said_a_prod_pin_the_config_no_longer_holds():
    """The Switches page draws one row per boolean ``DEFAULTS`` key. The text of the retired switch says it is retired and claims no prod pin:
    on ``58cd44ec`` it said "A prod profile always sets this switch to OFF" and described a lane that records SPY and QQQ."""
    from tbot.web import api as api_mod
    from tests.test_p21_page_api_texts import _pins, _prod_claim_errors

    text = api_mod._SWITCH_WHAT[KEY]
    assert text.startswith("Retired."), text
    assert "always sets this switch" not in text and "SPY" not in text and "QQQ" not in text, text
    assert "Nothing reads this switch" in text, text
    # P1 (26 Nov 2026), note N-text of the verifier of S1: the decision was made on 25 Nov 2026, but the code went live on Thu 26 Nov 2026 at
    # 14:31 ET. The text said "was removed on 25 Nov 2026", which a reader takes for the day the code left the bot.
    assert "the decision was made on 25 Nov 2026" in text and "went live on Thu 26 Nov 2026 at 14:31 ET" in text, text
    assert "removed on 25 Nov 2026" not in text, text
    assert _prod_claim_errors({KEY: text}, _pins()) == []
    assert KEY not in _pins(), "a *_PINNED dict still names the retired switch"


# =====================================================================================  the cycle and the rehearsal
def test_a_cycle_still_ran_a_market_lane_step(monkeypatch):
    """A cycle's timed steps hold no ``market_lane`` (the step entered ``with self._step("market_lane")`` even with no lane built, so it
    showed in ``last_cycle_steps`` and could be named in a ``cycle_late:`` line), and the watcher's step, which stays, still does."""
    from tests.test_cycle_tail_budget import Rig

    rig = Rig(monkeypatch, tick_s=10.0)
    rig.cycle()
    names = [step[0] for step in rig.app.last_cycle_steps]
    assert "watcher" in names, names
    assert "market_lane" not in names, names


def test_the_half_day_rehearsal_still_read_the_market_lane():
    """The rehearsal's reader R6 imported ``tbot.data.market_lane`` for its window. The script has 13 readers and imports nothing of the
    lane, and no test of the rehearsal names it."""
    path = SCRIPTS / "rehearse_half_day.py"
    spec = importlib.util.spec_from_file_location("rehearse_half_day_without_a_lane", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec.loader.exec_module(module)
        ids = [r.id for r in module.readers()]
    finally:
        sys.path.remove(str(SCRIPTS))
        sys.modules.pop(spec.name, None)
    assert "R6" not in ids, ids
    assert len(ids) == 13, ids
    tree = ast.parse(path.read_text(encoding="utf-8"))
    named = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("market_lane"):
            named.append(node.module)
        if isinstance(node, ast.ImportFrom) and node.module == "tbot.data" and any(a.name == "market_lane" for a in node.names):
            named.append("tbot.data.market_lane")
        if isinstance(node, ast.Import):
            named += [a.name for a in node.names if a.name.endswith("market_lane")]
    assert named == [], named
    for rel in ("tests/test_rehearse_half_day_script.py", "tests/test_half_day_application_steps.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "tbot.data.market_lane" not in text and "lane_spy" not in text and '"R6"' not in text, rel


def test_the_lane_files_came_back_in_the_tests():
    """The four test files of the lane are deleted with it (their own mutants lived in ``market_lane.py``)."""
    for name in ("test_market_lane.py", "test_market_lane_fix_round.py", "test_market_lane_wiring.py", "test_market_bars_fetch.py"):
        assert not (ROOT / "tests" / name).exists(), name


def test_the_removed_names_list_named_a_file_or_a_test_that_is_still_there():
    """CLAUDE.md is append-only: its older entries still name the lane's module and tests (the F16 entry lists them), and the meta tests that
    check every cited name against the tree read ``tests/fixtures/removed_with_the_market_lane.json`` through ``tests/_model_layer_removed.py``
    so that a removal made on purpose does not fail them. A name on that list that is still on the tree would hide a rename or a restore from
    those tests: every file on it is gone, and no test on it is defined anywhere."""
    data = json.loads((ROOT / "tests" / "fixtures" / "removed_with_the_market_lane.json").read_text())
    assert data["base"] == "58cd44ec" and len(data["files"]) == 7 and len(data["tests"]) >= 150, (data["base"], len(data["files"]), len(data["tests"]))
    still_there = [f for f in data["files"] if (ROOT / f).exists()]
    assert not still_there, still_there
    defined: set[str] = set()
    for path in (ROOT / "tests").rglob("*.py"):
        defined |= set(re.findall(r"def (test_[A-Za-z0-9_]+)\(", path.read_text(encoding="utf-8")))
    alive = sorted(set(data["tests"]) & defined)
    assert not alive, alive
    from tests._model_layer_removed import removed_path, removed_test

    assert removed_path("src/tbot/data/market_lane.py") and removed_path("src/tbot/llm/jev_inputs.py")
    assert removed_test(data["tests"][0]) and not removed_test("test_a_name_nobody_removed")


def test_the_hand_run_etf_probe_came_back():
    """The hand-run probe of 5 Oct 2026 asked Webull for SPY, QQQ and VIXY in ``US_ETF`` when a person ran it. He answered "Delete it" (26 Nov
    2026, 11:40:00 ET), so the script and its test are gone, and nothing in ``tests/`` or ``scripts/`` names the script (an importer of its test, a
    path, a comment): the constant scans above no longer have a hole for it, and they fail with the file back. The recorded 5 Oct ETF answer
    stays as test data (the watcher's pre-market parser test reads it)."""
    assert not (ROOT / PROBE).exists(), "scripts/probe_webull_premarket.py is back"
    assert not (ROOT / PROBE_TEST).exists(), "tests/test_probe_webull_premarket.py is back"
    here = {pathlib.Path(__file__).resolve(), (ROOT / "tests" / "test_remove_spy_qqq_claude_md_entry.py").resolve()}
    naming = [_rel(p) for p in _py(ROOT / "tests", SCRIPTS, SRC) if p.resolve() not in here and "probe_webull_premarket" in p.read_text(encoding="utf-8")]
    assert not naming, naming
    assert (ROOT / "tests" / "fixtures" / "webull_etf_bars_pre_rth_recorded_2026-10-05.json").exists()


def test_the_order_scan_helpers_were_left_in_a_deleted_test():
    """``order_capability_findings`` and ``tbot_closure`` (the scan that holds a module to "no order path in its import closure") lived in the
    probe's test and two other test files imported them from there. They live in ``tests/_order_scan_support.py`` now, the importers read them
    there, and the scan still works: it passes a real watcher module and finds a module that reaches the broker."""
    support = ROOT / "tests" / "_order_scan_support.py"
    assert support.exists(), "the helpers have no home"
    for rel in ("tests/test_kronos_order_boundary.py", "tests/test_macd_rsi_watch_logic.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "from test_probe_webull_premarket" not in text, rel
        assert "tests._order_scan_support" in text, rel
    from tests._order_scan_support import order_capability_findings, tbot_closure

    root = ROOT / "src"
    assert order_capability_findings(root / "tbot" / "data" / "watch_bars.py", root) == []
    assert "tbot.data.watch_bars" in tbot_closure(root / "tbot" / "shadow_learning" / "research" / "macd_rsi_watcher.py", root)
    assert order_capability_findings(root / "tbot" / "app.py", root), "the scan passed the application, which reaches the broker"
