"""What a strategy has EARNED the right to believe about itself.

The loop recorded outcomes and adapted nothing. Measured 2026-09-17, after six
resolved lessons: ``adjustments: []``, ``class_direction: {}``,
``model_error_abs: None``, every band floor still at its prior, and
``path_performance`` -- which computes n, wins, net and a Wilson interval per
strategy -- read by **nobody**. Its only mention outside its own module was a
comment. Meanwhile the one strategy that trades acted on
``OPENING_DRIVE_CONFIDENCE = 0.55``, a constant: exactly as confident after six
trades as after six hundred, and exactly as confident having lost money as
having made it.

This is the reader.

**The floor is where adaptation begins, not where trading begins.** Below the
sample floor a strategy keeps its prior and goes on trading -- it has to, or it
can never gather the evidence the floor demands, and the whole loop deadlocks on
its own caution. Above the floor it trades on what it has earned:

    below the floor      the prior, unchanged, and said so
    above, admitted      raised toward the Wilson LOWER bound
    above, refused       capped DOWN, and the reason travels with it

Raised toward the *lower* bound and never the observed rate, because the
observed rate is what each of this project's three false edges reported -- a
credit spread that was 70% sample drift, an "81.6% accurate" rule whose base
rate was 62%, and a z=5.36 that was 344 overlapping windows standing in for 15.
:mod:`tbot.learning.evidence` is the gate all of that is enforced by; this
module only decides what to do with its verdict.
"""

from __future__ import annotations

from dataclasses import dataclass

# `_wilson_lower` and `_z_for` are private to `evidence` because nothing
# outside that module is meant to invent its own statistics. Reused here
# rather than duplicated: this module needs the SAME z and the SAME Wilson
# formula `admits` gated on, to ask the mirrored question below, and a second
# implementation is how the two answers drift apart.
from tbot.learning.evidence import (
    MIN_INDEPENDENT,
    Claim,
    _wilson_lower,
    _z_for,
    admits,
)

__all__ = ["Earned", "earned_confidence"]


@dataclass(frozen=True, slots=True)
class Earned:
    """A strategy's confidence, and how it came to have it."""

    confidence: float
    prior: float
    adapted: bool
    """False while the strategy is still on its prior, for any reason."""
    reason: str
    n: int = 0
    lower_bound: float | None = None

    @property
    def demoted(self) -> bool:
        return self.adapted and self.confidence < self.prior


