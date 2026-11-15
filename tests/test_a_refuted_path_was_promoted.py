"""The promotion gate's veto: a path the fixed reading study refuted is not promoted.

DESIGN-learning-speedup-2026-09-27.md section 4.3, the "Promotion gate" row and
build group L7: the reading prior may be **veto-only** at the promotion gate.
It can only make promotion harder. It never admits, is never counted toward the
30 trades / 30 windows / 15 days, and never lowers ``n_trials``.

Each test below is named after the mistake it guards. The module under test,
:mod:`tbot.learning.promotion`, is unwired (RM-H wires promotion), so these
build the gate's pieces by hand exactly as the wiring will.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tbot.learning import promotion as p
from tbot.research.readiness import Readiness
from tbot.storage.db import connect, migrate

HORIZON = 120.0
TODAY = dt.date(2026, 10, 12)
LOOK = dt.date(2026, 10, 5)
DESK_PARENT = sorted(t for t in p.DESK_TAGS if not t.endswith("_inverted"))[0]
OTHER_PARENT = sorted(t for t in p.DESK_TAGS if not t.endswith("_inverted"))[1]


# ------------------------------------------------------------------ helpers

def _conn(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path / "prior.sqlite3")
    migrate(conn)
    return conn


def _row(conn: sqlite3.Connection, tag: str, status: str, *,
         look_date: dt.date = LOOK, horizon: float = HORIZON,
         armed: int = 1, verdict: str | None = None,
         raw_look_date: str | None = None) -> None:
    conn.execute(
        "INSERT INTO reading_prior_verdict (look_date, tag, horizon_min,"
        " study_start, look_no, max_looks, k_claims, k_total, z, n, sessions,"
        " wins, lower, upper, base, verdict, loso_holds, status, armed,"
        " as_of, recorded_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (raw_look_date or look_date.isoformat(), tag, horizon,
         "2026-09-01", 1, 12, 5, 60, 3.0, 40, 12, 10, 0.1, 0.3, 0.5,
         verdict or status, 1, status, armed,
         "2026-10-05T13:30:00+00:00", "2026-10-05T13:30:00+00:00"))


def _ready(n_trials: int = 17) -> Readiness:
    return Readiness(
        ready=True, trades=40, trading_days=20, win_rate=0.7, wilson_low=0.6,
        breakeven=0.5, net_after_costs=500.0, net_after_haircut=400.0,
        max_drawdown=50.0, n_trials=n_trials, failures=[])


def _book(*paths: str) -> p.PromotionBook:
    fps = {path: f"fp-{path}" for path in paths}
    return p.PromotionBook.from_verdicts(
        {path: _ready() for path in paths},
        running_fingerprint_of=fps, frozen_fingerprint_of=fps)


def _vetoes(conn: sqlite3.Connection | None, *, horizon: float = HORIZON,
            as_of: dt.date = TODAY) -> dict[str, str]:
    return p.prior_vetoes(conn, horizon_min=horizon, as_of=as_of)


# ------------------------------------------------- the veto itself

def test_a_refuted_path_was_promoted(tmp_path):
    """A path with a ready verdict whose own hold-horizon readings the study
    refuted reached the real desk's book anyway."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "refuted")
    book = _book(DESK_PARENT, p.OPENING_DRIVE)
    assert book.admits(DESK_PARENT)                       # premise: it was ready

    vetoed = book.with_prior_veto(_vetoes(conn))

    assert not vetoed.admits(DESK_PARENT)
    reason = vetoed.reason(DESK_PARENT)
    assert reason is not None
    assert "reading prior" in reason and "refuted" in reason
    assert vetoed.admits(p.OPENING_DRIVE)                 # nothing else moved


def test_a_disarmed_prior_let_a_refuted_path_be_promoted(tmp_path):
    """`armed` gates the proposer's hold, not promotion: a refutation recorded
    while the switch was off (or a row written disarmed) still vetoes."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "refuted", armed=0)
    assert DESK_PARENT in _vetoes(conn)


def test_a_single_look_decided_a_promotion_veto_before_hysteresis(tmp_path):
    """Only the acted-on STATUS informs a caller. A look's raw verdict has not
    yet survived two consecutive looks plus leave-one-session-out."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "unsettled", verdict="refuted")
    _row(conn, OTHER_PARENT, "refuted", verdict="supported")
    vetoes = _vetoes(conn)
    assert DESK_PARENT not in vetoes
    assert OTHER_PARENT in vetoes


