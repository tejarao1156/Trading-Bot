"""The exit arms were written by the engine and read by nobody (UI-2b, EA-4).

``Engine._exit_arms_step`` writes one ``exit_shadow`` row per (lot, arm) when an arm
fires (behind ``exit_arms_enabled``, OFF by default). This is the reader: ``GET
/api/exit_arms`` and a panel in the Learning tab. These tests run the REAL writers
into a real ledger file, the REAL endpoint over the private read-only connection and
the REAL page script in node, so a leaf the server adds and the page never draws, or
a number the page draws that the server never computed, fails the build.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import pathlib
import re
import sqlite3
import types

import pytest

from tbot.risk.exit_arms import ARMS
from tbot.web import api as api_mod
from tbot.web.api import CycleView, DashboardState, _clustered_se, create_app
from tests.page_harness import js, run_page
from tests.postmortem_wiring_support import client, other_contract
from tests.test_dashboard_render import INDEX, fetched_paths, script_source
from tests.test_no_control_exists_anywhere_on_the_page import violations
from tests.ui2b_ledger import et, fire, marker, outage, trip
from tests.ui2b_support import arm, exit_arms_off, exit_arms_on

pytest.importorskip("fastapi")


@pytest.fixture()
def ledger(tmp_path):
    from tbot.storage.db import connect, migrate
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def served(ledger, *, on=True, **cfg):
    """The endpoint's answer over a real ledger file, arms switched on by default."""
    config = {"exit_arms_enabled": on, **cfg}
    return client(ledger, config=config).get("/api/exit_arms").json()


def by_arm(body):
    return {a["arm"]: a for a in body["arms"]}


def two_lots(ledger):
    """Mon 28 Sep. Lot 0 bought 09:47 at $1.00, sold 11:47 at $0.80 (net -$20.10); HOLD60
    fired at 10:47 on a bid of $0.95 and was priced on the 10:48 bid of $0.94. Lot 1
    bought 12:10, sold 14:10 at $1.10 (net +$9.90); no arm fired on it."""
    o0 = trip(ledger, 0, bought=et(9, 47), sold=et(11, 47), sell=0.80)
    o1 = trip(ledger, 1, bought=et(12, 10), sold=et(14, 10), sell=1.10)
    fire(ledger, o0, et(9, 47), "HOLD60", signal=et(10, 47), bid=0.95,
         nxt_at=et(10, 48), nxt_bid=0.94, sold=et(11, 47))
    return o0, o1


# ------------------------------------------------------------ the pairing
def test_the_reader_paired_each_lot_with_its_real_exit(ledger):
    two_lots(ledger)
    body = served(ledger)
    assert body["available"] is True and body["note"] is None
    assert set(by_arm(body)) == set(ARMS), "an arm the engine writes has no row on the panel"
    h60, h30 = by_arm(body)["HOLD60"], by_arm(body)["HOLD30"]
    assert h60["lots"] == 2 and h60["fired"] == 1
    # (0.94 - 1.00) x 100 - $0.12 = -6.12 against the real -20.10: +13.98; the other
    # lot had no row, so its difference is exactly zero. Mean over BOTH lots.
    assert h60["mean_diff_s1"] == pytest.approx(13.98 / 2)
    assert h60["mean_diff_s0"] == pytest.approx(14.98 / 2)
    assert (h60["better_s1"], h60["worse_s1"], h60["same_s1"]) == (1, 0, 1)
    # An arm that has written NO row has no history to grade (QUICK-PROFIT-2, F5): it reads
    # "no data yet", not "two lots compared, no difference". An arm that HAS fired is graded at
    # exactly zero on the later lots it did not fire on -- that is lot 1 of HOLD60 above.
    assert h30["verdict"] == "NO_DATA" and h30["lots"] == 0 and h30["fired"] == 0
    assert h30["mean_diff_s1"] is None and h30["independent_windows"] == 0
    assert h30["since"] is None
    assert h60["independent_windows"] == 2 and h60["trading_days"] == 1
    assert h60["verdict"] == "INSUFFICIENT"
    assert body["last_write_at"] and body["last_write_age_s"] is not None


