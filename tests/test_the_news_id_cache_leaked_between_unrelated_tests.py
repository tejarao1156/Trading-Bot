"""A process-lifetime cache in `tbot.data.news` leaked between unrelated tests.

**The mistake.** `_FIRST_SEEN_BY_NEWS_ID` and `_CLUSTER_ID_BY_NEWS_ID` are
process-global by design -- see their docstrings in `tbot.data.news` --
explicitly modelled on `_LEARNED_RELIABILITY`, which `tests/conftest.py`'s
`_reset_learned_state` resets between every test. The two new caches had no
matching conftest-level fixture on REST3-7's first pass: only
`tests/test_a_story_reseeded_or_restamped_each_cycle.py` cleared them, and
only for its own tests. The reviewer reproduced the leak directly: a news_id
reused across two unrelated tests -- exactly the SEC EDGAR accession string
`tests/test_the_8k_route_has_never_executed.py` already reuses seven-plus
times as canonical fixture data -- corrupted the second test's score when
both ran in the same pytest process.

**Why this file has no local reset fixture of its own.** That would defeat
the point: this file exists to prove `tests/conftest.py`'s
`_reset_news_cluster_memory` is doing the isolating, not to re-implement it
locally the way the original test file did. Two tests below deliberately
reuse one news_id, in file-definition order (this suite runs with
``-p no:randomly``, which preserves it), and the second must not see
anything the first cached.
"""
import datetime as dt

from tbot.data.news import NewsItem, cluster_items

T0 = dt.datetime(2026, 9, 24, 18, 0, tzinfo=dt.UTC)
SHARED_NEWS_ID = "leak_probe:shared_id"

# Populated by the first test below so the second can assert it never
# inherits it. Module-level rather than a fixture, on purpose: a fixture here
# would itself be a second place doing the reset this file is testing for.
_cluster_ids_seen_by_the_first_test: list[str] = []


def _item(title: str, ts: dt.datetime, *, source: str = "cnbc") -> NewsItem:
    return NewsItem(news_id=SHARED_NEWS_ID, source=source, title=title,
                    published_ts=ts, origin_domain=f"{source}.com")


def test_a_first_test_seeds_the_process_caches_for_a_later_test_to_leak_into():
    """Runs first. Seeds both caches under a shared news_id, at a headline and
    instant a later, unrelated test must not see."""
    cluster = cluster_items(
        [_item("Tesla opens a new showroom in Berlin", T0)])[0]
    assert cluster.first_seen == T0, (
        "premise: this test's own item must set its own first_seen, or the "
        "test after it proves nothing")
    _cluster_ids_seen_by_the_first_test.append(cluster.cluster_id)


def test_a_later_test_reusing_the_news_id_does_not_inherit_the_first_ones_state():
    """Runs second. A completely unrelated story reuses the same news_id at a
    later instant, still inside the 3-hour clustering window
    (`cluster_items`' default `window_s`). Without
    `tests/conftest.py`'s `_reset_news_cluster_memory`,
    `_protected_first_seen` would read the previous test's cached T0 and
    clamp this story's first_seen back to it, and `_resolve_cluster_id` would
    hand it the previous test's cluster_id too -- though the two stories
    share nothing but an accidentally-reused key.
    """
    assert _cluster_ids_seen_by_the_first_test, (
        "premise: the first test in this file must have run and recorded "
        "its cluster_id, or this test cannot check anything")
    later = T0 + dt.timedelta(minutes=45)
    # Tesla-relevant (`cluster_items` drops anything `_RELEVANCE` does not
    # match) but otherwise unrelated to the first test's showroom story --
    # the two share nothing but the accidentally-reused news_id.
    cluster = cluster_items(
        [_item("Tesla's Optimus robot unveils a new hand design", later)])[0]

    assert cluster.first_seen == later, (
        "the previous test's cached instant leaked into this one: "
        f"first_seen read {cluster.first_seen}, not this test's own {later}")
    assert cluster.cluster_id not in _cluster_ids_seen_by_the_first_test, (
        "this test's cluster reused the previous test's cluster_id, though "
        "the two stories share nothing but an accidentally-reused news_id")
