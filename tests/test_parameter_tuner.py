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
from _entry_order_support import record_entry_order

from tbot.learning import parameter_tuner as pt
from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.research.strategy import Verdict
from tbot.storage.config_table import BOUNDS
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    prediction_table_for,
    record_shadow_candidate,
    resolve_prediction,
)
from tbot.storage.signal_desk_features import record_signal_desk_decision_features

BASE =dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026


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
    # long_term's rows live in their own table since SEGREGATION Group E (11 Nov 2026).
    table = prediction_table_for(signal)
    row = conn.execute(
        f"SELECT id FROM {table} WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution, table=table)
    if signal == "long_term":
        # LEARN-3: a long_term row is a trade only if its entry order filled.
        record_entry_order(conn, occ=occ, at=at)


def _independent_batch(conn, strategy, n, *, pnl=10.0, resolution="WIN"):
    """`n` independent (non-overlapping) trades for `strategy`, 2 hours apart.

    `record_shadow_candidate` is idempotent on `(cycle_at, occ_symbol)` -- a key already
    held by a DIFFERENT signal is silently refused, the first strategy to claim it keeps
    it. So two different strategies' batches must never share a `(cycle_at, occ_symbol)`
    pair: each strategy gets its own, large, hash-derived day offset.

    The literal `signal` tag written is `STRATEGY_TAGS[strategy]`'s own first tag, not the
    bare `strategy` name -- identical for `opening_drive`/`macd_rsi`/`long_term` (each is its
    own one-tag tuple) but different for `signal_desk`, whose own tags are its five
    sub-signal names (`tier_promotion`'s "signal_desk is one indivisible unit"), never the
    literal string "signal_desk" itself.
    """
    day_offset = abs(hash(strategy)) % 1000
    base = BASE + dt.timedelta(days=day_offset)
    signal = tier_promotion.STRATEGY_TAGS[strategy][0]
    for i in range(n):
        at = base + dt.timedelta(hours=2 * i)
        _predict(conn, at=at, occ=f"TSLA2611{6 + i % 3:02d}C0{day_offset % 10}{i:02d}000",
                signal=signal, pnl=pnl, resolution=resolution)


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
    pt.register_measured_target("long_term_stop_fraction",
                                lambda conn, rows: (0.35, pt.MIN_TRADES_TO_PROPOSE))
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
    pt.register_measured_target("long_term_stop_fraction",
                                lambda conn, rows: (hi + 10.0, pt.MIN_TRADES_TO_PROPOSE))
    _independent_batch(ledger, "long_term", pt.MIN_TRADES_TO_PROPOSE)
    out = pt.propose_nudge(ledger, "long_term", "long_term_stop_fraction",
                           current_value=hi - 0.01)
    assert isinstance(out, pt.Proposal)
    assert lo <= out.proposed_value <= hi


def test_propose_nudge_respects_the_dead_zone(ledger):
    pt.register_measured_target("long_term_stop_fraction",
                                lambda conn, rows: (0.2001, pt.MIN_TRADES_TO_PROPOSE))
    _independent_batch(ledger, "long_term", pt.MIN_TRADES_TO_PROPOSE)
    out = pt.propose_nudge(ledger, "long_term", "long_term_stop_fraction",
                           current_value=0.20)
    assert isinstance(out, pt.Insufficient)
    assert "dead zone" in out.reason


def test_propose_nudge_is_insufficient_when_the_method_itself_finds_nothing(ledger):
    pt.register_measured_target("long_term_stop_fraction", lambda conn, rows: None)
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


def test_a_rejection_never_overwrites_a_still_live_proposed_row(ledger):
    """INTEGRATION-AUDIT-9NOV: without this guard, the nightly measured pass's own
    `Insufficient` (e.g. a key with no measured-target method -- exactly the keys a
    model-sourced nudge exists to help with) would silently erase a still-untested
    proposed row the same night, before candidate testing or shadow auto-promotion ever
    sees it."""
    proposed = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposed, now=BASE, source="model")
    rejection = pt.Insufficient("long_term", "long_term_stop_fraction", 0,
                               "no measured-target method registered for this key")
    pt.record_proposal(ledger, rejection, now=BASE + dt.timedelta(hours=1))
    (row,) = pt.proposal_rows(ledger)
    assert row["status"] == "proposed"
    assert row["proposed_value"] == 0.25
    assert row["source"] == "model"              # untouched -- the rejection never landed


