"""The nightly runner end to end (LEARNING-LOOP T3.1, T3.4, T1.0): small recorded books, rules
registered in a temporary registry, a loop database written, a report written.

Every test is named after the mistake it guards. The three-session world is built and run ONCE per
module (a replay is slow); the tests read what it wrote. Nothing here touches ``~/.trading-bot``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import socket
import sqlite3
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.rules import store
from tbot.shadow_learning.rules.research import inputs
from tbot.shadow_learning.rules.research import nightly as n
from tests._rule_loop_support import write_trials
from tests._rule_replay_support import (
    SEED_DIR,
    make_frozen,
    make_rule,
    minute_bars,
    path_bars,
    rising_open,
)
from tests.test_rule_replay_session import D1, D2, EVERY, World, _ramp

D3 = dt.date(2026, 11, 17)
REGISTERED = dt.datetime(2026, 11, 12, 20, 0, tzinfo=ET)
NOW = dt.datetime(2026, 11, 18, 17, 30, tzinfo=ET)
"""The evening AFTER the last session (17 Nov): a session is replayed from the evening of the next
day, when the bot has written its last minutes (the 06:00 restart)."""
SWITCH = {"rule_loop_enabled": True, "databento_budget_usd": 100.0}


# ----------------------------------------------------------------------------- the worlds
def _register(rules_root: Path, trials: Path, seed: str, **blocks) -> None:
    out = store.register(rules_root, make_rule(seed, make_frozen(), **blocks),
                         trials_json=trials, now=REGISTERED)
    assert isinstance(out, store.Registration), getattr(out, "reason", out)


def _ledger(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE databento_spend (id INTEGER PRIMARY KEY, state TEXT, "
                 "reserved_usd REAL, settled_usd REAL)")
    conn.execute("INSERT INTO databento_spend(state, reserved_usd, settled_usd) VALUES "
                 "('SETTLED', 30.0, 33.0), ('REFUSED', 5.0, NULL)")
    conn.commit()
    conn.close()


class Site:
    """One temporary installation: a recorded book, bars, a registry, a ledger and an out folder."""

    def __init__(self, root: Path, world: World, seeds=("long_term@one_a_day",
                                                        "long_term@base")) -> None:
        self.root = root
        self.world = world
        self.out = root / "out"
        self.rules = self.out / "rules"
        self.trials = write_trials(root, 3)
        self.ledger = root / "tbot.sqlite3"
        self.cache = root / "config_cache.json"
        self.cache.write_text("{}")
        self.lock = world.data / "tbot.lock"
        _ledger(self.ledger)
        world.write()
        for seed in seeds:
            _register(self.rules, self.trials, seed)

    def config(self, **over) -> n.NightlyConfig:
        kw = dict(out_dir=self.out, data_dir=self.world.data, book_root=self.world.root,
                  rules_root=self.rules, trials_json=self.trials, config_cache=self.cache,
                  ledger_path=self.ledger, s6_resamples=300, switch_values=SWITCH,
                  bot_lock=self.lock)
        kw.update(over)
        return n.NightlyConfig(**kw)

    def set_restart(self, when: dt.datetime | None) -> None:
        """The bot's lock file: rewritten at each start, so its mtime is the last start. ``None``
        removes it."""
        import os
        if when is None:
            self.lock.unlink(missing_ok=True)
            return
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        self.lock.write_text("")
        os.utime(self.lock, (when.timestamp(), when.timestamp()))

    def run(self, now=NOW, restart="auto", **over) -> n.NightlyResult:
        """Run the nightly. By default the bot's last start is the latest 06:00 Eastern before
        ``now`` (it restarts every morning); ``restart`` overrides it (an instant, or ``None`` for
        no lock file)."""
        if restart == "auto":
            at = dt.datetime.combine(now.astimezone(ET).date(), dt.time(6, 0), tzinfo=ET)
            restart = at if at <= now else at - dt.timedelta(days=1)
        self.set_restart(restart)
        self.lock_mtime_ns_before_run = (self.lock.stat().st_mtime_ns if self.lock.exists()
                                         else None)
        run_kw = {k: over.pop(k) for k in ("clock", "swap_free_mb", "freeze") if k in over}
        run_kw.setdefault("swap_free_mb", lambda: 8192.0)
        return n.run_nightly(self.config(**over), now=now, **run_kw)

    def db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.out / "rule_loop.sqlite3")


def _normal_world(root: Path) -> World:
    """D1 judged (buy and hold), D2 degraded (a 30-minute book at -8%), D3 judged (a +20% ramp:
    the long_term target fires and the lot is sold)."""
    world = World(root)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1]] * 390)
    world.bars[D3] = path_bars(D3, [up[-1]] * 390, up[-1])
    world.book(D1, EVERY)
    world.book(D2, range(1, 31, 3), scale=lambda m: 0.92)
    world.book(D3, EVERY, scale=_ramp(30, 40, 1.20))
    return world


def _tiny_world(root: Path, *, d1=range(1, 10, 3), d2=range(1, 10, 3), d3=range(1, 10, 3)) -> World:
    """Sessions with three snapshots each: degraded and fast to replay."""
    world = World(root)
    up = rising_open() + [rising_open()[-1]] * 330
    world.path(D1, up)
    world.path(D2, [up[-1]] * 390)
    world.bars[D3] = path_bars(D3, [up[-1]] * 390, up[-1])
    for day, minutes in ((D1, d1), (D2, d2), (D3, d3)):
        if minutes is not None:
            world.book(day, minutes)
    return world


def _tree(*roots: Path) -> dict[str, str]:
    """Every file under ``roots``: its path and the digest of its bytes."""
    out = {}
    for root in roots:
        if root.is_file():
            out[str(root)] = hashlib.sha256(root.read_bytes()).hexdigest()
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file():
                out[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _dump(conn: sqlite3.Connection) -> dict[str, list]:
    """Every row of every table, minus the wall-clock stamps of the run table."""
    out = {}
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                 "ORDER BY name").fetchall():
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        if table == "run":
            cols = [c for c in cols if c not in ("started_at", "completed_at")]
        names = ", ".join(cols)
        out[table] = conn.execute(f"SELECT {names} FROM {table} ORDER BY {names}").fetchall()
    return out


@pytest.fixture(scope="module")
def night(tmp_path_factory):
    root = tmp_path_factory.mktemp("nightly")
    site = Site(root, _normal_world(root))
    site.set_restart(dt.datetime(2026, 11, 18, 6, 0, tzinfo=ET))   # the bot's morning start (the lock)
    inputs_before = _tree(site.world.root, site.world.data, site.ledger)
    attempts: list[str] = []
    real_connect, real_create, real_resolve = (socket.socket.connect, socket.create_connection,
                                               socket.getaddrinfo)

    def deny(*a, **k):
        attempts.append("socket")
        raise OSError("the nightly may not open a socket")
    socket.socket.connect = deny                       # type: ignore[method-assign]
    socket.create_connection = deny                    # type: ignore[assignment]
    socket.getaddrinfo = deny                          # type: ignore[assignment]
    try:
        before_out = _tree(site.out)
        result = site.run()
    finally:
        socket.socket.connect = real_connect           # type: ignore[method-assign]
        socket.create_connection = real_create
        socket.getaddrinfo = real_resolve
    return {"site": site, "result": result, "attempts": attempts, "inputs_before": inputs_before,
            "before_out": before_out}


# ------------------------------------------------------------------------------ what it wrote
def test_the_nightly_did_not_replay_each_session_in_order(night):
    result = night["result"]
    assert result.exit_code == 0, result.lines
    assert result.sessions == [D1, D2, D3]
    db = night["site"].db()
    assert db.execute("SELECT session_date, recorded, judged FROM session ORDER BY 1"
                      ).fetchall() == [(D1.isoformat(), 1, 1), (D2.isoformat(), 1, 0),
                                       (D3.isoformat(), 1, 1)]
    assert db.execute("SELECT session_date, status FROM run ORDER BY 1").fetchall() == [
        (d.isoformat() + "", "complete") for d in (D1, D2, D3)]


def test_the_run_was_not_complete_when_its_rows_were_written(night):
    db = night["site"].db()
    for run_id, completed, status, digest in db.execute(
            "SELECT run_id, completed_at, status, frozen_input_hash FROM run").fetchall():
        assert completed is not None and status == "complete"
        assert run_id.endswith("#" + digest[:12])


def _results(db, rule_id):
    return {row[0]: row for row in db.execute(
        "SELECT session_date, judged, exposure, lots, net, closed_net, carried_net, reason_none, "
        "raw_net FROM session_result WHERE rule_id = ? ORDER BY session_date", (rule_id,))}


def test_a_degraded_session_dropped_p_and_l(night):
    db = night["site"].db()
    r = _results(db, "long_term@one_a_day")
    d1, d2, d3 = r[D1.isoformat()], r[D2.isoformat()], r[D3.isoformat()]
    assert d1[1] == 1 and d1[2] == 1 and d1[4] is not None
    assert d2[1] == 0 and d2[2] == 0 and d2[4] is None and d2[6] is None      # no value, not zero
    assert d2[7].startswith("degraded:") and d2[8] != 0.0                      # something happened
    assert d3[1] == 1 and d3[6] == pytest.approx(d2[8])                        # carried into D3
    (pnl,) = db.execute("SELECT pnl FROM lot WHERE rule_id='long_term@one_a_day' AND "
                        "status='closed'").fetchone()
    assert d1[4] + d3[4] == pytest.approx(pnl)           # the sessions add up to the lot's whole net


def test_a_degraded_session_counted_toward_the_clock_or_exposure(night):
    db = night["site"].db()
    r = _results(db, "long_term@one_a_day")
    assert r[D2.isoformat()][2] == 0                     # a degraded session is not exposure
    assert r[D3.isoformat()][2] == 1


def test_the_session_net_of_a_rule_with_a_lot_closed_in_a_degraded_session_was_lost(night):
    db = night["site"].db()
    r = _results(db, "long_term@one_a_day")
    assert r[D3.isoformat()][5] is not None              # closed-lot net shown beside the net
    assert r[D3.isoformat()][4] != r[D3.isoformat()][5]  # the carried degraded change is in the net


def test_a_control_was_stored_as_a_rule(night):
    db = night["site"].db()
    kinds = dict(db.execute("SELECT DISTINCT rule_id, kind FROM session_result").fetchall())
    assert kinds == {"long_term@base": "control", "long_term@one_a_day": "rule"}
    assert db.execute("SELECT COUNT(*) FROM stage WHERE rule_id = 'long_term@base'"
                      ).fetchone() == (0,)               # a control has no stage


def test_a_candidate_waited_for_a_slot_and_its_clock_began_late(night):
    db = night["site"].db()
    rows = db.execute("SELECT stage, entered_at, reason FROM stage WHERE "
                      "rule_id='long_term@one_a_day'").fetchall()
    assert [(r[0], r[1]) for r in rows] == [
        ("S4", REGISTERED.astimezone(dt.UTC).isoformat())]
    assert "without S1-S3" in rows[0][2]


def test_a_lot_row_lacked_the_lots_whole_story(night):
    db = night["site"].db()
    rows = db.execute("SELECT session_date, status, counted, contribution FROM lot WHERE "
                      "rule_id='long_term@one_a_day' ORDER BY session_date").fetchall()
    assert [r[0] for r in rows] == [D1.isoformat(), D2.isoformat(), D3.isoformat()]
    assert [r[1] for r in rows] == ["open", "open", "closed"] and all(r[2] == 1 for r in rows)
    assert rows[1][3] is not None                        # D2's change is on the lot, never dropped


def test_the_exit_value_record_stopped_at_the_sale(night):
    db = night["site"].db()
    held = db.execute("SELECT session_date, n_points, n_seen, truncated FROM exit_value WHERE "
                      "rule_id='long_term@one_a_day' AND phase='held' ORDER BY session_date"
                      ).fetchall()
    assert [h[0] for h in held] == [D1.isoformat(), D2.isoformat(), D3.isoformat()]
    assert all(h[1] > 0 and h[1] <= 120 for h in held)
    after = db.execute("SELECT session_date, n_points FROM exit_value WHERE phase='after_sale' "
                       "AND rule_id='long_term@one_a_day'").fetchall()
    assert [a[0] for a in after] == [D3.isoformat()] and after[0][1] > 0   # to the session's close
    (points_json,) = db.execute("SELECT points_json FROM exit_value WHERE phase='held' AND "
                                "rule_id='long_term@one_a_day' AND session_date=?",
                                (D3.isoformat(),)).fetchone()
    last = json.loads(points_json)[-1]
    assert last.get("sold") is True and last["gain"] > 0
    assert db.execute("SELECT active, ended_on FROM exit_watch WHERE "
                      "rule_id='long_term@one_a_day'").fetchall() == [(1, None)]


def test_a_matched_random_arm_was_given_an_exit_value_record(night):
    # the rule bought one lot; each of its 48 random arm lots is numbered from 1 in a book of its
    # own, so a record for one would show a second lot number under the rule
    db = night["site"].db()
    lots = db.execute("SELECT DISTINCT lot_no FROM exit_value WHERE "
                      "rule_id='long_term@one_a_day'").fetchall()
    assert lots == [(1,)]


def test_a_lot_of_a_judged_session_was_marked_not_counted(night):
    db = night["site"].db()
    assert db.execute("SELECT COUNT(*) FROM lot WHERE counted = 0").fetchone() == (0,)


# ------------------------------------------------------------------------------- the report
def test_the_report_was_not_written_for_the_last_session(night):
    out = night["site"].out
    latest = json.loads((out / "rule_loop" / "latest.json").read_text())
    dated = json.loads((out / "rule_loop" / f"{D3.isoformat()}.json").read_text())
    assert latest == dated and latest["session_date"] == D3.isoformat()
    assert latest["schema"] == "rule_loop_report/1" and latest["run_complete"] is True
    assert latest["run_id"].startswith(D3.isoformat())
    assert latest["failure_check"] == {"status": "not_run", "detail": "T5.6 not built"}
    assert latest["coverage"]["judged"] is True and latest["coverage"]["share"] >= 0.9
    assert latest["spend"] == {"counted_dollars": 33.0, "guard_dollars": 100.0}
    assert latest["registry"]["registered"] == 2 and latest["registry"]["controls"] == 1
    rows = {r["rule_id"]: r for r in latest["rules"]}
    assert rows["long_term@base"]["kind"] == "control"
    mine = rows["long_term@one_a_day"]
    assert mine["kind"] == "rule" and mine["stage"] == "S4" and mine["origin"] == "claude"
    assert mine["exposure_sessions"] == 2 and mine["judged_sessions"] == 2
    assert mine["carried_net"] == pytest.approx(
        _results(night["site"].db(), "long_term@one_a_day")[D3.isoformat()][6])
    assert latest["growth"]["sessions_replayed"] == 3


def test_the_report_named_a_session_with_no_data_a_pass(night):
    latest = json.loads((night["site"].out / "rule_loop" / "latest.json").read_text())
    assert latest["funnel"]["S1"] == 0 and latest["funnel"]["S2"] == 0
    assert latest["funnel"]["S6"] == 0 and latest["funnel"]["S7"] == 0
    assert set(latest["stages_not_available"]) == {"S1", "S2", "S7"}
    assert all(v.startswith("not available: needs ") for v in latest["stages_not_available"
                                                                  ].values())


# ------------------------------------------------------------- isolation (T1.0 for the nightly)
def test_the_nightly_opened_a_socket(night):
    assert night["attempts"] == []


def test_the_nightly_changed_a_byte_of_what_it_reads(night):
    site = night["site"]
    assert _tree(site.world.root, site.world.data, site.ledger) == night["inputs_before"]
    # the bot's lock file: its modified time IS the bot's last start, so a nightly that touched it
    # (a write, a utime, an open for append) would make every session look final. The bytes above
    # cannot show that; the stamp can. It is read just before the nightly starts.
    assert site.lock.stat().st_mtime_ns == site.lock_mtime_ns_before_run


def test_the_nightly_wrote_outside_its_three_locations(night):
    site = night["site"]
    after = _tree(site.out)
    changed = {p for p, digest in after.items() if night["before_out"].get(p) != digest}
    assert changed, "nothing was written"
    stray = []
    for path in sorted(changed):
        parts = Path(path).relative_to(site.out).parts
        if parts[0] in ("rule_loop", "rules") and len(parts) > 1:
            continue
        if parts == ("rule_loop.sqlite3",):
            continue
        stray.append(path)
    assert stray == [], stray
    # the registry kept its registered files: nothing was rewritten
    for path in (site.rules / "registered").glob("*.json"):
        assert night["before_out"][str(path)] == after[str(path)]


def test_the_nightly_read_the_live_ledger_without_a_copy(night):
    site = night["site"]
    copy = site.out / "rule_loop" / n.LEDGER_COPY
    assert copy.exists() and copy != site.ledger
    assert copy.read_bytes() != b""
    # opened read only: the live ledger file is byte for byte what it was (checked above)


def test_a_second_run_replayed_a_session_again(night):
    site = night["site"]
    before = _dump(site.db())
    again = site.run()
    assert again.exit_code == 0 and again.sessions == []
    assert any("nothing to replay" in line for line in again.lines)
    assert _dump(site.db()) == before


def test_a_rerun_wrote_different_rows(night):
    site = night["site"]
    before = _dump(site.db())
    report_before = (site.out / "rule_loop" / "latest.json").read_text()
    again = site.run(rerun_session=D3)
    assert again.exit_code == 0 and again.sessions == [D3], again.lines
    assert _dump(site.db()) == before
    after = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    old = json.loads(report_before)
    for key in ("rules", "funnel", "registry", "coverage", "retirements", "mistakes", "run_id"):
        assert after[key] == old[key], key


def test_a_rerun_of_an_older_session_made_later_ones_stale(night):
    site = night["site"]
    again = site.run(rerun_session=D1)
    assert again.exit_code == 1 and "only the newest replayed session" in " ".join(again.lines)


# ------------------------------------------------------------------- refusals write nothing
def test_the_nightly_ran_in_the_forbidden_hours(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    before = _tree(site.out)
    result = site.run(now=dt.datetime(2026, 11, 18, 5, 50, tzinfo=ET))
    assert result.exit_code == 1 and "compacted" in result.lines[0]
    assert _tree(site.out) == before and not (site.out / "rule_loop.sqlite3").exists()


def test_the_nightly_started_in_market_hours(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(now=dt.datetime(2026, 11, 17, 11, 0, tzinfo=ET))
    assert result.exit_code == 1 and "16:20" in result.lines[0]
    assert not (site.out / "rule_loop.sqlite3").exists()


def test_the_nightly_ran_with_the_switch_missing(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(switch_values={"profile": "paper"})
    assert result.exit_code == 0 and "OFF" in result.lines[0]
    assert "not in the configuration" in result.lines[0]
    assert not (site.out / "rule_loop.sqlite3").exists()
    assert not (site.out / "rule_loop").exists()


def test_the_nightly_ran_with_the_switch_off(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(switch_values={"rule_loop_enabled": False})
    assert result.exit_code == 0 and "OFF" in result.lines[0]
    assert not (site.out / "rule_loop.sqlite3").exists()


def test_the_nightly_ran_with_under_a_gigabyte_of_swap(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(swap_free_mb=lambda: 829.5)
    assert result.exit_code == 1 and "830 MB" in result.lines[0]
    assert not (site.out / "rule_loop.sqlite3").exists()


def test_two_nightlies_ran_at_once(tmp_path):
    import fcntl
    site = Site(tmp_path, _tiny_world(tmp_path))
    folder = site.out / "rule_loop"
    folder.mkdir(parents=True)
    with (folder / n.LOCK_NAME).open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = site.run()
    assert result.exit_code == 1 and "holds the lock" in result.lines[-1]
    assert not (site.out / "rule_loop.sqlite3").exists()


# -------------------------------------------------------------------- stopping between steps
def _clock(*instants):
    calls = {"n": 0}

    def clock():
        calls["n"] += 1
        return instants[min(calls["n"], len(instants)) - 1]
    return clock


def test_the_nightly_went_on_after_nine_in_the_morning(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    late = dt.datetime(2026, 11, 19, 9, 1, tzinfo=ET)
    result = site.run(clock=_clock(NOW, late))
    assert result.exit_code == 1 and result.sessions == [D1]
    assert any("STOPPED before 2026-11-16" in x and "09:00" in x for x in result.lines)
    db = site.db()
    assert db.execute("SELECT session_date FROM session").fetchall() == [(D1.isoformat(),)]
    report = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    assert report["session_date"] == D1.isoformat() and report["run_complete"] is True
    assert any("stopped early" in note for note in report["notes"])


def test_the_nightly_took_up_the_next_nights_work_from_where_it_stopped(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    first = site.run(clock=_clock(NOW, dt.datetime(2026, 11, 19, 9, 1, tzinfo=ET)))
    assert first.sessions == [D1]
    second = site.run(now=dt.datetime(2026, 11, 18, 18, 0, tzinfo=ET))
    assert second.exit_code == 0 and second.sessions == [D2, D3]


def test_the_nightly_ran_on_when_swap_ran_out_between_steps(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    readings = iter([8192.0, 500.0, 500.0, 500.0])
    result = site.run(swap_free_mb=lambda: next(readings))
    assert result.exit_code == 1 and result.sessions == [D1]
    assert any("500 MB" in x and "P23" in x for x in result.lines)


def test_the_nightly_ran_past_its_budget_between_steps(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(clock=_clock(NOW, NOW + dt.timedelta(minutes=46)))
    assert result.sessions == [D1] and any("budget" in x for x in result.lines)


def test_the_nightly_took_more_sessions_than_it_was_told(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(max_sessions=2)
    assert result.sessions == [D1, D2]
    assert any("--max-sessions" in x for x in result.lines)


# ------------------------------------------------------------- unrecorded and unreadable days
def test_a_session_with_no_recording_stopped_the_nightly(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path, d2=None))
    result = site.run()
    assert result.exit_code == 0 and result.sessions == [D1, D2, D3], result.lines
    assert any(f"{D2}: SKIPPED" in x for x in result.lines)
    db = site.db()
    rows = db.execute("SELECT session_date, recorded, judged, coverage FROM session ORDER BY 1"
                      ).fetchall()
    assert [(r[0], r[1]) for r in rows] == [(D1.isoformat(), 1), (D2.isoformat(), 0),
                                            (D3.isoformat(), 1)]
    assert rows[1][3] == 0.0                              # no snapshot: coverage zero, not unknown
    assert db.execute("SELECT COUNT(*) FROM run WHERE session_date=?", (D2.isoformat(),)
                      ).fetchone() == (0,)                # a skipped day is not a run
    assert db.execute("SELECT COUNT(*) FROM session_result WHERE session_date=?",
                      (D3.isoformat(),)).fetchone()[0] == 2          # D3 replayed across the gap


def test_an_unreadable_book_file_was_skipped_like_an_unrecorded_day(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    real = inputs.freeze_session

    def freeze(**kw):
        if kw["session"] == D2:
            raise inputs.FrozenInputError("a book file could not be read")
        return real(**kw)
    result = site.run(freeze=freeze)
    assert result.exit_code == 2 and result.sessions == [D1]
    assert any(f"FAILED {D2}" in x for x in result.lines)
    db = site.db()
    assert db.execute("SELECT run_id, status FROM run WHERE status='failed'").fetchall() == [
        (f"{D2.isoformat()}#failed", "failed")]
    assert db.execute("SELECT COUNT(*) FROM session WHERE session_date=?", (D2.isoformat(),)
                      ).fetchone() == (0,)
    failure = json.loads(db.execute("SELECT value FROM meta WHERE key='last_failure'"
                                    ).fetchone()[0])
    assert failure["session"] == D2.isoformat() and "could not be read" in failure["reason"]
    report = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    assert report["session_date"] == D2.isoformat() and report["run_complete"] is False
    assert any("FAILED" in note for note in report["notes"])
    # the next night starts from the failed session, not past it
    again = site.run(now=dt.datetime(2026, 11, 18, 18, 0, tzinfo=ET))
    assert again.sessions == [D2, D3]


def test_a_lot_opened_in_a_degraded_session_was_counted(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, range(1, 80, 3))                           # 79 of 390 minutes: degraded
    site = Site(tmp_path, world, seeds=("long_term@one_a_day",))
    result = site.run(now=dt.datetime(2026, 11, 17, 17, 30, tzinfo=ET))
    assert result.exit_code == 0 and result.sessions == [D1, D2], result.lines   # D1: no book
    db = site.db()
    assert db.execute("SELECT judged, exposure, lots, net, reason_none FROM session_result"
                      ).fetchone()[:4] == (0, 0, 0, None)
    assert db.execute("SELECT counted, contribution, status FROM lot").fetchall() == [
        (0, None, "open")]                                    # shown, with all its P&L, not counted
    body = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    row = body["rules"][0]
    assert row["net_today"] is None and row["lots_today"] == 0
    assert row["reason_none"].startswith("degraded:")


# -------------------------------------------------------------------- retired rules run out
def test_a_retired_rule_took_an_entry_or_lost_its_registry_line(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path), seeds=("long_term@one_a_day",
                                                        "long_term@flat1540"))
    from tbot.shadow_learning.rules.research import loop_db
    db = loop_db.open_db(site.out)
    db.execute("INSERT INTO stage(rule_id, version, rule_hash, stage, entered_at, reason) "
               "VALUES ('long_term@flat1540', 1, 'h', 'RETIRED', ?, 'S5 test')",
               (loop_db.utc_iso(REGISTERED),))
    db.close()
    result = site.run()
    assert any("registry: retired long_term@flat1540" in x for x in result.lines)
    log = store.read_log(site.rules)
    assert [e["rule_id"] for e in log if e["event"] == "retired"] == ["long_term@flat1540"]
    rows = site.db().execute("SELECT DISTINCT rule_id FROM session_result").fetchall()
    assert rows == [("long_term@one_a_day",)]              # the retired rule was not replayed
    assert store.standing(site.rules).candidates == 1       # and its slot is free in the registry


def test_a_rule_that_cannot_be_replayed_was_dropped_without_a_word(tmp_path):
    root = tmp_path
    world = _tiny_world(root)
    site = Site(root, world, seeds=("long_term@base",))
    raw = json.loads((SEED_DIR / "long_term@one_a_day.json").read_text())
    raw["rule_id"], raw["paper_setting"] = "agree_two", None
    raw["exit"]["rungs"] = [{"kind": "target", "fraction": "base"},
                            {"kind": "give_back", "fraction": 0.25}]
    raw["exit"]["agree"] = 2
    path = root / "agree_two.json"
    path.write_text(json.dumps(raw))
    from tbot.shadow_learning.rules import schema as sc
    rule = sc.validate_rule(json.loads(path.read_text()), frozen=make_frozen())
    assert not isinstance(rule, sc.Refusal), rule
    assert isinstance(store.register(site.rules, rule, trials_json=site.trials, now=REGISTERED),
                      store.Registration)
    result = site.run()
    assert result.exit_code == 0
    body = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    row = next(r for r in body["rules"] if r["rule_id"] == "agree_two")
    assert row["reason_none"].startswith("not replayable:") and row["net_today"] is None


def test_a_rule_registered_after_a_session_opened_was_replayed_in_it(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path), seeds=("long_term@one_a_day",))
    late = dt.datetime(2026, 11, 16, 12, 0, tzinfo=ET)              # during D2's session
    out = store.register(site.rules, make_rule("long_term@flat1540", make_frozen()),
                         trials_json=site.trials, now=late)
    assert isinstance(out, store.Registration)
    site.run()
    first = dict(site.db().execute("SELECT rule_id, MIN(session_date) FROM session_result "
                                   "GROUP BY rule_id").fetchall())
    assert first["long_term@one_a_day"] == D1.isoformat()
    assert first["long_term@flat1540"] == D3.isoformat()       # the first session that opens after


def test_a_retired_rules_open_lot_was_dropped_or_left_unmanaged(tmp_path):
    # D2 buys a lot (the book is thin, so the lot is not counted); the rule is retired after D2's
    # close; D3 must still replay it, to run the lot out, and must give it no new entry
    world = World(tmp_path)
    flat = rising_open()[-1]
    world.path(D2, rising_open() + [flat] * 330)
    world.bars[D3] = path_bars(D3, [flat] * 390, flat)
    world.book(D2, range(1, 80, 3))
    world.book(D3, range(1, 80, 3))
    site = Site(tmp_path, world, seeds=("long_term@one_a_day",))
    first = site.run(now=dt.datetime(2026, 11, 17, 17, 30, tzinfo=ET))
    assert first.sessions == [D1, D2], first.lines
    db = site.db()
    assert db.execute("SELECT COUNT(*) FROM lot WHERE session_date=? AND status='open'",
                      (D2.isoformat(),)).fetchone() == (1,)
    cutoff = dt.datetime.combine(D2, dt.time(16, 5), tzinfo=ET).astimezone(dt.UTC).isoformat()
    db.execute("INSERT INTO stage(rule_id, version, rule_hash, stage, entered_at, reason) "
               "VALUES ('long_term@one_a_day', 1, 'h', 'RETIRED', ?, 'S5 test')", (cutoff,))
    db.commit()
    second = site.run(now=dt.datetime(2026, 11, 18, 17, 30, tzinfo=ET))
    assert second.exit_code == 0 and second.sessions == [D3], second.lines
    rows = site.db().execute("SELECT session_date, lot_no, status FROM lot WHERE session_date=?",
                             (D3.isoformat(),)).fetchall()
    assert rows == [(D3.isoformat(), 1, "open")]           # the old lot, managed; no second lot
    assert site.db().execute("SELECT COUNT(*) FROM session_result WHERE session_date=?",
                             (D3.isoformat(),)).fetchone() == (1,)    # the retired rule was run out
    body = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    assert [r["rule_id"] for r in body["rules"]] == []      # not an active rule any more


def test_a_report_for_a_session_nobody_recorded_claimed_a_complete_run(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path, d3=None))
    result = site.run()
    assert result.exit_code == 0 and result.sessions == [D1, D2, D3]
    body = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    assert body["session_date"] == D3.isoformat()
    assert body["run_complete"] is False and body["run_id"] is None     # no run, so no marker
    assert body["coverage"]["reason"].startswith("not recorded:")
    assert body["coverage"]["share"] == 0.0 and body["coverage"]["judged"] is False
    assert any("was not recorded and was skipped" in note for note in body["notes"])


# ----------------------------------------------- one day of lag, a volatility for every session
def test_the_nightly_froze_a_session_before_the_bot_wrote_its_last_minutes(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(now=dt.datetime(2026, 11, 17, 17, 30, tzinfo=ET))    # evening of D3 itself
    assert result.exit_code == 0 and result.sessions == [D1, D2], result.lines
    db = site.db()
    assert db.execute("SELECT COUNT(*) FROM session WHERE session_date=?", (D3.isoformat(),)
                      ).fetchone() == (0,)                   # no row for a day that is not final
    assert db.execute("SELECT COUNT(*) FROM run WHERE session_date=?", (D3.isoformat(),)
                      ).fetchone() == (0,)
    assert not (site.out / "rule_loop" / f"{D3.isoformat()}.json").exists()
    next_evening = site.run(now=dt.datetime(2026, 11, 18, 17, 30, tzinfo=ET))
    assert next_evening.sessions == [D3]                     # replayed once the day after is over


def test_a_session_with_no_chain_was_left_out_of_the_volatility_calendar(tmp_path):
    world = _tiny_world(tmp_path, d2=None)
    world.bars[D2] = minute_bars(D2, seed=3)                  # a real day of bars, no option book
    site = Site(tmp_path, world)
    result = site.run()
    assert result.exit_code == 0 and result.sessions == [D1, D2, D3], result.lines
    db = site.db()
    recorded, vol, close = db.execute(
        "SELECT recorded, realised_vol, close_price FROM session WHERE session_date=?",
        (D2.isoformat(),)).fetchone()
    assert recorded == 0 and vol is not None and vol > 0.0 and close is not None
    assert db.execute("SELECT close_price FROM daily_close WHERE session_date=?",
                      (D2.isoformat(),)).fetchone() == (close,)
    from tbot.shadow_learning.rules.research import stage_engine
    early = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
    calendar = stage_engine.volatility_calendar(db, early)
    assert D2 in [c.session for c in calendar]               # the day with no chain is in it


def test_a_session_with_too_few_bars_was_given_a_volatility(tmp_path):
    world = _tiny_world(tmp_path, d2=None)
    world.bars[D2] = minute_bars(D2, seed=3, n=20)            # 20 bars: not enough to read
    site = Site(tmp_path, world)
    site.run()
    db = site.db()
    assert db.execute("SELECT realised_vol, close_price FROM session WHERE session_date=?",
                      (D2.isoformat(),)).fetchone() == (None, None)
    assert db.execute("SELECT COUNT(*) FROM daily_close WHERE session_date=?",
                      (D2.isoformat(),)).fetchone() == (0,)


def test_the_nightly_wrote_a_report_for_the_last_session_only(night):
    out = night["site"].out / "rule_loop"
    for day in (D1, D2, D3):
        body = json.loads((out / f"{day.isoformat()}.json").read_text())
        assert body["session_date"] == day.isoformat()
    first = json.loads((out / f"{D1.isoformat()}.json").read_text())
    last = json.loads((out / f"{D3.isoformat()}.json").read_text())
    assert first["run_id"].startswith(D1.isoformat()) and last["run_id"].startswith(
        D3.isoformat())
    mine_1 = next(r for r in first["rules"] if r["rule_id"] == "long_term@one_a_day")
    mine_3 = next(r for r in last["rules"] if r["rule_id"] == "long_term@one_a_day")
    assert mine_1["exposure_sessions"] == 1 and mine_3["exposure_sessions"] == 2
    assert json.loads((out / "latest.json").read_text()) == last


def test_coverage_minutes_assumed_a_390_minute_session():
    assert n.session_minutes(dt.date(2026, 11, 17)) == 390
    assert n.session_minutes(dt.date(2026, 11, 27)) == 210            # the 13:00 close
    assert n.coverage_minutes(dt.date(2026, 11, 27), 1.0) == 210
    assert n.coverage_minutes(dt.date(2026, 11, 27), 0.5) == 105
    assert n.coverage_minutes(dt.date(2026, 11, 17), 0.8) == 312


# ------------------------------------------------ finality needs a restart since the close (F1)
def test_a_friday_session_was_frozen_before_the_monday_restart_wrote_its_tail_in_a_run(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    friday_restart = dt.datetime(2026, 11, 13, 6, 0, tzinfo=ET)
    saturday = site.run(now=dt.datetime(2026, 11, 14, 16, 25, tzinfo=ET), restart=friday_restart)
    assert saturday.exit_code == 0 and saturday.sessions == [], saturday.lines
    db = site.db()
    assert db.execute("SELECT COUNT(*) FROM session").fetchone() == (0,)   # D1 (Friday) not frozen
    monday = site.run(now=dt.datetime(2026, 11, 16, 17, 30, tzinfo=ET),
                      restart=dt.datetime(2026, 11, 16, 6, 0, tzinfo=ET))
    assert monday.sessions == [D1], monday.lines                          # frozen once Monday ran


def test_a_session_was_frozen_before_the_bot_restarted_after_its_close_in_a_run(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(now=dt.datetime(2026, 11, 17, 17, 30, tzinfo=ET),
                      restart=dt.datetime(2026, 11, 16, 6, 0, tzinfo=ET))   # before Monday's close
    assert result.sessions == [D1], result.lines                  # Friday, not Monday
    assert site.db().execute("SELECT COUNT(*) FROM session WHERE session_date=?",
                             (D2.isoformat(),)).fetchone() == (0,)
    later = site.run(now=dt.datetime(2026, 11, 17, 18, 0, tzinfo=ET),
                     restart=dt.datetime(2026, 11, 17, 6, 0, tzinfo=ET))
    assert later.sessions == [D2]


def test_a_session_was_called_final_with_no_lock_file_in_a_run(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(restart=None)
    assert result.exit_code == 0 and result.sessions == []
    assert any(line.startswith("WAITING:") and "tbot.lock" in line for line in result.lines)
    assert not any("nothing to replay" in line for line in result.lines)
    assert site.db().execute("SELECT COUNT(*) FROM session").fetchone() == (0,)


# --------------------------------------------------- the MACD-cross record (LEARNING-LOOP T1.5, G12)
def test_the_nightly_report_dropped_the_macd_cross_record(night):
    """One more key in the report, from the sessions the nightly replayed; the contract's keys all
    stay."""
    body = json.loads((night["site"].out / "rule_loop" / "latest.json").read_text())
    record = body["macd_cross_record"]
    assert record["sessions"] == 3 and record["horizon_minutes"] == 60
    assert record["status"] == "insufficient" and record["hit_rate"] is None
    assert record["sessions_without_record"] == 0 and record["sessions_with_an_error"] == 0
    assert "no slot, no rule, no judgement" in record["label"]
    assert set(body) >= {"schema", "session_date", "written_at", "run_id", "run_complete",
                         "coverage", "registry", "funnel", "rules", "retirements", "mistakes",
                         "spend", "failure_check", "notes"}


def test_the_macd_cross_record_was_stored_apart_from_its_session(night):
    """Each replayed session keeps its own record beside its notes, so a re-run replaces it and the
    report sums the sessions it is asked about."""
    db = night["site"].db()
    rows = db.execute("SELECT session_date, notes_json FROM session WHERE recorded = 1 "
                      "ORDER BY session_date").fetchall()
    assert [r[0] for r in rows] == [D1.isoformat(), D2.isoformat(), D3.isoformat()]
    for day, notes in rows:
        got = json.loads(notes)["macd_cross"]
        assert got["session"] == day and got["horizon_minutes"] == 60 and got["error"] is None
        assert got["bars_read"] > 0
        # the cutoff the report reads is still there beside it
        assert "cutoff_utc" in json.loads(notes)


def test_a_failed_macd_cross_record_stopped_the_nightly(tmp_path, monkeypatch):
    """A record that raises is a stated gap in the report; the replay, the stages and the
    report all go on."""
    from tbot.shadow_learning.rules.research import macd_cross_record

    def boom(*args, **kwargs):
        raise RuntimeError("the record is broken")

    monkeypatch.setattr(macd_cross_record, "session_record", boom)
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run()
    assert result.exit_code == 0 and result.sessions == [D1, D2, D3], result.lines
    body = json.loads((site.out / "rule_loop" / "latest.json").read_text())
    assert body["run_complete"] is True
    assert body["macd_cross_record"]["sessions_with_an_error"] == 3
    assert body["macd_cross_record"]["status"] == "insufficient"
    assert any("macd_cross" in line for line in result.lines)


_RIGHT = {"session": "2026-11-16", "horizon_minutes": 60, "bars_read": 390, "error": None,
          "note": None, "crosses": [], "base": {"up": 3, "down": 2, "tie": 0}}


@pytest.mark.parametrize("damaged", [
    [1, 2],                                                    # the record is a list
    {**_RIGHT, "crosses": [5]},                                # a cross that is not an object
    {**_RIGHT, "crosses": ["hit"]},
    {**_RIGHT, "base": {"up": None, "down": 2}},               # a count that is not a number
    {**_RIGHT, "base": {"up": [1], "down": 2}},
])
def test_a_damaged_macd_cross_row_raised_into_the_report(tmp_path, damaged):
    """Only this code writes the rows, but a row a hand damaged (a cross that is not an object, a
    count that is not a number) raised ``AttributeError`` or ``TypeError`` out of
    ``_write_report``, and the nightly stopped after its transaction had been committed. The
    summary now reads such a row as a stated gap, as it always did a ``ValueError``."""
    from tbot.shadow_learning.rules.research import loop_db

    conn = loop_db.open_db(tmp_path)
    try:
        with loop_db.transaction(conn):
            loop_db.insert_rows(conn, "session", [{
                "session_date": "2026-11-16", "tier": "t", "recorded": 1, "judged": 1,
                "notes_json": json.dumps({"macd_cross": damaged})}])
        got = n._macd_cross_summary(conn, dt.date(2026, 11, 16))
    finally:
        conn.close()
    assert got["status"] == "insufficient" and got["windows"] == 0 and got["hit_rate"] is None
    assert "could not be summed" in got["reads"] and got["error"]


def test_the_macd_cross_record_of_a_later_session_was_in_an_earlier_report(tmp_path):
    """Each session's report sums the sessions up to it: a report written for day one is not a
    report of day three."""
    site = Site(tmp_path, _tiny_world(tmp_path))
    site.run()
    dated = {d: json.loads((site.out / "rule_loop" / f"{d.isoformat()}.json").read_text())
             for d in (D1, D2, D3)}
    assert [dated[d]["macd_cross_record"]["sessions"] for d in (D1, D2, D3)] == [1, 2, 3]


# ------------------------------------------- the bot's lock beside its sqlite_path (G8 note, G12)
def test_the_bots_lock_beside_the_sqlite_path_was_not_read_in_a_run(tmp_path):
    """TBOT_SQLITE_PATH set on its own moves the bot's lock to that file's folder, and the nightly
    must read the stamp there, not beside data_dir."""
    site = Site(tmp_path, _tiny_world(tmp_path))
    elsewhere = tmp_path / "ledger_here"
    site.lock = elsewhere / "tbot.lock"
    result = site.run(bot_lock=None, env={"TBOT_SQLITE_PATH": str(elsewhere / "tbot.sqlite3")})
    assert result.exit_code == 0 and result.sessions == [D1, D2, D3], result.lines


def test_the_lock_beside_data_dir_was_read_when_the_bot_locks_another_folder(tmp_path):
    """The lock the bot is NOT holding says nothing about its restarts: with the sqlite_path
    elsewhere, a fresh stamp beside data_dir leaves the run waiting."""
    site = Site(tmp_path, _tiny_world(tmp_path))
    assert site.lock.parent == site.world.data
    result = site.run(bot_lock=None,
                      env={"TBOT_SQLITE_PATH": str(tmp_path / "ledger_here" / "tbot.sqlite3")})
    assert result.exit_code == 0 and result.sessions == []
    assert any(line.startswith("WAITING:") and "ledger_here" in line for line in result.lines)


def test_a_lock_stamped_in_the_future_made_every_session_final(tmp_path):
    site = Site(tmp_path, _tiny_world(tmp_path))
    result = site.run(restart=NOW + dt.timedelta(days=2))
    assert result.exit_code == 0 and result.sessions == []
    assert any(line.startswith("WAITING:") and "later than now" in line for line in result.lines)
    assert site.db().execute("SELECT COUNT(*) FROM session").fetchone() == (0,)


# ---------------------------------------------------- the learner step and the drift check (L8a)
def test_the_nightly_report_dropped_the_tier_drift_check(night):
    """T3.8: the report reads "insufficient" under 30 sessions. The bought-tier replay of the
    controls is not built, so no session can be compared: the bought-data cache is not scanned
    (a nightly scan of the vendor files would cost for nothing) and the line says so."""
    body = json.loads((night["site"].out / "rule_loop" / "latest.json").read_text())
    drift_ = body["tier_drift"]
    assert drift_["status"] == "insufficient" and drift_["sessions"] == 0 and drift_["floor"] == 30
    assert drift_["reads"].startswith("insufficient (0 sessions)")
    assert "T1.4 bought.py) is not built" in drift_["reads"]
    assert "the bought-data cache is not scanned" in drift_["reads"]
    assert drift_["scanned"] is False
    assert "never a pooled result" in drift_["label"]


def test_the_nightly_report_dropped_the_learner_state_and_the_mistake_report(night):
    """T3.3: below its floors the analyser writes ``insufficient`` to its own state file and
    nothing else; the mistake report of each rule says so; the report carries the state."""
    out = night["site"].out
    state = json.loads((out / "rule_loop" / "learner_state.json").read_text())
    assert state["runs"] == [] and state["tested_total"] == 0
    assert state["last_check"]["status"] == "insufficient"
    body = json.loads((out / "rule_loop" / "latest.json").read_text())
    assert body["learner"]["splits_tried_total"] == 0
    assert body["learner"]["last_check"]["status"] == "insufficient"
    texts = {m["rule_id"]: m["text"] for m in body["mistakes"]}
    assert texts["long_term@one_a_day"].startswith("insufficient: ")
    assert "closed lots, floor 30" in texts["long_term@one_a_day"]
    assert "not built" not in texts["long_term@one_a_day"]
