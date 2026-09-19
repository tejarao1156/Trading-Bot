"""PRD T12, T7 and T8: three places a number nobody computed read as a measurement.

The three are one defect wearing three hats.

* **T12.** ``compute/greeks.py`` exported no vega at all, so both chain parsers
  hard-wrote ``vega=0.0, vega_known=False`` and "the full greek set" was
  unreachable at any price from any vendor.
* **T7.** Three call sites build the greeks dict handed to the learning loop
  and drop ``vega_known``. ``learning.attribution.attribute`` guards on
  ``None``, so a float ``0.0`` sails through and the volatility leg is reported
  as exactly ``$0.00`` -- indistinguishable, in the lesson the calibrator later
  reads, from a term somebody measured.
* **T8.** ``compute/contracts._row`` substitutes ``0.0`` for the GEX of a row
  whose gamma is missing, and the dashboard prints it as a dollar figure.
  ``contract_gex`` already returns ``None`` for precisely this reason; the
  caller threw it away.

Every test here is named after the mistake, and every one was run against the
reinstated defect before being committed: a test that passes both ways is
decoration.
"""

from __future__ import annotations

import ast
import datetime as dt
import gzip
import json
import pathlib
import statistics as st

import pytest

from tbot.compute.contracts import week_table
from tbot.compute.greeks import VEGA_POINT, bs_price, bs_vega, bs_vega_per_point
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.nasdaq_chain import parse_nasdaq
from tbot.data.yahoo_chain import build_quote

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "tsla_chain_20260903.json.gz"

NASDAQ_INGEST = dt.datetime(2026, 9, 9, 14, 31, tzinfo=dt.UTC)
NASDAQ_ASOF = dt.date(2026, 9, 9)
NASDAQ_SPOT = 368.23


def _nasdaq_payload(*, bid: str = "9.60", ask: str = "9.80") -> dict:
    """One strike row from the 2026-09-09 capture, as `test_rates.py` builds it."""
    row = {
        "expirygroup": "", "expiryDate": "Oct 16",
        "c_Last": "9.70", "c_Change": "4.63", "c_Bid": bid, "c_Ask": ask,
        "c_Volume": "19315", "c_Openinterest": "10604", "c_colour": False,
        "strike": "370.00",
        "p_Last": "11.15", "p_Change": "-9.55", "p_Bid": "11.05",
        "p_Ask": "11.15", "p_Volume": "2390", "p_Openinterest": "4482",
        "p_colour": True,
        "drillDownURL": ("/market-activity/stocks/tsla/option-chain/"
                         "call-put-options/tsla--261016c00370000"),
    }
    return {"data": {"totalRecord": 1,
                     "lastTrade": "LAST TRADE: $368.16 (AS OF SEP 8, 2026)",
                     "table": {"rows": [row]}}}


def _nasdaq_snapshot(**kw) -> ChainSnapshot:
    return parse_nasdaq(_nasdaq_payload(**kw), symbol="TSLA",
                        ingest_ts=NASDAQ_INGEST, spot=NASDAQ_SPOT,
                        asof=NASDAQ_ASOF, r=0.04)


# ------------------------------------------------------------------ T12
def test_vega_is_computed_not_declared_zero():
    """Both parsers wrote `vega=0.0, vega_known=False` on every row ever.

    `greeks.__all__` carried no vega, so there was nothing to call. The
    consequence was not cosmetic: `nasdaq_chain` supplies 5,344 of the 6,085
    chain snapshots in the live store, so the volatility leg of every trade
    this bot has taken was attributed off a placeholder.
    """
    snap = _nasdaq_snapshot()
    call = next(q for q in snap.quotes if q.right == "C")
    put = next(q for q in snap.quotes if q.right == "P")

    for q in (call, put):
        assert q.vega_known is True
        assert q.vega > 0.0, "a solved row must carry a vega somebody computed"

    # Non-vacuous, and the check that a scale error cannot hide here: a
    # ~37-day at-the-money TSLA call near $368 is worth tens of cents per
    # share per volatility point, not tens of dollars and not thousandths.
    assert 0.2 < call.vega < 1.0

    # Yahoo's path too. Its implied volatility is the vendor's and the greeks
    # are ours, which is what `greeks_source="vendor_iv_solved_greeks"` says.
    row = {"contractSymbol": "TSLA261016C00370000", "strike": 370.0,
           "expiration": int(dt.datetime(2026, 10, 16, tzinfo=dt.UTC).timestamp()),
           "bid": 9.6, "ask": 9.8, "lastPrice": 9.7, "volume": 19315,
           "openInterest": 10604, "impliedVolatility": 0.45}
    yq = build_quote(row, spot=NASDAQ_SPOT, asof=NASDAQ_ASOF, right="C", r=0.04)
    assert yq is not None and yq.vega_known is True and yq.vega > 0.0