def test_a_new_proposal_still_replaces_an_older_proposed_row(ledger):
    """The other half of the same guard: a REJECTION is held back, but a newer, concrete
    `Proposal` still replaces an older one unconditionally, whatever either one's source --
    "a later cycle's answer must land" still holds for two real answers, only a rejection is
    special-cased."""
    first = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                        current_value=0.20, proposed_value=0.25,
                        measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, first, now=BASE, source="model")
    second = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                         current_value=0.20, proposed_value=0.22,
                         measured_target=0.22, independent_n=30)
    pt.record_proposal(ledger, second, now=BASE + dt.timedelta(hours=1))
    (row,) = pt.proposal_rows(ledger)
    assert row["proposed_value"] == 0.22
    assert row["source"] == "measured"


def test_a_rejection_overwrites_a_prior_rejection_as_before(ledger):
    """The guard only holds back a rejection when a PROPOSED row is standing; two
    rejections in a row must still behave exactly as `test_record_proposal_is_idempotent_
    on_strategy_and_key` already proves for the proposed/insufficient case."""
    first = pt.Insufficient("long_term", "long_term_stop_fraction", 3, "only 3")
    pt.record_proposal(ledger, first, now=BASE)
    second = pt.Insufficient("long_term", "long_term_stop_fraction", 7, "only 7")
    pt.record_proposal(ledger, second, now=BASE + dt.timedelta(hours=1))
    (row,) = pt.proposal_rows(ledger)
    assert row["independent_n"] == 7
    assert row["reason"] == "only 7"


def test_propose_nudge_is_insufficient_when_most_wins_have_no_feature_row(ledger):
    """INTEGRATION-AUDIT-9NOV (found 9 Nov 2026), the exact real repro: 24 independent
    trades clear `MIN_TRADES_TO_PROPOSE` (20), but only 1 win has a readable `od_move`
    feature row (23 predate raw-feature-capture). Without the second floor check, this
    would return a `Proposal` reporting `independent_n=24` while `measured_target` was
    actually computed from a single data point."""
    pt.register_measured_target(
        "opening_drive_move_threshold", pt._opening_drive_move_threshold_target)
    for i in range(23):
        _predict(ledger, at=BASE + dt.timedelta(hours=2 * i),
                occ=f"TSLA26112{i % 9}C0500{i:02d}000", resolution="WIN")   # no features
    _predict_with_move(ledger, at=BASE + dt.timedelta(hours=100), occ="TSLA261120C0599000",
                       resolution="WIN", od_move=0.25)
    out = pt.propose_nudge(ledger, "opening_drive", "opening_drive_move_threshold",
                           current_value=0.0015)
    assert isinstance(out, pt.Insufficient)
    assert out.independent_n == 1
    assert "1 of 24" in out.reason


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


# ------------------------------- opening_drive_move_threshold's real method (8 Nov 2026)


