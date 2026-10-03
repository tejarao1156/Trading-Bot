"""Build group WO-E-NR2: the request limiter's ledger file, hardened.

The shared request ledger (``_RollingRequestLimiter``) is a small JSON file
other processes write. The WO-E verifier found four ways it could hurt the
trading path or grow without bound; each test below is named after one.

No network, no credentialed SDK, nothing that can place an order.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

from tbot.data import webull_chain
from tbot.data.webull_chain import (
    SNAPSHOT_REQUESTS_PER_60S,
    WebullChainBuilder,
    _RollingRequestLimiter,
)
from tests.test_webull_chain_production_cap import (
    NOW,
    TimedReader,
    Timeline,
    _burst,
    _stock,
    _wide_hot_book,
)


def _chain_fetch_with_ledger(tmp_path: Path, ledger_bytes: bytes):
    """One whole chain fetch against a builder whose snapshot ledger is the
    given bytes. Returns the reader so the requests it received can be counted."""
    rows, answers = _wide_hot_book()
    rate = tmp_path / "rate"
    rate.mkdir()
    (rate / "option_snapshot.json").write_bytes(ledger_bytes)
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers,
                         stock=_stock())
    builder = WebullChainBuilder(
        reader, tmp_path / "data", budget_s=600.0, clock=timeline,
        wall_clock=timeline.wall, rate_ledger_dir=rate)
    builder.fetch(timeline.wall())
    return reader


# ------------------------------------------------------------------ NR2-1
def test_a_ledger_file_that_was_not_utf8_stopped_every_chain_fetch(tmp_path: Path):
    """``read_text`` raised ``UnicodeDecodeError`` (a ``ValueError``, not an
    ``OSError``) out of ``remaining``; the fetch's catch-all turned it into
    'fetch failed unexpectedly', zero requests, no option book, on every cycle
    until someone fixed the file. An unreadable ledger is counted from memory."""
    reader = _chain_fetch_with_ledger(tmp_path, b"\xff\xfe\x00\x80 not utf-8 \xc3\x28")

    assert len(reader.snapshot_at) == SNAPSHOT_REQUESTS_PER_60S


def test_a_deeply_nested_ledger_file_stopped_every_chain_fetch(tmp_path: Path):
    """``json.loads`` of an array nested 200,000 deep raises ``RecursionError``
    (not a ``ValueError``): the same refusal on every cycle."""
    reader = _chain_fetch_with_ledger(tmp_path, b"[" * 200_000 + b"]" * 200_000)

    assert len(reader.snapshot_at) == SNAPSHOT_REQUESTS_PER_60S


def test_an_unreadable_ledger_raised_out_of_remaining_or_warned_every_cycle(
    tmp_path: Path, caplog,
):
    """The limiter itself: ``remaining`` never raises on an unreadable file,
    keeps counting this process's own sends, and says so once, not per call."""
    for name, content in (("utf8", b"\xff\xfe\xfa"), ("deep", b"[" * 200_000)):
        path = tmp_path / name / "option_snapshot.json"
        path.parent.mkdir()
        path.write_bytes(content)
        limiter = _RollingRequestLimiter(48, path)
        with caplog.at_level(logging.WARNING, logger=webull_chain.log.name):
            caplog.clear()
            sent = _burst(limiter, NOW)
            for step in range(5):
                limiter.remaining(NOW + dt.timedelta(seconds=step))
        assert len(sent) == 48, name
        assert limiter.remaining(NOW + dt.timedelta(seconds=1)) == 0, name
        warnings = [r for r in caplog.records if "rate ledger" in r.getMessage()]
        assert len(warnings) == 1, (name, len(warnings))


# ------------------------------------------------------------------ NR2-2
def test_a_second_writer_that_never_stops_filled_the_ledger(tmp_path: Path):
    """Another writer's entries were remembered forever: 23,040 keys after
    eight hours of a writer sending 48 a minute, whatever their age. Entries
    are pruned by age, whoever wrote them."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    limiter = _RollingRequestLimiter(48, path)
    peak = 0
    for minute in range(8 * 60):
        at = NOW + dt.timedelta(minutes=minute)
        stamps = [[at.timestamp() + i * 0.01, "the-other-writer"]
                  for i in range(48)]
        path.write_text(json.dumps(stamps))
        limiter.remaining(at + dt.timedelta(seconds=1))
        peak = max(peak, len(limiter._foreign))

    assert peak <= 10 * 48, f"{peak} foreign keys held in memory"


def test_a_future_stamped_writer_that_never_stops_filled_the_ledger(tmp_path: Path):
    """The same growth through the other door: a writer whose clock is a day
    ahead stamps entries that are never old. They must not accumulate either
    (they do not count, and they are bounded)."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    limiter = _RollingRequestLimiter(48, path)
    peak = 0
    for minute in range(8 * 60):
        at = NOW + dt.timedelta(minutes=minute)
        ahead = (at + dt.timedelta(hours=20)).timestamp()
        path.write_text(json.dumps(
            [[ahead + i * 0.01, "clock-ahead"] for i in range(48)]))
        limiter.remaining(at)
        peak = max(peak, len(limiter._foreign))

    assert peak <= 10 * 48, f"{peak} future-stamped keys held in memory"
    assert limiter.remaining(NOW + dt.timedelta(minutes=8 * 60)) == 48


