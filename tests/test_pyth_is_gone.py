"""P1 (26 Nov 2026): the Pyth standby price source is gone, so the bot asks nobody for a TSLA price it cannot read.

His words (Thu 26 Nov 2026, Eastern time, copied from the session transcript): 12:59:43 ET, "remove it. add to the build plan do detailed
research and make sure 100% sure and you find all gaps and remove it"; typed 12:59:55 ET, "i wnat everything to be removed". The brief is
``docs/audit/research/remove-pyth-2026-11-26.md`` (local only, ``docs/audit/`` is git-ignored).

What was there: ``tbot.data.spot`` held a Pyth Hermes client, a parser, a key reader and six constants (about 320 lines). ``tbot.app.build`` put the
client into the spot rotation unless ``TBOT_STANDBY_PYTH`` said no, and the Switches page listed that variable. Pyth has answered HTTP 403 to every
price request since 28 Sep 2026 01:14 ET (59 days), so no Pyth price has voted since. The dead source still cost about 240 requests and 700 log
lines a day, one request at each start, and up to a few seconds of the loop on a bad cycle.

What these guards pin, each named after the mistake it catches:

* a cycle, with a Pyth key in the environment, sends a request to ``hermes.pyth.network``, or builds a client for it, or closes one at exit;
* a boot or a cycle writes a line about Pyth, with a key set or not, and a retired lane (the SPY and QQQ lane of S1) writes a "market lane" line;
* the Webull chain loses its real-time bound for the stock print because it borrowed the Pyth constant (30 s): the number stays, under its own
  name, and the label moves at 30.0 s and at 30.001 s exactly as before;
* a host that still sets ``TBOT_STANDBY_PYTH`` is not told it does nothing (one WARNING, the way ``TBOT_STANDBY_CBOE`` is told);
* the Switches page offers a line for a source that is gone;
* a module of ``src`` or ``scripts`` still names the host, the client, the parser, a Pyth constant or the credential;
* the live rotation changes what it says, or a source that never answers votes differently from no source (the controlled replay parses the lines);
* the eight registered rules stop loading because ``spot_poll_min_interval_s`` left ``DEFAULTS`` (all eight froze it);
* the hand-run measurement script still builds a Pyth client when run, or reports a Pyth gap;
* the suite stops blanking ``PYTH`` and ``PYTH_API_KEY`` once the literal name is no longer in ``src``.

Every guard was run against ``b1c52a8e`` (the live head before the removal); the ones that pin what STAYS (the stock-print label, the spot lines,
the registered rules, the dead-source differential) pass there on purpose and say so in their docstring.
"""
from __future__ import annotations

import ast
import contextlib
import datetime as dt
import importlib.util
import json
import logging
import os
import pathlib
import re

import httpx
import pytest
import respx

import tbot.app as app_mod
from tbot.app import build
from tbot.config import DEFAULTS, ENV_OVERRIDES

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "tbot"
SCRIPTS = ROOT / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "registered_rules_25_nov"
REMOVED_LIST = ROOT / "tests" / "fixtures" / "removed_with_pyth.json"
PYTH_HOST = "hermes.pyth.network"
SWITCH = "TBOT_STANDBY_PYTH"
KEY = "spot_poll_min_interval_s"
PYTHON_WORD = re.compile(r"pyth(?!on)", re.IGNORECASE)
"""The word Pyth, never the word Python."""
FORBIDDEN_NAMES = frozenset({
    "pyth_source", "pyth_key", "PythSpotClient", "PythQuote", "parse_pyth", "MAX_PYTH_CONF", "MAX_PYTH_STAMP_AGE_S",
    "PYTH_BREAKER_FAILURES", "PYTH_BREAKER_COOLDOWN_S", "PYTH_FEEDS_URL", "PYTH_HERMES_URL", "PYTH_SYMBOL", "PYTH_TSLA_FEED_ID",
    "_build_pyth_client", "_m5_pyth_gap_usd", "PYTH_GAP_MAX_PAIR_SKEW_S", "_pyth_underlying", "PYTH_KEY"})