def _predict_with_move(conn, *, at, occ, resolution, od_move, pnl=10.0):
    """Like `_predict`, but also writes `shadow_decision_features.od_move` -- the one
    reading `_opening_drive_move_threshold_target` actually needs."""
    due = at + dt.timedelta(hours=1.0)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="opening_drive", confidence=0.55,
        hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due, features={"od_move": od_move})
    row = conn.execute(
        "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution)


def test_opening_drive_target_is_the_median_absolute_move_among_wins(ledger):
    """3 wins at |move| 0.10/0.20/0.30 (one on the down side), 1 loss at 0.90 that must be
    ignored -- a loss says nothing about where the threshold should sit."""
    _predict_with_move(ledger, at=BASE, occ="TSLA261120C04001", resolution="WIN", od_move=0.10)
    _predict_with_move(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120C04002",
                       resolution="WIN", od_move=-0.20)
    _predict_with_move(ledger, at=BASE + dt.timedelta(hours=4), occ="TSLA261120C04003",
                       resolution="WIN", od_move=0.30)
    _predict_with_move(ledger, at=BASE + dt.timedelta(hours=6), occ="TSLA261120C04004",
                       resolution="LOSS", od_move=0.90, pnl=-10.0)
    rows = pt.strategy_outcomes_since_version(ledger, "opening_drive")
    graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
    target, n = pt._opening_drive_move_threshold_target(ledger, graded)
    assert target == pytest.approx(0.20)
    assert n == 3


def test_opening_drive_target_is_none_with_zero_wins(ledger):
    _predict_with_move(ledger, at=BASE, occ="TSLA261120C04005", resolution="LOSS",
                       od_move=0.25, pnl=-10.0)
    rows = pt.strategy_outcomes_since_version(ledger, "opening_drive")
    graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
    assert pt._opening_drive_move_threshold_target(ledger, graded) is None


def test_opening_drive_target_skips_a_win_with_no_recorded_feature_row(ledger):
    """A row from before raw-feature-capture shipped (no `shadow_decision_features` row at
    all) must be skipped, never treated as a move of zero."""
    _predict(ledger, at=BASE, occ="TSLA261120C04006", resolution="WIN")   # no features=
    _predict_with_move(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120C04007",
                       resolution="WIN", od_move=0.40)
    rows = pt.strategy_outcomes_since_version(ledger, "opening_drive")
    graded = [r for r in rows if r.resolution in ("WIN", "LOSS")]
    target, n = pt._opening_drive_move_threshold_target(ledger, graded)
    assert target == pytest.approx(0.40)
    assert n == 1


def test_opening_drive_move_threshold_is_registered_for_real(ledger):
    """Unlike every other key, this one must NOT say "no measured-target method" once the
    real registry (not the per-test cleared one) is in effect -- confirmed by registering
    the real module-level function back for just this one test."""
    pt.register_measured_target(
        "opening_drive_move_threshold", pt._opening_drive_move_threshold_target)
    for i in range(pt.MIN_TRADES_TO_PROPOSE):
        _predict_with_move(ledger, at=BASE + dt.timedelta(hours=2 * i),
                           occ=f"TSLA261120C041{i:02d}", resolution="WIN", od_move=0.20)
    out = pt.propose_nudge(ledger, "opening_drive", "opening_drive_move_threshold",
                           current_value=0.0015)
    assert isinstance(out, pt.Proposal)
    assert out.measured_target == pytest.approx(0.20)


def test_opening_drive_move_threshold_is_really_registered_at_import_time():
    """Not inside the autouse-cleared test registry (which exists precisely so tests can
    register their own throwaway copies without touching the real one) -- a fresh process,
    so there is no chance of reading a registry some earlier test already mutated."""
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-c",
         "import tbot.learning.parameter_tuner as pt; "
         "print('opening_drive_move_threshold' in pt._MEASURED_TARGET_FNS); "
         "print(pt._MEASURED_TARGET_FNS['opening_drive_move_threshold'] "
         "is pt._opening_drive_move_threshold_target)"],
        capture_output=True, text=True, check=True, timeout=30)
    assert out.stdout.splitlines() == ["True", "True"], out.stdout + out.stderr


# ------------------------------------- macd_rsi's three real methods (8 Nov 2026) and
# ------------------------------------- long_term_target_dte's (8 Nov 2026)


