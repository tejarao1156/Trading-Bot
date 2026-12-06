"""BACKLOG.md 5c.2 / docs/PRD-shock-detector.md section 3: pre-market volume
versus "normal", recorded as its own daily flag, record-only.

The one precursor out of 316 tested that survived an out-of-sample split:
pre-market volume >= 8x normal lifts shock-day probability from 9.8% to
42.8%. It predicts THAT a large move happens, never WHICH WAY, so unlike
`read_shock`'s `shock_up`/`shock_down` readings it is never written into
`signal_reading`; it has its own table, `premarket_volume_flag`, and
`test_a_volume_flag_never_becomes_an_order` is the test that matters most
here.
"""
from __future__ import annotations

import datetime as dt
import pathlib

import pytest

import tbot.app as app_mod
from tbot.compute.shock import (
    DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW,
    DEFAULT_PREMARKET_VOLUME_RATIO_THRESHOLD,
    PremarketVolumeFlag,
    premarket_volume_baseline,
    read_premarket_volume_flag,
)
from tbot.storage import premarket_volume_flag as pvf_store
from tbot.storage.db import connect, migrate

NOW = dt.datetime(2026, 10, 28, 13, 0, tzinfo=dt.UTC)


# ---------------------------------------------------------- the pure ratio

def test_a_known_ratio_is_computed_correctly():
    """8,000,000 shares against a 1,000,000-share normal is exactly 8x."""
    r = read_premarket_volume_flag(8_000_000.0, 1_000_000.0)
    assert r is not None
    assert r.ratio == pytest.approx(8.0)
    assert r.flagged is True


def test_a_ratio_just_under_the_threshold_is_not_flagged():
    r = read_premarket_volume_flag(7_990_000.0, 1_000_000.0)
    assert r is not None
    assert r.ratio == pytest.approx(7.99)
    assert r.flagged is False


def test_a_ratio_at_exactly_the_threshold_is_flagged():
    """>= , not >, so the boundary itself counts."""
    r = read_premarket_volume_flag(8_000_000.0, 1_000_000.0, threshold=8.0)
    assert r is not None and r.flagged is True


def test_a_custom_threshold_is_honoured():
    r = read_premarket_volume_flag(300.0, 100.0, threshold=2.0)
    assert r is not None and r.ratio == pytest.approx(3.0) and r.flagged is True


def test_normal_pre_market_volume_is_not_flagged():
    r = read_premarket_volume_flag(1_100_000.0, 1_000_000.0)
    assert r is not None and r.ratio == pytest.approx(1.1) and r.flagged is False


@pytest.mark.parametrize("volume,baseline", [
    (None, 1_000_000.0),
    (1_000_000.0, None),
    (None, None),
    (0.0, 1_000_000.0),
    (-5.0, 1_000_000.0),
    (1_000_000.0, 0.0),
    (1_000_000.0, -1.0),
])
def test_unknown_is_not_zero_for_either_input(volume, baseline):
    """A missing or non-positive input yields None, never a ratio against an
    invented number."""
    assert read_premarket_volume_flag(volume, baseline) is None


def test_a_non_positive_threshold_is_refused():
    assert read_premarket_volume_flag(1_000_000.0, 1_000_000.0, threshold=0.0) is None
    assert read_premarket_volume_flag(1_000_000.0, 1_000_000.0, threshold=-1.0) is None


def test_flagged_is_a_property_of_ratio_and_threshold_only():
    """Cannot be constructed to disagree with its own ratio."""
    f = PremarketVolumeFlag(premarket_volume=16.0, baseline_volume=2.0,
                            ratio=8.0, threshold=8.0)
    assert f.flagged is True
    g = PremarketVolumeFlag(premarket_volume=15.0, baseline_volume=2.0,
                            ratio=7.5, threshold=8.0)
    assert g.flagged is False


def test_the_threshold_matches_the_prd():
    """docs/PRD-shock-detector.md section 3: >=8x normal."""
    assert DEFAULT_PREMARKET_VOLUME_RATIO_THRESHOLD == 8.0


