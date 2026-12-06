"""MACD-RSI (18 Oct 2026): the read-only window onto the operator's reversal rule, on PAPER money.

``GET /api/macd_rsi`` serves the strategy's last published state and today's per-bar rows
(``macd_rsi_bar``) for the EASTERN market date; the "MACD/RSI (paper)" block on the Home tab draws
it. A decision to run the operator's rule on paper, not a measured edge. These tests hold the
reader side: the right day near UTC midnight, a stale state that says it is stale, a missing table
that is not an empty day, a page that actually fetches and paints it, and a surface that cannot act.

Every test is named after the mistake it prevents and was proved red by reinstating that mistake.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import json
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import tbot
from tbot.compute.timeto import market_date
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.shadow_learning.storage import macd_rsi as store
from tbot.storage import db
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, fetched_paths, script_code
from tests.test_no_control_exists_anywhere_on_the_page import violations
from tests.ui7_support import status

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
FRIDAY = dt.date(2026, 10, 23)
"""The first day an order is possible: R17 refuses every order Mon 19 to Thu 22 Oct 2026."""
CYCLE = 60.0


def at(day: dt.date, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET)


def test_the_code_under_test_is_this_checkout():
    """A worktree's pytest must import its own ``src`` (the venv is an install of the main one)."""
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


# ---------------------------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------------------------
def published(as_of: dt.datetime | str | None, **over) -> dict:
    """The dict ``Application._record_macd_rsi`` publishes each cycle (the lead's shape)."""
    bar = at(FRIDAY, 10, 55)
    state = {
        "as_of": as_of.isoformat() if isinstance(as_of, dt.datetime) else as_of,
        "enabled": True, "switch_why": None, "bars_mode": "on",
        "params": {"rsi_low": 30.0, "rsi_high": 70.0, "rsi_exit": 50.0, "adx_flat": 20.0,
                   "window": "09:35-15:00", "max_fires": 10, "cooloff_min": 15.0,
                   "indicator_exit": True, "take_profit_dollars": 30.0},
        "last": {"bar_ts": bar.isoformat(), "closes_at": (bar + dt.timedelta(minutes=5)).isoformat(),
                 "status": "signal", "side": "call",
                 "reason": "RSI 27.4 <= 30 and the MACD histogram turned up", "rsi": 27.4,
                 "macd": -0.512, "signal": -0.601, "hist": -0.089, "hist_prev": -0.12,
                 "adx": 24.1, "close": 345.12, "age_s": 12.0},
        "fires_today": 2, "fires_cap": 10, "open_position": None, "cooloff_until": None,
        "note": "",
    }
    state.update(over)
    return state


def migrated(tmp_path: Path, name: str = "tbot.sqlite3"):
    conn = db.connect(tmp_path / name)
    db.migrate(conn)
    return conn


