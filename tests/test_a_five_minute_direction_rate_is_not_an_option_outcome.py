"""The per-tag eligibility gate, and the one way it could do real damage.

An audit raised the objection this file is named after: a five-minute
directional call on TSLA *stock* used to gate an *option* position is the
tier blend CLAUDE.md section 5 forbids, judged before the outcome window it
would need. The answer was to narrow what the rate is allowed to gate --
one per-tag eligibility switch, nothing else -- and to make the tier
impossible to lose on the way out.

So the tests that matter most here are
``test_a_five_minute_direction_rate_is_never_reported_as_an_option_outcome``,
``test_below_the_floor_nothing_moves_not_even_a_little`` and
``test_one_tag_crossing_the_floor_does_not_move_another``. The rest guard the
arithmetic.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import pathlib

import pytest

import tbot.learning.learned_rate as lr_mod
from tbot.learning.earned import MIN_INDEPENDENT
from tbot.learning.learned_rate import (
    TAG_ELIGIBILITY_KEY,
    learned_rates,
    tag_eligibility,
)
from tbot.storage.db import connect, migrate
from tbot.storage.signal_reading import (
    due_readings,
    expire_stale_readings,
    record_reading,
    resolve_reading,
)

DAY = dt.date(2026, 9, 18)
T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
ARMED = {TAG_ELIGIBILITY_KEY: True}


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _grade(conn, tag, n, wins, *, horizon=5.0, spacing=None, start=T0):
    """``n`` INDEPENDENT readings of ``tag``, of which ``wins`` were right."""
    step = horizon if spacing is None else spacing
    for i in range(n):
        at = start + dt.timedelta(minutes=i * step)
        record_reading(conn, cycle_at=at, market_date=DAY, tag=tag,
                       direction="up", confidence=0.5, spot_at=100.0,
                       spot_source="t", horizon_min=horizon)
        for row in due_readings(conn, at + dt.timedelta(minutes=horizon)):
            resolve_reading(conn, row,
                            spot_now=101.0 if i < wins else 99.0, source="t")


# ------------------------------------------------- the tier, on the way out
def test_a_five_minute_direction_rate_is_never_reported_as_an_option_outcome(conn):
    """Every number that leaves here says what it is a rate OF.

    A caller reading ``0.89`` as "this tag wins 89% of its trades" is the only
    way this feature loses money, and it is a naming problem, so it is fixed by
    naming and asserted structurally rather than trusted to a comment.
    """
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT)
    v = tag_eligibility(conn, config=ARMED)["momentum"]

    for f in dataclasses.fields(v):
        value = getattr(v, f.name)
        if isinstance(value, float):
            assert f.name.startswith("underlying_direction"), (
                f"{f.name} carries a rate without carrying its tier")

    assert v.evidence == "underlying-direction"
    assert "UNDERLYING" in v.measures
    assert "5 minutes" in v.measures
    assert "NOT P(an option trade" in v.measures
    # And the horizon is in the human sentence too, because that is the line
    # that gets pasted into a message without the object around it.
    assert "5 min" in v.describe()
    assert "underlying-direction" in v.describe()


def test_the_gate_can_only_say_eligible_never_a_price_or_a_size(conn):
    """A direction rate has nothing to say about a price, a size or a limit.

    Enforced by the shape of what it returns, the same way the model boundary
    is enforced: there is no field to put one in.
    """
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT)
    v = tag_eligibility(conn, config=ARMED)["momentum"]
    names = {f.name for f in dataclasses.fields(v)}
    for banned in ("price", "limit", "size", "qty", "quantity", "strike",
                   "contract", "occ", "delta", "dollars", "target"):
        assert not any(banned in n for n in names), (
            f"the gate grew a {banned!r} field; it gates eligibility only")
    assert isinstance(v.eligible, bool)


def test_the_horizon_is_read_from_the_rows_and_never_assumed(conn):
    """Five minutes is what the live rows say, not what the code hopes."""
    _grade(conn, "slow_tag", MIN_INDEPENDENT, MIN_INDEPENDENT, horizon=30.0)
    v = tag_eligibility(conn, config=ARMED)["slow_tag"]
    assert v.underlying_direction_horizon_min == 30.0
    assert "30 minutes" in v.measures


def test_a_rate_mixing_two_horizons_is_two_claims_not_one(conn):
    """A 5-minute claim and a 60-minute claim averaged together is one number
    describing neither, which is the blend this whole file exists to stop."""
    _grade(conn, "momentum", 20, 20, horizon=5.0)
    _grade(conn, "momentum", 20, 20, horizon=60.0,
           start=T0 + dt.timedelta(days=0, hours=6))
    v = tag_eligibility(conn, config=ARMED)["momentum"]
    assert v.verdict == "insufficient"
    assert v.underlying_direction_horizon_min is None
    assert v.underlying_direction_lower is None
    assert "more than one claim" in v.measures
    assert v.eligible is v.was_eligible


def test_a_horizon_switch_does_not_refuse_a_tag_forever(conn):
    """A review of this file's own fix (commit d22a6f2) found that making
    `ready` require a single horizon across a tag's WHOLE history closed the
    pooling bug by replacing it with a permanent one: a single reading graded
    before an operator moved `signal_grading_horizon_min` -- editable, bounded
    1..390 -- left this gate reporting "insufficient ... spans N horizons"
    forever after, no matter how much clean, floor-clearing evidence
    accumulated at the horizon actually in use. `_learned_block`
    (tbot/web/api.py) calls `learned_rates` with no `market_date`, so it scans
    a tag's entire history every cycle -- there was no window past which the
    one old row would ever stop mattering.

    This reproduces the review's own repro against the real production path:
    one reading at 5 minutes, then far more than the floor's worth of clean
    readings at 60 minutes.
    """
    _grade(conn, "momentum", 1, 1, horizon=5.0)
    _grade(conn, "momentum", MIN_INDEPENDENT * 2, MIN_INDEPENDENT * 2,
           horizon=60.0, start=T0 + dt.timedelta(days=1))

    v = tag_eligibility(conn, config=ARMED, current={"momentum": False})["momentum"]
    assert v.verdict == "eligible", (
        "a single reading at a retired horizon refused this tag forever, "
        "even after the floor was cleared many times over at the horizon "
        "actually in use")
    assert v.underlying_direction_horizon_min == 60.0
    assert v.underlying_direction_observations == MIN_INDEPENDENT * 2


def test_a_horizon_read_from_ungraded_rows_is_not_the_horizon_that_was_graded(conn):
    """The horizon must come from the rows that were COUNTED.

    `expire_stale_readings` leaves ``resolved = 1`` with a NULL verdict, and
    `score_by_tag` excludes those. Reading the horizon off a wider population
    labels a five-minute rate sixty-minute because of a row that contributed
    nothing to it.
    """
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT, horizon=5.0)
    # A 60-minute reading whose outcome an outage swallowed.
    # `expire_stale_readings` closes it out as **resolved = 1 with a NULL
    # verdict** -- which is the whole trap: a filter on `resolved` alone still
    # sees it, and it contributed nothing to the rate it would rename.
    late = T0 + dt.timedelta(days=1)
    record_reading(conn, cycle_at=late, market_date=DAY, tag="momentum",
                   direction="up", confidence=0.5, spot_at=100.0,
                   spot_source="t", horizon_min=60.0)
    assert expire_stale_readings(conn, late + dt.timedelta(hours=3)) == 1
    v = tag_eligibility(conn, config=ARMED)["momentum"]
    assert v.underlying_direction_horizon_min == 5.0, (
        "an ungraded row named the horizon of a rate it is not part of")
    assert v.verdict == "eligible"


# ------------------------------------------------------------- the floor
def test_below_the_floor_nothing_moves_not_even_a_little(conn):
    """Below the floor the answer is "insufficient" and the tag is untouched.

    Not nudged, not conservatively disabled. A tag disabled below its floor can
    never reach its floor, which is the deadlock `earned_confidence` names in
    its own docstring.
    """
    _grade(conn, "momentum", MIN_INDEPENDENT - 1, MIN_INDEPENDENT - 1)
    for was in (True, False):
        v = tag_eligibility(conn, config=ARMED,
                            current={"momentum": was})["momentum"]
        assert v.verdict == "insufficient"
        assert v.eligible is was
        assert v.changed is False
        assert v.spoke is False
        assert v.underlying_direction_observations == MIN_INDEPENDENT - 1
        # An insufficient statistic that is still printed is one somebody acts
        # on. It is reported as insufficient, never as a finding.
        assert v.underlying_direction_lower is None
        assert v.underlying_direction_upper is None


def test_a_perfect_record_one_short_of_the_floor_still_says_nothing(conn):
    """29 for 29 is not evidence; it is 29 observations."""
    _grade(conn, "momentum", MIN_INDEPENDENT - 1, MIN_INDEPENDENT - 1)
    v = tag_eligibility(conn, config=ARMED)["momentum"]
    assert v.verdict == "insufficient"
    assert f"of {MIN_INDEPENDENT}" in v.reason


def test_overlapping_readings_cannot_buy_a_tag_past_the_floor(conn):
    """40 readings a minute apart on a 5-minute horizon are not 40 facts.

    This is the z=5.36 that 344 overlapping windows once manufactured out of
    about fifteen real observations.
    """
    _grade(conn, "momentum", 40, 40, horizon=5.0, spacing=1)
    v = tag_eligibility(conn, config=ARMED)["momentum"]
    assert v.underlying_direction_observations < 12
    assert v.verdict == "insufficient"


# ------------------------------------------------------------- the verdicts
def test_a_tag_that_beats_a_coin_on_its_own_record_becomes_eligible(conn):
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT)
    v = tag_eligibility(conn, config=ARMED,
                        current={"momentum": False})["momentum"]
    assert v.verdict == "eligible"
    assert v.eligible is True
    assert v.changed is True
    assert v.underlying_direction_lower > 0.5
    assert "underlying direction" in v.reason


def test_a_tag_the_record_has_ruled_out_is_retired(conn):
    """Retired means "ruled out beating a coin AT THIS HORIZON", and the
    sentence it returns has to say that, because it does not mean "loses
    money" -- no rate in this module has ever seen a spread."""
    _grade(conn, "momentum", MIN_INDEPENDENT, 3)
    v = tag_eligibility(conn, config=ARMED)["momentum"]
    assert v.verdict == "retired"
    assert v.eligible is False
    assert v.underlying_direction_upper <= 0.5
    assert "underlying direction" in v.reason


