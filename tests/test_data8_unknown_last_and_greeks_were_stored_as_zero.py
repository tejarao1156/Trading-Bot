"""DATA-8 (gap hunt, 20 Nov 2026; built 21 Nov): an absent last price and an absent greek were stored as a zero.

THE MISTAKE. ``quote_from_snapshot`` reads ``last`` as ``price or close or 0.0`` and ``delta``, ``gamma``
and ``theta`` as ``value or 0.0``. A vendor that sent none of them and a vendor that sent a zero then read
the same in the option book: 7,761 rows carried ``last`` 0.0 for "unknown", and no column said whether a
stored delta, gamma or theta was the vendor's. ``volume``, ``open_interest``, ``iv`` and ``vega`` already
have a ``*_known`` flag for exactly this reason; the other three greeks did not.

THE FIX (record only; no reader of ``OptionQuote`` changes). The option-book writer stores NULL for an
unknown ``last`` (``OptionQuote.last`` stays a float, so nothing that reads a quote changes). ``OptionQuote``
gains ``delta_known``, ``gamma_known`` and ``theta_known`` at the end, ``bool | None = None``: ``webull_quotes``
sets them from presence, every other source leaves them ``None`` (it never said) and the book stores NULL
for it, never True. Three columns are appended at the end of the option-book schema; an older file reads
them back as NULL. ``last_trade_at`` keeps its name and is documented as the vendor's price stamp.

Not built, on purpose: a rename of ``last_trade_at`` (13 test files and the parquet history name it) and a
reader of any of the new columns.
"""
from __future__ import annotations

import ast
import dataclasses
import math
import pathlib

import pyarrow.parquet as pq
import pytest

from tbot.data.chain import OptionQuote
from tbot.data.webull_quotes import quote_from_snapshot
from tbot.storage.option_book import (
    SCHEMA,
    OptionBookRecorder,
    band_rows,
    column_coverage,
    load_option_book,
)
from tests.test_an_absent_vendor_figure_was_stored_as_a_vendor_zero import _from_webull, _webull_row
from tests.test_option_book import ASOF, _quote, _snap
from tests.test_webull_quotes import LIVE_ROW

FLAGS = ("delta_known", "gamma_known", "theta_known")
GREEKS = ("delta", "gamma", "theta")


# ============================================================ last
@pytest.mark.parametrize("last", [0.0, -0.0, float("nan"), float("inf"), -1.0])
def test_an_unknown_last_price_was_stored_as_zero(last):
    """0.0 is the stand-in every parser writes for "the vendor sent no last"; a trade cannot print at zero
    or below, so none of these is a price. NULL in the book."""
    [row] = band_rows(_snap([_quote(last=last)]), ASOF)
    assert row["last"] is None, f"last={last!r} was stored as a price"


def test_a_published_last_price_was_not_dropped():
    [row] = band_rows(_snap([_quote(last=8.31)]), ASOF)
    assert row["last"] == 8.31
    [tiny] = band_rows(_snap([_quote(last=0.01)]), ASOF)
    assert tiny["last"] == 0.01, "the smallest tick is a price"


def test_the_quote_still_carries_its_float_last():
    """Nothing that reads a quote changes: ``OptionQuote.last`` is still the number it was."""
    q = quote_from_snapshot({"symbol": "TSLA260925C00370000", "bid": 9.6, "ask": 9.8})
    assert q is not None and q.quote.last == 0.0 and isinstance(q.quote.last, float)


def test_an_unknown_last_price_was_read_back_as_zero(tmp_path):
    recorder = OptionBookRecorder(root=tmp_path, compact_every=1000)
    assert recorder.record(_snap([_quote(last=0.0)]), ASOF) == 1
    frame = load_option_book(tmp_path)
    assert frame["last"].isna().all()
    cov = column_coverage(tmp_path, "last")
    assert cov.present == 0 and cov.rows == 1


# ============================================================ the three greeks
@pytest.mark.parametrize("greek", GREEKS)
def test_a_greek_the_vendor_did_not_send_was_stored_as_zero_with_no_flag(greek):
    """The vendor omitted it: the float is the stand-in 0.0 and the flag says so. The same row with the
    figure present reads True, and a vendor-published zero is a measurement (True), not an absence."""
    row = _webull_row()
    assert getattr(_from_webull(row), f"{greek}_known") is True
    del row[greek]
    q = _from_webull(row)
    assert getattr(q, greek) == 0.0
    assert getattr(q, f"{greek}_known") is False, f"an absent {greek} was reported as published"
    # only that flag moved
    for other in GREEKS:
        if other != greek:
            assert getattr(q, f"{other}_known") is True
    zero = _from_webull(_webull_row(**{greek: 0.0}))
    assert getattr(zero, f"{greek}_known") is True, "a published zero was called absent"


