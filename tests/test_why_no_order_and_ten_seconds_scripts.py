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


class _Hang:
    """A route value: the dashboard accepts the request and then does not answer for ``seconds``."""

    def __init__(self, seconds: float):
        self.seconds = seconds


class _Reply:
    """A route value: this status and this raw body (a 500 that still carries a well-formed JSON body)."""

    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body


class _Dashboard:
    """Serves ``routes`` (path -> JSON-able, a str sent raw, a ``_Reply`` or a ``_Hang``) and records every
    request it gets."""

    def __init__(self, routes: dict, *, raw: bool = False):
        self.requests: list[tuple[str, str]] = []
        self.release = threading.Event()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self):
                path = self.path.split("?")[0]
                outer.requests.append((self.command, path))
                if path not in routes:
                    self.send_response(404)
                    self.end_headers()
                    return
                value = routes[path]
                if isinstance(value, _Hang):
                    outer.release.wait(value.seconds)
                    return
                status = 200
                if isinstance(value, _Reply):
                    status, body = value.status, value.body
                else:
                    body = value if raw else json.dumps(value)
                data = body.encode()
                self.send_response(status)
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
        self.release.set()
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
@pytest.mark.parametrize("status", [500, 503, 404])
def test_an_error_status_with_a_json_body_was_printed_as_an_answer(name, status, tmp_path):
    """curl without ``-f`` hands back the body of a 5xx. A proxy or the dashboard's own error handler can send
    a well-formed JSON body (here, the real shape of every endpoint, heartbeat 5 s) with status 500: the view
    must call it no answer, not print a cheerful 'heartbeat: OK' from a response that said the request failed."""
    routes = {path: _Reply(status, json.dumps(body)) for path, body in _routes(5.0).items()}
    with _Dashboard(routes) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path))
    got = sections(name, proc.stdout)
    for number, gets in GETS_PER_SECTION[name].items():
        said = sum("NO ANSWER" in line for line in got[number])
        assert said == gets, f"{name} section {number}: {said}/{gets}\n{proc.stdout}"
    assert "heartbeat: OK" not in proc.stdout


@needs_tools
def test_an_empty_200_body_was_printed_as_an_answer(tmp_path):
    """``jq .`` accepts an empty input, so an empty 200 body passed the 'is it JSON' check and every section
    printed '(answered; nothing to list)' for a dashboard that answered nothing."""
    routes = {path: _Reply(200, "") for path in _routes()}
    with _Dashboard(routes) as dash:
        proc, _ = run(WHY, dash.url, log=_log_file(tmp_path))
    got = sections("why_no_order", proc.stdout)
    for number, gets in GETS_PER_SECTION["why_no_order"].items():
        said = sum("NO ANSWER" in line for line in got[number])
        assert said == gets, f"section {number}: {said}/{gets}\n{proc.stdout}"
    assert "answered; nothing to list" not in proc.stdout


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


# One sample line for every pattern each script's log section is documented to catch. The design (TEN-SEC)
# asked for ``webull_bars:`` and ``capability:`` by name; each is tested ALONE, in a log of its own, so a
# line another pattern would also catch cannot hide a pattern that was dropped from the grep.
LOG_PATTERNS = {
    "why_no_order": [
        "webull_chain: hot coverage 40% below the 90% floor",
        "webull_chain: no usable quotes",
        "webull_chain: parity drift",
        "webull_chain: measured delay 12 s",
        "3 consecutive timeouts; breaker open for 30 s",
        "bars fetch failed: timeout",
        "webull_bars: answered=1 delay=0.0 newest_1m=09:30",
        "capability: L2 limited by the chain",
        "opening drive: no contract passed the cost gate",
        "reconcile: venue holds one order the ledger does not",
        "VENUE HALTED after 3 timeouts",
        "webull is not answering",
        "ERROR something broke",
    ],
    "ten_seconds": [
        "webull_bars: answered=1 delay=0.0 newest_1m=09:30",
        "webull quotes: 52 usable of 1005",
        "webull_chain: hot coverage 40% below the 90% floor",
        "webull_chain: no quotable contract",
        "capability: L2 limited by the chain",
        "VENUE HALTED after 3 timeouts",
        "cycle truncated at the deadline",
        "opening drive: no contract passed the cost gate",
    ],
}


