"""The pure half of the watch-only pre-market call (DESIGN-premarket-predictor
2026-09-28, sections 3-5 and 7.3).

**Watch-only.** Nothing here places, sizes, limits or refuses an order, and
nothing in the trading path imports this module (design section 8, pinned by
``test_the_premarket_predictor_imported_a_trading_module``). It answers one
question a morning -- "which way will TSLA go in its first fifteen minutes?" --
so that a report can say, after enough mornings, whether the answer beat
chance after costs.

**Pure means no clock, no network and no disk.** Every function takes the
instant it is to judge as an argument, and every timestamp is timezone-aware:
a naive one is an error, not a default-to-UTC.

The rule, ``premarket-gap-news/v1``, is a deterministic follow-the-gap rule
with a news veto, evaluated against its own mirror (fade the gap). Every
parameter is a constant below and is stored with each row; changing any of them
means a new :data:`RULE_VERSION`, which starts a new study
(``test_a_rule_constant_changed_without_a_new_rule_version``).

**Unknown is not zero.** A missing gap or unknown news health produces NO CALL,
never a default direction. A missing optional input is ``None`` with the reason.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass

from tbot.data.bars import BarSeries
from tbot.data.quote import ExtendedQuote, _extended_window
from tbot.market_calendar import ET, Session, session_for
from tbot.shadow_learning.compute.opening_drive import official_open_price

__all__ = [
    "CALL_WINDOW_MIN",
    "COST_DELTA",
    "COST_ROUND_TRIP_USD",
    "GAP_MAX_AGE_S",
    "GAP_MIN",
    "GAP_SOURCE",
    "GEX_SOURCE",
    "GRADE_RETRY_BACKOFF_S",
    "LOOKS",
    "NEWS_MIN_CONF",
    "NEWS_OK_WITHIN_MIN",
    "OUTAGE_REASONS",
    "OUTAGE_STREAK_WARN",
    "OUTCOME_WINDOW_MIN",
    "RULE_VERSION",
    "SHARES_PER_CONTRACT",
    "BarsRead",
    "Decision",
    "EventMark",
    "GapQuote",
    "GapReading",
    "GexReading",
    "GexRow",
    "NewsFeedState",
    "NewsReading",
    "NewsVote",
    "Outcome",
    "base_rate",
    "break_even",
    "call_window",
    "classify_move",
    "cost_fraction",
    "decide",
    "gap_quote_from_extended",
    "grade_due_at",
    "lead_seconds",
    "measure_outcome",
    "news_window_start",
    "params_fingerprint",
    "params_json",
    "previous_session",
    "read_gap",
    "read_gex",
    "read_news",
    "result_for",
    "rule_params",
]

# --------------------------------------------------------------- the rule

RULE_NAME = "premarket-gap-news"
RULE_VERSION = "premarket-gap-news/v1"
"""The study's identity. Rows from two versions are never pooled (CC27)."""

CALL_WINDOW_MIN = 5
"""The call window is ``[open - 5 min, open)``: the operator's "about 09:25",
about five cycles at 60 s."""

GAP_MAX_AGE_S = 600.0
"""ASSUMPTION, UNVERIFIED. M-P1 and M-P2 measure the real age of a pre-market
print; TSLA trades heavily at 09:25 so this should be loose."""

GAP_MIN = 0.0030
"""The 30 bp the opening drive treated as a move when this was pre-registered. Not tuned on
outcomes. **Deliberately NOT ``opening_drive_move_threshold``** (DRIVE-TRIGGER, 13 Oct 2026: that
key is 0.15% on paper now): the call's gap threshold is part of the registered predictor and of
every recorded call's provenance (``gap_min`` below), and a number that followed a trading key
would make the predictor's record change meaning with a trading decision. It is declared
independent by ``test_a_hard_coded_point_three_percent_survived_the_key_change``."""

NEWS_MIN_CONF = 0.20
"""Pre-ceiling. Measured rare: 50 of 3,912 clusters since 14 Sep."""

NEWS_OK_WITHIN_MIN = 60
"""At least one non-social feed answered within the hour."""

OUTCOME_WINDOW_MIN = 15
"""The operator's "first 10-15 minutes", graded at about 09:46."""

