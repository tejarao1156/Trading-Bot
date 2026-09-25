"""Group G2 (§8) of docs/audit/DESIGN-controlled-replay.md: the arm process
and runner, `research/controlled_replay/arm_runner.py`.

Covers §4.2 (`ArmRunner.boot`), §4.3 (freezing the clock, H8's future-data
check at the arm end) and §4.4 (the monotonic/perf_counter budget clock).

Small fake arms only -- no real `tbot` import, no subprocess, no pipe, no
live ledger or log (exactly what CR-2a's isolation tests already do, and
what DESIGN §8 requires of every test in this group: "Tests use fixtures
and small fake arms; they never read the live ledger, the live log or
`~/.trading-bot/replay_captures`, and never create git worktrees inside the
repo").
"""

from __future__ import annotations

import datetime as dt
import time
from zoneinfo import ZoneInfo

import pytest

from research.controlled_replay import arm_runner as m
from research.controlled_replay import isolation, seams

ET = ZoneInfo("America/New_York")


def _at(hour: int, minute: int, second: int = 0, day: int = 21) -> dt.datetime:
    return dt.datetime(2026, 9, day, hour, minute, second, tzinfo=ET)


# =============================================================================
# test_the_arm_decided_on_the_wall_clock_not_the_replay_clock
# =============================================================================
def test_the_arm_decided_on_the_wall_clock_not_the_replay_clock():
    """§3.1/§4.3: "Every wall-clock read... is frozen to `at`... for the
    whole cycle."

    F16 lists about ten places the live decision path reads the wall clock
    directly instead of threading the cycle's own `now` through
    (`get_regime`, `get_marks`, `publish_view`, `compute/regime.py`, ...).
    The mistake this guards against: `run_cycle` calling the arm's
    `run_once(at)` *without* first freezing the clock. Every explicit
    `now` argument would still be `at` (nothing wrong would be visible
    there), but any code path underneath that calls `datetime.now()`
    directly -- exactly the F16 shape -- would silently see real wall time
    instead of the replayed instant.
    """
    seen: dict[str, dt.datetime] = {}

    class FakeApp:
        def run_once(self, now):
            # Deliberately ignores the `now` argument, the way F16's call
            # sites do -- this is the regression surface, not a mistake in
            # the fake.
            seen["observed"] = dt.datetime.now(dt.UTC)
            return {"now_argument": now}

    at = _at(14, 30, 7)
    runner = m.ArmRunner(app=FakeApp())
    result = runner.run_cycle(at)

    assert result.result == {"now_argument": at}
    assert seen["observed"] == at
    # Also not just "close to" `at` -- must be the identical instant to the
    # microsecond freezegun freezes to, not a coincidental near-match.
    assert seen["observed"] - at == dt.timedelta(0)


def test_the_arm_decided_on_the_wall_clock_not_the_replay_clock_rejects_a_naive_instant():
    """`run_cycle` must refuse a naive `at` rather than silently assuming a
    zone (CLAUDE.md: "a naive datetime is an error, not a default-to-UTC").
    """
    class FakeApp:
        def run_once(self, now):
            return now

    runner = m.ArmRunner(app=FakeApp())
    naive = dt.datetime(2026, 9, 21, 14, 30)
    with pytest.raises(isolation.NaiveReplayClock):
        runner.run_cycle(naive)


# =============================================================================
# test_the_monotonic_budget_diverged_silently
# =============================================================================
def test_the_monotonic_budget_diverged_silently():
    """§4.4: without intervention "the ingest budget..., the cycle
    deadline... and the discovery floor... would never bind" in a replay,
    because nothing actually takes wall time. Where a recorded duration
    (e.g. an INGEST_SLOW detail's "the chain took 21.3s") is credited, it
    must advance *both* `time.monotonic()` and `time.perf_counter()`
    identically -- a budget stage can read either one.

    The mistake: patching only one of the two clocks (or patching them with
    two independently-advancing offsets). A stage that happens to read the
    unpatched (or differently-advanced) clock would then see an elapsed
    time that silently disagrees with its sibling -- no exception, no log
    line, just two budgets that quietly stopped agreeing about how long the
    cycle took.
    """
    observed: dict[str, float] = {}

    clock = m.MonotonicHarnessClock()

    class FakeApp:
        def run_once(self, now):
            start_mono = time.monotonic()
            start_perf = time.perf_counter()
            # Stands in for the recorded `ChainRouter.fetch` adapter
            # crediting the chain's recorded fetch duration (§4.4: "the
            # served `ChainRouter.fetch` advances the harness clock by
            # that duration").
            clock.advance(21.3)
            observed["monotonic_elapsed"] = time.monotonic() - start_mono
            observed["perf_counter_elapsed"] = time.perf_counter() - start_perf
            return None

    runner = m.ArmRunner(app=FakeApp(), harness_clock=clock)
    runner.run_cycle(_at(9, 30))

    assert observed["monotonic_elapsed"] == pytest.approx(21.3)
    assert observed["perf_counter_elapsed"] == pytest.approx(21.3)
    # The invariant the mistake breaks silently: both budgets must see
    # *exactly* the same elapsed time, not merely each be individually
    # plausible.
    assert observed["monotonic_elapsed"] == observed["perf_counter_elapsed"]


