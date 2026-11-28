"""W3 (27 Nov 2026): the evening comparison table. One engine (the live ``long_term_exits.decide``), two fill models, the baseline read from the
rules in force at each lot's entry, the effect of each rule printed as (with it) minus (without it), and watch-only arms for what is not live.

THE MISTAKE. The day's comparison of the 10% stop against other stops lived in a script outside the repository (a second copy of the exit rule,
a hard-coded day, a summary that typed "its live 15% stop" on a 10% day), and the repository's own F14 table compared 15% against 20% with a
deciding-bid fill and no floor. Each evening he asked "what changed, and how did it respond". These tests hold the new table to the 27 Nov
figures of the old tester, to the live function, and to the gaps of the research brief (docs/audit/research/evening-table-and-arms-2026-11-27.md).

Each test is named after a way this could have been built wrong. No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib
from types import SimpleNamespace

import pytest

import tbot.research.stop_pair as sp
from tbot.market_calendar import ET, session_for
from tests._evening_arms_support import (
    HALF,
    MON,
    at,
    ea,
    fixture,
    fixture_lots,
    flat,
    friday_dials,
    lot,
    minutes,
    points,
    rows_of,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "research" / "evening_arms.py"
UTC = dt.UTC


def pt(hhmm: str, bid: float, *, age: float = 3.0, carried=None, day: dt.date = MON) -> sp.PathPoint:
    return sp.PathPoint(at(hhmm, day), bid, age, carried)



# ------------------------------------------------------------------------------------------ the tester's own figures
# 27 Nov 2026 (W3 fix round 1, part b): the tester's "his 2 readings" arm is the sibling build's LIVE rule now (``decide`` with the stop's memory): the line 10%, the hard
# line 15%, the second reading on. The first build carried a soft layer of its own (stop 0.15 and a count of two readings under 10%, labelled ``p2_confirm``).
P2_ON = {"long_term_stop_fraction": 0.10, "long_term_stop_second_reading": True, "long_term_stop_hard_fraction": 0.15}
TESTER = {"plain10": ({"long_term_stop_fraction": 0.10}, None), "plain15": ({"long_term_stop_fraction": 0.15}, None),
          "plain20": ({"long_term_stop_fraction": 0.20}, None), "his_2readings": (P2_ON, None)}
REASONS = {"target": "long_term_target", "stop": "long_term_stop", "stop_hard": "long_term_stop", "stop_confirm": "long_term_stop",
           "session_end": "long_term_session_end", "floor": "long_term_profit_floor"}


def _key(lt) -> str:
    return f"{lt.occ_symbol}@{lt.opened_at.astimezone(ET):%H:%M:%S}"


def test_the_table_disagreed_with_the_stop_testers_27_nov_figures():
    """The reproduction fixture: the five real lots of 27 Nov through the new engine, the tester's arms, next fill, before fees. The
    tester's per-lot reason, decision time, deciding bid and fill must come out of ``replay`` (the live ``decide`` plus the tester's fill
    rule), and its four totals: plain 10% -$95, plain 15% -$10, plain 20% -$45, 2 readings +$35. The 2-readings arm is the live rule with
    the engine's memory (part b of fix round 1), not the first build's soft layer: the five lots sell at the same instants and prices."""
    m, data = ea(), fixture()
    lots = fixture_lots()
    assert len(lots) == 5
    for name, (overrides, soft) in TESTER.items():
        total = 0.0
        for lt in lots:
            r = m.replay(lt, overrides=overrides, soft=soft)
            want = data["tester"][_key(lt)]["arms"][name]
            assert r.complete and r.exit is not None, (name, _key(lt), r.why)
            assert r.exit.reason == REASONS[want["reason"]], (name, _key(lt), r.exit.reason, want["reason"])
            assert abs((r.exit.decided_at - dt.datetime.fromisoformat(want["decided_at"])).total_seconds()) < 0.01, (name, _key(lt))
            assert r.exit.decided_bid == pytest.approx(want["decided_bid"]), (name, _key(lt))
            assert r.exit.fill_next == pytest.approx(want["fill_next"]), (name, _key(lt))
            assert r.gross(lt, "next") == pytest.approx(want["net_next"], abs=0.005), (name, _key(lt))
            assert r.gross(lt, "same") == pytest.approx(want["net_same"], abs=0.005), (name, _key(lt))
            total += r.gross(lt, "next")
        assert total == pytest.approx(data["tester_totals"][name]["net"], abs=0.005), (name, total)
    assert [data["tester_totals"][n]["net"] for n in TESTER] == [-95.0, -10.0, -45.0, 35.0]


def test_the_real_record_of_27_nov_was_not_the_lives_replay():
    """The model check on the real lots: LIVE (the dials of each lot's own entry, the 10% stop) replays the bot's own exit reason on every lot
    the bot sold itself (the hand-sold 425 call is named, not judged)."""
    m = ea()
    rows = rows_of(fixture_lots())
    checked = [r for r in rows if not r.lot.hand_sale]
    assert len(rows) == 5 and len(checked) == 4
    assert all(r.model_ok for r in checked), [(r.lot.occ_symbol, r.arms["LIVE"].replay.exit.reason, r.lot.reason) for r in checked]
    assert [r for r in rows if r.lot.hand_sale] and all(r.model_ok is None for r in rows if r.lot.hand_sale)
    day = m.build_day(HALF, [r.lot for r in rows], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    assert not any("does not match" in line for line in m.render_lines(day))


# ------------------------------------------------------------------------------------------ one engine, the live function
def test_an_arm_of_a_live_rule_used_its_own_copy_of_the_rule(monkeypatch):
    """The exit decision is the live function. With ``decide`` replaced by one that never sells, no plain arm ever exits."""
    from tbot.paper_trading.risk import long_term_exits as lte
    from tbot.risk.exits import ExitDecision, ExitReason

    m = ea()
    calls = []

    def never(**kw):
        calls.append(kw)
        return ExitDecision(ExitReason.HOLD, "stub")

    monkeypatch.setattr(lte, "decide", never)
    lt = lot(held=points(("10:01", 6.0), ("10:02", 5.0)), after=flat(5.0, "10:03", "15:45"))
    r = m.replay(lt, overrides={"long_term_stop_fraction": 0.10})
    assert calls and r.exit is None and not r.complete
    assert {"now", "entry_price", "config", "floor_peak", "profile", "close_before_end_min"} <= set(calls[0])


def test_a_real_net_after_fees_was_paired_with_a_replay_before_fees():
    """An arm's dollars are after the lot's own recorded fee, and the text says so beside the real record's "after fees"."""
    m = ea()
    lt = lot(held=points(("10:01", 7.0)), after=flat(7.0, "10:02", "15:45"), fees=0.13, net=-100.13)
    r = m.replay(lt)
    assert r.gross(lt, "next") == pytest.approx(-100.0) and r.dollars(lt, "next") == pytest.approx(-100.13)
    day = m.build_day(MON, [lt], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    text = "\n".join(m.render_lines(day))
    assert "after the lot's real fee" in text and "after fees" in text
    assert "recorded" in text.lower()


def test_two_fill_models_were_mixed_in_one_pair():
    """A decision at 7.2 with the next reading at 7.0 fills at 7.0 (next) or 7.2 (same). The effect of an arm against LIVE is computed with
    ONE model on both sides; the two figures differ and each equals its own model's difference."""
    m = ea()
    # falls 1% a minute to -10% at 10:09 (7.2); the next reading is 7.0 (LIVE's two fills differ); then 6.9, and 6.5 crosses the 15% line (6.8): its next is 6.4
    held = minutes("10:01", "10:20", lambda i: 8.0 - 0.1 * i if i <= 8 else {9: 7.0, 10: 6.9, 11: 6.5}.get(i, 6.4))
    after = minutes("10:21", "15:45", lambda i: 5.0)
    lt = lot(held=held, after=after, dials=friday_dials())           # the rules before RL's Monday row: ONE reading sells at -10% (on Monday the second reading sells)
    rows = [m.evaluate_lot(lt)]
    nxt, same = m.effect(rows, "REF15", "next"), m.effect(rows, "REF15", "same")
    live, ref = rows[0].arms["LIVE"], rows[0].arms["REF15"]
    assert nxt.total == pytest.approx(ref.dollars(lt, "next") - live.dollars(lt, "next"))
    assert same.total == pytest.approx(ref.dollars(lt, "same") - live.dollars(lt, "same"))
    assert nxt.total != same.total


# ------------------------------------------------------------------------------------------ the calendar
def test_the_replay_sold_after_the_half_day_flatten():
    """Fri 27 Nov closes at 13:00: the same-day sale is at 12:40, not 15:40."""
    m = ea()
    lt = lot(day=HALF, held=minutes("10:01", "12:45", lambda i: 8.0, day=HALF), after=(), opened="10:00", closed="12:46")
    r = m.replay(lt)
    assert r.complete and r.exit.reason == "long_term_session_end" and r.exit.decided_at == at("12:40", HALF), r.exit


def _release_eve():
    from tbot.risk.exits import ExitRules, event_aware_rules

    d = dt.date(2026, 11, 30)
    while d < dt.date(2027, 3, 1):
        s = session_for(d)
        if s is not None and event_aware_rules(s.open, ExitRules(), None).close_before_end_min != ExitRules().close_before_end_min:
            return d, event_aware_rules(s.open, ExitRules(), None).close_before_end_min
        d += dt.timedelta(days=1)
    raise AssertionError("no release eve in the calendar window")


def test_the_replay_sold_at_1540_on_a_release_eve():
    """The day before a Tesla release flattens 30 minutes before the close (the engine's release-aware window), not 20."""
    m = ea()
    day, minutes_before = _release_eve()
    close = session_for(day).close
    flatten = close - dt.timedelta(minutes=minutes_before)
    held = minutes("10:01", "15:50", lambda i: 8.0, day=day)
    lt = lot(day=day, held=held, after=(), opened="10:00", closed="15:55")
    r = m.replay(lt)
    assert r.complete and r.exit.reason == "long_term_session_end" and r.exit.decided_at.astimezone(ET) == flatten.astimezone(ET), (r.exit, flatten)


# ------------------------------------------------------------------------------------------ the path
def test_an_incomplete_path_was_marked_at_its_last_bid():
    """A path that ends at 11:53 with no decision is left out of EVERY arm (never read as the lot's sale), with the reason, and counted."""
    m = ea()
    lt = lot(held=points(("10:01", 7.9), ("10:30", 7.8)), after=points(("11:00", 7.7), ("11:53", 7.8)))
    row = m.evaluate_lot(lt)
    assert not row.included and "ends before the same-day sale" in row.left_out_why and "11:53" in row.left_out_why
    day = m.build_day(MON, [lt], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    assert len(day.left_out) == 1 and m.totals(day.rows, "LIVE", "next").lots == 0
    assert "left out" in "\n".join(m.render_lines(day))


def test_a_lot_with_no_held_path_was_replayed_from_the_book_alone():
    """A path that starts more than 180 s after the fill (or has no held reading at all) is not a replay of the hold."""
    m = ea()
    late = lot(held=(), after=points(("10:45", 6.9), ("15:40", 7.0)), opened="10:00", closed="10:12")
    row = m.evaluate_lot(late)
    assert not row.included and "starts 45 min after the fill" in row.left_out_why and "10:45:00 ET" in row.left_out_why
    ok = lot(held=(sp.PathPoint(at("10:03:00"), 7.9, 3.0),), after=flat(7.9, "10:04", "15:45"), opened="10:00")
    tight = lot(held=(sp.PathPoint(at("10:03:01"), 7.9, 3.0),), after=flat(7.9, "10:04", "15:45"), opened="10:00")
    assert m.evaluate_lot(ok).included and not m.evaluate_lot(tight).included


def test_a_stale_or_carried_bid_triggered_an_arm():
    """A bid older than 30 s, a carried copy and a one-sided quote never trigger an arm; the walk reads the next fresh reading."""
    m = ea()
    held = (pt("10:01", 7.9), pt("10:02", 6.0, age=45.0), pt("10:03", 6.0, carried=True), pt("10:04", 0.0), sp.PathPoint(at("10:05"), 6.0, None))
    lt = lot(held=held, after=flat(7.9, "10:06", "15:45"))
    r = m.replay(lt)
    assert r.complete and r.exit.reason == "long_term_session_end", r.exit


def test_a_hole_in_the_path_was_not_said():
    """A lot's row prints its largest hole, and the day prints a sensitivity total without the lots whose hole is over 300 s."""
    m = ea()
    held = (*minutes("10:01", "10:10", lambda i: 8.0), *minutes("10:31", "10:40", lambda i: 8.0))
    lt = lot(held=held, after=flat(8.0, "10:41", "15:45"))
    r = m.replay(lt)
    assert r.largest_hole_s == pytest.approx(21 * 60 - 0.0, abs=61) and r.largest_hole_s > 1200
    day = m.build_day(MON, [lt], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    text = "\n".join(m.render_lines(day))
    assert "largest hole" in text and "without lots with a hole over 300 s" in text


def test_the_floor_memory_survived_a_restart_in_the_live_arm():
    """The engine forgets which lots were armed when it restarts. LIVE resets the floor's peak at each ``process start`` inside the hold, and
    the lot is flagged; without the restart the same path sells at the floor."""
    m = ea()
    held = (*minutes("10:01", "10:58", lambda i: 8.9), *minutes("11:01", "11:30", lambda i: 8.3))       # +11% arms, then +3.75%
    after = flat(8.3, "11:31", "15:45")
    plain = lot(held=held, after=after)
    restarted = lot(held=held, after=after, restarts=(at("11:00"),))
    assert m.replay(plain).exit.reason == "long_term_profit_floor"
    r = m.replay(restarted)
    assert r.exit.reason == "long_term_session_end" and r.spans_restart and r.restart_resets == 1


# ------------------------------------------------------------------------------------------ the lots
def test_a_hand_sold_lot_was_judged_without_a_label():
    """A lot he sold by hand is replaced by the rule's exit in every arm, labelled, and every total is printed for all lots AND for the lots
    the bot sold itself."""
    m = ea()
    hand = lot(held=minutes("10:01", "10:30", lambda i: 8.0 - 0.1 * i), after=flat(5.0, "10:31", "15:45"), reason="operator_manual", net=14.0)
    own = lot(held=flat(8.0, "10:01", "15:45"), after=(), reason="long_term_session_end", opened="10:05", closed="15:41", occ="TSLA261218P00355000")
    day = m.build_day(MON, [hand, own], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    text = "\n".join(m.render_lines(day))
    assert "by hand (the rule's exit replaces it)" in text and "for all lots" in text and "for lots the bot sold itself" in text
    assert m.totals(day.rows, "LIVE", "next", hand="all").lots == 2 and m.totals(day.rows, "LIVE", "next", hand="rule").lots == 1


def test_the_live_arm_replay_gave_another_exit_than_the_bot():
    """A lot the bot sold at its target that the replay stops out names the lot and says the replay does not match the bot."""
    m = ea()
    lt = lot(held=minutes("10:01", "10:20", lambda i: 8.0 - 0.1 * i), after=flat(5.0, "10:21", "15:45"), reason="long_term_target", net=120.0)
    row = m.evaluate_lot(lt)
    assert row.model_ok is False
    day = m.build_day(MON, [lt], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    text = "\n".join(m.render_lines(day))
    assert "does not match the bot on 1 lot(s)" in text and lt.occ_symbol in text


def test_a_two_contract_lot_was_counted_as_one():
    m = ea()
    lt = lot(held=points(("10:01", 7.0)), after=flat(7.0, "10:02", "15:45"), qty=2, fees=0.26)
    r = m.replay(lt)
    assert r.gross(lt, "next") == pytest.approx(-200.0) and r.dollars(lt, "next") == pytest.approx(-200.26)


def test_a_day_with_no_lot_counted_as_a_judged_session():
    m = ea()
    day = m.build_day(MON, [], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    assert "No closed `long_term` lot today: nothing to replay." in m.render_lines(day)
    assert m.totals(day.rows, "LIVE", "next").sessions == 0 and not m.counted_days(day.rows)


def test_the_table_was_dated_by_the_utc_day():
    """A lot closed at 21:30 ET on a Monday is Monday's, though its UTC date is Tuesday."""
    m = ea()
    stamp = dt.datetime(2026, 11, 30, 21, 30, tzinfo=ET)
    assert stamp.astimezone(UTC).date() == dt.date(2026, 12, 1) and m.eastern_day(stamp) == dt.date(2026, 11, 30)
    assert m.eastern_day(stamp.astimezone(UTC)) == dt.date(2026, 11, 30)
    with pytest.raises(ValueError):
        m.eastern_day(dt.datetime(2026, 11, 30, 21, 30))


# ------------------------------------------------------------------------------------------ labels, the baseline, versions
def test_the_table_named_a_live_stop_the_bot_did_not_run():
    """The live stop is read from three places that must agree (the lot's entry record, the dials, the settings). A disagreement prints
    LABEL CONFLICT and no arm is called live that day."""
    m = ea()
    lt = lot(held=flat(8.0), after=())
    ok = m.build_day(MON, [lt], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15}, entry_stops={lt.occ_symbol: 0.10})
    assert ok.label_conflict is None and "LABEL CONFLICT" not in "\n".join(m.render_lines(ok))
    bad = m.build_day(MON, [lt], settings={"long_term_stop_fraction": 0.15, "long_term_take_profit_fraction": 0.15}, entry_stops={lt.occ_symbol: 0.10})
    text = "\n".join(m.render_lines(bad))
    assert bad.label_conflict and "LABEL CONFLICT" in text and "0.15" in text and "0.1" in text
    assert "LIVE" not in " ".join(line for line in text.splitlines() if line.startswith("| `")), "no arm is called live on a conflicted day"


def test_the_baseline_was_a_typed_flag_and_not_the_rules_in_force():
    """Each lot's LIVE arm uses the dials of its OWN entry instant: a lot entered on 25 Nov ran the 15% stop, one entered on 27 Nov the 10% stop with ONE
    reading, one entered on 30 Nov the 10% stop with the second reading (the sibling build RL's row: it sells at the second reading under the line)."""
    m = ea()
    old_day = dt.date(2026, 11, 25)

    def fall(i):
        return 8.0 - 0.05 * i                                        # -0.05 a minute: -10% at i=16, -15% at i=24

    old = lot(day=old_day, held=minutes("10:01", "10:40", fall, day=old_day), after=flat(5.0, "10:41", "15:45", day=old_day), opened="10:00", closed="10:30")
    fri = lot(day=HALF, held=minutes("10:01", "10:40", fall, day=HALF), after=flat(5.0, "10:41", "12:39", day=HALF), opened="10:00", closed="10:30")
    mon = lot(held=minutes("10:01", "10:40", fall), after=flat(5.0, "10:41", "15:45"), opened="10:00", closed="10:30")
    ro, rf, rm = m.replay(old), m.replay(fri), m.replay(mon)
    assert ro.exit.decided_bid == pytest.approx(6.8) and rf.exit.decided_bid == pytest.approx(7.2), (ro.exit, rf.exit)
    assert rm.exit.decided_bid == pytest.approx(7.15), "the Monday row sells at the SECOND reading under the line (7.20 is the first, 7.15 the second)"
    assert rm.exit.decided_at == at("10:18") and rf.exit.decided_at == at("10:17", HALF)


def test_the_effect_of_a_rule_flipped_sign_at_its_go_live():
    """The effect of R is (with R) minus (without R), whichever side is live. P2 not live: the P2 arm minus LIVE. P2 live (its dial keys in the
    entry's dials): LIVE minus the arm with P2 switched off. The sign of 'helps' does not change at the go-live."""
    m = ea()
    from dataclasses import replace

    held = minutes("10:01", "10:20", lambda i: 8.0 - 0.1 * i)
    after = minutes("10:21", "15:45", lambda i: 8.0)                    # recovers fully
    lt = lot(held=held, after=after, dials=friday_dials())           # before the go-live: the dials of Fri 27 Nov pin the second reading off
    row = m.evaluate_lot(lt)
    p2, live = row.arms["P2"], row.arms["LIVE"]
    assert p2.label.startswith("with P2") and row.p2_live is False
    before = m.effect([row], "P2", "next")
    assert before.live_side == "without P2" and before.total == pytest.approx(p2.dollars(lt, "next") - live.dollars(lt, "next"))
    live_lot = lot(held=held, after=after)                              # Mon 30 Nov: RL's row (second reading on, stop 0.10, hard line 0.15) by its own entry instant
    assert live_lot.dials.values["long_term_stop_second_reading"] is True
    row2 = m.evaluate_lot(live_lot)
    after_go = m.effect([row2], "P2", "next")
    assert row2.p2_live is True and after_go.live_side == "with P2" and row2.arms["P2"].label.startswith("without P2")
    assert after_go.total == pytest.approx(row2.arms["LIVE"].dollars(live_lot, "next") - row2.arms["P2"].dollars(live_lot, "next"))


def test_an_arm_definition_changed_and_its_count_did_not_restart(monkeypatch):
    """The arm definitions have a version (a hash of the rules and constants). It heads the section and the JSON, and a changed version is
    said, with the judged count restarting from that day."""
    m = ea()
    v = m.arms_version()
    assert v.startswith("wa") and v in "\n".join(m.render_lines(m.build_day(MON, [], settings={"long_term_stop_fraction": 0.10})))
    monkeypatch.setattr(m, "P2_STOP_FRACTION", 0.12)
    assert m.arms_version() != v
    day = m.build_day(MON, [], settings={"long_term_stop_fraction": 0.10}, previous_version=v)
    assert day.version_changed and "ARMS VERSION CHANGED" in "\n".join(m.render_lines(day))
    assert m.to_json(day)["version"] == m.arms_version()


# ------------------------------------------------------------------------------------------ P2 and P4 (soft layers on the live function)
def _fall_to(bid_low: float, n: int = 12):
    return minutes("10:01", "10:30", lambda i: 8.0 - (8.0 - bid_low) * min(i, n) / n)


def test_p2_sold_at_the_second_reading_under_the_line():
    """P2: the live rule. The SECOND fresh reading in a row at or under -10% sells (reason ``long_term_stop``, the label the bot records); a recovery above -10%
    resets the count; -15% sells at once. The first build labelled this ``p2_confirm`` and the table then read every such sale as a lot the bot did not sell."""
    m = ea()
    path = (pt("10:01", 7.9), pt("10:02", 7.2), pt("10:03", 7.9), pt("10:04", 7.2), pt("10:05", 7.1), *flat(7.0, "10:06", "15:45"))
    r = m.replay(lot(held=path[:5], after=path[5:]), overrides=dict(m.P2_ON_OVERRIDES))
    assert r.exit.reason == "long_term_stop" and r.exit.decided_at == at("10:05") and r.exit.decided_bid == 7.1
    hard = m.replay(lot(held=(pt("10:01", 7.9), pt("10:02", 6.8)), after=flat(6.5, "10:03", "15:45")), overrides=dict(m.P2_ON_OVERRIDES))
    assert hard.exit.reason == "long_term_stop" and hard.exit.decided_at == at("10:02")


def _p4_lot(spot_now: float, *, side_occ="TSLA261218C00420000", entry_bid=7.70, delta=0.30, entry_spot=390.0, bid=7.15, spots=None, **kw):
    held = (pt("10:01", 7.9), pt("10:05", bid))
    after = flat(bid, "10:06", "15:45")
    return lot(held=held, after=after, occ=side_occ, entry_bid=entry_bid, delta=delta, entry_spot=entry_spot,
               spots=spots if spots is not None else {at("10:01"): 390.0, at("10:05"): spot_now}, **kw)


def test_the_stock_confirmed_arm_sold_a_dip_the_stock_did_not_explain():
    """P4 (watch-only), a call: at -10.6% the drop is $0.55 from the entry bid; the stock fell $0.50 (explains $0.15): hold. The stock fell
    $1.20 (explains $0.36, at least half of the drop): sell."""
    m = ea()
    held = m.replay(_p4_lot(389.5), overrides={"long_term_stop_fraction": 0.15}, soft="p4")
    sold = m.replay(_p4_lot(388.8), overrides={"long_term_stop_fraction": 0.15}, soft="p4")
    assert held.exit.reason == "long_term_session_end" and sold.exit.reason == "p4_soft" and sold.exit.decided_at == at("10:05")


def test_the_stock_confirmed_arm_used_the_calls_sign_for_a_put():
    """For a put the stock moves AGAINST the lot when it rises: +$1.20 explains the drop, -$1.20 does not."""
    m = ea()
    put = "TSLA261218P00355000"
    sold = m.replay(_p4_lot(391.2, side_occ=put, delta=-0.30), overrides={"long_term_stop_fraction": 0.15}, soft="p4")
    held = m.replay(_p4_lot(388.8, side_occ=put, delta=-0.30), overrides={"long_term_stop_fraction": 0.15}, soft="p4")
    assert sold.exit.reason == "p4_soft" and held.exit.reason == "long_term_session_end"


def test_an_unknown_input_held_the_lot_past_the_live_stop():
    """An unknown spot, delta or entry bid SELLS (as the live rule would), never holds."""
    m = ea()
    for kw in ({"spots": {at("10:01"): 390.0}}, {"delta": None}, {"entry_spot": None}):
        lt = _p4_lot(389.9, **kw)
        r = m.replay(lt, overrides={"long_term_stop_fraction": 0.15}, soft="p4")
        assert r.exit.reason == "p4_soft_unknown" and r.exit.decided_at == at("10:05"), kw
    lt = _p4_lot(389.9)
    object.__setattr__(lt, "entry_bid", None)
    assert m.replay(lt, overrides={"long_term_stop_fraction": 0.15}, soft="p4").exit.reason == "p4_soft_unknown"


def test_a_lot_bought_under_its_own_stop_line_was_held_past_the_hard_line():
    """Paid 8.00 at an entry bid of 7.10 (already -11% at the bid): the soft zone has no drop to explain (hold); -15% sells at once."""
    m = ea()
    soft = m.replay(_p4_lot(389.9, entry_bid=7.10), overrides={"long_term_stop_fraction": 0.15}, soft="p4")
    assert soft.exit.reason == "long_term_session_end"
    deep = lot(held=(pt("10:01", 7.9), pt("10:05", 6.7)), after=flat(6.7, "10:06", "15:45"), entry_bid=7.10, spots={at("10:05"): 390.0})
    assert m.replay(deep, overrides={"long_term_stop_fraction": 0.15}, soft="p4").exit.reason == "long_term_stop"


def _chain(snapshot, recorded, spot=390.0, age=2, measured=True):
    m = ea()
    return m.ChainRow(dt.datetime.fromisoformat(snapshot), dt.datetime.fromisoformat(recorded), spot, age, measured)


def test_the_stock_confirmed_arm_used_a_spot_from_after_the_decision():
    """The spot of a cycle is the chain row THE CYCLE wrote: recorded within a cycle after the cycle clock. A row recorded 90 s later is a later
    cycle's; a row recorded before the cycle is an earlier one's."""
    m = ea()
    cycle = dt.datetime(2026, 11, 30, 15, 0, 0, tzinfo=UTC)
    f = m.cycle_spots_from_rows([_chain("2026-11-30T14:59:58+00:00", "2026-11-30T15:00:03+00:00", spot=391.0),
                                 _chain("2026-11-30T15:00:58+00:00", "2026-11-30T15:01:30+00:00", spot=392.0),
                                 _chain("2026-11-30T14:58:58+00:00", "2026-11-30T14:59:03+00:00", spot=389.0)])
    assert f(cycle) == 391.0
    assert f(cycle + dt.timedelta(minutes=2)) is None


def test_a_reused_snapshot_spot_was_read_as_this_cycles_price():
    """A row whose own data age is over 30 s, or whose age was not measured, is not this cycle's price: unknown. A row written late for an
    older snapshot (recorded 6 minutes after its stamp) is not either."""
    m = ea()
    cycle = dt.datetime(2026, 11, 30, 15, 0, 0, tzinfo=UTC)
    old = m.cycle_spots_from_rows([_chain("2026-11-30T14:59:58+00:00", "2026-11-30T15:00:03+00:00", age=45)])
    unmeasured = m.cycle_spots_from_rows([_chain("2026-11-30T14:59:58+00:00", "2026-11-30T15:00:03+00:00", measured=False)])
    late = m.cycle_spots_from_rows([_chain("2026-11-30T14:53:00+00:00", "2026-11-30T15:00:03+00:00")])
    assert old(cycle) is None and unmeasured(cycle) is None and late(cycle) is None


def test_the_stock_move_was_measured_from_the_bar_after_the_entry():
    """The module takes the entry's spot from the entry record only: it has no bar loader, so a bar stamped at the entry minute (its close comes
    up to 59 s after the buy) cannot stand for the price at the decision."""
    src = MODULE.read_text()
    assert "load_final_bars" not in src and "final_bars" not in src and "Bar(" not in src


# ------------------------------------------------------------------------------------------ the entry arm
def test_the_entry_cutoff_was_a_typed_clock():
    m = ea()
    for day in (MON, HALF):
        assert m.cutoff_at(day) == session_for(day).open + dt.timedelta(minutes=20)
    assert "09:50" not in MODULE.read_text() and "9, 50" not in MODULE.read_text()


def test_a_buy_decided_before_the_cutoff_and_filled_after_was_kept():
    """The cutoff is judged on the DECISION (the entry order's first event), not on the fill: decided 09:49:50 and filled 09:50:10 is removed;
    decided 09:50:10 is kept."""
    m = ea()
    held = flat(8.0, "09:51", "15:45")
    before = lot(held=held, opened="09:50:10", decided="09:49:50", dials=friday_dials())     # the rules before RL's row: the cutoff is not live
    after = lot(held=held, opened="09:50:30", decided="09:50:10", dials=friday_dials())
    assert m.evaluate_lot(before).arms["CUTOFF"].removed is True
    assert m.evaluate_lot(after).arms["CUTOFF"].removed is False


def test_a_removed_lot_kept_its_fee():
    """A lot the cutoff removes is $0 in that arm: no gain, no loss, no fee."""
    m = ea()
    lt = lot(held=flat(8.0, "09:41", "15:45"), opened="09:40", decided="09:39:50", fees=0.13, dials=friday_dials())
    arm = m.evaluate_lot(lt).arms["CUTOFF"]
    assert arm.removed and arm.dollars(lt, "next") == 0.0 and arm.dollars(lt, "same") == 0.0


def test_the_entry_arm_added_a_lot_it_never_saw():
    """With the cutoff not live (case B) the arm only REMOVES real lots: it holds no lot the bot did not hold, and the count of candidates
    the freed room might have bought is printed as a count, never as dollars."""
    m = ea()
    early = lot(held=flat(8.0, "09:41", "15:45"), opened="09:40", decided="09:39:50")
    later = lot(held=flat(8.0, "10:11", "15:45"), opened="10:10", decided="10:09:50", occ="TSLA261218P00355000")
    day = m.build_day(MON, [early, later], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15}, slot_refusals=19)
    assert [r.lot.occ_symbol for r in day.rows] == [early.occ_symbol, later.occ_symbol]
    text = "\n".join(m.render_lines(day))
    assert "19 candidate" in text and "never dollars" in text
    unread = m.build_day(MON, [early], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15}, slot_refusals=None)
    assert "not read" in "\n".join(m.render_lines(unread))


def _cutoff_live(lt):
    from dataclasses import replace

    m = ea()
    return m, replace(lt, dials=replace(lt.dials, values={**lt.dials.values, "long_term_first_entry_min": 20.0}))


def test_the_0931_arm_read_as_equal_to_live_when_no_candidate_row_was_recorded():
    """With the 09:50 cutoff live and no record of the candidates it refused, the 09:31 arm is not computable: it says so and gives no effect.
    It never reads as 'equal to live'."""
    lt = lot(held=flat(8.0, "10:11", "15:45"), opened="10:10", decided="10:09:50")
    m, live_lot = _cutoff_live(lt)
    row = m.evaluate_lot(live_lot)
    arm = row.arms["CUTOFF"]
    assert row.cutoff_live is True and arm.not_computable and "no record of the candidates" in arm.not_computable
    eff = m.effect([row], "CUTOFF", "next")
    assert eff.computable is False and eff.total is None
    day = m.build_day(MON, [live_lot], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})
    assert "not computable" in "\n".join(m.render_lines(day))


def test_a_book_only_lot_was_shown_as_a_held_lot():
    """With a record, the added lot is priced on the option book alone and every line says so, with the known bias of a book-only replay."""
    lt = lot(held=flat(8.0, "10:11", "15:45"), opened="10:10", decided="10:09:50")
    m, live_lot = _cutoff_live(lt)
    candidate = lot(held=(), after=flat(7.0, "09:52", "15:45"), opened="09:51", decided="09:50:50", occ="TSLA261218P00355000", modelled=True)
    day = m.build_day(MON, [live_lot], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15},
                      cutoff_candidates=[candidate])
    text = "\n".join(m.render_lines(day))
    assert "modelled (book path only)" in text and "$395" in text
    assert any(r.lot.modelled for r in day.rows) and all(r.arms["CUTOFF"].not_computable is None for r in day.rows if not r.lot.modelled)


def test_an_arm_that_held_longer_kept_every_later_entry_without_a_word():
    """An arm that holds a lot longer would have blocked later real entries (R22: the opposite side; R15: more than the open slots). The count
    is printed per arm, with no dollars."""
    m = ea()
    call = lot(held=minutes("10:01", "10:10", lambda i: 8.0 - 0.1 * i), after=flat(7.0, "10:11", "15:45"), opened="10:00", closed="10:10")
    put = lot(held=flat(8.0, "10:31", "15:45"), opened="10:30", decided="10:29:50", occ="TSLA261218P00355000")
    rows = [m.evaluate_lot(call), m.evaluate_lot(put)]
    limits = m.Limits(max_open=5, capital=2000.0)
    assert m.blocked_later_entries(rows, "LIVE", "next", limits) == 0
    assert m.blocked_later_entries(rows, "REF20", "next", limits) >= 1
    text = "\n".join(m.render_lines(m.build_day(MON, [call, put], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15})))
    assert "would have blocked" in text


# ------------------------------------------------------------------------------------------ the numbers over days
def _paired(day: dt.date, n: int, live: float, arm: float, *, live_same=None, arm_same=None, hand=False):
    m = ea()
    t0 = dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET)
    return m.PairedLot(day=day, opened_at=t0, closed_at=t0 + dt.timedelta(minutes=20 + n), live_next=live, arm_next=arm,
                       live_same=live if live_same is None else live_same, arm_same=arm if arm_same is None else arm_same, hand_sale=hand)


