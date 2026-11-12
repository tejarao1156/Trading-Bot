"""The entry-arms replay script (``scripts/replay_entry_arms.py``).

Every test here is named after a mistake, and each was proved by reinstating that mistake and
watching the named test fail. A test that passes both ways is decoration and worse than none.

The script is an analysis tool off the trading path. Nothing here uses the network, a broker, a
model or the live ledger: every book is a synthetic parquet written under ``tmp_path`` from the
same snapshot description the pure tests use (``tests/_entry_arms_support.py``).
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tbot.shadow_learning.research import entry_arms as ea
from tbot.storage.roundtrips import RoundTrip
from tests._entry_arms_support import (
    CALL,
    DAY,
    OPEN_PX,
    S,
    drive_up,
    full_day,
    write_bars,
    write_book,
)
from tests._entry_arms_support import at as _at
from tests.legacy_caps import LEGACY_CAPS

_SCRIPT =Path(__file__).resolve().parents[1] / "scripts" / "replay_entry_arms.py"
UTC = dt.UTC
DAY2 = DAY + dt.timedelta(days=1)
OCT1 = dt.date(2026, 10, 1)
AFTER = _at(18, 0)                    # Tue 29 Sep, 18:00 ET: after the 16:05 guard


def _load_script():
    """The script as a module, registered first so ``@dataclass`` can resolve it."""
    spec = importlib.util.spec_from_file_location("replay_entry_arms", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["replay_entry_arms"] = mod
    spec.loader.exec_module(mod)
    return mod


ra = _load_script()


def drop_snaps(day: dt.date, *, first_ask: float = 1.02, late_ask: float = 0.90):
    """The hand-computed book of the pure tests, on ``day`` (see test_entry_arms.py)."""
    def ask(t):
        return first_ask if t <= _at(9, 47, 5, day=day) else late_ask

    return full_day(drive_up(day), day=day, ask=ask, bid=lambda t: ask(t) - 0.02)


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.parquet = tmp / "parquet"
        self.data = tmp / "data"
        self.out = tmp / "entry_arms.json"
        self.sqlite = tmp / "no-such-ledger.sqlite3"

    def session(self, snaps, day=DAY, *, open_px: float | None = OPEN_PX):
        write_book(self.parquet, snaps, day=day)
        write_bars(self.data, day, open_px)
        return self

    def args(self, *extra: str) -> list[str]:
        return ["--parquet", str(self.parquet), "--sqlite", str(self.sqlite),
                "--data-dir", str(self.data), "--out", str(self.out), *extra]

    def run(self, *extra: str, now: dt.datetime = AFTER) -> int:
        return ra.main(self.args(*extra), now=now)

    def payload(self) -> dict:
        return json.loads(self.out.read_text())


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def floors_of_two(monkeypatch):
    monkeypatch.setattr(ea, "FLOOR_WINDOWS", 2)
    monkeypatch.setattr(ea, "FLOOR_SESSIONS", 2)


# ---------------------------------------------------------------- a normal run
def test_a_recorded_session_replayed_to_the_hand_computed_cents(env, capsys):
    env.session(drop_snaps(DAY))
    code = env.run()
    out = capsys.readouterr().out
    assert code == ra.INSUFFICIENT_EXIT == 4, "one session is far below the floor"
    p = env.payload()
    assert p["registry_hash"] == ea.registry_hash(ra.rule_config())
    assert p["sessions"][DAY.isoformat()]["status"] == "computed"
    assert p["sessions"][DAY.isoformat()]["official_open"] == OPEN_PX
    assert p["sessions"][DAY.isoformat()]["open_source"] == ea.OPEN_FROM_BARS
    assert len(p["fires"]) == 1 and len(p["records"]) == len(ea.ARMS) * len(ea.HOLDS_MIN)
    by = {(r["arm"], r["hold_min"]): r for r in p["records"]}
    assert by["W0", 45]["s0"]["pnl_usd"] == pytest.approx(-14.12)
    assert by["W10", 45]["s0"]["pnl_usd"] == pytest.approx(-2.12)
    assert by["W10", 45]["s1"]["pnl_usd"] == pytest.approx(-2.12)
    assert all(r["venue"] == "webull" and r["source"] == "webull_chain" for r in p["records"])
    assert "DESCRIPTION, NOT A FINDING" in out and "INSUFFICIENT" in out
    assert "SHADOW" in out and "mean and interval withheld" in out
    primary = p["summary"]["primary"]["S1"]
    assert primary["insufficient"] and primary["mean_usd"] is None


def test_a_rerun_added_a_second_record_for_the_same_fire(env):
    env.session(drop_snaps(DAY))
    env.run()
    first = env.payload()
    env.run()
    again = env.payload()
    env.run("--recompute", now=AFTER + dt.timedelta(hours=1))
    third = env.payload()
    assert first["records"] == again["records"] == third["records"]
    assert first["fires"] == again["fires"] == third["fires"]
    assert len({r["key"] for r in third["records"]}) == len(third["records"])
    assert third["generated_at"] != first["generated_at"]


def test_a_recomputed_date_left_an_orphan_record_behind(env):
    env.session(drop_snaps(DAY))
    env.run()
    stale = env.payload()
    stale["records"].append({**stale["records"][0], "key": "2026-09-29|ghost|W0|45"})
    stale["fires"].append({**stale["fires"][0], "key": "2026-09-29|ghost"})
    env.out.write_text(json.dumps(stale))
    env.run("--recompute")
    p = env.payload()
    assert not [r for r in p["records"] if "ghost" in r["key"]]
    assert not [f for f in p["fires"] if "ghost" in f["key"]]


# ------------------------------------------------------------------ refusals
def test_the_entry_arms_report_ran_inside_the_trading_day(env, capsys):
    env.session(drop_snaps(DAY))
    for hh, mm, ok in ((9, 29, True), (9, 30, False), (12, 0, False), (16, 4, False),
                       (16, 5, True), (18, 0, True)):
        env.out.unlink(missing_ok=True)
        code = env.run(now=_at(hh, mm))
        assert (code != ra.REFUSED_EXIT) is ok, (hh, mm)
        assert env.out.exists() is ok
    assert "REFUSED" in capsys.readouterr().out
    # even the weekend override never lifts the in-session refusal
    assert env.run("--allow-non-trading-day", now=_at(10, 0)) == ra.REFUSED_EXIT


def test_the_entry_arms_report_ran_on_a_day_the_market_was_shut(env):
    env.session(drop_snaps(DAY))
    sat = dt.datetime(2026, 10, 3, 17, 0, tzinfo=UTC)         # Saturday 13:00 ET
    assert env.run(now=sat) == ra.REFUSED_EXIT and not env.out.exists()
    assert env.run("--allow-non-trading-day", now=sat) != ra.REFUSED_EXIT
    assert env.out.exists()
    with pytest.raises(ValueError, match="now must be timezone-aware"):
        ra.refusal(dt.datetime(2026, 9, 29, 18, 0))


def test_a_naive_clock_was_guessed_to_be_utc_by_the_refusal_guard():
    """A naive ``now`` is an error from the guard itself, not a quiet default.

    The guard's own message is asserted: ``market_date`` raises on a naive stamp too, and a guard
    that leaned on it would still raise, with a message that names the wrong argument.
    """
    naive_in_session = dt.datetime(2026, 9, 29, 10, 0)
    naive_after_close = dt.datetime(2026, 9, 29, 18, 0)
    for naive in (naive_in_session, naive_after_close):
        for allow in (False, True):
            with pytest.raises(ValueError, match="now must be timezone-aware"):
                ra.refusal(naive, allow_non_trading_day=allow)
    with pytest.raises(ValueError, match="now must be timezone-aware"):
        ra.main(["--out", "/nonexistent/never-written.json"], now=naive_after_close)


def test_a_changed_arm_set_was_pooled_with_the_earlier_file(env, capsys, monkeypatch):
    env.session(drop_snaps(DAY))
    env.run()
    before = env.out.read_bytes()
    changed = tuple(dataclasses.replace(a, delay_min=12) if a.name == "W10" else a
                    for a in ea.ARMS)
    monkeypatch.setattr(ea, "ARMS", changed)
    assert env.run() == ra.REGISTRY_CHANGED_EXIT == 6
    assert env.out.read_bytes() == before, "the refusal must write nothing"
    assert "new trial" in capsys.readouterr().out
    monkeypatch.undo()
    doc = env.payload()
    doc["registry_hash"] = "0123456789abcdef"
    env.out.write_text(json.dumps(doc))
    assert env.run() == ra.REGISTRY_CHANGED_EXIT


def test_an_unreadable_output_file_stopped_the_run_or_was_trusted(env):
    env.session(drop_snaps(DAY))
    env.out.write_text("{not json")
    assert env.run() == ra.INSUFFICIENT_EXIT
    assert env.payload()["records"], "a damaged cache must be rebuilt from the book"
    assert any("unreadable" in n for n in env.payload()["notes"])


def test_a_file_written_before_the_calibration_gained_the_controls_ask_was_pooled(env):
    """A schema-1 file's calibration pairs have no pick_ask; trusting them would read as 'bought nothing'.

    The schema was bumped with the field, so an old file is rebuilt from the book and said to be.
    """
    env.session(drop_snaps(DAY))
    env.out.write_text(json.dumps({
        "schema": 1, "registry_hash": "stale", "sessions": {DAY.isoformat(): {
            "status": "computed", "calibration_pairs": [{"market_date": DAY.isoformat(),
                                                          "real_symbol": CALL, "real_limit": 1.0,
                                                          "replay_ask": 1.0}]}},
        "fires": [], "records": []}))
    assert ea.SCHEMA_VERSION == 2
    env.run()
    p = env.payload()
    assert p["schema"] == ea.SCHEMA_VERSION
    assert any("schema 1 is not 2" in n for n in p["notes"]), p["notes"]
    assert p["records"], "the book was replayed afresh"
    assert p["sessions"][DAY.isoformat()]["calibration_pairs"] == []


def test_an_absent_book_was_replayed_as_an_empty_one(env, capsys):
    assert env.run() == ra.INSUFFICIENT_EXIT and not env.out.exists()
    assert "NO FINDING" in capsys.readouterr().out


# ------------------------------------------------------------------ the open
def test_the_official_open_came_from_a_session_that_has_no_bars_record(env):
    """A print that would fire, and no 09:30 bar: excluded and counted, never estimated."""
    env.session(drop_snaps(DAY), open_px=None)
    env.run()
    p = env.payload()
    s = p["sessions"][DAY.isoformat()]
    assert s["status"] == ea.STATUS_NO_OPEN and p["records"] == [] and p["fires"] == []
    assert any("never estimated" in n for n in p["notes"])
    assert p["summary"]["sessions_excluded"][DAY.isoformat()] == ea.STATUS_NO_OPEN


def test_an_open_that_was_not_final_started_a_session(env):
    env.session(drop_snaps(DAY))
    write_bars(env.data, DAY, OPEN_PX, final=False)
    env.run()
    assert env.payload()["sessions"][DAY.isoformat()]["status"] == ea.STATUS_NO_OPEN


def test_the_opens_file_replaced_the_recorded_open(env, tmp_path):
    opens = tmp_path / "opens.json"
    opens.write_text(json.dumps({DAY.isoformat(): 90.0, "junk": 1, DAY2.isoformat(): -4}))
    env.session(drop_snaps(DAY), open_px=OPEN_PX)       # the bars book has an open: it wins
    env.run("--opens", str(opens))
    s = env.payload()["sessions"][DAY.isoformat()]
    assert s["official_open"] == OPEN_PX and s["open_source"] == ea.OPEN_FROM_BARS
    assert sum("opens file" in n for n in env.payload()["notes"]) == 2     # the two bad entries


# --------------------------------------------------------------- the sessions
def test_a_session_the_machine_slept_through_was_a_session_with_no_signal(env, capsys):
    awake = [s for s in drop_snaps(DAY) if s.ingest < _at(10, 30)]       # lid shut at 10:30
    env.session(awake)
    env.run()
    p = env.payload()
    assert p["sessions"][DAY.isoformat()]["status"] == ea.STATUS_NOT_RECORDED
    assert p["records"] == [] and p["fires"] == []
    assert p["summary"]["sessions_computed"] == 0
    assert "NOT RECORDED" in capsys.readouterr().out


def test_a_snapshot_of_another_source_was_merged_into_the_entry_arms(env):
    """A nasdaq_chain print 5% over the open four seconds before the fire would fire first if merged."""
    foreign = S(_at(9, 46, 1), OPEN_PX * 1.05, source="nasdaq_chain")
    env.session([*drop_snaps(DAY), foreign])
    env.run()
    p = env.payload()
    assert [f["fire_ts"] for f in p["fires"]] == [_at(9, 46, 5).isoformat()]
    assert p["sessions"][DAY.isoformat()]["foreign_snapshots"] == 1
    assert len(p["records"]) == 8


def test_a_snapshot_whose_rows_came_from_two_providers_was_used_whole(env):
    """One snapshot, two sources: refused entirely, not resolved by majority or by the webull rows.

    The snapshot is stamped 09:46:01 and its webull rows print 5% over the open. If its webull
    half were kept, the drive would fire four seconds early on a price one provider alone supplied.
    """
    mixed = dataclasses.replace(S(_at(9, 46, 1), OPEN_PX * 1.05), mixed_source="nasdaq_chain")
    env.session([*drop_snaps(DAY), mixed])
    env.run()
    p = env.payload()
    info = p["sessions"][DAY.isoformat()]
    assert [f["fire_ts"] for f in p["fires"]] == [_at(9, 46, 5).isoformat()]
    assert info["mixed_snapshots"] == 1 and info["foreign_snapshots"] == 0
    assert len(p["records"]) == 8
    # without it, the same book fires where the clean snapshot says
    clean = Env(env.tmp / "clean")
    clean.session(drop_snaps(DAY))
    clean.run()
    assert clean.payload()["sessions"][DAY.isoformat()]["mixed_snapshots"] == 0
    assert clean.payload()["records"] == p["records"], "the mixed snapshot changed a record"


def test_a_zero_day_was_written_for_a_session_with_no_data(env):
    only_foreign = [dataclasses.replace(s, source="nasdaq_chain") for s in drop_snaps(DAY)]
    env.session(only_foreign)
    env.session(drop_snaps(DAY2), day=DAY2)
    env.run()
    p = env.payload()
    assert p["sessions"][DAY.isoformat()]["status"] == ea.STATUS_NO_SNAPSHOTS
    assert not [r for r in p["records"] if r["market_date"] == DAY.isoformat()]
    # and a recorded session on which nothing fired adds no row and no zero either
    quiet = Env(env.tmp / "quiet")
    quiet.session(full_day(OPEN_PX))
    quiet.run()
    q = quiet.payload()
    assert q["sessions"][DAY.isoformat()]["status"] == "computed" and q["records"] == []
    assert q["summary"]["primary"]["S1"]["sessions"] == 0


def test_one_unloadable_session_stopped_the_whole_replay(env, monkeypatch):
    env.session(drop_snaps(DAY))
    env.session(drop_snaps(DAY2), day=DAY2)
    real = ra.process_session

    def flaky(parquet, day, **kw):
        if day == DAY:
            raise RuntimeError("corrupt partition")
        return real(parquet, day, **kw)

    monkeypatch.setattr(ra, "process_session", flaky)
    env.run()
    p = env.payload()
    assert p["sessions"][DAY.isoformat()]["status"] == ea.STATUS_UNLOADABLE
    assert p["sessions"][DAY2.isoformat()]["status"] == "computed" and p["records"]
    assert any("corrupt partition" in n for n in p["notes"])


def test_a_partition_on_a_day_the_market_was_shut_was_replayed(env):
    sat = dt.date(2026, 9, 26)
    env.session(drop_snaps(DAY))
    write_book(env.parquet, full_day(OPEN_PX, day=sat), day=sat)
    env.run()
    assert sat.isoformat() not in env.payload()["sessions"]


# --------------------------------------------------------- exit codes and verdict
def _two_good_sessions(env):
    for d in (DAY, DAY2):
        env.session(drop_snaps(d, first_ask=1.20), day=d)


def test_a_run_at_the_floor_exited_four_or_five_instead_of_zero(env, floors_of_two, capsys):
    """Both sessions pay +$30 a pair at S0 and S1: the rule is satisfied and the exit is 0."""
    _two_good_sessions(env)
    assert env.run() == 0
    out = capsys.readouterr().out
    p = env.payload()
    assert p["summary"]["verdict"]["status"] == "rule satisfied"
    assert p["summary"]["primary"]["S1"]["mean_usd"] == pytest.approx(30.0)
    assert "VERDICT: rule satisfied" in out and "not a claim of an edge" in out
    assert p["summary"]["promotion_applied"] is False


def test_the_numbers_passed_on_an_open_that_was_not_the_bars_books(env, floors_of_two, tmp_path, capsys):
    _two_good_sessions(env)
    write_bars(env.data, DAY2, None)                     # no 09:30 bar on the second session
    opens = tmp_path / "opens.json"
    opens.write_text(json.dumps({DAY2.isoformat(): OPEN_PX}))
    assert env.run("--opens", str(opens)) == ra.WITHHELD_EXIT == 5
    assert env.payload()["summary"]["verdict"]["status"] == "withheld"
    assert "WITHHELD" in capsys.readouterr().out


def test_a_replay_that_did_not_match_the_real_order_still_gave_a_verdict(env, monkeypatch):
    env.session(drop_snaps(OCT1, first_ask=1.02), day=OCT1)
    monkeypatch.setattr(ea, "FLOOR_WINDOWS", 1)
    monkeypatch.setattr(ea, "FLOOR_SESSIONS", 1)
    entry = ra.RealEntry(OCT1, _at(9, 46, 10, day=OCT1), CALL, "C", limit=1.10)
    book_account = ra.AccountPoint(_at(9, 40, day=OCT1), 939.0, 764.0)
    monkeypatch.setattr(ra, "read_real_entries", lambda path: ([entry], []))
    monkeypatch.setattr(ra, "read_accounts", lambda path: ([book_account], []))
    assert env.run(now=_at(18, 0, day=OCT1)) == ra.WITHHELD_EXIT
    cal = env.payload()["summary"]["calibration"]
    assert cal["status"] == "failed" and cal["mean_abs_gap_usd"] == pytest.approx(0.08)
    # the same book against the limit it really had is reproduced and gives a verdict
    env.out.unlink()
    good = ra.RealEntry(OCT1, _at(9, 46, 10, day=OCT1), CALL, "C", limit=1.02)
    monkeypatch.setattr(ra, "read_real_entries", lambda path: ([good], []))
    assert env.run(now=_at(18, 0, day=OCT1)) == 0
    assert env.payload()["summary"]["calibration"]["status"] == "ok"


# ----------------------------------------------------------------- the ledger
def _trip(venue: str, *, strategy: str = "opening_drive", exit_venue: str | None = None):
    return RoundTrip(
        occ_symbol=CALL, quantity=1, entry_price=1.02, exit_price=1.0, entry_fees=0.05,
        exit_fees=0.07, opened_at=_at(9, 46, 10, day=OCT1), closed_at=_at(11, 46, day=OCT1),
        why_bought={"strategy": strategy}, entry_venue=venue, exit_venue=exit_venue or venue,
        entry_order_id="o1")


def test_a_simulated_trip_was_recorded_as_a_real_drive_entry(tmp_path, monkeypatch):
    from tbot.storage.db import connect
    ledger = tmp_path / "ledger.sqlite3"
    connect(ledger).close()
    trips = [_trip("webull"), _trip("simulator"), _trip("webull", exit_venue="simulator"),
             _trip("webull", strategy="news")]
    monkeypatch.setattr(ra, "load_ledger_round_trips", lambda path: (trips, []))
    monkeypatch.setattr(ra, "order_details", lambda con: {"o1": {"limit_price": "1.03"}})
    entries, notes = ra.read_real_entries(ledger)
    assert len(entries) == 1 and entries[0].limit == pytest.approx(1.03)
    assert any("left out of calibration" in n for n in notes)


def test_the_script_opened_the_ledger_only_read_only(tmp_path, monkeypatch):
    from tbot.storage.db import connect
    ledger = tmp_path / "ledger.sqlite3"
    connect(ledger).close()
    before = ledger.read_bytes()
    seen: list[str] = []
    real = sqlite3.connect

    def spy(target, *a, **kw):
        seen.append(str(target))
        return real(target, *a, **kw)

    monkeypatch.setattr(sqlite3, "connect", spy)
    entries, _notes = ra.read_real_entries(ledger)
    assert entries == [] and seen, "the ledger was never opened"
    assert all("mode=ro" in s for s in seen), seen
    con = ra._ro_connect(ledger)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("create table t (x)")
    con.close()
    assert ledger.read_bytes() == before


def test_an_unreadable_ledger_was_read_as_an_empty_one_that_calibrated_the_replay(env):
    env.session(drop_snaps(DAY))
    env.run()
    cal = env.payload()["summary"]["calibration"]
    assert cal["status"] == "unverified"
    assert any("calibration is unverified" in n for n in env.payload()["notes"])


# ------------------------------------------------------------------ the file
def test_a_failed_write_left_half_a_file_or_a_temp_behind(tmp_path, monkeypatch):
    target = tmp_path / "out.json"
    ra.write_atomically(target, {"a": 1})

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(ra.json, "dump", boom)
    with pytest.raises(OSError):
        ra.write_atomically(target, {"a": 2})
    assert json.loads(target.read_text()) == {"a": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["out.json"]


# ------------------------------------------------------------- off the path
def _script_modules() -> set[str]:
    tree = ast.parse(_SCRIPT.read_text())
    modules: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules.update(f"{n.module}.{a.name}" for a in n.names)
    return modules


def test_the_entry_arms_report_can_place_no_order():
    forbidden = ("tbot.broker", "tbot.app", "tbot.engine", "webull", "TradeClient")
    bad = sorted(m for m in _script_modules() if any(f in m for f in forbidden))
    assert not bad, f"the replay imports a path that can place an order: {bad}"
    src = _SCRIPT.read_text()
    assert "TradeClient" not in src
    assert not any(w in src for w in ("place_order", "cancel_order", "preview_order", "requests."))


def test_the_recorder_loaded_a_trading_adapter_at_runtime():
    """The static check cannot see a transitive import; a fresh interpreter can."""
    code = (
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {str(_SCRIPT.parents[1] / 'src')!r})\n"
        f"spec = importlib.util.spec_from_file_location('replay_probe', {str(_SCRIPT)!r})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['replay_probe'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "print('\\n'.join(sorted(sys.modules)))\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=120)
    loaded = set(run.stdout.split())
    assert "replay_probe" in loaded
    brokers = {m for m in loaded if m.startswith("tbot.broker")}
    assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.fees"}, sorted(brokers)
    assert "tbot.app" not in loaded
    sdk = sorted(m for m in loaded if m.split(".")[0] in ("webull", "alpaca", "ib_insync"))
    assert not sdk, f"a brokerage SDK is loaded by the replay: {sdk}"


def test_the_entry_arms_report_is_actually_called_by_something():
    """A component that is built, tested and never called is not a feature.

    The call path is traced from ``main`` rather than assumed. (The nightly runner's row for
    this script is a later group's, so what is asserted here is the path inside the script.)
    """
    tree = ast.parse(_SCRIPT.read_text())
    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("select_contract", "OpeningDriveLog", "price_structure", "hold_exit",
                 "iter_book_snapshots", "load_option_book"):
        assert name not in defined, f"{name} is copied into the script, not imported"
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
        if cur in reachable:
            continue
        reachable.add(cur)
        frontier.extend(calls.get(cur, ()))
    for name in ("refusal", "rule_config", "registry_hash", "read_real_entries",
                 "process_session", "build_timeline", "session_continuity",
                 "official_open_from_bars", "detect_fires", "decide_arm", "price_arm",
                 "arm_records", "fire_record", "path_after", "control_table", "pick_at_budget",
                 "iter_book_snapshots", "load_option_book", "calibration_check", "build_summary",
                 "merge", "write_atomically", "render_report", "mechanism_lines", "atm_iv",
                 "order_details", "load_ledger_round_trips", "adapter_mismatches"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"


def test_the_script_read_the_floors_as_literals_instead_of_from_the_module(env, monkeypatch):
    _two_good_sessions(env)
    assert env.run() == ra.INSUFFICIENT_EXIT, "two sessions are far below the shipped floors"
    env.out.unlink()
    monkeypatch.setattr(ea, "FLOOR_WINDOWS", 2)
    assert env.run() == ra.INSUFFICIENT_EXIT, "the sessions floor was not read from the module"
    env.out.unlink()
    monkeypatch.setattr(ea, "FLOOR_SESSIONS", 2)
    assert env.run() == 0


def test_a_real_entry_was_replayed_at_a_budget_the_account_never_had():
    # The real entry was decided at R2's share of that day (1 Oct 2026: a quarter of buying
    # power); the shipped share moved to 0.40 on 13 Oct 2026, paper only. The replay's
    # `rule_config` is "the rule as shipped", so the share is an INPUT here (tests/legacy_caps.py).
    cfg = {**ra.rule_config(), **LEGACY_CAPS}
    accounts = [ra.AccountPoint(_at(9, 50, day=OCT1), 939.0, 764.0),
                ra.AccountPoint(_at(11, 0, day=OCT1), 700.0, 300.0)]
    full = ra.entry_budget(accounts, _at(10, 0, day=OCT1), cfg)
    assert full == pytest.approx(0.25 * 764.0)           # R2's cap on the buying power then held
    assert ra.entry_budget(accounts, _at(11, 5, day=OCT1), cfg) == pytest.approx(75.0)
    assert ra.entry_budget(accounts, _at(9, 0, day=OCT1), cfg) is None, "no reading yet"
    assert ra.entry_budget(accounts, _at(15, 0, day=OCT1), cfg) is None, "the reading is hours old"
    assert ra.entry_budget([], _at(10, 0, day=OCT1), cfg) is None
    # the reading is usable from its own instant and for exactly ACCOUNT_MAX_AGE_S after it
    assert ra.entry_budget(accounts, _at(9, 50, day=OCT1), cfg) == pytest.approx(191.0)
    assert ra.entry_budget(accounts, _at(10, 5, day=OCT1), cfg) == pytest.approx(191.0)
    assert ra.entry_budget(accounts, _at(10, 5, 1, day=OCT1), cfg) is None
    # the cap is on buying power, not on equity
    assert ra.entry_budget([ra.AccountPoint(_at(9, 50, day=OCT1), 4000.0, 400.0)],
                           _at(9, 51, day=OCT1), cfg) == pytest.approx(100.0)


def _calibrated_run(env, monkeypatch, accounts, *, limit=1.02):
    env.session(drop_snaps(OCT1, first_ask=1.02), day=OCT1)
    # The real entry of 1 Oct 2026 was decided at a quarter of buying power (see above); the
    # replay's shipped rule moved to 0.40 on 13 Oct 2026. The share is the entry's own.
    shipped = ra.rule_config
    monkeypatch.setattr(ra, "rule_config", lambda: {**shipped(), **LEGACY_CAPS})
    entry = ra.RealEntry(OCT1, _at(9, 46, 10, day=OCT1), CALL, "C", limit=limit)
    monkeypatch.setattr(ra, "read_real_entries", lambda path: ([entry], []))
    monkeypatch.setattr(ra, "read_accounts", lambda path: (accounts, []))
    env.run(now=_at(18, 0, day=OCT1))
    return env.payload()["sessions"][OCT1.isoformat()]


def test_the_calibration_pick_was_made_at_the_control_budget_not_the_accounts(env, monkeypatch):
    """The real order was sized by buying power at that moment; the pick is replayed at that size.

    $300 of buying power gives the drive $75 to spend and a $1.02 contract costs $102, so the
    replayed pick is nothing; $764 gives it $191 and the pick is the call. A replay at the fixed
    control budget would pick the call in both.
    """
    small = _calibrated_run(env, monkeypatch, [ra.AccountPoint(_at(9, 40, day=OCT1), 700.0, 300.0)])
    (pair,) = small["calibration_pairs"]
    assert pair["pick_symbol"] is None and pair["pick_ask"] is None, (
        "the pick was replayed at a budget the account never had")
    assert pair["real_contract_ask"] == pytest.approx(1.02)
    big_env = Env(env.tmp / "big")
    big = _calibrated_run(big_env, monkeypatch, [ra.AccountPoint(_at(9, 40, day=OCT1), 939.0, 764.0)])
    (pair2,) = big["calibration_pairs"]
    assert pair2["pick_symbol"] == CALL and pair2["pick_ask"] == pytest.approx(1.02)


def test_a_real_entry_with_no_recent_buying_power_reading_was_calibrated_at_a_guessed_budget(
        env, monkeypatch):
    stale = [ra.AccountPoint(_at(8, 0, day=OCT1), 939.0, 764.0)]       # 1h46m old at the fill
    info = _calibrated_run(env, monkeypatch, stale)
    assert info["calibration_pairs"] == []
    assert any("no recent buying-power reading" in n for n in info["notes"])
    assert env.payload()["summary"]["calibration"]["status"] == "unverified"


# ------------------------------------------------------- the survivors of the ENTRY-ARMS review
def test_a_snapshots_arrival_was_its_first_row_instead_of_its_last(tmp_path):
    """A capture is written as a run of rows, and the machine has the snapshot only when the LAST has
    landed. Stamped with the earliest row's ingest, a decision could use a book (and a print) that was
    not yet whole: the clock ran early by the spread of the rows' arrival."""
    snap = S(_at(9, 46, 5), OPEN_PX * 1.01)
    write_book(tmp_path, [snap])
    frame = ra._session_frame(tmp_path, DAY).reset_index(drop=True)
    assert len(frame) == 2
    late = dt.timedelta(seconds=7)
    frame.loc[0, "ingest_ts"] = frame.loc[0, "ingest_ts"] + late      # the last row to land
    frame.loc[1, "ingest_ts"] = frame.loc[1, "ingest_ts"] - late      # the first row to land
    timeline, _ = ra.build_timeline(frame, DAY)
    assert len(timeline) == 1
    assert timeline.snaps[0].ingest_ts == snap.ingest + late, "the snapshot was dated by its earliest row"
    assert timeline.snaps[0].taken_at == snap.taken, "the capture stamp is still the earliest"


def _old_file():
    """A file as an earlier night left it: a date to be kept, with two records on it."""
    keep = "2026-09-28"
    return {
        "sessions": {keep: {"status": "computed"}},
        "fires": [{"key": "f-b", "market_date": keep}, {"key": "f-a", "market_date": keep}],
        "records": [{"key": "r-b", "market_date": keep, "v": 1},
                    {"key": "r-a", "market_date": keep, "v": 1}],
    }


def test_the_merge_kept_records_by_position_instead_of_by_key():
    """A record is identified by its key, not by where it sits in the list. A key that arrives twice
    (an older file written before dates were replaced whole, a retry, two results naming the same
    fire) is ONE record, the later one, and the file is ordered by key so a rerun writes the same
    bytes. Merged by position, the duplicate is counted twice, as two independent observations."""
    old = _old_file()
    old["records"].append({"key": "r-b", "market_date": "2026-09-28", "v": 2})   # a duplicate, kept date
    res = ra.SessionResult(
        day=DAY, status="computed",
        fires=[{"key": "f-c", "market_date": DAY.isoformat()},
               {"key": "f-0", "market_date": DAY.isoformat()}],
        records=[{"key": "r-z", "market_date": DAY.isoformat(), "v": 1},
                 {"key": "r-0", "market_date": DAY.isoformat(), "v": 1},
                 {"key": "r-z", "market_date": DAY.isoformat(), "v": 2}])
    sessions, fires, records = ra.merge(old, [res])
    assert [r["key"] for r in records] == ["r-0", "r-a", "r-b", "r-z"], "one record per key, in key order"
    assert {r["key"]: r["v"] for r in records} == {"r-0": 1, "r-a": 1, "r-b": 2, "r-z": 2}, (
        "the later record for a key replaces the earlier")
    assert [f["key"] for f in fires] == ["f-0", "f-a", "f-b", "f-c"]
    again = ra.merge({"sessions": sessions, "fires": fires, "records": records}, [res])
    assert again == (sessions, fires, records), "merging the same night twice changed the file"
