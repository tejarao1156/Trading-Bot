"""The macd_rsi candidate handler (TRADE-LEARNING-LOOP Phase 4, 8 Nov 2026).

Each test is named after the mistake it catches, following this repository's own working
practice. The hand-built ``BarReading`` + ``monkeypatch`` technique mirrors ``tests/
test_macd_rsi_rule.py``'s own ``_hand_reading``/``_decide_by_hand`` pattern exactly: the real
rule's window/slot-clock/flat-filter/freshness logic stays real, only the indicator numbers are
supplied by hand, so a test does not depend on constructing OHLC bars that happen to produce an
exact RSI/MACD/ADX reading.

Two call paths read ``read_five`` for different reasons and so are patched separately:
``tbot.shadow_learning.compute.macd_rsi.evaluate_bars``/``exit_reading`` (the REAL rule, reused unchanged by the
handler) resolve ``read_five`` dynamically through their own module's globals, so patching
``tbot.shadow_learning.compute.macd_rsi.read_five`` reaches them; the handler's own resolution step
(``parameter_candidates._settle_macd_rsi_candidate``) calls its OWN imported name directly, so it
is patched separately on the ``parameter_candidates`` module. Both are patched together by
``_patch_reading`` below so a test's hand-built reading is seen everywhere consistently.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning import parameter_candidates as pc
from tbot.learning import parameter_tuner as pt
from tbot.learning.tier_promotion import MIN_TRADES
from tbot.market_calendar import ET, session_for
from tbot.research.strategy import Verdict
from tbot.shadow_learning.compute import macd_rsi as m
from tbot.storage.db import connect, migrate

TUESDAY = dt.date(2026, 10, 20)
FIVE = dt.timedelta(minutes=5)

P = m.MacdRsiProfile(symbol="XYZ", rsi_low=30.0, rsi_high=70.0, rsi_exit=50.0, adx_flat=20.0,
                     window_start_min=5.0, window_end_min=330.0, take_profit_dollars=30.0,
                     max_fires_per_day=10, min_dte=5)
"""Equal to `profile_from_config({}, ...)`'s defaults (`DEFAULTS["macd_rsi_rsi_low"]` etc.,
`src/tbot/config.py`): every test below passes `config={}` to the handler, so the candidate
profile for a NON-overridden key is this exact profile."""

BASE_AT = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026

CALL_BAR = {"hist": -0.20, "hist_prev": -0.30, "hist_prev2": -0.10}
PUT_BAR = {"hist": 0.20, "hist_prev": 0.30, "hist_prev2": 0.10}


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


class _FakeSeries:
    def __init__(self, bars):
        self.bars = bars


class _FakeBarStage:
    """A stand-in for the real Webull bar book: `mode` and `trading_series` are the only two
    things the macd_rsi candidate handler reads off it."""

    def __init__(self, bars=(), mode="on"):
        self.mode = mode
        self._bars = list(bars)

    def trading_series(self, interval, at):
        return _FakeSeries(self._bars)


def _hand_reading(slot_close, *, rsi, hist, hist_prev, hist_prev2, adx, close=400.0):
    return m.BarReading(
        state="ok", why="", bar_ts=slot_close - FIVE, closes_at=slot_close, age_s=30.0,
        n_bars=300, holes=0, close=close, rsi=rsi, rsi_prev=rsi, macd=0.0, signal=0.0,
        hist=hist, hist_prev=hist_prev, hist_prev2=hist_prev2, adx=adx)


def _now_for(at_minutes, *, seconds=30.0):
    session = session_for(TUESDAY)
    slot_close = session.open + dt.timedelta(minutes=at_minutes)
    return slot_close, slot_close + dt.timedelta(seconds=seconds)


def _patch_reading(monkeypatch, slot_close, **kw):
    """Make every reader of `read_five` -- the real rule's own and the handler's resolution step
    alike -- see this one hand-built reading."""
    reading = _hand_reading(slot_close, **kw)
    monkeypatch.setattr(m, "read_five", lambda five, now, prof: reading)
    monkeypatch.setattr(pc, "macd_rsi_read_five", lambda five, now, prof: reading)
    return reading


def _real_decision(now):
    return m.evaluate_bars([], P, now)


def _row(key, proposed_value):
    return {"key": key, "proposed_value": proposed_value}


def _context(real_decision, bars=(), *, mode="on"):
    return {"bar_stage": _FakeBarStage(bars, mode=mode), "macd_rsi_real_decision": real_decision}


# --------------------------------------------------------------------------- independence


def test_each_tunable_key_gets_its_own_independent_candidate_trial(monkeypatch, ledger):
    """`macd_rsi_rsi_low`, `macd_rsi_rsi_high` and `macd_rsi_adx_flat` are tried on the SAME
    cycle (same reading, same `now`), and a fire for one must never be counted toward -- or even
    visible under -- another key's own trial."""
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=31.0, adx=30.0, **CALL_BAR)
    real = _real_decision(now)
    assert real.is_signal is False, real.line()      # RSI 31 > default rsi_low 30: no-signal
    ctx = _context(real)

    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_low", 35.0), ctx)
    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_high", 65.0), ctx)
    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_adx_flat", 10.0), ctx)

    low = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    high = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_high", 65.0)
    flat = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_adx_flat", 10.0)

    assert len(low) == 1 and low[0]["direction"] == "call"
    # the hist pattern is CALL-shaped; no rsi_high line can turn it into a PUT
    assert len(high) == 0
    # RSI 31 still fails the UNCHANGED default rsi_low condition; adx_flat alone can't fire it
    assert len(flat) == 0

    # the fire belongs ONLY to its own (strategy, key, proposed_value) -- never visible under a
    # different key's query, even though all three ran on the identical cycle
    assert pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_high", 35.0) == []
    assert pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_adx_flat", 35.0) == []
    assert pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 65.0) == []


