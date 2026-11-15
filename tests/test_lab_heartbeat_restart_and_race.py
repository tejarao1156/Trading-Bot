"""The heartbeat across a restart, and under the dashboard's reader thread.

Two defects in `shadow_learning/research/lab_heartbeat`, both reporting-only (no order reads a
beat row), both measured:

* A graceful stop flushes the open bucket on the key ``{book}|beat|{bucket}``.
  A process restarted inside the same five minutes wrote its row for that
  bucket on the same key, the journal refused it, and every post-restart cycle
  -- including a ``traded`` and an ``error`` -- vanished from the diagnosis. On
  the live journal five opens had no matching beat (67 open rows, heartbeat
  said 62).
* ``/api/lab`` is a sync endpoint, so it runs in a uvicorn worker thread while
  the trading loop's thread records beats. ``pending()`` iterated the open
  buckets' counters while ``record()`` added keys: 98
  ``RuntimeError('dictionary changed size during iteration')`` in two seconds
  in a probe, and a 500 or a false "no heartbeat recorded yet" on the panel.
"""
import datetime as dt
import sys
import threading
import time

from tbot.shadow_learning.research.lab_heartbeat import BookBeat, Heartbeat, summarise
from tbot.shadow_learning.research.lab_journal import LabJournal

T0 = dt.datetime(2026, 9, 8, 14, 30, 5, tzinfo=dt.UTC)       # 10:30:05 ET


def _beat(outcome: str, why: str = "", *, opened: int = 0) -> BookBeat:
    b = BookBeat(book_id="A_short", bar=0.6)
    b.record(outcome, why)
    b.opened = opened
    return b


def _write(journal: LabJournal, rows: list[dict]) -> list[bool]:
    return [journal.append(r) for r in rows]


def _first_process(path) -> None:
    """Three quiet cycles, then an orderly stop that flushes the open bucket."""
    journal, hb = LabJournal(path=path), Heartbeat()
    for i in range(3):
        _write(journal, hb.record(_beat("no_signal"), T0 + dt.timedelta(seconds=20 * i)))
    assert _write(journal, hb.flush()) == [True]


def test_a_restart_inside_a_flushed_bucket_loses_every_post_restart_cycle(tmp_path):
    """The restarted process's row for the same five minutes was refused on its key.

    Measured before the fix: summarise read 3 cycles, ``{'no_signal': 3}`` and
    0 opened -- the traded cycle and the error were gone, and the module's
    "losing no count" claim was false.
    """
    path = tmp_path / "lab.jsonl"
    _first_process(path)

    journal, hb = LabJournal(path=path), Heartbeat()
    _write(journal, hb.record(_beat("traded", opened=1), T0 + dt.timedelta(seconds=90)))
    _write(journal, hb.record(_beat("error", "ValueError: x"), T0 + dt.timedelta(seconds=110)))
    written = _write(journal, hb.flush())
    assert written == [True], (
        f"the post-restart row for an already-flushed bucket was refused ({written}); "
        f"its cycles are lost from the heartbeat")

    s = summarise(LabJournal(path=path).rows)
    assert s["cycles"] == 5, f"{s['cycles']} cycles recorded for 5 run"
    assert s["opened"] == 1, "the traded cycle after the restart vanished"
    assert s["outcomes"] == {"no_signal": 3, "traded": 1, "error": 1}


def test_the_cycle_count_goes_backwards_when_a_post_restart_bucket_closes(tmp_path):
    """Pending counted the restarted cycles, then closing the bucket dropped them."""
    path = tmp_path / "lab.jsonl"
    _first_process(path)

    journal, hb = LabJournal(path=path), Heartbeat()
    _write(journal, hb.record(_beat("no_signal"), T0 + dt.timedelta(seconds=90)))
    _write(journal, hb.record(_beat("no_signal"), T0 + dt.timedelta(seconds=110)))
    while_open = summarise([*journal.rows, *hb.pending()])["cycles"]
    _write(journal, hb.flush())
    after_close = summarise(journal.rows)["cycles"]
    assert while_open == 5
    assert after_close == while_open, (
        f"cycles read {while_open} while the bucket was open and {after_close} "
        f"once it closed")


def test_a_partial_bucket_row_states_where_its_coverage_began(tmp_path):
    """A crash loses the pre-restart bucket; the survivor must say it is partial.

    Without the first cycle on the row, a bucket that covered its last minute
    reads exactly like one that covered all five.
    """
    hb = Heartbeat()
    late = T0 + dt.timedelta(seconds=200)
    hb.record(_beat("no_signal"), late)
    (row,) = hb.flush()
    assert row.get("first") == late.isoformat(), \
        "the row does not state when its coverage began"
    assert row["ts"] == late.isoformat()


def test_an_exact_rerun_of_a_written_segment_is_still_refused_on_its_key(tmp_path):
    """The other direction: idempotency must survive the fix.

    A deterministic re-run of the same instants (a retry, or a session replayed
    into the same journal) is the same record, and must not be counted twice.
    """
    path = tmp_path / "lab.jsonl"
    _first_process(path)
    journal, hb = LabJournal(path=path), Heartbeat()
    for i in range(3):
        _write(journal, hb.record(_beat("no_signal"), T0 + dt.timedelta(seconds=20 * i)))
    assert _write(journal, hb.flush()) == [False]
    assert summarise(LabJournal(path=path).rows)["cycles"] == 3


def test_reading_pending_while_the_loop_records_raises_dictionary_changed_size():
    """`/api/lab` read the open buckets while the loop thread was adding to them.

    ``below_bar`` reasons embed the score, so a new ``why`` key lands almost
    every cycle; a new book lands a new ``_open`` key. The probe raised 98
    times in two seconds. The switch interval is shortened only to make the
    interleaving likely inside a bounded test, not to create it.
    """
    hb = Heartbeat()
    errors: list[BaseException] = []
    stop = threading.Event()

    def loop() -> None:
        i = 0
        while not stop.is_set():
            beat = BookBeat(book_id=f"B{i % 40}", bar=0.6)
            beat.record("below_bar", f"best 0.{i:06d} against 0.60")
            try:
                hb.record(beat, T0 + dt.timedelta(microseconds=i))
            except BaseException as exc:      # the test counts it
                errors.append(exc)
            i += 1

    def reader() -> None:
        while not stop.is_set():
            try:
                hb.pending()
                summarise(hb.pending())
            except BaseException as exc:      # the test counts it
                errors.append(exc)

    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        threads = [threading.Thread(target=loop), threading.Thread(target=reader)]
        for t in threads:
            t.start()
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and not errors:
            time.sleep(0.01)
        stop.set()
        for t in threads:
            t.join(5)
    finally:
        sys.setswitchinterval(old)
    assert not errors, f"{len(errors)} errors reading the heartbeat: {errors[0]!r}"


def test_the_lock_does_not_change_what_a_single_thread_records():
    """Requirement zero: the guard must not alter the counts it protects."""
    hb = Heartbeat()
    rows = []
    for i in range(4):
        rows += hb.record(_beat("no_signal"), T0 + dt.timedelta(seconds=60 * i))
    rows += hb.record(_beat("traded", opened=1), T0 + dt.timedelta(seconds=300))
    assert summarise(hb.pending())["cycles"] == 1
    rows += hb.flush()
    s = summarise(rows)
    assert s["cycles"] == 5 and s["opened"] == 1
    assert hb.pending() == [] and hb.flush() == []