@pytest.mark.parametrize("greek", GREEKS)
def test_a_null_greek_was_called_published(greek):
    """The vendor sent the key with no value (``None``): that is absent too."""
    q = _from_webull(_webull_row(**{greek: None}))
    assert getattr(q, f"{greek}_known") is False


@pytest.mark.parametrize("greek", GREEKS)
@pytest.mark.parametrize("raw", ["nan", float("nan"), "inf", float("inf"), "-inf"])
def test_a_published_nan_greek_was_called_published(greek, raw):
    """``_f`` turns the text "nan" into a float NaN, which is not ``None``: the flag read True for a figure
    that is not a number. A published NaN or infinity is not a published greek."""
    q = _from_webull(_webull_row(**{greek: raw}))
    assert getattr(q, f"{greek}_known") is False, f"{greek}={raw!r} was reported as published"
    for other in GREEKS:
        if other != greek:
            assert getattr(q, f"{other}_known") is True


def test_yesterdays_close_was_stored_as_a_last_trade():
    """Review S5. The Webull parse reads ``last`` as ``price or close or 0.0``. When the vendor has no
    trade price the float is the PREVIOUS CLOSE, a positive number, and the writer kept it as a price. A
    close is not a last trade: the float stays what it was (nothing that reads a quote changes), the quote
    says it is not a trade price, and the book stores NULL."""
    row = _webull_row(price=None, close=4.2)
    q = _from_webull(row)
    assert q.last == 4.2, "the float must not move: readers of a quote still get the close"
    assert q.last_known is False
    [stored] = band_rows(_snap([q]), ASOF)
    assert stored["last"] is None, "yesterday's close was stored as the last trade"

    for variant in (_webull_row(price=0.0, close=4.2), _webull_row(price="nan", close=4.2),
                    _webull_row(price=None, close=None), _webull_row(price=-1.0, close=4.2)):
        v = _from_webull(variant)
        assert v.last_known is False
        assert band_rows(_snap([v]), ASOF)[0]["last"] is None


def test_a_published_trade_price_was_dropped_for_the_close():
    """The control: a published price is the last, whatever the close is, and is stored."""
    q = _from_webull(_webull_row(price=9.7, close=4.2))
    assert q.last == 9.7 and q.last_known is True
    assert band_rows(_snap([q]), ASOF)[0]["last"] == 9.7


def test_a_source_that_never_says_its_last_was_stored_as_not_a_trade():
    """Cboe, Nasdaq, Yahoo leave ``last_known`` None: the book keeps its price as before (and a zero
    is still NULL by the rule above)."""
    q = _quote(last=8.31)
    assert q.last_known is None
    assert band_rows(_snap([q]), ASOF)[0]["last"] == 8.31


def test_a_source_that_never_says_was_stored_as_having_published_its_greeks():
    """Cboe, Nasdaq and Yahoo do not set the three flags: ``None``, stored as NULL. Never True: a
    default of True would say every greek of a failed Nasdaq solve was a measurement."""
    q = _quote()
    assert (q.delta_known, q.gamma_known, q.theta_known) == (None, None, None)
    [row] = band_rows(_snap([q]), ASOF)
    assert [row[f] for f in FLAGS] == [None, None, None]


def test_the_greek_flag_columns_were_hard_wired_in_the_writer(tmp_path):
    """``"iv_known": True`` hard-wired into the writer once passed the whole suite
    (``test_iv_known_was_written_by_five_and_read_by_nobody``). Each row's own flags come back, row by row,
    through the real recorder and loader."""
    quotes = [
        _quote(occ_symbol="TSLA260918C00370000", delta_known=True, gamma_known=True, theta_known=True),
        _quote(occ_symbol="TSLA260918C00371000", strike=371.0,
               delta_known=False, gamma_known=True, theta_known=False),
        _quote(occ_symbol="TSLA260918C00372000", strike=372.0),
    ]
    recorder = OptionBookRecorder(root=tmp_path, compact_every=1000)
    assert recorder.record(_snap(quotes), ASOF) == 3
    frame = load_option_book(tmp_path).set_index("occ_symbol")

    def flags(sym):
        return tuple(None if v != v or v is None else bool(v)
                     for v in (frame.loc[sym, f] for f in FLAGS))

    assert flags("TSLA260918C00370000") == (True, True, True)
    assert flags("TSLA260918C00371000") == (False, True, False)
    assert flags("TSLA260918C00372000") == (None, None, None)


