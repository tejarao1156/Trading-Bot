"""OPS-D1: a guard that refuses an order and says nothing is a second outage.

A cycle that sends nothing because the host slept looks, from the outside,
exactly like a cycle with nothing to do -- the same empty ``orders``, the same
quiet log. This project has paid for that shape before ("a silent hold makes a
parser bug indistinguishable from a considered decision"), so the refusal is
required to leave a record that a person reading the page, the log or the
refusal table cannot miss:

* the cycle's own errors, which ``/api/cycles`` serves and
  ``app._record_refusals`` files in the ``rejection`` table (so it survives a
  restart and reaches ``/api/refusals``), with the **measured seconds**;
* the log at ERROR;
* the cycle's level, ``L0_HALTED``, which is what the learning loop reads to
  exclude a degraded period;
* once per cycle, however many stage boundaries and sends see the same sleep.
"""
import logging

from tbot import app as app_mod
from tbot.engine import Engine
from tbot.ops.health import Level
from tbot.web.api import _is_normal_cycle_note, _refusal_plain
from tests._host_sleep_support import (
    INCIDENT_START,
    FakeHost,
    SpyVenue,
    build_engine,
    held_quote,
    snapshot_at,
)

SLEPT_S = 600.0
AWAKE_S = 2.0


def _slept_tick(*, log_caplog=None):
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)

    def fetch(now):
        host.sleep(SLEPT_S, awake_s=AWAKE_S)
        return snapshot_at(now, held_quote())

    engine = build_engine(host, venue, at=INCIDENT_START, fetch_chain=fetch)
    engine.reconciled = True
    return engine, venue, engine.tick(INCIDENT_START)


def test_the_gap_guard_is_a_loud_record_not_a_silent_skip(caplog):
    caplog.set_level(logging.DEBUG, logger="tbot")
    _engine, venue, result = _slept_tick()

    assert venue.sent == []

    # 1. In the cycle record, with the measured seconds and both clocks.
    notes = [e for e in result.errors if e.startswith("host_sleep_gap:")]
    assert len(notes) == 1, result.errors
    note = notes[0]
    assert "slept 598s" in note, note
    assert "wall clock advanced 600s" in note, note
    assert "monotonic clock 2s" in note, note
    assert "limit is 20s" in note, note

    # 2. In the log, at ERROR.
    logged = [r for r in caplog.records
              if r.levelno >= logging.ERROR and "host_sleep_gap" in r.getMessage()]
    assert logged, [r.getMessage() for r in caplog.records]
    assert "598s" in logged[0].getMessage()

    # 3. In the level the learning loop excludes degraded periods by.
    assert result.level is Level.L0_HALTED

    # 4. The summary line an operator greps counts it as an error.
    assert "errors 1" in result.summary(), result.summary()


def test_it_is_recorded_once_per_cycle_however_many_boundaries_see_it():
    """The same sleep is visible at every later stage boundary and at the send.
    One finding, not one per look."""
    engine, _venue, result = _slept_tick()
    engine._stale_cycle(result, "a later boundary")
    engine._stale_cycle(result, "and another")
    assert engine._clear_to_send() is not None

    notes = [e for e in result.errors if e.startswith("host_sleep_gap:")]
    assert len(notes) == 1, result.errors


def test_the_record_reaches_the_pages_error_list_and_the_refusal_log_code():
    """It must land where the page already looks: not in the 'normal notes' list
    that /api/cycles shows greyed out, and under a refusal code that has a plain
    name in the refusals panel."""
    _, _, result = _slept_tick()
    note = next(e for e in result.errors if e.startswith("host_sleep_gap:"))

    assert not _is_normal_cycle_note(note), (
        "a refused send was filed beside the routine flatten-window note")
    code = app_mod._refusal_code(note)
    assert code == "STAGE_ERROR", code
    assert _refusal_plain(code), "the refusal code has no plain name on the page"

    stale = ("stale_clock: this cycle's clock (15:47:02 ET) is 784s old and the "
             "exchange is not open at the wall clock now (16:00:06 ET)")
    assert app_mod._refusal_code(stale) == "STAGE_ERROR"
    assert not _is_normal_cycle_note(stale)


def test_a_real_cycle_files_the_sleep_in_the_ledger_a_restart_survives(tmp_path):
    """End to end from ``Application.run_once``, which is where the operator's
    process starts: the loop arms the stopwatch, the engine refuses, and the
    sentence is a row in the ``rejection`` table.

    The AST-level fact that ``run_once`` calls ``begin_cycle`` is not enough on
    its own -- a component can be built, tested and never called -- so this
    drives the real application with the machine put to sleep inside the
    ingest.
    """
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        host = FakeHost(INCIDENT_START)
        app.engine.host_clock = host

        def fetch(now):
            host.sleep(SLEPT_S, awake_s=AWAKE_S)
            return None

        app.engine.fetch_chain = fetch
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.engine.reconciled = True
        app.quote_reader = None
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None

        result = app.run_once(INCIDENT_START)

        assert any(e.startswith("host_sleep_gap:") for e in result.errors), (
            result.errors)
        rows = app.conn.execute(
            "SELECT rule_code, detail FROM rejection "
            "WHERE detail LIKE 'host_sleep_gap:%'").fetchall()
        assert len(rows) == 1, [tuple(r) for r in rows]
        assert rows[0]["rule_code"] == "STAGE_ERROR"
        assert "slept 598s" in rows[0]["detail"]
        assert app.engine.reconciled is False
    finally:
        app.close()


def test_a_sleep_in_the_loops_own_stages_before_the_tick_is_still_a_straddle(
        tmp_path):
    """``run_once`` makes the cycle's clock first and then does five network
    things before it calls ``tick``: rates, the bar book, the chart, the quote
    and the spot. A machine that sleeps in one of them reaches ``tick`` holding a
    clock that is already old -- and a stopwatch started *inside* ``tick`` would
    start after the sleep and see nothing. This is why the loop starts it.
    """
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        host = FakeHost(INCIDENT_START)
        app.engine.host_clock = host
        app.engine.fetch_chain = lambda now: None
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.engine.reconciled = True
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None

        def quote_reader():
            host.sleep(SLEPT_S, awake_s=AWAKE_S)      # asleep in the quote read
            return None

        app.quote_reader = quote_reader

        result = app.run_once(INCIDENT_START)

        notes = [e for e in result.errors if e.startswith("host_sleep_gap:")]
        assert len(notes) == 1, result.errors
        assert "slept 598s" in notes[0], notes[0]
        assert app.engine.reconciled is False
    finally:
        app.close()


def test_the_engine_has_the_methods_the_loop_calls():
    """The call path, named: the loop's first act is ``begin_cycle`` and the
    engine's last act before an order is ``_clear_to_send``."""
    import inspect

    assert callable(Engine.begin_cycle)
    assert "begin_cycle" in inspect.getsource(app_mod.Application.run_once)
    assert "_clear_to_send" in inspect.getsource(Engine._offer_budget)
    assert "_clear_to_send" in inspect.getsource(Engine._release_before_exit)