@pytest.mark.parametrize("status", ["insufficient", "unsettled", "supported"])
def test_a_non_refuting_status_vetoed_a_promotion(tmp_path, status):
    """`insufficient` is no finding, `unsettled` is no finding, and
    `supported` never admits -- none of them may veto either."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, status)
    assert DESK_PARENT not in _vetoes(conn)


def test_a_path_with_no_prior_verdict_was_treated_as_refuted(tmp_path):
    """No row for a tag is the study before its first look: no finding. It
    neither vetoes nor admits."""
    conn = _conn(tmp_path)
    assert _vetoes(conn) == {}


def test_the_prior_promoted_a_path_with_no_recorded_trades(tmp_path):
    """Veto-only. A `supported` prior on every desk tag, with not one recorded
    round trip behind any path, promotes nothing -- at the evaluator, at the
    book, and after the veto is applied."""
    conn = _conn(tmp_path)
    for tag in p.DESK_TAGS:
        if not tag.endswith("_inverted"):
            _row(conn, tag, "supported")
    _row(conn, OTHER_PARENT, "refuted",                   # a mix, on purpose
         look_date=LOOK + dt.timedelta(days=1))

    verdicts = p.evaluate([], starting_capital=1000.0)
    assert not any(v.ready for v in verdicts.values())

    fps = {path: "fp" for path in p.ALL_PATHS}
    book = p.PromotionBook.from_verdicts(
        verdicts, running_fingerprint_of=fps, frozen_fingerprint_of=fps)
    after = book.with_prior_veto(_vetoes(conn))
    assert after.promoted == frozenset()
    assert not any(after.admits(path) for path in p.ALL_PATHS)


def test_the_veto_added_a_path_the_book_did_not_hold():
    """`with_prior_veto` only ever removes: never a path outside the input
    book, however the veto mapping is spelled."""
    book = _book(p.OPENING_DRIVE)
    junk = {"not_a_real_path": "x", DESK_PARENT: "y", "": "z"}
    after = book.with_prior_veto(junk)
    assert after.promoted <= book.promoted
    assert after.promoted == frozenset({p.OPENING_DRIVE})
    assert not after.admits("not_a_real_path")
    assert not after.admits(None)
    empty = _book().with_prior_veto({})
    assert empty.promoted == frozenset()


def test_the_veto_reached_the_paper_desks_open_book(tmp_path):
    """The open book (paper) has no promotions to veto and must not change:
    every path still admitted, no reason invented."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "refuted")
    book = p.PromotionBook.open()
    after = book.with_prior_veto(_vetoes(conn))
    assert after.promoted == p.ALL_PATHS
    assert after.admits(DESK_PARENT)
    assert after.reason(DESK_PARENT) is None


def test_the_veto_reached_a_path_the_prior_never_grades(tmp_path):
    """Only signal-desk tags carry a hold-horizon claim. The drive, the news /
    chart / structure readings and both composites are untouched however many
    rows the table holds."""
    conn = _conn(tmp_path)
    for tag in p.DESK_TAGS:
        if not tag.endswith("_inverted"):
            _row(conn, tag, "refuted")
    # Rows the study never writes, for paths it does not grade: ignored.
    for stray in (p.OPENING_DRIVE, "news", "news+chart"):
        _row(conn, stray, "refuted")
    vetoes = _vetoes(conn)
    assert set(vetoes) <= p.DESK_TAGS
    ungraded = p.ALL_PATHS - p.DESK_TAGS
    assert ungraded                                           # premise
    book = _book(*ungraded).with_prior_veto(vetoes)
    assert book.promoted == ungraded


def test_a_mirror_was_vetoed_as_a_separate_claim_from_its_parent(tmp_path):
    """A mirror is the parent's claim, reflected -- never its own row. A
    refuted parent leaves its mirror unvetoed (it reflects to supported, which
    never admits); a supported parent vetoes its mirror."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "refuted")
    _row(conn, OTHER_PARENT, "supported")
    vetoes = _vetoes(conn)
    assert DESK_PARENT in vetoes
    assert f"{DESK_PARENT}_inverted" not in vetoes
    assert f"{OTHER_PARENT}_inverted" in vetoes
    assert OTHER_PARENT not in vetoes
    stored = {r["tag"] for r in conn.execute(
        "SELECT tag FROM reading_prior_verdict")}
    assert not any(t.endswith("_inverted") for t in stored)   # never stored


# ------------------------------------------- time, horizon, point in time

def test_the_veto_read_a_different_hold_than_the_one_promoted(tmp_path):
    """A refutation at 60 minutes says nothing about the 120-minute hold."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "refuted", horizon=60.0)
    assert DESK_PARENT not in _vetoes(conn, horizon=HORIZON)
    assert DESK_PARENT in _vetoes(conn, horizon=60.0)


