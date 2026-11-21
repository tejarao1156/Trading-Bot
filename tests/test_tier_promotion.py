"""The tier-promotion eligibility gate (`tbot.learning.tier_promotion`).

Each test is named after the rule it proves, per the redesign doc's section 6/10/11 and this
build's own brief: 5 trading days AND 30 graded shadow trades (whichever takes longer), an 80%
win rate, an average P&L of at least $0, all over graded trades since the strategy's CURRENT
parameter version started -- never a real trade, never an open or UNKNOWN-resolved one, never
one the risk rules would have refused anyway.
"""
import datetime as dt

import pytest

from tbot.compute.timeto import market_date
from tbot.learning import tier_promotion as tp
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

OCC = "TSLA260918C00380000"
EXPIRY = dt.date(2026, 9, 18)


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _fire(conn, *, cycle_at: dt.datetime, signal: str, risk_allowed: bool = True,
         occ: str = OCC) -> int:
    ok = shadow_db.record_shadow_candidate(
        conn, cycle_at=cycle_at, market_date=market_date(cycle_at), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=380.0, expiry=EXPIRY, dte=5,
        entry_price=1.40, bid=1.39, ask=1.41, mid=1.40, delta=0.12, gamma=0.01,
        theta=-0.6, vega=0.3, iv=0.45, spot=400.0, spot_source="cboe", signal=signal,
        confidence=0.6, hold_hours=2.0, risk_allowed=risk_allowed, refusing_rule=None,
        quantity=1, resolve_after=cycle_at + dt.timedelta(hours=2))
    assert ok, "record_shadow_candidate refused the row; the fixture itself is broken"
    row = conn.execute("SELECT id FROM shadow_prediction ORDER BY id DESC LIMIT 1").fetchone()
    return row[0]


def _resolve(conn, prediction_id: int, *, resolution: str, pnl_dollars: float | None,
            exit_at: dt.datetime) -> None:
    ok = shadow_db.resolve_prediction(
        conn, prediction_id, exit_at=exit_at, exit_price=None, exit_source="test",
        pnl_dollars=pnl_dollars, pnl_pct=None, resolution=resolution)
    assert ok


def _graded(conn, *, cycle_at: dt.datetime, signal: str, resolution: str,
           pnl_dollars: float | None, risk_allowed: bool = True, occ: str = OCC) -> None:
    """One fully-recorded, resolved row: fired and graded on the same cycle for simplicity --
    the gate reads `cycle_at` (fired) and `resolution`/`pnl_dollars` (graded), never the gap
    between them.
    """
    pid = _fire(conn, cycle_at=cycle_at, signal=signal, risk_allowed=risk_allowed, occ=occ)
    _resolve(conn, pid, resolution=resolution, pnl_dollars=pnl_dollars, exit_at=cycle_at)


# Five real, consecutive Eastern trading days (Thu/Fri, [Labor Day weekend], Tue/Wed/Thu).
DAYS = [
    dt.datetime(2026, 9, 3, 10, 0, tzinfo=dt.UTC),
    dt.datetime(2026, 9, 4, 10, 0, tzinfo=dt.UTC),
    dt.datetime(2026, 9, 8, 10, 0, tzinfo=dt.UTC),
    dt.datetime(2026, 9, 9, 10, 0, tzinfo=dt.UTC),
    dt.datetime(2026, 9, 10, 10, 0, tzinfo=dt.UTC),
]
NOW = DAYS[-1] + dt.timedelta(hours=4)


def _fill_days(conn, *, signal: str, wins: int, losses: int,
              days: list[dt.datetime] = DAYS, occ: str = OCC) -> None:
    """``wins`` WIN rows and ``losses`` LOSS rows, spread evenly across ``days``."""
    n = wins + losses
    outcomes = ["WIN"] * wins + ["LOSS"] * losses
    for i in range(n):
        day = days[i % len(days)]
        cycle_at = day + dt.timedelta(minutes=i)
        pnl = 25.0 if outcomes[i] == "WIN" else -10.0
        _graded(conn, cycle_at=cycle_at, signal=signal, resolution=outcomes[i], pnl_dollars=pnl,
               occ=occ)


