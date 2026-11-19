"""The long_term strategy's own handler for the parameter-CANDIDATE sandbox (TRADE-LEARNING-LOOP
Phase 4, 8 Nov 2026): a hypothetical "what if this tunable key had a different value this cycle"
test, replayed against the SAME real inputs the real cycle already computed, through
``long_term``'s own PURE entry/exit functions.

The safety boundary itself (no live-order-path import, no settings write, no OrderIntent) is
proven separately in ``tests/test_parameter_candidates_cannot_reach_the_live_desk.py``. This file
proves the handler's own behaviour: it fires on a genuine disagreement, stays silent on an
identical one, resolves honestly (including "unknown" rather than a guess), never touches real
strategy state, and the two tunable-key families never call each other's pure function.

``context["long_term_context"]`` is not wired into the live app yet (the module's own "Wiring"
note) -- every test here builds one by hand and calls the handler directly, exactly the shape
``Application._run_parameter_candidates`` would build once it is.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning import parameter_candidates as pc
from tbot.learning.parameter_tuner import MIN_TRADES_TO_PROPOSE
from tbot.learning.tier_promotion import MIN_TRADES
from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import pick_contract, profile_from_config
from tbot.paper_trading.risk.long_term_exits import LongTermExitReason
from tbot.research.strategy import Verdict
from tbot.risk.exits import ExitReason
from tbot.storage.db import connect, migrate
from tests.test_risk_rules import quote as _quote

ASOF = dt.date(2026, 10, 27)
NOW = dt.datetime(2026, 10, 27, 10, 0, tzinfo=ET)
OPENED_AT = NOW - dt.timedelta(days=5)
EXPIRY = dt.date(2026, 11, 24)

# The real, shipped config this strategy actually runs with -- no `long_term_*` override, so
# `profile_from_config` falls back to `tbot.config.DEFAULTS` for every one of them
# (target_dte=28, stop_fraction=0.20, take_profit_fraction=0.15), exactly as the live bot does
# when no settings row overrides a key.
CFG: dict = {"max_spread_fraction": 0.05, "min_open_interest": 200,
            "single_leg_delta_min": 0.08, "single_leg_delta_max": 0.65,
            # LONG-TERM-SAME-DAY (18 Nov 2026): the exit-side fixtures hold a lot for days, and a
            # config with no `long_term_same_day_only` reads the shipped default (True), which sells
            # such a lot at the first fresh bid whatever the stop and target keys say. These tests
            # are about those two keys, so they pin the rollback row.
            "long_term_same_day_only": False}


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


class _FakeSnapshot:
    """A duck-typed stand-in for `tbot.data.chain.ChainSnapshot` -- only what this handler
    actually reads (`.quotes`, `.quote_age_for`)."""

    def __init__(self, quotes, age=5.0):
        self.quotes = list(quotes)
        self._age = age

    def quote_age_for(self, *quotes, **kw):
        return self._age


def _row(key, proposed_value):
    return {"key": key, "proposed_value": proposed_value}


def _ctx(**kw):
    return {"long_term_context": pc.LongTermCandidateContext(**kw)}


def _call(conn, key, proposed_value, **kw):
    now = kw["now"]
    pc._long_term_candidate_handler(conn, CFG, now, _row(key, proposed_value), _ctx(**kw))


def _rows(conn, *, key=None, status=None):
    sql = "SELECT * FROM strategy_parameter_candidate WHERE strategy = 'long_term'"
    params: list = []
    if key is not None:
        sql += " AND key = ?"
        params.append(key)
    if status is not None:
        sql += " AND status = ?"
        params.append(status)
    return conn.execute(sql, params).fetchall()


def _table_counts(conn):
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}


def _real_profile():
    return profile_from_config(CFG)


# =========================================================================== entry-side fires

def _near_far_quotes():
    near = _quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                 delta=0.35, ask=9.00, bid=8.90, open_interest=500)       # 28 DTE
    far = _quote(occ_symbol="TSLA270101C00400000", expiry=dt.date(2027, 1, 1), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)        # 66 DTE
    return near, far


def test_entry_candidate_fires_when_a_different_target_dte_picks_a_different_contract(conn):
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    assert real_pick is near, "the fixture's own premise: the REAL config picks `near`"

    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)

    rows = _rows(conn, key="long_term_target_dte")
    assert len(rows) == 1
    row = rows[0]
    assert row["occ_symbol"] == far.occ_symbol
    assert row["direction"] == "up"
    assert row["entry_price"] == far.ask
    assert row["quantity"] == 1
    assert row["status"] == "open"
    assert row["proposed_value"] == 66.0


def test_entry_candidate_does_not_fire_when_it_picks_the_same_contract(conn):
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    # 28 is the real config's own target_dte (DEFAULTS["long_term_target_dte"]) -- an identical
    # proposal picks the identical contract, so there is nothing to record.
    _call(conn, "long_term_target_dte", 28.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)
    assert _rows(conn, key="long_term_target_dte") == []


def test_entry_candidate_does_not_fire_with_no_direction_this_cycle(conn):
    near, far = _near_far_quotes()
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction=None, real_entry_occ_symbol=None)
    assert _rows(conn) == []


def test_entry_candidate_does_not_fire_with_no_snapshot_this_cycle(conn):
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=None, direction="up", real_entry_occ_symbol=None)
    assert _rows(conn) == []


def test_a_candidate_fire_is_idempotent_on_strategy_key_proposed_value_cycle_at(conn):
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    for _ in range(3):
        _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
             snapshot=_FakeSnapshot([near, far]), direction="up",
             real_entry_occ_symbol=real_pick.occ_symbol)
    rows = _rows(conn, key="long_term_target_dte")
    assert len(rows) == 1, "a resubmitted fire for the same cycle must replace, not pile up"


def test_a_resubmitted_fire_replaces_the_rows_own_content_not_just_its_count(conn):
    """A stronger idempotency check than row count alone: a resubmission for the identical
    (strategy, key, proposed_value, cycle_at) must REPLACE the row's content (``ON CONFLICT ...
    DO UPDATE``), never silently ignore the second write (``DO NOTHING`` would also keep the row
    count at 1, so count alone cannot tell the two apart)."""
    pc._long_term_record_fire(conn, key="long_term_target_dte", proposed_value=66.0,
                              cycle_at=NOW, occ_symbol="TSLA270101C00400000", direction="up",
                              entry_price=9.00, quantity=1, status="open")
    pc._long_term_record_fire(conn, key="long_term_target_dte", proposed_value=66.0,
                              cycle_at=NOW, occ_symbol="TSLA270101C00400000", direction="up",
                              entry_price=1234.56, quantity=1, status="resolved",
                              resolution="WIN", pnl_dollars=99.0,
                              resolved_at=NOW + dt.timedelta(hours=1))
    rows = _rows(conn, key="long_term_target_dte")
    assert len(rows) == 1
    assert rows[0]["entry_price"] == 1234.56
    assert rows[0]["status"] == "resolved"
    assert rows[0]["resolution"] == "WIN"
    assert rows[0]["pnl_dollars"] == 99.0


# ======================================================================= entry-side resolution

CFG_DEFAULT = {k: v for k, v in CFG.items() if k != "long_term_same_day_only"}
"""The paper configuration the live bot runs: no ``long_term_same_day_only`` key, so the reader's
shipped default (True) applies. (``CFG`` above pins the rollback row for the tests that hold a lot
for days.)"""


def test_a_hypothetical_lot_was_carried_overnight_while_the_live_rule_sells_it_the_same_day(conn):
    """Review fix 2 (18 Nov 2026): ``decide`` was called with no flatten window here, so a
    hypothetical lot bought at 10:00 was carried past 15:40 (and sold the next morning) while the
    live rule sells it the same day -- the candidate test compared against a rule the bot no longer
    runs. With the window the live engine hands ``decide`` (20 minutes, from ``Engine.
    flatten_window_min``) the lot resolves at 15:45 the SAME day; without it (a hand-built
    context) it stays open, which is what the old call did."""
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG_DEFAULT,
                              profile=profile_from_config(CFG_DEFAULT))
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG_DEFAULT,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)
    assert _rows(conn, key="long_term_target_dte", status="open"), "the fixture's own premise"

    # 15:45 the same day: the bid is +3.3% of the $9.00 paid, inside the target and stop band, so
    # only the same-day rung can sell it.
    in_band = _quote(occ_symbol=far.occ_symbol, expiry=far.expiry, right="C", delta=0.33,
                     ask=9.40, bid=9.30, open_interest=500)
    late = dt.datetime(2026, 10, 27, 15, 45, tzinfo=ET)
    _call(conn, "long_term_target_dte", 66.0, now=late, asof=ASOF, config=CFG_DEFAULT,
         snapshot=_FakeSnapshot([in_band]), direction=None, real_entry_occ_symbol=None,
         close_before_end_min=None)
    assert _rows(conn, key="long_term_target_dte", status="open"), (
        "with no window known the lot is not due the same day (the earlier-day half only)")
    _call(conn, "long_term_target_dte", 66.0, now=late, asof=ASOF, config=CFG_DEFAULT,
         snapshot=_FakeSnapshot([in_band]), direction=None, real_entry_occ_symbol=None,
         close_before_end_min=20.0)
    (row,) = _rows(conn, key="long_term_target_dte")
    assert row["status"] == "resolved" and row["resolution"] == "WIN", dict(row)
    assert row["pnl_dollars"] == pytest.approx((9.30 - 9.00) * 100.0)
    # ...and the same lot at 15:39 (a minute short of the window) is still open
    conn.execute("DELETE FROM strategy_parameter_candidate")
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG_DEFAULT,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)
    _call(conn, "long_term_target_dte", 66.0, now=dt.datetime(2026, 10, 27, 15, 39, tzinfo=ET),
         asof=ASOF, config=CFG_DEFAULT, snapshot=_FakeSnapshot([in_band]), direction=None,
         real_entry_occ_symbol=None, close_before_end_min=20.0)
    assert _rows(conn, key="long_term_target_dte", status="open")

def test_an_open_entry_candidate_resolves_win_against_a_later_cycles_real_bid(conn):
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)
    assert _rows(conn, key="long_term_target_dte", status="open")

    # A later cycle: `far`'s bid has risen to +15% of the $9.00 paid (the real, shipped
    # take_profit_fraction) -- a TARGET sale, priced off the real `long_term_exits.decide`.
    far_later = _quote(occ_symbol=far.occ_symbol, expiry=far.expiry, right="C", delta=0.33,
                       ask=10.60, bid=10.50, open_interest=500)
    later = NOW + dt.timedelta(days=3)
    _call(conn, "long_term_target_dte", 66.0, now=later, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([far_later]), direction=None, real_entry_occ_symbol=None)

    rows = _rows(conn, key="long_term_target_dte")
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "resolved"
    assert row["resolution"] == "WIN"
    assert row["pnl_dollars"] == pytest.approx((10.50 - 9.00) * 100.0)
    assert row["resolved_at"] is not None


def test_an_open_entry_candidate_stays_open_when_the_contract_has_no_quote_this_cycle(conn):
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)

    # The next cycle's chain does not carry `far` at all (dropped from the book).
    later = NOW + dt.timedelta(days=1)
    _call(conn, "long_term_target_dte", 66.0, now=later, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near]), direction=None, real_entry_occ_symbol=None)

    rows = _rows(conn, key="long_term_target_dte")
    assert len(rows) == 1
    assert rows[0]["status"] == "open", "no fresh quote this cycle -- never resolved blind"


def test_an_open_entry_candidate_resolves_unknown_not_zero_when_unpriceable(conn):
    """CLAUDE.md section 2: unknown is not zero. A contract that goes one-sided/crossed (no
    readable mid) is, by `long_term_exits.decide`'s own UNPRICEABLE rule, closed out -- but with
    no fresh bid to price it on, this must record NEITHER a win nor a loss."""
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)

    crossed = _quote(occ_symbol=far.occ_symbol, expiry=far.expiry, right="C", delta=0.33,
                     ask=1.0, bid=2.0, open_interest=500)   # bid > ask: no mid
    later = NOW + dt.timedelta(days=1)
    _call(conn, "long_term_target_dte", 66.0, now=later, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([crossed]), direction=None, real_entry_occ_symbol=None)

    rows = _rows(conn, key="long_term_target_dte")
    assert len(rows) == 1
    assert rows[0]["status"] == "resolved"
    assert rows[0]["resolution"] is None
    assert rows[0]["pnl_dollars"] is None


# ======================================================================== exit-side fires

def _real_exit_decision(**overrides):
    from tbot.paper_trading.risk.long_term_exits import decide
    kwargs = dict(now=NOW, entry_price=9.00, mark=8.00, sellable=8.00, opened_at=OPENED_AT,
                 expiry=EXPIRY, config=CFG, next_event_date=None, printed_bid=8.00,
                 quote_age_s=5.0)
    kwargs.update(overrides)
    return decide(**kwargs)


def test_exit_candidate_fires_when_a_tighter_stop_would_have_sold_today(conn):
    real_decision = _real_exit_decision()
    assert real_decision.reason is ExitReason.HOLD, "fixture premise: the real lot holds"

    # 0.10 is the bound floor (`_RANGES["long_term_stop_fraction"]` is 0.10-0.50): a proposed
    # value outside the bound would be silently read back as the shipped default by
    # `profile_from_config`, which would make this fixture's premise false, not just its
    # assertion -- so the tightest stop this test may legally propose is 0.10.
    # (8.00 - 9.00) / 9.00 = -11.1%, past a 10% stop but inside the real, shipped 20% one.
    _call(conn, "long_term_stop_fraction", 0.10, now=NOW, asof=ASOF, config=CFG,
         occ_symbol="TSLA261124C00400000", entry_price=9.00, quantity=1, mark=8.00,
         sellable=8.00, opened_at=OPENED_AT, expiry=EXPIRY, printed_bid=8.00, quote_age_s=5.0,
         next_event_date=None, real_exit_reason=str(real_decision.reason))

    rows = _rows(conn, key="long_term_stop_fraction")
    assert len(rows) == 1
    row = rows[0]
    assert row["occ_symbol"] == "TSLA261124C00400000"
    assert row["status"] == "resolved"
    assert row["resolution"] == "LOSS"
    assert row["pnl_dollars"] == pytest.approx((8.00 - 9.00) * 100.0)
    assert row["direction"] is None


def test_exit_candidate_fires_at_most_once_per_held_lot(conn):
    """INTEGRATION-AUDIT-9NOV (found 9 Nov 2026): without this guard, the same held lot,
    ticked every cycle while a tighter hypothetical stop stays breached, wrote a brand new
    `resolved` row every single cycle (`cycle_at` was part of its own idempotency key) -- one
    held lot could clear the whole 30-trade Phase 4 floor in about 30 minutes, never 30 real,
    separate trades. A second cycle on the SAME lot, same key, same value must not fire
    again."""
    real_decision = _real_exit_decision()
    kwargs = dict(asof=ASOF, config=CFG, occ_symbol="TSLA261124C00400000", entry_price=9.00,
                 quantity=1, mark=8.00, sellable=8.00, opened_at=OPENED_AT, expiry=EXPIRY,
                 printed_bid=8.00, quote_age_s=5.0, next_event_date=None,
                 real_exit_reason=str(real_decision.reason))
    _call(conn, "long_term_stop_fraction", 0.10, now=NOW, **kwargs)
    assert len(_rows(conn, key="long_term_stop_fraction")) == 1

    # A later cycle, same lot still held, same hypothetical breach still true.
    later = NOW + dt.timedelta(minutes=1)
    _call(conn, "long_term_stop_fraction", 0.10, now=later, **kwargs)
    assert len(_rows(conn, key="long_term_stop_fraction")) == 1, (
        "the same held lot must not record a second independent trade for the same "
        "scenario")


def test_exit_candidate_fires_again_for_a_genuinely_different_lot(conn):
    """The guard is scoped to `occ_symbol`, not just `(key, proposed_value)`: a later,
    different lot must still get its own fresh chance to fire."""
    real_decision = _real_exit_decision()
    kwargs = dict(asof=ASOF, config=CFG, entry_price=9.00, quantity=1, mark=8.00,
                 sellable=8.00, opened_at=OPENED_AT, expiry=EXPIRY, printed_bid=8.00,
                 quote_age_s=5.0, next_event_date=None, real_exit_reason=str(real_decision.reason))
    _call(conn, "long_term_stop_fraction", 0.10, now=NOW,
         occ_symbol="TSLA261124C00400000", **kwargs)
    assert len(_rows(conn, key="long_term_stop_fraction")) == 1

    later = NOW + dt.timedelta(days=3)
    _call(conn, "long_term_stop_fraction", 0.10, now=later,
         occ_symbol="TSLA270101C00400000", **kwargs)
    rows = _rows(conn, key="long_term_stop_fraction")
    assert len(rows) == 2
    assert {r["occ_symbol"] for r in rows} == {
        "TSLA261124C00400000", "TSLA270101C00400000"}


def test_exit_candidate_does_not_fire_on_an_identical_verdict(conn):
    real_decision = _real_exit_decision()
    # 0.20 is the real, shipped stop_fraction (DEFAULTS["long_term_stop_fraction"]) -- proposing
    # the identical value must reach the identical HOLD verdict.
    _call(conn, "long_term_stop_fraction", 0.20, now=NOW, asof=ASOF, config=CFG,
         occ_symbol="TSLA261124C00400000", entry_price=9.00, quantity=1, mark=8.80,
         sellable=8.75, opened_at=OPENED_AT, expiry=EXPIRY, printed_bid=8.75, quote_age_s=5.0,
         next_event_date=None, real_exit_reason=str(real_decision.reason))
    assert _rows(conn) == []


def test_exit_candidate_does_not_fire_with_no_open_real_lot(conn):
    _call(conn, "long_term_stop_fraction", 0.02, now=NOW, asof=ASOF, config=CFG,
         occ_symbol=None, entry_price=None, real_exit_reason=None)
    assert _rows(conn) == []


def test_a_hypothetical_hold_against_a_real_sale_is_not_recorded(conn):
    """A hypothetical verdict that would ALSO hold is never independently testable (there is no
    hypothetical fill to price it on), whether or not it matches the real cycle."""
    # A looser stop than the real one: still inside the band, so this hypothetical decides HOLD
    # even though the (fabricated) real reason below claims a sale.
    _call(conn, "long_term_stop_fraction", 0.49, now=NOW, asof=ASOF, config=CFG,
         occ_symbol="TSLA261124C00400000", entry_price=9.00, quantity=1, mark=8.80,
         sellable=8.75, opened_at=OPENED_AT, expiry=EXPIRY, printed_bid=8.75, quote_age_s=5.0,
         next_event_date=None, real_exit_reason=str(LongTermExitReason.STOP))
    assert _rows(conn) == []


# ===================================================================== dispatch/safety

def _never_decision():
    """A harmless stand-in return value for a `decide`/`pick_contract` stub that should never
    actually be called -- see the two "never calls" tests below."""
    from tbot.risk.exits import ExitDecision
    return ExitDecision(ExitReason.HOLD, "patched stub; should never be called")


def test_long_term_candidate_handler_ignores_an_unknown_key(conn):
    """Not one of `long_term`'s own tunable keys at all -- the TUNABLE_KEYS gate, shared with
    every other strategy's handler, skips it silently rather than guessing a side."""
    _call(conn, "not_a_real_key", 1.0, now=NOW, asof=ASOF, config=CFG)
    assert _rows(conn) == []


