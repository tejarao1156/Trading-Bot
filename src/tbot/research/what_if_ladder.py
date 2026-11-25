"""SKELETON (tests first): the public names of the what-if re-grade; every function raises until it is built."""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

GRADER_VERSION = "wl1"
CONTROL_VERSION = "wl0"
LONG_TERM_LADDER = "long_term"
SHARED_LADDER = "shared"
BASIS_MEASURED = "measured"
BASIS_MODELLED = "modelled"
BASIS_UNKNOWN = "unknown"
ENTRY_SKIP_S = 10.0
HOLE_S = 300.0
FILL_LAG_S = 120.0
ENTRY_MATCH_TOLERANCE_S = 2.0
SAME_DAY_REGIME_START = dt.datetime(2026, 11, 19, 11, 18, 23, tzinfo=dt.UTC)


@dataclass(frozen=True)
class DialsRow:
    effective_from: dt.datetime
    source: str
    values: Mapping[str, object]


@dataclass(frozen=True)
class Dials:
    ladder: str
    effective_from: dt.datetime
    source: str
    values: Mapping[str, object]
    hash: str


GRADER_DIALS_BY_DATE: Mapping[str, tuple[DialsRow, ...]] = {}
SETTINGS_ROWS_OVER_DEFAULTS: Mapping[str, object] = {}


@dataclass(frozen=True)
class Observation:
    at: dt.datetime
    bid: float | None
    ask: float | None = None
    mid: float | None = None
    quote_age_s: float | None = None
    theta: float | None = None
    carried: bool | None = None


@dataclass(frozen=True)
class LadderGrade:
    grader_version: str


def dials_at(ladder: str, when: dt.datetime) -> Dials | None:
    raise NotImplementedError


def dials_drift(ladder: str, live: Mapping[str, object], when: dt.datetime) -> list[str]:
    raise NotImplementedError


def grade_row(pred, observations: Sequence[Observation], **kw) -> LadderGrade:
    raise NotImplementedError


def flat_net(pred) -> float | None:
    raise NotImplementedError


def load_observations(book_root, rows):
    raise NotImplementedError


def ladder_windows(pairs):
    raise NotImplementedError


def one_hour_windows(rows):
    raise NotImplementedError
