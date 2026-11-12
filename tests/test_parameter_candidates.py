"""Test a parameter-tuner proposal against real market data, zero-risk, before anyone
considers promoting it (TRADE-LEARNING-LOOP Phase 4, 8 Nov 2026). See
``tbot.learning.parameter_candidates``'s own module docstring for the design.

These tests cover: the dispatcher (acts only on ``status='proposed'`` rows, never raises on
a handler's own exception, and that guarantee reaches the actual ``Application`` hook), the
grading floor (30, never the lower 20 ``parameter_tuner`` uses to PROPOSE a nudge), and the
opening_drive handler end to end (fires a candidate when the real cycle's decision did not,
never mutates the real `OpeningDriveLog`, never writes `shadow_prediction`, is idempotent on
one cycle, and resolves an open candidate against real marks using the real desk's own
quick-profit/stop/max-hold dials).
"""
import datetime as dt
import types

import pytest

from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.learning import parameter_candidates as pc
from tbot.learning import parameter_tuner as pt
from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.research.strategy import Verdict
from tbot.shadow_learning.compute.opening_drive import OpeningDriveLog, lab_budget, read_drive
from tbot.storage.db import connect, migrate

DAY = dt.date(2026, 9, 8)       # a normal Tuesday


def _et(hh: int, mm: int) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, hh, mm, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _clean_candidate_registry():
    """`_CANDIDATE_HANDLERS` is module-global state; a test that registers a fake or broken
    handler must not leak it into another test file (the same discipline
    `test_parameter_tuner.py`'s own `_clean_measured_target_registry` follows)."""
    saved = dict(pc._CANDIDATE_HANDLERS)
    yield
    pc._CANDIDATE_HANDLERS.clear()
    pc._CANDIDATE_HANDLERS.update(saved)


# ------------------------------------------------------------------------- dispatch (run_tuner_candidates)


