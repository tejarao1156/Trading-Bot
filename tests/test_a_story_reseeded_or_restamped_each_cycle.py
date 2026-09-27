"""Two ways `cluster_items` forgot what it had already seen.

`engine.tick` calls `cluster_items` fresh every cycle (`engine.py:1032`), and
every `NewsCluster` used to be rebuilt from nothing: nothing in
`tbot.data.news` remembered, across that call, when a story first arrived.
Two defects fell out of that, both found by BLIND-RUN-REST3 (survivors 28 and
29, unit ``data-feeds``) and both reproduced here before they are fixed.

**Restamped (data-feeds#5).** A feed that bumps an article's own
``published_ts`` on a later crawl -- a CMS "last updated" stamp, a republish
to the top of the feed -- moved ``NewsCluster.first_seen`` forward with it,
because ``first_seen`` read straight off ``published_ts``. ``score_cluster``
feeds that straight into ``D = 2 ** (-age / half_life)``, so a story that had
already been decaying for half an hour was scored as brand new the moment its
feed re-stamped it -- exactly backwards from what the recency term exists to
measure.

**Reseeded (data-feeds#4).** ``cluster_id`` used to be minted from whichever
item happened to start a cluster in THAT batch alone
(``f"{item.title_hash}-{int(item.published_ts.timestamp())}"``). A window
sliding an old member out, or a genuinely earlier item arriving late, changed
which item that was, so the same real story got a fresh id every cycle it
reseeded. ``news_store.py`` keys ``news_cluster`` on ``cluster_id`` with
``ON CONFLICT``, so a fresh id is not a merge -- it is a new row, and the
corroboration and score history the old row held is orphaned.

Both are fixed the same way: process-lifetime memory keyed on ``news_id``,
the one thing ``news_store.py`` already treats as this system's deterministic
natural key. See ``_FIRST_SEEN_BY_NEWS_ID`` and ``_CLUSTER_ID_BY_NEWS_ID`` in
``tbot.data.news``.
"""
import datetime as dt

import pytest

from tbot.data.news import (
    _CLUSTER_ID_BY_NEWS_ID,
    _FIRST_SEEN_BY_NEWS_ID,
    NewsItem,
    cluster_items,
)

T0 = dt.datetime(2026, 9, 24, 14, 0, tzinfo=dt.UTC)

# The same three-headline family `test_outlets_writing_different_headlines_
# still_cluster` (test_news.py) already proves clusters on similarity alone,
# reused here so clustering itself is not what is under test.
HEADLINE_X = "Tesla recalls 12,000 Model Y vehicles over suspension"
HEADLINE_Y = "Tesla is recalling 12,000 Model Y cars for suspension issue"
HEADLINE_Z = "Tesla issues Model Y suspension recall covering 12,000 vehicles"


@pytest.fixture(autouse=True)
def _empty_cross_cycle_memory():
    """Every test starts and ends with no story remembered from another test.

    `_FIRST_SEEN_BY_NEWS_ID` and `_CLUSTER_ID_BY_NEWS_ID` are process memory
    by design -- they exist to survive from one `cluster_items` call to the
    next within a single running bot -- but a test suite is many separate
    scenarios sharing one process, and this file is the one place a news_id
    is deliberately reused across calls to simulate a second cycle. Left
    uncleared, an earlier test's cached instant or id would leak into a
    later one's, exactly the leak this file's fixture is here to prevent
    (the same reasoning as `tests/conftest.py`'s `_reset_learned_state`).
    """
    _FIRST_SEEN_BY_NEWS_ID.clear()
    _CLUSTER_ID_BY_NEWS_ID.clear()
    yield
    _FIRST_SEEN_BY_NEWS_ID.clear()
    _CLUSTER_ID_BY_NEWS_ID.clear()


def _item(news_id, title, *, source="cnbc", ts=T0, origin=None) -> NewsItem:
    return NewsItem(news_id=news_id, source=source, title=title,
                    published_ts=ts, origin_domain=origin or f"{source}.com")


# ------------------------------------------------------------- restamped
def test_a_restamped_item_does_not_reset_its_own_decay_clock():
    """The mistake: a feed bumping published_ts made an old story look new."""
    cycle_1 = cluster_items([_item("cnbc:1", HEADLINE_X, ts=T0)])
    assert cycle_1[0].first_seen == T0

    # Cycle 2, 30 minutes later: the SAME article, the SAME news_id, but the
    # feed now reports a published_ts 30 minutes after the one it reported
    # the first time this process saw it -- a re-stamp, not a new story.
    restamped = _item("cnbc:1", HEADLINE_X, ts=T0 + dt.timedelta(minutes=30))
    cycle_2 = cluster_items([restamped])
    assert cycle_2[0].first_seen == T0, (
        f"a re-stamped item reset its own decay clock: first_seen moved from "
        f"{T0} to {cycle_2[0].first_seen}, so a 30-minute-old story was about "
        f"to be scored as though it had just broken")