COST_ROUND_TRIP_USD = 46.00
"""Top of CLAUDE.md section 4's measured $15-46 per round trip. Pessimistic by
construction."""

COST_DELTA = 0.5
"""An ATM option's delta. ASSUMPTION."""

SHARES_PER_CONTRACT = 100

LOOKS: tuple[int, ...] = (30, 45, 60)
"""Graded calls at which a verdict is computed, and only then."""

GAP_SOURCE = "stockanalysis_extended"
"""Operator decision D1: Webull could not supply a pre-market price, so the
StockAnalysis extended quote is the gap source. Part of the rule's identity:
switching source starts a new study."""

GEX_SOURCE = "webull_chain"
"""The only chain source after the Cboe removal. GEX does not vote, but the
pre-registered GEX stratum must not mix sources: two sources put zero gamma
$6.22 apart on one book."""

# -------------------------------------------------- outside the rule's identity
OUTAGE_STREAK_WARN = 2
"""Consecutive sessions ended by an input outage before the page and the log
raise an alarm. Changes no call, no grade and no verdict, so it is not part of
:data:`RULE_VERSION`."""

GRADE_RETRY_BACKOFF_S = 300.0
"""Between two grading attempts on one row. Operational, not part of the rule:
the paper drive window is already open when grading starts (about 09:46; it
opens at 09:31 by default, `opening_drive_first_entry_min`) and a failing
endpoint must not add a timeout to every cycle of it."""

FINAL_BAR_GRACE_S = 60.0
"""How long after a bar's close the vendor is still allowed to be revising it.
A bar stamped 09:44 closes at 09:45 and is treated as final from 09:46."""

OUTAGE_REASONS = {"no_usable_gap": "gap_source_down", "news_unknown": "news_source_down"}
"""The final reasons that mean an input was missing, and the alarm each raises.
``small_gap`` and ``news_disagrees`` are quiet or contrary markets, not missing
data, and raise nothing."""

PROVISIONAL_REASONS = frozenset({"no_usable_gap", "news_unknown"})


def rule_params() -> dict[str, object]:
    """Every pre-registered constant, exactly as stored with each row."""
    return {
        "rule_version": RULE_VERSION,
        "call_window_min": CALL_WINDOW_MIN,
        "gap_max_age_s": GAP_MAX_AGE_S,
        "gap_min": GAP_MIN,
        "news_min_conf": NEWS_MIN_CONF,
        "news_ok_within_min": NEWS_OK_WITHIN_MIN,
        "outcome_window_min": OUTCOME_WINDOW_MIN,
        "cost_round_trip_usd": COST_ROUND_TRIP_USD,
        "cost_delta": COST_DELTA,
        "shares_per_contract": SHARES_PER_CONTRACT,
        "looks": list(LOOKS),
        "gap_source": GAP_SOURCE,
        "gex_source": GEX_SOURCE,
    }


def params_json() -> str:
    return json.dumps(rule_params(), sort_keys=True, separators=(",", ":"))


def params_fingerprint() -> str:
    """A short digest of :func:`rule_params`. A test pins it per version, so a
    constant changed without a new :data:`RULE_VERSION` fails the build."""
    return hashlib.sha256(params_json().encode()).hexdigest()[:16]


# ------------------------------------------------------------------ windows

def _aware(ts: dt.datetime, label: str) -> dt.datetime:
    if ts.tzinfo is None:
        raise ValueError(f"{label} must be timezone-aware")
    return ts


def call_window(session: Session) -> tuple[dt.datetime, dt.datetime]:
    """``(start, open)``: half-open, strict at the open (P3)."""
    return session.open - dt.timedelta(minutes=CALL_WINDOW_MIN), session.open


def previous_session(day: dt.date) -> Session | None:
    """The trading session before ``day``, from the exchange calendar.

    A Monday's is Friday's, or Thursday's after a Friday holiday. ``None`` after
    ten calendar days without one -- the question is abandoned, not guessed.
    """
    for back in range(1, 11):
        session = session_for(day - dt.timedelta(days=back))
        if session is not None:
            return session
    return None