@needs_tools
@pytest.mark.parametrize("name,sample", [(n, line) for n, lines in sorted(LOG_PATTERNS.items()) for line in lines])
def test_a_log_pattern_the_design_asked_for_was_dropped_from_the_grep(name, sample, tmp_path):
    """Each documented pattern, alone in a log beside an unrelated line: the matching line is printed and the
    unrelated one is not. Removing ``capability:`` or ``webull_bars:`` from a script's grep fails here."""
    log = _log_file(tmp_path, f"2026-10-02 09:31:49 ET INFO {sample}\n2026-10-02 09:31:50 ET INFO all is well\n")
    with _Dashboard(_routes()) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=log)
    lines = sections(name, proc.stdout)[LOG_SECTION[name]]
    assert any(sample in x for x in lines), (sample, lines)
    assert not any("all is well" in x for x in lines), lines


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
@pytest.mark.parametrize("name,cap", [("ten_seconds", 5), ("why_no_order", 4)])
def test_a_hung_dashboard_held_the_ten_second_view_for_longer_than_it_claims(name, cap, tmp_path):
    """One endpoint (/api/status) accepts the request and then says nothing for 45 s while every other
    endpoint answers. The view must give up on that one section at its own curl cap, say NO ANSWER there, and
    still answer the rest: a hung host is not allowed to hold the operator's screen for the length of the hang.
    The bound is loose on purpose (the cap plus 15 s, for a machine under load) and still far under the hang."""
    routes = _routes()
    routes["/api/status"] = _Hang(45.0)
    with _Dashboard(routes) as dash:
        proc, took = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert took < cap + 15, f"{took:.1f} s: the hung endpoint held the view past its {cap} s cap"
    assert took >= cap - 0.5, f"{took:.1f} s: the hang was not reached (the test proves nothing)"
    got = sections(name, proc.stdout)
    assert sum("NO ANSWER" in x for x in got[1]) == 1, proc.stdout
    assert "heartbeat: OK" not in proc.stdout
    other = 2 if name == "why_no_order" else 3
    assert any(x.strip() and "NO ANSWER" not in x for x in got[other]), "the other sections still answered"


@needs_tools
def test_the_ten_second_view_took_longer_than_it_claims_against_a_responsive_dashboard(tmp_path):
    """'About 2 seconds' is a claim; against an instant dashboard the run is bounded, and each script
    names the cap it gives every curl (the hang itself is proved in the test above)."""
    with _Dashboard(_routes()) as dash:
        proc, took = run(TEN, dash.url, log=_log_file(tmp_path))
    assert proc.returncode == 0
    assert took < 4.0, f"{took:.1f} s against an instant dashboard"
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


# =========================================================================== what each section SAYS
# The tests above prove a section answers; these prove WHAT it says. A day on which the bot is troubled, with
# a value in every field that is distinct from every other, so a filter that drops or renames a field changes
# the screen and fails here. The screen is what the operator reads at 09:35 to learn why there was no order.
REFUSAL_1 = "L2 forbids opening: critical source down: webull_chain (confirmed 2x)"
REFUSAL_2 = "opening drive: no contract passed the cost gate"
REFUSAL_3 = "VENUE HALTED: sandbox read timeout"


