"""``scripts/premarket_report.py``: the reader the recorder's rows had none of (PM-C, C2).

Design: ``docs/audit/research/pm-c-premarket-predictor.md`` sections 6.2 and 6.3 (S1 to
S8) and B12. The recorder's own WARNING line told the operator to run a script that did
not exist, and two tests listed it as an allowed importer. Every test below is named after
the mistake it guards and was mutation proven.

The script runs in a SUBPROCESS with ``sys.executable`` and never through ``PYTHONPATH``
(the repository path contains a colon): the script puts ``src`` on its own path.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import pathlib
import re
import sqlite3
import stat
import subprocess
import sys

import pytest
from _premarket_support import make_db, put_row, trading_days

from tbot.compute import premarket as pm
from tbot.learning.evidence import _wilson_lower, _z_for
from tbot.learning.premarket import HYPOTHESES_TESTED

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "premarket_report.py"


def run(*args: str, env: dict | None = None, cwd: pathlib.Path | None = None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
        env={} if env is None else env, cwd=cwd, timeout=1200, check=False)


def _ledger(tmp_path, *, calls: int = 0, no_calls: int = 0) -> pathlib.Path:
    """A ledger holding ``calls`` graded UP calls and ``no_calls`` small_gap mornings,
    in ``tmp_path`` (created if need be)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    conn = make_db(tmp_path)
    days = trading_days(calls + no_calls)
    for i, day in enumerate(days):
        if i < calls:
            put_row(conn, day, call="up", move=0.01 if i % 2 else -0.004)
        else:
            put_row(conn, day, call="no_call", reason="small_gap", move=None, graded=False)
    conn.commit()
    conn.close()
    return tmp_path / "t.sqlite3"