def test_a_record_that_settles_nothing_leaves_the_tag_where_it_was(conn):
    """Refusing to conclude is a valid outcome, and at 15 of 30 it is the
    only honest one."""
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT // 2)
    for was in (True, False):
        v = tag_eligibility(conn, config=ARMED,
                            current={"momentum": was})["momentum"]
        assert v.verdict == "unsettled"
        assert v.eligible is was
        assert v.spoke is False
        assert v.underlying_direction_lower < 0.5 < v.underlying_direction_upper


# ------------------------------------------------------------- per strategy
def test_one_tag_crossing_the_floor_does_not_move_another(conn):
    """Per strategy, never global. The operator was explicit: a new strategy
    runs beside the old one, it does not overtake it."""
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT)
    _grade(conn, "mean_reversion", 4, 4)
    out = tag_eligibility(conn, config=ARMED,
                          current={"momentum": False, "mean_reversion": False})
    assert out["momentum"].verdict == "eligible"
    assert out["momentum"].eligible is True
    assert out["mean_reversion"].verdict == "insufficient"
    assert out["mean_reversion"].eligible is False, (
        "one tag's evidence moved another tag")


def test_a_retired_tag_does_not_retire_its_neighbour(conn):
    _grade(conn, "momentum", MIN_INDEPENDENT, 3)
    _grade(conn, "macd_cross", MIN_INDEPENDENT, MIN_INDEPENDENT)
    out = tag_eligibility(conn, config=ARMED)
    assert out["momentum"].eligible is False
    assert out["macd_cross"].eligible is True


