"""The session replay on the shadow bases, the exit hooks and the file-writing runner.

LEARNING-LOOP T1.4 / T3.1. Companion to ``test_rule_replay_session.py`` (which is the
``long_term`` base): the same synthetic worlds, the other bases, and the pieces around the loop.
Every test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.risk.exits import ExitReason
from tbot.shadow_learning.rules import adapters, interpret
from tbot.shadow_learning.rules.research import inputs, replay, runner
from tests._rule_replay_support import (
    book_snapshot,
    chain,
    down_then_flat,
    history_bars,
    history_end,
    make_frozen,
    make_rule,
    path_bars,
    rising_open,
)
from tests.test_rule_replay_session import (
    D1,
    D2,
    EVERY,
    FLOAT,
    World,
    _open,
    _plan,
    _ramp,
)

ET = replay.ET


def _day(world: World, closes: list[float]) -> None:
    world.path(D2, closes + [closes[-1]] * (390 - len(closes)))


# ---------------------------------------------------------------------------- opening drive
def test_the_opening_drive_replay_bought_and_sold_through_the_live_exit_ladder(tmp_path):
    frozen = make_frozen(opening_drive_end_min=28.0)
    world = World(tmp_path)
    _day(world, rising_open())
    world.book(D2, EVERY, scale=_ramp(30, 40, 1.25))
    world.write()
    plan = _plan("opening_drive@base", frozen)
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    rs = result.rules[replay.rule_key(plan)]
    assert rs.lots_opened, rs.reason_for_no_trade
    lot = rs.lots_closed[0]
    opened = dt.datetime.fromisoformat(lot["opened_at"]).astimezone(ET)
    assert opened.time() < dt.time(10, 0)                   # the drive's own window
    assert lot["exit_reason"] in {"quick_profit", "target", "giveback", "trend"}
    assert lot["pnl"] > 0.0
    assert "opening_drive: not as live" in " ".join(rs.not_as_live)


def test_the_opening_drive_replay_entered_outside_the_drives_window(tmp_path):
    frozen = make_frozen(opening_drive_end_min=28.0)
    world = World(tmp_path)
    _day(world, [history_end()] * 60 + rising_open())        # the move comes after minute 60
    world.path(D2, [history_end()] * 60 + [history_end() * 1.006] * 330)
    world.book(D2, EVERY)
    world.write()
    plan = _plan("opening_drive@base", frozen)
    rs = replay.replay_session(world.freeze(D2), [plan], replay.CarryState()).rules[
        replay.rule_key(plan)]
    assert rs.lots_opened == []


# ----------------------------------------------------------------------------- macd/rsi
def test_the_macd_rsi_replay_took_the_signal_and_a_lot_of_its_own(tmp_path):
    world = World(tmp_path)
    flat = down_then_flat()
    _day(world, flat)
    world.book(D2, range(1, 390), scale=_ramp(70, 90, 1.12), second=32.0)   # every minute, 35 s in:
    # a signal lives one bar, and a bar is final 25 s after it closes
    world.write()
    plan = _plan("macd_rsi@base")
    # five sessions of bars, the live book's: RSI and MACD publish nothing on fewer than ~180
    result = replay.replay_session(world.freeze(D2, bar_sessions=5), [plan], replay.CarryState())
    rs = result.rules[replay.rule_key(plan)]
    assert rs.lots_opened, (rs.reason_for_no_trade, rs.stage_counts)
    lot = rs.lots_opened[0]
    assert lot["right"] == "C"
    assert dt.datetime.fromisoformat(lot["opened_at"]).astimezone(ET).time() >= dt.time(10, 15)
    assert rs.lots_closed and rs.lots_closed[0]["pnl"] > 0.0


# --------------------------------------------------------------- the long_term exit hook
def _hook(seed, right, *, bid=11.45):
    frozen = make_frozen()
    plan = interpret.plan_for(make_rule(seed, frozen), float_dollars=FLOAT)
    bars = history_bars() + path_bars(D2, rising_open() + [rising_open()[-1]] * 330, history_end())
    now = _open(D2) + dt.timedelta(minutes=25, seconds=5)
    snap = adapters.chain_snapshot_from_book(book_snapshot(now, chain(now - dt.timedelta(seconds=3))))
    view = interpret.build_view(now=now, one_minute=bars, snapshot=snap, frozen=frozen)
    ctx = replay._LotCtx()
    ctx.view = view
    ctx.rules = interpret.exit_rules_for_plan(plan, now, lot_strategy=None, ask=None)
    lot = replay.Lot(rule_key="k", lot_no=1, occ="TSLA261218C00395000", right=right, strike=395.0,
                     expiry=dt.date(2026, 12, 18), opened_at=now - dt.timedelta(hours=1),
                     opened_session=D2, entry_ask=9.80, entry_mid=9.775, entry_spread=0.05,
                     buy_fees=0.06, mark_bid=9.80)
    decide = replay._long_term_exit(plan, ctx, lot, lambda: replay._closes(view))
    return decide(now=now, entry_price=9.80, mark=bid + 0.025, sellable=bid, opened_at=lot.opened_at,
                  expiry=lot.expiry, printed_bid=bid, quote_age_s=5.0)


def test_a_target_was_sold_while_the_trend_still_agreed_with_the_lot():
    assert str(_hook("long_term@trendhold", "C").reason) == "hold"       # rising: a call holds
    assert str(_hook("long_term@trendhold", "P").reason) == "long_term_target"
    assert str(_hook("long_term@base", "C").reason) == "long_term_target"  # on_target: sell


def test_a_stop_was_held_past_by_the_trend_hold():
    decision = _hook("long_term@trendhold", "C", bid=7.0)               # -28 percent
    assert str(decision.reason) == "long_term_stop"


def test_the_flat_rule_was_not_flattened_before_its_time():
    # 10:00 on a flat1540 rule: not yet 15:40, so the hook holds at a price inside the band
    assert str(_hook("long_term@flat1540", "C", bid=9.9).reason) == "hold"


def test_the_flatten_time_was_ignored_by_the_flat_rule():
    frozen = make_frozen()
    plan = interpret.plan_for(make_rule("long_term@flat1540", frozen), float_dollars=FLOAT)
    now = _open(D2) + dt.timedelta(hours=6, minutes=15)                  # 15:45
    bars = history_bars() + path_bars(D2, rising_open() + [rising_open()[-1]] * 330, history_end())
    snap = adapters.chain_snapshot_from_book(book_snapshot(now, chain(now - dt.timedelta(seconds=3))))
    view = interpret.build_view(now=now, one_minute=bars, snapshot=snap, frozen=frozen)
    ctx = replay._LotCtx()
    ctx.view, ctx.rules = view, interpret.exit_rules_for_plan(plan, now, lot_strategy=None, ask=None)
    lot = replay.Lot(rule_key="k", lot_no=1, occ="TSLA261218C00395000", right="C", strike=395.0,
                     expiry=dt.date(2026, 12, 18), opened_at=now - dt.timedelta(hours=2),
                     opened_session=D2, entry_ask=9.80, entry_mid=None, entry_spread=None,
                     buy_fees=0.06, mark_bid=9.80)
    decision = replay._long_term_exit(plan, ctx, lot, lambda: [])(
        now=now, entry_price=9.80, mark=9.9, sellable=9.88, opened_at=lot.opened_at,
        expiry=lot.expiry, printed_bid=9.88, quote_age_s=5.0)
    assert decision.reason is ExitReason.SESSION_END


# ------------------------------------------------------------------------------ the runner
def _runner_world(tmp_path):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1]] * 390)
    world.book(D1, EVERY)
    world.book(D2, EVERY, scale=_ramp(30, 40, 1.2))
    world.write()
    return world


NOW = dt.datetime(2026, 11, 17, 16, 30, tzinfo=ET)


def test_the_runner_wrote_outside_its_own_folder(tmp_path):
    world = _runner_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    out = tmp_path / "loop"
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    done = runner.run_replay(session=D1, plans=[plan], book_root=world.root,
                             data_dir=world.data, out_dir=out, now=NOW, allow_gap=True)
    after = {p for p in tmp_path.rglob("*") if p.is_file()}
    assert {p for p in after - before if out not in p.parents} == set()
    assert done.result_path == out / f"{D1.isoformat()}.replay.json"
    assert (out / "state.json").exists() and runner.state_path_after(out, D1).exists()
    assert json.loads(done.result_path.read_text())["session"] == D1.isoformat()


def test_the_runner_changed_a_byte_of_the_recorded_book_or_bars(tmp_path):
    world = _runner_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    watched = [p for p in [*world.root.rglob("*"), *world.data.rglob("*")] if p.is_file()]
    snapshot = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in watched}
    runner.run_replay(session=D1, plans=[plan], book_root=world.root, data_dir=world.data,
                      out_dir=tmp_path / "loop", now=NOW, allow_gap=True)
    again = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in watched}
    assert snapshot == again
    assert {p for p in [*world.root.rglob("*"), *world.data.rglob("*")] if p.is_file()} == set(watched)


def test_a_rerun_of_a_session_wrote_other_rows(tmp_path):
    world = _runner_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    out = tmp_path / "loop"
    runner.run_replay(session=D1, plans=[plan], book_root=world.root, data_dir=world.data,
                      out_dir=out, now=NOW, allow_gap=True)
    second = runner.run_replay(session=D2, plans=[plan], book_root=world.root,
                               data_dir=world.data, out_dir=out, now=NOW)
    first_bytes = second.result_path.read_bytes()
    state_bytes = (out / "state.json").read_bytes()
    with pytest.raises(replay.StateError, match="already replayed"):
        runner.run_replay(session=D2, plans=[plan], book_root=world.root, data_dir=world.data,
                          out_dir=out, now=NOW)
    again = runner.run_replay(session=D2, plans=[plan], book_root=world.root,
                              data_dir=world.data, out_dir=out, now=NOW, rerun=True)
    assert again.result_path.read_bytes() == first_bytes
    assert (out / "state.json").read_bytes() == state_bytes


D0 = dt.date(2026, 11, 11)
"""Two sessions before D1 (13 Nov): 12 Nov lies between them."""


def _gap_world(tmp_path):
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D0, up)
    world.path(D1, [up[-1]] * 390)
    world.book(D0, EVERY)
    world.book(D1, EVERY)
    world.write()
    return world


def _lots_carried(out, session: dt.date) -> int:
    body = json.loads(runner.state_path_before(out, session).read_text())
    return sum(len(r["open_lots"]) for r in body["rules"].values())


def test_a_rerun_after_a_gap_dropped_the_carried_lots(tmp_path):
    # 11 Nov bought a lot, 12 Nov was not replayed, 13 Nov was (allow_gap). A re-run of 13 Nov
    # used the state "after the session before it" (12 Nov), found no such file and started from
    # an EMPTY state: the carried lot vanished and the re-run wrote other rows.
    world = _gap_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    out = tmp_path / "loop"
    kw = dict(plans=[plan], book_root=world.root, data_dir=world.data, out_dir=out, now=NOW,
              allow_gap=True)
    runner.run_replay(session=D0, **kw)
    second = runner.run_replay(session=D1, **kw)
    assert _lots_carried(out, D1) >= 1, "the fixture must carry a lot over the gap"
    first_bytes = second.result_path.read_bytes()
    state_bytes = (out / "state.json").read_bytes()
    again = runner.run_replay(session=D1, rerun=True, **kw)
    assert again.result_path.read_bytes() == first_bytes
    assert (out / "state.json").read_bytes() == state_bytes


def test_a_rerun_of_an_old_session_rewound_the_latest_state(tmp_path):
    world = _runner_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    out = tmp_path / "loop"
    runner.run_replay(session=D1, plans=[plan], book_root=world.root, data_dir=world.data,
                      out_dir=out, now=NOW, allow_gap=True)
    runner.run_replay(session=D2, plans=[plan], book_root=world.root, data_dir=world.data,
                      out_dir=out, now=NOW)
    latest = (out / "state.json").read_bytes()
    assert json.loads(latest)["last_session"] == D2.isoformat()
    again = runner.run_replay(session=D1, plans=[plan], book_root=world.root,
                              data_dir=world.data, out_dir=out, now=NOW, allow_gap=True,
                              rerun=True)
    assert (out / "state.json").read_bytes() == latest, "state.json went back to 13 Nov"
    assert again.state_json_written is False and again.later_sessions == (D2.isoformat(),)
    assert runner.state_path_after(out, D1).exists()          # its own files were still remade


def test_a_rerun_with_no_saved_state_before_the_session_was_started_from_nothing(tmp_path):
    world = _runner_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    out = tmp_path / "loop"
    runner.run_replay(session=D1, plans=[plan], book_root=world.root, data_dir=world.data,
                      out_dir=out, now=NOW, allow_gap=True)
    runner.run_replay(session=D2, plans=[plan], book_root=world.root, data_dir=world.data,
                      out_dir=out, now=NOW)
    runner.state_path_before(out, D2).unlink()
    before = (out / "state.json").read_bytes()
    with pytest.raises(runner.RunRefused, match="was not saved"):
        runner.run_replay(session=D2, plans=[plan], book_root=world.root, data_dir=world.data,
                          out_dir=out, now=NOW, rerun=True)
    assert (out / "state.json").read_bytes() == before


def test_the_runner_started_while_the_files_were_being_compacted(tmp_path):
    world = _runner_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    with pytest.raises(runner.RunRefused, match="compacted"):
        runner.run_replay(session=D1, plans=[plan], book_root=world.root, data_dir=world.data,
                          out_dir=tmp_path / "loop", now=dt.datetime(2026, 11, 17, 6, 0, tzinfo=ET),
                          allow_gap=True)
    with pytest.raises(runner.RunRefused, match="no rule"):
        runner.run_replay(session=D1, plans=[], book_root=world.root, data_dir=world.data,
                          out_dir=tmp_path / "loop", now=NOW)


def test_the_runner_took_a_session_it_could_not_freeze_for_a_replayed_one(tmp_path):
    world = _runner_world(tmp_path)
    plan = _plan("long_term@one_a_day")
    with pytest.raises(inputs.FrozenInputError):
        runner.run_replay(session=dt.date(2026, 11, 17), plans=[plan], book_root=world.root,
                          data_dir=world.data, out_dir=tmp_path / "loop", now=NOW, allow_gap=True)
    assert not (tmp_path / "loop" / "state.json").exists()      # a failed run saved nothing


# ---------------------------------------------------------------- shared readings in the loop
def test_two_rules_of_one_base_read_the_base_twice_in_the_session_loop(tmp_path, monkeypatch):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    calls = {"n": 0}
    real = interpret._long_term_reading

    def counting(series, now, plain):
        calls["n"] += 1
        return real(series, now, plain)

    monkeypatch.setattr(interpret, "_long_term_reading", counting)
    one = _plan("long_term@one_a_day")
    replay.replay_session(world.freeze(D2), [one], replay.CarryState())
    alone = calls["n"]
    calls["n"] = 0
    two = _plan("long_term@flat1540")
    replay.replay_session(world.freeze(D2), [one, two], replay.CarryState())
    assert alone > 0 and calls["n"] == alone      # a second rule on the same base read nothing more


def test_a_take_profit_was_sold_while_the_rules_own_trend_hold_said_hold(tmp_path):
    frozen = make_frozen(opening_drive_end_min=28.0)
    world = World(tmp_path)
    _day(world, rising_open())
    world.book(D2, EVERY, scale=_ramp(30, 40, 1.25))
    world.write()
    held = _plan("opening_drive@trendhold", frozen)
    sold = _plan("opening_drive@base", frozen)
    # five sessions of bars: the chart reads nothing on fewer than 200 five-minute bars
    result = replay.replay_session(world.freeze(D2, bar_sessions=5), [held, sold],
                                   replay.CarryState())
    kept = result.rules[replay.rule_key(held)]
    plain = result.rules[replay.rule_key(sold)]
    assert plain.lots_closed and plain.lots_closed[0]["exit_reason"] in {
        "quick_profit", "target", "giveback", "trend"}
    assert kept.stage_counts.get("held_past_target", 0) > 0     # the rising chart held its call
    assert plain.stage_counts.get("held_past_target", 0) == 0
