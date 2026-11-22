"""S-C8 (rule review of 20 Nov 2026, gap G12): one MACD/RSI signal was counted as blocked AND as a trade.

``macd_rsi_bar.outcome`` is the LATEST cycle's word, and the last cycle overwrote the first: a signal that was proposed
(a priced candidate, a shadow row) and then, a cycle later, read ``no-contract`` or ``blocked:`` was listed as blocked
by the all-trades view while the shadow box listed the same bar's trade (4 cycles refused, one flickered from $3 to
$6). ``best_outcome`` is the furthest the signal ever got and is never lowered. ``outcome`` stays the latest word.
Readers count by ``best_outcome``; a row written before it existed (NULL) is read by its ``outcome``, which is all it
has: unknown is not "not blocked".

Every test here is named after the mistake and was proven by reinstating the defect and watching it fail."""
from __future__ import annotations

import datetime as dt
import itertools
import random

import pytest

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.shadow_learning.storage import macd_rsi as store
from tbot.shadow_learning.storage.macd_rsi import read_day, record_bar, set_outcome
from tbot.storage.db import connect, migrate
from tbot.web import trades_view
from tests.all_trades_support import BASE, CLOSE, find, occ, predict, read_only
from tests.eod_review_fixture import AFTER_CLOSE, make_ledger, seed
from tests.eod_review_fixture import DAY as REVIEW_DAY
from tests.eod_review_fixture import OPEN as REVIEW_OPEN

DAY = dt.date(2026, 11, 18)
BAR = dt.datetime(2026, 11, 18, 10, 5, tzinfo=ET)
OCC = "TSLA261120C00400000"


@pytest.fixture(autouse=True)
def _a_clock_that_never_repeats(monkeypatch):
    ticks = itertools.count(1)
    monkeypatch.setattr(store, "utcnow_iso", lambda: f"2026-11-18T15:06:00.{next(ticks):06d}+00:00")


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _signal(conn, bar: dt.datetime = BAR) -> None:
    assert record_bar(conn, day=DAY, bar_ts=bar, closes_at=bar + dt.timedelta(minutes=5), status="signal",
                      side="call", reason="rsi 24 <= 30", cycle_at=bar + dt.timedelta(minutes=5, seconds=30))


def _stored(conn, bar: dt.datetime = BAR) -> dict:
    return dict(conn.execute("SELECT * FROM macd_rsi_bar WHERE day=? AND bar_ts=?",
                             (DAY.isoformat(), bar.astimezone(dt.UTC).isoformat())).fetchone())


def _outcomes(conn, *words: str, bar: dt.datetime = BAR) -> None:
    for word in words:
        set_outcome(conn, day=DAY, bar_ts=bar, outcome=word, detail=f"the {word} cycle")


# ------------------------------------------------------------------------------------------ the ladder, once
def test_the_order_of_outcomes_is_written_down_once_and_every_word_the_app_writes_is_on_it():
    """The words ``Application._settle_macd_rsi_outcome`` and the proposer write all have a rank, from the code that
    writes them (never typed here a second time)."""
    import re
    from pathlib import Path

    import tbot.app as app_module

    source = Path(app_module.__file__).read_text(encoding="utf-8")
    written = {"none", "no-contract", "proposed", "filled"}
    written |= set(re.findall(r'outcome = \(?"(ignored:flat market)"', source))
    written |= set(re.findall(r'"(dropped:signal older than one bar)"', source))
    written.add("blocked:this signal was already taken")
    written.add("refused-by-R6,R7")
    for word in sorted(written):
        assert store.outcome_rank(word) is not None, f"{word!r} is written by the app and has no place on the ladder"
    ranks = [store.outcome_rank(w) for w in ("none", "ignored:flat market", "blocked:cap", "no-contract", "refused-by-R7",
                                       "proposed", "filled")]
    assert ranks == sorted(ranks) and len(set(ranks)) == len(ranks), "the ladder is not strictly increasing"
    assert store.outcome_rank("ignored:flat market") == store.outcome_rank("dropped:signal older than one bar")
    assert store.outcome_rank("something-new") is None, "a word nobody ranked must read unknown, not zero"
    assert store.OUTCOME_LADDER[0] == ("none",) and store.OUTCOME_LADDER[-1] == ("filled",)


