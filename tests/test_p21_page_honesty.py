"""Night build 20-21 Nov 2026, group G1 PAGE: the page said something false.

Each test runs the SERVED script in node (tests/page_harness.py) and asserts on
what it drew. None greps the page for a substring (see page_harness.py).
Every payload below is built by hand from the shape the API serves today;
where a text is written by the API, the test imports it from the API.
"""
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
