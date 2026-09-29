"""The "Why not trading" panel was empty while every check refused (UI-7, DASH-4).

``/api/rejections`` counted only the reason codes of contracts that were
EVALUATED (``engine.py``), while the four codes that are 99% of all refusals --
``NO_CANDIDATE``, ``LEVEL_SHUT``, ``INGEST_SLOW``, ``DISCOVERY_SKIPPED`` --
go straight to the ledger. So the panel showed ``{}``, its fallback repeated the
blockers panel beside it, and it was gone at every restart.

It is merged into "Refusals it recorded, by reason", which reads the ledger.
What removing it took away is put back: its two readers of the blockers
endpoint, and the independent witness that the recorder itself is alive.
"""
import ast
import datetime as dt
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_rejection
from tbot.web.api import DashboardState, _refusal_plain, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX

ROOT = Path(__file__).resolve().parents[1]
NOON = "2026-09-28 19:00:00"        # 15:00 ET on Monday 28 September (UTC clock)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _client(conn, *, cycles=()) -> TestClient:
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)
    for c in cycles:
        st.record_cycle(c)
    client = TestClient(create_app(st))
    client.get("/api/refusals")             # warm every lazy import outside the clock
    return client


def _refuse(conn, when: dt.datetime, code="NO_CANDIDATE", detail=None):
    assert record_rejection(conn, as_of=when, rule_code=code,
                            detail=detail or f"{code} at {when.isoformat()}")


def test_why_not_trading_is_not_empty_while_every_cycle_refuses(ledger, tmp_path):
    for minute in range(3):
        _refuse(ledger, dt.datetime(2026, 9, 28, 10, minute, tzinfo=ET))
    _refuse(ledger, dt.datetime(2026, 9, 27, 10, 0, tzinfo=ET))       # yesterday
    client = _client(ledger)
    with freeze_time(NOON):
        body = client.get("/api/refusals").json()
    assert body["available"] is True
    assert body["today"]["by_rule"]["NO_CANDIDATE"] == 3
    assert body["today"]["total"] == 3 and body["total"] == 4
    # The page draws Today 3 and All time 4 in that row, so the two columns can
    # be told apart: the difference is the whole point.
    out = run_page(f"renderRefusals({js(body)}); "
                   "__out=__els['refusals'].innerHTML;", tmp_path=tmp_path)
    row = re.search(r"<tr>.*?NO_CANDIDATE.*?</tr>", out, re.S).group(0)
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
    assert cells[1] == "3" and cells[2] == "4", cells
    assert "nothing worth buying was found" in cells[0]
    # And the retired panel and its route are gone.
    assert 'id="rejections"' not in INDEX.read_text(encoding="utf-8")
    paths = {getattr(r, "path", "") for r in create_app(DashboardState()).routes}
    assert "/api/rejections" not in paths


def test_a_refusal_at_the_day_boundary_was_counted_on_the_wrong_day(ledger):
    """At 23:30 ET yesterday the UTC date is already TODAY. Text order and
    instant order disagree across offsets, so `as_of` is parsed, never compared
    as text alone -- the trap that has cost this repository three defects."""
    _refuse(ledger, dt.datetime(2026, 9, 27, 23, 30, tzinfo=ET), "R7")     # -04:00
    _refuse(ledger, dt.datetime(2026, 9, 28, 3, 30, tzinfo=dt.UTC), "R8")  # same, as UTC
    _refuse(ledger, dt.datetime(2026, 9, 28, 0, 30, tzinfo=ET), "R9")      # today, -04:00
    _refuse(ledger, dt.datetime(2026, 9, 28, 4, 30, tzinfo=dt.UTC), "R10")  # today, as UTC
    rows = ledger.execute("SELECT as_of, rule_code FROM rejection ORDER BY rejection_id"
                          ).fetchall()
    assert rows[1]["as_of"].startswith("2026-09-28T03:30"), "premise: stored as UTC"
    client = _client(ledger)
    with freeze_time(NOON):
        today = client.get("/api/refusals").json()["today"]
    assert today["by_rule"] == {"R9": 1, "R10": 1}, today
    assert today["undated"] == 0


