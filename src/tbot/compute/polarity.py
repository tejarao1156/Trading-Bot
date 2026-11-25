"""Which way does this headline point?

The bot could not buy a call. ``DIRECTIONAL_PRIOR`` mapped 6 of 14 event classes
and **none of them to UP**, so every good-news class — deliveries, production,
robotaxi, analyst upgrades — fell through to UNCLEAR, which is a hard gate. The
system was structurally a bad-news, put-only machine, and half the strategy was
unreachable.

The naive repair is to map ``DELIVERIES`` to UP. That is wrong, and the existing
comment in ``panel.py`` says why: a class with no established direction should
stay unclear rather than be guessed. A deliveries report is not bullish; a
deliveries *beat* is bullish and a deliveries *miss* is bearish, and the class
is identical in both cases.

So direction comes from the words, not from the category. This reads polarity
from the headline with a scored keyword list, which is deterministic, free,
inspectable and testable — no model call, and no number a model emits ever
reaches a price.

Two rules it obeys:

**Unclear is a real answer.** A headline with no polarity words, or with equal
weight on both sides, returns UNCLEAR and no trade happens. Guessing a direction
to avoid a blank is exactly the failure mode that produces confident nonsense.

**Negation flips.** "Tesla misses delivery estimates" and "Tesla does not miss
delivery estimates" differ by one word and by the entire trade.

**A newer reading is recorded before it is trusted.** The 4 Oct 2026 widening
("topping expectation", "beating / exceeding / surpassing estimates") decides
nothing unless ``news_widened_direction_enabled`` is true, which it is not by
default. While it is off the old rules decide, and the widened reading is
computed beside them and recorded (see :class:`WidenedRecord`). Why: it would
let a four-outlet headline of that kind carry the news path on a reader whose
accuracy has never been measured.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import Counter
from dataclasses import dataclass, field

from tbot.config import load_config
from tbot.data.news import EventClass

log = logging.getLogger(__name__)

__all__ = ["DIRECTIONAL_PRIOR", "Polarity", "direction_for_cluster", "read_polarity", "widened_direction_enabled"]

# Weights are deliberately coarse. A finer scale would imply a precision that
# keyword matching does not have, and nothing downstream needs one: this feeds a
# direction, and the confidence comes from corroboration and freshness instead.
#
# A topic is not a direction. Bare "growth", "top", "profit" and "fine" used to
# score on their own, so "Tesla sales growth slows" and "Tesla's top engineer
# departs" read UP, "profit taking" read UP, and "fine-tune" read DOWN. Over the
# 1,921 Tesla-relevant headlines stored by 2026-09-23, this change and the
# negation fix below together moved 47 reads, every one to unclear, and they
# read like this: "double top?", "time to take profit", "its EV growth has
# stalled", "record revenue, big profit miss" (which the bare "profit" had
# turned UP). Each term now needs the word that carries the direction: a verb
# ("profit rises", "tops ... estimates") or the penalty sense ("fined",
# "faces ... fine").
#
# A beat has to be readable in every inflection the wires use. On 4 Oct 2026 the
# real Q3 headline "Tesla reports 486,532 vehicle deliveries for third quarter,
# topping expectation" read unclear, because the topping pattern knew "tops" and
# "topped" but not "topping", and only the plural "expectations"; both are read
# now. The same research found "beating", "exceeding" and "surpassing" had no entry
# at all, so "Tesla Announces Q3 2026 Vehicle Deliveries -- Beating Analyst
# Estimates" read unclear too. Like "top", they need an estimate noun after them:
# "beating the market" and "exceeding the speed limit" say nothing about an
# estimate. Over the 23,623 distinct titles stored by 4 Oct 2026, these two changes
# moved exactly five reads, all of them Q3 deliveries headlines: four unclear -> up,
# and one that says deliveries fell and beat the estimate, down -> unclear.
#
# Those two changes are the WIDENED reading, and the operator chose to record it
# before trusting it (``news_widened_direction_enabled``, False by default). Only
# two keys are in question, so they are named here and the table the old rules
# use is DERIVED from the live one: every other key, weight and position is the
# same object in both, and they cannot drift apart. ``_BULLISH`` is the table the
# widened reading uses and is, key for key, the table of commit 1a937f8;
# ``_BULLISH_UNWIDENED`` is the table before 4 Oct (``_OLD_TOPPING_KEY`` in place of
# ``_TOPPING_KEY``, no ``_BEATING_KEY``).
_BEATING_KEY = (r"\b(beating|exceeding|surpassing)\b"
                r"(?=[^.?!;]{0,40}\b(estimates?|expectations?|forecasts?|consensus)\b)")
_TOPPING_KEY = (r"\btop(s|ped|ping)?\b"
                r"(?=[^.?!;]{0,40}\b(estimates?|expectations?|forecasts?|consensus)\b)")
_OLD_TOPPING_KEY = (r"\btop(s|ped)?\b"
                    r"(?=[^.?!;]{0,40}\b(estimates?|expectations|forecasts?|consensus)\b)")
_BULLISH: dict[str, float] = {
    r"\bbeat(s|en)?\b": 1.0, r"\bexceed(s|ed)?\b": 1.0,
    _BEATING_KEY: 1.0,
    _TOPPING_KEY: 0.8,
    r"\brecord\b": 0.9, r"\bsurge(s|d)?\b": 1.0, r"\bsoar(s|ed)?\b": 1.0,
    r"\brally(ing)?\b": 0.8, r"\bjump(s|ed)?\b": 0.8, r"\bclimb(s|ed)?\b": 0.6,
    r"\bupgrade(s|d)?\b": 1.0, r"\braise(s|d)? (its )?(price )?target\b": 1.0,
    r"\boutperform\b": 0.8, r"\bbullish\b": 0.9, r"\bstrong(er)? than expected\b": 1.0,
    r"\bapprov(es|ed|al)\b": 0.7, r"\bwins?\b": 0.7, r"\blaunch(es|ed)?\b": 0.4,
    r"\bexpand(s|ed|ing)?\b": 0.5,
    r"\b(profits?|growth) (rise[sn]?|rose|grows?|grew|increase[sd]?|"
    r"accelerat(es|ed)|rebound(s|ed)?)\b": 0.6,
    r"\b(swings?|swung|returns?|returned|turns?|turned) to (a )?profit\b": 0.6,
    r"\bdeal\b": 0.4, r"\bpartnership\b": 0.5, r"\bbreakthrough\b": 0.8,
}

_BULLISH_UNWIDENED: dict[str, float] = {
    (_OLD_TOPPING_KEY if pattern == _TOPPING_KEY else pattern): weight
    for pattern, weight in _BULLISH.items() if pattern != _BEATING_KEY
}
"""The bullish table as it was before 4 Oct 2026: what decides while the switch is off."""

_BEARISH: dict[str, float] = {
    r"\bmiss(es|ed)?\b": 1.0, r"\bfall(s|en)?\b": 0.8, r"\bdrop(s|ped)?\b": 0.8,
    r"\bplunge(s|d)?\b": 1.0, r"\bslump(s|ed)?\b": 0.9, r"\bsink(s|ing)?\b": 0.9,
    r"\btumble(s|d)?\b": 0.9, r"\bslide(s|d)?\b": 0.7, r"\bdowngrade(s|d)?\b": 1.0,
    r"\bcut(s)? (its )?(price )?target\b": 1.0, r"\brecall(s|ed|ing)?\b": 1.0,
    r"\bprobe(s|d)?\b": 0.9, r"\binvestigat(es|ion|ing)\b": 0.9,
    r"\blawsuit\b": 0.8, r"\bsues?\b": 0.7, r"\bfined\b": 0.7,
    r"\b(pays?|paid|faces?|faced|hit with|slapped with|imposes?)\b[^.?!;]{0,30}"
    r"\bfines?\b(?!-)": 0.7,
    r"\bbearish\b": 0.9, r"\bweak(er)? than expected\b": 1.0, r"\bwarn(s|ing|ed)?\b": 0.8,
    r"\bhalt(s|ed)?\b": 0.7, r"\bdelay(s|ed)?\b": 0.7, r"\bcrash(es|ed)?\b": 0.9,
    r"\bdefect\b": 0.9, r"\bshortfall\b": 0.9, r"\bloss(es)?\b": 0.7,
    r"\blay ?off(s)?\b": 0.8, r"\bresign(s|ed|ation)?\b": 0.6, r"\bsluggish\b": 0.8,
    r"\bdeclin(es|ed|ing)\b": 0.7, r"\bslowdown\b": 0.8,
}

# A negation immediately before a term flips its sign. Kept short on purpose:
# window matching over long spans produces more errors than it fixes.
_NEGATIONS = re.compile(
    r"\b(not|no|never|without|avoid(s|ed)?|deny|denies|denied|"
    r"dismiss(es|ed)?|reject(s|ed)?)\b", re.I)
_NEG_WINDOW = 25          # characters before the match

# A negation never reaches across a sentence. ``direction_for_cluster`` joins a
# cluster's titles with " . ", and the window used to run straight through the
# join: "Tesla to cut jobs? Musk says no" followed by "Tesla beats delivery
# estimates" read as *not beats*, and a bullish cluster resolved DOWN for every
# class the prior does not map. A comma ends a clause for the same reason: in
# "did not miss once, then missed badly" the "not" belongs to the first verb.
# Punctuation counts only when whitespace follows, so "0.5" and "1,000" are not
# mistaken for the end of anything.
_CLAUSE_END = re.compile(r"[.?!;,](?=\s)|[|\u2014\u2013]")   # em and en dash


@dataclass(frozen=True, slots=True)
class Polarity:
    """A directional read, with the words that produced it."""

    direction: str                 # "up" | "down" | "unclear"
    score: float                   # signed, roughly -1..+1
    bullish_hits: list[str] = field(default_factory=list)
    bearish_hits: list[str] = field(default_factory=list)

    @property
    def is_clear(self) -> bool:
        return self.direction in ("up", "down")

    @property
    def strength(self) -> float:
        """How lopsided the evidence is, 0 to 1.

        Used as a bounded confidence input. A headline with one bullish word and
        one bearish word is not a weak signal, it is a contradictory one, and
        this returns 0 for it.
        """
        return min(1.0, abs(self.score))

    def describe(self) -> str:
        if not self.is_clear:
            if self.bullish_hits and self.bearish_hits:
                return (f"unclear: {'/'.join(self.bullish_hits)} against "
                        f"{'/'.join(self.bearish_hits)}")
            return "unclear: no directional language"
        hits = self.bullish_hits if self.direction == "up" else self.bearish_hits
        return f"{self.direction} on {', '.join(hits[:3])}"


def _negated(text: str, at: int) -> bool:
    window = _CLAUSE_END.split(text[max(0, at - _NEG_WINDOW):at])[-1]
    return bool(_NEGATIONS.search(window))


def _scan(text: str, table: dict[str, float]) -> tuple[float, list[str], float, list[str]]:
    """Returns (weight, hits, flipped_weight, flipped_hits) for one table.

    Every occurrence is scored, not only the first. With one read per word,
    "did not miss once, then missed badly" scored the negated "miss" and never
    saw "missed", and a cluster's second "misses" headline was invisible.
    """
    w = fw = 0.0
    hits: list[str] = []
    flipped: list[str] = []
    for pattern, weight in table.items():
        for m in re.finditer(pattern, text, re.I):
            word = m.group(0).lower()
            if _negated(text, m.start()):
                fw += weight
                flipped.append(f"not {word}")
            else:
                w += weight
                hits.append(word)
    return w, hits, fw, flipped


# ------------------------------------------------------------------ the switch
#
# ``news_widened_direction_enabled`` decides which bullish table reads a headline.
# It is read HERE, from ``load_config()``, because ``direction_for_cluster`` is
# called by the engine's view, the dashboard and the premarket recorder with no
# configuration in hand, and the only way a flag reaches all three is for the one
# function they share to ask. That makes it a host-only key
# (``storage.config_table.HOST_ONLY``): a settings-table row cannot reach this
# reader, so it is refused rather than logged as winning.
_widened_switch: bool | None = None
"""The switch as read by this process, or ``None`` before the first read.

