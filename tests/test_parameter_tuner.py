"""Per-strategy parameter tuning (TRADE-LEARNING-LOOP, 7 Nov 2026): a bounded nudge to one
whitelisted knob, proposed from a strategy's own resolved outcomes, never applied.

The operator's own chosen floor is 20 independent trades to propose (not the 30 used
elsewhere in this repo to promote) -- see ``parameter_tuner``'s own module docstring for
the noise-band numbers behind that split. Every test here that creates trades spaces them
far enough apart that `independent_rows` counts every one -- these tests are about the
floor/bounds/dead-zone/demotion logic, not about the independence sweep itself, which has
its own tests elsewhere.
"""
import datetime as dt

import pytest

from tbot.learning import parameter_tuner as pt
from tbot.market_calendar import ET
from tbot.research.strategy import Verdict
from tbot.storage.config_table import BOUNDS
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import record_shadow_candidate, resolve_prediction

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _clean_measured_target_registry():
    """`_MEASURED_TARGET_FNS` is module-global state; a test that registers one must not
    leak it into another test (the exact kind of cross-test pollution this repo has been
    bitten by before -- LAB_ONLY_SIGNALS, 6 Nov 2026)."""
    saved = dict(pt._MEASURED_TARGET_FNS)
    pt._MEASURED_TARGET_FNS.clear()
    yield
    pt._MEASURED_TARGET_FNS.clear()
    pt._MEASURED_TARGET_FNS.update(saved)


def _predict(conn, *, at, occ, signal="opening_drive", hold_h=1.0,
            resolution="WIN", pnl=10.0):
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=hold_h, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due)
    row = conn.execute(
        "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution)


def _independent_batch(conn, strategy, n, *, pnl=10.0, resolution="WIN"):
    """`n` independent (non-overlapping) trades for `strategy`, 2 hours apart.

    `record_shadow_candidate` is idempotent on `(cycle_at, occ_symbol)` -- a key already
    held by a DIFFERENT signal is silently refused, the first strategy to claim it keeps
    it. So two different strategies' batches must never share a `(cycle_at, occ_symbol)`
    pair: each strategy gets its own, large, hash-derived day offset.
    """
    day_offset = abs(hash(strategy)) % 1000
    base = BASE + dt.timedelta(days=day_offset)
    for i in range(n):
        at = base + dt.timedelta(hours=2 * i)
        _predict(conn, at=at, occ=f"TSLA2611{6 + i % 3:02d}C0{day_offset % 10}{i:02d}000",
                signal=strategy, pnl=pnl, resolution=resolution)


# --------------------------------------------------------------------------- whitelist/bounds


def test_every_tunable_key_has_an_operator_reviewed_bound():
    for strategy, keys in pt.TUNABLE_KEYS.items():
        for key in keys:
            assert key in BOUNDS, f"{strategy}/{key} has no entry in config_table.BOUNDS"


def test_propose_nudge_rejects_an_unknown_strategy(ledger):
    with pytest.raises(ValueError, match="no tunable keys"):
        pt.propose_nudge(ledger, "not_a_real_strategy", "whatever", current_value=1.0)


def test_propose_nudge_rejects_a_key_not_whitelisted_for_that_strategy(ledger):
    with pytest.raises(ValueError, match="not a whitelisted key"):
        pt.propose_nudge(ledger, "opening_drive", "long_term_stop_fraction",
                         current_value=0.2)


# --------------------------------------------------------------------------- the floor (20)


def test_propose_nudge_is_insufficient_below_the_floor(ledger):
    _independent_batch(ledger, "opening_drive", pt.MIN_TRADES_TO_PROPOSE - 1)
    out = pt.propose_nudge(ledger, "opening_drive", "opening_drive_move_threshold",
                           current_value=0.0015)
    assert isinstance(out, pt.Insufficient)
    assert str(pt.MIN_TRADES_TO_PROPOSE) in out.reason
    assert out.independent_n == pt.MIN_TRADES_TO_PROPOSE - 1


def test_propose_nudge_clears_the_floor_at_exactly_twenty(ledger):
    """The floor is 20, not 30 -- the operator's own explicit choice, 7 Nov 2026."""
    _independent_batch(ledger, "opening_drive", pt.MIN_TRADES_TO_PROPOSE)
    out = pt.propose_nudge(ledger, "opening_drive", "opening_drive_move_threshold",
                           current_value=0.0015)
    # No measured-target method is registered, so this is still Insufficient --
    # but for THAT reason, never for the floor.
    assert isinstance(out, pt.Insufficient)
    assert "measured-target" in out.reason
    assert out.independent_n == pt.MIN_TRADES_TO_PROPOSE


# --------------------------------------------------------------------------- honest absence


def test_propose_nudge_is_honest_about_every_key_having_no_method_yet(ledger):
    """CLAUDE.md section 2: unknown is not zero. Every whitelisted key, with a real
    sample, must say plainly that no measured-target method exists -- never fabricate
    one from the wrong data (the module docstring explains exactly why, per key)."""
    for strategy, keys in pt.TUNABLE_KEYS.items():
        _independent_batch(ledger, strategy, pt.MIN_TRADES_TO_PROPOSE)
        for key in keys:
            out = pt.propose_nudge(ledger, strategy, key, current_value=BOUNDS[key][0])
            assert isinstance(out, pt.Insufficient), (strategy, key)
            assert "no measured-target method" in out.reason, (strategy, key)


# --------------------------------------------------------------------------- once a method exists


def test_propose_nudge_moves_part_way_toward_the_measured_target(ledger):
    pt.register_measured_target("long_term_stop_fraction", lambda rows: 0.35)
    _independent_batch(ledger, "long_term", pt.MIN_TRADES_TO_PROPOSE)
    out = pt.propose_nudge(ledger, "long_term", "long_term_stop_fraction",
                           current_value=0.20)
    assert isinstance(out, pt.Proposal)
    # prior + (target - prior) / 3.0 = 0.20 + (0.35 - 0.20) / 3.0 = 0.25
    assert out.proposed_value == pytest.approx(0.25)
    assert out.measured_target == 0.35
    assert out.independent_n == pt.MIN_TRADES_TO_PROPOSE


def test_propose_nudge_clamps_to_the_bound_even_after_the_partial_move(ledger):
    lo, hi = BOUNDS["long_term_stop_fraction"]
    pt.register_measured_target("long_term_stop_fraction", lambda rows: hi + 10.0)
    _independent_batch(ledger, "long_term", pt.MIN_TRADES_TO_PROPOSE)
    out = pt.propose_nudge(ledger, "long_term", "long_term_stop_fraction",
                           current_value=hi - 0.01)
    assert isinstance(out, pt.Proposal)
    assert lo <= out.proposed_value <= hi


def test_propose_nudge_respects_the_dead_zone(ledger):
    pt.register_measured_target("long_term_stop_fraction", lambda rows: 0.2001)
    _independent_batch(ledger, "long_term", pt.MIN_TRADES_TO_PROPOSE)
    out = pt.propose_nudge(ledger, "long_term", "long_term_stop_fraction",
                           current_value=0.20)
    assert isinstance(out, pt.Insufficient)
    assert "dead zone" in out.reason


def test_propose_nudge_is_insufficient_when_the_method_itself_finds_nothing(ledger):
    pt.register_measured_target("long_term_stop_fraction", lambda rows: None)
    _independent_batch(ledger, "long_term", pt.MIN_TRADES_TO_PROPOSE)
    out = pt.propose_nudge(ledger, "long_term", "long_term_stop_fraction",
                           current_value=0.20)
    assert isinstance(out, pt.Insufficient)
    assert "found nothing to measure" in out.reason


# --------------------------------------------------------------------------- record/read


def test_record_and_read_a_proposal_round_trips(ledger):
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposal, now=BASE)
    (row,) = pt.proposal_rows(ledger)
    assert row["strategy"] == "long_term"
    assert row["key"] == "long_term_stop_fraction"
    assert row["status"] == "proposed"
    assert row["proposed_value"] == 0.25
    assert row["reason"] is None


