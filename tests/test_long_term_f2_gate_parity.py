"""The gate against the pinned list of F2-d (G-W, 6 Dec 2026): the bot and the research chose the same first buy on the same days.

G-A pinned the first fire of each of 19 recorded sessions (``tests/fixtures/multi_tf/fires.json``, ``pit_f2d``), computed with the prior
sessions as they stood at each bar's own ``final_at``. The bot fixes the prior sessions at the session's OPEN (``as_of`` = the open: a restart
in session reads the same sets, and a hole refilled at 09:31 is not used that day). The two agree on every day where no earlier session had a bar
that became final after the open (17 of the 19); on the other two (3 Nov: a late bar of 2 Nov; 2 Nov: a late bar of 30 Oct) the pinned list uses
a prior day's bar the bot would not have had at 09:50. So the gate is held to BOTH: the pinned list where the two are the same by construction, and
an independent point-in-time-at-the-open replay of the rule everywhere.
"""
from __future__ import annotations

import datetime as dt
import json

from tests import _long_term_f2_gate_support as sup
from tbot.market_calendar import session_for
from tbot.paper_trading.compute import multi_tf_rule as rule

PINNED = {dt.date.fromisoformat(d): tuple(v) for d, v in json.loads((sup.sup.FIX / "fires.json").read_text())["pit_f2d"].items()}


def _expected_at_the_open(day):
    """G-A's rule, replayed by hand with the prior sessions as of the OPEN: the first pass as (HH:MM, 'call'|'put')."""
    o, c = sup.sup.fixture()[1][day]
    priors = sup.sup.priors_at(day, o)
    cycles = sup.sup.fixture()[0][day]
    for bar, fin in cycles:
        t_end = bar.ts + sup.MIN
        if t_end < o + dt.timedelta(minutes=rule.ENTRY_AFTER_OPEN_MIN) or t_end >= c - dt.timedelta(minutes=rule.CUT_BEFORE_CLOSE_MIN):
            continue
        today = tuple(b for b, f in cycles if f <= fin)
        if max(b.ts for b in today) != bar.ts:
            continue
        v = rule.evaluate(today, priors, o, c, fin, "middle")
        if v.passed:
            return (sup.sup.hhmm(t_end), v.side_name)
    return None


def _late_prior(day):
    o = session_for(day).open
    return [d for d in sup.sup.days() if d < day and any(f > o for _, f in sup.sup.fixture()[0][d])]


def test_the_bot_and_the_pinned_list_fired_on_different_days():
    different = []
    for day, pinned in sorted(PINNED.items()):
        hits = sup.run_day(day)
        got = (hits[0][0], "call" if hits[0][2] == "up" else "put") if hits else None
        assert got == _expected_at_the_open(day), f"{day}: the gate {got}, the rule at the open {_expected_at_the_open(day)}"
        if got != pinned:
            different.append(day)
            assert _late_prior(day), f"{day}: the gate differs from the pinned list and no earlier session had a late bar"
        else:
            assert hits and hits[0][1].record["side"] == pinned[1] and hits[0][1].record["t"][11:16] == pinned[0]
    assert different == [dt.date(2026, 11, 2), dt.date(2026, 11, 3)], different
    assert len(PINNED) == 19 and len(PINNED) - len(different) == 17
