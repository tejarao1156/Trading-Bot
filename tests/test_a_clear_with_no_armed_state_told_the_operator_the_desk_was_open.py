"""A clear with no armed state told the operator the desk was open.

``python -m tbot.risk.drawdown --clear`` printed "cleared by probe. The bot may
open positions again on its next cycle" and exited 0 for every successful
clear. When the file it cleared was unreadable -- which reads as HALTED, on
purpose -- or held no record of the book that armed it, ``clear`` had no figure
to acknowledge and stored ``resume_below: null``. So on a book still past the
halt level the very next cycle armed it again, within sixty seconds, and the
operator had been told the opposite. The explanatory paragraph that says what
a clear does and does not acknowledge was printed only when there *was* a
figure, so on this path the one reassuring line was all they got.

``losing_streak.main`` already warns in the same situation. This brings the
drawdown CLI's words into line with what it did: the clear is written, the halt
arms again at the ordinary halt level on the next cycle if the book is still at
or below it, and a second clear after that re-arm acknowledges the book it
armed on.

Exit code is unchanged (0: the clear was written). The CLI has no rebuilt book
and cannot know whether the desk is past the level; the text says so rather
than guessing either way.
"""
from __future__ import annotations

import datetime as dt

from tbot.risk import drawdown as drawdown_mod
from tbot.risk.drawdown import DrawdownHalt, FloatState

FALSE_PROMISE = "The bot may open positions again on its next cycle"


def _breached(equity: float = 200.0) -> FloatState:
    return FloatState(float_amount=500.0, reserve=0.0, equity=equity,
                      float_equity=equity, realised_float_equity=equity,
                      halt_fraction=0.5, halt_level=250.0)


def test_a_clear_with_no_armed_state_told_the_operator_the_desk_was_open(
        tmp_path, capsys):
    """The unreadable-file path: the finding's own probe."""
    path = tmp_path / "drawdown_halt.json"
    path.write_text("{not json")
    halt = DrawdownHalt(path)
    assert halt.is_halted(), "an unreadable halt reads as standing"

    rc = drawdown_mod.main(["--clear", "--by", "probe"], halt=halt)
    out = capsys.readouterr().out

    assert rc == 0, "the clear itself was written"
    assert DrawdownHalt(path).record().resume_below is None
    assert FALSE_PROMISE not in out, (
        "the CLI promised an open desk for a clear that acknowledged nothing")
    assert "halt level" in out and "next cycle" in out, out
    assert "WARNING" in out, out

    # And the words are true: the very next cycle on a breached book re-arms.
    assert DrawdownHalt(path).arm(_breached(), dt.datetime.now(dt.UTC))


def test_a_clear_of_a_hand_edited_record_with_no_state_said_the_same(tmp_path,
                                                                      capsys):
    """The other way to reach it: a record that is halted but carries no book."""
    path = tmp_path / "drawdown_halt.json"
    path.write_text('{"halted": true, "armed_at": "2026-09-22T15:00:00+00:00",'
                    ' "reason": "hand-edited"}')
    rc = drawdown_mod.main(["--clear", "--by", "probe"],
                           halt=DrawdownHalt(path))
    out = capsys.readouterr().out
    assert rc == 0
    assert FALSE_PROMISE not in out
    assert "WARNING" in out


def test_an_ordinary_clear_still_says_the_desk_may_open(tmp_path, capsys):
    """Requirement zero for the words: a clear that did acknowledge a book
    keeps the plain success line and the acknowledgement paragraph, and does
    not grow a warning it has no reason to print."""
    path = tmp_path / "drawdown_halt.json"
    halt = DrawdownHalt(path)
    halt.arm(_breached(), dt.datetime.now(dt.UTC))

    rc = drawdown_mod.main(["--clear", "--by", "operator"], halt=halt)
    out = capsys.readouterr().out
    assert rc == 0
    assert FALSE_PROMISE in out
    assert "arms again the moment float equity falls below $200.00" in out
    assert "WARNING" not in out
    # And it holds: the unchanged book does not re-arm.
    assert not DrawdownHalt(path).arm(_breached(), dt.datetime.now(dt.UTC))