ALLOWED_IDENTIFIERS = {("src/tbot/app.py", SWITCH)}
"""The one identifier that may still carry the word: the constant that names the variable in the "set but IGNORED" line (P1)."""


def _env(data_dir, **extra) -> dict[str, str]:
    return {"TBOT_DATA_DIR": str(data_dir), "TBOT_DRY_RUN": "true", **extra}


class _Keep(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _listening():
    """Every record any ``tbot.*`` logger writes while the block runs, at every level. The listener sits on the ``tbot`` logger and not on the
    root: ``build`` calls ``logging.basicConfig(force=True)``, which removes every root handler and would drop this one."""
    keep = _Keep()
    logger = logging.getLogger("tbot")
    old = logger.level
    logger.addHandler(keep)
    logger.setLevel(logging.DEBUG)
    try:
        yield keep.records
    finally:
        logger.removeHandler(keep)
        logger.setLevel(old)


def _messages(records) -> list[str]:
    return [r.getMessage() for r in records]


def _py(*roots: pathlib.Path):
    for root in roots:
        yield from sorted(root.rglob("*.py"))


def _rel(path: pathlib.Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _a_few_cycles(app, count: int = 5, *, start: dt.datetime = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)) -> None:
    """``count`` cycles, a minute apart, in session. The rotation's own gap is 120 s, so a live Pyth client is asked at the first, the third and the
    fifth."""
    for k in range(count):
        app.run_once(start + dt.timedelta(minutes=k))


# =====================================================================================  no request, no client, no line
@pytest.mark.usefixtures("offline_world")
def test_the_bot_asked_pyth_for_a_price_it_could_not_read(tmp_path, monkeypatch):
    """A Pyth key stands in the environment (it does on the live host), five cycles run, and the one route for ``hermes.pyth.network`` is
    counted. On ``b1c52a8e`` the rotation held the client and asked the feed lookup and then the price (HTTP 403 every time, since 28 Sep 2026),
    and opened its breaker after the third failure. After P1 no request leaves for that host, whatever the key."""
    monkeypatch.setenv("PYTH", "fake-pyth-key")
    monkeypatch.setenv("PYTH_API_KEY", "fake-pyth-api-key")
    with respx.mock(assert_all_called=False) as router:
        pyth = router.route(host=PYTH_HOST).mock(return_value=httpx.Response(403))
        router.route().mock(return_value=httpx.Response(502))
        app = build(_env(tmp_path))
        try:
            _a_few_cycles(app)
        finally:
            app.close()
    assert pyth.call_count == 0, [str(call.request.url) for call in pyth.calls]


@pytest.mark.parametrize("name", ["PYTH", "PYTH_API_KEY"])
def test_a_pyth_key_in_the_environment_still_built_a_price_client(tmp_path, monkeypatch, name):
    """With a key set under either name the rotation holds no source and nothing is closed at exit for one. The rotation itself stays (the
    stockanalysis quote is noted into it each cycle), so ``spot_rotation`` is not ``None``."""
    monkeypatch.setenv(name, "fake-pyth-key")
    app = build(_env(tmp_path))
    try:
        assert app.spot_rotation is not None
        assert app.spot_rotation.sources == [], app.spot_rotation.sources
        owners = [type(getattr(closer, "__self__", None)).__name__ for closer in app._closers]
        assert not [o for o in owners if PYTHON_WORD.search(o)], owners
    finally:
        app.close()


@pytest.mark.usefixtures("offline_world")
@pytest.mark.parametrize("key_set", [True, False])
def test_a_pyth_line_was_written_at_boot_or_in_a_cycle(tmp_path, monkeypatch, key_set):
    """A normal boot and five cycles write no line about Pyth, from any ``tbot`` logger, at any level, with a key set or not. On ``b1c52a8e`` a
    key gave "pyth feed lookup returned 403", "pyth returned 403" and "pyth breaker open for 300s", and no key gave "no Pyth key configured" at
    every boot (about 700 lines a day in all). The word Python is not Pyth."""
    if key_set:
        monkeypatch.setenv("PYTH", "fake-pyth-key")
    with respx.mock(assert_all_called=False) as router:
        router.route(host=PYTH_HOST).mock(return_value=httpx.Response(403))
        router.route().mock(return_value=httpx.Response(502))
        with _listening() as records:
            app = build(_env(tmp_path))
            try:
                _a_few_cycles(app)
            finally:
                app.close()
    said = [m for m in _messages(records) if PYTHON_WORD.search(m) or "hermes" in m.lower()]
    assert said == [], said


@pytest.mark.usefixtures("offline_world")
def test_a_market_lane_line_was_written_at_boot_or_in_a_cycle(tmp_path):
    """S1's surviving mutant M11: a boot test that fails if a ``market lane`` line is written. The lane was removed on 26 Nov 2026 (14:31 ET); a
    boot with the retired switch set to true in the environment, the Webull bar book on and five cycles write no line that names it, from any
    ``tbot`` logger. A guard on what STAYS (it passes on ``b1c52a8e``): it exists so that a line put back in the boot code fails the build."""
    with _listening() as records:
        app = build(_env(tmp_path, TBOT_MARKET_READING_ENABLED="true", TBOT_WEBULL_BARS="on"))
        try:
            _a_few_cycles(app)
        finally:
            app.close()
    said = [m for m in _messages(records) if "market lane" in m.lower() or "market_lane" in m.lower()]
    assert said == [], said


# =====================================================================================  the number the chain borrowed
def test_the_webull_stock_print_lost_its_real_time_bound_with_the_pyth_constant():
    """``webull_chain`` labelled the stock print real-time when it was at most ``MAX_PYTH_STAMP_AGE_S`` (30 s) old, imported from ``spot``. The number
    moves into the chain's own module under its own name, and the module imports nothing from ``tbot.data.spot``. On ``b1c52a8e`` the name did not
    exist and the import stood."""
    import tbot.data.webull_chain as wc

    assert wc.MAX_STOCK_PRINT_REALTIME_AGE_S == 30.0
    tree = ast.parse((SRC / "data" / "webull_chain.py").read_text(encoding="utf-8"))
    imports = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("tbot.data.spot")]
    assert imports == [], [n.lineno for n in imports]


