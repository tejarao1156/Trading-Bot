"""W3-REVIEW second fix round (22 Nov 2026), from `VERIFY.md` (head `c9785fcb`: NOT VERIFIED).

V-1 (blocking): `live` was the bot's LATEST start (the lock file's time), not the FIRST start after the step was written. The bot
restarts every day, so any evening on which the review did not judge (a day that was not final, an evening with no run, a Saturday run
for the Friday, a gap of 14 sessions) moved the stamp to a later restart, and the step's real first session was skipped. His rule:
"still no trade the next day -> that change is marked did not work", and "a change whose first session is older than the window is
expired". The bot already writes a durable record of each start: the first `capability_event` row after a boot says `process start;`
(`Application._record_capability`). The review reads it. With no such row it falls back, plainly, to the next scheduled 06:00 ET
restart of a trading day (or the lock file's time when that is earlier).

V-2: the desk's graded what-if rows count as its practice trade (the Q1 decision), as the drive's do.
Notes: V09 and V25 (the two mutants the verifier's run left alive) and N-b (one step a day for a strategy).
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import sqlite3
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET, session_for
from tbot.ops import change_ledger as ledger
from tbot.research import rule_review as rr
from tbot.storage.shadow import DESK_BELOW_BAR_SIGNALS
from tests.eod_review_fixture import add_rejection, fixture_log, make_ledger, prediction, seed
from tests.test_daily_review_fix_round import BAND, SETTINGS, TWO_KEYS, _lost
from tests.test_daily_rule_review_rules import DAY, LIVE, WINDOW, _change, _ctx, _ledger_rows

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"
THU, FRI, MON, TUE = dt.date(2026, 11, 19), dt.date(2026, 11, 20), dt.date(2026, 11, 23), dt.date(2026, 11, 24)
DEC9 = dt.date(2026, 12, 9)


# ------------------------------------------------------------------------------------------------- the world
def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_fix_round2", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _t(day, hh, mm, ss=0):
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET)


def _book(root: Path, day: dt.date, last_minute: int = 389) -> None:
    folder = root / "parquet" / "option_book" / f"date={day.isoformat()}"
    folder.mkdir(parents=True)
    open_at = session_for(day).open
    stamps = [(open_at + dt.timedelta(minutes=i, seconds=20)).astimezone(dt.UTC) for i in range(last_minute + 1)]
    table = pa.table({"snapshot_key": [f"k{day}-{i}" for i in range(len(stamps))],
                      "snapshot_ts": pa.array(stamps, pa.timestamp("us", tz="UTC"))})
    pq.write_table(table, folder / "part-webull_chain-0001.parquet")


def _world(tmp_path: Path, days, *, not_final=()) -> Path:
    root = tmp_path / "data"
    root.mkdir()

    def fill(conn):
        for day in days:
            for i in range(5):                                  # the drive's move stayed inside its trigger, every day
                add_rejection(conn, at=_t(day, 10, 10 + i), code="NO_CANDIDATE",
                              detail="opening drive +0.14% from the open: +0.14% is inside the +/-0.15% threshold")

    seed(make_ledger(root / "tbot.sqlite3"), fill)
    for day in days:
        _book(root, day, 300 if day in not_final else 389)
    return root


def _starts(root: Path, *stamps: dt.datetime) -> None:
    """The bot's own record of its starts: the first `capability_event` row of each process says `process start;`."""
    conn = sqlite3.connect(root / "tbot.sqlite3")
    for stamp in stamps:
        conn.execute("INSERT INTO capability_event (at, level, reason) VALUES (?, 'L3', 'process start; test')",
                     (stamp.astimezone(dt.UTC).isoformat(),))
    conn.commit()
    conn.close()


def _lock(root: Path, when: dt.datetime) -> None:
    lock = root / "tbot.lock"
    lock.write_text("1")
    os.utime(lock, (when.timestamp(), when.timestamp()))


def _run(root: Path, day: dt.date, clock: dt.datetime):
    return _script().main(["--data-dir", str(root), "--log", str(fixture_log(root.parent)), "--date", day.isoformat()], now=clock)


