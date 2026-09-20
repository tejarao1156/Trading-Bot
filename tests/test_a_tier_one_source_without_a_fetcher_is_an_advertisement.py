"""Tier one is a promise the source list has to be able to keep.

``score_cluster`` short-circuits corroboration to ``C = 1.0`` for any cluster
holding a tier-one item. It is the only path to 1.0 from a single origin, so
membership of `TIER1` is the strongest statement the scorer makes -- and
`/api/blockers` reads that set back to the operator by name, telling them which
sources could make this bot trade.

**Three of the four names in it had no fetcher.** ``nasdaq_halts``, ``fred``
and ``nhtsa`` had no spec in `NEWS_SOURCES`, no poller, and zero rows in the
live store (checked 2026-09-20 against ``~/.trading-bot/tbot.sqlite3``: 18,201
news items, none of them from any of the three). The operator was being shown a
list of sources that would resolve their news, and three quarters of it was an
advertisement.

``fred`` is the one that was also dangerous rather than merely absent. At
reliability 1.00 with ``C`` forced to 1.0, a routine CPI or FOMC print reaches
``R x C x D`` of about 1.0 the moment it lands -- clearing the 0.40 bar and
firing a TSLA options trade on a story with no Tesla content in it.
"""
from tbot.data.news import NHTSA_SOURCES, SOURCE_RELIABILITY, TIER1
from tbot.data.sources import NEWS_SOURCES

SPECS = {spec.name: spec for spec in NEWS_SOURCES}


def test_every_tier_one_source_has_an_enabled_fetcher():
    """The test that fails the build rather than asking anyone to remember."""
    missing = sorted(name for name in TIER1 if name not in SPECS)
    assert not missing, (
        f"{missing} carry tier-one status -- corroboration 1.0 from a single "
        f"origin -- with no spec in NEWS_SOURCES. /api/blockers names them to "
        f"the operator as the sources that could resolve a story.")

    disabled = sorted(name for name in TIER1 if not SPECS[name].enabled)
    assert not disabled, (
        f"{disabled} are tier one and disabled, so the list advertises "
        f"evidence that will never arrive")


def test_every_tier_one_source_has_a_reliability_prior():
    """A tier-one name with no prior falls back to 0.30, which is not tier one."""
    for name in sorted(TIER1):
        assert name in SOURCE_RELIABILITY, (
            f"{name} is tier one but has no entry in SOURCE_RELIABILITY, so "
            f"`learned_reliability` hands it the 0.30 default for an unknown "
            f"source while the corroboration short-circuit still fires")
        assert SOURCE_RELIABILITY[name] >= 0.90


def test_fred_is_not_tier_one_and_a_macro_print_cannot_be_a_tesla_trade():
    """The removal, named so that putting it back has to be deliberate.

    If FRED is ever wired it belongs at an ordinary prior. Tier one would let a
    CPI release arrive at full confidence with no Tesla content anywhere in it.
    """
    assert "fred" not in TIER1, (
        "fred is tier one again. At R = 1.00 with C forced to 1.0 a CPI print "
        "clears the 0.40 bar on a story that never mentions Tesla.")
    assert "fred" not in SOURCE_RELIABILITY, (
        "a 1.00 prior for a source with no fetcher is the same trap one level "
        "down: R alone would carry a macro headline most of the way")


def test_the_nhtsa_family_is_the_tier_one_name_because_one_url_cannot_be():
    """`nhtsa` was in TIER1 under a name no feed can carry.

    The recall API answers only to make + model + modelYear together, so the
    source is a family of feeds and the family is what has to be named.
    """
    assert "nhtsa" not in TIER1, (
        "`nhtsa` is back as a bare name; no spec can be called that, because "
        "one URL cannot cover Tesla's vehicles")
    assert NHTSA_SOURCES <= TIER1
    for name in NHTSA_SOURCES:
        assert name in SPECS, f"{name} is tier one with no spec"
