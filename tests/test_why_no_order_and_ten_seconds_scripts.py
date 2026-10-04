"""``scripts/why_no_order.sh`` and ``scripts/ten_seconds.sh``: the operator's two read-only views.

Design: ``docs/audit/research/monday-rehearsal.md`` section 6, row TEN-SEC. Both scripts lived in a
git-ignored scratch folder, hard-coded one machine's path, and printed NOTHING when a section's curl
failed, so a dead dashboard looked like a quiet, healthy one. Every test below is named after the
mistake it guards and was mutation proven (the defect reinstated, the named test watched to fail).

The scripts run in a SUBPROCESS against a throw-away HTTP server on 127.0.0.1 (``TBOT_BASE``): no
network, no live bot, no credential. ``TBOT_LOG`` points the log section at a file the test wrote.
"""
from __future__ import annotations

import http.server
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import threading
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = {
    "why_no_order": ROOT / "scripts" / "why_no_order.sh",
    "ten_seconds": ROOT / "scripts" / "ten_seconds.sh",
}
WHY, TEN = SCRIPTS["why_no_order"], SCRIPTS["ten_seconds"]

needs_tools = pytest.mark.skipif(
    shutil.which("jq") is None or shutil.which("curl") is None or shutil.which("python3") is None,
    reason="the scripts need curl, jq and python3 on PATH")

# The header that opens each section of each script, and how many GETs the section makes (each must
# answer for itself: section 5 of why_no_order asks three questions and prints three answers).
WHY_HEADER = re.compile(r"^-- (\d) ")
TEN_HEADER = re.compile(r"^== (\d)\. ")
GETS_PER_SECTION = {
    "why_no_order": {1: 1, 2: 1, 3: 1, 4: 1, 5: 3, 6: 1},
    "ten_seconds": {1: 1, 2: 1, 3: 1, 4: 2},
}
HEADERS = {"why_no_order": WHY_HEADER, "ten_seconds": TEN_HEADER}
LOG_SECTION = {"why_no_order": 7, "ten_seconds": 5}     # judged by its own test (a file, not a dashboard)


# --------------------------------------------------------------------------- a fake dashboard
def _status(heartbeat) -> dict:
    return {"live": True, "run_state": "live", "heartbeat_age_s": heartbeat, "level": "L3",
            "market_open": True, "dry_run": False, "profile": "paper"}


def _cycles() -> list:
    return [{"at": "2026-10-02T09:31:49.100000-04:00", "level": "L3", "summary": "09:31:49 L3: cand 4",
             "elapsed_s": 3.4, "orders": 0,
             "errors": ["opening drive: no contract passed the cost gate", "unrelated noise"]},
            {"at": "2026-10-02T09:30:49.100000-04:00", "level": "L3", "summary": "09:30:49 L3: cand 0",
             "elapsed_s": 2.1, "orders": 0, "errors": []}]


def _routes(heartbeat=35.3) -> dict:
    return {
        "/api/status": _status(heartbeat),
        "/api/cycles": _cycles(),
        "/api/opening_drive": {"available": True, "at": "2026-10-02T09:31:49-04:00", "in_window": True,
                               "fires": True, "direction": "up", "move": 0.0041, "bar_age_s": 12.0,
                               "why": "move +0.41% over 3 bars"},
        "/api/health": [{"source": "webull_chain", "status": "healthy", "critical": True,
                         "consecutive_failures": 0, "effective_staleness_s": 14.2, "detail": "ok"},
                        {"source": "webull_bars", "status": "healthy", "critical": False,
                         "consecutive_failures": 0, "effective_staleness_s": 31.0, "detail": "ok"}],
        "/api/webull": {"connected": True, "checked_age_s": 40.0, "halted": False, "halt_reason": None,
                        "detail": "list_order_open answered"},
        "/api/drawdown": {"breached": False, "latched": False,
                          "consecutive_losses": {"armed": False, "latched": False}},
        "/api/account": {"cash": 864.19, "float_equity": 689.08, "reserve": 175.1, "friction_today": 0.0,
                         "friction_budget": 34.4, "open_positions": 0},
        "/api/refusals": {"today": {"by_rule": {"NO_CANDIDATE": 3}}, "writer": {"silent": False},
                          "recent": [
                              {"as_of": "2026-10-02T13:31:49+00:00", "rule_code": "CALENDAR_STALE",
                               "detail": "calendar noise"},
                              {"as_of": "2026-10-02T13:31:49+00:00", "rule_code": "NO_CANDIDATE",
                               "detail": "no contract in the delta band"}]},
    }


