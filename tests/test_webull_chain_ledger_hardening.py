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


def _chain_fetch_with_ledger(tmp_path: Path, ledger_bytes: bytes, *,
                             fetch_at: tuple[float, ...] = (0.0,)):
    """Whole chain fetches against a builder whose snapshot ledger is the given bytes, one
    at each timeline second in ``fetch_at``. Returns the reader so the requests it
    received can be counted (``snapshot_at`` is the timeline second of each)."""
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
    for second in fetch_at:
        timeline.t = max(timeline.t, second)
        builder.fetch(timeline.wall())
    return reader


# ------------------------------------------------------------------ NR2-1
def test_a_ledger_file_that_was_not_utf8_stopped_every_chain_fetch(tmp_path: Path):
    """``read_text`` raised ``UnicodeDecodeError`` (a ``ValueError``, not an
    ``OSError``) out of ``remaining``; the fetch's catch-all turned it into
    'fetch failed unexpectedly', zero requests, no option book, on every cycle
    until someone fixed the file. An unreadable ledger stops nothing for good.

    Changed by DATA-HOUSEKEEPING (WO-E-NR2-FOLLOW C2), by design: a process that
    has never read the ledger cannot see what another writer sent, so it sits out
    ONE 60 s window (the first fetch asks for nothing) and then counts its own
    sends from memory, as before. The defect this test is named after is still the
    one it guards: the SECOND fetch, 61 s later, is not stopped."""
    reader = _chain_fetch_with_ledger(tmp_path, b"\xff\xfe\x00\x80 not utf-8 \xc3\x28",
                                      fetch_at=(0.0, 61.0))

    assert [t for t in reader.snapshot_at if t < 60.0] == [], (
        "the first minute was not spent blind")
    assert len([t for t in reader.snapshot_at if t >= 61.0]) == SNAPSHOT_REQUESTS_PER_60S


def test_a_deeply_nested_ledger_file_stopped_every_chain_fetch(tmp_path: Path):
    """``json.loads`` of an array nested 200,000 deep raises ``RecursionError``
    (not a ``ValueError``): the same refusal on every cycle.

    Two layers stop it on purpose (the ``RecursionError`` clause beside
    ``json.loads`` and the catch-all around the whole merge), so reverting
    either ONE alone leaves this passing; it fails when both are reverted.
    The non-UTF-8 test above is what guards the catch-all by itself.

    Changed by DATA-HOUSEKEEPING (WO-E-NR2-FOLLOW C2), by design: the first fetch
    over an unreadable ledger waits out one blind window; the one 61 s later asks."""
    reader = _chain_fetch_with_ledger(tmp_path, b"[" * 200_000 + b"]" * 200_000,
                                      fetch_at=(0.0, 61.0))

    assert [t for t in reader.snapshot_at if t < 60.0] == []
    assert len([t for t in reader.snapshot_at if t >= 61.0]) == SNAPSHOT_REQUESTS_PER_60S