def _predict_macd_rsi(conn, *, at, occ, resolution, mr_rsi=None, mr_adx=None, pnl=10.0):
    """Like `_predict_with_move`, but for `macd_rsi` -- writes whichever of `mr_rsi`/`mr_adx`
    is given into `shadow_decision_features`, the two readings the macd_rsi real methods need."""
    due = at + dt.timedelta(hours=1.0)
    features = {}
    if mr_rsi is not None:
        features["mr_rsi"] = mr_rsi
    if mr_adx is not None:
        features["mr_adx"] = mr_adx
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="macd_rsi", confidence=0.55,
        hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due, features=features)
    row = conn.execute(
        "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution)


def _predict_long_term(conn, *, at, occ, resolution, dte, pnl=10.0):
    """Like `_predict`, but with a configurable `dte` -- the one field
    `_long_term_target_dte_target` reads, straight off `PredictionRow` itself."""
    due = at + dt.timedelta(hours=1.0)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=dte, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="long_term", confidence=0.55,
        hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due)
    row = conn.execute(
        "SELECT id FROM long_term_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution, table="long_term_prediction")
    record_entry_order(conn, occ=occ, at=at)      # LEARN-3: a filled entry order makes it a trade


def _predict_signal_desk(conn, *, at, occ, signal, resolution, chart_rsi=None, pnl=10.0):
    """Like `_predict_macd_rsi`, but for `signal_desk`'s own tags -- writes `chart_rsi` into
    `signal_desk_decision_features`, NOT `shadow_decision_features` (a separate table, keyed
    on `(cycle_at, signal_name)` rather than `(cycle_at, occ_symbol)` -- see that module's own
    docstring for why)."""
    due = at + dt.timedelta(hours=1.0)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due)
    if chart_rsi is not None:
        record_signal_desk_decision_features(
            conn, cycle_at=at, market_date=at.astimezone(ET).date(),
            rows=[{"signal_name": signal, "chart_rsi": chart_rsi}])
    row = conn.execute(
        "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution)


def _independent_graded(conn, strategy):
    rows = pt.strategy_outcomes_since_version(conn, strategy)
    return [r for r in rows if r.resolution in ("WIN", "LOSS")]


def test_macd_rsi_rsi_low_target_is_the_median_rsi_among_winning_calls(ledger):
    """3 winning CALLS at RSI 20/30/40, a LOSS at RSI 25 that must be ignored, and a
    winning PUT at RSI 70 that must be excluded (not this key's side)."""
    _predict_macd_rsi(ledger, at=BASE, occ="TSLA261120C05001", resolution="WIN", mr_rsi=20.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120C05002",
                      resolution="WIN", mr_rsi=30.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=4), occ="TSLA261120C05003",
                      resolution="WIN", mr_rsi=40.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=6), occ="TSLA261120C05004",
                      resolution="LOSS", mr_rsi=25.0, pnl=-10.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=8), occ="TSLA261120C05005",
                      resolution="WIN", mr_rsi=70.0)
    graded = _independent_graded(ledger, "macd_rsi")
    target, n = pt._macd_rsi_rsi_low_target(ledger, graded)
    assert target == pytest.approx(30.0)
    assert n == 3


def test_macd_rsi_rsi_low_target_is_none_with_zero_wins(ledger):
    _predict_macd_rsi(ledger, at=BASE, occ="TSLA261120C05006", resolution="LOSS",
                      mr_rsi=22.0, pnl=-10.0)
    graded = _independent_graded(ledger, "macd_rsi")
    assert pt._macd_rsi_rsi_low_target(ledger, graded) is None


def test_macd_rsi_rsi_low_target_skips_a_win_with_no_recorded_feature_row(ledger):
    """A row from before raw-feature-capture shipped (no `shadow_decision_features` row at
    all) must be skipped, never treated as a move of zero."""
    _predict(ledger, at=BASE, occ="TSLA261120C05007", signal="macd_rsi",
            resolution="WIN")   # no features=
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120C05008",
                      resolution="WIN", mr_rsi=35.0)
    graded = _independent_graded(ledger, "macd_rsi")
    target, n = pt._macd_rsi_rsi_low_target(ledger, graded)
    assert target == pytest.approx(35.0)
    assert n == 1


