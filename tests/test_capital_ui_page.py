"""The page's half of the capital ledger: how the Trades list, the Account panel and the equity chart
DRAW what ``/api/trades`` and ``/api/account`` serve (CAPITAL-UI).

Run in node against the real script (``tests/page_harness.py``), fed payloads taken from the real
handlers over a real ledger, so a drift between what the server says and what the page reads fails
here. The page decides nothing: every balance, every word and every ordering is the server's, and
an unknown is drawn as unknown. Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import copy
import datetime as dt
import re
from pathlib import Path

from tbot.market_calendar import ET
from tests._capital_support import MONDAY_MIDDAY, SUNDAY_NOON, stored_event
from tests.page_harness import js, run_page
from tests.test_capital_ui import (
    DEPOSIT,
    MIGRATION,
    insert_events,
    served,
    small_client,
    small_ledger,
)
from tests.test_dashboard_render import INDEX, script_source
from tests.test_no_control_exists_anywhere_on_the_page import _split, violations


def node_dir(tmp_path: Path) -> Path:
    """A folder of its own for the node program, so it never meets a ledger's files."""
    path = tmp_path / "node"
    path.mkdir(parents=True, exist_ok=True)
    return path


def trades_payload(tmp_path: Path, events=()) -> dict:
    """The real answer of ``/api/trades`` over three hand-made round trips plus ``events``."""
    conn = small_ledger(tmp_path)
    insert_events(conn, events)
    client, _pf, _state = small_client(conn)
    return client.get("/api/trades").json()


def draw_trades(tmp_path: Path, payload, pl=None) -> dict:
    return run_page(f"""
      renderTrades({js(payload)}, {js(pl)});
      __out={{rows:__els['trades'].innerHTML, note:__els['tradesbalance'].textContent,
              noteColor:__els['tradesbalance'].style.color,
              head:__els['balhead'].textContent, tag:__els['t-trades'].textContent}};
    """, tmp_path=node_dir(tmp_path))


def capital_rows(html: str) -> list[str]:
    """Each ``tr.capital`` row of the drawn list, as markup."""
    return re.findall(r'<tr class="capital[^"]*".*?</tr>', html, re.S)


def cells(row: str) -> list[tuple[int, str]]:
    """The ``(colspan, text)`` of each cell of one drawn row, with the inner markup stripped."""
    out = []
    for attrs, inner in re.findall(r"<td([^>]*)>(.*?)</td>", row, re.S):
        span = re.search(r'colspan="(\d+)"', attrs)
        out.append((int(span.group(1)) if span else 1, re.sub(r"<[^>]+>", "", inner).strip()))
    return out


def uses_pnl_class(markup: str) -> bool:
    """Does any element in ``markup`` wear the winning or losing class (``pos`` / ``neg``)?"""
    return bool(re.search(r'class="[^"]*\b(pos|neg)\b', markup))


def css(selector: str) -> str:
    """The declarations of one selector in the page's stylesheet."""
    markup, _script = _split(INDEX.read_text(encoding="utf-8"))
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", markup)
    assert m, f"{selector} has no rule in the page's stylesheet"
    return m.group(1)


# =====================================================================  the Trades list
def test_a_deposit_row_was_drawn_as_a_winning_trade(tmp_path):
    """Money added is not a win. It has its own class and the green of money in, never ``pos``.

    The class a winning trade's net wears is ``pos``; the same green on a deposit would put it in the
    same column of the eye as a profit. The row must also say what it is in words.
    """
    deposit = stored_event(kind="deposit", cents=10000, recorded_at=SUNDAY_NOON)
    payload = trades_payload(tmp_path / "ledger", [deposit])
    served_row = next(e for e in payload["timeline"] if e["kind"] == "deposit")
    out = draw_trades(tmp_path, payload)
    rows = capital_rows(out["rows"])
    added = next(r for r in rows if "capital added" in r)

    assert served_row["text"] in added and served_row["text"].startswith("+ $100.00 added")
    assert f"${served_row['balance_after']:,.2f}" in added
    assert "money added" in added
    assert not uses_pnl_class(added)
    assert "var(--good)" in css("tr.capital.added td")
    assert "pos" not in css("tr.capital.added td")


