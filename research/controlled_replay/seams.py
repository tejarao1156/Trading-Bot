"""Per-SHA seam probe and adapters for the controlled-replay arm.

DESIGN §4.2 (`docs/audit/DESIGN-controlled-replay.md`, build plan group G2)
and §8's test list: before any replay cycle runs, the runner must confirm
every seam listed in §3 exists on the arm it just built, with the expected
shape, and install the recorded replacements on that arm's own instances
(never the class -- another arm sharing the same process must never be
touched by a seam meant for this one).

> "before any replay, the runner imports the arm and checks that every seam
> in §3 exists with the expected shape: `ChainRouter.fetch`, `ChainSelection`
> and `ChainAttempt` fields, `dashboard.chain_router`, the two bar clients,
> the quote client, `spot_rotation.sources`, `engine.fetch_news`, the
> `SourceHealth` API, `set_rates`, and the `Broker` ABC methods... A missing
> seam makes the segment INVALID, with the name of the seam. It is never
> replaced by a guess, and the socket guard makes sure a live client could
> not quietly stand in. The probe's results form the per-SHA adapter table
> in the report." (§4.2)

This module never imports `tbot`, for the same reason `replay_broker.py`
(group G3) gives for not importing it either: the harness that builds an
arm must not be pinned to either arm's tree, and 27 recorded SHAs (F11) do
not all share one `tbot` to import in the first place. Every object this
module probes or patches is handed in by the caller -- the arm runner
(group G2's other file, `arm_runner.py`), which has already imported that
arm's own tree on that arm's own `sys.path` (H7) -- and touched here only
through introspection (`hasattr` / `callable` / `inspect.signature` /
`dataclasses.fields`), the same "handed in, never imported" discipline
`replay_broker.ArmBrokerKit` already uses for the `Broker` ABC.
"""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = [
    "SEAM_NAMES",
    "InstalledSeams",
    "MissingSeamError",
    "RecordedAdapters",
    "SeamProbeResult",
    "SeamTargets",
    "build_dataclass_from_mapping",
    "install_seams",
    "probe_seams",
]


# ---------------------------------------------------------------------------
# The seam registry (§4.2's list, plus F11's Engine.tick/Application.run_once
# /build)
# ---------------------------------------------------------------------------

SEAM_NAMES: tuple[str, ...] = (
    "run_once",
    "tick",
    "build",
    "chain_router_fetch",
    "chain_selection_shape",
    "chain_attempt_shape",
    "bar_intraday_fetch",
    "bar_daily_closes",
    "quote_client_fetch",
    "spot_rotation_sources",
    "engine_fetch_news",
    "source_health_api",
    "set_rates",
    "broker_abc",
)
"""Every seam group G2's own build plan and §4.2 name. Order matches the
design's own prose order, which is also the order the per-SHA adapter table
is reported in."""


