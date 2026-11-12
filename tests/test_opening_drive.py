"""The Opening Drive (F23): the clock-fired lab strategy.

Every test here is named after something that either was wrong once in this
repository or would be wrong the moment someone edited the module carelessly:
a wall-clock window that breaks on a half day, an in-memory fired flag that a
restart resets, a 0DTE contract the risk engine would refuse anyway, and a lab
strategy that quietly grows to full size.
"""

import datetime as dt
import json

import pytest

from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.compute.opening_drive import (
    MIN_DTE,
    DriveReading,
    OpeningDriveLog,
    lab_budget,
    official_open_price,
    read_drive,
    select_contract,
)
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.legacy_friday import LEGACY_FRIDAY

# A normal Tuesday. 09:30-16:00 Eastern.
DAY = dt.date(2026, 9, 8)
HALF_DAY = dt.date(2026, 11, 27)        # 13:00 close, and the open is still 09:30
CLOSED = dt.date(2026, 7, 3)            # a full closure, not the half day it looks like


def _et(day: dt.date, hh: int, mm: int) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)


def _series(day: dt.date, *, open_px: float, last_px: float,
            last_at: dt.time = dt.time(9, 45),
            first_at: dt.time | None = dt.time(9, 30)) -> BarSeries:
    """Five-minute bars from the official open to ``last_at``.

    Only the first and last bars carry meaning for this strategy, so the ones in
    between are filled at the opening price: the drive reads the official open
    and the newest print, never the path between them.
    """
    bars: list[Bar] = []
    if first_at is not None:
        bars.append(Bar(ts=_et(day, first_at.hour, first_at.minute),
                        open=open_px, high=open_px, low=open_px,
                        close=open_px, volume=1_000_000))
    t = _et(day, 9, 35)
    while t.time() < last_at:
        bars.append(Bar(ts=t, open=open_px, high=open_px, low=open_px,
                        close=open_px, volume=500_000))
        t += dt.timedelta(minutes=5)
    bars.append(Bar(ts=_et(day, last_at.hour, last_at.minute),
                    open=open_px, high=max(open_px, last_px),
                    low=min(open_px, last_px), close=last_px, volume=500_000))
    return BarSeries("TSLA", "5m", bars)


@pytest.fixture()
def config():
    """Defaults, pinned to the PROD drive window and one fire.

    Most tests here were written when the drive was a 12-minute once-a-session
    strategy, and they are about that mechanism -- the boundary, the log, the
    restart. Paper widened to 13:30 with up to 3 entries on 2026-09-16, which
    would have turned every boundary assertion into a test of nothing. The
    numbers are stated rather than inherited; `paper_config` is the other half.
    """
    return load_config({}) | LEGACY_FRIDAY | {"opening_drive_max_fires_per_day": 1,
                              "opening_drive_end_min": 28.0,
                              # Pinned to the half-size geometry these tests
                              # were measured on, ON PURPOSE (2026-10-01). The
                              # shipped share became 1.0 (the whole of R2's
                              # cap), and these fixtures price their quotes
                              # off `lab_budget` while holding theta absolute,
                              # so a doubled budget silently halves every
                              # contract's decay rate and the decay-ceiling
                              # tests would stop testing a fast-decaying
                              # contract. What is under test here is the
                              # mechanism, not the number; the shipped share is
                              # pinned by `test_the_shipped_share_is_the_whole_
                              # desk_cap` below and in
                              # test_the_drive_budget_followed_half_of_the_
                              # account_cap.py.
                              "opening_drive_budget_share": 0.5,
                              # Pinned to the two-hour entry decay horizon (a 65%
                              # a day ceiling) these tests were measured on, ON
                              # PURPOSE (13 Oct 2026): the shipped horizon is the
                              # ladder's one hour, a 130% ceiling, and the
                              # decay-ceiling tests below quote contracts at 97%
                              # a day against a 65% one. What ships is covered by
                              # `tests/test_entry_decay_horizon.py`.
                              **LEGACY_ENTRY_HORIZON,
                              # Pinned to the 0.30% trigger and thirty-minute gap these
                              # tests were written against, ON PURPOSE (13 Oct 2026): the
                              # boundary tests below are arithmetic at +/-0.30% (401.20 on
                              # a 400.00 open, 29 bp that does not fire). The shipped paper
                              # trigger is 0.15% and the gap one minute; what ships is
                              # covered by `tests/test_drive_trigger.py`.
                              **LEGACY_DRIVE_TRIGGER}


@pytest.fixture()
def paper_config():
    """Defaults as they actually ship on stage, fire limit included."""
    return load_config({})


@pytest.fixture()
def log(tmp_path):
    return OpeningDriveLog(path=tmp_path / "opening_drive.json")


# ------------------------------------------------------------------- the clock
def test_the_window_opens_one_minute_after_the_official_open(config, log):
    """09:31, derived from the calendar's open rather than typed in.

    Formerly ``test_the_window_opens_sixteen_minutes_after_the_official_open``
    (09:46). The operator asked for the drive to start at the open and approved
    09:31 on paper on 3 Oct 2026, so the shipped window opens one minute after
    the official open; ``tests/test_opening_drive_early_start.py`` holds the
    rest of that change. The 09:46 start is the rollback
    (``opening_drive_first_entry_min`` = 16.0, set in the service environment or
    the settings row -- a seeded row outranks the code default) and is still
    proved below, so the old behaviour stays reachable and tested.
    """
    # One 09:30 bar whose close is +0.50% from its open: the print a cycle at
    # 09:31 sees. Five-minute shape, as this file's other tests use.
    series = _series(DAY, open_px=400.0, last_px=402.0, last_at=dt.time(9, 30),
                     first_at=None)
    assert read_drive(now=_et(DAY, 9, 30), series=series,
                      config=config, drive_log=log).fires is False
    assert read_drive(now=_et(DAY, 9, 31), series=series,
                      config=config, drive_log=log).fires is True


def test_the_rollback_restores_the_sixteen_minute_window(config, log):
    """``opening_drive_first_entry_min`` = 16.0 is 09:46 again, exactly."""
    series = _series(DAY, open_px=400.0, last_px=402.0)
    rolled = config | {"opening_drive_first_entry_min": 16.0}
    assert read_drive(now=_et(DAY, 9, 45), series=series,
                      config=rolled, drive_log=log).fires is False
    assert read_drive(now=_et(DAY, 9, 46), series=series,
                      config=rolled, drive_log=log).fires is True


def test_the_window_is_half_open_and_closes_at_nine_fifty_eight(config, log):
    series = _series(DAY, open_px=400.0, last_px=402.0, last_at=dt.time(9, 55))
    assert read_drive(now=_et(DAY, 9, 57), series=series,
                      config=config, drive_log=log).fires is True
    late = read_drive(now=_et(DAY, 9, 58), series=series, config=config, drive_log=log)
    assert late.fires is False
    assert late.in_window is False


def test_the_window_is_unmoved_by_an_early_close(config, log):
    """A 13:00 half day still opens at 09:30, so the window does not shift.

    The failure this guards is the opposite mistake to the one in ExitRules:
    there a wall-clock 15:30 was wrong because the *close* moves. Here the
    *open* does not, so a window anchored to the open must not move either --
    and anchoring it to the close, or to a fraction of the session, would.
    """
    session = session_for(HALF_DAY)
    assert session is not None and session.is_early_close
    assert session.open.astimezone(ET).time() == dt.time(9, 30)
    series = _series(HALF_DAY, open_px=400.0, last_px=402.0)
    assert read_drive(now=_et(HALF_DAY, 9, 46), series=series,
                      config=config, drive_log=log).fires is True


def test_a_full_closure_never_fires(config, log):
    """July 3 2026 is a full closure, not the half day a casual reading assumes."""
    assert session_for(CLOSED) is None
    reading = read_drive(now=_et(CLOSED, 9, 46),
                         series=_series(DAY, open_px=400.0, last_px=402.0),
                         config=config, drive_log=log)
    assert reading.fires is False
    assert "closed" in reading.why


def test_a_naive_timestamp_is_an_error(config, log):
    with pytest.raises(ValueError):
        read_drive(now=dt.datetime(2026, 9, 8, 9, 46), series=None,
                   config=config, drive_log=log)


# ------------------------------------------------------------------- the move
def test_the_move_is_measured_from_the_official_open_not_the_prior_close(config, log):
    """The overnight gap is already in the price at 09:30.

    Measuring from yesterday's close would make this a gap strategy wearing a
    breakout's name: a stock that opens 2% higher and then does nothing would
    fire every time on a move it had no part in.
    """
    series = _series(DAY, open_px=400.0, last_px=400.40)     # +0.10% from the open
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.session_open == pytest.approx(400.0)
    assert reading.move == pytest.approx(0.0010, abs=1e-9)
    assert reading.fires is False


def test_thirty_basis_points_up_buys_a_call(config, log):
    series = _series(DAY, open_px=400.0, last_px=401.20)      # +0.30%
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.fires is True
    assert reading.direction == "up"
    assert reading.move == pytest.approx(0.0030, abs=1e-9)


def test_thirty_basis_points_down_buys_a_put(config, log):
    series = _series(DAY, open_px=400.0, last_px=398.80)      # -0.30%
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.fires is True
    assert reading.direction == "down"


def test_exactly_the_threshold_fires_despite_binary_floating_point(config, log):
    """"At least 0.30%" must include 0.30%.

    (401.20 - 400.00) / 400.00 is 0.0029999999999999714 in binary floating
    point, so a bare `>=` refuses the exact boundary the rule is written to
    include -- and refuses it for a reason that has nothing to do with the
    market.
    """
    assert (401.20 - 400.00) / 400.00 < 0.0030      # the trap, stated
    series = _series(DAY, open_px=400.0, last_px=401.20)
    assert read_drive(now=_et(DAY, 9, 46), series=series,
                      config=config, drive_log=log).fires is True


