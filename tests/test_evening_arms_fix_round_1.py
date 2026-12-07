"""W3 fix round 1 (27 Nov 2026, after the adversarial review): the judging read, the clean-session rule, the version start, the E4 before period, the
previous session's close, the build token of a dry start, the paper-path prefixes and the test gaps of the review's surviving mutants.

THE MISTAKES (each test below is named after one):
S6  "clean sessions" read no host clock and looked 10 sessions back for a degraded session;
S7  a changed arms version did not restart the count;
S8  a ``--dry-run`` or ``--once`` start named no dry run (the build is reported before ``main`` forces a dry run);
S9  files of the paper path (``app.py``, the held-read wiring) were not on the list;
S11 "Before" was an empty period, and the paired replay used no live plan;
S12 a session's gap and close-to-close used the close of the previous ERA day;
S13 / N8 survivors of the mutation run: an unsorted fingerprint, a relative gitdir, a flat day, a dry start inside a lot's restarts, an overflow at 1,030 days.

No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import hashlib
import json
import pathlib
import sqlite3
from types import SimpleNamespace

import pytest

from tbot.market_calendar import ET, session_for
from tests._evening_arms_support import MON, at, ea, lot, minutes, starts
from tests.test_evening_arms_script import SETTINGS, _book, _inputs, _paths, _script, _trip

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"
D1 = dt.date(2026, 11, 30)
D2 = dt.date(2026, 12, 1)


def _report(script, day, trips, inputs, tmp_path, **kw):
    paths = {}
    for t in trips:
        paths.update(_paths(t))
    return script._arms_report(day, trips=trips, lot_paths=paths, settings=SETTINGS, data_dir=tmp_path, out_dir=kw.pop("out_dir", tmp_path / "rd"),
                               book_for=lambda d, occs: (_book(d), None), inputs=inputs, **kw)


# ------------------------------------------------------------------------------------------------------------------ S6: the clean session
@pytest.mark.parametrize("state", ["unknown", "suspect", "fast", "slow", "FAST", "SLOW", "", None, 7])
def test_a_session_that_the_host_clock_did_not_vouch_for_was_called_clean(tmp_path, state):
    """Only a host clock that READ ok makes a session clean. An unmeasured day (no fill with a send time), a suspect reading, a fast or slow clock, a
    missing entry and a value that is not a word are all kept out of the family read, and an unmeasured day says that unknown is not clean."""
    script = _script()
    trip = _trip(D1)
    inputs = _inputs([D1])
    inputs.clock_states = {D1: state} if state is not None else {}
    report = _report(script, D1, [trip], inputs, tmp_path)
    judged = report.json["judging"]["P2"]
    assert judged["sessions"] == 0 and judged["excluded_sessions"] == 1, judged
    text = "\n".join(report.lines)
    if str(state).lower() in ("unknown", "", "none", "7"):
        assert "not measured" in text and "unknown is not clean" in text, text


def test_a_day_the_host_clock_vouched_for_was_not_counted(tmp_path):
    """The control of the test above: the same lot on a day read ok is clean and is counted."""
    script = _script()
    inputs = _inputs([D1])
    assert inputs.clock_states == {D1: "ok"}
    report = _report(script, D1, [_trip(D1)], inputs, tmp_path)
    judged = report.json["judging"]["P2"]
    assert judged["sessions"] == 1 and judged["excluded_sessions"] == 0, judged


def test_the_arms_inputs_never_read_the_host_clock_of_the_days(tmp_path):
    """``_arms_inputs`` read no clock state (``clock_states={}``). It reads each era day's own reading: 23 Nov (fills whose stamps put the offset at
    +7 s) is FAST, 24 Nov (automatic time on) is ok, and 25 Nov (no fill with a send time) is unknown. A ledger that cannot be read is unknown too."""
    from tests._host_clock_support import DAY_23, DAY_24, add_fill, new_ledger

    script = _script()
    conn = new_ledger()
    for row in DAY_23 + DAY_24:
        add_fill(conn, row)
    days = [dt.date(2026, 11, 23), dt.date(2026, 11, 24), dt.date(2026, 11, 25)]
    inputs = script._arms_inputs(conn, tmp_path, days, ())
    assert inputs.clock_states == {days[0]: "fast", days[1]: "ok", days[2]: "unknown"}, inputs.clock_states
    broken = script._arms_inputs(sqlite3.connect(":memory:"), tmp_path, days[:1], ())
    assert broken.clock_states == {days[0]: "unknown"}
    from tbot.research import host_clock_lines as hcl

    assert hcl.day_state(conn, days[0]) == "fast" and hcl.day_state(sqlite3.connect(":memory:"), days[0]) == "unknown"


def test_a_degraded_session_more_than_ten_sessions_back_counted_as_clean():
    """The degraded days were worked out over the 10-session look-back only. Over the whole era a window that covers a whole old session, and a capability
    level of L2 or worse for the whole session, both make that session degraded; a session with neither is not."""
    script = _script()
    # twelve sessions: the two degraded ones are the FIRST two, so a look-back of the last 10 (mutant 137 kept the slice) cannot reach them
    days = [dt.date(2026, 11, d) for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17)]
    old, cap = days[0], days[1]

    class Window:
        def __init__(self, day):
            self.day = day

        def covers(self, when):
            return when.astimezone(ET).date() == self.day

    s = session_for(cap)
    events = [(s.open - dt.timedelta(hours=1), "L2"), (s.close + dt.timedelta(hours=1), "L4")]
    got = script._era_degraded_days(days, [Window(old)], events)
    assert got == frozenset({old, cap}), got


def test_the_arms_inputs_were_handed_an_empty_list_of_degraded_days():
    """``run_day`` built the arms inputs with ``()`` for the degraded days and later set them from the 10-session look-back. It computes the era's own
    set and hands it to ``_arms_inputs``; the later union keeps the day's own degraded quality."""
    tree = ast.parse(SCRIPT.read_text())
    run_day = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_day")
    call = next(n for n in ast.walk(run_day) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_arms_inputs")
    assert not (isinstance(call.args[3], ast.Tuple) and not call.args[3].elts), "the arms inputs get no degraded days"
    names = {n.func.id for n in ast.walk(run_day) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "_era_degraded_days" in names
    assigned = [n for n in ast.walk(run_day) if isinstance(n, ast.Assign) and any(getattr(t, "attr", "") == "degraded" for t in n.targets)]
    assert assigned and all("arms_inputs.degraded" in ast.unparse(n.value) for n in assigned), [ast.unparse(n) for n in assigned]


# ------------------------------------------------------------------------------------------------------------------ S7: the version start
def test_the_start_day_of_an_arms_version_was_not_read_from_the_day_files(tmp_path):
    script = _script()
    a, b, c = dt.date(2026, 11, 30), dt.date(2026, 12, 1), dt.date(2026, 12, 2)
    assert script._arms_version_start({}, "waNEW", c) == (None, c)
    assert script._arms_version_start({a: "waOLD"}, "waNEW", b) == ("waOLD", b), "a version no earlier file carries starts today"
    assert script._arms_version_start({a: "waNEW", b: "waNEW"}, "waNEW", c) == ("waNEW", a)
    assert script._arms_version_start({a: "waOLD", b: "waNEW"}, "waNEW", c) == ("waNEW", b)
    assert script._arms_version_start({a: "waNEW", b: None, c: "waNEW"}, "waNEW", dt.date(2026, 12, 3)) == ("waNEW", c), "a file with no version breaks the run"
    gap = {a: "waNEW", c: "waNEW"}                                                                  # 1 Dec has no file (a missed evening)
    assert script._arms_version_start(gap, "waNEW", dt.date(2026, 12, 3)) == ("waNEW", a), "a missed evening is not a change of version"
    assert script._arms_version_start({c: "waOLD"}, "waNEW", a) == (None, a), "a later file is not an earlier one"


def test_the_previous_day_files_were_read_as_a_version(tmp_path):
    """``arms.version`` of each earlier day file; a corrupt file, a file with no ``arms`` key and a file of the day itself or a later day read as nothing."""
    script = _script()
    out = tmp_path / "rd"
    out.mkdir()
    (out / "2026-11-30.json").write_text(json.dumps({"arms": {"version": "waAAA"}}))
    (out / "2026-12-01.json").write_text("{not json")
    (out / "2026-12-02.json").write_text(json.dumps({"other": 1}))
    (out / "2026-12-03.json").write_text(json.dumps({"arms": {"version": "waCCC"}}))
    (out / "2026-12-04.json").write_text(json.dumps({"arms": {"version": "waDDD"}}))
    (out / "notes.json").write_text("{}")
    got = script._previous_arms_versions(out, dt.date(2026, 12, 3))
    assert got == {dt.date(2026, 11, 30): "waAAA", dt.date(2026, 12, 1): None, dt.date(2026, 12, 2): None}, got
    assert script._previous_arms_versions(tmp_path / "missing", dt.date(2026, 12, 3)) == {}


def test_a_changed_arms_version_did_not_restart_the_count(tmp_path):
    """The day file of 30 Nov was written by another version: the count restarts on 1 Dec, so the lot of 30 Nov is shown and not counted, and the day
    says so. With the same version in that file both sessions are counted."""
    script = _script()
    out = tmp_path / "rd"
    out.mkdir()
    (out / "2026-11-30.json").write_text(json.dumps({"arms": {"version": "waOLD00000"}}))
    trips = [_trip(D1, entry_order="o1"), _trip(D2, entry_order="o2")]
    report = _report(script, D2, trips, _inputs([D1, D2]), tmp_path, out_dir=out)
    assert report.json["judging"]["P2"]["sessions"] == 1, report.json["judging"]["P2"]
    assert "ARMS VERSION CHANGED: waOLD00000" in "\n".join(report.lines)
    (out / "2026-11-30.json").write_text(json.dumps({"arms": {"version": report.version}}))
    same = _report(script, D2, trips, _inputs([D1, D2]), tmp_path, out_dir=out)
    assert same.json["judging"]["P2"]["sessions"] == 2 and "ARMS VERSION CHANGED" not in "\n".join(same.lines)


# ------------------------------------------------------------------------------------------------------------------ S8: a dry start
def bid():
    import tbot.ops.build_id as module

    return module


def test_the_token_of_a_dry_start_was_not_marked_after_the_build_was_reported():
    m = bid()
    token = "; build 9911e0e6 code 57811dff10b0"
    assert m.mark_dry_run(token, True) == token + "; dry_run" and m.mark_dry_run(token, False) == token
    assert m.mark_dry_run(token + "; dry_run", True) == token + "; dry_run", "a token already marked is not marked twice"
    assert m.mark_dry_run("", True) == "", "no build line, no token: nothing to mark"
    assert m.parse_start_reason("process start; healthy" + m.mark_dry_run(token, True)).dry_run is True
    assert m.parse_start_reason("process start; healthy" + token).dry_run is False


def _capability_app(dry):
    import tbot.app as app_mod
    from tbot.config import DEFAULTS
    from tbot.storage.db import migrate

    class Ladder:
        level = "L4"
        last_target = "L4"
        last_reason = "healthy"

        def describe(self):
            return "all observed sources healthy"

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    migrate(conn)
    app = app_mod.Application.__new__(app_mod.Application)
    app.config = {**DEFAULTS, "capability_events_enabled": True, "dry_run": dry}
    app.conn, app.read_only, app.engine = conn, False, SimpleNamespace(ladder=Ladder())
    app.build_token = "; build 9911e0e6 code 57811dff10b0"
    return app, conn


def test_a_dry_start_row_was_written_without_the_dry_token():
    """``build`` reports the build with the dry-run value of the CONFIGURATION; ``main`` forces a dry run after it and writes it into the config. The row
    is written by the first cycle, so the row reads the configuration's value at that moment."""
    when = dt.datetime(2026, 11, 30, 6, 0, tzinfo=dt.UTC)
    app, conn = _capability_app(True)
    app._record_capability(when)
    row = conn.execute("SELECT reason FROM capability_event").fetchone()["reason"]
    assert row.startswith("process start; ") and row.endswith("; build 9911e0e6 code 57811dff10b0; dry_run"), row
    live, conn2 = _capability_app(False)
    live._record_capability(when)
    assert conn2.execute("SELECT reason FROM capability_event").fetchone()["reason"].endswith("code 57811dff10b0")
    for value in ("true", 1, None, "yes"):
        odd, conn3 = _capability_app(value)
        odd._record_capability(when)
        assert not conn3.execute("SELECT reason FROM capability_event").fetchone()["reason"].endswith("dry_run"), value


def test_a_once_or_dry_run_start_through_main_was_read_as_a_restart_that_loaded_a_change(tmp_path, monkeypatch):
    """Through ``main``: ``--once`` and ``--dry-run`` force a dry run after ``build`` has reported the build, so the build token said nothing about it and
    E1 read the start as one that loaded a change. The ledger row of each such start now ends ``; dry_run``; ``--once --live`` is a real start."""
    import tbot.app as app_mod
    from tbot.engine import CycleResult
    from tbot.ops.build_id import parse_start_reason
    from tbot.ops.health import Level

    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TBOT_DRY_RUN", "false")
    clock = iter(dt.datetime(2026, 11, 30, 6, 0, tzinfo=dt.UTC) + dt.timedelta(minutes=i) for i in range(10))

    def spy(self, now=None):
        self._record_capability(next(clock))
        return CycleResult(at=dt.datetime(2026, 9, 3, 20, 0, tzinfo=ET), level=Level.L0_HALTED, market_open=False)

    monkeypatch.setattr(app_mod.Application, "run_once", spy)
    assert app_mod.main(["--once"]) == 0
    assert app_mod.main(["--once", "--live"]) == 0
    conn = sqlite3.connect(tmp_path / "tbot.sqlite3")
    reasons = [r[0] for r in conn.execute("SELECT reason FROM capability_event WHERE reason LIKE 'process start;%' ORDER BY at")]
    assert len(reasons) >= 2, reasons
    assert parse_start_reason(reasons[0]).dry_run is True, reasons[0]
    assert parse_start_reason(reasons[1]).dry_run is False, reasons[1]


# ------------------------------------------------------------------------------------------------------------------ S9: the paper path
def test_a_change_to_the_app_or_the_held_read_wiring_was_never_listed():
    m = __import__("tbot.research.paper_changes", fromlist=["x"])
    files = ["src/tbot/app.py", "src/tbot/data/webull_held_read.py", "src/tbot/data/webull_quotes.py", "src/tbot/data/held_read.py", "src/tbot/web/api.py",
             "src/tbot/research/evening_arms.py"]
    out = m.unlisted_findings({}, defaults={}, changed_files=files)
    assert len(out) == 1 and "4 file(s)" in out[0], out
    for name in ("app.py", "webull_held_read.py", "webull_quotes.py", "held_read.py"):
        assert name in out[0], out[0]
    assert "api.py" not in out[0] and "evening_arms.py" not in out[0]


# ------------------------------------------------------------------------------------------------------------------ S11: before and after
def cr():
    import tbot.research.change_response as module

    return module


def test_the_before_period_was_an_empty_period():
    m = cr()
    a, b, c = [lot(day=D1)], [], [lot(day=D2)]
    assert m.before_period([a, b, c], 2) == (a, 0), "the nearest earlier period WITH a lot, not the one next door"
    assert m.before_period([a, b, c], 1) == (a, 0) and m.before_period([a, b, c], 0) == ((), None)
    assert m.before_period([[], [], c], 2) == ((), None) and m.before_period([], 0) == ((), None)


def test_an_empty_before_period_printed_a_figure():
    m = cr()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    change = next(c for c in pc.PAPER_CHANGES if c.id == "long-term-f2-gate")   # 7 Dec 2026: the table now ends in a pending row (`tsla-chart`)
    after = m.period_stats([lot(net=10.0)])
    empty = "\n".join(m.render_change_lines(m.ChangeResponse(change, m.period_stats([]), after, None, (), False)))
    assert "Before: insufficient" in empty and "Before: no lot" not in empty
    held = "\n".join(m.render_change_lines(m.ChangeResponse(change, m.period_stats([lot(net=-50.0)]), after, None, (), False, before_label="stop-15")))
    assert "Before (the nearest earlier period with a lot, stop-15)" in held and "Before: insufficient" not in held


def test_the_script_printed_an_empty_period_as_the_before_of_a_change(tmp_path):
    """The real periods of 17 to 27 Nov: the 10% stop's period (27 Nov) has the empty period of the floor level (26 Nov was a holiday) before it, and the
    lot of 25 Nov is two periods back. 'Before' is that lot; the first period with a lot has no 'before' and says insufficient."""
    script = _script()
    d25, d27 = dt.date(2026, 11, 25), dt.date(2026, 11, 27)
    trips = [_trip(d25, entry_order="o1"), _trip(d27, entry_order="o2")]
    inputs = _inputs([d25, d27], starts=starts())
    report = _report(script, d27, trips, inputs, tmp_path)
    by = {x["id"]: x for x in report.json["before_after"]}
    stop10 = next(v for k, v in by.items() if k.startswith("stop-10"))
    assert stop10["after"]["lots"] == 1 and stop10["before"]["lots"] == 1, stop10
    text = "\n".join(report.change_lines)
    assert "nearest earlier period with a lot" in text
    first = next(v for k, v in by.items() if k.startswith("close-sale-stale"))
    assert first["after"]["lots"] == 1 and first["before"]["lots"] == 0
    assert "Before: insufficient" in text


def test_the_paired_replay_ran_the_plain_stop_where_the_live_rule_was_the_second_reading():
    """A lot that entered with P2 live (the second reading under the line, the hard line at 15%): one reading at -11% and a recovery. The live rule holds;
    the old replay ran the plain 10% stop on the new side and sold it. The paired effect of a stop change replays BOTH sides under the live plan."""
    from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

    m = cr()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    stop10 = next(c for c in pc.PAPER_CHANGES if c.id.startswith("stop-10"))
    base = dials_at(LONG_TERM_LADDER, at("10:00"))
    live = dataclasses.replace(base, values={**base.values, "long_term_stop_second_reading": True, "long_term_stop_hard_fraction": 0.15,
                                             "long_term_stop_fraction": 0.10})
    dip = list(minutes("10:01", "10:04", lambda i: 8.0)) + list(minutes("10:05", "10:05", lambda i: 7.12)) + list(minutes("10:06", "15:45", lambda i: 8.0))
    lt = lot(held=tuple(dip), dials=live, net=0.0, reason="long_term_session_end", closed="15:41")
    got = m.paired_effect([lt], stop10, "same")                                 # the deciding bid: the plain stop would sell at 7.12, the next reading is back at 8.0
    assert got.replayable and got.lots == 1
    e = ea()
    sale = e.replay(lt)                                                         # the live dials, the engine's memory: no override, no soft layer
    assert sale.exit is not None and sale.exit.reason == "long_term_session_end", "the live rule holds a single reading under the line"
    assert got.total == pytest.approx(0.0), got


def test_a_changed_stop_did_not_move_the_line_of_a_live_second_reading():
    """P2 live, a lot with TWO readings in a row at -11%. The change under test moved the stop from 15% to 10%: the OLD side is the plain 15% stop (the live reader
    switches the rule off when the hard line is not above the stop, so the paired replay says so and the reader writes no ERROR), which holds; the NEW side is the
    live rule at a 10% line, which sells at the second reading. The paired effect is that sale minus that hold, not zero. (Part b of fix round 1: the first
    build moved a soft line of its own and a stop of 0.15; the live rule has one line, ``long_term_stop_fraction``.)"""
    from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

    m, e = cr(), ea()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    stop10 = next(c for c in pc.PAPER_CHANGES if c.id.startswith("stop-10"))
    base = dials_at(LONG_TERM_LADDER, at("10:00"))
    live = dataclasses.replace(base, values={**base.values, "long_term_stop_second_reading": True, "long_term_stop_hard_fraction": 0.15,
                                             "long_term_stop_fraction": 0.10})
    path = (list(minutes("10:01", "10:04", lambda i: 8.0)) + list(minutes("10:05", "10:07", lambda i: 7.12)) + list(minutes("10:08", "15:45", lambda i: 8.0)))
    lt = lot(held=tuple(path), dials=live, net=0.0, reason="long_term_session_end", closed="15:41")
    new = e.replay(lt)
    old = e.replay(lt, overrides={"long_term_stop_fraction": 0.15, "long_term_stop_second_reading": False})
    assert new.exit.reason == "long_term_stop" and new.exit.decided_at == at("10:06") and old.exit.reason == "long_term_session_end"
    got = m.paired_effect([lt], stop10, "next")
    assert got.total == pytest.approx(new.dollars(lt, "next") - old.dollars(lt, "next")) and got.total < 0, got


def test_a_p2_change_was_replayed_with_the_second_reading_still_on():
    """A change that switches the second reading itself: its OLD side is the plain stop, with no soft layer and no hard line (as the P2 arm replays 'without P2')."""
    from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

    m, e = cr(), ea()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    change = dataclasses.replace(next(c for c in pc.PAPER_CHANGES if c.id == "long-term-f2-gate"), id="p2-test", replay={"long_term_stop_second_reading": False})
    base = dials_at(LONG_TERM_LADDER, at("10:00"))
    live = dataclasses.replace(base, values={**base.values, "long_term_stop_second_reading": True, "long_term_stop_hard_fraction": 0.15,
                                             "long_term_stop_fraction": 0.10})
    dip = list(minutes("10:01", "10:04", lambda i: 8.0)) + list(minutes("10:05", "10:05", lambda i: 7.12)) + list(minutes("10:06", "15:45", lambda i: 8.0))
    lt = lot(held=tuple(dip), dials=live, net=0.0, reason="long_term_session_end", closed="15:41")
    plain = e.replay(lt, overrides={"long_term_stop_second_reading": False})
    assert plain.exit.reason == "long_term_stop", "without the second reading the single dip sells at the plain 10% stop"
    got = m.paired_effect([lt], change, "same")
    held = e.replay(lt)                                                         # the live rule: one reading under the line does not sell
    assert held.exit.reason == "long_term_session_end"
    assert got.total == pytest.approx(held.dollars(lt, "same") - plain.dollars(lt, "same")) and got.total > 50, got


def test_the_capability_events_of_an_old_era_day_were_not_read():
    """The review's loader looks back 25 days from the day it is given. Over an era of more than 25 days the events of the first days are read by asking at
    steps, so a level of L2 on 19 Nov is still seen when the run is for 30 Dec."""
    from tbot.storage.db import migrate

    script = _script()
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    migrate(conn)
    old = dt.datetime(2026, 11, 19, 14, 0, tzinfo=dt.UTC)
    conn.execute("INSERT INTO capability_event (at, level, reason) VALUES (?, ?, ?)", (old.isoformat(), "L2", "x"))
    conn.execute("INSERT INTO capability_event (at, level, reason) VALUES (?, ?, ?)", ((old + dt.timedelta(days=40)).isoformat(), "L4", "y"))
    conn.commit()
    got = script._era_capability_events(conn, [dt.date(2026, 11, 19), dt.date(2026, 12, 29), dt.date(2026, 12, 30)])
    assert [str(level) for _, level in got] == ["L2", "L4"], got
    assert script._era_capability_events(conn, []) == []


# ------------------------------------------------------------------------------------------------------------------ S12: the previous close
def test_a_sessions_previous_close_was_the_close_of_the_previous_era_day():
    """30 Nov follows 27 Nov (26 Nov was a holiday). The bars of 27 Nov are not in the era's list when no lot closed that day, and the old code read the
    close of the previous ERA day (25 Nov). The close comes from the previous TRADING session, read when it is not in the list."""
    script = _script()
    d25, d27, d30 = dt.date(2026, 11, 25), dt.date(2026, 11, 27), dt.date(2026, 11, 30)
    closes = {dt.date(2026, 11, 24): 380.0, d25: 391.0, d27: 400.0}
    loaded = []

    def load(day):
        loaded.append(day)
        return [(at("09:30", day), 1.0, 1.0, 1.0, 1.0), (at("15:59", day), 1.0, 1.0, 1.0, closes[day])] if day in closes else None

    bars = {d25: load(d25), d30: [(at("09:30", d30), 1.0, 1.0, 1.0, 1.0)]}
    loaded.clear()
    got = script._previous_closes([d25, d30], bars, load)
    assert got == {d25: 380.0, d30: 400.0}, got
    assert loaded == [dt.date(2026, 11, 24), d27], loaded
    assert script._previous_closes([d30], {}, lambda day: None) == {d30: None}


def test_the_arms_inputs_read_the_previous_era_days_bars(tmp_path, monkeypatch):
    """Through ``_arms_inputs``: the previous close of 30 Nov is the close of 27 Nov, read from the bar file of that day."""
    script = _script()
    from tbot.research import eod_review as er

    closes = {"2026-11-25": 391.0, "2026-11-27": 400.0, "2026-11-24": 380.0}

    def fake(path, *, session, **kw):
        day = pathlib.Path(path).name.removeprefix("webull-").removesuffix(".jsonl")
        if day not in closes:
            return SimpleNamespace(bars=[])
        t0 = session.open
        return SimpleNamespace(bars=[SimpleNamespace(ts=t0, o=1.0, hi=1.0, lo=1.0, c=1.0), SimpleNamespace(ts=t0 + dt.timedelta(minutes=389), o=1.0, hi=1.0,
                                                                                                         lo=1.0, c=closes[day])])

    monkeypatch.setattr(er, "load_final_bars", fake)
    conn = sqlite3.connect(":memory:")
    inputs = script._arms_inputs(conn, tmp_path, [dt.date(2026, 11, 25), dt.date(2026, 11, 30)], ())
    assert inputs.previous_close == {dt.date(2026, 11, 25): 380.0, dt.date(2026, 11, 30): 400.0}, inputs.previous_close


# ------------------------------------------------------------------------------------------------------------------ S13 and the notes
def test_a_fingerprint_depended_on_the_order_the_files_were_walked(tmp_path):
    """On a tree where the walk order is not the path order (``a.py`` is walked before ``a-dir/x.py``, but ``a-dir/`` sorts before ``a.py``), the
    fingerprint is the SHA-256 of the lines sorted by PATH, as ``git ls-tree`` gives them. An unsorted walk gives another digest."""
    m = bid()
    files = {"a.py": b"x = 1\n", "a-dir/x.py": b"y = 2\n", "a/y.py": b"z = 3\n", "__init__.py": b""}
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    for name, data in files.items():
        path = repo / "src" / "tbot" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    blobs = {f"src/tbot/{name}": hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() for name, data in files.items()}
    digest = hashlib.sha256()
    for path in sorted(blobs):
        digest.update(path.encode() + b"\0" + blobs[path].encode("ascii") + b"\n")
    assert list(m._walk_blobs(repo)) != sorted(blobs), "the fixture must make the walk order differ from the path order"
    assert m.read_build(repo).fingerprint == digest.hexdigest()[:12]
    reverse = dict(reversed(list(blobs.items())))
    assert m.fingerprint_of_blobs(reverse) == m.fingerprint_of_blobs(blobs) == digest.hexdigest()[:12]


def test_a_relative_gitdir_in_a_worktree_file_was_resolved_from_the_working_folder(tmp_path, monkeypatch):
    """A worktree's ``.git`` file may name its gitdir RELATIVE to the worktree; it is resolved from the worktree and not from the process's folder."""
    m = bid()
    common = tmp_path / "main" / ".git"
    (common / "worktrees" / "wt").mkdir(parents=True)
    (common / "refs" / "heads").mkdir(parents=True)
    (common / "refs" / "heads" / "feature").write_text("e" * 40 + "\n")
    (common / "worktrees" / "wt" / "HEAD").write_text("ref: refs/heads/feature\n")
    (common / "worktrees" / "wt" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"
    (wt / "src" / "tbot").mkdir(parents=True)
    (wt / "src" / "tbot" / "a.py").write_text("x = 1\n")
    (wt / ".git").write_text("gitdir: ../main/.git/worktrees/wt\n")
    # the process's folder sits two levels down, so "../main/..." read from it names a folder that does not exist (from a sibling of the worktree it
    # would name the same folder and a gitdir left relative could not be told from one resolved from the worktree: mutant 128 survived that form)
    elsewhere = tmp_path / "elsewhere" / "deeper"
    elsewhere.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)
    got = m.read_build(wt)
    assert (got.commit, got.branch) == ("e" * 40, "feature"), (got.commit, got.branch, got.commit_why)


def test_the_direction_share_left_a_flat_day_out():
    """A close exactly at the price known at the decision is not right for a call and not right for a put: it is JUDGED and wrong, never left out."""
    m = cr()
    call = lot(occ="TSLA261218C00420000", entry_spot=390.0)
    put = lot(occ="TSLA261218P00355000", entry_spot=390.0)
    assert m.direction_right(call, close=390.0) is False and m.direction_right(put, close=390.0) is False
    assert m.direction_share([call, put], {MON: 390.0}) == (0, 2)


def test_the_share_of_winning_days_left_out_the_flat_days():
    """A day that nets exactly zero is a DAY: it is in the denominator of the share and of the interval (1 won of 2 days, one of them flat, is 50%, not
    100%), and the text says '1 of 2 days'."""
    t = __import__("tbot.research.target_record", fromlist=["x"])
    rec = t.target_record([t.RealLot(day=D1, net=10.0, hand_sale=False), t.RealLot(day=D1, net=-10.0, hand_sale=False),
                           t.RealLot(day=D2, net=5.0, hand_sale=False)])
    a = rec.account
    assert (a.days, a.won, a.lost, a.flat) == (2, 1, 0, 1)
    assert a.share == pytest.approx(0.5) and a.interval == t.clopper_pearson(1, 2)
    assert "1 of 2 days" in "\n".join(t.render_target_lines(rec))


def test_a_dry_run_start_inside_a_lots_hold_was_read_as_a_restart(tmp_path):
    """A start row that the build named ``dry_run`` (a candidate, ``--once``) is not a restart of the live process: it does not reset the floor's
    memory or the soft counters inside a hold."""
    script = _script()
    from tbot.research import paper_changes as pcs

    trip = _trip(D1)
    inside = dt.datetime(2026, 11, 30, 10, 10, tzinfo=ET)
    later = dt.datetime(2026, 11, 30, 10, 20, tzinfo=ET)
    rows = [pcs.StartRow(inside, "a" * 8, "b" * 12, True), pcs.StartRow(later, "a" * 8, "b" * 12, False)]
    built = script._arm_lot(trip, _paths(trip)[(trip.occ_symbol, trip.closed_at)], _book(D1)[trip.occ_symbol], None, None, rows, None)
    assert built.restarts == (later,), built.restarts


def test_the_interval_overflowed_at_a_thousand_days():
    """``math.comb(n, i)`` times a float overflows near n = 1,030. The binomial terms are summed in log space: 1,500 days have an interval, equal to the
    beta quantile the exact interval is defined by; small counts are unchanged."""
    from scipy import stats

    t = __import__("tbot.research.target_record", fromlist=["x"])
    low, high = t.clopper_pearson(900, 1500)
    assert low == pytest.approx(stats.beta.ppf(0.025, 900, 601), abs=1e-6) and high == pytest.approx(stats.beta.ppf(0.975, 901, 600), abs=1e-6)
    low2, high2 = t.clopper_pearson(2, 6)
    assert round(100 * low2) == 4 and round(100 * high2) == 78
    assert t._binom_cdf(3, 10, 0.3) == pytest.approx(float(stats.binom.cdf(3, 10, 0.3)), abs=1e-12)
    assert t._binom_cdf(1400, 3000, 0.45) == pytest.approx(float(stats.binom.cdf(1400, 3000, 0.45)), abs=1e-9)


def test_the_build_docstring_gave_a_file_count_nobody_counted():
    """The docstring's example said 412 files: the main tree holds about 280 and the W3 worktree 286. It gives no count that the tree contradicts."""
    text = (ROOT / "src" / "tbot" / "ops" / "build_id.py").read_text()
    assert "412 files" not in text
