"""CACHE-BOOT-WARNING (25 Nov 2026), display only: ``/api/resilience`` serves ``settings`` and the resilience panel draws one row.

A boot on the local copy of the settings looked like any other boot, on the page as in the log. The loop now copies
``ConfigTable.status()`` to ``DashboardState.settings_status`` once a cycle, the route turns it into ages at the request's own
clock and serves no free text, and the page draws: green for Postgres, muted for a host that reads the copy by design, amber for a
spell on the copy, red for a process that BOOTED on it (or on the built-in defaults). No new route, control, fetch or POST.
"""
from __future__ import annotations

import datetime as dt
import logging
import types

import httpx
import respx
from fastapi.testclient import TestClient

from tbot.app import Application, build
from tbot.config import DEFAULTS
from tbot.data.sources import NEWS_SOURCES
from tbot.storage.config_table import ConfigTable
from tbot.web.api import DashboardState, create_app
from tests._settings_source_support import FakeMirror, install_clock, write_copy
from tests.page_harness import js, run_page
from tests.test_app import RSS

GREEN, AMBER, RED = "#5fd97a", "#ff9d3d", "#ff6b6b"
COPY = {"long_term_stop_fraction": 0.2, "max_trades_per_day": 7}


def _clock(monkeypatch):
    clock = install_clock(monkeypatch)
    clock.wall = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)           # the copy files the code writes are then never "in the future"
    return clock


def rebased(status, *, as_of_s=12, since_s=None, copy_s=None):
    """The same flags, with the three stamps put a known distance behind the REQUEST's clock (the route works ages out against it)."""
    now = dt.datetime.now(dt.UTC)

    def at(seconds):
        return None if seconds is None else (now - dt.timedelta(seconds=seconds)).isoformat()

    return {**status, "as_of": at(as_of_s), "since": at(since_s), "copy_written_at": at(copy_s)}


def real_status(kind, tmp_path, monkeypatch):
    """What a real ``ConfigTable`` publishes in each state, never a hand-typed dict (LESSONS 20 Nov: a test that types the shape beside
    the code that makes it cannot fail)."""
    clock = _clock(monkeypatch)
    cache = tmp_path / "config_cache.json"
    if kind == "postgres":
        table = ConfigTable(mirror=FakeMirror(COPY), cache_path=cache)
        table.load(DEFAULTS)
    elif kind == "by_design":
        write_copy(cache, COPY, clock, age_s=60)
        table = ConfigTable(mirror=None, cache_path=cache)
        table.load(DEFAULTS)
    elif kind == "spell":
        table = ConfigTable(mirror=FakeMirror(COPY), cache_path=cache)
        table.load(DEFAULTS)
        write_copy(cache, COPY, clock, age_s=720)
        table.mirror.connects = False
        clock.advance(10)
        table.load(DEFAULTS)
        clock.advance(720)
        table.load(DEFAULTS)
    elif kind == "boot_on_copy":
        write_copy(cache, COPY, clock, age_s=360)
        table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
        table.load(DEFAULTS)
    elif kind == "recovered_stale":
        write_copy(cache, COPY, clock, age_s=360)
        table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
        table.load(DEFAULTS)
        table.mirror.connects = True
        table.mirror.rows = {"long_term_stop_fraction": 0.15, "max_trades_per_day": 7}
        clock.advance(120)
        table.load(DEFAULTS)
    elif kind == "recovered_same":
        write_copy(cache, COPY, clock, age_s=360)
        table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
        table.load(DEFAULTS)
        table.mirror.connects = True
        table.mirror.rows = dict(COPY)
        clock.advance(120)
        table.load(DEFAULTS)
    elif kind == "none":
        table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
        table.load(DEFAULTS)
    else:
        raise AssertionError(kind)
    return table.status(), clock


def serve(status, *, config=None):
    state = DashboardState(config=config or {})
    state.settings_status = status
    return TestClient(create_app(state)).get("/api/resilience").json()["settings"]


def cell(served, tmp_path):
    return run_page(f"__out = settingsCell({js(served)});", tmp_path=tmp_path)


