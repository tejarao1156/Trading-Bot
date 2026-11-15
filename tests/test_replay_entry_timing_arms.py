"""The ENTRY-ARMS-2 half of the entry-arms replay script (``scripts/replay_entry_arms.py``).

What is guarded here is not the arithmetic (``tests/test_entry_timing_arms.py`` does that) but the
seams: that the timing arms are computed in the same run and the same file as the DRIVE-WAIT arms,
that nothing they record, hash or fail can reach a DRIVE-WAIT row, and that something reads and
calls them. Every test is named after a mistake and was proved by reinstating it.

Nothing here uses the network, a broker, a model or the live ledger: every book is a synthetic
parquet under ``tmp_path``.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from tbot.shadow_learning.research import entry_arms as ea
from tbot.storage.roundtrips import RoundTrip
from tests._entry_arms_support import CALL, DAY, OPEN_PX, S, full_day, write_book
from tests._entry_arms_support import at as _at
from tests._entry_timing_support import bars_from_closes, drive_prints, write_minute_bars
from tests.legacy_drive_trigger import legacy_drive_trigger  # noqa: F401

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_entry_arms.py"
_NIGHTLY = Path(__file__).resolve().parents[1] / "scripts" / "nightly_learning.py"
UTC = dt.UTC
DAY2 = DAY + dt.timedelta(days=1)
AFTER = _at(18, 0)                    # Tue 29 Sep, 18:00 ET: after the 16:05 guard


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ra = _load(_SCRIPT, "replay_entry_arms")

# the move peaks 100.9, gives back .4 on bar 5, and bar 7 is the first green bar: a signal
# served final at 09:38:02 and a fill on the 09:38:05 snapshot
W1 = [100.2, 100.5, 100.8, 100.9, 100.7, 100.5, 100.45, 100.6]
FLAT_TAIL = [W1[-1]] * 81


def wait_snaps(day: dt.date = DAY, *, bid: float = 1.00):
    """Snapshots whose prints follow ``W1``; the call is 1.02 until the fill snapshot, then 1.10."""
    def ask(t):
        return 1.02 if t < _at(9, 38, 3, day=day) else 1.10

    return full_day(drive_prints(W1 + FLAT_TAIL, day=day), day=day, bid=bid, ask=ask)


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.parquet = tmp / "parquet"
        self.data = tmp / "data"
        self.out = tmp / "entry_arms.json"
        self.sqlite = tmp / "no-such-ledger.sqlite3"

    def session(self, snaps, day=DAY, *, lag_s: float = 2.0, closes=None):
        write_book(self.parquet, snaps, day=day)
        bars = bars_from_closes(closes if closes is not None else W1 + FLAT_TAIL, day=day,
                                lag_s=lag_s)
        write_minute_bars(self.data, day, bars)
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
def without_timing(monkeypatch):
    """The replay as it was before ENTRY-ARMS-2: every session computed for DRIVE-WAIT alone."""
    real = ra.process_session

    def only_wait(parquet, day, **kw):
        kw["want_timing"] = False
        return real(parquet, day, **kw)

    monkeypatch.setattr(ra, "process_session", only_wait)


def _drive_wait_part(payload: dict) -> dict:
    """Everything the DRIVE-WAIT section wrote, which no timing arm may touch."""
    keep = ("schema", "registry_hash", "protocol", "venue", "source", "price_basis", "sessions",
            "fires", "records", "summary", "as_of_market_date")
    return {k: payload[k] for k in keep}


# ================================================================ the same run
def test_the_timing_section_was_written_beside_the_drive_wait_rows(env, capsys):
    env.session(wait_snaps())
    code = env.run()
    out = capsys.readouterr().out
    p = env.payload()
    t = p["timing"]
    assert code == ra.INSUFFICIENT_EXIT == 4
    assert t["registry_hash"] == ea.timing_registry_hash(ra.rule_config())
    assert t["schema"] == ea.TIMING_SCHEMA_VERSION and "protocol" in t
    assert t["sessions"][DAY.isoformat()]["status"] == "computed"
    assert t["fires"], "no timing fire on a session that has a +0.50% print at 09:32"
    per_fire = len(ea.TIMING_ARMS) * len(ea.TIMING_HOLDS_MIN)
    assert len(t["records"]) == len(t["fires"]) * per_fire
    assert {r["arm"] for r in t["records"]} == {a.name for a in ea.TIMING_ARMS}
    assert {r["venue"] for r in t["records"]} == {"webull"}
    assert {r["source"] for r in t["records"]} == {"webull_chain"}
    assert {r["price_basis"] for r in t["records"]} == {"recorded"}
    assert set(t["summary"]["arms"]) == set(ea.TIMING_JUDGED)
    assert "ENTRY TIMING (ENTRY-ARMS-2)" in out and "DESCRIPTION, NOT A FINDING" in out


def test_the_timing_section_changed_a_drive_wait_row(env, tmp_path, monkeypatch):
    """The same book, with and without the timing arms: every DRIVE-WAIT key identical."""
    real = ra.process_session

    def only_wait(parquet, day, **kw):
        kw["want_timing"] = False
        return real(parquet, day, **kw)

    env.session(wait_snaps())
    env.session(wait_snaps(DAY2), day=DAY2)
    monkeypatch.setattr(ra, "process_session", only_wait)
    env.run()
    without = _drive_wait_part(env.payload())
    assert env.payload()["timing"]["records"] == []
    monkeypatch.undo()
    other = Env(tmp_path / "with")
    other.session(wait_snaps())
    other.session(wait_snaps(DAY2), day=DAY2)
    other.run()
    got = other.payload()
    assert got["timing"]["records"], "the timing arms did not run"
    assert _drive_wait_part(got) == without, "a DRIVE-WAIT key moved when the timing arms ran"


def test_a_new_arm_resolved_an_older_row(env, without_timing, monkeypatch):
    """A date already computed for DRIVE-WAIT is computed again for the new arms alone.

    The new arms' result for that date carries no DRIVE-WAIT rows (it never computed any). If
    the merge took it for a recomputation of the DRIVE-WAIT section, the date's older rows would
    be replaced by nothing. They must come out byte for byte as they were.
    """
    env.session(wait_snaps())
    env.run()                                   # the file as it was before ENTRY-ARMS-2
    before = env.payload()
    assert before["records"] and before["timing"]["records"] == [], "the fixture has no wait rows"
    monkeypatch.undo()                          # now the timing arms exist
    real_chains = ra._chains

    def noted(*a, **k):
        chains, chain_notes = real_chains(*a, **k)
        return chains, [*chain_notes, "a note the book reader made"]

    monkeypatch.setattr(ra, "_chains", noted)
    env.run()
    after = env.payload()
    assert _drive_wait_part(after) == _drive_wait_part(before), "an older row was resolved"
    assert after["notes"] == before["notes"], "a timing-only date added to the DRIVE-WAIT notes"
    assert "a note the book reader made" in after["timing"]["notes"]
    assert after["timing"]["sessions"][DAY.isoformat()]["status"] == "computed"
    assert after["timing"]["records"]
    # the two sections' key spaces are separate lists: nothing in one is the other's row
    wait_keys = {r["key"] for r in after["records"]}
    assert all(r["arm"] in {a.name for a in ea.ARMS} for r in after["records"])
    assert not {r["arm"] for r in after["records"]} & {"FADE", "WAIT_PULLBACK", "NEAR_MONEY",
                                                       "LATE_SKIP"}
    assert wait_keys and all(r["schema"] == ea.TIMING_SCHEMA_VERSION
                             for r in after["timing"]["records"])


def test_a_file_with_no_timing_section_recomputed_the_drive_wait_rows(env, monkeypatch):
    """A file written before ENTRY-ARMS-2 has its timing section built; wait is not redone."""
    env.session(wait_snaps())
    env.run()
    first = env.payload()
    calls = []
    real = ra.process_session

    def spy(parquet, day, **kw):
        calls.append((day, kw.get("want_wait"), kw.get("want_timing")))
        return real(parquet, day, **kw)

    monkeypatch.setattr(ra, "process_session", spy)
    stale = dict(first)
    stale.pop("timing")
    env.out.write_text(json.dumps(stale))
    env.run()
    assert calls == [(DAY, False, True)], calls
    assert _drive_wait_part(env.payload()) == _drive_wait_part(first)


# ============================================================ it can never raise
def test_a_timing_failure_stopped_the_drive_wait_rows(env, monkeypatch):
    env.session(wait_snaps())
    env.run()
    want = _drive_wait_part(env.payload())
    env.out.unlink()

    def boom(*a, **k):
        raise RuntimeError("timing arm blew up")

    monkeypatch.setattr(ea, "decide_timing", boom)
    assert env.run() == ra.INSUFFICIENT_EXIT, "a timing failure moved the exit code"
    p = env.payload()
    assert _drive_wait_part(p) == want
    t = p["timing"]
    assert t["sessions"][DAY.isoformat()]["status"] == ea.STATUS_UNLOADABLE
    assert t["records"] == [] and t["fires"] == []
    assert any("timing arms FAILED" in n and "timing arm blew up" in n for n in t["notes"])
    assert not any("timing arm blew up" in n for n in p["notes"]), \
        "the failure was written into the DRIVE-WAIT notes"


def test_a_timing_summary_failure_stopped_the_report(env, monkeypatch, capsys):
    env.session(wait_snaps())

    def boom(*a, **k):
        raise ValueError("summary exploded")

    monkeypatch.setattr(ea, "build_timing_summary", boom)
    assert env.run() == ra.INSUFFICIENT_EXIT
    p = env.payload()
    assert p["timing"]["summary"]["verdict"]["status"] == "unloadable"
    assert p["records"], "the DRIVE-WAIT rows were lost"
    out = capsys.readouterr().out
    assert "could not be rendered" in out and "VERDICT: INSUFFICIENT" in out


def test_a_timing_render_failure_stopped_the_drive_wait_exit(env, monkeypatch, capsys):
    env.session(wait_snaps())
    monkeypatch.setattr(ra, "render_timing_report",
                        lambda t: (_ for _ in ()).throw(KeyError("arms")))
    assert env.run() == ra.INSUFFICIENT_EXIT
    assert "could not be rendered" in capsys.readouterr().out


# --- the doors a timing failure could reach DRIVE-WAIT through (rule J0, one test each) ---
def _whole_drive_wait(payload: dict) -> dict:
    """Every DRIVE-WAIT key the file holds, notes included. Only the clock and ``timing`` go."""
    return {k: v for k, v in payload.items() if k not in ("generated_at", "timing")}


def _boom(message: str):
    def raiser(*a, **k):
        raise RuntimeError(message)

    return raiser


def _door(env, monkeypatch, inject) -> tuple[dict, int, dict]:
    """A clean run, then the same book with one failure armed: (clean payload, exit, payload)."""
    env.session(wait_snaps())
    assert env.run() == ra.INSUFFICIENT_EXIT
    clean = env.payload()
    assert len(clean["records"]) == 8 and len(clean["fires"]) == 1
    env.out.unlink()
    inject(monkeypatch)
    code = env.run()
    return clean, code, env.payload()


def _drive_wait_untouched(clean: dict, code: int, got: dict) -> None:
    assert code == ra.INSUFFICIENT_EXIT, "a timing failure moved the exit code"
    assert _whole_drive_wait(got) == _whole_drive_wait(clean), \
        "a timing failure changed what the DRIVE-WAIT section recorded"
    assert len(got["records"]) == len(clean["records"]) == 8


def test_a_timing_snapshot_key_failure_took_the_drive_wait_rows(env, monkeypatch):
    """The keys the timing arms read are worked out inside the timing plan's guard."""
    clean, code, got = _door(env, monkeypatch, lambda mp: mp.setattr(
        ea, "timing_snapshot_keys", _boom("a snapshot key could not be derived")))
    _drive_wait_untouched(clean, code, got)
    t = got["timing"]
    assert t["sessions"][DAY.isoformat()]["status"] == ea.STATUS_UNLOADABLE
    assert t["records"] == [] and any("a snapshot key could not be derived" in n
                                      for n in t["notes"])


