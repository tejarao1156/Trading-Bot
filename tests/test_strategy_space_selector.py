"""The strategy-space selector: each test is named after the mistake it catches.

The selector decides which one strategy side, if any, is bought this cycle (docs/strategy-space.md
sections 5 and 7). It is a pure function of this cycle's fires, the evidence table and four facts about
the account, so every test builds those by hand. A wrong pick here is a trade, so the tests check both
that the right side is picked and that, in every case that must refuse, a plain reason says why.
"""

from __future__ import annotations

import datetime as dt
import itertools

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.strategy_space import evidence as ev
from tbot.shadow_learning.strategy_space import selector as sel
from tbot.shadow_learning.strategy_space.types import Fire, SideEvidence

BAR = dt.datetime(2026, 11, 3, 10, 5, tzinfo=ET)


def fire(sid, side="call", strength=None):
    return Fire(strategy_id=sid, side=side, bar_end=BAR, strength=strength)


def evid(sid, side="call", status="ELIGIBLE", tier="option", n=40, score=0.5, note=""):
    return SideEvidence(strategy_id=sid, side=side, status=status, tier=tier, units="u", n=n,
                        score=score if status in ("ELIGIBLE", "NEGATIVE") else None, note=note)


def table(*rows):
    return {(r.strategy_id, r.side): r for r in rows}


def go(fires, evidence, **kw):
    args = dict(enabled=True, mode="act", open_lot=False, fires_today=0, cap=6)
    args.update(kw)
    return sel.pick(fires, evidence, **args)


# ------------------------------------------------------------------------------- what is eligible
@pytest.mark.parametrize("status", ["INSUFFICIENT", "NEGATIVE", "NO_EVIDENCE"])
def test_the_selector_picked_an_insufficient_side(status):
    out = go([fire("S-A")], table(evid("S-A", status=status)))
    assert isinstance(out, sel.NoPick), out
    assert "S-A" in out.reason and status in out.reason
    assert sel.rank([fire("S-A")], table(evid("S-A", status=status))) == []


def test_the_selector_picked_a_fire_it_had_no_evidence_for():
    out = go([fire("S-A")], {})
    assert isinstance(out, sel.NoPick)
    assert "S-A" in out.reason and "NO_EVIDENCE" in out.reason
    # A row for the other side of the same strategy is not evidence for this one.
    out = go([fire("S-A", "call")], table(evid("S-A", "put")))
    assert isinstance(out, sel.NoPick)


def test_the_selector_picked_the_wrong_side_of_a_strategy():
    rows = table(evid("S-A", "call", status="NEGATIVE"), evid("S-A", "put", score=0.9))
    out = go([fire("S-A", "call")], rows)
    assert isinstance(out, sel.NoPick), "the put's ELIGIBLE row was used for the call's fire"
    out = go([fire("S-A", "put")], rows)
    assert isinstance(out, sel.Pick) and out.fire.side == "put"


# --------------------------------------------------------------------------------------- ranking
def test_the_selector_ranked_an_underlying_tier_side_above_an_option_tier_side():
    # The underlying side has by far the better score, but money evidence beats direction evidence.
    rows = table(evid("S-U", tier="underlying", score=9.0), evid("S-O", tier="option", score=0.1))
    fires = [fire("S-U"), fire("S-O")]
    for order in itertools.permutations(fires):
        out = go(list(order), rows)
        assert isinstance(out, sel.Pick) and out.fire.strategy_id == "S-O", order
        assert out.evidence.tier == "option"
    assert [f.strategy_id for f, _ in sel.rank(fires, rows)] == ["S-O", "S-U"]


def test_the_selector_ranked_by_strength_before_score():
    rows = table(evid("S-LOW", score=0.2), evid("S-HIGH", score=0.7))
    out = go([fire("S-LOW", strength=99.0), fire("S-HIGH", strength=0.0)], rows)
    assert out.fire.strategy_id == "S-HIGH", "the signal's own strength outranked the evidence score"


def test_a_tie_on_score_was_broken_by_the_wrong_strength():
    rows = table(evid("S-A", score=0.5), evid("S-B", score=0.5), evid("S-C", score=0.5))
    fires = [fire("S-A", strength=1.0), fire("S-B", strength=3.0), fire("S-C", strength=None)]
    assert [f.strategy_id for f, _ in sel.rank(fires, rows)] == ["S-B", "S-A", "S-C"]
    # A fire with no strength is last, however small the others are.
    fires = [fire("S-A", strength=-5.0), fire("S-C", strength=None)]
    assert [f.strategy_id for f, _ in sel.rank(fires, rows)] == ["S-A", "S-C"]


def test_the_selector_broke_a_full_tie_by_input_order():
    rows = table(evid("S-B"), evid("S-A"), evid("S-C", "put"), evid("S-C", "call"))
    fires = [fire("S-B"), fire("S-A"), fire("S-C", "put"), fire("S-C", "call")]
    expected = [("S-A", "call"), ("S-B", "call"), ("S-C", "call"), ("S-C", "put")]
    for order in itertools.permutations(fires):
        got = [(f.strategy_id, f.side) for f, _ in sel.rank(list(order), rows)]
        assert got == expected, order