def test_twenty_nine_basis_points_does_not_fire(config, log):
    series = _series(DAY, open_px=400.0, last_px=401.16)      # +0.29%
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.fires is False
    assert reading.direction == "none"


# ------------------------------------------------------------------ the data
def test_a_missing_opening_bar_is_unknown_rather_than_zero(config, log):
    """Without the 09:30 bar there is no official open, so there is no move.

    Falling back to the first bar available would silently measure from 09:35 or
    later, which on TSLA is not a rounding error: the opening half hour averages
    35.8 bp per five-minute bar against 11.4 bp at 14:00.
    """
    series = _series(DAY, open_px=400.0, last_px=404.0, first_at=None)
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.fires is False
    assert reading.move is None
    assert reading.session_open is None


def test_no_bars_at_all_is_unknown_rather_than_zero(config, log):
    reading = read_drive(now=_et(DAY, 9, 46), series=None, config=config, drive_log=log)
    assert reading.fires is False
    assert reading.move is None


def test_a_stale_last_bar_does_not_fire(config, log):
    """A move to a price the market has already left is not a move."""
    series = _series(DAY, open_px=400.0, last_px=404.0, last_at=dt.time(9, 35))
    reading = read_drive(now=_et(DAY, 9, 57), series=series, config=config, drive_log=log)
    assert reading.fires is False
    assert "old" in reading.why


def test_the_bar_age_bound_admits_the_vendor_worst_case_measured_live(config, log):
    """The bound was argued from bar lengths and the argument was wrong.

    Sampled every 20 seconds through 09:48-09:54 ET on 2026-09-08, the newest
    five-minute bar's age at the moment of fetch ran from 2.95 to 7.61 minutes:
    the feed publishes the bar still forming and rolls to the next stamp about
    2.9 minutes after that stamp. The loop's reader caches for a further 180
    seconds, so the worst age a cycle can see is 10.61 minutes -- past the
    10-minute bound this originally had, which would have refused the drive on
    ordinary cycles for a reason that had nothing to do with the market.
    """
    worst_s = (7.61 + 3.0) * 60.0
    assert config["opening_drive_max_bar_age_s"] > worst_s
    # And still under the age at which the chart itself reads as absent, so the
    # drive is never the last component trusting a dead series.
    from tbot.app import STALE_BAR_LIMIT_S

    assert config["opening_drive_max_bar_age_s"] < STALE_BAR_LIMIT_S

    # 09:46 against a bar stamped 09:35 is 11 minutes: inside the vendor's
    # measured worst case, so it must fire rather than refuse.
    series = _series(DAY, open_px=400.0, last_px=402.40, last_at=dt.time(9, 35))
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.fires is True
    assert reading.bar_age_s == pytest.approx(11 * 60.0)


def test_a_bar_stamped_after_the_decision_time_is_never_read(config, log):
    """A negative age is not maximum freshness, it is lookahead.

    Found live on 2026-09-08 rather than in review. Replaying 09:46 against a
    series fetched at 10:00, the newest bar was stamped 09:55 -- nine minutes
    into the decision's future. ``age = now - bar.ts`` was **-9 minutes**, which
    is under any freshness bound, so the guard passed it, ``max(bars)`` picked
    it in preference to the real 09:45 bar, and the drive reported +0.79% when
    the move actually available at 09:46 had been +0.33%.

    That is the same defect as a same-bar fill: the decision measured a price it
    could not yet have known.
    """
    series = _series(DAY, open_px=400.0, last_px=403.20, last_at=dt.time(9, 55))
    reading = read_drive(now=_et(DAY, 9, 46), series=series,
                         config=config, drive_log=log)
    # The 09:45 bar is the newest one that had begun, and it closed at the
    # opening price, so there is no move to fire on.
    assert reading.last == pytest.approx(400.0)
    assert reading.bar_age_s == pytest.approx(60.0)
    assert reading.bar_age_s >= 0
    assert reading.fires is False


def test_a_series_entirely_in_the_future_is_refused_not_used(config, log):
    series = _series(DAY, open_px=400.0, last_px=404.0)
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config,
                         drive_log=log)
    assert reading.fires is True                      # the ordinary case still works

    early = read_drive(now=_et(DAY, 9, 46), series=_series(
        DAY, open_px=400.0, last_px=404.0, first_at=None,
        last_at=dt.time(9, 55)), config=config, drive_log=log)
    assert early.fires is False


def test_the_reading_carries_how_fresh_the_print_was(config, log):
    """A threshold answers "fresh enough"; the operator's question is "how fresh"."""
    series = _series(DAY, open_px=400.0, last_px=402.40)
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.bar_age_s == pytest.approx(60.0)      # the 09:45 bar at 09:46


def test_yesterdays_bars_never_fire_todays_drive(config, log):
    """A cached series from the previous session is not today's opening drive."""
    stale = _series(dt.date(2026, 9, 4), open_px=400.0, last_px=404.0)
    reading = read_drive(now=_et(DAY, 9, 46), series=stale, config=config, drive_log=log)
    assert reading.fires is False


def test_the_official_open_comes_from_the_bar_stamped_at_the_open(config):
    session = session_for(DAY)
    series = _series(DAY, open_px=411.5, last_px=413.0)
    assert official_open_price(series, session) == pytest.approx(411.5)


# ------------------------------------------------------- once daily, persisted
def test_it_fires_only_once_a_day(config, log):
    series = _series(DAY, open_px=400.0, last_px=402.0)
    first = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert first.fires is True
    log.record(DAY, occ_symbol="TSLA260911C00400000", direction="up",
               move=0.005, at=_et(DAY, 9, 46))
    again = read_drive(now=_et(DAY, 9, 50), series=series, config=config, drive_log=log)
    assert again.fires is False
    assert "already" in again.why


def test_a_restart_does_not_refire_the_opening_drive(tmp_path, config):
    """The named mistake: an in-memory flag re-fires after a restart.

    This bot restarted six times in four days, so a flag that lives only in the
    process is a flag that is reset inside the twelve-minute window it guards.
    """
    path = tmp_path / "opening_drive.json"
    before = OpeningDriveLog(path=path)
    before.record(DAY, occ_symbol="TSLA260911C00400000", direction="up",
                  move=0.005, at=_et(DAY, 9, 46))

    after = OpeningDriveLog(path=path)          # a fresh process
    series = _series(DAY, open_px=400.0, last_px=402.0)
    assert after.fired_on(DAY) is True
    assert read_drive(now=_et(DAY, 9, 50), series=series,
                      config=config, drive_log=after).fires is False


def test_yesterdays_fire_does_not_block_today(tmp_path, config):
    path = tmp_path / "opening_drive.json"
    log = OpeningDriveLog(path=path)
    log.record(dt.date(2026, 9, 4), occ_symbol="TSLA260911C00400000",
               direction="up", move=0.005, at=_et(dt.date(2026, 9, 4), 9, 46))
    series = _series(DAY, open_px=400.0, last_px=402.0)
    assert read_drive(now=_et(DAY, 9, 46), series=series,
                      config=config, drive_log=OpeningDriveLog(path=path)).fires is True


def test_an_unreadable_log_blocks_rather_than_permits(tmp_path, config):
    """Unknown is not zero, and here the conservative reading is "already fired".

    A damaged file means the bot does not know whether it has an opening-drive
    position on today. Reading that as "no" is the optimistic assumption, and
    the cost of it is a duplicate entry; reading it as "yes" costs one skipped
    lab observation.
    """
    path = tmp_path / "opening_drive.json"
    path.write_text("{ this is not json")
    log = OpeningDriveLog(path=path)
    assert log.readable is False
    assert log.fired_on(DAY) is True
    series = _series(DAY, open_px=400.0, last_px=402.0)
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config, drive_log=log)
    assert reading.fires is False
    assert "unreadable" in reading.why


def test_a_missing_log_is_a_fresh_install_not_a_damaged_one(tmp_path):
    log = OpeningDriveLog(path=tmp_path / "never_written.json")
    assert log.readable is True
    assert log.fired_on(DAY) is False


def test_the_record_survives_as_readable_json(tmp_path):
    path = tmp_path / "opening_drive.json"
    log = OpeningDriveLog(path=path)
    log.record(DAY, occ_symbol="TSLA260911C00400000", direction="up",
               move=0.0042, at=_et(DAY, 9, 47))
    stored = json.loads(path.read_text())
    assert stored["2026-09-08"]["occ_symbol"] == "TSLA260911C00400000"
    assert stored["2026-09-08"]["direction"] == "up"


# ------------------------------------------------------------------- the lab
def test_it_does_not_run_outside_learning_mode(config, log):
    """It belongs in the lab, and that is enforced rather than described."""
    live = {**config, "learning_mode": False}
    series = _series(DAY, open_px=400.0, last_px=402.0)
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=live, drive_log=log)
    assert reading.fires is False
    assert "lab" in reading.why


def test_it_can_be_switched_off(config, log):
    off = {**config, "opening_drive_enabled": False}
    series = _series(DAY, open_px=400.0, last_px=402.0)
    assert read_drive(now=_et(DAY, 9, 46), series=series,
                      config=off, drive_log=log).fires is False


