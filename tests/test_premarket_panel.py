"""PM-B: the pre-market call's reader -- ``GET /api/premarket`` and its Learning-tab panel.

The writer is ``PremarketRecorder`` (PM-C), OFF by default behind
``premarket_recorder_enabled``; this is the part a person looks at. Its job is to make four
situations impossible to mistake for one another: the recorder is switched off, the recorder
died (SILENT), a morning was slept through (MISSED), and there was a call. And to refuse to
show a rate that has nothing behind it.

Every test is named after the way it goes wrong. The page half runs the REAL ``renderPremarket``
out of the served script in node, on the REAL payload the endpoint serves.

The store's readers (``tbot.storage.premarket_call``) take ``write_lock()`` themselves, even
when handed the dashboard's private read-only connection, so the route does NOT call them: it
runs one SELECT on its own connection and hands the rows to the same pure functions
(``_premarket_view_lock_free``). The parity of that copy with ``build_view`` is pinned row for
row. The proper home for a rows-in reader is ``learning/``, which this group does not own.
"""
from __future__ import annotations

import datetime as dt
import html as htmllib
import json
import re

import pytest
from _premarket_support import MON, et, make_db, put_row, trading_days
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.compute import premarket as pm
from tbot.storage import premarket_call as store
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

SENTENCE = "Never places, sizes or blocks a trade."


def _state(conn, *, recorder=True, extra=None):
    cfg = {"symbol": "TSLA"}
    if recorder is not None:
        cfg["premarket_recorder_enabled"] = recorder
    cfg.update(extra or {})
    state = DashboardState(config=cfg)
    state.conn = conn
    return state


def _serve(state, when):
    """One GET at a frozen instant. The app is built OUTSIDE the freeze (pydantic)."""
    client = TestClient(create_app(state))
    with freeze_time(when):
        return client.get("/api/premarket").json()


