"""`/api/pnl`'s all-time headline was a sum across three provenance tiers.

CLAUDE.md: *"Data provenance travels with every result and tiers are never
blended."* The readiness gate was corrected to judge one tier; `pnl_summary`
was not, so the dashboard's other money panel went on publishing the blend --
and the readiness panel's new note points at it BY NAME ("this figure and the
realised P&L panel are not the same population"), which made the blended number
more prominent on the page, not less.

MEASURED on the live store, read-only 2026-09-19, via `load_round_trips` +
`pnl_summary`::

    all_time {trades: 13, wins: 4, gross: 105.0, fees: 1.0493, net: 103.95}

    tier recorded  (webull)     12 trips  net +169.03
    tier simulated (simulator)   1 trip   net  -65.08

The +$103.95 headline is the second added to the first. A simulator is its own
counterparty, so its result says nothing about whether a price was available;
adding it to a venue's record understated that venue by $65.08 and presented
the total as though one counterparty had paid it.

What replaces it:

* the flat headline keys describe ONE tier, and `tier` names which;
* `tiers` carries every tier's own figures and they are never added;
* `book_total` is the across-tier sum, KEPT and named, because it is what
  reconciles with `/api/account` equity -- the two stores agreeing to the cent
  is how the reflection log was found to be the outlier. Dropping it would
  replace one silent disagreement with another.

A window with several tiers and no recorded one has NO single-tier headline:
its money keys are null, not a sum.
"""
import datetime as dt
import re
from pathlib import Path

import pytest

from tbot.storage.roundtrips import (
    RECORDED,
    SIMULATED,
    SIMULATED_VENUES,
    load_round_trips,
    pnl_summary,
    tier_of,
)
from tests.test_readiness_reads_the_ledger import (  # noqa: F401  (fixture)
    OCC,
    _fill,
    ledger,
)

NOW = dt.datetime(2026, 9, 19, 20, tzinfo=dt.UTC)
STATIC = Path(__file__).resolve().parents[1] / "src/tbot/web/static/index.html"


def _trip(conn, *, key, venue, entry, exit_, occ=OCC, day=18):
    at = dt.datetime(2026, 9, day, 14, 16, tzinfo=dt.UTC)
    _fill(conn, occ=occ, key=key, qty=1, price=entry, at=at, venue=venue)
    _fill(conn, occ=occ, key=f"{key}-exit", qty=-1, price=exit_,
          at=at + dt.timedelta(hours=1), venue=venue)


@pytest.fixture()
def two_tiers(ledger):  # noqa: F811
    """One recorded winner and one simulated loser, the live shape in miniature."""
    _trip(ledger, key="live-1", venue="webull", entry=1.00, exit_=2.70)
    _trip(ledger, key="sim-1", venue="simulator", entry=1.30, exit_=0.65,
          occ="TSLA260916C00385000", day=14)
    trips, orphans = load_round_trips(ledger)
    assert not orphans and len(trips) == 2
    return pnl_summary(trips, now=NOW), trips


def test_a_simulator_round_trip_is_never_added_to_a_venue_headline(two_tiers):
    """The headline is one tier, and it is the recorded one."""
    summary, trips = two_tiers
    all_time = summary["all_time"]
    recorded = next(t for t in trips if tier_of(t) == RECORDED)
    simulated = next(t for t in trips if tier_of(t) == SIMULATED)

    assert all_time["tier"] == RECORDED
    assert all_time["trades"] == 1, "a simulator round trip entered the headline"
    assert all_time["net"] == pytest.approx(round(recorded.net, 2))
    assert all_time["net"] != pytest.approx(
        round(recorded.net + simulated.net, 2)), (
        "the headline is still the sum of two provenance tiers")
    assert all_time["held_apart"] == [SIMULATED]


def test_every_tier_is_reported_with_its_own_venues_and_never_summed(two_tiers):
    summary, trips = two_tiers
    tiers = {t["tier"]: t for t in summary["all_time"]["tiers"]}
    assert set(tiers) == {RECORDED, SIMULATED}
    assert tiers[RECORDED]["venues"] == ["webull"]
    assert tiers[SIMULATED]["venues"] == ["simulator"]
    assert tiers[SIMULATED]["trades"] == 1
    assert sum(t["trades"] for t in tiers.values()) == len(trips)


def test_book_total_stopped_reconciling_with_the_account_on_a_real_desk(two_tiers):
    """`book_total` is what /api/account equity reconciles to (Rule M, T-M6).

    It replaces the across-tier assertion that stood here. This fixture has a
    Webull fill, so it is a REAL DESK's ledger: the mandate counts the Webull
    trip alone, and the simulated trip is listed in `not_counted` beside the
    total -- never added to it. The principle survives: it is kept so the two
    panels cannot disagree in silence, and named so no reader can take it for a
    venue's record. The full reconciliation against a replayed book is in
    `test_a_simulated_trip_counted_against_the_webull_mandate.py`.
    """
    summary, trips = two_tiers
    book = summary["all_time"]["book_total"]
    recorded = next(t for t in trips if tier_of(t) == RECORDED)
    simulated = next(t for t in trips if tier_of(t) == SIMULATED)
    assert book["net"] == pytest.approx(round(recorded.net, 2))
    assert book["trades"] == 1
    assert book["tiers"] == 1
    assert book["net"] == summary["all_time"]["net"]
    assert book["not_counted"]["trades"] == 1
    assert book["not_counted"]["net"] == pytest.approx(round(simulated.net, 2))
    assert book["not_counted"]["tiers"] == [SIMULATED]


