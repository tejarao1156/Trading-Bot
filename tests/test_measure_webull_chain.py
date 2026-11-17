"""``scripts/measure_webull_chain.py``: the design section 7 arming gate.

Every test here is named after the mistake it guards against (WB-2 verifier
round 2, finding N4 / the round-3 architect addition), driven against the
script's own pure helper functions -- never a real network call, never the
credentialed SDK, and never the running bot except through a monkeypatched
stand-in for its dashboard.

**The script is loaded by a fixture, never at collection.** It used to be
executed at this module's import, and the script then ran python-dotenv over
the operator's real ``.env`` at ITS import -- so collecting the suite put the
Webull DATA switch, keys and a production endpoint into ``os.environ`` before
any fixture could stop it (WB-2 verifier round 4, B1).
``test_the_measurement_tests_executed_the_script_at_collection`` below holds
this module to that.
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import logging
import os
import pathlib

import pytest

from tbot.data.chain import OptionQuote

_SCRIPT = (pathlib.Path(__file__).resolve().parents[1] / "scripts"
          / "measure_webull_chain.py")


@pytest.fixture(scope="module")
def mwc():
    spec = importlib.util.spec_from_file_location("measure_webull_chain",
                                                  _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _q(occ: str, *, expiry: dt.date, quoted_at: dt.datetime | None,
      last_trade_at: dt.datetime | None = None, bid: float = 1.0,
      ask: float = 1.1, volume_known: bool = True,
      open_interest_known: bool = True, iv_known: bool = True,
      vega_known: bool = True) -> OptionQuote:
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=expiry, right="C", strike=100.0,
        bid=bid, ask=ask, bid_size=1.0, ask_size=1.0, last=bid, volume=1.0,
        open_interest=1.0, iv=0.5, delta=0.3, gamma=0.01, theta=-0.01,
        vega=0.05, volume_known=volume_known,
        open_interest_known=open_interest_known, iv_known=iv_known,
        vega_known=vega_known, quoted_at=quoted_at,
        last_trade_at=last_trade_at)


NOW = dt.datetime(2026, 9, 24, 14, 0, 0, tzinfo=dt.UTC)
EXPIRY = dt.date(2026, 10, 20)


# ============================================================ M5 / Pyth key
def test_the_pyth_gap_read_the_freshness_flag_instead_of_the_dashboards_own_spot_key(
    mwc, monkeypatch,
):
    """``/api/market`` serves the live spot under ``realtime_spot``, not
    ``underlying_realtime`` -- that key is a BOOLEAN freshness flag on the
    Webull book itself. Reading it as the Pyth price would have compiled and
    run (``bool`` is an ``int`` subclass, so ``float(True) == 1.0``) and
    made M5's gap-to-Pyth silently, permanently wrong (n>0 but every value
    nonsense) rather than the honestly-absent n=0 the prior version at least
    produced."""
    body = {"realtime_spot": 379.65, "underlying_realtime": True}

    def _fake_urlopen(url, timeout=5):
        class _R:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *exc):
                return False

            def read(self_inner):
                return json.dumps(body).encode()

        return _R()

    monkeypatch.setattr(mwc.json, "load",
                        lambda fp: body)  # sidestep the file-like protocol
    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    result = mwc._pyth_underlying()
    assert result == 379.65, (
        f"_pyth_underlying() returned {result!r} -- expected the dashboard's "
        "own realtime_spot key (379.65), not a value derived from the "
        "underlying_realtime freshness flag (which would read as 1.0)")


def test_the_pyth_gap_was_always_n_equals_zero_against_the_real_dashboard(
    mwc, monkeypatch,
):
    """The mirror of the test above, driven the other way: a dashboard body
    that has ONLY the real key (no ``underlying_realtime`` at all, as the
    live ``/api/market`` payload the design measured actually looks) must
    still be read."""
    body = {"realtime_spot": 401.23}

    def _fake_urlopen(url, timeout=5):
        class _R:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *exc):
                return False

        return _R()

    monkeypatch.setattr(mwc.json, "load", lambda fp: body)
    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    assert mwc._pyth_underlying() == 401.23, (
        "a dashboard body carrying only the real 'realtime_spot' key was "
        "not read at all -- M5's gap to Pyth would be n=0 forever, exactly "
        "the WB-2 round-2 finding this guards against")


# ======================================== M5 / gap measured against Pyth
class _FakeSnapshot:
    """A minimal stand-in for ``ChainSnapshot`` -- only the attributes
    ``run()`` actually reads."""

    def __init__(self, *, spot, underlying_last, underlying_last_ts,
                quotes=None, data_age_s=0.0):
        self.spot = spot
        self.underlying_last = underlying_last
        self.underlying_last_ts = underlying_last_ts
        self.quotes = quotes or []
        self.data_age_s = data_age_s


def _builder_returning(snap):
    """A fake ``WebullChainBuilder`` that ships one canned snapshot forever
    -- never the credentialed reader, never a real listing."""

    class _OneSnapshotBuilder:
        def __init__(self, reader, data_dir):
            pass

        def fetch(self, now):
            return snap

        @property
        def last_cycle_stats(self):
            return {"hot_asked": 0, "hot_answered": 0, "warm_asked": 0,
                    "warm_answered": 0, "listing_size": 1,
                    "hot_symbols": frozenset()}

    return _OneSnapshotBuilder


class _FixedPythClient:
    """A fake Pyth client returning the same reading every ``fetch()``."""

    def __init__(self, quote):
        self._quote = quote

    def fetch(self, now):
        return self._quote


class _FixedPythQuote:
    def __init__(self, price, at):
        self.price = price
        self.at = at


def test_the_pyth_gap_was_measured_against_a_two_source_median_not_pyth(
    mwc, monkeypatch, tmp_path,
):
    """Survivor 6, VALIDATE-0927-FINDINGS.json: M5's 'gap to Pyth' read
    ``/api/market``'s ``realtime_spot``, which is ``RotatingSpot.
    consensus()`` -- the MEDIAN of every fresh source (today Pyth AND
    stockanalysis), not Pyth by itself, and read off the bot's last cycle
    rather than fetched at this script's own instant.

    Scenario: a stock print that agrees almost exactly with a REAL Pyth
    reading, next to a stale two-source dashboard consensus that does not.
    On the code this guards against, the reported 'Pyth gap' is actually the
    large consensus distance; fixed, it is the true, tiny Pyth distance."""
    real_pyth_price = 400.00
    stock_print = 400.02
    stale_consensus = 372.00  # what the dashboard's realtime_spot serves

    snap = _FakeSnapshot(spot=stock_print, underlying_last=stock_print,
                         underlying_last_ts=NOW)
    pyth_quote = _FixedPythQuote(price=real_pyth_price, at=NOW)

    monkeypatch.setattr(mwc, "_build_reader", lambda: (object(), None))
    monkeypatch.setattr(mwc, "WebullChainBuilder", _builder_returning(snap))
    monkeypatch.setattr(
        mwc, "_build_pyth_client",
        lambda: (_FixedPythClient(pyth_quote), None))
    monkeypatch.setattr(mwc, "_pyth_underlying", lambda: stale_consensus)

    report = mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path)

    true_gap = abs(stock_print - real_pyth_price)
    consensus_gap = abs(stock_print - stale_consensus)
    assert report["m5_pyth_gap_usd_median"] == pytest.approx(true_gap), (
        f"m5_pyth_gap_usd_median={report['m5_pyth_gap_usd_median']} -- "
        f"expected the real Pyth gap (${true_gap:.2f}), not the dashboard "
        f"consensus gap (${consensus_gap:.2f})")
    assert report["m5_pyth_gap_n"] == 1
    # the consensus number must still be reported, but under its own name --
    # never presented as the Pyth comparison (fix_hint: "never the Pyth
    # name").
    assert report["m5_consensus_gap_usd_median"] == pytest.approx(
        consensus_gap)


def test_the_pyth_gap_dropped_a_pair_whose_stamps_did_not_agree(
    mwc, monkeypatch, tmp_path,
):
    """A Pyth reading stamped well outside the pairing bound is not paired
    with the stock print at all -- CLAUDE.md's "missing data must never
    become invented data" applies to a stale pairing exactly as it does to a
    missing reading."""
    snap = _FakeSnapshot(
        spot=400.0, underlying_last=400.0, underlying_last_ts=NOW)
    stale_quote = _FixedPythQuote(
        price=400.05, at=NOW - dt.timedelta(
            seconds=mwc.PYTH_GAP_MAX_PAIR_SKEW_S + 5))

    monkeypatch.setattr(mwc, "_build_reader", lambda: (object(), None))
    monkeypatch.setattr(mwc, "WebullChainBuilder", _builder_returning(snap))
    monkeypatch.setattr(
        mwc, "_build_pyth_client",
        lambda: (_FixedPythClient(stale_quote), None))
    monkeypatch.setattr(mwc, "_pyth_underlying", lambda: None)

    report = mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path)

    assert report["m5_pyth_gap_n"] == 0, (
        "a pair whose stamps disagree by more than the pairing bound was "
        "counted as a measurement")
    assert report["m5_pyth_gap_pairs_dropped"] == 1
    assert "skew" in (report["m5_pyth_gap_reason"] or "")


def test_the_pyth_gap_with_no_key_configured_said_so_rather_than_reporting_silence(
    mwc, monkeypatch, tmp_path,
):
    """No Pyth key -> m5_pyth_gap_n is 0 with a stated reason, never a
    substituted reference (fix_hint, survivor 6)."""
    snap = _FakeSnapshot(
        spot=400.0, underlying_last=400.0, underlying_last_ts=NOW)

    monkeypatch.setattr(mwc, "_build_reader", lambda: (object(), None))
    monkeypatch.setattr(mwc, "WebullChainBuilder", _builder_returning(snap))
    monkeypatch.setattr(
        mwc, "_build_pyth_client", lambda: (None, "no Pyth key configured"))
    monkeypatch.setattr(mwc, "_pyth_underlying", lambda: None)

    report = mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path)

    assert report["m5_pyth_gap_n"] == 0
    assert report["m5_pyth_gap_usd_median"] is None
    assert report["m5_pyth_gap_reason"] == "no Pyth key configured"


# ============================================== refused cycles keep no reason
def _builder_refusing_with_logged_reason(reason: str):
    """A fake ``WebullChainBuilder`` shaped exactly like the real
    ``_fetch_uncached``'s own refusal branches: it logs a WARNING on the
    builder's own logger and then returns ``None`` -- never raises."""

    class _RefusingBuilder:
        def __init__(self, reader, data_dir):
            pass

        def fetch(self, now):
            logging.getLogger("tbot.data.webull_chain").warning(reason)
            return None

        @property
        def last_cycle_stats(self):
            return None

    return _RefusingBuilder


