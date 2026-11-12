"""The strategy space's fire log: each test is named after the mistake it catches.

``StrategySpaceLog`` is one small JSON file that gates an order: the day's fire cap and "was this exact
signal already bought". An in-memory counter is reset by exactly the event it exists to survive (a
restart), and a counter that reads damage as "nothing happened yet" reopens the cap. These tests read
the log the way the application does: a fresh object on the same path.
"""

from __future__ import annotations

import datetime as dt
import json
import threading

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.strategy_space import log as ssl
from tbot.shadow_learning.strategy_space.types import Fire

DAY = dt.date(2026, 11, 3)
NEXT_DAY = dt.date(2026, 11, 4)
OCC = "TSLA261120C00450000"
T1 = dt.datetime(2026, 11, 3, 10, 5, tzinfo=ET)
T2 = T1 + dt.timedelta(minutes=40)
AN_UNREACHABLE_CAP = 10_000
"""Far larger than any realistic fires-per-day cap: "unreadable" must beat every cap."""


def key(n: int = 1, sid: str = "S-RSI30M5", side: str = "call") -> str:
    return f"{sid}|{side}|2026-11-03T10:{n:02d}:00-05:00"


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "strategy_space" / "fires.json"


def note(log, n=1, *, at=T1, occ=OCC, sid="S-RSI30M5", side="call"):
    log.note_fill(signal_key=key(n, sid, side), occ=occ, filled_at=at, strategy_id=sid, side=side)


# ------------------------------------------------------------------------------------ restart
def test_the_fires_count_did_not_survive_a_restart(path):
    first = ssl.StrategySpaceLog(path)
    assert first.fires_on(DAY) == 0 and first.readable is True
    note(first, 1)
    note(first, 2, at=T2, sid="S-EMA921M1", side="put")
    assert first.fires_on(DAY) == 2

    reborn = ssl.StrategySpaceLog(path)                       # the restart
    assert reborn.readable is True
    assert reborn.fires_on(DAY) == 2, "the fires count was lost across the restart"
    assert reborn.has_taken(key(1)) is True, "the signal already bought was forgotten"
    assert reborn.has_taken(key(2, "S-EMA921M1", "put")) is True
    assert reborn.has_taken(key(3)) is False
    assert reborn.has_taken(key(1, side="put")) is False, "the other side of a signal is another signal"


def test_the_same_fill_noted_twice_counted_twice(path):
    log = ssl.StrategySpaceLog(path)
    note(log, 1)
    note(log, 1)
    assert log.fires_on(DAY) == 1
    # Again after a restart, as the ledger replays the same fill into the hook.
    again = ssl.StrategySpaceLog(path)
    note(again, 1)
    assert again.fires_on(DAY) == 1
    assert ssl.StrategySpaceLog(path).fires_on(DAY) == 1


def test_a_second_partial_fill_of_one_signal_counted_as_a_second_fire(path):
    log = ssl.StrategySpaceLog(path)
    note(log, 1, at=T1)
    note(log, 1, at=T1 + dt.timedelta(seconds=20))            # the rest of the same order
    assert log.fires_on(DAY) == 1, "one signal bought in two pieces is one fire"
    assert log.has_taken(key(1)) is True


def test_a_fill_after_the_close_counted_on_the_utc_date(path):
    log = ssl.StrategySpaceLog(path)
    late = dt.datetime(2026, 11, 3, 21, 34, tzinfo=ET)         # 02:34 UTC on the 4th
    note(log, 1, at=late)
    assert log.fires_on(DAY) == 1
    assert log.fires_on(NEXT_DAY) == 0
    utc_spelling = dt.datetime(2026, 11, 4, 2, 34, tzinfo=dt.UTC)
    note(log, 2, at=utc_spelling)
    assert log.fires_on(DAY) == 2 and log.fires_on(NEXT_DAY) == 0
    assert ssl.StrategySpaceLog(path).fires_on(DAY) == 2


