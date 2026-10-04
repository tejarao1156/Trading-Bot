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
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "dry_run":
                        assert isinstance(node.value, ast.Constant) and node.value.value is True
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


def test_the_default_fixtures_and_out_folders(ro):
    ns = ro.parse_args(["cycle", "2026-10-01"])
    assert ns.fixtures == pathlib.Path.home() / ".trading-bot" / "rehearsal"
    assert ns.out == ns.fixtures / "out"
    ns = ro.parse_args(["cycle", "2026-10-01", "--fixtures", "/x/fx"])
    assert ns.out == pathlib.Path("/x/fx/out")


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


@pytest.mark.parametrize("bad", ["k=not-json-at-all", "novalue", "=3"])
def test_a_malformed_override_was_a_traceback(ro, bad):
    with pytest.raises(SystemExit) as exc:
        ro.parse_args(["cycle", "2026-09-29", "--tag", "t", "--set", bad])
    assert exc.value.code == 2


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
    assert "mode=ro" in SCRIPT.read_text()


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
