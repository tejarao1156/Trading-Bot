"""The lot clock replay (LOT-CLOCK A2): what the position's clock did, priced on the lot's own.

``scripts/replay_lot_clock.py`` counts the lots the position's clock sold early and, for each
one that has a recorded Webull book, prices the sale its own two hours would have made at the
recorded bid against the real fill. It is read-only and changes nothing the bot buys, sells or
sizes. Below 30 independent observations it is a design decision, not a finding, and its exit
code says so.

``tests/fixtures/lot_clock_webull_paths.json`` is the frozen record (93 ledger fills and the
recorded ``webull_chain`` book of the 14 Webull-book lots), made by the script's own
``--write-fixture``. Every figure asserted from it is the research's
(``docs/audit/research/lot-clock.md`` sections 2.1 to 2.5).
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import tbot.risk.exit_arms as exit_arms
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.storage.db import connect, migrate
from tests.test_option_book_replay import OCC, OPEN, SESSION, _row, _write

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "replay_lot_clock.py"
FIXTURE = ROOT / "tests" / "fixtures" / "lot_clock_webull_paths.json"
ET = ZoneInfo("America/New_York")


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("replay_lot_clock_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod        # dataclasses look their module up by name
    try:
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.modules.pop(spec.name, None)


@pytest.fixture(scope="module")
def frozen(script):
    return script.from_fixture(json.loads(FIXTURE.read_text()))


@pytest.fixture(scope="module")
def anchored(script, frozen):
    fills, decisions, recorded, degraded = frozen
    return script.run(fills, decisions, recorded, degraded=degraded)


# --------------------------------------------------------------------------- the anchors
def test_the_lot_clock_replay_no_longer_reproduces_the_two_replayable_lots(script, anchored):
    """Research sections 2.1 to 2.5: 44 lots / 31 positions / 13 add-ons / 4 cut short, by 52.9,
    61.0, 32.9 and 67.0 minutes; the two lots with a recorded Webull book differ from the real sale
    by -15.00 / -16.00 (28 Sep) and +4.00 / +4.00 (29 Sep), -11.00 and -12.00 together; two
    windows are replayable; the other two cut lots are listed, not estimated."""
    res = anchored
    s = res.census.summary()
    assert (s.lots, s.positions, s.add_ons, s.clock_cut) == (44, 31, 13, 4)
    assert sorted(round(c.lot.clock_cut_short_minutes, 1) for c in res.cut) == [
        32.9, 52.9, 61.0, 67.0]
    assert [c.lot.bought_at.date().isoformat() for c in res.replayed] == ["2026-09-28", "2026-09-29"]
    assert [(c.diff_s0, c.diff_s1) for c in res.replayed] == [(-15.00, -16.00), (4.00, 4.00)]
    assert [c.sale.bid_s0 for c in res.replayed] == [0.71, 0.95]
    assert [c.sale.bid_s1 for c in res.replayed] == [0.70, 0.95]
    assert res.sum_s0 == pytest.approx(-11.00) and res.sum_s1 == pytest.approx(-12.00)
    assert res.n_s1 == 2
    assert res.replayed_windows == 2 and res.replayed_days == 2
    unreplayable = [c for c in res.cut if not c.replayed]
    assert len(unreplayable) == 2
    assert all("no recorded webull_chain book" in c.not_replayable for c in unreplayable)
    assert all(c.sale is None and c.diff_s0 is None for c in unreplayable)
    # section 2.5's table
    assert (res.windows_all, res.windows_with_book, res.windows_add_ons, res.windows_cut) == (
        20, 6, 8, 4)
    assert res.lots_with_book == 14


def test_the_lot_clock_report_named_what_it_measured(script, anchored):
    out = script.render(anchored)
    assert "Below 30 independent observations this is a design decision, not a finding." in out
    assert "-15.00" in out and "+4.00" in out and "-11.00" in out and "-12.00" in out
    assert "not replayable" in out
    assert "THETA, the trailing stop and the 2-to-4-hour hold extension: not modelled" in out
    assert "INSUFFICIENT" in out
    assert "no stop or target level reached" in out


def test_the_lot_clock_report_called_an_insufficient_sample_better_or_worse(script, anchored):
    """Two observations of opposite sign are a description. While below the floors the report
    carries no verdict word."""
    out = script.render(anchored).lower()
    for word in ("better", "worse", "wins", "loses", "improve", "recommend"):
        assert word not in out, word


# --------------------------------------------------------------------------- the exit code
def test_the_lot_clock_replay_hid_an_insufficient_sample_in_its_exit_code(script, capsys):
    """Exit 4 below the floors (and when nothing was replayed), never 0, so a cron job or a
    ``&&`` cannot read an insufficient run as a measurement."""
    assert script.INSUFFICIENT_EXIT == 4
    assert script.main(["--fixture", str(FIXTURE)]) == 4
    assert "INSUFFICIENT" in capsys.readouterr().out


def test_the_lot_clock_replay_exited_four_when_nothing_was_replayed(script, tmp_path, capsys,
                                                                   monkeypatch):
    """A run that replayed nothing is not a run that reached the floor, even if the floors were
    zero: it exits 4 and says so."""
    monkeypatch.setattr(script, "MIN_WINDOWS", 0)
    monkeypatch.setattr(script, "MIN_DAYS", 0)
    doc = json.loads(FIXTURE.read_text())
    doc["lots"] = []
    path = tmp_path / "no_book.json"
    path.write_text(json.dumps(doc))
    assert script.main(["--fixture", str(path)]) == 4
    out = capsys.readouterr().out
    assert "NOTHING WAS REPLAYED" in out
    assert "INSUFFICIENT: the replayed" not in out


def test_the_lot_clock_replay_said_not_measured_as_zero(script, tmp_path, capsys):
    """No add-on sold by the position clock is 'not measured', never a 0 that reads as a finding."""
    doc = json.loads(FIXTURE.read_text())
    doc["decisions"] = [dict(d, reason="stop") for d in doc["decisions"]]
    path = tmp_path / "none_cut.json"
    path.write_text(json.dumps(doc))
    assert script.main(["--fixture", str(path)]) == 4
    assert "not measured: no add-on was sold by the position clock" in capsys.readouterr().out


def test_the_lot_clock_replay_failed_the_run_at_the_floor(script, monkeypatch, capsys):
    """The exit is 0 only at the floor: with the floors lowered to what the frozen record
    reaches, the same run exits 0 and says it is a description. Proves 4 is the verdict and not a
    constant."""
    monkeypatch.setattr(script, "MIN_WINDOWS", 2)
    monkeypatch.setattr(script, "MIN_DAYS", 2)
    assert script.main(["--fixture", str(FIXTURE)]) == 0
    assert "AT THE FLOOR" in capsys.readouterr().out


def test_the_lot_clock_replay_retyped_the_floors(script):
    """The 30 windows, the 15 trading days and the independence sweep are the repository's own,
    imported: no bare 30 or 15 in the script, and the names are the imported objects."""
    assert script.MIN_WINDOWS == MIN_SAMPLE == 30
    assert script.MIN_DAYS == MIN_TRADING_DAYS == 15
    assert script.independent_window_count is exit_arms.independent_window_count
    tree = ast.parse(SCRIPT.read_text())
    numbers = {n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and type(n.value) in (int, float)}
    assert 30 not in numbers and 15 not in numbers and 30.0 not in numbers
    bound = {t.id: node.value.id for node in ast.walk(tree) if isinstance(node, ast.Assign)
             and isinstance(node.value, ast.Name) for t in node.targets
             if isinstance(t, ast.Name)}
    assert bound["MIN_WINDOWS"] == "MIN_SAMPLE" and bound["MIN_DAYS"] == "MIN_TRADING_DAYS"


def test_the_lot_clock_replay_raised_on_a_naive_ledger_time(script, tmp_path, capsys):
    """A naive time is an error, not a default-to-UTC; the script refuses with exit 2 and a line
    on stderr, it does not print a clean-looking report or raise a traceback."""
    doc = json.loads(FIXTURE.read_text())
    doc["fills"][3]["at"] = "2026-09-15T09:54:03"
    path = tmp_path / "naive.json"
    path.write_text(json.dumps(doc))
    assert script.main(["--fixture", str(path)]) == script.REFUSED_EXIT == 2
    captured = capsys.readouterr()
    assert "REFUSED" in captured.err and "timezone" in captured.err
    assert captured.out == ""


# --------------------------------------------------------------------------- the pricing
def et(day: int, hour: int, minute: int, second: int = 0, month: int = 9) -> dt.datetime:
    return dt.datetime(2026, month, day, hour, minute, second, tzinfo=ET)


def recorded(script, obs, *, entry_at=None, entry_price=0.83, exit_price=0.86,
             venue="webull", occ="TSLA261002P00335000"):
    """A recorded lot bought 28 Sep 10:21 ET and sold at ``exit_price``; ``obs`` are
    ``(cycle clock, bid, ask)`` triples."""
    entry_at = entry_at or et(28, 10, 21)
    return script.RecordedLot(
        lot_id="x", venue=venue, occ=occ, right="P", qty=1, entry_at=entry_at,
        entry_price=entry_price, exit_at=entry_at + dt.timedelta(minutes=87),
        exit_price=exit_price, exit_reason="time",
        ledger_net=round((exit_price - entry_price) * 100.0 - 0.12, 2), actual_idx=0,
        obs=[(clock, bid, ask, 0.0) for clock, bid, ask in obs], spot=[])


def test_the_lot_clock_replay_read_a_snapshot_before_it_was_ingested(script):
    """The lot's own limit ends at 12:21:00. The snapshot whose cycle clock is 12:20:57 was INGESTED
    at 12:21:03, after the limit: the engine could not have decided on it. Selling on a snapshot
    that had not arrived yet prices the sale 60 seconds early."""
    rec = recorded(script, [
        (et(28, 12, 19, 57), 0.80, 0.82),
        (et(28, 12, 20, 57), 0.60, 0.62),      # clock 12:20:57 < 12:21:00: not yet the deadline
        (et(28, 12, 21, 57), 0.70, 0.72),      # the first cycle at or after it
        (et(28, 12, 22, 57), 0.75, 0.77),
    ])
    sale = script.per_lot_sale(rec, max_hold_hours=2.0, rules=script.replay_rules())
    assert sale.deadline == et(28, 12, 21)
    assert sale.index == 2 and sale.fired_at == et(28, 12, 21, 57)
    assert (sale.bid_s0, sale.bid_s1) == (0.70, 0.75)
    assert sale.reason == "time"
    assert sale.net_s0 == pytest.approx((0.70 - 0.83) * 100 - 0.12)


def test_the_lot_clock_replay_priced_a_sale_at_a_mid(script):
    """An unreadable bid is unknown: the sale waits for the next readable bid and S1 is unknown
    when the snapshot after it has none. It is never a mid (0.77 here), never a zero and never
    the ask; a bid of 0.0 is not a price either."""
    rec = recorded(script, [
        (et(28, 12, 21, 30), None, 0.80),      # no bid
        (et(28, 12, 22, 30), 0.0, 0.80),       # a zero bid is not a price
        (et(28, 12, 23, 30), 0.70, 0.74),
        (et(28, 12, 24, 30), None, 0.76),      # the next snapshot has no bid: S1 unknown
    ])
    sale = script.per_lot_sale(rec, max_hold_hours=2.0, rules=script.replay_rules())
    assert sale.index == 2 and sale.bid_s0 == 0.70
    assert sale.bid_s1 is None and sale.net_s1 is None
    assert sale.net_s0 == pytest.approx((0.70 - 0.83) * 100 - 0.12)

    nothing = recorded(script, [(et(28, 12, 21, 30), None, 0.80), (et(28, 12, 22, 30), None, 0.8)])
    assert script.per_lot_sale(nothing, max_hold_hours=2.0,
                               rules=script.replay_rules()).index is None


def test_the_lot_clock_replay_let_a_cut_lot_outlive_the_flatten(script):
    """A lot bought at 15:00 has its own two hours end on the next morning, but the session-end
    flatten (15:40) always wins: the sale is the first cycle at or after 15:40 that day, not
    Tuesday's."""
    rec = recorded(script, [
        (et(28, 15, 38, 30), 0.80, 0.82),
        (et(28, 15, 40, 30), 0.66, 0.68),      # the first cycle at the flatten
        (et(28, 15, 41, 30), 0.64, 0.66),
        (et(29, 10, 31, 0), 0.99, 1.01),       # Tuesday, after the lot's own deadline
    ], entry_at=et(28, 15, 0))
    sale = script.per_lot_sale(rec, max_hold_hours=2.0, rules=script.replay_rules())
    assert sale.deadline == et(29, 10, 30)
    assert sale.stop_at == et(28, 15, 40)
    assert sale.reason == "session_end"
    assert sale.index == 1 and (sale.bid_s0, sale.bid_s1) == (0.66, 0.64)


