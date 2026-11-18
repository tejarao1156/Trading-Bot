"""`tbot.learning.long_term_proposal_resolution`: the human-approved Apply/Reject path for
`long_term`'s own parameter-tuner proposals (LLM-CONSOLE Feature 7, 14 Nov 2026).

Mirrors `tbot.shadow_learning.learning.shadow_auto_promotion`'s own write path exactly
(`apply_row` injected, never imported and called directly; the same staleness check; the
same `bump_parameter_version` call on a real apply) but is triggered by one human click on
one `(strategy, key)`, never a nightly sweep, and only ever for `long_term` -- the one
strategy `shadow_auto_promotion` itself refuses to touch.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning import long_term_proposal_resolution as ltpr
from tbot.learning import parameter_tuner as pt
from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.storage.config_sync import AppliedRow
from tbot.storage.db import connect, migrate
from tests.rule_loop_fixture import make_loop_db

BASE = dt.datetime(2026, 11, 2, 16, 10, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _propose(conn, key="long_term_stop_fraction", *, current=0.20, proposed=0.25,
            status="proposed", reason=None):
    if status == "proposed":
        proposal = pt.Proposal(strategy="long_term", key=key, current_value=current,
                               proposed_value=proposed, measured_target=0.35,
                               independent_n=24)
    else:
        proposal = pt.Insufficient(strategy="long_term", key=key, independent_n=5,
                                   reason=reason or "only 5 independent trade(s); needs 20")
    pt.record_proposal(conn, proposal, now=BASE)


def _approved(tmp_path, key="long_term_stop_fraction", *, value=0.25, current=0.20):
    """The configuration an Apply needs since LEARNING-LOOP T3.6 (17 Nov 2026): a loop
    database in `data_dir` that holds an approved, complete-run promotion for `(key, value)`.
    The seven tests that expect an apply use it; the gate's own refusals are proved in
    `tests/test_long_term_apply_gate.py`."""
    make_loop_db(tmp_path, key=key, value=value)
    return {key: current, "data_dir": str(tmp_path)}


def _ok_apply_row(key, value, note):
    return AppliedRow(True, ())


def _refusing_apply_row(key, value, note):
    return AppliedRow(False, ("Postgres did not answer, so nothing was written.",))


def _never_called(key, value, note):
    raise AssertionError("apply_row must never be called for this action")


# --------------------------------------------------------------------------- the whitelist
def test_resolve_proposal_rejects_a_key_not_whitelisted_for_long_term(ledger):
    out = ltpr.resolve_proposal(ledger, "macd_rsi_rsi_low", "apply",
                                config={}, apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "not one of" in out.reason


def test_resolve_proposal_rejects_an_unknown_action(ledger):
    with pytest.raises(ValueError, match="action must be"):
        ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "delete",
                              config={}, apply_row=_never_called, now=BASE)


# --------------------------------------------------------------------------- no live proposal
def test_resolve_proposal_refuses_with_no_proposal_on_record(ledger):
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config={"long_term_stop_fraction": 0.20},
                                apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "no live proposal" in out.reason


def test_resolve_proposal_refuses_an_insufficient_proposal(ledger):
    _propose(ledger, status="insufficient")
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config={"long_term_stop_fraction": 0.20},
                                apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "no live proposal" in out.reason


# --------------------------------------------------------------------------- staleness
def test_resolve_proposal_refuses_when_the_live_value_has_moved(ledger):
    _propose(ledger, current=0.20, proposed=0.25)
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config={"long_term_stop_fraction": 0.30},  # moved since
                                apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "has moved" in out.reason


def test_resolve_proposal_refuses_when_the_live_value_is_unreadable(ledger):
    _propose(ledger)
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config={"long_term_stop_fraction": "not-a-number"},
                                apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "not a number" in out.reason


# --------------------------------------------------------------------------- dismiss
def test_resolve_proposal_dismiss_writes_no_settings_row(ledger):
    _propose(ledger, current=0.20, proposed=0.25)
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "dismiss",
                                config={"long_term_stop_fraction": 0.20},
                                apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Resolved)
    assert out.outcome == "dismissed"
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) == "dismissed"


def test_a_dismissed_proposal_cannot_be_dismissed_or_applied_again(ledger):
    _propose(ledger, current=0.20, proposed=0.25)
    ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "dismiss",
                          config={"long_term_stop_fraction": 0.20},
                          apply_row=_never_called, now=BASE)
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config={"long_term_stop_fraction": 0.20},
                                apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "already been resolved" in out.reason


# --------------------------------------------------------------------------- apply
def test_resolve_proposal_apply_writes_through_apply_row_and_bumps_the_version(ledger, tmp_path):
    _propose(ledger, current=0.20, proposed=0.25)
    before_version, _ = tier_promotion.current_parameter_version(ledger, "long_term")
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config=_approved(tmp_path),
                                apply_row=_ok_apply_row, now=BASE)
    assert isinstance(out, ltpr.Resolved)
    assert out.outcome == "applied"
    assert out.old_value == 0.20
    assert out.new_value == 0.25
    after_version, started_at = tier_promotion.current_parameter_version(ledger, "long_term")
    assert after_version == before_version + 1
    assert started_at == BASE
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) == "applied"


def test_resolve_proposal_apply_is_refused_when_the_settings_write_is_refused(ledger, tmp_path):
    _propose(ledger, current=0.20, proposed=0.25)
    before_version, _ = tier_promotion.current_parameter_version(ledger, "long_term")
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config=_approved(tmp_path),
                                apply_row=_refusing_apply_row, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "Postgres" in out.reason
    after_version, _ = tier_promotion.current_parameter_version(ledger, "long_term")
    assert after_version == before_version, "a refused write must never bump the version"
    assert ltpr.resolution_for(ledger, "long_term", "long_term_stop_fraction", 0.25) is None


def test_an_applied_proposal_cannot_be_applied_or_dismissed_again(ledger, tmp_path):
    _propose(ledger, current=0.20, proposed=0.25)
    ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                          config=_approved(tmp_path),
                          apply_row=_ok_apply_row, now=BASE)
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "dismiss",
                                config={"long_term_stop_fraction": 0.25},
                                apply_row=_never_called, now=BASE)
    assert isinstance(out, ltpr.Refused)
    assert "already been resolved" in out.reason


def test_a_new_proposal_for_the_same_key_gets_a_fresh_resolution(ledger, tmp_path):
    """A different `proposed_value` for the same key is a different proposal: an old
    dismissal/apply must never block it."""
    _propose(ledger, current=0.20, proposed=0.25)
    ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "dismiss",
                          config={"long_term_stop_fraction": 0.20},
                          apply_row=_never_called, now=BASE)
    _propose(ledger, current=0.20, proposed=0.30)       # a later nightly run, new value
    out = ltpr.resolve_proposal(ledger, "long_term_stop_fraction", "apply",
                                config=_approved(tmp_path, value=0.30),
                                apply_row=_ok_apply_row, now=BASE)
    assert isinstance(out, ltpr.Resolved)
    assert out.outcome == "applied"
    assert out.new_value == 0.30
