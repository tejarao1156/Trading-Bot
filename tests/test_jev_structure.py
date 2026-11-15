"""The Jev view's shape, held by test and not by memory (LLM-JEV).

Structural tests in the pattern of ``tests/test_model_layer_import_boundary.py``:
they fail the build rather than asking anyone to remember. Each is named after the
mistake it prevents and was proven red with the defect reinstated (see the
handoff report).
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import pathlib
import re
import sqlite3
import subprocess
import sys

import pytest
import respx
from _jev_support import add_cluster, build_rig, decision_answers, et, make_ledger
from _llm_gate_support import DECISION_URL, decision_reply_body

from tbot.learning.reading_prior import tradeable_field_names
from tbot.llm import jev_inputs
from tbot.llm.jev_inputs import Ledger, Unreadable, read_drive_log

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
LLM = SRC / "llm"
NEW_LLM = ("jev_view", "shadow_views", "jev_store", "jev_grade", "jev_inputs", "jev_board",
           "shadow")
NEW_FILES = [LLM / f"{name}.py" for name in NEW_LLM] + [SRC / "risk" / "jev_hook.py"]
SCRIPT = ROOT / "scripts" / "llm_shadow.py"


def _imports(path: pathlib.Path) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


def _runtime_imports(path: pathlib.Path) -> set[str]:
    """Imports that run (not those under ``if TYPE_CHECKING``)."""
    tree = ast.parse(path.read_text())
    skipped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and ast.unparse(node.test) in ("TYPE_CHECKING",
                                                                   "typing.TYPE_CHECKING"):
            skipped |= {id(n) for n in ast.walk(node)}
    out: set[str] = set()
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


# --------------------------------------------- writer, reader, restart, called
def test_a_jev_module_named_no_writer_reader_or_restart_behaviour():
    """CLAUDE.md: name the writer and its cycle, the reader and where it is visible,
    and what happens across a restart. In the module's own docstring, so the next
    edit sees it."""
    missing = []
    for path in NEW_FILES:
        doc = ast.get_docstring(ast.parse(path.read_text())) or ""
        for label in ("WRITER", "READER", "RESTART"):
            if not re.search(rf"^{label}\b", doc, re.M):
                missing.append(f"{path.name}: no {label} line")
    assert not missing, missing


def test_a_jev_function_was_built_tested_and_never_called():
    """Every public function, class and method the new modules define is referenced
    from somewhere that is not a test and not its own definition. The one deliberate
    exception is the raise stub, whose whole point is that nothing calls it."""
    sources = {p: ast.parse(p.read_text()) for p in [*SRC.rglob("*.py"), SCRIPT]}
    referenced: dict[str, set[str]] = {}
    for path, tree in sources.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                referenced.setdefault(node.id, set()).add(str(path))
            elif isinstance(node, ast.Attribute):
                referenced.setdefault(node.attr, set()).add(str(path))
            elif isinstance(node, ast.alias):
                referenced.setdefault(node.name.split(".")[-1], set()).add(str(path))
    never = []
    for path in NEW_FILES:
        tree = sources[path]
        defined: list[tuple[str, int]] = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and not node.name.startswith("_"):
                defined.append((node.name, node.lineno))
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, ast.FunctionDef) and not sub.name.startswith("_"):
                        defined.append((f"{node.name}.{sub.name}", sub.lineno))
        for qual, line in defined:
            name = qual.split(".")[-1]
            if qual == "jev_raise":
                continue
            users = {u for u in referenced.get(name, set()) if u != str(path)}
            # a method called through its own class counts when the file itself calls it
            internal = len([n for n in ast.walk(tree)
                            if (isinstance(n, ast.Attribute) and n.attr == name)
                            or (isinstance(n, ast.Name) and n.id == name)])
            if not users and internal == 0:
                never.append(f"{path.name}:{line} {qual}")
    assert not never, f"built and never called: {never}"


def test_the_sidecar_entry_point_reaches_every_stage():
    """Traced from ``main`` by name: serve -> run_pass -> each stage -> the store, the
    gate's client, the grader and the board."""
    tree = ast.parse((LLM / "shadow.py").read_text())
    methods = {n.name: n for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "Shadow"
               for n in c.body if isinstance(n, ast.FunctionDef)}
    calls_in = {name: {ast.unparse(n.func).split(".")[-1] for n in ast.walk(fn)
                       if isinstance(n, ast.Call)} for name, fn in methods.items()}
    assert "run_pass" in calls_in["serve"]
    for stage in ("_gate_state", "_write_plan", "_asks", "_grade", "_write_board"):
        assert stage in calls_in["run_pass"], f"run_pass never calls {stage}"
    for ask in ("_ask_preopen", "_ask_session_news", "_ask_drive"):
        assert ask in calls_in["_asks"], f"_asks never calls {ask}"
    assert "send" in calls_in["_send"] and "begin" in calls_in["_send"]
    assert {"grade", "write_grade"} <= calls_in["_grade"]
    assert "write_board" in calls_in["_write_board"]
    script = ast.parse(SCRIPT.read_text())
    main_calls = {ast.unparse(n.func).split(".")[-1] for fn in script.body
                  if isinstance(fn, ast.FunctionDef) and fn.name == "main"
                  for n in ast.walk(fn) if isinstance(n, ast.Call)}
    assert {"build_shadow", "start", "run_pass", "serve", "close", "read_report"} <= main_calls


