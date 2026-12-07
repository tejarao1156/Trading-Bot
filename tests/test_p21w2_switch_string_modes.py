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
             "held_watch_mode", "exit_trend_mode", "chart_gate_mode", "earnings_blackout_mode",
             "long_term_entry_read_mode", "long_term_entry_gate")
# G-W (6 Dec 2026): `long_term_entry_gate` is the eleventh string mode (multi_tf / legacy_1m); it has no rollback line on purpose.
STRATEGY_MODE_KEYS = ("long_term_mode", "opening_drive_mode", "macd_rsi_mode", "signal_desk_mode")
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
        if r["name"] in STRATEGY_MODE_KEYS:       # no live tier read yet: the boot word, said as such (W1)
            assert r["source"].startswith("boot value (") and "live tier has not been read yet" in r["source"], r
        else:
            assert r["source"] in ("default", "environment", "settings table"), r
        assert r["legal"] and r["state"] in r["legal"], r
        if r["rollback"] is not None:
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
    # P3-2 (21 Nov 2026, the W2-PAGE verifier's note N1): this pinned "boot value (default; ...". The word "default" there is
    # the origin of the boot copy, not the state, and the W1 review asked for it to be gone: the origin is now "built-in".
    # `tests/test_p3_live_tier_age.py` pins that no origin is called "default" before a live tier is read.
    assert _mode(_served(tmp_path, cfg), "opening_drive_mode")["source"].startswith("boot value (built-in;"), \
        "a strategy mode with no live tier read yet says it is the boot value (W1)"
    assert _mode(_served(tmp_path, cfg), "held_watch_mode")["source"] == "default"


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
    """The way back is a documented value of the dated entries (CLAUDE.md sections 3 to 7): shadow for the three
    strategies that ship in shadow, off for the held reads and the chart-reading exit, full for the earnings blackout,
    and VETO for the chart gate (config.py: "The one row back is `chart_gate_mode` veto"; docs/chart-gate.md). `record`
    is the paper default, so a line that says `record` changes nothing (W2). `long_term_mode` has NO way back through
    this key: shadow would stop paper trading of long_term; its rollback is four other rows (LONG_TERM_ROLLBACK)."""
    assert api_mod._MODE_ROLLBACK == {
        "long_term_mode": None, "opening_drive_mode": "shadow", "macd_rsi_mode": "shadow",
        "signal_desk_mode": "shadow", "held_read_mode": "off", "held_watch_mode": "off",
        "exit_trend_mode": "off", "chart_gate_mode": "veto", "earnings_blackout_mode": "full",
        "long_term_entry_read_mode": "off",
        # 6 Dec 2026 (G-W): the F2 entry gate key has NO way back through this key either: `legacy_1m` is the rule the operator stopped; the way to
        # stop buying is `long_term_mode` shadow, or `long_term_enabled` false.
        "long_term_entry_gate": None}
    assert api_mod._MODE_LEGAL["held_watch_mode"] == config_mod.HELD_WATCH_MODES
    assert "act" not in api_mod._MODE_LEGAL["held_watch_mode"], "act is reserved and refused for the watch"


def test_the_chart_gate_way_back_was_the_value_it_already_had():
    """W2: the value is read off the documentation in config.py, not typed here."""
    import re
    from pathlib import Path

    source = (Path(config_mod.__file__)).read_text(encoding="utf-8")
    documented = re.search(r"row back is `chart_gate_mode` (\w+)", source)
    assert documented, "config.py no longer documents the way back"
    assert api_mod._MODE_ROLLBACK["chart_gate_mode"] == documented.group(1) == "veto"
    assert api_mod._MODE_ROLLBACK["chart_gate_mode"] != DEFAULTS["chart_gate_mode"], \
        "the way back is the value the mode already has: following the line changes nothing"


