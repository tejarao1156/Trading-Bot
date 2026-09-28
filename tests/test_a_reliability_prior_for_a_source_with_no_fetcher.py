"""A weight is a promise too, and seven of them had nothing behind them.

`tests/test_a_tier_one_source_without_a_fetcher_is_an_advertisement.py` already
guards the strongest claim this module makes. This file guards the same defect
one level down, because the level down is where it was still living.

`SOURCE_RELIABILITY` is read by `learned_reliability`, multiplied into ``R``
and into every origin's contribution to ``C``, and surfaced to the operator. A
name in it with no spec in `data.sources.NEWS_SOURCES` is a source that cannot
arrive, priced as though it might.

Checked against the live store on 2026-09-20 -- 24,497 news items -- and **zero
rows from any of the seven**:

    x_syndication  0.70   alpaca_news    0.80   business_wire  0.85
    nasdaq_rss     0.65   gdelt          0.55   polymarket     0.50
    reddit         0.20

``x_syndication`` is the one that mattered. Half 1 of this work fetched
``cdn.syndication.twimg.com/robots.txt`` and got 26 bytes -- ``User-agent: *``
then ``Disallow: /`` -- so the fastest published route to a Musk post is closed
to this bot outright, and ``x.com``/``twitter.com`` carry the same catch-all
after their named-crawler groups. A 0.70 prior sitting in the table for it did
not read as an oversight. It read as a plan.
"""
from tbot.data.news import (
    AGGREGATOR_SOURCES,
    SOCIAL_SOURCES,
    SOURCE_RELIABILITY,
    SYMBOL_SPECIFIC_SOURCES,
    TIER1,
)
from tbot.data.sources import NEWS_SOURCES

SPECS = {spec.name for spec in NEWS_SOURCES}

# The seven removed on 2026-09-20, named so that putting one back has to be
# deliberate and has to come with a fetcher.
REMOVED = ("x_syndication", "alpaca_news", "business_wire", "nasdaq_rss",
           "gdelt", "polymarket", "reddit",
           # removed by the Webull-only sweep (WO-B, 2026-09-28): its spec was
           # disabled for read timeouts and went with the other Nasdaq sources
           "nasdaq_tsla")


def test_a_reliability_prior_for_a_source_with_no_fetcher():
    """The test that fails the build rather than asking anyone to remember."""
    orphans = sorted(set(SOURCE_RELIABILITY) - SPECS)
    assert not orphans, (
        f"{orphans} carry a reliability prior with no spec in NEWS_SOURCES. "
        f"The prior is multiplied into R and into C for every origin that "
        f"source delivers, so the score is quoting evidence that has no way "
        f"of arriving. Add the fetcher or drop the weight.")


def test_every_spec_has_a_prior_rather_than_the_unknown_default():
    """The other direction: a spec with no weight silently scores 0.30.

    `learned_reliability` falls back to 0.30 for a name it does not know, so a
    feed added without a prior is not "unrated" -- it is rated, quietly, at a
    number nobody chose.
    """
    unpriced = sorted(SPECS - set(SOURCE_RELIABILITY))
    assert not unpriced, (
        f"{unpriced} are fetched and have no prior, so each is scored at the "
        f"0.30 default for an unknown source without anyone deciding that")


def test_x_syndication_is_gone_and_must_not_return_without_permission():
    """Named after the source, because the reason is the source's terms.

    ``cdn.syndication.twimg.com/robots.txt``, 2026-09-20, in full:

        User-agent: *
        Disallow: /

    If X ever publishes terms that permit this, the weight comes back WITH a
    spec and the verbatim clause. Not before.
    """
    assert "x_syndication" not in SOURCE_RELIABILITY, (
        "x_syndication has a reliability prior again. Its host publishes a "
        "blanket disallow, so no fetcher can ever be added to back it.")
    assert "x_syndication" not in TIER1
    assert "x_syndication" not in SPECS


def test_the_removed_seven_are_gone_from_every_set_that_names_a_source():
    """A name can be orphaned in four places, and reddit and gdelt were in two.

    ``reddit`` was in `SOCIAL_SOURCES` and ``gdelt`` in `AGGREGATOR_SOURCES`,
    so dropping the weight alone would have left each half-removed -- a set
    membership still shaping behaviour for a source that cannot deliver.
    """
    for name in REMOVED:
        assert name not in SOURCE_RELIABILITY, f"{name} has a prior again"
        for named_set, label in ((TIER1, "TIER1"),
                                 (SOCIAL_SOURCES, "SOCIAL_SOURCES"),
                                 (AGGREGATOR_SOURCES, "AGGREGATOR_SOURCES"),
                                 (SYMBOL_SPECIFIC_SOURCES,
                                  "SYMBOL_SPECIFIC_SOURCES")):
            assert name not in named_set, (
                f"{name} has no fetcher and is still named in {label}")


def test_every_source_set_only_names_sources_that_exist():
    """The general form, so the next orphan fails the build on arrival."""
    for named_set, label in ((TIER1, "TIER1"),
                             (SOCIAL_SOURCES, "SOCIAL_SOURCES"),
                             (AGGREGATOR_SOURCES, "AGGREGATOR_SOURCES"),
                             (SYMBOL_SPECIFIC_SOURCES,
                              "SYMBOL_SPECIFIC_SOURCES")):
        missing = sorted(named_set - SPECS)
        assert not missing, f"{label} names {missing}, which have no spec"
