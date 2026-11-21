"""P-6 (W2-PAGE, UI-N6, 21 Nov 2026): three untruths on the Data tab.

1. The GEX section was headed "from the live chain snapshot" whatever the chain's age: a 42-minute-old chain was
   called live with no age and no STALE mark. The heading now carries the snapshot's own age, as the header chip
   does, and says STALE when the server says so.
2. Put/call ratio and call premium share drew a bare "-" with no reason. The server knows why (a side whose volume
   the source did not publish, no call volume, no premium) and now says it (`put_call_ratio_why`,
   `call_premium_share_why`); the page draws it. A value that exists carries no reason.
3. The chain table drew the 0DTE expiry that ended at 16:00. An expiry whose moment (`timeto.expiry_moment`) has
   passed is not drawn, and the server says which was left out (`chain.expired_hidden`).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.compute.timeto import expiry_moment
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import ET
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_risk_rules import quote

PAGE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"
TODAY = dt.date(2026, 9, 3)                       # a Thursday
NEXT = dt.date(2026, 9, 4)


def _snap(at: dt.datetime, *, volume_known_puts: bool = True, call_volume: float = 800.0,
          put_volume: float = 600.0, expiries=(TODAY, NEXT)) -> ChainSnapshot:
    quotes = []
    for expiry in expiries:
        for strike in (345.0, 350.0, 355.0):
            quotes.append(quote(occ_symbol=f"TSLA{expiry:%y%m%d}C{int(strike * 1000):08d}", expiry=expiry,
                                right="C", strike=strike, volume=call_volume, bid=2.0, ask=2.1, last=2.05))
            quotes.append(quote(occ_symbol=f"TSLA{expiry:%y%m%d}P{int(strike * 1000):08d}", expiry=expiry,
                                right="P", strike=strike, volume=put_volume, bid=1.5, ask=1.6, last=1.55,
                                volume_known=volume_known_puts))
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=350.0, quotes=quotes,
                         publisher_stamped=True)


def _market(snapshot: ChainSnapshot, now: dt.datetime) -> dict:
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0, "max_chain_staleness_s": 1200},
                           snapshot=snapshot)
    client = TestClient(create_app(state))
    client.get("/api/market")                       # warm every lazy import outside the clock
    with freeze_time(now):
        body = client.get("/api/market").json()
    assert body["available"] is True
    return body


def _draw(tmp_path, mk) -> dict:
    return run_page(f"""
renderDataTab({js(mk)});
__out={{gexTag:__els["data-gex-tag"].textContent, gexTagClass:__els["data-gex-tag"].className,
        flowTag:__els["data-flow-tag"].textContent, chainTag:__els["data-chain-tag"].textContent,
        flow:__els["data-flow"].innerHTML, chainNote:__els["data-chain-note"].textContent,
        chainRows:__els["data-chain-rows"].innerHTML}};
