#!/usr/bin/env python
"""X19's compare: a group's review run against the reference run (``tests/removal_review_gate/reference/``).

Built in G0 of the removal (``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``, row X19 (3), (4), (4b), (4c)). A script that each group runs and
READS, not a pytest test; it never runs on the rollback tree. The standard library only.

What it compares
----------------
For the compared dates (default Fri 27 Nov, Tue 1 Dec and Wed 2 Dec 2026): ``eod/<date>.md``, ``rules-daily/<date>.md``,
``rules-daily/<date>.json`` (written out as one ``path = value`` line per leaf, so a change is a line) and the console file of each script
(``console/<date>-<script>.txt``: the exit code and what the script printed).

Before the compare, these lines are masked (they change on purpose or hold the clock or a path):
  * the report header clock lines ("Generated HH:MM ET", "Written Fri 27 Nov 2026, 14:30 ET by ..."), the JSON keys ``generated_at`` and
    ``checked_at``, and every folder path of the run (the scratch data folder, the out folder, the repository);
  * the paper-change section: the lines that start ``- PENDING `` and, in the JSON, the entries of ``paper_changes.changes`` that are
    pending (the removal's pending rows change these on purpose, X19 (4c)).

What it decides
---------------
Every changed line (a line only in the reference, or only in the run) is classified:
  * LONG_TERM: the line holds ``long_term`` / ``long-term`` / ``long term``, or it sits under a heading (any level above it) that does.
    A LONG_TERM change FAILS unless the group names it in the allow file.
  * REMOVED: the line holds the name of a removed strategy (``REMOVED_WORDS``). Only listed, never a failure: the group lists each with its reason.
  * OTHER: any other line. FAILS unless named in the allow file ("only lines of removed strategies may change").
A fault-word line (``FAULT_WORDS``) that the run holds and the reference does not (a set difference of masked lines) FAILS. A console file whose
exit differs from the reference's FAILS. A compared date missing from the run FAILS (unless ``--tail``, which expects the last date only).

The allow file: one substring a line; a changed line is named when it holds one of them. Lines that start ``#`` are comments.

Exit 0: nothing failed. Exit 1: a failure (every one is printed with its class). Exit 2: usage.

Usage::

    python tests/removal_review_gate/compare_reviews.py --reference tests/removal_review_gate/reference/full --run <run dir> [--allow FILE] [--report FILE]
    python tests/removal_review_gate/compare_reviews.py --reference tests/removal_review_gate/reference/tail --run <tail run dir> --dates 2026-12-02
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

DEFAULT_DATES = ("2026-11-27", "2026-12-01", "2026-12-02")
SCRIPTS = ("eod_review", "daily_rule_review")
FAULT_WORDS = ("could not", "failed", "not built", "not wired", "no line is printed", "returned no day")
LONG_TERM_RE = re.compile(r"long[_\- ]term", re.IGNORECASE)
REMOVED_WORDS = (
    "opening_drive", "opening drive", "macd_rsi", "macd/rsi", "macd rsi", "signal_desk", "signal desk", "strategy_space",
    "mean_reversion", "momentum", "conviction", "macd_cross", "negative_gamma", "drive_", "desk_", "_below_bar", "lab_", "strategy lab",
)
MASKED_KEYS = ("generated_at", "checked_at")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def _mask_text(line: str, folders: list[str]) -> str:
    line = re.sub(r"[^\s'\"`]*-scratch-data", "<scratch>", line)               # the scratch data folder of any run
    line = re.sub(r"(?<![\w.])/[^\s'\"`]*?/(eod|rules-daily|console)/", r"<out>/\1/", line)    # the out folder of any run
    for folder in folders:
        line = line.replace(folder, "<folder>")
    line = re.sub(r"Generated \d{1,2}:\d{2} ET", "Generated <clock> ET", line)
    line = re.sub(r"Written [A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2} \d{4}, \d{1,2}:\d{2} ET", "Written <clock> ET", line)
    line = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?[+-]\d{2}:\d{2}(?= *\(clock read)", "<clock>", line)
    return line


def md_lines(text: str, folders: list[str]) -> list[tuple[str, tuple[str, ...]]]:
    """(masked line, heading stack) for each line of a markdown or console text. Lines that are masked away are dropped."""
    out: list[tuple[str, tuple[str, ...]]] = []
    stack: dict[int, str] = {}
    for raw in text.splitlines():
        m = HEADING_RE.match(raw)
        if m:
            level = len(m.group(1))
            stack = {k: v for k, v in stack.items() if k < level}
            stack[level] = m.group(2)
        line = _mask_text(raw.rstrip(), folders)
        if line.startswith("- PENDING "):                       # the removal's pending rows change this on purpose (X19 4c)
            continue
        out.append((line, tuple(stack[k] for k in sorted(stack))))
    return out


def _flatten(node: object, path: str, out: list[tuple[str, tuple[str, ...]]], folders: list[str]) -> None:
    if isinstance(node, dict):
        for key in sorted(node):
            if key in MASKED_KEYS:
                continue
            _flatten(node[key], f"{path}.{key}" if path else str(key), out, folders)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            _flatten(item, f"{path}[{i}]", out, folders)
    else:
        value = _mask_text(json.dumps(node, sort_keys=True), folders)
        out.append((f"{path} = {value}", (path,)))


def json_lines(text: str, folders: list[str]) -> list[tuple[str, tuple[str, ...]]]:
    data = json.loads(text)
    pc = data.get("paper_changes") if isinstance(data, dict) else None
    if isinstance(pc, dict) and isinstance(pc.get("changes"), list):
        pc["changes"] = [c for c in pc["changes"] if not (isinstance(c, dict) and c.get("pending"))]
    out: list[tuple[str, tuple[str, ...]]] = []
    _flatten(data, "", out, folders)
    return out


def _folders_of(run_dir: Path) -> list[str]:
    scratch = run_dir.parent / f"{run_dir.name}-scratch-data"
    return sorted({str(run_dir), str(run_dir.resolve()), str(scratch), str(scratch.resolve()), str(Path.home() / "tbot-wt")}, key=len, reverse=True)


def _file_lines(path: Path, folders: list[str]) -> list[tuple[str, tuple[str, ...]]] | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    return json_lines(text, folders) if path.suffix == ".json" else md_lines(text, folders)


def classify(line: str, headings: tuple[str, ...]) -> str:
    if LONG_TERM_RE.search(line) or any(LONG_TERM_RE.search(h) for h in headings):
        return "LONG_TERM"
    low = line.lower()
    if any(w in low for w in REMOVED_WORDS) or any(any(w in h.lower() for w in REMOVED_WORDS) for h in headings):
        return "REMOVED"
    return "OTHER"


def _has_fault(line: str) -> bool:
    low = line.lower()
    return any(w in low for w in FAULT_WORDS)


def compare_files(label: str, ref: list[tuple[str, tuple[str, ...]]], run: list[tuple[str, tuple[str, ...]]], allow: list[str]) -> list[dict]:
    """Every changed line of one file, classified. A changed line is named ('allowed') when it holds an allow-file substring."""
    findings: list[dict] = []
    matcher = difflib.SequenceMatcher(a=[x[0] for x in ref], b=[x[0] for x in run], autojunk=False)
    for tag, a0, a1, b0, b1 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for side, rows, lo, hi in (("reference", ref, a0, a1), ("run", run, b0, b1)):
            for line, headings in rows[lo:hi]:
                kind = classify(line, headings)
                named = any(s in line for s in allow)
                findings.append({"file": label, "side": side, "class": kind, "named": named, "line": line})
    return findings


def run_compare(reference: Path, run: Path, dates: list[str], allow: list[str], *, tail: bool = False) -> tuple[list[str], list[dict]]:
    """Returns (failures, every changed line). A failure is a printable sentence."""
    failures: list[str] = []
    changed: list[dict] = []
    ref_folders, run_folders = _folders_of(reference), _folders_of(run)
    ref_fault_lines: set[str] = set()
    run_fault_lines: set[str] = set()
    for date in dates:
        pairs = [(f"eod/{date}.md", f"eod/{date}.md"), (f"rules-daily/{date}.md", f"rules-daily/{date}.md"),
                 (f"rules-daily/{date}.json", f"rules-daily/{date}.json")] + [(f"console/{date}-{s}.txt", f"console/{date}-{s}.txt") for s in SCRIPTS]
        for ref_rel, run_rel in pairs:
            ref_lines = _file_lines(reference / ref_rel, ref_folders)
            run_lines = _file_lines(run / run_rel, run_folders)
            if ref_lines is None:
                failures.append(f"{ref_rel}: the reference holds no such file")
                continue
            if run_lines is None:
                failures.append(f"{run_rel}: the run holds no such file (the script wrote nothing for {date})")
                continue
            ref_fault_lines |= {line for line, _ in ref_lines if _has_fault(line)}
            run_fault_lines |= {line for line, _ in run_lines if _has_fault(line)}
            if ref_rel.startswith("console/"):
                ref_exit = ref_lines[0][0] if ref_lines else ""
                run_exit = run_lines[0][0] if run_lines else ""
                if ref_exit != run_exit:
                    failures.append(f"{run_rel}: the exit line differs: reference {ref_exit!r}, run {run_exit!r}")
            changed += compare_files(ref_rel, ref_lines, run_lines, allow)
    for item in changed:
        if item["class"] in ("LONG_TERM", "OTHER") and not item["named"]:
            failures.append(f"{item['class']} line changed and not named ({item['side']} only) in {item['file']}: {item['line'][:240]}")
    for line in sorted(run_fault_lines - ref_fault_lines):
        failures.append(f"new fault-word line (the reference does not hold it): {line[:240]}")
    return failures, changed


def render(failures: list[str], changed: list[dict], dates: list[str]) -> str:
    lines = [f"compare of dates {', '.join(dates)}", ""]
    by_class: dict[str, int] = {}
    for item in changed:
        by_class[item["class"]] = by_class.get(item["class"], 0) + 1
    lines.append("changed lines: " + (", ".join(f"{k} {v}" for k, v in sorted(by_class.items())) or "none"))
    removed = [c for c in changed if c["class"] == "REMOVED"]
    if removed:
        lines.append("")
        lines.append("lines of removed strategies that changed (the group gives each its reason):")
        lines += [f"  [{c['side']}] {c['file']}: {c['line'][:200]}" for c in removed]
    lines.append("")
    lines.append(f"FAIL: {len(failures)} finding(s)" if failures else "PASS: nothing failed")
    lines += [f"  - {f}" for f in failures]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--reference", required=True, help="a reference run folder (holds eod/, rules-daily/, console/)")
    parser.add_argument("--run", required=True, help="the run folder to compare")
    parser.add_argument("--dates", default=",".join(DEFAULT_DATES), help="comma-separated ISO dates")
    parser.add_argument("--allow", default=None, help="a file of substrings: a changed line that holds one is named by the group")
    parser.add_argument("--report", default=None, help="write the report text here (a new file)")
    args = parser.parse_args(argv)
    allow: list[str] = []
    if args.allow:
        allow = [ln.rstrip("\n") for ln in Path(args.allow).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    dates = [d for d in args.dates.split(",") if d]
    reference, run = Path(args.reference), Path(args.run)
    if not reference.is_dir() or not run.is_dir():
        print("usage error: --reference and --run must be folders", file=sys.stderr)
        return 2
    failures, changed = run_compare(reference, run, dates, allow)
    text = render(failures, changed, dates)
    sys.stdout.write(text)
    if args.report:
        out = Path(args.report)
        if out.exists():
            print(f"refusing: {out} exists", file=sys.stderr)
            return 2
        out.write_text(text, encoding="utf-8")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
