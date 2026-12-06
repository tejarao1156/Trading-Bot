"""S9 of the Shadow-tab fixes (22 Nov 2026): "trades" meant two things on the Lab panel.

The mistake. The Lab row of ``A_short`` showed TRADES 37 and, in its text, ``36 traded, 26
exited``. The header read ``568 traded, 482 exited``. Those two words are heartbeat CYCLE
counts: one outcome per book per cycle (``lab_heartbeat.OUTCOMES``). A cycle that opens
two positions counts once. The TRADES column counts closed round trips. A reader put the
two side by side and found them different. (In that journal the gap of 36 against 37 is a
lost heartbeat row, not a cycle that opened two positions: no book ever did. The cycle
count is a lower bound. Corrected at the wave-4 join, 23 Nov 2026.)

The fix is words, in ``lab_heartbeat.sentence``: ``traded`` is written as "cycles opened a
position" and ``exited`` as "cycles closed a position and opened none". The second keeps the
definition of ``OUTCOMES``: a cycle that both closed and opened reads ``traded``.

Fix round 1 (REVIEW-1 F1). The header sentence adds the outcome counts of EVERY book
(``summarise``), so there each count is per book per cycle: two books that open in one cycle
count 2. The first build wrote "568 cycles opened a position" there, on a journal where at most
192 cycles opened anything. The unit is "cycles" only for one book; for the whole lab it is
"book-cycles". (F2: "closed one" read as "closed exactly one", so it is "closed a position".)

One function builds the header sentence (``/api/lab`` ``diagnosis``), the row text
(``why``) and the lines of ``StrategyLab.report()``, so each test reads one of them.
"""

from __future__ import annotations

import datetime as dt

from tbot.config import load_config
from tbot.shadow_learning.research.lab import BookSpec, LabBook, StrategyLab
from tbot.shadow_learning.research.lab_heartbeat import (
    OUTCOMES,
    BookBeat,
    Heartbeat,
    sentence,
    summarise,
)
from tbot.shadow_learning.research.lab_journal import LabJournal

T0 = dt.datetime(2026, 11, 18, 15, 0, 5, tzinfo=dt.UTC)


def _summary(**outcomes: int) -> dict:
    return {"cycles": sum(outcomes.values()), "outcomes": dict(outcomes)}


def test_cycle_counts_were_shown_as_trades():
    """The live row: ``36 traded, 26 exited`` beside TRADES 37."""
    text = sentence(_summary(traded=36, exited=26, refused=940), books=1)

    assert "36 cycles opened a position" in text, text
    assert "26 cycles closed a position and opened none" in text, text
    # The old words, as bare outcome names, must be gone.
    assert "36 traded" not in text, text
    assert "26 exited" not in text, text
    # An outcome that is not about trades keeps its plain word.
    assert "940 refused" in text, text


def test_one_cycle_is_written_in_the_singular():
    text = sentence(_summary(traded=1, exited=1), books=1)

    assert "1 cycle opened a position" in text, text
    assert "1 cycle closed a position and opened none" in text, text
    assert "1 cycles" not in text, text


def test_the_header_sentence_says_book_cycles_for_the_two_trade_words():
    """``/api/lab`` ``diagnosis`` is the same function over the whole lab.

    The live header: ``568 traded, 482 exited`` over 27 books. Those counts are summed over
    every book, so they are book-cycles, not cycles (REVIEW-1 F1).
    """
    text = sentence(_summary(traded=568, exited=482, no_signal=100), books=27)

    assert text.startswith("27 books; 1150 cycles; "), text
    assert ("568 book-cycles opened a position, "
            "482 book-cycles closed a position and opened none") in text, text
    assert "568 cycles opened" not in text, text
    assert "482 cycles closed" not in text, text


def test_one_book_cycle_is_written_in_the_singular():
    text = sentence(_summary(traded=1, exited=1), books=2)

    assert "1 book-cycle opened a position" in text, text
    assert "1 book-cycle closed a position and opened none" in text, text
    assert "1 book-cycles" not in text, text


def test_a_summary_of_two_books_was_called_cycles_for_a_roster_of_one():
    """The unit follows the rows that were summed, not only the ``books`` argument.

    The journal is append-only, so the header's ``summarise`` can hold the rows of a book
    that has left the roster. Two books in the summary are book-cycles even when the caller
    passes ``books=1``.
    """
    summary = {"books": 2, "cycles": 1, "outcomes": {"traded": 2}}
    text = sentence(summary, books=1)

    assert "2 book-cycles opened a position" in text, text
    assert "2 cycles opened" not in text, text