def test_an_unsolvable_row_still_reports_its_vega_as_unknown():
    """The flag has to keep meaning something, or T7 below has nothing to read.

    A row whose implied-volatility solve fails carries `0.0` for every greek,
    and that zero is ours rather than the vendor's. The point of computing vega
    is lost if the flag becomes an unconditional True.
    """
    # A call with no two-sided market at all is dropped rather than priced on a
    # fabricated volatility -- the put on the same strike row survives, which is
    # what makes this a check on the call and not on an empty parse.
    snap = _nasdaq_snapshot(bid="0.00", ask="0.00")
    assert [q.right for q in snap.quotes] == ["P"]

    row = {"contractSymbol": "TSLA261016C00370000", "strike": 370.0,
           "expiration": int(dt.datetime(2026, 10, 16, tzinfo=dt.UTC).timestamp()),
           "bid": 9.6, "ask": 9.8, "lastPrice": 9.7, "volume": 1,
           "openInterest": 1, "impliedVolatility": 0.0}
    yq = build_quote(row, spot=NASDAQ_SPOT, asof=NASDAQ_ASOF, right="C", r=0.04)
    assert yq is not None
    assert yq.vega == 0.0
    assert yq.vega_known is False


def test_a_computed_vega_is_on_the_vendors_per_point_scale():
    """The PRD specifies the WRONG convention, and building to it is a 100x error.

    T12 says to document "the per-1.00-of-vol convention (`attribution.py:148`
    multiplies by `iv_out - iv_in` directly)". Both halves are wrong.
    `learning/attribution.py` multiplies by `(iv_out - iv_in) * 100.0`, which
    converts a fractional move in implied volatility into POINTS, so it is
    correct only for a per-point vega -- and the vendor whose numbers share
    that column publishes per point.

    MEASURED here rather than recalled, against the captured Cboe book of
    2026-09-03: every row within 3% of the $372.805 spot carrying a positive
    vendor vega, 1 to 834 days to expiry. `bs_vega` over the published figure
    runs ~100x with a median within 1% of it, which is the statement "the
    vendor publishes per point" in a form that fails the build if either side
    ever changes convention.
    """
    payload = json.loads(gzip.decompress(FIXTURE.read_bytes()))
    spot = payload["data"]["current_price"]
    asof = dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC)

    ratios = []
    for row in payload["data"]["options"]:
        body = row["option"][-15:]
        expiry = dt.datetime.strptime(body[:6], "%y%m%d").date()
        strike = int(body[7:]) / 1000.0
        if row["iv"] <= 0 or row["vega"] <= 0:
            continue
        if abs(strike - spot) / spot > 0.03:
            continue
        t = years_to_expiry(asof, expiry)
        ratios.append(bs_vega(spot, strike, t, row["iv"]) / row["vega"])

    assert len(ratios) > 100, "the fixture stopped carrying a near-the-money book"
    assert 99.0 <= st.median(ratios) <= 101.0, (
        f"the vendor's vega scale moved: median bs_vega/published = "
        f"{st.median(ratios):.2f}, not ~100")
    # And the two exported conventions differ by exactly that hundred, so a
    # caller that picks the wrong one is wrong by a factor nothing downstream
    # range-checks rather than by a rounding.
    assert bs_vega(spot, spot, 0.1, 0.45) == pytest.approx(
        bs_vega_per_point(spot, spot, 0.1, 0.45) / VEGA_POINT)
    assert VEGA_POINT == 0.01