def test_the_lab_budget_cannot_exceed_the_desks_cap(config, paper_config):
    """Rewritten 2026-10-01 from `..._cannot_reach_full_size` (a STRICT `<`).

    The operator approved giving the drive the whole of R2's per-contract cap,
    so the invariant is now "never above it", not "always below it". What the
    old test protected against -- a drive budget the risk engine can only
    refuse -- is still held: the share is capped at 1.0 in code, so even a
    share of 3.0 in the config cannot exceed the desk's cap.
    """
    desk = min(config["capital"] * config["max_position_fraction"],
               config["max_cost_per_contract"])
    assert lab_budget(config) <= desk
    assert config["opening_drive_budget_share"] <= 1.0
    for share in (1.0, 1.5, 3.0, 1e9):
        assert lab_budget({**config, "opening_drive_budget_share": share}) <= desk
    # the shipped paper configuration has its own desk cap (FRIDAY-MODE: $1,500 a contract, so on
    # the declared $1,000 float the 40% fraction is what binds)
    paper_desk = min(paper_config["capital"] * paper_config["max_position_fraction"],
                     paper_config["max_cost_per_contract"])
    assert lab_budget(paper_config) <= paper_desk
    # and with a deposit on the book (the float in force), the desk is taken of that float
    desk_at_float = min(5520.25 * paper_config["max_position_fraction"],
                        paper_config["max_cost_per_contract"])
    for share in (1.0, 1.5, 3.0, 1e9):
        assert lab_budget({**paper_config, "opening_drive_budget_share": share},
                          5520.25) <= desk_at_float


def test_the_shipped_share_is_the_whole_desk_cap(paper_config):
    """The whole of the desk cap, never above it.

    Formerly "250 on the declared $1,000 float". FRIDAY-MODE (19 Oct 2026) moved the contract cap
    to $1,500 on paper, so on the declared $1,000 float the fraction binds ($400, 0.40 of it) and,
    once a deposit is on the book, the cap does ($1,500 at a float of $5,520.25). A prod profile
    keeps the $250 the test used to state.
    """
    assert paper_config["opening_drive_budget_share"] == 1.0
    assert lab_budget(paper_config) == pytest.approx(400.0)
    assert lab_budget(paper_config, 5520.25) == pytest.approx(1500.0)
    prod = load_config({"TBOT_PROFILE": "prod"})
    assert prod["opening_drive_budget_share"] == 1.0
    assert lab_budget(prod) == pytest.approx(250.0)
    assert lab_budget(prod, 5520.25) == pytest.approx(250.0)


# -------------------------------------------------------- contract selection
def _quote(strike: float, right: str, expiry: dt.date, *, bid: float, ask: float,
           delta: float, oi: float = 5000.0, theta: float = -0.20) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=50, ask_size=50, last=(bid + ask) / 2,
        volume=8000.0, open_interest=oi, iv=0.45, delta=delta,
        gamma=0.01, theta=theta, vega=0.20,
    )


def _at(fraction: float, config: dict, *, spread: float = 0.01) -> dict:
    """A bid and ask priced a fraction of the way to the lab's own budget.

    These quotes used to carry literal prices -- $1.00, $2.00, $3.06 a
    contract -- chosen when the lab could spend $400 on one. At the $1,000
    account `lab_budget` is $125 and every one of them was over it, so five
    tests failed outright and three more kept passing for the wrong reason:
    each asserts that nothing is selected, and nothing was, on price rather
    than on the expiry, spread or delta the test is named for.

    Priced off the budget, the book stays affordable at any account size and
    every test goes on measuring its own rule. ``spread`` is the half-width as
    a fraction of mid, so the default sits well inside the 5% liquidity gate.
    """
    mid = lab_budget(config) * fraction / 100.0
    return {"bid": round(mid * (1.0 - spread), 2),
            "ask": round(mid * (1.0 + spread), 2)}


def _snapshot(quotes: list[OptionQuote], *, spot: float = 400.0) -> ChainSnapshot:
    ts = _et(DAY, 9, 46)
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=ts, ingest_ts=ts,
                         spot=spot, quotes=quotes, publisher_stamped=True)


def _reading(direction: str = "up") -> DriveReading:
    return DriveReading(
        at=_et(DAY, 9, 46), fires=True, in_window=True, direction=direction,
        move=0.0042, session_open=400.0, last=401.68, why="fired",
    )


def test_it_never_selects_a_contract_expiring_today(config):
    """R18 refuses a 0DTE purchase, so proposing one is a candidate spent on a
    contract that can never pass -- and TSLA lists an expiry every session, so
    "nearest expiry" would be 0DTE most days and the strategy would never trade
    at all."""
    today = _quote(402.0, "C", DAY, delta=0.45, **_at(0.6, config))
    tomorrow = _quote(402.0, "C", DAY + dt.timedelta(days=1),
                      delta=0.45, **_at(0.8, config))
    chosen = select_contract(_snapshot([today, tomorrow]), _reading(),
                             asof=DAY, config=config)
    assert chosen is not None
    assert chosen.expiry != DAY
    assert (chosen.expiry - DAY).days >= MIN_DTE


def test_it_takes_the_nearest_tradeable_expiry(config):
    near = _quote(402.0, "C", DAY + dt.timedelta(days=2), delta=0.45,
                  **_at(0.6, config))
    far = _quote(402.0, "C", DAY + dt.timedelta(days=9), delta=0.45,
                 **_at(0.9, config))
    chosen = select_contract(_snapshot([near, far]), _reading(),
                             asof=DAY, config=config)
    assert chosen is not None and chosen.expiry == near.expiry


def test_it_will_not_reach_past_the_dte_cap(config):
    beyond = _quote(402.0, "C", DAY + dt.timedelta(days=config["max_dte"] + 5),
                    delta=0.45, **_at(0.7, config))
    assert select_contract(_snapshot([beyond]), _reading(),
                           asof=DAY, config=config) is None


def test_a_downward_drive_buys_a_put(config):
    call = _quote(402.0, "C", DAY + dt.timedelta(days=2), delta=0.45,
                  **_at(0.7, config))
    put = _quote(398.0, "P", DAY + dt.timedelta(days=2), delta=-0.45,
                 **_at(0.7, config))
    chosen = select_contract(_snapshot([call, put]), _reading("down"),
                             asof=DAY, config=config)
    assert chosen is not None and chosen.right == "P"


def test_affordability_is_applied_before_the_choice_not_after(config):
    """Rank only what you can buy.

    The highest-delta contract is always the most expensive, so choosing first
    and pricing afterwards puts a contract the lab cannot afford at the top of
    every selection and the strategy proposes nothing.
    """
    expiry = DAY + dt.timedelta(days=2)
    budget = lab_budget(config)
    rich = _quote(400.0, "C", expiry, delta=0.60, **_at(1.2, config))
    cheap = _quote(410.0, "C", expiry, delta=0.30, **_at(0.6, config))
    chosen = select_contract(_snapshot([rich, cheap]), _reading(),
                             asof=DAY, config=config)
    assert chosen is not None and chosen.occ_symbol == cheap.occ_symbol
    assert chosen.ask * 100.0 <= budget


def test_the_highest_delta_the_lab_can_afford_is_chosen(config):
    """A delta-0.11 contract needs TSLA to move $4.61 to gain $50, which is not
    available inside a two-hour hold."""
    expiry = DAY + dt.timedelta(days=2)
    low = _quote(430.0, "C", expiry, delta=0.12, **_at(0.5, config))
    high = _quote(404.0, "C", expiry, delta=0.48, **_at(0.9, config))
    chosen = select_contract(_snapshot([low, high]), _reading(),
                             asof=DAY, config=config)
    assert chosen is not None and chosen.occ_symbol == high.occ_symbol


def test_the_liquidity_gate_is_r3s_own_predicate(config):
    """The proposer and R3 must not be able to disagree again."""
    expiry = DAY + dt.timedelta(days=2)
    wide = _quote(404.0, "C", expiry, delta=0.48,
                  **_at(0.7, config, spread=0.15))   # 30% of mid
    assert select_contract(_snapshot([wide]), _reading(),
                           asof=DAY, config=config) is None
    thin = _quote(404.0, "C", expiry, delta=0.48, oi=10.0,
                  **_at(0.7, config))
    assert select_contract(_snapshot([thin]), _reading(),
                           asof=DAY, config=config) is None


def test_the_delta_band_is_applied(config):
    """R4 rejects anything outside it, so selecting it wastes the candidate."""
    expiry = DAY + dt.timedelta(days=2)
    deep = _quote(340.0, "C", expiry, delta=0.95, **_at(0.7, config))
    assert select_contract(_snapshot([deep]), _reading(),
                           asof=DAY, config=config) is None


def test_a_reading_that_did_not_fire_selects_nothing(config):
    quiet = DriveReading(at=_et(DAY, 9, 46), fires=False, in_window=True,
                         direction="none", move=0.0001, session_open=400.0,
                         last=400.04, why="quiet")
    expiry = DAY + dt.timedelta(days=2)
    assert select_contract(_snapshot([_quote(404.0, "C", expiry, bid=2.0,
                                            ask=2.04, delta=0.48)]),
                           quiet, asof=DAY, config=config) is None


# ------------------------------------------------------------------- wiring
#
# A component that is built, tested and never called is not a feature. These
# start at `build()` -- the process entry point -- and assert the drive reaches
# the venue, writes its day, survives a restart and is closed by the exit rules
# that were already there.

EXPIRY = dt.date(2026, 9, 11)                   # the Friday, 3 days out
WINDOW = _et(DAY, 9, 46).astimezone(dt.UTC)     # 13:46 UTC


@pytest.fixture()
def drive_chain():
    """A chain the lab can actually buy from, priced around a $400 spot.

    Deliberately constructed rather than captured, for the same reason the
    end-to-end fixture is: the 2026-09-03 capture has nothing that clears the
    gates, so a test built on it would pass by doing nothing.
    """
    return _snapshot([
        _quote(402.0, "C", EXPIRY, bid=2.00, ask=2.02, delta=0.45),
        _quote(398.0, "P", EXPIRY, bid=2.00, ask=2.02, delta=-0.45),
        _quote(410.0, "C", EXPIRY, bid=1.00, ask=1.02, delta=0.22),
    ])


