"""The UI-4 dashboard follow-ups (UI-2b verifier, EA-2-FOLLOW-1 and DRIVE-EARLY Opus reviews).

(1) UI-2b-FOLLOW. The endpoint-level "a panel never raises" wrappers of ``/api/exit_arms``,
    ``/api/cost_alternatives`` and ``/api/switches`` had no test of their own: delete one and
    nothing failed while the payload happened to be tolerant. The ten environment-only
    switches sat below the fold of a 420 px box. The typed Feature-status counts ("13 live,
    3 off") sat beside the Switches count of what is off. The "historical event study" row
    said PLANNED, blocked on a data cap that no longer applies, while the study is being built.
(2) EA-2-FOLLOW-1 concern 2. The exit-arms shadow ships ON through a NEW key; the switches
    panel offered the OLD key as a control that does nothing, the new key had no description,
    and the exit-arms panel told the reader to set the old key.
(3) DRIVE-EARLY C3. Text that still said "09:46" when the drive starts at 09:31.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import datetime as dt
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tbot.config import DEFAULTS, ENV_OVERRIDES, env_set_keys, load_config
from tbot.web import api as api_mod
from tbot.web.api import FEATURES, DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs
from tests.ui2b_support import exit_arms_off

sync_api = pytest.importorskip("playwright.sync_api")

NOW = dt.datetime(2026, 10, 3, 12, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def a_clean_environment(monkeypatch):
    """This machine's own TBOT_ variables must not decide what a test reads."""
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def served_switches(tmp_path, config=None):
    cfg = {**load_config({}), "data_dir": str(tmp_path), **(config or {})}
    return api_mod._switches_payload(DashboardState(config=cfg), NOW)


def row(body, name):
    return next(r for r in body["rows"] if r["name"] == name)


# ===================================================================== (1) the wrappers
WRAPPED = [("/api/exit_arms", "_exit_arms_payload"),
           ("/api/cost_alternatives", "_cost_alternatives_payload"),
           ("/api/switches", "_switches_payload")]


@pytest.mark.parametrize("path,payload_fn", WRAPPED)
def test_a_panel_payload_that_raised_took_its_endpoint_down(monkeypatch, path, payload_fn):
    """Each payload builder is tolerant today, so a test that feeds it hostile input passes
    with the endpoint's own try/except deleted. Make the BUILDER raise: the endpoint must
    still answer 200, say ``available: false`` and say in words that it could not be read."""
    def boom(*args, **kwargs):
        raise RuntimeError("the builder raised")

    monkeypatch.setattr(api_mod, payload_fn, boom)
    client = TestClient(create_app(DashboardState(config=load_config({}))),
                        raise_server_exceptions=False)
    r = client.get(path)
    assert r.status_code == 200, f"{path} answered {r.status_code} when its payload raised"
    body = r.json()
    assert body["available"] is False
    assert "could not be read" in body["note"], body["note"]
    assert "RuntimeError" in body["note"], "the failure is not named"


def test_a_failed_panel_read_was_drawn_as_an_empty_panel(monkeypatch, tmp_path):
    """The three fallback bodies, as the endpoints really serve them, drawn by the page's own
    renderers: each says it could not be read, in the panel, where the reader looks."""
    def boom(*args, **kwargs):
        raise RuntimeError("the builder raised")

    for _path, fn in WRAPPED:
        monkeypatch.setattr(api_mod, fn, boom)
    client = TestClient(create_app(DashboardState(config=load_config({}))),
                        raise_server_exceptions=False)
    ea, ca, sw = (client.get(p).json() for p, _ in WRAPPED)
    out = run_page(f"""
      renderExitArms({js(ea)}); renderCostAlt({js(ca)}); renderSwitches({js(sw)});
      __out={{ea:__els['exitarms'].innerHTML, ca:__els['costalt'].innerHTML,
              sw:__els['switches'].innerHTML}};
    """, tmp_path=tmp_path)
    for key in ("ea", "ca", "sw"):
        assert "could not be read" in out[key].lower(), (key, out[key])
    assert "<td>0</td>" not in out["ea"] and "<td>0</td>" not in out["sw"]


