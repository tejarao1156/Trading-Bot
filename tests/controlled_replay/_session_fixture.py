"""A miniature recorded session, built in the REAL stores' shapes.

The book is written with the real parquet schema, the ledger with the real DDL and
the log in the real line format (`_real_schema.py`, and lines copied from the bot's
log). What is small is the DATA, never the SHAPE: the whole reason the loader exists
is that the harness was only ever fed shapes its author imagined.

One session on 2026-09-25 (a real trading day, so the calendar accepts it): a cycle
every 60 s from 09:30:30 with a rejection row, a book read, a spot print and a log
summary line each.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq

from tests.controlled_replay._real_schema import BOOK_COLUMNS, LEDGER_DDL

ET = ZoneInfo("America/New_York")
UTC = dt.UTC
DAY = dt.date(2026, 9, 25)


def _arrow_type(name: str) -> pa.DataType:
    if name.startswith("timestamp"):
        return pa.timestamp("us", tz="UTC")
    return {
        "string": pa.string(),
        "double": pa.float64(),
        "int16": pa.int16(),
        "bool": pa.bool_(),
        "date32[day]": pa.date32(),
    }[name]


BOOK_SCHEMA = pa.schema([(n, _arrow_type(t)) for n, t in BOOK_COLUMNS])


def book_row(
    *,
    key: str,
    occ: str,
    ingest: dt.datetime,
    source: str = "cboe_delayed",
    recorded_at: dt.datetime | None = None,
    **overrides: object,
) -> dict[str, object]:
    """One recorded contract row, every column present (null where the real
    store leaves it null)."""
    row: dict[str, object] = {n: None for n, _ in BOOK_COLUMNS}
    row.update(
        snapshot_key=key,
        occ_symbol=occ,
        root="TSLA",
        right="C",
        strike=370.0,
        expiry=dt.date(2026, 9, 30),
        dte=5,
        bid=1.0,
        ask=1.1,
        bid_size=10.0,
        ask_size=12.0,
        mid=1.05,
        last=1.05,
        volume=100.0,
        volume_known=True,
        open_interest=500.0,
        open_interest_known=True,
        iv=0.5,
        iv_known=True,
        delta=0.3,
        gamma=0.01,
        theta=-0.1,
        vega=0.05,
        vega_known=True,
        snapshot_ts=ingest - dt.timedelta(seconds=910),
        ingest_ts=ingest,
        market_date=DAY,
        source=source,
        spot=370.0,
        underlying_last=370.0,
        underlying_realtime=False,
        data_age_s=910.5,
        age_is_measured=False,
        assumed_delay_s=900.0,
        publisher_stamped=False,
        greeks_source="vendor",
        recorded_at=recorded_at or ingest + dt.timedelta(seconds=10),
    )
    row.update(overrides)
    return row


def write_book(root: Path, rows: Sequence[dict[str, object]], *, name: str = "book-0001-x.parquet",
               date: dt.date = DAY) -> Path:
    directory = root / "option_book" / f"date={date.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    columns = {n: [r[n] for r in rows] for n, _ in BOOK_COLUMNS}
    table = pa.table(columns, schema=BOOK_SCHEMA)
    path = directory / name
    pq.write_table(table, path)
    return path


def make_ledger(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    for ddl in LEDGER_DDL:
        conn.execute(ddl)
    conn.commit()
    return conn


def iso(stamp: dt.datetime) -> str:
    return stamp.astimezone(UTC).isoformat()


def cycle_clock(index: int) -> dt.datetime:
    """The engine's own (µs) clock for cycle `index`: 09:30:30.4 ET + 60 s each."""
    return dt.datetime(2026, 9, 25, 9, 30, 30, 400000, tzinfo=ET) + dt.timedelta(seconds=60 * index)


N_CYCLES = 390


class MiniSession:
    """Paths and stamps of the fixture session on disk."""

    def __init__(self, tmp_path: Path) -> None:
        self.book_root = tmp_path / "parquet"
        self.ledger = tmp_path / "ledger_copy.sqlite3"
        self.log = tmp_path / "tbot.err.log"
        self.tmp_path = tmp_path


