"""Wiring the exits-v2 trail into the live engine (DESIGN-live-trail-2026-09-28.md).

Sections covered here:

* **S2** -- the live engine computes the trail every cycle, through the same
  functions the research replay uses.
* **S3** -- ``sigma_1m`` comes from the engine's own per-minute record of
  fetched spot, consecutive minutes only.
* **S5** -- a restart loses the high-water mark; a position opened before
  this process started keeps the fixed target for the rest of its life.
* **S6** -- the exit look states trail provenance, and a TRAIL exit's detail
  records the high-water mark and whether the old target was ever reached.
* **Requirement Zero** -- with the switch off, the engine decides exactly as
  it did before this feature existed.

Section S4 (TARGET vs TRAIL, and its named counter-cases A/B/C/E) is tested
at the ``should_exit`` level in ``tests/test_live_trail_target_suppression.py``.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import TRAIL_SIGMA_MAX_RETURNS, Engine, MinuteSpotSigma
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.research.intraday_exit_replay import ExitLadder
from tbot.risk.exits import ExitRules, sellable_mark
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote as make_quote

NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
HELD = "TSLA260914C00370000"
EXPIRY = dt.date(2026, 9, 18)


def _registry(at: dt.datetime = NOW) -> SourceRegistry:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    return r


def _ladder(at: dt.datetime = NOW) -> CapabilityLadder:
    lad = CapabilityLadder(_registry(at))
    lad.evaluate(at, market_open=True)
    return lad


def _book(occ: str = HELD, *, price: float = 1.00,
          at: dt.datetime | None = None, cash: float = 500.0) -> Portfolio:
    pf = Portfolio(starting_cash=cash)
    pf.apply_fill(
        Fill(occ_symbol=occ, quantity=1, price=price, fees=0.04,
             filled_at=at or NOW, spread_at_fill=0.10),
        fill_key=f"entry:{occ}")
    return pf


def _snap(q, at: dt.datetime, spot: float = 380.0) -> ChainSnapshot:
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at,
                         spot=spot, quotes=[q], publisher_stamped=True)


def _engine(portfolio: Portfolio, **kw) -> Engine:
    defaults = dict(
        ladder=_ladder(), portfolio=portfolio,
        broker=SimulatedBroker(clock=NOW), config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: None,
        propose=lambda *_: [], dry_run=True, exit_rules=ExitRules(),
    )
    defaults.update(kw)
    return Engine(**defaults)


# ------------------------------------------------------------------- S3: sigma
class TestMinuteSpotSigma:
    def test_two_consecutive_minutes_produced_one_return(self):
        s = MinuteSpotSigma()
        t0 = NOW
        s.note(100.0, t0)
        s.note(101.0, t0 + dt.timedelta(minutes=1))
        sigma, n = s.sigma_1m()
        assert n == 1
        assert sigma is None            # one return has no spread to measure

    def test_an_overnight_gap_was_never_counted_as_one_minutes_return(self):
        """The mistake this guards: differencing across a gap as though the
        two readings were one minute apart prices a whole session's drift
        (or a weekend's) as one minute's noise, which hands
        ``trail_distance`` a sigma many times too large.
        """
        s = MinuteSpotSigma()
        t0 = NOW
        s.note(100.0, t0)
        # A huge jump, but across a multi-hour gap -- must not become a return.
        s.note(150.0, t0 + dt.timedelta(hours=18))
        sigma, n = s.sigma_1m()
        assert n == 0
        assert sigma is None

        # The chain resumes on consecutive minutes from here and is counted.
        base = t0 + dt.timedelta(hours=18)
        s.note(150.0, base + dt.timedelta(minutes=1))
        sigma, n = s.sigma_1m()
        assert n == 1

    def test_a_second_reading_in_the_same_minute_did_not_start_a_new_chain(self):
        """A second, later fetch inside one calendar minute (a faster cadence
        or a retried cycle) updates the price kept for that minute rather
        than being priced as its own one-minute return.
        """
        s = MinuteSpotSigma()
        t0 = NOW
        s.note(100.0, t0)
        s.note(100.5, t0 + dt.timedelta(seconds=30))   # same minute
        s.note(101.0, t0 + dt.timedelta(minutes=1))
        _, n = s.sigma_1m()
        assert n == 1                    # not 2

    def test_sigma_below_two_returns_is_none_never_zero(self):
        s = MinuteSpotSigma()
        assert s.sigma_1m() == (None, 0)
        s.note(100.0, NOW)
        assert s.sigma_1m() == (None, 0)      # one reading, no return yet

    def test_a_restart_emptied_the_sample(self):
        """In memory only (S3, S5): a fresh instance -- what a restart
        leaves behind -- has no returns at all, never a stale carry-over.
        """
        s = MinuteSpotSigma()
        for i in range(35):
            s.note(100.0 + i, NOW + dt.timedelta(minutes=i))
        _, n = s.sigma_1m()
        assert n >= 30
        fresh = MinuteSpotSigma()
        assert fresh.sigma_1m() == (None, 0)

    def test_the_sample_is_bounded_rather_than_growing_forever(self):
        s = MinuteSpotSigma()
        for i in range(TRAIL_SIGMA_MAX_RETURNS + 50):
            s.note(100.0 + (i % 3), NOW + dt.timedelta(minutes=i))
        _, n = s.sigma_1m()
        assert n <= TRAIL_SIGMA_MAX_RETURNS

    def test_a_source_flip_counted_as_a_one_minute_return(self):
        """N1 (fix-TRAIL-1-round2-required.md): a 1-minute return is never
        computed across two different ``snapshot.source`` values. Real-time
        Webull differenced against the prior cycle's 15-minute-delayed Cboe
        print (or the reverse) would price a stale book's whole delayed move
        as one minute's noise -- the exact defect
        ``test_a_trend_straddling_a_webull_cboe_flip_extended_a_hold``
        already guards for :class:`tbot.risk.exits.SpotTrail`.
        """
        s = MinuteSpotSigma()
        t0 = NOW
        s.note(100.0, t0, source="webull_chain")
        # A huge jump, one calendar minute later, but the source flipped --
        # must not become a return.
        s.note(150.0, t0 + dt.timedelta(minutes=1), source="cboe_delayed")
        sigma, n = s.sigma_1m()
        assert n == 0
        assert sigma is None

        # The chain resumes on consecutive minutes and a stable source from
        # here and is counted.
        base = t0 + dt.timedelta(minutes=1)
        s.note(150.0, base + dt.timedelta(minutes=1), source="cboe_delayed")
        sigma, n = s.sigma_1m()
        assert n == 1

    def test_an_unstated_source_did_not_break_the_chain(self):
        """A reading with no source stated (the default, for a caller not
        yet updated to pass one) must never itself read as a change: it
        matches whatever the other side of the pair was, so behaviour before
        this parameter existed is unchanged.
        """
        s = MinuteSpotSigma()
        t0 = NOW
        s.note(100.0, t0)                                    # no source
        s.note(101.0, t0 + dt.timedelta(minutes=1), source="webull_chain")
        _, n = s.sigma_1m()
        assert n == 1
        s.note(102.0, t0 + dt.timedelta(minutes=2))          # no source again
        _, n = s.sigma_1m()
        assert n == 2

    def test_a_nan_or_non_positive_reading_was_rejected_not_counted(self):
        s = MinuteSpotSigma()
        s.note(100.0, NOW)
        s.note(float("nan"), NOW + dt.timedelta(minutes=1))
        s.note(0.0, NOW + dt.timedelta(minutes=1))
        s.note(-5.0, NOW + dt.timedelta(minutes=1))
        # None of the rejected readings advanced the chain.
        _, n = s.sigma_1m()
        assert n == 0
        s.note(101.0, NOW + dt.timedelta(minutes=1))
        _, n = s.sigma_1m()
        assert n == 1


def test_the_minute_sigma_is_fed_only_on_a_real_fetch():
    """The mistake this guards: re-noting a reused snapshot on a closed or
    backed-off cycle would count a flat market as a run of zero-return
    minutes and manufacture volatility from nothing -- the optimistic
    direction "unknown is not zero" forbids. Checked the same way
    ``test_both_call_sites_measure_a_trend_and_hand_it_to_the_exit``
    (tests/test_trend_aware_hold.py) checks the trend trail's own feed: by
    the source, since the two calls have to sit in the same guarded branch.
    """
    import pathlib

    import tbot.engine as eng

    src = pathlib.Path(eng.__file__).read_text()
    note_line = "self.spot_trail.note(snapshot.spot, now)"
    sigma_line = "self._minute_sigma.note(snapshot.spot, now, source=snapshot.source)"
    assert note_line in src
    assert sigma_line in src
    # Both lines must sit inside the same "only on a real fetch" guard: the
    # sigma line has to appear between the trend trail's own note call and
    # the next top-level statement that is not part of that guard.
    i = src.index(note_line)
    j = src.index(sigma_line)
    assert i < j < i + 800, (
        "the sigma feed is not right next to the trend trail's own feed, "
        "inside the same fetched_chain guard")


# ------------------------------------------------------- S2: live == replay
def test_the_live_trail_and_the_replay_trail_agree_on_identical_inputs():
    """DESIGN-live-trail-2026-09-28.md section S2: "It uses the same
    functions the research replay uses (one implementation)." Fed the exact
    same sequence of observations, ``Engine._trail_step`` and
    ``ExitLadder.observe`` must compute the same trailing stop at every step.

    B1 (fix-TRAIL-1-round2-required.md): a fixture that never actually arms
    the trail proves nothing -- both sides would agree on ``None`` even if
    the live side were completely inert (mutation M29) or diverged in a way
    that never surfaces while the stop stays unset (M16). The sigma here is
    the verifier's own suggestion (``sigma≈0.00005``, a mid rising past about
    1.12, a two-cent spread): small enough that the 10%-of-high-water-mark
    floor, not the volatility term, sizes the distance, so the trail clears
    entry well before the fixture runs out of steps. The final assertion --
    at least one step's stop is not ``None`` -- is what makes this a test of
    an *active* stop rather than of ``None == None``.
    """
    rules = ExitRules(trailing_enabled=True)
    opened = NOW - dt.timedelta(minutes=10)
    replay_ladder = ExitLadder(entry_price=1.00, opened_at=opened,
                               expiry=EXPIRY, occ_symbol=HELD, rules=rules)
    pf = _book(price=1.00, at=opened)
    eng = _engine(pf, exit_rules=rules,
                 process_started_at=opened - dt.timedelta(seconds=1))
    pos = pf.open_positions[0]

    sigma_1m = 0.00005
    steps = [(1.02, 0.30), (1.06, 0.30), (1.10, 0.30), (1.14, 0.29),
             (1.18, 0.28)]
    active_steps = 0
    for i, (mid, delta) in enumerate(steps):
        now = opened + dt.timedelta(minutes=i + 1)
        q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                       bid=round(mid - 0.02, 2), ask=round(mid + 0.02, 2),
                       delta=delta)
        mark = q.mid
        sellable = sellable_mark(mark, q)

        replay_step = replay_ladder.observe(
            now, q, abs_delta=delta, spot=380.0, sigma_1m=sigma_1m,
            sigma_1m_sample_count=30, spread=q.spread, quote_age_s=5.0,
            one_sided=False)
        assert not replay_step.filled, "test fixture must stay inside HOLD"
        if replay_step.trail_stop is not None:
            active_steps += 1

        live_stop, live_sized = eng._trail_step(
            pos, now=now, quote=q, mark=mark, sellable=sellable, spot=380.0,
            quote_age_s=5.0, sigma_1m=sigma_1m, sigma_1m_sample_count=30)

        assert live_stop == replay_step.trail_stop, (
            f"step {i}: live={live_stop} replay={replay_step.trail_stop}")
        # `live_sized` (this cycle's own `trail_distance` call, never frozen)
        # is not the same thing as "the trail has activated"
        # (`replay_step.trail_stop is not None`) -- a trail can be sized
        # every cycle for several cycles before it clears entry plus its own
        # distance (design section 2.2). What both computations must agree
        # on is `live_stop`, checked above.
        assert isinstance(live_sized, bool)

    assert active_steps > 0, (
        "the fixture never armed the trail -- this test must drive an "
        "active stop, not assert None == None at every step")


def test_the_trail_is_computed_for_every_open_position_reaching_should_exit():
    """S2: "for every open position it evaluates." A cycle with two open
    positions must size (or attempt to size) a trail for both, not only the
    first one a dict iteration happens to reach.

    B2 (fix-TRAIL-1-round2-required.md): asserted on per-position trail
    *state* (``_trail_hwm`` holds an entry for every OCC this cycle
    evaluated), not merely on the presence of a "trail:" label in the exit
    look -- ``_trail_look_text`` prints that label for a position whose
    trail was never sized at all (see its own "not yet active (no sizable
    reading yet)" branch), so a build that sizes the trail for only the
    first position and still prints a label for every position passed the
    old, label-only assertion.
    """
    other = "TSLA260918P00340000"
    pf = _book(price=1.00, at=NOW - dt.timedelta(minutes=1))
    pf.apply_fill(
        Fill(occ_symbol=other, quantity=1, price=2.00, fees=0.04,
             filled_at=NOW - dt.timedelta(minutes=1), spread_at_fill=0.10),
        fill_key=f"entry:{other}")
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=NOW - dt.timedelta(minutes=2))

    q1 = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                    bid=1.08, ask=1.12, delta=0.30)
    q2 = make_quote(occ_symbol=other, expiry=EXPIRY, strike=340.0, right="P",
                    bid=2.08, ask=2.12, delta=-0.30)
    snap = ChainSnapshot(source="webull_chain", snapshot_ts=NOW,
                         ingest_ts=NOW, spot=380.0, quotes=[q1, q2],
                         publisher_stamped=True)
    eng._minute_sigma.note(380.0, NOW)
    eng._run_exits(NOW, marks={HELD: q1.mid, other: q2.mid}, snapshot=snap)

    assert HELD in eng.last_exit_look
    assert other in eng.last_exit_look
    assert "trail:" in eng.last_exit_look[HELD][1]
    assert "trail:" in eng.last_exit_look[other][1]
    # The state assertion B2's mutation (M17: only the first open position is
    # sized) actually defeats: both sellable quotes are usable this cycle, so
    # `_trail_step` must have recorded a high-water mark for both OCCs, not
    # only the one a dict iteration happens to reach first.
    assert HELD in eng._trail_hwm
    assert other in eng._trail_hwm


def test_a_one_sided_quote_switched_off_the_trailing_stop():
    """N2 (fix-TRAIL-1-round2-required.md), counter-case C: on a cycle whose
    quote is one-sided, crossed or absent (``sellable`` is ``None``), the
    last confirmed stop must still be returned -- never dropped to ``None``
    -- so ``should_exit`` can fire TRAIL on the same mark fallback STOP
    already uses. Design section S2: "firing uses whatever quote exists,
    stale or not, exactly as STOP does."

    The mistake this guards: ``_trail_step`` used to return ``(None,
    False)`` outright the instant ``sellable`` could not be read, so a
    firing rule lost the very stop counter-case C says must "stay in force
    and still fire". The high-water mark must also be left untouched -- no
    fresh reading arrived to pair it against.
    """
    rules = ExitRules(trailing_enabled=True)
    opened = NOW - dt.timedelta(minutes=10)
    pf = _book(price=1.00, at=opened)
    eng = _engine(pf, exit_rules=rules,
                 process_started_at=opened - dt.timedelta(seconds=1))
    pos = pf.open_positions[0]

    # Arm the trail exactly as the B1 fixture does.
    sigma_1m = 0.00005
    steps = [(1.02, 0.30), (1.06, 0.30), (1.10, 0.30), (1.14, 0.29),
             (1.18, 0.28)]
    armed_stop = None
    for i, (mid, delta) in enumerate(steps):
        now = opened + dt.timedelta(minutes=i + 1)
        q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                       bid=round(mid - 0.02, 2), ask=round(mid + 0.02, 2),
                       delta=delta)
        armed_stop, _armed_sized = eng._trail_step(
            pos, now=now, quote=q, mark=q.mid,
            sellable=sellable_mark(q.mid, q), spot=380.0, quote_age_s=5.0,
            sigma_1m=sigma_1m, sigma_1m_sample_count=30)
    assert armed_stop is not None, "fixture must arm the trail first"
    hwm_before = eng._trail_hwm[pos.occ_symbol]

    # The next cycle's quote cannot be sold into -- ``sellable_mark`` itself
    # returns ``None`` for a one-sided, crossed or unreadable book (see its
    # own docstring); the last quote object is reused here only to supply an
    # otherwise-normal ``delta``, exactly as a real cycle would still have a
    # quote object without a usable bid.
    now = opened + dt.timedelta(minutes=len(steps) + 1)
    q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                   bid=1.16, ask=1.20, delta=0.28)
    frozen_stop, frozen_sized = eng._trail_step(
        pos, now=now, quote=q, mark=q.mid, sellable=None, spot=380.0,
        quote_age_s=5.0, sigma_1m=sigma_1m, sigma_1m_sample_count=30)

    assert frozen_stop == armed_stop, (
        "the last confirmed stop must still be returned when the quote is "
        "one-sided, not dropped to None")
    assert frozen_sized is False
    assert eng._trail_hwm[pos.occ_symbol] == hwm_before, (
        "the high-water mark must not move on a reading with no sellable "
        "price to pair")


# ---------------------------------------------------------------------- S5
def test_a_restart_lowered_the_trailing_stop():
    """A position opened by an earlier process keeps the fixed target for
    the rest of its life -- it must never get a trail this process rebuilds
    from scratch, which could rest *below* whatever the previous process was
    already holding.
    """
    opened_before_restart = NOW - dt.timedelta(hours=1)
    pf = _book(price=1.00, at=opened_before_restart)
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=NOW - dt.timedelta(minutes=1))
    pos = pf.open_positions[0]

    q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                   bid=1.58, ask=1.62, delta=0.30)
    trail_stop, trail_sized = eng._trail_step(
        pos, now=NOW, quote=q, mark=q.mid, sellable=sellable_mark(q.mid, q),
        spot=380.0, quote_age_s=5.0, sigma_1m=0.0006,
        sigma_1m_sample_count=30)

    assert trail_stop is None
    assert trail_sized is False
    assert pos.occ_symbol not in eng._trail_hwm


def test_a_position_opened_after_this_process_started_is_eligible():
    """The positive case beside the restart guard: a position this process
    itself opened is eligible for the trail from its very first cycle.
    """
    pf = _book(price=1.00, at=NOW)
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=NOW - dt.timedelta(seconds=1))
    pos = pf.open_positions[0]
    q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                   bid=1.08, ask=1.12, delta=0.30)
    _trail_stop, _trail_sized = eng._trail_step(
        pos, now=NOW + dt.timedelta(minutes=1), quote=q, mark=q.mid,
        sellable=sellable_mark(q.mid, q), spot=380.0, quote_age_s=5.0,
        sigma_1m=0.0006, sigma_1m_sample_count=30)
    # Not necessarily active yet (needs two readings to raise the HWM at
    # all), but it must be *eligible* -- the HWM was recorded.
    assert pos.occ_symbol in eng._trail_hwm


# ---------------------------------------------------------------------- S6
def test_the_switch_off_left_the_exit_look_exactly_as_before():
    """Requirement Zero: with the switch off, ``last_exit_look`` is the
    plain ``(reason, detail)`` pair it always was, with no trail suffix.
    """
    pf = _book(price=1.00, at=NOW - dt.timedelta(minutes=1))
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=False))
    q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                   bid=1.08, ask=1.12, delta=0.30)
    snap = _snap(q, NOW)
    eng._run_exits(NOW, marks={HELD: q.mid}, snapshot=snap)
    _reason, detail = eng.last_exit_look[HELD]
    assert "trail" not in detail


def test_the_trail_state_is_visible_in_the_exit_look():
    pf = _book(price=1.00, at=NOW - dt.timedelta(minutes=1))
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=NOW - dt.timedelta(minutes=2))
    q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                   bid=1.08, ask=1.12, delta=0.30)
    snap = _snap(q, NOW)
    eng._run_exits(NOW, marks={HELD: q.mid}, snapshot=snap)
    _reason, detail = eng.last_exit_look[HELD]
    assert "trail:" in detail


def _run_scripted_trail_to_exit(mid_at: Callable[[int], float],
                                 *, steps: int) -> tuple[Engine, list[str]]:
    """Drive ``eng._run_exits`` minute by minute on the entry from ``_book``
    (avg_cost 1.00) with ``mid_at(i)`` as the option's mid at minute ``i``,
    until a TRAIL exit fires or ``steps`` is exhausted.

    Shared by both directions of
    ``test_a_trail_exits_detail_records_whether_the_target_was_reached``, so
    the only thing that differs between the "reached" and "never reached"
    cases is the price path itself.
    """
    opened = NOW - dt.timedelta(hours=1)
    pf = _book(price=1.00, at=opened)
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=opened - dt.timedelta(seconds=1))
    price = 380.0
    trail_lines: list[str] = []
    for i in range(steps):
        t = opened + dt.timedelta(minutes=i)
        mid = mid_at(i)
        q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                       bid=round(mid - 0.02, 2), ask=round(mid + 0.02, 2),
                       delta=0.30)
        snap = _snap(q, t, spot=price)
        eng._minute_sigma.note(price, t)
        lines = eng._run_exits(t, marks={HELD: q.mid}, snapshot=snap)
        price *= 1.0002
        if lines and eng.last_exit_look[HELD][0] == "trail":
            trail_lines = lines
            break
    return eng, trail_lines


def test_a_trail_exits_detail_records_whether_the_target_was_reached():
    """Every TRAIL exit's detail records the high-water mark, the stop, the
    sellable it fired on (the last two already come from ``should_exit``
    itself) and whether the old +50% target was ever reached during the
    hold -- and the two directions must actually be distinguishable.

    The mistake this guards: an earlier version of this test only checked
    for the substring ``"reached during the hold"``, which is present in
    *both* ``"...was reached during the hold"`` and ``"...was never reached
    during the hold"``. A build that always reported "never reached" --
    even for a position whose high-water mark plainly cleared the target --
    passed that assertion. Mutation showed it: flipping the implementation's
    reached/never-reached branch left the old assertion green. Each case
    below pins its own exact phrase, and each rules out the other's.
    """
    # Case 1: a slow, steady rise well past +50% -- so TARGET fires
    # (unsuppressed) for a few cycles before the 30-return sample floor
    # clears, exactly as ``test_a_winner_with_no_sizable_trail_lost_its_target``
    # predicts, and only *then* does the trail take over. `dry_run=True`
    # never actually closes the position on any of those fires -- it logs
    # and holds -- so the position is still open once the trail is active to
    # be pushed through it. Prices per DESIGN-live-trail-2026-09-28.md's own
    # worked arithmetic: a near-constant per-minute drift so `sigma_1m` is
    # negligible and the trail's own floors (spread, high-water-mark
    # fraction) size the distance instead.
    def reached_path(i: int) -> float:
        return 1.00 + i * 0.02 if i <= 59 else max(1.0, 2.16 - (i - 59) * 0.06)

    _eng, reached_lines = _run_scripted_trail_to_exit(reached_path, steps=75)
    assert reached_lines, "the trail never fired inside the scripted window"
    reached_detail = reached_lines[0]
    assert "trail" in reached_detail
    assert "high-water mark" in reached_detail
    assert "target" in reached_detail
    assert "was reached during the hold" in reached_detail
    assert "never reached" not in reached_detail

    # Case 2: a modest rise that arms the trail (clears entry plus its own
    # sizing distance well below +50%) and then reverses hard enough to fire
    # it -- the high-water mark never gets near the +50% target ($1.50) at
    # any point in the hold. Verified empirically against this engine: the
    # trail activates once the high-water mark clears roughly 1.11 (entry
    # over 1 minus the 10% high-water-mark distance floor) and this path
    # peaks at 1.392 and fires the trail exit at i=52, mid 1.242 -- both
    # comfortably short of 1.50.
    def never_reached_path(i: int) -> float:
        if i <= 49:
            return 1.00 + i * 0.008
        return max(1.00, 1.392 - (i - 49) * 0.05)

    _eng2, never_lines = _run_scripted_trail_to_exit(never_reached_path, steps=80)
    assert never_lines, "the trail never fired inside the scripted window"
    never_detail = never_lines[0]
    assert "trail" in never_detail
    assert "high-water mark" in never_detail
    assert "target" in never_detail
    assert "was never reached during the hold" in never_detail


# --------------------------------------------------------------------- B3
def test_the_engine_sold_a_winner_at_the_fixed_target_while_the_trail_held_it():
    """B3 (fix-TRAIL-1-round2-required.md): the operator's whole request --
    "while a position's trail is active, the fixed +50% TARGET no longer
    sells it" -- pinned at the engine level, through ``_run_exits``, rather
    than only at ``should_exit`` (already covered by
    ``tests/test_live_trail_target_suppression.py``). A position whose trail
    this process has actually armed and freshly sized *this cycle*, with the
    mark at or above the fixed +50% target, must get HOLD.

    The mistake this guards: the live engine could compute a perfectly good
    ``trail_stop`` and ``trail_sized_this_cycle`` and still never pass them
    to ``should_exit`` -- every ``should_exit``-level unit test would stay
    green regardless, because they all construct their own inputs directly.
    Fails under M27 (the engine hard-codes
    ``trail_sized_this_cycle=False`` at its own call site) and M28 (the
    engine hard-codes ``trail_stop=None`` there).
    """
    opened = NOW - dt.timedelta(hours=1)
    pf = _book(price=1.00, at=opened)
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=opened - dt.timedelta(seconds=1))
    price = 380.0
    found = False
    for i in range(45):
        t = opened + dt.timedelta(minutes=i)
        mid = 1.00 + i * 0.02
        q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                       bid=round(mid - 0.02, 2), ask=round(mid + 0.02, 2),
                       delta=0.30)
        snap = _snap(q, t, spot=price)
        eng._minute_sigma.note(price, t)
        change = (q.mid - 1.00) / 1.00
        closed = eng._run_exits(t, marks={HELD: q.mid}, snapshot=snap)
        reason, detail = eng.last_exit_look[HELD]
        if change >= 0.50 and "trail: active" in detail and reason == "hold":
            found = True
            assert closed == [], (
                f"a HOLD must not appear among this cycle's closed lines: "
                f"{closed}")
            break
        price *= 1.0002
    assert found, (
        "the scripted path never reached an armed, freshly-sized trail at "
        "or above the +50% target -- the fixture, not the engine, would be "
        "at fault if this assertion is what fails")


def test_a_closed_positions_trail_state_was_forgotten():
    """M30: when a position leaves the book, its trail state -- the
    high-water mark, the last confirmed stop, the previous reading -- must
    go with it, never survive to be inherited by a new lot that reuses the
    same OCC symbol (design section S2's own reasoning for why this state is
    forgotten on a close, mirroring the exit-cycle counters just above it in
    ``_run_exits``).
    """
    pf = _book(price=1.00, at=NOW - dt.timedelta(minutes=5))
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=NOW - dt.timedelta(minutes=6))
    q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                   bid=1.08, ask=1.12, delta=0.30)
    snap = _snap(q, NOW)
    eng._minute_sigma.note(380.0, NOW)
    eng._run_exits(NOW, marks={HELD: q.mid}, snapshot=snap)
    assert HELD in eng._trail_hwm

    # The position leaves the book -- a real close, exactly as a filled exit
    # (or a reconcile against the venue) would record it.
    pf.apply_fill(
        Fill(occ_symbol=HELD, quantity=-1, price=q.mid, fees=0.04,
             filled_at=NOW, spread_at_fill=0.04),
        fill_key=f"exit:{HELD}")
    assert not pf.open_positions, "fixture must actually close the position"

    eng._run_exits(NOW + dt.timedelta(minutes=1), marks={}, snapshot=None)

    assert HELD not in eng._trail_hwm
    assert HELD not in eng._trail_last_stop
    assert HELD not in eng._trail_prev_reading


# --------------------------------------------------------------------- N4
def test_a_trail_error_skipped_the_stop_loss(monkeypatch):
    """N4 (fix-TRAIL-1-round2-required.md): a trail exception must never
    skip STOP. Before this, the trail's sizing sat inside the same
    per-position ``try`` as the rest of the exit handling, so an exception
    raised anywhere while sizing the trail was caught as "exit check
    raised", skipping ``should_exit`` -- and therefore STOP -- entirely for
    that position, for that cycle. CLAUDE.md: a failing stage is recorded
    and the loop continues.

    Forces ``update_high_water_mark`` (called from inside
    ``Engine._trail_step``) to raise, on a position priced well past the
    -50% stop, and checks that STOP still fires.
    """
    import tbot.engine as eng_module

    def boom(**kw):
        raise ValueError("boom")

    monkeypatch.setattr(eng_module, "update_high_water_mark", boom)

    pf = _book(price=1.00, at=NOW - dt.timedelta(minutes=1))
    eng = _engine(pf, exit_rules=ExitRules(trailing_enabled=True),
                 process_started_at=NOW - dt.timedelta(minutes=2))
    # bid 0.38 -> -62% on the sellable, past the -50% stop; mid -60% too, so
    # neither basis is anywhere near the +50% target.
    q = make_quote(occ_symbol=HELD, expiry=EXPIRY, strike=370.0,
                   bid=0.38, ask=0.42, delta=0.30)
    snap = _snap(q, NOW)
    eng._minute_sigma.note(380.0, NOW)
    lines = eng._run_exits(NOW, marks={HELD: q.mid}, snapshot=snap)

    reason, detail = eng.last_exit_look[HELD]
    assert reason == "stop", (
        f"STOP was skipped by the trail's own exception: {reason} / {detail}")
    assert lines, "the stop-loss line was never logged"
    findings = eng.exit_findings()
    assert any("TRAIL SIZING FAILED" in f for f in findings), (
        "the trail's own exception must be recorded, not swallowed silently")