def _text(markup: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _draw(payload, tmp_path):
    out = run_page(f"""
      renderPremarket({js(payload)});
      __out = {{html: __els['premarket'].innerHTML, asof: __els['premarket-asof'].textContent,
                tag: __els['t-premarket'].textContent, note: __els['premarket-note'].textContent}};
    """, tmp_path=tmp_path)
    out["text"] = _text(out["html"])
    return out


def _calls(conn, n, *, wrong=0, start=0):
    """``n`` graded calls from before MON, ``wrong`` of them wrong."""
    for i, day in enumerate(trading_days(start + n)[start:start + n]):
        put_row(conn, day, call="up", move=-0.01 if i < wrong else 0.01)
    conn.commit()


# ---------------------------------------------------------------- the connection
class _Tripwire:
    """The SHARED connection after the route has found its file: any use is a defect."""

    def __getattr__(self, name):
        raise AssertionError(f"the route used the shared connection ({name})")


class _Witness:
    """The shared connection, recording every statement and whether it held the lock."""

    def __init__(self, conn):
        self._conn = conn
        self.sent: list[tuple[str, bool]] = []

    def execute(self, sql, *args):
        from tbot.storage.db import write_lock

        self.sent.append((" ".join(str(sql).split()), write_lock()._is_owned()))
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_the_premarket_endpoint_read_the_shared_connection_outside_the_write_lock(tmp_path):
    """The loop and every request share ONE connection, serialised only by ``write_lock()``.
    The route reads on its own read-only connection, so it must send the shared one nothing but
    the single ``PRAGMA database_list`` that finds the file, and send that under the lock.

    The proof is behavioural: after the first answer the shared connection is replaced by an
    object that raises on any use, and the route still answers from the file."""
    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    conn.commit()
    witness = _Witness(conn)
    state = _state(witness)
    first = _serve(state, et(10, 0))
    assert first["available"] is True and first["today"]["state"] == "called"
    assert witness.sent, "the route never looked for the ledger file"
    assert [sql for sql, _locked in witness.sent] == ["PRAGMA database_list"], witness.sent
    assert all(locked for _sql, locked in witness.sent), \
        f"the shared connection was used outside write_lock(): {witness.sent}"

    state.conn = _Tripwire()
    again = _serve(state, et(10, 1))
    assert again["available"] is True and again["today"]["call"] == "up"


def test_the_premarket_endpoint_was_not_read_only(tmp_path):
    """The private connection is opened ``mode=ro``: the route cannot write the table it reads."""
    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    conn.commit()
    state = _state(conn)
    _serve(state, et(10, 0))
    ro = state._ro_conn
    assert ro is not None
    with pytest.raises(Exception, match="readonly"):
        ro.execute("DELETE FROM premarket_call")
    methods = {m for r in create_app(state).routes if getattr(r, "path", "") == "/api/premarket"
               for m in getattr(r, "methods", set())}
    assert methods == {"GET"}


def test_the_premarket_endpoint_waited_for_the_trading_loops_write_lock(tmp_path):
    """The route answers while ANOTHER thread holds ``write_lock()``, and it holds nothing the
    loop waits for.

    The store's own readers take ``write_lock()`` even on the private read-only connection, so
    a request that used them stalled behind a long loop write while holding the dashboard's
    ``_ro_lock`` -- and every other private-connection panel queued behind it. The first
    request of a process also reads the file's name from the shared connection (under the lock,
    once), so the page is warmed first, as every real page load does."""
    import threading

    from tbot.storage.db import write_lock

    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    conn.commit()
    state = _state(conn)
    client = TestClient(create_app(state))
    assert client.get("/api/premarket").json()["available"] is True      # finds the file

    held, release = threading.Event(), threading.Event()

    def loop_write():
        with write_lock():
            held.set()
            release.wait(10)

    holder = threading.Thread(target=loop_write, daemon=True)
    holder.start()
    assert held.wait(5), "the stand-in for the loop never took the lock"
    answered: dict = {}

    def ask():
        answered["body"] = client.get("/api/premarket").json()

    asker = threading.Thread(target=ask, daemon=True)
    try:
        asker.start()
        asker.join(3.0)
        waited = asker.is_alive()
    finally:
        release.set()
        holder.join(5)
        asker.join(5)
    assert not waited, "GET /api/premarket waited for the write lock the trading loop holds"
    assert answered["body"]["available"] is True and answered["body"]["watch_only"] is True


def _rows_world(tmp_path):
    """Rows that put every branch of the view on the table: called and graded, missed, an
    ungraded final row, a no-call, an excluded morning and another rule version's row."""
    conn = make_db(tmp_path)
    days = trading_days(36)
    for i, day in enumerate(days[:30]):
        put_row(conn, day, call="up" if i % 3 else "down", move=0.01 if i % 4 else -0.012)
    put_row(conn, days[30], call="no_call", reason="small_gap", move=None, graded=False)
    put_row(conn, days[31], call="up", move=None, graded=False)
    put_row(conn, days[32], call="up", move=0.01, excluded="degraded")
    put_row(conn, days[33], call="up", move=0.01, rule_version="an-older-rule")
    session = pm_session()
    store.write_missed(conn, market_date=days[34], symbol="TSLA", rule_version=pm.RULE_VERSION,
                       params_json="{}", session_open=session.open,
                       session_close=session.close, at=et(9, 31), last_error=None)
    put_row(conn, MON, call="up", move=0.01, graded=False, final=True)
    conn.commit()
    return conn


@pytest.mark.parametrize("when", [et(8, 0), et(9, 0), et(10, 0), et(17, 0),
                                  et(10, 0, day=dt.date(2026, 10, 3))])
@pytest.mark.parametrize("world", ["empty", "rows"])
def test_the_lock_free_premarket_view_drifted_from_build_view(tmp_path, world, when):
    """The route reads rows itself so that it holds no lock; ``build_view`` is the reference
    for what those rows mean. They must agree on every field, at every hour, with no rows,
    with a full history, on a weekend."""
    import sqlite3
    from dataclasses import asdict

    from tbot.learning.premarket import build_view
    from tbot.web.api import _premarket_view_lock_free

    conn = make_db(tmp_path) if world == "empty" else _rows_world(tmp_path)
    path = conn.execute("PRAGMA database_list").fetchall()[0][2]
    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        assert asdict(_premarket_view_lock_free(ro, when)) == asdict(build_view(conn, when))
    finally:
        ro.close()


def test_the_lock_free_premarket_view_was_blind_to_the_history(tmp_path):
    """The agreement above could hold vacuously if both saw nothing: the rows world reaches a
    look, a missed morning and a counted other version."""
    import sqlite3

    from tbot.web.api import _premarket_view_lock_free

    conn = _rows_world(tmp_path)
    path = conn.execute("PRAGMA database_list").fetchall()[0][2]
    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        view = _premarket_view_lock_free(ro, et(10, 0))
    finally:
        ro.close()
    assert view.report.graded_calls >= 30 and view.look_banner
    assert view.report.process.missed == 1
    assert view.report.process.other_version_rows == {"an-older-rule": 1}
    assert view.today.state == "called" and view.today.call == "up"


# ---------------------------------------------------------------- silence is visible
def test_a_missing_call_after_the_open_looked_like_a_quiet_morning(tmp_path):
    """09:40 ET on a session date with no row: the state is silent or missed, never calm."""
    conn = make_db(tmp_path)
    body = _serve(_state(conn), et(9, 40))
    assert body["available"] is True
    assert body["today"]["state"] in ("silent", "missed"), body["today"]
    assert body["today"]["warning"] is True
    drawn = _draw(body, tmp_path)
    assert "SILENT" in drawn["text"] or "MISSED" in drawn["text"], drawn["text"]
    assert "quiet" not in drawn["text"].lower() and "calm" not in drawn["text"].lower()
    assert 'class="cap warn" id="pm-state"' in drawn["html"], "silence was not drawn as a warning"
    assert "No call" not in drawn["text"]


def test_a_morning_the_bot_slept_through_looked_like_a_quiet_morning(tmp_path):
    """A written ``missed`` row: the panel says MISSED and says why there is no call."""
    conn = make_db(tmp_path)
    session = pm_session()
    store.write_missed(conn, market_date=MON, symbol="TSLA", rule_version=pm.RULE_VERSION,
                       params_json="{}", session_open=session.open,
                       session_close=session.close, at=et(9, 31), last_error=None)
    conn.commit()
    body = _serve(_state(conn), et(10, 0))
    assert body["today"]["state"] == "missed"
    drawn = _draw(body, tmp_path)
    assert "MISSED" in drawn["text"] and "no call for today" in drawn["text"]
    assert "quiet" not in drawn["text"].lower()


def pm_session():
    from tbot.market_calendar import session_for

    return session_for(MON)


# ---------------------------------------------------------------- unknown is not zero
def test_an_unknown_input_was_rendered_as_zero(tmp_path):
    """The gap input has NO value (no provider answered): it reads 'unknown', never 0 or blank."""
    conn = make_db(tmp_path)
    put_row(conn, MON, call="no_call", reason="no_usable_gap", move=None, graded=False,
            fields={"gap": None, "gap_usable": 0, "gap_why": "no provider answered",
                    "gap_source": None, "gap_age_s": None, "gap_price_at": None})
    conn.commit()
    body = _serve(_state(conn), et(10, 0))
    gap = next(i for i in body["today"]["inputs"] if i["name"] == "gap")
    assert gap["value"] is None, "the endpoint invented a gap"
    drawn = _draw(body, tmp_path)
    row = re.search(r"<tr><td>gap</td>(.*?)</tr>", drawn["html"], re.S)
    assert row, drawn["html"]
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row.group(1), re.S)
    value = _text(cells[0])
    assert value == "unknown", f"an input with no value drew as {value!r}"
    assert "source unknown" in _text(cells[1]) and "no stamp" in _text(cells[2])
    assert "age unknown" in _text(cells[3])
    assert "no provider answered" in _text(cells[5])


