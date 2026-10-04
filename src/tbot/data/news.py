"""News items, clustering, and the confidence score.

The score is the thing that decides whether the bot acts, so its construction is
deliberately explicit and every component is stored for later back-testing.

    confidence(cluster) = R x C x D,  clipped to [0, 1]

* **R** — source reliability, the maximum prior over the cluster's sources. A
  primary-wire release that is not Tesla's own is capped at
  ``THIRD_PARTY_WIRE_RELIABILITY`` (see ``issued_by_tesla``).
* **C** — corroboration, ``1 - prod(1 - 0.6 * R_i)`` over **independent
  originating** sources. A single tier-1 source sets ``C = 1``.
* **D** — recency, ``2 ** (-age / half_life)`` with a half-life by event class.

The subtlety that matters most: **corroboration counts origination, not
delivery**. One Benzinga article syndicated to Yahoo, Nasdaq and a broker feed
looks like four confirmations and is one (EC-93). Origin is therefore tracked
separately from the feed that carried it.

Social sources are capped so a message-board surge can never on its own clear
the action threshold.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import os
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from urllib.parse import SplitResult, parse_qs, urlsplit

__all__ = [
    "AGGREGATOR_SOURCES",
    "FILING_SOURCES",
    "HALF_LIFE_S",
    "NHTSA_SOURCES",
    "SOCIAL_SOURCES",
    "SOURCE_RELIABILITY",
    "SYMBOL_SPECIFIC_SOURCES",
    "THIRD_PARTY_WIRE_RELIABILITY",
    "TIER1",
    "WIRE_SOURCES",
    "EventClass",
    "NewsCluster",
    "NewsItem",
    "TimestampKind",
    "TimestampPrecision",
    "classify",
    "cluster_items",
    "ir_tesla_allowed",
    "issued_by_tesla",
    "normalise_title",
    "origin_from_url",
    "score_cluster",
    "title_hash",
    "title_similarity",
    "title_tokens",
]


class TimestampKind(StrEnum):
    PUBLISHED = "published"
    ACCEPTED = "accepted"      # regulatory filing acceptance
    SEEN = "seen"              # aggregator first observed it
    CAPTURED = "captured"


class TimestampPrecision(StrEnum):
    SECOND = "second"
    MINUTE = "minute"
    BATCH_15MIN = "15min_batch"
    DAY = "day"


class EventClass(StrEnum):
    FILING_8K = "FILING_8K"
    HALT = "HALT"
    RECALL = "RECALL"
    DELIVERIES = "DELIVERIES"
    PRODUCTION = "PRODUCTION"
    PRICE_CHANGE = "PRICE_CHANGE"
    FSD_ROBOTAXI = "FSD_ROBOTAXI"
    REGULATORY = "REGULATORY"
    LEGAL = "LEGAL"
    EXEC_CHANGE = "EXEC_CHANGE"
    MUSK_POST = "MUSK_POST"
    ANALYST_RATING = "ANALYST_RATING"
    MACRO = "MACRO"
    UNCLASSIFIED = "UNCLASSIFIED"


# Priors from the source catalogue in docs/PRD.md section 5.2.
_LEARNED_RELIABILITY: dict[str, float] = {}
"""Measured source weights from the calibrator, when it has enough evidence.

Empty until a source clears the sample floor, so an unproven source keeps its
prior rather than being scored on a handful of trades.
"""


def set_learned_reliability(weights: dict[str, float] | None) -> int:
    """Install the calibrator's measured weights. Returns how many changed.

    Only weights that actually differ from the prior are counted, so the log
    line says what was learned rather than how many sources exist.
    """
    _LEARNED_RELIABILITY.clear()
    if not weights:
        return 0
    changed = 0
    for source, weight in weights.items():
        if not isinstance(weight, (int, float)) or not 0.0 <= weight <= 1.0:
            continue          # a weight outside [0,1] is not a reliability
        _LEARNED_RELIABILITY[source] = float(weight)
        if abs(float(weight) - SOURCE_RELIABILITY.get(source, 0.30)) > 1e-9:
            changed += 1
    return changed


def learned_reliability(source: str) -> float:
    """The learned weight for a source, falling back to its prior."""
    if source in _LEARNED_RELIABILITY:
        return _LEARNED_RELIABILITY[source]
    return SOURCE_RELIABILITY.get(source, 0.30)


SOURCE_RELIABILITY: dict[str, float] = {
    "reuters_business": 0.80,
    "investing_com": 0.60,
    "benzinga": 0.70,
    "yahoo_topstories": 0.65,
    "sec_edgar": 1.00,
    "nasdaq_halts": 1.00,
    # One logical source, three feeds. NHTSA's recall API answers only to
    # make + model + modelYear together, so "Tesla recalls" is not a URL --
    # it is a set of them, and the set below is the smallest one measured to
    # cover every campaign Tesla received in the last 365 days. See
    # `data.sources.NHTSA_VEHICLES` for the measurement.
    "nhtsa_model_y": 0.95,
    "nhtsa_cybertruck": 0.95,
    "nhtsa_model_3": 0.95,
    # Tesla speaking in its own voice on its own host, which is why this is
    # 1.00 and tier one. See `TIER1` for what that grant costs and
    # `data.sources.parse_ir_tesla` for the filter that makes it honest.
    "ir_tesla": 1.00,
    "cnbc": 0.75,
    "marketwatch": 0.75,
    "yahoo_finance": 0.65,
    "electrek": 0.60,
    "teslarati": 0.60,
    "seeking_alpha": 0.50,
    "google_news": 0.65,
    # Primary wires carry the company's own words, so they rank above outlets
    # that rewrite them -- WHEN THE COMPANY IS TESLA. A release by anyone else
    # that names Tesla in passing is that other company's words, and
    # `NewsItem.reliability` lowers it to `THIRD_PARTY_WIRE_RELIABILITY` unless
    # `issued_by_tesla` says the headline leads with Tesla. The 0.85 stays here on
    # purpose: `calibrate()` is seeded from this table, and Tesla's own releases
    # have earned it. Aggregators rank low because they add no independent
    # confirmation, and corroboration already counts originating domains.
    "pr_newswire": 0.85,
    "globe_newswire": 0.85,
    "inside_evs": 0.60,
    "cleantechnica": 0.55,
    "not_a_tesla_app": 0.50,
    "motley_fool": 0.45,
    "bing_news": 0.50,
    "stocktwits": 0.20,
}
"""What each source has earned, before any outcome is observed.

**Every name here must have a fetcher, and seven of them did not.** A prior in
this table is read by `learned_reliability`, multiplied into `R` and into every
origin's contribution to `C`, and shown to the operator. A name with no spec in
`data.sources.NEWS_SOURCES` is therefore the same defect as a tier-one source
with no fetcher, one level down: evidence advertised that cannot arrive.

