"""LONG-TERM (27 Oct 2026): the entry side's pure functions (direction, picker, config)."""
import ast
import dataclasses
import datetime as dt
import pathlib

import pytest

import tbot.paper_trading.compute.long_term as long_term_module
from tbot.config import DEFAULTS, LONG_TERM_RANGES
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import (
    DIRECTION_SOURCE_CAVEAT,
    LONG_TERM,
    NO_BACKTEST_CAVEAT,
    PAPER_EXPERIMENT_LINE,
    LongTermProfile,
    contract_cost,
    long_term_budget,
    pick_contract,
    profile_from_config,
    read_direction,
)
from tests.test_risk_rules import quote


def test_the_long_term_strategy_tag_is_the_same_string_everywhere():
    from tbot.risk.rules import LONG_TERM as RULES_LONG_TERM

    assert LONG_TERM == RULES_LONG_TERM == "long_term"


# ========================================================================== direction
# SEGREGATION Group B (11 Nov 2026): `long_term` reads its OWN direction from the shared
# one-minute tape. It used to be handed the opening drive's `DriveReading.direction` every
# cycle -- a shadow strategy's belief inside the one strategy that places real paper orders
# (docs/SEGREGATION-PLAN-2026-11-11.md, "The one real violation"). These tests hold the new
# read to the same rule the drive's read applied (a move from the official open, on closed
# bars, past a threshold, inside a window), with numbers `long_term` now owns.

DAY = dt.date(2026, 11, 10)            # a full Tuesday session, 09:30-16:00 ET
PAPER = {"profile": "paper", "dry_run": True, "learning_mode": True}


def one_minute_bars(day: dt.date, closes, *, open_px: float = 400.0,
                    start: dt.time = dt.time(9, 30), interval: str = "1m") -> BarSeries:
    """One-minute bars from ``start`` ET on ``day``. Bar ``i`` opens at the previous close (the
    first at ``open_px``, so the official open is ``open_px``) and closes at ``closes[i]``."""
    t0 = dt.datetime.combine(day, start, tzinfo=ET)
    bars, prev = [], open_px
    for i, close in enumerate(closes):
        bars.append(Bar(ts=t0 + dt.timedelta(minutes=i), open=prev, high=max(prev, close),
                        low=min(prev, close), close=close, volume=1000.0))
        prev = close
    return BarSeries("TSLA", interval, bars)


def _at(h: int, m: int, s: int = 0, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(h, m, s), tzinfo=ET)


def _rising(minutes: int = 30, last: float = 401.0) -> BarSeries:
    """``minutes`` bars from 09:30, flat at the open, the newest closing at ``last``."""
    return one_minute_bars(DAY, [400.0] * (minutes - 1) + [last])


def test_long_term_calls_up_on_its_own_read_of_a_move_above_its_threshold():
    reading = read_direction(_rising(30, 401.0), now=_at(10, 0), config=PAPER,
                             venue_is_remote=None)
    assert reading.direction == "up"
    assert reading.move == pytest.approx(0.0025)


def test_long_term_calls_down_on_its_own_read_of_a_move_below_its_threshold():
    reading = read_direction(_rising(30, 399.0), now=_at(10, 0), config=PAPER,
                             venue_is_remote=None)
    assert reading.direction == "down"
    assert reading.move == pytest.approx(-0.0025)


def test_a_move_inside_the_threshold_is_no_direction():
    reading = read_direction(_rising(30, 400.4), now=_at(10, 0), config=PAPER,
                             venue_is_remote=None)
    assert reading.direction is None
    assert reading.move == pytest.approx(0.001)
    assert "threshold" in reading.why


def test_a_move_exactly_at_the_threshold_is_a_direction():
    reading = read_direction(_rising(30, 400.0 * 1.0015), now=_at(10, 0), config=PAPER,
                             venue_is_remote=None)
    assert reading.direction == "up"