def test_a_real_zero_input_was_drawn_as_unknown(tmp_path):
    """The other direction: a MEASURED 0 is a number, and is drawn as one."""
    payload = {"available": True, "recorder_enabled": True, "never_trades": SENTENCE,
               "rule_version": "v", "as_of": "2026-09-28T14:00:00+00:00", "look_banner": None,
               "today": {"state": "called", "warning": False, "call": "no_call",
                         "reason_words": "gap smaller than the minimum", "final": True,
                         "called_at": "2026-09-28T13:25:00+00:00", "grade_state": None,
                         "inputs": [{"name": "news_net", "value": 0.0, "source": None,
                                     "stamp": None, "age_s": None, "usable": True,
                                     "why": None}]},
               "report": None}
    drawn = _draw(payload, tmp_path)
    row = re.search(r"<tr><td>news_net</td>(.*?)</tr>", drawn["html"], re.S)
    assert _text(re.findall(r"<td[^>]*>(.*?)</td>", row.group(1), re.S)[0]) == "0"


# ---------------------------------------------------------------- the floor
def test_the_premarket_panel_showed_a_rate_below_the_floor(tmp_path):
    """29 graded calls, 20 right: the page shows the count and 'not enough yet (29 of 30)',
    and no percentage of right calls anywhere in the record."""
    conn = make_db(tmp_path)
    _calls(conn, 29, wrong=9)
    body = _serve(_state(conn), et(8, 0))
    assert body["report"]["graded_calls"] == 29 and body["report"]["status"] == "insufficient"
    drawn = _draw(body, tmp_path)
    assert "not enough yet (29 of 30)" in drawn["text"], drawn["text"]
    perf = re.search(r"Performance:.*?</div>", drawn["html"], re.S).group(0)
    assert "20 right, 9 wrong, 0 flat" in _text(perf)
    assert "%" not in perf and "69" not in perf, f"a rate below the floor: {_text(perf)!r}"
    assert "Look 1" not in drawn["text"]


