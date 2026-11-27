"""The shadow loop wrote predictions every check and nothing read them (UI-7, LEARN-2).

``Application._record_shadow_loop`` writes ``shadow_prediction`` on every check
with candidates and grades the due rows every check. The only reader was an
offline script: "shadow" appeared in no route and no panel. ``GET /api/shadow``
and the "Top picks, graded after the hold" panel are that reader.

What the panel must never do is turn a counterfactual into a finding. Its rows
are MODELLED from the recorded option chain, before fees -- none is a fill -- and
113 of the 136 live rows fell on one day, so the row count is not a sample size.
Below the thirty non-overlapping holds CLAUDE.md names as the floor, the server
serves no win or loss split at all.
"""
import datetime as dt
import threading
import time

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

import tbot.storage.shadow as shadow_db
import tbot.web.api as api
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.storage.db import connect, migrate, write_lock
from tbot.storage.shadow import (
    degraded_windows,
    record_shadow_candidate,
    resolve_prediction,
)
from tbot.storage.trades import record_rejection
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, fetched_paths, script_code

BLOCKED = "EXIT NOT SENT: the desk wanted out"
BASE = dt.datetime(2026, 9, 24, 10, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _predict(conn, *, at, occ="TSLA260925C00400000", signal="opening_drive",
             hold_h=2.0, resolution="LOSS", pnl=-30.0, risk_allowed=True,
             exit_at=None):
    """One recorded prediction, resolved unless ``resolution`` is None."""
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 9, 25), dte=4, entry_price=1.20, bid=1.10, ask=1.30,
        mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5,
        spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=hold_h, risk_allowed=risk_allowed,
        refusing_rule=None if risk_allowed else "R7", quantity=1, resolve_after=due)
    if resolution is None:
        return
    row = conn.execute(
        "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=exit_at or due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=-0.25,
                       resolution=resolution)


def _windows(conn, n_holds: int, rows_per_hold: int = 1, *, wins_every=3, **kw):
    """`n_holds` NON-overlapping holds (three hours apart, a two-hour hold), each
    described by `rows_per_hold` rows a minute apart. A win every `wins_every`."""
    for k in range(n_holds):
        for r in range(rows_per_hold):
            won = (k % wins_every == 0)
            _predict(conn, at=BASE + dt.timedelta(hours=3 * k, minutes=r),
                     occ=f"TSLA26092{5 + r % 3}C00400000",
                     resolution="WIN" if won else "LOSS",
                     pnl=40.0 if won else -30.0, **kw)


def _client(conn, *, publish=False) -> tuple[DashboardState, TestClient]:
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)
    if publish:
        st.publish_cycle(CycleResult(at=dt.datetime(2026, 9, 28, 15, 30, tzinfo=ET),
                                     level=Level.L4_FULL, market_open=True),
                         marks={}, snapshot=None, clusters=[])
    client = TestClient(create_app(st))
    client.get("/api/shadow")               # warm every lazy import outside any clock
    return st, client


def _result_cell(tmp_path, body) -> str:
    out = run_page(f"renderShadow({js(body)}); __out=__els['top-picks'].innerHTML;",
                   tmp_path=tmp_path)
    return out


def test_shadow_loop_results_have_a_reader(ledger):
    app = create_app(DashboardState())
    (route,) = [r for r in app.routes if getattr(r, "path", "") == "/api/shadow"]
    assert route.methods <= {"GET", "HEAD"}
    assert any(url.startswith("/api/shadow") for url in fetched_paths()), (
        "the page never fetches /api/shadow")
    assert 'id="top-picks"' in INDEX.read_text(encoding="utf-8")
    # `renderShadow(` is CALLED inside refresh(), through the panel guard: a
    # renderer that exists and is never called is not a feature.
    refresh = script_code().split("async function refresh(")[1]
    assert "renderShadow(sh)" in refresh
    body = TestClient(create_app(DashboardState(conn=ledger))).get("/api/shadow")
    assert body.status_code == 200