@pytest.mark.parametrize("age_s,expected", [(5.0, True), (30.0, True), (30.001, False), (120.0, False), (None, None)])
def test_the_stock_print_real_time_label_moved_when_the_constant_did(tmp_path, age_s, expected):
    """A guard on what STAYS (it passes on ``b1c52a8e``): ``underlying_realtime`` is True for a stamped print at most 30.0 s old, False past it
    (30.001 s is past), and None when the vendor sent no stamp. That label sets ``correction_available``, so it decides whether a held mark may be
    corrected toward the book's own print."""
    from tbot.data.webull_quotes import StockPrint
    from tests.test_webull_chain_builder import NOW, FakeReader, _builder, _paired_book, _stock

    clock = {"t": NOW}
    rows, answers = _paired_book(clock)
    stock = (StockPrint(price=100.0, bid=99.9, ask=100.1, quote_time=None) if age_s is None else _stock(clock, age_s=age_s))
    snap = _builder(FakeReader(listing_pages=[rows], answers=answers, stock=stock), tmp_path).fetch(NOW)
    assert snap is not None
    assert snap.underlying_realtime is expected


# =====================================================================================  a leftover switch, a page row
@pytest.mark.parametrize("value", ["0", "1", "true", "off"])
def test_a_host_that_still_sets_tbot_standby_pyth_was_not_told(tmp_path, value):
    """The variable is read nowhere now, and a switch that used to matter and quietly stopped working is believed to still work. The boot writes
    ONE WARNING that says the variable is set but IGNORED and that the source was removed, for every value, and builds no source (the
    ``TBOT_STANDBY_CBOE`` precedent). On ``b1c52a8e`` the value 0 gave a different sentence (the N14 line) and the others gave nothing."""
    with _listening() as records:
        app = build(_env(tmp_path, **{SWITCH: value}))
        try:
            assert app.spot_rotation.sources == []
        finally:
            app.close()
    told = [r for r in records if f"{SWITCH} is set but IGNORED" in r.getMessage()]
    assert len(told) == 1, _messages(records)
    assert told[0].levelno == logging.WARNING
    assert "removed" in told[0].getMessage() and "Pyth" in told[0].getMessage(), told[0].getMessage()
    others = [m for m in _messages(records) if SWITCH in m and f"{SWITCH} is set but IGNORED" not in m]
    assert others == [], others


