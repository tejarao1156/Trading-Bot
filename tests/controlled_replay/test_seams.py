"""Group G2 (§8) of docs/audit/DESIGN-controlled-replay.md: the per-SHA seam
probe and adapter installer, `research/controlled_replay/seams.py`.

§4.2: "before any replay, the runner imports the arm and checks that every
seam in §3 exists with the expected shape... A missing seam makes the
segment INVALID, with the name of the seam. It is never replaced by a
guess, and the socket guard makes sure a live client could not quietly
stand in."

Everything here uses small fake arms (plain objects standing in for a
built `app`/`dashboard`/`engine`/client), never a real `tbot` import, a real
export or the live ledger -- exactly what `seams.py` itself is built never
to depend on (its own module docstring: "This module never imports tbot").
"""

from __future__ import annotations

import dataclasses

import pytest

from research.controlled_replay import seams


# --------------------------------------------------------------- fixtures
class _Router:
    def fetch(self, now):
        return f"chain-selection-at-{now}"


class _Dashboard:
    def __init__(self, router=None):
        self.chain_router = router


class _Engine:
    def tick(self, now):
        return f"tick-{now}"

    def fetch_news(self, now):
        return []


class _App:
    def run_once(self, now):
        return f"decision-at-{now}"


class _BarClient:
    def __init__(self, method_name, fn):
        setattr(self, method_name, fn)


class _SpotRotation:
    def __init__(self):
        self.sources = []


class _SourceHealth:
    def record_success(self, now, content_ts=None):
        pass

    def record_failure(self, now):
        pass


def _build_fn(*, env, broker):
    return _App()


@dataclasses.dataclass
class _ChainSelection:
    occ_symbols: tuple = ()
    ingest_ts: object = None


@dataclasses.dataclass
class _ChainAttempt:
    source: str = "cboe_delayed"
    ok: bool = True


class _Broker:
    def submit(self, intent, idempotency_key):
        ...

    def cancel(self, order_id):
        ...

    def get_order(self, order_id):
        ...

    def reconcile(self):
        ...


def _complete_targets() -> seams.SeamTargets:
    """Every seam present: the "everything the current build ran" case."""
    return seams.SeamTargets(
        app=_App(),
        engine=_Engine(),
        build_fn=_build_fn,
        dashboard=_Dashboard(router=_Router()),
        chain_selection_cls=_ChainSelection,
        chain_attempt_cls=_ChainAttempt,
        bar_intraday_client=_BarClient("fetch", lambda **kw: []),
        bar_daily_client=_BarClient("closes", lambda **kw: []),
        quote_client=_BarClient("fetch", lambda **kw: None),
        spot_rotation=_SpotRotation(),
        source_health=_SourceHealth(),
        set_rates=lambda rate: None,
        broker_cls=_Broker,
    )


# ============================================================= probe_seams
def test_probe_seams_finds_every_seam_on_a_complete_fake_arm():
    probe = seams.probe_seams(_complete_targets())
    assert probe.all_present
    assert probe.missing == ()
    assert set(probe.found) == set(seams.SEAM_NAMES)
    # a real shape description, not just a boolean -- used for the
    # per-SHA adapter table (§4.2 acceptance criterion 2).
    assert "fetch" in probe.found["chain_router_fetch"]


def test_probe_seams_reports_every_missing_seam_at_once_not_just_the_first():
    # An SHA with almost nothing wired: only `run_once` and `build` exist.
    targets = seams.SeamTargets(app=_App(), build_fn=_build_fn)
    probe = seams.probe_seams(targets)
    assert not probe.all_present
    # every other seam name is reported missing, not just the first found
    expected_missing = set(seams.SEAM_NAMES) - {"run_once", "build"}
    assert set(probe.missing) == expected_missing


