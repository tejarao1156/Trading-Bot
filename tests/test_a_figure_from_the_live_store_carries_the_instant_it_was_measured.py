"""Counts taken from a growing store were written down as if they were fixed.

THE MISTAKE, and it is a repository signature rather than one slip.
    ``nasdaq_chain`` carried **1,521,410** and **1,526,207** as *the* number of
    Nasdaq rows in the recorded option book, in two paragraphs of one file
    written days apart, neither stamped. ``market_calendar`` carried 6,080 and
    5,339. ``index.html`` carried 6,120, 6,054, 4,064 and 1,902. Re-measured
    read-only on 2026-09-21: 1,542,182; 6,159 and 5,417; 6,159, 6,091, 4,101
    and 1,901.

    Every one of those was correct when written. None of them could stay
    correct, because the denominator is a store the bot appends to every cycle.
    Four such figures were retracted the day before this test was written and
    three more the day of it, which is the evidence that remembering does not
    work.

THE SECOND MISTAKE, which this test made itself.
    The first version listed the three files its author had just edited. It
    passed, green, while the tree held THREE totals for ``chain_summary`` at
    once -- 6,080 in ``web/api.py``, ``data/quote_overlay.py`` and
    ``data/webull_quotes.py``; 6,120 in ``data/chain_router.py``; 6,155 in
    ``market_calendar.py`` and ``index.html``. The same split had left
    ``1,521,410`` in ``data/chain.py`` and ``storage/option_book.py`` while
    ``nasdaq_chain.py`` had been refreshed, and "0 of 1,902 in-session rows" in
    ``chain_router.py`` against the page's 1,901.

    A guard scoped to the author's own diff can only ever confirm that the
    author was consistent with himself. The scope is now derived by walking the
    tree, so a fourth site in a fourth file enrols that file automatically.

    It also exempted ``1,521,410`` and ``1,526,207`` BY VALUE, on the stated
    ground that they appeared "only as the retracted pair, immediately beside
    their replacement". True in one file, false in two others -- and the
    by-value exemption made the guard blind to them everywhere at once. A value
    may now be exempted only where it is durable BY CONSTRUCTION.

THE RULE THIS ENCODES
    A figure drawn from the live store is a measurement only with the instant
    it was read at attached. Figures scoped to a **closed window** -- the 238
    opening-window rows, the 9 snapshots, the 196,616 in-session banded rows,
    n=316 -- need no stamp and in fact reproduce exactly, because no new row
    can land in a day that is over. Figures scoped to **"the record"** need one
    always.

    So this does not check any value. It checks that a paragraph quoting a
    whole-store total also names the moment it was read, and that one quantity
    has one value across the whole tree -- which is the only part a future
    author can be held to.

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

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PAGE = SRC / "tbot" / "web" / "static" / "index.html"


def _searchable() -> list[pathlib.Path]:
    """The whole tree, derived. Never a hand-written list of edited files."""
    return [*sorted(SRC.rglob("*.py")), PAGE]


# An ISO instant: "2026-09-21T01:14Z", "2026-09-19T19:35Z".
STAMP = re.compile(r"20\d\d-\d\d-\d\dT\d\d:\d\d")
# A grouped count: "6,159", "1,542,182". Never a money amount -- "$1,000 float"
# is not a row count, and matching it made the guard fire on the account gate.
COUNT = re.compile(r"(?<![\d.,$])(\d{1,3}(?:,\d{3})+)(?![\d.,])")

# What makes a number a STORE read rather than any other number. Magnitude does
# not: 1,288 rows in one HTTP capture and 1,542,182 rows in the recorded book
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
#
# EXEMPT IS BY VALUE, AND THAT IS ITS OWN TRAP -- see the module docstring. A
# value may only be exempted here when it is durable BY CONSTRUCTION: a
# population scoped to a closed window, or a number that is not a store read at
# all. A figure that is merely "quoted as history somewhere" is NOT exempt; it
# passes, if it passes, because its own paragraph carries its own instant or
# introduces it as a retraction.
EXEMPT = {
    # Closed-window populations. No new row can land in a day that is over, so
    # these reproduce exactly and always will -- verified 2026-09-21.
    "196,616", "196,761", "1,488,364",
    # ONE captured book, named by its date: the 2026-09-03 Cboe file and the
    # 2026-09-19 Nasdaq chain. A file does not grow.
    "4,720", "2,293",
    # Byte and second counts that sit next to a store noun by accident.
    "235,646", "235,651", "235,785", "214,550", "214,540", "63,056", "63,899",
    # Thresholds and durations, not counts: a 1,200 s ceiling, quotes admitted
    # up to 2,100 s old, an API page limit of 1,000.
    "1,200", "2,100", "1,000",
    # Arithmetic stated in the same breath as its inputs (602 x 390), which a
    # reader can check without opening a store.
    "234,780",
}

# Phrases that introduce a figure as HISTORY rather than as a live measurement.
# A retracted value is allowed to differ from the current one -- quoting what
# was wrong is how this repository works -- but only where it is introduced as
# retracted, in the same paragraph as the figure.
RETRACTION = (
    "used to say", "used to carry", "earlier draft", "earlier revision",
    "this said", "it said", "this comment said", "has carried", "they read",
    "this read", "retract", "grows with every cycle", "two days earlier",
    "when this paragraph was written",
)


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


# The running totals this tree quotes in prose, and every way each is spelled.
# One entry per QUANTITY, not per file: the check is that a quantity has one
# value across the whole of ``src``, wherever it is quoted.
TRACKED_TOTALS = {
    "rows of chain_summary in the live store": (
        re.compile(r"of \**([\d,]+)\** chain_summary rows"),
        re.compile(r"all \**([\d,]+)\** rows of (?:the live )?`*chain_summary`*"),
        re.compile(r"`*chain_summary`* rows +\**([\d,]+)\**"),
        re.compile(r"beside \**([\d,]+)\** rows of `*chain_summary`*"),
        re.compile(r"against \**([\d,]+)\** rows of\s+`*chain_summary`*"),
        re.compile(r"read-only at [\dTZ:.-]+: ([\d,]+) rows of\s+`*chain_summary`*"),
    ),
    "nasdaq_chain rows of chain_summary": (
        re.compile(r"exactly 900 on \**(?:all )?\**([\d,]+)\** of its own"),
        re.compile(r"exactly 900 on all \**([\d,]+)\** Nasdaq rows"),
    ),
    "Nasdaq rows in the recorded option book": (
        re.compile(r"([\d,]+) Nasdaq rows\**(?: in the (?:bot's own |recorded )"
                   r"| recorded so far| on disk| in the book)"),
        re.compile(r"\**([\d,]+)\** `*nasdaq_chain`* rows of the"),
        re.compile(r"replayed over ([\d,]+) recorded Nasdaq"),
        re.compile(r"over its ([\d,]+) recorded Nasdaq"),
    ),
}


def _totals(quantity: str) -> dict[str, list[str]]:
    """Every value quoted for one quantity, anywhere in the tree, and where."""
    found: dict[str, list[str]] = {}
    for path in _searchable():
        flat = _flat(path.read_text())
        for pattern in TRACKED_TOTALS[quantity]:
            for m in pattern.finditer(flat):
                before = flat[max(0, m.start() - 240):m.start()].lower()
                if any(r in before for r in RETRACTION):
                    continue            # quoted as history, not as a claim
                found.setdefault(m.group(1), []).append(path.name)
    return found


def _watched() -> set[pathlib.Path]:
    """Files that quote one of the tracked totals -- derived, not listed."""
    out: set[pathlib.Path] = set()
    for path in _searchable():
        flat = _flat(path.read_text())
        for patterns in TRACKED_TOTALS.values():
            if any(pat.search(flat) for pat in patterns):
                out.add(path)
                break
    return out


def test_every_whole_store_count_names_the_instant_it_was_read_at():
    """Scoped to the files that actually quote a tracked total.

    Not every ``*.py`` under ``src``: the proximity rule has false positives on
    unrelated nouns -- a 1,200 s ceiling, a 4,720-contract capture -- and a
    guard that fires everywhere stops being read. The scope is the files that
    carry one of the running totals, derived from the tree rather than listed,
    so a new site enrols its file automatically.
    """
    offenders = []
    for path in sorted(_watched(), key=lambda p: str(p)):
        text = path.read_text()
        lines = text.splitlines()
        for m in COUNT.finditer(text):
            count = m.group(1)
            if count in EXEMPT:
                continue
            if not _near(text, m.start(), STORE_NOUNS, NEAR):
                continue                      # not a store read
            line_no = text[:m.start()].count("\n")
            paragraph = _paragraph(lines, line_no)
            if STAMP.search(paragraph):
                continue
            if any(r in paragraph.lower() for r in RETRACTION):
                continue                      # introduced as history
            offenders.append(
                f"{path.relative_to(ROOT)}:{line_no + 1}  {count}")

    assert not offenders, (
        "a count read from the live store appears with no instant within a "
        "paragraph of it. It was true when it was written and it is not true "
        "now -- nasdaq_chain carried 1,521,410 and 1,526,207 as the same "
        "quantity in one file, and the book held 1,542,182 two days later. "
        "Either stamp it (`read-only at 2026-09-21T02:26Z`), or quote the "
        "share instead, which does not move.\n  " + "\n  ".join(offenders))


@pytest.mark.parametrize("quantity", sorted(TRACKED_TOTALS))
def test_one_store_does_not_have_two_totals_anywhere_in_src(quantity):
    """One quantity, one value, across the WHOLE tree -- not across one diff.

    This is the check the three-file allow-list made decoration. It passed
    green while the tree held 6,080, 6,120 and 6,155 for ``chain_summary``
    simultaneously, in six files, because only three of them were looked at.

    Stamping is necessary and not sufficient. The totals must also agree with
    each other, and when one is refreshed this says which others move.
    """
    found = _totals(quantity)
    assert found, (
        f"nothing in src states {quantity}. That count is the denominator of "
        f"'age_is_measured is 0 on all of them', which is why the calendar "
        f"floor exists at all")
    assert len(found) == 1, (
        f"src quotes more than one value for {quantity}: "
        + "; ".join(f"{n} in {', '.join(sorted(set(w)))}"
                    for n, w in sorted(found.items()))
        + ". They cannot all be current. Re-measure with "
          "scripts/measure_struck_at_drift.py, update every one, and stamp "
          "them with the same instant")


def test_the_scope_is_derived_from_the_tree_and_not_a_list_of_edited_files():
    """A guard scoped to one diff confirms only that the diff is self-consistent.

    The meta-check, and the one named after the mistake: the files searched
    must come from walking ``src``, and ``chain_summary``'s total must be found
    in several files at once -- because a narrowed scope is exactly how this
    test came to pass with three totals standing in the tree.
    """
    searched = {p for p in _searchable()}
    assert len(searched) > 50, (
        "the scope collapsed back to a handful of files. It must be every "
        "*.py under src plus the page, derived by walking the tree")
    assert PAGE in searched, "the dashboard quotes these counts too"
    for quantity in TRACKED_TOTALS:
        assert _totals(quantity), f"{quantity} is quoted nowhere"
    spread = {f for w in _totals(
        "rows of chain_summary in the live store").values() for f in w}
    assert len(spread) >= 4, (
        "chain_summary's total is quoted in fewer than four files. If that is "
        "genuinely true now, good -- but check it is not this test having been "
        f"narrowed, which is how it came to pass with three totals in the "
        f"tree. Found in: {sorted(spread)}")


def test_no_value_is_exempted_merely_because_it_is_quoted_as_history():
    """The by-value exemption hole, pinned.

    ``1,521,410`` and ``1,526,207`` were exempted outright on the ground that
    they appear "only as the retracted pair, immediately beside their
    replacement". They did not: ``data/chain.py`` and ``storage/option_book.py``
    quoted them as live measurements, and the exemption made the guard blind to
    them there. Retraction is a property of a PARAGRAPH, never of a number.
    """
    retracted = {"1,521,410", "1,526,207", "6,080", "6,120", "6,155", "1,902",
                 "5,339", "5,413", "1,540,583"}
    leaked = sorted(retracted & EXEMPT)
    assert not leaked, (
        "a superseded figure is exempted by VALUE: " + ", ".join(leaked)
        + ". That silences the guard in every file at once, including the ones "
          "quoting it as a current measurement. Let the retraction wording in "
          "RETRACTION, or the paragraph's own instant, do the work instead")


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

    doc = (SRC / "tbot" / "data" / "nasdaq_chain.py").read_text()
    assert "scripts/measure_struck_at_drift.py" in doc, (
        "the docstring must name the script that reproduces its figures")


def test_the_rule_distinguishes_a_closed_window_from_an_open_ended_record():
    """The distinction is the point; without it the rule is noise.

    196,616 rows across 561 snapshots on three finished days reproduces to the
    last digit and always will. 1,542,182 "Nasdaq rows in the recorded book"
    cannot. A test that demanded a stamp on both would push authors to date
    figures that never move, and a rule that fires everywhere stops being read.
    """
    doc = (SRC / "tbot" / "data" / "nasdaq_chain.py").read_text()
    assert "scoped to a closed window" in doc and "open-ended" in doc, (
        "nasdaq_chain.py must state which of its counts are durable and which "
        "are a running total, because it carries both kinds in one docstring")