def test_record_proposal_is_idempotent_on_strategy_and_key(ledger):
    first = pt.Insufficient("long_term", "long_term_stop_fraction", 5, "only 5")
    pt.record_proposal(ledger, first, now=BASE)
    second = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                         current_value=0.20, proposed_value=0.25,
                         measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, second, now=BASE + dt.timedelta(hours=1))
    rows = pt.proposal_rows(ledger)
    assert len(rows) == 1
    assert rows[0]["status"] == "proposed"       # the later write replaced the row


def test_record_proposal_requires_a_tz_aware_now(ledger):
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    with pytest.raises(ValueError, match="tz-aware"):
        pt.record_proposal(ledger, proposal, now=dt.datetime(2026, 11, 7, 10, 0))


# --------------------------------------------------------------------------- demotion


def test_demotion_verdict_is_review_below_the_sample_floor(ledger):
    _independent_batch(ledger, "opening_drive", 5, resolution="LOSS", pnl=-50.0)
    verdict, reasons, n = pt.demotion_verdict(ledger, "opening_drive")
    assert verdict == Verdict.REVIEW
    assert n == 5
    assert any("insufficient sample" in r for r in reasons)


def test_demotion_verdict_flags_a_clear_loser(ledger):
    _independent_batch(ledger, "opening_drive", 35, resolution="LOSS", pnl=-50.0)
    verdict, reasons, n = pt.demotion_verdict(ledger, "opening_drive")
    assert verdict == Verdict.ELIMINATE
    assert n == 35
    assert reasons


def test_demotion_verdict_keeps_a_clear_winner(ledger):
    _independent_batch(ledger, "opening_drive", 35, resolution="WIN", pnl=50.0)
    verdict, _reasons, n = pt.demotion_verdict(ledger, "opening_drive")
    assert verdict == Verdict.KEEP
    assert n == 35


def test_demotion_verdict_rejects_an_unknown_strategy(ledger):
    with pytest.raises(ValueError, match="not a known strategy"):
        pt.demotion_verdict(ledger, "not_a_real_strategy")