def test_a_parity_error_on_a_timing_only_snapshot_took_the_drive_wait_rows(env, monkeypatch):
    """A bad recorded row on a snapshot only the timing arms read, in a chain load of its own.

    09:38:05 is WAIT_PULLBACK's fill snapshot; DRIVE-WAIT fires at 09:46:05 and never reads it.
    """
    real = ra._chains
    bad = _at(9, 38, 5).isoformat()

    def parity(parquet, frame, day, keys):
        if any(bad in k for k in keys):
            raise RuntimeError("adapter parity broken on TSLA261002C00375000: ask: recorded 1.1")
        return real(parquet, frame, day, keys)

    clean, code, got = _door(env, monkeypatch, lambda mp: mp.setattr(ra, "_chains", parity))
    _drive_wait_untouched(clean, code, got)
    t = got["timing"]
    assert t["sessions"][DAY.isoformat()]["status"] == ea.STATUS_UNLOADABLE
    assert any("adapter parity broken" in n for n in t["notes"])
    assert not any("adapter parity" in n for n in got["notes"])


def test_a_bad_row_for_a_timing_only_contract_took_the_drive_wait_rows(env, monkeypatch):
    """The put only FADE buys cannot be read: its series is loaded in a call of its own."""
    real = ra._series

    def series(parquet, day, symbols):
        if any(s.endswith("P00335000") for s in symbols):
            raise ValueError("a naive timestamp in a recorded row")
        return real(parquet, day, symbols)

    clean, code, got = _door(env, monkeypatch, lambda mp: mp.setattr(ra, "_series", series))
    _drive_wait_untouched(clean, code, got)
    t = got["timing"]
    assert t["sessions"][DAY.isoformat()]["status"] == ea.STATUS_UNLOADABLE
    assert any("a naive timestamp" in n for n in t["notes"])


