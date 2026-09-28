"""Group G4 (§8) of docs/audit/DESIGN-controlled-replay.md: the OLD-vs-NEW
diff, the refusal classifier, and attribution to a merged fix.

Implements §6.2 (refusals compared by rule code, never by arm-specific
label), §6.3 (the diff: first divergence, divergence table, totals) and
§6.4 (attribution: a static `git log -S` search mapped through
`docs/audit/MERGE-LEDGER.md`, plus a dynamic bisection for the handful of
differences that move P&L most).

Like every other module in this package (see `fill_oracle.py`'s docstring),
this one never imports `tbot`: the harness venv that runs the orchestrator
has no `tbot` installed at all (H7), and the classifier below is therefore a
**frozen copy** of `tbot.app._refusal_code`, not an import of it -- exactly
the "re-derived, not imported, with a docstring pointing at the source of
truth" pattern `fill_oracle.py`'s fee schedule already uses.
"""

from __future__ import annotations

import datetime as dt
import re
import subprocess
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

__all__ = [
    "Attribution",
    "Divergence",
    "GitLogSearch",
    "attribute_divergence",
    "attribute_static",
    "bisect_first_reproducing",
    "build_divergence_table",
    "classify_refusal",
    "find_first_divergence",
    "is_publishable",
    "load_merge_ledger",
    "make_git_log_search",
    "pair_round_trips_by_symbol",
    "parse_merge_ledger",
    "publishable_round_trips",
    "refusals_match",
    "totals_by_code",
]


# ---------------------------------------------------------------------------
# §6.2: the refusal classifier
# ---------------------------------------------------------------------------


def classify_refusal(err: str) -> str:
    """Which kind of refusal `err` is, by rule code -- never by the arm's
    own raw label text (§6.2: "Everything the engine reports as an error
    string: passed through one harness-owned classifier, a frozen copy of
    HEAD's `_refusal_code`... applied identically to both arms").

    The body below `# --- frozen copy ---` is copied verbatim from
    `tbot.app._refusal_code` (`src/tbot/app.py`, HEAD at the time this
    module was written) and must be re-copied by hand if that function ever
    changes -- an import is deliberately not used, per this module's own
    docstring. `DRIVE_HOLD` and `DRIVE_BELOW` are this harness's own
    addition (§6.2: "which live filed under NO_CANDIDATE"), checked first
    so a drive-proposer hold or below-threshold refusal is never folded
    back into the generic `NO_CANDIDATE` the frozen copy would otherwise
    give it.
    """
    if not isinstance(err, str):
        raise TypeError(f"classify_refusal: err must be a str, got {err!r}")

    if ("fired" in err and "ago" in err) or "the same signal" in err:
        return "DRIVE_HOLD"
    if "threshold" in err and ("inside" in err or "±" in err):
        return "DRIVE_BELOW"

    # --- frozen copy of tbot.app._refusal_code (src/tbot/app.py) ---
    if err.startswith("VENUE HALTED"):
        return "VENUE_HALT"
    if err.startswith("DRAWDOWN HALT"):
        return "DRAWDOWN_HALT"
    if err.startswith("LOSING STREAK HALT"):
        return "LOSING_STREAK_HALT"
    if "forbids opening" in err:
        return "LEVEL_SHUT"
    if err.startswith("ingest over budget"):
        return "INGEST_SLOW"
    if err.startswith("VENUE FILL"):
        return "VENUE_FILL"
    if err.startswith("discovery skipped"):
        return "DISCOVERY_SKIPPED"
    if err.startswith("VENUE MISMATCH"):
        return "VENUE_MISMATCH"
    if err.startswith(("NO STANDING SELL", "EXIT NOT SENT", "EXIT NOT FILLING")):
        return "EXIT_BLOCKED"
    if err.startswith("signal desk crashed"):
        return "STAGE_ERROR"
    if ": " in err and err.split(":", 1)[0].strip() in (
        "news",
        "chain",
        "exits",
        "propose",
        "marks",
        "reconcile",
        "discovery",
    ):
        return "STAGE_ERROR"
    return "NO_CANDIDATE"
    # --- end frozen copy ---