def test_a_withdrawal_row_was_not_drawn_in_red(tmp_path):
    """Money taken out is RED (the operator's word), in its own class, not the loss class."""
    taken = stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON)
    out = draw_trades(tmp_path, trades_payload(tmp_path / "ledger", [taken]))
    removed = next(r for r in capital_rows(out["rows"]) if "capital removed" in r)

    assert "money taken out" in removed
    assert "\u2212 $50.00 taken out" in removed
    assert not uses_pnl_class(removed)
    assert "var(--bad)" in css("tr.capital.removed td")


def test_a_reserve_release_was_drawn_as_money_in_or_out(tmp_path):
    """A release moves money inside the account: neutral, neither the green nor the red."""
    release = stored_event(kind="reserve_release", cents=1000, recorded_at=SUNDAY_NOON)
    # Reserve is zero on this book, so the server refuses it: build the neutral tone directly.
    payload = trades_payload(tmp_path / "ledger", [])
    payload["timeline"].insert(0, {
        "kind": "reserve_release", "at": "2026-10-04T12:00:00-04:00", "event_key": release.event_key,
        "batch_key": release.batch_key, "effective_date": "2026-10-05", "amount": 10.0,
        "balance_before": 1000.0, "balance_after": 1000.0, "trading_base_after": None,
        "applied": True, "why_not_applied": None, "note": None, "tone": "neutral",
        "text": "$10.00 of banked profit moved back into trading (book unchanged at $1,000.00)"})
    out = draw_trades(tmp_path, payload)
    row = next(r for r in capital_rows(out["rows"]) if "capital neutral" in r and "banked profit" in r)

    assert "reserve released" in row
    assert not uses_pnl_class(row)
    css_neutral = css("tr.capital.neutral td")
    assert "var(--dim)" in css_neutral and "good" not in css_neutral and "bad" not in css_neutral


def test_a_row_that_was_never_applied_looked_like_money_that_moved(tmp_path):
    """A row recorded and not applied is amber, is LABELLED not applied, and prints no balance.

    The server's sentence also starts "recorded, not applied", so the words appearing somewhere in
    the row prove nothing: the first cell is the row's own label, and the balance cell is the tenth.
    The served entry carries a balance ($1,449.70, the book's figure at that point), which the page
    must not print on a row the book never absorbed.
    """
    bad = stored_event(kind="deposit", cents=5000, recorded_at=MONDAY_MIDDAY, effective="2026-10-05")
    payload = trades_payload(tmp_path / "ledger", [bad])
    served_row = next(e for e in payload["timeline"] if e["kind"] == "deposit")
    assert served_row["balance_after"] == 1449.7, "the premise: the server did serve a balance"
    out = draw_trades(tmp_path, payload)
    row = next(r for r in capital_rows(out["rows"]) if "capital refused" in r)
    drawn = cells(row)

    assert drawn[0] == (1, "not applied"), "the label of the row, not the label of a deposit"
    assert drawn[2] == (7, served_row["text"])
    assert drawn[2][1].startswith("recorded, not applied: ") and "inside a regular session" in drawn[2][1]
    assert len(drawn) == 5 and drawn[3] == (1, ""), "no balance on a row the book never absorbed"
    assert "$1,449.70" not in row and "unknown" not in row
    assert "money added" not in row
    assert not uses_pnl_class(row)
    assert "var(--warn)" in css("tr.capital.refused td")

    # The same entry drawn as APPLIED prints its balance in that cell: it is the tone that decides.
    served_row.update({"applied": True, "tone": "added", "why_not_applied": None})
    applied_row = next(r for r in capital_rows(draw_trades(tmp_path, payload)["rows"])
                       if "capital added" in r)
    assert cells(applied_row)[0] == (1, "money added") and cells(applied_row)[3] == (1, "$1,449.70")