def test_an_instant_was_counted_as_a_day_that_matched_nothing(path):
    log = ssl.StrategySpaceLog(path)
    note(log, 1, at=dt.datetime(2026, 11, 3, 21, 34, tzinfo=ET))
    assert log.fires_on(dt.datetime(2026, 11, 3, 21, 40, tzinfo=ET)) == 1, "a datetime read as no fires"
    assert log.fires_on(dt.datetime(2026, 11, 4, 2, 40, tzinfo=dt.UTC)) == 1      # the same Eastern day
    assert log.fires_on(dt.datetime(2026, 11, 4, 9, 40, tzinfo=ET)) == 0
    with pytest.raises(ValueError):
        log.fires_on(dt.datetime(2026, 11, 3, 21, 40))


def test_the_cap_was_judged_on_another_days_fills(path):
    log = ssl.StrategySpaceLog(path)
    note(log, 1, at=T1)
    note(log, 2, at=T1 + dt.timedelta(days=1))
    assert log.fires_on(DAY) == 1 and log.fires_on(NEXT_DAY) == 1
    assert log.fires_on(dt.date(2026, 11, 5)) == 0


# ----------------------------------------------------------------------------------- damage
@pytest.mark.parametrize("text", [
    "{this is not json",
    "",
    "[]",
    '{"schema": 2, "fills": {}}',
    '{"schema": 1}',
    '{"schema": 1, "fills": []}',
    '{"schema": 1, "fills": {"k": 5}}',
    '{"schema": 1, "fills": {"k": {"market_date": "yesterday", "filled_at": "2026-11-03T15:05:00+00:00"}}}',
    '{"schema": 1, "fills": {"k": {"market_date": "2026-11-03", "filled_at": "2026-11-03T15:05:00"}}}',
])
def test_a_corrupt_fires_file_reopened_the_cap(path, text):
    path.parent.mkdir(parents=True)
    path.write_text(text)
    log = ssl.StrategySpaceLog(path)
    assert log.readable is False
    assert log.unreadable_reason, "the reason was not stored"
    assert log.fires_on(DAY) >= AN_UNREACHABLE_CAP, "a damaged file counted as no fires today"
    assert log.fires_on(NEXT_DAY) >= AN_UNREACHABLE_CAP
    assert log.has_taken(key(1)) is True, "a damaged file said a signal had not been taken"
    # A later fill must not heal the damage by overwriting the evidence, and the cap stays shut.
    note(log, 1)
    assert path.read_text() == text, "the damaged file was overwritten"
    assert log.fires_on(DAY) >= AN_UNREACHABLE_CAP and log.has_taken(key(9)) is True
    # And the next process reads the same damage and refuses the same way.
    reborn = ssl.StrategySpaceLog(path)
    assert reborn.readable is False and reborn.fires_on(DAY) >= AN_UNREACHABLE_CAP


def test_a_binary_fires_file_reopened_the_cap(path):
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\x00\x01")
    log = ssl.StrategySpaceLog(path)
    assert log.readable is False and log.fires_on(DAY) >= AN_UNREACHABLE_CAP
    assert log.has_taken(key(1)) is True


def test_a_directory_in_place_of_the_fires_file_reopened_the_cap(tmp_path):
    log = ssl.StrategySpaceLog(tmp_path)                      # a directory, not a file
    assert log.readable is False and log.fires_on(DAY) >= AN_UNREACHABLE_CAP


def test_a_missing_fires_file_blocked_the_first_day(path):
    log = ssl.StrategySpaceLog(path)
    assert log.readable is True and log.unreadable_reason is None
    assert log.fires_on(DAY) == 0 and log.has_taken(key(1)) is False


def test_a_log_with_no_path_counted_nothing_across_calls():
    log = ssl.StrategySpaceLog(None)
    assert log.fires_on(DAY) == 0
    note(log, 1)
    assert log.fires_on(DAY) == 1 and log.has_taken(key(1)) is True