def test_bs_vega_is_the_derivative_of_the_price_in_volatility():
    """Against a central difference on `bs_price`, which is the definition.

    Not against a remembered table: this repository has been bitten twice by a
    recalled figure, once by a published reference table.
    """
    s, k, t, sigma, r = 368.23, 370.0, 37.0 / 365.0, 0.45, 0.04
    h = 1e-5
    for right in ("C", "P"):
        numeric = (bs_price(s, k, t, sigma + h, right, r)
                   - bs_price(s, k, t, sigma - h, right, r)) / (2 * h)
        assert bs_vega(s, k, t, sigma, r) == pytest.approx(numeric, rel=1e-5), right
    # Identical for calls and puts, as gamma is -- the numeric check above
    # already proves it against both prices.


def test_the_solved_book_is_not_slower_for_carrying_a_vega():
    """The whole book, priced. A greek that costs a cycle is not an improvement.

    The 2,293-contract live book solves IV, delta, gamma and theta in ~0.04 s
    against a 60 s cycle (MEASURED, prior). Vega is one more `phi(d1)` on `d1`
    the solve has already produced, so this asserts an order of magnitude of
    headroom rather than a stopwatch reading, which would be flaky on a shared
    machine.
    """
    import time

    payload = json.loads(gzip.decompress(FIXTURE.read_bytes()))
    rows = payload["data"]["options"][:2293]
    spot = payload["data"]["current_price"]
    asof = dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC)
    started = time.perf_counter()
    for row in rows:
        body = row["option"][-15:]
        expiry = dt.datetime.strptime(body[:6], "%y%m%d").date()
        strike = int(body[7:]) / 1000.0
        if row["iv"] <= 0:
            continue
        bs_vega_per_point(spot, strike, years_to_expiry(asof, expiry), row["iv"])
    assert time.perf_counter() - started < 1.0


# ------------------------------------------------------------------- T7
def _greeks_dicts_in(path: pathlib.Path) -> list[ast.Dict]:
    """Every `{"delta": ..., "theta": ..., "vega": ...}` literal in a module.

    Read from the source rather than from a running cycle because that is
    where the defect lives: three call sites that each build the dict by hand.
    A test that exercised one of them would leave the other two shipping.
    """
    tree = ast.parse(path.read_text())
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            if "vega" in keys and "delta" in keys:
                out.append(node)
    return out


def test_the_volatility_leg_is_unmeasured_when_nobody_computed_vega():
    """A float 0.0 for vega is attributed as a confident $0.00 of volatility P&L.

    `attribute` guards on `None` and only on `None`. The three sites that build
    the greeks dict dropped `vega_known`, so an unknown vega arrived as a
    number and the lesson the calibrator reads said the volatility leg was
    measured at zero.
    """
    from tbot.learning.attribution import attribute

    common = dict(net=50.0, entry_price=1.22, exit_price=1.72, quantity=1,
                  spot_in=368.0, spot_out=372.0, delta_at_entry=0.45,
                  theta_at_entry=-0.05, iv_in=0.44, iv_out=0.50,
                  holding_days=0.5, friction=10.0)

    unknown = attribute(vega_at_entry=None, **common)
    assert unknown.vega_pnl is None, "an unknown vega must not price a leg"

    # The defect, reproduced: the same trade with the placeholder zero.
    fabricated = attribute(vega_at_entry=0.0, **common)
    assert fabricated.vega_pnl == 0.0

    # And the three sites now pass `None` rather than the placeholder. The
    # dict literal must read the flag; a bare `quote.vega` is the defect.
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
    sites = 0
    for path in (root / "app.py", root / "compute" / "signal_desk.py"):
        for node in _greeks_dicts_in(path):
            value = next(v for k, v in zip(node.keys, node.values, strict=True)
                         if isinstance(k, ast.Constant) and k.value == "vega")
            rendered = ast.unparse(value)
            assert "vega_known" in rendered, (
                f"{path.name}:{value.lineno} hands the learning loop a bare "
                f"vega ({rendered}); an unknown one is attributed as $0.00")
            sites += 1
    assert sites == 3, f"expected the three known greeks dicts, found {sites}"