# ------------------------------------------------------------- the switch
def test_the_gate_is_disarmed_unless_its_own_key_is_set(conn):
    """Off by default, and off means it computes no rate and moves nothing."""
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT)
    for config in (None, {}, {TAG_ELIGIBILITY_KEY: False}):
        v = tag_eligibility(conn, config=config,
                            current={"momentum": False})["momentum"]
        assert v.verdict == "disarmed"
        assert v.eligible is False, "a disarmed gate changed a tag"
        assert v.changed is False
        assert v.underlying_direction_lower is None
        assert TAG_ELIGIBILITY_KEY in v.reason


def test_the_boot_only_citation_named_a_line_that_had_drifted():
    """The docstring said ``settings.load`` ran at ``app.py:3141``; it ran at
    3692 when an audit checked, and at 4023 when this was fixed. Line 3141 was
    agent-read exception handling, and the old test asserted the stale string
    was PRESENT, so correcting the citation failed the build.

    What must stay true is behavioural, so it is checked that way: the settings
    table is loaded at exactly one call site in ``tbot/app.py``, inside the
    function the docstring names, and the docstring cites no line number that
    can drift out from under it again.
    """
    import ast
    import re

    import tbot.app as app_mod

    doc = pathlib.Path(lr_mod.__file__).read_text()
    assert "restart" in doc
    assert "DEFAULTS" in doc, (
        "it must say the key is not declared, so nothing can set it yet")
    assert not re.search(r"app\.py:\d+", doc), (
        "a line-number citation into app.py drifts with every edit above it")

    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    sites: list[str] = []
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(fn):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "load"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "settings"):
                sites.append(fn.name)
    assert len(sites) == 1, f"settings.load is called from {sites}"
    # Delimited, so ``tbot.app.build_application`` -- the name the old
    # docstring gave, which does not exist -- cannot pass as ``build``.
    assert f"``tbot.app.{sites[0]}``" in doc, (
        f"the docstring must name the function that loads the settings "
        f"table, which is {sites[0]!r}")