def test_a_pure_simulator_ledger_keeps_the_across_tier_book_total(ledger):  # noqa: F811
    """The pre-Rule-M principle, on a ledger with no real venue (CM6).

    With no fill at a real venue nothing is excluded, so `book_total` is still
    the across-tier sum and says how many tiers it spans.
    """
    _trip(ledger, key="sim-1", venue="simulator", entry=1.30, exit_=0.65,
          occ="TSLA260916C00385000", day=14)
    at = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    _fill(ledger, occ=OCC, key="mix", qty=1, price=1.00, at=at,
          venue="simulator")
    _fill(ledger, occ=OCC, key="mix-exit", qty=-1, price=3.00,
          at=at + dt.timedelta(hours=1), venue="sim")
    trips, _ = load_round_trips(ledger)
    book = pnl_summary(trips, now=NOW)["all_time"]["book_total"]
    assert book["net"] == pytest.approx(round(sum(t.net for t in trips), 2))
    assert book["trades"] == 2 and book["tiers"] == 2
    assert "not_counted" not in book


def test_a_window_with_no_recorded_tier_reports_unknown_rather_than_a_sum(
        ledger):  # noqa: F811
    """Unknown is not zero, and it is certainly not the sum of two other tiers."""
    _trip(ledger, key="sim-a", venue="simulator", entry=1.00, exit_=2.00)
    # A round trip whose halves ran at two venues: naming one would be a false
    # statement about the other half, so it is its own tier.
    at = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    _fill(ledger, occ="TSLA260916C00385000", key="mix", qty=1, price=1.00,
          at=at, venue="simulator")
    _fill(ledger, occ="TSLA260916C00385000", key="mix-exit", qty=-1, price=3.00,
          at=at + dt.timedelta(hours=1), venue="webull")

    trips, _ = load_round_trips(ledger)
    all_time = pnl_summary(trips, now=NOW)["all_time"]
    assert all_time["tier"] is None
    assert all_time["net"] is None, "two non-recorded tiers were added together"
    assert all_time["win_rate"] is None
    assert all_time["trades"] == 0
    assert sorted(all_time["held_apart"]) == ["mixed", "simulated"]
    # The book's own arithmetic is still there, named. Rule M: the `mix-exit`
    # leg is a Webull fill, so this is a real desk's ledger and the book booked
    # neither trip. That is a MEASURED zero, not an unknown, and both trips are
    # listed beside it rather than added to it. The pure-simulator twin of this
    # test (no Webull leg) keeps `trades == 2`: see
    # `test_a_pure_simulator_ledger_keeps_the_across_tier_book_total`.
    book = all_time["book_total"]
    assert book["trades"] == 0 and book["net"] == 0.0
    assert book["not_counted"]["trades"] == 2
    assert book["not_counted"]["tiers"] == ["mixed", "simulated"]


def test_a_single_tier_window_still_reports_that_tier_as_its_headline(ledger):  # noqa: F811
    """The guard must not blank a ledger that has only ever used one venue."""
    _trip(ledger, key="live-1", venue="webull", entry=1.00, exit_=2.70)
    _trip(ledger, key="live-2", venue="webull", entry=1.00, exit_=0.50,
          occ="TSLA260916C00385000", day=17)
    trips, _ = load_round_trips(ledger)
    all_time = pnl_summary(trips, now=NOW)["all_time"]
    assert all_time["tier"] == RECORDED
    assert all_time["trades"] == 2
    assert all_time["held_apart"] == []
    assert all_time["net"] == all_time["book_total"]["net"]


def test_a_session_row_names_the_tiers_it_spans(two_tiers):
    """A day that mixes tiers is a day whose total is not about one venue."""
    summary, _trips = two_tiers
    by_day = {d["day"]: d for d in summary["by_day"]}
    assert by_day["2026-09-18"]["tier"] == RECORDED
    assert by_day["2026-09-18"]["tiers"] == [RECORDED]
    assert by_day["2026-09-14"]["tier"] == SIMULATED


def test_the_page_never_draws_a_pnl_headline_without_its_tier():
    """The reader half: a guard in the summary is not a guard on the page."""
    html = STATIC.read_text()
    block = re.search(r"function renderPnl\(d\)\{.*?\n\}", html, re.S).group(0)
    assert "w.tier" in block, "the chip draws a net with no tier beside it"
    assert "w.net==null" in block, (
        "a window with no single-tier headline would draw its null net")
    assert "held_apart" in block
    assert "book_total" in block


def test_the_api_and_the_ledger_join_share_one_definition_of_simulated():
    """It was spelled out twice, and the two copies disagreed."""
    from tbot.storage.ledger_join import SIMULATED_VENUES as FROM_JOIN
    from tbot.web.api import SIMULATED_VENUES as FROM_API

    assert FROM_API is SIMULATED_VENUES
    assert FROM_JOIN is SIMULATED_VENUES