def refusals_match(old_err: str, new_err: str) -> bool:
    """Are two arms' raw refusal strings the *same kind* of refusal?

    **Never** plain string equality. Refusal wording has drifted across
    SHAs (§6.2: "Refusal taxonomy has drifted across SHAs, and comparing
    the arm-specific labels would report a relabelling as a behaviour
    change"); the correct comparison is on `classify_refusal`'s code.
    `test_a_refusal_was_compared_by_its_arm_specific_label` is the guard.
    """
    return classify_refusal(old_err) == classify_refusal(new_err)


# ---------------------------------------------------------------------------
# §6.3: the diff
# ---------------------------------------------------------------------------


def _candidate_key(candidate: Mapping[str, Any]) -> tuple[str, int, float]:
    """occ, qty, limit rounded to the cent (§6.3: "priced-candidate set
    (occ, qty, limit +/-$0.01)")."""
    return (
        str(candidate.get("occ")),
        int(candidate.get("qty", 0)),
        round(float(candidate.get("limit", 0.0)), 2),
    )


def _candidate_set(record: Mapping[str, Any]) -> frozenset[tuple[str, int, float]]:
    return frozenset(_candidate_key(c) for c in record.get("priced_candidates", ()))


def _allowed_flags(record: Mapping[str, Any]) -> frozenset[tuple[str, bool]]:
    return frozenset(
        (str(c.get("occ")), bool(c.get("allowed")))
        for c in record.get("priced_candidates", ())
    )


def _orders_set(record: Mapping[str, Any]) -> frozenset[tuple[Any, ...]]:
    return frozenset(
        (o.get("occ"), o.get("side"), o.get("qty"), round(float(o.get("limit", 0.0)), 2))
        for o in record.get("orders", ())
    )


def _cycle_diff_kind(old: Mapping[str, Any], new: Mapping[str, Any]) -> str | None:
    """The first respect in which `old` and `new` differ, in the order
    §6.3 lists them, or `None` if they match on every one."""
    if old.get("level") != new.get("level"):
        return "level"
    if _candidate_set(old) != _candidate_set(new):
        return "candidates"
    if _allowed_flags(old) != _allowed_flags(new):
        return "allowed_flags"
    if _orders_set(old) != _orders_set(new):
        return "orders"
    return None


@dataclass(frozen=True, slots=True)
class Attribution:
    """§6.4's answer for one divergence: who or what caused it.

    `source` is one of `"static"`, `"dynamic"`, `"contradicted"`,
    `"path_dependent"` or `"unattributed"` -- see `attribute_divergence`.
    """

    label: str | None
    commit_sha: str | None
    source: str
    note: str = ""


@dataclass(frozen=True, slots=True)
class Divergence:
    """One entry of §6.3's divergence table.

    `path_dependent` is set once the two arms' own recorded books have
    already diverged by this cycle (an earlier `inputs_digest` mismatch):
    "every later difference [is] tagged `path_dependent` once the books
    differ. It is never attributed to code on its own" (§6.3). See
    `attribute_divergence` for where that rule is enforced.
    """

    at: dt.datetime
    kind: str
    old_value: Any
    new_value: Any
    old_inputs_digest: str | None
    new_inputs_digest: str | None
    path_dependent: bool
    attribution: Attribution | None = None


def find_first_divergence(
    old_cycles: Sequence[Mapping[str, Any]], new_cycles: Sequence[Mapping[str, Any]]
) -> Divergence | None:
    """§6.3: "The first divergence: the first cycle whose level,
    priced-candidate set..., allowed flags or orders differ, with both
    arms' inputs digest and state." Cycles are paired by `at` (§6.3:
    "Cycles are paired by stamp"); a stamp only one arm has is not a
    divergence this function reports (nothing to compare it against).
    """
    new_by_at = {c["at"]: c for c in new_cycles}
    for old in old_cycles:
        new = new_by_at.get(old["at"])
        if new is None:
            continue
        kind = _cycle_diff_kind(old, new)
        if kind is not None:
            return Divergence(
                at=old["at"],
                kind=kind,
                old_value=old.get(kind if kind != "allowed_flags" else "priced_candidates"),
                new_value=new.get(kind if kind != "allowed_flags" else "priced_candidates"),
                old_inputs_digest=old.get("inputs_digest"),
                new_inputs_digest=new.get("inputs_digest"),
                path_dependent=False,
            )
    return None


