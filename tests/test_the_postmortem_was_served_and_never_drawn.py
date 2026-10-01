"""The post-mortem was served by the API and drawn by nobody (PM-2).

The reader half of the feature: ``/api/trades`` serves a ``postmortem`` on every
row and a ``postmortem_summary``; ``renderTrades`` draws a chip in the first
cell, the expanded "what moved the money" block and one line above the table.
This repository has shipped ``venue_status`` served and rendered with nothing
writing it, and a hundred panels that drew a fact without its qualifier. These
tests run the REAL endpoint into the REAL script in node (``tests/page_harness.py``),
so a leaf the server adds and the page never reads fails the build.

Every test is named after the way it goes wrong.
"""
import datetime as dt
import json
import re
import sqlite3

import pytest

from tbot.storage import postmortem as store
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.page_harness import js, run_page
from tests.postmortem_wiring_support import (
    AFTER,
    book,
    client,
    other_contract,
    second_trip_on_the_same_contract,
    source,
    trade_one,
)
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order
from tests.test_dashboard_render import INDEX, script_source
from tests.test_no_control_exists_anywhere_on_the_page import violations


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def settled(ledger, tmp_path):
    """Trade #1 explained (the real numbers), through the real writer."""
    trade_one(ledger)
    book(tmp_path / "pq")
    done = store.settle_postmortems(ledger, parquet_dir=tmp_path / "pq", now=AFTER)
    assert done.inserted == 1 and done.complete == 1, done.describe()


def fresh_trip(ledger, *, closed_minutes_ago=2):
    """A trip that closed moments ago on another contract and has no row yet."""
    now = dt.datetime.now(dt.UTC)
    end = now - dt.timedelta(minutes=closed_minutes_ago)
    occ = other_contract(7)
    record_order(ledger, order("ef", qty=1, price=1.00, limit=1.0, at=end - dt.timedelta(minutes=8), occ=occ))
    record_order(ledger, order("xf", qty=-1, price=1.20, limit=0.5, at=end, occ=occ))


def trades(ledger):
    return client(ledger).get("/api/trades").json()


def by_entry(payload, entry_order_id):
    return next(t for t in payload["trades"] if t["entry_order_id"] == entry_order_id)


def draw(payload, tmp_path, *, what="__els['trades'].innerHTML"):
    return run_page(f"""
      const d={js(payload)};
      renderTrades(d, null);
      __out={what};
    """, tmp_path=tmp_path)


def page(payload, tmp_path):
    return run_page(f"""
      const d={js(payload)};
      renderTrades(d, null);
      __out={{rows:__els['trades'].innerHTML, summary:__els['pmsummary'].textContent,
              tag:__els['t-trades'].textContent}};
    """, tmp_path=tmp_path)


# ------------------------------------------------------------ the right trade
def test_a_trade_row_showed_another_trades_postmortem(ledger, tmp_path):
    """Two round trips on ONE contract, two different explanations. A row looked up
    by symbol (the shape that drew 13 trips as 8 rows once) shows both the same."""
    settled(ledger, tmp_path)
    second_trip_on_the_same_contract(ledger)
    store.settle_postmortems(ledger, parquet_dir=tmp_path / "pq", now=AFTER)   # trip 2: unexplained
    payload = trades(ledger)

    first, second = by_entry(payload, "webull-e1"), by_entry(payload, "webull-e2")

    assert first["occ_symbol"] == second["occ_symbol"]
    assert first["postmortem"]["status"] == "complete"
    assert first["postmortem"]["net"] == pytest.approx(-8.12)
    assert second["postmortem"]["status"] == "unavailable"
    assert "legs" not in second["postmortem"], "the second trip wears the first trip's legs"
    html = draw(payload, tmp_path)
    assert html.count("vol -$25.08") == 1, "the chip was drawn on more than the trade it belongs to"


