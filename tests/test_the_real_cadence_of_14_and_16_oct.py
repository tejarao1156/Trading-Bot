"""CADENCE-GUARD: the guard, replayed on the cadence the bot actually kept.

``tests/fixtures/cycle_starts_20261014_20261016.json`` holds the start time of every
cycle summary line between 08:00 and 17:00 ET on two days of ``logs/tbot.err.log``
(read-only copy, 16 Oct 2026): 14 Oct, a fully healthy lid-open session (388 session
cycles), and 16 Oct, the lid-closed Maintenance Sleep day (6 session cycles). The
thresholds were chosen from the first and the guard exists for the second, so the
two together are the honest test of both halves:

* on 14 Oct the guard says ``ok`` at every hour, records no gap, and blocks no entry;
* on 16 Oct it calls the session lost at every hour the page could have been read,
  records the gaps, and says the entries were blocked.

Not claimed: that this prevents the host sleeping. It cannot. It makes the loss loud,
recorded, and never mistakable for health.
"""
import datetime as dt
import itertools
import json
import pathlib

from tbot.market_calendar import ET
from tbot.ops.cadence import CadenceMonitor
from tests._cadence_support import fixed_power

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "cycle_starts_20261014_20261016.json"
DOC = json.loads(FIXTURE.read_text())


def _cycles(day: str):
    return [dt.datetime.fromisoformat(f"{day}T{t}").replace(tzinfo=ET).astimezone(dt.UTC)
            for t in DOC["cycles"][day]]


def replay(day: str, hours=range(9, 17)):
    """Feed the cycles to a monitor in time order and read the page at each hour mark."""
    cycles = _cycles(day)
    clock = [cycles[0]]
    mon = CadenceMonitor({"cycle_seconds": 60}, clock=lambda: (clock[0], 0.0),
                         power=fixed_power("battery"))
    marks = [dt.datetime.fromisoformat(f"{day}T{h:02d}:00:00").replace(tzinfo=ET).astimezone(dt.UTC)
             for h in hours]
    events = sorted([(c, "cycle") for c in cycles] + [(m, "mark") for m in marks],
                    key=lambda e: (e[0], e[1] == "cycle"))
    rows, gaps = [], []
    for when, kind in events:
        clock[0] = when
        if kind == "cycle":
            gap = mon.observe(when)
            if gap is not None:
                gaps.append(gap)
        else:
            rows.append((when.astimezone(ET).hour, mon.snapshot(when)))
    return rows, gaps, mon


def test_the_fixture_is_the_real_log_not_a_synthetic_series():
    healthy, lost = _cycles("2026-10-14"), _cycles("2026-10-16")
    in_session = [c for c in healthy
                  if dt.time(9, 30) <= c.astimezone(ET).time() < dt.time(16, 0)]
    assert len(in_session) == 388, "14 Oct ran 388 session cycles"
    spans = [(b - a).total_seconds() for a, b in itertools.pairwise(in_session)]
    assert max(spans) == 61.0 and min(spans) >= 59.0
    lost_in_session = [c for c in lost
                       if dt.time(9, 30) <= c.astimezone(ET).time() < dt.time(16, 0)]
    assert len(lost_in_session) == 6, "16 Oct ran 6 session cycles"
    assert "read-only copy" in DOC["source"]


def test_the_real_14_oct_cadence_raised_no_gap():
    """388 cycles, longest gap 61 s: nothing recorded, nothing late, nothing blocked."""
    rows, gaps, mon = replay("2026-10-14")
    assert gaps == [], [g.message() for g in gaps]
    session_rows = [(h, s) for h, s in rows if 10 <= h <= 15]
    assert session_rows and all(s.state == "ok" for _, s in session_rows)
    assert all(not s.entries_blocked and s.message == "" for _, s in session_rows)
    assert all(s.longest_gap_s <= 61.0 for _, s in session_rows), (
        "the longest gap on the healthy day is 61 s against a 90 s warn line")
    assert all(s.cycles_last_30m >= s.expected - 1 for _, s in session_rows)
    assert mon.ladder_state() == "ok"


def test_the_real_16_oct_cadence_was_called_lost_at_every_hour():
    """Six session cycles: the page, read at any hour, says asleep and why."""
    rows, gaps, _ = replay("2026-10-16")
    by_hour = {h: s for h, s in rows}
    for hour in (10, 11, 12, 13, 14, 15):
        snap = by_hour[hour]
        assert snap.state == "asleep", (hour, snap.state)
        assert snap.entries_blocked is True
        assert snap.cycles_last_30m <= 1 and snap.expected == 30
        assert snap.longest_gap_s >= 960.0, (hour, snap.longest_gap_s)
        assert "not watching the market or any position" in snap.message or "ran again" in snap.message
    assert by_hour[16].state == "outside_session", "the bell has gone: nothing is judged"

    assert [g.state for g in gaps] == ["asleep"] * len(gaps) and len(gaps) == 7
    lost_minutes = sum(g.in_session_s for g in gaps) / 60.0
    assert lost_minutes > 6 * 60.0, f"only {lost_minutes:.0f} session minutes recorded lost"
    straddles_the_close = gaps[-1]
    assert straddles_the_close.end.astimezone(ET).strftime("%H:%M") == "16:38"
    assert straddles_the_close.in_session_s == 866.0, (
        "15:45:34 to the bell is 14 minutes 26 seconds of session, carried unwatched")


def test_the_first_16_oct_gap_is_judged_on_the_ten_session_minutes_it_cost():
    """08:38:44 to 09:39:58 is an hour of wall clock, 598 s of it after the open."""
    _, gaps, _ = replay("2026-10-16")
    first = gaps[0]
    assert first.wall_s == 3674.0 and first.in_session_s == 598.0 and first.state == "asleep"


def test_the_warn_line_is_above_every_healthy_gap_on_record():
    """The thresholds' justification, asserted rather than recalled: the worst healthy
    gap in the fixture is under the warn line by more than 25 percent."""
    healthy = [c for c in _cycles("2026-10-14")
               if dt.time(9, 30) <= c.astimezone(ET).time() < dt.time(16, 0)]
    worst = max((b - a).total_seconds() for a, b in itertools.pairwise(healthy))
    from tbot.ops.cadence import thresholds
    assert thresholds({"cycle_seconds": 60}).late_after_s >= worst * 1.25
