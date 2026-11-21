"""Night build 20-21 Nov 2026, group G1 PAGE: the page said something false.

Each test runs the SERVED script in node (tests/page_harness.py) and asserts on
what it drew. None greps the page for a substring (see page_harness.py).
Every payload below is built by hand from the shape the API serves today;
where a text is written by the API, the test imports it from the API.
"""
import re

from tests.page_harness import js, run_page

MINUS = "\N{MINUS SIGN}"       # the page draws its minus as U+2212


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ------------------------------------------------------------------ UI-N1
def _lab_book(**kw):
    book = {"book": "b1", "trades": 12, "net": -1683.0, "open_positions": 0,
            "equity": 3317.0, "verdict": "review", "ready": False,
            "signal": "conviction", "why": ""}
    book.update(kw)
    return book


def test_a_losing_lab_book_net_was_shown_without_its_minus_sign(tmp_path):
    payload = {"books": [_lab_book(), _lab_book(book="b2", net=1523.69),
                         _lab_book(book="b3", net=0.0, trades=0)],
               "cycles": 5, "n_trials": 27}
    out = _run(tmp_path, f"""
renderLab({js(payload)}, null, null);
__out=__els['lab'].innerHTML;
""")
    assert "-$1,683.00" in out, "a book that lost $1,683 was drawn as $1,683"
    assert "+$1,523.69" in out, "a gain lost its plus sign"
    assert "+$0.00" not in out, "a flat book was drawn as a gain"


# ------------------------------------------------------------------ UIS-1
def _held_row(**kw):
    row = {"symbol": "TSLA261218P00300000", "quantity": 1, "dte": 28,
           "cost_basis": 500.0, "bought_at": 5.0, "mark": 5.1, "unrealised": 10.0,
           "venue": "webull", "hours_held": 1.5, "max_hold_hours": None,
           "target_price": 5.75, "target_fraction": 0.15, "stop_price": 4.0,
           "stop_fraction": 0.2, "progress": 0.1, "strategy": "long_term",
           "target_basis": "+15% from the $5.00 entry"}
    row.update(kw)
    return row


def _draw_positions(tmp_path, rows, *, acct="{available:true}", st="null", mk="null",
                    fr="null"):
    return _run(tmp_path, f"""
renderPositions({js(rows)}, {acct}, {mk}, {fr}, {st});
__out=__els["positions"].innerHTML;
""")


def test_the_stop_cell_said_plus_twenty_percent(tmp_path):
    out = _draw_positions(tmp_path, [_held_row()])
    stop_cell = out.split('<td class="neg">')[1].split("</td>")[0]
    assert "20%" in stop_cell
    assert "+20%" not in stop_cell, "a stop 20% BELOW the price paid was drawn as +20%"
    assert MINUS + "20%" in stop_cell or "-20%" in stop_cell


def test_a_mark_past_the_target_said_minus_dollars_to_go(tmp_path):
    out = _draw_positions(tmp_path, [_held_row(mark=5.96)])
    assert "-$0.21 to go" not in out and MINUS + "$0.21 to go" not in out, \
        "a mark above the target was drawn as a negative distance still to go"
    assert "past the target by $0.21" in out
    below = _draw_positions(tmp_path, [_held_row(mark=5.50)])
    assert "$0.25 to go" in below, "a mark below the target lost its distance"


# ------------------------------------------------------------------ UI-N2
MACD_LAST = {"bar_ts": "2026-11-20T15:55:00-05:00", "closes_at": "2026-11-20T16:00:00-05:00",
             "status": "out-of-window", "side": None,
             "reason": "the session is over: the last bar closed at 16:00"}


def test_the_potential_line_printed_raw_json(tmp_path):
    out = _run(tmp_path, f"""
__out={{obj: potentialLineHtml({js(MACD_LAST)}),
       row: potentialLineHtml({js({"symbol": "TSLA261218P00300000", "direction": "bearish",
                                   "confidence": 0.21, "carried_by": "opening_drive",
                                   "action": "hold", "blockers": ["below the bar"]})}),
       arr: potentialLineHtml([{{"unknown_key": 1}}]),
       other: potentialLineHtml({{"a": 1, "b": [2]}})}};
""")
    for name, html in out.items():
        assert "{" not in html and "&quot;" not in html, \
            f"{name}: raw JSON in the Potential line: {html}"
    assert "bar_ts" not in out["obj"] and "closes_at" not in out["obj"]
    assert "outside the entry window" in out["obj"] and "the session is over" in out["obj"], out["obj"]
    assert "$300 put 12/18" in out["row"] and "21%" in out["row"], out["row"]