def build_session(
    tmp_path: Path,
    *,
    skip_cycles: Sequence[int] = (),
    chain_zero: Sequence[int] = (),
    no_book_for: Sequence[int] = (),
    extra_log_lines: Sequence[str] = (),
    ledger_hook: Callable[[sqlite3.Connection], None] | None = None,
    book_rows_hook: Callable[[list[dict[str, object]]], None] | None = None,
    drive_pct: dict[int, float] | None = None,
    book_lag_s: float = 0.0,
    no_summary_for: Sequence[int] = (),
    spot_offset_s: int = 1,
) -> MiniSession:
    """`skip_cycles` removes a cycle from EVERY store (the bot was down);
    `chain_zero` makes the log report `chain 0` and records no book for it;
    `no_book_for` records a chain in the log but drops that cycle's book;
    `book_lag_s` makes the book read land that long AFTER its cycle's stamp (the
    Webull chain's behaviour), where 0 is the Cboe book's (ingest == cycle clock).
    `no_summary_for` leaves a cycle's summary line out of the log while every other
    store still records it (a log that lost the line, or an era whose log is not
    readable). `spot_offset_s` is how many whole seconds after the cycle's stamp
    its spot print is logged: the real log writes it 0 to 1 s after the stamp, and
    a print in the SAME second as the stamp is the commonest real case."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    s = MiniSession(tmp_path)
    conn = make_ledger(s.ledger)
    lines: list[str] = []
    book: list[dict[str, object]] = []
    for i in range(N_CYCLES):
        if i in skip_cycles:
            continue
        clock = cycle_clock(i)
        conn.execute(
            "INSERT INTO rejection (as_of, rule_code, detail, contract_id, recorded_at) "
            "VALUES (?, 'NO_CANDIDATE', 'nothing', NULL, ?)",
            (iso(clock), iso(clock + dt.timedelta(seconds=9))),
        )
        whole = clock.replace(microsecond=0)
        spot_at = whole + dt.timedelta(seconds=spot_offset_s)
        wrote = whole + dt.timedelta(seconds=9)
        price = 370.0 + (i % 50) / 100
        lines.append(
            f"{DAY.isoformat()} {spot_at:%H:%M:%S} ET INFO    spot: stockanalysis ${price:.2f}, "
            f"pyth ${price + 0.01:.2f} +/-$0.1000 (agree to $0.01)"
        )
        chain = 0 if i in chain_zero else 5142
        if i not in no_summary_for:
            lines.append(
                f"{DAY.isoformat()} {wrote:%H:%M:%S} ET INFO    {whole:%H:%M:%S} L3  "
                f"news 516/321  chain {chain}  cand 0  errors 3"
            )
        if drive_pct and i in drive_pct:
            lines.append(
                f"{DAY.isoformat()} {wrote:%H:%M:%S} ET WARNING cycle error: opening drive "
                f"{drive_pct[i]:+.2f}% from the open: {drive_pct[i]:+.2f}% from the 384.21 open"
            )
        if i not in chain_zero and i not in no_book_for:
            key = f"cboe_delayed@{iso(clock - dt.timedelta(seconds=910))}"
            for occ in ("TSLA260930C00370000", "TSLA260930C00375000"):
                read = clock.astimezone(UTC) + dt.timedelta(seconds=book_lag_s)
                book.append(book_row(key=key, occ=occ, ingest=read))
    lines.extend(extra_log_lines)
    if book_rows_hook:
        book_rows_hook(book)
    write_book(s.book_root, book)
    if ledger_hook:
        ledger_hook(conn)
    conn.commit()
    conn.close()
    s.log.write_text("\n".join(lines) + "\n")
    return s


OCC = "TSLA260930C00370000"
BUY_CYCLE = 20
SELL_CYCLE = 40


def seed_one_round_trip(conn: sqlite3.Connection) -> None:
    """A `ledger_hook` for `build_session`: one contract, a buy decision at cycle
    `BUY_CYCLE` (limit 0.90), a sell at `SELL_CYCLE`, a hold after it, and the two
    fills (a buy of 1 and a sell of 1, signed quantity as the real ledger stores it).
    The real DDL's shapes: `decision.action` and `limit_price`, `fill.qty` signed."""
    conn.execute(
        "INSERT INTO option_contract (contract_id, occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (7,?,'TSLA','2026-09-30',370,'C','TSLA','x','y')",
        (OCC,),
    )
    for decision_id, action, cycle in (
        ("buy-1", "buy", BUY_CYCLE), ("sell-1", "sell", SELL_CYCLE), ("hold-1", "hold", 41),
    ):
        stamp = iso(cycle_clock(cycle))
        conn.execute(
            "INSERT INTO decision (decision_id, as_of, action, contract_id, qty, limit_price, "
            "capability_level, recorded_at) VALUES (?,?,?,7,1,0.9,'L3',?)",
            (decision_id, stamp, action, stamp),
        )
    for key, qty, cycle in (("f-buy", 1, BUY_CYCLE), ("f-sell", -1, SELL_CYCLE)):
        stamp = iso(cycle_clock(cycle) + dt.timedelta(seconds=9))
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?,7,?,0.9,0.07,?,?,'webull')",
            (key, qty, stamp, key),
        )
