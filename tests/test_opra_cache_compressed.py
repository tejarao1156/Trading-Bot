"""The cached OPRA files, stored compressed, read back the same.

LEARNING-LOOP T2.1. A full-chain session is about 225 MB of CSV. Stored as
``.bin.gz`` it is a fraction of that, and every reader in
:mod:`tbot.research.opra_cache` must give the same rows from either form.
A reader that only knew ``.bin`` would see a compressed cache as empty, and a
replay over an empty cache reports nothing, which looks like a quiet market.

Each test is named after the wrong answer it stops. Everything runs on
``tmp_path``; no test reads, moves, compresses or deletes a real cache file.
"""
from __future__ import annotations

import datetime as dt
import gzip
import os
import tracemalloc
import zlib
from pathlib import Path

import pytest

from tbot.research import opra_cache
from tbot.research.opra_cache import (
    CBBO_HEADER,
    OHLCV_HEADER,
    PRICE_NULL,
    TS_NULL,
    compress_cache_file,
    discover,
    iter_minute_quotes,
    iter_minutes,
    iter_underlying_bars,
    opra_sessions,
    underlying_slices,
)

OPEN_NS = 1789565460000000000            # 2026-09-16 13:31:00 UTC
MINUTE_NS = 60_000_000_000


def _row(ts_ns: int, iid: int, bid="980000000", ask="1000000000") -> str:
    return (f"{ts_ns},{TS_NULL},193,30,{iid},N,{PRICE_NULL},0,192,"
            f"{bid},{ask},10,10,24,24")


def _session_text(minutes: int = 390, contracts: int = 3) -> str:
    rows = [_row(OPEN_NS + m * MINUTE_NS, 100 + c, bid=str(900_000_000 + m * 1000))
            for m in range(minutes) for c in range(contracts)]
    return CBBO_HEADER + "\n" + "\n".join(rows) + "\n"


def _bars_text() -> str:
    return (OHLCV_HEADER + "\n"
            "1726560000000000000,33,2,16244,227610000000,233400000000,"
            "227000000000,227300000000,691\n"
            "1726560060000000000,33,2,16244,227300000000,233400000000,"
            "227000000000,227500000000,812\n")


def _plain(tmp: Path, text: str, name: str = "s.bin") -> Path:
    path = tmp / name
    path.write_text(text)
    return path


def _gz(tmp: Path, text: str, name: str = "s.bin.gz") -> Path:
    path = tmp / name
    path.write_bytes(gzip.compress(text.encode()))
    return path


# ----------------------------------------------------------- equal rows, both forms
def test_a_compressed_session_read_back_different_rows_than_the_plain_one(tmp_path):
    text = _session_text()
    plain = _plain(tmp_path, text)
    gz = _gz(tmp_path, text)

    assert list(iter_minute_quotes(gz)) == list(iter_minute_quotes(plain))
    assert len(list(iter_minute_quotes(gz))) == 390 * 3

    a = [(m, [q for q in qs]) for m, qs in iter_minutes(plain)]
    b = [(m, [q for q in qs]) for m, qs in iter_minutes(gz)]
    assert a == b and len(a) == 390


def test_compressed_underlying_bars_read_back_different_rows_than_the_plain_ones(
        tmp_path):
    text = _bars_text()
    plain = _plain(tmp_path, text, "bars.bin")
    gz = _gz(tmp_path, text, "bars.bin.gz")
    assert list(iter_underlying_bars(gz)) == list(iter_underlying_bars(plain))
    assert len(list(iter_underlying_bars(gz))) == 2


def test_a_compressed_file_of_the_wrong_schema_is_still_refused_by_name(tmp_path):
    gz = _gz(tmp_path, _bars_text(), "bars.bin.gz")
    with pytest.raises(ValueError, match="cbbo-1m"):
        list(iter_minute_quotes(gz))
    gz2 = _gz(tmp_path, _session_text(5), "q.bin.gz")
    with pytest.raises(ValueError, match="ohlcv-1m"):
        list(iter_underlying_bars(gz2))


