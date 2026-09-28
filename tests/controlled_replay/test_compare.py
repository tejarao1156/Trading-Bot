"""Group G4 (§8) of docs/audit/DESIGN-controlled-replay.md:
`research/controlled_replay/compare.py` -- the classifier, the diff, and
attribution.

The two mistake-named regression tests this module's own docstrings point
at (`test_a_refusal_was_compared_by_its_arm_specific_label`,
`test_a_path_dependent_difference_was_attributed_to_code`,
`test_a_mixed_source_session_was_published_as_a_finding`) live in their own
files under `tests/`, matching this repository's convention; this file
covers the rest of the module's mechanics.
"""

from __future__ import annotations

import datetime as dt

import pytest

from research.controlled_replay import compare as m

UTC = dt.UTC


def _cycle(at, *, level="L4", candidates=(), orders=(), errors=(), digest="d1"):
    return {
        "at": at,
        "level": level,
        "priced_candidates": list(candidates),
        "orders": list(orders),
        "errors": list(errors),
        "inputs_digest": digest,
    }


AT1 = dt.datetime(2026, 9, 21, 9, 30, tzinfo=UTC)
AT2 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
AT3 = dt.datetime(2026, 9, 21, 9, 32, tzinfo=UTC)


# ---------------------------------------------------------------------------
# §6.2 classifier
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "err,code",
    [
        ("VENUE HALTED: webull disconnected", "VENUE_HALT"),
        ("DRAWDOWN HALT: -6.2%", "DRAWDOWN_HALT"),
        ("LOSING STREAK HALT: 4 losses", "LOSING_STREAK_HALT"),
        ("level L2 forbids opening", "LEVEL_SHUT"),
        ("ingest over budget: 21.3s", "INGEST_SLOW"),
        ("VENUE FILL: reconciled 1 contract", "VENUE_FILL"),
        ("discovery skipped: budget exhausted", "DISCOVERY_SKIPPED"),
        ("VENUE MISMATCH: book says 2, venue says 0", "VENUE_MISMATCH"),
        ("NO STANDING SELL: no resting order", "EXIT_BLOCKED"),
        ("EXIT NOT SENT: broker rejected", "EXIT_BLOCKED"),
        ("signal desk crashed: KeyError", "STAGE_ERROR"),
        ("news: feed timeout", "STAGE_ERROR"),
        ("nothing in the universe was worth buying", "NO_CANDIDATE"),
        ("proposer fired 3m ago, holding", "DRIVE_HOLD"),
        ("drive is the same signal as last cycle", "DRIVE_HOLD"),
        ("drive is inside the ±0.30% threshold", "DRIVE_BELOW"),
    ],
)
def test_classify_refusal_matches_the_frozen_copy_of_app_refusal_code(err, code):
    assert m.classify_refusal(err) == code


def test_classify_refusal_rejects_a_non_string():
    with pytest.raises(TypeError):
        m.classify_refusal(12345)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# §6.3 diff
# ---------------------------------------------------------------------------


def test_find_first_divergence_reports_a_level_difference():
    old = [_cycle(AT1, level="L4"), _cycle(AT2, level="L4")]
    new = [_cycle(AT1, level="L4"), _cycle(AT2, level="L3")]
    d = m.find_first_divergence(old, new)
    assert d is not None
    assert d.at == AT2
    assert d.kind == "level"


def test_find_first_divergence_is_none_when_nothing_differs():
    old = [_cycle(AT1), _cycle(AT2)]
    new = [_cycle(AT1), _cycle(AT2)]
    assert m.find_first_divergence(old, new) is None


def test_find_first_divergence_ignores_a_stamp_only_one_arm_has():
    old = [_cycle(AT1, level="L4"), _cycle(AT3, level="L2")]
    new = [_cycle(AT1, level="L4")]  # AT3 has no NEW counterpart to pair against
    assert m.find_first_divergence(old, new) is None


def test_find_first_divergence_compares_candidates_not_just_level():
    cand_old = [{"occ": "X", "qty": 1, "limit": 1.415, "allowed": True}]
    cand_new = [{"occ": "X", "qty": 2, "limit": 1.415, "allowed": True}]
    old = [_cycle(AT1, candidates=cand_old)]
    new = [_cycle(AT1, candidates=cand_new)]
    d = m.find_first_divergence(old, new)
    assert d is not None
    assert d.kind == "candidates"


def test_find_first_divergence_rounds_limit_to_the_cent():
    cand_old = [{"occ": "X", "qty": 1, "limit": 1.409999, "allowed": True}]
    cand_new = [{"occ": "X", "qty": 1, "limit": 1.410001, "allowed": True}]
    old = [_cycle(AT1, candidates=cand_old)]
    new = [_cycle(AT1, candidates=cand_new)]
    assert m.find_first_divergence(old, new) is None