def test_a_shadow_win_rate_below_thirty_independent_windows_was_shown_as_a_finding(
        ledger, tmp_path):
    _windows(ledger, 3, rows_per_hold=13)                     # 39 graded rows, 3 holds
    _, client = _client(ledger)
    body = client.get("/api/shadow").json()
    (row,) = body["by_signal"]
    assert row["n"] == 39 and row["effective_n"] == 3
    assert row["verdict"] == "insufficient"
    for leaked in ("wins", "losses", "independent_wins", "win_rate", "interval"):
        assert row.get(leaked) is None, f"{leaked} leaked below the floor"
    html = _result_cell(tmp_path, body)
    assert "not enough yet" in html and "3 of 30" in html
    result = html.split("<td", 6)[5]
    assert "made" not in result and "lost" not in result and "%" not in result


def _windows_with_decoys(conn, n_holds: int, rows_per_hold: int = 3, wins_every=3):
    """`n_holds` non-overlapping holds of `rows_per_hold` rows a minute apart.
    The row the independent sweep KEEPS (the first of each hold) wins every
    `wins_every`th hold; the overlapping rows beside it have the OPPOSITE result.
    So "wins over the independent windows" and "wins over all rows" are different
    numbers, and only one of them is the sample."""
    for k in range(n_holds):
        first_wins = (k % wins_every == 0)
        for r in range(rows_per_hold):
            won = first_wins if r == 0 else not first_wins
            _predict(conn, at=BASE + dt.timedelta(hours=3 * k, minutes=r),
                     occ=f"TSLA26092{5 + r % 3}C00400000",
                     resolution="WIN" if won else "LOSS", pnl=40.0 if won else -30.0)


@pytest.mark.parametrize("holds,measured", [(29, False), (30, True), (31, True)])
def test_the_shadow_floor_is_thirty_independent_windows_not_thirty_rows(
        ledger, tmp_path, holds, measured):
    """The floor is CLAUDE.md's thirty observations, and the observations are the
    NON-OVERLAPPING holds. Three rows per hold means 87 / 90 / 93 rows across the
    boundary, so a floor of twenty, a strict "more than thirty", or a floor
    counted in rows all read differently at 29, 30 or 31 holds."""
    _windows_with_decoys(ledger, holds)
    _, client = _client(ledger)
    body = client.get("/api/shadow").json()
    (row,) = body["by_signal"]
    assert row["n"] == 3 * holds and row["effective_n"] == holds
    won_holds = len(range(0, holds, 3))                  # holds whose kept row won
    html = _result_cell(tmp_path, body)
    if not measured:
        assert row["verdict"] == "insufficient"
        for leaked in ("independent_wins", "win_rate", "interval"):
            assert row[leaked] is None, f"{leaked} leaked at {holds} independent holds"
        assert f"{holds} of 30" in html and "not enough yet" in html
        assert "would have made money" not in html and "%" not in html.split("<td", 6)[5]
        return
    assert row["verdict"] == "measured"
    # Counted over the independent windows, never over every row: the decoy rows
    # win exactly where the kept rows lose, so all-rows wins is a different figure.
    all_rows_wins = ledger.execute(
        "SELECT count(*) FROM shadow_prediction WHERE resolution = 'WIN'").fetchone()[0]
    assert all_rows_wins != won_holds, "premise: the decoys must make the two differ"
    assert row["independent_wins"] == won_holds
    assert row["win_rate"] == pytest.approx(won_holds / holds)
    lo, hi = row["interval"]
    assert lo < won_holds / holds < hi
    assert (f"would have made money in {won_holds} of {holds} non-overlapping holds"
            in html)
    assert "(modelled, before fees)" in html and "true rate likely" in html


def test_a_measured_shadow_row_is_drawn_as_modelled_and_never_as_an_outcome(
        ledger, tmp_path):
    _windows(ledger, 31)
    _, client = _client(ledger)
    body = client.get("/api/shadow").json()
    (row,) = body["by_signal"]
    assert row["effective_n"] == 31 and row["verdict"] == "measured"
    assert row["independent_wins"] == 11 and 0.0 < row["win_rate"] < 1.0
    html = _result_cell(tmp_path, body)
    assert "would have made money in 11 of 31 non-overlapping holds" in html
    assert "(modelled, before fees)" in html and "true rate likely" in html