@dataclass
class SeamTargets:
    """Everything the probe/installer needs for one arm, handed in by the
    caller (`arm_runner.ArmRunner.boot`).

    Every field defaults to `None` precisely so a fake arm in a test -- or a
    real SHA export that genuinely lacks the seam -- can represent "this
    object doesn't exist here" by leaving the field unset, rather than this
    module guessing at a default that would quietly stand in for it.
    """

    app: Any = None
    """Has `.run_once(now)` (F11: `Application.run_once(now)`)."""

    engine: Any = None
    """Has `.tick(now)` and `.fetch_news(now)` (F11, §3.5)."""

    build_fn: Callable[..., Any] | None = None
    """`build(env, *, broker)` (F11)."""

    dashboard: Any = None
    """Has `.chain_router.fetch(now)` (F11: "reached through
    `dashboard.chain_router`")."""

    chain_selection_cls: type | None = None
    """`ChainSelection`, "introspecting their dataclass fields per SHA"
    (F11, §3.2)."""

    chain_attempt_cls: type | None = None
    """`ChainAttempt`, same as above."""

    bar_intraday_client: Any = None
    """`StockAnalysisIntradayClient`-shaped: has `.fetch(...)` (§3.3)."""

    bar_daily_client: Any = None
    """`StockAnalysisBarClient`-shaped: has `.closes(...)` (§3.3)."""

    quote_client: Any = None
    """Has `.fetch(...)` (§3.4)."""

    spot_rotation: Any = None
    """Has `.sources`, a list-like the harness appends a recorded reading
    to (§3.4: "A recorded source is appended to `spot_rotation.sources`")."""

    source_health: Any = None
    """Exposes some subset of `record_success` / `record_failure` /
    `critical_dead` -- "1ff0438 has only `critical_dead`, so the probe
    decides what can be answered" (§3.6)."""

    set_rates: Callable[..., Any] | None = None
    """§3.8: "The rate is injected with `set_rates` where the SHA has it,
    else left at the arm's offline fallback... a SHA with no injection
    point is listed" -- which is exactly what a `None` here, left missing
    from the probe, records."""

    broker_cls: type | None = None
    """`tbot.broker.base.Broker` (or the arm's equivalent): must define
    `submit`, `cancel`, `get_order` and `reconcile` (§3.7,
    `replay_broker.build_replay_broker`'s own docstring: "`tbot.broker.
    base.Broker` only requires `submit`, `cancel`, `get_order` and
    `reconcile`")."""


class MissingSeamError(RuntimeError):
    """§4.2: "A missing seam makes the segment INVALID, with the name of
    the seam. It is never replaced by a guess."

    Carries **every** missing seam name at once, not just the first, so a
    segment report can name all of them in one pass rather than discovering
    them one raise at a time.
    """

    def __init__(self, missing: Sequence[str]):
        self.missing: tuple[str, ...] = tuple(missing)
        super().__init__(
            "missing seam(s), segment is INVALID: " + ", ".join(self.missing)
        )


@dataclass(frozen=True)
class SeamProbeResult:
    """The result of probing every seam in :data:`SEAM_NAMES` against one
    :class:`SeamTargets`. `found` is also the per-SHA adapter table §4.2
    asks for: seam name -> a short description of the shape actually
    found (a signature, or the dataclass fields discovered)."""

    found: Mapping[str, str]
    missing: tuple[str, ...]

    @property
    def all_present(self) -> bool:
        return not self.missing

    def require(self) -> None:
        """Fail closed: raise :class:`MissingSeamError` if anything is
        missing. Callers that need to install seams call this (directly or
        through :func:`install_seams`, which always does) *before* touching
        a single attribute on the arm."""
        if self.missing:
            raise MissingSeamError(self.missing)


# ---------------------------------------------------------------------------
# Probes: each returns a short shape description, or None if the seam is
# absent or the wrong shape.
# ---------------------------------------------------------------------------


def _probe_run_once(t: SeamTargets) -> str | None:
    fn = getattr(t.app, "run_once", None) if t.app is not None else None
    if not callable(fn):
        return None
    sig = inspect.signature(fn)
    if not sig.parameters:
        return None
    return f"run_once{sig}"


def _probe_tick(t: SeamTargets) -> str | None:
    fn = getattr(t.engine, "tick", None) if t.engine is not None else None
    if not callable(fn):
        return None
    sig = inspect.signature(fn)
    if not sig.parameters:
        return None
    return f"tick{sig}"


def _probe_build(t: SeamTargets) -> str | None:
    if t.build_fn is None or not callable(t.build_fn):
        return None
    sig = inspect.signature(t.build_fn)
    params = sig.parameters
    if "env" not in params or "broker" not in params:
        return None
    broker_param = params["broker"]
    if broker_param.kind not in (
        inspect.Parameter.KEYWORD_ONLY,
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
    ):
        return None
    return f"build{sig}"


def _probe_chain_router_fetch(t: SeamTargets) -> str | None:
    router = getattr(t.dashboard, "chain_router", None) if t.dashboard is not None else None
    fn = getattr(router, "fetch", None) if router is not None else None
    if not callable(fn):
        return None
    sig = inspect.signature(fn)
    if not sig.parameters:
        return None
    return f"dashboard.chain_router.fetch{sig}"