def _rows(root: Path) -> dict[str, door.LedgerRow]:
    return {r.change_id: r for r in door.read_ledger(root).rows}


def _apply(root: Path, day: dt.date, when: dt.datetime) -> door.LedgerRow:
    """What `apply_shadow_step.py` does: `planned` and `written` at ``when``, and the settings cache."""
    step = next(r for r in _rows(root).values() if r.kind == "setting" and r.day == day.isoformat())
    ledger.append_event(root, step.change_id, "planned", when)
    ledger.append_event(root, step.change_id, "written", when + dt.timedelta(minutes=1))
    cache = root / "config_cache.json"
    current = json.loads(cache.read_text()) if cache.exists() else {}
    cache.write_text(json.dumps({**current, step.key: step.new}))
    return step


def _verdicts(root: Path, step) -> list[tuple[str, str | None]]:
    row = _rows(root)[step.change_id]
    return [(e.detail["verdict"], e.detail.get("session")) for e in row.events if e.event == "verdict"]


# ------------------------------------------------------------------------------------------------- V-1, scenario C
def test_a_not_final_evening_moved_the_live_stamp_to_the_next_restart(tmp_path, capsys):
    """Written Fri 18:00. In force Mon (no trade). Mon 17:20: `day not final` (no tail). The run of Tue finishes Mon first: the step
    went live at MONDAY's start and is judged on Monday ("did not work"), not on Tuesday."""
    root = _world(tmp_path, (FRI, MON, TUE), not_final=(MON,))
    _starts(root, _t(FRI, 6, 0, 30))
    assert _run(root, FRI, _t(FRI, 17, 20)) == 0, capsys.readouterr().out
    step = _apply(root, FRI, _t(FRI, 18, 0))
    _starts(root, _t(MON, 6, 0, 30), _t(TUE, 6, 0, 30))
    _lock(root, _t(TUE, 6, 0))
    assert _run(root, MON, _t(MON, 17, 20)) == 4, "the day is not final"
    assert _run(root, TUE, _t(TUE, 17, 20)) == 0, capsys.readouterr().out
    mine = _rows(root)[step.change_id]
    assert mine.live_at == _t(MON, 6, 0, 30).astimezone(dt.UTC), "live from the FIRST start after the write, not the latest"
    assert _verdicts(root, step) == [("no_effect", MON.isoformat())]


def test_a_not_final_evening_proposed_a_second_step_for_the_same_strategy(tmp_path, capsys):
    """The day that was not final proposed nothing and the step still counted as written, so the next run did not know it was live."""
    root = _world(tmp_path, (FRI, MON, TUE), not_final=(MON,))
    _starts(root, _t(FRI, 6, 0, 30))
    _run(root, FRI, _t(FRI, 17, 20))
    step = _apply(root, FRI, _t(FRI, 18, 0))
    _starts(root, _t(MON, 6, 0, 30))
    _lock(root, _t(MON, 6, 0))
    assert _run(root, MON, _t(MON, 17, 20)) == 4
    assert _rows(root)[step.change_id].state == "live", "the boot was recorded although the day was not judged"
    steps = [r for r in _rows(root).values() if r.kind == "setting"]
    assert [r.change_id for r in steps] == [step.change_id], "a day that is not final proposes nothing"


# ------------------------------------------------------------------------------------------------- V-1, scenario D
def test_an_evening_with_no_review_moved_the_live_stamp(tmp_path, capsys):
    root = _world(tmp_path, (FRI, MON, TUE))
    _starts(root, _t(FRI, 6, 0, 30))
    _run(root, FRI, _t(FRI, 17, 20))
    step = _apply(root, FRI, _t(FRI, 18, 0))
    _starts(root, _t(MON, 6, 0, 30), _t(TUE, 6, 0, 30))
    _lock(root, _t(TUE, 6, 0))
    assert _run(root, TUE, _t(TUE, 17, 20)) == 0, capsys.readouterr().out         # nobody asked on Monday
    assert _rows(root)[step.change_id].live_at == _t(MON, 6, 0, 30).astimezone(dt.UTC)
    assert _verdicts(root, step) == [("no_effect", MON.isoformat())]