def test_the_long_term_mode_line_turned_paper_trading_off_without_saying_so(tmp_path):
    """W2: the row said "To put it back ... TBOT_LONG_TERM_MODE=shadow", a line that STOPS paper trading of long_term.
    It gives no way back, and every legal value says exactly what it does."""
    row = _mode(_served(tmp_path), "long_term_mode")
    assert row["rollback"] is None, row["rollback"]
    lines = {c["value"]: c for c in row["change_lines"]}
    assert set(lines) == set(row["legal"]) == {"act", "shadow"}
    assert lines["shadow"]["line"] == "TBOT_LONG_TERM_MODE=shadow"
    assert "no order" in lines["shadow"]["says"] and "pauses" in lines["shadow"]["says"], lines["shadow"]
    assert "paper order" in lines["act"]["says"], lines["act"]


def test_every_legal_value_said_what_it_does(tmp_path):
    for row in _served(tmp_path)["modes"]:
        assert [c["value"] for c in row["change_lines"]] == row["legal"], row["name"]
        for c in row["change_lines"]:
            assert c["line"] == f"TBOT_{row['name'].upper()}={c['value']}" and c["says"], (row["name"], c)


def test_the_chart_gate_text_left_out_the_master_switch(tmp_path):
    """W8: `chart_gate_enabled` false is `off` whatever the mode says (config.py)."""
    row = _mode(_served(tmp_path), "chart_gate_mode")
    assert "chart_gate_enabled" in row["what"] and "master switch" in row["what"], row["what"]


# ===================================================== W1: the four strategy modes are the LIVE tiers
LIVE_AT = NOW - dt.timedelta(seconds=40)


def _with_live_tiers(tmp_path, tiers, config=None) -> DashboardState:
    state = DashboardState(config={**load_config({}), "data_dir": str(tmp_path), **(config or {})})
    if tiers is not None:
        state.live_tiers, state.live_tiers_at = dict(tiers), LIVE_AT
    return state


def test_the_modes_table_showed_the_boot_tier_after_a_live_pause(tmp_path):
    """W1 (REVIEW.md): `DashboardState.config` is the boot copy. Boot `long_term_mode` act; the live tier (what
    `/api/status` serves, re-read from the settings each cycle) says shadow after a pause by hand. The table said act,
    source default, until the 06:00 restart, beside a strip that said "Paused by you"."""
    from tbot.web.api import _strategy_tiers_payload

    state = _with_live_tiers(tmp_path, {"long_term": "shadow", "opening_drive": "shadow", "macd_rsi": "shadow",
                                        "signal_desk": "shadow"}, {"long_term_mode": "act"})
    row = _mode(api_mod._switches_payload(state, NOW), "long_term_mode")
    served_tier = _strategy_tiers_payload(state)["tiers"]["long_term"]
    assert served_tier == "shadow", "the premise: /api/status says shadow"
    assert row["state"] == "shadow", f"the table said {row['state']!r} while /api/status says shadow"
    assert row["source"] != "default" and "live" in row["source"], row["source"]
    assert row["live"] is True and row["live_age_s"] == 40.0, row
    assert "boot" in row["note"] and "act" in row["note"], "the boot word that differs is said"


def test_the_live_tier_paper_was_drawn_as_paper(tmp_path):
    state = _with_live_tiers(tmp_path, {"long_term": "paper", "opening_drive": "paper", "macd_rsi": "shadow",
                                        "signal_desk": "shadow"}, {"opening_drive_mode": "shadow"})
    body = api_mod._switches_payload(state, NOW)
    assert _mode(body, "opening_drive_mode")["state"] == "act", "a live `paper` tier is `act`"
    assert _mode(body, "macd_rsi_mode")["state"] == "shadow"


def test_a_live_tier_that_agrees_with_the_boot_copy_said_a_difference(tmp_path):
    state = _with_live_tiers(tmp_path, {"long_term": "paper", "opening_drive": "shadow", "macd_rsi": "shadow",
                                        "signal_desk": "shadow"})
    row = _mode(api_mod._switches_payload(state, NOW), "long_term_mode")
    assert row["state"] == "act" and row["note"] == "", row