def test_the_page_added_up_the_running_amount_itself(tmp_path):
    """The page prints the SERVED balance. Served numbers that do not add up are printed as served.

    The balances below are deliberately not start + nets. A page that summed the ``net`` column
    itself would print a different figure than the server's, and the column would no longer agree with
    the account: the arithmetic is the server's and there is only one copy of it.
    """
    payload = trades_payload(tmp_path / "ledger", [])
    for i, row in enumerate(payload["trades"]):
        row["balance_after"] = 12345.67 + i
    for entry in payload["timeline"]:
        if entry["kind"] == "trade":
            entry["balance_after"] = payload["trades"][entry["trade"]]["balance_after"]
    out = draw_trades(tmp_path, payload)
    for i in range(3):
        assert f"${12345.67 + i:,.2f}" in out["rows"], f"the served balance {i} was not printed as served"
    summed = 1000.0
    for row in sorted(payload["trades"], key=lambda r: r["closed_at"]):
        summed += row["net"]
        assert f"${summed:,.2f}" not in out["rows"], "the page printed a figure of its own"
    # And the source has no running sum over the trades' nets.
    script = script_source()
    assert not re.search(r"balance\s*\+=|run(ning)?\s*\+=\s*[a-z.]*net|reduce\([^)]*\.net", script)


def test_an_unknown_running_amount_was_drawn_as_zero(tmp_path):
    """A balance the server could not work out is drawn as UNKNOWN, with the reason, never as $0.00."""
    payload = trades_payload(tmp_path / "ledger", [DEPOSIT])
    payload["running"].update({"available": False, "why": "the capital table could not be read",
                               "book_now": None})
    for row in payload["trades"]:
        row["balance_after"] = None
    for entry in payload["timeline"]:
        if "balance_after" in entry:
            entry["balance_after"] = None
    out = draw_trades(tmp_path, payload)

    assert out["rows"].count("unknown") >= 4, "every balance cell and the capital row say unknown"
    assert "$0.00" not in out["rows"]
    assert "UNKNOWN" in out["note"] and "the capital table could not be read" in out["note"]
    assert out["noteColor"] == "var(--warn)"
    assert "the capital table could not be read" in out["rows"], "the reason is on the cell too"


def test_the_balance_column_was_called_cash(tmp_path):
    """The header and the caption name the balance by what it is: the realised book at cost."""
    payload = trades_payload(tmp_path / "ledger", [DEPOSIT])
    out = draw_trades(tmp_path, payload)
    assert out["head"] == "(realised book (at cost))"
    assert out["note"].startswith("Realised book at cost")
    assert "not marked to market" in out["note"]
    assert "Running balance" in INDEX.read_text(encoding="utf-8")
    assert "Cash" not in out["head"]


def test_the_new_trades_list_against_the_old_api(tmp_path):
    """An API that predates the ledger serves no balance and no timeline: the list is drawn as it was."""
    payload = trades_payload(tmp_path / "ledger", [])
    for row in payload["trades"]:
        row.pop("balance_after"), row.pop("counted")
    payload.pop("running"), payload.pop("timeline")
    out = draw_trades(tmp_path, payload)

    assert out["rows"].count('<tr class="trade') == 3
    assert out["rows"].count("not served") == 3
    assert not capital_rows(out["rows"])
    assert out["note"] == "The running balance is not served by this process yet."
    assert out["head"] == ""


def test_a_trade_the_timeline_did_not_place_was_lost(tmp_path):
    """The list never loses a trade: one the timeline forgot is drawn after the rest."""
    payload = trades_payload(tmp_path / "ledger", [DEPOSIT])
    payload["timeline"] = [e for e in payload["timeline"] if e.get("trade") != 1]
    out = draw_trades(tmp_path, payload)
    assert out["rows"].count('<tr class="trade') == 3


def test_the_trades_list_drew_a_capital_row_on_the_wrong_side_of_a_trade(tmp_path):
    """The page keeps the SERVER's order: the newest capital row sits above the trades it follows."""
    payload = trades_payload(tmp_path / "ledger", [DEPOSIT])
    out = draw_trades(tmp_path, payload)
    html = out["rows"]
    assert html.index('class="capital added"') < html.index('<tr class="trade')
    assert html.index('<tr class="trade') < html.index("Started with $1,000.00")


