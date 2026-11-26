"""Fix group W1-2: the application shell -- boot, shutdown, the watchdog, and
the numbers the cycle hands the dashboard and the learning record.

Every test here is named after the mistake it catches and was watched failing
with that mistake in place. Where a guard could refuse something legitimate,
the other direction is pinned beside it: requirement zero is that nothing here
may make the bot worse at its job.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import socket
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

import tbot.app as app_mod
from tbot.app import Application, _print_lab, build, main
from tbot.broker.base import Fill
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.data.quote import ExtendedQuote
from tbot.data.spot import RotatingSpot
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.ops.supervisor import Watchdog
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RiskDecision, Verdict
from tbot.storage import signal_reading
from tbot.web.api import DashboardState
from tests.legacy_friday import LEGACY_FRIDAY

PY = sys.executable
SRC = str(Path(app_mod.__file__).resolve().parents[1])


@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _closure(fn, name: str):
    """A variable ``build`` closed over, read without changing ``build``."""
    for var, cell in zip(fn.__code__.co_freevars, fn.__closure__ or (), strict=True):
        if var == name:
            return cell.cell_contents
    raise AssertionError(f"{fn.__name__} does not close over {name!r}")


# ---------------------------------------------- 17: rank only what you can buy
def _propose_with_held(held_price: float):
    from tests.test_the_event_kink_filter_is_dead_on_every_tsla_expiration_day import (
        BACK,
        FRI,
        MON2,
        MONDAY,
        RICH,
        SPOT,
        TS,
        WED,
        WED2,
        _book,
        _cluster,
        _quote,
    )
    quotes = _book((MONDAY, 0.40), (WED, 0.45), (FRI, 0.45), (MON2, 0.45),
                   (WED2, 0.45),
                   buy=[_quote(390.0, "P", WED, bid=1.49, ask=1.51, delta=-0.22,
                               theta=-0.19, iv=0.45),
                        _quote(385.0, "P", WED2, bid=1.49, ask=1.51,
                               delta=-0.25, theta=-0.10, iv=0.45)])
    cfg = load_config(env={}) | LEGACY_FRIDAY | {"signal_desk_enabled": False}
    pf = Portfolio(starting_cash=float(cfg["capital"]))
    pf.apply_fill(Fill(occ_symbol=RICH, quantity=1, price=held_price, fees=0.0,
                       filled_at=TS.astimezone(dt.UTC) - dt.timedelta(hours=1)))
    state = DashboardState(config=cfg, portfolio=pf)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=SPOT, quotes=quotes, publisher_stamped=True)
    result = CycleResult(at=TS, level=Level.L4_FULL, market_open=True)
    app_mod._make_proposer(cfg, state)(snap, [_cluster()], result)
    return {s.row.occ_symbol for s in (state.signals or [])}, RICH, BACK


def test_a_held_contract_was_ranked_at_the_full_cap_while_r2_counts_what_is_held():
    """$150 already held in the contract, $152 more offered, $250 cap: R2 refuses
    $302 every cycle, so offering it spends a candidate on a certain rejection."""
    published, rich, back = _propose_with_held(1.50)
    assert rich not in published, (
        "the proposer ranked a contract R2 must refuse: $150 already held plus "
        "$152 more is over the $250 per-position cap")
    assert back in published, "the refusal reached a contract the book does not hold"


def test_a_held_contract_with_room_left_under_r2_is_still_ranked():
    """Requirement zero: $90 held plus $152 is $242, inside R2's $250."""
    published, rich, _back = _propose_with_held(0.90)
    assert rich in published, (
        "a held contract R2 would allow more of was withheld from ranking")


