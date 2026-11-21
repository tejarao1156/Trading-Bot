"""P-14 (W2-PAGE, RULES-13, 21 Nov 2026): the Switches page listed every boolean and none of the nine string modes.

`long_term_mode`, `opening_drive_mode`, `macd_rsi_mode`, `signal_desk_mode`, `held_read_mode`, `held_watch_mode`,
`exit_trend_mode`, `chart_gate_mode` and `earnings_blackout_mode` decide whether a strategy places a paper order or
only records, whether a read may sell, and how the earnings blackout works; each is one settings row or one `TBOT_`
line. `/api/switches` now serves a `modes` table (value, where it was set, the legal values, the line that puts it back)
and the page draws it under the booleans.

An unreadable value is "unreadable", never the nearest mode: the exact string must be one of the legal values (the way
`config_table.FORMATS` and every reader judge it). The legal values are `tbot.config`'s own tuples, and the settings
table's own validators (`FORMATS`) must agree with them (tested).
"""
from __future__ import annotations

import datetime as dt
import os

import pytest
from fastapi.testclient import TestClient

from tbot import config as config_mod
from tbot.config import DEFAULTS, load_config
from tbot.storage.config_table import FORMATS
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

NOW = dt.datetime(2026, 10, 2, 12, 0, tzinfo=dt.UTC)
MODE_KEYS = ("long_term_mode", "opening_drive_mode", "macd_rsi_mode", "signal_desk_mode", "held_read_mode",
             "held_watch_mode", "exit_trend_mode", "chart_gate_mode", "earnings_blackout_mode")
NOT_MODES = {"expiry_no_open_after", "account_type", "profile"}      # the other keys of config_table.FORMATS


@pytest.fixture(autouse=True)
def a_clean_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def _served(tmp_path, config=None) -> dict:
    cfg = {**load_config({}), "data_dir": str(tmp_path), **(config or {})}
    return api_mod._switches_payload(DashboardState(config=cfg), NOW)


def _mode(body, name) -> dict:
    return next(r for r in body["modes"] if r["name"] == name)


# ===================================================== the mistake: nine modes, none on the page
def test_the_switches_page_hid_the_string_modes(tmp_path):
    body = _served(tmp_path)
    assert [r["name"] for r in body["modes"]] == list(MODE_KEYS)
    for r in body["modes"]:
        assert r["state"] == DEFAULTS[r["name"]] or r["state"] == load_config({})[r["name"]], r
        assert r["source"] in ("default", "environment", "settings table"), r
        assert r["legal"] and r["state"] in r["legal"], r
        assert r["rollback"].startswith(f"TBOT_{r['name'].upper()}="), r["rollback"]
        assert r["rollback"].split("=", 1)[1] in r["legal"], "the way back must be a legal value"
        assert r["what"], r


def test_the_mode_table_listed_every_mode_key_of_the_settings_table():
    """A new mode added to `config_table.FORMATS` must be listed here: a mode with no row is a mode nobody sees."""
    assert set(MODE_KEYS) == set(FORMATS) - NOT_MODES, set(FORMATS) - NOT_MODES - set(MODE_KEYS)


@pytest.mark.parametrize("key", MODE_KEYS)
def test_a_legal_value_list_disagreed_with_the_settings_format(tmp_path, key):
    """The row's legal values are the code's; the settings table's own validator must accept each and refuse a
    value that is not on the list."""
    legal = _mode(_served(tmp_path), key)["legal"]
    accepts = FORMATS[key][0]
    assert all(accepts(v) for v in legal), (key, legal)
    assert not accepts("Z-not-a-mode"), key
    assert not accepts(legal[0].upper() if legal[0].upper() != legal[0] else legal[0] + " "), \
        f"{key}: a differently spelt value was accepted"


def test_an_unreadable_mode_was_drawn_as_a_legal_one(tmp_path):
    body = _served(tmp_path, {"long_term_mode": "Act", "held_read_mode": 5, "chart_gate_mode": None,
                              "macd_rsi_mode": "shadow"})
    for key in ("long_term_mode", "held_read_mode", "chart_gate_mode"):
        row = _mode(body, key)
        assert row["state"] == "UNREADABLE" and row["value"] is None, (key, row)
    assert _mode(body, "long_term_mode")["raw"] == "'Act'", "the unreadable value is shown as it is, never as 'act'"
    assert _mode(body, "macd_rsi_mode")["state"] == "shadow"


