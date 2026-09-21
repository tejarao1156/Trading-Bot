"""I published "0.6% of Nasdaq cycles over the 1,200s freshness ceiling".

It is impossible by construction. `data_age_s` is **exactly 900.0 on all 5,421
recorded Nasdaq rows** -- one distinct value, verified 2026-09-21T06:12Z against
the live store. A column that only ever holds 900 cannot put 0.6% of itself past
1,200. The figure came from adding the write lag to the vendor's own age, which
double-counts: `data_age_s` is already the age at `snapshot_ts`.

The same page said, in correction 7, that `r9_quote_freshness` "has never bound"
*because* that column is a constant. A page cannot say that and also report a
refusal rate off it. Two figures, one page, contradicting each other in the same
scroll, and I did not notice until four audit agents said so independently.

The rule this pins: for any source whose age column holds a single distinct
value, the published over-ceiling rate is 0 or 1 and nothing between.
"""
import pathlib
import re
import sqlite3

import pytest

BOARD = pathlib.Path(__file__).resolve().parents[1] / "docs" / "STATUS-BOARD.md"
STORE = pathlib.Path.home() / ".trading-bot" / "tbot.sqlite3"

# r9_quote_freshness and assess_data both read this ceiling. See
# compute/confidence.py assess_data(max_staleness_s=1200.0).
CEILING_S = 1200.0


def _ages_by_source() -> dict[str, list[float]]:
    """Every recorded `data_age_s`, per chain source, from the live store.

    Read-only, and the timestamps are never compared as TEXT -- 'T' (0x54)
    sorts above ' ' (0x20) and this repository has been bitten by that three
    times. Nothing here needs a timestamp at all.
    """
    conn = sqlite3.connect(f"file:{STORE}?mode=ro", uri=True)
    try:
        out: dict[str, list[float]] = {}
        for source, age in conn.execute(
                "SELECT source, data_age_s FROM chain_summary"):
            if age is not None:
                out.setdefault(source, []).append(float(age))
        return out
    finally:
        conn.close()


@pytest.mark.skipif(not STORE.exists(), reason="no live store on this machine")
def test_a_source_whose_age_is_a_constant_has_no_rate_between_zero_and_one():
    """The arithmetic the published 0.6% violated.

    Not "Nasdaq is 0.00%" -- that is today's answer and would rot. The invariant
    is that a single-valued column admits only the two degenerate rates.
    """
    checked = 0
    for source, ages in _ages_by_source().items():
        distinct = set(ages)
        if len(distinct) != 1:
            continue
        checked += 1
        rate = sum(1 for a in ages if a > CEILING_S) / len(ages)
        assert rate in (0.0, 1.0), (
            f"{source}: data_age_s is the single value {distinct.pop()} on all "
            f"{len(ages)} rows, so an over-ceiling rate of {rate:.2%} cannot "
            f"be produced by any correct computation")

    # **Without this the guard passes vacuously under its own mutation.**
    # Reinstate the double-counting formula and every column varies, so every
    # source fails the `len(distinct) != 1` test, the loop body never runs, and
    # the assertion above is never reached -- green precisely when the defect
    # is back. Caught by mutation-testing this file rather than by reading it.
    assert checked, (
        "no chain source has a constant data_age_s, so this guard checked "
        "nothing -- either the store is empty or the age is being computed "
        "rather than read, which is the defect this test is named for")


@pytest.mark.skipif(not STORE.exists(), reason="no live store on this machine")
def test_the_board_publishes_no_over_ceiling_rate_the_store_cannot_produce():
    """Every over-ceiling percentage on the board must be reproducible.

    This is the half that actually caught the defect: the invariant above holds
    of the data whatever the page claims, and the page was claiming otherwise.
    """
    text = BOARD.read_text(encoding="utf-8")
    ages = _ages_by_source()
    constant_sources = {s for s, a in ages.items() if len(set(a)) == 1}

    # Lines that name a source and a percentage in the same breath, in the
    # freshness tables. A percentage strictly between 0 and 100 beside a
    # constant-aged source is the defect.
    for line in text.splitlines():
        for source in constant_sources:
            short = source.split("_")[0]
            if short.lower() not in line.lower():
                continue
            if "ceiling" not in line.lower() and "over the" not in line.lower():
                continue
            found = re.findall(r"(\d+\.\d+)%", line)
            if not found:
                continue
            # **The LAST percentage on the line is the current claim.** A
            # corrections row reads `| what | was | is | why |`, so it quotes
            # the wrong figure on purpose beside the right one -- that is the
            # honest form and this rule must not forbid it. What it forbids is
            # presenting an impossible figure as the answer.
            value = float(found[-1])
            assert value in (0.0, 100.0), (
                f"board line presents {value}% as the current rate for "
                f"{source}, whose data_age_s is constant and can only ever "
                f"give 0% or 100%:\n  {line.strip()}")