@pytest.mark.parametrize("poison", [float("nan"), {"a", "b"}], ids=["nan", "a-set"])
def test_a_non_json_value_in_the_timing_section_lost_the_whole_file(env, monkeypatch, poison):
    """A value the file cannot hold, past every ``_clean``: the section fails, the file is written.

    Before the section was serialised inside its own guard this was exit 1 and no file at all.
    """
    real = ea.timing_records

    def poisoned(*a, **k):
        rows = real(*a, **k)
        rows[0]["detail"] = {"x": poison}
        return rows

    clean, code, got = _door(env, monkeypatch, lambda mp: mp.setattr(ea, "timing_records", poisoned))
    _drive_wait_untouched(clean, code, got)
    t = got["timing"]
    assert t["failed"] is True and t["records"] == [] and t["fires"] == []
    assert t["failure"].startswith("timing section failed: ")
    assert t["summary"]["verdict"]["status"] == "unloadable"
    assert any(n.startswith("timing section failed: ") for n in t["notes"])


def test_a_timing_registry_failure_stopped_the_run(env, monkeypatch):
    clean, code, got = _door(env, monkeypatch, lambda mp: mp.setattr(
        ea, "timing_registry_hash", _boom("the timing protocol could not be built")))
    _drive_wait_untouched(clean, code, got)
    t = got["timing"]
    assert t["failed"] is True and "the timing registry could not be built" in t["failure"]
    assert t["records"] == []


