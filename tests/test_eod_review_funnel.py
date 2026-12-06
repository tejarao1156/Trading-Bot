"""The end-of-day review's funnel: where each strategy stopped, and what blocked it alone.

Each test is named after the mistake it guards (CLAUDE.md, working practice).
"""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tests.eod_review_fixture import OPEN, prediction

READ_REFUSAL = ("opening drive -0.56% from the open: clears +/-0.15%; and the opening drive's 0.19 is "
                "below the 0.33 threshold this desk is acting at (opening_drive: lower bound 0.1)")


def _rej(minute: int, code: str, detail: str, contract_id: int | None = None) -> er.Rejection:
    return er.Rejection(OPEN + dt.timedelta(minutes=minute), code, detail, contract_id)


def test_a_clipped_refusal_was_counted_as_no_reason():
    """A note cut at the ledger's limit (``CLIP_LIMIT``, S-C3) that lost its refusal clause says nothing about why: it is stage
    "unknown, text clipped", never "refused" and never silently "fired"."""
    clipped = (READ_REFUSAL.split("; and")[0] + "; chart agrees " + "5m webull closed bars " * 120)[:er.CLIP_LIMIT]
    assert len(clipped) == er.CLIP_LIMIT
    assert er.classify_drive(clipped) == (er.UNKNOWN_CLIPPED, False)
    assert er.classify_drive(READ_REFUSAL) == ("refused_confidence", True)
    assert er.classify_drive("opening drive -0.00% from the open: -0.00% is inside the +/-0.15% "
                             "threshold") == ("no_signal", True)

    notes = [_rej(0, "NO_CANDIDATE", clipped), _rej(1, "NO_CANDIDATE", clipped),
             _rej(2, "NO_CANDIDATE", READ_REFUSAL)]
    funnel = er.build_funnels(notes, [], {})["opening_drive"]
    assert funnel.stages[er.UNKNOWN_CLIPPED] == 2
    assert funnel.stages["refused_confidence"] == 1
    assert funnel.not_read == 2 and funnel.read == 1


def test_a_rule_that_failed_with_others_was_called_the_sole_blocker():
    rule_sets = [{"R7"}, {"R6", "R7"}, {"R9", "R6", "R7"}, {"R9", "R7"}, {"R7"}]
    assert er.sole_blockers(rule_sets) == {"R7": 2}
    assert er.any_blockers(rule_sets) == {"R7": 5, "R6": 2, "R9": 2}
    # a candidate with no failing rule is nobody's blocker
    assert er.sole_blockers([set(), {"R6"}]) == {"R6": 1}


def test_the_sole_blocker_count_came_from_the_strategys_own_rows():
    """`long_term` rows carry `refusing_rule`; the funnel counts R7 alone only where nothing else failed."""
    rows = []
    for i, rule in enumerate(["R7", "R6;R7", "R9;R6;R7", "R9;R7", "R7"]):
        rows.append(prediction(at=OPEN + dt.timedelta(minutes=i), signal="long_term", risk_allowed=False,
                               refusing_rule=rule, resolved=False, rid=i + 1,
                               table="long_term_prediction"))
    funnel = er.build_funnels([], [], {"long_term": rows})["long_term"]
    assert funnel.refusing["R7"] == 5
    assert funnel.sole == {"R7": 2}


def test_a_desk_view_under_the_bar_was_counted_as_a_signal():
    all_none = ("signal desk: conviction: no view; momentum: no view; macd_cross: no view")
    below = ("signal desk: conviction: no view; macd_cross: down 0.01 (<0.33); mean_reversion: up 0.30 (<0.33)")
    cleared = "signal desk: macd_cross: down 0.40; momentum: no view"
    assert er.classify_desk(all_none)[0] == "no_signal"
    stage, seen = er.classify_desk(below)
    assert stage == "below_bar" and seen["macd_cross"] == "below_bar" and seen["conviction"] == "no_view"
    assert er.classify_desk(cleared)[0] == "view_cleared_bar"
    funnel = er.build_funnels([_rej(0, "NO_CANDIDATE", below)], [], {})["signal_desk"]
    assert funnel.stages["below_bar"] == 1
    assert funnel.desk_views == {"macd_cross:below_bar": 1, "mean_reversion:below_bar": 1}


def test_a_cycle_with_no_chain_was_blamed_on_each_strategys_own_rule():
    note = _rej(0, "NO_CANDIDATE", "no chain snapshot this cycle: nothing to open against")
    funnels = er.build_funnels([note], [], {})
    for strategy in ("opening_drive", "long_term", "signal_desk"):
        assert funnels[strategy].stages == {"no_chain": 1}


def test_a_cycle_without_a_note_was_counted_as_a_stage_it_never_read():
    other = _rej(0, "NO_CANDIDATE", "no news cluster above the 40% floor")
    funnel = er.build_funnels([other], [], {})["opening_drive"]
    assert funnel.stages == {"no_note": 1} and funnel.not_read == 1


def test_macd_bars_were_counted_by_status_and_outcome():
    bars = [{"status": "no-signal", "outcome": "none"}, {"status": "no-signal", "outcome": "none"},
            {"status": "signal", "outcome": "no-contract"}]
    funnel = er.build_funnels([], bars, {})["macd_rsi"]
    assert funnel.stages == {"no-signal": 2, "no-contract": 1}


def test_market_wide_risk_rows_were_credited_to_a_strategy():
    """The `rejection` table has no strategy column: risk rows are reported apart, grouped by cycle and
    contract, and the sole blocker is the rule with nothing beside it on that candidate."""
    rows = [_rej(0, "R7", "x", 1), _rej(0, "R6", "x", 1), _rej(1, "R7", "x", 1), _rej(2, "NO_CANDIDATE", "n")]
    anyr, sole = er.market_wide_risk(rows)
    assert anyr == {"R7": 2, "R6": 1}
    assert sole == {"R7": 1}


def test_the_day_bounds_used_a_fixed_utc_offset():
    """5 hours behind UTC after 1 Nov, 4 before. A hard-coded 05:00Z start loses an hour of 30 Oct."""
    before = er.utc_bounds(dt.date(2026, 10, 30))
    after = er.utc_bounds(dt.date(2026, 11, 2))
    assert before[0].startswith("2026-10-30T04:00:00")
    assert after[0].startswith("2026-11-02T05:00:00")
    assert er.ET.utcoffset(dt.datetime(2026, 11, 2, 12, tzinfo=ET)) == -dt.timedelta(hours=5)