# ------------------------------------------------------------ venue
def test_a_simulator_lot_counted_in_the_webull_exit_arm_comparison(ledger):
    """A simulator is its own counterparty: its lot is a different market. Two ways a
    simulator lot reaches the reader, and both must be set aside: one an arm wrote a
    row on (the row names its venue), and one NO arm wrote a row on (only the ledger's
    round trip names its venue)."""
    two_lots(ledger)
    sim = trip(ledger, 2, bought=et(13, 0), sold=et(13, 30), sell=0.10, venue="simulator")
    fire(ledger, sim, et(13, 0), "HOLD60", signal=et(13, 20), bid=0.90, nxt_at=et(13, 21),
         nxt_bid=0.90, sold=et(13, 30), venue="simulator")
    # No exit_shadow row at all; opened after the arms' first write, so it is graded.
    trip(ledger, 6, bought=et(14, 20), sold=et(14, 50), sell=0.10, venue="simulator")
    # HOLD30 fired on the first lot too, so it has a first row of its own to be graded from
    # (an arm that has written nothing has nothing to grade: see the reader's NO_DATA).
    first = other_contract(0)
    fire(ledger, first, et(9, 47), "HOLD30", signal=et(10, 17), bid=0.97,
         nxt_at=et(10, 18), nxt_bid=0.96, sold=et(11, 47))
    body = served(ledger)
    h60, h30 = by_arm(body)["HOLD60"], by_arm(body)["HOLD30"]
    assert h60["lots"] == 2, "a simulator lot was counted in the Webull comparison"
    assert h60["excluded_other_venue"] == 2
    assert h60["mean_diff_s1"] == pytest.approx(13.98 / 2), "its +$80 is in the Webull mean"
    # HOLD30 wrote nothing on any simulator lot: only the round trip names the venue.
    assert h30["lots"] == 2 and h30["excluded_other_venue"] == 2, \
        "a simulator lot with no arm row was forced into the Webull comparison"


# ------------------------------------------------------------ degraded windows
def test_the_exit_arm_reader_counted_a_degraded_window(ledger):
    """An outage is not a market condition: a lot held while the desk could not exit
    is a fact about the plumbing."""
    two_lots(ledger)
    outage(ledger, et(13, 0), minutes=30)         # inside lot 1's 12:10-14:10 hold
    h60 = by_arm(served(ledger))["HOLD60"]
    assert h60["excluded_degraded"] == 1 and h60["lots"] == 1
    assert h60["mean_diff_s1"] == pytest.approx(13.98)


# ------------------------------------------------------------ independence
def test_the_exit_arm_reader_counted_concurrent_lots_as_independent(ledger):
    """Five lots opened and closed together are one trial repeated, not five."""
    for i in range(5):
        occ = trip(ledger, i, bought=et(9, 47), sold=et(11, 47), sell=0.80)
        fire(ledger, occ, et(9, 47), "HOLD60", signal=et(10, 47), bid=0.95,
             nxt_at=et(10, 48), nxt_bid=0.94, sold=et(11, 47))
    h60 = by_arm(served(ledger))["HOLD60"]
    assert h60["lots"] == 5 and h60["independent_windows"] == 1


# ------------------------------------------------------------ floors
def test_the_exit_arm_floors_were_retyped_instead_of_imported(monkeypatch, ledger):
    """The floors are the repository's: 30 independent windows (``research.metrics``)
    and 15 trading days (``research.readiness``). A literal 30 beside the call is a
    second copy that survives the day somebody changes the first."""
    import tbot.research.metrics as metrics
    import tbot.research.readiness as readiness
    two_lots(ledger)
    monkeypatch.setattr(metrics, "MIN_SAMPLE", 7)
    monkeypatch.setattr(readiness, "MIN_TRADING_DAYS", 3)
    body = served(ledger)
    assert body["floors"] == {"windows": 7, "days": 3}
    assert {a["min_windows"] for a in body["arms"]} == {7}
    assert {a["min_days"] for a in body["arms"]} == {3}
    # And no number is typed beside the call.
    tree = ast.parse(pathlib.Path(api_mod.__file__).read_text())
    wanted = {"_exit_arms_payload", "exit_arms_report"}
    typed = [n.value for fn in ast.walk(tree)
             if isinstance(fn, ast.FunctionDef) and fn.name in wanted
             for n in ast.walk(fn)
             if isinstance(n, ast.Constant) and n.value in (30, 15) and not isinstance(n.value, bool)]
    assert not typed, f"a floor is typed in the exit-arm reader: {typed}"


