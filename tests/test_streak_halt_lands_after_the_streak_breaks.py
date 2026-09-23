"""A streak halt held in memory must still reach the disk after the streak breaks.

BLIND-RUN-A 2026-09-22, survivor 35. ``ConsecutiveLossHalt`` retried a failed
write in exactly one place -- the ``current.halted`` branch of ``arm`` -- and
``Engine._consecutive_loss_gate`` calls ``arm`` only while the streak is
breached. The drawdown latch closed this exact hole on its non-arming branch
(``expire_acknowledgement``, and
``test_a_recovered_book_still_lands_the_halt_it_could_not_write``); the streak
latch never got the equivalent.

The route: the data directory is unwritable when the halt arms, so it stands
only in this process's memory. Exits keep running while halted, one closes in
profit on a later day, the streak stops being breached, and ``arm`` is never
called again. The file is never written. ``python -m tbot.risk.losing_streak``
in another process reports "not halted", the operator has nothing to clear,
and a restart silently lifts a halt that requires a person.
"""
import datetime as dt
import shutil

from tbot.risk.losing_streak import ConsecutiveLossHalt, losing_streak
from tests.test_losing_streak import CFG, FRI, MON, THU, _book, _day, _engine


def _paths(tmp_path):
    data = tmp_path / "trading-bot"
    data.mkdir()
    return data, data / "consecutive_loss_halt.json"


def test_a_streak_halt_that_could_not_be_written_lands_once_the_streak_breaks(
        tmp_path):
    data, path = _paths(tmp_path)
    pf = _book({THU: -60.0, FRI: -60.0})
    halt = ConsecutiveLossHalt(path)
    eng = _engine(pf, streak=halt)

    shutil.rmtree(data)                           # the volume is gone
    assert eng._consecutive_loss_gate(), "the premise: the halt arms"
    assert not path.exists()

    data.mkdir()                                  # the volume is back
    _day(pf, MON, pnl=+20.0)                      # an exit closed in profit
    assert not losing_streak(pf, CFG).breached, "the premise: it broke"

    assert eng._consecutive_loss_gate(), "the halt still stands here"
    assert path.exists(), (
        "the halt held in memory never reached the disk once the streak broke")
    assert ConsecutiveLossHalt(path).is_halted(), (
        "a restart, or the CLI in another process, finds no halt")


def test_an_operators_clear_is_not_undone_by_the_retry(tmp_path):
    """The other direction, and the ordering that matters.

    The retry must re-read the file before it writes: an operator clears from
    a second process, and a retry that persisted first would write the stale
    latch straight back over the clear.
    """
    data, path = _paths(tmp_path)
    pf = _book({THU: -60.0, FRI: -60.0})
    halt = ConsecutiveLossHalt(path)
    eng = _engine(pf, streak=halt)

    shutil.rmtree(data)
    eng._consecutive_loss_gate()
    data.mkdir()
    _day(pf, MON, pnl=+20.0)
    eng._consecutive_loss_gate()                  # the halt lands
    assert path.exists()

    # At the real clock, because the gate arms at the real clock and a clear
    # is honoured only when it is the later of the two acts.
    assert ConsecutiveLossHalt(path).clear(by="operator",
                                           now=dt.datetime.now(dt.UTC))

    assert eng._consecutive_loss_gate() is None, (
        "the operator's clear was undone by the next cycle")
    assert not ConsecutiveLossHalt(path).is_halted()


def test_an_unbroken_book_writes_nothing_on_the_non_arming_branch(tmp_path):
    """Requirement zero: no streak, no halt, no file -- the retry is inert."""
    _data, path = _paths(tmp_path)
    pf = _book({THU: -60.0, FRI: +80.0, MON: -60.0})
    eng = _engine(pf, streak=ConsecutiveLossHalt(path))
    assert eng._consecutive_loss_gate() is None
    assert not path.exists()
