"""The Cboe underlying probe, tested the way it has to run: for an hour, unattended.

``scripts/probe_cboe_underlying.py`` settles whether Cboe's ``current_price`` is
real-time or fifteen minutes late, and it can only be run inside a regular
session. A run that dies, or that reaches a verdict on the wrong rows, costs a
whole trading day before the question can be asked again.

**Nothing in this file reaches a network.** ``urlopen`` is replaced by a fake
that serves a canned body, and the live quote client is a stub.

Every test is named after a mistake the probe made:

* one well-formed JSON 200 that was not a chain (a throttle body,
  ``{"data": null}``, a list) raised out of ``_fetch_cboe``, which ``collect``
  calls unguarded, and killed the hour-long loop before ``report`` ran;
* ``report`` paired Cboe's price with a live print that was stale, from an
  extended session, or taken after the close, so the lag fit was biased by
  prints that were never the regular tape;
* ``collect`` kept polling past 16:00 ET, and ``--interval 0`` polled
  ``cdn.cboe.com`` in a tight loop.
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import importlib.util
import pathlib
import sys

import pytest

from tbot.market_calendar import ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "probe_cboe_underlying.py"
FIXTURE = ROOT / "tests" / "fixtures" / "tsla_chain_20260903.json.gz"


def _load():
    spec = importlib.util.spec_from_file_location("probe_cboe_underlying", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


probe = _load()


class _Body:
    def __init__(self, raw: bytes):
        self._raw = raw

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _serve(monkeypatch, raw: bytes) -> None:
    monkeypatch.setattr(probe.urllib.request, "urlopen",
                        lambda req, timeout=None: _Body(raw))


# ------------------------------------------------ a 200 that is not a chain
@pytest.mark.parametrize("raw", [
    b'{"error": "throttled"}',
    b'{"data": null}',
    b'[]',
    b'{"data": {"close": 1}}',
], ids=["throttle-body", "data-null", "a-list", "data-without-a-chain"])
def test_a_cboe_200_that_is_not_a_chain_killed_the_probe_instead_of_skipping_the_poll(
        monkeypatch, raw):
    """Measured on the unfixed script: KeyError 'data', KeyError 'timestamp',
    TypeError. Each one raised out of ``_fetch_cboe`` and ended the run."""
    _serve(monkeypatch, raw)
    now = dt.datetime(2026, 9, 23, 14, 0, tzinfo=dt.UTC)
    assert probe._fetch_cboe(now) is None


def test_the_guard_still_reads_a_real_chain(monkeypatch):
    """Requirement zero, the other direction: the guard must not turn a good
    payload into a skipped poll. The captured 2026-09-03 file must still yield
    its current_price and a parity spot."""
    _serve(monkeypatch, gzip.decompress(FIXTURE.read_bytes()))
    now = dt.datetime(2026, 9, 3, 13, 48, 30, tzinfo=dt.UTC)
    row = probe._fetch_cboe(now)
    assert row is not None
    assert float(row["cboe_current_price"]) == pytest.approx(372.805, abs=1e-3)
    assert row["cboe_parity_spot"] != ""
    assert row["cboe_quotable"] > 0


def test_one_malformed_poll_no_longer_ends_the_collection_loop(monkeypatch, tmp_path):
    """The consequence, end to end: a throttle body on the first poll, then a
    real chain. The run must survive the first and record the second."""
    good = gzip.decompress(FIXTURE.read_bytes())
    bodies = iter([b'{"error": "throttled"}', good])
    monkeypatch.setattr(probe.urllib.request, "urlopen",
                        lambda req, timeout=None: _Body(next(bodies)))
    clock = _FakeTime(polls_before_deadline=2)
    monkeypatch.setattr(probe, "time", clock)
    monkeypatch.setattr(probe, "StockAnalysisQuoteClient", _NoLive)
    out = probe.collect(60.0, 60.0, tmp_path / "p.csv")
    assert len(_read(out)) == 1


# ------------------------------------ the lag fit only reads the regular tape
def _row(i: int, *, stale="0", session="open", minute0=14 * 60) -> dict:
    """One observation. Default: 10:00 ET + i minutes on a Wednesday session."""
    t = (dt.datetime(2026, 9, 23, 0, 0, tzinfo=dt.UTC)
         + dt.timedelta(minutes=minute0 + i))
    price = 370.0 + i * 0.10
    return {"wall_utc": t.isoformat(),
            "cboe_file_ts": t.isoformat(),
            "cboe_last_trade_time_et": (t - dt.timedelta(seconds=900))
            .astimezone(ET).isoformat(),
            "cboe_current_price": f"{price:.4f}", "cboe_close": "",
            "cboe_parity_spot": f"{price:.4f}", "cboe_quotable": 900,
            "live_last": f"{price:.4f}", "live_session": session,
            "live_stale": stale}


def _write(path: pathlib.Path, rows: list[dict]) -> pathlib.Path:
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=probe.FIELDS)
        w.writeheader()
        w.writerows(rows)
    return path


def _read(path: pathlib.Path) -> list[dict]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def _paired_count(out: str) -> int:
    line = next(ln for ln in out.splitlines() if " with both a Cboe price" in ln)
    return int(line.split(" rows, ")[1].split()[0])


def test_a_stale_or_after_hours_live_print_was_paired_against_cboe_in_the_lag_fit(
        tmp_path, capsys):
    """29 regular-session fresh rows are one short of the floor. The unfixed
    report padded them with a stale print, extended-session prints, a closed
    and an unknown market state, and two prints taken after the 16:00 close,
    reached 36 and delivered a verdict built on prints that were never the
    regular tape."""
    rows = [_row(i) for i in range(29)]
    rows.append(_row(29, stale="1"))
    rows.append(_row(30, session="After-hours"))
    rows.append(_row(31, session="Pre-market"))
    rows.append(_row(32, session="closed"))
    rows.append(_row(33, session="unknown"))
    # 16:00 ET is 20:00 UTC; the vendor still said "open" for these two.
    rows.append(_row(0, minute0=20 * 60))
    rows.append(_row(1, minute0=20 * 60))
    probe.report(_write(tmp_path / "p.csv", rows))
    out = capsys.readouterr().out
    assert _paired_count(out) == 29
    assert "7 more excluded" in out
    assert "INSUFFICIENT" in out
    assert "VERDICT" not in out


@pytest.mark.parametrize("label", ["open", "Market open", "Open"])
def test_the_regular_session_filter_does_not_refuse_the_real_tape(
        tmp_path, capsys, label):
    """The other direction. The regular session's label could not be read from
    the live endpoint when this was written (after the close), so the filter
    must not depend on its spelling: thirty fresh rows inside the session are
    all paired and scored whichever regular label the vendor uses."""
    probe.report(_write(tmp_path / "p.csv",
                        [_row(i, session=label) for i in range(30)]))
    out = capsys.readouterr().out
    assert _paired_count(out) == 30
    assert "excluded" not in out
    assert "VERDICT" in out


# --------------------------------------------- the collection loop's bounds
class _FakeTime:
    """A monotonic clock that advances only when the probe sleeps."""

    def __init__(self, polls_before_deadline: int = 10**6):
        self.t = 0.0
        self.sleeps: list[float] = []
        self._left = polls_before_deadline

    def monotonic(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self._left -= 1
        # jump past any deadline once the allotted polls are spent
        self.t += s if self._left > 0 else 10**9


class _NoLive:
    def fetch(self, symbol, now=None):
        return None

    def close(self):
        pass


def test_a_run_past_the_close_kept_polling_after_the_session_ended(
        monkeypatch, tmp_path):
    """``--minutes 60`` started at 15:30 used to poll until 16:30, pairing a
    frozen book with after-hours prints. The session's close bounds the run."""
    calls = []
    monkeypatch.setattr(probe, "_fetch_cboe", lambda now: calls.append(now))
    clock = _FakeTime(polls_before_deadline=5)
    monkeypatch.setattr(probe, "time", clock)
    monkeypatch.setattr(probe, "StockAnalysisQuoteClient", _NoLive)
    closed = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    probe.collect(60.0, 60.0, tmp_path / "p.csv", session_close=closed)
    assert calls == []


