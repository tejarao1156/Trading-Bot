"""The front-expiry event-premium filter could not refuse anything on M/W/F.

TSLA lists expiries on Monday, Wednesday and Friday (the live book of
2026-09-21 lists 09-21, 09-23, 09-25, 09-28). `_candidate_universe` took the
front of the curve as `implieds[0]` over every expiry `assess_volatility`
kept -- and that keeps `dte == 0` -- then refused only rows expiring on or
before `market_date + 1 calendar day`. On an expiration day both halves fail:

* today's 0-DTE expiry is the "front", although the tenor floor of 1 means it
  can never be bought, and the real next expiry is folded into the baseline
  median it is supposed to stand out against;
* nothing buyable expires tomorrow (Tue, Thu, Sat), so the cutoff refuses
  nothing whatever the kink is.

So the guard worked on Tuesday and Thursday only. It was calibrated on a
Thursday capture (2026-09-03, next expiry Friday), which is why every test
passed.

Both directions are pinned here, on a Monday: a 30-point premium on the next
buyable expiry (Wednesday) is refused, and a flat curve on the same Monday
refuses nothing -- the filter must not become a blanket ban on the front.
"""
import datetime as dt

from tbot.app import _make_proposer
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.web.api import DashboardState
from tests.test_entry_selection import SPOT, _book, _quote

MONDAY = dt.date(2026, 9, 21)          # an expiration day
TS = dt.datetime(2026, 9, 21, 11, 0, tzinfo=ET)
WED = dt.date(2026, 9, 23)
FRI = dt.date(2026, 9, 25)
MON2 = dt.date(2026, 9, 28)
WED2 = dt.date(2026, 9, 30)


def _cluster() -> NewsCluster:
    return NewsCluster(
        cluster_id="c1",
        items=[NewsItem(news_id=f"n{i}", source=src,
                        title="Tesla recalls 200,000 Model Y over a brake defect",
                        published_ts=TS, origin_domain=f"{src}.com")
               for i, src in enumerate(
                   ("sec_edgar", "cnbc", "marketwatch", "reuters_business"))],
        event_class=EventClass.RECALL)


def _propose_on_monday(wed_iv: float):
    quotes = _book((MONDAY, 0.40), (WED, wed_iv), (FRI, 0.45), (MON2, 0.45),
                   (WED2, 0.45),
                   buy=[_quote(390.0, "P", WED, bid=1.48, ask=1.52, delta=-0.22,
                               theta=-0.19, iv=wed_iv),
                        _quote(385.0, "P", WED2, bid=1.48, ask=1.52,
                               delta=-0.25, theta=-0.10, iv=0.45)])
    cfg = load_config(env={}) | {"signal_desk_enabled": False}
    state = DashboardState(config=cfg)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=SPOT, quotes=quotes, publisher_stamped=True)
    result = CycleResult(at=TS, level=Level.L4_FULL, market_open=True)
    intents = _make_proposer(cfg, state)(snap, [_cluster()], result)
    published = {s.row.occ_symbol for s in (state.signals or [])}
    proposed = {leg.quote.occ_symbol for i in intents for leg in i.legs}
    return published, proposed, result


RICH = f"TSLA{WED:%y%m%d}P00390000"
BACK = f"TSLA{WED2:%y%m%d}P00385000"


def test_the_event_kink_filter_is_dead_on_every_tsla_expiration_day():
    published, proposed, _result = _propose_on_monday(wed_iv=0.75)
    assert RICH not in published and RICH not in proposed, (
        "on an expiration day a 30-point event premium on the next buyable "
        "expiry was published as a candidate: the 0-DTE expiry was taken as "
        "the front and the cutoff was tomorrow, when nothing expires")
    assert BACK in published, \
        "the refusal reached past the kinked expiry to the back of the curve"


def test_a_flat_curve_on_an_expiration_day_refuses_nothing():
    """Requirement zero: the filter moved to the first BUYABLE expiry must not
    turn into a ban on it. Same Monday, same contracts, no premium."""
    published, _proposed, _result = _propose_on_monday(wed_iv=0.45)
    assert RICH in published, (
        "a front contract with no event premium was refused; the kink filter "
        "now bars legitimate trades")
    assert BACK in published