def _application(tmp_path, chain, series, *, ticks=(9, 43), env=None):
    """A whole application with the network replaced, warmed up before the window.

    The capability ladder starts halted and needs consecutive healthy cycles
    before `may_open` is true, so a one-tick test would pass by never trading.
    The warm-up ticks are placed *before* 09:46 so they cannot themselves fire
    the drive.

    ``env`` overlays the two variables every test here shares, so a test about
    one configuration -- a raised acting threshold, say -- can set that one
    thing without restating the rest.
    """
    from tbot.app import build

    # ONE fire a day in a TWELVE-MINUTE window unless a test says otherwise,
    # stated rather than inherited. These end-to-end tests are about the cap
    # mechanism -- a restart not re-firing, a second cycle in one process not
    # re-firing -- and paper's shipping defaults became 3 fires across a
    # 09:46-13:30 window when re-entry on a genuinely new signal was allowed. A
    # test that inherits a limit which later moves stops testing what it is
    # named after, silently, which is the failure this file has already paid
    # for twice.
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false",
                 "TBOT_OPENING_DRIVE_MAX_FIRES_PER_DAY": "1",
                 "TBOT_OPENING_DRIVE_END_MIN": "28.0",
                 # LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): these end-to-end tests are
                 # about the drive reaching the venue, which needs it in the "act" tier;
                 # opening_drive_mode defaults to "shadow" now. See tests/legacy_real_tier.py.
                 "TBOT_OPENING_DRIVE_MODE": "act",
                 **(env or {})})
    app.engine.fetch_chain = lambda now: chain
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {q.occ_symbol: q.mid for q in chain.quotable()}
    app.engine.reconciled = True
    # No quote reader: the one in a built application dials stockanalysis.com
    # from inside `run_once`, and nine tests here did, on a machine with a
    # network, and passed because the failed request reads as an outage. An
    # application with no reader and one whose reader returned `None` leave
    # `dashboard.quote` in the same state.
    app.quote_reader = None
    app.dashboard.regime_reader = None
    app.dashboard.regime = None
    app.dashboard.daily_closes = []
    app.dashboard.intraday = series
    hour, minute = ticks
    for i in range(3):
        app.engine.tick(_et(DAY, hour, minute + i).astimezone(dt.UTC))
    return app


def _drive_orders(result):
    return [o for o in result.orders
            if (o.intent.meta or {}).get("strategy") == "opening_drive"]


# Several tests below start at `_opening_drive_intents` rather than at the whole
# application, because the thing under test is a gate inside that function. Two
# of them were written passing `surface=None`, and a `None` surface kills the
# path in `reprice` -- "'NoneType' object has no attribute 'iv_for'" -- one line
# after the gate they are about. They still failed with the gate reverted, so
# they were valid regressions, but they failed on a crash rather than on their
# own assertion, which is a weaker test than it reads. These two helpers give
# them the view and the surface `build_view` would have built from the same
# chain, so the only thing left that can stop an intent is the gate.

class _DriveView:
    """The slice of ``MarketView`` this path reads.

    The data-quality assessment, the volatility term structure and the recorded
    mark, and nothing else: hand-built rather than taken from ``build_view`` so
    a test can say one thing about one of them without moving the other two.
    """

    def __init__(self, score: float = 0.90, vols: dict | None = None):
        from tbot.compute.confidence import DataAccuracy

        self.accuracy = DataAccuracy(score=score, staleness_s=60.0,
                                     greek_coverage=0.9, quotable_share=0.9)
        # A real ``MarketView`` carries a reading for every expiry the chain has an at-the-money
        # quote in. FRIDAY-MODE (19 Oct 2026): an expiry with NO reading is refused by name, so
        # the stand-in's default is a FAIR reading for the chain's expiry (implied 0.42 against
        # realised 0.40, +2 points, under the band) and not an empty surface. ``vols=`` still
        # replaces it whole, including ``{}`` for a surface with nothing in it.
        self.vols = ({EXPIRY: _vol(EXPIRY, implied=0.42)} if vols is None else dict(vols))

    def mark(self, occ):
        return None


def _drive_surface(chain):
    """The surface the proposer is handed, built from this same chain.

    `build_view` builds it with `build_surface(snapshot, asof)`; so does this,
    from the same book, because a test that prices against a *different* surface
    from the one the application uses is measuring its own fixture.
    """
    from tbot.compute.repricer import build_surface

    return build_surface(chain, DAY)


def test_the_drive_reaches_the_venue_on_a_day_with_no_news(tmp_path, drive_chain):
    """The whole reason it exists, traced from the entry point.

    There is no news, no chart and no structural thesis here, so the news path
    returns before it ranks anything -- which is the ordinary day this strategy
    was built to cover. If the drive were evaluated after that return it would
    be unreachable on exactly the sessions it is for.
    """
    series = _series(DAY, open_px=400.0, last_px=402.40)     # +0.60%
    app = _application(tmp_path, drive_chain, series)
    try:
        result = app.run_once(WINDOW)
        orders = _drive_orders(result)
        assert orders, f"no drive order; cycle said {result.errors}"
        assert orders[0].intent.legs[0].quote.right == "C"
        assert orders[0].intent.legs[0].quote.expiry == EXPIRY
    finally:
        app.close()


def test_the_order_carries_provenance_the_learning_loop_can_grade(tmp_path, drive_chain):
    """Averaged into the news path, a clock-fired trade with no measured edge is
    indistinguishable from a corroborated story."""
    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series)
    try:
        result = app.run_once(WINDOW)
        orders = _drive_orders(result)
        assert orders
        meta = orders[0].intent.meta
        assert meta["carried_by"] == "opening_drive"
        assert meta["confidence"] < 0.75, "a lab path must not claim a desk score"
        assert meta["drive"]["direction"] == "up"
        assert meta["drive"]["session_open"] == pytest.approx(400.0)
    finally:
        app.close()


def test_the_fired_day_is_written_to_disk_by_the_order_hook(tmp_path, drive_chain):
    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series)
    try:
        assert _drive_orders(app.run_once(WINDOW))
        stored = json.loads((tmp_path / "opening_drive.json").read_text())
        assert DAY.isoformat() in stored
        assert stored[DAY.isoformat()]["direction"] == "up"
    finally:
        app.close()


def test_a_restarted_process_does_not_fire_the_drive_twice(tmp_path, drive_chain):
    """The named mistake, at the level that matters: a whole new process.

    Six restarts in four days against a twelve-minute window means the second
    process is the expected case, not the unlucky one.
    """
    series = _series(DAY, open_px=400.0, last_px=402.40)
    first = _application(tmp_path, drive_chain, series)
    try:
        assert _drive_orders(first.run_once(WINDOW))
    finally:
        first.close()

    second = _application(tmp_path, drive_chain, series, ticks=(9, 50))
    try:
        result = second.run_once(_et(DAY, 9, 53).astimezone(dt.UTC))
        assert not _drive_orders(result)
        assert any("already fired" in e for e in result.errors)
    finally:
        second.close()


def test_the_drive_does_not_fire_a_second_time_in_the_same_process(tmp_path, drive_chain):
    # The moving bar is at 09:45 so it is visible at both 09:46 and 09:52. A
    # 09:50 bar would be in 09:46's future and correctly ignored there, which is
    # a different reason not to fire and would let this test pass for the wrong
    # one.
    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series)
    try:
        assert _drive_orders(app.run_once(WINDOW))
        again = app.run_once(_et(DAY, 9, 52).astimezone(dt.UTC))
        assert not _drive_orders(again)
    finally:
        app.close()


def test_outside_the_window_the_drive_proposes_nothing(tmp_path, drive_chain):
    series = _series(DAY, open_px=400.0, last_px=402.40, last_at=dt.time(10, 30))
    app = _application(tmp_path, drive_chain, series, ticks=(10, 30))
    try:
        result = app.run_once(_et(DAY, 10, 35).astimezone(dt.UTC))
        assert not _drive_orders(result)
        assert not (tmp_path / "opening_drive.json").exists()
    finally:
        app.close()


def test_a_quiet_open_records_why_it_did_not_fire(tmp_path, drive_chain):
    """Inside the window the reason is written to the cycle, because a strategy
    that silently stops firing is indistinguishable from one that never had a
    reason to."""
    series = _series(DAY, open_px=400.0, last_px=400.20)      # +0.05%
    app = _application(tmp_path, drive_chain, series)
    try:
        result = app.run_once(WINDOW)
        assert not _drive_orders(result)
        assert any("opening drive" in e and "threshold" in e for e in result.errors)
    finally:
        app.close()


def test_the_drive_position_is_closed_by_the_existing_exit_rules(tmp_path, drive_chain):
    """No new exit path. The two-hour clock and the session-end flatten already
    in `should_exit` are what manage this out, and decay is the reason: 8.61% of
    premium a day against a 2.8% round-trip spread."""
    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series)
    try:
        assert _drive_orders(app.run_once(WINDOW))
        opened = len(app.engine.portfolio.open_positions)
        assert opened
        later = app.run_once(_et(DAY, 12, 30).astimezone(dt.UTC))
        assert later.exits, "a drive position held past its window must be closed"
        assert len(app.engine.portfolio.open_positions) < opened
    finally:
        app.close()


def test_the_feature_ledger_no_longer_calls_it_planned():
    """PLANNED meant "no module in src/tbot", and there is one now."""
    from tbot.web.api import FEATURES

    row = next(f for f in FEATURES if f[0] == "opening drive")
    assert row[1] != "PLANNED"