@pytest.mark.parametrize("env", [{}, {SWITCH: ""}])
def test_a_host_that_never_set_tbot_standby_pyth_was_told_it_was_ignored(tmp_path, env):
    """Nothing is set, or the variable is empty: no line at all about it (the CBOE precedent reads ``not in (None, "")``)."""
    with _listening() as records:
        app = build(_env(tmp_path, **env))
        app.close()
    assert [m for m in _messages(records) if SWITCH in m] == [], _messages(records)


def test_the_switches_page_offered_a_line_for_a_source_that_no_longer_exists(tmp_path, monkeypatch):
    """The Switches page listed ``TBOT_STANDBY_PYTH`` (ON, change line ``TBOT_STANDBY_PYTH=0``) for a source that is gone, and its reader went
    through ``app._standby_on``. The row is gone, the typed table names no Pyth, and the stockanalysis row stays ON."""
    from tbot.config import load_config
    from tbot.web import api as api_mod
    from tbot.web.api import DashboardState

    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)
    assert SWITCH not in [env for env, *_ in api_mod._ENV_SWITCHES]
    body = api_mod._switches_payload(DashboardState(config={**load_config({}), "data_dir": str(tmp_path)}),
                                     dt.datetime(2026, 11, 26, 18, 0, tzinfo=dt.UTC))
    envs = {r["env"]: r for r in body["rows"] if r["kind"] == "environment"}
    assert SWITCH not in envs and "standby_pyth" not in {r["name"] for r in body["rows"]}, sorted(envs)
    assert envs["TBOT_STANDBY_STOCKANALYSIS"]["state"] == "ON"
    assert not [r for r in body["rows"] if PYTHON_WORD.search(json.dumps(r))], "a Switches row still names Pyth"


# =====================================================================================  the code is gone
def _code_strings(path: pathlib.Path) -> list[tuple[int, str]]:
    """Every string constant of ``path`` that is part of the code, and every string folded from constants joined with ``+``; a docstring (a bare
    string statement) is history, not a request."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}

    def folded(node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = folded(node.left), folded(node.right)
            return left + right if left is not None and right is not None else None
        return None

    return [(n.lineno, v) for n in ast.walk(tree)
            if isinstance(n, (ast.Constant, ast.BinOp)) and id(n) not in docs and (v := folded(n)) is not None]


def _identifiers(path: pathlib.Path) -> list[tuple[int, str]]:
    """Every name the code binds or reads: variables, attributes, definitions, parameters, keyword names and imported names."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[int, str]] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            found.append((n.lineno, n.id))
        elif isinstance(n, ast.Attribute):
            found.append((n.lineno, n.attr))
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.append((n.lineno, n.name))
        elif isinstance(n, ast.arg):
            found.append((n.lineno, n.arg))
        elif isinstance(n, ast.keyword) and n.arg:
            found.append((getattr(n, "lineno", 0), n.arg))
        elif isinstance(n, ast.alias):
            found.append((getattr(n, "lineno", 0), (n.asname or n.name).split(".")[-1]))
    return found


