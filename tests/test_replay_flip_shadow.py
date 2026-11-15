"""The FLIP-A replay script (``scripts/replay_flip_shadow.py``).

Every test here is named after a mistake, and each was proved by reinstating that mistake and
watching the named test fail. A test that passes both ways is decoration and worse than none.

The script is an analysis tool off the trading path. Nothing here uses the network, a broker, a
model or the live ledger: every book is a synthetic parquet written under ``tmp_path`` from the same
snapshot description the pure tests use (``tests/_flip_shadow_support.py``).
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import importlib.util
import json
import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tbot.shadow_learning.research import flip_shadow as fs
from tests import _flip_shadow_support as sup
from tests._flip_shadow_support import DAY, at

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_flip_shadow.py"
UTC = dt.UTC
DAY2 = DAY + dt.timedelta(days=1)
OCT1 = dt.date(2026, 10, 1)


def _load_script():
    """The script as a module, registered first so ``@dataclass`` can resolve it."""
    spec = importlib.util.spec_from_file_location("replay_flip_shadow", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["replay_flip_shadow"] = mod
    spec.loader.exec_module(mod)
    return mod


ra = _load_script()


def after(day: dt.date) -> dt.datetime:
    """18:00 ET on ``day``: after the 16:05 guard."""
    return at(18, 0, day=day)


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.parquet = tmp / "parquet"
        self.data = tmp / "data"
        self.out = tmp / "out" / "flip_shadow.json"

    def session(self, day=DAY, *, snaps=None, records=None, path=None, **kw):
        sup.write_book(self.parquet, snaps if snaps is not None else sup.standard_snaps(day),
                       day=day)
        recs = records if records is not None else sup.bar_records(
            sup.path(day, path or sup.STANDARD_PATH), day=day, **kw)
        sup.write_bars(self.data, day, recs)
        return self

    def quiet(self, day):
        return self.session(day, path=[(9, 30, 100.0)])

    def args(self, *extra: str) -> list[str]:
        return ["--parquet", str(self.parquet), "--data-dir", str(self.data),
                "--out", str(self.out), *extra]

    def run(self, *extra: str, now: dt.datetime | None = None) -> int:
        return ra.main(self.args(*extra), now=now or after(DAY2))

    def doc(self) -> dict:
        return json.loads(self.out.read_text())


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ================================================================== the guards
def test_the_flip_replay_ran_in_session(env, capsys):
    """09:30 to 16:05 ET on a trading day is the live bot's: refused, nothing read or written."""
    def et(hh, mm):
        return dt.datetime(2026, 10, 6, hh, mm, tzinfo=sup.ET).astimezone(UTC)

    for hh, mm in ((9, 30), (12, 0), (16, 4)):
        assert ra.refusal(et(hh, mm)) is not None
    assert ra.refusal(et(9, 29)) is None and ra.refusal(et(16, 5)) is None
    sat = dt.datetime(2026, 10, 3, 12, 0, tzinfo=sup.ET)
    assert ra.refusal(sat) is not None and ra.refusal(sat, allow_non_trading_day=True) is None
    inside = dt.datetime(2026, 10, 6, 12, 0, tzinfo=sup.ET)
    assert ra.refusal(inside, allow_non_trading_day=True) is not None, "the flag lifted the in-session one"
    env.session(DAY)
    assert env.run(now=et(10, 0)) == ra.REFUSED_EXIT
    assert not env.out.exists()
    assert "REFUSED" in capsys.readouterr().out
    with pytest.raises(ValueError, match="timezone-aware"):
        ra.refusal(dt.datetime(2026, 10, 6, 18, 0))


def test_the_non_trading_day_flag_was_ignored(env):
    """A Saturday run is refused, and runs with the flag (which never lifts the in-session refusal)."""
    env.session(DAY)
    sat = dt.datetime(2026, 10, 10, 12, 0, tzinfo=sup.ET)
    assert ra.main(env.args(), now=sat) == ra.REFUSED_EXIT and not env.out.exists()
    assert ra.main(env.args("--allow-non-trading-day"), now=sat) == ra.INSUFFICIENT_EXIT
    assert DAY.isoformat() in env.doc()["sessions"]
    inside = dt.datetime(2026, 10, 6, 11, 0, tzinfo=sup.ET)
    assert ra.main(env.args("--allow-non-trading-day"), now=inside) == ra.REFUSED_EXIT