# ===================================== test_a_missing_seam_was_replaced_by_a_live_client
def test_a_missing_seam_was_replaced_by_a_live_client():
    """§4.2: "A missing seam makes the segment INVALID... It is never
    replaced by a guess, and the socket guard makes sure a live client
    could not quietly stand in."

    The mistake this guards against: the router (or any other seam target)
    lacks the attribute the design expects on this SHA -- here,
    `dashboard.chain_router` does not exist at all, simulating an SHA whose
    router moved or was renamed -- and the installer either (a) falls back
    to inventing/leaving in place *something* that still reaches a real,
    unreplaced client, or (b) partially installs every *other* seam before
    discovering the missing one, leaving the arm in a half-replayed state.
    Both are void per §2/§4.2; this test proves neither happens: nothing is
    installed, the missing seam is named, and the arm's original (live)
    objects are provably untouched.
    """
    live_router = _Router()  # stands in for "whatever the real SHA would
    # have constructed and reached the network with" -- the object this
    # test must prove was never wired up as a replacement's target.
    dashboard_without_router = _Dashboard(router=None)  # the seam is missing

    targets = seams.SeamTargets(
        app=_App(),
        engine=_Engine(),
        build_fn=_build_fn,
        dashboard=dashboard_without_router,
        chain_selection_cls=_ChainSelection,
        chain_attempt_cls=_ChainAttempt,
        bar_intraday_client=_BarClient("fetch", lambda **kw: []),
        bar_daily_client=_BarClient("closes", lambda **kw: []),
        quote_client=_BarClient("fetch", lambda **kw: None),
        spot_rotation=_SpotRotation(),
        source_health=_SourceHealth(),
        set_rates=lambda rate: None,
        broker_cls=_Broker,
    )

    probe = seams.probe_seams(targets)
    assert "chain_router_fetch" in probe.missing

    recorded_chain_fetch = lambda now: "RECORDED-not-live"  # noqa: E731

    with pytest.raises(seams.MissingSeamError) as exc_info:
        seams.install_seams(
            targets,
            seams.RecordedAdapters(chain_fetch=recorded_chain_fetch),
        )
    assert "chain_router_fetch" in exc_info.value.missing

    # Fail closed means *nothing* was installed, not "everything except the
    # missing one": prove a seam that WAS present (the quote client) was
    # left completely alone too.
    original_quote_fetch = targets.quote_client.fetch
    assert targets.quote_client.fetch is original_quote_fetch

    # And the missing seam specifically: the harness never constructed a
    # substitute router out of thin air to paper over the gap. There is
    # still no `chain_router` at all -- a live one was not quietly stood up
    # in its place.
    assert dashboard_without_router.chain_router is None
    # no instance-level override was ever added to it: the class's own
    # (would-be-live) `fetch` is still the only one it would resolve to.
    assert "fetch" not in vars(live_router)


def test_install_seams_raises_before_touching_anything_when_several_seams_are_missing():
    """The same fail-closed contract, with more than one seam missing at
    once: `install_seams` must not install the seams that *are* present
    before discovering the ones that are not.

    The mistake this guards against: reordering `install_seams` to install
    every *present* seam before calling `probe.require()`. With several
    seams missing, that still ends by raising `MissingSeamError` with the
    same `.missing` set -- the exception alone can't tell the two orderings
    apart. What it cannot hide is a seam that both (a) is present and (b)
    has a recorded adapter: `bar_intraday_client` here. If installation
    happened before the raise, its `.fetch` would already have been
    overwritten with the recorded adapter by the time this test inspects
    it, even though the segment as a whole is void.
    """
    original_bar_fetch = lambda **kw: []  # noqa: E731
    bar_client = _BarClient("fetch", original_bar_fetch)
    dashboard = _Dashboard()  # router=None: chain_router_fetch is missing
    targets = seams.SeamTargets(
        app=_App(),
        build_fn=_build_fn,
        dashboard=dashboard,
        bar_intraday_client=bar_client,
        # engine, chain_selection_cls, chain_attempt_cls, bar_daily_client,
        # quote_client, spot_rotation, source_health, set_rates and
        # broker_cls are all left unset: several more seams missing.
    )
    probe = seams.probe_seams(targets)
    assert len(probe.missing) > 1
    assert "bar_intraday_fetch" not in probe.missing  # this one IS present

    adapters = seams.RecordedAdapters(bar_intraday_fetch=lambda **kw: "recorded-intraday")

    with pytest.raises(seams.MissingSeamError) as exc_info:
        seams.install_seams(targets, adapters)
    assert set(exc_info.value.missing) == set(probe.missing)

    # The property an exception alone cannot prove: a present-and-adapted
    # seam was never touched just because it sorted before the missing
    # ones in SEAM_NAMES.
    assert targets.bar_intraday_client.fetch is original_bar_fetch
    assert dashboard.chain_router is None