def test_a_damaged_timing_section_on_file_stopped_the_run(env):
    env.session(wait_snaps())
    env.run()
    clean = env.payload()
    doc = dict(clean)
    doc["timing"] = {**clean["timing"], "sessions": ["not", "a", "mapping"]}
    env.out.write_text(json.dumps(doc))
    assert env.run() == ra.INSUFFICIENT_EXIT
    got = env.payload()
    assert _whole_drive_wait(got) == _whole_drive_wait(clean)
    assert got["timing"]["sessions"][DAY.isoformat()]["status"] == "computed"
    assert got["timing"]["records"] == clean["timing"]["records"]
    assert any("damaged" in n for n in got["timing"]["notes"])


def test_the_timing_verdict_decided_the_exit_code(env, monkeypatch):
    """The exit code is the DRIVE-WAIT verdict's alone."""
    env.session(wait_snaps())
    real = ea.build_timing_summary

    def loud(*a, **k):
        out = real(*a, **k)
        out["verdict"] = {"status": "rule satisfied", "reason": "pretend"}
        return out

    monkeypatch.setattr(ea, "build_timing_summary", loud)
    assert env.run() == ra.INSUFFICIENT_EXIT


# ================================================================ the registry
def test_a_changed_timing_registry_refused_the_drive_wait_run(env, capsys):
    env.session(wait_snaps())
    env.run()
    doc = env.payload()
    wait_before = _drive_wait_part(doc)
    doc["timing"]["registry_hash"] = "0123456789abcdef"
    doc["timing"]["records"].append({**doc["timing"]["records"][0], "key": "ghost|FADE|30"})
    env.out.write_text(json.dumps(doc))
    code = env.run()
    assert code == ra.INSUFFICIENT_EXIT and code != ra.REGISTRY_CHANGED_EXIT
    p = env.payload()
    assert p["timing"]["registry_hash"] == ea.timing_registry_hash(ra.rule_config())
    assert not [r for r in p["timing"]["records"] if "ghost" in r["key"]], "an old registry pooled"
    assert any("new trial" in n for n in p["timing"]["notes"])
    assert _drive_wait_part(p) == wait_before