def _troubled() -> dict:
    routes = _routes(142.5)
    routes["/api/status"] = {"live": True, "run_state": "degraded", "heartbeat_age_s": 142.5, "level": "L2",
                             "market_open": False, "dry_run": True, "profile": "paper", "extra_key": "x"}
    routes["/api/cycles"] = [
        {"at": "2026-10-02T09:32:49.500000-04:00", "level": "L2", "summary": "09:32:49 L2: cand 7",
         "elapsed_s": 13.7, "orders": 2,
         "errors": [REFUSAL_1, REFUSAL_2, REFUSAL_3, "unrelated noise"]},
        {"at": "2026-10-02T09:31:49.500000-04:00", "level": "L2", "summary": "09:31:49 L2: cand 5",
         "elapsed_s": None, "orders": 0, "errors": []}]
    routes["/api/opening_drive"] = {"available": True, "at": "2026-10-02T09:32:49-04:00", "in_window": False,
                                    "fires": False, "direction": "down", "move": -0.0031, "bar_age_s": 77.5,
                                    "why": "-0.31% is inside the +/-0.30% threshold", "ignored": "z"}
    routes["/api/health"] = [
        {"source": "webull_chain", "status": "dead", "critical": True, "consecutive_failures": 3,
         "effective_staleness_s": 412.5, "detail": "hot coverage 40% below the 90% floor"},
        {"source": "webull_bars", "status": "degraded", "critical": False, "consecutive_failures": 1,
         "effective_staleness_s": 95.0, "detail": "newest 1m bar is 3 minutes old"},
        {"source": "pr_newswire", "status": "stale", "critical": False, "consecutive_failures": 0,
         "effective_staleness_s": 2000, "detail": "no new release in 33 minutes"},
        {"source": "decoy_feed_not_listed", "status": "dead", "critical": False, "consecutive_failures": 9,
         "effective_staleness_s": 1, "detail": "decoy"}]
    routes["/api/webull"] = {"connected": False, "checked_age_s": 400.0, "halted": True,
                             "halt_reason": REFUSAL_3, "detail": "list_order_open timed out"}
    routes["/api/drawdown"] = {"paper_halts_off": True, "breached": True, "latched": True,
                               "consecutive_losses": {"armed": True, "latched": True}}
    routes["/api/account"] = {"cash": 123.45, "float_equity": 678.9, "reserve": 12.5, "friction_today": 3.25,
                              "friction_budget": 34.4, "paper_r7_off": True, "open_positions": 2,
                              "unlisted": 1}
    routes["/api/refusals"] = {
        "today": {"by_rule": {"NO_CANDIDATE": 3, "R17_EVENT_BLACKOUT": 2}}, "writer": {"silent": True},
        "recent": [{"as_of": "2026-10-02T13:32:49+00:00", "rule_code": "CALENDAR_STALE", "detail": "noise"},
                   {"as_of": "2026-10-02T13:32:49+00:00", "rule_code": "NO_CANDIDATE", "detail": "sentence one"},
                   {"as_of": "2026-10-02T13:31:49+00:00", "rule_code": "R17_EVENT_BLACKOUT", "detail": "sentence two"},
                   {"as_of": "2026-10-02T13:30:49+00:00", "rule_code": "R5_CASH", "detail": "sentence three"},
                   {"as_of": "2026-10-02T13:29:49+00:00", "rule_code": "R9_SPREAD", "detail": "sentence four"}]}
    return routes


def _view(name: str, tmp_path, routes: dict, log_text: str = "") -> dict[int, list[str]]:
    with _Dashboard(routes) as dash:
        proc, _ = run(SCRIPTS[name], dash.url, log=_log_file(tmp_path, log_text))
    assert proc.returncode == 0, proc.stderr
    got = sections(name, proc.stdout)
    for number, lines in got.items():
        if name == "why_no_order" and number == 8:        # pmset: host-specific, judged by its own test
            continue
        assert not any("NO ANSWER" in x for x in lines), (number, proc.stdout)
    return got


def _json_lines(lines: list[str]) -> list[dict]:
    return [json.loads(x) for x in lines if x.strip().startswith("{")]


