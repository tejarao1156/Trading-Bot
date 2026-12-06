"""LEARNING-ARCHIVE (22 Nov 2026), display only: ``/api/resilience`` serves ``learning_archive`` and the resilience panel draws one line.

"Stale data is always visibly stale": the cell turns amber and says STALE when the newest ``lessons.json`` version is older than the
working file by more than five minutes. The route is served on a page behind a public tunnel, so no absolute path, no error text and
no destination is served. No new route, control or POST."""
from __future__ import annotations

import datetime as dt
import json
import os

from fastapi.testclient import TestClient

from tbot.ops.state_archive import LESSONS, StateArchive
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

NOW = dt.datetime(2026, 11, 22, 18, 0, tzinfo=dt.UTC)


def _archive(tmp_path) -> StateArchive:
    a = StateArchive(tmp_path, flags_enabled=lambda: False)
    a.on_save(LESSONS, json.dumps({"resolved": [{"decision_id": "a"}]}).encode(), now=NOW)
    working = tmp_path / LESSONS
    working.write_text(json.dumps({"resolved": [{"decision_id": "a"}]}))
    os.utime(working, (NOW.timestamp(), NOW.timestamp()))          # written when its version was
    return a


def test_resilience_serves_the_archive_and_never_a_path(tmp_path):
    state = DashboardState(config={"data_dir": str(tmp_path)})
    state.learning_archive = _archive(tmp_path)
    state.learning_archive.last_error = f"PermissionError: [Errno 13] {tmp_path}/learning-archive"
    body = TestClient(create_app(state)).get("/api/resilience")
    assert body.status_code == 200
    data = body.json()["learning_archive"]
    assert data["enabled"] is True and data["versions"] == 1 and data["names"] == 1 and data["stale"] is False
    assert data["off_machine"] is None and data["broken"] is False
    assert str(tmp_path) not in body.text, "an absolute path was served by /api/resilience"
    assert "PermissionError" not in body.text, "an error text was served"
    assert "path" not in data and "last_error" not in data


def test_resilience_says_none_when_this_process_has_no_archive(tmp_path):
    state = DashboardState(config={"data_dir": str(tmp_path)})
    assert TestClient(create_app(state)).get("/api/resilience").json()["learning_archive"] is None


def test_a_broken_status_did_not_break_the_page_route(tmp_path):
    class Boom:
        def status(self):
            raise RuntimeError("x")

    state = DashboardState(config={"data_dir": str(tmp_path)})
    state.learning_archive = Boom()
    assert TestClient(create_app(state)).get("/api/resilience").json()["learning_archive"] is None


def test_the_page_said_nothing_about_a_stale_archive(tmp_path):
    healthy = {"enabled": True, "names": 14, "versions": 213, "newest_lessons_age_s": 720, "stale": False, "locked": "uchg",
               "off_machine": None, "broken": False, "last_restore": None}
    stale = {**healthy, "stale": True}
    out = run_page(f"""
const a={js(healthy)}, b={js(stale)};
__out={{none: archiveCell(null), ok: archiveCell(a), stale: archiveCell(b),
        unknown: archiveCell({{...a, newest_lessons_age_s: null}}),
        restore: archiveCell({{...a, last_restore:{{name:"lessons.json"}}}}),
        off: archiveCell({{...a, off_machine:"configured"}}),
        broken: archiveCell({{enabled:false, error:"<b>x</b>"}}),
        xss: archiveCell({{...a, locked:"<script>x</script>"}})}};
""", tmp_path=tmp_path)
    assert "none in this process" in out["none"]
    assert "213 versions of 14 files" in out["ok"] and "#5fd97a" in out["ok"] and "locked with uchg" in out["ok"]
    assert "off-machine copy: none configured" in out["ok"] and "newest lessons.json version" in out["ok"]
    assert "STALE" in out["stale"] and "#ff9d3d" in out["stale"], "a stale archive looked fine"
    assert "no lessons.json version yet" in out["unknown"]
    assert "last restore lessons.json" in out["restore"] and "off-machine copy: configured" in out["off"]
    assert "unreadable" in out["broken"] and "<b>x</b>" not in out["broken"]
    assert "<script>" not in out["xss"]


def test_the_resilience_panel_draws_the_archive_line(tmp_path):
    out = run_page("""
renderResilience({running:true, stalled:false, beats:3, idle_s:1, restarts:0, recent:[], mirror:null,
  learning_archive:{enabled:true, names:2, versions:5, newest_lessons_age_s:60, stale:false, locked:"uchg", off_machine:null, broken:false}});
__out=__els["resilience"].innerHTML;
""", tmp_path=tmp_path)
    assert "<dt>learning archive</dt>" in out and "5 versions of 2 files" in out


def test_the_page_drew_a_key_the_api_does_not_serve(tmp_path):
    """LESSONS 20 Nov: a test that types the expected shape beside the code that makes it cannot fail. The cell is fed what
    ``/api/resilience`` really served for a real archive."""
    state = DashboardState(config={"data_dir": str(tmp_path)})
    state.learning_archive = _archive(tmp_path)
    served = TestClient(create_app(state)).get("/api/resilience").json()["learning_archive"]
    out = run_page(f"__out = archiveCell({js(served)});", tmp_path=tmp_path)
    assert "1 versions of 1 files" in out and "newest lessons.json version" in out and "STALE" not in out
    assert "locked with mode 0444 only" in out and "off-machine copy: none configured" in out


def test_the_page_was_amber_after_a_save_that_changed_nothing(tmp_path):
    """S2 through the API: a save with the same bytes 44 hours later (a quiet restart) is not a save the archive did not take."""
    state = DashboardState(config={"data_dir": str(tmp_path)})
    archive = _archive(tmp_path)
    state.learning_archive = archive
    body = (tmp_path / LESSONS).read_bytes()
    later = NOW + dt.timedelta(hours=44)
    (tmp_path / LESSONS).write_bytes(body)
    os.utime(tmp_path / LESSONS, (later.timestamp(), later.timestamp()))
    assert archive.on_save(LESSONS, body, now=later).status == "unchanged"
    served = TestClient(create_app(state)).get("/api/resilience").json()["learning_archive"]
    assert served["stale"] is False
    out = run_page(f"__out = archiveCell({js(served)});", tmp_path=tmp_path)
    assert "STALE" not in out and "#5fd97a" in out