# --------------------------------------------------------------- the boundary
def test_the_shadow_sidecar_pulled_the_trading_engine_into_its_process():
    """A CHILD interpreter imports every new model-layer module and the config the
    script reads; the loaded ``tbot`` modules must be inside an explicit allow-list."""
    code = (
        f"import sys, json; sys.path.insert(0, {str(SRC.parent)!r});"
        "import tbot.llm.shadow, tbot.llm.shadow_views, tbot.llm.jev_view, tbot.llm.jev_store,"
        "tbot.llm.jev_grade, tbot.llm.jev_inputs, tbot.llm.jev_board, tbot.config;"
        "print(json.dumps(sorted(m for m in sys.modules if m == 'tbot' or m.startswith('tbot.'))))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         timeout=120)
    loaded = set(json.loads(out.stdout.strip().splitlines()[-1]))
    allowed_prefixes = ("tbot.llm", "tbot.agents", "tbot.compute.timeto", "tbot.market_calendar",
                        "tbot.config")
    offenders = sorted(m for m in loaded
                       if m not in ("tbot", "tbot.compute")
                       and not any(m == p or m.startswith(p + ".") for p in allowed_prefixes))
    assert not offenders, f"the sidecar loaded trading modules: {offenders}"
    for forbidden in ("tbot.engine", "tbot.app", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.storage", "tbot.shadow_learning.storage",
                      "tbot.paper_trading.storage",
                      "tbot.learning", "tbot.shadow_learning.learning", "tbot.paper_trading.learning", "tbot.web",
                      "tbot.paper_trading.web"):
        assert not any(m == forbidden or m.startswith(forbidden + ".") for m in loaded), forbidden


def test_a_trading_module_imported_the_shadow_sidecar():
    """Backwards: only the sidecar's own script, the model layer and the one reader
    (the hook, which cannot import the model layer at all) touch these modules."""
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        if LLM in path.parents:
            continue
        for module in _imports(path):
            if module.startswith(("tbot.llm.jev_", "tbot.llm.shadow")):
                offenders.append(f"{path.relative_to(SRC)} imports {module}")
    assert not offenders, offenders
    hook = _imports(SRC / "risk" / "jev_hook.py")
    assert not {m for m in hook if m.startswith(("tbot.llm", "tbot.agents"))}
    rules_imports = _imports(SRC / "risk" / "rules.py")
    assert "tbot.risk" in rules_imports or any(m.startswith("tbot.risk") for m in rules_imports)
    assert not {m for m in rules_imports if m.startswith(("tbot.llm", "tbot.agents"))}


def test_the_shadow_sidecar_opened_its_own_socket():
    """The only way out is ``DecisionClient`` through the gate: no module of the
    view imports an HTTP or socket library at runtime."""
    banned = {"httpx", "requests", "urllib", "urllib.request", "urllib3", "socket",
              "http.client", "aiohttp", "websockets", "ssl"}
    offenders = []
    for path in [*NEW_FILES, SCRIPT]:
        runtime = _runtime_imports(path)
        for module in runtime:
            if module in banned or module.split(".")[0] in {"httpx", "requests", "urllib3"}:
                offenders.append(f"{path.name} imports {module}")
    assert not offenders, offenders
    source = (LLM / "shadow.py").read_text()
    assert source.count("DecisionClient(") == 1 and "OpenRouterClient" not in source
    assert "httpx." not in source.replace("httpx.Client | None", "")


def test_the_shadow_sidecar_opened_the_trading_ledger_writable(tmp_path):
    """Every connect is a ``mode=ro`` URI built with ``as_uri``; only ``query_only`` is
    set; and a write through the snapshot connection is refused by the database."""
    tree = ast.parse((LLM / "jev_inputs.py").read_text())
    connects = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                and ast.unparse(n.func) == "sqlite3.connect"]
    assert len(connects) == 1
    source = (LLM / "jev_inputs.py").read_text()
    assert "as_uri()" in source and '"?mode=ro"' in source
    assert any(kw.arg == "uri" and ast.unparse(kw.value) == "True" for kw in connects[0].keywords)
    pragmas = re.findall(r"PRAGMA\s+([a-z_]+)\s*[=(]", source, re.I)
    assert set(pragmas) <= {"query_only", "table_info"}, pragmas
    for forbidden in ("INSERT", "UPDATE ", "DELETE", "CREATE ", "DROP ", "ALTER ",
                      "executescript", "executemany", "commit()"):
        assert forbidden not in source, f"{forbidden} in jev_inputs.py"
    ledger = make_ledger(tmp_path)
    with Ledger(ledger).snapshot() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO news_cluster (cluster_id, first_seen, recorded_at)"
                     " VALUES ('x', '2026-10-05', '2026-10-05')")
    before = sqlite3.connect(ledger).execute("SELECT COUNT(*) FROM news_cluster").fetchone()[0]
    assert before == 0


