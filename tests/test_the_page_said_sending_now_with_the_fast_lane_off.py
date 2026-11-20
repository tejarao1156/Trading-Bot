"""N16 (20 Nov 2026), page half: the Sell click and the positions chip say what the bot will do.

**The mistake.** Until N16 the page said "Sell requested." and the chip said the bot "picks it up
on its next cycle". With the fast lane on, the loop sees the request within seconds and
offers the sale from an exit-only pass, so "next cycle" is false; with the lane off (the
``manual_close_fast_lane`` row, or a loop that did not wire the poll) "Sending now" would be
false. The route tells the page which it is: ``fast_lane`` in the Sell reply. The rows say what
happened: ``manual_close_state`` (``requested`` | ``sent`` | ``failed``), ``manual_close_at``,
``manual_close_detail`` on ``/api/positions``, and ``manual_close_recent`` on ``/api/account``
keeps a sold lot's result after the position has left the table.

Text only. No new control, form, input, route or POST (the page-wide lock tests are the proof, and
they run with the whole page); every server string goes through ``esc()``.
"""
from __future__ import annotations

import pytest

from tests.page_harness import js, run_page

SYMBOL = "TSLA261218P00355000"
ROW = {"symbol": SYMBOL, "quantity": 1, "dte": 28, "cost_basis": 915.0, "bought_at": 9.15,
       "mark": 8.95, "unrealised": -20.0, "venue": "webull", "hours_held": 1.5,
       "max_hold_hours": None, "target_price": 10.5, "target_fraction": 0.15,
       "stop_price": 7.3, "stop_fraction": 0.2, "progress": 0.1,
       "target_basis": "+15% from the $9.15 entry", "strategy": "long_term"}
REQUESTED_AT = "2026-11-20T15:41:02+00:00"
REPLY_URL = f"/api/manual_close/{SYMBOL}/request"


def _click(reply: dict | None, tmp_path) -> str:
    """Run the page's own ``lcActClick`` for a Sell button and read the status span it wrote."""
    return run_page(f"""
      __responses={{{js(REPLY_URL)}: {js(reply)}}};
      const btn={{disabled:false, getAttribute:k=>({{"data-key":{js(SYMBOL)},"data-action":"sell"}})[k]||null}};
      await lcActClick.call(btn);
      __out=__els[{js("lc-status-" + SYMBOL)}].textContent;
    """, tmp_path=tmp_path)


def _chip(tmp_path, row_extra: dict, *, acct=None, st=None, click_reply=None, pos=True) -> str:
    """The positions table after an optional Sell click this page life."""
    click = ""
    if click_reply is not None:
        click = f"""
      __responses={{{js(REPLY_URL)}: {js(click_reply)}}};
      await lcActClick.call({{disabled:false,
        getAttribute:k=>({{"data-key":{js(SYMBOL)},"data-action":"sell"}})[k]||null}});"""
    rows = [{**ROW, **row_extra}] if pos else []
    return run_page(f"""{click}
      renderPositions({js(rows)}, {js(acct if acct is not None else {"available": True})}, null, null,
                      {js(st)});
      __out=__els["positions"].innerHTML;
    """, tmp_path=tmp_path)


def _text(markup: str) -> str:
    import html as htmllib
    import re
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


# ------------------------------------------------------------------------------ the click
def test_the_page_said_sending_now_with_the_fast_lane_off(tmp_path):
    """``fast_lane`` false: the request waits for the next cycle and the page must say so. True:
    "Sending now (fast lane)": the pass can still fail (no fresh read), so the page never says it is
    selling (P9). Absent (an older server): neither claim."""
    off = _click({"resolved": True, "fast_lane": False}, tmp_path)
    assert "queued for the next cycle" in off, off
    assert "Sending now" not in off, "the fast lane is off and the page said it was sending now"

    on = _click({"resolved": True, "fast_lane": True}, tmp_path)
    assert "Sending now (fast lane)" in on, on
    assert "Selling now" not in on, "the pass can fail: the page may not say it is selling"
    assert "next cycle" not in on, "the fast lane is on and the page said the sale waits a cycle"

    unknown = _click({"resolved": True}, tmp_path)
    assert unknown == "Sell requested.", unknown


def test_the_click_promised_a_second_the_loop_cannot_promise(tmp_path):
    """Verifier note 2: the plan's estimate is 5-7 s to the sale (Q13: p50 at most 6 s, max at most
    12 s, measured Friday), and a click during a tick waits for the tick. G-spy's own detail says
    'within seconds'. The click answer says no more than that."""
    on = _click({"resolved": True, "fast_lane": True}, tmp_path)
    assert "within seconds" in on, on
    assert "about a second" not in on and "within a second" not in on, on


