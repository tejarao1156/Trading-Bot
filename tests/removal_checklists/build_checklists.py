"""G0a of the 5 Dec 2026 removal (plan R-F (5) and R-G): the search that builds the two lists in this folder.

Run it from the repository root (it reads only the tree and writes only into this folder):

    python tests/removal_checklists/build_checklists.py

It is not a test (its name does not start with ``test_``) and nothing imports it. It writes:

* ``R-F-search-results.tsv``: every hit of the search of R-F (5): category, test file, line, group that deletes the thing, text.
* ``R-G-tests-that-read-a-kept-file.tsv``: every test file that reads or imports a kept file (the keep list of ``keep-list.md``), with the kept file it reads.
* ``R-G-tests-that-read-a-kept-file.txt``: the same test files, one path a line (the list ``tests`` of the two-tree check runs).
* ``R-F-files-by-group.tsv``: one row for each test file with a hit: the categories, the groups, the number of hits and whether the file also reads a kept file
  (a file that reads a kept file survives or is a keep-list candidate: its hits are R-F work; a file that does not is mostly deleted with its group).

The hand-written parts (``R-F-checklist.md`` and ``keep-list.md``) say what each hit means and which group edits it. A group that changes the tree runs this
script again and compares: a new hit in a kept test is a pin that moved.
"""
from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
HERE = pathlib.Path(__file__).resolve().parent
TESTS = ROOT / "tests"

# ------------------------------------------------------------------------------------------------ what the removal takes out (plan Table 1)
PACKAGES = {  # a whole package goes (B14: shadow_learning/ and paper_trading/learning/ hold only __init__.py afterwards); names written with slashes and without the leading package name
    "shadow_learning": "G4 to G10 (by module)",
    "paper_trading/learning": "G10",
}
MODULES = {  # module name WITHOUT the leading package name (the code adds it: a dotted old path in a test is a stale boundary to the moved-module guards) -> group (path-qualified names of Table 1 and the notes of the groups' rows)
    "learning/promotion": "G1", "storage/promotion": "G1",
    "learning/drive_earn_back": "G9", "learning/drive_lock_boot": "G9", "compute/contract_selection": "G9",
    "compute/premarket": "G9", "learning/premarket": "G9", "storage/premarket_call": "G9", "research/cost_alternatives": "G9",
    "learning/desk_shadow_bar_boot": "G7", "research/desk_fates": "G7", "storage/signal_silence": "G7",
    "storage/signal_desk_features": "G7", "learning/reading_prior": "G7",
    "storage/watch_log": "G8", "data/watch_bars": "G8",
    "research/strategy": "G6", "research/backtest": "G6", "risk/exit_arms": "G6", "storage/exit_shadow": "G6",
    "risk/lot_clock": "G6", "research/kronos_watcher": "G6", "research/kronos_replay": "G6", "compute/kronos_forecast": "G6",
    "storage/kronos_log": "G6",
    "learning/parameter_tuner": "G5", "learning/parameter_candidates": "G5", "research/promotion_freeze": "G5",
    "ops/change_ledger": "G5", "learning/change_ledger_door": "G5",
    "learning/rule_loop_door": "G4", "learning/rule_loop_boot": "G4", "research/od_arms": "G4",
    "research/decision_rows": "G10", "research/eod_review_entry_rows": "G10", "research/eod_review_arm_rows": "G10",
    "learning/long_term_entry_readings": "G10 (X7)",
}
DEAD_PATHS = {  # scripts and files named in Table 1 (path -> group)
    "scripts/apply_shadow_step.py": "G5", "scripts/approve_shadow_steps.py": "G5", "scripts/review_freeze.py": "G5",
    "scripts/rule_loop.py": "G4", "scripts/registration_pin_step.py": "G4", "scripts/od_arms_report.py": "G4",
    "scripts/shadow_report.py": "G9", "scripts/premarket_report.py": "G9", "scripts/macd_rsi_replay.py": "G8",
    "scripts/measure_lab_session.py": "G6", "scripts/measure_quote_overlay_effect.py": "G6", "scripts/replay_entry_arms.py": "G6",
    "scripts/replay_flip_shadow.py": "G6", "scripts/replay_exit_arms.py": "G6", "scripts/replay_lot_clock.py": "G6",
    "scripts/rehearse_open.py": "G3", "scripts/rehearsal/rehearse_data.py": "G3",
    "hunks/daily-review-SKILL.md": "G5 (rewritten)", "docs/rules-daily/README.md": "G5 (rewritten)",
    "docs/kronos-shadow.md": "G6", "rules/seed/": "G4", "rules/versions/": "G4", "rules/registered/": "G4",
}
HELPERS = {  # test helpers that go with their group (B1, B2, B3, B6, B7, B12, B14)
    "legacy_chart_gate": "G9", "legacy_drive_trigger": "G9", "macd_rsi_support": "G8", "macd_rsi_watch_support": "G8",
    "_reading_prior_schema": "G7", "_entry_arms_support": "G6", "_entry_timing_support": "G6", "_flip_shadow_support": "G6",
    "profit_turn_replay": "G6", "_rule_loop_support": "G4", "_rule_replay_support": "G4", "_learner_support": "G4", "_od_arms_support": "G4",
    "_rule_prereg_support": "G4", "rule_loop_support": "G4", "rule_loop_fixture": "G4", "_long_term_gate_first_support": "G10",
}

