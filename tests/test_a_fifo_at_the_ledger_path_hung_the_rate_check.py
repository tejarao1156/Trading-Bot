"""Build group DATA-HOUSEKEEPING, item 1 (WO-E-NR2-FOLLOW, FIFO half; C4 of the review).

``Path.read_text`` on a FIFO with no writer blocks in ``open`` for ever. The limiter's
``remaining`` runs inside the trading cycle (``WebullChainBuilder._ask``), so a named pipe at
the ledger path would stop the cycle the way a ``time.sleep`` does (CLAUDE.md, "honour a
crawl delay by not asking, never by waiting"). The review found it hung both the old and the
hardened limiter. The ledger path is now checked with ``os.stat`` and ``stat.S_ISREG`` before
anything is opened; anything that is not a regular file is unreadable and is never opened.

Each check runs on a daemon thread with a 2 s deadline, so a regression fails the test
instead of hanging the suite, and the stuck thread is released afterwards.

No network, no credentialed SDK, nothing that can place an order.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import stat
import threading
from pathlib import Path

import pytest

from tbot.data.webull_chain import _RollingRequestLimiter
from tests.test_webull_chain_production_cap import NOW

pytestmark = pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")

LIMIT = 48
DEADLINE_S = 2.0


def _within_deadline(fifo: Path, work):
    """Run ``work()`` on a daemon thread; fail (not hang) when it is still running after
    the deadline, after releasing the thread by opening the pipe's other end."""
    outcome: dict = {}

    def target():
        outcome["value"] = work()

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout=DEADLINE_S)
    if thread.is_alive():
        fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)      # lets the blocked open return
        try:
            thread.join(timeout=DEADLINE_S)
        finally:
            os.close(fd)
        pytest.fail("the ledger read blocked on a named pipe: the cycle would stop with it")
    return outcome["value"]


def test_a_fifo_at_the_ledger_path_hung_the_rate_check(tmp_path: Path):
    """``remaining`` returns at once over a named pipe, and says 0: a limiter that has never
    read the ledger and finds it unreadable sits out its one blind window."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    os.mkfifo(path)
    limiter = _RollingRequestLimiter(LIMIT, path)

    assert _within_deadline(path, lambda: limiter.remaining(NOW)) == 0


def test_a_fifo_at_the_ledger_path_hung_the_write_path_and_was_never_repaired(tmp_path: Path):
    """``record`` reads the file again under the lock before it writes, so it would block on
    the pipe too. After the blind window the first send must complete and replace the pipe
    with a regular file holding that send, so the next reader finds a ledger."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    os.mkfifo(path)
    limiter = _RollingRequestLimiter(LIMIT, path)
    assert _within_deadline(path, lambda: limiter.remaining(NOW)) == 0
    later = NOW + dt.timedelta(seconds=61)

    assert _within_deadline(path, lambda: limiter.remaining(later)) == LIMIT
    _within_deadline(path, lambda: limiter.record(later))

    assert stat.S_ISREG(os.stat(path).st_mode), "the named pipe is still at the ledger path"
    assert len(json.loads(path.read_text())) == 1
    other = _RollingRequestLimiter(LIMIT, path)
    assert other.remaining(later + dt.timedelta(seconds=1)) == LIMIT - 1


def test_a_symlinked_ledger_was_called_not_a_regular_file(tmp_path: Path):
    """The guard follows links (``os.stat``, not ``os.lstat``): a ledger that is a symlink to
    a regular file is read like any other, so the other writer's sends are counted."""
    real = tmp_path / "elsewhere" / "ledger.json"
    real.parent.mkdir()
    link = tmp_path / "rate" / "option_snapshot.json"
    link.parent.mkdir()
    writer = _RollingRequestLimiter(LIMIT, real)
    for _ in range(5):
        writer.record(NOW)
    link.symlink_to(real)

    reader = _RollingRequestLimiter(LIMIT, link)

    assert reader.remaining(NOW + dt.timedelta(seconds=1)) == LIMIT - 5