def test_a_server_authored_string_reached_the_trades_markup_unescaped(tmp_path):
    """The note, the text and the tone of a capital row are strings this process did not author."""
    payload = trades_payload(tmp_path / "ledger", [DEPOSIT])
    hostile = next(e for e in payload["timeline"] if e["kind"] == "deposit")
    hostile.update({"text": "<img src=x onerror=alert(1)>", "note": "<b>x</b>",
                    "tone": '"><script>alert(2)</script>', "event_key": '"><i>'})
    out = draw_trades(tmp_path, payload)
    row = capital_rows(out["rows"])[0]
    assert "<img" not in row and "<script" not in row and "<b>" not in row and "<i>" not in row
    assert "&lt;img" in row and "&lt;b&gt;x" in row
    assert 'class="capital neutral"' in row, "an unknown tone is drawn neutral"


def test_a_capital_row_alone_was_hidden_behind_no_closed_trades_yet(tmp_path):
    """Money can be added before the first trade closes; that row is still the record."""
    out = draw_trades(tmp_path, {
        "available": True, "trades": [], "count": 0, "unmatched_sells": [],
        "running": {"available": True, "why": None, "enabled": True, "starting": 1000.0,
                    "book_now": 1100.0, "label": "realised book (at cost)", "basis": "Realised book at cost."},
        "timeline": [
            {"kind": "deposit", "at": "2026-10-04T12:00:00-04:00", "event_key": "k", "batch_key": "b",
             "effective_date": "2026-10-05", "amount": 100.0, "balance_before": 1000.0,
             "balance_after": 1100.0, "trading_base_after": None, "applied": True,
             "why_not_applied": None, "note": None, "tone": "added",
             "text": "+ $100.00 added → $1,100.00"},
            {"kind": "start", "at": None, "amount": 1000.0, "balance_after": 1000.0,
             "tone": "neutral", "text": "Started with $1,000.00"}]})
    assert "+ $100.00 added" in out["rows"] and "no closed trades yet" in out["rows"]


def trade_rows(html: str) -> dict[int, str]:
    """Each drawn trade row by its index in the served list."""
    return {int(i): row for row, i in
            re.findall(r'(<tr class="trade[^"]*" data-i="(\d+)".*?</tr>)', html, re.S)}


def test_a_simulator_trip_was_added_into_the_balance_without_saying_so(tmp_path):
    """A round trip the mandate book does not count is listed, and its balance cell says so.

    On the recorded ledger one trip is simulator-only. The server serves ``counted: false`` and a
    balance that did NOT move; the cell must carry "(not counted)" and the muted class, and no
    counted trade may wear either.
    """
    client, _conn, _pf, _state = served(tmp_path / "ledger", events=MIGRATION)
    payload = client.get("/api/trades").json()
    uncounted = [i for i, r in enumerate(payload["trades"]) if r["counted"] is False]
    assert len(uncounted) == 1, "the premise: the fixture has one simulator trip"
    out = draw_trades(tmp_path, payload)
    drawn = trade_rows(out["rows"])
    assert len(drawn) == len(payload["trades"])

    balance_cell = cells(drawn[uncounted[0]])[9][1]
    assert balance_cell == f"${payload['trades'][uncounted[0]]['balance_after']:,.2f} (not counted)"
    assert re.search(r'<td class="muted">\$[\d,.]+ <span class="muted">\(not counted\)</span></td>',
                     drawn[uncounted[0]])
    for i, row in drawn.items():
        if i != uncounted[0]:
            assert "(not counted)" not in row, f"trade {i} was counted and is not marked"