# ------------------------------- 21, 34, 45: the served process and its stop
_SERVE_PROBE = r'''
import os, signal, socket, sys, threading, time
sys.path.insert(0, sys.argv[4])      # this checkout's code; see _serve_probe
import tbot.app
assert tbot.app.__file__.startswith(sys.argv[4]), tbot.app.__file__
from tbot.app import build, _serve

data, port, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3]
app = build({"TBOT_DATA_DIR": data, "TBOT_DRY_RUN": "true"})
app.config["cycle_seconds"] = 0.2
events = []

def run_once(now=None):
    events.append("start")
    time.sleep(0.6)
    events.append("end")
    app.engine.cycles += 1

app.run_once = run_once

def kill():
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    while not (events and events[-1] == "start"):
        time.sleep(0.01)
    time.sleep(0.1)
    os.kill(os.getpid(), signal.SIGTERM)

if mode == "sigterm":
    threading.Thread(target=kill, daemon=True).start()
    code = _serve(app, port=port, max_cycles=None)
else:
    code = _serve(app, port=port, max_cycles=2)
print("RETURNED", code, flush=True)
print("STOPPED", app._stop, flush=True)
print("LAST", events[-1] if events else None, flush=True)
app.close()
print("CLOSED", flush=True)
'''


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve_probe(tmp_path, mode: str, timeout: float = 90.0):
    script = tmp_path / "probe.py"
    script.write_text(_SERVE_PROBE)
    # The source directory is handed over as an argument, not in PYTHONPATH:
    # this checkout's path contains "https:", and PYTHONPATH splits on ":", so
    # the child silently imported the venv's installed copy instead.
    return subprocess.run(
        [PY, str(script), str(tmp_path / "data"), str(_free_port()), mode, SRC],
        capture_output=True, text=True, timeout=timeout,
        stdin=subprocess.DEVNULL, cwd=str(tmp_path))


def test_sigterm_under_serve_killed_the_process_mid_cycle_and_skipped_close(tmp_path):
    """launchd stops the service with SIGTERM. uvicorn restores the handler it
    found -- the default, because the loop thread could not install one -- and
    re-raises, so the process died with close() skipped wherever the trading
    thread was. request_stop's promise is "finish the current cycle"."""
    out = _serve_probe(tmp_path, "sigterm")
    assert out.returncode == 0, (
        f"the process died on SIGTERM (rc {out.returncode}) instead of stopping "
        f"the loop and closing: {out.stderr[-2000:]}")
    lines = out.stdout.splitlines()
    assert "RETURNED 143" in lines, (
        "the stop must still exit non-zero so launchd's KeepAlive restarts it "
        f"exactly as before: {lines}")
    assert "STOPPED True" in lines, "the loop was never told to stop"
    assert "LAST end" in lines, "the cycle in flight was cut off mid-cycle"
    assert "CLOSED" in lines


def test_serve_with_a_cycle_count_never_exited_after_the_loop_stopped(tmp_path):
    """`tbot --serve --cycles 2`: the loop stopped after two cycles and uvicorn
    went on serving for ever, holding the instance lock."""
    try:
        out = _serve_probe(tmp_path, "cycles", timeout=60.0)
    except subprocess.TimeoutExpired:
        pytest.fail("the server kept running after the loop reached its count")
    lines = out.stdout.splitlines()
    assert out.returncode == 0, out.stderr[-2000:]
    assert "RETURNED 0" in lines and "CLOSED" in lines, lines


# ----------------------------- 22: one read of the ledger, not two answers
def _round_trip_at_webull(tmp_path) -> None:
    from tbot.broker.base import OrderStatus, PlacedOrder
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import record_order
    from tests.test_boot_venue_guard import UTC_OPEN, quote

    conn = connect(str(tmp_path / "tbot.sqlite3"))
    migrate(conn)
    occ = "TSLA260925C00397500"
    for i, (side, qty) in enumerate(((Side.BUY, 1), (Side.SELL, -1))):
        intent = OrderIntent(legs=[Leg(quote=quote(occ_symbol=occ), side=side)],
                             quantity=1, limit_price=1.40, submitted_at=UTC_OPEN)
        record_order(conn, PlacedOrder(
            order_id=f"webull-rt-{i}", idempotency_key=f"rt:{i}",
            status=OrderStatus.FILLED, intent=intent, submitted_at=UTC_OPEN,
            venue="webull",
            fills=[Fill(occ_symbol=occ, quantity=qty, price=1.40, fees=0.06,
                        filled_at=UTC_OPEN - dt.timedelta(days=1, minutes=-i),
                        spread_at_fill=0.04, venue="webull")]))
    conn.close()