Removed 2026-09-20, after checking each against the live store -- 24,497 news
items, and **zero rows from any of the seven**:

    x_syndication  0.70   the source Half 1 proved is prohibited.
                          cdn.syndication.twimg.com/robots.txt is 26 bytes:
                          "User-agent: *" / "Disallow: /". A 0.70 prior for a
                          source that can never legally exist is the worst
                          kind of advertisement, because it reads like a plan.
    gdelt          0.55   researched and declined; an aggregator on a
                          15-minute batch. See the research record above
                          `data.sources.NEWS_SOURCES`.
    alpaca_news    0.80   no spec. `config.source_alpaca_enabled` is a switch
                          for it, which is a second orphan pointing at the
                          first.
    business_wire  0.85   no spec, though pr_newswire and globe_newswire have
                          one. Adding the feed is the fix if it is wanted;
                          carrying the weight without it is not.
    nasdaq_rss     0.65   no spec. (`nasdaq_tsla`, the one Nasdaq feed that had
                          one, was disabled for read timeouts and then removed
                          with the rest of the Nasdaq sources.)
    polymarket     0.50   no spec.
    reddit         0.20   no spec; also removed from `SOCIAL_SOURCES`. The
                          module docstring used to claim Reddit was "declared
                          here but disabled until credentials arrive", and it
                          never was.

`tests/test_a_reliability_prior_for_a_source_with_no_fetcher.py` fails the
build rather than asking anyone to remember.
"""

NHTSA_SOURCES = frozenset({"nhtsa_model_y", "nhtsa_cybertruck", "nhtsa_model_3"})
"""The NHTSA recall feeds, as a family, because the API forces one per vehicle.

Every one of them is `make=tesla`, so each item is a Tesla recall whatever the
headline says, and they share a single reliability prior.
"""

def ir_tesla_allowed() -> bool:
    """Whether Tesla's IR feed is polled at all, and therefore whether it is tier one.

    One switch, read in one place, because two things hang off it and they must
    never disagree. `data.sources._ir_tesla_allowed` carries the reason the
    switch exists -- robots.txt permits the path, Tesla's terms could not be
    read from any of six routes, and an unknown ships off.

    The consequence *here* is the one that would otherwise be silent. `TIER1`
    is what `/api/blockers` reads back to the operator as "the sources that
    could resolve this story", and a name in that list with no live fetcher is
    an advertisement -- the exact defect
    ``test_a_tier_one_source_without_a_fetcher_is_an_advertisement`` is named
    after, and the reason `fred` and the bare `nhtsa` were removed. A source
    that is switched off is not a source that could resolve anything, so the
    grant follows the switch rather than sitting above it.

    Read once at import, like every other spec flag: exporting the variable
    after the process is up changes nothing and must not look as if it did.
    """
    return os.environ.get("TBOT_ALLOW_IR_TESLA", "").strip().lower() in (
        "1", "true", "yes")


TIER1 = (frozenset({"sec_edgar", "nasdaq_halts"}) | NHTSA_SOURCES
         | (frozenset({"ir_tesla"}) if ir_tesla_allowed() else frozenset()))
"""Sources that reach corroboration 1.0 from a single origin.

`score_cluster` short-circuits `C` to 1.0 for any cluster holding a tier-one
item, which is the only path to 1.0 without a second independent publisher.
Membership is therefore the strongest statement this module makes, and it has
to be **earned by a fetcher that exists**.

Two names were removed on 2026-09-20 and the removals are the point of this
docstring.

**`fred` was tier one with no fetcher, and must never be tier one with one.**
There is no FRED spec in `data.sources.NEWS_SOURCES`, no poller and zero rows
in the store, so the list advertised a source to the operator through
`/api/blockers` that did not exist. Worse than absent: at reliability 1.00 with
`C` forced to 1.0, a routine CPI or FOMC print would arrive at
`R x C x D = 1.0 x 1.0 x ~1.0` and clear the 0.40 bar -- firing a TSLA options
trade on a story with no TSLA content in it. The relevance filter is the only
thing that would have stood in the way, and a macro headline that happens to
mention Tesla defeats it. If FRED is ever wired it belongs at an ordinary
prior, never here.

**`nhtsa` was tier one under a name no feed can carry.** The recall API answers
only to make + model + modelYear together, so the source is a family rather
than a URL; the three names above are the fetchers that actually exist.

`tests/test_a_tier_one_source_without_a_fetcher_is_an_advertisement.py` fails
the build if either mistake returns.

**One name was added on 2026-09-20, and the test it had to pass is the `fred`
test.** `ir_tesla` is Tesla's own investor-relations feed. Tier one is granted
only where both halves hold: the source is a *primary publisher*, and *every
item it emits is necessarily about this underlying*. Tesla's IR site is the
first by definition. The second is not true of the raw feed -- five of the ten
items on it were Drupal node pages, two titled "2026" and "Q2 2026" -- so
`data.sources.parse_ir_tesla` keeps only ``/press-release/`` items, and the
second half becomes true by construction rather than by hope.

What that grant actually does has to be said plainly, because it is the whole
point and also the whole risk. A Tesla press release now reaches
`R x C x D = 1.00 x 1.0 x ~1.0` from one origin, so news confidence goes from
the 0.119 the live system last measured to ~1.0, and the composite
`news x flow x chart x data` clears the 0.40 bar on Tesla's own words alone.
That is the structural block removed: until now the bot could not act on a
Tesla announcement until a second outlet rewrote it, a median 1,046 seconds
later, by which time it was confirming a move that had already happened.

It is **not** a promise of profit, and the honest reading cuts the other way.
Measured on the live feed 2026-09-21, this source carried five press releases
across 91 days -- **20.1 items a year** -- and the whole sample is those five,
which is below this repository's sample floor of thirty and is reported as
insufficient rather than as a finding.

Of the five, three carry a timestamp inside 09:30-16:00 Eastern, which reads as
**12.0 in-session items a year**. That number should not be used without the
caveat beside it: two of the three are "Tesla Releases ... Financial Results",
stamped 15:39 and 15:57 ET, and Tesla reports *after* the close. The consistent
reading is that Drupal stamps node creation, so the page is built minutes
before it goes live -- which would make the honest in-session count **one of
five, about 4.0 a year**. Somewhere between 4 and 12; nobody here has watched a
live publication, and until someone does, that range is the answer.

Every one of those dates is announced weeks ahead, so this fires fast on events
the market has had a quarter to price, and a shared cache with
``Cache-Control: max-age=3600`` sits in front of the feed, so even the "fast"
is unmeasured. This repository's own shock research measured buying fast moves
at 42-46% against a ~53% break-even, in every bucket. **A faster source that
fires on moves already made is worse than a slow one**, and nothing measured
here rules that out. The sources that would carry an *unscheduled* Tesla shock
are X and Truth Social, and both prohibit automated access outright.

**And as shipped it carries nothing at all**: Tesla's terms could not be read,
so `ir_tesla_allowed` is false unless the operator sets it, and this set drops
the name with it.
"""

FILING_SOURCES = frozenset({"sec_edgar"})
"""Sources whose items are the company's own filings rather than reporting.