@needs_tools
def test_the_why_no_order_view_dropped_a_field_it_exists_to_show(tmp_path):
    """Section by section, the exact fields the operator reads. Cutting a filter down (the refusal sentences
    out of section 2, the drive's fields out of section 3, a source out of section 4, the halt out of section 5)
    left every section answering and the suite green."""
    got = _view("why_no_order", tmp_path, _troubled())
    # 1: the process and the heartbeat verdict, with the number
    assert _json_lines(got[1]) == [{"live": True, "run_state": "degraded", "heartbeat_age_s": 142.5,
                                    "level": "L2", "market_open": False, "dry_run": True, "profile": "paper"}]
    assert any("heartbeat: STALE (142.5 s" in x for x in got[1])
    # 2: both cycles, with the level, elapsed time, order count and EVERY refusal sentence the engine wrote
    cycle_lines = [x.strip() for x in got[2] if x.strip()]
    assert cycle_lines == [
        f"09:32:49 -04:00 09:32:49 L2: cand 7 | elapsed 13s | orders 2 | errors: "
        f"{REFUSAL_1} || {REFUSAL_2} || {REFUSAL_3} || unrelated noise",
        "09:31:49 -04:00 09:31:49 L2: cand 5 | elapsed unknown | orders 0 | errors:"]
    # 3: the drive's reading and its reason
    assert _json_lines(got[3]) == [{"available": True, "at": "09:32:49 -04:00", "in_window": False,
                                    "fires": False, "direction": "down", "move": -0.0031, "bar_age_s": 77.5,
                                    "why": "-0.31% is inside the +/-0.30% threshold"}]
    # 4: the three sources that decide the ladder, with status, criticality, failures, staleness and detail
    health = [x.strip() for x in got[4] if x.strip()]
    assert health == [
        "webull_chain: dead | critical true | failures 3 | staleness 412.5 s | hot coverage 40% below the 90% floor",
        "webull_bars: degraded | critical false | failures 1 | staleness 95.0 s | newest 1m bar is 3 minutes old",
        "pr_newswire: stale | critical false | failures 0 | staleness 2000 s | no new release in 33 minutes"]
    # 5: venue and halt (with its reason), drawdown and streak latches, and the whole account line
    venue, drawdown, account = _json_lines(got[5])
    assert venue == {"connected": False, "checked_age_s": 400.0, "halted": True, "halt_reason": REFUSAL_3}
    # PAPER-LOSS-HALTS-OFF (18 Nov 2026): a latch that is "armed" while the halts are OFF on paper
    # halts nothing, and the account's friction budget is not enforced on a long_term buy; a view
    # that dropped either flag read like a shut desk (item-5 review, fix 3).
    assert drawdown == {"paper_halts_off": True, "drawdown_breached": True, "drawdown_latched": True,
                        "streak_armed": True, "streak_latched": True}
    assert account == {"cash": 123.45, "float_equity": 678.9, "reserve": 12.5, "friction_today": 3.25,
                       "friction_budget": 34.4, "paper_r7_off": True, "open_positions": 2}
    # 6: today's count by rule, whether the writer is silent, and the newest three refusal sentences
    refusals = [x.strip() for x in got[6] if x.strip()]
    assert refusals == [
        'today: {"NO_CANDIDATE":3,"R17_EVENT_BLACKOUT":2}  | writer silent: true',
        "13:32:49 +00:00 CALENDAR_STALE: noise",
        "13:32:49 +00:00 NO_CANDIDATE: sentence one",
        "13:31:49 +00:00 R17_EVENT_BLACKOUT: sentence two"]


@needs_tools
def test_the_ten_second_view_dropped_a_field_it_exists_to_show(tmp_path):
    got = _view("ten_seconds", tmp_path, _troubled())
    assert next(x.strip() for x in got[1] if x.strip()) =="run_state: degraded | level: L2 | market_open: False"
    assert any("heartbeat: STALE (142.5 s" in x for x in got[1])
    assert [x.strip() for x in got[2] if x.strip()] == [
        "at: 2026-10-02T09:32:49-04:00 | fires: False | move: -0.0031",
        "why: -0.31% is inside the +/-0.30% threshold"]
    # the cycles: level, orders, seconds taken, and only the drive-relevant reasons (not 'unrelated noise')
    cycles = [x.strip() for x in got[3] if x.strip()]
    assert cycles == [f"09:32:49 L2: cand 7 | orders 2 | 13.7 s | {REFUSAL_1}; {REFUSAL_2}; {REFUSAL_3}",
                      "09:31:49 L2: cand 5 | orders 0 | unknown s | -"]
    venue = [x.strip() for x in got[4] if x.strip()]
    assert venue[0] == f"venue connected: False | halted: True | {REFUSAL_3}"
    # the refusal log without the calendar noise: Eastern times, rule codes, sentences
    assert venue[1:] == ["Fri 09:32:49 NO_CANDIDATE sentence one",
                         "Fri 09:31:49 R17_EVENT_BLACKOUT sentence two",
                         "Fri 09:30:49 R5_CASH sentence three",
                         "Fri 09:29:49 R9_SPREAD sentence four"]
