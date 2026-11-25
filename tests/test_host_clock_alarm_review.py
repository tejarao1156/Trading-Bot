"""HOST-CLOCK-ALARM (25 Nov 2026), the evening review: the day's fills with their leads and rest times, the interval and the state.

``tbot.research.host_clock_lines`` is called by ``scripts/eod_review.py`` and is not bot-loaded. A day with no usable fill is NOT MEASURED,
never ok; the interval is shown even where no alarm fires (the review is more sensitive than the alarm). Every test is named after the way it
goes wrong.
"""
from __future__ import annotations

import ast
import datetime as dt
import json

import pytest
from _host_clock_support import (
    DAY_23,
    DAY_24,
    FAST_THEN_FIXED,
    ROOT,
    add_fill,
    new_ledger,
    rows_today,
)

from tbot.research import host_clock_lines as hcl

SRC = ROOT / "src" / "tbot"
SCRIPT = ROOT / "scripts" / "eod_review.py"


# ============================================================================ the evening review
def _review_ledger(rows, **kw):
    conn = new_ledger()
    for row in rows:
        add_fill(conn, row, **kw)
    return conn


def test_the_review_hid_a_day_with_no_clock_reading():
    """A day with no fill, with fills that carry no send time and with fills the cycle clock stamped: 'not measured', with the count and
    the reasons, never a line that reads as ok."""
    empty = "\n".join(hcl.day_lines(new_ledger(), dt.date(2026, 11, 24)))
    assert "NOT MEASURED" in empty and "no fill" in empty and "FAST" not in empty and "state ok" not in empty.lower()

    conn = new_ledger()
    add_fill(conn, DAY_24[0], payload={"meta": {}})
    add_fill(conn, DAY_24[1], filled_at=DAY_24[1]["cycle_at"] or "2026-11-24T14:00:00.123456+00:00")
    text = "\n".join(hcl.day_lines(conn, dt.date(2026, 11, 24)))
    assert "NOT MEASURED" in text and "2 fills" in text and "none usable" in text
    assert "no timing" in text.lower() or "carries no timing" in text
    assert "cycle clock" in text


def test_the_review_printed_a_fast_day_as_a_number_and_a_right_day_as_an_interval():
    fast = hcl.day_lines(_review_ledger(DAY_23), dt.date(2026, 11, 23))
    text = "\n".join(fast)
    assert "FAST" in text and "+7.06" in text and "+7.80" in text and "8 fills" in text
    assert text.count("sent +") == 8, "every fill's lead was not printed"
    assert "0.989" in text and "sntp time.apple.com" in text and "negative" in text      # the rest time and the hand cross-check
    assert "more sensitive than the alarm" in text
    right = "\n".join(hcl.day_lines(_review_ledger(DAY_24), dt.date(2026, 11, 24)))
    assert "-0.27" in right and "+0.20" in right and "12 fills" in right and "sntp" not in right, right
    assert "lies between +7.06 and +7.80 s" in text and "lies between -0.27 and +0.20 s" in right, "the interval was printed the wrong way round"


def test_the_review_called_a_one_second_offset_quiet():
    """An offset of +1.0 s fires no alarm but the review's interval shows it: a lower edge above +1 s names the hand check."""
    rows = rows_today(day="2026-11-24", n=4, lead=1.3)
    for r in rows:
        r["rested_s"] = 0.4
    text = "\n".join(hcl.day_lines(_review_ledger(rows), dt.date(2026, 11, 24)))
    assert "+1.30" in text and "+1.70" in text, text
    assert "sntp time.apple.com" in text and "fires nothing" in text


def test_the_review_hid_that_the_offset_moved_in_the_day():
    """A clock fixed in the morning: the review says the day's stamps disagree, that the offset moved, what the newest orders put it at,
    and still lists every fill (the whole day's table) and the hand cross-check."""
    text = "\n".join(hcl.day_lines(_review_ledger(FAST_THEN_FIXED), dt.date(2026, 11, 24)))
    head = text.splitlines()[0]
    assert ": ok (" in head and "moved" in head, head
    assert "newest 3 of 11 orders put the offset between -0.30 and +0.49 s" in text, text
    assert text.count("sent +") == 4 and text.count("sent -") == 7, "the whole day's table was not printed"
    assert "sntp time.apple.com" in text, "a day whose clock moved is not a quiet day"


