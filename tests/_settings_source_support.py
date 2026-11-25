"""Stand-ins for the settings-source tests (CACHE-BOOT-WARNING, 25 Nov 2026): a mirror that answers ``ConfigTable.load`` and a clock the test moves."""
from __future__ import annotations

import datetime as dt
import json
import os

from tbot.storage import config_table as ct


class FakeMirror:
    """Just enough of ``PostgresMirror`` for ``ConfigTable.load``: ``enabled``, ``connect()`` and a cursor over ``bot_config``."""

    def __init__(self, rows=None, *, enabled=True, connects=True, select_fails=False, barrier=None):
        self.rows = dict(rows or {})
        self.enabled = enabled
        self.connects = connects
        self.select_fails = select_fails
        self.barrier = barrier

    def connect(self):
        if self.barrier is not None:
            self.barrier.wait(timeout=10)
        return self.connects

    @property
    def _conn(self):
        return _Conn(self)


class _Conn:
    def __init__(self, mirror):
        self.mirror = mirror

    def cursor(self):
        return _Cursor(self.mirror)


class _Cursor:
    def __init__(self, mirror):
        self.mirror = mirror
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if self.mirror.select_fails:
            raise RuntimeError("the statement failed")
        self._rows = [(k, json.dumps(v)) for k, v in self.mirror.rows.items()]

    def fetchall(self):
        return list(self._rows)


class Clock:
    """One monotonic and one wall clock the test moves by hand."""

    def __init__(self):
        self.mono = 5_000.0
        self.wall = dt.datetime.now(dt.UTC)

    def advance(self, seconds):
        self.mono += seconds
        self.wall += dt.timedelta(seconds=seconds)


def install_clock(monkeypatch) -> Clock:
    """Replace the watch's two clocks with ones the test moves. A typo in either name fails here, not silently."""
    c = Clock()
    monkeypatch.setattr(ct, "_monotonic", lambda: c.mono)
    monkeypatch.setattr(ct, "_wall_now", lambda: c.wall)
    return c


def write_copy(path, rows, clock, *, age_s):
    """A copy file with the given rows whose mtime says it was written ``age_s`` seconds before the clock's now."""
    path.write_text(json.dumps(rows))
    stamp = (clock.wall - dt.timedelta(seconds=age_s)).timestamp()
    os.utime(path, (stamp, stamp))