def _load_script():
    spec = importlib.util.spec_from_file_location("premarket_report_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ======================================================================= S1
def test_the_look_reached_line_named_a_script_that_did_not_exist():
    """S1. The WARNING the recorder logs at a look says "run scripts/premarket_report.py".
    The path in that text exists on disk."""
    text = (ROOT / "src" / "tbot" / "learning" / "premarket.py").read_text()
    named = set(re.findall(r"scripts/[a-z_]+\.py", text))
    assert "scripts/premarket_report.py" in named
    for path in named:
        assert (ROOT / path).is_file(), f"{path} is named in a log line and is not there"


# ======================================================================= S2
def test_the_premarket_report_opened_the_ledger_read_write(tmp_path):
    """S2. ``mode=ro`` in the source; a write through the connection the script opens is
    refused by SQLite itself; and a 0444 copy is byte-identical (and still 0444) after a
    full run."""
    assert "mode=ro" in SCRIPT.read_text()
    path = _ledger(tmp_path, calls=3)
    module = _load_script()
    conn = module.open_ledger_readonly(path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM premarket_call")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE intruder (x)")
    finally:
        conn.close()
    path.chmod(0o444)
    before = (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
    done = run("--sqlite", str(path))
    assert done.returncode == 0, done.stderr
    after = (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
    assert after == before
    assert stat.S_IMODE(path.stat().st_mode) == 0o444


# ======================================================================= S3
@pytest.mark.parametrize("kind", ["missing", "empty", "no_table", "garbage"])
def test_the_premarket_report_called_an_unreadable_ledger_an_empty_one(tmp_path, kind):
    """S3. No file, an empty file, a database without the table and a file that is not a
    database are exit 3 and "could not be read" -- never "0 mornings", which is a statement
    about the market the report cannot make."""
    path = tmp_path / "x.sqlite3"
    if kind == "empty":
        path.write_bytes(b"")
    elif kind == "no_table":
        other = sqlite3.connect(path)
        other.execute("CREATE TABLE unrelated (x)")
        other.commit()
        other.close()
    elif kind == "garbage":
        path.write_bytes(b"this is not a database" * 50)
    done = run("--sqlite", str(path), cwd=tmp_path)
    assert done.returncode == 3, (done.stdout, done.stderr)
    combined = done.stdout + done.stderr
    assert "could not be read" in combined
    assert "0 mornings" not in combined and "graded calls: 0" not in combined


def test_an_empty_premarket_table_was_called_unreadable(tmp_path):
    """The other direction: a readable ledger with NO rows is exit 0 and says so."""
    path = _ledger(tmp_path)
    done = run("--sqlite", str(path))
    assert done.returncode == 0, done.stderr
    assert "no finalised mornings recorded yet" in done.stdout
    assert "graded calls: 0" in done.stdout


# ======================================================================= S4
def test_the_premarket_report_printed_a_rate_below_the_floor(tmp_path):
    """S4 (CC23). 29 graded calls: counts only, no rate and no verdict. 30: look 1, with
    the base rate, the break-even and the bound."""
    below = run("--sqlite", str(_ledger(tmp_path / "a", calls=29)))
    assert below.returncode == 0, below.stderr
    out = below.stdout
    assert "graded calls: 29" in out
    assert f"below the floor of {pm.LOOKS[0]} graded calls: counts only" in out
    for forbidden in ("LOOK 1", "base rate", "lower bound", "break-even", "ADMITTED"):
        assert forbidden not in out, f"a figure below the floor: {forbidden}"
    at = run("--sqlite", str(_ledger(tmp_path / "b", calls=30)))
    assert at.returncode == 0, at.stderr
    assert "graded calls: 30" in at.stdout
    assert "LOOK 1 at n=30" in at.stdout
    for needed in ("base rate", "break-even", "lower bound"):
        assert needed in at.stdout


# ======================================================================= S5
def test_the_premarket_report_hid_the_process_figures(tmp_path):
    """S5 (CC37). 10 calls out of 16 mornings: the call rate with its denominator, the
    "process measurement" label, and NO CALL by reason are shown although the performance
    figures are below the floor."""
    done = run("--sqlite", str(_ledger(tmp_path, calls=10, no_calls=6)))
    assert done.returncode == 0, done.stderr
    out = done.stdout
    assert "process measurement, not a finding" in out
    assert "calls made (UP or DOWN): 10 of 16 mornings (62.5%)" in out
    assert "NO CALL by reason: small_gap=6" in out
    assert "graded calls: 10" in out and "LOOK" not in out


# ======================================================================= S6
def test_the_premarket_report_projected_a_date_from_a_handful_of_mornings(tmp_path):
    """S6 (B12). A projected date from fewer than 10 sessions always carries its
    denominator and the caution; never a bare date. From 10 sessions the denominator stays
    and the caution goes."""
    few = run("--sqlite", str(_ledger(tmp_path, calls=3, no_calls=2)))
    lines = [x for x in few.stdout.splitlines() if "projected next look" in x]
    assert len(lines) == 1, few.stdout
    assert re.fullmatch(
        r"\s*projected next look: \d{4}-\d{2}-\d{2} \(from 3 calls in 5 sessions; "
        r"a rate from fewer than 10 sessions is not a basis for a date\)", lines[0]), lines
    many = run("--sqlite", str(_ledger(tmp_path / "many", calls=8, no_calls=4)))
    line = next(x for x in many.stdout.splitlines() if "projected next look" in x)
    assert "(from 8 calls in 12 sessions)" in line and "fewer than 10" not in line, line
    assert not re.search(r"projected next look: \d{4}-\d{2}-\d{2}\s*$", many.stdout, re.M)


def test_the_premarket_report_with_no_calls_projected_a_date(tmp_path):
    """No calls, no rate, no date: 'not computable', with the same denominator."""
    done = run("--sqlite", str(_ledger(tmp_path, calls=0, no_calls=3)))
    line = next(x for x in done.stdout.splitlines() if "projected next look" in x)
    assert "not computable (from 0 calls in 3 sessions" in line, line


# ======================================================================= S7
def test_the_premarket_report_wrote_a_file_or_reached_the_network(tmp_path):
    """S7. A run with HOME and the working directory empty leaves both empty, and the script
    imports no HTTP client, socket or process-spawning module."""
    home = tmp_path / "home"
    work = tmp_path / "work"
    home.mkdir()
    work.mkdir()
    ledger = _ledger(tmp_path / "led", calls=2)
    done = run("--sqlite", str(ledger), env={"HOME": str(home)}, cwd=work)
    assert done.returncode == 0, done.stderr
    assert list(home.iterdir()) == [] and list(work.iterdir()) == []
    tree = ast.parse(SCRIPT.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & {"httpx", "requests", "socket", "urllib3", "http", "aiohttp",
                           "subprocess", "ssl", "ftplib", "smtplib"}, imported
    forbidden_tbot = [m for m in
                      [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                       and n.module and n.module.startswith("tbot.")]
                      if m.startswith(("tbot.broker", "tbot.risk", "tbot.paper_trading.risk", "tbot.engine",
                                       "tbot.llm", "tbot.agents", "tbot.data."))]
    assert forbidden_tbot == []


# ======================================================================= S8
def test_the_premarket_report_needed_the_environment(tmp_path):
    """S8. A subprocess with an EMPTY environment exits 0 on a fixture ledger, and the
    source reads no variable."""
    done = run("--sqlite", str(_ledger(tmp_path, calls=2)), env={})
    assert done.returncode == 0, done.stderr
    assert "PRE-MARKET CALL REPORT" in done.stdout
    text = SCRIPT.read_text()
    assert "os.environ" not in text and "getenv" not in text
    assert "\nimport os" not in text


# ================================================================ more of the contract
def test_the_required_right_calls_were_typed_not_computed(tmp_path, monkeypatch, capsys):
    """The table is COMPUTED by the repository's own Wilson bound at this study's
    multiple-comparison count, not typed from the brief. Two proofs. (1) It matches the
    brief's measured 20/23, 27/32 and 35/41 and a recomputation. (2) The bound and the
    z-score are replaced inside the script by stand-ins whose answers are known by hand: a
    table typed into the script, or a z taken for a different k, cannot follow them -- and
    the printed report reads the same function, not a copy of it."""
    module = _load_script()
    z = _z_for(HYPOTHESES_TESTED)
    for n, base in ((30, 0.40), (45, 0.40), (60, 0.40), (30, 0.50), (45, 0.50), (60, 0.50)):
        got = module.needed_right_calls(n, base)
        assert _wilson_lower(got, n, z) > base >= _wilson_lower(got - 1, n, z)
    assert [module.needed_right_calls(n, 0.40) for n in pm.LOOKS] == [20, 27, 35]
    assert [module.needed_right_calls(n, 0.50) for n in pm.LOOKS] == [23, 32, 41]

    # Stand-ins: z = k / 100 and bound = right / n - z. With k = HYPOTHESES_TESTED = 6 the
    # bound clears a base b when right / n > b + 0.06, so at n = 30: base 0.40 -> 14 (13.8),
    # base 0.50 -> 17 (16.8). Neither number is anywhere in the real table.
    monkeypatch.setattr(module, "_z_for", lambda k: k / 100.0)
    monkeypatch.setattr(module, "_wilson_lower", lambda right, n, zz: right / n - zz)
    assert HYPOTHESES_TESTED == 6
    assert module.needed_right_calls(30, 0.40) == 14
    assert module.needed_right_calls(30, 0.50) == 17
    assert module.needed_right_calls(45, 0.40) == 21      # 20.7
    assert module.needed_right_calls(60, 0.50) == 34      # 33.6
    # ... and the printed report is built from it.
    assert module.main(["--sqlite", str(_ledger(tmp_path, calls=1))]) == 0
    out = capsys.readouterr().out
    assert "look at n=30: 14 to clear 40%; 17 to clear 50%" in out, out
    assert "look at n=45: 21 to clear 40%; 26 to clear 50%" in out, out
    assert "look at n=60: 28 to clear 40%; 34 to clear 50%" in out, out


def test_the_premarket_report_listed_every_morning(tmp_path):
    done = run("--sqlite", str(_ledger(tmp_path, calls=4, no_calls=3)), "--rows", "2")
    assert "LAST 2 MORNINGS (of 7 recorded)" in done.stdout
    zero = run("--sqlite", str(_ledger(tmp_path / "z", calls=1)), "--rows", "0")
    assert "LAST 0 MORNINGS (of 1 recorded)" in zero.stdout


def test_the_premarket_report_json_dropped_the_label(tmp_path):
    done = run("--sqlite", str(_ledger(tmp_path, calls=3, no_calls=2)), "--json", "--rows", "3")
    assert done.returncode == 0, done.stderr
    body = json.loads(done.stdout)
    assert body["watch_only"] == "Never places, sizes or blocks a trade."
    assert body["graded_calls"] == 3 and len(body["rows"]) == 3
    assert body["process"]["label"] == "process measurement, not a finding"
    assert body["process"]["projection_caveat"].startswith("a rate from fewer than 10")
    assert body["process"]["projection_basis"] == {"calls": 3, "sessions": 5}


def test_the_premarket_report_usage_error_was_exit_zero(tmp_path):
    assert run("--no-such-flag").returncode == 2
    assert run("--rows", "-1").returncode == 2


def test_the_premarket_report_default_ledger_is_the_live_one():
    """The report must read the file the bot writes. The bot's own config derives the
    ledger's path (``data_dir`` / ``tbot.sqlite3``); the report's default is compared with
    THAT, so renaming either side, or pointing the report at another directory, fails."""
    from tbot.config import load_config
    module = _load_script()
    live = pathlib.Path(load_config(env={})["sqlite_path"])
    assert module.default_sqlite() == live
    assert live.name == "tbot.sqlite3"
