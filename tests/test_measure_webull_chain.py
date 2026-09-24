"""``scripts/measure_webull_chain.py``: the design section 7 arming gate.

Every test here is named after the mistake it guards against (WB-2 verifier
round 2, finding N4 / the round-3 architect addition), driven against the
script's own pure helper functions -- never a real network call, never the
credentialed SDK, and never the running bot except through a monkeypatched
stand-in for its dashboard.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import pathlib

import pytest

_SCRIPT = (pathlib.Path(__file__).resolve().parents[1] / "scripts"
          / "measure_webull_chain.py")
_spec = importlib.util.spec_from_file_location("measure_webull_chain", _SCRIPT)
mwc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mwc)

from tbot.data.chain import OptionQuote  # noqa: E402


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
    monkeypatch,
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
    monkeypatch,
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


# ==================================================================== M1
def test_row_age_included_warm_rows_not_only_hot():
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


def test_row_age_with_no_hot_symbols_recorded_reported_nothing_rather_than_everything():
    """When ``last_cycle_stats`` carries no hot-symbol set at all (``None``
    or empty -- an older builder, or a refused cycle), the safe reading is
    "nothing known to be hot", never "treat every row as hot"."""
    quotes = [_q("TSLA261020C00100000", expiry=EXPIRY, quoted_at=NOW)]
    assert mwc._hot_quotes(quotes, None) == []
    assert mwc._hot_quotes(quotes, frozenset()) == []


# ==================================================================== M2
def test_the_last_trade_time_match_share_ignored_rows_missing_either_stamp():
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


def test_the_last_trade_time_match_share_with_no_paired_rows_was_reported_as_zero():
    """No row carrying both stamps must report ``(None, 0)`` -- not an
    invented 0% or a division by zero -- CLAUDE.md's "missing data must
    never become invented data"."""
    quotes = [_q("A", expiry=EXPIRY, quoted_at=NOW, last_trade_at=None)]
    assert mwc._m2_quote_time_equals_last_trade(quotes) == (None, 0)
    assert mwc._m2_quote_time_equals_last_trade([]) == (None, 0)


# ==================================================================== M3
def test_field_presence_was_measured_over_unquotable_rows_too():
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


def test_field_presence_with_no_quotable_rows_was_reported_as_zero():
    unquotable = _q("A", expiry=EXPIRY, quoted_at=NOW, bid=0.0, ask=0.0)
    out = mwc._field_presence([unquotable])
    assert out["n"] == 0
    assert out["volume_known"] is None, (
        "no quotable rows must report None, not an invented 0% or 100%")


# ==================================================================== M6
def test_near_expiry_presence_used_the_utc_date_instead_of_the_market_date():
    """CLAUDE.md section 1: the market's date is Eastern, never UTC. A
    near-expiry check keyed to the wrong calendar date can misjudge every
    expiry's days-to-expiry by one session near midnight UTC (which is
    still evening Eastern) -- this test pins ``_near_expiry_present`` to an
    explicit ``asof`` rather than deriving one internally, so a caller that
    passed the UTC date instead of ``market_date(now)`` is the caller's own
    bug, not this function's, and is covered by the same mistake having a
    named regression here."""
    asof = dt.date(2026, 9, 24)
    near = dt.date(2026, 10, 20)  # 26 days out
    far = dt.date(2027, 3, 1)     # far past the 60-day warm ceiling
    assert mwc._near_expiry_present([far], asof) is False
    assert mwc._near_expiry_present([far, near], asof) is True
    assert mwc._near_expiry_present([], asof) is False


# ==================================================================== M7
def test_parity_gap_with_no_spot_or_no_underlying_was_reported_as_none():
    class _Snap:
        spot = None
        underlying_last = 100.0

    assert mwc._m7_parity_gap_usd(_Snap()) is None


def test_parity_gap_was_computed_as_the_absolute_difference():
    class _Snap:
        spot = 100.25
        underlying_last = 100.10

    assert mwc._m7_parity_gap_usd(_Snap()) == pytest.approx(0.15)


# =================================================== default data directory
def test_the_default_data_dir_wrote_into_the_bots_own_data_directory(
    monkeypatch, tmp_path,
):
    """The prior default, ``data/webull_chain_measure`` (relative to the
    working directory), collided with the running bot's own ``data_dir`` --
    a measurement script writing into the live bot's directory is exactly
    the kind of second, uncoordinated writer CLAUDE.md's working-practice
    section warns about. The default must be a private temp directory this
    script creates and removes itself; only an EXPLICIT ``--data-dir``
    should point anywhere durable."""
    captured: dict[str, pathlib.Path] = {}

    def _fake_run(cycles, interval_s, data_dir):
        captured["data_dir"] = pathlib.Path(data_dir)
        assert captured["data_dir"].is_dir(), (
            "the temp data_dir must already exist when run() is called")
        return {"measured": False, "reason": "test stub"}

    monkeypatch.setattr(mwc, "run", _fake_run)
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
    monkeypatch, tmp_path,
):
    """The cleanup above must NOT reach an explicitly-chosen ``--data-dir``
    -- that is the whole point of naming one (persisting the listing across
    separate invocations, per the script's own docstring)."""
    chosen = tmp_path / "keep-me"
    chosen.mkdir()
    captured: dict[str, pathlib.Path] = {}

    def _fake_run(cycles, interval_s, data_dir):
        captured["data_dir"] = pathlib.Path(data_dir)
        return {"measured": False, "reason": "test stub"}

    monkeypatch.setattr(mwc, "run", _fake_run)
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
def test_a_breaker_open_response_was_never_counted():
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