def _series(n_days: int, per_day: float, *, start=dt.date(2026, 11, 30), noise=lambda i: 0.0, live=0.0, same_sign=1.0, worst=None):
    days, out, d, i = [], [], start, 0
    while len(days) < n_days:
        if d.weekday() < 5:
            days.append(d)
            diff = per_day + noise(i)
            out.append(_paired(d, i, live, live + diff, arm_same=live + same_sign * diff))
            i += 1
        d += dt.timedelta(days=1)
    return days, out


def _family(lots_by_effect, days, **kw):
    m = ea()
    return m.judge_family(lots_by_effect, clean_days=set(days), **kw)


def _slot_lot(day: dt.date, slot: int, diff: float):
    """A paired lot in the ``slot``-th ninety-minute slot of the day (10:00, 11:30, 13:00): three of them never overlap."""
    m = ea()
    t0 = dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET) + dt.timedelta(minutes=90 * slot)
    return m.PairedLot(day=day, opened_at=t0, closed_at=t0 + dt.timedelta(minutes=40), live_next=0.0, arm_next=diff, live_same=0.0, arm_same=diff, hand_sale=False)


def test_a_proposal_was_made_before_30_windows_and_15_sessions():
    """Each of the two conditions is broken ALONE: 20 clean sessions with one window a day (20 windows, under 30) and 12 clean sessions with three
    windows a day (36 windows, but under 15 sessions) are both 'not read yet'. A read needs 30 windows AND 15 sessions."""
    days, lots = _series(20, 40.0, noise=lambda i: (-1) ** i * 3.0)
    j = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)
    assert j["P2"].verdict == "not read yet" and j["P2"].sessions == 20 and j["P2"].windows == 20
    days2, _ = _series(12, 40.0)
    many = [_slot_lot(d, k, 40.0 + (-1) ** (i + k) * 3.0) for i, d in enumerate(days2) for k in range(3)]
    j2 = _family({"P2": many, "CUTOFF": many, "P4": many}, days2)
    assert j2["P2"].verdict == "not read yet" and j2["P2"].windows == 36 and j2["P2"].sessions == 12
    # both met: the family is READ (the verdict is no longer 'not read yet')
    days3, _ = _series(16, 40.0)
    enough = [_slot_lot(d, k, 40.0 + (-1) ** (i + k) * 3.0) for i, d in enumerate(days3) for k in range(2)]
    j3 = _family({"P2": enough, "CUTOFF": enough, "P4": enough}, days3)
    assert j3["P2"].windows == 32 and j3["P2"].sessions == 16 and j3["P2"].verdict != "not read yet"