def test_an_arm_at_the_floors_was_still_labelled_insufficient(monkeypatch, ledger):
    """The label turns on BOTH floors: windows and days."""
    import tbot.research.metrics as metrics
    import tbot.research.readiness as readiness
    two_lots(ledger)
    monkeypatch.setattr(metrics, "MIN_SAMPLE", 2)
    monkeypatch.setattr(readiness, "MIN_TRADING_DAYS", 2)
    assert by_arm(served(ledger))["HOLD60"]["verdict"] == "INSUFFICIENT", \
        "two windows over ONE day passed a floor of two days"
    monkeypatch.setattr(readiness, "MIN_TRADING_DAYS", 1)
    assert by_arm(served(ledger))["HOLD60"]["verdict"] == "AT_FLOOR"


# ------------------------------------------------------------ the standard error
def test_the_session_clustered_standard_error_treated_lots_as_independent():
    """Lots of one session share a market. Two sessions of three identical lots:
    clustered, the standard error is 1.0; counted per lot it would be 0.5."""
    assert _clustered_se({"a": [1.0, 1.0, 1.0], "b": [3.0, 3.0, 3.0]}) == pytest.approx(1.0)
    assert _clustered_se({"a": [1.0, 1.0, 1.0]}) is None, "one session cannot give a standard error"
    assert _clustered_se({}) is None


def test_the_standard_error_reached_the_endpoint_only_with_two_sessions(ledger):
    two_lots(ledger)
    one = by_arm(served(ledger))["HOLD60"]
    assert one["se_s1"] is None and one["sessions_s1"] == 1
    o = trip(ledger, 3, bought=et(10, 0, day=29), sold=et(12, 0, day=29), sell=0.70)
    fire(ledger, o, et(10, 0, day=29), "HOLD60", signal=et(11, 0, day=29), bid=0.90,
         nxt_at=et(11, 1, day=29), nxt_bid=0.88, sold=et(12, 0, day=29))
    two = by_arm(served(ledger))["HOLD60"]
    assert two["sessions_s1"] == 2 and two["se_s1"] is not None and two["se_s1"] > 0


# ------------------------------------------------------------ unknown is not zero
def test_an_unpriced_exit_arm_verdict_was_averaged_in_as_zero(ledger):
    """An arm fired and no bid was ever readable: its difference is unknown. Zero would
    be an arm that sold at exactly the real exit's price."""
    o = trip(ledger, 0, bought=et(9, 47), sold=et(11, 47), sell=0.80)
    fire(ledger, o, et(9, 47), "HOLD60", signal=et(10, 47), bid=None, sold=et(11, 47))
    h60 = by_arm(served(ledger))["HOLD60"]
    assert h60["fired"] == 1 and h60["fired_unpriced"] == 1
    assert h60["mean_diff_s0"] is None and h60["mean_diff_s1"] is None, \
        "a verdict with no readable bid was averaged as a zero difference"
    assert h60["s1_unpriced"] == 1