def test_a_mode_set_by_the_environment_said_default(tmp_path, monkeypatch):
    monkeypatch.setenv("TBOT_HELD_READ_MODE", "shadow")
    cfg = {"held_read_mode": "shadow"}
    assert _mode(_served(tmp_path, cfg), "held_read_mode")["source"] == "environment"
    assert _mode(_served(tmp_path, cfg), "long_term_mode")["source"] == "default"


def test_the_mode_table_was_a_second_description_of_the_booleans(tmp_path):
    """The boolean rows are unchanged: no mode is among them (a string is not a switch)."""
    body = _served(tmp_path)
    assert not {r["name"] for r in body["rows"]} & set(MODE_KEYS)


def test_the_route_served_the_modes_read_only(tmp_path):
    state = DashboardState(config={**load_config({}), "data_dir": str(tmp_path)})
    client = TestClient(create_app(state))
    body = client.get("/api/switches").json()
    assert [r["name"] for r in body["modes"]] == list(MODE_KEYS)
    assert client.post("/api/switches").status_code in (404, 405)


def test_a_mode_rollback_named_a_value_that_is_not_the_safer_one():
    """The way back is a documented value of the dated entries (CLAUDE.md sections 3 to 7): shadow for the four
    strategies, off for the held reads and the chart-reading exit, full for the earnings blackout, record for the
    chart gate (its paper default: records and refuses nothing)."""
    assert api_mod._MODE_ROLLBACK == {
        "long_term_mode": "shadow", "opening_drive_mode": "shadow", "macd_rsi_mode": "shadow",
        "signal_desk_mode": "shadow", "held_read_mode": "off", "held_watch_mode": "off",
        "exit_trend_mode": "off", "chart_gate_mode": "record", "earnings_blackout_mode": "full"}
    assert api_mod._MODE_LEGAL["held_watch_mode"] == config_mod.HELD_WATCH_MODES
    assert "act" not in api_mod._MODE_LEGAL["held_watch_mode"], "act is reserved and refused for the watch"


# ===================================================== the page
def _draw(tmp_path, d) -> str:
    return run_page(f"renderSwitches({js(d)}); __out=__els['switch-modes'].innerHTML;", tmp_path=tmp_path)


def test_the_page_drew_the_string_modes(tmp_path):
    html = _draw(tmp_path, _served(tmp_path))
    for key in MODE_KEYS:
        assert key in html, key
    assert "legal values" in html.lower() and "TBOT_HELD_READ_MODE=off" in html
    assert "default" in html


def test_the_page_drew_an_unreadable_mode_as_a_mode(tmp_path):
    body = _served(tmp_path, {"long_term_mode": "Act"})
    html = _draw(tmp_path, body)
    row = html[html.index("long_term_mode"):]
    row = row[:row.index("</tr>")]
    assert "unreadable" in row.lower() and "&#39;Act&#39;" in row.replace("&apos;", "&#39;"), row
    assert ">act<" not in row, "an unreadable value was drawn as the nearest mode"


def test_an_older_server_answer_without_modes_said_nothing_of_them(tmp_path):
    body = _served(tmp_path)
    del body["modes"]
    html = _draw(tmp_path, body)
    assert "not served" in html and "long_term_mode" not in html


def test_a_mode_text_was_drawn_as_markup(tmp_path):
    body = _served(tmp_path)
    body["modes"][0] = {**body["modes"][0], "name": "<img src=x onerror=alert(1)>", "what": "<b>x</b>",
                        "rollback": "<i>y</i>", "source": "<u>z</u>"}
    html = _draw(tmp_path, body)
    assert "<img" not in html and "<b>x</b>" not in html and "<i>y</i>" not in html and "<u>z</u>" not in html


def test_the_new_panel_was_not_listed_for_the_browser_check():
    from pathlib import Path
    verify = (Path(__file__).resolve().parents[1] / "scripts" / "verify_ui.py").read_text(encoding="utf-8")
    assert '"switch-modes"' in verify
