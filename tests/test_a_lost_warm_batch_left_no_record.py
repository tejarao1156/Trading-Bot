"""A warm batch that returned no row left no record (gap audit rank 7, R-B12c R1; 20 Nov 2026).

The stale-candidates research of 19 Nov: the priority window's rows were older than R9's 300 s on
25 percent of `long_term` picks, and the log could not say WHY. The ``warm priority`` line says how
many priority symbols were asked and how many rows are held, never whether the ones not answered
came from a batch that returned nothing at all or were simply absent from an answered one, and
nothing said it per class (priority and rest). This adds one record-only line per read,
``webull_chain: warm batches``, and the matching ``last_cycle_stats`` keys.

**The words.** "no row returned" means a batch whose request produced no row for ANY of its symbols:
a timed-out request, an empty (valid) vendor answer, or a worker that raised. The builder does not
tell these apart in the line (``_ask_parallel`` knows ``attempt.timed_out``; the line does not use
it), so it does not say "lost" or "timed out". A batch with at least one row is "answered", however
many of its symbols are missing.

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
    r"webull_chain: warm batches: sent (\d+), answered (\d+), no row returned (\d+); priority: "
    r"asked (\d+), answered (\d+), batches (\d+), no row returned (\d+); rest: asked (\d+), "
    r"answered (\d+), batches (\d+), no row returned (\d+); rows held: priority (\d+), "
    r"rest (\d+)")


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
            assert stats["warm_batches_no_row"] == len(warm_lost), stats
            assert stats["warm_batches_answered"] == len(warm_sent) - len(warm_lost)
            lost_syms = {s for b in warm_lost for s in b}
            assert stats["prio_batches_no_row"] == sum(1 for b in warm_lost if set(b) & prio)
            assert stats["rest_batches_no_row"] == sum(1 for b in warm_lost if set(b) - prio)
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
    assert stats["warm_batches_sent"] == 0 and stats["warm_batches_no_row"] == 0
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


@pytest.mark.parametrize("key", ["warm_batches_sent", "warm_batches_answered", "warm_batches_no_row",
                                 "prio_batches_sent", "prio_batches_no_row", "rest_asked",
                                 "rest_answered", "rest_batches_sent", "rest_batches_no_row",
                                 "rest_rows"])
def test_the_new_stats_keys_exist_from_the_start_as_none(key, tmp_path):
    w = _world(tmp_path, "keys", request_s=4.0, budget_s=2.0)
    w.read()
    stats = w.builder.last_cycle_stats
    assert stats is not None and key in stats


# ------------------------------------------------- the review's two surviving mutants (D10)
class _HalfAnswering(LossyReader):
    """Some warm batches are answered by HALF their symbols, some by none, some in full. Records
    what each request actually returned, so the line is checked against the reader's own record."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sent: list[list[str]] = []
        self.returned: list[set[str]] = []
        self._n = 0

    def snapshot(self, symbols):
        full = super().snapshot(symbols)
        if symbols and symbols[0] in self.lossy:
            self._n += 1
            if self._n % 3 == 0:
                full = {}
            elif self._n % 3 == 1:
                full = {s: a for i, (s, a) in enumerate(full.items()) if i % 2 == 0}
        self.sent.append(list(symbols))
        self.returned.append(set(full))
        return full


def _world_half(tmp_path):
    w = _world(tmp_path, "half")
    w.reader.__class__ = _HalfAnswering
    w.reader.sent, w.reader.returned, w.reader._n = [], [], 0
    return w


def test_a_half_answered_batch_was_counted_as_lost(tmp_path, caplog):
    """Mutant W1 (a batch counted as lost when ANY symbol is unanswered) survived 16 of 16: the
    lossy reader only ever lost whole batches. A batch that returned half its symbols is ANSWERED;
    only a batch that returned nothing is counted as returning no row."""
    w = _world_half(tmp_path)
    prio = _priority_set(w.rows)
    saw_half = saw_empty = False
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(4):
            start = len(w.reader.sent)
            assert w.read() is not None
            warm_asked = set(w.warm_calls()[-1][2])
            pairs = [(b, r) for b, r in zip(w.reader.sent[start:], w.reader.returned[start:],
                                            strict=True) if set(b) <= warm_asked]
            stats = w.builder.last_cycle_stats
            empty = [b for b, r in pairs if not r]
            half = [b for b, r in pairs if r and len(r) < len(b)]
            saw_half |= bool(half)
            saw_empty |= bool(empty)
            assert stats["warm_batches_sent"] == len(pairs)
            assert stats["warm_batches_no_row"] == len(empty), (
                f"{len(half)} half-answered batch(es) were counted as returning no row")
            assert stats["warm_batches_answered"] == len(pairs) - len(empty)
            assert stats["prio_batches_no_row"] == sum(1 for b in empty if set(b) & prio)
            assert stats["rest_batches_no_row"] == sum(1 for b in empty if set(b) - prio)
            got = set().union(*(r for _b, r in pairs)) if pairs else set()
            assert stats["rest_asked"] == len(warm_asked - prio)
            assert stats["rest_answered"] == len((warm_asked - prio) & got)
            assert stats["prio_asked"] == len(warm_asked & prio)
            assert stats["prio_answered"] == len(warm_asked & prio & got)
    assert saw_half and saw_empty, "the fixture must produce both a half-answered and an empty batch"


def test_rest_rows_counted_the_priority_rows_too(tmp_path, caplog):
    """Mutant W2 (`rest_rows` counting the priority rows as well) survived 16 of 16: the `rows held`
    figures were checked for their shape, not their value. They are now compared with the rows the
    builder really holds, worked out here from its warm cache and the hot answers."""
    w = _world_half(tmp_path)
    prio = _priority_set(w.rows)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(4):
            assert w.read() is not None
            held = set(w.builder._warm_cache) - set(w.builder.last_cycle_stats["hot_symbols"])
            expect_prio, expect_rest = len(held & prio), len(held - prio)
            assert expect_prio > 0 and expect_rest > 0, "the fixture holds rows of both classes"
            stats = w.builder.last_cycle_stats
            assert stats["rest_rows"] == expect_rest, "rest_rows is not the rest class's rows"
            line = LINE.fullmatch(_lines(caplog)[-1])
            assert (int(line.group(12)), int(line.group(13))) == (expect_prio, expect_rest)
