"""A path-dependent difference must never be attributed to a merged fix.

Design §6.3: "The divergence table: every later difference, tagged
`path_dependent` once the books differ. **It is never attributed to code on
its own.**" Once the two arms' recorded books have already diverged (an
`inputs_digest` mismatch at an earlier cycle), any later difference between
them could be an artefact of that book gap rather than of any code change --
naming a commit for it would be a confident-sounding claim built on a
confound the harness itself introduced.
"""

from __future__ import annotations

import datetime as dt

from research.controlled_replay.compare import Divergence, attribute_divergence

AT = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=dt.UTC)


def _path_dependent_divergence() -> Divergence:
    return Divergence(
        at=AT,
        kind="orders",
        old_value=[{"occ": "TSLA260925C00400000", "side": "buy", "qty": 1, "limit": 1.4}],
        new_value=[],
        old_inputs_digest="digest-a",
        new_inputs_digest="digest-b",
        path_dependent=True,
    )


def test_a_path_dependent_difference_was_attributed_to_code():
    divergence = _path_dependent_divergence()

    result = attribute_divergence(
        divergence,
        stem="R16",
        merge_ledger={"deadbeef" * 5: "REST3-17"},
        # A search that WOULD find a real commit, to prove the function
        # itself refuses to use it -- not that the search happened to come
        # back empty.
        git_log_search=lambda _stem: ["deadbeef" * 5],
    )

    assert result.attribution is not None
    assert result.attribution.source == "path_dependent"
    assert result.attribution.commit_sha is None
    assert result.attribution.label is None


def test_a_non_path_dependent_difference_is_still_attributed():
    # The guard above must not turn into "nothing is ever attributed" --
    # the same call, with path_dependent=False, should use the static
    # search normally.
    divergence = Divergence(
        at=AT, kind="level", old_value="L3", new_value="L4",
        old_inputs_digest="same", new_inputs_digest="same", path_dependent=False,
    )
    sha = "cafef00d" * 5
    result = attribute_divergence(
        divergence, stem="R16", merge_ledger={sha: "REST3-17"},
        git_log_search=lambda _stem: [sha],
    )
    assert result.attribution is not None
    assert result.attribution.source == "static"
    assert result.attribution.commit_sha == sha
    assert result.attribution.label == "REST3-17"