def test_a_changed_drive_wait_registry_was_pooled_by_the_timing_section(env, monkeypatch, capsys):
    """The DRIVE-WAIT refusal is unchanged: exit 6, nothing written, the timing section untouched."""
    env.session(wait_snaps())
    env.run()
    before = env.out.read_bytes()
    changed = tuple(dataclasses.replace(a, delay_min=12) if a.name == "W10" else a
                    for a in ea.ARMS)
    monkeypatch.setattr(ea, "ARMS", changed)
    assert env.run() == ra.REGISTRY_CHANGED_EXIT == 6
    assert env.out.read_bytes() == before


# ================================================================ the file
def test_a_rerun_duplicated_a_timing_record(env):
    env.session(wait_snaps())
    env.run()
    first = env.payload()["timing"]
    env.run()
    again = env.payload()["timing"]
    env.run("--recompute", now=AFTER + dt.timedelta(hours=1))
    third = env.payload()["timing"]
    assert first["records"] == again["records"] == third["records"]
    assert first["fires"] == again["fires"] == third["fires"]
    assert len({r["key"] for r in third["records"]}) == len(third["records"])


def test_a_recomputed_timing_date_left_an_orphan_record_behind(env):
    env.session(wait_snaps())
    env.run()
    doc = env.payload()
    doc["timing"]["records"].append({**doc["timing"]["records"][0], "key": "2026-09-29|ghost|FADE|30"})
    doc["timing"]["fires"].append({**doc["timing"]["fires"][0], "key": "2026-09-29|ghost"})
    env.out.write_text(json.dumps(doc))
    env.run("--recompute")
    t = env.payload()["timing"]
    assert not [r for r in t["records"] if "ghost" in r["key"]]
    assert not [f for f in t["fires"] if "ghost" in f["key"]]


def test_a_session_the_machine_slept_through_gave_timing_rows(env):
    awake = [s for s in wait_snaps() if s.ingest < _at(10, 30)]
    env.session(awake)
    env.run()
    t = env.payload()["timing"]
    assert t["sessions"][DAY.isoformat()]["status"] == ea.STATUS_NOT_RECORDED
    assert t["records"] == [] and t["fires"] == []
    assert t["summary"]["sessions_computed"] == 0


def test_a_day_with_no_book_counted_as_zero_pnl(env):
    only_foreign = [S(s.ingest, s.und, source="nasdaq_chain") for s in wait_snaps()]
    env.session(only_foreign)
    env.session(wait_snaps(DAY2), day=DAY2)
    env.run()
    t = env.payload()["timing"]
    assert t["sessions"][DAY.isoformat()]["status"] == ea.STATUS_NO_SNAPSHOTS
    assert not [r for r in t["records"] if r["market_date"] == DAY.isoformat()]
    assert t["sessions"][DAY2.isoformat()]["status"] == "computed"
    assert env.payload()["timing"]["summary"]["sessions_excluded"] == {
        DAY.isoformat(): ea.STATUS_NO_SNAPSHOTS}


def test_a_session_with_no_official_open_was_given_timing_rows(env):
    env.session(wait_snaps(), closes=[100.2])
    (env.data / "bars" / f"webull-{DAY.isoformat()}.jsonl").write_text("")
    env.run()
    t = env.payload()["timing"]
    assert t["sessions"][DAY.isoformat()]["status"] == ea.STATUS_NO_OPEN
    assert t["records"] == []