def test_a_live_tier_that_is_not_a_tier_was_drawn_as_a_mode(tmp_path):
    state = _with_live_tiers(tmp_path, {"long_term": "pause", "opening_drive": "shadow", "macd_rsi": "shadow",
                                        "signal_desk": "shadow"})
    row = _mode(api_mod._switches_payload(state, NOW), "long_term_mode")
    assert row["state"] == "UNREADABLE" and row["raw"] == "'pause'", row


def test_a_strategy_mode_with_no_live_tier_read_yet_said_default(tmp_path):
    state = _with_live_tiers(tmp_path, None, {"long_term_mode": "act"})
    row = _mode(api_mod._switches_payload(state, NOW), "long_term_mode")
    assert row["state"] == "act" and row["live"] is False and row["live_age_s"] is None, row
    assert "boot value" in row["source"] and "live tier has not been read yet" in row["source"], row["source"]
    assert row["source"] != "default"


def test_a_settings_row_that_disagreed_with_the_shown_word_was_labelled_default(tmp_path):
    """W1: with the boot word act and the settings table row shadow (a pause written while the bot runs, no live tier
    read yet), "default" is false."""
    cfg = {**load_config({}), "long_term_mode": "act"}
    rows = api_mod._switch_modes(cfg, set(), {"long_term_mode": "shadow"}, None)
    row = next(r for r in rows if r["name"] == "long_term_mode")
    assert row["state"] == "act" and row["source"] != "default", row
    assert "settings table row says shadow" in row["note"], row["note"]


def test_the_other_five_modes_did_not_read_the_live_tiers(tmp_path):
    state = _with_live_tiers(tmp_path, {"long_term": "shadow", "opening_drive": "shadow", "macd_rsi": "shadow",
                                        "signal_desk": "shadow"}, {"held_read_mode": "shadow"})
    body = api_mod._switches_payload(state, NOW)
    for key in ("held_read_mode", "held_watch_mode", "exit_trend_mode", "chart_gate_mode", "earnings_blackout_mode"):
        assert _mode(body, key)["live"] is False, key
    assert _mode(body, "held_read_mode")["state"] == "shadow"


def test_the_page_said_act_for_a_paused_long_term(tmp_path):
    state = _with_live_tiers(tmp_path, {"long_term": "shadow", "opening_drive": "shadow", "macd_rsi": "shadow",
                                        "signal_desk": "shadow"}, {"long_term_mode": "act"})
    html = _draw(tmp_path, api_mod._switches_payload(state, NOW))
    row = html[html.index("long_term_mode"):]
    row = row[:row.index("</tr>")]
    assert "shadow" in row and "live tier" in row and "read 40 s ago" in row, row
    assert ">act<" not in row.split("Legal values")[0], "the boot word was drawn as the value"


# ===================================================== W8: neutral class, and the loader's replacement
def test_off_and_shadow_were_drawn_as_on(tmp_path):
    html = _draw(tmp_path, _served(tmp_path, {"held_read_mode": "off", "macd_rsi_mode": "shadow"}))
    for key in ("held_read_mode", "macd_rsi_mode"):
        row = html[html.index(key):]
        row = row[:row.index("</tr>")]
        assert "sw-on" not in row, f"{key}: a mode word was drawn green"
    unreadable = _draw(tmp_path, _served(tmp_path, {"held_read_mode": 5}))
    row = unreadable[unreadable.index("held_read_mode"):]
    assert "sw-unknown" in row[:row.index("</tr>")]


def test_the_note_said_the_loader_hides_a_typo(tmp_path):
    """W8: `load_config` lower-cases a mode and replaces a word it does not know with a safe one, so a typo in a TBOT_
    line shows the replacement (source: environment) and "unreadable" appears only for a value the process holds that
    is not a legal word. The page says so."""
    html = _draw(tmp_path, _served(tmp_path))
    assert "replaces" in html and "typo" in html, html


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