`classify` has taken an `is_filing` flag since it was written, `EventClass`
has had `FILING_8K` since it was written, `HALF_LIFE_S` gives filings a
90-minute half-life because "a filing is the primary source, so it reaches
C = 1.0 from one origin", and `test_news.py` asserts all of it works.

**Nothing ever passed the flag.** The single call site was
`classify(item.title)`, so `FILING_8K` was unreachable in production and every
8-K Tesla filed was scored as an ordinary headline: the 6-hour default
half-life instead of 90 minutes, and no self-corroboration. Forty filings are
in the store carrying a class they could never have been given.

Tests prove a component works; they do not prove anyone calls it.

**`FILING_8K` is read as "a registrant's own current or periodic filing".**
Since 2026-09-20 the SEC feed also carries 10-Q, 10-K and 10-K/A, and all four
take this class and its 90-minute half-life. The half-life is right for all of
them -- a filing is the primary source and does not wait for a second outlet --
and the enum member's *name* is now narrower than what it holds. Renaming it
would rewrite a class string that is already on disk in `news_cluster`, so the
name stays and this paragraph is the correction. Nothing reads the difference:
measured over 8.2 years of Tesla's filings, no 10-Q, 10-K or 10-K/A has ever
been accepted inside a trading session, so the periodic filings decay to
nothing before the next open whatever clock they are given.

