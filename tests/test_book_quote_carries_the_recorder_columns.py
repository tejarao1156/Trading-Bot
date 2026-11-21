"""LEARNING-LOOP T1.4 part A: ``BookQuote`` dropped columns the recorder wrote.

The recorded option book stores open interest, implied volatility, gamma, vega,
their ``*_known`` flags, the venue's own quote stamp and the publisher flag.
``BOOK_COLUMNS`` never asked parquet for them, so a replay could not rebuild the
quote the live picker read. The ``long_term`` picker refuses a quote whose
``open_interest_known`` is not true, so a replay built from this class refused
every recorded row.

Unknown stays ``None``, never zero, and each flag travels beside the number it
qualifies. A flag of ``False`` with a stored ``0.0`` is the recorder's absent-data
placeholder and is NOT turned into a measurement here: both are passed on, as
:func:`tbot.research.intraday_exit_replay._recorded_quote` pairs them.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

import tbot.research.option_book_replay as obr
from tbot.research.option_book_replay import BookQuote, iter_book_snapshots
from tbot.storage.option_book import DIR_NAME, SCHEMA

SESSION = dt.date(2026, 9, 18)
OPEN = dt.datetime(2026, 9, 18, 13, 30, tzinfo=dt.UTC)
OCC = "TSLA260921C00375000"
EXPIRY = dt.date(2026, 9, 21)
QUOTED_AT = dt.datetime(2026, 9, 18, 13, 29, 30, tzinfo=dt.UTC)

NEW_FIELDS = ("open_interest", "open_interest_known", "iv", "iv_known", "delta",
              "gamma", "vega", "vega_known", "quoted_at", "publisher_stamped")


def _row(**over) -> dict:
    taken = OPEN
    row = {
        "snapshot_key": f"webull_chain~{taken.isoformat()}",
        "occ_symbol": OCC, "root": "TSLA", "right": "C", "strike": 375.0,
        "expiry": EXPIRY, "dte": 3, "bid": 1.00, "ask": 1.02, "bid_size": 40.0,
        "ask_size": 12.0, "mid": 1.01, "last": None, "last_trade_at": None,
        "volume": None, "volume_known": False,
        "open_interest": 2500.0, "open_interest_known": True,
        "iv": 0.62, "iv_known": True, "delta": 0.41, "gamma": 0.012,
        "theta": -0.4, "vega": 0.21, "vega_known": True,
        "snapshot_ts": taken, "ingest_ts": taken, "market_date": SESSION,
        "source": "webull_chain", "spot": 370.0, "underlying_last": 370.0,
        "underlying_realtime": True, "data_age_s": 0.0, "age_is_measured": True,
        "assumed_delay_s": None, "publisher_stamped": True,
        "greeks_source": "vendor", "greeks_solved_at": None, "solved_rate": None,
        "solved_rate_source": None, "quoted_at": QUOTED_AT, "quote_age_s": 30.0,
        "field_sources": None, "recorded_at": taken,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }
    row.update(over)
    return row


def _write(tmp_path: Path, rows: list[dict], schema: pa.Schema = SCHEMA) -> Path:
    directory = tmp_path / DIR_NAME / f"date={SESSION.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    trimmed = [{f.name: r[f.name] for f in schema} for r in rows]
    pq.write_table(pa.Table.from_pylist(trimmed, schema=schema),
                   directory / "book-0001-aaaa.parquet")
    return tmp_path


def _quote_of(tmp_path: Path, rows: list[dict],
              schema: pa.Schema = SCHEMA) -> BookQuote:
    _write(tmp_path, rows, schema)
    snapshots = list(iter_book_snapshots(tmp_path, symbols=[OCC]))
    assert len(snapshots) == 1
    quote = snapshots[0].get(OCC)
    assert quote is not None
    return quote


def test_book_quote_dropped_open_interest_so_the_long_term_picker_refused_every_recorded_row(
        tmp_path):
    """The recorded open interest and its flag reach the quote the picker reads."""
    quote = _quote_of(tmp_path, [_row()])
    assert quote.open_interest == 2500.0
    assert quote.open_interest_known is True


def test_book_quote_asks_parquet_for_every_recorder_column_it_carries():
    """The column list and the dataclass cannot drift apart."""
    for name in NEW_FIELDS:
        assert name in obr.BOOK_COLUMNS, f"{name} is not read from the book"
        assert name in BookQuote.__dataclass_fields__, f"BookQuote has no {name}"
        assert BookQuote.__dataclass_fields__[name].default is None, (
            f"{name} must default to None so every older construction is unchanged")


def test_book_quote_passes_iv_vega_and_the_greeks_with_the_flags_beside_them(tmp_path):
    quote = _quote_of(tmp_path, [_row()])
    assert (quote.iv, quote.iv_known) == (0.62, True)
    assert (quote.vega, quote.vega_known) == (0.21, True)
    assert quote.gamma == 0.012 and quote.delta == 0.41
    assert quote.quoted_at == QUOTED_AT
    assert quote.publisher_stamped is True


def test_book_quote_kept_the_recorders_placeholder_zero_beside_its_false_flag(tmp_path):
    """An iv of 0.0 with ``iv_known`` False is a refusal to solve, not a volatility.

    The flag is what says so, so the flag must reach the consumer with the
    number. Dropping either half is the "confident zero" defect.
    """
    quote = _quote_of(tmp_path, [_row(iv=0.0, iv_known=False, vega=0.0,
                                      vega_known=False, open_interest=0.0,
                                      open_interest_known=False)])
    assert (quote.iv, quote.iv_known) == (0.0, False)
    assert (quote.vega, quote.vega_known) == (0.0, False)
    assert (quote.open_interest, quote.open_interest_known) == (0.0, False)


def test_an_absent_recorder_column_stays_none_and_is_never_read_as_zero(tmp_path):
    quote = _quote_of(tmp_path, [_row(
        open_interest=None, open_interest_known=None, iv=None, iv_known=None,
        gamma=None, vega=None, vega_known=None, quoted_at=None,
        publisher_stamped=None)])
    for name in ("open_interest", "open_interest_known", "iv", "iv_known",
                 "gamma", "vega", "vega_known", "quoted_at", "publisher_stamped"):
        assert getattr(quote, name) is None, name


def test_a_file_written_before_the_columns_existed_reads_them_back_as_none(tmp_path):
    """A file with none of the nine new columns reads each of them back as NULL.

    ``pq.read_table(path, schema=SCHEMA)`` fills a column the file lacks with
    NULL, so no migration is needed and nothing is read as zero.
    """
    nine = ("open_interest", "open_interest_known", "iv", "iv_known", "gamma",
            "vega", "vega_known", "quoted_at", "publisher_stamped")
    old = pa.schema([f for f in SCHEMA if f.name not in nine])
    quote = _quote_of(tmp_path, [_row()], schema=old)
    for name in nine:
        assert getattr(quote, name) is None, name
    assert quote.delta == 0.41                 # a column the old file did carry


def test_a_thirty_nine_column_file_reads_the_newer_recorder_columns_as_none(tmp_path):
    """151 of the 157 files on disk predate ``quoted_at`` and ``iv_known``."""
    old = pa.schema([f for f in SCHEMA
                     if f.name not in ("quoted_at", "quote_age_s", "field_sources",
                                       "iv_known", "greeks_solved_at")])
    quote = _quote_of(tmp_path, [_row()], schema=old)
    assert quote.iv_known is None and quote.quoted_at is None
    assert quote.open_interest == 2500.0       # a column that file did carry


def test_book_quote_still_builds_from_the_old_keyword_fields():
    """Every keyword construction written before the new fields keeps working."""
    quote = BookQuote(occ_symbol=OCC, snapshot_key="k", taken_at=OPEN,
                      source="nasdaq_chain", expiry=EXPIRY, right="C",
                      strike=375.0, bid=1.0, ask=1.02, bid_size=None,
                      ask_size=None, recorded_mid=1.01, data_age_s=900.0)
    for name in NEW_FIELDS:
        if name != "delta":
            assert getattr(quote, name) is None, name