def test_the_click_answer_ignored_a_closed_market(tmp_path):
    """The chip said the market was closed; the click answer, which reads the page's own
    ``paint``-set market flag, was untested. A Sell clicked after 16:00 waits for the open: the
    answer must not say 'Sending now'."""
    from tests import ui3_support as S
    from tests.ui7_support import status

    def answer(market_open: bool) -> str:
        routes = S.routes(**{"/api/status": status(market_open=market_open)})
        routes[REPLY_URL] = {"resolved": True, "fast_lane": True}
        return run_page(f"""
          __responses={js(routes)};
          await refresh();
          await lcActClick.call({{disabled:false,
            getAttribute:k=>({{"data-key":{js(SYMBOL)},"data-action":"sell"}})[k]||null}});
          __out=__els[{js("lc-status-" + SYMBOL)}].textContent;
        """, tmp_path=tmp_path)

    closed = answer(False)
    assert closed == "Sell requested. The market is closed. It sells at the next open.", closed
    assert answer(True).startswith("Sending now (fast lane)"), "an open market lost the lane words"


def test_a_refused_sell_still_said_why(tmp_path):
    assert _click({"resolved": False, "note": "manual close is off on this profile"},
                  tmp_path) == "manual close is off on this profile"
    assert _click({"resolved": False}, tmp_path) == "refused"


def test_a_hostile_note_in_the_sell_reply_stayed_text(tmp_path):
    """The click answer is assigned with ``textContent`` (never parsed); the lock test pins that."""
    note = "<img src=x onerror=alert(1)>"
    assert _click({"resolved": False, "note": note}, tmp_path) == note