# ------------------------------------------------------------------ UI-N3
SEP_PUT = "TSLA261218P00300000"      # a 300 put expiring 12/18
JAN_PUT = "TSLA270115P00300000"      # a 300 put expiring 01/15: the same last nine characters


def test_two_contracts_with_one_strike_looked_identical_in_the_webull_table(tmp_path):
    leg = {"side": "buy", "quantity": 1, "limit": 5.0, "fill": 5.0, "fees": 0.02,
           "status": "filled", "venue_order_id": "o1"}
    w = {"venue": "webull", "connection": "connected", "mandate": {"capital": 1000},
         "positions": [{"symbol": SEP_PUT, "quantity": 1, "entry": 5.0, "mark": 5.1,
                        "cost_basis": 500.0, "unrealised": 10.0},
                       {"symbol": JAN_PUT, "quantity": 1, "entry": 6.0, "mark": 6.1,
                        "cost_basis": 600.0, "unrealised": 10.0}],
         "trades": [{"symbol": SEP_PUT, "entry": leg, "exit": {**leg, "side": "sell"},
                     "net": 3.0, "closed_by": "target"},
                    {"symbol": JAN_PUT, "entry": leg, "exit": {**leg, "side": "sell"},
                     "net": -3.0, "closed_by": "stop"}]}
    out = _run(tmp_path, f"""
renderWebull({js(w)});
__out={{pos: __els['webullpos'].innerHTML, trades: __els['webulltrades'].innerHTML}};
""")
    for name, html in out.items():
        assert "$300 put 12/18" in html and "$300 put 01/15" in html, (
            f"{name}: two different contracts read alike: {html[:400]}")
        assert f'title="{SEP_PUT}"' in html and f'title="{JAN_PUT}"' in html, (
            f"{name}: the full contract symbol is gone from the cell")
        assert "P00300000</td>" not in html, f"{name}: still the last nine characters"


def test_the_protection_table_read_nine_characters_of_the_contract(tmp_path):
    row = {"symbol": JAN_PUT, "quantity_held": 1, "state": "working", "venue": "webull",
           "stop_price": 4.0, "limit_price": 3.9, "quantity": 1}
    out = _run(tmp_path, f"__out=protectionCells({js(row)});")
    assert "$300 put 01/15" in out and f'title="{JAN_PUT}"' in out


# ------------------------------------------------------- UI-N4 and UI-N20
def _trip(day, net, *, counted=True, artifact=None, symbol="TSLA261218P00300000"):
    return {"occ_symbol": symbol, "closed_at": f"2026-{day}T15:40:00-05:00", "net": net,
            "artifact": artifact, "counted": counted,
            "why_sold": {"reason": "stop", "detail": ""}}


def test_the_losing_trade_list_hid_the_recent_losses(tmp_path):
    """/api/trades answers NEWEST first; the list reversed it, so a 220 px box opened on
    September and the 18 and 19 Nov losses sat 50 rows down."""
    served = {"available": True,
              "trades": [_trip("11-19", -190.13), _trip("11-18", -250.13),
                         _trip("09-14", -5.0)]}
    out = _run(tmp_path, f"""
renderPaperStats({js(served)}, null, null);
__out=__els['paper-losers'].innerHTML;
""")
    assert out.index("11-19") < out.index("11-18") < out.index("09-14"), \
        "the losing-trade list is not newest first"