def test_the_lot_clock_replay_reads_the_bid_range_for_the_other_rules(script):
    rec = recorded(script, [
        (et(28, 11, 0, 30), 0.40, 0.42),       # -52%: a stop level reached before the limit
        (et(28, 12, 21, 30), 0.70, 0.72),
        (et(28, 12, 22, 30), 0.70, 0.72),
    ])
    sale = script.per_lot_sale(rec, max_hold_hours=2.0, rules=script.replay_rules())
    assert (sale.bid_low, sale.bid_high) == (0.40, 0.70)


def test_the_lot_clock_replay_replayed_a_simulator_lot_as_a_webull_one(script):
    """A recorded lot of another venue is not a Webull lot's book: the cut lot is listed as having
    none, never priced from it."""
    from tbot.risk.lot_clock import ExitDecision, FillRow
    occ = "TSLA261002P00335000"
    fills = [FillRow("b1", occ, 1, 0.95, 0.05, et(28, 9, 47), "webull"),
             FillRow("b2", occ, 1, 0.83, 0.05, et(28, 10, 21), "webull"),
             FillRow("s1", occ, -1, 0.90, 0.07, et(28, 11, 47, 38), "webull"),
             FillRow("s2", occ, -1, 0.86, 0.07, et(28, 11, 48, 38), "webull")]
    decisions = {"s1": ExitDecision(et(28, 11, 47, 30), "time"),
                 "s2": ExitDecision(et(28, 11, 48, 30), "time")}
    obs = [(et(28, 12, 21, 30), 0.70, 0.72), (et(28, 12, 22, 30), 0.69, 0.71)]
    web = script.run(fills, decisions, [recorded(script, obs)], degraded=[])
    sim = script.run(fills, decisions, [recorded(script, obs, venue="simulator")], degraded=[])
    assert [c.replayed for c in web.cut] == [True]
    assert [c.replayed for c in sim.cut] == [False]
    assert "no recorded webull_chain book" in sim.cut[0].not_replayable
    assert sim.lots_with_book == 0