def test_the_switched_off_ledger_was_not_said_under_the_trades_list(tmp_path):
    """With the capital ledger off, the caption under the list says money added is listed, not counted.

    The caption is the server's basis, then (only when switched off) one sentence of the page's own.
    """
    off, _c, _p, _s = served(tmp_path / "off", events=[DEPOSIT], config={"capital_events_enabled": False})
    payload = off.get("/api/trades").json()
    assert payload["running"]["enabled"] is False
    note = draw_trades(tmp_path / "n_off", payload)["note"]
    assert note == (payload["running"]["basis"] + " The capital ledger is SWITCHED OFF, so money added "
                    "or taken out is listed but not counted.")

    on, _c, _p, _s = served(tmp_path / "on", events=[DEPOSIT])
    payload = on.get("/api/trades").json()
    assert draw_trades(tmp_path / "n_on", payload)["note"] == payload["running"]["basis"]


def test_a_trades_list_with_no_answer_kept_a_running_balance_caption(tmp_path):
    """The caption under the list never goes on describing balances that are not on screen.

    Two different silences, two different sentences: ``/api/trades`` did not answer at all, and it
    answered that the trade ledger could not be read. Neither is "no balance because no trades".
    """
    silent = draw_trades(tmp_path / "silent", None)
    assert silent["note"] == "No running balance: /api/trades did not answer."
    assert silent["head"] == "" and silent["tag"] == "no reading"
    assert "/api/trades did not answer" in silent["rows"] and 'colspan="12"' in silent["rows"]

    broken = draw_trades(tmp_path / "broken", {"available": False, "note": "disk"})
    assert broken["note"] == "No running balance: the trade ledger could not be read."
    assert broken["head"] == "" and broken["tag"] == "unreadable"
    assert "the trade ledger could not be read" in broken["rows"]
    assert broken["noteColor"] in ("", None)


def columns_of_the_trades_table() -> int:
    markup, _script = _split(INDEX.read_text(encoding="utf-8"))
    m = re.search(r'<table class="stick"><thead><tr>(.*?)</tr></thead>\s*<tbody id="trades">', markup, re.S)
    assert m, "the Trades table is gone from the page"
    return len(re.findall(r"<th[ >]", m.group(1)))


def test_a_trades_row_was_wider_than_the_table(tmp_path):
    """Every row of the Trades list adds up to the table's columns, in every state it can be drawn in.

    The Running balance column made the table twelve wide. A detail row or a message row left at
    eleven stops one column short of the edge and the table's border breaks.
    """
    columns = columns_of_the_trades_table()
    assert columns == 12

    def width(row: str) -> int:
        return sum(span for span, _text in cells(row))

    full = trades_payload(tmp_path / "full", [DEPOSIT])
    empty = {"available": True, "trades": [], "count": 0, "unmatched_sells": [], "running": {},
             "timeline": []}
    for name, payload in (("full", full), ("empty", empty), ("silent", None),
                          ("broken", {"available": False, "note": "n"})):
        html = draw_trades(tmp_path / name, payload)["rows"]
        rows = re.findall(r"<tr\b.*?</tr>", html, re.S)
        assert rows, name
        for row in rows:
            assert width(row) == columns, f"{name}: a row is {width(row)} wide in a table of {columns}: {row[:90]}"
    html = draw_trades(tmp_path / "kinds", full)["rows"]
    assert len(re.findall(r'<tr class="why"', html)) == 3
    assert len(capital_rows(html)) == 2


# =====================================================================  the Account panel
def draw_account(tmp_path: Path, account: dict) -> dict:
    return run_page(f"""
      renderAccount({js(account)});
      __out={{html:__els['account'].innerHTML}};
    """, tmp_path=node_dir(tmp_path))


