"""The routine cycle notes the page hides from the red list, pinned.

G1 of the removal of 5 Dec 2026 trimmed this file to its last test. The file tested the signal desk's line on the
Cycles panel and its route; the removal took both out. The last test stays, in its old file (CLAUDE.md entries name
this file and this test), because the list it pins (``NORMAL_CYCLE_NOTES`` in ``tbot.web.api``) is still there. The
desk's stems in it go with the desk (group G7), and then this pin moves with them.
"""
from __future__ import annotations


def test_the_normal_cycle_notes_are_untouched():
    """The routine-note list stays byte for byte (two other tests pin it).

    Moved at the wave-2 join (21 Nov 2026, join fix E): W2-MONEY's hunk H7 (GA-B1 / M-4, applied to
    ``web/api.py``) added seven routine stems after the three this test guarded, so the list is ten
    long and this pin read the old three-item tuple. It still guards what it guarded: the three
    original stems stay FIRST and byte for byte, so the desk's own routine notes are still hidden and
    ``"signal desk crashed: ..."`` still is not. It now also names the seven H7 stems exactly, in
    order, so a stem added, dropped or reworded without a decision fails here (the list is the
    engine's own: ``tests/test_p21w2_hunks_h7.py`` keeps the two lists equal). Since the wave-3 join it also names
    the four stems of plan row 16 (W3-MONEY-B), after the ten."""
    from tbot.web.api import NORMAL_CYCLE_NOTES

    assert NORMAL_CYCLE_NOTES[:3] == ("inside the session-end flatten window",
                                      "signal desk: ", "signal desk (paper-only")
    assert NORMAL_CYCLE_NOTES[3:10] == ("no news cluster above the",
                                        "expiries read cheap only because of",
                                        "would have vetoed this",
                                        "long_term: proposed ",
                                        "long_term: not ordered, ",
                                        "long_term: no order, ",
                                        "long_term: no contract")
    # Wave 3 (22 Nov 2026, join fix L): W3-MONEY-B's hunk (plan row 16, LONG-TERM-ENTRY-READ) added the four routine
    # notes of the entry read and its re-send after them, the same four the engine lists in ROUTINE_CYCLE_NOTES. The
    # fault text "ENTRY READ FAILED:" is not one of them: it stays red on purpose.
    assert NORMAL_CYCLE_NOTES[10:14] == ("long_term: entry read gave nothing, priced off the chain row",
                                         "long_term: refused on the fresh quote",
                                         "long_term: re-send after a cancel with no fill",
                                         "long_term: re-send not sent")
    # 24 Nov 2026 (LONG-TERM-PROFIT-FLOOR fix round): the pause after a floor sale is a fifteenth routine note, after the fourteen.
    assert NORMAL_CYCLE_NOTES[14] == "long_term: paused, a lot was sold by the profit floor"
    # 24 Nov 2026 (LONG-TERM-STOP-COUNT): the two notes of the stop gate (the halt after N stops in a day, the pause after a stop) are
    # the sixteenth and seventeenth routine notes, after the floor's. Both keys ship at 0 (off), so the notes appear only once a row is set.
    assert NORMAL_CYCLE_NOTES[15:17] == ("long_term: halted for the day, ", "long_term: paused, a lot was stopped out ")
    # 6 Dec 2026 (G-W, the F2 entry gate): the F2 gate's refusal-and-pass note is an eighteenth routine note, after the stop gate's two. Its fault text
    # `F2 GATE FAILED` is NOT listed (red on purpose; `tests/test_long_term_f2_gate_wiring.py` pins that).
    assert NORMAL_CYCLE_NOTES[17:] == ("long_term: F2 gate: ",)
    assert len(NORMAL_CYCLE_NOTES) == 18
    assert not any(note.startswith("ENTRY READ FAILED") for note in NORMAL_CYCLE_NOTES)