def test_a_refutation_from_a_later_look_vetoed_an_earlier_promotion(tmp_path):
    """Point in time: a look dated after the evaluation's own market date had
    not been made yet, so it cannot veto a promotion decided before it."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "refuted", look_date=dt.date(2026, 10, 19))
    assert DESK_PARENT not in _vetoes(conn, as_of=dt.date(2026, 10, 12))
    assert DESK_PARENT in _vetoes(conn, as_of=dt.date(2026, 10, 19))


def test_a_later_look_did_not_supersede_an_earlier_refutation(tmp_path):
    """The latest look decides, in both directions: a refutation later
    rescinded by a `supported` look no longer vetoes."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "refuted", look_date=dt.date(2026, 10, 5))
    _row(conn, DESK_PARENT, "unsettled", look_date=dt.date(2026, 10, 10))
    assert DESK_PARENT not in _vetoes(conn)


# ------------------------------------------- unknown is not the favourable value

def test_an_unreadable_prior_verdict_promoted_the_path(tmp_path):
    """A store that cannot be read is not a store that found nothing. Every
    desk tag is vetoed as unreadable -- and the cycle does not raise."""
    for conn in (None, _closed(tmp_path), _without_table(tmp_path)):
        vetoes = _vetoes(conn)
        assert set(vetoes) == set(p.DESK_TAGS)
        assert all("unreadable" in reason for reason in vetoes.values())
        if conn is None:                    # the explicit branch, not a caught error
            assert all("no store or no date" in r for r in vetoes.values())
    # A row that exists but cannot be read vetoes its own tag; a tag with no
    # row at all is still "no finding".
    only_row = _vetoes(_plain_row_factory(tmp_path))
    assert set(only_row) == {DESK_PARENT, f"{DESK_PARENT}_inverted"}
    assert all("unreadable" in reason for reason in only_row.values())
    book = _book(DESK_PARENT, p.OPENING_DRIVE).with_prior_veto(_vetoes(None))
    assert not book.admits(DESK_PARENT)
    assert book.admits(p.OPENING_DRIVE)                     # ungraded path unmoved


def test_a_malformed_prior_row_promoted_the_path(tmp_path):
    """One tag's row that cannot be parsed vetoes that tag only; the other
    tags still read normally."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "supported", raw_look_date="2026-10-04x")
    _row(conn, OTHER_PARENT, "unsettled")
    vetoes = _vetoes(conn)
    assert "unreadable" in vetoes[DESK_PARENT]
    assert OTHER_PARENT not in vetoes


@pytest.mark.parametrize("status", ["REFUTED", "", "rejected", "hold"])
def test_an_unrecognised_prior_status_promoted_the_path(tmp_path, status):
    """A status this code has never written is unknown, and unknown is not
    the favourable value."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, status)
    vetoes = _vetoes(conn)
    assert DESK_PARENT in vetoes
    assert "unreadable" in vetoes[DESK_PARENT]