def test_entry_key_never_calls_the_exit_decider(conn, monkeypatch):
    # A plain recorder, never a raiser: `_long_term_candidate_handler` wraps its own body in a
    # broad `except Exception` (CLAUDE.md section 6, "a cycle never raises"), which would
    # swallow an exception raised from inside a monkeypatched stub and hide the very failure
    # this test exists to catch. Asserting on `calls` afterwards is the reliable form.
    calls = []
    monkeypatch.setattr(pc.long_term_exits, "decide",
                        lambda **kw: calls.append(kw) or _never_decision())
    near, far = _near_far_quotes()
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up", real_entry_occ_symbol=near.occ_symbol)
    assert calls == [], "an entry-side key must never reach the exit decider"
    assert _rows(conn, key="long_term_target_dte")


def test_exit_key_never_calls_the_contract_picker(conn, monkeypatch):
    calls = []
    monkeypatch.setattr(pc, "pick_contract", lambda *a, **kw: calls.append((a, kw)) or None)
    _call(conn, "long_term_stop_fraction", 0.10, now=NOW, asof=ASOF, config=CFG,
         occ_symbol="TSLA261124C00400000", entry_price=9.00, quantity=1, mark=8.00,
         sellable=8.00, opened_at=OPENED_AT, expiry=EXPIRY, printed_bid=8.00, quote_age_s=5.0,
         next_event_date=None, real_exit_reason=str(ExitReason.HOLD))
    assert calls == [], "an exit-side key must never reach the contract picker"
    assert _rows(conn, key="long_term_stop_fraction")


