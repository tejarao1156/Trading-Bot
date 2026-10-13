"""CR-6-FOLLOW: the real-store tests must SKIP, with the reason named, once the
recorded day is no longer in the stores -- and must not read the live ledger
to find that out.

`test_inputs_real_session.py` pins 2026-09-25 (388 cycles, 274 book reads, 5 buys,
12 fills of which 6 sells) and 2026-09-28. Those counts are facts about a day the
operator's machine happened to record. The tests used to take the bot's log as it
stood: once `logs/tbot.err.log` is rotated or truncated past that day the loader
(correctly) refuses it, a session fixture raises, and nine tests FAIL -- which is
every merge gate, for a reason that has nothing to do with the code under test.
Before it failed, the fixture had already taken a `mode=ro` backup of the live
ledger (177 MB), so the run read the live ledger to learn it could not prove
anything.

The rule these tests pin: an absent or cut recorded day is a skip with a reason;
a day that IS held as recorded is judged strictly (loader against store); and the
live ledger is copied only after the day has been shown to be there.

Every test here runs on a miniature session built in the real stores' shapes
(`_session_fixture.py`); none reads `~/.trading-bot`.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from research.controlled_replay import inputs as m
from tests._child_python import child_env
from tests.controlled_replay import _real_store_support as support
from tests.controlled_replay import _session_fixture as fx
from tests.offline_support import load_tolerant_timeout

ROOT = Path(__file__).resolve().parents[2]
DAY = fx.DAY


def _stores(session: fx.MiniSession, *, copies: list | None = None):
    """The real-store object over a miniature session. `copies` records every time
    the 'live ledger' was copied, so a test can say it was never touched."""

    def copy_live(dest: Path) -> Path:
        if copies is not None:
            copies.append(dest)
        shutil.copyfile(session.ledger, dest)
        return dest

    return support.RecordedStores(
        book_root=session.book_root, log=session.log, copy_live_ledger=copy_live
    )


def _skip_reason(callable_, *args, **kwargs) -> str:
    with pytest.raises(pytest.skip.Exception) as caught:
        callable_(*args, **kwargs)
    return str(caught.value)


def _trades(conn) -> None:
    conn.execute(
        "INSERT INTO option_contract (contract_id, occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (7,'TSLA260930C00370000','TSLA','2026-09-30',"
        "370,'C','TSLA','x','y')"
    )
    for decision_id, action, at in (("b1", "buy", 20), ("s1", "sell", 40), ("h1", "hold", 41)):
        stamp = fx.iso(fx.cycle_clock(at))
        conn.execute(
            "INSERT INTO decision (decision_id, as_of, action, contract_id, qty, limit_price, "
            "capability_level, recorded_at) VALUES (?,?,?,7,1,0.9,'L3',?)",
            (decision_id, stamp, action, stamp),
        )
    for key, qty, at in (("f-buy", 1, 20), ("f-sell", -1, 40)):
        stamp = fx.iso(fx.cycle_clock(at) + dt.timedelta(seconds=9))
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?,7,?,0.9,0.07,?,?,'webull')",
            (key, qty, stamp, key),
        )


# ---------------------------------------------------------------------------
# the guard, on a miniature session
# ---------------------------------------------------------------------------


def test_a_recorded_day_that_was_gone_still_copied_the_live_ledger(tmp_path):
    """A rotated log: the day is no longer there, so the live ledger must not be
    read to find out. The copy is taken only after the day has been shown present
    -- and then exactly once, however many tests ask for it."""
    s = fx.build_session(tmp_path / "held")
    rotated = tmp_path / "rotated.log"
    rotated.write_text("2026-10-13 09:30:10 ET INFO    09:30:09 L3  news 1/1  chain 9  cand 0\n")

    copies: list[Path] = []
    gone = support.RecordedStores(
        book_root=s.book_root, log=rotated,
        copy_live_ledger=lambda dest: copies.append(dest) or shutil.copyfile(s.ledger, dest),
    )
    reason = _skip_reason(support.require_recorded_day, gone, DAY, summaries=fx.N_CYCLES)
    assert copies == [], "the live ledger was copied for a day that is not in the stores"
    assert "2026-09-25" in reason and "log" in reason
    # a caller that pinned no count is told the same thing: the day has no lines at all
    assert "no cycle summary dated 2026-09-25" in _skip_reason(
        support.require_recorded_day, gone, DAY
    )

    copies.clear()
    held = _stores(s, copies=copies)
    support.require_recorded_day(held, DAY, summaries=fx.N_CYCLES)  # present: no skip
    assert copies == [], "checking that the day is present must not read the ledger"
    first = held["ledger"]
    assert held["ledger"] == first and len(copies) == 1
    held.cleanup()


def test_a_log_cut_part_way_through_the_day_was_trusted(tmp_path):
    """A rotation that falls inside the pinned day leaves some of its lines: the
    day is present, but it is not the day the counts were taken from."""
    s = fx.build_session(tmp_path / "held")
    kept = [ln for ln in s.log.read_text().splitlines() if "L3  news" in ln][:100]
    cut = tmp_path / "cut.log"
    cut.write_text("\n".join(kept) + "\n")
    stores = support.RecordedStores(
        book_root=s.book_root, log=cut, copy_live_ledger=lambda dest: pytest.fail("copied")
    )
    reason = _skip_reason(support.require_recorded_day, stores, DAY, summaries=fx.N_CYCLES)
    assert "100" in reason and str(fx.N_CYCLES) in reason and "2026-09-25" in reason


def test_a_pruned_book_partition_failed_the_session_tests(tmp_path):
    s = fx.build_session(tmp_path / "held")
    shutil.rmtree(s.book_root / "option_book" / f"date={DAY.isoformat()}")
    reason = _skip_reason(support.require_recorded_day, _stores(s), DAY, summaries=fx.N_CYCLES)
    assert "option_book" in reason and "2026-09-25" in reason
    assert "partition" in _skip_reason(support.require_partition, _stores(s), DAY)


def test_a_book_read_count_that_changed_was_judged_as_the_pinned_day(tmp_path):
    s = fx.build_session(tmp_path / "held")
    stores = _stores(s)
    reads = stores.book_reads(DAY)
    support.require_recorded_day(stores, DAY, summaries=fx.N_CYCLES, book_reads=reads)
    reason = _skip_reason(
        support.require_recorded_day, stores, DAY, summaries=fx.N_CYCLES, book_reads=reads + 1
    )
    assert str(reads) in reason and str(reads + 1) in reason


def test_a_ledger_that_lost_the_days_trades_was_judged_as_the_pinned_day(tmp_path):
    s = fx.build_session(tmp_path / "held", ledger_hook=_trades)
    stores = _stores(s)
    support.require_ledger_counts(stores, DAY, buys=1, fills=2, sells=1)
    reason = _skip_reason(support.require_ledger_counts, stores, DAY, buys=5, fills=12, sells=6)
    assert "buys" in reason and "2026-09-25" in reason
    stores.cleanup()


def test_the_guard_counted_a_day_differently_from_the_loader(tmp_path):
    """The guard decides SKIP from its own counts of the raw stores. If they were
    off from what the loader sees by even one, a day that is present would be
    skipped and the real-data proof would silently stop running. So: on a session
    the loader reads cleanly, the guard's counts ARE the loader's."""
    s = fx.build_session(tmp_path / "held", ledger_hook=_trades)
    session = m.load_session(DAY, book_root=s.book_root, ledger_copy=s.ledger, log_path=s.log)
    stores = _stores(s)
    open_, close = session.window_open, session.window_close

    assert stores.log_summaries(DAY) == len(session.summaries) == fx.N_CYCLES
    assert stores.book_reads(DAY) == len(
        [r for r in session.book if open_ <= r.ingest_ts <= close]
    )
    assert support.ledger_counts(s.ledger, DAY) == (
        len(session.live_buy_decisions()),
        len(session.rows("fill")),
        len(session.live_sell_fills()),
    ) == (1, 2, 1)


# ---------------------------------------------------------------------------
# the real-session file, end to end: a rotated log must not fail the gate
# ---------------------------------------------------------------------------


def _synthetic_home(tmp_path: Path) -> tuple[Path, Path]:
    """A HOME whose `.trading-bot` holds a real-shaped but EMPTY ledger and the book
    partitions of 9/25 and 9/28 (the days are 'recorded'), and a log that has been
    rotated past every pinned day. 9/18 and 9/23 have no partition."""
    home = tmp_path / "home"
    store = home / ".trading-bot"
    book_root = store / "parquet"
    (book_root / "option_book").mkdir(parents=True)
    ingest = dt.datetime(2026, 9, 25, 13, 31, tzinfo=dt.UTC)
    for day in (dt.date(2026, 9, 25), dt.date(2026, 9, 28)):
        row = fx.book_row(key=f"cboe_delayed@{day}", occ="TSLA260930C00370000", ingest=ingest)
        fx.write_book(book_root, [row], date=day)
    fx.make_ledger(store / "tbot.sqlite3").close()
    log = tmp_path / "rotated.log"
    log.write_text("2026-10-13 09:30:10 ET INFO    09:30:09 L3  news 1/1  chain 9  cand 0\n")
    return home, log


def test_a_rotated_log_failed_every_merge_gate(tmp_path):
    """The mistake itself, through the real file: run `test_inputs_real_session.py`
    in a child interpreter whose HOME holds the stores of a machine whose log has
    been rotated past the pinned days. Before the guard that file ERRORED/FAILED
    (a recording gap raised inside a session fixture). It must now skip every test
    that needs a gone day, and the one test that needs no recorded day (9/23 has no
    book at all) must still pass -- skipping everything would be the same silence in
    the other direction. The operator's real `~/.trading-bot` is never read: HOME is
    the synthetic one."""
    home, log = _synthetic_home(tmp_path)
    env = child_env({**os.environ, "HOME": str(home), "TBOT_REPLAY_LOG": str(log)})
    proc = subprocess.run(
        # `-o addopts=` because the project's own `-q` would double up and drop the summary
        [sys.executable, "-m", "pytest", "-o", "addopts=", "--strict-markers", "-q",
         "-p", "no:randomly", "-p", "no:cacheprovider", "-rs",
         "tests/controlled_replay/test_inputs_real_session.py"],
        cwd=ROOT, env=env, capture_output=True, text=True,
        timeout=load_tolerant_timeout(300),
    )
    out = proc.stdout + proc.stderr
    summary = out.strip().splitlines()[-1]
    assert proc.returncode == 0, out
    assert not re.search(r"\b(failed|error|errors)\b", summary), out
    assert re.search(r"\b1 passed\b", summary) and re.search(r"\b8 skipped\b", summary), out
    # the reasons name the days and the stores that no longer hold them
    assert "2026-09-25 is not in the recorded stores as it was" in out, out
    assert "rotated or truncated past that day" in out, out
    assert "no option-book partition for 2026-09-18" in out, out


def test_a_pinned_count_was_asserted_by_one_number_and_skipped_on_another():
    """One source of truth: the number a skip is decided on is the number the test
    asserts. A guard pinned to 388 over a test asserting 387 would skip a day the
    test then fails. So each pinned figure is a named constant defined once in the
    real-session file, and appears as a bare number nowhere else in it."""
    import ast

    tree = ast.parse((Path(__file__).parent / "test_inputs_real_session.py").read_text())
    defined = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
        for target in node.targets
        if isinstance(target, ast.Name) and isinstance(node.value.value, int)
    }
    # the three figures distinctive enough that the same number inline can only be them
    # (5 buys and 6 sells are also ordinary small integers elsewhere in the file)
    pinned = {
        name: defined[name]
        for name in ("FRIDAY_SUMMARIES", "FRIDAY_BOOK_READS", "MONDAY_SUMMARIES")
    }
    inline = [
        (name, n.lineno)
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, int) and not isinstance(n.value, bool)
        for name, value in pinned.items()
        if n.value == value and n.lineno not in {
            stmt.lineno for stmt in tree.body if isinstance(stmt, ast.Assign)
        }
    ]
    assert not inline, f"a pinned count is written inline instead of by its name: {inline}"
