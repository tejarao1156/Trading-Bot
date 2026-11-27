"""The two readers of the reach group (REACHABLE-RANGE, option B, 26 Nov 2026): the paper trade card (day file, section 1c) and the
evening review (``scripts/eod_review.py``), through ``tbot.research.reach_lines``.

Both only REPORT. Mistakes guarded: the card dropping the reach clause, an order from before the field read as a number or as zero, a faulted
group printed as numbers, an unknown ratio printed as 0, a description printed as a forecast, a number on the page that the record does not
hold, an entry order missing from the evening lines, a section whose failure took the report down, and a script that never called it.
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

from tbot.research import eod_review as er
from tbot.research import reach_lines as rl
from tbot.research import trade_book as tb
from tests.eod_review_fixture import AFTER_CLOSE, DAY, fixture_log, make_ledger, seed
from tests.test_eod_review_cancels_by_quote_age import _order
from tests.test_long_term_entry_record_readers import RECORD
from tests.test_review_trade_book import SETTINGS, trip

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "eod_review.py"

REACH = {
    "sigma_1m": 0.0033912, "sigma_n": 30, "sigma_gaps": 0, "sigma_bad": 0,
    "first_bar": "2026-11-23T09:30:00-05:00", "last_bar": "2026-11-23T09:59:00-05:00",
    "sale_at": "2026-11-23T15:40:00-05:00", "flatten_min": 20.0, "minutes_left": 338.612,
    "sigma_move_pct": 0.062405, "sigma_move_usd": 22.6933, "reach_move_pct": 0.042094, "reach_move_usd": 15.3064,
    "gain_at_reach_pct": 0.406242, "gain_at_reach_usd": 39.81, "loss_at_reach_pct": -0.351761, "loss_at_reach_usd": -34.47,
    "target_reach_ratio": 0.4499, "stop_reach_ratio": 0.3266, "model": "delta_gamma", "quantile": 0.6744897501960817, "why": None,
}
WITH_REACH = {**RECORD, "reach": REACH}
FORBIDDEN = ("probab", "chance", "likely", "will reach", "predict")


def book(trips, entry_records=None):
    return tb.build_cards(DAY, trips=trips, postmortems=[], lot_paths=None, rows=[], features=None, macd_bars=[], desk_readings=None,
                          long_term_features=[], settings=SETTINGS, entry_records=entry_records)


def card_of(record):
    out = book([trip(entry_order="a1", exit_order="a2")], entry_records={"a1": record})
    (card,) = [c for c in out.cards if c.kind == "paper"]
    return card


# ------------------------------------------------------------------------------------------------------------- the text


def test_the_reach_text_said_a_value_the_record_does_not_hold():
    """Every number printed is the stored one at its printed precision (the expected strings are typed from the record above)."""
    text = rl.reach_text(WITH_REACH)
    for token in ("0.339%", "30 returns", "339 minutes", "15:40 ET", "$15.31", "4.21%", "$22.69", "+40.6%", "+$39.81", "-35.2%", "-$34.47",
                  "0.45 of that move", "0.33"):
        assert token in text, (token, text)
    other = {**WITH_REACH, "reach": {**REACH, "sigma_1m": 0.0051, "minutes_left": 120.0, "reach_move_usd": 9.1234, "gain_at_reach_pct": 0.1,
                                     "target_reach_ratio": 1.2345, "stop_reach_ratio": 0.5}}
    changed = rl.reach_text(other)
    for token in ("0.510%", "120 minutes", "$9.12", "+10.0%", "1.23 of that move", "0.50"):
        assert token in changed, (token, changed)
    assert "0.339%" not in changed and "339 minutes" not in changed and "$15.31" not in changed


def test_the_reach_ratio_was_printed_as_a_forecast():
    """The ratio is a description: the clause says so, says IV flat and before fees, and never uses a word of probability."""
    text = rl.reach_text(WITH_REACH)
    for words in ("a description, not a forecast", "IV flat", "before fees"):
        assert words in text, (words, text)
    lowered = text.lower()
    for word in FORBIDDEN:
        assert word not in lowered, (word, text)
    head = _lines_for(WITH_REACH)[0]
    assert "a description, not a forecast" in head and "IV flat" in head and "before fees" in head
    assert "easy" in head and "lost the most" in head and "not a finding" in head
    for word in FORBIDDEN:
        assert word not in head.lower(), (word, head)


def test_an_order_from_before_the_field_was_read_as_zero():
    """A record with no ``reach`` key (an order placed before the field) says so, with no number."""
    text = rl.reach_text(RECORD)
    assert text is not None and "not recorded (the order is older than the field)" in text
    assert not re.search(r"\d", text.replace("reachable range", "")), text
    for record in (None, [], "x", 0, {"v": 1, "fault": "RuntimeError: x"}):
        assert rl.reach_text(record) is None, record           # nothing to add: the entry context already says why


def test_a_faulted_reach_group_was_printed_as_numbers():
    text = rl.reach_text({**RECORD, "reach": {"fault": "RuntimeError: boom"}})
    assert "the group faulted (RuntimeError: boom)" in text and not re.search(r"\d+\.\d", text), text
    for bad in ("text", 3, [1, 2]):
        unreadable = rl.reach_text({**RECORD, "reach": bad})
        assert "unreadable" in unreadable and not re.search(r"\d+\.\d", unreadable), unreadable


def test_an_unknown_ratio_was_printed_as_zero():
    """A field that is ``None`` is left out, never printed as 0: no ratio, no gain, no loss, no volatility."""
    thin = {**REACH, "target_reach_ratio": None, "stop_reach_ratio": None, "loss_at_reach_pct": None, "loss_at_reach_usd": None,
            "why": "the adverse move is outside the model's range"}
    text = rl.reach_text({**RECORD, "reach": thin})
    assert "the target needs" not in text and "of that move" not in text and "0.00" not in text and "+0.0%" not in text, text
    assert "-35.2%" not in text and "+40.6%" in text
    assert "the adverse move is outside the model's range" in text, "the reason for an unknown was dropped"
    empty = {k: None for k in REACH} | {"sigma_n": 4, "sigma_gaps": 0, "sigma_bad": 0, "why": "4 returns, under 5", "quantile": REACH["quantile"]}
    nothing = rl.reach_text({**RECORD, "reach": empty})
    assert "4 returns, under 5" in nothing and "0.000%" not in nothing and "$0.00" not in nothing, nothing


def test_a_reach_group_with_nothing_known_dropped_its_reason():
    """The reason for an unknown is on the card and on the evening line (a mutant that printed only the numbers passed the other tests)."""
    first_buy = {k: None for k in REACH} | {"sigma_n": 3, "sigma_gaps": 0, "sigma_bad": 0, "flatten_min": None, "why": "3 returns, under 5"}
    record = {**RECORD, "reach": first_buy}
    assert "3 returns, under 5" in card_of(record).entry_context
    assert "3 returns, under 5" in "\n".join(_lines_for(record))
    no_window = {k: None for k in REACH} | {"why": "the flatten window was not handed to the record"}
    assert "the flatten window was not handed to the record" in rl.reach_text({**RECORD, "reach": no_window})


def test_the_reach_text_never_raises():
    """A record built wrong in any way gives a sentence that says it could not be read, never an exception."""
    for odd in ({"reach": {"sigma_1m": object()}}, {"reach": {"sigma_1m": "x", "reach_move_usd": float("nan"), "minutes_left": float("inf")}},
                {"reach": {"sale_at": 5, "minutes_left": "soon", "target_reach_ratio": True}}):
        text = rl.reach_text({**RECORD, **odd})
        assert isinstance(text, str) and text, odd
        assert not re.search(r"\b(nan|inf)\b", text.lower()), text


# -------------------------------------------------------------------------------------------------------------- the card


def test_the_trade_card_dropped_the_reachable_range():
    """A paper ``long_term`` card's entry context ends with the reach clause and still holds the record's own sentence."""
    card = card_of(WITH_REACH)
    clause = rl.reach_text(WITH_REACH)
    assert card.entry_context.endswith(clause) and card.entry_context.startswith(er.entry_record_text(WITH_REACH))
    assert "; " + clause in card.entry_context and "gap +8.39%" in card.entry_context
    data = tb.card_json(card)
    assert "0.339%" in data["entry_context"] and data["entry_record"]["reach"]["target_reach_ratio"] == pytest.approx(0.4499)
    json.dumps(data, allow_nan=False)
    text = "\n".join(tb.render_cards(book([trip(entry_order="a1", exit_order="a2")], entry_records={"a1": WITH_REACH})))
    assert "- Entry context of TSLA261204C00400000 (" in text and "reachable range" in text and "339 minutes" in text


def test_a_card_with_an_older_record_said_nothing_of_the_field():
    card = card_of(RECORD)
    assert card.entry_context.endswith("not recorded (the order is older than the field)")
    none = card_of(None)
    assert none.entry_context.startswith("unknown (the order carries no entry record") and "reachable range" not in none.entry_context
    faulted = card_of({"v": 1, "fault": "RuntimeError: x"})
    assert "reachable range" not in faulted.entry_context and "faulted" in faulted.entry_context


def test_another_strategys_card_carried_a_reach_clause():
    out = book([trip(strategy="opening_drive", entry_order="d1", exit_order="d2")], entry_records={"d1": WITH_REACH})
    (card,) = [c for c in out.cards if c.kind == "paper"]
    assert card.entry_context == "" and "reachable" not in "\n".join(tb.render_cards(out))


# --------------------------------------------------------------------------------------------------- the evening review


def _empty_ledger():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE order_events (event_id INTEGER PRIMARY KEY, order_id TEXT, seq INTEGER, event_type TEXT, payload_json TEXT, "
                 "occurred_at TEXT, recorded_at TEXT, idempotency_key TEXT, venue TEXT)")
    return conn


def _ledger(tmp_path, fill):
    return er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))


def _lines_for(record, *, event="filled"):
    conn = _empty_ledger()
    at = dt.datetime.combine(DAY, dt.time(9, 40), tzinfo=er.ET)
    payload = {"quantity": 1, "limit_price": 8.1, "meta": {"strategy": "long_term", "long_term": {"direction": "up", "dte": 28,
                                                                                                    "entry_record": record}}}
    conn.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key, venue) "
                 "VALUES (?,?,?,?,?,?,?,?)", ("o1", 0, event, json.dumps(payload), at.isoformat(), at.astimezone(dt.UTC).isoformat(), "k1", "webull"))
    return rl.day_lines(conn, DAY)


def test_the_review_section_missed_an_entry_order(tmp_path):
    """One line per entry order of the day, cancelled ones too, in time order; an exit order, another strategy's order, a simulator order and
    another day's order are left out. An older order reads 'not recorded', an order with no record reads 'unknown'."""
    def fill(conn):
        _order(conn, 0, event="filled", long_term={"direction": "up", "dte": 28, "entry_record": WITH_REACH})
        _order(conn, 1, event="cancelled", long_term={"direction": "down", "dte": 28, "entry_record": RECORD})
        _order(conn, 2, event="cancelled", long_term={"direction": "down", "dte": 28})
        _order(conn, 3, event="filled", long_term={"direction": "up", "entry_record": WITH_REACH}, exit_=True)
        _order(conn, 4, event="filled", long_term={"direction": "up", "entry_record": WITH_REACH}, strategy="opening_drive")
        _order(conn, 5, event="filled", long_term={"direction": "up", "entry_record": WITH_REACH}, venue="simulator")
        _order(conn, 6, event="filled", long_term={"direction": "up", "entry_record": WITH_REACH}, day=DAY + dt.timedelta(days=1))
    ro = _ledger(tmp_path, fill)
    try:
        lines = rl.day_lines(ro, DAY)
    finally:
        ro.close()
    head, rows = lines[0], lines[1:]
    assert head.startswith("Reachable range of the day's long_term buys") and len(rows) == 3, lines
    assert all(r.startswith("  - ") for r in rows)
    assert "09:40:00 ET (filled)" in rows[0] and "0.339%" in rows[0] and "339 minutes" in rows[0]
    assert "09:41:00 ET (cancelled)" in rows[1] and "not recorded (the order is older than the field)" in rows[1]
    assert "09:42:00 ET (cancelled)" in rows[2] and "unknown (the order carries no entry record" in rows[2]


