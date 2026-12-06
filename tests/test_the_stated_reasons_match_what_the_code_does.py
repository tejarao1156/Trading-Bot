"""Four claims a review could not verify. Each is settled here, in code.

A comment that states the wrong reason is not harmless: the next person to
change the code reasons from it. These four were all reasons, not results.

1. **"`earned_confidence` already refuses to act on `None`."** It does not, and
   it cannot -- it never reads `net_after_costs`. WITHDRAWN and corrected in
   three docstrings.
2. **The tier split is a tightening.** On this record it is not: the recorded
   tier is the more favourable population on every headline. The panel now says
   which way it moved.
3. **"17.74% in reflection order."** REPRODUCED, and the recipe is written down
   because the review could not reconstruct it from the one-line version.
4. **"Not benchmarked."** Benchmarked. It is a fraction of a millisecond at
   this size, and unmeasured at scale.
"""
import dataclasses
import datetime as dt
import re
import sqlite3
from pathlib import Path

import pytest

from tbot.learning.earned import earned_confidence
from tbot.storage.roundtrips import RECORDED, load_round_trips, tier_of

SRC = Path(__file__).resolve().parents[1] / "src"


# ------------------------------------------------- 1. the vacuous refusal
def test_a_paths_net_is_not_what_earned_confidence_refuses_on():
    """`earned_confidence` is indifferent to `net_after_costs`. MEASURED.

    The same record at n=40, wins=30 returns byte-identical `Earned` values for
    a net of +$500, of `None` and of -$900. So "it already refuses to act on
    None" was true only in the sense that it also refuses to act on a measured
    profit and on a measured loss: it has never read the field.

    The real refusal is `calibrate`'s own verdict branch, pinned below. The
    money gate on the acting path is `break_even` -- the per-contract hit rate
    at which a trade stops losing money after costs -- which is a forward
    measure, not the path's realised net.
    """
    record = {"n": 40, "wins": 30, "verdict": "positive"}
    out = {
        label: dataclasses.asdict(earned_confidence(
            "mean_reversion", 0.55, {**record, "net_after_costs": net},
            break_even=0.40))
        for label, net in (("profit", 500.0), ("unknown", None),
                           ("loss", -900.0))
    }
    assert out["profit"] == out["unknown"] == out["loss"], (
        "earned_confidence now reads the net; the three docstrings that say "
        "it does not have to be corrected again")
    assert out["unknown"]["adapted"] is True, (
        "a None net did not stop the path adapting -- which is the point: the "
        "refusal is not here")

    body = (SRC / "tbot/learning/earned.py").read_text()
    code = body[body.index("def earned_confidence("):]
    code = code[code.index('"""', code.index('"""') + 3) + 3:]
    assert "net_after_costs" not in code


def test_the_refusal_that_is_real_lives_in_the_calibrators_verdict():
    """Where the None-safety actually is."""
    from tbot.learning.calibration import MIN_PATH_SAMPLE, calibrate
    from tbot.learning.reflection import Outcome, Reflection

    at = dt.datetime(2026, 9, 18, 14, tzinfo=dt.UTC)
    rows = [
        # Spaced beyond the one-minute hold, so these are MIN_PATH_SAMPLE
        # INDEPENDENT windows rather than one overlapping block that
        # `_independent` would collapse to n=1, leaving the path on
        # `insufficient` and proving nothing about the verdict branch.
        Reflection(decision_id=f"d{i}",
                   resolved_at=at + dt.timedelta(minutes=5 * i), direction="up",
                   event_class="STRUCTURAL", sources=("chart",),
                   venue="webull",
                   outcome=Outcome(realised_pnl=10.0, friction=1.0, fees=0.05,
                                   holding_s=60.0, benchmark_move=0.01),
                   lesson="", carried_by="mean_reversion")
        for i in range(MIN_PATH_SAMPLE)
    ]
    # No ledger: the net is unknown, so the verdict may not read "positive".
    cal = calibrate(rows, prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={}, now=at, round_trip_net=None)
    path = cal.path_performance["mean_reversion"]
    assert path["net_after_costs"] is None
    assert path["net_source"] == "no_ledger"
    assert path["verdict"] == "unproven", (
        "a path with an unknown net was graded positive")