def test_the_shadow_provenance_the_server_serves_is_the_one_the_page_prints(tmp_path):
    """`provenance` was served and the page printed a constant of its own beside
    it: change what the record holds and the panel goes on saying the old thing.
    A sentence nobody could have written on the page proves it is read."""
    body = {"available": True, "hold_hours": 2.0, "flatten_at": None, "floor": 30,
            "definition": "What the picks would have done.", "by_signal": [],
            "provenance": "MODELLED-SENTINEL from a recorded chain, not any venue's"}
    out = run_page(f"renderShadow({js(body)}); __out=__els['shadownote'].textContent;",
                   tmp_path=tmp_path)
    assert "MODELLED-SENTINEL from a recorded chain, not any venue's" in out
    gone = {k: v for k, v in body.items() if k != "provenance"}
    out = run_page(f"renderShadow({js(gone)}); __out=__els['shadownote'].textContent;",
                   tmp_path=tmp_path)
    assert "provenance not served by this process yet" in out
    assert "MODELLED-SENTINEL" not in out


def test_a_stalled_grader_read_as_a_normal_wait(ledger, tmp_path):
    now = dt.datetime(2026, 9, 28, 15, 30, tzinfo=ET)
    _predict(ledger, at=now - dt.timedelta(hours=7), resolution=None,
             occ="TSLA260925C00400000")                      # due 5 h ago: overdue
    _predict(ledger, at=now - dt.timedelta(hours=3), resolution=None,
             occ="TSLA260925C00405000")                      # due 1 h ago: inside grace
    _predict(ledger, at=now - dt.timedelta(minutes=20), resolution=None,
             occ="TSLA260925C00410000")                      # due in 100 min: waiting
    for junk in ("garbage", "2026-09-28T09:00:00"):          # unparseable, and naive
        ledger.execute(
            "INSERT INTO shadow_prediction (cycle_at, market_date, rank, occ_symbol,"
            " root, right, strike, expiry, signal, hold_hours, risk_allowed, quantity,"
            " resolve_after, resolved, recorded_at) VALUES (?, '2026-09-28', 1, ?,"
            " 'TSLA', 'C', 1, '2026-09-30', 'x', 2, 1, 1, ?, 0, 'now')",
            (junk, f"JUNK{junk[:3]}", junk))
    ledger.commit()
    _, client = _client(ledger)
    with freeze_time(now.astimezone(dt.UTC)):
        body = client.get("/api/shadow").json()
    assert (body["waiting"], body["due"], body["overdue"], body["undatable"]) == (1, 1, 1, 2)
    assert body["grace_hours"] == 4.0
    out = run_page(f"renderShadow({js(body)}); __out=__els['shadowstatus'].innerHTML;",
                   tmp_path=tmp_path)
    assert "the grader is not running" in out and "var(--bad)" in out
    assert "1 waiting for their hold to end" in out
    assert "will never be graded" in out and "2 rows whose due time cannot be read" in out
    assert "due and not yet graded" in out and "var(--warn)" in out
    # A waiting row alone is just a wait.
    ledger.execute("DELETE FROM shadow_prediction")
    _predict(ledger, at=now - dt.timedelta(minutes=20), resolution=None)
    _, client = _client(ledger)
    with freeze_time(now.astimezone(dt.UTC)):
        body = client.get("/api/shadow").json()
    assert (body["waiting"], body["due"], body["overdue"], body["undatable"]) == (1, 0, 0, 0)


