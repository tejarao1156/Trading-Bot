"""The cross-check asked a source it had already asked, and got refused by itself.

**The defect, measured on the live bot at 2026-09-19 00:18 ET.** ``/api/blockers``
reported, in one cycle::

    cboe_delayed: 4958 contracts, 93% two-sided, 73 tradeable, quality 52%
    nasdaq_chain: 2293 contracts, 100% two-sided, 73 tradeable, quality 64%
    yahoo_chain:  not asked (not due yet)

    data: "using nasdaq_chain at 64% quality (below the quality bar, used anyway)"

``ChainSelection.summary`` appends ``"; {agreement.describe()}"`` whenever an
agreement exists -- even an expired one, which says so in words. There is no
such clause, so ``selection.agreement`` was ``None`` while **both sources had
answered in that very cycle**.

Not a one-off. ``nasdaq_chain`` has won **410 of the last 410 cycles** (the
whole life of the running process, 1h47m) and the panel carried no agreement
clause on any of them. The store's 6,058 snapshots split 5,318 Nasdaq to 740
Cboe, and on every Nasdaq cycle -- 88% of the record -- the cross-check's first
partner is the source the same cycle asked first, so it cannot happen at all.

The reason is a collision between two correct behaviours:

1. ``ChainRouter.fetch`` asks every source in turn and keeps only the winner.
   The loser's snapshot -- a whole parsed book from an independent vendor,
   fetched seconds ago -- is dropped on the floor.
2. ``ChainRouter._cross_check`` then asks that same loser again, and
   ``Fetcher`` politely refuses: ``cboe_delayed`` declares
   ``min_interval_s=60`` and the cycle is 60 seconds, so the slot claimed at
   step 1 has not come round again. ``_claim_slot`` returns ``None``,
   ``fetch_chain`` raises ``SourceNotDue``, and ``_cross_check`` swallows it.

Neither half is wrong on its own. The consequence is: ``assess_data``'s
agreement term sits on its single-source default of 0.85 forever, which is
0.20 x 0.15 = **0.030 off a data score that multiplies every rating** and must
clear 0.75 to act. On the fixture below it is exactly that: 0.894 alone, 0.924
cross-checked.

**What was actually broken, and it is in the fetch layer.** ``_claim_slot``'s
own docstring already states the contract::

    A polite client that is not yet due **skips the request**; anything above
    the threshold is skipped and the caller replays what that source last
    returned, exactly as it already does for a 304.

That was true of the news path, which keeps its parsed items in ``_LAST_ITEMS``,
and false of the chain path: ``Fetcher.get`` threw the cached body away on a
not-due skip and handed back ``None``, so no caller *could* replay. The standing
rule says the same thing twice -- "honour a crawl delay by not asking, never by
waiting: skip the source and replay what it last returned", and "a conditional
request that returns 304 means unchanged, not empty".

Replaying costs the host nothing, adds no request, and re-parses the held body
at a measured 63 ms for Cboe's whole 2.1 MB / 4,720-contract book. It does not
make stale data look fresh: ``ingest_ts`` is *now*, ``snapshot_ts`` is the
payload's own stamp, so ``data_age_s`` grows every cycle a body is replayed and
the staleness gates bind on it exactly as they would on a live fetch.
"""


from tbot.data.chain import ChainSnapshot

# --------------------------------------------------------------- the replay mark
# The fetch-layer replay tests (and the fixture and helper that served them) went
# with `fetch_chain` in the Webull-only sweep (WO-B, design section 6.1). What is
# kept below is the router's and the health loop's treatment of a `replayed`
# book, which the field still exists to carry.


def test_a_replayed_book_does_not_earn_the_source_a_health_record():
    """The replay fix said it in words and the plumbing did not carry it.

    `fetch_chain`'s not-due branch states plainly: *"Health is deliberately
    untouched on this path: a skipped host must not acquire a history, success
    or failure, for a request nobody sent."* But the replayed snapshot arrived
    at the router indistinguishable from a fetched one, so `ChainAttempt.ok`
    was True and `Application.get_chain` recorded a health SUCCESS — giving a
    host a healthy history for a request nobody sent.

    "A 200 response is not health", and a replay is not even a 200.
    """
    import dataclasses

    from tbot.data.chain_router import ChainAttempt

    assert "replayed" in {f.name for f in dataclasses.fields(ChainAttempt)}, (
        "ChainAttempt cannot express that a body was replayed")


def test_the_health_loop_treats_a_replay_like_a_skip():
    """Checked structurally: the guard that skips health must name `replayed`
    alongside `skipped`, or a replay silently becomes a success again."""
    import ast
    import pathlib

    src = pathlib.Path("src/tbot/app.py").read_text()
    tree = ast.parse(src)
    guards = [ast.unparse(n.test) for n in ast.walk(tree)
              if isinstance(n, ast.If) and "attempt.skipped" in ast.unparse(n.test)]
    assert guards, "the health loop no longer skips un-asked sources at all"
    assert any("replayed" in g for g in guards), (
        f"the health guard is {guards}; a replayed book will be recorded as a "
        "healthy answer")


def test_a_replayed_snapshot_is_marked_at_the_fetch_layer():
    """End of the chain: the mark has to start where the replay happens."""
    import dataclasses


    field = {f.name: f for f in dataclasses.fields(ChainSnapshot)}.get("replayed")
    assert field is not None, "a replayed book cannot be distinguished at all"
    assert field.default is False, (
        "the default must be False: a freshly fetched book is not a replay, and "
        "defaulting the other way would silence health for every source")