def test_the_true_age_still_decays_after_a_restamp():
    """The consequence, through the real scorer: D must reflect real time."""
    from tbot.data.news import score_cluster

    cluster_items([_item("cnbc:1", HEADLINE_X, ts=T0)])
    restamped = _item("cnbc:1", HEADLINE_X, ts=T0 + dt.timedelta(minutes=30))
    cluster = cluster_items([restamped])[0]

    now = T0 + dt.timedelta(minutes=30)
    score = score_cluster(cluster, now, ceiling=1.0)
    # 30 real minutes have passed since T0, not zero, whatever the feed's
    # second-hand pubDate claims.
    assert score.d == pytest.approx(0.5 ** (30.0 / 360.0), abs=1e-6), (
        f"D = {score.d:.4f} was computed from the re-stamped instant, not "
        f"the 30 minutes that actually elapsed")


def test_a_forward_jump_past_the_clustering_window_is_accepted_not_frozen():
    """Requirement zero, the other direction: the guard must not over-trigger.

    A forward move bigger than the window this file already uses to decide
    whether two items are the same story is too large to be read as a
    same-story re-stamp. Freezing it anyway would mean a news_id could never
    again be treated as fresh news once seen, which is not what this fix is
    for and would silently suppress a real, later story.
    """
    cluster_items([_item("cnbc:1", HEADLINE_X, ts=T0)])
    later = T0 + dt.timedelta(hours=3, minutes=1)          # just past window_s
    cluster = cluster_items([_item("cnbc:1", HEADLINE_X, ts=later)])[0]
    assert cluster.first_seen == later, (
        "a forward move bigger than the clustering window was clamped to the "
        "old instant instead of accepted as a new observation")


def test_an_earlier_correction_is_not_overridden_by_a_stale_cache():
    """The direction that was already safe stays safe: an earlier, truer
    stamp for a news_id must still win over whatever was cached first."""
    cluster_items([_item("cnbc:1", HEADLINE_X, ts=T0)])
    earlier = T0 - dt.timedelta(minutes=5)
    cluster = cluster_items([_item("cnbc:1", HEADLINE_X, ts=earlier)])[0]
    assert cluster.first_seen == earlier


# --------------------------------------------------------------- reseeded
def test_the_same_story_keeps_its_cluster_id_when_a_different_item_seeds_it():
    """The mistake: the seed item, not the story, used to own the id."""
    x = _item("cnbc:x", HEADLINE_X, source="cnbc", ts=T0)
    y = _item("marketwatch:y", HEADLINE_Y, source="marketwatch",
              ts=T0 + dt.timedelta(minutes=25))
    cycle_1 = cluster_items([x, y])
    assert len(cycle_1) == 1, "the two headlines did not cluster; test says nothing"
    cluster_id_1 = cycle_1[0].cluster_id

    # Cycle 2: x has aged out of the window this poll returned (a slow
    # source, or the feed simply stopped carrying it); y reappears unchanged;
    # z is a genuinely earlier item joining for the first time. z, not x, is
    # now the earliest item present, so the old code would reseed from z.
    z = _item("electrek:z", HEADLINE_Z, source="electrek",
              ts=T0 - dt.timedelta(minutes=10))
    y_again = _item("marketwatch:y", HEADLINE_Y, source="marketwatch",
                    ts=T0 + dt.timedelta(minutes=25))
    cycle_2 = cluster_items([z, y_again])
    assert len(cycle_2) == 1, "the two headlines did not cluster; test says nothing"
    cluster_id_2 = cycle_2[0].cluster_id

    assert cluster_id_2 == cluster_id_1, (
        f"cluster_id changed from {cluster_id_1!r} to {cluster_id_2!r} when z "
        f"seeded the cluster instead of x, though y -- a member already known "
        f"from cycle 1 -- is present in both cycles")


def test_two_unrelated_stories_never_share_a_cluster_id():
    """The other direction: reuse must be earned by a shared member, never
    assumed. Two stories with no news_id in common must mint distinct ids."""
    first = cluster_items([_item("cnbc:1", HEADLINE_X, ts=T0)])[0]
    second = cluster_items([_item(
        "reuters_business:2", "Musk says Optimus production begins next quarter",
        source="reuters_business", ts=T0 + dt.timedelta(minutes=5))])[0]
    assert first.cluster_id != second.cluster_id
