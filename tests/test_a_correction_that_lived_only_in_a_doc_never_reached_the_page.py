"""The author corrected his own figure, in a doc, and the page never heard.

THE MISTAKE
    ``chainChip``'s comment in ``index.html`` said the vendor's claimed age and
    the calendar floor "disagree by up to 238x", naming
    ``2026-09-14T07:35:49Z nasdaq_chain`` as the worst row. That row is real
    and its ratio is 238.4x. It is not the worst.

    The same author re-measured, found **261.8x**, and wrote it down in
    ``docs/MISSING-block-c-staleness-health-dashboard.md`` under the heading
    "Corrected in my favour and against it -- I understated my own case". The
    correction stopped at the doc. The dashboard kept understating the defect
    it exists to describe, by a further factor of 1.1, for as long as anyone
    read the page instead of the doc.

    Independently re-measured here against the live store
    (read-only, 2026-09-21T01:07Z): the worst row is
    ``2026-09-14T13:27:25Z nasdaq_chain``, 900 s claimed against a 235,646 s
    floor -- **261.8x**. Confirmed.

WHAT THIS GUARDS
    Not the arithmetic -- the *transport*. A figure that a doc corrects and
    code still carries is two sources of truth, and the reader of the code
    never learns the doc exists. This fails the build when the two disagree,
    which is the only mechanism that does not rely on someone remembering to
    grep.

    It deliberately does NOT re-measure from the store: the operator's SQLite
    is not present in a clean checkout, and a test that silently skips is worse
    than no test. What can be checked everywhere is that the two files agree
    and that the page's own numbers are self-consistent.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
PAGE = ROOT / "src" / "tbot" / "web" / "static" / "index.html"
DOC = ROOT / "docs" / "MISSING-block-c-staleness-health-dashboard.md"

# "disagree by up to 261.8x" in the chainChip comment.
PAGE_RATIO = re.compile(r"disagree by up to\s+([\d.]+)x")
# "238x", "258.5x", "**261.8x**" in the doc's worst-understatement bullet. The
# doc writes them with U+00D7 MULTIPLICATION SIGN, spelled as an escape here
# because a literal one in source is exactly the kind of near-identical
# character that makes a grep quietly find nothing.
DOC_RATIO = re.compile("([\\d.]+)\\s*[\u00d7x](?![\\w])")
# "claiming 900s about a 65.5-hour book"
PAGE_CLAIM = re.compile(r"claiming\s+(\d+)s\s+about a\s+([\d.]+)-hour book")


def _doc_worst() -> float:
    """The largest ratio the doc's 'Worst understatement' bullet quotes."""
    text = DOC.read_text()
    start = text.index("**Worst understatement.**")
    bullet = text[start:text.index("\n\n*", start)]
    ratios = [float(m) for m in DOC_RATIO.findall(bullet)]
    assert ratios, f"no ratio found in the doc's worst-understatement bullet:\n{bullet}"
    return max(ratios)


def test_the_page_quotes_the_corrected_worst_understatement_not_the_retracted_one():
    page = PAGE.read_text()
    found = PAGE_RATIO.search(page)
    assert found, (
        "the chainChip comment no longer states how far the vendor's claimed "
        "age and the calendar floor can diverge. That number is the reason the "
        "chip reads the floor at all")
    on_page = float(found.group(1))
    in_doc = _doc_worst()

    assert on_page == in_doc, (
        f"the page says {on_page}x and the doc's worst-understatement bullet "
        f"says {in_doc}x. One of them has been corrected and the other has "
        f"not -- which is exactly how the page came to carry a retracted 238x "
        f"while the author's own re-pass to 261.8x sat in "
        f"{DOC.name}. A correction that lives only in a doc never reached the "
        f"reader of the code. Update both, or delete one.")


def test_the_named_row_actually_supports_the_ratio_the_page_quotes():
    """The row, the claim and the ratio are one measurement or they are none.

    238x was self-consistent with the 59.6-hour book it named, which is why
    nothing caught it: the arithmetic was right about the wrong row. This
    cannot catch a wrong row, but it does catch the next mistake along -- a
    ratio updated without its row, or a row updated without its ratio.
    """
    page = PAGE.read_text()
    ratio = float(PAGE_RATIO.search(page).group(1))
    claim = PAGE_CLAIM.search(page)
    assert claim, (
        "the comment must name the row it calls the worst: the claimed age and "
        "the real age of the book. A bare ratio cannot be checked by anyone")
    claimed_s, book_hours = float(claim.group(1)), float(claim.group(2))
    implied = book_hours * 3600.0 / claimed_s

    assert abs(implied - ratio) < 0.5, (
        f"the page quotes {ratio}x but the row it names -- {claimed_s:.0f}s "
        f"claimed about a {book_hours}-hour book -- is {implied:.1f}x. The "
        f"ratio and the row it is drawn from have come apart")


def test_the_page_says_which_instant_the_floor_was_evaluated_at():
    """Three people got three answers because nobody named the clock.

    238x, 258.5x and 261.8x are the same measurement taken at different
    instants and on different rows. The 13:27:25Z / 13:27:31Z pair is one row
    read at its `snapshot_ts` and at its `recorded_at`, six seconds apart. A
    floor is a function of ``now``; quoting one without ``now`` is quoting a
    clock, which is the lesson ``quotes_struck_at`` already carries in prose.
    """
    page = PAGE.read_text()
    start = page.index("function chainChip")
    comment = page[max(0, start - 2600):start]

    assert "snapshot_ts" in comment, (
        "the comment must say which timestamp each row's floor was evaluated "
        "at. Evaluated at `recorded_at` the same worst row reads 235,651s and "
        "13:27:31Z; at `snapshot_ts` it reads 235,646s and 13:27:25Z. Same "
        "row, same conclusion, two clocks -- and three agents reported three "
        "numbers because none of them said which")
    assert re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z", comment), (
        "the counts in this comment are a running total of a live store. "
        "Without the instant they were read at they are not measurements, and "
        "they are already wrong by the next cycle")
