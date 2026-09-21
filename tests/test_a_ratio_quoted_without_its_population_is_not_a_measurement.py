"""Three figures, three populations, and none of them said which.

THE MISTAKE
    ``quotes_struck_at``'s weekend table read 9.8x / 11.5x / 13.1x / 14.1x over
    "the 321 contracts the two sources shared in the tradeable band (1-45 DTE,
    ``|delta|`` 0.08-0.65)". An independent replay of the same four books got
    9.8x / 11.2x / 12.5x / 13.8x over 316, with the ``|iv|`` columns agreeing to
    1e-4 at every instant. Two correct tables, one docstring.

    Re-measured here, read-only against the operator's parquet option book at
    2026-09-21T01:14Z: **321 is the band judged on Cboe's published delta and
    316 is the band judged on the Nasdaq row's own.** Five wing contracts sit
    on the 0.08 edge and the two sources put them on opposite sides of it --
    Nasdaq solves 0.0778-0.0798 where Cboe publishes 0.0802-0.0823. Holding
    everything else fixed, each population reproduces its own table to every
    published decimal.

    Five rows in 321 move the ratios by up to 2% because the divisor is
    0.0016 -- the clamped ``|iv|`` -- so the denominator is a lever. Neither
    table was wrong. The docstring never said which one it was.

WHAT THIS GUARDS
    That the table names the population it was computed over, and that the
    reading it does not lead with is recorded rather than deleted. A retracted
    figure that vanishes teaches nobody why it differed, and the next replay
    re-derives it and reports a contradiction.

    The store is not in a clean checkout, so this reads the shipped docstring
    rather than re-measuring. That is where the claim lives and where the next
    reader will find it.
"""

from __future__ import annotations

import re

from tbot.data.nasdaq_chain import quotes_struck_at


def _doc() -> str:
    """The docstring, whitespace-normalised so a rewrap cannot dodge a check."""
    return " ".join((quotes_struck_at.__doc__ or "").split())


def test_the_weekend_table_names_whose_delta_defines_its_band():
    doc = _doc()
    assert "316" in doc and "321" in doc, (
        "both readings must appear. 316 is the traded band on the Nasdaq row's "
        "own delta and 321 is the same band on Cboe's published delta; a "
        "docstring that carries one without the other invites the next replay "
        "to 'find' a discrepancy that is only a population difference")
    assert "Nasdaq row's own delta" in doc, (
        "the table must say whose delta puts a contract in the band. 'The "
        "contracts the two sources shared in the tradeable band' does not, and "
        "the two sources disagree about five of them")
    assert "Cboe's published delta" in doc


def test_the_reading_that_is_not_the_headline_is_recorded_not_deleted():
    doc = _doc()
    assert "9.8x / 11.5x / 13.1x / 14.1x" in doc, (
        "the Cboe-delta table this docstring used to carry must stay on the "
        "record. It reproduces exactly; it was unlabelled, not wrong, and "
        "deleting it leaves the next reader to rediscover the disagreement")
    assert "relabelled" in doc and "not withdrawn" in doc, (
        "say which it is. A figure that reproduces is relabelled; a figure "
        "that does not is withdrawn, and this repository does not blur them")


def test_the_headline_ratios_match_the_table_they_are_summarised_from():
    """A summary that drifts from its own table is the 14x mistake again."""
    doc = _doc()
    body = doc[doc.index("nasdaq book ingested"):]
    ratios = [float(m) for m in re.findall(r"(\d+\.\d)x", body[:900])]
    assert len(ratios) >= 4, f"the four ratios are no longer in the table: {ratios}"
    lo, hi = min(ratios[:4]), max(ratios[:4])

    summary = re.search(r"\*\*([\d.]+)x to ([\d.]+)x across one weekend\*\*", doc)
    assert summary, (
        "the docstring must summarise the table's range, because a reader who "
        "quotes one row is quoting a clock")
    assert (float(summary.group(1)), float(summary.group(2))) == (lo, hi), (
        f"the summary says {summary.group(1)}x to {summary.group(2)}x and the "
        f"table says {lo}x to {hi}x. It said 9.8x-14.1x after the table was "
        f"recomputed on the 316-contract band, which is the Cboe-delta range")


def test_the_selection_was_checked_rather_than_assumed():
    """Selecting on the mis-tenored delta could have let the defect pick its sample.

    The band is judged on a delta that the very mis-pricing under test computes.
    That is a real hazard -- a defect choosing its own population -- and it was
    checked rather than waved past: all 316 stay inside the band when repriced
    at the clamped instant, and so do the same 316 of the 321.
    """
    doc = _doc()
    assert "Selection was checked rather than assumed" in doc
    assert "stay inside the band when repriced" in doc


def test_the_vega_column_is_not_read_off_a_book_that_records_zeros():
    """96.6% of the recorded Nasdaq rows carry vega 0.0, and it is not a vega.

    ``_build`` wrote a flat ``0.0, vega_known=False`` until the solve was added,
    so ``option_book.vega`` is exactly 0.0 on all 1,488,364 Nasdaq rows before
    2026-09-19. Reading that column back for the weekend table returns 0.0000
    for the first two instants, which reads as a collapsed vega rather than as
    "nobody had computed one yet". Unknown is not zero.
    """
    doc = _doc()
    assert "recomputed at each pricing instant and never read off the recorded" in doc, (
        "the docstring must say the vega column is recomputed, not read, and "
        "why -- otherwise the next person replays it off the book and gets "
        "0.0000 for two of the four rows")
    assert "1,488,364" in doc and "Unknown is not zero" in doc