def _insert_proposal_row(conn, *, strategy: str, key: str, status: str,
                         proposed_value: float | None, now: dt.datetime) -> None:
    """A raw proposal row, bypassing `parameter_tuner.record_proposal`'s own strategy/key
    whitelist check -- the dispatcher must work for ANY row the proposal table holds, and
    these tests exercise dispatch, not `parameter_tuner`'s own validation."""
    conn.execute(
        "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
        "proposed_value, measured_target, independent_n, status, reason, proposed_at, "
        "recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (strategy, key, 1.0, proposed_value, 1.0, 25, status,
         None if status == "proposed" else "test fixture",
         now.isoformat(), dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()


def test_run_tuner_candidates_only_acts_on_proposed_rows(ledger):
    called: list[str] = []
    pc.register_candidate_handler("fixture_a", lambda *a: called.append("fixture_a"))
    pc.register_candidate_handler("fixture_b", lambda *a: called.append("fixture_b"))
    _insert_proposal_row(ledger, strategy="fixture_a", key="k", status="proposed",
                         proposed_value=1.5, now=_et(9, 46))
    _insert_proposal_row(ledger, strategy="fixture_b", key="k", status="insufficient",
                         proposed_value=None, now=_et(9, 46))

    pc.run_tuner_candidates(ledger, {}, _et(9, 46))

    assert called == ["fixture_a"], (
        "an 'insufficient' row has no proposed value to test and must never reach a handler")


def test_run_tuner_candidates_skips_a_strategy_with_no_registered_handler(ledger):
    """The honest "nothing exists for this yet" reading -- never an error on every cycle."""
    _insert_proposal_row(ledger, strategy="nobody_registered", key="k", status="proposed",
                         proposed_value=1.5, now=_et(9, 46))
    pc.run_tuner_candidates(ledger, {}, _et(9, 46))      # must not raise


def test_run_tuner_candidates_logs_and_continues_when_a_handler_raises(ledger, caplog):
    """One strategy's bug must not stop another's candidate test, and must never reach the
    caller (the main cycle)."""
    called: list[str] = []

    def _broken(conn, config, now, row, context):
        raise RuntimeError("fixture_a's handler is broken")

    pc.register_candidate_handler("fixture_a", _broken)
    pc.register_candidate_handler("fixture_b", lambda *a: called.append("fixture_b"))
    _insert_proposal_row(ledger, strategy="fixture_a", key="k", status="proposed",
                         proposed_value=1.5, now=_et(9, 46))
    _insert_proposal_row(ledger, strategy="fixture_b", key="k", status="proposed",
                         proposed_value=1.5, now=_et(9, 47))

    pc.run_tuner_candidates(ledger, {}, _et(9, 46))        # must not raise

    assert called == ["fixture_b"], "fixture_a's exception must not stop fixture_b's handler"


def test_run_tuner_candidates_requires_a_tz_aware_now(ledger):
    with pytest.raises(ValueError, match="tz-aware"):
        pc.run_tuner_candidates(ledger, {}, dt.datetime(2026, 9, 8, 9, 46))


# ------------------------------------------------------------------------- the app.py hook


def test_the_application_hook_never_raises_even_if_a_handler_throws(tmp_path):
    """`Application._run_parameter_candidates` is the one call site the main cycle makes
    (right after `_run_lab`). A handler's own exception must never reach this, exactly as a
    failing stage anywhere else in the cycle is recorded and the loop continues."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        def _broken(conn, config, now, row, context):
            raise RuntimeError("boom")

        pc.register_candidate_handler("fixture_broken", _broken)
        _insert_proposal_row(app.conn, strategy="fixture_broken", key="k", status="proposed",
                             proposed_value=1.5, now=_et(9, 46))

        app._run_parameter_candidates(_et(9, 46), result=None)     # must not raise
    finally:
        app.close()


# ------------------------------------------------------------------------- candidate_verdict floor


def _insert_resolved(conn, *, strategy: str, key: str, proposed_value: float,
                     cycle_at: dt.datetime, resolved_at: dt.datetime,
                     pnl_dollars: float) -> None:
    """A raw `resolved` candidate row, bypassing the opening_drive handler's own firing/exit
    logic entirely -- `candidate_verdict` only cares about what is on disk once a candidate
    has resolved, not how it got there."""
    conn.execute(
        "INSERT INTO strategy_parameter_candidate (strategy, key, proposed_value, cycle_at, "
        "market_date, occ_symbol, direction, entry_price, quantity, status, resolution, "
        "pnl_dollars, resolved_at, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'resolved', "
        "?, ?, ?, ?)",
        (strategy, key, proposed_value, cycle_at.isoformat(), cycle_at.date().isoformat(),
         "TSLA261106C00400000", "up", 2.00, 1,
         "WIN" if pnl_dollars > 0 else "LOSS", pnl_dollars, resolved_at.isoformat(),
         dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()


def _resolved_batch(conn, n: int, *, pnl: float = 50.0, strategy="opening_drive",
                    key="opening_drive_move_threshold", proposed_value=0.0015) -> None:
    """`n` independent (non-overlapping) resolved candidates, two hours apart -- the same
    spacing `test_parameter_tuner.py`'s own `_independent_batch` uses, so none of them is
    excluded by the overlap sweep and `n` is exactly what the floor sees."""
    base = _et(9, 46)
    for i in range(n):
        start = base + dt.timedelta(hours=2 * i)
        _insert_resolved(conn, strategy=strategy, key=key, proposed_value=proposed_value,
                         cycle_at=start, resolved_at=start + dt.timedelta(minutes=30),
                         pnl_dollars=pnl)


def test_candidate_verdict_is_review_below_the_floor_of_thirty(ledger):
    """25 is above `parameter_tuner.MIN_TRADES_TO_PROPOSE` (20) but below
    `tier_promotion.MIN_TRADES` (30) -- the floor `candidate_verdict` must use is the higher
    one. A candidate test's own result is treated as evidence toward PROMOTING something,
    never merely toward proposing it be tested, so the lower floor must never leak in here."""
    _resolved_batch(ledger, 25, pnl=50.0)
    verdict, reasons, n = pc.candidate_verdict(
        ledger, "opening_drive", "opening_drive_move_threshold", 0.0015)
    assert verdict == Verdict.REVIEW
    assert n == 25
    assert any("insufficient sample" in r for r in reasons)


def test_candidate_verdict_clears_the_floor_at_exactly_thirty(ledger):
    _resolved_batch(ledger, tier_promotion.MIN_TRADES, pnl=50.0)
    verdict, _reasons, n = pc.candidate_verdict(
        ledger, "opening_drive", "opening_drive_move_threshold", 0.0015)
    assert n == tier_promotion.MIN_TRADES
    assert verdict == Verdict.KEEP


def test_candidate_verdict_only_grades_the_exact_proposed_value(ledger):
    """Two different proposed values for the same key are two different trials and must
    never be pooled into one verdict."""
    _resolved_batch(ledger, tier_promotion.MIN_TRADES, pnl=50.0, proposed_value=0.0015)
    verdict, _reasons, n = pc.candidate_verdict(
        ledger, "opening_drive", "opening_drive_move_threshold", 0.0020)
    assert n == 0
    assert verdict == Verdict.REVIEW


def test_candidate_verdict_flags_a_clear_loser(ledger):
    _resolved_batch(ledger, tier_promotion.MIN_TRADES, pnl=-50.0)
    verdict, reasons, n = pc.candidate_verdict(
        ledger, "opening_drive", "opening_drive_move_threshold", 0.0015)
    assert verdict == Verdict.ELIMINATE
    assert n == tier_promotion.MIN_TRADES
    assert reasons


# ------------------------------------------------------------------------- _candidate_exit_verdict (pure)


def _cfg(**overrides) -> dict:
    cfg = load_config({})
    cfg.update(overrides)
    return cfg


def test_candidate_exit_verdict_wins_on_the_quick_profit_tier():
    cfg = _cfg(quick_profit_enabled=True, quick_profit_dollars=12.0, quick_profit_fraction=0.0)
    out = pc._candidate_exit_verdict(2.00, 2.20, held_hours=0.1, config=cfg)   # +$20/contract
    assert out == ("WIN", pytest.approx(0.20))


def test_candidate_exit_verdict_loses_on_the_stop_fraction():
    cfg = _cfg(quick_profit_enabled=False, stop_fraction=0.25)
    out = pc._candidate_exit_verdict(2.00, 1.40, held_hours=0.1, config=cfg)   # -30%
    assert out == ("LOSS", pytest.approx(-0.60))


def test_candidate_exit_verdict_resolves_at_max_hold_hours():
    cfg = _cfg(quick_profit_enabled=False, stop_fraction=0.90, max_hold_hours=1.0)
    out = pc._candidate_exit_verdict(2.00, 2.05, held_hours=1.0, config=cfg)
    assert out == ("WIN", pytest.approx(0.05))
    out = pc._candidate_exit_verdict(2.00, 1.95, held_hours=1.0, config=cfg)
    assert out == ("LOSS", pytest.approx(-0.05))


def test_candidate_exit_verdict_is_none_before_any_rung_is_hit():
    cfg = _cfg(quick_profit_enabled=True, quick_profit_dollars=12.0, quick_profit_fraction=0.0,
              stop_fraction=0.25, max_hold_hours=2.0)
    out = pc._candidate_exit_verdict(2.00, 2.03, held_hours=0.5, config=cfg)
    assert out is None


# ------------------------------------------------------------------------- the opening_drive handler, end to end


def _firing_series(*, open_px: float, last_px: float) -> BarSeries:
    """Two bars: the official open and one later print -- the same minimal shape
    `tests/test_opening_drive.py`'s own `_series` helper builds, inlined here so this file
    does not import another test module's private helpers."""
    bars = [
        Bar(ts=_et(9, 30), open=open_px, high=open_px, low=open_px, close=open_px,
            volume=1_000_000),
        Bar(ts=_et(9, 45), open=open_px, high=max(open_px, last_px),
            low=min(open_px, last_px), close=last_px, volume=500_000),
    ]
    return BarSeries("TSLA", "5m", bars)


def _tradeable_snapshot(config: dict, *, now: dt.datetime, spot: float) -> ChainSnapshot:
    """One affordable, liquid, non-rich-skipped call -- priced a fraction of the lab's own
    budget with a tight enough spread to clear R6's friction ceiling (`select_contract` with
    no `vols`/`budget`/`offered` is exactly the precedent `tests/test_opening_drive.py`'s own
    `select_contract` calls already use)."""
    budget = lab_budget(config)
    mid = budget * 0.6 / 100.0
    bid, ask = round(mid * 0.995, 2), round(mid * 1.005, 2)
    expiry = DAY + dt.timedelta(days=5)
    quote = OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}C00402000", root="TSLA", expiry=expiry, right="C",
        strike=402.0, bid=bid, ask=ask, bid_size=50, ask_size=50, last=(bid + ask) / 2,
        volume=8000.0, open_interest=5000.0, iv=0.45, delta=0.45, gamma=0.01, theta=-0.20,
        vega=0.20)
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=now, ingest_ts=now, spot=spot,
                         quotes=[quote], publisher_stamped=True)