def test_the_bar_still_forming_is_never_read():
    """CLAUDE.md section 5: a signal fires on a bar's close. The 09:59 bar closes at 10:00; at
    09:59:30 only the 09:58 bar has closed, and it sits inside the threshold."""
    series = _rising(30, 401.0)
    assert read_direction(series, now=_at(9, 59, 30), config=PAPER,
                          venue_is_remote=None).direction is None
    assert read_direction(series, now=_at(10, 0), config=PAPER,
                          venue_is_remote=None).direction == "up"


def test_the_move_is_measured_from_the_bar_stamped_at_the_official_open():
    """Never the earliest bar there is: a series missing its 09:30 bar has no open to measure
    from, and is no direction (unknown is not zero)."""
    series = one_minute_bars(DAY, [401.0] * 29, open_px=400.0, start=dt.time(9, 31))
    reading = read_direction(series, now=_at(10, 0), config=PAPER, venue_is_remote=None)
    assert reading.direction is None
    assert "official open" in reading.why


@pytest.mark.parametrize("now", [_at(9, 30, 45), _at(15, 30), _at(15, 45)])
def test_outside_long_terms_own_window_is_no_direction(now):
    minutes = int((now - _at(9, 30)).total_seconds() // 60)
    series = _rising(max(minutes, 1), 402.0)
    reading = read_direction(series, now=now, config=PAPER, venue_is_remote=None)
    assert reading.direction is None
    assert "window" in reading.why


def test_inside_the_window_up_to_its_last_minute():
    series = _rising(359, 402.0)                      # 09:30 .. 15:28, closed by 15:29
    assert read_direction(series, now=_at(15, 29), config=PAPER,
                          venue_is_remote=None).direction == "up"


def test_an_early_close_ends_the_window_at_the_close():
    """27 Nov 2026 closes at 13:00 (exchange calendar). The drive's paper window (to 15:30) would
    run past it; `long_term`'s own window stops at the session's close, so a bar that closed at
    13:00 is never read after the bell as though the session were still open."""
    day = dt.date(2026, 11, 27)
    series = one_minute_bars(day, [400.0] * 209 + [402.0])         # 09:30 .. 12:59
    after_bell = read_direction(series, now=_at(13, 0, 30, day=day), config=PAPER,
                                venue_is_remote=None)
    assert after_bell.direction is None
    assert "window" in after_bell.why
    # And the same series does read before the bell, so the refusal above is the close.
    before = one_minute_bars(day, [400.0] * 208 + [402.0])          # 09:30 .. 12:58
    assert read_direction(before, now=_at(12, 59, 0, day=day), config=PAPER,
                          venue_is_remote=None).direction == "up"


def test_a_stale_tape_is_no_direction():
    """The newest closed bar must be at most three bars old: a feed that stopped at 09:40 says
    nothing about 10:00."""
    series = _rising(11, 402.0)                        # 09:30 .. 09:40
    reading = read_direction(series, now=_at(10, 0), config=PAPER, venue_is_remote=None)
    assert reading.direction is None
    assert "old" in reading.why


def test_yesterdays_bars_are_never_read_as_today():
    series = one_minute_bars(dt.date(2026, 11, 9), [400.0] * 29 + [402.0])
    reading = read_direction(series, now=_at(10, 0), config=PAPER, venue_is_remote=None)
    assert reading.direction is None


def test_no_series_is_no_direction():
    reading = read_direction(None, now=_at(10, 0), config=PAPER, venue_is_remote=None)
    assert reading.direction is None
    assert reading.why


def test_an_unknown_bar_interval_is_no_direction():
    """Which bar has closed cannot be told without the width; guessing one is inventing it."""
    bar = Bar(ts=_at(9, 30), open=400.0, high=402.0, low=400.0, close=402.0, volume=1.0)
    series = BarSeries("TSLA", "", [bar])
    reading = read_direction(series, now=_at(9, 32), config=PAPER, venue_is_remote=None)
    assert reading.direction is None


def test_a_closed_market_is_no_direction():
    saturday = dt.date(2026, 11, 14)
    series = one_minute_bars(saturday, [400.0] * 29 + [402.0])
    reading = read_direction(series, now=_at(10, 0, day=saturday), config=PAPER,
                             venue_is_remote=None)
    assert reading.direction is None


def test_a_naive_clock_is_an_error_not_a_guessed_zone():
    with pytest.raises(ValueError):
        read_direction(_rising(), now=dt.datetime(2026, 11, 10, 10, 0), config=PAPER,
                       venue_is_remote=None)


def test_the_money_gate_long_term_had_through_the_drive_still_holds():
    """The drive's read refused on a prod profile, and with dry run off and no reading of where
    orders go; `long_term` inherited both through the wire. Cutting the wire must not drop them:
    the same shared gate (`tbot.compute.money_gate.real_money_refusal`) is asked directly."""
    series, now = _rising(), _at(10, 0)
    assert read_direction(series, now=now, config={**PAPER, "profile": "prod"},
                          venue_is_remote=True).direction is None
    assert read_direction(series, now=now, config={**PAPER, "dry_run": False},
                          venue_is_remote=None).direction is None
    assert read_direction(series, now=now, config={**PAPER, "dry_run": False},
                          venue_is_remote=True).direction == "up"
    # A configuration that names no profile is read as prod (unknown is not paper).
    assert read_direction(series, now=now, config={}, venue_is_remote=True).direction is None


def test_live_mode_refuses_as_the_drive_did():
    """`learning_mode` false (live mode) refused the drive's read, so `long_term` never had a
    direction there; that protection is kept, not dropped with the wire."""
    reading = read_direction(_rising(), now=_at(10, 0), config={**PAPER, "learning_mode": False},
                             venue_is_remote=None)
    assert reading.direction is None


def test_no_opening_drive_dial_can_move_long_terms_direction():
    """The point of the cut: a change made to the opening drive for its own reasons -- its
    trigger, its switch, its window, its bar-age bound, its chart gate, its re-fire rules --
    must not move what `long_term` buys."""
    series, now = _rising(30, 401.0), _at(10, 0)
    drive_dials = {
        "opening_drive_move_threshold": 0.05, "opening_drive_enabled": False,
        "opening_drive_first_entry_min": 300.0, "opening_drive_end_min": 2.0,
        "opening_drive_max_bar_age_s": 60.0, "opening_drive_max_fires_per_day": 0,
        "chart_gate_mode": "veto", "drive_refire_min_gap_min": 999.0,
        "drive_refire_min_move_change": 1.0, "drive_refire_directional": True,
    }
    base = read_direction(series, now=now, config=PAPER, venue_is_remote=None)
    moved = read_direction(series, now=now, config={**PAPER, **drive_dials},
                           venue_is_remote=None)
    assert base.direction == "up"
    assert moved == base


def test_long_terms_direction_code_reads_no_other_strategys_setting():
    """Source-level, so a future edit that reads a drive key 'just for the default' fails here:
    no string literal handed to a ``.get``/``[]`` in `tbot.paper_trading.compute.long_term` names another
    strategy's setting."""
    tree = ast.parse(pathlib.Path(long_term_module.__file__).read_text())
    foreign = ("opening_drive", "drive_", "chart_gate", "macd_rsi", "strategy_space",
               "signal_desk")
    keys = [n.args[0].value for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "get" and n.args and isinstance(n.args[0], ast.Constant)
            and isinstance(n.args[0].value, str)]
    keys += [n.slice.value for n in ast.walk(tree)
             if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant)
             and isinstance(n.slice.value, str)]
    assert keys, "the reader found no keys at all -- it cannot fail"
    assert not [k for k in keys if k.startswith(foreign)], keys


