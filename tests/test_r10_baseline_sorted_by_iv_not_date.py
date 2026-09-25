"""BLIND-RUN-DEFERRED survivor 34 (REST2-1b#3, risk-rules#0 origin):
R10's own-expiry baseline sorted the curve by IV, not by expiry date.

``r10_event_guard`` computed the baseline behind a candidate's own expiry as::

    behind = sorted(iv for e, iv in curve if e > front)
    own_baseline = statistics.median(behind[:3])

``sorted(iv for e, iv in curve ...)`` throws the expiry away and sorts the
bare IV numbers ascending, so ``behind[:3]`` is the **three lowest IVs
anywhere behind the candidate**, not the next three expiries by date. Both
the rule's own docstring ("the median of what is priced behind it") and
``Engine._term_structure`` (the baseline this rule is meant to match) mean
the next three expiries. One far-dated, low-IV print anywhere in the curve --
a LEAPS strike, an illiquid quarterly -- drags the baseline down and
manufactures a kink against every nearer candidate that was never actually
kinked. Measured live on 9/17: 84 extra refusals out of 39,774 candidates.

Architect decision: the baseline is the next three expiries by date, not the
three lowest prints. This is the negative case -- a legitimate, un-kinked
candidate that the bug refused and the fix lets through -- because a false
refusal here costs a trade and Requirement Zero says exactly that must be
proven, not assumed.
"""
import datetime as dt

from tbot.risk.rules import r10_event_guard
from tests.test_rest2_1_r10_kink_on_own_expiry import _ctx, _intent

MON = dt.date(2026, 9, 21)
WED = dt.date(2026, 9, 23)
FRI = dt.date(2026, 9, 25)
NEXT_MON = dt.date(2026, 9, 28)
NEXT_WED = dt.date(2026, 9, 30)
NEXT_FRI = dt.date(2026, 10, 2)


def test_r10_baselined_on_the_lowest_ivs_not_the_next_expiries():
    # The next three expiries behind MON (WED, FRI, NEXT_MON) price a calm
    # 0.45 / 0.44 / 0.43 -- a 6-7 point gap under MON's 0.50, nowhere near the
    # 15-point kink threshold. Two far-dated, illiquid prints (NEXT_WED,
    # NEXT_FRI) sit further behind at 0.10 and 0.05: real quotes on the same
    # curve, just not the ones behind THIS candidate in any meaningful sense.
    curve = (
        (MON, 0.50), (WED, 0.45), (FRI, 0.44), (NEXT_MON, 0.43),
        (NEXT_WED, 0.10), (NEXT_FRI, 0.05),
    )
    ctx = _ctx(front_iv=0.50, baseline_iv=0.44, iv_curve=curve)
    intent = _intent(MON, "TSLA260921C00380000")

    verdict = r10_event_guard(intent, ctx)

    assert verdict.passed, (
        f"the next three expiries by date price 0.45/0.44/0.43 behind the "
        f"0.50 MON candidate -- a 6-point gap, not a 15-point kink -- but "
        f"R10 refused it ({verdict.detail!r}), which means the baseline was "
        f"computed from the two lowest prints on the whole curve (0.05, "
        f"0.10) instead of the next three expiries")


def test_r10_still_rejects_a_genuine_kink_in_the_next_three_expiries():
    """The fix must not swing the other way and stop catching real kinks.

    Here the next three expiries themselves are the kinked ones (0.70/0.68
    /0.66 against a 0.90 candidate is a real gap by date), while a single
    far-dated low print (0.05) sits well behind them. A baseline that still
    picked the lowest three prints anywhere would call this calm; the correct
    by-date baseline must still refuse it.

    **N3, round 2: this was decorative.** With ``front_iv=0.90,
    baseline_iv=0.68`` and the candidate expiring on ``asof``, the
    *fallback* front/baseline test (the aggregate kink inside the fixed
    ``asof + 1`` day window, which runs whenever ``ctx.front_iv`` is not
    ``None``) refuses this intent all by itself -- 0.90 - 0.68 = 0.22 is
    already above the 0.15 threshold, and ``front <= ctx.asof + 1 day`` is
    true for a same-day candidate. So the assertion below passed whether or
    not the own-expiry branch's baseline was computed correctly: it stayed
    green with defect 34 reinstated, with the own-expiry refusal disabled
    outright, and even with the fallback's own refusal short-circuited by an
    unrelated bug -- it failed only when R10 was deleted entirely. Setting
    ``front_iv=None`` makes the fallback return ``ok`` immediately (the
    branch that runs when no term structure is available) if the own-expiry
    branch does not refuse first, so only the own-expiry path -- the one
    this test is actually meant to guard -- can produce the refusal the
    assertion checks for.
    """
    curve = (
        (MON, 0.90), (WED, 0.70), (FRI, 0.68), (NEXT_MON, 0.66),
        (NEXT_WED, 0.05),
    )
    ctx = _ctx(front_iv=None, baseline_iv=None, iv_curve=curve)
    intent = _intent(MON, "TSLA260921C00380000")

    verdict = r10_event_guard(intent, ctx)

    assert not verdict.passed, (
        "a genuine kink in the next three expiries by date must still be "
        "refused, even with a lower print further out on the curve")


def test_duplicate_readings_for_one_expiry_counted_as_three_expiries():
    """N4 (BLIND-RUN-DEFERRED survivor 34, round 2): ``behind[:3]`` counted
    curve ENTRIES, not distinct expiries.

    ``_term_structure`` emits one entry per expiry today, so this is correct
    in production as things stand -- but ``by_expiry.setdefault`` a few
    lines above already shows the rule anticipates a curve with more than
    one reading for an expiry, and nothing stopped two such readings from
    occupying two of the three "next expiry" slots instead of one.

    Two readings for WED (0.10 twice, as if a producer emitted a duplicate
    quote) sit ahead of FRI and NEXT_MON. Counting entries, the "next
    three" are WED/WED/FRI -- median 0.10, an 0.40 kink against the 0.50
    candidate, well above threshold: a spurious refusal driven entirely by
    double-counting one expiry. Counting distinct expiries, the next three
    are WED/FRI/NEXT_MON -- median 0.43 (of 0.10, 0.44, 0.43), an 0.07 kink,
    correctly calm.
    """
    curve = (
        (MON, 0.50), (WED, 0.10), (WED, 0.10), (FRI, 0.44), (NEXT_MON, 0.43),
    )
    # front_iv/baseline_iv are None so the fallback (which does not read the
    # per-expiry curve at all) cannot itself pass or fail this candidate --
    # see the same reasoning in
    # test_r10_still_rejects_a_genuine_kink_in_the_next_three_expiries above.
    ctx = _ctx(front_iv=None, baseline_iv=None, iv_curve=curve)
    intent = _intent(MON, "TSLA260921C00380000")

    verdict = r10_event_guard(intent, ctx)

    assert verdict.passed, (
        f"the next three DISTINCT expiries behind MON price 0.10/0.44/0.43, "
        f"median 0.43 -- a 7-point gap, not a kink -- but R10 refused it "
        f"({verdict.detail!r}), which means the duplicate WED reading was "
        f"counted as two of the three 'next expiry' slots instead of one")