def _probe_dataclass_shape(cls: type | None) -> str | None:
    if cls is None or not dataclasses.is_dataclass(cls):
        return None
    names = tuple(f.name for f in dataclasses.fields(cls))
    if not names:
        return None
    return "fields=" + ",".join(names)


def _probe_chain_selection_shape(t: SeamTargets) -> str | None:
    return _probe_dataclass_shape(t.chain_selection_cls)


def _probe_chain_attempt_shape(t: SeamTargets) -> str | None:
    return _probe_dataclass_shape(t.chain_attempt_cls)


def _probe_bar_intraday_fetch(t: SeamTargets) -> str | None:
    fn = getattr(t.bar_intraday_client, "fetch", None) if t.bar_intraday_client is not None else None
    if not callable(fn):
        return None
    return f"bar_intraday_client.fetch{inspect.signature(fn)}"


def _probe_bar_daily_closes(t: SeamTargets) -> str | None:
    fn = getattr(t.bar_daily_client, "closes", None) if t.bar_daily_client is not None else None
    if not callable(fn):
        return None
    return f"bar_daily_client.closes{inspect.signature(fn)}"


def _probe_quote_client_fetch(t: SeamTargets) -> str | None:
    fn = getattr(t.quote_client, "fetch", None) if t.quote_client is not None else None
    if not callable(fn):
        return None
    return f"quote_client.fetch{inspect.signature(fn)}"


def _probe_spot_rotation_sources(t: SeamTargets) -> str | None:
    sources = getattr(t.spot_rotation, "sources", None) if t.spot_rotation is not None else None
    if sources is None or not hasattr(sources, "append"):
        return None
    return f"spot_rotation.sources(len={len(sources)})"


def _probe_engine_fetch_news(t: SeamTargets) -> str | None:
    fn = getattr(t.engine, "fetch_news", None) if t.engine is not None else None
    if not callable(fn):
        return None
    return f"engine.fetch_news{inspect.signature(fn)}"


_SOURCE_HEALTH_METHODS: tuple[str, ...] = ("record_success", "record_failure", "critical_dead")


def _probe_source_health_api(t: SeamTargets) -> str | None:
    if t.source_health is None:
        return None
    present = [m for m in _SOURCE_HEALTH_METHODS if callable(getattr(t.source_health, m, None))]
    if not present:
        return None
    return "methods=" + ",".join(present)


def _probe_set_rates(t: SeamTargets) -> str | None:
    if t.set_rates is None or not callable(t.set_rates):
        return None
    return f"set_rates{inspect.signature(t.set_rates)}"


_BROKER_ABC_METHODS: tuple[str, ...] = ("submit", "cancel", "get_order", "reconcile")


def _probe_broker_abc(t: SeamTargets) -> str | None:
    if t.broker_cls is None:
        return None
    missing = [m for m in _BROKER_ABC_METHODS if not callable(getattr(t.broker_cls, m, None))]
    if missing:
        return None
    return "methods=" + ",".join(_BROKER_ABC_METHODS)


_SEAM_PROBES: dict[str, Callable[[SeamTargets], str | None]] = {
    "run_once": _probe_run_once,
    "tick": _probe_tick,
    "build": _probe_build,
    "chain_router_fetch": _probe_chain_router_fetch,
    "chain_selection_shape": _probe_chain_selection_shape,
    "chain_attempt_shape": _probe_chain_attempt_shape,
    "bar_intraday_fetch": _probe_bar_intraday_fetch,
    "bar_daily_closes": _probe_bar_daily_closes,
    "quote_client_fetch": _probe_quote_client_fetch,
    "spot_rotation_sources": _probe_spot_rotation_sources,
    "engine_fetch_news": _probe_engine_fetch_news,
    "source_health_api": _probe_source_health_api,
    "set_rates": _probe_set_rates,
    "broker_abc": _probe_broker_abc,
}


