"""``inputs.own_day_bars``: a session's bars for the volatility calendar (R3c-B6), read at the same
cutoff a chain day is read at (close plus five minutes) unless the day is labelled not point in
time. Every test is named after the mistake it guards."""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import session_for
from tbot.shadow_learning.rules.research import inputs
from tests._rule_replay_support import minute_bars, write_bars

DAY = dt.date(2026, 11, 13)


def test_a_normal_day_was_read_past_its_cutoff_or_not_all_of_it(tmp_path):
    write_bars(tmp_path, {DAY: minute_bars(DAY, seed=3)})
    bars, not_pit = inputs.own_day_bars(data_dir=tmp_path, session=DAY)
    assert len(bars) == 390 and not_pit is False


def test_a_bar_that_became_final_after_the_cutoff_was_read_as_if_it_had_been_final_at_the_close(
        tmp_path):
    day_bars = minute_bars(DAY, seed=3)
    write_bars(tmp_path, {DAY: day_bars[:-1]})
    last = day_bars[-1]
    from tbot.storage.bar_book import BarBook
    book = BarBook(tmp_path)
    late = session_for(DAY).close + dt.timedelta(minutes=30)       # final 30 minutes after the close
    book.record_versions(symbol="TSLA", source="webull", endpoint="api.webull.com",
                         delay_minutes=0.0, bars=[last], first_seen=late, at=late)
    book.record_final(symbol="TSLA", source="webull", endpoint="api.webull.com",
                      delay_minutes=0.0, bar=last, final_at=late, confirmed_by=late)
    bars, not_pit = inputs.own_day_bars(data_dir=tmp_path, session=DAY)
    assert len(bars) == 389 and not_pit is False      # a chain day's cutoff holds for a no-chain day


def test_a_late_final_day_was_not_labelled_not_point_in_time(tmp_path):
    write_bars(tmp_path, {DAY: minute_bars(DAY, seed=3)}, lag_s=20 * 3600.0)
    bars, not_pit = inputs.own_day_bars(data_dir=tmp_path, session=DAY)
    assert len(bars) == 390 and not_pit is True       # read at the real final time, and said so


def test_a_day_with_no_bar_file_was_given_bars(tmp_path):
    assert inputs.own_day_bars(data_dir=tmp_path, session=DAY) == ([], False)