def test_an_eligible_side_with_no_score_outranked_one_with_a_score():
    rows = table(evid("S-A", score=None), evid("S-B", score=-0.4))
    rows[("S-A", "call")] = SideEvidence(strategy_id="S-A", side="call", status="ELIGIBLE",
                                         tier="option", units="u", n=40, score=None)
    out = go([fire("S-A"), fire("S-B")], rows)
    assert out.fire.strategy_id == "S-B"


def test_the_selector_picked_a_lower_score_in_the_same_tier():
    rows = table(evid("S-A", score=0.3), evid("S-B", score=0.8), evid("S-C", score=0.5))
    out = go([fire("S-A"), fire("S-B"), fire("S-C")], rows)
    assert out.fire.strategy_id == "S-B"
    assert out.rank == 1 and out.evidence is rows[("S-B", "call")]


def test_rank_dropped_nothing_it_should_keep_and_kept_nothing_it_should_drop():
    rows = table(evid("S-A"), evid("S-B", status="NEGATIVE"), evid("S-C", tier="underlying"),
                 evid("S-D", status="INSUFFICIENT"))
    fires = [fire("S-A"), fire("S-B"), fire("S-C"), fire("S-D"), fire("S-E")]
    assert [f.strategy_id for f, _ in sel.rank(fires, rows)] == ["S-A", "S-C"]
    assert [f.strategy_id for f in fires] == ["S-A", "S-B", "S-C", "S-D", "S-E"], "the input moved"


# --------------------------------------------------------------------------------- when to refuse
def test_the_selector_picked_while_a_lot_was_open():
    rows = table(evid("S-A"))
    out = go([fire("S-A")], rows, open_lot=True)
    assert isinstance(out, sel.NoPick)
    assert "open" in out.reason
    assert isinstance(go([fire("S-A")], rows, open_lot=False), sel.Pick)


def test_the_selector_picked_after_the_cap():
    rows = table(evid("S-A"))
    for today in (6, 7, 100):
        out = go([fire("S-A")], rows, fires_today=today, cap=6)
        assert isinstance(out, sel.NoPick), today
        assert "cap" in out.reason and str(today) in out.reason
    assert isinstance(go([fire("S-A")], rows, fires_today=5, cap=6), sel.Pick)
    assert isinstance(go([fire("S-A")], rows, fires_today=0, cap=0), sel.NoPick), "cap 0 allows none"


def test_an_unreadable_fire_log_was_reported_as_a_reached_cap(tmp_path):
    """A fire log that cannot be read counts as spent, and the refusal is right. The reason was not: it
    printed the sentinel as a count, "the cap is reached (1073741824 of 6)", so a damaged file looked
    like a busy day and a wiring fault like a considered decision (CLAUDE.md section 3)."""
    rows = table(evid("S-A"))
    out = go([fire("S-A")], rows, fires_today=sel.UNCOUNTABLE, cap=6)
    assert isinstance(out, sel.NoPick)
    assert "fire log" in out.reason and "unreadable" in out.reason, out.reason
    assert str(sel.UNCOUNTABLE) not in out.reason and "cap" not in out.reason, out.reason
    # The reason is the same for any cap, however high a person sets it.
    assert isinstance(go([fire("S-A")], rows, fires_today=sel.UNCOUNTABLE, cap=10_000), sel.NoPick)
    # An open lot is still said first, and a plain count at the cap is still a cap.
    assert "already open" in go([fire("S-A")], rows, fires_today=sel.UNCOUNTABLE, open_lot=True).reason
    capped = go([fire("S-A")], rows, fires_today=6, cap=6)
    assert "cap is reached (6 of 6)" in capped.reason and "unreadable" not in capped.reason
    # And the number the real log hands over is the one the selector knows.
    from tbot.shadow_learning.strategy_space import log as fire_log

    torn = tmp_path / "fires.json"
    torn.write_text('{"schema": 1, "fills": {')
    damaged = fire_log.StrategySpaceLog(torn)
    assert damaged.readable is False
    from_the_log = go([fire("S-A")], rows, fires_today=damaged.fires_on(dt.date(2026, 11, 3)))
    assert isinstance(from_the_log, sel.NoPick) and "unreadable" in from_the_log.reason, from_the_log


def test_the_selector_picked_while_the_strategy_space_was_off():
    out = go([fire("S-A")], table(evid("S-A")), enabled=False)
    assert isinstance(out, sel.NoPick) and "not enabled" in out.reason
    # Only a real True enables it: a truthy stand-in is not the switch being on.
    assert isinstance(go([fire("S-A")], table(evid("S-A")), enabled=1), sel.NoPick)  # type: ignore[arg-type]