def test_the_review_printed_a_disagreeing_day_as_an_interval():
    """Stamps that disagree have no interval: 'between +30.00 and +0.00 s' runs backwards. The review says which edges clash."""
    rows = rows_today(day="2026-11-24", n=6, lead=-1.0)
    last = dt.datetime.fromisoformat(rows[-1]["filled_at"])
    rows = [*rows[:-1], dict(rows[-1], sent_at=(last + dt.timedelta(seconds=30)).isoformat())]
    text = "\n".join(hcl.day_lines(_review_ledger(rows), dt.date(2026, 11, 24)))
    assert "SUSPECT" in text and "disagree" in text and "between" not in text, text
    assert "above +30.00 s" in text and "below +0.00 s" in text, text


def test_the_review_printed_edges_that_cross_as_an_interval():
    """Edges that cross by less than the venue's jitter still read; the review says 'about', not 'between +0.30 and +0.14 s'."""
    first, second = rows_today(day="2026-11-24", n=2, lead=0.30)
    first["rested_s"] = 0.05
    filled = dt.datetime.fromisoformat(second["filled_at"])
    second = dict(second, sent_at=(filled - dt.timedelta(seconds=0.5)).isoformat(), rested_s=0.64)
    text = "\n".join(hcl.day_lines(_review_ledger([first, second]), dt.date(2026, 11, 24)))
    assert "lies about +0.22 s" in text and "between +0.30" not in text, text


def test_the_review_ran_a_clock_section_that_raised():
    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("no ledger")

    lines = hcl.unbuilt_line(RuntimeError("no ledger"))
    assert lines and "could not be built" in lines[0] and "RuntimeError" in lines[0]
    with pytest.raises(RuntimeError):
        hcl.day_lines(Broken(), dt.date(2026, 11, 24))          # the script wraps this call; the module itself does not hide it


def test_the_review_script_never_called_the_clock_lines():
    """The call path from the entry point: the script calls the module's ``day_lines`` inside its own ``try`` with ``unbuilt_line`` as the
    answer to a failure, and adds the lines to the report."""
    text = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(text)
    calls = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert any(c.startswith("host_clock_lines.day_lines(") for c in calls), calls
    assert any(c.startswith("host_clock_lines.unbuilt_line(") for c in calls)
    assert "host_clock_lines" in text.split("def main")[0], "the script does not import the module"
    for word in ("INSERT", "UPDATE", "DELETE", "DROP", ".commit(", "executescript", "executemany", "journal_mode"):
        assert word not in text


def test_the_report_had_no_host_clock_section(tmp_path):
    """The whole command, on a real-schema ledger holding one fast day: the report file says it, in the data-quality section."""
    import importlib.util

    from tests.eod_review_fixture import AFTER_CLOSE, fixture_log, make_ledger

    spec = importlib.util.spec_from_file_location("eod_review_script_for_the_clock", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    data = tmp_path / "data"
    data.mkdir()
    ledger = make_ledger(data / "tbot.sqlite3")
    import sqlite3
    conn = sqlite3.connect(ledger)
    conn.execute("PRAGMA foreign_keys=OFF")
    cid = conn.execute("SELECT contract_id FROM option_contract LIMIT 1").fetchone()
    for row in rows_today(day="2026-11-18", n=2, lead=7.0):
        conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) "
                     "VALUES (?,?,?,?,?,?,?,?)", (row["order_id"], cid[0] if cid else 1, 1, 1.0, 0.0, row["filled_at"],
                                                  "k-" + row["order_id"], "webull"))
        conn.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key, venue) "
                     "VALUES (?,?,?,?,?,?,?,?)", (row["order_id"], 0, "filled",
                                                  json.dumps({"timing": {"sent_at": row["sent_at"], "rested_s": 1.0}}),
                                                  row["cycle_at"], row["cycle_at"], "e-" + row["order_id"], "webull"))
    conn.commit()
    conn.close()
    out = tmp_path / "out"
    rc = script.main(["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))],
                     now=AFTER_CLOSE)
    assert rc == script.EXIT_OK
    report = (out / "2026-11-18.md").read_text(encoding="utf-8")
    assert "Host clock" in report and "FAST" in report and "+7.00" in report, report[:3000]
    assert report.index("Host clock") < report.index("## 2. What each strategy did"), "the clock section is not in the data-quality part"


def test_the_clock_lines_module_reached_the_live_desk():
    """The review module is read by the review only: no order module imports it (``tests/test_eod_review_cannot_reach_the_live_desk.py``
    lists it); it imports the alarm's reader and the exchange zone and nothing that trades."""
    path = SRC / "research" / "host_clock_lines.py"
    imported = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported |= {f"{node.module}.{a.name}" for a in node.names}
    tbot_imports = {m for m in imported if m.startswith("tbot")}
    assert tbot_imports <= {"tbot.ops", "tbot.ops.clock_lead", "tbot.market_calendar", "tbot.market_calendar.ET"}, imported
    assert "tbot.ops.clock_lead" in tbot_imports