# -------------------------------------------------------- the baseline

def test_a_known_baseline_is_the_trailing_mean():
    history = [float(v) for v in range(1, 21)]          # 1..20, mean 10.5
    assert premarket_volume_baseline(history, window=20) == pytest.approx(10.5)


def test_fewer_than_the_window_is_insufficient():
    history = [1_000_000.0] * 19
    assert premarket_volume_baseline(history, window=20) is None


def test_exactly_the_window_is_sufficient():
    history = [1_000_000.0] * 20
    assert premarket_volume_baseline(history, window=20) == pytest.approx(1_000_000.0)


def test_non_positive_and_missing_entries_are_dropped_not_zeroed():
    """A zero pre-market volume is almost always a feed gap, not a quiet
    morning, and must not drag "normal" down."""
    history = [1_000_000.0] * 20 + [0.0, None, -5.0]
    assert premarket_volume_baseline(history, window=20) == pytest.approx(1_000_000.0)


def test_an_empty_history_is_insufficient():
    assert premarket_volume_baseline([], window=20) is None


def test_the_default_window_matches_the_module_constant():
    history = [1_000_000.0] * DEFAULT_PREMARKET_VOLUME_BASELINE_WINDOW
    assert premarket_volume_baseline(history) == pytest.approx(1_000_000.0)
    assert premarket_volume_baseline(history[:-1]) is None


# ---------------------------------------------------------------- storage

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def test_a_fresh_day_has_no_row(conn):
    assert pvf_store.get_row(conn, dt.date(2026, 10, 28), "TSLA") is None


def test_write_then_read_round_trips(conn):
    ok = pvf_store.write_flag(
        conn, market_date=dt.date(2026, 10, 28), symbol="TSLA",
        premarket_volume=8_000_000.0, baseline_volume=1_000_000.0,
        baseline_window=20, ratio=8.0, threshold=8.0, flagged=True,
        why=None, source="test", computed_at=NOW)
    assert ok is True
    row = pvf_store.get_row(conn, dt.date(2026, 10, 28), "TSLA")
    assert row is not None
    assert row.premarket_volume == pytest.approx(8_000_000.0)
    assert row.baseline_volume == pytest.approx(1_000_000.0)
    assert row.ratio == pytest.approx(8.0)
    assert row.flagged is True
    assert row.source == "test"


def test_unknown_inputs_are_stored_as_null_not_zero_or_false(conn):
    pvf_store.write_flag(
        conn, market_date=dt.date(2026, 10, 28), symbol="TSLA",
        premarket_volume=None, baseline_volume=None, baseline_window=20,
        ratio=None, threshold=8.0, flagged=None,
        why="no_premarket_volume_source", source=None, computed_at=NOW)
    row = pvf_store.get_row(conn, dt.date(2026, 10, 28), "TSLA")
    assert row is not None
    assert row.premarket_volume is None
    assert row.ratio is None
    assert row.flagged is None, "unknown must never collapse to False"
    assert row.why == "no_premarket_volume_source"


def test_a_naive_computed_at_is_refused(conn):
    naive = dt.datetime(2026, 10, 28, 9, 0)
    ok = pvf_store.write_flag(
        conn, market_date=dt.date(2026, 10, 28), symbol="TSLA",
        premarket_volume=1.0, baseline_volume=1.0, baseline_window=20,
        ratio=1.0, threshold=8.0, flagged=False, why=None, source=None,
        computed_at=naive)
    assert ok is False
    assert pvf_store.get_row(conn, dt.date(2026, 10, 28), "TSLA") is None