def test_a_refused_cycle_left_no_reason_in_the_report(
    mwc, monkeypatch, tmp_path,
):
    """Survivor 7, VALIDATE-0927-FINDINGS.json: G0's own gate (cycles_
    refused) carried nothing but a bare count -- whether a refusal happened
    in warm-up or mid-session, and WHY, existed only as a log line this
    script never captured. A fake builder that refuses with a logged reason
    (exactly ``WebullChainBuilder._fetch_uncached``'s own shape) must have
    that reason reach the JSON report."""
    the_reason = "webull_chain: no usable listing; refusing the cycle"

    monkeypatch.setattr(mwc, "_build_reader", lambda: (object(), None))
    monkeypatch.setattr(
        mwc, "WebullChainBuilder",
        _builder_refusing_with_logged_reason(the_reason))
    monkeypatch.setattr(mwc, "_build_pyth_client", lambda: (None, "n/a"))

    report = mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path)

    assert report["cycles_refused"] == 1
    assert report.get("refusals"), (
        "a refused cycle left no entry in the report's own refusals list")
    entry = report["refusals"][0]
    assert entry["reason"] == the_reason, (
        f"the report's refusal reason was {entry.get('reason')!r}, not the "
        "builder's own logged WARNING text")
    assert entry["cycle"] == 0
    assert "at_et" in entry, "the refusal carries no wall-clock instant"