# ===================================================================== (1) the switches box
def test_the_environment_switches_sat_below_the_fold_of_the_switches_table(tmp_path):
    """The nine environment-only rows (TBOT_ALLOW_WEBULL among them, the one that arms the
    venue) came last in the payload, 24 rows down a 420 px scroll box. They lead it now."""
    body = served_switches(tmp_path)
    kinds = [r["kind"] for r in body["rows"]]
    n_env = len(api_mod._ENV_SWITCHES)
    assert kinds[:n_env] == ["environment"] * n_env, kinds[:n_env + 2]
    assert "environment" not in kinds[n_env:]
    assert {r["name"] for r in body["rows"] if r["kind"] == "config"} \
        == {k for k, v in DEFAULTS.items() if isinstance(v, bool)}, "ordering lost a row"


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 800)])
def test_the_environment_switches_were_not_visible_without_scrolling(browser, tmp_path,
                                                                     width, height):
    """In a real browser, with the real payload: every environment row is inside the box's
    visible area before anyone scrolls it."""
    real = served_switches(tmp_path)
    env_names = [r["env"] for r in real["rows"] if r["kind"] == "environment"]
    page, errors, _ = open_page(browser, width, height, tab="paper",
                                routes=routes_for_the_tabs(**{"/api/switches": real}))
    # UI-8 step 1 (2026-11-05): the Switches table now sits inside the trust strip's
    # collapsed-by-default <details>; open it to measure it, same as a reader would who
    # clicked to see it.
    page.evaluate("() => { document.getElementById('sec-switches').open = true; }")      # layout C (26 Nov 2026): the section Switches and settings
    # SEGREGATION step 4 (11 Nov 2026): one table for each strategy inside #switches; the
    # environment-only rows lead the SHARED table, so that table's own box is the one measured.
    m = page.evaluate("""(names) => {
      const rows = [...document.querySelectorAll('#switches tbody tr')];
      const first = rows.find(r => r.firstElementChild && r.firstElementChild.title === names[0]);
      if (!first) return {boxTop: 0, boxBottom: 0, scrollTop: 0, seen: names.map(n => ({n, found: false}))};
      const table = first.closest('table');
      const box = table.parentElement; const b = box.getBoundingClientRect();
      const mine = [...table.querySelectorAll('tbody tr')];
      const seen = names.map(n => { const tr = mine.find(r => r.firstElementChild.title === n);
        if (!tr) return {n, found: false};
        const r = tr.getBoundingClientRect();
        return {n, found: true, top: r.top, bottom: r.bottom}; });
      return {boxTop: b.top, boxBottom: b.bottom, scrollTop: box.scrollTop,
              clipped: getComputedStyle(box).overflowY, seen};
    }""", env_names)
    page.close()
    assert not errors, errors
    assert m["scrollTop"] == 0
    for s in m["seen"]:
        assert s["found"], f"{s['n']} has no row on the page"
        assert s["top"] >= m["boxTop"] - 1 and s["bottom"] <= m["boxBottom"] + 1, (
            f"{s['n']} sits below the fold of the switches box at {width}x{height}")