def test_a_lower_word_replaced_a_higher_best_in_the_pure_function():
    assert store.best_of("proposed", "blocked:cap") == "proposed"
    assert store.best_of("no-contract", "proposed") == "proposed"
    assert store.best_of("refused-by-R6", "proposed") == "proposed", "an allowed proposal is further than a refusal"
    assert store.best_of("proposed", "refused-by-R6") == "proposed"
    assert store.best_of(None, "blocked:cap") == "blocked:cap"
    assert store.best_of("blocked:cap", "no-contract") == "no-contract"
    assert store.best_of("blocked:a", "blocked:b") == "blocked:a", "an equal rank keeps the first"
    assert store.best_of("proposed", "something-new") == "proposed", "an unranked word never lowers a ranked best"
    assert store.best_of(None, "something-new") == "something-new"
    assert store.best_of("something-new", "blocked:cap") == "blocked:cap", "a ranked word replaces an unranked best"


# ------------------------------------------------------------------------------------------ the writer
def test_the_last_cycle_overwrote_the_furthest_outcome(conn):
    """The 20 Nov bar: refused, refused, proposed, then a later cycle's ``no-contract`` / ``blocked:``. The latest
    word is kept as the latest; the furthest is kept beside it."""
    _signal(conn)
    _outcomes(conn, "refused-by-R6", "refused-by-R6", "proposed", "no-contract", "blocked:this signal was already taken")
    row = _stored(conn)
    assert row["outcome"] == "blocked:this signal was already taken", "outcome stays the latest word"
    assert row["best_outcome"] == "proposed", row
    assert row["best_outcome_at"] is not None


def test_best_outcome_never_fell_for_any_order_of_the_words(conn):
    words = ["blocked:cap", "no-contract", "refused-by-R7", "proposed", "ignored:flat market"]
    rng = random.Random(20261121)
    for n in range(40):
        bar = BAR + dt.timedelta(minutes=5 * n)
        _signal(conn, bar)
        sequence = [rng.choice(words) for _ in range(rng.randint(1, 7))]
        best = None
        for word in sequence:
            set_outcome(conn, day=DAY, bar_ts=bar, outcome=word)
            best = store.best_of(best, word)
            row = _stored(conn, bar)
            assert row["best_outcome"] == best, (sequence, word, row["best_outcome"], best)
            assert row["outcome"] == word


def test_a_filled_signal_kept_filled_as_its_best_and_a_later_block_changed_nothing(conn):
    _signal(conn)
    _outcomes(conn, "proposed", "filled")
    assert set_outcome(conn, day=DAY, bar_ts=BAR, outcome="blocked:this signal was already taken") is False
    row = _stored(conn)
    assert row["outcome"] == "filled" and row["best_outcome"] == "filled"


def test_best_outcome_at_moved_only_when_the_best_rose(conn):
    _signal(conn)
    _outcomes(conn, "blocked:cap")
    first = _stored(conn)["best_outcome_at"]
    _outcomes(conn, "blocked:cap")
    assert _stored(conn)["best_outcome_at"] == first, "the same best was stamped again"
    _outcomes(conn, "proposed")
    risen = _stored(conn)["best_outcome_at"]
    assert risen > first
    _outcomes(conn, "no-contract")
    assert _stored(conn)["best_outcome_at"] == risen, "a lower word moved the stamp of the best"


def test_a_row_written_before_best_outcome_existed_took_its_latest_word_as_its_floor(conn):
    """A pre-v23 row has ``best_outcome`` NULL and only its latest ``outcome`` to say how far it got. The next cycle's
    lower word must not lower it, and the row is never handed a best it never had."""
    _signal(conn)
    conn.execute("UPDATE macd_rsi_bar SET outcome='proposed', best_outcome=NULL WHERE day=?", (DAY.isoformat(),))
    assert _stored(conn)["best_outcome"] is None
    _outcomes(conn, "blocked:cap")
    assert _stored(conn)["best_outcome"] == "proposed"