def test_macd_rsi_rsi_high_target_is_the_median_rsi_among_winning_puts(ledger):
    """The mirror: 3 winning PUTS at RSI 60/70/80, a LOSS at RSI 65 ignored, a winning CALL
    at RSI 20 excluded."""
    _predict_macd_rsi(ledger, at=BASE, occ="TSLA261120P05101", resolution="WIN", mr_rsi=60.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120P05102",
                      resolution="WIN", mr_rsi=70.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=4), occ="TSLA261120P05103",
                      resolution="WIN", mr_rsi=80.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=6), occ="TSLA261120P05104",
                      resolution="LOSS", mr_rsi=65.0, pnl=-10.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=8), occ="TSLA261120P05105",
                      resolution="WIN", mr_rsi=20.0)
    graded = _independent_graded(ledger, "macd_rsi")
    target, n = pt._macd_rsi_rsi_high_target(ledger, graded)
    assert target == pytest.approx(70.0)
    assert n == 3


def test_macd_rsi_rsi_high_target_is_none_with_zero_wins(ledger):
    _predict_macd_rsi(ledger, at=BASE, occ="TSLA261120P05106", resolution="LOSS",
                      mr_rsi=62.0, pnl=-10.0)
    graded = _independent_graded(ledger, "macd_rsi")
    assert pt._macd_rsi_rsi_high_target(ledger, graded) is None


def test_macd_rsi_rsi_high_target_skips_a_win_with_no_recorded_feature_row(ledger):
    _predict(ledger, at=BASE, occ="TSLA261120P05107", signal="macd_rsi",
            resolution="WIN")   # no features=
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120P05108",
                      resolution="WIN", mr_rsi=75.0)
    graded = _independent_graded(ledger, "macd_rsi")
    target, n = pt._macd_rsi_rsi_high_target(ledger, graded)
    assert target == pytest.approx(75.0)
    assert n == 1


def test_macd_rsi_adx_flat_target_is_the_median_adx_among_wins_either_side(ledger):
    """3 wins at ADX 10/20/30 (one CALL, one PUT, one high-RSI PUT -- side is irrelevant to
    this key), a LOSS at ADX 25 that must be ignored."""
    _predict_macd_rsi(ledger, at=BASE, occ="TSLA261120C05201", resolution="WIN", mr_adx=10.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120P05202",
                      resolution="WIN", mr_adx=20.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=4), occ="TSLA261120P05203",
                      resolution="WIN", mr_adx=30.0)
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=6), occ="TSLA261120C05204",
                      resolution="LOSS", mr_adx=25.0, pnl=-10.0)
    graded = _independent_graded(ledger, "macd_rsi")
    target, n = pt._macd_rsi_adx_flat_target(ledger, graded)
    assert target == pytest.approx(20.0)
    assert n == 3


def test_macd_rsi_adx_flat_target_is_none_with_zero_wins(ledger):
    _predict_macd_rsi(ledger, at=BASE, occ="TSLA261120C05205", resolution="LOSS",
                      mr_adx=18.0, pnl=-10.0)
    graded = _independent_graded(ledger, "macd_rsi")
    assert pt._macd_rsi_adx_flat_target(ledger, graded) is None


def test_macd_rsi_adx_flat_target_skips_a_win_with_no_recorded_feature_row(ledger):
    _predict(ledger, at=BASE, occ="TSLA261120C05206", signal="macd_rsi",
            resolution="WIN")   # no features=
    _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120C05207",
                      resolution="WIN", mr_adx=28.0)
    graded = _independent_graded(ledger, "macd_rsi")
    target, n = pt._macd_rsi_adx_flat_target(ledger, graded)
    assert target == pytest.approx(28.0)
    assert n == 1


