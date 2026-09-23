"""Unknown timing was read as unscheduled, and nothing said so.

`classify_timing` returns ``Timing.UNKNOWN`` for a headline the classifier could
not place -- ``UNCLASSIFIED`` is kept out of both timing sets precisely because
"asserting it arrived without warning would be inventing a fact about it"
(data/events.py). `explain` then checked only ``SCHEDULED``, so an UNKNOWN
reading came back byte-for-byte identical to an UNSCHEDULED one: same action,
same size, no blocker and no reason line. The assumption that the event was not
already priced was made silently, which is the "unknown is not zero" rule broken
in the one place it was written down as honoured.

The fix states the assumption. It does not change what trades: nothing on the
order path reads the reading's action (other than BLOCKED) or its size, every
entry is one contract, and `test_the_reclassified_classes_change_no_trading_
behaviour` pins that UNKNOWN and UNSCHEDULED act alike. So both directions are
guarded here -- the line is present for unknown timing, and the trade is not.
"""
import datetime as dt

import pytest

from tbot.compute.confidence import Action, explain
from tbot.data.events import Timing, classify_timing
from tbot.data.news import EventClass, NewsCluster, NewsItem

T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)


def _reading(timing, confidence=0.8, direction="up"):
    return explain(confidence, direction=direction, timing=timing,
                   components={}, sources=["x"], data=None)


def _timing_lines(reading):
    return [r for r in reading.reasons if "timing unknown" in r]


@pytest.mark.parametrize("timing", [Timing.UNKNOWN, "unknown"])
def test_unknown_timing_passed_silently_as_unscheduled(timing):
    """The reading must say that "not priced in" was assumed, not measured.

    The plain string form is covered too: several callers pass timing as a
    string ("unscheduled"), and an identity check against the enum would miss
    the string spelling of the same value.
    """
    reading = _reading(timing)
    lines = _timing_lines(reading)
    assert len(lines) == 1, reading.reasons
    assert "unscheduled" in lines[0] and "not known" in lines[0], lines[0]


def test_an_unclassified_headline_states_its_timing_assumption_end_to_end():
    """From the cluster, through the real classifier, to the reading."""
    cluster = NewsCluster(
        cluster_id="u", event_class=EventClass.UNCLASSIFIED,
        items=[NewsItem(news_id="n1", source="cnbc",
                        title="Tesla shares move on a report",
                        published_ts=T0, origin_domain="cnbc.com")])
    timing = classify_timing(cluster, now=T0)
    assert timing is Timing.UNKNOWN
    assert _timing_lines(_reading(timing))


@pytest.mark.parametrize("confidence", [0.45, 0.65, 0.8, 0.95])
@pytest.mark.parametrize("direction", ["up", "down"])
def test_stating_unknown_timing_changes_no_trade(confidence, direction):
    """Requirement zero: the stated line must not refuse a legitimate trade.

    Same action, same size, same actionability and no blocker as the
    unscheduled reading at every band -- a blocker here would be copied by
    `score_contract` and would stop every unclassified story.
    """
    unsched = _reading(Timing.UNSCHEDULED, confidence, direction)
    unknown = _reading(Timing.UNKNOWN, confidence, direction)
    assert unknown.action == unsched.action
    assert unknown.size_multiplier == unsched.size_multiplier
    assert unknown.is_actionable == unsched.is_actionable
    assert unknown.blockers == unsched.blockers == []
    assert unknown.action is not Action.BLOCKED


@pytest.mark.parametrize("timing", [Timing.UNSCHEDULED, Timing.SCHEDULED,
                                    "unscheduled"])
def test_known_timing_carries_no_unknown_timing_line(timing):
    """The other direction: a timing that was classified is not called unknown."""
    assert not _timing_lines(_reading(timing))