def test_a_new_bar_had_no_best_outcome_until_a_cycle_settled_it(conn):
    _signal(conn)
    row = _stored(conn)
    assert row["outcome"] == "none" and row["best_outcome"] is None, "unknown is NULL, never 'none'"
    assert read_day(conn, DAY)[0]["best_outcome"] is None


# ------------------------------------------------------------------------------------------ the page's reader
def _build(path):
    ro = read_only(path)
    try:
        return trades_view.build(ro, [], now=CLOSE, days=1, stale_cycles=3,
                                 config={"shadow_confidence_refusal_max_rows_per_day": 100})
    finally:
        ro.close()


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "view.sqlite3"
    c = connect(path)
    migrate(c)
    yield c, path
    c.close()


def _put(c, n: int, *, outcome: str, best: str | None, occ_symbol: str | None = None) -> str:
    stamp = dt.datetime(2026, 11, 18, 15, 5 * n, tzinfo=dt.UTC).isoformat()
    c.execute("INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, outcome, best_outcome, "
              "occ_symbol, recorded_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              ("2026-11-18", stamp, (dt.datetime.fromisoformat(stamp) + dt.timedelta(minutes=5)).isoformat(),
               "signal", "call", "rule words", outcome, best, occ_symbol, stamp, stamp))
    c.commit()
    return stamp


def test_one_macd_rsi_signal_was_counted_as_blocked_and_as_a_trade(ledger):
    """The latest word is blocked; the furthest was proposed, and the same bar has a shadow row. The block lists only a
    signal whose furthest outcome never reached a priced row."""
    c, path = ledger
    _put(c, 0, outcome="no-contract", best="proposed")                     # flickered: it WAS a trade
    _put(c, 1, outcome="blocked:stale quote", best="blocked:stale quote")   # a real block
    _put(c, 2, outcome="blocked:this signal was already taken", best="no-contract")   # blocked later, no-contract at best
    out = _build(path)
    block = find(out, "2026-11-18", "macd_rsi", "blocked")
    gates = sorted(r["gate"] for r in block["rows"])
    assert gates[0] == "blocked:stale quote" and gates[1].startswith("no-contract"), gates
    assert block["counts"]["rows"] == 2 and block["counts"]["bars"] == 3


def test_a_blocked_row_named_its_latest_word_as_the_gate_while_its_best_was_another(ledger):
    c, path = ledger
    _put(c, 0, outcome="blocked:this signal was already taken", best="no-contract")
    (row,) = find(_build(path), "2026-11-18", "macd_rsi", "blocked")["rows"]
    assert row["gate"].startswith("no-contract"), row["gate"]
    assert "already taken" in row["gate"], "the latest word is said beside it, not instead of it"


def test_an_old_row_with_no_best_was_read_by_its_latest_word(ledger):
    c, path = ledger
    _put(c, 0, outcome="no-contract", best=None)
    _put(c, 1, outcome="proposed", best=None)
    block = find(_build(path), "2026-11-18", "macd_rsi", "blocked")
    assert [r["gate"] for r in block["rows"]] == ["no-contract"]


def test_a_no_contract_bar_that_also_has_a_shadow_row_was_listed_as_blocked(ledger):
    """An old row (no ``best_outcome``) whose latest word is ``no-contract`` while the shadow box holds a trade on the
    same contract inside the bar's window: one signal, not two lists."""
    c, path = ledger
    stamp = _put(c, 0, outcome="no-contract", best=None, occ_symbol=occ(401))
    at = dt.datetime.fromisoformat(stamp) + dt.timedelta(minutes=6)
    predict(c, at=at, occ=occ(401), signal="macd_rsi", resolution="WIN")
    other = _put(c, 1, outcome="no-contract", best=None, occ_symbol=occ(402))
    far = dt.datetime.fromisoformat(other) + dt.timedelta(minutes=40)
    predict(c, at=far, occ=occ(402), signal="macd_rsi", resolution="WIN")        # outside the window: another signal
    block = find(_build(path), "2026-11-18", "macd_rsi", "blocked")
    assert [r["contract"] for r in block["rows"]] == [occ(402)], block["rows"]