def test_a_compressed_file_is_recognised_by_its_content_not_its_name(tmp_path):
    """A gzip stream under a ``.bin`` name still reads. A plain file under ``.gz`` too."""
    text = _session_text(3)
    gz_named_bin = tmp_path / "odd.bin"
    gz_named_bin.write_bytes(gzip.compress(text.encode()))
    plain_named_gz = tmp_path / "odd2.bin.gz"
    plain_named_gz.write_text(text)
    assert len(list(iter_minute_quotes(gz_named_bin))) == 9
    assert len(list(iter_minute_quotes(plain_named_gz))) == 9


# ------------------------------------------------------------------ discovery
def test_discover_did_not_list_a_compressed_session(tmp_path):
    """``discover`` globbed ``*.bin`` only, so a compressed cache was an empty one."""
    text = _session_text()
    plain_dir = tmp_path / "plain"
    gz_dir = tmp_path / "gz"
    plain_dir.mkdir()
    gz_dir.mkdir()
    _plain(plain_dir, text)
    _gz(gz_dir, text)

    want, = discover(plain_dir)
    got, = discover(gz_dir)

    assert got.schema == want.schema == "cbbo-1m"
    assert got.first_ts == want.first_ts
    assert got.last_ts == want.last_ts
    assert got.session_date == want.session_date == dt.date(2026, 9, 16)
    assert got.span_minutes == want.span_minutes
    assert got.path.name == "s.bin.gz"
    assert got.compressed is True and want.compressed is False


def test_the_size_of_a_compressed_slice_is_the_size_of_its_rows_not_of_its_file(
        tmp_path):
    """``size_bytes`` ranks two slices of one day when their spans tie.

    Measured on the compressed file it would rank a compressed slice below a
    plain one holding fewer rows. It is the plain CSV's length, in either form,
    and the bytes actually on disk are a separate field.
    """
    text = _session_text()
    plain = _plain(tmp_path, text)
    gz = _gz(tmp_path, text, "g.bin.gz")
    sizes = {s.path.name: s for s in discover(tmp_path)}

    assert sizes["s.bin"].size_bytes == len(text.encode())
    assert sizes["g.bin.gz"].size_bytes == len(text.encode())
    assert sizes["g.bin.gz"].stored_bytes == gz.stat().st_size
    assert sizes["g.bin.gz"].stored_bytes < sizes["g.bin.gz"].size_bytes / 4
    assert sizes["s.bin"].stored_bytes == plain.stat().st_size
    assert "compressed" in sizes["g.bin.gz"].describe()
    assert "compressed" not in sizes["s.bin"].describe()


def test_a_session_stored_in_both_forms_was_counted_twice(tmp_path, caplog):
    """A crash between writing the ``.gz`` and removing the ``.bin`` leaves both.

    Listed twice, the underlying bars of that day would be replayed twice.
    One slice per file name, and the plain file wins.
    """
    _plain(tmp_path, _bars_text(), "bars.bin")
    _gz(tmp_path, _bars_text(), "bars.bin.gz")

    with caplog.at_level("WARNING", logger="tbot.research.opra_cache"):
        found = underlying_slices(tmp_path)

    assert [s.path.name for s in found] == ["bars.bin"]
    assert "bars.bin" in caplog.text and "both" in caplog.text


def test_a_half_written_compression_is_not_a_cached_session(tmp_path):
    """The ``.tmp`` of a compression in progress is never listed or read."""
    (tmp_path / "s.bin.gz.tmp").write_bytes(gzip.compress(_session_text(3).encode()))
    (tmp_path / "s.bin.tmp").write_text(_session_text(3))
    assert discover(tmp_path) == []


def test_sessions_are_keyed_by_eastern_date_in_either_form(tmp_path):
    _gz(tmp_path, _session_text(390), "full.bin.gz")
    _plain(tmp_path, _session_text(12), "subset.bin")
    sessions = opra_sessions(tmp_path)
    assert list(sessions) == [dt.date(2026, 9, 16)]
    assert sessions[dt.date(2026, 9, 16)].path.name == "full.bin.gz"


def test_a_header_only_compressed_file_is_not_a_session(tmp_path):
    _gz(tmp_path, CBBO_HEADER + "\n", "empty.bin.gz")
    assert discover(tmp_path) == []