def with_move_columns(conn) -> None:
    """The two record-only columns the strategy module's schema adds (``move_pct``, ``move_mult``).

    Added here only if this checkout's schema does not have them yet, so the round trip proves the
    endpoint passes ANY column of the row through."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(macd_rsi_bar)")}
    for col in ("move_pct", "move_mult"):
        if col not in have:
            conn.execute(f"ALTER TABLE macd_rsi_bar ADD COLUMN {col} REAL")


def record(conn, day: dt.date, hh: int, mm: int, status_: str = "no-signal", side=None,
           reason: str = "RSI 52.0 is between 30 and 70", **kw) -> dt.datetime:
    """One bar row; the bar OPENS at hh:mm Eastern and closes five minutes later."""
    bar = at(day, hh, mm)
    assert store.record_bar(
        conn, day=day, bar_ts=bar, closes_at=bar + dt.timedelta(minutes=5), status=status_,
        side=side, reason=reason, cycle_at=bar + dt.timedelta(minutes=5, seconds=3),
        rsi=kw.pop("rsi", 52.0), macd=-0.1, signal=-0.2, hist=kw.pop("hist", 0.05),
        hist_prev=0.04, adx=kw.pop("adx", 25.0), close=345.0, n_bars=240, holes=0, **kw)
    return bar


def state_for(conn=None, pub=None, *, cycles=()) -> DashboardState:
    state = DashboardState(config={"cycle_seconds": CYCLE}, conn=conn, macd_rsi=pub)
    state.cycles.extend(cycles)
    return state


# ---------------------------------------------------------------------------------------------
# the day
# ---------------------------------------------------------------------------------------------
def test_the_macd_rsi_endpoint_served_the_wrong_day_near_utc_midnight(tmp_path):
    """At 21:34 Eastern on Thursday the UTC date is already Friday. The rows of the market's day
    -- Thursday's -- are what the page must show, not Friday's (which are empty or, as here,
    another session's). CLAUDE.md section 1: the market's date is Eastern, never UTC."""
    thursday = dt.date(2026, 10, 22)
    conn = migrated(tmp_path)
    kept = record(conn, thursday, 15, 50)
    record(conn, FRIDAY, 9, 35)
    now = at(thursday, 21, 34)
    assert now.astimezone(dt.UTC).date() == FRIDAY, "premise: UTC is already tomorrow"
    body = api_mod._macd_rsi_payload(state_for(conn, published(at(thursday, 15, 59, 30))), now)
    assert body["day"] == "2026-10-22", body["day"]
    assert [r["day"] for r in body["rows"]] == ["2026-10-22"]
    assert dt.datetime.fromisoformat(body["rows"][0]["bar_ts"]) == kept
    assert body["rows"][0]["bar_ts"].endswith("-04:00"), "stamps are served in Eastern"
    assert body["market_closed"] is True
    # the endpoint takes the same day from the same function, whatever the host clock says
    before = market_date(dt.datetime.now(dt.UTC))
    served = TestClient(create_app(state_for(conn, None))).get("/api/macd_rsi").json()
    assert served["day"] in {before.isoformat(),
                             market_date(dt.datetime.now(dt.UTC)).isoformat()}


# ---------------------------------------------------------------------------------------------
# stale is always visibly stale
# ---------------------------------------------------------------------------------------------
NOW = at(FRIDAY, 11, 0, 0)


@pytest.mark.parametrize("label, as_of, why_has, cycles", [
    ("older than three cycles", at(FRIDAY, 10, 55), "cycles", ()),
    ("from the open", at(FRIDAY, 9, 40), "cycles", ()),
    ("from the last session", at(dt.date(2026, 10, 22), 15, 59, 30), "earlier session", ()),
    ("while the view moved on", NOW - dt.timedelta(seconds=100), "proposer was not reached",
     (CycleResult(at=NOW, level=Level.L4_FULL, market_open=True),)),
    ("with no time zone", "2026-10-23T10:59:40", "timezone", ()),
    ("with a time nobody can read", "soon", "timezone", ()),
    ("with no time at all", None, "timezone", ()),
])
def test_a_stale_macd_rsi_state_looked_fresh(label, as_of, why_has, cycles):
    """The state is rewritten once a cycle; a loop that stopped (or a publisher that was not
    reached) leaves the last reading standing, and a page that draws it as current is the
    dashboard "that looks fine while the feed is dead". In a session it is stale with the reason;
    an age that cannot be read is unknown, never fresh."""
    body = api_mod._macd_rsi_payload(state_for(None, published(as_of), cycles=cycles), NOW)
    assert body["available"] is True and body["market_closed"] is False
    assert body["stale"] is True, label
    assert why_has in (body["stale_why"] or ""), (label, body["stale_why"])


def test_a_fresh_macd_rsi_state_was_called_stale():
    """The counter-case: thirty seconds old in a session, and a closed market, are not stale."""
    fresh = api_mod._macd_rsi_payload(
        state_for(None, published(NOW - dt.timedelta(seconds=30))), NOW)
    assert fresh["stale"] is False and fresh["stale_why"] is None and fresh["age_s"] == 30.0
    closed = at(dt.date(2026, 10, 24), 12, 0)                        # a Saturday
    shut = api_mod._macd_rsi_payload(state_for(None, published(at(FRIDAY, 15, 59, 30))), closed)
    assert shut["market_closed"] is True and shut["stale"] is False and shut["stale_why"] is None
    assert shut["age_s"] is not None, "the age is still served"


def test_the_macd_rsi_endpoint_said_available_before_any_cycle_published():
    """No state is not an empty state: the endpoint says so in words, and the rows still come."""
    body = api_mod._macd_rsi_payload(state_for(None, None), NOW)
    assert body["available"] is False and body["state"] is None
    assert "no cycle has published" in body["why"].lower()
    assert body["stale"] is False and body["age_s"] is None
    odd = api_mod._macd_rsi_payload(state_for(None, ["not", "a", "table"]), NOW)
    assert odd["available"] is False and "not a table" in odd["why"]


# ---------------------------------------------------------------------------------------------
# it never raises, and an unreadable record is not an empty one
# ---------------------------------------------------------------------------------------------
def test_the_macd_rsi_endpoint_raised_when_the_table_was_missing(tmp_path):
    """``read_day`` returns an empty list for a missing table, which on a page is "no signal
    today". The endpoint counts first, by a statement that raises, so a ledger with no table (or
    no ledger at all) is said to be unreadable and is never an empty day."""
    bare = tmp_path / "bare.sqlite3"
    plain = sqlite3.connect(bare, check_same_thread=False)
    plain.execute("CREATE TABLE unrelated (x INTEGER)")
    plain.commit()
    client = TestClient(create_app(state_for(plain, published(NOW))), raise_server_exceptions=False)
    resp = client.get("/api/macd_rsi")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["rows"] == []
    assert body["rows_error"] and "macd_rsi_bar" in body["rows_error"], body["rows_error"]
    assert body["available"] is True, "the state is served even when the rows are not"
    # no ledger attached at all
    none = TestClient(create_app(state_for(None, published(NOW)))).get("/api/macd_rsi").json()
    assert none["rows"] == [] and "no ledger" in none["rows_error"]


def test_a_nan_in_the_published_macd_rsi_state_reached_the_wire():
    """One non-finite indicator in the state must be an unknown (``None``) in the body, never a NaN
    on the wire. The body is built to be strict JSON (``allow_nan=False``) for ANY encoder: this
    FastAPI turns a NaN into null on its own, an older one answers 500, and the page must not
    depend on which."""
    nan, inf = float("nan"), float("inf")
    pub = published(NOW - dt.timedelta(seconds=10))
    pub["last"] = {**pub["last"], "rsi": nan, "hist": inf, "adx": -inf}
    pub["params"] = {**pub["params"], "adx_flat": nan}
    built = api_mod._macd_rsi_payload(state_for(None, pub), NOW)
    json.dumps(built, allow_nan=False)                  # raises on any NaN or infinity left in
    assert built["state"]["last"]["rsi"] is None and built["state"]["last"]["hist"] is None
    assert built["state"]["last"]["adx"] is None and built["state"]["params"]["adx_flat"] is None
    assert built["state"]["last"]["macd"] == -0.512, "a real number is left alone"
    client = TestClient(create_app(state_for(None, pub)), raise_server_exceptions=False)
    resp = client.get("/api/macd_rsi")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"]["last"]["rsi"] is None


def test_the_macd_rsi_endpoint_raised_when_the_payload_builder_did(monkeypatch):
    """A panel never raises: a failure building the body is a 200 that says the reading is not
    current, never a 500."""
    def boom(*_a, **_k):
        raise RuntimeError("the builder broke")

    monkeypatch.setattr(api_mod, "_macd_rsi_payload", boom)
    client = TestClient(create_app(state_for(None, published(NOW))), raise_server_exceptions=False)
    resp = client.get("/api/macd_rsi")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is False and body["stale"] is True and body["rows"] == []
    assert "RuntimeError" in body["why"] and "RuntimeError" in body["rows_error"]


# ---------------------------------------------------------------------------------------------
# a real ledger, round trip
# ---------------------------------------------------------------------------------------------
def build_a_day(conn) -> dict:
    """Four bars of Friday 23 Oct: a quiet one, a flat-ignored one, a signal the risk rules
    refused (R17), and a signal that filled and was graded."""
    with_move_columns(conn)
    record(conn, FRIDAY, 9, 35)
    record(conn, FRIDAY, 9, 40, "flat-ignored", "call", "ADX 12.0 is under 20", rsi=27.0, adx=12.0)
    refused = record(conn, FRIDAY, 9, 45, "signal", "call", "RSI 27.0 <= 30 ...", rsi=27.0)
    assert store.set_outcome(conn, day=FRIDAY, bar_ts=refused, outcome="refused-by-R17",
                             detail="R17: earnings blackout", occ_symbol="TSLA261030C00345000",
                             limit_price=3.1, quantity=1, entry_ask=3.12)
    filled = record(conn, FRIDAY, 10, 5, "signal", "put", "RSI 72.0 >= 70 ...", rsi=72.0)
    assert store.set_outcome(conn, day=FRIDAY, bar_ts=filled, outcome="filled",
                             occ_symbol="TSLA261030P00345000", limit_price=3.2, quantity=1)
    key = filled.astimezone(dt.UTC).isoformat()
    assert store.set_underlying_grade(conn, day=FRIDAY.isoformat(), bar_ts=key, horizon_min=30,
                                      grade="done", fill_px=345.0, exit_px=344.0, ret_bp=-29.0)
    assert store.set_contract_grade(conn, day=FRIDAY.isoformat(), bar_ts=key, horizon_min=30,
                                    bid=3.4, at=at(FRIDAY, 10, 40))
    conn.execute("UPDATE macd_rsi_bar SET move_pct=?, move_mult=? WHERE bar_ts=?",
                 (-0.42, -2.6, key))
    conn.commit()
    return {"refused": refused, "filled": filled}


def test_the_macd_rsi_rows_round_trip_through_a_real_ledger(tmp_path):
    """Written by ``shadow_learning.storage.macd_rsi`` on one connection, read by the endpoint on the private
    read-only one: every row of the day, in order, in Eastern, an outcome like ``refused-by-R17``
    verbatim, the grades, and the two record-only move columns passed through untouched."""
    conn = migrated(tmp_path)
    bars = build_a_day(conn)
    state = state_for(conn, published(NOW))
    body = TestClient(create_app(state)).get("/api/macd_rsi").json()
    served_day = body["day"]
    assert served_day in {market_date(dt.datetime.now(dt.UTC)).isoformat(), "2026-10-23"}
    body = api_mod._macd_rsi_payload(state, NOW)
    assert body["day"] == "2026-10-23" and body["rows_error"] is None
    rows = body["rows"]
    assert [dt.datetime.fromisoformat(r["bar_ts"]).strftime("%H:%M") for r in rows] == [
        "09:35", "09:40", "09:45", "10:05"]
    assert [r["status"] for r in rows] == ["no-signal", "flat-ignored", "signal", "signal"]
    refused = rows[2]
    assert refused["outcome"] == "refused-by-R17" and refused["outcome_detail"].startswith("R17")
    assert dt.datetime.fromisoformat(refused["bar_ts"]) == bars["refused"]
    filled = rows[3]
    assert filled["outcome"] == "filled" and filled["side"] == "put"
    assert filled["grade_30m"] == "done" and filled["ret_30m_bp"] == -29.0
    assert filled["bid_30m"] == 3.4 and filled["grade_60m"] is None and filled["bid_60m"] is None
    assert filled["move_pct"] == -0.42 and filled["move_mult"] == -2.6
    assert rows[0]["move_pct"] is None and rows[0]["move_mult"] is None, "unknown is NULL, not 0"
    json.dumps(body, allow_nan=False)


def test_a_locked_read_dropped_the_days_rows_and_the_day_looked_empty(tmp_path, monkeypatch):
    """``read_day`` answers a locked database with an empty list, like a missing table. The count
    asked first says rows exist, so the page is told that rows were recorded and could not be
    read: it is never drawn as a day with no bars."""
    conn = migrated(tmp_path)
    record(conn, FRIDAY, 9, 35)
    record(conn, FRIDAY, 9, 40)
    monkeypatch.setattr(store, "read_day", lambda _conn, _day: [])
    body = api_mod._macd_rsi_payload(state_for(conn, published(NOW)), NOW)
    assert body["rows"] == []
    assert body["rows_error"] and "holds 2 bar rows" in body["rows_error"]
    assert "could read only 0" in body["rows_error"]


def test_the_macd_rsi_endpoint_could_write(tmp_path):
    """The dashboard is read-only (CLAUDE.md section 7). GET is the only verb; the handler never
    writes (its private connection is opened read-only, the ledger is byte-identical after a
    request, and the functions that serve it name no write statement)."""
    conn = migrated(tmp_path)
    build_a_day(conn)
    app = create_app(state_for(conn, published(NOW)))
    routes = [r for r in app.routes if getattr(r, "path", "") == "/api/macd_rsi"]
    assert len(routes) == 1 and set(routes[0].methods) - {"HEAD"} == {"GET"}
    client = TestClient(app)
    for verb in (client.post, client.put, client.delete, client.patch):
        assert verb("/api/macd_rsi").status_code in (404, 405), verb
    before = conn.execute("SELECT COUNT(*), MAX(updated_at) FROM macd_rsi_bar").fetchone()
    assert client.get("/api/macd_rsi").status_code == 200
    assert tuple(conn.execute("SELECT COUNT(*), MAX(updated_at) FROM macd_rsi_bar").fetchone()) \
        == tuple(before)
    # the private connection the rows were read on cannot write
    probe = DashboardState(config={}, conn=conn)
    ok, _ = api_mod._ro_read(probe, lambda ro: ro.execute("SELECT 1").fetchone())
    assert ok and probe._ro_conn is not None
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        probe._ro_conn.execute("DELETE FROM macd_rsi_bar")
    # nothing the endpoint runs names a statement that writes
    for fn in (api_mod._macd_rsi_payload, api_mod._macd_rsi_rows, api_mod._json_safe):
        code = [n.value for n in ast.walk(ast.parse(inspect.getsource(fn)))
                if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        sql = [c for c in code if re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE)\b",
                                           c, re.I)]
        assert all(c.lstrip().upper().startswith("SELECT") for c in sql), (fn.__name__, sql)
    # and the page has no control anywhere (the page-wide lock, run on the page as it is now)
    assert violations(INDEX.read_text(encoding="utf-8")) == []


# ---------------------------------------------------------------------------------------------
# the page
# ---------------------------------------------------------------------------------------------
def served_body(tmp_path, *, pub=None, as_of=None, now=None) -> dict:
    conn = migrated(tmp_path)
    build_a_day(conn)
    pub = pub if pub is not None else published(as_of if as_of is not None else NOW)
    return api_mod._macd_rsi_payload(state_for(conn, pub), now or NOW)


def drawn(tmp_path, body: dict | None) -> dict:
    return run_page(f"""