def test_the_session_bound_does_not_cut_a_run_inside_the_session(
        monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(probe, "_fetch_cboe", lambda now: calls.append(now))
    clock = _FakeTime(polls_before_deadline=5)
    monkeypatch.setattr(probe, "time", clock)
    monkeypatch.setattr(probe, "StockAnalysisQuoteClient", _NoLive)
    later = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    probe.collect(60.0, 60.0, tmp_path / "p.csv", session_close=later)
    assert len(calls) == 5


def test_a_zero_interval_polled_cboe_in_a_tight_loop(monkeypatch, tmp_path):
    monkeypatch.setattr(probe, "_fetch_cboe", lambda now: None)
    clock = _FakeTime(polls_before_deadline=3)
    monkeypatch.setattr(probe, "time", clock)
    monkeypatch.setattr(probe, "StockAnalysisQuoteClient", _NoLive)
    probe.collect(60.0, 0.0, tmp_path / "p.csv")
    assert clock.sleeps and min(clock.sleeps) >= probe.MIN_INTERVAL_S


def test_the_interval_floor_leaves_the_default_cycle_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(probe, "_fetch_cboe", lambda now: None)
    clock = _FakeTime(polls_before_deadline=3)
    monkeypatch.setattr(probe, "time", clock)
    monkeypatch.setattr(probe, "StockAnalysisQuoteClient", _NoLive)
    probe.collect(60.0, 60.0, tmp_path / "p.csv")
    assert set(clock.sleeps) == {60.0}

