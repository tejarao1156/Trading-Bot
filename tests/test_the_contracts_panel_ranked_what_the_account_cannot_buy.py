"""`/api/contracts` ranked what the account cannot buy and read "--" as zero.

BLIND-RUN-BCD-W5 survivors 2, 3 and 59.

* The forward table's "most-traded contract this account could actually buy"
  and the put/call "affordable" counts were filtered on the MID against the
  configured ``max_cost_per_contract`` -- while the same response's ``limits``
  served the live cap and the proposer tests the ASK. Live: cap $211.93,
  budget $250.00, top cost $227.00 (survivor 2). "Rank only what you can buy."
* A volume the source did not publish (``volume_known=False``, a stand-in 0.0;
  36.8% of Nasdaq rows) was ranked as a real zero: the table said "nothing
  inside the budget" beside affordable contracts, and the put/call box leaned
  "even" over zero measured contracts (survivor 3).
* ``forward_contracts`` dropped unknown-volume rows and served a stand-in
  open interest as a measured 0 (survivor 59).
"""
import datetime as dt

from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, _busiest_contract, _put_call_summary, create_app

TS = dt.datetime(2026, 9, 15, 14, 0, tzinfo=dt.UTC)
ASOF = dt.date(2026, 9, 15)
EXP = dt.date(2026, 9, 18)


def _q(occ, *, bid, ask, volume=500.0, oi=1000.0, right="C", strike=350.0,
       expiry=EXP, **kw):
    return OptionQuote(occ_symbol=occ, root="TSLA", expiry=expiry, right=right,
                       strike=strike, bid=bid, ask=ask, bid_size=5.0,
                       ask_size=5.0, last=(bid + ask) / 2, volume=volume,
                       open_interest=oi, iv=0.5, delta=0.45, gamma=0.01,
                       theta=-0.1, vega=0.1, **kw)


def _snap(*quotes):
    return ChainSnapshot(source="nasdaq_chain", snapshot_ts=TS, ingest_ts=TS,
                         spot=350.0, quotes=list(quotes))


# ------------------------------------------------------------------- 2
def test_the_forward_table_offered_a_contract_over_the_live_cap():
    """A drawn-down book: the live cap is below the configured one, and the
    busiest contract costs more than the cap at its ask."""
    cfg = load_config(env={})
    cfg.update({"capital": 1000.0, "max_position_fraction": 0.25,
                "max_cost_per_contract": 250.0})
    pf = Portfolio(starting_cash=800.0)       # a $1,000 float down to $800
    st = DashboardState(config=cfg, portfolio=pf, snapshot=_snap(
        # Mid $1.99 is inside a $200 cap; the $2.04 ask is not.
        _q("TSLA260918C00350000", bid=1.94, ask=2.04, volume=9000.0),
        _q("TSLA260918C00355000", bid=1.00, ask=1.04, volume=100.0, strike=355.0)))
    body = TestClient(create_app(st)).get("/api/contracts").json()
    cap = body["limits"]["cap"]
    assert 199.0 < cap < 204.0, f"the fixture's live cap is not between mid and ask ({cap})"
    assert body["summary"]["budget"] == cap, "the table used the configured constant"
    top = body["forward"][0]
    assert top["top_symbol"] == "TSLA260918C00355000", (
        "a contract whose ask is over the live cap was offered as buyable")


def test_a_contract_inside_the_cap_is_still_offered():
    """The other direction: an affordable busiest contract stays the answer."""
    snap = _snap(_q("TSLA260918C00350000", bid=1.00, ask=1.04, volume=900.0))
    out = _busiest_contract(snap, EXP, 250.0)
    assert out["top_symbol"] == "TSLA260918C00350000"


# ------------------------------------------------------------------- 3
def test_unpublished_volume_was_ranked_as_nobody_traded_it():
    snap = _snap(_q("TSLA260918C00350000", bid=1.0, ask=1.04, volume=0.0,
                    volume_known=False))
    out = _busiest_contract(snap, EXP, 1000.0)
    assert out["top_note"] != "nothing inside the budget", (
        "an affordable contract with unpublished volume read as nothing affordable")
    assert "not published" in out["top_note"]


def test_a_put_call_box_with_no_measured_volume_leaned_even():
    snap = _snap(_q("TSLA260918C00350000", bid=1.0, ask=1.04, volume=0.0,
                    volume_known=False))
    box = _put_call_summary(snap, ASOF, 1000.0)["this_week"]
    assert box["lean"] is None, "'even' over zero measured contracts"
    assert box["volume_unknown"] == 1
    assert box["affordable"] == 1


def test_a_measured_even_book_still_leans_even():
    snap = _snap(_q("TSLA260918C00350000", bid=1.0, ask=1.04, volume=100.0),
                 _q("TSLA260918P00350000", bid=1.0, ask=1.04, volume=100.0,
                    right="P"))
    assert _put_call_summary(snap, ASOF, 1000.0)["this_week"]["lean"] == "even"


# ------------------------------------------------------------------ 59
def test_forward_contracts_dropped_unknown_volume_and_printed_zero_interest():
    cfg = load_config(env={})
    st = DashboardState(config=cfg, portfolio=Portfolio(starting_cash=5000.0),
                        snapshot=_snap(
                            _q("TSLA260918C00350000", bid=1.0, ask=1.04,
                               volume=0.0, volume_known=False, oi=0.0,
                               open_interest_known=False)))
    rows = TestClient(create_app(st)).get("/api/contracts").json()["forward_contracts"]
    assert rows, "a contract with unpublished volume vanished from the table"
    assert rows[0]["volume"] is None
    assert rows[0]["open_interest"] is None, "a stand-in 0 was served as measured"