# ------------------------------------------------------------------------------------------------- V-1, scenario A
def test_a_saturday_run_skipped_the_fridays_session(tmp_path, capsys):
    """Written Thu 18:00, in force Fri. The run for Friday is made on Saturday 10:00: the lock file says Saturday 06:00."""
    root = _world(tmp_path, (THU, FRI))
    _starts(root, _t(THU, 6, 0, 30))
    _run(root, THU, _t(THU, 17, 20))
    step = _apply(root, THU, _t(THU, 18, 0))
    _starts(root, _t(FRI, 6, 0, 30), _t(FRI + dt.timedelta(days=1), 6, 0, 30))
    _lock(root, _t(FRI + dt.timedelta(days=1), 6, 0))
    assert _run(root, FRI, _t(FRI + dt.timedelta(days=1), 10, 0)) == 0, capsys.readouterr().out
    assert _rows(root)[step.change_id].live_at == _t(FRI, 6, 0, 30).astimezone(dt.UTC)
    assert _verdicts(root, step) == [("no_effect", FRI.isoformat())], "Friday is judged, not skipped as 'not judged yet'"


# ------------------------------------------------------------------------------------------------- V-1, scenario B
def test_a_fourteen_session_gap_judged_an_expired_step(tmp_path, capsys):
    """No review from 23 Nov to 9 Dec. The step went live on 23 Nov, before the 10-session window of 9 Dec: it is `expired` and is
    not judged on 9 Dec (the latest restart)."""
    root = _world(tmp_path, (FRI, DEC9))
    _starts(root, _t(FRI, 6, 0, 30))
    _run(root, FRI, _t(FRI, 17, 20))
    step = _apply(root, FRI, _t(FRI, 18, 0))
    _starts(root, _t(MON, 6, 0, 30), _t(TUE, 6, 0, 30), _t(DEC9, 6, 0, 30))
    _lock(root, _t(DEC9, 6, 0))
    assert _run(root, DEC9, _t(DEC9, 17, 20)) == 0, capsys.readouterr().out
    assert _rows(root)[step.change_id].live_at == _t(MON, 6, 0, 30).astimezone(dt.UTC)
    assert _verdicts(root, step) == [], "expired: no verdict is written for a step older than the look-back"


# ------------------------------------------------------------------------------------------------- V-1, the fallback and the units
def _written(tmp_path):
    return _ledger_rows(tmp_path, _change(), states=("planned", "written"))        # written Fri 20 Nov 17:25 ET


def test_the_first_start_after_the_write_was_the_latest_one(tmp_path):
    rows = _written(tmp_path)
    settings = {**LIVE, "signal_desk_macd_cross_floor": 0.214}
    boots = [_t(FRI, 6, 0, 30), _t(MON, 6, 0, 30), _t(TUE, 6, 0, 30)]
    got = rr.reconcile_live(rows, _t(TUE, 6, 0), settings, boots=boots)
    assert [(c, e) for c, e, _ in got] == [(rows[0].change_id, "live")]
    detail = got[0][2]
    assert dt.datetime.fromisoformat(detail["boot"]) == _t(MON, 6, 0, 30).astimezone(dt.UTC)
    assert "recorded" in detail["boot_source"]
    assert rr.reconcile_live(rows, _t(FRI, 9, 0), settings, boots=[_t(FRI, 6, 0, 30)]) == [], "a start before the write read nothing of it"


def test_no_durable_record_fell_back_to_the_lock_file_for_a_start(tmp_path):
    """Without a `process start` row the review falls back, and says so: the next scheduled 06:00 ET restart of a trading day, or the
    lock file's time when that is earlier."""
    rows = _written(tmp_path)
    settings = {**LIVE, "signal_desk_macd_cross_floor": 0.214}
    late = rr.reconcile_live(rows, _t(dt.date(2026, 11, 25), 6, 0), settings)
    detail = late[0][2]
    assert dt.datetime.fromisoformat(detail["boot"]) == _t(MON, 6, 0).astimezone(dt.UTC), "the scheduled restart, not the latest one"
    assert "scheduled" in detail["boot_source"] and "no durable record" in detail["boot_source"]
    early = rr.reconcile_live(rows, _t(dt.date(2026, 11, 21), 6, 25), settings)
    assert dt.datetime.fromisoformat(early[0][2]["boot"]) == _t(dt.date(2026, 11, 21), 6, 25).astimezone(dt.UTC), "the lock file, when earlier"
    assert rr.reconcile_live(rows, _t(FRI, 9, 0), settings) == [], "a lock file from before the write read nothing of it"