def test_a_module_still_asks_pyth_or_reads_its_key():
    """No module of ``src/tbot`` or ``scripts`` names the host (a string constant containing ``pyth.network``, folded constants too), a string constant
    equal to ``PYTH`` or ``PYTH_API_KEY`` or to the source name ``pyth``, or an identifier that carries the word (a client, a parser, a constant, a
    helper of the measurement script), except the one constant of the "set but IGNORED" line. The scan sees a constant and a name; a name built at
    run time (``"".join(...)``, ``chr``, a format) is not seen here. The first guard of this file sees the requests a cycle sends. The old-log parser of
    the controlled replay lives in the root ``research`` package, which this scan does not cover: it reads history."""
    found: list[str] = []
    for path in _py(SRC, SCRIPTS):
        rel = _rel(path)
        for line, value in _code_strings(path):
            if "pyth.network" in value.lower() or value in ("PYTH", "PYTH_API_KEY") or value.strip().lower() == "pyth":
                found.append(f"{rel}:{line}: string {value!r}")
        for line, name in _identifiers(path):
            if (name in FORBIDDEN_NAMES or PYTHON_WORD.search(name)) and (rel, name) not in ALLOWED_IDENTIFIERS:
                found.append(f"{rel}:{line}: name {name}")
    assert not found, "\n".join(sorted(set(found)))


def test_the_pyth_tests_came_back():
    """The two test files of the client and its stamp rule are deleted with the client (36 tests). ``tests/test_standby_price_sources.py`` no
    longer names a Pyth test."""
    for rel in ("tests/test_pyth_spot.py", "tests/test_pyth_stamp_out_of_range.py"):
        assert not (ROOT / rel).exists(), f"{rel} is back"
    text = (ROOT / "tests" / "test_standby_price_sources.py").read_text(encoding="utf-8")
    assert "pyth_source" not in text and "def test_pyth" not in text


def test_the_removed_names_list_for_pyth_named_a_file_or_a_test_that_is_still_there():
    """CLAUDE.md is append-only and the meta tests that check cited names against the tree read the lists of removed names through
    ``tests/_model_layer_removed.py``. P1's list is ``tests/fixtures/removed_with_pyth.json``: every file on it is gone, and no test on it is
    defined anywhere (a name that is still there would hide a restore from those tests); the helper reads it beside the model layer's and the market
    lane's lists."""
    data = json.loads(REMOVED_LIST.read_text(encoding="utf-8"))
    assert data["base"] == "b1c52a8e" and len(data["tests"]) >= 36, (data["base"], len(data["tests"]))
    assert data["files"] == ["tests/test_pyth_spot.py", "tests/test_pyth_stamp_out_of_range.py"], data["files"]
    assert [f for f in data["files"] if (ROOT / f).exists()] == []
    defined: set[str] = set()
    for path in (ROOT / "tests").rglob("*.py"):
        defined |= set(re.findall(r"def (test_[A-Za-z0-9_]+)\(", path.read_text(encoding="utf-8")))
    assert sorted(set(data["tests"]) & defined) == []
    from tests._model_layer_removed import removed_path, removed_test

    assert removed_path("tests/test_pyth_spot.py") and removed_test(data["tests"][0]) and not removed_test("test_a_name_nobody_removed")


# =====================================================================================  what the rotation says and decides
def test_the_spot_line_changed_shape_when_pyth_went():
    """A guard on what STAYS (it passes on ``b1c52a8e``): the rotation writes the same sentences the controlled replay parses, with no Pyth in
    them: "no live spot from any source" when nobody is fresh, and "stockanalysis $X (uncorroborated, one source)" for the one reading the bot
    holds."""
    from tbot.data.spot import RotatingSpot

    at = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
    rotation = RotatingSpot(min_interval_s=120.0)
    assert rotation.poll(at) is None
    assert rotation.describe(at) == "no live spot from any source"
    rotation.note("stockanalysis", 372.30, at)
    assert rotation.describe(at) == "stockanalysis $372.30 (uncorroborated, one source)"