def build_divergence_table(
    old_cycles: Sequence[Mapping[str, Any]], new_cycles: Sequence[Mapping[str, Any]]
) -> list[Divergence]:
    """§6.3's full divergence table: every paired-by-stamp cycle that
    differs, in stamp order, with `path_dependent` set on every entry from
    the first *book* divergence (an `inputs_digest` mismatch) onward.

    A difference also present when both arms run the same SHA would be a
    harness defect (§6.3: caught by V9 and the self-diff, group G5's job,
    not this function's).
    """
    new_by_at = {c["at"]: c for c in new_cycles}
    table: list[Divergence] = []
    books_diverged = False
    for old in sorted(old_cycles, key=lambda c: c["at"]):
        new = new_by_at.get(old["at"])
        if new is None:
            continue
        old_digest = old.get("inputs_digest")
        new_digest = new.get("inputs_digest")
        kind = _cycle_diff_kind(old, new)
        if kind is not None:
            # `path_dependent` reflects whether the books had *already*
            # diverged on some earlier, strictly-prior cycle -- the cycle
            # that first introduces the book split is the origin of the
            # path dependency, not a symptom of it, so it is recorded
            # against `books_diverged`'s value from before this iteration
            # updates it below (§6.3: "every LATER difference... tagged").
            table.append(
                Divergence(
                    at=old["at"],
                    kind=kind,
                    old_value=old.get(kind if kind != "allowed_flags" else "priced_candidates"),
                    new_value=new.get(kind if kind != "allowed_flags" else "priced_candidates"),
                    old_inputs_digest=old_digest,
                    new_inputs_digest=new_digest,
                    path_dependent=books_diverged,
                )
            )
        if old_digest is not None and new_digest is not None and old_digest != new_digest:
            books_diverged = True
    return table


def totals_by_code(
    cycles: Sequence[Mapping[str, Any]],
    *,
    code_of: Callable[[str], str] = classify_refusal,
) -> dict[str, int]:
    """Totals of every error string across `cycles`, run through
    `code_of` (default: `classify_refusal`) -- never counted by the raw
    string, for the same reason `refusals_match` gives.
    """
    counts: Counter[str] = Counter()
    for cycle in cycles:
        for err in cycle.get("errors", ()):
            counts[code_of(err)] += 1
    return dict(counts)