def test_a_row_recorded_after_the_window_was_this_cycles_price():
    """Only a row recorded within SPOT_WINDOW_S (30 s) after the cycle clock is that cycle's price: at 25 s it is, at 40 s it is the next cycle's."""
    m = ea()
    cycle = dt.datetime(2026, 11, 30, 15, 0, 0, tzinfo=UTC)
    inside = m.cycle_spots_from_rows([_chain("2026-11-30T15:00:20+00:00", "2026-11-30T15:00:25+00:00", spot=391.0)])
    outside = m.cycle_spots_from_rows([_chain("2026-11-30T15:00:35+00:00", "2026-11-30T15:00:40+00:00", spot=392.0)])
    assert inside(cycle) == 391.0 and outside(cycle) is None


def test_the_judging_read_pooled_in_sample_days():
    """Days before Mon 30 Nov are in-sample history and never counted."""
    days, lots = _series(40, 40.0, start=dt.date(2026, 11, 2))
    j = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)
    counted = [x for x in lots if x.day >= dt.date(2026, 11, 30)]
    assert j["P2"].windows == len(counted)
    assert j["P2"].windows < 40


def test_a_degraded_session_counted_in_the_family_read():
    days, lots = _series(40, 40.0, noise=lambda i: (-1) ** i * 5.0)
    everything = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)
    fewer = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days[2:])
    assert everything["P2"].sessions == 40 and fewer["P2"].sessions == 38
    assert fewer["P2"].excluded_sessions == 2


