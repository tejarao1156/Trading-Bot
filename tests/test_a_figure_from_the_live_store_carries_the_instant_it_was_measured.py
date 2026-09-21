"""Counts taken from a growing store were written down as if they were fixed.

THE MISTAKE, and it is a repository signature rather than one slip.
    ``nasdaq_chain`` carried **1,521,410** and **1,526,207** as *the* number of
    Nasdaq rows in the recorded option book, in two paragraphs of one file
    written days apart, neither stamped. ``market_calendar`` carried 6,080 and
    5,339. ``index.html`` carried 6,120, 6,054, 4,064 and 1,902. Re-measured
    read-only on 2026-09-21: 1,540,583; 6,155 and 5,413; 6,155, 6,088, 4,098
    and 1,901.

    Every one of those was correct when written. None of them could stay
    correct, because the denominator is a store the bot appends to every cycle.
    Four such figures were retracted the day before this test was written and
    three more the day of it, which is the evidence that remembering does not
    work.

THE RULE THIS ENCODES
    A figure drawn from the live store is a measurement only with the instant
    it was read at attached. Figures scoped to a **closed window** -- the 238
    opening-window rows, the 9 snapshots, the 196,616 in-session banded rows,
    n=316 -- need no stamp and in fact reproduce exactly, because no new row
    can land in a day that is over. Figures scoped to **"the record"** need one
    always.

    So this does not check any value. It checks that a paragraph quoting a
    whole-store total also names the moment it was read, which is the only part
    a future author can be held to.

WHAT IT CANNOT DO
    It cannot tell a stale figure from a fresh one -- the operator's SQLite and
    parquet are not in a clean checkout, and a test that skips when they are
    missing is a test that never runs in CI. ``scripts/measure_struck_at_drift.py``
    is the re-derivation; this is the guard that a new frozen figure arrives
    wearing its date.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Every file Block R re-measured. Each is a place a whole-store count is quoted.
WATCHED = (
    ROOT / "src" / "tbot" / "data" / "nasdaq_chain.py",
    ROOT / "src" / "tbot" / "market_calendar.py",
    ROOT / "src" / "tbot" / "web" / "static" / "index.html",
)

# An ISO instant: "2026-09-21T01:14Z", "2026-09-19T19:35Z".
STAMP = re.compile(r"20\d\d-\d\d-\d\dT\d\d:\d\d")
# A grouped count: "6,155", "1,540,583".
COUNT = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+)(?![\d.,])")

# What makes a number a STORE read rather than any other number. Magnitude does
# not: 1,288 rows in one HTTP capture and 1,540,583 rows in the recorded book
# look identical to a regex and only one of them grows. What separates them is
# the noun. A count within `NEAR` characters of one of these is a store read.
STORE_NOUNS = (
    "chain_summary", "option_book", "recorded option book", "recorded book",
    "the live store", "Nasdaq rows", "chain snapshots in the live store",
    "in-session rows", "of the record",
)
NEAR = 420        # a sentence or two either side

# A paragraph break: a blank line, or a comment line with nothing on it. The
# instant must be in the SAME paragraph as the count, not merely somewhere in
# the same docstring. The first version of this test allowed a 1,500-character
# window and passed happily with the stamp stripped off the figure it was
# stamping, because a different paragraph three hundred characters away still
# carried one. A guard that a reinstated defect walks past is decoration.
BREAK = re.compile(r"^[ \t]*(?://|#|\*)?[ \t]*$")

# Store reads that are nonetheless durable, with the reason each is durable.
EXEMPT = {
    # Closed-window populations. No new row can land in a day that is over, so
    # these reproduce exactly and always will -- verified 2026-09-21.
    "196,616", "196,761", "1,488,364",
    # Quoted only as the retracted pair, immediately beside their replacement.
    "1,526,207", "1,521,410",
    # Byte and second counts that sit next to a store noun by accident.
    "235,646", "235,651", "235,785", "214,550", "214,540", "63,056", "63,899",
}


def _near(text: str, at: int, needles: tuple[str, ...], span: int) -> bool:
    chunk = text[max(0, at - span):at + span]
    return any(n in chunk for n in needles)


def _paragraph(lines: list[str], line_no: int) -> str:
    """The block of non-blank lines containing ``line_no`` (0-indexed)."""
    lo = line_no
    while lo > 0 and not BREAK.match(lines[lo - 1]):
        lo -= 1
    hi = line_no
    while hi + 1 < len(lines) and not BREAK.match(lines[hi + 1]):
        hi += 1
    return "\n".join(lines[lo:hi + 1])


def test_every_whole_store_count_names_the_instant_it_was_read_at():
    offenders = []
    for path in WATCHED:
        text = path.read_text()
        lines = text.splitlines()
        for m in COUNT.finditer(text):
            count = m.group(1)
            if count in EXEMPT:
                continue
            if not _near(text, m.start(), STORE_NOUNS, NEAR):
                continue                      # not a store read
            line_no = text[:m.start()].count("\n")
            if STAMP.search(_paragraph(lines, line_no)):
                continue
            offenders.append(
                f"{path.relative_to(ROOT)}:{line_no + 1}  {count}")

    assert not offenders, (
        "a count read from the live store appears with no instant within a "
        "paragraph of it. It was true when it was written and it is not true "
        "now -- nasdaq_chain carried 1,521,410 and 1,526,207 as the same "
        "quantity in one file, and the book held 1,540,583 two days later. "
        "Either stamp it (`read-only at 2026-09-21T01:14Z`), or quote the "
        "share instead, which does not move.\n  " + "\n  ".join(offenders))


# Every way these files spell "the total number of rows in chain_summary".
# Comment markers and line wrapping are stripped before matching, because the
# phrase crosses a line break in two of the three files.
CHAIN_SUMMARY_TOTAL = (
    re.compile(r"of \**([\d,]+)\** chain_summary rows"),
    re.compile(r"all \**([\d,]+)\** rows of (?:the live )?`*chain_summary`*"),
    re.compile(r"`*chain_summary`* rows +\**([\d,]+)\**"),
)


def _flat(text: str) -> str:
    """One long line, comment markers gone, so a wrapped phrase still matches."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        for marker in ("// ", "//", "# ", "#"):
            if line.startswith(marker):
                line = line[len(marker):]
                break
        out.append(line)
    return " ".join(" ".join(out).split())