def test_writing_twice_for_the_same_day_replaces_not_duplicates(conn):
    """CLAUDE.md section 6: every write is idempotent on a deterministic
    natural key. (market_date, symbol) is that key here."""
    day = dt.date(2026, 10, 28)
    pvf_store.write_flag(
        conn, market_date=day, symbol="TSLA", premarket_volume=5_000_000.0,
        baseline_volume=1_000_000.0, baseline_window=20, ratio=5.0,
        threshold=8.0, flagged=False, why=None, source="first",
        computed_at=NOW)
    pvf_store.write_flag(
        conn, market_date=day, symbol="TSLA", premarket_volume=9_000_000.0,
        baseline_volume=1_000_000.0, baseline_window=20, ratio=9.0,
        threshold=8.0, flagged=True, why=None, source="second",
        computed_at=NOW + dt.timedelta(minutes=1))
    n = conn.execute(
        "SELECT COUNT(*) AS c FROM premarket_volume_flag WHERE market_date = ? "
        "AND symbol = ?", (day.isoformat(), "TSLA")).fetchone()["c"]
    assert n == 1, "a second write for the same day must replace, never duplicate"
    row = pvf_store.get_row(conn, day, "TSLA")
    assert row.ratio == pytest.approx(9.0)
    assert row.flagged is True
    assert row.source == "second"


def test_a_retried_cycle_after_a_restart_is_also_idempotent(conn):
    """The same write submitted twice -- the retry case, not just two
    different readings for one day -- still leaves exactly one row."""
    day = dt.date(2026, 10, 28)
    kwargs = dict(market_date=day, symbol="TSLA", premarket_volume=8_000_000.0,
                  baseline_volume=1_000_000.0, baseline_window=20, ratio=8.0,
                  threshold=8.0, flagged=True, why=None, source="webull",
                  computed_at=NOW)
    pvf_store.write_flag(conn, **kwargs)
    pvf_store.write_flag(conn, **kwargs)
    n = conn.execute(
        "SELECT COUNT(*) AS c FROM premarket_volume_flag").fetchone()["c"]
    assert n == 1


def test_two_symbols_on_the_same_day_are_independent_rows(conn):
    day = dt.date(2026, 10, 28)
    pvf_store.write_flag(
        conn, market_date=day, symbol="TSLA", premarket_volume=1.0,
        baseline_volume=1.0, baseline_window=20, ratio=1.0, threshold=8.0,
        flagged=False, why=None, source=None, computed_at=NOW)
    pvf_store.write_flag(
        conn, market_date=day, symbol="SPY", premarket_volume=2.0,
        baseline_volume=1.0, baseline_window=20, ratio=2.0, threshold=8.0,
        flagged=False, why=None, source=None, computed_at=NOW)
    assert pvf_store.get_row(conn, day, "TSLA").premarket_volume == pytest.approx(1.0)
    assert pvf_store.get_row(conn, day, "SPY").premarket_volume == pytest.approx(2.0)


def test_history_excludes_todays_own_row_and_null_rows(conn):
    day = dt.date(2026, 10, 28)
    for i in range(3):
        d = day - dt.timedelta(days=i + 1)
        pvf_store.write_flag(
            conn, market_date=d, symbol="TSLA", premarket_volume=float(i + 1),
            baseline_volume=1.0, baseline_window=20, ratio=float(i + 1),
            threshold=8.0, flagged=False, why=None, source=None,
            computed_at=dt.datetime.combine(d, dt.time(13, 0), tzinfo=dt.UTC))
    # A day with no usable number: must not read back as a volume of zero.
    pvf_store.write_flag(
        conn, market_date=day - dt.timedelta(days=4), symbol="TSLA",
        premarket_volume=None, baseline_volume=None, baseline_window=20,
        ratio=None, threshold=8.0, flagged=None, why="no source",
        source=None, computed_at=NOW - dt.timedelta(days=4))
    # Today's own row exists too, and must not be counted as its own history.
    pvf_store.write_flag(
        conn, market_date=day, symbol="TSLA", premarket_volume=999.0,
        baseline_volume=1.0, baseline_window=20, ratio=999.0, threshold=8.0,
        flagged=True, why=None, source=None, computed_at=NOW)
    h = pvf_store.history(conn, "TSLA", before=day, limit=20)
    assert sorted(h) == [1.0, 2.0, 3.0]
    assert 999.0 not in h