def test_a_refusal_with_no_logged_reason_said_so_rather_than_inventing_one(
    mwc, monkeypatch, tmp_path,
):
    """A refusal the builder logs nothing about (should not happen with the
    current builder, but a future refusal branch might forget to) must
    report an honest, stated absence -- never a fabricated reason."""

    class _SilentlyRefusingBuilder:
        def __init__(self, reader, data_dir):
            pass

        def fetch(self, now):
            return None

        @property
        def last_cycle_stats(self):
            return None

    monkeypatch.setattr(mwc, "_build_reader", lambda: (object(), None))
    monkeypatch.setattr(
        mwc, "WebullChainBuilder", _SilentlyRefusingBuilder)
    monkeypatch.setattr(mwc, "_build_pyth_client", lambda: (None, "n/a"))

    report = mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path)

    assert report["refusals"][0]["reason"] == (
        "refused with no reason logged by the builder")


def test_a_mid_session_refusal_was_distinguished_from_a_warm_up_refusal(
    mwc, monkeypatch, tmp_path,
):
    """G0 must be able to tell a warm-up refusal (before the builder ever
    shipped a snapshot) from a mid-session one -- the same bare count could
    mean either, and they call for opposite conclusions about whether the
    source is safe to arm."""
    calls = {"n": 0}
    snap = _FakeSnapshot(
        spot=400.0, underlying_last=400.0, underlying_last_ts=NOW)

    class _FlakyBuilder:
        def __init__(self, reader, data_dir):
            pass

        def fetch(self, now):
            calls["n"] += 1
            if calls["n"] == 2:
                logging.getLogger("tbot.data.webull_chain").warning(
                    "webull_chain: no usable listing; refusing the cycle")
                return None
            return snap

        @property
        def last_cycle_stats(self):
            return {"hot_asked": 0, "hot_answered": 0, "warm_asked": 0,
                    "warm_answered": 0, "listing_size": 1,
                    "hot_symbols": frozenset()}

    monkeypatch.setattr(mwc, "_build_reader", lambda: (object(), None))
    monkeypatch.setattr(mwc, "WebullChainBuilder", _FlakyBuilder)
    monkeypatch.setattr(mwc, "_build_pyth_client", lambda: (None, "n/a"))
    monkeypatch.setattr(mwc, "_pyth_underlying", lambda: None)

    report = mwc.run(cycles=3, interval_s=0.0, data_dir=tmp_path)

    assert report["cycles_refused"] == 1
    assert report["cycles_refused_after_warmup"] == 1, (
        "a refusal that happened AFTER a snapshot had already shipped was "
        "not distinguished from a warm-up refusal")
    assert report["refusals"][0]["after_warmup"] is True


