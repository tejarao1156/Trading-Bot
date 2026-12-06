# R-G: the tests that read a kept file

`R-G-tests-that-read-a-kept-file.txt` lists, one path a line, the 53 test files that read or import a kept file of `keep-list.md`. The two-tree check
(plan R-G) runs these on an export of `34d2eecf` overlaid with the keep list (a `git clone --shared` of the removal branch, so the 15 pinned anchors are
in its history and the git parts run: X20), after each group's build and after its fix round. `R-G-tests-that-read-a-kept-file.tsv` says which kept file each
test reads. The search (`build_checklists.py`) matches:

* a string constant (not a docstring) equal to `CLAUDE.md`, or holding a name of a kept file (`paper_changes`, `_model_layer_removed`, `removed_with_`, `rules-snapshot`,
  the file names of the row 4 to 9 files and of the 15 pinned tests);
* an import of `tbot.research.paper_changes`, of a kept test helper, or of a pinned test module;
* every file named `*claude_md*` (they read `CLAUDE.md` through `ROOT / "CLAUDE.md"`).

**Not found by this search (said plainly).** (1) A test that reads `src/tbot/research/paper_changes.py` only through a module that imports it
(`eod_review`, `rule_review_record`, `change_response`, `build_id`, `scripts/daily_rule_review.py`: five modules import it, found by `grep`): the tests of those
modules run in the two-tree check as part of the review family, not from this list. (2) A kept file read through a variable built at run time. (3) A test
that reads a kept file added later (a group adds a row id to `tests/test_paper_change_rows.py`; a test that imports it joins the list). Each group runs
`python tests/removal_checklists/build_checklists.py` again and compares the `.txt` file; a new line is a test the check must run.