def test_the_key_is_not_declared_anywhere_that_could_arm_it():
    """Shipped disarmed means unreachable, not merely defaulted false."""
    from tbot.config import DEFAULTS, ENV_OVERRIDES

    assert TAG_ELIGIBILITY_KEY not in DEFAULTS
    assert TAG_ELIGIBILITY_KEY not in set(ENV_OVERRIDES.values())


# ------------------------------------------------------------- arithmetic
def test_the_upper_bound_is_the_mirror_of_the_lower_bound(conn):
    """One interval, computed once. Two hand-written bounds are two things
    that can disagree, and this repository has paid for that shape before."""
    from tbot.learning.evidence import _z_for
    from tbot.learning.shadow import wilson_interval

    _grade(conn, "momentum", MIN_INDEPENDENT, 18)
    r = learned_rates(conn)["momentum"]
    # The same z: `_z_for(1)` is 1.95996..., and the oracle's default 1.96 is a
    # rounding of it. Comparing two bounds at two z values proves nothing.
    lo, hi = wilson_interval(r.wins, r.independent, z=_z_for(1))
    assert r.lower == pytest.approx(lo, abs=1e-9)
    assert r.upper == pytest.approx(hi, abs=1e-9)


def test_more_tags_graded_together_can_only_widen_the_gate(conn):
    """Reporting the best of eight without paying for the comparison is how a
    false edge is manufactured, and a gate is exactly where it would be paid."""
    _grade(conn, "momentum", MIN_INDEPENDENT, 24)
    one = tag_eligibility(conn, config=ARMED,
                          hypotheses_tested=1)["momentum"]
    eight = tag_eligibility(conn, config=ARMED,
                            hypotheses_tested=8)["momentum"]
    assert eight.underlying_direction_lower < one.underlying_direction_lower
    assert eight.underlying_direction_upper > one.underlying_direction_upper