# ==================================================================== M1
def test_row_age_included_warm_rows_not_only_hot(mwc):
    """M1 is specified on HOT rows (design section 7). ``ChainSnapshot.
    quotes`` mixes hot rows answered this cycle with warm rows up to
    ``WARM_MAX_AGE_S`` (900s) older, with no field saying which is which --
    folding warm rows into M1's row-age percentiles would pull p90/p99
    toward numbers the gate (hot p90 <=30s / <=1200s) was never about."""
    hot_sym, warm_sym = "TSLA261020C00100000", "TSLA261020C00200000"
    quotes = [
        _q(hot_sym, expiry=EXPIRY, quoted_at=NOW - dt.timedelta(seconds=5)),
        _q(warm_sym, expiry=EXPIRY, quoted_at=NOW - dt.timedelta(seconds=890)),
    ]
    hot_only = mwc._hot_quotes(quotes, frozenset({hot_sym}))
    assert [q.occ_symbol for q in hot_only] == [hot_sym], (
        "a warm row leaked into the 'hot' filter -- M1 would score the "
        "whole book by the warm sweep's own staleness, not the hot band's")


def test_row_age_with_no_hot_symbols_recorded_reported_nothing_rather_than_everything(mwc):
    """When ``last_cycle_stats`` carries no hot-symbol set at all (``None``
    or empty -- an older builder, or a refused cycle), the safe reading is
    "nothing known to be hot", never "treat every row as hot"."""
    quotes = [_q("TSLA261020C00100000", expiry=EXPIRY, quoted_at=NOW)]
    assert mwc._hot_quotes(quotes, None) == []
    assert mwc._hot_quotes(quotes, frozenset()) == []


