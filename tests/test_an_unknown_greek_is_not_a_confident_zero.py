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
from tbot.compute.greeks import (
    VEGA_POINT,
    bs_gamma,
    bs_price,
    bs_vega,
    bs_vega_per_point,
)
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.nasdaq_chain import parse_nasdaq, quotes_struck_at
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
    2026-09-03: the 188 rows within 3% of the $372.805 spot carrying a
    positive vendor vega, 1 to 834 days to expiry. `bs_vega` over the
    published figure runs 97.9x to 100.8x, median 99.9x, which is the
    statement "the vendor publishes per point" in a form that fails the build
    if either side ever changes convention.

    **The whole range is pinned, not just the median**, because the median
    alone was pinned before and the docstring beside it quoted a floor of
    98.5x that reproduces from no tenor treatment at all. These figures are on
    `years_to_expiry` -- continuous, to the 16:00 Eastern expiration moment.
    On WHOLE-DAY tenors the same 188 rows give 82.3x to 100.8x, median 99.4x:
    same conclusion, four times the low tail, because a 1-DTE row's vega is
    acutely tenor-sensitive. Both are asserted, so neither number can drift
    into the other's docstring again.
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

    assert len(ratios) == 188, (
        f"the near-the-money population moved: {len(ratios)} rows, not 188; "
        f"the quoted range is only a measurement of the population it names")
    assert 99.0 <= st.median(ratios) <= 101.0, (
        f"the vendor's vega scale moved: median bs_vega/published = "
        f"{st.median(ratios):.2f}, not ~100")
    assert (round(min(ratios), 1), round(max(ratios), 1)) == (97.9, 100.8), (
        f"the range `greeks.bs_vega`'s docstring quotes is "
        f"{min(ratios):.1f}x-{max(ratios):.1f}x, not 97.9x-100.8x")

    # The same rows on WHOLE-DAY tenors, which is the treatment an independent
    # reproduction reached for and got a four-times-wider low tail from. Both
    # numbers are written down so neither can be quoted as the other.
    whole_day = []
    for row in payload["data"]["options"]:
        body = row["option"][-15:]
        expiry = dt.datetime.strptime(body[:6], "%y%m%d").date()
        strike = int(body[7:]) / 1000.0
        if row["iv"] <= 0 or row["vega"] <= 0:
            continue
        if abs(strike - spot) / spot > 0.03:
            continue
        days = (expiry - asof.date()).days
        if days <= 0:
            continue
        whole_day.append(bs_vega(spot, strike, days / 365.0, row["iv"])
                         / row["vega"])
    assert (round(min(whole_day), 1), round(st.median(whole_day), 1),
            round(max(whole_day), 1)) == (82.3, 99.4, 100.8), (
        "the whole-day-tenor figures this docstring records have moved")
    assert min(whole_day) < min(ratios), (
        "a whole-day tenor overstates a 1-DTE row's remaining life, so its "
        "low tail must be the wider one; if it is not, `years_to_expiry` has "
        "stopped measuring to the expiration moment")
    # And the two exported conventions differ by exactly that hundred, so a
    # caller that picks the wrong one is wrong by a factor nothing downstream
    # range-checks rather than by a rounding.
    assert bs_vega(spot, spot, 0.1, 0.45) == pytest.approx(
        bs_vega_per_point(spot, spot, 0.1, 0.45) / VEGA_POINT)
    assert VEGA_POINT == 0.01


