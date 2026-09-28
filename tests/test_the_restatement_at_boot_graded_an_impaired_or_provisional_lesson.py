"""The boot restatement's `usable_for_learning` filter was pinned by nothing.

`LearningLoop.load` calls `restate_path_performance` on every start, and that
rewrites `path_performance` -- `n`, `wins`, `net_after_costs` -- in
`lessons.json`, which `earned_confidence` reads. The population it grades is
filtered once, at `src/tbot/learning/loop.py`:

    usable = [r for r in self.withhold_cross_venue(...)
              if r.usable_for_learning]

MEASURED by the W3 blind audit: replacing that condition with `if True` left
the whole suite green (3,890 passed, 0 failed). `grade_paths`,
`graded_for_path` and `tier_by_path` do not filter on `usable_for_learning`
themselves, so the mutation is live -- every boot would re-grade each path with
provisional marks (a price nobody was paid) and trades made while the system
was degraded (an outage is not a market condition), and write the result to
the store the confidence ceiling reads.

CLAUDE.md, learning integrity: "Periods when the system was degraded are
excluded" and a provisional grade is a mark on an open position. The filter
was right; nothing guarded it. These tests do, in both directions: the two
unusable lessons are kept OUT, and the two usable ones are still counted in
full -- a filter that dropped everything would also "exclude" the bad rows.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.learning.loop import LearningLoop
from tbot.storage.db import connect, migrate
from tbot.storage.ledger_join import join_round_trips
from tests.test_readiness_reads_the_ledger import FEES, OCC, _fill

BASE = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
PATH = "mean_reversion"

# Four lots of one contract, each bought and later sold, all on webull and all
# joined to a decision in the ledger. Entry and exit prices differ per lot so
# every round trip has a distinct net and a wrong population gives a wrong sum.
LOTS = (
    # (entry, exit,  impaired, provisional)
    (1.96, 2.75, False, False),   # usable, winner
    (2.07, 1.50, False, False),   # usable, loser
    (2.04, 3.40, True, False),    # IMPAIRED: traded while degraded, big winner
    (1.90, 3.60, False, True),    # PROVISIONAL: a mark, not an outcome
)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _decision_ids(conn) -> list[str]:
    dids = []
    for i, (entry, _exit, _imp, _prov) in enumerate(LOTS):
        did = f"entry|2026-09-18|{OCC}:buy:1|1|{entry:.2f}#{i}"
        dids.append(did)
        _fill(conn, occ=OCC, key=did, qty=1, price=entry,
              at=BASE + dt.timedelta(minutes=i), venue="webull")
    for i, (_entry, exit_, _imp, _prov) in enumerate(LOTS):
        _fill(conn, occ=OCC, key=f"exit|{i}", qty=-1, price=exit_,
              at=BASE + dt.timedelta(hours=1, minutes=i), venue="webull")
    return dids


def _row(did, slot, *, impaired, provisional):
    """One resolved lesson exactly as `LearningLoop.save` writes it.

    ``slot`` gives each lot its own ``[resolved_at - holding_s, resolved_at)``
    window, back to back with the others (``holding_s`` is 3600 for every
    lot, so slot ``i`` resolves exactly ``holding_s`` after slot ``i - 1``).
    Before this, all four lots shared the identical window -- the same
    shortcut nine other fixtures made before `_independent`
    (`tests/test_a_paths_n_counts_independent_windows_not_lots.py`) existed,
    and that W3-11 fix restaged for exactly this reason: `grade_paths` now
    collapses concurrent lots to one observation, so four DIFFERENT
    decisions sharing one stored window were graded as one lot, not four,
    and this test's own `n == 2` / `n == 4` assertions -- about the
    impaired/provisional filter, never about independence -- failed for a
    reason unrelated to what they test. Spacing the windows is the same fix
    applied there: it changes nothing the ledger, the fills or the
    impaired/provisional flags say, only makes the four lots the genuinely
    separate observations they always were meant to be.
    """
    return {"decision_id": did,
            "resolved_at": (BASE + dt.timedelta(hours=2, seconds=3600 * slot)
                            ).isoformat(),
            "direction": "up", "event_class": "STRUCTURAL",
            "sources": ["chart"], "lesson": "", "impaired": impaired,
            "provisional": provisional, "carried_by": PATH,
            "venue": "webull",
            "outcome": {"realised_pnl": 50.0, "friction": 6.0,
                        "fees": FEES * 2, "holding_s": 3600.0,
                        "benchmark_move": 0.01}}


def _store(tmp_path, dids):
    """A `lessons.json` with a stored path row for the boot to restate."""
    path = tmp_path / "lessons.json"
    rows = [_row(d, i, impaired=imp, provisional=prov)
            for i, (d, (_e, _x, imp, prov))
            in enumerate(zip(dids, LOTS, strict=True))]
    path.write_text(json.dumps({
        "resolved": rows, "observations": [], "pending": [],
        "entry": {}, "attributed": {},
        "calibration": {
            "band_floors": {}, "source_weights": {}, "class_direction": {},
            "path_performance": {
                PATH: {"n": 4, "wins": 4, "net_after_costs": 999.99,
                       "priced": 4, "set_aside_untiered": 0,
                       "verdict": "insufficient", "needs": 26}},
            "model_error_abs": None, "adjustments": [],
            "updated_at": BASE.isoformat(), "observations": 4,
            "refused_sources": {}}}))
    return path


def _on_disk(path) -> dict:
    return json.loads(path.read_text())["calibration"]["path_performance"]


def _nets(conn, dids) -> list[float]:
    by = join_round_trips(conn).by_decision
    return [by[d].net for d in dids]


# --------------------------------------------------------------------------
def test_the_restatement_at_boot_never_grades_an_impaired_or_provisional_lesson(
        ledger, tmp_path):
    """Two usable, one impaired, one provisional -- all ledgered, all joined.

    The file on disk after `load()` must describe the two usable trips and
    nothing else: `n == 2` and the net is their sum, not the sum of four.
    """
    dids = _decision_ids(ledger)
    nets = _nets(ledger, dids)
    usable_net = round(nets[0] + nets[1], 2)
    all_net = round(sum(nets), 2)
    # The fixture must be able to tell the two populations apart, or the
    # assertion below proves nothing.
    assert usable_net != pytest.approx(all_net, abs=0.01)

    path = _store(tmp_path, dids)
    loop = LearningLoop(path=path, conn=ledger)
    loop.load()

    report = loop.last_restatement
    assert [r["path"] for r in report["restated"]] == [PATH], report
    row = _on_disk(path)[PATH]
    assert row["n"] == 2, (
        f"boot restated {PATH} from {row['n']} lessons; the impaired and "
        f"provisional ones were graded into the stored record")
    assert row["net_after_costs"] == pytest.approx(usable_net, abs=0.01), (
        f"stored net {row['net_after_costs']} is not the two usable trips "
        f"({usable_net}); all four would be {all_net}")
    # `wins` is directional (`was_right_directionally` on each lesson's own
    # outcome, all positive here), not ledger money: two usable, two wins.
    # Unfiltered it reads 4 of 4, which is what `earned_confidence` would see.
    assert row["wins"] == 2
    assert row["net_source"] == "ledger"
    # And the in-memory record the dashboard is handed agrees with the file.
    mem = loop.calibration.path_performance[PATH]
    assert mem["n"] == 2
    assert mem["net_after_costs"] == pytest.approx(usable_net, abs=0.01)


def test_the_restatement_still_counts_every_usable_lesson_in_full(
        ledger, tmp_path):
    """The other direction: excluding the bad rows must not drop good ones.

    With every lesson usable the restatement grades all four -- the filter
    removes impaired and provisional grades, not ledgered webull trades.
    """
    dids = _decision_ids(ledger)
    nets = _nets(ledger, dids)
    path = tmp_path / "lessons.json"
    _store(tmp_path, dids)
    payload = json.loads(path.read_text())
    for r in payload["resolved"]:
        r["impaired"] = False
        r["provisional"] = False
    path.write_text(json.dumps(payload))

    LearningLoop(path=path, conn=ledger).load()

    row = _on_disk(path)[PATH]
    assert row["n"] == 4
    assert row["wins"] == 4
    assert row["net_after_costs"] == pytest.approx(round(sum(nets), 2),
                                                   abs=0.01)