def test_a_pruned_foreign_entry_forgot_a_send_still_inside_the_window(tmp_path: Path):
    """Pruning must not trade the cap for memory: a foreign send 59 s old is
    inside the vendor's window and stays counted."""
    path = tmp_path / "rate" / "option_snapshot.json"
    other = _RollingRequestLimiter(48, path)
    me = _RollingRequestLimiter(48, path)
    _burst(other, NOW)
    for second in (1, 30, 59):
        assert me.remaining(NOW + dt.timedelta(seconds=second)) == 0
    assert me.remaining(NOW + dt.timedelta(seconds=61)) == 48


# ------------------------------------------------------------------ NR2-3
def test_a_newer_clock_writer_pruned_this_processes_entries(tmp_path: Path):
    """Process A (clock T) sends 5 at T. Process B's clock reads T + 100 s and
    it writes the file, pruning by ITS window: A's sends, 100 s old to B, left
    the file although A's clock (and the vendor) still count them. A third
    process reading the file then saw an empty window. A prune keeps every
    entry that may still be inside the window of a clock within the skew the
    limiter tolerates."""
    path = tmp_path / "rate" / "option_snapshot.json"
    a = _RollingRequestLimiter(48, path)
    b = _RollingRequestLimiter(48, path)
    third = _RollingRequestLimiter(48, path)
    for _ in range(5):
        a.record(NOW)

    b.record(NOW + dt.timedelta(seconds=100))

    on_disk = json.loads(path.read_text())
    assert sum(1 for _stamp, writer in on_disk if writer == a._writer) == 5, (
        "A's sends were pruned out of the file by a writer with a newer clock")
    assert third.remaining(NOW + dt.timedelta(seconds=1)) == 48 - 6


def test_the_file_prune_dropped_this_processes_live_sends_for_a_foreign_flood(
    tmp_path: Path,
):
    """The count cap on the file (the newest ten caps' worth) must never push
    out this process's own live sends in favour of someone else's entries."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    limiter = _RollingRequestLimiter(4, path)  # file holds at most 40 entries
    flood_at = (NOW + dt.timedelta(seconds=100)).timestamp()
    path.write_text(json.dumps(
        [[flood_at + i * 0.001, "flood"] for i in range(200)]))

    limiter.record(NOW)

    on_disk = json.loads(path.read_text())
    mine = [e for e in on_disk if e[1] == limiter._writer]
    assert len(mine) == 1, "this process's own send was pruned from the file"
    assert len(on_disk) <= 40


def test_a_readable_ledger_gave_different_counts_after_the_hardening(tmp_path: Path):
    """The cap, the file format and every count with a readable file are
    unchanged: a mixed file of bare stamps, tagged stamps and junk counts
    exactly what it counted before."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    t = NOW.timestamp()
    path.write_text(json.dumps([
        t - 10, [t - 20, "w1"], [t - 30, "w1"], [t - 90, "w2"], "junk",
        [1e400, "w3"], None, [t + 3600, "w4"],
    ]))
    limiter = _RollingRequestLimiter(48, path)

    assert limiter.remaining(NOW) == 48 - 3
    limiter.record(NOW)
    assert limiter.remaining(NOW) == 48 - 4
    on_disk = json.loads(path.read_text())
    assert all(isinstance(e, list) and len(e) == 2 for e in on_disk)
    assert sorted(on_disk) == on_disk


# ------------------------------------------------------------------ NR2-4
def test_the_production_cap_test_file_still_said_a_429_costs_120_seconds():
    """NR2-4. The sibling test file's own docstring kept the 120 s cooldown
    that design D4 promised and the code never had; the reader's breaker opens
    for ``BREAKER_COOLDOWN_S``."""
    from tbot.data import webull_quotes
    from tests import test_webull_chain_production_cap as sibling

    doc = sibling.__doc__ or ""
    assert "120 s cooldown" not in doc
    assert f"{int(webull_quotes.BREAKER_COOLDOWN_S)} s" in doc
