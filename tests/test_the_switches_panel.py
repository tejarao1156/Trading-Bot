"""The Feature status table was typed in, and went stale (UI-2b).

It still named a chain source removed on 27 Sep beside a count of what was LIVE, and
the operator looked at it and said "I see there are many turned off". The Switches
panel is generated: one row per boolean key of ``config.DEFAULTS`` plus the
environment-only switches, read off the configuration this process runs with. ON,
OFF or UNKNOWN (never OFF for a value that could not be read), where it was set,
what it does, and the ``.env`` line that would change it. It changes nothing.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from tbot import config as config_mod
from tbot.config import DEFAULTS, load_config
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, fetched_paths, script_source
from tests.test_no_control_exists_anywhere_on_the_page import _split, violations
from tests.ui2b_support import switch_row, switches_payload

NOW = dt.datetime(2026, 10, 2, 12, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def a_clean_environment(monkeypatch):
    """This machine's own TBOT_ variables must not decide what a test reads."""
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def served(tmp_path, config=None):
    cfg = {**load_config({}), "data_dir": str(tmp_path), **(config or {})}
    return api_mod._switches_payload(DashboardState(config=cfg), NOW)


def row(body, name):
    return next(r for r in body["rows"] if r["name"] == name)


def bools():
    return [k for k, v in DEFAULTS.items() if isinstance(v, bool)]


def drawn(payload, tmp_path):
    return run_page(f"""
      renderSwitches({js(payload)});
      __out={{rows:__els['switches'].innerHTML, tag:__els['t-switches'].textContent,
              asof:__els['switches-asof'].textContent, cls:__els['switches-asof'].className,
              note:__els['switches-note'].textContent}};
    """, tmp_path=tmp_path)


# ------------------------------------------------------------ generated, not typed
def test_the_switches_panel_listed_a_source_that_no_longer_exists(tmp_path, monkeypatch):
    """The typed table named a chain source nine days after it was removed. A generated
    one cannot: take a key out of ``DEFAULTS`` and its row goes with it; no row is
    named by anything but a key that exists, and the retired source is named nowhere."""
    body = served(tmp_path)
    config_rows = [r["name"] for r in body["rows"] if r["kind"] == "config"]
    assert config_rows and all(n in DEFAULTS for n in config_rows)
    monkeypatch.delitem(DEFAULTS, "source_google_news_enabled")
    gone = served(tmp_path)
    assert "source_google_news_enabled" not in [r["name"] for r in gone["rows"]], \
        "a switch that is no longer a config key still has a row"
    client = TestClient(create_app(DashboardState(config=load_config({}))))
    markup, script = _split(INDEX.read_text(encoding="utf-8"))
    everywhere = " ".join([
        json.dumps(body), json.dumps(client.get("/api/features").json()),
        json.dumps(api_mod.FEATURES), json.dumps(api_mod._SWITCH_WHAT),
        json.dumps(api_mod._ENV_SWITCHES), markup, script]).lower()
    assert "cboe_delayed" not in everywhere, \
        "a chain source removed on 27 Sep is still named on the page or in a served registry"
    # The two retired switches are not listed as if they still did something.
    assert not [r for r in body["rows"] if "cboe" in r["name"] or "nasdaq" in r["name"]]


def test_a_new_config_switch_had_no_row_on_the_page(tmp_path, monkeypatch, ):
    """Every boolean key of ``config.DEFAULTS`` is a switch and has a row, the moment it
    exists -- described or not -- and the page draws it."""
    body = served(tmp_path)
    present = [r["name"] for r in body["rows"] if r["kind"] == "config"]
    assert sorted(present) == sorted(bools()), "a boolean config key has no row (or one twice)"
    monkeypatch.setitem(DEFAULTS, "brand_new_enabled", True)
    new = served(tmp_path, {"brand_new_enabled": True})
    r = row(new, "brand_new_enabled")
    assert r["state"] == "ON" and r["env"] == "TBOT_BRAND_NEW_ENABLED"
    assert "no description" in r["what"], "an undescribed switch was left without a visible gap"
    html = drawn(new, tmp_path)["rows"]
    assert "brand_new_enabled" in html and "TBOT_BRAND_NEW_ENABLED=false" in html
    for name in bools():
        assert name in html