def test_one_store_does_not_have_two_totals_across_these_files():
    """nasdaq_chain held 1,521,410 and 1,526,207 for one quantity, in one file.

    index.html did the same with ``chain_summary``: ``chainChip`` said 6,120
    and the data-accuracy panel 1,800 lines below said 6,080, both stamped,
    both true when written, neither true together. A count with an instant is
    honest; two counts of one table inside one codebase is a reader having to
    guess which paragraph was written last.

    So stamping is necessary and not sufficient. The totals must also agree
    with each other -- and when one is refreshed, this says which others move.
    """
    found: dict[str, list[str]] = {}
    for path in WATCHED:
        flat = _flat(path.read_text())
        for pattern in CHAIN_SUMMARY_TOTAL:
            for m in pattern.finditer(flat):
                found.setdefault(m.group(1), []).append(path.name)

    assert found, (
        "no file states how many rows chain_summary holds. That count is the "
        "denominator of 'age_is_measured is 0 on all of them', which is why "
        "the calendar floor exists at all")
    assert len(found) == 1, (
        "these files quote more than one total for chain_summary: "
        + "; ".join(f"{n} in {', '.join(sorted(set(w)))}" for n, w in sorted(found.items()))
        + ". They cannot all be current. Re-measure with "
          "scripts/measure_struck_at_drift.py, update every one, and stamp "
          "them with the same instant")


def test_the_re_derivation_exists_and_the_docstring_points_at_it():
    """A figure nobody can recompute is a figure nobody can correct.

    ``scripts/measure_t6_greek_term.py`` is the precedent: the measurement that
    produced a claim, shipped beside the claim. Without one, a reader who
    doubts a number has to reconstruct the population from prose, which is how
    321 and 316 became a contradiction instead of a label.
    """
    script = ROOT / "scripts" / "measure_struck_at_drift.py"
    assert script.exists(), (
        "the weekend-drift table, the nine opening-window snapshots and every "
        "store count in nasdaq_chain.py are asserted in prose and recomputable "
        "nowhere")
    body = script.read_text()
    assert "mode=ro" in body, "the measurement must open the store read-only"

    doc = (ROOT / "src" / "tbot" / "data" / "nasdaq_chain.py").read_text()
    assert "scripts/measure_struck_at_drift.py" in doc, (
        "the docstring must name the script that reproduces its figures")


def test_the_rule_distinguishes_a_closed_window_from_an_open_ended_record():
    """The distinction is the point; without it the rule is noise.

    196,616 rows across 561 snapshots on three finished days reproduces to the
    last digit and always will. 1,540,583 "Nasdaq rows in the recorded book"
    cannot. A test that demanded a stamp on both would push authors to date
    figures that never move, and a rule that fires everywhere stops being read.
    """
    doc = (ROOT / "src" / "tbot" / "data" / "nasdaq_chain.py").read_text()
    assert "scoped to a closed window" in doc and "open-ended" in doc, (
        "nasdaq_chain.py must state which of its counts are durable and which "
        "are a running total, because it carries both kinds in one docstring")