# --------------------------------------------------------------- isolation from shadow_prediction


def test_a_candidate_fire_never_writes_to_shadow_prediction(monkeypatch, ledger):
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=31.0, adx=30.0, **CALL_BAR)
    ctx = _context(_real_decision(now))

    before = ledger.execute("SELECT COUNT(*) FROM shadow_prediction").fetchone()[0]
    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_low", 35.0), ctx)
    after = ledger.execute("SELECT COUNT(*) FROM shadow_prediction").fetchone()[0]

    assert after == before
    assert len(pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)) == 1


# ------------------------------------------------------------------------------- the key gate


def test_a_key_not_whitelisted_for_macd_rsi_is_ignored(monkeypatch, ledger):
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=31.0, adx=30.0, **CALL_BAR)
    ctx = _context(_real_decision(now))

    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("long_term_stop_fraction", 0.2), ctx)

    assert pc.candidate_rows(ledger, "macd_rsi", "long_term_stop_fraction", 0.2) == []


def test_a_candidate_signal_matching_the_real_decisions_own_side_is_not_a_new_fire(
        monkeypatch, ledger):
    """RSI 25 fires a call under BOTH the real default (`rsi_low=30`) and the candidate's
    looser override (`rsi_low=35`) -- the identical decision is not a new observation, so the
    handler must record nothing."""
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=25.0, adx=30.0, **CALL_BAR)
    real = _real_decision(now)
    assert real.is_signal is True and real.side == "call", real.line()
    ctx = _context(real)

    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_low", 35.0), ctx)

    assert pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0) == []


def test_a_bar_book_not_in_on_mode_is_refused_exactly_like_the_real_proposer(
        monkeypatch, ledger):
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=31.0, adx=30.0, **CALL_BAR)
    ctx = _context(_real_decision(now), mode="off")

    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_low", 35.0), ctx)

    assert pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0) == []


# --------------------------------------------------------------------------------- idempotency


def test_a_candidate_fire_is_idempotent_on_strategy_key_value_and_cycle(ledger):
    at = dt.datetime(2026, 10, 20, 11, 30, tzinfo=ET)
    pc.record_candidate_fire(ledger, strategy="macd_rsi", key="macd_rsi_rsi_low",
                             proposed_value=35.0, cycle_at=at, direction="call",
                             entry_price=400.0, quantity=1)
    pc.record_candidate_fire(ledger, strategy="macd_rsi", key="macd_rsi_rsi_low",
                             proposed_value=35.0, cycle_at=at, direction="call",
                             entry_price=401.5, quantity=2)

    rows = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert len(rows) == 1
    assert rows[0]["entry_price"] == 401.5      # the later write's own value landed
    assert rows[0]["quantity"] == 2
    assert rows[0]["status"] == "open"


def test_a_resolved_candidate_is_not_reopened_by_a_retried_fire_write(ledger):
    """The ON CONFLICT ... DO UPDATE touches only descriptive columns -- never `status`,
    `resolution`, `pnl_dollars` or `resolved_at` -- so a retried write of a trial that has SINCE
    resolved must not reopen it."""
    at = dt.datetime(2026, 10, 20, 11, 30, tzinfo=ET)
    pc.record_candidate_fire(ledger, strategy="macd_rsi", key="macd_rsi_rsi_low",
                             proposed_value=35.0, cycle_at=at, direction="call",
                             entry_price=400.0, quantity=1)
    (row,) = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    resolved_at = at + dt.timedelta(minutes=10)
    pc.resolve_candidate(ledger, row_id=int(row["id"]), resolution="WIN", pnl_dollars=20.0,
                         resolved_at=resolved_at)

    # a retry of the exact same fire write arrives late
    pc.record_candidate_fire(ledger, strategy="macd_rsi", key="macd_rsi_rsi_low",
                             proposed_value=35.0, cycle_at=at, direction="call",
                             entry_price=400.0, quantity=1)

    (row,) = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert row["status"] == "resolved"
    assert row["resolution"] == "WIN"
    assert row["pnl_dollars"] == 20.0


def test_the_handler_does_not_duplicate_a_fire_across_two_calls_on_the_same_cycle(
        monkeypatch, ledger):
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=31.0, adx=30.0, **CALL_BAR)
    ctx = _context(_real_decision(now))

    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_low", 35.0), ctx)
    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_low", 35.0), ctx)

    rows = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert len(rows) == 1