def test_long_term_target_dte_is_the_median_dte_among_wins(ledger):
    """3 wins at DTE 20/28/35, a LOSS at DTE 90 that must be ignored -- a loss says nothing
    about where the target should sit."""
    _predict_long_term(ledger, at=BASE, occ="TSLA261128C05301", resolution="WIN", dte=20)
    _predict_long_term(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261205C05302",
                       resolution="WIN", dte=28)
    _predict_long_term(ledger, at=BASE + dt.timedelta(hours=4), occ="TSLA261212C05303",
                       resolution="WIN", dte=35)
    _predict_long_term(ledger, at=BASE + dt.timedelta(hours=6), occ="TSLA270207C05304",
                       resolution="LOSS", dte=90, pnl=-10.0)
    graded = _independent_graded(ledger, "long_term")
    target, n = pt._long_term_target_dte_target(ledger, graded)
    assert target == pytest.approx(28.0)
    assert n == 3


def test_long_term_target_dte_is_none_with_zero_wins(ledger):
    _predict_long_term(ledger, at=BASE, occ="TSLA261128C05305", resolution="LOSS",
                       dte=30, pnl=-10.0)
    graded = _independent_graded(ledger, "long_term")
    assert pt._long_term_target_dte_target(ledger, graded) is None


def test_long_term_target_dte_skips_a_win_with_no_readable_dte(ledger):
    """`dte=None` (unknown) is skipped, never treated as zero -- CLAUDE.md section 2."""
    _predict_long_term(ledger, at=BASE, occ="TSLA261128C05306", resolution="WIN", dte=None)
    _predict_long_term(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261205C05307",
                       resolution="WIN", dte=42)
    graded = _independent_graded(ledger, "long_term")
    target, n = pt._long_term_target_dte_target(ledger, graded)
    assert target == pytest.approx(42.0)
    assert n == 1


def test_signal_desk_mean_reversion_rsi_low_target_is_the_median_rsi_among_wins(ledger):
    """3 winning `mean_reversion` entries triggered by the LOW (oversold) band at RSI
    20/30/40, a LOSS at RSI 25 that must be ignored, a winning HIGH-band entry at RSI 70
    that must be excluded (not this key's side), and -- the case that is genuinely new here,
    since `signal_desk` grades all 5 sub-signals as one unit (tier_promotion's own "signal_desk
    is one indivisible unit") -- a winning `momentum` entry at RSI 15 that must be excluded too:
    a different sub-signal's own reading says nothing about where `mean_reversion`'s threshold
    belongs, even though its RSI value alone would otherwise pass the low-band filter."""
    _predict_signal_desk(ledger, at=BASE, occ="TSLA261120C06001", signal="mean_reversion",
                         resolution="WIN", chart_rsi=20.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120C06002",
                         signal="mean_reversion", resolution="WIN", chart_rsi=30.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=4), occ="TSLA261120C06003",
                         signal="mean_reversion", resolution="WIN", chart_rsi=40.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=6), occ="TSLA261120C06004",
                         signal="mean_reversion", resolution="LOSS", chart_rsi=25.0, pnl=-10.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=8), occ="TSLA261120C06005",
                         signal="mean_reversion", resolution="WIN", chart_rsi=70.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=10), occ="TSLA261120C06009",
                         signal="momentum", resolution="WIN", chart_rsi=15.0)
    graded = _independent_graded(ledger, "signal_desk")
    target, n = pt._signal_desk_mean_reversion_rsi_low_target(ledger, graded)
    assert target == pytest.approx(30.0)
    assert n == 3


def test_signal_desk_mean_reversion_rsi_low_target_is_none_with_zero_wins(ledger):
    _predict_signal_desk(ledger, at=BASE, occ="TSLA261120C06006", signal="mean_reversion",
                         resolution="LOSS", chart_rsi=22.0, pnl=-10.0)
    graded = _independent_graded(ledger, "signal_desk")
    assert pt._signal_desk_mean_reversion_rsi_low_target(ledger, graded) is None


