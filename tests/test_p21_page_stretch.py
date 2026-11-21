"""Night build 20-21 Nov 2026, group G1 PAGE, stretch items: the page said something false.

Each test runs the served script in node (tests/page_harness.py) or reads the served payload.
"""
import datetime as dt
import re
from types import SimpleNamespace

from fastapi.testclient import TestClient

from tbot.data.chain_router import ChainSelection
from tbot.storage.db import connect, migrate
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

STATUS = {"live": True, "run_state": "live", "level": "L4", "market_open": True,
          "dry_run": False, "heartbeat_age_s": 3}


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ------------------------------------------------------------------ UIS-7
def test_the_long_term_box_said_no_candidate_while_it_proposed_one(tmp_path):
    """The long_term proposer's pick is not a ranked signal (`carried_by` is on the ORDER meta), so
    the box's Potential was null on every cycle and drew "no candidate this cycle", an honest-looking
    idle state, while the strategy proposed a contract on 318 cycles of 20 Nov."""
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    state = DashboardState(config={}, conn=conn)
    body = api_mod._strategy_boxes_payload(state, dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC),
                                           signals_payload={"signals": []}, macd_rsi_payload={})
    box = body["paper"]["long_term"]
    assert box["potential"] is None
    assert "not wired" in box["potential_note"], box.get("potential_note")
    # a row that really is carried by long_term is still served as the potential, with no note
    row = {"symbol": "TSLA261218P00300000", "carried_by": "long_term", "direction": "bearish",
           "confidence": 0.4}
    wired = api_mod._strategy_boxes_payload(state, dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC),
                                            signals_payload={"signals": [row]}, macd_rsi_payload={})
    assert wired["paper"]["long_term"]["potential"] == row
    assert wired["paper"]["long_term"].get("potential_note") is None
    out = _run(tmp_path, f"""
__out={{long_term: potentialBlockHtml("long_term", {js(box)}),
       drive: potentialBlockHtml("opening_drive", {{potential: null}})}};
""")
    assert "not wired" in out["long_term"] and "no candidate" not in out["long_term"]
    assert "no candidate this cycle" in out["drive"], "another strategy's honest idle line was lost"


# ------------------------------------------------------------------ UIS-9 (text)
def test_the_router_ceiling_and_the_staleness_clamp_named_different_numbers(tmp_path):
    """The Blockers "data" factor said "past the 20-minute ceiling" (the chain router's own ceiling)
    while the orders gate R9 and the page's STALE mark use the clamped `max_chain_staleness_s` of 300 s.
    The text is the router's (a data module this group does not own), so the page says BOTH numbers."""
    selection = ChainSelection(snapshot=object(), chosen="webull_chain", quality=0.61,
                               beyond_ceiling=True, age_s=18360.0, ceiling_s=1200.0)
    producer_text = selection.summary()
    assert "20-minute ceiling" in producer_text, "the router's wording moved; re-read this test"
    state = DashboardState(config={"max_chain_staleness_s": 300.0},
                           chain_router=SimpleNamespace(last=selection))
    body = TestClient(create_app(state)).get("/api/blockers").json()
    data = next(f for f in body["factors"] if f["name"] == "data")
    if data["value"] is None:       # no snapshot in this state: the text is the unmeasured one
        why = api_mod._chain_ceiling_note(producer_text, {"max_chain_staleness_s": 300.0})
    else:
        why = data["why"]
    assert "20-minute ceiling" in why and "300 s" in why and "R9" in why, why
    same = api_mod._chain_ceiling_note(producer_text, {"max_chain_staleness_s": 1200.0})
    assert same == producer_text, "the two limits agree here, so nothing is added"
    unread = api_mod._chain_ceiling_note(producer_text, {"max_chain_staleness_s": "soon"})
    assert unread == producer_text, "an unreadable limit must not invent a number"
    plain = api_mod._chain_ceiling_note("using webull_chain at 90% quality", {"max_chain_staleness_s": 300.0})
    assert plain == "using webull_chain at 90% quality"


# ------------------------------------------------------------------ UIS-14
def test_the_spot_chip_said_live_for_one_uncorroborated_source(tmp_path):
    market = {"available": True, "spot": 363.0, "realtime_spot": 363.03,
              "realtime_sources": ["stockanalysis"], "realtime_disagreement": None,
              "data_age_s": 10, "age_at_least_s": 10, "age_is_measured": True, "stale": False}

    def chip(mk):
        return _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)}, '/api/market':{js(mk)}}};