__responses={{'/api/status': {js(status())}, '/api/macd_rsi': {js(body)}}};
await refresh();
__out={{block: __els['macdrsi'].innerHTML, rows: __els['macdrsi-rows'].innerHTML,
        asof: __els['macdrsi-asof'].textContent, cls: __els['macdrsi-asof'].className,
        tag: __els['t-macdrsi'].textContent, note: __els['macdrsi-note'].textContent}};
""", tmp_path=tmp_path)


def test_the_macd_rsi_panel_had_no_reader_in_the_page(tmp_path):
    """Served, tested and drawn by nothing is this repository's signature defect. The page fetches
    ``/api/macd_rsi`` inside ``refresh()``, hands it to ``paint`` and paints it through the draw
    helper (so a throwing renderer says "this panel failed to draw"), and the browser check lists
    every id it paints."""
    code = script_code()
    assert "/api/shadow_learning/macd_rsi" in fetched_paths()
    refresh = code.split("async function refresh(")[1].split("function paint(")[0]
    assert 'get("/api/shadow_learning/macd_rsi")' in refresh and "D.mr=mr" in refresh
    paint = code.split("function paint(")[1]
    # Layout C (26 Nov 2026): `dr("paper", id, ...)` is `draw(id, ...)`; there is no tab to name.
    assert 'draw("macdrsi",()=>renderMacdRsi(D.mr))' in paint
    assert 'draw("macdrsi-rows",()=>renderMacdRsiRows(D.mr),"row")' in paint
    html = INDEX.read_text(encoding="utf-8")
    section = re.search(r'<section class="s12" id="macdrsi-sec">.*?</section>', html, re.S)
    assert section, "the panel's section is not on the page"
    for ident in ("macdrsi", "macdrsi-asof", "t-macdrsi", "macdrsi-rows", "macdrsi-note"):
        assert f'id="{ident}"' in section.group(0), ident
    # UI-N11 (20 Nov 2026): the static line no longer says the rule trades on paper money (macd_rsi is
    # a shadow strategy at the shipped `macd_rsi_mode`). It says an operator decision, not an edge, and
    # that the dynamic line (set from `strategy_mode`) names the mode; the act-mode sentence is drawn
    # by `renderMacdRsi` (tests/test_p21_page_macd_dead_feed.py).
    assert "An operator decision, not a measured edge." in section.group(0)
    assert "paper money" not in section.group(0)
    from tests.test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it import (
        verify_ui_rows,
    )
    rows = verify_ui_rows()
    for ident in ("macdrsi", "macdrsi-asof", "t-macdrsi", "macdrsi-rows", "macdrsi-note"):
        assert ident in rows and rows[ident][1] is False, ident
    # and it draws: end to end, from a real ledger through the endpoint's own builder
    out = drawn(tmp_path, served_body(tmp_path))
    assert "ON" in out["block"] and "09:35-15:00" in out["block"]
    assert "RSI 27.4" in out["block"]
    assert out["asof"].startswith("As of 11:00:00 ET") and out["cls"] == "cap"
    assert "switch ON" in out["tag"] and "bars on" in out["tag"]


def test_a_signal_the_risk_rules_refused_was_drawn_like_any_other_row(tmp_path):
    """``signal`` and ``flat-ignored`` rows stand out; an outcome like ``refused-by-R17`` is shown
    verbatim with its detail; the two record-only move columns and the grades are drawn; an unknown
    is a dash (never a zero); newest first."""
    out = drawn(tmp_path, served_body(tmp_path))
    rows = out["rows"]
    trs = re.findall(r"<tr class=\"([^\"]*)\" title=\"([^\"]*)\">(.*?)</tr>", rows, re.S)
    assert len(trs) == 4
    assert [t[0] for t in trs] == ["mr-signal", "mr-signal", "mr-flat", ""]       # newest first
    assert re.search(r"<td>10:05</td><td>signal</td><td>PUT</td>", trs[0][2])
    assert "refused-by-R17 — R17: earnings blackout" in trs[1][2]
    assert "filled" in trs[0][2]
    assert "flat-ignored" in trs[2][2] and "<td>CALL</td>" in trs[2][2]
    assert "-0.42%" in trs[0][2] and "-2.6x" in trs[0][2], "move % and x20 median are drawn"
    assert "-29.0 bp" in trs[0][2] and "$3.40" in trs[0][2]
    assert "pending" in trs[0][2], "the 60 minute grade has not run yet"
    quiet = trs[3][2]
    assert "<td>—</td>" in quiet and "0.00%" not in quiet, "NULL is a dash, never a zero"
    assert "pending" not in quiet, "a bar with no signal is never graded"
    # the reason is the row's tooltip
    assert "RSI 72.0 &gt;= 70" in trs[0][1]


def test_the_macd_rsi_panel_drew_server_text_as_markup(tmp_path):
    """The outcome, its detail, the reason and the switch's own explanation are server-authored
    text: they reach the page through the escaping helper, never as markup."""
    conn = migrated(tmp_path)
    bar = record(conn, FRIDAY, 9, 45, "signal", "call", "<img src=x onerror=1> reason")
    store.set_outcome(conn, day=FRIDAY, bar_ts=bar, outcome="blocked:<b>cap</b>",
                      detail="<script>alert(1)</script>")
    pub = published(NOW, switch_why="<i>pinned off</i>", note="<u>note</u>", enabled=False)
    body = api_mod._macd_rsi_payload(state_for(conn, pub), NOW)
    out = drawn(tmp_path, body)
    both = out["rows"] + out["block"]
    for raw in ("<script>", "<img", "<b>cap", "<i>pinned", "<u>note"):
        assert raw not in both, raw
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out["rows"]
    assert "OFF. &lt;i&gt;pinned off&lt;/i&gt;" in out["block"]


def test_an_unknown_macd_rsi_indicator_was_drawn_as_a_number(tmp_path):
    """An indicator the rule could not compute is NULL in the state. The block draws a dash for it,
    never ``+0``, ``0.0`` or ``$0.00``: unknown is not zero."""
    pub = published(NOW)
    pub["last"] = {**pub["last"], "rsi": None, "macd": None, "signal": None, "hist": None,
                   "hist_prev": None, "adx": None, "close": None, "age_s": None}
    out = drawn(tmp_path, api_mod._macd_rsi_payload(state_for(None, pub), NOW))
    block = out["block"]
    assert ("RSI — · MACD — · signal line — · histogram — (prev —) · ADX — · close —") in block
    for zero in ("+0", "0.0", "$0.00", "RSI 0"):
        assert zero not in block, zero


def test_a_stale_macd_rsi_panel_was_drawn_as_current(tmp_path):
    """A state the server calls stale is drawn STALE where it is read, with the reason; a closed
    market is said to be closed; a fresh one carries its age. The marker is the caption's colour
    class AND its words, and the tag says it too."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "c").mkdir()
    stale = drawn(tmp_path / "a", served_body(tmp_path / "a", as_of=at(FRIDAY, 10, 50)))
    assert stale["cls"] == "cap dead"
    assert stale["asof"].startswith("STALE. As of 10:50:00 ET")
    assert "Nothing below is current" in stale["asof"] and "cycles" in stale["asof"]
    assert stale["tag"].startswith("STALE · ")
    closed_now = at(dt.date(2026, 10, 24), 12, 0)
    closed = drawn(tmp_path / "b", served_body(tmp_path / "b", as_of=at(FRIDAY, 15, 59, 30),
                                               now=closed_now))
    assert closed["cls"] == "cap" and "market is closed" in closed["asof"]
    assert "STALE" not in closed["asof"] + closed["tag"]
    fresh = drawn(tmp_path / "c", served_body(tmp_path / "c",
                                              as_of=NOW - dt.timedelta(seconds=45)))
    assert fresh["cls"] == "cap" and "(45 s ago)" in fresh["asof"]
    assert "STALE" not in fresh["asof"] + fresh["tag"]