class _Dashboard:
    """Serves ``routes`` (path -> JSON-able, or a str sent raw) and records every request it gets."""

    def __init__(self, routes: dict, *, raw: bool = False):
        self.requests: list[tuple[str, str]] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self):
                path = self.path.split("?")[0]
                outer.requests.append((self.command, path))
                if path not in routes:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = routes[path] if raw else json.dumps(routes[path])
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _answer

            def log_message(self, *a):  # silence
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def _dead_url() -> str:
    """A loopback port nothing listens on (bound and released a moment ago)."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def run(script: pathlib.Path, base: str, *, log: pathlib.Path | None = None, extra_env: dict | None = None,
        cwd: pathlib.Path | None = None):
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "TBOT_BASE": base,
           "TBOT_LOG": str(log) if log else "/nonexistent/tbot.err.log"}
    env.update(extra_env or {})
    started = time.monotonic()
    proc = subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env, cwd=cwd,
                          timeout=120, check=False)
    return proc, time.monotonic() - started


def sections(name: str, text: str) -> dict[int, list[str]]:
    """The output split on the script's own section headers: {section number: its lines}."""
    out: dict[int, list[str]] = {}
    current = None
    for line in text.splitlines():
        m = HEADERS[name].match(line)
        if m:
            current = int(m.group(1))
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return out


def _log_file(tmp_path: pathlib.Path, text: str = "") -> pathlib.Path:
    p = tmp_path / "tbot.err.log"
    p.write_text(text)
    return p


# =========================================================================== no answer is said aloud
@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_section_with_no_answer_printed_nothing_and_looked_like_success(name, tmp_path):
    """Only section 1 said NO ANSWER; sections 2-6 printed nothing, so a dead dashboard read as a quiet
    one. With nothing listening, EVERY section that asks the dashboard says NO ANSWER once per question."""
    proc, _ = run(SCRIPTS[name], _dead_url(), log=_log_file(tmp_path))
    assert proc.returncode == 0, proc.stderr
    got = sections(name, proc.stdout)
    assert set(GETS_PER_SECTION[name]) <= set(got), proc.stdout
    for number, gets in GETS_PER_SECTION[name].items():
        said = sum("NO ANSWER" in line for line in got[number])
        assert said == gets, f"{name} section {number}: {said} NO ANSWER lines for {gets} questions\n{proc.stdout}"


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_200_that_was_not_json_was_printed_as_nothing(name, tmp_path):
    """An HTML error page with status 200 (a proxy, a captive portal) parsed to nothing and printed
    nothing. Not JSON is no answer, in every section, including the python3 parse step."""
    routes = {f"/api/{p}": "<html>502 bad gateway</html>"
              for p in ("status", "cycles", "opening_drive", "health", "webull", "drawdown", "account", "refusals")}
    with _Dashboard(routes, raw=True) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path))
    got = sections(name, proc.stdout)
    for number, gets in GETS_PER_SECTION[name].items():
        said = sum("NO ANSWER" in line for line in got[number])
        assert said == gets, f"{name} section {number}: {said}/{gets}\n{proc.stdout}"
    assert "Traceback" not in proc.stdout + proc.stderr


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_an_answer_of_the_wrong_shape_printed_a_traceback_or_a_blank(name, tmp_path):
    """JSON that is not the shape the section reads (an object where a list was expected) must say NO
    ANSWER for that section, not a Python traceback and not a blank."""
    routes = _routes()
    routes["/api/cycles"] = {"detail": "not a list"}
    with _Dashboard(routes) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path))
    got = sections(name, proc.stdout)
    cycles_section = 2 if name == "why_no_order" else 3
    assert any("NO ANSWER" in line for line in got[cycles_section]), proc.stdout
    assert "Traceback" not in proc.stdout + proc.stderr