def test_the_premarket_panel_hid_the_look_at_the_floor(tmp_path):
    """The positive control: at 30 graded calls look 1 is drawn, with its status."""
    conn = make_db(tmp_path)
    _calls(conn, 30, wrong=2)
    body = _serve(_state(conn), et(8, 0))
    assert body["report"]["graded_calls"] == 30 and body["report"]["looks"]
    drawn = _draw(body, tmp_path)
    assert "Look 1" in drawn["text"] and "not enough yet" not in drawn["text"], drawn["text"]


def test_the_premarket_panel_hid_the_process_figures_below_the_floor(tmp_path):
    """CC37. 10 calls out of 16 sessions: the counts with their denominators are shown, labelled
    'process measurement, not a finding'; the call-rate percentage and the date projected from
    it are not, because 16 sessions are below the same floor of 30."""
    conn = make_db(tmp_path)
    days = trading_days(16)
    for day in days[:10]:
        put_row(conn, day, call="up", move=0.01)
    for day in days[10:14]:
        put_row(conn, day, call="no_call", reason="small_gap", move=None, graded=False)
    put_row(conn, days[14], call="no_call", reason="news_disagrees", move=None, graded=False)
    put_row(conn, days[15], call="missed", reason="no_cycle_in_window", move=None,
            graded=False)
    conn.commit()
    body = _serve(_state(conn), et(8, 0))
    proc = body["report"]["process"]
    assert proc["sessions_observed"] == 16 and proc["calls"] == 10 and proc["call_rate"] == 0.625
    drawn = _draw(body, tmp_path)
    assert "process measurement, not a finding" in drawn["text"]
    assert "calls made: 10 of 16 sessions observed" in drawn["text"], drawn["text"]
    assert "small_gap 4" in drawn["text"] and "news vetoes 1" in drawn["text"]
    assert "62.5" not in drawn["text"], "the call rate was drawn below its floor"
    assert "not enough sessions yet (16 of 30)" in drawn["text"]
    assert not re.search(r"next look about \d{4}-", drawn["text"]), "a projected date below the floor"