def test_the_at_a_glance_count_included_the_simulator_trade(tmp_path):
    """The header counted 96 closed trades and this panel 97: the one simulated round trip
    (`counted` false, held apart by the mandate) was in its count."""
    served = {"available": True,
              "trades": [_trip("11-19", 40.0), _trip("11-18", -250.13),
                         _trip("11-17", -65.08, counted=False)]}
    out = _run(tmp_path, f"""
renderPaperStats({js(served)}, null, null);
__out={{box: __els['paper-stats'].innerHTML, tag: __els['t-paper-stats'].textContent,
       losers: __els['paper-losers'].innerHTML}};
""")
    assert "<dt>Trades" in out["box"] and "<dd>2</dd>" in out["box"], out["box"]
    assert "<dd>3</dd>" not in out["box"]
    assert out["tag"].startswith("2 closed round trips")
    assert "1 simulated round trip" in out["box"], "the held-apart trade was not named"
    assert "11-17" not in out["losers"], "a simulated loss was listed as this account's"
    assert "all strategies" in out["box"], "the totals do not say whose trades they count"


# ------------------------------------------------------------------ UI-N5
BLOCKERS = {"factors": [{"name": "news", "value": 0.10, "why": "best story 10%"},
                        {"name": "data", "value": 0.9, "why": "chain fresh"}],
            "binding_factor": "news", "verdict": "news is the weakest factor",
            "current_best": 0.10, "threshold": 0.33, "market_open": False}


def test_the_blockers_panel_said_news_was_binding_after_the_close(tmp_path):
    out = _run(tmp_path, f"""
renderBlockers({js(BLOCKERS)});
const closed={{html: __els['blockers'].innerHTML, tag: __els['t-block'].textContent}};
renderBlockers({js({**BLOCKERS, "market_open": True})});
const open_={{html: __els['blockers'].innerHTML, tag: __els['t-block'].textContent}};
renderBlockers({js({**BLOCKERS, "market_open": None})});
__out={{closed, open_, unknown: {{html: __els['blockers'].innerHTML}}}};
""")
    assert "Market closed" in out["closed"]["html"], "the closed market was not said"
    assert "Binding now" not in out["closed"]["html"], \
        "after the close the panel still read as a live funnel"
    assert "last reading of the session" in out["closed"]["html"]
    assert out["closed"]["tag"].startswith("market closed"), out["closed"]["tag"]
    assert "Binding now" in out["open_"]["html"] and out["open_"]["tag"] == "10% of 33% needed"
    assert "Binding now" in out["unknown"]["html"] and "Market closed" not in out["unknown"]["html"], \
        "an unknown market state was read as closed"


# ------------------------------------------------------------------ UI-N14
def test_the_realised_label_did_not_say_gross(tmp_path):
    """`book.realised_pnl` is before fees (the Account panel's own row says so); the Webull box
    called it plain "Realised" beside "Fees paid", and the two panels read $1,292.00 and
    $1,280.57 for the same book."""
    out = _run(tmp_path, """
renderWebull({venue:'webull', connection:'connected', positions:[], trades:[],
  mandate:{capital:1000, realised:1292.0, fees_paid:11.43}});
__out=__els['webullmandate'].innerHTML;
""")
    row = out[out.index("Realised"):]
    row = row[:row.index("</dt>")]
    assert "before fees" in row, row
    assert "whole book" in row, "the earlier scope wording was lost"


def test_the_correction_row_said_zero_dollars_on_one_held_contract_with_nothing_held(tmp_path):
    fresh = {"book_age_s": 60, "book_age_is_measured": True, "marks": [],
             "shifted_count": 0, "largest_divergence_dollars": 0.0,
             "correction_available": True}
    out = _run(tmp_path, f"""
__out={{none: freshSummary({js(fresh)}),
       some: freshSummary({js({**fresh, "shifted_count": 2, "largest_divergence_dollars": 0.4})})}};
""")
    assert "$0.00 on one held contract" not in out["none"], \
        "a correction that moved no mark was drawn as a $0.00 correction on a held contract"
    assert "no mark was corrected" in out["none"]
    assert "$0.40 on one held contract" in out["some"]


# ------------------------------------------------------------------ UIS-2
def _account(**kw):
    acct = {"available": True, "equity": 3280.57, "cash": 1280.57, "fees_paid": 11.43,
            "realised_pnl": 1292.0, "open_positions": 2, "unpriceable": [],
            "friction_today": 10.0, "friction_budget": 50.0, "float_equity": 2000.0,
            "reserve": 1280.57}
    acct.update(kw)
    return acct


