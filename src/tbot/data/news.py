"""News items, clustering, and the confidence score.

The score is the thing that decides whether the bot acts, so its construction is
deliberately explicit and every component is stored for later back-testing.

    confidence(cluster) = R x C x D,  clipped to [0, 1]

* **R** — source reliability, the maximum prior over the cluster's sources.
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
import re
from dataclasses import dataclass, field
from enum import StrEnum

__all__ = [
    "SYMBOL_SPECIFIC_SOURCES",
    "title_similarity",
    "title_tokens",
    "TimestampKind",
    "TimestampPrecision",
    "EventClass",
    "SOURCE_RELIABILITY",
    "HALF_LIFE_S",
    "SOCIAL_SOURCES",
    "NewsItem",
    "NewsCluster",
    "normalise_title",
    "title_hash",
    "classify",
    "cluster_items",
    "score_cluster",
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
SOURCE_RELIABILITY: dict[str, float] = {
    "reuters_business": 0.80,
    "investing_com": 0.60,
    "benzinga": 0.70,
    "nasdaq_tsla": 0.65,
    "yahoo_topstories": 0.65,
    "sec_edgar": 1.00,
    "nasdaq_halts": 1.00,
    "fred": 1.00,
    "nhtsa": 0.95,
    "alpaca_news": 0.80,
    "cnbc": 0.75,
    "marketwatch": 0.75,
    "x_syndication": 0.70,
    "yahoo_finance": 0.65,
    "nasdaq_rss": 0.65,
    "gdelt": 0.55,
    "electrek": 0.60,
    "teslarati": 0.60,
    "seeking_alpha": 0.50,
    "polymarket": 0.50,
    "google_news": 0.65,
    # Primary wires carry the company's own words, so they rank above outlets
    # that rewrite them. Aggregators rank low because they add no independent
    # confirmation, and corroboration already counts originating domains.
    "pr_newswire": 0.85,
    "business_wire": 0.85,
    "globe_newswire": 0.85,
    "inside_evs": 0.60,
    "cleantechnica": 0.55,
    "not_a_tesla_app": 0.50,
    "motley_fool": 0.45,
    "bing_news": 0.50,
    "stocktwits": 0.20,
    "reddit": 0.20,
}

TIER1 = frozenset({"sec_edgar", "nasdaq_halts", "fred", "nhtsa"})
SOCIAL_SOURCES = frozenset({"stocktwits", "reddit"})
SOCIAL_CONFIDENCE_CAP = 0.30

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
SYMBOL_SPECIFIC_SOURCES = frozenset({
    "yahoo_finance", "yahoo_topstories", "seeking_alpha", "electrek",
    "teslarati", "stocktwits", "sec_edgar", "nasdaq_tsla",
})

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


def title_similarity(a: str, b: str) -> float:
    """Jaccard overlap of content words, between 0 and 1.

    Exact-hash matching was the original approach and it failed completely in
    live use: 269 news items produced 268 clusters, because outlets do not write
    identical headlines about the same story. Without grouping there is never any
    corroboration, so every confidence score collapsed to zero and the bot could
    never act.
    """
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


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
        """Origination key for corroboration. Falls back to the delivering feed."""
        return self.origin_domain or self.source

    @property
    def reliability(self) -> float:
        return SOURCE_RELIABILITY.get(self.source, 0.30)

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
        return {i.origin for i in self.items}

    @property
    def is_social_only(self) -> bool:
        return bool(self.sources) and self.sources <= SOCIAL_SOURCES


def cluster_items(
    items: list[NewsItem],
    *,
    window_s: float = 10800.0,
    similarity: float = 0.30,
) -> list[NewsCluster]:
    """Group items telling the same story.

    Two items belong together when their headlines share enough content words
    and they arrived close enough in time. Similarity rather than exact matching
    is essential: outlets write different headlines about the same event, and
    matching on an exact hash produced one cluster per item, which meant no story
    ever had more than one source and no confidence score could clear its floor.

    The window is three hours because a story propagates across outlets over
    hours, not minutes.
    """
    ordered = sorted(
        [i for i in items if i.published_ts and i.is_relevant],
        key=lambda i: i.published_ts,
    )
    clusters: list[NewsCluster] = []
    for item in ordered:
        best: NewsCluster | None = None
        best_score = similarity
        for c in clusters:
            gap = abs((item.published_ts - c.first_seen).total_seconds())
            if gap > window_s:
                continue
            score = max(title_similarity(item.title, other.title) for other in c.items)
            if score >= best_score:
                best, best_score = c, score
        if best is not None:
            best.items.append(item)
        else:
            clusters.append(NewsCluster(
                cluster_id=f"{item.title_hash}-{int(item.published_ts.timestamp())}",
                items=[item], event_class=classify(item.title),
            ))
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
    best_by_origin: dict[str, float] = {}
    for item in cluster.items:
        best_by_origin[item.origin] = max(best_by_origin.get(item.origin, 0.0), item.reliability)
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
    if cluster.is_social_only:
        # Belt and braces. Social priors are already 0.20, so this rarely binds,
        # but the cap must hold even if a prior is later raised: a message-board
        # surge must never on its own clear the action threshold.
        if conf > SOCIAL_CONFIDENCE_CAP:
            conf, capped_by = SOCIAL_CONFIDENCE_CAP, "social_only"
    if conf > ceiling:
        conf, capped_by = ceiling, "capability_level"
    return ConfidenceBreakdown(r=r, c=c, d=d, raw=raw, confidence=conf, capped_by=capped_by)
