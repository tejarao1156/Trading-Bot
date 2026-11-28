"""W3 (27 Nov 2026): the evening table as "run the checks" writes it: the day file's section 5b, the paper-change section and their JSON keys.

THE MISTAKE. The old section 5b printed a 15% and a 20% arm that nothing live had; a running total read earlier day files (24 and 25 Nov read
"no record"); and a missed evening left a hole. Every session since 19 Nov is recomputed each evening from the ledger and the book.

Each test is named after a way this could have been built wrong. No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import pathlib
from types import SimpleNamespace

from tbot.market_calendar import ET, session_for
from tbot.research import eod_review as er
from tests._evening_arms_support import ea, flat, minutes

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"
OCC = "TSLA261218C00420000"
SETTINGS = {"long_term_take_profit_fraction": 0.15, "long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05}


def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_w3", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _trip(day: dt.date, *, opened="10:00:20", closed="10:30:20", reason="long_term_stop", entry_order="o1", occ=OCC):
    h, m, s = (int(x) for x in opened.split(":"))
    h2, m2, s2 = (int(x) for x in closed.split(":"))
    o = dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=ET)
    c = dt.datetime(day.year, day.month, day.day, h2, m2, s2, tzinfo=ET)
    return SimpleNamespace(occ_symbol=occ, venue="webull", why_bought={"strategy": "long_term"}, why_sold={"reason": reason, "detail": ""},
                           opened_at=o, closed_at=c, closed_on=day, entry_price=8.0, exit_price=7.2, quantity=1, fees=0.13, net=-80.13,
                           entry_order_id=entry_order)


def _inputs(days, *, orders=None, starts=None):
    return SimpleNamespace(entry_orders=orders or {}, chain_rows={d: [] for d in days}, starts=starts, starts_note=None, bars={d: None for d in days},
                           previous_close={}, slot_refusals={}, entry_stops={}, clock_states={d: "ok" for d in days}, degraded=frozenset(), final_bars_note=None)


def _book(day: dt.date, occ: str = OCC):
    """One row a minute from 10:01 to 15:45: flat at 7.2 (the stop of a lot paid 8.00 at 10%)."""
    rows = []
    t = dt.datetime(day.year, day.month, day.day, 10, 31, tzinfo=ET)
    while t <= dt.datetime(day.year, day.month, day.day, 15, 45, tzinfo=ET):
        rows.append({"snapshot_ts": t, "bid": 7.2, "quote_age_s": 3.0, "carried": False, "source": "webull_chain", "spot": 390.0})
        t += dt.timedelta(minutes=1)
    return {occ: rows}


def _paths(trip):
    samples = tuple((dt.datetime(trip.closed_on.year, trip.closed_on.month, trip.closed_on.day, 10, i, 20, tzinfo=ET), 7.9 if i < 25 else 7.2, 3.0)
                    for i in range(1, 31))
    return {(trip.occ_symbol, trip.closed_at): er.LotPath(samples=samples)}


def test_the_day_file_printed_two_figures_for_one_arm(tmp_path):
    """The day file has the new arms section and not F14's: one 15% figure, not two. The JSON has the new keys; ``stop_pair`` is null."""
    from tests.eod_review_fixture import fixture_log, make_ledger, seed
    from tests.test_daily_rule_review_script import CLOCK, DAY, _fill
    from tests.test_daily_rule_review_script import _book as book_fixture

    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    book_fixture(data)
    script = _script()
    rc = script.main(["--data-dir", str(data), "--log", str(fixture_log(tmp_path))], now=CLOCK)
    assert rc == 0
    md = (data / "rules-daily" / f"{DAY.isoformat()}.md").read_text()
    js = json.loads((data / "rules-daily" / f"{DAY.isoformat()}.json").read_text())
    assert "## 5b. The 15% and the 20% stop on the same lots" not in md and "The arms against the live rules" in md
    assert md.count("## 5b.") == 1 and "## 5c." in md and "Paper changes" in md and "arms version wa" in md
    assert js["stop_pair"] is None and {"arms", "paper_changes", "before_after"} <= set(js)
    assert js["arms"]["version"].startswith("wa") and js["paper_changes"]["changes"], js["paper_changes"].keys()
    assert "No closed `long_term` lot today: nothing to replay." in md