# ------------------------------------- 2. which way the tier split moved
def _live_ledger():
    db = Path.home() / ".trading-bot" / "tbot.sqlite3"
    if not db.exists():
        pytest.skip("no live store on this machine")
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


def test_the_tier_split_says_which_way_it_moved_the_headline(tmp_path):
    """Holding a tier apart is required; it is not offered as a tightening.

    On the live record the recorded tier is the MORE favourable population on
    every headline -- point-estimate margin, Wilson margin, net and drawdown --
    so a panel that says only "tiers are never blended" would be read as
    claiming a tightening it does not deliver.
    """
    from tests.test_readiness_reads_the_ledger import (
        OCC,
        _fill,
        _reflection,
        _state,
    )

    from tbot.storage.db import connect, migrate
    from tbot.web.api import _readiness_view

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    at = dt.datetime(2026, 9, 18, 14, tzinfo=dt.UTC)
    refl = []
    # Four recorded trips, one win. Then a simulated LOSS, which drags the
    # blended win rate down and the blended breakeven up.
    for i, (entry, exit_, venue) in enumerate([
            (1.00, 3.00, "webull"), (1.00, 0.70, "webull"),
            (1.00, 0.80, "webull"), (1.00, 0.60, "webull"),
            (1.00, 0.10, "simulator")]):
        key = f"d{i}"
        occ = OCC if venue == "webull" else "TSLA260916C00385000"
        _fill(conn, occ=occ, key=key, qty=1, price=entry,
              at=at + dt.timedelta(days=i), venue=venue)
        _fill(conn, occ=occ, key=f"{key}-x", qty=-1, price=exit_,
              at=at + dt.timedelta(days=i, hours=1), venue=venue)
        refl.append(_reflection(key, realised=(exit_ - entry) * 100,
                                at=at + dt.timedelta(days=i), venue=venue))
    state = _state(conn, refl, {r.decision_id: at + dt.timedelta(days=i)
                                for i, r in enumerate(refl)})
    v = _readiness_view(state)

    assert v["tier"] == RECORDED
    note = next((n for n in v["notes"]
                 if "direction of the tier split" in n), None)
    assert note, "the panel does not say which way the split moved the headline"
    assert "point-estimate margin" in note
    assert "is not a tightening and is not offered as one" in note
    assert isinstance(v["ready"], bool)


def test_the_recorded_tier_is_the_more_favourable_population_on_this_record(
        tmp_path):
    """Stated as a measurement, against the record it was taken on.

    That record is frozen under ``tests/fixtures/`` rather than read from the
    live store: the live ledger only grows, and a test that ran only while it
    held exactly 13 trips skipped on every run after 2026-09-18.
    """
    from tbot.research.readiness import assess_readiness

    conn, _ = _frozen_ledger(tmp_path / "tbot.sqlite3")
    trips, _ = load_round_trips(conn)
    conn.close()

    class _T:
        __slots__ = ("net", "opened", "won")

        def __init__(self, net, opened):
            self.net, self.opened, self.won = net, opened, net > 0

    def verdict(rows):
        rows = sorted(rows, key=lambda t: t.closed_at)
        return assess_readiness([_T(t.net, t.opened_on) for t in rows],
                                n_trials=1, starting_capital=1000.0)

    every = verdict(trips)
    recorded = verdict([t for t in trips if tier_of(t) == RECORDED])

    assert (every.trades, recorded.trades) == (13, 12)
    # Four headlines, and the recorded tier is the kinder one on all four.
    assert recorded.win_rate - recorded.breakeven > every.win_rate - every.breakeven
    assert recorded.wilson_low - recorded.breakeven > every.wilson_low - every.breakeven
    assert recorded.net_after_costs > every.net_after_costs
    assert recorded.max_drawdown < every.max_drawdown
    # And the thing that actually decides: neither is ready.
    assert every.ready is False and recorded.ready is False