# ------------------------------------------------------------ where the value comes from
def test_a_switch_set_in_the_environment_showed_off_on_the_page(tmp_path, monkeypatch):
    """``TBOT_WEBULL_BARS=true`` arms the Webull bars feed. It is not a config key; the
    consumer reads it from the environment, and so does the panel."""
    off = row(served(tmp_path), "webull_bars")
    assert off["state"] == "OFF" and off["source"] == "default"
    monkeypatch.setenv("TBOT_WEBULL_BARS", "true")
    on = row(served(tmp_path), "webull_bars")
    assert on["state"] == "ON" and on["source"] == "environment", on
    assert on["detail"] and "on" in on["detail"]
    monkeypatch.setenv("TBOT_WEBULL_BARS", "shadow")
    shadow = row(served(tmp_path), "webull_bars")
    assert shadow["state"] == "ON" and "shadow" in shadow["detail"]
    html = drawn(served(tmp_path), tmp_path)["rows"]
    line = re.search(r"<tr><td title=\"TBOT_WEBULL_BARS\">.*?</tr>", html, re.S).group(0)
    assert 'class="sw-on"' in line and "environment" in line and "OFF" not in line


def test_a_config_switch_set_in_the_environment_was_called_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("TBOT_LAB_ENABLED", "false")
    cfg = load_config()                               # the configuration the bot would run with
    assert cfg["lab_enabled"] is False
    r = row(served(tmp_path, cfg), "lab_enabled")
    assert r["state"] == "OFF" and r["source"] == "environment"
    assert r["change_line"] == "TBOT_LAB_ENABLED=true"


def test_a_settings_table_row_was_called_the_default(tmp_path):
    (tmp_path / "config_cache.json").write_text(json.dumps({"lab_enabled": False}))
    r = row(served(tmp_path, {"lab_enabled": False}), "lab_enabled")
    assert r["source"] == "settings table", r
    # A value that differs from the default, with no copy of the table to explain it,
    # is not "default" either.
    (tmp_path / "config_cache.json").unlink()
    body = served(tmp_path, {"lab_enabled": False})
    assert row(body, "lab_enabled")["source"].startswith("unknown origin")
    assert body["settings_copy_note"], "a missing settings copy was not said"
    assert row(body, "dry_run")["source"] == "default"


def test_a_webull_venue_armed_only_by_a_file_was_called_armed(tmp_path, monkeypatch):
    """The host's own environment arms the venue; a ``.env`` line does not (the bot read
    it before the file was merged). Shown as the bot reads it, with the reason."""
    import tbot.app as app_mod
    monkeypatch.setattr(app_mod, "_WEBULL_ARMED_AT_START", False)
    monkeypatch.setenv("TBOT_ALLOW_WEBULL", "1")
    r = row(served(tmp_path), "allow_webull")
    assert r["state"] == "OFF" and "not in the process environment" in r["detail"]
    monkeypatch.setattr(app_mod, "_WEBULL_ARMED_AT_START", True)
    assert row(served(tmp_path), "allow_webull")["state"] == "ON"


# ------------------------------------------------------------ unknown is not off
def test_an_unreadable_switch_showed_off(tmp_path, monkeypatch):
    """A value that is missing, or not a boolean, or whose reader raised, is UNKNOWN.
    OFF would be a claim that somebody switched it off."""
    cfg = load_config({})
    del cfg["lab_enabled"]
    cfg["llm_enabled"] = "maybe"
    body = api_mod._switches_payload(DashboardState(config={**cfg, "data_dir": str(tmp_path)}), NOW)
    assert row(body, "lab_enabled")["state"] == "UNKNOWN"
    assert row(body, "llm_enabled")["state"] == "UNKNOWN"
    assert row(body, "lab_enabled")["source"] == "unknown"
    assert row(body, "dry_run")["state"] == "ON"

    import tbot.app as app_mod

    def boom(env, key):
        raise RuntimeError("cannot read")
    monkeypatch.setattr(app_mod, "_standby_on", boom)
    standby = row(served(tmp_path), "standby_stockanalysis")
    assert standby["state"] == "UNKNOWN" and "could not be read" in standby["detail"]

    nothing = api_mod._switches_payload(DashboardState(config={}), NOW)
    assert {r["state"] for r in nothing["rows"] if r["kind"] == "config"} == {"UNKNOWN"}
    assert nothing["counts"]["UNKNOWN"] >= len(bools())
    html = drawn(body, tmp_path)
    line = re.search(r"<tr><td title=\"TBOT_LAB_ENABLED\">.*?</tr>", html["rows"], re.S).group(0)
    assert 'class="sw-unknown"' in line and ">UNKNOWN<" in line and ">OFF<" not in line
    assert "Could not be read" in html["asof"] and "warn" in html["cls"]


