"""Shared fixtures for the rule-loop tests (LEARNING-LOOP T1.1, T1.2).

A rule that validates, a frozen config built from a fixture settings cache, and a few small
helpers. Nothing here touches ``~/.trading-bot``: every path is under the caller's ``tmp_path``.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

from tbot.shadow_learning.rules import frozen as fz
from tbot.shadow_learning.rules import vocabulary as vocab

NOW = dt.datetime(2026, 11, 17, 18, 30, tzinfo=dt.UTC)
"""A fixed, timezone-aware instant for every test that stamps something."""


def good_rule(**overrides: Any) -> dict[str, Any]:
    """An authored rule that validates (a ``long_term``-based rule with a stated reason).

    It equals the ``long_term`` strategy except for one entry a day. For the rule that makes
    paper equal it, add ``paper_setting=one_a_day_setting()``.

    A keyword replaces a whole top-level field; use :func:`with_path` for a nested edit.
    """
    rule: dict[str, Any] = {
        "schema": 1,
        "vocabulary": 1,
        "rule_id": "long_term@one_a_day",
        "version": 1,
        "parent": None,
        "origin": "claude",
        "hypothesis": "One long-term entry a day does better than ten, because the extra "
                      "entries are the same bet again.",
        "stated_reason": "Better in 4 of 4 replay sets (n=47); a hold-structure test, not a "
                         "direction claim.",
        "status_wanted": "candidate",
        "operator_words": None,
        "paper_setting": None,
        "entry": {
            "base": "long_term",
            "direction": "base",
            "window": None,
            "conditions": [],
        },
        "instrument": {
            "side": "follow",
            "dte_min": 14,
            "dte_max": 90,
            "delta_min": 0.08,
            "delta_max": 0.65,
            "cost_cap": 1000.0,
            "max_spread_share": 0.05,
        },
        "exit": {
            "stop_fraction": 0.20,
            "max_hold_minutes": 64800,
            "overnight": True,
            "rungs": [{"kind": "target", "fraction": "base"}],
            "agree": 1,
            "on_target": "sell",
        },
        "risk": {"max_open_lots": 5, "entries_per_day": 1, "cooloff_minutes": 0},
    }
    rule.update(overrides)
    return rule


def with_path(rule: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    """A deep copy of ``rule`` with ``path`` (``"entry.base"``) set to ``value``.

    ``value`` of the sentinel :data:`DROP` removes the key instead.
    """
    out = copy.deepcopy(rule)
    node = out
    parts = path.split(".")
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    last = parts[-1]
    if value is DROP:
        if isinstance(node, list):
            del node[int(last)]
        else:
            node.pop(last, None)
    elif isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return out


DROP = object()


def write_cache(tmp_path: Path, rows: dict[str, Any] | None = None) -> Path:
    path = tmp_path / "config_cache.json"
    path.write_text(json.dumps(rows or {}))
    return path


def frozen_for_tests(tmp_path: Path, rows: dict[str, Any] | None = None,
                     env: dict[str, str] | None = None) -> fz.FrozenConfig:
    """The freeze a rule is registered under. By default it carries the rollback row
    ``long_term_same_day_only`` False, so ``long_term`` is the strategy these tests were written
    against (a lot carried overnight); pass ``rows={"long_term_same_day_only": True}`` for the
    paper default (see :data:`PRE_SAME_DAY_SEEDS`)."""
    return fz.build_frozen(env or {},
                           write_cache(tmp_path, {"long_term_same_day_only": False, **(rows or {})}),
                           now=NOW)


def write_trials(tmp_path: Path, n: int = 3) -> Path:
    """A ``trials.json`` of ``n`` rows, in the shape ``TrialRegistry`` writes."""
    path = tmp_path / "trials.json"
    path.write_text(json.dumps({
        f"{i:016x}": {"config": {"i": i}, "first_seen": NOW.isoformat(), "times": 1,
                      "outcome": "evaluated"} for i in range(n)}))
    return path


REAL_FORMAT_DEAD_FAMILIES = Path(__file__).parent / "fixtures" / "dead-families-real-format.json"
"""A verbatim copy of the dead-family file task T0.3 wrote (17 Nov 2026): an object
``{"format": "dead-families/1", "families": [...]}`` of nine families with no ``match``."""


def real_dead_families() -> vocab.DeadFamilies:
    """The dead-family list loaded from the copy of the real file."""
    return vocab.load_dead_families(REAL_FORMAT_DEAD_FAMILIES)


def write_dead_families(path: Path, ids: list[str] | None = None, **envelope: Any) -> Path:
    """A dead-family file in the real format holding the real file's families named in ``ids``
    (all nine when None). Keyword arguments replace envelope keys (``format=...``)."""
    real = json.loads(REAL_FORMAT_DEAD_FAMILIES.read_text())
    families = [f for f in real["families"] if ids is None or f["id"] in ids]
    path.write_text(json.dumps({**real, "families": families, **envelope}))
    return path


def one_a_day_setting() -> dict[str, Any]:
    """The ``paper_setting`` that makes paper equal :func:`good_rule` (one entry a day)."""
    return {"key": "long_term_max_fires_per_day", "value": 1}


SEED_DIR = Path(__file__).resolve().parents[1] / "rules" / "seed"

PRE_SAME_DAY_SEEDS = Path(__file__).resolve().parent / "fixtures" / "rule_seeds_before_same_day"
"""``long_term@base``, ``long_term@flat1540`` and ``long_term@one_a_day`` as they were before
LONG-TERM-SAME-DAY (18 Nov 2026), when paper carried a lot overnight and the base said so
(``exit.overnight`` true, 45 days). The live files in ``rules/seed`` now follow the key (the base is
flat by 15:40, ``flat1540`` is deleted). Most of the loop's tests exercise its MACHINERY (the
schema, the store, the replay, the gates) on a long_term strategy that carries a lot overnight and
on one that does not; they keep doing so on these copies and on a freeze that pins
``long_term_same_day_only`` False (:func:`frozen_for_tests`, ``make_frozen``). The live files are
held by ``tests/test_rule_seeds.py`` and ``tests/test_long_term_same_day_learning_loop.py``."""


PRE_21_NOV_SEEDS = Path(__file__).resolve().parent / "fixtures" / "rule_seeds_before_21_nov"
"""``macd_rsi@base`` as it was before 21 Nov 2026 (L3-1), when it equalled the strategy under the
SHIPPED DEFAULTS (cooloff 15, 10 entries a day). The live file in ``rules/seed`` now follows the
operator's shadow rows (cooloff 0, 15 entries; ``tbot.config.ACKNOWLEDGED_SHADOW_ROWS``). The loop's
machinery tests freeze the shipped defaults, so they keep reading this copy
(``tests/test_rule_control_seeds_follow_the_shadow_rows.py`` holds the live file)."""


def acknowledged_rows() -> dict[str, Any]:
    """The live shadow rows the repository acknowledges: ``{key: value}`` from
    ``tbot.config.ACKNOWLEDGED_SHADOW_ROWS``. The one truth source for a control seed."""
    from tbot.config import ACKNOWLEDGED_SHADOW_ROWS

    return {key: value for key, (value, _why) in ACKNOWLEDGED_SHADOW_ROWS.items()}


def trial_rows() -> dict[str, Any]:
    """The paper settings rows that are deliberate, dated and NOT shadow rows (``ACKNOWLEDGED_SHADOW_ROWS`` holds the shadow
    ones): ``{key: value}`` from ``tbot.config.OPERATOR_SET_ROWS``, the one truth source, as :func:`acknowledged_rows` reads
    ``ACKNOWLEDGED_SHADOW_ROWS``. Today that is the operator's stop (``long_term_stop_fraction`` 0.10 since his answer of 26 Nov 2026, 20:40:38 ET, CLAUDE.md
    LONG-TERM-STOP-10; it was the trial of 24 Nov 2026, 0.15, CLAUDE.md LONG-TERM-STOP-15). The module held a second copy of the row (``PAPER_TRIAL_ROWS``) until the list moved to
    ``tbot.config`` (OPERATOR-SET-ROWS, 24 Nov 2026): two copies of one fact drift. A live seed is held against these rows
    as well, so a control seed that follows a trial row is named in the list, with the dated reason and the way back, and
    does not read as a stale copy. Revert note: the operator decides after the Fri 27 Nov 13:00 ET close; if the row returns
    to 0.15 or 0.20 the control seed must be re-based BEFORE the next registration (a registered control keeps the 0.10 it was
    frozen with)."""
    from tbot.config import OPERATOR_SET_ROWS

    return {key: value for key, (value, _why) in OPERATOR_SET_ROWS.items() if key not in SEED_ROWS_NOT_APPLIED}


SEED_ROWS_NOT_APPLIED = frozenset({"long_term_max_cost_per_contract"})
"""G-W (6 Dec 2026): operator-set rows that the seed files are NOT yet held against. The per-contract cap of $700 (his choice of
6 Dec 2026, 20:26:33 ET) differs from ``instrument.cost_cap`` 1000 in the ten ``long_term`` seed files. Re-basing them means ten
sealed files, their hashes and the arms pre-registration, which is not part of the F2 gate build. Nothing is registered and the
nightly loop is not installed, so no result depends on it: BEFORE any registration the seeds are re-based (the way LONG-TERM-STOP-10 did
for the stop) and this exemption is removed. ``tests/test_operator_set_rows.py`` pins that this is the only exemption."""


def live_seed_rows() -> dict[str, Any]:
    """The rows a live seed is held against: the paper default ``long_term_same_day_only`` True, every acknowledged shadow
    row and every deliberate paper trial row (the stop of 10%); :func:`trial_rows` leaves out :data:`SEED_ROWS_NOT_APPLIED`."""
    return {"long_term_same_day_only": True, **acknowledged_rows(), **trial_rows()}


def seed_rule(name: str) -> dict[str, Any]:
    """A seed rule file as authored, e.g. ``seed_rule("long_term@base")`` (a valid control).

    The three files that changed with LONG-TERM-SAME-DAY are read from
    :data:`PRE_SAME_DAY_SEEDS`, and ``macd_rsi@base`` (which follows the live shadow rows since 21 Nov
    2026) from :data:`PRE_21_NOV_SEEDS`; every other seed is the live file."""
    for folder in (PRE_SAME_DAY_SEEDS, PRE_21_NOV_SEEDS):
        old = folder / f"{name}.json"
        if old.exists():
            return json.loads(old.read_text())
    return json.loads((SEED_DIR / f"{name}.json").read_text())