**`ir_tesla` is deliberately NOT here**, though it is tier one and it is the
registrant speaking. `classify(is_filing=True)` returns `FILING_8K`
unconditionally, before any pattern runs, so adding it would stamp "Tesla
Second Quarter 2026 Production, Deliveries & Deployments" as a filing on disk
and throw away the `DELIVERIES` class the title earns on its own. The gain
would have been the 90-minute half-life; the cost is a class string that lies
about what the row is, in the one table the precedent book reads back. A
press release keeps the 6-hour default instead, which is what the other
non-filing tier-one source -- an NHTSA recall -- already carries.
"""
# `reddit` was removed on 2026-09-20 with its orphan prior: there is no Reddit
# spec, no poller and no row in the store, so naming it here capped nothing.
SOCIAL_SOURCES = frozenset({"stocktwits"})
SOCIAL_CONFIDENCE_CAP = 0.30

# The two primary wires. Their 0.85 prior says "the company's own words", and that
# is true only when the company is Tesla: a press release is written and paid for
# by its issuer, and the issuer is whoever the headline leads with. Measured on the
# store on 4 Oct 2026 (read-only): 10,772 wire items in 17 days, FOUR of which pass
# the Tesla-relevance filter, and all four were releases by somebody else that
# named Tesla (or said "Robotaxi") in passing -- KIDZ AI's order for 500 Tesla
# Robotaxis, a Bybit perpetual, a Sunrun grid event, a TOMI Environmental growth
# plan. Each scored R x C x D = 0.85 x 0.51 x ~1.0 = 0.432 alone, over the 0.40 news
# floor with no second outlet. `NewsItem.reliability` therefore lowers a wire item
# that is not Tesla's own to `THIRD_PARTY_WIRE_RELIABILITY`.
#
# It only ever LOWERS a weight (`min`, never an assignment), and it never drops an
# item, so a third-party release still adds a little corroboration to a real story
# (0.6 x 0.20 = 0.12 beside an outlet's 0.6 x 0.75 = 0.45). 0.30 would let one
# outlet plus one release reach the 0.40 floor, which is why the value is pinned by
# `tests/test_a_third_party_wire_release_was_scored_as_tesla_speaking.py`. It is a
# code constant on purpose: a settings row seeded from an older default outranks a
# changed default, and nothing about this should be tuned by accident.
#
# Every item written before this change carries the old R in `news_cluster`; the
# history has a regime boundary at the merge date.
WIRE_SOURCES = frozenset({"pr_newswire", "globe_newswire"})
THIRD_PARTY_WIRE_RELIABILITY = 0.20

# Wire convention puts the issuer first, so "who is speaking" is "who the headline
# leads with". Leading punctuation and quotes are skipped; the word must END at a
# word boundary ("Teslarati" is not Tesla). This is deliberately NOT the relevance
# test: `_RELEVANCE` asks whether Tesla is mentioned anywhere, which is what let a
# Bybit perpetual and a robotaxi order pass as Tesla's own words in the first place.
_ISSUER_IS_TESLA = re.compile(r"^[\W_]*tesla\b", re.I)


def issued_by_tesla(title: str | None) -> bool:
    """Whether a wire headline leads with Tesla, which is how a release names its issuer.

    Unknown is not Tesla: a missing, blank or unreadable title is ``False``, so it
    takes the low level (CLAUDE.md section 2). A miss therefore returns a lower
    score than the headline deserved and never a higher one. The known limit runs
    the other way: a third party that itself leads with the company name (a law
    firm's "Tesla, Inc. (TSLA) Investors ..." notice, say) keeps today's 0.85;
    none was stored in the 17 days measured, and the rule does not pretend to
    catch it. Pure code, no model.
    """
    return bool(_ISSUER_IS_TESLA.match(title or ""))


# Feeds that only ever re-publish other outlets' work. They add reach, never
# confirmation, so they may corroborate through the domain they point at and
# never on their own name -- which is what each of their own spec notes says.
# Measured live 2026-09-09: bing_news was the sole origin key of 5 of the 18
# clusters the bot held, scoring C = 0.30 on the strength of its own name, and
# every one of its links resolved to somebody else's article.
# `gdelt` was removed on 2026-09-20 with its orphan prior. It was researched as
# a candidate and declined -- the terms permit it, but it is a 15-minute batch
# aggregator whose contribution would be extra *origins* weighted by its own
# prior, so two low-quality domains it surfaced would score as two independent
# outlets. See the research record above `data.sources.NEWS_SOURCES`.
AGGREGATOR_SOURCES = frozenset({"bing_news", "google_news"})

# The hosts those aggregators redirect through. Bing's RSS wraps every link as
# ``bing.com/news/apiclick.aspx?...&url=<the real article>``, so the naive
# netloc of a Bing item is "bing.com" for every story it carries -- one origin
# key covering unrelated publishers, which is worse than no key at all.
_REDIRECTOR_HOSTS = frozenset({"bing.com", "google.com", "msn.com"})
_NESTED_URL_PARAMS = ("url", "u", "q")

# Publisher keys for corroboration; see `_publisher_key` and `_origin_groups`.
_HOSTNAME = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
_COUNTRY_SECOND_LEVEL = frozenset({"ac", "co", "com", "edu", "gov", "ne", "net", "or", "org"})
_SHARED_HOSTING_DOMAINS = frozenset({
    "blogspot.com", "github.io", "medium.com", "substack.com", "tumblr.com", "wordpress.com",
})
# A path segment that names one article rather than a section: a numeric id of
# five or more digits, or a slug of at least four hyphenated words. "/news",
# "/index.html" and "/" name nothing, and joining two hosts on them would merge
# independent outlets.
_ARTICLE_SEGMENT = re.compile(r"\d{5,}|[^-]+(?:-[^-]+){3,}")

# How fast a story stops being tradeable.
#
# These were raised on 2026-09-04 after a measurement showed the old values made
# confidence structurally unreachable. Confidence is R x C x D, so a story needs
# corroboration *and* freshness at the same moment. Measured across 20
# multi-source clusters on the live feeds, the lag from the first independent
# source to the second was:
#
#     median 5.7h,  p25 1.9h,  p75 9.9h,  max 19.2h
#
# Against the old 30-minute default that gives D = 2^(-5.7/0.5) = 0.0004. By the
# time a second outlet confirmed a story it had decayed to nothing, so
# corroboration and freshness were mutually exclusive and no news signal could
# ever clear the 40% floor, let alone the 75% threshold. Observed directly: a
# five-source cluster with R=0.75 and C=0.87 scored 0%, while a single-source
# car-dealership advert 6 minutes old scored 38%.
#
# The half-life must therefore be commensurate with how long corroboration
# actually takes. At six hours, D at the median lag is 0.52.
#
# These remain priors. The right value is the horizon over which this class of
# news actually moves the stock, which the precedent book is designed to measure
# and does not yet have the sample to answer.
HALF_LIFE_S: dict[EventClass, float] = {
    # Instant and self-corroborating: a filing or a halt is the primary source,
    # so it reaches C = 1.0 from one origin and does not need to wait for a
    # second outlet. These stay short.
    EventClass.FILING_8K: 5400.0,      # 90 minutes
    EventClass.HALT: 5400.0,
    EventClass.MUSK_POST: 600.0,       # 10 minutes
    # Reported rather than filed, so they must wait for corroboration.
    EventClass.RECALL: 21_600.0,       # 6 hours
    EventClass.ANALYST_RATING: 14_400.0,
    EventClass.MACRO: 21_600.0,
}
DEFAULT_HALF_LIFE_S = 21_600.0         # 6h, from the measured corroboration lag

_PATTERNS: list[tuple[EventClass, re.Pattern]] = [
    (EventClass.RECALL, re.compile(r"\brecall|\b\d{2}V\d{3}000\b", re.I)),
    (EventClass.HALT, re.compile(r"\btrading halt|\bhalted\b", re.I)),
    (EventClass.DELIVERIES, re.compile(r"\bdeliveries\b|\bdelivered\b", re.I)),
    (EventClass.PRODUCTION, re.compile(r"\bproduction\b|\bfactory\b|\bgigafactory\b", re.I)),
    # An analyst cutting a *price target* is not the company cutting a *price*.
    # ANALYST_RATING is therefore matched before PRICE_CHANGE, and PRICE_CHANGE
    # explicitly refuses to match when "target" follows.
    (EventClass.ANALYST_RATING, re.compile(
        r"\bupgrade|\bdowngrade|\bprice target\b|\binitiates coverage\b", re.I)),
    (EventClass.PRICE_CHANGE, re.compile(
        r"\bprice cut(?! target)|\bcuts price(?! target)|\braises price(?! target)|"
        r"\bprice hike", re.I)),
    (EventClass.FSD_ROBOTAXI, re.compile(r"\bFSD\b|\brobotaxi\b|\bcybercab\b|self-driv", re.I)),
    (EventClass.REGULATORY, re.compile(r"\bNHTSA\b|\bprobe\b|\binvestigat|\btariff|\bEV credit", re.I)),
    (EventClass.LEGAL, re.compile(r"\blawsuit\b|\bsettlement\b|\bjury\b|\bsues\b", re.I)),
    (EventClass.EXEC_CHANGE, re.compile(r"\bCEO\b|\bCFO\b|\bresign|\bpay package\b|\bsteps down\b", re.I)),
    (EventClass.MACRO, re.compile(r"\bFOMC\b|\bCPI\b|\bnonfarm\b|\bFed\b|\brate (?:cut|hike)\b", re.I)),
    (EventClass.MUSK_POST, re.compile(r"\bMusk (?:said|posted|tweeted)|\bElon (?:said|posted)", re.I)),
]

# Feeds like CNBC and MarketWatch carry general market news, not just Tesla.
# Without this filter the bot treated "Adobe names new CEO" as a Tesla signal.
# Model 3, X and Y are unambiguous with or without a space. Model S needs the
# space: `model\s*s` also matches the plural "Models", which let
# "Chris Auffenberg Buick Is Offering 1.9% APR on Select Models" through as a
# Tesla story — and on 2026-09-04 that car advert was the single
# highest-confidence "Tesla" item in the whole feed set, the only one above the
# 40% floor. A false positive here does not merely add noise; it becomes the
# story the bot would have traded.
_RELEVANCE = re.compile(r"\b(tesla|tsla|musk|cybercab|robotaxi|optimus|"
                        r"gigafactory|model\s*[3xy]\b|model\s+s\b|"
                        r"full self.driving|fsd)\b", re.I)

# Feeds that only ever carry Tesla items, so a headline need not name it.
#
# `nasdaq_halts` is deliberately NOT here and must never be added. It is a
# market-wide feed -- 13 items on 2026-09-20, none of them Tesla -- and every
# item in it is tier one at reliability 1.00. Exempting it from the relevance
# filter would turn a volatility pause in any Nasdaq microcap into a Tesla
# signal scoring R x C x D = 1.0 x 1.0 x ~1.0. The symbol filter lives in
# `data.sources.parse_nasdaq_halts` instead, where it can be proved, and the
# titles that parser writes name TSLA so the relevance filter passes them on
# their own content. Guarded by
# `tests/test_a_halt_in_another_company_is_never_a_tesla_signal.py`.
#
# `ir_tesla` IS here, and has to be. Two of the five press releases the live
# feed carried are titled "Q2 2026 Delivery Consensus" and "Q2 2026 Earnings
# Consensus" -- Tesla's own words, on Tesla's own host, with the word Tesla
# nowhere in the headline. `_RELEVANCE` would have dropped both. The exemption
# is safe here for the reason it is not safe for `nasdaq_halts`: every item
# reaching this filter has already been through `parse_ir_tesla`, which keeps
# only ``ir.tesla.com/press-release/`` links.
SYMBOL_SPECIFIC_SOURCES = frozenset({
    "yahoo_finance", "yahoo_topstories", "seeking_alpha", "electrek",
    "teslarati", "stocktwits", "sec_edgar", "ir_tesla",
}) | NHTSA_SOURCES

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset({"the", "a", "an", "of", "to", "in", "on", "for", "and", "is", "as", "at"})


def normalise_title(title: str) -> str:
    words = [w for w in _WORD_RE.findall(title.lower()) if w not in _STOP]
    return " ".join(words)


def title_hash(title: str) -> str:
    return hashlib.sha256(normalise_title(title).encode()).hexdigest()[:16]


_SUFFIXES = ("ings", "ing", "ies", "ed", "es", "s")


def _stem(word: str) -> str:
    """Strip a common suffix so word forms match.

    Without this, "recalls", "recalling" and "recall" are three different
    tokens, and two outlets describing the same recall score 0.30 similarity
    against a 0.35 threshold. Deliberately crude: a real stemmer would add a
    dependency for a gain this cannot measure.
    """
    if len(word) <= 4:
        return word
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            base = word[: -len(suffix)]
            return base[:-1] if base.endswith("i") else base
    return word


def title_tokens(title: str) -> frozenset[str]:
    """Content words in a headline, stemmed, for similarity matching.

    Short tokens are dropped: they are mostly stopwords that survived the first
    filter and they inflate similarity between unrelated stories.
    """
    return frozenset(
        _stem(w) for w in normalise_title(title).split() if len(w) > 2
    )


def build_idf(titles: Iterable[str]) -> dict[str, float]:
    """Inverse document frequency of each token across a batch of headlines.

    Plain Jaccard counts every shared word equally, and in a single-symbol news
    corpus that is badly wrong: "tesla" appears in nearly every headline and is
    evidence of nothing, while "roadster" or "illinois" almost pins the story.

    Measured on 466 live items, the failure this causes is not subtle. These two
    pairs both scored 0.29 -- the same number, on opposite sides of the only
    question that matters:

        Tesla 'flying' Roadster demo could come this month      [electrek]
        Tesla's 'Flying Roadster' May Debut This Month          [inside_evs]
            -- the same story, seen by two independent outlets

        Tesla climbs 6% ahead of Cybercab event                 [seeking_alpha]
        10 Facts About The Tesla Cybercab                       [cleantechnica]
            -- two unrelated pieces that share "tesla" and "cybercab"

    Lowering the threshold to catch the first also catches the second, which
    would fabricate a second independent source and let a story clear the action
    threshold on corroboration that does not exist. That is a far worse outcome
    than not trading, so the discrimination has to come from *which* words are
    shared rather than from how many.

    `log(1 + n/df)` is that discrimination: a token in one headline out of 466
    weighs 6.1, a token in all 466 weighs 0.69, so the distinctive word carries
    roughly nine times the evidence of the ubiquitous one.

    The `1 +` is not cosmetic. The textbook `log(n/df)` gives a token appearing
    in *every* document a weight of exactly zero -- and in a small batch every
    token appears in every document, so all weights are zero, the denominator is
    zero, and **nothing clusters at all**. Three existing tests caught this: two
    identical headlines scored 0.0 similarity. Live, it would have meant that on
    a quiet news day -- exactly when a story most needs corroborating -- the
    clustering silently stopped working. A common word must be weak evidence,
    never no evidence.
    """
    counts: Counter[str] = Counter()
    n = 0
    for title in titles:
        n += 1
        counts.update(title_tokens(title))
    if n == 0:
        return {}
    return {tok: math.log(1.0 + n / df) for tok, df in counts.items() if df > 0}


def title_similarity(a: str, b: str, idf: dict[str, float] | None = None) -> float:
    """Overlap of content words, between 0 and 1.

    Exact-hash matching was the original approach and it failed completely in
    live use: 269 news items produced 268 clusters, because outlets do not write
    identical headlines about the same story. Without grouping there is never any
    corroboration, so every confidence score collapsed to zero and the bot could
    never act.

    With ``idf`` supplied the overlap is weighted by how distinctive each shared
    word is -- see `build_idf` for the measurement that motivates it. Without it
    this is plain Jaccard, which is what callers comparing two headlines in
    isolation get, because an IDF needs a corpus to be computed from.
    """
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return 0.0
    if idf is None:
        return len(ta & tb) / len(ta | tb)
    # An unseen token is maximally distinctive: it appeared in neither the batch
    # nor, therefore, in any other headline.
    default = max(idf.values(), default=1.0)
    shared = sum(idf.get(t, default) for t in ta & tb)
    total = sum(idf.get(t, default) for t in ta | tb)
    return shared / total if total > 0 else 0.0


def classify(title: str, *, is_filing: bool = False) -> EventClass:
    """Keyword pass. Runs before any sentiment model.

    A factual event class overrides tone: a recall is negative regardless of how
    cheerfully it is written (EC-102).
    """
    if is_filing:
        return EventClass.FILING_8K
    for cls, pattern in _PATTERNS:
        if pattern.search(title):
            return cls
    return EventClass.UNCLASSIFIED


def origin_from_url(url: str | None) -> str | None:
    """The publishing domain behind an article link, or ``None`` if unknowable.

    This is what makes corroboration count origination rather than delivery.
    Until 2026-09-09 origin came only from an RSS ``<source>`` element, and a
    probe of every reachable feed in the source list found **0 of 351 items**
    carrying one -- so every origin key in the live system was a feed name, and
    the link that names the real publisher was parsed, stored and never read.

    Two feeds carrying one article is not two sources. Seen live in the same
    minute: Seeking Alpha article 4944035 sat in both the `seeking_alpha` feed
    and the `bing_news` feed, and the bot held it as two independent origins.

    Aggregator redirectors are unwrapped rather than trusted, because their own
    netloc names no publisher: every Bing link is ``bing.com`` whoever wrote the
    story. Where nothing can be unwrapped the answer is ``None`` -- unknown, not
    the aggregator, and not invented.

    `_publisher_link` may resolve all the way through to a host that is
    *itself* a redirector host (msn.com republishes other outlets and is
    listed alongside bing.com and google.com for exactly that reason) when
    that host has nothing further to unwrap -- see its docstring. Such a host
    is still not a publisher name, so it is filtered back out to ``None``
    here rather than in `_publisher_link`, which callers that only need a
    stable identity (`_stable_link_id`, `article_key`) do not want filtered.
    """
    link = _publisher_link(url)
    if link is None:
        return None
    host, _ = link
    registrable = ".".join(host.rsplit(".", 2)[-2:]) if "." in host else host
    return None if registrable in _REDIRECTOR_HOSTS else host


def _publisher_link(
    url: str | None, *, _seen: frozenset[str] = frozenset(),
) -> tuple[str, SplitResult] | None:
    """The real URL behind ``url``, aggregator redirectors unwrapped.

    A link that cannot be parsed is an unknown identity, not an exception.
    ``urlsplit`` raises ``ValueError`` on an unclosed bracketed host
    (``http://[foo/bar``), and this runs inside `parse_rss` for every item, so
    one bad ``<link>`` used to take every good item in the same body down with
    it -- and the fetch catch-all then replayed the feed's old items without
    marking it unhealthy. See
    `tests/test_one_malformed_link_dropped_the_whole_feed.py`.

    ``_seen`` guards against an actual loop -- a redirector wrapping itself,
    or two redirectors wrapping each other -- by tracking which redirector
    *hosts* have already been unwrapped on this chain, not how many levels
    deep the chain is. Depth alone was wrong: for a Bing link whose ``url=``
    payload is an msn.com story (measured against the live ledger,
    2026-09-24: 18,527 of 76,180 stored `bing_news` rows, 24.3%), the old
    ``if _depth: return None`` bailed on the very first recursive call --
    before ever checking whether msn.com had anything further to unwrap (it
    doesn't; msn.com is the real destination, not a second layer of
    wrapping) -- so every msn.com-hosted Bing story still got a fresh
    identity on every poll, tid and all, reproducing unpatched the defect
    `_stable_link_id` exists to close. See
    `tests/test_a_bing_click_token_minted_a_new_story_every_poll.py`.

    A redirector host reached partway down a chain (``_seen`` non-empty) that
    has nothing further to unwrap is the trail's end, and its own address is
    returned: not necessarily a publisher name (msn.com republishes many
    outlets, which is why `origin_from_url` still refuses to call it an
    origin), but a stable identity, which is all `_stable_link_id` and
    `article_key` need. A *top-level* redirector link with nothing to unwrap
    (Bing's own bare search page, not an article wrapper at all) still
    answers ``None`` as before -- there is no inner URL to fall back to, and
    falling back to the wrapper's own address would let its volatile `tid`
    back into the stable id it was built to strip out.
    """
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = parts.netloc.lower().split("@")[-1].split(":")[0].removeprefix("www.")
    if "." not in host:
        return None
    registrable = ".".join(host.rsplit(".", 2)[-2:])
    if registrable in _REDIRECTOR_HOSTS:
        if registrable in _seen:        # a wrapper inside itself is a loop
            return None
        params = parse_qs(parts.query)
        for key in _NESTED_URL_PARAMS:
            for value in params.get(key, ()):
                if value.lower().startswith(("http://", "https://")):
                    return _publisher_link(value, _seen=_seen | {registrable})
        if _seen:
            return host, parts          # nothing further to unwrap: trail ends here
        return None
    return host, parts


def _publisher_key(origin: str) -> str:
    """The corroboration key for an origin: its publisher, not its hostname.

    ``uk.finance.yahoo.com`` and ``finance.yahoo.com`` are one newsroom, and
    keying on the full host counted them as two independent confirmations --
    the only registrable-domain collision in the live store (68,414 rows,
    2026-09-23), and exactly the EC-93 inflation this module exists to stop.

    Deliberately narrow in the other direction, because merging two genuine
    outlets would refuse a legitimate trade:

    * a two-label country suffix keeps three labels, so ``bbc.co.uk`` and
      ``telegraph.co.uk`` do not both become ``co.uk``;
    * on a shared host the tenant *is* the publisher, so
      ``alpha.substack.com`` stays itself;
    * anything that is not a lowercase hostname -- a feed name used as the
      fallback, or a ``<source>`` element's free text -- is returned untouched.

    ``origin_domain`` itself is not rewritten: the store keeps the host the
    link actually named. Only the key that corroboration counts is collapsed.
    """
    if not _HOSTNAME.fullmatch(origin):
        return origin
    labels = origin.split(".")
    keep = (3 if len(labels) >= 3 and len(labels[-1]) == 2
            and labels[-2] in _COUNTRY_SECOND_LEVEL else 2)
    registrable = ".".join(labels[-keep:])
    return origin if registrable in _SHARED_HOSTING_DOMAINS else registrable


def _origin_groups(items: Iterable[NewsItem]) -> dict[str, list[NewsItem]]:
    """Corroborating items grouped by independent originating publisher.

    Each origin is first keyed by its publisher (`_publisher_key`), so
    ``uk.finance.yahoo.com`` and ``finance.yahoo.com`` are one newsroom. Two
    publishers are then one when they carry the same distinctive article path.
    Measured on the live store: "Tesla's humanoid robot push gets a cold splash
    of reality from China" arrived under charlotteobserver.com, kansascity.com,
    miamiherald.com, newsobserver.com and sacbee.com, every link ending
    ``/news/business/article317333620.html`` -- one McClatchy article scored as
    five confirmations. It was the only path in 68,414 rows carried by more
    than one host, so the join is rare and, when it fires, is syndication.

    Each group is labelled by its alphabetically first key, so the label is
    the same whatever order the items arrived in.
    """
    parent: dict[str, str] = {}

    def find(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    by_article: dict[str, str] = {}
    members: dict[str, list[NewsItem]] = {}
    for item in items:
        if not item.corroborates:
            continue          # unknown origin: it confirms nothing, so it votes on nothing
        key = _publisher_key(item.origin)
        parent.setdefault(key, key)
        members.setdefault(key, []).append(item)
        article = item.article_key
        if article is None:
            continue
        a, b = find(by_article.setdefault(article, key)), find(key)
        if a != b:
            lo, hi = sorted((a, b))
            parent[hi] = lo

    groups: dict[str, list[NewsItem]] = {}
    for key, its in members.items():
        groups.setdefault(find(key), []).extend(its)
    return groups


@dataclass(frozen=True, slots=True)
class NewsItem:
    news_id: str
    source: str                    # the feed that delivered it
    title: str
    published_ts: dt.datetime | None
    ts_kind: TimestampKind = TimestampKind.PUBLISHED
    ts_precision: TimestampPrecision = TimestampPrecision.SECOND
    origin_domain: str | None = None   # who actually wrote it, if known
    url: str | None = None

    @property
    def origin(self) -> str:
        """Origination key for corroboration.

        Falls back to the delivering feed, which is honest for a publisher's own
        feed -- electrek.co's feed carries Electrek's reporting -- and is a lie
        for an aggregator, which is why `corroborates` exists.

        This is the literal origin. Deciding which origins are *independent*
        -- one newsroom's subdomains, one article syndicated under several
        hosts -- is `_origin_groups`'s job, not this property's.
        """
        return self.origin_domain or self.source

    @property
    def article_key(self) -> str | None:
        """The article's path on its publisher, when that path names one article.

        Used only to join origins that carry the same article (syndication).
        ``None`` -- no join -- when the link is absent, unreadable, or its last
        path segment is generic, so an unknown never merges two outlets.
        """
        link = _publisher_link(self.url)
        if link is None:
            return None
        path = link[1].path.rstrip("/")
        return path if _ARTICLE_SEGMENT.search(path.rsplit("/", 1)[-1]) else None

    @property
    def corroborates(self) -> bool:
        """Whether this item may count as an independent originating source.

        An aggregator with no readable publisher is an unknown origin, and an
        unknown origin confirms nothing. Falling back to its feed name let
        bing_news confirm stories on its own name at C = 0.30 -- 5 of the 18
        live clusters on 2026-09-09 -- while its own spec note says it can
        corroborate only through the originating domain.
        """
        return self.origin_domain is not None or self.source not in AGGREGATOR_SOURCES

    @property
    def reliability(self) -> float:
        """How much this source has earned, learned weight first.

        `SOURCE_RELIABILITY` is the prior -- a judgement made before any outcome
        was observed. Once a source has produced enough resolved trades to clear
        the sample floor, the calibrator's measured weight replaces it, and that
        weight is what makes this a loop rather than a mirror: until it was read
        here, `calibrate()` ran every cycle, was rendered on the dashboard, and
        changed no decision the bot ever made.

        The learned value is always derived from the frozen prior plus the whole
        observation history, never from the previous learned value. Compounding
        it would move a source all the way to its recent evidence over enough
        cycles, and the standing rule is that learning moves *part way* -- one
        unusual month must not erase a prior built over years.

        A primary-wire item (`WIRE_SOURCES`) takes the wire's weight only when
        Tesla is the issuer, i.e. the headline leads with Tesla
        (`issued_by_tesla`). Otherwise the weight is lowered to at most
        `THIRD_PARTY_WIRE_RELIABILITY`: ``min``, so a learned weight already
        below the cap keeps its lower number, and nothing here ever raises one.
        This one property is where `score_cluster` reads R and every origin's
        contribution to C, so no call site changes.
        """
        base = learned_reliability(self.source)
        if self.source in WIRE_SOURCES and not issued_by_tesla(self.title):
            return min(base, THIRD_PARTY_WIRE_RELIABILITY)
        return base

    @property
    def is_tier1(self) -> bool:
        return self.source in TIER1

    @property
    def title_hash(self) -> str:
        return title_hash(self.title)

    @property
    def is_relevant(self) -> bool:
        """Whether this item is actually about Tesla.

        General market feeds carry everything. Treating an unrelated CEO change
        as a Tesla signal is how a bot ends up trading on noise it cannot even
        explain afterwards.
        """
        if self.source in SYMBOL_SPECIFIC_SOURCES:
            return True
        return bool(_RELEVANCE.search(self.title))


def _class_for(item: NewsItem) -> EventClass:
    """This item's event class, telling `classify` when it is a filing.

    The flag existed, `FILING_8K` existed, the half-life table had an entry for
    it and a test asserted the whole path -- and the only caller in the codebase
    passed the title alone. See `FILING_SOURCES`.
    """
    return classify(item.title, is_filing=item.source in FILING_SOURCES)


@dataclass(slots=True)
class NewsCluster:
    cluster_id: str
    items: list[NewsItem] = field(default_factory=list)
    event_class: EventClass = EventClass.UNCLASSIFIED

    @property
    def first_seen(self) -> dt.datetime | None:
        stamps = [i.published_ts for i in self.items if i.published_ts]
        return min(stamps) if stamps else None

    @property
    def sources(self) -> set[str]:
        return {i.source for i in self.items}

    @property
    def origins(self) -> set[str]:
        """The independent publishers behind this cluster.

        Only items that may corroborate are counted, so the set the dashboard
        prints is the same set the score divides its confidence over. An
        aggregator whose publisher could not be read appears in neither, and
        one article syndicated under several hosts appears once.
        """
        return set(_origin_groups(self.items))

    @property
    def is_social_only(self) -> bool:
        return bool(self.sources) and self.sources <= SOCIAL_SOURCES


# --------------------------------------------------- cross-cycle memory
#
# `tick` calls `cluster_items` fresh every cycle (`engine.py`), and every
# cluster is rebuilt from nothing: nothing in this module remembered, across
# that call, when a story was first seen. Two defects followed from that,
# both found the same way -- reading the batch actually delivered, not an
# idealised one -- and both fixed with the same process-lifetime memory,
# reset on restart exactly like `_LEARNED_RELIABILITY` above.

_FIRST_SEEN_BY_NEWS_ID: dict[str, dt.datetime] = {}
"""The instant each news_id was first observed, protected against a re-stamp.

A feed that bumps an article's own published_ts on a later crawl -- a CMS
"last updated" stamp, a republish to the top of the feed -- used to reset
that story's decay clock: `NewsCluster.first_seen` read straight off
`published_ts`, so `D = 2 ** (-age / half_life)` scored the re-stamped
version as however old the NEW stamp said, not how long the story had
actually been public. See
`test_a_restamped_item_does_not_reset_its_own_decay_clock`.

Bounded by the same window `cluster_items` already uses to decide whether two
items are the same story (`window_s`): a forward move inside it reads as that
story's own clock being bumped, and is corrected back to the first instant
this process saw it. A forward move past it is too large to be a same-story
re-stamp -- treating it as one would be inventing data, which this system
does not do -- so it is accepted as a new observation and becomes the new
floor instead.
"""

_FIRST_SEEN_CAP = 20_000
# A soft cap so a process that runs for weeks does not grow this without
# bound. news_store.py's own measurement is ~12.6 genuinely new news_id
# values a cycle at the live 60s cadence, so this comfortably covers several
# days before the memory resets -- a degraded window, never a wrong answer.


def _protected_first_seen(news_id: str, published_ts: dt.datetime, window_s: float) -> dt.datetime:
    """This news_id's published_ts, clamped against a same-story re-stamp.

    See `_FIRST_SEEN_BY_NEWS_ID`.
    """
    if len(_FIRST_SEEN_BY_NEWS_ID) > _FIRST_SEEN_CAP:
        _FIRST_SEEN_BY_NEWS_ID.clear()
    cached = _FIRST_SEEN_BY_NEWS_ID.get(news_id)
    if cached is not None:
        forward = (published_ts - cached).total_seconds()
        if 0.0 < forward <= window_s:
            return cached
    _FIRST_SEEN_BY_NEWS_ID[news_id] = published_ts
    return published_ts


_CLUSTER_ID_BY_NEWS_ID: dict[str, str] = {}
"""The cluster_id a news_id has already been placed under, across cycles.

`cluster_items` used to mint `cluster_id` from whichever item happened to
start a cluster in THAT batch alone (`f"{item.title_hash}-{int(...)}"`). A
window sliding an old member out, or a genuinely earlier item arriving late,
changed which item that was -- so the same real story got a fresh id every
cycle it reseeded. `news_store.py` keys `news_cluster` on `cluster_id` with
`ON CONFLICT`, so a fresh id is not a merge, it is a new row: the
corroboration and score history the old one held is orphaned. See
`test_the_same_story_keeps_its_cluster_id_when_a_different_item_seeds_it`.

Once any member of a story carries a cluster_id, every future cluster
containing that member reuses it, however the batch reseeded around it --
protection that lasts exactly as long as at least one previously-seen member
keeps reappearing, which `news_store.py` measures as the common case (12.6
new news_id values a cycle against ~486 items polled).
"""

_CLUSTER_ID_CAP = 20_000


def _resolve_cluster_id(cluster: NewsCluster) -> str:
    """The stable id for this cluster: a previously-known member's, if any."""
    if len(_CLUSTER_ID_BY_NEWS_ID) > _CLUSTER_ID_CAP:
        _CLUSTER_ID_BY_NEWS_ID.clear()
    known = sorted(
        _CLUSTER_ID_BY_NEWS_ID[i.news_id]
        for i in cluster.items if i.news_id in _CLUSTER_ID_BY_NEWS_ID
    )
    resolved = known[0] if known else cluster.cluster_id
    for i in cluster.items:
        _CLUSTER_ID_BY_NEWS_ID[i.news_id] = resolved
    return resolved


def cluster_items(
    items: list[NewsItem],
    *,
    window_s: float = 10800.0,
    similarity: float = 0.12,
) -> list[NewsCluster]:
    """Group items telling the same story.

    Two items belong together when their headlines share enough content words
    and they arrived close enough in time. Similarity rather than exact matching
    is essential: outlets write different headlines about the same event, and
    matching on an exact hash produced one cluster per item, which meant no story
    ever had more than one source and no confidence score could clear its floor.

    The window is three hours because a story propagates across outlets over
    hours, not minutes.

    The 0.12 threshold is IDF-weighted, so it is not comparable to the 0.30 that
    preceded it -- weighting by distinctiveness lowers every score, including the
    real matches. It was chosen from the gap in a hand-labelled set drawn from
    466 live items: same-story pairs scored 0.135 to 0.345, unrelated pairs
    sharing only "tesla" and "cybercab" scored 0.082 to 0.091. Nothing sat
    between 0.091 and 0.135, and 0.12 is inside that gap. On plain Jaccard the
    two groups overlapped outright (0.250-0.455 against a flat 0.286), so no
    threshold could have separated them at all.

    Validated on the whole corpus rather than on the labelled pairs alone: seven
    clusters gained a second distinct source, up from three, the largest cluster
    stayed at five items, and reading all seven showed six were unambiguously the
    same event and the seventh was two preview pieces about the same launch.
    """
    ordered = sorted(
        [i for i in items if i.published_ts and i.is_relevant],
        key=lambda i: i.published_ts,
    )
    # Computed from the batch being clustered, so "common" means common in the
    # news this symbol is actually generating right now rather than in some
    # frozen table. On a day when every outlet is writing about a recall, the
    # word "recall" stops being evidence, which is correct.
    idf = build_idf(i.title for i in ordered)
    clusters: list[NewsCluster] = []
    for item in ordered:
        # Clamp before anything else touches this item, so the window-gap
        # check below, the cluster it joins or seeds, and the score this
        # cluster is later given all see the same protected instant. See
        # `_protected_first_seen`.
        item = replace(item, published_ts=_protected_first_seen(
            item.news_id, item.published_ts, window_s))
        best: NewsCluster | None = None
        best_score = similarity
        for c in clusters:
            gap = abs((item.published_ts - c.first_seen).total_seconds())
            if gap > window_s:
                continue
            score = max(title_similarity(item.title, other.title, idf)
                        for other in c.items)
            if score >= best_score:
                best, best_score = c, score
        if best is not None:
            best.items.append(item)
            # A cluster's class is revised as its members arrive, because a
            # cluster is ONE EVENT and any member that names it names the whole
            # thing. It used to be set once, from whichever item happened to
            # seed the cluster, and never revisited -- so a generic opener
            # ("Tesla Stock Has a Potential Catalyst Wall Street Can't Ignore")
            # kept three NHTSA stories filed under UNCLASSIFIED.
            #
            # Measured on the live store, 2026-09-18: the classifier recognises
            # 1,010 of 3,205 headlines, and 129 of 137 CLUSTERS were still
            # UNCLASSIFIED. At ~23 items per cluster the seed is usually the
            # generic one, so the class was decided by arrival order.
            #
            # That is not cosmetic. `score_cluster` reads
            # `HALF_LIFE_S.get(cluster.event_class, DEFAULT_HALF_LIFE_S)`, so
            # the class sets the decay of the recency term -- and recency
            # MULTIPLIES into confidence. A misfiled cluster is scored on the
            # wrong clock.
            #
            # First specific class wins, rather than last or most common:
            # `ordered` is sorted by publication time, so this is deterministic
            # and the earliest recognisable description of an event is the one
            # that stands. An already-classified cluster is never overwritten.
            if best.event_class is EventClass.UNCLASSIFIED:
                joined = _class_for(item)
                if joined is not EventClass.UNCLASSIFIED:
                    best.event_class = joined
        else:
            clusters.append(NewsCluster(
                cluster_id=f"{item.title_hash}-{int(item.published_ts.timestamp())}",
                items=[item], event_class=_class_for(item),
            ))
    for c in clusters:
        c.cluster_id = _resolve_cluster_id(c)
    return clusters


@dataclass(frozen=True, slots=True)
class ConfidenceBreakdown:
    r: float
    c: float
    d: float
    raw: float
    confidence: float
    capped_by: str | None = None

    @property
    def components(self) -> dict[str, float]:
        return {"R": self.r, "C": self.c, "D": self.d}


def score_cluster(
    cluster: NewsCluster,
    now: dt.datetime,
    *,
    ceiling: float = 1.0,
) -> ConfidenceBreakdown:
    """Confidence for one cluster, with every component preserved.

    ``ceiling`` is the capability level's confidence cap, so a degraded system
    cannot reach a high score and therefore trades less on its own.
    """
    if not cluster.items:
        return ConfidenceBreakdown(0.0, 0.0, 0.0, 0.0, 0.0, "empty")

    r = max(i.reliability for i in cluster.items)

    # Corroboration over ORIGINATING sources, so syndication does not inflate it.
    # The same grouping `NewsCluster.origins` prints, so the count the
    # dashboard shows is the count the score used.
    best_by_origin = {origin: max(i.reliability for i in its)
                      for origin, its in _origin_groups(cluster.items).items()}
    if any(i.is_tier1 for i in cluster.items):
        c = 1.0
    else:
        prod = 1.0
        for rel in best_by_origin.values():
            prod *= 1.0 - 0.6 * rel
        c = 1.0 - prod

    half_life = HALF_LIFE_S.get(cluster.event_class, DEFAULT_HALF_LIFE_S)
    first = cluster.first_seen
    age = max((now - first).total_seconds(), 0.0) if first else 0.0
    d = 2.0 ** (-age / half_life)

    raw = r * c * d
    conf = min(raw, 1.0)
    capped_by = None
    # Belt and braces. Social priors are already 0.20, so this rarely binds, but
    # the cap must hold even if a prior is later raised: a message-board surge
    # must never on its own clear the action threshold.
    if cluster.is_social_only and conf > SOCIAL_CONFIDENCE_CAP:
        conf, capped_by = SOCIAL_CONFIDENCE_CAP, "social_only"
    if conf > ceiling:
        conf, capped_by = ceiling, "capability_level"
    return ConfidenceBreakdown(r=r, c=c, d=d, raw=raw, confidence=conf, capped_by=capped_by)