def test_the_macd_rsi_panel_said_nothing_when_it_could_not_say_anything(tmp_path):
    """Every path draws words: the endpoint did not answer, no cycle has published yet, a bar the
    rule could not read, bars that are not on, the strategy pinned off, a ledger that could not be
    read. None of them is a blank block and none of them is a quiet "no signal"."""
    nothing = drawn(tmp_path, None)
    assert "did not answer" in nothing["block"] and "did not answer" in nothing["rows"]
    assert nothing["cls"] == "cap dead" and nothing["tag"] == "no reading"
    (tmp_path / "d").mkdir()
    unpublished = drawn(tmp_path / "d", api_mod._macd_rsi_payload(state_for(None, None), NOW))
    assert "no cycle has published" in unpublished["block"].lower()
    assert unpublished["tag"] == "no reading yet" and unpublished["cls"] == "cap warn"
    assert "no ledger" in unpublished["rows"] and "not a day with no bars" in unpublished["rows"]
    (tmp_path / "e").mkdir()
    shadow = published(NOW, bars_mode="shadow", enabled=False, switch_why="pinned off on a prod profile")
    shadow["last"] = {**shadow["last"], "status": "stale", "side": None,
                      "reason": "the newest closed bar closed 11 minutes ago"}
    out = drawn(tmp_path / "e", api_mod._macd_rsi_payload(state_for(None, shadow), NOW))
    block = out["block"]
    assert "OFF. pinned off on a prod profile" in block
    assert "shadow. The rule cannot read bars" in block
    assert "closed 11 minutes ago" in block and '<dd class="warn">stale' in block
    assert "No closed five-minute bar" not in out["rows"], "the ledger error is not an empty day"