def test_a_candidate_fire_never_writes_to_shadow_prediction(conn):
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    before = conn.execute("SELECT COUNT(*) FROM shadow_prediction").fetchone()[0]
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)
    after = conn.execute("SELECT COUNT(*) FROM shadow_prediction").fetchone()[0]
    assert before == after == 0
    assert _rows(conn, key="long_term_target_dte")


def test_a_candidate_fire_touches_no_table_other_than_its_own(conn):
    """The whole-schema sweep: every table this candidate write could conceivably reach, not
    just the one this file happens to think of by name."""
    near, far = _near_far_quotes()
    real_pick = pick_contract([near, far], "up", asof=ASOF, config=CFG, profile=_real_profile())
    before = _table_counts(conn)
    _call(conn, "long_term_target_dte", 66.0, now=NOW, asof=ASOF, config=CFG,
         snapshot=_FakeSnapshot([near, far]), direction="up",
         real_entry_occ_symbol=real_pick.occ_symbol)
    after = _table_counts(conn)
    changed = {t: (before[t], after[t]) for t in before if before[t] != after[t]}
    # `sqlite_sequence` is SQLite's own internal bookkeeping table for the AUTOINCREMENT column
    # on `strategy_parameter_candidate.id` -- an unavoidable side effect of THAT table gaining a
    # row, not evidence of this code reaching anywhere else.
    assert changed == {"strategy_parameter_candidate": (0, 1), "sqlite_sequence": (0, 1)}