# ==================================================================== M2
def test_the_last_trade_time_match_share_ignored_rows_missing_either_stamp(mwc):
    """M2 (design section 7): the share of rows where the vendor's
    ``quote_time`` equals its own ``last_trade_time``. A row missing EITHER
    stamp must not count as a mismatch (or a match) -- only pairs where both
    are known say anything about F6's open question."""
    t = NOW - dt.timedelta(seconds=5)
    quotes = [
        _q("A", expiry=EXPIRY, quoted_at=t, last_trade_at=t),          # match
        _q("B", expiry=EXPIRY, quoted_at=t,
          last_trade_at=t - dt.timedelta(seconds=2)),                  # differ
        _q("C", expiry=EXPIRY, quoted_at=t, last_trade_at=None),       # unpaired
        _q("D", expiry=EXPIRY, quoted_at=None, last_trade_at=t),       # unpaired
    ]
    share, n = mwc._m2_quote_time_equals_last_trade(quotes)
    assert n == 2, f"n={n} -- rows missing either stamp were counted"
    assert share == pytest.approx(0.5), f"share={share} over the 2 paired rows"


def test_the_last_trade_time_match_share_with_no_paired_rows_was_reported_as_zero(mwc):
    """No row carrying both stamps must report ``(None, 0)`` -- not an
    invented 0% or a division by zero -- CLAUDE.md's "missing data must
    never become invented data"."""
    quotes = [_q("A", expiry=EXPIRY, quoted_at=NOW, last_trade_at=None)]
    assert mwc._m2_quote_time_equals_last_trade(quotes) == (None, 0)
    assert mwc._m2_quote_time_equals_last_trade([]) == (None, 0)


# ==================================================================== M3
def test_field_presence_was_measured_over_unquotable_rows_too(mwc):
    """M3's field-presence rates (volume/OI/IV/vega known) are specified
    over QUOTABLE rows -- a row with no mid (no usable market at all) has
    nothing meaningful to say about whether its OTHER fields were known,
    and mixing it in would understate presence for reasons unrelated to
    field coverage."""
    quotable = _q("A", expiry=EXPIRY, quoted_at=NOW, bid=1.0, ask=1.1,
                 volume_known=True, open_interest_known=False)
    unquotable = _q("B", expiry=EXPIRY, quoted_at=NOW, bid=0.0, ask=0.0,
                    volume_known=False, open_interest_known=False)
    # `mid` is None when both bid and ask are 0 (chain.py's own OptionQuote.mid)
    assert unquotable.mid is None, "the scenario itself needs an unquotable row"

    out = mwc._field_presence([quotable, unquotable])
    assert out["n"] == 1, f"n={out['n']} -- the unquotable row was counted"
    assert out["volume_known"] == 1.0
    assert out["open_interest_known"] == 0.0


def test_field_presence_with_no_quotable_rows_was_reported_as_zero(mwc):
    unquotable = _q("A", expiry=EXPIRY, quoted_at=NOW, bid=0.0, ask=0.0)
    out = mwc._field_presence([unquotable])
    assert out["n"] == 0
    assert out["volume_known"] is None, (
        "no quotable rows must report None, not an invented 0% or 100%")


# ==================================================================== M6
def test_near_expiry_present_pins_the_dte_range_arithmetic(mwc):
    """``_near_expiry_present`` itself only decides the day-count range once
    ``asof`` is already the correct calendar date -- it takes ``asof`` as an
    explicit argument and derives nothing. This test pins exactly that range
    arithmetic (0 <= DTE <= the 60-day warm ceiling); it says nothing about
    WHICH date a caller passes in as ``asof`` -- see
    ``test_a_near_expiry_check_used_the_utc_date_instead_of_the_market_date``
    below for that half, which is where the actual CLAUDE.md section-1
    mistake (UTC versus the market's own Eastern date) lives."""
    asof = dt.date(2026, 9, 24)
    near = dt.date(2026, 10, 20)  # 26 days out
    far = dt.date(2027, 3, 1)     # far past the 60-day warm ceiling
    assert mwc._near_expiry_present([far], asof) is False
    assert mwc._near_expiry_present([far, near], asof) is True
    assert mwc._near_expiry_present([], asof) is False