def test_the_premarket_panel_hid_the_call_rate_above_the_floor(tmp_path):
    """The positive control: with 32 sessions behind it the rate and the projection appear."""
    conn = make_db(tmp_path)
    days = trading_days(32)
    for day in days[:20]:
        put_row(conn, day, call="up", move=0.01)
    for day in days[20:]:
        put_row(conn, day, call="no_call", reason="small_gap", move=None, graded=False)
    conn.commit()
    drawn = _draw(_serve(_state(conn), et(8, 0)), tmp_path)
    assert "call rate 62.50%" in drawn["text"], drawn["text"]
    assert "projection from the measured call rate: next look about" in drawn["text"]


# ---------------------------------------------------------------- warnings and banners
def test_the_premarket_panel_did_not_warn_of_a_dead_input_source(tmp_path):
    """CC40. Two consecutive sessions ended with no usable gap: a warning, naming the streak."""
    conn = make_db(tmp_path)
    days = trading_days(3)
    for day in days[1:]:
        put_row(conn, day, call="no_call", reason="no_usable_gap", move=None, graded=False,
                gap_why="no provider")
    conn.commit()
    body = _serve(_state(conn), et(8, 0))
    assert body["report"]["process"]["outage"]["warn"] is True
    drawn = _draw(body, tmp_path)
    assert 'class="cap warn" id="pm-outage"' in drawn["html"]
    assert "gap_source_down" in drawn["text"] and "2 trading sessions in a row" in drawn["text"]
    assert "no provider" in drawn["text"] and "An input source is down" in drawn["text"]


def test_a_single_outage_morning_raised_the_input_alarm(tmp_path):
    conn = make_db(tmp_path)
    put_row(conn, trading_days(1)[0], call="no_call", reason="no_usable_gap", move=None,
            graded=False, gap_why="no provider")
    conn.commit()
    drawn = _draw(_serve(_state(conn), et(8, 0)), tmp_path)
    assert "pm-outage" not in drawn["html"]


def test_the_premarket_panel_did_not_show_a_reached_look(tmp_path):
    """CC44. The look banner the endpoint serves is on the page, in warning style."""
    conn = make_db(tmp_path)
    _calls(conn, 30)
    body = _serve(_state(conn), et(8, 0))
    assert body["look_banner"] and body["look_banner"].startswith("Look 1 reached")
    drawn = _draw(body, tmp_path)
    assert body["look_banner"] in drawn["text"]
    assert 'id="pm-look"' in drawn["html"]


# ---------------------------------------------------------------- the sentence
def test_the_premarket_panel_did_not_say_it_never_trades(tmp_path):
    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    conn.commit()
    body = _serve(_state(conn), et(10, 0))
    assert body["never_trades"] == SENTENCE and body["watch_only"] is True
    assert SENTENCE in _draw(body, tmp_path)["text"]
    # ...and when the read failed, where the reader is most likely to wonder.
    failed = _serve(_state(None), et(10, 0))
    assert failed["available"] is False
    assert SENTENCE in _draw(failed, tmp_path)["text"]


# ---------------------------------------------------------------- the switch
def test_the_premarket_panel_read_a_switched_off_recorder_as_a_quiet_morning(tmp_path):
    """recorder_enabled False: the endpoint says False (not null) and the page says the
    recorder is switched off, gives the .env line as TEXT, and never calls the empty morning
    anything but the switch."""
    conn = make_db(tmp_path)
    off = _serve(_state(conn, recorder=False), et(9, 40))
    assert off["recorder_enabled"] is False, off["recorder_enabled"]
    drawn = _draw(off, tmp_path)
    assert "switched off" in drawn["text"]
    assert "TBOT_PREMARKET_RECORDER_ENABLED=true" in drawn["text"] and "restart" in drawn["text"]
    assert "Nothing recorded: the recorder is switched off" in drawn["text"]
    assert "quiet" not in drawn["text"].lower()
    assert "SILENT" not in drawn["text"], "the switch was read as the recorder dying"
    assert "recorder switched off" in drawn["tag"]
    assert "<button" not in drawn["html"] and "<input" not in drawn["html"] \
        and "<form" not in drawn["html"], "a control appeared on a read-only panel"

    absent = _serve(_state(conn, recorder=None), et(9, 40))
    assert absent["recorder_enabled"] is None, "an unread switch was defaulted"
    unknown = _draw(absent, tmp_path)
    assert "Recorder: unknown" in unknown["text"] and "switched off" not in unknown["text"]
    assert "SILENT" in unknown["text"], "with the switch unknown, silence is still silence"

    on = _serve(_state(conn, recorder=True), et(9, 40))
    assert on["recorder_enabled"] is True
    assert "Recorder: on" in _draw(on, tmp_path)["text"]