def test_a_clean_series_passed_and_the_reverse_hurt():
    days, lots = _series(40, 30.0, noise=lambda i: (-1) ** i * 10.0)
    _, flat_lots = _series(40, 0.0, noise=lambda i: (-1) ** i * 10.0)
    j = _family({"P2": lots, "CUTOFF": flat_lots, "P4": flat_lots}, days)
    assert j["P2"].verdict == "helps" and j["P2"].read == 1 and all(ok for ok, _ in j["P2"].conditions.values()), j["P2"].conditions
    assert j["CUTOFF"].verdict == "no pass"
    days_b, bad = _series(40, -30.0, noise=lambda i: (-1) ** i * 10.0)
    assert _family({"P2": bad, "CUTOFF": flat_lots, "P4": flat_lots}, days_b)["P2"].verdict == "hurts"


def test_an_arm_that_beat_live_on_money_but_not_losses_was_proposed():
    """+$30 a window on average, but one lot of the arm lost $400 where LIVE lost nothing: the money passes, the losses do not."""
    days, lots = _series(40, 30.0, noise=lambda i: (-1) ** i * 10.0)
    worst = _paired(days[5], 77, 0.0, -400.0)
    j = _family({"P2": [*lots, worst], "CUTOFF": lots, "P4": lots}, days)
    assert j["P2"].verdict == "no pass" and j["P2"].conditions["b"][0] is False and "worst lot" in j["P2"].conditions["b"][1]


