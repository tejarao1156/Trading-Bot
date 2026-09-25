"""The watchlist rebuilt a confidence the desk never computes.

BLIND-RUN-REST3 survivor ``compute-market#2``
(docs/audit/BLIND-RUN-REST3.json, ``survivors[33]``).

``_releasable_confidence`` recomputed the desk's product as ``news_factor *
flow * precedent * regime * data`` -- score_contract's real product
(decision.py:691, ``confidence = conviction.score * flow * prec * reg * gam *
data_factor``) multiplies ``conviction_factor``, never the raw ``news_factor``
kept only for display. ``ContractSignal.conviction_factor`` says so directly:
"Distinct from ``news_factor``, which stays the raw news reading. When the
chart carries a trade the two differ sharply." ``gamma_factor`` was dropped
from the panel's product entirely.

A structurally-carried trade -- direction from the chart, no headline at all,
``news_factor`` 0.0 -- therefore priced *every* trigger's release at exactly
0, because ``news_factor`` sat in the panel's product as a plain multiplier
rather than the conviction that actually entered the desk's score.

Separately, ``_binding_constraint`` never read ``sig.blockers``. A signal
blocked on something no factor above releases -- no clear direction, "risk
reading blocked this," friction not computable, data accuracy too low to
price a trade (all from ``score_contract``'s own blocker list) -- still fell
through to the vol/news/chart checks and named a fixable-looking reason (a
volatility or news trigger) for a contract that trigger would never unblock.
"""
import pytest

from tbot.compute.watchlist import Trigger, _releasable_confidence, build_watchlist
from tests.test_watchlist import SPOT, row, signal


# ------------------------------------------------------ formula drift (#1/#3)
def test_releasable_confidence_multiplied_the_raw_news_reading_not_the_conviction_that_entered_the_score():
    """decision.py's product is ``conviction * flow * precedent * regime *
    gamma * data`` (score_contract, decision.py:691) -- ``conviction_factor``,
    never the raw ``news_factor``. A chart-carried signal makes the two
    diverge sharply: ``news_factor`` 0.0 (no headline at all) beside
    ``conviction_factor`` 0.78 (the chart's own read)."""
    sig = signal(0.50, news_factor=0.0, conviction_factor=0.78,
                 flow_factor=0.90, precedent_factor=1.0, regime_factor=1.0,
                 data_factor=0.95, gamma_factor=0.92)
    released = _releasable_confidence(sig, Trigger.PRICE)
    assert released > 0.0, (
        "a chart-carried trade with zero news_factor priced its own release "
        "at 0 -- the panel's product multiplied the raw news reading, never "
        "read by score_contract, instead of the conviction that actually "
        "entered it"
    )
    expected = 0.78 * 0.90 * 1.0 * 1.0 * 0.92 * 0.95
    assert released == pytest.approx(min(1.0, expected))


def test_a_chart_carried_watch_with_no_headline_did_not_price_every_trigger_at_zero():
    """Same defect through the public builder: a chart-only trade (no news
    reading at all) must not show 0% for the trigger it could release into --
    that is the concrete case measured live and cited by the finding."""
    sig = signal(0.50, r=row(strike=380.0), news_factor=0.0,
                 conviction_factor=0.71, flow_factor=0.90,
                 precedent_factor=1.0, regime_factor=1.0, data_factor=0.90,
                 gamma_factor=1.0)
    w = build_watchlist([sig], spot=SPOT)[0]
    assert w.confidence_if_triggered > 0.0, (
        "news_factor=0 zeroed the releasable confidence of a trigger that "
        "has nothing to do with news"
    )


def test_the_gamma_factor_is_part_of_the_releasable_product_not_dropped():
    """score_contract's product includes ``gamma_factor``; the panel's did
    not, so a book the gamma regime discounted (0.90 on a long-premium trade
    in the wrong regime, per ``_gamma_factor``) was shown released at a
    confidence the desk's own formula would never reach."""
    sig = signal(0.50, conviction_factor=1.0, flow_factor=1.0,
                 precedent_factor=1.0, regime_factor=1.0, data_factor=1.0,
                 gamma_factor=0.90)
    released = _releasable_confidence(sig, Trigger.PRICE)
    assert released == pytest.approx(0.90), (
        "gamma_factor must multiply the releasable product exactly as it "
        "multiplies score_contract's confidence"
    )


# --------------------------------------------------- blockers ignored (#2)
def test_the_panel_named_a_releasable_trigger_for_a_hard_blocked_signal():
    """A blocker -- e.g. "data accuracy 40% is too low to price a trade"
    (decision.py ``score_contract``) -- is not something a rising news score
    or an agreeing chart will ever fix. The panel must say so rather than
    naming NEWS, VOLATILITY or CHART, each of which tells the operator to
    wait for something irrelevant to why the contract is actually stuck."""
    sig = signal(0.10, blockers=["data accuracy 40% is too low to price a trade"])
    w = build_watchlist([sig], spot=SPOT)[0]
    assert w.trigger is Trigger.BLOCKED, (
        f"a blocked signal was shown waiting on {w.trigger!r} instead of "
        "being named as blocked"
    )
    assert w.detail == "data accuracy 40% is too low to price a trade"


def test_a_blocked_signal_is_never_shown_as_ready():
    """``is_actionable`` is already False whenever ``blockers`` is non-empty
    (``action in ('buy','sell') and not blockers``), so this only guards the
    two states from colliding at the trigger-naming layer as well."""
    sig = signal(0.90, blockers=["risk reading blocked this"])
    w = build_watchlist([sig], spot=SPOT)[0]
    assert w.trigger is not Trigger.READY
    assert w.trigger is Trigger.BLOCKED