# ------------------------------------------------------------------------------------ writes
def test_a_fill_was_written_through_a_torn_file(path, monkeypatch):
    """The file is replaced by a rename and never written in place.

    The first half is what a good write leaves. The second half makes the process die between the
    temporary file and the rename (``os.replace`` fails): the last good file must still be there,
    byte for byte, because a torn ``fires.json`` is read as damage and shuts every strategy-space
    order until a person repairs it (``test_a_corrupt_fires_file_reopened_the_cap``). A write done in
    place passes the first half and fails the second.
    """
    log = ssl.StrategySpaceLog(path)
    note(log, 1)
    doc = json.loads(path.read_text())
    assert doc["schema"] == 1 and list(doc["fills"]) == [key(1)]
    row = doc["fills"][key(1)]
    assert row["occ"] == OCC and row["market_date"] == "2026-11-03"
    assert row["strategy_id"] == "S-RSI30M5" and row["side"] == "call"
    assert dt.datetime.fromisoformat(row["filled_at"]) == T1
    assert [p.name for p in path.parent.iterdir()] == ["fires.json"], "a temporary file was left behind"
    good = path.read_text()

    def the_process_dies_before_the_rename(*args, **kwargs):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(ssl.os, "replace", the_process_dies_before_the_rename)
    note(log, 2)                                                # an OSError is caught, not raised
    monkeypatch.undo()
    assert path.read_text() == good, "the fires file was changed in place, not by a rename"
    assert log.write_failed is True
    assert [p.name for p in path.parent.iterdir()] == ["fires.json"], "a temporary file was left behind"
    assert ssl.StrategySpaceLog(path).fires_on(DAY) == 1, "the next process could not read the last good file"
    # The disk is back: the next write persists the fill the failed write missed, and says it worked.
    note(log, 3)
    assert log.write_failed is False
    assert ssl.StrategySpaceLog(path).fires_on(DAY) == 3