def test_a_candidate_fire_never_mutates_the_real_held_position_object(conn):
    """The real lot the exit-side candidate is tested against is handed in as plain, read-only
    VALUES (never the live `Position` object itself) -- proven here by holding a real, frozen
    `tbot.risk.portfolio.Position` on the side and confirming it is byte-identical after the
    call (it cannot be otherwise mutated; it is frozen, slotted) and that nothing in this module
    ever even references it."""
    from tbot.risk.portfolio import Position

    real_position = Position(occ_symbol="TSLA261124C00400000", quantity=1, avg_cost=9.00,
                             opened_at=OPENED_AT)
    before = (real_position.occ_symbol, real_position.quantity, real_position.avg_cost,
             real_position.opened_at)
    _call(conn, "long_term_stop_fraction", 0.10, now=NOW, asof=ASOF, config=CFG,
         occ_symbol=real_position.occ_symbol, entry_price=real_position.avg_cost,
         quantity=real_position.quantity, mark=8.00, sellable=8.00,
         opened_at=real_position.opened_at, expiry=EXPIRY, printed_bid=8.00, quote_age_s=5.0,
         next_event_date=None, real_exit_reason=str(ExitReason.HOLD))
    after = (real_position.occ_symbol, real_position.quantity, real_position.avg_cost,
            real_position.opened_at)
    assert before == after
    assert _rows(conn, key="long_term_stop_fraction")