def _real_and_candidate_setup(conn, *, real_threshold: float, proposed_value: float,
                              last_px: float = 400.84):
    """A cycle on which the real desk's own threshold does NOT fire but a lower proposed
    threshold does: the real open is 400.00, the move to `last_px` is +0.21%, pinned between
    `proposed_value` (0.15%) and `real_threshold` (0.40%) by the caller's own choice of both.

    Returns (config, now, state, snapshot, drive_log, row).
    """
    config = load_config({})
    config["opening_drive_move_threshold"] = real_threshold
    series = _firing_series(open_px=400.0, last_px=last_px)
    now = _et(9, 46)
    drive_log = OpeningDriveLog(path=None)
    real_reading = read_drive(now=now, series=series, config=config, drive_log=drive_log,
                              venue_is_remote=False)
    snapshot = _tradeable_snapshot(config, now=now, spot=last_px)
    state = types.SimpleNamespace(intraday=series, venue_status=None,
                                  opening_drive=real_reading)

    proposal = pt.Proposal(strategy="opening_drive", key="opening_drive_move_threshold",
                           current_value=real_threshold, proposed_value=proposed_value,
                           measured_target=proposed_value, independent_n=25)
    pt.record_proposal(conn, proposal, now=now)
    row = pt.proposal_rows(conn)[0]
    return config, now, state, snapshot, drive_log, row