# ===================================================================== (1) feature status
def test_the_feature_status_counts_disagreed_with_the_switches_count(tmp_path):
    """Feature status said "13 live · 3 off" beside the Switches panel's own count of what is
    off, two different off-counts on one tab. The typed panel no longer counts on/off; the
    Switches panel is the only count of what is switched. A subsystem that is DOWN is still
    said, and what is not built is still counted."""
    feats = [{"name": n, "state": s, "since": None} for n, s in (
        ("a", "LIVE"), ("b", "LIVE"), ("c", "OFF"), ("d", "OFF"), ("e", "OFF"),
        ("f", "BUILDING"), ("g", "PLANNED"), ("h", "DOWN"))]
    out = run_page(f"""
      renderFeatures({{features:{js(feats)}}});
      __out={{tag:__els['t-features'].textContent, rows:__els['features'].innerHTML}};
    """, tmp_path=tmp_path)
    tag = out["tag"]
    assert not re.search(r"\b(live|off|on)\b", tag, re.I), f"the tag still counts on/off: {tag!r}"
    assert "1 DOWN" in tag and "1 building" in tag and "1 planned" in tag, tag
    assert out["rows"].count("<tr>") == len(feats), "a row went missing from the table"
    assert "Switches" in INDEX.read_text(encoding="utf-8").split("Feature status")[1][:700], \
        "the panel no longer points at the Switches panel for what is switched"


def test_the_event_study_row_said_planned_while_the_study_was_being_built(tmp_path):
    """The row said PLANNED, "blocked on five years of 5-minute bars: Yahoo caps 5-minute
    history at ~85 days". Eight years of one-minute TSLA bars are cached; it was typed
    BUILDING while the study and its reader were built (EV-1, EV-2). Both have landed, so the
    row is DERIVED from the study's file (``tests/test_event_study_reader.py`` pins that);
    here it is only checked that, with no file in the data directory, the served row is
    BUILDING with the evidence and never the old blocker."""
    typed = {name: (state, why) for name, state, _since, why in FEATURES}
    state, why = typed["historical event study"]
    assert state == api_mod.DERIVED, f"the row is typed again: {state}"
    assert "85 days" not in why and "not obtainable" not in why, "the stale blocker is still claimed"
    served = {r["name"]: r for r in TestClient(
        create_app(DashboardState(config={"data_dir": str(tmp_path)})))
        .get("/api/features").json()["features"]}
    row_ = served["historical event study"]
    assert row_["state"] == "BUILDING", row_
    assert "not produced yet" in row_["evidence"] and "85 days" not in row_["evidence"]


# ===================================================================== (2) the exit-arms key
def test_the_new_exit_arms_key_had_no_description(tmp_path):
    """``exit_arms_shadow_enabled`` is the switch that is ON by default and the one the engine
    reads; its row read "no description has been written for this switch yet"."""
    r = row(served_switches(tmp_path), "exit_arms_shadow_enabled")
    assert "no description" not in r["what"], r["what"]
    assert r["state"] == "ON" and r["default"] == "ON"
    assert "shadow" in r["what"].lower() and "no order" in r["what"].lower()
    assert r["change_line"] == "TBOT_EXIT_ARMS_SHADOW_ENABLED=false"


def test_the_old_exit_arms_key_was_offered_as_a_control_that_does_nothing(tmp_path):
    """``exit_arms_enabled`` is a copy the application writes from the new key at start, so a
    TBOT_EXIT_ARMS_ENABLED line does nothing. Its row said ON from an "unknown origin" and
    offered that line. It is marked as mirrored, follows the new key, and the line it
    offers is the one that really flips the shadow."""
    body = served_switches(tmp_path, {"exit_arms_shadow_enabled": True,
                                      "exit_arms_enabled": True})
    old = row(body, "exit_arms_enabled")
    assert old["mirror_of"] == "exit_arms_shadow_enabled"
    assert "mirror" in old["source"].lower(), old["source"]
    assert "unknown origin" not in old["source"]
    assert "does nothing" in old["what"] and "TBOT_EXIT_ARMS_SHADOW_ENABLED" in old["what"]
    assert old["change_line"] == "TBOT_EXIT_ARMS_SHADOW_ENABLED=false"
    assert "TBOT_EXIT_ARMS_ENABLED" not in old["change_line"]
    # It says what RUNS, which is the new key's value even if the copy lags it.
    lagging = row(served_switches(tmp_path, {"exit_arms_shadow_enabled": False,
                                             "exit_arms_enabled": True}), "exit_arms_enabled")
    assert lagging["state"] == "OFF" and lagging["change_line"] \
        == "TBOT_EXIT_ARMS_SHADOW_ENABLED=true"
    # No other row is a mirror, and the new key's row is the real one.
    assert [r["name"] for r in body["rows"] if r.get("mirror_of")] == ["exit_arms_enabled"]
    assert row(body, "exit_arms_shadow_enabled").get("mirror_of") is None
    # And the page says so in the row, where the reader is looking at the line.
    html = run_page(f"""
      renderSwitches({js(body)});
      __out=__els['switches'].innerHTML;
    """, tmp_path=tmp_path)
    mirrored = re.search(r'<tr><td title="TBOT_EXIT_ARMS_ENABLED">exit_arms_enabled.*?</tr>',
                         html, re.S)
    assert mirrored and "a copy of exit_arms_shadow_enabled" in mirrored.group(0), html[:400]