def test_a_one_row_compressed_file_has_equal_first_and_last_timestamps(tmp_path):
    _gz(tmp_path, CBBO_HEADER + "\n" + _row(OPEN_NS, 1) + "\n", "one.bin.gz")
    only, = discover(tmp_path)
    assert only.first_ts == only.last_ts


def test_a_truncated_compressed_file_is_skipped_by_discovery_not_listed(
        tmp_path, caplog):
    whole = gzip.compress(_session_text().encode())
    (tmp_path / "cut.bin.gz").write_bytes(whole[: len(whole) // 2])
    with caplog.at_level("WARNING", logger="tbot.research.opra_cache"):
        assert discover(tmp_path) == []
    assert "cut.bin.gz" in caplog.text


# --------------------------------------------------- loud failure, not a prefix
def test_a_truncated_compressed_session_replayed_a_prefix_without_saying_so(
        tmp_path):
    """A replay over half a session reports half a day as the day.

    The reader raises when the stream ends early. It never yields the rows it
    managed to decode and stops.
    """
    whole = gzip.compress(_session_text().encode())
    cut = tmp_path / "cut.bin.gz"
    cut.write_bytes(whole[: len(whole) // 2])
    with pytest.raises(EOFError):
        list(iter_minute_quotes(cut))


def test_a_corrupt_compressed_session_raises_rather_than_decoding_garbage(tmp_path):
    whole = bytearray(gzip.compress(_session_text().encode()))
    for i in range(200, 260):
        whole[i] ^= 0xFF
    bad = tmp_path / "bad.bin.gz"
    bad.write_bytes(bytes(whole))
    with pytest.raises((OSError, EOFError, zlib.error)):
        list(iter_minute_quotes(bad))


# ------------------------------------------------------------------ streaming
def test_the_loader_streams_a_compressed_session_rather_than_materialising_it(
        tmp_path):
    """The same bound as the plain file: peak allocation far below the file's size."""
    rows = [_row(OPEN_NS + (i // 500) * MINUTE_NS, i % 500) for i in range(60_000)]
    text = CBBO_HEADER + "\n" + "\n".join(rows) + "\n"
    gz = _gz(tmp_path, text, "big.bin.gz")
    assert len(text) > 5_000_000

    tracemalloc.start()
    seen = sum(1 for _ in iter_minute_quotes(gz))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert seen == 60_000
    assert peak < 1_000_000, f"peak {peak} suggests the file was materialised"


# -------------------------------------------------------------- compressing
def test_compressing_a_settled_download_replaces_it_with_a_file_that_reads_back_equal(
        tmp_path):
    text = _session_text()
    plain = _plain(tmp_path, text)
    before = list(iter_minute_quotes(plain))

    out = compress_cache_file(plain)

    assert out == tmp_path / "s.bin.gz"
    assert out.is_file() and not plain.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["s.bin.gz"], (
        "a temporary file was left behind")
    assert gzip.decompress(out.read_bytes()) == text.encode()
    assert list(iter_minute_quotes(out)) == before
    assert out.stat().st_size < len(text.encode()) / 4


def test_compressing_the_same_content_twice_gives_the_same_bytes(
        tmp_path, monkeypatch):
    """No timestamp or file name in the header, so a re-run changes nothing.

    The clock is moved a day between the two runs. Without that, two runs in
    the same second agree even when the header carries the time.
    """
    import time

    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    text = _session_text(30)
    one = compress_cache_file(_plain(a, text))
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 86_400)
    two = compress_cache_file(_plain(b, text))
    assert one.read_bytes() == two.read_bytes()


def test_the_original_was_deleted_though_the_copy_did_not_read_back_equal(
        tmp_path, monkeypatch):
    """The plain file is the only copy of a purchase. It goes last, and only if proven."""
    text = _session_text(30)
    plain = _plain(tmp_path, text)
    monkeypatch.setattr(opra_cache, "_gzip_digest", lambda path: ("0" * 64, 1))

    with pytest.raises(ValueError, match="did not read back equal"):
        compress_cache_file(plain)

    assert plain.read_text() == text
    assert [p.name for p in tmp_path.iterdir()] == ["s.bin"], (
        "the failed copy, or its temporary, was left in the cache")


def test_compression_never_overwrites_a_different_file_of_the_same_name(tmp_path):
    text = _session_text(30)
    plain = _plain(tmp_path, text)
    other = tmp_path / "s.bin.gz"
    other.write_bytes(gzip.compress(b"someone else's bytes"))

    with pytest.raises(FileExistsError, match="differs"):
        compress_cache_file(plain)

    assert plain.read_text() == text
    assert gzip.decompress(other.read_bytes()) == b"someone else's bytes"


def test_a_compression_interrupted_after_the_copy_finishes_on_the_next_run(tmp_path):
    """Crash between the rename and the delete: both exist, and they are equal."""
    text = _session_text(30)
    plain = _plain(tmp_path, text)
    twin = _gz(tmp_path, text)

    out = compress_cache_file(plain)

    assert out == twin and twin.is_file() and not plain.exists()
    assert gzip.decompress(twin.read_bytes()) == text.encode()


def test_only_a_plain_file_can_be_compressed(tmp_path):
    gz = _gz(tmp_path, _session_text(3))
    with pytest.raises(ValueError, match="already compressed"):
        compress_cache_file(gz)
    with pytest.raises(FileNotFoundError):
        compress_cache_file(tmp_path / "missing.bin")
    not_bin = tmp_path / "notes.txt"
    not_bin.write_text("x")
    with pytest.raises(ValueError, match=r"\.bin"):
        compress_cache_file(not_bin)


def test_the_compressed_suffix_is_the_one_the_discovery_globs(tmp_path):
    """A name written by ``compress_cache_file`` is found by ``discover``."""
    plain = _plain(tmp_path, _session_text(5), "q.bin")
    compress_cache_file(plain)
    found, = discover(tmp_path)
    assert found.path.name == "q" + ".bin" + opra_cache.COMPRESSED_SUFFIX


# ------------------------------------------------- discovery is not repeated
def _watch_gzip_opens(monkeypatch) -> list[str]:
    """Names of the compressed files opened from here on."""
    opened: list[str] = []
    real = gzip.open

    def counting(path, *args, **kwargs):
        opened.append(Path(path).name)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(gzip, "open", counting)
    return opened


def test_a_second_discover_decompressed_every_compressed_file_again(
        tmp_path, monkeypatch):
    """Finding the last row of a compressed file means reading all of it.

    About 2.7 s for a 225 MB session, and ``discover`` runs on every replay, so
    minutes over a cache of 49 sessions. A file whose path, size and
    modification time are unchanged is not read twice in one process.
    """
    _gz(tmp_path, _session_text(), "a.bin.gz")
    _gz(tmp_path, _session_text(50), "b.bin.gz")
    first = discover(tmp_path)

    opened = _watch_gzip_opens(monkeypatch)
    second = discover(tmp_path)

    assert opened == [], f"read again: {opened}"
    assert second == first and len(first) == 2


def test_a_changed_compressed_file_was_served_from_stale_bounds(tmp_path):
    """The cache is keyed on the file as it is, not on its name."""
    path = _gz(tmp_path, _session_text(100), "s.bin.gz")
    before, = discover(tmp_path)
    st = path.stat()

    path.write_bytes(gzip.compress(_session_text(200).encode()))
    # Put the old modification time back: only the size says the file changed.
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    after, = discover(tmp_path)

    assert after.last_ts > before.last_ts
    assert after.size_bytes > before.size_bytes
    assert after.stored_bytes == path.stat().st_size


def test_a_touched_compressed_file_was_served_from_stale_bounds(
        tmp_path, monkeypatch):
    """Same bytes, same size, newer modification time: read again.

    Isolates the time from the size, so a key that dropped either would fail
    one of these two tests.
    """
    path = _gz(tmp_path, _session_text(60), "s.bin.gz")
    first = discover(tmp_path)
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert path.stat().st_size == st.st_size

    opened = _watch_gzip_opens(monkeypatch)
    second = discover(tmp_path)

    assert opened, "a file with a new modification time was served from the cache"
    assert second == first