def test_the_scheduled_restart_was_not_a_trading_day():
    assert rr.scheduled_restart_after(_t(dt.date(2026, 11, 25), 17, 0)) == _t(dt.date(2026, 11, 27), 6, 0), "Thanksgiving has no session"
    assert rr.scheduled_restart_after(_t(FRI, 17, 0)) == _t(MON, 6, 0), "a weekend has none"
    assert rr.scheduled_restart_after(_t(MON, 5, 0)) == _t(MON, 6, 0), "the same morning, before 06:00"


# ------------------------------------------------------------------------------------------------- N-b, one step a day
def test_a_second_step_was_proposed_the_same_day_after_the_first_went_live(tmp_path):
    """A run the next morning for the day before (07:00 is allowed) proposed a second step for the same strategy and day while the
    first was live and unjudged. His rule is one rule, one step, a day; a DIFFERENT rule is for the NEXT day."""
    rows = _ledger_rows(tmp_path, _change(key=TWO_KEYS[0], old=44.0, new=44.5, day=DAY.isoformat()))
    pending = {rows[0].change_id: rr.Verdict(rows[0].change_id, "pending", "the first full session after it is not judged yet")}
    out = rr.choose_step("signal_desk", [BAND], _ctx(rows, pending, settings=SETTINGS))
    assert isinstance(out, rr.NoStep) and "already" in out.reason and "this day" in out.reason, out
    next_day = rr.StepContext(day=rr.next_session_after(DAY).date, settings=SETTINGS, ledger=rows, verdicts=pending,
                              window=rr.sessions_back(rr.next_session_after(DAY).date), practice={})
    fine = rr.choose_step("signal_desk", [BAND], next_day)
    assert isinstance(fine, rr.StepProposal) and fine.key == TWO_KEYS[1], "the next day a different key is stepped"


# ------------------------------------------------------------------------------------------------- V09 and V25
def test_a_second_final_verdict_was_written_after_a_hand_rollback(tmp_path, capsys):
    """V09: the stepped change had `no_effect`; he rolled it back by hand and the state became `reversed`. The script wrote a second
    TERMINAL verdict of another word, so the ledger held `['no_effect', 'reversed']` for one change."""
    root = _world(tmp_path, (FRI, MON, TUE))
    _starts(root, _t(FRI, 6, 0, 30))
    _run(root, FRI, _t(FRI, 17, 20))
    step = _apply(root, FRI, _t(FRI, 18, 0))
    _starts(root, _t(MON, 6, 0, 30), _t(TUE, 6, 0, 30))
    _lock(root, _t(MON, 6, 0))
    _run(root, MON, _t(MON, 17, 20))
    assert _verdicts(root, step) == [("no_effect", MON.isoformat())]
    (root / "config_cache.json").write_text(json.dumps({step.key: step.old}))                      # his rollback, by hand
    _lock(root, _t(TUE, 6, 0))
    assert _run(root, TUE, _t(TUE, 17, 20)) == 0, capsys.readouterr().out
    assert _rows(root)[step.change_id].state == "reversed"
    assert _verdicts(root, step) == [("no_effect", MON.isoformat())], "one terminal verdict per change, kept"