def test_the_monotonic_budget_diverged_silently_resets_between_cycles():
    """Each cycle gets its own budget: an advance credited in one cycle
    must not leak into the next one's elapsed reading, as reported in
    `CycleResult.monotonic_elapsed_s` (the §6.1 JSONL field a validation
    or report stage would actually read).

    The mistake: `MonotonicHarnessClock.__enter__` failing to reset
    `self._offset` back to 0.0 at the start of each cycle. A same-cycle
    `time.monotonic() - start` delta (what this test used to measure) is
    invariant to any constant carried-over offset -- both readings are
    taken *inside* the same `with self.harness_clock:` block, so a leaked
    offset shifts both equally and cancels out of the subtraction. Only
    `CycleResult.monotonic_elapsed_s`, which is `self.harness_clock.elapsed_s`
    read fresh at the end of each cycle, actually shows a carried-over
    offset: with the reset removed, the second cycle's advance(5.0) lands
    on top of the first cycle's un-reset 5.0, reading 10.0 instead of 5.0.
    """
    clock = m.MonotonicHarnessClock()

    class FakeApp:
        def run_once(self, now):
            clock.advance(5.0)
            return None

    runner = m.ArmRunner(app=FakeApp(), harness_clock=clock)
    result1 = runner.run_cycle(_at(9, 30))
    result2 = runner.run_cycle(_at(9, 31))

    assert result1.monotonic_elapsed_s == pytest.approx(5.0)
    assert result2.monotonic_elapsed_s == pytest.approx(5.0)


def test_a_sleep_on_the_frozen_decision_path_voids_the_cycle_instead_of_waiting(monkeypatch):
    """§4.3: "`time.sleep` advances the harness clock and is counted. It
    must be 0 on the decision path." A `time.sleep` call reached during a
    cycle means a live, un-replaced code path was hit (F16: "blocking
    sleeps in `data/fetch.py`"); this must never actually pause the replay
    (which would burn real wall time for nothing) and must never be
    swallowed silently either.

    Spies on the *real* `time.sleep` (the one `MonotonicHarnessClock`
    saves and restores as `_originals["sleep"]`, never calling through to
    it) rather than measuring wall time directly -- a wall-clock assertion
    here would be flaky under the load this machine's other concurrent
    test runs put on the scheduler, and flaky is not the same claim as
    "never actually slept".
    """
    real_sleep_calls: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: real_sleep_calls.append(s))

    class FakeApp:
        def run_once(self, now):
            time.sleep(0.01)
            return None

    runner = m.ArmRunner(app=FakeApp())
    with pytest.raises(m.SleepOnDecisionPath):
        runner.run_cycle(_at(9, 30))

    # The harness's own bookkeeping saw it (and would report it as a
    # nonzero `sleeps` count in §6.1's JSONL line, if the cycle hadn't
    # voided outright)...
    assert runner.harness_clock.sleep_count == 1
    assert runner.harness_clock.sleep_total_s == pytest.approx(0.01)
    # ...but the *real* `time.sleep` this test spied on was never reached.
    assert real_sleep_calls == []


# =============================================================================
# §4.3 / H8: no future data reaches the arm
# =============================================================================
def test_an_arm_process_held_data_from_after_its_clock():
    """§4.3: "The runner rejects any item with `visible_at > at`; that is
    the H8 check at the arm end." Proven here at the `run_cycle` boundary
    specifically (isolation.py's own test proves the underlying primitive;
    this proves `arm_runner` actually calls it before `run_once`)."""
    class FakeApp:
        def run_once(self, now):
            raise AssertionError("run_once must never be reached with future data")

    runner = m.ArmRunner(app=FakeApp())
    at = _at(9, 30)
    future_item = {"visible_at": _at(9, 31), "payload": "a document from the future"}
    with pytest.raises(isolation.FutureDataHeld):
        runner.run_cycle(at, inputs=[future_item])


def test_run_cycle_accepts_data_visible_exactly_at_the_cycle_instant():
    class FakeApp:
        def run_once(self, now):
            return "ok"

    runner = m.ArmRunner(app=FakeApp())
    at = _at(9, 30)
    result = runner.run_cycle(at, inputs=[{"visible_at": at}])
    assert result.result == "ok"


# =============================================================================
# ArmRunner.boot / test_a_missing_seam_was_replaced_by_a_live_client
# (the arm_runner-level half: seams.py's own tests prove the probe/install
# primitives fail closed; this proves `ArmRunner.boot` actually calls them
# before an arm is ever considered ready to run a cycle.)
# =============================================================================
class _FakeRouter:
    def __init__(self):
        self.fetch = self._live_fetch

    def _live_fetch(self, now):
        raise AssertionError("the live (unreplaced) chain fetch must never be called")


class _FakeDashboard:
    def __init__(self, router):
        self.chain_router = router