def test_a_source_that_never_answers_voted_differently_from_no_source():
    """A guard on what STAYS (it passes on ``b1c52a8e``), and the premise of P1: the old rotation held a Pyth client that answered 403 (the
    callable returns ``None``); the new one holds nothing. Over a session of cycles with the same stockanalysis readings noted into both, every
    reading, the consensus, the disagreement, the gap against the book's print, the line the log writes and the refusal sentence the mark
    correction reads are the same."""
    from tbot.compute.freshmark import refusal_reason
    from tbot.data.spot import RotatingSpot

    dead, none = RotatingSpot(sources=[("pyth", lambda: None)], min_interval_s=120.0), RotatingSpot(min_interval_s=120.0)
    start = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
    for k in range(40):
        at = start + dt.timedelta(minutes=k)
        for rotation in (dead, none):
            rotation.poll(at)
            if k % 7 != 3:                       # a minute with no quote, now and then
                rotation.note("stockanalysis", 372.0 + 0.05 * k, at)
        book = 372.0 + 0.04 * k
        for method in ("consensus", "disagreement", "describe"):
            assert getattr(dead, method)(at) == getattr(none, method)(at), (k, method)
        assert dead.fresh(at) == none.fresh(at)
        assert dead.gap_against(book, at) == none.gap_against(book, at)
        kwargs = dict(book_spot=book, live_spot=book, live_spot_age_s=2.0, now=at, book_age_s=20.0)
        assert refusal_reason(spot_disagreement=dead.gap_against(book, at), **kwargs) == refusal_reason(
            spot_disagreement=none.gap_against(book, at), **kwargs), k


# =====================================================================================  what stays, and does not move
def test_the_registered_rules_lost_spot_poll_min_interval_s():
    """A guard on what STAYS (it passes on ``b1c52a8e``). All eight registered rule files froze ``spot_poll_min_interval_s``; ``FrozenConfig``
    raises for a stored key that ``DEFAULTS`` lacks, and a stale rule is dropped from the nightly loop. So the key stays in ``DEFAULTS`` at 120.0
    with its ``TBOT_*`` name (nothing is polled now: the key is kept because eight registered rules froze it), and every file loads with the hash
    its name carries."""
    from tbot.shadow_learning.rules import schema as sc
    from tbot.shadow_learning.rules.frozen import FrozenConfig

    assert DEFAULTS[KEY] == 120.0 and ENV_OVERRIDES["TBOT_SPOT_POLL_MIN_INTERVAL_S"] == KEY
    files = sorted(FIXTURES.glob("*.json"))
    assert len(files) == 8, [f.name for f in files]
    for path in files:
        raw = sc.parse_rule_text(path.read_text(encoding="utf-8"))
        assert KEY in raw["frozen_config"]["values"], f"{path.name}: the premise is wrong (it froze no {KEY})"
        FrozenConfig.from_record(raw["frozen_config"])
        rule = sc.validate_rule(raw, registered=True)
        assert isinstance(rule, sc.Rule), (path.name, getattr(rule, "reasons", rule))
        assert sc.rule_hash(raw) in path.name, path.name


def test_the_spot_poll_comment_still_said_pyth_is_the_only_keyed_source():
    """The comment on ``spot_poll_min_interval_s`` in ``config.py`` described a quota for a source that is gone ("with Pyth the only keyed source").
    It says that nothing is polled now and that the key stays because eight registered rules froze it."""
    text = (SRC / "config.py").read_text(encoding="utf-8")
    at = text.index(f'"{KEY}": 120.0')
    block = text[text.rindex('"news_stage_deadline_s"', 0, at):at]
    assert "the only keyed" not in block and "bandwidth is limited" not in block, block
    assert "eight registered rules" in block and "froze" in block, block