def _two_overlapping_cut_lots(script, *, days=(28, 28)):
    from tbot.risk.lot_clock import ExitDecision, FillRow
    fills, decisions, lots = [], {}, []
    for n, (occ, day) in enumerate(zip(("TSLA261002P00335000", "TSLA261002P00340000"), days,
                                       strict=True)):
        a = f"a{n}"
        b1, b2 = et(day, 9, 30 + 5 * n), et(day, 10, 0 + 5 * n)
        sold = b2 + dt.timedelta(minutes=90)
        fills += [FillRow(a + "b1", occ, 1, 0.95, 0.05, b1, "webull"),
                  FillRow(a + "b2", occ, 1, 0.83, 0.05, b2, "webull"),
                  FillRow(a + "s1", occ, -1, 0.90, 0.07, sold + dt.timedelta(seconds=-52), "webull"),
                  FillRow(a + "s2", occ, -1, 0.86, 0.07, sold + dt.timedelta(seconds=8), "webull")]
        decisions[a + "s1"] = ExitDecision(sold - dt.timedelta(seconds=60), "time")
        decisions[a + "s2"] = ExitDecision(sold, "time")
        deadline = b2 + dt.timedelta(minutes=120)
        lots.append(recorded(script, [(deadline + dt.timedelta(seconds=30), 0.70, 0.72),
                                      (deadline + dt.timedelta(seconds=90), 0.69, 0.71)],
                             entry_at=b2, occ=occ))
    return fills, decisions, lots