def test_an_old_option_book_file_read_back_without_the_greek_flags(tmp_path):
    recorder = OptionBookRecorder(root=tmp_path, compact_every=1000)
    assert recorder.record(_snap([_quote(delta_known=True)]), ASOF) == 1
    [path] = sorted(tmp_path.rglob("*.parquet"))
    pq.write_table(pq.read_table(path).drop_columns(list(FLAGS)), path)   # what an older file is
    frame = load_option_book(tmp_path)
    assert len(frame) == 1
    assert all(frame[f].isna().all() for f in FLAGS)
    assert column_coverage(tmp_path, "delta_known").present == 0


def test_the_greek_flags_come_last_in_the_option_book_schema():
    """Appended, after every column an older file has."""
    names = list(SCHEMA.names)
    assert names[-3:] == list(FLAGS)
    assert names.index("book_scope") == len(names) - 4
    for f in FLAGS:
        assert str(SCHEMA.field(f).type) == "bool"


# ============================================================ the parse changed nothing else
def _reference_old_quote(row: dict) -> dict:
    """What ``quote_from_snapshot`` built before DATA-8, written out field by field here so that the test
    does not read the function it is checking (a literal of the 20 Nov code, ``git show 59c1e93d``)."""
    def f(key):
        v = row.get(key)
        if v is None or isinstance(v, bool):
            return None
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return x if math.isfinite(x) else None

    volume, oi, vega, iv = f("volume"), f("open_interest"), f("vega"), f("imp_vol")
    return dict(
        bid=f("bid"), ask=f("ask"), bid_size=f("bid_size"), ask_size=f("ask_size"),
        last=f("price") or f("close") or 0.0, volume=volume or 0.0, open_interest=oi or 0.0,
        iv=iv or 0.0, delta=f("delta") or 0.0, gamma=f("gamma") or 0.0, theta=f("theta") or 0.0,
        vega=vega or 0.0, volume_known=volume is not None, open_interest_known=oi is not None,
        iv_known=iv is not None, vega_known=vega is not None)


def _variants():
    yield dict(LIVE_ROW)
    yield _webull_row()
    for key in ("delta", "gamma", "theta", "vega", "imp_vol", "volume", "open_interest", "price",
                "bid_size", "ask_size"):
        row = _webull_row()
        del row[key]
        yield row
    yield _webull_row(delta=0.0, gamma=0.0, theta=0.0, price=0.0, close=0.0)
    yield _webull_row(delta=None, gamma=None, theta=None, price=None, close=4.2)


def test_quote_from_snapshot_changed_a_field_it_was_not_asked_to():
    """A differential: for every recorded and synthetic row, every field of the built quote except the
    three new flags equals what the parse built before."""
    seen = 0
    for row in _variants():
        snap = quote_from_snapshot(row)
        if snap is None:
            continue
        seen += 1
        q = snap.quote
        for name, expected in _reference_old_quote(row).items():
            assert getattr(q, name) == expected, f"{row.get('symbol')}: {name} changed"
        assert q.last_trade_at is not None or "last_trade_time" not in row
    assert seen >= 10


def test_the_live_row_reports_its_own_greeks_as_published():
    q = quote_from_snapshot(dict(LIVE_ROW)).quote
    for greek in GREEKS:
        present = LIVE_ROW.get(greek) is not None
        assert getattr(q, f"{greek}_known") is present


def test_the_vendors_name_for_a_stamp_was_a_trade_time():
    """``last_trade_at`` keeps its name (13 test files and the parquet history carry it) and says what it
    is: on Webull the stamp moves with the quote, not with a trade (915 of 3,096 pre-market rows carried a
    'last trade' after 07:00). The two places that name it say so."""
    option_book = pathlib.Path(__file__).resolve().parent.parent / "src" / "tbot" / "storage" / "option_book.py"
    chain = pathlib.Path(__file__).resolve().parent.parent / "src" / "tbot" / "data" / "chain.py"
    assert "vendor price stamp" in option_book.read_text()
    tree = ast.parse(chain.read_text())
    doc = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "OptionQuote")
    source = ast.get_source_segment(chain.read_text(), doc)
    assert "vendor price stamp" in source
    assert "last_trade_at" in SCHEMA.names and "last_trade_at" in OptionQuote.__dataclass_fields__


def test_the_new_fields_are_defaulted_and_last_in_the_quote():
    """Constructing a quote the old way still works, and the fields come after every existing one."""
    names = list(OptionQuote.__dataclass_fields__)
    assert names[-4:] == [*FLAGS, "last_known"]
    assert all(OptionQuote.__dataclass_fields__[f].default is None for f in (*FLAGS, "last_known"))
    q = dataclasses.replace(_quote(), delta_known=False)
    assert q.delta_known is False and q.gamma_known is None