def test_signal_desk_mean_reversion_rsi_low_target_skips_a_win_with_no_feature_row(ledger):
    _predict_signal_desk(ledger, at=BASE, occ="TSLA261120C06007", signal="mean_reversion",
                         resolution="WIN")   # no chart_rsi=
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120C06008",
                         signal="mean_reversion", resolution="WIN", chart_rsi=35.0)
    graded = _independent_graded(ledger, "signal_desk")
    target, n = pt._signal_desk_mean_reversion_rsi_low_target(ledger, graded)
    assert target == pytest.approx(35.0)
    assert n == 1


def test_signal_desk_mean_reversion_rsi_high_target_is_the_median_rsi_among_wins(ledger):
    """The mirror: 3 winning HIGH-band `mean_reversion` entries at RSI 60/70/80, a LOSS at
    RSI 65 ignored, a winning LOW-band entry at RSI 20 excluded, and a winning `macd_cross`
    entry at RSI 85 excluded too -- a different sub-signal's reading, same reasoning as the
    `momentum` case in the low-band test above."""
    _predict_signal_desk(ledger, at=BASE, occ="TSLA261120P06101", signal="mean_reversion",
                         resolution="WIN", chart_rsi=60.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120P06102",
                         signal="mean_reversion", resolution="WIN", chart_rsi=70.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=4), occ="TSLA261120P06103",
                         signal="mean_reversion", resolution="WIN", chart_rsi=80.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=6), occ="TSLA261120P06104",
                         signal="mean_reversion", resolution="LOSS", chart_rsi=65.0, pnl=-10.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=8), occ="TSLA261120P06105",
                         signal="mean_reversion", resolution="WIN", chart_rsi=20.0)
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=10), occ="TSLA261120P06109",
                         signal="macd_cross", resolution="WIN", chart_rsi=85.0)
    graded = _independent_graded(ledger, "signal_desk")
    target, n = pt._signal_desk_mean_reversion_rsi_high_target(ledger, graded)
    assert target == pytest.approx(70.0)
    assert n == 3


def test_signal_desk_mean_reversion_rsi_high_target_is_none_with_zero_wins(ledger):
    _predict_signal_desk(ledger, at=BASE, occ="TSLA261120P06106", signal="mean_reversion",
                         resolution="LOSS", chart_rsi=62.0, pnl=-10.0)
    graded = _independent_graded(ledger, "signal_desk")
    assert pt._signal_desk_mean_reversion_rsi_high_target(ledger, graded) is None


def test_signal_desk_mean_reversion_rsi_high_target_skips_a_win_with_no_feature_row(ledger):
    _predict_signal_desk(ledger, at=BASE, occ="TSLA261120P06107", signal="mean_reversion",
                         resolution="WIN")   # no chart_rsi=
    _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=2), occ="TSLA261120P06108",
                         signal="mean_reversion", resolution="WIN", chart_rsi=75.0)
    graded = _independent_graded(ledger, "signal_desk")
    target, n = pt._signal_desk_mean_reversion_rsi_high_target(ledger, graded)
    assert target == pytest.approx(75.0)
    assert n == 1