def test_the_venue_history_was_read_a_second_time_and_that_read_failed_open(
        tmp_path, monkeypatch):
    """Boot read the ledger strictly for the book, then read it AGAIN,
    leniently, to learn which venues it had traded at. A failure on that second
    read answers `[]`, the venue history comes back `()`, and a flat Webull desk
    was handed a SimulatedBroker. One read, one answer."""
    from tbot.app import StrandedBookBroker
    from tbot.broker.simulator import SimulatedBroker
    from tests.test_boot_venue_guard import built

    _round_trip_at_webull(tmp_path)
    real = app_mod.load_fills

    def second_read_fails(conn, *, strict=False):
        if strict:
            return real(conn, strict=True)
        return []          # what the lenient reader answers on sqlite3.Error

    monkeypatch.setattr(app_mod, "load_fills", second_read_fails)
    a = built(tmp_path)
    try:
        assert not isinstance(a.engine.broker, SimulatedBroker), (
            "a flat desk whose ledger holds Webull fills was handed a simulator "
            "because a second, lenient read of the same ledger failed")
        assert isinstance(a.engine.broker, StrandedBookBroker)
    finally:
        a.close()


# ------------------- 23: a reading is graded only on a price after its horizon
def _pending_reading(conn, now: dt.datetime) -> None:
    cycle_at = now - dt.timedelta(minutes=6)
    assert signal_reading.record_reading(
        conn, cycle_at=cycle_at, market_date=cycle_at.astimezone(ET).date(),
        tag="probe", direction="up", confidence=0.6, spot_at=400.0,
        spot_source="cboe_delayed", horizon_min=5.0)


def _resolved(conn) -> list:
    return conn.execute(
        "SELECT resolved, correct FROM signal_reading WHERE tag='probe'"
    ).fetchall()


def test_a_reading_was_graded_on_a_price_fetched_before_its_horizon_ended(app):
    """Reading at T, good fetch at T+2, fetches fail after: at T+5 the claim
    was graded right or wrong on the T+2 price, before its window had ended."""
    now = dt.datetime.now(dt.UTC)
    _pending_reading(app.conn, now)
    early = now - dt.timedelta(minutes=3)       # before resolve_after (now - 1m)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=early,
                         ingest_ts=early, spot=410.0, quotes=[])
    app._record_signal_readings(None, snap)
    rows = _resolved(app.conn)
    assert rows and not rows[0]["resolved"], (
        "a five-minute claim was graded on a price observed before its five "
        "minutes were up")


def test_a_reading_is_still_graded_on_a_book_fetched_after_its_horizon(app):
    """Requirement zero: an ordinary due reading with a fresh book resolves."""
    now = dt.datetime.now(dt.UTC)
    _pending_reading(app.conn, now)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=now, ingest_ts=now,
                         spot=410.0, quotes=[])
    app._record_signal_readings(None, snap)
    rows = _resolved(app.conn)
    assert rows and rows[0]["resolved"] == 1 and rows[0]["correct"] == 1


# ---------------------------------- 26, 33: a watchdog that can end a hang
class _Loop:
    """The three things `_watch` reads off the application, and nothing else."""

    def __init__(self, timeout_s: float):
        self.watchdog = Watchdog(timeout_s=timeout_s)
        self._stop = False
        self._iterations = 0
        self.restarts_asked = 0

    def request_stop_loop(self):
        self.restarts_asked += 1


@pytest.fixture()
def fast_watch(monkeypatch):
    monkeypatch.setattr(app_mod, "WATCHDOG_CHECK_S", 0.05)
    monkeypatch.setattr(app_mod, "_WATCHDOG_POLL_S", 0.01)
    exits: list[int] = []
    monkeypatch.setattr(app_mod.os, "_exit", lambda code: exits.append(code))
    started: list = []

    def watch(loop):
        started.append((loop, app_mod._watch(loop)))
        return loop

    yield watch, exits
    for loop, thread in started:
        loop._stop = True
        thread.join(timeout=2.0)


def test_the_watchdog_could_not_end_a_hung_cycle_and_faked_its_heartbeat(fast_watch):
    """Its only remedy was a flag the hung loop never reads, and it beat the
    watchdog itself, so the stall read as intermittently healthy."""
    watch, exits = fast_watch
    loop = watch(_Loop(timeout_s=0.2))            # never beats, never returns
    deadline = time.monotonic() + 5.0
    while not exits and time.monotonic() < deadline:
        time.sleep(0.02)
    assert loop.restarts_asked >= 1, "the restart was never even asked for"
    assert exits == [app_mod.STALL_EXIT_CODE], (
        "a cycle that never returned was left hung: nothing exited the process "
        "so launchd could restart it and reconcile")
    assert loop.watchdog.beats == 0, (
        "the observer beat the watchdog, so a hung loop showed a fresh heartbeat")