def news_window_start(session: Session) -> dt.datetime | None:
    """Where overnight news begins: the previous session's close, never "24
    hours ago" (CC6). A Monday's window starts at Friday 16:00, or at 13:00
    after an early close."""
    prior = previous_session(session.date)
    return None if prior is None else prior.close


def lead_seconds(session: Session, called_at: dt.datetime) -> float:
    """``open - called_at``: how much pre-market a call had seen (section 4.2)."""
    return (session.open - _aware(called_at, "called_at")).total_seconds()


def grade_due_at(session: Session) -> dt.datetime:
    """The first instant the bar at ``open + 14 min`` is final.

    Always ``session.open + offset``, never a UTC clock time (CC39): the open is
    13:30Z under daylight time and 14:30Z after the clocks change, and a fixed
    13:44Z end bar on 2 Nov is an 08:44 ET pre-market bar.
    """
    return (session.open + dt.timedelta(minutes=OUTCOME_WINDOW_MIN)
            + dt.timedelta(seconds=FINAL_BAR_GRACE_S))


# ------------------------------------------------------------------- the gap

@dataclass(frozen=True, slots=True)
class GapQuote:
    """One response from one source: the latest pre-market trade and the prior
    regular close. Each field names the source that supplied it, so a gap
    computed across two providers is refused (CC11) rather than trusted."""

    price: float | None
    price_at: dt.datetime | None
    price_source: str
    prior_close: float | None
    prior_close_source: str


def gap_quote_from_extended(quote: ExtendedQuote | None) -> GapQuote | None:
    """Read a StockAnalysis :class:`ExtendedQuote` as a :class:`GapQuote`.

    ``extended`` is the price, never :attr:`ExtendedQuote.last`: ``last`` falls
    back to the regular close, which would present the close as a pre-market
    trade. ``None`` in, ``None`` out.
    """
    if quote is None:
        return None
    return GapQuote(price=quote.extended, price_at=quote.extended_at,
                    price_source=GAP_SOURCE, prior_close=quote.close,
                    prior_close_source=GAP_SOURCE)


@dataclass(frozen=True, slots=True)
class GapReading:
    gap: float | None
    price: float | None
    price_at: dt.datetime | None
    age_s: float | None
    prior_close: float | None
    source: str | None
    usable: bool
    why: str
    """``""`` when usable, else one of: ``no provider``, ``mixed sources``,
    ``wrong source``, ``no print``, ``naive stamp``, ``future stamp``,
    ``not pre-market``, ``too old``, ``no prior close``."""


def read_gap(quote: GapQuote | None, session: Session,
             called_at: dt.datetime) -> GapReading:
    """Gap = the latest pre-market print / prior close - 1, or the reason not.

    Usable only when (a) the print is a **pre-market** trade of today -- not an
    after-hours print replayed overnight (CC12); (b) it is stamped at or before
    ``called_at`` (CC13) and no more than :data:`GAP_MAX_AGE_S` before it; and
    (c) the prior close is present and positive. Price and close must come from
    one source, and it must be the rule's :data:`GAP_SOURCE` (CC11).
    """
    _aware(called_at, "called_at")

    def out(why: str, *, gap: float | None = None, age: float | None = None) -> GapReading:
        return GapReading(
            gap=gap, price=None if quote is None else quote.price,
            price_at=None if quote is None else quote.price_at, age_s=age,
            prior_close=None if quote is None else quote.prior_close,
            source=None if quote is None else quote.price_source,
            usable=not why, why=why)

    if quote is None:
        return out("no provider")
    if quote.price_source != quote.prior_close_source:
        return out("mixed sources")
    if quote.price_source != GAP_SOURCE:
        return out("wrong source")
    if quote.price is None or not math.isfinite(quote.price) or quote.price <= 0:
        return out("no print")
    if quote.price_at is None:
        return out("no print")
    if quote.price_at.tzinfo is None:
        return out("naive stamp")
    if quote.price_at > called_at:
        return out("future stamp")
    age = (called_at - quote.price_at).total_seconds()
    window = _extended_window(session.date)
    pre_start = window[0] if window is not None else None
    # From today's pre-market start to the open: a print from another date, or
    # the 19:59 after-hours print the vendor replays all night, is outside it.
    if (pre_start is None or quote.price_at < pre_start
            or quote.price_at >= session.open):
        return out("not pre-market", age=age)
    if age > GAP_MAX_AGE_S:
        return out("too old", age=age)
    if (quote.prior_close is None or not math.isfinite(quote.prior_close)
            or quote.prior_close <= 0):
        return out("no prior close", age=age)
    return out("", gap=quote.price / quote.prior_close - 1.0, age=age)