def test_a_resting_order_does_not_burn_the_day():
    """The once-a-day slot is about positions, not submissions.

    The simulator returns ACCEPTED for an order whose limit did not reach the
    market -- nine of this morning's twelve live orders rested that way.
    Recording the day on one of those retires the strategy for the session
    having taken no position at all, and the twelve-minute window is long gone
    before anyone could notice.

    The docstring already said "once the venue has actually taken the order"
    while the code accepted a resting one.
    """
    import datetime as dt
    import tempfile
    from dataclasses import dataclass, field
    from pathlib import Path
    from typing import Any

    from tbot.app import _note_opening_drive
    from tbot.shadow_learning.compute.opening_drive import STRATEGY, OpeningDriveLog

    at = dt.datetime(2026, 9, 8, 13, 50, tzinfo=dt.UTC)

    @dataclass
    class _Quote:
        occ_symbol: str = "TSLA260911C00365000"

    @dataclass
    class _Leg:
        quote: Any = field(default_factory=_Quote)

    @dataclass
    class _Intent:
        meta: dict = field(default_factory=lambda: {
            "strategy": STRATEGY,
            "drive": {"direction": "up", "move": 0.004}})
        submitted_at: Any = at
        legs: list = field(default_factory=lambda: [_Leg()])

    @dataclass
    class _Order:
        intent: Any = field(default_factory=_Intent)
        submitted_at: Any = at
        fills: list = field(default_factory=list)

    log = OpeningDriveLog(path=Path(tempfile.mkdtemp()) / "drive.json")

    _note_opening_drive(log, _Order())          # rested, never filled
    rested = log.path.read_text() if log.path.exists() else ""
    assert "TSLA260911C00365000" not in rested, "a resting order burned the day"

    _note_opening_drive(log, _Order(fills=[_Quote()]))   # actually filled
    assert log.path.exists()
    assert "TSLA260911C00365000" in log.path.read_text()


# ------------------------------------------------ the gate that means money
#
# `learning_mode` was the drive's only mode gate, and config.py records beside
# `chart_cap` exactly why that is not a gate at all: "learning mode is on
# permanently at the operator's request, so the ceiling that exists for real
# money was off at exactly the moment real money could move". A flag that is
# never false refuses nothing. These name the pair that does say whether an
# order from this desk can leave the process and reach a market.

def test_the_opening_drive_does_not_run_when_money_can_move(config, log):
    """The mistake, named: the lab strategy ran against whatever broker the desk
    held, because the only thing asked was a flag the operator never turns off.

    The NAME of this test was always right and its mechanism was not. It asked
    `venue_is_remote`, which was a proxy for "real money" -- and measured
    2026-09-16 the proxy was wrong both ways: a Webull SANDBOX is remote and is
    paper, so the only strategy that trades was barred from learning, while real
    money reached through an in-process adapter reads `remote=False` and would
    have passed. It now asks the profile, which is decided from credentials and
    cannot be renamed around. See `tests/test_drive_money_gate.py`.
    """
    prod = load_config({"TBOT_PROFILE": "prod"}) | {"dry_run": False}
    series = _series(DAY, open_px=400.0, last_px=402.40)      # +0.60%, fires
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=prod,
                         drive_log=log, venue_is_remote=True)
    assert not reading.fires
    assert "lab strategy" in reading.why

    # And the paper sandbox -- remote, but not the operator's money -- runs.
    paper = load_config({}) | {"dry_run": False}
    ok = read_drive(now=_et(DAY, 9, 46), series=series, config=paper,
                    drive_log=log, venue_is_remote=True)
    assert ok.fires, f"paper was barred: {ok.why}"


def test_an_unknown_venue_refuses_the_drive_rather_than_assuming_it_is_local(
        config, log):
    """Unknown is not zero. With orders being submitted and no reading of where
    they go, it cannot be shown that they stay inside this process."""
    config["dry_run"] = False
    series = _series(DAY, open_px=400.0, last_px=402.40)
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config,
                         drive_log=log, venue_is_remote=None)
    assert not reading.fires
    assert "no reading of where" in reading.why


def test_the_lab_still_runs_against_a_venue_that_is_this_process(config, log):
    """The other half, and it matters as much.

    A gate that also stopped the drive against the in-process simulator would
    make `OpeningDriveLog.record` unreachable in every configuration: nothing
    fills in dry run, so the once-a-day disk record would never be written by
    anything at all. A component that can never be called is not a feature.
    """
    config["dry_run"] = False
    series = _series(DAY, open_px=400.0, last_px=402.40)
    reading = read_drive(now=_et(DAY, 9, 46), series=series, config=config,
                         drive_log=log, venue_is_remote=False)
    assert reading.fires


def _drive_intents_against(tmp_path, chain, *, remote, tag):
    """One call of `_opening_drive_intents` with orders live and a venue reading.

    Everything except ``remote`` is held identical between the two calls below,
    so the only thing that can change the answer is the venue.
    """
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState, VenueStatus

    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)   # +0.60%, fires
    # `remote=None` means UNKNOWN, and unknown is the ABSENCE of a status --
    # not a status carrying None. `app.py` reads `bool(venue.remote)`, which
    # turns a None field into False and would quietly test the opposite case.
    state.venue_status = (
        None if remote is None
        else VenueStatus(venue="webull", connected=True,
                         checked_at=_et(DAY, 9, 46), remote=remote))
    config = load_config({})
    config["dry_run"] = False           # orders are being submitted
    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL,
                         market_open=True)
    intents = _opening_drive_intents(
        chain, result, config=config, state=state,
        drive_log=OpeningDriveLog(path=tmp_path / f"drive-{tag}.json"),
        surface=_drive_surface(chain), asof=DAY, view=_DriveView())
    return intents, state, result


def test_the_drive_path_reads_the_venue_off_the_state_and_not_a_constant(
        tmp_path, drive_chain):
    """The mistake this is named after is the wiring, not the gate.

    `read_drive` refuses a remote venue and the three tests above prove it -- but
    all three call `read_drive` directly with an explicit `venue_is_remote=`.
    Nothing asserted that `_opening_drive_intents` reads
    `DashboardState.venue_status` at all, so replacing the argument with a
    constant `venue_is_remote=False` left this module, `test_app.py` and
    `test_merge_gaps.py` all green while the one gate standing between a
    strategy with a measured -2% to -6% premium expectancy and a real venue was
    wired to nothing. "Tests prove a component works; they do not prove anyone
    calls it."

    Both directions are asserted, because a test of the refusal alone would pass
    just as well against a constant `True`, which retires the strategy rather
    than gating it.
    """
    # The venue reading is still wired and still consumed -- it is the backstop
    # for "orders are leaving and nobody knows where". Asserted through the
    # UNKNOWN case, which is the one the profile cannot answer: a constant
    # `venue_is_remote=False` in `_opening_drive_intents` would make this pass
    # the reading through as False and the refusal would not appear.
    intents, state, _ = _drive_intents_against(
        tmp_path, drive_chain, remote=None, tag="unknown")
    assert not intents
    assert state.opening_drive is not None and not state.opening_drive.fires
    assert "no reading of where" in state.opening_drive.why

    control, state, result = _drive_intents_against(
        tmp_path, drive_chain, remote=False, tag="local")
    assert control, f"the control proposed nothing; cycle said {result.errors}"
    assert state.opening_drive is not None and state.opening_drive.fires


# -------------------------------------------------- volatility, finally read
#
# Nothing between `select_contract` and the venue read implied volatility: the
# desk path re-weights every candidate through `apply_volatility` and the drive
# path did not, so the one strategy that has ever traded bought the front
# expiry every session with no check on what it was paying for it.

def _vol(expiry: dt.date, *, implied: float, realised: float | None = 0.40):
    from tbot.compute.volatility import VolReading

    return VolReading(expiry=expiry, dte=(expiry - DAY).days, implied=implied,
                      realised=realised, contracts=40)


def test_the_drive_never_buys_the_expiry_the_surface_calls_rich(config):
    """Measured 2026-09-04: the front contract carried a volatility premium over
    realised while every expiry from five days out was priced below it. Walking
    nearest-first with no volatility check buys that premium every session."""
    near = DAY + dt.timedelta(days=2)
    far = DAY + dt.timedelta(days=9)
    quotes = [_quote(402.0, "C", near, delta=0.45, **_at(0.6, config)),
              _quote(402.0, "C", far, delta=0.45, **_at(0.8, config))]
    vols = {near: _vol(near, implied=0.83), far: _vol(far, implied=0.42)}
    chosen = select_contract(_snapshot(quotes), _reading(), asof=DAY,
                             config=config, vols=vols)
    assert chosen is not None and chosen.expiry == far


def test_the_drive_proposes_nothing_when_every_expiry_is_rich(config):
    near = DAY + dt.timedelta(days=2)
    far = DAY + dt.timedelta(days=9)
    quotes = [_quote(402.0, "C", near, delta=0.45, **_at(0.6, config)),
              _quote(402.0, "C", far, delta=0.45, **_at(0.8, config))]
    vols = {near: _vol(near, implied=0.83), far: _vol(far, implied=0.70)}
    assert select_contract(_snapshot(quotes), _reading(), asof=DAY,
                           config=config, vols=vols) is None


def test_an_expiry_with_no_volatility_baseline_is_not_treated_as_rich(config):
    """A reading with no realised baseline is UNKNOWN richness, not rich, and
    `VolReading.buyer_factor` says so: it returns the neutral 1.0 for UNKNOWN
    because a missing baseline is not evidence against the trade.

    **Formerly also asserted that an expiry with NO reading at all was bought** (``vols={}``). That
    premise was the blind spot of FRIDAY-MODE item 6 (19 Oct 2026): an expiry nobody measured
    passed the rich-expiry skip, and past 45 days that was every expiry. It is now the opposite
    and is pinned in ``tests/test_friday_mode_blind_spot.py``
    (``test_an_expiry_with_no_volatility_reading_was_a_pass_not_a_refusal``). What stays true here
    is the narrower thing: a missing BASELINE (the daily closes) is a property of the stock's
    history, not of the expiry, and refusing it would stop the strategy at every start before the
    daily bars load."""
    near = DAY + dt.timedelta(days=2)
    quote = _quote(402.0, "C", near, delta=0.45, **_at(0.6, config))
    unknown = {near: _vol(near, implied=0.83, realised=None)}
    assert select_contract(_snapshot([quote]), _reading(), asof=DAY,
                           config=config, vols=unknown) is not None
    # and the surface that holds nothing for the expiry is refused, not bought
    assert select_contract(_snapshot([quote]), _reading(), asof=DAY,
                           config=config, vols={}) is None


