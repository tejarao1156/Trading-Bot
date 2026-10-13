"""Support for the daily research runner's tests: a synthetic ledger, fake research tools
and a one-call environment. Nothing here reads the live data directory, the network, a
broker or a model; every path is under ``tmp_path``.

The fakes are real child processes (so ``nice``, timeouts and exit codes are the operating
system's, not a stub's) whose behaviour is data: an exit code, what they print, how long they
sleep, and a little Python body that may write the files the real tool writes.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.market_calendar import ET
from tbot.research import research_daily as rd

OCC = "TSLA261016C00400000"
AFTER = dt.datetime(2026, 10, 13, 18, 0, tzinfo=ET)          # Tue 13 Oct, 18:00 ET: after 16:05
IN_SESSION = dt.datetime(2026, 10, 13, 11, 35, tzinfo=ET)    # Tue 13 Oct, 11:35 ET
TODAY = dt.date(2026, 10, 13)
YESTERDAY = dt.date(2026, 10, 12)                            # a trading day (Columbus Day: open)
OLDER = dt.date(2026, 10, 9)


def at(day: dt.date, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET)


def _insert_trip(conn: sqlite3.Connection, cid: int, index: int, opened: dt.datetime,
                 closed: dt.datetime, venue: str) -> None:
    for seq, (order, qty, price, when) in enumerate(
            ((f"in{index}", 1, 1.04, opened), (f"out{index}", -1, 1.20, closed)), start=1):
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?, ?, ?, ?, 0.0, ?, ?, ?)",
            (order, cid, qty, price, when.isoformat(), f"fill-{index}-{seq}", venue))
        conn.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
            "recorded_at, idempotency_key, venue) VALUES (?, 1, 'filled', ?, ?, ?, ?, ?)",
            (order, json.dumps({"meta": {}}), when.isoformat(), when.isoformat(),
             f"ev-{index}-{seq}", venue))


def make_ledger(path: Path, trips: list[tuple[dt.datetime, dt.datetime]], *,
                venue: str = "webull") -> Path:
    """The repository's own ledger schema, holding one closed round trip per pair."""
    from tbot.storage.db import connect, migrate

    conn = connect(path)
    migrate(conn)
    stamp = dt.datetime(2026, 10, 1, tzinfo=dt.UTC).isoformat()
    conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (?, 'TSLA', '2026-10-16', 400.0, 'C', "
        "'TSLA', ?, ?)", (OCC, stamp, stamp))
    cid = conn.execute("SELECT contract_id FROM option_contract").fetchone()[0]
    for i, (opened, closed) in enumerate(trips):
        _insert_trip(conn, cid, i, opened, closed, venue)
    conn.commit()
    conn.close()
    return path


def add_trip(path: Path, index: int, opened: dt.datetime, closed: dt.datetime) -> None:
    """One more closed round trip in an existing ledger (a trade that closed between runs)."""
    conn = sqlite3.connect(path)
    cid = conn.execute("SELECT contract_id FROM option_contract").fetchone()[0]
    _insert_trip(conn, cid, index, opened, closed, "webull")
    conn.commit()
    conn.close()


@dataclass
class Fake:
    """How one fake tool behaves."""

    code: int = 0
    out: str = ""
    err: str = ""
    sleep: float = 0.0
    body: str = ""


_TEMPLATE = '''\
import hashlib, json, os, sys, time
_argv = sys.argv[1:]
with open({calls!r}, "a", encoding="utf-8") as _fh:
    _fh.write(json.dumps({{"tool": {tool!r}, "argv": _argv,
                          "nice": os.getpriority(os.PRIO_PROCESS, 0)}}) + "\\n")
def _arg(flag):
    return _argv[_argv.index(flag) + 1]
{body}
sys.stdout.write({out!r})
sys.stderr.write({err!r})
sys.stdout.flush()
time.sleep({sleep!r})
sys.exit({code!r})
'''

SCRIPT_NAMES = {"entry_arms": "replay_entry_arms.py", "entry_track": "entry_track.py",
                "exit_arms": "replay_exit_arms.py"}

