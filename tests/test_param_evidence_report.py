"""``scripts/param_evidence_report.py``: the per-lot best, worst and after-exit path of the real
``long_term`` lots (item 10, phase 1 of the evening plan of 18 Nov 2026).

Each test is named after the mistake it guards. Every database, held-watch file and parquet book
here is built in a temp folder; the live ledger is never opened. The script is imported by path
(it is not a package).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.option_book import DIR_NAME, SCHEMA

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "param_evidence_report.py"


def _load():
    spec = importlib.util.spec_from_file_location("param_evidence_report_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rep = _load()

OCC_A = "TSLA261127C00380000"     # a call, strike 380
OCC_B = "TSLA261127P00350000"     # a put with no recorded bid anywhere
NOW = dt.datetime(2026, 11, 18, 12, 30, tzinfo=ET)


def et(day: str, clock: str) -> dt.datetime:
    return dt.datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ET)


# ----------------------------------------------------------------------------- the fixtures
def _tick(ts: str, contracts: list[dict], spot: float | None = None) -> str:
    return json.dumps({"kind": "tick", "v": 1, "ts": ts, "contracts": contracts,
                       "spot": None if spot is None else {"price": spot}})


def _c(occ: str, bid: float | None, ask: float | None, *, age: float | None = 2.0,
       stamp: str = "stamped") -> dict:
    return {"occ": occ, "bid": bid, "ask": ask, "stamp": stamp,
            "quote_age_s": age if stamp == "stamped" else None}


def _write_watch(watch_dir: Path, day: str, lines: list[str]) -> None:
    watch_dir.mkdir(parents=True, exist_ok=True)
    (watch_dir / f"{day}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _book_row(occ: str, at: dt.datetime, bid: float | None, ask: float | None, *,
              quote_age_s: float | None, data_age_s: float | None = 10.0,
              source: str = "webull_chain", spot: float = 380.0) -> dict:
    """A row whose placed instant (``ingest_ts - data_age_s``) is exactly ``at``."""
    ingest = at + dt.timedelta(seconds=data_age_s or 0.0)
    return {"snapshot_key": f"k-{source}-{at.isoformat()}", "occ_symbol": occ, "root": "TSLA",
            "right": occ[10], "strike": 380.0, "expiry": dt.date(2026, 11, 27), "dte": 18,
            "bid": bid, "ask": ask,
            "mid": None if bid is None or ask is None else (bid + ask) / 2,
            "snapshot_ts": at, "ingest_ts": ingest, "market_date": at.astimezone(ET).date(),
            "source": source, "spot": spot, "data_age_s": data_age_s,
            "quote_age_s": quote_age_s, "recorded_at": ingest}


def _write_book(book_dir: Path, rows: list[dict]) -> None:
    by_day: dict[dt.date, list[dict]] = {}
    for row in rows:
        by_day.setdefault(row["market_date"], []).append(row)
    for day, day_rows in by_day.items():
        folder = book_dir / DIR_NAME / f"date={day.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(day_rows, schema=SCHEMA),
                       folder / "book-0001-fixture.parquet")


def _postmortem(conn, *, occ: str, opened: str, closed: str, entry: str, exit_: str,
                net: float, version: str = "pm1", strategy: str = "long_term",
                key: str | None = None) -> None:
    conn.execute(
        "INSERT INTO trade_postmortem (trip_key, method_version, entry_order_id, exit_order_id, "
        "occ_symbol, quantity, venue, strategy, market_date, opened_at, closed_at, status, net, "
        "move_usd, volatility_usd, decay_usd, spread_usd, venue_fill_usd, unexplained_usd, "
        "computed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (key or f"{entry}>{exit_}#0", version, entry, exit_, occ, 1, "webull", strategy,
         closed[:10], opened, closed, "complete", net, net, 0.0, 0.0, 0.0, 0.0, 0.0, closed))


def _fill(conn, *, contract_id: int, order: str, qty: int, price: float, at: str) -> None:
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, "
        "venue) VALUES (?,?,?,?,?,?,?,?)",
        (order, contract_id, qty, price, 0.07, at, f"{order}-{qty}", "webull"))


@pytest.fixture()
def world(tmp_path):
    """Two lots on Mon 9 Nov 2026: A has recorded bids from both sources, B has none."""
    data = tmp_path / "data"
    data.mkdir()
    db = data / "tbot.sqlite3"
    conn = connect(db)
    migrate(conn)
    for i, occ in enumerate((OCC_A, OCC_B), start=1):
        conn.execute(
            "INSERT INTO option_contract (contract_id, occ_symbol, underlying, expiry, strike, "
            "right, root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?)",
            (i, occ, "TSLA", "2026-11-27", 380.0 if i == 1 else 350.0, occ[10], "TSLA",
             "2026-11-09", "2026-11-09"))
    _postmortem(conn, occ=OCC_A, opened="2026-11-09T14:35:00+00:00",
                closed="2026-11-09T16:00:00+00:00", entry="eA", exit_="xA", net=104.86)
    _postmortem(conn, occ=OCC_B, opened="2026-11-09T15:00:00+00:00",
                closed="2026-11-09T15:30:00+00:00", entry="eB", exit_="xB", net=-100.14)
    _fill(conn, contract_id=1, order="eA", qty=1, price=7.00, at="2026-11-09T14:35:00+00:00")
    _fill(conn, contract_id=1, order="xA", qty=-1, price=8.05, at="2026-11-09T16:00:00+00:00")
    _fill(conn, contract_id=2, order="eB", qty=1, price=5.00, at="2026-11-09T15:00:00+00:00")
    _fill(conn, contract_id=2, order="xB", qty=-1, price=4.00, at="2026-11-09T15:30:00+00:00")
    conn.close()

    watch = tmp_path / "inputs" / "held_watch"
    d9 = "2026-11-09"
    _write_watch(watch, d9, [
        # before the open: a quote nobody could sell into, counted and never used
        _tick(f"{d9}T08:00:00-05:00", [_c(OCC_A, 99.0, 99.5)], spot=500.0),
        _tick(f"{d9}T09:36:00-05:00", [_c(OCC_A, 7.10, 7.50)], spot=381.0),
        _tick(f"{d9}T09:50:00-05:00", [_c(OCC_A, 6.60, 7.00)], spot=379.0),
        _tick(f"{d9}T10:20:00-05:00", [_c(OCC_A, 8.20, 8.60)], spot=386.0),
        # stamped but 45 s old: would be the best bid if it were used
        _tick(f"{d9}T10:40:00-05:00", [_c(OCC_A, 9.90, 9.95, age=45.0)], spot=390.0),
        # unstamped: never a printed bid
        _tick(f"{d9}T10:45:00-05:00", [_c(OCC_A, 9.99, 10.00, stamp="unstamped")]),
        # asked, nothing came back
        _tick(f"{d9}T10:50:00-05:00", [_c(OCC_A, None, None, stamp="none")]),
        # the very instant of the sale: part of the hold, not of the path after it
        _tick(f"{d9}T11:00:00-05:00", [_c(OCC_A, 8.05, 8.15)], spot=384.0),
        _tick(f"{d9}T11:30:00-05:00", [_c(OCC_A, 8.60, 8.70)], spot=385.0),
    ])
    _write_watch(watch, "2026-11-10", [
        _tick("2026-11-10T09:40:00-05:00", [_c(OCC_A, 9.40, 9.50)], spot=391.0),
        _tick("2026-11-10T15:00:00-05:00", [_c(OCC_A, 7.20, 7.40)], spot=380.0),
    ])      # no file for 2026-11-11, the second session after the exit

    book = tmp_path / "inputs" / "parquet"
    _write_book(book, [
        _book_row(OCC_A, et(d9, "07:30:00"), 0.01, 8.00, quote_age_s=3.0),     # before the open
        _book_row(OCC_A, et(d9, "09:40:00"), 7.00, 7.40, quote_age_s=5.0),
        _book_row(OCC_A, et(d9, "10:00:00"), 8.50, 8.90, quote_age_s=6.0, spot=387.0),
        _book_row(OCC_A, et(d9, "10:10:00"), 9.99, 10.10, quote_age_s=None),    # age unknown
        _book_row(OCC_A, et(d9, "10:15:00"), 9.99, 10.10, quote_age_s=45.0),    # stale
        _book_row(OCC_A, et(d9, "10:16:00"), 9.99, 10.10, quote_age_s=3.0, data_age_s=None),
        _book_row(OCC_A, et(d9, "09:41:00"), 6.00, 6.40, quote_age_s=3.0,
                  source="nasdaq_chain"),
        _book_row(OCC_A, et("2026-11-10", "10:00:00"), 9.60, 9.70, quote_age_s=4.0),
    ])
    return {"db": db, "data": data, "watch": watch, "book": book, "out": tmp_path / "out" / "r.md"}


def _generate(world) -> str:
    text, n = rep.run(world["db"], world["out"], world["watch"], world["book"], [world["data"]],
                      now=NOW)
    assert n == 2
    return text


def _row(text: str, section: str, lot: str, source: str) -> list[str]:
    """The cells of the table row of ``lot`` and ``source`` inside ``section``."""
    body = text.split(section, 1)[1].split("\n## ", 1)[0]
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) > 2 and cells[0].startswith(lot) and cells[1] == source:
            return cells
    raise AssertionError(f"no row for {lot} / {source} in {section}")


# ----------------------------------------------------------------------------- the read-only open
def test_the_ledger_was_opened_for_writing(world):
    conn = rep.open_readonly(world["db"])
    try:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM trade_postmortem")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, "
                         "right, root_symbol, first_seen, last_seen) VALUES "
                         "('X','T','2026-01-01',1,'C','T','a','b')")
        assert conn.execute("SELECT COUNT(*) FROM trade_postmortem").fetchone()[0] == 2
    finally:
        conn.close()


def test_a_missing_ledger_was_created_empty_instead_of_refused(tmp_path):
    (tmp_path / "nowhere").mkdir()
    missing = tmp_path / "nowhere" / "tbot.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        rep.open_readonly(missing)
    assert not missing.exists()
    (tmp_path / "x").mkdir()
    with pytest.raises(FileNotFoundError):
        rep.run(tmp_path / "x" / "tbot.sqlite3", tmp_path / "out.md", tmp_path / "w",
                tmp_path / "b", [], now=NOW)
    assert not (tmp_path / "x" / "tbot.sqlite3").exists()


def test_a_hash_in_the_path_lost_the_read_only_flag(tmp_path):
    """An unencoded ``#`` ends a ``file:`` URI there: ``?mode=ro`` is lost and SQLite makes a new,
    empty read-write file. The path is percent-encoded instead."""
    folder = tmp_path / "a#b"
    folder.mkdir()
    db = folder / "tbot.sqlite3"
    conn = connect(db)
    migrate(conn)
    conn.close()
    ro = rep.open_readonly(db)
    try:
        assert ro.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("CREATE TABLE should_not_exist (x)")
    finally:
        ro.close()
    assert not (tmp_path / "a").exists()


def test_a_run_changed_the_ledger_it_read(world):
    before = hashlib.sha256(world["db"].read_bytes()).hexdigest()
    _generate(world)
    assert hashlib.sha256(world["db"].read_bytes()).hexdigest() == before


# ----------------------------------------------------------------------------- the refusal
@pytest.mark.parametrize("where", ["data", "watch", "book", "dbfolder"])
def test_the_report_was_written_under_a_data_folder(world, tmp_path, where):
    folder = {"data": world["data"], "watch": world["watch"], "book": world["book"],
              "dbfolder": world["db"].parent}[where]
    target = folder / "sub" / "report.md"
    with pytest.raises(rep.OutputRefused):
        rep.run(world["db"], target, world["watch"], world["book"], [world["data"]], now=NOW)
    assert not target.exists() and not target.parent.exists()


def test_a_symbolic_link_into_the_data_folder_hid_the_target(world, tmp_path):
    link = tmp_path / "innocent"
    link.symlink_to(world["data"], target_is_directory=True)
    target = link / "report.md"
    with pytest.raises(rep.OutputRefused):
        rep.run(world["db"], target, world["watch"], world["book"], [], now=NOW)
    assert not (world["data"] / "report.md").exists()


def test_the_default_data_folder_was_not_protected(world, tmp_path, monkeypatch):
    """The command line refuses ``~/.trading-bot`` and ``TBOT_DATA_DIR`` even when ``--data-dir``
    names something else, and refuses before it reads the ledger."""
    home = tmp_path / "home"
    (home / ".trading-bot").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("TBOT_DATA_DIR", raising=False)
    code = rep.main(["--db", str(tmp_path / "no-such.sqlite3"),
                     "--out", str(home / ".trading-bot" / "r.md"),
                     "--data-dir", str(world["data"])])
    assert code == 2
    assert not (home / ".trading-bot" / "r.md").exists()
    other = tmp_path / "elsewhere"
    monkeypatch.setenv("TBOT_DATA_DIR", str(other))
    assert rep.main(["--db", str(tmp_path / "no-such.sqlite3"), "--out", str(other / "r.md"),
                     "--data-dir", str(world["data"])]) == 2


def test_a_good_output_path_was_refused(world, capsys):
    code = rep.main(["--db", str(world["db"]), "--out", str(world["out"]),
                     "--watch-dir", str(world["watch"]), "--book-dir", str(world["book"]),
                     "--data-dir", str(world["data"])])
    assert code == 0 and world["out"].is_file()
    assert "seen data, not evidence" in world["out"].read_text().lower()
    assert "wrote" in capsys.readouterr().out


# ----------------------------------------------------------------------------- the numbers
def test_the_best_and_worst_while_held_were_not_the_extremes_of_fresh_printed_bids(world):
    text = _generate(world)
    cells = _row(text, "## 3. While held", "1 ", "held_watch")
    # n: 09:36, 09:50, 10:20 and 11:00 (the sale instant). The 45 s old, the unstamped and the
    # unanswered ticks are not prices.
    assert cells[2] == "4"
    assert cells[3] == "8.20/8.60" and cells[4] == "11-09 10:20:00"
    assert cells[5] == "+17.1%"                      # against 7.00 paid
    assert cells[6] == "6.60/7.00" and cells[7] == "11-09 09:50:00"
    assert cells[8] == "-5.7%"
    # eleven ticks read over the two sessions that have a file; 7 fresh printed bids (the 45 s old
    # and the unstamped are counted as not fresh, the unanswered one as no answer, the 08:00 one
    # as outside the session)
    assert "| held_watch | 11 | 11 | 7 | 2 | 1 | 1 | 0 | 11-10 15:00:00 |" in text


def test_modelled_values_sat_in_the_recorded_columns(world):
    text = _generate(world)
    cells = _row(text, "## 3. While held", "1 ", "held_watch")
    assert cells[9] == "6.00 / 0.00"                 # intrinsic at spot 386 and 379, strike 380
    # the recorded bid columns carry bids only; changing the spot cannot change them
    assert cells[3] == "8.20/8.60"
    assert "Modelled intrinsic" in text and "MODELLED, not recorded" in text
    after = _row(text, "## 4. After the exit", "1 ", "held_watch")
    assert after[10] == "11.00 / 0.00"               # spot 391 and 380 against strike 380


def test_a_lot_with_no_recorded_bid_was_given_one(world):
    text = _generate(world)
    for source in ("held_watch", "option_book:webull_chain"):
        cells = _row(text, "## 3. While held", "2 ", source)
        assert cells[2] == "0"
        assert cells[3] == "no recorded bid" and cells[6] == "no recorded bid"
        assert cells[4] == "n/a" and cells[7] == "n/a"
        assert cells[5] == "n/a" and cells[8] == "n/a" and cells[9] == "n/a"
        after = _row(text, "## 4. After the exit", "2 ", source)
        assert after[4] == "no recorded bid" and after[7] == "no recorded bid"
    by_session = [line for line in text.split("### 4a.", 1)[1].splitlines()
                  if line.startswith("| 2 ") and "held_watch" in line]
    assert by_session and all(line.count("no recorded bid") == 2 for line in by_session)


def test_the_two_book_sources_were_pooled_or_an_unaged_row_was_a_price(world):
    text = _generate(world)
    webull = _row(text, "## 3. While held", "1 ", "option_book:webull_chain")
    assert webull[2] == "2"                          # 09:40 and 10:00; the unknown-age, the 45 s
    assert webull[3] == "8.50/8.90" and webull[4] == "11-09 10:00:00"   # old and the undated
    assert webull[6] == "7.00/7.40"                  # rows are not prices; nor is the 07:30 one
    nasdaq = _row(text, "## 3. While held", "1 ", "option_book:nasdaq_chain")
    assert nasdaq[2] == "1" and nasdaq[3] == "6.00/6.40"
    assert "refused (never placed at capture time)" in text


def test_the_path_after_the_exit_included_the_sale_instant_or_ran_past_the_window(world):
    text = _generate(world)
    cells = _row(text, "## 4. After the exit", "1 ", "held_watch")
    # 11:30 on the exit day, 09:40 and 15:00 on the next day; not the 11:00:00 tick (the sale)
    assert cells[3] == "3"
    assert cells[4] == "9.40/9.50" and cells[5] == "11-10 09:40:00"
    assert cells[6] == "+16.8%"                      # against 8.05 sold
    assert cells[7] == "7.20/7.40" and cells[8] == "11-10 15:00:00"
    assert cells[9] == "-10.6%"
    assert cells[2] == "11-11 16:00:00"             # the close of the second session after
    assert cells[-1].startswith("partial: recording ends 11-10 15:00:00 ET")
    sessions = [line for line in text.split("### 4a.", 1)[1].splitlines()
                if line.startswith("| 1 ") and "held_watch" in line]
    by_day = {line.split("|")[2].strip(): line for line in sessions}
    assert set(by_day) == {"2026-11-09", "2026-11-10", "2026-11-11"}
    assert "no recorded bid" in by_day["2026-11-11"]
    assert "8.60/8.70" in by_day["2026-11-09"]
    assert "No held-watch file for: 2026-11-11" in text


def test_a_naive_or_torn_tick_was_read_as_a_price(tmp_path):
    watch = tmp_path / "w"
    day = "2026-11-09"
    _write_watch(watch, day, [
        _tick(f"{day}T10:20:00", [_c(OCC_A, 99.0, 99.5)]),             # no offset: not UTC, not ET
        '{"kind":"tick","ts":"2026-11-09T10:21:00-05:00","contracts":[',  # torn
        _tick(f"{day}T10:22:00-05:00", [_c(OCC_A, 8.0, 8.4)]),
    ])
    prints, cov = rep.load_watch_prints(watch, [dt.date(2026, 11, 9)], [OCC_A])
    assert [p.bid for p in prints[OCC_A]] == [8.0]
    assert cov.naive_or_torn == 2 and cov.ticks == 1


# ----------------------------------------------------------------------------- the clock
def test_the_utc_date_was_used_as_the_market_date():
    """Closed 01:30 UTC on 6 Nov is 20:30 Eastern on 5 Nov: the exit session is 5 Nov, and the
    second session after it is Mon 9 Nov (the UTC date would have given Tue 10 Nov)."""
    lot = rep.Lot(postmortem_id=1, occ=OCC_A, right="C", strike=380.0,
                  expiry=dt.date(2026, 11, 27), quantity=1,
                  opened_at=dt.datetime(2026, 11, 5, 15, 0, tzinfo=dt.UTC).astimezone(ET),
                  closed_at=dt.datetime(2026, 11, 6, 1, 30, tzinfo=dt.UTC).astimezone(ET),
                  status="complete", paid=7.0, sold=8.0, net=100.0)
    assert lot.exit_day == dt.date(2026, 11, 5) and lot.entry_day == dt.date(2026, 11, 5)
    _held, after = rep.windows_for(lot)
    assert after.sessions[0] == dt.date(2026, 11, 5)
    assert after.sessions[-1] == dt.date(2026, 11, 9)


def test_a_holiday_counted_as_a_trading_day():
    """Thanksgiving (26 Nov) is closed; the 27th is a trading day (a 13:00 close); the exchange
    calendar says so, not a list in the script."""
    assert rep.session_after(dt.date(2026, 11, 25), 1) == dt.date(2026, 11, 27)
    assert rep.session_after(dt.date(2026, 11, 25), 2) == dt.date(2026, 11, 30)
    assert rep.session_after(dt.date(2026, 11, 6), 2) == dt.date(2026, 11, 10)   # over a weekend


def test_the_window_ran_past_the_contracts_expiry():
    lot = rep.Lot(postmortem_id=1, occ="TSLA261120C00380000", right="C", strike=380.0,
                  expiry=dt.date(2026, 11, 20), quantity=1,
                  opened_at=et("2026-11-18", "09:35:00"), closed_at=et("2026-11-18", "10:00:00"),
                  status="complete", paid=7.0, sold=8.0, net=100.0)
    _held, after = rep.windows_for(lot)
    assert after.capped_by_expiry is False             # 20 Nov 16:00 is the close of the 2nd session
    lot2 = rep.Lot(**{**lot.__dict__, "expiry": dt.date(2026, 11, 19)})
    _held2, after2 = rep.windows_for(lot2)
    assert after2.capped_by_expiry is True
    assert after2.end == et("2026-11-19", "16:00:00")


def test_a_lot_with_a_naive_stamp_in_the_ledger_reached_a_figure(world):
    conn = connect(world["db"])
    _postmortem(conn, occ=OCC_A, opened="2026-11-09T09:35:00", closed="2026-11-09T11:00:00",
                entry="eN", exit_="xN", net=1.0)
    conn.close()
    conn = rep.open_readonly(world["db"])
    try:
        lots, _other = rep.load_lots(conn)
    finally:
        conn.close()
    assert [lot.postmortem_id for lot in lots] == [1, 2]


# ----------------------------------------------------------------------------- the label
def test_fourteen_lots_were_called_a_finding():
    insufficient, sentence = rep.evidence_label(14, 7)
    assert insufficient is True and "INSUFFICIENT" in sentence
    assert "n = 14 lots on 7 entry days" in sentence and "30" in sentence and "15" in sentence


def test_thirty_lots_on_one_day_met_the_floor():
    """Thirty lots bought on 3 days share 3 price paths: the entry day is the unit."""
    assert rep.evidence_label(30, 3)[0] is True
    assert rep.evidence_label(29, 20)[0] is True
    insufficient, sentence = rep.evidence_label(30, 15)
    assert insufficient is False
    assert "not evidence" in sentence and "INSUFFICIENT" not in sentence


def test_the_report_was_not_labelled_seen_data_and_insufficient(world):
    text = _generate(world)
    assert text.splitlines()[2].startswith("**Seen data, not evidence.**")
    assert "INSUFFICIENT" in text.splitlines()[2]
    assert "n = 2 lots, 1 entry days" in text
    assert "Total real net of these 2 lots: +4.72" in text


def test_a_second_method_version_was_pooled(world):
    conn = connect(world["db"])
    _postmortem(conn, occ=OCC_A, opened="2026-11-09T14:35:00+00:00",
                closed="2026-11-09T16:00:00+00:00", entry="eA", exit_="xA", net=999.0,
                version="pm2")
    _postmortem(conn, occ=OCC_A, opened="2026-11-09T14:35:00+00:00",
                closed="2026-11-09T16:00:00+00:00", entry="eZ", exit_="xZ", net=5.0,
                strategy="opening_drive")
    conn.close()
    ro = rep.open_readonly(world["db"])
    try:
        lots, other = rep.load_lots(ro)
    finally:
        ro.close()
    assert len(lots) == 2 and other == 1
    assert all(lot.net != 999.0 for lot in lots)
    assert "1 `trade_postmortem` row(s) of another method version are left out" in _generate(world)


def test_a_missing_fill_row_was_given_a_price(world):
    conn = connect(world["db"])
    conn.execute("DELETE FROM fill WHERE order_id = 'xA'")
    conn.close()
    text = _generate(world)
    assert "no fill row" in text
    cells = _row(text, "## 4. After the exit", "1 ", "held_watch")
    assert cells[4] == "9.40/9.50"                       # the recorded bid is still shown
    assert cells[6] == "n/a" and cells[9] == "n/a"      # nothing to measure it against


def test_the_report_changed_between_two_runs_on_the_same_inputs(world):
    first = _generate(world)
    second = _generate(world)
    assert first == second


def test_a_quote_before_the_open_was_the_worst_bid_of_the_hold(world):
    """The book holds rows stamped 07:30 ET with a 0.01 bid on an 8.00 ask. The hold's worst point
    is a price someone could have sold into, so they are counted and never used."""
    text = _generate(world)
    watch = _row(text, "## 3. While held", "1 ", "held_watch")
    assert watch[6] == "6.60/7.00"                   # not the 08:00 tick's 99.00
    book = _row(text, "## 3. While held", "1 ", "option_book:webull_chain")
    assert book[6] == "7.00/7.40"                    # not 0.01/8.00
    assert rep.in_regular_session(et("2026-11-09", "09:30:00")) is True
    assert rep.in_regular_session(et("2026-11-09", "09:29:59")) is False
    assert rep.in_regular_session(et("2026-11-09", "16:00:00")) is False
    assert rep.in_regular_session(et("2026-11-08", "11:00:00")) is False      # a Sunday
    assert rep.in_regular_session(et("2026-11-26", "11:00:00")) is False      # Thanksgiving
    assert rep.in_regular_session(et("2026-11-27", "12:59:59")) is True       # a half day
    assert rep.in_regular_session(et("2026-11-27", "13:00:00")) is False


def test_an_overnight_hold_was_called_covered_by_a_source_that_missed_a_session():
    lot = rep.Lot(postmortem_id=7, occ=OCC_A, right="C", strike=380.0,
                  expiry=dt.date(2026, 11, 27), quantity=1,
                  opened_at=et("2026-11-10", "10:22:00"), closed_at=et("2026-11-11", "09:30:39"),
                  status="partial", paid=9.0, sold=13.0, net=394.0)
    prints = [rep.Print(at=et("2026-11-10", "11:00:00"), bid=9.5, ask=9.7, spot=385.0,
                        source="held_watch")]
    cov = rep.Coverage(label="held_watch", last_at=et("2026-11-10", "15:59:00"))
    text = rep.build_report([lot], {OCC_A: prints}, cov, {}, {}, now=NOW)
    cells = _row(text, "## 3. While held", "7 ", "held_watch")
    assert cells[2] == "1"
    assert cells[-1] == "no recorded bid on: 2026-11-11"
    after = _row(text, "## 4. After the exit", "7 ", "held_watch")
    assert after[-1].startswith("no print in the window; partial: recording ends 11-10 15:59:00 ET")
