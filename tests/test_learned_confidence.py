"""The only confidence here that was earned rather than asserted.

Every other score in this system is a construction -- news is reliability x
corroboration x recency, conviction is a noisy-OR -- and measured against
outcomes they run about five times overconfident (reliability slope 0.208; at a
predicted 0.4415 the realised was 0.5200, the wrong side of even).

This one is "of the times this tag said up, how often did the price go up",
which has a denominator. The tests that matter most are
``test_a_rate_is_never_shown_before_the_floor`` and
``test_the_fast_record_is_what_gates_not_the_slow_one``.
"""
from __future__ import annotations

import datetime as dt
import pathlib

import pytest

from tbot.learning.earned import MIN_INDEPENDENT
from tbot.learning.learned_rate import learned_rates, verdict_for
from tbot.storage.db import connect, migrate
from tbot.storage.signal_reading import due_readings, record_reading, resolve_reading

DAY = dt.date(2026, 9, 18)
T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _grade(conn, tag, n, wins, *, spacing=5):
    """n INDEPENDENT readings (one horizon apart), of which `wins` are right."""
    for i in range(n):
        at = T0 + dt.timedelta(minutes=i * spacing)
        record_reading(conn, cycle_at=at, market_date=DAY, tag=tag,
                       direction="up", confidence=0.5, spot_at=100.0,
                       spot_source="t", horizon_min=5.0)
        for row in due_readings(conn, at + dt.timedelta(minutes=5)):
            resolve_reading(conn, row,
                            spot_now=101.0 if i < wins else 99.0, source="t")


def test_a_rate_is_never_shown_before_the_floor(conn):
    """A score shown before it is earned is the failure this exists to stop."""
    _grade(conn, "momentum", 10, 9)
    r = learned_rates(conn)["momentum"]
    assert r.independent == 10
    assert r.ready is False
    assert r.needs == MIN_INDEPENDENT - 10
    assert "learning" in r.describe()
    assert "%" not in r.describe().split("—")[0]


def test_a_rate_appears_once_the_floor_is_met(conn):
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT)
    r = learned_rates(conn)["momentum"]
    assert r.ready is True
    assert r.lower is not None and 0.0 < r.lower <= 0.95


def test_the_lower_bound_is_reported_never_the_observed_rate(conn):
    """All three of this project's false edges reported point estimates."""
    _grade(conn, "momentum", 30, 30)
    r = learned_rates(conn)["momentum"]
    assert r.observed == 1.0
    assert r.lower < 1.0, "a 30/30 record must not report certainty"
    assert r.lower <= 0.95, "the ceiling must hold"


def test_overlapping_readings_do_not_inflate_the_count(conn):
    """390 readings a day on a 5-minute horizon are ~78 independent facts.

    Counting them naively turned about fifteen real observations into an
    apparent z of 5.36 -- the third false edge this repository paid for.
    """
    _grade(conn, "momentum", 40, 40, spacing=1)   # a minute apart, 5-min horizon
    r = learned_rates(conn)["momentum"]
    assert r.independent < 12, (
        f"40 readings a minute apart scored as {r.independent} independent")


def test_more_tags_graded_together_widens_the_interval(conn):
    """Reporting the best of ten without paying for the comparison is fabrication."""
    _grade(conn, "momentum", 30, 24)
    one = learned_rates(conn, hypotheses_tested=1)["momentum"].lower
    ten = learned_rates(conn, hypotheses_tested=10)["momentum"].lower
    assert ten < one, "the multiple-comparison cost is not being paid"


# ------------------------------------------------------------- the verdict
def test_the_bar_is_the_contracts_own_break_even(conn):
    """Measured live, break-even ranges 51.3% to 54.2% across ONE watchlist.

    A single global threshold cannot express that, which is why the acting
    threshold and a break-even were never comparable however they were shown.
    """
    _grade(conn, "momentum", 30, 27)
    r = learned_rates(conn)["momentum"]
    assert "clears" in verdict_for(r, 0.40)
    assert "short" in verdict_for(r, 0.99)


def test_an_ungraded_tag_says_so_rather_than_defaulting(conn):
    assert "no graded record" in verdict_for(None, 0.52)
    _grade(conn, "momentum", 3, 3)
    assert "learning" in verdict_for(learned_rates(conn)["momentum"], 0.52)


# ------------------------------------------------------------- the wiring
def test_the_fast_record_was_said_to_gate_while_it_gated_nothing():
    """Renamed from `test_the_fast_record_is_what_gates_not_the_slow_one`.

    That name, and this module's own docstring, claimed "~78 INDEPENDENT
    observations per tag per day" and read as though `tag_eligibility`
    below were an active gate racing `earned_confidence` to the floor.
    Neither was true: the 78 figure was a theoretical ceiling never
    measured (measured live it is 4-5 a day for the busiest tag, a factor
    of 20-45 off -- `docs/audit/DESIGN-learning-speedup-2026-09-27.md` F4-F5),
    and `tag_eligibility` has never had a caller, before this correction or
    after it (`test_the_eligibility_gate_had_no_caller` in
    `tests/test_a_five_minute_direction_rate_is_not_an_option_outcome.py`
    holds that half to account). A false number sitting beside a true
    "gates nothing" is still a false claim in this file, and CLAUDE.md
    names it directly: "report what was measured, and say when something
    was not verified."

    This module reads `signal_reading` and remains a fast, useful record --
    just a DISPLAY one, per `verdict_for` and the dashboard panel below.
    The record that MAY actually hold a signal-desk proposal is graded at
    the hold horizon, in a separate module and a separate table, and this
    test also holds that separation to account: reading_prior.py must never
    be the thing that reads or writes THIS module's own record.
    """
    import tbot.learning.learned_rate as lr

    src = pathlib.Path(lr.__file__).read_text()
    assert "score_by_tag" in src, "it no longer reads the fast record"
    assert "path_performance" not in src.split('"""', 2)[-1], (
        "it must not blend the two records: one measures P(direction), the "
        "other P(profitable round trip)")
    assert "~78" not in src, (
        "the false, unmeasured '~78 a day' figure is back in this module")
    assert "display only" in src.lower(), (
        "this module no longer states plainly that it gates nothing")

    import tbot.learning.reading_prior as rp

    rp_src = pathlib.Path(rp.__file__).read_text()
    # reading_prior legitimately imports ONE name from here -- the reserved
    # arming key, so the system has only one spelling of it (design section
    # 5). It must never call the display functions this module exists for.
    assert "learned_rates(" not in rp_src
    assert "tag_eligibility(" not in rp_src


def test_the_panel_serves_it_and_the_page_reads_it():
    """Writer, carrier, reader -- the rule this repository is named after."""
    import tbot.web.api as api_mod

    src = pathlib.Path(api_mod.__file__).read_text()
    assert "**_learned_block(state)," in src, "/api/potential does not carry it"

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "d.learned" in page, "the page does not read the learned record"
    assert "buy_condition" in page, "the buy condition is not rendered"


def test_nothing_unearned_is_rendered_as_a_percentage():
    """The row may only show a rate from a tag whose record is `ready`."""
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    i = page.index("lrn.filter(x=>x.ready)")
    assert i > 0, "the row does not filter on `ready` before showing a rate"
