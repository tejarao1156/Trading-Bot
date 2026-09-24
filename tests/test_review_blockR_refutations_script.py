"""scripts/review_blockR_refutations.py: a verdict that follows the evidence.

The script was written against a guard module that has since been rewritten:
``WATCHED`` and ``CHAIN_SUMMARY_TOTAL`` became ``TRACKED_TOTALS`` and a derived
``_watched()``. Section 2 died with an AttributeError before the summary.
Even when it ran, both sections printed "REFUTED" whatever they measured and
``main`` returned 0 whatever the tally, so neither a reader nor a caller could
tell a refutation from a confirmation.

Each test builds its own tiny parquet book or guard module under ``tmp_path``;
nothing here reads the operator's store.
"""

from __future__ import annotations

import importlib.util
import pathlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "review_blockR_refutations.py"


def _load():
    spec = importlib.util.spec_from_file_location("review_blockR", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _book(tmp_path: pathlib.Path, values: list) -> pathlib.Path:
    root = tmp_path / "option_book"
    part = root / "date=2026-09-21"
    part.mkdir(parents=True)
    pq.write_table(
        pa.table({"greeks_solved_at": pa.array(values, type=pa.string())}),
        part / "part-0.parquet")
    return root


# -- section 1 ---------------------------------------------------------------

def test_the_script_does_not_print_refuted_when_every_solved_at_is_absent(
        tmp_path, capsys):
    """The mistake: "REFUTED" was printed unconditionally.

    An all-null column is the docstring being RIGHT. The verdict must say so.
    """
    mod = _load()
    verdict = mod.solved_at_is_not_absent(_book(tmp_path, [None, None, None]))
    out = capsys.readouterr().out
    assert verdict is False
    assert "NOT REFUTED" in out
    assert "  REFUTED:" not in out


def test_the_script_still_prints_refuted_when_a_solved_at_is_present(
        tmp_path, capsys):
    """The other direction: a real refutation is still reported as one."""
    mod = _load()
    verdict = mod.solved_at_is_not_absent(
        _book(tmp_path, [None, "2026-09-21T01:20:00Z"]))
    out = capsys.readouterr().out
    assert verdict is True
    assert "  REFUTED:" in out
    assert "NOT REFUTED" not in out


def test_a_missing_book_is_unchecked_and_not_a_clean_result(tmp_path, capsys):
    """Unknown is not zero: no book means the claim was not checked."""
    mod = _load()
    assert mod.solved_at_is_not_absent(tmp_path / "absent") is None
    assert "cannot check" in capsys.readouterr().out


# -- section 2 ---------------------------------------------------------------

def test_the_script_does_not_crash_on_the_guard_it_reads_having_been_rewritten(
        capsys):
    """The mistake: ``guard.WATCHED`` raised AttributeError on today's guard.

    Run against the guard module and ``src`` as they stand in this tree. It
    must return a verdict, not raise; and it must agree with the guard itself,
    ``test_one_store_does_not_have_two_totals_anywhere_in_src``, which is green
    on this tree -- so the refutation does not stand, and must not be printed.
    """
    mod = _load()
    assert mod.the_guard_is_scoped_to_the_files_it_was_written_beside() is False
    out = capsys.readouterr().out
    assert "NOT REFUTED" in out
    assert "  REFUTED:" not in out


def test_an_unrecognised_guard_shape_is_unchecked_not_refuted(tmp_path, capsys):
    """A guard with neither shape is reported as unchecked, never guessed."""
    guard = tmp_path / "guard.py"
    guard.write_text("def _flat(text):\n    return text\n")
    mod = _load()
    verdict = mod.the_guard_is_scoped_to_the_files_it_was_written_beside(
        guard_path=guard, src=tmp_path)
    assert verdict is None
    assert "cannot check" in capsys.readouterr().out


def test_two_totals_in_the_tree_are_still_reported_as_refuted(tmp_path, capsys):
    """The other direction: a tree quoting two totals is a standing refutation."""
    guard = tmp_path / "guard.py"
    guard.write_text(
        "import re\n"
        "def _flat(text):\n    return ' '.join(text.split())\n"
        "TRACKED_TOTALS = {'rows of chain_summary in the live store': "
        "(re.compile(r'of ([\\d,]+) chain_summary rows'),)}\n"
        "def _watched():\n    return set()\n")
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.py").write_text("# of 6,080 chain_summary rows\n")
    (src / "b.py").write_text("# of 6,155 chain_summary rows\n")
    mod = _load()
    verdict = mod.the_guard_is_scoped_to_the_files_it_was_written_beside(
        guard_path=guard, src=src)
    out = capsys.readouterr().out
    assert verdict is True
    assert "  REFUTED:" in out


# -- the tally ---------------------------------------------------------------

@pytest.mark.parametrize(("a", "b", "code"), [
    (False, False, 0),
    (True, False, 1),
    (False, True, 1),
    (True, None, 1),
    (None, False, 2),
    (None, None, 2),
])
def test_the_exit_code_says_whether_a_refutation_stands(
        monkeypatch, capsys, a, b, code):
    """The mistake: ``main`` returned 0 whatever the tally.

    1 when any refutation stands, 2 when none stands but a check could not
    run, 0 only when every check ran and none stands.
    """
    mod = _load()
    monkeypatch.setattr(mod, "solved_at_is_not_absent", lambda: a)
    monkeypatch.setattr(
        mod, "the_guard_is_scoped_to_the_files_it_was_written_beside",
        lambda: b)
    assert mod.main() == code
    capsys.readouterr()