def test_a_frozen_age_was_served_from_the_cache(ledger, monkeypatch):
    """Two GETs on ONE published view with the clock ten minutes apart: the
    ages move by exactly ten minutes, the counts do not, and the ledger was read
    once. A cached age would freeze the day the loop stalled."""
    _windows(ledger, 2)
    reads = []
    real = api._read_shadow_facts
    monkeypatch.setattr(api, "_read_shadow_facts",
                        lambda ro: reads.append(1) or real(ro))
    st, client = _client(ledger, publish=True)
    # `_client` warms the route on the REAL clock, so the warm-up read is cached
    # under today's Eastern date and counted. The test passed only on the day it
    # was written (the real date equalled the frozen one) and failed on the next:
    # the frozen 28 Sep is a cache miss against a warm-up cached under 29 Sep.
    # The warm-up is not what is under test, so forget it.
    reads.clear()
    st._ledger_cache.clear()
    first_at = dt.datetime(2026, 9, 28, 15, 31, 0, tzinfo=ET).astimezone(dt.UTC)
    with freeze_time(first_at):
        a = client.get("/api/shadow").json()
    with freeze_time(first_at + dt.timedelta(minutes=10)):
        b = client.get("/api/shadow").json()
    assert len(reads) == 1, f"the ledger was read {len(reads)} times for one view"
    # The ABSOLUTE ages, not only the difference between two reads: a delta of
    # ten minutes is the same whichever row the age is measured from, so a
    # 'last recorded' taken from the OLDEST row (min for max) moved by exactly
    # 600 s too. The view was published at 15:30 ET, the newest prediction is
    # the second hold's at BASE + 3 h, the oldest is BASE, and the newest
    # outcome is that hold's exit at BASE + 5 h.
    newest_at, oldest_at = BASE + dt.timedelta(hours=3), BASE
    newest_exit = BASE + dt.timedelta(hours=5)
    assert a["computed_age_s"] == pytest.approx(60.0, abs=0.5)
    assert a["last_recorded_age_s"] == pytest.approx(
        (first_at - newest_at).total_seconds(), abs=0.5)
    assert a["last_recorded_age_s"] != pytest.approx(
        (first_at - oldest_at).total_seconds(), abs=0.5), "measured from the oldest row"
    assert next(r["last_graded_age_s"] for r in a["by_signal"]) == pytest.approx(
        (first_at - newest_exit).total_seconds(), abs=0.5)
    assert b["computed_age_s"] - a["computed_age_s"] == pytest.approx(600.0)
    assert b["last_recorded_age_s"] - a["last_recorded_age_s"] == pytest.approx(600.0)
    for key in ("waiting", "due", "overdue", "undatable"):
        assert a[key] == b[key], f"{key} changed with the clock alone"
    assert next(r["last_graded_age_s"] for r in b["by_signal"]) - \
        next(r["last_graded_age_s"] for r in a["by_signal"]) == pytest.approx(600.0)
    # A NEW view is a new computation.
    st.publish_cycle(CycleResult(at=dt.datetime(2026, 9, 28, 15, 40, tzinfo=ET),
                                 level=Level.L4_FULL, market_open=True),
                     marks={}, snapshot=None, clusters=[])
    client.get("/api/shadow")
    assert len(reads) == 2


def _reference_windows(conn, join_s=shadow_db.DEGRADED_JOIN_S):
    """The Python-only filter this module had before the SQL `instr` clause:
    every row is read and each marker is tested with `in`."""
    rows = conn.execute("SELECT as_of, detail FROM rejection "
                        "WHERE detail IS NOT NULL").fetchall()
    seen = {}
    for r in rows:
        hit = tuple(m for m in shadow_db.DESK_BLOCKED_MARKERS if m in str(r["detail"]))
        when = shadow_db._parse_dt(r["as_of"])
        if hit and when is not None:
            when = when.astimezone(dt.UTC)
            seen.setdefault(when, set()).update(hit)
    return sorted(seen)


def test_the_degraded_window_filter_moved_into_sql_without_changing_the_windows(ledger):
    start = dt.datetime(2026, 9, 24, 11, 51, tzinfo=ET)
    for i in range(20):
        record_rejection(ledger, as_of=start + dt.timedelta(seconds=60 * i),
                         rule_code="NO_CANDIDATE",
                         detail=f"{'EXIT NOT SENT' if i % 2 else 'EXIT NOT FILLING'} #{i}")
    # Rows that must NOT make a window: a lowercase spelling (`instr` is case
    # sensitive like Python's `in`, `LIKE` is not), a `%`/`_` lookalike, and a
    # benign refusal.
    for i, detail in enumerate(("exit not sent", "EXIT_NOT_SENT", "EXIT%NOT%SENT",
                                "no strategy proposed")):
        record_rejection(ledger, as_of=start + dt.timedelta(hours=5, seconds=i),
                         rule_code="NO_CANDIDATE", detail=detail)
    windows = degraded_windows(ledger)
    assert len(windows) == 1 and windows[0].cycles == 20
    assert windows[0].markers == ("EXIT NOT FILLING", "EXIT NOT SENT")
    assert windows[0].start == _reference_windows(ledger)[0]
    assert windows[0].end == _reference_windows(ledger)[-1]