# ---------------------------------------------------------------- the route
def test_the_page_said_nothing_about_the_settings_source(tmp_path, monkeypatch):
    """The route serves what the loop published, with ages worked out at the request, and ``None`` when nothing was published."""
    state = DashboardState(config={})
    assert TestClient(create_app(state)).get("/api/resilience").json()["settings"] is None
    status, _ = real_status("boot_on_copy", tmp_path, monkeypatch)
    served = serve(rebased(status, as_of_s=12, since_s=300, copy_s=660))
    assert served["source"] == "local cache" and served["boot_source"] == "local cache"
    assert served["degraded"] is True and served["booted_on_copy"] is True and served["by_design"] is False
    assert 11 < served["as_of_age_s"] < 60 and 299 < served["since_age_s"] < 360 and 659 < served["copy_age_s"] < 720
    assert served["loads"] == 1 and served["reported"] is True
    page = cell(served, tmp_path)
    assert "BOOTED ON THE LOCAL COPY" in page and RED in page


def test_the_route_served_free_text_in_the_settings_key(tmp_path):
    """The page is reachable through a public tunnel. The route serves an enum, booleans, numbers and aware stamps, and nothing else."""
    hostile = {"reported": True, "source": "<img src=x onerror=1>", "boot_source": "local cache; DROP TABLE",
               "degraded": "yes", "by_design": 1, "booted_on_copy": "true", "needs_restart": "maybe",
               "since": "not a time", "copy_written_at": "2026-11-24T21:00:00", "as_of": "x" * 500,
               "recovered_at": {"a": 1}, "differing_rows": "many", "loads": "lots", "path": "/Users/someone/.trading-bot",
               "error": "psycopg.OperationalError: password authentication failed for user x"}
    served = serve(hostile)
    assert served["source"] is None and served["boot_source"] is None
    assert served["degraded"] is False and served["by_design"] is False and served["booted_on_copy"] is False
    assert served["needs_restart"] is None and served["differing_rows"] is None and served["loads"] == 0
    for key in ("since", "copy_written_at", "as_of", "recovered_at"):
        assert served[key] is None, f"{key}: a stamp that is not an aware time was served"
    text = str(served)
    assert "/Users/" not in text and "password" not in text and "img" not in text and "DROP" not in text
    assert set(served) <= {"reported", "source", "boot_source", "degraded", "by_design", "booted_on_copy", "booted_on_defaults",
                           "needs_restart", "since", "since_age_s", "copy_written_at", "copy_age_s", "as_of", "as_of_age_s",
                           "recovered_at", "differing_rows", "loads"}


def test_a_boolean_was_served_as_a_count(tmp_path):
    """``True`` is an ``int`` in Python. A count the route serves is a number that was counted: a boolean is no count and reads as unknown."""
    served = serve({"reported": True, "source": "postgres", "loads": True, "differing_rows": True})
    assert served["loads"] == 0 and served["differing_rows"] is None
    served = serve({"reported": True, "source": "postgres", "loads": 5, "differing_rows": 0})
    assert served["loads"] == 5 and served["differing_rows"] == 0, "a real zero must stay a zero"


def test_a_stamp_from_the_future_drew_a_negative_age(tmp_path):
    future = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)).isoformat()
    served = serve({"reported": True, "source": "postgres", "as_of": future, "copy_written_at": future, "since": future})
    assert served["as_of_age_s"] is None and served["copy_age_s"] is None and served["since_age_s"] is None
    assert "read time unknown" in cell(served, tmp_path), "an unknown age is said, never 0 s"


def test_a_settings_status_that_raised_broke_the_resilience_route(tmp_path):
    class Boom(dict):
        def get(self, *a, **k):
            raise RuntimeError("x")

        def __getitem__(self, k):
            raise RuntimeError("x")

    state = DashboardState(config={})
    state.settings_status = Boom(reported=True)
    body = TestClient(create_app(state)).get("/api/resilience")
    assert body.status_code == 200 and body.json()["settings"] is None
    state.settings_status = "not a mapping"
    assert TestClient(create_app(state)).get("/api/resilience").json()["settings"] is None


def test_the_switch_off_was_drawn_as_a_reading(tmp_path):
    served = serve({"reported": False, "source": None})
    assert served == {"reported": False}
    assert "not reported" in cell(served, tmp_path) and GREEN not in cell(served, tmp_path)