def test_a_family_read_carried_by_his_hand_sells_was_proposed():
    """Every day one lot the bot sold ($1 worse with the arm) and one lot HE sold by hand (+$10): the total, the losses, the worst lot and day, the
    halves and the one-lot-out check all hold, so only the last condition (the effect on the lots the rules sold) can refuse it, and it does."""
    m = ea()
    days = _series(40, 0.0)[0]

    def lot_in_slot(day, slot, live, arm, hand):
        t0 = dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET) + dt.timedelta(minutes=90 * slot)
        return m.PairedLot(day=day, opened_at=t0, closed_at=t0 + dt.timedelta(minutes=40), live_next=live, arm_next=arm, live_same=live, arm_same=arm,
                           hand_sale=hand)

    lots = []
    for i, d in enumerate(days):
        lots.append(lot_in_slot(d, 0, 20.0, 19.0, False))
        lots.append(lot_in_slot(d, 1, 0.0, 10.0 + (-1) ** i * 2.0, True))
    j = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)
    cond = j["P2"].conditions
    assert all(cond[k][0] for k in "abcde"), cond
    assert cond["f"][0] is False and "not sold by hand" in cond["f"][1] and j["P2"].verdict == "no pass"


def _enough(days, diff=40.0, per_day=2):
    """``per_day`` non-overlapping paired lots a day on each of ``days`` (the effect ``diff`` with a noise that differs from session to session: a series
    whose sessions all sum to the same figure has a standard error of 0 and no p-value)."""
    return [_slot_lot(d, k, diff + ((i * 7 + k * 3) % 11 - 5) * 2.0) for i, d in enumerate(days) for k in range(per_day)]