# ---------------------------------------------------------------------- news

@dataclass(frozen=True, slots=True)
class NewsVote:
    """One news cluster as the rule sees it: direction and **pre-ceiling**
    confidence. The capability ceiling is a trading cap, not evidence: at L0 it
    is 0.0 and would zero every overnight headline (CC7)."""

    cluster_id: str
    direction: str            # "up" | "down" | "unclear"
    confidence: float
    first_seen: dt.datetime | None
    social: bool


@dataclass(frozen=True, slots=True)
class NewsFeedState:
    source: str
    social: bool
    last_success: dt.datetime | None


@dataclass(frozen=True, slots=True)
class NewsReading:
    ok: bool
    why: str
    net: float | None
    up: int
    down: int
    unclear: int
    social_up: int | None
    social_down: int | None
    social_unclear: int | None
    social_up_conf: float | None
    social_down_conf: float | None
    social_unclear_conf: float | None
    """The six social tallies are ``None`` (unknown, NULL in the record) when no social source
    answered within :data:`NEWS_OK_WITHIN_MIN` and no social cluster is in the window: a source that
    is OFF (StockTwits shipped disabled, F-SW1) is not "up 0 / down 0 / unclear 0" (L-5 (c), the
    G5 review's D13). A source that answered and found nothing is a measured zero."""
    entries: tuple[dict, ...]
    """In-window non-social clusters: id, direction, confidence, first_seen."""


def _news_healthy(feeds: Sequence[NewsFeedState] | None,
                  called_at: dt.datetime) -> tuple[bool, str]:
    if feeds is None:
        return False, "no news health provider"
    horizon = dt.timedelta(minutes=NEWS_OK_WITHIN_MIN)
    for feed in feeds:
        if feed.social or feed.last_success is None:
            continue
        if feed.last_success.tzinfo is None or feed.last_success > called_at:
            continue
        if called_at - feed.last_success <= horizon:
            return True, ""
    return False, (f"no non-social news source has answered within "
                   f"{NEWS_OK_WITHIN_MIN} minutes")


def _social_answered(feeds: Sequence[NewsFeedState] | None, called_at: dt.datetime) -> bool:
    """Whether a SOCIAL feed answered within the hour (the horizon :func:`_news_healthy` gives the
    non-social ones). A feed never heard from, one whose answer is dated after the call, and one
    that carries no zone are not answers."""
    horizon = dt.timedelta(minutes=NEWS_OK_WITHIN_MIN)
    for feed in feeds or ():
        if not feed.social or feed.last_success is None:
            continue
        if feed.last_success.tzinfo is None or feed.last_success > called_at:
            continue
        if called_at - feed.last_success <= horizon:
            return True
    return False


