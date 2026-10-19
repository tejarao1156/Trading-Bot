"""DATA-AGE-BAND: an unstamped row is aged over ITS OWN tradeable band, not the book.

The follow-up to DATA-AGE F1 (decision 4.1 of
``docs/audit/fix-DATA-AGE-verify.md``). F1 made a row the vendor answered
without a ``quote_time`` read the book's OLDEST stamp instead of its median, and
it read that oldest stamp over the WHOLE book -- warm wings included. The warm
sweep keeps rows up to ``WARM_MAX_AGE_S`` (900 s) beside hot rows that are a few
seconds old, and R9's entry limit on the Webull path is 300 s, so on the
recorded book the verifier measured:

* the whole-book oldest stamp is over 300 s on **92.0 %** of in-session cycles;
* the oldest stamp among the HOT rows is over 300 s on **0.15 %** of them.

So an unstamped row that sits beside fresh, tradeable neighbours was refused on
9 cycles in 10 because of a far-out-of-the-money row nobody can buy. That is the
mistake ``compute/confidence.py`` already fixed for the data SCORE (G3, "a
warm-sweep wing row nobody can buy must not age the whole book"), applied to the
other consumer of the same stamps.

The rule these tests pin, all of it conservative:

* an unstamped row INSIDE the band is aged at the oldest stamp among the
  stamped rows inside that band (``TradeableBand``: the delta window
  ``single_leg_delta_min``/``max`` and the DTE window ``TENOR_FLOOR_DTE`` to
  ``max_dte`` the drive and the desk trade in), never fresher than it;
* a row whose band is unknown (no usable delta, a calendar that cannot answer),
  a row outside the band, and a band with no stamped row at all, all read the
  WHOLE book's oldest stamp -- today's behaviour: an unknown is never fresher
  than the oldest known;
* a book with no unstamped row reads exactly what it read before;
* this is the ENTRY reading (the default ``unstamped_scope="band"``). A SELL keeps
  the whole book's oldest stamp (``unstamped_scope="whole_book"``), as the
  coordinator ruled: see ``test_an_exit_was_aged_over_the_neighbours_of_an_
  unstamped_row.py``, which also fails the build on an exit-side call that reads
  the band.

Every test is named after the mistake. Tests 1 and 2 are red on the code that
shipped as DATA-AGE F1 and green on this change; tests 3, 4 and the single-source
and fall-back tests are the counter-cases a careless fix would break (each was
proven red by reinstating that careless fix; the evidence is in HANDOFF-REPORT.md).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
import random

import pytest

from tbot.compute import confidence
from tbot.compute.confidence import DEFAULT_BAND, TENOR_FLOOR_DTE, TradeableBand
from tbot.config import DEFAULTS, load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, r9_quote_freshness

INGEST = dt.datetime(2026, 10, 13, 15, 0, tzinfo=dt.UTC)     # 11:00 Eastern, Tue 13 Oct
ASOF = dt.date(2026, 10, 13)                                  # the market's date
R9_LIMIT_S = 300.0
"""``tbot.app.WEBULL_ENTRY_MAX_AGE_S``: the entry limit the live Webull path runs
R9 at (the D3 clamp). Not imported: ``tbot.app`` is a heavy import for one number."""

IN_BAND_DELTA = 0.30
WING_DELTA = 0.02            # far out of the money: below single_leg_delta_min 0.08
WING_AGE_S = 880.0           # a warm-sweep wing, under WARM_MAX_AGE_S 900
HOT_AGES_S = (3.0, 3.0, 4.0, 5.0, 6.0, 8.0)

_N = iter(range(10_000))


# ------------------------------------------------------------------ helpers
def _row(*, age_s: float | None, delta: float = IN_BAND_DELTA, dte: int = 7,
         right: str = "C") -> OptionQuote:
    """One quotable row; ``age_s=None`` is a row the vendor did not stamp."""
    n = next(_N)
    expiry = ASOF + dt.timedelta(days=dte)
    strike = 200.0 + n
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=1.00, ask=1.10, bid_size=1.0, ask_size=1.0, last=1.0, volume=10.0,
        open_interest=50.0, iv=0.50, delta=delta if right == "C" else -delta,
        gamma=0.01, theta=-0.01, vega=0.05,
        quoted_at=(None if age_s is None
                   else INGEST - dt.timedelta(seconds=age_s)))


def _book(rows, *, age_basis: str | None = "measured_stamps",
          publisher_stamped: bool = True, assumed_delay_s: float = 0.0,
          snapshot_age_s: float = 3.0) -> ChainSnapshot:
    return ChainSnapshot(
        source="webull_chain",
        snapshot_ts=INGEST - dt.timedelta(seconds=snapshot_age_s),
        ingest_ts=INGEST, spot=100.0, quotes=list(rows),
        publisher_stamped=publisher_stamped, assumed_delay_s=assumed_delay_s,
        age_basis=age_basis, greeks_source="vendor")


def _wings() -> list[OptionQuote]:
    """The rows a warm sweep keeps: stamped far older than the hot rows, and not
    a contract the account can buy (a delta below the band's floor, an expiry
    past ``max_dte``, one expiring today)."""
    return [
        _row(age_s=WING_AGE_S, delta=WING_DELTA),
        _row(age_s=800.0, delta=0.01),
        _row(age_s=700.0, delta=0.03, right="P"),
        # past max_dte: 45 until FRIDAY-MODE (19 Oct 2026), 90 since -- so a wing is 30 days past
        # whatever the shipped window is, and a 60-day warm row is a tradeable contract, not a wing
        _row(age_s=860.0, delta=IN_BAND_DELTA, dte=int(DEFAULTS["max_dte"]) + 30),
        _row(age_s=790.0, delta=IN_BAND_DELTA, dte=0),      # expires today (R18)
    ]


def _hot(ages=HOT_AGES_S) -> list[OptionQuote]:
    """Tradeable rows: delta inside the band, 7 days out, both rights."""
    return [_row(age_s=a, delta=0.30 + 0.02 * i, right="C" if i % 2 == 0 else "P")
            for i, a in enumerate(ages)]


def _r9(quote: OptionQuote, snap: ChainSnapshot):
    """What ``r9_quote_freshness`` says about an entry built the way every
    construction site in ``src/`` builds one (``quote_age_for`` for the quote's
    own age), at the limit the live Webull path runs it."""
    intent = OrderIntent(
        legs=[Leg(quote=quote, side=Side.BUY)], quantity=1, limit_price=1.10,
        submitted_at=INGEST, profit_target=1000.0,
        quote_age_s=snap.quote_age_for(quote),
        underlying_age_s=snap.data_age_s)
    config = {**load_config(env={}), "max_chain_staleness_s": R9_LIMIT_S}
    ctx = RuleContext(account=None, config=config, now=INGEST, asof=ASOF)
    return r9_quote_freshness(intent, ctx)


def _whole_book_rule(snap: ChainSnapshot, *quotes: OptionQuote) -> float:
    """``quote_age_for`` exactly as DATA-AGE F1 shipped it: an unstamped row on a
    self-stamping book reads the WHOLE book's oldest stamp. The oracle for
    "this change moved nothing it was not meant to move"."""
    age = snap.data_age_s
    priced = snap.priced_age_s
    if priced is not None and priced > age:
        age = priced
    for q in quotes:
        measured = q.measured_age_s(snap.ingest_ts)
        if measured is None and snap.age_basis is not None:
            measured = snap.measured_age_s
        if measured is not None and measured > age:
            age = measured
    return age


# =========================================================================
# 1. a far wing aged a row it does not trade beside
# =========================================================================
def test_an_unstamped_row_was_aged_at_a_stale_wing_it_does_not_trade_beside():
    """The mistake, on the shape the verifier measured: six tradeable rows 3 to
    8 seconds old, five warm-sweep wings 700 to 880 seconds old, and one
    tradeable row the vendor answered without a ``quote_time``.

    F1 read the unstamped row at the WHOLE book's oldest stamp -- 880 s, a wing
    nobody can buy -- and R9 refused an entry on a contract whose six
    neighbours are fresh. Its own band's oldest stamp is 8 s.
    """
    hot, wings = _hot(), _wings()
    unstamped = _row(age_s=None, delta=0.35)
    snap = _book([*hot, *wings, unstamped])

    assert snap.data_age_s == pytest.approx(3.0), "the fixture's own premise"
    assert snap.measured_age_s == pytest.approx(WING_AGE_S), (
        "the fixture's own premise: the book's oldest stamp is a wing")
    assert not any(DEFAULT_BAND.holds(w, ASOF) for w in wings), (
        "a wing in this fixture is inside the tradeable band")
    assert DEFAULT_BAND.holds(unstamped, ASOF)

    unknown = snap.quote_age_for(unstamped)
    assert math.isfinite(unknown)
    assert unknown == pytest.approx(8.0), (
        f"an unstamped tradeable row read {unknown}s: it was aged at a wing "
        f"nobody can buy ({WING_AGE_S}s) instead of at the oldest row in its "
        f"own band (8s)")
    assert _r9(unstamped, snap).passed, (
        "R9 refused an entry on a row whose whole band is fresh, because of "
        "a warm wing")

    # Counter-cases: the fix must not move a row that HAS an age, and must not
    # loosen a row that is NOT in the band.
    assert snap.quote_age_for(wings[0]) == pytest.approx(WING_AGE_S), (
        "a stamped wing stopped reading its own stamp")
    assert snap.quote_age_for(hot[0]) == pytest.approx(3.0)
    wing_unstamped = _row(age_s=None, delta=WING_DELTA)
    snap_w = _book([*hot, *wings, wing_unstamped])
    assert snap_w.quote_age_for(wing_unstamped) == pytest.approx(WING_AGE_S), (
        "an unstamped row OUTSIDE the band is nobody's neighbour: it reads the "
        "whole book's oldest stamp, as it did")
    assert not _r9(wing_unstamped, snap_w).passed
    # One call, two rows: the worse of the two, not the better.
    assert snap_w.quote_age_for(wing_unstamped, hot[0]) == pytest.approx(WING_AGE_S)


# =========================================================================
# 2. an unstamped row read younger than its own band's oldest stamp
# =========================================================================
@pytest.mark.parametrize("band_oldest_s", [45.0, 120.0, 299.0, 400.0])
def test_an_unstamped_row_was_aged_younger_than_its_own_bands_oldest_stamp(band_oldest_s):
    """The other side of the same rule, so the fix cannot be a different
    optimism: the unknown is NEVER fresher than the oldest stamp among the rows
    it trades beside. Four fresh in-band rows and ONE slow one; the unknown reads
    the slow one -- not the median (3 s), not the book's age, not the freshest.

    And the refusal follows the number: an in-band row slower than R9's 300 s
    makes the unknown unbuyable, as it should.
    """
    hot = _hot((3.0, 3.0, 3.0, 3.0, band_oldest_s))
    unstamped = _row(age_s=None, delta=0.35)
    snap = _book([*hot, *_wings(), unstamped])

    assert snap.data_age_s == pytest.approx(3.0), "the fixture's own premise"
    unknown = snap.quote_age_for(unstamped)
    assert math.isfinite(unknown)
    assert unknown >= band_oldest_s, (
        f"an unstamped row read {unknown}s, fresher than the {band_oldest_s}s "
        f"stamp on a row in its own band")
    assert unknown == pytest.approx(band_oldest_s), (
        f"expected its band's oldest stamp {band_oldest_s}s, read {unknown}s "
        f"(the whole book's oldest is {snap.measured_age_s}s)")
    assert unknown <= snap.measured_age_s, "the band is a subset of the book"
    assert _r9(unstamped, snap).passed is (band_oldest_s <= R9_LIMIT_S)


def test_an_unstamped_row_read_below_the_books_declared_delay_once_scoped_to_its_band():
    """Scoping to the band must not drop the worse-of with the book's own age.
    The declared-delay shape (N1): five tradeable rows 5 s old, a declared delay
    of 900 s, so ``data_age_s`` is 900 and ``publisher_stamped`` is False.
    The oldest in-band STAMP is 5 s; the unknown row is no younger than the
    900 s the same book declares for every row it did stamp.
    """
    hot = _hot((5.0, 5.0, 5.0, 5.0, 5.0))
    unstamped = _row(age_s=None, delta=0.35)
    snap = _book([*hot, *_wings(), unstamped], publisher_stamped=False,
                 assumed_delay_s=895.0, age_basis="declared_delay",
                 snapshot_age_s=5.0)
    assert snap.data_age_s == pytest.approx(900.0), "the fixture's own premise"

    unknown = snap.quote_age_for(unstamped)
    assert unknown >= snap.data_age_s
    assert unknown >= snap.quote_age_for(hot[0]) == pytest.approx(900.0)


# =========================================================================
# 3. no usable band: fall back to the whole book, never to the fresh stamps
# =========================================================================
@pytest.mark.parametrize("why, kw", [
    ("a delta nobody solved (NaN)", dict(delta=float("nan"))),
    ("a delta of zero, which is what a failed solve writes", dict(delta=0.0)),
    ("a delta above the band", dict(delta=0.80)),
    ("a contract expiring today, which R18 never buys", dict(dte=0)),
    ("an expiry past max_dte", dict(dte=int(DEFAULTS["max_dte"]) + 1)),
], ids=["nan_delta", "zero_delta", "delta_above_band", "expires_today",
        "past_max_dte"])
def test_an_unstamped_row_with_no_band_fell_back_to_the_fresh_stamps(why, kw):
    """An unknown is never fresher than the oldest known. A row whose band
    cannot be established -- ``why`` -- has no neighbours to borrow an age from,
    and the careless fall-back is the fresh hot stamps (or the book's median):
    that treats "I cannot place this row" as "this row is in the fresh part of
    the book". It reads the whole book's oldest stamp.
    """
    hot = _hot()
    unstamped = _row(age_s=None, **kw)
    snap = _book([*hot, *_wings(), unstamped])

    assert snap.data_age_s == pytest.approx(3.0)
    unknown = snap.quote_age_for(unstamped)
    assert math.isfinite(unknown)
    assert unknown == pytest.approx(WING_AGE_S), (
        f"an unstamped row with {why} read {unknown}s: it fell back to the "
        f"fresh stamps instead of the book's oldest ({WING_AGE_S}s)")
    assert not _r9(unstamped, snap).passed


def test_an_unstamped_row_in_a_band_with_no_stamped_row_fell_back_to_the_fresh_stamps():
    """The same fall-back for a band that holds no stamped row: the rows the
    vendor stamped are all wings, and the only tradeable rows are unstamped. The
    band has no oldest stamp to read, so the whole book's is used -- never the
    book's declared age alone, which on a stamped book is the median."""
    wings = _wings()
    unstamped = [_row(age_s=None, delta=0.30), _row(age_s=None, delta=0.45)]
    snap = _book([*wings, *unstamped], snapshot_age_s=3.0)

    assert snap.data_age_s == pytest.approx(3.0)
    for row in unstamped:
        assert DEFAULT_BAND.holds(row, ASOF)
        assert snap.quote_age_for(row) == pytest.approx(WING_AGE_S), (
            "a tradeable row with no stamped neighbour was aged at the book's "
            "median instead of the oldest stamp the book holds")


def test_an_unstamped_row_on_a_book_with_no_stamp_at_all_kept_the_books_age():
    """With no stamp anywhere there is no oldest known: ``data_age_s`` stays,
    through the new branch as it did through the old one."""
    rows = [_row(age_s=None), _row(age_s=None, delta=WING_DELTA)]
    snap = _book(rows, publisher_stamped=False, assumed_delay_s=900.0,
                 age_basis="declared_delay", snapshot_age_s=0.0)
    assert snap.measured_age_s is None
    for row in rows:
        assert snap.quote_age_for(row) == snap.data_age_s == pytest.approx(900.0)


def test_a_band_that_could_not_be_read_aged_an_unstamped_row_fresh_or_raised(monkeypatch):
    """A cycle never raises, and an unknown is not zero. When the market's date
    cannot be established (the calendar raised, a snapshot with no usable time),
    the band cannot be applied: the row reads the whole book's oldest stamp and
    the cycle goes on."""
    hot = _hot()
    unstamped = _row(age_s=None, delta=0.35)
    snap = _book([*hot, *_wings(), unstamped])

    def _boom(ts):
        raise ValueError("calendar unavailable")

    monkeypatch.setattr("tbot.data.chain.market_date", _boom)
    unknown = snap.quote_age_for(unstamped)          # must not raise
    assert unknown == pytest.approx(WING_AGE_S), (
        "a band that could not be read was read as a fresh one")


# =========================================================================
# 4. the band is the one the desk trades in, not a second copy of it
# =========================================================================
def test_the_age_band_was_a_second_copy_of_the_band_the_desk_trades_in():
    """One definition of "the contracts the engine may buy": ``TradeableBand``,
    built from ``single_leg_delta_min``/``max``, ``TENOR_FLOOR_DTE`` and
    ``max_dte``. The edges are inclusive on both ends of both windows exactly as
    ``TradeableBand.holds`` and the funnel have them, and read from the config
    rather than copied: an unstamped probe on an edge reads the band's stamp
    (5 s) inside and the wings' (800 s) outside.
    """
    lo = float(DEFAULTS["single_leg_delta_min"])
    hi = float(DEFAULTS["single_leg_delta_max"])
    max_dte = int(DEFAULTS["max_dte"])
    assert TradeableBand.from_config(DEFAULTS) == DEFAULT_BAND
    assert TENOR_FLOOR_DTE == 1

    # (delta, dte, expected inside)
    probes = [
        (lo, 7, True), (lo - 0.0001, 7, False),
        (hi, 7, True), (hi + 0.0001, 7, False),
        (0.30, TENOR_FLOOR_DTE, True), (0.30, TENOR_FLOOR_DTE - 1, False),
        (0.30, max_dte, True), (0.30, max_dte + 1, False),
    ]
    fresh = [_row(age_s=5.0, delta=0.30), _row(age_s=5.0, delta=0.40)]
    wings = [_row(age_s=800.0, delta=WING_DELTA), _row(age_s=800.0, delta=0.9)]
    for delta, dte, inside in probes:
        unstamped = _row(age_s=None, delta=delta, dte=dte)
        snap = _book([*fresh, *wings, unstamped])
        assert DEFAULT_BAND.holds(unstamped, ASOF) is inside, "the probe's premise"
        assert snap.quote_age_for(unstamped) == pytest.approx(
            5.0 if inside else 800.0), (
            f"delta {delta}, dte {dte}: the age band disagrees with "
            f"TradeableBand.holds (inside={inside})")


def test_the_age_band_counted_tenor_on_the_utc_date_not_the_markets():
    """CLAUDE.md section 1: the market's date is Eastern, never UTC. At 21:30
    Eastern on Tuesday 13 October the UTC date is already Wednesday 14th. A
    contract expiring Wednesday has ONE day to run on the market's calendar --
    inside the band, R18's floor -- and ZERO on the UTC one, outside it.

    Read on the UTC date, the unstamped Wednesday contract was placed outside
    the band and read the whole book's oldest stamp (the wing's 800 s) instead
    of its fresh neighbours' 5 s.
    """
    late = dt.datetime(2026, 10, 14, 1, 30, tzinfo=dt.UTC)      # 21:30 ET on the 13th
    assert late.date() != late.astimezone(ET).date()
    wednesday, next_week = dt.date(2026, 10, 14), dt.date(2026, 10, 20)

    def at(age_s, expiry, delta):
        row = _row(age_s=None, delta=delta)
        return dataclasses.replace(
            row, expiry=expiry,
            quoted_at=None if age_s is None else late - dt.timedelta(seconds=age_s))

    fresh = [at(5.0, next_week, 0.30), at(5.0, next_week, 0.40)]
    wing = at(800.0, next_week, WING_DELTA)
    probe = at(None, wednesday, 0.30)
    snap = ChainSnapshot(
        source="webull_chain", snapshot_ts=late - dt.timedelta(seconds=3),
        ingest_ts=late, spot=100.0, quotes=[*fresh, wing, probe],
        age_basis="measured_stamps", greeks_source="vendor")

    assert DEFAULT_BAND.holds(probe, dt.date(2026, 10, 13)), "the premise: ET date"
    assert not DEFAULT_BAND.holds(probe, late.date()), "the premise: UTC date"
    assert snap.quote_age_for(probe) == pytest.approx(5.0), (
        "the band's tenor window was applied on the UTC date")


def test_the_age_band_ignored_the_band_it_was_handed(monkeypatch):
    """A tuned band moves the age with it, by either route: passed in (the way
    ``assess_data(band=...)`` is) or, absent that, the module's default. A band
    narrowed to |delta| 0.30 to 0.65 no longer treats a 0.12 row as a neighbour.
    """
    near = _row(age_s=100.0, delta=0.12)            # inside 0.08-0.65, outside 0.30-0.65
    core = _row(age_s=5.0, delta=0.40)
    wing = _row(age_s=800.0, delta=WING_DELTA)
    for_core = _row(age_s=None, delta=0.40)
    for_near = _row(age_s=None, delta=0.12)
    snap = _book([near, core, wing, for_core, for_near])
    tuned = TradeableBand.from_config({**DEFAULTS, "single_leg_delta_min": 0.30})
    assert tuned != DEFAULT_BAND

    # The shipped band: the 0.12 row is a neighbour of both unstamped rows.
    assert snap.quote_age_for(for_core) == pytest.approx(100.0)
    assert snap.quote_age_for(for_near) == pytest.approx(100.0)
    # Handed the tuned band: the core row's neighbours are the core rows only,
    # and a 0.12 row is no longer inside any band, so it reads the whole book.
    assert snap.quote_age_for(for_core, band=tuned) == pytest.approx(5.0)
    assert snap.quote_age_for(for_near, band=tuned) == pytest.approx(800.0)
    # And the module default is read at call time, not captured at import.
    monkeypatch.setattr(confidence, "DEFAULT_BAND", tuned)
    assert snap.quote_age_for(for_core) == pytest.approx(5.0)
    assert snap.quote_age_for(for_near) == pytest.approx(800.0)


# =========================================================================
# 5. equivalence: a book with no unstamped row reads exactly what it read
# =========================================================================
def _random_book(rng: random.Random) -> ChainSnapshot:
    """A book in which EVERY row is stamped, wings and hot rows alike: random
    deltas across and outside the band, DTEs 0 to 60, both rights, stamps from
    fresh to a warm-wing age, a few ahead of the clock (clamped to zero)."""
    rows = []
    for _ in range(rng.randint(30, 120)):
        age = rng.choice([rng.uniform(0.0, 20.0), rng.uniform(0.0, 900.0),
                          rng.uniform(0.0, 3.0 * 3600.0), -rng.uniform(0.0, 20.0)])
        rows.append(_row(age_s=age, delta=rng.choice(
            [rng.uniform(0.005, 0.07), rng.uniform(0.08, 0.65),
             rng.uniform(0.66, 0.95), 0.0]),
            dte=rng.randint(0, 60), right=rng.choice("CP")))
    # Half the books are self-stamping ones (the only shape that can enter the
    # new branch at all); the rest are the legacy and declared-delay shapes.
    basis = rng.choice([None, "measured_stamps", "measured_stamps", "declared_delay"])
    stamped = basis != "declared_delay" and rng.random() < 0.7
    snap = _book(rows, age_basis=basis, publisher_stamped=stamped,
                 assumed_delay_s=0.0 if stamped else rng.choice([0.0, 100.0, 895.0]),
                 snapshot_age_s=rng.uniform(0.0, 40.0))
    if rng.random() < 0.3:
        snap = dataclasses.replace(
            snap, greeks_solved_at=INGEST - dt.timedelta(seconds=rng.uniform(0, 5000)))
    return snap


@pytest.mark.parametrize("seed", range(40))
def test_the_band_scoped_age_changed_a_book_with_no_unstamped_row(seed):
    """The equivalence the whole change rests on: with no unstamped row on the
    book, ``quote_age_for`` is byte-identical to what DATA-AGE F1 shipped, for
    every row alone and for every group of rows -- legacy books, declared-delay
    books and self-stamping books alike.

    The new branch runs only for a row with no ``quoted_at``; this proves it by
    construction AND by 40 seeded books (some 4,000 rows) against an oracle that
    is the old rule, line for line.
    """
    rng = random.Random(seed)
    snap = _random_book(rng)
    assert all(q.quoted_at is not None for q in snap.quotes), "the premise"
    for q in snap.quotes:
        assert snap.quote_age_for(q) == _whole_book_rule(snap, q)
    for _ in range(15):
        group = rng.sample(snap.quotes, rng.randint(2, 6))
        assert snap.quote_age_for(*group) == _whole_book_rule(snap, *group)


def _stable_int(text: str) -> int:
    """A stable, process-independent integer for a string (``hash`` is salted)."""
    h = 0
    for ch in text:
        h = (h * 131 + ord(ch)) % 1_000_003
    return h


def test_the_band_scoped_age_changed_the_recorded_chain(snapshot):
    """The same equivalence on a REAL book: the repository's recorded 4,720-row
    TSLA chain (``tests/fixtures/tsla_chain_20260903.json.gz``), every row given
    a deterministic stamp -- 1 to 600 s old inside the band, 301 to 900 s old
    outside it, the warm-wing shape -- on a book marked as self-stamping. Real
    deltas, real expiries, real wings."""
    from tbot.compute.timeto import market_date

    ingest = snapshot.ingest_ts
    book_ts = ingest - dt.timedelta(seconds=3)
    asof = market_date(book_ts)

    def stamp(q: OptionQuote) -> dt.datetime:
        age = 1 + _stable_int(q.occ_symbol) % 600
        if not DEFAULT_BAND.holds(q, asof):
            age += 300
        return ingest - dt.timedelta(seconds=age)

    stamped = [dataclasses.replace(q, quoted_at=stamp(q)) for q in snapshot.quotes]
    snap = ChainSnapshot(
        source="webull_chain", snapshot_ts=book_ts, ingest_ts=ingest,
        spot=snapshot.spot, quotes=stamped, age_basis="measured_stamps",
        greeks_source="vendor")
    assert len(snap.quotes) > 4000
    assert 800.0 < snap.measured_age_s <= 900.0, "the fixture's own premise"
    for q in snap.quotes:
        assert snap.quote_age_for(q) == _whole_book_rule(snap, q)

    # With every 7th row unstamped, each unknown reads between the book's age
    # and the old rule: never fresher than data_age_s, never older than before,
    # and an in-band one is read over its band rather than the wings.
    unknowns = [dataclasses.replace(q, quoted_at=None) if i % 7 == 0 else q
                for i, q in enumerate(snap.quotes)]
    snap_u = dataclasses.replace(snap, quotes=unknowns)
    in_band_unknowns = 0
    for q in snap_u.quotes:
        if q.quoted_at is not None:
            assert snap_u.quote_age_for(q) == _whole_book_rule(snap_u, q)
            continue
        new, old = snap_u.quote_age_for(q), _whole_book_rule(snap_u, q)
        assert math.isfinite(new)
        assert snap_u.data_age_s <= new <= old
        if DEFAULT_BAND.holds(q, asof):
            in_band_unknowns += 1
            assert new <= 601.0 < old, (
                "an unstamped tradeable row on the recorded chain was aged at "
                "a wing it does not trade beside")
        else:
            assert new == old
    assert in_band_unknowns > 20, "the premise: the recorded chain has a band"


@pytest.mark.parametrize("seed", range(40))
def test_an_unstamped_row_was_aged_fresher_than_the_book_or_older_than_before(seed):
    """With unstamped rows present, each one's new age sits between what no
    unstamped row may be fresher than (the book's age and the worse-of inputs)
    and what the whole-book rule gave: it can come DOWN to its band, never below
    the book's own age, never above the old answer, never non-finite. And a row
    that HAS a stamp is untouched by the unstamped neighbours.
    """
    rng = random.Random(10_000 + seed)
    snap = _random_book(rng)
    rows = list(snap.quotes)
    for i in rng.sample(range(len(rows)), k=max(1, len(rows) // 5)):
        rows[i] = dataclasses.replace(rows[i], quoted_at=None)
    snap = dataclasses.replace(snap, quotes=rows)

    floor = snap.data_age_s
    if snap.priced_age_s is not None:
        floor = max(floor, snap.priced_age_s)
    for q in snap.quotes:
        new, old = snap.quote_age_for(q), _whole_book_rule(snap, q)
        assert math.isfinite(new)
        assert floor <= new <= old
        if q.quoted_at is not None or snap.age_basis is None:
            assert new == old, "a row with its own stamp, or on a legacy book, moved"


# =========================================================================
# 6. through the real builder, not a hand-built book
# =========================================================================
def test_a_warm_wing_aged_the_unstamped_hot_row_through_the_real_builder(tmp_path):
    """The shipped path end to end: ``WebullChainBuilder.fetch`` over a fake
    reader. Two near-the-money answers stamped 2 and 3 seconds old, one
    near-the-money answer the vendor sent WITHOUT a ``quote_time``, and a far
    out-of-the-money wing the warm sweep stamped 800 seconds ago.

    The shipped book carries ``age_basis`` and the row's own ``quoted_at=None``;
    the unstamped hot contract must read its hot neighbours' 3 s -- not the
    wing's 800 s -- and R9 at the live 300 s limit must pass it.
    """
    from tbot.data.webull_chain import StockPrint
    from tests.test_webull_chain_builder import (
        EXPIRY,
        NOW,
        FakeReader,
        VendorAnswer,
        _builder,
    )
    from tests.test_webull_chain_builder import _q as _vendor_q

    hot_a, hot_b = "TSLA261020C00100000", "TSLA261020C00105000"
    hot_unstamped = "TSLA261020C00095000"
    wing = "TSLA261020C00150000"           # far OTM: warm band only
    answers = {
        hot_a: VendorAnswer(
            _vendor_q(hot_a, "TSLA", EXPIRY, "C", 100.0, delta=0.55, iv=0.76),
            NOW - dt.timedelta(seconds=2)),
        hot_b: VendorAnswer(
            _vendor_q(hot_b, "TSLA", EXPIRY, "C", 105.0, delta=0.45, iv=0.76),
            NOW - dt.timedelta(seconds=3)),
        hot_unstamped: VendorAnswer(
            _vendor_q(hot_unstamped, "TSLA", EXPIRY, "C", 95.0, delta=0.62,
                      iv=0.76), None),
        wing: VendorAnswer(
            _vendor_q(wing, "TSLA", EXPIRY, "C", 150.0, bid=0.20, ask=0.25,
                      delta=0.03), NOW - dt.timedelta(seconds=800)),
    }
    stock = StockPrint(price=100.0, bid=99.9, ask=100.1,
                       quote_time=NOW - dt.timedelta(seconds=1))
    reader = FakeReader(listing_pages=[[
        {"symbol": s, "root_symbol": "TSLA", "def_type": "STANDARD",
         "multiplier": 100, "status": "LISTING"} for s in answers]],
        answers=answers, stock=stock)
    snap = _builder(reader, tmp_path).fetch(NOW)

    assert snap is not None
    assert snap.age_basis is not None, "the premise: a self-stamping book"
    by_sym = {q.occ_symbol: q for q in snap.quotes}
    assert by_sym[hot_unstamped].quoted_at is None, "the premise: shipped unstamped"
    assert by_sym[wing].quoted_at is not None
    assert snap.measured_age_s == pytest.approx(800.0), "the premise: a wing is oldest"
    assert not DEFAULT_BAND.holds(by_sym[wing], dt.date(2026, 9, 24))

    unknown = snap.quote_age_for(by_sym[hot_unstamped])
    assert unknown == pytest.approx(3.0), (
        f"a hot row the vendor sent without a quote_time read {unknown}s: it "
        f"was aged at the warm wing (800s), not at its hot neighbours (3s)")
    assert _r9(by_sym[hot_unstamped], snap).passed
    # The wing itself still reads its own stamp.
    assert snap.quote_age_for(by_sym[wing]) == pytest.approx(800.0)