def test_the_cutoff_effect_of_the_refused_candidates_was_zeroed_in_the_judging():
    """Once the cutoff is live, a candidate it refused is a lot the bot never bought: WITHOUT the rule it would have made +$100, WITH it $0, so the
    rule's effect on it is -$100. ``paired_lots`` wrote both sides as 0 (every real lot reads the same on both sides), so the judging read of the
    cutoff was always 0, its standard error 0 and it was never judged."""
    m = ea()
    _, real = _cutoff_live(lot(held=flat(8.0, "10:11", "15:45"), opened="10:10", decided="10:09:50"))
    _, cand = _cutoff_live(lot(held=(), after=flat(9.0, "09:52", "15:45"), opened="09:51", decided="09:50:50", occ="TSLA261218P00355000", modelled=True))
    day = m.build_day(MON, [real], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15}, cutoff_candidates=[cand])
    eff = m.effect(day.rows, "CUTOFF", "next")
    assert eff.computable and eff.total is not None and eff.total < -50.0, eff
    paired = m.paired_lots(day.rows, "CUTOFF")
    assert sum(x.arm_next - x.live_next for x in paired) == pytest.approx(eff.total, abs=0.01)
    assert sum(x.arm_same - x.live_same for x in paired) < -50.0
    modelled = [x for x in paired if x.opened_at == cand.opened_at]
    assert len(modelled) == 1 and modelled[0].live_next > 50.0 and modelled[0].arm_next == 0.0, modelled