def test_the_switches_endpoint_never_raises_on_a_hostile_config(tmp_path):
    state = DashboardState(config={"data_dir": 7, "lab_enabled": object()})
    r = TestClient(create_app(state)).get("/api/switches")
    assert r.status_code == 200 and "available" in r.json()


# ------------------------------------------------------------ the line to put in .env
def test_the_env_line_for_a_switch_changed_the_wrong_way(tmp_path, monkeypatch):
    """The line shown is the one that flips the switch, for the config switches and for
    the environment-only ones, which carry their own pair of lines."""
    body = served(tmp_path)
    assert row(body, "dry_run")["change_line"] == "TBOT_DRY_RUN=false"
    # The audited key is a MIRROR of the shipped switch (EA-2-FOLLOW-1): its row follows the
    # real key and offers the real key's line, because a line for the mirror does nothing.
    assert row(body, "exit_arms_shadow_enabled")["state"] == "ON"
    assert row(body, "exit_arms_shadow_enabled")["change_line"] == "TBOT_EXIT_ARMS_SHADOW_ENABLED=false"
    assert row(body, "exit_arms_enabled")["mirror_of"] == "exit_arms_shadow_enabled"
    assert row(body, "exit_arms_enabled")["change_line"] == "TBOT_EXIT_ARMS_SHADOW_ENABLED=false"
    assert row(body, "exit_arms_enabled")["default"] == "OFF"
    unknown = api_mod._switches_payload(DashboardState(config={}), NOW)
    line = row(unknown, "dry_run")["change_line"]
    assert "TBOT_DRY_RUN=true" in line and "TBOT_DRY_RUN=false" in line
    from tbot.config import RETIRED_MARKET_KEYS, RETIRED_MODEL_KEYS

    for r in body["rows"]:
        if r["name"] in RETIRED_MODEL_KEYS | RETIRED_MARKET_KEYS:
            # S1 (26 Nov 2026): a retired key has no `TBOT_*` name, so its row offers no line (a line for it would change nothing).
            assert r["change_line"].startswith("no .env line") and "TBOT_" not in r["change_line"], r
            continue
        assert re.fullmatch(r"TBOT_[A-Z0-9_]+=\S+", r["change_line"]) or " or " in r["change_line"], r
    body = served(tmp_path)
    by_name = {r["env"]: r for r in body["rows"] if r["kind"] == "environment"}
    assert set(by_name) == {env for env, *_ in api_mod._ENV_SWITCHES}
    seen = set()
    for env_name, _what, on_line, off_line in api_mod._ENV_SWITCHES:
        r = by_name[env_name]
        seen.add(r["state"])
        expected = {"ON": off_line, "OFF": on_line}[r["state"]]
        assert r["change_line"] == expected, (env_name, r["state"], r["change_line"])
    assert {"ON", "OFF"} <= seen, "the default environment has no switch of one state to check"
    # By spelling, not by the registry the panel reads from: an ON switch tells the
    # operator to write the OFF line.
    assert by_name["TBOT_STANDBY_STOCKANALYSIS"]["state"] == "ON"
    assert by_name["TBOT_STANDBY_STOCKANALYSIS"]["change_line"] == "TBOT_STANDBY_STOCKANALYSIS=0"
    assert by_name["TBOT_ALLOW_YAHOO"]["state"] == "OFF"
    assert by_name["TBOT_ALLOW_YAHOO"]["change_line"] == "TBOT_ALLOW_YAHOO=1"
    assert by_name["TBOT_WEBULL_BARS"]["change_line"] == "TBOT_WEBULL_BARS=on"
    # And the same switch once it is set: the line turns round with the state.
    monkeypatch.setenv("TBOT_ALLOW_YAHOO", "1")
    monkeypatch.setenv("TBOT_WEBULL_BARS", "on")
    on = {r["env"]: r for r in served(tmp_path)["rows"] if r["kind"] == "environment"}
    assert on["TBOT_ALLOW_YAHOO"]["state"] == "ON"
    assert on["TBOT_ALLOW_YAHOO"]["change_line"] == "TBOT_ALLOW_YAHOO=0"
    assert on["TBOT_WEBULL_BARS"]["state"] == "ON"
    assert on["TBOT_WEBULL_BARS"]["change_line"] == "TBOT_WEBULL_BARS=off"
    # A switch that could not be read is offered both lines, never one.
    import tbot.app as app_mod

    def boom(env, key):
        raise RuntimeError("cannot read")
    monkeypatch.setattr(app_mod, "_standby_on", boom)
    unknown = row(served(tmp_path), "standby_stockanalysis")
    assert unknown["state"] == "UNKNOWN"
    assert unknown["change_line"] == "TBOT_STANDBY_STOCKANALYSIS=1 or TBOT_STANDBY_STOCKANALYSIS=0"