# ---------------------------------------------------------------- the page
def test_a_cache_boot_row_drew_green_on_the_page(tmp_path, monkeypatch):
    """A boot on the copy is red, a spell is amber, a host with no database is muted, and none of them is the colour of ``postgres``."""
    drawn = {}
    for kind, since, copy in (("postgres", None, None), ("by_design", None, None), ("spell", 720, 1440), ("boot_on_copy", 360, 360),
                              ("recovered_stale", None, None), ("recovered_same", None, None), ("none", 90, None)):
        sub = tmp_path / kind
        sub.mkdir()
        status, _ = real_status(kind, sub, monkeypatch)
        drawn[kind] = cell(serve(rebased(status, as_of_s=12, since_s=since, copy_s=copy)), tmp_path)
    assert GREEN in drawn["postgres"] and "postgres" in drawn["postgres"] and "read 12 s ago" in drawn["postgres"]
    assert "local copy by design" in drawn["by_design"] and GREEN not in drawn["by_design"] and RED not in drawn["by_design"]
    assert "LOCAL COPY for 12 min" in drawn["spell"] and "copy written 24 min ago" in drawn["spell"]
    assert AMBER in drawn["spell"] and GREEN not in drawn["spell"]
    assert "BOOTED ON THE LOCAL COPY" in drawn["boot_on_copy"] and RED in drawn["boot_on_copy"]
    assert "6 min" in drawn["boot_on_copy"] and "NOT in force" in drawn["boot_on_copy"]
    assert "restart while flat to read them" in drawn["boot_on_copy"], "the restart rule of this repository: while flat"
    assert RED in drawn["recovered_stale"] and "1 row(s) differ" in drawn["recovered_stale"]
    assert "restart while flat to read them" in drawn["recovered_stale"]
    assert AMBER in drawn["recovered_same"] and "no restart" in drawn["recovered_same"]
    assert "NO SETTINGS SOURCE" in drawn["none"] and RED in drawn["none"] and "BUILT-IN defaults" in drawn["none"]
    for kind, html in drawn.items():
        if kind != "postgres":
            assert GREEN not in html, f"{kind} drew in the colour of a healthy Postgres read"


def test_a_process_booted_on_the_defaults_with_a_copy_now_readable_drew_amber_or_green(tmp_path, monkeypatch):
    clock = _clock(monkeypatch)
    cache = tmp_path / "config_cache.json"
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
    table.load(DEFAULTS)
    write_copy(cache, COPY, clock, age_s=30)
    clock.advance(120)
    table.load(DEFAULTS)
    html = cell(serve(rebased(table.status(), as_of_s=3, since_s=120, copy_s=150)), tmp_path)
    assert "BOOTED ON THE BUILT-IN DEFAULTS" in html and RED in html and GREEN not in html and AMBER not in html
    assert "restart while flat to read the copy" in html


def test_a_later_spell_after_a_clean_copy_boot_drew_red(tmp_path, monkeypatch):
    """A process that booted on a copy equal to Postgres (so it runs on the right rows) and meets a LATER spell is in an ordinary spell: amber.
    The red is for the rows it may be running on, and ``needs_restart`` False says they are right."""
    clock = _clock(monkeypatch)
    cache = tmp_path / "config_cache.json"
    write_copy(cache, COPY, clock, age_s=360)
    table = ConfigTable(mirror=FakeMirror(dict(COPY), connects=False), cache_path=cache)
    table.load(DEFAULTS)
    table.mirror.connects = True
    clock.advance(60)
    table.load(DEFAULTS)                                           # recovery: nothing differs, no restart is needed
    write_copy(cache, COPY, clock, age_s=30)
    table.mirror.connects = False
    clock.advance(60)
    table.load(DEFAULTS)                                           # a new, ordinary spell
    status = table.status()
    assert status["booted_on_copy"] is True and status["needs_restart"] is False and status["degraded"] is True
    html = cell(serve(rebased(status, as_of_s=3, since_s=60, copy_s=90)), tmp_path)
    assert "LOCAL COPY for 1 min" in html and AMBER in html and RED not in html and "BOOTED ON" not in html