# ============================================================================= the verdict

def _seed_resolved_rows(conn, *, key, proposed_value, n, pnl, base):
    for i in range(n):
        cycle_at = base + dt.timedelta(hours=2 * i)
        resolved_at = cycle_at + dt.timedelta(hours=1)
        conn.execute(
            "INSERT INTO strategy_parameter_candidate (strategy, key, proposed_value, "
            "cycle_at, market_date, occ_symbol, direction, entry_price, quantity, status, "
            "resolution, pnl_dollars, resolved_at, recorded_at) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, 1, 'resolved', ?, ?, ?, ?)",
            ("long_term", key, proposed_value, cycle_at.astimezone(dt.UTC).isoformat(),
             cycle_at.astimezone(ET).date().isoformat(), f"TSLA_FAKE_{i}_{id(base)}", None,
             9.0, "WIN" if pnl > 0 else "LOSS", pnl,
             resolved_at.astimezone(dt.UTC).isoformat(), dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()


def test_candidate_verdict_floor_is_30_not_20(conn):
    assert MIN_TRADES == 30
    assert MIN_TRADES_TO_PROPOSE == 20
    base = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)
    _seed_resolved_rows(conn, key="long_term_target_dte", proposed_value=66.0, n=29,
                       pnl=10.0, base=base)
    verdict, reasons, n = pc.candidate_verdict(conn, "long_term", "long_term_target_dte", 66.0)
    assert n == 29
    assert verdict is Verdict.REVIEW
    assert "insufficient sample" in reasons[0]

    _seed_resolved_rows(conn, key="long_term_target_dte", proposed_value=66.0, n=1, pnl=10.0,
                       base=base + dt.timedelta(hours=500))
    verdict2, reasons2, n2 = pc.candidate_verdict(conn, "long_term", "long_term_target_dte",
                                                  66.0)
    assert n2 == 30
    assert verdict2 is Verdict.KEEP
    assert reasons2 == []


def test_candidate_verdict_only_grades_its_own_strategy_key_and_value(conn):
    base = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)
    _seed_resolved_rows(conn, key="long_term_target_dte", proposed_value=66.0, n=35,
                       pnl=10.0, base=base)
    # A different proposed_value for the SAME key must not borrow this evidence.
    _, _, n_other_value = pc.candidate_verdict(conn, "long_term", "long_term_target_dte", 77.0)
    assert n_other_value == 0
    # A different key must not borrow it either.
    _, _, n_other_key = pc.candidate_verdict(conn, "long_term", "long_term_stop_fraction", 66.0)
    assert n_other_key == 0


def test_candidate_verdict_eliminates_a_clear_loser_at_the_floor(conn):
    base = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)
    _seed_resolved_rows(conn, key="long_term_stop_fraction", proposed_value=0.02, n=30,
                       pnl=-25.0, base=base)
    verdict, reasons, n = pc.candidate_verdict(conn, "long_term", "long_term_stop_fraction",
                                               0.02)
    assert n == 30
    assert verdict is Verdict.ELIMINATE
    assert reasons
