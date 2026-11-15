"""Shadow-only auto-promotion -- the ONE mechanism that may write a live settings row with
no human approval step (CLAUDE.md section 5, SHADOW-AUTO-PROMOTE, 9 Nov 2026). See
``tbot.shadow_learning.learning.shadow_auto_promotion``'s own module docstring for the design.

Covers: the 5-trade floor (not 20, not 30), the genuinely-positive verdict (the same
`eliminate` pipeline `tier_promotion.demotion_verdict` already uses), the safety checks
(a live value that moved since the proposal must not be clobbered; an exact value is never
re-applied), that `long_term` is never considered, the settings write and parameter-version
bump on an actual apply, that nothing is ever silent (a loud log line plus a permanent,
dashboard-visible row), the once-a-day gate, and the paper-only switch.
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest

from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.research.strategy import Verdict
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage.db import connect, migrate

MONDAY = dt.date(2026, 11, 2)
BASE = dt.datetime(2026, 11, 2, 9, 46, tzinfo=ET)
IN_SESSION = dt.datetime(2026, 11, 2, 12, 0, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)
LATER_AFTER_CLOSE = dt.datetime(2026, 11, 2, 23, 0, tzinfo=ET)
NEXT_DAY_AFTER_CLOSE = dt.datetime(2026, 11, 3, 16, 1, tzinfo=ET)
SUNDAY = dt.datetime(2026, 11, 1, 12, 0, tzinfo=ET)

STRATEGY = "macd_rsi"
KEY = "macd_rsi_rsi_low"
CURRENT_VALUE = 30.0
PROPOSED_VALUE = 28.0
"""Deliberately NOT `opening_drive`/`opening_drive_move_threshold`: that key is excluded from
auto-apply unconditionally by `CROSS_STRATEGY_READ_KEYS` (see
`test_opening_drive_move_threshold_is_never_auto_applied` below, which uses it on purpose).
Every other test in this file exercises the general apply mechanism and must not be
short-circuited by that one key's own special case."""


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


class _FakeAppliedRow:
    """A stand-in for `tbot.storage.config_sync.AppliedRow`, duck-typed (`.written`,
    `.problems`) exactly as `evaluate_candidates` reads it with `getattr`."""

    def __init__(self, *, written: bool, problems: tuple[str, ...] = ()) -> None:
        self.written = written
        self.problems = problems


def _config(tmp_path, **overrides) -> dict:
    cfg = {"data_dir": str(tmp_path), "shadow_auto_promotion_enabled": True,
          KEY: CURRENT_VALUE}
    cfg.update(overrides)
    return cfg