def test_a_loop_that_keeps_beating_is_never_killed_by_the_watchdog(fast_watch):
    """Requirement zero: a healthy loop is never exited, however long it runs."""
    watch, exits = fast_watch
    loop = watch(_Loop(timeout_s=0.2))
    end = time.monotonic() + 1.5
    while time.monotonic() < end:
        loop.watchdog.beat()
        time.sleep(0.03)
    assert exits == [] and loop.restarts_asked == 0


def test_a_loop_whose_cycles_raise_is_restarted_not_killed_as_hung(fast_watch):
    """A cycle that raises never beats, but it returns: the loop is alive and
    the supervisor's restart is the remedy, not the process exit."""
    watch, exits = fast_watch
    loop = watch(_Loop(timeout_s=0.2))
    end = time.monotonic() + 1.5
    while time.monotonic() < end:
        loop._iterations += 1                      # a cycle ran and raised
        time.sleep(0.03)
    assert loop.restarts_asked >= 1
    assert exits == [], "a loop that is still iterating was killed as hung"


def test_a_slow_but_still_working_cycle_survives_a_single_timeouts_worth_of_silence(
        fast_watch):
    """Requirement zero, from the live near-miss of 2026-09-23: a restart was
    asked at 303s idle while the cycle was still making real HTTP progress,
    and it finished and restarted normally 335s after the ask -- about 5s
    short of what a single further `timeout_s` grace (the pre-fix bound)
    would have allowed before force-exiting the process. One more timeout of
    silence past the ask must not, by itself, kill a loop that has not been
    proven hung."""
    watch, exits = fast_watch
    timeout_s = 0.2
    loop = watch(_Loop(timeout_s=timeout_s))
    deadline = time.monotonic() + 5.0
    while loop.restarts_asked < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert loop.restarts_asked >= 1, "the restart was never even asked for"
    # No beat, no turn, for one more timeout's worth of silence past the ask --
    # exactly the pre-fix grace -- and still alive.
    time.sleep(timeout_s * 1.2)
    assert exits == [], (
        "the process was force-exited after only one more timeout of silence "
        "past the ask; the live near-miss shows a real cycle can still be "
        "working at that point")
    loop._iterations += 1                          # the cycle returns, alive
    time.sleep(timeout_s * 1.0)
    assert exits == [], "a cycle that returned was killed as hung anyway"


def test_a_cycle_still_silent_after_the_widened_grace_is_still_treated_as_hung(
        fast_watch):
    """The widened grace bounds a real hang later, not never: it must still
    exit a loop that never beats and never turns for long enough."""
    watch, exits = fast_watch
    timeout_s = 0.2
    watch(_Loop(timeout_s=timeout_s))              # never beats, never returns
    deadline = time.monotonic() + 5.0
    while not exits and time.monotonic() < deadline:
        time.sleep(0.02)
    assert exits == [app_mod.STALL_EXIT_CODE], (
        "widening the grace after a restart is asked left a truly hung loop "
        "with no way out")


# ------------------------- 27: the watchdog timeout follows the loop's cadence
def test_a_cycle_seconds_at_the_watchdog_timeout_declared_every_cycle_stalled(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
               "TBOT_CYCLE_SECONDS": "600"})
    try:
        assert a.watchdog.timeout_s > 600, (
            "a 600s cycle against a fixed 300s watchdog declares every healthy "
            "cycle a stall and forces a restart")
        assert a.watchdog.timeout_s >= 3 * 600
    finally:
        a.close()


def test_the_default_cadence_keeps_the_five_minute_watchdog(app):
    assert app.watchdog.timeout_s == 300.0


# --------------------------- 28: an indefinite loop keeps no result history
def test_an_indefinite_loop_kept_every_cycle_result_for_the_life_of_the_process(app):
    app.config["cycle_seconds"] = 0
    calls = {"n": 0}

    def run_once(now=None):
        calls["n"] += 1
        if calls["n"] >= 3:
            app._stop = True
        return types.SimpleNamespace(big=list(range(1000)))

    app.run_once = run_once
    kept = app.run(max_cycles=None)
    assert calls["n"] == 3
    assert kept == [], (
        "every CycleResult of an unbounded run was appended to a list nothing "
        "reads, for the life of the process")


def test_a_finite_run_still_returns_its_results(app):
    app.config["cycle_seconds"] = 0
    app.run_once = lambda now=None: "r"
    assert app.run(max_cycles=3) == ["r", "r", "r"]


