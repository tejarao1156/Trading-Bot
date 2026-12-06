"""The grader's dials row of Mon 30 Nov 2026 09:30:00 ET (the build of the two Monday rules, RL): the keys of both rules are pinned in EVERY `long_term`
row, off in every older row, on in the Monday row, and the row is PROVISIONAL until the boot that loads the two rules is known.

The evening table reads each lot's rules "as in force at its entry" from this table (`dials_at`): a key left out of a row would be read as the shipped
default of the day. The what-if grader does not use `long_term_first_entry_min` to grade (a row's entry is given); it uses the stop keys in its walk.
"""
from __future__ import annotations

import datetime as dt

from tbot.config import DEFAULTS, OPERATOR_SET_ROWS
from tbot.market_calendar import ET
from tbot.research import what_if_ladder as wl

KEYS = ("long_term_stop_second_reading", "long_term_stop_hard_fraction", "long_term_first_entry_min")
MONDAY = dt.datetime(2026, 11, 30, 9, 30, 0, tzinfo=ET)


def _rows():
    return wl.GRADER_DIALS_BY_DATE[wl.LONG_TERM_LADDER]


def test_the_dials_rows_left_a_key_unpinned():
    """Every key a ladder reads is pinned in every row: the three new keys are in each `long_term` row, never left to the shipped default."""
    for row in _rows():
        for key in KEYS:
            assert key in row.values, (row.effective_from, key)


def test_an_older_row_was_graded_with_a_rule_that_was_not_in_force():
    """Every row before Monday pins the rules OFF: the switch False, the hard line at its shipped 0.15, the first buy at 1.0 (today's rule)."""
    older = [r for r in _rows() if r.effective_from < MONDAY]
    assert len(older) == 5, [r.effective_from for r in _rows()]
    for row in older:
        assert row.values["long_term_stop_second_reading"] is False, row.effective_from
        assert row.values["long_term_stop_hard_fraction"] == 0.15, row.effective_from
        assert row.values["long_term_first_entry_min"] == 1.0, row.effective_from


def test_the_monday_row_pinned_the_wrong_rules():
    """The Monday row: both rules on (the second reading True with the hard line 0.15, the first buy 20.0), the stop 0.10 and the floor (arm 10%, level 5%)
    as the 27 Nov row left them; every other key equal to the row before it."""
    rows = _rows()
    last, previous = rows[-1], rows[-2]
    assert last.effective_from == MONDAY and last.effective_from.utcoffset() is not None
    assert dict(last.values) == {**previous.values, "long_term_stop_second_reading": True, "long_term_stop_hard_fraction": 0.15,
                                 "long_term_first_entry_min": 20.0}
    assert last.values["long_term_stop_fraction"] == 0.10 and last.values["long_term_profit_floor_level"] == 0.05
    assert previous.effective_from == dt.datetime(2026, 11, 27, 6, 32, 42, 221491, tzinfo=ET)


def test_the_monday_row_is_provisional_and_says_what_replaces_it():
    """The boot instant is not known before the restart. The row says so: a research commit replaces it with the boot's own process start (the pattern
    of the 25 and 27 Nov rows); it merges only with the code, so a failed gate leaves no wrong row."""
    last = _rows()[-1]
    assert "PROVISIONAL" in last.source and "process start" in last.source and "research commit" in last.source, last.source
    assert "LONG-TERM-FIRST-ENTRY" in last.source and "LONG-TERM-STOP-2READINGS" in last.source


def test_the_dials_table_disagreed_with_the_live_settings_on_monday():
    """The live settings after the restart that loads the two rules: the defaults under the operator's own rows. The table's Monday row must be the same;
    the command prints STALE otherwise."""
    live = {**DEFAULTS, **{key: value for key, (value, _why) in OPERATOR_SET_ROWS.items()}}
    assert wl.dials_drift(wl.LONG_TERM_LADDER, live, dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)) == [], "STALE: the table does not say what the bot runs"
    friday = wl.dials_drift(wl.LONG_TERM_LADDER, live, dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET))
    named = {line.split(":")[0] for line in friday}
    # the hard line is 0.15 in the table before Monday and 0.15 live: no drift to name; the switch and the first buy differ (off then, on now)
    assert {"long_term_stop_second_reading", "long_term_first_entry_min"} <= named and "long_term_stop_hard_fraction" not in named, named


def test_the_first_buy_key_was_read_by_the_grader():
    """The grader does not grade with the first-buy key (a row's entry is given): it is pinned for the evening table to read, and the walk ignores it."""
    from tests.test_what_if_ladder import path, row

    start = dt.datetime(2026, 11, 30, 9, 35, 0, tzinfo=ET)
    grade = wl.grade_row(row(at=start), path(start, [10.5, 11.0, 11.6, 11.5, 11.4]), schedule=[])
    assert grade.exit_reason == "long_term_target" and grade.basis in (wl.BASIS_MEASURED, wl.BASIS_MODELLED)


def test_the_monday_row_moved_an_earlier_grade():
    """A dated row changes the grade of rows after it and of no other: a row of 25 Nov is graded exactly as before (the plain 15% stop), a row of
    27 Nov at the plain 10% stop; the label stays `wl2`."""
    from tests.test_what_if_ladder import T24, T27, path, row

    bids = [9.5, 8.9, 8.4, 9.6, 10.6, 11.6, 11.5]
    assert wl.grade_row(row(at=T24), path(T24, bids), schedule=[]).exit_reason == "long_term_stop"
    friday = wl.grade_row(row(at=T27), path(T27, bids), schedule=[])
    assert friday.exit_reason == "long_term_stop" and friday.decided_at == (T27 + dt.timedelta(minutes=2)).astimezone(dt.UTC), "the plain 10% stop on 27 Nov"
    assert wl.GRADER_VERSION == "wl2"


def test_the_monday_row_was_not_on_the_graders_list_of_settings_rows():
    """`SETTINGS_ROWS_OVER_DEFAULTS` is unchanged: the two new keys ship their decided values as DEFAULTS, so no settings row exists for them."""
    assert wl.SETTINGS_ROWS_OVER_DEFAULTS == {"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05}
    for key in KEYS:
        assert key not in OPERATOR_SET_ROWS