def test_the_flip_replay_took_the_market_date_from_utc():
    """At 21:34 ET the UTC date is tomorrow: Friday evening is still Friday, Sunday still Sunday."""
    fri = dt.datetime(2026, 10, 9, 21, 34, tzinfo=sup.ET)
    assert fri.astimezone(UTC).date() == dt.date(2026, 10, 10)             # a Saturday in UTC
    assert ra.refusal(fri) is None, "a Friday evening was refused as a weekend"
    sun = dt.datetime(2026, 10, 4, 21, 34, tzinfo=sup.ET)
    assert sun.astimezone(UTC).date() == dt.date(2026, 10, 5)               # a trading Monday in UTC
    assert ra.refusal(sun) is not None, "a Sunday evening was accepted as Monday"


# ============================================================ the file, end to end
def test_the_flip_replay_wrote_what_the_pure_module_computes(env, capsys):
    """Two nights through the parquet path: the standard trigger and a quiet one."""
    env.session(DAY).quiet(DAY2)
    code = env.run(now=after(DAY2))
    assert code == ra.INSUFFICIENT_EXIT
    doc = env.doc()
    assert doc["protocol_hash"] == fs.PROTOCOL_HASH and doc["schema_version"] == fs.SCHEMA_VERSION
    assert sorted(doc["sessions"]) == [DAY.isoformat(), DAY2.isoformat()]
    rec = doc["sessions"][DAY.isoformat()]
    assert rec["tier"] == "registered" and rec["excluded_reason"] is None
    g = rec["grades"]
    assert g["F-FOLLOW"]["gross_s0_usd"] == pytest.approx(54.0)
    assert g["F-OPP"]["gross_s0_usd"] == pytest.approx(20.0)
    assert g["F-FOLLOW"]["net_s1_usd"] == pytest.approx((1.50 - 1.09) * 100 - g["F-FOLLOW"]["fees_s1_usd"])
    assert rec["decision"]["book"]["snapshots"] == 390
    quiet = doc["sessions"][DAY2.isoformat()]
    assert quiet["decision"]["first_leg"] is None
    assert quiet["grades"]["F-OPP"]["reason"] == "no_first_leg"
    assert doc["summary"]["verdict"]["status"] == "INSUFFICIENT"
    assert doc["view"]["label"].startswith("watch-only")
    assert doc["view"]["arms"]["F-FOLLOW"]["scored"] == 1
    out = capsys.readouterr().out
    assert "WATCH-ONLY" in out and "INSUFFICIENT" in out and "protocol 581781d1" in out


def test_the_flip_replay_agrees_with_the_pure_module_on_the_same_session(env):
    """The parquet path and the in-memory path must produce the same decision and grades."""
    env.session(DAY)
    env.run(now=after(DAY2))
    stored = env.doc()["sessions"][DAY.isoformat()]
    _, _, pure = sup.standard_session(
        fs, now=after(DAY2), diagnostics={"foreign_snapshots": 0, "mixed_snapshots": 0,
                                          "undated_snapshots": 0})
    assert fs.comparable(stored) == fs.comparable({**pure, "audit": []})


def test_a_rerun_duplicated_a_flip_session(env, monkeypatch):
    env.session(DAY)
    assert env.run(now=after(DAY)) == ra.INSUFFICIENT_EXIT
    first = env.out.read_text()
    seen = []
    real = ra.process_session

    def spy(parquet, day, **kw):
        seen.append(day)
        return real(parquet, day, **kw)

    monkeypatch.setattr(ra, "process_session", spy)
    assert env.run(now=after(DAY) + dt.timedelta(hours=1)) == ra.INSUFFICIENT_EXIT
    assert seen == [DAY], "tonight's stored session was not recomputed and compared on the rerun"
    one, two = json.loads(first), env.doc()
    assert len(two["sessions"]) == 1
    assert two["sessions"] == one["sessions"], "a rerun rewrote a stored session"
    assert two["sessions"][DAY.isoformat()]["audit"] == []


def test_a_written_flip_decision_was_rewritten_after_the_outcome_was_known(env, capsys):
    """Exit 7: the stored record is left exactly as it was and the difference is on the audit trail."""
    env.session(DAY)
    assert env.run(now=after(DAY)) == ra.INSUFFICIENT_EXIT
    before = env.doc()["sessions"][DAY.isoformat()]
    better = sup.standard_snaps(call={**sup.CALL_MODEL, (10, 6): (2.40, 2.44)})
    for old in (env.parquet / "option_book" / f"date={DAY}").glob("*.parquet"):
        old.unlink()                                    # the book is rewritten with a better exit
    sup.write_book(env.parquet, better, day=DAY)
    capsys.readouterr()
    code = ra.main(env.args("--start", DAY.isoformat()), now=after(DAY) + dt.timedelta(days=1))
    assert code == ra.MISMATCH_EXIT
    after_doc = env.doc()["sessions"][DAY.isoformat()]
    assert {k: v for k, v in after_doc.items() if k != "audit"} == {
        k: v for k, v in before.items() if k != "audit"}, "a stored record was replaced"
    assert len(after_doc["audit"]) == 1
    assert any("exit_s0" in p or "net" in p for p in after_doc["audit"][0]["differs"])
    assert "DISAGREE" in capsys.readouterr().out


