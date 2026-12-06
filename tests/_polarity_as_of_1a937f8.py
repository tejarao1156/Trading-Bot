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
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["Polarity", "direction_for_cluster", "read_polarity"]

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
_BULLISH: dict[str, float] = {
    r"\bbeat(s|en)?\b": 1.0, r"\bexceed(s|ed)?\b": 1.0,
    r"\b(beating|exceeding|surpassing)\b(?=[^.?!;]{0,40}\b(estimates?|expectations?|forecasts?|consensus)\b)": 1.0,
    r"\btop(s|ped|ping)?\b(?=[^.?!;]{0,40}\b(estimates?|expectations?|forecasts?|consensus)\b)": 0.8,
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


def read_polarity(title: str, *, threshold: float = 0.15) -> Polarity:
    """Score a headline's direction.

    ``threshold`` is the minimum normalised lead one side needs. Below it the
    read is UNCLEAR, because a near-tie is a contradictory headline rather than
    a weak signal, and trading it would be trading noise.
    """
    text = title or ""
    bull, bull_hits, bull_flipped, bull_flip_hits = _scan(text, _BULLISH)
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
    from tbot.compute.polarity import DIRECTIONAL_PRIOR

    prior = DIRECTIONAL_PRIOR.get(cluster.event_class)
    if prior is not None and str(prior) in ("up", "down"):
        return str(prior)
    titles = " . ".join(i.title for i in cluster.items[:5])
    return read_polarity(titles).direction
