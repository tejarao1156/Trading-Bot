"""``scripts/rehearse_open.py``: the open rehearsal, promoted out of a git-ignored scratch folder.

Design: ``docs/audit/research/monday-rehearsal.md`` section 6 (REHEARSE-FINAL) and Appendix A. The tool
replays the real ``Engine.tick`` over recorded mornings in DRY RUN and diffs the first orders against an
earlier tagged run, so a change that lands after the rehearsal is caught before the open. It was a set of
files that resolved their inputs next to themselves, wrote beside themselves, wiped a folder by glob and
treated an absent input as an empty morning.

Every test is named after the mistake it guards and was mutation proven. The engine itself is not run here
(it needs a ledger copy and a recorded option book, 180 MB); the one test that does run it,
``test_the_final_commit_reproduces_the_rehearsed_first_orders``, skips unless a fixtures folder holding them
is named in ``TBOT_REHEARSAL_FIXTURES`` (or sits at the default ``~/.trading-bot/rehearsal``).
"""
from __future__ import annotations

import ast
import copy
import hashlib
import importlib.util
import json
import logging
import os
import pathlib
import sqlite3
import subprocess
import sys
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "rehearse_open.py"
PKG = ROOT / "scripts" / "rehearsal"
MODULES = [SCRIPT, PKG / "__init__.py", PKG / "rehearse_data.py", PKG / "rehearse_config.py"]
DATA_AND_CONFIG = [PKG / "rehearse_data.py", PKG / "rehearse_config.py"]