def test_a_refusal_the_filter_could_not_date_vanished_from_today(ledger):
    _refuse(ledger, dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET))
    for junk in ("garbage", "2026-09-28T10:00:00"):        # unparseable, and naive
        ledger.execute("INSERT INTO rejection (as_of, rule_code, detail, recorded_at) "
                       "VALUES (?, 'NO_CANDIDATE', ?, ?)", (junk, junk, junk))
    ledger.commit()
    client = _client(ledger)
    with freeze_time(NOON):
        today = client.get("/api/refusals").json()["today"]
    assert today["by_rule"] == {"NO_CANDIDATE": 1}
    assert today["undated"] == 2, "rows the filter could not date were dropped silently"


def test_a_dead_refusal_writer_read_as_nothing_refused_today(ledger, tmp_path):
    """`_record_refusals` swallows every failure at DEBUG. Two published checks
    carried errors and NOTHING newer than 17:48 reached the record: the page
    must say so, in red, and never the calm empty sentence."""
    last_row = dt.datetime(2026, 9, 28, 17, 48, 43, 487245, tzinfo=ET)
    _refuse(ledger, last_row)
    checks = [CycleResult(at=last_row + dt.timedelta(minutes=m), level=Level.L4_FULL,
                          market_open=False, errors=["forbids opening"])
              for m in (1, 2)]
    client = _client(ledger, cycles=checks)
    with freeze_time("2026-09-28 21:55:00"):
        body = client.get("/api/refusals").json()
    assert body["writer"]["silent"] is True
    assert body["writer"]["unrecorded_checks"] == 2
    out = run_page(f"renderRefusals({js(body)}); __out={{w:__els['refusalwriter'].innerHTML,"
                   "t:__els['t-refusals'].textContent};", tmp_path=tmp_path)
    assert "none of it reached the record" in out["w"] and "var(--bad)" in out["w"]
    assert "Nothing refused today" not in out["w"]
    # The calm sentence must be withheld BY THE WITNESS, not by luck of the
    # fixture: with the same silent writer and a Today count of zero -- the
    # exact reading a dead recorder produces -- it is the only thing standing
    # between the reader and "all quiet".
    zero = {**body, "today": {**body["today"], "total": 0, "by_rule": {}}}
    assert zero["today"]["total"] == 0 and zero["writer"]["silent"] is True
    out0 = run_page(f"renderRefusals({js(zero)}); __out=__els['refusalwriter'].innerHTML;",
                    tmp_path=tmp_path)
    assert "none of it reached the record" in out0
    assert "Nothing refused today" not in out0, "a dead recorder was read as a quiet day"


def test_a_live_writer_is_quiet_and_the_same_microsecond_row_is_today(ledger, tmp_path):
    """The skeptic's proof: a check whose ``rejections`` is empty while the
    ledger holds NO_CANDIDATE at the SAME microsecond. That refusal is in
    today's count, and the writer check does not fire."""
    at = dt.datetime(2026, 9, 28, 12, 21, 18, 541302, tzinfo=ET)
    _refuse(ledger, at, "NO_CANDIDATE", "no news cluster above the 40% floor")
    check = CycleResult(at=at, level=Level.L4_FULL, market_open=True,
                        errors=["no news cluster above the 40% floor"])
    client = _client(ledger, cycles=[check])
    with freeze_time("2026-09-28 16:22:00"):
        body = client.get("/api/refusals").json()
    assert body["today"]["by_rule"] == {"NO_CANDIDATE": 1}
    assert body["writer"]["unrecorded_checks"] == 0 and body["writer"]["silent"] is False
    assert body["writer"]["last_age_s"] == pytest.approx(42.0, abs=1.0)
    # Nothing refused today, on a quiet writer, says so plainly.
    empty = {**body, "today": {**body["today"], "total": 0, "by_rule": {}}}
    out = run_page(f"renderRefusals({js(empty)}); __out=__els['refusalwriter'].innerHTML;",
                   tmp_path=tmp_path)
    assert "Nothing refused today" in out


