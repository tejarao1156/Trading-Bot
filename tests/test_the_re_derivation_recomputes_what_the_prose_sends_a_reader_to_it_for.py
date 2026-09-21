"""A pointer to a re-derivation that does not re-derive reads as though checked.

THE MISTAKE
    ``src/tbot/data/nasdaq_chain.py`` asserted "``scripts/measure_struck_at_drift.py``
    recomputes every figure here", and ``index.html`` told the reader to
    "Re-derive the counts with scripts/measure_struck_at_drift.py".

    The script did neither. ``store_counts()`` printed four numbers -- the
    ``chain_summary`` total, the ``age_is_measured=0`` count, the Nasdaq count
    and the 900 s count -- and nothing else. It did not compute:

    * the 63,056-63,899 s / 17.5-17.7 h ``priced_age`` range for the nine
      opening-window snapshots;
    * the $9.61 and $3.42 spot moves;
    * the 538-558 shared contracts at 0.0% identical in the first book after
      the window;
    * the 1-2 DTE, n=14 bucket (0.0633-0.1133 shipped, 19.2%-29.6% vega low);
    * the ``ingest_ts - 900s`` middle row of the three-way table
      (0.0238 / 0.0638 / 0.9399) -- the row that is the whole argument for a
      calendar-aware clamp over a constant subtraction;
    * the "Selection was checked rather than assumed" stability check;
    * or ANY of the four figures its own comment in ``index.html`` pointed at:
      6,091, 4,101, 1,901 and the 261.8x worst ratio.

    Every one of those numbers was re-derived by hand and every one was
    correct. What was false was the claim about the tooling -- and that is the
    harder kind of wrong to catch, because nothing it says is a wrong number.

    The guard that should have noticed,
    ``test_the_re_derivation_exists_and_the_docstring_points_at_it``, asserted
    only that the file exists and contains ``mode=ro``.

WHAT THIS PINS
    Not the values -- the operator's store is not in a clean checkout and a
    test that skips when it is missing is a test that never runs in CI. It
    pins the CLAIM against the script's structure: every measurement the prose
    sends a reader to the script for must have a function in the script that
    produces it, and the sweeping form of the claim must not come back.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "measure_struck_at_drift.py"
MODULE = ROOT / "src" / "tbot" / "data" / "nasdaq_chain.py"
PAGE = ROOT / "src" / "tbot" / "web" / "static" / "index.html"

# What the prose sends a reader to the script for, and the function in the
# script that produces it. Adding a claim to the prose without adding the
# measurement is what this mapping exists to make impossible.
CLAIMED = {
    "the live store's running counts": "store_counts",
    "the dashboard's floor figures": "check",
    "greeks_solved_at coverage, per file": "greeks_solved_at_coverage",
    "the nine opening-window snapshots": "opening_window",
    "the first book after open+15m": "_after_the_window",
    "the weekend curve on both bands": "weekend_curve",
    "the three-way pricing table": "_three_way",
    "the selection-stability check": "_band_stability",
    "the per-tenor buckets": "_by_tenor",
    "what the clamp costs the trading path": "repricing_cost",
}

# Phrases that would make the claim sweeping again. "Every figure here" cannot
# be held to anything, which is exactly why it survived being false.
SWEEPING = (
    "recomputes every figure here",
    "recomputes every figure in this",
    "reproduces every figure here",
)


def _functions() -> set[str]:
    tree = ast.parse(SCRIPT.read_text(), filename=str(SCRIPT))
    return {n.name for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}


@pytest.mark.parametrize("claim", sorted(CLAIMED))
def test_every_claimed_measurement_has_a_function_that_produces_it(claim):
    """The script must contain the measurement the prose promises."""
    assert CLAIMED[claim] in _functions(), (
        f"the prose sends a reader to {SCRIPT.name} for {claim}, and the "
        f"function that would produce it, {CLAIMED[claim]}(), is not there. "
        f"A pointer to a re-derivation that does not exist is worse than no "
        f"pointer: it reads as though someone had checked")


def test_the_claim_is_not_the_sweeping_form_that_could_not_be_held_to():
    """"Every figure here" is unfalsifiable prose, and it was false.

    The sentence may stay as a QUOTATION -- this repository records what it
    retracts -- but only where it is introduced as one. Read as a live claim it
    is the defect.
    """
    flat = " ".join(MODULE.read_text().replace("#", " ").split())
    for phrase in SWEEPING:
        at = flat.find(phrase)
        while at != -1:
            preamble = flat[max(0, at - 260):at].lower()
            assert any(r in preamble for r in
                       ("used to read", "used to say", "earlier draft",
                        "this said", "it said", "retract")), (
                f"{MODULE.name} claims the script {phrase!r} as a live "
                f"statement. That is the exact sentence that was false: name "
                f"the measurements instead, so widening the claim means "
                f"widening the script")
            at = flat.find(phrase, at + 1)


def test_the_script_offers_a_check_mode_and_the_prose_names_it():
    """``--check`` compares each quoted literal against its own recomputation.

    Without it a reader must eyeball two columns of numbers across three files,
    which is how four figures drifted apart in the first place.
    """
    body = SCRIPT.read_text()
    assert '"--check"' in body, (
        "the script must offer --check, which recomputes each literal the "
        "prose quotes and exits non-zero on a mismatch")
    assert "mode=ro" in body, "the measurement must open the store read-only"
    assert "PROSE" in body and "def check(" in body, (
        "--check must read the literals out of the prose files themselves, "
        "not carry a second copy of them")
    assert "measure_struck_at_drift.py --quick --check" in PAGE.read_text(), (
        "the page told the reader to 'Re-derive the counts with' a script that "
        "printed none of its four figures. It must now name the command that "
        "actually does, verbatim")


def test_the_dashboard_figures_are_reachable_from_the_check_table():
    """The four numbers the page quotes must each be in --check's table.

    They were the clearest instance: the comment named the script, and the
    script produced not one of them.
    """
    body = SCRIPT.read_text()
    for needle in ("page: chain_summary rows",
                   "page: cleared the 1,200s ceiling",
                   "page: really past it",
                   "page: in-session rows that move"):
        assert needle in body, (
            f"--check has no entry for {needle!r}. index.html quotes it and "
            f"points at this script to re-derive it")