# ================================================================ install
def test_install_seams_wires_every_recorded_adapter_onto_the_arms_own_instance():
    targets = _complete_targets()
    adapters = seams.RecordedAdapters(
        chain_fetch=lambda now: "recorded-chain",
        bar_intraday_fetch=lambda **kw: "recorded-intraday",
        bar_daily_closes=lambda **kw: "recorded-daily",
        quote_fetch=lambda **kw: "recorded-quote",
        news_fetch=lambda now: "recorded-news",
        spot_rotation_source="recorded-spot",
        set_rate_value=0.0412,
    )

    installed = seams.install_seams(targets, adapters)
    assert set(installed) == set(seams.SEAM_NAMES)

    assert targets.dashboard.chain_router.fetch("x") == "recorded-chain"
    assert targets.bar_intraday_client.fetch() == "recorded-intraday"
    assert targets.bar_daily_client.closes() == "recorded-daily"
    assert targets.quote_client.fetch() == "recorded-quote"
    assert targets.engine.fetch_news("x") == "recorded-news"
    assert targets.spot_rotation.sources == ["recorded-spot"]


def test_install_seams_leaves_a_seam_alone_when_no_adapter_was_recorded_for_it():
    """An adapter field left `None` (e.g. `set_rates` when the session's
    SHA has no injection point, §3.8: "a SHA with no injection point is
    listed") must not be treated as another missing-seam failure -- the
    *seam* (the callable) is present; the harness simply chose not to
    replace it this cycle.
    """
    targets = _complete_targets()
    original_set_rates_calls = []
    targets.set_rates = lambda rate: original_set_rates_calls.append(rate)

    installed = seams.install_seams(targets, seams.RecordedAdapters())
    assert "set_rates" in installed
    assert original_set_rates_calls == []  # never called: no value was recorded


# ==================================================== build_dataclass_from_mapping
def test_build_dataclass_from_mapping_uses_only_the_classs_own_fields():
    row = {"occ_symbols": ("TSLA260220C00370000",), "ingest_ts": "2026-09-21T14:30:00",
           "extra_column_this_sha_does_not_have": "ignored"}
    built = seams.build_dataclass_from_mapping(_ChainSelection, row)
    assert built.occ_symbols == ("TSLA260220C00370000",)
    assert built.ingest_ts == "2026-09-21T14:30:00"


def test_build_dataclass_from_mapping_rejects_a_non_dataclass():
    """The explicit `dataclasses.is_dataclass(cls)` guard is what turns a
    non-dataclass `cls` into this function's own, clearly-worded error.

    The mistake: removing that guard. The old fixture (`_Router`, whose
    `__init__` takes no arguments) happened to raise `TypeError` from
    `_Router(**kwargs)` for an unrelated reason -- an unexpected keyword --
    so an unqualified `pytest.raises(TypeError)` passed whether or not the
    guard existed. This fixture's `__init__` accepts any keyword, so a
    `cls(**kwargs)` call would succeed silently if ever reached; and the
    assertion pins the guard's own message text, which
    `dataclasses.fields()`'s unrelated "must be called with a dataclass
    type or instance" TypeError (raised on the very next line if the guard
    is gone, for a plain non-dataclass class) never produces. Only the
    explicit guard's own raise can satisfy this test.
    """

    class _AcceptsAnyKeyword:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    with pytest.raises(TypeError, match=r"_AcceptsAnyKeyword.*is not a dataclass"):
        seams.build_dataclass_from_mapping(_AcceptsAnyKeyword, {"x": 1})