# ------------------------------------------------- 3. the drawdown recipe
def test_the_reflection_order_drawdown_is_reproducible(tmp_path):
    """17.74% against 18.95%, from the recipe now written in the code.

    The review measured `load_round_trips` order and got 18.95%, concluding the
    figure was not reproducible. Ledger order agrees with `closed_at` on this
    store; reflection order -- `resolved[]` in lessons.json -- does not.

    Against the frozen 13-trip record and its ``resolved[]``, for the reason
    given on the tier-split measurement above.
    """
    from tbot.research.readiness import assess_readiness
    from tbot.storage.ledger_join import join_round_trips

    conn, order = _frozen_ledger(tmp_path / "tbot.sqlite3")
    trips, _ = load_round_trips(conn)
    join = join_round_trips(conn)
    conn.close()
    assert len(trips) == 13

    class _T:
        __slots__ = ("net", "opened", "won")

        def __init__(self, net, opened):
            self.net, self.opened, self.won = net, opened, net > 0

    def dd(rows):
        return assess_readiness([_T(t.net, t.opened_on) for t in rows],
                                n_trials=1, starting_capital=1000.0).max_drawdown

    in_reflection_order = [join.by_decision[d] for d in order
                           if d in join.by_decision]
    assert len(in_reflection_order) == 13

    assert dd(in_reflection_order) == pytest.approx(0.1774, abs=5e-5)
    assert dd(sorted(in_reflection_order, key=lambda t: t.closed_at)) == (
        pytest.approx(0.1895, abs=5e-5))
    # The step the review took, which is why it looked like a no-op.
    assert dd(trips) == pytest.approx(0.1895, abs=5e-5)


# ------------------------------------------------------- the frozen record
FROZEN = Path(__file__).resolve().parent / "fixtures" / "ledger_13_trips_20260918.json"


def _frozen_ledger(path: Path, *, extra_trips: int = 0):
    """The 13-trip record the measurements above were taken on, as a real store.

    Built through ``migrate`` so the readers see the production schema, and
    from recorded fills only -- see ``_provenance`` in the fixture. Returns
    ``(conn, resolved)``, where ``resolved`` is lessons.json ``resolved[]`` as
    it stood. ``extra_trips`` appends later round trips, which is what the live
    ledger did the day after these figures were written down.
    """
    import json

    from tbot.storage.db import connect, migrate

    fx = json.loads(FROZEN.read_text())
    fills = [list(r) for r in fx["fills"]]
    orders = [list(r) for r in fx["orders"]]
    for k in range(extra_trips):
        at = f"2026-09-21T14:{k:02d}:00+00:00"
        for side, qty, price in (("b", 1, 1.00), ("s", -1, 1.10)):
            oid = f"later-{k}-{side}"
            fills.append([oid, "TSLA260925C00400000", qty, price, 0.0575,
                          at, "webull"])
            orders.append([oid, f"later|{k}|{side}", at, "webull"])
    conn = connect(path)
    migrate(conn)
    contract = {}
    for order_id, occ, qty, price, fees, at, venue in fills:
        if occ not in contract:
            # The OCC symbol carries everything the row needs: root, YYMMDD,
            # right, strike in thousandths.
            contract[occ] = conn.execute(
                "INSERT INTO option_contract (occ_symbol, underlying, expiry, "
                "strike, right, root_symbol, first_seen, last_seen) "
                "VALUES (?, 'TSLA', ?, ?, ?, 'TSLA', ?, ?)",
                (occ, f"20{occ[4:6]}-{occ[6:8]}-{occ[8:10]}",
                 int(occ[11:]) / 1000, occ[10], at, at)).lastrowid
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, "
            "filled_at, idempotency_key, venue) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (order_id, contract[occ], qty, price, fees, at, f"fill|{order_id}",
             venue))
    for order_id, key, at, venue in orders:
        conn.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, "
            "occurred_at, recorded_at, idempotency_key, venue) "
            "VALUES (?, 0, 'filled', '{}', ?, ?, ?, ?)",
            (order_id, at, at, key, venue))
    conn.commit()
    return conn, list(fx["resolved"])