@needs_tools
def test_the_refusal_parse_of_ten_seconds_had_no_fallback(tmp_path):
    """Section 3 of the original parsed /api/refusals with no ``|| echo``. A refusals body the parser
    cannot read (a list where an object is read) says NO ANSWER on its own line."""
    routes = _routes()
    routes["/api/refusals"] = []
    with _Dashboard(routes) as dash:
        proc, _ = run(TEN, dash.url, log=_log_file(tmp_path))
    venue_and_refusals = sections("ten_seconds", proc.stdout)[4]
    assert sum("NO ANSWER" in line for line in venue_and_refusals) == 1, proc.stdout
    assert any("venue connected" in line for line in venue_and_refusals), "the venue line still prints"


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_quiet_log_or_a_missing_log_looked_the_same(name, tmp_path):
    """The log section printed nothing for a missing file and nothing for a file with no matches. A
    missing log is NO ANSWER; a log with no matching line says so; a matching line is printed."""
    section = LOG_SECTION[name]
    with _Dashboard(_routes()) as dash:
        missing, _ = run(SCRIPTS[name], dash.url, log=tmp_path / "does-not-exist.log")
        quiet, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path, "2026-10-02 09:31 ET INFO all is well\n"))
        loud_log = tmp_path / "loud.log"
        loud_log.write_text("2026-10-02 09:31:49 ET INFO webull_bars: bars fetch failed: timeout\n"
                            "2026-10-02 09:31:50 ET ERROR VENUE HALTED\n")
        loud, _ = run(SCRIPTS[name], dash.url, log=loud_log)
    assert any("NO ANSWER" in x for x in sections(name, missing.stdout)[section])
    quiet_lines = sections(name, quiet.stdout)[section]
    assert not any("NO ANSWER" in x for x in quiet_lines)
    assert any("no matching" in x.lower() for x in quiet_lines), quiet_lines
    assert any("VENUE HALTED" in x for x in sections(name, loud.stdout)[section])


# =========================================================================== the heartbeat verdict
def _heartbeat_line(name: str, heartbeat, tmp_path) -> str:
    with _Dashboard(_routes(heartbeat)) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path))
    assert proc.returncode == 0, proc.stderr
    lines = [x for x in proc.stdout.splitlines() if "heartbeat:" in x]
    assert len(lines) == 1, proc.stdout
    return lines[0]


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
@pytest.mark.parametrize("heartbeat", [0, 35.3, 100, 100.0])
def test_a_fresh_heartbeat_reads_ok(name, heartbeat, tmp_path):
    line = _heartbeat_line(name, heartbeat, tmp_path)
    assert " OK" in line and "STALE" not in line and "NO HEARTBEAT" not in line, line


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
@pytest.mark.parametrize("heartbeat,shown", [(100.1, "100.1"), (101, "101"), (140, "140"), (4000.5, "4000.5")])
def test_a_heartbeat_over_100_seconds_read_ok(name, heartbeat, shown, tmp_path):
    """A stalled bot is named STALE, with the number, before the 300 s supervisor acts."""
    line = _heartbeat_line(name, heartbeat, tmp_path)
    assert "STALE" in line and shown in line and " OK" not in line, line


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
@pytest.mark.parametrize("heartbeat", [None, "n/a", True])
def test_a_null_heartbeat_was_read_as_zero_and_a_stalled_bot_looked_alive(name, heartbeat, tmp_path):
    """jq orders null below every number, so ``null <= 100`` is true: an absent heartbeat read as fresh.
    Unknown is not zero (CLAUDE.md section 2): null, a string or a bool is NO HEARTBEAT."""
    line = _heartbeat_line(name, heartbeat, tmp_path)
    assert "NO HEARTBEAT" in line and " OK" not in line, line


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_status_with_no_heartbeat_key_read_as_alive(name, tmp_path):
    routes = _routes()
    del routes["/api/status"]["heartbeat_age_s"]
    with _Dashboard(routes) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path))
    line = [x for x in proc.stdout.splitlines() if "heartbeat:" in x]
    assert len(line) == 1 and "NO HEARTBEAT" in line[0], proc.stdout


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_the_heartbeat_limit_sat_above_the_supervisors_own_timeout(name):
    """100 s must be BELOW the 300 s watchdog (app.WATCHDOG_TIMEOUT_S), or the supervisor acts before the
    operator's view says anything is wrong."""
    from tbot.app import WATCHDOG_TIMEOUT_S

    m = re.search(r"^HEARTBEAT_LIMIT_S=(\d+(?:\.\d+)?)\s*$", SCRIPTS[name].read_text(), re.M)
    assert m, "the limit is a named constant at the top of the script"
    assert float(m.group(1)) == 100.0
    assert float(m.group(1)) < WATCHDOG_TIMEOUT_S


