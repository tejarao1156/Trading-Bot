"""scripts/replay_exit_edge.py exited 0 for a run that measured nothing.

The script's last line was ``return 3 if fixture else 0``. The fixture harness
was guarded, but a run on **real** contract identity whose report refused to
publish -- below the sample floor of thirty, on an unpublishable price tier, or
with no report at all -- fell through to ``0``. Its sister script,
``replay_recorded_book_exits.py``, returns ``4`` in exactly that case and cites
this script as its precedent for the reasoning. A cron job, a CI step and a
shell ``&&`` read an exit code and none of them reads a ``NO FINDING`` banner,
so every insufficient run looked like a successful measurement to them.

Requirement zero is tested in the other direction too: a report that *is*
published still exits ``0``, so the guard cannot turn a real measurement into a
failure.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

import tbot.research.intraday_exit_replay as replay_mod
from tbot.research.intraday_exit_replay import MarginReport, ReplaySummary
from tbot.research.opra_cache import CBBO_HEADER, OHLCV_HEADER, PRICE_NULL, TS_NULL
from tbot.research.opra_symbols import SYMBOL_MAP_FILENAME

SCRIPT = Path(replay_mod.__file__).parents[3] / "scripts" / "replay_exit_edge.py"
OPEN_NS = 1789133460000000000                     # 2026-09-11 13:31 UTC
MIN_NS = 60_000_000_000
SYMBOL = "TSLA260918C00370000"                    # a week out; no DTE guard fires


def _script():
    spec = importlib.util.spec_from_file_location("replay_exit_edge_under_test",
                                                  SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _px(dollars: float) -> str:
    return str(round(dollars * 1e9))


def _row(minute: int, iid: int, bid: float, ask: float) -> str:
    return (f"{OPEN_NS + minute * MIN_NS},{TS_NULL},193,30,{iid},N,"
            f"{PRICE_NULL},0,192,{_px(bid)},{_px(ask)},50,50,24,24")


def _cache(tmp_path: Path, *, with_map: bool = True) -> Path:
    """One recorded session, its underlying bars and a vendor symbol map.

    Minute 1's ask is flat against minute 0's, not higher. A buy limit is
    gated at its decision-time ask (Fix W6-12) and refuses to fill above it,
    re-deciding fresh each minute it cannot; an ask that keeps climbing would
    push the fill later and later and could exhaust the recording before the
    position ever opens, which would report `unclosed` instead of exercising
    the scenario this test is actually about -- a closed, below-floor,
    real-identity round trip.
    """
    rows = [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.99, 1.00),
            _row(2, 1, 1.60, 1.64), _row(3, 1, 1.55, 1.59)]
    (tmp_path / "s.bin").write_text(CBBO_HEADER + "\n" + "\n".join(rows) + "\n")
    at = dt.datetime(2026, 9, 11, 13, 30, tzinfo=dt.UTC)
    ns = int(at.timestamp() * 1e9)
    (tmp_path / "u.bin").write_text(
        OHLCV_HEADER + "\n"
        + f"{ns},33,2,16244,{_px(100.0)},{_px(102.0)},{_px(99.0)},"
          f"{_px(101.0)},100\n")
    if with_map:
        (tmp_path / SYMBOL_MAP_FILENAME).write_text(json.dumps({"1": SYMBOL}))
    return tmp_path


def _report(*, published: bool) -> MarginReport:
    return MarginReport(
        n_trades=40 if published else 3, wins=24 if published else 2,
        losses=16 if published else 1, total_pnl=120.0, total_friction=30.0,
        total_fees=5.0, sessions=(dt.date(2026, 9, 11),),
        identity_provenance="vendor_map", price_provenance="recorded",
        published=published,
        reason=("40 round trips over 1 recorded sessions" if published
                else "3 round trips is below the sample floor of 30"),
        win_rate=0.6 if published else None,
        win_rate_wilson_low=0.45 if published else None,
        win_rate_wilson_high=0.73 if published else None,
        avg_win=20.0 if published else None,
        avg_loss=-15.0 if published else None,
        breakeven=0.43 if published else None,
        margin=17.0 if published else None,
        margin_standard_error=7.7 if published else None)


def test_a_vendor_identity_run_below_the_sample_floor_never_exits_zero(
        tmp_path, capsys):
    """The real pipeline, real identity tier, one round trip: that is no finding.

    Before the fix this returned 0 -- the same code a published margin returns.
    """
    code = _script().main(["--cache", str(_cache(tmp_path))])
    out = capsys.readouterr().out
    assert "NO FINDING" in out, "the fixture did not reach the report at all"
    assert "identity=vendor_map" in out, "this must be the real-identity path"
    assert code == 4, (
        f"an insufficient real-identity run exited {code}; anything reading the "
        f"exit code takes it as a successful measurement")


def test_a_run_whose_report_is_missing_never_exits_zero(tmp_path, monkeypatch,
                                                         capsys):
    """No report is not a report that passed. Unknown is not success."""
    mod = _script()
    monkeypatch.setattr(mod, "replay_cached_sessions",
                        lambda *a, **k: ReplaySummary())
    code = mod.main(["--cache", str(_cache(tmp_path))])
    capsys.readouterr()
    assert code == 4


def test_an_unpublished_report_never_exits_zero_whatever_the_reason(
        tmp_path, monkeypatch, capsys):
    """The gate is ``published``, not a count: a price-tier refusal counts too."""
    mod = _script()
    refused = MarginReport(
        n_trades=45, wins=25, losses=20, total_pnl=10.0, total_friction=1.0,
        total_fees=1.0, sessions=(), identity_provenance="vendor_map",
        price_provenance="unranked", published=False,
        reason="price tier is 'unranked'")
    monkeypatch.setattr(mod, "replay_cached_sessions",
                        lambda *a, **k: ReplaySummary(report=refused))
    code = mod.main(["--cache", str(_cache(tmp_path))])
    capsys.readouterr()
    assert code == 4


def test_a_published_measurement_still_exits_zero(tmp_path, monkeypatch, capsys):
    """Requirement zero: the guard must not fail a run that did measure something."""
    mod = _script()
    monkeypatch.setattr(mod, "replay_cached_sessions",
                        lambda *a, **k: ReplaySummary(report=_report(published=True)))
    code = mod.main(["--cache", str(_cache(tmp_path))])
    out = capsys.readouterr().out
    assert "win rate 60.0%" in out
    assert code == 0


@pytest.mark.parametrize("published", [True, False])
def test_the_fixture_harness_still_exits_three_whatever_its_report_says(
        tmp_path, monkeypatch, capsys, published):
    """The harness code is 3, and the new insufficient code must not replace it."""
    mod = _script()
    monkeypatch.setattr(mod, "replay_cached_sessions",
                        lambda *a, **k: ReplaySummary(
                            report=_report(published=published)))
    code = mod.main(["--cache", str(_cache(tmp_path, with_map=False)),
                     "--prove-pipeline-with-fixture-identity"])
    capsys.readouterr()
    assert code == 3