def test_eligible_when_all_four_criteria_clear(conn):
    _fill_days(conn, signal="opening_drive", wins=30, losses=0)
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.trades == 30
    assert snap.trading_days == 5
    assert snap.win_rate == 1.0
    assert snap.avg_pnl_dollars == 25.0
    assert snap.eligible, snap.reasons
    assert snap.reasons == ()


def test_not_eligible_below_the_30_trade_floor(conn):
    _fill_days(conn, signal="opening_drive", wins=10, losses=0)
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.trades == 10
    assert not snap.eligible
    assert any("10 of 30" in r for r in snap.reasons), snap.reasons


def test_not_eligible_below_the_5_trading_day_floor(conn):
    one_day = [DAYS[0]]
    _fill_days(conn, signal="opening_drive", wins=30, losses=0, days=one_day)
    snap = tp.compute_eligibility(conn, "opening_drive", now=DAYS[0] + dt.timedelta(hours=2))
    assert snap.trades == 30, "the trade floor alone must clear; only the day floor should bind"
    assert snap.trading_days == 1
    assert not snap.eligible
    assert any("1 of 5" in r for r in snap.reasons), snap.reasons


def test_a_win_rate_below_80_percent_is_not_eligible(conn):
    _fill_days(conn, signal="opening_drive", wins=23, losses=7)   # 76.7%
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.trades == 30
    assert round(snap.win_rate, 3) == round(23 / 30, 3)
    assert not snap.eligible
    assert any("80%" in r for r in snap.reasons), snap.reasons


def test_a_win_rate_at_exactly_80_percent_is_eligible(conn):
    _fill_days(conn, signal="opening_drive", wins=24, losses=6)   # exactly 80.0%
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.win_rate == 0.80
    assert snap.eligible, snap.reasons


def test_an_80_percent_win_rate_with_a_catastrophic_loser_is_not_eligible(conn):
    """The builder's own safety floor under the win-rate rule (redesign doc section 6): one
    loser big enough to erase the gains of its winners must still refuse promotion even at an
    80% win rate.
    """
    for i in range(24):
        _graded(conn, cycle_at=DAYS[i % 5] + dt.timedelta(minutes=i), signal="opening_drive",
               resolution="WIN", pnl_dollars=1.0)
    for i in range(24, 30):
        _graded(conn, cycle_at=DAYS[i % 5] + dt.timedelta(minutes=i), signal="opening_drive",
               resolution="LOSS", pnl_dollars=-1000.0)
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.win_rate == 0.80
    assert snap.avg_pnl_dollars < 0
    assert not snap.eligible
    assert any("floor" in r for r in snap.reasons), snap.reasons


def test_a_refused_candidate_is_excluded_from_the_count_entirely(conn):
    """Finding #10: a fire the risk rules would have refused is never a graded trade, win or
    lose -- it must not count toward the 30-trade floor, and it must not count as a loss
    either.
    """
    _fill_days(conn, signal="opening_drive", wins=30, losses=0)
    # 20 more fires, all refused by the risk rules -- if these leaked in as losses, the win
    # rate would collapse; if they leaked in as extra sample, the count would overshoot 30.
    for i in range(20):
        _graded(conn, cycle_at=DAYS[i % 5] + dt.timedelta(minutes=100 + i),
               signal="opening_drive", resolution="LOSS", pnl_dollars=-5.0,
               risk_allowed=False)
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.trades == 30
    assert snap.win_rate == 1.0
    assert snap.eligible