def _equity_cell(tmp_path, acct):
    out = _run(tmp_path, f"renderAccount({js(acct)}); __out=__els['account'].innerHTML;")
    return re.search(r">Equity</dt><dd[^>]*>(.*?)</dd>", out, re.S).group(1)


def test_the_equity_was_drawn_without_the_age_the_api_served(tmp_path):
    """`/api/account` serves the age of the oldest mark behind the equity and whether it is
    stale; the Equity row drew the number alone, so a four-minute-old mark read as live."""
    stale = _equity_cell(tmp_path, _account(mark_age_s=252.0, mark_stale=True,
                                            mark_source="cycle", marked_at="2026-11-20T15:56:00-05:00"))
    assert "4 min old" in stale and "stale" in stale, stale
    fresh = _equity_cell(tmp_path, _account(mark_age_s=9.0, mark_stale=False, mark_source="watch"))
    assert "9 s old" in fresh and "stale" not in fresh, fresh
    unknown = _equity_cell(tmp_path, _account(mark_age_s=None, mark_stale=True,
                                              mark_source="cycle"))
    assert "age unknown" in unknown, "an unknown mark age was drawn as nothing"
    flat = _equity_cell(tmp_path, _account(open_positions=0))
    assert "old" not in flat and "unknown" not in flat, "a flat book has no mark to date"
    unserved = _equity_cell(tmp_path, _account(open_positions=2))
    assert "mark age not served" in unserved, "an API without the field read as a fresh book"


# ------------------------------------------------------------------ UIS-4
def _home_row(**kw):
    row = {"symbol": "TSLA261218P00300000", "quantity": 1, "cost_basis": 500.0, "bought_at": 5.0,
           "mark": 8.13, "unrealised": -12.5, "hours_held": 1.0, "mark_age_s": 252.0,
           "mark_stale": True, "mark_source": "cycle", "marked_at": "2026-11-20T15:56:00-05:00"}
    row.update(kw)
    return row


def _draw_home(tmp_path, rows):
    return _run(tmp_path, f"""
renderHomePositions({js(rows)}, {{available:true}}, null, null, null);
__out={{rows: __els['homepos'].innerHTML, note: __els['homepos-note'].textContent}};
""")


def test_home_positions_drew_a_four_minute_old_mark_as_current(tmp_path):
    old = _draw_home(tmp_path, [_home_row()])
    assert "4 min old" in old["rows"], "the mark's age was not drawn on Home"
    assert 'color:var(--warn)' in old["rows"].split("4 min old")[0].rsplit("<span", 1)[1], \
        "a stale mark was not drawn as stale"
    assert "last chain price" in old["note"] and "age" in old["note"]
    live = _draw_home(tmp_path, [_home_row(mark_age_s=3.0, mark_stale=False, mark_source="watch")])
    assert "3 s old" in live["rows"] and "live" in live["rows"]
    assert "last chain price" not in live["note"], \
        "a venue quote was described as the last chain price"
    assert "venue quote" in live["note"]
    unknown = _draw_home(tmp_path, [_home_row(mark_age_s=None, mark_stale=True)])
    assert "age unknown" in unknown["rows"]
    unserved = _draw_home(tmp_path, [{k: v for k, v in _home_row().items()
                                      if not k.startswith("mark_") and k != "marked_at"}])
    assert "age not served" in unserved["rows"], "an API without the age drew an unaged mark"
    mixed = _draw_home(tmp_path, [_home_row(), _home_row(mark_source="watch", mark_age_s=2.0,
                                                          mark_stale=False)])
    assert "chain price" in mixed["note"] and "venue quote" in mixed["note"]