def test_a_fire_in_the_real_exits_own_cycle_was_counted_as_an_early_exit(ledger):
    """``pair_with_real`` compares ``outcome.at < real_decided_at``: an arm that fires in
    the cycle the real exit is decided in did not beat it, and its difference is zero."""
    o = trip(ledger, 0, bought=et(9, 47), sold=et(11, 47, second=8), sell=0.80)
    fire(ledger, o, et(9, 47), "HOLD60", signal=et(11, 47), bid=0.80,
         sold=et(11, 47, second=8))
    h60 = by_arm(served(ledger))["HOLD60"]
    assert h60["tied_with_real"] == 1 and h60["fired"] == 0
    assert h60["mean_diff_s0"] == 0.0 and h60["mean_diff_s1"] == 0.0


def test_a_lot_opened_before_a_restart_was_graded_by_the_high_water_arms(ledger):
    """GB30C and MOM3 have no high-water mark for a lot opened before this process
    started: the row says so, and the reader counts it as not graded, never as zero."""
    o0, _o1 = two_lots(ledger)
    # GB30C fired on the first lot, so the arm has a first row of its own to be graded from.
    fire(ledger, o0, et(9, 47), "GB30C", signal=et(10, 5), bid=0.90, nxt_at=et(10, 6),
         nxt_bid=0.90, sold=et(11, 47))
    o = trip(ledger, 4, bought=et(12, 30), sold=et(13, 30), sell=0.90)
    marker(ledger, o, et(12, 30), "GB30C", at=et(12, 31))
    gb = by_arm(served(ledger))["GB30C"]
    assert gb["ineligible_restart"] == 1
    assert gb["lots"] == 2, "the restart-ineligible lot was graded"


def test_lots_before_the_first_row_were_graded_as_if_the_arms_had_run(ledger):
    """The table records no cycle in which the step ran. A lot closed before the
    arms' first write is not graded, and the reader says how many."""
    early = trip(ledger, 5, bought=et(9, 0), sold=et(9, 20), sell=0.90)       # noqa: F841
    two_lots(ledger)
    body = served(ledger)
    assert body["lots_before_first_write"] == 1
    assert by_arm(body)["HOLD60"]["lots"] == 2
    assert by_arm(body)["HOLD30"]["lots"] == 0       # wrote no row: graded for nothing
    assert body["since"].startswith("2026-09-28T10:47")


# ------------------------------------------------------------ a failed read
def test_a_failed_exit_arms_read_was_drawn_as_no_lots_graded(ledger, tmp_path):
    """Unknown is not none. A table that cannot be read is a note, never an empty
    report: an empty report tells the reader that nothing was graded."""
    two_lots(ledger)
    ledger.execute("DROP TABLE exit_shadow")
    ledger.commit()
    body = served(ledger)
    assert body["available"] is False and body["arms"] is None
    assert "could not be read" in body["note"]
    out = run_page(f"""
      renderExitArms({js(body)});
      __out={{rows:__els['exitarms'].innerHTML, tag:__els['t-exitarms'].textContent}};
    """, tmp_path=tmp_path)
    assert "could not be read" in out["rows"]
    assert 'no lots graded' in out["rows"] and "not" in out["rows"]
    assert "HOLD60" not in out["rows"], "an arm row was drawn over a failed read"
    assert out["tag"] == "unreadable"


def test_no_attached_ledger_was_drawn_as_no_lots_graded(tmp_path):
    body = TestClientFor(DashboardState(config={"exit_arms_enabled": True})).get(
        "/api/exit_arms").json()
    assert body["available"] is False and body["arms"] is None
    assert "no ledger" in body["note"]


def TestClientFor(state):
    from fastapi.testclient import TestClient
    return TestClient(create_app(state))


# ------------------------------------------------------------ switched off
def test_the_switch_state_reached_the_panel_as_the_config_says(ledger):
    assert served(ledger, on=False)["switched_off"] is True
    assert served(ledger, on=True)["switched_off"] is False
    absent = client(ledger, config={}).get("/api/exit_arms").json()
    assert absent["enabled"] is None and absent["switched_off"] is False, \
        "an unreadable switch was called off"