ARMS_BODY = textwrap.dedent('''\
    import json as _j
    _out = _arg("--out")
    with open(_out, "w", encoding="utf-8") as _f:
        _j.dump({"sessions": {"2026-10-12": {"status": "computed"},
                              "2026-10-13": {"status": "computed"}}}, _f)
    print("wrote 14 record(s) and 1 fire(s) to " + _out)
    print("wrote 8 timing record(s) and 1 timing fire(s) under the 'timing' key")
    print("VERDICT: INSUFFICIENT against a floor of 30 independent windows over 15 sessions.")
''')

TRACK_BODY = textwrap.dedent('''\
    import json as _j, os as _o
    _dir = _arg("--out")
    _o.makedirs(_dir, exist_ok=True)
    _stem = "entry_track-" + hashlib.sha1(open(_arg("--entries"), "rb").read()).hexdigest()[:10]
    _jl, _tx = _o.path.join(_dir, _stem + ".jsonl"), _o.path.join(_dir, _stem + ".txt")
    with open(_jl, "w", encoding="utf-8") as _f:
        _f.write(_j.dumps({"kind": "run"}) + "\\n")
        _f.write(_j.dumps({"kind": "entry", "entry_key": "k1", "refused": None,
                           "summary": {"minutes_present": 5}}) + "\\n")
    open(_tx, "w").write("table\\n")
    print("wrote " + _jl)
    print("wrote " + _tx)
''')

EXIT_OUT = ("EXIT ARMS REPLAY (EA-1) - Webull only, webull_chain book, fees $0.12 a round trip\n"
            "closed real lots: 11   trading days: 5   recorded bid rows up to each real exit: 640\n"
            "independent windows of the real holds: 6 of 11 lots; floor 30 windows over 15 "
            "trading days\nINSUFFICIENT: HOLD30 are below the floor.\n")


def healthy() -> dict[str, Fake]:
    return {"entry_arms": Fake(code=4, body=ARMS_BODY),
            "entry_track": Fake(code=0, body=TRACK_BODY),
            "exit_arms": Fake(code=4, out=EXIT_OUT)}


@dataclass
class Env:
    """A data directory, a ledger and a scripts directory of fakes, under ``tmp_path``."""

    root: Path
    trips: list[tuple[dt.datetime, dt.datetime]] = field(default_factory=lambda: [
        (at(YESTERDAY, 10, 0), at(YESTERDAY, 10, 30)), (at(TODAY, 10, 0), at(TODAY, 10, 30)),
        (at(OLDER, 10, 0), at(OLDER, 10, 30))])
    fakes: dict[str, Fake] = field(default_factory=healthy)

    def __post_init__(self) -> None:
        self.data = self.root / "data"
        self.parquet = self.data / "parquet"
        self.parquet.mkdir(parents=True)
        self.ledger = make_ledger(self.data / "tbot-live.sqlite3", self.trips)
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        self.calls_file = self.root / "calls.jsonl"
        self.calls_file.write_text("")
        for name, fake in self.fakes.items():
            self.write_fake(name, fake)

    def write_fake(self, name: str, fake: Fake) -> None:
        (self.scripts / SCRIPT_NAMES[name]).write_text(_TEMPLATE.format(
            calls=str(self.calls_file), tool=name, body=fake.body, out=fake.out, err=fake.err,
            sleep=fake.sleep, code=fake.code), encoding="utf-8")

    def calls(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.calls_file.read_text().splitlines() if line]

    @property
    def report_dir(self) -> Path:
        return self.data / rd.REPORT_DIR

    def run(self, *, now: dt.datetime = AFTER, **kw: Any) -> rd.DailyResult:
        kw.setdefault("scripts_dir", self.scripts)
        kw.setdefault("python", sys.executable)
        return rd.run_daily(now=now, data_dir=self.data, parquet_dir=self.parquet,
                            sqlite_path=self.ledger, **kw)

    def step(self, result: rd.DailyResult, name: str) -> dict[str, Any]:
        assert result.report is not None, result
        return next(s for s in result.report["steps"] if s["name"] == name)