def earned_confidence(
    path: str,
    prior: float,
    performance: dict | None,
    *,
    break_even: float,
    base_rate: float = 0.50,
    hypotheses_tested: int = 1,
    ceiling: float = 0.95,
) -> Earned:
    """What ``path`` may act on, given its own graded record.

    ``performance`` is one entry out of ``Calibration.path_performance`` --
    ``{"n": .., "wins": .., "net_after_costs": .., "verdict": ..}`` -- or
    ``None`` when the path has never been graded.

    ``break_even`` is the hit rate at which this trade stops losing money after
    costs, measured per contract rather than assumed: 70.0% on the best contract
    affordable at this float on 2026-09-17, 270.2% on the worst. Beating a coin
    flip is not the bar; paying for the spread and the decay is.

    Never raises. A malformed record leaves the strategy on its prior, which is
    the behaviour it had before this module existed.
    """
    if not performance:
        return Earned(prior, prior, False,
                      f"{path}: never graded, so it acts on its prior", 0)
    try:
        n = int(performance.get("n") or 0)
        wins = int(performance.get("wins") or 0)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: `json.loads` accepts `Infinity`, and `int(inf)` raises
        # it -- a corrupt calibration file made "never raises" false.
        return Earned(prior, prior, False,
                      f"{path}: its record will not parse, so it acts on its prior", 0)
    if n < 0 or wins < 0 or wins > n:
        # A record that cannot be true. `calibrate` counts `wins` from the same
        # rows as `n`, so only a corrupt or hand-edited file gets here -- and
        # without this, 45 wins from 30 trades read as a 138.6% lower bound and
        # promoted the path to the ceiling, while negative wins demoted it to 0.
        return Earned(prior, prior, False,
                      f"{path}: its record is inconsistent (wins={wins}, n={n}), "
                      f"so it acts on its prior", 0)

    if n < MIN_INDEPENDENT:
        # Deliberately still trading. A strategy capped to nothing below the
        # floor can never reach the floor -- the loop would deadlock on its own
        # caution, and the operator's stated purpose is to learn by trading.
        return Earned(
            prior, prior, False,
            f"{path}: {n} of {MIN_INDEPENDENT} graded outcomes, so it acts on "
            f"its prior and keeps collecting", n)

    verdict = admits(Claim(
        name=path, wins=wins, n=n, base_rate=base_rate, break_even=break_even,
        hypotheses_tested=hypotheses_tested,
        # A live record is out-of-sample by construction: every one of these
        # outcomes was unknown when the trade that produced it was placed.
        out_of_sample=True,
        # Trading through a real session cannot select its own drift the way a
        # backtest over a chosen window can.
        drift_removed=True,
    ))
    lower = verdict.lower_bound

    if verdict.admitted and lower is not None:
        # Toward the lower bound, and never past the operator's own ceiling.
        # Raising confidence to the OBSERVED rate is what every false edge in
        # this project did.
        return Earned(min(max(prior, lower), ceiling), prior, True,
                      verdict.reason, n, lower)

    # Refused. The strategy is not stopped -- that is the risk engine's job and
    # the operator's -- but it no longer acts on a belief its own record does
    # not support. Held at the break-even it cannot clear, scaled by how far
    # short it fell, so a path that is merely unproven is treated differently
    # from one that is measurably losing.
    if lower is None:
        return Earned(prior, prior, False, verdict.reason, n)

    # A DEMOTED PATH COULD NEVER EARN ITS WAY BACK. `admits` only ever reads
    # the lower bound, so every refusal above landed here and was demoted the
    # same way -- but this is the only caller, opening_drive's confidence
    # gates whether it is offered another trade at all (app.py:2967-2970), and
    # a path that stops trading stops grading: `n` and `wins` freeze at
    # exactly the count that produced this verdict. Call this function again
    # next cycle with that same frozen record and it returns the identical
    # demotion, forever -- 20 of 30 (lower 48.8% against a 50% base) held
    # below the desk's threshold with no way to ever collect observation 31.
    #
    # The distinction the paragraph above already promises -- unproven is not
    # losing -- was never actually implemented; both refusal branches of
    # `admits` fell straight through to the same clamp. It is implemented
    # here, with the SAME record, by asking the mirrored question: the Wilson
    # interval is symmetric under wins <-> losses (p <-> 1-p) at a fixed n and
    # z, so `1 - lower_bound(losses)` is the UPPER bound this record supports.
    # When even that best-case reading cannot clear break-even, the record has
    # proven a loser and stays held down, exactly as before. When it still
    # could, nothing here has been disproven yet -- only left short at this
    # sample size -- so it keeps its prior and keeps trading, the same
    # deadlock-avoidance the sample floor above relies on. That is what lets
    # `n` grow past 30 at all.
    z = _z_for(hypotheses_tested)
    upper = 1.0 - _wilson_lower(n - wins, n, z)
    if upper > break_even:
        # `adapted=True`: the record WAS evaluated against the evidence gate,
        # same as an admitted or a measurably-losing verdict -- it is only the
        # DEMOTION that is withheld. `Earned.demoted` is `adapted and
        # confidence < prior`, so holding `confidence == prior` here already
        # reports this correctly as "not demoted" without a second flag, and
        # a below-floor record (truly untouched, `adapted=False`) stays
        # distinguishable from this one (touched, held, unproven).
        # `verdict.reason` already starts with `f"{path}: ..."` (`admits`
        # builds it from `Claim.name`, which this module always sets to
        # `path`) -- prepending `f"{path}: "` again here doubled it into
        # "opening_drive: opening_drive: lower bound 48.8%...". Invisible
        # until review-REST3-11.json MAJOR traced it, because nothing read
        # `Earned.reason` outside this module's own tests.
        return Earned(
            prior, prior, True,
            f"{verdict.reason} -- but the record's own upper bound "
            f"{upper:.1%} has not ruled out clearing the {break_even:.1%} "
            f"break-even. Unproven, not losing, so it keeps its prior and "
            f"keeps collecting", n, lower)

    demoted = max(0.0, min(prior, lower))
    return Earned(demoted, prior, True, verdict.reason, n, lower)