# ------------------------------------------------------------------------- the chip, by state
def test_the_chip_said_the_lane_the_last_click_was_told(tmp_path):
    row = {"manual_close_pending": True, "manual_close_state": "requested",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": None}
    off = _text(_chip(tmp_path, row, click_reply={"resolved": True, "fast_lane": False}))
    assert "close requested" in off and "queued for the next cycle" in off, off
    assert "Sending now" not in off
    on = _text(_chip(tmp_path, row, click_reply={"resolved": True, "fast_lane": True}))
    assert "Sending now (fast lane)" in on and "queued for the next cycle" not in on, on
    assert "Selling now" not in on
    # A page loaded after the click has no reply to read: it claims neither.
    neutral = _text(_chip(tmp_path, row))
    assert "close requested" in neutral
    assert "Sending now" not in neutral and "queued for the next cycle" not in neutral, neutral


def test_the_sell_status_text_still_said_next_cycle(tmp_path):
    """An older server serves ``manual_close_pending`` and no state: the chip must not keep
    promising 'the next cycle' (false with the fast lane on)."""
    html = _chip(tmp_path, {"manual_close_pending": True})
    assert "close requested" in html
    assert "picks it up on its next cycle" not in html, "the old chip title survived N16"
    assert "next cycle" not in _text(html)


def test_a_sent_request_was_shown_as_still_pending(tmp_path):
    row = {"manual_close_pending": True, "manual_close_state": "sent",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": "offered at $8.60; not filled (cancelled)"}
    text = _text(_chip(tmp_path, row))
    assert "Sell sent (clicked 11-20 10:41 ET). offered at $8.60; not filled (cancelled)" in text, text
    assert "11-20 10:41 ET" in text, "the click time is drawn in Eastern time, with its date"
    blank = _text(_chip(tmp_path, {**row, "manual_close_detail": None}))
    assert "Sell sent (clicked 11-20 10:41 ET). No fill is recorded yet." in blank, blank


def test_a_partial_fill_sale_was_called_not_filled_yet(tmp_path):
    """P3: the chip opened every ``sent`` with 'not filled yet; the bot offers it again' and then
    appended the engine's words, so a partial fill read 'not filled yet ... 1 of 2 sold'."""
    row = {"manual_close_pending": True, "manual_close_state": "sent",
           "manual_close_at": REQUESTED_AT,
           "manual_close_detail": "1 of 2 sold; the rest is still open (offered at $8.60)"}
    text = _text(_chip(tmp_path, row))
    assert "1 of 2 sold; the rest is still open (offered at $8.60)" in text, text
    assert "not filled yet" not in text and "offers it again" not in text, text


def test_a_failed_request_promised_the_next_cycle_would_sell_it(tmp_path):
    """P2: ``failed`` is "nothing went, or the venue refused": the frame 'The next cycle sells it'
    is true for one reason only. The chip says what is known and promises nothing."""
    row = {"manual_close_pending": True, "manual_close_state": "failed",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": "no fresh read of the contract"}
    text = _text(_chip(tmp_path, row))
    assert "Not sold: no fresh read of the contract." in text, text
    assert "next cycle sells it" not in text and "Not sent" not in text, text
    blank = _text(_chip(tmp_path, {**row, "manual_close_detail": None}))
    assert "Not sold: no reason was given." in blank, blank
    assert "next cycle sells it" not in blank


def test_an_outcome_unknown_sale_read_as_a_plain_failure(tmp_path):
    """P2: an order may exist when the submit raised; the engine will not send a second one. The
    chip must say so, must not promise a sale, and must not double the full stop."""
    row = {"manual_close_pending": True, "manual_close_state": "failed",
           "manual_close_at": REQUESTED_AT,
           "manual_close_detail": "submit failed: ReadTimeout; outcome unknown."}
    text = _text(_chip(tmp_path, row))
    assert "Not sold: submit failed: ReadTimeout; outcome unknown." in text, text
    assert ".." not in text, "the engine's own full stop was doubled"
    assert "An order may exist at the venue; check the positions list." in text, text
    assert "next cycle sells it" not in text


COID = "9f3a1c5e7b2d4086a1c3e5f70912b4d6"          # 32 hex characters: the adapter's client_order_id shape
WARNING = "An order may exist at the venue; check the positions list."

# Every text below is copied from the source that writes it (``engine.py`` ``_run_exits`` and the
# retry path, ``broker/webull.py`` ``submit``), word for word, with the variable parts filled in.
ORDER_MAY_EXIST = [
    # webull.py: the place, every poll and the cancel all failed
    f"submit failed: BrokerError: webull: order {COID} was sent and its outcome is unknown "
    "(cause: ReadTimeout: HTTPSConnectionPool(host='api.webull.com', port=443): Read timed out.)",
    # webull.py: a decision whose fate was never established is asked again
    f"submit failed: BrokerError: webull: order {COID} may still be live at the venue and its "
    "state cannot be read; refusing to place a second order for this decision",
    # webull.py: the venue's own record settled a lost order as filled
    f"submit failed: BrokerError: webull: order {COID} was lost by this process and the venue's "
    "own record settled it as FILLED with 1 of 1 filled. Its fills reach the book through reconcile",
    # engine.py: a raw exception out of the submit
    "submit failed: ReadTimeout: HTTPSConnectionPool(host='api.webull.com', port=443): Read timed out.",
    # engine.py, the retry path prefixes the same words
    f"RETRY 1 submit failed: BrokerError: webull: order {COID} may still be live at the venue and "
    "its state cannot be read; refusing to place a second order for this decision",
    # engine.py: a VenueMismatch after the order was placed
    "submitted and NOT booked: the fill named webull and the position is held at simulator",
    "RETRY 2 submitted and NOT booked: the fill named webull and the position is held at simulator",
    # engine.py: the next pass, while an earlier exit's outcome is unknown
    "NOT SENT: an earlier exit on this contract raised at submit and its outcome is unknown, and the "
    "venue still shows a sell resting on it; no second sell is sent beside one that may still be live",
    "RETRY 1 not sent: the venue's open orders could not be read; no second sell is sent beside one "
    "that may still be live",
]
PLAIN_REFUSALS = [
    # webull.py: nothing was sent, said so
    "submit failed: BrokerError: webull: 3.2s left in the cycle is not enough to place an order and "
    "still cancel it; nothing was sent",
    "REFUSED: BOOK SHORT; this bot only sells to close",
    "REFUSED: held at simulator, this process is wired to webull",
    "REFUSED by the venue: insufficient buying power",
    "NOT SENT: the venue returned an order this book already holds (TB1); the position is still open "
    "and the exit is re-proposed next cycle",
    "no fresh read: no usable read of the contract",
    "dry run",
]


@pytest.mark.parametrize("words", ORDER_MAY_EXIST)
def test_the_chip_missed_that_an_order_may_exist(tmp_path, words):
    """The warning appeared only for the words 'outcome unknown', which neither the engine nor the
    Webull adapter writes ('its outcome is unknown', 'may still be live at the venue and its state
    cannot be read', 'submit failed', 'submitted and NOT booked'). Each real text where an order may
    exist must carry it, and the engine's own words are shown as served."""
    row = {"manual_close_pending": True, "manual_close_state": "failed",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": words}
    text = _text(_chip(tmp_path, row))
    assert WARNING in text, text
    assert "next cycle sells it" not in text


@pytest.mark.parametrize("words", PLAIN_REFUSALS)
def test_a_plain_refusal_was_said_to_leave_an_order(tmp_path, words):
    """The other side: a refusal that sent nothing says so without the warning."""
    row = {"manual_close_pending": True, "manual_close_state": "failed",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": words}
    text = _text(_chip(tmp_path, row))
    assert text.count("Not sold: ") == 1 and "order may exist" not in text, text


def test_a_venue_refusal_was_framed_as_a_sale_that_would_go_next_cycle(tmp_path):
    row = {"manual_close_pending": True, "manual_close_state": "failed",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": "REFUSED: venue mismatch"}
    text = _text(_chip(tmp_path, row))
    assert "Not sold: REFUSED: venue mismatch." in text, text
    assert "next cycle sells it" not in text and "order may exist" not in text, text


FAST = "recorded; the fast lane sends it within seconds, or the next cycle does"
SLOW = "recorded; the fast lane is off, so the next cycle sends it"


def test_a_reloaded_page_said_nothing_about_when_the_sale_would_go(tmp_path):
    """P4: the route serves ``manual_close_detail`` for a ``requested`` Sell from live state. After a
    reload, or for a request made by the CLI, the chip said only 'close requested'."""
    row = {"manual_close_pending": True, "manual_close_state": "requested",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": FAST}
    text = _text(_chip(tmp_path, row))
    assert "close requested: " + FAST in text, text
    slow = _text(_chip(tmp_path, {**row, "manual_close_detail": SLOW}))
    assert "close requested: " + SLOW in slow, slow


def test_an_old_lane_outranked_the_served_detail(tmp_path):
    """P4: a click told the page 'fast lane'; the bot then restarted with the lane off and the route
    now serves SLOW. The live detail wins; the remembered lane is only a fallback."""
    row = {"manual_close_pending": True, "manual_close_state": "requested",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": SLOW}
    text = _text(_chip(tmp_path, row, click_reply={"resolved": True, "fast_lane": True}))
    assert SLOW in text, text
    assert "Sending now" not in text and "Selling now" not in text, text


def test_a_later_request_for_the_same_contract_showed_an_old_lane(tmp_path):
    """P4: the remembered lane survived the fill, so a LATER request for the same contract (a
    re-bought OCC symbol, a CLI request) read the old lane. A repaint that shows the symbol is no
    longer pending forgets it."""
    pending = {**ROW, "manual_close_pending": True, "manual_close_state": "requested",
               "manual_close_at": REQUESTED_AT, "manual_close_detail": None}
    gone = {**ROW, "manual_close_pending": False, "manual_close_state": None}
    out = run_page(f"""
      __responses={{{js(REPLY_URL)}: {js({"resolved": True, "fast_lane": True})}}};
      await lcActClick.call({{disabled:false,
        getAttribute:k=>({{"data-key":{js(SYMBOL)},"data-action":"sell"}})[k]||null}});
      const draw=(rows)=>{{ renderPositions(rows, {{available:true}}, null, null, null);
                           return __els["positions"].innerHTML; }};
      __out={{first: draw([{js(pending)}]), between: draw([{js(gone)}]), later: draw([{js(pending)}])}};
    """, tmp_path=tmp_path)
    assert "Sending now (fast lane)" in _text(out["first"]), (
        "the click's own lane is shown while it is pending")
    later = _text(out["later"])
    assert "close requested" in later
    assert "Sending now" not in later and "Selling now" not in later, later


def test_a_hostile_requested_detail_reached_the_page_as_markup(tmp_path):
    evil = "<img src=x onerror=alert(1)>"
    row = {"manual_close_pending": True, "manual_close_state": "requested",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": evil}
    html = _chip(tmp_path, row)
    assert evil not in html and "&lt;img" in html, html


def test_the_market_was_closed_and_the_chip_said_selling_now(tmp_path):
    row = {"manual_close_pending": True, "manual_close_state": "requested",
           "manual_close_at": REQUESTED_AT}
    text = _text(_chip(tmp_path, row, st={"market_open": False},
                       click_reply={"resolved": True, "fast_lane": True}))
    assert "The market is closed. It sells at the next open." in text, text
    assert "Sending now" not in text and "Selling now" not in text


def test_a_hostile_detail_reached_the_page_as_markup(tmp_path):
    evil = "<img src=x onerror=alert(1)>"
    row = {"manual_close_pending": True, "manual_close_state": "failed",
           "manual_close_at": REQUESTED_AT, "manual_close_detail": evil}
    html = _chip(tmp_path, row)
    assert evil not in html and "&lt;img" in html, html


def test_no_pending_request_drew_no_chip_and_kept_the_button(tmp_path):
    html = _chip(tmp_path, {"manual_close_pending": False, "manual_close_state": None})
    assert "close requested" not in html and "Not sent" not in html and "Sell sent" not in html
    assert 'data-action="sell"' in html, "the Sell button must stay while nothing is pending"
    pending = _chip(tmp_path, {"manual_close_pending": True, "manual_close_state": "requested"})
    assert 'data-action="sell"' not in pending, "the button and the chip must never both show"


# ------------------------------------------------------------------- filled, after the lot left
RECENT = [{"symbol": SYMBOL, "state": "filled", "requested_at": REQUESTED_AT,
           "applied_at": "2026-11-20T15:41:43+00:00", "applied_price": 9.05, "seconds_to_fill": 41.0}]


def test_the_sell_state_vanished_with_the_position(tmp_path):
    """The position row is gone once the lot is sold, so 'filled' can only come from
    ``manual_close_recent`` on ``/api/account``."""
    html = _chip(tmp_path, {}, acct={"available": True, "manual_close_recent": RECENT}, pos=False)
    text = _text(html)
    assert "Nothing is open right now." in text
    assert "Recorded as sold at $9.05, 41 s after your click" in text, text
    assert "11-20 10:41 ET" in text, "the fill time is Eastern, with its date"


def test_recent_sells_were_drawn_beside_open_positions_too(tmp_path):
    html = _chip(tmp_path, {}, acct={"available": True, "manual_close_recent": RECENT})
    assert "Recorded as sold at $9.05, 41 s after your click" in _text(html)


def test_a_fill_with_no_seconds_was_drawn_with_an_invented_delay(tmp_path):
    recent = [{**RECENT[0], "seconds_to_fill": None, "requested_at": None}]
    text = _text(_chip(tmp_path, {}, acct={"available": True, "manual_close_recent": recent}, pos=False))
    assert "Recorded as sold at $9.05" in text and "after your click" not in text, text


def test_the_page_computed_a_fill_delay_from_the_cycles_clock(tmp_path):
    """Join risk (verifier note 3): ``applied_at`` is the resolving CYCLE's clock, not the sale, so a
    delay taken from ``applied_at - requested_at`` is a delay from a different instant. G-spy serves
    ``seconds_to_fill`` from the real fill row, or null when it is unknown: the page prints 'N s after
    your click' from that field only, never from the two stamps."""
    recent = [{**RECENT[0], "seconds_to_fill": None, "filled_at": None,
               "requested_at": "2026-11-20T15:41:02+00:00", "applied_at": "2026-11-20T15:41:05+00:00"}]
    text = _text(_chip(tmp_path, {}, acct={"available": True, "manual_close_recent": recent}, pos=False))
    assert "3 s after your click" not in text and "after your click" not in text, text
    assert "Recorded as sold at $9.05" in text and "(recorded 11-20 10:41 ET)" in text, text
    served = [{**recent[0], "seconds_to_fill": 25.0}]
    text = _text(_chip(tmp_path, {}, acct={"available": True, "manual_close_recent": served}, pos=False))
    assert "25 s after your click" in text, "a served seconds_to_fill is drawn as served"


def test_the_sale_time_was_drawn_from_the_cycles_clock_when_the_fill_time_was_served(tmp_path):
    """G-spy serves ``filled_at``, the fill's own time. The stamp is the sale's when it is present
    ('filled ...') and the resolution's ('recorded ...') only when it is not."""
    recent = [{**RECENT[0], "filled_at": "2026-11-20T15:41:29+00:00",
               "applied_at": "2026-11-20T15:41:43+00:00", "seconds_to_fill": 27.0}]
    text = _text(_chip(tmp_path, {}, acct={"available": True, "manual_close_recent": recent}, pos=False))
    assert "27 s after your click (filled 11-20 10:41 ET)" in text, text
    assert "recorded 11-20" not in text
    old_day = [{**recent[0], "filled_at": "2026-11-19T20:38:10+00:00", "seconds_to_fill": 40.0}]
    text = _text(_chip(tmp_path, {}, acct={"available": True, "manual_close_recent": old_day}, pos=False))
    assert "(filled 11-19 15:38 ET)" in text, "the sale time carries its date too"


_UNUSABLE = [None, [], "nonsense", [None], ["x"], [{"state": "filled"}],
             [{"state": "filled", "applied_price": 9.05, "seconds_to_fill": 10.0}],   # no symbol
             [{"symbol": 7, "state": "filled", "applied_price": 9.05}]]                # symbol not text


@pytest.mark.parametrize("recent", _UNUSABLE)
def test_an_unusable_recent_list_drew_nothing_or_failed(tmp_path, recent):
    acct = {"available": True}
    if recent is not None:
        acct["manual_close_recent"] = recent
    text = _text(_chip(tmp_path, {}, acct=acct, pos=False))
    assert text == "Nothing is open right now.", text
    assert "Recorded as sold" not in text and "null" not in text


def test_requested_and_cancelled_recent_entries_were_drawn(tmp_path):
    """G-spy also serves ``requested`` (the row on the lot says it) and ``cancelled``; the sold-lot
    list draws neither, and nothing in their place ('null', an empty row)."""
    recent = [{**RECENT[0], "state": "requested", "applied_at": None, "applied_price": None,
               "seconds_to_fill": None, "filled_at": None},
              {**RECENT[0], "state": "cancelled", "applied_at": None, "applied_price": None,
               "seconds_to_fill": None, "filled_at": None},
              {**RECENT[0], "state": None}, {**RECENT[0], "state": "something-new"}]
    html = _chip(tmp_path, {}, acct={"available": True, "manual_close_recent": recent}, pos=False)
    assert _text(html) == "Nothing is open right now.", _text(html)
    assert html.count('class="muted" style="font-size:10.5px"') == 0, "an extra row was drawn"
    mixed = _chip(tmp_path, {}, acct={"available": True, "manual_close_recent": recent + RECENT}, pos=False)
    assert mixed.count('class="muted" style="font-size:10.5px"') == 1, "only the filled entry is a row"
    assert _text(mixed).count("Recorded as sold") == 1


def test_a_hostile_recent_symbol_reached_the_page_as_markup(tmp_path):
    evil = "<img src=x onerror=alert(1)>"
    recent = [{**RECENT[0], "symbol": evil}]
    html = _chip(tmp_path, {}, acct={"available": True, "manual_close_recent": recent}, pos=False)
    assert evil not in html


def test_the_n16_text_added_no_control_route_or_post():
    """The promise, named: the pinned lock test is the proof and runs with the page."""
    from tests.test_dashboard_render import INDEX
    from tests.test_no_control_exists_anywhere_on_the_page import violations

    assert violations(INDEX.read_text(encoding="utf-8")) == []


# ------------------------------------------------------------- P1: a list that spans days is dated
def test_yesterdays_sale_read_the_next_morning_had_no_date(tmp_path):
    """``manual_close_recent`` covers the last 24 hours, so a sale from 15:38 ET yesterday read at
    10:00 today must carry its date (CLAUDE.md 1 and 7). It printed ``(15:38:10 ET)`` with none and
    read as today's sale."""
    recent = [{**RECENT[0], "requested_at": "2026-11-19T20:37:30+00:00",
               "applied_at": "2026-11-19T20:38:10+00:00", "seconds_to_fill": 40.0}]
    text = _text(_chip(tmp_path, {}, acct={"available": True, "manual_close_recent": recent}, pos=False))
    assert "11-19 15:38 ET" in text, text
    assert "15:38:10 ET" not in text, "a bare time on a 24-hour list reads as today"


def test_a_request_waiting_overnight_showed_a_bare_clock_time(tmp_path):
    """A click at 16:20 ET waits for the open: the next morning its chip and its title must say
    which day it was clicked."""
    row = {"manual_close_pending": True, "manual_close_state": "sent",
           "manual_close_at": "2026-11-19T21:20:00+00:00", "manual_close_detail": None}
    html = _chip(tmp_path, row)
    assert "11-19 16:20 ET" in _text(html), _text(html)
    assert "16:20:00 ET" not in html
    waiting = _chip(tmp_path, {**row, "manual_close_state": "requested"})
    assert "requested for this contract at 11-19 16:20 ET" in waiting, waiting
    assert "16:20:00 ET" not in waiting