await refresh();
__out=__els['c-spot'].textContent;
""")

    one = chip(market)
    assert "1 source" in one and "not cross-checked" in one, one
    two = chip({**market, "realtime_sources": ["pyth", "stockanalysis"], "realtime_disagreement": 0.02})
    assert "2 sources" in two and "not cross-checked" not in two, two
    none_named = chip({**market, "realtime_sources": []})
    assert "source not named" in none_named, none_named


# ------------------------------------------------------------------ F-S8 and row 30a
def _sell_rows(tmp_path, attempt=None, *, drop_table=False):
    from tests.test_manual_close_api_endpoints import NOW, OCC, _state, _with_request

    conn, _row = _with_request(tmp_path)
    state = _state(conn)
    if attempt is not None:
        state.manual_close_attempts = {OCC: attempt}
    if drop_table:
        conn.execute("DROP TABLE manual_close_request")
        conn.commit()
    return TestClient(create_app(state)).get("/api/positions").json()[0], NOW, OCC


def test_a_sent_attempt_showed_the_request_time(tmp_path):
    """After `sent` or `failed` the chip drew the REQUEST's time ("clicked 10:00"), so a Sell that had
    been failing for ten minutes could not be told from a fresh one. The attempt's own time is served."""
    from tests.test_manual_close_api_endpoints import _attempt

    later = dt.datetime(2026, 10, 5, 10, 3, 7, tzinfo=api_mod.ET)
    row, _now, occ = _sell_rows(tmp_path, _attempt("TSLA261009C00380000", "sent", later))
    assert row["manual_close_state"] == "sent"
    assert api_mod._aware_iso(row["manual_close_attempt_at"]) == later
    plain, *_ = _sell_rows(tmp_path / "b")
    assert plain["manual_close_state"] == "requested" and plain["manual_close_attempt_at"] is None
    sent = {"symbol": occ, "manual_close_pending": True, "manual_close_state": "sent",
            "manual_close_at": "2026-10-05T10:00:00-04:00",
            "manual_close_attempt_at": "2026-10-05T10:03:07-04:00",
            "manual_close_detail": "offered at $9.00, not filled"}
    failed = {**sent, "manual_close_state": "failed", "manual_close_detail": "no fresh read"}
    unknown = {**sent, "manual_close_state": "mystery"}
    out = _run(tmp_path, f"""
__out={{sent: manualClosePendingChip({js(sent)}, true), failed: manualClosePendingChip({js(failed)}, true),
       unknown: manualClosePendingChip({js(unknown)}, true)}};
""")
    assert "10-05 10:03 ET" in out["sent"] and "10-05 10:00 ET" in out["sent"], out["sent"]
    assert "10-05 10:03 ET" in out["failed"], out["failed"]
    assert "unknown" in out["unknown"] and "mystery" in out["unknown"], out["unknown"]
    assert "close requested" not in out["unknown"] and "Sell sent" not in out["unknown"]


def test_a_failed_pending_sell_read_said_no_pending_sell(tmp_path):
    """`/api/positions` read the pending-Sell table with `{}` on a failed read, so a table that could
    not be read drew no chip and an offered Sell button: "no Sell is pending", said on no evidence."""
    row, _now, occ = _sell_rows(tmp_path, drop_table=True)
    assert row["manual_close_pending"] is None, "an unreadable table was read as 'nothing pending'"
    assert row["manual_close_state"] == "unknown"
    assert "could not be read" in row["manual_close_detail"]
    chip = _run(tmp_path, f"__out=manualClosePendingChip({js({'symbol': occ, **row})}, true);")
    assert "could not be read" in chip, chip


# ------------------------------------------------------------------ PAPER-4
def test_the_account_panel_said_800_for_a_1000_dollar_cap(tmp_path):
    """The Account row "Trading base -> per-trade cap" is the shared proposers' cap ($800 on a $2,000
    float). `long_term` buys up to its own `long_term_max_cost_per_contract` ($1,000) inside its own
    $2,000 envelope, and the panel never said so."""
    from tests.test_manual_close_api_endpoints import _state, _with_request

    conn, _row = _with_request(tmp_path)
    state = _state(conn)
    state.config = {**state.config, "long_term_enabled": True, "long_term_max_cost_per_contract": 1000.0,
                    "long_term_capital_dollars": 2000.0, "max_position_fraction": 0.4}
    body = TestClient(create_app(state)).get("/api/account").json()
    cap = body["long_term_cap"]
    assert cap == {"enabled": True, "per_contract": 1000.0, "envelope": 2000.0}, cap
    state.config = {**state.config, "long_term_max_cost_per_contract": "soon"}
    unread = TestClient(create_app(state)).get("/api/account").json()
    assert unread["long_term_cap"] is None, "an unreadable cap was served as a number"
    drawn = _run(tmp_path, f"""
renderAccount({js({**body, "available": True})});
const a=__els['account'].innerHTML;
renderAccount({js({**unread, "available": True})});
__out={{a, unread: __els['account'].innerHTML}};
""")
    assert "long_term per-contract cap" in drawn["a"]
    assert "$1,000.00" in drawn["a"].split("long_term per-contract cap")[1].split("</dd>")[0]
    assert "envelope $2,000.00" in drawn["a"]
    assert "long_term per-contract cap" in drawn["unread"] and "not available" in drawn["unread"]