def test_a_file_written_under_another_protocol_was_appended_to(env, capsys):
    env.session(DAY)
    env.out.parent.mkdir(parents=True)
    doc = fs.new_document(after(DAY))
    doc["protocol_hash"] = "0" * 64
    env.out.write_text(json.dumps(doc))
    raw = env.out.read_bytes()
    assert env.run(now=after(DAY)) == ra.PROTOCOL_CHANGED_EXIT
    assert env.out.read_bytes() == raw, "a file under another protocol was written to"
    assert "REFUSED" in capsys.readouterr().out
    # an unreadable store is not 'no file': it is not silently replaced either
    env.out.write_text("{not json")
    assert env.run(now=after(DAY)) == ra.PROTOCOL_CHANGED_EXIT
    assert env.out.read_text() == "{not json"
    env.out.write_text(json.dumps({**fs.new_document(after(DAY)), "schema_version": 99}))
    assert env.run(now=after(DAY)) == ra.PROTOCOL_CHANGED_EXIT


def test_a_half_written_flip_file_was_left_behind(tmp_path, monkeypatch):
    target = tmp_path / "flip_shadow.json"
    ra.write_atomically(target, {"a": 1})
    original = target.read_bytes()
    with pytest.raises(ValueError, match="Out of range"):
        ra.write_atomically(target, {"a": float("nan")})            # json.dump(allow_nan=False)
    assert target.read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ["flip_shadow.json"]

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        ra.write_atomically(target, {"a": 2})
    assert target.read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ["flip_shadow.json"], "a temp file stayed"


# ==================================================================== the book
def test_a_session_the_machine_slept_through_was_written_as_a_quiet_day(env):
    env.session(DAY, snaps=sup.minutes((9, 30), (10, 30)))
    env.run(now=after(DAY))
    rec = env.doc()["sessions"][DAY.isoformat()]
    assert rec["excluded_reason"] == "not_recorded" and rec["grades"] == {}
    summary = env.doc()["summary"]
    assert summary["sessions_excluded"] == {"not_recorded": 1}
    assert summary["arms"]["F-FOLLOW"]["no_signal"] == 0


def test_a_foreign_source_row_was_blended_into_a_webull_flip_session(env):
    """Another source's snapshots are counted and never used; a snapshot of two sources is refused."""
    snaps = sup.standard_snaps()
    foreign = [dataclasses.replace(s, ingest=s.ingest + dt.timedelta(seconds=20),
                                   source="nasdaq_chain",
                                   quotes={o: dataclasses.replace(q, bid=9.0, ask=9.04)
                                           for o, q in s.quotes.items()})
               for s in snaps[::5]]
    mixed = snaps[100]
    snaps[100] = dataclasses.replace(mixed, mixed_source="nasdaq_chain")
    env.session(DAY, snaps=[*snaps, *foreign])
    env.run(now=after(DAY))
    rec = env.doc()["sessions"][DAY.isoformat()]
    assert rec["decision"]["book"]["foreign_snapshots"] == len(foreign)
    assert rec["decision"]["book"]["mixed_snapshots"] == 1
    assert rec["grades"]["F-FOLLOW"]["gross_s0_usd"] == pytest.approx(54.0)
    assert rec["decision"]["book"]["snapshots"] == 389


def test_a_pre_registration_night_was_pooled_with_a_registered_night(env):
    env.session(OCT1).session(DAY)
    ra.main(env.args("--start", OCT1.isoformat()), now=after(DAY2))
    doc = env.doc()
    assert doc["sessions"][OCT1.isoformat()]["tier"] == "pre_registration"
    assert doc["summary"]["sessions_registered"] == 1
    assert doc["summary"]["sessions_pre_registration"] == 1
    assert doc["summary"]["arms"]["F-FOLLOW"]["scored"] == 1


def test_a_pre_registration_night_was_processed_by_default(env):
    """Without a range the replay starts at the first registered night, not at the oldest book."""
    env.session(OCT1).session(DAY)
    env.run(now=after(DAY2))
    assert sorted(env.doc()["sessions"]) == [DAY.isoformat()]