def test_the_sidecar_ledger_read_waited_more_than_two_hundred_milliseconds():
    assert jev_inputs.CONNECT_TIMEOUT_S == 0.2
    tree = ast.parse((LLM / "jev_inputs.py").read_text())
    (connect,) = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                  and ast.unparse(n.func) == "sqlite3.connect"]
    timeout = next(kw for kw in connect.keywords if kw.arg == "timeout")
    assert ast.unparse(timeout.value) == "CONNECT_TIMEOUT_S"


def test_the_sidecar_held_a_read_transaction_open_on_the_trading_ledger(tmp_path, monkeypatch):
    """Every ledger connection the sidecar opens is closed before the call that opened
    it returns, so none is open at the moment of any send; and the file can be written
    by its owner the instant a pass returns."""
    import types

    opened: list = []

    class Tracked:
        def __init__(self, conn):
            self._conn, self.closed = conn, False
            opened.append(self)

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def close(self):
            self.closed = True
            self._conn.close()

    shim = types.SimpleNamespace(
        connect=lambda *a, **k: Tracked(sqlite3.connect(*a, **k)), Error=sqlite3.Error,
        Connection=sqlite3.Connection)
    monkeypatch.setattr(jev_inputs, "sqlite3", shim)
    seen_during_send: list[int] = []

    def reply(request):
        import httpx

        seen_during_send.append(sum(1 for c in opened if not c.closed))
        return httpx.Response(200, json=decision_reply_body(answers=decision_answers("yes")))

    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(DECISION_URL).mock(side_effect=reply)
        rig = build_rig(tmp_path, monkeypatch)
        when = et(20, 0, day=dt.date(2026, 10, 4))
        for n in range(3):
            add_cluster(rig.ledger_path, f"c{n}", confidence=0.8, recorded_at=when,
                        members=[("sec_edgar", f"Tesla files form number {n}", "sec.gov", when)])
        rig.shadow.run_pass()
    assert route.call_count == 3
    assert opened, "the sidecar read the ledger through the tracked door"
    assert seen_during_send == [0, 0, 0], "a ledger connection was open during a send"
    assert all(c.closed for c in opened), "a ledger connection was never closed"
    writer = sqlite3.connect(rig.ledger_path, timeout=0.2)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("ROLLBACK")
    finally:
        writer.close()