def test_a_word_for_every_outcome_was_not_lost():
    """Every outcome still appears in the sentence, in the order of ``OUTCOMES``."""
    summary = _summary(**{name: 1 for name in OUTCOMES})
    text = sentence(summary, books=1)

    for name in OUTCOMES:
        if name in ("traded", "exited"):
            continue
        assert f"1 {name}" in text, f"{name} left the sentence: {text}"
    assert text.index("1 error") < text.index("cycle opened a position") < text.index(
        "cycle closed a position and opened none") < text.index("1 refused"), text


def test_a_summary_built_from_real_beats_reads_as_cycles():
    """Through the recorder and ``summarise``, not a hand-written dict.

    A cycle that opens one position and closes another reads ``traded`` (the entry is the
    decision under test), so the text must not call it a cycle that "closed a position and
    opened none".
    """
    hb = Heartbeat()
    rows: list[dict] = []

    def beat(outcome: str, *, opened: int = 0, closed: int = 0) -> BookBeat:
        b = BookBeat(book_id="A_short", bar=0.3)
        b.record(outcome, "")
        b.opened, b.closed = opened, closed
        return b

    rows += hb.record(beat("traded", opened=1, closed=1), T0)
    rows += hb.record(beat("exited", closed=1), T0 + dt.timedelta(seconds=60))
    rows += hb.record(beat("no_signal"), T0 + dt.timedelta(seconds=120))
    rows += hb.flush()

    summary = summarise(rows, book_id="A_short")
    text = sentence(summary, books=1)

    assert summary["outcomes"] == {"no_signal": 1, "traded": 1, "exited": 1}
    assert ("1 cycle opened a position" in text
            and "1 cycle closed a position and opened none" in text), text


def test_the_lab_report_and_the_diagnosis_use_the_same_words():
    """``StrategyLab.report()`` and ``diagnosis`` go through ``hb_sentence``: one change, three readers."""
    cfg = load_config({"TBOT_DATA_DIR": "/tmp/p22-shadowtab-lab-unused"})
    spec = BookSpec(book_id="T_a", name="a fixture book", dte_min=1, dte_max=45,
                    max_cost_per_contract=800.0, max_hold_hours=2.0,
                    target_fraction=0.50, hypothesis="a fixture")
    lab = StrategyLab(config=cfg, books=[LabBook.build(spec)], journal=LabJournal(path=None))
    b = BookBeat(book_id="T_a", bar=0.3)
    b.record("traded", "")
    b.opened = 1
    for row in lab.heartbeat.record(b, T0):
        lab.journal.append(row)

    report = lab.report()
    diag = lab.book_diagnosis("T_a")

    assert "1 cycle opened a position" in report, report
    assert "1 traded" not in report, report
    assert diag["outcomes"] == {"traded": 1}, "the journal rows are unchanged: only the words move"


def _two_book_lab() -> StrategyLab:
    cfg = load_config({"TBOT_DATA_DIR": "/tmp/p22-shadowtab-lab-unused"})
    specs = [BookSpec(book_id=book_id, name="a fixture book", dte_min=1, dte_max=45,
                      max_cost_per_contract=800.0, max_hold_hours=2.0,
                      target_fraction=0.50, hypothesis="a fixture")
             for book_id in ("T_a", "T_b")]
    return StrategyLab(config=cfg, books=[LabBook.build(s) for s in specs],
                       journal=LabJournal(path=None))


def test_book_cycles_were_called_cycles_in_the_header():
    """REVIEW-1 F1, through ``lab.diagnosis()``: two books open a position in ONE cycle.

    ``/api/lab`` builds its ``diagnosis`` as ``sentence(board.diagnosis(),
    books=len(board.books))`` and ``StrategyLab.report()`` makes the same call. The summed
    count is 2 and the lab ran 1 cycle: the header must not say "2 cycles opened a position".
    Each book's own row still says "1 cycle".
    """
    lab = _two_book_lab()
    for book_id in ("T_a", "T_b"):
        b = BookBeat(book_id=book_id, bar=0.3)
        b.record("traded", "")
        b.opened = 1
        for row in lab.heartbeat.record(b, T0):
            lab.journal.append(row)

    diag = lab.diagnosis()
    assert diag["outcomes"] == {"traded": 2} and diag["cycles"] == 1, (
        "the fixture must be two books opening in one cycle")

    header = sentence(diag, books=len(lab.books))         # what /api/lab serves
    assert "2 book-cycles opened a position" in header, header
    assert "2 cycles opened a position" not in header, header

    report = lab.report()
    head_line = report.splitlines()[1]
    assert "2 book-cycles opened a position" in head_line, report
    assert "2 cycles opened a position" not in report, report
    for book_id in ("T_a", "T_b"):
        row = sentence(lab.book_diagnosis(book_id), books=1)
        assert "1 cycle opened a position" in row, row
        assert "book-cycle" not in row, row
