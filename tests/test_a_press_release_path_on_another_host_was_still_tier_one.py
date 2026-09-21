"""`parse_ir_tesla` filtered the PATH and never checked the HOST.

`ir_tesla` is tier one, reliability 1.00, and exempt from `_RELEVANCE`. The
grant is justified in `data.sources.parse_ir_tesla` on the ground that every
item it emits is "by construction" a Tesla press release on Tesla's own host,
and in its `origin_domain` paragraph on the ground that the link "resolves to
ir.tesla.com -- a domain no press outlet can share".

Neither is enforced. The filter is::

    IR_TESLA_RELEASE_PATH in urlsplit(item.url).path

which is a substring test on the path alone. Any item in that feed whose link
points somewhere else entirely is admitted at full confidence, with the OTHER
host recorded as its origin, and with the relevance filter that would have
caught it deliberately switched off for this source. An IR feed that one day
links a release to its wire distributor -- globenewswire.com/press-release/...
is the shipped URL shape of a source this repo already carries -- turns a
third party's page into a tier-one, corroboration-1.0 Tesla signal, and makes
the wire's own copy of the same story the SAME origin rather than a second
one, which is the opposite of what the docstring claims it buys.

Measured on the live feed 2026-09-20 every link is on ir.tesla.com, so this
has not fired. That is the state of the feed today, not a property of the
parser, and the tier-one grant was justified by the second.
"""
from urllib.parse import urlsplit

import pytest

from tbot.data.news import SOURCE_RELIABILITY, SYMBOL_SPECIFIC_SOURCES, TIER1
from tbot.data.sources import IR_TESLA_RELEASE_PATH, parse_ir_tesla

OFF_HOST = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Q3 2026 Delivery Consensus</title>
<link>https://www.globenewswire.com/press-release/2026/09/20/x.html</link>
<guid>9999 at https://ir.tesla.com</guid>
<pubDate>Sun, 20 Sep 2026 13:45:00 GMT</pubDate></item>
<item><title>Something that is not about Tesla at all</title>
<link>https://elsewhere.example.com/a/press-release/b</link>
<guid>10000 at https://ir.tesla.com</guid>
<pubDate>Sun, 20 Sep 2026 13:46:00 GMT</pubDate></item>
<item><title>Tesla Third Quarter 2026 Production and Deliveries</title>
<link>https://ir.tesla.com/press-release/tesla-third-quarter-2026</link>
<guid>10001 at https://ir.tesla.com</guid>
<pubDate>Sun, 20 Sep 2026 13:47:00 GMT</pubDate></item>
</channel></rss>"""


def test_the_grant_that_makes_this_matter_is_still_in_force():
    """If any of these three stops being true the test below is not a bug.

    The tier-one grant now follows the operator switch: Tesla's terms could
    not be read, so `ir_tesla` ships disabled and `TIER1` drops the name with
    it rather than advertising a source nothing polls. What must stay true is
    the *rule*, which is what is asserted here -- flip the switch and the
    grant is back, filter and all.
    """
    from tbot.data.news import ir_tesla_allowed

    assert ("ir_tesla" in TIER1) == ir_tesla_allowed(), (
        "TIER1 and the ir_tesla switch disagree. One of them is lying to "
        "/api/blockers about what could resolve a story.")
    assert SOURCE_RELIABILITY["ir_tesla"] == 1.00
    assert "ir_tesla" in SYMBOL_SPECIFIC_SOURCES


def test_a_press_release_path_on_another_host_was_still_tier_one():
    """The named defect: the path matched, the host was never looked at."""
    items = parse_ir_tesla(OFF_HOST)
    off = [i for i in items if urlsplit(i.url).netloc != "ir.tesla.com"]
    assert not off, (
        "parse_ir_tesla admitted "
        + ", ".join(f"{i.title!r} from {i.origin_domain}" for i in off)
        + " as tier-one, R=1.00, relevance-exempt Tesla news. The filter "
        "tests the path and never the host, so 'every item is necessarily "
        "about this underlying' is true of today's feed rather than of the "
        "parser."
    )


def test_the_on_host_release_still_gets_through():
    """The fix must not be a filter that keeps nothing."""
    kept = parse_ir_tesla(OFF_HOST)
    assert [i.title for i in kept] == [
        "Tesla Third Quarter 2026 Production and Deliveries"]
    assert kept[0].origin_domain == "ir.tesla.com"


@pytest.mark.parametrize("path", ["/press-release/x", "/a/press-release/x"])
def test_the_path_test_is_a_substring_and_not_a_prefix(path):
    """Recorded, not asserted as correct: this is what the shipped rule is."""
    assert IR_TESLA_RELEASE_PATH in path