def test_a_throwing_macd_rsi_renderer_blanked_the_page(tmp_path):
    """The panel is drawn through the page's own draw helper: a renderer that throws says "this
    panel failed to draw" in the panel (and in the table, which is its own draw), and the rest of
    the page -- here the header's liveness chip -- is still drawn."""
    body = served_body(tmp_path)
    out = run_page(f"""
mrHM=()=>{{ throw new TypeError("boom"); }};
__responses={{'/api/status': {js(status())}, '/api/macd_rsi': {js(body)}}};
await refresh();
__out={{block: __els['macdrsi'].innerHTML, rows: __els['macdrsi-rows'].innerHTML,
        live: __els['c-live'].textContent}};
""", tmp_path=tmp_path)
    assert "this panel failed to draw: TypeError" in out["block"]
    assert "this panel failed to draw: TypeError" in out["rows"]
    assert out["live"].startswith("running"), "the rest of the page was not drawn"       # layout C, step 7: "running · ...", was "live"


def test_the_macd_rsi_panel_hid_the_window_the_state_published(tmp_path):
    """The window, the rule's numbers and the fires used come from the published state, never from
    a literal in the page: a different window is drawn as published (the page names no clock time
    of its own for the rule)."""
    pub = published(NOW)
    pub["params"] = {**pub["params"], "window": "10:00-14:00", "rsi_low": 25.0, "rsi_high": 75.0}
    pub["fires_today"], pub["fires_cap"] = 10, 10
    out = drawn(tmp_path, api_mod._macd_rsi_payload(state_for(None, pub), NOW))
    block = out["block"]
    assert "10:00-14:00" in block and "at or below 25" in block and "at or above 75" in block
    assert "10 of 10" in block and '<dd class="warn">10 of 10' in block, "the cap is reached"
    assert "$30 a contract" in block
    script = script_code()
    renderer = script.split("function renderMacdRsi(")[1].split("\nfunction ")[0]
    assert "09:35" not in renderer and "09:50" not in renderer and "15:00" not in renderer