def test_a_recovered_boot_on_the_defaults_drew_the_copy_wording(tmp_path, monkeypatch):
    """Booted with no source at all, Postgres back: the process still runs on the BUILT-IN defaults, and the cell says so in those words
    (a cell that said "LOCAL COPY" here would send the operator to a file that never existed)."""
    clock = _clock(monkeypatch)
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=tmp_path / "config_cache.json")
    table.load(DEFAULTS)
    table.mirror.connects = True
    table.mirror.rows = dict(COPY)
    clock.advance(90)
    table.load(DEFAULTS)
    status = table.status()
    assert status["source"] == "postgres" and status["booted_on_defaults"] is True and status["needs_restart"] is True
    html = cell(serve(rebased(status, as_of_s=4)), tmp_path)
    assert "BOOTED ON THE BUILT-IN DEFAULTS" in html and RED in html and "THE LOCAL COPY" not in html
    assert "restart while flat to read them" in html


def test_a_negative_age_drew_as_zero_seconds(tmp_path):
    """The route serves no negative age, and the page does not trust that: an age under zero is unknown, never "0 s ago"."""
    out = run_page("""
__out = [settingsCell({reported:true, source:"postgres", as_of_age_s:-5}),
         settingsCell({reported:true, source:"local cache", degraded:true, since_age_s:-30, copy_age_s:-30})];
""", tmp_path=tmp_path)
    assert "read time unknown" in out[0] and "0 s" not in out[0]
    assert "copy age unknown" in out[1] and "0 s" not in out[1] and "LOCAL COPY for" not in out[1]


def test_a_mid_life_loss_of_both_sources_drew_the_whole_process_on_the_defaults(tmp_path, monkeypatch):
    """Both sources lost in the middle of a run: only the strategy tiers read the built-in defaults (the rows read at boot stay). The cell must
    not say the whole process runs on them; a process that BOOTED with no source says it does."""
    clock = _clock(monkeypatch)
    table = ConfigTable(mirror=FakeMirror(dict(COPY)), cache_path=tmp_path / "config_cache.json")
    table.load(DEFAULTS)
    (tmp_path / "config_cache.json").unlink()
    table.mirror.connects = False
    clock.advance(30)
    table.load(DEFAULTS)
    status = table.status()
    assert status["source"] == "none" and status["booted_on_defaults"] is False and status["degraded"] is True
    mid = cell(serve(rebased(status, as_of_s=3, since_s=30)), tmp_path)
    assert "NO SETTINGS SOURCE" in mid and RED in mid and "the strategy tiers read the BUILT-IN defaults" in mid, mid
    assert "this process runs on" not in mid and "running on the BUILT-IN defaults" not in mid, mid
    sub = tmp_path / "boot_none"
    sub.mkdir()
    boot, _ = real_status("none", sub, monkeypatch)
    assert "running on the BUILT-IN defaults" in cell(serve(rebased(boot, as_of_s=3, since_s=30)), tmp_path)


def test_an_absent_settings_key_drew_green(tmp_path):
    out = run_page("__out = [settingsCell(null), settingsCell(undefined), settingsCell({reported:true, source:null, loads:0}), "
                   "settingsCell({reported:true, source:'something else'})];", tmp_path=tmp_path)
    assert "no reading published" in out[0] and "no reading published" in out[1]
    assert "no load recorded yet" in out[2] and "no load recorded yet" in out[3]
    for html in out:
        assert GREEN not in html


def test_the_settings_row_drew_a_server_string_as_markup(tmp_path):
    """Every string of the served object goes through ``esc()`` or is never drawn; a hostile prefix on every string leaf draws no tag."""
    hostile = "<img src=x onerror=window.__pwned=1>"
    served = {"reported": True, "source": "local cache", "boot_source": "local cache", "degraded": True, "by_design": False,
              "booted_on_copy": True, "booted_on_defaults": False, "needs_restart": None, "since": hostile + "2026-11-24T21:00:00+00:00",
              "since_age_s": 5000, "copy_written_at": hostile + "2026-11-24T20:00:00+00:00", "copy_age_s": 360,
              "as_of": hostile, "as_of_age_s": 3, "recovered_at": hostile, "differing_rows": 2, "loads": 4}
    for variant in (served, {**served, "source": "postgres", "needs_restart": True},
                    {**served, "source": "none", "booted_on_copy": False}, {**served, "booted_on_copy": False}):
        html = cell(variant, tmp_path)
        assert "<img" not in html, html