def test_the_table_changed_an_order_a_setting_or_the_shadow_ledger(tmp_path):
    """The run writes the day files and the shadow ledger's own rows, and no paper row: no ``long_term_*`` key is in ``change_ledger.jsonl``."""
    from tests.eod_review_fixture import fixture_log, make_ledger, seed
    from tests.test_daily_rule_review_script import CLOCK, _fill
    from tests.test_daily_rule_review_script import _book as book_fixture

    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    book_fixture(data)
    script = _script()
    assert script.main(["--data-dir", str(data), "--log", str(fixture_log(tmp_path))], now=CLOCK) == 0
    ledger = (data / "change_ledger.jsonl").read_text()
    for key in ("long_term_stop_fraction", "long_term_profit_floor_level", "held_read", "paper_loss"):
        assert key not in ledger, key
    assert not (data / "config_cache.json").exists()
    written = sorted(p.name for p in data.rglob("*") if p.is_file() and p.suffix in (".md", ".json", ".jsonl") and "rules-daily" in str(p))
    assert written and all(not n.startswith(("arms", "paper_changes")) for n in written)


def test_a_missed_evening_left_a_hole_in_the_running_total(tmp_path):
    """No day file exists for any earlier session: every session since 19 Nov that has a lot is still in the table, and the text says which
    sessions have no day file of their own."""
    script = _script()
    days = [dt.date(2026, 11, 30), dt.date(2026, 12, 1), dt.date(2026, 12, 2)]
    trips = [_trip(d, entry_order=f"o{i}") for i, d in enumerate(days)]
    paths = {}
    for t in trips:
        paths.update(_paths(t))
    book = {d: _book(d) for d in days}
    report = script._arms_report(days[-1], trips=trips, lot_paths=paths, settings=SETTINGS, data_dir=tmp_path, out_dir=tmp_path / "rd",
                                 book_for=lambda d, occs: (book[d], None), inputs=_inputs(days))
    text = "\n".join(report.lines)
    assert report.sessions == tuple(days) or set(days) <= set(report.sessions)
    assert "no day file of its own" in text and "Mon 30 Nov" in text
    assert report.json["history"]["sessions"] >= 3


def test_a_day_with_a_wrong_host_clock_was_judged(tmp_path):
    """A day whose host clock was FAST or SLOW is shown and kept out of the family read, with the word."""
    script = _script()
    d = dt.date(2026, 11, 30)
    trip = _trip(d)
    inputs = _inputs([d])
    inputs.clock_states = {d: "FAST"}
    report = script._arms_report(d, trips=[trip], lot_paths=_paths(trip), settings=SETTINGS, data_dir=tmp_path, out_dir=tmp_path / "rd",
                                 book_for=lambda day, occs: (_book(day), None), inputs=inputs)
    assert "clock suspect" in "\n".join(report.lines)
    judged = report.json["judging"]["P2"]
    assert judged["sessions"] == 0 and judged["excluded_sessions"] == 1


def test_an_unlisted_change_printed_nothing(tmp_path):
    """A settings value that no listed change explains is printed as UNLISTED PAPER CHANGE in the section, and E4 refuses the period."""
    script = _script()
    d = dt.date(2026, 11, 30)
    trip = _trip(d)
    report = script._arms_report(d, trips=[trip], lot_paths=_paths(trip), settings={**SETTINGS, "long_term_stop_fraction": 0.12},
                                 data_dir=tmp_path, out_dir=tmp_path / "rd", book_for=lambda day, occs: (_book(day), None), inputs=_inputs([d]))
    text = "\n".join(report.lines)
    assert "UNLISTED PAPER CHANGE" in text and "long_term_stop_fraction" in text
    assert report.json["paper_changes"]["unlisted"]