def _context(state, snapshot, drive_log, marks=None) -> dict:
    return {"state": state, "snapshot": snapshot, "drive_log": drive_log, "bar_stage": None,
           "view": None, "marks": marks or {}}


def test_opening_drive_handler_fires_a_candidate_when_the_real_decision_did_not(ledger):
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)
    assert state.opening_drive.fires is False, "the real cycle must not have fired"

    pc._opening_drive_candidate_handler(ledger, config, now, row, _context(state, snapshot, drive_log))

    rows = ledger.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE strategy = 'opening_drive'"
    ).fetchall()
    assert len(rows) == 1
    (fired,) = rows
    assert fired["status"] == "open"
    assert fired["direction"] == "up"
    assert fired["occ_symbol"]
    assert fired["entry_price"] > 0
    assert fired["proposed_value"] == pytest.approx(0.0015)


def test_opening_drive_handler_does_not_fire_when_it_agrees_with_the_real_decision(ledger):
    """Both the real reading and the candidate reading fire the same direction -- not a new
    observation, so nothing is recorded."""
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.0010, proposed_value=0.0015)
    assert state.opening_drive.fires is True
    assert state.opening_drive.direction == "up"

    pc._opening_drive_candidate_handler(ledger, config, now, row, _context(state, snapshot, drive_log))

    rows = ledger.execute("SELECT * FROM strategy_parameter_candidate").fetchall()
    assert rows == []


def test_opening_drive_handler_never_mutates_the_real_drive_log(ledger):
    """`read_drive` only ever reads `drive_log.blocked()`, never writes it -- calling it a
    second time (the candidate's own read) must leave the real log exactly as it was, no
    matter how many times the candidate fires."""
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)
    before = dict(drive_log.days)

    pc._opening_drive_candidate_handler(ledger, config, now, row, _context(state, snapshot, drive_log))
    pc._opening_drive_candidate_handler(ledger, config, now, row, _context(state, snapshot, drive_log))

    assert drive_log.days == before == {}
    assert drive_log.fires_on(DAY) == 0
    assert drive_log.fired_on(DAY) is False


def test_opening_drive_handler_never_writes_shadow_prediction(ledger):
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)

    pc._opening_drive_candidate_handler(ledger, config, now, row, _context(state, snapshot, drive_log))

    assert ledger.execute("SELECT count(*) FROM shadow_prediction").fetchone()[0] == 0
    assert ledger.execute(
        "SELECT count(*) FROM strategy_parameter_candidate").fetchone()[0] == 1


def test_opening_drive_handler_fire_is_idempotent_on_one_cycle(ledger):
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)
    ctx = _context(state, snapshot, drive_log)

    pc._opening_drive_candidate_handler(ledger, config, now, row, ctx)
    pc._opening_drive_candidate_handler(ledger, config, now, row, ctx)   # same cycle, replayed

    rows = ledger.execute("SELECT * FROM strategy_parameter_candidate").fetchall()
    assert len(rows) == 1