class _FakeApp:
    def __init__(self):
        self.ran_with: list[dt.datetime] = []
        # §3.2: "reached through `dashboard.chain_router`" -- the app
        # itself owns the dashboard `extract_targets` is handed, so an
        # instance-level seam install on `targets.dashboard.chain_router`
        # is visible through this same object, exactly as it would be on
        # a real built `app.dashboard`.
        self.dashboard = _FakeDashboard(router=_FakeRouter())

    def run_once(self, now):
        self.ran_with.append(now)
        # If `boot` failed to replace the live router's fetch with the
        # recorded adapter, this reaches `_FakeRouter._live_fetch` and
        # raises -- the regression surface
        # `test_boot_builds_frozen_at_the_boot_instant_and_installs_the_recorded_chain_fetch`
        # guards.
        selection = self.dashboard.chain_router.fetch(now)
        return {"chain_selection": selection}


class _FakeEngine:
    def tick(self, now):
        return None

    def fetch_news(self, now):
        return []


def _working_build_fn(*, env, broker):
    return _FakeApp()


def _extract_complete_targets(app) -> seams.SeamTargets:
    import dataclasses as dc

    return seams.SeamTargets(
        app=app,
        engine=_FakeEngine(),
        dashboard=app.dashboard,
        chain_selection_cls=dc.make_dataclass("ChainSelection", [("occ", str)]),
        chain_attempt_cls=dc.make_dataclass("ChainAttempt", [("source", str)]),
        bar_intraday_client=type("Bars", (), {"fetch": lambda self, **kw: []})(),
        bar_daily_client=type("Bars", (), {"closes": lambda self, **kw: []})(),
        quote_client=type("Quote", (), {"fetch": lambda self, **kw: None})(),
        spot_rotation=type("Rotation", (), {"sources": []})(),
        source_health=type("Health", (), {"record_success": lambda self, *a, **kw: None})(),
        set_rates=lambda rate: None,
        broker_cls=type(
            "Broker",
            (),
            {
                "submit": lambda self, *a, **kw: None,
                "cancel": lambda self, *a, **kw: None,
                "get_order": lambda self, *a, **kw: None,
                "reconcile": lambda self, *a, **kw: None,
            },
        ),
    )


def test_boot_builds_frozen_at_the_boot_instant_and_installs_the_recorded_chain_fetch():
    """§4.2/§3.2: `boot` must install the recorded `chain_fetch` adapter
    onto the arm's own `dashboard.chain_router` before the arm is ever
    considered ready to run a cycle.

    The mistake this guards against: `ArmRunner.boot` building the app and
    probing seams, but never actually calling `seams.install_seams(...)`.
    `_FakeApp.run_once` (like the real `run_once`, per §3.2) reaches
    through `self.dashboard.chain_router.fetch(now)` -- if `boot` skipped
    installing the seam, that call would still be `_FakeRouter._live_fetch`,
    which raises `AssertionError`, rather than the recorded adapter this
    test supplies.
    """
    at = _at(6, 0, 16)
    runner = m.ArmRunner.boot(
        at=at,
        env={},
        build_fn=_working_build_fn,
        broker=object(),
        extract_targets=_extract_complete_targets,
        adapters=seams.RecordedAdapters(chain_fetch=lambda now: "recorded-selection"),
    )
    assert isinstance(runner, m.ArmRunner)

    # the live router's own fetch would raise (see `_FakeRouter._live_fetch`)
    # if `boot` had failed to replace it -- proving the recorded adapter,
    # not a live client, answers.
    result = runner.run_cycle(at)
    assert result.result == {"chain_selection": "recorded-selection"}


def test_a_missing_seam_was_replaced_by_a_live_client_at_boot():
    """The `ArmRunner.boot`-level half of the same guard `seams.py`'s own
    test proves at the probe/install level: an arm whose dashboard has no
    `chain_router` at all must make `boot` raise `MissingSeamError`, never
    quietly build an `ArmRunner` around an app whose original (live)
    `dashboard.chain_router` -- if it had one -- was left untouched.
    """
    def extract_missing_router(app: object) -> seams.SeamTargets:
        targets = _extract_complete_targets(app)
        return dataclasses_replace_dashboard(targets)

    def dataclasses_replace_dashboard(targets: seams.SeamTargets) -> seams.SeamTargets:
        import dataclasses as dc

        return dc.replace(targets, dashboard=_FakeDashboard(router=None))

    with pytest.raises(seams.MissingSeamError) as exc_info:
        m.ArmRunner.boot(
            at=_at(6, 0, 16),
            env={},
            build_fn=_working_build_fn,
            broker=object(),
            extract_targets=extract_missing_router,
            adapters=seams.RecordedAdapters(chain_fetch=lambda now: "recorded"),
        )
    assert "chain_router_fetch" in exc_info.value.missing


def test_boot_rejects_a_build_fn_with_the_wrong_signature():
    def wrong_build_fn(env):  # missing the required keyword-only `broker`
        return _FakeApp()

    with pytest.raises(seams.MissingSeamError) as exc_info:
        m.ArmRunner.boot(
            at=_at(6, 0, 16),
            env={},
            build_fn=wrong_build_fn,
            broker=object(),
            extract_targets=_extract_complete_targets,
            adapters=seams.RecordedAdapters(),
        )
    assert exc_info.value.missing == ("build",)