# ----------------------- 29: a rejection row per contract, not per rule text
def test_one_rule_refusing_several_contracts_was_recorded_as_one_rejection_row(app):
    from tbot.risk.order import Leg, OrderIntent, Side
    from tests.test_boot_venue_guard import quote

    now = dt.datetime(2026, 9, 23, 15, 0, tzinfo=dt.UTC)
    result = CycleResult(at=now, level=Level.L4_FULL, market_open=True)
    for occ in ("TSLA260925C00400000", "TSLA260925C00405000"):
        intent = OrderIntent(legs=[Leg(quote=quote(occ_symbol=occ), side=Side.BUY)],
                             quantity=1, limit_price=1.0, submitted_at=now)
        d = RiskDecision(allowed=False, verdicts=[
            Verdict(rule="R15", passed=False, detail="exposure over the ceiling")])
        result.decisions.append(d)
        result.priced_candidates.append((intent, d))
    app._record_refusals(now, result)
    n = app.conn.execute(
        "SELECT COUNT(*) FROM rejection WHERE rule_code='R15'").fetchone()[0]
    assert n == 2, (
        "two contracts refused by one portfolio rule collapsed into one row, "
        "so the record cannot say which contracts were refused")


# ------------------------- 30: a spot reading carries its own age
def _q(*, extended=None, extended_at=None, fetched_at) -> ExtendedQuote:
    return ExtendedQuote(symbol="TSLA", close=380.0, session="x",
                         extended=extended, extended_at=extended_at,
                         fetched_at=fetched_at)


@pytest.mark.usefixtures("offline_world")
def test_an_hour_old_extended_print_voted_as_a_fresh_spot_reading(app):
    """Stamped with the cycle time, a 55-minute-old after-hours print entered
    the consensus as a zero-age reading against a 300s freshness window.

    Runs through `Application.run_once`, not `_record_quote_spot` called
    directly: calling the helper in isolation proved only that the helper is
    correct, and passed just the same with the pre-fix inline `note()` put
    back at its call site in `run_once` -- since nothing then exercised that
    call site at all. Going through the real cycle is what proves the call
    site still uses the fixed helper."""
    at = dt.datetime(2026, 9, 22, 21, 0, tzinfo=dt.UTC)       # 17:00 ET
    app.spot_rotation = RotatingSpot()
    app.quote_reader = lambda: _q(extended=381.0,
                                  extended_at=at - dt.timedelta(minutes=55),
                                  fetched_at=at)
    app.run_once(at)
    assert app.spot_rotation.fresh(at) == [], (
        "a print 55 minutes old was stamped with the cycle's own clock and "
        "voted as fresh")


@pytest.mark.usefixtures("offline_world")
def test_a_closing_price_of_unknown_age_was_noted_as_a_fresh_reading(app):
    """Same wiring proof as above: run through `run_once`, so a regression at
    the call site -- not only inside the helper -- makes this fail.

    The clock is 05:00 ET on a Wednesday: inside the exchange's extended session
    (04:00-20:00) and outside the regular one. It was 03:00 ET, which since N1
    (26 Nov 2026) is outside the window the quote is asked in, so the reader was
    never called and the test passed without reaching the call site it exists to
    guard. The reader's calls are counted: exactly one."""
    at = dt.datetime(2026, 9, 23, 9, 0, tzinfo=dt.UTC)        # 05:00 ET, shut
    app.spot_rotation = RotatingSpot()
    calls = []

    def reader():
        calls.append(at)
        return _q(fetched_at=at)

    app.quote_reader = reader
    app.run_once(at)
    assert len(calls) == 1, "the quote was not asked at 05:00 ET: the test did not reach its call site"
    assert app.spot_rotation.fresh(at) == [], (
        "a price with no timestamp, read while no session was open, voted as "
        "a zero-age reading")


def test_a_regular_session_quote_still_corroborates_the_spot():
    """Requirement zero: in session the vendor's price is fetched this cycle
    and is the second opinion the mark correction needs. Live 2026-09-23:
    `realtime_sources` ['pyth', 'stockanalysis']."""
    at = dt.datetime(2026, 9, 23, 16, 0, tzinfo=dt.UTC)       # 12:00 ET, open
    rot = RotatingSpot()
    app_mod._record_quote_spot(rot, _q(fetched_at=at), at)
    assert [r.source for r in rot.fresh(at)] == ["stockanalysis"]