def test_the_exit_arms_panel_told_the_reader_to_set_a_key_that_does_nothing(tmp_path):
    """The Switched-off box told the reader to put TBOT_EXIT_ARMS_ENABLED=true in .env. Following
    that line does not turn the shadow on. The variable the panel names is the one whose
    override reaches ``exit_arms_shadow_enabled``, and the box no longer calls the switch
    "off by default" -- it ships ON."""
    out = run_page(f"""
      renderExitArms({js(exit_arms_off())});
      __out={{state:__els['exitarms-state'].innerHTML}};
    """, tmp_path=tmp_path)
    text = out["state"]
    named = re.findall(r"<code>(TBOT_[A-Z0-9_]+)=(\w+)</code>", text)
    assert len(named) == 1, text
    env_name, value = named[0]
    assert ENV_OVERRIDES[env_name] == "exit_arms_shadow_enabled", (
        f"{env_name} does not reach the shadow switch")
    assert value == "true", "the box is shown only when the shadow is off: the line turns it on"
    # Following it really does what the box says, and its opposite really rolls it back.
    assert load_config(env={env_name: "true"})["exit_arms_shadow_enabled"] is True
    assert load_config(env={env_name: "false"})["exit_arms_shadow_enabled"] is False
    assert "exit_arms_shadow_enabled" in env_set_keys({env_name: "false"})
    assert "off by default" not in text and "exit_arms_enabled is false" not in text


def test_the_exit_arms_panel_read_the_copy_instead_of_the_switch():
    """The endpoint decided "switched off" from the mirrored copy. It reads the switch the
    engine reads, and falls back to the copy only when the switch is absent (an older
    configuration); with neither, the switch is unknown and never called off."""
    def enabled(cfg):
        return api_mod._exit_arms_payload(DashboardState(config=cfg), DashboardState().view,
                                          NOW)["enabled"]
    assert enabled({"exit_arms_shadow_enabled": False, "exit_arms_enabled": True}) is False
    assert enabled({"exit_arms_shadow_enabled": True, "exit_arms_enabled": False}) is True
    assert enabled({"exit_arms_enabled": True}) is True
    assert enabled({}) is None


# ===================================================================== (3) the drive's start
PAGE = INDEX.read_text(encoding="utf-8")


def features_row(config):
    body = TestClient(create_app(DashboardState(config=config))).get("/api/features").json()
    return next(r for r in body["features"] if r["name"] == "opening drive")