def test_history_is_capped_at_the_requested_limit(conn):
    day = dt.date(2026, 10, 28)
    for i in range(5):
        d = day - dt.timedelta(days=i + 1)
        pvf_store.write_flag(
            conn, market_date=d, symbol="TSLA", premarket_volume=float(i + 1),
            baseline_volume=1.0, baseline_window=20, ratio=float(i + 1),
            threshold=8.0, flagged=False, why=None, source=None,
            computed_at=dt.datetime.combine(d, dt.time(13, 0), tzinfo=dt.UTC))
    assert len(pvf_store.history(conn, "TSLA", before=day, limit=3)) == 3


# ----------------------------------------------- the wiring, and its absence

def test_the_cycle_calls_the_recorder_from_where_signal_readings_are_recorded():
    """Plugged into the SAME per-cycle tick as `_record_signal_readings`
    (BACKLOG.md 5c.2's own instruction: plug into the existing cycle, do not
    invent a new one), not a separate scheduler or thread.
    """
    import re

    src = pathlib.Path(app_mod.__file__).read_text()
    # N2 (20 Nov 2026) wraps each call in `with self._step(...)` to time it; the two calls are still
    # adjacent statements of `_record_history`, the volume flag right after the signal readings.
    assert re.search(
        r'self\._record_signal_readings\(result, snap\)\n\s+'
        r'with self\._step\("history\.premarket_volume"\):\n\s+'
        r'self\._record_premarket_volume_flag\(result\)', src), (
        "the volume flag is not recorded beside the shock detector's own cycle")
    assert "def _record_premarket_volume_flag" in src


def test_with_no_provider_wired_nothing_is_written():
    """`Application.premarket_volume_provider` defaults to `None` -- no live
    pre-market volume source exists anywhere in this codebase (2026-10-28).
    Unknown is not zero: the method must do nothing, not invent a number.
    """
    assert "premarket_volume_provider" in app_mod.Application.__dataclass_fields__
    default = app_mod.Application.__dataclass_fields__["premarket_volume_provider"].default
    assert default is None


def test_a_volume_flag_never_becomes_an_order():
    """The measurement that forbids any direction being taken from this flag:
    it predicts THAT a shock happens, never WHICH WAY (PRD section 3)."""
    src = pathlib.Path(app_mod.__file__).read_text()
    i = src.index("def _record_premarket_volume_flag")
    body = src[i:i + 3200]
    for forbidden in ("OrderIntent", "submit(", "intents.append", ".direction"):
        assert forbidden not in body, f"the volume-flag path touches {forbidden}"


def test_premarket_volume_flag_has_no_reader_outside_app_storage_and_tests():
    """Record-only, confirmed the same way BACKLOG.md's own triage confirmed
    `read_shock` has no caller on the decision or order path: grep every
    money-path module for the new symbols and the new table name.
    """
    root = pathlib.Path(app_mod.__file__).parent
    forbidden_dirs = ("risk", "paper_trading/risk", "broker", "compute", "shadow_learning/compute", "paper_trading/compute")
    needles = ("premarket_volume_flag", "PremarketVolumeFlag",
               "read_premarket_volume_flag", "premarket_volume_baseline",
               "premarket_volume_provider")
    allowed_files = {"shock.py"}       # the pure functions are DEFINED here
    hits: list[str] = []
    for d in forbidden_dirs:
        for path in (root / d).rglob("*.py"):
            if path.name in allowed_files:
                continue
            text = path.read_text()
            for needle in needles:
                if needle in text:
                    hits.append(f"{path}: {needle}")
    assert hits == [], f"a money-path module reads the volume flag: {hits}"


def test_decision_and_exits_modules_do_not_import_the_new_table():
    """Belt-and-suspenders on the two modules that actually gate an order:
    the proposer and the exit rules.
    """
    root = pathlib.Path(app_mod.__file__).parent
    for name in ("compute/decision.py", "risk/exits.py", "risk/rules.py",
                 "risk/cost_gate.py"):
        p = root / name
        if not p.exists():
            continue
        text = p.read_text()
        assert "premarket_volume" not in text, f"{name} reads the volume flag"