def test_the_account_panel_added_up_the_book_itself(tmp_path):
    """Both lines are the server's figures, in its words. The panel adds nothing."""
    client, _conn, _pf, _state = served(tmp_path / "ledger", events=MIGRATION)
    account = client.get("/api/account").json()
    html = draw_account(tmp_path, account)["html"]

    assert "Book (at cost)" in html
    assert "$1,000.01 = started $1,000.00 + added $135.82 \u2212 taken out $0.00 + trading -$135.81" in html
    assert "$175.11 of banked profit moved back into trading" in html
    assert "Trading base → per-trade cap" in html
    assert "$1,000.01 → $250.00" in html
    assert "25% of the $1,000.01 trading base, at most $250.00" in html

    tampered = copy.deepcopy(account)
    tampered["capital"].update({"book": 7777.77, "trading_net": 4242.42})
    tampered["per_trade_cap"] = 123.45
    html = draw_account(tmp_path, tampered)["html"]
    assert "$7,777.77 = started" in html and "+$4242.42" in html and "$123.45" in html


def test_the_account_panel_called_an_unread_capital_record_zero(tmp_path):
    """An unreadable record is 'unknown' with its reason; the old API is 'not served'."""
    client, _conn, _pf, _state = served(tmp_path / "ledger", events=MIGRATION,
                                        config={"capital_record_unknown": True})
    html = draw_account(tmp_path, client.get("/api/account").json())["html"]
    assert "unknown — the capital record could not be read when the bot started" in html
    assert "added $" not in html

    plain, _c, _p, _s = served(tmp_path / "old")
    old = plain.get("/api/account").json()
    for key in ("capital", "per_trade_cap", "per_trade_cap_basis"):
        old.pop(key)
    html = draw_account(tmp_path, old)["html"]
    assert "not served by this process yet" in html and "Trading base" not in html


def test_the_account_panel_hid_a_row_that_never_reached_the_book(tmp_path):
    """A recorded row that was not applied, and a switched-off ledger, are warnings on the panel."""
    bad = stored_event(kind="deposit", cents=5000, recorded_at=MONDAY_MIDDAY, effective="2026-10-05")
    client, _conn, _pf, _state = served(tmp_path / "ledger", events=[DEPOSIT, bad])
    html = draw_account(tmp_path, client.get("/api/account").json())["html"]
    assert "Capital rows not applied" in html and "1 recorded and not applied" in html

    off, _c, _p, _s = served(tmp_path / "off", events=[DEPOSIT], config={"capital_events_enabled": False})
    html = draw_account(tmp_path, off.get("/api/account").json())["html"]
    assert "SWITCHED OFF" in html


def test_a_cap_that_could_not_be_worked_out_was_drawn_as_a_figure(tmp_path):
    """No per-trade cap is "cap not available", never a dollar figure and never $0.00."""
    client, _conn, _pf, _state = served(tmp_path / "ledger", events=MIGRATION)
    account = client.get("/api/account").json()
    account["per_trade_cap"], account["per_trade_cap_basis"] = None, None
    html = draw_account(tmp_path, account)["html"]

    assert ('<dt class="">Trading base → per-trade cap</dt>'
            '<dd class=""><span class="muted">cap not available</span></dd>') in html
    assert "$0.00" not in html.split("Trading base")[1]
    assert "$1,000.01 →" not in html


def test_the_webull_and_drawdown_panels_still_called_the_float_the_only_money_that_trades(tmp_path):
    """After a deposit or a release the float is no longer "the only money that trades" and a
    reserve is not "swept out, never comes back": a release brings it back.

    The labels are fed the figures the server really serves after the migration, and each label
    sits beside its own value, so a label cannot drift to the wrong row unnoticed.
    """
    client, _conn, pf, _state = served(tmp_path / "ledger", events=[DEPOSIT])
    webull = client.get("/api/webull").json()
    assert pf.reserve > 100, "the premise: a reserve is held"
    html = run_page(f"renderWebull({js(webull)}); __out=__els['webullmandate'].innerHTML;",
                    tmp_path=node_dir(tmp_path / "w"))
    assert ("<dt>Float (ours) — committed to trading (start + added \u2212 taken out + reserve released)</dt>"
            f"<dd>${webull['mandate']['capital']:,.2f}</dd>") in html
    assert ("<dt>— of which reserve, set aside and untradeable until released</dt>"
            f'<dd class="pos">${webull["mandate"]["reserve"]:,.2f}</dd>') in html
    assert "the only money that trades" not in html and "swept out" not in html

    drawdown = client.get("/api/drawdown").json()
    kv = run_page(f"renderDrawdown({js(drawdown)}); __out=__els['ddkv'].innerHTML;",
                  tmp_path=node_dir(tmp_path / "d"))
    assert ("<dt>Float — committed to trading (start + added \u2212 taken out + reserve released)</dt>"
            f"<dd>${drawdown['float']:,.2f}</dd>") in kv
    assert ("<dt>Reserve — profit set aside; only a release moves it back</dt>"
            f'<dd class="pos">${drawdown["reserve"]:,.2f}</dd>') in kv
    assert "swept out" not in kv and "never comes back" not in kv

    markup = INDEX.read_text(encoding="utf-8")
    assert "reserve grows with profit and only a release moves it back" in markup
    assert "reserve ratchets up" not in markup