def test_a_third_marker_did_not_reach_the_sql_filter(ledger, monkeypatch):
    """A hard-coded clause would have ignored a marker added to the tuple."""
    at = dt.datetime(2026, 9, 24, 11, 51, tzinfo=ET)
    record_rejection(ledger, as_of=at, rule_code="NO_CANDIDATE",
                     detail="a brand new failure: BOOK FROZEN")
    assert degraded_windows(ledger) == []
    monkeypatch.setattr(shadow_db, "DESK_BLOCKED_MARKERS",
                        (*shadow_db.DESK_BLOCKED_MARKERS, "BOOK FROZEN"))
    (window,) = degraded_windows(ledger)
    assert window.markers == ("BOOK FROZEN",)


def test_a_row_whose_outcome_falls_in_an_outage_is_excluded_and_counted(ledger):
    start = dt.datetime(2026, 9, 24, 11, 0, tzinfo=ET)
    for i in range(5):
        record_rejection(ledger, as_of=start + dt.timedelta(seconds=60 * i),
                         rule_code="NO_CANDIDATE", detail=f"{BLOCKED} #{i}")
    _predict(ledger, at=start - dt.timedelta(hours=2), exit_at=start + dt.timedelta(minutes=2))
    _predict(ledger, at=start + dt.timedelta(hours=4), occ="TSLA260925C00405000")
    _, client = _client(ledger)
    body = client.get("/api/shadow").json()
    assert body["excluded_rows"] == 1 and body["excluded_windows"] == 1
    assert body["searched_for"] == "the desk could not exit"
    (row,) = body["by_signal"]
    assert row["n"] == 1 and row["excluded_degraded"] == 1


def test_an_empty_table_and_an_unreadable_one_are_different_answers(ledger, tmp_path):
    _, client = _client(ledger)
    body = client.get("/api/shadow").json()
    assert body["available"] is True and body["by_signal"] == []
    html = _result_cell(tmp_path, body)
    assert "no prediction recorded yet" in html and "0%" not in html

    ledger.execute("DROP TABLE shadow_prediction")
    ledger.commit()
    _, client = _client(ledger)
    body = client.get("/api/shadow").json()
    assert body["available"] is False and "could not be read" in body["note"]
    html = _result_cell(tmp_path, body)
    assert "could not be read" in html and "no prediction recorded yet" not in html
    # No ledger at all, and a ledger with no file.
    assert "no ledger attached" in TestClient(create_app(DashboardState())).get(
        "/api/shadow").json()["note"]
    mem = connect(":memory:")
    migrate(mem)
    note = TestClient(create_app(DashboardState(conn=mem))).get("/api/shadow").json()["note"]
    assert "no ledger file to read" in note
    # The page: a dead read is not an empty one.
    html = _result_cell(tmp_path, None)
    assert "did not answer" in html


def test_the_note_says_the_grader_exits_at_the_earlier_of_the_hold_and_the_flatten(
        ledger):
    _, client = _client(ledger)
    with freeze_time("2026-09-28 16:00:00"):                 # a trading day
        body = client.get("/api/shadow").json()
    assert body["hold_hours"] == 2.0 and body["flatten_at"] == "15:40 ET"
    assert "2.0-hour hold ends" in body["definition"]
    assert "15:40 ET if that comes first" in body["definition"]
    assert "never holds into the close" in body["definition"]
    assert body["provenance"].startswith("modelled") and "not fills" in body["provenance"]
    assert body["floor"] == 30
    with freeze_time("2026-09-27 16:00:00"):                 # a Sunday: no flatten to name
        body = client.get("/api/shadow").json()
    assert body["flatten_at"] is None
    assert "session-end flatten" in body["definition"]