def test_a_recent_extended_print_still_corroborates_the_spot():
    at = dt.datetime(2026, 9, 22, 21, 0, tzinfo=dt.UTC)
    rot = RotatingSpot()
    app_mod._record_quote_spot(rot, _q(extended=381.0,
                               extended_at=at - dt.timedelta(seconds=40),
                               fetched_at=at), at)
    fresh = rot.fresh(at)
    assert [r.price for r in fresh] == [381.0]
    assert fresh[0].at == at - dt.timedelta(seconds=40), \
        "stamped with the print's own time, not the cycle's"


# ------------------- 32: .env is read before the configuration, not after
def _clean_env(monkeypatch, keys) -> None:
    for k in keys:
        monkeypatch.delenv(k, raising=False)


def test_a_tbot_key_set_only_in_dotenv_was_ignored_and_pinned_its_row_away(
        tmp_path, monkeypatch):
    keys = ("TBOT_MAX_POSITION_FRACTION",)
    _clean_env(monkeypatch, keys)
    data = tmp_path / "data"
    data.mkdir()
    (data / "config_cache.json").write_text(json.dumps({"max_position_fraction": 0.2}))
    (tmp_path / ".env").write_text("TBOT_MAX_POSITION_FRACTION=0.10\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TBOT_DATA_DIR", str(data))
    monkeypatch.setenv("TBOT_DRY_RUN", "true")
    try:
        a = build()
        try:
            assert a.config["max_position_fraction"] == pytest.approx(0.10), (
                "a TBOT_* value set in .env was read after the configuration "
                "was built, so the default sized every position -- and the "
                "settings row for the same key was dropped as 'pinned'")
        finally:
            a.close()
    finally:
        for k in keys:
            os.environ.pop(k, None)


def test_the_instance_lock_was_taken_on_a_data_dir_dotenv_had_not_set_yet(
        tmp_path, monkeypatch):
    """`main` took the lock on `load_config()["data_dir"]` before any .env was
    read, so a TBOT_DATA_DIR there locked one directory and traded in another."""
    _clean_env(monkeypatch, ("TBOT_DATA_DIR",))
    want = tmp_path / "from-dotenv"
    (tmp_path / ".env").write_text(f"TBOT_DATA_DIR={want}\n")
    monkeypatch.chdir(tmp_path)
    seen: list = []

    def fake_acquire(data_dir, *, wait_s):
        seen.append(str(data_dir))
        return types.SimpleNamespace(lock=None, exit_code=7)

    monkeypatch.setattr(app_mod, "acquire_for_process", fake_acquire)
    try:
        assert main(["--once"]) == 7
    finally:
        os.environ.pop("TBOT_DATA_DIR", None)
    assert seen == [str(want)]


# --------------- 38: the store keys snapshots on the cadence the loop runs at
def test_the_store_kept_the_settings_rows_cadence_after_the_environment_won(tmp_path):
    from tbot.storage.db import cycle_seconds, declare_cycle_seconds

    before = cycle_seconds()
    (tmp_path / "config_cache.json").write_text(json.dumps({"cycle_seconds": 60}))
    try:
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                   "TBOT_CYCLE_SECONDS": "30"})
        try:
            assert a.config["cycle_seconds"] == 30
            assert cycle_seconds() == 30.0, (
                "the loop runs every 30s and the store buckets on the 60s row "
                "the environment overruled, discarding half the snapshots")
        finally:
            a.close()
    finally:
        declare_cycle_seconds(before)


# ------------ 39: the Yahoo terms gate has one answer, frozen at import
def test_dotenv_allow_yahoo_armed_the_bar_fallback_while_the_chain_stayed_off(
        tmp_path, monkeypatch):
    from tbot.data.sources import YAHOO_ALLOWED

    # The chain spec that used to carry this answer is gone (WO-B); the one
    # decision every remaining Yahoo reader shares is `YAHOO_ALLOWED`.
    assert not YAHOO_ALLOWED
    asked: list = []

    class NoBars:
        def fetch(self, *a, **k):
            return None

        def closes(self, *a, **k):
            return []

        def close(self):
            pass

    class Yahoo(NoBars):
        def fetch(self, *a, **k):
            asked.append(a)
            return None

    monkeypatch.setattr(app_mod, "StockAnalysisIntradayClient", NoBars)
    monkeypatch.setattr(app_mod, "StockAnalysisBarClient", NoBars)
    monkeypatch.setattr(app_mod, "YahooBarClient", Yahoo)
    monkeypatch.setenv("TBOT_ALLOW_YAHOO", "true")     # as `.env` would, late
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        a.dashboard.regime_reader()
    finally:
        a.close()
    assert asked == [], (
        "query1.finance.yahoo.com (robots.txt Disallow: /) was asked for bars "
        "while the source list reports Yahoo disabled")