# ------------------------------------------------------------------ UIS-12
def test_a_refused_sell_vanished_at_the_next_repaint(tmp_path):
    """The refusal words were written into a status span that the next 5 s repaint of the
    positions table recreated empty. Only an accepted request survived (as the chip)."""
    sym = "TSLA261218P00300000"
    out = _run(tmp_path, f"""
__responses['/api/manual_close/{sym}/request']={{resolved:false,
  note:"refused: manual_close_enabled is false"}};
const btn={{disabled:false, getAttribute:(k)=>({{"data-key":"{sym}","data-action":"sell"}})[k]||null}};
await lcActClick.call(btn);
const row={js(_held_row(symbol=sym))};
renderPositions([row], {{available:true}}, null, null, null);
const repaint1=__els["positions"].innerHTML;
const realNow=Date.now;
Date.now=()=>realNow()+61000;
renderPositions([row], {{available:true}}, null, null, null);
const repaint2=__els["positions"].innerHTML;
Date.now=realNow;
// a lot that has left the table forgets the words
renderPositions([], {{available:true}}, null, null, null);
renderPositions([row], {{available:true}}, null, null, null);
__out={{repaint1, repaint2, afterGone: __els["positions"].innerHTML}};
""")
    assert "refused: manual_close_enabled is false" in out["repaint1"], \
        "a refused Sell's words were gone at the next repaint"
    assert 'id="lc-status-' + sym + '"' in out["repaint1"]
    assert "manual_close_enabled" not in out["repaint2"], "the refusal stayed past 60 s"
    assert "manual_close_enabled" not in out["afterGone"], "the words outlived the row"


def test_a_sell_whose_request_failed_vanished_at_the_next_repaint(tmp_path):
    sym = "TSLA261218P00300000"
    out = _run(tmp_path, f"""
__responses['/api/manual_close/{sym}/request']=undefined;   // the fetch rejects
const btn={{disabled:false, getAttribute:(k)=>({{"data-key":"{sym}","data-action":"sell"}})[k]||null}};
await lcActClick.call(btn);
renderPositions([{js(_held_row(symbol=sym))}], {{available:true}}, null, null, null);
__out=__els["positions"].innerHTML;
""")
    assert "request failed" in out


# ------------------------------------------------------------------ UIS-5
BLOCKED_DETAIL = ("same-day sale due (inside the last 20 minutes before the close), no fresh "
                  "printed bid to sell against this cycle; held, and asked again every cycle")
HELD_READ_DETAIL = ("HELD READ: TSLA261218P00300000 has no fresh chain quote and the in-cycle "
                    "read gave nothing to sell on (api.webull.com: breaker open)")


def test_a_lot_with_no_fresh_bid_showed_no_words_on_its_row(tmp_path):
    """The engine's own words for a lot that cannot be sold (`exit_detail`) were drawn only as a
    hover title on the hours number: nothing on the row, nothing in the alert strip, and a phone
    has no hover. 18 session cycles on 20 Nov had a lot held with no way to sell it."""
    blocked = _draw_positions(tmp_path, [_held_row(exit_reason="hold", exit_detail=BLOCKED_DETAIL)])
    visible = blocked.replace('title="' + BLOCKED_DETAIL + '"', "")
    assert "no fresh printed bid" in visible, "the blocked lot's words are not on its row"
    held_read = _draw_positions(tmp_path, [_held_row(exit_reason="hold", exit_detail=HELD_READ_DETAIL)])
    assert "nothing to sell on" in held_read.replace('title="' + HELD_READ_DETAIL + '"', "")
    ordinary = _draw_positions(tmp_path, [_held_row(
        exit_reason="hold",
        exit_detail="fresh printed bid $5.10 is +2.0% of the $5.00 paid; inside the target/stop band")])
    assert "inside the target/stop band" not in ordinary.replace(
        'title="fresh printed bid $5.10 is +2.0% of the $5.00 paid; inside the target/stop band"', ""), \
        "an ordinary hold drew a warning line"
    sold = _draw_positions(tmp_path, [_held_row(exit_reason="target", exit_detail="bid at the target")])
    assert "bid at the target" in sold.replace('title="bid at the target"', ""), \
        "a lot whose exit has fired was not said to be selling"