def read_news(votes: Sequence[NewsVote] | None,
              feeds: Sequence[NewsFeedState] | None,
              session: Session, called_at: dt.datetime) -> NewsReading:
    """Overnight news, from the previous session's close to ``called_at``.

    ``net`` is the sum of ``sign(direction) * confidence`` over non-social
    clusters that are directional (up or down) with confidence at least
    :data:`NEWS_MIN_CONF`. Social-only clusters never vote (CC8) and an
    ``unclear`` cluster never counts however confident (CC9). When no
    non-social feed has answered lately the reading is **unknown** and ``net``
    is ``None``: no news is not the same as no news *seen* (CC10).

    The social tallies follow the same rule (L-5 (c)): known (an integer, possibly 0) when a social
    feed answered within the hour or a social cluster is in the window, else ``None``. Nothing
    votes on them either way.
    """
    _aware(called_at, "called_at")
    healthy, why = _news_healthy(feeds, called_at)
    start = news_window_start(session)
    if start is None:
        healthy, why = False, "no previous session to start the news window"
    if votes is None:
        healthy, why = False, why or "no clusters provider"
        votes = ()

    up = down = unclear = 0
    s_up = s_down = s_unc = 0
    s_up_c = s_down_c = s_unc_c = 0.0
    social_seen = False
    net = 0.0
    entries: list[dict] = []
    for v in sorted(votes, key=lambda x: x.cluster_id):
        seen = v.first_seen
        if seen is None or seen.tzinfo is None:
            continue
        if start is not None and seen < start:
            continue
        if seen > called_at:
            continue
        if v.social:
            social_seen = True
            if v.direction == "up":
                s_up += 1
                s_up_c += v.confidence
            elif v.direction == "down":
                s_down += 1
                s_down_c += v.confidence
            else:
                s_unc += 1
                s_unc_c += v.confidence
            continue
        entries.append({"cluster_id": v.cluster_id, "direction": v.direction,
                        "confidence": v.confidence,
                        "first_seen": seen.isoformat()})
        if v.direction == "up":
            up += 1
        elif v.direction == "down":
            down += 1
        else:
            unclear += 1
        if v.direction in ("up", "down") and v.confidence >= NEWS_MIN_CONF:
            net += v.confidence if v.direction == "up" else -v.confidence
    social_known = social_seen or _social_answered(feeds, called_at)
    return NewsReading(
        ok=healthy, why=why, net=net if healthy else None,
        up=up, down=down, unclear=unclear,
        social_up=s_up if social_known else None,
        social_down=s_down if social_known else None,
        social_unclear=s_unc if social_known else None,
        social_up_conf=s_up_c if social_known else None,
        social_down_conf=s_down_c if social_known else None,
        social_unclear_conf=s_unc_c if social_known else None,
        entries=tuple(entries))


# ----------------------------------------------------------------------- gex

@dataclass(frozen=True, slots=True)
class GexRow:
    snapshot_ts: dt.datetime
    source: str | None
    oi_asof: str | None
    zero_gamma_level: float | None
    call_wall: float | None
    put_wall: float | None
    total_gex: float | None


@dataclass(frozen=True, slots=True)
class GexReading:
    usable: bool
    why: str
    """``""`` when usable, else ``gex_none``, ``gex_stale`` or ``gex_future``."""
    snapshot_ts: dt.datetime | None
    source: str | None
    oi_asof: str | None
    age_s: float | None
    zero_gamma_level: float | None
    call_wall: float | None
    put_wall: float | None
    total_gex: float | None


def read_gex(rows: Sequence[GexRow], session: Session,
             called_at: dt.datetime) -> GexReading:
    """The newest :data:`GEX_SOURCE` row, judged on ``snapshot_ts``.

    Never ``recorded_at``: it is rewritten on every upsert, so the weekend's
    Friday book keeps moving (F25). Rows from any other source are never read
    (F24). Usable only when ``previous session's open <= snapshot_ts <=
    called_at``; a row stamped after the call is ``gex_future`` (CC34) and is
    not used even though an older, usable row may exist beneath it -- the older
    one is used when there is one. Levels are recorded only when usable; the
    stamp and age are recorded either way.
    """
    _aware(called_at, "called_at")
    mine = [r for r in rows if r.source == GEX_SOURCE and r.snapshot_ts.tzinfo is not None]
    none = GexReading(False, "gex_none", None, None, None, None,
                      None, None, None, None)
    if not mine:
        return none
    seen = [r for r in mine if r.snapshot_ts <= called_at]
    if not seen:
        newest = max(mine, key=lambda r: r.snapshot_ts)
        return GexReading(False, "gex_future", newest.snapshot_ts, newest.source,
                          newest.oi_asof, None, None, None, None, None)
    row = max(seen, key=lambda r: r.snapshot_ts)
    age = (called_at - row.snapshot_ts).total_seconds()
    prior = previous_session(session.date)
    if prior is None or row.snapshot_ts < prior.open:
        return GexReading(False, "gex_stale", row.snapshot_ts, row.source,
                          row.oi_asof, age, None, None, None, None)
    return GexReading(True, "", row.snapshot_ts, row.source, row.oi_asof, age,
                      row.zero_gamma_level, row.call_wall, row.put_wall,
                      row.total_gex)