def test_a_near_expiry_check_used_the_utc_date_instead_of_the_market_date(mwc):
    """CLAUDE.md section 1: the market's date is Eastern, never UTC. At
    21:34 Eastern the UTC date is already tomorrow, which shifts every
    expiry's days-to-expiry by one calendar day right at that boundary.

    This drives the actual caller-facing M6 path,
    ``mwc._m6_near_expiry_present(hot_quotes, now)`` -- which derives
    ``asof`` from ``now`` itself -- rather than ``_near_expiry_present``'s
    own range arithmetic pinned above with an already-correct ``asof``
    handed in explicitly. WB-2 verifier round 3, finding B2: a version of
    this test that stopped at the pure range function passed even with
    ``asof = now.date()`` (the UTC date) reinstated in the caller, because
    nothing exercised the caller's own date derivation -- a decorative test
    that pins the wrong half of the mistake it is named after."""
    # 21:34 Eastern on 2026-09-24 (EDT, UTC-4) is 01:34 UTC on 2026-09-25.
    now = dt.datetime(2026, 9, 25, 1, 34, tzinfo=dt.UTC)
    from tbot.compute.timeto import market_date
    assert market_date(now) == dt.date(2026, 9, 24), (
        "the scenario itself needs the Eastern and UTC dates to disagree")

    # 61 days out from the correct (Eastern) market date -- past the near-
    # expiry ceiling -- but only 60 days out from the WRONG (UTC) date,
    # which the defect would misreport as present.
    far_by_eastern_near_by_utc = dt.date(2026, 11, 24)
    hot_quotes = [_q("TSLA261124C00100000",
                     expiry=far_by_eastern_near_by_utc, quoted_at=now)]

    assert mwc._m6_near_expiry_present(hot_quotes, now) is False, (
        "a near-expiry check driven by the wrong (UTC) date reported an "
        "expiry as present when the market's own (Eastern) date puts it "
        "past the near-expiry ceiling")


# ==================================================================== M7
def test_parity_gap_with_no_spot_or_no_underlying_was_reported_as_none(mwc):
    class _Snap:
        spot = None
        underlying_last = 100.0

    assert mwc._m7_parity_gap_usd(_Snap()) is None


def test_parity_gap_was_computed_as_the_absolute_difference(mwc):
    """M7's gap is a distance, whichever side parity lands on.

    Both orderings, because each catches a different way of dropping
    ``abs()``: with parity ABOVE the print, ``underlying - spot`` goes
    negative; with parity BELOW it, ``spot - underlying`` does. The round-4
    version held only the first ordering, so deleting ``abs()`` to leave
    ``spot - underlying_last`` -- the natural form of the mistake -- still
    passed (WB-2 verifier round 4, B2). A negative gap would pull M7's
    median toward zero and make a disagreeing parity spot look like an
    agreeing one."""
    class _Above:
        spot = 100.25
        underlying_last = 100.10

    class _Below:
        spot = 100.10
        underlying_last = 100.25

    assert mwc._m7_parity_gap_usd(_Above()) == pytest.approx(0.15)
    assert mwc._m7_parity_gap_usd(_Below()) == pytest.approx(0.15), (
        "a parity spot below the stock print produced a negative gap")


# =================================================== default data directory
def test_the_default_data_dir_wrote_into_the_bots_own_data_directory(
    mwc, monkeypatch, tmp_path,
):
    """The prior default, ``data/webull_chain_measure`` (relative to the
    working directory), collided with the running bot's own ``data_dir`` --
    a measurement script writing into the live bot's directory is exactly
    the kind of second, uncoordinated writer CLAUDE.md's working-practice
    section warns about. The default must be a private temp directory this
    script creates and removes itself; only an EXPLICIT ``--data-dir``
    should point anywhere durable."""
    captured: dict[str, pathlib.Path] = {}

    def _fake_run(cycles, interval_s, data_dir, *, concurrency=1):
        captured["data_dir"] = pathlib.Path(data_dir)
        assert captured["data_dir"].is_dir(), (
            "the temp data_dir must already exist when run() is called")
        return {"measured": False, "reason": "test stub"}

    monkeypatch.setattr(mwc, "run", _fake_run)
    # `main` reads the host's `.env`; this test is about the data directory,
    # and must not read the operator's file to find that out.
    monkeypatch.setattr(mwc, "_load_env", lambda path: 0)
    monkeypatch.setattr(
        "sys.argv", ["measure_webull_chain.py", "--cycles", "1"])

    rc = mwc.main()
    assert rc == 1  # "measured": False
    used = captured["data_dir"]
    assert used != pathlib.Path("data/webull_chain_measure"), (
        f"the default data_dir was the bot's own directory: {used}")
    assert not used.exists(), (
        f"the default temp data_dir ({used}) was not cleaned up after main()")