def test_a_shadow_row_of_another_strategy_hid_a_blocked_bar(ledger):
    c, path = ledger
    stamp = _put(c, 0, outcome="no-contract", best="no-contract", occ_symbol=occ(401))
    at = dt.datetime.fromisoformat(stamp) + dt.timedelta(minutes=6)
    predict(c, at=at, occ=occ(401), signal="opening_drive", resolution="WIN")
    block = find(_build(path), "2026-11-18", "macd_rsi", "blocked")
    assert [r["contract"] for r in block["rows"]] == [occ(401)]


def test_the_view_still_reads_a_ledger_without_the_best_column(tmp_path):
    """A read-only ledger a build before v23 migrated has no ``best_outcome``: the block reads by ``outcome`` and
    says nothing is wrong (the dashboard may start before the bot migrates)."""
    path = tmp_path / "old.sqlite3"
    c = connect(path)
    migrate(c)
    c.execute("ALTER TABLE macd_rsi_bar DROP COLUMN best_outcome")
    c.execute("ALTER TABLE macd_rsi_bar DROP COLUMN best_outcome_at")
    stamp = dt.datetime(2026, 11, 18, 15, 5, tzinfo=dt.UTC).isoformat()
    c.execute("INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, outcome, recorded_at, updated_at) "
              "VALUES ('2026-11-18', ?, ?, 'signal', 'call', 'r', 'no-contract', ?, ?)", (stamp, stamp, stamp, stamp))
    c.commit()
    c.close()
    block = find(_build(path), "2026-11-18", "macd_rsi", "blocked")
    assert block["counts"]["rows"] == 1


# ------------------------------------------------------------------------------------------ the review's reader
def _review_funnel(tmp_path, rows):
    def fill(c):
        for n, (outcome, best) in enumerate(rows):
            at = REVIEW_OPEN + dt.timedelta(minutes=5 * n + 5)
            stamp = at.astimezone(dt.UTC).isoformat()
            c.execute("INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, outcome, best_outcome, "
                      "recorded_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (REVIEW_DAY.isoformat(), stamp, stamp, "signal", "call", "r", outcome, best, stamp, stamp))
    ro = er.open_readonly(seed(make_ledger(tmp_path / "r.sqlite3"), fill))
    try:
        snaps = [REVIEW_OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        return er.build_review(ro, REVIEW_DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None).funnels["macd_rsi"]
    finally:
        ro.close()


def test_the_review_counted_a_flickering_signal_at_its_last_word(tmp_path):
    """Two signals; one flickered proposed -> blocked. By the latest word the funnel said 2 blocked / 0 proposed;
    counted once at its furthest it says 1 blocked / 1 proposed."""
    funnel = _review_funnel(tmp_path, [("blocked:this signal was already taken", "proposed"),
                                       ("blocked:stale quote", "blocked:stale quote")])
    assert funnel.stages["proposed"] == 1, dict(funnel.stages)
    assert funnel.stages["blocked:stale quote"] == 1
    assert funnel.stages.get("blocked:this signal was already taken", 0) == 0
    assert sum(funnel.stages.values()) == funnel.cycles == 2


def test_the_review_read_an_old_row_by_its_latest_word(tmp_path):
    funnel = _review_funnel(tmp_path, [("no-contract", None)])
    assert funnel.stages["no-contract"] == 1


def test_the_review_opened_a_ledger_without_the_best_column(tmp_path):
    def fill(c):
        c.execute("ALTER TABLE macd_rsi_bar DROP COLUMN best_outcome")
        c.execute("ALTER TABLE macd_rsi_bar DROP COLUMN best_outcome_at")
        stamp = REVIEW_OPEN.astimezone(dt.UTC).isoformat()
        c.execute("INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, outcome, recorded_at, "
                  "updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                  (REVIEW_DAY.isoformat(), stamp, stamp, "signal", "call", "r", "proposed", stamp, stamp))
    ro = er.open_readonly(seed(make_ledger(tmp_path / "r2.sqlite3"), fill))
    try:
        snaps = [REVIEW_OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, REVIEW_DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()
    assert review.funnels["macd_rsi"].stages["proposed"] == 1
    assert BASE.tzinfo is not None