def test_an_unresolved_row_is_excluded_not_counted_as_a_loss(conn):
    _fill_days(conn, signal="opening_drive", wins=30, losses=0)
    _fire(conn, cycle_at=DAYS[0] + dt.timedelta(minutes=200), signal="opening_drive")
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.trades == 30, "an unresolved row must not be counted at all"
    assert snap.win_rate == 1.0


def test_an_unknown_resolution_row_is_excluded_from_the_count_and_the_win_rate(conn):
    _fill_days(conn, signal="opening_drive", wins=30, losses=0)
    _graded(conn, cycle_at=DAYS[0] + dt.timedelta(minutes=300), signal="opening_drive",
           resolution="UNKNOWN", pnl_dollars=None)
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert snap.trades == 30
    assert snap.unknown == 1
    assert snap.win_rate == 1.0


def test_a_none_pnl_dollars_on_a_graded_row_is_treated_as_zero_in_the_average(conn):
    _graded(conn, cycle_at=DAYS[0], signal="opening_drive", resolution="LOSS", pnl_dollars=None)
    snap = tp.compute_eligibility(conn, "opening_drive", now=DAYS[0])
    assert snap.avg_pnl_dollars == 0.0


def test_a_parameter_version_bump_resets_the_eligibility_window(conn):
    _fill_days(conn, signal="opening_drive", wins=30, losses=0)
    before = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert before.eligible

    bump_at = NOW + dt.timedelta(minutes=1)
    version = tp.bump_parameter_version(conn, "opening_drive", now=bump_at,
                                        reason="test: tightened the entry filter")
    assert version == 2

    after = tp.compute_eligibility(conn, "opening_drive", now=bump_at + dt.timedelta(hours=1))
    assert after.parameter_version == 2
    assert after.window_started_at == bump_at
    assert after.trades == 0, "the 30 pre-bump trades must not count toward the new window"
    assert not after.eligible
    assert any("0 of 30" in r for r in after.reasons), after.reasons

    # New trades after the bump count fresh, and old ones stay excluded.
    _fill_days(conn, signal="opening_drive", wins=30, losses=0,
              days=[d + dt.timedelta(days=30) for d in DAYS])
    later = tp.compute_eligibility(conn, "opening_drive",
                                   now=NOW + dt.timedelta(days=35))
    assert later.trades == 30
    assert later.eligible


def test_current_parameter_version_with_no_bump_is_version_one_with_no_cutoff(conn):
    version, started_at = tp.current_parameter_version(conn, "opening_drive")
    assert version == 1
    assert started_at is None


def test_bump_parameter_version_refuses_a_naive_datetime(conn):
    with pytest.raises(ValueError):
        tp.bump_parameter_version(conn, "opening_drive",
                                  now=dt.datetime(2026, 9, 3, 10, 0))


def test_bump_parameter_version_refuses_an_unknown_strategy(conn):
    with pytest.raises(ValueError):
        tp.bump_parameter_version(conn, "not_a_real_strategy", now=NOW)


def test_signal_desks_five_sub_signals_are_graded_as_one_strategy(conn):
    """finding #7: mean_reversion and momentum fires both count toward the ONE 'signal_desk'
    number -- never two separate, independently-promotable ones.
    """
    for i in range(15):
        _graded(conn, cycle_at=DAYS[i % 5] + dt.timedelta(minutes=i), signal="mean_reversion",
               resolution="WIN", pnl_dollars=10.0)
    for i in range(15, 30):
        _graded(conn, cycle_at=DAYS[i % 5] + dt.timedelta(minutes=i), signal="momentum",
               resolution="WIN", pnl_dollars=10.0)
    snap = tp.compute_eligibility(conn, "signal_desk", now=NOW)
    assert snap.trades == 30
    assert snap.win_rate == 1.0
    assert snap.eligible


