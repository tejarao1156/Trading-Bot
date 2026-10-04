"""NIGHT-2: the three research rows of the nightly learning runner.

The lot-clock replay, the entry-arms replay and the historical event study, each one
more isolated subprocess row beside the four that were already there. The rows are the
REAL ``nl.TOOLS`` entries (their real timeouts, exit-code tables and arguments); only
the script behind a row is a fake when a test needs the row to misbehave, or the real
script is run against a tiny synthetic input. Every test is named after a mistake and
was proved by reinstating that mistake and watching the named test fail.

Nothing here touches the network, a broker, a model or the live ledger.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tests.test_nightly_learning import _ROOT, _SCRIPT, DAY, Night, make_ledger, nl, ran_log

NEW_ROWS = ("lot_clock", "entry_arms", "event_study")
ROW = {t.key: t for t in nl.TOOLS}
_REAL = _ROOT / "scripts"
NEXT_DAY = dt.date(2026, 9, 29)
NEXT_AFTER = dt.datetime(2026, 9, 29, 17, 0, tzinfo=ET)


@pytest.fixture()
def night(tmp_path):
    (tmp_path / "tools").mkdir()
    return Night(tmp_path)


def stage(tmp_path: Path, key: str, body: str = "", *, timeout_s: float | None = None):
    """The real row ``key``, with a fake script standing where its real script is."""
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir(exist_ok=True)
    row = ROW[key]
    (tools_dir / row.script).write_text(
        "import os, sys, time\n"
        f"open({str(tmp_path / 'ran.log')!r}, 'a').write({key!r} + ' ' + ' '.join(sys.argv[1:]) "
        "+ '\\n')\n" + textwrap.dedent(body))
    return row if timeout_s is None else dataclasses.replace(row, timeout_s=timeout_s)


def by_key(digest: dict) -> dict:
    return {t["key"]: t for t in digest["tools"]}


def _clock_blocks_a_real_recompute() -> bool:
    """The real scripts read the real clock; a recompute is refused 09:30 to 16:05 ET."""
    now = dt.datetime.now(dt.UTC)
    s = nl.session_for(nl.market_date(now))
    return s is not None and s.open <= now < s.close + dt.timedelta(minutes=6)


def _study_cache(tmp_path: Path) -> Path:
    from tests.test_event_synthetic_tape import make_tape, trading_days, write_cache
    days = trading_days(dt.date(2023, 1, 3), dt.date(2023, 12, 29))[:170]
    cache = tmp_path / "study_cache"
    write_cache(cache, make_tape(days))
    return cache


def _repo_tree() -> dict[str, tuple[int, int]]:
    """The repository's own files (the root's, and docs, scripts, src and tests): a row run
    with the repository as its working directory must leave every one of them alone."""
    seen = {f"/{p.name}": (p.stat().st_mtime_ns, p.stat().st_size)
            for p in _ROOT.iterdir() if p.is_file()}
    for sub in ("docs", "scripts", "src", "tests"):
        seen.update({f"{sub}/{k}": v for k, v in _files(_ROOT / sub).items()
                     if "__pycache__" not in k and ".pytest_cache" not in k})
    return seen


def _files(root: Path) -> dict[str, tuple[int, int]]:
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, p.stat().st_size)
            for p in root.rglob("*") if p.is_file()}


# ------------------------------------------------------------------ the rows exist
def test_the_three_research_rows_were_not_added_after_the_existing_four():
    """The rows exist, in a fixed order, after the four that were already there."""
    assert [t.key for t in nl.TOOLS][:4] == ["open_clocks", "cost_alternatives", "exit_arms",
                                             "webull_bars_gate"]
    assert [t.key for t in nl.TOOLS][4:] == list(NEW_ROWS)
    assert [ROW[k].script for k in NEW_ROWS] == [
        "replay_lot_clock.py", "replay_entry_arms.py", "historical_event_study.py"]
    for key in NEW_ROWS:
        assert (_ROOT / "scripts" / ROW[key].script).is_file(), key


# ------------------------------------------------------------------ isolation
def test_a_failing_tool_stopped_the_other_nightly_rows(night, tmp_path):
    """The first new row fails; the other two still run, once each, in order, and each is recorded."""
    lot = stage(tmp_path, "lot_clock", """
        print("LOT CLOCK REFUSED TO RUN: ValueError: boom. Nothing was measured.")
        sys.exit(2)
        """)
    arms = stage(tmp_path, "entry_arms", """
        print("VERDICT: INSUFFICIENT against a floor of 30 independent windows")
        sys.exit(4)
        """)
    study = stage(tmp_path, "event_study", 'print("UP TO DATE: nothing recomputed.")\n')
    assert night.run([lot, arms, study]) == nl.EXIT_TOOL_FAILED
    assert [r.split()[0] for r in ran_log(tmp_path)] == list(NEW_ROWS), \
        "a later row did not run after an earlier one failed, or a row ran twice"
    rows = by_key(night.digest())
    assert rows["lot_clock"]["status"] == nl.FAILED and rows["lot_clock"]["exit_code"] == 2
    assert "REFUSED TO RUN" in rows["lot_clock"]["tail"][-1]
    assert rows["entry_arms"]["status"] == nl.RAN
    assert rows["event_study"]["status"] == nl.UP_TO_DATE
    # a crash in the MIDDLE row does not take the last one with it, nor the digest
    arms_bad = stage(tmp_path, "entry_arms", "raise RuntimeError('crashed')\n")
    assert night.run([lot, arms_bad, study]) == nl.EXIT_TOOL_FAILED
    assert (night.out / f"{DAY}.json").is_file()
    assert by_key(night.digest())["entry_arms"]["status"] == nl.FAILED
    assert by_key(night.digest())["event_study"]["status"] == nl.UP_TO_DATE


def test_a_nightly_row_had_no_timeout(night, tmp_path):
    """Every new row has a finite timeout, and a hung row is killed while the others still run."""
    for key in NEW_ROWS:
        assert 0 < ROW[key].timeout_s <= 3600, f"{key} has no usable timeout"
    hang = tmp_path / "hang.pid"
    lot = stage(tmp_path, "lot_clock", f"""
        open({str(hang)!r}, 'w').write(str(os.getpid()))
        time.sleep(120)
        """, timeout_s=2.0)
    arms = stage(tmp_path, "entry_arms", "", timeout_s=30.0)
    started = time.monotonic()
    code = night.run([lot, arms])
    assert time.monotonic() - started < 60, "the hung row held the night up"
    assert code == nl.EXIT_TOOL_FAILED
    rows = by_key(night.digest())
    assert rows["lot_clock"]["status"] == nl.TIMED_OUT
    assert rows["entry_arms"]["status"] == nl.OK, "the row after a hung row did not run"
    pid = int(hang.read_text())
    deadline = time.time() + 5
    alive = True
    while alive and time.time() < deadline:
        try:
            os.kill(pid, 0)
            os.waitpid(pid, os.WNOHANG)
        except (ProcessLookupError, ChildProcessError):
            alive = False
        else:
            time.sleep(0.1)
    assert not alive, "the timed-out row is still running beside the live bot"


# ------------------------------------------------------------------ results are not failures
def test_up_to_date_was_recorded_as_a_failure(night, tmp_path):
    """The study exits 0 and prints UP TO DATE when its inputs have not changed: a result."""
    study = stage(tmp_path, "event_study",
                  'print("UP TO DATE: event_study.json already holds fingerprint ab12; '
                  'nothing recomputed.")\n')
    assert night.run([study]) == 0, "UP TO DATE made the night exit non-zero"
    row = by_key(night.digest())["event_study"]
    assert row["status"] == nl.UP_TO_DATE == "UP TO DATE"
    assert row["status"] in nl.RAN_STATUSES and row["exit_code"] == 0
    assert "nothing was recomputed" in row["meaning"] and "nothing was written" in row["meaning"]
    assert night.digest()["every_installed_tool_ran"] is True
    assert not [c for c in night.digest()["conclusions"] if "UP TO DATE" in c or "FAILED" in c]
    assert "UP TO DATE" in night.page()
    # a run that did recompute is not mislabelled as one that did not
    ran = stage(tmp_path, "event_study", 'print("wrote event_study.json (fingerprint ab12)")\n')
    assert night.run([ran]) == 0
    assert by_key(night.digest())["event_study"]["status"] == nl.OK
    # only the study prints that line to mean it: another row printing it is just a row that ran
    lot = stage(tmp_path, "lot_clock", 'print("UP TO DATE")\n')
    assert night.run([lot]) == 0
    assert by_key(night.digest())["lot_clock"]["status"] == nl.OK


def test_the_digest_reported_a_successful_study_as_insufficient(night, tmp_path):
    """A study that FOUND things prints '6 INSUFFICIENT' in its summary line and exits 0. The
    digest must say what the exit code says, not what a word in the output says."""
    summary = 'print("pre-registered family of 15: 6 FINDING, 3 DESCRIPTION, 6 INSUFFICIENT")\n'
    rows = [stage(tmp_path, key, summary) for key in NEW_ROWS]
    assert night.run(rows) == 0
    digest = night.digest()
    for key, row in by_key(digest).items():
        assert row["status"] == nl.OK and row["exit_code"] == 0, key
        assert row["reported_insufficient"] is False, \
            f"{key}: a count in the output was read as a verdict"
    assert not [c for c in digest["conclusions"] if "INSUFFICIENT" in c], digest["conclusions"]
    assert "> pre-registered family" not in night.page(), "the tail of a successful run was shown"
    # the exit code still decides: the same words with the documented exit 4 are INSUFFICIENT
    rows = [stage(tmp_path, key, summary + "sys.exit(4)\n") for key in NEW_ROWS]
    assert night.run(rows) == 0
    for key, row in by_key(night.digest()).items():
        assert row["status"] == nl.RAN and row["reported_insufficient"] is True, key


def test_insufficient_was_recorded_as_a_failure(night, tmp_path):
    """Exit 4 is a result on every new row, and INSUFFICIENT stays INSUFFICIENT in the digest."""
    for key in NEW_ROWS:
        assert 4 in ROW[key].outcomes and "INSUFFICIENT" in ROW[key].outcomes[4], key
    lot = stage(tmp_path, "lot_clock", 'print("INSUFFICIENT: below the floor")\nsys.exit(4)\n')
    arms = stage(tmp_path, "entry_arms", """
        print("VERDICT: INSUFFICIENT against a floor of 30 independent windows over 15 sessions.")
        sys.exit(4)
        """)
    study = stage(tmp_path, "event_study", """
        print("INSUFFICIENT: no pre-registered test reached the sample floor of 30")
        sys.exit(4)
        """)
    assert night.run([lot, arms, study]) == 0, "INSUFFICIENT made the night exit non-zero"
    rows = by_key(night.digest())
    for key in NEW_ROWS:
        assert rows[key]["status"] == nl.RAN, key
        assert rows[key]["exit_code"] == 4 and "INSUFFICIENT" in rows[key]["meaning"], key
        assert rows[key]["reported_insufficient"] is True, key
    assert sum("INSUFFICIENT, as the tool reported" in c
               for c in night.digest()["conclusions"]) == 3
    # entry-arms exit 5 (verdict withheld) is a result too; exit 3 and 6 are not
    for code, expected in ((5, nl.RAN), (3, nl.FAILED), (6, nl.FAILED)):
        arms = stage(tmp_path, "entry_arms", f"sys.exit({code})\n")
        night.run([arms])
        assert by_key(night.digest())["entry_arms"]["status"] == expected, code
    # the study's exit 5 (inputs missing) and 3 (refused in session) are failures, said plainly
    for code, word in ((5, "inputs missing"), (3, "in session")):
        study = stage(tmp_path, "event_study", f"sys.exit({code})\n")
        assert night.run([study]) == nl.EXIT_TOOL_FAILED
        row = by_key(night.digest())["event_study"]
        assert row["status"] == nl.FAILED and word in row["meaning"], row
    lot = stage(tmp_path, "lot_clock", "sys.exit(2)\n")
    night.run([lot])
    assert by_key(night.digest())["lot_clock"]["status"] == nl.FAILED


# ------------------------------------------------------------------ unchanged inputs
@pytest.mark.skipif(_clock_blocks_a_real_recompute(),
                    reason="the real study refuses to recompute inside the trading day")
def test_the_event_study_row_recomputed_unchanged_inputs(night, tmp_path, monkeypatch):
    """The REAL study through the REAL row, two nights running: the second does nothing."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    row = dataclasses.replace(ROW["event_study"],
                              args=("--cache-dir", str(_study_cache(tmp_path))))
    assert night.run([row], scripts_dir=_REAL) in (0, nl.EXIT_TOOL_FAILED)
    first = by_key(night.digest())["event_study"]
    assert first["status"] in (nl.OK, nl.RAN), first          # it ran: a result or INSUFFICIENT
    assert (night.tmp / "tools_out" / "event_study.json").is_file(), \
        "the row did not write the file it declares"
    before = _files(night.tmp / "tools_out")
    assert list(before) == ["event_study.json"], before       # the one declared file, no temp left

    # the next night: same inputs
    assert night.run([row], now=NEXT_AFTER, date=NEXT_DAY, scripts_dir=_REAL) == 0
    second = by_key(night.digest(NEXT_DAY))["event_study"]
    assert second["status"] == nl.UP_TO_DATE, second
    assert _files(night.tmp / "tools_out") == before, "an up-to-date night rewrote the study file"
    assert not (home / ".trading-bot").exists(), "the study wrote to its default path, not its row's"