def test_the_exit_arms_switched_off_showed_an_empty_table(tmp_path):
    """Off is the default. The panel says "switched off" and that it is off by default,
    in words, instead of drawing four empty rows that look like four arms with no lots."""
    out = run_page(f"""
      renderExitArms({js(exit_arms_off())});
      __out={{rows:__els['exitarms'].innerHTML, state:__els['exitarms-state'].innerHTML,
              tag:__els['t-exitarms'].textContent}};
    """, tmp_path=tmp_path)
    assert "switched off" in out["rows"]
    assert "switched off" in out["tag"]
    assert "switched off" in out["state"] and "exit_arms_shadow_enabled" in out["state"]
    for name in ARMS:
        assert name not in out["rows"], f"{name} row drawn while the arms are switched off"
    assert "<td>0</td>" not in out["rows"]


# ------------------------------------------------------------ stale
def test_a_stale_exit_arms_panel_looked_fresh(tmp_path):
    """The reader says how old it is. A view older than three checks is stale, and the
    page says "Not current" in the caption's warning colour; a fresh one does not."""
    now = dt.datetime(2026, 9, 28, 15, 0, tzinfo=dt.UTC)
    state = DashboardState(config={"exit_arms_enabled": True, "cycle_seconds": 60})
    old = CycleView(cycle=types.SimpleNamespace(at=now - dt.timedelta(minutes=10)))
    new = CycleView(cycle=types.SimpleNamespace(at=now - dt.timedelta(seconds=20)))
    assert api_mod._exit_arms_payload(state, old, now)["stale"] is True
    assert api_mod._exit_arms_payload(state, new, now)["stale"] is False
    assert api_mod._exit_arms_payload(state, CycleView(), now)["stale"] is True, \
        "a panel that never saw a check was called current"

    def drawn(payload):
        return run_page(f"""
          renderExitArms({js(payload)});
          __out={{asof:__els['exitarms-asof'].textContent, cls:__els['exitarms-asof'].className}};
        """, tmp_path=tmp_path)
    stale = drawn(exit_arms_on(stale=True, computed_age_s=600.0))
    fresh = drawn(exit_arms_on())
    assert "Not current" in stale["asof"] and "warn" in stale["cls"]
    assert "Not current" not in fresh["asof"] and "warn" not in fresh["cls"]
    assert "Last row written" in fresh["asof"] and "ago" in fresh["asof"]
    assert "No row has been written" in drawn(exit_arms_off())["asof"]


# ------------------------------------------------------------ drawn
def test_an_unknown_exit_arm_mean_was_drawn_as_zero_dollars(tmp_path):
    out = run_page(f"""
      renderExitArms({js(exit_arms_on())});
      __out=__els['exitarms'].innerHTML;
    """, tmp_path=tmp_path)
    rows = {m.group(1): m.group(0) for m in re.finditer(r"<tr><td title=[^>]*>(\w+)(.*?)</tr>", out)}
    mom = rows["MOM3"]
    assert mom.count("unknown") >= 2, "an arm with no mean did not say unknown"
    assert "$0.00" not in mom and "+$0" not in mom
    assert "standard error unknown" in rows["GB30C"], "a missing standard error was drawn as a number"
    assert "+$1.72" in rows["HOLD60"] and "± $1.90" in rows["HOLD60"], "dollars lost their cents"
    assert "INSUFFICIENT" in rows["HOLD60"] and "6 of 30" in rows["HOLD60"] and "3 of 15" in rows["HOLD60"]