def test_an_explicit_data_dir_was_still_honoured_and_not_deleted(
    mwc, monkeypatch, tmp_path,
):
    """The cleanup above must NOT reach an explicitly-chosen ``--data-dir``
    -- that is the whole point of naming one (persisting the listing across
    separate invocations, per the script's own docstring)."""
    chosen = tmp_path / "keep-me"
    chosen.mkdir()
    captured: dict[str, pathlib.Path] = {}

    def _fake_run(cycles, interval_s, data_dir, *, concurrency=1):
        captured["data_dir"] = pathlib.Path(data_dir)
        return {"measured": False, "reason": "test stub"}

    monkeypatch.setattr(mwc, "run", _fake_run)
    # `main` reads the host's `.env`; this test is about the data directory,
    # and must not read the operator's file to find that out.
    monkeypatch.setattr(mwc, "_load_env", lambda path: 0)
    monkeypatch.setattr(
        "sys.argv",
        ["measure_webull_chain.py", "--cycles", "1", "--data-dir",
         str(chosen)])

    mwc.main()
    assert captured["data_dir"] == chosen
    assert chosen.exists(), (
        "an explicitly-chosen --data-dir was deleted by the script's own "
        "default-directory cleanup")


# =============================================================== M4 / 429s
def test_a_breaker_open_response_was_never_counted(mwc):
    """M4: any rate-limit ("breaker open") event per cycle. The reader's
    ``breaker_reason()`` is the only signal this protocol exposes for it
    (design section 6) -- a prior version of this script called it through
    unchanged and counted nothing at all."""
    class _Inner:
        def __init__(self):
            self._reasons = iter([None, "api.sandbox.webull.com: breaker "
                                        "open (600s)", None])

        def snapshot(self, symbols):
            return {}

        def list_contracts(self, underlying, pagination_key):
            return ([], None)

        def stock_snapshot(self, symbol):
            return None

        def breaker_reason(self):
            return next(self._reasons)

    counting = mwc._CountingReader(_Inner())
    assert counting.breaker_reason() is None
    assert counting.breaker_open_observations == 0
    assert counting.breaker_reason() is not None
    assert counting.breaker_open_observations == 1
    assert counting.breaker_reason() is None
    assert counting.breaker_open_observations == 1


# ================================================ the operator's .env (B1)
_OPERATOR_SHAPED_ENV = (
    "# dummy values only; the SHAPE of the operator's file, not its contents\n"
    "TBOT_WEBULL_QUOTES=1\n"
    "TBOT_WEBULL_CHAIN=1\n"
    "WEBULL_DATA_APP_KEY=dummy-data-key-not-real\n"
    "WEBULL_DATA_APP_SECRET=dummy-data-secret-not-real\n"
    # .env line 43 as the design (D5) quotes it: a host, then an inline note
    "WEBULL_DATA_ENDPOINT=api.webull.com      # only if y\n"
)
_WEBULL_DATA_NAMES = ("TBOT_WEBULL_QUOTES", "TBOT_WEBULL_CHAIN",
                      "WEBULL_DATA_APP_KEY", "WEBULL_DATA_APP_SECRET",
                      "WEBULL_DATA_ENDPOINT")


