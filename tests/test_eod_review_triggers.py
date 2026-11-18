"""Hindsight legs and causal triggers, bar loading and the book pick of the end-of-day review."""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.market_calendar import session_for
from tbot.research import eod_review as er
from tests.eod_review_fixture import DAY, OPEN, bars_file, quote, random_walk, snapshot


def _bar(i: int, px: float) -> er.Bar:
    return er.Bar(OPEN + dt.timedelta(minutes=i), px, px, px, px)


def test_a_hindsight_leg_was_listed_as_a_rule():
    """Legs are known only afterwards. They carry their label, they are a different type from a
    trigger, and a trigger list never holds one."""
    bars = random_walk()
    legs = er.hindsight_legs(bars)
    triggers = er.causal_triggers(bars)
    assert legs and triggers
    assert all(leg.label == "hindsight, not a rule" and leg.kind == "hindsight" for leg in legs)
    assert all(isinstance(t, er.Trigger) for t in triggers)
    assert not any(isinstance(t, er.Leg) for t in triggers)
    assert {f.name for f in dataclasses.fields(er.Trigger)}.isdisjoint({"label", "start", "end"})
    assert any(t.kind == "flip" for t in triggers)


def test_a_hindsight_leg_ended_at_a_pivot_the_trigger_confirmed_later():
    bars = [_bar(i, px) for i, px in enumerate([100, 101, 102, 103, 104, 102, 100, 98, 97, 99, 101])]
    legs = er.hindsight_legs(bars, reversal=0.02)
    flips = [t for t in er.causal_triggers(bars, flip_pct=0.02) if t.kind == "flip"]
    assert legs[0].end == bars[4].ts and legs[0].direction == "up"
    top_flip = next(f for f in flips if f.direction == "down")
    assert top_flip.at > legs[0].end, "the rule could not know the top before the bar that proved it"


def test_a_trigger_at_minute_t_read_a_bar_after_t():
    """Cut the bars after minute k: every trigger at or before k is unchanged."""
    bars = random_walk(240)
    full = er.causal_triggers(bars)
    assert {t.kind for t in full} >= {"impulse", "drive_state", "flip"}
    for k in (30, 45, 90, 150, 200, 239):
        cut = er.causal_triggers(bars[:k + 1])
        assert cut == [t for t in full if t.at <= bars[k].ts], f"a trigger changed when bars after {k} were cut"


def test_a_trigger_changed_when_a_later_bar_was_appended():
    bars = random_walk(120)
    before = er.causal_triggers(bars)
    extended = [*bars, er.Bar(bars[-1].ts + dt.timedelta(minutes=1), 1.0, 1.0, 1.0, 1.0)]
    after = er.causal_triggers(extended)
    assert after[:len(before)] == before


def test_two_sources_were_mixed_in_one_snapshot(tmp_path):
    session = session_for(DAY)
    bars = random_walk(40)
    mixed = bars_file(tmp_path / "webull-2026-11-18.jsonl", bars, extra=[
        {"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull-delayed",
         "delay_minutes": 15.0, "bar_ts": bars[0].ts.isoformat(), "o": 1, "h": 1, "l": 1, "c": 1,
         "content_hash": "zz"}])
    with pytest.raises(er.MixedBarSources):
        er.load_final_bars(mixed, session=session)

    # one book snapshot picks the contract and sets the ask; an exit snapshot of ANOTHER source never
    # supplies the bid
    expiry = dt.date(2026, 12, 4)
    entry = snapshot([quote("TSLA261204C00390000", right="C", strike=390, expiry=expiry, bid=9.0, ask=9.4,
                            delta=0.5, age=10.0)], key="a", source="webull_chain")
    other = snapshot([quote("TSLA261204C00390000", right="C", strike=390, expiry=expiry, bid=12.0, ask=12.4,
                            delta=0.5, age=10.0, source="cboe")], key="b", source="cboe")
    leg = er.Leg(OPEN, OPEN + dt.timedelta(minutes=30), 380.0, 388.0)
    mixed_result = er.leg_result(leg, "short", entry, other)
    assert mixed_result.pnl is None and mixed_result.exit_bid is None
    assert "differs" in mixed_result.note
    same = snapshot([quote("TSLA261204C00390000", right="C", strike=390, expiry=expiry, bid=12.0, ask=12.4,
                           delta=0.5, age=10.0)], key="c", source="webull_chain")
    ok = er.leg_result(leg, "short", entry, same)
    assert ok.pnl == pytest.approx((12.0 - 9.4) * 100.0)
    assert ok.pick is not None and ok.pick.snapshot_key == "a"


def test_the_bar_loader_used_a_version_the_final_line_did_not_name(tmp_path):
    session = session_for(DAY)
    bars = [_bar(0, 100.0), _bar(1, 101.0)]
    path = bars_file(tmp_path / "b.jsonl", bars, extra=[
        # a later, revised version that no final line names must not be used
        {"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull", "delay_minutes": 0.0,
         "bar_ts": bars[1].ts.isoformat(), "o": 5, "h": 5, "l": 5, "c": 5.0, "content_hash": "revised"},
        # a final naming a version that was never recorded is counted, not guessed at
        {"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull", "delay_minutes": 0.0,
         "bar_ts": (OPEN + dt.timedelta(minutes=2)).isoformat(), "content_hash": "missing"}])
    loaded = er.load_final_bars(path, session=session)
    assert [b.c for b in loaded.bars] == [100.0, 101.0]
    assert loaded.unmatched == 1 and loaded.source == "webull"
    assert er.load_final_bars(tmp_path / "absent.jsonl", session=session).bars == ()