# ------------------------------------------------------------------ writes, secrets, network
def test_a_nightly_row_wrote_outside_its_output(night, tmp_path, monkeypatch):
    """A row writes only what it declares: its argv names no other output, and a run proves it."""
    out = tmp_path / "tools_out"
    for key in NEW_ROWS:
        argv = nl.tool_argv(ROW[key], _ROOT / "scripts", DAY, out)
        flags = [a.split("=")[0] for a in argv if a.split("=")[0] in nl.WRITE_FLAGS]
        if ROW[key].output:
            assert flags == ["--out"], (key, argv)
            assert Path(argv[argv.index("--out") + 1]) == out / ROW[key].output, (key, argv)
        else:
            assert flags == [], (key, argv)
        assert not [a for a in ROW[key].args if a.split("=")[0] in nl.WRITE_FLAGS], key
    assert ROW["lot_clock"].output is None, "the lot-clock replay has no file of its own"
    assert {ROW["entry_arms"].output, ROW["event_study"].output} == {
        "entry_arms.json", "event_study.json"}

    # a row that asks for another write is refused before it starts
    for extra in (("--markdown", "docs/EVENT-STUDY.md"), ("--write-fixture", "x.json"),
                  ("--out=elsewhere.json",), ("--out", "elsewhere.json")):
        greedy = dataclasses.replace(stage(tmp_path, "event_study"), args=extra)
        result = nl.run_tool(greedy, tmp_path / "tools", DAY, out)
        assert result["status"] == nl.FAILED and "outside" in result["meaning"], (extra, result)
    assert ran_log(tmp_path) == [], "a refused row was started"

    # the real scripts, run for real on tiny inputs, create only what their rows declare
    if _clock_blocks_a_real_recompute():
        pytest.skip("the real scripts refuse to run inside the trading day")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    empty_parquet, empty_data = tmp_path / "parquet", tmp_path / "data"
    empty_parquet.mkdir()
    empty_data.mkdir()
    make_ledger(tmp_path).close()
    fixture = _ROOT / "tests" / "fixtures" / "lot_clock_webull_paths.json"
    cache = _study_cache(tmp_path)
    rows = [
        dataclasses.replace(ROW["lot_clock"], args=("--fixture", str(fixture))),
        dataclasses.replace(ROW["entry_arms"], args=(
            *ROW["entry_arms"].args, "--parquet", str(empty_parquet),
            "--sqlite", str(tmp_path / "tbot.sqlite3"), "--data-dir", str(empty_data))),
        dataclasses.replace(ROW["event_study"], args=("--cache-dir", str(cache))),
    ]
    repo_before = _repo_tree()
    before = set(_files(tmp_path))
    night.run(rows, scripts_dir=_REAL)
    statuses = {k: v["status"] for k, v in by_key(night.digest()).items()}
    assert set(statuses) == set(NEW_ROWS)
    assert all(s in (nl.OK, nl.RAN, nl.UP_TO_DATE) for s in statuses.values()), statuses
    created = set(_files(tmp_path)) - before
    assert created == {"tools_out/event_study.json", f"out/{DAY}.json", f"out/{DAY}.md"} \
        | {c for c in created if c.startswith("study_cache/")}, created
    assert _repo_tree() == repo_before, "a row wrote into the repository"
    assert not (home / ".trading-bot").exists()