def test_neither_parser_writes_the_per_1_00_vega_into_the_per_point_column():
    """A 100x scale error in `yahoo_chain` passed the ENTIRE suite. Reproduced.

    The mistake is a claim, not a line of code. The commit that added
    `bs_vega`/`bs_vega_per_point` said "Both conventions are exported,
    separately named, and a test fails the build if either side ever moves."
    That is true of the two FUNCTIONS and was false of the two CALL SITES.

    REPRODUCED before this test was written: `bs_vega_per_point` was replaced
    with `bs_vega` in `yahoo_chain.build_quote` alone and the full suite ran
    to **exit 0 with zero FAILED lines**. The equivalent defect in
    `nasdaq_chain` IS caught, but only incidentally -- by the magnitude band
    `0.2 < call.vega < 1.0` in `test_vega_is_computed_not_declared_zero`, which
    has no counterpart on the Yahoo row two assertions below it.
    `test_a_computed_vega_is_on_the_vendors_per_point_scale` does not help: it
    compares `bs_vega` to the vendor and to `bs_vega_per_point` and never to
    what a parser actually writes, so it passes unchanged with BOTH parsers
    switched to the per-1.00 convention.

    `yahoo_chain` is a `critical=True` chain source and writes into the same
    `option_book.vega` column as Cboe's PUBLISHED per-point figure. Two scales
    in one column is "never mix sources inside one snapshot" with a factor of
    a hundred attached, and nothing downstream range-checks a vega.

    So this pins the call sites, both of them, against the exported constant
    rather than against a remembered magnitude.
    """
    expiry = dt.date(2026, 10, 16)
    strike = 370.0
    iv, r = 0.45, 0.04

    # ---- Yahoo. `build_quote` dates an undated row at 12:00 UTC on `asof`.
    row = {"contractSymbol": "TSLA261016C00370000", "strike": strike,
           "expiration": int(dt.datetime(2026, 10, 16, tzinfo=dt.UTC).timestamp()),
           "bid": 9.6, "ask": 9.8, "lastPrice": 9.7, "volume": 19315,
           "openInterest": 10604, "impliedVolatility": iv}
    yq = build_quote(row, spot=NASDAQ_SPOT, asof=NASDAQ_ASOF, right="C", r=r)
    assert yq is not None and yq.vega_known
    instant = dt.datetime.combine(NASDAQ_ASOF, dt.time(12), tzinfo=dt.UTC)
    years = years_to_expiry(instant, expiry)
    assert yq.vega == pytest.approx(
        bs_vega_per_point(NASDAQ_SPOT, strike, years, iv, r)), (
        "yahoo_chain stopped writing the per-POINT vega")
    assert yq.vega != pytest.approx(bs_vega(NASDAQ_SPOT, strike, years, iv, r)), (
        "yahoo_chain is writing the per-1.00 vega into a per-point column")

    # ---- Nasdaq, in the same test, because one guarded site is how this
    # happened. Its IV is solved from the mid rather than handed over, so the
    # scale is pinned against `bs_vega_per_point` at the parser's own IV.
    call = next(q for q in _nasdaq_snapshot().quotes if q.right == "C")
    # At the parser's own pricing instant. `NASDAQ_INGEST` is 00:31 Eastern, so
    # the book was struck at the previous session's close and that is where
    # `nasdaq_chain` now solves it; reading the tenor from the arrival instant
    # would make this test disagree with the parser about the contract, not
    # about the vega convention it is here to pin.
    t = years_to_expiry(quotes_struck_at(NASDAQ_INGEST), expiry)
    assert call.vega == pytest.approx(
        bs_vega_per_point(NASDAQ_SPOT, strike, t, call.iv, 0.04))
    assert call.vega != pytest.approx(
        bs_vega(NASDAQ_SPOT, strike, t, call.iv, 0.04))

    # ---- And the magnitude, on BOTH, so a reader who never opens
    # `greeks.py` can still see which convention landed: a ~37-day
    # at-the-money TSLA call near $368 is worth tens of cents per share per
    # volatility point, not tens of dollars.
    for q, name in ((yq, "yahoo_chain"), (call, "nasdaq_chain")):
        assert 0.2 < q.vega < 1.0, (
            f"{name} wrote vega {q.vega:.4f}: that is the per-1.00 scale, "
            f"a factor of {VEGA_POINT:g} out, into the column Cboe publishes "
            f"per point")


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

    **This test used to be a 1.0 s budget against a ~0.04 s operation**, which
    could not fail short of a 25x regression and was therefore not evidence of
    anything about vega. It is now RELATIVE, which is both the honest claim and
    the only one that survives being run on a shared machine.

    The claim is mechanical: `bs_vega_per_point` is one `phi(d1)` on the same
    `d1_d2` the solve already produces -- the identical shape as `bs_gamma`.
    So it must cost about what gamma costs. MEASURED on this fixture's 1,963
    priced rows, best of nine runs: gamma 0.00085 s, vega 0.00085 s, ratio
    1.005. The alternative that would break this -- vega by a central finite
    difference on the price, two `bs_price` calls -- costs 0.00265 s, ratio
    3.12, and fails the assertion below.

    The absolute headroom is kept as a second assertion and is read from the
    cycle budget rather than typed, so it cannot quietly stop meaning
    "a fraction of a cycle" if the loop ever speeds up.
    """
    import time

    from tbot.config import DEFAULTS

    payload = json.loads(gzip.decompress(FIXTURE.read_bytes()))
    spot = payload["data"]["current_price"]
    asof = dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC)
    priced = []
    for row in payload["data"]["options"][:2293]:
        body = row["option"][-15:]
        expiry = dt.datetime.strptime(body[:6], "%y%m%d").date()
        if row["iv"] <= 0:
            continue
        priced.append((int(body[7:]) / 1000.0,
                       years_to_expiry(asof, expiry), row["iv"]))
    assert len(priced) > 1000, "the fixture stopped carrying a priced book"

    def best_of(fn, n: int = 7) -> float:
        """Minimum of n runs: the standard robust estimator for a timing.

        A median or a mean on a shared machine measures the machine; the
        minimum measures the code, because nothing makes a run faster than it
        can be and everything makes it slower.
        """
        return min(_timed(fn) for _ in range(n))

    def _timed(fn) -> float:
        started = time.perf_counter()
        fn()
        return time.perf_counter() - started

    def gamma_pass():
        for strike, years, iv in priced:
            bs_gamma(spot, strike, years, iv)

    def vega_pass():
        for strike, years, iv in priced:
            bs_vega_per_point(spot, strike, years, iv)

    gamma_s = best_of(gamma_pass)
    vega_s = best_of(vega_pass)
    assert vega_s < 2.0 * gamma_s, (
        f"vega costs {vega_s / gamma_s:.2f}x gamma over {len(priced)} rows; it "
        f"is the same one-phi(d1) shape and must cost about the same. A "
        f"finite-difference vega measures 3.1x here and is what this catches")

    # And the absolute, against the budget the loop actually has.
    assert vega_s < 0.01 * float(DEFAULTS["cycle_seconds"])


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


def _bare_vega_handoffs(path: pathlib.Path) -> list[tuple[int, str]]:
    """Every place in one module that passes a quote's ``vega`` on ALONE.

    A "bare handoff" is a `vega` whose value renders as `<something>.vega` --
    the attribute read straight off an ``OptionQuote`` -- with no
    ``vega_known`` travelling beside it, either inside the same dict literal
    or as a keyword of the same call. That pairing is the whole mechanism: the
    number is meaningless without the flag, and every consumer that has lost
    the flag has silently turned "nobody computed this" into "measured zero".

    Deliberately NOT keyed on the enclosing function or module. The T7 guard
    was keyed on two file paths, and the fourth site was in a third file.
    """
    tree = ast.parse(path.read_text())
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            if "vega" not in keys:
                continue
            value = next(v for k, v in zip(node.keys, node.values, strict=True)
                         if isinstance(k, ast.Constant) and k.value == "vega")
            companion = "vega_known" in keys
        elif isinstance(node, ast.Call):
            kw = {k.arg for k in node.keywords if k.arg}
            if "vega" not in kw:
                continue
            value = next(k.value for k in node.keywords if k.arg == "vega")
            companion = "vega_known" in kw
        else:
            continue
        rendered = ast.unparse(value)
        if companion or "vega_known" in rendered:
            continue
        if isinstance(value, ast.Attribute) and value.attr == "vega":
            out.append((getattr(value, "lineno", 0), rendered))
    return out


def test_a_fourth_site_does_not_write_an_unknown_vega_as_a_confident_zero():
    """`learning/shadow.py:137` wrote `vega=q.vega` into a column with no flag.

    The T7 guard above walks exactly two files -- `app.py` and
    `compute/signal_desk.py` -- because those are the three sites the PRD
    named. `record_forward_cycle` is a fourth, it is not a dict literal but a
    keyword argument, and it writes into `shadow_prediction.vega`: a nullable
    REAL with NO `vega_known` companion column (`schema.sql`), so the
    substitution is unrecoverable the moment it is stored.

    T12 made that site strictly WORSE. Before it, `nasdaq_chain` and
    `yahoo_chain` wrote `vega=0.0` on every row, so the column was uniformly a
    placeholder and obviously so. After it, the solved rows carry real
    per-point numbers and the unsolved rows still carried 0.0 -- now
    indistinguishable from a genuine zero, permanently, in a per-contract
    record. MEASURED on the live ledger, read-only 2026-09-19: 115
    `shadow_prediction` rows, 81 with `vega` exactly 0.0, 0 NULL.

    So this guard walks the WHOLE tree rather than a list of files, which is
    the only version of it that could have caught the fourth site.
    """
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
    offenders = [(path.relative_to(root).as_posix(), lineno, rendered)
                 for path in sorted(root.rglob("*.py"))
                 for lineno, rendered in _bare_vega_handoffs(path)]
    assert offenders == [], (
        "a vega is handed on without the flag that says whether anybody "
        "computed it: " + "; ".join(f"{f}:{ln} -> {r}" for f, ln, r in offenders))


def test_an_unsolved_shadow_candidate_stores_a_null_vega_not_a_zero():
    """The behavioural half of the guard above: what actually reaches the row.

    `shadow_prediction.vega` is nullable and has no companion flag, so NULL is
    the only thing it can say "nobody computed this" with. A solved quote must
    still deliver its number -- a guard that refuses everything is not honesty,
    it is a second way to lose the term.
    """
    from tbot.learning.shadow import record_forward_cycle
    from tbot.storage.db import connect, migrate

    conn = connect(":memory:")
    migrate(conn)
    try:
        result = _shadow_cycle(
            _shadow_quote(vega=0.2251, vega_known=True),
            _shadow_quote(occ_symbol="TSLA260918C00380000", strike=380.0,
                          vega=0.0, vega_known=False),
        )
        written = record_forward_cycle(
            conn, result, config={"shadow_loop_top_n": 5},
            spot=368.0, spot_source="test")
        assert written == 2

        rows = {r[0]: r[1] for r in
                conn.execute("SELECT strike, vega FROM shadow_prediction")}
        assert rows[370.0] == pytest.approx(0.2251)
        assert rows[380.0] is None, (
            "an unsolved vega was stored as a number; on disk a year later it "
            "reads as a contract the market priced at no volatility exposure")
    finally:
        conn.close()


SHADOW_AT = dt.datetime(2026, 9, 18, 13, 50, tzinfo=dt.UTC)


def _shadow_quote(**over) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00370000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=370.0,
        bid=1.38, ask=1.42, bid_size=None, ask_size=None, last=1.40,
        volume=100.0, open_interest=500.0, iv=0.44,
        delta=0.45, gamma=0.012, theta=-0.05,
    )
    base.update(over)
    return OptionQuote(**base)


def _shadow_cycle(*quotes: OptionQuote):
    """One `CycleResult` carrying a priced candidate per quote."""
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.risk.rules import RiskDecision, Verdict

    result = CycleResult(at=SHADOW_AT, level=Level.L4_FULL, market_open=True)
    result.priced_candidates = [
        (OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                     limit_price=q.ask, submitted_at=SHADOW_AT,
                     profit_target=10.0, quote_age_s=5.0, underlying_age_s=5.0,
                     meta={"strategy": "test", "confidence": 0.55}),
         RiskDecision(allowed=True, verdicts=[Verdict.ok("R1")]))
        for q in quotes
    ]
    return result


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