# --------------------- 40: the reporting paths write nothing they did not own
def test_status_rewrote_lessons_and_trials_while_the_service_owned_them(
        tmp_path, monkeypatch):
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"}).close()
    lessons = tmp_path / "lessons.json"
    trials = tmp_path / "trials.json"
    assert lessons.exists() and trials.exists()
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes())
              for p in tmp_path.iterdir() if p.suffix in (".json", ".bak")}
    time.sleep(0.02)
    assert main(["--status"]) == 0
    after = {p.name: (p.stat().st_mtime_ns, p.read_bytes())
             for p in tmp_path.iterdir() if p.suffix in (".json", ".bak")}
    for name in ("lessons.json", "trials.json"):
        assert after.get(name) == before.get(name), (
            f"`tbot --status` rewrote {name} beside the running service")
    assert "lessons.json.bak" not in set(after) - set(before), \
        "the one recovery generation was overwritten by a read-only command"


def test_the_trading_path_still_saves_learning_on_close(app):
    """Requirement zero: the service's own close is unchanged."""
    saved: list = []
    app.learning.save = lambda: saved.append(1)
    app.close()
    assert saved == [1]


# ------------------ 35: a retained book ages while it is retained
def _hold(app, occ: str) -> None:
    app.engine.portfolio.apply_fill(Fill(
        occ_symbol=occ, quantity=1, price=1.40, fees=0.0,
        filled_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=3)))


def _book_quote(occ: str):
    from tests.test_boot_venue_guard import quote
    return quote(occ_symbol=occ, bid=1.40, ask=1.44, last=1.42)


def test_a_retained_chain_book_never_aged_while_the_fetch_kept_failing(app):
    occ = "TSLA260925C00400000"
    _hold(app, occ)
    ingested = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    old = ChainSnapshot(source="cboe_delayed",
                        snapshot_ts=ingested - dt.timedelta(seconds=900),
                        ingest_ts=ingested, spot=400.0, quotes=[_book_quote(occ)])
    latest = _closure(app.engine.marks, "latest")
    latest.update(chain=old, recent=[old])
    app.engine.marks()
    mark = latest["marks_detail"][occ]
    assert mark.effective_age_s >= 2 * 3600, (
        f"a book ingested two hours ago was labelled {mark.effective_age_s:.0f}s "
        "old, its age at ingest, so MAX_BOOK_AGE_S could never fire")


def test_a_back_filled_mark_carries_the_age_of_its_book_now(app):
    occ = "TSLA260925C00400000"
    _hold(app, occ)
    now = dt.datetime.now(dt.UTC)
    ingested = now - dt.timedelta(hours=2)
    old = ChainSnapshot(source="cboe_delayed",
                        snapshot_ts=ingested - dt.timedelta(seconds=900),
                        ingest_ts=ingested, spot=400.0, quotes=[_book_quote(occ)])
    fresh = ChainSnapshot(source="nasdaq_chain", snapshot_ts=now, ingest_ts=now,
                          spot=400.0, quotes=[])
    latest = _closure(app.engine.marks, "latest")
    latest.update(chain=fresh, recent=[old, fresh])
    marks = app.engine.marks()
    assert marks[occ] == pytest.approx(1.42), "the back-fill still prices it"
    assert latest["marks_detail"][occ].effective_age_s >= 2 * 3600


def test_the_dashboard_could_not_tell_when_the_marks_ages_were_measured(app):
    """G13 (17 Nov 2026). ``Mark.effective_age_s`` is a number of seconds measured at the instant
    ``get_marks`` ran, and the dashboard held the number and not the instant: it dated a mark by
    the cycle's own start, 15 to 28 s before the read, so every mark looked that much older, or,
    with the cycle's instant used as it was, a mark from a dead book looked as new as the cycle.
    The read's instant is published with the detail, so ``instant - effective_age_s`` is the
    book's own date."""
    occ = "TSLA260925C00400000"
    _hold(app, occ)
    ingested = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=80)
    old = ChainSnapshot(source="webull_chain", snapshot_ts=ingested, ingest_ts=ingested,
                        spot=400.0, quotes=[_book_quote(occ)])
    latest = _closure(app.engine.marks, "latest")
    latest.update(chain=old, recent=[old])
    app.dashboard.marks_detail_at = None
    before = dt.datetime.now(dt.UTC)
    app.engine.marks()
    after = dt.datetime.now(dt.UTC)
    at = app.dashboard.marks_detail_at
    assert at is not None and at.tzinfo is not None, "the read's instant was not published"
    assert before <= at <= after
    mark = app.dashboard.marks_detail[occ]
    book_date = at - dt.timedelta(seconds=mark.effective_age_s)
    assert abs((book_date - ingested).total_seconds()) < 2.0, (book_date, ingested)