# ================================================================ end to end rows
def test_the_timing_rows_replayed_to_the_hand_computed_cents(env):
    env.session(wait_snaps())
    env.run()
    t = env.payload()["timing"]
    first = min(t["fires"], key=lambda f: f["fire_ts"])
    assert first["fire_ts"] == _at(9, 32, 5).isoformat() and first["direction"] == "up"
    rows = {(r["arm"], r["hold_min"]): r for r in t["records"] if r["fire_ts"] == first["fire_ts"]}
    # the baseline buys the call at the fire snapshot's ask 1.02 and sells at the bid 1.00
    assert rows["W0", 30]["s0"]["entry_ask"] == pytest.approx(1.02)
    assert rows["W0", 30]["s0"]["pnl_usd"] == pytest.approx(-2.12)
    # the fade buys the put at its own ask (the same 1.02 in this book)
    assert rows["FADE", 30]["right"] == "P" and rows["FADE", 30]["symbol"].endswith("P00335000")
    assert rows["FADE", 30]["s0"]["pnl_usd"] == pytest.approx(-2.12)
    # the wait buys the CALL at the fill snapshot's ask 1.10: 09:38:05, the next snapshot
    wait = rows["WAIT_PULLBACK", 30]
    assert wait["traded"] and wait["symbol"] == CALL
    assert wait["s0"]["fill_at"] == _at(9, 38, 5).isoformat()
    assert wait["s0"]["entry_ask"] == pytest.approx(1.10)
    assert wait["s0"]["pnl_usd"] == pytest.approx(-10.12)
    assert wait["detail"]["signal_bar"] == _at(9, 37, 0).isoformat()
    # the near-money arm finds nothing at delta 0.30 and says so; the refusal arm took the trade
    assert not rows["NEAR_MONEY", 30]["traded"]
    assert rows["NEAR_MONEY", 30]["reason_code"] == "no_contract"
    assert rows["LATE_SKIP", 30]["traded"] and not rows["LATE_SKIP", 30]["skipped"]


def test_late_skip_avoided_trades_reached_the_cells_with_the_right_sign(env):
    """A drive already +2.0% off the open: the arm declines it and the baseline's loss is its gain."""
    snaps = full_day(lambda t: OPEN_PX if t < _at(9, 32) else OPEN_PX * 1.02, day=DAY,
                     bid=1.00, ask=1.02)
    env.session(snaps, closes=[102.0] * 90)
    env.run()
    t = env.payload()["timing"]
    first = min(t["fires"], key=lambda f: f["fire_ts"])
    assert first["move"] == pytest.approx(0.02)
    cell = t["summary"]["arms"]["LATE_SKIP"]["primary"]
    assert cell["S0"]["pairs"] >= 1 and cell["S0"]["better"] >= 1 and cell["S0"]["worse"] == 0
    act = t["summary"]["arms"]["LATE_SKIP"]["activity"]
    assert act["not_bought"] == {"skipped_late_move": act["fires"]} and act["bought"] == 0
    skipped = [r for r in t["records"] if r["arm"] == "LATE_SKIP" and r["hold_min"] == 30]
    assert all(r["skipped"] and r["s0"]["pnl_usd"] is None for r in skipped)


def test_a_session_whose_bars_were_written_after_the_fact_signalled_a_wait(env):
    env.session(wait_snaps(), lag_s=3 * 86400.0)
    env.run()
    t = env.payload()["timing"]
    waits = [r for r in t["records"] if r["arm"] == "WAIT_PULLBACK" and r["hold_min"] == 30]
    assert waits and all(not r["traded"] for r in waits)
    assert {r["reason_code"] for r in waits} == {"bars_not_held_in_time"}
    assert t["summary"]["arms"]["WAIT_PULLBACK"]["activity"]["bought"] == 0


def test_the_timing_fire_window_followed_the_pinned_wait_start(env):
    env.session(wait_snaps())
    env.run()
    p = env.payload()
    assert [f["fire_ts"] for f in p["fires"]][:1] == [_at(9, 46, 5).isoformat()]
    assert [f["fire_ts"] for f in p["timing"]["fires"]][:1] == [_at(9, 32, 5).isoformat()]
    assert p["timing"]["protocol"]["fire"]["start_min"] == 1.0