# ------------------------------------------------------------------ UI-N18
def test_the_chart_factor_was_drawn_as_a_percent(tmp_path):
    """The chart factor is a multiplier (1.05 = x1.05 on the product), not a share; "105%" read as a
    probability above certainty."""
    blockers = {"factors": [{"name": "chart", "value": 1.05, "why": "w"},
                            {"name": "news", "value": 0.10, "why": "n"}],
                "binding_factor": "news", "current_best": 0.1, "threshold": 0.33, "market_open": True}
    out = _run(tmp_path, f"renderBlockers({js(blockers)}); __out=__els['blockers'].innerHTML;")
    assert "x1.05" in out and "105%" not in out
    assert "10%" in out, "an ordinary factor lost its percent"


def test_the_changes_column_was_clipped_and_the_link_was_default_blue(tmp_path):
    box = {"tier": "shadow", "last_trade_at": None, "summary": {}, "open": [], "all": {"wins": [], "losses": []},
           "trend": None, "potential": None}
    out = _run(tmp_path, f"__out=strategyBoxHtml('opening_drive', {js(box)}, null, null);")
    assert "grid-template-columns:1fr 150px" not in out, "the Changes column is still fixed at 150 px"
    assert "minmax(150px" in out
    assert "overflow-wrap:anywhere" in out, "a long change text can still overflow its column"
    link = out[out.index("<a data-tab"):].split(">", 1)[0]
    assert "color:var(--accent)" in link, "the LLM Console link is still the browser's default blue"


# ------------------------------------------------------------------ UI-N25
def test_a_slow_refresh_read_as_page_not_current(tmp_path):
    """A refresh in flight for over 20 s (the API is slow) drew the strip item "PAGE NOT CURRENT", the
    words for a page that has STOPPED. While it is still waiting inside its budget it says it is slow."""
    out = _run(tmp_path, """
const now=Date.now();
lastOk=now-25000; refreshing=true; refreshStarted=now-24000;
watchRefresh(now);
const slow={head: stripWatch.head, text: stripWatch.text, cls: stripWatch.cls};
refreshing=false; refreshEnded=now-5000; lastFail="a panel failed to draw";
watchRefresh(now);
const failed={head: stripWatch.head, cls: stripWatch.cls};
refreshEnded=0;
watchRefresh(now);
__out={slow, failed, stopped: {head: stripWatch.head, cls: stripWatch.cls}};
""")
    assert out["slow"]["head"] == "PAGE REFRESH SLOW", out["slow"]
    assert "waiting on the API" in out["slow"]["text"] and out["slow"]["cls"] == "warn"
    assert out["failed"]["head"] == "PAGE NOT CURRENT" and out["failed"]["cls"] == "dead"
    assert out["stopped"]["head"] == "PAGE NOT CURRENT" and out["stopped"]["cls"] == "dead"


# ------------------------------------------------------------------ UI-N17
def test_an_unparsed_reply_was_shown_as_discussion(tmp_path):
    """Two of the three paid models' replies did not parse and the board stored the raw text, which
    the console drew as the discussion: `{"": "Discussion of ...", "": "Summary of Findings"}`, `{}`."""
    day = {"market_date": "2026-11-19", "discussion": {"prior_note": None, "replies": [
        {"model_id": "m1", "text": '{"": "Discussion of opening_drive Strategy", "": "Summary of Findings"}'},
        {"model_id": "m2", "text": "{}"},
        {"model_id": "m3", "text": '{"": {"": ""}, "": {"": ""}}'},
        {"model_id": "m4", "text": "The strategy took no trade; the gate was not too strict."},
        {"model_id": "m5", "text": '{"verdict": "keep"'},       # cut off: still not prose
        {"model_id": "m6", "text": ""}]}}
    out = _run(tmp_path, f"__out=lcDayRowHtml('opening_drive', {js(day)}, false, null);")
    for model in ("m1", "m2", "m3", "m5", "m6"):
        reply = out.split(f"<b>{model}</b>")[1].split("</div>")[0]
        assert "reply did not parse" in reply, f"{model}: an unparsed reply was drawn as the discussion"
    m4 = out.split("<b>m4</b>")[1].split("</div>")[0]
    assert "The strategy took no trade" in m4 and "did not parse" not in m4, "a real reply was hidden"
    visible = re.sub(r'title="[^"]*"', "", out.split("<details>")[1])
    assert "{" not in visible and "&quot;" not in visible, f"raw JSON is still drawn as text: {visible}"