def _insert_proposal_row(conn, *, strategy: str = STRATEGY, key: str = KEY,
                         status: str = "proposed", current_value: float | None = CURRENT_VALUE,
                         proposed_value: float | None = PROPOSED_VALUE,
                         now: dt.datetime = BASE) -> None:
    conn.execute(
        "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
        "proposed_value, measured_target, independent_n, status, reason, proposed_at, "
        "recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(strategy, key) DO UPDATE SET current_value=excluded.current_value, "
        "proposed_value=excluded.proposed_value, status=excluded.status, "
        "proposed_at=excluded.proposed_at",
        (strategy, key, current_value, proposed_value, proposed_value, 25, status,
         None if status == "proposed" else "test fixture",
         now.isoformat(), dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()


def _insert_resolved(conn, *, strategy: str = STRATEGY, key: str = KEY,
                     proposed_value: float = PROPOSED_VALUE, cycle_at: dt.datetime,
                     resolved_at: dt.datetime, pnl_dollars: float) -> None:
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


def _resolved_batch(conn, n: int, *, pnl: float = 50.0, strategy: str = STRATEGY,
                    key: str = KEY, proposed_value: float = PROPOSED_VALUE) -> None:
    """`n` independent (non-overlapping) resolved candidates, two hours apart -- the same
    spacing `test_parameter_candidates.py`'s own `_resolved_batch` uses, so none is excluded
    by the overlap sweep and `n` is exactly what the floor sees."""
    base = BASE
    for i in range(n):
        start = base + dt.timedelta(hours=2 * i)
        _insert_resolved(conn, strategy=strategy, key=key, proposed_value=proposed_value,
                         cycle_at=start, resolved_at=start + dt.timedelta(minutes=30),
                         pnl_dollars=pnl)


# --------------------------------------------------------------------------- candidate grading


def test_candidate_auto_promotion_verdict_floor_is_five_not_twenty_or_thirty(ledger):
    """The whole point of SHADOW-AUTO-PROMOTE: the floor is 5, not parameter_tuner's 20 or
    tier_promotion's 30."""
    _resolved_batch(ledger, 5, pnl=50.0)
    verdict, _reasons, n = sap.candidate_auto_promotion_verdict(
        ledger, STRATEGY, KEY, PROPOSED_VALUE)
    assert n == 5
    assert verdict == Verdict.KEEP


def test_four_independent_trades_is_review_five_is_keep_named_after_the_floor(ledger):
    """The exact boundary CLAUDE.md section 5's SHADOW-AUTO-PROMOTE entry names: 4 trades
    must be refused (REVIEW, insufficient sample), 5 must clear the floor."""
    _resolved_batch(ledger, 4, pnl=50.0)
    verdict4, reasons4, n4 = sap.candidate_auto_promotion_verdict(
        ledger, STRATEGY, KEY, PROPOSED_VALUE)
    assert n4 == 4
    assert verdict4 == Verdict.REVIEW
    assert any("insufficient sample" in r for r in reasons4)

    _insert_resolved(ledger, cycle_at=BASE + dt.timedelta(hours=8),
                     resolved_at=BASE + dt.timedelta(hours=8, minutes=30), pnl_dollars=50.0)
    verdict5, _reasons5, n5 = sap.candidate_auto_promotion_verdict(
        ledger, STRATEGY, KEY, PROPOSED_VALUE)
    assert n5 == 5
    assert verdict5 == Verdict.KEEP


def test_a_clear_loser_at_the_floor_is_eliminate_not_keep(ledger):
    _resolved_batch(ledger, 5, pnl=-50.0)
    verdict, reasons, n = sap.candidate_auto_promotion_verdict(
        ledger, STRATEGY, KEY, PROPOSED_VALUE)
    assert n == 5
    assert verdict == Verdict.ELIMINATE
    assert reasons


def test_candidate_verdict_only_grades_the_exact_proposed_value(ledger):
    _resolved_batch(ledger, 5, pnl=50.0, proposed_value=PROPOSED_VALUE)
    verdict, _reasons, n = sap.candidate_auto_promotion_verdict(
        ledger, STRATEGY, KEY, 0.0099)
    assert n == 0
    assert verdict == Verdict.REVIEW


# ------------------------------------------------------------------------ evaluate_candidates


def test_evaluate_candidates_applies_a_genuinely_positive_candidate(ledger, tmp_path, caplog):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    cfg = _config(tmp_path)
    calls = []

    def apply_row(key, value, note):
        calls.append((key, value, note))
        return _FakeAppliedRow(written=True)

    with caplog.at_level(logging.WARNING):
        outcomes = sap.evaluate_candidates(ledger, cfg, now=AFTER_CLOSE, apply_row=apply_row)

    applied = [o for o in outcomes if isinstance(o, sap.Applied)]
    assert len(applied) == 1
    a = applied[0]
    assert a.strategy == STRATEGY and a.key == KEY
    assert a.old_value == CURRENT_VALUE
    assert a.new_value == PROPOSED_VALUE
    assert a.independent_n == 5
    assert calls == [(KEY, PROPOSED_VALUE, calls[0][2])]
    assert "SHADOW-AUTO-PROMOTE" in caplog.text
    assert STRATEGY in caplog.text and KEY in caplog.text


def test_a_real_apply_bumps_the_parameter_version(ledger, tmp_path):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    before, _ = tier_promotion.current_parameter_version(ledger, STRATEGY)
    sap.evaluate_candidates(ledger, _config(tmp_path), now=AFTER_CLOSE,
                            apply_row=lambda k, v, n: _FakeAppliedRow(written=True))
    after, started_at = tier_promotion.current_parameter_version(ledger, STRATEGY)
    assert after == before + 1
    assert started_at == AFTER_CLOSE


def test_a_real_apply_is_recorded_in_the_audit_table(ledger, tmp_path):
    """The dashboard-visible half of 'never silent': a permanent row, read by
    `auto_promotion_rows` / GET /api/shadow_auto_promotions."""
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    sap.evaluate_candidates(ledger, _config(tmp_path), now=AFTER_CLOSE,
                            apply_row=lambda k, v, n: _FakeAppliedRow(written=True))
    (row,) = sap.auto_promotion_rows(ledger)
    assert row["strategy"] == STRATEGY
    assert row["key"] == KEY
    assert row["old_value"] == CURRENT_VALUE
    assert row["new_value"] == PROPOSED_VALUE
    assert row["independent_n"] == 5


def test_below_the_floor_is_not_applied(ledger, tmp_path):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 4, pnl=50.0)
    outcomes = sap.evaluate_candidates(
        ledger, _config(tmp_path), now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")))
    assert all(isinstance(o, sap.NotApplied) for o in outcomes)


def test_an_eliminated_candidate_is_not_applied(ledger, tmp_path):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=-50.0)
    outcomes = sap.evaluate_candidates(
        ledger, _config(tmp_path), now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")))
    assert all(isinstance(o, sap.NotApplied) for o in outcomes)
    (o,) = [o for o in outcomes if o.key == KEY]
    assert "eliminate" in o.reason


def test_an_insufficient_status_row_is_never_considered(ledger, tmp_path):
    _insert_proposal_row(ledger, status="insufficient", proposed_value=None)
    _resolved_batch(ledger, 5, pnl=50.0)
    outcomes = sap.evaluate_candidates(
        ledger, _config(tmp_path), now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")))
    assert outcomes == [], "an 'insufficient' proposal has no proposed value to consider"


def test_a_live_value_that_moved_since_the_proposal_is_not_clobbered(ledger, tmp_path):
    """A human (or anything else) may have changed this key since the proposal was computed
    against `current_value` -- auto-applying over that would silently overwrite an unrelated
    change, so it is refused and stated instead."""
    _insert_proposal_row(ledger, current_value=CURRENT_VALUE)
    _resolved_batch(ledger, 5, pnl=50.0)
    cfg = _config(tmp_path, **{KEY: 0.0045})     # not CURRENT_VALUE any more
    outcomes = sap.evaluate_candidates(
        ledger, cfg, now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")))
    (o,) = outcomes
    assert isinstance(o, sap.NotApplied)
    assert "moved" in o.reason


def test_an_exact_value_already_applied_is_never_applied_twice(ledger, tmp_path):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    cfg = _config(tmp_path)
    sap.evaluate_candidates(ledger, cfg, now=AFTER_CLOSE,
                            apply_row=lambda k, v, n: _FakeAppliedRow(written=True))
    assert len(sap.auto_promotion_rows(ledger)) == 1

    # Even if the proposal's own `current_value` is re-pointed at the new live value (as a
    # fresh tuner pass would naturally do once the setting has actually changed), the SAME
    # proposed value must never be written again.
    _insert_proposal_row(ledger, current_value=PROPOSED_VALUE, proposed_value=PROPOSED_VALUE)
    second = sap.evaluate_candidates(
        ledger, {**cfg, KEY: PROPOSED_VALUE}, now=LATER_AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")))
    assert all(isinstance(o, sap.NotApplied) for o in second)
    assert len(sap.auto_promotion_rows(ledger)) == 1


def test_a_refused_settings_write_is_not_applied_and_is_logged(ledger, tmp_path, caplog):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    with caplog.at_level(logging.WARNING):
        outcomes = sap.evaluate_candidates(
            ledger, _config(tmp_path), now=AFTER_CLOSE,
            apply_row=lambda k, v, n: _FakeAppliedRow(
                written=False, problems=("Postgres did not answer",)))
    assert all(isinstance(o, sap.NotApplied) for o in outcomes)
    assert sap.auto_promotion_rows(ledger) == []
    assert "Postgres did not answer" in caplog.text
    # Not marked as applied: a later pass must retry it.
    (o,) = outcomes
    assert "retry" in o.reason or "refused" in o.reason


def test_live_value_already_equal_to_proposed_is_a_no_op(ledger, tmp_path):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    cfg = _config(tmp_path, **{KEY: PROPOSED_VALUE})
    outcomes = sap.evaluate_candidates(
        ledger, cfg, now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")))
    assert all(isinstance(o, sap.NotApplied) for o in outcomes)


def test_evaluate_candidates_requires_a_tz_aware_now(ledger, tmp_path):
    with pytest.raises(ValueError, match="tz-aware"):
        sap.evaluate_candidates(ledger, _config(tmp_path),
                                now=dt.datetime(2026, 11, 2, 16, 1),
                                apply_row=lambda *a: None)


# ------------------------------------------------------------------------ long_term exclusion


def test_long_term_is_never_considered_even_with_a_proposed_row(ledger, tmp_path):
    """Structural: `SHADOW_STRATEGIES` excludes `long_term` by construction, so even a
    `long_term` proposal sitting in the table (as `parameter_tuner` would write one) is never
    looked at here."""
    _insert_proposal_row(ledger, strategy="long_term", key="long_term_target_dte",
                         current_value=28.0, proposed_value=21.0)
    _resolved_batch(ledger, 10, pnl=50.0, strategy="long_term", key="long_term_target_dte",
                    proposed_value=21.0)
    cfg = _config(tmp_path, long_term_target_dte=28.0)
    outcomes = sap.evaluate_candidates(
        ledger, cfg, now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(
            AssertionError("must never be called for long_term")))
    assert outcomes == [], "long_term must never be considered, even when genuinely positive"
    assert "long_term" not in sap.SHADOW_STRATEGIES


def test_shadow_strategies_is_every_tunable_strategy_except_long_term():
    expected = frozenset(tier_promotion.TUNABLE_KEYS) - {"long_term"}
    assert expected == sap.SHADOW_STRATEGIES
    # CONSOLE-RELIABILITY (13 Nov 2026): signal_desk joined TUNABLE_KEYS the same night, so
    # this literal -- the actual concrete set, not just the derived `expected` above, so a
    # bug in the derivation itself can't mark its own homework -- grows with it.
    assert {"opening_drive", "macd_rsi", "signal_desk"} == sap.SHADOW_STRATEGIES


# ----------------------------------------------------------- cross-strategy-read-key exclusion


def test_opening_drive_move_threshold_is_never_auto_applied_even_genuinely_positive(
        ledger, tmp_path):
    """INTEGRATION-AUDIT-9NOV: `opening_drive_move_threshold` gates whether
    `tbot.paper_trading.compute.long_term.direction_from_drive` sees a direction at all (`read_drive`
    returns `"none"` under this threshold). Auto-applying it would change what `long_term`
    buys with no human approval -- the same bypass excluding `long_term` by name was meant to
    prevent, reached through a shared setting instead. Must be refused even with a clean,
    genuinely-positive 5-trade verdict -- the exact shape that WOULD apply for any other key."""
    _insert_proposal_row(ledger, strategy="opening_drive", key="opening_drive_move_threshold",
                         current_value=0.0030, proposed_value=0.0021)
    _resolved_batch(ledger, 10, pnl=50.0, strategy="opening_drive",
                    key="opening_drive_move_threshold", proposed_value=0.0021)
    cfg = _config(tmp_path, opening_drive_move_threshold=0.0030)
    outcomes = sap.evaluate_candidates(
        ledger, cfg, now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(
            AssertionError("must never be called for a CROSS_STRATEGY_READ_KEYS member")))
    assert all(isinstance(o, sap.NotApplied) for o in outcomes)
    (o,) = outcomes
    assert o.strategy == "opening_drive" and o.key == "opening_drive_move_threshold"
    assert "long_term" in o.reason
    assert sap.auto_promotion_rows(ledger) == []


def test_cross_strategy_read_keys_contains_exactly_the_known_coupling():
    """Named, not open-ended: today there is exactly one real coupling, proven by reading
    `tbot.paper_trading.compute.long_term.direction_from_drive`'s own dependency on `read_drive`'s arming
    threshold. A future addition needs the same kind of proof, per the module docstring."""
    assert frozenset({"opening_drive_move_threshold"}) == sap.CROSS_STRATEGY_READ_KEYS
    # Every excluded key must still be a real, legitimately-tunable key -- never a typo that
    # silently excludes nothing.
    all_tunable = {key for keys in tier_promotion.TUNABLE_KEYS.values() for key in keys}
    assert all_tunable >= sap.CROSS_STRATEGY_READ_KEYS


# -------------------------------------------------------------------------- the once-a-day gate


def test_maybe_run_nightly_refuses_inside_the_session(ledger, tmp_path):
    assert sap.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION,
                                 apply_row=lambda *a: None) is None


def test_maybe_run_nightly_refuses_on_a_non_trading_day(ledger, tmp_path):
    assert sap.maybe_run_nightly(ledger, _config(tmp_path), now=SUNDAY,
                                 apply_row=lambda *a: None) is None


def test_maybe_run_nightly_runs_once_after_close_and_not_again_the_same_day(ledger, tmp_path):
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    cfg = _config(tmp_path)
    calls = []

    def apply_row(k, v, n):
        calls.append((k, v))
        return _FakeAppliedRow(written=True)

    first = sap.maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE, apply_row=apply_row)
    assert first is not None
    assert len(calls) == 1
    again = sap.maybe_run_nightly(ledger, cfg, now=LATER_AFTER_CLOSE, apply_row=apply_row)
    assert again is None, "a second call the same day must not re-run the pass"
    assert len(calls) == 1


def test_maybe_run_nightly_runs_again_on_a_later_trading_day(ledger, tmp_path):
    cfg = _config(tmp_path)
    sap.maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE, apply_row=lambda *a: None)
    second = sap.maybe_run_nightly(ledger, cfg, now=NEXT_DAY_AFTER_CLOSE,
                                   apply_row=lambda *a: None)
    assert second is not None, "a new trading day's close must run the pass again"


def test_maybe_run_nightly_is_a_no_op_when_the_switch_is_off(ledger, tmp_path):
    cfg = _config(tmp_path, shadow_auto_promotion_enabled=False)
    _insert_proposal_row(ledger)
    _resolved_batch(ledger, 5, pnl=50.0)
    out = sap.maybe_run_nightly(
        ledger, cfg, now=AFTER_CLOSE,
        apply_row=lambda *a: (_ for _ in ()).throw(AssertionError("must not be called")))
    assert out is None
    assert sap.auto_promotion_rows(ledger) == []
    assert sap.last_nightly_run_date(tmp_path) is None, (
        "the switch being off must not even mark the day as run")


def test_last_nightly_run_date_round_trips(tmp_path):
    assert sap.last_nightly_run_date(tmp_path) is None
    sap._mark_nightly_run(tmp_path, MONDAY)
    assert sap.last_nightly_run_date(tmp_path) == MONDAY


def test_an_unreadable_state_file_fails_open_not_closed(tmp_path):
    path = tmp_path / sap.NIGHTLY_STATE_FILENAME
    path.write_text("not valid json")
    assert sap.last_nightly_run_date(tmp_path) is None


# ---------------------------------------------------------------- the app.py wiring (thin)


def test_the_application_hook_does_nothing_with_no_closure_wired(tmp_path):
    """`Application.apply_shadow_auto_promotion_row` is `None` for a hand-built
    `Application` -- the same 'no callback, no action' discipline
    `Engine.refresh_promoted_strategies` already has. This must never raise."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.apply_shadow_auto_promotion_row = None
        app._run_shadow_auto_promotion(AFTER_CLOSE)      # must not raise
    finally:
        app.close()


def test_the_application_hook_is_wired_by_build(tmp_path):
    """`build()` always constructs the closure, even with Postgres unconfigured -- the write
    itself then fails cleanly inside `apply_tuned_row` (`_reach`), never here."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.apply_shadow_auto_promotion_row is not None
        app._run_shadow_auto_promotion(AFTER_CLOSE)      # must not raise
    finally:
        app.close()


# --------------------------------------------------------------------------- paper-only pin


def test_a_prod_profile_kept_shadow_auto_promotion_disabled_whatever_a_row_or_a_line_says():
    from tbot.config import SHADOW_AUTO_PROMOTION_PINNED, enforce_profile

    enforced = enforce_profile({"shadow_auto_promotion_enabled": True}, {"TBOT_PROFILE": "prod"})
    assert enforced["shadow_auto_promotion_enabled"] is SHADOW_AUTO_PROMOTION_PINNED[
        "shadow_auto_promotion_enabled"] is False


def test_paper_keeps_the_switch_on_by_default():
    from tbot.config import load_config

    assert load_config({})["shadow_auto_promotion_enabled"] is True