# --------------------------------------------------------------------------- the 30-trade floor


def _resolve_n_independent(conn, *, n, pnl, key="macd_rsi_rsi_low", value=35.0):
    """`n` independent (non-overlapping, 2 hours apart) resolved trials for one candidate."""
    for i in range(n):
        at = BASE_AT + dt.timedelta(hours=2 * i)
        resolved = at + dt.timedelta(minutes=5)
        pc.record_candidate_fire(conn, strategy="macd_rsi", key=key, proposed_value=value,
                                 cycle_at=at, direction="call", entry_price=400.0, quantity=1)
        row_id = conn.execute(
            "SELECT id FROM strategy_parameter_candidate WHERE strategy = 'macd_rsi' AND "
            "key = ? AND proposed_value = ? AND cycle_at = ?",
            (key, value, at.isoformat())).fetchone()[0]
        pc.resolve_candidate(conn, row_id=int(row_id),
                             resolution="WIN" if pnl > 0 else "LOSS", pnl_dollars=pnl,
                             resolved_at=resolved)


def test_candidate_verdict_floor_is_thirty_not_parameter_tuners_twenty(ledger):
    assert pt.MIN_TRADES_TO_PROPOSE == 20
    assert MIN_TRADES == 30
    _resolve_n_independent(ledger, n=25, pnl=-50.0)      # above 20, below 30
    verdict, reasons, n = pc.candidate_verdict(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert n == 25
    assert verdict == Verdict.REVIEW
    assert any("insufficient sample" in r for r in reasons)


def test_candidate_verdict_grades_once_thirty_is_reached(ledger):
    _resolve_n_independent(ledger, n=MIN_TRADES, pnl=-50.0)
    verdict, reasons, n = pc.candidate_verdict(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert n == MIN_TRADES
    assert verdict == Verdict.ELIMINATE
    assert reasons


# ------------------------------------------------------------------------------------ no mutation


def test_the_handler_never_mutates_the_config_dict_it_was_given(monkeypatch, ledger):
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=31.0, adx=30.0, **CALL_BAR)
    real = _real_decision(now)

    config = {"macd_rsi_rsi_low": 30.0, "symbol": "TSLA"}
    config_before = dict(config)
    ctx = _context(real)

    pc._macd_rsi_candidate_handler(ledger, config, now, _row("macd_rsi_rsi_low", 35.0), ctx)

    assert config == config_before, "the handler must override its OWN copy, never the caller's"
    # the real decision this cycle already computed is a frozen dataclass; re-deriving it from
    # the same (unpatched-by-the-handler) inputs must still agree with itself
    assert real.status == "no-signal" and real.side is None


def test_the_handler_leaves_the_real_rules_module_level_constants_untouched(monkeypatch, ledger):
    """`tbot.shadow_learning.compute.macd_rsi` keeps one piece of module state (`_REPORTED`, a dedup set for
    one-time error logging on a bad config value) -- the candidate handler must not grow it just
    because it happened to run."""
    slot_close, now = _now_for(120.0)
    _patch_reading(monkeypatch, slot_close, rsi=31.0, adx=30.0, **CALL_BAR)
    ctx = _context(_real_decision(now))
    before = set(m._REPORTED)

    pc._macd_rsi_candidate_handler(ledger, {}, now, _row("macd_rsi_rsi_low", 35.0), ctx)

    assert before == m._REPORTED


# ------------------------------------------------------------------- resolution against real marks


def test_a_fired_candidate_resolves_against_the_underlyings_own_later_bar(monkeypatch, ledger):
    slot1, now1 = _now_for(120.0)
    _patch_reading(monkeypatch, slot1, rsi=31.0, adx=30.0, close=400.0, **CALL_BAR)
    ctx1 = _context(_real_decision(now1))
    pc._macd_rsi_candidate_handler(ledger, {}, now1, _row("macd_rsi_rsi_low", 35.0), ctx1)

    (row,) = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert row["status"] == "open"
    assert row["direction"] == "call"
    assert row["entry_price"] == 400.0
    assert row["occ_symbol"] is None            # CLAUDE.md section 2: unknown is not zero

    # the next five-minute bar: the histogram has turned down against the call lot, and the
    # underlying is up 20 points
    slot2, now2 = _now_for(125.0)
    _patch_reading(monkeypatch, slot2, rsi=40.0, hist=-0.40, hist_prev=-0.10, hist_prev2=-0.05,
                   adx=30.0, close=420.0)
    ctx2 = _context(_real_decision(now2))
    pc._macd_rsi_candidate_handler(ledger, {}, now2, _row("macd_rsi_rsi_low", 35.0), ctx2)

    (row,) = pc.candidate_rows(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert row["status"] == "resolved"
    assert row["resolution"] == "WIN"
    assert row["pnl_dollars"] == pytest.approx((420.0 - 400.0) * 100.0)

    verdict, _reasons, n = pc.candidate_verdict(ledger, "macd_rsi", "macd_rsi_rsi_low", 35.0)
    assert n == 1
    assert verdict == Verdict.REVIEW            # one trade: nowhere near the 30-floor