@pytest.fixture(scope="module")
def ro():
    spec = importlib.util.spec_from_file_location("rehearse_open_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module           # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def _tree(path: pathlib.Path) -> ast.AST:
    return ast.parse(path.read_text(), filename=str(path))


# =========================================================================== places no order
def _imported_modules(tree) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def test_the_rehearsal_could_import_a_module_that_places_an_order():
    """AST, over all four files and anywhere in them (a lazy import inside a function counts): no Webull
    adapter, no SDK, no venue registry, no .env loader, no network library. The one broker module the
    tool may import is the simulator."""
    forbidden = ("tbot.broker.webull", "tbot.broker.registry", "webull", "dotenv", "requests", "httpx",
                 "urllib.request", "http.client", "socket", "aiohttp")
    for path in MODULES:
        mods = _imported_modules(_tree(path))
        for name in mods:
            for bad in forbidden:
                assert name != bad and not name.startswith(bad + "."), f"{path.name} imports {name}"
        brokers = {m for m in mods if m.startswith("tbot.broker")}
        assert brokers <= {"tbot.broker", "tbot.broker.simulator", "tbot.broker.simulator.SimulatedBroker"}, brokers


def test_the_rehearsal_engine_was_built_to_submit():
    """The engine is constructed with ``dry_run=True`` (engine.py stops before ``broker.submit``) and a
    ``SimulatedBroker``, and no file anywhere sets ``dry_run`` to anything but True, names a broker class
    other than the simulator, or calls a method that places, cancels, amends or previews an order."""
    engines = []
    for path in MODULES:
        tree = _tree(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name == "Engine":
                    engines.append(node)
                if name.endswith("Broker") or name.endswith("Client"):
                    assert name == "SimulatedBroker", f"{path.name} builds {name}"
            if isinstance(node, ast.keyword) and node.arg == "dry_run":
                assert isinstance(node.value, ast.Constant) and node.value.value is True, (
                    f"{path.name}: dry_run is not the literal True")
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"submit", "place_order", "cancel", "cancel_order", "amend",
                                         "preview", "replace_order", "place", "TradeClient"}, (
                    f"{path.name} reaches {node.attr}")
            if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for leaf in ast.walk(target):              # tuple targets too: ``a, engine.dry_run = ...``
                        named = (leaf.id if isinstance(leaf, ast.Name) else
                                 leaf.attr if isinstance(leaf, ast.Attribute) else None)
                        # ``engine.dry_run = False`` AFTER construction turns the keyword above into decoration
                        assert named != "dry_run", f"{path.name}:{node.lineno} assigns dry_run"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {
                    "setattr", "delattr", "vars", "exec", "eval"}:
                assert not (node.args and any(isinstance(a, ast.Constant) and a.value == "dry_run"
                                              for a in node.args)), f"{path.name} rewrites dry_run by name"
                assert node.func.id not in {"exec", "eval"}, f"{path.name} calls {node.func.id}"
    assert len(engines) == 1, "exactly one engine is built"
    keywords = {k.arg: k.value for k in engines[0].keywords}
    assert isinstance(keywords["dry_run"], ast.Constant) and keywords["dry_run"].value is True
    broker = keywords["broker"]
    assert isinstance(broker, ast.Call) and broker.func.id == "SimulatedBroker"


def test_the_rehearsal_read_the_environment_or_a_dotenv_file():
    """No ``os.environ``, no ``getenv``, no ``.env`` path anywhere: the config is composed from the settings
    cache and the plist's three NON-SENSITIVE variables, named in code."""
    for path in MODULES:
        tree = _tree(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"environ", "getenv"}, f"{path.name} reads the environment"
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not node.value.endswith(".env") and node.value != ".env", f"{path.name} names a .env file"


def test_the_plist_variables_grew_a_credential(ro):
    from rehearsal import rehearse_config as rc

    assert set(rc.PLIST_ENV) == {"TBOT_ALLOW_WEBULL", "TBOT_DATA_DIR", "TBOT_DRY_RUN"}


def test_the_rehearsal_tool_is_called_by_the_bot_or_leaves_an_effect_at_import(ro):
    """Nothing under src/ imports or names the tool (the bot does not depend on it), and importing it
    attaches no handler to the root logger and creates no file (the original did both at import)."""
    for path in (ROOT / "src").rglob("*.py"):
        text = path.read_text()
        assert "rehearse_open" not in text and "scripts.rehearsal" not in text, path
    before_handlers = list(logging.getLogger().handlers)
    spec = importlib.util.spec_from_file_location("rehearse_open_import_effects", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    cwd_before = sorted(os.listdir("."))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    assert list(logging.getLogger().handlers) == before_handlers
    assert sorted(os.listdir(".")) == cwd_before


# =========================================================================== portability
@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_a_rehearsal_file_named_one_machines_home_directory(path):
    text = path.read_text()
    assert "/Users/" not in text and "/home/" not in text and "tejarao" not in text.lower()
    assert "HERE" not in [n.id for n in ast.walk(_tree(path)) if isinstance(n, ast.Name)], (
        "inputs resolved next to the script are gone: they come from --fixtures")


def test_the_rehearsal_wrote_into_the_repository_or_the_live_data_dir(ro, tmp_path):
    """Outputs go to --out (default <fixtures>/out), never into the repository checkout and never into the
    live data directory (except its own ``rehearsal`` folder, the default fixtures home)."""
    data = tmp_path / "data"
    (data / "rehearsal").mkdir(parents=True)
    ok = ro.check_out_dir(tmp_path / "elsewhere" / "out", data_dir=data)
    assert ok == (tmp_path / "elsewhere" / "out").resolve()
    ro.check_out_dir(data / "rehearsal" / "out", data_dir=data)
    for bad in (ROOT / "docs" / "scratch", ROOT, data / "parquet", data, data / "tbot.sqlite3"):
        with pytest.raises(ValueError):
            ro.check_out_dir(bad, data_dir=data)


@pytest.mark.parametrize("command", ["cycle", "grid"])
def test_the_command_line_wrote_into_the_repository_or_the_live_data_dir(ro, tmp_path, command, capsys):
    """The guard above is only worth something if the command line CALLS it. Through ``parse_args`` (and
    through ``main``, which writes nothing before it), a ``--out`` inside the checkout or inside the data
    directory is a usage error; so is the default ``<fixtures>/out`` when the fixtures sit in the checkout."""
    data = tmp_path / "data"
    (data / "rehearsal").mkdir(parents=True)
    base = [command, "2026-10-01", "--data-dir", str(data), "--fixtures", str(tmp_path / "fx")]
    for bad in (ROOT / "docs" / "scratch", ROOT, data, data / "parquet"):
        with pytest.raises(SystemExit) as exc:
            ro.parse_args([*base, "--out", str(bad)])
        assert exc.value.code == 2
        err = capsys.readouterr().err
        assert "results never go there" in err or "live data directory" in err, err
    with pytest.raises(SystemExit) as exc:                                    # the default out, fixtures in the repo
        ro.parse_args([command, "2026-10-01", "--data-dir", str(data), "--fixtures", str(ROOT / "docs" / "fx")])
    assert exc.value.code == 2
    capsys.readouterr()
    with pytest.raises(SystemExit) as exc:                                    # and the real entry point
        ro.main([*base, "--out", str(ROOT / "docs" / "scratch-never-written")])
    assert exc.value.code == 2
    assert not (ROOT / "docs" / "scratch-never-written").exists()
    ok = ro.parse_args([*base, "--out", str(tmp_path / "elsewhere")])
    assert ok.out == (tmp_path / "elsewhere").resolve()
    ok = ro.parse_args([*base, "--out", str(data / "rehearsal" / "out")])    # the data dir's own rehearsal folder is allowed
    assert ok.out == (data / "rehearsal" / "out").resolve()


def test_the_default_fixtures_and_out_folders(ro):
    """``ns.out`` is returned resolved (``check_out_dir``) and ``ns.fixtures`` is not, so the two are
    compared by resolved path. On macOS ``/tmp`` is a link to ``/private/tmp``: with HOME under
    ``/tmp`` the old comparison of ``ns.out`` with ``ns.fixtures / "out"`` failed on the spelling of
    the same folder (row 55, 20 Nov 2026; the suite's one test-environment failure)."""
    ns = ro.parse_args(["cycle", "2026-10-01"])
    assert ns.fixtures == pathlib.Path.home() / ".trading-bot" / "rehearsal"
    assert ns.out == (ns.fixtures / "out").resolve()
    ns = ro.parse_args(["cycle", "2026-10-01", "--fixtures", "/x/fx"])
    assert ns.out == pathlib.Path("/x/fx/out").resolve()


def test_the_default_out_folder_was_compared_unresolved_under_a_linked_home(ro, tmp_path, monkeypatch):
    """The failing environment itself: a HOME that is spelled through a symbolic link."""
    real = tmp_path / "real_home"
    real.mkdir()
    linked = tmp_path / "linked_home"
    linked.symlink_to(real, target_is_directory=True)
    monkeypatch.setenv("HOME", str(linked))

    ns = ro.parse_args(["cycle", "2026-10-01"])

    assert ns.out == (ns.fixtures / "out").resolve()
    assert ns.out == (real / ".trading-bot" / "rehearsal" / "out").resolve()


# =========================================================================== the command line
def test_an_overridden_run_could_be_mistaken_for_the_baseline(ro, capsys):
    """``--set`` changes the configuration, so its output must carry a tag: without one the file is named
    like the baseline the compare reads."""
    with pytest.raises(SystemExit) as exc:
        ro.parse_args(["cycle", "2026-09-29", "--set", "opening_drive_budget_share=0.5"])
    assert exc.value.code == 2
    assert "--tag" in capsys.readouterr().err
    ns = ro.parse_args(["cycle", "2026-09-29", "--set", "opening_drive_budget_share=0.5", "--tag", "oldcfg"])
    assert ns.overrides == {"opening_drive_budget_share": 0.5}


@pytest.mark.parametrize("bad,why", [
    ("opening_drive_budget_share=not-json-at-all", "the value is not JSON"),     # a REAL key: reaches the JSON branch
    ("opening_drive_budget_share={0.5", "the value is not JSON"),
    ("novalue", "is not KEY=VALUE"),
    ("=3", "is not KEY=VALUE"),
    ("no_such_configuration_key=1", "not a configuration key"),
])
def test_a_malformed_override_was_a_traceback(ro, bad, why, capsys):
    """Each malformed ``--set`` is a usage error (exit 2) that says which check refused it. The old case
    ``k=not-json-at-all`` never reached the JSON parse: ``k`` is not a configuration key, so the unknown-key
    check refused it first and the JSON branch had no test."""
    with pytest.raises(SystemExit) as exc:
        ro.parse_args(["cycle", "2026-09-29", "--tag", "t", "--set", bad])
    assert exc.value.code == 2
    assert why in capsys.readouterr().err


@pytest.mark.parametrize("tag", ["../x", "a/b", "a\\b", "..", "x..y", "/abs", " ", "a b", ".hidden", "t\n"])
def test_a_tag_with_a_separator_named_a_path(ro, tag, capsys):
    """The tag becomes part of a scratch folder and an output file name; it may not carry a separator or
    '..' or anything outside a plain word."""
    with pytest.raises(SystemExit) as exc:
        ro.parse_args(["cycle", "2026-09-29", "--tag", tag])
    assert exc.value.code == 2


def test_a_plain_tag_and_the_three_commands_parse(ro):
    ns = ro.parse_args(["cycle", "2026-10-01", "--account", "monday", "--tag", "final-f98a6f6"])
    assert (ns.command, ns.day, ns.account, ns.tag, ns.nobars, ns.overrides) == (
        "cycle", ro.dt.date(2026, 10, 1), "monday", "final-f98a6f6", False, {})
    ns = ro.parse_args(["grid", "2026-09-29", "--nobars"])
    assert (ns.command, ns.nobars, ns.account, ns.tag) == ("grid", True, "morning", "")
    ns = ro.parse_args(["compare", "--tag", "final-f98a6f6"])
    assert (ns.command, ns.tag) == ("compare", "final-f98a6f6")


def test_a_bad_day_or_account_is_a_usage_error(ro):
    for argv in (["cycle", "tomorrow"], ["cycle", "2026-10-01", "--account", "other"], ["compare"], []):
        with pytest.raises(SystemExit) as exc:
            ro.parse_args(argv)
        assert exc.value.code == 2


def test_the_one_documented_command_is_in_the_docstring():
    doc = ast.get_docstring(_tree(SCRIPT))
    assert "python scripts/rehearse_open.py cycle 2026-10-01 --account monday --tag final-<sha>" in doc
    assert "python scripts/rehearse_open.py compare --tag final-<sha>" in doc
    assert "--fixtures" in doc and "--out" in doc


# =========================================================================== the scratch wipe
def _scratch(tmp_path):
    out = tmp_path / "out"
    base = out / "scratch_state"
    (base / "mine").mkdir(parents=True)
    (base / "other").mkdir()
    (base / "mine" / "drawdown_halt.json").write_text("old")
    (base / "mine" / "streak_halt.json").write_text("old")
    (base / "other" / "keep.json").write_text("keep")
    (base / "sentinel-at-the-root.txt").write_text("keep")
    (out / "result.json").write_text("keep")
    return out, base


def test_the_scratch_wipe_deleted_more_than_its_own_folder(ro, tmp_path):
    """The wipe is limited to <out>/scratch_state/<tag>: a sibling run's folder, a file at the root of
    scratch_state and the outputs beside it survive."""
    out, base = _scratch(tmp_path)
    target = ro.wipe_scratch(out, "mine")
    assert target.resolve() == (base / "mine").resolve()
    assert list((base / "mine").iterdir()) == []
    assert (base / "other" / "keep.json").read_text() == "keep"
    assert (base / "sentinel-at-the-root.txt").read_text() == "keep"
    assert (out / "result.json").read_text() == "keep"


def test_the_scratch_wipe_made_its_folder_when_it_was_new(ro, tmp_path):
    target = ro.wipe_scratch(tmp_path / "fresh-out", "2026-09-29-cycle-monday-final-f98a6f6")
    assert target.is_dir() and target.parent.name == "scratch_state"


@pytest.mark.parametrize("name", ["..", ".", "", "a/b", "../mine", "a\\b", "/etc", "x/../..", "mine/"])
def test_a_scratch_name_with_a_separator_wiped_the_parent(ro, tmp_path, name):
    out, base = _scratch(tmp_path)
    with pytest.raises(ValueError):
        ro.wipe_scratch(out, name)
    assert (base / "sentinel-at-the-root.txt").exists() and (base / "mine" / "streak_halt.json").exists()


def test_a_symlinked_scratch_folder_pointed_the_wipe_elsewhere(ro, tmp_path):
    out, base = _scratch(tmp_path)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious.txt").write_text("keep")
    (base / "link").symlink_to(victim, target_is_directory=True)
    with pytest.raises(ValueError):
        ro.wipe_scratch(out, "link")
    assert (victim / "precious.txt").read_text() == "keep"


def test_the_scratch_wipe_removed_a_subfolder_it_did_not_make(ro, tmp_path):
    out, base = _scratch(tmp_path)
    (base / "mine" / "nested").mkdir()
    (base / "mine" / "nested" / "x").write_text("keep")
    ro.wipe_scratch(out, "mine")
    assert (base / "mine" / "nested" / "x").read_text() == "keep", "files only; no recursive delete"


# =========================================================================== absent input is not an empty replay
INPUT_NAMES = ["ledger-copy.sqlite3", "config_cache.copy.json", "stockanalysis_tsla_daily_10y.json",
               "log-2026-10-01-0925-0959.txt"]


def _fixtures(tmp_path, *, leave_out: str | None = None) -> pathlib.Path:
    fx = tmp_path / "fx"
    fx.mkdir(exist_ok=True)
    for name in INPUT_NAMES:
        if name != leave_out:
            (fx / name).write_text("x")
    return fx


@pytest.mark.parametrize("missing", INPUT_NAMES)
def test_a_missing_input_replayed_an_empty_morning(ro, tmp_path, missing, capsys):
    """Each of the four fixtures, absent, aborts the run and names itself, through the real entry point;
    nothing is written under --out and no engine is built."""
    fx = _fixtures(tmp_path, leave_out=missing)
    out = tmp_path / "result"
    rc = ro.main(["cycle", "2026-10-01", "--fixtures", str(fx), "--out", str(out), "--data-dir", str(tmp_path / "d")])
    err = capsys.readouterr().err
    assert rc == 3
    assert missing in err, err
    assert not out.exists() or not any(out.rglob("*.json"))


def test_a_missing_ledger_returned_an_empty_replay(ro, tmp_path):
    """The check itself: a ledger that is not there, or is zero bytes, raises and names the file; the
    ledger opener never creates a file (sqlite's default would)."""
    fx = _fixtures(tmp_path, leave_out="ledger-copy.sqlite3")
    inputs = ro.Inputs(fixtures=fx, out=tmp_path / "o", data_dir=tmp_path / "d")
    with pytest.raises(ro.MissingInput) as exc:
        ro.preflight(inputs, ro.dt.date(2026, 10, 1), "cycle")
    assert "ledger-copy.sqlite3" in str(exc.value)
    with pytest.raises(ro.MissingInput):
        ro.open_ledger(fx / "ledger-copy.sqlite3")
    assert not (fx / "ledger-copy.sqlite3").exists()
    (fx / "ledger-copy.sqlite3").write_bytes(b"")
    with pytest.raises(ro.MissingInput) as exc:
        ro.open_ledger(fx / "ledger-copy.sqlite3")
    assert "empty" in str(exc.value)


def test_grid_mode_does_not_need_the_cycle_log(ro, tmp_path):
    fx = _fixtures(tmp_path, leave_out="log-2026-10-01-0925-0959.txt")
    inputs = ro.Inputs(fixtures=fx, out=tmp_path / "o", data_dir=tmp_path / "d")
    (tmp_path / "d" / "parquet" / "option_book" / "date=2026-10-01").mkdir(parents=True)
    (tmp_path / "d" / "parquet" / "option_book" / "date=2026-10-01" / "a.parquet").write_text("x")
    ro.preflight(inputs, ro.dt.date(2026, 10, 1), "grid")
    with pytest.raises(ro.MissingInput):
        ro.preflight(inputs, ro.dt.date(2026, 10, 1), "cycle")


def test_a_day_with_no_recorded_option_book_replayed_an_empty_morning(ro, tmp_path):
    fx = _fixtures(tmp_path)
    inputs = ro.Inputs(fixtures=fx, out=tmp_path / "o", data_dir=tmp_path / "d")
    with pytest.raises(ro.MissingInput) as exc:
        ro.preflight(inputs, ro.dt.date(2026, 10, 1), "cycle")
    assert "option_book" in str(exc.value) and "2026-10-01" in str(exc.value)
    with pytest.raises(ro.MissingInput):
        ro.recorded_book(inputs, ro.dt.date(2026, 10, 1), (9, 0), (10, 5))


def test_the_ledger_was_opened_read_write(ro, tmp_path):
    """mode=ro: a write through the connection is refused by SQLite, and the file is byte-identical after
    a read. The path may hold characters a URI treats specially."""
    folder = tmp_path / "a b#c?d"
    folder.mkdir()
    db = folder / "ledger-copy.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute("create table t (a)")
    conn.execute("insert into t values (1)")
    conn.commit()
    conn.close()
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    ro_conn = ro.open_ledger(db)
    assert [tuple(r) for r in ro_conn.execute("select a from t")] == [(1,)]
    with pytest.raises(sqlite3.OperationalError):
        ro_conn.execute("insert into t values (2)")
    ro_conn.close()
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


class _Stop(Exception):
    """Raised by a stand-in to end ``make_bundle`` once the step under test has run."""


def _bundle_inputs(tmp_path):
    """Inputs for ``make_bundle`` with a real (tiny) SQLite file as the ledger copy. Everything after the
    step under test is replaced by a stand-in that stops the build, so no recorded book is needed."""
    fx = tmp_path / "fx"
    fx.mkdir()
    db = fx / "ledger-copy.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute("create table t (a)")
    conn.execute("insert into t values (1)")
    conn.commit()
    conn.close()
    return db, types.SimpleNamespace(ledger=db, out=tmp_path / "out", config_cache=fx / "cfg.json")


def test_the_ledger_make_bundle_opened_was_read_write(ro, tmp_path, monkeypatch):
    """The connection ``make_bundle`` actually builds the portfolio from is read-only: the test above proves
    ``open_ledger`` is, this proves ``make_bundle`` uses it. A plain ``sqlite3.connect`` there would let the
    replay write to the ledger copy, and a mistaken path to the live ledger."""
    db, inputs = _bundle_inputs(tmp_path)
    seen = []
    monkeypatch.setattr(ro, "capture", lambda: None)
    monkeypatch.setattr(ro, "live_config", lambda path: ({"capital": 1000.0, "symbol": "TSLA"}, None, None, None))

    def stop(conn, capital, before):
        seen.append(conn)
        raise _Stop

    monkeypatch.setattr(ro, "portfolio_at", stop)
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    with pytest.raises(_Stop):
        ro.make_bundle(inputs, ro.dt.date(2026, 10, 1), mode="cycle", account="monday", tag="t1")
    assert len(seen) == 1
    with pytest.raises(sqlite3.OperationalError):
        seen[0].execute("insert into t values (2)")
    seen[0].close()
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_the_scratch_wipe_make_bundle_ran_deleted_more_than_its_own_folder(ro, tmp_path, monkeypatch):
    """Through ``make_bundle`` itself: the run's own scratch folder is emptied (stale halt files from the last
    run would otherwise latch this one) while a sibling run's folder, the root of scratch_state and the outputs
    beside it survive; a symlinked folder or a tag with a separator aborts before anything is deleted."""
    _db, inputs = _bundle_inputs(tmp_path)
    out, base = _scratch(tmp_path)
    inputs.out = out
    monkeypatch.setattr(ro, "capture", lambda: None)

    def stop(path):
        raise _Stop

    monkeypatch.setattr(ro, "live_config", stop)
    with pytest.raises(_Stop):
        ro.make_bundle(inputs, ro.dt.date(2026, 10, 1), mode="cycle", account="monday", tag="mine")
    assert list((base / "mine").iterdir()) == [], "the run's own stale files are gone"
    assert (base / "other" / "keep.json").read_text() == "keep"
    assert (base / "sentinel-at-the-root.txt").read_text() == "keep"
    assert (out / "result.json").read_text() == "keep"
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious.txt").write_text("keep")
    (base / "link").symlink_to(victim, target_is_directory=True)
    for bad in ("link", "..", "a/b", "../other"):
        with pytest.raises(ValueError):
            ro.make_bundle(inputs, ro.dt.date(2026, 10, 1), mode="cycle", account="monday", tag=bad)
    assert (victim / "precious.txt").read_text() == "keep"
    assert (base / "other" / "keep.json").read_text() == "keep"
    assert (base / "sentinel-at-the-root.txt").read_text() == "keep"


def test_the_lessons_read_failed_silently(ro, tmp_path, capsys):
    """~/.trading-bot/lessons.json is read, never written; a failure to read it is recorded on stderr and the
    run goes on with no calibration (as the original did), never silently."""
    assert ro.load_calibration(tmp_path / "no-such-lessons.json") is None
    assert "calibration not loaded" in capsys.readouterr().err
    bad = tmp_path / "lessons.json"
    bad.write_text("{not json")
    assert ro.load_calibration(bad) is None
    assert "calibration not loaded" in capsys.readouterr().err
    before = bad.read_text()
    ro.load_calibration(bad)
    assert bad.read_text() == before


# =========================================================================== compare
PAIRS = [("2026-09-28", "monday"), ("2026-09-29", "monday"), ("2026-09-30", "monday"), ("2026-10-01", "monday"),
         ("2026-09-29", "morning"), ("2026-09-30", "morning"), ("2026-10-01", "morning")]


def _run_doc(day, acct):
    def intent(occ, limit):
        return {"occ": occ, "quantity": 1, "limit_price": limit, "allowed": True, "bid": 1.0, "ask": 1.1,
                "delta": 0.3, "failed": [], "verdicts": [{"rule": "R1", "passed": True}]}

    ticks = [
        {"at": "09:31:49", "level": "L3", "reading": {"move": 0.0041234, "fires": True}, "intents": [],
         "elapsed_s": 1.2, "errors": []},
        {"at": "09:32:49", "level": "L3", "reading": {"move": 0.0042567}, "intents": [
            intent("TSLA261005C00370000", 1.87), intent("TSLA261005C00372500", 1.52)], "elapsed_s": 1.4},
        {"at": "09:33:49", "level": "L4", "reading": None, "intents": [], "elapsed_s": 0.9},
    ]
    return {"day": day, "mode": "cycle", "account": acct, "ticks": ticks}


def _write_pairs(out: pathlib.Path, tag: str, *, mutate=None):
    out.mkdir(parents=True, exist_ok=True)
    for day, acct in PAIRS:
        old = _run_doc(day, acct)
        new = copy.deepcopy(old)
        # fields the signature does not cover are allowed to move
        new["ticks"][1]["intents"][0]["bid"] = 9.9
        new["ticks"][0]["elapsed_s"] = 77.7
        new["ticks"][0]["errors"] = ["a new note"]
        if mutate:
            mutate(day, acct, new)
        (out / f"{day}-cycle-{acct}.json").write_text(json.dumps(old))
        (out / f"{day}-cycle-{acct}-{tag}.json").write_text(json.dumps(new))


def _compare(ro, out, tag="final-abc1234"):
    return ro.main(["compare", "--tag", tag, "--out", str(out), "--fixtures", str(out.parent / "fx")])


def test_the_compare_calls_seven_runs_identical(ro, tmp_path, capsys):
    out = tmp_path / "out"
    _write_pairs(out, "final-abc1234")
    assert _compare(ro, out) == 0
    text = capsys.readouterr().out
    assert text.count("identical to the baseline run: True") == 7
    assert "False" not in text and "7 of 7 runs identical" in text
    for day, acct in PAIRS:
        assert day in text and acct in text


def test_the_compare_ignores_a_move_inside_the_fifth_decimal(ro, tmp_path):
    out = tmp_path / "out"
    _write_pairs(out, "t", mutate=lambda d, a, new: new["ticks"][0]["reading"].update(move=0.0041249))
    assert _compare(ro, out, "t") == 0                       # 0.0041234 and 0.0041249 both round to 0.00412


@pytest.mark.parametrize("moved", [0.0051234, 0.0043234, 0.0041334])
def test_the_compare_missed_a_move_that_changed(ro, tmp_path, capsys, moved):
    out = tmp_path / "out"
    _write_pairs(out, "t", mutate=lambda d, a, new: new["ticks"][0]["reading"].update(move=moved)
                 if (d, a) == ("2026-09-30", "monday") else None)
    assert _compare(ro, out, "t") != 0
    text = capsys.readouterr().out
    assert text.count("identical to the baseline run: False") == 1
    assert "2026-09-30" in text and "09:31:49" in text


def test_the_compare_missed_a_changed_limit_price(ro, tmp_path, capsys):
    """The order's limit is what the venue is asked to pay: a cent of drift is a different order."""
    def change(day, acct, new):
        if (day, acct) == ("2026-10-01", "morning"):
            new["ticks"][1]["intents"][1]["limit_price"] = 1.53

    out = tmp_path / "out"
    _write_pairs(out, "t", mutate=change)
    rc = _compare(ro, out, "t")
    text = capsys.readouterr().out
    assert rc == 1
    assert "09:32:49" in text, "the first differing tick is named"
    assert "1.52" in text and "1.53" in text, "both limits are shown"
    assert "6 of 7 runs identical" in text


@pytest.mark.parametrize("field,value", [("occ", "TSLA261005C00375000"), ("quantity", 2), ("allowed", False),
                                         ("limit_price", 1.87001)])
def test_the_compare_missed_a_changed_order_field(ro, tmp_path, field, value, capsys):
    def change(day, acct, new):
        new["ticks"][1]["intents"][0][field] = value

    out = tmp_path / "out"
    _write_pairs(out, "t", mutate=change)
    assert _compare(ro, out, "t") == 1
    assert "09:32:49" in capsys.readouterr().out


def test_the_compare_missed_a_changed_level_or_clock(ro, tmp_path, capsys):
    out = tmp_path / "out"
    _write_pairs(out, "t", mutate=lambda d, a, new: new["ticks"][2].update(level="L2"))
    assert _compare(ro, out, "t") == 1
    capsys.readouterr()
    out2 = tmp_path / "second" / "out"
    _write_pairs(out2, "t", mutate=lambda d, a, new: new["ticks"][2].update(at="09:33:50"))
    assert _compare(ro, out2, "t") == 1


def test_the_compare_missed_an_extra_or_missing_tick(ro, tmp_path, capsys):
    out = tmp_path / "out"
    _write_pairs(out, "t", mutate=lambda d, a, new: new["ticks"].pop())
    assert _compare(ro, out, "t") == 1
    text = capsys.readouterr().out
    assert "09:33:49" in text and "baseline has 3 ticks, the new run has 2" in text
    out2 = tmp_path / "second" / "out"
    _write_pairs(out2, "t", mutate=lambda d, a, new: new["ticks"].append(dict(new["ticks"][0], at="09:34:49")))
    assert _compare(ro, out2, "t") == 1
    assert "09:34:49" in capsys.readouterr().out


def test_a_missing_run_was_called_identical(ro, tmp_path, capsys):
    """A run that did not happen is not a run that matched: the missing file is named and the exit is 3."""
    out = tmp_path / "out"
    _write_pairs(out, "t")
    (out / "2026-09-29-cycle-morning-t.json").unlink()
    assert _compare(ro, out, "t") == 3
    captured = capsys.readouterr()
    assert "2026-09-29-cycle-morning-t.json" in captured.err + captured.out
    (out / "2026-09-29-cycle-morning.json").unlink()
    assert _compare(ro, out, "t") == 3


def test_an_unreadable_run_was_called_identical(ro, tmp_path, capsys):
    out = tmp_path / "out"
    _write_pairs(out, "t")
    (out / "2026-09-30-cycle-monday-t.json").write_text("{truncated")
    assert _compare(ro, out, "t") == 3
    assert "2026-09-30-cycle-monday-t.json" in capsys.readouterr().err


def test_the_compare_reads_the_tagged_run_it_was_asked_for(ro, tmp_path):
    out = tmp_path / "out"
    _write_pairs(out, "good")
    _write_pairs(out, "bad", mutate=lambda d, a, new: new["ticks"][1]["intents"][0].update(limit_price=9.99))
    assert _compare(ro, out, "good") == 0
    assert _compare(ro, out, "bad") == 1


def test_an_untagged_run_overwrote_the_baseline_the_compare_reads(ro, tmp_path, capsys):
    """An untagged run IS the baseline file name; running one again over an existing baseline would erase
    the thing the next compare diffs against."""
    out = tmp_path / "out"
    out.mkdir()
    path = ro.output_path(out, ro.dt.date(2026, 9, 29), "cycle", "monday", nobars=False, tag="")
    assert path.name == "2026-09-29-cycle-monday.json"
    path.write_text("{}")
    with pytest.raises(ValueError):
        ro.output_path(out, ro.dt.date(2026, 9, 29), "cycle", "monday", nobars=False, tag="")
    tagged = ro.output_path(out, ro.dt.date(2026, 9, 29), "cycle", "monday", nobars=False, tag="final-x")
    assert tagged.name == "2026-09-29-cycle-monday-final-x.json"
    nb = ro.output_path(out, ro.dt.date(2026, 9, 29), "grid", "morning", nobars=True, tag="t")
    assert nb.name == "2026-09-29-grid-morning-nobars-t.json"


# =========================================================================== the whole thing, on a synthetic morning
# The real-fixtures test at the bottom is skipped wherever the 180 MB recording is absent, which is every
# checkout but one. This runs the same chain (command line -> ledger copy -> config -> recorded book and bars
# -> the real Engine.tick -> the 18 rules -> JSON -> compare) on a morning built here, in about two seconds, so
# the suite itself notices when a change to the decision path moves the first order.
SYN_DAY = "2026-10-01"
SYN_CLOCKS = [(9, 31, 49), (9, 32, 49), (9, 33, 49), (9, 34, 49)]
SYN_FIRST_ORDER = {"at": "09:33:49", "occ": "TSLA261002C00400000", "quantity": 1, "limit_price": 1.55,
                   "allowed": True}
"""The one order the synthetic morning produces and when: 0.31% above the 400.00 open at 09:33:49, a call struck
at the money, one contract at its $1.55 ask, every one of the 18 rules passing. If a change to the drive, the
contract pick, the limit or a rule moves any of these, the test below names which."""


def _synthetic_morning(root: pathlib.Path, *, bar_step: float = 0.5) -> tuple[pathlib.Path, pathlib.Path]:
    """Fixtures for 1 Oct 2026 built from the project's own writers: a ledger copy migrated to the real schema
    with no fills, an empty settings overlay, thirty daily closes (so realised volatility is known and the
    expiry is not called rich), four cycles' option books (as the recorder writes them), and six minute bars
    opening at 400.00 and rising ``bar_step`` a minute."""
    import datetime as dt

    import pyarrow.parquet as pq

    from tbot.data.chain import ChainSnapshot, OptionQuote
    from tbot.market_calendar import ET
    from tbot.storage.db import connect, migrate
    from tbot.storage.option_book import _table, band_rows

    day = dt.date.fromisoformat(SYN_DAY)

    def at(h, m, s=0):
        return dt.datetime.combine(day, dt.time(h, m, s), tzinfo=ET).astimezone(dt.UTC)

    fx, data = root / "fx", root / f"data-{bar_step}"
    fx.mkdir(parents=True, exist_ok=True)
    if not (fx / "ledger-copy.sqlite3").exists():
        conn = connect(fx / "ledger-copy.sqlite3")
        migrate(conn, parquet_dir=root / "unused-parquet")
        conn.close()
        # The rehearsal composes the live configuration from a COPY of the settings cache and
        # never reads os.environ. This morning's fixtures hand the drive a one-session tape, not
        # the five sessions of five-minute history the chart gate (13 Oct 2026) refuses to act
        # without, so the cache says what the operator's own rollback says: gate off, symmetric
        # re-fire -- the drive as the rehearsed chain was written against. What the gate does on
        # a morning is `tests/test_chart_gate.py`'s subject, not this file's.
        #
        # And the same for the trigger (13 Oct 2026, DRIVE-TRIGGER): this morning's readings
        # (+0.19% then +0.31%) and its golden order were written around the 0.30% trigger and
        # the thirty-minute gap, so the cache carries those two rollback rows. The shipped
        # 0.15% / one minute are `tests/test_drive_trigger.py`'s subject.
        (fx / "config_cache.copy.json").write_text(
            json.dumps({"chart_gate_enabled": False, "drive_refire_directional": False,
                        "opening_drive_move_threshold": 0.003,
                        "drive_refire_min_gap_min": 30.0}))
        closes = [{"t": (day - dt.timedelta(days=30 - i)).isoformat(), "c": 400.0 * (1.0 + 0.02 * (-1) ** i)}
                  for i in range(30)]
        (fx / "stockanalysis_tsla_daily_10y.json").write_text(json.dumps({"data": closes}))
        (fx / f"log-{SYN_DAY}-0925-0959.txt").write_text("".join(
            f"{SYN_DAY} {h:02d}:{m:02d}:59 ET INFO  {h:02d}:{m:02d}:{s:02d} L3: cand 1\n" for h, m, s in SYN_CLOCKS))
    (data / "bars").mkdir(parents=True)
    bars = []
    for i in range(6):
        ts, px = at(9, 30 + i), 400.0 + bar_step * i
        bars.append(json.dumps({"kind": "version", "interval": "1m", "bar_ts": ts.isoformat(),
                                "first_seen": ts.isoformat(), "o": px, "h": px + 0.3, "l": px - 0.1,
                                "c": px + 0.25, "v": 1000}))
    (data / "bars" / f"webull-{SYN_DAY}.jsonl").write_text("\n".join(bars) + "\n")
    book = data / "parquet" / "option_book" / f"date={SYN_DAY}"
    book.mkdir(parents=True)
    for k, (h, m, s) in enumerate(SYN_CLOCKS):
        ingest = at(h, m, s + 8)
        quotes = []
        for strike, delta in ((400.0, 0.52), (402.5, 0.45), (405.0, 0.38)):
            # A $0.02 spread (it was $0.05) with the ask where it always was ($1.55 at the money, the
            # golden limit): since the operator's 2026-10-05 override R6 refuses a contract with more
            # than $3.00 of friction, and "all 18 rules pass" has to be true of the rules that ship.
            bid = round(1.53 - (strike - 400.0) * 0.1, 2)
            quotes.append(OptionQuote(
                occ_symbol=f"TSLA261002C{int(strike * 1000):08d}", root="TSLA", expiry=dt.date(2026, 10, 2),
                right="C", strike=strike, bid=bid, ask=round(bid + 0.02, 2), bid_size=10.0, ask_size=10.0,
                last=bid, volume=500.0, open_interest=900.0, iv=0.35, delta=delta, gamma=0.02, theta=-0.5,
                vega=0.1, quoted_at=ingest - dt.timedelta(seconds=3)))
        spot = 400.0 + bar_step * (k + 1)
        snap = ChainSnapshot(source="webull_chain", snapshot_ts=ingest - dt.timedelta(seconds=4), ingest_ts=ingest,
                             spot=spot, quotes=quotes, publisher_stamped=True, assumed_delay_s=0.0,
                             underlying_last=spot, underlying_realtime=True, greeks_source="vendor")
        pq.write_table(_table(band_rows(snap, day)), book / f"part-{k}.parquet")
    return fx, data


def _rehearse(fx, data, out, *extra, command="cycle"):
    """The tool as the operator runs it: a fresh interpreter, the documented command line."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), command, SYN_DAY, "--account", "monday", "--fixtures", str(fx),
         "--data-dir", str(data), "--out", str(out), *extra],
        capture_output=True, text=True, timeout=300, check=False)


def _first_order(doc: dict) -> dict | None:
    for t in doc["ticks"]:
        for i in t["intents"]:
            return {"at": t["at"], "occ": i["occ"], "quantity": i["quantity"], "limit_price": i["limit_price"],
                    "allowed": i["allowed"]}
    return None


def test_the_rehearsal_chain_was_never_run_end_to_end_in_the_suite(tmp_path):
    """Command line to JSON on a morning with a known answer: the ladder holds the first cycle at L0, the drive
    reads +0.19% and does not fire, then +0.31% and fires, and the one order it proposes is the golden one. The
    ledger copy is not changed by the run, the data directory is only read, and nothing is written outside --out."""
    import hashlib

    fx, data = _synthetic_morning(tmp_path)
    out = tmp_path / "out"
    ledger = fx / "ledger-copy.sqlite3"
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in [ledger, *data.rglob("*") ] if p.is_file()}
    proc = _rehearse(fx, data, out)
    assert proc.returncode == 0, proc.stderr[-2000:]
    doc = json.loads((out / f"{SYN_DAY}-cycle-monday.json").read_text())
    assert doc["clocks"] == ["09:31:49", "09:32:49", "09:33:49", "09:34:49"]
    assert [t["level"] for t in doc["ticks"]] == ["L0", "L4", "L4", "L4"]
    assert "L0 forbids opening" in doc["ticks"][0]["errors"][0]
    assert doc["ticks"][0]["intents"] == [] and doc["ticks"][1]["intents"] == []
    assert [round(t["reading"]["move"], 6) for t in doc["ticks"][1:]] == [0.001875, 0.003125, 0.004375]
    assert [t["reading"]["fires"] for t in doc["ticks"][1:]] == [False, True, True]
    assert _first_order(doc) == SYN_FIRST_ORDER, _first_order(doc)
    assert doc["portfolio"]["positions_open"] == [] and doc["portfolio"]["cash"] == 1000.0
    assert all(i["failed"] == [] for t in doc["ticks"] for i in t["intents"]), "all 18 rules pass"
    after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before}
    assert after == before, "an input file changed"
    written = {p.relative_to(tmp_path).parts[0] for p in tmp_path.rglob("*") if p.is_file()}
    assert written == {"fx", "data-0.5", "out"}, written


def test_the_final_commit_reproduces_the_rehearsed_first_orders_on_a_synthetic_morning(ro, tmp_path, capsys):
    """Appendix A in miniature: a baseline run, the same run again under a tag, and ``compare`` calls them
    identical. Every run starts from nothing, so two runs agreeing is the tool being deterministic, not a file
    being read twice."""
    fx, data = _synthetic_morning(tmp_path)
    out = tmp_path / "out"
    assert _rehearse(fx, data, out).returncode == 0
    assert _rehearse(fx, data, out, "--tag", "again").returncode == 0
    pairs = [(SYN_DAY, "monday")]
    assert ro.compare(out, "again", pairs=pairs) == 0
    assert "identical to the baseline run: True" in capsys.readouterr().out


def test_a_change_to_the_decision_path_was_called_identical(ro, tmp_path, capsys):
    """The other half: a run whose configuration lets the drive fire a minute earlier (0.15% instead of 0.30%)
    proposes its first order at 09:32:49 instead of 09:33:49, and ``compare`` says so, names the tick and exits
    1. A bar series that rises faster moves the drive's reading and is caught the same way."""
    fx, data = _synthetic_morning(tmp_path)
    out = tmp_path / "out"
    assert _rehearse(fx, data, out).returncode == 0
    proc = _rehearse(fx, data, out, "--tag", "earlier", "--set", "opening_drive_move_threshold=0.0015")
    assert proc.returncode == 0, proc.stderr[-2000:]
    moved = json.loads((out / f"{SYN_DAY}-cycle-monday-earlier.json").read_text())
    assert _first_order(moved)["at"] == "09:32:49"
    pairs = [(SYN_DAY, "monday")]
    assert ro.compare(out, "earlier", pairs=pairs) == 1
    text = capsys.readouterr().out
    assert "identical to the baseline run: False" in text, text
    assert "first differing tick #2 at 09:32:49" in text, text
    data2 = _synthetic_morning(tmp_path / "faster", bar_step=0.6)[1]
    assert _rehearse(fx, data2, out, "--tag", "faster").returncode == 0
    assert ro.compare(out, "faster", pairs=pairs) == 1


def test_a_ledger_copy_that_was_not_a_ledger_was_a_traceback_and_an_exit_that_means_different(tmp_path):
    """A file at the ledger's name that is not this project's ledger (no ``fill`` table: a truncated copy, the
    wrong file) raised ``sqlite3.OperationalError`` out of ``main`` as a traceback and exit 1, which is also
    the code for 'compare found a difference'. It is a missing input: exit 3 and a sentence."""
    fx, data = _synthetic_morning(tmp_path)
    (fx / "ledger-copy.sqlite3").unlink()
    conn = sqlite3.connect(fx / "ledger-copy.sqlite3")
    conn.execute("create table unrelated (a)")
    conn.commit()
    conn.close()
    proc = _rehearse(fx, data, tmp_path / "out")
    assert proc.returncode == 3, proc.stderr[-1500:]
    assert "Traceback" not in proc.stderr
    assert "ledger" in proc.stderr.lower()


# =========================================================================== the whole thing, on real fixtures
def _real_fixtures() -> pathlib.Path | None:
    candidate = pathlib.Path(os.environ.get("TBOT_REHEARSAL_FIXTURES") or (pathlib.Path.home() / ".trading-bot" / "rehearsal"))
    needed = ["ledger-copy.sqlite3", "config_cache.copy.json", "stockanalysis_tsla_daily_10y.json"]
    if all((candidate / n).is_file() for n in needed) and all(
            (candidate / "out" / f"{d}-cycle-{a}.json").is_file() for d, a in PAIRS):
        return candidate
    return None


@pytest.mark.skipif(_real_fixtures() is None, reason="no rehearsal fixtures (ledger copy, config cache, daily "
                    "closes, baseline runs): set TBOT_REHEARSAL_FIXTURES")
def test_the_final_commit_reproduces_the_rehearsed_first_orders(tmp_path):
    """Appendix A: seven replays on the commit on disk, diffed against the earlier untagged runs. Any
    difference means the decision path moved after the rehearsal was written."""
    fixtures = _real_fixtures()
    out = tmp_path / "out"
    out.mkdir()
    for day, acct in PAIRS:                                        # the baseline, copied; the originals stay
        (out / f"{day}-cycle-{acct}.json").write_bytes((fixtures / "out" / f"{day}-cycle-{acct}.json").read_bytes())
    for day, acct in PAIRS:
        proc = subprocess.run([sys.executable, str(SCRIPT), "cycle", day, "--account", acct, "--tag", "test-final",
                               "--fixtures", str(fixtures), "--out", str(out)],
                              capture_output=True, text=True, timeout=1800, check=False)
        assert proc.returncode == 0, proc.stderr[-2000:]
    proc = subprocess.run([sys.executable, str(SCRIPT), "compare", "--tag", "test-final",
                           "--fixtures", str(fixtures), "--out", str(out)],
                          capture_output=True, text=True, timeout=300, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