def probe_seams(targets: SeamTargets, *, required: Sequence[str] = SEAM_NAMES) -> SeamProbeResult:
    """Probe every seam in `required` (default: all of :data:`SEAM_NAMES`)
    against `targets`.

    Never raises on a missing seam itself -- that is what makes it safe to
    call for a report even on an arm the caller already knows is broken.
    :meth:`SeamProbeResult.require` (or :func:`install_seams`, which always
    calls it) is where "missing is fatal" is enforced.
    """
    found: dict[str, str] = {}
    missing: list[str] = []
    for name in required:
        probe = _SEAM_PROBES.get(name)
        if probe is None:
            raise KeyError(f"probe_seams: no probe registered for seam {name!r}")
        detail = probe(targets)
        if detail is None:
            missing.append(name)
        else:
            found[name] = detail
    return SeamProbeResult(found=found, missing=tuple(missing))


# ---------------------------------------------------------------------------
# Installers: wire a recorded replacement onto the arm's own instance.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RecordedAdapters:
    """The recorded, per-cycle replacement behaviour for every installable
    seam, for one boot segment.

    This module builds none of the recorded *content* itself -- every field
    here is a plain callable or value the caller (the arm runner, using
    `research.controlled_replay.inputs`) already built; `install_seams`
    only wires it onto the arm's own instance. A field left `None` means
    "no adapter recorded for this seam this session" (§3.8: a SHA with no
    rate-injection point) and is not a missing-seam failure -- the seam
    itself was still found present by the probe; nothing was recorded to
    replace it with is a different, non-fatal fact.
    """

    chain_fetch: Callable[..., Any] | None = None
    bar_intraday_fetch: Callable[..., Any] | None = None
    bar_daily_closes: Callable[..., Any] | None = None
    quote_fetch: Callable[..., Any] | None = None
    news_fetch: Callable[..., Any] | None = None
    spot_rotation_source: Any = None
    set_rate_value: float | None = None


InstalledSeams = tuple[str, ...]


def _install_run_once(t: SeamTargets, a: RecordedAdapters) -> None:
    # Nothing to install: `run_once` is the entry point the arm runner
    # calls directly every cycle (§4.3), never something this module
    # monkeypatches.
    pass


def _install_tick(t: SeamTargets, a: RecordedAdapters) -> None:
    # Same: `Engine.tick` runs internally, driven by the arm's own
    # `run_once`; nothing here replaces it.
    pass


def _install_build(t: SeamTargets, a: RecordedAdapters) -> None:
    # `build` already ran (by the time targets exist, the arm is built);
    # nothing to install.
    pass


def _install_chain_router_fetch(t: SeamTargets, a: RecordedAdapters) -> None:
    if a.chain_fetch is None:
        return
    t.dashboard.chain_router.fetch = a.chain_fetch


def _install_chain_selection_shape(t: SeamTargets, a: RecordedAdapters) -> None:
    pass  # a shape fact, not something installed


def _install_chain_attempt_shape(t: SeamTargets, a: RecordedAdapters) -> None:
    pass


def _install_bar_intraday_fetch(t: SeamTargets, a: RecordedAdapters) -> None:
    if a.bar_intraday_fetch is None:
        return
    t.bar_intraday_client.fetch = a.bar_intraday_fetch


def _install_bar_daily_closes(t: SeamTargets, a: RecordedAdapters) -> None:
    if a.bar_daily_closes is None:
        return
    t.bar_daily_client.closes = a.bar_daily_closes


def _install_quote_client_fetch(t: SeamTargets, a: RecordedAdapters) -> None:
    if a.quote_fetch is None:
        return
    t.quote_client.fetch = a.quote_fetch


def _install_spot_rotation_sources(t: SeamTargets, a: RecordedAdapters) -> None:
    if a.spot_rotation_source is None:
        return
    t.spot_rotation.sources.append(a.spot_rotation_source)