def test_a_promotion_veto_defaulted_to_today_when_the_date_was_unknown(tmp_path):
    """An `as_of` that is not a usable date (a naive datetime, None) must not
    fall back to reading "today" -- that is a future leak in a backtest and a
    guess in production. Every desk tag is vetoed as unreadable."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "unsettled")
    for bad in (dt.datetime(2026, 10, 12, 9, 30), None):
        vetoes = p.prior_vetoes(conn, horizon_min=HORIZON, as_of=bad)  # type: ignore[arg-type]
        assert set(vetoes) == set(p.DESK_TAGS)
        assert all("unreadable" in r for r in vetoes.values())
    aware = dt.datetime(2026, 10, 12, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
    assert DESK_PARENT not in p.prior_vetoes(conn, horizon_min=HORIZON, as_of=aware)


def _closed(tmp_path):
    conn = connect(tmp_path / "closed.sqlite3")
    migrate(conn)
    conn.close()
    return conn


def _without_table(tmp_path):
    conn = connect(tmp_path / "bare.sqlite3")      # never migrated
    return conn


def _plain_row_factory(tmp_path):
    """A connection whose rows are tuples: `latest_verdict` cannot read it."""
    conn = _conn(tmp_path)
    _row(conn, DESK_PARENT, "supported")
    conn.row_factory = None
    return conn


# ------------------------------------------- what the veto must not touch

def test_the_promotion_veto_wrote_to_the_prior_it_reads(tmp_path):
    """The real desk reads the paper desk's store read-only. The veto must
    work on a `mode=ro` connection -- and leave the table byte-identical, and
    make no write even on a writable one."""
    path = tmp_path / "prior.sqlite3"
    conn = connect(path)
    migrate(conn)
    _row(conn, DESK_PARENT, "refuted")
    before = [tuple(r) for r in
              conn.execute("SELECT * FROM reading_prior_verdict").fetchall()]
    changes = conn.total_changes
    assert "refuted" in _vetoes(conn)[DESK_PARENT]      # a writable connection
    assert conn.total_changes == changes
    assert [tuple(r) for r in conn.execute(
        "SELECT * FROM reading_prior_verdict").fetchall()] == before
    conn.close()

    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        vetoes = _vetoes(ro)
    finally:
        ro.close()
    # Vetoed because it was REFUTED, not because a write failed on the way.
    assert "unreadable" not in vetoes[DESK_PARENT]
    assert "refuted" in vetoes[DESK_PARENT]


def test_a_prior_veto_lowered_n_trials(tmp_path, monkeypatch):
    """Vetoing paths must not shrink the search that is running: ``n_trials``
    stays at the width of ALL_PATHS (16, since strategy_space's removal on 12 Nov 2026 --
    see docs/LAYER-CLEANUP-PLAN-2026-11-12.md). The natural way to apply a veto
    BEFORE evaluating is to judge only the unvetoed paths
    (``paths=ALL_PATHS - vetoes``); that must not narrow the multiple-testing
    bound -- 16 paths ran, so 16 is what the bound pays for."""
    conn = _conn(tmp_path)
    for tag in p.DESK_TAGS:
        if not tag.endswith("_inverted"):
            _row(conn, tag, "refuted")
    seen: list[int] = []
    real = p.assess_readiness

    def spy(trades, *, n_trials, **kwargs):
        seen.append(n_trials)
        return real(trades, n_trials=n_trials, **kwargs)

    monkeypatch.setattr(p, "assess_readiness", spy)

    vetoes = _vetoes(conn)
    assert vetoes                                            # premise
    unvetoed = p.ALL_PATHS - frozenset(vetoes)
    assert 0 < len(unvetoed) < len(p.ALL_PATHS)              # premise
    full = p.evaluate([], starting_capital=1000.0)
    seen.clear()
    narrowed = p.evaluate([], starting_capital=1000.0, paths=unvetoed)

    assert len(p.ALL_PATHS) == 16
    assert set(narrowed) == unvetoed
    assert seen and set(seen) == {16}
    assert all(narrowed[k].readiness.n_trials == full[k].readiness.n_trials == 16
               for k in narrowed)


def test_the_prior_veto_reached_the_evaluator():
    """The veto is applied to a BOOK, after `evaluate`. `evaluate` takes no
    veto/prior input and never reads the prior, so no reading of the prior can
    be counted as a trade, a window or a day, or change the search width."""
    import ast
    import inspect

    params = set(inspect.signature(p.evaluate).parameters)
    assert not {n for n in params if "veto" in n or "prior" in n}, params
    tree = ast.parse(inspect.getsource(p.evaluate).lstrip())
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not {n for n in names if "veto" in n.lower() or "prior" in n.lower()
                or n in {"_reading_prior", "DESK_TAGS"}}, names


def test_the_promotion_gate_reached_a_trading_client():
    """The veto reads a table. Importing the promotion gate must not pull in
    the app, the dashboard, the Webull broker adapter or any Webull client
    (`tbot.broker.base` is already in the import chain and is only an interface)."""
    src = str(Path(__file__).resolve().parents[1] / "src")
    # sys.path, not PYTHONPATH: this checkout's path can contain a ':'.
    code = (
        f"import sys; sys.path.insert(0, {src!r})\n"
        "import tbot.learning.promotion as promo\n"
        "assert promo.__file__.startswith(sys.path[0]), promo.__file__\n"
        "bad = [m for m in sys.modules if m == 'tbot.app'"
        " or m == 'tbot.broker.webull' or m.startswith('webull')"
        " or m.startswith('tbot.web')]\n"
        "print(bad)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, check=True)
    assert out.stdout.strip() == "[]"