def test_the_resilience_panel_drew_no_settings_row(tmp_path):
    out = run_page("""
renderResilience({running:true, stalled:false, beats:3, idle_s:1, restarts:0, recent:[], mirror:null, learning_archive:null,
  settings:{reported:true, source:"postgres", boot_source:"postgres", degraded:false, by_design:false, booted_on_copy:false,
            booted_on_defaults:false, needs_restart:null, as_of_age_s:12, loads:3}});
__out=__els["resilience"].innerHTML;
""", tmp_path=tmp_path)
    assert "<dt>settings</dt>" in out and "postgres" in out and "read 12 s ago" in out
    absent = run_page("""
renderResilience({running:true, stalled:false, beats:3, idle_s:1, restarts:0, recent:[], mirror:null});
__out=__els["resilience"].innerHTML;
""", tmp_path=tmp_path)
    assert "<dt>settings</dt>" in absent and "no reading published" in absent


def test_the_page_drew_a_key_the_api_does_not_serve(tmp_path, monkeypatch):
    """The cell is fed what ``/api/resilience`` really served for a real table in each state, not a dict typed beside the code."""
    status, _ = real_status("spell", tmp_path, monkeypatch)
    html = cell(serve(rebased(status, as_of_s=5, since_s=700, copy_s=1500)), tmp_path)
    assert "LOCAL COPY for 11 min" in html and AMBER in html and "copy written 25 min ago" in html


# ---------------------------------------------------------------- the features row
def _features(st):
    return {f["name"]: f for f in TestClient(create_app(st)).get("/api/features").json()["features"]}


def _mirror(**kw):
    base = {"enabled": True, "connected": True, "tables": ["a"] * 10, "last_error": None, "behind_rows": 0, "dropped": 0}
    base.update(kw)
    return base


def test_the_postgres_row_said_live_while_the_settings_read_the_copy(tmp_path, monkeypatch):
    status, _ = real_status("spell", tmp_path, monkeypatch)
    status = rebased(status, as_of_s=5, since_s=700, copy_s=1500)
    st = DashboardState(config={})
    st.mirror_status = _mirror()
    quiet = _features(st)["Postgres storage"]["evidence"]
    assert "LOCAL COPY" not in quiet
    st.settings_status = status
    row = _features(st)["Postgres storage"]
    assert "LOCAL COPY" in row["evidence"] and "not in force" in row["evidence"], row["evidence"]
    # A spell inside a process that booted on Postgres: only the strategy tiers come from the copy, and the clause says that.
    assert "the strategy tiers are being read from the LOCAL COPY" in row["evidence"], row["evidence"]
    assert "the settings are being read" not in row["evidence"], row["evidence"]
    st.mirror_status = _mirror(connected=False, last_error="timeout")
    assert "LOCAL COPY" in _features(st)["Postgres storage"]["evidence"], "the outage row is where the copy matters most"
    st.mirror_status = _mirror(enabled=False, connected=False)
    st.settings_status = {**status, "degraded": False, "by_design": True}
    assert "LOCAL COPY" not in _features(st)["Postgres storage"]["evidence"], "a host with no database reads the copy on purpose"


def test_the_stalled_postgres_row_said_nothing_of_the_copy(tmp_path, monkeypatch):
    """The third branch of the row that is not OFF: connected but STALLED. A mirror that is stalled is exactly when the settings fall back."""
    status, _ = real_status("spell", tmp_path, monkeypatch)
    st = DashboardState(config={})
    st.mirror_status = _mirror(stalled={"fill": "a statement was refused"})
    st.settings_status = rebased(status, as_of_s=5, since_s=700, copy_s=1500)
    row = _features(st)["Postgres storage"]
    assert "STALLED" in row["evidence"] and "LOCAL COPY" in row["evidence"], row["evidence"]