# =====================================================================================  the tools that named Pyth
def test_the_measure_script_still_asked_pyth(tmp_path, monkeypatch):
    """``scripts/measure_webull_chain.py`` built a real Pyth client (``_build_pyth_client`` imported ``pyth_source``) and sent Pyth requests when a
    person ran it, and its report held a gap to Pyth (``m5_pyth_*``). M5 keeps the stock print's own age and the gap to the dashboard's consensus
    reading; the Pyth gap, its client, its pairing bound and its keys are gone, and the consensus note no longer says it is "not Pyth"."""
    spec = importlib.util.spec_from_file_location("measure_webull_chain_for_p1", SCRIPTS / "measure_webull_chain.py")
    mwc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mwc)
    names = [n for n in dir(mwc) if PYTHON_WORD.search(n)]
    assert names == [], names

    class _Snap:
        spot = underlying_last = 400.0
        underlying_last_ts = dt.datetime(2026, 9, 24, 14, 0, 0, tzinfo=dt.UTC)
        quotes = ()
        data_age_s = 0.0

    class _Builder:
        def __init__(self, reader, data_dir):
            pass

        def fetch(self, now):
            return _Snap()

        @property
        def last_cycle_stats(self):
            return {"hot_asked": 0, "hot_answered": 0, "warm_asked": 0, "warm_answered": 0, "listing_size": 1, "hot_symbols": frozenset()}

    def _no_dashboard(*args, **kwargs):
        raise OSError("no dashboard in this test")

    monkeypatch.setattr(mwc, "_build_reader", lambda: (object(), None))
    monkeypatch.setattr(mwc, "WebullChainBuilder", _Builder)
    monkeypatch.setattr("urllib.request.urlopen", _no_dashboard)
    report = mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path)
    assert [k for k in report if PYTHON_WORD.search(k)] == [], [k for k in report if PYTHON_WORD.search(k)]
    assert "m5_stock_age_s" in report and "m5_consensus_gap_usd_median" in report and "m5_consensus_gap_n" in report
    assert "m5_consensus_gap_is_not_pyth" not in report and "m5_consensus_gap_note" in report, sorted(report)


def test_the_suite_lost_the_pyth_credential_blanking():
    """``tests/conftest.py`` blanks every credential-shaped name found in ``src/tbot``, and ``KNOWN_UNSHAPED_CREDENTIAL_ALIASES`` holds the ones the
    scan cannot find. ``PYTH_API_KEY`` was found only because ``spot.py`` held the literal; with the client gone the literal is gone, so it joins the
    list beside ``PYTH``. Nothing reads either name now, so this is fail-safe only: the operator's ``.env`` still holds a key."""
    from tests.conftest import (
        KNOWN_UNSHAPED_CREDENTIAL_ALIASES,
        credential_shaped_env_names_read_under,
    )

    assert "PYTH" in KNOWN_UNSHAPED_CREDENTIAL_ALIASES and "PYTH_API_KEY" in KNOWN_UNSHAPED_CREDENTIAL_ALIASES
    assert "PYTH_API_KEY" not in credential_shaped_env_names_read_under(SRC), "the literal is still in src: the removal is not finished"
    assert os.environ.get("PYTH") == "" and os.environ.get("PYTH_API_KEY") == ""


def test_the_runbook_still_described_a_live_pyth_switch():
    """``docs/RUNBOOK-enable-webull-data.md`` told the operator that ``TBOT_STANDBY_PYTH=0`` removes Pyth's vote. A dated line says the source was
    removed on 26 Nov 2026 and the variable is ignored."""
    text = (ROOT / "docs" / "RUNBOOK-enable-webull-data.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| `TBOT_STANDBY_PYTH`"))
    assert "Read nowhere" in row and "removed on 26 Nov 2026" in row and "IGNORED" in row, row
    assert "0` removes Pyth's independent spot vote entirely" not in text, "the runbook still describes the switch as live"
    section = text[text.index("## 4. The remaining standby switches"):]
    assert re.search(r"26 Nov 2026 \(P1\).{0,80}Pyth spot source was removed", section, re.S), (
        "section 4 of the runbook has no dated line that says the Pyth source was removed")
    assert "IGNORED" in section


def test_the_app_still_read_the_pyth_switch_outside_the_ignored_line():
    """The only use of the name ``TBOT_STANDBY_PYTH`` in ``app.py`` is the "set but IGNORED" line: no ``_standby_on`` call reads it and no
    branch builds a source from it. ``_standby_on`` stays for ``TBOT_STANDBY_STOCKANALYSIS``."""
    tree = ast.parse((SRC / "app.py").read_text(encoding="utf-8"))
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "TBOT_STANDBY_PYTH" and isinstance(n.ctx, ast.Load)]
    assert 1 <= len(uses) <= 2, [n.lineno for n in uses]
    standby = [c for c in ast.walk(tree) if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "_standby_on"]
    assert standby and not [c for c in standby if any(isinstance(a, ast.Name) and a.id == "TBOT_STANDBY_PYTH" for a in c.args)]
    assert callable(app_mod._standby_on)
