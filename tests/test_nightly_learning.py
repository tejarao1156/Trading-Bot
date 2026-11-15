"""The nightly learning runner (``scripts/nightly_learning.py``).

Every test here is named after a mistake, and each was proved by reinstating that
mistake and watching the named test fail. A test that passes both ways is
decoration and worse than none.

Nothing here touches the network, a broker, a model or the live ledger. The tools
are tiny fake scripts under ``tmp_path``; the clock is passed in; the ledger is a
temporary file built with the repository's own schema; the log is a few lines of
text in the bot's own format.

**What calls the runner today: nothing.** There is no durable scheduler. The
last test pins that statement to the repository, so it cannot go stale silently.
"""

from __future__ import annotations

import ast
import datetime as dt
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import socket
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from tbot.learning.money_confidence import FLOOR_DAYS
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tests.postmortem_support import golden
from tests.postmortem_wiring_support import trade_one

_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _ROOT / "scripts" / "nightly_learning.py"


def _load_script():
    """The script as a module, registered first so ``@dataclass`` can resolve it."""
    spec = importlib.util.spec_from_file_location("nightly_learning", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["nightly_learning"] = mod
    spec.loader.exec_module(mod)
    return mod


nl = _load_script()

DAY = dt.date(2026, 9, 28)                       # a Monday: a trading day
AFTER = dt.datetime(2026, 9, 28, 16, 20, tzinfo=ET)


def at(hh: int, mm: int, ss: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=ET)


# ------------------------------------------------------------------ builders
def fake_tool(tmp_path: Path, key: str, body: str, *, outcomes=None, timeout_s: float = 30.0,
              takes_date: bool = False):
    """A tool that records that it ran (one line in ``ran.log``) and then does ``body``."""
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir(exist_ok=True)
    ran = tmp_path / "ran.log"
    (tools_dir / f"{key}.py").write_text(
        "import os, sys, time\n"
        f"open({str(ran)!r}, 'a').write({key!r} + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n"
        + textwrap.dedent(body))
    return nl.Tool(key, f"Fake {key}", f"{key}.py", outcomes or {0: "ran"}, timeout_s,
                   takes_date=takes_date)


def absent_tool(key: str = "gone"):
    return nl.Tool(key, f"Fake {key}", f"{key}.py", {0: "ran"}, 5.0)


def ran_log(tmp_path: Path) -> list[str]:
    p = tmp_path / "ran.log"
    return p.read_text().splitlines() if p.exists() else []


PM_COLUMNS = ("trip_key, method_version, entry_order_id, exit_order_id, occ_symbol, quantity, "
              "venue, strategy, market_date, opened_at, closed_at, status, why, gross, fees, "
              "net, move_usd, volatility_usd, decay_usd, spread_usd, venue_fill_usd, "
              "unexplained_usd, computed_at")


def add_pm(conn, n: int, day: dt.date, *, venue: str | None = "webull", status: str = "complete",
           strategy: str | None = "opening_drive", net: float | None = -10.0,
           move: float | None = 0.0, vol: float | None = -1.0, decay: float | None = -8.0,
           spread: float | None = -1.0, fill: float | None = 0.0,
           unexplained: float | None = 0.0, fees: float = 0.12, why: list[str] | None = None):
    """One ``trade_postmortem`` row. A ``None`` leg is stored NULL: unknown, not zero."""
    from tbot.learning.postmortem import METHOD_VERSION
    conn.execute(
        f"INSERT INTO trade_postmortem ({PM_COLUMNS}) VALUES "
        "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f"e{n}>x{n}#0", METHOD_VERSION, f"e{n}", f"x{n}", "TSLA261002C00375000", 1, venue,
         strategy, day.isoformat(), f"{day}T14:00:00+00:00", f"{day}T15:00:00+00:00", status,
         json.dumps(why or []), net, fees, net, move, vol, decay, spread, fill, unexplained,
         f"{day}T21:00:00+00:00"))