@pytest.mark.parametrize(("strategy", "key", "fn_name"), [
    ("macd_rsi", "macd_rsi_rsi_low", "_macd_rsi_rsi_low_target"),
    ("macd_rsi", "macd_rsi_rsi_high", "_macd_rsi_rsi_high_target"),
    ("macd_rsi", "macd_rsi_adx_flat", "_macd_rsi_adx_flat_target"),
    ("long_term", "long_term_target_dte", "_long_term_target_dte_target"),
    ("signal_desk", "signal_desk_mean_reversion_rsi_low",
     "_signal_desk_mean_reversion_rsi_low_target"),
    ("signal_desk", "signal_desk_mean_reversion_rsi_high",
     "_signal_desk_mean_reversion_rsi_high_target"),
])
def test_each_newly_built_key_is_registered_for_real_through_propose_nudge(
        ledger, strategy, key, fn_name):
    """Unlike the eight keys that still say "no measured-target method", these four must
    produce an actual `Proposal` through the full `propose_nudge` path once the real
    function (not a test double) is registered back for just this test -- mirrors
    `test_opening_drive_move_threshold_is_registered_for_real`."""
    fn = getattr(pt, fn_name)
    pt.register_measured_target(key, fn)
    if strategy == "macd_rsi":
        if key == "macd_rsi_rsi_low":
            mr_rsi, mr_adx = 20.0, None
        elif key == "macd_rsi_rsi_high":
            mr_rsi, mr_adx = 70.0, None
        else:
            mr_rsi, mr_adx = None, 15.0
        for i in range(pt.MIN_TRADES_TO_PROPOSE):
            _predict_macd_rsi(ledger, at=BASE + dt.timedelta(hours=2 * i),
                              occ=f"TSLA261120C053{i:02d}", resolution="WIN",
                              mr_rsi=mr_rsi, mr_adx=mr_adx)
    elif strategy == "signal_desk":
        rsi = 20.0 if key == "signal_desk_mean_reversion_rsi_low" else 70.0
        for i in range(pt.MIN_TRADES_TO_PROPOSE):
            _predict_signal_desk(ledger, at=BASE + dt.timedelta(hours=2 * i),
                                 occ=f"TSLA261120C055{i:02d}", signal="mean_reversion",
                                 resolution="WIN", chart_rsi=rsi)
    else:
        for i in range(pt.MIN_TRADES_TO_PROPOSE):
            _predict_long_term(ledger, at=BASE + dt.timedelta(hours=2 * i),
                               occ=f"TSLA261205C054{i:02d}", resolution="WIN", dte=28)
    current = BOUNDS[key][0]
    out = pt.propose_nudge(ledger, strategy, key, current_value=current)
    assert isinstance(out, pt.Proposal), out
    assert out.independent_n == pt.MIN_TRADES_TO_PROPOSE


def test_the_newly_built_and_the_still_unbuilt_keys_are_correct_at_import_time():
    """The real module-level registry (a fresh process, bypassing the per-test autouse
    clear): the keys that have a real method must be registered, and the keys reasoned out
    of scope (structural-zero sample / a pre-registered statistical correction / exit-side
    circularity / no principled unit conversion from a raw feature to a strength floor --
    see the module docstring) must NOT be, so nobody mistakes an import-time no-op for a
    real method later. `signal_desk_mean_reversion_rsi_low`/`_high` (CONSOLE-RELIABILITY,
    13 Nov 2026) join the built list the same night `signal_desk` itself got real tunable
    keys; `signal_desk_macd_cross_floor` stays unbuilt -- a strength floor has no raw
    feature in the same units to measure a target from, the identical problem this module's
    docstring already states for `long_term_stop_fraction`/`long_term_take_profit_fraction`."""
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-c",
         "import tbot.learning.parameter_tuner as pt; "
         "built = ['macd_rsi_rsi_low', 'macd_rsi_rsi_high', 'macd_rsi_adx_flat', "
         "'long_term_target_dte', 'signal_desk_mean_reversion_rsi_low', "
         "'signal_desk_mean_reversion_rsi_high']; "
         "print(all(k in pt._MEASURED_TARGET_FNS for k in built)); "
         "not_built = ['strategy_space_bound_z', 'strategy_space_min_fold_fraction', "
         "'long_term_stop_fraction', 'long_term_take_profit_fraction', "
         "'signal_desk_macd_cross_floor']; "
         "print(all(k not in pt._MEASURED_TARGET_FNS for k in not_built))"],
        capture_output=True, text=True, check=True, timeout=30)
    assert out.stdout.splitlines() == ["True", "True"], out.stdout + out.stderr