def test_a_dashboard_read_made_the_trading_loop_wait(ledger, monkeypatch):
    """The loop and the dashboard used to share ONE connection, so a slow
    dashboard read could hold the lock the loop writes under. The shadow read now
    runs on its own read-only connection: while a request sits in the MIDDLE of a
    read, the loop's write (under `write_lock()`, on the shared connection) must
    still return promptly. No timing threshold is involved in the design -- the
    bound below only turns a wait into a failure instead of a hang."""
    _windows(ledger, 2)
    st, client = _client(ledger)
    started, release = threading.Event(), threading.Event()
    real = api._read_shadow_facts

    def slow_read(ro):
        ro.execute("BEGIN")
        ro.execute("SELECT count(*) FROM shadow_prediction").fetchall()
        started.set()
        assert release.wait(20), "the test never released the reader"
        return real(ro)

    monkeypatch.setattr(api, "_read_shadow_facts", slow_read)
    result = {}
    reader = threading.Thread(target=lambda: result.update(
        body=client.get("/api/shadow").json()))
    reader.start()
    try:
        assert started.wait(10), "the request never began its read"
        t0 = time.monotonic()
        with write_lock():
            assert record_rejection(
                st.conn, as_of=dt.datetime(2026, 9, 28, 12, 0, tzinfo=ET),
                rule_code="NO_CANDIDATE", detail="written while the page reads")
        waited = time.monotonic() - t0
        assert waited < 1.0, f"the loop's write waited {waited:.1f}s on a dashboard read"
    finally:
        release.set()
        reader.join(20)
    assert result["body"]["available"] is True


def test_the_shadow_route_writes_nothing(ledger):
    _windows(ledger, 2)
    before = ledger.execute("SELECT count(*), sum(resolved), max(id) "
                            "FROM shadow_prediction").fetchone()[:]
    _, client = _client(ledger, publish=True)
    for _ in range(3):
        client.get("/api/shadow")
    assert client.post("/api/shadow").status_code in (404, 405)
    after = ledger.execute("SELECT count(*), sum(resolved), max(id) "
                           "FROM shadow_prediction").fetchone()[:]
    assert tuple(before) == tuple(after)


@pytest.mark.parametrize("statement", [
    "INSERT INTO rejection (as_of, rule_code, detail, recorded_at) "
    "VALUES ('2026-09-28T10:00:00-04:00', 'R1', 'written by the page', 'now')",
    "DELETE FROM shadow_prediction",
    "CREATE TABLE written_by_the_dashboard (x)",
])
def test_the_dashboards_private_ledger_connection_was_writable(ledger, statement):
    """Read-only is a property of the CONNECTION, not of the handlers that use
    it. The private reader is opened with ``?mode=ro``; open it ``rwc`` and every
    reader test still passes, because reading works either way -- while the
    dashboard holds a second path to write the ledger the risk engine guards.
    So the connection itself is asked to write, and must refuse."""
    _windows(ledger, 2)
    before = ledger.execute("SELECT (SELECT count(*) FROM shadow_prediction), "
                            "(SELECT count(*) FROM rejection)").fetchone()[:]
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=ledger)

    def try_write(ro):
        ro.execute(statement)
        ro.commit()

    ok, reason = api._ro_read(st, try_write)
    assert ok is False, "the dashboard's private connection accepted a write"
    assert "readonly" in reason.lower() or "read-only" in reason.lower(), reason
    after = ledger.execute("SELECT (SELECT count(*) FROM shadow_prediction), "
                           "(SELECT count(*) FROM rejection)").fetchone()[:]
    assert tuple(before) == tuple(after)
    assert not ledger.execute("SELECT 1 FROM sqlite_master "
                              "WHERE name = 'written_by_the_dashboard'").fetchall()
    # And it still READS after refusing: the next request reopens it.
    ok, n = api._ro_read(st, lambda ro: ro.execute(
        "SELECT count(*) FROM shadow_prediction").fetchone()[0])
    assert ok is True and n == before[0]