def test_the_lot_clock_replay_counted_overlapping_windows_as_independent(script):
    """Two cut lots on two contracts held at the same time (10:00 to 12:00 and 10:05 to 12:05) are
    ONE independent window, not two: the sweep keeps a window only when it starts at or after the
    last kept window's end. The floor is on windows, not on lots."""
    res = script.run(*_two_overlapping_cut_lots(script), degraded=[])
    assert len(res.replayed) == 2
    assert res.replayed_windows == 1
    assert res.replayed_days == 1
    apart = script.run(*_two_overlapping_cut_lots(script, days=(28, 29)), degraded=[])
    assert apart.replayed_windows == 2 and apart.replayed_days == 2


# --------------------------------------------------------------------------- the recorded book
def _synthetic_record(tmp_path, *, delayed_row_first: bool = True):
    """A ledger and a recorded book on 2026-09-18 (a Friday, EDT): lot 1 bought 09:35, lot 2 bought
    10:05, both sold by TIME at 11:36 and 11:37 (lot 2 after 92 of its 120 minutes). The book is
    one Webull snapshot a minute at bid 0.90 except the lot's own limit (12:05) at 0.70 and the
    next at 0.65, and a delayed tier at 0.10 on the same snapshots that comes first in the file."""
    day_open = OPEN
    book = []
    for m in range(1, 200):
        true_at = day_open + dt.timedelta(minutes=m)
        bid = 0.90
        if m == 155:           # 16:05 UTC = 12:05 ET: the lot's own limit
            bid = 0.70
        if m == 156:
            bid = 0.65
        web = _row(true_at=true_at, bid=bid, ask=round(bid + 0.02, 2), source="webull_chain",
                   spot=370.0 + m / 100, age_s=0.0, quote_age_s=3.0)
        web["ingest_ts"] = web["snapshot_ts"] + dt.timedelta(seconds=8)
        delayed = _row(true_at=true_at, bid=0.10, ask=0.12, source="cboe_delayed",
                       spot=999.0, age_s=0.0)
        delayed["ingest_ts"] = delayed["snapshot_ts"] + dt.timedelta(seconds=8)
        book += [delayed, web] if delayed_row_first else [web, delayed]
    book_dir = tmp_path / "pq"
    _write(book_dir, book)

    path = tmp_path / "ledger.sqlite3"
    conn = connect(path)
    migrate(conn)
    entry1 = OPEN + dt.timedelta(minutes=5)
    entry2 = OPEN + dt.timedelta(minutes=35)
    sold1 = OPEN + dt.timedelta(minutes=126, seconds=8)
    sold2 = OPEN + dt.timedelta(minutes=127, seconds=8)
    conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (?, 'TSLA', '2026-09-21', 375.0, 'C', "
        "'TSLA', ?, ?)", (OCC, entry1.isoformat(), entry1.isoformat()))
    cid = conn.execute("SELECT contract_id FROM option_contract").fetchone()[0]
    for n, (order, qty, price, fees, at, venue) in enumerate([
            ("secret-b1", 1, 0.95, 0.05, entry1, "webull"),
            ("secret-b2", 1, 0.90, 0.05, entry2, "webull"),
            ("secret-s1", -1, 0.92, 0.07, sold1, "webull"),
            ("secret-s2", -1, 0.80, 0.07, sold2, "webull"),
            ("sim-1", 1, 5.00, 0.0, entry1, "simulator")]):
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (order, cid, qty, price, fees, at.isoformat(), f"k{n}", venue))
    for order, decided, filled in (("secret-s1", sold1 - dt.timedelta(seconds=8) - dt.timedelta(seconds=1),
                                    sold1), ("secret-s2", sold2 - dt.timedelta(seconds=8), sold2)):
        conn.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
            "recorded_at, idempotency_key, venue) VALUES (?, 1, 'submitted', '{}', ?, ?, ?, "
            "'webull')", (order, decided.isoformat(), decided.isoformat(), f"{order}-e1"))
        conn.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
            "recorded_at, idempotency_key, venue) VALUES (?, 2, 'filled', ?, ?, ?, ?, "
            "'webull')", (order, json.dumps({"meta": {"exit": True, "reason": "time",
                                                      "detail": "held 2.0 trading hours"}}),
                          filled.isoformat(), filled.isoformat(), f"{order}-e2"))
    conn.commit()
    conn.close()
    return book_dir, path


