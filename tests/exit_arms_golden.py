"""A scripted exit-stage session, recorded as plain data (not a test module).

Why this exists (EA-2-FOLLOW-1, review concern 5): ``test_the_exit_arms_switched_off_changed_nothing``
compared the EA-2 engine with itself, so a change EA-2 made to the *old* path would
have been on both sides of the comparison. The cure is a recording made on a tree
that has never heard of the feature: ``14f03d7``, the last commit before EA-2
(``git archive 14f03d7``). ``tests/fixtures/exit_arms_golden_pre_ea2.json`` is that
recording; the tests replay the same session on the current tree and assert the
bytes are equal.

**Everything here uses only names and keyword arguments that exist on that old
tree**, so the one script records on either. The switch is passed through
``engine_kw`` and is simply absent for the old tree.

Record (from the repository root, with ``--tree`` an extracted old tree)::

    python tests/exit_arms_golden.py record --tree /path/to/old/tree --commit 14f03d7 > fixture.json

Nothing here touches a network, a credential or an order venue: the broker is the
in-process simulator and every price is scripted.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import sys
from pathlib import Path

SEEDS = (1, 2, 3, 4, 5, 6, 7, 8)
CYCLES = 240
OCC = "TSLA261002P00335000"
EXPIRY = dt.date(2026, 10, 2)
MIN = dt.timedelta(minutes=1)


def _load(tree: str | None):
    """Import the engine from ``tree`` (an extracted old tree) when one is named."""
    if tree:
        for p in (str(Path(tree) / "src"), tree):
            if p not in sys.path:
                sys.path.insert(0, p)
    import tbot.engine as engmod
    return engmod


def run_session(seed: int, *, tree: str | None = None, **engine_kw) -> dict:
    """One seeded day through ``Engine._run_exits``: buys, drifting bids, real
    sells through the simulator. Returns plain, JSON-ready data covering every
    thing the real path produced. ``engine_kw`` is passed to ``Engine`` untouched
    (the switch, when the tree has one)."""
    engmod = _load(tree)
    from tbot.broker.base import Fill
    from tbot.broker.simulator import SimulatedBroker
    from tbot.config import load_config
    from tbot.data.chain import ChainSnapshot, OptionQuote
    from tbot.engine import Engine
    from tbot.market_calendar import ET
    from tbot.ops.health import CapabilityLadder, SourceRegistry
    from tbot.risk.exits import ExitRules
    from tbot.risk.portfolio import Portfolio

    d0 = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)

    def ladder() -> CapabilityLadder:
        r = SourceRegistry()
        r.register("chain", critical=True, expected_gap_s=120)
        utc = d0.astimezone(dt.UTC)
        r.get("chain").record_success(utc, content_ts=utc)
        lad = CapabilityLadder(r)
        lad.evaluate(d0, market_open=True)
        return lad

    def quote(bid: float) -> OptionQuote:
        return OptionQuote(
            occ_symbol=OCC, root="TSLA", expiry=EXPIRY, right="P", strike=335.0,
            bid=bid, ask=round(bid + 0.04, 2), bid_size=50, ask_size=50,
            last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=-0.30,
            gamma=0.01, theta=-0.02, vega=0.3)

    sent: list = []

    class Recorder(SimulatedBroker):
        def submit(self, intent, idempotency_key):
            sent.append([idempotency_key, intent.quantity, intent.limit_price,
                         [[leg.side.value, leg.quote.occ_symbol]
                          for leg in intent.legs]])
            return super().submit(intent, idempotency_key)

    decisions: list = []
    real_should_exit = engmod.should_exit
    scalars = ("now", "entry_price", "mark", "opened_at", "expiry", "theta",
               "sellable", "occ_symbol", "trend", "trail_stop", "qty", "exit_fees")

    def spy(**kw):
        d = real_should_exit(**kw)
        # A digest per call keeps the fixture small; the full text is rebuilt
        # by `run_session` on both sides, so a difference names its index.
        text = repr([[k, repr(kw.get(k))] for k in scalars] + [repr(d)])
        decisions.append(hashlib.sha256(text.encode()).hexdigest()[:16])
        return d

    engmod.should_exit = spy
    try:
        rng = random.Random(seed)
        broker = Recorder(clock=d0)
        pf = Portfolio(starting_cash=10_000.0)
        eng = Engine(
            ladder=ladder(), portfolio=pf, broker=broker,
            config=load_config(env={}), fetch_news=lambda now: [],
            fetch_chain=lambda now: None, propose=lambda *_: [], dry_run=False,
            exit_rules=ExitRules(), process_started_at=d0 - MIN, **engine_kw)
        bid, spot, closed, looks = 0.95, 335.0, [], []
        n = 0
        for m in range(CYCLES):
            at = d0 + dt.timedelta(minutes=m)
            bid = max(0.05, round(bid + rng.uniform(-0.07, 0.06), 2))
            spot = round(spot + rng.uniform(-0.6, 0.6), 2)
            held = pf.positions.get(OCC)
            room = held is None or held.quantity < 3
            if room and rng.random() < 0.12:
                n += 1
                pf.apply_fill(
                    Fill(occ_symbol=OCC, quantity=1, price=round(bid + 0.04, 2),
                         fees=0.05, filled_at=at, spread_at_fill=0.04,
                         venue="simulator"), fill_key=f"b{n}")
            q = quote(bid)
            eng.spot_trail.note(spot, at)
            broker._clock = at
            snap = ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at,
                                 spot=spot, quotes=[q], publisher_stamped=True)
            closed.append(list(eng._run_exits(at, marks={OCC: q.mid}, snapshot=snap)))
            look = repr({k: list(v) for k, v in sorted(eng.last_exit_look.items())})
            looks.append(hashlib.sha256(look.encode()).hexdigest()[:16])
        book = {
            occ: {"quantity": p.quantity, "avg_cost": p.avg_cost,
                  "opened_at": p.opened_at.isoformat() if p.opened_at else None,
                  "closed_at": p.closed_at.isoformat() if p.closed_at else None,
                  "venue": p.venue, "realised": p.realised}
            for occ, p in sorted(pf.positions.items())}
        return {"seed": seed, "closed": closed, "look_digests": looks, "orders": sent,
                "decision_digests": decisions, "book": book, "cash": pf.cash,
                "findings": list(eng.exit_findings())}
    finally:
        engmod.should_exit = real_should_exit


def sessions(tree: str | None = None, **engine_kw) -> list[dict]:
    return [run_session(s, tree=tree, **engine_kw) for s in SEEDS]


def record(tree: str | None = None, *, commit: str = "") -> str:
    """The whole recording as one stable JSON string, with where it came from."""
    return json.dumps({"recorded_on_commit": commit, "seeds": list(SEEDS),
                       "cycles": CYCLES, "sessions": sessions(tree)},
                      indent=1, sort_keys=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] != "record":
        raise SystemExit(__doc__)
    tree_arg = args[args.index("--tree") + 1] if "--tree" in args else None
    commit_arg = args[args.index("--commit") + 1] if "--commit" in args else ""
    sys.stdout.write(record(tree_arg, commit=commit_arg) + "\n")
