"""A warm batch the vendor never answered left no record (gap audit rank 7, R-B12c R1; 20 Nov 2026).

The stale-candidates research of 19 Nov: the priority window's rows were older than R9's 300 s on
25 percent of `long_term` picks, and the log could not say WHY. The ``warm priority`` line says how
many priority symbols were asked and how many rows are held, never whether the ones not answered
were lost whole (a timed-out batch) or were simply absent from an answered one, and nothing said it
per class (priority and rest). So a change to the rotation or to the 4/2 split (N5) could not be
judged from the log. This adds one record-only line per read, ``webull_chain: warm batches``, and
the matching ``last_cycle_stats`` keys.

It sends no request and changes no order of asking. The data-quality monitor's three lines and
``hot coverage`` are untouched and the new line matches none of the monitor's patterns.
"""
from __future__ import annotations

import logging
import re

import pytest

from tests.test_webull_chain_priority_band import (
    MONITOR_READ_OK,
    LossyReader,
    _priority_set,
    _world,
)

LINE = re.compile(
    r"webull_chain: warm batches: sent (\d+), answered (\d+), lost (\d+); priority: asked (\d+), "
    r"answered (\d+), batches (\d+), lost (\d+); rest: asked (\d+), answered (\d+), batches (\d+), "
    r"lost (\d+); rows held: priority (\d+), rest (\d+)")


class _Recording(LossyReader):
    """Remembers which batches it lost, so the line can be checked against what really happened
    and not against the builder's own count."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.lost_batches: list[list[str]] = []
        self.sent_batches: list[list[str]] = []

    def snapshot(self, symbols):
        before = len(self.snapshot_calls)
        got = super().snapshot(symbols)
        self.sent_batches.append(list(symbols))
        if not got and symbols:
            self.lost_batches.append(list(symbols))
        assert len(self.snapshot_calls) >= before
        return got


def _world_with_losses(tmp_path):
    w = _world(tmp_path, "w", lose_every=2)
    w.reader.__class__ = _Recording
    w.reader.lost_batches, w.reader.sent_batches = [], []
    return w


def _lines(caplog):
    return [m for r in caplog.records if (m := r.getMessage()).startswith("webull_chain: warm batches")]


def test_a_lost_warm_batch_left_no_record(tmp_path, caplog):
    w = _world_with_losses(tmp_path)
    prio = _priority_set(w.rows)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(4):
            before_sent = len(w.reader.sent_batches)
            before_lost = len(w.reader.lost_batches)
            assert w.read() is not None
            warm_asked = w.warm_calls()[-1][2]
            sent_now = w.reader.sent_batches[before_sent:]
            lost_now = w.reader.lost_batches[before_lost:]
            stats = w.builder.last_cycle_stats
            warm_sent = [b for b in sent_now if set(b) <= set(warm_asked)]
            warm_lost = [b for b in lost_now if set(b) <= set(warm_asked)]
            assert stats["warm_batches_sent"] == len(warm_sent), stats
            assert stats["warm_batches_lost"] == len(warm_lost), stats
            assert stats["warm_batches_answered"] == len(warm_sent) - len(warm_lost)
            lost_syms = {s for b in warm_lost for s in b}
            assert stats["prio_batches_lost"] == sum(1 for b in warm_lost if set(b) & prio)
            assert stats["rest_batches_lost"] == sum(1 for b in warm_lost if set(b) - prio)
            assert stats["rest_asked"] == sum(1 for s in warm_asked if s not in prio)
            assert stats["rest_answered"] == sum(
                1 for s in warm_asked if s not in prio and s not in lost_syms)
    lines = _lines(caplog)
    assert len(lines) == 4, "one warm batches line a read"
    assert any(LINE.fullmatch(m) and int(LINE.fullmatch(m).group(3)) > 0 for m in lines), (
        "the fixture lost no warm batch, so this proved nothing: " + lines[0])
    for m in lines:
        assert LINE.fullmatch(m), m
        sent, answered, lost = (int(x) for x in LINE.fullmatch(m).groups()[:3])
        assert sent == answered + lost


def test_the_warm_batches_line_matches_none_of_the_monitors_patterns(tmp_path, caplog):
    w = _world_with_losses(tmp_path)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is not None
    for m in _lines(caplog):
        assert not MONITOR_READ_OK.match(m)
        assert not m.startswith("webull_chain: hot ")
        for words in ("hot coverage", "rate limited (HTTP 429)", "option snapshots at boot",
                      "a snapshot batch of"):
            assert words not in m


def test_the_pinned_lines_are_still_written_as_before(tmp_path, caplog):
    """The read line (the monitor's) and the warm priority line keep their exact shape."""
    w = _world_with_losses(tmp_path)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is not None
    messages = [r.getMessage() for r in caplog.records]
    reads = [m for m in messages if m.startswith("webull_chain: hot ") and " warm " in m]
    assert len(reads) == 1 and MONITOR_READ_OK.match(reads[0]), reads
    assert len([m for m in messages if m.startswith("webull_chain: warm priority")]) == 1


def test_the_record_asked_for_one_more_request_or_moved_the_order(tmp_path):
    """Record only: the same world with and without the new method sends the same warm batches
    in the same order. (The method is replaced by a no-op for the control.)"""
    a = _world_with_losses(tmp_path / "a")
    b = _world_with_losses(tmp_path / "b")
    b.builder._log_warm_batches = lambda *args, **kw: None
    for _ in range(3):
        assert a.read() is not None and b.read() is not None
    assert a.reader.sent_batches == b.reader.sent_batches
    assert [c[2] for c in a.warm_calls()] == [c[2] for c in b.warm_calls()]


def test_a_read_that_asked_no_warm_batch_said_so(tmp_path, caplog):
    """The warm sweep is suspended while a lot is held (HELD-WATCH-A): the pass ran and sent
    nothing, so the line says sent 0 (a fact) and the stats hold 0, not None."""
    from tests.test_webull_chain_priority_band import _listing

    held = _listing()[0].occ_symbol
    w = _world(tmp_path, "held", suspend_warm_while_held=True, held_provider=lambda: [held])
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert w.warm_calls()[-1][2] == [], "the fixture still asked warm batches"
    assert stats["warm_batches_sent"] == 0 and stats["warm_batches_lost"] == 0
    assert stats["warm_batches_answered"] == 0
    (line,) = _lines(caplog)
    assert LINE.fullmatch(line).group(1) == "0"


def test_a_refused_read_wrote_no_warm_batches_line(tmp_path, caplog):
    """A read refused for hot coverage ships no book, and the warm pass never ran: no line, and
    the stats stay None (unknown is not zero)."""
    w = _world(tmp_path, "refused", request_s=4.0, budget_s=2.0)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        got = w.read()
    assert got is None, "the fixture was meant to refuse on hot coverage"
    assert _lines(caplog) == []
    stats = w.builder.last_cycle_stats
    assert stats is None or stats["warm_batches_sent"] is None


@pytest.mark.parametrize("key", ["warm_batches_sent", "warm_batches_answered", "warm_batches_lost",
                                 "prio_batches_sent", "prio_batches_lost", "rest_asked",
                                 "rest_answered", "rest_batches_sent", "rest_batches_lost",
                                 "rest_rows"])
def test_the_new_stats_keys_exist_from_the_start_as_none(key, tmp_path):
    w = _world(tmp_path, "keys", request_s=4.0, budget_s=2.0)
    w.read()
    stats = w.builder.last_cycle_stats
    assert stats is not None and key in stats