def test_a_model_view_was_a_number_a_trading_path_could_read():
    """No field of any type a model's answer travels in names a price, size, limit or
    contract; and the claimed numbers are named only where the earlier test lets."""
    from tbot.llm.jev_view import HeadlineIn, TapeIn
    from tbot.llm.shadow_views import JevAnswer, Outcome
    from tbot.risk.jev_hook import Decision, Entry

    for cls in (JevAnswer, Outcome, HeadlineIn, TapeIn, Entry, Decision):
        assert tradeable_field_names(cls) == (), cls.__name__
    for cls in (JevAnswer, Entry):
        assert {f.name for f in dataclasses.fields(cls)} <= {
            "word", "confidence", "subject", "phase", "kind", "asked_at"}
    hook = (SRC / "risk" / "jev_hook.py").read_text()
    assert "claimed_" not in hook and "DecisionAnswer" not in hook


def test_the_jev_tables_had_no_writer_and_no_reader():
    schema = (LLM / "jev_store.py").read_text()
    tables = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", schema)
    assert set(tables) == {"jev_view", "jev_story_member"}
    shadow = (LLM / "shadow.py").read_text()
    for table in tables:
        assert re.search(rf"INSERT (?:OR IGNORE )?INTO {table}\b", schema), f"{table}: no writer"
        assert re.search(rf"FROM {table}\b|JOIN {table}\b", schema), f"{table}: no reader"
    assert "record_unasked" in shadow and "story_key_for" in shadow


def test_a_view_table_reached_the_trading_ledger_or_its_mirror():
    schema = (SRC / "storage" / "schema.sql").read_text()
    from tbot.storage.postgres import LEDGER_TABLES

    for table in ("jev_view", "jev_story_member"):
        assert table not in schema and table not in LEDGER_TABLES


# ---------------------------------------------------------- parity with the bot
def test_the_sidecar_read_a_chain_source_the_bot_does_not_write():
    from tbot.data.webull_chain import SOURCE_NAME

    assert jev_inputs.CHAIN_SOURCE == SOURCE_NAME
    app = (SRC / "app.py").read_text()
    assert f'/ "{jev_inputs.DRIVE_LOG_FILENAME}"' in app, \
        "the drive log's file name drifted from the bot's"


def test_the_egress_list_named_a_social_post_or_a_source_the_bot_does_not_have():
    from tbot.data.news import SOCIAL_SOURCES, SOURCE_RELIABILITY

    listed = set(jev_inputs.FAIL_CLOSED_SOURCES)
    assert listed <= set(SOURCE_RELIABILITY), sorted(listed - set(SOURCE_RELIABILITY))
    assert not listed & set(SOCIAL_SOURCES)


def test_the_drive_log_reader_disagreed_with_the_log_the_bot_writes(tmp_path):
    from tbot.shadow_learning.compute.opening_drive import OpeningDriveLog

    day = dt.date(2026, 10, 5)
    log = OpeningDriveLog(path=tmp_path / "opening_drive.json")
    assert read_drive_log(log.path, day).fires == 0
    for n, minute in enumerate((46, 20), start=1):
        log.record(day, occ_symbol="TSLA261016C00440000", direction="up", move=0.004,
                   at=et(9 if n == 1 else 10, minute))
    state = read_drive_log(log.path, day)
    assert state.readable and state.fires == log.fires_on(day) == 2
    assert state.next_ordinal == 3
    assert state.last_fire_at == et(10, 20)
    assert read_drive_log(log.path, day + dt.timedelta(days=1)).fires == 0
    log.path.write_text("{ not json")
    damaged = read_drive_log(log.path, day)
    assert not damaged.readable and "UNREADABLE" in damaged.reason


