"""W3 delta verify 1, V22 (28 Nov 2026): what `run_day` asks about when it works out the degraded days of the arms table.

THE MISTAKE (a test gap, found by the verifier's mutant V22). `_era_degraded_days` is pinned by its own test and `run_day`'s call of it by an AST pin, but nothing pinned the
DAYS `run_day` hands it: asked about the last ten sessions only, a degraded session further back in the era read as clean in the family read of the arms table. The table is read
for the first time on Mon 30 Nov, and from Mon 7 Dec the era is longer than the 10-session look-back.

The test sits in a file of its own: `tests/test_evening_arms_fix_round_1.py` is one of the W3 entry's own test files, and that entry's test requires every test function of those files
to be named in the entry (`test_the_entry_missed_a_test_of_the_build`), so a function added there would need an edit of the entry and of its test, which moves the anchor of W3's rollback order.
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tests.test_evening_arms_script import _script, _trip


def test_run_day_worked_out_the_degraded_days_over_the_last_ten_sessions_only(tmp_path, monkeypatch):
    """W3 delta verify 1, V22 (28 Nov 2026), at the CALL SITE. `_era_degraded_days` itself is right (`test_a_degraded_session_more_than_ten_sessions_back_counted_as_clean`), but `run_day` decides what it is asked about.
    Handed the 10-session look-back (`sessions`), or the last ten days of the era (`era_days[-10:]`), a degraded session further back counted as clean in the arms table's
    family read, and the table is read for the first time on Mon 30 Nov, when the era is 7 sessions old and grows by one a day: the gap opens on Mon 7 Dec.
    The era is stretched here (``practice_splits.LONG_TERM_BREAK`` moved back to 1 Oct 2026, a patch of this test only) and twelve older sessions carry one
    `long_term` trip each, so the era is 13 days and the look-back reaches 6 Nov. A ledger window covers the FIRST era day (2 Oct 2026) and nothing else. `run_day` must
    ask `_era_degraded_days` about every era day, and the day it hands `_arms_inputs` as degraded must be that one."""
    from tbot.research import practice_splits as ps
    from tbot.research import rule_review as rr
    from tests.eod_review_fixture import fixture_log, make_ledger, seed
    from tests.test_daily_rule_review_script import CLOCK, DAY, _fill
    from tests.test_daily_rule_review_script import _book as book_fixture

    old_days = [dt.date(2026, 10, d) for d in (2, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 19)]
    assert all(d < rr.sessions_back(DAY)[0] for d in old_days), "every old era day lies before the 10-session look-back"
    monkeypatch.setattr(ps, "LONG_TERM_BREAK", dt.date(2026, 10, 1))
    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    book_fixture(data)
    script = _script()
    real_trips = script._round_trips

    def with_old_trips(conn):
        trips = real_trips(conn)
        return None if trips is None else list(trips) + [_trip(d, entry_order=f"old{i}") for i, d in enumerate(old_days)]

    class Window:
        """A ledger degraded window that covers the whole of the first era day and nothing else."""

        def covers(self, when):
            return when.astimezone(ET).date() == old_days[0]

    asked: list = []
    handed: list = []
    events_for: list = []
    real_era, real_inputs, real_events = script._era_degraded_days, script._arms_inputs, script._era_capability_events

    def spy_era(era_days, windows, events):
        got = real_era(era_days, windows, events)
        asked.append((tuple(era_days), got))
        return got

    def spy_inputs(conn, data_dir, days, degraded_days):
        handed.append((tuple(days), frozenset(degraded_days)))
        return real_inputs(conn, data_dir, days, degraded_days)

    def spy_events(conn, days):
        events_for.append(tuple(days))
        return real_events(conn, days)

    monkeypatch.setattr(script, "_round_trips", with_old_trips)
    monkeypatch.setattr(script, "all_degraded_windows", lambda conn: [Window()])
    monkeypatch.setattr(script, "_era_capability_events", spy_events)
    monkeypatch.setattr(script, "_era_degraded_days", spy_era)
    monkeypatch.setattr(script, "_arms_inputs", spy_inputs)
    assert script.main(["--data-dir", str(data), "--log", str(fixture_log(tmp_path))], now=CLOCK) == 0
    assert len(asked) == 1 and len(handed) == 1, (len(asked), len(handed))
    era, degraded = asked[0]
    assert era == tuple(sorted(set(old_days) | {DAY})), f"the degraded days were worked out over {era}, not over the whole era"
    assert len(era) > 10 and old_days[0] in era
    assert old_days[0] in degraded, "the first era day is covered by a degraded window and must be degraded"
    assert handed[0] == (era, degraded), "the arms inputs get the era's own days and the era's own degraded set"
    assert events_for == [era], f"the capability levels were read over {events_for}, not over the whole era (a session at L2 or worse further back counts as clean)"