def test_a_rich_front_makes_the_drive_one_sided_rather_than_buying_the_put(config):
    """The cost of the skip, pinned rather than left to be discovered live.

    Measured by replaying this repository's own 2026-09-03 capture: the whole
    affordable set is seven contracts, five of them at 1 DTE, and the only two
    puts among the seven are both in that five -- the only two contracts further
    out, at 6 and 8 DTE, are both calls. So with the front expiry marked RICH an
    `up` drive falls through to `TSLA260909C00410000` while a `down` drive finds
    nothing at all and the strategy is one-sided for the session.

    That is the safe direction and this test exists to keep it that way: it
    fails the moment someone makes the skip conditional on the side, which would
    be a loosening of what may be bought dressed as a fix for this asymmetry.
    The book below has the capture's shape -- both rights at the near expiry,
    calls only further out.
    """
    near = DAY + dt.timedelta(days=2)
    far = DAY + dt.timedelta(days=9)
    book = [_quote(402.0, "C", near, delta=0.45, **_at(0.6, config)),
            _quote(398.0, "P", near, delta=-0.45, **_at(0.6, config)),
            _quote(410.0, "C", far, delta=0.22, **_at(0.8, config))]
    vols = {near: _vol(near, implied=0.83), far: _vol(far, implied=0.42)}

    up = select_contract(_snapshot(book), _reading("up"), asof=DAY,
                         config=config, vols=vols)
    assert up is not None and up.expiry == far and up.right == "C"

    assert select_contract(_snapshot(book), _reading("down"), asof=DAY,
                           config=config, vols=vols) is None
    # And it is the skip that refuses, not the book: without the surface the
    # same down drive buys the near put.
    fallback = select_contract(_snapshot(book), _reading("down"), asof=DAY,
                               config=config)
    assert fallback is not None and fallback.expiry == near


# --------------------------------------------- the threshold that was claimed
#
# `OPENING_DRIVE_CONFIDENCE` said of itself that it "sits below the 0.75 live
# threshold so this path cannot survive a switch to live mode by accident".
# Nothing compared it to any threshold in any mode: it was written into `meta`
# and read by nobody. These two make the sentence true.

def test_the_drive_confidence_is_compared_to_the_acting_threshold(
        tmp_path, drive_chain):
    """An operator who raises the bar raises it for every path.

    `learning_act_threshold` is an operator setting bounded (0.30, 0.99), so a
    threshold above the drive's own 0.55 is one row away -- and until now the
    desk would have stopped acting below 0.60 while the clock-fired path with no
    measured edge carried on at 0.55.
    """
    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series,
                       env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60"})
    try:
        result = app.run_once(WINDOW)
        assert not _drive_orders(result)
        assert any("opening drive" in e and "0.60" in e for e in result.errors), \
            f"no reason recorded; the cycle said {result.errors}"
    finally:
        app.close()


def test_a_confidence_refusal_still_leaves_a_shadow_prediction_row(
        tmp_path, drive_chain):
    """OPENING-DRIVE-SHADOW-GAP (9 Nov 2026). `_opening_drive_intents` returns `[]` the instant
    this gate refuses -- before `select_contract` ever runs -- so without the fix below,
    nothing reaches `result.priced_candidates` and the forward shadow loop records nothing at
    all. Measured live: the real desk's `shadow_prediction` went dark for 11 days for exactly
    this reason, while still visibly evaluating every cycle. This is the regression test named
    after that mechanism: mutation-test it by reverting the `_stage_confidence_refusal` call in
    `_opening_drive_intents` and confirming this fails.
    """
    from tbot.storage.shadow import CONFIDENCE_REFUSAL_RULE, CONFIDENCE_REFUSAL_SIGNAL

    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series,
                       env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60"})
    try:
        result = app.run_once(WINDOW)
        assert not _drive_orders(result)
        assert any("0.60" in e for e in result.errors)

        rows = app.conn.execute(
            "SELECT occ_symbol, risk_allowed, refusing_rule, confidence, signal "
            "FROM shadow_prediction WHERE signal = ?", (CONFIDENCE_REFUSAL_SIGNAL,)).fetchall()
        assert rows, "the confidence refusal left no shadow_prediction row at all"
        occ, risk_allowed, refusing_rule, confidence, signal = rows[0]
        assert risk_allowed == 0
        assert refusing_rule == CONFIDENCE_REFUSAL_RULE
        assert confidence is not None and confidence < 0.60
        assert signal == CONFIDENCE_REFUSAL_SIGNAL

        feature = app.conn.execute(
            "SELECT od_move, od_session_open FROM shadow_decision_features "
            "WHERE occ_symbol = ?", (occ,)).fetchone()
        assert feature is not None, "no shadow_decision_features row for the refused candidate"
        assert feature[0] is not None, "od_move was not carried into the counterfactual record"
    finally:
        app.close()


def test_a_cleared_confidence_never_also_writes_a_refusal_row(tmp_path, drive_chain):
    """The counterfactual must never shadow a real fire: a cycle that clears the threshold
    writes the real candidate (whatever downstream refuses or allows it), never the
    confidence-refusal signal too."""
    from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL

    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series)
    try:
        app.run_once(WINDOW)
        rows = app.conn.execute(
            "SELECT count(*) FROM shadow_prediction WHERE signal = ?",
            (CONFIDENCE_REFUSAL_SIGNAL,)).fetchone()
        assert rows[0] == 0
    finally:
        app.close()


def test_the_earned_reason_reaches_result_errors_not_just_earneds_own_field(
        tmp_path, drive_chain):
    """review-REST3-11.json MAJOR.

    The commit that taught `earned_confidence` to tell "unproven" apart from
    "measurably losing" (learning-rest#4) claimed the distinction was "visible
    in the returned `Earned.reason` and in `result.errors` when it refuses" --
    traced, `_opening_drive_intents` read only `earned.confidence`, and
    `earned.reason` reached neither a log nor `record_rejection`'s "why not
    trading" panel. This is the fix: the reason travels into `result.errors`
    alongside the threshold numbers the other reader tests already check for,
    without replacing them.

    Also guards the sibling bug the same finding traced inside `earned.py`:
    `verdict.reason` already starts with "opening_drive: ...", and the
    unproven branch used to prepend the path a second time, producing
    "opening_drive: opening_drive: lower bound 48.8%...".
    """
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.learning.calibration import Calibration
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState

    # 20 of 30 (lower 48.8% against the 50% default base rate): unproven, not
    # losing, so `earned_confidence` holds the 0.55 prior -- the exact record
    # from tests/test_a_demoted_path_could_never_earn_its_way_back.py.
    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)
    state.calibration = Calibration(
        path_performance={"opening_drive": {"n": 30, "wins": 20}})

    config = load_config({}) | {"learning_act_threshold": 0.60}
    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL,
                         market_open=True)
    intents = _opening_drive_intents(
        drive_chain, result, config=config, state=state,
        drive_log=OpeningDriveLog(path=tmp_path / "reason-visible.json"),
        surface=_drive_surface(drive_chain), asof=DAY,
        view=_DriveView(0.90))

    assert not intents, "the 0.55 prior must still refuse against a 0.60 bar"
    assert any("not ruled out" in e for e in result.errors), (
        f"earned.reason (the unproven-vs-losing distinction) never reached "
        f"result.errors; got {result.errors}")
    assert not any("opening_drive: opening_drive:" in e for e in result.errors), (
        f"the path prefix doubled; got {result.errors}")


def test_the_ladder_ceiling_on_the_drive_was_only_ever_tested_at_l4(
        tmp_path, drive_chain):
    """The clamp under the capability ladder's ceiling was decoration.

    Every drive test built its cycle at `Level.L4_FULL`, whose ceiling is 1.0,
    and the one confidence assertion ran on the 0.55 prior. Replacing
    `min(earned.confidence, level.confidence_ceiling)` with `earned.confidence`
    passed the whole suite (3,890 green, measured twice by the audit's skeptics).

    The state it guards is reachable, not hypothetical: a 30-of-30 graded
    record earns 0.886 through the Wilson lower bound, above L3_REDUCED's 0.75.
    L3 is not rare either -- `test_app.py` records every ledger order of one
    live run stamped `capability_level: L3`.

    Both directions, because a ceiling that refuses a legitimate trade degrades
    the app: the same earned record at L4 still proposes, at its earned 0.886,
    and at L3 under the default threshold it still proposes, held at 0.75.
    """
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.learning.calibration import Calibration
    from tbot.learning.earned import earned_confidence
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState

    record = {"n": 30, "wins": 30}
    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)
    state.calibration = Calibration(path_performance={"opening_drive": record})

    base = load_config({})
    earned = earned_confidence(
        "opening_drive", 0.55, record,
        break_even=float(base.get("drive_break_even", 0.70))).confidence
    ceiling = Level.L3_REDUCED.confidence_ceiling
    assert earned > ceiling, (
        f"the fixture no longer earns past L3's ceiling ({earned:.3f}), so "
        f"this test would prove nothing")

    def _run(level: Level, config: dict, name: str):
        result = CycleResult(at=_et(DAY, 9, 46), level=level, market_open=True)
        intents = _opening_drive_intents(
            drive_chain, result, config=config, state=state,
            drive_log=OpeningDriveLog(path=tmp_path / f"{name}.json"),
            surface=_drive_surface(drive_chain), asof=DAY,
            view=_DriveView(0.90))
        return intents, result

    # The bar sits between the ceiling and what the record earned. At L3 the
    # drive may not believe more than 0.75, so it must not clear 0.80.
    high = base | {"learning_act_threshold": 0.80}
    intents, result = _run(Level.L3_REDUCED, high, "l3-high")
    assert not intents, (
        f"an L3 cycle acted on {intents[0].meta['confidence']:.3f}, above the "
        f"ladder's {ceiling:.2f} ceiling")
    assert any("0.75" in e and "0.80" in e for e in result.errors), \
        result.errors

    # The control: the same record and bar at L4 do act, so the refusal above
    # is the ladder and not the fixture or the threshold.
    intents, result = _run(Level.L4_FULL, high, "l4-high")
    assert intents, f"the L4 control proposed nothing; {result.errors}"
    assert intents[0].meta["confidence"] == pytest.approx(earned)

    # And under a bar the ceiling clears, L3 still trades -- held at the
    # ceiling, not refused and not recorded above it.
    intents, result = _run(Level.L3_REDUCED, base, "l3-default")
    assert intents, f"L3 under the default bar proposed nothing; {result.errors}"
    assert intents[0].meta["confidence"] == pytest.approx(ceiling)