def test_an_unreadable_ledger_raised_out_of_remaining_or_warned_every_cycle(
    tmp_path: Path, caplog,
):
    """The limiter itself: ``remaining`` never raises on an unreadable file,
    keeps counting this process's own sends, and says so once, not per call.

    Changed by DATA-HOUSEKEEPING (WO-E-NR2-FOLLOW C2), by design: for a limiter that
    has never read the ledger, 'keeps counting' begins after ONE blind 60 s window, in
    which ``remaining`` answers 0. Still one warning for all of it."""
    for name, content in (("utf8", b"\xff\xfe\xfa"), ("deep", b"[" * 200_000)):
        path = tmp_path / name / "option_snapshot.json"
        path.parent.mkdir()
        path.write_bytes(content)
        limiter = _RollingRequestLimiter(48, path)
        with caplog.at_level(logging.WARNING, logger=webull_chain.log.name):
            caplog.clear()
            assert _burst(limiter, NOW) == [], name         # the blind window
            for step in range(5):
                assert limiter.remaining(NOW + dt.timedelta(seconds=step)) == 0, name
            later = NOW + dt.timedelta(seconds=61)
            sent = _burst(limiter, later)
        assert len(sent) == 48, name
        assert limiter.remaining(later + dt.timedelta(seconds=1)) == 0, name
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
    inside the vendor's window and stays counted.

    This guards the NEW age prune (``_prune_foreign``) against the defect it
    could introduce -- forgetting too soon -- so it passes on the code before
    NR2 (which never pruned); its proof is the mutation, not a failure on the
    old code: shorten the prune's retention below the 60 s window and the
    count at 59 s reads 48 instead of 0."""
    path = tmp_path / "rate" / "option_snapshot.json"
    other = _RollingRequestLimiter(48, path)
    me = _RollingRequestLimiter(48, path)
    _burst(other, NOW)
    for second in (1, 30, 59):
        assert me.remaining(NOW + dt.timedelta(seconds=second)) == 0, second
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


def test_keeping_entries_for_the_skew_allowance_leaked_into_the_count(tmp_path: Path):
    """Entries are now RETAINED for 60 s + the skew allowance, but the COUNT
    still uses the vendor's 60 s window. A mixed file of bare stamps, tagged
    stamps and junk counts exactly three: the entries 10, 20 and 30 s old. The
    one 90 s old (kept, not counted), the junk, the infinite stamp and the one
    an hour ahead (never counted) are not in it. Counting with the retention
    window instead would read 48 - 4."""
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


def test_a_send_stamped_ahead_of_the_cycle_made_the_limiter_forget_an_older_one(
    tmp_path: Path,
):
    """The one intended change to a count on a readable file. A request
    dispatched late in a cycle is stamped ahead of the cycle's ``now``; the
    limiter then pruned its own memory by THAT stamp, so a send 59 s old at the
    cycle's own clock vanished and the next ``remaining`` asked at the cycle's
    ``now`` under-counted. Own sends are now retained for the window plus the
    skew allowance, so the count is never lower than the sends the vendor can
    still see."""
    path = tmp_path / "rate" / "option_snapshot.json"
    limiter = _RollingRequestLimiter(48, path)
    for _ in range(40):
        limiter.record(NOW)
    limiter.record(NOW + dt.timedelta(seconds=66))  # dispatched late, stamped ahead

    asked_at = NOW + dt.timedelta(seconds=59)       # that cycle's own `now`
    assert limiter.remaining(asked_at) == 48 - 41


def test_a_newer_stamp_pruned_this_processes_own_sends_out_of_the_file(tmp_path: Path):
    """The 180 s retention of a process's OWN sends. This process records five
    sends, then one more stamped 100 s later (its own clock moving on); a
    second process whose clock reads only 1 s after the first sends still
    counts all six. With own sends kept only for 60 s, the first five were
    pruned from memory, then from the file, at the second stamp."""
    path = tmp_path / "rate" / "option_snapshot.json"
    me = _RollingRequestLimiter(48, path)
    slower = _RollingRequestLimiter(48, path)
    for _ in range(5):
        me.record(NOW)
    me.record(NOW + dt.timedelta(seconds=100))

    on_disk = json.loads(path.read_text())
    assert sum(1 for _stamp, writer in on_disk if writer == me._writer) == 6
    assert slower.remaining(NOW + dt.timedelta(seconds=1)) == 48 - 6


# ------------------------------------------------------------------ NR2-4
def test_a_429_cost_a_120_second_cooldown_the_tests_described_and_the_code_never_had():
    """NR2-4. The sibling test file's docstring promised 'a 429 costs a 120 s
    cooldown'; the reader's breaker really stays open 900 s. This pins the
    behaviour the corrected docstring now describes (the docstring itself is not
    asserted -- rewording it must not break the build): one HTTP 429 on the
    snapshot endpoint opens the breaker at once and it stays open past 120 s,
    until 900 s have passed."""
    from tbot.data.webull_quotes import WebullQuotes

    class _TooMany(Exception):
        http_status = 429

    class _Api:
        def get_option_snapshot(self, symbols, category):
            raise _TooMany("too many requests")

    clock = {"now": 1000.0}
    reader = WebullQuotes(app_key="k", app_secret="s")
    reader._api = _Api()
    reader._clock = lambda: clock["now"]

    assert reader.snapshot(["TSLA260101C00300000"]) == {}
    assert reader._breaker_open() is True
    for elapsed, expected in ((121.0, True), (899.0, True), (901.0, False)):
        clock["now"] = 1000.0 + elapsed
        assert reader._breaker_open() is expected, elapsed
