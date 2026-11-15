"""A permitted re-fire, driven end to end through `read_drive`.

The mistake this guards is a decorative suite, found by mutation on 2026-09-22
(BLIND-RUN-A survivor 77). `read_drive` hands the current move and the current
time to `OpeningDriveLog.blocked`, and `blocked` needs both to tell a new signal
from the one already traded. Replacing them with `move=None, now=None` at the
call site survived the full suite -- 3,890 passing -- because every test that
sent a second reading through `read_drive` expected a refusal, and the mutation
only adds refusals. The permitted path was tested on `blocked` alone.

What that mutation would have done, measured by the refuter against the shipped
paper config (8 fires a day, 30-minute refire gap, 360-minute window): the
second read an hour later on a move 1.00% further out came back
`fires=False`, "cannot tell whether this is a new move or the one already
traded". An ordinary-looking reason, one fire a day instead of up to eight, and
no test failing.

Requirement zero, both directions. The first test proves a legitimate re-fire
is let through; the other two prove the same call site still refuses what it
must -- the same move later, and a new move before the hold is over -- so the
guard cannot be "fixed" by letting everything through. Each fire is recorded
into a log on disk and re-read by a fresh `OpeningDriveLog`, because the
production log is a file that outlives restarts and the move it holds is what
the next cycle is compared against.
"""

import datetime as dt

from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.opening_drive import OpeningDriveLog, read_drive
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_drive_trigger import legacy_drive_trigger  # noqa: F401
from tests.legacy_friday import LEGACY_FRIDAY

# A normal Tuesday. 09:30-16:00 Eastern.
DAY = dt.date(2026, 9, 8)
OPEN_PX = 400.0


def _et(hh: int, mm: int) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, hh, mm, tzinfo=ET)


def _series(last_px: float, last_at: dt.time) -> BarSeries:
    """Five-minute bars from the official open, flat until the newest print.

    The drive reads only the official open and the latest print, so the bars in
    between are held at the open.
    """
    bars = [Bar(ts=_et(9, 30), open=OPEN_PX, high=OPEN_PX, low=OPEN_PX,
                close=OPEN_PX, volume=1_000_000)]
    t = _et(9, 35)
    last = _et(last_at.hour, last_at.minute)
    while t < last:
        bars.append(Bar(ts=t, open=OPEN_PX, high=OPEN_PX, low=OPEN_PX,
                        close=OPEN_PX, volume=500_000))
        t += dt.timedelta(minutes=5)
    bars.append(Bar(ts=last, open=OPEN_PX, high=max(OPEN_PX, last_px),
                    low=min(OPEN_PX, last_px), close=last_px, volume=500_000))
    return BarSeries("TSLA", "5m", bars)


def _paper():
    """The paper defaults as they ship, with the numbers this file relies on
    asserted rather than assumed -- a later config change should fail here
    loudly, not turn these tests into tests of the window edge."""
    cfg = load_config({}) | LEGACY_FRIDAY
    assert cfg["opening_drive_max_fires_per_day"] > 1
    assert cfg["drive_refire_min_gap_min"] == 30.0
    assert cfg["opening_drive_move_threshold"] == 0.003
    assert cfg["opening_drive_end_min"] >= 120.0
    return cfg


def _first_fire(path) -> OpeningDriveLog:
    """Fire once at 09:46 on +0.50% through `read_drive`, record it exactly as
    `app._note_opening_drive` does (the reading's move and the fill time), and
    hand back the log as a fresh process would read it."""
    cfg = _paper()
    first = read_drive(now=_et(9, 46), series=_series(402.0, dt.time(9, 45)),
                       config=cfg, drive_log=OpeningDriveLog(path=path))
    assert first.fires is True, first.why
    assert abs(first.move - 0.005) < 1e-9
    OpeningDriveLog(path=path).record(DAY, occ_symbol="TSLA260911C00400000",
                                      direction=first.direction,
                                      move=first.move, at=_et(9, 46))
    reloaded = OpeningDriveLog(path=path)
    assert reloaded.fires_on(DAY) == 1
    return reloaded


def test_read_drive_permits_a_second_fire_on_a_new_move(tmp_path):
    """An hour after the first fire, the move is +1.50% against +0.50% when it
    fired: past the 30-minute hold and 1.00% of change against 0.30% needed.
    That is a new signal and the drive must take it."""
    log_ = _first_fire(tmp_path / "opening_drive.json")
    second = read_drive(now=_et(10, 46), series=_series(406.0, dt.time(10, 45)),
                        config=_paper(), drive_log=log_)
    assert second.fires is True, (
        f"a genuinely new move after the hold was refused: {second.why!r}. "
        f"If this reads 'cannot tell whether this is a new move', read_drive "
        f"has stopped passing the move to OpeningDriveLog.blocked and paper "
        f"has silently dropped to one fire a day")
    assert second.direction == "up"


def test_read_drive_still_refuses_the_same_move_after_the_hold(tmp_path):
    """The other direction: an hour later on +0.55% against +0.50% is the same
    move read again, not a second observation."""
    log_ = _first_fire(tmp_path / "opening_drive.json")
    second = read_drive(now=_et(10, 46), series=_series(402.2, dt.time(10, 45)),
                        config=_paper(), drive_log=log_)
    assert second.fires is False
    assert "same signal" in second.why, second.why


def test_read_drive_still_refuses_a_new_move_before_the_hold_is_over(tmp_path):
    """Fourteen minutes after the first fire, on a move that has changed
    enough: refused on time, because the previous position has not had its
    hold. This is the half that needs `now` to reach `blocked`; without it the
    time check is skipped and the re-fire goes through."""
    log_ = _first_fire(tmp_path / "opening_drive.json")
    second = read_drive(now=_et(10, 0), series=_series(406.0, dt.time(9, 55)),
                        config=_paper(), drive_log=log_)
    assert second.fires is False
    assert "30m" in second.why and "hold" in second.why, second.why