def test_build_divergence_table_tags_path_dependent_once_books_diverge():
    old = [
        _cycle(AT1, level="L4", digest="same"),
        _cycle(AT2, level="L4", digest="d-old"),  # books diverge here
        _cycle(AT3, level="L3", digest="d-old-2"),  # difference AFTER the split
    ]
    new = [
        _cycle(AT1, level="L4", digest="same"),
        _cycle(AT2, level="L3", digest="d-new"),  # first behavioural + book difference
        _cycle(AT3, level="L4", digest="d-new-2"),
    ]
    table = m.build_divergence_table(old, new)
    assert [d.at for d in table] == [AT2, AT3]
    assert table[0].path_dependent is False
    assert table[1].path_dependent is True


def test_totals_by_code_counts_by_classifier_not_raw_string():
    cycles = [
        _cycle(AT1, errors=["ingest over budget: 21s"]),
        _cycle(AT2, errors=["ingest over budget (chain, 30s)"]),
    ]
    assert m.totals_by_code(cycles) == {"INGEST_SLOW": 2}


def test_totals_by_rule_code_counts_r_codes_from_failures():
    cycles = [
        _cycle(AT1, candidates=[{"occ": "X", "failures": [("R9", "quote too old"), ("R2", "size")]}]),
    ]
    assert m.totals_by_rule_code(cycles) == {"R9": 1, "R2": 1}


def test_totals_by_proposer_reads_the_meta_tag():
    cycles = [
        _cycle(AT1, candidates=[{"occ": "X", "proposer": "opening_drive"}]),
        _cycle(AT2, candidates=[{"occ": "Y", "meta": {"proposer": "mean_reversion"}}]),
    ]
    assert m.totals_by_proposer(cycles) == {"opening_drive": 1, "mean_reversion": 1}


# ---------------------------------------------------------------------------
# §6.4 attribution
# ---------------------------------------------------------------------------


def test_parse_merge_ledger_reads_sha_to_label():
    text = (
        "1b54d98 Merge fix VAL-1: verified safe by an independent verifier\n"
        "162b8bf Merge fix REST3-17: heartbeat codes counted per bucket\n"
    )
    ledger = m.parse_merge_ledger(text)
    assert ledger["1b54d98"] == "VAL-1"
    assert ledger["162b8bf"] == "REST3-17"


def test_attribute_static_maps_the_oldest_matching_commit():
    sha_old, sha_new = "aaa1111", "bbb2222"
    result = m.attribute_static(
        "R16", merge_ledger={sha_old: "REST3-1"}, git_log_search=lambda _s: [sha_old, sha_new]
    )
    assert result.source == "static"
    assert result.commit_sha == sha_old
    assert result.label == "REST3-1"


def test_attribute_static_is_unattributed_when_nothing_is_found():
    result = m.attribute_static("R16", merge_ledger={}, git_log_search=lambda _s: [])
    assert result.source == "unattributed"
    assert result.commit_sha is None


def test_attribute_static_is_unattributed_for_a_pre_audit_commit():
    result = m.attribute_static("R16", merge_ledger={}, git_log_search=lambda _s: ["deadbeef"])
    assert result.source == "unattributed"
    assert result.commit_sha == "deadbeef"


def test_bisect_first_reproducing_finds_the_first_true():
    shas = ["s0", "s1", "s2", "s3", "s4"]
    reproduces = {"s0": False, "s1": False, "s2": True, "s3": True, "s4": True}.__getitem__
    assert m.bisect_first_reproducing(shas, reproduces) == "s2"


def test_bisect_first_reproducing_is_none_when_it_never_reproduces():
    shas = ["s0", "s1"]
    assert m.bisect_first_reproducing(shas, lambda _s: False) is None


def test_attribute_divergence_reports_contradicted_when_bisection_disagrees():
    from research.controlled_replay.compare import Divergence

    d = Divergence(
        at=AT1, kind="level", old_value="L3", new_value="L4",
        old_inputs_digest="same", new_inputs_digest="same", path_dependent=False,
    )
    static_sha, dynamic_sha = "static-sha", "dynamic-sha"
    result = m.attribute_divergence(
        d, stem="R16", merge_ledger={static_sha: "REST3-1", dynamic_sha: "REST3-9"},
        git_log_search=lambda _s: [static_sha], dynamic_sha=dynamic_sha,
    )
    assert result.attribution.source == "contradicted"