def test_every_exit_arm_the_engine_writes_has_a_reader_in_the_page(ledger, tmp_path):
    """The sibling of ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page``
    for the writer this reader serves. The engine writes a row per arm; the page
    must (1) fetch the endpoint, (2) draw a row for EVERY arm in the registry, and
    (3) read every figure the endpoint serves for an arm."""
    assert any(u.startswith("/api/shadow_learning/exit_arms") for u in fetched_paths()), \
        "the page never fetches /api/exit_arms"
    o = trip(ledger, 0, bought=et(9, 47), sold=et(11, 47), sell=0.80)
    for rule in ARMS:                                   # the engine's writes, one per arm
        fire(ledger, o, et(9, 47), rule, signal=et(10, 47), bid=0.95, nxt_at=et(10, 48),
             nxt_bid=0.94, sold=et(11, 47))
    body = served(ledger)
    assert set(by_arm(body)) == set(ARMS)
    html = run_page(f"""
      renderExitArms({js(body)});
      __out=__els['exitarms'].innerHTML;
    """, tmp_path=tmp_path)
    missing = [name for name in ARMS if name not in html]
    assert not missing, f"served, written by the engine, never drawn: {missing}"
    # An arm with ZERO lots is still an arm that is running. Put every lot inside an
    # outage so every arm grades none: each must still be drawn, not vanish.
    outage(ledger, et(10, 0), minutes=30)
    empty = served(ledger)
    assert {a["lots"] for a in empty["arms"]} == {0}, "the outage did not take the lots out"
    html0 = run_page(f"""
      renderExitArms({js(empty)});
      __out=__els['exitarms'].innerHTML;
    """, tmp_path=tmp_path)
    hidden = [name for name in ARMS if name not in html0]
    assert not hidden, f"an arm with no lots was hidden by the page: {hidden}"
    assert html0.count("<tr>") == len(ARMS)
    src = script_source()
    fn = re.search(r"function renderExitArms\(.*?\n\}\n", src, re.S).group(0)
    fn += re.search(r"function eaMean\(.*?\n\}\n", src, re.S).group(0)
    unread = [k for k in body["arms"][0] if not re.search(rf"\ba\.{k}\b", fn)
              and k not in {"arm"}]
    assert not unread, f"served for every arm and read by nothing that draws it: {unread}"
    top = [k for k in body if not re.search(rf"\bd\.{k}\b", fn) and k != "arms"]
    assert not top, f"served by /api/exit_arms and never read by renderExitArms: {top}"


# ------------------------------------------------------------ read-only
def test_the_exit_arms_reader_wrote_to_the_ledger(ledger):
    """The dashboard is read-only (CLAUDE.md section 7): reading the arms must not
    change a row anywhere, and the connection it reads on cannot write."""
    two_lots(ledger)
    tables = [r[0] for r in ledger.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]

    def snapshot():
        return {t: ledger.execute(f'SELECT count(*), max(rowid) FROM "{t}"').fetchone()[:2]
                for t in tables}
    before = snapshot()
    state = DashboardState(config={"exit_arms_enabled": True}, conn=ledger)
    c = TestClientFor(state)
    assert c.get("/api/exit_arms").json()["available"] is True
    assert snapshot() == before
    with pytest.raises(sqlite3.OperationalError):
        state._ro_conn.execute("DELETE FROM exit_shadow")
    src = pathlib.Path(api_mod.__file__).read_text()
    block = src[src.index("# ---- exit arms: the shadow rows"):src.index("# ---- cost alternatives")]
    for banned in ("record_exit_shadow", "price_exit_shadow", "resolve_exit_shadow",
                   "INSERT", "UPDATE ", "DELETE", "webull.trade", "TradeClient", "submit("):
        assert banned not in block, f"the exit-arms reader reaches a writer: {banned}"


# ------------------------------------------------------------ no control
def test_the_exit_arms_panel_gained_a_control():
    """No button, form, input or handler in the new section, and the lock that says so
    is seen to fail when one is added."""
    html = INDEX.read_text(encoding="utf-8")
    assert violations(html) == []
    start = html.index('id="exitarms-sec"')
    for tag in ('<button type="button">act</button>', '<input type="checkbox">',
                '<a href="/api/exit_arms" onclick="x()">go</a>'):
        mutated = html[:start] + tag + html[start:]
        assert violations(mutated), f"the lock did not see {tag!r} in the exit-arms section"
    section = html[start:html.index("</section>", start)]
    assert not re.search(r"<(button|form|input|select|textarea)\b", section)


def test_the_exit_arms_json_is_all_plain_values(ledger):
    two_lots(ledger)
    json.dumps(served(ledger))            # a non-serialisable leaf would 500 the panel
    assert arm()["arm"] == "HOLD60"