def test_a_renamed_ledger_column_switched_the_sidecar_off_by_version_instead_of_by_column(
        tmp_path):
    """The column is what is checked, not the schema version: a renamed column is
    Unreadable with its name; an unrelated missing table is not a version gate."""
    ledger = tmp_path / "t.sqlite3"
    conn = sqlite3.connect(ledger)
    conn.executescript(
        "CREATE TABLE news_cluster (cluster_id TEXT, first_seen TEXT, score REAL,"
        " recorded_at TEXT);"
        "CREATE TABLE news_cluster_member (cluster_id TEXT, news_id TEXT);"
        "CREATE TABLE news_item (news_id TEXT, source TEXT, origin_domain TEXT, title TEXT,"
        " published_ts TEXT, recorded_at TEXT, title_hash TEXT);")
    conn.commit()
    conn.close()
    now = et(8, 0)
    result = Ledger(ledger).clusters(as_of=now, since=now - dt.timedelta(hours=20),
                                     min_confidence=0.0)
    assert isinstance(result, Unreadable)
    assert result.reason == "LEDGER_COLUMN_MISSING news_cluster.confidence"
    missing = Ledger(tmp_path / "nope.sqlite3").clusters(
        as_of=now, since=now - dt.timedelta(hours=20), min_confidence=0.0)
    assert isinstance(missing, Unreadable) and missing.reason.startswith("LEDGER_UNREADABLE")


def test_a_cluster_member_published_after_the_decision_was_read(tmp_path):
    """Point in time: members recorded or published after ``as_of`` are not carried."""
    ledger = make_ledger(tmp_path)
    t0 = et(7, 0)
    add_cluster(ledger, "c1", confidence=0.7, recorded_at=t0, members=[
        ("sec_edgar", "Tesla files a filing early", "sec.gov", t0),
        ("sec_edgar", "Tesla files a filing late", "sec.gov", et(9, 0))])
    got = Ledger(ledger).clusters(as_of=et(8, 0), since=et(6, 0), min_confidence=0.0)
    assert not isinstance(got, Unreadable)
    (cluster,) = got
    assert [m.title for m in cluster.members] == ["Tesla files a filing early"]
    again = Ledger(ledger).clusters(as_of=et(8, 0), since=et(7, 30), min_confidence=0.0)
    assert again == [], "a cluster recorded before the window is not in it"


def test_the_tape_was_built_from_a_stale_reading_and_a_missing_point_was_filled():
    from tbot.llm.jev_grade import SpotPoint
    from tbot.llm.jev_inputs import MIN_TAPE_POINTS, tape_for, witness_ok

    session_open = et(9, 30)

    def pts(*minutes, base=400.0, age=5, measured=True):
        return [SpotPoint(et(9, 30) + dt.timedelta(minutes=m), base * (1 + 0.0002 * m), age,
                          measured) for m in minutes]

    now = et(9, 50)
    tape = tape_for(pts(0, 10, 15, 20), now, session_open)
    assert tape is not None
    assert tape.path_bp == (0, 20, 30, 40), "the point at offset 2 is omitted, never filled"
    assert tape.minutes_since_open == 20

    # nothing at the latest offset, or a latest reading older than five minutes
    assert tape_for(pts(0, 10, 14), now, session_open) is None
    assert witness_ok(pts(0, 10, 14), now) is False
    assert witness_ok(pts(0, 10, 15), now) is True, "five minutes old is the limit, inclusive"
    # too few points
    assert MIN_TAPE_POINTS == 3
    assert tape_for(pts(18, 20), now, session_open) is None
    # a reading whose age was assumed, or over a minute, is not a point
    assert tape_for(pts(0, 10, 15, 20, measured=False), now, session_open) is None
    assert tape_for(pts(0, 10, 15, 20, age=75), now, session_open) is None
    # nothing before the open is part of the drive's tape
    early = [SpotPoint(et(9, 0), 395.0, 5, True), *pts(10, 15, 20)]
    assert tape_for(early, now, session_open).path_bp[0] == 0
    assert len(tape_for(early, now, session_open).path_bp) == 3