def test_a_measured_vega_still_reaches_the_attribution():
    """The fix must not turn every volatility leg into `None`.

    Reported as unmeasured is right for a row nobody solved and wrong for one
    that was solved: a guard that refuses everything is not honesty, it is a
    second way to lose the term.
    """
    from tbot.learning.attribution import attribute

    snap = _nasdaq_snapshot()
    call = next(q for q in snap.quotes if q.right == "C")
    vega = call.vega if call.vega_known else None
    split = attribute(net=50.0, entry_price=1.22, exit_price=1.72, quantity=1,
                      spot_in=368.0, spot_out=372.0, delta_at_entry=call.delta,
                      theta_at_entry=call.theta, iv_in=0.44, iv_out=0.50,
                      vega_at_entry=vega, holding_days=0.5, friction=10.0)
    assert split.vega_pnl is not None and split.vega_pnl > 0.0


# ------------------------------------------------------------------- T8
SPOT = 372.805
ASOF = dt.date(2026, 9, 3)
BOOK_TS = dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC)


def _quote(**kw):
    base = dict(
        occ_symbol="TSLA260904C00370000", root="TSLA",
        expiry=dt.date(2026, 9, 4), right="C", strike=370.0,
        bid=5.0, ask=5.2, bid_size=None, ask_size=None, last=5.1,
        volume=1200.0, open_interest=4000.0, iv=0.44, delta=0.52,
        gamma=0.0123, theta=-0.21, vega=0.33,
    )
    base.update(kw)
    return OptionQuote(**base)


def _book(*quotes) -> ChainSnapshot:
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=BOOK_TS,
                         ingest_ts=BOOK_TS, spot=SPOT, quotes=list(quotes))


def test_an_unknown_gamma_is_not_rendered_as_zero_gex():
    """`gex=contract_gex(q, spot) if q.gamma > 0 else 0.0` published a substitute.

    `contract_gex` returns None for a row it cannot price, for the written
    reason that a zero is indistinguishable from a contract with no exposure.
    The caller threw that away and the page printed `$0.0M`.

    MEASURED on the captured Cboe whole book of 2026-09-03: 916 of 4,720 rows
    (19.41%) carry `gamma <= 0`. NOT VERIFIED: the PRD's 17.40% of the live
    2,293-row Nasdaq book, which cannot be re-measured from anything on disk
    here -- `option_book` records only the 0.02-0.70 delta band, where gamma is
    positive on 100% of the 65,046 rows recorded on 2026-09-18.
    """
    rows = week_table(_book(_quote(gamma=0.0)), ASOF)
    assert len(rows) == 1
    assert rows[0].gex is None, "an unknown gamma was published as a GEX of $0"

    priced = week_table(_book(_quote()), ASOF)[0]
    assert priced.gex is not None and priced.gex > 0.0


def test_an_unpublished_open_interest_is_not_rendered_as_zero_gex():
    """The same rule one field over, and the one that bites the live feed.

    Exposure is proportional to open interest, so a row Nasdaq published `--`
    for -- 28.9% of quoted rows, measured 2026-09-09 -- produces exactly
    $0.00 of dealer flow. That is not a measurement of a contract nobody
    holds; it is the substitution `open_interest_known` exists to record.
    """
    unknown = week_table(_book(_quote(open_interest=0.0,
                                      open_interest_known=False)), ASOF)[0]
    assert unknown.gex is None

    # A PUBLISHED zero is a measurement and still prices to zero.
    real_zero = week_table(_book(_quote(open_interest=0.0)), ASOF)[0]
    assert real_zero.gex == 0.0


def test_the_page_renders_an_unknown_gex_as_an_em_dash():
    """Upstream and downstream in sync: the reader has to handle the None.

    A serialiser that starts emitting null against a renderer that prints
    `$NaNM` has moved the defect rather than fixed it. `mm()` is the function
    `index.html` formats this column with.
    """
    page = (pathlib.Path(__file__).resolve().parents[1]
            / "src" / "tbot" / "web" / "static" / "index.html").read_text()
    assert 'const mm=v=>v==null?"—"' in page, (
        "index.html no longer renders a null GEX as an em dash")
    assert "mm(r.gex)" in page, "the week table stopped formatting gex with mm()"