def test_the_flip_replay_with_no_recorded_book_concluded_anything(env, capsys):
    assert env.run(now=after(DAY)) == ra.INSUFFICIENT_EXIT
    assert "NO FINDING" in capsys.readouterr().out
    assert not env.out.exists()


def test_a_session_whose_replay_raised_was_written_as_a_permanent_record(env, monkeypatch):
    """A transient failure is not stored: the next run retries the night."""
    env.session(DAY).quiet(DAY2)
    real = ra.process_session

    def flaky(parquet, day, **kw):
        if day == DAY:
            raise RuntimeError("adapter parity broken")
        return real(parquet, day, **kw)

    monkeypatch.setattr(ra, "process_session", flaky)
    env.run(now=after(DAY2))
    doc = env.doc()
    assert list(doc["sessions"]) == [DAY2.isoformat()]
    assert any("FAILED" in n and DAY.isoformat() in n for n in doc["notes"])
    monkeypatch.setattr(ra, "process_session", real)
    env.run(now=after(DAY2))
    assert sorted(env.doc()["sessions"]) == [DAY.isoformat(), DAY2.isoformat()]


def _pre_market_book(env, day=DAY):
    """What the recorder holds at 08:00 ET: three snapshots stamped 07:00 and no bars yet."""
    sup.write_book(env.parquet, sup.minutes((7, 0), (7, 2), day=day), day=day)


def test_a_run_before_the_open_stored_the_unplayed_day_as_not_recorded(env, capsys):
    """The option-book partition for today already exists at 08:00 (pre-market snapshots). Judging
    today then stored it as an immutable ``not_recorded`` session, lost the registered observation,
    and sent every later run to exit 7. A session that has not been played is not judged at all."""
    _pre_market_book(env)
    morning = at(8, 0, day=DAY)
    assert ra.refusal(morning) is None, "the pre-open run is allowed; it must also be harmless"
    ra.main(env.args(), now=morning)
    stored = env.doc()["sessions"] if env.out.exists() else {}
    assert DAY.isoformat() not in stored, "an unplayed session was stored as a permanent record"
    assert "not complete" in capsys.readouterr().out, "the skipped day was not named in the report"
    # the day is then played and recorded in full; the evening run must be able to score it
    env.session(DAY)
    code = env.run(now=after(DAY))
    rec = env.doc()["sessions"][DAY.isoformat()]
    assert rec["excluded_reason"] is None and rec["audit"] == []
    assert code != ra.MISMATCH_EXIT, "the evening run disagreed with the morning's stored record"
    assert env.doc()["summary"]["arms"]["F-FOLLOW"]["scored"] == 1


def test_the_flip_session_was_called_complete_before_its_own_close_and_guard():
    """Complete means 16:05 ET on its own date (13:05 on an early close), never earlier, never a
    session that does not exist."""
    def et(day, hh, mm):
        return dt.datetime.combine(day, dt.time(hh, mm), tzinfo=sup.ET)

    assert not ra.session_complete(DAY, et(DAY, 7, 0))
    assert not ra.session_complete(DAY, et(DAY, 12, 0))
    assert not ra.session_complete(DAY, et(DAY, 16, 4))
    assert ra.session_complete(DAY, et(DAY, 16, 5))
    assert ra.session_complete(DAY, et(DAY + dt.timedelta(days=1), 7, 0))
    half = dt.date(2026, 11, 27)
    assert not ra.session_complete(half, et(half, 13, 4)) and ra.session_complete(half, et(half, 13, 5))
    assert not ra.session_complete(dt.date(2026, 10, 10), et(dt.date(2026, 10, 12), 18, 0))


def test_an_explicit_range_stored_the_unplayed_day_as_not_recorded(env):
    """The same guard on the ``--start`` path: a range that reaches today must not store it early."""
    env.session(DAY)
    _pre_market_book(env, DAY2)
    env.run("--start", DAY.isoformat(), now=at(8, 0, day=DAY2))
    assert sorted(env.doc()["sessions"]) == [DAY.isoformat()]


def test_a_stored_night_was_reprocessed_every_run(env, monkeypatch):
    """Without a range, a night already in the file is not recomputed (only today's is)."""
    env.session(DAY).quiet(DAY2)
    env.run(now=after(DAY))
    seen = []
    real = ra.process_session

    def spy(parquet, day, **kw):
        seen.append(day)
        return real(parquet, day, **kw)

    monkeypatch.setattr(ra, "process_session", spy)
    env.run(now=after(DAY2))
    assert seen == [DAY2], "a stored night was reread, or the new one was skipped"
    seen.clear()
    ra.main(env.args("--start", DAY.isoformat()), now=after(DAY2))
    assert seen == [DAY, DAY2], "an explicit range must recompute and compare"