def test_a_later_get_marks_in_the_same_cycle_moved_the_instant_of_the_first(app):
    """The detail's first write of a cycle wins (see below), and so does its instant: they are
    one reading. A second call a second later must leave both as the first wrote them, or the
    age measured at the first call would be dated from the second."""
    occ = "TSLA260925C00400000"
    _hold(app, occ)
    now = dt.datetime.now(dt.UTC)
    snap = ChainSnapshot(source="webull_chain", snapshot_ts=now, ingest_ts=now, spot=400.0,
                         quotes=[_book_quote(occ)])
    latest = _closure(app.engine.marks, "latest")
    latest.update(chain=snap, recent=[snap])
    app.engine.cycles = 11
    app.engine.marks()
    first_detail, first_at = app.dashboard.marks_detail, app.dashboard.marks_detail_at
    time.sleep(1.05)
    app.engine.marks()
    assert app.dashboard.marks_detail is first_detail
    assert app.dashboard.marks_detail_at == first_at
    app.engine.cycles = 12
    app.engine.marks()
    assert app.dashboard.marks_detail_at > first_at


# ------------- 42: "first write of a cycle wins" is keyed on the cycle
def test_a_later_get_marks_in_the_same_cycle_erased_the_traded_contracts_basis(app):
    occ = "TSLA260925C00400000"
    _hold(app, occ)
    now = dt.datetime.now(dt.UTC)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=now, ingest_ts=now,
                         spot=400.0, quotes=[_book_quote(occ)])
    latest = _closure(app.engine.marks, "latest")
    latest.update(chain=snap, recent=[snap])
    app.engine.cycles = 7
    app.engine.marks()                               # the tick's own call
    tick_write = latest["marks_detail"]
    held_reason = tick_write[occ].reason
    assert "not in the held book" not in held_reason, "it was priced as held"
    app.engine.portfolio.apply_fill(Fill(            # sold this cycle
        occ_symbol=occ, quantity=-1, price=1.40, fees=0.0,
        filled_at=dt.datetime.now(dt.UTC)))
    time.sleep(1.05)                                 # a later second, same cycle
    app.engine.marks()
    assert latest["marks_detail"] is tick_write, (
        "a later call in the same cycle, one wall-clock second on, overwrote "
        "the basis the decision was taken on: the contract that had just "
        f"traded now reads {latest['marks_detail'][occ].reason!r}")
    app.engine.cycles = 8                            # the next cycle does replace it
    app.engine.marks()
    assert latest["marks_detail"] is not tick_write
    assert "not in the held book" in latest["marks_detail"][occ].reason


# ---------------- 44: `tbot --lab` says when an open position is unmarked
def test_lab_printed_open_positions_valued_at_cost_as_marked_equity(app, capsys):
    if app.lab is None or not app.lab.books:
        pytest.skip("the lab is disabled in this configuration")
    book = app.lab.books[0]
    book.portfolio.apply_fill(Fill(
        occ_symbol="TSLA260925C00400000", quantity=1, price=1.40, fees=0.0,
        filled_at=dt.datetime.now(dt.UTC)))
    assert app.engine.last_snapshot is None
    _print_lab(app)
    out = capsys.readouterr().out
    assert "unmarked" in out and "at cost" in out, (
        "open lab positions were valued at cost and printed as marked equity, "
        "with nothing saying so")


def test_lab_with_no_open_position_prints_no_unmarked_warning(app, capsys):
    if app.lab is None:
        pytest.skip("the lab is disabled in this configuration")
    _print_lab(app)
    assert "unmarked" not in capsys.readouterr().out


def test_application_defaults_are_unchanged_for_injected_callers():
    """`Application` is built directly by tests and the lab: the new fields
    must default to the old behaviour."""
    fields = Application.__dataclass_fields__
    assert fields["read_only"].default is False
