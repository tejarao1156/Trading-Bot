"""``load_option_book(occ_symbols=...)``: ask about one contract, read one contract.

The post-mortem needs the rows of one option on one day. Reading the whole day
with the 14 columns it wants took 292 MB at peak (the live bot is 286 MB); the
filter is pushed into the parquet read so the other 2,000-odd contracts of each
snapshot are never decoded (118 MB, measured). The default is unchanged: with no
filter every caller gets exactly what it got before.
"""
import datetime as dt

import pytest

from tbot.storage.option_book import load_option_book
from tests.postmortem_support import golden, write_book

DAY = dt.date(2026, 9, 28)
A = "TSLA261002P00335000"
B = "TSLA261002P00337500"
C = "TSLA260930P00347500"


def _book(tmp_path):
    base = golden()[0]["entry_row"]
    rows = []
    for i, occ in enumerate((A, B, C, A, B)):
        row = dict(base, occ_symbol=occ)
        for key in ("snapshot_ts", "quoted_at", "ingest_ts"):
            row[key] = (dt.datetime.fromisoformat(base[key]) + dt.timedelta(minutes=i)).isoformat()
        rows.append(row)
    write_book(tmp_path, rows)
    return tmp_path


def test_a_one_contract_read_decoded_the_whole_chain(tmp_path):
    root = _book(tmp_path)

    frame = load_option_book(root, DAY, DAY, columns=["bid", "ask"], occ_symbols=[A])

    assert set(frame["occ_symbol"]) == {A}
    assert len(frame) == 2


def test_several_contracts_may_be_asked_for_at_once(tmp_path):
    frame = load_option_book(_book(tmp_path), DAY, DAY, columns=["bid"], occ_symbols=[A, C])
    assert sorted(frame["occ_symbol"]) == sorted([A, A, C])


def test_no_filter_returns_the_whole_chain_exactly_as_before(tmp_path):
    root = _book(tmp_path)
    everything = load_option_book(root, DAY, DAY, columns=["bid"])
    assert len(everything) == 5
    assert list(load_option_book(root, DAY, DAY, columns=["bid"], occ_symbols=None)["occ_symbol"]) == list(
        everything["occ_symbol"])


def test_asking_about_no_contract_was_handed_the_whole_chain(tmp_path):
    frame = load_option_book(_book(tmp_path), DAY, DAY, columns=["bid"], occ_symbols=[])
    assert len(frame) == 0
    assert frame.attrs["skipped_files"] == []


def test_a_contract_that_was_never_recorded_is_an_empty_typed_frame(tmp_path):
    frame = load_option_book(_book(tmp_path), DAY, DAY, columns=["bid", "ask"],
                             occ_symbols=["TSLA261002P00999000"])
    assert len(frame) == 0
    assert {"bid", "ask", "occ_symbol"} <= set(frame.columns)


def test_the_filter_does_not_hide_an_unreadable_file(tmp_path):
    root = _book(tmp_path)
    bad = sorted(root.rglob("*.parquet"))[0]
    bad.write_bytes(b"not parquet")
    frame = load_option_book(root, DAY, DAY, columns=["bid"], occ_symbols=[A])
    assert frame.attrs["skipped_files"] == [str(bad)]


@pytest.mark.parametrize("typo", [["bidd"]])
def test_a_typo_in_a_column_is_still_named_before_any_file_is_opened(tmp_path, typo):
    with pytest.raises(ValueError, match="not option-book columns"):
        load_option_book(_book(tmp_path), DAY, DAY, columns=typo, occ_symbols=[A])