# ------------------------------------------------------------ drawn, every leaf
def _leaves(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from _leaves(v, path)
    else:
        yield path


def _renderer_source():
    """The post-mortem helpers and ``renderTrades``: where a served leaf must be read."""
    text = script_source()
    start = text.index("function pmUsd(")
    end = text.index("// ---- The standing sell.")
    return text[start:end]


def test_postmortem_fields_were_served_and_never_drawn(ledger, tmp_path):
    """Every leaf the endpoint serves on a row has a reader in the page.

    A field the server computes and the page never reads is the ``venue_status``
    incident again: served, passing its tests, invisible. This fails the build the
    day someone adds a leaf and forgets to draw it, or deletes the drawing.
    """
    settled(ledger, tmp_path)
    second_trip_on_the_same_contract(ledger)
    store.settle_postmortems(ledger, parquet_dir=tmp_path / "pq", now=AFTER)
    fresh_trip(ledger)
    payload = trades(ledger)
    src = _renderer_source()

    served = {t["entry_order_id"]: t["postmortem"] for t in payload["trades"]}
    assert {p["status"] for p in served.values()} == {"complete", "unavailable", "waiting"}
    unread = sorted({leaf for pm in served.values() for leaf in _leaves(pm)
                     if not re.search(rf"\.{re.escape(leaf)}\b", src)})
    assert unread == [], f"served and never drawn by renderTrades: {unread}"

    # And it is DRAWN, not merely mentioned: the real text of every state is on the page.
    html = draw(payload, tmp_path)
    for needle in ("vol -$25.08", "TSLA&#39;s move", "implied-volatility change", "time decay",
                   "spread crossed", "paper venue filled inside the quote", "unexplained",
                   "usual noise up to $3.50", "move from the open", "6.9-minute-old bar",
                   "webull_chain", "method pm1", "could not be explained", "waiting for the book",
                   "Lost $8.12: implied volatility fell 3.9 points"):
        assert needle in html.replace("&#39;", "&#39;"), f"the page never drew {needle!r}"


def test_the_summary_line_was_served_and_never_drawn(ledger, tmp_path):
    settled(ledger, tmp_path)
    payload = trades(ledger)
    out = page(payload, tmp_path)
    assert out["summary"] == payload["postmortem_summary"]["line"]
    assert "1 of 30 explained market dates" in out["summary"]
    assert "Description only, not a finding" in out["summary"]


def test_a_stale_summary_stood_after_the_endpoint_stopped_answering(ledger, tmp_path):
    """The line is cleared on every draw: an answer that never arrives must not leave
    the last cycle's sentence standing as if it were current."""
    settled(ledger, tmp_path)
    payload = trades(ledger)
    out = run_page(f"""
      renderTrades({js(payload)}, null);
      const before=__els['pmsummary'].textContent;
      renderTrades(null, null);
      __out={{before, after:__els['pmsummary'].textContent}};
    """, tmp_path=tmp_path)
    assert out["before"] and out["after"] == ""


# ------------------------------------------------------------ a failed read
def test_a_failed_read_was_drawn_as_no_postmortem(ledger, tmp_path):
    """The table could not be read. That is not "none computed": the row says
    ``null`` with a note, the summary is ``null``, and the page says it could not read."""
    settled(ledger, tmp_path)
    ledger.execute("DROP TABLE trade_postmortem")
    ledger.commit()
    payload = trades(ledger)

    assert payload["postmortem_summary"] is None
    assert "could not be read" in payload["postmortem_note"]
    assert all(t["postmortem"] is None for t in payload["trades"])
    out = page(payload, tmp_path)
    assert "unreadable" in out["rows"] and "could not be read" in out["rows"]
    assert "could not be read" in out["summary"]
    for wrong in ("waiting for the book", "no breakdown", "late"):
        assert wrong not in out["rows"], f"a failed read was drawn as {wrong!r}"


def test_a_failed_read_was_cached_as_a_good_answer(ledger, tmp_path):
    """``read_postmortems`` answers ``None`` for a failure. Returned as a value that
    is a good read of nothing, held for the rest of the cycle."""
    settled(ledger, tmp_path)
    ledger.execute("ALTER TABLE trade_postmortem RENAME TO trade_postmortem_away")
    ledger.commit()
    c = client(ledger)
    assert c.get("/api/trades").json()["postmortem_summary"] is None
    ledger.execute("ALTER TABLE trade_postmortem_away RENAME TO trade_postmortem")
    ledger.commit()
    healed = c.get("/api/trades").json()
    assert healed["postmortem_summary"] is not None, "the failure was remembered"
    assert healed["trades"][0]["postmortem"]["status"] == "complete"


# ------------------------------------------------------------ waiting and late
def test_a_waiting_trade_was_drawn_as_zero(ledger, tmp_path):
    """Unknown is not zero. A trade with no row is *waiting*; a leg that is unknown is
    the word ``unknown``. Neither is ever ``+$0.00``."""
    fresh_trip(ledger)
    payload = trades(ledger)
    pm = payload["trades"][0]["postmortem"]
    assert pm["status"] == "waiting" and pm["late"] is False
    assert "legs" not in pm and "net" not in pm
    html = draw(payload, tmp_path)
    assert "waiting for the book" in html
    assert "$0.00" not in html.split("what moved the money")[-1]

    # A partial row: a leg the book could not measure is unknown, never a zero.
    out = run_page(f"""
      const pm={js({"status": "partial", "late": False, "state": "partly explained",
                    "why": ["theta is missing at an end: the decay leg is unknown"],
                    "legs": [{"key": "move", "label": "TSLA's move", "usd": 22.85},
                             {"key": "decay", "label": "time decay", "usd": None,
                              "detail": "calendar-day clock"},
                             {"key": "fees", "label": "fees", "usd": -0.12}],
                    "net": -8.12, "net_at_the_quote": None, "chip": "partial",
                    "chip_title": "t", "method": "pm1"})};
      __out=pmLegs(pm);
    """, tmp_path=tmp_path)
    decay = out.split('data-leg="decay"')[1].split("</div>")[0]
    assert "unknown" in decay and "$0.00" not in decay
    assert "at the quote: unknown" in out


def test_a_dead_postmortem_stage_looked_like_nothing_to_explain(ledger, tmp_path):
    """A closed trade that has waited 15 minutes with no row means the stage is not
    running. It must look dead, not like a trade with nothing to say."""
    trade_one(ledger)                                    # closed on 28 Sep: long ago
    fresh_trip(ledger, closed_minutes_ago=2)             # closed moments ago
    payload = trades(ledger)

    old, new = by_entry(payload, "webull-e1")["postmortem"], by_entry(payload, "webull-ef")["postmortem"]
    assert old["status"] == "waiting" and old["late"] is True
    assert old["state"].startswith("late")
    assert new["status"] == "waiting" and new["late"] is False
    assert payload["postmortem_summary"]["late"] == 1
    assert payload["postmortem_summary"]["waiting"] == 2
    assert "late" in payload["postmortem_summary"]["line"]

    html = draw(payload, tmp_path)
    assert 'mc-bad" title="late: the post-mortem stage has not run for this trade">late' in html
    assert 'mc-muted" title="waiting for the book">waiting' in html


def test_a_trade_closed_fourteen_minutes_ago_was_called_late(ledger, tmp_path):
    fresh_trip(ledger, closed_minutes_ago=14)
    assert trades(ledger)["trades"][0]["postmortem"]["late"] is False
    ledger.execute("DELETE FROM fill")
    ledger.execute("DELETE FROM order_events")
    ledger.commit()
    fresh_trip(ledger, closed_minutes_ago=16)
    assert trades(ledger)["trades"][0]["postmortem"]["late"] is True


# ------------------------------------------------------------ the old API
def test_the_new_page_against_the_old_api_without_a_postmortem(ledger, tmp_path):
    """A page that is newer than the process serving it keeps working: no chip, no
    block, no summary, and the rows still draw."""
    settled(ledger, tmp_path)
    payload = trades(ledger)
    for t in payload["trades"]:
        del t["postmortem"]
    del payload["postmortem_summary"], payload["postmortem_note"]

    out = page(payload, tmp_path)

    assert out["summary"] == ""
    assert "what moved the money" not in out["rows"]
    assert "mcchip" in out["rows"] or "TSLA" in out["rows"]
    assert "unreadable" not in out["rows"] and "waiting" not in out["rows"]
    assert "pmsummary" not in script_source().split("function renderTrades")[0]


# ------------------------------------------------------------ cents
def test_money_in_the_postmortem_always_shows_cents(ledger, tmp_path):
    settled(ledger, tmp_path)
    fresh_trip(ledger)
    payload = trades(ledger)
    strings = []

    def walk(node):
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            strings.append(node)

    walk([t["postmortem"] for t in payload["trades"]])
    walk(payload["postmortem_summary"])
    amounts = [m for s in strings for m in re.findall(r"\$[\d,]+(?:\.\d+)?", s)]
    assert amounts, "no dollar amount was served at all"
    assert all(re.fullmatch(r"\$[\d,]+\.\d{2}", a) for a in amounts), amounts

    html = draw(payload, tmp_path)
    block = " ".join(re.findall(r"what moved the money</dt><dd>(.*?)</dd>", html, re.S))
    drawn = re.findall(r"[+-]\$[\d,]+(?:\.\d+)?", block)
    assert drawn and all(re.fullmatch(r"[+-]\$[\d,]+\.\d{2}", a) for a in drawn), drawn
    assert "+$22.85" in block and "-$25.08" in block and "-$8.12" in block


# ------------------------------------------------------------ read-only
def test_the_dashboard_cannot_settle_a_postmortem():
    """The dashboard is read-only. An interface that could write the table is a second
    writer, and a second path that bypasses the stage's gate."""
    import ast
    names = {"settle_postmortems", "_insert_row"}
    reads = set()
    for path in sorted((INDEX.parent.parent).glob("*.py")):
        text = path.read_text()
        assert not re.search(r"(INSERT|UPDATE|DELETE)\s+(INTO|FROM)?\s*trade_postmortem", text, re.I), path.name
        for node in ast.walk(ast.parse(text)):
            used = set()
            if isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
            elif isinstance(node, ast.alias):
                used.add(node.name)
            assert not (used & names), f"{path.name} reaches the writer: {used & names}"
            if "read_postmortems" in used:
                reads.add(path.name)
    assert reads == {"api.py"}


def test_the_postmortem_added_a_control_to_the_page():
    """No new control, no new ``.on<event>=`` handler, one GET: the existing lock
    still passes, and the new code adds none of its own."""
    assert violations(INDEX.read_text(encoding="utf-8")) == []
    mine = _renderer_source()
    assert not re.search(r"\.on[a-z]+\s*=", mine.split("function renderTrades")[0])
    assert "fetch(" not in mine
    assert "<button" not in mine and "<input" not in mine and "<a " not in mine


def test_the_endpoint_read_the_table_through_the_private_connection(ledger, tmp_path):
    """One read per published view, on the dashboard's own read-only connection: the
    trading loop never waits on it."""
    text = source("web", "api.py")
    body = text.split('@app.get("/api/trades")')[1].split('@app.get("/api/money_confidence")')[0]
    assert "_ro_read(" in body and "_ledger_cached(" in body
    assert "state.conn" in body            # the trip list itself is still read as before
    assert "read_postmortems(state.conn" not in body, "the table was read on the loop's connection"
    settled(ledger, tmp_path)
    c = client(ledger)
    first = c.get("/api/trades").json()
    assert first["trades"][0]["postmortem"]["status"] == "complete"
    # a read-only connection cannot write, whoever holds it
    ro = sqlite3.connect(f"file:{tmp_path / 'tbot.sqlite3'}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("DELETE FROM trade_postmortem")
    ro.close()


def test_the_postmortem_served_a_figure_that_was_not_the_ledgers(ledger, tmp_path):
    """The legs add to the ledger's own net to the cent: what the page prints is the
    book the operator holds beside it."""
    settled(ledger, tmp_path)
    row = trades(ledger)["trades"][0]
    legs = {leg["key"]: leg["usd"] for leg in row["postmortem"]["legs"]}
    assert sum(legs.values()) == pytest.approx(row["net"], abs=0.02)
    assert row["postmortem"]["net"] == row["net"]
    assert row["postmortem"]["net_at_the_quote"] == pytest.approx(row["net"] - legs["venue_fill"])


def test_the_floor_was_a_number_the_page_printed_from_its_own_head(ledger, tmp_path):
    """The page prints the served sentence; it carries no ``30`` of its own."""
    text = _renderer_source()
    assert not re.search(r"\b30\b", text.split("function renderTrades")[0])
    assert json.loads(json.dumps(trades(ledger)))["postmortem_summary"]["line"]