def test_a_non_boolean_recorder_switch_was_read_as_on_or_off(tmp_path):
    """Only a real boolean is a reading; the string 'false' is unknown, not off and not on."""
    conn = make_db(tmp_path)
    for raw in ("false", "true", 0, 1):
        assert _serve(_state(conn, recorder=raw), et(10, 0))["recorder_enabled"] is None, raw


# ---------------------------------------------------------------- failure is said
def test_a_failed_premarket_read_was_drawn_as_an_empty_report(tmp_path):
    """No ledger, or a ledger without the table: available false, the reason in words, and
    the page says it could not be read -- not 'no call' and not a report of zeros."""
    nothing = _serve(_state(None), et(10, 0))
    assert nothing["available"] is False and "no ledger attached" in nothing["note"]
    assert "report" not in nothing and "today" not in nothing

    conn = make_db(tmp_path)
    conn.execute("DROP TABLE premarket_call")
    conn.commit()
    broken = _serve(_state(conn), et(10, 0))
    assert broken["available"] is False and "could not be read" in broken["note"], broken
    for body in (nothing, broken):
        drawn = _draw(body, tmp_path)
        assert "Could not be read" in drawn["text"] and "not a morning with no call" in drawn["text"]
        assert "SILENT" not in drawn["text"] and "MISSED" not in drawn["text"]


def test_the_premarket_panel_drew_a_dead_endpoint_as_an_empty_one(tmp_path):
    drawn = _draw(None, tmp_path)
    assert "did not answer" in drawn["text"] and "no reading" in drawn["tag"]


def test_a_premarket_payload_that_raised_took_its_endpoint_down(monkeypatch):
    import tbot.web.api as api_mod

    def boom(*args, **kwargs):
        raise RuntimeError("the builder raised")

    monkeypatch.setattr(api_mod, "_premarket_payload", boom)
    client = TestClient(create_app(DashboardState()), raise_server_exceptions=False)
    r = client.get("/api/premarket")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False and "RuntimeError" in body["note"]
    assert body["never_trades"] == SENTENCE


# ---------------------------------------------------------------- shape
def test_the_premarket_endpoint_served_a_field_a_trading_path_could_act_on(tmp_path):
    """No price, size, limit, contract, armed or holds key anywhere in what is served.
    (``rule`` is the pre-registered constants as the rows store them, and is exempt.)"""
    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    _calls(conn, 30)
    body = _serve(_state(conn), et(10, 0))

    def keys(node, path=""):
        if isinstance(node, dict):
            for k, v in node.items():
                yield f"{path}.{k}"
                if k != "rule":
                    yield from keys(v, f"{path}.{k}")
        elif isinstance(node, list):
            for v in node:
                yield from keys(v, path)

    bad = [k for k in keys(body)
           if any(s in k.lower() for s in ("price", "size", "limit", "contract"))
           or k.rsplit(".", 1)[-1] in ("armed", "holds", "admitted_for")]
    assert not bad, bad


