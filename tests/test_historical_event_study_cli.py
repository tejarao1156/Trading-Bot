"""``scripts/historical_event_study.py``: idempotent, quiet, read-only, and honest in print.

The CLI is run in-process (``main(argv, now=..., events=...)``) over a synthetic cache
directory, so the fast tests never read the operator's real tape; one test runs the
script as a subprocess to prove the entry point itself. The repository path contains a
colon, so no test relies on PYTHONPATH: the script inserts its own ``src`` and the
subprocess uses ``sys.executable``.
"""

from __future__ import annotations

import builtins
import importlib.util
import io
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from tbot.research import event_calendar as cal
from tbot.research import event_study as es
from tests.test_event_synthetic_tape import at, make_event, make_tape, trading_days, write_cache

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "historical_event_study.py"
SATURDAY = es.dt.datetime(2026, 10, 3, 12, 0, tzinfo=es.ET)
MONDAY_AT_11 = es.dt.datetime(2026, 10, 5, 11, 0, tzinfo=es.ET)
DAYS = trading_days(es.dt.date(2023, 1, 3), es.dt.date(2023, 12, 29))[:170]


def _load_script():
    spec = importlib.util.spec_from_file_location("historical_event_study_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cli = _load_script()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A synthetic cache and 34 jumping events inside it."""
    base = tmp_path_factory.mktemp("event_study_world")
    events, jumps = [], {}
    for n, i in enumerate(range(60, 60 + 3 * 34, 3)):
        events.append(make_event("cpi", DAYS[i], "10:00"))
        jumps[at(DAYS[i], 10, 0)] = 40.0 if n % 2 else -40.0
    tape = make_tape(DAYS, jumps=jumps)
    cache = base / "cache"
    write_cache(cache, tape)
    return {"cache": cache, "events": tuple(events), "tape": tape}


def _run(world, out_dir: Path, *extra, now=SATURDAY, events="world"):
    argv = ["--cache-dir", str(world["cache"]), "--out", str(out_dir / "event_study.json"),
            *extra]
    return cli.main(argv, now=now, events=world["events"] if events == "world" else events)


def _snapshot(directory: Path) -> dict[str, tuple[int, int]]:
    return {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in directory.iterdir()}


# ------------------------------------------------------------------ idempotence
def test_an_unchanged_input_was_recomputed_every_night(world, tmp_path, capsys, monkeypatch):
    md = tmp_path / "EVENT-STUDY.md"
    assert _run(world, tmp_path, "--markdown", str(md)) == 0
    first = capsys.readouterr().out
    assert first.startswith("wrote ") and "UP TO DATE" not in first
    assert (tmp_path / "event_study.json").exists() and md.exists()
    before = _snapshot(tmp_path)

    def boom(*a, **k):
        raise AssertionError("an up-to-date input was recomputed")

    monkeypatch.setattr(es, "run_study", boom)
    monkeypatch.setattr(es, "load_tape", boom)
    assert _run(world, tmp_path, "--markdown", str(md)) == 0
    second = capsys.readouterr().out
    assert second.startswith("UP TO DATE")
    assert _snapshot(tmp_path) == before                 # nothing written, nothing left behind


def test_a_changed_calendar_or_tape_was_called_up_to_date(world, tmp_path, capsys):
    assert _run(world, tmp_path) == 0
    capsys.readouterr()
    fewer = world["events"][:-1]
    assert _run(world, tmp_path, events=fewer) == 0
    assert capsys.readouterr().out.startswith("wrote ")
    other_cache = tmp_path / "cache2"
    write_cache(other_cache, make_tape(DAYS[:80], seed=3))
    altered = {**world, "cache": other_cache}
    assert _run(altered, tmp_path, events=fewer) in (0, 4)
    assert capsys.readouterr().out.startswith("wrote ")


def test_the_json_fingerprint_follows_the_study_code(world, tmp_path, monkeypatch, capsys):
    assert _run(world, tmp_path) == 0
    capsys.readouterr()
    monkeypatch.setattr(es, "study_code_digest", lambda: "a different version of the study")
    assert _run(world, tmp_path) == 0
    assert capsys.readouterr().out.startswith("wrote ")


def test_a_deleted_markdown_stayed_deleted_on_an_up_to_date_run(world, tmp_path, capsys):
    md = tmp_path / "EVENT-STUDY.md"
    assert _run(world, tmp_path, "--markdown", str(md)) == 0
    text = md.read_text()
    md.unlink()
    capsys.readouterr()
    assert _run(world, tmp_path, "--markdown", str(md)) == 0
    out = capsys.readouterr().out
    assert out.startswith("UP TO DATE") and "re-rendered" in out
    assert md.read_text() == text


# ------------------------------------------------------------------ exit codes
def test_the_exit_codes_the_nightly_runner_will_map(world, tmp_path, capsys):
    """0 ran or UP TO DATE, 4 INSUFFICIENT, 5 inputs missing (3 refused in session)."""
    assert (cli.OK_EXIT, cli.INSUFFICIENT_EXIT, cli.INPUTS_MISSING_EXIT,
            cli.IN_SESSION_EXIT) == (0, 4, 5, 3)
    doc = cli.__doc__
    for phrase in ("0 the study ran, or the file was UP TO DATE", "3 refused, in session",
                   "4 INSUFFICIENT", "5 inputs missing"):
        assert phrase in doc
    # the real calendar over a tape that holds none of its dates: every row is outside the
    # tape, no test reaches the floor, the file is written and the code is 4
    assert _run(world, tmp_path, events=None) == 4
    out = capsys.readouterr().out
    assert "INSUFFICIENT" in out
    data = json.loads((tmp_path / "event_study.json").read_text())
    assert all(t["label"] == "INSUFFICIENT" for t in data["preregistered"]["tests"])
    assert all(b["minute_level"]["n"] < es.MIN_SAMPLE for b in data["kinds"].values())
    assert _run(world, tmp_path, events=None) == 0          # and now it is UP TO DATE: a result
    assert capsys.readouterr().out.startswith("UP TO DATE")


def test_a_missing_tape_was_treated_as_an_empty_one(world, tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    out = tmp_path / "out"
    assert cli.main(["--cache-dir", str(empty), "--out", str(out / "e.json")],
                    now=SATURDAY) == 5
    assert not out.exists()
    assert cli.main(["--cache-dir", str(tmp_path / "nowhere"), "--out", str(out / "e.json")],
                    now=SATURDAY) == 5
    assert "INPUTS MISSING" in capsys.readouterr().out and not out.exists()
    # no tape is "inputs missing" at any hour, never "refused in session" (which would hide it)
    assert cli.main(["--cache-dir", str(empty), "--out", str(out / "e.json")],
                    now=MONDAY_AT_11) == 5


def test_a_recompute_started_in_session(world, tmp_path, capsys):
    """09:30 to 16:05 ET on a trading day is the bot's: refuse, read and write nothing."""
    assert _run(world, tmp_path, now=MONDAY_AT_11) == 3
    assert "REFUSED" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []
    assert _run(world, tmp_path, now=es.dt.datetime(2026, 10, 5, 16, 6, tzinfo=es.ET)) == 0
    capsys.readouterr()
    # an up-to-date file is reported in session too: that read only file sizes
    assert _run(world, tmp_path, now=MONDAY_AT_11) == 0
    assert capsys.readouterr().out.startswith("UP TO DATE")
    with pytest.raises(ValueError, match="timezone-aware"):
        cli.in_session(es.dt.datetime(2026, 10, 5, 11, 0))


def test_the_session_guard_follows_the_exchange_calendar():
    """Good Friday 2026 is a closure, not a session; 3 July 2026 is a closure too."""
    et = es.ET
    assert not cli.in_session(es.dt.datetime(2026, 4, 3, 11, 0, tzinfo=et))
    assert not cli.in_session(es.dt.datetime(2026, 7, 3, 11, 0, tzinfo=et))
    assert cli.in_session(es.dt.datetime(2026, 7, 2, 9, 30, tzinfo=et))
    assert not cli.in_session(es.dt.datetime(2026, 7, 2, 9, 29, tzinfo=et))
    assert cli.in_session(es.dt.datetime(2026, 7, 2, 16, 4, tzinfo=et))
    assert not cli.in_session(es.dt.datetime(2026, 7, 2, 16, 5, tzinfo=et))
    assert not cli.in_session(es.dt.datetime(2026, 10, 3, 11, 0, tzinfo=et))      # Saturday


def test_the_script_runs_as_a_subprocess(world, tmp_path):
    """The entry point itself, with the real calendar, over the synthetic tape."""
    out = tmp_path / "e.json"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--cache-dir", str(world["cache"]), "--out", str(out)],
        capture_output=True, text=True, timeout=300, cwd=tmp_path)
    assert proc.returncode in (0, 3, 4), proc.stdout + proc.stderr
    if proc.returncode != 3:           # 3 only when the suite itself runs inside a session
        assert out.exists() and json.loads(out.read_text())["schema"] == es.SCHEMA
    assert "Traceback" not in proc.stderr


# ------------------------------------------------------------------ read-only
FILES = (ROOT / "src/tbot/research/event_calendar.py", ROOT / "src/tbot/research/event_study.py",
         SCRIPT)
FORBIDDEN = (
    r"\bimport socket\b", r"\bfrom socket\b", r"urllib\.request", r"\bimport httpx\b",
    r"\bimport requests\b", r"http\.client", r"\bimport sqlite3\b", r"\bsmtplib\b",
    r"webull", r"TradeClient", r"os\.environ", r"getenv", r"dotenv", r"load_config",
    r"tbot\.storage", r"tbot\.broker", r"tbot\.engine", r"tbot\.llm", r"tbot\.agents",
    r"\.env\b", r"api[_-]?key", r"secret",
)


def test_the_study_opened_the_network_or_wrote_elsewhere_static():
    for path in FILES:
        text = path.read_text()
        code = re.sub(r'""".*?"""', "", text, flags=re.S)
        for pattern in FORBIDDEN:
            assert not re.search(pattern, code, flags=re.I), f"{path.name}: {pattern}"


def test_a_docstring_named_the_nightly_runner_as_a_caller_it_does_not_have():
    """The nightly runner's own guard counts any file that names it as its caller; the row
    that wires this tool in belongs to a later group, so no file here may name the runner."""
    for path in FILES:
        assert "nightly_learning" not in path.read_text(), path.name


def test_the_study_opened_the_network_or_wrote_elsewhere(world, tmp_path, monkeypatch):
    """A run with a guarded socket and a guarded filesystem: it writes its two outputs only."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    writes: list[str] = []

    def refuse(*a, **k):
        raise AssertionError("the study opened a network socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)

    real_open, real_io_open, real_os_open = builtins.open, io.open, os.open

    def note(path, mode="r"):
        # an int is a descriptor already opened (and noted) by mkstemp; only paths count
        if not isinstance(path, int) and any(c in str(mode) for c in "wax+"):
            writes.append(str(path))

    def guarded_open(file, mode="r", *a, **k):
        note(file, mode)
        return real_open(file, mode, *a, **k)

    def guarded_io_open(file, mode="r", *a, **k):
        note(file, mode)
        return real_io_open(file, mode, *a, **k)

    def guarded_os_open(path, flags, *a, **k):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            writes.append(str(path))
        return real_os_open(path, flags, *a, **k)

    real_replace = os.replace

    def guarded_replace(src, dst, *a, **k):
        writes.append(str(dst))
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_io_open)
    monkeypatch.setattr(os, "open", guarded_os_open)
    monkeypatch.setattr(os, "replace", guarded_replace)
    md = out_dir / "e.md"
    code = cli.main(["--cache-dir", str(world["cache"]), "--out", str(out_dir / "e.json"),
                     "--markdown", str(md)], now=SATURDAY, events=world["events"])
    assert code == 0
    assert writes, "the guard saw no write at all, so it is not guarding anything"
    stray = [w for w in writes if Path(w).resolve().parent != out_dir.resolve()]
    assert not stray, stray
    assert sorted(p.name for p in out_dir.iterdir()) == ["e.json", "e.md"]


def test_a_second_tape_reader_was_written():
    """The tape is read by ``opra_cache.iter_underlying_bars`` and by nothing else."""
    code = re.sub(r'""".*?"""', "", (ROOT / "src/tbot/research/event_study.py").read_text(),
                  flags=re.S)
    assert "iter_underlying_bars" in code and "underlying_slices" in code
    assert "csv." not in code and "import csv" not in code and "read_csv" not in code


def test_the_study_could_trade():
    """Nothing the study imports can place, cancel, amend or preview an order."""
    probe = (
        f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r})\n"
        "import tbot.research.event_study as es\n"
        "es.existing_windows()\n"
        "bad = sorted(m for m in sys.modules if m.startswith(('webull', 'tbot.broker', "
        "'tbot.engine', 'tbot.risk', 'tbot.storage', 'tbot.app', 'tbot.web', 'tbot.llm')))\n"
        "print(bad)\n")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                         timeout=180)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]", out.stdout


# ------------------------------------------------------------------ what a reader sees
@pytest.fixture(scope="module")
def rendered(world):
    result = es.run_study(world["tape"], world["events"], cal.ABSENT_EXPECTED,
                          cal.OTHER_ANNOUNCEMENTS, as_of=SATURDAY)
    return result, es.render_markdown(result)


def _tables(markdown: str) -> list[list[str]]:
    blocks, current = [], []
    for line in markdown.splitlines():
        if line.startswith("|"):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def test_the_report_mixed_two_tiers(rendered):
    """The provenance line sits above every table; no option price is anywhere."""
    result, md = rendered
    lines = md.splitlines()
    assert result["provenance"] == es.PROVENANCE
    tables = 0
    for i, line in enumerate(lines):
        if line.startswith("| ") and i + 1 < len(lines) and lines[i + 1].startswith("|---"):
            tables += 1
            above = "\n".join(lines[max(0, i - 4):i])
            assert f"Provenance: {es.PROVENANCE}" in above, f"table at line {i + 1}"
    assert tables >= 10
    body = re.sub(r"[^\n]*no option price anywhere[^\n]*", "", md)
    body += json.dumps({k: v for k, v in result.items() if k != "provenance"})
    for word in (r"\bbid\b", r"\bask\b", r"strike", r"implied", r"\bcalls?\b", r"\bputs?\b",
                 r"contract", r"\bdelta\b", r"\bgreeks?\b", r"\bpremium_usd\b"):
        assert not re.search(word, body.replace("not_a_recommendation", ""), re.I), word


def test_the_pipe_in_a_label_split_a_markdown_column(rendered):
    _, md = rendered
    assert "\\|r(15)\\|" in md
    for block in _tables(md):
        widths = {len(re.split(r"(?<!\\)\|", row.strip()[1:-1])) for row in block}
        assert len(widths) == 1, block[:3]


def test_a_comparison_with_the_existing_window_read_as_advice(rendered):
    """The facing-the-window sentences are measurements: no verb of recommendation."""
    _, md = rendered
    assert "Descriptions are not findings" in md
    advice = (r"\bshould\b", r"\brecommend(?!ation)", r"\bwe suggest\b", r"\bconsider\b",
              r"\bshorten", r"\blengthen", r"\bwiden", r"\bnarrow", r"\bextend",
              r"\breduce", r"\bprofit", r"\bbuy\b", r"\bsell\b", r"\bedge\b",
              r"\bsafe to\b")
    for pattern in advice:
        assert not re.search(pattern, md, re.I), pattern
    assert md.count("measured; not a recommendation") >= 5
    facing = [ln for ln in md.splitlines() if ln.startswith("Beside the window")]
    assert len(facing) == 5 and all(ln.rstrip().endswith("measured; not a recommendation.")
                                    for ln in facing)


def test_a_non_preregistered_table_was_not_labelled_as_one(rendered):
    """Only the family table is pre-registered; every other table says it is not."""
    _, md = rendered
    lines = md.splitlines()
    seen = 0
    for i, line in enumerate(lines):
        if line.startswith("| ") and i + 1 < len(lines) and lines[i + 1].startswith("|---"):
            above = "\n".join(lines[max(0, i - 5):i])
            if line.startswith("| id | test |"):
                assert "not pre-registered" not in above
            else:
                seen += 1
                assert "not pre-registered: description only" in above, line
    assert seen >= 10


def test_the_rendering_has_numbers_the_json_does_not():
    """Tables only from the JSON: an INSUFFICIENT cell prints its n and no figure."""
    cell = {"n": 7, "label": "INSUFFICIENT", "floor": 30}
    assert es._cell_row("|r(5)|", cell) == ["|r(5)|", 7, "INSUFFICIENT",
                                            "n 7 is below the floor of 30", "", "", ""]


def test_the_real_calendar_is_what_the_default_run_reads():
    assert len(cal.EVENTS) == 357
    assert Path.home() / ".trading-bot" / "event_study.json" == cli.DEFAULT_OUT
