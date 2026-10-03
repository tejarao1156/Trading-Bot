"""The page said the post-mortem stage "has not run" while it was running (PM-2-FOLLOW).

After a restart the stage settles two trips a cycle. With 39 closed trips waiting the
page said "39 closed trades late: the post-mortem stage has not run for them" for
twenty cycles of a stage that wrote a row every one of them. "Late" meant only
"closed more than fifteen minutes ago and not yet settled", which a backlog and a dead
stage have in common. They differ in one thing the table records: whether the stage
wrote anything lately.

* CATCHING UP: it wrote a row in the last few minutes and a backlog remains.
  The page says "catching up: X of Y settled" and nothing is alarmed.
* DEAD: a backlog and nothing written for a while (or ever). The wording stays
  "late: the post-mortem stage has not run".

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tests.page_harness import js, run_page
from tests.postmortem_wiring_support import other_contract, trade_one
from tests.test_the_postmortem_was_served_and_never_drawn import settled_n, trades


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def backlog(ledger, tmp_path, *, wrote_seconds_ago):
    """One trip settled, two closed long ago and waiting, and the stage's last write
    ``wrote_seconds_ago`` before now. (``None``: the stage never wrote.)"""
    settled_n(ledger, tmp_path, 0)
    trade_one(ledger, n=1, suffix="1", occ=other_contract(11))
    trade_one(ledger, n=2, suffix="2", occ=other_contract(12))
    if wrote_seconds_ago is None:
        ledger.execute("DELETE FROM trade_postmortem")
    else:
        stamp = (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=wrote_seconds_ago)).isoformat()
        ledger.execute("UPDATE trade_postmortem SET computed_at = ?", (stamp,))
    ledger.commit()
    return trades(ledger)


def waiting(payload):
    return [t["postmortem"] for t in payload["trades"] if t["postmortem"]["status"] == "waiting"]


def draw_rows(payload, tmp_path):
    return run_page(f"""
      renderTrades({js(payload)}, null);
      __out={{rows:__els['trades'].innerHTML, summary:__els['pmsummary'].textContent}};
    """, tmp_path=tmp_path)


def test_a_postmortem_stage_that_was_catching_up_was_called_dead(ledger, tmp_path):
    payload = backlog(ledger, tmp_path, wrote_seconds_ago=60)
    s = payload["postmortem_summary"]
    assert s["stage"]["state"] == "catching_up"
    assert s["late"] == 0 and s["catching_up"] == 2 and s["waiting"] == 2
    assert (s["stage"]["settled"], s["stage"]["total"]) == (1, 3)
    assert "catching up: 1 of 3 settled" in s["line"]
    assert "has not run" not in s["line"] and "late" not in s["line"], \
        "a stage that wrote a minute ago was called dead"
    for pm in waiting(payload):
        assert pm["late"] is False and pm["catching_up"] is True
        assert pm["chip"] == "catching up" and "catching up" in pm["state"]
        assert "has not run" not in pm["state"]
    out = draw_rows(payload, tmp_path)
    assert out["summary"] == s["line"]
    assert out["rows"].count('mc-warn" title="catching up') == 2
    assert 'mc-bad' not in out["rows"], "a catching-up trade was drawn in alarm red"


def test_a_dead_postmortem_stage_was_called_catching_up(ledger, tmp_path):
    """The same backlog, but the stage's last write was twenty minutes ago: nothing is
    catching up. The wording stays the old one."""
    payload = backlog(ledger, tmp_path, wrote_seconds_ago=20 * 60)
    s = payload["postmortem_summary"]
    assert s["stage"]["state"] == "dead"
    assert s["late"] == 2 and s["catching_up"] == 0
    assert "2 closed trades late: the post-mortem stage has not run for them." in s["line"]
    assert "catching up" not in s["line"]
    for pm in waiting(payload):
        assert pm["late"] is True and pm["catching_up"] is False
        assert pm["state"].startswith("late: the post-mortem stage has not run")
    out = draw_rows(payload, tmp_path)
    assert out["rows"].count('mc-bad" title="late:') == 2 and "catching up" not in out["rows"]


def test_a_postmortem_stage_that_never_wrote_was_called_catching_up(ledger, tmp_path):
    """No row has ever been written and trips are waiting: the stage is not running."""
    payload = backlog(ledger, tmp_path, wrote_seconds_ago=None)
    s = payload["postmortem_summary"]
    assert s["stage"]["state"] == "dead" and s["stage"]["last_write_at"] is None
    assert s["late"] == 3 and s["catching_up"] == 0


def test_a_clear_postmortem_backlog_said_something_was_late(ledger, tmp_path):
    settled_n(ledger, tmp_path, 0)
    s = trades(ledger)["postmortem_summary"]
    assert s["stage"]["state"] == "ok" and s["late"] == 0 and s["catching_up"] == 0
    assert "catching up" not in s["line"] and "late" not in s["line"]


def test_the_stage_age_was_frozen_at_the_time_it_was_cached(ledger, tmp_path):
    """The age of the stage's last write is computed from the instant it wrote, per
    request, so a stalled stage cannot stay 'catching up' for ever."""
    fresh = backlog(ledger, tmp_path, wrote_seconds_ago=30)["postmortem_summary"]["stage"]
    assert fresh["state"] == "catching_up" and 25 <= fresh["last_write_age_s"] < 120
    stamp = (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=900)).isoformat()
    ledger.execute("UPDATE trade_postmortem SET computed_at = ?", (stamp,))
    ledger.commit()
    old = trades(ledger)["postmortem_summary"]["stage"]
    assert old["state"] == "dead" and old["last_write_age_s"] >= 899