# ============================================================= the verdict codes
@pytest.mark.parametrize(("provenance", "code"), [("as_seen_live", 0), ("as_served_after", 5)])
def test_a_withheld_verdict_exited_zero(env, monkeypatch, provenance, code):
    """The exit code carries the verdict: 5 when a pass cannot be given, 0 when one is."""
    monkeypatch.setattr(fs, "stratum_of", lambda d, **kw: "primary")
    nets = [20.0 + ((i * 7) % 5) - 2 for i in range(30)]
    doc = sup.synthetic_doc(fs, nets, provenance=provenance)
    env.out.parent.mkdir(parents=True)
    env.out.write_text(json.dumps(doc))
    day = sup.trading_days(31)[-1]
    env.session(day)
    assert ra.main(env.args(), now=after(day)) == code
    assert env.doc()["summary"]["arms"]["F-FOLLOW"]["primary"]["n"] >= 30


# ================================================================== isolation
def test_the_flip_replay_opened_the_ledger(env, monkeypatch):
    """No sqlite connection of any kind is opened: this tool has no ledger to read."""
    def boom(*a, **k):
        raise AssertionError("the replay opened a database")

    monkeypatch.setattr(sqlite3, "connect", boom)
    env.session(DAY)
    assert env.run(now=after(DAY)) == ra.INSUFFICIENT_EXIT
    text = _SCRIPT.read_text()
    for needle in ("sqlite3", "roundtrips", "tbot.storage.trades", "--sqlite", "load_ledger"):
        assert needle not in text, needle
    assert "sqlite" not in Path(fs.__file__).read_text().lower()


def test_the_flip_replay_reached_the_network(env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the replay opened a socket")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    env.session(DAY)
    assert env.run(now=after(DAY)) == ra.INSUFFICIENT_EXIT


def test_the_flip_replay_called_a_model_or_a_broker():
    code = (
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {str(_SCRIPT.parents[1] / 'src')!r})\n"
        f"spec = importlib.util.spec_from_file_location('replay_probe', {str(_SCRIPT)!r})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['replay_probe'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "print('\\n'.join(sorted(sys.modules)))\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=180)
    loaded = set(run.stdout.split())
    assert "replay_probe" in loaded
    brokers = {m for m in loaded if m.startswith("tbot.broker")}
    assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.fees"}, sorted(brokers)
    for mod in ("tbot.app", "tbot.engine", "tbot.llm", "tbot.agents", "tbot.learning.shadow",
                "tbot.web", "tbot.paper_trading.web"):
        assert not [m for m in loaded if m == mod or m.startswith(mod + ".")], mod
    sdk = sorted(m for m in loaded if m.split(".")[0] in ("webull", "alpaca", "ib_insync"))
    assert not sdk, f"a brokerage SDK is loaded by the replay: {sdk}"


def test_the_flip_shadow_wrote_outside_its_own_file(env):
    env.session(DAY).quiet(DAY2)

    def tree():
        return {str(p.relative_to(env.tmp)): (p.stat().st_size, p.stat().st_mtime_ns)
                for p in env.tmp.rglob("*") if p.is_file()}

    before = tree()
    env.run(now=after(DAY2))
    changed = {k for k, v in tree().items() if before.get(k) != v}
    assert changed == {"out/flip_shadow.json"}, changed
    assert sorted(p.name for p in env.out.parent.iterdir()) == ["flip_shadow.json"]


def test_the_flip_report_is_actually_called_by_something():
    """A component that is built, tested and never called is not a feature: trace it from main()."""
    tree = ast.parse(_SCRIPT.read_text())
    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("select_contract", "pick_at_budget", "price_structure", "hold_exit",
                 "official_open_from_bars", "round_trip_fees", "find_first_leg", "grade_arm"):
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
    for name in ("refusal", "read_document", "process_session", "build_timeline", "build_chains",
                 "load_series", "decision_snapshot_keys", "evaluate_session", "merge_record",
                 "build_summary", "build_view", "new_document", "exit_code_for",
                 "write_atomically", "render_report", "load_option_book", "iter_book_snapshots",
                 "adapter_mismatches", "leg_from_book", "chain_view", "records", "market_date"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"