# ================================================================ real trades
def _trip(venue: str, *, drive: dict | None, strategy: str = "opening_drive",
          exit_venue: str | None = None, net_move: float = -0.5):
    why = {"strategy": strategy}
    if drive is not None:
        why["drive"] = drive
    return RoundTrip(
        occ_symbol=CALL, quantity=1, entry_price=1.50, exit_price=1.00 + net_move * 0.0,
        entry_fees=0.05, exit_fees=0.07, opened_at=_at(10, 24), closed_at=_at(12, 24),
        why_bought=why, entry_venue=venue, exit_venue=exit_venue or venue, entry_order_id="o1")


def test_late_skip_listed_a_simulated_trip_as_a_real_trade(monkeypatch):
    trips = [_trip("webull", drive={"direction": "up", "move": 0.0199}),
             _trip("simulator", drive={"direction": "up", "move": 0.03}),
             _trip("webull", drive={"direction": "up", "move": 0.03}, exit_venue="simulator"),
             _trip("webull", drive={"direction": "up", "move": 0.03}, strategy="news"),
             _trip("webull", drive=None),
             _trip("webull", drive={"direction": "sideways", "move": float("nan")})]
    monkeypatch.setattr(ra, "load_ledger_round_trips", lambda path: (trips, []))
    got, notes = ra.read_real_drive_trades("ignored")
    assert len(got) == 3, "a simulated, mixed or foreign-strategy trip was listed as real"
    assert [t.move for t in got] == [0.0199, None, None]
    assert [t.direction for t in got] == ["up", None, None]
    assert got[0].net_usd == pytest.approx((1.00 - 1.50) * 100.0 - 0.12)
    assert any("not real webull trips" in n for n in notes)


def test_the_real_trades_were_read_from_a_ledger_opened_for_writing(tmp_path, monkeypatch):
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
    trades, _notes = ra.read_real_drive_trades(ledger)
    assert trades == [] and seen, "the ledger was never opened"
    assert all("mode=ro" in s for s in seen), seen
    assert ledger.read_bytes() == before


def test_an_unreadable_ledger_stopped_the_timing_section(env):
    env.session(wait_snaps())
    env.run()
    t = env.payload()["timing"]
    assert t["summary"]["late_skip_real"]["trades"] == 0
    assert any("LATE_SKIP has no real trades to list" in n for n in t["notes"])


def test_the_real_trades_reached_the_report(env, monkeypatch, capsys):
    day = dt.date(2026, 9, 28)
    trade = ea.RealDriveTrade(day, _at(10, 21, day=day), _at(11, 21, day=day), CALL, "down",
                              -0.0191, 2.88)
    monkeypatch.setattr(ra, "read_real_drive_trades", lambda path: ([trade], []))
    env.session(wait_snaps())
    env.run()
    out = capsys.readouterr().out
    assert "LATE_SKIP ON REAL TRADES" in out and "1 would have been skipped" in out
    assert "move -1.91% made +$2.88" in out
    real = env.payload()["timing"]["summary"]["late_skip_real"]
    assert real["would_skip"] == 1 and real["cell"]["insufficient"] is True


# ============================================================ called and read
def _calls(tree: ast.Module) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        names: set[str] = set()
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Name):
                    names.add(c.func.id)
                elif isinstance(c.func, ast.Attribute):
                    names.add(c.func.attr)
        out[fn.name] = names
    return out