# =========================================================================== read-only
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_view_script_could_write_or_act(name):
    """Source scan: every curl is a plain GET with a timeout; no write verb or flag, no redirect to a
    file, no command that changes a process, a file or the system."""
    text = SCRIPTS[name].read_text()
    code = "\n".join(re.sub(r"(^|\s)#.*$", "", ln) for ln in text.splitlines())
    curls = re.findall(r"\bcurl\b[^\n|]*", code)
    assert curls, "the script asks the dashboard"
    for call in curls:
        assert not re.search(r"(^|\s)(-X|--request|-d|--data\S*|-F|--form|-T|--upload-file|-o|--output|-O|"
                             r"--json|-u|--user|-H|--header|-b|--cookie)\b", call), call
        m = re.search(r"-m\s+\$?\{?(\d+|T)\}?", call)
        assert m, f"no timeout on: {call}"
    assert not re.search(r"\b(POST|PUT|DELETE|PATCH)\b", code)
    stripped = re.sub(r"2>&1|\d?>\s*/dev/null", "", code)
    assert ">" not in stripped, "a redirect to something other than /dev/null"
    banned = r"\b(kill|pkill|launchctl|rm|mv|cp|tee|touch|mkdir|chmod|chown|dd|sudo|sed\s+-i|ssh|scp|nc)\b"
    assert not re.search(banned, code), re.search(banned, code)


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_view_script_sent_something_other_than_a_get(name, tmp_path):
    """Runtime proof, not only a scan: a full run sends only GETs, and only to /api paths the dashboard
    serves."""
    with _Dashboard(_routes()) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path))
    assert proc.returncode == 0
    assert dash.requests, "the script asked nothing"
    assert {m for m, _ in dash.requests} == {"GET"}
    assert {p for _, p in dash.requests} <= set(_routes())


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_read_an_endpoint_the_dashboard_retired(name):
    """Every /api path a script reads is still a route in web/api.py (UI-7 retired /api/closed and
    /api/rejections; a script left reading one prints a 404 as 'nothing')."""
    api = (ROOT / "src" / "tbot" / "web" / "api.py").read_text()
    routes = set(re.findall(r'@app\.get\("(/api/[a-z_]+)"', api))
    named = set(re.findall(r"/api/[a-z_]+", SCRIPTS[name].read_text()))
    assert named, "the script names no endpoint"
    assert named <= routes, f"{sorted(named - routes)} is not served by web/api.py"


# =========================================================================== portability
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_named_one_machines_home_directory(name):
    text = SCRIPTS[name].read_text()
    assert "/Users/" not in text and "/home/" not in text
    assert "tejarao" not in text.lower()
    assert text.startswith("#!/bin/bash\n"), "one shell for both scripts, present on every host"
    assert "127.0.0.1:8787" in text and "localhost" not in text
    assert "TBOT_BASE" in text and "TBOT_LOG" in text


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_did_not_document_its_one_command(name):
    head = "\n".join(SCRIPTS[name].read_text().splitlines()[:25])
    assert f"bash scripts/{name}.sh" in head
    assert "host-specific" in SCRIPTS["why_no_order"].read_text()
    assert os.stat(SCRIPTS[name]).st_mode & stat.S_IXUSR, "committed executable"