# ------------------------------------------------------------------------------------------------ the keep list (plan Undo, "the code commit")
KEPT_NAMES = {  # a string a kept file is known by: (what it is)
    "paper_changes": "src/tbot/research/paper_changes.py",
    "_model_layer_removed": "tests/_model_layer_removed.py (the removed-names helper)",
    "_paper_change_support": "tests/_paper_change_support.py",
    "removed_with_": "tests/fixtures/removed_with_*.json (the removed-names lists)",
    "rules-snapshot": "docs/rules-snapshot/",
    "test_paper_change_rows": "tests/test_paper_change_rows.py",
    "test_paper_changes": "tests/test_paper_changes.py",
    "test_evening_arms_fix_round_1_part_b": "tests/test_evening_arms_fix_round_1_part_b.py",
    "test_pyth_is_gone": "tests/test_pyth_is_gone.py",
    "test_the_removed_names_list": "tests/test_the_removed_names_list.py",
    "test_the_entry_tests_pin_their_revert_anchors": "tests/test_the_entry_tests_pin_their_revert_anchors.py",
    "test_review_learns_claude_md_entry": "tests/test_review_learns_claude_md_entry.py (keep-list row 14)",
    "test_evening_20_nov_claude_md_entries": "tests/test_evening_20_nov_claude_md_entries.py (keep-list row 15)",
    "test_long_term_stop_claude_md_entry": "tests/test_long_term_stop_claude_md_entry.py (keep-list row 15)",
    "test_ui_steps_1_and_2_claude_md_entry": "tests/test_ui_steps_1_and_2_claude_md_entry.py (keep-list row 15)",
}
PINNED_15 = (
    "test_cache_boot_warning_claude_md_entry", "test_decision_rows_claude_md_entry", "test_evening_arms_claude_md_entry", "test_monday_rules_claude_md_entry",
    "test_more_tesla_warm_batches_claude_md_entry", "test_money_figures_claude_md_entry", "test_reachable_range_claude_md_entry",
    "test_remove_pyth_claude_md_entry", "test_remove_spy_qqq_claude_md_entry", "test_stall_tracer_off_claude_md_entry",
    "test_take_profit_shadow_claude_md_entry", "test_night_quote_claude_md_entry", "test_ui_layout_c_group1_claude_md_entry",
    "test_replay_r7_claude_md_entry", "test_daily_invariants_claude_md_entry",
)