def test_the_drive_does_not_propose_when_the_data_cannot_price_a_trade(
        tmp_path, drive_chain):
    """Every other path returns None on an untradeable data reading -- both
    `structural_reading` and `chart_only_reading` do it on their first line, and
    `score_contract` records it as a blocker. The drive built its intent
    directly, so it was the one live candidate on exactly the cycles where every
    other candidate was blocked.

    The surface is the real one built from this same chain, so that with the gate
    reverted this fails on `assert not intents` rather than on a `None` surface
    crashing `reprice` one line further down.
    """
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState

    series = _series(DAY, open_px=400.0, last_px=402.40)
    state = DashboardState()
    state.intraday = series

    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL,
                         market_open=True)
    intents = _opening_drive_intents(
        drive_chain, result, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / "drive.json"),
        surface=_drive_surface(drive_chain), asof=DAY, view=_DriveView(0.40))
    assert not intents
    assert any("data accuracy" in e for e in result.errors), result.errors

    # The same cycle with a priceable book does propose, so the refusal above is
    # the accuracy reading and not the fixture.
    ok = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL, market_open=True)
    assert _opening_drive_intents(
        drive_chain, ok, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / "drive-ok.json"),
        surface=_drive_surface(drive_chain), asof=DAY,
        view=_DriveView(0.90)), f"the control proposed nothing; {ok.errors}"


def test_the_drive_path_hands_the_surface_to_the_selector(tmp_path, drive_chain):
    """The skip is only a feature if something calls it with a real reading.

    `select_contract` learned to skip a rich expiry and `_opening_drive_intents`
    is the only caller in the system, so a test of the skip alone would prove a
    filter that nothing ever passes a term structure to. This one starts at the
    proposer's own function, hands it the view's `vols`, and requires the refusal
    to name the reason.

    The surface is the real one built from this same chain, so that with the
    wiring reverted this fails on `assert not intents` rather than on a `None`
    surface crashing `reprice` one line further down.
    """
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState

    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)
    rich = {EXPIRY: _vol(EXPIRY, implied=0.85, realised=0.40)}

    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL,
                         market_open=True)
    intents = _opening_drive_intents(
        drive_chain, result, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / "drive.json"),
        surface=_drive_surface(drive_chain), asof=DAY,
        view=_DriveView(vols=rich))
    assert not intents
    assert any("rich" in e for e in result.errors), result.errors

    # The same cycle with nothing rich on the surface does propose, so the
    # refusal above is the term structure and not the fixture.
    ok = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL, market_open=True)
    assert _opening_drive_intents(
        drive_chain, ok, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / "drive-ok.json"),
        surface=_drive_surface(drive_chain), asof=DAY,
        view=_DriveView(vols={EXPIRY: _vol(EXPIRY, implied=0.42)})
    ), f"the control proposed nothing; {ok.errors}"


def test_the_drive_bought_the_fastest_decaying_contract_on_the_board(config):
    """The one strategy that has ever placed a real order routed around the
    decay ceiling built to stop exactly this.

    ``app.py`` computes ``decay_ceiling = theta_budget * SESSION_HOURS /
    max_hold_hours`` -- 0.20 * 6.5 / 2.0 = **65% of premium a day** -- and drops
    every candidate above it before ranking. It is derived from the exit ladder
    rather than chosen: a position held the full two hours can spend at most
    2.0/6.5 of one day's decay, so a contract decaying faster than 65% a day
    has spent its whole theta budget before the clock runs out.

    ``drive_intents`` never passed through that loop. It is built at app.py:1723
    and returned at :1753, :1819 and :1959, every one of them before it, and
    ``select_contract`` ended on ``min(affordable)`` -- it takes the nearest
    expiry *on purpose* and tested no theta at all.

    Measured on the live ledger, where all nine entry decisions carry
    ``"strategy": "opening_drive"``: seven were struck at 95-97% of premium a
    day, half again over a ceiling twenty lines away. The 2026-09-15 fill that
    lost $39 carried theta -0.938 against a $0.97 premium -- **96.7% a day**.

    Replayed over this repository's own five-session tape the difference is not
    marginal: -$7.75 a trade at 1 DTE against -$0.56 at 6-8 DTE. The ceiling
    creates no edge. It stops the account bleeding out before it has collected
    the thirty observations that would show whether one exists.
    """
    # Both inside the budget, the delta band and the liquidity gate. The nearer
    # one decays at the exact rate of the losing live fill and carries the
    # higher delta, so every rule the drive had before this one prefers it.
    fast = _quote(402.0, "C", DAY + dt.timedelta(days=1), delta=0.45,
                  theta=-0.938, **_at(0.6, config))
    slow = _quote(402.0, "C", DAY + dt.timedelta(days=8), delta=0.38,
                  theta=-0.293, **_at(0.6, config))

    chosen = select_contract(_snapshot([fast, slow]), _reading(),
                             asof=DAY, config=config)

    assert chosen is not None, "the drive must still find something to buy"
    mid = (chosen.bid + chosen.ask) / 2.0
    assert chosen.expiry == slow.expiry, (
        f"the drive took {chosen.occ_symbol}, decaying at "
        f"{abs(chosen.theta) / mid:.0%} of premium a day against a 65% ceiling "
        f"the desk path already enforces")


def test_the_drive_refuses_rather_than_buying_past_the_decay_ceiling(config):
    """Nothing inside the ceiling means no trade, not the least-bad trade.

    The complement of the test above, and the one that matters on a day when
    the whole affordable board is short-dated. `select_contract` returning
    `None` is a supported answer -- the drive fires on a clock and some
    mornings there is nothing it may buy. Quietly taking the slowest of a bad
    set would be the same defect wearing a different number.
    """
    only_fast = _quote(402.0, "C", DAY + dt.timedelta(days=1), delta=0.45,
                       theta=-0.938, **_at(0.6, config))
    assert select_contract(_snapshot([only_fast]), _reading(),
                           asof=DAY, config=config) is None


def test_an_unreadable_theta_is_refused_rather_than_read_as_free(config):
    """Unknown is not zero, and zero is the permissive answer here.

    A contract publishing no theta, or a non-negative one, is charged at the
    rate the exit ladder will manage it under -- `assumed_daily_decay`, 118.8%
    a day -- which is over the ceiling, so it is refused. The desk path already
    reasons this way at app.py:1861-1864; this is the same rule on the path
    that actually places the orders.
    """
    blank = _quote(402.0, "C", DAY + dt.timedelta(days=1), delta=0.45,
                   theta=0.0, **_at(0.6, config))
    assert select_contract(_snapshot([blank]), _reading(),
                           asof=DAY, config=config) is None


# ============================ stage trades freely; prod fires once, as designed
def test_a_second_fire_in_the_window_would_be_the_same_move_not_a_new_signal():
    """The 2026-09-15 mistake, now guarded instead of merely reverted.

    Fourteen ledger refusals reading "already fired today" were read as fourteen
    lost entries and the cap was raised to 20. Their timestamps were consecutive
    one-minute cycles after a SINGLE fire -- `read_drive` re-evaluates every
    cycle and the move from the open still qualifies a minute later, because it
    IS the same move.

    The cap is now 3 on paper, so the arithmetic that made the mistake possible
    is back. What stops it is `blocked`'s two conditions. This asserts the
    behaviour that used to be wrong: four consecutive cycles, one fire.
    """
    series = _series(DAY, open_px=400.0, last_px=402.0)
    cfg = load_config({}) | {"opening_drive_max_fires_per_day": 99}
    log_ = OpeningDriveLog()

    fired = 0
    for m in (46, 47, 48, 49):
        r = read_drive(now=_et(DAY, 9, m), series=series, config=cfg,
                       drive_log=log_)
        if r.fires:
            fired += 1
            log_.record(DAY, occ_symbol="X", direction=r.direction,
                        move=r.move, at=_et(DAY, 9, m))
    assert fired == 1, (
        f"the same move fired {fired} times across four consecutive cycles; "
        f"that is one trade in {fired}x size, not {fired} observations")


def test_prod_clamps_the_drive_back_to_one_a_day():
    """The strategy as designed and measured: one contract, once a day."""
    from tbot.config import load_config

    prod = load_config({"TBOT_PROFILE": "prod"})
    assert prod["opening_drive_max_fires_per_day"] == 1
    assert prod["max_concurrent_positions"] == 1

    # Concurrency is the one that is actually clamped: stage holds two, prod
    # one. The fire limit is one on both, so there is no clamp row for it --
    # a dead clamp is what `test_every_prod_ceiling_is_a_key_where_lower_is_safer`
    # refuses.
    loosened = load_config({"TBOT_PROFILE": "prod",
                            "TBOT_MAX_CONCURRENT_POSITIONS": "5"})
    assert loosened["max_concurrent_positions"] == 1, \
        "prod was widened by an explicit override"