# =====================================================================  the equity chart
def serve_equity(tmp_path: Path, *, events, drop_capital=False, unknown=False):
    client, _conn, _pf, _state = served(
        tmp_path / "ledger", events=events,
        config={"capital_record_unknown": True} if unknown else None)
    pl = client.get("/api/pnl").json()
    dd = client.get("/api/drawdown").json()
    acct = client.get("/api/account").json()
    if drop_capital:
        acct.pop("capital")
    return run_page(f"__out=serEquity({js(pl)},{js(dd)},{js(acct)});",
                    tmp_path=node_dir(tmp_path)), acct, dd


def test_the_equity_chart_started_from_the_stale_float(tmp_path):
    """Red team, high for display honesty: the line started at ``dd.float``.

    After tonight's migration the float is $1,310.93 and the line ran 1310.93 -> 1175.12 while the
    account was $1,000.01. It now starts at the capital the book started with, steps where the
    $135.82 went in, and ends where the account reads.
    """
    ser, acct, dd = serve_equity(tmp_path, events=MIGRATION)
    assert dd["float"] == 1310.93, "the premise: the float moved"
    assert ser["ok"] is True
    assert ser["pts"][0] == {"x": "start", "v": 1000.0}
    assert ser["pts"][-1]["x"] == "10-05"
    assert abs(ser["pts"][-1]["v"] - acct["equity"]) <= 0.02, (
        "the line ends where the account reads, give or take the cents rounding of nine daily nets")
    assert "the cents rounding of the daily figures" in ser["made"]
    assert "starting capital" in ser["made"] and "+$135.82 of money added or taken out" in ser["made"]
    assert all(p["v"] < 1200 for p in ser["pts"]), "no point sat on the stale float"

    # An API that predates the ledger still starts from the float, as it always did.
    legacy, _acct, dd = serve_equity(tmp_path / "legacy", events=(), drop_capital=True)
    assert legacy["pts"][0]["v"] == dd["float"] == 1000.0


def test_the_equity_chart_with_no_events_changed_its_line(tmp_path):
    """Zero events: the same points as before the ledger existed (start at the float)."""
    ser, acct, _dd = serve_equity(tmp_path, events=())
    old, _acct, _dd2 = serve_equity(tmp_path / "old", events=(), drop_capital=True)
    assert ser["pts"] == old["pts"]
    assert abs(ser["pts"][-1]["v"] - acct["equity"]) <= 0.02


def test_the_equity_chart_drew_a_line_from_an_unread_capital_record(tmp_path):
    """If the capital record could not be read, where the line starts is unknown, and it says so."""
    ser, _acct, _dd = serve_equity(tmp_path, events=MIGRATION, unknown=True)
    assert ser["ok"] is False
    assert "capital record could not be read" in ser["why"]