# ------------------------------------------------------------ drawn
def test_the_switches_panel_counts_did_not_match_its_rows(tmp_path):
    body = switches_payload()
    out = drawn(body, tmp_path)
    assert out["tag"] == "2 on · 1 off · 1 unknown"
    assert "Off: exit_arms_enabled" in out["asof"] and "Could not be read: allow_webull" in out["asof"]
    assert out["rows"].count("<tr>") == len(body["rows"])
    real = served(tmp_path)
    counts = real["counts"]
    assert counts == {s: sum(1 for r in real["rows"] if r["state"] == s)
                      for s in ("ON", "OFF", "UNKNOWN")}


def test_a_failed_switches_read_was_drawn_as_nothing_off(tmp_path):
    none = drawn(None, tmp_path)
    assert "did not answer" in none["rows"] and none["tag"] == "no reading"
    bad = drawn({"available": False, "rows": None, "note": "the switches could not be read: X"}, tmp_path)
    assert "could not be read" in bad["rows"] and bad["tag"] == "unreadable"
    assert "Nothing is off" not in bad["asof"] and "Nothing is off" not in none["asof"]


def test_every_switches_leaf_the_endpoint_serves_has_a_reader_in_the_page(tmp_path):
    assert any(u.startswith("/api/data/switches") for u in fetched_paths())
    body = served(tmp_path)
    fn = re.search(r"function renderSwitches\(.*?\n\}\n", script_source(), re.S).group(0)
    unread = [k for k in body if not re.search(rf"\bd\.{k}\b", fn)]
    assert not unread, f"served by /api/switches and never read by the page: {unread}"
    unread = [k for k in body["rows"][0] if k not in {"kind", "default"}
              and not re.search(rf"\br\.{k}\b", fn)]
    assert not unread, f"served for every switch and never read: {unread}"


# ------------------------------------------------------------ read-only, and nothing vanished
def test_the_switches_panel_gained_a_control():
    html = INDEX.read_text(encoding="utf-8")
    assert violations(html) == []
    start = html.index('id="switches-sec"')
    for tag in ('<button type="button">turn on</button>', '<input type="checkbox" checked>',
                '<span onclick="x()">x</span>'):
        assert violations(html[:start] + tag + html[start:]), f"the lock did not see {tag!r}"
    assert "<code>" in script_source()          # the .env line is text, in a code element


def test_the_switches_panel_replaced_a_panel_the_browser_check_looks_for():
    """No panel may disappear: the real-browser check still finds Feature status, and
    now looks for the Switches panel and the exit-arms reader beside it.

    UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) named "cost alternatives"
    explicitly, among four, as research scaffolding to cut from the new Shadow/Learning tab
    (plan section 5: "precedent, cost alternatives, event study, research run"); "costalt" is no
    longer a row the browser check looks for (see
    test_the_cost_alternatives_panel_gained_a_control in test_the_cost_alternatives_reader.py).
    """
    tree = ast.parse(pathlib.Path("scripts/verify_ui.py").read_text(encoding="utf-8"))
    ids = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in (
                "PANELS", "HOME_AND_GRAPHS"):
            ids |= {elt.elts[1].value for elt in node.value.elts}
    # 5 Dec 2026 (removal, group G1): the exit-arms panel and its row are gone.
    assert {"features", "switches"} <= ids
    assert "exitarms" not in ids
    assert "costalt" not in ids
    html = INDEX.read_text(encoding="utf-8")
    for eid in ids:
        assert f'id="{eid}"' in html, f"the browser check looks for #{eid} and the page has none"