def test_the_selector_ordered_in_shadow_mode():
    out = go([fire("S-A")], table(evid("S-A")), mode="shadow")
    assert isinstance(out, sel.NoPick) and "shadow" in out.reason and "never ordered" in out.reason
    for mode in ("", "ACT", "actt", None, "off"):
        assert isinstance(go([fire("S-A")], table(evid("S-A")), mode=mode), sel.NoPick), mode
    assert isinstance(go([fire("S-A")], table(evid("S-A")), mode="act"), sel.Pick)


def test_the_selector_picked_when_nothing_fired():
    out = go([], table(evid("S-A")))
    assert isinstance(out, sel.NoPick) and "no strategy fired" in out.reason


def test_the_reason_checks_ran_in_the_wrong_order():
    # Everything is wrong at once; each fix reveals the next reason in the pre-registered order.
    rows = table(evid("S-A", status="NEGATIVE"))
    fires = [fire("S-A")]
    kw = dict(enabled=False, mode="shadow", open_lot=True, fires_today=9, cap=6)
    assert "not enabled" in go(fires, rows, **kw).reason
    kw["enabled"] = True
    assert "shadow" in go(fires, rows, **kw).reason
    kw["mode"] = "act"
    assert "already open" in go(fires, rows, **kw).reason
    kw["open_lot"] = False
    assert "cap" in go(fires, rows, **kw).reason
    kw["fires_today"] = 0
    assert "no strategy fired" in go([], rows, **kw).reason
    assert "NEGATIVE" in go(fires, rows, **kw).reason


def test_the_selector_named_the_wrong_best_non_eligible_side():
    rows = table(
        evid("S-FEW", status="INSUFFICIENT", n=3, note="n=3 of the 30"),
        evid("S-MANY", status="NEGATIVE", n=120, score=-0.3, note="the lower bound is not above 0"),
        evid("S-NONE", status="NO_EVIDENCE", n=0))
    out = go([fire("S-FEW"), fire("S-NONE"), fire("S-MANY", "call")], rows)
    assert isinstance(out, sel.NoPick)
    assert "S-MANY" in out.reason and "NEGATIVE" in out.reason, out.reason
    assert "S-FEW" not in out.reason and "S-NONE" not in out.reason
    assert out.reason.startswith("3 fire(s) this cycle, none eligible") or "none eligible" in out.reason


def test_a_tie_in_the_best_refusal_was_not_broken_by_the_score():
    # Same n: the side with a score is the better-evidenced, though its name sorts last.
    rows = table(evid("S-A", status="INSUFFICIENT", n=50), evid("S-B", status="NEGATIVE", n=50))
    out = go([fire("S-A"), fire("S-B")], rows)
    assert isinstance(out, sel.NoPick)
    assert "S-B" in out.reason and "S-A" not in out.reason
    # And a tie after that is by name.
    rows = table(evid("S-A", status="NEGATIVE", n=50, score=0.5), evid("S-B", status="NEGATIVE", n=50,
                                                                         score=0.5))
    assert "S-A" in go([fire("S-B"), fire("S-A")], rows).reason


def test_a_pick_was_not_the_first_of_the_ranking():
    rows = table(evid("S-A", score=0.1), evid("S-B", score=0.9))
    out = go([fire("S-A"), fire("S-B")], rows)
    assert isinstance(out, sel.Pick)
    assert out.rank == 1 and (out.fire, out.evidence) == sel.rank(
        [fire("S-A"), fire("S-B")], rows)[0]


def test_the_selector_mutated_what_it_was_given():
    fires = [fire("S-B"), fire("S-A")]
    rows = table(evid("S-A"), evid("S-B"))
    before_fires, before_rows = list(fires), dict(rows)
    go(fires, rows)
    sel.rank(fires, rows)
    assert fires == before_fires and rows == before_rows


def test_the_table_and_the_selector_disagreed_about_a_side():
    """The selector reads what ``evidence.table`` writes: a side the gate passes is the one picked."""
    xs = [30.0 + (i % 9) - 4 for i in range(40)]                       # mean 30, spread small
    ys = [-5.0 + (i % 9) - 4 for i in range(40)]                       # a loser
    side = ev.BacktestSide(strategy_id="S-WIN", side="call", samples_dollars=tuple(xs))
    lose = ev.BacktestSide(strategy_id="S-LOSE", side="call", samples_dollars=tuple(ys))
    bt = ev.BacktestEvidence(status="ok", sides={("S-WIN", "call"): side, ("S-LOSE", "call"): lose})
    table_ = ev.table(bt, [], z=2.77, min_trades=30, min_fold_fraction=0.6,
                      strategy_ids=["S-WIN", "S-LOSE", "S-NONE"])
    assert table_[("S-WIN", "call")].status == "ELIGIBLE" and table_[("S-LOSE", "call")].status == "NEGATIVE"
    fires = [fire("S-LOSE"), fire("S-NONE"), fire("S-WIN")]
    out = go(fires, table_)
    assert isinstance(out, sel.Pick) and out.fire.strategy_id == "S-WIN" and out.evidence.tier == "option"
    refused = go([fire("S-LOSE"), fire("S-NONE")], table_)
    assert isinstance(refused, sel.NoPick) and "S-LOSE" in refused.reason and "NEGATIVE" in refused.reason