def test_a_rules_latest_detail_came_from_an_arbitrary_row(ledger):
    """SQLite documents a bare column beside several min/max aggregates as taken
    from an ARBITRARY row. The newest row per rule is the one with the highest
    `rejection_id` -- insertion order -- and never `max(as_of)`, a TEXT maximum
    that does not order instants across offsets."""
    _refuse(ledger, dt.datetime(2026, 9, 28, 15, 0, tzinfo=ET), "R7", "the later stamp, written first")
    _refuse(ledger, dt.datetime(2026, 9, 28, 9, 0, tzinfo=ET), "R7", "the earlier stamp, written LAST")
    client = _client(ledger)
    with freeze_time(NOON):
        rules = {r["rule_code"]: r for r in client.get("/api/refusals").json()["rules"]}
    assert rules["R7"]["detail"] == "the earlier stamp, written LAST"
    assert rules["R7"]["last_seen"].startswith("2026-09-28T09:00")
    assert rules["R7"]["count"] == 2


def test_every_refusal_code_has_a_plain_name():
    from tbot.risk.rules import RULES

    for fn in RULES:
        code = "R" + re.match(r"r(\d+)_", fn.__name__).group(1)
        assert _refusal_plain(code), f"{fn.__name__} ({code}) has no plain name"
    assert _refusal_plain("R17") == "no premium across earnings"
    # Every literal `app._refusal_code` can return, read off its source rather
    # than copied, so a code added there is a failure here.
    tree = ast.parse((ROOT / "src" / "tbot" / "app.py").read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_refusal_code")
    codes = {n.value.value for n in ast.walk(fn)
             if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)}
    assert {"NO_CANDIDATE", "LEVEL_SHUT", "INGEST_SLOW", "STAGE_ERROR"} <= codes
    for code in sorted(codes):
        assert _refusal_plain(code), f"{code} has no plain name"
    assert _refusal_plain("TRUNCATED")
    # An unknown code is served as itself with no plain name, never an invented one.
    assert _refusal_plain("SOMETHING_NEW") is None


def test_an_unnamed_code_is_shown_as_itself_and_says_so(tmp_path):
    body = {"available": True, "total": 1, "recent": [],
            "rules": [{"rule_code": "SOMETHING_NEW", "count": 1, "plain": None,
                       "last_seen": "2026-09-28T10:00:00-04:00", "detail": "d"}],
            "today": {"total": 0, "by_rule": {}, "undated": 0}, "writer": None}
    out = run_page(f"renderRefusals({js(body)}); __out=__els['refusals'].innerHTML;",
                   tmp_path=tmp_path)
    assert "SOMETHING_NEW" in out and "no plain name yet" in out


def test_a_failed_refusals_read_is_not_an_empty_one(tmp_path):
    out = run_page("renderRefusals(null); "
                   "__out={t:__els['refusals'].innerHTML, tag:__els['t-refusals'].textContent};",
                   tmp_path=tmp_path)
    assert "did not answer" in out["t"] and "whether anything was refused is unknown" in out["t"]
    assert out["tag"] == "no reading"
    out = run_page("renderRefusals({available:false, note:'the refusal log could not be read: x'}); "
                   "__out={t:__els['refusals'].innerHTML, tag:__els['t-refusals'].textContent};",
                   tmp_path=tmp_path)
    assert "could not be read" in out["t"] and out["tag"] == "unreadable"


def test_an_old_process_without_the_new_fields_still_draws_the_table(tmp_path):
    """A merge changes the live page at once while the running process still
    serves the OLD API until the restart: no `today`, no `writer`, no `plain`."""
    body = {"available": True, "total": 5, "recent": [],
            "rules": [{"rule_code": "R6", "count": 5,
                       "last_seen": "2026-09-28T10:00:00-04:00", "detail": "d"}]}
    out = run_page(f"renderRefusals({js(body)}); __out={{t:__els['refusals'].innerHTML,"
                   "w:__els['refusalwriter'].innerHTML,tag:__els['t-refusals'].textContent};",
                   tmp_path=tmp_path)
    assert "R6" in out["t"] and "no plain name yet" in out["t"]
    assert "not shown" in out["w"], "the missing Today count was not admitted"
    assert "5 all time" in out["tag"]