def _strings(tree: ast.AST):
    """Every string constant of the code, docstrings left out, with its line."""
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                skip.add(id(first.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            yield node.lineno, node.value


def _imports(tree: ast.Module):
    """(line, dotted module, top_level) for each import; ``from a import b`` also yields ``a.b`` (a name may be a module)."""
    top = {id(n) for n in tree.body}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, id(node) in top
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.lineno, node.module, id(node) in top
            for alias in node.names:
                yield node.lineno, f"{node.module}.{alias.name}", id(node) in top


def _group_of_module(module: str) -> str | None:
    if not module.startswith("tbot."):
        return None
    module = module[len("tbot."):]
    for table in (MODULES, PACKAGES):
        for name, group in table.items():
            dotted = name.replace("/", ".")
            if module == dotted or module.startswith(dotted + "."):
                return group
    return None


OWN_FILES = ("test_the_removed_names_list.py", "test_the_entry_tests_pin_their_revert_anchors.py", "test_paper_change_rows.py", "test_order_sites_site_pin.py",
             "_order_sites.py", "_paper_change_support.py")
"""The files G0a wrote: they name removed things on purpose and are not part of the search."""


def _test_files() -> list[pathlib.Path]:
    return sorted(p for p in TESTS.rglob("*.py") if "__pycache__" not in p.parts and "removal_checklists" not in p.parts and p.name not in OWN_FILES)


def _lazy_marker(text: str) -> bool:
    return any(w in text for w in ("removed_path", "exists_or_removed", "read_unless_removed", "import_unless_removed", "import_if_present", "removed_test"))


def search_rf() -> list[tuple[str, str, int, str, str]]:
    rows: list[tuple[str, str, int, str, str]] = []
    for path in _test_files():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        lines = text.splitlines()
        lazy = "lazy" if _lazy_marker(text) else "not lazy"
        # (b) imports of a module the removal takes out
        for line, module, top in _imports(tree):
            group = _group_of_module(module)
            if group and module.count(".") >= 1:
                rows.append(("B import of a removed module" + (" at load" if top else " inside a function"), rel, line, group, f"{module} [{lazy}]"))
        for line, module, top in _imports(tree):
            helper = module.split(".")[-1]
            if module.startswith("tests.") and helper in HELPERS:
                rows.append(("B import of a test helper that goes" + (" at load" if top else " inside a function"), rel, line, HELPERS[helper], module))
        # (c) a path of a removed file named in a string (an existence check, a read, a listing)
        for line, value in _strings(tree):
            for dead, group in DEAD_PATHS.items():
                if dead in value:
                    rows.append(("C path of a removed file in a string", rel, line, group, f"{dead} [{lazy}]"))
            for mod, group in MODULES.items():
                tail = "src/tbot/" + mod + ".py"
                if tail in value:
                    rows.append(("C path of a removed file in a string", rel, line, group, f"{tail} [{lazy}]"))
        # (a) order sites and (d) counts that compare with source text or another file
        for number, raw in enumerate(lines, 1):
            if ("OrderIntent(" in raw or "broker.submit(" in raw) and re.search(r"count\(|== *\(?\d|, *\d\)|\(\d, *\d\)", raw):
                rows.append(("A order-site count (hits left are test code, or the drive's own test, G9)", rel, number, "G9 or none (the app.py pins are done in G0a)", raw.strip()[:160]))
            if re.search(r"len\([^)]*\) *(==|>=|<=) *\d+", raw) and re.search(r"findall|glob|splitlines|read_text|items|collect|FILES|names|tests|files|readers|stages", raw):
                rows.append(("D count compared with a text, a list or another file", rel, number, "ANY group that changes the figure (R-F (1))", raw.strip()[:160]))
            if re.search(r"_collected_items\(\)|def_count|\bcollect-only\b|--collect-only", raw):
                rows.append(("D count of collected test items", rel, number, "ANY group that edits the counted file (R-F (1))", raw.strip()[:160]))
            if re.search(r'f?"def \{|"def " *\+|f"def {', raw):
                rows.append(("E named test function required in a file", rel, number, "ANY group that deletes the test (R-F (3))", raw.strip()[:160]))
        # (f) a test that reads a document or a rule file a removed feature owns
        for line, value in _strings(tree):
            if re.search(r"docs/(rules-daily|ops)|hunks/|rules/(seed|versions|registered)|rules-daily", value):
                rows.append(("F read of a document or rule file of a removed feature", rel, line, "G4, G5", f"{value[:100]} [{lazy}]"))
    seen = set()
    out = []
    for row in rows:
        if row not in seen:
            seen.add(row)
            out.append(row)
    return out


def search_rg() -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    pinned = {f"tests/{n}.py" for n in PINNED_15}
    for path in _test_files():
        rel = path.relative_to(ROOT).as_posix()
        if path.name.startswith("conftest") or rel in pinned:
            pass
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        hits: set[str] = set()
        if "claude_md" in path.name:
            hits.add("tests/*claude_md* (reads CLAUDE.md)")
        for _line, value in _strings(tree):
            if value in ("CLAUDE.md",):
                hits.add("CLAUDE.md")
            for name, what in KEPT_NAMES.items():
                if name in value:
                    hits.add(what)
            for pin in PINNED_15:
                if pin + ".py" in value:
                    hits.add(f"tests/{pin}.py (a pinned test)")
        for _line, module, _top in _imports(tree):
            tail = module.split(".")[-1]
            if tail == "paper_changes":
                hits.add(KEPT_NAMES["paper_changes"])
            for name, what in KEPT_NAMES.items():
                if module.startswith("tests.") and tail == name:
                    hits.add(what)
            if module.startswith("tests.") and tail in PINNED_15:
                hits.add(f"tests/{tail}.py (a pinned test)")
        for hit in sorted(hits):
            result.append((rel, hit))
    return result


def main() -> None:
    rf = search_rf()
    with (HERE / "R-F-search-results.tsv").open("w") as out:
        out.write("category\ttest file\tline\tgroup that changes it\ttext\n")
        for row in sorted(rf):
            out.write("\t".join(str(c).replace("\t", " ") for c in row) + "\n")
    rg = search_rg()
    with (HERE / "R-G-tests-that-read-a-kept-file.tsv").open("w") as out:
        out.write("test file\tkept file it reads\n")
        for rel, hit in rg:
            out.write(f"{rel}\t{hit}\n")
    files = sorted({rel for rel, _ in rg})
    kept = set(files)
    per_file: dict[str, dict[str, set[str] | int]] = {}
    for category, rel, _line, group, _text in rf:
        entry = per_file.setdefault(rel, {"categories": set(), "groups": set(), "hits": 0})
        entry["categories"].add(category.split(" ")[0])  # type: ignore[union-attr]
        entry["groups"].add(group.split(" ")[0].rstrip(",)"))  # type: ignore[union-attr]
        entry["hits"] += 1  # type: ignore[operator]
    with (HERE / "R-F-files-by-group.tsv").open("w") as out:
        out.write("test file\tcategories\tgroups\thits\treads a kept file\n")
        for rel in sorted(per_file):
            entry = per_file[rel]
            out.write(f"{rel}\t{''.join(sorted(entry['categories']))}\t{','.join(sorted(entry['groups']))}\t{entry['hits']}\t{'YES' if rel in kept else 'no'}\n")
    (HERE / "R-G-tests-that-read-a-kept-file.txt").write_text("\n".join(files) + "\n")
    by_category: dict[str, int] = {}
    for row in rf:
        by_category[row[0]] = by_category.get(row[0], 0) + 1
    print("R-F hits:", len(rf), by_category)
    print("R-G test files:", len(files), "pairs:", len(rg))


if __name__ == "__main__":
    main()