def test_a_process_that_booted_on_the_copy_read_all_its_settings_from_it(tmp_path, monkeypatch):
    """The other side of the wording: a process that STARTED on the copy runs every row from it, and the clause says "the settings"."""
    status, _ = real_status("boot_on_copy", tmp_path, monkeypatch)
    st = DashboardState(config={})
    st.mirror_status = _mirror()
    st.settings_status = rebased(status, as_of_s=5, since_s=300, copy_s=360)
    evidence = _features(st)["Postgres storage"]["evidence"]
    assert "the settings are being read from the LOCAL COPY" in evidence and "the strategy tiers are being read" not in evidence, evidence


def test_the_postgres_row_hid_that_no_settings_source_answered(tmp_path, monkeypatch):
    status, _ = real_status("none", tmp_path, monkeypatch)
    st = DashboardState(config={})
    st.mirror_status = _mirror(connected=False, last_error="timeout")
    st.settings_status = rebased(status, as_of_s=5, since_s=90)
    evidence = _features(st)["Postgres storage"]["evidence"]
    assert "NO settings source answers" in evidence and "built-in defaults are in force" in evidence, evidence
    # In the middle of a run (the process booted on Postgres) only the strategy tiers fall to the built-in defaults.
    mid_state = DashboardState(config={})
    mid_state.mirror_status = _mirror(connected=False, last_error="timeout")
    mid_state.settings_status = {**st.settings_status, "booted_on_defaults": False}
    mid = _features(mid_state)["Postgres storage"]["evidence"]
    assert "NO settings source answers" in mid and "the strategy tiers read the built-in defaults" in mid, mid
    assert "built-in defaults are in force" not in mid, mid
    st.settings_status = {**st.settings_status, "degraded": False, "by_design": True}
    assert "NO settings source" not in _features(st)["Postgres storage"]["evidence"], "a host with no database is not in trouble"


# ---------------------------------------------------------------- the loop
class _Dash:
    settings_status = None


def _loop(reader):
    return types.SimpleNamespace(dashboard=_Dash(), settings_status_reader=reader)


def test_the_loop_never_published_the_settings_source():
    app = _loop(lambda: {"source": "postgres", "loads": 3})
    Application._publish_settings_status(app)
    assert app.dashboard.settings_status == {"source": "postgres", "loads": 3}


def test_a_broken_settings_reader_stopped_the_cycle(caplog):
    def boom():
        raise RuntimeError("the status failed")

    app = _loop(boom)
    app.dashboard.settings_status = {"source": "postgres"}
    with caplog.at_level(logging.DEBUG):
        Application._publish_settings_status(app)                # never raises
    assert app.dashboard.settings_status == {"source": "postgres"}, "a failed read must keep the last published reading"
    for nothing in (None, "not callable"):
        quiet = _loop(nothing)
        Application._publish_settings_status(quiet)
        assert quiet.dashboard.settings_status is None
    no_dashboard = types.SimpleNamespace(dashboard=None, settings_status_reader=lambda: {"loads": 1})
    Application._publish_settings_status(no_dashboard)
    not_a_dict = _loop(lambda: ["not", "a", "dict"])
    Application._publish_settings_status(not_a_dict)
    assert not_a_dict.dashboard.settings_status is None


@respx.mock
def test_a_cycle_ran_and_never_published_the_settings_source(tmp_path):
    """Behaviour, not a grep: the real ``run_once`` of a real built app publishes the settings source. No database is configured, so the
    copy (or its absence) is the source by design and the page says so."""
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    (tmp_path / "config_cache.json").write_text('{"max_chain_staleness_s": 1200}')
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.dashboard is not None and app.dashboard.settings_status is None, "the fixture published already"
        assert callable(app.settings_status_reader), "build never handed the loop the settings reader"
        app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
        status = app.dashboard.settings_status
        assert isinstance(status, dict) and status["loads"] >= 1, "the cycle ran and published no settings source"
        # The publish comes AFTER the tier read of the same cycle: the settings load that read made is in what was published.
        assert status["loads"] >= 2 and status["loads"] == app.settings_status_reader()["loads"], (
            "the cycle published the settings source before its own tier read: the page lags a cycle behind")
        assert status["source"] == "local cache" and status["by_design"] is True and status["degraded"] is False
        served = TestClient(create_app(app.dashboard)).get("/api/resilience").json()["settings"]
        assert served["by_design"] is True and served["source"] == "local cache"
    finally:
        app.close()