def totals_by_proposer(cycles: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """§6.3: "Totals: per arm, per R-code, per classifier code and per
    proposer." A candidate's proposer tag is read from its own `meta`
    (§6.1: "proposer tag from `meta`")."""
    counts: Counter[str] = Counter()
    for cycle in cycles:
        for candidate in cycle.get("priced_candidates", ()):
            tag = candidate.get("proposer") or (candidate.get("meta") or {}).get("proposer")
            if tag is not None:
                counts[str(tag)] += 1
    return dict(counts)


def totals_by_rule_code(cycles: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """§6.2: "Risk refusals: counted by `RiskDecision.failures[].rule`,
    R1-R18, identical in every SHA checked (F11)." No translation needed
    -- unlike the free-text classifier, the rule codes themselves are
    stable across every SHA the design measured, so they are counted as
    the arm reported them.
    """
    counts: Counter[str] = Counter()
    for cycle in cycles:
        for candidate in cycle.get("priced_candidates", ()):
            for rule, _detail in candidate.get("failures", ()):
                counts[str(rule)] += 1
    return dict(counts)


# ---------------------------------------------------------------------------
# §6.4: attribution
# ---------------------------------------------------------------------------

GitLogSearch = Callable[[str], Sequence[str]]
"""Given a message stem or config key, returns every commit SHA `git log
-S'<stem>' --first-parent OLD..NEW` found, oldest first. Injected rather
than hard-coded to a real `git` call, so every function below is testable
without a real repository (`make_git_log_search` is the real one)."""


_LEDGER_LINE_RE = re.compile(
    r"\b([0-9a-f]{7,40})\b[^\n]{0,200}?Merge fix\s+([^\n`:]+)", re.IGNORECASE
)
"""Format inferred from `docs/audit/MERGE-LEDGER.md`'s recent commit
titles ("Merge fix <label>: ...") -- that file is not present in this
worktree to check against directly (§10-style "not verified by me"), so
this parser is intentionally permissive: any line naming a commit SHA
followed, within 200 characters, by "Merge fix <label>" is read as one
ledger entry. Whoever wires this to the real file should re-check the
format against it before trusting a production attribution."""


def parse_merge_ledger(text: str) -> dict[str, str]:
    """Map commit SHA -> its "Merge fix <label>", from `text` (the ledger
    file's own contents). See `_LEDGER_LINE_RE`'s docstring for the format
    this assumes."""
    return {sha: label.strip() for sha, label in _LEDGER_LINE_RE.findall(text)}


def load_merge_ledger(path: Path) -> dict[str, str]:
    return parse_merge_ledger(Path(path).read_text())


def _default_run(args: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, check=True)


def make_git_log_search(
    *,
    repo_root: Path,
    old_sha: str,
    new_sha: str,
    run: Callable[[Sequence[str]], Any] = _default_run,
) -> GitLogSearch:
    """The real `GitLogSearch`: `git log -S'<stem>' --first-parent
    old_sha..new_sha`, oldest match first (§6.4).

    `run` is injectable (default `subprocess.run`) so tests never shell out
    to a real `git` -- exactly the pattern `isolation.py`'s network guard
    and `orchestrate.py`'s export functions already use for the same
    reason.
    """

    def _search(stem: str) -> list[str]:
        result = run(
            [
                "git",
                "-C",
                str(repo_root),
                "log",
                f"-S{stem}",
                "--first-parent",
                "--pretty=format:%H",
                f"{old_sha}..{new_sha}",
            ]
        )
        text = getattr(result, "stdout", result)
        if isinstance(text, bytes):
            text = text.decode()
        shas = [line.strip() for line in text.splitlines() if line.strip()]
        return list(reversed(shas))  # git gives newest-first; we want oldest-first

    return _search


def attribute_static(
    stem: str,
    *,
    merge_ledger: Mapping[str, str],
    git_log_search: GitLogSearch,
) -> Attribution:
    """§6.4 "Static": search for `stem`, map the *oldest* commit that
    introduced it (the one that first merged the fix, not a later commit
    that merely touched the same line again) through `merge_ledger`."""
    shas = list(git_log_search(stem))
    if not shas:
        return Attribution(
            label=None, commit_sha=None, source="unattributed",
            note=f"no commit in range introduced {stem!r}",
        )
    origin_sha = shas[0]
    label = merge_ledger.get(origin_sha)
    if label is None:
        return Attribution(
            label=None, commit_sha=origin_sha, source="unattributed",
            note="commit not found in MERGE-LEDGER.md (pre-audit commit)",
        )
    return Attribution(label=label, commit_sha=origin_sha, source="static")


def bisect_first_reproducing(
    shas_oldest_to_newest: Sequence[str],
    reproduces: Callable[[str], bool],
) -> str | None:
    """§6.4 "Dynamic": "a bisection over first-parent merges... The first
    SHA that reproduces NEW's behaviour at that cycle is the answer."

    Assumes `reproduces` is monotonic over `shas_oldest_to_newest` (once
    true for some SHA it stays true for every later one) -- the standard
    bisection precondition; a caller whose behaviour flips back and forth
    should not use plain bisection at all, and this function makes no
    attempt to detect that case (it would silently return whichever answer
    the last comparison happened to land on).

    `None` if it never reproduces even at the newest SHA in the list.
    """
    if not shas_oldest_to_newest:
        return None
    lo, hi = 0, len(shas_oldest_to_newest) - 1
    if not reproduces(shas_oldest_to_newest[hi]):
        return None
    while lo < hi:
        mid = (lo + hi) // 2
        if reproduces(shas_oldest_to_newest[mid]):
            hi = mid
        else:
            lo = mid + 1
    return shas_oldest_to_newest[lo]


def attribute_divergence(
    divergence: Divergence,
    *,
    stem: str,
    merge_ledger: Mapping[str, str],
    git_log_search: GitLogSearch,
    dynamic_sha: str | None = None,
) -> Divergence:
    """Attribute one divergence-table entry to a merged fix -- unless it is
    `path_dependent`, in which case it is **never** attributed to code on
    its own (§6.3, verbatim). `test_a_path_dependent_difference_was_
    attributed_to_code` is the guard: once the two arms' books have
    already diverged, any later difference between them could be an
    artefact of that book gap rather than of any code change, so this
    function refuses to name a commit for it at all.
    """
    if divergence.path_dependent:
        return replace(
            divergence,
            attribution=Attribution(
                label=None,
                commit_sha=None,
                source="path_dependent",
                note=(
                    "difference occurs after the two arms' recorded books "
                    "already diverged; never attributed to code on its own (§6.3)"
                ),
            ),
        )

    static = attribute_static(stem, merge_ledger=merge_ledger, git_log_search=git_log_search)
    if dynamic_sha is not None and dynamic_sha != static.commit_sha:
        contradicted = replace(
            static,
            source="contradicted",
            note=(
                f"static search found {static.commit_sha!r}; bisection found "
                f"{dynamic_sha!r} instead (§6.4: reported as contradicted)"
            ),
        )
        return replace(divergence, attribution=contradicted)
    return replace(divergence, attribution=static)


# ---------------------------------------------------------------------------
# §5 rule 7 / §6: mixed-source trips are never published as a finding
# ---------------------------------------------------------------------------


def is_publishable(round_trip: Any) -> bool:
    """`PUBLISHABLE_PRICE` (design, `fill_oracle.ReplayFill.mixed_sources`'s
    own docstring: "the caller (group G4's `compare.py`, `PUBLISHABLE_
    PRICE`) must never publish it as a finding").

    Duck-typed on purpose (`.mixed_sources` attribute or mapping key) so
    this module never needs to import `report.RoundTrip` -- keeping the
    one-directional dependency (`report.py` imports `compare.py`, never
    the reverse) that avoids a cycle between the two.
    """
    mixed = getattr(round_trip, "mixed_sources", None)
    if mixed is None and isinstance(round_trip, Mapping):
        mixed = round_trip.get("mixed_sources", False)
    return not bool(mixed)


def publishable_round_trips(round_trips: Sequence[Any]) -> list[Any]:
    """§5 rule 7: "a mixed-source trip is never published as a finding."

    This filters only the *findings* list a report highlights -- the trip
    is still priced and still counted everywhere else (session totals,
    realised P&L): "The oracle never drops data" applies here too. Only
    the reader who would otherwise mistake a mixed-source trip for a
    same-source one is protected.
    """
    return [rt for rt in round_trips if is_publishable(rt)]


def pair_round_trips_by_symbol(
    old_trips: Sequence[Any], new_trips: Sequence[Any]
) -> tuple[list[tuple[Any, Any]], list[Any], list[Any]]:
    """A conservative OLD-vs-NEW trip pairing for §6.5's paired statistic:
    match one OLD trip to one NEW trip on the same `occ_symbol`, in entry
    order, for as many as both sides have; anything left over (a symbol
    only one arm traded, or traded a different number of times) is
    reported unmatched rather than guessed at.

    This is deliberately simple, not a claim that two trips on the same
    contract are "the same decision" -- a real cross-arm decision trace
    belongs to the divergence table's own first-divergence attribution
    (§6.3), which is a stronger and more specific claim than a same-symbol
    trip count ever is. Returns `(pairs, unmatched_old, unmatched_new)`.
    """

    def _by_symbol(trips: Sequence[Any]) -> dict[str, list[Any]]:
        buckets: dict[str, list[Any]] = {}
        for t in trips:
            buckets.setdefault(t.occ_symbol, []).append(t)
        for bucket in buckets.values():
            bucket.sort(key=lambda t: t.entry_at)
        return buckets

    old_by_symbol = _by_symbol(old_trips)
    new_by_symbol = _by_symbol(new_trips)

    pairs: list[tuple[Any, Any]] = []
    unmatched_old: list[Any] = []
    unmatched_new: list[Any] = []

    for symbol in sorted(set(old_by_symbol) | set(new_by_symbol)):
        olds = old_by_symbol.get(symbol, [])
        news = new_by_symbol.get(symbol, [])
        matched = min(len(olds), len(news))
        pairs.extend(zip(olds[:matched], news[:matched], strict=True))
        unmatched_old.extend(olds[matched:])
        unmatched_new.extend(news[matched:])

    return pairs, unmatched_old, unmatched_new