""", tmp_path=tmp_path)


def _utc(hour_et: int, minute: int = 0, day: dt.date = TODAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour_et, minute), tzinfo=ET).astimezone(dt.UTC)


# ========================================================= 1. "live" for a 42-minute-old chain
def test_the_data_tab_said_live_for_a_42_minute_old_chain(tmp_path):
    read = _utc(10, 30)
    mk = _market(_snap(read), now=read + dt.timedelta(minutes=42))
    assert mk["stale"] is True, "the premise: the server calls a 42-minute-old chain stale"
    out = _draw(tmp_path, mk)
    assert "42 min old" in out["gexTag"], out["gexTag"]
    assert "STALE" in out["gexTag"] and "live" not in out["gexTag"].lower(), out["gexTag"]
    assert "10:30" in out["gexTag"], "the read time is part of the age"
    page = PAGE.read_text(encoding="utf-8")
    assert "from the live chain snapshot" not in page, "the static heading still says live"


def test_a_fresh_chain_was_drawn_stale_or_live_on_the_data_tab(tmp_path):
    read = _utc(10, 30)
    mk = _market(_snap(read), now=read + dt.timedelta(seconds=30))
    tag = _draw(tmp_path, mk)["gexTag"]
    assert "STALE" not in tag and "30 s old" in tag, tag


def test_a_chain_of_unknown_age_was_drawn_as_live_on_the_data_tab(tmp_path):
    read = _utc(10, 30)
    mk = {**_market(_snap(read), now=read), "age_at_least_s": None, "data_age_s": None}
    tag = _draw(tmp_path, mk)["gexTag"]
    assert "age unknown" in tag and "live" not in tag.lower(), tag


# ========================================================= 2. a bare "-" with no reason
def test_a_missing_put_call_ratio_gave_no_reason(tmp_path):
    read = _utc(10, 30)
    mk = _market(_snap(read, volume_known_puts=False), now=read + dt.timedelta(seconds=30))
    flow = mk["flow"]
    assert flow["put_call_ratio"] is None and flow["call_premium_share"] is None, "the premise"
    assert "did not publish a volume" in flow["put_call_ratio_why"], flow
    assert "did not publish a volume" in flow["call_premium_share_why"], flow
    html = _draw(tmp_path, mk)["flow"]
    assert html.count("did not publish a volume") == 2, html


def test_no_call_volume_was_given_as_the_reason_for_a_missing_ratio():
    read = _utc(10, 30)
    mk = _market(_snap(read, call_volume=0.0), now=read + dt.timedelta(seconds=30))
    assert mk["flow"]["put_call_ratio"] is None
    assert "no call contract traded" in mk["flow"]["put_call_ratio_why"], mk["flow"]


def test_a_value_that_exists_carried_a_reason():
    read = _utc(10, 30)
    mk = _market(_snap(read), now=read + dt.timedelta(seconds=30))
    assert mk["flow"]["put_call_ratio"] is not None
    assert mk["flow"]["put_call_ratio_why"] is None and mk["flow"]["call_premium_share_why"] is None


def test_an_older_server_answer_without_a_reason_said_none_was_served(tmp_path):
    read = _utc(10, 30)
    mk = _market(_snap(read, volume_known_puts=False), now=read + dt.timedelta(seconds=30))
    del mk["flow"]["put_call_ratio_why"], mk["flow"]["call_premium_share_why"]
    html = _draw(tmp_path, mk)["flow"]
    assert html.count("no reason was served") == 2, html


# ========================================================= 3. the expiry that ended at 16:00
def test_the_data_tab_drew_an_expired_expiry(tmp_path):
    read = _utc(15, 50)                                                # 10 minutes before the 16:00 expiry
    assert expiry_moment(TODAY) > read
    before = _market(_snap(read), now=read + dt.timedelta(minutes=5))
    assert before["chain"]["expiry"] == TODAY.isoformat() and before["chain"]["expired_hidden"] == []
    after = _market(_snap(read), now=_utc(16, 30))
    assert after["chain"]["expiry"] == NEXT.isoformat(), "the 0DTE expiry that ended at 16:00 was drawn"
    assert after["chain"]["expired_hidden"] == [TODAY.isoformat()], after["chain"]
    out = _draw(tmp_path, after)
    assert "ended" in out["chainNote"] and TODAY.isoformat() in out["chainNote"], out["chainNote"]


def test_an_all_expired_chain_said_so(tmp_path):
    read = _utc(15, 50)
    mk = _market(_snap(read, expiries=(TODAY,)), now=_utc(16, 30))
    assert mk["chain"]["expiry"] is None and mk["chain"]["expired_hidden"] == [TODAY.isoformat()]
    out = _draw(tmp_path, mk)
    assert "no tradeable expiry" in out["chainNote"] and "ended" in out["chainNote"], out["chainNote"]


def test_the_expiry_filter_used_the_utc_date_in_the_evening():
    """At 21:34 Eastern the UTC date is already tomorrow (CLAUDE.md section 1): the filter judges the expiry
    MOMENT (16:00 Eastern of its own date), not a UTC calendar date."""
    read = _utc(15, 50)
    late = dt.datetime.combine(TODAY, dt.time(21, 34), tzinfo=ET).astimezone(dt.UTC)
    assert late.date() > TODAY, "the premise: the UTC date is already tomorrow"
    mk = _market(_snap(read), now=late)
    assert mk["chain"]["expiry"] == NEXT.isoformat() and mk["chain"]["expired_hidden"] == [TODAY.isoformat()]


def test_a_data_tab_text_was_drawn_as_markup(tmp_path):
    mk = {"available": True, "snapshot_ts": "2026-09-03T14:30:00+00:00", "age_at_least_s": 60.0, "data_age_s": 60.0,
          "age_is_measured": True, "stale": False,
          "flow": {"kind": "interval", "call_volume": 1, "put_volume": 1, "put_call_ratio": None,
                   "put_call_ratio_why": "<img src=x onerror=alert(1)>", "call_premium_share": None,
                   "call_premium_share_why": "<b>x</b>", "total_premium": 1, "top": []},
          "chain": {"expiry": None, "dte": None, "band": 0.08, "rows": [], "expired_hidden": ["<i>y</i>"]}}
    out = _draw(tmp_path, mk)
    assert "<img" not in out["flow"] and "<b>x</b>" not in out["flow"]
    # the chain note and the tags are written through `textContent`, which a browser never parses as markup
    page = PAGE.read_text(encoding="utf-8")
    assert "chainNote.textContent = (" in page and "gexTag.textContent=dAge.text" in page