def test_the_drive_window_was_typed_into_the_feature_registry(monkeypatch):
    """The registry said "fires 09:46-09:58 ET" -- stale on paper since the window ran to 15:30
    and wrong a second way once the drive began at 09:31. The window is read from the
    configuration the process runs with, so changing the config changes the text, and an
    unreadable configuration says so instead of guessing a start.

    Pinned to a full 16:00 session (Wed 25 Nov 2026): the label now ends at the minute the engine stops opening
    (D2 of the half-day rehearsal), so on a 13:00 close it reads 12:39, and this test must not depend on the day it is run."""
    monkeypatch.setattr(api_mod, "market_date", lambda _now=None: dt.date(2026, 11, 25))
    default = features_row(load_config({}))["evidence"]
    assert "09:31-15:30 ET" in default, default
    rolled_back = features_row({**load_config({}), "opening_drive_first_entry_min": 16.0,
                                "opening_drive_end_min": 28.0})["evidence"]
    assert "09:46-09:58 ET" in rolled_back and "09:31" not in rolled_back, rolled_back
    unknown = features_row({})["evidence"]
    assert not re.search(r"\d\d:\d\d-\d\d:\d\d", unknown), unknown
    assert "not readable" in unknown or "unknown" in unknown, unknown
    # The other two typed numbers in that sentence are the configuration's too.
    custom = features_row({**load_config({}), "opening_drive_move_threshold": 0.0045,
                           "opening_drive_budget_share": 0.5})["evidence"]
    assert "0.45%" in custom and "50%" in custom and "0.30%" not in custom, custom
    assert "half the per-contract budget" not in default, "the stale budget claim is back"


def test_the_drive_window_was_typed_into_the_opening_drive_route(monkeypatch):
    """``/api/opening_drive`` carries the window it reads from the same configuration, with or
    without a reading, and its docstring and the page's comment type no start time. Pinned to a full 16:00 session
    (Wed 25 Nov 2026) for the reason the test above gives."""
    monkeypatch.setattr(api_mod, "market_date", lambda _now=None: dt.date(2026, 11, 25))
    client = TestClient(create_app(DashboardState(config=load_config({}))))
    body = client.get("/api/opening_drive").json()
    assert body["window"]["label"] == "09:31-15:30 ET", body
    moved = TestClient(create_app(DashboardState(config={
        **load_config({}), "opening_drive_first_entry_min": 16.0, "opening_drive_end_min": 28.0})))
    assert moved.get("/api/opening_drive").json()["window"]["label"] == "09:46-09:58 ET"
    assert TestClient(create_app(DashboardState(config={}))).get(
        "/api/opening_drive").json()["window"] is None, "an unreadable window was guessed"
    # With a reading (the branch a live session serves almost all day) the window rides too.
    reading = SimpleNamespace(at=None, fires=False, in_window=True, direction=None, move=0.0,
                              session_open=None, last=None, bar_age_s=5.0, why="flat")
    live = TestClient(create_app(DashboardState(config=load_config({}), opening_drive=reading)))
    served = live.get("/api/opening_drive").json()
    assert served["available"] is True and served["window"]["label"] == "09:31-15:30 ET", served
    route = next(r for r in create_app(DashboardState()).routes
                 if getattr(r, "path", "") == "/api/opening_drive")
    assert "09:46" not in (route.endpoint.__doc__ or "")
    assert "09:46" not in PAGE, "the page still types the old start"


def test_the_drive_chip_did_not_say_the_window_it_was_outside_of(tmp_path):
    """"drive: outside window" named no window. The chip's tooltip says which, from the served
    field, whether or not there is a reading; an API that predates the field draws what it
    drew before. (The reading's own sentence names no time, so the label can only come from
    the field.)"""
    window = {"start": "10:05", "end": "11:20", "label": "10:05-11:20 ET"}
    reading = {"available": True, "fires": False, "in_window": False, "direction": None,
               "move": None, "why": "not inside the entry window", "bar_age_s": 20.0}
    none_yet = {"available": False, "why": "no reading yet this session"}
    out = run_page(f"""
      renderDrive({js({**reading, 'window': window})});
      const reading = __els['c-drive'].title;
      renderDrive({js({**none_yet, 'window': window})});
      const noReading = __els['c-drive'].title;
      renderDrive({js(reading)});
      const old = __els['c-drive'].title;
      renderDrive({js(none_yet)});
      __out = {{reading, noReading, old, oldNone: __els['c-drive'].title}};
    """, tmp_path=tmp_path)
    assert "10:05-11:20 ET" in out["reading"], out
    assert "10:05-11:20 ET" in out["noReading"], out
    assert "10:05" not in out["old"] and "entry window" not in out["oldNone"], out