def test_the_drive_reading_hand_off_is_gone():
    """`direction_from_drive` took the opening drive's reading. It is deleted rather than left
    unused: a function shaped to receive a shadow strategy's reading invites the wire back."""
    assert not hasattr(long_term_module, "direction_from_drive")
    assert "direction_from_drive" not in long_term_module.__all__


def test_long_terms_own_direction_numbers_are_pinned():
    """Copied ONCE, on 11 Nov 2026, from the values the drive's read ran on paper that day
    (`opening_drive_move_threshold` 0.0015, `opening_drive_first_entry_min` 1,
    `opening_drive_end_min` 360, three bars of age on the one-minute tape), and owned by
    `long_term` from then on. Pinned exactly, so a silent edit is caught; deliberately NOT
    compared with the drive's live keys, which would be the coupling again."""
    assert long_term_module.DIRECTION_MOVE_THRESHOLD == 0.0015
    assert long_term_module.DIRECTION_FIRST_ENTRY_MIN == 1.0
    assert long_term_module.DIRECTION_LAST_ENTRY_MIN == 360.0
    assert long_term_module.DIRECTION_MAX_BAR_AGE_BARS == 3


def test_the_direction_reading_is_a_frozen_value():
    reading = read_direction(_rising(), now=_at(10, 0), config=PAPER, venue_is_remote=None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        reading.direction = "down"


# ============================================================================ profile
def test_profile_from_config_reads_every_default():
    prof = profile_from_config({})
    assert prof.capital_dollars == DEFAULTS["long_term_capital_dollars"]
    assert prof.max_cost_per_contract == DEFAULTS["long_term_max_cost_per_contract"]
    assert prof.min_dte == DEFAULTS["long_term_min_dte"]
    assert prof.target_dte == DEFAULTS["long_term_target_dte"]
    assert prof.max_dte == DEFAULTS["long_term_max_dte"]
    assert prof.take_profit_fraction == DEFAULTS["long_term_take_profit_fraction"]
    assert prof.stop_fraction == DEFAULTS["long_term_stop_fraction"]
    assert prof.max_hold_days == DEFAULTS["long_term_max_hold_days"]
    assert prof.max_fires_per_day == DEFAULTS["long_term_max_fires_per_day"]
    assert prof.event_flatten_lead_days == DEFAULTS["long_term_event_flatten_lead_days"]


def test_a_bad_dial_falls_back_to_the_shipped_default_not_the_bad_value():
    prof = profile_from_config({"long_term_take_profit_fraction": 999.0,
                                "long_term_stop_fraction": "nope",
                                "long_term_min_dte": float("nan")})
    assert prof.take_profit_fraction == DEFAULTS["long_term_take_profit_fraction"]
    assert prof.stop_fraction == DEFAULTS["long_term_stop_fraction"]
    assert prof.min_dte == DEFAULTS["long_term_min_dte"]


def test_a_bad_fires_cap_refuses_rather_than_loosens():
    assert profile_from_config({"long_term_max_fires_per_day": -1}).max_fires_per_day == 0
    assert profile_from_config({"long_term_max_fires_per_day": "x"}).max_fires_per_day == 0
    assert profile_from_config({"long_term_max_fires_per_day": 2.5}).max_fires_per_day == 0
    # Over the bound is held AT the bound, never loosened past it.
    assert profile_from_config({"long_term_max_fires_per_day": 999}).max_fires_per_day == 10


def test_long_term_ranges_match_the_doors(monkeypatch=None):
    from tbot.paper_trading.compute.long_term import _RANGES

    assert _RANGES == LONG_TERM_RANGES


# ============================================================================ picker
def _profile(**kw) -> LongTermProfile:
    base = dict(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
               target_dte=28, max_dte=90, take_profit_fraction=0.15, stop_fraction=0.25,
               max_hold_days=45, max_fires_per_day=2, event_flatten_lead_days=3)
    base.update(kw)
    return LongTermProfile(**base)


CFG = {"max_spread_fraction": 0.05, "min_open_interest": 200, "single_leg_delta_min": 0.08,
      "single_leg_delta_max": 0.65}
ASOF = dt.date(2026, 10, 27)


def test_pick_contract_refuses_a_contract_outside_the_dte_band_before_ranking():
    too_short = quote(occ_symbol="TSLA261103C00400000", expiry=dt.date(2026, 11, 3),
                      right="C", delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    too_long = quote(occ_symbol="TSLA270301C00400000", expiry=dt.date(2027, 3, 1),
                     right="C", delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    in_band = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24),
                    right="C", delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    picked = pick_contract([too_short, too_long, in_band], "up", asof=ASOF, config=CFG,
                           profile=_profile())
    assert picked is in_band


def test_pick_contract_refuses_the_wrong_side_before_ranking():
    call = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    put = quote(occ_symbol="TSLA261124P00400000", expiry=dt.date(2026, 11, 24), right="P",
               delta=-0.35, ask=9.00, bid=8.90, open_interest=500)
    assert pick_contract([call, put], "up", asof=ASOF, config=CFG, profile=_profile()) is call
    assert pick_contract([call, put], "down", asof=ASOF, config=CFG, profile=_profile()) is put


def test_pick_contract_refuses_a_contract_over_the_cost_cap_before_ranking():
    cheap = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                 delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    expensive = quote(occ_symbol="TSLA261124C00300000", expiry=dt.date(2026, 11, 24), right="C",
                      delta=0.33, ask=12.00, bid=11.80, open_interest=500)
    picked = pick_contract([expensive, cheap], "up", asof=ASOF, config=CFG,
                           profile=_profile(max_cost_per_contract=1000.0))
    assert picked is cheap, "a contract over the per-contract cap was ranked ahead of one under it"


def test_pick_contract_refuses_illiquid_contracts_before_ranking():
    illiquid = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                     delta=0.35, ask=9.00, bid=8.90, open_interest=50)
    liquid = quote(occ_symbol="TSLA261124C00390000", expiry=dt.date(2026, 11, 24), right="C",
                  delta=0.38, ask=9.10, bid=9.00, open_interest=500)
    picked = pick_contract([illiquid, liquid], "up", asof=ASOF, config=CFG, profile=_profile())
    assert picked is liquid


def test_pick_contract_among_survivors_prefers_the_nearest_target_dte_then_delta():
    near = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)       # ~28 DTE
    far = quote(occ_symbol="TSLA270101C00400000", expiry=dt.date(2027, 1, 1), right="C",
               delta=0.35, ask=9.00, bid=8.90, open_interest=500)        # ~66 DTE
    assert pick_contract([far, near], "up", asof=ASOF, config=CFG, profile=_profile()) is near


