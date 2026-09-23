"""During an outage the per-story panel said a story "clears the bar".

BLIND-RUN-BCD-W5 survivor 7. ``/api/news`` publishes both a story's unclipped
``confidence`` and its ``confidence_after_ceiling`` -- the score the engine can
actually act on at this capability level, which is 0.0 at L2/L1/L0.
``_news_to_trade`` read only the first, so a 0.80 story on a degraded cycle
came out ``combined 0.7952, clears True`` while the engine's own score for it
was capped at zero and could not clear anything.
"""
from tbot.web.api import _news_to_trade

CHART = {"up": {"factor": 1.0, "why": "neutral", "verdict": "neutral"},
         "unclear": {"factor": 1.0, "why": "", "verdict": "no direction"}}
BLOCKERS = {"threshold": 0.40, "binding_factor": "news",
            "factors": [{"name": "flow", "value": 1.0},
                        {"name": "data", "value": 0.994}]}


def _story(**kw):
    base = {"cluster_id": "c1", "headline": "H", "direction": "up",
            "confidence": 0.80, "confidence_after_ceiling": 0.80,
            "components": {"R": 0.9, "C": 1.0, "D": 0.89}, "blockers": [],
            "band": "act", "action": "buy", "age_s": 60}
    base.update(kw)
    return base


def _run(story, ceiling):
    return _news_to_trade({"unscheduled": [story], "confidence_ceiling": ceiling,
                           "fresh_clusters": 1, "total_clusters": 1},
                          BLOCKERS, chart=CHART, chart_measured=True,
                          data_measured=True)["stories"][0]


def test_a_story_capped_at_zero_by_the_level_was_said_to_clear_the_bar():
    s = _run(_story(confidence_after_ceiling=0.0), 0.0)
    assert s["clears"] is False, "a story the engine scores at zero 'clears the bar'"
    assert "capability" in s["verdict"] and "ceiling" in s["verdict"]


def test_an_uncapped_story_still_clears_the_bar():
    """The other direction: a healthy cycle's strong story still clears."""
    s = _run(_story(), 1.0)
    assert s["clears"] is True
    assert s["combined"] == round(0.80 * 1.0 * 1.0 * 0.994, 4)


def test_the_combined_score_stays_the_blockers_product():
    """``combined`` is pinned to ``/api/blockers``' own product elsewhere; the
    ceiling decides whether it CLEARS, it does not re-score the story."""
    s = _run(_story(confidence_after_ceiling=0.0), 0.0)
    assert s["combined"] == round(0.80 * 1.0 * 1.0 * 0.994, 4)
