"""DEF-4 (BLIND-RUN-DEFERRED survivors[23], id test-integrity#9).

``Engine._drawdown_gate`` and ``Engine._consecutive_loss_gate`` each wrap
their read (``float_state`` / ``losing_streak``, then the halt file itself)
in a ``try/except`` that, on any failure, returns a HALT string rather than
``None`` -- "a read that fails reports as halted, because putting money back
in the market on the strength of a file nobody could read is the one outcome
worth refusing," as both docstrings say. That code is correct today.

What had no caller-side test was the except branch itself. The finding's two
mutants -- ``eng_dd_fail_open`` and ``eng_streak_fail_open``, each turning the
except's ``return "...HALT..."`` into ``return None`` -- both survived a full
suite run with zero failures: nothing in the suite ever forced ``float_state``
or ``losing_streak`` to raise and then asked whether the gate still refused to
open the desk. ``test_an_unreadable_halt_file_reads_as_halted_never_as_absent``
(test_drawdown.py) covers ``DrawdownHalt.record()`` reading a corrupt *file*;
it never reaches ``Engine._drawdown_gate``, and nothing covers
``_consecutive_loss_gate`` at all.

Reproduced here by monkeypatching ``tbot.engine.float_state`` /
``tbot.engine.losing_streak`` -- the exact names each gate calls -- to raise
unconditionally, on a book that is otherwise healthy and unbreached. Requirement
zero cuts both ways here: the fixture (``_one_exit_from_the_halt`` /
``_propose_the_offer``, borrowed read-only from ``test_halts_book_exits``) is
the same one whose sibling test,
``test_the_same_cycles_entry_would_otherwise_have_been_bought``, proves the
identical offer is genuinely fillable with no halt wired at all -- so a
refusal here is this gate and not some unrelated rule, and the control that a
readable, unbreached book keeps trading is the existing halt-file suite plus
that sibling test, both left untouched.
"""
import tempfile
from pathlib import Path

from tbot.risk.drawdown import DrawdownHalt
from tbot.risk.losing_streak import ConsecutiveLossHalt
from tests.test_halts_book_exits import (
    CFG,
    OPEN,
    _one_exit_from_the_halt,
    _propose_the_offer,
    engine_for,
    entries,
)


def _raise_float_state(*_a, **_kw):
    raise OSError("disk full reading the float split")


def _raise_losing_streak(*_a, **_kw):
    raise OSError("disk full reading the losing streak")


# ========================================== 1. the drawdown gate's except
def test_an_unreadable_float_split_halts_the_desk_instead_of_opening_it(monkeypatch):
    """A ``float_state`` failure must refuse to open, not open on ``None``."""
    cfg = {**CFG, "kill_switch_daily_loss_fraction": 0.0}
    with tempfile.TemporaryDirectory() as tmp:
        halt = DrawdownHalt(Path(tmp) / "drawdown_halt.json")
        pf, snap, occ = _one_exit_from_the_halt()
        marks = {occ: 0.70, "TSLA260918C00390000": 1.00}
        eng = engine_for(pf, snap, config=cfg, drawdown_halt=halt,
                         marks=lambda: marks, propose=_propose_the_offer(snap))

        monkeypatch.setattr("tbot.engine.float_state", _raise_float_state)

        # The gate in isolation.
        why = eng._drawdown_gate(marks)
        assert why is not None and why.startswith("DRAWDOWN HALT"), (
            f"an unreadable float split returned {why!r} from the gate "
            f"instead of a halt string")

        # The whole cycle: a real, unbreached book, a real, otherwise-fillable
        # offer, and still nothing opens.
        result = eng.tick(OPEN)
        assert not entries(result), (
            "a position was opened on a cycle whose float split could not "
            f"be read: {[o.intent.legs[0].quote.occ_symbol for o in entries(result)]}")
        assert result.drawdown_halt and result.drawdown_halt.startswith(
            "DRAWDOWN HALT"), result.errors


# ===================================== 2. the losing-streak gate's except
def test_an_unreadable_losing_streak_halts_the_desk_instead_of_opening_it(monkeypatch):
    """Same mistake, the other latch: ``losing_streak`` failing must halt too."""
    cfg = {**CFG, "kill_switch_daily_loss_fraction": 0.0,
           "drawdown_halt_fraction": 0.0}
    with tempfile.TemporaryDirectory() as tmp:
        halt = ConsecutiveLossHalt(Path(tmp) / "streak_halt.json")
        pf, snap, occ = _one_exit_from_the_halt()
        marks = {occ: 0.70, "TSLA260918C00390000": 1.00}
        eng = engine_for(pf, snap, config=cfg, consecutive_loss_halt=halt,
                         marks=lambda: marks, propose=_propose_the_offer(snap))

        monkeypatch.setattr("tbot.engine.losing_streak", _raise_losing_streak)

        why = eng._consecutive_loss_gate()
        assert why is not None and why.startswith("LOSING STREAK HALT"), (
            f"an unreadable losing-streak read returned {why!r} from the "
            f"gate instead of a halt string")

        result = eng.tick(OPEN)
        assert not entries(result), (
            "a position was opened on a cycle whose losing streak could not "
            f"be read: {[o.intent.legs[0].quote.occ_symbol for o in entries(result)]}")
        assert result.consecutive_loss_halt and result.consecutive_loss_halt.startswith(
            "LOSING STREAK HALT"), result.errors