def test_a_second_step_was_proposed_on_the_streak_day_while_the_first_was_not_live(tmp_path):
    """V25: the day a losing streak is completed, the tighten ignored a step of the strategy that was written and not live."""
    rows = _ledger_rows(tmp_path, _change(key="macd_rsi_adx_flat", strategy="macd_rsi", old=12.0, new=11.3, day=DAY.isoformat()),
                        states=("planned", "written"))
    practice = {("macd_rsi", d): _lost("macd_rsi", d) for d in WINDOW[-3:]}
    settings = {**LIVE, "macd_rsi_rsi_high": 60.0, "macd_rsi_adx_flat": 11.3}
    out = rr.decide("macd_rsi", today=practice[("macd_rsi", DAY)], conditions=[], ctx=_ctx(rows, practice=practice, settings=settings),
                    marker="P")
    assert isinstance(out, rr.NoStep) and "not live yet" in out.reason, out


# ------------------------------------------------------------------------------------------------- V-2
def _desk_what_if(day, *, resolution="WIN", pnl=8.0, signal="mean_reversion_below_bar", right="C", rid=1, hour=10):
    return prediction(at=_t(day, hour, 0), signal=signal, right=right, risk_allowed=False, refusing_rule="BELOW_SHADOW_BAR",
                      resolution=resolution, pnl=pnl, rid=rid)


def test_a_desk_what_if_row_was_not_counted_as_its_practice_trade():
    """V-2: `eod_review.strategy_of_row` names a desk what-if row by its own signal, so the desk had `what_if_n = 0` while the drive's
    graded what-if rows counted. DESK-SHADOW-BAR writes up to 400 such rows a day."""
    assert "mean_reversion_below_bar" in DESK_BELOW_BAR_SIGNALS
    rows = [_desk_what_if(DAY, rid=1), _desk_what_if(DAY, rid=2, hour=13, resolution="LOSS", pnl=-5.0)]
    practice = rr.window_practice(rows, [DAY])
    desk = practice[("signal_desk", DAY)]
    assert desk.traded and desk.label == "what-if" and desk.what_if_n == 2 and desk.own_n == 0, desk
    assert not practice[("macd_rsi", DAY)].traded, "a desk what-if row is not the MACD/RSI strategy's trade"
    today = rr.DayPractice("signal_desk", DAY, 0, 0, 0.0, 0, 0, 0.0)
    out = rr.decide("signal_desk", today=practice[("signal_desk", DAY)], conditions=[BAND], ctx=_ctx(practice=practice))
    assert isinstance(out, rr.NoStep) and "keep" in out.reason, "a day with graded desk what-ifs is not a no-trade day"
    assert not today.traded


def test_a_desk_what_if_row_in_a_degraded_window_was_called_a_no_trade_day():
    class Window:
        def covers(self, stamp):
            return True

    rows = [_desk_what_if(DAY, rid=1)]
    desk = rr.window_practice(rows, [DAY], [Window()])[("signal_desk", DAY)]
    assert not desk.traded and desk.excluded_rows == 1, "dropped as degraded: not a no-trade day either (S4)"


def test_the_desk_losses_were_never_traced_to_a_below_bar_row():
    """`worst_group`'s `_below_bar` branch was dead for the same reason: no desk what-if row reached it."""
    rows = [_desk_what_if(DAY, resolution="LOSS", pnl=-9.0, right="C", signal="mean_reversion_below_bar", rid=1),
            _desk_what_if(DAY, resolution="WIN", pnl=3.0, right="P", signal="macd_cross_below_bar", rid=2, hour=12)]
    assert rr.worst_group("signal_desk", rows) == "mean_reversion:C"


@pytest.mark.parametrize("signal", DESK_BELOW_BAR_SIGNALS)
def test_every_desk_what_if_signal_counts_for_the_desk(signal):
    desk = rr.window_practice([_desk_what_if(DAY, signal=signal)], [DAY])[("signal_desk", DAY)]
    # F13 (24 Nov 2026): the desk's plain rows and its mirror rows (the opposite bet) are two streams. Either counts as a day the
    # desk "traded" (``traded``, ``n`` and ``label`` are the union's window count, as before); the stream figures are apart.
    assert desk.traded and desk.n == 1 and desk.label == "what-if" and desk.pooled_n == 1
    assert (desk.what_if_n, desk.mirror_n) == ((0, 1) if "_inverted_" in signal else (1, 0))