def test_the_switches_reader_changed_the_environment_or_the_config(tmp_path, monkeypatch):
    import os
    cfg = {**load_config({}), "data_dir": str(tmp_path)}
    before_cfg, before_env = dict(cfg), dict(os.environ)
    api_mod._switches_payload(DashboardState(config=cfg), NOW)
    assert cfg == before_cfg and dict(os.environ) == before_env
    assert not list(tmp_path.iterdir()), "reading the switches left a file behind"
    assert config_mod.DEFAULTS is DEFAULTS
    row_ = switch_row("x")
    assert row_["change_line"] == "TBOT_X=false"


# ------------------------------------------------------------ read the way the consumer reads
SPELLINGS = ["1", "true", "TRUE", " Yes ", "yes", "0", "false", "no", "", "on", "off", "2", "enabled"]


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_the_switches_panel_read_a_host_switch_differently_from_its_consumer(
        spelling, tmp_path, monkeypatch):
    """The panel does not import the registry or the Databento module (that would make
    their unwired functions look wired to the dead-symbol check), so it carries one
    small helper. This pins that helper to every consumer for every spelling an
    operator might write: ``=false`` must read OFF, not 'set'."""
    from tbot.broker.registry import REAL_MONEY_KEY, _switched_on
    from tbot.data.databento import allow_databento
    from tbot.data.sources import _yahoo_allowed
    env = {"TBOT_ALLOW_REAL_MONEY": spelling, "TBOT_ALLOW_DATABENTO": spelling}
    assert api_mod._host_switch_on(env, "TBOT_ALLOW_REAL_MONEY") == _switched_on(env, REAL_MONEY_KEY)
    assert api_mod._host_switch_on(env, "TBOT_ALLOW_DATABENTO") == allow_databento(env)
    monkeypatch.setenv("TBOT_ALLOW_YAHOO", spelling)
    monkeypatch.setenv("TBOT_ALLOW_REAL_MONEY", spelling)
    monkeypatch.setenv("TBOT_ALLOW_DATABENTO", spelling)
    body = served(tmp_path)
    assert (row(body, "allow_yahoo")["state"] == "ON") == _yahoo_allowed()
    assert (row(body, "allow_real_money")["state"] == "ON") == _switched_on(env, REAL_MONEY_KEY)
    assert (row(body, "allow_databento")["state"] == "ON") == allow_databento(env)


@pytest.mark.parametrize("spelling", [*SPELLINGS, "shadow", "Off", "NO"])
def test_the_switches_panel_read_a_webull_switch_differently_from_armed_for(spelling):
    """The Webull data switches are read by ``armed_for``; the panel must agree with it
    for every spelling, without importing the module (a test keeps that module's
    readers to one place)."""
    from tbot.data.webull_quotes import armed_for
    for name, which in (("TBOT_WEBULL_QUOTES", "quotes"), ("TBOT_WEBULL_CHAIN", "chain"),
                        ("TBOT_WEBULL_BARS", "bars")):
        env = {name: spelling}
        assert api_mod._webull_feature_armed(env, name) == (which in armed_for(env)), (name, spelling)


def test_a_setting_nothing_reads_was_shown_as_a_working_switch(tmp_path):
    """``source_alpaca_enabled`` is on the repository's own unread list: it shows its
    state and says plainly that changing it does nothing."""
    r = row(served(tmp_path), "source_alpaca_enabled")
    assert "nothing reads this setting" in r["what"]
    assert "nothing reads" not in row(served(tmp_path), "lab_enabled")["what"]


def test_the_switches_reader_imported_a_module_nothing_on_the_trading_path_calls():
    """Importing ``broker.registry`` or ``data.databento`` from the dashboard made
    ``webull_true_leg_quantity_enabled`` and ``Reservation`` look wired."""
    tree = ast.parse(pathlib.Path(api_mod.__file__).read_text())
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert "tbot.broker.registry" not in imported and "tbot.data.databento" not in imported
    assert "tbot.data.webull_quotes" not in imported, \
        "a second reader of the Webull quotes module (tests/test_webull_quotes.py keeps it to one)"