@needs_tools
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_the_log_path_followed_the_authors_checkout_not_the_readers(name, tmp_path):
    """The default log is <script dir>/../logs/tbot.err.log. Copy the script into a tree of its own, run it
    from a different directory with no TBOT_LOG, and it reads THAT tree's log."""
    tree = tmp_path / "somewhere" / "else"
    (tree / "scripts").mkdir(parents=True)
    (tree / "logs").mkdir()
    shutil.copy(SCRIPTS[name], tree / "scripts" / SCRIPTS[name].name)
    (tree / "logs" / "tbot.err.log").write_text("2026-10-02 09:31:50 ET ERROR VENUE HALTED marker-from-the-copy\n")
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "TBOT_BASE": _dead_url()}
    proc = subprocess.run(["bash", str(tree / "scripts" / SCRIPTS[name].name)], capture_output=True, text=True,
                          env=env, cwd=elsewhere, timeout=120, check=False)
    assert "marker-from-the-copy" in proc.stdout, proc.stdout


@needs_tools
def test_tbot_log_overrides_the_derived_path(tmp_path):
    other = tmp_path / "elsewhere.log"
    other.write_text("2026-10-02 09:31:50 ET ERROR VENUE HALTED override-marker\n")
    proc, _ = run(WHY, _dead_url(), log=other)
    assert "override-marker" in proc.stdout


@needs_tools
def test_the_pmset_read_ran_on_a_host_that_has_no_pmset(tmp_path):
    """Section 8 is macOS-only. On any other host it says NO ANSWER and never calls pmset (a fake pmset on
    PATH records a call if it happens)."""
    fake = tmp_path / "bin"
    fake.mkdir()
    marker = tmp_path / "pmset-was-called"
    (fake / "pmset").write_text(f"#!/bin/bash\necho called > {marker}\n")
    (fake / "pmset").chmod(0o755)
    env = {"TBOT_OS": "Linux", "PATH": f"{fake}:{os.environ['PATH']}"}
    proc, _ = run(WHY, _dead_url(), log=_log_file(tmp_path), extra_env=env)
    section8 = sections("why_no_order", proc.stdout)[8]
    assert any("NO ANSWER" in x and "macOS" in x for x in section8), section8
    assert not marker.exists()


# =========================================================================== speed and happy path
@needs_tools
def test_a_hung_dashboard_held_the_ten_second_view_for_longer_than_it_claims(tmp_path):
    """'About 2 seconds' is a claim; with a responsive dashboard the run is bounded, and every curl caps
    itself at 5 s so one hung endpoint cannot hold the view for long."""
    with _Dashboard(_routes()) as dash:
        proc, took = run(TEN, dash.url, log=_log_file(tmp_path))
    assert proc.returncode == 0
    assert took < 4.0, f"{took:.1f} s against an instant dashboard"
    for call in re.findall(r"\bcurl\b[^\n|]*", TEN.read_text()):
        assert re.search(r"-m\s+\$?\{?(\d+|T)\}?", call)
    for script, cap in ((TEN, 5), (WHY, 4)):
        m = re.search(r"^T=(\d+)\s*$", script.read_text(), re.M)
        assert m and int(m.group(1)) == cap, f"{script.name} caps each curl at {cap} s"


@needs_tools
def test_the_ten_second_view_showed_the_calendar_noise_again(tmp_path):
    """Preserved from M3: CALENDAR_STALE rows are refusals that refused nothing and are hidden; the real
    refusal under them is shown."""
    with _Dashboard(_routes()) as dash:
        proc, _ = run(TEN, dash.url, log=_log_file(tmp_path))
    text = proc.stdout
    assert "CALENDAR_STALE" not in text
    assert "NO_CANDIDATE" in text and "no contract in the delta band" in text
    assert "fires: True" in text and "venue connected: True" in text


@needs_tools
def test_the_why_no_order_view_answers_every_section_when_the_dashboard_does(tmp_path):
    with _Dashboard(_routes()) as dash:
        proc, _ = run(WHY, dash.url, log=_log_file(tmp_path, "2026-10-02 09:31 ET INFO webull_bars: ok\n"))
    got = sections("why_no_order", proc.stdout)
    assert sorted(got) == [1, 2, 3, 4, 5, 6, 7, 8]
    for number in range(1, 7):
        assert not any("NO ANSWER" in x for x in got[number]), (number, got[number])
        assert any(x.strip() for x in got[number]), f"section {number} printed nothing"
    assert any("webull_chain" in x for x in got[4])
    assert any("09:31:49" in x for x in got[2])
    assert any("NO_CANDIDATE" in x for x in got[6])