def _install_engine_fetch_news(t: SeamTargets, a: RecordedAdapters) -> None:
    if a.news_fetch is None:
        return
    t.engine.fetch_news = a.news_fetch


def _install_source_health_api(t: SeamTargets, a: RecordedAdapters) -> None:
    # Health events are replayed by the caller directly against whichever
    # of record_success/record_failure/critical_dead the probe found
    # (§3.6); there is no single callable here to swap in.
    pass


def _install_set_rates(t: SeamTargets, a: RecordedAdapters) -> None:
    if a.set_rate_value is None:
        return
    t.set_rates(a.set_rate_value)


def _install_broker_abc(t: SeamTargets, a: RecordedAdapters) -> None:
    # The ReplayBroker is already built by `replay_broker.build_replay_broker`
    # and handed to `build()`; nothing to install here.
    pass


_SEAM_INSTALLERS: dict[str, Callable[[SeamTargets, RecordedAdapters], None]] = {
    "run_once": _install_run_once,
    "tick": _install_tick,
    "build": _install_build,
    "chain_router_fetch": _install_chain_router_fetch,
    "chain_selection_shape": _install_chain_selection_shape,
    "chain_attempt_shape": _install_chain_attempt_shape,
    "bar_intraday_fetch": _install_bar_intraday_fetch,
    "bar_daily_closes": _install_bar_daily_closes,
    "quote_client_fetch": _install_quote_client_fetch,
    "spot_rotation_sources": _install_spot_rotation_sources,
    "engine_fetch_news": _install_engine_fetch_news,
    "source_health_api": _install_source_health_api,
    "set_rates": _install_set_rates,
    "broker_abc": _install_broker_abc,
}


def install_seams(
    targets: SeamTargets,
    adapters: RecordedAdapters,
    *,
    probe: SeamProbeResult | None = None,
    required: Sequence[str] = SEAM_NAMES,
) -> InstalledSeams:
    """Fail closed, then wire every recorded adapter onto the arm's own
    instance.

    §4.2: "A missing seam makes the segment INVALID... It is never replaced
    by a guess." The probe (`probe`, or a fresh one built here if omitted)
    is checked *before* a single attribute is touched, so a partially-wired
    arm -- some seams replaced, one left live because the harness gave up
    partway through -- can never happen: either every required seam is
    confirmed present and installation proceeds for all of them, or nothing
    is installed at all and the caller sees exactly which seam(s) were
    missing (`MissingSeamError.missing`).

    Returns the names of every seam processed (§4.2's per-SHA adapter
    table), whether or not `adapters` actually supplied a replacement for
    it -- "processed" and "had a value to install" are different facts;
    see `RecordedAdapters`.
    """
    if probe is None:
        probe = probe_seams(targets, required=required)
    probe.require()

    installed: list[str] = []
    for name in required:
        _SEAM_INSTALLERS[name](targets, adapters)
        installed.append(name)
    return tuple(installed)


# ---------------------------------------------------------------------------
# Shared helper: reconstructing a recorded row as the arm's own dataclass.
# ---------------------------------------------------------------------------


def build_dataclass_from_mapping(cls: type, mapping: Mapping[str, Any]) -> Any:
    """§3.2 / F11: "built by introspecting their dataclass fields per SHA."

    Constructs an instance of `cls` (expected to be a dataclass, such as one
    SHA's own `ChainSelection` or `ChainAttempt`) using only the keys of
    `mapping` that the class actually declares as fields -- never inventing
    a field the mapping lacks, and never silently dropping one the class
    requires without a default (a genuinely missing required field raises
    `TypeError` from `cls(**kwargs)` itself, exactly as calling the class
    directly would).
    """
    if not dataclasses.is_dataclass(cls):
        raise TypeError(f"build_dataclass_from_mapping: {cls!r} is not a dataclass")
    names = {f.name for f in dataclasses.fields(cls)}
    kwargs = {k: v for k, v in mapping.items() if k in names}
    return cls(**kwargs)