# ------------------------------------------------------------------ LEARN-1 (reader)
def test_the_learner_dropped_impaired_lessons_without_saying_so(tmp_path):
    """Page half. The writer (G4, `calibration.annotate_dropped`) puts `lessons`, `impaired` and
    `impaired_net` on every `path_performance` row; 13 of 29 long_term lessons were dropped as degraded and
    nothing on the page said so. A row from a bot that does not serve the keys says "not served"."""
    row = {"n": 10, "wins": 5, "needs": 20, "verdict": "insufficient", "net_after_costs": 12.5,
           "venue_recovered": 0, "set_aside": 0}
    lr = {"path_performance": {
        "long_term": {**row, "lessons": 29, "impaired": 13, "impaired_net": -184.0},
        "macd_rsi": {**row, "lessons": 3, "impaired": 0, "impaired_net": 0.0},
        "signal_desk": {**row, "lessons": 8, "impaired": 2, "impaired_net": None},
        "opening_drive": row}}
    out = _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)}, '/api/learning':{js(lr)}}};
await refresh();
__out=__els['learnpaths'].innerHTML;
""")

    def cell(path):
        html = out[out.index(f"<td>{path}</td>"):]
        return html[:html.index("</tr>")]

    assert "13 of 29 lessons dropped as degraded" in cell("long_term")
    assert "-$184.00" in cell("long_term"), cell("long_term")
    assert "3 lessons, none dropped as degraded" in cell("macd_rsi")
    assert "2 of 8 lessons dropped as degraded" in cell("signal_desk")
    assert "what they made is unknown" in cell("signal_desk")
    assert "not served" in cell("opening_drive") and "none dropped" not in cell("opening_drive")


# ------------------------------------------------------------------ RD20-1 (label)
def test_the_page_called_five_windows_eight_independent_trades(tmp_path):
    """Page half. The writer (G3, `trades_view._paper_block`) serves `lots` (8 overlapping real lots) beside
    `independent_n` (5 hold windows); the line said "8 independent". Both numbers are drawn, in words. A payload
    without `lots` (an older bot) keeps the old line."""
    paper = {"rows": 8, "contracts": 8, "lots": 8, "lots_wins": 3, "lots_losses": 5, "lots_net": -120.5,
             "independent_n": 5, "independent_wins": 2, "independent_losses": 3, "independent_net": -60.25,
             "verdict": "insufficient", "floor": 30, "open": 0, "unknown": 0}
    old = {k: v for k, v in paper.items() if not k.startswith("lots")}
    out = _run(tmp_path, f"__out={{new: atCountsLine('paper', {js(paper)}), old: atCountsLine('paper', {js(old)}), "
                         f"shadow: atCountsLine('shadow', {js(paper)})}};")
    assert "8 lot(s) (3 won, 5 lost, net -$120.50)" in out["new"], out["new"]
    assert "5 independent window(s) (2 won, 3 lost, net -$60.25)" in out["new"], out["new"]
    assert "insufficient: 5 of 30 independent windows" in out["new"]
    assert "8 independent" not in out["new"]
    assert "8 row(s)" in out["old"] and "5 independent \u00b7" in out["old"] and "lot(s)" not in out["old"], \
        "the old line changed for a payload without lots"
    assert "lot(s)" not in out["shadow"], "another kind was relabelled"


# ------------------------------------------------------------------ F-UI1
def test_the_fee_label_said_inferred_for_an_itemised_fee(tmp_path):
    """"Fees paid, every venue $11.43  venue rate, inferred" read as if the total were an inferred figure. The label
    describes the per-contract rate used to ESTIMATE a fee before a fill (served as `venue_fee_per_contract`);
    the total is the fee booked on each fill. Both are said. The label itself is still the server's words."""
    from tests.test_p21_page_honesty import _account

    acct = _account(fee_basis={"basis": "venue_measured", "measured": True, "label": "venue rate, inferred",
                               "note": "INFERRED", "venue_fee_per_contract": 0.02})

    def fees_cell(a):
        out = _run(tmp_path, f"renderAccount({js(a)}); __out=__els['account'].innerHTML;")
        return re.search(r">Fees paid, every venue</dt><dd[^>]*>(.*?)</dd>", out, re.S).group(1)

    cell = fees_cell(acct)
    assert "$11.43" in cell and "venue rate, inferred ($0.02 a contract)" in cell, cell
    assert "rate used to estimate a fee before a fill" in cell
    assert "this total is the fee booked on each fill" in cell
    sched = fees_cell({**acct, "fee_basis": {"basis": "published", "measured": False,
                                             "label": "published schedule only", "note": "n"}})
    assert "published schedule only" in sched and "inferred" not in sched and "a contract)" not in sched
    assert "basis label not served" in fees_cell({**acct, "fee_basis": {"basis": "x", "measured": True}})