def test_the_lot_clock_replay_blended_a_delayed_book_into_a_webull_day(script, tmp_path):
    """The recorded day also holds a delayed tier (a different book, 0.10) on the same snapshots.
    The lot's own limit is priced on the Webull tier's 0.70 and 0.65 and never on 0.10: tiers are
    never blended in one snapshot, and a delayed bid is not what the engine saw."""
    book, ledger = _synthetic_record(tmp_path)
    fills, decisions = script.load_ledger_rows(ledger)
    lots, _degraded = script.exit_arms_replay.load_recorded_lots(
        book, ledger, since=SESSION.isoformat())
    res = script.run(fills, decisions, lots, degraded=_degraded)
    (cut,) = res.cut
    assert cut.replayed and cut.sale.reason == "time"
    assert (cut.sale.bid_s0, cut.sale.bid_s1) == (0.70, 0.65)
    # lot 2: bought 0.90, sold for real at 0.80 (net -10.12); its own limit would have sold at 0.70
    assert cut.real_net == pytest.approx(-10.12)
    assert (cut.diff_s0, cut.diff_s1) == (-10.00, -15.00)
    assert cut.lot.clock_cut_short_minutes == pytest.approx(28.0)
    s = res.census.summary()
    assert (s.lots, s.add_ons, s.clock_cut, s.excluded_other_venue) == (2, 1, 1, 1)


def test_the_lot_clock_replay_opened_the_ledger_for_writing(script, tmp_path, monkeypatch):
    """The ledger is read through ``mode=ro``: a write through the script's connection fails, and
    the file is byte-identical after a whole report."""
    book, ledger = _synthetic_record(tmp_path)
    before = ledger.read_bytes()
    seen = []
    real_connect = sqlite3.connect

    def spy(target, *args, **kwargs):
        seen.append(str(target))
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    script.load_ledger_rows(ledger)
    assert seen and all("mode=ro" in s for s in seen), seen
    monkeypatch.setattr(sqlite3, "connect", real_connect)
    conn = script.connect_readonly(ledger)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("UPDATE fill SET qty = qty")
    conn.close()
    assert script.main(["--sqlite", str(ledger), "--parquet", str(book),
                        "--since", SESSION.isoformat()]) == 4
    assert ledger.read_bytes() == before


def test_the_lot_clock_replay_took_the_decision_from_the_fill(script, tmp_path):
    """The exit's decision is the order's FIRST event (the cycle that sent it), not the fill
    that ended it, and the reason is the exit meta on the filled event."""
    _book, ledger = _synthetic_record(tmp_path)
    _fills, decisions = script.load_ledger_rows(ledger)
    d = decisions["secret-s2"]
    assert d.reason == "time"
    assert d.decided_at == OPEN + dt.timedelta(minutes=127)