def test_the_bar_loader_kept_a_bar_outside_the_session(tmp_path):
    session = session_for(DAY)
    early = er.Bar(OPEN - dt.timedelta(minutes=10), 1, 1, 1, 1)
    path = bars_file(tmp_path / "b.jsonl", [early, _bar(0, 100.0)])
    assert [b.ts for b in er.load_final_bars(path, session=session).bars] == [OPEN]


def test_the_book_pick_used_an_unmeasured_quote():
    """A quote with no measured age, no delta or no two-sided market is skipped: unknown is not zero."""
    expiry = dt.date(2026, 12, 4)
    snap = snapshot([
        quote("TSLA261204C00380000", right="C", strike=380, expiry=expiry, bid=9.0, ask=9.2, delta=0.5, age=None),
        quote("TSLA261204C00385000", right="C", strike=385, expiry=expiry, bid=None, ask=9.2, delta=0.5, age=5.0),
        quote("TSLA261204C00390000", right="C", strike=390, expiry=expiry, bid=8.0, ask=9.2, delta=None, age=5.0),
        quote("TSLA261204C00395000", right="C", strike=395, expiry=expiry, bid=8.0, ask=9.2, delta=0.5, age=500.0),
        quote("TSLA261204C00400000", right="C", strike=400, expiry=expiry, bid=7.0, ask=9.2, delta=0.5, age=5.0),
        quote("TSLA261204C00405000", right="C", strike=405, expiry=expiry, bid=9.0, ask=9.2, delta=0.5, age=5.0),
    ])
    pick = er.pick_from_book(snap, "up", "short")
    assert pick is not None and pick.occ_symbol == "TSLA261204C00405000"     # tightest measured spread
    assert er.pick_from_book(snapshot([]), "up", "short") is None


def test_the_book_pick_ignored_the_pick_rules():
    snap = snapshot([
        quote("TSLA261120P00380000", right="P", strike=380, expiry=dt.date(2026, 11, 20), bid=9.0, ask=9.2,
              delta=-0.5, age=5.0),                                           # 2 DTE: not short-dated
        quote("TSLA261204P00380000", right="P", strike=380, expiry=dt.date(2026, 12, 4), bid=9.0, ask=9.2,
              delta=-0.1, age=5.0),                                           # delta too small
        quote("TSLA261204P00370000", right="P", strike=370, expiry=dt.date(2026, 12, 4), bid=7.0, ask=7.4,
              delta=-0.3, age=5.0),
        quote("TSLA261215P00370000", right="P", strike=370, expiry=dt.date(2026, 12, 15), bid=8.0, ask=8.2,
              delta=-0.3, age=5.0),                                           # 27 DTE: nearest to 28
        quote("TSLA261204C00390000", right="C", strike=390, expiry=dt.date(2026, 12, 4), bid=8.0, ask=8.2,
              delta=0.3, age=5.0),                                            # a call on a down leg
        quote("TSLA270115P00370000", right="P", strike=370, expiry=dt.date(2027, 1, 15), bid=20.0, ask=20.1,
              delta=-0.3, age=5.0),                                           # 58 DTE, tightest spread
    ])
    short = er.pick_from_book(snap, "down", "short")
    assert short is not None and short.right == "P" and 5 <= short.dte <= er.SHORT_MAX_DTE
    assert short.occ_symbol != "TSLA270115P00370000", "a 58-day contract is not a short-dated pick"
    long_term = er.pick_from_book(snap, "down", "long_term")
    assert long_term is not None and long_term.occ_symbol == "TSLA261215P00370000"
    with pytest.raises(ValueError):
        er.pick_from_book(snap, "down", "nope")


def test_a_leg_with_no_exit_bid_was_given_a_dollar_result():
    expiry = dt.date(2026, 12, 4)
    entry = snapshot([quote("TSLA261204C00390000", right="C", strike=390, expiry=expiry, bid=9.0, ask=9.4,
                            delta=0.5, age=10.0)], key="a")
    no_bid = snapshot([quote("TSLA261204C00390000", right="C", strike=390, expiry=expiry, bid=None, ask=9.0,
                             delta=0.5, age=10.0)], key="b")
    leg = er.Leg(OPEN, OPEN + dt.timedelta(minutes=30), 380.0, 388.0)
    result = er.leg_result(leg, "short", entry, no_bid)
    assert result.pnl is None and result.exit_bid is None and "bid" in result.note
    assert er.leg_result(leg, "short", None, no_bid).pnl is None


def test_the_leg_walk_counted_a_move_that_never_reversed():
    flat = [_bar(i, 100.0) for i in range(30)]
    assert er.hindsight_legs(flat) == [] and er.causal_triggers(flat) == []
    assert er.hindsight_legs([]) == [] and er.causal_triggers([]) == []