def test_the_review_listed_nothing_when_the_events_could_not_be_read():
    conn = sqlite3.connect(":memory:")                  # no order_events table: the read raises sqlite3.Error
    conn.row_factory = sqlite3.Row
    unreadable = rl.day_lines(conn, DAY)
    assert len(unreadable) == 1 and "could not be read" in unreadable[0] and unreadable[0].startswith("Reachable range of the day's long_term buys")
    none_today = rl.day_lines(_empty_ledger(), DAY)
    assert len(none_today) == 1 and "no long_term entry order on this day" in none_today[0]


def test_the_review_section_read_the_wrong_day(tmp_path):
    def fill(conn):
        _order(conn, 0, event="filled", long_term={"direction": "up", "entry_record": WITH_REACH}, day=DAY + dt.timedelta(days=1))
    ro = _ledger(tmp_path, fill)
    try:
        assert "no long_term entry order on this day" in rl.day_lines(ro, DAY)[0]
        assert len(rl.day_lines(ro, DAY + dt.timedelta(days=1))) == 2
    finally:
        ro.close()


# ---------------------------------------------------------------------------------------------------------- the command


def _script_module():
    spec = importlib.util.spec_from_file_location("eod_review_script_for_the_reach", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def test_the_review_script_never_called_the_reach_lines():
    """The call path from the entry point: ``main`` imports the module LOCALLY (the shared import line is not edited), calls
    ``reach_lines.day_lines(conn, day)`` inside one ``try`` whose ``except`` writes a 'not built' line, and adds the lines to
    ``entry_context``, after the F10 block and before the invariants block."""
    text = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(text)
    main = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "main")
    # the innermost try: the one whose own body starts with the local import (the big try of ``main`` holds it too, one level out)
    tries = [n for n in ast.walk(main) if isinstance(n, ast.Try)
             and any(isinstance(b, ast.ImportFrom) for b in n.body)
             and any(isinstance(c, ast.Call) and ast.unparse(c).startswith("reach_lines.day_lines(") for b in n.body for c in ast.walk(b))]
    assert len(tries) == 1, "exactly one try holds the local import and the reach lines"
    block = tries[0]
    assert any(isinstance(b, ast.ImportFrom) and b.module == "tbot." + "research" and [a.name for a in b.names] == ["reach_lines"] for b in block.body), \
        "the import is local, inside the try, so a failed import is a 'not built' line"
    assert len(block.handlers) == 1 and ast.unparse(block.handlers[0].type) == "Exception"
    assert "not built" in ast.unparse(block.handlers[0])
    assert "reach_lines" not in text.split("def main")[0], "the shared import block must not be edited"
    for word in ("INSERT", "UPDATE", "DELETE", "DROP", ".commit(", "executescript", "executemany", "journal_mode"):
        assert word not in text
    assert text.index("desk_fates.day_lines(") < text.index("reach_lines.day_lines(") < text.index("daily_invariants.day_results(")
    assert "entry_context=(*review.entry_context" in text