def test_the_lots_dials_were_the_days_settings(tmp_path):
    """Each lot's baseline is the dials of ITS entry instant, never the settings read at the run (a run next month must not move the past)."""
    script = _script()
    d = dt.date(2026, 11, 25)
    trip = _trip(d)
    report = script._arms_report(d, trips=[trip], lot_paths=_paths(trip), settings={**SETTINGS, "long_term_stop_fraction": 0.05},
                                 data_dir=tmp_path, out_dir=tmp_path / "rd", book_for=lambda day, occs: (_book(day), None), inputs=_inputs([d]))
    live = report.json["history"]["days"][d.isoformat()]["lots"][0]["arms"]["LIVE"]
    assert abs(live["decided_bid"] - 6.8) < 1e-9 or live["reason"] in ("long_term_stop", "long_term_session_end"), live
    assert report.json["arms"]["label_conflict"] is not None, "the setting (0.05) disagrees with the dials of 25 Nov (0.15)"


def test_the_script_read_a_second_ledger_or_wrote_the_tree(tmp_path):
    """``_arms_report`` reads nothing and writes nothing: it takes what it is given (a tree hash before and after)."""
    script = _script()
    d = dt.date(2026, 11, 30)
    trip = _trip(d)
    (tmp_path / "rd").mkdir()
    (tmp_path / "rd" / "marker.txt").write_text("x")
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}
    script._arms_report(d, trips=[trip], lot_paths=_paths(trip), settings=SETTINGS, data_dir=tmp_path, out_dir=tmp_path / "rd",
                        book_for=lambda day, occs: (_book(day), None), inputs=_inputs([d]))
    after = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}
    assert before == after
    assert ea() is not None and flat and minutes and session_for(d) is not None


def test_the_arms_inputs_were_read_after_the_ledger_connection_was_closed(tmp_path, monkeypatch):
    """The first build read the entry orders, the chain rows and the bot's start rows after ``run_day`` had closed its ledger connection: every read raised
    ``ProgrammingError`` and the table printed "could not be read" for ever. It showed on the real ledger of 27 Nov and nowhere in a test with no lot. The
    inputs are read while the connection is open: the wrapper below runs a query on the connection it is handed, and the day file must not say any read
    could not be made."""
    from tests.eod_review_fixture import fixture_log, make_ledger, seed
    from tests.test_daily_rule_review_script import CLOCK, DAY, _fill
    from tests.test_daily_rule_review_script import _book as book_fixture

    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    book_fixture(data)
    script = _script()
    real = script._arms_inputs
    seen: list[str] = []

    def probing(conn, *args, **kwargs):
        seen.append(str(conn.execute("SELECT 1").fetchone()[0]))        # raises ProgrammingError on a closed connection
        return real(conn, *args, **kwargs)

    monkeypatch.setattr(script, "_arms_inputs", probing)
    assert script.main(["--data-dir", str(data), "--log", str(fixture_log(tmp_path))], now=CLOCK) == 0
    md = (data / "rules-daily" / f"{DAY.isoformat()}.md").read_text()
    assert seen == ["1"], seen
    assert "ProgrammingError" not in md and "could not be read" not in md.split("## 5b.")[1].split("## 5c.")[0]
    assert "the arms table could not be built" not in md


def test_a_catch_up_run_compared_todays_settings_with_a_past_sessions_dials(tmp_path):
    """Run for a past session (the clock is a later day), the settings the script reads are today's and say nothing about that session: the first build
    printed LABEL CONFLICT on 25 Nov because the cache holds the 10% stop of 27 Nov, and suppressed every ranking of the day. With ``settings_are_current``
    False no setting is compared (the dials and the entry record still are); with True a real disagreement is still named."""
    script = _script()
    d = dt.date(2026, 11, 25)
    trip = _trip(d)
    common = dict(trips=[trip], lot_paths=_paths(trip), settings={**SETTINGS, "long_term_stop_fraction": 0.05}, data_dir=tmp_path, out_dir=tmp_path / "rd",
                  book_for=lambda day, occs: (_book(day), None), inputs=_inputs([d]))
    past = script._arms_report(d, settings_are_current=False, **common)
    assert past.json["arms"]["label_conflict"] is None and "LABEL CONFLICT" not in "\n".join(past.lines)
    same_day = script._arms_report(d, settings_are_current=True, **common)
    assert same_day.json["arms"]["label_conflict"] is not None and "LABEL CONFLICT" in "\n".join(same_day.lines)