def test_a_family_member_with_no_p_value_was_left_out_of_the_holm_count(monkeypatch):
    """K = 3 is the family: a member that cannot be judged (the cutoff with no record, an arm with no variance) has p = 1 and still counts in the
    Holm step. P2 at p = 0.012 is rejected at 0.025 alone and NOT at 0.025 / 3."""
    m = ea()
    days, _ = _series(16, 0.0)
    enough = _enough(days)
    monkeypatch.setattr(m, "_t_sf", lambda t, df: 0.012 if t > 0 else 0.988)
    j = _family({"P2": enough, "CUTOFF": [], "P4": []}, days)
    assert j["P2"].read == 1 and j["P2"].holm_help is False and j["P2"].verdict == "no pass", j["P2"]
    j2 = _family({"P2": enough}, days)                                        # the two other names are not even in the mapping
    assert j2["P2"].holm_help is False and j2["P2"].verdict == "no pass"
    monkeypatch.setattr(m, "_t_sf", lambda t, df: 0.001 if t > 0 else 0.999)
    control = _family({"P2": enough, "CUTOFF": [], "P4": []}, days)
    assert control["P2"].holm_help is True, control["P2"]


def test_a_member_with_no_p_value_was_left_out_of_the_holm_count_for_the_hurts(monkeypatch):
    """The same K = 3 count on the other side: P2 hurts at p = 0.012 is not rejected at 0.025 / 3, and is at p = 0.001."""
    m = ea()
    days, _ = _series(16, 0.0)
    losing = _enough(days, diff=-40.0)
    monkeypatch.setattr(m, "_t_sf", lambda t, df: 0.012 if t > 0 else 0.988)
    j = _family({"P2": losing, "CUTOFF": [], "P4": []}, days)
    assert j["P2"].read == 1 and j["P2"].holm_hurt is False and j["P2"].verdict == "no pass", j["P2"]
    monkeypatch.setattr(m, "_t_sf", lambda t, df: 0.001 if t > 0 else 0.999)
    assert _family({"P2": losing, "CUTOFF": [], "P4": []}, days)["P2"].holm_hurt is True


def test_the_session_floor_was_counted_on_all_lots_and_not_on_the_judged_windows(monkeypatch):
    """35 windows on 15 sessions, but the FIRST 30 windows (the look) lie on 10 sessions: the look has 10 sessions, so it is not read."""
    m = ea()
    days, _ = _series(15, 0.0)
    lots = _enough(days[:10], per_day=3) + _enough(days[10:], per_day=1)
    monkeypatch.setattr(m, "_t_sf", lambda t, df: 0.0005 if t > 0 else 0.9995)
    j = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)
    assert j["P2"].windows == 35 and j["P2"].sessions == 15
    assert j["P2"].verdict == "not read yet" and j["P2"].read is None, j["P2"]
    assert "only 10 clean session" in j["P2"].note, j["P2"].note
    spread = _enough(days, per_day=2)                                          # 30 windows on 15 sessions: read
    assert _family({"P2": spread, "CUTOFF": spread, "P4": spread}, days)["P2"].read == 1


def test_a_changed_version_did_not_restart_the_count():
    """``first_day`` is the first day the current arms version ran: a lot before it is not counted, and a start day before Mon 30 Nov never lets an
    in-sample day in."""
    m = ea()
    days, _ = _series(16, 0.0)
    lots = _enough(days)
    full = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)["P2"]
    later = days[6]
    restarted = m.judge_family({"P2": lots, "CUTOFF": lots, "P4": lots}, clean_days=set(days), first_day=later)["P2"]
    assert full.windows == 32 and restarted.windows == 2 * len([d for d in days if d >= later]) and restarted.sessions == len([d for d in days if d >= later])
    assert restarted.verdict == "not read yet"
    early = [_slot_lot(dt.date(2026, 11, 2) + dt.timedelta(days=i), 0, 40.0) for i in range(0, 20)] + lots
    in_sample = m.judge_family({"P2": early, "CUTOFF": early, "P4": early}, clean_days={x.day for x in early}, first_day=dt.date(2026, 11, 2))["P2"]
    assert in_sample.windows == 32, "a version start before the first counted day let in-sample days in"


def test_a_logic_fix_did_not_move_the_arms_version():
    """The arms version is a hash of the rules and constants; a fix of the judging logic must change it too (``RULES_TAG``), or the day files of
    before and after the fix carry one version and the count is not restarted."""
    m = ea()
    assert m.RULES_TAG != "wa-rules-1"
    assert m.arms_version().startswith("wa") and m.arms_version() != "wa70c56511"


def test_one_session_carried_the_pass():
    """Nearly all of the effect is one session: left out, the sign does not hold."""
    days, lots = _series(40, 1.0, noise=lambda i: (-1) ** i * 2.0)
    lots[10] = _paired(lots[10].day, 10, 0.0, 600.0)
    j = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)
    assert j["P2"].verdict == "no pass" and j["P2"].conditions["c"][0] is False