def test_a_different_strategys_rows_never_leak_into_this_ones_count(conn):
    _fill_days(conn, signal="opening_drive", wins=30, losses=0)
    _fill_days(conn, signal="macd_rsi", wins=5, losses=0, occ="TSLA260918P00380000")
    snap = tp.compute_eligibility(conn, "macd_rsi", now=NOW)
    assert snap.trades == 5


def test_compute_eligibility_refuses_an_unknown_strategy(conn):
    with pytest.raises(ValueError):
        tp.compute_eligibility(conn, "not_a_real_strategy", now=NOW)


def test_compute_eligibility_refuses_a_naive_now(conn):
    with pytest.raises(ValueError):
        tp.compute_eligibility(conn, "opening_drive", now=dt.datetime(2026, 9, 10, 10, 0))


def test_no_graded_fire_at_all_is_not_eligible(conn):
    snap = tp.compute_eligibility(conn, "opening_drive", now=NOW)
    assert not snap.eligible
    assert snap.trades == 0
    assert snap.window_started_at is None


# -------------------------------------------------------------- the shared tier mechanism


def test_tier_from_mode_reads_only_the_exact_word_act_as_paper():
    assert tp.tier_from_mode("act") == "paper"
    for bad in ("shadow", "ACT", " act", "", None, 1, "paper"):
        assert tp.tier_from_mode(bad) == "shadow", bad


def test_promoted_strategies_reads_all_four_mode_keys():
    cfg = {
        "opening_drive_mode": "shadow", "macd_rsi_mode": "shadow",
        "signal_desk_mode": "shadow", "long_term_mode": "act",
    }
    tiers = tp.promoted_strategies(cfg)
    assert tiers == {
        "opening_drive": "shadow", "macd_rsi": "shadow", "signal_desk": "shadow",
        "long_term": "paper",
    }


def test_strategy_group_of_recognises_every_known_tag_and_nothing_else():
    for strategy, tags in tp.STRATEGY_TAGS.items():
        for tag in tags:
            assert tp.strategy_group_of(tag) == strategy
    assert tp.strategy_group_of("not_a_real_tag") is None
    assert tp.strategy_group_of(None) is None
    assert tp.strategy_group_of("") is None


def test_a_bump_after_19_et_started_the_clock_a_day_late(conn):
    """LEARN-9: the window's first day was read off the UTC date. A parameter bump at 20:30
    Eastern on Thursday 19 Nov 2026 is 01:30 UTC on Friday 20 Nov, so the clock started on
    Friday and Thursday (a trading day, and the day the window began) was not counted."""
    bump_at = dt.datetime(2026, 11, 20, 1, 30, tzinfo=dt.UTC)     # Thu 19 Nov 20:30 ET
    assert market_date(bump_at) == dt.date(2026, 11, 19)
    tp.bump_parameter_version(conn, "opening_drive", now=bump_at, reason="test: evening bump")
    now = dt.datetime(2026, 11, 20, 17, 0, tzinfo=dt.UTC)         # Fri 20 Nov 12:00 ET
    snap = tp.compute_eligibility(conn, "opening_drive", now=now)
    assert snap.window_started_at == bump_at
    assert snap.trading_days == 2, "Thursday 19 Nov (Eastern) and Friday 20 Nov are two sessions"


def test_the_first_fire_after_19_et_started_the_clock_a_day_late(conn):
    """LEARN-9, the other branch: no bump, so the window opens at the first graded fire. A fire
    at 20:10 Eastern is the next UTC date."""
    fired = dt.datetime(2026, 11, 20, 1, 10, tzinfo=dt.UTC)       # Thu 19 Nov 20:10 ET
    _graded(conn, cycle_at=fired, signal="opening_drive", resolution="WIN", pnl_dollars=5.0)
    now = dt.datetime(2026, 11, 20, 17, 0, tzinfo=dt.UTC)         # Fri 20 Nov 12:00 ET
    snap = tp.compute_eligibility(conn, "opening_drive", now=now)
    assert snap.window_started_at == fired
    assert snap.trading_days == 2