def test_pick_contract_returns_none_with_no_survivors():
    assert pick_contract([], "up", asof=ASOF, config=CFG, profile=_profile()) is None


def test_pick_contract_returns_none_for_an_unreadable_direction():
    call = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    assert pick_contract([call], "none", asof=ASOF, config=CFG, profile=_profile()) is None
    assert pick_contract([call], None, asof=ASOF, config=CFG, profile=_profile()) is None


def test_contract_cost_is_none_for_a_non_finite_or_non_positive_ask():
    bad = quote(occ_symbol="X", ask=float("nan"))
    assert contract_cost(bad) is None
    zero = quote(occ_symbol="X", ask=0.0)
    assert contract_cost(zero) is None


def test_long_term_budget_is_the_smaller_of_the_cap_and_what_is_affordable():
    cfg = {"long_term_max_cost_per_contract": 1000.0}
    assert long_term_budget(cfg) == 1000.0
    assert long_term_budget(cfg, affordable=500.0) == 500.0
    assert long_term_budget(cfg, affordable=5000.0) == 1000.0
    assert long_term_budget(cfg, affordable=None) == 1000.0
    assert long_term_budget(cfg, affordable=float("nan")) == 1000.0


def test_the_house_line_carries_both_caveats_verbatim():
    assert DIRECTION_SOURCE_CAVEAT in PAPER_EXPERIMENT_LINE
    assert NO_BACKTEST_CAVEAT in PAPER_EXPERIMENT_LINE
    assert "UNPROVEN" in DIRECTION_SOURCE_CAVEAT
    assert "clean null" in DIRECTION_SOURCE_CAVEAT
    assert "never validated by replay" in NO_BACKTEST_CAVEAT


def test_the_direction_caveat_no_longer_names_the_drives_read_as_the_source():
    """The dashboard and boot line say where the direction comes from. After the cut it is
    `long_term`'s own read; the caveat must not keep naming the drive's reading as the source,
    and must say the new read is a decoupling, not a better signal."""
    assert "opening drive's own short-horizon read, reused" not in DIRECTION_SOURCE_CAVEAT
    assert "own" in DIRECTION_SOURCE_CAVEAT
    assert "not a better signal" in DIRECTION_SOURCE_CAVEAT