@dataclass(frozen=True, slots=True)
class EventMark:
    """A scheduled event in the morning's window, as recorded."""

    name: str
    kind: str
    at: dt.datetime
    confirmed: bool


# ------------------------------------------------------------------ the rule

@dataclass(frozen=True, slots=True)
class Decision:
    call: str            # "up" | "down" | "no_call"
    reason: str
    final: bool
    detail: str = ""


def decide(gap: GapReading, news: NewsReading) -> Decision:
    """``premarket-gap-news/v1``, in its pre-registered order.

    1. unusable gap -> NO CALL ``no_usable_gap`` (provisional);
    2. unknown news health -> NO CALL ``news_unknown`` (provisional);
    3. ``|gap| < GAP_MIN`` -> NO CALL ``small_gap`` (final);
    4. follow the gap's sign;
    5. news opposing that direction -> NO CALL ``news_disagrees`` (final);
    6. otherwise CALL (final).

    A provisional NO CALL may be re-evaluated by a later cycle before the open;
    a usable NO CALL is never re-rolled into a call (CC4).
    """
    if not gap.usable or gap.gap is None:
        return Decision("no_call", "no_usable_gap", False, gap.why)
    if not news.ok or news.net is None:
        return Decision("no_call", "news_unknown", False, news.why)
    if abs(gap.gap) < GAP_MIN:
        return Decision("no_call", "small_gap", True,
                        f"|gap| {abs(gap.gap):.4%} < {GAP_MIN:.2%}")
    direction = 1.0 if gap.gap > 0 else -1.0
    if news.net * direction < 0:
        return Decision("no_call", "news_disagrees", True,
                        f"news net {news.net:+.3f} opposes the gap")
    return Decision("up" if direction > 0 else "down", "follow_gap", True,
                    f"gap {gap.gap:+.4%}, news net {news.net:+.3f}")


# ------------------------------------------------------------------- outcome

@dataclass(frozen=True, slots=True)
class BarsRead:
    """One series from one source: the only shape the grader accepts, so an
    entry and an exit can never come from two providers (CC16)."""

    series: BarSeries
    source: str


def cost_fraction(open_price: float) -> float:
    """The toll as a fraction of the underlying: about 24 bp at $380."""
    return COST_ROUND_TRIP_USD / (SHARES_PER_CONTRACT * COST_DELTA * open_price)


def classify_move(move: float, cost_frac: float) -> str:
    """``up``/``down`` only when the move pays the toll; otherwise ``flat``."""
    if move >= cost_frac:
        return "up"
    if move <= -cost_frac:
        return "down"
    return "flat"


def result_for(call: str, outcome: str | None) -> str:
    """``right``/``wrong``/``flat`` for a call; ``not_scored`` for anything else.

    ``flat`` is not a win: it is a morning that did not pay its toll (CC20). A
    NO CALL is never a miss (CC21).
    """
    if call not in ("up", "down") or outcome is None:
        return "not_scored"
    if outcome == "flat":
        return "flat"
    return "right" if outcome == call else "wrong"


@dataclass(frozen=True, slots=True)
class Outcome:
    graded: bool
    why: str
    """When not graded: ``no series``, ``wrong symbol``, ``missing_open_bar``,
    ``missing_end_bar`` or ``bad_open``. Empty when graded."""
    open_price: float | None = None
    first_close: float | None = None
    end_price: float | None = None
    move: float | None = None
    move_tradeable: float | None = None
    cost_frac: float | None = None
    outcome: str | None = None


def _bar_at(series: BarSeries, ts: dt.datetime):
    target = ts.astimezone(ET)
    for bar in series.bars:
        if bar.ts.astimezone(ET) == target:
            return bar
    return None