def test_a_nightly_row_inherited_a_credential(night, tmp_path, monkeypatch):
    """No row reads a credential: the child's environment carries none, and keeps its config."""
    for name in ("WEBULL_APP_KEY", "WEBULL_APP_SECRET", "TBOT_WEBULL_ACCOUNT_TOKEN",
                 "ANTHROPIC_API_KEY", "DB_PASSWORD", "SOME_CREDENTIALS"):
        monkeypatch.setenv(name, "must-not-reach-a-row")
    monkeypatch.setenv("TBOT_DATA_DIR", "/keep/this")
    for key in NEW_ROWS:
        seen = tmp_path / f"env-{key}.json"
        probe = stage(tmp_path, key, f"""
            import json
            json.dump(dict(os.environ), open({str(seen)!r}, 'w'))
            """)
        assert night.run([probe]) == 0, key
        env = json.loads(seen.read_text())
        leaked = [k for k, v in env.items() if v == "must-not-reach-a-row"]
        assert not leaked, f"{key} inherited credentials: {leaked}"
        assert env["TBOT_DATA_DIR"] == "/keep/this" and "PATH" in env, key


def test_a_nightly_row_reached_the_network_or_a_trade_client(tmp_path):
    """None of the three scripts can trade, and none opens a socket when it runs.

    Importing is not using: ``replay_entry_arms`` pulls ``httpx`` in through ``tbot.data.bars``
    and never calls it. So the closure check is for what can PLACE an order, and the network
    claim is proved the other way, by running each real script with every socket call fatal.
    """
    scripts = str(_ROOT / "scripts")
    probe = (
        "import importlib.util, sys, json\n"
        "sys.argv = ['x']\n"
        f"sys.path.insert(0, {scripts!r})\n"
        "for name in ('replay_lot_clock', 'replay_entry_arms', 'historical_event_study'):\n"
        f"    spec = importlib.util.spec_from_file_location(name, {scripts!r} + '/' + name + '.py')\n"
        "    m = importlib.util.module_from_spec(spec); sys.modules[name] = m\n"
        "    spec.loader.exec_module(m)\n"
        "out = sorted(k for k in sys.modules if k.split('.')[0] == 'webull' "
        "or k.startswith(('tbot.broker.webull', 'tbot.broker.registry', "
        "'tbot.broker.simulator', 'tbot.app', 'tbot.web', 'tbot.llm')))\n"
        "print(json.dumps(out))\n")
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                          cwd=str(_ROOT), timeout=300)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip().splitlines()[-1]) == [], done.stdout
    for key in NEW_ROWS:
        src = (_ROOT / "scripts" / ROW[key].script).read_text()
        assert "TradeClient" not in src and "webull.trade" not in src, key

    # each real script, run to completion on tiny inputs with every socket call fatal
    (tmp_path / "parquet").mkdir()
    (tmp_path / "data").mkdir()
    make_ledger(tmp_path).close()
    fixture = _ROOT / "tests" / "fixtures" / "lot_clock_webull_paths.json"
    runs = {
        "replay_lot_clock": (["--fixture", str(fixture)], (0, 4)),
        "replay_entry_arms": (["--allow-non-trading-day", "--parquet", str(tmp_path / "parquet"),
                               "--sqlite", str(tmp_path / "tbot.sqlite3"),
                               "--data-dir", str(tmp_path / "data"),
                               "--out", str(tmp_path / "entry_arms.json")], (3, 4)),
        "historical_event_study": (["--cache-dir", str(_study_cache(tmp_path)),
                                    "--out", str(tmp_path / "event_study.json")], (0, 3, 4)),
    }
    guard = (
        "import runpy, socket, sys\n"
        "def boom(*a, **k):\n"
        "    raise AssertionError('NETWORK: a research row opened a socket')\n"
        "socket.socket.connect = boom\n"
        "socket.socket.connect_ex = boom\n"
        "socket.create_connection = boom\n"
        "socket.getaddrinfo = boom\n"
        "sys.argv = sys.argv[1:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n")
    for name, (argv, allowed) in runs.items():
        done = subprocess.run([sys.executable, "-c", guard, str(_ROOT / "scripts" / f"{name}.py"),
                               *argv], capture_output=True, text=True, cwd=str(_ROOT), timeout=300)
        assert done.returncode in allowed, (name, done.returncode, done.stdout[-400:],
                                            done.stderr[-400:])
        assert "NETWORK" not in done.stdout + done.stderr, name


def test_a_new_row_was_added_and_never_reached_from_main():
    """The row machinery is on the path from ``main``: a helper nobody calls is not a feature."""
    tree = ast.parse(_SCRIPT.read_text())
    calls: dict[str, set[str]] = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        calls[fn.name] = {c.func.id if isinstance(c.func, ast.Name) else c.func.attr
                          for c in ast.walk(fn) if isinstance(c, ast.Call)
                          and isinstance(c.func, (ast.Name, ast.Attribute))}
    reachable, frontier = set(), ["main"]
    while frontier:
        cur = frontier.pop()
        if cur not in reachable:
            reachable.add(cur)
            frontier.extend(calls.get(cur, ()))
    for name in ("tool_argv", "child_env", "undeclared_write", "run_tool"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"
    assert "--tools-out" in _SCRIPT.read_text()