def test_the_lot_clock_fixture_lost_a_lot_on_the_way_to_disk(script, tmp_path):
    """Write the record as a fixture, read it back and run it: the same cut lots, the same
    differences, S1 included (the snapshots after a lot's limit are kept), and the fixture holds
    no order identifier."""
    book, ledger = _synthetic_record(tmp_path)
    fills, decisions = script.load_ledger_rows(ledger)
    lots, degraded = script.exit_arms_replay.load_recorded_lots(
        book, ledger, since=SESSION.isoformat())
    direct = script.run(fills, decisions, lots, degraded=degraded)

    doc = script.fixture_dict(fills, decisions, lots, degraded, {"what": "test"},
                              max_hold_hours=2.0, rules=script.replay_rules())
    text = script.fixture_text(doc)
    assert "secret" not in text and "sim-1" not in text
    again = script.run(*script.from_fixture(json.loads(text))[:3], degraded=degraded)
    assert [(c.diff_s0, c.diff_s1, c.lot.clock_cut_short_minutes) for c in again.cut] == [
        (c.diff_s0, c.diff_s1, c.lot.clock_cut_short_minutes) for c in direct.cut]
    assert again.census.summary() == direct.census.summary()
    assert len(json.loads(text)["lots"][0]["obs"]) < len(lots[0].obs)      # trimmed, not whole


def test_the_lot_clock_replay_wrote_a_fixture_it_could_not_read_back(script, tmp_path, capsys):
    """``--write-fixture`` then ``--fixture`` is a closed loop through the entry point."""
    book, ledger = _synthetic_record(tmp_path)
    out = tmp_path / "fixture.json"
    assert script.main(["--sqlite", str(ledger), "--parquet", str(book),
                        "--since", SESSION.isoformat(), "--write-fixture", str(out)]) == 0
    capsys.readouterr()
    assert script.main(["--fixture", str(out)]) == 4
    assert "-10.00" in capsys.readouterr().out
    assert json.loads(out.read_text())["version"] == script.FIXTURE_VERSION


