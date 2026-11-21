"""The Switches page was one flat table for every strategy (SEGREGATION step 4, 11 Nov 2026).

The operator asked that each strategy have its own table. ``GET /api/switches`` served every
switch as one flat list, and ``renderSwitches()`` drew one table. The opening drive's
switches, the MACD/RSI switches, the strategy space's switch, the long-term strategy's switch
and the signal desk's six switches sat among about fifty whole-bot switches.

This change is for DISPLAY ONLY. Each served row now carries ``group``. The group comes from
the name prefix (``opening_drive_``, ``macd_rsi_``, ``strategy_space_``, ``long_term_``,
``signal_desk_``). A row with no such prefix is ``shared``. The body also carries ``groups``:
the order, the title, the rule and the counts of each group. The page draws one table for
each group. No switch was added or removed. No value is read in a different way. The page
still changes nothing (CLAUDE.md section 7).

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest
from fastapi.testclient import TestClient

from tbot.config import DEFAULTS, load_config
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, script_source
from tests.test_no_control_exists_anywhere_on_the_page import FORBIDDEN_TAGS, violations
from tests.ui2b_support import switch_row, switches_payload

NOW = dt.datetime(2026, 11, 11, 23, 0, tzinfo=dt.UTC)

# The order the operator's request named them in, then the whole-bot group.
# strategy_space removed 12 Nov 2026 (0/36 sides ever cleared to trade; see
# docs/LAYER-CLEANUP-PLAN-2026-11-12.md) -- dropped from both maps below.
GROUP_ORDER = ["opening_drive", "macd_rsi", "long_term", "signal_desk",
               "shared"]
PREFIX = {"opening_drive": "opening_drive_", "macd_rsi": "macd_rsi_",
          "long_term": "long_term_",
          "signal_desk": "signal_desk_"}

# The shape of a row and of the body before this change. Grouping ADDS one key to each and
# changes no other.
ROW_KEYS_BEFORE = {"name", "env", "kind", "state", "source", "default", "what", "change_line",
                   "mirror_of", "detail"}
BODY_KEYS_BEFORE = {"available", "rows", "counts", "settings_copy_note", "cost_gate",
                    "computed_at", "note"}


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


def bools():
    return [k for k, v in DEFAULTS.items() if isinstance(v, bool)]


def expected_group(name: str) -> str:
    for gid, prefix in PREFIX.items():
        if name.startswith(prefix):
            return gid
    return "shared"


def drawn(payload, tmp_path):
    return run_page(f"""
      renderSwitches({js(payload)});
      __out={{html:__els['switches'].innerHTML, tag:__els['t-switches'].textContent,
              asof:__els['switches-asof'].textContent}};
    """, tmp_path=tmp_path)


def blocks(html: str) -> list[str]:
    """The drawn markup, one string for each group block, in the order drawn."""
    return html.split('<div class="swgroup">')[1:]


def data_rows(html: str) -> list[str]:
    """The ``title`` (the TBOT_ name) of every switch row drawn, in order."""
    return re.findall(r'<tr><td title="([^"]*)">', html)


# ------------------------------------------------------------ nothing dropped
def test_a_switch_was_dropped_when_the_switches_were_grouped(tmp_path):
    """Every row the endpoint serves is in exactly one group, and the groups together are
    every row: every boolean config key and every environment-only switch, once."""
    body = served(tmp_path)
    ids = [g["id"] for g in body["groups"]]
    assert ids == GROUP_ORDER, ids
    assert len(set(ids)) == len(ids), "a group is listed twice"
    names = [r["name"] for r in body["rows"]]
    for r in body["rows"]:
        assert r["group"] in ids, f"{r['name']} is in a group the body does not list: {r['group']}"
    grouped = [r["name"] for gid in ids for r in body["rows"] if r["group"] == gid]
    assert sorted(grouped) == sorted(names) and len(grouped) == len(names), \
        "the groups together are not every served row, once each"
    # Against the source of truth, not only against itself: nothing fell out of the rows.
    assert sorted(r["name"] for r in body["rows"] if r["kind"] == "config") == sorted(bools())
    assert {r["env"] for r in body["rows"] if r["kind"] == "environment"} \
        == {env for env, *_ in api_mod._ENV_SWITCHES}
    # The counts of each group are its own rows, and they add up to the panel's count.
    total = {"ON": 0, "OFF": 0, "UNKNOWN": 0}
    for g in body["groups"]:
        mine = [r for r in body["rows"] if r["group"] == g["id"]]
        assert g["counts"] == {s: sum(1 for r in mine if r["state"] == s)
                               for s in ("ON", "OFF", "UNKNOWN")}, g["id"]
        for s in total:
            total[s] += g["counts"][s]
    assert total == body["counts"]
    # And the endpoint itself serves the same groups (the payload is what goes over the wire).
    over_the_wire = TestClient(create_app(DashboardState(
        config={**load_config({}), "data_dir": str(tmp_path)}))).get("/api/switches").json()
    assert [g["id"] for g in over_the_wire["groups"]] == GROUP_ORDER
    assert sorted(r["name"] for r in over_the_wire["rows"]) == sorted(names)


def test_a_strategy_switch_was_filed_under_the_wrong_strategy(tmp_path, monkeypatch):
    """The group comes from the name prefix, for every row; anything else is shared."""
    body = served(tmp_path)
    for r in body["rows"]:
        assert r["group"] == expected_group(r["name"]), (r["name"], r["group"])
    by_name = {r["name"]: r["group"] for r in body["rows"]}
    assert by_name["opening_drive_enabled"] == "opening_drive"
    assert by_name["macd_rsi_watch_enabled"] == "macd_rsi"
    assert by_name["long_term_enabled"] == "long_term"
    assert by_name["signal_desk_negative_gamma_enabled"] == "signal_desk"
    assert by_name["dry_run"] == "shared"
    assert by_name["allow_webull"] == "shared", "an environment-only switch left the shared group"
    assert by_name["exit_arms_enabled"] == "shared"
    # Every strategy has its own master switch, so no strategy table is empty today.
    for gid in GROUP_ORDER:
        assert any(r["group"] == gid for r in body["rows"]), f"{gid} has no switch"
    # Generated, not typed: a new key goes to its strategy the moment it exists.
    monkeypatch.setitem(DEFAULTS, "long_term_brand_new_enabled", True)
    monkeypatch.setitem(DEFAULTS, "brand_new_enabled", False)
    new = served(tmp_path, {"long_term_brand_new_enabled": True, "brand_new_enabled": False})
    groups = {r["name"]: r["group"] for r in new["rows"]}
    assert groups["long_term_brand_new_enabled"] == "long_term"
    assert groups["brand_new_enabled"] == "shared"


def test_grouping_changed_what_a_switch_row_says(tmp_path):
    """Display only: each row gains ``group`` and nothing else; the body gains ``groups`` and
    nothing else; the row order (the environment-only switches first) is unchanged."""
    body = served(tmp_path)
    # P-14 (RULES-13, 21 Nov 2026): the body also gains `modes`, the nine string modes (their own table, drawn
    # into #switch-modes); the boolean rows and groups below are unchanged.
    assert set(body) == BODY_KEYS_BEFORE | {"groups", "modes"}, set(body) ^ (BODY_KEYS_BEFORE | {"groups", "modes"})
    for r in body["rows"]:
        assert set(r) == ROW_KEYS_BEFORE | {"group"}, r["name"]
    n_env = len(api_mod._ENV_SWITCHES)
    assert [r["kind"] for r in body["rows"][:n_env]] == ["environment"] * n_env
    for g in body["groups"]:
        assert set(g) == {"id", "title", "rule", "counts"}, g
        assert g["title"] and g["rule"], g
    for gid, prefix in PREFIX.items():
        rule = next(g["rule"] for g in body["groups"] if g["id"] == gid)
        assert prefix in rule, f"the {gid} table does not say which names it holds: {rule!r}"


# ------------------------------------------------------------ drawn
def test_the_page_drew_every_strategy_into_one_flat_table(tmp_path):
    """One table for each group, in the served order, under the group's own title, and every
    switch drawn once, in the table of its own group."""
    body = served(tmp_path)
    out = drawn(body, tmp_path)
    html = out["html"]
    parts = blocks(html)
    assert len(parts) == len(body["groups"]) == 5, f"{len(parts)} group blocks drawn"
    assert html.count("<table") == len(body["groups"]), "not one table for each group"
    drawn_all = data_rows(html)
    assert sorted(drawn_all) == sorted(r["env"] for r in body["rows"]), \
        "a served switch was not drawn, or was drawn twice"
    for part, g in zip(parts, body["groups"], strict=True):
        assert g["title"] in part, f"the {g['id']} table has no title"
        assert part.count("<table") == 1
        mine = [r["env"] for r in body["rows"] if r["group"] == g["id"]]
        assert data_rows(part) == mine, f"the {g['id']} table holds the wrong switches"
        c = g["counts"]
        assert f"{c['ON']} on · {c['OFF']} off · {c['UNKNOWN']} unknown" in part
    # The panel's own total and caption are unchanged by the split.
    c = body["counts"]
    assert out["tag"] == f"{c['ON']} on · {c['OFF']} off · {c['UNKNOWN']} unknown"
    # The environment-only switches still lead their table.
    shared = parts[GROUP_ORDER.index("shared")]
    n_env = len(api_mod._ENV_SWITCHES)
    assert data_rows(shared)[:n_env] == [env for env, *_ in api_mod._ENV_SWITCHES]


def test_a_switch_whose_group_the_page_did_not_know_vanished(tmp_path):
    """A row whose group the body does not list is still drawn, in a table of its own, and a
    body with no ``groups`` at all (an older server) draws every row in one table. A group
    with no rows says so in words; it is never a blank box."""
    rows = [switch_row("opening_drive_enabled", group="opening_drive"),
            switch_row("dry_run", group="shared"),
            switch_row("mystery_enabled", "OFF", group="not_a_group")]
    groups = [{"id": "opening_drive", "title": "Opening drive", "rule": "r1",
               "counts": {"ON": 1, "OFF": 0, "UNKNOWN": 0}},
              {"id": "long_term", "title": "Long-term", "rule": "r2",
               "counts": {"ON": 0, "OFF": 0, "UNKNOWN": 0}},
              {"id": "shared", "title": "Shared", "rule": "r3",
               "counts": {"ON": 1, "OFF": 0, "UNKNOWN": 0}}]
    html = drawn(switches_payload(rows, groups=groups), tmp_path)["html"]
    assert sorted(data_rows(html)) == sorted(r["env"] for r in rows), html[:600]
    parts = blocks(html)
    assert len(parts) == 4, "the unknown group's row has no table of its own"
    assert "TBOT_MYSTERY_ENABLED" in parts[-1]
    assert "no switch" in parts[1].lower(), "an empty group was drawn as a blank box"
    # An older server: no groups. Every row, one table.
    old = switches_payload()
    html_old = drawn(old, tmp_path)["html"]
    assert html_old.count("<table") == 1
    assert sorted(data_rows(html_old)) == sorted(r["env"] for r in old["rows"])


def test_every_group_leaf_the_endpoint_serves_has_a_reader_in_the_page(tmp_path):
    body = served(tmp_path)
    fn = re.search(r"function renderSwitches\(.*?\n\}\n", script_source(), re.S).group(0)
    assert re.search(r"\bd\.groups\b", fn) and re.search(r"\br\.group\b", fn)
    unread = [k for k in body["groups"][0] if not re.search(rf"\bg\.{k}\b", fn)]
    assert not unread, f"served for every group and never read: {unread}"


# ------------------------------------------------------------ still read-only
def test_the_grouped_switches_page_gained_a_control(tmp_path):
    """The split adds headings and tables and nothing that can act: the page-wide lock still
    passes, the drawn markup carries no control, and the endpoint answers GET only."""
    assert violations(INDEX.read_text(encoding="utf-8")) == []
    html = drawn(served(tmp_path), tmp_path)["html"].lower()
    for tag in (*FORBIDDEN_TAGS, "<a ", "contenteditable"):
        assert tag not in html, f"{tag} drawn in the switches tables"
    assert not re.search(r"<[a-z][^<>]*\son[a-z]+\s*=", html), "an event handler was drawn"
    app = create_app(DashboardState(config=load_config({})))
    methods = set()
    for route in app.routes:
        if getattr(route, "path", None) == "/api/switches":
            methods |= set(getattr(route, "methods", set()) or set())
    assert methods and methods <= {"GET", "HEAD"}, methods