def measure_outcome(series: BarSeries | None, session: Session, now: dt.datetime,
                    *, symbol: str | None = None) -> Outcome:
    """What TSLA did from the official open to ``open + 15 min``.

    Entry is :func:`official_open_price` -- the open of the bar stamped exactly
    at the session open, so the predictor and the opening drive can never
    disagree about the official open. Exit is the close of the bar stamped at
    ``open + 14 min``. A **different** bar is never substituted: measuring from
    09:35 because 09:30 is missing is the mistake ``official_open_price``'s
    docstring names (CC14). Only bars that have closed and settled are used
    (CC15), from **one** series (CC16).
    """
    _aware(now, "now")
    if series is None:
        return Outcome(False, "no series")
    if symbol is not None and series.symbol.upper() != symbol.upper():
        return Outcome(False, "wrong symbol")
    # A bar stamped T covers [T, T + interval). Judge finality a grace period
    # late: the vendor publishes the bar still forming and revises it.
    settled = series.closed_only(now - dt.timedelta(seconds=FINAL_BAR_GRACE_S))
    open_price = official_open_price(settled, session)
    if open_price is None:
        return Outcome(False, "missing_open_bar")
    if not math.isfinite(open_price) or open_price <= 0:
        return Outcome(False, "bad_open")
    end_bar = _bar_at(settled, session.open + dt.timedelta(
        minutes=OUTCOME_WINDOW_MIN - 1))
    if end_bar is None or not math.isfinite(end_bar.close) or end_bar.close <= 0:
        return Outcome(False, "missing_end_bar", open_price=open_price)
    first = _bar_at(settled, session.open)
    first_close = first.close if first is not None else None
    move = end_bar.close / open_price - 1.0
    tradeable = (end_bar.close / first_close - 1.0
                 if first_close is not None and first_close > 0 else None)
    cost = cost_fraction(open_price)
    return Outcome(True, "", open_price=open_price, first_close=first_close,
                   end_price=end_bar.close, move=move, move_tradeable=tradeable,
                   cost_frac=cost, outcome=classify_move(move, cost))


# ---------------------------------------------------------- base rate, toll

def base_rate(calls: Sequence[str], moves: Sequence[float],
              costs: Sequence[float]) -> float | None:
    """The hit rate a claim's calls would have, with their direction carrying no
    information (design section 7.3; CC22, CC36).

    ``calls`` are this **claim's** calls (the mirror passes the rule's, flipped),
    one per morning of the look, ``moves`` and ``costs`` the same mornings'
    outcome and toll. Exactly:

    * ``p_up`` = mornings with ``move >= cost`` over **all n** mornings of the
      look; ``p_dn`` = mornings with ``move <= -cost`` over the same n. Flat
      mornings are in the denominator and in neither numerator;
    * the weights are this claim's own ``n_up`` and ``n_dn``;
    * ``base = (n_up * p_up + n_dn * p_dn) / n``.

    The shares come from the whole look, never from a call's own subgroup: "the
    share of the up-call mornings that rose" *is* the rule's hit rate on its up
    calls, and a base built that way equals ``wins / n`` for every deterministic
    rule -- a Wilson lower bound sits strictly below its own point estimate, so
    nothing could ever be admitted. ``None`` on an empty sample.
    """
    n = len(calls)
    if n == 0 or not (len(moves) == len(costs) == n):
        return None
    p_up = sum(1 for m, c in zip(moves, costs, strict=True) if m >= c) / n
    p_dn = sum(1 for m, c in zip(moves, costs, strict=True) if m <= -c) / n
    n_up = sum(1 for c in calls if c == "up")
    n_dn = sum(1 for c in calls if c == "down")
    return (n_up * p_up + n_dn * p_dn) / n


def break_even(calls: Sequence[str], moves: Sequence[float],
               costs: Sequence[float]) -> float | None:
    """The hit rate at which this claim stops losing money, from its **own**
    payoffs -- mean loss / (mean win + mean loss) -- never a constant.

    ``payoff = sign(call) * move - cost``; a win has ``payoff >= 0``. No losses
    means every trade paid (0.0); no wins means none could (1.0). ``None`` on
    an empty sample.
    """
    wins: list[float] = []
    losses: list[float] = []
    for call, move, cost in zip(calls, moves, costs, strict=True):
        sign = 1.0 if call == "up" else -1.0
        payoff = sign * move - cost
        (wins if payoff >= 0 else losses).append(abs(payoff))
    if not wins and not losses:
        return None
    if not losses:
        return 0.0
    if not wins:
        return 1.0
    mean_win = sum(wins) / len(wins)
    mean_loss = sum(losses) / len(losses)
    return mean_loss / (mean_win + mean_loss)