def test_a_resolved_candidate_is_not_reopened_or_repriced_by_a_replayed_cycle(ledger):
    """A crash-and-retry of the exact same cycle (the residual gap every idempotent writer in
    this repository states plainly rather than closes -- `OpeningDriveLog.record`'s own
    docstring names the same gap for the real desk) must not clobber a candidate that has
    already resolved: not its status, and not the entry price/contract its grade was computed
    against -- the idempotent write's own `WHERE status = 'open'` guard on the conflict
    update."""
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)
    ctx = _context(state, snapshot, drive_log)
    pc._opening_drive_candidate_handler(ledger, config, now, row, ctx)
    (opened,) = ledger.execute("SELECT * FROM strategy_parameter_candidate").fetchall()
    occ, entry_price = opened["occ_symbol"], opened["entry_price"]

    later = now + dt.timedelta(minutes=5)
    win_mark = entry_price + 1.00
    row2 = pt.proposal_rows(ledger)[0]
    pc._opening_drive_candidate_handler(
        ledger, config, later, row2, _context(state, snapshot, drive_log, marks={occ: win_mark}))
    resolved_before = ledger.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE id = ?", (opened["id"],)).fetchone()
    assert resolved_before["status"] == "resolved"

    # Replay the ORIGINAL firing cycle (same `now`, same key/strategy/proposed_value) directly
    # through the recorder, exactly as a retried cycle after a crash would -- but with a
    # DIFFERENT entry price and contract, the way a re-priced quote on the retry could produce.
    # If the conflict update ever applied here, the row's own entry price (and so its already-
    # computed pnl_dollars) would silently disagree with what it was actually graded on.
    pc._record_opening_drive_fire(
        ledger, key="opening_drive_move_threshold", proposed_value=0.0015, cycle_at=now,
        occ_symbol="TSLA261106C00999000", direction="up", entry_price=entry_price + 50.0)

    resolved_after = ledger.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE id = ?", (opened["id"],)).fetchone()
    assert resolved_after["status"] == "resolved"
    assert resolved_after["occ_symbol"] == occ
    assert resolved_after["entry_price"] == pytest.approx(entry_price)
    assert resolved_after["resolution"] == "WIN"
    assert resolved_after["pnl_dollars"] == pytest.approx(100.0)


def test_opening_drive_handler_resolves_an_open_candidate_against_real_marks(ledger):
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)
    pc._opening_drive_candidate_handler(
        ledger, config, now, row, _context(state, snapshot, drive_log))
    (opened,) = ledger.execute("SELECT * FROM strategy_parameter_candidate").fetchall()
    occ, entry_price = opened["occ_symbol"], opened["entry_price"]

    later = now + dt.timedelta(minutes=5)
    win_mark = entry_price + 1.00   # +$100/contract, far above the quick-profit tier
    row2 = pt.proposal_rows(ledger)[0]
    pc._opening_drive_candidate_handler(
        ledger, config, later, row2, _context(state, snapshot, drive_log, marks={occ: win_mark}))

    rows = {r["id"]: r for r in
           ledger.execute("SELECT * FROM strategy_parameter_candidate").fetchall()}
    resolved = rows[opened["id"]]
    assert resolved["status"] == "resolved"
    assert resolved["resolution"] == "WIN"
    assert resolved["pnl_dollars"] == pytest.approx(100.0)
    assert resolved["resolved_at"] is not None


def test_opening_drive_handler_leaves_a_candidate_open_with_no_mark_yet(ledger):
    config, now, state, snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)
    pc._opening_drive_candidate_handler(
        ledger, config, now, row, _context(state, snapshot, drive_log))
    (opened,) = ledger.execute("SELECT * FROM strategy_parameter_candidate").fetchall()

    # A later cycle with no mark for this occ_symbol yet (the book this cycle does not quote
    # it) -- the real desk's own threshold still has not fired, so the candidate fires AGAIN
    # (a fresh, separate observation; `test_opening_drive_handler_fire_is_idempotent_on_one_
    # cycle` covers the one-cycle replay case this is not). What matters here is the FIRST
    # row: unresolved is a real, kept state, never guessed at from an absent mark.
    later = now + dt.timedelta(minutes=1)
    row2 = pt.proposal_rows(ledger)[0]
    pc._opening_drive_candidate_handler(
        ledger, config, later, row2, _context(state, snapshot, drive_log, marks={}))

    still_open = ledger.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE id = ?", (opened["id"],)).fetchone()
    assert still_open["status"] == "open"


def test_opening_drive_handler_does_nothing_without_a_chain_snapshot(ledger):
    """No snapshot this cycle -- the handler must not fetch one of its own, and must say
    nothing rather than guess."""
    config, now, state, _snapshot, drive_log, row = _real_and_candidate_setup(
        ledger, real_threshold=0.004, proposed_value=0.0015)
    context = {"state": state, "snapshot": None, "drive_log": drive_log, "bar_stage": None,
              "view": None, "marks": {}}

    pc._opening_drive_candidate_handler(ledger, config, now, row, context)

    assert ledger.execute(
        "SELECT count(*) FROM strategy_parameter_candidate").fetchone()[0] == 0