def test_importing_the_measurement_script_loaded_the_operators_env(tmp_path):
    """Importing the script must leave ``os.environ`` exactly as it was.

    The round-4 script called python-dotenv's ``load_dotenv`` on
    ``<repo>/.env`` at module import. This test module imported it at
    collection, so every suite run in the main checkout put the operator's
    Webull DATA switch, keys and ``api.webull.com`` into the process
    environment before any fixture ran, and 9 unrelated tests built an armed
    reader for the real-money host (WB-2 verifier round 4, B1).

    Run in a separate process against a COPY of the script beside an
    operator-shaped ``.env`` with dummy values, so the real file is never
    read and this process's environment is never at risk."""
    import subprocess
    import sys

    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    copy = repo / "scripts" / _SCRIPT.name
    copy.write_text(_SCRIPT.read_text())
    (repo / ".env").write_text(_OPERATOR_SHAPED_ENV)
    src = pathlib.Path(__file__).resolve().parents[1] / "src"
    # sys.path, not PYTHONPATH: this checkout's path contains ':', which
    # PYTHONPATH would split, silently importing another checkout's `tbot`.
    probe = (
        "import importlib.util, json, os, sys\n"
        f"sys.path.insert(0, {str(src)!r})\n"
        "before = dict(os.environ)\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(copy)!r})\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(m)\n"
        "changed = sorted(k for k in set(os.environ) | set(before)\n"
        "                 if os.environ.get(k) != before.get(k))\n"
        "print(json.dumps(changed))\n")
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c", probe], env=env,
                         cwd=str(tmp_path), capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    changed = json.loads(out.stdout.strip().splitlines()[-1])
    assert changed == [], (
        f"importing scripts/{_SCRIPT.name} changed the process environment: "
        f"{changed} -- a module that loads .env at import arms whatever "
        "imports it, including a test collector")


def test_the_measurement_script_read_the_endpoint_with_a_different_parser_than_the_bot(
    mwc, monkeypatch, tmp_path,
):
    """The script must read ``.env`` exactly as the bot does.

    python-dotenv strips an inline comment, so it reads the design's line 43
    (``WEBULL_DATA_ENDPOINT=api.webull.com      # only if y``) as the bare
    production host. The bot's own loader (``storage.postgres.load_dotenv``)
    deliberately does not, and ``endpoint_problem`` then keeps the reader off
    (design D5). Two parsers meant the measurement script would dial
    ``api.webull.com`` on a host where the bot itself refuses to (WB-2
    verifier round 4, N6). Dummy values only; the file is a temp file."""
    env_file = tmp_path / ".env"
    env_file.write_text(_OPERATOR_SHAPED_ENV)
    for name in _WEBULL_DATA_NAMES:
        monkeypatch.delenv(name, raising=False)

    mwc._load_env(env_file)

    assert os.environ["WEBULL_DATA_ENDPOINT"] == "api.webull.com      # only if y", (
        "the script read the endpoint line differently from the bot's own "
        f"loader: {os.environ['WEBULL_DATA_ENDPOINT']!r}")
    reader, reason = mwc._build_reader()
    assert reader is None, (
        "the script armed a reader for an endpoint the bot refuses")
    assert reason


def test_moving_the_env_load_out_of_import_left_main_reading_nothing(
    mwc, monkeypatch,
):
    """The load moved from import into ``main``; it must still happen there,
    or the script can never arm on the host it is meant to measure."""
    seen: list[pathlib.Path] = []
    monkeypatch.setattr(mwc, "_load_env", lambda path: seen.append(path) or 0)
    monkeypatch.setattr(mwc, "run", lambda *a, **k: {"measured": False})
    monkeypatch.setattr("sys.argv", ["measure_webull_chain.py", "--cycles", "1"])

    mwc.main()

    assert seen == [_SCRIPT.resolve().parents[1] / ".env"], (
        f"main() read {seen!r}, not the repository's own .env")


def test_the_measurement_tests_executed_the_script_at_collection():
    """This module must load the script inside a fixture, never at import.

    A module-level ``exec_module`` runs the whole script while pytest is
    still collecting, before any fixture -- so anything the script does at
    import escapes every guard in ``conftest.py``. That is how B1 reached
    the whole suite, not just this file."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    offenders = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            continue
        for node in ast.walk(stmt):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("exec_module", "run_path",
                                           "import_module")):
                offenders.append(node.lineno)
    assert not offenders, (
        f"line(s) {offenders} execute a script at collection")