def test_the_lot_clock_replay_imported_a_trade_client():
    """Nothing here may be able to trade or reach a network: no trade client, no HTTP library."""
    tree = ast.parse(SCRIPT.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for name in imported:
        assert not name.startswith(("webull", "requests", "urllib", "http", "socket", "httpx")), name
    text = SCRIPT.read_text()
    for forbidden in ("TradeClient", "webull.trade", "place_order", "cancel_order",
                      "preview_order", "replace_order"):
        assert forbidden not in text, forbidden
    assert "mode=ro" in text


# --------------------------------------------------------------------------- built record sets
def _cut_lot_record(script, slots, *, hold=1.0, bids=(0.70, 0.69), obs_for=None):
    """A ledger and a recorded book with one clock-cut lot per slot, each on its own contract.

    ``slots`` are ``(first buy, second buy)`` pairs. The position's clock fires TIME on the FIRST lot's
    limit and sells both, a minute apart, so the second is cut short by the gap between the buys
    (less a minute) and the first served its time. The book holds two snapshots just after the
    second lot's own deadline."""
    from tbot.risk.lot_clock import ExitDecision, FillRow
    fills, decisions, lots = [], {}, []
    for n, (b1, b2) in enumerate(slots):
        occ = f"TSLA261002P{(300 + n) * 1000:08d}"
        decided = b1 + dt.timedelta(hours=hold)
        deadline = b2 + dt.timedelta(hours=hold)
        a = f"a{n}"
        fills += [FillRow(a + "b1", occ, 1, 0.95, 0.05, b1, "webull"),
                  FillRow(a + "b2", occ, 1, 0.83, 0.05, b2, "webull"),
                  FillRow(a + "s1", occ, -1, 0.90, 0.07, decided + dt.timedelta(seconds=8),
                          "webull"),
                  FillRow(a + "s2", occ, -1, 0.86, 0.07, decided + dt.timedelta(seconds=68),
                          "webull")]
        decisions[a + "s1"] = ExitDecision(decided, "time")
        decisions[a + "s2"] = ExitDecision(decided + dt.timedelta(seconds=60), "time")
        obs = (obs_for(n, deadline) if obs_for else
               [(deadline + dt.timedelta(seconds=30), bids[0], bids[0] + 0.02),
                (deadline + dt.timedelta(seconds=90), bids[1], bids[1] + 0.02)])
        lots.append(recorded(script, obs, entry_at=b2, occ=occ))
    return fills, decisions, lots


def _run_cut(script, slots, *, hold=1.0, degraded=(), **kw):
    """``run`` over ``_cut_lot_record`` with the same limit on both sides."""
    return script.run(*_cut_lot_record(script, slots, hold=hold, **kw),
                      degraded=list(degraded), max_hold_hours=hold)


def _weekdays(count):
    day, out = dt.date(2026, 9, 14), []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def _slots(days, per_day):
    """``per_day`` one-hour-limit windows a day, 65 minutes apart, so no two overlap."""
    out = []
    for day in _weekdays(days):
        for k in range(per_day):
            b1 = dt.datetime(day.year, day.month, day.day, 9, 35, tzinfo=ET) + dt.timedelta(
                minutes=65 * k)
            out.append((b1, b1 + dt.timedelta(minutes=10)))
    return out


# --------------------------------------------------------------------------- degraded windows
def test_the_lot_clock_replay_replayed_a_lot_inside_a_recorder_outage(script):
    """CLAUDE.md section 5: periods when the system was degraded are excluded. A cut lot whose life
    (buy to its own limit) overlaps a degraded window is listed, never replayed, and never counts
    toward a window or a day of the floor: its sale would be priced on a book the desk could not
    trade on."""
    slot = [(et(28, 9, 35), et(28, 9, 45))]          # second lot: 09:45, limit 11:45, sold 11:36
    clean = _run_cut(script, slot, hold=2.0)
    assert (len(clean.replayed), clean.replayed_windows, clean.cut_in_degraded) == (1, 1, 0)

    def run_with(window):
        return _run_cut(script, slot, hold=2.0, degraded=[window])

    inside = run_with((et(28, 10, 0), et(28, 10, 5)))          # before the real sale
    # after the real sale (11:36) but before the lot's own limit (11:45): the counterfactual
    # reads this stretch of the book
    after_sale = run_with((et(28, 11, 38), et(28, 11, 40)))
    for res in (inside, after_sale):
        assert res.replayed == [] and res.replayed_windows == 0 and res.replayed_days == 0
        assert (res.cut_in_degraded, res.windows_cut, res.degraded_windows) == (1, 0, 1)
        (c,) = res.cut
        assert c.degraded and not c.replayed and c.sale is None and c.diff_s0 is None
        assert "degraded window" in c.not_replayable
        assert res.sum_s0 is None and res.insufficient
        out = script.render(res)
        assert "clock-cut lots overlapping one: 1" in out and "NOTHING WAS REPLAYED" in out
    # a window that only touches the life at an edge does not overlap it (the repository's rule
    # is strict, as in exit_arms.arm_report)
    assert run_with((et(28, 9, 0), et(28, 9, 35))).cut_in_degraded == 0
    assert run_with((et(28, 11, 45), et(28, 12, 30))).cut_in_degraded == 0
    # a zero-width span strictly inside the life excludes it, as in the recorded fixture
    assert run_with((et(28, 10, 0), et(28, 10, 0))).cut_in_degraded == 1


def test_the_lot_clock_replay_loaded_the_degraded_windows_and_never_read_them(script, tmp_path,
                                                                             capsys, anchored):
    """The entry point must hand the loaded windows to the run: a fixture whose degraded windows
    cover the two replayable lots (28 and 29 Sep) replays none of them. The frozen record's own
    four windows (21, 22, 24, 25 Sep) touch no cut lot, so the anchors stand."""
    assert anchored.degraded_windows == 4 and anchored.cut_in_degraded == 0
    assert len(anchored.replayed) == 2
    doc = json.loads(FIXTURE.read_text())
    doc["degraded_windows"] = [["2026-09-28T00:00:00+00:00", "2026-09-30T23:59:00+00:00"]]
    path = tmp_path / "outage.json"
    path.write_text(json.dumps(doc))
    assert script.main(["--fixture", str(path)]) == 4
    out = capsys.readouterr().out
    assert "degraded windows loaded: 1" in out
    assert "clock-cut lots overlapping one: 2" in out
    assert "NOTHING WAS REPLAYED" in out
    assert out.count("not replayable: the lot's life overlaps a degraded window") == 2


# --------------------------------------------------------------------------- the two floors
def test_the_lot_clock_replay_called_enough_days_enough_windows(script):
    """15 trading days but 15 independent windows: the day floor is met and the WINDOW floor is
    not. Dropping the window floor read 15 observations as a measurement."""
    res = _run_cut(script, _slots(days=15, per_day=1))
    assert (res.replayed_days, res.replayed_windows) == (15, 15)
    assert res.replayed_days >= script.MIN_DAYS and res.replayed_windows < script.MIN_WINDOWS
    assert res.insufficient


def test_the_lot_clock_replay_called_enough_windows_enough_days(script):
    """30 independent windows but 10 trading days: the window floor is met and the DAY floor is
    not. Dropping the day floor read a two-week sample as a measurement."""
    res = _run_cut(script, _slots(days=10, per_day=3))
    assert (res.replayed_days, res.replayed_windows) == (10, 30)
    assert res.replayed_windows >= script.MIN_WINDOWS and res.replayed_days < script.MIN_DAYS
    assert res.insufficient


def test_the_lot_clock_replay_failed_a_sample_that_reached_both_floors(script):
    """Exactly 30 windows over exactly 15 days is AT THE FLOOR (the boundary is inclusive), with
    the real, unpatched floors; one window fewer is not."""
    fills, decisions, lots = _cut_lot_record(script, _slots(days=15, per_day=2))
    res = script.run(fills, decisions, lots, degraded=[], max_hold_hours=1.0)
    assert (res.replayed_days, res.replayed_windows) == (15, 30)
    assert not res.insufficient
    assert "AT THE FLOOR" in script.render(res)
    one_short = script.run(fills, decisions, lots[:-1], degraded=[], max_hold_hours=1.0)
    assert (one_short.replayed_windows, one_short.replayed_days) == (29, 15)
    assert one_short.insufficient


# --------------------------------------------------------------------------- the windows
def test_the_lot_clock_replay_measured_a_window_to_the_sale_not_the_limit(script):
    """A cut lot's window is its buy to its OWN limit (the span the counterfactual holds it), not
    to the real, earlier sale. With a one-hour limit, lot A is bought 10:00 and cut at 10:36; lot B
    is bought 10:40 and cut at 11:11. Buy to sale they are 10:00-10:36 and 10:40-11:11 (two windows);
    buy to own limit they are 10:00-11:00 and 10:40-11:40, which overlap (one). The floor counts
    the second."""
    res = _run_cut(script, [(et(28, 9, 35), et(28, 10, 0)), (et(28, 10, 10), et(28, 10, 40))])
    assert [c.lot.sold_at for c in res.cut] == [et(28, 10, 36, 8), et(28, 11, 10, 8) + dt.timedelta(
        seconds=60)]
    assert len(res.replayed) == 2
    assert res.windows_cut == 1
    assert res.replayed_windows == 1


def test_the_lot_clock_replay_summed_an_unknown_second_snapshot_as_zero(script):
    """S1 is unknown when no readable bid follows the sale snapshot. It is left out of the S1 sum
    and its count (never added as 0.00), and a run with none known has no S1 sum at all."""
    def book(n, deadline):
        first = (deadline + dt.timedelta(seconds=30), 0.70, 0.72)
        if n == 0:
            return [first]                                   # nothing after: S1 unknown
        return [first, (deadline + dt.timedelta(seconds=90), 0.65, 0.67)]

    slots = [(et(28, 9, 35), et(28, 9, 45)), (et(29, 9, 35), et(29, 9, 45))]
    res = _run_cut(script, slots, obs_for=book)
    first, second = res.replayed
    assert first.diff_s1 is None and second.diff_s1 is not None
    assert res.n_s1 == 1
    assert res.sum_s1 == pytest.approx(second.diff_s1)
    assert res.sum_s0 == pytest.approx(first.diff_s0 + second.diff_s0)
    assert "over 1 with a next snapshot" in script.render(res)

    none_known = _run_cut(script, slots, obs_for=lambda n, d: [
        (d + dt.timedelta(seconds=30), 0.70, 0.72)])
    assert none_known.n_s1 == 0 and none_known.sum_s1 is None
    assert none_known.sum_s0 is not None


def test_the_lot_clock_report_hid_a_stop_or_target_that_was_reached(script):
    """The other-rules line names a stop or target level the bid REACHED before the lot's own
    limit (a stop is -50% of the premium, a target +50%), and says nothing was reached otherwise."""
    slot = [(et(28, 9, 35), et(28, 9, 45))]

    def with_path(low, high):
        def book(_n, deadline):
            return [(deadline - dt.timedelta(minutes=30), low, low + 0.02),
                    (deadline - dt.timedelta(minutes=20), high, high + 0.02),
                    (deadline + dt.timedelta(seconds=30), 0.70, 0.72),
                    (deadline + dt.timedelta(seconds=90), 0.69, 0.71)]
        return script.render(_run_cut(script, slot, hold=2.0, obs_for=book))

    assert "a stop or target level WAS reached" in with_path(0.40, 0.75)      # -52%
    assert "a stop or target level WAS reached" in with_path(0.60, 1.26)      # +52%
    quiet = with_path(0.60, 0.90)
    assert "no stop or target level reached" in quiet
    assert "WAS reached" not in quiet