def test_the_thirteen_trip_measurements_do_not_skip_once_the_live_ledger_moves_on(
        tmp_path, monkeypatch):
    """Two measurements used to skip forever. MEASURED: at 617604c the full run
    reported both as ``SKIPPED ... the live ledger has moved on (23 trips, not
    13)``. The live ledger only grows, so from the day after the figures were
    written the tier-split measurement and the 17.74%/18.95% reproduction were
    verified by nothing, and whether they ran at all depended on whose machine
    ran the suite (BLIND-RUN-REST survivor 66, TI-21).

    This puts a store that has moved on -- the same record plus two later
    trips, and a lessons.json -- where the live one lives, and requires both
    measurements to RUN and pass. A skip is a failure here.
    """
    import json

    home = tmp_path / "home"
    (home / ".trading-bot").mkdir(parents=True)
    conn, resolved = _frozen_ledger(home / ".trading-bot" / "tbot.sqlite3",
                                    extra_trips=2)
    assert len(load_round_trips(conn)[0]) == 15
    conn.close()
    (home / ".trading-bot" / "lessons.json").write_text(json.dumps(
        {"resolved": [{"decision_id": d} for d in resolved]}))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))

    import inspect

    for measurement in (
            test_the_recorded_tier_is_the_more_favourable_population_on_this_record,
            test_the_reflection_order_drawdown_is_reproducible):
        # Called as pytest would call it. The signature is asked, so the
        # skipping version (which took no arguments) fails here on its skip
        # and not on a TypeError -- the guard has to fail for the right reason.
        own = tmp_path / measurement.__name__
        own.mkdir()
        kwargs = ({"tmp_path": own} if "tmp_path"
                  in inspect.signature(measurement).parameters else {})
        try:
            measurement(**kwargs)
        except pytest.skip.Exception as skipped:
            pytest.fail(f"{measurement.__name__} skipped on a ledger that has "
                        f"moved on, so it verifies nothing: {skipped}")


def test_the_code_carries_the_recipe_and_not_just_the_number():
    """A figure nobody can reproduce is not evidence."""
    api = (SRC / "tbot/web/api.py").read_text()
    block = api[api.index("# Ordered by CLOSED_AT"):]
    block = block[:block.index("def _curve(")]
    assert "resolved[]" in block, "the recipe does not say what the order IS"
    assert "17.74%" in block and "18.95%" in block
    assert "load_round_trips` order" in block, (
        "the step that made it look irreproducible is not named")


# -------------------------------------------------------- 4. the benchmark
def test_the_ledger_join_is_benchmarked_and_not_merely_asserted_cheap():
    """"Not benchmarked" was itself unverified. Measured, at this size.

    52 order_events rows and 26 fill rows on the live store. A whole
    `_readiness_view` costs well under a millisecond against a five-second
    poll. This pins the ORDER OF MAGNITUDE, generously, so it fails if the
    join ever becomes a per-request table scan -- it does not pin a timing,
    which on shared hardware would be a flake.
    """
    import time

    from tbot.storage.ledger_join import join_round_trips

    conn = _live_ledger()
    join_round_trips(conn)                       # warm
    t0 = time.perf_counter()
    for _ in range(50):
        join_round_trips(conn)
    per_call_ms = (time.perf_counter() - t0) / 50 * 1000
    assert per_call_ms < 50.0, (
        f"the ledger join costs {per_call_ms:.2f} ms a call; measured at "
        f"0.32 ms on this store on 2026-09-19, so something now scans")


def test_the_docstrings_no_longer_state_the_withdrawn_reason():
    """The wrong reason must not survive in prose after being withdrawn."""
    for rel in ("tbot/learning/loop.py", "tbot/learning/calibration.py"):
        text = (SRC / rel).read_text()
        for hit in re.finditer(r"`?`?earned_confidence`?`? already refuses",
                               text):
            window = text[max(0, hit.start() - 500):hit.start() + 500]
            assert "An earlier version" in window, (
                f"{rel} states the withdrawn reason without retracting it; "
                f"`earned_confidence` never reads `net_after_costs`")
