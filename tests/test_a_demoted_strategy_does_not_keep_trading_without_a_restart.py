"""TIER-PROMOTION-LIVE (8 Nov 2026; audit 2026-11-07 section 3.1), named after the mistake:

`Engine.promoted_strategies` used to read only `self.config`, which is a boot-time snapshot
(`app.build` applies the settings-table overlay exactly once, before an `Engine` is ever
constructed). A demotion written to the settings table while the process was already running
had no effect until the next restart. `Engine.refresh_promoted_strategies` closes that gap: a
live hook the property prefers over `self.config` whenever it is present and answers.

These tests exercise the property and the entry gate directly, not the real settings table --
the hook contract is "a callable returning the fresh tier dict", and `app.build`'s own wiring of
that callable (re-running `settings.load` + `apply_overlay`) is a thin, untestable-in-isolation
closure over machinery (`ConfigTable`, Postgres/local-cache fallback) already covered by its own
tests elsewhere.
"""
import datetime as dt

from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.learning.tier_promotion import promoted_strategies as _tiers_of
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
CFG = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0}

# `opening_drive` is shadow-tier by DEFAULT in this repo today (the 6 Nov tier-promotion gate),
# so the boot-time snapshot used here explicitly PROMOTES it first -- `cfg["opening_drive_mode"]
# = "act"` -- to represent "a human promoted this strategy earlier, then later demoted it
# through the settings table while the process kept running." That is the exact sequence this
# feature is for; relying on the strategy's current default would prove nothing.
PROMOTED_CFG = {**CFG, "opening_drive_mode": "act"}


def ladder_at(now: dt.datetime) -> CapabilityLadder:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(reg)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


def snapshot_of(*quotes, at: dt.datetime = OPEN) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at, spot=372.80,
                         quotes=list(quotes))


def engine_for(pf: Portfolio, snap: ChainSnapshot, *, now: dt.datetime = OPEN,
               config: dict | None = None, **kw) -> Engine:
    defaults = dict(
        ladder=ladder_at(now), portfolio=pf, broker=SimulatedBroker(clock=now),
        config=config if config is not None else CFG,
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
        propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False,
    )
    defaults.update(kw)
    return Engine(**defaults)


def _opening_drive_candidate(q):
    def propose(_snap, _clusters, _result):
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
            meta={"strategy": "opening_drive"},
        )]
    return propose


def test_a_live_demotion_blocks_the_next_order_without_a_restart():
    """`self.config["opening_drive_mode"]` is still "act" (the boot-time value, unchanged) --
    exactly the state a long-running process is in right after an operator demotes a strategy
    through the settings table but before anyone restarts it. `refresh_promoted_strategies`
    answers "shadow" for it anyway, simulating a fresh settings-table read. The order must be
    blocked NOW, off the live hook, not at the next restart.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=OPEN)
    pf = Portfolio(starting_cash=2000.0)

    cfg = dict(PROMOTED_CFG)
    assert _tiers_of(cfg)["opening_drive"] == "paper", (
        "fixture precondition: the boot-time config must still say this strategy is promoted")

    fresh_demoted = {**_tiers_of(cfg), "opening_drive": "shadow"}
    eng = engine_for(pf, snap, now=OPEN, config=cfg,
                     propose=_opening_drive_candidate(q),
                     refresh_promoted_strategies=lambda: dict(fresh_demoted))

    assert eng.promoted_strategies == fresh_demoted, (
        "the live hook's answer must win over the boot-time config snapshot")

    result = eng.tick(OPEN)

    assert not result.orders, (
        "a strategy demoted through the live settings-table re-read must not have its next "
        "candidate submitted, even though the boot-time config snapshot still says promoted")
    assert not pf.open_positions
    assert result.priced_candidates, (
        "a shadow-tier candidate must still be priced and risk-evaluated, same as the "
        "boot-time tier gate already guarantees")


def test_no_hook_behaves_exactly_as_the_boot_time_snapshot_did_before():
    """`refresh_promoted_strategies=None` (the default, and every construction that does not
    name it -- every test, the lab, a replay) must be byte-for-byte the pre-existing behaviour:
    `promoted_strategies` falls back to `self.config` exactly as it always did.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=OPEN)
    pf = Portfolio(starting_cash=2000.0)

    cfg = {**CFG, "opening_drive_mode": "shadow"}
    eng = engine_for(pf, snap, now=OPEN, config=cfg, propose=_opening_drive_candidate(q))

    assert eng.refresh_promoted_strategies is None
    result = eng.tick(OPEN)

    assert not result.orders, "the boot-time config's own demotion must still be honoured"


def test_a_raising_hook_falls_back_to_the_boot_time_snapshot_instead_of_crashing_the_cycle():
    """A live settings-table read can fail (a dropped connection, an unreachable mirror). The
    cycle must not die for it -- the same "never raises into the engine" contract every other
    optional Engine hook (`macd_rsi_exit`, `exit_requote`, ...) already carries. Falling back to
    the boot-time snapshot is not silently wrong here: it is exactly what the property did
    before this feature existed.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=OPEN)
    pf = Portfolio(starting_cash=2000.0)

    cfg = {**CFG, "opening_drive_mode": "shadow"}

    def _broken_refresh():
        raise RuntimeError("settings table unreachable")

    eng = engine_for(pf, snap, now=OPEN, config=cfg, propose=_opening_drive_candidate(q),
                     refresh_promoted_strategies=_broken_refresh)

    # Must not raise, and must fall back to the boot-time config's own demotion.
    tiers = eng.promoted_strategies
    assert tiers.get("opening_drive") == "shadow"

    result = eng.tick(OPEN)
    assert not result.orders


def test_an_empty_fresh_answer_falls_back_to_the_boot_time_snapshot():
    """An empty dict is not "every strategy promoted" -- it is "no fresh answer", so it must
    fall back to the boot-time snapshot, the same as `None` or a raise.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=OPEN)
    pf = Portfolio(starting_cash=2000.0)

    cfg = {**CFG, "opening_drive_mode": "shadow"}
    eng = engine_for(pf, snap, now=OPEN, config=cfg, propose=_opening_drive_candidate(q),
                     refresh_promoted_strategies=lambda: {})

    tiers = eng.promoted_strategies
    assert tiers.get("opening_drive") == "shadow", (
        "an empty dict from the hook must not be read as the real tiers; it must fall back")

    result = eng.tick(OPEN)
    assert not result.orders


def test_mutation_removing_the_hook_preference_would_miss_a_live_demotion(monkeypatch):
    """The mutation performed for real: force `promoted_strategies` to ignore the hook and read
    only `self.config`, simulating the defect this feature fixes. Confirm the first test above
    is sensitive to exactly that defect and not vacuously true.
    """
    q = quote(bid=1.39, ask=1.41, last=1.40)
    snap = snapshot_of(q, at=OPEN)
    pf = Portfolio(starting_cash=2000.0)

    cfg = dict(PROMOTED_CFG)
    fresh_demoted = {**_tiers_of(cfg), "opening_drive": "shadow"}
    eng = engine_for(pf, snap, now=OPEN, config=cfg,
                     propose=_opening_drive_candidate(q),
                     refresh_promoted_strategies=lambda: dict(fresh_demoted))

    monkeypatch.setattr(
        type(eng), "promoted_strategies",
        property(lambda self: _tiers_of(self.config)))

    result = eng.tick(OPEN)

    assert result.orders, (
        "the mutation did not reproduce the defect this feature fixes: with the live hook "
        "ignored, the boot-time config (still promoted) let the order through")
    assert pf.open_positions
