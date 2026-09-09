"""Scheduled versus unscheduled news, and what each implies.

The distinction matters more than it first appears, because the two demand
opposite trades.

**Scheduled** news has a known time: earnings, delivery numbers, a product event,
a Federal Reserve decision. The market prices the *uncertainty* in advance, which
shows up as a front-month volatility premium. Measured on 2026-09-03, the expiry
one day out priced 72.4% implied volatility against 43-46% for every later one.
Buying an option into that premium means paying for a move that is already in the
price, and the premium collapses whatever the outcome. The right response to
scheduled news is usually to wait for it.

**Unscheduled** news arrives without warning: a recall, a regulatory probe, an
executive departure, a Musk post. Nothing is priced in, so the reaction is the
opportunity. The right response is speed and confidence.

Everything here is deterministic. A model may later add colour, but the
scheduled-or-not classification is a calendar lookup and a keyword match, because
it gates a trading decision and must be reproducible.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from enum import StrEnum

from tbot.data.news import EventClass, NewsCluster

__all__ = [
    "SCHEDULED_CLASSES",
    "TSLA_SCHEDULE",
    "UNSCHEDULED_CLASSES",
    "ScheduledEvent",
    "Timing",
    "classify_timing",
    "is_in_event_window",
    "next_scheduled",
    "upcoming_events",
]


class Timing(StrEnum):
    SCHEDULED = "scheduled"        # the market knew it was coming
    UNSCHEDULED = "unscheduled"    # nothing was priced in
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ScheduledEvent:
    """A known future event, with the window around it that is dangerous."""

    name: str
    when: dt.datetime
    kind: str                      # earnings | deliveries | product | macro
    blackout_days_before: int = 2
    note: str = ""

    def window(self) -> tuple[dt.datetime, dt.datetime]:
        """The period in which new positions are blocked.

        Opens before the event because the volatility premium builds in advance,
        and closes after it because the collapse happens at the next open.
        """
        return (
            self.when - dt.timedelta(days=self.blackout_days_before),
            self.when + dt.timedelta(days=1),
        )

    def contains(self, ts: dt.datetime) -> bool:
        start, end = self.window()
        return start <= ts <= end


# Classes whose timing is knowable in advance. A delivery release is scheduled
# even though its *content* is not.
SCHEDULED_CLASSES = frozenset({
    EventClass.DELIVERIES,
    EventClass.MACRO,
    EventClass.FILING_8K,          # often an earnings release
})

# Classes that by nature arrive without warning.
UNSCHEDULED_CLASSES = frozenset({
    EventClass.RECALL,
    EventClass.HALT,
    EventClass.REGULATORY,
    EventClass.LEGAL,
    EventClass.EXEC_CHANGE,
    EventClass.MUSK_POST,
    EventClass.PRICE_CHANGE,
    # Added 2026-09-08. These three were in neither set, so `classify_timing`
    # fell through to UNKNOWN for every one of them -- and UNKNOWN has no panel
    # on the dashboard, so a live session showed an empty "Breaking news" box
    # while 12 stories sat in a bucket nothing rendered: 7 FSD_ROBOTAXI,
    # 4 UNCLASSIFIED, 1 ANALYST_RATING.
    #
    # None of them is foreseeable, which is the whole test this function
    # applies. Tesla ships an FSD build when it ships one; an analyst upgrade
    # is not on a calendar; a line stoppage or a factory story is not either.
    # The quarterly production *report* is scheduled, but that lands in
    # DELIVERIES, which is already SCHEDULED and matched first.
    #
    # This changes no trading behaviour: `explain` blocks only SCHEDULED, and
    # UNKNOWN and UNSCHEDULED both come back `action=normal` with no blockers.
    # It changes what the operator is shown, which is the defect.
    EventClass.FSD_ROBOTAXI,
    EventClass.ANALYST_RATING,
    EventClass.PRODUCTION,
})

# UNCLASSIFIED is deliberately in neither set. It is the class for a headline
# the classifier could not place, and asserting it arrived without warning
# would be inventing a fact about it. Unknown is not zero.

# Headlines that announce a *future* event are scheduled news about it, not the
# event itself. "Tesla will report earnings on the 22nd" is not an earnings move.
_FORWARD_LOOKING = re.compile(
    r"\b(will report|to report|scheduled for|ahead of|announces date|"
    r"set to (?:report|host|unveil)|upcoming|preview)\b", re.I
)

# Tesla's recurring calendar. Deliveries land in the first days of a quarter and
# earnings a few weeks later, historically after the close.
TSLA_SCHEDULE: list[ScheduledEvent] = [
    ScheduledEvent("Q3 2026 deliveries", dt.datetime(2026, 10, 2, 9, 1, tzinfo=dt.UTC),
                   "deliveries", note="pre-open release"),
    ScheduledEvent("Q3 2026 earnings", dt.datetime(2026, 10, 21, 20, 5, tzinfo=dt.UTC),
                   "earnings", blackout_days_before=3, note="after the close"),
    ScheduledEvent("Q4 2026 deliveries", dt.datetime(2027, 1, 2, 9, 1, tzinfo=dt.UTC),
                   "deliveries"),
    ScheduledEvent("Q4 2026 earnings", dt.datetime(2027, 1, 27, 20, 5, tzinfo=dt.UTC),
                   "earnings", blackout_days_before=3),
]


def classify_timing(cluster: NewsCluster, *, now: dt.datetime | None = None,
                    schedule: list[ScheduledEvent] | None = None) -> Timing:
    """Whether this cluster was foreseeable.

    A headline merely *announcing* a future event is scheduled news about it, not
    the event itself, and must not be treated as a reaction to trade.
    """
    schedule = TSLA_SCHEDULE if schedule is None else schedule
    now = now or cluster.first_seen or dt.datetime.now(dt.UTC)

    titles = " ".join(i.title for i in cluster.items)
    if _FORWARD_LOOKING.search(titles):
        return Timing.SCHEDULED

    # Inside a known window, even an unusual-looking headline is coloured by the
    # event everyone is waiting for. Class first: it is a set membership, while
    # the window test walks the whole schedule.
    if cluster.event_class in SCHEDULED_CLASSES and any(
        e.contains(now) for e in schedule
    ):
        return Timing.SCHEDULED

    if cluster.event_class in SCHEDULED_CLASSES:
        return Timing.SCHEDULED
    if cluster.event_class in UNSCHEDULED_CLASSES:
        return Timing.UNSCHEDULED
    return Timing.UNKNOWN


def upcoming_events(now: dt.datetime, *, days: int = 90,
                    schedule: list[ScheduledEvent] | None = None) -> list[ScheduledEvent]:
    schedule = TSLA_SCHEDULE if schedule is None else schedule
    horizon = now + dt.timedelta(days=days)
    return sorted(
        (e for e in schedule if now <= e.when <= horizon), key=lambda e: e.when
    )


def next_scheduled(now: dt.datetime,
                   schedule: list[ScheduledEvent] | None = None) -> ScheduledEvent | None:
    upcoming = upcoming_events(now, days=365, schedule=schedule)
    return upcoming[0] if upcoming else None


def is_in_event_window(now: dt.datetime,
                       schedule: list[ScheduledEvent] | None = None
                       ) -> ScheduledEvent | None:
    """The scheduled event whose blackout window contains ``now``, if any."""
    schedule = TSLA_SCHEDULE if schedule is None else schedule
    for event in schedule:
        if event.contains(now):
            return event
    return None
