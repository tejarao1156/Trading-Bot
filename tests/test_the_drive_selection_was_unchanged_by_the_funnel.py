"""Explaining a refusal must not change what is bought.

The funnel that names the stage which emptied the drive's selection was built by turning the
selection's ten inline ``continue`` tests into named pure functions (``DriveFilter``) that the
selection and the funnel both ask. That is a refactor of the money path's pick, and the only
acceptable result of it is that the pick is the pick it was.

``fixtures/no_contract_funnel_golden_43f05cf.json`` holds what ``select_contract`` returned at
base_tsla commit 43f05cf -- the commit BEFORE the refactor -- for 1,200 books: fifteen recorded
chains, calls and puts, ten variants, with and without a budget, priced at the recorded ask and
ten cents above it. For each: the contract picked, how many contracts it asked ``offered``
about, and a digest of their order. This file passes at 43f05cf itself, which is the proof that
the fixture is the old behaviour and not a description of the new one.
"""
from __future__ import annotations

import hashlib
import json

from tbot.shadow_learning.compute.opening_drive import select_contract
from tests._recorded_drive_chains import GOLDEN, scenarios, select_kwargs


def test_a_decision_changed_when_the_funnel_was_added():
    """``select_contract`` returns what it returned at 43f05cf, on every recorded chain.

    The second and third numbers matter as much as the first: the refusal sentence is built
    from what ``offered`` was asked, so a selection that priced a contract it used to refuse
    early would change a sentence without changing a pick.

    Mutations that fail it: evaluate more than the first refusal in the selection loop
    (``limit=2``: ``offered`` is asked of refused contracts), or move any comparison.
    """
    golden = json.loads(GOLDEN.read_text())["scenarios"]
    assert len(golden) == 1200
    assert sum(1 for v in golden.values() if v[0]) >= 300, "the golden holds few picks"
    differ = []
    n_picks = 0
    n = 0
    for s in scenarios():
        seen: list[str] = []
        fn = None
        if s.offer is not None:
            def fn(q, seen=seen, offer=s.offer):
                seen.append(q.occ_symbol)
                return offer(q)
        got = select_contract(s.rec.snapshot, s.reading, **select_kwargs(s, offered=fn))
        digest = hashlib.sha1("|".join(seen).encode()).hexdigest()[:12]
        now = [got.occ_symbol if got else None, len(seen), digest]
        n += 1
        n_picks += got is not None
        if golden[s.key] != now:
            differ.append((s.key, golden[s.key], now))
    assert n == 1200
    assert not differ, f"{len(differ)} of 1200 selections changed: {differ[:3]}"
    assert n_picks == sum(1 for v in golden.values() if v[0])