def test_the_equity_chart_lost_a_withdrawal_dated_before_the_last_trade(tmp_path):
    """A step dated inside the history lands in that day's point, not at the end."""
    conn = small_ledger(tmp_path / "ledger")
    # A Saturday evening between the 18 Sep trades and nothing else: effective Monday 21 Sep.
    taken = stored_event(kind="withdrawal", cents=2500,
                         recorded_at=dt.datetime(2026, 9, 19, 12, 0, tzinfo=ET))
    insert_events(conn, [taken])
    client, _pf, _state = small_client(conn)
    # Add a trading day after the withdrawal's effective date, so it falls mid-history.
    pl = client.get("/api/pnl").json()
    acct = client.get("/api/account").json()
    pl["by_day"] = [*pl["by_day"], {"day": "2026-09-22", "tier": "recorded", "net": 10.0}]
    dd = {"available": True, "float": acct["float"]}
    ser = run_page(f"__out=serEquity({js(pl)},{js(dd)},{js(acct)});", tmp_path=node_dir(tmp_path))

    start = 1000.0
    day1 = start + sum(d["net"] for d in pl["by_day"] if d["day"] == "2026-09-18")
    assert [p["x"] for p in ser["pts"]] == ["start", "09-18", "09-22"], (
        "a step inside the history is part of that day's point, not an extra point at the end")
    assert ser["pts"][1]["v"] == round(day1, 2)
    assert ser["pts"][2]["v"] == round(day1 - 25.0 + 10.0, 2), "the withdrawal stepped the line down"


def test_money_that_took_effect_on_a_simulated_only_day_left_the_line_short_of_the_account(tmp_path):
    """A withdrawal that comes into force on a day with only simulated fills has no point of its own.

    The line is stepped by it all the same, and ends at a closing "now" point carrying the figure,
    so it still finishes where the account reads. Without that point the line stops at the last
    recorded day, $25 above the account.
    """
    conn = small_ledger(tmp_path / "ledger")
    taken = stored_event(kind="withdrawal", cents=2500,
                         recorded_at=dt.datetime(2026, 9, 19, 12, 0, tzinfo=ET))
    insert_events(conn, [taken])
    client, _pf, _state = small_client(conn)
    pl = client.get("/api/pnl").json()
    acct = client.get("/api/account").json()
    pl["by_day"] = [*pl["by_day"], {"day": "2026-09-22", "tier": "simulated", "net": 99.0}]
    dd = {"available": True, "float": acct["float"]}
    ser = run_page(f"__out=serEquity({js(pl)},{js(dd)},{js(acct)});", tmp_path=node_dir(tmp_path))

    day1 = 1000.0 + sum(d["net"] for d in pl["by_day"] if d["tier"] == "recorded")
    assert ser["ok"] is True
    assert [p["x"] for p in ser["pts"]] == ["start", "09-18", "now"], ser["pts"]
    assert ser["pts"][1]["v"] == round(day1, 2)
    assert ser["pts"][-1]["v"] == round(day1 - 25.0, 2), "the withdrawal stepped the line down"
    assert "1 simulated-only day left out" in ser["made"]


# =====================================================================  the guards
def test_the_capital_rows_gave_the_page_a_control():
    """The page stays read-only: no button, no form, no POST arrived with the capital rows."""
    assert violations(INDEX.read_text(encoding="utf-8")) == []
    source = script_source()
    assert "method: \"POST\"" not in source
    from tests.test_no_control_exists_anywhere_on_the_page import (
        LC_FETCH_ARGS,
        MC_FETCH_ARGS,
        RUN_NOW_FETCH_ARGS,
    )
    # A count-and-membership check, not a single regex spanning all three: run_now's own
    # fetch args (RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov 2026) are now a template literal with
    # a NESTED backtick template inside its own `${...}` (the optional `?strategy=` suffix),
    # which a single `` `[^`]*` `` -shaped regex cannot span correctly alongside the other
    # two plain (non-nested) template literals.
    assert source.count('{method:"POST"}') == 3, (
        "a new POST call appeared beyond the three pinned write routes: no capital-ledger "
        "control was added")
    for pinned in (RUN_NOW_FETCH_ARGS, MC_FETCH_ARGS, LC_FETCH_ARGS):
        assert pinned in source, f"a pinned write route's own fetch args moved or changed: {pinned}"
    assert "capital_event" not in source and "/api/capital" not in source
    assert "tbot" + ".capital" not in source