# ---------------------------------------------------------------------------------------------
# the writer
# ---------------------------------------------------------------------------------------------
def _writes(source: str, function: str, attr: str) -> bool:
    """Whether ``function`` (a def anywhere in ``source``) assigns ``<anything>.<attr> = ...``."""
    for fn in ast.walk(ast.parse(source)):
        if isinstance(fn, ast.FunctionDef) and fn.name == function:
            for node in ast.walk(fn):
                targets = (node.targets if isinstance(node, ast.Assign)
                           else [node.target] if isinstance(node, ast.AnnAssign | ast.AugAssign)
                           else [])
                if any(isinstance(t, ast.Attribute) and t.attr == attr for t in targets):
                    return True
    return False


def test_the_writer_scan_counted_an_assignment_outside_the_writer():
    """The guard below is this scan; this holds the scan. An assignment in the writer counts, one in
    some other function does not, and a writer that assigns nothing does not."""
    good = "class A:\n    def _record_macd_rsi(self):\n        self.dashboard.macd_rsi = {}\n"
    elsewhere = ("class A:\n    def _record_macd_rsi(self):\n        pass\n"
                 "    def other(self):\n        self.dashboard.macd_rsi = {}\n")
    local = "class A:\n    def _record_macd_rsi(self):\n        macd_rsi = {}\n"
    assert _writes(good, "_record_macd_rsi", "macd_rsi") is True
    assert _writes(elsewhere, "_record_macd_rsi", "macd_rsi") is False
    assert _writes(local, "_record_macd_rsi", "macd_rsi") is False


def test_the_macd_rsi_state_was_declared_and_written_by_nothing():
    """``DashboardState.macd_rsi`` is read by ``/api/macd_rsi`` and the Home block; the field is
    declared (so the proposer-side reads in ``app.py`` are declared attributes) and the one writer
    is ``Application._record_macd_rsi``, which must assign ``self.dashboard.macd_rsi`` every cycle.
    A field with a reader and no writer answers "no cycle has published a reading yet" for the
    life of the process. (Expected red on the dashboard-and-config branch alone, until the
    strategy's own wiring in ``app.py`` is merged: that wiring is the writer.)"""
    assert "macd_rsi" in DashboardState.__dataclass_fields__
    assert DashboardState().macd_rsi is None, "absent, not an empty table that reads as a reading"
    assert _writes((SRC / "app.py").read_text(), "_record_macd_rsi", "macd_rsi"), (
        "no `_record_macd_rsi` in app.py assigns `.macd_rsi`: the endpoint has a reader and "
        "nothing writes what it reads")