def test_a_lot_that_cannot_be_sold_raised_nothing_in_the_alert_strip(tmp_path):
    out = _run(tmp_path, f"""
const base={{st:{{market_open:true, run_state:"live", live:true}}, dd:{{available:true}},
            wb:{{halted:false}}, mk:{{available:true}}}};
const blocked=[{js(_held_row(exit_reason="hold", exit_detail=BLOCKED_DETAIL))}];
const ok=[{js(_held_row(exit_reason="hold", exit_detail="fresh printed bid $5.10 inside the target/stop band"))}];
const heads=(pos,st)=>globalAlerts({{...base, st:{{...base.st, ...st}}, pos}}).map(a=>({{head:a.head, text:a.text||""}}));
__out={{blocked: heads(blocked,{{}}), ok: heads(ok,{{}}), closed: heads(blocked,{{market_open:false}}),
       nopos: heads(null,{{}})}};
""")
    strip = [a for a in out["blocked"] if a["head"] == "A HELD LOT CANNOT BE SOLD NOW"]
    assert len(strip) == 1, out["blocked"]
    assert "$300 put 12/18" in strip[0]["text"] and "no fresh printed bid" in strip[0]["text"]
    assert not [a for a in out["ok"] if a["head"] == "A HELD LOT CANNOT BE SOLD NOW"]
    assert not [a for a in out["closed"] if a["head"] == "A HELD LOT CANNOT BE SOLD NOW"], \
        "after the close every lot has no fresh bid; that is not an alert"
    assert not [a for a in out["nopos"] if a["head"] == "A HELD LOT CANNOT BE SOLD NOW"]


# ------------------------------------------------- UI-N13, UI-N22 and UI-N23
def test_a_loss_count_change_was_shown_as_a_gain(tmp_path):
    """"5L (+150%)" under a strategy box reads as a gain on five losses. The percentage is the
    change in the COUNT against the window of the same length just before, and the lists below the
    trend cover 30 days while its longest window is 28."""
    trend = {"day": {"wins": 8, "losses": 0, "win_change_pct": 100, "loss_change_pct": -100},
             "week": {"wins": 12, "losses": 5, "win_change_pct": 140, "loss_change_pct": 150},
             "two_weeks": {"wins": 1, "losses": 1, "win_change_pct": None, "loss_change_pct": None},
             "four_weeks": {"wins": 21, "losses": 8, "win_change_pct": 20, "loss_change_pct": 14}}
    out = _run(tmp_path, f"__out=trendLineHtml({js(trend)});")
    assert "(+150% vs prior 7 d)" in out and "(+140% vs prior 7 d)" in out, out
    assert "(-100% vs prior 24 h)" in out and "(+14% vs prior 28 d)" in out, out
    assert "not a return" in out, "the percentages were not said to be counts"
    assert "30 days" in out, "the 28-day window and the 30-day list were not reconciled"
    # A window with no prior period still draws no percentage, and no words for one.
    two = out[out.index("Last 14 d"):out.index("Last 28 d")]
    assert "%" not in two and "vs prior" not in two


def test_one_trade_was_shown_as_at_or_above_the_80_percent_bar(tmp_path):
    """macd_rsi had 1 live-fill trade, a win: the table read "100% ... at or above the 80% bar",
    a bar the repository judges only from 30 trades (section 5: below it a statistic is insufficient)."""
    lr = {"path_performance": {"macd_rsi": {"n": 1, "wins": 1},
                               "long_term": {"n": 40, "wins": 36},
                               "opening_drive": {"n": 30, "wins": 10}}}
    out = _run(tmp_path, f"""
renderShadowStats({js(lr)}, null, null, null);
__out=__els['shadow-stats'].innerHTML;
""")
    one = out[out.index("<td>macd_rsi</td>"):]
    one = one[:one.index("</tr>")]
    assert "at or above the 80% bar" not in one, "1 trade was judged against the bar"
    assert "insufficient" in one and "1 of 30" in one, one
    forty = out[out.index("<td>long_term</td>"):]
    assert "at or above the 80% bar" in forty[:forty.index("</tr>")], "a measured row lost its verdict"
    thirty = out[out.index("<td>opening_drive</td>"):]
    assert "below the 80% bar" in thirty[:thirty.index("</tr>")]


def test_the_shadow_footnote_said_the_tables_agree(tmp_path):
    """The footnote said this table "reads the same per-strategy grading the table below already
    shows". It does not: it counts live-venue fills per path, the block above counts modelled
    picks, and the page itself says they are two records."""
    lr = {"path_performance": {"macd_rsi": {"n": 3, "wins": 1}}}
    out = _run(tmp_path, f"""
renderShadowStats({js(lr)}, null, null, null);
__out=__els['shadow-stats'].innerHTML;
""")
    assert "reads the same per-strategy grading" not in out, "the footnote still says the tables agree"
    assert "same statistics" not in out
    assert "different records" in out and "not expected to agree" in out
