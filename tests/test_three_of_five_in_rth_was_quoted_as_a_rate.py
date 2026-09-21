"""Five observations became "20.1 items a year, 3 of 5 inside RTH".

Both halves of that sentence are arithmetic on a sample of **five**, and this
repository's floor is thirty: below it a statistic is reported as insufficient,
never as a finding. The sentence shipped with no floor attached, in the spec
note, in `parse_ir_tesla` and in the `TIER1` docstring -- the three places an
operator would read to decide whether the source is worth having.

The rate itself re-measures from the live feed (2026-09-21, the whole feed,
ten items of which five survive the filter)::

    2026-04-22 15:39 Wed ET   Tesla Releases First Quarter 2026 Financial Results
    2026-06-26 16:47 Fri ET   Q2 2026 Delivery Consensus
    2026-07-02 08:51 Thu ET   Tesla Second Quarter 2026 Production, Deliveries
    2026-07-17 13:45 Fri ET   Q2 2026 Earnings Consensus
    2026-07-22 15:57 Wed ET   Tesla Releases Second Quarter 2026 Financial Results

    91.0 days, 5 releases  ->  20.1 a year
    3 of 5 stamped inside 09:30-16:00 ET  ->  12.0 a year

**And the in-session number is the one that was oversold.** Two of those three
are "Tesla Releases ... Financial Results", stamped 15:39 and 15:57 ET. Tesla
reports after the close. The consistent reading is that Drupal stamps node
creation, so the page is built minutes before it is published -- which leaves
**one** genuinely mid-session release in five, about 4.0 a year. Nobody has
watched a live publication, so the honest answer is the range and not either
end of it.

This matters more than a rounding argument. The whole case for the source is
that it fires inside a session on Tesla's own words. 12 a year and 4 a year are
different products, and the difference was hidden inside a timestamp nobody had
verified.
"""
import datetime as dt
import zoneinfo

from tbot.data.news import TIER1, ir_tesla_allowed
from tbot.data.sources import NEWS_SOURCES, parse_ir_tesla

ET = zoneinfo.ZoneInfo("America/New_York")
SPEC = next(s for s in NEWS_SOURCES if s.name == "ir_tesla")

# The live feed as it stood on 2026-09-21, trimmed to the five items the
# filter keeps. Kept verbatim so the arithmetic below is re-runnable offline.
FEED = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Tesla IR</title>
<item><title>Tesla Releases First Quarter 2026 Financial Results</title>
<link>https://ir.tesla.com/press-release/tesla-q1-2026-results</link>
<guid>2510 at https://ir.tesla.com</guid>
<pubDate>Wed, 22 Apr 2026 19:39:00 +0000</pubDate></item>
<item><title>Q2 2026 Delivery Consensus</title>
<link>https://ir.tesla.com/press-release/q2-2026-delivery-consensus</link>
<guid>2540 at https://ir.tesla.com</guid>
<pubDate>Fri, 26 Jun 2026 20:47:00 +0000</pubDate></item>
<item><title>Tesla Second Quarter 2026 Production, Deliveries</title>
<link>https://ir.tesla.com/press-release/tesla-q2-2026-production</link>
<guid>2550 at https://ir.tesla.com</guid>
<pubDate>Thu, 02 Jul 2026 12:51:00 +0000</pubDate></item>
<item><title>Q2 2026 Earnings Consensus</title>
<link>https://ir.tesla.com/press-release/q2-2026-earnings-consensus</link>
<guid>2565 at https://ir.tesla.com</guid>
<pubDate>Fri, 17 Jul 2026 17:45:00 +0000</pubDate></item>
<item><title>Tesla Releases Second Quarter 2026 Financial Results</title>
<link>https://ir.tesla.com/press-release/tesla-q2-2026-results</link>
<guid>2572 at https://ir.tesla.com</guid>
<pubDate>Wed, 22 Jul 2026 19:57:00 +0000</pubDate></item>
</channel></rss>"""

SAMPLE_FLOOR = 30


def _releases():
    return sorted(parse_ir_tesla(FEED), key=lambda i: i.published_ts)


def test_three_of_five_in_rth_was_quoted_as_a_rate():
    """The arithmetic, and the fact that it rests on five observations."""
    rel = _releases()
    assert len(rel) == 5
    assert len(rel) < SAMPLE_FLOOR, (
        "the sample is now at or above the floor; re-measure and replace the "
        "range in the note with a finding")

    span_days = (rel[-1].published_ts - rel[0].published_ts).days
    assert span_days == 91

    per_year = len(rel) / span_days * 365.25
    assert round(per_year, 1) == 20.1

    stamped_in_session = [
        i for i in rel
        if i.published_ts.astimezone(ET).weekday() < 5
        and dt.time(9, 30) <= i.published_ts.astimezone(ET).time() < dt.time(16, 0)]
    assert len(stamped_in_session) == 3
    assert round(len(stamped_in_session) / span_days * 365.25, 1) == 12.0

    # ...and two of those three are the after-the-close results releases.
    after_close = [i for i in stamped_in_session
                   if "Financial Results" in i.title]
    assert len(after_close) == 2, (
        "the two 'Financial Results' items are the reason 12.0 is an upper "
        "bound rather than a measurement: Tesla reports after the close and "
        "these are stamped 15:39 and 15:57 ET")

    genuine = len(stamped_in_session) - len(after_close)
    assert round(genuine / span_days * 365.25, 1) == 4.0


def test_the_note_reports_the_range_and_the_sample_floor():
    """An operator deciding whether to flip the switch reads this number."""
    note = SPEC.note or ""
    assert "FIVE" in note or "five" in note, (
        "the note quotes a yearly rate without saying it came from five items")
    assert "insufficient" in note, (
        "the note does not report the rate as insufficient under the "
        "thirty-observation floor")
    assert "4.0 and 12.0" in note, (
        "the note still quotes a single in-RTH rate. It is a range, because "
        "two of the three in-session stamps are after-the-close releases.")


def test_the_parser_docstring_does_not_sell_the_upper_bound():
    """The same claim, in the other place an operator would read it."""
    doc = parse_ir_tesla.__doc__ or ""
    assert "4.0 and 12.0" in doc, (
        "`parse_ir_tesla` still headlines '3 of 5 inside RTH' as if the "
        "timestamps had been verified")
    assert "below the" in doc and "thirty" in doc, (
        "the docstring does not say the sample is below the floor")


def test_the_tier_one_docstring_says_what_it_buys_with_the_switch_off():
    """Zero, until an operator accepts terms nobody could read.

    The grant docstring is what a reader lands on from `/api/blockers`, and it
    must not describe a stream that is not flowing.
    """
    import inspect

    import tbot.data.news as news_mod

    src = inspect.getsource(news_mod)
    start = src.index("TIER1 = (")
    grant = src[start:src.index('FILING_SOURCES = frozenset', start)]

    assert "4 and 12" in grant, "the grant docstring still quotes one rate"
    assert "below this repository's sample floor" in grant
    assert "worse than a slow one" in grant, (
        "the grant docstring does not say that a fast source firing on moves "
        "already made is worse than a slow one")
    assert "carries nothing at all" in grant, (
        "the grant docstring does not say the source ships off")

    assert ("ir_tesla" in TIER1) == ir_tesla_allowed()