def _write_ledger(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    ledger = make_ledger(data / "tbot.sqlite3")

    def fill(conn):
        _order(conn, 0, event="filled", long_term={"direction": "up", "dte": 28, "entry_record": WITH_REACH})

    seed(ledger, fill)
    return data


def _run_script(script, tmp_path, data):
    out = tmp_path / "out"
    rc = script.main(["--date", DAY.isoformat(), "--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))],
                     now=AFTER_CLOSE)
    return rc, (out / f"{DAY.isoformat()}.md")


def test_the_report_had_no_reachable_range_section(tmp_path):
    """The whole command on a real-schema ledger holding one entry order with a reach group: the report carries the section, after the entry
    context of the day's buys."""
    script = _script_module()
    rc, report = _run_script(script, tmp_path, _write_ledger(tmp_path))
    assert rc == script.EXIT_OK
    text = report.read_text(encoding="utf-8")
    assert "Reachable range of the day's long_term buys" in text and "339 minutes" in text and "0.339%" in text, text[:3000]
    assert text.index("Entry context of the day's long_term buys") < text.index("Reachable range of the day's long_term buys")


def test_a_fault_in_the_reach_section_killed_the_report(tmp_path, monkeypatch):
    """A raise in ``day_lines``, and a failed import of the module: the report is still written, with a 'not built' line."""
    script = _script_module()

    def boom(*_a, **_k):
        raise RuntimeError("reach fault")

    with monkeypatch.context() as m:
        m.setattr(rl, "day_lines", boom)
        rc, report = _run_script(script, tmp_path / "a", _write_ledger_in(tmp_path / "a"))
    assert rc == script.EXIT_OK
    text = report.read_text(encoding="utf-8")
    assert "Reachable range of the day's long_term buys: not built (RuntimeError)" in text and "Entry context of the day's long_term buys" in text

    import tbot.research as research

    with monkeypatch.context() as m:
        m.delattr(research, "reach_lines")
        m.setitem(sys.modules, "tbot.research.reach_lines", None)
        rc2, report2 = _run_script(script, tmp_path / "b", _write_ledger_in(tmp_path / "b"))
    assert rc2 == script.EXIT_OK
    assert "Reachable range of the day's long_term buys: not built (" in report2.read_text(encoding="utf-8")


def _write_ledger_in(directory):
    directory.mkdir(parents=True, exist_ok=True)
    return _write_ledger(directory)