def test_the_premarket_endpoint_served_a_nan_the_page_could_not_parse(tmp_path):
    """The body is strict JSON on its own: no NaN or infinity anywhere in what the builder
    returns, so a framework that happens to turn them into null is not what the page relies on.

    SQLite stores a NaN as NULL, so it cannot arrive through the table, but it stores
    +Infinity as a real, and an infinite gap is the value that does. Through HTTP the pydantic
    serialiser nulls it silently, which is why this asserts on the payload function and not on
    the response: a response test passes with the scrub removed."""
    from tbot.web.api import _premarket_payload

    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    conn.commit()
    conn.execute("UPDATE premarket_call SET gap = ?", (float("inf"),))
    conn.commit()
    body = _premarket_payload(_state(conn), et(10, 0))
    assert body["available"] is True, body
    json.dumps(body, allow_nan=False)
    gap = next(i for i in body["today"]["inputs"] if i["name"] == "gap")
    assert gap["value"] is None, "an infinite gap was served as a number"


def test_a_nan_nested_in_the_premarket_body_was_not_scrubbed():
    """The scrub, directly: NaN and both infinities become None at any depth, in a dict, a list
    or a tuple; a real zero, a string and an int are left alone."""
    from tbot.web.api import _finite_or_none

    nan, inf = float("nan"), float("inf")
    scrubbed = _finite_or_none({"a": nan, "b": [1.5, -inf, {"c": inf}], "d": (nan, 0.0, "x", 3),
                                "e": 0.0})
    assert scrubbed == {"a": None, "b": [1.5, None, {"c": None}], "d": [None, 0.0, "x", 3],
                        "e": 0.0}
    json.dumps(scrubbed, allow_nan=False)


def test_the_premarket_panel_is_drawn_from_the_page_refresh():
    """Upstream and downstream: the page fetches /api/premarket in refresh()'s Promise.all,
    destructures it into D and paint(), and draws it on the Shadow/Learning tab (UI-8 step 1,
    2026-11-05 renamed the former Learning tab to "shadow"; this panel was not one of the four
    named cuts and survives, just relocated)."""
    from tests.test_dashboard_render import script_code

    code = script_code()
    refresh = code.split("async function refresh(")[1].split("function paint(")[0]
    assert 'get("/api/data/premarket")' in refresh
    # SHADOW-PNL (6 Nov 2026) appended `spnl` right after `evs,pm` in each of
    # these three spots, so the once-trailing `evs,pm` is no longer last.
    # LAYOUT C, group 1, step 8 (26 Nov 2026): `evs` went with its read (nothing drew the event study), so the pair is `pm,spnl`; and
    # `dr("shadow", ...)` is `draw(...)` (no tabs).
    assert re.search(r"pm,spnl\]=await Promise\.all", refresh)
    assert "pm,spnl,at:Date.now()" in refresh
    paint = code.split("function paint(")[1]
    assert "pm,spnl}=D" in paint
    assert re.search(r'draw\("premarket",\(\)=>renderPremarket\(pm\)\)', paint)
    html = (re.search(r'<section class="s12" id="premarket-sec">.*?</section>',
                      open_index(), re.S))
    assert html, "the panel's section is not on the page"
    for ident in ("premarket", "premarket-asof", "t-premarket", "premarket-note"):
        assert f'id="{ident}"' in html.group(0), ident


def open_index() -> str:
    from tests.test_dashboard_render import INDEX

    return INDEX.read_text(encoding="utf-8")


def test_the_premarket_panel_sat_inside_the_shadow_learning_tab():
    """Layout C (26 Nov 2026): the Shadow/Learning tab is the section `sec-learning` ("Learning and research")."""
    index = open_index()
    learning = index.split('id="sec-learning"')[1].split('id="sec-switches"')[0]
    assert 'id="premarket-sec"' in learning


def test_a_session_date_helper_drifted_from_the_calendar():
    """The Monday every test above leans on is a session: if the calendar ever disagreed,
    every 'after the open' assertion would be asserting about a holiday."""
    assert pm_session() is not None
    assert pm_session().open == et(9, 30).astimezone(pm_session().open.tzinfo)
    assert (dt.date(2026, 9, 28)).weekday() == 0