def test_the_timing_arms_are_actually_called_by_something():
    """A component that is built, tested and never called is not a feature.

    Traced from ``main``: the writer is the replay script; its cycle is the nightly runner's
    ``entry_arms`` row, which this test also reads, so the timing arms run when that row does.
    """
    calls = _calls(ast.parse(_SCRIPT.read_text()))
    reachable: set[str] = set()
    frontier = ["main"]
    while frontier:
        cur = frontier.pop()
        if cur in reachable:
            continue
        reachable.add(cur)
        frontier.extend(calls.get(cur, ()))
    for name in ("process_session", "minute_bars_from_book", "wait_signal", "decide_timing",
                 "timing_snapshot_keys", "timing_records", "fire_record", "merge_timing",
                 "build_timing_section", "build_timing_summary", "timing_registry_hash",
                 "render_timing_report", "render_timing_report_safely",
                 "read_real_drive_trades", "detect_fires", "price_arm", "write_atomically"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"
    # inside the module, the summary the script prints reaches every rule it claims to reuse
    inner = _calls(ast.parse((_SCRIPT.parents[1] / "src" / "tbot" / "shadow_learning" / "research"
                              / "entry_arms.py").read_text()))
    seen: set[str] = set()
    todo = ["build_timing_summary", "decide_timing"]
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        todo.extend(inner.get(cur, ()))
    for name in ("late_skip_real", "timing_cell", "skip_cell", "paired_cell", "summarise_cell",
                 "verdict", "decide_fade", "decide_wait_pullback", "decide_near_money",
                 "decide_late_skip", "decide_control", "pick_near_money", "decide_arm",
                 "pick_at_budget"):
        assert name in seen, f"the timing summary never reaches {name}"
    # and the function the timing arms are decided by is reached from the decisions' caller
    nl = _load(_NIGHTLY, "nightly_learning_for_timing")
    row = next(t for t in nl.TOOLS if t.key == "entry_arms")
    assert row.script == "replay_entry_arms.py" and row.output == "entry_arms.json"
    assert "--allow-non-trading-day" in row.args


def test_every_timing_arm_in_the_registry_has_a_reader_in_the_report(env, capsys):
    env.session(wait_snaps())
    env.run()
    out = capsys.readouterr().out
    p = env.payload()
    for arm in ea.TIMING_ARMS:
        if arm.role == ea.ROLE_CONTROL:
            continue
        assert arm.name in p["timing"]["summary"]["arms"], f"{arm.name} has no summary"
        assert f"TIMING VERDICT {arm.name}:" in out, f"{arm.name} has no line in the report"
    assert {a["name"] for a in p["timing"]["protocol"]["arms"]} \
        == {a.name for a in ea.TIMING_ARMS}


def test_the_nightly_digest_tail_showed_no_timing_verdict(env, capsys, monkeypatch):
    """The runner keeps the last 12 non-blank lines of output (``TAIL_LINES``).

    Fifteen timing notes (a damaged ledger, a changed registry, a failed session) must not push
    the verdicts out of what the digest keeps.
    """
    nl = _load(_NIGHTLY, "nightly_learning_for_tail")
    tail_n = next(t for t in nl.TOOLS if t.key == "entry_arms").tail_lines
    monkeypatch.setattr(ra, "read_real_drive_trades",
                        lambda path: ([], [f"timing note {i}" for i in range(15)]))
    env.session(wait_snaps())
    env.run()
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    tail = lines[-tail_n:]
    for arm in ea.TIMING_JUDGED:
        assert any(ln.startswith(f"TIMING VERDICT {arm}:") for ln in tail), \
            f"the digest's tail never shows {arm}'s verdict"
    assert any(ln.startswith("VERDICT: INSUFFICIENT") for ln in tail)


# ============================================================ off the trading path
def test_the_timing_arms_can_place_no_order():
    tree = ast.parse(_SCRIPT.read_text())
    modules: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules.update(f"{n.module}.{a.name}" for a in n.names)
    bad = sorted(m for m in modules if any(
        f in m for f in ("tbot.broker", "tbot.app", "tbot.engine", "webull", "TradeClient")))
    assert not bad, f"the replay imports a path that can place an order: {bad}"


def test_the_timing_floors_were_read_as_literals_instead_of_from_the_module(env, monkeypatch):
    env.session(wait_snaps())
    env.run()
    assert env.payload()["timing"]["protocol"]["floors"] == {
        "windows": ea.FLOOR_WINDOWS, "sessions": ea.FLOOR_SESSIONS}
    cell = env.payload()["timing"]["summary"]["arms"]["FADE"]["primary"]["S1"]
    assert cell["floor_windows"] == ea.FLOOR_WINDOWS == 30
    assert cell["floor_sessions"] == ea.FLOOR_SESSIONS == 15