def test_the_fire_count_survives_a_restart(tmp_path, paper_config):
    """The original defect, which raising the limit must not reintroduce.

    An in-memory counter is reset inside the twelve-minute window it guards --
    this bot restarted six times in four days. The count, not merely the date,
    has to be on disk.
    """
    path = tmp_path / "opening_drive.json"
    before = OpeningDriveLog(path=path)
    for _ in range(2):
        before.record(DAY, occ_symbol="TSLA260911C00400000", direction="up",
                      move=0.005, at=_et(DAY, 9, 46))
    assert before.fires_on(DAY) == 2

    after = OpeningDriveLog(path=path)          # a fresh process
    assert after.fires_on(DAY) == 2, "the count did not survive the restart"

    at_limit = paper_config | {"opening_drive_max_fires_per_day": 2}
    series = _series(DAY, open_px=400.0, last_px=402.0)
    assert read_drive(now=_et(DAY, 9, 50), series=series,
                      config=at_limit, drive_log=after).fires is False


def test_a_row_written_before_the_count_existed_means_one_not_zero():
    """Absent is not zero here.

    The file is the durable record of a strategy that fired once a day by
    construction, so a row with no `fires` field describes one fire. Reading it
    as zero would hand a fresh entry to every day already spent.
    """
    log_ = OpeningDriveLog()
    log_.days[DAY.isoformat()] = {"occ_symbol": "X", "direction": "up",
                               "at": "2026-09-11T09:46:00-04:00"}
    assert log_.fires_on(DAY) == 1
    assert log_.blocked(DAY, limit=1) is not None
    assert log_.blocked(DAY, limit=2) is None


def test_an_unparseable_fire_count_is_read_as_spent():
    """A hand-edited row that will not parse must not hand out free entries."""
    log_ = OpeningDriveLog()
    log_.days[DAY.isoformat()] = {"occ_symbol": "X", "direction": "up",
                               "at": "?", "fires": "lots"}
    assert log_.fires_on(DAY) > 1_000
    assert log_.blocked(DAY, limit=20) is not None


def test_blocked_defaults_to_the_strict_reading():
    """A caller that forgets the limit gets prod's number, not stage's."""
    log_ = OpeningDriveLog()
    log_.days[DAY.isoformat()] = {"occ_symbol": "X", "direction": "up", "at": "?",
                               "fires": 1}
    assert log_.blocked(DAY) is not None


# ================ more than one entry a session, without repeating the mistake
def _log_with_fire(move, at):
    lg = OpeningDriveLog()
    lg.days[DAY.isoformat()] = {"occ_symbol": "TSLA260911C00400000",
                                "direction": "up", "move": move,
                                "at": at.isoformat(), "fires": 1}
    return lg


def test_the_same_move_a_minute_later_is_still_refused():
    """The 2026-09-15 mistake, kept refused now that the cap has been raised.

    Fourteen ledger refusals reading "already fired today" were taken for
    fourteen lost entries. Their timestamps were consecutive one-minute cycles
    after a SINGLE fire: `read_drive` re-evaluates every cycle and the move from
    the open still qualifies a minute later, because it is the same move.
    Raising the cap without this check would reinstate it exactly.
    """
    fired_at = _et(DAY, 9, 47)
    lg = _log_with_fire(0.0060, fired_at)
    why = lg.blocked(DAY, limit=3, move=0.0061, now=_et(DAY, 9, 48),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None
    assert "120m" in why or "same signal" in why


def test_a_later_but_unchanged_move_is_refused():
    """Waiting is not new information.

    The gap alone is not enough: four hours later on an unchanged reading is
    still the same reading, and letting it through would be a slow version of
    the same double-size.
    """
    lg = _log_with_fire(0.0060, _et(DAY, 9, 47))
    why = lg.blocked(DAY, limit=3, move=0.0061, now=_et(DAY, 13, 47),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None and "same signal" in why


def test_a_changed_move_after_the_hold_is_a_new_signal():
    """Both halves satisfied: the position has had its hold AND the move moved."""
    lg = _log_with_fire(0.0060, _et(DAY, 9, 47))
    assert lg.blocked(DAY, limit=3, move=0.0110, now=_et(DAY, 12, 0),
                      min_gap_min=120.0, min_move_change=0.003) is None


def test_a_reversal_is_a_new_signal_too():
    """Continuation and reversal are both new information.

    The check is on the SIZE of the change, not its sign, so a move that turns
    around qualifies -- and the drive will buy the other side.
    """
    lg = _log_with_fire(0.0060, _et(DAY, 9, 47))
    assert lg.blocked(DAY, limit=3, move=-0.0040, now=_et(DAY, 12, 0),
                      min_gap_min=120.0, min_move_change=0.003) is None


def test_the_fire_cap_still_binds_however_new_the_signal():
    """Three is the clock's answer, and a genuinely new move cannot exceed it."""
    lg = _log_with_fire(0.0060, _et(DAY, 9, 47))
    lg.days[DAY.isoformat()]["fires"] = 3
    why = lg.blocked(DAY, limit=3, move=0.0200, now=_et(DAY, 14, 0),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None and "already fired 3x" in why


def test_an_unreadable_timestamp_refuses_rather_than_permits():
    """Unknown is not the favourable value, and a hand-edited log must not hand
    out entries."""
    lg = OpeningDriveLog()
    lg.days[DAY.isoformat()] = {"occ_symbol": "X", "direction": "up",
                                "move": 0.006, "at": "not-a-time", "fires": 1}
    why = lg.blocked(DAY, limit=3, move=0.02, now=_et(DAY, 14, 0),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None and "will not parse" in why


def test_an_unknown_move_is_treated_as_the_one_already_traded():
    """If it cannot be shown to be different, it is the same."""
    lg = _log_with_fire(0.0060, _et(DAY, 9, 47))
    why = lg.blocked(DAY, limit=3, move=None, now=_et(DAY, 14, 0),
                     min_gap_min=120.0, min_move_change=0.003)
    assert why is not None and "same one" in why


def test_prod_keeps_one_entry_in_a_twelve_minute_window():
    """The strategy as designed and measured. Paper widens; prod does not."""
    from tbot.config import load_config

    prod = load_config({"TBOT_PROFILE": "prod"})
    assert prod["opening_drive_max_fires_per_day"] == 1
    assert prod["opening_drive_end_min"] == 28.0

    paper = load_config({})
    # 8 until the operator's 13 Oct 2026 "Max trades per day make it 15": the drive's own count
    # was set to the day's ceiling (15). FRIDAY-MODE (19 Oct 2026, "max 1 new trade per day")
    # took both to 1; the operator's 27 Oct 2026 decision reverted it back to 15 ("try multiple
    # different strategies at a time"); prod was, and still is, clamped to one all along.
    assert paper["opening_drive_max_fires_per_day"] == 15
    # 360.0 (15:30 ET), ten minutes inside the 15:40 flatten. It was 240 (13:30)
    # so the last entry could complete a full 2-hour hold -- the clean boundary
    # for measuring the strategy, but it left 2h10m of every session unusable.
    # Entries after 13:40 are cut short by the flatten and are observations of a
    # SHORTER hold; they are separated by realised hold length when read, not
    # excluded.
    assert paper["opening_drive_end_min"] == 360.0
    # The gap no longer has to cover a hold: five concurrent slots mean
    # positions do not queue. The move-change condition is the real guard. 30.0 until the
    # operator's 13 Oct 2026 request to remove the gap (DRIVE-TRIGGER): one minute, the floor and
    # never zero, on paper; prod keeps thirty as a FLOOR (`DRIVE_PROD_FLOORS`).
    assert paper["drive_refire_min_gap_min"] == 1.0
    assert prod["drive_refire_min_gap_min"] == 30.0, (
        "a re-fire gap cannot be a PROD_CEILING -- longer is safer and the "
        "clamp is min(); prod is protected by its 1-fire cap and by DRIVE_PROD_FLOORS")


def test_no_entry_is_opened_that_the_session_cannot_close():
    """The window must end INSIDE the flatten, not after it.

    This used to assert the stronger property -- that the last entry could
    complete a full 2-hour hold -- which put the window at 13:30 and left 2h10m
    of every session in which nothing could open. The operator asked for the
    session to be used, so that property was deliberately traded away on
    2026-09-17: entries after 13:40 are now cut short by the flatten and are
    observations of a SHORTER hold, separated by realised hold length when the
    record is read rather than excluded.

    What must NOT be traded away is this: an entry opened after the flatten
    would be a position the session has no mechanism to close, left to the
    overnight gap. The window ends ten minutes inside the flatten so that
    cannot happen.
    """
    from tbot.config import load_config
    from tbot.risk.exits import ExitRules

    c = load_config({})
    e = ExitRules()
    last_entry = 9 * 60 + 30 + c["opening_drive_end_min"]
    flatten = 16 * 60 - e.close_before_end_min

    assert last_entry < flatten, (
        f"the last entry ({last_entry/60:.2f}h) is at or after the flatten "
        f"({flatten/60:.2f}h) -- a position could be opened that nothing closes")
    assert flatten - last_entry >= 5, \
        "less than five minutes between the last entry and the flatten"

    prod = load_config({"TBOT_PROFILE": "prod"})
    prod_last = 9 * 60 + 30 + prod["opening_drive_end_min"]
    assert prod_last + e.max_hold_hours * 60 <= flatten, \
        "prod's window no longer guarantees a full hold"