def test_a_write_that_died_half_way_tore_the_fires_file(path, monkeypatch):
    """The other way to tear a file: the disk fills while the text is being written."""
    log = ssl.StrategySpaceLog(path)
    note(log, 1)
    good = path.read_text()

    def the_disk_fills_half_way(obj, fh, **kwargs):
        text = json.dumps(obj, **kwargs)
        fh.write(text[: len(text) // 2])
        fh.flush()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(ssl.json, "dump", the_disk_fills_half_way)
    note(log, 2)
    monkeypatch.undo()
    assert path.read_text() == good, "half a record reached the real fires file"
    assert [p.name for p in path.parent.iterdir()] == ["fires.json"], "a temporary file was left behind"
    reborn = ssl.StrategySpaceLog(path)
    assert reborn.readable is True and reborn.fires_on(DAY) == 1


def test_a_naive_fill_time_was_guessed_at(path):
    log = ssl.StrategySpaceLog(path)
    with pytest.raises(ValueError, match="fill time must be timezone-aware"):
        log.note_fill(signal_key=key(1), occ=OCC, filled_at=dt.datetime(2026, 11, 3, 10, 5),
                      strategy_id="S-RSI30M5", side="call")
    assert log.fires_on(DAY) == 0 and not path.exists()
    with pytest.raises(ValueError, match="signal key is required"):
        log.note_fill(signal_key="", occ=OCC, filled_at=T1, strategy_id="S-RSI30M5", side="call")


def test_an_unwritable_directory_raised_into_the_fill_hook(tmp_path):
    blocker = tmp_path / "strategy_space"
    blocker.write_text("a file where the directory should be")
    log = ssl.StrategySpaceLog(blocker / "fires.json")
    note(log, 1)                                                # must not raise
    assert log.fires_on(DAY) == 1, "a fill the disk refused was forgotten by this process too"
    assert log.has_taken(key(1)) is True
    assert log.write_failed is True


def test_two_threads_noting_fills_lost_one(path):
    """A smoke test and no more: the review ran a lock-free copy of the log through 12 runs of 4,320
    fills at the default thread switch interval and it lost none. The tests below are the guards."""
    log = ssl.StrategySpaceLog(path)

    def worker(start):
        for i in range(start, start + 10):
            note(log, i, sid=f"S-{start}")

    threads = [threading.Thread(target=worker, args=(s,)) for s in (1, 11, 21, 31)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert log.fires_on(DAY) == 40
    assert ssl.StrategySpaceLog(path).fires_on(DAY) == 40


class WatchedLock:
    """A lock that says whether it is held at this instant."""

    def __init__(self):
        self._inner = threading.Lock()
        self.held = False

    def __enter__(self):
        self._inner.acquire()
        self.held = True
        return self

    def __exit__(self, *exc):
        self.held = False
        self._inner.release()
        return False


class WatchedFills(dict):
    """The log's fill table, counting each touch made while the lock was NOT held."""

    def __init__(self, lock, rows):
        super().__init__(rows)
        self.lock = lock
        self.unlocked_touches = []

    def _touch(self, what):
        if not self.lock.held:
            self.unlocked_touches.append(what)

    def values(self):
        self._touch("values")
        return super().values()

    def __contains__(self, k):
        self._touch("contains")
        return super().__contains__(k)

    def __setitem__(self, k, v):
        self._touch("setitem")
        super().__setitem__(k, v)


def test_a_fill_was_noted_and_saved_without_the_lock_held(path):
    """The read-modify-write and the save run under the lock, and so do the readers.

    Without the lock, thread A's snapshot can be written AFTER thread B's newer one (the older
    ``os.replace`` lands last): a fill is lost on disk, and after a restart ``has_taken`` says a bought
    signal was never bought. The review could not make that race show at the default switch interval
    (12 runs of 4,320 fills lost nothing; one run in 12 lost a fill at a switch interval of a
    microsecond), so this test looks at the lock itself instead of waiting for the race.
    """
    log = ssl.StrategySpaceLog(path)
    lock = WatchedLock()
    log._lock = lock
    log._fills = WatchedFills(lock, log._fills)
    saved_while_held = []
    real_save = log._save

    def save():
        saved_while_held.append(lock.held)
        real_save()

    log._save = save
    note(log, 1)
    note(log, 1)                                    # a replayed fill takes the lock and writes nothing
    note(log, 2)
    assert log.fires_on(DAY) == 2 and log.has_taken(key(1)) is True and log.has_taken(key(9)) is False
    assert saved_while_held == [True, True], "a fill was saved with the lock not held"
    assert log._fills.unlocked_touches == [], f"the fill table was touched without the lock: " \
                                              f"{log._fills.unlocked_touches}"


def test_a_fill_was_noted_while_another_thread_held_the_log(path):
    """Behaviour, not bookkeeping: while one thread is inside the log, a writer waits for it."""
    log = ssl.StrategySpaceLog(path)
    finished = threading.Event()

    def writer():
        note(log, 1)
        finished.set()

    with log._lock:                       # another thread is in the middle of a read-modify-write
        thread = threading.Thread(target=writer)
        thread.start()
        assert not finished.wait(0.3), "note_fill wrote while the lock was held by someone else"
    thread.join(5)
    assert finished.is_set() and log.fires_on(DAY) == 1
    assert ssl.StrategySpaceLog(path).has_taken(key(1)) is True


@pytest.mark.parametrize("reader", ["fires_on", "has_taken"])
def test_a_reader_ran_while_another_thread_held_the_log(path, reader):
    """The readers wait too: a count taken while a writer is half way through is not a count. Each
    reader gets its own thread, because a thread that called both would wait on whichever one locks."""
    log = ssl.StrategySpaceLog(path)
    note(log, 1)
    answered = threading.Event()
    answers = []

    def read():
        answers.append(log.fires_on(DAY) if reader == "fires_on" else log.has_taken(key(1)))
        answered.set()

    with log._lock:
        thread = threading.Thread(target=read)
        thread.start()
        assert not answered.wait(0.3), f"{reader} answered while the lock was held by someone else"
    thread.join(5)
    assert answered.is_set() and answers == [1 if reader == "fires_on" else True]


# --------------------------------------------------------------------------------- signal key
def test_the_signal_key_was_not_the_one_the_contract_names():
    """Section 13 fixes the key as ``<strategy>|<side>|<bar end isoformat>``. Every bar the signal library
    stamps is Eastern, so for it that IS ``bar_end.isoformat()``, byte for byte."""
    f = Fire(strategy_id="S-RSI30M5", side="call", bar_end=dt.datetime(2026, 11, 3, 10, 5, tzinfo=ET))
    assert ssl.signal_key(f) == "S-RSI30M5|call|2026-11-03T10:05:00-05:00"
    assert ssl.signal_key(f) == f"S-RSI30M5|call|{f.bar_end.isoformat()}"
    g = Fire(strategy_id="S-EMA921M1", side="put", bar_end=dt.datetime(2026, 11, 3, 15, 6, tzinfo=dt.UTC),
             strength=2.0, note="x")
    assert ssl.signal_key(g) == "S-EMA921M1|put|2026-11-03T10:06:00-05:00"
    # Strength and note are not part of the identity of a signal.
    assert ssl.signal_key(Fire("S-RSI30M5", "call", f.bar_end, strength=9.0, note="other")) == \
        ssl.signal_key(f)


def test_the_same_bar_in_another_zone_was_another_signal(path):
    """One instant has many spellings and a key is a string. The shadow book spells its key in UTC for
    exactly this reason; the fire log must not let ``has_taken`` miss a signal that was bought because a
    caller handed it the same bar in another zone, or the signal is bought twice."""
    in_eastern = Fire("S-RSI30M5", "call", dt.datetime(2026, 11, 3, 10, 5, tzinfo=ET))
    in_utc = Fire("S-RSI30M5", "call", in_eastern.bar_end.astimezone(dt.UTC))
    in_gmt_minus_5 = Fire("S-RSI30M5", "call",
                          in_eastern.bar_end.astimezone(dt.timezone(dt.timedelta(hours=-5))))
    assert in_eastern.bar_end == in_utc.bar_end == in_gmt_minus_5.bar_end
    assert ssl.signal_key(in_eastern) == ssl.signal_key(in_utc) == ssl.signal_key(in_gmt_minus_5)
    log = ssl.StrategySpaceLog(path)
    log.note_fill(signal_key=ssl.signal_key(in_eastern), occ=OCC, filled_at=T1,
                  strategy_id="S-RSI30M5", side="call")
    assert log.has_taken(ssl.signal_key(in_utc)) is True, "the same bar in UTC was a signal not yet bought"
    assert ssl.StrategySpaceLog(path).has_taken(ssl.signal_key(in_gmt_minus_5)) is True
    # In summer the Eastern offset is -04:00, and the key says so; a different bar is a different key.
    summer = Fire("S-X", "call", dt.datetime(2026, 7, 6, 14, 30, tzinfo=dt.UTC))
    assert ssl.signal_key(summer) == "S-X|call|2026-07-06T10:30:00-04:00"
    assert ssl.signal_key(Fire("S-RSI30M5", "call", in_eastern.bar_end + dt.timedelta(minutes=5))) \
        != ssl.signal_key(in_eastern)


def test_a_naive_bar_end_made_a_signal_key():
    with pytest.raises(ValueError):
        ssl.signal_key(Fire("S-RSI30M5", "call", dt.datetime(2026, 11, 3, 10, 5)))