Process-lifetime on purpose, like the fee schedule's commission: the setting
changes at a restart, and ``load_config()`` costs about 180 microseconds, which is
too much to pay for every cluster of every cycle."""


def widened_direction_enabled() -> bool:
    """Whether the widened headline reading decides a cluster's direction.

    ``False`` unless the host's ``TBOT_NEWS_WIDENED_DIRECTION_ENABLED`` is a true
    boolean. Anything that cannot be read -- an unparsable value, a configuration
    that raises -- is ``False`` too: the OLD rules stand, because a switch whose
    state is unknown must not be read as the one that changes what is traded. It
    never raises (a cycle never raises) and says so once, at ERROR.
    """
    global _widened_switch
    if _widened_switch is None:
        try:
            _widened_switch = load_config().get("news_widened_direction_enabled") is True
        except Exception as exc:
            log.error("news widened-direction switch could not be read (%s); the "
                      "old direction rules stay in force", type(exc).__name__)
            _widened_switch = False
    return _widened_switch


def _read_bullish_table(text: str, table: dict[str, float], threshold: float) -> Polarity:
    """Score ``text`` against ``table`` (the bullish side) and the bearish table."""
    bull, bull_hits, bull_flipped, bull_flip_hits = _scan(text, table)
    bear, bear_hits, bear_flipped, bear_flip_hits = _scan(text, _BEARISH)

    # A negated bullish word counts toward bearish, and the reverse.
    up = bull + bear_flipped
    down = bear + bull_flipped
    total = up + down
    if total == 0:
        return Polarity("unclear", 0.0)

    score = (up - down) / total
    if abs(score) < threshold:
        return Polarity("unclear", score,
                        bull_hits + bear_flip_hits, bear_hits + bull_flip_hits)
    return Polarity(
        "up" if score > 0 else "down", score,
        bull_hits + bear_flip_hits, bear_hits + bull_flip_hits,
    )


def read_polarity(title: str, *, threshold: float = 0.15,
                  widened: bool | None = None) -> Polarity:
    """Score a headline's direction.

    ``threshold`` is the minimum normalised lead one side needs. Below it the
    read is UNCLEAR, because a near-tie is a contradictory headline rather than
    a weak signal, and trading it would be trading noise.

    ``widened`` picks the bullish table. ``None``, the default, asks the switch
    (:func:`widened_direction_enabled`), so no caller can read the widened words
    while the switch is off by forgetting to ask. ``True`` and ``False`` are for
    the one caller that needs both readings beside each other.
    """
    use_widened = widened_direction_enabled() if widened is None else widened
    return _read_bullish_table(
        title or "", _BULLISH if use_widened else _BULLISH_UNWIDENED, threshold)


# ---------------------------------------------------------- the record beside it
#
# While the switch is off the widened reading is computed for every cluster the
# words decide and recorded next to the one that decided. Who writes it:
# ``direction_for_cluster``, on every cycle the engine builds its view and every
# time the dashboard or the premarket recorder resolves a cluster. Who reads it:
# the log, where a cluster whose direction the widening WOULD change is said once
# per process at INFO with both readings, and the in-process record below. What a
# restart does to it: the in-process record is lost and rebuilt, because the
# widened reading is a pure function of a cluster's titles and those are stored
# (``news_item``, keyed by ``cluster_id``), so nothing that cannot be recomputed is
# lost; the log line is written again once per process per cluster, which is a
# repeat of the same fact, never a different one. What it is not yet: a column in
# ``news_cluster``. That needs the schema and ``storage/news_store.py``, which this
# change does not own.

_RECORD_CAP = 4096
"""Most clusters held. The oldest goes first; a cluster is re-recorded the next
cycle it is read, so an evicted one costs one recomputation and nothing else."""

_RECORD_LOCK = threading.Lock()
"""The dashboard thread and the trading loop both resolve clusters."""


@dataclass(frozen=True, slots=True)
class WidenedRecord:
    """What the widened reading said about one cluster beside what decided it.

    Keyed by ``cluster_id``, the cluster's own natural key (the hash of its
    earliest title and the epoch of its first sighting), so recording the same
    cluster again is the same row, never a second one.

    ``None`` is *unknown*, never zero and never "unclear": ``widened_direction``
    and ``widened_score`` are ``None`` when the widened reading could not be
    computed. ``"unclear"`` is a real answer and ``0.0`` is a real score.
    """

    cluster_id: str
    live_direction: str
    live_score: float
    widened_direction: str | None
    widened_score: float | None
    widened_words: tuple[str, ...] = ()
    """The words only the widened reading found, once each (``topping``,
    ``not beating``); empty when the two read the same words, or when unknown."""

    @property
    def changes_direction(self) -> bool | None:
        """Whether the widening would have decided differently; ``None`` if unknown."""
        if self.widened_direction is None:
            return None
        return self.widened_direction != self.live_direction


def _only_widened(wide: Polarity, live: Polarity) -> tuple[str, ...]:
    """The words the widened reading found that the live one did not, once each."""
    seen = Counter(live.bullish_hits + live.bearish_hits)
    extra = Counter(wide.bullish_hits + wide.bearish_hits) - seen
    return tuple(dict.fromkeys(w for w in wide.bullish_hits + wide.bearish_hits if extra[w] > 0))


_RECORDS: dict[str, tuple[str, WidenedRecord]] = {}
"""``cluster_id`` -> (fingerprint of the titles it was computed from, the record)."""


def _recorded() -> list[WidenedRecord]:
    """A snapshot of the records held by this process, oldest first."""
    with _RECORD_LOCK:
        return [record for _, record in _RECORDS.values()]


def _record_widened(cluster, titles: str, live: Polarity) -> None:
    """Compute the widened reading beside ``live`` and keep it. Never raises.

    The live reading has already been decided and is returned by the caller
    whatever happens here: a failure is logged at DEBUG and drops the record, and
    never alters a direction. A cluster with no readable ``cluster_id`` is not
    recorded, because without its natural key a second sighting could not be told
    from a first, and an invented key would duplicate on every cycle.
    """
    try:
        cluster_id = getattr(cluster, "cluster_id", None)
        if not isinstance(cluster_id, str) or not cluster_id:
            return
        fingerprint = hashlib.sha1(titles.encode("utf-8", "replace")).hexdigest()
        with _RECORD_LOCK:
            held = _RECORDS.get(cluster_id)
        if held is not None and held[0] == fingerprint:
            return                       # the same titles: the same answer, already kept
        try:
            wide = _read_bullish_table(titles, _BULLISH, 0.15)
        except Exception as exc:
            log.warning("news widened-direction reading of cluster %s could not be "
                        "computed (%s); recorded as unknown", cluster_id,
                        type(exc).__name__)
            wide = None
        record = WidenedRecord(
            cluster_id=cluster_id,
            live_direction=live.direction, live_score=live.score,
            widened_direction=None if wide is None else wide.direction,
            widened_score=None if wide is None else wide.score,
            widened_words=() if wide is None else _only_widened(wide, live),
        )
        with _RECORD_LOCK:
            _RECORDS[cluster_id] = (fingerprint, record)
            while len(_RECORDS) > _RECORD_CAP:
                del _RECORDS[next(iter(_RECORDS))]
        if record.changes_direction:
            log.info("news widened-direction record (switch off, not used): cluster %s "
                     "reads %s (%+.3f) on the old rules and would read %s (%+.3f) on "
                     "the widened words %s; headlines: %.100s",
                     cluster_id, record.live_direction, record.live_score,
                     record.widened_direction, record.widened_score,
                     "/".join(record.widened_words), titles)
    except Exception as exc:                          # a record is never worth a cycle
        log.debug("news widened-direction record skipped: %s", type(exc).__name__)


# The direction an event class implies before any word of a headline is read. Deliberately
# incomplete: a class with no established direction is absent (or unclear) and the words decide.
#
# D12 (25 Nov 2026): this table lived in ``tbot/agents/panel.py``, the model layer's news
# triage panel, which was removed with the rest of that layer. The table is not a model: it is a
# fixed mapping that the engine's news direction (below) and the dashboard's news panel read, so
# it moved here with the same six entries and the same values (strings, not the enum the panel used:
# every reader compared ``str(direction)``).
DIRECTIONAL_PRIOR: dict[EventClass, str] = {
    EventClass.RECALL: "down",
    EventClass.HALT: "unclear",
    EventClass.REGULATORY: "down",
    EventClass.LEGAL: "down",
    EventClass.EXEC_CHANGE: "unclear",
    EventClass.PRICE_CHANGE: "unclear",
}


def direction_for_cluster(cluster) -> str:
    """Which way a news cluster points: ``"up"``, ``"down"`` or ``"unclear"``.

    The single resolver, imported by both the trading engine and the dashboard.
    They used to resolve direction independently — the engine through this
    logic, the dashboard by reading ``DIRECTIONAL_PRIOR`` straight — so the
    dashboard rendered "unclear" and reported zero actionable signals for the
    eight event classes the prior does not map, while the engine happily traded
    them. A dashboard that disagrees with the decision it is displaying is worse
    than no dashboard.

    The event class decides where one is established, because a recall is
    bearish however the headline is phrased. Otherwise the words decide: a
    deliveries *report* is not bullish, a deliveries *beat* is, and the class is
    identical in both cases.

    An UNCLEAR prior is not final: it says the class alone does not decide,
    and the words then do. Making it final was tried on 2026-09-23 and
    reverted on review. ``news.classify`` files any headline with "CEO", "CFO",
    "resign", "halted" or "price cut" under EXEC_CHANGE, HALT or PRICE_CHANGE,
    so "Tesla shares jump after CEO Elon Musk buys $1 billion of stock" and
    "production halted after arson attack" were held unclear, and
    ``build_view`` skips an unclear cluster -- the second was on the bot's only
    route to a put. The headline that prompted it, "Tesla's top engineer
    departs", reads unclear from its words now that "top" needs an estimate.
    """
    prior = DIRECTIONAL_PRIOR.get(cluster.event_class)
    if prior is not None and str(prior) in ("up", "down"):
        return str(prior)
    titles = " . ".join(i.title for i in cluster.items[:5])
    if widened_direction_enabled():
        return read_polarity(titles, widened=True).direction
    live = read_polarity(titles, widened=False)
    _record_widened(cluster, titles, live)
    return live.direction