def test_a_pass_needed_both_fills():
    days, lots = _series(40, 30.0, noise=lambda i: (-1) ** i * 10.0, same_sign=-1.0)
    j = _family({"P2": lots, "CUTOFF": lots, "P4": lots}, days)
    assert j["P2"].verdict == "no pass" and j["P2"].conditions["a"][0] is False and "deciding bid" in j["P2"].conditions["a"][1]


def test_the_holm_step_was_skipped():
    m = ea()
    assert m.holm_reject({"a": 0.005, "b": 0.02, "c": 0.5}, alpha=0.025) == {"a"}
    assert m.holm_reject({"a": 0.005, "b": 0.01, "c": 0.5}, alpha=0.025) == {"a", "b"}
    assert m.holm_reject({"a": 0.02, "b": 0.03, "c": 0.5}, alpha=0.025) == set()


def test_independent_windows_were_counted_per_lot():
    m = ea()
    t = at("10:00")
    spans = [(t, t + dt.timedelta(minutes=30)), (t + dt.timedelta(minutes=10), t + dt.timedelta(minutes=40)),
             (t + dt.timedelta(minutes=50), t + dt.timedelta(minutes=60))]
    assert m.windows_of(spans) == [[0, 1], [2]]


# ------------------------------------------------------------------------------------------ the boundaries
def test_the_table_depended_on_the_stop_tester():
    src = MODULE.read_text().lower()
    for needle in ("stop-watch", "stopwatch", "summary.json", "tbot-wt", "start_friday"):
        assert needle not in src, needle


def test_the_running_total_read_old_day_files():
    """The module reads no file: every session is recomputed from the lots it is handed, so a day with no day file of its own is still in the
    running total."""
    tree = ast.parse(MODULE.read_text())
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not names & {"read_text", "read_bytes", "loads", "glob", "rglob", "iterdir", "listdir", "sqlite3", "subprocess"}, names & {
        "read_text", "read_bytes", "loads"}
    # ``open`` is also the name of a session's opening instant (``session.open``): only a CALL of it is a file read
    calls = {(n.func.id if isinstance(n.func, ast.Name) else n.func.attr) for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name | ast.Attribute)}
    assert "open" not in calls, "the module opens a file"


def test_the_arm_table_reached_the_live_desk():
    """Offline research code: it imports no engine, app, broker, dashboard, settings writer or storage module."""
    tree = ast.parse(MODULE.read_text())
    imported = {(n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    banned = ("tbot.engine", "tbot.app", "tbot.broker", "tbot.web", "tbot.paper_trading.web", "tbot.storage", "tbot.paper_trading.storage", "tbot.shadow_learning.storage", "tbot.config", "sqlite3", "subprocess", "socket", "tbot.ops")
    assert not [i for i in imported if i.startswith(banned)], imported
    src = MODULE.read_text()
    assert "broker.submit" not in src and "OrderIntent" not in src and "datetime.now(" not in src


def test_the_stop_pair_helpers_stayed_shared():
    """F14's module keeps the path helpers the new table reuses (one definition of fresh, the merge and the start gap)."""
    m = ea()
    assert m.FRESH_AGE_S == sp.FRESH_AGE_S and m.START_GAP_S == sp.START_GAP_S and m.NEXT_FILL_MAX_GAP_S == 130.0
    assert SimpleNamespace(**{"x": 1}).x == 1


# ------------------------------------------------------------------------------------------ the sibling build's key names (RL, 27 Nov 2026)
def test_the_sibling_builds_key_names_were_not_the_ones_the_arms_read():
    """The arms read the three keys the sibling build RL pins in every dials row, by those names: ``long_term_stop_second_reading`` (P2 live),
    ``long_term_stop_hard_fraction`` (P2's hard line), ``long_term_first_entry_min`` (the cutoff; its rollback value 1.0 is off) and the refusal code
    ``R23``. A row that lacks a key reads as NOT live (an old row)."""
    m = ea()
    assert m.P2_DIAL_KEYS == ("long_term_stop_second_reading",)
    assert m.P2_HARD_KEY == "long_term_stop_hard_fraction"
    assert m.P2_OFF_OVERRIDES == {"long_term_stop_second_reading": False}
    assert m.CUTOFF_DIAL_KEYS == ("long_term_first_entry_min",) and m.CUTOFF_OFF_VALUE == 1.0 and m.CUTOFF_RULE_CODE == "R23"
    from dataclasses import replace

    lt = lot(held=flat(8.0, "10:11", "15:45"), dials=friday_dials())
    assert m.evaluate_lot(lt).p2_live is False and m.evaluate_lot(lt).cutoff_live is False       # the row of Fri 27 Nov pins both keys off
    mon = lot(held=flat(8.0, "10:11", "15:45"))
    assert m.evaluate_lot(mon).p2_live is True and m.evaluate_lot(mon).cutoff_live is True       # RL's row of Mon 30 Nov pins both on
    off = replace(lt, dials=replace(lt.dials, values={**lt.dials.values, "long_term_stop_second_reading": False, "long_term_first_entry_min": 1.0}))
    assert m.evaluate_lot(off).p2_live is False and m.evaluate_lot(off).cutoff_live is False     # an old row after RL: pinned off
    on = replace(lt, dials=replace(lt.dials, values={**lt.dials.values, "long_term_stop_second_reading": True, "long_term_first_entry_min": 20.0}))
    assert m.evaluate_lot(on).p2_live is True and m.evaluate_lot(on).cutoff_live is True


def test_a_candidate_other_rules_refused_was_counted_by_the_0931_arm():
    """The 09:31 arm counts ONLY candidates the cutoff alone refused: a ``refusing_rule`` of exactly ``R23``. R23 with another code beside it (a full slot,
    the day's budget) would not have been bought without the cutoff, and an empty record is not a refusal."""
    m = ea()
    only = m.refused_only_by_the_cutoff
    assert only("R23") is True and only(" R23 ") is True
    assert only("R23;R15") is False and only("R15;R23") is False and only("R15") is False
    assert only("") is False and only(None) is False and only("NONE") is False and only("R230") is False


def test_the_cutoff_arm_with_no_record_stays_not_computable_until_the_sibling_build_joins():
    """Until RL is merged no refused-candidate record exists: the script hands ``cutoff_candidates=None`` and every cutoff line says not computable."""
    from dataclasses import replace

    m = ea()
    lt = lot(held=flat(8.0, "10:11", "15:45"), opened="10:10", decided="10:09:50")
    live_lot = replace(lt, dials=replace(lt.dials, values={**lt.dials.values, "long_term_first_entry_min": 20.0}))
    day = m.build_day(MON, [live_lot], settings={"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15}, cutoff_candidates=None)
    assert day.cutoff_record is False and "The cutoff arm is not computable" in "\n".join(m.render_lines(day))