def make_ledger(tmp_path: Path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


LOG_LINES = """\
2026-09-27 17:37:56 ET INFO    quote breaker open for 300s after 3 failures
2026-09-28 07:00:17 ET INFO    webull bars: mode=on reader=api.webull.com book=yes seed=from disk
2026-09-28 09:31:05 ET WARNING cycle error: no chain snapshot this cycle: nothing to open against
2026-09-28 09:31:40 ET WARNING cycle error: no chain snapshot this cycle: nothing to open against
2026-09-28 09:33:00 ET WARNING cycle error: no chain snapshot this cycle: nothing to open against
2026-09-28 10:15:09 ET WARNING cycle error: no chain snapshot this cycle: nothing to open against
2026-09-28 11:00:00 ET INFO    pyth breaker open for 300s after 3 failures
2026-09-28 11:06:00 ET INFO    pyth breaker open for 300s after 3 failures
2026-09-28 11:30:00 ET INFO    webull quotes: api.webull.com answered again; breaker closed
2026-09-29 09:31:00 ET WARNING cycle error: no chain snapshot this cycle: nothing to open against
"""


def make_log(tmp_path: Path, text: str = LOG_LINES) -> Path:
    p = tmp_path / "tbot.err.log"
    p.write_text(text)
    return p


class Night:
    """One call of ``main`` with everything injected, and the digest it wrote."""

    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.out = tmp_path / "out"

    def run(self, tools, *, now=AFTER, date=DAY, ledger=None, log=None, extra=(),
            scripts_dir=None):
        argv = ["--out", str(self.out), "--tools-out", str(self.tmp / "tools_out"),
                "--sqlite", str(ledger or self.tmp / "no-such-ledger.sqlite3"),
                "--log", str(log or self.tmp / "no-such.log"), *extra]
        if date is not None:
            argv += ["--date", date.isoformat()]
        return nl.main(argv, now=now, tools=tools,
                       scripts_dir=scripts_dir or self.tmp / "tools")

    def digest(self, day: dt.date = DAY) -> dict:
        return json.loads((self.out / f"{day}.json").read_text())

    def page(self, day: dt.date = DAY) -> str:
        return (self.out / f"{day}.md").read_text()


@pytest.fixture()
def night(tmp_path):
    (tmp_path / "tools").mkdir()
    return Night(tmp_path)


# =========================================================== the mistakes
def test_the_nightly_run_started_in_session_beside_the_live_bot(night, tmp_path):
    """CLAUDE.md: nothing runs 09:30 to 16:00 ET on a trading day (the live bot's CPU).

    Refused in session, on a day that was not a trading day, and for a session
    that had not finished. A refusal reads nothing, runs nothing and writes nothing.
    """
    tool = fake_tool(tmp_path, "t", "")
    for clock in (at(9, 30), at(9, 30, 1), at(10, 0), at(12, 30), at(15, 59, 59)):
        assert night.run([tool], now=clock) == nl.EXIT_IN_SESSION, clock
    # an early-close day (Fri 27 Nov 2026 closes at 13:00) is still protected until 16:00
    early = dt.date(2026, 11, 27)
    assert nl.session_for(early).close.hour == 13
    assert night.run([tool], now=at(14, 0, day=early), date=early) == nl.EXIT_IN_SESSION
    # the session has not finished
    assert night.run([tool], now=at(9, 29)) == nl.EXIT_SESSION_NOT_FINISHED
    # not a trading day: a Saturday, and July 3 2026 (a full closure, not a half day)
    for closed in (dt.date(2026, 9, 26), dt.date(2026, 7, 3)):
        assert nl.session_for(closed) is None
        assert night.run([tool], now=at(17, 0, day=dt.date(2026, 10, 5)), date=closed) \
            == nl.EXIT_NOT_A_TRADING_DAY, closed
    assert ran_log(tmp_path) == [], "a refused run still started a tool"
    assert not night.out.exists(), "a refused run wrote something"
    # a naive clock is an error, not a default to UTC
    assert night.run([tool], now=dt.datetime(2026, 9, 28, 17, 0)) == nl.EXIT_UNEXPECTED
    assert ran_log(tmp_path) == [] and not night.out.exists()
    # after the close it does run, and a Saturday run reports Friday's session
    assert night.run([tool], now=at(16, 0)) == 0
    sat = dt.datetime(2026, 9, 26, 12, 0, tzinfo=ET)
    assert night.run([tool], now=sat, date=None) == 0
    assert (night.out / "2026-09-25.json").exists()


def test_a_failing_tool_stopped_the_rest_of_the_night(night, tmp_path):
    """One tool that fails, one that hangs: the others still run, once each, in order."""
    failing = fake_tool(tmp_path, "failing", """
        print("Traceback (most recent call last):")
        print("  boom line 1")
        print("ValueError: the very last line")
        sys.exit(7)
        """)
    hanging = fake_tool(tmp_path, "hanging", f"""
        open({str(tmp_path / "hang.pid")!r}, 'w').write(str(os.getpid()))
        time.sleep(60)
        """, timeout_s=3.0)
    fine = fake_tool(tmp_path, "fine", 'print("all good")\n')
    insufficient = fake_tool(tmp_path, "insufficient", """
        print("verdict: INSUFFICIENT (n=3 of 30)")
        sys.exit(4)
        """, outcomes={0: "ran", 4: "INSUFFICIENT: below the sample floor"})
    code = night.run([failing, hanging, absent_tool(), fine, insufficient])

    assert code == nl.EXIT_TOOL_FAILED, "a failed tool must show in the exit code"
    assert [r.split()[0] for r in ran_log(tmp_path)] == ["failing", "hanging", "fine",
                                                         "insufficient"], \
        "a later tool did not run, or one ran twice (nothing is retried), or the order moved"
    tools = {t["key"]: t for t in night.digest()["tools"]}
    assert tools["failing"]["status"] == nl.FAILED
    assert tools["failing"]["tail"][-1] == "ValueError: the very last line"
    assert tools["failing"]["exit_code"] == 7
    assert tools["hanging"]["status"] == nl.TIMED_OUT
    assert tools["gone"]["status"] == nl.NOT_INSTALLED
    assert tools["fine"]["status"] == nl.OK
    # a documented result is a result, and INSUFFICIENT stays INSUFFICIENT
    assert tools["insufficient"]["status"] == nl.RAN
    assert tools["insufficient"]["reported_insufficient"] is True
    assert "INSUFFICIENT" in night.page()
    assert [t["key"] for t in night.digest()["tools"]] == [
        "failing", "hanging", "gone", "fine", "insufficient"]


def test_a_timed_out_tool_was_left_running(night, tmp_path):
    """A hung tool beside the live bot is killed, not abandoned."""
    hanging = fake_tool(tmp_path, "hanging", f"""
        open({str(tmp_path / "hang.pid")!r}, 'w').write(str(os.getpid()))
        time.sleep(60)
        """, timeout_s=3.0)
    night.run([hanging])
    pid = int((tmp_path / "hang.pid").read_text())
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
    assert not alive, "the timed-out tool is still running"


def test_the_exit_code_was_nonzero_though_every_installed_tool_ran(night, tmp_path):
    """0 only if every installed tool ran: a missing script is recorded, not a failure,
    and a tool exit code the tool does not document is a failure, not a guess."""
    fine = fake_tool(tmp_path, "fine", "")
    assert night.run([fine, absent_tool()]) == 0
    odd = fake_tool(tmp_path, "odd", "sys.exit(9)\n", outcomes={0: "ran", 4: "x"})
    assert night.run([fine, odd]) == nl.EXIT_TOOL_FAILED
    assert {t["key"]: t["status"] for t in night.digest()["tools"]}["odd"] == nl.FAILED


def test_the_runner_raised_instead_of_returning(night, tmp_path):
    """Never raises out of main: an unwritable output directory is a return code."""
    (tmp_path / "out").write_text("a file where the directory should be")
    fine = fake_tool(tmp_path, "fine", "")
    assert night.run([fine]) == nl.EXIT_UNEXPECTED
    assert nl.main(["--date", "not-a-date"], now=AFTER) == nl.EXIT_USAGE


def test_an_unmeasured_item_was_written_as_zero(night, tmp_path):
    """Unknown is not zero. With no ledger and no log nothing may read 0 or clean."""
    fine = fake_tool(tmp_path, "fine", "")
    assert night.run([fine]) == 0
    d, page = night.digest(), night.page()
    for section in (d["trades"], d["leg_totals"], d["explained_dates"],
                    d["money_confidence"], d["data_health"]):
        assert section["status"] == nl.NOT_MEASURED and section["reason"], section
        assert "count" not in section and "n_days" not in section
    assert d["postmortem_status_counts"]["status"] == nl.NOT_MEASURED
    assert d["money_confidence"].get("p") is None
    assert "breaker_openings" not in d["data_health"]
    assert page.count(nl.NOT_MEASURED) >= 4

    # a trade with an unknown leg: the leg stays unknown and is not summed as 0
    conn = make_ledger(tmp_path)
    add_pm(conn, 1, DAY, status="partial", fill=None, unexplained=None,
           why=["no book snapshot near the exit"])
    conn.close()
    night.run([fine], ledger=tmp_path / "tbot.sqlite3", log=make_log(tmp_path))
    d, page = night.digest(), night.page()
    item = d["trades"]["items"][0]
    assert item["legs"]["venue_fill_usd"] is None and item["legs"]["unexplained_usd"] is None
    assert item["legs"]["move_usd"] == 0.0, "a measured zero is still a zero"
    assert "no book snapshot near the exit" in item["legs_not_measured"]["venue_fill_usd"]
    line = next(ln for ln in page.splitlines() if "TSLA261002C00375000" in ln)
    assert f"venue fill {nl.NOT_MEASURED}" in line and f"unexplained {nl.NOT_MEASURED}" in line
    assert "venue fill +$0.00" not in line
    # a partial row cannot be summed: the total is unknown, not zero
    assert d["leg_totals"]["status"] == nl.NOT_MEASURED
    assert d["explained_dates"]["n_days"] == 0, "no complete row, so 0 explained dates (measured)"


def test_a_day_with_no_log_lines_reported_zero_breaker_openings(night, tmp_path):
    """A log that says nothing about a date is not a clean day."""
    fine = fake_tool(tmp_path, "fine", "")
    night.run([fine], log=make_log(tmp_path, "2026-09-27 10:00:00 ET INFO    other day\n"))
    health = night.digest()["data_health"]
    assert health["status"] == nl.NOT_MEASURED and "no line stamped 2026-09-28" in health["reason"]
    night.run([fine], log=tmp_path / "missing.log")
    assert night.digest()["data_health"]["status"] == nl.NOT_MEASURED


def test_the_log_health_notes_counted_another_days_lines(night, tmp_path):
    """Breaker openings, open-window minutes and the bars mode, for the one date only."""
    fine = fake_tool(tmp_path, "fine", "")
    night.run([fine], log=make_log(tmp_path))
    h = night.digest()["data_health"]
    assert h["breaker_openings"]["total"] == 2          # the 27th's opening is not today's
    assert h["breaker_openings"]["by_breaker"] == {"pyth": 2}
    assert h["breaker_openings"]["closings"] == 1
    assert h["no_chain_snapshot_minutes_at_open"]["which"] == ["09:31", "09:33"]  # 2 lines in 09:31
    assert h["no_chain_snapshot_minutes_at_open"]["minutes"] == 2
    assert h["no_chain_snapshot_minutes_all_day"] == 3
    assert h["webull_bars_mode"]["modes"] == {"on": 1}
    # a day with lines but no bars mode line says so, not "off"
    text = LOG_LINES.replace("webull bars: mode=on", "something else")
    night.run([fine], log=make_log(tmp_path, text))
    mode = night.digest()["data_health"]["webull_bars_mode"]
    assert mode["status"] == nl.NOT_MEASURED


def test_the_webull_host_breaker_opening_went_uncounted(night, tmp_path, caplog):
    """The breaker that blinded the 1 Oct open words its opening differently from pyth's.

    The log lines are not typed here: they are what the real reader writes when its
    chain breaker, its 429 fast path and its bars breaker open and close. A fixture
    typed from memory only proved the pyth wording (the 1 Oct digest said "pyth: 149"
    beside a Webull closing and no Webull opening).
    """
    import logging

    from tbot.data.webull_quotes import WebullQuotes

    class RateLimited(Exception):
        http_status = 429

    caplog.set_level(logging.INFO, logger="tbot.data.webull_quotes")
    chain = WebullQuotes(app_key="k", app_secret="s", endpoint="api.webull.com")
    for _ in range(3):
        chain._record_failure(RuntimeError("down"), 1)        # opens on the third
    chain._record_success()
    rate = WebullQuotes(app_key="k", app_secret="s", endpoint="api.webull.com")
    rate._record_failure(RateLimited("slow down"), 1)         # 429: opens on the first
    bars = WebullQuotes(app_key="k", app_secret="s", endpoint="api.webull.com")
    for _ in range(3):
        bars._record_bar_failure(RuntimeError("down"))
    bars._record_bar_success()
    lines = [f"{DAY} 09:30:{i:02d} ET {r.levelname:<7} {r.getMessage()}"
             for i, r in enumerate(caplog.records)]
    assert sum("not asking again" in ln for ln in lines) == 3, lines   # the real wording
    assert sum("breaker closed" in ln for ln in lines) == 2, lines
    lines.append(f"{DAY} 11:00:00 ET INFO    pyth breaker open for 300s after 3 failures")
    fine = fake_tool(tmp_path, "fine", "")
    night.run([fine], log=make_log(tmp_path, "\n".join(lines) + "\n"))
    b = night.digest()["data_health"]["breaker_openings"]
    assert b["by_breaker"] == {"webull quotes (api.webull.com)": 2,
                               "webull bars (api.webull.com)": 1, "pyth": 1}, b
    assert b["total"] == 4 and b["closings"] == 2
    assert "webull quotes (api.webull.com)" in night.page()   # and the page says so


def test_the_nightly_digest_stopped_counting_breaker_openings_caused_by_timeouts(
        night, tmp_path, caplog):
    """Group O-B words a run of timeouts "N consecutive timeouts", not "N consecutive
    failures". The digest's pattern only knew the second, so it silently dropped
    exactly the kind of opening that blinded the 1 Oct open (the suite stayed green
    because the other test feeds only RuntimeError and a 429).

    The lines come from the REAL reader, fed the SDK's own transport-failure shape
    (``SDK.HttpError`` wrapping "Read timed out"), for the chain and the bars."""
    import logging

    from tbot.data.webull_quotes import WebullQuotes

    class SdkTransportError(Exception):
        error_code = "SDK.HttpError"
        error_msg = ("HTTPSConnectionPool(host='api.webull.com', port=443): "
                     "Read timed out. (read timeout=2.0)")

    caplog.set_level(logging.INFO, logger="tbot.data.webull_quotes")
    chain = WebullQuotes(app_key="k", app_secret="s", endpoint="api.webull.com")
    for _ in range(3):
        chain._record_failure(SdkTransportError(), 1)
    bars = WebullQuotes(app_key="k", app_secret="s", endpoint="api.webull.com")
    for _ in range(3):
        bars._record_bar_failure(SdkTransportError())
    lines = [f"{DAY} 09:30:{i:02d} ET {r.levelname:<7} {r.getMessage()}"
             for i, r in enumerate(caplog.records)]
    assert sum("consecutive timeouts" in ln for ln in lines) == 2, lines
    fine = fake_tool(tmp_path, "fine", "")
    night.run([fine], log=make_log(tmp_path, "\n".join(lines) + "\n"))
    b = night.digest()["data_health"]["breaker_openings"]
    assert b["by_breaker"] == {"webull quotes (api.webull.com)": 1,
                               "webull bars (api.webull.com)": 1}, b
    assert b["total"] == 2


def test_the_digest_called_a_sample_below_the_floor_a_finding(night, tmp_path):
    """Thirty explained market dates, not 29. Below it: a description, never a finding."""
    fine = fake_tool(tmp_path, "fine", "")
    conn = make_ledger(tmp_path)
    for i in range(FLOOR_DAYS - 1):
        add_pm(conn, i, DAY - dt.timedelta(days=i))
    conn.close()
    night.run([fine], ledger=tmp_path / "tbot.sqlite3")
    ex = night.digest()["explained_dates"]
    assert ex["n_days"] == FLOOR_DAYS - 1 and ex["floor_days"] == FLOOR_DAYS
    assert ex["status"] == "insufficient" and ex["kind"] == "description"
    assert ex["needed"] == 1 and ex["lesson"] is None
    assert "not a finding" in ex["text"]
    assert any("Refusing to conclude" in c for c in night.digest()["conclusions"])
    assert "Refusing to conclude" in night.page()

    # one more explained date reaches the floor, and only then is there a finding
    conn = connect(tmp_path / "tbot.sqlite3")
    add_pm(conn, FLOOR_DAYS - 1, DAY - dt.timedelta(days=FLOOR_DAYS - 1))
    conn.close()
    night.run([fine], ledger=tmp_path / "tbot.sqlite3")
    ex = night.digest()["explained_dates"]
    assert ex["n_days"] == FLOOR_DAYS and ex["status"] == "sufficient"
    assert ex["kind"] == "finding" and "forecasts nothing" in ex["lesson"]
    assert not any("Refusing to conclude on where" in c for c in night.digest()["conclusions"])


def test_the_floor_was_retyped_in_the_nightly_runner():
    """The floor is imported from the repository's one definition, never a literal."""
    tree = ast.parse(_SCRIPT.read_text())
    imported = {a.name for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "FLOOR_DAYS" in imported
    clock_args = {id(a) for c in ast.walk(tree) if isinstance(c, ast.Call)
                  and isinstance(c.func, ast.Attribute) and c.func.attr == "time"
                  for a in c.args}          # dt.time(9, 30) is a clock time, not the floor
    literals = [n.value for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
                and not isinstance(n.value, bool) and id(n) not in clock_args]
    assert FLOOR_DAYS not in literals, "the floor of 30 is typed into the runner"
    assert nl.FLOOR_DAYS is FLOOR_DAYS or nl.FLOOR_DAYS == FLOOR_DAYS


def test_a_later_date_leaked_into_an_earlier_digest(night, tmp_path):
    """Point in time: the digest for a date reads only what had closed by then."""
    fine = fake_tool(tmp_path, "fine", "")
    conn = make_ledger(tmp_path)
    add_pm(conn, 1, DAY)
    add_pm(conn, 2, DAY + dt.timedelta(days=1), net=-99.0)
    trade_one(conn, suffix="1", n=0)            # a real round trip that closed on the 28th
    trade_one(conn, suffix="2", n=6)            # and one that closed on the 29th: not yet
    conn.close()
    night.run([fine], ledger=tmp_path / "tbot.sqlite3")
    d = night.digest()
    # money confidence reads round trips, not post-mortems: the 29th's must not be counted
    assert d["money_confidence"]["n_days"] == 1 and d["money_confidence"]["p"] is None
    assert d["explained_dates"]["n_days"] == 1
    assert d["leg_totals"]["n_trades"] == 1 and d["leg_totals"]["description"]["net"] == -10.0
    assert d["trades"]["count"] == 1


def test_the_simulator_was_blended_into_the_webull_digest(night, tmp_path):
    """Webull rows only; other venues are excluded and counted, in trades and totals."""
    fine = fake_tool(tmp_path, "fine", "")
    conn = make_ledger(tmp_path)
    add_pm(conn, 1, DAY, venue="webull")
    add_pm(conn, 2, DAY, venue="simulator", net=-500.0)
    add_pm(conn, 3, DAY, venue=None, net=-700.0)
    conn.close()
    night.run([fine], ledger=tmp_path / "tbot.sqlite3")
    d = night.digest()
    assert d["trades"]["count"] == 1
    assert d["trades"]["excluded_other_venue"] == {"simulator": 1, "no venue recorded": 1}
    assert d["leg_totals"]["n_trades"] == 1 and d["leg_totals"]["description"]["net"] == -10.0
    assert d["venue"] == "webull"


def test_a_closed_trade_with_no_postmortem_row_vanished_from_the_digest(night, tmp_path):
    """A real round trip the stage has not explained yet is listed, with its net."""
    fine = fake_tool(tmp_path, "fine", "")
    conn = make_ledger(tmp_path)
    trade_one(conn, suffix="1", n=0)
    conn.close()
    t = golden()[0]
    closed = dt.datetime.fromisoformat(t["exit_fill"]["at"]).astimezone(ET).date()
    night.run([fine], ledger=tmp_path / "tbot.sqlite3", date=closed,
              now=at(17, 0, day=closed + dt.timedelta(days=0)))
    d = night.digest(closed)
    assert d["trades"]["status"] == "measured" and d["trades"]["count"] == 0
    assert d["trades"]["closed_round_trips"] == 1
    assert len(d["trades"]["without_postmortem"]) == 1
    assert d["trades"]["without_postmortem"][0]["occ_symbol"] == t["occ_symbol"]
    # one trading day is not enough for a probability: unknown, not 0.5 or 0
    mc = d["money_confidence"]
    assert mc["p"] is None and mc["n_days"] == 1 and nl.NOT_MEASURED in mc["line"]


def test_the_nightly_runner_wrote_outside_its_own_directory(night, tmp_path, monkeypatch):
    """The runner writes ``<date>.json`` and ``<date>.md`` in its directory, and nothing else."""
    home = tmp_path / "home"
    home.mkdir()
    sys_tmp = tmp_path / "systmp"
    sys_tmp.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr("tempfile.tempdir", str(sys_tmp))
    conn = make_ledger(tmp_path)
    add_pm(conn, 1, DAY)
    conn.close()
    ledger, log = tmp_path / "tbot.sqlite3", make_log(tmp_path)
    fine = fake_tool(tmp_path, "fine", "")

    def tree():
        return {p for p in tmp_path.rglob("*") if p.is_file()
                and not p.name.endswith(("-shm", "-wal"))}   # sqlite's own sidecars of the input

    renames = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (renames.append((a, b)), real_replace(a, b))[1])
    before = tree()
    # default output directory (under the patched HOME), then an explicit one
    nl.main(["--sqlite", str(ledger), "--log", str(log), "--date", DAY.isoformat()],
            now=AFTER, tools=[fine], scripts_dir=tmp_path / "tools")
    default_dir = home / ".trading-bot" / "nightly"
    assert tree() - before == {default_dir / f"{DAY}.json", default_dir / f"{DAY}.md"} \
        | {tmp_path / "ran.log"}
    night.run([fine], ledger=ledger, log=log)
    assert {p.name for p in night.out.iterdir()} == {f"{DAY}.json", f"{DAY}.md"}
    created = tree() - before
    assert all(p.parent in (default_dir, night.out, tmp_path) for p in created), created
    assert renames and all(Path(a).parent == Path(b).parent for a, b in renames), renames


def test_the_nightly_runner_ran_twice_and_wrote_two_digests_for_one_date(night, tmp_path,
                                                                         monkeypatch):
    """Idempotent per date: a rerun replaces the same two files, and a failure leaves no temp."""
    fine = fake_tool(tmp_path, "fine", "")
    assert night.run([fine], now=at(16, 20)) == 0
    assert sorted(p.name for p in night.out.iterdir()) == [f"{DAY}.json", f"{DAY}.md"]
    first = night.digest()
    assert night.run([fine], now=at(18, 45)) == 0
    names = sorted(p.name for p in night.out.iterdir())
    assert names == [f"{DAY}.json", f"{DAY}.md"], names
    second = night.digest()
    assert second["generated_at"] != first["generated_at"], "the second run did not replace"
    assert second["generated_at"].startswith("2026-09-28T22:45")
    # a failure between the temp write and the rename leaves the old pair and no temp file
    old = (night.out / f"{DAY}.json").read_text()

    def boom(a, b):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    assert night.run([fine], now=at(19, 0)) == nl.EXIT_UNEXPECTED
    monkeypatch.undo()
    assert (night.out / f"{DAY}.json").read_text() == old
    assert sorted(p.name for p in night.out.iterdir()) == [f"{DAY}.json", f"{DAY}.md"]
    # another date is another pair
    assert night.run([fine], now=dt.datetime(2026, 9, 29, 17, 0, tzinfo=ET),
                     date=dt.date(2026, 9, 29)) == 0
    assert len(list(night.out.iterdir())) == 4


def test_the_nightly_runner_reached_a_network_or_a_trade_client(night, tmp_path, monkeypatch):
    """Nothing built from data keys may be able to trade, reach the network or write the ledger."""
    src = _SCRIPT.read_text()
    tree = ast.parse(src)
    modules = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules.update(f"{n.module}.{a.name}" for a in n.names)
    forbidden = ("tbot.broker", "tbot.app", "webull", "TradeClient", "requests", "httpx",
                 "urllib.request", "urllib3", "aiohttp", "http.client", "socket", "tbot.web",
                 "tbot.paper_trading.web", "tbot.llm")
    bad = sorted(m for m in modules if any(f in m for f in forbidden))
    assert not bad, f"the runner imports a path that can trade or reach the network: {bad}"
    assert "TradeClient" not in src

    # the whole import closure, in a fresh interpreter: no adapter that can place an order loads
    # (tbot.broker.base, the abstract types, is pulled in by money_confidence itself)
    probe = (
        "import importlib.util, sys, json\n"
        f"spec = importlib.util.spec_from_file_location('nl', {str(_SCRIPT)!r})\n"
        "m = importlib.util.module_from_spec(spec); sys.modules['nl'] = m; spec.loader.exec_module(m)\n"
        "print(json.dumps(sorted(k for k in sys.modules if k.split('.')[0] == 'webull' "
        "or k.startswith(('tbot.broker.webull', 'tbot.broker.registry', "
        "'tbot.broker.simulator', 'tbot.app', 'tbot.web')))))\n")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                         check=True, cwd=str(_ROOT)).stdout
    assert json.loads(out.strip().splitlines()[-1]) == [], out

    # the ledger is opened read-only, always, and cannot be written through that connection
    conn = make_ledger(tmp_path)
    add_pm(conn, 1, DAY)
    conn.close()
    ledger = tmp_path / "tbot.sqlite3"
    seen = []
    real = sqlite3.connect

    def spy(target, *a, **kw):
        seen.append(str(target))
        return real(target, *a, **kw)

    monkeypatch.setattr(nl.sqlite3, "connect", spy)
    sha = hashlib.sha256(ledger.read_bytes()).hexdigest()

    def refuse(*a, **kw):
        raise AssertionError("the runner opened a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    fine = fake_tool(tmp_path, "fine", "")
    assert night.run([fine], ledger=ledger, log=make_log(tmp_path)) == 0
    assert seen and all("mode=ro" in s for s in seen), seen
    assert hashlib.sha256(ledger.read_bytes()).hexdigest() == sha, "the ledger changed"
    ro = nl._ro_connect(ledger)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("DELETE FROM trade_postmortem")
    ro.close()


def test_a_nightly_helper_was_built_and_never_reached_from_main():
    """A component that is built, tested and never called is not a feature.

    The call path is traced from ``main`` rather than assumed, so a section or a tool
    runner that main() no longer reaches fails the build. This proves the runner is
    wired INTERNALLY. It does not prove anything outside calls it: see the next test,
    which makes the docstring's claim about that agree with the repository.
    """
    src = _SCRIPT.read_text()
    tree = ast.parse(src)
    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("aggregate", "money_confidence", "read_postmortems", "read_round_trips",
                 "trip_keys", "session_for", "market_date"):
        assert name not in defined, f"{name} is copied into the script, not imported"
    imported = {a.name for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names}
    assert {"aggregate", "money_confidence", "read_postmortems", "read_round_trips",
            "session_for", "market_date", "FLOOR_DAYS", "trip_keys"} <= imported

    calls: dict[str, set[str]] = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        names = set()
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Name):
                    names.add(c.func.id)
                elif isinstance(c.func, ast.Attribute):
                    names.add(c.func.attr)
        calls[fn.name] = names
    reachable: set[str] = set()
    frontier = ["main"]
    while frontier:
        cur = frontier.pop()
        if cur not in reachable:
            reachable.add(cur)
            frontier.extend(calls.get(cur, ()))
    for name in ("refusal", "in_session", "last_finished_session", "run_tool", "read_ledger",
                 "read_postmortems", "read_round_trips", "build_digest", "trades_section",
                 "totals_section", "confidence_section", "log_section", "aggregate",
                 "money_confidence", "trip_keys", "render_markdown", "write_atomically",
                 "session_for", "market_date"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"

    # the tools it runs are the ones on this branch, in the fixed order
    assert [t.key for t in nl.TOOLS] == ["open_clocks", "cost_alternatives", "exit_arms",
                                         "webull_bars_gate", "lot_clock", "entry_arms",
                                         "event_study"]
    for t in nl.TOOLS:
        assert t.timeout_s > 0 and 0 in t.outcomes
    assert (_ROOT / "scripts" / "replay_open_clocks.py").is_file()
    installed = {t.key for t in nl.TOOLS if (_ROOT / "scripts" / t.script).is_file()}
    assert {"open_clocks", "cost_alternatives", "exit_arms"} <= installed


def test_the_nightly_script_could_not_be_started_as_a_script():
    """The entry point a scheduler would use: ``python scripts/nightly_learning.py``."""
    tree = ast.parse(_SCRIPT.read_text())
    guard = [n for n in tree.body if isinstance(n, ast.If) and "__main__" in ast.dump(n.test)]
    assert guard and "main" in ast.dump(guard[0]) and "SystemExit" in ast.dump(guard[0])
    done = subprocess.run([sys.executable, str(_SCRIPT), "--help"], capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0 and "--date" in done.stdout and "--out" in done.stdout, done.stderr


def test_the_nightly_docstring_named_a_caller_that_does_not_exist():
    """The script states what calls it today; the repository must agree with the statement.

    Today that is nothing: no scheduler is installed, and the plist is text in the
    docstring for the operator. This test cannot create a caller. It fails if a caller
    appears and the docstring still says "nothing", or if the docstring claims a caller
    the repository lacks, and it checks that the plist text parses and is safe.
    """
    tree = ast.parse(_SCRIPT.read_text())

    # the plist is text in the docstring, parses, and says what the operator asked for
    doc = ast.get_docstring(tree)
    xml = textwrap.dedent(doc[doc.index("<?xml"):doc.index("</plist>") + len("</plist>")])
    plist = plistlib.loads(xml.encode())
    assert plist["Label"] == "ai.wybe.tbot.nightly"
    assert plist["ProgramArguments"][1].endswith("scripts/nightly_learning.py")
    assert sorted(i["Weekday"] for i in plist["StartCalendarInterval"]) == [1, 2, 3, 4, 5]
    assert {i["Minute"] for i in plist["StartCalendarInterval"]} == {20}
    assert plist["Nice"] > 0 and plist["RunAtLoad"] is False
    assert plist["StandardOutPath"].endswith("/logs/nightly.out.log")
    assert plist["StandardErrorPath"].endswith("/logs/nightly.err.log")
    assert "KeepAlive" not in plist, "a clean exit must not be restarted in a loop"
    assert "NOT installed" in doc

    # and what calls it today: nothing in the repository, and the docstring says so
    callers = [p for root in ("src", "scripts") for p in (_ROOT / root).rglob("*.py")
               if p != _SCRIPT and re.search(r"nightly_learning", p.read_text())]
    plists = [p for p in _ROOT.rglob("*.plist") if ".venv" not in p.parts
              and "nightly" in p.read_text()]
    says_nothing = "What calls it today: nothing" in doc
    assert says_nothing == (not callers and not plists), (
        f"the docstring and the repository disagree about who calls the runner: {callers}, {plists}")
